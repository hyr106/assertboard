"""文档数字自动化校验（tools/sync_doc_numbers.py）的回归测试。

锁住三件事：
1. 仓库里的 `docs/baselines/current.json` 与实算一致，README 基线块与四份当前状态文档数字一致；
2. 文档里残留过期数字（例如旧的「946 项全绿」）必须被检出失败，不能静默通过；
3. README 基线块可被 sync 正确替换。
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def _load_tool():
    path = os.path.join(ROOT, "tools", "sync_doc_numbers.py")
    spec = importlib.util.spec_from_file_location("sync_doc_numbers", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestDocNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_tool()

    def test_repository_baseline_is_current(self):
        computed, checks = self.mod.check_all(ROOT)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"文档数字校验未通过: {failed}")
        self.assertEqual(computed["kinds"], 140)

    def test_stale_snapshot_doc_number_fails(self):
        baseline = {"schema": 1, "kinds": 120, "tests": 954,
                    "cases": [{"name": "demo", "total": 1, "pass": 1, "fail": 0,
                               "unverifiable": 0, "error": 0, "exit_code": 0}]}
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
                f.write("# t\n\n120 类断言\n\n" + self.mod.render_block(baseline) + "\n")
            os.makedirs(os.path.join(work, "docs"))
            for rel in self.mod.SNAPSHOT_DOCS:
                if rel.endswith("submission-intro.md"):
                    body = "全量回归 **946 项全绿**（旧数字）\n"
                elif rel.endswith("contest-compliance.md"):
                    body = "全量回归 **954 项全绿**\n\n" + self.mod.render_case_table(baseline) + "\n"
                else:
                    body = "全量回归 **954 项全绿**\n"
                with open(os.path.join(work, *rel.split("/")), "w", encoding="utf-8") as f:
                    f.write(body)
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("submission-intro.md", bad[0])

    def test_stale_readme_block_fails(self):
        baseline = {"schema": 1, "kinds": 120, "tests": 954,
                    "cases": [{"name": "demo", "total": 1, "pass": 1, "fail": 0,
                               "unverifiable": 0, "error": 0, "exit_code": 0}]}
        stale = self.mod.render_block({"schema": 1, "kinds": 120, "tests": 946, "cases": []})
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
                f.write("# t\n\n120 类断言\n\n" + stale + "\n")
            os.makedirs(os.path.join(work, "docs"))
            for rel in self.mod.SNAPSHOT_DOCS:
                body = "全量回归 954 项全绿\n"
                if rel.endswith("contest-compliance.md"):
                    body += "\n" + self.mod.render_case_table(baseline) + "\n"
                with open(os.path.join(work, *rel.split("/")), "w", encoding="utf-8") as f:
                    f.write(body)
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("基线块", bad[0])

    def test_update_readme_block_replaces_only_marked_region(self):
        baseline = {"schema": 1, "kinds": 120, "tests": 954, "cases": []}
        text = "前言\n" + self.mod.BEGIN + "\n旧内容\n" + self.mod.END + "\n后记\n"
        updated = self.mod.update_readme_block(text, self.mod.render_block(baseline))
        self.assertIsNotNone(updated)
        self.assertIn("前言", updated)
        self.assertIn("后记", updated)
        self.assertNotIn("旧内容", updated)
        self.assertIsNone(self.mod.update_readme_block("没有标记块", "x"))


if __name__ == "__main__":
    unittest.main()