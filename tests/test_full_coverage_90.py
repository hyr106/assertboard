"""全覆盖扩展（75 → 90 类断言）单元测试与真实案例验证。"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbTrack, PcbVia  # noqa: E402
from assertboard.evidence.production import BomRow  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def _a(kind: str, params: dict, aid: str = "T-90") -> Assertion:
    return Assertion.from_dict({"id": aid, "kind": kind, "description": "test", "params": params})


def _comp(uid: str, des: str, value: str, pin_map: dict[str, str], fp: str = "0603") -> Component:
    return Component(
        unique_id=uid,
        designator=des,
        value=value,
        supplier_part="C1",
        supplier_footprint=fp,
        footprint_name=fp,
        device_name=des,
        manufacturer="",
        manufacturer_part="",
        part_class="",
        pins={str(k): Pin(number=str(k), name=str(k), net=v) for k, v in pin_map.items()},
    )


def _nl(*comps: Component) -> Netlist:
    return Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})


def _board(
    *,
    components=None,
    pads=None,
    tracks=None,
    vias=None,
    outline=None,
) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2, 15, 16}
    b.copper_layers = ["TOP", "SIGNAL", "SIGNAL", "BOTTOM"]
    b.inner_copper_order = [15, 16]
    b.outline_points = list(outline or [(0.0, 0.0), (2000.0, 0.0), (2000.0, 2000.0), (0.0, 2000.0)])
    b.components = dict(components or {})
    b.pads = list(pads or [])
    b.tracks = list(tracks or [])
    b.vias = list(vias or [])
    return b


def _ctx(*, nl: Netlist | None = None, board: PcbBoard | None = None, bom: list[BomRow] | None = None) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock.epcb2" if board else "")
    if nl is not None:
        ctx.netlist = nl
        ctx.netlist_error = ""
    if board is not None:
        ctx._pcb = board
        ctx._pcb_loaded = True
    if bom is not None:
        ctx._bom = bom
    return ctx


class TestCircuitAndSchematicKinds(unittest.TestCase):
    def test_pull_resistor_present(self):
        nl = _nl(
            _comp("g1", "U1", "MCU", {"1": "I2C_SCL", "2": "I2C_SDA", "3": "3V3", "4": "GND"}),
            _comp("g2", "R1", "4.7kΩ", {"1": "I2C_SCL", "2": "3V3"}),
            _comp("g3", "R2", "4.7kΩ", {"1": "I2C_SDA", "2": "3V3"}),
        )
        r_ok = evaluate(
            _a("pull_resistor_present", {"nets": ["I2C_SCL", "I2C_SDA"], "rail_net": "3V3", "value_range_ohm": [1000, 10000]}),
            _ctx(nl=nl),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # Wrong resistance (100Ω) -> FAIL
        nl_bad = _nl(
            _comp("g1", "U1", "MCU", {"1": "I2C_SCL", "2": "3V3"}),
            _comp("g2", "R1", "100Ω", {"1": "I2C_SCL", "2": "3V3"}),
        )
        r_bad = evaluate(
            _a("pull_resistor_present", {"nets": ["I2C_SCL"], "rail_net": "3V3", "value_range_ohm": [1000, 10000]}),
            _ctx(nl=nl_bad),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)

    def test_decoupling_cap_present_with_distance(self):
        nl = _nl(
            _comp("g1", "U1", "MCU", {"8": "3V3", "4": "GND"}),
            _comp("g2", "C1", "100nF", {"1": "3V3", "2": "GND"}),
        )
        b_near = _board(pads=[
            PcbPad("U1", "8", "3V3", 500.0, 500.0, 20.0, 20.0, 1),
            PcbPad("C1", "1", "3V3", 580.0, 500.0, 20.0, 20.0, 1),  # 80 mil = 2.03 mm
        ])
        params = {
            "designator": "U1", "power_pin": "8", "power_net": "3V3", "gnd_net": "GND",
            "cap_range_f": [8e-8, 1.2e-7], "max_distance_mm": 3.0,
        }
        self.assertEqual(evaluate(_a("decoupling_cap_present", params), _ctx(nl=nl, board=b_near)).verdict, Verdict.PASS)

        b_far = _board(pads=[
            PcbPad("U1", "8", "3V3", 500.0, 500.0, 20.0, 20.0, 1),
            PcbPad("C1", "1", "3V3", 900.0, 500.0, 20.0, 20.0, 1),  # 400 mil = 10.16 mm > 3 mm
        ])
        self.assertEqual(evaluate(_a("decoupling_cap_present", params), _ctx(nl=nl, board=b_far)).verdict, Verdict.FAIL)

    def test_esd_tvs_protection_present(self):
        nl = _nl(
            _comp("g1", "J1", "USB", {"1": "USB_DP", "2": "USB_DM", "3": "GND"}),
            _comp("g2", "D1", "USBLC6", {"1": "USB_DP", "2": "GND", "3": "USB_DM"}),
        )
        b = _board(pads=[
            PcbPad("J1", "1", "USB_DP", 200.0, 200.0, 20.0, 20.0, 1),
            PcbPad("J1", "2", "USB_DM", 220.0, 200.0, 20.0, 20.0, 1),
            PcbPad("D1", "1", "USB_DP", 300.0, 200.0, 20.0, 20.0, 1),  # 2.54 mm
            PcbPad("D1", "3", "USB_DM", 320.0, 200.0, 20.0, 20.0, 1),
        ])
        params = {
            "nets": ["USB_DP", "USB_DM"], "gnd_net": "GND",
            "esd_designators": ["D1"], "connector_designator": "J1", "max_distance_mm": 5.0,
        }
        self.assertEqual(evaluate(_a("esd_tvs_protection_present", params), _ctx(nl=nl, board=b)).verdict, Verdict.PASS)

        # Remove ESD device -> FAIL
        nl_none = _nl(_comp("g1", "J1", "USB", {"1": "USB_DP", "2": "USB_DM", "3": "GND"}))
        self.assertEqual(evaluate(_a("esd_tvs_protection_present", params), _ctx(nl=nl_none, board=b)).verdict, Verdict.FAIL)

    def test_voltage_divider_ratio_and_swapped_resistors(self):
        # Vref = 0.8 V, R_top = 31.2k, R_bot = 10k -> Vout = 0.8 * (1 + 3.12) = 3.296 V (in [3.25, 3.35] V)
        nl_ok = _nl(
            _comp("g1", "R1", "31.2kΩ", {"1": "VOUT_3V3", "2": "FB"}),
            _comp("g2", "R2", "10kΩ", {"1": "FB", "2": "GND"}),
        )
        params = {
            "input_net": "VOUT_3V3", "mid_net": "FB", "gnd_net": "GND",
            "vref_v": 0.8, "expected_vout_range_v": [3.25, 3.35],
        }
        self.assertEqual(evaluate(_a("voltage_divider_ratio", params), _ctx(nl=nl_ok)).verdict, Verdict.PASS)

        # Swapped R1/R2 -> Vout = 0.8 * (1 + 10/31.2) = 1.056 V -> FAIL!
        nl_swap = _nl(
            _comp("g1", "R1", "10kΩ", {"1": "VOUT_3V3", "2": "FB"}),
            _comp("g2", "R2", "31.2kΩ", {"1": "FB", "2": "GND"}),
        )
        self.assertEqual(evaluate(_a("voltage_divider_ratio", params), _ctx(nl=nl_swap)).verdict, Verdict.FAIL)

    def test_crystal_load_network(self):
        nl_ok = _nl(
            _comp("g1", "Y1", "8MHz", {"1": "OSC_IN", "3": "OSC_OUT"}),
            _comp("g2", "U1", "MCU", {"5": "OSC_IN", "6": "OSC_OUT"}),
            _comp("g3", "C1", "20pF", {"1": "OSC_IN", "2": "GND"}),
            _comp("g4", "C2", "20pF", {"1": "OSC_OUT", "2": "GND"}),
        )
        params = {
            "crystal_designator": "Y1", "pin_a": "1", "pin_b": "3", "gnd_net": "GND",
            "cap_range_f": [1.8e-11, 2.2e-11], "max_cap_mismatch_pct": 5.0, "mcu_designator": "U1",
        }
        self.assertEqual(evaluate(_a("crystal_load_network", params), _ctx(nl=nl_ok)).verdict, Verdict.PASS)

        # Missing C2 -> FAIL
        nl_miss = _nl(
            _comp("g1", "Y1", "8MHz", {"1": "OSC_IN", "3": "OSC_OUT"}),
            _comp("g2", "U1", "MCU", {"5": "OSC_IN", "6": "OSC_OUT"}),
            _comp("g3", "C1", "20pF", {"1": "OSC_IN", "2": "GND"}),
        )
        self.assertEqual(evaluate(_a("crystal_load_network", params), _ctx(nl=nl_miss)).verdict, Verdict.FAIL)


class TestBusAndPowerSafetyKinds(unittest.TestCase):
    def test_uart_tx_rx_crossover_and_straight_bug(self):
        # Crossed via series resistor R1 -> PASS
        nl_ok = _nl(
            _comp("g1", "U1", "MCU", {"9": "MCU_TX", "10": "MCU_RX"}),
            _comp("g2", "R1", "33Ω", {"1": "MCU_TX", "2": "DEV_RX"}),
            _comp("g3", "U2", "CH340", {"2": "MCU_RX", "3": "DEV_RX"}),
        )
        params = {
            "device_a": {"designator": "U1", "tx_pin": "9", "rx_pin": "10"},
            "device_b": {"designator": "U2", "tx_pin": "2", "rx_pin": "3"},
        }
        self.assertEqual(evaluate(_a("uart_tx_rx_crossover", params), _ctx(nl=nl_ok)).verdict, Verdict.PASS)

        # Classic AI bug: TX-to-TX and RX-to-RX straight connection -> FAIL with hint!
        nl_bad = _nl(
            _comp("g1", "U1", "MCU", {"9": "TXD", "10": "RXD"}),
            _comp("g2", "U2", "CH340", {"2": "TXD", "3": "RXD"}),
        )
        r_bad = evaluate(_a("uart_tx_rx_crossover", params), _ctx(nl=nl_bad))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertTrue(any("TX-TX" in v.actual for v in r_bad.violations))

    def test_spi_bus_integrity_and_cs_collision(self):
        nl_ok = _nl(
            _comp("g1", "U1", "MCU", {"1": "SCK", "2": "MOSI", "3": "MISO"}),
            _comp("g2", "U2", "FLASH", {"6": "SCK", "5": "MOSI", "2": "MISO", "1": "CS_FLASH"}),
            _comp("g3", "U3", "IMU", {"4": "SCK", "6": "MOSI", "7": "MISO", "8": "CS_IMU"}),
        )
        params = {
            "master": {"designator": "U1", "sck_pin": "1", "mosi_pin": "2", "miso_pin": "3"},
            "slaves": [
                {"designator": "U2", "sck_pin": "6", "mosi_pin": "5", "miso_pin": "2", "cs_pin": "1"},
                {"designator": "U3", "sck_pin": "4", "mosi_pin": "6", "miso_pin": "7", "cs_pin": "8"},
            ],
        }
        self.assertEqual(evaluate(_a("spi_bus_integrity", params), _ctx(nl=nl_ok)).verdict, Verdict.PASS)

        # Both slaves share CS_FLASH -> FAIL!
        nl_dup_cs = _nl(
            _comp("g1", "U1", "MCU", {"1": "SCK", "2": "MOSI", "3": "MISO"}),
            _comp("g2", "U2", "FLASH", {"6": "SCK", "5": "MOSI", "2": "MISO", "1": "CS_FLASH"}),
            _comp("g3", "U3", "IMU", {"4": "SCK", "6": "MOSI", "7": "MISO", "8": "CS_FLASH"}),
        )
        r_bad = evaluate(_a("spi_bus_integrity", params), _ctx(nl=nl_dup_cs))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertTrue(any("共用片选" in v.actual for v in r_bad.violations))

    def test_polarized_component_orientation(self):
        nl_ok = _nl(
            _comp("g1", "C1", "100uF", {"1": "5V", "2": "GND"}),
            _comp("g2", "D1", "SMBJ5.0A", {"2": "GND", "1": "5V"}),  # cathode=1 on 5V, anode=2 on GND -> reverse_bias
        )
        params = {
            "components": [
                {"designator": "C1", "positive_pin": "1", "negative_pin": "2", "higher_net": "5V", "lower_net": "GND", "mode": "forward"},
                {"designator": "D1", "positive_pin": "2", "negative_pin": "1", "higher_net": "5V", "lower_net": "GND", "mode": "reverse_bias"},
            ]
        }
        self.assertEqual(evaluate(_a("polarized_component_orientation", params), _ctx(nl=nl_ok)).verdict, Verdict.PASS)

        # Reverse C1 polarity -> FAIL with swapped warning
        nl_rev = _nl(
            _comp("g1", "C1", "100uF", {"1": "GND", "2": "5V"}),
            _comp("g2", "D1", "SMBJ5.0A", {"2": "GND", "1": "5V"}),
        )
        r_rev = evaluate(_a("polarized_component_orientation", params), _ctx(nl=nl_rev))
        self.assertEqual(r_rev.verdict, Verdict.FAIL)
        self.assertIn("极性反接", r_rev.violations[0].actual)

    def test_net_no_short_between_rails(self):
        nl_short = _nl(
            _comp("g1", "R99", "0R", {"1": "3V3", "2": "5V"}),
            _comp("g2", "FB1", "0Ω", {"1": "GND", "2": "AGND"}),
        )
        # Without exempting R99 -> FAIL; exempting both -> PASS
        r_bad = evaluate(
            _a("net_no_short_between_rails", {"rails": ["5V", "3V3", "GND", "AGND"], "allow_bridge_designators": ["FB1"]}),
            _ctx(nl=nl_short),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertEqual(r_bad.violations[0].designator, "R99")

        r_ok = evaluate(
            _a("net_no_short_between_rails", {"rails": ["5V", "3V3", "GND", "AGND"], "allow_bridge_designators": ["FB1", "R99"]}),
            _ctx(nl=nl_short),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS)


class TestDfmSiAndBomKinds(unittest.TestCase):
    def test_pcb_component_courtyard_clearance(self):
        b_ok = _board(
            components={"R1": PcbComponent("R1", 200, 200, 0, 1), "R2": PcbComponent("R2", 350, 200, 0, 1)},
            pads=[
                PcbPad("R1", "1", "A", 180, 200, 30, 30, 1),
                PcbPad("R1", "2", "B", 220, 200, 30, 30, 1),
                PcbPad("R2", "1", "B", 330, 200, 30, 30, 1),
                PcbPad("R2", "2", "C", 370, 200, 30, 30, 1),
            ],
        )
        # Edge gap = (330-15) - (220+15) = 80 mil = 2.032 mm >= 0.5 mm
        self.assertEqual(evaluate(_a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.5}), _ctx(board=b_ok)).verdict, Verdict.PASS)

        # Colliding pads -> FAIL
        b_hit = _board(
            components={"R1": PcbComponent("R1", 200, 200, 0, 1), "R2": PcbComponent("R2", 240, 200, 0, 1)},
            pads=[
                PcbPad("R1", "1", "A", 180, 200, 30, 30, 1),
                PcbPad("R1", "2", "B", 220, 200, 30, 30, 1),
                PcbPad("R2", "1", "B", 225, 200, 30, 30, 1),
                PcbPad("R2", "2", "C", 265, 200, 30, 30, 1),
            ],
        )
        self.assertEqual(evaluate(_a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.25}), _ctx(board=b_hit)).verdict, Verdict.FAIL)

    def test_pcb_via_in_pad_check(self):
        pad = PcbPad("U1", "1", "SIG", 500.0, 500.0, 40.0, 40.0, 1, hole_mil=0.0)
        v_in = PcbVia("SIG", 500.0, 500.0, 10.0, 20.0, "v1", "NORMAL", "")
        v_out = PcbVia("SIG", 580.0, 500.0, 10.0, 20.0, "v2", "NORMAL", "")
        self.assertEqual(evaluate(_a("pcb_via_in_pad_check", {}), _ctx(board=_board(pads=[pad], vias=[v_out]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_via_in_pad_check", {}), _ctx(board=_board(pads=[pad], vias=[v_in]))).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_via_in_pad_check", {"allow_designators": ["U1"]}), _ctx(board=_board(pads=[pad], vias=[v_in]))).verdict, Verdict.UNVERIFIABLE)

    def test_rotated_pad_courtyard_and_via_in_pad(self):
        # 两块 20×4 mil 焊盘均旋转 45°：旧包络按未旋转高度 ±2 计算，间距 8 mil=0.203mm
        # 会误判 PASS；旋转后外包络已重叠，应判 FAIL。
        pads = [
            PcbPad("R1", "1", "N1", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=45.0),
            PcbPad("R2", "1", "N2", 0.0, 12.0, 20.0, 4.0, 1, angle_deg=45.0),
        ]
        board = _board(
            components={
                "R1": PcbComponent("R1", 0, 0, 45.0, 1),
                "R2": PcbComponent("R2", 0, 12, 45.0, 1),
            },
            pads=pads,
        )
        r = evaluate(_a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.2}), _ctx(board=board))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

        # 过孔 (6,6) 位于 45° 旋转焊盘内部（局部坐标 (8.485, 0)），
        # 旧轴对齐判定会因 |y|=6 超出未旋转半高 2 而漏报为 PASS。
        pad45 = PcbPad("U1", "1", "SIG", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=45.0)
        via = PcbVia("SIG", 6.0, 6.0, 10.0, 20.0, "v1", "NORMAL", "")
        r2 = evaluate(_a("pcb_via_in_pad_check", {}), _ctx(board=_board(pads=[pad45], vias=[via])))
        self.assertEqual(r2.verdict, Verdict.FAIL, r2.evidence)

    def test_pcb_mounting_hole_clearance(self):
        mh = PcbPad("H1", "1", "GND", 300.0, 300.0, 160.0, 160.0, 12, hole_mil=126.0)  # 3.2 mm M3 hole
        tr_ok = PcbTrack("SIG", 1, 10.0, 500.0, 300.0, 700.0, 300.0, record_id="t1")  # 200 mil = 5.08 mm away
        tr_bad = PcbTrack("SIG", 1, 10.0, 360.0, 300.0, 500.0, 300.0, record_id="t2")  # 60 mil = 1.52 mm < 3.2 mm
        params = {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0}
        self.assertEqual(evaluate(_a("pcb_mounting_hole_clearance", params), _ctx(board=_board(pads=[mh], tracks=[tr_ok]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_mounting_hole_clearance", params), _ctx(board=_board(pads=[mh], tracks=[tr_bad]))).verdict, Verdict.FAIL)

    def test_pcb_acid_trap_acute_angle(self):
        # 135° obtuse bend -> PASS
        t1 = PcbTrack("SIG", 1, 8.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")
        t2_ok = PcbTrack("SIG", 1, 8.0, 100.0, 0.0, 200.0, 100.0, record_id="t2")  # 135°
        self.assertEqual(evaluate(_a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}), _ctx(board=_board(tracks=[t1, t2_ok]))).verdict, Verdict.PASS)

        # 45° acute acid trap -> FAIL
        t2_bad = PcbTrack("SIG", 1, 8.0, 100.0, 0.0, 0.0, 100.0, record_id="t2b")  # 45°!
        r_bad = evaluate(_a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}), _ctx(board=_board(tracks=[t1, t2_bad])))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertIn("45.00°", r_bad.violations[0].actual)

        # 有走线段但没有任何端点重合的交汇点：不得以「无交汇点」判 PASS
        t3 = PcbTrack("SIG", 1, 8.0, 0.0, 100.0, 100.0, 100.0, record_id="t3")
        t4 = PcbTrack("SIG", 1, 8.0, 0.0, 200.0, 100.0, 200.0, record_id="t4")
        r_none = evaluate(
            _a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}),
            _ctx(board=_board(tracks=[t3, t4])),
        )
        self.assertEqual(r_none.verdict, Verdict.UNVERIFIABLE, r_none.evidence)
        self.assertIn("不判为通过", r_none.note)

    def test_pcb_trace_current_capacity_ipc2221(self):
        # 2.0 A, 1 oz, ΔT=10℃ outer requires ~30.5 mil (0.775 mm); inner requires ~79.4 mil (2.017 mm)
        t_wide = PcbTrack("VBUS", 1, 40.0, 0.0, 0.0, 200.0, 0.0, record_id="tw")
        t_thin = PcbTrack("VBUS", 1, 10.0, 0.0, 0.0, 200.0, 0.0, record_id="tt")
        params = {"net": "VBUS", "current_a": 2.0, "copper_oz": 1.0, "temp_rise_c": 10.0}
        self.assertEqual(evaluate(_a("pcb_trace_current_capacity", params), _ctx(board=_board(tracks=[t_wide]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_trace_current_capacity", params), _ctx(board=_board(tracks=[t_thin]))).verdict, Verdict.FAIL)

    def test_bom_dnp_and_value_sanity(self):
        rows_ok = [
            BomRow("R1, R2", "10kΩ", "0603", "C25804", "RC0603", "2"),
            BomRow("C1", "100nF", "0603", "C14663", "CC0603", "1"),
        ]
        self.assertEqual(evaluate(_a("bom_dnp_and_value_sanity", {"forbid_dnp": True}), _ctx(bom=rows_ok)).verdict, Verdict.PASS)

        rows_bad = [
            BomRow("R1, R1", "?", "", "", "", "2"),  # duplicate refdes + placeholder value + empty footprint
            BomRow("R9", "DNP", "0603", "", "", "1"),
        ]
        r_bad = evaluate(_a("bom_dnp_and_value_sanity", {"forbid_dnp": True}), _ctx(bom=rows_bad))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertGreaterEqual(len(r_bad.violations), 3)

    def test_all_90_kinds_registered_and_example_params_valid(self):
        kinds = available_kinds()
        self.assertGreaterEqual(len(kinds), 90)
        for k in kinds:
            self.assertIn(k, KIND_SPECS)
            self.assertIn(k, PARAM_TYPES)
            self.assertEqual(check_param_types(k, KIND_SPECS[k]["example"]["params"]), [], k)


class TestRealBoardApplicability(unittest.TestCase):
    """在真实嘉立创工程（i2c-pullup-min / breath-led / eight-layer-hs）上实测新增断言。"""

    def _real_ctx(self, case_name: str) -> Context:
        cdir = os.path.join(ROOT, "cases", case_name)
        return Context(
            case_dir=cdir,
            netlist_path=os.path.join(cdir, "export", f"{case_name}-netlist.net"),
            export_dir=os.path.join(cdir, "export"),
            pcb_path=os.path.join(cdir, "pcb", "PCB1.epcb2"),
        )

    def test_real_i2c_pullup_and_decoupling_and_bom(self):
        ctx = self._real_ctx("i2c-pullup-min")
        r_pull = evaluate(
            _a("pull_resistor_present", {"nets": ["SDA", "SCL"], "rail_net": "VCC", "value_range_ohm": [1000, 10000]}),
            ctx,
        )
        self.assertEqual(r_pull.verdict, Verdict.PASS, r_pull.evidence)

        r_dec = evaluate(
            _a("decoupling_cap_present", {
                "designator": "U1", "power_pin": "8", "power_net": "VCC", "gnd_net": "GND",
                "cap_range_f": [8e-8, 1.2e-7], "max_distance_mm": 15.0,
            }),
            ctx,
        )
        self.assertEqual(r_dec.verdict, Verdict.PASS, r_dec.evidence)

        r_bom = evaluate(_a("bom_dnp_and_value_sanity", {"forbid_dnp": True}), ctx)
        self.assertEqual(r_bom.verdict, Verdict.PASS, r_bom.evidence)

    def test_real_eight_layer_dfm_and_acid_trap(self):
        ctx = self._real_ctx("eight-layer-hs")
        self.assertEqual(
            evaluate(_a("pcb_via_in_pad_check", {"allow_nets": ["GND"]}), ctx).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            evaluate(_a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}), ctx).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            evaluate(_a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.2}), ctx).verdict,
            Verdict.PASS,
        )


if __name__ == "__main__":
    unittest.main()
