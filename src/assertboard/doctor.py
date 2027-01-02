"""AssertBoard 环境与就绪度自检（`assertboard doctor`）。

零第三方依赖，一键核验：
1. Python 版本、AssertBoard 版本与已注册断言类型总数；
2. 本机 `lceda-pro` CLI 可用性、版本与桌面端桥接健康度（可选 `--no-eda` 跳过）；
3. 已配置的大模型厂商环境变量状态与生效网关（严格只报 True/False，绝不泄露密钥）；
4. 本地案例目录健康度（断言集、.eprj3 工程与归档运行时证据）。
"""

from __future__ import annotations

import json
import math
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .engine import load_assertions
from .evaluators import available_kinds
from .evidence.runtime import cli_available, cli_path
from .llm.provider import (
    PROVIDERS,
    _api_key_format_problem,
    _clean_copied_text,
    base_url_problem,
    normalize_base_url,
    sanitize_base_url,
)


def _safe_text(value: Any) -> str:
    """安全转字符串并替换孤立代理，避免诊断报告在 stdout/JSON 编码时崩溃。"""
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"
    return s.encode("utf-8", errors="replace").decode("utf-8")


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_text(k)!r}")
        out[k] = v
    return out


def _bool_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return False


def _probe_lceda_cli(*, check_eda: bool = True, timeout: float = 15.0) -> dict[str, Any]:
    if not check_eda:
        return {"checked": False, "available": False, "note": "已通过 --no-eda 跳过本机 CLI 探测"}

    try:
        exe = cli_path() if cli_available() else ""
    except Exception as exc:
        return {
            "checked": True,
            "available": False,
            "path": "",
            "note": f"嘉立创 CLI 探测异常（离线模式不受影响）: {_safe_text(exc)}",
        }
    if not exe:
        return {
            "checked": True,
            "available": False,
            "path": "",
            "note": "未找到 lceda-pro（纯文件/归档模式仍可离线运行，现场运行时取证需安装嘉立创 EDA Pro CLI）",
        }

    info: dict[str, Any] = {"checked": True, "available": True, "path": exe, "version": "", "doctor_ok": None}
    try:
        d = subprocess.run(
            [exe, "doctor"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        raw = (d.stdout or "").strip()
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            parsed = json.loads(raw[start : end + 1], object_pairs_hook=_unique_json_fields)
            if not isinstance(parsed, dict):
                info["doctor_ok"] = False
                info["doctor_error"] = "doctor 输出 JSON 顶层不是对象"
                return info
            info["doctor_ok"] = parsed.get("ok") is True
            data = parsed.get("value") if isinstance(parsed.get("value"), dict) else (
                parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
            )
            client = data.get("client")
            client_version = client.get("version") if isinstance(client, dict) else ""
            ver = (
                data.get("bridgeVersion")
                or data.get("cliVersion")
                or data.get("version")
                or client_version
                or parsed.get("version")
                or ""
            )
            if isinstance(ver, str):
                info["version"] = ver.strip()
            if "connected" in data:
                info["connected"] = _bool_flag(data.get("connected"))
            if "versionMatch" in data:
                info["version_match"] = _bool_flag(data.get("versionMatch"))
            if "halfOfflineMode" in data or "isHalfOfflineMode" in data:
                info["half_offline"] = (
                    _bool_flag(data.get("halfOfflineMode"))
                    or _bool_flag(data.get("isHalfOfflineMode"))
                )
        else:
            info["doctor_ok"] = d.returncode == 0
    except Exception as exc:
        info["doctor_ok"] = False
        info["doctor_error"] = f"{type(exc).__name__}: {_safe_text(exc)}"

    return info


def _probe_simulation_tools() -> dict[str, Any]:
    """探测可选的外部 SPICE 仿真器（ngspice）；AssertBoard 验收本身不调用它，仅用于提示能否自行产出 .op 日志。"""
    path = shutil.which("ngspice") or ""
    return {
        "ngspice_available": bool(path),
        "ngspice_path": _safe_text(path),
        "note": (
            "可用于外部批处理 ngspice -b -o op.out <netlist.cir> 后用 `assertboard spice` 归档工作点"
            if path
            else "未在 PATH 找到 ngspice（不影响 assertboard spice 解析既有日志或 JSON 快照）"
        ),
    }


def _probe_llm_providers() -> list[dict[str, Any]]:
    generic_key_clean = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_API_KEY", ""))
    generic_key = bool(generic_key_clean)
    env_provider = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_PROVIDER", "")).strip().lower()
    generic_base = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_BASE_URL", ""))
    rows: list[dict[str, Any]] = []
    for name in sorted(PROVIDERS):
        spec = PROVIDERS[name]
        own_key_clean = _clean_copied_text(os.environ.get(spec.key_env, ""))
        has_own = bool(own_key_clean)
        prov_base = _clean_copied_text(os.environ.get(f"ASSERTBOARD_LLM_BASE_URL_{name.upper()}", ""))
        eff_base_raw = prov_base or generic_base or spec.base_url
        # 与 resolve_config 完全同一端点解析口径：先剥离 userinfo/query/fragment 再规范化尾部，
        # 避免含空白字符的 user:pass@ 在剥离后实际可调用、doctor 却拿剥离前地址误判 base_url_valid=False。
        # 留档同时天然不含 user:pass@、query 与 fragment，对齐「绝不包含任何密钥值」承诺。
        eff_base = sanitize_base_url(eff_base_raw) or normalize_base_url(eff_base_raw)
        problem = base_url_problem(eff_base)
        eff_base_safe = _safe_text(eff_base)
        eff_key_for_check = generic_key_clean or own_key_clean
        key_fmt_problem = (
            _api_key_format_problem(eff_key_for_check)
            if (spec.requires_api_key and eff_key_for_check)
            else None
        )
        rows.append(
            {
                "provider": name,
                # 通用 Key 只有在显式指定了有效厂商时才算该厂商已配置；
                # 否则 resolve_config 会报“未指定厂商”，doctor 不能误报 READY。
                "configured": has_own or (generic_key and env_provider == name) or (not spec.requires_api_key),
                "key_env": spec.key_env,
                "requires_api_key": spec.requires_api_key,
                "default_model": spec.default_model,
                "effective_base_url": eff_base_safe,
                "custom_base_url": bool(prov_base or generic_base),
                "base_url_valid": problem is None,
                "key_format_valid": key_fmt_problem is None,
            }
        )
    return rows


def _probe_cases(cases_root: str | os.PathLike | None) -> list[dict[str, Any]]:
    if cases_root is None or not isinstance(cases_root, (str, os.PathLike)):
        return []
    try:
        root_str = os.fspath(cases_root)
    except (TypeError, ValueError):
        return []
    if not isinstance(root_str, str) or not root_str.strip():
        return []
    try:
        if not os.path.isdir(root_str):
            return []
    except (TypeError, ValueError, OSError):
        return []
    out: list[dict[str, Any]] = []
    root = Path(root_str)
    try:
        children = sorted(root.iterdir())
    except OSError:
        return []
    for child in children:
        try:
            if not child.is_dir():
                continue
            apath = child / "assertions.json"
            if not apath.is_file():
                continue
        except OSError:
            continue
        count = 0
        valid_json = True
        try:
            _meta, loaded = load_assertions(str(apath))
            count = len(loaded)
        except Exception:
            valid_json = False
        try:
            has_eprj3 = any(child.glob("*.eprj3")) or any((child / "project").glob("*.eprj3"))
            has_runtime = (child / "runtime" / "evidence.json").is_file()
        except OSError:
            has_eprj3 = False
            has_runtime = False
        out.append(
            {
                "case": child.name,
                "assertions": count,
                "valid_json": valid_json,
                "has_eprj3": has_eprj3,
                "has_archived_runtime": has_runtime,
            }
        )
    return out


def run_doctor(
    *,
    check_eda: bool = True,
    cases_root: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """执行完整环境自检并返回可序列化的诊断字典（绝不含任何密钥值）。"""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or (isinstance(timeout, int) and timeout.bit_length() > 1024)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError(f"timeout 必须是有限正数，实际 {_safe_text(timeout)!r}")
    kinds = available_kinds()
    py_ver = platform.python_version()
    py_ok = sys.version_info >= (3, 9)
    eda = _probe_lceda_cli(check_eda=check_eda, timeout=timeout)
    providers = _probe_llm_providers()
    configured_vendors = [p["provider"] for p in providers if p["configured"]]
    env_provider = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_PROVIDER", "")).strip().lower()
    generic_key = bool(_clean_copied_text(os.environ.get("ASSERTBOARD_LLM_API_KEY", "")))
    generic_key_unassigned = generic_key and env_provider not in PROVIDERS
    env_provider_unknown = bool(env_provider and env_provider not in PROVIDERS)
    invalid_base_urls = [
        p["provider"]
        for p in providers
        if p["configured"] and not p["base_url_valid"]
    ]
    invalid_api_keys = [
        p["provider"]
        for p in providers
        if p["configured"] and not p.get("key_format_valid", True)
    ]

    explicit_root = cases_root is not None
    root_type_invalid = explicit_root and not isinstance(cases_root, (str, os.PathLike))
    if root_type_invalid:
        cases_root = ""
    elif isinstance(cases_root, os.PathLike):
        try:
            cases_root = os.fspath(cases_root)
        except (TypeError, ValueError):
            root_type_invalid = True
            cases_root = ""
        else:
            if not isinstance(cases_root, str):
                root_type_invalid = True
                cases_root = ""
    if cases_root is None:
        default_cases = Path(__file__).resolve().parents[2] / "cases"
        if default_cases.is_dir():
            cases_root = str(default_cases)
    root_ok = True
    root_error = ""
    if root_type_invalid:
        root_ok = False
        root_error = "指定的案例根目录必须是路径字符串"
    elif explicit_root:
        try:
            root_exists = bool(cases_root.strip()) and Path(cases_root).is_dir()
        except (TypeError, ValueError, OSError):
            root_exists = False
        if not root_exists:
            root_ok = False
            root_error = f"指定的案例根目录不存在或不是目录: {_safe_text(cases_root or '(空路径)')}"
    cases = _probe_cases(cases_root)
    bad_cases = [c["case"] for c in cases if not c["valid_json"]]

    return {
        "ok": py_ok and len(kinds) > 0 and not bad_cases and root_ok and not invalid_base_urls
        and not generic_key_unassigned and not env_provider_unknown and not invalid_api_keys,
        "assertboard_version": __version__,
        "python": {"version": py_ver, "ok": py_ok},
        "assertion_kinds_count": len(kinds),
        "lceda_cli": eda,
        "simulation": _probe_simulation_tools(),
        "llm": {
            "registered_count": len(providers),
            "configured_vendors": configured_vendors,
            "selected_provider": env_provider if env_provider in PROVIDERS else "",
            "generic_key_present": generic_key,
            "generic_key_unassigned": generic_key_unassigned,
            "invalid_base_urls": invalid_base_urls,
            "invalid_api_keys": invalid_api_keys,
            "env_provider_unknown": env_provider_unknown,
            "stream_enabled": os.environ.get("ASSERTBOARD_LLM_STREAM", "").strip() in ("1", "true", "yes"),
            "providers": providers,
        },
        "cases": {
            "root": _safe_text(cases_root or ""),
            "root_ok": root_ok,
            "error": root_error,
            "count": len(cases),
            "invalid": bad_cases,
            "items": cases,
        },
    }


def render_doctor_text(diag: dict[str, Any]) -> str:
    def _n(key_val: Any) -> int:
        if isinstance(key_val, bool) or not isinstance(key_val, (int, float)):
            return 0
        try:
            return int(key_val) if math.isfinite(key_val) else 0
        except (ValueError, OverflowError):
            return 0

    lines: list[str] = []
    lines.append(f"AssertBoard Doctor · v{_safe_text(diag.get('assertboard_version', ''))}")
    py = diag.get("python") or {}
    lines.append(
        f"  Python          {_safe_text(py.get('version', ''))} ({'OK' if py.get('ok') is True else '需 >=3.9'})"
    )
    lines.append(f"  已注册断言类型  {_n(diag.get('assertion_kinds_count'))} 类（零第三方运行依赖）")

    eda = diag.get("lceda_cli") or {}
    if eda.get("checked") is not True:
        lines.append(f"  嘉立创 CLI      已跳过（{_safe_text(eda.get('note', ''))}）")
    elif eda.get("available") is not True:
        lines.append(f"  嘉立创 CLI      未检测到（{_safe_text(eda.get('note', ''))}）")
    else:
        doc_state = "OK" if eda.get("doctor_ok") is True else "未就绪（离线/归档模式仍可用）"
        ver = f" v{_safe_text(eda['version'])}" if eda.get("version") else ""
        lines.append(f"  嘉立创 CLI      已检测到{ver} | doctor={doc_state} | {_safe_text(eda.get('path'))}")

    sim = diag.get("simulation") or {}
    if sim.get("ngspice_available") is True:
        lines.append(f"  SPICE 仿真器    ngspice 可用 | {_safe_text(sim.get('ngspice_path', ''))}")
    else:
        lines.append("  SPICE 仿真器    未检测到 ngspice（离线 spice 快照解析与核对不受影响）")

    llm = diag.get("llm") or {}
    vendors = [_safe_text(v) for v in (llm.get("configured_vendors") or [])]
    v_txt = ", ".join(vendors) if vendors else "无（离线验收引擎不需要模型 Key）"
    lines.append(
        f"  模型厂商配置    已注册 {_n(llm.get('registered_count'))} 家 | 当前已配置 key: {v_txt}"
    )
    if llm.get("invalid_base_urls"):
        lines.append(
            "  模型端点配置    地址无效: "
            + ", ".join(_safe_text(x) for x in llm["invalid_base_urls"])
            + "（需以 http:// 或 https:// 开头并包含主机名）"
        )
    if llm.get("env_provider_unknown"):
        lines.append(
            "  模型厂商选择    ASSERTBOARD_LLM_PROVIDER 指向未注册的厂商标识，"
            "resolve_config 将报未知厂商；请改为有效厂商（如 deepseek）或清除该变量"
        )
    if llm.get("invalid_api_keys"):
        lines.append(
            "  模型密钥格式    格式异常: "
            + ", ".join(_safe_text(x) for x in llm["invalid_api_keys"])
            + "（含空白/非 ASCII 字符或多余 Bearer 前缀，请检查环境变量）"
        )
    if llm.get("generic_key_unassigned"):
        lines.append(
            "  模型厂商配置    已设置 ASSERTBOARD_LLM_API_KEY 但未设置有效的 ASSERTBOARD_LLM_PROVIDER，"
            "调用模型前请指定厂商（如 deepseek），或改用各厂商专用 Key"
        )

    cinfo = diag.get("cases") or {}
    if cinfo.get("root_ok", True):
        invalid_items = [_safe_text(x) for x in (cinfo.get("invalid") or [])]
        lines.append(
            f"  本地案例健康度  {_n(cinfo.get('count'))} 个案例"
            + (f"（异常: {invalid_items}）" if invalid_items else "（全部合法）")
        )
    else:
        lines.append(f"  本地案例健康度  不可用（{_safe_text(cinfo.get('error') or '案例根目录无效')}）")
    for item in (cinfo.get("items") or []):
        tags = []
        if item.get("has_eprj3"):
            tags.append(".eprj3")
        if item.get("has_archived_runtime"):
            tags.append("runtime归档")
        if item.get("valid_json") is not True:
            tags.append("JSON无效")
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        case_label = f"{_safe_text(item.get('case', '')):22}"
        lines.append(f"    - {case_label} {_n(item.get('assertions')):3} 条断言{tag_s}")

    lines.append("")
    lines.append(f"总体状态: {'READY' if diag.get('ok') is True else 'DEGRADED'}")
    return "\n".join(lines)
