"""模型接入：自然语言设计意图 -> 可机械判定的断言集。

模块划分：
- provider.py  OpenAI 兼容接口调用（零依赖，urllib）
- prompt.py    提示词与 kind 规格表（与求值器注册表交叉校验）
- generate.py  生成 + 四层校验 + 重试

对外入口：generate_assertions()
"""

from .generate import (
    Attempt,
    GenerationError,
    GenerationResult,
    extract_json,
    generate_assertions,
    validate_assertions,
)
from .prompt import KIND_SPECS, SpecDriftError, build_system_prompt, netlist_summary
from .provider import (
    PROVIDERS,
    ChatResult,
    LLMError,
    chat,
    is_non_retryable_request_error,
    is_quota_error_text,
    is_rate_limit_error_text,
    is_reviewer_fatal_request_error,
    redact_outbound_text,
    redact_outbound_value,
    redact_secrets,
    resolve_config,
    sanitize_base_url,
    sanitize_usage,
    strip_think_blocks,
)

__all__ = [
    "Attempt",
    "ChatResult",
    "GenerationError",
    "GenerationResult",
    "KIND_SPECS",
    "LLMError",
    "PROVIDERS",
    "SpecDriftError",
    "build_system_prompt",
    "chat",
    "extract_json",
    "generate_assertions",
    "is_non_retryable_request_error",
    "is_quota_error_text",
    "is_rate_limit_error_text",
    "is_reviewer_fatal_request_error",
    "netlist_summary",
    "redact_outbound_text",
    "redact_outbound_value",
    "redact_secrets",
    "resolve_config",
    "sanitize_base_url",
    "sanitize_usage",
    "strip_think_blocks",
    "validate_assertions",
]
