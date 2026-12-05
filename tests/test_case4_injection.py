"""案例 4 缺陷注入测试（3.3V LDO 最小板：ldo-3v3-min）。

为什么案例 4 的注入实验比案例 1/3 更重要
----------------------------------------
案例 4 由**同一个 Agent** 用 EDA CLI 现场绘制，并由同一 Agent 自行验收。
「自产自验」天然缺乏独立性，因此缺陷注入是这块板唯一能给出独立性证据的手段：
如果引擎对 25 种人造缺陷都能检出、且对照组零误报，
那么「基线 0 FAIL」才不是「引擎对这个 Agent 画的板子恰好宽松」。

测试立场
--------
- 缺陷集必须覆盖本板特有风险：散热 tab 漏接（同名多引脚）、LED 极性反接、
  板上封装被换成错误封装（此前一直没做的 E06 候选）
- 断言**类别级**覆盖率必须达到「除 manual_confirm 外全部被触发」，
  避免用少数几类断言刷出 100% 检出率
- 曾出现过的盲区必须用测试锁住：网表为空时 all_components_lcsc 的「真空 PASS」
  已修复为 ERROR，测试改为锁住修复后的行为，避免有人把它改回真空通过
- 对照组不得产生新 FAIL —— 这是唯一的误报判据
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Verdict  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.inject import (  # noqa: E402
    DEFECTS,
    LDO_DEFECTS,
    LDO_DEFECTS_B2,
    InjectionError,
    defect_by_id,
    defects_for,
    make_variant,
    run_study,
)

HERE = os.path.dirname(os.path.abspath(__file__))
CASE1 = os.path.join(HERE, "..", "cases", "breath-led")
CASE4 = os.path.join(HERE, "..", "cases", "ldo-3v3-min")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _assertions() -> list[dict]:
    with open(os.path.join(CASE4, "assertions.json"), encoding="utf-8") as f:
        return json.load(f)["assertions"]


class TestCase4Routing(unittest.TestCase):
    """缺陷集按案例分流，路径不写死案例名。"""

    def test_case4_gets_its_own_defects(self):
        pool = defects_for(CASE4)
        self.assertEqual([d.id for d in pool], [d.id for d in LDO_DEFECTS + LDO_DEFECTS_B2])
        self.assertTrue(all(d.id.startswith("F") for d in pool))

    def test_case1_still_gets_its_own_defects(self):
        self.assertIs(defects_for(CASE1), DEFECTS)

    def test_unknown_case_falls_back_to_case1(self):
        self.assertIs(defects_for("/tmp/some-other-board"), DEFECTS)

    def test_every_defect_declares_its_case(self):
        for d in LDO_DEFECTS + LDO_DEFECTS_B2:
            self.assertEqual(d.case, "ldo-3v3-min", f"{d.id} 未声明适用案例")

    def test_defect_ids_unique(self):
        ids = [d.id for d in LDO_DEFECTS + LDO_DEFECTS_B2]
        self.assertEqual(len(ids), len(set(ids)), "案例 4 缺陷编号重复")

    def test_exactly_one_control(self):
        controls = [d for d in LDO_DEFECTS + LDO_DEFECTS_B2 if d.layer == "control"]
        self.assertEqual(len(controls), 1, "案例 4 应恰好 1 个对照组")

    def test_defect_by_id_respects_case(self):
        self.assertEqual(defect_by_id("F01", CASE4).id, "F01")
        with self.assertRaises(KeyError):
            defect_by_id("F01", CASE1)  # 案例 1 没有 F01

    def test_covers_board_specific_risks(self):
        """本板特有风险必须在缺陷集中出现。"""
        names = " ".join(d.name for d in LDO_DEFECTS + LDO_DEFECTS_B2)
        self.assertIn("散热 tab", names)
        self.assertIn("极性反接", names)
        self.assertIn("板上封装", names)


class TestCase4Injection(unittest.TestCase):
    """案例 4 注入的正确性与安全性。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-ldo-inject-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_every_defect_has_verification(self):
        for d in LDO_DEFECTS + LDO_DEFECTS_B2:
            if d.layer == "control":
                continue
            self.assertIsNotNone(d.verify, f"{d.id} 缺少注入后回读校验")

    def test_injection_takes_effect(self):
        """每个缺陷注入后回读真实数据确认目标已改变。"""
        for d in LDO_DEFECTS + LDO_DEFECTS_B2:
            dst = os.path.join(self.work, f"verify-{d.id}")
            make_variant(CASE4, dst, d)  # 内部已调用 verify，失败抛 InjectionError
            self.assertTrue(os.path.isdir(dst))

    def test_source_case_not_modified(self):
        files = [
            os.path.join(CASE4, "export", "ldo-3v3-min-netlist.net"),
            os.path.join(CASE4, "pcb", "PCB1.epcb2"),
            os.path.join(CASE4, "export", "ldo-3v3-min-bom.xlsx"),
            os.path.join(CASE4, "export", "ldo-3v3-min-cpl.xlsx"),
            os.path.join(CASE4, "export", "ldo-3v3-min-gerber.zip"),
            os.path.join(CASE4, "assertions.json"),
        ]
        before = {f: _digest(f) for f in files}
        make_variant(CASE4, os.path.join(self.work, "src-check"), defect_by_id("F01", CASE4))
        for f in files:
            self.assertEqual(before[f], _digest(f), f"源文件被修改: {f}")

    def test_verify_failure_raises(self):
        """校验不通过的注入必须抛错，不能静默当成「未检出」。"""
        good = defect_by_id("F01", CASE4)
        broken = type(good)(
            id="FX", name="故意失效", layer="netlist", description="",
            apply=lambda case: None,  # 什么都不做
            expected=["D1-8a"],
            verify=good.verify,  # 但仍要求 C1.1 悬空
            case=good.case,
        )
        with self.assertRaises(InjectionError):
            make_variant(CASE4, os.path.join(self.work, "broken"), broken)


