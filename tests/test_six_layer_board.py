"""Six-layer PCB board-level acceptance tests covering stackup, inner layers, blind/buried vias, pours, and return paths."""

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
from assertboard.evidence.runtime import RuntimeEvidence


def _rec(kind: str, body: dict, rid) -> str:
    return f"{json.dumps({'type': kind, 'id': rid})}||{json.dumps(body, separators=(',', ':'))}||"


def _via_body(net: str, x: float, y: float, via_type: str = "NORMAL", rule_name: str = "",
              unused_inner: list[int] | None = None) -> dict:
    body = {
        "netName": net, "centerX": x, "centerY": y,
        "holeDiameter": 10, "viaDiameter": 20,
        "viaType": via_type, "ruleName": rule_name,
    }
    if unused_inner is not None:
        body["unusedInnerLayers"] = unused_inner
    return body


def _line_body(net: str, layer: int, x1: float, y1: float, x2: float, y2: float, width: float = 8.0) -> dict:
    return {"netName": net, "layerId": layer, "startX": x1, "startY": y1, "endX": x2, "endY": y2, "width": width}


def _pad_record(comp_id: str, pad_id: str, pin: str, net: str, x: float, y: float, layer: int = 1) -> list[str]:
    return [
        _rec("PAD", {
            "layerId": layer, "centerX": x, "centerY": y,
            "padNumber": pin, "shape": ["RECT", 40, 40], "hole": [],
        }, pad_id),
        _rec("PAD_NET", {"netName": net}, f"pn_{pad_id}"),
    ]


def _six_layer_runtime(l4_pour_net: str = "3V3", total_mm: float = 1.6) -> RuntimeEvidence:
    stackup = {
        "unit": "mm",
        "totalThickness": total_mm,
        "layers": [
            {"layerId": 1, "layerName": "Top Layer", "layerType": "TOP", "kind": "copper", "zIndex": 1000, "thickness": 0.035},
            {"layerId": 101, "layerName": "Dielectric1", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1001, "thickness": 0.2},
            {"layerId": 15, "layerName": "Inner1", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1002, "thickness": 0.0175},
            {"layerId": 102, "layerName": "Core1", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1003, "thickness": 0.4},
            {"layerId": 16, "layerName": "Inner2", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1004, "thickness": 0.0175},
            {"layerId": 103, "layerName": "Dielectric3", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1005, "thickness": 0.2},
            {"layerId": 17, "layerName": "Inner3", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1006, "thickness": 0.0175},
            {"layerId": 104, "layerName": "Core2", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1007, "thickness": 0.4},
            {"layerId": 18, "layerName": "Inner4", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1008, "thickness": 0.0175},
            {"layerId": 105, "layerName": "Dielectric5", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1009, "thickness": 0.2},
            {"layerId": 2, "layerName": "Bottom Layer", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000, "thickness": 0.035},
        ],
    }
    return RuntimeEvidence(
        available=True,
        source="fresh",
        cli_version="4.1.126",
        pcb={"pcbs": [{"name": "PCB_6L", "uuid": "pcb6", "ready": True, "copperLayerCount": 6, "stackup": stackup}]},
        production={
            "board": {
                "pours": [
                    {"layer": 1, "net": "GND", "pourName": "P_L1", "fill": "solid"},
                    {"layer": 15, "net": "GND", "pourName": "P_IN1", "fill": "solid"},
                    {"layer": 17, "net": l4_pour_net, "pourName": "P_IN3", "fill": "solid"},
                    {"layer": 18, "net": "GND", "pourName": "P_IN4", "fill": "solid"},
                    {"layer": 2, "net": "GND", "pourName": "P_L6", "fill": "solid"},
                ],
                "layers": [],
            }
        },
    )


