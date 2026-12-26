"""GitHub Action 打包与执行核心测试。

为什么单独一个文件
------------------
仓库对外提供的 GitHub 原生入口有两个文件：根目录 ``action.yml``（复合 Action 元数据）与
``tools/github_action.py``（一次调用完成验收 → 门禁 → Job Summary → 步骤输出）。它们不在
``src/assertboard`` 里，常规断言测试不会覆盖，但一旦写错会直接影响外部仓库接入：

1. Action 清单必须声明全部输入/输出，复合步骤必须调用本仓库的 helper，且不引入额外第三方依赖；
2. helper 不能把 ``assertboard run`` 的退出码 1（存在 FAIL）误当成流程错误而跳过门禁——
   增量门禁允许存量 FAIL 继续存在，只阻断新引入问题；
3. 门禁阻断时仍要写出报告、SARIF / JUnit 与 Job Summary，输出四个步骤输出，且失败信息可读。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
ACTION_PATH = os.path.join(REPO, "action.yml")
HELPER_PATH = os.path.join(REPO, "tools", "github_action.py")
SELFTEST_WORKFLOW = os.path.join(REPO, ".github", "workflows", "action-selftest.yml")
PASS_CASE = os.path.join(REPO, "cases", "crystal-guard-min")
FAIL_CASE = os.path.join(REPO, "cases", "breath-led")


def _clean_env() -> dict:
    env = dict(os.environ)
    for key in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ACTION", "GITHUB_ACTIONS"):
        env.pop(key, None)
    return env


def run_helper(args: list, cwd: str = REPO) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, HELPER_PATH, *args],
        cwd=cwd,
        env=_clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def parse_github_output(path: Path) -> dict:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            out[key] = value
    return out


class ActionManifestTest(unittest.TestCase):
    """静态守卫：action.yml 与实际 helper / 文档保持同一接口。"""

    def test_manifest_declares_composite_action_and_all_inputs(self) -> None:
        text = Path(ACTION_PATH).read_text(encoding="utf-8")
        for needle in (
            'using: "composite"',
            "tools/github_action.py",
            "${{ github.action_path }}",
            "actions/setup-python@v5",
            'shell: bash',
        ):
            self.assertIn(needle, text, f"action.yml 缺少 {needle}")

        expected_inputs = [
            "case-dir",
            "assertions-file",
            "report",
            "markdown",
            "html",
            "baseline-report",
            "fail-on",
            "gate-json",
            "sarif",
            "junit",
            "github-summary",
            "python-version",
        ]
        for name in expected_inputs:
            self.assertRegex(text, r"(?m)^  %s:\s*$" % re.escape(name), f"action.yml 未声明 input: {name}")
            self.assertIn("inputs.%s" % name, text, f"action.yml 未引用 inputs.{name}")
            if name == "python-version":
                # 该输入直接交给 actions/setup-python，不经过步骤环境变量
                self.assertIn("python-version: ${{ inputs.python-version }}", text)
                continue
            env_name = "INPUT_" + name.upper().replace("-", "_")
            self.assertIn(env_name + ":", text, f"action.yml 未把 input {name} 传入步骤环境变量 {env_name}")

        # helper 的 argparse 必须覆盖 Action 可能传出的全部参数
        helper_text = Path(HELPER_PATH).read_text(encoding="utf-8")
        for flag in (
            "--case-dir",
            "--assertions",
            "--report",
            "--md",
            "--html",
            "--baseline",
            "--fail-on",
            "--gate-json",
            "--sarif",
            "--junit",
            "--summary",
            "--github-output",
        ):
            self.assertIn('"%s"' % flag, helper_text, f"github_action.py 未定义参数 {flag}")

        # 四个步骤输出都要在清单里声明，并与 helper 写出的 key 一一对应
        for key in ("report", "gate_json", "release_decision", "gate_exit_code"):
            self.assertIn('"%s"' % key, helper_text, f"helper 未写出步骤输出 {key}")
            self.assertRegex(
                text,
                r"(?m)^  %s:\s*\n\s+description:.*\n\s+value: \$\{\{ steps\.gate\.outputs\.%s \}\}" % (key, key),
                f"action.yml 未把 outputs.{key} 绑定到 steps.gate.outputs.{key}",
            )

        # 阻断语义：脚本必须先捕获 run 的退出码再交给 gate，不能用 set -e 直接跑 run
        yml_run = text.split("run: |", 1)[1]
        self.assertNotIn("assertboard run", yml_run, "action.yml 不应直接串联 run/gate，应交由 helper 统一捕获退出码")
        self.assertIn('"${args[@]}"', yml_run)

    def test_selftest_workflow_exercises_pass_block_and_incremental(self) -> None:
        text = Path(SELFTEST_WORKFLOW).read_text(encoding="utf-8")
        for needle in (
            "uses: ./",
            "crystal-guard-min",
            "breath-led",
            "baseline-report:",
            "continue-on-error: true",
            'OUTCOME: ${{ steps.gate.outcome }}',
        ):
            self.assertIn(needle, text, f"action self-test 工作流缺少 {needle}")


class ActionHelperTest(unittest.TestCase):
    """功能测试：在真实案例上跑 helper，核对产出、门禁语义与错误处理。"""

    def test_passing_case_writes_all_outputs_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "nested" / "report.json"
            md = root / "nested" / "report.md"
            html = root / "nested" / "report.html"
            sarif = root / "nested" / "gate.sarif"
            junit = root / "nested" / "gate.junit.xml"
            gate = root / "nested" / "gate.json"
            summary = root / "summary.md"
            gh_out = root / "github_output.txt"

            proc = run_helper(
                [
                    "--case-dir",
                    PASS_CASE,
                    "--report",
                    str(out),
                    "--md",
                    str(md),
                    "--html",
                    str(html),
                    "--sarif",
                    str(sarif),
                    "--junit",
                    str(junit),
                    "--gate-json",
                    str(gate),
                    "--summary",
                    "--summary-file",
                    str(summary),
                    "--github-output",
                    str(gh_out),
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for path in (out, md, html, sarif, junit, gate, summary, gh_out):
                self.assertTrue(path.is_file() and path.stat().st_size > 0, f"未产出 {path.name}")

            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["case"], "crystal-guard-min")
            self.assertEqual(report["release"]["decision"], "PASS")
            self.assertEqual(json.loads(gate.read_text(encoding="utf-8"))["gate"]["passed"], True)
            self.assertEqual(json.loads(sarif.read_text(encoding="utf-8"))["version"], "2.1.0")
            ET.parse(str(junit))  # 必须是合法 XML
            # 指定了 --md 时，Job Summary 内容应与 Markdown 报告一致且不重复追加
            self.assertEqual(summary.read_text(encoding="utf-8"), md.read_text(encoding="utf-8"))

            outputs = parse_github_output(gh_out)
            self.assertEqual(outputs["release_decision"], "PASS")
            self.assertEqual(outputs["gate_exit_code"], "0")
            self.assertTrue(os.path.samefile(outputs["report"], str(out)), "report 输出不是刚写出的报告路径")
            self.assertTrue(os.path.samefile(outputs["gate_json"], str(gate)), "gate_json 输出不是刚写出的门禁文件")

    def test_failing_case_is_blocked_but_outputs_and_summary_still_written(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report = root / "breath.json"
            sarif = root / "breath.sarif"
            junit = root / "breath.junit.xml"
            gate = root / "breath.gate.json"
            summary = root / "summary.md"
            gh_out = root / "gh.txt"

            proc = run_helper(
                [
                    "--case-dir",
                    FAIL_CASE,
                    "--report",
                    str(report),
                    "--sarif",
                    str(sarif),
                    "--junit",
                    str(junit),
                    "--gate-json",
                    str(gate),
                    "--summary",
                    "--summary-file",
                    str(summary),
                    "--github-output",
                    str(gh_out),
                ]
            )
            # run 的退出码是 1（存在 FAIL），但必须继续执行 gate：全量策略下门禁阻断，返回 1
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("gate=BLOCK", proc.stdout)
            self.assertTrue(report.is_file())
            self.assertTrue(sarif.is_file())
            self.assertTrue(junit.is_file())
            self.assertTrue(summary.is_file())
            self.assertIn("验收报告：breath-led", summary.read_text(encoding="utf-8"))

            outputs = parse_github_output(gh_out)
            self.assertEqual(outputs["release_decision"], "NO_GO")
            self.assertEqual(outputs["gate_exit_code"], "1")
            self.assertTrue(os.path.samefile(outputs["gate_json"], str(gate)))
            gate_obj = json.loads(gate.read_text(encoding="utf-8"))
            self.assertEqual(gate_obj["gate"]["passed"], False)
            self.assertEqual(gate_obj["gate"]["policy"], "any-fail")

    def test_incremental_gate_passes_when_baseline_has_only_existing_failures(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            first = root / "first.json"
            proc1 = run_helper(["--case-dir", FAIL_CASE, "--report", str(first)])
            self.assertEqual(proc1.returncode, 1, proc1.stdout + proc1.stderr)

            second = root / "second.json"
            gate = root / "second.gate.json"
            gh_out = root / "gh.txt"
            proc2 = run_helper(
                [
                    "--case-dir",
                    FAIL_CASE,
                    "--report",
                    str(second),
                    "--baseline",
                    str(first),
                    "--fail-on",
                    "new-fail",
                    "--gate-json",
                    str(gate),
                    "--github-output",
                    str(gh_out),
                ]
            )
            self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
            gate_obj = json.loads(gate.read_text(encoding="utf-8"))
            self.assertEqual(gate_obj["gate"]["passed"], True)
            self.assertEqual(gate_obj["gate"]["policy"], "new-fail")
            outputs = parse_github_output(gh_out)
            self.assertEqual(outputs["gate_exit_code"], "0")
            # 增量放行不等于投板结论变成 PASS：release 仍如实报告 NO_GO
            self.assertEqual(outputs["release_decision"], "NO_GO")

    def test_temp_markdown_is_cleaned_up_when_only_summary_requested(self) -> None:
        tmp_root = tempfile.gettempdir()
        before = {p.name for p in Path(tmp_root).glob("assertboard-action-*")}
        with tempfile.TemporaryDirectory() as td:
            summary = Path(td) / "summary.md"
            proc = run_helper(
                [
                    "--case-dir",
                    PASS_CASE,
                    "--report",
                    str(Path(td) / "r.json"),
                    "--summary",
                    "--summary-file",
                    str(summary),
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("验收报告：crystal-guard-min", summary.read_text(encoding="utf-8"))
        after = {p.name for p in Path(tmp_root).glob("assertboard-action-*")}
        self.assertEqual(after - before, set(), "helper 临时目录未清理")

    def test_missing_case_dir_fails_readably_with_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proc = run_helper(["--case-dir", os.path.join(td, "no-such-case"), "--report", os.path.join(td, "r.json")])
            self.assertEqual(proc.returncode, 2)
            self.assertIn("案例目录不存在", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr + proc.stdout)
            self.assertFalse(os.path.exists(os.path.join(td, "r.json")))

    def test_github_step_summary_env_is_used_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            step_summary = Path(td) / "step_summary.md"
            env = _clean_env()
            env["GITHUB_STEP_SUMMARY"] = str(step_summary)
            proc = subprocess.run(
                [
                    sys.executable,
                    HELPER_PATH,
                    "--case-dir",
                    PASS_CASE,
                    "--report",
                    str(Path(td) / "r.json"),
                    "--summary",
                ],
                cwd=REPO,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(step_summary.is_file())
            text = step_summary.read_text(encoding="utf-8")
            self.assertIn("验收报告：crystal-guard-min", text)
            self.assertIn("投板结论", text)


if __name__ == "__main__":
    unittest.main()
