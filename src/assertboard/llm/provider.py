"""OpenAI 兼容模型接口。

零依赖：仅用标准库 urllib，不引入 requests / openai SDK。
这与取证层保持同一原则——评审复现只需 Python 3.9+。

支持任意 OpenAI 兼容端点（预置 16 家全球/国内主流厂商与本地 Ollama 零成本模型），
通过环境变量配置，不在代码里写死任何密钥。

环境变量：
    ASSERTBOARD_LLM_PROVIDER   厂商标识，见 PROVIDERS；缺省时按已有 key 自动推断
    ASSERTBOARD_LLM_API_KEY    通用 key，优先级最高
    ASSERTBOARD_LLM_BASE_URL   覆盖预置 base_url
    ASSERTBOARD_LLM_BASE_URL_<PROVIDER>  按厂商独立覆盖网关（支持并跑多家）
    ASSERTBOARD_LLM_MODEL      覆盖预置模型名
    ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP  设为 1/true/yes 时允许非回环 http:// 端点（默认禁止明文，防密钥泄露）

厂商专用 key（ASSERTBOARD_LLM_API_KEY 未设置时生效）：
    DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / ZHIPU_API_KEY / MOONSHOT_API_KEY
    / OPENAI_API_KEY / ANTHROPIC_API_KEY / MINIMAX_API_KEY / GEMINI_API_KEY
    / ARK_API_KEY / HUNYUAN_API_KEY / STEPFUN_API_KEY / SILICONFLOW_API_KEY
    / OPENROUTER_API_KEY / XAI_API_KEY / ZEOAPI_API_KEY / OLLAMA_API_KEY(可选)
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlunparse
from typing import Any, Iterable


@dataclass(frozen=True)
class ProviderSpec:
    """一家厂商的接入规格。"""

    name: str
    base_url: str
    default_model: str
    key_env: str
    requires_api_key: bool = True


PROVIDERS: dict[str, ProviderSpec] = {
    "deepseek": ProviderSpec(
        "deepseek", "https://api.deepseek.com/v1", "deepseek-chat", "DEEPSEEK_API_KEY"
    ),
    "dashscope": ProviderSpec(
        "dashscope",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-plus",
        "DASHSCOPE_API_KEY",
    ),
    "zhipu": ProviderSpec(
        "zhipu", "https://open.bigmodel.cn/api/paas/v4", "glm-4-plus", "ZHIPU_API_KEY"
    ),
    "moonshot": ProviderSpec(
        "moonshot", "https://api.moonshot.cn/v1", "moonshot-v1-8k", "MOONSHOT_API_KEY"
    ),
    "openai": ProviderSpec(
        "openai", "https://api.openai.com/v1", "gpt-4o-mini", "OPENAI_API_KEY"
    ),
    "anthropic": ProviderSpec(
        "anthropic",
        "https://api.anthropic.com/v1",
        "claude-sonnet-4-5",
        "ANTHROPIC_API_KEY",
    ),
    "minimax": ProviderSpec(
        "minimax", "https://api.minimax.io/v1", "MiniMax-M4", "MINIMAX_API_KEY"
    ),
    "gemini": ProviderSpec(
        "gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-pro",
        "GEMINI_API_KEY",
    ),
    "volcengine": ProviderSpec(
        "volcengine",
        "https://ark.cn-beijing.volces.com/api/v3",
        "doubao-1-5-pro-32k-250115",
        "ARK_API_KEY",
    ),
    "hunyuan": ProviderSpec(
        "hunyuan",
        "https://api.hunyuan.cloud.tencent.com/v1",
        "hunyuan-turbo",
        "HUNYUAN_API_KEY",
    ),
    "stepfun": ProviderSpec(
        "stepfun",
        "https://api.stepfun.com/v1",
        "step-2-mini",
        "STEPFUN_API_KEY",
    ),
    "siliconflow": ProviderSpec(
        "siliconflow",
        "https://api.siliconflow.cn/v1",
        "Qwen/Qwen2.5-72B-Instruct",
        "SILICONFLOW_API_KEY",
    ),
    "openrouter": ProviderSpec(
        "openrouter",
        "https://openrouter.ai/api/v1",
        "openai/gpt-4o-mini",
        "OPENROUTER_API_KEY",
    ),
    "xai": ProviderSpec(
        "xai",
        "https://api.x.ai/v1",
        "grok-3-mini",
        "XAI_API_KEY",
    ),
    # 本地零成本开源模型（Ollama OpenAI 兼容接口，免 API Key）
    "ollama": ProviderSpec(
        "ollama",
        "http://localhost:11434/v1",
        "qwen2.5:14b",
        "OLLAMA_API_KEY",
        requires_api_key=False,
    ),
    # 第三方 OpenAI 兼容网关。登记为独立厂商而非借用 openai，
    # 否则运行记录里的 provider 字段会与实际调用的端点不符。
    "zeoapi": ProviderSpec(
        "zeoapi", "https://www.zeoapi.com/v1", "gpt-6.2-astra", "ZEOAPI_API_KEY"
    ),
}


class LLMError(RuntimeError):
    """模型调用失败。消息面向用户，必须可读且可定位。"""


_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)([^\s,;\"'\\]+)")
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:api_?key|token|access_token|key)=)([^&\s\"']+)"
)
_USERINFO_RE = re.compile(r"(https?://)[^/@\s:]+:[^/@\s]+@")
# 裸密钥模式：即使错误文本没带 Bearer/api_key= 前缀（如网关回显 "Invalid API key: sk-..."）也能脱敏
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9_-]{15,}[A-Za-z0-9]")
_GEMINI_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")
_JSON_KEY_FIELD_RE = re.compile(
    r"(?i)(\"(?:api_?key|access_token|refresh_token|id_token|password)\"\s*:\s*\")([^\"]+)(\")"
)
_HEADER_KEY_RE = re.compile(
    r"(?i)\b((?:x-api-key|api-key|api_key|apikey)\s*[:=]\s*)([^\s,;\"']+)"
)


def _configured_env_secret_values() -> list[str]:
    """收集当前环境中已配置的真实形态 API Key（用于出站文本防夹带脱敏，长度>=12）。

    按长度降序、字典序升序排列保证确定性与最长优先替换；排除占位串与回显哨兵子串，
    保证与 ``***REDACTED***`` 组合重复执行时完全幂等。
    """
    found: set[str] = set()
    for name, raw in os.environ.items():
        uname = str(name).upper()
        if not (uname == "ASSERTBOARD_LLM_API_KEY" or uname.endswith("_API_KEY")):
            continue
        v = str(raw or "").strip()
        if len(v) < 12 or v == "local-no-key" or v in "***REDACTED***":
            continue
        if len(set(v)) < 3:
            continue
        found.add(v)
    return sorted(found, key=lambda s: (-len(s), s))


def _to_str_safe(value: Any) -> str:
    """安全 str()：防超大 int 位数超限 ValueError 与自定义对象 __str__ 异常。"""
    try:
        return value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"


def _clean_utf8(s: str) -> str:
    """清除孤立 UTF-16 代理字符，保证字符串可 UTF-8 编码（普通字符串原样不变）。"""
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", errors="replace").decode("utf-8")


def redact_outbound_text(text: Any, *, extra_keys: Iterable[str] = ()) -> str:
    """对即将发往外部模型或写入归档文本做密钥脱敏（幂等）。

    覆盖通用 ``sk-...`` / ``AIza...`` / ``Bearer`` / ``api_key=`` / URL 内嵌口令，以及当前
    环境变量里已配置的各家 ``*_API_KEY`` 精确值（兼容中转站非 ``sk-`` 前缀自定义 Key）。
    不含密钥的文本逐字节保持不变；重复调用结果不变，保证提示词哈希与实际发送内容一致。
    """
    s = redact_secrets(text)
    try:
        raw_extra = list(extra_keys)
    except TypeError:
        raw_extra = []
    keys = _configured_env_secret_values() + [
        s for s in (_clean_utf8(_to_str_safe(k)).strip() for k in raw_extra) if s
    ]
    for k in sorted(set(keys), key=lambda x: (-len(x), x)):
        if len(k) >= 8 and k != "local-no-key" and k not in "***REDACTED***" and k in s:
            s = s.replace(k, "***REDACTED***")
    return s


def redact_outbound_value(value: Any, *, extra_keys: Iterable[str] = ()) -> Any:
    if isinstance(value, str):
        return redact_outbound_text(value, extra_keys=extra_keys)
    if isinstance(value, dict):
        return {k: redact_outbound_value(v, extra_keys=extra_keys) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_outbound_value(v, extra_keys=extra_keys) for v in value]
    if isinstance(value, tuple):
        return [redact_outbound_value(v, extra_keys=extra_keys) for v in value]
    return value


def redact_secrets(text: Any, api_key: str | None = None) -> str:
    """脱敏错误文本中的 API key、Bearer token、URL 内嵌口令与查询串密钥。

    预检记录（probe.json）、交叉验证归档（study / record.json）会落盘甚至提交，
    网关 401 详情、代理错误页或畸形 URL 回显中若夹带密钥必须在此处清除。
    除显式传入的 ``api_key`` 外，也识别裸 ``sk-...``、Gemini ``AIza...``、JSON 字段与键值头。
    """
    try:
        raw_text = text or ""
    except Exception:  # noqa: BLE001 - 自定义 __bool__ 异常时仍尝试安全 str()
        raw_text = text
    s = _clean_utf8(_to_str_safe(raw_text))
    k = _clean_utf8(_to_str_safe(api_key).strip()) if api_key is not None else ""
    if k and k != "local-no-key" and len(k) >= 8:
        s = s.replace(k, "***REDACTED***")
    s = _BEARER_RE.sub(r"\1***REDACTED***", s)
    s = _QUERY_SECRET_RE.sub(r"\1***REDACTED***", s)
    s = _USERINFO_RE.sub(r"\1***REDACTED***@", s)
    s = _JSON_KEY_FIELD_RE.sub(r"\1***REDACTED***\3", s)
    s = _SK_KEY_RE.sub("sk-***REDACTED***", s)
    s = _GEMINI_KEY_RE.sub("AIza***REDACTED***", s)
    s = _HEADER_KEY_RE.sub(r"\1***REDACTED***", s)
    return _clean_utf8(s)


_USAGE_DROP = object()


def _clean_usage_value(value: Any, depth: int = 0) -> Any:
    if type(value) is int:
        try:
            str(value)
        except ValueError:
            # 超出 Python 整数位数上限的大整数在 json.dumps 时会抛 ValueError，归档前剔除
            return _USAGE_DROP
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else _USAGE_DROP
    if isinstance(value, dict) and depth < 4:
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str) or not k:
                continue
            ck = _clean_utf8(k)
            if not ck or len(ck) > 64:
                continue
            cleaned = _clean_usage_value(v, depth + 1)
            if cleaned is not _USAGE_DROP:
                out[ck] = cleaned
        return out
    return _USAGE_DROP


def sanitize_usage(raw_usage: Any) -> dict[str, Any]:
    """把网关/回调返回的 ``usage`` 清洗为纯数值（及一层数值详情）字典。

    非标准网关可能在 JSON 里返回 ``NaN``/``Infinity``（Python ``json.loads`` 默认接受），
    或在 ``usage`` 里混入布尔、字符串、列表等异常结构；若原样落盘会产生非法 JSON 或
    在多次尝试累加 token 时把 ``NaN`` 扩散到总计。此处仅保留有限 int/float 与数值子对象。
    """
    if not isinstance(raw_usage, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in raw_usage.items():
        if not isinstance(k, str) or not k:
            continue
        ck = _clean_utf8(k)
        if not ck or len(ck) > 64:
            continue
        cleaned = _clean_usage_value(v)
        if cleaned is not _USAGE_DROP:
            out[ck] = cleaned
    return out


@dataclass
class ChatResult:
    """一次模型调用的结果与计量。"""

    content: str
    model: str
    provider: str
    elapsed_ms: int
    usage: dict[str, Any] = field(default_factory=dict)
    raw_finish_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "elapsed_ms": self.elapsed_ms,
            "usage": self.usage,
            "finish_reason": self.raw_finish_reason,
        }


_THINK_TAG_RE = re.compile(r"</?(?:think|thinking)\b[^>]*>", re.IGNORECASE)


def strip_think_blocks(text: Any) -> str:
    """剥离模型正文中的 ``<think>`` / ``<thinking>`` 思维链块，只保留最终可见回复。

    采用线性深度计数扫描（非贪婪正则在嵌套/畸形混写时会把残留思维链暴露给下游）：
    - 完整块（含大小写混合、多块、属性）整块丢弃，块内草稿 JSON/代码围栏不干扰解析；
    - 未闭合 ``<think>``（推理被截断或网关漏发闭合标签）：丢弃自未闭合处起的全部尾部内容，
      绝不把未完成的思考草稿当最终结论；
    - 孤立的闭合标签直接丢弃，不吞掉其前后正常正文。
    非字符串入参返回空字符串；不含思维链标签的正常文本返回 ``text.strip()``。
    """
    if not isinstance(text, str):
        return ""
    depth = 0
    last = 0
    out: list[str] = []
    for m in _THINK_TAG_RE.finditer(text):
        if depth == 0:
            out.append(text[last : m.start()])
        if m.group(0).startswith("</"):
            depth = max(0, depth - 1)
        else:
            depth += 1
        last = m.end()
    if depth == 0:
        out.append(text[last:])
    return "".join(out).strip()


def normalize_base_url(url: str) -> str:
    """Normalize an OpenAI-compatible base URL.

    Users often paste the full ``.../chat/completions`` endpoint advertised by a
    gateway.  ``chat()`` appends ``/chat/completions`` itself, so strip the suffix
    and trailing slashes to avoid requesting ``.../chat/completions/chat/completions``.
    """
    base = (url or "").strip().rstrip("/")
    suffix = "/chat/completions"
    if base.lower().endswith(suffix):
        base = base[: -len(suffix)].rstrip("/")
    return base


def sanitize_base_url(url: str) -> str:
    """返回去敏后的规范化 ``base_url``，用于报告留档与端点一致性核验。

    与 ``normalize_base_url`` 同样去除尾部 ``/chat/completions`` 与多余斜杠，
    并额外剥离可能内嵌在 URL 里的 ``user:pass@`` 凭据、query 与 fragment，
    保证写入预检 JSON 的端点字段绝不携带密码或 token 参数。
    """
    if not isinstance(url, str):
        return ""
    raw = url.strip()
    if not raw:
        return ""
    try:
        p0 = urlparse(raw)
        without_q = (
            urlunparse((p0.scheme, p0.netloc, p0.path, "", "", ""))
            if p0.scheme and p0.netloc
            else raw
        )
    except ValueError:
        return ""
    base = normalize_base_url(without_q)
    if not base:
        return ""
    try:
        parsed = urlparse(base)
        port = parsed.port
    except ValueError:
        return ""
    if not parsed.scheme or not parsed.netloc:
        return base
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port is not None else host
    return urlunparse((parsed.scheme.lower(), netloc, parsed.path, "", "", ""))


_INVISIBLE_COPY_CHARS_TABLE = str.maketrans("", "", "\u200b\u200c\u200d\u2060\ufeff\u00ad")


def _repr_p(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return repr(_to_str_safe(value))


def _clean_copied_text(raw: Any) -> str:
    """清理从网页 / PDF / .env / PowerShell 复制文本时常夹带的零宽不可见字符与成对外层引号。

    对 Key、base_url、模型名均适用；只剥一层首尾成对的单/双引号，普通不含引号的字符串原样保留。
    额外保证结果不含孤立代理字符、不因超大 int str() 超限而抛 ValueError。
    """
    try:
        raw_nonnull = raw or ""
    except Exception:  # noqa: BLE001
        raw_nonnull = raw
    s = _clean_utf8(_to_str_safe(raw_nonnull)).translate(_INVISIBLE_COPY_CHARS_TABLE).strip()
    if len(s) >= 3 and s[0] in ("'", '"') and s[-1] == s[0]:
        s = s[1:-1].translate(_INVISIBLE_COPY_CHARS_TABLE).strip()
    return _clean_utf8(s)


def _api_key_format_problem(key: str) -> str | None:
    """返回非占位 API Key 的格式错误说明（绝不回显 Key 本体）；合法返回 None。"""
    if not key or key == "local-no-key":
        return None
    if key.lower().startswith("bearer "):
        return "包含了多余的 'Bearer ' 前缀（Authorization 头会自动添加，请只填密钥本体）"
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in key):
        return "内部含有空白或换行控制字符（可能误复制了多行文本，请只保留单行密钥本体）"
    if any(ord(ch) > 126 for ch in key):
        return "含有非 ASCII 字符（可能是中文全角引号或全角标点，请核对密钥本体）"
    return None


def _is_loopback_host(host: str) -> bool:
    h = str(host or "").strip().lower().rstrip(".")
    if not h:
        return False
    if h == "localhost" or h.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def base_url_problem(base_url: str) -> str | None:
    """返回 base URL 的配置问题；合法时返回 None。"""
    shown = redact_secrets(base_url)
    try:
        parsed = urlparse(str(base_url))
    except ValueError as exc:
        return f"模型端点地址无效：{shown!r}（{redact_secrets(str(exc))}）"
    if not base_url or parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return (
            f"模型端点地址无效：{shown!r}"
            "（需要以 http:// 或 https:// 开头并包含主机名）"
        )
    try:
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        return (
            f"模型端点地址无效：端口或主机格式非法（端口须为 1-65535 整数，{shown!r}）"
        )
    if port is not None and (port < 1 or port > 65535):
        return f"模型端点地址无效：端口超出范围（须为 1-65535，{shown!r}）"
    if (
        not host
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in (parsed.netloc or ""))
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in (parsed.path or ""))
    ):
        return (
            f"模型端点地址无效：主机名为空或地址含空白/控制字符（{shown!r}）"
        )
    if parsed.scheme.lower() == "http" and not _is_loopback_host(host):
        allow_http = os.environ.get("ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP", "").strip().lower() in (
            "1", "true", "yes",
        )
        if not allow_http:
            return (
                f"非本机回环端点禁止使用 http:// 明文传输（{shown!r} 会在网络中暴露 "
                "Bearer API Key 与提示词内容），请改用 https://；若为可信局域网自建模型服务，"
                "可显式设置 ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP=1"
            )
    return None


def resolve_config(
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> tuple[ProviderSpec, str, str, str]:
    """解析最终配置。返回 (spec, base_url, model, api_key)。

    优先级：显式参数 > 环境变量 > 预置规格。
    """
    raw_provider = provider if provider is not None else os.environ.get("ASSERTBOARD_LLM_PROVIDER", "")
    provider = str(raw_provider).strip().lower() if raw_provider else ""

    spec: ProviderSpec | None = None
    if provider:
        if provider not in PROVIDERS:
            raise LLMError(
                f"未知厂商 {provider!r}。可选: {', '.join(sorted(PROVIDERS))}"
            )
        spec = PROVIDERS[provider]
    else:
        # 按已有 key 自动推断，避免用户必须显式指定厂商
        generic = _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_API_KEY", ""))
        if not generic:
            for cand in PROVIDERS.values():
                if _clean_copied_text(os.environ.get(cand.key_env, "")):
                    spec = cand
                    break
        if spec is None:
            explicit_key_hint = api_key is not None and bool(str(api_key).strip())
            if generic or explicit_key_hint:
                source = "已设置 ASSERTBOARD_LLM_API_KEY" if generic else "已提供 api_key"
                raise LLMError(
                    f"{source}，但未指定厂商；请设置 ASSERTBOARD_LLM_PROVIDER（或直接传 provider=...）。"
                    f"可选厂商: {', '.join(sorted(PROVIDERS))}"
                )
            raise LLMError(
                "未找到模型 API key。请设置以下任一环境变量：\n"
                "  ASSERTBOARD_LLM_API_KEY（通用）\n"
                + "\n".join(f"  {p.key_env}（{p.name}）" for p in PROVIDERS.values())
            )

    explicit_key = _clean_copied_text(api_key) if api_key is not None else ""
    key = (
        explicit_key
        or _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_API_KEY", ""))
        or _clean_copied_text(os.environ.get(spec.key_env, ""))
    )
    if not key:
        if not spec.requires_api_key:
            key = "local-no-key"
        else:
            raise LLMError(f"未找到 {spec.name} 的 API key（环境变量 {spec.key_env}）")
    key_problem = _api_key_format_problem(key)
    if key_problem is not None:
        raise LLMError(f"{spec.name} 的 API Key 格式无效：{key_problem}")

    prov_base_env = _clean_copied_text(os.environ.get(f"ASSERTBOARD_LLM_BASE_URL_{spec.name.upper()}", ""))
    explicit_base = _clean_copied_text(base_url) if base_url else ""
    raw_base = (
        explicit_base
        or prov_base_env
        or _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_BASE_URL", ""))
        or spec.base_url
    )
    # 有效端点与预检归档/doctor/端点漂移门禁统一走 sanitize_base_url 口径：
    # 先剥离 query/fragment 与 userinfo 再规范化尾部 /chat/completions，
    # 避免 chat() 拼出 'https://host/v1?token=.../chat/completions' 或携带 user:pass@ 请求地址，
    # 保证预检记录的 base_url 就是实际请求的端点。非法端口等由下方 base_url_problem 拒绝。
    final_base = sanitize_base_url(raw_base) or normalize_base_url(raw_base)
    explicit_model = _clean_copied_text(model) if model else ""
    final_model = (
        explicit_model
        or _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_MODEL", ""))
        or spec.default_model
    )
    problem = base_url_problem(final_base)
    if problem:
        raise LLMError(redact_secrets(problem, key))

    return spec, final_base, final_model, key


_MAX_NONSTREAM_BODY_BYTES = 64 * 1024 * 1024
_SSE_MAX_TOTAL_LINES = 200_000
_SSE_MAX_TOTAL_CHARS = 32 * 1024 * 1024


def _close_quietly(obj: Any) -> None:
    """尽力关闭响应/HTTPError 句柄，忽略对象不支持 close 或关闭异常。"""
    try:
        fn = getattr(obj, "close", None)
        if callable(fn):
            fn()
    except Exception:  # noqa: BLE001
        pass


def _read_nonstream_body(resp: Any) -> str:
    """带字节上限读取非流式响应体；兼容只定义无参 ``read()`` 的自定义响应对象。"""
    max_b = _MAX_NONSTREAM_BODY_BYTES
    try:
        data = resp.read(max_b + 1)
    except TypeError:
        data = resp.read()
    if isinstance(data, str):
        if len(data) > max_b or len(data.encode("utf-8", errors="replace")) > max_b:
            raise LLMError(f"模型响应体超过大小上限（{max_b} 字节），已中止读取")
        return _clean_utf8(data)
    if isinstance(data, memoryview):
        data = data.tobytes()
    if not isinstance(data, (bytes, bytearray)):
        raise LLMError(f"模型响应体不是字节流（{type(data).__name__}）")
    if len(data) > max_b:
        raise LLMError(f"模型响应体超过大小上限（{max_b} 字节），已中止读取")
    return bytes(data).decode("utf-8-sig", errors="replace")


def _content_to_text(value: Any) -> str:
    """把 OpenAI 兼容接口的 content 归一化为纯文本。

    部分网关把 content 拆成内容块数组（如 ``[{"type": "text", "text": "..."}]``），
    或返回单个 ``{"text": "..."}`` 对象；此前只接受 str 会把整段回答误判为空内容。
    非文本块（图片、工具调用）被忽略，字符串块与 text 字段按顺序拼接。
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        text = value.get("text")
        if isinstance(text, str):
            return text
        nested = value.get("content")
        return nested if isinstance(nested, str) else ""
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
                else:
                    nested = item.get("content")
                    if isinstance(nested, str):
                        parts.append(nested)
        return "".join(parts)
    return ""


