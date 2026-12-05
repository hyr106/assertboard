"""案例 3 缺陷注入测试（I2C 上拉缺失 / 地址配置 / 封装与 BOM 不匹配 / PCB 层）。

为什么单独一个文件
------------------
案例 2 的注入器原本把路径与位号写死成案例 1（`breath-led-*.xlsx`、R8/U2/J1），
无法用于任何其它工程。规划点名的缺陷里，「I2C 上拉缺失」「地址冲突」
「封装与 BOM 不匹配」只在有 I2C 从机的板上才可能发生，因此必须有案例 3 的缺陷集。

测试立场
--------
- 注入框架必须**案例无关**：路径按后缀解析，缺陷集按案例名分流
- 每个缺陷注入后必须回读校验（脚本跑完不等于注入生效）
- 对照组不得产生新 FAIL —— 这是唯一的误报判据
- 不得为了让数字好看而补没有意图依据的断言
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.inject import (  # noqa: E402
    DEFECTS,
    I2C_DEFECTS,
    InjectionError,
    defect_by_id,
    defects_for,
    make_variant,
    run_study,
)

CASE1 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")
CASE3 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "i2c-pullup-min")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


class TestCaseRouting(unittest.TestCase):
    """缺陷集按案例分流，路径不写死案例名。"""

    def test_case1_gets_its_own_defects(self):
        self.assertIs(defects_for(CASE1), DEFECTS)

    def test_case3_gets_its_own_defects(self):
        self.assertIs(defects_for(CASE3), I2C_DEFECTS)

    def test_unknown_case_falls_back_to_case1(self):
        """未知案例名不得静默拿到空缺陷集（那会让实验看起来「零缺陷」）。"""
        self.assertIs(defects_for("/tmp/some-other-board"), DEFECTS)

    def test_none_case_falls_back_to_case1(self):
        self.assertIs(defects_for(None), DEFECTS)

    def test_every_defect_declares_its_case(self):
        for d in DEFECTS + I2C_DEFECTS:
            self.assertTrue(d.case, f"{d.id} 未声明适用案例")

    def test_defect_ids_unique_within_case(self):
        for name, pool in (("案例1", DEFECTS), ("案例3", I2C_DEFECTS)):
            ids = [d.id for d in pool]
            self.assertEqual(len(ids), len(set(ids)), f"{name} 缺陷编号重复")

    def test_each_case_has_exactly_one_control(self):
        for name, pool in (("案例1", DEFECTS), ("案例3", I2C_DEFECTS)):
            controls = [d for d in pool if d.layer == "control"]
            self.assertEqual(len(controls), 1, f"{name} 应恰好 1 个对照组")

    def test_defect_by_id_respects_case(self):
        self.assertEqual(defect_by_id("E01", CASE3).id, "E01")
        with self.assertRaises(KeyError):
            defect_by_id("E01", CASE1)  # 案例 1 没有 E01

    def test_case3_covers_planned_defect_categories(self):
        """规划点名的三类缺陷必须在案例 3 缺陷集中出现。"""
        names = " ".join(d.name for d in I2C_DEFECTS)
        self.assertIn("上拉缺失", names)
        self.assertIn("地址", names)
        self.assertIn("封装与 BOM 不匹配", names)


class TestCase3Injection(unittest.TestCase):
    """案例 3 注入的正确性与安全性。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-i2c-inject-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_every_defect_has_verification(self):
        for d in I2C_DEFECTS:
            if d.layer == "control":
                continue
            self.assertIsNotNone(d.verify, f"{d.id} 缺少注入后回读校验")

    def test_injection_takes_effect(self):
        """每个缺陷注入后回读真实数据确认目标已改变。"""
        for d in I2C_DEFECTS:
            dst = os.path.join(self.work, f"verify-{d.id}")
            make_variant(CASE3, dst, d)  # 内部已调用 verify，失败抛 InjectionError
            self.assertTrue(os.path.isdir(dst))

    def test_source_case_not_modified(self):
        files = [
            os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            os.path.join(CASE3, "pcb", "PCB1.epcb2"),
            os.path.join(CASE3, "export", "i2c-pullup-min-bom.xlsx"),
            os.path.join(CASE3, "export", "i2c-pullup-min-cpl.xlsx"),
            os.path.join(CASE3, "export", "i2c-pullup-min-gerber.zip"),
            os.path.join(CASE3, "assertions.json"),
        ]
        before = {f: _digest(f) for f in files}
        make_variant(CASE3, os.path.join(self.work, "src-check"), defect_by_id("E01", CASE3))
        for f in files:
            self.assertEqual(before[f], _digest(f), f"源文件被修改: {f}")

    def test_verify_failure_raises(self):
        """校验不通过的注入必须抛错，不能静默当成「未检出」。"""
        good = defect_by_id("E01", CASE3)
        broken = type(good)(
            id="EX", name="故意失效", layer="netlist", description="",
            apply=lambda case: None,  # 什么都不做
            expected=["C1-7a"],
            verify=good.verify,  # 但仍要求 R1.2 悬空
            case=good.case,
        )
        with self.assertRaises(InjectionError):
            make_variant(CASE3, os.path.join(self.work, "broken"), broken)


