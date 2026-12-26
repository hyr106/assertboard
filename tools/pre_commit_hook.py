#!/usr/bin/env python3
"""pre-commit 钩子：对本次提交涉及的案例目录跑 AssertBoard 验收并按策略门禁（只读）。

用法（由 .pre-commit-hooks.yaml 调用，也可手工执行）::

    python tools/pre_commit_hook.py [--case-dir DIR] [--assertions FILE]
                                    [--baseline REPORT] [--fail-on POLICY]
                                    [file ...]

两种定位方式
------------
1. 显式 ``--case-dir DIR``：只检查这一个案例目录（显式模式）；
2. 不给 ``--case-dir``：由 pre-commit 传入的变更文件路径反查——从文件所在目录逐级
   向上查找含 ``assertions.json`` 的目录，去重后逐个检查；没有任何命中时打印提示并
   以 0 退出（本次提交没有触及案例）。

门禁语义与 ``assertboard gate`` 完全一致
----------------------------------------
- 未给 ``--baseline``：默认 ``any-fail``（存在 FAIL/ERROR 即阻断）；
- 给了 ``--baseline``：默认 ``new-fail``（只阻断新引入的 FAIL/ERROR，存量问题不误伤）；
  ``--fail-on`` 可显式覆盖。
  注意：``cases/breath-led`` 等案例本身带存量 FAIL —— 对它们做提交钩子时请传
  ``--baseline``（或改用已有全 PASS 的案例）。

退出码：0 = 全部通过或未涉及案例；1 = 有案例被门禁阻断；2 = 参数/路径/基线错误。
本脚本只读，不修改案例目录与任何工程文件，也不调用模型。
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from assertboard.diff import compare_reports, gate_report, load_report  # noqa: E402
from assertboard.engine import run_case  # noqa: E402

POLICIES = ("new-fail", "new-fail-or-unverifiable", "any-fail")


def _find_case_dir(file_path: str, max_up: int = 6) -> str:
    """从变更文件路径向上查找含 assertions.json 的目录；找不到返回空串。"""
    cur = os.path.dirname(os.path.abspath(file_path))
    for _ in range(max_up):
        if os.path.isfile(os.path.join(cur, "assertions.json")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def _collect_case_dirs(files: list[str]) -> list[str]:
    out: list[str] = []
    for f in files:
        case = _find_case_dir(f)
        if case and case not in out:
            out.append(case)
    return out


def _print_blocked(report, fail_ids: list[str], limit: int = 5) -> None:
    by_id = {r.assertion_id: r for r in report.results}
    for rid in fail_ids[:limit]:
        r = by_id.get(rid)
        if r is None:
            continue
        desc = (r.description or r.kind or "").strip()
        if len(desc) > 60:
            desc = desc[:57] + "..."
        print(f"  - {rid} [{r.kind}] {desc}")
    if len(fail_ids) > limit:
        print(f"  ... 另有 {len(fail_ids) - limit} 项，运行 `python -m assertboard run <case>` 查看全部")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pre_commit_hook.py",
        description="pre-commit 钩子：对变更涉及的案例目录执行 AssertBoard 验收与门禁（只读）",
    )
    parser.add_argument("--case-dir", default="", help="显式指定案例目录（缺省由传入文件路径反查）")
    parser.add_argument("--assertions", default="", help="断言集 JSON 路径（缺省 <case>/assertions.json，仅单案例可用）")
    parser.add_argument("--baseline", default="", help="基线报告 JSON；提供后按增量门禁（默认 new-fail）")
    parser.add_argument(
        "--fail-on",
        default="",
        choices=list(POLICIES),
        help="门禁策略（缺省：无基线 any-fail，有基线 new-fail）",
    )
    parser.add_argument("files", nargs="*", help="pre-commit 传入的变更文件路径")
    args = parser.parse_args(argv)

    if args.case_dir:
        case_dir = os.path.abspath(args.case_dir)
        if not os.path.isdir(case_dir):
            print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
            return 2
        targets = [case_dir]
    else:
        targets = _collect_case_dirs(args.files)

    if not targets:
        print("[AssertBoard] 本次变更未涉及含 assertions.json 的案例目录，跳过。")
        return 0

    if args.assertions and len(targets) > 1:
        print("错误: --assertions 只能与单个案例目录或 --case-dir 一起使用", file=sys.stderr)
        return 2
    if args.baseline and len(targets) > 1:
        print("错误: --baseline 只能与单个案例目录或 --case-dir 一起使用", file=sys.stderr)
        return 2

    baseline = None
    if args.baseline:
        try:
            baseline = load_report(args.baseline)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            print(f"错误: 基线报告无效: {exc}", file=sys.stderr)
            return 2

    blocked = 0
    for case_dir in targets:
        assertions = args.assertions or None
        if assertions:
            assertions = os.path.abspath(assertions)
            if not os.path.isfile(assertions):
                print(f"错误: 断言集文件不存在: {assertions}", file=sys.stderr)
                return 2
        if not os.path.isfile(os.path.join(case_dir, "assertions.json")) and not assertions:
            print(f"错误: 案例目录缺少 assertions.json: {case_dir}", file=sys.stderr)
            return 2
        try:
            report = run_case(case_dir, assertions)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            print(f"错误: 验收执行失败（{case_dir}）: {exc}", file=sys.stderr)
            return 2
        report_dict = report.to_dict()
        try:
            if baseline is not None:
                policy = args.fail_on or "new-fail"
                diff = compare_reports(baseline, report_dict, fail_on=policy)
                gate = diff["gate"]
                fail_ids = [x["id"] for x in diff["buckets"]["new_fail"]]
            else:
                policy = args.fail_on or "any-fail"
                gate_obj = gate_report(report_dict, fail_on=policy)
                gate = gate_obj["gate"]
                fail_ids = list(gate_obj.get("fail_ids") or [])
        except (ValueError, TypeError, RecursionError) as exc:
            print(f"错误: 门禁计算失败（{case_dir}）: {exc}", file=sys.stderr)
            return 2

        s = report.summary
        name = os.path.basename(case_dir)
        status = "通过" if gate["passed"] else "阻断"
        print(
            f"[AssertBoard] {name}: 门禁{status}（policy={gate['policy']}）"
            f" — PASS {s['pass']} / FAIL {s['fail']} / UNVERIFIABLE {s['unverifiable']}"
            f" / ERROR {s['error']}"
        )
        if not gate["passed"]:
            blocked += 1
            _print_blocked(report, fail_ids)
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