class TestCase4Detection(unittest.TestCase):
    """案例 4 的检出能力、误报与覆盖率。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-ldo-study-")
        cls.study = run_study(CASE4, cls.work)
        cls.by_id = {r["defect_id"]: r for r in cls.study["results"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_baseline_has_no_fail(self):
        """案例 4 基线 0 FAIL（53 = 49 PASS / 0 FAIL / 4 UNVERIFIABLE）。"""
        self.assertEqual(self.study["summary"]["baseline_fail_ids"], [])

    def test_control_has_no_false_alarm(self):
        self.assertEqual(self.by_id["F00"]["new_fail_ids"], [])

    def test_all_defects_detected(self):
        s = self.study["summary"]
        self.assertEqual(s["injected"], 26)
        self.assertEqual(s["detected"], 26)
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["missed"], [], "存在「有预期但未命中」的缺陷")

    def test_no_injection_error(self):
        for did, r in self.by_id.items():
            self.assertEqual(r["error"], "", f"{did} 执行出错: {r['error']}")

    # ---- 本板特有风险 ----

    def test_thermal_tab_floating_hits_same_name_pins(self):
        """散热 tab（与 pin2 同名 VOUT）漏接必须被同名引脚断言 D1-3 命中。"""
        self.assertIn("D1-3", self.by_id["F02"]["hit"])

    def test_polarity_reversal_only_caught_by_pin_ownership(self):
        """极性反接不改变拓扑也不改变成员数，只有引脚归属断言能检出。"""
        r = self.by_id["F03"]
        self.assertIn("D1-1", r["hit"])
        self.assertNotIn("D1-8c", r["new_fail_ids"], "极性反接不应触发拓扑断言")
        self.assertNotIn("D1-7b", r["new_fail_ids"], "极性反接不改变 GND 成员数")

    def test_board_footprint_swap_detected(self):
        """此前一直没做的「板上封装被换成错误封装」类缺陷必须检出。"""
        self.assertIn("D2-9e", self.by_id["F08"]["hit"])
        self.assertIn("D2-9a", self.by_id["F24"]["hit"])

    def test_input_capacitor_missing_hits_topology(self):
        self.assertIn("D1-8a", self.by_id["F01"]["hit"])

    def test_pcb_only_defects_are_caught(self):
        self.assertIn("D2-3", self.by_id["F05"]["hit"])
        self.assertIn("D2-2", self.by_id["F06"]["hit"])
        self.assertIn("D2-4", self.by_id["F07"]["hit"])
        self.assertIn("D2-6", self.by_id["F09"]["hit"])
        self.assertIn("D2-7", self.by_id["F23"]["hit"])
        self.assertIn("D2-1", self.by_id["F25"]["hit"])
        self.assertIn("D2-0", self.by_id["F17"]["hit"])
        self.assertIn("D2-8", self.by_id["F18"]["hit"])

    def test_production_file_defects_are_caught(self):
        self.assertIn("D1-10a", self.by_id["F11"]["hit"])
        self.assertIn("D1-10b", self.by_id["F19"]["hit"])

    def test_component_attribute_defects_are_caught(self):
        self.assertIn("D1-4a", self.by_id["F13"]["hit"])
        self.assertIn("D1-5b", self.by_id["F14"]["hit"])
        self.assertIn("D1-6d", self.by_id["F15"]["hit"])
        self.assertIn("D1-6h", self.by_id["F15"]["hit"])
        self.assertIn("D1-0", self.by_id["F16"]["hit"])

    def test_topology_assertions_are_caught(self):
        self.assertIn("D1-8b", self.by_id["F20"]["hit"])
        self.assertIn("D1-8c", self.by_id["F21"]["hit"])
        self.assertIn("D1-8e", self.by_id["F22"]["hit"])

    # ---- 引擎行为与已知盲区 ----

    def test_multinet_via_assertion_never_false_fails(self):
        """D1-8d（VIN 经 U1 到 3V3）因多引脚器件不可穿越而判 UNVERIFIABLE；
        任何注入都不得把它变成 FAIL（否则就是「引擎无法穿越 IC」被误报成板子缺陷）。"""
        for did, r in self.by_id.items():
            self.assertNotIn("D1-8d", r["new_fail_ids"], f"{did} 让 D1-8d 变成了 FAIL")

    def test_empty_netlist_no_longer_passes_vacuously(self):
        """网表被截断成空 JSON 时，all_components_lcsc 不得「核对 0 个器件」判 PASS。

        修复前这是真空通过盲区（当时由本测试锁住现状并要求如实记录）；
        现已改为 ERROR（证据缺失）。这里锁住修复后的行为，防止被改回真空通过。
        """
        report = run_case(os.path.join(self.work, "F19"))
        by_id = {r.assertion_id: r for r in report.results}
        self.assertEqual(by_id["D1-6h"].verdict, Verdict.ERROR)
        # ERROR 不是板子缺陷：不得出现在新 FAIL 列表里
        self.assertNotIn("D1-6h", self.by_id["F19"]["new_fail_ids"])

    def test_corrupt_netlist_detected_without_engine_crash(self):
        """F26（非 JSON 网表）此前会让引擎直接崩溃，只能记成「执行出错」。

        现在必须由生产文件断言 D1-10b 检出；依赖网表的断言降级为 ERROR，
        因此新 FAIL 只能有 D1-10b 这一条——证据缺失不得被误报成板子缺陷。
        """
        r = self.by_id["F26"]
        self.assertEqual(r["error"], "")
        self.assertIn("D1-10b", r["hit"])
        self.assertEqual(set(r["new_fail_ids"]), {"D1-10b"})

    def test_every_mechanical_kind_is_exercised(self):
        """类别级覆盖：除 manual_confirm 外，所有断言类别都必须至少被一种缺陷触发。"""
        kind_of = {a["id"]: a["kind"] for a in _assertions()}
        triggered: set[str] = set()
        for r in self.study["results"]:
            if r["layer"] == "control":
                continue
            for aid in r["new_fail_ids"]:
                if aid in kind_of:
                    triggered.add(kind_of[aid])
        all_kinds = set(kind_of.values())
        missing = all_kinds - triggered - {"manual_confirm"}
        self.assertEqual(missing, set(), f"以下断言类别从未被任何注入缺陷触发: {sorted(missing)}")

    def test_report_records_case_name(self):
        self.assertEqual(self.study["case"], "ldo-3v3-min")


if __name__ == "__main__":
    unittest.main()
