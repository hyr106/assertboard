#!/usr/bin/env python3
"""阶段 4 离线/受控执行器：49 类补满 5 厂商 + 16 厂商同版本×同样例兼容性验证。

设计原则
--------
1. **默认 `--dry-run`**：不显式传 `--execute` 时绝不发起任何网络或模型调用；
2. **日期硬门禁**：`--execute` 在 `2027-02-01` 之前默认拒绝（需显式 `--allow-early` 才放行）；
3. **双预算与断点续跑**：`--budget-cap` 在发请求前封顶（0 表示按计划最坏上限）；
   `--resume` 跳过已完整归档的 `.record.json`，并在存在半成品 study JSON 时透传续跑；
4. **零密钥泄露**：`--auto-configured` 仅检查环境变量是否非空（`ollama` 免 Key），
   绝不在控制台、JSON 或 Markdown 中打印任何密钥内容；
5. **同版本 × 同样例审计**：`--mode verify-compat` 校验 `mode=live`、`blind=true`、
   `case`、`reviewed_ids`、`assertions_sha256`、`digest_sha256` 一致性与零配额/跳过/失败，
   严格按赛事专家评审规则**每家厂商去重只计 1 次**。

用法示例：
  python tools/run_stage4_compat.py --mode topup --dry-run
  python tools/run_stage4_compat.py --mode compat --providers ollama,deepseek --dry-run
  python tools/run_stage4_compat.py --mode verify-compat --records-dir docs/crosscheck-runs/compat-2027-02
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Mapping

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
TOOLS = REPO / "tools"
for _p in (str(SRC), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import plan_stage4_compat as planner  # noqa: E402
from _atomic_io import write_json_atomic, write_text_atomic  # noqa: E402
from assertboard.cli import study_to_record  # noqa: E402
from assertboard.crosscheck import VALID_VERDICTS, canonical_reviewer_name, run_crosscheck  # noqa: E402
from assertboard.llm.provider import PROVIDERS  # noqa: E402

STAGE4_START_DATE = dt.date(2027, 2, 1)
DEFAULT_CONTROL_REVIEWER = "deepseek/deepseek-chat"
DEFAULT_TOPUP_OUT = REPO / "tmp" / "stage4-topup"
DEFAULT_COMPAT_OUT = REPO / "tmp" / "stage4-compat"

RunnerFn = Callable[[dict[str, Any]], dict[str, Any]]


def _guard_out_dir(raw_dir: str | Path, repo_root: Path = REPO) -> Path:
    out_dir = Path(raw_dir).resolve()
    cases_root = (repo_root / "cases").resolve()
    try:
        out_dir.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"--out-dir 不得位于 cases/ 目录内: {out_dir}")
    protected = {
        (repo_root / "docs" / "crosscheck-coverage").resolve(): "盲审覆盖矩阵台账",
        (repo_root / "docs" / "crosscheck-expansion").resolve(): "盲审扩面候选归档",
        (repo_root / "docs" / "defect-injection-unified").resolve(): "统一缺陷注入基准归档",
    }
    if out_dir in protected:
        raise ValueError(f"--out-dir 不得指向受保护的{protected[out_dir]}目录: {out_dir}")
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"--out-dir 已存在且不是目录: {out_dir}")
    return out_dir


def _guard_summary_path(raw_path: str | Path, repo_root: Path = REPO) -> Path:
    target = Path(raw_path).resolve()
    cases_root = (repo_root / "cases").resolve()
    try:
        target.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"汇总输出不得位于 cases/ 目录内: {target}")
    if target.exists() and target.is_dir():
        raise ValueError(f"汇总输出路径是已存在目录: {target}")
    return target


def detect_configured_providers(environ: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """探测已配置环境变量（或免 Key 本地 ollama）的已注册厂商，绝不返回密钥值。"""
    env = os.environ if environ is None else environ
    found: list[dict[str, Any]] = []
    for name in sorted(PROVIDERS):
        spec = PROVIDERS[name]
        if not spec.requires_api_key:
            found.append({
                "provider": name,
                "default_model": spec.default_model,
                "key_env": spec.key_env or "（无需 Key）",
                "configured": True,
                "reason": "local_no_key_required",
            })
        elif spec.key_env and str(env.get(spec.key_env) or "").strip():
            found.append({
                "provider": name,
                "default_model": spec.default_model,
                "key_env": spec.key_env,
                "configured": True,
                "reason": "env_key_present",
            })
    return found


def _parse_providers(raw: str | None, auto_configured: bool, environ: Mapping[str, str] | None = None) -> list[str]:
    selected: list[str] = []
    if auto_configured:
        for item in detect_configured_providers(environ):
            selected.append(item["provider"])
    if raw:
        for tok in raw.split(","):
            name = tok.strip().lower()
            if not name:
                continue
            if name not in PROVIDERS:
                known = ", ".join(sorted(PROVIDERS))
                raise ValueError(f"未知厂商 '{name}'；可选: {known}")
            selected.append(name)
    deduped: list[str] = []
    for name in selected:
        if name not in deduped:
            deduped.append(name)
    if not deduped:
        raise ValueError("未指定任何厂商：请传 --providers a,b 或 --auto-configured")
    return deduped


def _check_date_guard(execute: bool, allow_early: bool, today_fn: Callable[[], dt.date]) -> None:
    if not execute or allow_early:
        return
    today = today_fn()
    if today < STAGE4_START_DATE:
        raise ValueError(
            f"日期硬门禁拒绝执行：当前日期 {today.isoformat()} 早于阶段 4 启动日 "
            f"{STAGE4_START_DATE.isoformat()}（如需提前经人工确认执行，请显式传入 --allow-early）"
        )


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _is_record_complete_for(record_path: Path, reviewer: str, expected_ids: list[str], expected_case: str) -> bool:
    if not record_path.is_file():
        return False
    try:
        data = json.loads(record_path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return False
    if not isinstance(data, dict):
        return False
    if data.get("mode") != "live" or data.get("blind") is not True:
        return False
    if data.get("case") != expected_case:
        return False
    if data.get("reviewed_ids") != expected_ids:
        return False
    calls = data.get("calls")
    if not isinstance(calls, list):
        return False
    canon = _safe_canon(reviewer)
    seen: set[str] = set()
    for c in calls:
        if not isinstance(c, dict):
            continue
        if _safe_canon(str(c.get("reviewer") or "")) != canon:
            continue
        if (
            c.get("ok") is True
            and not c.get("error")
            and not c.get("skipped_reason")
            and not c.get("quota_exhausted")
            and c.get("verdict") in VALID_VERDICTS
        ):
            seen.add(str(c.get("assertion_id") or ""))
    return set(expected_ids).issubset(seen)


def _safe_canon(spec: str) -> str:
    try:
        return canonical_reviewer_name(spec)
    except Exception:
        return spec.strip().lower()


def _default_crosscheck_runner(task: dict[str, Any]) -> dict[str, Any]:
    case_dir = task["case_dir"]
    reviewers = task["reviewers"]
    ids = task["assertion_ids"]
    max_calls = int(task["max_calls"])
    resume_from = task.get("resume_from")
    study = run_crosscheck(
        case_dir,
        reviewer_specs=reviewers,
        ids=ids,
        blind=True,
        retries=0,
        max_calls=max_calls,
        resume_from=resume_from,
    )
    return study


def _build_topup_tasks(plan: dict[str, Any], out_dir: Path, repo_root: Path, control_reviewer: str) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for batch in plan["topup_batches"]:
        case = batch["case"]
        vendor = batch["vendor"]
        reviewer = batch["reviewer"]
        partner = control_reviewer
        if _safe_canon(partner).split("/", 1)[0] == vendor:
            partner = "minimax/minimax-m4" if vendor != "minimax" else "deepseek/deepseek-chat"
        slug = f"{case}__{vendor}"
        tasks.append({
            "kind": "topup",
            "id": slug,
            "case": case,
            "case_dir": str(repo_root / "cases" / case),
            "vendor": vendor,
            "target_reviewer": reviewer,
            "reviewers": [reviewer, partner],
            "assertion_ids": list(batch["assertion_ids"]),
            "base_calls": int(batch["base_calls"]),
            "worst_case_calls": int(batch["worst_case_calls"]),
            "study_json": str(out_dir / f"{slug}.study.json"),
            "record_json": str(out_dir / f"{slug}.record.json"),
        })
    return tasks


def execute_topup(
    *,
    repo_root: Path = REPO,
    out_dir: Path = DEFAULT_TOPUP_OUT,
    execute: bool = False,
    allow_early: bool = False,
    budget_cap: int = 0,
    resume: bool = False,
    control_reviewer: str = DEFAULT_CONTROL_REVIEWER,
    runner: RunnerFn | None = None,
    today_fn: Callable[[], dt.date] = dt.date.today,
) -> dict[str, Any]:
    if budget_cap < 0:
        raise ValueError("--budget-cap 必须 >= 0")
    out_dir = _guard_out_dir(out_dir, repo_root)
    _check_date_guard(execute, allow_early, today_fn)

    plan = planner.build_stage4_compat_plan(repo_root)
    tasks = _build_topup_tasks(plan, out_dir, repo_root, control_reviewer)
    effective_cap = budget_cap if budget_cap > 0 else int(plan["topup_worst_case_calls"])
    calls_used = 0
    results: list[dict[str, Any]] = []
    run_fn = runner or _default_crosscheck_runner

    for t in tasks:
        rec_path = Path(t["record_json"])
        if resume and _is_record_complete_for(rec_path, t["target_reviewer"], t["assertion_ids"], t["case"]):
            results.append({"id": t["id"], "status": "skipped_complete", "calls": 0, "record_json": str(rec_path)})
            continue
        if not execute:
            results.append({
                "id": t["id"],
                "case": t["case"],
                "vendor": t["vendor"],
                "reviewer": t["target_reviewer"],
                "assertion_ids": t["assertion_ids"],
                "base_calls": t["base_calls"],
                "worst_case_calls": t["worst_case_calls"],
                "status": "planned_dry_run",
                "calls": 0,
            })
            continue
        remaining = effective_cap - calls_used
        if remaining < t["base_calls"]:
            results.append({
                "id": t["id"],
                "status": "budget_capped",
                "calls": 0,
                "remaining_budget": remaining,
                "needed_base_calls": t["base_calls"],
            })
            continue
        task_req = dict(t)
        task_req["max_calls"] = min(t["worst_case_calls"], remaining)
        study_path = Path(t["study_json"])
        if resume and study_path.is_file():
            task_req["resume_from"] = str(study_path)
        study = run_fn(task_req)
        new_calls = int(study.get("real_model_calls", 0) or 0)
        calls_used += new_calls
        out_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(study_path, study)
        write_json_atomic(rec_path, study_to_record(study))
        results.append({
            "id": t["id"],
            "status": "executed",
            "calls": new_calls,
            "study_json": str(study_path),
            "record_json": str(rec_path),
        })

    return {
        "schema": 1,
        "mode": "topup",
        "execute": execute,
        "budget_cap": effective_cap,
        "total_batches": len(tasks),
        "plan_base_calls": int(plan["topup_base_calls"]),
        "plan_worst_case_calls": int(plan["topup_worst_case_calls"]),
        "calls_used": calls_used,
        "out_dir": str(out_dir),
        "results": results,
    }


def execute_compat(
    *,
    providers: list[str],
    repo_root: Path = REPO,
    out_dir: Path = DEFAULT_COMPAT_OUT,
    execute: bool = False,
    allow_early: bool = False,
    budget_cap: int = 0,
    resume: bool = False,
    control_reviewer: str = DEFAULT_CONTROL_REVIEWER,
    runner: RunnerFn | None = None,
    today_fn: Callable[[], dt.date] = dt.date.today,
) -> dict[str, Any]:
    if budget_cap < 0:
        raise ValueError("--budget-cap 必须 >= 0")
    out_dir = _guard_out_dir(out_dir, repo_root)
    _check_date_guard(execute, allow_early, today_fn)

    plan = planner.build_stage4_compat_plan(repo_root)
    ss = plan["standard_sample"]
    case = str(ss["case"])
    ids = list(ss["assertion_ids"])
    ctrl_vendor = _safe_canon(control_reviewer).split("/", 1)[0]

    tasks: list[dict[str, Any]] = []
    for name in providers:
        spec = PROVIDERS[name]
        reviewer = f"{name}/{spec.default_model}"
        partner = control_reviewer
        if name == ctrl_vendor:
            partner = "minimax/minimax-m4"
        # 2 个复核员 × len(ids) 断言；含矛盾复核最坏 ×2
        base = len(ids) * 2
        worst = base * 2
        tasks.append({
            "kind": "compat",
            "id": name,
            "case": case,
            "case_dir": str(repo_root / "cases" / case),
            "vendor": name,
            "target_reviewer": reviewer,
            "reviewers": [partner, reviewer],
            "assertion_ids": ids,
            "base_calls": base,
            "worst_case_calls": worst,
            "study_json": str(out_dir / f"{name}.study.json"),
            "record_json": str(out_dir / f"{name}.record.json"),
        })

    plan_base = sum(t["base_calls"] for t in tasks)
    plan_worst = sum(t["worst_case_calls"] for t in tasks)
    effective_cap = budget_cap if budget_cap > 0 else plan_worst
    calls_used = 0
    results: list[dict[str, Any]] = []
    run_fn = runner or _default_crosscheck_runner

    for t in tasks:
        rec_path = Path(t["record_json"])
        if resume and _is_record_complete_for(rec_path, t["target_reviewer"], t["assertion_ids"], case):
            results.append({"id": t["id"], "vendor": t["vendor"], "status": "skipped_complete", "calls": 0, "record_json": str(rec_path)})
            continue
        if not execute:
            results.append({
                "id": t["id"],
                "vendor": t["vendor"],
                "reviewer": t["target_reviewer"],
                "partner_reviewer": t["reviewers"][0],
                "case": case,
                "assertion_ids": ids,
                "base_calls": t["base_calls"],
                "worst_case_calls": t["worst_case_calls"],
                "status": "planned_dry_run",
                "calls": 0,
            })
            continue
        remaining = effective_cap - calls_used
        if remaining < t["base_calls"]:
            results.append({
                "id": t["id"],
                "vendor": t["vendor"],
                "status": "budget_capped",
                "calls": 0,
                "remaining_budget": remaining,
                "needed_base_calls": t["base_calls"],
            })
            continue
        task_req = dict(t)
        task_req["max_calls"] = min(t["worst_case_calls"], remaining)
        study_path = Path(t["study_json"])
        if resume and study_path.is_file():
            task_req["resume_from"] = str(study_path)
        study = run_fn(task_req)
        new_calls = int(study.get("real_model_calls", 0) or 0)
        calls_used += new_calls
        out_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(study_path, study)
        write_json_atomic(rec_path, study_to_record(study))
        results.append({
            "id": t["id"],
            "vendor": t["vendor"],
            "status": "executed",
            "calls": new_calls,
            "study_json": str(study_path),
            "record_json": str(rec_path),
        })

    return {
        "schema": 1,
        "mode": "compat",
        "execute": execute,
        "sample_case": case,
        "sample_ids": ids,
        "budget_cap": effective_cap,
        "providers_selected": list(providers),
        "plan_base_calls": plan_base,
        "plan_worst_case_calls": plan_worst,
        "calls_used": calls_used,
        "out_dir": str(out_dir),
        "results": results,
    }


def verify_compat_directory(
    records_dir: str | Path,
    *,
    repo_root: Path = REPO,
    control_reviewer: str = DEFAULT_CONTROL_REVIEWER,
) -> dict[str, Any]:
    """审计同版本 × 同样例兼容性记录目录，严格按厂商去重只计一次。"""
    rdir = Path(records_dir)
    if not rdir.is_dir():
        raise ValueError(f"兼容性记录目录不存在: {rdir}")

    plan = planner.build_stage4_compat_plan(repo_root)
    ss = plan["standard_sample"]
    expected_case = str(ss["case"])
    expected_ids = list(ss["assertion_ids"])
    expected_id_set = set(expected_ids)
    ctrl_canon = _safe_canon(control_reviewer)

    prelim: list[dict[str, Any]] = []
    for path in sorted(rdir.glob("*.record.json")):
        entry: dict[str, Any] = {
            "file": path.name,
            "vendor": "",
            "reviewer": "",
            "ok": False,
            "reasons": [],
            "assertions_sha256": "",
            "digest_sha256": "",
        }
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            entry["reasons"].append(f"记录不可读或 JSON 损坏: {type(exc).__name__}")
            prelim.append(entry)
            continue
        if not isinstance(data, dict):
            entry["reasons"].append("记录顶层必须是对象")
            prelim.append(entry)
            continue

        if data.get("mode") != "live":
            entry["reasons"].append(f"mode={data.get('mode')!r}（必须为 'live'）")
        if data.get("blind") is not True:
            entry["reasons"].append("blind 必须为 true")
        if data.get("case") != expected_case:
            entry["reasons"].append(f"case={data.get('case')!r} ≠ 标准样例 {expected_case!r}")
        if data.get("reviewed_ids") != expected_ids:
            entry["reasons"].append(f"reviewed_ids 与标准子集不一致: {data.get('reviewed_ids')}")

        reviewers = data.get("reviewers")
        if not isinstance(reviewers, list) or not reviewers:
            entry["reasons"].append("缺少 reviewers 列表")
            prelim.append(entry)
            continue
        non_ctrl = [r for r in reviewers if isinstance(r, str) and _safe_canon(r) != ctrl_canon]
        target_reviewer = non_ctrl[0] if non_ctrl else str(reviewers[0])
        target_canon = _safe_canon(target_reviewer)
        vendor = target_canon.split("/", 1)[0]
        entry["reviewer"] = target_reviewer
        entry["vendor"] = vendor
        entry["assertions_sha256"] = str(data.get("assertions_sha256") or "")
        entry["digest_sha256"] = str(data.get("digest_sha256") or "")
        if not entry["assertions_sha256"]:
            entry["reasons"].append("缺少 assertions_sha256")
        if not entry["digest_sha256"]:
            entry["reasons"].append("缺少 digest_sha256")

        calls = data.get("calls")
        if not isinstance(calls, list):
            entry["reasons"].append("缺少 calls 数组")
            prelim.append(entry)
            continue
        target_calls = [
            c for c in calls
            if isinstance(c, dict) and _safe_canon(str(c.get("reviewer") or "")) == target_canon
        ]
        if not target_calls:
            entry["reasons"].append(f"无目标复核员 {target_reviewer} 的调用记录")
        else:
            seen_ok: set[str] = set()
            for c in target_calls:
                aid = str(c.get("assertion_id") or "")
                if c.get("quota_exhausted"):
                    entry["reasons"].append(f"{aid}: quota_exhausted=true")
                elif c.get("skipped_reason"):
                    entry["reasons"].append(f"{aid}: skipped ({c.get('skipped_reason')})")
                elif c.get("ok") is not True or c.get("error"):
                    entry["reasons"].append(f"{aid}: 调用失败 ({c.get('error') or 'ok=false'})")
                elif c.get("verdict") not in VALID_VERDICTS:
                    entry["reasons"].append(f"{aid}: 非法 verdict={c.get('verdict')!r}")
                else:
                    seen_ok.add(aid)
            missing = sorted(expected_id_set - seen_ok)
            if missing:
                entry["reasons"].append(f"缺失成功调用槽位: {missing}")

        entry["ok"] = not entry["reasons"]
        prelim.append(entry)

    # 强制同版本 × 同样例哈希一致：以合格记录中出现最多的 (assertions_sha256, digest_sha256) 为基准
    hash_pairs = Counter(
        (e["assertions_sha256"], e["digest_sha256"])
        for e in prelim
        if e["ok"] and e["assertions_sha256"] and e["digest_sha256"]
    )
    ref_assertions_sha, ref_digest_sha = ("", "")
    if hash_pairs:
        (ref_assertions_sha, ref_digest_sha), _ = hash_pairs.most_common(1)[0]
        for e in prelim:
            if e["ok"] and (
                e["assertions_sha256"] != ref_assertions_sha
                or e["digest_sha256"] != ref_digest_sha
            ):
                e["ok"] = False
                e["reasons"].append("assertions_sha256 或 digest_sha256 与基准样例不一致")

    passed_vendors: dict[str, dict[str, Any]] = {}
    failed_or_incomplete: list[dict[str, Any]] = []
    for e in prelim:
        if e["ok"]:
            if e["vendor"] not in passed_vendors:
                passed_vendors[e["vendor"]] = e
        else:
            failed_or_incomplete.append(e)

    return {
        "schema": 1,
        "mode": "verify-compat",
        "records_dir": str(rdir),
        "sample_case": expected_case,
        "sample_ids": expected_ids,
        "reference_assertions_sha256": ref_assertions_sha,
        "reference_digest_sha256": ref_digest_sha,
        "files_scanned": len(prelim),
        "passed_vendor_count": len(passed_vendors),
        "passed_vendors": sorted(passed_vendors),
        "failed_or_incomplete": failed_or_incomplete,
        "records": prelim,
    }


def render_compat_report_md(data: dict[str, Any]) -> str:
    mode = data.get("mode")
    if mode == "verify-compat":
        lines = [
            "# 多厂商同版本 × 同样例兼容性核验报告",
            "",
            f"- 记录目录：`{data['records_dir']}`",
            f"- 标准样例：`cases/{data['sample_case']}`（断言子集：`{','.join(data['sample_ids'])}`）",
            f"- 基准哈希：`assertions_sha256={data['reference_assertions_sha256'] or '—'}`，`digest_sha256={data['reference_digest_sha256'] or '—'}`",
            f"- 扫描记录数：{data['files_scanned']}；**去重通过厂商数：{data['passed_vendor_count']}**（同厂商仅计 1 次）",
            "",
            "## 通过厂商（已去重）",
            "",
            ", ".join(f"`{v}`" for v in data["passed_vendors"]) or "无",
            "",
            "## 逐文件明细",
            "",
            "| 文件 | 厂商 | 复核员 | 结果 | 说明 |",
            "|---|---|---|---|---|",
        ]
        for r in data["records"]:
            status = "PASS" if r["ok"] else "FAIL/INCOMPLETE"
            reason = "；".join(r["reasons"]) if r["reasons"] else "—"
            lines.append(
                f"| `{r['file']}` | `{r['vendor'] or '—'}` | `{r['reviewer'] or '—'}` | {status} | {reason} |"
            )
        lines.append("")
        return "\n".join(lines)

    lines = [
        f"# 阶段 4 执行计划/结果汇总（`{mode}`）",
        "",
        f"- 实际调用外部 API：{'是（`--execute`）' if data.get('execute') else '否（`--dry-run`）'}",
        f"- 计划基线/最坏调用：{data.get('plan_base_calls')} / {data.get('plan_worst_case_calls')}",
        f"- 预算封顶：{data.get('budget_cap')}；本次新增调用：{data.get('calls_used')}",
        f"- 输出目录：`{data.get('out_dir')}`",
        "",
        "| 批次/厂商 | 状态 | 本次调用 |",
        "|---|---|---:|",
    ]
    for r in data.get("results", []):
        lines.append(f"| `{r.get('id')}` | {r.get('status')} | {r.get('calls', 0)} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="阶段 4 49 类补齐与 16 厂商兼容性执行器")
    parser.add_argument("--mode", choices=("topup", "compat", "verify-compat"), default="compat")
    parser.add_argument("--dry-run", action="store_true", help="只输出计划，不调用模型（默认）")
    parser.add_argument("--execute", action="store_true", help="实际发起模型调用（受 2027-02-01 日期门禁保护）")
    parser.add_argument("--allow-early", action="store_true", help="显式允许在 2027-02-01 前执行 --execute")
    parser.add_argument("--providers", help="compat 模式：逗号分隔厂商列表，如 ollama,deepseek,gemini")
    parser.add_argument("--auto-configured", action="store_true", help="compat 模式：自动选择已配置 Key 的厂商及免 Key ollama")
    parser.add_argument("--control-reviewer", default=DEFAULT_CONTROL_REVIEWER, help="对照复核员（默认 deepseek/deepseek-chat）")
    parser.add_argument("--out-dir", help="产物输出目录（不得位于 cases/ 或受保护归档内）")
    parser.add_argument("--budget-cap", type=int, default=0, help="调用预算硬上限（0=按计划最坏上限）")
    parser.add_argument("--resume", action="store_true", help="跳过已完成记录并续跑半成品 study JSON")
    parser.add_argument("--records-dir", help="verify-compat 模式：待审计 *.record.json 目录")
    parser.add_argument("--summary-json", help="可选：原子写出 JSON 汇总报告")
    parser.add_argument("--summary-md", help="可选：原子写出 Markdown 汇总报告")
    args = parser.parse_args(argv)

    if args.dry_run and args.execute:
        print("错误: --dry-run 与 --execute 不能同时指定", file=sys.stderr)
        return 2

    try:
        if args.mode == "verify-compat":
            if not args.records_dir:
                raise ValueError("verify-compat 模式必须指定 --records-dir")
            result = verify_compat_directory(
                args.records_dir,
                repo_root=REPO,
                control_reviewer=args.control_reviewer,
            )
            print(
                f"COMPAT_VERIFY: files={result['files_scanned']} "
                f"passed_vendors={result['passed_vendor_count']} "
                f"({','.join(result['passed_vendors']) or 'none'})"
            )
        elif args.mode == "topup":
            out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_TOPUP_OUT
            result = execute_topup(
                repo_root=REPO,
                out_dir=out_dir,
                execute=args.execute,
                allow_early=args.allow_early,
                budget_cap=args.budget_cap,
                resume=args.resume,
                control_reviewer=args.control_reviewer,
            )
            print(
                f"STAGE4_TOPUP: execute={result['execute']} batches={result['total_batches']} "
                f"base_calls={result['plan_base_calls']} worst={result['plan_worst_case_calls']} "
                f"calls_used={result['calls_used']}"
            )
        else:
            providers = _parse_providers(args.providers, args.auto_configured)
            out_dir = Path(args.out_dir) if args.out_dir else DEFAULT_COMPAT_OUT
            result = execute_compat(
                providers=providers,
                repo_root=REPO,
                out_dir=out_dir,
                execute=args.execute,
                allow_early=args.allow_early,
                budget_cap=args.budget_cap,
                resume=args.resume,
                control_reviewer=args.control_reviewer,
            )
            print(
                f"STAGE4_COMPAT: execute={result['execute']} providers={len(providers)} "
                f"base_calls={result['plan_base_calls']} worst={result['plan_worst_case_calls']} "
                f"calls_used={result['calls_used']}"
            )

        if args.summary_json:
            sj = _guard_summary_path(args.summary_json, REPO)
            write_json_atomic(sj, result)
        if args.summary_md:
            sm = _guard_summary_path(args.summary_md, REPO)
            write_text_atomic(sm, render_compat_report_md(result))
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
