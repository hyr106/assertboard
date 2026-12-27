"""pre-commit 钩子与可复用 GitHub 工作流的回归测试。

三个入口都不在 `src/assertboard` 里，却直接影响外部仓库接入：

1. `.pre-commit-hooks.yaml` 声明的钩子必须真的可执行：全 PASS 案例放行、带 FAIL 案例
   阻断、带基线时走增量（存量 FAIL 不误伤）、不修改案例目录；
2. `.github/workflows/reusable-gate.yml` 必须是合法的 `workflow_call` 工作流，输入/输出
   与 `action.yml` 对齐，并且固定引用当前发布 tag（与 `__version__` 一致）；
3. `action-selftest.yml` 在本仓库内调用可复用工作流并校验 outputs。
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
HOOK_PATH = os.path.join(REPO, "tools", "pre_commit_hook.py")
HOOKS_MANIFEST = os.path.join(REPO, ".pre-commit-hooks.yaml")
REUSABLE = os.path.join(REPO, ".github", "workflows", "reusable-gate.yml")
SELFTEST = os.path.join(REPO, ".github", "workflows", "action-selftest.yml")
PASS_CASE = os.path.join(REPO, "cases", "crystal-guard-min")
FAIL_CASE = os.path.join(REPO, "cases", "breath-led")

if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))


def _run_hook(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, HOOK_PATH, *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def _dir_digest(root: str) -> str:
    h = hashlib.sha256()
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            h.update(os.path.relpath(path, root).replace("\\", "/").encode())
            with open(path, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


class PreCommitHookTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="assertboard-hook-")
        cls.baseline = os.path.join(cls.tmp.name, "breath-baseline.json")
        env = dict(os.environ)
        env["PYTHONPATH"] = os.path.join(REPO, "src")
        # breath-led 带存量 FAIL，run 返回 1 属预期；只要报告写出即可作为基线
        subprocess.run(
            [sys.executable, "-m", "assertboard", "run", FAIL_CASE, "--json", cls.baseline, "--quiet"],
            cwd=REPO,
            env=env,
            capture_output=True,
            timeout=180,
        )
        assert os.path.isfile(cls.baseline), "基线报告未生成"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_case_dir_mode_passes_for_clean_case(self):
        before = _dir_digest(PASS_CASE)
        proc = _run_hook(["--case-dir", PASS_CASE])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("crystal-guard-min", proc.stdout)
        self.assertIn("门禁通过", proc.stdout)
        self.assertIn("policy=any-fail", proc.stdout)
        self.assertEqual(before, _dir_digest(PASS_CASE), "钩子不得修改案例目录")

    def test_case_dir_mode_blocks_failing_case_and_lists_fail_ids(self):
        before = _dir_digest(FAIL_CASE)
        proc = _run_hook(["--case-dir", FAIL_CASE])
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("门禁阻断", proc.stdout)
        self.assertIn("FAIL 9", proc.stdout)
        self.assertIn("  - ", proc.stdout)
        self.assertEqual(before, _dir_digest(FAIL_CASE))

    def test_incremental_baseline_passes_known_failing_case(self):
        proc = _run_hook(["--case-dir", FAIL_CASE, "--baseline", self.baseline])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("门禁通过", proc.stdout)
        self.assertIn("policy=new-fail", proc.stdout)

        # 显式 any-fail 覆盖增量默认值 → 仍阻断
        proc2 = _run_hook(["--case-dir", FAIL_CASE, "--baseline", self.baseline, "--fail-on", "any-fail"])
        self.assertEqual(proc2.returncode, 1, proc2.stdout + proc2.stderr)

    def test_filename_mode_detects_case_dirs_and_skips_non_case_files(self):
        target = os.path.join(PASS_CASE, "assertions.json")
        proc = _run_hook([target])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("crystal-guard-min", proc.stdout)

        proc2 = _run_hook([os.path.join(REPO, "README.md")])
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertIn("跳过", proc2.stdout)

        proc3 = _run_hook([os.path.join(FAIL_CASE, "assertions.json")])
        self.assertEqual(proc3.returncode, 1, proc3.stdout + proc3.stderr)
        self.assertIn("breath-led", proc3.stdout)

    def test_duplicate_files_for_same_case_are_checked_once(self):
        proc = _run_hook(
            [
                os.path.join(PASS_CASE, "assertions.json"),
                os.path.join(PASS_CASE, "intent.md"),
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[AssertBoard] crystal-guard-min:"), 1)

    def test_invalid_inputs_exit_2_with_readable_errors(self):
        proc = _run_hook(["--case-dir", os.path.join(self.tmp.name, "nope")])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("案例目录不存在", proc.stderr)

        proc2 = _run_hook(["--case-dir", PASS_CASE, "--baseline", os.path.join(self.tmp.name, "nope.json")])
        self.assertEqual(proc2.returncode, 2)
        self.assertIn("基线报告无效", proc2.stderr)

        proc3 = _run_hook(["--case-dir", PASS_CASE, "--fail-on", "bogus"])
        self.assertEqual(proc3.returncode, 2)

        proc4 = _run_hook(
            ["--case-dir", PASS_CASE, "--assertions", os.path.join(self.tmp.name, "nope.json")]
        )
        self.assertEqual(proc4.returncode, 2)
        self.assertIn("断言集文件不存在", proc4.stderr)

    def test_assertions_override_selects_alternate_assertion_set(self):
        import json

        alt = os.path.join(self.tmp.name, "alt.json")
        with open(os.path.join(PASS_CASE, "assertions.json"), encoding="utf-8") as f:
            doc = json.load(f)
        # 断言集移到临时目录后，project 里的相对路径需改为仓库内绝对路径
        for key, rel in list((doc.get("project") or {}).items()):
            if isinstance(rel, str) and not os.path.isabs(rel):
                doc["project"][key] = os.path.join(REPO, *rel.split("/"))
        with open(alt, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        proc = _run_hook(["--case-dir", PASS_CASE, "--assertions", alt])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class ReusableWorkflowTest(unittest.TestCase):
    def test_hooks_manifest_declares_system_hook_pointing_to_script(self):
        text = Path(HOOKS_MANIFEST).read_text(encoding="utf-8")
        for needle in (
            "- id: assertboard-gate",
            "entry: python tools/pre_commit_hook.py",
            "language: system",
            "pass_filenames: true",
            "files: ^cases/.*$",
        ):
            self.assertIn(needle, text)
        self.assertTrue(os.path.isfile(HOOK_PATH))

    def test_reusable_workflow_contract(self):
        from assertboard import __version__

        text = Path(REUSABLE).read_text(encoding="utf-8")
        for needle in (
            "workflow_call:",
            "case-dir:",
            "baseline-report:",
            "fail-on:",
            "pr-comment:",
            "release_decision:",
            "gate_exit_code:",
            "pr_comment:",
            "outputs:",
            "uses: hyr106/assertboard@v%s" % __version__,
            "actions/upload-artifact@v4",
        ):
            self.assertIn(needle, text, f"reusable-gate.yml 缺少 {needle}")
        self.assertNotIn("hyr106/assertboard@main", text)

    def test_selftest_workflow_exercises_reusable_workflow_and_outputs(self):
        text = Path(SELFTEST).read_text(encoding="utf-8")
        for needle in (
            "uses: ./.github/workflows/reusable-gate.yml",
            "needs: reusable-workflow-case",
            "needs.reusable-workflow-case.outputs.release_decision",
            "needs.reusable-workflow-case.outputs.gate_exit_code",
        ):
            self.assertIn(needle, text)
        # 路径过滤必须覆盖 reusable 工作流改动，否则改了不会触发自测
        self.assertIn('.github/workflows/reusable-gate.yml', text)

    def test_release_docs_pin_action_ref_to_current_version(self):
        from assertboard import __version__

        ref = "hyr106/assertboard@v%s" % __version__
        for rel in ("docs/ci-gate.md", "README.md"):
            text = Path(REPO, *rel.split("/")).read_text(encoding="utf-8")
            self.assertIn(ref, text, f"{rel} 未把 Action 引用固定到 {ref}")
            self.assertNotIn("hyr106/assertboard@main", text, f"{rel} 仍残留 @main 引用")

    def test_release_workflow_builds_and_uploads_dist_for_version_tags(self):
        rel = Path(REPO, ".github", "workflows", "release.yml")
        text = rel.read_text(encoding="utf-8")
        for needle in (
            'tags:',
            '"v*"',
            "contents: write",
            "python -m build",
            "gh release upload",
            "assertboard.__version__",
            "/tmp/ab-venv/bin/assertboard",
        ):
            self.assertIn(needle, text, f"release.yml 缺少 {needle}")

    def test_all_workflows_pass_submission_yaml_check(self):
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import check_submission

        results = check_submission.check_workflows(REPO)
        failed = [(name, detail) for name, ok, detail in results if not ok]
        self.assertEqual(failed, [], f"工作流 YAML 静态检查未通过: {failed}")


if __name__ == "__main__":
    unittest.main()