class TestCase3Detection(unittest.TestCase):
    """案例 3 的检出能力与误报。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-i2c-study-")
        cls.study = run_study(CASE3, cls.work)
        cls.by_id = {r["defect_id"]: r for r in cls.study["results"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_baseline_has_no_fail(self):
        """案例 3 是干净工程，基线不应有 FAIL。"""
        self.assertEqual(self.study["summary"]["baseline_fail_ids"], [])

    def test_control_has_no_false_alarm(self):
        self.assertEqual(self.by_id["E00"]["new_fail_ids"], [])

    def test_all_defects_detected(self):
        s = self.study["summary"]
        self.assertEqual(s["injected"], 6)
        self.assertEqual(s["detected"], 6)
        self.assertEqual(s["undetected"], [])

    def test_no_injection_error(self):
        for did, r in self.by_id.items():
            self.assertEqual(r["error"], "", f"{did} 执行出错: {r['error']}")

    def test_pullup_missing_hits_topology_assertion(self):
        """I2C 上拉缺失必须被拓扑级断言 C1-7a 命中，而不只是网表归属。"""
        r = self.by_id["E01"]
        self.assertIn("C1-7a", r["hit"])

    def test_address_pin_error_detected(self):
        r = self.by_id["E02"]
        self.assertIn("C1-1", r["hit"])

    def test_bom_footprint_mismatch_detected(self):
        """E03 曾实测未检出（引擎能力缺口）；补 bom_footprint_match 后必须检出。"""
        r = self.by_id["E03"]
        self.assertTrue(r["detected"], "封装与 BOM 不匹配仍未检出")
        self.assertIn("C1-8c", r["hit"])

    def test_pcb_only_defects_are_caught(self):
        """网表层查不出的 PCB 缺陷必须由 PCB 层断言检出。"""
        self.assertIn("C2-3", self.by_id["E04"]["hit"])
        self.assertIn("C2-2", self.by_id["E05"]["hit"])

    def test_board_footprint_swap_detected(self):
        """板上封装被换成错误封装必须由 C2-9 检出，且不得产生连带误报。"""
        r = self.by_id["E06"]
        self.assertIn("C2-9", r["hit"])
        self.assertEqual(r["collateral"], [])

    def test_netlist_edit_causes_real_pcb_collateral(self):
        """改网表必然导致 PCB 焊盘网络不一致 → C2-2 属真实连带影响。"""
        for did in ("E01", "E02"):
            self.assertIn("C2-2", self.by_id[did]["collateral"], did)

    def test_report_records_case_name(self):
        self.assertEqual(self.study["case"], "i2c-pullup-min")


if __name__ == "__main__":
    unittest.main()