class _DuplicateJsonKeyError(ValueError):
    """模型网关响应 JSON 含重复键时立即中止，避免后键覆盖前键。"""


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateJsonKeyError(f"JSON 存在重复字段: {_clean_utf8(_to_str_safe(k))!r}")
        out[k] = v
    return out


def _parse_sse_stream(resp) -> tuple[str, str, str, dict[str, Any]]:
    """零依赖解析 OpenAI 兼容 SSE 流，返回 (content, model, finish_reason, usage)。

    兼容标准多行 ``data:`` 事件（按空行结束拼接）与每行一条独立 JSON 的简化网关流。
    网关/代理可能插入非对象 JSON、非数组 choices 或非对象 delta；这类帧一律跳过，
    且事件拼接解析失败时回退逐行解析，保证前面的坏帧不会吞掉后续好帧。
    """
    chunks: list[str] = []
    reasoning_chunks: list[str] = []
    non_sse_lines: list[str] = []
    error_detail = ""
    saw_sse = False
    model_seen = ""
    finish_reason = ""
    usage: dict[str, Any] = {}

    def _handle_obj(obj: Any) -> None:
        nonlocal error_detail, model_seen, finish_reason, usage
        if not isinstance(obj, dict):
            return
        err_obj = obj.get("error")
        if err_obj:
            if isinstance(err_obj, dict):
                detail = (
                    err_obj.get("message")
                    or err_obj.get("detail")
                    or json.dumps(err_obj, ensure_ascii=False)
                )
            else:
                detail = err_obj
            error_detail = _clean_utf8(_to_str_safe(detail))[:400]
            return
        if isinstance(obj.get("model"), str) and obj["model"]:
            model_seen = _clean_utf8(obj["model"])
        if isinstance(obj.get("usage"), dict) and obj["usage"]:
            usage = sanitize_usage(obj["usage"])
        choices = obj.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        c0 = choices[0]
        if not isinstance(c0, dict):
            return
        fr = c0.get("finish_reason")
        if isinstance(fr, str) and fr:
            finish_reason = _clean_utf8(fr)
        delta = c0.get("delta")
        if not isinstance(delta, dict):
            return
        content_piece = _clean_utf8(_content_to_text(delta.get("content")))
        if content_piece:
            chunks.append(content_piece)
        else:
            reasoning_piece = _clean_utf8(_content_to_text(delta.get("reasoning_content")))
            if reasoning_piece:
                reasoning_chunks.append(reasoning_piece)

    event_lines: list[str] = []
    event_chars = 0

    def _flush_event() -> None:
        nonlocal event_lines, event_chars, error_detail
        if not event_lines:
            return
        lines = event_lines
        event_lines = []
        event_chars = 0
        if len(lines) > 1:
            try:
                combined = json.loads("\n".join(lines), object_pairs_hook=_unique_json_fields)
                if isinstance(combined, dict):
                    _handle_obj(combined)
                    return
            except _DuplicateJsonKeyError as exc:
                if not error_detail:
                    error_detail = _clean_utf8(str(exc))
                return
            except (ValueError, RecursionError):
                pass
        for part in lines:
            try:
                obj = json.loads(part, object_pairs_hook=_unique_json_fields)
            except _DuplicateJsonKeyError as exc:
                if not error_detail:
                    error_detail = _clean_utf8(str(exc))
                return
            except (ValueError, RecursionError):
                # 非法 JSON、超长整数或病态深层嵌套都视为坏帧跳过。
                continue
            _handle_obj(obj)

    total_lines = 0
    total_chars = 0
    for raw_line in resp:
        total_lines += 1
        if isinstance(raw_line, (bytes, bytearray)):
            line = raw_line.decode("utf-8-sig", errors="replace").strip()
        else:
            line = _clean_utf8(_to_str_safe(raw_line)).lstrip("\ufeff").strip()
        total_chars += len(line)
        # 防止网关持续发心跳或垃圾帧导致永不结束（socket 读超时每帧都会重置）；
        # 达到全局行数/字符预算上限后停止消费并解析已收到的完整事件。
        if total_lines > _SSE_MAX_TOTAL_LINES or total_chars > _SSE_MAX_TOTAL_CHARS:
            break
        if not line:
            _flush_event()
            continue
        if line.startswith(":"):
            # SSE 注释/心跳行（如 ": ping"），忽略且不误当作非 SSE 响应体
            continue
        if not line.startswith("data:"):
            if not saw_sse and len(non_sse_lines) < 8192:
                non_sse_lines.append(line)
            continue
        saw_sse = True
        payload_s = line[5:].strip()
        if payload_s == "[DONE]":
            _flush_event()
            break
        event_lines.append(payload_s)
        event_chars += len(payload_s)
        if len(event_lines) >= 128 or event_chars >= 2_000_000:
            _flush_event()
    _flush_event()

    if not saw_sse and non_sse_lines:
        # 部分网关忽略 stream=true，直接返回普通 chat/completions JSON。
        return _parse_chat_json("\n".join(non_sse_lines), model_seen or "")
    text = _clean_utf8("".join(chunks) or "".join(reasoning_chunks))
    # 即使已经收到部分内容，只要流中出现 error 帧就说明本次生成未正常完成，
    # 不能把半截输出当作成功结果交给复核/生成逻辑。
    if error_detail:
        raise LLMError(f"模型网关流式返回错误：{error_detail}")
    return text, model_seen, finish_reason, usage


