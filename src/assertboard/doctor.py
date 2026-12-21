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
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .engine import load_assertions
from .evaluators import available_kinds
from .evidence.runtime import cli_available, cli_path
from .llm.provider import PROVIDERS, base_url_problem, normalize_base_url


def _probe_lceda_cli(*, check_eda: bool = True, timeout: float = 15.0) -> dict[str, Any]:
    if not check_eda:
        return {"checked": False, "available": False, "note": "已通过 --no-eda 跳过本机 CLI 探测"}

    exe = cli_path() if cli_available() else ""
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
            parsed = json.loads(raw[start : end + 1])
            if not isinstance(parsed, dict):
                info["doctor_ok"] = False
                info["doctor_error"] = "doctor 输出 JSON 顶层不是对象"
                return info
            info["doctor_ok"] = bool(parsed.get("ok"))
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
                info["connected"] = bool(data.get("connected"))
            if "versionMatch" in data:
                info["version_match"] = bool(data.get("versionMatch"))
            if "halfOfflineMode" in data or "isHalfOfflineMode" in data:
                info["half_offline"] = bool(data.get("halfOfflineMode") or data.get("isHalfOfflineMode"))
        else:
            info["doctor_ok"] = d.returncode == 0
    except Exception as exc:
        info["doctor_ok"] = False
        info["doctor_error"] = f"{type(exc).__name__}: {exc}"

    return info


def _probe_llm_providers() -> list[dict[str, Any]]:
    generic_key = bool(os.environ.get("ASSERTBOARD_LLM_API_KEY", "").strip())
    env_provider = os.environ.get("ASSERTBOARD_LLM_PROVIDER", "").strip().lower()
    generic_base = os.environ.get("ASSERTBOARD_LLM_BASE_URL", "").strip()
    rows: list[dict[str, Any]] = []
    for name in sorted(PROVIDERS):
        spec = PROVIDERS[name]
        has_own = bool(os.environ.get(spec.key_env, "").strip())
        prov_base = os.environ.get(f"ASSERTBOARD_LLM_BASE_URL_{name.upper()}", "").strip()
        eff_base = normalize_base_url(prov_base or generic_base or spec.base_url)
        problem = base_url_problem(eff_base)
        rows.append(
            {
                "provider": name,
                # 通用 Key 只有在显式指定了有效厂商时才算该厂商已配置；
                # 否则 resolve_config 会报“未指定厂商”，doctor 不能误报 READY。
                "configured": has_own or (generic_key and env_provider == name) or (not spec.requires_api_key),
                "key_env": spec.key_env,
                "requires_api_key": spec.requires_api_key,
                "default_model": spec.default_model,
                "effective_base_url": eff_base,
                "custom_base_url": bool(prov_base or generic_base),
                "base_url_valid": problem is None,
            }
        )
    return rows


