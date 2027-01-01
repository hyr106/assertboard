#!/usr/bin/env python
"""构建 144 类断言的盲审覆盖矩阵（kind × 真实复核员）。

口径
----
- 只看 `docs/crosscheck-runs/**/*.record.json` 中 `blind=true`、调用成功且
  verdict 为 PASS / FAIL / UNVERIFIABLE 的真实模型调用（夹具与失败调用不计）。
- 每个 kind 统计去重后的复核员（`厂商/模型`）。
- 状态：
    covered        >= min-reviewers（默认 3）个复核员
    partial        1..min-reviewers-1 个复核员
    missing        0 个复核员，但该 kind 至少出现在一个可盲审案例的断言集中
    no_local_case  0 个复核员，且没有任何可盲审案例包含该 kind（只出现在单测或
                   缺少本地工程事实、无法构造盲审摘要的案例中）

用法：
    python tools/build_crosscheck_coverage.py          # 重建台账
    python tools/build_crosscheck_coverage.py --check  # CI 门禁：台账不过期且无缺口
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from assertboard.crosscheck import CrosscheckError, build_blind_digest  # noqa: E402
from assertboard.evaluators import available_kinds  # noqa: E402

DEFAULT_OUT = ROOT / "docs" / "crosscheck-coverage"
DEFAULT_MIN = 3
VALID_VERDICTS = {"PASS", "FAIL", "UNVERIFIABLE"}


def _write_text_atomic(path: Path, text: str) -> None:
    """原子写入文档/台账文件：失败时保留旧文件并清理临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_name, existing_mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _load_json(path: Path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=_unique_json_fields)


def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def _is_countable_call(call: object) -> bool:
    """仅把字段类型严格合法的成功盲审调用计入覆盖矩阵。"""
    if not isinstance(call, dict):
        return False
    aid = call.get("assertion_id")
    reviewer = call.get("reviewer")
    if not isinstance(aid, str) or not aid.strip():
        return False
    if not isinstance(reviewer, str) or not reviewer.strip():
        return False
    if call.get("ok") is not True:
        return False
    if call.get("error") or call.get("skipped_reason") or call.get("quota_exhausted"):
        return False
    return call.get("verdict") in VALID_VERDICTS


