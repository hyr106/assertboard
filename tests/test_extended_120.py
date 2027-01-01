"""120 类全覆盖断言（第 101–120 类）与 POURED 实心铜皮孤岛连通性专项测试。"""

from __future__ import annotations

import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
CASE1 = os.path.join(REPO, "cases", "breath-led")
CASE3 = os.path.join(REPO, "cases", "i2c-pullup-min")
CASE8 = os.path.join(REPO, "cases", "eight-layer-hs")

sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.engine import build_context  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.connectivity import analyze_net  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbPour, PcbTrack, PcbVia  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402


def _a(kind: str, params: dict, aid: str = "T-120") -> Assertion:
    return Assertion(id=aid, kind=kind, description=kind, params=params, source="test")


def _comp(des: str, pins: dict[str, str], *, value: str = "") -> Component:
    return Component(
        unique_id=f"u_{des}",
        designator=des,
        value=value,
        supplier_part="C1",
        supplier_footprint="0603",
        footprint_name="0603",
        device_name=des,
        manufacturer="",
        manufacturer_part="",
        part_class="",
        pins={str(k): Pin(number=str(k), name=str(k), net=v) for k, v in pins.items()},
    )


def _ctx(comps: list[Component], pcb: PcbBoard | None = None) -> Context:
    nl = Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})
    ctx = Context(case_dir=".", netlist_path="", export_dir="")
    ctx.netlist = nl
    ctx.netlist_error = ""
    if pcb is not None:
        ctx._pcb = pcb
        ctx._pcb_loaded = True
    return ctx


class TestPouredCopperIslandConnectivity(unittest.TestCase):
    def test_filled_pour_island_unions_pads_and_detects_isolated_pad(self):
        # 覆铜孤岛（单位 10 mil）：覆盖 x=[0, 200] mil, y=[0, 200] mil
        island_path = [[0, 0, "L", 20, 0, "L", 20, 20, "L", 0, 20]]
        p1 = PcbPad("C1", "2", "GND", 50.0, 50.0, 20.0, 20.0, 2)
        p2 = PcbPad("C2", "2", "GND", 150.0, 150.0, 20.0, 20.0, 2)
        pour = PcbPour(net="GND", layer_id=2, name="GND_BOT", record_id="p_gnd", has_fill_record=True)
        b_ok = PcbBoard(
            path="p.epcb2",
            pads=[p1, p2],
            pours=[pour],
            filled_pours={"p_gnd": [island_path]},
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
        )
        # 默认保守降级：不解释覆铜，返回 uncertain
        nc_def = analyze_net(b_ok, "GND")
        self.assertFalse(nc_def.fully_connected)
        self.assertTrue(nc_def.needs_manual_check)

        # 开启 include_filled_pours=True：同一铜皮孤岛内两个焊盘直接证明连通！
        nc_fill = analyze_net(b_ok, "GND", include_filled_pours=True)
        self.assertTrue(nc_fill.fully_connected)
        self.assertEqual(nc_fill.pour_island_count, 1)

        # 增加一颗落在铜皮孤岛外的焊盘 -> 精确判分裂 FAIL（不掩盖为 uncertain）
        p3 = PcbPad("C3", "2", "GND", 500.0, 500.0, 20.0, 20.0, 2)
        b_bad = PcbBoard(
            path="p.epcb2",
            pads=[p1, p2, p3],
            pours=[pour],
            filled_pours={"p_gnd": [island_path]},
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
        )
        nc_bad = analyze_net(b_bad, "GND", include_filled_pours=True)
        self.assertFalse(nc_bad.fully_connected)
        self.assertEqual(nc_bad.uncertain, "")
        self.assertEqual(
            evaluate(_a("pcb_net_routed", {"nets": ["GND"], "include_filled_pours": True}), _ctx([], b_bad)).verdict,
            Verdict.FAIL,
        )