def _parse_chat_json(
    raw: str, final_model: str
) -> tuple[str, str, str, dict[str, Any]]:
    """解析非流式 chat/completions 响应，所有结构异常统一转成 LLMError。"""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8-sig", errors="replace")
    if not isinstance(raw, str):
        raise LLMError(f"模型响应不是文本（{type(raw).__name__}）")
    raw = raw.lstrip("\ufeff")
    try:
        data = json.loads(raw, object_pairs_hook=_unique_json_fields)
    except _DuplicateJsonKeyError as exc:
        raise LLMError(_clean_utf8(f"模型响应 JSON 存在重复字段：{exc}")) from exc
    except (ValueError, RecursionError) as exc:
        raise LLMError(f"模型响应不是合法 JSON（前 300 字符）：{raw[:300]}") from exc
    if not isinstance(data, dict):
        raise LLMError(
            f"模型响应顶层不是 JSON 对象（{type(data).__name__}，前 400 字符）：{raw[:400]}"
        )
    choices = data.get("choices")
    err_obj = data.get("error")
    if err_obj:
        # 与流式解析一致：只要响应带非空 error 就视为失败（即使同时夹带 choices），
        # 且 error 缺少 message 时保留 detail 或完整 JSON 细节，不能诊断成 "None"。
        if isinstance(err_obj, dict):
            detail = (
                err_obj.get("message")
                or err_obj.get("detail")
                or json.dumps(err_obj, ensure_ascii=False)
            )
        else:
            detail = err_obj
        raise LLMError(_clean_utf8(f"模型网关返回错误：{_to_str_safe(detail)[:400]}"))
    if not isinstance(choices, list) or not choices:
        raise LLMError(f"模型响应缺少 choices 字段：{json.dumps(data, ensure_ascii=False)[:400]}")
    c0 = choices[0]
    if not isinstance(c0, dict):
        raise LLMError(
            f"模型响应 choices[0] 不是 JSON 对象（{type(c0).__name__}）："
            f"{json.dumps(data, ensure_ascii=False)[:400]}"
        )
    msg = c0.get("message")
    if msg is None:
        msg = {}
    if not isinstance(msg, dict):
        raise LLMError(
            f"模型响应 choices[0].message 不是 JSON 对象（{type(msg).__name__}）："
            f"{json.dumps(data, ensure_ascii=False)[:400]}"
        )
    raw_usage = data.get("usage")
    usage: dict[str, Any] = sanitize_usage(raw_usage)
    content = _content_to_text(msg.get("content"))
    if not content:
        content = _content_to_text(msg.get("reasoning_content"))
    content = _clean_utf8(content) if isinstance(content, str) else _to_str_safe(content)
    raw_model = data.get("model")
    model_seen = (
        _clean_utf8(raw_model) if isinstance(raw_model, str) and raw_model
        else _clean_utf8(_to_str_safe(final_model))
    )
    finish_reason = _clean_utf8(_to_str_safe(c0.get("finish_reason") or ""))
    return content, model_seen, finish_reason, usage