def collect() -> dict:
    kinds = sorted(available_kinds())
    kind_set = set(kinds)

    # 1) 案例断言：kind -> 案例，以及该案例是否具备本地工程事实可盲审
    case_meta: dict[str, dict] = {}
    kind_to_cases: dict[str, set[str]] = {k: set() for k in kinds}
    kind_to_assertions: dict[str, int] = {k: 0 for k in kinds}
    for ap in sorted(glob.glob(str(ROOT / "cases" / "*" / "assertions.json"))):
        case_dir = Path(ap).parent
        case = case_dir.name
        try:
            data = _load_json(Path(ap))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            continue
        if not isinstance(data, dict):
            continue
        case_meta[case] = data
        raw_assertions = data.get("assertions")
        if not isinstance(raw_assertions, list):
            continue
        for a in raw_assertions:
            if not isinstance(a, dict):
                continue
            k = a.get("kind")
            if isinstance(k, str) and k in kind_set:
                kind_to_cases[k].add(case)
                kind_to_assertions[k] += 1

    blind_capable: set[str] = set()
    blind_digest_chars: dict[str, int] = {}
    for case in sorted(case_meta):
        try:
            digest = build_blind_digest(str(ROOT / "cases" / case), case_meta[case].get("project"))
        except CrosscheckError:
            continue
        blind_capable.add(case)
        blind_digest_chars[case] = len(digest)

    # 2) 扫描真实盲审记录
    kind_reviewers: dict[str, set[str]] = {k: set() for k in kinds}
    kind_records: dict[str, set[str]] = {k: set() for k in kinds}
    scanned_records = 0
    used_records: set[str] = set()
    for rp in sorted(glob.glob(str(ROOT / "docs" / "crosscheck-runs" / "**" / "*.record.json"), recursive=True)):
        path = Path(rp)
        try:
            rec = _load_json(path)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            continue
        scanned_records += 1
        if not isinstance(rec, dict):
            continue
        if rec.get("mode") != "live" or rec.get("blind") is not True:
            continue
        case = rec.get("case", "")
        if not isinstance(case, str) or case not in case_meta:
            continue
        raw_case_assertions = case_meta[case].get("assertions")
        if not isinstance(raw_case_assertions, list):
            raw_case_assertions = []
        id_to_kind = {
            a.get("id"): a.get("kind")
            for a in raw_case_assertions
            if isinstance(a, dict) and isinstance(a.get("id"), str) and isinstance(a.get("kind"), str) and a.get("kind") in kind_set
        }
        rel = _rel(path)
        raw_calls = rec.get("calls", [])
        if not isinstance(raw_calls, list):
            continue
        for call in raw_calls:
            if not _is_countable_call(call):
                continue
            k = id_to_kind.get(call["assertion_id"])
            reviewer = call["reviewer"]
            if k:
                kind_reviewers[k].add(reviewer)
                kind_records[k].add(rel)
                used_records.add(rel)

    rows = []
    for k in kinds:
        reviewers = sorted(kind_reviewers[k])
        local_cases = sorted(c for c in kind_to_cases[k] if c in blind_capable)
        if len(reviewers) >= DEFAULT_MIN:
            status = "covered"
        elif reviewers:
            status = "partial"
        elif local_cases:
            status = "missing"
        else:
            status = "no_local_case"
        rows.append({
            "kind": k,
            "status": status,
            "reviewer_count": len(reviewers),
            "reviewers": reviewers,
            "vendor_count": len({r.split("/", 1)[0] for r in reviewers}),
            "case_count": len(kind_to_cases[k]),
            "assertion_count": kind_to_assertions[k],
            "local_cases": local_cases,
            "no_local_fact_cases": sorted(c for c in kind_to_cases[k] if c not in blind_capable),
            "records": sorted(kind_records[k]),
        })

    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("covered", "partial", "missing", "no_local_case")}
    return {
        "schema": 1,
        "min_reviewers": DEFAULT_MIN,
        "total_kinds": len(kinds),
        "blind_capable_cases": {
            c: blind_digest_chars[c] for c in sorted(blind_capable)
        },
        "non_blind_cases": sorted(set(case_meta) - blind_capable),
        "scanned_records": scanned_records,
        "records_with_blind_calls": len(used_records),
        "counts": counts,
        "actionable_kinds": counts["covered"] + counts["partial"] + counts["missing"],
        "kinds": rows,
    }


