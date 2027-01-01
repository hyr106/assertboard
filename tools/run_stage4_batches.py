#!/usr/bin/env python3
"""阶段 4 分批盲审执行器（先预检、按预算分批跑、断点续跑并逐轮归档）。

把 ``docs/api-verification-plan.md`` §3.2~§3.4 的执行纪律固化为代码，替代手工
逐轮复制 ``--ids`` / ``--resume`` 命令：

1. **预检硬门禁**：启动前必须用 ``records_guard.verify_preflight`` 校验
   ``--preflight``（5 家全部 ``ok=true``、无 ``quota_exhausted``、版本/数量匹配）。
   预检缺失或未通过时直接抛 ``ValueError``，**一次模型调用都不会发出**。
2. **双预算封顶**：单轮调用数不超过 ``--batch-max-calls``（0 时取该案例
   ``worst_case_calls_with_conflict_recheck``），且所有案例本轮会话新增
   ``real_model_calls`` 总和绝不超过 ``--global-max-calls``（默认按所选案例
   ``worst_case_calls_with_conflict_recheck`` 汇总，与预算表一致；显式传 0 表示不限）。
3. **链式断点续跑**：每个案例从第 1 轮开始，后续轮自动以上一轮落盘的
   ``<case>.round-NNNN.json`` 作为 ``resume_from``，只补跑失败/跳过/欠矛盾复核的槽位。
   每轮文件独立保留（绝不覆盖上一轮），同时原子刷新 ``<case>.record.json`` 与
   ``<case>.state.json``。进程中断/电脑重启后再次运行同一命令，会从 state 记录的
    最后一轮继续；若 state 丢失/损坏或落后于磁盘，自动扫描最近的可用 ``<case>.round-NNNN.json``
    按可复用健康槽位恢复，绝不覆盖或删除历史轮文件；已完整通过 ``verify_records`` 的案例直接跳过。
4. **异常与配额保护**：单轮抛 ``CrosscheckError`` 立即把该案例标为 ``error`` 并继续
   其它案例；触发余额/配额熔断时全批安全暂停（``quota_paused``）；若某轮
   ``real_model_calls=0`` 且记录仍不完整（无法靠再发请求推进）则标 ``stalled`` 停止空转；
   单案例达到 ``--max-rounds`` 未齐时标 ``max_rounds_reached`` 并继续下一案例。
5. **不改动 cases/ 与断言文件**：只向 ``records_dir`` 与 ``work_dir`` 写文件，且拒绝
   把这两个目录指向 ``<root>/cases`` 之内。结束统一跑 ``verify_records``（默认含
   ``verify_digest``）并写 ``batch-summary.json``。

离线演练说明：模块函数 ``run_batches(..., call=...)`` 支持注入回调做纯离线测试；
命令行入口不带 ``call`` 注入，仅当用户在阶段 4 显式执行时才发起真实模型请求。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_expansion_records as records_guard  # noqa: E402
from assertboard import harden_stdio_encoding  # noqa: E402
from assertboard.cli import study_to_record  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    VALID_VERDICTS,
    CrosscheckError,
    Reviewer,
    assertion_spec_sha256,
    build_blind_digest,
    canonical_reviewer_name,
    evaluate_resume_candidate,
    run_crosscheck,
)
from assertboard.engine import load_assertions  # noqa: E402


from assertboard.llm.preflight import current_base_urls_by_reviewer  # noqa: E402
from assertboard.llm.provider import (  # noqa: E402
    is_non_retryable_request_error,
    is_rate_limit_error_text,
)


def _safe_str(value: Any) -> str:
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", errors="replace").decode("utf-8")


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return repr(_safe_str(value))


_MAX_ROUND_SEQ = 999_999_999


def _slot_counts(
    study: dict[str, Any],
    candidate_ids: list[str],
    reviewer_names: list[str],
) -> dict[str, int]:
    """在内存中按 verify_records 同等口径统计未完成槽位，避免每轮全量扫盘。"""
    safe_cids = (
        [c for c in candidate_ids if isinstance(c, str)]
        if isinstance(candidate_ids, (list, tuple))
        else []
    )
    safe_rns = (
        [r for r in reviewer_names if isinstance(r, str)]
        if isinstance(reviewer_names, (list, tuple))
        else []
    )
    by_slot: dict[tuple[str, str], dict[str, Any]] = {}
    slot_counts: dict[tuple[str, str], int] = {}
    items = study.get("items") if isinstance(study, dict) else None
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            aid = it.get("id")
            if not isinstance(aid, str):
                continue
            reviews = it.get("reviews")
            if not isinstance(reviews, list):
                continue
            for rv in reviews:
                if isinstance(rv, dict) and isinstance(rv.get("reviewer"), str):
                    key = (aid, rv["reviewer"])
                    slot_counts[key] = slot_counts.get(key, 0) + 1
                    by_slot[key] = rv

    missing = failed = skipped = quota = pending_recheck = rate_limited = 0
    non_retryable = 0
    for cid in safe_cids:
        for rname in safe_rns:
            c = by_slot.get((cid, rname))
            if c is None:
                missing += 1
            elif slot_counts.get((cid, rname), 0) > 1:
                # 与 verify_records 的重复槽位口径一致：重复即无法判定哪条有效，计入 failed
                failed += 1
            elif c.get("skipped_reason"):
                skipped += 1
            elif c.get("quota_exhausted"):
                quota += 1
            elif c.get("ok") is not True or c.get("verdict") not in VALID_VERDICTS:
                failed += 1
                err = _safe_str(c.get("error") or "")
                if is_rate_limit_error_text(err):
                    rate_limited += 1
                elif is_non_retryable_request_error(err):
                    non_retryable += 1
            elif (
                type(c.get("conflict_recheck_pending", False)) is not bool
                or ("reason_conflict" in c and type(c.get("reason_conflict")) is not bool)
                or (
                    c.get("conflict_initial") is not None
                    and not isinstance(c.get("conflict_initial"), dict)
                )
                or records_guard.review_call_defect_reason(c) is not None
            ):
                failed += 1
            elif c.get("conflict_recheck_pending") is True or (
                c.get("reason_conflict") is True
                and (
                    _safe_str(c.get("conflict_recheck_error") or "").strip()
                    or not c.get("conflict_initial")
                )
            ):
                pending_recheck += 1
    expected = len(safe_cids) * len(safe_rns)
    unfinished = missing + failed + skipped + quota + pending_recheck
    return {
        "expected": expected,
        "ok": max(0, expected - unfinished),
        "missing": missing,
        "failed": failed,
        "skipped": skipped,
        "quota_exhausted": quota,
        "pending_recheck": pending_recheck,
        "rate_limited": rate_limited,
        "non_retryable": non_retryable,
    }


_RETRY_AFTER_RE = re.compile(r"Retry-After:\s*([0-9]{1,6}(?:\.[0-9]+)?)", re.IGNORECASE)


def _rate_limit_sleep_seconds(
    study: dict[str, Any], default_sleep_s: float, max_sleep_s: float = 300.0
) -> float:
    """结合 provider 写入错误文本的 ``Retry-After: N`` 提示计算本轮限流冷却秒数。

    规则：取全部限流错误里的最大 ``Retry-After`` 秒数，只延长不缩短 ``default_sleep_s``；
    并封顶在 ``max(max_sleep_s, default_sleep_s)``，避免异常上游返回天文数字导致批次长时间挂起。
    """
    try:
        base_f = float(default_sleep_s)
    except (TypeError, ValueError, OverflowError):
        base_f = 0.0
    base = base_f if math.isfinite(base_f) and base_f > 0 else 0.0
    try:
        cap_f = (
            float(max_sleep_s)
            if isinstance(max_sleep_s, (int, float)) and not isinstance(max_sleep_s, bool)
            else 0.0
        )
    except (TypeError, ValueError, OverflowError):
        cap_f = 0.0
    cap_base = cap_f if math.isfinite(cap_f) and cap_f > 0 else 0.0
    cap = max(base, cap_base)
    ra_max = 0.0
    items = study.get("items") if isinstance(study, dict) else None
    if not isinstance(items, list):
        return base
    for it in items:
        if not isinstance(it, dict):
            continue
        reviews = it.get("reviews")
        if not isinstance(reviews, list):
            continue
        for rv in reviews:
            if not isinstance(rv, dict):
                continue
            for field in ("error", "conflict_recheck_error"):
                text = rv.get(field)
                if not isinstance(text, str) or "retry-after" not in text.lower():
                    continue
                for m in _RETRY_AFTER_RE.finditer(text):
                    val = float(m.group(1))
                    if math.isfinite(val) and val > ra_max:
                        ra_max = val
    return min(max(base, ra_max), cap)


def _round_attempt_breakdown(study: dict[str, Any]) -> dict[str, int]:
    """统计本轮新发起（非复用）的真实模型调用中，命中永久性请求错误的次数。

    与 ``ReviewOutcome.to_dict()`` / ``from_dict()`` 对齐：``attempts == 1`` 时落盘省略
    ``attempts`` 字段，默认值为 1；``skipped_reason`` 非空的槽位未发起真实请求。
    """
    called = non_retryable = 0
    items = study.get("items") if isinstance(study, dict) else None
    if not isinstance(items, list):
        return {"called": called, "non_retryable": non_retryable}
    for it in items:
        if not isinstance(it, dict):
            continue
        reviews = it.get("reviews")
        if not isinstance(reviews, list):
            continue
        for rv in reviews:
            if not isinstance(rv, dict) or rv.get("reused") or rv.get("skipped_reason"):
                continue
            att = rv.get("attempts", 1)
            if type(att) is not int or att <= 0:
                continue
            called += att
            errs: list[str] = []
            _err_s = _safe_str(rv.get("error"))
            if _err_s.strip():
                errs.append(_err_s)
            prev = rv.get("previous_errors")
            if isinstance(prev, list):
                for _e in prev:
                    _es = _safe_str(_e)
                    if _es.strip():
                        errs.append(_es)
            if rv.get("ok") is not True and errs and all(is_non_retryable_request_error(e) for e in errs):
                non_retryable += att
    return {"called": called, "non_retryable": non_retryable}


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _case_digest_chars(case_dir: Path, afile: Path) -> int:
    """纯本地估算盲审摘要字符数（不调用模型，不影响归档指纹）。"""
    try:
        doc = json.loads(afile.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
        meta = doc.get("project") if isinstance(doc, dict) else None
        text = build_blind_digest(str(case_dir), meta if isinstance(meta, dict) else None)
        return len(text)
    except (CrosscheckError, OSError, UnicodeDecodeError, ValueError, RecursionError):
        return 0


def _load_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _select_case_resume_start(
    work_dir: Path,
    *,
    case: str,
    state: dict[str, Any],
    afile: Path,
    case_dir: Path,
    candidate_ids: list[str],
    reviewer_names: list[str],
    max_candidates: int = 20,
) -> tuple[str | None, int, dict[str, Any] | None]:
    """纯离线选择某案例的最佳续跑起点：返回 ``(resume_from, rounds_done_total, recovered_info)``。

    - ``rounds_done_total`` 不小于磁盘已有最大轮号与 state 记录轮数，绝不覆盖旧轮文件；
    - 扫描 ``<case>.round-NNNN.json`` 并用 ``evaluate_resume_candidate`` 预筛可安全装载的候选，
      按「已彻底完成槽位数（reusable_slots）→ 可恢复总槽位数 → 轮号（新优先）→ 是否 state 指向轮」择优
      （兼容 state 丢失/损坏/落后场景，避免欠复核轮次 score 打平回退到旧轮重复发请求）；
    - 最佳候选偏离 ``state["last_round_file"]`` 时返回 ``recovered_info``；无可用候选则从头跑。
    """
    if not isinstance(case, str) or not case:
        return None, 0, None
    raw_rt = state.get("rounds_total", 0) if isinstance(state, dict) else 0
    rounds_done_total = (
        int(raw_rt) if type(raw_rt) is int and 0 <= raw_rt <= _MAX_ROUND_SEQ else 0
    )
    # 轮号后缀限 1~9 位数字：既兼容正常 0001/9001 轮文件，又拒绝磁盘/状态文件中的超长数字串，
    # 防止拼出超过文件系统上限（如 Windows 255 字符）的 round 文件名导致每轮归档 OSError。
    pat = re.compile(rf"^{re.escape(case)}\.round-(\d{{1,9}})\.json$")
    try:
        entries = list(work_dir.iterdir())
    except OSError:
        entries = []
    candidates: list[tuple[int, Path]] = []
    max_existing_round = 0
    for p in entries:
        try:
            is_file = p.is_file()
        except OSError:
            is_file = False
        if not is_file:
            continue
        m = pat.match(p.name)
        if not m:
            continue
        n = int(m.group(1))
        if n > max_existing_round:
            max_existing_round = n
        candidates.append((n, p))
    rounds_done_total = max(rounds_done_total, max_existing_round)

    state_last = state.get("last_round_file") if isinstance(state, dict) else None
    state_last_name = (
        state_last
        if isinstance(state_last, str) and state_last and Path(state_last).name == state_last
        else None
    )
    candidates.sort(key=lambda item: item[0], reverse=True)
    mc = (
        max_candidates
        if type(max_candidates) is int and not isinstance(max_candidates, bool) and 1 <= max_candidates <= 10000
        else 20
    )
    pool: list[tuple[int, Path]] = list(candidates[:mc])
    pool_resolved: set[str] = set()
    for _n, p in pool:
        try:
            pool_resolved.add(str(p.resolve()))
        except OSError:
            pool_resolved.add(str(p))
    if state_last_name:
        sp = work_dir / state_last_name
        try:
            sp_res = str(sp.resolve())
            sp_is_file = sp.is_file()
        except OSError:
            sp_res = str(sp)
            sp_is_file = False
        if sp_is_file and sp_res not in pool_resolved:
            m = pat.match(state_last_name)
            pool.append((int(m.group(1)) if m else 0, sp))

    if not pool:
        return None, rounds_done_total, None
    try:
        meta_a, assertions = load_assertions(str(afile))
        spec_hashes = {a.id: assertion_spec_sha256(a) for a in assertions}
        proj = meta_a.get("project") if isinstance(meta_a, dict) else None
        digest_text = build_blind_digest(
            str(case_dir), proj if isinstance(proj, dict) else None
        )
        digest_sha = hashlib.sha256(digest_text.encode("utf-8")).hexdigest()[:16]
    except (OSError, ValueError, CrosscheckError, RecursionError):
        return None, rounds_done_total, None

    best_key: tuple[int, int, int, int] | None = None
    best_meta: dict[str, int] | None = None
    best_path: Path | None = None
    for n, path in pool:
        info = evaluate_resume_candidate(
            str(path),
            case_name=case,
            spec_hashes=spec_hashes,
            blind=True,
            digest_sha256=digest_sha,
            candidate_ids=candidate_ids,
            reviewer_names=reviewer_names,
        )
        if info is None or info["score"] <= 0:
            continue
        # 欠复核轮次只补矛盾复核时，新旧两轮的 score（reusable + recheck_only）会打平；
        # 若把 state_last 排在轮号前面，一旦 state.json 落后于最新轮文件（断电/写锁失败）
        # 就会误选旧轮，把已解除矛盾的槽位再重发一次复核。优先看已彻底完成的 reusable_slots。
        key = (
            int(info.get("reusable_slots", 0)),
            int(info["score"]),
            n,
            1 if path.name == state_last_name else 0,
        )
        if best_key is None or key > best_key:
            best_key = key
            best_meta = info
            best_path = path
    if best_path is None or best_meta is None:
        return None, rounds_done_total, None
    recovered_info: dict[str, Any] | None = None
    if state_last_name != best_path.name:
        recovered_info = {
            "source_round": best_path.name,
            "state_last_round": state_last_name or "",
            "reusable_slots": best_meta["score"],
        }
    return str(best_path), rounds_done_total, recovered_info


def run_batches(
    manifest_path: Path | str,
    records_dir: Path | str,
    work_dir: Path | str,
    *,
    preflight_path: Path | str | None = None,
    repo_root: Path | str | None = None,
    batch_max_calls: int = 0,
    global_max_calls: int | None = None,
    max_rounds: int = 20,
    workers: int = 5,
    timeout: float = 240.0,
    max_tokens: int = 8192,
    cases: list[str] | None = None,
    verify_digest: bool = True,
    call: Callable[..., Any] | None = None,
    rate_limit_sleep_s: float = 20.0,
    max_rate_limit_sleep_s: float = 300.0,
    max_rate_limit_stalls: int = 3,
    allow_endpoint_drift: bool = False,
) -> dict[str, Any]:
    """执行分批盲审，返回批次汇总字典（不抛非配置类异常，配置错误抛 ValueError）。"""
    for _plabel, _pval, _pnone_ok in (
        ("manifest_path", manifest_path, False),
        ("records_dir", records_dir, False),
        ("work_dir", work_dir, False),
        ("preflight_path", preflight_path, True),
        ("repo_root", repo_root, True),
    ):
        if _pval is None and _pnone_ok:
            continue
        if not isinstance(_pval, (str, os.PathLike)) or not str(_pval).strip():
            raise ValueError(f"{_plabel} 必须是非空字符串或路径对象，实际 {_safe_repr(_pval)}")
    manifest_path = Path(manifest_path).resolve()
    records_dir = Path(records_dir).resolve()
    work_dir = Path(work_dir).resolve()
    root_dir = Path(repo_root).resolve() if repo_root is not None else ROOT

    _int_bit_caps = {
        "batch_max_calls": 63,
        "max_rounds": 31,
        "workers": 31,
        "max_tokens": 31,
    }
    for name, val, min_v in (
        ("batch_max_calls", batch_max_calls, 0),
        ("max_rounds", max_rounds, 1),
        ("workers", workers, 1),
        ("max_tokens", max_tokens, 1),
    ):
        if (
            type(val) is not int
            or val < min_v
            or val.bit_length() > _int_bit_caps[name]
        ):
            raise ValueError(f"{name} 必须是 >= {min_v} 的整数，实际 {_safe_repr(val)}")
    if global_max_calls is not None and (
        type(global_max_calls) is not int
        or global_max_calls < 0
        or global_max_calls.bit_length() > 63
    ):
        raise ValueError(f"global_max_calls 必须是非负整数或 None，实际 {_safe_repr(global_max_calls)}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or (isinstance(timeout, int) and timeout.bit_length() > 1024)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError(f"timeout 必须是有限正数，实际 {_safe_repr(timeout)}")
    if not isinstance(verify_digest, bool):
        raise ValueError(f"verify_digest 必须是布尔值（True 或 False），实际 {_safe_repr(verify_digest)}")
    if cases is not None:
        if (
            isinstance(cases, (str, bytes))
            or not isinstance(cases, (list, tuple))
            or len(cases) == 0
        ):
            raise ValueError(
                "cases 若指定必须是非空案例名列表（不能传空列表或字符串；"
                f"如需全量请传 None），实际 {_safe_repr(cases)}"
            )
        if not all(isinstance(c, str) and c.strip() for c in cases):
            raise ValueError("cases 中的每个案例名必须是非空白字符串")
    if (
        isinstance(rate_limit_sleep_s, bool)
        or not isinstance(rate_limit_sleep_s, (int, float))
        or (isinstance(rate_limit_sleep_s, int) and rate_limit_sleep_s.bit_length() > 1024)
        or not math.isfinite(rate_limit_sleep_s)
        or rate_limit_sleep_s < 0
    ):
        raise ValueError(f"rate_limit_sleep_s 必须是非负有限数，实际 {_safe_repr(rate_limit_sleep_s)}")
    if (
        isinstance(max_rate_limit_sleep_s, bool)
        or not isinstance(max_rate_limit_sleep_s, (int, float))
        or (isinstance(max_rate_limit_sleep_s, int) and max_rate_limit_sleep_s.bit_length() > 1024)
        or not math.isfinite(max_rate_limit_sleep_s)
        or max_rate_limit_sleep_s < 0
    ):
        raise ValueError(
            f"max_rate_limit_sleep_s 必须是非负有限数，实际 {_safe_repr(max_rate_limit_sleep_s)}"
        )
    if (
        type(max_rate_limit_stalls) is not int
        or max_rate_limit_stalls < 1
        or max_rate_limit_stalls.bit_length() > 31
    ):
        raise ValueError(f"max_rate_limit_stalls 必须是 >= 1 的整数，实际 {_safe_repr(max_rate_limit_stalls)}")
    if not isinstance(allow_endpoint_drift, bool):
        raise ValueError(f"allow_endpoint_drift 必须是布尔值，实际 {_safe_repr(allow_endpoint_drift)}")

    cases_root = (root_dir / "cases").resolve()
    for label, d in (("records_dir", records_dir), ("work_dir", work_dir)):
        if d == cases_root or cases_root in d.parents:
            raise ValueError(f"{label} 不得位于案例目录 {cases_root} 之内：{d}")
        if d.exists() and not d.is_dir():
            raise ValueError(f"{label} 指向已存在的普通文件而非目录: {d}")

    manifest, m_errors = records_guard.verify_manifest(manifest_path)
    if manifest is None or m_errors:
        raise ValueError("manifest 校验未通过，拒绝开始批量复核: " + "; ".join(m_errors[:8]))

    if preflight_path is None:
        raise ValueError("必须先提供 --preflight 预检归档（预检未通过不得开始候选复核）")
    pf_path = Path(preflight_path).resolve()
    # 与 probe-reviewers --manifest 的 reviewers_from_manifest 走同一字符串规范化口径：
    # 避免 "DeepSeek / model" 在预检中落为 "deepseek/model"，而批量器拿原始串核验误拒或拼出双空格 rv.name。
    reviewer_names = [canonical_reviewer_name(str(r)) for r in manifest["reviewers"]]
    reviewers = [Reviewer(*name.split("/", 1)) for name in reviewer_names]

    protected_archive_paths = {
        (records_dir / f"{str(t.get('case', ''))}.record.json").resolve()
        for t in manifest.get("targets", [])
        if isinstance(t, dict) and t.get("case")
    }
    protected_archive_paths.add((work_dir / "batch-summary.json").resolve())
    for t in manifest.get("targets", []):
        if isinstance(t, dict) and t.get("case"):
            protected_archive_paths.add(
                (work_dir / f"{t['case']}.state.json").resolve()
            )
    if pf_path in protected_archive_paths:
        raise ValueError(f"--preflight 不得指向批次执行器会覆写的归档文件: {pf_path}")

    expected_urls = (
        None if allow_endpoint_drift else current_base_urls_by_reviewer(reviewers)
    )
    pf_errors = records_guard.verify_preflight(
        pf_path, list(reviewer_names), expected_base_urls=expected_urls
    )
    if pf_errors:
        raise ValueError("预检未通过，拒绝开始候选复核: " + "; ".join(pf_errors[:8]))
    batch_warnings: list[str] = []
    try:
        pf_meta = json.loads(pf_path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        pf_meta = {}
    pf_mt = pf_meta.get("max_tokens") if isinstance(pf_meta, dict) else None
    if type(pf_mt) is int and pf_mt > 0 and pf_mt < max_tokens:
        batch_warnings.append(
            f"预检探测 max_tokens={pf_mt} 小于本轮批量 max_tokens={max_tokens}："
            "预检通过仅证明较小 token 预算可通；若模型硬上限低于批量 max_tokens，"
            "批量阶段仍可能返回 HTTP 400 max_tokens 超限并触发 request_error_paused，"
            "建议确认模型输出上限或改用与预检一致的 --max-tokens"
        )
    all_targets = [t for t in manifest["targets"] if isinstance(t, dict)]
    known_cases = {str(t.get("case", "")) for t in all_targets}

    if cases is not None:
        unknown = sorted({str(c) for c in cases} - known_cases)
        if unknown:
            raise ValueError(f"--case 指定的案例不在 manifest 中: {unknown}")
        wanted = {str(c) for c in cases}
        selected_targets = [t for t in all_targets if str(t.get("case")) in wanted]
        if not selected_targets:
            raise ValueError(f"cases 选择为空（未匹配到任何目标案例）: {sorted(wanted)}")
    else:
        selected_targets = all_targets

    for t in selected_targets:
        case = str(t.get("case", ""))
        if not (root_dir / "cases" / case).is_dir():
            raise ValueError(f"案例目录不存在: {root_dir / 'cases' / case}")
        w_raw = t.get("worst_case_calls_with_conflict_recheck")
        if w_raw is not None and (
            type(w_raw) is not int or w_raw < 0 or w_raw.bit_length() > 63
        ):
            raise ValueError(
                f"案例 {case} 的 worst_case_calls_with_conflict_recheck 必须是非负整数"
                f"（0 表示按该案例默认上限），实际 {_safe_repr(w_raw)}"
            )

    # 输入证据链防覆盖（先于任何模型调用与批次写盘）：
    # 保护 manifest、预检归档、全部 staged 断言集、source_candidates 不被批次执行器自身写出的
    # batch-summary.json / <case>.record.json / <case>.state.json / <case>.round-N.json 覆盖。
    # 否则输入被覆盖后，下一次 --resume 会因 manifest 损坏或断言集 sha256 漂移永久失败。
    def _nc_bh(p: Path) -> str:
        return os.path.normcase(str(p))

    _input_files_bh: dict[str, tuple[Path, str]] = {}

    def _reg_input_bh(p: Path, label: str) -> None:
        _input_files_bh[_nc_bh(p)] = (p, label)

    _reg_input_bh(manifest_path, "manifest 输入文件")
    _reg_input_bh(pf_path, "--preflight 预检归档")
    _raw_src_bh = manifest.get("source_candidates")
    if isinstance(_raw_src_bh, str) and _raw_src_bh.strip():
        _sp_bh = Path(_raw_src_bh)
        if not _sp_bh.is_absolute():
            _sp_bh = manifest_path.parent / _sp_bh
        _reg_input_bh(_sp_bh.resolve(), "source_candidates 候选档案")
    for _t_bh in manifest.get("targets", []):
        if (
            isinstance(_t_bh, dict)
            and isinstance(_t_bh.get("assertions_file"), str)
            and _t_bh["assertions_file"].strip()
        ):
            _af_in_bh = (manifest_path.parent / _t_bh["assertions_file"]).resolve()
            _reg_input_bh(_af_in_bh, "staged 断言集输入文件")

    _static_writes_bh: list[Path] = [(work_dir / "batch-summary.json").resolve()]
    _sel_cases_bh = sorted({str(_t_bh["case"]) for _t_bh in selected_targets})
    for _cn_bh in _sel_cases_bh:
        _static_writes_bh.append((records_dir / f"{_cn_bh}.record.json").resolve())
        _static_writes_bh.append((work_dir / f"{_cn_bh}.state.json").resolve())
    for _out_bh in _static_writes_bh:
        _hit_bh = _input_files_bh.get(_nc_bh(_out_bh))
        if _hit_bh is not None:
            raise ValueError(
                f"批次归档输出路径 {_out_bh} 不得覆盖{_hit_bh[1]}（同一文件），"
                "请调整 --manifest/--preflight/--work-dir/--records-dir 避免路径冲突"
            )
    for _ip_bh, _ilabel_bh in list(_input_files_bh.values()):
        if _ip_bh.parent != work_dir:
            continue
        for _cn_bh in _sel_cases_bh:
            if re.fullmatch(
                rf"{re.escape(_cn_bh)}\.round-\d+\.json", _ip_bh.name, flags=re.IGNORECASE
            ):
                raise ValueError(
                    f"{_ilabel_bh} {_ip_bh} 不得放在 --work-dir 内并命名为轮次归档格式 "
                    f"{_cn_bh}.round-N.json（续跑写轮次时会覆盖该输入文件）"
                )

    if global_max_calls is None:
        global_cap = 0
        for t in selected_targets:
            ids_len = len(t.get("candidate_ids") or [])
            default_worst = ids_len * len(reviewer_names) * 2
            w = t.get("worst_case_calls_with_conflict_recheck", default_worst)
            global_cap += int(w) if type(w) is int and w > 0 else default_worst
    else:
        global_cap = global_max_calls

    # 启动先做一次权威只读校验，已完整落盘的案例直接跳过（跨进程幂等恢复）
    pre_report, _ = records_guard.verify_records(
        manifest_path, records_dir, pf_path, verify_digest=verify_digest, repo_root=root_dir
    )
    already_ok_cases = {
        t["case"] for t in pre_report.get("targets", []) if isinstance(t, dict) and t.get("ok") is True
    }

    try:
        records_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"records_dir/work_dir 目录创建失败: {type(exc).__name__}: {exc}") from exc

    pf_sha = hashlib.sha256(pf_path.read_bytes()).hexdigest()
    session_new_calls = 0
    global_paused_reason = ""
    case_summaries: list[dict[str, Any]] = []

    for target in selected_targets:
        case = str(target["case"])
        candidate_ids = [str(x) for x in target["candidate_ids"]]
        expected_sha = str(target.get("assertions_sha256", ""))
        afile = manifest_path.parent / str(target["assertions_file"])
        case_dir = root_dir / "cases" / case

        if case in already_ok_cases:
            case_summaries.append({
                "case": case,
                "status": "already_complete",
                "rounds_this_run": 0,
                "new_model_calls": 0,
                "digest_chars": _case_digest_chars(case_dir, afile),
                "slots": {
                    "expected": len(candidate_ids) * len(reviewer_names),
                    "ok": len(candidate_ids) * len(reviewer_names),
                },
            })
            continue

        state_path = work_dir / f"{case}.state.json"
        state = _load_state(state_path) if state_path.is_file() else {}
        resume_from, rounds_done_total, resume_recovered = _select_case_resume_start(
            work_dir,
            case=case,
            state=state,
            afile=afile,
            case_dir=case_dir,
            candidate_ids=candidate_ids,
            reviewer_names=reviewer_names,
        )

        case_new_calls = 0
        rounds_this_run = 0
        status = "incomplete"
        err_msg = ""
        slots = _slot_counts(
            {"items": []}, candidate_ids, reviewer_names
        )

        default_round_cap = int(
            target.get("worst_case_calls_with_conflict_recheck")
            or (len(candidate_ids) * len(reviewer_names) * 2)
        )
        best_slots_ok = -1
        rate_limit_stalls = 0

        while rounds_this_run < max_rounds:
            remaining_global = None if global_cap == 0 else (global_cap - session_new_calls)
            if remaining_global is not None and remaining_global <= 0:
                status = "global_budget_paused"
                global_paused_reason = f"达到全局新增调用上限（{global_cap}）"
                break

            round_cap = batch_max_calls if batch_max_calls > 0 else default_round_cap
            if remaining_global is not None:
                round_cap = min(round_cap, remaining_global)
            if round_cap <= 0:
                status = "global_budget_paused"
                global_paused_reason = "单轮可用预算为 0"
                break

            cc_kw: dict[str, Any] = {
                "assertion_file": str(afile),
                "reviewers": reviewers,
                "ids": list(candidate_ids),
                "blind": True,
                "workers": workers,
                "timeout": timeout,
                "max_tokens": max_tokens,
                "retries": 0,
                "conflict_recheck": True,
                "max_calls": round_cap,
                "resume_from": resume_from,
            }
            if call is not None:
                cc_kw["call"] = call

            try:
                study = run_crosscheck(str(case_dir), **cc_kw)
            except Exception as exc:  # noqa: BLE001 - 单案例异常不中断全批，标 error 并落盘汇总
                status = "error"
                err_msg = _safe_str(f"{type(exc).__name__}: {_safe_str(exc)}")
                break

            rounds_this_run += 1
            rounds_done_total += 1
            round_name = f"{case}.round-{rounds_done_total:04d}.json"
            round_path = work_dir / round_name
            # 即使 state 丢失或重新 --stage-dir 导致序号回退，也绝不覆盖历史轮归档
            while round_path.exists():
                rounds_done_total += 1
                round_name = f"{case}.round-{rounds_done_total:04d}.json"
                round_path = work_dir / round_name
            # 模型调用在 run_crosscheck 返回时已经真实发出并消耗配额；必须先记账，
            # 再执行可能失败的落盘操作，避免 record/state 写盘失败抹掉已发生的预算支出。
            n_new_raw = study.get("real_model_calls", 0)
            n_new = n_new_raw if type(n_new_raw) is int and n_new_raw >= 0 else 0
            case_new_calls += n_new
            session_new_calls += n_new
            slots = _slot_counts(study, candidate_ids, reviewer_names)
            try:
                records_guard._write_json_atomic(round_path, study)

                record = study_to_record(study)
                records_guard._write_json_atomic(records_dir / f"{case}.record.json", record)
                records_guard._write_json_atomic(
                    state_path,
                    {
                        "case": case,
                        "assertions_sha256": expected_sha,
                        "last_round_file": round_name,
                        "rounds_total": rounds_done_total,
                        "updated_at": study.get("generated_at", ""),
                    },
                )
            except Exception as exc:  # noqa: BLE001 - ValueError/UnicodeEncodeError 等同样只停当前案例
                status = "error"
                err_msg = _safe_str(f"批次归档写入失败: {type(exc).__name__}: {_safe_str(exc)}")
                break
            if slots["ok"] == slots["expected"] and slots["expected"] > 0:
                status = "complete"
                break
            qcb = study.get("quota_circuit_breaker")
            if isinstance(qcb, dict) and qcb.get("triggered") and slots["quota_exhausted"] > 0:
                status = "quota_paused"
                global_paused_reason = f"{case}: 触发复核员余额/配额熔断，安全暂停全批"
                break
            if slots.get("rate_limited", 0) > 0:
                if slots["ok"] > best_slots_ok:
                    best_slots_ok = slots["ok"]
                    rate_limit_stalls = 0
                else:
                    rate_limit_stalls += 1
                if rate_limit_stalls >= max_rate_limit_stalls:
                    status = "rate_limit_paused"
                    global_paused_reason = (
                        f"{case}: 连续多轮仍触发速率限流（HTTP 429），已安全暂停以便稍后重跑恢复"
                    )
                    break
                sleep_s = _rate_limit_sleep_seconds(
                    study, rate_limit_sleep_s, max_rate_limit_sleep_s
                )
                if (
                    sleep_s > 0
                    and rounds_this_run < max_rounds
                    and (global_cap == 0 or session_new_calls < global_cap)
                ):
                    # 若本轮已触发不可重试全熔断或请求致命熔断、下一刻即将 request_error_paused，
                    # 不再白睡几十秒到数分钟的限流冷却（状态优先级与 rate_limit_stalls 计数保持不变）。
                    _att_peek = _round_attempt_breakdown(study)
                    _rcb_peek = study.get("request_circuit_breaker")
                    _incomplete = slots["ok"] < slots["expected"]
                    _nonretry_soon = (
                        n_new > 0
                        and _att_peek["non_retryable"] >= n_new
                        and _incomplete
                    )
                    _fatal_soon = (
                        isinstance(_rcb_peek, dict)
                        and bool(_rcb_peek.get("triggered"))
                        and _incomplete
                    )
                    if not (_nonretry_soon or _fatal_soon):
                        time.sleep(sleep_s)
            else:
                rate_limit_stalls = 0
                if slots["ok"] > best_slots_ok:
                    best_slots_ok = slots["ok"]

            att_info = _round_attempt_breakdown(study)
            if (
                n_new > 0
                and att_info["non_retryable"] >= n_new
                and slots["ok"] < slots["expected"]
            ):
                status = "request_error_paused"
                global_paused_reason = (
                    f"{case}: 本轮 {att_info['non_retryable']} 次调用全部返回永久性请求错误"
                    "（上下文长度/max_tokens 超限、API Key 无效 401、模型名不存在等，非限流非欠费），"
                    "重发相同请求不会成功，已停止轮询以免空耗 --max-calls 预算；"
                    "请检查盲审摘要体积（digest_chars）、--max-tokens、模型名与密钥配置后重跑"
                )
                break

            rcb = study.get("request_circuit_breaker")
            if (
                isinstance(rcb, dict)
                and rcb.get("triggered")
                and slots["ok"] < slots["expected"]
            ):
                status = "request_error_paused"
                _raw_rev = rcb.get("reviewers")
                if isinstance(_raw_rev, dict):
                    _rev_iter = list(_raw_rev.keys())
                elif isinstance(_raw_rev, list):
                    _rev_iter = _raw_rev
                else:
                    _rev_iter = []
                fatal_names = sorted(_safe_str(k) for k in _rev_iter)
                global_paused_reason = (
                    f"{case}: 复核员 {', '.join(fatal_names)} 触发永久性请求错误熔断"
                    "（密钥无效 401/认证失败/模型不存在；同复核员后续未发槽位已按 attempts=0 跳过），"
                    "已安全暂停全批避免空耗；请修正对应 API Key/模型名并重新预检后重跑"
                    "（其他复核员已完成结论会通过 --resume 幂等复用）"
                )
                break

            if n_new == 0:
                status = "stalled"
                break
            resume_from = str(round_path)

        if status == "incomplete":
            status = "max_rounds_reached"

        entry: dict[str, Any] = {
            "case": case,
            "status": status,
            "rounds_this_run": rounds_this_run,
            "rounds_total": rounds_done_total,
            "new_model_calls": case_new_calls,
            "digest_chars": _case_digest_chars(case_dir, afile),
            "slots": slots,
        }
        if entry["digest_chars"] > 80000:
            entry["context_hint"] = (
                f"盲审摘要约 {entry['digest_chars']} 字符（粗估输入 "
                f"{int(entry['digest_chars'] / 1.6)} token 量级，未计模板与 max_tokens），"
                "若所选模型上下文窗口较小（如 32K）建议先换长上下文模型或确认模型上下文上限"
            )
        if err_msg:
            entry["error"] = err_msg
        if resume_recovered is not None:
            entry["resume_recovered"] = resume_recovered
        case_summaries.append(entry)
        if global_paused_reason:
            break

    final_report, final_errors = records_guard.verify_records(
        manifest_path, records_dir, pf_path, verify_digest=verify_digest, repo_root=root_dir
    )
    selected_names = {str(t["case"]) for t in selected_targets}
    selected_reports = [
        t for t in final_report.get("targets", []) if t.get("case") in selected_names
    ]
    selected_ok = (
        not global_paused_reason
        and len(selected_reports) == len(selected_targets)
        and all(t.get("ok") is True for t in selected_reports)
    )

    summary = {
        "schema": 1,
        "ok": selected_ok,
        "manifest": str(manifest_path),
        "records_dir": str(records_dir),
        "work_dir": str(work_dir),
        "preflight": str(pf_path),
        "preflight_sha256": pf_sha,
        "global_max_calls": global_cap,
        "session_new_model_calls": session_new_calls,
        "global_paused_reason": global_paused_reason,
        "warnings": batch_warnings,
        "cases": case_summaries,
        "verify_records_summary": final_report["summary"],
        "verify_records_error_count": len(final_errors),
        "verify_records_errors_preview": final_errors[:30],
    }
    try:
        records_guard._write_json_atomic(work_dir / "batch-summary.json", summary)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        summary["warnings"].append(
            _safe_str(f"batch-summary.json 写入失败: {type(exc).__name__}: {_safe_str(exc)}")
        )
    return summary


def _guard_batch_summary_output(
    json_path: Path | str | None,
    *,
    manifest_path: Path,
    preflight_path: Path,
    records_dir: Path,
    work_dir: Path,
    root_dir: Path,
) -> None:
    """在启动批次前拒绝 ``--json`` 汇总写到目录、输入文件或归档目录内部（纯路径检查）。"""
    if json_path is None:
        return
    if not isinstance(json_path, (str, os.PathLike)) or not str(json_path).strip():
        raise ValueError(f"--json 汇总路径必须是非空字符串或路径对象，实际 {_safe_repr(json_path)}")
    manifest_path = Path(manifest_path).resolve()
    preflight_path = Path(preflight_path).resolve()
    records_dir = Path(records_dir).resolve()
    work_dir = Path(work_dir).resolve()
    root_dir = Path(root_dir).resolve()
    jp = Path(json_path).resolve()
    if jp.is_dir():
        raise ValueError(f"--json 汇总路径不得为已存在目录: {jp}")
    if jp in {manifest_path, preflight_path, (work_dir / "batch-summary.json").resolve()}:
        raise ValueError(f"--json 不得覆盖 manifest、预检或批次汇总原文件: {jp}")
    # 保护 manifest 声明的 staged 断言集与 source_candidates 候选档案源文件：
    # 否则 --json 误指向它们时，会在批次跑完真实调用后把证据链输入覆盖成批次汇总 JSON。
    mdoc: Any = None
    try:
        mdoc = json.loads(manifest_path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        mdoc = None
    if isinstance(mdoc, dict):
        m_parent = manifest_path.parent
        raw_targets = mdoc.get("targets")
        if isinstance(raw_targets, list):
            for t in raw_targets:
                if not isinstance(t, dict):
                    continue
                raw_af = t.get("assertions_file")
                if isinstance(raw_af, str) and raw_af.strip():
                    af_p = (m_parent / raw_af).resolve()
                    if jp == af_p:
                        raise ValueError(f"--json 不得覆盖 staged 断言集输入文件（同一文件）: {jp}")
        src = mdoc.get("source_candidates")
        if isinstance(src, str) and src.strip():
            sp = Path(src)
            if not sp.is_absolute():
                sp = m_parent / sp
            if jp == sp.resolve():
                raise ValueError(f"--json 不得覆盖 source_candidates 候选档案源文件（同一文件）: {jp}")
    cases_root = (root_dir / "cases").resolve()
    if jp == cases_root or cases_root in jp.parents:
        raise ValueError(f"--json 不得写入 cases/ 目录内: {jp}")
    if jp.parent == records_dir:
        raise ValueError(f"--json 不得直接写入 records_dir 记录归档目录内: {jp}")
    if jp.parent == work_dir and (
        jp.name.endswith(".state.json") or ".round-" in jp.name
    ):
        raise ValueError(f"--json 不得与轮次/状态归档文件同名或混淆: {jp}")


def main(argv: list[str] | None = None) -> int:
    harden_stdio_encoding()
    parser = argparse.ArgumentParser(
        description="阶段 4 分批盲审执行器：先校验预检，再按 --max-calls/--resume 分批跑并逐轮归档"
    )
    parser.add_argument(
        "--manifest",
        default=".verify/crosscheck-stage/manifest.json",
        help="--stage-dir 生成的 manifest.json 路径",
    )
    parser.add_argument(
        "--records-dir",
        default="docs/crosscheck-runs/expansion-2027-02-01",
        help="输出 <case>.record.json 的目录（不在其中覆盖 cases/）",
    )
    parser.add_argument(
        "--work-dir",
        default=".verify/crosscheck-runs",
        help="逐轮 study JSON、state 与 batch-summary.json 归档目录",
    )
    parser.add_argument(
        "--preflight",
        default="docs/crosscheck-runs/preflight-2027-02-01.json",
        help="probe-reviewers 预检 JSON（必须 5 家全部 ok 才允许开始）",
    )
    parser.add_argument(
        "--batch-max-calls",
        type=int,
        default=0,
        help="每案例单轮 --max-calls 上限（默认 0=按该案例 worst_case_calls_with_conflict_recheck）",
    )
    parser.add_argument(
        "--global-max-calls",
        type=int,
        default=None,
        help="整批会话新增 real_model_calls 硬上限（默认=所选案例 worst-case 合计，0=不限）",
    )
    parser.add_argument("--max-rounds", type=int, default=20, help="单案例单次调用最大续跑轮数")
    parser.add_argument(
        "--rate-limit-sleep",
        type=float,
        default=20.0,
        help="单轮仍有速率限流（429）槽位未完成时，进入下一轮 --resume 前的冷却秒数（默认 20，0=不等待）",
    )
    parser.add_argument(
        "--max-rate-limit-sleep",
        type=float,
        default=300.0,
        help="采纳上游 Retry-After 冷却提示时的最长等待秒数上限（默认 300，不低于 --rate-limit-sleep）",
    )
    parser.add_argument(
        "--max-rate-limit-stalls",
        type=int,
        default=3,
        help="连续多少轮速率限流且无新增完成槽位即安全暂停全批（默认 3）",
    )
    parser.add_argument("--workers", type=int, default=5, help="并发复核线程数")
    parser.add_argument("--timeout", type=float, default=240.0, help="单次请求超时秒数")
    parser.add_argument("--max-tokens", type=int, default=8192, help="单次响应 max_tokens")
    parser.add_argument(
        "--case",
        action="append",
        default=None,
        help="只跑指定案例（可重复传入多个 --case）",
    )
    parser.add_argument("--no-verify-digest", action="store_true", help="跳过盲审摘要指纹重算校验")
    parser.add_argument("--root", default=str(ROOT), help="仓库根目录（用于定位 cases/<case>）")
    parser.add_argument("--json", help="把批次汇总额外写入该 JSON 文件")
    parser.add_argument(
        "--allow-endpoint-drift",
        action="store_true",
        help="允许预检 base_url 与当前环境不一致（默认严格拒绝，需重跑 probe-reviewers）",
    )
    args = parser.parse_args(argv)

    try:
        _guard_batch_summary_output(
            args.json,
            manifest_path=Path(args.manifest).resolve(),
            preflight_path=Path(args.preflight).resolve(),
            records_dir=Path(args.records_dir).resolve(),
            work_dir=Path(args.work_dir).resolve(),
            root_dir=Path(args.root).resolve(),
        )
        summary = run_batches(
            args.manifest,
            args.records_dir,
            args.work_dir,
            preflight_path=args.preflight,
            repo_root=Path(args.root),
            batch_max_calls=args.batch_max_calls,
            global_max_calls=args.global_max_calls,
            max_rounds=args.max_rounds,
            workers=args.workers,
            timeout=args.timeout,
            max_tokens=args.max_tokens,
            cases=args.case,
            verify_digest=not args.no_verify_digest,
            rate_limit_sleep_s=args.rate_limit_sleep,
            max_rate_limit_sleep_s=args.max_rate_limit_sleep,
            max_rate_limit_stalls=args.max_rate_limit_stalls,
            allow_endpoint_drift=bool(args.allow_endpoint_drift),
        )
        if args.json:
            records_guard._write_json_atomic(Path(args.json).resolve(), summary)
    except (ValueError, CrosscheckError, OSError, TypeError, RecursionError) as exc:
        print(f"错误: {_safe_str(exc)}", file=sys.stderr)
        return 2

    for _w in summary.get("warnings", []):
        if isinstance(_w, str) and _w:
            print(f"[WARN] {_w}", file=sys.stderr)

    for c in summary["cases"]:
        slots = c.get("slots", {})
        print(
            f"[{c['status']}] {c['case']}: 本轮新增 {c.get('new_model_calls', 0)} 次，"
            f"槽位 {slots.get('ok', 0)}/{slots.get('expected', 0)}"
        )
        if c.get("context_hint"):
            print(f"  [上下文提示] {c['context_hint']}")
    print(
        f"BATCH_STAGE4: ok={summary['ok']} 本次新增调用={summary['session_new_model_calls']} "
        f"案例状态={len(summary['cases'])} 全局暂停原因={summary['global_paused_reason'] or '无'}"
    )
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
