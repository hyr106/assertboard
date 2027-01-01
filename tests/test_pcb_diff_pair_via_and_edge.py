"""Tests for pcb_diff_pair_via_symmetry and pcb_copper_edge_clearance."""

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
from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack, PcbVia
from assertboard.llm.prompt import KIND_SPECS, check_param_types


def _rec(kind: str, body: dict, rid) -> str:
    return f"{json.dumps({'type': kind, 'id': rid})}||{json.dumps(body, separators=(',', ':'))}|"


def _via(net: str, x: float, y: float, via_type: str = "NORMAL", rule_name: str = "",
         unused_inner: list[int] | None = None) -> dict:
    body = {
        "netName": net, "centerX": x, "centerY": y,
        "holeDiameter": 12, "viaDiameter": 20,
        "viaType": via_type, "ruleName": rule_name,
    }
    if unused_inner is not None:
        body["unusedInnerLayers"] = unused_inner
    return body


def _write_board(path: Path, inner: list[int], blind_rules: list[dict], vias: list[tuple[str, dict]],
                 tracks: list[tuple[str, dict]] | None = None) -> Path:
    lines = [
        _rec("DOCHEAD", {"docType": 3}, "doc"),
        _rec("LAYER", {"layerId": 1, "layerType": "TOP", "use": True}, "l1"),
        *[_rec("LAYER", {"layerId": lid, "layerType": "SIGNAL", "use": True}, f"li{lid}") for lid in inner],
        _rec("LAYER", {"layerId": 2, "layerType": "BOTTOM", "use": True}, "l2"),
        _rec("POLY", {"layerId": 11, "path": [[0, 0, "L", 1000, 0, 1000, 800, 0, 800, 0, 0]]}, "outline"),
    ]
    if blind_rules:
        lines.append(_rec("RULE", {"ruleContext": {"blinds": {"content": blind_rules}}}, ["RULE", "BLIND", "default"]))
    for vid, body in vias:
        lines.append(_rec("VIA", body, vid))
    for tid, body in (tracks or []):
        lines.append(_rec("LINE", body, tid))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _eval_file(pcb: Path, kind: str, params: dict):
    ctx = Context(str(pcb.parent), "", "", pcb_path=str(pcb))
    return evaluate(Assertion.from_dict({"id": "T-1", "kind": kind, "description": kind, "params": params}), ctx)


def _eval_board(board: PcbBoard, kind: str, params: dict):
    ctx = Context("", "", "")
    ctx._pcb, ctx._pcb_loaded = board, True
    return evaluate(Assertion.from_dict({"id": "T-2", "kind": kind, "description": kind, "params": params}), ctx)