def render_markdown(summary: dict) -> str:
    c = summary["counts"]
    lines = [
        "# AssertBoard 盲审覆盖矩阵（kind × 真实复核员）",
        "",
        "> 本文件由 `python tools/build_crosscheck_coverage.py` 自动生成；CI 运行 "
        "`--check` 校验台账与仓库记录一致，且不存在 `partial` / `missing`。",
        "",
        "## 口径",
        "",
        "- **covered**：该断言种类至少有 "
        f"{summary['min_reviewers']} 个不同的真实复核员在 `--blind` 模式下给出合法结论"
        "（`PASS` / `FAIL` / `UNVERIFIABLE`）。",
        "- **partial**：不足 "
        f"{summary['min_reviewers']} 个复核员（CI 不允许）。",
        "- **missing**：该种类存在于可盲审案例的断言集，但尚无任何真实盲审记录（CI 不允许）。",
        "- **no_local_case**：该种类只出现在单测，或只出现在缺少本地工程事实、无法构造盲审摘要的案例中；"
        "不是“判定通过”，而是**当前无法进行真实模型盲审**，如实列为缺口。",
        "",
        "## 汇总",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 断言种类总数 | {summary['total_kinds']} |",
        f"| 可盲审案例 | {len(summary['blind_capable_cases'])} 个（{', '.join('`' + k + '`' for k in summary['blind_capable_cases'])}） |",
        f"| 盲审记录文件（扫描 / 含有效盲审调用） | {summary['scanned_records']} / {summary['records_with_blind_calls']} |",
        f"| covered（≥{summary['min_reviewers']} 家） | {c['covered']} |",
        f"| partial | {c['partial']} |",
        f"| missing | {c['missing']} |",
        f"| no_local_case（无法盲审的缺口） | {c['no_local_case']} |",
        "",
    ]
    if c["partial"] or c["missing"]:
        lines += ["## 待补缺口（actionable）", "", "| kind | 状态 | 已有复核员 | 可盲审案例 |", "|---|---|---|---|"]
        for r in summary["kinds"]:
            if r["status"] in ("partial", "missing"):
                lines.append(
                    f"| `{r['kind']}` | {r['status']} | {r['reviewer_count']} | "
                    f"{', '.join(r['local_cases']) or '—'} |"
                )
        lines.append("")
    lines += [
        "## covered 明细",
        "",
        "| kind | 复核员数 | 厂商数 | 复核员 | 可盲审案例 |",
        "|---|---|---|---|---|",
    ]
    for r in summary["kinds"]:
        if r["status"] != "covered":
            continue
        lines.append(
            f"| `{r['kind']}` | {r['reviewer_count']} | {r['vendor_count']} | "
            f"{', '.join(r['reviewers'])} | {', '.join(r['local_cases'])} |"
        )
    lines += ["", "## 无本地工程事实、无法盲审的 kind", ""]
    no_case = [r for r in summary["kinds"] if r["status"] == "no_local_case"]
    if no_case:
        lines += ["| kind | 出现案例（无本地工程事实） |", "|---|---|"]
        for r in no_case:
            cases = r["no_local_fact_cases"] or r["local_cases"]
            lines.append(f"| `{r['kind']}` | {', '.join(cases) if cases else '仅单测（未进入任何案例）'} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="构建/校验 144 类断言盲审覆盖矩阵")
    ap.add_argument("--check", action="store_true", help="只校验台账是否最新且无缺口，不写文件")
    ap.add_argument("--outdir", default=str(DEFAULT_OUT), help="台账输出目录")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    summary = collect()
    md = render_markdown(summary)
    summary_path = outdir / "summary.json"
    md_path = outdir / "README.md"

    if args.check:
        errors = []
        if not summary_path.exists():
            errors.append("缺少 docs/crosscheck-coverage/summary.json（请运行 python tools/build_crosscheck_coverage.py）")
        else:
            try:
                committed = _load_json(summary_path)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
                errors.append(f"summary.json 不可读或不是合法 JSON: {e}")
                committed = None
            if committed != summary:
                errors.append("summary.json 已过期（请运行 python tools/build_crosscheck_coverage.py 重建）")
        if not md_path.exists():
            errors.append("缺少 docs/crosscheck-coverage/README.md")
        elif md_path.read_text(encoding="utf-8") != md:
            errors.append("README.md 已过期（请运行 python tools/build_crosscheck_coverage.py 重建）")
        actionable = [r for r in summary["kinds"] if r["status"] in ("partial", "missing")]
        if actionable:
            errors.append(
                "存在未达到 "
                f"{summary['min_reviewers']} 家盲审的可盲审 kind："
                + ", ".join(f"{r['kind']}({r['status']},{r['reviewer_count']})" for r in actionable[:20])
            )
        if errors:
            for e in errors:
                print(f"ERROR: {e}")
            print("CROSSCHECK_COVERAGE_GUARD: FAIL")
            return 1
        print(
            "CROSSCHECK_COVERAGE_GUARD: PASS "
            f"(covered={summary['counts']['covered']}/{summary['total_kinds']}, "
            f"no_local_case={summary['counts']['no_local_case']}, "
            f"actionable={summary['actionable_kinds']})"
        )
        return 0

    outdir.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(summary_path, json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    _write_text_atomic(md_path, md)
    print(
        f"盲审覆盖矩阵已写入: {summary_path} 与 {md_path} "
        f"(covered={summary['counts']['covered']}, partial={summary['counts']['partial']}, "
        f"missing={summary['counts']['missing']}, no_local_case={summary['counts']['no_local_case']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())