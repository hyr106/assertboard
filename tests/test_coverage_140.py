"""140 类断言覆盖扩展（第 121–140 类）逐类正反例测试。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import (  # noqa: E402
    PcbArc,
    PcbBoard,
    PcbPad,
    PcbPour,
    PcbSilkMark,
    PcbTrack,
    PcbVia,
)
from assertboard.evidence.production import BomRow, CplRow  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402


def _a(kind: str, params: dict, aid: str = "T-140") -> Assertion:
    return Assertion(id=aid, kind=kind, description=kind, params=params, source="test")


def _comp(
    des: str,
    pins: dict[str, str] | None = None,
    *,
    value: str = "",
    supplier_part: str = "C1",
    footprint: str = "0603",
    mpn: str = "MPN1",
    device: str = "",
) -> Component:
    return Component(
        unique_id=f"u_{des}_{len(pins or {})}",
        designator=des,
        value=value,
        supplier_part=supplier_part,
        supplier_footprint=footprint,
        footprint_name=footprint,
        device_name=device or des,
        manufacturer="",
        manufacturer_part=mpn,
        part_class="",
        pins={str(k): Pin(number=str(k), name=str(k), net=v) for k, v in (pins or {}).items()},
    )


def _nl(*comps: Component) -> Netlist:
    return Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})


def _board(
    *,
    pads: list | None = None,
    tracks: list | None = None,
    vias: list | None = None,
    arcs: list | None = None,
    pours: list | None = None,
    silk: list | None = None,
    outline: list | None = None,
    outline_has_arc: bool = False,
    copper_layers: list[str] | None = None,
    copper_layer_ids: set[int] | None = None,
    inner_order: list[int] | None = None,
) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = set(copper_layer_ids if copper_layer_ids is not None else {1, 2})
    b.copper_layers = list(copper_layers if copper_layers is not None else ["TOP", "BOTTOM"])
    b.inner_copper_order = list(inner_order or [])
    b.outline_points = list(outline if outline is not None else [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)])
    b.outline_has_arc = outline_has_arc
    b.pads = list(pads or [])
    b.tracks = list(tracks or [])
    b.vias = list(vias or [])
    b.arcs = list(arcs or [])
    b.pours = list(pours or [])
    b.silk_marks = list(silk or [])
    return b


def _ctx(
    nl: Netlist | None = None,
    board: PcbBoard | None = None,
    bom: list | None = None,
    cpl: list | None = None,
    export_dir: str = "",
) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir=export_dir, pcb_path="mock.epcb2" if board else "")
    if nl is not None:
        ctx.netlist = nl
        ctx.netlist_error = ""
    if board is not None:
        ctx._pcb = board
        ctx._pcb_loaded = True
    if bom is not None:
        ctx._bom = bom
    if cpl is not None:
        ctx._cpl = cpl
    return ctx


def _via(net: str, x: float, y: float, hole: float = 10.0, dia: float = 20.0, rid: str = "v1") -> PcbVia:
    return PcbVia(
        net=net, x_mil=x, y_mil=y, hole_mil=hole, diameter_mil=dia,
        record_id=rid, via_type="NORMAL", rule_name="",
    )


class TestNetlistCoverage(unittest.TestCase):
    def test_component_attribute_present(self):
        ok = _ctx(_nl(
            _comp("R1", value="10kΩ", mpn="", footprint="0603", supplier_part="C1"),
            _comp("U1", value="", mpn="LM555", footprint="SOP8", supplier_part="C2"),
        ))
        self.assertEqual(evaluate(_a("component_attribute_present", {"fields": ["value_or_mpn", "footprint", "lcsc"]}), ok).verdict, Verdict.PASS)

        bad = _ctx(_nl(_comp("U1", value="", mpn="", footprint="", supplier_part="")))
        r = evaluate(_a("component_attribute_present", {"fields": ["value_or_mpn", "footprint", "lcsc"]}), bad)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertGreaterEqual(len(r.violations), 2)

        explicit = evaluate(_a("component_attribute_present", {"designators": ["R9"]}), ok)
        self.assertEqual(explicit.verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("component_attribute_present", {}), _ctx(_nl())).verdict, Verdict.UNVERIFIABLE)

    def test_pins_common_net(self):
        nl = _nl(
            _comp("U1", {"8": "I2C_SDA", "9": "I2C_SDA"}),
            _comp("R3", {"1": "I2C_SDA", "2": "3V3"}),
        )
        params = {"pins": ["U1.8", "U1.9", "R3.1"], "expected_net": "I2C_SDA"}
        self.assertEqual(evaluate(_a("pins_common_net", params), _ctx(nl)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pins_common_net", {**params, "expected_net": "SDA2"}), _ctx(nl)).verdict, Verdict.FAIL)

        bad = _ctx(_nl(_comp("U1", {"8": "I2C_SDA", "9": "I2C_SCL"})))
        self.assertEqual(evaluate(_a("pins_common_net", {"pins": ["U1.8", "U1.9"]}), bad).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pins_common_net", {"pins": ["U1.8", "U1.7"]}), bad).verdict, Verdict.FAIL)

    def test_component_value_parseable(self):
        ok = _ctx(_nl(
            _comp("R1", value="10kΩ"), _comp("C1", value="100nF"), _comp("L1", value="4.7uH"),
        ))
        self.assertEqual(evaluate(_a("component_value_parseable", {}), ok).verdict, Verdict.PASS)

        bad = _ctx(_nl(_comp("R1", value="abc"), _comp("C1", value="")))
        r = evaluate(_a("component_value_parseable", {}), bad)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 2)

        self.assertEqual(evaluate(_a("component_value_parseable", {}), _ctx(_nl(_comp("U1", value="")))).verdict, Verdict.UNVERIFIABLE)

    def test_component_value_parseable_missing_explicit_designator_fails(self):
        ctx = _ctx(_nl(_comp("R1", value="10kΩ")))
        r = evaluate(_a("component_value_parseable", {"designators": ["R1", "R9"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual([v.designator for v in r.violations], ["R9"])
        r2 = evaluate(_a("component_value_parseable", {"designators": ["R9"]}), ctx)
        self.assertEqual(r2.verdict, Verdict.FAIL)

    def test_led_current_limit_resistor(self):
        ok = _ctx(_nl(
            _comp("LED1", {"1": "LED_A", "2": "GND"}, value="LED", device="LED"),
            _comp("R1", {"1": "LED_A", "2": "3V3"}, value="1kΩ"),
            _comp("J1", {"1": "3V3"}, value="PWR"),
        ))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {}), ok).verdict, Verdict.PASS)

        parallel = _ctx(_nl(
            _comp("LED1", {"1": "LED_A", "2": "GND"}, value="LED", device="LED"),
            _comp("R1", {"1": "LED_A", "2": "GND"}, value="1kΩ"),
        ))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {}), parallel).verdict, Verdict.FAIL)

        # 单端悬空：LED 直接跨 3V3/GND，R1 一端挂 3V3、另一端连到孤立网络 LED_A。
        # 电阻没有形成到 LED 的串联通路，不能判 PASS。
        dangling = _ctx(_nl(
            _comp("LED1", {"1": "3V3", "2": "GND"}, value="LED", device="LED"),
            _comp("R1", {"1": "3V3", "2": "LED_A"}, value="1kΩ"),
            _comp("J1", {"1": "3V3"}, value="PWR"),
        ))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {}), dangling).verdict, Verdict.FAIL)

        # 驱动端网络只有 MCU 引脚 + 电阻引脚，也属于有效串联
        gpio = _ctx(_nl(
            _comp("LED1", {"1": "LED_A", "2": "GND"}, value="LED", device="LED"),
            _comp("R1", {"1": "LED_A", "2": "GPIO1"}, value="1kΩ"),
            _comp("U1", {"1": "GPIO1"}, value="MCU"),
        ))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {}), gpio).verdict, Verdict.PASS)

        no_led = _ctx(_nl(_comp("R1", value="1kΩ")))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {}), no_led).verdict, Verdict.UNVERIFIABLE)

        exempt = _ctx(_nl(_comp("LED1", {"1": "LED_A", "2": "GND"}, value="LED", device="LED")))
        self.assertEqual(evaluate(_a("led_current_limit_resistor", {"designators": ["LED1"], "exempt_designators": ["LED1"]}), exempt).verdict, Verdict.UNVERIFIABLE)

    def test_netlist_designators_valid(self):
        ok = _ctx(_nl(_comp("U1", {"1": "A"}), _comp("R1", {"1": "A"})))
        self.assertEqual(evaluate(_a("netlist_designators_valid", {}), ok).verdict, Verdict.PASS)

        bad = _ctx(_nl(_comp("U1", {"1": "A"}), _comp("R?", {"1": "A"}), _comp("r1", {"1": "A"}), _comp("R1", {"1": "A"}), _comp("C", {"1": "A"})))
        r = evaluate(_a("netlist_designators_valid", {}), bad)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertGreaterEqual(len(r.violations), 3)

        relaxed = evaluate(_a("netlist_designators_valid", {"require_annotated": False, "exempt_designators": ["R?"]}), _ctx(_nl(_comp("C", {"1": "A"}))))
        self.assertEqual(relaxed.verdict, Verdict.PASS)


class TestPcbGeometryCoverage(unittest.TestCase):
    def test_pcb_track_pad_clearance(self):
        track = PcbTrack("SIG", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")
        pad = PcbPad("U1", "1", "GND", 100.0, 30.0, 20.0, 20.0, 1)
        b = _board(tracks=[track], pads=[pad])
        # gap = 30 - 10 - 5 = 15 mil = 0.381 mm
        self.assertEqual(evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2}), _ctx(_nl(_comp("U1", {"1": "GND"})), b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.5}), _ctx(_nl(_comp("U1", {"1": "GND"})), b)).verdict, Verdict.FAIL)

        same_net = PcbPad("U1", "1", "SIG", 100.0, 12.0, 20.0, 20.0, 1)
        b2 = _board(tracks=[track], pads=[same_net])
        self.assertEqual(evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.5}), _ctx(board=b2)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.5, "same_net_exempt": False}), _ctx(board=b2)).verdict, Verdict.FAIL)

    def test_pcb_via_pad_clearance(self):
        via = _via("SIG", 0.0, 0.0, hole=10.0, dia=20.0)
        pad = PcbPad("U1", "1", "GND", 40.0, 0.0, 20.0, 20.0, 1)
        b = _board(vias=[via], pads=[pad])
        # gap = 40 - 10 - 10 = 20 mil = 0.508 mm
        self.assertEqual(evaluate(_a("pcb_via_pad_clearance", {"min_clearance_mm": 0.3}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_via_pad_clearance", {"min_clearance_mm": 0.6}), _ctx(board=b)).verdict, Verdict.FAIL)

        same = PcbPad("U1", "1", "SIG", 40.0, 0.0, 20.0, 20.0, 1)
        self.assertEqual(evaluate(_a("pcb_via_pad_clearance", {"min_clearance_mm": 0.6}), _ctx(board=_board(vias=[via], pads=[same]))).verdict, Verdict.PASS)

    def test_pcb_hole_to_hole_clearance(self):
        b = _board(vias=[_via("A", 0.0, 0.0, 20.0, 30.0, "v1"), _via("B", 40.0, 0.0, 20.0, 30.0, "v2")])
        # gap = 40 - 10 - 10 = 20 mil = 0.508 mm
        self.assertEqual(evaluate(_a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.3}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.6}), _ctx(board=b)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.3}), _ctx(board=_board(vias=[_via("A", 0, 0, 20, 30)]))).verdict, Verdict.UNVERIFIABLE)

    def test_pcb_pad_annular_ring(self):
        p_ok = PcbPad("U1", "1", "GND", 0.0, 0.0, 60.0, 60.0, 12, hole_mil=40.0)
        # ring = (60 - 40) / 2 = 10 mil = 0.254 mm
        self.assertEqual(evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.2}), _ctx(board=_board(pads=[p_ok]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.3}), _ctx(board=_board(pads=[p_ok]))).verdict, Verdict.FAIL)
        smd = PcbPad("R1", "1", "GND", 0.0, 0.0, 20.0, 20.0, 1)
        self.assertEqual(evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.1}), _ctx(board=_board(pads=[smd]))).verdict, Verdict.UNVERIFIABLE)

        slot = PcbPad("J1", "1", "", 0.0, 0.0, 47.244, 78.74, 12, hole_mil=59.055, hole_type="SLOT")
        self.assertEqual(evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.1}), _ctx(board=_board(pads=[slot]))).verdict, Verdict.UNVERIFIABLE)
        r_mix = evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.1}), _ctx(board=_board(pads=[p_ok, slot])))
        self.assertEqual(r_mix.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r_mix.violations, [])

    def test_pcb_pad_annular_ring_negative_drill_is_unverifiable(self):
        p_ok = PcbPad("U1", "1", "GND", 0.0, 0.0, 60.0, 60.0, 12, hole_mil=40.0)
        p_bad = PcbPad("U2", "1", "GND", 100.0, 0.0, 60.0, 60.0, 12, hole_mil=-10.0)
        r = evaluate(_a("pcb_pad_annular_ring", {"min_ring_mm": 0.1}), _ctx(board=_board(pads=[p_ok, p_bad])))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_pcb_track_width_window(self):
        t = PcbTrack("SIG", 1, 10.0, 0.0, 0.0, 100.0, 0.0)  # 0.254 mm
        b = _board(tracks=[t])
        self.assertEqual(evaluate(_a("pcb_track_width_window", {"min_width_mm": 0.2, "max_width_mm": 0.3}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_track_width_window", {"max_width_mm": 0.2}), _ctx(board=b)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_track_width_window", {"min_width_mm": 0.3}), _ctx(board=b)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_track_width_window", {}), _ctx(board=b)).verdict, Verdict.ERROR)

        arc = PcbArc("SIG", 1, 40.0, 0.0, 0.0, 100.0, 0.0, 90.0, record_id="a1")  # 1.016 mm
        self.assertEqual(evaluate(_a("pcb_track_width_window", {"max_width_mm": 0.5}), _ctx(board=_board(arcs=[arc]))).verdict, Verdict.FAIL)

    def test_required_geometry_limits_missing_return_error(self):
        b = _board()
        for kind, params in (
            ("pcb_track_pad_clearance", {}),
            ("pcb_via_pad_clearance", {}),
            ("pcb_hole_to_hole_clearance", {}),
            ("pcb_pad_annular_ring", {}),
            ("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"]}),
            ("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": -1}),
            ("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": 10**400}),
            ("pcb_pad_annular_ring", {"min_ring_mm": 10**400}),
        ):
            r = evaluate(_a(kind, params), _ctx(board=b))
            self.assertEqual(r.verdict, Verdict.ERROR, (kind, params, r.note))
        self.assertEqual(
            evaluate(_a("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": 0}), _ctx(board=b)).verdict,
            Verdict.FAIL,
        )

    def test_extended_param_validators_reject_huge_numbers_without_overflow(self):
        from assertboard.intent_params import (
            antenna_and_crystal_guard_intent_error,
            component_height_zone_intent_error,
            component_rotation_alignment_intent_error,
            keepout_zone_clear_intent_error,
            silkscreen_over_pad_intent_error,
            slot_and_board_cutout_clearance_intent_error,
        )

        huge = 10**400
        box = {"x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 1, "y_max_mm": 1}
        cases = (
            (keepout_zone_clear_intent_error, {"zones": [{**box, "x_max_mm": huge}]}, "有限数值坐标"),
            (silkscreen_over_pad_intent_error, {"margin_mm": huge}, "margin_mm"),
            (slot_and_board_cutout_clearance_intent_error, {"cutouts": [{**box, "x_max_mm": huge}], "min_clearance_mm": 1}, "有限数值坐标"),
            (component_height_zone_intent_error, {"zones": [{**box, "max_height_mm": huge}]}, "有限数值字段"),
            (antenna_and_crystal_guard_intent_error, {"designators": ["Y1"], "margin_mm": huge}, "margin_mm"),
            (component_rotation_alignment_intent_error, {"allowed_angles_deg": [0, huge]}, "allowed_angles_deg"),
            (component_rotation_alignment_intent_error, {"allowed_angles_deg": [0], "tolerance_deg": huge}, "tolerance_deg"),
        )
        for fn, params, needle in cases:
            with self.subTest(fn=fn.__name__, needle=needle):
                self.assertIn(needle, fn(params))

    def test_pcb_net_group_length_match(self):
        t_a = PcbTrack("DQ0", 1, 6.0, 0.0, 0.0, 100.0, 0.0)
        t_b = PcbTrack("DQ1", 1, 6.0, 0.0, 0.0, 180.0, 0.0)  # 80 mil = 2.032 mm 差
        b = _board(tracks=[t_a, t_b])
        self.assertEqual(evaluate(_a("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": 2.5}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": 2.0}), _ctx(board=b)).verdict, Verdict.FAIL)
        r = evaluate(_a("pcb_net_group_length_match", {"nets": ["DQ0", "DQ2"], "max_skew_mm": 2.5}), _ctx(board=b))
        self.assertEqual(r.verdict, Verdict.FAIL)

        arc_bad = PcbArc("DQ0", 1, 6.0, 0.0, 0.0, 50.0, 50.0, 90.0, source_geometry_known=False)
        self.assertEqual(evaluate(_a("pcb_net_group_length_match", {"nets": ["DQ0", "DQ1"], "max_skew_mm": 2.5}), _ctx(board=_board(tracks=[t_a, t_b], arcs=[arc_bad]))).verdict, Verdict.UNVERIFIABLE)

    def test_pcb_net_via_count_limit(self):
        b = _board(vias=[_via("SIG", 0, 0, rid="v1"), _via("SIG", 10, 0, rid="v2"), _via("CLK", 20, 0, rid="v3")])
        self.assertEqual(evaluate(_a("pcb_net_via_count_limit", {"nets": ["SIG", "CLK"], "max_vias": 2}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_net_via_count_limit", {"nets": ["SIG"], "max_vias": 1}), _ctx(board=b)).verdict, Verdict.FAIL)
        # 指定网络在 PCB 上完全不存在时，不能把「0 个过孔」当成 PASS 证据
        self.assertEqual(evaluate(_a("pcb_net_via_count_limit", {"nets": ["GND"], "max_vias": 0}), _ctx(board=b)).verdict, Verdict.UNVERIFIABLE)
        b_gnd = _board(
            pads=[PcbPad("U1", "1", "GND", 0.0, 0.0, 20.0, 20.0, 1)],
            vias=[_via("SIG", 0, 0, rid="v1"), _via("SIG", 10, 0, rid="v2")],
        )
        self.assertEqual(evaluate(_a("pcb_net_via_count_limit", {"nets": ["GND"], "max_vias": 0}), _ctx(board=b_gnd)).verdict, Verdict.PASS)

    def test_pcb_mounting_holes_present(self):
        pads = [
            PcbPad("H1", "1", "", 0.0, 0.0, 250.0, 250.0, 12, hole_mil=120.0),
            PcbPad("H2", "1", "", 500.0, 0.0, 250.0, 250.0, 12, hole_mil=120.0),
            PcbPad("J1", "1", "GND", 100.0, 500.0, 60.0, 60.0, 12, hole_mil=40.0),
        ]
        b = _board(pads=pads)
        self.assertEqual(evaluate(_a("pcb_mounting_holes_present", {"min_count": 2, "min_hole_mm": 2.0}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_mounting_holes_present", {"min_count": 3, "min_hole_mm": 2.0}), _ctx(board=b)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_mounting_holes_present", {"min_count": 2, "designators": ["H1", "H2"]}), _ctx(board=b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_mounting_holes_present", {"min_count": 2, "designators": ["H1", "H9"]}), _ctx(board=b)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_mounting_holes_present", {"min_count": 2, "max_hole_mm": 2.5}), _ctx(board=b)).verdict, Verdict.FAIL)

    def test_pcb_mounting_holes_present_negative_drill_is_unverifiable(self):
        pads = [
            PcbPad("H1", "1", "", 0.0, 0.0, 250.0, 250.0, 12, hole_mil=120.0),
            PcbPad("H2", "1", "", 500.0, 0.0, 250.0, 250.0, 12, hole_mil=120.0),
            PcbPad("H3", "1", "", 1000.0, 0.0, 250.0, 250.0, 12, hole_mil=-120.0),
        ]
        b = _board(pads=pads)
        r_prefix = evaluate(_a("pcb_mounting_holes_present", {"min_count": 2, "min_hole_mm": 2.0}), _ctx(board=b))
        self.assertEqual(r_prefix.verdict, Verdict.UNVERIFIABLE, r_prefix.evidence)
        r_explicit = evaluate(
            _a("pcb_mounting_holes_present", {"min_count": 2, "designators": ["H1", "H2", "H3"]}),
            _ctx(board=b),
        )
        self.assertEqual(r_explicit.verdict, Verdict.UNVERIFIABLE, r_explicit.evidence)

    def test_pcb_board_outline_valid(self):
        ok = _board()
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {"min_area_mm2": 100}), _ctx(board=ok)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {"min_area_mm2": 700}), _ctx(board=ok)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {"max_area_mm2": 500}), _ctx(board=ok)).verdict, Verdict.FAIL)

        bowtie = _board(outline=[(0.0, 0.0), (200.0, 0.0), (0.0, 100.0), (200.0, 100.0)])
        r = evaluate(_a("pcb_board_outline_valid", {}), _ctx(board=bowtie))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any("相交" in (v.actual or "") for v in r.violations))

        dup = _board(outline=[(0.0, 0.0), (100.0, 0.0), (100.0, 0.0), (100.0, 100.0)])
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {}), _ctx(board=dup)).verdict, Verdict.FAIL)

        two = _board(outline=[(0.0, 0.0), (100.0, 0.0)])
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {}), _ctx(board=two)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {}), _ctx(board=_board(outline_has_arc=True))).verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(evaluate(_a("pcb_board_outline_valid", {}), _ctx(board=_board(outline=[]))).verdict, Verdict.UNVERIFIABLE)

    def test_pcb_copper_net_sync(self):
        nl = _nl(_comp("R1", {"1": "A", "2": "B"}))
        b = _board(
            tracks=[PcbTrack("A", 1, 6.0, 0, 0, 10, 0)],
            vias=[_via("B", 20, 0)],
            pours=[PcbPour("A", 1, polygons=[], name="GND_POUR")],
        )
        self.assertEqual(evaluate(_a("pcb_copper_net_sync", {}), _ctx(nl, b)).verdict, Verdict.PASS)

        b_bad = _board(
            tracks=[PcbTrack("A", 1, 6.0, 0, 0, 10, 0), PcbTrack("GHOST", 1, 6.0, 20, 0, 30, 0)],
            vias=[_via("PHANTOM", 40, 0)],
        )
        r = evaluate(_a("pcb_copper_net_sync", {}), _ctx(nl, b_bad))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual({v.net for v in r.violations}, {"GHOST", "PHANTOM"})
        self.assertEqual(evaluate(_a("pcb_copper_net_sync", {"ignore_nets": ["GHOST", "PHANTOM"]}), _ctx(nl, b_bad)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_copper_net_sync", {}), _ctx(_nl(), b)).verdict, Verdict.UNVERIFIABLE)


class TestProductionAndSilkCoverage(unittest.TestCase):
    def test_cpl_excludes_dnp(self):
        bom = [BomRow("R1", "10kΩ", "0603", "C1", "MPN1", "1"), BomRow("R2", "DNP", "0603", "", "", "1")]
        cpl_ok = [CplRow("R1", "0603", "0", "0", "0", "0", "TOP", "0")]
        cpl_bad = cpl_ok + [CplRow("R2", "0603", "1", "0", "0", "0", "TOP", "0")]
        self.assertEqual(evaluate(_a("cpl_excludes_dnp", {}), _ctx(bom=bom, cpl=cpl_ok)).verdict, Verdict.PASS)
        r = evaluate(_a("cpl_excludes_dnp", {}), _ctx(bom=bom, cpl=cpl_bad))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "R2")

        explicit = evaluate(_a("cpl_excludes_dnp", {"dnp_designators": ["R2"]}), _ctx(cpl=cpl_bad))
        self.assertEqual(explicit.verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("cpl_excludes_dnp", {}), _ctx(cpl=[])).verdict, Verdict.UNVERIFIABLE)
        blank = evaluate(
            _a("cpl_excludes_dnp", {}),
            _ctx(bom=bom, cpl=cpl_ok + [CplRow("", "0603", "2", "0", "0", "0", "TOP", "0")]),
        )
        self.assertEqual(blank.verdict, Verdict.FAIL, blank.evidence)
        self.assertTrue(any(v.actual == "位号为空" for v in blank.violations))

    def test_cpl_designator_unique(self):
        ok = [CplRow("R1", "0603", "0", "0", "0", "0", "TOP", "0"), CplRow("C1", "0603", "1", "0", "0", "0", "TOP", "0")]
        self.assertEqual(evaluate(_a("cpl_designator_unique", {}), _ctx(cpl=ok)).verdict, Verdict.PASS)
        dup = ok + [CplRow("R1", "0603", "2", "0", "0", "0", "TOP", "0")]
        self.assertEqual(evaluate(_a("cpl_designator_unique", {}), _ctx(cpl=dup)).verdict, Verdict.FAIL)
        blank = ok + [CplRow("", "0603", "2", "0", "0", "0", "TOP", "0")]
        self.assertEqual(evaluate(_a("cpl_designator_unique", {}), _ctx(cpl=blank)).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("cpl_designator_unique", {}), _ctx(cpl=[])).verdict, Verdict.UNVERIFIABLE)

    def test_gerber_members_nonempty(self):
        tmp = tempfile.mkdtemp(prefix="assertboard-gerber-")
        try:
            path = os.path.join(tmp, "proj-gerber.zip")
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("proj-F.Cu.gtl", "X" * 100)
                zf.writestr("proj-B.Cu.gbl", "X" * 100)
                zf.writestr("proj.drl", "X" * 100)
                zf.writestr("proj.gbrjob", "X" * 100)
            ctx = _ctx(export_dir=tmp)
            params = {"min_bytes": 32, "required_extensions": [".gtl", ".gbl", ".drl"]}
            self.assertEqual(evaluate(_a("gerber_members_nonempty", params), ctx).verdict, Verdict.PASS)
            # 自定义 extensions 收窄时，required_extensions 仍必须被纳入非空检查
            narrowed = {"min_bytes": 32, "extensions": [".gtl"], "required_extensions": [".gbrjob"]}
            self.assertEqual(evaluate(_a("gerber_members_nonempty", narrowed), ctx).verdict, Verdict.PASS)
            self.assertEqual(evaluate(_a("gerber_members_nonempty", {**params, "required_extensions": [".gtl", ".gko"]}), ctx).verdict, Verdict.FAIL)

            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("proj-F.Cu.gtl", "X" * 100)
                zf.writestr("proj-B.Cu.gbl", "")
                zf.writestr("proj.drl", "X" * 100)
            r = evaluate(_a("gerber_members_nonempty", params), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL)
            self.assertTrue(any("0 字节" in (v.actual or "") for v in r.violations))

            self.assertEqual(evaluate(_a("gerber_members_nonempty", {"file": "nope.zip"}), ctx).verdict, Verdict.UNVERIFIABLE)
            bad_path = os.path.join(tmp, "bad-gerber.zip")
            with open(bad_path, "wb") as f:
                f.write(b"not a zip")
            self.assertEqual(evaluate(_a("gerber_members_nonempty", {"file": "bad-gerber.zip"}), ctx).verdict, Verdict.FAIL)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_bom_supplier_part_present(self):
        ok = [BomRow("R1", "10kΩ", "0603", "C25804", "MPN1", "1"), BomRow("C1", "100nF", "0603", "C14663", "MPN2", "1")]
        self.assertEqual(evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=ok)).verdict, Verdict.PASS)

        bad = ok + [BomRow("R2", "1kΩ", "0603", "", "MPN3", "1")]
        r = evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=bad))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "R2")
        self.assertEqual(evaluate(_a("bom_supplier_part_present", {"exclude": ["R2"]}), _ctx(bom=bad)).verdict, Verdict.PASS)

        bad_blank = ok + [BomRow("", "", "0603", "C25804", "", "1")]
        r = evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=bad_blank))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("位号为空", r.violations[0].actual)
        # DNP 行不能因为被跳过核对立创编号，就把空位号一并跳过
        bad_blank_dnp = ok + [BomRow("", "DNP", "0603", "", "", "1")]
        r_dnp = evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=bad_blank_dnp))
        self.assertEqual(r_dnp.verdict, Verdict.FAIL, r_dnp.evidence)
        self.assertTrue(any(v.actual == "位号为空" for v in r_dnp.violations))

        dnp_only = [BomRow("R9", "DNP", "0603", "", "", "1")]
        self.assertEqual(evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=dnp_only)).verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(evaluate(_a("bom_supplier_part_present", {}), _ctx(bom=[])).verdict, Verdict.UNVERIFIABLE)

    def test_pcb_silkscreen_over_via(self):
        via = _via("GND", 100.0, 100.0, hole=10.0, dia=20.0, rid="v1")
        hit_silk = PcbSilkMark(3, "line", 90.0, 100.0, record_id="s1", points=((90.0, 100.0), (110.0, 100.0)))
        far_silk = PcbSilkMark(3, "line", 300.0, 300.0, record_id="s2", points=((300.0, 300.0), (320.0, 300.0)))
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(board=_board(vias=[via], silk=[hit_silk]))).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(board=_board(vias=[via], silk=[far_silk]))).verdict, Verdict.PASS)
        # 边缘相距 20 mil = 0.508 mm；margin 0.6mm 时压覆
        edge_silk = PcbSilkMark(3, "poly", 0.0, 0.0, record_id="s3", points=((112.0, 100.0), (130.0, 100.0)))
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(board=_board(vias=[via], silk=[edge_silk]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {"margin_mm": 0.3}), _ctx(board=_board(vias=[via], silk=[edge_silk]))).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(board=_board(vias=[], silk=[far_silk]))).verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(board=_board(vias=[via], silk=[]))).verdict, Verdict.UNVERIFIABLE)

    def test_all_140_kinds_registered_and_examples_valid(self):
        kinds = available_kinds()
        self.assertEqual(len(kinds), 140)
        for kind in kinds:
            self.assertIn(kind, KIND_SPECS)
            self.assertIn(kind, PARAM_TYPES)
            self.assertEqual(check_param_types(kind, KIND_SPECS[kind]["example"]["params"]), [], kind)


if __name__ == "__main__":
    unittest.main()