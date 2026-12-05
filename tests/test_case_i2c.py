"""案例 3（i2c-pullup-min）回归测试：两个解析器缺陷 + 两个假设的实测验证。

为什么这个案例存在
------------------
案例 1 的 20 个器件**全在顶层且角度全为 0**，也没有删除过任何图元，因此：

1. 「旋转方向」与「底层是否需要镜像」两个假设无法从数据证伪；
2. 「底层器件的焊盘在哪一层」这条逻辑从未被触发；
3. 「删除图元后残留的空 body 墓碑记录」从未出现。

案例 3 故意安排 C1 放底层并旋转 90°、GND 只靠铺铜连通、并删除了 GND 走线与过孔，
正是为了让这三点接受真实数据检验。本文件固化这些结论，防止回归。

测试立场：每条修复都必须有**能触发**的用例。只断言「现在是对的」不够，
必须断言「当初错的地方现在被覆盖」。
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence import load_cpl, load_netlist, load_pcb  # noqa: E402
from assertboard.evidence.connectivity import analyze_board  # noqa: E402

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "i2c-pullup-min")
NETLIST = os.path.join(CASE, "export", "i2c-pullup-min-netlist.net")
EXPORT = os.path.join(CASE, "export")
PCB = os.path.join(CASE, "pcb", "PCB1.epcb2")
CPL = os.path.join(EXPORT, "i2c-pullup-min-cpl.xlsx")


def make_ctx() -> Context:
    return Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT, pcb_path=PCB)


def assertion(kind: str, params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict({"id": aid, "kind": kind, "description": "测试", "params": params})


class TestBottomSidePads(unittest.TestCase):
    """缺陷一：底层器件的焊盘层曾被误判为顶层。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_c1_is_on_bottom_side(self):
        c = self.board.components["C1"]
        self.assertEqual(c.layer_id, 2)
        self.assertEqual(c.side, "BOTTOM")
        self.assertAlmostEqual(c.angle, 90.0)

    def test_bottom_component_pads_are_on_bottom_layer(self):
        """封装库里的 PAD 记录按顶层定义；器件翻到底层后焊盘必须在底层。

        曾按库里的 layerId=1 判定，导致底层走线被判不导通、VCC 假分裂。
        """
        pads = self.board.pads_of("C1")
        self.assertEqual(len(pads), 2)
        for p in pads:
            self.assertEqual(p.layer_id, 2, f"C1.{p.pin} 应在底层")

    def test_top_components_keep_top_pads(self):
        for p in self.board.pads_of("U1"):
            self.assertEqual(p.layer_id, 1)

    def test_through_hole_pads_stay_multi_layer(self):
        """通孔焊盘必须保持跨层，不能被改成单层。"""
        for p in self.board.pads_of("J1"):
            self.assertEqual(p.layer_id, 12)

    def test_vcc_is_fully_connected(self):
        """修复后 VCC 必须连通——底层走线连到 C1.1。

        修复前因焊盘层误判，VCC 被判分裂，与 DRC 0 错误矛盾。
        """
        res = analyze_board(self.board)
        self.assertTrue(res["VCC"].fully_connected, f"VCC 分组: {res['VCC'].groups}")


