"""文档数字自动化校验（tools/sync_doc_numbers.py）的回归测试。

锁住四件事：
1. 仓库里的 `docs/baselines/current.json` 与实算一致，README 基线块与当前状态文档数字一致；
2. 文档里残留过期数字（例如旧的「946 项全绿」、README 验收表的旧回归数、旧提交检查项数、
   旧格式校验测试数）必须被检出失败，不能静默通过；
3. README 基线块可被 sync 正确替换；
4. 基线文件包含格式校验测试数与提交检查项数；
5. README「案例 1 预期结果」示例块与现行 `run cases/breath-led` 实跑输出一致，不得过期。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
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

        # 批次 BS：README「案例 1 预期结果」示例块必须与现行 CLI 实跑输出一致（只忽略随运行时刻变化的「生成时间」行）
        from assertboard import cli

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["run", os.path.join(ROOT, "cases", "breath-led")])
        self.assertEqual(code, 1)
        actual = "\n".join(
            ln for ln in buf.getvalue().splitlines() if not ln.startswith("生成时间: ")
        ).rstrip("\n")
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        start = readme.index("### 案例 1 预期结果")
        fence = readme.index("```", start)
        body_start = readme.index("\n", fence) + 1
        body_end = readme.index("```", body_start)
        documented = readme[body_start:body_end].rstrip("\n")
        self.assertEqual(documented, actual, "README 案例 1 预期结果代码块与现行 CLI 输出不一致")

    def _baseline(self, tests: int = 954) -> dict:
        return {
            "schema": 1,
            "kinds": 120,
            "pcb_kinds": 69,
            "tests": tests,
            "format_tests": 33,
            "location_tests": 21,
            "crosscheck_tests": 82,
            "crosscheck_guard_tests": 52,
            "submission_static": 22,
            "submission_full": 40,
            "cases": [{"name": "demo", "total": 1, "pass": 1, "fail": 0,
                       "unverifiable": 0, "error": 0, "exit_code": 0}],
        }

    def _write_docs(self, work: str, baseline: dict, *, readme_extra: str = "",
                    goal_extra: str = "", brief_extra: str = "",
                    intro_body: str = "全量回归 **954 项全绿**\n",
                    readme_block: str | None = None) -> None:
        block = readme_block or self.mod.render_block(baseline)
        standard = (
            f"\n{baseline['pcb_kinds']} 类 PCB 断言\n"
            f"定位失败不改变判定（{baseline['location_tests']} 项测试）\n"
            f"三条硬规则 + {baseline['crosscheck_tests'] + baseline['crosscheck_guard_tests']} "
            f"项测试（{baseline['crosscheck_tests']} + {baseline['crosscheck_guard_tests']}）\n"
        )
        with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
            f.write("# t\n\n120 类断言\n\n" + readme_extra + standard + block + "\n")
        os.makedirs(os.path.join(work, "docs"))
        for rel in self.mod.SNAPSHOT_DOCS:
            if rel.endswith("submission-intro.md"):
                body = intro_body
            elif rel.endswith("contest-compliance.md"):
                body = "全量回归 **954 项全绿**\n\n" + self.mod.render_case_table(baseline) + "\n"
            elif rel.endswith("goal-alignment.md"):
                body = "全量回归 **954 项全绿**\n" + (goal_extra or
                                                       "静态 **22/22**、全量 **40/40**\n")
            elif rel.endswith("project-brief.md"):
                body = "全量回归 **954 项全绿**\n" + (brief_extra or
                                                       "format validate（33/33 测试）\n")
            else:
                body = "全量回归 **954 项全绿**\n"
            with open(os.path.join(work, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write(body)

    def test_stale_snapshot_doc_number_fails(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             intro_body="全量回归 **946 项全绿**（旧数字）\n")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("submission-intro.md", bad[0])

    def test_stale_readme_acceptance_number_fails(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline, readme_extra="全仓回归 **946 项全绿**")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(bad, ["README 全仓回归测试数与基线一致"], bad)

    def test_stale_submission_and_format_counts_fail(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             goal_extra="静态 **33/33**、全量 **33/33**\n",
                             brief_extra="format validate（28/28 测试）\n")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertIn("目标对齐提交检查项数与基线一致", bad)
        self.assertIn("项目简述格式校验测试数与基线一致", bad)
        self.assertEqual(len(bad), 2, bad)

    def test_stale_readme_subsystem_test_counts_fail(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(
                work, baseline,
                readme_extra=(
                    "全仓回归 **954 项全绿**\n"
                    "9 类 PCB 断言\n"
                    "定位失败不改变判定（20 项测试）\n"
                    "三条硬规则 + 112 项测试（60 + 52）\n"
                ),
            )
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(
            sorted(bad),
            sorted([
                "README PCB 断言类数与基线一致",
                "README 定位测试数与基线一致",
                "README 交叉验证测试数与基线一致",
            ]),
        )

    def test_stale_readme_block_fails(self):
        baseline = self._baseline()
        stale = self.mod.render_block({"schema": 1, "kinds": 120, "tests": 946, "cases": []})
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             readme_block=stale)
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