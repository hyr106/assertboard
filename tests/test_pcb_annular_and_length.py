"""过孔最小焊环（pcb_via_annular_ring）与网络走线总长区间（pcb_net_length_window）测试。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence.pcb import PcbBoard, PcbTrack, PcbVia  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402


def _make_board(
    *,
    vias: list[PcbVia] | None = None,
    tracks: list[PcbTrack] | None = None,
    copper_layer_ids: list[int] | None = None,
    rules: dict | None = None,
    unmodeled_copper: list[dict] | None = None,
    bad_records: int = 0,
) -> PcbBoard:
    board = PcbBoard(path="memory.epcb2")
    lids = list(copper_layer_ids if copper_layer_ids is not None else [1, 15, 16, 2])
    board.copper_layer_ids = set(lids)
    board.inner_copper_order = [lid for lid in lids if lid not in (1, 2)]
    board.copper_layers = [f"L{i}" for i in lids]
    board.vias = list(vias or [])
    board.tracks = list(tracks or [])
    board.rules = dict(rules or {})
    board.unmodeled_copper = list(unmodeled_copper or [])
    board.parse_stats.bad_body = bad_records
    return board


def _ctx(board: PcbBoard | None) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="memory.epcb2" if board is not None else "")
    ctx._pcb = board
    ctx._pcb_loaded = True
    return ctx


def _assertion(kind: str, params: dict) -> Assertion:
    return Assertion.from_dict({"id": "T-1", "kind": kind, "description": "测试", "params": params})


class TestPcbViaAnnularRing(unittest.TestCase):
    def test_pass_and_fail_on_annular_ring_threshold(self):
        # 1 mil = 0.0254 mm; dia=24mil (0.6096mm), hole=12mil (0.3048mm) -> ring = 6mil = 0.1524mm
        # dia=16mil (0.4064mm), hole=12mil (0.3048mm) -> ring = 2mil = 0.0508mm
        v_ok = PcbVia(net="GND", x_mil=100, y_mil=100, hole_mil=12, diameter_mil=24, record_id="v1", via_type="NORMAL", rule_name="")
        v_thin = PcbVia(net="CLK", x_mil=200, y_mil=200, hole_mil=12, diameter_mil=16, record_id="v2", via_type="NORMAL", rule_name="")

        r_pass = evaluate(_assertion("pcb_via_annular_ring", {"min_ring_mm": 0.15}), _ctx(_make_board(vias=[v_ok])))
        self.assertEqual(r_pass.verdict, Verdict.PASS)
        self.assertIn("0.1524 mm", r_pass.evidence)

        r_fail = evaluate(_assertion("pcb_via_annular_ring", {"min_ring_mm": 0.10}), _ctx(_make_board(vias=[v_ok, v_thin])))
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertEqual(len(r_fail.violations), 1)
        self.assertEqual(r_fail.violations[0].net, "CLK")
        self.assertIn("v2", r_fail.violations[0].detail)
        self.assertIn("0.0508 mm", r_fail.violations[0].actual)

    def test_net_and_layer_filters_work_with_blind_vias(self):
        rules = {
            "BLIND:DEFAULT": {
                "ruleState": "DEFAULT",
                "ruleContext": {
                    "blinds": {
                        "content": [
                            {"name": "L1_IN1", "staLayerId": 1, "endLayerId": 15}
                        ]
                    }
                },
            }
        }
        v_blind_thin = PcbVia(
            net="SIG", x_mil=100, y_mil=100, hole_mil=8, diameter_mil=12,
            record_id="vb1", via_type="BLIND", rule_name="L1_IN1",
        )  # ring = 2mil = 0.0508mm, contacts {1, 15}
        v_thru_ok = PcbVia(
            net="SIG", x_mil=300, y_mil=300, hole_mil=12, diameter_mil=24,
            record_id="vt1", via_type="NORMAL", rule_name="",
        )  # ring = 6mil = 0.1524mm, contacts {1, 15, 16, 2}
        board = _make_board(vias=[v_blind_thin, v_thru_ok], rules=rules)

        # Filtering layer_ids=[2] skips the L1-IN1 blind via -> only v_thru_ok checked -> PASS
        r_bottom = evaluate(
            _assertion("pcb_via_annular_ring", {"min_ring_mm": 0.10, "nets": ["SIG"], "layer_ids": [2]}),
            _ctx(board),
        )
        self.assertEqual(r_bottom.verdict, Verdict.PASS)

        # Filtering layer_ids=[15] includes v_blind_thin -> FAIL
        r_in1 = evaluate(
            _assertion("pcb_via_annular_ring", {"min_ring_mm": 0.10, "nets": ["SIG"], "layer_ids": [15]}),
            _ctx(board),
        )
        self.assertEqual(r_in1.verdict, Verdict.FAIL)
        self.assertIn("vb1", r_in1.violations[0].detail)

    def test_unverifiable_on_missing_vias_bad_records_or_unknown_geometry(self):
        self.assertEqual(
            evaluate(_assertion("pcb_via_annular_ring", {"min_ring_mm": 0.1}), _ctx(_make_board(vias=[]))).verdict,
            Verdict.UNVERIFIABLE,
        )
        v_ok = PcbVia(net="GND", x_mil=100, y_mil=100, hole_mil=12, diameter_mil=24, record_id="v1", via_type="NORMAL", rule_name="")
        self.assertEqual(
            evaluate(
                _assertion("pcb_via_annular_ring", {"min_ring_mm": 0.1}),
                _ctx(_make_board(vias=[v_ok], bad_records=1)),
            ).verdict,
            Verdict.UNVERIFIABLE,
        )
        v_bad_pos = PcbVia(
            net="GND", x_mil=0, y_mil=0, hole_mil=12, diameter_mil=24,
            record_id="v_bad", via_type="NORMAL", rule_name="", source_position_known=False,
        )
        self.assertEqual(
            evaluate(
                _assertion("pcb_via_annular_ring", {"min_ring_mm": 0.1}),
                _ctx(_make_board(vias=[v_ok, v_bad_pos])),
            ).verdict,
            Verdict.UNVERIFIABLE,
        )

    def test_invalid_params_are_error(self):
        board = _make_board()
        for bad in ({}, {"min_ring_mm": 0}, {"min_ring_mm": -0.1}, {"min_ring_mm": 0.1, "nets": []}, {"min_ring_mm": 0.1, "layer_ids": [0]}):
            self.assertEqual(evaluate(_assertion("pcb_via_annular_ring", bad), _ctx(board)).verdict, Verdict.ERROR)
            self.assertTrue(check_param_types("pcb_via_annular_ring", bad))
        ex = KIND_SPECS["pcb_via_annular_ring"]["example"]
        self.assertEqual(check_param_types("pcb_via_annular_ring", ex["params"]), [])
        self.assertIn("pcb_via_annular_ring", PARAM_TYPES)


class TestPcbNetLengthWindow(unittest.TestCase):
    def test_pass_fail_below_and_fail_above_window(self):
        # 100 mil = 2.54 mm; 2 segments of 100 mil each = 5.08 mm total
        t1 = PcbTrack(net="XTAL", layer_id=1, width_mil=8, x1=0, y1=0, x2=100, y2=0, record_id="t1")
        t2 = PcbTrack(net="XTAL", layer_id=1, width_mil=8, x1=100, y1=0, x2=100, y2=100, record_id="t2")
        board = _make_board(tracks=[t1, t2])

        r_pass = evaluate(_assertion("pcb_net_length_window", {"net": "XTAL", "range_mm": [4.0, 6.0]}), _ctx(board))
        self.assertEqual(r_pass.verdict, Verdict.PASS)
        self.assertIn("5.0800 mm", r_pass.evidence)

        r_short = evaluate(_assertion("pcb_net_length_window", {"net": "XTAL", "range_mm": [6.0, 10.0]}), _ctx(board))
        self.assertEqual(r_short.verdict, Verdict.FAIL)
        self.assertIn("低于下限", r_short.violations[0].actual)

        r_long = evaluate(_assertion("pcb_net_length_window", {"net": "XTAL", "range_mm": [0, 5.0]}), _ctx(board))
        self.assertEqual(r_long.verdict, Verdict.FAIL)
        self.assertIn("超过上限", r_long.violations[0].actual)

    def test_layer_filter_sums_only_selected_layers(self):
        t_top = PcbTrack(net="CLK", layer_id=1, width_mil=8, x1=0, y1=0, x2=100, y2=0, record_id="t1")  # 2.54mm
        t_bot = PcbTrack(net="CLK", layer_id=2, width_mil=8, x1=0, y1=0, x2=200, y2=0, record_id="t2")  # 5.08mm
        board = _make_board(tracks=[t_top, t_bot])
        r = evaluate(
            _assertion("pcb_net_length_window", {"net": "CLK", "range_mm": [2.0, 3.0], "layer_ids": [1]}),
            _ctx(board),
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("2.5400 mm", r.evidence)

    def test_arc_track_degrades_within_window_but_still_fails_when_straight_exceeds_max(self):
        t1 = PcbTrack(net="RF", layer_id=1, width_mil=8, x1=0, y1=0, x2=200, y2=0, record_id="t1")  # 5.08mm
        arc = {"type": "ARC", "net": "RF", "layer_id": 1, "id": "a1"}
        board = _make_board(tracks=[t1], unmodeled_copper=[arc])

        # Within [0, 10] with an arc -> UNVERIFIABLE (arc length unmodeled)
        r_unver = evaluate(_assertion("pcb_net_length_window", {"net": "RF", "range_mm": [0, 10.0]}), _ctx(board))
        self.assertEqual(r_unver.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("弧线", r_unver.note)

        # Already > 5.0 mm from straight segments alone -> definitely FAIL even with arc!
        r_fail = evaluate(_assertion("pcb_net_length_window", {"net": "RF", "range_mm": [0, 5.0]}), _ctx(board))
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertIn("超过上限", r_fail.violations[0].actual)

    def test_invalid_params_are_error(self):
        board = _make_board()
        for bad in (
            {},
            {"net": "", "range_mm": [0, 10]},
            {"net": "CLK", "range_mm": [-1, 10]},
            {"net": "CLK", "range_mm": [10, 5]},
            {"net": "CLK", "range_mm": [0, 0]},
            {"net": "CLK", "range_mm": [0, 10], "layer_ids": []},
        ):
            self.assertEqual(evaluate(_assertion("pcb_net_length_window", bad), _ctx(board)).verdict, Verdict.ERROR)
            self.assertTrue(check_param_types("pcb_net_length_window", bad))
        ex = KIND_SPECS["pcb_net_length_window"]["example"]
        self.assertEqual(check_param_types("pcb_net_length_window", ex["params"]), [])
        self.assertIn("pcb_net_length_window", PARAM_TYPES)


if __name__ == "__main__":
    unittest.main()
