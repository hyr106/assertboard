"""v0.6 案例与闭环测试：dfm-prod-min 基线、DFM 缺陷注入、F27、B1-20 口径、端到端归档。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from assertboard.engine import run_case
from assertboard.inject import DFM_CASE, DFM_DEFECTS, defects_for, run_study

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DFM = os.path.join(REPO, "cases", "dfm-prod-min")
LDO = os.path.join(REPO, "cases", "ldo-3v3-min")
BREATH = os.path.join(REPO, "cases", "breath-led")
E2E = os.path.join(REPO, "docs", "end-to-end-upstream")

NEW_KINDS = [
    "pcb_silkscreen_over_via", "pins_common_net", "netlist_designators_valid",
    "pcb_pad_annular_ring", "cpl_designator_unique", "bom_supplier_part_present",
    "pcb_net_group_length_match", "pcb_mounting_holes_present", "cpl_excludes_dnp",
    "gerber_members_nonempty", "component_value_parseable", "pcb_via_pad_clearance",
    "pcb_hole_to_hole_clearance", "pcb_track_width_window", "pcb_copper_net_sync",
    "pcb_track_pad_clearance", "component_attribute_present", "pcb_board_outline_valid",
    "pcb_net_via_count_limit",
]


class TestDfmCase(unittest.TestCase):
    def test_dfm_case_baseline(self):
        report = run_case(DFM)
        s = report.summary
        # v0.9.285：立碑检查不再静默跳过无直连走线的 C1 焊盘，X-DFM-6 由假 PASS 改为诚实 UNVERIFIABLE
        self.assertEqual((s["total"], s["pass"], s["fail"], s["unverifiable"], s["error"]), (70, 66, 0, 4, 0))
        self.assertEqual(report.release["decision"], "CONDITIONAL")
        self.assertEqual(sorted(report.release["conditional_ids"]), ["C2-3", "C3-0", "C3-1", "X-DFM-6"])
        by_id = {r.assertion_id: r for r in report.results}
        self.assertEqual(by_id["X-DFM-6"].verdict.value, "UNVERIFIABLE")
        self.assertIn("C1.2", by_id["X-DFM-6"].note)
        for i in range(1, 20):
            rid = f"DFM-{i:02d}"
            self.assertIn(rid, by_id)
            self.assertEqual(by_id[rid].verdict.value, "PASS", f"{rid} 应 PASS")

    def test_all_20_new_kinds_enter_real_cases(self):
        # DFM 案例覆盖 19 类（led_current_limit_resistor 在 ldo 案例 D1-11）
        with open(os.path.join(DFM, "assertions.json"), encoding="utf-8") as f:
            dfm_kinds = {a["kind"] for a in json.load(f)["assertions"]}
        with open(os.path.join(LDO, "assertions.json"), encoding="utf-8") as f:
            ldo_assertions = json.load(f)["assertions"]
        ldo_kinds = {a["kind"] for a in ldo_assertions}
        self.assertEqual(len(NEW_KINDS), 19)  # 另 1 类 led_current_limit_resistor 在 ldo 案例
        for kind in NEW_KINDS:
            self.assertTrue(kind in dfm_kinds or kind in ldo_kinds, f"{kind} 未进入真实案例")
        self.assertIn("led_current_limit_resistor", ldo_kinds)
        self.assertTrue(any(a["id"] == "D1-11" and a["kind"] == "led_current_limit_resistor" for a in ldo_assertions))

    def test_ldo_baseline_now_66(self):
        report = run_case(LDO)
        s = report.summary
        self.assertEqual((s["total"], s["pass"], s["fail"], s["unverifiable"], s["error"]), (66, 61, 0, 5, 0))
        by_id = {r.assertion_id: r for r in report.results}
        self.assertEqual(by_id["D1-11"].verdict.value, "PASS")

    def test_defects_pool(self):
        pool = defects_for(DFM)
        self.assertEqual(pool, list(DFM_DEFECTS))
        self.assertEqual([d.id for d in pool], [f"G{i:02d}" for i in range(38)])
        self.assertEqual([d.id for d in pool if d.layer == "control"], ["G00"])
        for d in DFM_DEFECTS:
            self.assertEqual(d.case, DFM_CASE)
            if d.layer != "control":
                self.assertTrue(d.expected, f"{d.id} 缺少期望检出")
                self.assertIsNotNone(d.verify, f"{d.id} 缺少注入后回读校验")

    def test_dfm_injection_37_of_37(self):
        work = tempfile.mkdtemp(prefix="assertboard-test-dfm-inject-")
        self.addCleanup(shutil.rmtree, work, True)
        study = run_study(DFM, work)
        s = study["summary"]
        self.assertEqual(s["variants"], 38)
        self.assertEqual(s["injected"], 37)
        self.assertEqual(s["detected"], 37)
        self.assertEqual(s["detection_rate"], 1.0)
        self.assertEqual(s["expected_hit"], 37)
        self.assertEqual(s["missed"], [])
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["false_alarm_in_control"], [])
        by_id = {r["defect_id"]: r for r in study["results"]}
        self.assertIn("G00", by_id)
        self.assertEqual(by_id["G00"]["new_fail_ids"], [])
        for i in range(1, 38):
            r = by_id[f"G{i:02d}"]
            self.assertTrue(r["detected"], f"G{i:02d} 未检出")
            self.assertEqual(r["error"], "")
            self.assertTrue(set(r["expected"]) <= set(r["hit"]), f"G{i:02d} 未命中预期: {r}")
            # 每个缺陷至少命中一条 DFM 断言
            self.assertTrue(any(h.startswith("DFM-") for h in r["hit"]), f"G{i:02d} 未命中 DFM 断言")


class TestF27LdoInjection(unittest.TestCase):
    def test_f27_detects_led_current_limit_resistor(self):
        work = tempfile.mkdtemp(prefix="assertboard-test-f27-")
        self.addCleanup(shutil.rmtree, work, True)
        study = run_study(LDO, work, ["F00", "F27"])
        by_id = {r["defect_id"]: r for r in study["results"]}
        self.assertEqual(by_id["F00"]["new_fail_ids"], [])
        f27 = by_id["F27"]
        self.assertTrue(f27["detected"])
        self.assertIn("D1-11", f27["hit"])
        self.assertEqual(f27["missed"], [])
        self.assertEqual(f27["error"], "")


class TestB120Wording(unittest.TestCase):
    def test_b1_20_description_matches_scope(self):
        with open(os.path.join(BREATH, "assertions.json"), encoding="utf-8") as f:
            data = json.load(f)
        b20 = next(a for a in data["assertions"] if a["id"] == "B1-20")
        self.assertIn("R4", b20["description"])
        self.assertIn("N2_DC", b20["description"])
        self.assertIn("B1-21", b20["description"])
        self.assertNotIn("必须接到 RB", b20["description"])
        self.assertNotIn("必须接到RB", b20["description"])

    def test_breath_led_baseline_after_expansion(self):
        report = run_case(BREATH)
        s = report.summary
        self.assertEqual((s["total"], s["pass"], s["fail"], s["unverifiable"]), (59, 43, 9, 7))


class TestEndToEndArchive(unittest.TestCase):
    def _read(self, name: str) -> dict:
        with open(os.path.join(E2E, name), encoding="utf-8") as f:
            return json.load(f)

    def test_archive_files_exist(self):
        for name in (
            "README.md", "before.json", "before.md", "before.html", "repair.json", "repair.md",
            "after.json", "after.md", "after.html", "diff.json", "diff.md", "diff.sarif",
            "diff.junit.xml", "gate-incremental.json", "gate-incremental.sarif",
            "gate-incremental.junit.xml", "gate-full.json",
        ):
            self.assertTrue(os.path.isfile(os.path.join(E2E, name)), f"缺少归档 {name}")

    def test_archive_numbers(self):
        before, after, diff = self._read("before.json"), self._read("after.json"), self._read("diff.json")
        self.assertEqual((before["summary"]["total"], before["summary"]["pass"], before["summary"]["fail"]), (8, 5, 3))
        self.assertEqual(before["release"]["decision"], "NO_GO")
        self.assertEqual(sorted(before["release"]["blocking_ids"]), ["RC-2", "RC-3", "RC-8"])
        self.assertEqual((after["summary"]["total"], after["summary"]["pass"], after["summary"]["fail"]), (8, 7, 1))
        self.assertEqual(after["release"]["decision"], "NO_GO")
        self.assertEqual(after["release"]["blocking_ids"], ["RC-8"])
        s = diff["summary"]
        self.assertEqual((s["fixed"], s["new_fail"], s["persisting"], s["new_unverifiable"]), (2, 0, 1, 0))
        self.assertEqual(sorted(x["id"] for x in diff["buckets"]["fixed"]), ["RC-2", "RC-3"])
        self.assertEqual([x["id"] for x in diff["buckets"]["persisting"]], ["RC-8"])
        self.assertTrue(diff["gate"]["passed"])

    def test_archive_gates(self):
        inc, full, diff = self._read("gate-incremental.json"), self._read("gate-full.json"), self._read("diff.json")
        self.assertTrue(inc["gate"]["passed"])
        self.assertEqual(inc["gate"]["policy"], "new-fail")
        self.assertFalse(full["gate"]["passed"])
        self.assertEqual(full["gate"]["policy"], "any-fail")
        self.assertEqual(full["fail_ids"], ["RC-8"])
        self.assertEqual(diff["gate"]["policy"], "new-fail")


if __name__ == "__main__":
    unittest.main()