"""100 类全覆盖里程碑断言测试（第 91–100 类）：正反向与真实工程验证。"""

from __future__ import annotations

import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
CASE1 = os.path.join(REPO, "cases", "breath-led")
CASE4 = os.path.join(REPO, "cases", "ldo-3v3-min")
CASE8 = os.path.join(REPO, "cases", "eight-layer-hs")

sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.engine import build_context  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import (  # noqa: E402
    PcbBoard,
    PcbComponent,
    PcbPad,
    PcbSilkMark,
    PcbTrack,
    PcbVia,
)
from assertboard.llm.prompt import KIND_SPECS, check_param_types  # noqa: E402


def _a(kind: str, params: dict, aid: str = "T-100") -> Assertion:
    return Assertion(id=aid, kind=kind, description=kind, params=params, source="test")


def _mk_comp(des: str, pins: dict[str, str], *, value: str = "") -> Component:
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


def _ctx_nl(comps: list[Component], pcb: PcbBoard | None = None) -> Context:
    nl = Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})
    ctx = Context(case_dir=".", netlist_path="", export_dir="")
    ctx.netlist = nl
    ctx.netlist_error = ""
    if pcb is not None:
        ctx._pcb = pcb
        ctx._pcb_loaded = True
    return ctx


class TestCircuitAndInterfaceKinds(unittest.TestCase):
    def test_usb_cc_and_vbus_protection_real_breath_led_and_shorted_cc_fail(self):
        # 真实工程 breath-led：J1.A5=CC1 经 R6=5.1kΩ 接地，J1.B5=CC2 经 R7=5.1kΩ 接地，C2=10uF 跨接 VBUS-GND
        _meta, _as, ctx = build_context(CASE1)
        r = evaluate(
            _a(
                "usb_cc_and_vbus_protection",
                {"connector": "J1", "cc1_pin": "A5", "cc2_pin": "B5", "vbus_net": "VBUS", "require_vbus_cap": True},
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)

        # 经典翻车：CC1 与 CC2 短接共用一颗 5.1kΩ 电阻
        bad_ctx = _ctx_nl(
            [
                _mk_comp("J1", {"A5": "CC_SHARED", "B5": "CC_SHARED", "A4": "VBUS"}),
                _mk_comp("R1", {"1": "CC_SHARED", "2": "GND"}, value="5.1kΩ"),
            ]
        )
        r_bad = evaluate(
            _a("usb_cc_and_vbus_protection", {"connector": "J1", "cc1_pin": "A5", "cc2_pin": "B5"}),
            bad_ctx,
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertTrue(any("短接" in v.actual or "共用" in v.detail for v in r_bad.violations))

    def test_can_rs485_termination_single_split_and_missing(self):
        # 标准 120Ω 单终端
        ctx_ok = _ctx_nl([_mk_comp("R1", {"1": "CAN_H", "2": "CAN_L"}, value="120Ω")])
        r_ok = evaluate(_a("can_rs485_termination_present", {"net_p": "CAN_H", "net_n": "CAN_L"}), ctx_ok)
        self.assertEqual(r_ok.verdict, Verdict.PASS)

        # 分裂终端：2×60Ω + 4.7nF 对地
        ctx_split = _ctx_nl(
            [
                _mk_comp("R1", {"1": "CAN_H", "2": "CAN_MID"}, value="60Ω"),
                _mk_comp("R2", {"1": "CAN_MID", "2": "CAN_L"}, value="60Ω"),
                _mk_comp("C1", {"1": "CAN_MID", "2": "GND"}, value="4.7nF"),
            ]
        )
        r_sp = evaluate(_a("can_rs485_termination_present", {"net_p": "CAN_H", "net_n": "CAN_L"}), ctx_split)
        self.assertEqual(r_sp.verdict, Verdict.PASS)

        # 缺失终端
        ctx_miss = _ctx_nl([_mk_comp("U1", {"6": "CAN_L", "7": "CAN_H"})])
        r_miss = evaluate(_a("can_rs485_termination_present", {"net_p": "CAN_H", "net_n": "CAN_L"}), ctx_miss)
        self.assertEqual(r_miss.verdict, Verdict.FAIL)

    def test_reset_rc_and_boot_strap_pass_and_floating_boot_fail(self):
        ctx_ok = _ctx_nl(
            [
                _mk_comp("U1", {"7": "NRST", "44": "BOOT0_N"}),
                _mk_comp("R1", {"1": "NRST", "2": "3V3"}, value="10kΩ"),
                _mk_comp("C1", {"1": "NRST", "2": "GND"}, value="100nF"),
                _mk_comp("R2", {"1": "BOOT0_N", "2": "GND"}, value="10kΩ"),
            ]
        )
        params = {
            "mcu": "U1",
            "reset_pin": "7",
            "vcc_net": "3V3",
            "gnd_net": "GND",
            "pullup_range_ohm": [4700, 20000],
            "cap_range_f": [1e-8, 1e-6],
            "boot_pins": [{"pin": "44", "target_net": "GND", "via_resistor": True}],
        }
        self.assertEqual(evaluate(_a("reset_rc_and_boot_strap", params), ctx_ok).verdict, Verdict.PASS)

        # BOOT0 悬空 + 缺复位电容
        ctx_bad = _ctx_nl(
            [
                _mk_comp("U1", {"7": "NRST", "44": ""}),
                _mk_comp("R1", {"1": "NRST", "2": "3V3"}, value="10kΩ"),
            ]
        )
        r_bad = evaluate(_a("reset_rc_and_boot_strap", params), ctx_bad)
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertGreaterEqual(len(r_bad.violations), 2)

    def test_current_sense_kelvin_and_shunt_pass_and_shorted_fail(self):
        ctx_ok = _ctx_nl(
            [
                _mk_comp("R10", {"1": "IS_P", "2": "IS_N"}, value="50mΩ"),
                _mk_comp("R11", {"1": "IS_P", "2": "AMP_P"}, value="10Ω"),
                _mk_comp("R12", {"1": "IS_N", "2": "AMP_N"}, value="10Ω"),
                _mk_comp("U4", {"3": "AMP_P", "4": "AMP_N"}),
            ]
        )
        params = {
            "shunt": "R10",
            "amp": "U4",
            "sense_plus_pin": "3",
            "sense_minus_pin": "4",
            "shunt_range_ohm": [0.04, 0.06],
        }
        self.assertEqual(evaluate(_a("current_sense_kelvin_and_shunt", params), ctx_ok).verdict, Verdict.PASS)

        # IN+/IN- 短接在一起
        ctx_bad = _ctx_nl(
            [
                _mk_comp("R10", {"1": "IS_P", "2": "IS_N"}, value="50mΩ"),
                _mk_comp("U4", {"3": "IS_P", "4": "IS_P"}),
            ]
        )
        self.assertEqual(evaluate(_a("current_sense_kelvin_and_shunt", params), ctx_bad).verdict, Verdict.FAIL)

    def test_ldo_buck_in_out_caps_real_case4_and_missing_vout_cap_fail(self):
        _meta, _as, ctx = build_context(CASE4)
        # 真实工程 ldo-3v3-min：U1 为 3.3V LDO，输入 VBUS / 输出 V3V3 均有去耦电容
        u1 = ctx.netlist.by_designator("U1")
        nets = sorted({p.net for p in u1.pins.values() if p.net and p.net != "GND"})
        self.assertGreaterEqual(len(nets), 2)
        r_real = evaluate(
            _a(
                "ldo_buck_in_out_caps",
                {"regulator": "U1", "vin_net": nets[0], "vout_net": nets[1], "gnd_net": "GND", "max_distance_mm": 15.0},
            ),
            ctx,
        )
        self.assertEqual(r_real.verdict, Verdict.PASS, r_real.evidence)

        # 缺输出电容 + EN 悬空
        ctx_bad = _ctx_nl(
            [
                _mk_comp("U1", {"1": "VIN", "2": "GND", "3": "", "5": "VOUT"}),
                _mk_comp("C1", {"1": "VIN", "2": "GND"}, value="10uF"),
            ]
        )
        r_bad = evaluate(
            _a(
                "ldo_buck_in_out_caps",
                {"regulator": "U1", "vin_net": "VIN", "vout_net": "VOUT", "gnd_net": "GND", "en_pin": "3"},
            ),
            ctx_bad,
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)
        self.assertGreaterEqual(len(r_bad.violations), 2)


class TestPcbDfmAndSafetyKinds(unittest.TestCase):
    def test_pcb_creepage_hv_clearance_pass_and_violation(self):
        # 100 mil = 2.54 mm；走线中心距 200 mil (5.08mm) - 10 mil 宽 = 4.826mm >= 2.5mm -> PASS
        b_ok = PcbBoard(
            path="hv.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack("HV_BUS", 1, 10.0, 0.0, 0.0, 0.0, 200.0, record_id="t_hv"),
                PcbTrack("GND", 1, 10.0, 200.0, 0.0, 200.0, 200.0, record_id="t_lv"),
            ],
        )
        r_ok = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 2.5}),
            _ctx_nl([], b_ok),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)

        # 间距仅 50 mil - 10 mil = 40 mil = 1.016 mm < 2.5 mm -> FAIL
        b_bad = PcbBoard(
            path="hv.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack("HV_BUS", 1, 10.0, 0.0, 0.0, 0.0, 200.0, record_id="t_hv"),
                PcbTrack("GND", 1, 10.0, 50.0, 0.0, 50.0, 200.0, record_id="t_lv"),
            ],
        )
        r_bad = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 2.5}),
            _ctx_nl([], b_bad),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)

    def test_pcb_creepage_hv_clearance_uses_rotated_pad_rectangle(self):
        # 10×10 高压焊盘旋转 45°，距竖直 GND 走线中心 10 mil（线宽 2 mil）：
        # 圆近似半径 5 mil 时净距=10-5-1=4 mil=0.1016mm（会误判 PASS）；
        # 旋转矩形真实外沿 7.071 mil，净距=10-7.071-1=1.929 mil=0.0490mm < 0.08mm，应判 FAIL。
        b_rot = PcbBoard(
            path="hv-rot.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            pads=[PcbPad("U1", "1", "HV_BUS", 0.0, 0.0, 10.0, 10.0, 1, angle_deg=45.0)],
            tracks=[PcbTrack("GND", 1, 2.0, 10.0, -50.0, 10.0, 50.0, record_id="t_lv")],
        )
        r_rot = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 0.08}),
            _ctx_nl([], b_rot),
        )
        self.assertEqual(r_rot.verdict, Verdict.FAIL, r_rot.evidence)

        # 20×4 长条高压焊盘距上方水平 GND 走线中心 6 mil（线宽 2 mil）：
        # 圆近似半径 10 mil 会算成 0（误判 FAIL）；实际矩形上沿仅 2 mil，净距=6-2-1=3 mil=0.0762mm >= 0.05mm -> PASS。
        b_long = PcbBoard(
            path="hv-long.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            pads=[PcbPad("U2", "1", "HV_BUS", 0.0, 0.0, 20.0, 4.0, 1)],
            tracks=[PcbTrack("GND", 1, 2.0, -50.0, 6.0, 50.0, 6.0, record_id="t_lv2")],
        )
        r_long = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 0.05}),
            _ctx_nl([], b_long),
        )
        self.assertEqual(r_long.verdict, Verdict.PASS, r_long.evidence)

    def test_pcb_creepage_hv_clearance_rejects_overlapping_net_lists(self):
        r = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["HV_BUS", "GND"], "min_clearance_mm": 2.5}),
            _ctx_nl([], PcbBoard(path="p.epcb2")),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("不能包含同名网络", r.note)
        self.assertIn("HV_BUS", r.note)

    def test_pcb_tombstone_pad_symmetry_real_and_asymmetric_fail(self):
        _meta, _as, ctx1 = build_context(CASE1)
        r_real = evaluate(_a("pcb_tombstone_pad_symmetry", {"max_width_ratio": 2.5}), ctx1)
        self.assertEqual(r_real.verdict, Verdict.PASS, r_real.evidence)

        # 一端 6 mil 细线、另一端 40 mil 粗电源线（6.67x > 2.5x）-> FAIL
        b_bad = PcbBoard(
            path="tomb.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            components={"R1": PcbComponent("R1", 100.0, 100.0, 0.0, 1)},
            pads=[
                PcbPad("R1", "1", "SIG", 80.0, 100.0, 20.0, 20.0, 1),
                PcbPad("R1", "2", "VCC", 120.0, 100.0, 20.0, 20.0, 1),
            ],
            tracks=[
                PcbTrack("SIG", 1, 6.0, 0.0, 100.0, 80.0, 100.0),
                PcbTrack("VCC", 1, 40.0, 120.0, 100.0, 240.0, 100.0),
            ],
        )
        r_bad = evaluate(_a("pcb_tombstone_pad_symmetry", {"max_width_ratio": 2.5}), _ctx_nl([], b_bad))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)

        # 两焊盘真实相连走线均为 6 mil；SIG 焊盘上方 y=126 有一条 40 mil 粗线，其铜边距焊盘仍有 4 mil 间隙。
        # 旧外接圆半径 10.198 mil 会把这条不相连粗线误算为热连接（6.67x FAIL），精确矩形距离应判定不连接并 PASS。
        b_exact = PcbBoard(
            path="tomb_exact.epcb2",
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            components={"R1": PcbComponent("R1", 100.0, 100.0, 0.0, 1)},
            pads=[
                PcbPad("R1", "1", "SIG", 80.0, 100.0, 20.0, 4.0, 1, angle_deg=0.0),
                PcbPad("R1", "2", "VCC", 120.0, 100.0, 20.0, 4.0, 1, angle_deg=0.0),
            ],
            tracks=[
                PcbTrack("SIG", 1, 6.0, 80.0, 100.0, 0.0, 100.0, record_id="sig_real"),
                PcbTrack("VCC", 1, 6.0, 120.0, 100.0, 200.0, 100.0, record_id="vcc_real"),
                PcbTrack("SIG", 1, 40.0, 0.0, 126.0, 60.0, 126.0, record_id="sig_ghost"),
            ],
        )
        r_exact = evaluate(_a("pcb_tombstone_pad_symmetry", {"max_width_ratio": 2.5}), _ctx_nl([], b_exact))
        self.assertEqual(r_exact.verdict, Verdict.PASS, r_exact.evidence)

    def test_pcb_fiducial_markers_present_ok_and_collinear_fail(self):
        outline = [(0.0, 0.0), (2000.0, 0.0), (2000.0, 1500.0), (0.0, 1500.0)]
        b_ok = PcbBoard(
            path="fid.epcb2",
            outline_points=outline,
            components={
                "FID1": PcbComponent("FID1", 200.0, 200.0, 0.0, 1),
                "FID2": PcbComponent("FID2", 1800.0, 200.0, 0.0, 1),
                "FID3": PcbComponent("FID3", 200.0, 1300.0, 0.0, 1),
            },
        )
        self.assertEqual(
            evaluate(_a("pcb_fiducial_markers_present", {"min_count": 3}), _ctx_nl([], b_ok)).verdict,
            Verdict.PASS,
        )

        # 3 个 Mark 点共线（都在 y=200）-> FAIL
        b_col = PcbBoard(
            path="fid.epcb2",
            outline_points=outline,
            components={
                "FID1": PcbComponent("FID1", 200.0, 200.0, 0.0, 1),
                "FID2": PcbComponent("FID2", 1000.0, 200.0, 0.0, 1),
                "FID3": PcbComponent("FID3", 1800.0, 200.0, 0.0, 1),
            },
        )
        self.assertEqual(
            evaluate(_a("pcb_fiducial_markers_present", {"min_count": 3}), _ctx_nl([], b_col)).verdict,
            Verdict.FAIL,
        )

    def test_pcb_via_to_via_clearance_real_and_too_close_fail(self):
        _meta, _as, ctx1 = build_context(CASE1)
        r_real = evaluate(_a("pcb_via_to_via_clearance", {"min_hole_wall_mm": 0.25}), ctx1)
        self.assertEqual(r_real.verdict, Verdict.PASS, r_real.evidence)

        # 两过孔中心距 16 mil = 0.4064 mm，孔径均 12 mil = 0.3048 mm -> 孔壁净距 0.1016 mm < 0.25 mm -> FAIL
        b_bad = PcbBoard(
            path="v2v.epcb2",
            vias=[
                PcbVia("N1", 100.0, 100.0, 12.0, 24.0, record_id="v1"),
                PcbVia("N2", 116.0, 100.0, 12.0, 24.0, record_id="v2"),
            ],
        )
        r_bad = evaluate(
            _a("pcb_via_to_via_clearance", {"min_hole_wall_mm": 0.25, "diff_net_only": True}),
            _ctx_nl([], b_bad),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL)

    def test_silkscreen_over_rotated_and_elongated_pad(self):
        # 旋转 45° 焊盘：点 (6,6) 位于旋转焊盘内部，旧轴对齐判定会漏报 PASS。
        pad45 = PcbPad("R1", "1", "SIG", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=45.0)
        b_rot = PcbBoard(
            path="silk-rot.epcb2",
            pads=[pad45],
            silk_marks=[PcbSilkMark(layer_id=3, kind="string", x_mil=6.0, y_mil=6.0, text="R1", record_id="s1")],
        )
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx_nl([], b_rot)).verdict, Verdict.FAIL)

        # 长条焊盘 40×10，竖直丝印线段 x=15 贯穿焊盘，旧“内切圆半径 min(hw,hh)=5”会漏报。
        pad = PcbPad("R2", "1", "SIG", 0.0, 0.0, 40.0, 10.0, 1)
        b_line = PcbBoard(
            path="silk-line.epcb2",
            pads=[pad],
            silk_marks=[PcbSilkMark(
                layer_id=3, kind="line", x_mil=15.0, y_mil=-20.0, record_id="s2",
                points=((15.0, -20.0), (15.0, 20.0)),
            )],
        )
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx_nl([], b_line)).verdict, Verdict.FAIL)

    def test_pcb_silkscreen_over_pad_pass_and_overlap_fail(self):
        pad = PcbPad("R1", "1", "SIG", 100.0, 100.0, 30.0, 30.0, 1)
        b_ok = PcbBoard(
            path="silk.epcb2",
            pads=[pad],
            silk_marks=[PcbSilkMark(layer_id=3, kind="string", x_mil=200.0, y_mil=200.0, text="R1", record_id="s1")],
        )
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx_nl([], b_ok)).verdict, Verdict.PASS)

        # 丝印文本落在焊盘中心 (100, 100) -> FAIL
        b_bad = PcbBoard(
            path="silk.epcb2",
            pads=[pad],
            silk_marks=[PcbSilkMark(layer_id=3, kind="string", x_mil=102.0, y_mil=98.0, text="R1", record_id="s2")],
        )
        r_bad = evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx_nl([], b_bad))
        self.assertEqual(r_bad.verdict, Verdict.FAIL)

    def test_pcb_creepage_hv_clearance_rejects_bool_pour_layer_id(self):
        from assertboard.evidence.pcb import PcbPour

        # HV 铺铜 layer_id=True 不得通过 isinstance(layer_id, int) 伪装成顶层铜皮 L1
        outer = [-10, -10, "L", 10, -10, 10, 10, -10, 10, -10, -10]
        board = PcbBoard(
            path="hv_bool.epcb2",
            copper_layer_ids={1, 2},
            pads=[PcbPad("U1", "1", "GND", 500.0, 0.0, 20.0, 20.0, 1)],
            pours=[PcbPour("HV_BUS", True, record_id="p_bool", has_fill_record=True)],  # type: ignore[arg-type]
            filled_pours={"p_bool": [{"fill": True, "path": [outer]}]},
        )
        r = evaluate(
            _a("pcb_creepage_hv_clearance", {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 2.5, "layers": [2]}),
            _ctx_nl([], board),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)


class TestHundredKindsRegistry(unittest.TestCase):
    def test_exact_100_kinds_and_all_examples_validate(self):
        kinds = available_kinds()
        self.assertGreaterEqual(len(kinds), 100)
        for k in kinds:
            spec = KIND_SPECS[k]
            ex = spec["example"]
            self.assertEqual(ex["kind"], k)
            errs = check_param_types(k, ex["params"])
            self.assertEqual(errs, [], f"{k} 示例参数校验失败: {errs}")


if __name__ == "__main__":
    unittest.main()