class TestTombstoneRecords(unittest.TestCase):
    """缺陷二：空 body 的墓碑记录曾被解析成 (0,0)、孔径 0 的幽灵过孔。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_file_actually_contains_tombstones(self):
        """先确认被测对象真的有墓碑记录，否则本组测试是空的。"""
        s = self.board.parse_stats
        self.assertGreaterEqual(s.empty_body.get("LINE", 0), 29)
        self.assertGreaterEqual(s.empty_body.get("VIA", 0), 6)

    def test_tombstones_are_not_parse_failures(self):
        self.assertEqual(self.board.parse_stats.bad_records, 0)

    def test_no_phantom_vias(self):
        """幽灵过孔会让 pcb_via_size 误报 FAIL（孔径 0 < 下限）。"""
        for v in self.board.vias:
            self.assertGreater(v.hole_mil, 0, f"存在无效过孔: {v}")
            self.assertGreater(v.diameter_mil, v.hole_mil)
            self.assertTrue(v.net, "过孔必须带网络名")

    def test_via_count_is_real(self):
        # 1 个 SCL 过孔（自动布线）+ 5 个 GND 过孔（焊盘中心 via-in-pad）
        self.assertEqual(len(self.board.vias), 6)
        self.assertEqual(sum(1 for v in self.board.vias if v.net == "GND"), 5)

    def test_via_size_assertion_passes(self):
        r = evaluate(assertion("pcb_via_size", {"min_hole_mm": 0.2, "min_diameter_mm": 0.4}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_parse_integrity_assertion_passes(self):
        r = evaluate(assertion("pcb_parse_integrity", {"max_bad_records": 0}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("解析失败 0 条", r.evidence)


class TestRotationAndMirrorHypothesis(unittest.TestCase):
    """假设验证：旋转方向与底层镜像——案例 1 无法证伪，案例 3 可以。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)
        cls.cpl = {r.designator: r for r in load_cpl(CPL)}

    def test_mid_coordinates_match_cpl(self):
        for des, c in self.board.components.items():
            row = self.cpl[des]
            mx = float(row.mid_x.replace("mm", ""))
            my = float(row.mid_y.replace("mm", ""))
            self.assertAlmostEqual(c.x_mm, mx, delta=0.01, msg=des)
            self.assertAlmostEqual(c.y_mm, my, delta=0.01, msg=des)

    def test_pad1_coordinates_match_cpl_for_all_components(self):
        """pad1 绝对坐标与坐标文件一致，即「逆时针旋转 + 底层不镜像」成立。

        C1 是关键：它在底层且旋转 90°。若底层需要 x 镜像，
        其 pad1 会落到另一侧，误差会是 2×27.5mil ≈ 1.4mm，远超容差。
        """
        checked = 0
        for p in self.board.pads:
            if p.pin != "1":
                continue
            row = self.cpl.get(p.designator)
            if row is None:
                continue
            px = float(row.pad_x.replace("mm", ""))
            py = float(row.pad_y.replace("mm", ""))
            self.assertAlmostEqual(p.x_mil * 0.0254, px, delta=0.01, msg=f"{p.designator}.1 X")
            self.assertAlmostEqual(p.y_mil * 0.0254, py, delta=0.01, msg=f"{p.designator}.1 Y")
            checked += 1
        self.assertEqual(checked, 5, "5 个器件的首脚都应参与核对")

    def test_cpl_reports_bottom_and_rotation(self):
        """坐标文件独立记录了 C1 在底层、旋转 90°，与 PCB 解析一致。"""
        row = self.cpl["C1"]
        self.assertIn(row.layer.upper(), ("B", "BOTTOM"))
        self.assertAlmostEqual(float(row.rotation), 90.0, delta=0.1)

    def test_cpl_match_assertion_passes(self):
        r = evaluate(assertion("pcb_cpl_match", {"tolerance_mm": 0.05}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)


class TestPourDowngradeOnRealData(unittest.TestCase):
    """铺铜降级路径首次在真实工程上验证。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_pour_is_stored_as_pour_record(self):
        """实测结论：JLCEDA 的覆铜是 POUR 记录（边框）+ POURED 记录（实际铜皮）。

        早期实现按「铜层上的 POLY」识别覆铜，在真实工程上不会命中；
        现已按 POUR 归类，但仍**不解释几何**。
        """
        self.assertEqual(len(self.board.pours), 1)
        pour = self.board.pours[0]
        self.assertEqual(pour.net, "GND")
        self.assertEqual(pour.layer_id, 2)
        self.assertEqual(pour.name, "GND_BOTTOM")
        self.assertTrue(pour.polygons, "覆铜边框应含多边形")

    def test_actual_copper_fill_is_recorded_but_not_interpreted(self):
        """POURED.pourFill 是裁剪后的实际铜皮（含 ARC 段），本引擎只记录不解释。"""
        self.assertEqual(len(self.board.poured), 1)
        self.assertGreater(self.board.poured[0]["fill_count"], 0)
        self.assertEqual(self.board.unmodeled_copper, [], "POUR/POURED 已单独识别，不应再落入未建模列表")

    def test_gnd_is_split_but_uncertain(self):
        res = analyze_board(self.board)
        gnd = res["GND"]
        self.assertFalse(gnd.fully_connected, "GND 故意只靠铺铜连通，走线层面必然分裂")
        self.assertTrue(gnd.uncertain)
        self.assertTrue(gnd.needs_manual_check)

    def test_routed_assertion_is_unverifiable_not_fail(self):
        """核心：不能误报为「未布通」，也不能谎称连通。"""
        r = evaluate(assertion("pcb_net_routed", {}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("GND", r.note)
        self.assertIn("人工确认", r.note)

    def test_other_nets_are_still_judged_normally(self):
        """降级不能波及无关网络。"""
        res = analyze_board(self.board)
        for net in ("VCC", "SDA", "SCL"):
            self.assertTrue(res[net].fully_connected, net)
            self.assertFalse(res[net].uncertain, net)


class TestCase3Acceptance(unittest.TestCase):
    """案例 3 整体验收结果。"""

    def test_netlist_matches_intent(self):
        nl = load_netlist(NETLIST)
        self.assertEqual(len(nl.components), 5)
        members = nl.net_members()
        self.assertEqual(sorted(members), ["GND", "SCL", "SDA", "VCC"])
        self.assertEqual(len(members["GND"]), 7)
        self.assertEqual(len(members["VCC"]), 5)

    def test_no_floating_pins(self):
        nl = load_netlist(NETLIST)
        floating = [
            f"{c.designator}.{p.number}"
            for c in nl.components.values()
            for p in c.pins.values()
            if p.is_floating
        ]
        self.assertEqual(floating, [])

    def test_pullups_exist_as_topology(self):
        """上拉必须是「信号与 VCC 之间有电阻」，不是「板上存在电阻」。"""
        ctx = make_ctx()
        for net in ("SDA", "SCL"):
            r = evaluate(
                assertion("topology_path", {"from": {"net": net}, "to": {"net": "VCC"}, "via": ["R"]}),
                ctx,
            )
            self.assertEqual(r.verdict, Verdict.PASS, net)

    def test_full_run_has_no_failures(self):
        """整套断言集不得有 FAIL——本案例的 3 条 UNVERIFIABLE 是设计意图的一部分。"""
        import json

        with open(os.path.join(CASE, "assertions.json"), encoding="utf-8") as f:
            doc = json.load(f)
        ctx = make_ctx()
        fails = []
        for a in doc["assertions"]:
            r = evaluate(Assertion.from_dict(a), ctx)
            if r.verdict == Verdict.FAIL:
                fails.append((a["id"], r.violations[0].describe() if r.violations else ""))
        self.assertEqual(fails, [], f"不应有 FAIL: {fails}")


if __name__ == "__main__":
    unittest.main()
