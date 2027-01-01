"""复核员 API 预检（`assertboard probe-reviewers`）。

在正式多模型交叉验证前，用一条极小的请求逐一探测复核员是否可用：
- 每家只发 1 次请求，不重试（避免配额/余额不足时重复空烧）；
- 只回报通过/失败、耗时、token 用量与是否疑似余额/配额不足；
- 绝不输出任何 API key。
"""

from __future__ import annotations

import json
import math
import os
import time
from typing import Any, Callable
from urllib.parse import urlsplit

from ..crosscheck import Reviewer
from .provider import (
    PROVIDERS,
    ChatResult,
    LLMError,
    chat,
    is_non_retryable_request_error,
    is_quota_error_text,
    is_rate_limit_error_text,
    redact_secrets,
    resolve_config,
    sanitize_base_url,
    sanitize_usage,
    strip_think_blocks,
)

PROBE_PROMPT_VERSION = "reviewer-probe/1"

PROBE_MESSAGES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": "这是一次 API 连通性预检。请只回复两个字母：OK",
    }
]


def _pf_str(value: Any) -> str:
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"
    return s.encode("utf-8", errors="replace").decode("utf-8")


def _pf_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return repr(_pf_str(value))


def _validate_reviewers(reviewers: list[Reviewer]) -> None:
    """校验待探测复核员列表（类型、非空、字段完整、不重复）。"""
    if not isinstance(reviewers, (list, tuple)):
        raise ValueError("reviewers 必须是复核员列表")
    if not reviewers:
        raise ValueError("至少需要 1 个复核员进行 API 预检，空列表不能判定为 READY")
    seen: set[str] = set()
    for rv in reviewers:
        if not isinstance(rv, Reviewer):
            raise ValueError(f"复核员必须是 Reviewer 对象，实际为 {type(rv).__name__}")
        if (
            not isinstance(rv.provider, str)
            or not isinstance(rv.model, str)
            or not rv.provider.strip()
            or not rv.model.strip()
        ):
            raise ValueError(f"复核员厂商和模型名不能为空：{rv!r}")
        if rv.name in seen:
            raise ValueError(f"复核员重复: {rv.name}（预检无需重复探测同一模型）")
        seen.add(rv.name)


def _resolve_endpoint_for_provider(provider: str) -> tuple[str, str, str]:
    """纯本地解析当前环境生效的 ``base_url``（与 ``resolve_config`` 优先级一致，不读 Key、不发请求）。

    返回 ``(sanitize_base_url 后的 base_url, 主机名, 来源标识)``；未知厂商返回空串。
    """
    spec = PROVIDERS.get(_pf_str(provider or "").strip().lower())
    if spec is None:
        return "", "", ""
    from .provider import _clean_copied_text

    prov_env = f"ASSERTBOARD_LLM_BASE_URL_{spec.name.upper()}"
    prov_val = _clean_copied_text(os.environ.get(prov_env, ""))
    glob_val = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_BASE_URL", ""))
    if prov_val:
        raw, source = prov_val, prov_env
    elif glob_val:
        raw, source = glob_val, "ASSERTBOARD_LLM_BASE_URL"
    else:
        raw, source = spec.base_url, "preset"
    safe = sanitize_base_url(raw)
    try:
        host = (urlsplit(safe).hostname or "") if safe else ""
    except ValueError:
        host = ""
    return safe, str(host), source


def current_base_urls_by_reviewer(reviewers: list[Reviewer]) -> dict[str, str]:
    """按当前环境变量为每位复核员解析实际会调用的 ``base_url``（纯离线，不调用模型）。"""
    _validate_reviewers(reviewers)
    return {rv.name: _resolve_endpoint_for_provider(rv.provider)[0] for rv in reviewers}


