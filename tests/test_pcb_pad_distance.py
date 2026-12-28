"""几何断言测试（pcb_pad_distance：两组焊盘之间的最小中心距）。

为什么需要这个求值器
--------------------
拓扑断言（`topology_path`）只能证明「去耦电容跨接在 VCC 与 GND 之间」，
证明不了「电容离电源引脚够近」。项目简述里举的意图例子本身就包含距离
（「所有电源引脚 100nF 去耦且距离 < 5mm」），但**三个案例的意图都没有规定距离阈值**，
案例 4 的 `intent.md` 甚至明写「本板不含去耦距离几何断言」。

因此这条断言**不进任何案例的断言集**（没有意图依据就不加断言，见案例 1 的 D02 纪律），
本测试只验证引擎能力与判定口径；`test_not_used_by_any_case` 把这条纪律锁住。

测试立场
--------
- 必须有能触发 FAIL 的用例（只测 PASS 等于没测判定逻辑）
- 取不到焊盘坐标时必须 UNVERIFIABLE：不得伪装成 PASS，也不得误报成 FAIL
- 断言定义有误（参数缺失 / 阈值非正 / from 与 to 同一焊盘集）必须 ERROR，不能静默 PASS
- 多焊盘取**最小**距离；跨层照常判定，但证据必须写明两层（2D 距离会低估回路长度）
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.pcb import load_pcb  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402

MIL = 0.0254
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases")
CASE3 = os.path.join(ROOT, "i2c-pullup-min")
CASE4 = os.path.join(ROOT, "ldo-3v3-min")


def make_ctx(case: str, with_pcb: bool = True) -> Context:
    name = os.path.basename(case)
    return Context(
        case_dir=case,
        netlist_path=os.path.join(case, "export", f"{name}-netlist.net"),
        export_dir=os.path.join(case, "export"),
        pcb_path=os.path.join(case, "pcb", "PCB1.epcb2") if with_pcb else "",
    )


def assertion(params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict(
        {
            "id": aid,
            "kind": "pcb_pad_distance",
            "description": "测试",
            "params": params,
        }
    )


def run(ctx: Context, params: dict):
    return evaluate(assertion(params), ctx)


def board_of(case: str):
    return load_pcb(os.path.join(case, "pcb", "PCB1.epcb2"))


def min_dist(board, a: str, pin_a, b: str, pin_b) -> float:
    """按求值器同一口径算最小中心距（测试里的独立实现，用于交叉核对）。"""
    pa = [p for p in board.pads_of(a) if pin_a is None or p.pin == str(pin_a)]
    pb = [p for p in board.pads_of(b) if pin_b is None or p.pin == str(pin_b)]
    return min(math.hypot(x.x_mil - y.x_mil, x.y_mil - y.y_mil) * MIL for x in pa for y in pb)


def shift_pads(board, designator: str, dx_mm: float, dy_mm: float) -> None:
    """把某器件的全部焊盘平移（内存变异，不改文件）。"""
    for p in board.pads:
        if p.designator == designator:
            p.x_mil += dx_mm / MIL
            p.y_mil += dy_mm / MIL


class TestRealBoardMeasurements(unittest.TestCase):
    """真实板上的实测距离：既是能力证据，也是解析器的回归锁。"""

    def test_case3_decoupling_cap_to_vcc_pin(self):
        """案例 3：C1（底层、旋转 90°）到 U1.8（VCC）实测 9.71mm，5mm 阈值下判 FAIL。"""
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "8"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertAlmostEqual(min_dist(board_of(CASE3), "C1", None, "U1", "8"), 9.713, places=2)
        self.assertIn("9.713", r.evidence)
        self.assertIn("C1.2", r.evidence)
        self.assertIn("U1.8", r.evidence)
        # 跨层：证据必须写明两层，并提示 2D 距离会低估回路长度
        self.assertIn("两层不同", r.evidence)

    def test_case3_passes_with_looser_threshold(self):
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "8"}, "max_mm": 10})
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_case4_input_cap_within_5mm(self):
        """案例 4：输入电容 C1 到 U1.3（VIN）实测 4.28mm，5mm 阈值下判 PASS。"""
        ctx = make_ctx(CASE4)
        r = run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "3"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertAlmostEqual(min_dist(board_of(CASE4), "C1", None, "U1", "3"), 4.282, places=2)
        self.assertIn("4.282", r.evidence)

    def test_case4_output_cap_exceeds_5mm(self):
        """案例 4：输出电容 C2 到 U1.2（3V3）实测 8.18mm，5mm 阈值下判 FAIL。"""
        ctx = make_ctx(CASE4)
        r = run(ctx, {"from": {"designator": "C2"}, "to": {"designator": "U1", "pin": "2"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertAlmostEqual(min_dist(board_of(CASE4), "C2", None, "U1", "2"), 8.183, places=2)
        self.assertEqual(len(r.violations), 1)
        self.assertEqual(r.violations[0].designator, "C2")
        self.assertIn("≤ 5.0mm", r.violations[0].expected)
        self.assertIn("8.183", r.violations[0].actual)
        # 违反项必须带 PCB 坐标，工程师才能据此定位
        self.assertTrue(r.violations[0].pcb_x_mm)
        self.assertTrue(r.violations[0].pcb_y_mm)

    def test_threshold_boundary_is_inclusive(self):
        """阈值等于实测距离时判 PASS（≤ 口径），略小即 FAIL。"""
        board = board_of(CASE4)
        d = min_dist(board, "C2", None, "U1", "2")
        ctx = make_ctx(CASE4)
        params = {"from": {"designator": "C2"}, "to": {"designator": "U1", "pin": "2"}}
        self.assertEqual(run(ctx, {**params, "max_mm": d}).verdict, Verdict.PASS)
        self.assertEqual(run(ctx, {**params, "max_mm": d - 0.001}).verdict, Verdict.FAIL)

    def test_from_to_are_symmetric(self):
        """交换 from / to 必须得到同一中心距与同一判定（证据里的焊盘数与坐标顺序会互换）。"""
        ctx = make_ctx(CASE4)
        a = run(ctx, {"from": {"designator": "C2"}, "to": {"designator": "U1", "pin": "2"}, "max_mm": 5})
        b = run(ctx, {"from": {"designator": "U1", "pin": "2"}, "to": {"designator": "C2"}, "max_mm": 5})
        self.assertEqual(a.verdict, b.verdict)
        dist_a = re.search(r"中心距 ([0-9.]+)mm", a.evidence)
        dist_b = re.search(r"中心距 ([0-9.]+)mm", b.evidence)
        self.assertIsNotNone(dist_a)
        self.assertIsNotNone(dist_b)
        self.assertEqual(dist_a.group(1), dist_b.group(1))
        self.assertEqual(dist_a.group(1), "8.183")

    def test_all_pads_uses_the_minimum(self):
        """省略 pin 时取该器件全部焊盘，并报告全局最小的一对。"""
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": {"designator": "U1"}, "to": {"designator": "C1"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("from 8 个焊盘 × to 2 个焊盘", r.evidence)
        self.assertAlmostEqual(min_dist(board_of(CASE3), "U1", None, "C1", None), 6.023, places=2)
        self.assertIn("6.023", r.evidence)

    def test_single_pin_on_both_sides(self):
        board = board_of(CASE3)
        expected = min_dist(board, "C1", "1", "U1", "8")
        ctx = make_ctx(CASE3)
        r = run(
            ctx,
            {"from": {"designator": "C1", "pin": "1"}, "to": {"designator": "U1", "pin": "8"}, "max_mm": 5},
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn(f"{expected:.3f}", r.evidence)
        self.assertIn("from 1 个焊盘 × to 1 个焊盘", r.evidence)


class TestMutationFlipsVerdict(unittest.TestCase):
    """把电容挪远必须翻转为 FAIL（检出能力的核心）。"""

    def _ctx_with_shifted(self, case: str, designator: str, dx_mm: float, dy_mm: float) -> Context:
        ctx = make_ctx(case)
        board = copy.deepcopy(ctx.pcb())
        shift_pads(board, designator, dx_mm, dy_mm)
        ctx._pcb = board
        return ctx

    def test_moving_cap_far_away_flips_to_fail(self):
        params = {"from": {"designator": "C2"}, "to": {"designator": "U1", "pin": "2"}, "max_mm": 12}
        before = run(make_ctx(CASE4), params)
        shifted_ctx = self._ctx_with_shifted(CASE4, "C2", 10.0, 0.0)
        after = run(shifted_ctx, params)
        self.assertEqual(before.verdict, Verdict.PASS)  # 8.183mm ≤ 12mm
        self.assertEqual(after.verdict, Verdict.FAIL)  # 平移 10mm 后超出 12mm
        # 期望距离用测试内的独立实现算，不从证据字符串里抄
        expected = min_dist(shifted_ctx.pcb(), "C2", None, "U1", "2")
        self.assertAlmostEqual(expected, 18.183, places=2)
        self.assertIn(f"{expected:.3f}", after.evidence)

    def test_mutation_does_not_change_the_target_pad(self):
        """变异只动 from 侧；to 侧坐标不变，违反项定位仍指向 from 的最近焊盘。"""
        ctx = self._ctx_with_shifted(CASE4, "C2", 10.0, 0.0)
        r = run(ctx, {"from": {"designator": "C2"}, "to": {"designator": "U1", "pin": "2"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "C2")
        self.assertEqual(r.violations[0].pin, "1")  # 平移后仍是 C2.1 更近
        self.assertAlmostEqual(float(r.violations[0].pcb_x_mm), 25.772, places=2)

    def test_cross_layer_pair_still_judged(self):
        """底层器件与顶层引脚之间照常判定（不因跨层而 UNVERIFIABLE）。"""
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "8"}, "max_mm": 20})
        self.assertEqual(r.verdict, Verdict.PASS)


class TestUnverifiable(unittest.TestCase):
    """证据不足时必须 UNVERIFIABLE：既不伪装 PASS，也不误报 FAIL。"""

    def test_unknown_designator(self):
        r = run(make_ctx(CASE3), {"from": {"designator": "C9"}, "to": {"designator": "U1"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("C9", r.note)

    def test_unknown_pin_lists_real_pins(self):
        r = run(make_ctx(CASE3), {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "99"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("99", r.note)
        self.assertIn("1, 2, 3, 4, 5, 6, 7, 8", r.note)

    def test_component_without_pad_records(self):
        ctx = make_ctx(CASE3)
        board = copy.deepcopy(ctx.pcb())
        board.pads = [p for p in board.pads if p.designator != "C1"]
        ctx._pcb = board
        r = run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "8"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有任何焊盘记录", r.note)

    def test_no_pcb_configured(self):
        r = run(make_ctx(CASE3, with_pcb=False), {"from": {"designator": "C1"}, "to": {"designator": "U1"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("PCB", r.note)


class TestError(unittest.TestCase):
    """断言定义有误必须 ERROR，不能静默 PASS。"""

    def test_missing_params(self):
        ctx = make_ctx(CASE3)
        self.assertEqual(run(ctx, {}).verdict, Verdict.ERROR)
        self.assertEqual(run(ctx, {"from": {"designator": "C1"}}).verdict, Verdict.ERROR)
        self.assertEqual(
            run(ctx, {"from": {"designator": "C1"}, "to": {"designator": "U1"}}).verdict, Verdict.ERROR
        )

    def test_max_mm_must_be_a_positive_number(self):
        ctx = make_ctx(CASE3)
        base = {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "8"}}
        for bad in (0, -1, "5", True, None):
            r = run(ctx, {**base, "max_mm": bad})
            self.assertEqual(r.verdict, Verdict.ERROR, f"max_mm={bad!r} 应为 ERROR")
            self.assertIn("max_mm", r.note)

    def test_from_and_to_must_be_objects(self):
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": "C1", "to": {"designator": "U1"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("from", r.note)

    def test_missing_designator_in_object(self):
        ctx = make_ctx(CASE3)
        r = run(ctx, {"from": {"pin": "1"}, "to": {"designator": "U1"}, "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("designator", r.note)

    def test_same_pad_set_is_error(self):
        """from 与 to 指向同一焊盘集合时距离恒为 0，必须报错而不是白送一个 PASS。"""
        ctx = make_ctx(CASE3)
        same = {"designator": "C1"}
        r = run(ctx, {"from": same, "to": dict(same), "max_mm": 5})
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("同一焊盘集合", r.note)
        same_pin = {"designator": "U1", "pin": "8"}
        r2 = run(ctx, {"from": same_pin, "to": dict(same_pin), "max_mm": 5})
        self.assertEqual(r2.verdict, Verdict.ERROR)


class TestSpecAndDiscipline(unittest.TestCase):
    """规格表同步 + 「无意图依据不进案例」的纪律锁。"""

    def test_kind_registered_with_specs(self):
        kinds = available_kinds()
        self.assertIn("pcb_pad_distance", kinds)
        self.assertIn("pcb_pad_distance", KIND_SPECS)
        self.assertIn("pcb_pad_distance", PARAM_TYPES)
        # 断言种类总数：新增求值器时必须同步更新这里（防止「悄悄少注册」）。
        self.assertEqual(len(kinds), 144)

    def test_spec_example_passes_type_check(self):
        example = KIND_SPECS["pcb_pad_distance"]["example"]
        self.assertEqual(check_param_types("pcb_pad_distance", example["params"]), [])

    def test_spec_warns_threshold_must_come_from_intent(self):
        text = json.dumps(KIND_SPECS["pcb_pad_distance"], ensure_ascii=False)
        self.assertIn("意图", text)
        self.assertIn("过度规定", text)

    def test_used_only_where_intent_specifies_threshold(self):
        """仅当案例 intent.md 明文规定了距离阈值时才允许使用这条断言（防过度规定）。

        若将来某个案例的 intent.md 补上了距离要求，应同时更新本测试与该案例的断言集。
        2026-12-27（v0.9.282）：`dfm-prod-min/intent.md` §7 已明文规定
        「去耦电容 C1 任一焊盘到 U1 的 VCC 引脚（pin 8）焊盘中心距 <= 10.0 mm」，
        因此允许 `dfm-prod-min:X-DFM-12`；其余案例仍一律禁用。
        """
        allowed = {"dfm-prod-min:X-DFM-12"}
        used = []
        for name in sorted(os.listdir(ROOT)):
            path = os.path.join(ROOT, name, "assertions.json")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            for item in doc.get("assertions", []):
                if item.get("kind") != "pcb_pad_distance":
                    continue
                tag = f"{name}:{item.get('id')}"
                used.append(tag)
                self.assertIn(tag, allowed, f"未经意图授权的 pcb_pad_distance 断言: {tag}")
                with open(os.path.join(ROOT, name, "intent.md"), encoding="utf-8") as f:
                    intent_text = f.read()
                max_mm = (item.get("params") or {}).get("max_mm")
                self.assertIsNotNone(max_mm, f"{tag} 缺少 max_mm 参数")
                self.assertIn(str(max_mm), intent_text, f"{tag} 阈值 {max_mm} 未在 intent.md 中明文规定")
                self.assertIn("intent.md", str(item.get("source", "")), f"{tag} source 未追溯到 intent.md")
        self.assertEqual(sorted(used), sorted(allowed), f"pcb_pad_distance 使用清单与意图授权不一致: {used}")


class TestExperimentScript(unittest.TestCase):
    """能力验证实验脚本必须可运行，且归档数字必须与当前板子一致（防止归档腐化）。"""

    @classmethod
    def setUpClass(cls):
        import importlib.util

        cls.repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(cls.repo, "tools", "exp_decoupling_distance.py")
        spec = importlib.util.spec_from_file_location("exp_decoupling_distance", path)
        cls.exp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.exp)

    def test_experiment_detects_moved_capacitor(self):
        work = tempfile.mkdtemp(prefix="test-decoupling-")
        try:
            r = self.exp.run_pair(self.exp.PAIRS[1], work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertEqual(r["case"], "ldo-3v3-min")
        self.assertTrue(r["source_pcb_unmodified"], "实验必须只读源工程")
        self.assertGreater(r["variant_distance_mm"], r["control_distance_mm"])
        verdicts = {row["max_mm"]: row for row in r["verdicts"]}
        self.assertEqual(verdicts[5.0]["control_verdict"], "PASS")
        self.assertEqual(verdicts[5.0]["variant_verdict"], "FAIL")

    def test_topology_claims_verified(self):
        rows = self.exp.verify_topology_claims()
        self.assertEqual(
            {(t["case"], t["id"]) for t in rows},
            {("i2c-pullup-min", "C1-7c"), ("ldo-3v3-min", "D1-8a"), ("ldo-3v3-min", "D1-8b")},
        )
        self.assertTrue(all(t["verdict"] == "PASS" for t in rows))

    def test_archived_result_matches_current_boards(self):
        path = os.path.join(self.repo, "docs", "decoupling-distance", "result.json")
        self.assertTrue(
            os.path.isfile(path), "能力验证归档缺失，需重跑 tools/exp_decoupling_distance.py"
        )
        with open(path, encoding="utf-8") as f:
            archived = json.load(f)
        work = tempfile.mkdtemp(prefix="test-decoupling-")
        try:
            fresh = [self.exp.run_pair(p, work) for p in self.exp.PAIRS]
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertEqual(len(archived["pairs"]), len(fresh))
        for a, b in zip(archived["pairs"], fresh):
            self.assertEqual(a["case"], b["case"])
            self.assertAlmostEqual(a["control_distance_mm"], b["control_distance_mm"], places=3)
            self.assertAlmostEqual(a["variant_distance_mm"], b["variant_distance_mm"], places=3)
        self.assertFalse(archived["added_to_any_case_assertions"])


if __name__ == "__main__":
    unittest.main()

