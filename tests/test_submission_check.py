"""提交前自检脚本的回归测试。

锁住两件事：
1. 当前仓库必须通过静态自检（文件齐全、话题标签在、验收表 A1–A4 在）；
2. 缺文件/缺话题时必须**报 FAIL**，不能因为「检查项没实现」而静默通过。
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

def _load_checker():
    path = os.path.join(ROOT, "tools", "check_submission.py")
    spec = importlib.util.spec_from_file_location("check_submission", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

class TestSubmissionChecklist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_checker()

    def test_repository_passes_static_checks(self):
        checks = self.mod.collect(ROOT, run_cases=False)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"静态自检未通过: {failed}")

    def test_missing_files_fail_loudly(self):
        with tempfile.TemporaryDirectory(prefix="assertboard-submit-") as work:
            checks = self.mod.collect(work, run_cases=False)
            failed = [n for n, ok, _d in checks if not ok]
        # README/LICENSE/pyproject/验收表/CI 全缺，必须全部报失败
        self.assertGreaterEqual(len(failed), 5)

    def test_missing_hashtag_fails(self):
        with tempfile.TemporaryDirectory(prefix="assertboard-submit-") as work:
            with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
                f.write("# 无话题标签的项目\n")
            checks = self.mod.check_readme(work)
        hashtag = next(c for c in checks if "话题标签" in c[0])
        self.assertFalse(hashtag[1])

class TestWorkflowYamlCheck(unittest.TestCase):
    """真实踩过的坑：步骤名里的 `: ` 让整份工作流解析失败，GitHub 报 No jobs were run。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_checker()

    def _write_workflow(self, work: str, body: str) -> None:
        wf = os.path.join(work, ".github", "workflows")
        os.makedirs(wf, exist_ok=True)
        with open(os.path.join(wf, "ci.yml"), "w", encoding="utf-8") as f:
            f.write(body)

    def test_repo_workflow_is_parseable(self):
        checks = self.mod.check_workflows(ROOT)
        self.assertTrue(checks)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"工作流未通过 YAML 校验: {failed}")

    def test_unquoted_colon_in_step_name_is_rejected(self):
        broken = (
            "name: CI\n"
            "on:\n  push:\n    branches: [ main ]\n"
            "jobs:\n"
            "  verify:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - name: Static checks (ruff: undefined names)\n"
            "        run: echo hi\n"
        )
        with tempfile.TemporaryDirectory(prefix="assertboard-wf-") as work:
            self._write_workflow(work, broken)
            checks = self.mod.check_workflows(work)
        self.assertTrue(checks)
        self.assertFalse(checks[0][1], "带未加引号冒号的步骤名必须被判失败")

    def test_quoted_step_name_passes(self):
        good = (
            "name: CI\n"
            "on:\n  push:\n    branches: [ main ]\n"
            "jobs:\n"
            "  verify:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            '      - name: "Static checks (ruff: undefined names)"\n'
            "        run: echo hi\n"
        )
        with tempfile.TemporaryDirectory(prefix="assertboard-wf-") as work:
            self._write_workflow(work, good)
            checks = self.mod.check_workflows(work)
        self.assertTrue(checks[0][1], checks[0][2])

class TestPyprojectWithoutTomllib(unittest.TestCase):
    """CI 矩阵里有 Python 3.10，而 `tomllib` 3.11 才进标准库：自检脚本必须能回退。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_checker()

    def test_fallback_parser_reads_needed_keys(self):
        text = (os.path.join(ROOT, "pyproject.toml"))
        with open(text, encoding="utf-8") as f:
            data = self.mod.parse_pyproject_text(f.read())
        project = data["project"]
        self.assertEqual(project["name"], "assertboard")
        self.assertTrue(project["version"])
        self.assertEqual(project["dependencies"], [])
        self.assertTrue(project.get("license") or project.get("license-files"))

    def test_check_package_works_when_tomllib_is_unavailable(self):
        import sys
        from unittest import mock

        with mock.patch.dict(sys.modules, {"tomllib": None}):
            checks = self.mod.check_package(ROOT)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"没有 tomllib 时自检必须走回退解析: {failed}")
        how = next(d for n, _ok, d in checks if n == "pyproject 可解析")
        self.assertEqual(how, "fallback")

if __name__ == "__main__":
    unittest.main()