_TRANSIENT_HTTP_CODES = (502, 503, 504, 520, 522, 524)

# 硬账单/余额不足信号：即使部分网关或 OpenAI 用 HTTP 429 携带这些码返回，也视为余额耗尽
_BILLING_QUOTA_KEYWORDS = (
    "insufficient_quota",
    "insufficient_balance",
    "insufficient balance",
    "out of credits",
    "余额不足",
    "欠费",
    "额度不足",
    "额度已用完",
)

# 泛化配额措辞：既可能指账户总额度，也可能是 RPM/TPM 速率配额（需结合限流特征区分）
_GENERIC_QUOTA_KEYWORDS = (
    "quota exceeded",
    "exceeded your current quota",
)

_QUOTA_KEYWORDS = _BILLING_QUOTA_KEYWORDS + _GENERIC_QUOTA_KEYWORDS

# 速率限流特征（RPM/TPM/每秒每分钟配额/限流冷却），不应触发欠费熔断
_RATE_LIMIT_KEYWORDS = (
    "rate_limit",
    "rate limit",
    "ratelimit",
    "too many requests",
    "requests per",
    "tokens per",
    "per minute",
    "per second",
    "每分钟",
    "每秒",
    "限流",
    "请求频率",
    "请求过于频繁",
    "并发超限",
    "retry in ",
    "retry after",
    "retry-after",
)


