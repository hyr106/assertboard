"""Tests for return-path stitching via proximity near signal layer-transition vias."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict
from assertboard.evaluators import Context, evaluate
from assertboard.llm.prompt import KIND_SPECS, check_param_types


def _record(kind: str, body: dict, record_id: str) -> str:
    head = json.dumps({"type": kind, "id": record_id})
    return f"{head}||{json.dumps(body, separators=(',', ':'))}||"


def _write_board(path: Path, inner_layers: list[int], blind_rules: list[dict], vias: list[tuple[str, dict]],
                 bad_line: str = "") -> Path:
    lines = [
        _record("DOCHEAD", {"docType": 3}, "doc"),
        _record("LAYER", {"layerId": 1, "layerType": "TOP", "use": True}, "l1"),
        *[_record("LAYER", {"layerId": lid, "layerType": "SIGNAL", "use": True}, f"li{lid}") for lid in inner_layers],
        _record("LAYER", {"layerId": 2, "layerType": "BOTTOM", "use": True}, "l2"),
    ]
    if blind_rules:
        lines.append(_record(
            "RULE",
            {"ruleContext": {"blinds": {"content": blind_rules}}},
            ["RULE", "BLIND", "default"],
        ))
    for vid, body in vias:
        lines.append(_record("VIA", body, vid))
    if bad_line:
        lines.append(bad_line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _via(net: str, x_mil: float, y_mil: float, via_type: str = "NORMAL", rule_name: str = "",
         unused_inner: list[int] | None = None) -> dict:
    body = {
        "netName": net,
        "centerX": x_mil,
        "centerY": y_mil,
        "holeDiameter": 12,
        "viaDiameter": 24,
        "viaType": via_type,
        "ruleName": rule_name,
    }
    if unused_inner is not None:
        body["unusedInnerLayers"] = unused_inner
    return body


def _run(pcb: Path, params: dict):
    ctx = Context(str(pcb.parent), "", "", pcb_path=str(pcb))
    assertion = Assertion.from_dict({
        "id": "RET-1",
        "kind": "pcb_return_via_proximity",
        "description": "信号换层过孔附近应有桥接指定参考铜层的回流过孔",
        "params": params,
    })
    return evaluate(assertion, ctx)


class TestPcbReturnViaProximity(unittest.TestCase):
    def test_through_return_via_passes_then_far_or_wrong_span_blind_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules = [{"name": "top_in1", "staLayerId": 1, "endLayerId": 15}]
            # Control: signal via at (1000, 1000) mil; through GND via at (1040, 1000) mil -> 1.016 mm <= 2.0 mm
            pcb_ok = _write_board(base / "ok.epcb2", [15, 16], rules, [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd1", _via("GND", 1040, 1000)),
            ])
            res_ok = _run(pcb_ok, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res_ok.verdict, Verdict.PASS)
            self.assertIn("通过 1 个", res_ok.evidence)

            # Defect 1: GND via moved to 120 mil (3.048 mm > 2.0 mm)
            pcb_far = _write_board(base / "far.epcb2", [15, 16], rules, [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd1", _via("GND", 1120, 1000)),
            ])
            res_far = _run(pcb_far, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res_far.verdict, Verdict.FAIL)
            self.assertEqual(len(res_far.violations), 1)
            self.assertEqual(res_far.violations[0].pcb_x_mm, "25.4000")
            self.assertEqual(res_far.violations[0].pcb_y_mm, "25.4000")
            self.assertIn("3.048 mm", res_far.violations[0].actual)

            # Defect 2: nearby GND via is blind Top<->Inner1 only, does NOT bridge Inner2 (16)
            pcb_blind = _write_board(base / "blind.epcb2", [15, 16], rules, [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd_blind", _via("GND", 1030, 1000, via_type="BLIND", rule_name="top_in1")),
            ])
            res_blind = _run(pcb_blind, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res_blind.verdict, Verdict.FAIL)
            self.assertIn("gnd_blind", res_blind.violations[0].detail)
            self.assertIn("未桥接 [15, 16]", res_blind.violations[0].detail)

    def test_hidden_inner_pad_excludes_return_via_from_bridging_plane(self):
        with tempfile.TemporaryDirectory() as tmp:
            pcb = _write_board(Path(tmp) / "hidden.epcb2", [15, 16], [], [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd_hidden", _via("GND", 1020, 1000, unused_inner=[16])),
            ])
            res = _run(pcb, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res.verdict, Verdict.FAIL)
            self.assertIn("gnd_hidden", res.violations[0].detail)

    def test_six_layer_buried_return_via_passes_when_spanning_both_planes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules = [
                {"name": "in1_in4", "staLayerId": 15, "endLayerId": 18},
                {"name": "in2_in3", "staLayerId": 16, "endLayerId": 17},
                {"name": "top_in3", "staLayerId": 1, "endLayerId": 17},
            ]
            # 6-layer order: 1, 15(GND), 16(SIG), 17(SIG), 18(GND), 2
            pcb_ok = _write_board(base / "l6_ok.epcb2", [15, 16, 17, 18], rules, [
                ("sig_v", _via("CLK", 500, 500, via_type="BLIND", rule_name="top_in3")),
                ("gnd_buried", _via("GND", 530, 500, via_type="BLIND", rule_name="in1_in4")),
            ])
            res_ok = _run(pcb_ok, {
                "signal_net": "CLK", "reference_net": "GND",
                "reference_layer_ids": [15, 18], "max_distance_mm": 1.5,
            })
            self.assertEqual(res_ok.verdict, Verdict.PASS)

            pcb_bad = _write_board(base / "l6_bad.epcb2", [15, 16, 17, 18], rules, [
                ("sig_v", _via("CLK", 500, 500, via_type="BLIND", rule_name="top_in3")),
                ("gnd_short", _via("GND", 530, 500, via_type="BLIND", rule_name="in2_in3")),
            ])
            res_bad = _run(pcb_bad, {
                "signal_net": "CLK", "reference_net": "GND",
                "reference_layer_ids": [15, 18], "max_distance_mm": 1.5,
            })
            self.assertEqual(res_bad.verdict, Verdict.FAIL)
            self.assertIn("gnd_short", res_bad.violations[0].detail)

    def test_unresolved_reference_via_within_radius_is_unverifiable_but_far_unresolved_still_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pcb_near = _write_board(base / "near_unknown.epcb2", [15, 16], [], [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd_u", _via("GND", 1030, 1000, via_type="BLIND", rule_name="missing_rule")),
            ])
            res_near = _run(pcb_near, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res_near.verdict, Verdict.UNVERIFIABLE)

            # Unresolved GND via is 5 mm away (> 2.0 mm), so it could not satisfy the radius anyway -> FAIL
            pcb_far = _write_board(base / "far_unknown.epcb2", [15, 16], [], [
                ("sig1", _via("USB_DP", 1000, 1000)),
                ("gnd_u", _via("GND", 1300, 1000, via_type="BLIND", rule_name="missing_rule")),
            ])
            res_far = _run(pcb_far, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 2.0,
            })
            self.assertEqual(res_far.verdict, Verdict.FAIL)

    def test_via_ids_filtering_and_missing_or_inactive_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pcb = _write_board(base / "filter.epcb2", [15, 16], [], [
                ("sig_ok", _via("USB_DP", 1000, 1000)),
                ("sig_bad", _via("USB_DP", 2000, 2000)),
                ("gnd1", _via("GND", 1020, 1000)),
            ])
            # Selecting only sig_ok passes
            self.assertEqual(_run(pcb, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 1.0,
                "via_ids": ["sig_ok"],
            }).verdict, Verdict.PASS)
            # Selecting missing via_id -> UNVERIFIABLE
            self.assertEqual(_run(pcb, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 1.0,
                "via_ids": ["sig_ok", "missing_id"],
            }).verdict, Verdict.UNVERIFIABLE)
            # Inactive copper layer -> UNVERIFIABLE
            self.assertEqual(_run(pcb, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 18], "max_distance_mm": 1.0,
            }).verdict, Verdict.UNVERIFIABLE)
            # Corrupted board record -> UNVERIFIABLE
            pcb_corrupt = _write_board(base / "corrupt.epcb2", [15, 16], [], [
                ("sig_ok", _via("USB_DP", 1000, 1000)),
                ("gnd1", _via("GND", 1020, 1000)),
            ], bad_line="{not valid json")
            self.assertEqual(_run(pcb_corrupt, {
                "signal_net": "USB_DP", "reference_net": "GND",
                "reference_layer_ids": [15, 16], "max_distance_mm": 1.0,
            }).verdict, Verdict.UNVERIFIABLE)

    def test_model_and_evaluator_validate_the_same_intent(self):
        example = KIND_SPECS["pcb_return_via_proximity"]["example"]["params"]
        self.assertEqual(check_param_types("pcb_return_via_proximity", example), [])
        bad_cases = [
            {**example, "reference_net": example["signal_net"]},
            {**example, "reference_layer_ids": [15]},
            {**example, "reference_layer_ids": [15, 15]},
            {**example, "max_distance_mm": 0},
            {**example, "max_distance_mm": -1},
            {**example, "via_ids": []},
            {**example, "via_ids": ["v1", "v1"]},
            {**example, "via_ids": None},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            pcb = _write_board(Path(tmp) / "p.epcb2", [15, 16], [], [])
            for params in bad_cases:
                self.assertTrue(check_param_types("pcb_return_via_proximity", params), params)
                self.assertEqual(_run(pcb, params).verdict, Verdict.ERROR, params)


if __name__ == "__main__":
    unittest.main()
