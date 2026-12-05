"""实验：属性级提案 + BOM 同步后的回归验证（案例 1）。

为什么做这个实验
----------------
`assertboard repair --regress` 在「只改网表属性」时**必然失败**：
把 R6/R7 的网表封装由 0402 改成 0603 会与 BOM 的 `R0402` 冲突，
`B1-15c`（BOM↔网表封装一致性）变成新增违反。这是有意的——回归验证要拦住半截修复。

本实验回答两个问题：
1. 把 BOM 也同步之后，回归是否通过？
2. 回归通过是否等于「板子没问题」？

必须如实声明的假设（不得当成引擎能力）
--------------------------------------
- BOM 用封装库全名（`R0402`），网表用简称（`0402`）。本脚本按
  「保留前缀、只替换尺寸码」得到 `R0603`。**这是命名映射假设，必须由人确认**；
  `repair` 模块本身刻意不做这件事（它把 BOM 同步列为连带影响，不自动执行）。
- 立创编号（Supplier Part）**不改动**：重新选型要人决定，脚本不猜编号。
  后果是修复后的副本里「编号仍指向 0402 器件、封装却写 0603」这一矛盾
  **没有任何断言能检出**——这正是提案必须列连带影响的理由，也是本实验的结论之一。

运行：
    PYTHONPATH=src python tools/exp_repair_with_bom_sync.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from assertboard.engine import load_assertions, run_case  # noqa: E402
from assertboard.evaluators import _SIZE_CODE_RE  # noqa: E402  复用同一套尺寸码口径
from assertboard.inject import _xlsx_set_cell_text  # noqa: E402  同包复用，避免两套 xlsx 改写
from assertboard.repair import (  # noqa: E402
    LEVEL_MECHANICAL,
    apply_to_copy,
    build_proposals,
    compare_reports,
)

CASE = os.path.join(ROOT, "cases", "breath-led")
OUT_JSON = os.path.join(ROOT, "docs", "repair", "exp-bom-sync.json")

BOM_COL = {"footprint": "E", "value": "F"}


def _bom_path(case: str) -> str:
    d = os.path.join(case, "export")
    hits = sorted(f for f in os.listdir(d) if f.endswith("-bom.xlsx"))
    if len(hits) != 1:
        raise RuntimeError(f"{d} 中匹配 -bom.xlsx 的文件应恰好 1 个，实际 {len(hits)} 个")
    return os.path.join(d, hits[0])


def _designator_in(row: dict, designator: str) -> bool:
    parts = [p.strip() for p in str(row.get("Designator", "")).replace(";", ",").split(",")]
    return designator in parts


def _map_bom_footprint(current: str, target_netlist_fp: str) -> str:
    """把 BOM 的封装库全名里的尺寸码换成目标尺寸码，保留前缀。

    例：`R0402` + 目标 `0603` → `R0603`。
    这是**命名映射假设**，不是引擎能力：真实工程里必须由人确认库名。
    """
    sizes = _SIZE_CODE_RE.findall(target_netlist_fp.upper())
    if not sizes:
        return ""
    want = sizes[0]
    if not _SIZE_CODE_RE.search(current.upper()):
        return ""
    return _SIZE_CODE_RE.sub(want, current, count=1)


def main() -> int:
    before = run_case(CASE)
    proposals = build_proposals(CASE, report=before)
    mechanical = [p for p in proposals if p.level == LEVEL_MECHANICAL]

    # 原始 BOM 值必须从**源案例**读：R6 与 R7 共用同一行，改完 R6 再读会拿到新值，
    # 把「from」记成改后的值（曾真实发生过的记录错误）。
    orig_bom = _bom_path(CASE)
    orig_rows = {
        d: {"footprint": _current_bom_footprint(orig_bom, d), "value": _current_bom_value(orig_bom, d)}
        for d in sorted({p.designator for p in mechanical})
    }

    work = tempfile.mkdtemp(prefix="assertboard-exp-bomsync-")
    try:
        dst = os.path.join(work, "repaired")
        applied = apply_to_copy(CASE, dst, proposals)

        bom = _bom_path(dst)
        bom_changes: list[dict[str, str]] = []
        for p in applied:
            if p.kind == "component_footprint":
                current = orig_rows[p.designator]["footprint"]
                new_fp = _map_bom_footprint(current, p.to_value)
                if not new_fp:
                    raise RuntimeError(f"{p.designator}: 无法从 {current!r} 映射到 {p.to_value!r}")
                ok = _xlsx_set_cell_text(
                    bom, lambda row, d=p.designator: _designator_in(row, d), BOM_COL["footprint"], new_fp
                )
                if not ok:
                    raise RuntimeError(f"{p.designator}: BOM 封装单元格改写失败")
                bom_changes.append(
                    {"designator": p.designator, "field": "Footprint", "from": current, "to": new_fp}
                )
            elif p.kind == "component_value":
                current = orig_rows[p.designator]["value"]
                ok = _xlsx_set_cell_text(
                    bom, lambda row, d=p.designator: _designator_in(row, d), BOM_COL["value"], p.to_value
                )
                if not ok:
                    raise RuntimeError(f"{p.designator}: BOM 值单元格改写失败")
                bom_changes.append(
                    {"designator": p.designator, "field": "Value", "from": current, "to": p.to_value}
                )

        after = run_case(dst, os.path.join(dst, "assertions.json"))
        reg = compare_reports(before, after)

        # 连带影响是否被断言集覆盖：立创编号需重新选型，但案例 1 没有该位号的
        # component_lcsc 断言（all_components_lcsc 只要求非空）→ 覆盖不到。
        _meta, assertions = load_assertions(os.path.join(CASE, "assertions.json"))
        lcsc_cover = {
            d: sorted(
                a.id
                for a in assertions
                if a.kind == "component_lcsc" and str(a.params.get("designator", "")) == d
            )
            for d in sorted({p.designator for p in applied})
        }

        result = {
            "case": "breath-led",
            "experiment": "属性级提案 + BOM 同步后的回归验证",
            "assumptions": [
                "BOM 封装库名按「保留前缀、替换尺寸码」映射（R0402 → R0603），须人工确认",
                "立创编号（Supplier Part）不改动，重新选型须人工完成",
                "PCB 板上封装不改动（换封装等于重新布局）",
            ],
            "applied_proposals": [p.to_dict() for p in applied],
            "bom_changes": bom_changes,
            "regression": reg,
            "lcsc_assertion_coverage": lcsc_cover,
            "uncovered_side_effects": [
                f"{p.designator}: 立创编号仍为旧料（未重新选型），"
                f"该位号的 component_lcsc 断言数 = {len(lcsc_cover.get(p.designator, []))}"
                for p in applied
                if not lcsc_cover.get(p.designator)
            ],
        }
        os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
        with open(OUT_JSON, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"已应用提案      {', '.join(p.assertion_id for p in applied) or '无'}")
    print(f"BOM 同步        {len(bom_changes)} 处")
    for c in bom_changes:
        print(f"  {c['designator']} {c['field']}: {c['from']!r} → {c['to']!r}")
    print(f"已修复          {', '.join(reg['fixed']) or '无'}")
    print(f"仍违反          {', '.join(reg['still_violated']) or '无'}")
    print(f"新增违反        {', '.join(reg['new_violation']) or '无'}")
    print(f"回归结论        {'通过' if reg['passed'] else '未通过'}")
    print(f"结果已写入      {os.path.relpath(OUT_JSON, ROOT)}")
    return 0


def _current_bom_footprint(bom_path: str, designator: str) -> str:
    from assertboard.evidence.xlsx_reader import read_xlsx_dicts

    for row in read_xlsx_dicts(bom_path):
        if _designator_in(row, designator):
            return str(row.get("Footprint", ""))
    raise RuntimeError(f"BOM 中找不到位号 {designator}")


def _current_bom_value(bom_path: str, designator: str) -> str:
    from assertboard.evidence.xlsx_reader import read_xlsx_dicts

    for row in read_xlsx_dicts(bom_path):
        if _designator_in(row, designator):
            return str(row.get("Value", ""))
    raise RuntimeError(f"BOM 中找不到位号 {designator}")


if __name__ == "__main__":
    sys.exit(main())
