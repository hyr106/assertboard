"""六层高速板专属断言测试（65–68 类）：
- pcb_diff_pair_length_match
- pcb_via_stub_max
- pcb_signal_layer_reference_adjacent
- pcb_via_track_clearance
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbPour, PcbTrack, PcbVia  # noqa: E402
from assertboard.evidence.runtime import RuntimeEvidence  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402


def _six_layer_stackup_runtime(
    *,
    d1_mm: float = 0.15,
    core1_mm: float = 0.40,
    d3_mm: float = 0.20,
    core2_mm: float = 0.40,
    d5_mm: float = 0.15,
    pours: list[dict] | None = None,
) -> RuntimeEvidence:
    """标准 6 层板叠层：Top(1) - D1 - In1(15) - Core1 - In2(16) - D3 - In3(17) - Core2 - In4(18) - D5 - Bot(2)."""
    stackup = {
        "unit": "mm",
        "totalThickness": 1.44,
        "layers": [
            {"layerId": 1, "layerName": "Top Layer", "layerType": "TOP", "kind": "copper", "zIndex": 1000, "thickness": 0.035},
            {"layerId": 101, "layerName": "Prepreg1", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1001, "thickness": d1_mm},
            {"layerId": 15, "layerName": "Inner1", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1002, "thickness": 0.0175},
            {"layerId": 102, "layerName": "Core1", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1003, "thickness": core1_mm},
            {"layerId": 16, "layerName": "Inner2", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1004, "thickness": 0.0175},
            {"layerId": 103, "layerName": "Prepreg2", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1005, "thickness": d3_mm},
            {"layerId": 17, "layerName": "Inner3", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1006, "thickness": 0.0175},
            {"layerId": 104, "layerName": "Core2", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1007, "thickness": core2_mm},
            {"layerId": 18, "layerName": "Inner4", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1008, "thickness": 0.0175},
            {"layerId": 105, "layerName": "Prepreg3", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1009, "thickness": d5_mm},
            {"layerId": 2, "layerName": "Bottom Layer", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000, "thickness": 0.035},
        ],
    }
    return RuntimeEvidence(
        available=True,
        source="fresh",
        cli_version="4.1.126",
        pcb={"pcbs": [{"name": "PCB_6L", "uuid": "pcb6", "ready": True, "copperLayerCount": 6, "stackup": stackup}]},
        production={"board": {"pours": pours if pours is not None else []}},
    )


def _board_6l(
    *,
    tracks: list[PcbTrack] | None = None,
    vias: list[PcbVia] | None = None,
    pours: list[PcbPour] | None = None,
    unmodeled: list[dict] | None = None,
    bad_records: int = 0,
) -> PcbBoard:
    b = PcbBoard(path="six_layer.epcb2")
    b.copper_layer_ids = {1, 15, 16, 17, 18, 2}
    b.inner_copper_order = [15, 16, 17, 18]
    b.copper_layers = ["Top", "Inner1", "Inner2", "Inner3", "Inner4", "Bottom"]
    b.tracks = list(tracks or [])
    b.vias = list(vias or [])
    b.pours = list(pours or [])
    b.unmodeled_copper = list(unmodeled or [])
    b.parse_stats.bad_body = bad_records
    b.rules = {
        "BLIND:DEFAULT": {
            "ruleState": "DEFAULT",
            "ruleContext": {
                "blinds": {
                    "content": [
                        {"name": "L1-L2", "staLayerId": 1, "endLayerId": 15},
                        {"name": "L1-L3", "staLayerId": 1, "endLayerId": 16},
                        {"name": "L3-L4", "staLayerId": 16, "endLayerId": 17},
                        {"name": "L2-L5", "staLayerId": 15, "endLayerId": 18},
                    ]
                }
            },
        }
    }
    return b


def _ctx(board: PcbBoard | None, rt: RuntimeEvidence | None = None) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="six_layer.epcb2" if board is not None else "")
    ctx._pcb = board
    ctx._pcb_loaded = True
    if rt is not None:
        ctx._runtime = rt
        ctx._runtime_loaded = True
    return ctx


def _a(kind: str, params: dict) -> Assertion:
    return Assertion.from_dict({"id": "HS-1", "kind": kind, "description": kind, "params": params})


class TestPcbDiffPairLengthMatch(unittest.TestCase):
    def test_pass_fail_and_arc_unverifiable(self):
        # 100 mil = 2.54 mm; 105 mil = 2.667 mm -> skew = 0.127 mm
        tp = PcbTrack(net="HS_P", layer_id=16, width_mil=5, x1=0, y1=0, x2=100, y2=0, record_id="tp1")
        tn = PcbTrack(net="HS_N", layer_id=16, width_mil=5, x1=0, y1=20, x2=105, y2=20, record_id="tn1")
        board = _board_6l(tracks=[tp, tn])

        r_ok = evaluate(_a("pcb_diff_pair_length_match", {"positive_net": "HS_P", "negative_net": "HS_N", "max_skew_mm": 0.2, "layer_ids": [16]}), _ctx(board))
        self.assertEqual(r_ok.verdict, Verdict.PASS)
        self.assertIn("0.1270 mm", r_ok.evidence)

        r_fail = evaluate(_a("pcb_diff_pair_length_match", {"positive_net": "HS_P", "negative_net": "HS_N", "max_skew_mm": 0.1}), _ctx(board))
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertIn("0.1270 mm", r_fail.violations[0].actual)

        board_arc = _board_6l(tracks=[tp, tn], unmodeled=[{"type": "ARC", "net": "HS_P", "layer_id": 16, "id": "a1"}])
        r_unver = evaluate(_a("pcb_diff_pair_length_match", {"positive_net": "HS_P", "negative_net": "HS_N", "max_skew_mm": 0.2}), _ctx(board_arc))
        self.assertEqual(r_unver.verdict, Verdict.UNVERIFIABLE)


class TestPcbViaStubMax(unittest.TestCase):
    def test_through_via_top_to_inner1_fails_stub_while_blind_via_passes(self):
        # Signal routes Top(1) -> Inner1(15) at via (300, 300)
        t_top = PcbTrack(net="HS_P", layer_id=1, width_mil=6, x1=100, y1=300, x2=300, y2=300, record_id="t1")
        t_in1 = PcbTrack(net="HS_P", layer_id=15, width_mil=6, x1=300, y1=300, x2=500, y2=300, record_id="t2")

        # Through-hole via (1..2): unused stub below Inner1 = Core1(0.4)+In2(0.0175)+D3(0.2)+In3(0.0175)+Core2(0.4)+In4(0.0175)+D5(0.15)+Bot(0.035) = 1.2375 mm!
        v_thru = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=10, diameter_mil=20, record_id="v_thru", via_type="NORMAL", rule_name="")
        rt = _six_layer_stackup_runtime()
        r_fail = evaluate(_a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}), _ctx(_board_6l(tracks=[t_top, t_in1], vias=[v_thru]), rt))
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertIn("1.2375 mm", r_fail.violations[0].actual)
        self.assertIn("v_thru", r_fail.violations[0].detail)

        # Replace with L1-L2 blind via -> stub = 0.0000 mm -> PASS!
        v_blind = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=8, diameter_mil=16, record_id="v_blind", via_type="BLIND", rule_name="L1-L2")
        r_pass = evaluate(_a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}), _ctx(_board_6l(tracks=[t_top, t_in1], vias=[v_blind]), rt))
        self.assertEqual(r_pass.verdict, Verdict.PASS)
        self.assertIn("0.0000 mm", r_pass.evidence)

    def test_single_connected_layer_returns_unverifiable(self):
        t_top = PcbTrack(net="HS_P", layer_id=1, width_mil=6, x1=100, y1=300, x2=300, y2=300, record_id="t1")
        v_tp = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=10, diameter_mil=20, record_id="v_tp", via_type="NORMAL", rule_name="")
        r = evaluate(_a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}), _ctx(_board_6l(tracks=[t_top], vias=[v_tp]), _six_layer_stackup_runtime()))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_pad_rectangle_and_arc_midpoint_connectivity_are_exact(self):
        t_top = PcbTrack(net="HS_P", layer_id=1, width_mil=6, x1=100, y1=300, x2=300, y2=300, record_id="t1")
        v_thru = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=10, diameter_mil=20, record_id="v_thru", via_type="NORMAL", rule_name="")
        rt = _six_layer_stackup_runtime()

        # 内层 15 的 20×4 焊盘旋转 90°（竖放）中心在 x=315：到过孔中心矩形距离 13 mil > 过孔半径 10 mil，
        # 实际不相连；旧外接圆半径 10.198 mil 会把中心距 15 mil 误判为连接，从而把无证据误报成残桩 FAIL。
        pad = PcbPad("U1", "1", "HS_P", 315.0, 300.0, 20.0, 4.0, 15, angle_deg=90.0)
        b_pad = _board_6l(tracks=[t_top], vias=[v_thru])
        b_pad.pads = [pad]
        r_pad = evaluate(_a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}), _ctx(b_pad, rt))
        self.assertEqual(r_pad.verdict, Verdict.UNVERIFIABLE, r_pad.evidence)

        # 内层 15 的圆弧以 (300,200) 为圆心、半径 100 mil 扫 180°，中段恰好经过过孔 (300,300)，
        # 两个端点距过孔均为 141 mil。旧代码只看端点会漏判连接层（UNVERIFIABLE），现应识别并给出残桩 FAIL。
        arc = PcbArc("HS_P", 15, 6.0, 300.0, 200.0, 400.0, 200.0, 180.0, "CENT", record_id="arc_mid")
        b_arc = _board_6l(tracks=[t_top], vias=[v_thru])
        b_arc.arcs = [arc]
        r_arc = evaluate(_a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}), _ctx(b_arc, rt))
        self.assertEqual(r_arc.verdict, Verdict.FAIL, r_arc.evidence)
        self.assertIn("1.2375 mm", r_arc.violations[0].actual)

    def test_unknown_layer_or_geometry_copper_marks_via_stub_unverifiable(self):
        t_top = PcbTrack(net="HS_P", layer_id=1, width_mil=6, x1=100, y1=300, x2=300, y2=300, record_id="t1")
        t_in1 = PcbTrack(net="HS_P", layer_id=15, width_mil=6, x1=300, y1=300, x2=500, y2=300, record_id="t2")
        v_blind = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=8, diameter_mil=16, record_id="v_blind", via_type="BLIND", rule_name="L1-L2")
        rt = _six_layer_stackup_runtime()
        params = {"net": "HS_P", "max_stub_mm": 0.3}

        b_base = _board_6l(tracks=[t_top, t_in1], vias=[v_blind])
        r_base = evaluate(_a("pcb_via_stub_max", params), _ctx(b_base, rt))
        self.assertEqual(r_base.verdict, Verdict.PASS, r_base.evidence)

        # 对已知 1/15 两层连接的盲孔而言残桩为 0；但同网存在层或几何未知的走线/圆弧时，
        # 它可能实际落在其它连接层上，不能静默忽略后继续判 PASS，应降级为 UNVERIFIABLE。
        bad_tracks = [
            PcbTrack(
                net="HS_P", layer_id=2, width_mil=6, x1=300, y1=300, x2=500, y2=300,
                record_id="t_geom", source_geometry_known=False,
            ),
            PcbTrack(
                net="HS_P", layer_id=2, width_mil=6, x1=300, y1=300, x2=500, y2=300,
                record_id="t_layer", source_layer_known=False,
            ),
        ]
        for bad in bad_tracks:
            with self.subTest(record_id=bad.record_id):
                b = _board_6l(tracks=[t_top, t_in1, bad], vias=[v_blind])
                r = evaluate(_a("pcb_via_stub_max", params), _ctx(b, rt))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
                self.assertIn("铜层/几何未知", r.note)

        bad_arc = PcbArc(
            net="HS_P", layer_id=2, width_mil=6, x1=300, y1=300, x2=500, y2=300,
            angle_deg=30.0, arc_type="DOT", record_id="a_layer", source_layer_known=False,
        )
        b_arc = _board_6l(tracks=[t_top, t_in1], vias=[v_blind])
        b_arc.arcs = [bad_arc]
        r_arc = evaluate(_a("pcb_via_stub_max", params), _ctx(b_arc, rt))
        self.assertEqual(r_arc.verdict, Verdict.UNVERIFIABLE, r_arc.evidence)
        self.assertIn("铜层/几何未知", r_arc.note)

    def test_through_hole_pad_span_counts_all_via_contacts(self):
        t_top = PcbTrack(net="HS_P", layer_id=1, width_mil=6, x1=100, y1=300, x2=300, y2=300, record_id="t1")
        v_blind = PcbVia(net="HS_P", x_mil=300, y_mil=300, hole_mil=8, diameter_mil=16, record_id="v_blind", via_type="BLIND", rule_name="L1-L2")
        board = _board_6l(tracks=[t_top], vias=[v_blind])
        board.pads = [PcbPad("J1", "1", "HS_P", 300.0, 300.0, 60.0, 60.0, 1, hole_mil=40.0)]
        r = evaluate(
            _a("pcb_via_stub_max", {"net": "HS_P", "max_stub_mm": 0.3}),
            _ctx(board, _six_layer_stackup_runtime()),
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)
        self.assertIn("0.0000 mm", r.evidence)

    def test_blind_via_only_terminates_contacted_layers_for_stub(self):
        t = PcbTrack(net="HS_P", layer_id=16, width_mil=6, x1=100, y1=300, x2=600, y2=300, record_id="t1")
        v = PcbVia(
            net="HS_P", x_mil=600, y_mil=300, hole_mil=8, diameter_mil=16,
            record_id="v1", via_type="BLIND", rule_name="L1-L2",
        )
        r = evaluate(
            _a("pcb_stub_trace_max_length", {"nets": ["HS_P"], "max_stub_mm": 0.3}),
            _ctx(_board_6l(tracks=[t], vias=[v])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)


class TestPcbSignalLayerReferenceAdjacent(unittest.TestCase):
    def test_pass_with_gnd_planes_and_fail_when_missing_or_dielectric_too_thick(self):
        # 6-layer S-G-S-S-G-S: In1(15)=GND, In4(18)=GND -> Top(1), In2(16), In3(17), Bot(2) ALL adjacent to GND!
        # Wait: Core1 between In1(15) and In2(16) is 0.40 mm; Prepreg1 between Top(1) and In1(15) is 0.15 mm.
        pours = [
            PcbPour(net="GND", layer_id=15, name="P_IN1"),
            PcbPour(net="GND", layer_id=18, name="P_IN4"),
        ]
        board = _board_6l(pours=pours)
        rt = _six_layer_stackup_runtime(d1_mm=0.15, core1_mm=0.22, core2_mm=0.22, d5_mm=0.15)

        r_pass = evaluate(
            _a("pcb_signal_layer_reference_adjacent", {"signal_layer_ids": [1, 16, 17, 2], "reference_nets": ["GND"], "max_dielectric_mm": 0.25}),
            _ctx(board, rt),
        )
        self.assertEqual(r_pass.verdict, Verdict.PASS)

        # Make Core1 too thick (0.45 mm > 0.25 mm) -> Inner2(16) fails!
        rt_thick = _six_layer_stackup_runtime(d1_mm=0.15, core1_mm=0.45, core2_mm=0.22, d5_mm=0.15)
        r_fail_diel = evaluate(
            _a("pcb_signal_layer_reference_adjacent", {"signal_layer_ids": [16, 17], "reference_nets": ["GND"], "max_dielectric_mm": 0.25}),
            _ctx(board, rt_thick),
        )
        self.assertEqual(r_fail_diel.verdict, Verdict.FAIL)
        self.assertEqual(len(r_fail_diel.violations), 1)
        self.assertIn("Inner2", r_fail_diel.violations[0].detail)

        # Remove Inner4(18) GND pour -> Inner3(17) and Bottom(2) have NO adjacent GND plane -> FAIL!
        board_no_in4 = _board_6l(pours=[PcbPour(net="GND", layer_id=15, name="P_IN1")])
        r_fail_plane = evaluate(
            _a("pcb_signal_layer_reference_adjacent", {"signal_layer_ids": [17], "reference_nets": ["GND"]}),
            _ctx(board_no_in4, rt),
        )
        self.assertEqual(r_fail_plane.verdict, Verdict.FAIL)
        self.assertIn("Inner3", r_fail_plane.violations[0].detail)


class TestPcbViaTrackClearance(unittest.TestCase):
    def test_respects_blind_via_span_and_unused_inner_layers(self):
        # Track on Inner2(16) along y=100, width=8 mil (half=4 mil)
        tr = PcbTrack(net="HS_P", layer_id=16, width_mil=8, x1=0, y1=100, x2=400, y2=100, record_id="tr_in2")
        # Via at (200, 118), dia=20 mil (radius=10 mil) -> center dist=18 mil -> copper edge gap = 18 - 10 - 4 = 4 mil = 0.1016 mm
        v_thru = PcbVia(net="GND", x_mil=200, y_mil=118, hole_mil=10, diameter_mil=20, record_id="v_close", via_type="NORMAL", rule_name="")
        r_fail = evaluate(
            _a("pcb_via_track_clearance", {"via_net": "GND", "track_net": "HS_P", "min_clearance_mm": 0.20, "layer_ids": [16]}),
            _ctx(_board_6l(tracks=[tr], vias=[v_thru])),
        )
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertIn("0.1016 mm", r_fail.violations[0].actual)
        self.assertIn("v_close", r_fail.violations[0].detail)

        # Same coordinate but blind via L1-L2 (only touches 1, 15 — does NOT touch Inner2=16!) + safe via far away -> PASS!
        v_blind_above = PcbVia(net="GND", x_mil=200, y_mil=118, hole_mil=8, diameter_mil=16, record_id="v_blind", via_type="BLIND", rule_name="L1-L2")
        v_far = PcbVia(net="GND", x_mil=200, y_mil=160, hole_mil=10, diameter_mil=20, record_id="v_far", via_type="NORMAL", rule_name="")
        r_pass = evaluate(
            _a("pcb_via_track_clearance", {"via_net": "GND", "track_net": "HS_P", "min_clearance_mm": 0.20, "layer_ids": [16]}),
            _ctx(_board_6l(tracks=[tr], vias=[v_blind_above, v_far])),
        )
        self.assertEqual(r_pass.verdict, Verdict.PASS)

    def test_spec_and_param_validation_for_all_four_new_kinds(self):
        new_kinds = [
            "pcb_diff_pair_length_match",
            "pcb_via_stub_max",
            "pcb_signal_layer_reference_adjacent",
            "pcb_via_track_clearance",
        ]
        reg = set(available_kinds())
        for k in new_kinds:
            self.assertIn(k, reg)
            self.assertIn(k, KIND_SPECS)
            self.assertIn(k, PARAM_TYPES)
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(check_param_types(k, ex["params"]), [], k)
            self.assertEqual(evaluate(_a(k, {}), _ctx(_board_6l(), _six_layer_stackup_runtime())).verdict, Verdict.ERROR)


class TestSixLayerCaseEndToEnd(unittest.TestCase):
    CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "six-layer-hs")

    def test_case_baseline_archived_runtime_and_offline_degradation(self):
        from assertboard.engine import run_case

        rep_archived = run_case(self.CASE)
        self.assertEqual(rep_archived.summary, {"total": 24, "pass": 24, "fail": 0, "unverifiable": 0, "error": 0})

        rt_off = RuntimeEvidence(available=False, reason="offline test")
        rep_offline = run_case(self.CASE, runtime_evidence=rt_off)
        self.assertEqual(rep_offline.summary, {"total": 24, "pass": 22, "fail": 0, "unverifiable": 2, "error": 0})

    def test_case_six_layer_defect_injection_8_of_8_zero_false_alarm(self):
        import tempfile
        from assertboard.inject import run_study

        with tempfile.TemporaryDirectory() as work:
            st = run_study(self.CASE, work)
        s = st["summary"]
        self.assertEqual(s["injected"], 8)
        self.assertEqual(s["detected"], 8)
        self.assertEqual(s.get("false_alarm_in_control") or [], [])


if __name__ == "__main__":
    unittest.main()