class TestCircuitAndBusKinds101To110(unittest.TestCase):
    def test_mosfet_gate_drive_network(self):
        ok = _ctx([
            _comp("Q1", {"1": "G_NET", "2": "GND", "3": "LOAD"}),
            _comp("R1", {"1": "PWM", "2": "G_NET"}, value="22Ω"),
            _comp("R2", {"1": "G_NET", "2": "GND"}, value="10kΩ"),
        ])
        params = {"mosfet": "Q1", "gate_pin": "1", "source_pin": "2", "series_range_ohm": [10, 100], "bleed_range_ohm": [4700, 100000]}
        self.assertEqual(evaluate(_a("mosfet_gate_drive_network", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("Q1", {"1": "PWM", "2": "GND", "3": "LOAD"})])
        self.assertEqual(evaluate(_a("mosfet_gate_drive_network", params), bad).verdict, Verdict.FAIL)

    def test_opamp_feedback_stability(self):
        ok = _ctx([
            _comp("U5", {"1": "VOUT", "2": "VM", "3": "VP"}),
            _comp("R1", {"1": "VM", "2": "VOUT"}, value="10kΩ"),
        ])
        params = {"opamp": "U5", "in_minus_pin": "2", "out_pin": "1"}
        self.assertEqual(evaluate(_a("opamp_feedback_stability", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("U5", {"1": "VOUT", "2": "VM", "3": "VP"})])
        self.assertEqual(evaluate(_a("opamp_feedback_stability", params), bad).verdict, Verdict.FAIL)

    def test_buck_boost_inductor_and_diode(self):
        ok = _ctx([
            _comp("L1", {"1": "SW", "2": "3V3"}, value="4.7uH"),
            _comp("C1", {"1": "BST", "2": "SW"}, value="100nF"),
            _comp("D1", {"1": "SW", "2": "GND"}, value="SS34"),
        ])
        params = {"sw_net": "SW", "out_net": "3V3", "inductor_range_h": [2.2e-6, 10e-6], "bst_net": "BST", "require_freewheel_diode": True}
        self.assertEqual(evaluate(_a("buck_boost_inductor_and_diode", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("L1", {"1": "SW", "2": "3V3"}, value="4.7uH")])
        self.assertEqual(evaluate(_a("buck_boost_inductor_and_diode", params), bad).verdict, Verdict.FAIL)

    def test_battery_charger_safety_network_real_breath_led(self):
        _meta, _as, ctx1 = build_context(CASE1)
        params = {"charger": "U3", "vin_net": "VBUS", "bat_net": "BAT", "gnd_net": "GND", "prog_pin": "2", "prog_range_ohm": [1800, 2200], "temp_pin": "1"}
        r = evaluate(_a("battery_charger_safety_network", params), ctx1)
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)

        # 负例：PROG 阻值超窗 + TEMP 悬空 -> FAIL（两个独立违规）
        bad = _ctx([
            _comp("U3", {"1": "", "2": "PROG", "IN": "VBUS", "BAT": "BAT", "GND": "GND"}),
            _comp("C1", {"1": "VBUS", "2": "GND"}, value="10uF"),
            _comp("C2", {"1": "BAT", "2": "GND"}, value="10uF"),
            _comp("R1", {"1": "PROG", "2": "GND"}, value="100kΩ"),
        ])
        r_bad = evaluate(_a("battery_charger_safety_network", params), bad)
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertEqual(len(r_bad.violations), 2, r_bad.evidence)

    def test_power_sequencing_enable_pull(self):
        ok = _ctx([
            _comp("U1", {"3": "EN_N"}),
            _comp("R1", {"1": "EN_N", "2": "VIN"}, value="10kΩ"),
        ])
        params = {"enable_pins": [{"designator": "U1", "pin": "3", "pull_net": "VIN", "require_resistor": True}]}
        self.assertEqual(evaluate(_a("power_sequencing_enable_pull", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("U1", {"3": ""})])
        self.assertEqual(evaluate(_a("power_sequencing_enable_pull", params), bad).verdict, Verdict.FAIL)

    def test_sd_emmc_bus_pullups(self):
        ok = _ctx([
            _comp("R1", {"1": "SD_CMD", "2": "3V3"}, value="10kΩ"),
            _comp("R2", {"1": "SD_D0", "2": "3V3"}, value="10kΩ"),
        ])
        params = {"cmd_net": "SD_CMD", "data_nets": ["SD_D0"], "vcc_net": "3V3", "clk_net": "SD_CLK"}
        self.assertEqual(evaluate(_a("sd_emmc_bus_pullups", params), ok).verdict, Verdict.PASS)

        # CLK 误加上拉 -> FAIL
        bad = _ctx([
            _comp("R1", {"1": "SD_CMD", "2": "3V3"}, value="10kΩ"),
            _comp("R2", {"1": "SD_D0", "2": "3V3"}, value="10kΩ"),
            _comp("R3", {"1": "SD_CLK", "2": "3V3"}, value="10kΩ"),
        ])
        self.assertEqual(evaluate(_a("sd_emmc_bus_pullups", params), bad).verdict, Verdict.FAIL)

    def test_audio_rf_ac_coupling_cap(self):
        ok = _ctx([
            _comp("C1", {"1": "TX_P", "2": "CON_P"}, value="100nF"),
            _comp("C2", {"1": "TX_N", "2": "CON_N"}, value="100nF"),
        ])
        params = {"net_pairs": [["TX_P", "CON_P"], ["TX_N", "CON_N"]], "cap_range_f": [8e-8, 2.2e-7]}
        self.assertEqual(evaluate(_a("audio_rf_ac_coupling_cap", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("C1", {"1": "TX_P", "2": "CON_P"}, value="100nF")])
        self.assertEqual(evaluate(_a("audio_rf_ac_coupling_cap", params), bad).verdict, Verdict.FAIL)

    def test_debug_swd_jtag_header_present(self):
        ok = _ctx([_comp("J3", {"1": "3V3", "2": "SWDIO", "3": "SWCLK", "4": "GND"})])
        params = {"required_nets": ["SWDIO", "SWCLK", "GND"], "header": "J3"}
        self.assertEqual(evaluate(_a("debug_swd_jtag_header_present", params), ok).verdict, Verdict.PASS)

        bad = _ctx([_comp("J3", {"1": "3V3", "2": "SWDIO", "4": "GND"})])
        self.assertEqual(evaluate(_a("debug_swd_jtag_header_present", params), bad).verdict, Verdict.FAIL)

    def test_ethernet_usb_differential_termination(self):
        ok = _ctx([
            _comp("R1", {"1": "MCU_DP", "2": "USB_DP"}, value="22Ω"),
            _comp("R2", {"1": "MCU_DN", "2": "USB_DN"}, value="22Ω"),
        ])
        params = {"src_p": "MCU_DP", "dst_p": "USB_DP", "src_n": "MCU_DN", "dst_n": "USB_DN", "resistor_range_ohm": [20, 33]}
        self.assertEqual(evaluate(_a("ethernet_usb_differential_termination", params), ok).verdict, Verdict.PASS)

        bad = _ctx([
            _comp("R1", {"1": "MCU_DP", "2": "USB_DP"}, value="22Ω"),
            _comp("R2", {"1": "MCU_DN", "2": "USB_DN"}, value="33Ω"),
        ])
        self.assertEqual(evaluate(_a("ethernet_usb_differential_termination", params), bad).verdict, Verdict.FAIL)

    def test_i2c_pullup_bus_integrity_real_case3(self):
        _meta, _as, ctx3 = build_context(CASE3)
        params = {"sda_net": "SDA", "scl_net": "SCL", "vcc_net": "VCC", "value_range_ohm": [2200, 10000]}
        r = evaluate(_a("i2c_pullup_bus_integrity", params), ctx3)
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)

        # 负例：SCL 缺上拉 -> FAIL
        bad_missing = _ctx([
            _comp("R1", {"1": "SDA", "2": "VCC"}, value="4.7kΩ"),
        ])
        self.assertEqual(evaluate(_a("i2c_pullup_bus_integrity", params), bad_missing).verdict, Verdict.FAIL)

        # 负例：双线均有上拉但阻值不对称 -> FAIL
        bad_asym = _ctx([
            _comp("R1", {"1": "SDA", "2": "VCC"}, value="4.7kΩ"),
            _comp("R2", {"1": "SCL", "2": "VCC"}, value="10kΩ"),
        ])
        self.assertEqual(evaluate(_a("i2c_pullup_bus_integrity", params), bad_asym).verdict, Verdict.FAIL)


class TestAdvancedPcbAndOrphanKinds111To120(unittest.TestCase):
    def test_pcb_solder_mask_bridge_check(self):
        # 6 脚 IC，相邻焊盘中心距 50 mil (1.27mm)，焊盘宽 20 mil -> 净距 30 mil = 0.762mm >= 0.18mm
        pads_ok = [PcbPad("U1", str(i + 1), f"N{i}", i * 50.0, 0.0, 20.0, 40.0, 1) for i in range(6)]
        b_ok = PcbBoard(path="s.epcb2", components={"U1": PcbComponent("U1", 100, 0, 0, 1)}, pads=pads_ok)
        self.assertEqual(evaluate(_a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.18}), _ctx([], b_ok)).verdict, Verdict.PASS)

        # 密脚中心距 16 mil、焊盘宽 12 mil -> 净距 4 mil = 0.1016mm < 0.18mm -> FAIL
        pads_bad = [PcbPad("U1", str(i + 1), f"N{i}", i * 16.0, 0.0, 12.0, 40.0, 1) for i in range(6)]
        b_bad = PcbBoard(path="s.epcb2", components={"U1": PcbComponent("U1", 50, 0, 0, 1)}, pads=pads_bad)
        self.assertEqual(evaluate(_a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.18}), _ctx([], b_bad)).verdict, Verdict.FAIL)

    def test_pcb_solder_mask_bridge_rejects_negative_hole_as_smd(self):
        # 钻孔为负数的焊盘属于无效数据，不应被当成贴片焊盘当作 PASS
        pads_bad_hole = [
            PcbPad("U1", str(i + 1), f"N{i}", i * 50.0, 0.0, 20.0, 40.0, 1, hole_mil=-10.0)
            for i in range(6)
        ]
        b_bad_hole = PcbBoard(path="s.epcb2", components={"U1": PcbComponent("U1", 100, 0, 0, 1)}, pads=pads_bad_hole)
        self.assertEqual(
            evaluate(_a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.18}), _ctx([], b_bad_hole)).verdict,
            Verdict.UNVERIFIABLE,
        )

    def test_pcb_bga_escape_via_pitch(self):
        pads = [PcbPad("U1", "1", "A", 100.0, 100.0, 16.0, 16.0, 1)]
        b_ok = PcbBoard(path="b.epcb2", pads=pads, vias=[PcbVia("A", 100, 100, 8, 16, "v1"), PcbVia("B", 130, 100, 8, 16, "v2")])
        self.assertEqual(
            evaluate(_a("pcb_bga_escape_via_pitch", {"designator": "U1", "min_via_pitch_mm": 0.5, "max_hole_mm": 0.25}), _ctx([], b_ok)).verdict,
            Verdict.PASS,
        )
        b_bad = PcbBoard(path="b.epcb2", pads=pads, vias=[PcbVia("A", 100, 100, 8, 16, "v1"), PcbVia("B", 110, 100, 8, 16, "v2")])
        self.assertEqual(
            evaluate(_a("pcb_bga_escape_via_pitch", {"designator": "U1", "min_via_pitch_mm": 0.5}), _ctx([], b_bad)).verdict,
            Verdict.FAIL,
        )

    def test_pcb_slot_and_board_cutout_clearance(self):
        cut = [{"name": "SLOT1", "x_min_mm": 10.0, "y_min_mm": 10.0, "x_max_mm": 20.0, "y_max_mm": 12.0}]
        # 焊盘在 (15mm, 15mm)，距开槽 3mm - r(0.25mm) = 2.75mm >= 0.5mm -> PASS
        b_ok = PcbBoard(path="c.epcb2", pads=[PcbPad("R1", "1", "N1", 15.0 / 0.0254, 15.0 / 0.0254, 20.0, 20.0, 1)])
        self.assertEqual(evaluate(_a("pcb_slot_and_board_cutout_clearance", {"cutouts": cut, "min_clearance_mm": 0.5}), _ctx([], b_ok)).verdict, Verdict.PASS)

        # 焊盘在 (15mm, 12.2mm) -> 净距不足 0.5mm -> FAIL
        b_bad = PcbBoard(path="c.epcb2", pads=[PcbPad("R1", "1", "N1", 15.0 / 0.0254, 12.2 / 0.0254, 20.0, 20.0, 1)])
        self.assertEqual(evaluate(_a("pcb_slot_and_board_cutout_clearance", {"cutouts": cut, "min_clearance_mm": 0.5}), _ctx([], b_bad)).verdict, Verdict.FAIL)

    def test_pcb_component_height_zone(self):
        b = PcbBoard(path="h.epcb2", components={"C1": PcbComponent("C1", 10.0 / 0.0254, 10.0 / 0.0254, 0, 1)})
        zones = [{"name": "LOW_ZONE", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 20, "y_max_mm": 20, "max_height_mm": 2.0}]
        self.assertEqual(evaluate(_a("pcb_component_height_zone", {"zones": zones, "heights_mm": {"C1": 1.2}}), _ctx([], b)).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_component_height_zone", {"zones": zones, "heights_mm": {"C1": 5.5}}), _ctx([], b)).verdict, Verdict.FAIL)

    def test_pcb_antenna_and_crystal_guard(self):
        pads = [PcbPad("Y1", "1", "XTAL_I", 100.0, 100.0, 20.0, 20.0, 1), PcbPad("Y1", "2", "XTAL_O", 200.0, 100.0, 20.0, 20.0, 1)]
        b_ok = PcbBoard(path="x.epcb2", pads=pads, tracks=[PcbTrack("SPI_CLK", 2, 6.0, 0.0, 300.0, 300.0, 300.0)])
        self.assertEqual(evaluate(_a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"]}), _ctx([], b_ok)).verdict, Verdict.PASS)

        b_bad = PcbBoard(path="x.epcb2", pads=pads, tracks=[PcbTrack("SPI_CLK", 2, 6.0, 0.0, 100.0, 300.0, 100.0)])
        self.assertEqual(evaluate(_a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"]}), _ctx([], b_bad)).verdict, Verdict.FAIL)

    def test_pcb_stub_trace_max_length(self):
        # 端接走线 (100,100)→(300,100) 连两焊盘 + 100 mil (2.54mm) 悬空分叉残桩 (200,100)→(200,200) -> FAIL (>0.5mm)
        pads = [PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1), PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1)]
        main_tr = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 300.0, 100.0, record_id="main")
        stub_tr = PcbTrack("HS_P", 1, 6.0, 200.0, 100.0, 200.0, 200.0, record_id="stub")
        self.assertEqual(
            evaluate(_a("pcb_stub_trace_max_length", {"nets": ["HS_P"], "max_stub_mm": 0.5}), _ctx([], PcbBoard("s", pads=pads, tracks=[main_tr]))).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            evaluate(_a("pcb_stub_trace_max_length", {"nets": ["HS_P"], "max_stub_mm": 0.5}), _ctx([], PcbBoard("s", pads=pads, tracks=[main_tr, stub_tr]))).verdict,
            Verdict.FAIL,
        )

    def test_pcb_pad_to_pad_clearance_and_rotation_and_balance_real_breath_led(self):
        _meta, _as, ctx1 = build_context(CASE1)
        self.assertEqual(evaluate(_a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.1}), ctx1).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_component_rotation_alignment", {}), ctx1).verdict, Verdict.PASS)

        # 焊盘净距：两异网焊盘铜边相距 10 mil = 0.254mm < 0.5mm -> FAIL；相距 40 mil = 1.016mm -> PASS
        close_pads = [
            PcbPad("U1", "1", "N1", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U1", "2", "N2", 130.0, 100.0, 20.0, 20.0, 1),
        ]
        self.assertEqual(
            evaluate(_a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.5}), _ctx([], PcbBoard("p.epcb2", pads=close_pads))).verdict,
            Verdict.FAIL,
        )
        far_pads = [
            PcbPad("U1", "1", "N1", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U1", "2", "N2", 160.0, 100.0, 20.0, 20.0, 1),
        ]
        self.assertEqual(
            evaluate(_a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.5}), _ctx([], PcbBoard("p.epcb2", pads=far_pads))).verdict,
            Verdict.PASS,
        )

        # 非标准角度 37° -> FAIL
        b_rot = PcbBoard(path="r.epcb2", components={"U1": PcbComponent("U1", 100, 100, 37.0, 1)})
        self.assertEqual(evaluate(_a("pcb_component_rotation_alignment", {}), _ctx([], b_rot)).verdict, Verdict.FAIL)

        # 铜层均衡：L1 1000 mil vs L2 100 mil (10x > 3x) -> FAIL；L1 1000 mil vs L2 800 mil (1.25x) -> PASS
        b_bal = PcbBoard(
            path="bal.epcb2",
            tracks=[PcbTrack("A", 1, 6, 0, 0, 1000, 0), PcbTrack("B", 2, 6, 0, 0, 100, 0)],
        )
        balance_params = {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0}
        self.assertEqual(evaluate(_a("pcb_layer_copper_usage_balance", balance_params), _ctx([], b_bal)).verdict, Verdict.FAIL)
        b_bal_ok = PcbBoard(
            path="bal_ok.epcb2",
            tracks=[PcbTrack("A", 1, 6, 0, 0, 1000, 0), PcbTrack("B", 2, 6, 0, 0, 800, 0)],
        )
        r_bal = evaluate(_a("pcb_layer_copper_usage_balance", balance_params), _ctx([], b_bal_ok))
        self.assertEqual(r_bal.verdict, Verdict.PASS, r_bal.evidence)

    def test_pad_to_pad_clearance_respects_pad_rotation(self):
        # 两块 20×4 mil 焊盘均旋转 45°，中心相距 12 mil：
        # 按旧的非旋转轴对齐公式 y 向净距为 12-2-2=8 mil=0.2032mm（会误判 PASS）；
        # 实际同向旋转矩形沿局部 y 的净距为 12/√2-4≈4.485mil=0.1139mm < 0.2mm，应判 FAIL。
        pads = [
            PcbPad("U1", "1", "N1", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=45.0),
            PcbPad("U1", "2", "N2", 0.0, 12.0, 20.0, 4.0, 1, angle_deg=45.0),
        ]
        r = evaluate(
            _a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.2}),
            _ctx([], PcbBoard("rot.epcb2", pads=pads)),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

    def test_net_single_pin_orphan_check_catches_label_typo(self):
        _meta, _as, ctx1 = build_context(CASE1)
        self.assertEqual(evaluate(_a("net_single_pin_orphan_check", {}), ctx1).verdict, Verdict.PASS)

        # 拼写错误：I2C_SCL vs I2C_SLC -> 两个单引脚孤立网络！
        typo = _ctx([
            _comp("U1", {"1": "I2C_SCL", "2": "GND"}),
            _comp("U2", {"1": "I2C_SLC", "2": "GND"}),
        ])
        r = evaluate(_a("net_single_pin_orphan_check", {}), typo)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 2)

    def test_stub_trace_max_length_guards_pad_radius_and_endpoint_overflow(self):
        from unittest.mock import patch

        params = {"nets": ["HS"], "max_stub_mm": 1.0}
        # 1) 焊盘外接圆半径为 inf/nan 时，必须降级 UNVERIFIABLE 而非误判
        b_rad = PcbBoard(
            path="stub_rad.epcb2",
            pads=[PcbPad("U1", "1", "HS", 0.0, 0.0, 10.0, 10.0, 1)],
            tracks=[PcbTrack("HS", 1, 6.0, 0.0, 0.0, 200.0, 0.0, record_id="t1")],
        )
        with patch.object(PcbPad, "radius_mil", float("inf")):
            r_rad = evaluate(_a("pcb_stub_trace_max_length", params), _ctx([], b_rad))
        self.assertEqual(r_rad.verdict, Verdict.UNVERIFIABLE, r_rad.evidence)

        # 2) 走线端点到同网焊盘差值溢出为 inf 时，不得误报为悬空残桩 FAIL
        b_ov = PcbBoard(
            path="stub_ov.epcb2",
            pads=[PcbPad("U1", "1", "HS", 1e308, 0.0, 10.0, 10.0, 1)],
            tracks=[PcbTrack("HS", 1, 6.0, -1e308, 0.0, -1e308, 200.0, record_id="t_ov")],
        )
        r_ov = evaluate(_a("pcb_stub_trace_max_length", params), _ctx([], b_ov))
        self.assertEqual(r_ov.verdict, Verdict.UNVERIFIABLE, r_ov.evidence)

    def test_slot_cutout_clearance_guards_nan_edge_dist_and_overflow(self):
        from unittest.mock import patch

        # 1) 非首个开槽边返回 NaN 时，Python min([100, nan, ...]) 会静默吞掉 NaN；必须降级 UNVERIFIABLE
        b_nan = PcbBoard(
            path="cut_nan.epcb2",
            tracks=[PcbTrack("SIG", 1, 6.0, 500.0, 500.0, 600.0, 500.0, record_id="t1")],
        )
        params = {
            "min_clearance_mm": 0.5,
            "cutouts": [{"name": "SLOT1", "x_min_mm": 0.0, "y_min_mm": 0.0, "x_max_mm": 2.0, "y_max_mm": 2.0}],
        }
        with patch("assertboard.evidence.connectivity.segment_to_segment", side_effect=[100.0, float("nan"), 100.0, 100.0]):
            r_nan = evaluate(_a("pcb_slot_and_board_cutout_clearance", params), _ctx([], b_nan))
        self.assertEqual(r_nan.verdict, Verdict.UNVERIFIABLE, r_nan.evidence)

        # 2) 开槽 mm->mil 转换溢出时，焊盘检查不得误判 PASS
        b_ov = PcbBoard(
            path="cut_ov.epcb2",
            pads=[PcbPad("U1", "1", "SIG", 0.0, 0.0, 10.0, 10.0, 1)],
        )
        params_ov = {
            "min_clearance_mm": 0.5,
            "cutouts": [{"name": "HUGE", "x_min_mm": 1e307, "y_min_mm": 0.0, "x_max_mm": 1.1e307, "y_max_mm": 2.0}],
        }
        r_ov = evaluate(_a("pcb_slot_and_board_cutout_clearance", params_ov), _ctx([], b_ov))
        self.assertEqual(r_ov.verdict, Verdict.UNVERIFIABLE, r_ov.evidence)

    def test_antenna_crystal_guard_skips_overflowed_box_as_unverifiable(self):
        # 焊盘中心 -1e308 且宽 1.7e308 时 x0 (-1e308 - 8.5e307) 溢出为 -inf，不得把无关走线误报为穿越隔离区 FAIL
        board = PcbBoard(
            path="ant_ov.epcb2",
            pads=[PcbPad("Y1", "1", "XTAL", -1e308, 0.0, 1.7e308, 10.0, 1)],
            tracks=[PcbTrack("OTHER", 1, 6.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
        )
        r = evaluate(
            _a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"], "margin_mm": 1.0}),
            _ctx([], board),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_antenna_crystal_guard_rejects_bool_layer_on_unmodeled_arc(self):
        # 未建模铜圆弧 layer_id=True（bool==1）不得被当作合法层 ID 跳过 layer_filter={2}，须退回 UNVERIFIABLE
        board = PcbBoard(
            path="ant_bool.epcb2",
            pads=[PcbPad("Y1", "1", "XTAL", 0.0, 0.0, 20.0, 20.0, 2)],
            unmodeled_copper=[{"type": "ARC", "net": "OTHER", "layer_id": True}],
        )
        r = evaluate(
            _a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"], "margin_mm": 1.0, "layers": [2]}),
            _ctx([], board),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)


class TestRegistry140Kinds(unittest.TestCase):
    def test_exact_140_kinds_and_all_examples_valid(self):
        kinds = available_kinds()
        self.assertEqual(len(kinds), 144)
        self.assertEqual(len(KIND_SPECS), 144)
        self.assertEqual(len(PARAM_TYPES), 144)
        for k in kinds:
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(ex["kind"], k)
            errs = check_param_types(k, ex["params"])
            self.assertEqual(errs, [], f"{k} 示例参数校验失败: {errs}")


if __name__ == "__main__":
    unittest.main()