def _has_status_marker(low: str, code: int) -> bool:
    s = str(code)
    return any(
        tok in low
        for tok in (
            f"http {s}",
            f"http status code: {s}",
            f"status {s}",
            f"code {s}",
            f"error {s}",
            f'"code": {s}',
            f'"code":{s}',
            f'"status": {s}',
            f'"status":{s}',
        )
    )


def _classify_billing_quota(low: str, code: int | None = None) -> bool:
    if code == 402 or _has_status_marker(low, 402):
        return True
    # 1. 硬账单关键词：真实欠费/硬配额耗尽（兼容 429 insufficient_quota）
    if any(k in low for k in _BILLING_QUOTA_KEYWORDS):
        return True
    # 2. 无硬账单信号，但有 HTTP 429 或速率限流特征：是限流而非欠费（如 Gemini 429 "Quota exceeded ... per minute"）
    if code == 429 or _has_status_marker(low, 429):
        return False
    if any(k in low for k in _RATE_LIMIT_KEYWORDS):
        return False
    # 3. 纯 quota exceeded 文案且无速率特征：按原口径归为配额耗尽
    return any(k in low for k in _GENERIC_QUOTA_KEYWORDS)


def _is_quota_error(code: int, detail: str) -> bool:
    return _classify_billing_quota((detail or "").lower(), code=code)