def _write_six_layer_pcb(
    path: Path,
    *,
    buried_via_rule: str = "L3-L4",
    buried_unused_inner: list[int] | None = None,
    inner3_width_mil: float = 8.0,
    out_inner2_x_mil: float = 325.0,
    extra_in_layer4_track: bool = False,
    inner1_pour_cutout: bool = False,
    gnd_stitch_rule: str = "L2-L5",
) -> Path:
    """Build a 6-layer .epcb2 with Top(1), Inner1(15), Inner2(16), Inner3(17), Inner4(18), Bottom(2)."""
    blind_rules = [
        {"name": "L1-L3", "staLayerId": 1, "endLayerId": 16},
        {"name": "L3-L4", "staLayerId": 16, "endLayerId": 17},
        {"name": "L1-L4", "staLayerId": 1, "endLayerId": 17},
        {"name": "L2-L5", "staLayerId": 15, "endLayerId": 18},
        {"name": "L1-L2", "staLayerId": 1, "endLayerId": 15},
    ]
    # POURED coordinates are in 10-mil units; full pour covers (0,0)-(1000,800) mil = (0,0)-(100,80)
    pour_outer = [0, 0, "L", 100, 0, 100, 80, 0, 80, 0, 0]
    pour_paths = [pour_outer]
    if inner1_pour_cutout:
        # Cutout covering x=[280..320] mil, y=[180..230] mil -> 50 mil (1.27 mm) gap under IN on Inner2
        pour_paths.append([28, 18, "L", 32, 18, 32, 23, 28, 23, 28, 18])

    lines = [
        # Footprint doc for 2-pin SMD part
        _rec("DOCHEAD", {"docType": 4, "uuid": "fp_2pin"}, "dh_fp"),
        _rec("PAD", {"layerId": 1, "centerX": 0, "centerY": 0, "defaultPad": {"width": 40, "height": 40}, "hole": {}}, "fp_p1"),
        _rec("PAD", {"layerId": 1, "centerX": 100, "centerY": 0, "defaultPad": {"width": 40, "height": 40}, "hole": {}}, "fp_p2"),
        # Board doc
        _rec("DOCHEAD", {"docType": 3}, "dh_pcb"),
        _rec("LAYER", {"layerId": 1, "layerType": "TOP", "use": True, "name": "Top Layer"}, "l1"),
        _rec("LAYER", {"layerId": 15, "layerType": "SIGNAL", "use": True, "name": "Inner1"}, "l15"),
        _rec("LAYER", {"layerId": 16, "layerType": "SIGNAL", "use": True, "name": "Inner2"}, "l16"),
        _rec("LAYER", {"layerId": 17, "layerType": "SIGNAL", "use": True, "name": "Inner3"}, "l17"),
        _rec("LAYER", {"layerId": 18, "layerType": "SIGNAL", "use": True, "name": "Inner4"}, "l18"),
        _rec("LAYER", {"layerId": 2, "layerType": "BOTTOM", "use": True, "name": "Bottom Layer"}, "l2"),
        _rec("POLY", {"layerId": 11, "path": [[0, 0, "L", 1000, 0, 1000, 800, 0, 800, 0, 0]]}, "outline"),
        _rec("RULE", {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "track": {"isOpen": True, "content": [{"layerId": 1, "stroMin": 5, "stroDef": 10, "stroMax": 100}]}}}, ["RULE", "TRACK", "copperThickness1oz"]),
        _rec("RULE", {"ruleState": "DEFAULT", "ruleContext": {"blinds": {"content": blind_rules}}}, ["RULE", "BLIND", "blindVia"]),
        # Two components: U1 at (400, 160) [pin1=IN@(400,160), pin2=OUT@(500,160)]
        #                 U2 at (400, 340) [pin1=IN@(400,340), pin2=OUT@(500,340)]
        _rec("COMPONENT", {"layerId": 1, "x": 400, "y": 160, "angle": 0}, "c_u1"),
        _rec("ATTR", {"parentId": "c_u1", "key": "Designator", "value": "U1"}, "a_u1_d"),
        _rec("ATTR", {"parentId": "c_u1", "key": "Footprint", "value": "fp_2pin"}, "a_u1_f"),
        _rec("PAD_NET", {"padNet": "IN"}, ["PAD_NET", "c_u1", "1", "fp_p1"]),
        _rec("PAD_NET", {"padNet": "OUT"}, ["PAD_NET", "c_u1", "2", "fp_p2"]),
        _rec("COMPONENT", {"layerId": 1, "x": 400, "y": 340, "angle": 0}, "c_u2"),
        _rec("ATTR", {"parentId": "c_u2", "key": "Designator", "value": "U2"}, "a_u2_d"),
        _rec("ATTR", {"parentId": "c_u2", "key": "Footprint", "value": "fp_2pin"}, "a_u2_f"),
        _rec("PAD_NET", {"padNet": "IN"}, ["PAD_NET", "c_u2", "1", "fp_p1"]),
        _rec("PAD_NET", {"padNet": "OUT"}, ["PAD_NET", "c_u2", "2", "fp_p2"]),
        # IN route: Top(1) -> blind L1-L3(1<->16) -> Inner2(16) -> buried L3-L4(16<->17) -> Inner3(17) -> blind L1-L4(1<->17) -> Top(1)
        _rec("LINE", _line_body("IN", 1, 400, 160, 300, 160, 8.0), "t_in_top1"),
        _rec("VIA", _via_body("IN", 300, 160, via_type="BLIND", rule_name="L1-L3"), "v_in_l1_l3"),
        _rec("LINE", _line_body("IN", 16, 300, 160, 300, 250, 8.0), "t_in_in2"),
        _rec("VIA", _via_body("IN", 300, 250, via_type="BLIND", rule_name=buried_via_rule, unused_inner=buried_unused_inner), "v_in_buried"),
        _rec("LINE", _line_body("IN", 17, 300, 250, 300, 340, inner3_width_mil), "t_in_in3"),
        _rec("VIA", _via_body("IN", 300, 340, via_type="BLIND", rule_name="L1-L4"), "v_in_l1_l4"),
        _rec("LINE", _line_body("IN", 1, 300, 340, 400, 340, 8.0), "t_in_top2"),
        # OUT route on Top + parallel inner2 stub for clearance check
        _rec("LINE", _line_body("OUT", 1, 500, 160, 500, 340, 8.0), "t_out_top"),
        _rec("LINE", _line_body("OUT", 16, out_inner2_x_mil, 170, out_inner2_x_mil, 240, 8.0), "t_out_in2"),
        # GND stitching via near IN buried transition (300, 250): 40 mil = 1.016 mm away
        _rec("VIA", _via_body("GND", 260, 250, via_type="BLIND", rule_name=gnd_stitch_rule), "v_gnd_stitch"),
        # Inner1(15) GND solid pour + POURED actual fill
        _rec("POUR", {"netName": "GND", "layerId": 15, "name": "GND_IN1", "pourType": "solid", "path": [[0, 0, "L", 1000, 0, 1000, 800, 0, 800, 0, 0]]}, "pour_in1"),
        _rec("POURED", {"pourFill": [{"fill": True, "path": pour_paths}]}, ["POURED", "pour_in1"]),
    ]
    # Add ticket header on POURED record (required by pcb.py fill_versions tracker)
    lines[-1] = f"{json.dumps({'type': 'POURED', 'id': ['POURED', 'pour_in1'], 'ticket': 1})}||{json.dumps({'pourFill': [{'fill': True, 'path': pour_paths}]}, separators=(',', ':'))}||"
    if extra_in_layer4_track:
        lines.append(_rec("LINE", _line_body("IN", 18, 300, 250, 350, 250, 8.0), "t_in_forbidden_in4"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _eval(kind: str, params: dict, pcb: Path, rt: RuntimeEvidence):
    ctx = Context(str(pcb.parent), "", "", pcb_path=str(pcb), runtime_evidence=rt)
    a = Assertion.from_dict({"id": f"L6-{kind}", "kind": kind, "description": kind, "params": params})
    return evaluate(a, ctx)


class TestSixLayerBoardAcceptance(unittest.TestCase):
    def test_clean_six_layer_board_passes_all_multilayer_assertions(self):
        with tempfile.TemporaryDirectory() as tmp:
            pcb = _write_six_layer_pcb(Path(tmp) / "six_ok.epcb2")
            rt = _six_layer_runtime()

            checks = [
                ("pcb_layer_count", {"count": 6}),
                ("pcb_stackup", {"copper_layers": 6, "copper_types": ["TOP", "SIGNAL", "SIGNAL", "SIGNAL", "SIGNAL", "BOTTOM"]}),
                ("pcb_stackup_thickness", {"range_mm": [1.5, 1.7]}),
                ("pcb_stackup_thickness", {"layer_id": 103, "range_mm": [0.18, 0.22]}),
                ("pcb_pour_net", {"expect": [
                    {"layer": "L1", "net": "GND"},
                    {"layer": "In1", "net": "GND"},
                    {"layer": "L4", "net": "3V3"},
                    {"layer": "In4", "net": "GND"},
                    {"layer": "L6", "net": "GND"},
                ]}),
                ("pcb_net_track_layers", {"net": "IN", "allowed_layer_ids": [1, 16, 17]}),
                ("pcb_track_width", {"nets": ["IN"], "layer_ids": [16, 17], "min_width_mm": 0.127}),
                ("pcb_track_width", {"nets": ["IN"], "layer_ids": [16, 17], "use_project_rules": True}),
                ("pcb_track_pair_clearance", {"nets": ["IN", "OUT"], "layer_ids": [16], "min_clearance_mm": 0.20}),
                ("pcb_via_span", {"nets": ["IN"], "allowed_spans": [[1, 16], [16, 17], [1, 17]]}),
                ("pcb_net_routed", {"nets": ["IN"]}),
                ("pcb_reference_plane_gap", {
                    "signal_net": "IN", "signal_layer_id": 16,
                    "reference_net": "GND", "reference_layer_id": 15,
                    "track_ids": ["t_in_in2"], "max_gap_mm": 0.3,
                }),
                ("pcb_return_via_proximity", {
                    "signal_net": "IN", "reference_net": "GND",
                    "reference_layer_ids": [15, 18], "max_distance_mm": 1.5,
                    "via_ids": ["v_in_buried"],
                }),
            ]
            for kind, params in checks:
                with self.subTest(kind=kind, params=params):
                    res = _eval(kind, params, pcb, rt)
                    self.assertEqual(res.verdict, Verdict.PASS, f"{kind} -> {res.verdict}: {res.note} {res.evidence}")

    def test_six_layer_defect_injections_all_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rt = _six_layer_runtime()

            # 1. Buried via [16,17] replaced by blind [1,15] -> caught by BOTH pcb_via_span and pcb_net_routed
            pcb_broken_via = _write_six_layer_pcb(base / "d1.epcb2", buried_via_rule="L1-L2")
            self.assertEqual(
                _eval("pcb_via_span", {"nets": ["IN"], "allowed_spans": [[1, 16], [16, 17], [1, 17]]}, pcb_broken_via, rt).verdict,
                Verdict.FAIL,
            )
            self.assertEqual(_eval("pcb_net_routed", {"nets": ["IN"]}, pcb_broken_via, rt).verdict, Verdict.FAIL)

            # 2. Hidden inner pad on Inner3 (17) prevents false PASS (conservatively UNVERIFIABLE)
            pcb_hidden_pad = _write_six_layer_pcb(base / "d2.epcb2", buried_unused_inner=[17])
            self.assertEqual(_eval("pcb_net_routed", {"nets": ["IN"]}, pcb_hidden_pad, rt).verdict, Verdict.UNVERIFIABLE)

            # 3. Narrow 3 mil trace on Inner3 (17) caught by both explicit threshold and project rule
            pcb_narrow = _write_six_layer_pcb(base / "d3.epcb2", inner3_width_mil=3.0)
            self.assertEqual(
                _eval("pcb_track_width", {"nets": ["IN"], "layer_ids": [17], "min_width_mm": 0.127}, pcb_narrow, rt).verdict,
                Verdict.FAIL,
            )
            self.assertEqual(
                _eval("pcb_track_width", {"nets": ["IN"], "layer_ids": [17], "use_project_rules": True}, pcb_narrow, rt).verdict,
                Verdict.FAIL,
            )

            # 4. Inner2 (16) clearance narrowed from 17 mil to 2 mil (0.0508 mm < 0.20 mm)
            pcb_tight = _write_six_layer_pcb(base / "d4.epcb2", out_inner2_x_mil=310.0)
            r_clr = _eval("pcb_track_pair_clearance", {"nets": ["IN", "OUT"], "layer_ids": [16], "min_clearance_mm": 0.20}, pcb_tight, rt)
            self.assertEqual(r_clr.verdict, Verdict.FAIL)
            self.assertIn("0.0508 mm", r_clr.violations[0].actual)

            # 5. Forbidden Inner4 (18) track caught by pcb_net_track_layers
            pcb_layer = _write_six_layer_pcb(base / "d5.epcb2", extra_in_layer4_track=True)
            self.assertEqual(
                _eval("pcb_net_track_layers", {"net": "IN", "allowed_layer_ids": [1, 16, 17]}, pcb_layer, rt).verdict,
                Verdict.FAIL,
            )

            # 6. Inner1 (15) GND cutout under Inner2 (16) stripline -> 1.27 mm gap > 0.3 mm
            pcb_gap = _write_six_layer_pcb(base / "d6.epcb2", inner1_pour_cutout=True)
            r_gap = _eval("pcb_reference_plane_gap", {
                "signal_net": "IN", "signal_layer_id": 16,
                "reference_net": "GND", "reference_layer_id": 15,
                "track_ids": ["t_in_in2"], "max_gap_mm": 0.3,
            }, pcb_gap, rt)
            self.assertEqual(r_gap.verdict, Verdict.FAIL)
            self.assertIn("1.27 mm", r_gap.violations[0].actual)

            # 7. Wrong-span GND stitching via (blind [1,15] fails to bridge Inner4(18))
            pcb_stitch = _write_six_layer_pcb(base / "d7.epcb2", gnd_stitch_rule="L1-L2")
            r_ret = _eval("pcb_return_via_proximity", {
                "signal_net": "IN", "reference_net": "GND",
                "reference_layer_ids": [15, 18], "max_distance_mm": 1.5,
                "via_ids": ["v_in_buried"],
            }, pcb_stitch, rt)
            self.assertEqual(r_ret.verdict, Verdict.FAIL)
            self.assertIn("v_gnd_stitch", r_ret.violations[0].detail)
            self.assertIn("未桥接 [15, 18]", r_ret.violations[0].detail)

            # 8. Out-of-spec board thickness and wrong L4 pour net
            pcb_ok = _write_six_layer_pcb(base / "ok_ref.epcb2")
            self.assertEqual(
                _eval("pcb_stackup_thickness", {"range_mm": [1.5, 1.7]}, pcb_ok, _six_layer_runtime(total_mm=2.0)).verdict,
                Verdict.FAIL,
            )
            self.assertEqual(
                _eval("pcb_pour_net", {"expect": [{"layer": "L4", "net": "3V3"}]}, pcb_ok, _six_layer_runtime(l4_pour_net="5V")).verdict,
                Verdict.FAIL,
            )


if __name__ == "__main__":
    unittest.main()
