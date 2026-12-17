"""统一缺陷注入基准归档守护：台账存在、与现行缺陷清单一致、零漏检/零误报。

只读，不重跑实验（CI 用）。完整复跑：`python tools/run_defect_benchmark.py`。
"""

from __future__ import annotations

import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

import assertboard.inject as inject  # noqa: E402


def current_defect_totals() -> dict[str, int]:
    lists = {
        "breath-led": [inject.DEFECTS],
        "dfm-prod-min": [inject.DFM_DEFECTS],
        "eight-layer-hs": [inject.EIGHT_LAYER_DEFECTS],
        "i2c-pullup-min": [inject.I2C_DEFECTS],
        "i2c-address-shared": [inject.I2C_ADDRESS_DEFECTS],
        "ldo-3v3-min": [inject.LDO_DEFECTS, inject.LDO_DEFECTS_B2],
        "six-layer-hs": [inject.SIX_LAYER_DEFECTS],
    }
    out: dict[str, int] = {}
    for case, groups in lists.items():
        defects = [d for g in groups for d in g]
        out[case] = sum(1 for d in defects if d.layer != "control")
    return out


def main() -> int:
    path = os.path.join(REPO, "docs", "defect-injection-unified", "summary.json")
    errors: list[str] = []
    if not os.path.isfile(path):
        print("DEFECT_BENCHMARK_GUARD: FAIL — 缺少 docs/defect-injection-unified/summary.json")
        return 1
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    s = data.get("summary", {})
    expected_totals = current_defect_totals()
    expected_total = sum(expected_totals.values())

    if data.get("benchmark_cases") != list(expected_totals):
        errors.append(f"归档案例列表与现行不一致: {data.get('benchmark_cases')}")
    if s.get("injected_defects") != expected_total:
        errors.append(f"归档注入数 {s.get('injected_defects')} ≠ 现行缺陷清单 {expected_total}")
    if expected_total < 100:
        errors.append(f"注入缺陷总数 {expected_total} < 100")
    if s.get("detected") != s.get("injected_defects"):
        errors.append(f"检出数 {s.get('detected')} ≠ 注入数 {s.get('injected_defects')}")
    if s.get("expected_hits") != s.get("expected_checks"):
        errors.append(f"预期断言命中 {s.get('expected_hits')}/{s.get('expected_checks')} 未满")
    if s.get("unverifiable_expected_checks"):
        errors.append(f"预期断言出现 {s.get('unverifiable_expected_checks')} 次 UNVERIFIABLE")
    if s.get("missed_defects"):
        errors.append(f"预期断言未命中: {s.get('missed_defects')}")
    if s.get("cases_with_control_false_alarm"):
        errors.append(f"对照组误报案例数 {s.get('cases_with_control_false_alarm')}")

    rows = {r["case"]: r for r in data.get("cases_summary", [])}
    for case, n in expected_totals.items():
        row = rows.get(case)
        if not row:
            errors.append(f"缺少案例汇总行: {case}")
            continue
        if row["defects_total"] != n or row["detected"] != n:
            errors.append(f"{case}: {row['detected']}/{row['defects_total']} ≠ 现行 {n}")
        if row.get("missed") or row.get("undetected") or row.get("false_alarm_in_control"):
            errors.append(f"{case}: missed/undetected/false_alarm 非空")
    detail_rows = {r["case"]: r for r in data.get("cases", [])}
    for case, row in detail_rows.items():
        expected_rows = expected_totals.get(case, 0) + 1  # 含对照组
        if len(row.get("results", [])) != expected_rows:
            errors.append(f"{case}: results 行数 {len(row.get('results', []))} ≠ 现行 {expected_rows}（含对照）")

    if errors:
        for e in errors:
            print(f"  - {e}")
        print("DEFECT_BENCHMARK_GUARD: FAIL")
        return 1
    print(
        f"DEFECT_BENCHMARK_GUARD: PASS (cases={len(expected_totals)}, injected={expected_total}, "
        f"detected={s['detected']}, expected={s['expected_hits']}/{s['expected_checks']}, "
        f"unv=0, false_alarm_cases=0)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())