def is_quota_error_text(text: str) -> bool:
    """兜底识别已经格式化成字符串的余额/配额不足错误（用于熔断重试与并发调度）。

    注意区分 HTTP 429 / RPM 速率限流（可稍后恢复）与 402 / insufficient_quota 欠费，
    避免 Gemini 等返回 ``429 Quota exceeded ... per minute`` 时误触发欠费熔断。
    """
    if not isinstance(text, str) or not text:
        return False
    return _classify_billing_quota(text.lower())


def is_rate_limit_error_text(text: str) -> bool:
    """识别 HTTP 429 / RPM·TPM 限流等速率限制错误（供提示与退避调度，区别于欠费熔断）。"""
    if not isinstance(text, str) or not text:
        return False
    low = text.lower()
    if _has_status_marker(low, 429):
        return True
    return any(k in low for k in _RATE_LIMIT_KEYWORDS) and not any(
        k in low for k in ("余额不足", "欠费", "insufficient_balance", "out of credits")
    )


_NON_RETRYABLE_CONTEXT_PHRASES = (
    "context_length_exceeded",
    "context length exceeded",
    "context_length exceeded",
    "maximum context length",
    "exceeds the maximum context",
    "exceeds context length",
    "exceed the context length",
    "context window exceeded",
    "context window limit",
    "exceeds context window",
    "exceed context window",
    "prompt is too long",
    "input is too long",
    "prompt too long",
    "input too long",
    "too many tokens in request",
    "too many input tokens",
    "超出上下文",
    "输入过长",
    "输入文本过长",
    "提示词过长",
)


def is_non_retryable_request_error(text: str) -> bool:
    """识别「原样重发同一请求也不会成功」的永久性请求错误（用于防轮询空耗预算）。

    典型场景：上下文长度/max_tokens 超出模型窗口（``context_length_exceeded`` 等）、
    HTTP 401 / ``invalid_api_key`` 密钥无效、模型名不存在（``model_not_found``）。
    明确排除欠费（由配额熔断处理）与 HTTP 429 / 速率限流（必须允许稍后恢复重试），
    也不把 5xx/超时/连接重置等瞬态错误误判为永久错误。
    """
    if not isinstance(text, str) or not text.strip():
        return False
    low = text.lower()
    if (
        is_quota_error_text(text)
        or is_rate_limit_error_text(text)
        or _has_status_marker(low, 402)
        or _has_status_marker(low, 429)
    ):
        return False

    # 1) 上下文窗口 / max_tokens 超限（HTTP 400/422，或网关未带状态码时的明确措辞）
    if any(p in low for p in _NON_RETRYABLE_CONTEXT_PHRASES):
        return True
    if "上下文长度" in low and ("超" in low or "上限" in low):
        return True
    if "requested tokens" in low and "exceed" in low:
        return True
    if ("max_tokens" in low or "max_completion_tokens" in low) and any(
        w in low for w in ("exceed", "too large", "too big", "greater than", "超出", "超过")
    ):
        return True

    return _is_auth_or_model_fatal(text)


