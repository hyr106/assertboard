#!/usr/bin/env python3
"""AssertBoard Skill 零依赖一键修复提案与副本回归预览脚本（严格只读）。

在临时目录的工程副本上运行分级修复提案（mechanical / needs_decision / needs_design）与
副本回归测试，绝不修改源案例或源 .eprj3 文件，并输出人工确认所需的标准 CLI 命令模板。

用法示例：
  python skill/assertboard/scripts/repair_preview.py cases/breath-led
  python skill/assertboard/scripts/repair_preview.py cases/breath-led --md out/repair.md --json out/repair.json
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[2]
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from assertboard.cli import _write_text_atomic  # noqa: E402
from assertboard.repair import render_markdown, run_repair_study  # noqa: E402


def _validate_output_paths(
    case_dir: Path,
    outputs: dict[str, Path | None],
    assertions_path: Path | None,
) -> str:
    case_resolved = case_dir.resolve()
    input_resolved = (assertions_path or (case_dir / "assertions.json")).resolve()
    seen: dict[Path, str] = {}
    for flag, p in outputs.items():
        if p is None:
            continue
        rp = p.resolve()
        if rp.is_relative_to(case_resolved):
            return f"{flag} 输出路径不得位于案例目录内（保持源案例只读）: {p}"
        if rp == input_resolved:
            return f"{flag} 不得覆盖输入断言集: {p}"
        if rp in seen:
            return f"{seen[rp]} 与 {flag} 指向同一文件，会互相覆盖: {p}"
        seen[rp] = flag
    return ""


def preview_repairs(
    case_dir: Path,
    assertions_file: Path | None = None,
    *,
    md_out: Path | None = None,
    level: str = "all",
) -> dict[str, Any]:
    try:
        with tempfile.TemporaryDirectory(prefix="assertboard-repair-preview-") as tmpdir:
            study = run_repair_study(
                str(case_dir),
                tmpdir,
                assertion_file=str(assertions_file) if assertions_file else None,
                refresh_runtime=False,
            )
    except Exception as exc:
        return {
            "case": str(case_dir),
            "read_only": True,
            "proposal_count": 0,
            "by_level": {},
            "applied_in_copy": [],
            "regression_ok": False,
            "before_summary": {},
            "after_summary": {},
            "regression": {
                "passed": False,
                "fixed": [],
                "still_violated": [],
                "unverified_after": [],
                "missing_after": [],
                "new_violation": [],
                "new_error": [],
                "verdict_changed": [],
            },
            "human_confirmation_templates": [],
            "proposals": [],
            "outputs": {"md": None},
            "note": "修复提案预览未完成；源工程未被修改。",
            "error": f"修复提案预览失败: {type(exc).__name__}: {exc}",
        }

    md_written: str | None = None
    if md_out is not None:
        try:
            _write_text_atomic(str(md_out), render_markdown(study))
            md_written = str(md_out)
        except Exception as exc:
            return {
                "case": str(case_dir),
                "read_only": True,
                "proposal_count": 0,
                "by_level": {},
                "applied_in_copy": [],
                "regression_ok": False,
                "before_summary": {},
                "after_summary": {},
                "regression": {
                    "passed": False,
                    "fixed": [],
                    "still_violated": [],
                    "unverified_after": [],
                    "missing_after": [],
                    "new_violation": [],
                    "new_error": [],
                    "verdict_changed": [],
                },
                "human_confirmation_templates": [],
                "proposals": [],
                "outputs": {"md": None},
                "note": "修复提案 Markdown 写出失败；源工程未被修改。",
                "error": f"报告写出失败: {type(exc).__name__}: {exc}",
            }

    raw_proposals = study.get("proposals")
    proposals = [p for p in raw_proposals if isinstance(p, dict)] if isinstance(raw_proposals, list) else []
    by_level: dict[str, int] = {}
    confirm_commands: list[dict[str, str]] = []
    for p in proposals:
        lvl = str(p.get("level") or "needs_design")
        by_level[lvl] = by_level.get(lvl, 0) + 1
        if lvl == "mechanical":
            aid = str(p.get("assertion_id") or "")
            if aid:
                confirm_commands.append(
                    {
                        "proposal_id": aid,
                        "action": str(p.get("action") or p.get("summary") or ""),
                        "cli_template": (
                            f"python -m assertboard repair {case_dir} "
                            f"--apply-confirmed --confirm-proposal {aid} "
                            f"--confirmed-by <确认人姓名> --json repair-{aid}.json"
                        ),
                    }
                )

    regression = study.get("regression") if isinstance(study.get("regression"), dict) else {}
    regression_ok = regression.get("passed") is True
    filtered_proposals = (
        proposals
        if level == "all"
        else [p for p in proposals if str(p.get("level") or "needs_design") == level]
    )

    return {
        "case": str(case_dir),
        "read_only": True,
        "proposal_level_filter": level,
        "proposal_count": len(proposals),
        "filtered_proposal_count": len(filtered_proposals),
        "by_level": by_level,
        "applied_in_copy": study.get("applied") or [],
        "regression_ok": regression_ok,
        "before_summary": regression.get("before_summary") or {},
        "after_summary": regression.get("after_summary") or {},
        "regression": {
            "passed": regression_ok,
            "fixed": regression.get("fixed") or [],
            "still_violated": regression.get("still_violated") or [],
            "unverified_after": regression.get("unverified_after") or [],
            "missing_after": regression.get("missing_after") or [],
            "new_violation": regression.get("new_violation") or [],
            "new_error": regression.get("new_error") or [],
            "verdict_changed": regression.get("verdict_changed") or [],
        },
        "human_confirmation_templates": confirm_commands,
        "proposals": filtered_proposals,
        "outputs": {"md": md_written},
        "note": "本脚本仅在临时目录的工程副本上评估回归结果，源工程零修改；若副本回归出现新增违反项（exit_code=3），必须先解决连带影响（如同步 BOM/重选立创编号）后再由人工确认写回。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AssertBoard Skill 一键只读修复提案与副本回归预览"
    )
    parser.add_argument("case_dir", help="案例目录路径")
    parser.add_argument("--assertions", help="显式指定断言集 JSON 文件路径")
    parser.add_argument("--json", dest="json_out", help="将预览 JSON 写入文件")
    parser.add_argument("--md", dest="md_out", help="导出 Markdown 修复提案报告")
    parser.add_argument(
        "--level",
        choices=("all", "mechanical", "needs_decision", "needs_design"),
        default="all",
        help="只返回指定等级的修复提案（不影响 by_level 统计与回归结论）",
    )
    parser.add_argument("--quiet", action="store_true", help="不在 stdout 打印 JSON 汇总（常与 --json 合用）")
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir)
    if not case_dir.is_dir():
        print(f"ERROR: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    assertions_path = Path(args.assertions) if args.assertions else None
    path_err = _validate_output_paths(
        case_dir,
        outputs={
            "--json": Path(args.json_out) if args.json_out else None,
            "--md": Path(args.md_out) if args.md_out else None,
        },
        assertions_path=assertions_path,
    )
    if path_err:
        print(f"ERROR: {path_err}", file=sys.stderr)
        return 2

    payload = preview_repairs(
        case_dir,
        assertions_file=assertions_path,
        md_out=Path(args.md_out) if args.md_out else None,
        level=args.level,
    )
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.json_out:
        out_path = Path(args.json_out)
        _write_text_atomic(str(out_path), text + "\n")
    if not args.quiet:
        print(text)
    if payload.get("error"):
        return 2
    return 0 if payload["regression_ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
