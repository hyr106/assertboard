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

from assertboard.repair import render_markdown, run_repair_study  # noqa: E402


def preview_repairs(
    case_dir: Path,
    assertions_file: Path | None = None,
    *,
    md_out: Path | None = None,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="assertboard-repair-preview-") as tmpdir:
        study = run_repair_study(
            str(case_dir),
            tmpdir,
            assertion_file=str(assertions_file) if assertions_file else None,
            refresh_runtime=False,
        )

    if md_out is not None:
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown(study), encoding="utf-8")

    proposals = study.get("proposals") or []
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

    regression = study.get("regression") or {}
    regression_ok = bool(regression.get("passed", True))

    return {
        "case": str(case_dir),
        "read_only": True,
        "proposal_count": len(proposals),
        "by_level": by_level,
        "applied_in_copy": study.get("applied") or [],
        "regression_ok": regression_ok,
        "before_summary": regression.get("before_summary") or {},
        "after_summary": regression.get("after_summary") or {},
        "regression": {
            "passed": regression_ok,
            "fixed": regression.get("fixed") or [],
            "still_violated": regression.get("still_violated") or [],
            "new_violation": regression.get("new_violation") or [],
            "new_error": regression.get("new_error") or [],
            "verdict_changed": regression.get("verdict_changed") or [],
        },
        "human_confirmation_templates": confirm_commands,
        "proposals": proposals,
        "outputs": {"md": str(md_out) if md_out else None},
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
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir)
    if not case_dir.is_dir():
        print(f"ERROR: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    payload = preview_repairs(
        case_dir,
        assertions_file=Path(args.assertions) if args.assertions else None,
        md_out=Path(args.md_out) if args.md_out else None,
    )
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if payload["regression_ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
