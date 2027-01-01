"""校验阶段 4 盲审扩面记录是否完整、可审计（离线，不调用真实模型 API）。

阶段 4 用 5 家厂商对 ``--stage-dir`` 生成的 14 份合并断言集做盲审后，需要确认：

1. 每个案例的记录文件都存在，``mode=live``、``blind=true``，提示词版本与
   ``BLIND_PROMPT_VERSION`` 一致；
2. 记录绑定的是本轮 staged 断言集（``assertions_sha256`` 与 manifest 一致），
   且每条候选断言的规格指纹（``assertion_specs_sha256``）与 staged 文件实算一致；
3. manifest 里的全部复核员 × 全部候选 ID 都有 ``ok=true`` 的合法结论，
   没有缺失、失败、跳过、结论非法、配额不足、重复调用位或范围外调用记录。

只做校验，不改记录、不并入案例。用法：

    python tools/check_expansion_records.py \\
        --manifest .verify/crosscheck-stage/manifest.json \\
        --records-dir docs/crosscheck-runs/expansion-2027-02-01
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from assertboard import harden_stdio_encoding  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    VALID_VERDICTS,
    assertion_spec_sha256,
    build_blind_digest,
    canonical_reviewer_name,
    prompt_fingerprint,
)
from assertboard.engine import load_assertions  # noqa: E402
from assertboard.llm.preflight import PROBE_PROMPT_VERSION  # noqa: E402
from assertboard.llm.provider import sanitize_base_url  # noqa: E402


def _no_surrogates(s: str) -> str:
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", errors="replace").decode("utf-8")


def _safe_str(value: Any) -> str:
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"
    return _no_surrogates(s)


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return repr(_safe_str(value))


def _clean_err(e: Any) -> str:
    return _safe_str(e)


def _clean_errs(errs: Any) -> list[str]:
    if not isinstance(errs, list):
        return [_clean_err(errs)]
    return [_clean_err(e) for e in errs]


def _clean_json_strings(value: Any, depth: int = 0) -> Any:
    if depth > 40:
        return value
    if isinstance(value, str):
        return _no_surrogates(value)
    if isinstance(value, dict):
        return {
            (_no_surrogates(k) if isinstance(k, str) else k): _clean_json_strings(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_clean_json_strings(x, depth + 1) for x in value]
    return value


def _write_json_atomic(path: Path, payload: Any) -> None:
    """阶段 4 报告原子写入，失败时保留旧报告并清理临时文件。"""
    import tempfile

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
            json.dump(_clean_json_strings(payload), f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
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


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _load_json(path: Path) -> Any:
    if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
        raise ValueError(f"JSON 路径必须是非空字符串或路径对象，实际 {_safe_repr(path)}")
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=_unique_json_fields)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _valid_hex(value: Any, length: int) -> bool:
    if not isinstance(value, str) or len(value) != length:
        return False
    return all(c in "0123456789abcdef" for c in value.lower())


_WINDOWS_RESERVED_STEMS = {
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"COM{i}" for i in range(10)),
    *(f"LPT{i}" for i in range(10)),
}


def case_name_problem(case: Any) -> str | None:
    """案例目录名的安全约束：防盘符/NTFS ADS 冒号逃逸、控制字符、首尾空白/尾随点别名、
    Windows 保留设备名（CON/NUL/COM1 等）及超长目录名（MAX_PATH 风险）。合法返回 None。
    """
    if not isinstance(case, str) or not case:
        return "case 必须是非空字符串"
    if any(sep in case for sep in ("/", "\\")) or case in (".", ".."):
        return "case 必须是单级案例目录名"
    if case != case.strip() or case.endswith("."):
        return "case 不得含首尾空白或尾随点（Windows 目录名归一化会产生别名）"
    if ":" in case:
        return "case 不得包含冒号（避免盘符相对路径或 NTFS ADS 数据流）"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in case):
        return "case 不得包含控制字符"
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in case):
        return "case 不得包含孤立代理字符"
    if len(case) > 100:
        return "case 长度不得超过 100 个字符（避免 Windows MAX_PATH 超限）"
    stem = case.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_STEMS:
        return f"case 不得使用 Windows 保留设备名: {stem}"
    return None


def _verify_manifest_unchecked(manifest_path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """读取 manifest 并核对每个 staged 断言集存在且 sha256 未变。"""
    errors: list[str] = []
    try:
        manifest_path = Path(manifest_path)
        manifest = _load_json(manifest_path)
    except FileNotFoundError:
        return None, [f"manifest 不存在: {manifest_path}"]
    except (OSError, UnicodeDecodeError, ValueError, TypeError, RecursionError) as exc:
        return None, [f"manifest 不可读或不是合法 JSON: {exc}"]
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("schema")) is not int
        or manifest.get("schema") != 1
    ):
        return None, ["manifest 顶层必须是 schema=1 的对象"]
    reviewers = manifest.get("reviewers")
    if (
        not isinstance(reviewers, list)
        or len(reviewers) < 2
        or not all(isinstance(r, str) and "/" in r for r in reviewers)
    ):
        errors.append("manifest.reviewers 必须是至少 2 个 '厂商/模型' 标识")
    elif len(set(reviewers)) != len(reviewers):
        errors.append("manifest.reviewers 存在重复复核员")
    elif any(not all(part.strip() for part in r.split("/", 1)) for r in reviewers):
        errors.append("manifest.reviewers 每项都必须是 '厂商/模型'（两侧非空）")
    elif len({canonical_reviewer_name(r) for r in reviewers}) != len(reviewers):
        errors.append("manifest.reviewers 存在规范化后重复的复核员")
    targets = manifest.get("targets")
    if not isinstance(targets, list) or not targets:
        return None, errors + ["manifest.targets 必须是非空数组"]

    base = manifest_path.parent
    base_resolved = base.resolve()
    seen_cases: set[str] = set()
    seen_candidate_ids: set[str] = set()
    seen_assertion_files: dict[Path, str] = {}
    staged_by_case: dict[str, dict[str, Any]] = {}
    total_candidates = 0
    for target in targets:
        if not isinstance(target, dict):
            errors.append("manifest.targets 存在非对象条目")
            continue
        raw_case = target.get("case")
        if not isinstance(raw_case, str) or not raw_case.strip():
            errors.append("manifest.targets 的 case 必须是非空字符串")
            continue
        case = raw_case
        if any(sep in case for sep in ("/", "\\")) or case in (".", ".."):
            errors.append(f"{case}: case 必须是单级案例目录名")
            continue
        extra_case_err = case_name_problem(case)
        if extra_case_err is not None:
            errors.append(f"{case}: {extra_case_err}")
            continue
        if case in seen_cases:
            errors.append(f"{case}: manifest 中重复出现同一案例")
        seen_cases.add(case)
        raw_af = target.get("assertions_file")
        if not isinstance(raw_af, str) or not raw_af.strip():
            errors.append(f"{case}: assertions_file 必须是非空字符串")
            continue
        afile = (base / raw_af).resolve()
        try:
            afile.relative_to(base_resolved)
        except ValueError:
            errors.append(f"{case}: assertions_file 不得越出 manifest 所在目录: {raw_af}")
            continue
        prior_case = seen_assertion_files.get(afile)
        if prior_case is not None and prior_case != case:
            errors.append(
                f"{case}: assertions_file 与案例 {prior_case} 重复指向同一文件: {raw_af}"
            )
        seen_assertion_files[afile] = case
        if not afile.is_file():
            errors.append(f"{case}: staged 断言集不存在: {afile}")
            continue
        try:
            actual = _sha256_file(afile)
        except OSError as exc:
            errors.append(f"{case}: staged 断言集不可读: {exc}")
            continue
        if actual != target.get("assertions_sha256"):
            errors.append(
                f"{case}: staged 断言集 sha256 与 manifest 不一致"
                f"（manifest={target.get('assertions_sha256')} 实算={actual}）"
            )
        try:
            staged_doc = _load_json(afile)
            raw_assertions = (
                staged_doc.get("assertions") if isinstance(staged_doc, dict) else None
            )
            if not isinstance(raw_assertions, list):
                raise TypeError("staged 断言集缺少 assertions 数组")
            staged_by_case[case] = {
                str(a.get("id", "")): a
                for a in raw_assertions
                if isinstance(a, dict)
            }
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError, RecursionError):
            pass  # sha/内容校验步骤会报告具体错误；这里只缺候选新鲜度比对
        ids = target.get("candidate_ids")
        if not isinstance(ids, list) or not ids:
            errors.append(f"{case}: candidate_ids 必须是非空数组")
        elif any(not isinstance(i, str) or not i.strip() for i in ids):
            errors.append(f"{case}: candidate_ids 每项必须是非空字符串")
        elif len(set(ids)) != len(ids):
            errors.append(f"{case}: candidate_ids 存在重复")
        else:
            total_candidates += len(ids)
            for cid in ids:
                if cid in seen_candidate_ids:
                    errors.append(f"{case}: 候选 ID 在 manifest 中跨案例重复: {cid}")
                seen_candidate_ids.add(cid)

    summary = manifest.get("summary")
    if summary is not None:
        if not isinstance(summary, dict):
            errors.append("manifest.summary 必须是对象")
        elif isinstance(reviewers, list) and reviewers and len(reviewers) >= 2:
            n_reviewers = len(reviewers)
            expected_summary = {
                "cases": len(targets),
                "candidates": total_candidates,
                "base_calls": total_candidates * n_reviewers,
                "worst_case_calls_with_conflict_recheck": total_candidates * n_reviewers * 2,
                "preflight_calls": n_reviewers,
            }
            for key, expected in expected_summary.items():
                if key in summary and (
                    type(summary[key]) is not int or summary[key] != expected
                ):
                    errors.append(
                        f"manifest.summary.{key} 与实算不一致"
                        f"（manifest={summary[key]!r} 实算={expected}）"
                    )

    # 候选档案漂移守卫：staged 后若 candidates.json 被改，盲审对象已变化，必须重新暂存与盲审
    source = manifest.get("source_candidates")
    if source is not None and (not isinstance(source, str) or not source.strip()):
        errors.append("manifest.source_candidates 必须是非空路径字符串")
    elif isinstance(source, str) and source:
        src_path = Path(source)
        if not src_path.is_absolute():
            src_path = base / src_path
        cand_doc: Any = None
        if not src_path.is_file():
            errors.append(f"manifest.source_candidates 候选档案不存在: {src_path}")
        else:
            try:
                cand_doc = _load_json(src_path)
            except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
                errors.append(f"manifest.source_candidates 候选档案不可读: {src_path}: {exc}")
        if isinstance(cand_doc, dict):
            archive_cases: dict[str, dict[str, Any]] = {}
            raw_targets = cand_doc.get("targets")
            if raw_targets is not None and not isinstance(raw_targets, list):
                errors.append("manifest.source_candidates 的 targets 必须是数组")
            for ct in raw_targets if isinstance(raw_targets, list) else []:
                if isinstance(ct, dict):
                    raw_as = ct.get("assertions")
                    archive_cases[str(ct.get("case", ""))] = {
                        str(a.get("id", "")): a
                        for a in (raw_as if isinstance(raw_as, list) else [])
                        if isinstance(a, dict)
                    }
            for target in targets:
                if not isinstance(target, dict):
                    continue
                case = str(target.get("case", ""))
                staged_map = staged_by_case.get(case)
                ids = target.get("candidate_ids")
                if staged_map is None or not isinstance(ids, list):
                    continue
                for raw_cid in ids:
                    cid = str(raw_cid)
                    current = archive_cases.get(case, {}).get(cid)
                    if current is None:
                        errors.append(
                            f"{case}/{cid}: 当前候选档案已无此候选，"
                            "请重新 --stage-dir 并重跑盲审"
                        )
                    elif staged_map.get(cid) != current:
                        errors.append(
                            f"{case}/{cid}: staged 候选定义与当前候选档案不一致，"
                            "请重新 --stage-dir 并重跑盲审"
                        )
    return manifest, errors


def verify_manifest(manifest_path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """读取并校验 manifest，返回清洗过孤立代理的错误列表（保证可 UTF-8 编码）。"""
    manifest, errs = _verify_manifest_unchecked(manifest_path)
    return manifest, _clean_errs(errs)


def _has_nonfinite_float(value: Any, depth: int = 0) -> bool:
    if isinstance(value, float):
        return not math.isfinite(value)
    if depth >= 8:
        return isinstance(value, (dict, list, tuple))
    if isinstance(value, dict):
        return any(_has_nonfinite_float(v, depth + 1) for v in value.values())
    if isinstance(value, list):
        return any(_has_nonfinite_float(v, depth + 1) for v in value)
    return False


def _usage_has_bad_values(value: Any, depth: int = 0) -> bool:
    """usage 仅允许有限数值或嵌套数值对象（与 sanitize_usage / ReviewOutcome.from_dict 对齐）。"""
    if isinstance(value, dict):
        if depth > 8:
            return True
        for k, v in value.items():
            if not isinstance(k, str) or _usage_has_bad_values(v, depth + 1):
                return True
        return False
    if type(value) is int:
        return value.bit_length() > 4096
    if isinstance(value, float):
        return not math.isfinite(value)
    return True


def review_call_defect_reason(c: dict[str, Any]) -> str | None:
    """``ok=True`` 且未落入 skipped/quota 桶的槽位字段级硬缺陷检查（与 ``_slot_counts`` 共享）。

    可选字段仅在存在时校验类型，兼容精简合成夹具与 ``ReviewOutcome.to_dict`` 落盘形态。
    """
    if not isinstance(c, dict):
        return "槽位记录必须是 JSON 对象"
    if "error" in c and not isinstance(c.get("error"), str):
        return "error 必须是字符串"
    if str(c.get("error") or "").strip():
        return "ok=true 的调用不应带有非空 error"
    if "quota_exhausted" in c and type(c.get("quota_exhausted")) is not bool:
        return "quota_exhausted 必须是布尔值"
    if "conflict_recheck_error" in c and not isinstance(c.get("conflict_recheck_error"), str):
        return "conflict_recheck_error 必须是字符串"
    if (
        str(c.get("conflict_recheck_error") or "").strip()
        and c.get("conflict_recheck_pending") is not True
        and c.get("reason_conflict") is not True
    ):
        return "conflict_recheck_error 非空但矛盾复核状态不一致"
    if "previous_errors" in c and (
        not isinstance(c.get("previous_errors"), list)
        or not all(isinstance(x, str) for x in c.get("previous_errors"))
    ):
        return "previous_errors 必须是字符串数组"
    if "usage" in c and not isinstance(c.get("usage"), dict):
        return "usage 必须是对象"
    if isinstance(c.get("usage"), dict) and _usage_has_bad_values(c.get("usage")):
        return "usage 值必须是有限数值或嵌套对象（不含非数值/布尔/超大整数）"
    if "elapsed_ms" in c and (
        type(c.get("elapsed_ms")) is not int or c.get("elapsed_ms") < 0
    ):
        return "elapsed_ms 必须是非负整数"
    if "attempts" in c and (type(c.get("attempts")) is not int or c.get("attempts") < 1):
        return "attempts 在 ok=true 调用中必须是 >=1 的整数（零尝试说明未发起模型请求）"
    if "reused" in c and type(c.get("reused")) is not bool:
        return "reused 必须是布尔值"
    if "skipped_reason" in c and not isinstance(c.get("skipped_reason"), str):
        return "skipped_reason 必须是字符串"
    if "reason" in c:
        reason_val = c.get("reason")
        if not isinstance(reason_val, str) or not reason_val.strip():
            return "reason 必须是非空白字符串"
    if "confidence" in c and (
        not isinstance(c.get("confidence"), str)
        or c.get("confidence") not in ("high", "medium", "low", "unknown")
    ):
        return "confidence 必须是 high/medium/low/unknown 之一"
    if "conflict_hint" in c and not isinstance(c.get("conflict_hint"), str):
        return "conflict_hint 必须是字符串"
    ci_val = c.get("conflict_initial")
    if isinstance(ci_val, dict):
        ci_verdict = ci_val.get("verdict")
        if ci_verdict is not None and ci_verdict not in VALID_VERDICTS:
            return "conflict_initial.verdict 取值非法"
        ci_reason = ci_val.get("reason")
        if "reason" in ci_val and not isinstance(ci_reason, str):
            return "conflict_initial.reason 必须是字符串"
        if "confidence" in ci_val and (
            not isinstance(ci_val.get("confidence"), str)
            or ci_val.get("confidence") not in ("high", "medium", "low", "unknown")
        ):
            return "conflict_initial.confidence 取值非法"
        if "conflict_hint" in ci_val and not isinstance(ci_val.get("conflict_hint"), str):
            return "conflict_initial.conflict_hint 必须是字符串"
    return None


def verify_preflight(
    preflight_path: Path,
    expected_reviewers: list[str],
    *,
    expected_base_urls: dict[str, str] | None = None,
) -> list[str]:
    errs = _verify_preflight_unchecked(
        preflight_path, expected_reviewers, expected_base_urls=expected_base_urls
    )
    return _clean_errs(errs)


def _verify_preflight_unchecked(
    preflight_path: Path,
    expected_reviewers: list[str],
    *,
    expected_base_urls: dict[str, str] | None = None,
) -> list[str]:
    """校验预检归档：复核员在结果中全部 ok，且无配额/限流/非模型回复异常。

    ``expected_base_urls`` 缺省为 ``None``（纯历史归档校验，不依赖当前 shell 环境变量）；
    传入 ``{reviewer: 当前环境 base_url}`` 时额外要求预检条目记录了 ``base_url``
    且与当前环境一致，防止预检后改换网关/中转站导致未预检端点直接跑大批预算。
    """
    try:
        data = _load_json(preflight_path)
    except FileNotFoundError:
        return [f"预检文件不存在: {preflight_path}"]
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        return [f"预检文件不可读或不是合法 JSON: {exc}"]
    if not isinstance(data, dict):
        return ["预检文件顶层必须是 JSON 对象"]
    if data.get("mode") == "offline_config_check":
        return [
            "该文件是 --check-config 的离线配置检查报告（mode=offline_config_check，未发送任何真实请求），"
            "不是真实预检归档；请先不带 --check-config 运行 probe-reviewers 生成预检 JSON"
        ]
    errors: list[str] = []
    exp_rv_ok = (
        isinstance(expected_reviewers, list)
        and len(expected_reviewers) > 0
        and all(isinstance(r, str) and r.strip() for r in expected_reviewers)
    )
    if not exp_rv_ok:
        errors.append(
            "expected_reviewers 必须是非空非空白复核员字符串列表（空列表拒绝真空通过）"
        )
    elif len(set(expected_reviewers)) != len(expected_reviewers):
        errors.append("expected_reviewers 存在重复复核员")
    elif len({canonical_reviewer_name(r) for r in expected_reviewers}) != len(expected_reviewers):
        errors.append("expected_reviewers 存在规范化后重复的复核员")
    exp_rv_lookup: list[str] = (
        [canonical_reviewer_name(r) for r in expected_reviewers if isinstance(r, str)]
        if isinstance(expected_reviewers, list)
        else []
    )
    exp_bu_norm: dict[str, Any] = {}
    if expected_base_urls is not None:
        if not isinstance(expected_base_urls, dict):
            errors.append("expected_base_urls 必须是 dict 或 None")
        else:
            for _bk, _bv in expected_base_urls.items():
                if isinstance(_bk, str):
                    exp_bu_norm[canonical_reviewer_name(_bk)] = _bv
            if isinstance(expected_reviewers, list):
                for rv_b in expected_reviewers:
                    if not isinstance(rv_b, str) or not rv_b:
                        continue
                    eu_b = expected_base_urls.get(rv_b)
                    if eu_b is None and canonical_reviewer_name(rv_b) in exp_bu_norm:
                        eu_b = exp_bu_norm[canonical_reviewer_name(rv_b)]
                    if not isinstance(eu_b, str) or not eu_b.strip():
                        errors.append(
                            f"expected_base_urls 缺少复核员 {rv_b} 的有效 base_url 绑定"
                        )
    if "timeout" in data:
        to_v = data.get("timeout")
        to_bad = isinstance(to_v, bool) or not isinstance(to_v, (int, float)) or to_v <= 0
        if not to_bad:
            try:
                to_bad = not math.isfinite(to_v)
            except OverflowError:
                to_bad = True
        if to_bad:
            errors.append(f"预检 timeout 必须是有限正数: {to_v!r}")
    if "max_tokens" in data:
        mt_v = data.get("max_tokens")
        if type(mt_v) is not int or mt_v <= 0:
            errors.append(f"预检 max_tokens 必须是正整数: {mt_v!r}")
    if data.get("probe_version") != PROBE_PROMPT_VERSION:
        errors.append(
            f"预检版本不一致: {data.get('probe_version')!r} != {PROBE_PROMPT_VERSION!r}"
        )
    if data.get("ok") is not True:
        errors.append("预检总状态 ok 不为 true")
    if data.get("failed") is not None and (
        type(data.get("failed")) is not int or data.get("failed") != 0
    ):
        errors.append(f"预检存在失败项或 failed 非整数 0: failed={data.get('failed')!r}")
    if data.get("failed") is None:
        errors.append("预检缺少 failed 字段（必须为整数 0）")
    qe_top = data.get("quota_exhausted")
    if qe_top is not None and not isinstance(qe_top, list):
        errors.append(f"预检余额/配额不足字段 quota_exhausted 异常: {qe_top!r}")
    elif qe_top:
        errors.append(f"预检报告余额/配额不足: {qe_top}")
    rl_top = data.get("rate_limited")
    if rl_top is not None and not isinstance(rl_top, list):
        errors.append(f"预检速率限流字段 rate_limited 异常: {rl_top!r}")
    elif rl_top:
        errors.append(f"预检报告存在速率限流复核员: {rl_top}")
    nr_top = data.get("non_retryable")
    if nr_top is not None and not isinstance(nr_top, list):
        errors.append(f"预检不可重试错误字段 non_retryable 异常: {nr_top!r}")
    elif nr_top:
        errors.append(f"预检报告存在不可重试请求错误复核员: {nr_top}")
    suspect_top = data.get("suspect_non_model_reply")
    if suspect_top is not None and not isinstance(suspect_top, list):
        errors.append(f"预检非模型回复字段 suspect_non_model_reply 异常: {suspect_top!r}")
    elif suspect_top:
        errors.append(f"预检报告存在疑似网关错误页/非模型回复的复核员: {suspect_top}")
    results = data.get("results")
    if not isinstance(results, list):
        errors.append("预检 results 必须是数组")
        results = []
    by_reviewer: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(results):
        reviewer = item.get("reviewer") if isinstance(item, dict) else None
        if not isinstance(reviewer, str) or not reviewer:
            errors.append(f"预检 results[{idx}] 缺少合法 reviewer")
            continue
        reviewer_key = canonical_reviewer_name(reviewer)
        if reviewer_key in by_reviewer:
            errors.append(f"预检结果重复列出复核员: {reviewer}")
        by_reviewer[reviewer_key] = item
        if reviewer_key not in exp_rv_lookup:
            errors.append(f"预检结果含期望之外的复核员: {reviewer}")
        if type(item.get("ok")) is not bool:
            errors.append(f"预检复核员 {reviewer} 的 ok 字段必须是布尔值")
        if item.get("ok") is True and item.get("error"):
            errors.append(f"预检复核员 {reviewer} 标记 ok 但同时携带 error: {item.get('error')!r}")
        if item.get("ok") is True and (
            item.get("quota_exhausted")
            or item.get("rate_limited")
            or item.get("non_retryable")
            or item.get("suspect_non_model_reply")
        ):
            errors.append(
                f"预检复核员 {reviewer} 标记 ok 但同时携带异常标记（欠费/限流/不可重试/非模型回复）"
            )
        if item.get("ok") is True and "usage" in item:
            u_val = item.get("usage")
            if not isinstance(u_val, dict) or _usage_has_bad_values(u_val):
                errors.append(f"预检复核员 {reviewer} 的 usage 必须是对象且不含非有限数值")
        if "base_url" in item:
            b_val = item.get("base_url")
            if not isinstance(b_val, str) or not b_val.strip():
                errors.append(f"预检复核员 {reviewer} 的 base_url 必须是非空字符串: {b_val!r}")
            elif sanitize_base_url(b_val) != b_val:
                errors.append(
                    f"预检复核员 {reviewer} 的 base_url 未规范化或含凭据/查询参数: {b_val!r}"
                )
        if "base_url_host" in item and not isinstance(item.get("base_url_host"), str):
            errors.append(f"预检复核员 {reviewer} 的 base_url_host 必须是字符串")
    if "probed" in data and (
        type(data.get("probed")) is not int or data.get("probed") != len(results)
    ):
        errors.append(
            f"预检 probed 与 results 数量不一致（probed={data.get('probed')!r} "
            f"results={len(results)}）"
        )
    if "passed" in data:
        actual_passed = sum(
            1 for item in results if isinstance(item, dict) and item.get("ok") is True
        )
        if type(data.get("passed")) is not int or data.get("passed") != actual_passed:
            errors.append(
                f"预检 passed 与 results 不一致（passed={data.get('passed')!r} "
                f"实算={actual_passed}）"
            )
    for rv in exp_rv_lookup:
        if not isinstance(rv, str):
            continue
        item = by_reviewer.get(rv)
        if item is None:
            errors.append(f"预检结果缺少复核员: {rv}")
        elif item.get("ok") is not True:
            errors.append(f"预检未通过: {rv}（{item.get('error') or '无错误信息'}）")
        elif item.get("quota_exhausted"):
            errors.append(f"预检疑似余额/配额不足: {rv}")
        elif item.get("ok") is True and isinstance(expected_base_urls, dict):
            exp_u = expected_base_urls.get(rv)
            if exp_u is None and rv in exp_bu_norm:
                exp_u = exp_bu_norm[rv]
            if isinstance(exp_u, str) and exp_u:
                got_b = item.get("base_url")
                if not isinstance(got_b, str) or not got_b.strip():
                    errors.append(
                        f"预检复核员 {rv} 缺少 base_url 端点绑定字段（旧版预检归档），"
                        "请重新运行 probe-reviewers 以绑定当前环境端点"
                    )
                else:
                    clean_exp = sanitize_base_url(exp_u)
                    if got_b != clean_exp:
                        errors.append(
                            f"预检复核员 {rv} 的端点与当前环境不一致（预检 {got_b} != 当前 {clean_exp}），"
                            "base_url 环境变量或网关已变更，请重新运行 probe-reviewers"
                            "（或在确认无需重检时显式传 --allow-endpoint-drift）"
                        )
    return errors


def verify_records(
    manifest_path: Path,
    records_dir: Path,
    preflight_path: Path | None = None,
    *,
    verify_digest: bool = False,
    repo_root: Path | None = None,
    min_reviewers: int | None = None,
) -> tuple[dict[str, Any], list[str]]:
    kw: dict[str, Any] = {"verify_digest": verify_digest, "repo_root": repo_root}
    if min_reviewers is not None:
        kw["min_reviewers"] = min_reviewers
    report, errs = _verify_records_unchecked(
        manifest_path, records_dir, preflight_path, **kw
    )
    if isinstance(report, dict):
        for t in report.get("targets", []):
            if isinstance(t, dict) and isinstance(t.get("errors"), list):
                t["errors"] = _clean_errs(t["errors"])
            if isinstance(t, dict) and isinstance(t.get("non_quorum_slots"), list):
                t["non_quorum_slots"] = _clean_errs(t["non_quorum_slots"])
    return report, _clean_errs(errs)


def _verify_records_unchecked(
    manifest_path: Path,
    records_dir: Path,
    preflight_path: Path | None = None,
    *,
    verify_digest: bool = False,
    repo_root: Path | None = None,
    min_reviewers: int | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """校验全部案例记录（可选同时校验预检归档）；返回 (报告, 错误列表)。"""
    manifest, errors = verify_manifest(manifest_path)
    report: dict[str, Any] = {
        "schema": 1,
        "manifest": str(manifest_path),
        "records_dir": str(records_dir),
        "preflight": None,
        "coverage_status": "staged_not_merged",
        "summary": {
            "cases": 0,
            "cases_complete": 0,
            "cases_incomplete": 0,
            "expected_calls": 0,
            "ok_calls": 0,
            "missing_calls": 0,
            "failed_calls": 0,
            "all_complete": False,
        },
        "targets": [],
    }
    if manifest is None or not isinstance(manifest.get("targets"), list):
        return report, errors

    if not isinstance(records_dir, (str, os.PathLike)) or not str(records_dir).strip():
        return report, errors + [f"records_dir 必须是非空路径字符串或路径对象: {records_dir!r}"]
    if repo_root is not None and not isinstance(repo_root, (str, os.PathLike)):
        return report, errors + [f"repo_root 必须是路径或 None: {repo_root!r}"]
    if min_reviewers is not None and (type(min_reviewers) is not int or min_reviewers < 3):
        return report, errors + [f"min_reviewers 必须是 >=3 的整数或 None，实际 {min_reviewers!r}"]
    manifest_path = Path(manifest_path)
    records_dir = Path(records_dir)
    repo_root_dir = (
        Path(repo_root) if isinstance(repo_root, (str, os.PathLike)) else (repo_root or ROOT)
    )
    raw_manifest_reviewers = manifest.get("reviewers")
    expected_reviewers = (
        [canonical_reviewer_name(r) for r in raw_manifest_reviewers if isinstance(r, str)]
        if isinstance(raw_manifest_reviewers, list)
        else []
    )
    if min_reviewers is not None and min_reviewers > len(expected_reviewers):
        return report, errors + [
            f"min_reviewers={min_reviewers} 超过 manifest 复核员数 {len(expected_reviewers)}"
        ]
    if preflight_path is not None:
        pf_errors = verify_preflight(preflight_path, expected_reviewers)
        report["preflight"] = {
            "path": str(preflight_path),
            "ok": not pf_errors,
            "errors": pf_errors,
        }
        errors.extend(f"preflight: {e}" for e in pf_errors)
    base = manifest_path.parent
    target_reports: list[dict[str, Any]] = []
    total_expected = total_ok = total_missing = total_failed = 0
    complete_cases = 0
    strict_complete_cases = 0

    for target in manifest["targets"]:
        if not isinstance(target, dict):
            continue
        case = str(target.get("case", ""))
        raw_candidate_ids = target.get("candidate_ids")
        candidate_ids = (
            [str(i) for i in raw_candidate_ids]
            if isinstance(raw_candidate_ids, list)
            else []
        )
        case_errors: list[str] = []
        record_path = records_dir / f"{case}.record.json"
        expected_calls = len(candidate_ids) * len(expected_reviewers)
        total_expected += expected_calls
        missing_calls = 0
        failed_calls = 0
        ok_calls = 0
        record_reviewers: list[str] = []
        cand_ok_counts: dict[str, int] = {cid: 0 for cid in candidate_ids}
        cand_slot_errs: dict[str, list[str]] = {cid: [] for cid in candidate_ids}
        non_quorum_slots: list[str] = []

        if not record_path.is_file():
            case_errors.append(f"缺少记录文件: {record_path}")
            missing_calls = expected_calls
        else:
            try:
                record = _load_json(record_path)
            except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
                record = None
                case_errors.append(f"记录不可读或不是合法 JSON: {exc}")
            if record is not None:
                if not isinstance(record, dict):
                    case_errors.append("记录顶层必须是 JSON 对象")
                    record = None
            if isinstance(record, dict):
                raw_reviewers = record.get("reviewers")
                if not isinstance(raw_reviewers, list) or not all(
                    isinstance(r, str) for r in raw_reviewers
                ):
                    case_errors.append("reviewers 必须是复核员标识字符串数组")
                    record_reviewers = []
                else:
                    record_reviewers = [canonical_reviewer_name(r) for r in raw_reviewers]
                if record.get("mode") != "live":
                    case_errors.append(f"mode 必须为 live，实际 {record.get('mode')!r}")
                if record.get("blind") is not True:
                    case_errors.append("blind 必须为 true（阶段 4 统一盲审）")
                cr_policy = record.get("conflict_recheck")
                if cr_policy is not None and (
                    not isinstance(cr_policy, dict) or cr_policy.get("mode") != "live"
                ):
                    case_errors.append(
                        f"conflict_recheck 策略字段非法或未处于 live 模式: {cr_policy!r}"
                    )
                if "call_budget" in record and not isinstance(record.get("call_budget"), dict):
                    case_errors.append("call_budget 若存在必须是对象")
                for cb_key in ("quota_circuit_breaker", "request_circuit_breaker"):
                    cb_val = record.get(cb_key)
                    if cb_key in record and (
                        not isinstance(cb_val, dict)
                        or ("triggered" in cb_val and type(cb_val.get("triggered")) is not bool)
                    ):
                        case_errors.append(f"{cb_key} 必须是含布尔 triggered 的对象")
                if record.get("case") != case:
                    case_errors.append(f"case 不一致: {record.get('case')!r} != {case!r}")
                if record.get("prompt_version") != BLIND_PROMPT_VERSION:
                    case_errors.append(
                        f"提示词版本不一致: {record.get('prompt_version')!r} "
                        f"!= {BLIND_PROMPT_VERSION!r}"
                    )
                expected_prompt_sha = prompt_fingerprint(blind=True)
                if record.get("prompt_sha256") != expected_prompt_sha:
                    case_errors.append(
                        "提示词指纹不一致"
                        f"（record={record.get('prompt_sha256')!r} "
                        f"期望={expected_prompt_sha!r}）"
                    )
                afile = base / str(target.get("assertions_file", ""))
                if verify_digest:
                    try:
                        meta_for_digest, _a = load_assertions(str(afile))
                        case_dir = repo_root_dir / "cases" / case
                        digest_text = build_blind_digest(
                            str(case_dir),
                            meta_for_digest.get("project")
                            if isinstance(meta_for_digest, dict)
                            else None,
                        )
                        expected_digest = hashlib.sha256(
                            digest_text.encode("utf-8")
                        ).hexdigest()[:16]
                    except Exception as exc:  # noqa: BLE001 - 给出可读原因
                        case_errors.append(
                            f"计算盲审摘要指纹失败: {type(exc).__name__}: {exc}"
                        )
                        expected_digest = None
                    if (
                        expected_digest is not None
                        and record.get("digest_sha256") != expected_digest
                    ):
                        case_errors.append(
                            "盲审摘要指纹与当前工程摘要不一致"
                            f"（record={record.get('digest_sha256')!r} "
                            f"实算={expected_digest}）"
                        )
                if not _valid_hex(record.get("digest_sha256"), 16):
                    case_errors.append("缺少合法 digest_sha256（盲审摘要指纹）")
                if record.get("assertions_sha256") != target.get("assertions_sha256"):
                    case_errors.append(
                        "assertions_sha256 与 manifest 不一致"
                        f"（record={record.get('assertions_sha256')!r} "
                        f"manifest={target.get('assertions_sha256')!r}）"
                    )
                _af_manifest_str = str(target.get("assertions_file") or "")
                # study["assertion_file"] 落盘为 os.path.basename（crosscheck.py），
                # 故允许与 manifest 原串或其文件名匹配；内容身份由上方 assertions_sha256 严格绑定。
                _af_expected_name = Path(_af_manifest_str.replace("\\", "/")).name
                _rec_af = record.get("assertion_file")
                if (
                    not isinstance(_rec_af, str)
                    or _rec_af not in (_af_manifest_str, _af_expected_name)
                ):
                    case_errors.append(
                        "assertion_file 与 manifest 不一致"
                        f"（record={record.get('assertion_file')!r} "
                        f"manifest={target.get('assertions_file')!r}）"
                    )
                reviewed_ids = record.get("reviewed_ids")
                if not isinstance(reviewed_ids, list):
                    case_errors.append("缺少 reviewed_ids 数组（本轮实际复核的断言 ID）")
                elif not all(isinstance(i, str) for i in reviewed_ids):
                    case_errors.append("reviewed_ids 每项必须是字符串")
                else:
                    # 与下方 reviewers 的集合口径一致：核对覆盖的候选 ID 集合完整且无重复即可，
                    # 不强制排列顺序与 manifest.candidate_ids 相同（study["items"] 顺序来自
                    # select_results 的断言文件顺序；集合完全相同却仅因顺序不同判失败，会让
                    # --resume 每轮复用全部成功槽位却始终过不了门禁）。长度相等同时拦截重复项。
                    if set(reviewed_ids) != set(candidate_ids) or len(reviewed_ids) != len(candidate_ids):
                        case_errors.append(
                            "reviewed_ids 与 manifest.candidate_ids 不一致"
                            f"（record={reviewed_ids!r} manifest={candidate_ids!r}）"
                        )
                lacking_reviewers = [r for r in expected_reviewers if r not in record_reviewers]
                if lacking_reviewers:
                    case_errors.append(f"记录缺少复核员: {lacking_reviewers}")
                extra_reviewers = [r for r in record_reviewers if r not in expected_reviewers]
                if extra_reviewers:
                    case_errors.append(f"记录含 manifest 之外的复核员: {extra_reviewers}")
                if len(set(record_reviewers)) != len(record_reviewers):
                    case_errors.append("reviewers 存在重复条目")

                # 逐条候选核对规格指纹
                specs = record.get("assertion_specs_sha256")
                if not isinstance(specs, dict):
                    case_errors.append("缺少 assertion_specs_sha256（逐条断言规格指纹）")
                elif afile.is_file():
                    try:
                        _meta, assertions = load_assertions(str(afile))
                        amap = {a.id: a for a in assertions}
                        extra_specs = sorted(set(specs) - set(candidate_ids))
                        if extra_specs:
                            case_errors.append(
                                f"规格指纹含候选范围之外的 ID: {extra_specs}"
                            )
                        for cid in candidate_ids:
                            a = amap.get(cid)
                            if a is None:
                                case_errors.append(f"staged 断言集缺少候选 {cid}")
                                continue
                            expected_spec = assertion_spec_sha256(a)
                            if specs.get(cid) != expected_spec:
                                case_errors.append(
                                    f"{cid}: 规格指纹不一致（record={specs.get(cid)!r} "
                                    f"实算={expected_spec}）"
                                )
                    except Exception as exc:  # noqa: BLE001 - 校验器需给出可读原因
                        case_errors.append(f"读取 staged 断言集失败: {type(exc).__name__}: {exc}")

                calls = record.get("calls")
                by_slot: dict[tuple[str, str], dict[str, Any]] = {}
                slot_counts: dict[tuple[str, str], int] = {}
                unexpected_slots: list[tuple[str, str]] = []
                fresh_attempts = 0
                attempts_complete = True
                if isinstance(calls, list):
                    for idx, c in enumerate(calls):
                        if not isinstance(c, dict):
                            case_errors.append("calls 存在非对象条目")
                            continue
                        if not isinstance(c.get("assertion_id"), str) or not isinstance(
                            c.get("reviewer"), str
                        ):
                            case_errors.append(
                                f"calls[{idx}] assertion_id 与 reviewer 必须是字符串"
                            )
                            attempts_complete = False
                            continue
                        key = (c["assertion_id"], canonical_reviewer_name(c["reviewer"]))
                        attempts = c.get("attempts")
                        if (
                            not isinstance(attempts, int)
                            or isinstance(attempts, bool)
                            or attempts < 0
                        ):
                            attempts_complete = False
                            case_errors.append(
                                f"calls[{idx}] attempts 必须是非负整数，实际 {attempts!r}"
                            )
                        if not isinstance(c.get("reused"), bool):
                            attempts_complete = False
                            case_errors.append(
                                f"calls[{idx}] reused 必须是布尔值，实际 {c.get('reused')!r}"
                            )
                        elif c.get("reused") is False and isinstance(attempts, int) and not isinstance(attempts, bool):
                            fresh_attempts += attempts
                        slot_counts[key] = slot_counts.get(key, 0) + 1
                        if key[0] not in candidate_ids or key[1] not in expected_reviewers:
                            if key not in unexpected_slots:
                                unexpected_slots.append(key)
                            continue
                        by_slot[key] = c
                    for cid, rv in unexpected_slots:
                        case_errors.append(
                            f"{cid} × {rv}: 调用记录不在本轮候选/复核员范围内"
                        )
                else:
                    case_errors.append("缺少 calls 数组")

                for cid in candidate_ids:
                    for rv in expected_reviewers:
                        c = by_slot.get((cid, rv))
                        slot_err = ""
                        inc_missing = False
                        if c is None:
                            inc_missing = True
                            slot_err = f"{cid} × {rv}: 缺少调用记录"
                        elif slot_counts.get((cid, rv), 0) > 1:
                            slot_err = (
                                f"{cid} × {rv}: 调用记录重复 "
                                f"{slot_counts[(cid, rv)]} 次，无法确定哪次有效"
                            )
                        elif c.get("skipped_reason"):
                            slot_err = (
                                f"{cid} × {rv}: 被跳过（{c.get('skipped_reason')}）"
                            )
                        elif c.get("quota_exhausted"):
                            slot_err = f"{cid} × {rv}: 标记余额/配额不足"
                        elif c.get("ok") is not True:
                            slot_err = (
                                f"{cid} × {rv}: 调用失败（{c.get('error') or '无错误信息'}）"
                            )
                        else:
                            verdict = c.get("verdict")
                            if verdict not in VALID_VERDICTS:
                                slot_err = f"{cid} × {rv}: 结论非法 {verdict!r}"
                            elif (
                                "conflict_recheck_pending" in c
                                and type(c.get("conflict_recheck_pending")) is not bool
                            ):
                                slot_err = (
                                    f"{cid} × {rv}: conflict_recheck_pending 必须是布尔值"
                                )
                            elif "reason_conflict" in c and type(
                                c.get("reason_conflict")
                            ) is not bool:
                                slot_err = (
                                    f"{cid} × {rv}: reason_conflict 必须是布尔值"
                                )
                            else:
                                ci = c.get("conflict_initial")
                                defect = review_call_defect_reason(c)
                                if ci is not None and not isinstance(ci, dict):
                                    slot_err = (
                                        f"{cid} × {rv}: conflict_initial 必须是对象或 null"
                                    )
                                elif defect is not None:
                                    slot_err = f"{cid} × {rv}: {defect}"
                                elif c.get("conflict_recheck_pending") is True or (
                                    c.get("reason_conflict") is True
                                    and str(c.get("conflict_recheck_error") or "").strip()
                                ):
                                    slot_err = (
                                        f"{cid} × {rv}: 矛盾复核欠账未完成（初始 ok 但 recheck 未成功），"
                                        "须 --resume 补齐后再合并"
                                    )
                                elif c.get("reason_conflict") is True and not ci:
                                    slot_err = (
                                        f"{cid} × {rv}: 理由与结论矛盾但缺少澄清复核记录"
                                        "（conflict_initial 为空，疑似未开启 --conflict-recheck），"
                                        "须开启 --conflict-recheck 后 --resume 补做澄清"
                                    )
                        if not slot_err:
                            ok_calls += 1
                            cand_ok_counts[cid] = cand_ok_counts.get(cid, 0) + 1
                        elif inc_missing:
                            missing_calls += 1
                            if min_reviewers is None:
                                case_errors.append(slot_err)
                            else:
                                cand_slot_errs[cid].append(slot_err)
                        else:
                            failed_calls += 1
                            if min_reviewers is None:
                                case_errors.append(slot_err)
                            else:
                                cand_slot_errs[cid].append(slot_err)

                if min_reviewers is not None:
                    for cid in candidate_ids:
                        if cand_ok_counts.get(cid, 0) < min_reviewers:
                            case_errors.extend(cand_slot_errs.get(cid, []))
                            case_errors.append(
                                f"{cid}: 有效复核员 {cand_ok_counts.get(cid, 0)}/"
                                f"{len(expected_reviewers)} 低于法定阈值 min_reviewers={min_reviewers}"
                            )
                        else:
                            non_quorum_slots.extend(cand_slot_errs.get(cid, []))

                summary = record.get("summary")
                summary_keys = (
                    "reviewed",
                    "consensus",
                    "disputed",
                    "suspect",
                    "suspect_flagged",
                    "incomplete",
                    "failed",
                    "skipped",
                    "escalated",
                )
                if not isinstance(summary, dict):
                    case_errors.append("缺少 summary 对象（本轮汇总计数）")
                else:
                    bad_keys = [
                        k
                        for k in summary_keys
                        if not isinstance(summary.get(k), int)
                        or isinstance(summary.get(k), bool)
                        or summary.get(k) < 0
                    ]
                    if bad_keys:
                        case_errors.append(
                            f"summary 字段必须是非负整数: {bad_keys}"
                        )
                    else:
                        if summary["reviewed"] != len(candidate_ids):
                            case_errors.append(
                                "summary.reviewed 与候选数不一致"
                                f"（summary={summary['reviewed']} 候选={len(candidate_ids)}）"
                            )
                        outcomes = sum(
                            summary[k]
                            for k in (
                                "consensus",
                                "disputed",
                                "suspect",
                                "incomplete",
                                "failed",
                                "skipped",
                            )
                        )
                        if outcomes != summary["reviewed"]:
                            case_errors.append(
                                "summary 各结论计数之和与 reviewed 不一致"
                                f"（合计={outcomes} reviewed={summary['reviewed']}）"
                            )
                        if not summary["suspect"] <= summary["suspect_flagged"] <= summary["reviewed"]:
                            case_errors.append(
                                "summary.suspect_flagged 必须介于 suspect 与 reviewed 之间"
                            )
                        if summary["escalated"] > summary["reviewed"]:
                            case_errors.append(
                                "summary.escalated 不能大于 reviewed"
                            )

                real_calls = record.get("real_model_calls")
                if (
                    not isinstance(real_calls, int)
                    or isinstance(real_calls, bool)
                    or real_calls < 0
                ):
                    case_errors.append(
                        f"real_model_calls 必须是非负整数，实际 {real_calls!r}"
                    )
                elif attempts_complete and isinstance(calls, list) and real_calls != fresh_attempts:
                    case_errors.append(
                        "real_model_calls 与 calls 中未复用条目的 attempts 总和不一致"
                        f"（record={real_calls} 实算={fresh_attempts}）"
                    )

        total_ok += ok_calls
        total_missing += missing_calls
        total_failed += failed_calls
        if not case_errors and ok_calls == expected_calls:
            strict_complete_cases += 1
        complete = not case_errors and (
            ok_calls == expected_calls if min_reviewers is None else True
        )
        if complete:
            complete_cases += 1
        for e in case_errors:
            errors.append(f"{case}: {e}")
        t_report = {
            "case": case,
            "candidate_count": len(candidate_ids),
            "expected_reviewers": expected_reviewers,
            "record_reviewers": record_reviewers,
            "expected_calls": expected_calls,
            "ok_calls": ok_calls,
            "missing_calls": missing_calls,
            "failed_calls": failed_calls,
            "record": str(record_path),
            "ok": complete,
            "errors": case_errors,
        }
        if min_reviewers is not None:
            t_report["non_quorum_slots"] = non_quorum_slots
        target_reports.append(t_report)

    cases_total = len(target_reports)
    report["targets"] = target_reports
    summary_obj = {
        "cases": cases_total,
        "cases_complete": complete_cases,
        "cases_incomplete": cases_total - complete_cases,
        "expected_calls": total_expected,
        "ok_calls": total_ok,
        "missing_calls": total_missing,
        "failed_calls": total_failed,
        "all_complete": (
            strict_complete_cases == cases_total and cases_total > 0 and not errors
        ),
    }
    if min_reviewers is not None:
        summary_obj["min_reviewers"] = min_reviewers
        summary_obj["quorum_satisfied"] = (
            cases_total > 0 and complete_cases == cases_total and not errors
        )
    report["summary"] = summary_obj
    return report, errors


def _guard_json_output(
    json_path: str | None,
    *,
    manifest_path: Path,
    preflight_path: Path | None,
    records_dir: Path,
    root: Path,
) -> None:
    """拒绝把 ``--json`` 校验报告写到目录、cases/ 或任何输入/证据文件上。"""
    if not json_path:
        return
    if not isinstance(json_path, (str, os.PathLike)) or not str(json_path).strip():
        raise ValueError(f"--json 校验报告路径必须是非空字符串或路径对象: {_safe_repr(json_path)}")
    manifest_path = Path(manifest_path)
    records_dir = Path(records_dir)
    target = Path(json_path).resolve()
    if target.is_dir():
        raise ValueError(f"--json 校验报告路径是目录: {target}")
    protected: list[tuple[str, Path]] = [("--manifest", manifest_path.resolve())]
    if preflight_path is not None:
        protected.append(("--preflight", preflight_path.resolve()))
    mdoc: Any = None
    try:
        mdoc = _load_json(manifest_path)
    except (OSError, UnicodeDecodeError, ValueError):
        mdoc = None
    if isinstance(mdoc, dict):
        if isinstance(mdoc.get("targets"), list):
            for t in mdoc["targets"]:
                if not isinstance(t, dict):
                    continue
                cname = t.get("case")
                if isinstance(cname, str) and cname:
                    protected.append(
                        (
                            f"记录文件 {cname}.record.json",
                            (records_dir / f"{cname}.record.json").resolve(),
                        )
                    )
                raw_af = t.get("assertions_file")
                if isinstance(raw_af, str) and raw_af.strip():
                    protected.append(
                        ("staged 断言集文件", (manifest_path.parent / raw_af).resolve())
                    )
        src = mdoc.get("source_candidates")
        if isinstance(src, str) and src.strip():
            sp = Path(src)
            if not sp.is_absolute():
                sp = manifest_path.parent / sp
            protected.append(("source_candidates 候选档案", sp.resolve()))
    records_res = records_dir.resolve()
    if target.parent == records_res and target.name.endswith(".record.json"):
        raise ValueError(f"--json 不得覆盖记录归档槽位文件: {target}")
    for label, p in protected:
        if target == p:
            raise ValueError(
                f"--json 不得与 {label} 指向同一文件: {target}（会覆盖校验输入或证据文件）"
            )
    cases_root = (root / "cases").resolve()
    try:
        target.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"--json 校验报告不得写入 cases/ 目录内: {target}")


def main(argv: list[str] | None = None) -> int:
    harden_stdio_encoding()
    parser = argparse.ArgumentParser(description="校验阶段 4 扩面盲审记录完整性（离线）")
    parser.add_argument(
        "--manifest",
        default=".verify/crosscheck-stage/manifest.json",
        help="--stage-dir 生成的 manifest.json 路径",
    )
    parser.add_argument(
        "--records-dir",
        required=True,
        help="本轮 5 厂商记录目录（每个案例一个 <case>.record.json）",
    )
    parser.add_argument(
        "--preflight",
        help="可选：probe-reviewers 写入的预检 JSON；提供时校验 5 家复核员均 ready",
    )
    parser.add_argument("--json", help="把校验报告写入该路径")
    parser.add_argument(
        "--verify-digest",
        action="store_true",
        help="重算每个案例的盲审摘要指纹并与记录比对（需完整 cases 工程）",
    )
    parser.add_argument(
        "--repo-root",
        default=str(ROOT),
        help="仓库根目录（与 --verify-digest 搭配，测试可指定临时目录）",
    )
    parser.add_argument(
        "--min-reviewers",
        type=int,
        default=None,
        help="可选：每条候选至少需要的有效复核员人数（>=3）。缺省要求全员 ok=true；指定后未满足全员不计入 strict all_complete，但未达标候选仍判失败",
    )
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest).resolve()
    records_dir = Path(args.records_dir).resolve()
    preflight_path = Path(args.preflight).resolve() if args.preflight else None
    try:
        _guard_json_output(
            args.json,
            manifest_path=manifest_path,
            preflight_path=preflight_path,
            records_dir=records_dir,
            root=Path(args.repo_root).resolve(),
        )
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    try:
        vr_kw: dict[str, Any] = {
            "verify_digest": args.verify_digest,
            "repo_root": Path(args.repo_root).resolve(),
        }
        if args.min_reviewers is not None:
            vr_kw["min_reviewers"] = args.min_reviewers
        report, errors = verify_records(
            manifest_path,
            records_dir,
            preflight_path,
            **vr_kw,
        )
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"[FAIL] 校验执行失败: {type(exc).__name__}: {_safe_str(exc)}", file=sys.stderr)
        return 1
    if args.json:
        try:
            _write_json_atomic(Path(args.json), report)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            print(f"[FAIL] --json 校验报告写入失败: {_safe_str(exc)}", file=sys.stderr)
            return 1

    s = report.get("summary", {})
    for t in report.get("targets", []):
        status = "PASS" if t["ok"] else "FAIL"
        print(
            f"[{status}] {t['case']}: 候选 {t['candidate_count']} × 复核员 "
            f"{len(t['expected_reviewers'])} = {t['expected_calls']}；"
            f"ok={t['ok_calls']} missing={t['missing_calls']} failed={t['failed_calls']}"
        )
        for e in t["errors"][:8]:
            print(f"    - {e}")
        if len(t["errors"]) > 8:
            print(f"    ... 另有 {len(t['errors']) - 8} 条")
        nqs = t.get("non_quorum_slots") or []
        for e in nqs[:3]:
            print(f"    [未计入法定人数槽位] {e}")
        if len(nqs) > 3:
            print(f"    [未计入法定人数槽位] ... 另有 {len(nqs) - 3} 条（详见 --json 报告）")
    shown = {
        f"{t['case']}: {e}"
        for t in report.get("targets", [])
        for e in (t.get("errors") or [])
    }
    for e in errors[:20]:
        if e not in shown:
            print(f"[FAIL] {e}")
    if not errors:
        if args.min_reviewers is not None:
            nq_total = sum(len(t.get("non_quorum_slots") or []) for t in report.get("targets", []))
            print(
                f"EXPANSION_RECORDS_GUARD: PASS (mode=quorum, min_reviewers={args.min_reviewers}, "
                f"quorum_satisfied=True, strict_all_complete={s.get('all_complete')}, "
                f"ok_calls={s.get('ok_calls')}/{s.get('expected_calls')}, "
                f"non_quorum_slots={nq_total})"
            )
        else:
            print(
                f"EXPANSION_RECORDS_GUARD: PASS (cases={s.get('cases')}, "
                f"expected_calls={s.get('expected_calls')}, ok_calls={s.get('ok_calls')}, "
                "missing=0, failed=0)"
            )
        return 0
    print(
        f"EXPANSION_RECORDS_GUARD: FAIL (cases_complete={s.get('cases_complete')}/"
        f"{s.get('cases')}, ok_calls={s.get('ok_calls')}/{s.get('expected_calls')}, "
        f"missing={s.get('missing_calls')}, failed={s.get('failed_calls')}, "
        f"errors={len(errors)})"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())