"""AssertBoard 命令行入口。

用法：
    python -m assertboard run cases/breath-led
    python -m assertboard run cases/breath-led --json out.json --md out.md
    python -m assertboard kinds

零依赖：仅使用 Python 标准库。
"""

from __future__ import annotations

import argparse
import os
import sys

from .assertion import Verdict
from .engine import render_markdown, run_case
from .evaluators import available_kinds


def _cmd_run(args: argparse.Namespace) -> int:
    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    try:
        report = run_case(case_dir, args.assertions)
    except FileNotFoundError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"错误: 验收执行失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    s = report.summary

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(report.to_json())
        print(f"JSON 报告已写入: {args.json}")

    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(render_markdown(report))
        print(f"Markdown 报告已写入: {args.md}")

    if not args.quiet:
        print(f"案例: {report.case}")
        print(f"生成时间: {report.generated_at}")
        print()
        print(f"断言总数        {s['total']}")
        print(f"通过 PASS       {s['pass']}")
        print(f"违反 FAIL       {s['fail']}")
        print(f"需人工确认      {s['unverifiable']}")
        if s["error"]:
            print(f"求值错误 ERROR  {s['error']}")
        print()

        fails = [r for r in report.results if r.verdict == Verdict.FAIL]
        if fails:
            print("=== 违反项 ===")
            for r in fails:
                print(f"[FAIL] {r.assertion_id}  {r.description}")
                for v in r.violations:
                    print(f"       {v.describe()}")
                print()

        unver = [r for r in report.results if r.verdict == Verdict.UNVERIFIABLE]
        if unver:
            print("=== 需人工确认 ===")
            for r in unver:
                print(f"[UNVERIFIABLE] {r.assertion_id}  {r.description}")
            print()

        errors = [r for r in report.results if r.verdict == Verdict.ERROR]
        if errors:
            print("=== 求值错误 ===")
            for r in errors:
                print(f"[ERROR] {r.assertion_id}  {r.note}")
            print()

    # 退出码：0 = 无违反无错误；1 = 存在违反或错误
    if s["fail"] or s["error"]:
        return 1
    return 0


def _cmd_kinds(args: argparse.Namespace) -> int:
    print("可用的断言类型:")
    for k in available_kinds():
        print(f"  {k}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="assertboard",
        description="AssertBoard — 断言式板级验收 Agent",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="对一个案例执行验收")
    p_run.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_run.add_argument("--assertions", help="断言集文件路径（默认 <case>/assertions.json）")
    p_run.add_argument("--json", help="输出 JSON 报告到指定路径")
    p_run.add_argument("--md", help="输出 Markdown 报告到指定路径")
    p_run.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_run.set_defaults(func=_cmd_run)

    p_kinds = sub.add_parser("kinds", help="列出可用的断言类型")
    p_kinds.set_defaults(func=_cmd_kinds)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
