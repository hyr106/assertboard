"""从注入实验结果生成「断言覆盖分析」文档。

为什么要有这个脚本
------------------
「N 种注入缺陷 100% 检出」这个数字本身说明不了断言集的质量：
如果所有缺陷都落在少数几类断言上，检出率再高也可能只是覆盖面很窄的巧合。
覆盖分析必须由脚本从 result.json + assertions.json 计算，不能手写数字。

用法（仓库根目录，现行复跑输出到 tmp/）：

    PYTHONPATH=src python tools/gen_case4_coverage.py --study-dir tmp/defect-injection-case4

docs/defect-injection-case4/ 是 F01–F26 时点的历史归档（26 种缺陷），而当前
cases/ldo-3v3-min/assertions.json 已扩到 54 条 / 27 类，直接用旧 result.json 重算会得到混合口径。
因此 --study-dir 指向 docs/defect-injection-case4（默认值）时脚本拒绝运行（rc=2）。
复跑时先用现行 `assertboard inject` 把缺陷注入结果输出到 tmp/defect-injection-case4/，再用 --study-dir 指向该目录。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _atomic_io import write_text_atomic  # noqa: E402

DEFAULT_STUDY = os.path.join("docs", "defect-injection-case4")

# 首轮实验（F01–F12）跑完后发现 26 类断言中有 9 类从未被触发，
# 因此补了第二批缺陷覆盖盲区；F26 补的是「网表损坏会让引擎崩溃」这一类缺口。
FIRST_BATCH = "F01–F12"
SECOND_BATCH = "F13–F26"
FIRST_ROUND_MISSING_KINDS = 9


def main() -> int:
    ap = argparse.ArgumentParser(description="生成断言覆盖分析文档")
    ap.add_argument("--case", default="ldo-3v3-min")
    ap.add_argument("--study-dir", default=DEFAULT_STUDY)
    args = ap.parse_args()

    case_dir = os.path.join(ROOT, "cases", args.case)
    study_dir = os.path.join(ROOT, args.study_dir)
    out = os.path.join(study_dir, "coverage.md")

    # 批次 CA：docs/defect-injection-case4/ 是 F01–F26 时点的历史归档，禁止被当前断言集混合口径覆盖
    if os.path.normcase(os.path.abspath(study_dir)) == os.path.normcase(
        os.path.abspath(os.path.join(ROOT, DEFAULT_STUDY))
    ):
        print(
            "错误: docs/defect-injection-case4/ 是 F01–F26 时点的历史归档，拒绝覆盖；"
            "当前 cases/ldo-3v3-min/assertions.json 已增至 54 条 / 27 类，从旧 result.json 重算会得到混合口径。\n"
            "现行复跑请先执行：\n"
            "  PYTHONPATH=src python -m assertboard inject cases/ldo-3v3-min \\\n"
            "      --json tmp/defect-injection-case4/result.json --md tmp/defect-injection-case4/report.md\n"
            "  PYTHONPATH=src python tools/gen_case4_coverage.py --study-dir tmp/defect-injection-case4",
            file=sys.stderr,
        )
        return 2

    def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        out: dict[str, object] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"JSON 存在重复字段: {k!r}")
            out[k] = v
        return out

    with io.open(os.path.join(case_dir, "assertions.json"), encoding="utf-8-sig") as f:
        adoc = json.load(f, object_pairs_hook=_unique_json_fields)
    with io.open(os.path.join(study_dir, "result.json"), encoding="utf-8-sig") as f:
        study = json.load(f, object_pairs_hook=_unique_json_fields)
    if not isinstance(adoc, dict) or not isinstance(adoc.get("assertions"), list):
        raise ValueError("assertions.json 缺少有效的 assertions 列表")
    if not isinstance(study, dict) or not isinstance(study.get("results"), list):
        raise ValueError("result.json 缺少有效的 results 列表")
    assertions = adoc["assertions"]

    kind_of = {a["id"]: a["kind"] for a in assertions}
    kinds: dict[str, list[str]] = {}
    for a in assertions:
        kinds.setdefault(a["kind"], []).append(a["id"])

    triggered_ids: set[str] = set()
    by_defect: dict[str, list[str]] = {}
    injected = 0
    for r in study["results"]:
        if r["layer"] == "control":
            continue
        injected += 1
        for aid in r["new_fail_ids"]:
            triggered_ids.add(aid)
            by_defect.setdefault(aid, []).append(r["defect_id"])

    triggered_items = triggered_ids & set(kind_of)
    triggered_kinds = {kind_of[a] for a in triggered_items}
    mech_kinds = set(kinds) - {"manual_confirm"}
    missing_kinds = sorted(mech_kinds - triggered_kinds)
    never_ids = sorted(a for a in kind_of if a not in triggered_ids)
    never_manual = [a for a in never_ids if kind_of[a] == "manual_confirm"]
    never_siblings = [
        a for a in never_ids if kind_of[a] != "manual_confirm" and a != "D1-8d"
    ]

    lines: list[str] = []
    lines.append(f"# {args.case} 断言覆盖分析（缺陷注入实验的配套分析）")
    lines.append("")
    lines.append("> 本文件由 `tools/gen_case4_coverage.py` 从")
    lines.append(f"> `{args.study_dir.replace(os.sep, '/')}/result.json` 与")
    lines.append(f"> `cases/{args.case}/assertions.json` 计算生成，数字未手工填写。")
    lines.append("> 复现口径见文末。")
    lines.append("")
    lines.append("## 为什么要做覆盖分析")
    lines.append("")
    lines.append(f"「{injected} 种注入缺陷全部检出」这个数字本身说明不了断言集的质量——")
    lines.append("如果所有缺陷都只落在少数几类断言上，检出率再高也可能是**覆盖面很窄的巧合**。")
    lines.append(
        f"首轮实验（{FIRST_BATCH}）跑完后本分析显示：{len(kinds)} 类断言中有 "
        f"**{FIRST_ROUND_MISSING_KINDS} 类从未被任何缺陷触发**，"
    )
    lines.append(f"因此补了第二批缺陷（{SECOND_BATCH}）专门覆盖这些盲区。本文件是补完之后的结果。")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 断言总数 | {len(assertions)} |")
    lines.append(f"| 断言类别数 | {len(kinds)} |")
    lines.append(f"| 注入缺陷数（不含对照组） | {injected} |")
    lines.append(f"| 被至少一种缺陷触发的**类别** | {len(triggered_kinds)} / {len(kinds)} |")
    lines.append(
        f"| 未被触发的类别 | {', '.join(missing_kinds) or '无'}"
        "（`manual_confirm` 按设计不可机械触发） |"
    )
    lines.append(f"| 被至少一种缺陷触发的**断言条目** | {len(triggered_items)} / {len(assertions)} |")
    lines.append(f"| 从未被触发的断言条目 | {len(never_ids)} |")
    lines.append("")
    lines.append("## 各类别的触发情况")
    lines.append("")
    lines.append("| 断言类别 | 触发 / 总数 | 未触发的条目 |")
    lines.append("|---|---|---|")
    for k in sorted(kinds):
        ids = kinds[k]
        hit = [i for i in ids if i in triggered_ids]
        miss = sorted(set(ids) - set(hit))
        lines.append(f"| `{k}` | {len(hit)} / {len(ids)} | {', '.join(miss) or '—'} |")
    lines.append("")
    lines.append("## 从未被任何注入缺陷触发的断言（逐条说明原因）")
    lines.append("")
    lines.append("| 断言 | 类别 | 说明 |")
    lines.append("|---|---|---|")
    for aid in never_ids:
        k = kind_of[aid]
        if k == "manual_confirm":
            why = "按设计不可机械判定（温升纹波 / ESR 稳定窗口 / LED 亮度需人工核算），注入无法触发"
        elif aid == "D1-8d":
            why = (
                "引擎建模边界：拓扑模型不把多引脚器件当可穿越边，"
                '`via=["U1"]` 只匹配到跨接多网络器件且无可穿越边 → 判 UNVERIFIABLE；'
                "该断言在任何注入下都不会变成 FAIL（已由测试固化）"
            )
        else:
            siblings = [i for i in kinds[k] if i in triggered_ids]
            why = f"同类别已有条目被触发（{', '.join(siblings)}），本条为同类兄弟条目，未单独构造缺陷"
        lines.append(f"| {aid} | `{k}` | {why} |")
    lines.append("")
    lines.append("## 每条被触发的断言由哪些缺陷触发")
    lines.append("")
    lines.append("| 断言 | 类别 | 触发它的缺陷 |")
    lines.append("|---|---|---|")
    for aid in sorted(triggered_items):
        lines.append(f"| {aid} | `{kind_of[aid]}` | {', '.join(sorted(set(by_defect.get(aid, []))))} |")
    lines.append("")
    lines.append("## 已知盲区与边界（如实记录）")
    lines.append("")
    lines.append("1. **D1-8d 无法被注入覆盖**：见上表说明。这是引擎的建模边界，不是板子缺陷。")
    lines.append(
        f"2. **条目级覆盖 {len(triggered_items)} / {len(assertions)}**："
        f"未触发的 {len(never_ids)} 条中，{len(never_siblings)} 条是同类别的兄弟条目"
        "（例如只对 R1 注入了值错误，未对 C1/C2 单独注入），"
        f"{len(never_manual)} 条是 `manual_confirm`，1 条是 D1-8d。"
        "**未为凑覆盖率而补缺陷**——每种缺陷都必须对应本板可能真实发生的错误。"
    )
    lines.append(
        "3. **网表损坏类缺陷已可检出**：F26（非 JSON 网表）此前会让引擎直接崩溃，"
        "只能记为「执行出错」而无法检出；现已容错，由生产文件断言 D1-10b 检出，"
        "依赖网表的断言降级为 ERROR（取证失败），不误报为板子缺陷。"
    )
    lines.append(
        "4. **空网表不再真空通过**：F19 把网表截断成空 JSON 后，`all_components_lcsc` "
        "曾因「核对 0 个器件」判 PASS；现改为 ERROR，"
        "由 `tests/test_robustness.py::TestEmptyNetlist` 锁住。"
    )
    lines.append("")
    lines.append("## 复现口径")
    lines.append("")
    lines.append("```bash")
    display_dir = args.study_dir.replace(os.sep, "/")
    lines.append(f"PYTHONPATH=src python -m assertboard inject cases/{args.case} \\")
    lines.append(
        f"    --json {display_dir}/result.json"
        f" --md {display_dir}/report.md"
    )
    lines.append(f"PYTHONPATH=src python tools/gen_case4_coverage.py --study-dir {display_dir}")
    lines.append("```")
    lines.append("")
    lines.append('计算方式：遍历 `result.json` 中所有 `layer != "control"` 的变体，')
    lines.append("取其 `new_fail_ids`（相对基线的新增 FAIL）并集，")
    lines.append("再与 `assertions.json` 的 `id → kind` 映射求交。")
    lines.append(
        "类别级覆盖由 `tests/test_case4_injection.py::test_every_mechanical_kind_is_exercised` "
        "固化为回归测试。"
    )
    lines.append("")

    write_text_atomic(out, "\n".join(lines))

    print("[已写入]", out)
    print(
        f"类别触发 {len(triggered_kinds)}/{len(kinds)}；"
        f"条目触发 {len(triggered_items)}/{len(assertions)}；"
        f"未触发类别 {missing_kinds}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
