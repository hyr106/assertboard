#!/usr/bin/env python3
"""GitHub Action 的本地执行核心：一次调用完成「验收 → 门禁 → Job Summary → 步骤输出」。

由仓库根目录的 ``action.yml`` 复合步骤调用，也可以在本地直接运行（无第三方依赖）：

    python tools/github_action.py --case-dir cases/crystal-guard-min \
        --report tmp/action/report.json --summary --summary-file tmp/action/summary.md

为何不直接把 ``run`` 和 ``gate`` 写成两条 shell 步骤
----------------------------------------------------
``assertboard run`` 在存在 FAIL/ERROR 时按设计返回退出码 1，但 CI 里是否阻断必须交给
``gate`` 判定：增量模式下（``--baseline-report``）存量 FAIL 可以继续存在，只阻断新引入的问题。
因此本脚本先捕获 ``run`` 的退出码（只要求产出报告），再以 ``gate`` 的退出码作为最终结果。

产出与约定
----------
* ``--report``：验收报告 JSON（必需）；
* ``--md`` / ``--html``：可选 Markdown / HTML 报告；
* ``--gate-json``：门禁结论 JSON（缺省为 ``<report>.gate.json``）；
* ``--sarif`` / ``--junit``：可选 SARIF 2.1.0 / JUnit XML；
* ``--summary``：把 Markdown 报告追加到 ``GITHUB_STEP_SUMMARY``（未设置时退回 ``--summary-file``）；
* ``GITHUB_OUTPUT``（或 ``--github-output``）：追加 ``report`` / ``gate_json`` /
  ``release_decision`` / ``gate_exit_code`` 四个步骤输出。

返回码：``gate`` 的 0/1（放行/阻断）；参数或输入错误返回 2。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from typing import Optional, Sequence

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

FAIL_ON_CHOICES = ("new-fail", "new-fail-or-unverifiable", "any-fail")


def _call_cli(argv: Sequence[str]) -> int:
    """在同一进程内调用 assertboard CLI，返回其退出码（不触发 sys.exit）。"""
    from assertboard.cli import main as cli_main

    try:
        rc = cli_main(list(argv))
    except SystemExit as exc:  # argparse 参数错误等
        code = exc.code
        return int(code) if isinstance(code, int) else 2
    return int(rc or 0)


def _append_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _load_json(path: str) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _release_decision(report_path: str, gate_path: str) -> str:
    gate = _load_json(gate_path) or {}
    rel = gate.get("release")
    if isinstance(rel, dict) and isinstance(rel.get("decision"), str):
        return rel["decision"]
    report = _load_json(report_path) or {}
    rel = report.get("release")
    if isinstance(rel, dict) and isinstance(rel.get("decision"), str):
        return rel["decision"]
    return ""


def _cleanup_tmp(md: str, tmp_dir: str) -> None:
    try:
        if md and os.path.isfile(md):
            os.remove(md)
        os.rmdir(tmp_dir)
    except OSError:
        pass


def _write_github_outputs(path: str, values: dict) -> None:
    lines = []
    for key, val in values.items():
        text = "" if val is None else str(val)
        # GITHUB_OUTPUT 单行格式不接受裸换行；路径/枚举值正常不会出现。
        text = text.replace("\r", " ").replace("\n", " ")
        lines.append("%s=%s\n" % (key, text))
    _append_text(path, "".join(lines))


def run_action(args: argparse.Namespace) -> int:
    case_dir = args.case_dir
    if not os.path.isdir(case_dir):
        print("错误: 案例目录不存在: %s" % case_dir, file=sys.stderr)
        return 2

    report = args.report
    gate_json = args.gate_json or (os.path.splitext(report)[0] + ".gate.json")

    # 需要写 Job Summary 但未指定 Markdown 输出时，用临时文件承接 run 的 --md。
    tmp_dir = None
    md = args.md
    if not md and args.summary:
        tmp_dir = tempfile.mkdtemp(prefix="assertboard-action-")
        md = os.path.join(tmp_dir, "report.md")

    run_argv = ["run", case_dir, "--quiet", "--json", report]
    if args.assertions:
        run_argv += ["--assertions", args.assertions]
    if md:
        run_argv += ["--md", md]
    if args.html:
        run_argv += ["--html", args.html]

    rc_run = _call_cli(run_argv)
    # run 的退出码 1 只表示报告里有 FAIL/ERROR；只要报告产出成功就继续交给 gate 判定。
    if not os.path.isfile(report):
        print(
            "错误: 验收未产出报告（run 退出码 %d），无法执行门禁" % rc_run,
            file=sys.stderr,
        )
        if tmp_dir:
            _cleanup_tmp(md, tmp_dir)
        return 2
    if rc_run == 2:
        if tmp_dir:
            _cleanup_tmp(md, tmp_dir)
        return 2

    gate_argv = ["gate", report, "--quiet", "--json", gate_json]
    if args.baseline:
        gate_argv += ["--since", args.baseline]
    if args.fail_on:
        gate_argv += ["--fail-on", args.fail_on]
    if args.sarif:
        gate_argv += ["--sarif", args.sarif]
    if args.junit:
        gate_argv += ["--junit", args.junit]

    rc_gate = _call_cli(gate_argv)

    decision = _release_decision(report, gate_json)

    outputs = {
        "report": os.path.abspath(report),
        "gate_json": os.path.abspath(gate_json),
        "release_decision": decision,
        "gate_exit_code": rc_gate,
    }
    github_output = args.github_output or os.environ.get("GITHUB_OUTPUT", "")
    if github_output:
        _write_github_outputs(github_output, outputs)

    if args.summary:
        summary_targets = []
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            summary_targets.append(os.environ["GITHUB_STEP_SUMMARY"])
        if args.summary_file:
            summary_targets.append(args.summary_file)
        if md and os.path.isfile(md):
            try:
                with open(md, "r", encoding="utf-8") as f:
                    body = f.read()
                block = body if body.endswith("\n") else body + "\n"
                for target in summary_targets:
                    _append_text(target, block)
            except OSError as exc:
                print("警告: 写入 Job Summary 失败: %s" % exc, file=sys.stderr)
        else:
            print("警告: 未找到 Markdown 报告，跳过 Job Summary", file=sys.stderr)

    if tmp_dir:
        _cleanup_tmp(md, tmp_dir)

    verdict = "PASS" if rc_gate == 0 else ("BLOCK" if rc_gate == 1 else "ERROR")
    print(
        "AssertBoard Action: gate=%s（exit=%d）· release=%s · report=%s"
        % (verdict, rc_gate, decision or "UNKNOWN", report)
    )
    return rc_gate


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="AssertBoard GitHub Action 执行核心：验收 + 门禁 + Job Summary + 步骤输出"
    )
    p.add_argument("--case-dir", required=True, help="案例目录（含 assertions.json 等）")
    p.add_argument("--assertions", default="", help="可选断言集 JSON；缺省使用案例目录内 assertions.json")
    p.add_argument("--report", required=True, help="验收报告 JSON 输出路径")
    p.add_argument("--md", default="", help="可选 Markdown 报告输出路径")
    p.add_argument("--html", default="", help="可选 HTML 报告输出路径")
    p.add_argument("--baseline", default="", help="基线报告 JSON；提供后走 gate --since 增量门禁")
    p.add_argument("--fail-on", default="", choices=FAIL_ON_CHOICES, help="门禁阻断策略")
    p.add_argument("--sarif", default="", help="可选 SARIF 2.1.0 输出路径")
    p.add_argument("--junit", default="", help="可选 JUnit XML 输出路径")
    p.add_argument("--gate-json", default="", help="门禁结论 JSON 输出路径（缺省 <report>.gate.json）")
    p.add_argument("--summary", action="store_true", help="把 Markdown 报告追加到 GITHUB_STEP_SUMMARY")
    p.add_argument("--summary-file", default="", help="本地/测试用：额外追加摘要的目标文件")
    p.add_argument("--github-output", default="", help="步骤输出文件（缺省读取环境变量 GITHUB_OUTPUT）")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return run_action(args)


if __name__ == "__main__":
    sys.exit(main())