class TestDiffPairViaSymmetry(unittest.TestCase):
    def test_symmetric_pairs_pass_then_count_distance_and_span_defects_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules = [
                {"name": "L1-L2", "staLayerId": 1, "endLayerId": 15},
                {"name": "L3-L4", "staLayerId": 16, "endLayerId": 17},
            ]
            # Control: 2 symmetric pairs, 30 mil (0.762 mm) apart <= 1.0 mm, including 6-layer buried pair
            pcb_ok = _write_board(base / "ok.epcb2", [15, 16, 17, 18], rules, [
                ("dp1", _via("USB_DP", 200, 200)),
                ("dm1", _via("USB_DM", 230, 200)),
                ("dp2", _via("USB_DP", 600, 400, via_type="BLIND", rule_name="L3-L4")),
                ("dm2", _via("USB_DM", 630, 400, via_type="BLIND", rule_name="L3-L4")),
            ])
            params = {
                "positive_net": "USB_DP", "negative_net": "USB_DM",
                "max_pair_distance_mm": 1.0, "max_vias_per_net": 2, "require_same_span": True,
            }
            res_ok = _eval_file(pcb_ok, "pcb_diff_pair_via_symmetry", params)
            self.assertEqual(res_ok.verdict, Verdict.PASS)
            self.assertIn("有效配对 2 对", res_ok.evidence)

            # Defect 1: asymmetric via count (2 vs 1)
            pcb_cnt = _write_board(base / "cnt.epcb2", [15, 16], rules, [
                ("dp1", _via("USB_DP", 200, 200)),
                ("dp2", _via("USB_DP", 600, 400)),
                ("dm1", _via("USB_DM", 230, 200)),
            ])
            res_cnt = _eval_file(pcb_cnt, "pcb_diff_pair_via_symmetry", params)
            self.assertEqual(res_cnt.verdict, Verdict.FAIL)
            self.assertIn("2 个 vs USB_DM 1 个", res_cnt.violations[0].actual)

            # Defect 2: partner too far (80 mil = 2.032 mm > 1.0 mm)
            pcb_far = _write_board(base / "far.epcb2", [15, 16], rules, [
                ("dp1", _via("USB_DP", 200, 200)),
                ("dm1", _via("USB_DM", 280, 200)),
            ])
            res_far = _eval_file(pcb_far, "pcb_diff_pair_via_symmetry", params)
            self.assertEqual(res_far.verdict, Verdict.FAIL)
            self.assertIn("2.032 mm", res_far.violations[0].actual)

            # Defect 3: same position tolerance (0.762 mm), but N via is blind [1,15] while P via is through [1,2]
            pcb_span = _write_board(base / "span.epcb2", [15, 16], rules, [
                ("dp1", _via("USB_DP", 200, 200)),
                ("dm1", _via("USB_DM", 230, 200, via_type="BLIND", rule_name="L1-L2")),
            ])
            res_span = _eval_file(pcb_span, "pcb_diff_pair_via_symmetry", params)
            self.assertEqual(res_span.verdict, Verdict.FAIL)
            self.assertIn("不一致", res_span.violations[0].detail)

            # Defect 4: exceeds max_vias_per_net
            res_cap = _eval_file(pcb_ok, "pcb_diff_pair_via_symmetry", {**params, "max_vias_per_net": 1})
            self.assertEqual(res_cap.verdict, Verdict.FAIL)

    def test_zero_vias_and_unresolved_rule_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Both nets routed with 0 vias -> PASS
            pcb_zero = _write_board(base / "zero.epcb2", [15, 16], [], [], tracks=[
                ("t1", {"netName": "USB_DP", "layerId": 1, "startX": 100, "startY": 100, "endX": 300, "endY": 100, "width": 6}),
                ("t2", {"netName": "USB_DM", "layerId": 1, "startX": 100, "startY": 115, "endX": 300, "endY": 115, "width": 6}),
            ])
            self.assertEqual(
                _eval_file(pcb_zero, "pcb_diff_pair_via_symmetry",
                           {"positive_net": "USB_DP", "negative_net": "USB_DM", "max_pair_distance_mm": 1.0}).verdict,
                Verdict.PASS,
            )
            # Absent nets -> UNVERIFIABLE
            self.assertEqual(
                _eval_file(pcb_zero, "pcb_diff_pair_via_symmetry",
                           {"positive_net": "NO_P", "negative_net": "NO_N", "max_pair_distance_mm": 1.0}).verdict,
                Verdict.UNVERIFIABLE,
            )
            # Unresolved blind rule -> UNVERIFIABLE
            pcb_unk = _write_board(base / "unk.epcb2", [15, 16], [], [
                ("dp1", _via("USB_DP", 200, 200, via_type="BLIND", rule_name="unknown")),
                ("dm1", _via("USB_DM", 230, 200)),
            ])
            self.assertEqual(
                _eval_file(pcb_unk, "pcb_diff_pair_via_symmetry",
                           {"positive_net": "USB_DP", "negative_net": "USB_DM", "max_pair_distance_mm": 1.0}).verdict,
                Verdict.UNVERIFIABLE,
            )

    def test_param_validation_parity(self):
        example = KIND_SPECS["pcb_diff_pair_via_symmetry"]["example"]["params"]
        self.assertEqual(check_param_types("pcb_diff_pair_via_symmetry", example), [])
        board = PcbBoard(path="b.epcb2", copper_layer_ids={1, 2})
        for bad in (
            {**example, "negative_net": example["positive_net"]},
            {**example, "max_pair_distance_mm": 0},
            {**example, "max_vias_per_net": -1},
            {**example, "require_same_span": "yes"},
        ):
            self.assertTrue(check_param_types("pcb_diff_pair_via_symmetry", bad), bad)
            self.assertEqual(_eval_board(board, "pcb_diff_pair_via_symmetry", bad).verdict, Verdict.ERROR, bad)


