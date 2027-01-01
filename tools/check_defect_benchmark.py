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
        "crystal-guard-min": [inject.CRYSTAL_GUARD_DEFECTS],
        "dfm-prod-min": [inject.DFM_DEFECTS],
        "diff-pair-min": [inject.DIFF_PAIR_DEFECTS],
        "eight-layer-hs": [inject.EIGHT_LAYER_DEFECTS],
        "hv-creepage-min": [inject.HV_CREEPAGE_DEFECTS],
        "i2c-pullup-min": [inject.I2C_DEFECTS],
        "i2c-address-shared": [inject.I2C_ADDRESS_DEFECTS],
        "ldo-3v3-min": [inject.LDO_DEFECTS, inject.LDO_DEFECTS_B2],
        "led-matrix-min": [inject.LED_MATRIX_DEFECTS],
        "mounting-holes-m3": [inject.MOUNTING_HOLES_DEFECTS],
        "power-snapshot-min": [inject.POWER_SNAPSHOT_DEFECTS],
        "qfn-fanout-min": [inject.QFN_FANOUT_DEFECTS],
        "schematic-blocks-min": [inject.SCHEMATIC_BLOCKS_DEFECTS],
        "six-layer-hs": [inject.SIX_LAYER_DEFECTS],
        "smt-fiducial-min": [inject.SMT_FIDUCIAL_DEFECTS],
        "upstream-rc-filter": [inject.UPSTREAM_RC_DEFECTS],
    }
    out: dict[str, int] = {}
    for case, groups in lists.items():
        defects = [d for g in groups for d in g]
        out[case] = sum(1 for d in defects if d.layer != "control")
    return out


def validate_benchmark_data(data: dict) -> list[str]:
    if not isinstance(data, dict):
        return ["归档顶层必须是 JSON 对象"]
    errors: list[str] = []
    s = data.get("summary")
    if not isinstance(s, dict):
        errors.append("summary 必须是对象")
        s = {}
    expected_totals = current_defect_totals()
    expected_total = sum(expected_totals.values())

    if data.get("benchmark_cases") != list(expected_totals):
        errors.append(f"归档案例列表与现行不一致: {data.get('benchmark_cases')}")
    if s.get("injected_defects") != expected_total:
        errors.append(f"归档注入数 {s.get('injected_defects')} ≠ 现行缺陷清单 {expected_total}")
    if expected_total < 100:
        errors.append(f"注入缺陷总数 {expected_total} < 100")
    if s.get("case_count") != len(expected_totals):
        errors.append(f"归档案例数 {s.get('case_count')} ≠ 现行案例数 {len(expected_totals)}")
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
    if s.get("control_false_alarms"):
        errors.append("summary.control_false_alarms 非空（存在对照组误报明细）")

    raw_summary_rows = data.get("cases_summary")
    if not isinstance(raw_summary_rows, list):
        errors.append("cases_summary 必须是数组")
        raw_summary_rows = []
    rows: dict[str, dict] = {}
    for idx, row in enumerate(raw_summary_rows):
        if not isinstance(row, dict) or not isinstance(row.get("case"), str):
            errors.append(f"cases_summary[{idx}] 缺少字符串 case")
            continue
        case = row["case"]
        if case in rows:
            errors.append(f"cases_summary 重复案例: {case}")
        rows[case] = row
    extra_summary = sorted(set(rows) - set(expected_totals))
    if extra_summary:
        errors.append(f"cases_summary 含现行之外案例: {extra_summary}")
    for case, n in expected_totals.items():
        row = rows.get(case)
        if not row:
            errors.append(f"缺少案例汇总行: {case}")
            continue
        if row.get("defects_total") != n or row.get("detected") != n:
            errors.append(
                f"{case}: {row.get('detected')}/{row.get('defects_total')} ≠ 现行 {n}"
            )
        if row.get("missed") or row.get("undetected") or row.get("false_alarm_in_control"):
            errors.append(f"{case}: missed/undetected/false_alarm 非空")

    raw_detail_rows = data.get("cases")
    if not isinstance(raw_detail_rows, list):
        errors.append("cases 必须是数组")
        raw_detail_rows = []
    detail_rows: dict[str, dict] = {}
    for idx, row in enumerate(raw_detail_rows):
        if not isinstance(row, dict) or not isinstance(row.get("case"), str):
            errors.append(f"cases[{idx}] 缺少字符串 case")
            continue
        case = row["case"]
        if case in detail_rows:
            errors.append(f"cases 重复案例明细: {case}")
        detail_rows[case] = row
    missing_detail = sorted(set(expected_totals) - set(detail_rows))
    if missing_detail:
        errors.append(f"缺少案例明细行: {missing_detail}")
    extra_detail = sorted(set(detail_rows) - set(expected_totals))
    if extra_detail:
        errors.append(f"案例明细含现行之外案例: {extra_detail}")
    for case, row in detail_rows.items():
        if case not in expected_totals:
            continue
        results = row.get("results")
        if not isinstance(results, list):
            errors.append(f"{case}: results 必须是数组")
            continue
        expected_rows = expected_totals[case] + 1  # 含对照组
        if len(results) != expected_rows:
            errors.append(
                f"{case}: results 行数 {len(results)} ≠ 现行 {expected_rows}（含对照）"
            )
        if any(not isinstance(item, dict) for item in results):
            errors.append(f"{case}: results 存在非对象条目")
    return errors


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def main() -> int:
    path = os.path.join(REPO, "docs", "defect-injection-unified", "summary.json")
    if not os.path.isfile(path):
        print("DEFECT_BENCHMARK_GUARD: FAIL — 缺少 docs/defect-injection-unified/summary.json")
        return 1
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        print(f"DEFECT_BENCHMARK_GUARD: FAIL — 归档不可读或不是合法 JSON: {type(exc).__name__}: {exc}")
        return 1
    if not isinstance(data, dict):
        print("DEFECT_BENCHMARK_GUARD: FAIL — 归档顶层必须是 JSON 对象")
        return 1
    errors = validate_benchmark_data(data)
    s = data.get("summary", {})
    expected_total = sum(current_defect_totals().values())

    if errors:
        for e in errors:
            print(f"  - {e}")
        print("DEFECT_BENCHMARK_GUARD: FAIL")
        return 1
    print(
        f"DEFECT_BENCHMARK_GUARD: PASS (cases={len(current_defect_totals())}, injected={expected_total}, "
        f"detected={s['detected']}, expected={s['expected_hits']}/{s['expected_checks']}, "
        f"unv=0, false_alarm_cases=0)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