def check_reviewer_configs(reviewers: list[Reviewer]) -> dict[str, Any]:
    """纯离线配置预检：校验每家复核员的 API Key、base_url、模型名能否本地解析。

    **绝不发起任何网络请求**；输出只包含环境变量名与 base_url 主机名，
    绝不写出 API Key 明文，供阶段 1 离线就绪检查与阶段 4 发请求前自检使用。
    """
    from .provider import _clean_copied_text

    _validate_reviewers(reviewers)
    generic_key_set = bool(_clean_copied_text(os.environ.get("ASSERTBOARD_LLM_API_KEY", "")))
    generic_base_set = bool(_clean_copied_text(os.environ.get("ASSERTBOARD_LLM_BASE_URL", "")))
    results: list[dict[str, Any]] = []
    for rv in reviewers:
        spec_known = PROVIDERS.get(str(rv.provider or "").strip().lower())
        key_env_name = str(getattr(spec_known, "key_env", "") or "")
        _, _, base_url_source = _resolve_endpoint_for_provider(rv.provider)
        if generic_key_set:
            key_env_used = "ASSERTBOARD_LLM_API_KEY"
        elif key_env_name and _clean_copied_text(os.environ.get(key_env_name, "")):
            key_env_used = key_env_name
        else:
            key_env_used = ""
        item: dict[str, Any] = {
            "reviewer": _pf_str(rv.name),
            "provider": _pf_str(rv.provider),
            "model": _pf_str(rv.model),
            "config_ok": False,
            "error": "",
            "key_env": key_env_name,
            "key_env_used": key_env_used,
            "base_url_host": "",
            "base_url_source": base_url_source,
        }
        try:
            spec, base_url, resolved_model, api_key = resolve_config(
                provider=rv.provider, model=rv.model
            )
            item["key_env"] = str(getattr(spec, "key_env", "") or key_env_name)
            if not isinstance(api_key, str) or not api_key.strip():
                item["error"] = "未解析到 API Key（请检查对应环境变量）"
            elif not isinstance(base_url, str) or not base_url.strip():
                item["error"] = "未解析到 base_url"
            elif not isinstance(resolved_model, str) or not resolved_model.strip():
                item["error"] = "未解析到模型名"
            else:
                try:
                    host = urlsplit(base_url.strip()).hostname or ""
                except ValueError:
                    host = ""
                item["base_url_host"] = str(host)
                item["config_ok"] = True
        except LLMError as exc:
            item["error"] = _pf_str(redact_secrets(_pf_str(exc)))
        except Exception as exc:  # 防御非预期配置异常不中断整批检查
            item["error"] = _pf_str(redact_secrets(f"{type(exc).__name__}: {_pf_str(exc)}"))
        results.append(item)

    warnings: list[str] = []
    cleaned_env_warned: set[str] = set()
    for item in results:
        if not item.get("config_ok"):
            continue
        ku = str(item.get("key_env_used") or "")
        if ku and ku not in cleaned_env_warned:
            raw_env_val = os.environ.get(ku, "")
            if (
                raw_env_val != _clean_copied_text(raw_env_val)
                and any(ch in raw_env_val for ch in ("'", '"', "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u00ad"))
            ):
                warnings.append(
                    f"环境变量 {ku} 含外层引号或零宽不可见字符，本次已自动净化后解析；"
                    "建议手动清理该环境变量原值，避免其他工具直接读取时鉴权失败"
                )
                cleaned_env_warned.add(ku)
    ready_results = [r for r in results if r["config_ok"]]
    if len(ready_results) >= 2 and generic_key_set and any(
        r["key_env_used"] == "ASSERTBOARD_LLM_API_KEY" for r in ready_results
    ):
        warnings.append(
            "通用环境变量 ASSERTBOARD_LLM_API_KEY 优先级高于各家专属 Key 变量，"
            "当前多家复核员将共用同一把 Key；若非有意共用，请先清除该通用变量再运行交叉验证"
        )
    if generic_base_set and any(
        r["base_url_source"] == "ASSERTBOARD_LLM_BASE_URL" for r in ready_results
    ):
        global_hosts = sorted({
            r["base_url_host"] for r in ready_results
            if r["base_url_source"] == "ASSERTBOARD_LLM_BASE_URL" and r["base_url_host"]
        })
        warnings.append(
            "全局环境变量 ASSERTBOARD_LLM_BASE_URL 生效中（host="
            + ", ".join(global_hosts)
            + "），未被厂商专属 BASE_URL 覆盖的复核员都会打到该网关，请确认其确实支持这些模型"
        )
    host_providers: dict[str, set[str]] = {}
    for r in ready_results:
        if r["base_url_host"] and r["base_url_source"] != "preset":
            host_providers.setdefault(r["base_url_host"], set()).add(r["provider"])
    for host, provs in sorted(host_providers.items()):
        if len(provs) >= 2:
            warnings.append(
                f"多个厂商复核员（{', '.join(sorted(provs))}）因环境变量配置指向同一非官方主机 "
                f"{host}（若为中转账网关属预期配置，请确认各模型名在该网关均已开通）"
            )

    ready = len(ready_results)
    return {
        "mode": "offline_config_check",
        "ok": ready == len(results),
        "checked": len(results),
        "ready": ready,
        "warnings": warnings,
        "results": results,
    }