class TestCopperEdgeClearance(unittest.TestCase):
    def _board(self, *, pads=None, vias=None, tracks=None, arc_outline=False, unmodeled=None) -> PcbBoard:
        return PcbBoard(
            path="edge.epcb2",
            copper_layer_ids={1, 2, 15, 16},
            outline_points=[(0.0, 0.0), (1000.0, 0.0), (1000.0, 800.0), (0.0, 800.0)],
            outline_has_arc=arc_outline,
            pads=pads or [],
            vias=vias or [],
            tracks=tracks or [],
            unmodeled_copper=unmodeled or [],
        )

    def test_pads_vias_tracks_clearance_and_exclusions(self):
        # Outline 0..1000 x 0..800 mil; 0.3 mm = 11.811 mil
        # Safe pad at (100, 100) width=20 -> edge dist = 90 mil = 2.286 mm
        # Edge connector J1 pad at (10, 400) width=20 -> edge dist = 0 mm
        # Safe via at (200, 200) diam=20 -> edge dist = 190 mil = 4.826 mm
        # Safe track (100, 500)->(900, 500) width=10 -> edge dist = 95 mil = 2.413 mm
        b = self._board(
            pads=[
                PcbPad("R1", "1", "SIG", 100, 100, 20, 20, 1),
                PcbPad("J1", "1", "VBUS", 10, 400, 20, 20, 1),
            ],
            vias=[PcbVia("SIG", 200, 200, 10, 20, record_id="v1", via_type="NORMAL", rule_name="")],
            tracks=[PcbTrack("SIG", 1, 10, 100, 500, 900, 500, record_id="t1")],
        )
        # Without excluding J1 -> FAIL on J1.1
        r_fail = _eval_board(b, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3})
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertEqual(r_fail.violations[0].designator, "J1")

        # Excluding edge connector J1 -> PASS
        r_ok = _eval_board(b, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "exclude_designators": ["J1"]})
        self.assertEqual(r_ok.verdict, Verdict.PASS)

        # Track placed 10 mil from bottom edge with width 10 mil -> copper edge 5 mil = 0.127 mm < 0.3 mm -> FAIL
        b_track = self._board(
            tracks=[PcbTrack("SIG", 1, 10, 100, 10, 500, 10, record_id="t_edge")],
        )
        r_t = _eval_board(b_track, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["tracks"]})
        self.assertEqual(r_t.verdict, Verdict.FAIL)
        self.assertIn("0.127 mm", r_t.violations[0].actual)

        # Via placed 15 mil from edge with diameter 20 mil -> copper edge 5 mil = 0.127 mm < 0.3 mm -> FAIL
        b_via = self._board(
            vias=[PcbVia("GND", 15, 400, 10, 20, record_id="v_edge", via_type="NORMAL", rule_name="")],
        )
        r_v = _eval_board(b_via, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["vias"]})
        self.assertEqual(r_v.verdict, Verdict.FAIL)
        self.assertIn("0.127 mm", r_v.violations[0].actual)

    def test_rotated_pad_edge_clearance_exact_rectangle(self):
        # 10×10 焊盘中心 (10,400)，距板框左边 10 mil；旋转 45° 后外沿伸出 7.071 mil，
        # 实际铜边净距 2.929 mil=0.0744 mm < 0.1 mm，应判 FAIL（旧的 max(W,H)/2 会算成 5 mil=0.127 mm 误判 PASS）。
        pad_rot = PcbPad("R1", "1", "SIG", 10, 400, 10, 10, 1, angle_deg=45.0)
        r = _eval_board(self._board(pads=[pad_rot]), "pcb_copper_edge_clearance", {"min_clearance_mm": 0.1})
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("0.0743949 mm", r.violations[0].actual)

        # 20×4 长条焊盘中心距底边 10 mil，实际净距 8 mil=0.2032 mm；
        # 旧的 max(W,H)/2=10 mil 会把净距算成 0 而误报 FAIL。
        pad_long = PcbPad("R2", "1", "SIG", 100, 10, 20, 4, 1, angle_deg=0.0)
        r2 = _eval_board(self._board(pads=[pad_long]), "pcb_copper_edge_clearance", {"min_clearance_mm": 0.1})
        self.assertEqual(r2.verdict, Verdict.PASS, r2.evidence)

    def test_arc_outline_and_arc_tracks_degrade_to_unverifiable(self):
        b_arc = self._board(
            pads=[PcbPad("R1", "1", "SIG", 100, 100, 20, 20, 1)],
            arc_outline=True,
        )
        self.assertEqual(_eval_board(b_arc, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3}).verdict, Verdict.UNVERIFIABLE)

        b_arc_tr = self._board(
            tracks=[PcbTrack("SIG", 1, 10, 100, 500, 900, 500, record_id="t1")],
            unmodeled=[{"type": "ARC", "net": "SIG", "layer_id": 1, "id": "a1"}],
        )
        self.assertEqual(_eval_board(b_arc_tr, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3}).verdict, Verdict.UNVERIFIABLE)

    def test_param_validation_parity(self):
        example = KIND_SPECS["pcb_copper_edge_clearance"]["example"]["params"]
        self.assertEqual(check_param_types("pcb_copper_edge_clearance", example), [])
        b = self._board()
        for bad in (
            {**example, "min_clearance_mm": 0},
            {**example, "include": []},
            {**example, "include": ["pours"]},
            {**example, "include": ["pads", "pads"]},
            {**example, "layer_ids": [0]},
            {**example, "exclude_designators": []},
        ):
            self.assertTrue(check_param_types("pcb_copper_edge_clearance", bad), bad)
            self.assertEqual(_eval_board(b, "pcb_copper_edge_clearance", bad).verdict, Verdict.ERROR, bad)

    def test_parse_path_handles_rectangle_and_arc_specs(self):
        from assertboard.evidence.pcb import _parse_path

        pts, has_arc = _parse_path(["R", 100, 900, 500, 400, 0, 0])
        self.assertFalse(has_arc)
        self.assertEqual(pts, [(100.0, 900.0), (600.0, 900.0), (600.0, 500.0), (100.0, 500.0), (100.0, 900.0)])

        _, has_arc_rounded = _parse_path(["R", 0, 787, 984, 787, 0, 20])
        self.assertTrue(has_arc_rounded)

        pts_arc, has_arc_cmd = _parse_path([10, 20, "ARC", -90, 30, 40, "L", 50, 60])
        self.assertTrue(has_arc_cmd)
        self.assertEqual(pts_arc, [(10.0, 20.0), (30.0, 40.0), (50.0, 60.0)])

    def test_copper_edge_clearance_guards_nan_on_non_first_edge(self):
        from unittest.mock import patch

        outline = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0), (0.0, 0.0)]
        # 1) 过孔：非首边返回 NaN 时不得被 min() 静默吞掉误判 PASS
        b_via = PcbBoard(
            path="v_nan.epcb2",
            outline_points=outline,
            vias=[PcbVia("SIG", 500.0, 500.0, 12.0, 24.0, record_id="v1")],
        )
        with patch("assertboard.evaluators.point_to_segment", side_effect=[400.0, float("nan"), 400.0, 400.0, 400.0]):
            r_via = _eval_board(b_via, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["vias"]})
        self.assertEqual(r_via.verdict, Verdict.UNVERIFIABLE, r_via.note)

        # 2) 走线：非首边返回 NaN 时不得被 min() 静默吞掉误判 PASS
        b_tr = PcbBoard(
            path="t_nan.epcb2",
            outline_points=outline,
            tracks=[PcbTrack("SIG", 1, 10.0, 400.0, 500.0, 600.0, 500.0, record_id="t1")],
        )
        with patch("assertboard.evaluators.segment_to_segment", side_effect=[400.0, float("nan"), 400.0, 400.0]):
            r_tr = _eval_board(b_tr, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["tracks"]})
        self.assertEqual(r_tr.verdict, Verdict.UNVERIFIABLE, r_tr.note)

        # 3) 弧线：非首边返回 NaN 时不得被 min() 静默吞掉误判 PASS
        from assertboard.evidence.pcb import PcbArc

        b_arc = PcbBoard(
            path="a_nan.epcb2",
            outline_points=outline,
            arcs=[PcbArc("SIG", 1, 10.0, 400.0, 500.0, 600.0, 500.0, 90.0, "DOT", record_id="a1")],
        )
        with patch("assertboard.evaluators.segment_to_segment", side_effect=[400.0, float("nan"), 400.0, 400.0]):
            r_arc = _eval_board(b_arc, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["tracks"]})
        self.assertEqual(r_arc.verdict, Verdict.UNVERIFIABLE, r_arc.note)

    def test_pad_mounting_hole_and_fiducial_edge_checks_guard_nan(self):
        from unittest.mock import patch
        from assertboard.evidence.pcb import PcbComponent

        outline = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0), (0.0, 0.0)]
        # 1) pcb_copper_edge_clearance 焊盘：非首边返回 NaN 不得被 min() 静默吞掉
        b_pad = PcbBoard(
            path="p_nan.epcb2",
            outline_points=outline,
            pads=[PcbPad("U1", "1", "SIG", 500.0, 500.0, 20.0, 20.0, 1)],
        )
        with patch("assertboard.evaluators.segment_rect_distance", side_effect=[400.0, float("nan"), 400.0, 400.0]):
            r_pad = _eval_board(b_pad, "pcb_copper_edge_clearance", {"min_clearance_mm": 0.3, "include": ["pads"]})
        self.assertEqual(r_pad.verdict, Verdict.UNVERIFIABLE, r_pad.note)

        # 2) pcb_mounting_hole_clearance 安装孔：非首边返回 NaN 不得被 min() 静默吞掉
        b_mh = PcbBoard(
            path="mh_nan.epcb2",
            outline_points=outline,
            pads=[PcbPad("H1", "1", "", 500.0, 500.0, 200.0, 200.0, 12, hole_mil=126.0)],
        )
        with patch("assertboard.evaluators.point_to_segment", side_effect=[400.0, float("nan"), 400.0, 400.0, 400.0]):
            r_mh = _eval_board(
                b_mh,
                "pcb_mounting_hole_clearance",
                {"designators": ["H1"], "keepout_radius_mm": 3.0, "min_board_edge_mm": 1.0},
            )
        self.assertEqual(r_mh.verdict, Verdict.UNVERIFIABLE, r_mh.note)

        # 3) pcb_fiducial_markers_present Mark 点：非首边返回 NaN 不得被 min() 静默吞掉
        b_fid = PcbBoard(
            path="fid_nan.epcb2",
            outline_points=outline,
            components={
                "FID1": PcbComponent("FID1", 200.0, 200.0, 0.0, 1),
                "FID2": PcbComponent("FID2", 800.0, 200.0, 0.0, 1),
                "FID3": PcbComponent("FID3", 200.0, 800.0, 0.0, 1),
            },
        )
        def _fake_pts(*_args):
            _fake_pts.i += 1
            return float("nan") if _fake_pts.i == 2 else 200.0
        _fake_pts.i = 0
        with patch("assertboard.evaluators.point_to_segment", side_effect=_fake_pts):
            r_fid = _eval_board(b_fid, "pcb_fiducial_markers_present", {"min_count": 3, "min_edge_mm": 1.0})
        self.assertEqual(r_fid.verdict, Verdict.UNVERIFIABLE, r_fid.note)


if __name__ == "__main__":
    unittest.main()
