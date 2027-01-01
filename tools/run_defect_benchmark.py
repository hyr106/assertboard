#!/usr/bin/env python
"""统一缺陷注入基准：跨 7 个案例汇总 100+ 注入缺陷的检出率 / 命中率 / 对照组误报。

产出：
  docs/defect-injection-unified/summary.json
  docs/defect-injection-unified/README.md

每个缺陷变体都由 `assertboard.inject.run_study` 真实派生工程文件并跑完整引擎，
不是纸面统计。重新生成：
  python tools/run_defect_benchmark.py
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from assertboard.cli import _write_text_atomic  # noqa: E402
from assertboard.inject import run_study  # noqa: E402

try:
    from check_defect_benchmark import current_defect_totals
except ImportError:  # pragma: no cover - 以包路径导入时回退
    from tools.check_defect_benchmark import current_defect_totals

BENCHMARK_CASES = list(current_defect_totals())
DEFAULT_OUT = ROOT / "docs" / "defect-injection-unified"


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _assertion_kinds(case_dir: Path) -> dict[str, str]:
    data = json.loads(
        (case_dir / "assertions.json").read_text(encoding="utf-8-sig"),
        object_pairs_hook=_unique_json_fields,
    )
    return {
        a["id"]: a["kind"]
        for a in data.get("assertions", [])
        if isinstance(a, dict) and a.get("id") and a.get("kind")
    }


def build_summary() -> dict:
    cases_out: list[dict] = []
    kinds: dict[str, dict] = {}
    all_results: list[dict] = []

    for case in BENCHMARK_CASES:
        case_dir = ROOT / "cases" / case
        kinds_map = _assertion_kinds(case_dir)
        with tempfile.TemporaryDirectory(prefix=f"ab-bench-{case}-") as td:
            study = run_study(str(case_dir), td)
        results = study["results"]
        s = study["summary"]
        per_defect = []
        for r in results:
            expected = r.get("expected") or []
            expected_kinds = sorted({kinds_map.get(aid, "?") for aid in expected})
            unv = r.get("unverifiable_expected") or {}
            rec = {
                "case": case,
                "defect_id": r["defect_id"],
                "name": r["name"],
                "layer": r["layer"],
                "expected": expected,
                "expected_kinds": expected_kinds,
                "hit": r.get("hit", []),
                "missed": r.get("missed", []),
                "new_fail_ids": r.get("new_fail_ids", []),
                "collateral": r.get("collateral", []),
                "detected": r.get("detected", False),
                "unverifiable_expected": unv,
                "error": r.get("error", ""),
            }
            per_defect.append(rec)
            all_results.append(rec)
            if r["layer"] == "control":
                continue
            for aid in expected:
                kind = kinds_map.get(aid, "?")
                entry = kinds.setdefault(kind, {
                    "kind": kind,
                    "expected_checks": 0,
                    "hit": 0,
                    "missed_checks": [],
                    "unverifiable_checks": [],
                    "defects": [],
                })
                if r["defect_id"] not in entry["defects"]:
                    entry["defects"].append(r["defect_id"])
                entry["expected_checks"] += 1
                if aid in r.get("hit", []):
                    entry["hit"] += 1
                else:
                    entry["missed_checks"].append({"case": case, "defect_id": r["defect_id"], "assertion_id": aid})
                    if aid in unv:
                        entry["unverifiable_checks"].append({
                            "case": case,
                            "defect_id": r["defect_id"],
                            "assertion_id": aid,
                            "reason": unv[aid],
                        })
        cases_out.append({
            "case": case,
            "defects_total": s["injected"],
            "detected": s["detected"],
            "detection_rate": s["detection_rate"],
            "expected_hit_defects": s["expected_hit"],
            "missed": s["missed"],
            "undetected": s["undetected"],
            "false_alarm_in_control": s.get("false_alarm_in_control"),
            "control_defect_id": next((r["defect_id"] for r in results if r["layer"] == "control"), None),
            "results": per_defect,
        })

    real = [r for r in all_results if r["layer"] != "control"]
    kind_rows = []
    for kind in sorted(kinds):
        e = kinds[kind]
        e["hit_rate"] = round(e["hit"] / e["expected_checks"], 4) if e["expected_checks"] else 0.0
        kind_rows.append(e)

    missed_defects = []
    for c in cases_out:
        for did in c["missed"]:
            missed_defects.append({"case": c["case"], "defect_id": did})
    false_alarms = [{"case": c["case"], "new_fail_ids": c["false_alarm_in_control"]} for c in cases_out if c["false_alarm_in_control"]]

    return {
        "schema": 1,
        "benchmark_cases": BENCHMARK_CASES,
        "summary": {
            "case_count": len(cases_out),
            "variants_total": len(all_results),
            "injected_defects": len(real),
            "detected": sum(1 for r in real if r["detected"]),
            "detection_rate": round(sum(1 for r in real if r["detected"]) / len(real), 4) if real else 0.0,
            "expected_checks": sum(k["expected_checks"] for k in kind_rows),
            "expected_hits": sum(k["hit"] for k in kind_rows),
            "expected_hit_rate": (
                round(sum(k["hit"] for k in kind_rows) / sum(k["expected_checks"] for k in kind_rows), 4)
                if kind_rows and sum(k["expected_checks"] for k in kind_rows) else 0.0
            ),
            "unverifiable_expected_checks": sum(len(k["unverifiable_checks"]) for k in kind_rows),
            "missed_defects": missed_defects,
            "control_false_alarms": false_alarms,
            "cases_with_control_false_alarm": len(false_alarms),
        },
        "cases_summary": [
            {k: v for k, v in c.items() if k != "results"} for c in cases_out
        ],
        "cases": cases_out,
        "kinds": kind_rows,
    }


def render_markdown(summary: dict) -> str:
    s = summary["summary"]
    lines = [
        f"# 统一缺陷注入基准（{s['case_count']} 案例 / 100+ 缺陷）",
        "",
        "> 本文件由 `python tools/run_defect_benchmark.py` 自动生成。所有变体均复制真实案例工程文件、",
        "> 用脚本精确改写导出文件或 PCB 文件后跑完整断言引擎；原始案例目录只读。",
        "",
        "## 总览",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 覆盖案例 | {s['case_count']} 个（{', '.join('`' + c + '`' for c in summary['benchmark_cases'])}） |",
        f"| 注入缺陷（非对照） | {s['injected_defects']} |",
        f"| 检出缺陷 | {s['detected']} |",
        f"| 缺陷检出率 | {s['detection_rate'] * 100:.1f}% |",
        f"| 预期断言检查 / 命中 | {s['expected_checks']} / {s['expected_hits']}（{s['expected_hit_rate'] * 100:.1f}%） |",
        f"| 预期断言 UNVERIFIABLE 次数 | {s['unverifiable_expected_checks']} |",
        f"| 对照组误报案例数 | {s['cases_with_control_false_alarm']} |",
        f"| 预期断言未命中缺陷 | {', '.join(m['case'] + ':' + m['defect_id'] for m in s['missed_defects']) or '无'} |",
        "",
        "## 分案例结果",
        "",
        "| 案例 | 注入缺陷 | 检出 | 检出率 | 预期断言命中（缺陷数） | 未命中预期断言 | 完全未检出 | 对照组新 FAIL |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in summary["cases_summary"]:
        fa = c.get("false_alarm_in_control")
        lines.append(
            f"| `{c['case']}` | {c['defects_total']} | {c['detected']} | {c['detection_rate'] * 100:.1f}% | "
            f"{c['expected_hit_defects']}/{c['defects_total']} | {', '.join(c['missed']) or '无'} | "
            f"{', '.join(c['undetected']) or '无'} | {', '.join(fa) if fa else '无（零误报）'} |"
        )
    lines += [
        "",
        "## 按断言 kind 汇总（检出率 / UNVERIFIABLE 原因）",
        "",
        "| kind | 覆盖缺陷数 | 预期检查 | 命中 | 命中率 | UNVERIFIABLE（缺陷:原因） | 未命中 |",
        "|---|---|---|---|---|---|---|",
    ]
    for k in summary["kinds"]:
        unv = "<br>".join(
            f"{u['case']}:{u['defect_id']}:{u['reason'][:80]}" for u in k["unverifiable_checks"]
        )
        missed = ", ".join(f"{m['case']}:{m['defect_id']}:{m['assertion_id']}" for m in k["missed_checks"])
        lines.append(
            f"| `{k['kind']}` | {len(k['defects'])} | {k['expected_checks']} | {k['hit']} | "
            f"{k['hit_rate'] * 100:.1f}% | {unv or '无'} | {missed or '无'} |"
        )
    lines += ["", "## 全部变体明细", "", "| 案例 | 缺陷 | 名称 | 层 | 是否检出 | 命中预期 | 未命中预期 | 新 FAIL 数 |", "|---|---|---|---|---|---|---|---|"]
    for c in summary["cases"]:
        for r in c["results"]:
            if r["layer"] == "control":
                continue
            lines.append(
                f"| `{c['case']}` | {r['defect_id']} | {r['name']} | {r['layer']} | "
                f"{'是' if r['detected'] else '否'} | {', '.join(r['hit']) or '—'} | "
                f"{', '.join(r['missed']) or '—'} | {len(r['new_fail_ids'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def _guard_outdir(raw_outdir: str | Path) -> Path:
    """在跑昂贵缺陷注入前校验输出目录：禁止覆盖兄弟门禁归档或写入 cases/ 内。"""
    outdir = Path(raw_outdir).resolve()
    protected_dirs = {
        (ROOT / "docs" / "crosscheck-coverage").resolve(): "盲审覆盖矩阵台账",
        (ROOT / "docs" / "crosscheck-expansion").resolve(): "盲审扩面候选归档",
    }
    if outdir in protected_dirs:
        raise ValueError(
            f"--outdir 不得指向{protected_dirs[outdir]}目录（会覆盖其 summary.json/README.md）: {outdir}"
        )
    cases_root = (ROOT / "cases").resolve()
    try:
        outdir.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"--outdir 不得写入 cases/ 目录内: {outdir}")
    if outdir.exists() and not outdir.is_dir():
        raise ValueError(f"--outdir 已存在且不是目录: {outdir}")
    return outdir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="运行统一缺陷注入基准并写归档")
    ap.add_argument("--outdir", default=str(DEFAULT_OUT))
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)
    try:
        outdir = _guard_outdir(args.outdir)
    except (ValueError, OSError) as exc:
        print(f"错误: 输出目录校验失败: {exc}", file=sys.stderr)
        return 2
    summary = build_summary()
    try:
        outdir.mkdir(parents=True, exist_ok=True)
        _write_text_atomic(
            str(outdir / "summary.json"),
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        )
        if not args.json_only:
            _write_text_atomic(str(outdir / "README.md"), render_markdown(summary))
    except (ValueError, OSError) as exc:
        print(f"错误: 基准归档写入失败: {exc}", file=sys.stderr)
        return 2
    s = summary["summary"]
    print(
        f"统一缺陷基准已写入 {outdir}: cases={s['case_count']} injected={s['injected_defects']} "
        f"detected={s['detected']} rate={s['detection_rate']:.3f} "
        f"expected={s['expected_hits']}/{s['expected_checks']} "
        f"unv={s['unverifiable_expected_checks']} false_alarm_cases={s['cases_with_control_false_alarm']}"
    )
    print("missed:", s["missed_defects"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())