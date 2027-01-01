#!/usr/bin/env python3
"""AssertBoard Skill 零依赖一键预检脚本（供宿主 Agent 与人工快速调用）。

串联执行：
1. 环境就绪度体检（doctor --no-eda）
2. 静态断言规范与 B1-B10 覆盖盲区审计（validate_assertions + audit_assertion_coverage）
3. 确定性验收引擎求值（run_case），可选同步产出 JSON / Markdown / HTML 报告

用法示例：
  python skill/assertboard/scripts/preflight.py cases/breath-led
  python skill/assertboard/scripts/preflight.py cases/eight-layer-hs --html out/report.html --json out/preflight.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# 自动定位仓库 src/ 目录（零第三方依赖）
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[2]
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from assertboard.assertion import Verdict  # noqa: E402
from assertboard.baseline import build_digest  # noqa: E402
from assertboard.cli import _find_netlist, _write_text_atomic  # noqa: E402
from assertboard.diff import compare_reports, load_report  # noqa: E402
from assertboard.doctor import run_doctor  # noqa: E402
from assertboard.engine import render_markdown, run_case  # noqa: E402
from assertboard.evidence import load_netlist  # noqa: E402
from assertboard.html_report import render_diff_html, render_html  # noqa: E402
from assertboard.llm.generate import audit_assertion_coverage, validate_assertions  # noqa: E402


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _audit_case_assertions(case_dir: Path, assertions_path: Path) -> dict[str, Any]:
    raw = json.loads(
        assertions_path.read_text(encoding="utf-8-sig"),
        object_pairs_hook=_unique_json_fields,
    )

    nl = None
    nl_path = _find_netlist(str(case_dir))
    if nl_path and Path(nl_path).is_file():
        try:
            nl = load_netlist(nl_path)
        except Exception:
            nl = None

    intent_text = ""
    intent_file = case_dir / "intent.md"
    if intent_file.is_file():
        try:
            intent_text = intent_file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            intent_text = ""

    eng_evidence = ""
    try:
        eng_evidence = build_digest(str(case_dir), include_track_rule_scope=True)
    except Exception:
        eng_evidence = ""

    schema_errors: list[str] = []
    blindspots: list[str] = []
    if nl is not None:
        schema_errors = validate_assertions(raw, nl)
        if isinstance(raw, dict) and not schema_errors:
            blindspots = audit_assertion_coverage(
                raw, nl, intent=intent_text, engineering_evidence=eng_evidence
            )
    else:
        blindspots = ["未在案例目录找到可解析网表，跳过基于网表的静态盲区审计。"]

    return {
        "assertions_file": str(assertions_path),
        "count": (
            len(raw["assertions"])
            if isinstance(raw, dict) and isinstance(raw.get("assertions"), list)
            else 0
        ),
        "schema_errors": schema_errors,
        "blindspot_warnings": blindspots,
        "audit_ok": len(schema_errors) == 0,
    }


def _validate_output_paths(
    case_dir: Path,
    outputs: dict[str, Path | None],
    inputs: dict[str, Path | None],
) -> str:
    case_resolved = case_dir.resolve()
    input_resolved: dict[Path, str] = {}
    for flag, p in inputs.items():
        if p is not None:
            input_resolved[p.resolve()] = flag
    seen_out: dict[Path, str] = {}
    for flag, p in outputs.items():
        if p is None:
            continue
        rp = p.resolve()
        if rp.is_relative_to(case_resolved):
            return f"{flag} 输出路径不得位于案例目录内（保持源案例只读）: {p}"
        if rp in input_resolved:
            return f"{flag} 不得覆盖输入文件 {input_resolved[rp]}: {p}"
        if rp in seen_out:
            return f"{seen_out[rp]} 与 {flag} 指向同一文件，会互相覆盖: {p}"
        seen_out[rp] = flag
    return ""


def run_preflight(
    case_dir: Path,
    assertions_file: Path | None = None,
    *,
    with_eda_doctor: bool = False,
    html_out: Path | None = None,
    md_out: Path | None = None,
    report_json_out: Path | None = None,
    since_report: Path | None = None,
    fail_on: str = "new-fail",
    diff_html_out: Path | None = None,
    include_intent_coverage: bool = False,
) -> dict[str, Any]:
    doctor_report = run_doctor(check_eda=with_eda_doctor)
    assertions_path = assertions_file or (case_dir / "assertions.json")

    if assertions_path.exists():
        try:
            audit_info = _audit_case_assertions(case_dir, assertions_path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            audit_info = {
                "assertions_file": str(assertions_path),
                "count": 0,
                "schema_errors": [f"断言文件不可读或格式无效: {assertions_path}: {exc}"],
                "blindspot_warnings": [],
                "audit_ok": False,
            }
    else:
        audit_info = {
            "assertions_file": str(assertions_path),
            "count": 0,
            "schema_errors": [f"找不到断言文件: {assertions_path}"],
            "blindspot_warnings": [],
            "audit_ok": False,
        }

    try:
        report = run_case(str(case_dir), str(assertions_path))
    except Exception as exc:
        return {
            "case": str(case_dir),
            "gate": "blocked",
            "exit_code": 2,
            "doctor_ok": doctor_report.get("ok") is True,
            "assertion_kinds_count": doctor_report.get("assertion_kinds_count"),
            "assertion_audit": audit_info,
            "summary": {},
            "failed_ids": [],
            "error_ids": [],
            "unverifiable_ids": [],
            "outputs": {"md": None, "html": None},
            "error": f"验收执行失败: {type(exc).__name__}: {exc}",
        }

    outputs: dict[str, str | None] = {"md": None, "html": None}
    if report_json_out is not None:
        outputs["report_json"] = None
    if diff_html_out is not None:
        outputs["diff_html"] = None
    baseline_comparison: dict[str, Any] | None = None
    try:
        if md_out is not None:
            _write_text_atomic(str(md_out), render_markdown(report))
            outputs["md"] = str(md_out)
        if html_out is not None:
            _write_text_atomic(
                str(html_out),
                render_html(report, case_dir=str(case_dir), assertion_file=str(assertions_path)),
            )
            outputs["html"] = str(html_out)
        if report_json_out is not None:
            _write_text_atomic(
                str(report_json_out),
                json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
            )
            outputs["report_json"] = str(report_json_out)
        if since_report is not None:
            old_doc = load_report(str(since_report))
            diff = compare_reports(old_doc, report.to_dict(), fail_on=fail_on)
            baseline_comparison = {
                "summary": diff["summary"],
                "gate": diff["gate"],
            }
            if diff_html_out is not None:
                _write_text_atomic(str(diff_html_out), render_diff_html(diff))
                outputs["diff_html"] = str(diff_html_out)
    except Exception as exc:
        return {
            "case": str(case_dir),
            "gate": "blocked",
            "exit_code": 2,
            "doctor_ok": doctor_report.get("ok") is True,
            "assertion_kinds_count": doctor_report.get("assertion_kinds_count"),
            "assertion_audit": audit_info,
            "summary": {},
            "failed_ids": [],
            "error_ids": [],
            "unverifiable_ids": [],
            "outputs": outputs,
            "error": f"报告写出失败: {type(exc).__name__}: {exc}",
        }

    summary = report.summary
    fail_count = int(summary.get("fail", 0))
    error_count = int(summary.get("error", 0))
    unverifiable_count = int(summary.get("unverifiable", 0))

    if error_count > 0 or not audit_info["audit_ok"]:
        gate = "blocked"
        exit_code = 2
    elif fail_count > 0:
        gate = "rejected"
        exit_code = 1
    elif unverifiable_count > 0:
        gate = "needs_review"
        exit_code = 3
    else:
        gate = "passed"
        exit_code = 0

    result: dict[str, Any] = {
        "case": str(case_dir),
        "gate": gate,
        "exit_code": exit_code,
        "doctor_ok": doctor_report.get("ok") is True,
        "assertion_kinds_count": doctor_report.get("assertion_kinds_count"),
        "assertion_audit": audit_info,
        "summary": summary,
        "failed_ids": [r.assertion_id for r in report.results if r.verdict == Verdict.FAIL],
        "error_ids": [r.assertion_id for r in report.results if r.verdict == Verdict.ERROR],
        "unverifiable_ids": [r.assertion_id for r in report.results if r.verdict == Verdict.UNVERIFIABLE],
        "outputs": outputs,
    }
    if include_intent_coverage and (case_dir / "intent.md").is_file():
        from assertboard.intent_coverage import evaluate_intent_coverage

        try:
            ic = evaluate_intent_coverage(str(case_dir), str(assertions_path))
            ic_summary = ic.get("summary") if isinstance(ic.get("summary"), dict) else {}
            result["intent_coverage"] = {
                "section_coverage_rate": ic_summary.get("section_coverage_rate"),
                "source_traceable_rate": ic_summary.get("source_trace_rate"),
                "uncovered_sections": list(ic_summary.get("uncovered_sections") or []),
            }
        except Exception as exc:
            result["intent_coverage"] = {"error": f"{type(exc).__name__}: {exc}"}
    if baseline_comparison is not None:
        result["baseline_comparison"] = baseline_comparison
        if baseline_comparison["gate"].get("passed") is not True:
            if result["gate"] != "blocked":
                result["gate"] = "rejected"
                result["exit_code"] = 1
        elif error_count == 0 and audit_info["audit_ok"] and (fail_count > 0 or unverifiable_count > 0):
            # 增量门禁通过（存量 FAIL/UNVERIFIABLE 未新增），保留明细供查阅，退出码放行。
            result["gate"] = "passed"
            result["exit_code"] = 0
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AssertBoard Skill 一键预检：环境体检 + 断言 B1-B10 盲区审计 + 确定性引擎验收"
    )
    parser.add_argument("case_dir", help="案例目录路径（含 assertions.json 与工程取证文件）")
    parser.add_argument("--assertions", help="显式指定断言集 JSON 文件路径")
    parser.add_argument("--with-eda", action="store_true", help="连带探测本机 lceda-pro CLI")
    parser.add_argument("--json", dest="json_out", help="将结构化预检结果写入 JSON 文件")
    parser.add_argument("--md", dest="md_out", help="导出 Markdown 验收报告")
    parser.add_argument("--html", dest="html_out", help="导出零依赖单文件交互式 HTML 验收报告")
    parser.add_argument("--report-json", dest="report_json_out", help="导出原始验收报告 JSON（可作为后续 --since 基线）")
    parser.add_argument("--since", dest="since_report", help="可选：旧版验收报告 JSON，启用增量门禁对比")
    parser.add_argument(
        "--fail-on",
        choices=["new-fail", "new-fail-or-unverifiable", "any-fail"],
        default="new-fail",
        help="增量门禁阻断策略（仅配合 --since 生效，默认 new-fail）",
    )
    parser.add_argument("--diff-html", dest="diff_html_out", help="配合 --since 导出交互式增量对比 HTML 报告")
    parser.add_argument("--intent-coverage", action="store_true", help="若案例含 intent.md，附加意图覆盖率摘要")
    parser.add_argument("--quiet", action="store_true", help="不在 stdout 打印 JSON 汇总（常与 --json 合用）")
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir)
    if not case_dir.is_dir():
        print(f"ERROR: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2
    if args.diff_html_out and not args.since_report:
        print("ERROR: --diff-html 必须配合 --since 使用", file=sys.stderr)
        return 2

    path_err = _validate_output_paths(
        case_dir,
        outputs={
            "--json": Path(args.json_out) if args.json_out else None,
            "--md": Path(args.md_out) if args.md_out else None,
            "--html": Path(args.html_out) if args.html_out else None,
            "--report-json": Path(args.report_json_out) if args.report_json_out else None,
            "--diff-html": Path(args.diff_html_out) if args.diff_html_out else None,
        },
        inputs={
            "--assertions": Path(args.assertions) if args.assertions else (case_dir / "assertions.json"),
            "--since": Path(args.since_report) if args.since_report else None,
        },
    )
    if path_err:
        print(f"ERROR: {path_err}", file=sys.stderr)
        return 2

    payload = run_preflight(
        case_dir,
        assertions_file=Path(args.assertions) if args.assertions else None,
        with_eda_doctor=args.with_eda,
        html_out=Path(args.html_out) if args.html_out else None,
        md_out=Path(args.md_out) if args.md_out else None,
        report_json_out=Path(args.report_json_out) if args.report_json_out else None,
        since_report=Path(args.since_report) if args.since_report else None,
        fail_on=args.fail_on,
        diff_html_out=Path(args.diff_html_out) if args.diff_html_out else None,
        include_intent_coverage=args.intent_coverage,
    )

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.json_out:
        out_path = Path(args.json_out)
        _write_text_atomic(str(out_path), text + "\n")
    if not args.quiet:
        print(text)
    return int(payload["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