def _is_auth_or_model_fatal(text: str) -> bool:
    """认证/密钥无效、模型不存在或无权限访问模型（与提示词长度无关的复核员级致命错误）。"""
    if not isinstance(text, str) or not text.strip():
        return False
    low = text.lower()
    if (
        is_quota_error_text(text)
        or is_rate_limit_error_text(text)
        or _has_status_marker(low, 402)
        or _has_status_marker(low, 429)
    ):
        return False

    # 1) 身份认证 / API Key 无效（401 或明确密钥无效文案）
    if _has_status_marker(low, 401) or any(
        p in low
        for p in (
            "invalid_api_key",
            "invalid api key",
            "incorrect api key",
            "incorrect_api_key",
            "invalid authentication",
            "authentication failed",
            "api key 无效",
            "api key无效",
            "密钥无效",
            "无效的密钥",
        )
    ):
        return True

    # 2) 模型名不存在或无权限访问该模型（区别于上下文长度超限）
    if (
        "model not found" in low
        or "model_not_found" in low
        or "模型不存在" in low
        or "未找到模型" in low
        or ("does not exist" in low and ("model" in low or "模型" in low))
        or "does not have access to model" in low
        or "do not have access to model" in low
        or "无权访问模型" in low
        or "没有权限访问模型" in low
    ):
        return True
    return False


def is_reviewer_fatal_request_error(text: str) -> bool:
    """识别「复核员级致命请求错误」（401 密钥无效、认证失败、模型不存在/无权限）。

    与 ``context_length_exceeded`` 等**提示词级**不可重试错误的区别：
    后者只说明当前这条提示词太长，同一复核员换一条更短的断言仍可能成功；
    而密钥无效/模型名写错与该复核员的所有提示词无关，继续对后续断言发起请求
    只会 100% 重复失败。因此本函数结果可用于在 ``ReviewerHealth`` 中熔断该
    复核员本批剩余调用位（同时严格排除欠费 402 与限流 429，绝不与配额熔断混淆）。
    """
    return _is_auth_or_model_fatal(text)


def _is_transient_transport_error(exc: BaseException) -> bool:
    """判断是否为远端瞬断/连接重置等可安全重试的传输层异常。"""
    if isinstance(
        exc,
        (
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
        ),
    ):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(
            reason,
            (
                ConnectionResetError,
                ConnectionAbortedError,
                BrokenPipeError,
                http.client.RemoteDisconnected,
                http.client.IncompleteRead,
            ),
        ):
            return True
        msg = str(reason or "").lower()
        if any(tok in msg for tok in ("10054", "connection reset", "remote end closed", "eof occurred", "unexpected eof")):
            return True
    return False


