"""八层高速板 + 圆弧蛇形等长 + 工程制造/测试 7 类新增断言单元测试与端到端回归。"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.pcb import (  # noqa: E402
    PcbArc,
    PcbBoard,
    PcbComponent,
    PcbKeepout,
    PcbPad,
    PcbPour,
    PcbSilkMark,
    PcbTrack,
    PcbVia,
)
from assertboard.evidence.runtime import RuntimeEvidence  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402


def _a(kind: str, params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict({"id": aid, "kind": kind, "description": "test", "params": params})


def _board_8l(
    *,
    tracks=None,
    arcs=None,
    vias=None,
    pads=None,
    components=None,
    pours=None,
    filled_pours=None,
    keepouts=None,
    silk_marks=None,
    unmodeled=None,
    blinds=None,
) -> PcbBoard:
    b = PcbBoard(path="mock8l.epcb2")
    b.copper_layer_ids = {1, 2, 15, 16, 17, 18, 19, 20}
    b.copper_layers = ["TOP", "SIGNAL", "SIGNAL", "SIGNAL", "SIGNAL", "SIGNAL", "SIGNAL", "BOTTOM"]
    b.inner_copper_order = [15, 16, 17, 18, 19, 20]
    b.layer_names = {
        1: "Top Layer", 15: "Inner1", 16: "Inner2", 17: "Inner3",
        18: "Inner4", 19: "Inner5", 20: "Inner6", 2: "Bottom Layer",
    }
    b.tracks = list(tracks or [])
    b.arcs = list(arcs or [])
    b.vias = list(vias or [])
    b.pads = list(pads or [])
    b.components = dict(components or {})
    b.pours = list(pours or [])
    b.filled_pours = dict(filled_pours or {})
    b.keepouts = list(keepouts or [])
    b.silk_marks = list(silk_marks or [])
    b.unmodeled_copper = list(unmodeled or [])
    b.rules["BLIND:blindVia"] = {
        "ruleState": "DEFAULT",
        "ruleContext": {
            "blinds": {
                "content": blinds
                or [
                    {"name": "L1-L3", "staLayerId": 1, "endLayerId": 16},
                    {"name": "L1-L4", "staLayerId": 1, "endLayerId": 17},
                    {"name": "L2-L7", "staLayerId": 15, "endLayerId": 20},
                ]
            }
        },
    }
    return b


def _ctx(board: PcbBoard) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock8l.epcb2")
    ctx._pcb = board
    ctx._pcb_loaded = True
    return ctx


class TestArcMeanderLength(unittest.TestCase):
    def test_pcb_arc_dot_and_cent_exact_length(self):
        # Semicircle DOT arc: chord = 200 mil -> R = 100 mil -> length = pi * 100
        a_dot = PcbArc("HS_P", 16, 6.0, 0.0, 0.0, 0.0, 200.0, 180.0, "DOT", record_id="a1")
        self.assertAlmostEqual(a_dot.length_mil, math.pi * 100.0, places=4)

        # 90-degree CENT arc: center=(0,0), start=(100,0) -> R=100 -> length = pi * 50
        a_cent = PcbArc("HS_P", 16, 6.0, 0.0, 0.0, 100.0, 0.0, 90.0, "CENT", record_id="a2")
        self.assertAlmostEqual(a_cent.length_mil, math.pi * 50.0, places=4)

        # Invalid 0° or 360° -> nan
        self.assertTrue(math.isnan(PcbArc("HS_P", 16, 6.0, 0, 0, 10, 0, 0.0).length_mil))
        self.assertTrue(math.isnan(PcbArc("HS_P", 16, 6.0, 0, 0, 10, 0, 360.0).length_mil))

    def test_net_length_window_and_diff_pair_match_include_modeled_arcs(self):
        # HS_P: straight 400 mil + semicircle arc chord 200 mil (len = 314.159 mil) = 714.159 mil = 18.1396 mm
        # HS_N: straight 714.159 mil = 18.1396 mm -> skew ~ 0 mm!
        tr_p = PcbTrack("HS_P", 16, 6.0, 0.0, 0.0, 0.0, 400.0, record_id="tp")
        arc_p = PcbArc("HS_P", 16, 6.0, 0.0, 400.0, 0.0, 600.0, 180.0, "DOT", record_id="ap")
        tr_n = PcbTrack("HS_N", 16, 6.0, 20.0, 0.0, 20.0, 400.0 + math.pi * 100.0, record_id="tn")
        b = _board_8l(
            tracks=[tr_p, tr_n],
            arcs=[arc_p],
            unmodeled=[{"type": "ARC", "net": "HS_P", "layer_id": 16, "id": "ap", "modeled_arc": True}],
        )
        r_win = evaluate(_a("pcb_net_length_window", {"net": "HS_P", "range_mm": [18.0, 18.3]}), _ctx(b))
        self.assertEqual(r_win.verdict, Verdict.PASS, r_win.evidence)
        self.assertIn("含 1 段圆弧", r_win.evidence)

        r_dp = evaluate(
            _a("pcb_diff_pair_length_match", {"positive_net": "HS_P", "negative_net": "HS_N", "max_skew_mm": 0.05}),
            _ctx(b),
        )
        self.assertEqual(r_dp.verdict, Verdict.PASS, r_dp.evidence)

        # Unmodeled arc (without modeled_arc=True) still conservatively degrades to UNVERIFIABLE
        b_unm = _board_8l(
            tracks=[tr_p, tr_n],
            unmodeled=[{"type": "ARC", "net": "HS_P", "layer_id": 16, "id": "raw_arc"}],
        )
        r_unv = evaluate(
            _a("pcb_diff_pair_length_match", {"positive_net": "HS_P", "negative_net": "HS_N", "max_skew_mm": 0.5}),
            _ctx(b_unm),
        )
        self.assertEqual(r_unv.verdict, Verdict.UNVERIFIABLE)


class TestParallelCrosstalk3W(unittest.TestCase):
    def test_3w_pass_fail_and_short_run_ignored(self):
        # Width = 6 mil -> 3W center >= 18 mil
        t_a = PcbTrack("CLK_A", 19, 6.0, 100.0, 0.0, 100.0, 400.0, record_id="ta")  # 10.16 mm
        t_b_ok = PcbTrack("CLK_B", 19, 6.0, 120.0, 0.0, 120.0, 400.0, record_id="tb_ok")  # 20 mil = 3.33W
        r_ok = evaluate(
            _a("pcb_parallel_crosstalk_3w", {"nets": ["CLK_A", "CLK_B"], "min_parallel_run_mm": 2.0, "layer_ids": [19]}),
            _ctx(_board_8l(tracks=[t_a, t_b_ok])),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        t_b_bad = PcbTrack("CLK_B", 19, 6.0, 112.0, 0.0, 112.0, 400.0, record_id="tb_bad")  # 12 mil = 2W < 3W
        r_bad = evaluate(
            _a("pcb_parallel_crosstalk_3w", {"nets": ["CLK_A", "CLK_B"], "min_parallel_run_mm": 2.0, "layer_ids": [19]}),
            _ctx(_board_8l(tracks=[t_a, t_b_bad])),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertIn("2.00W", r_bad.violations[0].actual)

        # Short overlap (40 mil = 1.016 mm < 2.0 mm) ignored -> PASS
        t_b_short = PcbTrack("CLK_B", 19, 6.0, 112.0, 0.0, 112.0, 40.0, record_id="tb_short")
        r_short = evaluate(
            _a("pcb_parallel_crosstalk_3w", {"nets": ["CLK_A", "CLK_B"], "min_parallel_run_mm": 2.0, "layer_ids": [19]}),
            _ctx(_board_8l(tracks=[t_a, t_b_short])),
        )
        self.assertEqual(r_short.verdict, Verdict.PASS)


class TestDiffPairCouplingAndSplit(unittest.TestCase):
    def test_coupling_window_and_plane_split(self):
        tp = PcbTrack("HS_P", 16, 6.0, 200.0, 100.0, 200.0, 600.0, record_id="tp")
        tn_ok = PcbTrack("HS_N", 16, 6.0, 212.0, 100.0, 212.0, 600.0, record_id="tn_ok")  # edge gap = 6 mil = 0.1524 mm
        pour = PcbPour(net="GND", layer_id=15, record_id="p_gnd", has_fill_record=True)
        # Solid POURED in 10-mil units: x=[10..40], y=[5..70] -> covers 100..400 x 50..700 mil
        solid_fill = [[[10.0, 5.0, "L", 40.0, 5.0, 40.0, 70.0, 10.0, 70.0, 10.0, 5.0]]]

        params = {
            "positive_net": "HS_P", "negative_net": "HS_N", "gap_range_mm": [0.12, 0.25],
            "layer_ids": [16], "reference_net": "GND", "reference_layer_id": 15, "max_split_gap_mm": 0.20,
        }
        r_ok = evaluate(_a("pcb_diff_pair_coupling_and_split", params), _ctx(_board_8l(tracks=[tp, tn_ok], pours=[pour], filled_pours={"p_gnd": solid_fill})))
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Too wide coupling gap (edge = 24 mil = 0.61 mm > 0.25 mm) -> FAIL
        tn_wide = PcbTrack("HS_N", 16, 6.0, 230.0, 100.0, 230.0, 600.0, record_id="tn_wide")
        r_wide = evaluate(_a("pcb_diff_pair_coupling_and_split", params), _ctx(_board_8l(tracks=[tp, tn_wide], pours=[pour], filled_pours={"p_gnd": solid_fill})))
        self.assertEqual(r_wide.verdict, Verdict.FAIL)

        # Plane split cutout (10-mil units: y=[30..35] -> 50 mil = 1.27 mm > 0.20 mm) -> FAIL
        split_fill = [[
            [10.0, 5.0, "L", 40.0, 5.0, 40.0, 70.0, 10.0, 70.0, 10.0, 5.0],
            [15.0, 30.0, "L", 30.0, 30.0, 30.0, 35.0, 15.0, 35.0, 15.0, 30.0],
        ]]
        r_split = evaluate(_a("pcb_diff_pair_coupling_and_split", params), _ctx(_board_8l(tracks=[tp, tn_ok], pours=[pour], filled_pours={"p_gnd": split_fill})))
        self.assertEqual(r_split.verdict, Verdict.FAIL)
        self.assertTrue(any("跨参考分割缺口" in v.actual for v in r_split.violations))


class TestPowerViaArray(unittest.TestCase):
    def test_count_span_radius_and_current_budget(self):
        u1 = PcbComponent("U1", 500.0, 500.0, 0.0, 1)
        vias = [PcbVia("VCC", 480.0 + i * 10, 500.0, 12.0, 24.0, f"vp{i}", "BLIND", "L1-L4") for i in range(4)]
        params = {
            "net": "VCC", "required_layer_ids": [1, 17], "min_via_count": 4,
            "around_designator": "U1", "radius_mm": 5.0,
            "current_per_via_a": 0.5, "min_total_current_a": 2.0,
        }
        r_ok = evaluate(_a("pcb_power_via_array", params), _ctx(_board_8l(components={"U1": u1}, vias=vias)))
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Change 1 via to L1-L3 (does not reach Inner3=17) -> only 3 valid -> FAIL
        vias_bad = list(vias[:-1]) + [PcbVia("VCC", 510.0, 500.0, 12.0, 24.0, "vp3", "BLIND", "L1-L3")]
        r_bad = evaluate(_a("pcb_power_via_array", params), _ctx(_board_8l(components={"U1": u1}, vias=vias_bad)))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertEqual(len(r_bad.violations), 2)  # count + current budget both violated

    def test_power_via_array_negative_drill_via_is_unverifiable(self):
        u1 = PcbComponent("U1", 500.0, 500.0, 0.0, 1)
        vias = [PcbVia("VCC", 480.0 + i * 10, 500.0, 12.0, 24.0, f"vp{i}", "BLIND", "L1-L4") for i in range(4)]
        vias.append(PcbVia("VCC", 530.0, 500.0, -12.0, 24.0, "vp_bad", "BLIND", "L1-L4"))
        params = {"net": "VCC", "required_layer_ids": [1, 17], "min_via_count": 4, "min_hole_mm": 0.2}
        r = evaluate(_a("pcb_power_via_array", params), _ctx(_board_8l(components={"U1": u1}, vias=vias)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_power_via_array_rejects_duplicate_required_layer_ids(self):
        params = {"net": "VCC", "required_layer_ids": [1, 1], "min_via_count": 2}
        r = evaluate(_a("pcb_power_via_array", params), _ctx(_board_8l()))
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("不重复", r.note)


class TestSilkscreenPin1Marker(unittest.TestCase):
    def test_visible_refdes_and_pin1_marker(self):
        u1 = PcbComponent("U1", 500.0, 500.0, 0.0, 1, designator_visible=True, designator_layer_id=3)
        p1 = PcbPad("U1", "1", "VCC", 450.0, 500.0, 30.0, 30.0, 1)
        mark = PcbSilkMark(layer_id=3, kind="string", x_mil=430.0, y_mil=485.0, text="1", record_id="s1")
        r_ok = evaluate(
            _a("pcb_silkscreen_pin1_marker", {"designators": ["U1"], "marker_max_distance_mm": 2.0}),
            _ctx(_board_8l(components={"U1": u1}, pads=[p1], silk_marks=[mark])),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Hide refdes and remove small marker (only huge 10mm outline exists) -> FAIL (2 violations)
        u1_hid = PcbComponent("U1", 500.0, 500.0, 0.0, 1, designator_visible=False, designator_layer_id=3)
        big_box = PcbSilkMark(layer_id=3, kind="poly", x_mil=450.0, y_mil=500.0, points=((300.0, 300.0), (700.0, 700.0)))
        r_bad = evaluate(
            _a("pcb_silkscreen_pin1_marker", {"designators": ["U1"], "marker_max_distance_mm": 2.0}),
            _ctx(_board_8l(components={"U1": u1_hid}, pads=[p1], silk_marks=[big_box])),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertEqual(len(r_bad.violations), 2)


class TestTestpointCoverage(unittest.TestCase):
    def test_tp_prefix_and_outer_pad_fallback(self):
        pads = [
            PcbPad("TP1", "1", "VCC", 100.0, 100.0, 40.0, 40.0, 1),
            PcbPad("TP2", "1", "GND", 200.0, 100.0, 40.0, 40.0, 2),
            PcbPad("J1", "1", "SIG", 300.0, 100.0, 50.0, 50.0, 1),
        ]
        # Only TP prefix -> SIG missing -> FAIL
        r_miss = evaluate(
            _a("pcb_testpoint_coverage", {"required_nets": ["VCC", "GND", "SIG"], "min_coverage_ratio": 1.0}),
            _ctx(_board_8l(pads=pads)),
        )
        self.assertEqual(r_miss.verdict, Verdict.FAIL)

        # Allow outer probe pad >= 1.0 mm (50 mil = 1.27 mm) -> 100% PASS
        r_ok = evaluate(
            _a("pcb_testpoint_coverage", {"required_nets": ["VCC", "GND", "SIG"], "allow_outer_pad_diameter_mm": 1.0}),
            _ctx(_board_8l(pads=pads)),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Bottom-only filter excludes TP1 (layer 1) -> FAIL
        r_bot = evaluate(
            _a("pcb_testpoint_coverage", {"required_nets": ["VCC", "GND"], "required_side": "BOTTOM"}),
            _ctx(_board_8l(pads=pads)),
        )
        self.assertEqual(r_bot.verdict, Verdict.FAIL)


class TestThermalViaArray(unittest.TestCase):
    def test_thermal_vias_count_span_and_wicking_limit(self):
        u1 = PcbComponent("U1", 500.0, 500.0, 0.0, 1)
        ep = PcbPad("U1", "EP", "GND", 500.0, 500.0, 120.0, 120.0, 1)
        vias = [
            PcbVia("GND", 480.0, 480.0, 11.8, 22.0, "vt1", "NORMAL", ""),
            PcbVia("GND", 520.0, 480.0, 11.8, 22.0, "vt2", "NORMAL", ""),
            PcbVia("GND", 480.0, 520.0, 11.8, 22.0, "vt3", "NORMAL", ""),
            PcbVia("GND", 520.0, 520.0, 11.8, 22.0, "vt4", "NORMAL", ""),
        ]
        params = {"designator": "U1", "thermal_net": "GND", "min_via_count": 4, "max_hole_mm": 0.35}
        r_ok = evaluate(_a("pcb_thermal_via_array", params), _ctx(_board_8l(components={"U1": u1}, pads=[ep], vias=vias)))
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Enlarge 1 via hole to 18 mil (0.457 mm > 0.35 mm) -> FAIL
        vias_wick = list(vias[:-1]) + [PcbVia("GND", 520.0, 520.0, 18.0, 28.0, "vt4", "NORMAL", "")]
        r_wick = evaluate(_a("pcb_thermal_via_array", params), _ctx(_board_8l(components={"U1": u1}, pads=[ep], vias=vias_wick)))
        self.assertEqual(r_wick.verdict, Verdict.FAIL)
        self.assertTrue(any("漏锡" in v.detail for v in r_wick.violations))


class TestKeepoutZoneClear(unittest.TestCase):
    def test_prohibit_region_catches_component_via_track_pour_and_respects_exempt(self):
        ko = PcbKeepout(
            record_id="ko1",
            name="ANT_KO",
            layer_id=12,
            prohibit_types=("COMPONENT", "VIA", "TRACK", "COPPER"),
            polygons=[[(1000.0, 1000.0), (1400.0, 1000.0), (1400.0, 1400.0), (1000.0, 1400.0)]],
        )
        r_clean = evaluate(_a("pcb_keepout_zone_clear", {"zone_names": ["ANT_KO"]}), _ctx(_board_8l(keepouts=[ko])))
        self.assertEqual(r_clean.verdict, Verdict.PASS)

        # Intrude component, via, track, and pour simultaneously -> 4 violations
        comp = PcbComponent("C9", 1200.0, 1200.0, 0.0, 1)
        via = PcbVia("GND", 1150.0, 1150.0, 10.0, 20.0, "v_in", "NORMAL", "")
        tr = PcbTrack("SIG", 1, 6.0, 900.0, 1200.0, 1500.0, 1200.0, record_id="tr_in")
        pour = PcbPour("GND", 15, [[(1100.0, 1100.0), (1300.0, 1100.0), (1300.0, 1300.0), (1100.0, 1300.0)]], name="P_IN")
        b_bad = _board_8l(keepouts=[ko], components={"C9": comp}, vias=[via], tracks=[tr], pours=[pour])
        r_bad = evaluate(_a("pcb_keepout_zone_clear", {"zone_names": ["ANT_KO"]}), _ctx(b_bad))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertEqual(len(r_bad.violations), 4)

        # Explicit rectangle zone with exemptions -> PASS
        r_ex = evaluate(
            _a("pcb_keepout_zone_clear", {
                "zones": [{"name": "Z1", "x_min_mm": 25.4, "y_min_mm": 25.4, "x_max_mm": 35.56, "y_max_mm": 35.56}],
                "exempt_designators": ["C9"],
                "exempt_nets": ["GND", "SIG"],
            }),
            _ctx(b_bad),
        )
        self.assertEqual(r_ex.verdict, Verdict.PASS)

    def test_all_7_new_kinds_specs_and_errors(self):
        new_kinds = [
            "pcb_parallel_crosstalk_3w",
            "pcb_diff_pair_coupling_and_split",
            "pcb_power_via_array",
            "pcb_silkscreen_pin1_marker",
            "pcb_testpoint_coverage",
            "pcb_thermal_via_array",
            "pcb_keepout_zone_clear",
        ]
        reg = set(available_kinds())
        for k in new_kinds:
            self.assertIn(k, reg)
            self.assertIn(k, KIND_SPECS)
            self.assertIn(k, PARAM_TYPES)
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(check_param_types(k, ex["params"]), [], k)


class TestEightLayerCaseEndToEnd(unittest.TestCase):
    CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "eight-layer-hs")

    def test_eight_layer_case_archived_25_of_25_and_offline_degradation(self):
        from assertboard.engine import run_case

        rep = run_case(self.CASE)
        self.assertEqual(rep.summary, {"total": 25, "pass": 25, "fail": 0, "unverifiable": 0, "error": 0})

        rep_off = run_case(self.CASE, runtime_evidence=RuntimeEvidence(available=False, reason="off"))
        self.assertEqual(rep_off.summary, {"total": 25, "pass": 22, "fail": 0, "unverifiable": 3, "error": 0})

    def test_eight_layer_defect_injection_10_of_10_zero_false_alarm(self):
        from assertboard.inject import run_study

        with tempfile.TemporaryDirectory() as work:
            st = run_study(self.CASE, work)
        s = st["summary"]
        self.assertEqual(s["injected"], 10)
        self.assertEqual(s["detected"], 10)
        self.assertEqual(s.get("false_alarm_in_control") or [], [])


if __name__ == "__main__":
    unittest.main()