def _probe_cases(cases_root: str | None) -> list[dict[str, Any]]:
    if not cases_root or not os.path.isdir(cases_root):
        return []
    out: list[dict[str, Any]] = []
    root = Path(cases_root)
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
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError(f"timeout 必须是有限正数，实际 {timeout!r}")
    kinds = available_kinds()
    py_ver = platform.python_version()
    py_ok = sys.version_info >= (3, 9)
    eda = _probe_lceda_cli(check_eda=check_eda, timeout=timeout)
    providers = _probe_llm_providers()
    configured_vendors = [p["provider"] for p in providers if p["configured"]]
    env_provider = os.environ.get("ASSERTBOARD_LLM_PROVIDER", "").strip().lower()
    generic_key = bool(os.environ.get("ASSERTBOARD_LLM_API_KEY", "").strip())
    generic_key_unassigned = generic_key and env_provider not in PROVIDERS
    invalid_base_urls = [
        p["provider"]
        for p in providers
        if p["configured"] and not p["base_url_valid"]
    ]

    explicit_root = cases_root is not None
    if cases_root is None:
        default_cases = Path(__file__).resolve().parents[2] / "cases"
        if default_cases.is_dir():
            cases_root = str(default_cases)
    root_ok = True
    root_error = ""
    if explicit_root and (not cases_root or not Path(cases_root).is_dir()):
        root_ok = False
        root_error = f"指定的案例根目录不存在或不是目录: {cases_root or '(空路径)'}"
    cases = _probe_cases(cases_root)
    bad_cases = [c["case"] for c in cases if not c["valid_json"]]

    return {
        "ok": py_ok and len(kinds) > 0 and not bad_cases and root_ok and not invalid_base_urls
        and not generic_key_unassigned,
        "assertboard_version": __version__,
        "python": {"version": py_ver, "ok": py_ok},
        "assertion_kinds_count": len(kinds),
        "lceda_cli": eda,
        "llm": {
            "registered_count": len(providers),
            "configured_vendors": configured_vendors,
            "selected_provider": env_provider if env_provider in PROVIDERS else "",
            "generic_key_present": generic_key,
            "generic_key_unassigned": generic_key_unassigned,
            "invalid_base_urls": invalid_base_urls,
            "stream_enabled": os.environ.get("ASSERTBOARD_LLM_STREAM", "").strip() in ("1", "true", "yes"),
            "providers": providers,
        },
        "cases": {
            "root": cases_root or "",
            "root_ok": root_ok,
            "error": root_error,
            "count": len(cases),
            "invalid": bad_cases,
            "items": cases,
        },
    }


def render_doctor_text(diag: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"AssertBoard Doctor · v{diag['assertboard_version']}")
    lines.append(
        f"  Python          {diag['python']['version']} ({'OK' if diag['python']['ok'] else '需 >=3.9'})"
    )
    lines.append(f"  已注册断言类型  {diag['assertion_kinds_count']} 类（零第三方运行依赖）")

    eda = diag["lceda_cli"]
    if not eda.get("checked"):
        lines.append(f"  嘉立创 CLI      已跳过（{eda.get('note', '')}）")
    elif not eda.get("available"):
        lines.append(f"  嘉立创 CLI      未检测到（{eda.get('note', '')}）")
    else:
        doc_state = "OK" if eda.get("doctor_ok") else "未就绪（离线/归档模式仍可用）"
        ver = f" v{eda['version']}" if eda.get("version") else ""
        lines.append(f"  嘉立创 CLI      已检测到{ver} | doctor={doc_state} | {eda.get('path')}")

    llm = diag["llm"]
    vendors = llm["configured_vendors"]
    v_txt = ", ".join(vendors) if vendors else "无（离线验收引擎不需要模型 Key）"
    lines.append(
        f"  模型厂商配置    已注册 {llm['registered_count']} 家 | 当前已配置 key: {v_txt}"
    )
    if llm.get("invalid_base_urls"):
        lines.append(
            "  模型端点配置    地址无效: "
            + ", ".join(llm["invalid_base_urls"])
            + "（需以 http:// 或 https:// 开头并包含主机名）"
        )
    if llm.get("generic_key_unassigned"):
        lines.append(
            "  模型厂商配置    已设置 ASSERTBOARD_LLM_API_KEY 但未设置有效的 ASSERTBOARD_LLM_PROVIDER，"
            "调用模型前请指定厂商（如 deepseek），或改用各厂商专用 Key"
        )

    cinfo = diag["cases"]
    if cinfo.get("root_ok", True):
        lines.append(
            f"  本地案例健康度  {cinfo['count']} 个案例"
            + (f"（异常: {cinfo['invalid']}）" if cinfo["invalid"] else "（全部合法）")
        )
    else:
        lines.append(f"  本地案例健康度  不可用（{cinfo.get('error') or '案例根目录无效'}）")
    for item in cinfo["items"]:
        tags = []
        if item["has_eprj3"]:
            tags.append(".eprj3")
        if item["has_archived_runtime"]:
            tags.append("runtime归档")
        if not item["valid_json"]:
            tags.append("JSON无效")
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        lines.append(f"    - {item['case']:22} {item['assertions']:3} 条断言{tag_s}")

    lines.append("")
    lines.append(f"总体状态: {'READY' if diag['ok'] else 'DEGRADED'}")
    return "\n".join(lines)