class _DuplicateJsonKeyError(ValueError):
    """预检响应 JSON 含重复键时按异常网关响应拦截。"""


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateJsonKeyError(f"JSON 存在重复字段: {_pf_str(k)!r}")
        out[k] = v
    return out


def _detect_non_model_reply(reply: str) -> str:
    """识别 HTTP 200 但内容实为网关 HTML 错误页或 JSON error 对象的「假通过」回复。

    返回空串表示未发现此类异常；返回非空串为错误说明（调用方据此判 ok=False）。
    普通非 ``OK`` 文本（例如模型回复“收到”）不在此列，不误判连通性失败。
    """
    if not reply:
        return ""
    stripped = reply.lstrip()
    low_head = stripped[:500].lower()
    if (
        low_head.startswith("<!doctype html")
        or low_head.startswith("<html")
        or ("<html" in low_head and "</html>" in low_head)
        or low_head.startswith("<head>")
    ):
        return "预检返回 HTML 页面而非模型回复（疑似网关错误页或 base_url 指向了网页地址）"
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped, object_pairs_hook=_unique_json_fields)
        except _DuplicateJsonKeyError as exc:
            return (
                "预检返回 JSON 存在重复字段（疑似网关异常响应）: "
                + redact_secrets(_pf_str(exc))[:200]
            )
        except (ValueError, RecursionError):
            obj = None
        if isinstance(obj, dict) and obj.get("error") and "verdict" not in obj:
            try:
                detail = json.dumps(obj["error"], ensure_ascii=False)
            except (TypeError, ValueError, RecursionError):
                detail = _pf_str(obj["error"])
            return (
                "网关以 HTTP 200 返回了 error 对象（疑似中转网关未透传错误状态码）: "
                + redact_secrets(detail)[:200]
            )
    return ""