def chat(
    messages: list[dict[str, str]],
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 16384,
    timeout: float = 120.0,
    stream: bool = False,
    transport_retries: int | None = None,
) -> ChatResult:
    """调用 chat/completions。

    temperature 默认 0：断言生成是确定性任务，不需要发散。
    - 若网关在非流式模式下返回 HTTP 504/524（如 Cloudflare 120s 网关超时），
      自动改用 SSE 流式重试。
    - 若遇到远端 TCP 瞬断（WinError 10054 / RemoteDisconnected）或网关 502/503/520/522，
      自动做有限次退避重试（默认 2 次，可通过 ASSERTBOARD_LLM_RETRIES 配置），
      对 401/402/余额不足等非瞬态错误绝不掩盖并给出明确提醒。
    """
    spec, final_base, final_model, key = resolve_config(provider, model, base_url, api_key)
    if not isinstance(messages, list) or not messages:
        raise LLMError("messages 必须是非空数组")
    for idx, message in enumerate(messages):
        if not isinstance(message, dict):
            raise LLMError(
                f"messages[{idx}] 必须是 JSON 对象，实际为 {type(message).__name__}"
            )
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, (int, float))
        or (isinstance(temperature, int) and temperature.bit_length() > 1024)
        or not math.isfinite(temperature)
        or temperature < 0
    ):
        raise LLMError(f"temperature 必须是有限非负数，实际 {_repr_p(temperature)}")
    if (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or max_tokens < 1
        or max_tokens.bit_length() > 31
    ):
        raise LLMError(f"max_tokens 必须是正整数，实际 {_repr_p(max_tokens)}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or (isinstance(timeout, int) and timeout.bit_length() > 1024)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise LLMError(f"timeout 必须是有限正数，实际 {_repr_p(timeout)}")
    use_stream_init = stream or os.environ.get("ASSERTBOARD_LLM_STREAM", "").strip() in ("1", "true", "yes")
    if transport_retries is None:
        raw_ret = os.environ.get("ASSERTBOARD_LLM_RETRIES", "").strip()
        try:
            max_transport_retries = max(0, min(5, int(raw_ret))) if raw_ret else 2
        except (ValueError, TypeError, OverflowError):
            max_transport_retries = 2
    else:
        try:
            if isinstance(transport_retries, bool):
                raise ValueError("bool transport_retries")
            max_transport_retries = max(0, min(5, int(transport_retries)))
        except (TypeError, ValueError, OverflowError):
            max_transport_retries = 2

    def _do_request(use_stream: bool) -> tuple[str, str, str, dict[str, Any], int]:
        # 传输层出站兜底：不修改调用方 messages，序列化前剔除文本里夹带的密钥（幂等）
        safe_messages = redact_outbound_value(messages, extra_keys=(key,))
        payload: dict[str, Any] = {
            "model": final_model,
            "messages": safe_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": use_stream,
        }
        if use_stream:
            payload["stream_options"] = {"include_usage": True}

        url = f"{final_base}/chat/completions"
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                # 部分网关会拦截默认的 Python UA
                "User-Agent": "assertboard/0.1 (+https://github.com/hyr106/assertboard)",
            },
        )

        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if use_stream:
                    content, model_seen, finish_reason, usage = _parse_sse_stream(resp)
                    elapsed_ms = int((time.monotonic() - started) * 1000)
                    return content, model_seen or final_model, finish_reason, usage, elapsed_ms
                raw = _read_nonstream_body(resp)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            content, model_seen, finish_reason, usage = _parse_chat_json(raw, final_model)
        except LLMError as exc:
            raise LLMError(redact_secrets(exc, key)) from exc
        return content, model_seen, finish_reason, usage, elapsed_ms

    # 外层 url 仅用于错误消息展示（真实请求 URL 在 _do_request 内用清洗后的 final_base 构造）：
    # 保留原 netloc 交由下方 redact_secrets(url, key) 把内嵌口令标成 ***REDACTED***，
    # 同时去掉 query/fragment 并把 /chat/completions 拼在干净路径末尾，既不泄露密码本体也不破坏路径。
    raw_base_err = (
        (_clean_copied_text(base_url) if base_url else "")
        or _clean_copied_text(
            os.environ.get(f"ASSERTBOARD_LLM_BASE_URL_{spec.name.upper()}", "")
        )
        or _clean_copied_text(os.environ.get("ASSERTBOARD_LLM_BASE_URL", ""))
        or spec.base_url
    )
    try:
        _pu = urlparse(raw_base_err)
        if _pu.scheme and _pu.netloc:
            err_base = urlunparse(
                (_pu.scheme, _pu.netloc, normalize_base_url(_pu.path), "", "", "")
            )
        else:
            err_base = normalize_base_url(raw_base_err)
    except ValueError:
        err_base = final_base
    url = f"{err_base}/chat/completions"
    use_stream = use_stream_init
    stream_fallback_used = False
    attempt = 0
    while True:
        try:
            content, model_seen, finish_reason, usage, elapsed_ms = _do_request(use_stream)
            break
        except urllib.error.HTTPError as exc:
            if not use_stream and exc.code in (504, 524) and not stream_fallback_used:
                # 504/524 的流式兜底单独记账：即使前面的 5xx/瞬断重试已经
                # 用完次数，也保证至少真正发出一次 SSE 请求，而不是只把
                # 标志改成 True 就放弃。
                use_stream = True
                stream_fallback_used = True
                _close_quietly(exc)
                continue
            if exc.code in _TRANSIENT_HTTP_CODES and attempt < max_transport_retries:
                attempt += 1
                _close_quietly(exc)
                time.sleep(min(4.0, 1.5 * attempt))
                continue
            detail = ""
            try:
                detail = redact_secrets(
                    exc.read().decode("utf-8", errors="replace")[:600], key
                )
            except Exception:
                pass
            hint = {
                401: "API key 无效或已过期",
                402: "账户余额不足",
                403: "无权访问该模型",
                404: "模型名不存在或端点路径错误",
                429: "触发限流或配额不足，请稍后重试或检查账户余额",
                524: "网关等待首字节超时（已尝试流式重试仍失败）",
            }.get(exc.code, "")
            is_billing_quota = _is_quota_error(exc.code, detail)
            quota_alert = (
                f"\n【余额/额度提醒】检测到 {spec.name}/{final_model} 可能余额不足或配额耗尽，"
                f"请检查充值或更换 {spec.key_env}。"
                if is_billing_quota
                else ""
            )
            rate_hint = ""
            if exc.code == 429 and not is_billing_quota:
                ra = ""
                try:
                    hdrs = getattr(exc, "headers", None)
                    if hdrs is not None and hasattr(hdrs, "get"):
                        raw_ra = hdrs.get("Retry-After")
                        if raw_ra is not None:
                            ra = redact_secrets(_to_str_safe(raw_ra)[:64], key).strip()
                except Exception:  # noqa: BLE001 - 头信息异常不影响主错误抛出
                    ra = ""
                rate_hint = "\n【速率限流提示】属 429 速率限制而非余额耗尽，请稍后重跑 --resume 补齐未完成槽位"
                if ra:
                    rate_hint += f"（Retry-After: {ra}）"
            raise LLMError(
                f"模型调用失败 HTTP {exc.code}（{spec.name} / {final_model}）"
                + (f"：{hint}" if hint else "")
                + quota_alert
                + rate_hint
                + (f"\n响应: {detail}" if detail else "")
            ) from exc
        except (
            urllib.error.URLError,
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
        ) as exc:
            if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError):
                raise LLMError(f"模型调用超时（{timeout}s）：{redact_secrets(url, key)}") from exc
            if _is_transient_transport_error(exc) and attempt < max_transport_retries:
                attempt += 1
                time.sleep(min(4.0, 1.5 * attempt))
                continue
            reason = redact_secrets(
                exc.reason if isinstance(exc, urllib.error.URLError) else exc, key
            )
            raise LLMError(
                f"无法连接模型端点 {redact_secrets(url, key)}\n原因: {reason}\n"
                "若处于需要代理的网络环境，请确认 HTTPS_PROXY 已正确设置。"
            ) from exc
        except TimeoutError as exc:
            raise LLMError(f"模型调用超时（{timeout}s）：{redact_secrets(url, key)}") from exc
        except (
            ValueError,
            RecursionError,
            http.client.InvalidURL,
            TypeError,
            UnicodeError,
        ) as exc:
            raise LLMError(
                f"模型端点或请求无效（{spec.name} / {final_model}）："
                f"{type(exc).__name__}: {redact_secrets(_to_str_safe(exc), key)}"
            ) from exc
        except OSError as exc:
            raise LLMError(
                f"模型网络调用失败（{redact_secrets(url, key)}）："
                f"{type(exc).__name__}: {redact_secrets(_to_str_safe(exc), key)}"
            ) from exc
        except http.client.HTTPException as exc:
            raise LLMError(
                f"模型网关响应异常（{spec.name} / {final_model}）："
                f"{type(exc).__name__}: {redact_secrets(_to_str_safe(exc), key)}"
            ) from exc

    def _truncated() -> LLMError:
        details = usage.get("completion_tokens_details") if isinstance(usage, dict) else None
        reasoning = details.get("reasoning_tokens") if isinstance(details, dict) else None
        tokens = usage.get("completion_tokens") if isinstance(usage, dict) else None
        return LLMError(
            f"模型输出被 max_tokens={max_tokens} 截断（finish_reason={finish_reason!r}）。"
            f"已生成 {tokens if tokens is not None else '未知'} tokens"
            + (f"，其中 reasoning_tokens={reasoning}" if reasoning else "")
            + "。\n推理模型的 reasoning_tokens 计入该预算，请调大 max_tokens 后重试。"
        )

    if str(finish_reason or "").strip().lower() in ("length", "max_tokens", "max_output_tokens"):
        raise _truncated()

    if not isinstance(content, str) or not content.strip():
        raise LLMError(
            f"模型返回空内容（finish_reason={finish_reason!r}）。"
            "该模型可能不支持此用法，或全部预算被 reasoning 占用。"
        )

    return ChatResult(
        content=content,
        model=model_seen,
        provider=spec.name,
        elapsed_ms=elapsed_ms,
        usage=usage,
        raw_finish_reason=finish_reason,
    )