def probe_reviewers(
    reviewers: list[Reviewer],
    *,
    call: Callable[..., ChatResult] | None = None,
    timeout: float = 30.0,
    max_tokens: int = 256,
) -> dict[str, Any]:
    """逐个探测复核员连通性；每次只调用一次，不做重试，不抛单员异常。"""
    _validate_reviewers(reviewers)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or (isinstance(timeout, int) and timeout.bit_length() > 1024)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError(f"预检 timeout 必须是有限正数，实际 {_pf_repr(timeout)}")
    if (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or max_tokens <= 0
        or max_tokens.bit_length() > 31
    ):
        raise ValueError(f"预检 max_tokens 必须是正整数，实际 {_pf_repr(max_tokens)}")
    if call is not None and not callable(call):
        raise ValueError(f"预检 call 必须可调用（或 None），实际 {type(call).__name__}")
    if call is None:
        def _single_request_caller(messages, **kw):
            # 预检承诺每家只发 1 次 HTTP 请求：关闭 chat() 内部隐式传输重试，
            # 避免网关 502/503 或 ASSERTBOARD_LLM_RETRIES 放大实际请求数。
            kw.setdefault("transport_retries", 0)
            return chat(messages, **kw)

        caller: Callable[..., ChatResult] = _single_request_caller
    else:
        caller = call
    results: list[dict[str, Any]] = []
    for rv in reviewers:
        started = time.monotonic()
        base_url_safe, base_url_host, _base_source = _resolve_endpoint_for_provider(rv.provider)
        item: dict[str, Any] = {
            "reviewer": _pf_str(rv.name),
            "provider": _pf_str(rv.provider),
            "model": _pf_str(rv.model),
            "base_url": _pf_str(base_url_safe),
            "base_url_host": base_url_host,
            "ok": False,
            "error": "",
            "quota_exhausted": False,
            "rate_limited": False,
            "non_retryable": False,
            "suspect_non_model_reply": False,
            "reply_matches_probe": False,
            "reply": "",
            "model_seen": "",
            "finish_reason": "",
            "elapsed_ms": 0,
            "usage": {},
        }
        try:
            res = caller(
                PROBE_MESSAGES,
                provider=rv.provider,
                model=rv.model,
                temperature=0.0,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        except LLMError as exc:
            err = _pf_str(exc)
            item["error"] = redact_secrets(err)
            item["quota_exhausted"] = is_quota_error_text(err)
            item["rate_limited"] = is_rate_limit_error_text(err) and not item["quota_exhausted"]
            item["non_retryable"] = (
                is_non_retryable_request_error(err)
                and not item["quota_exhausted"]
                and not item["rate_limited"]
            )
            item["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        except Exception as exc:  # 单员失败不影响其他复核员预检
            item["error"] = redact_secrets(f"{type(exc).__name__}: {_pf_str(exc)}")
            item["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        else:
            try:
                content = getattr(res, "content", "")
                reply = content.strip() if isinstance(content, str) else ""
                item["reply"] = redact_secrets(reply)[:120]
                model_seen = getattr(res, "model", "")
                item["model_seen"] = _pf_str(model_seen) if isinstance(model_seen, str) else ""
                finish = getattr(res, "raw_finish_reason", "")
                item["finish_reason"] = _pf_str(finish) if isinstance(finish, str) else ""
                raw_elapsed = getattr(res, "elapsed_ms", 0)
                measured_elapsed = int((time.monotonic() - started) * 1000)
                elapsed_valid = False
                cand_elapsed = 0
                try:
                    if (
                        isinstance(raw_elapsed, (int, float))
                        and not isinstance(raw_elapsed, bool)
                        and raw_elapsed >= 0
                        and math.isfinite(raw_elapsed)
                    ):
                        cand_elapsed = int(raw_elapsed)
                        str(cand_elapsed)
                        elapsed_valid = True
                except (OverflowError, ValueError, TypeError, RuntimeError):
                    elapsed_valid = False
                    cand_elapsed = 0
                # NaN/Infinity/超大整数/自定义异常只是耗时字段异常，不应把已经
                # 拿到有效回复的预检判成失败；回退到本地实测耗时即可。
                item["elapsed_ms"] = (
                    cand_elapsed if elapsed_valid and cand_elapsed else measured_elapsed
                )
                raw_usage = getattr(res, "usage", None)
                item["usage"] = sanitize_usage(raw_usage)
                visible_reply = strip_think_blocks(reply)
                norm_probe = "".join(
                    ch if (ch.isascii() and ch.isalnum()) else " "
                    for ch in visible_reply.lower()
                )
                item["reply_matches_probe"] = (
                    any(tok == "ok" for tok in norm_probe.split())
                    if visible_reply
                    else False
                )
                gw_err = _detect_non_model_reply(reply) if reply else ""
                if gw_err:
                    # HTTP 200 包裹的 HTML 错误页或 error 对象：判不可用，不放入 READY
                    item["suspect_non_model_reply"] = True
                    item["error"] = redact_secrets(gw_err)
                    full_probe = reply[:2000]
                    item["quota_exhausted"] = is_quota_error_text(full_probe) or is_quota_error_text(gw_err)
                    item["rate_limited"] = (
                        is_rate_limit_error_text(full_probe) and not item["quota_exhausted"]
                    )
                    item["non_retryable"] = (
                        (
                            is_non_retryable_request_error(full_probe)
                            or is_non_retryable_request_error(gw_err)
                        )
                        and not item["quota_exhausted"]
                        and not item["rate_limited"]
                    )
                elif reply and visible_reply:
                    item["ok"] = True
                elif reply and not visible_reply:
                    item["error"] = "模型返回仅含 <think> 思维链或思维链未闭合，剥离后无可见正文回复"
                else:
                    item["error"] = "模型返回空内容"
            except Exception as exc:
                # 单员返回畸形对象不能中断整批预检，更不能被当成可用。
                item["ok"] = False
                item["error"] = redact_secrets(f"预检响应结构异常: {type(exc).__name__}: {_pf_str(exc)}")
                item["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        results.append(item)

    passed = sum(1 for r in results if r["ok"])
    failed = len(results) - passed
    return {
        "probe_version": PROBE_PROMPT_VERSION,
        "ok": failed == 0,
        "timeout": float(timeout),
        "max_tokens": int(max_tokens),
        "probed": len(results),
        "passed": passed,
        "failed": failed,
        "quota_exhausted": [
            r["reviewer"] for r in results if r.get("quota_exhausted")
        ],
        "rate_limited": [
            r["reviewer"] for r in results if r.get("rate_limited") and r.get("ok") is not True
        ],
        "non_retryable": [
            r["reviewer"] for r in results if r.get("non_retryable") and r.get("ok") is not True
        ],
        "suspect_non_model_reply": [
            r["reviewer"] for r in results if r.get("suspect_non_model_reply") and r.get("ok") is not True
        ],
        "results": results,
    }


def render_probe_text(report: dict[str, Any]) -> str:
    """渲染人类可读的预检摘要（不含密钥）。"""
    if not isinstance(report, dict):
        report = {}
    quota = report.get("quota_exhausted")
    quota_text = ", ".join(_pf_str(x) for x in quota) if isinstance(quota, list) else ""
    lines = [
        f"复核员 API 预检 · {_pf_str(report.get('probe_version', ''))}",
        (
            f"探测 {report.get('probed', 0)} 家：通过 {report.get('passed', 0)}，"
            f"失败 {report.get('failed', 0)}"
            + (
                f"；疑似余额/配额不足：{quota_text}"
                if quota_text
                else ""
            )
        ),
    ]
    p_mt = report.get("max_tokens")
    p_to = report.get("timeout")
    has_mt = isinstance(p_mt, int) and not isinstance(p_mt, bool)
    has_to = isinstance(p_to, (int, float)) and not isinstance(p_to, bool)
    mt_txt = "?"
    to_txt = "?"
    if has_mt:
        try:
            mt_txt = str(p_mt)
        except ValueError:
            mt_txt = "?"
    if has_to:
        try:
            fv_to = float(p_to)
            if math.isfinite(fv_to):
                to_txt = f"{fv_to:g}"
        except (OverflowError, ValueError):
            to_txt = "?"
    if has_mt or has_to:
        lines.append(
            f"探测参数：max_tokens={mt_txt}，timeout={to_txt}s"
            "（批量复核若使用更大 max_tokens，请确认模型输出 token 上限）"
        )
    results = report.get("results")
    if not isinstance(results, list):
        results = []
    for item in results:
        if not isinstance(item, dict):
            continue
        elapsed_disp = _pf_str(item.get("elapsed_ms", 0))
        if item.get("ok") is True:
            detail = f"OK（{elapsed_disp} ms"
            reply = item.get("reply")
            if reply:
                detail += f"，回复 {redact_secrets(_pf_str(reply))[:30]!r}"
            detail += "）"
        else:
            error = item.get("error")
            err_disp = _pf_str(error or "") if error else ""
            detail = f"失败（{elapsed_disp} ms）：{redact_secrets(err_disp)[:160]}"
            if item.get("skipped_reason"):
                detail += f" [{_pf_str(item.get('skipped_reason'))}]"
            if item.get("quota_exhausted"):
                detail += " [余额/配额不足]"
            elif item.get("rate_limited"):
                detail += " [速率限流，稍后重试]"
            elif item.get("non_retryable"):
                detail += " [不可重试请求错误：检查密钥/模型名/上下文]"
            if item.get("suspect_non_model_reply"):
                detail += " [疑似网关错误页/非模型回复]"
        lines.append(f"  - {_pf_str(item.get('reviewer'))}: {detail}")
    lines.append("")
    lines.append(f"总体状态: {'READY' if report.get('ok') is True else 'NOT_READY'}")
    return _pf_str("\n".join(lines))