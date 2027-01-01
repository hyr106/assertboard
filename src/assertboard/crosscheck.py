"""多模型交叉验证（crosscheck）。

规划中的核心功能之一：同一批判定结果由多个模型**独立**复核，
分歧项自动升级为人工复核项。

三条硬规则（违反任何一条都会让"交叉验证"退化成"多模型投票背书"）：

1. **模型票数不得翻转引擎判定。** 引擎判定来自工程真实数据（网表 / PCB / 生产文件），
   模型只提供第二意见。报告里 `engine_verdict` 永远不变，模型结论只影响
   `outcome` 与是否升级为人工复核。
2. **不完整即升级。** 任一复核员调用失败或响应不合法，该项**不得**算作"一致"。
   把失败当作同意，等于用更少的模型冒充更多的模型。
3. **复核员互相不可见。** 每个模型只看到断言、意图来源与引擎证据，
   看不到其他模型的结论——否则第二个模型只是在附和第一个。

模型复核**不替代取证**：模型不重新读工程文件，只判断「判定是否与给出的证据一致、
证据是否足以支撑该结论」。它能发现的是"判定与证据不一致"或"证据不足"，
发现不了取证层本身的盲区（那需要新的断言类型或新的证据源）。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime
import hashlib
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .assertion import Assertion, Report, Result, Verdict
from .engine import load_assertions, run_case
from .llm.provider import (
    LLMError,
    chat,
    is_non_retryable_request_error,
    is_quota_error_text,
    is_reviewer_fatal_request_error,
    redact_outbound_text,
    redact_outbound_value,
    redact_secrets,
    sanitize_usage,
    strip_think_blocks,
)

VALID_VERDICTS = ("PASS", "FAIL", "UNVERIFIABLE", "ERROR")
CONFIDENCES = ("high", "medium", "low")

#: 复核结论的四种状态。escalated 只在 consensus 之外为真。
OUTCOME_CONSENSUS = "consensus"
OUTCOME_DISPUTED = "disputed"
OUTCOME_INCOMPLETE = "incomplete"
OUTCOME_FAILED = "failed"
OUTCOME_SKIPPED = "skipped"
#: 复核员理由与结论疑似自相矛盾（启发式命中）。与"不完整即升级"同源：
#: 自相矛盾的复核不能当作有效第二意见，因此不得计入 consensus。
OUTCOME_SUSPECT = "suspect"

ESCALATED_OUTCOMES = (
    OUTCOME_DISPUTED,
    OUTCOME_INCOMPLETE,
    OUTCOME_FAILED,
    OUTCOME_SUSPECT,
)


class CrosscheckError(RuntimeError):
    """交叉验证无法执行（配置错误、断言 ID 不存在等）。"""


def _no_surrogates(s: str) -> str:
    """清除字符串中的孤立代理字符（普通字符串零开销原样返回）。"""
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", errors="replace").decode("utf-8")


def _safe_str(value: Any) -> str:
    """安全调用 str()：自定义对象 __str__ 抛错或超大整数转字符串超限时回退占位文本。"""
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001 - 异常隔离边界内绝不因异常对象自身 __str__ 损坏而外抛
        return "<unprintable>"
    return _no_surrogates(s)


def _safe_repr(value: Any) -> str:
    """安全 repr()：超大 int repr 溢出时回退到已清洗字符串的 repr。"""
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return repr(_safe_str(value))


class _DuplicateJsonKeyError(ValueError):
    """JSON 对象中存在重复键（需与普通解析失败区分，避免被容错正则掩盖）。"""


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateJsonKeyError(f"JSON 存在重复字段: {_safe_repr(k)}")
        out[k] = v
    return out


def _clean_json_strings(value: Any, _depth: int = 0) -> Any:
    """递归清洗 JSON 负载中的孤立代理（无代理字符串/键完全不变，哈希兼容）。"""
    if _depth > 32:
        return value
    if isinstance(value, str):
        return _no_surrogates(value)
    if isinstance(value, dict):
        return {
            (_no_surrogates(k) if isinstance(k, str) else k): _clean_json_strings(v, _depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_clean_json_strings(x, _depth + 1) for x in value]
    if isinstance(value, tuple):
        return tuple(_clean_json_strings(x, _depth + 1) for x in value)
    return value


def assertion_spec_sha256(a: Assertion | None) -> str:
    """断言定义的语义指纹（16 位十六进制）。

    断点续跑（--resume）必须确认「同一条断言的规格没有变化」，
    否则只改参数/描述不改 ID 时会误复用旧复核结论。只取影响提示词
    与判定的字段，与 JSON 键顺序和空白无关。
    """
    if a is None:
        return ""
    payload = {
        "id": a.id,
        "kind": a.kind,
        "description": a.description,
        "params": a.params,
        "source": a.source,
        "severity": a.severity,
    }
    raw = json.dumps(_clean_json_strings(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class ReviewerHealth:
    """同一批复核内的复核员级熔断状态（线程安全）。

    当某复核员返回余额/配额不足（HTTP 402 / insufficient_quota 等）时，
    说明继续重试或对其他断言再次调用只会白白消耗配额，因此后续该复核员的
    调用位直接标记为跳过，并在结果中保留首次错误原因。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._quota_exhausted: dict[str, str] = {}
        self._fatal_requests: dict[str, str] = {}
        self.skipped_calls = 0
        self.fatal_skipped_calls = 0

    def quota_error(self, reviewer: str) -> str:
        with self._lock:
            return self._quota_exhausted.get(_safe_str(reviewer), "")

    def mark_quota(self, reviewer: str, error: str) -> None:
        key = _safe_str(reviewer)
        val = _safe_str(error)
        with self._lock:
            if key not in self._quota_exhausted:
                self._quota_exhausted[key] = val

    def count_skip(self) -> None:
        with self._lock:
            self.skipped_calls += 1

    def fatal_error(self, reviewer: str) -> str:
        with self._lock:
            return self._fatal_requests.get(_safe_str(reviewer), "")

    def mark_fatal(self, reviewer: str, error: str) -> None:
        key = _safe_str(reviewer)
        val = _safe_str(error)
        with self._lock:
            if key not in self._fatal_requests:
                self._fatal_requests[key] = val

    def count_fatal_skip(self) -> None:
        with self._lock:
            self.fatal_skipped_calls += 1

    def fatal_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "triggered": bool(self._fatal_requests),
                "reviewers": {_safe_str(k): _safe_str(v) for k, v in self._fatal_requests.items()},
                "skipped_calls": self.fatal_skipped_calls,
            }

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "triggered": bool(self._quota_exhausted),
                "reviewers": {_safe_str(k): _safe_str(v) for k, v in self._quota_exhausted.items()},
                "skipped_calls": self.skipped_calls,
            }


class CallBudget:
    """整批交叉验证的硬性模型调用次数上限（线程安全，0 表示不限）。"""

    def __init__(self, limit: int = 0) -> None:
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 0
            or limit.bit_length() > 63
        ):
            raise ValueError(f"CallBudget limit 必须是非负整数（0 表示不限），实际 {_safe_str(limit)}")
        self.limit = limit
        self.used = 0
        self.blocked = 0
        self._lock = threading.Lock()

    def reserve(self) -> bool:
        with self._lock:
            if self.limit and self.used >= self.limit:
                self.blocked += 1
                return False
            self.used += 1
            return True

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "limit": self.limit,
                "used": self.used,
                "blocked": self.blocked,
                "exhausted": bool(self.limit and self.blocked),
            }


class ReviewParseError(ValueError):
    """单个复核员的响应不合法。"""


@dataclass(frozen=True)
class Reviewer:
    """一个复核员 = 厂商 + 模型。"""

    provider: str
    model: str

    @property
    def name(self) -> str:
        return f"{self.provider}/{self.model}"


def canonical_reviewer_name(raw: str) -> str:
    """按 ``_parse_reviewer_list`` 同一字符串规则规范化 ``厂商/模型`` 标识（不校验 PROVIDERS 白名单）。

    厂商部分 ``strip().lower()``、模型部分 ``strip()`` 后拼成 ``厂商/模型``；
    拆不出非空两侧时返回 ``raw.strip()``。供 manifest、预检、记录守卫与批量执行器
    统一复核员标识口径，避免大小写/首尾空白差异导致预检、续跑与核验互相不认。
    """
    if not isinstance(raw, str):
        return _safe_str(raw).strip()
    if "/" not in raw:
        return raw.strip()
    p, m = raw.split("/", 1)
    p, m = p.strip().lower(), m.strip()
    return f"{p}/{m}" if p and m else raw.strip()


def _parse_reviewer_list(items: list[str] | None) -> list[Reviewer]:
    """解析 ``--reviewer 厂商/模型`` 列表（不检查最少数量）。"""
    from .llm.provider import PROVIDERS

    if items is not None and not isinstance(items, (list, tuple, set, frozenset)):
        raise CrosscheckError(f"--reviewer 列表必须是字符串序列，实际 {type(items).__name__}")
    if not items:
        raise CrosscheckError(
            "必须用 --reviewer 指定复核员，形如 厂商/模型，例如 "
            "--reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra"
        )

    out: list[Reviewer] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise CrosscheckError(f"--reviewer 条目必须是字符串，实际 {type(item).__name__}")
        if "/" not in item:
            raise CrosscheckError(f"--reviewer 需形如 厂商/模型，收到 {item!r}")
        provider, model = item.split("/", 1)
        provider, model = provider.strip().lower(), model.strip()
        if provider not in PROVIDERS:
            raise CrosscheckError(
                f"未知厂商 {provider!r}；可选: {', '.join(sorted(PROVIDERS))}"
            )
        if not model:
            raise CrosscheckError(f"模型名为空: {item!r}")
        r = Reviewer(provider, model)
        if r.name in seen:
            raise CrosscheckError(f"复核员重复: {r.name}（同一模型复核两次不构成交叉验证）")
        seen.add(r.name)
        out.append(r)
    return out


def parse_reviewers(items: list[str] | None) -> list[Reviewer]:
    """解析交叉验证复核员列表；至少 2 个，单模型属自查。"""
    out = _parse_reviewer_list(items)
    if len(out) < 2:
        raise CrosscheckError(
            f"交叉验证至少需要 2 个复核员，当前只有 {len(out)} 个。"
            "单模型属自查，不构成交叉验证。"
        )
    return out


def parse_probe_reviewers(items: list[str] | None, *, minimum: int = 1) -> list[Reviewer]:
    """解析预检复核员列表；预检允许逐个探测单个复核员。"""
    if (
        isinstance(minimum, bool)
        or not isinstance(minimum, int)
        or minimum.bit_length() > 31
    ):
        raise CrosscheckError(f"minimum 必须是整数，实际 {_safe_repr(minimum)}")
    out = _parse_reviewer_list(items)
    if len(out) < max(1, minimum):
        raise CrosscheckError(f"至少需要 {minimum} 个复核员，当前只有 {len(out)} 个。")
    return out


def _coerce_path(value: Any, label: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise CrosscheckError(f"{label}必须是非空字符串或路径对象，实际 {_safe_repr(value)}")
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise CrosscheckError(f"{label}路径对象无效: {type(value).__name__}: {_safe_str(exc)}") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise CrosscheckError(f"{label}必须是非空字符串，实际 {_safe_repr(raw)}")
    return raw


def reviewers_from_manifest(manifest_path: str) -> list[Reviewer]:
    """从阶段 4 ``manifest.json`` 读取复核员列表（供预检 ``--manifest`` 使用）。

    纯本地读取，绝不发起网络调用；文件缺失、JSON 非法或 reviewers 字段不合法时抛 CrosscheckError。
    """
    manifest_s = _coerce_path(manifest_path, "manifest 路径")
    try:
        with open(manifest_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError as exc:
        raise CrosscheckError(f"manifest 文件不存在: {_safe_str(manifest_s)}") from exc
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise CrosscheckError(f"manifest 文件不可读或不是合法 JSON: {_safe_str(exc)}") from exc
    if not isinstance(data, dict):
        raise CrosscheckError("manifest 顶层必须是 JSON 对象")
    raw = data.get("reviewers")
    if not isinstance(raw, list) or not raw:
        raise CrosscheckError("manifest 缺少非空 reviewers 数组")
    for i, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            raise CrosscheckError(
                f"manifest reviewers[{i}] 必须是非空字符串（厂商/模型），实际 {_safe_str(item)!r}"
            )
    return parse_probe_reviewers(raw, minimum=1)


#: 提示词版本。改动 SYSTEM_PROMPT 的语义（尤其判定口径）时必须递增，
#: 运行记录里会写入版本与指纹，否则"同一份记录"无法证明用的是哪版提示词。
#:
#: v2 起因：真实交叉验证（docs/crosscheck-runs/）里 3/4 模型对 C2-3 答 PASS，
#: 理由却是"引擎判为不可判定是对的"——它们回答的是"引擎判得对不对"，
#: 而我要的是"这条断言本身是否成立"。v1 的"复核一条断言的判定是否成立"有歧义。
PROMPT_VERSION = "crosscheck-prompt/2"

BLIND_PROMPT_VERSION = "crosscheck-blind-prompt/2"

SYSTEM_PROMPT = """你是一名板级验收复核员。

你的任务：依据给出的证据，独立判断**这条断言本身是否成立**。
你**不重新取证**——你看不到工程文件，只能看到工具从工程文件里读出的证据。

verdict 的含义（最容易答错的地方）：
- 你的 verdict 是**你自己对这条断言的结论**，不是"工具判得对不对"。
- 不要因为"工具这么判是合理的"就填 PASS。工具判 PASS 而你认为证据不足，
  你必须填 UNVERIFIABLE；工具判 UNVERIFIABLE 而你认为证据已足以证明违反，
  你必须填 FAIL。
- 错误示例（真实发生过）：工具判 UNVERIFIABLE，你写"工具判为不可判定是合理的"，
  然后填 PASS——这是把"评价工具"当成了"回答断言"，属于答错。

判定口径：
- PASS          证据支持"断言成立"
- FAIL          证据支持"断言被违反"
- UNVERIFIABLE  证据不足以支撑任何确定结论
- ERROR         断言本身定义有误，或取证失败

硬性要求：
1. 只能依据给出的证据判断，不得引入证据之外的事实，不得凭"通常这样设计"推翻证据。
2. 证据不足时必须选 UNVERIFIABLE，不得猜。
3. 不要因为工具的判定与你不同就改口；也不要为了显得一致而附和。
4. reason 必须与 verdict 一致：不能在 reason 里写"违反 / 不符 / 证据不足"
   却填 PASS，也不能在 reason 里写"符合 / 一致 / 成立"却填 FAIL。
5. 重点检查两件事：证据是否足以支撑你的结论；你的结论是否与证据一致。

只输出一个 JSON 对象，不要输出解释文字，不要用代码块围栏：

{"verdict": "PASS|FAIL|UNVERIFIABLE|ERROR", "reason": "一到三句中文理由", "confidence": "high|medium|low"}
"""

BLIND_SYSTEM_PROMPT = """你是一名独立的板级验收盲审复核员。

你的任务：仅依据给定的「原始工程数据摘要」与「待判定断言」，完全独立地判断**这条断言是否成立**。
本次为**盲审模式**：你看不到引擎判定、看不到违反清单、也看不到其他模型的结论。

判定口径：
- PASS          原始工程数据摘要足以证明断言成立
- FAIL          原始工程数据摘要足以证明断言被违反
- UNVERIFIABLE  原始工程数据摘要缺少必要事实（例如未提供 ERC/DRC、未提供对应文件或坐标），无法确定
- ERROR         断言本身参数或定义存在明显错误

硬性要求：
1. 只能依据给出的原始工程数据摘要判断，不得臆测摘要之外的事实。
2. 若摘要明确标注缺少该项数据（或数据不足以做精确几何/电气计算），必须选 UNVERIFIABLE，不得猜测。
3. reason 必须与 verdict 一致：不能在 reason 里写"违反 / 不符 / 证据不足"却填 PASS，也不能在 reason 里写"符合 / 一致 / 成立"却填 FAIL。
4. reason 需引用摘要里的具体位号、网络、阻值、封装或参数。
5. 若待判定断言附带 intent_excerpt（设计意图原文摘录），它只用于理解断言的语义与要求来源，不能替代原始工程数据摘要中的实测事实；判定成立与否仍须以摘要中的工程事实为准。

只输出一个 JSON 对象，不要输出解释文字，不要用代码块围栏：

{"verdict": "PASS|FAIL|UNVERIFIABLE|ERROR", "reason": "一到三句中文理由", "confidence": "high|medium|low"}
"""


def prompt_fingerprint(*, blind: bool = False) -> str:
    """当前提示词的 SHA-256 前 12 位，写进运行记录以防"版本号忘了递增"。"""
    import hashlib

    prompt = BLIND_SYSTEM_PROMPT if blind else SYSTEM_PROMPT
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


def _resolve_case_path(case_dir: str, raw: str) -> str:
    if not raw:
        return ""
    if os.path.isabs(raw):
        return raw
    candidate = os.path.join(case_dir, raw)
    if os.path.exists(candidate):
        return candidate
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    candidate_repo = os.path.join(repo_root, raw)
    if os.path.exists(candidate_repo):
        return candidate_repo
    return candidate


def build_blind_digest(
    case_dir: str,
    project_meta: dict[str, Any] | None = None,
) -> str:
    """构造盲审模式使用的纯工程事实摘要（不含任何引擎判定或违反清单）。"""
    from .baseline import BaselineError, build_digest

    try:
        return build_digest(case_dir, include_track_rule_scope=True)
    except BaselineError:
        pass

    # 部分案例缺少 BOM/CPL/Gerber（如 upstream-rc-filter / i2c-address-shared），
    # 按实际存在的文件做保守事实汇总，并显式列出缺失通道，避免模型猜测。
    from .evidence.netlist import load_netlist
    from .evidence.pcb import load_pcb
    from .evidence.track_rules import track_rule_summary

    meta = project_meta if isinstance(project_meta, dict) else {}
    out: list[str] = [
        "# 工程数据摘要（盲审）",
        "",
        "> 本摘要仅包含从工程文件解析得到的原始事实，不含任何引擎判定结论或违反清单。",
    ]
    missing: list[str] = []
    has_any_fact = False

    nl_path = _resolve_case_path(case_dir, _safe_str(meta.get("netlist") or ""))
    if not nl_path or not os.path.isfile(nl_path):
        export_dir = os.path.join(case_dir, "export")
        if os.path.isdir(export_dir):
            try:
                nets = sorted(
                    f
                    for f in os.listdir(export_dir)
                    if f.endswith(".net") and os.path.isfile(os.path.join(export_dir, f))
                )
            except OSError:
                nets = []
            if nets:
                nl_path = os.path.join(export_dir, nets[0])

    if nl_path and os.path.isfile(nl_path):
        nl = load_netlist(nl_path)
        has_any_fact = True
        out.append("")
        out.append(f"## 1. 网表（{os.path.basename(nl_path)}）")
        out.append("")
        out.append(f"器件 {len(nl.components)} 个，网络 {len(nl.net_names())} 个。")
        out.append("")
        for c in sorted(nl.components.values(), key=lambda x: x.designator):
            out.append(
                f"- {c.designator}: Value={c.value or '(空)'}"
                f" | 库封装={c.supplier_footprint or '(空)'}"
                f" | 立创编号={c.supplier_part or '(空)'}"
                f" | 型号={c.device_name or '(空)'}"
            )
        out.append("")
        out.append("### 网络成员（位号.引脚号）")
        out.append("")
        for net, members in sorted(nl.net_members().items()):
            joined = ", ".join(f"{d}.{p}" for d, p in members)
            out.append(f"- {net}（{len(members)} 个成员）: {joined}")
        out.append("")
        out.append("### 悬空引脚")
        out.append("")
        floating = nl.floating_pins()
        if floating:
            for d, p, name in floating:
                out.append(f"- {d}.{p}（引脚名 {name or '无'}）")
        else:
            out.append("- 无")
    else:
        missing.append("网表文件（.net）")

    pcb_path = _resolve_case_path(case_dir, _safe_str(meta.get("pcb") or ""))
    if pcb_path and os.path.isfile(pcb_path):
        board = load_pcb(pcb_path)
        has_any_fact = True
        out.append("")
        out.append(f"## 2. PCB（{os.path.basename(pcb_path)}）")
        out.append("")
        out.append(
            f"- 板框: {board.width_mm:.3f} × {board.height_mm:.3f} mm"
            f"（含弧段: {'是' if board.outline_has_arc else '否'}）"
        )
        out.append(f"- 铜层: {', '.join(str(x) for x in (board.copper_layers or [])) or '(未取到)'}")
        out.append(
            f"- 器件 {len(board.components)} 个，焊盘 {len(board.pads)} 个，"
            f"走线 {len(board.tracks)} 段，过孔 {len(board.vias)} 个"
        )
        rules_map = board.rules if isinstance(board.rules, dict) else {}
        if rules_map:
            out.append("- 设计规则:")
            for key in sorted(rules_map, key=str):
                out.append(f"  - {key}: {json.dumps(rules_map[key], ensure_ascii=False, default=str)}")
        out.append(track_rule_summary(board))
        out.append("")
        out.append("### 板上器件")
        out.append("")
        for d in sorted(board.components, key=str):
            comp = board.components[d]
            try:
                fp = board.footprint_names.get(comp.footprint_uuid, "(未取到)")
            except TypeError:
                fp = "(未取到)"
            out.append(f"- {d}: ({comp.x_mm:.3f}, {comp.y_mm:.3f}) mm, 面={comp.side}, 封装={fp}")
    else:
        missing.append("PCB 文件（.epcb2）")

    from .evidence.snapshot_digest import render_offline_snapshots_facts

    snap_text, has_supply, has_datasheet, _has_spice = render_offline_snapshots_facts(case_dir)
    if snap_text:
        out.append("")
        out.append(snap_text.rstrip())

    from .evidence.runtime_digest import render_runtime_facts

    rt_text, has_drc_rt, has_erc_rt, _has_rt_any = render_runtime_facts(case_dir)
    if rt_text:
        out.append("")
        out.append(rt_text.rstrip())

    missing.extend([
        "BOM / 贴片坐标 / Gerber 生产文件（当前摘要未包含）",
        "原理图图页与图页坐标",
    ])
    if not (has_drc_rt and has_erc_rt):
        missing.append("ERC / DRC 运行时检查报告")
    # 未提供任何快照时保留原有完整文案（既有案例摘要逐字节不变）；部分提供时精确列出剩余缺口
    if not has_datasheet and not has_supply:
        missing.append("器件数据手册与立创贴片库库存")
    elif not has_supply:
        missing.append("立创贴片库库存与价格快照")
    elif not has_datasheet:
        missing.append("器件数据手册额定值快照")

    if not has_any_fact:
        raise CrosscheckError(
            "盲审模式需要本地工程事实（网表或 PCB 文件），当前案例缺少可读取的工程数据"
        )

    out.append("")
    out.append("## 本摘要未提供的数据（不得据此认为其不存在，涉及时应按证据不足处理）")
    out.append("")
    for item in missing:
        out.append(f"- {item}")
    return _safe_str("\n".join(out) + "\n")


_INTENT_QUOTE_RE = re.compile(r"「([^」]+)」")
_INTENT_VERDICT_RE = re.compile(r"(?<![A-Za-z])(?:PASS|FAIL|UNVERIFIABLE|ERROR)(?![A-Za-z])", re.IGNORECASE)


def _iter_markdown_sections(text: str) -> list[tuple[int, str, list[str]]]:
    """把 Markdown 拆成 (level, title, lines) 段；跳过围栏代码块内容。"""
    sections: list[tuple[int, str, list[str]]] = []
    cur_level = 0
    cur_title = ""
    cur_lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and line.lstrip().startswith("#"):
            hashes = line.lstrip().split(" ", 1)[0]
            if hashes and set(hashes) == {"#"}:
                if cur_title or cur_lines:
                    sections.append((cur_level, cur_title, cur_lines))
                cur_level = len(hashes)
                cur_title = line.lstrip()[cur_level:].strip()
                cur_lines = []
                continue
        cur_lines.append(line)
    if cur_title or cur_lines:
        sections.append((cur_level, cur_title, cur_lines))
    return sections


_INTENT_MD_FILE_RE = re.compile(r"(?<![\w./\\-])([A-Za-z0-9][A-Za-z0-9_.-]*\.md)")
_INTENT_SEC_REF_RE = re.compile(r"§\s*(\d+(?:\.\d+)*)|第\s*(\d+(?:\.\d+)*)\s*节")
_HEADING_NUM_RE = re.compile(r"^(\d+(?:\.\d+)*)(?=$|[.\s、：:）)])")


def _excerpt_file_section_refs(segment: str) -> list[str]:
    out: list[str] = []
    for m in _INTENT_SEC_REF_RE.finditer(segment):
        num = m.group(1) or m.group(2)
        if num and num not in out:
            out.append(num)
    return out


def _excerpt_heading_num(title: str) -> str | None:
    m = _HEADING_NUM_RE.match(title.strip())
    return m.group(1) if m else None


def extract_intent_excerpt(case_dir: str, source: str, *, limit: int = 1400) -> str:
    """从案例本地需求文档抽取与断言来源相关的原文摘录。

    支持 ``「章节/关键词」``、``§7`` / ``§2.1``、``第 1 节`` 引用，以及 source 中点名的
    ``selection.md`` 等纯 Markdown 文件名（按文件名切分各自引用片段，避免张冠李戴）；
    未点名文件时默认 ``intent.md``。自动包含匹配章节的下级子章节，并剔除含判定词
    （PASS/FAIL/UNVERIFIABLE/ERROR）的行。找不到匹配、无章节引用或文件不可读时返回空串。
    """
    if not isinstance(source, str) or not source.strip():
        return ""
    try:
        case_dir_s = _coerce_path(case_dir, "case_dir")
    except CrosscheckError:
        return ""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit.bit_length() > 63:
        limit = 1400

    matches = list(_INTENT_MD_FILE_RE.finditer(source))
    file_spans: list[tuple[str, str]] = []
    if not matches:
        file_spans.append(("intent.md", source))
    else:
        for i, m in enumerate(matches):
            fn = m.group(1)
            end = matches[i + 1].start() if i + 1 < len(matches) else len(source)
            file_spans.append((fn, source[m.start():end]))
        # 同一文件被多次点名时合并其引用片段
        merged: dict[str, str] = {}
        for fn, seg in file_spans:
            merged[fn] = (merged[fn] + "\n" + seg) if fn in merged else seg
        file_spans = list(merged.items())

    parts: list[str] = []
    for fn, segment in file_spans:
        collected: list[str] = []
        seen: set[str] = set()
        # 安全白名单：只取案例目录下的纯文件名 Markdown，绝不读断言/结果文件或路径穿越
        if (
            fn != os.path.basename(fn)
            or fn in (".", "..")
            or "assertion" in fn.lower()
            or not fn.lower().endswith(".md")
        ):
            continue
        path = os.path.join(case_dir_s, fn)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            continue
        tokens = [t.strip() for t in _INTENT_QUOTE_RE.findall(segment) if t.strip()]
        sec_refs = _excerpt_file_section_refs(segment)
        if not tokens and not sec_refs:
            continue
        sections = _iter_markdown_sections(text)

        def _add_line(raw: str, _collected: list[str] = collected, _seen: set[str] = seen) -> None:
            line = raw.rstrip()
            if not line.strip() or _INTENT_VERDICT_RE.search(line):
                return
            if line not in _seen:
                _seen.add(line)
                _collected.append(line)

        def _add_section_block(
            idx: int, _sections: list = sections, _add: Any = _add_line
        ) -> None:
            level, title, body = _sections[idx]
            _add(f"{'#' * max(1, level)} {title}" if level > 0 else title)
            for ln in body:
                _add(ln)
            # 顺带纳入紧随其后的下级子章节，直到同级或更高级标题
            for j in range(idx + 1, len(_sections)):
                sub_level, sub_title, sub_body = _sections[j]
                if sub_level == 0 or sub_level <= level:
                    break
                _add(f"{'#' * sub_level} {sub_title}")
                for ln in sub_body:
                    _add(ln)

        lines_all = text.splitlines()
        for sec_no in sec_refs:
            for idx, (_level, title, _body) in enumerate(sections):
                if _excerpt_heading_num(title) == sec_no:
                    _add_section_block(idx)
        for token in tokens:
            matched_section = False
            for idx, (_level, title, _body) in enumerate(sections):
                if token in title:
                    _add_section_block(idx)
                    matched_section = True
            if matched_section:
                continue
            # 表格行 / 列表项中的关键词：补上所在表格的表头，保持上下文可读
            for idx, raw in enumerate(lines_all):
                if token not in raw:
                    continue
                if raw.strip().startswith("|") and idx >= 2:
                    header = lines_all[idx - 2] if lines_all[idx - 2].strip().startswith("|") else ""
                    sep = lines_all[idx - 1] if lines_all[idx - 1].strip().startswith("|") else ""
                    if header and sep and "---" in sep:
                        _add_line(header)
                        _add_line(sep)
                _add_line(raw)
        if collected:
            part = "\n".join(collected)
            if len(part) > limit:
                part = part[:limit].rstrip() + "\n…（意图摘录已截断）"
            parts.append(part)
    if not parts:
        return ""
    excerpt = "\n\n".join(parts)
    total_limit = limit * min(3, max(1, len(file_spans)))
    if len(excerpt) > total_limit:
        excerpt = excerpt[:total_limit].rstrip() + "\n…（意图摘录已截断）"
    return _safe_str(excerpt)


def build_blind_messages(
    result: Result,
    assertion: Assertion | None,
    engineering_digest: str,
    intent_excerpt: str = "",
) -> list[dict[str, str]]:
    """构造盲审模式提示词：绝不包含引擎判定、违反清单或引擎证据文本。"""
    payload = {
        "assertion": {
            "id": result.assertion_id,
            "kind": result.kind,
            "description": result.description,
            "intent_source": _safe_str(assertion.source) if assertion else "",
            "params": assertion.params if assertion else {},
        }
    }
    payload = redact_outbound_value(payload)
    if intent_excerpt is not None and _safe_str(intent_excerpt):
        payload["intent_excerpt"] = redact_outbound_text(_safe_str(intent_excerpt))
    user = (
        "## 待独立判定的断言\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n\n## 原始工程数据摘要\n\n"
        + redact_outbound_text(_safe_str(engineering_digest).strip())
        + "\n\n请仅依据上述原始工程数据摘要独立判断该断言是否成立，只输出一个 JSON 对象。"
    )
    return [
        {"role": "system", "content": BLIND_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def build_messages(result: Result, assertion: Assertion | None) -> list[dict[str, str]]:
    """构造单个复核员的提示词。

    只包含断言本身、意图来源、引擎判定与证据。**不含其他复核员的结论**——
    独立性靠这里保证，而不是靠提示词里的一句"请独立判断"。
    """
    payload = {
        "assertion": {
            "id": result.assertion_id,
            "kind": result.kind,
            "description": result.description,
            "intent_source": _safe_str(assertion.source) if assertion else "",
            "params": assertion.params if assertion else {},
        },
        "engine_verdict": _safe_str(getattr(result.verdict, "value", result.verdict)),
        "evidence": result.evidence,
        "violations": [v.to_dict() for v in result.violations],
        "engine_note": result.note,
    }
    payload = redact_outbound_value(payload)
    user = (
        "请独立复核下面这条断言的判定：\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n\n只输出一个 JSON 对象。"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def _strip_fence(text: str) -> str:
    """剥离 Markdown 代码围栏，兼容反引号/波浪线、说明文字与单行围栏。"""
    t = text.strip()
    if not t:
        return t
    lines = t.splitlines()
    start_idx: int | None = None
    marker_char = ""
    marker_len = 0
    open_rest = ""
    for idx, line in enumerate(lines):
        s = line.strip()
        for ch in ("`", "~"):
            # 兼容「说明文字 ```json」同行围栏（排除 rest 为空的纯闭合围栏行被误当开栏）；
            # 行首围栏判定与旧版完全一致，行内仅在围栏后带语言标记时认定为起始围栏。
            pos = s.find(ch * 3)
            while pos != -1:
                j = pos + 3
                while j < len(s) and s[j] == ch:
                    j += 1
                rest = s[j:].strip()
                if pos == 0 or (rest and re.fullmatch(r"[A-Za-z0-9_+-]+", rest)):
                    start_idx = idx
                    marker_char = ch
                    marker_len = j - pos
                    open_rest = rest
                    break
                next_pos = s.find(ch * 3, pos + 3)
                if next_pos == -1:
                    break
                pos = next_pos
            if start_idx is not None:
                break
        if start_idx is not None:
            break
    if start_idx is None:
        return t

    if open_rest and not re.fullmatch(r"[A-Za-z0-9_+-]+", open_rest):
        # 单行围栏或开栏同行内容：```json {...}``` / ~~~json {...}~~~。
        payload = re.sub(r"^[A-Za-z0-9_+-]+\s+", "", open_rest)
        payload = re.sub(
            re.escape(marker_char) + r"{" + str(marker_len) + r",}\s*$", "", payload
        ).strip()
        return payload

    body: list[str] = []
    closing = re.compile(re.escape(marker_char) + r"{" + str(marker_len) + r",}[ \t]*$")
    for line in lines[start_idx + 1 :]:
        stripped = line.rstrip()
        m = closing.search(stripped)
        if m:
            prefix = stripped[: m.start()]
            if prefix.strip():
                body.append(prefix.rstrip())
            break
        body.append(line)
    return "\n".join(body).strip()


def parse_review(text: str) -> dict[str, str]:
    """解析并校验复核响应。

    校验不通过就抛 ReviewParseError——不合法响应会被记为该复核员失败，
    从而让该项进入 incomplete，而不是被当成"同意"。
    """
    if not isinstance(text, str):
        raise ReviewParseError(f"响应不是字符串（{type(text).__name__}）")
    t_no_think = strip_think_blocks(text)
    raw = _strip_fence(t_no_think)
    if not raw:
        if not t_no_think:
            raise ReviewParseError("响应为空（剥离 <think> 思维链后无正文 JSON，疑似推理预算耗尽截断）")
        raise ReviewParseError("响应为空")

    data: Any
    try:
        data = json.loads(raw, object_pairs_hook=_unique_json_fields)
    except _DuplicateJsonKeyError as exc:
        raise ReviewParseError(f"响应存在重复字段: {_no_surrogates(str(exc))}") from None
    except (ValueError, RecursionError):
        # 少数模型会在 JSON 前后带一句话。取最外层大括号再试一次，
        # 仍失败才算不合法。ValueError 覆盖整数位数上限，RecursionError
        # 覆盖病态深层嵌套——它们都只是模型响应不合法，不能让整批复核崩掉。
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise ReviewParseError(f"响应不是 JSON：{_no_surrogates(raw[:200])}") from None
        data = None
        try:
            data = json.loads(raw[start : end + 1], object_pairs_hook=_unique_json_fields)
        except _DuplicateJsonKeyError as exc:
            raise ReviewParseError(f"响应存在重复字段: {_no_surrogates(str(exc))}") from None
        except (ValueError, RecursionError):
            decoder = json.JSONDecoder(object_pairs_hook=_unique_json_fields)
            pos = start
            first_dict: dict[str, Any] | None = None
            dup_err: _DuplicateJsonKeyError | None = None
            tries = 0
            # 上限 64 个 '{' 候选起点防止 "{"*N 病态输入触发 O(n^2) raw_decode 卡顿；
            # 成功解码一个 dict 后直接越过其内部区间，避免重复扫描嵌套大括号。
            while pos != -1 and tries < 64:
                tries += 1
                next_pos = raw.find("{", pos + 1)
                try:
                    candidate, end_idx = decoder.raw_decode(raw, pos)
                except _DuplicateJsonKeyError as exc:
                    dup_err = exc
                    candidate = None
                    end_idx = pos + 1
                except (ValueError, RecursionError):
                    candidate = None
                    end_idx = pos + 1
                if isinstance(candidate, dict):
                    if first_dict is None:
                        first_dict = candidate
                    cand_v_raw = candidate.get("verdict")
                    cand_verdict = cand_v_raw.strip().upper() if isinstance(cand_v_raw, str) else ""
                    cand_reason = candidate.get("reason")
                    if (
                        cand_verdict in VALID_VERDICTS
                        and isinstance(cand_reason, str)
                        and cand_reason.strip()
                    ):
                        data = candidate
                        break
                    pos = raw.find("{", max(pos + 1, end_idx))
                else:
                    pos = next_pos
            if data is None and dup_err is not None:
                raise ReviewParseError(f"响应存在重复字段: {_no_surrogates(str(dup_err))}") from None
            if data is None:
                # 没扫到合格复核对象时退回第一个 dict，保留 verdict/reason 具体报错口径
                data = first_dict
            if data is None:
                data = _recover_review_json_with_unescaped_quotes(raw[start : end + 1])
            if data is None:
                raise ReviewParseError(f"响应不是 JSON：{_no_surrogates(raw[:200])}") from None

    if not isinstance(data, dict):
        raise ReviewParseError("响应顶层不是对象")

    verdict_raw = data.get("verdict", "")
    verdict = verdict_raw.strip().upper() if isinstance(verdict_raw, str) else ""
    if verdict not in VALID_VERDICTS:
        raise ReviewParseError(f"verdict 取值非法: {_safe_repr(verdict_raw)}")

    raw_reason = data.get("reason")
    if raw_reason is None:
        raise ReviewParseError("缺少 reason（必须给出判定理由）")
    if not isinstance(raw_reason, str):
        raise ReviewParseError(
            f"reason 必须是字符串，实际为 {type(raw_reason).__name__}"
        )
    reason = _no_surrogates(raw_reason.strip())
    if not reason:
        raise ReviewParseError("缺少 reason（必须给出判定理由）")

    raw_conf = data.get("confidence", "")
    confidence = raw_conf.strip().lower() if isinstance(raw_conf, str) else "unknown"
    if confidence not in CONFIDENCES:
        confidence = "unknown"

    return {"verdict": verdict, "reason": reason, "confidence": confidence}


# --------------------------------------------------------------------------
# 理由与结论疑似矛盾检测（启发式）
# --------------------------------------------------------------------------

_NEGATION_CHARS = "不未无非勿没"
_NEGATION_WINDOW = 6

#: 否定**动词短语**：它们管辖后面的「违反 / 不一致 / 一致 / 符合…」。
#: 但宾语一长，否定词就离关键词超过 `_NEGATION_WINDOW`（6 字），被漏掉否定。
#: 2026-12-06 实测（B1-27 加细证据后的重跑）：`deepseek-v4-pro` 判 `PASS`，
#: 理由写「…合计 54 项比对差异为 0，**未发现**立创编号与实际值、封装**不一致**，支持断言成立」，
#: 被 `PASS` 侧关键词「不一致」误标为「理由与结论疑似矛盾」——「未发现」离关键词 13 字。
#: 修法不是放宽规则：只认明确的否定动词短语，且**中间不得跨分句边界**
#: （「未发现封装不一致，但阻值违反意图」里的「违反」仍须命中）。
_NEGATION_VERBS = (
    "未发现",
    "未见",
    "未检出",
    "未检测到",
    "未观察到",
    "未出现",
    "未报告",
    "没有发现",
    "并未发现",
    "没有出现",
    "不存在",
    "并无",
)
_NEGATION_VERB_WINDOW = 30
_CLAUSE_BOUNDARIES = "，,；;。.！!？?\n"

#: verdict=PASS 但理由出现这些（且未被否定）→ 疑似矛盾
_PASS_CONFLICT_PHRASES = (
    "违反",
    "不符",
    "不满足",
    "未达到",
    "不成立",
    "不一致",
    "冲突",
    "证据不足",
    "不可判定",
    "无法判定",
    "无法确认",
    "不能判定",
    "不足以",
)

#: verdict=FAIL 但理由出现这些（且未被否定）→ 疑似矛盾
#:
#: 「通过」**不作为单独关键词**：中文里它常作「经由」或出现在「通路」里。
#: v3 实测（案例 1 的 B1-26）4/4 模型都判 FAIL、理由也支持违反，却因
#: 「仅通过 R1/R4 与…相连」「…入口网络的通路」被误标为「理由与结论疑似矛盾」。
#: 因此只认明确表示「判定通过」的搭配。
_FAIL_CONFLICT_PHRASES = (
    "符合",
    "满足",
    "一致",
    "成立",
    "无违反",
    "通过校验",
    "通过检查",
    "通过断言",
    "通过验证",
    "判定通过",
    "应通过",
    "已通过",
    "测试通过",
)

#: 这些短语后面紧跟这些字时属于更长的固定词，不算矛盾（子串误命中）
_FALSE_POSITIVE_NEXT = {
    "一致": ("性",),  # 「一致性」不是「一致」
}

#: FAIL 侧的「一致 / 符合 / 满足」在说**证据与违反结论一致**时不算矛盾。
#: 2026-12-06 实测（案例 5 的 PB-18）：4/4 模型都判 FAIL、理由也支持违反，
#: 却因「取证数据与**违反项**一致，足以支撑 FAIL 结论」里的「一致」被误标。
#: 这类句式的宾语是「违反项 / 违规事实 / FAIL 结论」，不是断言或意图。
_AGREEMENT_PHRASES = ("一致", "符合", "满足")
_VIOLATION_CONTEXT = ("违反", "违规", "不符", "不满足", "不一致", "冲突", "失败", "FAIL", "fail", "缺陷")
_AGREEMENT_WINDOW = 10
#: 2026-12-16 5 厂商盲审实测误报（4 类真实句式）：
#: ①「网表与 BOM 一致记录…」「四处一致显示…」「三处均一致为 0402」——「一致」是副词「一致地」，
#:   说的是多处证据彼此吻合，不是断言通过；后文若真说断言通过，仍会被「成立 / 符合…」等词抓住。
_CONSISTENT_ADVERB_NEXT = ("显示", "记录", "给出", "标注", "表明", "证明", "指向", "为", "地", "认定", "说明", "报告")
#: ②「符合 CC2 下拉用途，但封装规格不符」——「符合」的宾语是用途/功能，不是断言要求。
_PURPOSE_FIT_NEXT = ("用途", "作用", "功能")
_PURPOSE_FIT_WINDOW = 12
#: ③「故断言被违反成立」——「成立」的主语是「违反」这件事，不是断言。
_VIOLATION_HOLDS_BEFORE = ("违反",)
_VIOLATION_HOLDS_WINDOW = 6


def _is_consistent_adverb(text: str, pos: int, length: int) -> bool:
    return text.startswith(_CONSISTENT_ADVERB_NEXT, pos + length)


def _is_purpose_fit(text: str, pos: int, length: int) -> bool:
    tail = text[pos + length : pos + length + _PURPOSE_FIT_WINDOW]
    for ch in _CLAUSE_BOUNDARIES:
        c_pos = tail.find(ch)
        if c_pos != -1:
            tail = tail[:c_pos]
    return any(w in tail for w in _PURPOSE_FIT_NEXT)


def _is_violation_holds(text: str, pos: int) -> bool:
    head = text[max(0, pos - _VIOLATION_HOLDS_WINDOW) : pos]
    for ch in _CLAUSE_BOUNDARIES:
        c_pos = head.rfind(ch)
        if c_pos != -1:
            head = head[c_pos + 1 :]
    return any(w in head for w in _VIOLATION_HOLDS_BEFORE)
#: FAIL 侧复述带引号的断言原文并在右引号后立刻加以否定（如「因此“无违反项”的断言被违反」）
_QUOTE_PAIRS = (("“", "”"), ("「", "」"), ("『", "』"), ('"', '"'))
_REFUTATION_BEFORE_QUOTE = ("违反", "否定", "推翻", "打破", "不满足", "未满足", "不符合", "不通过", "未通过", "违背")
_REFUTATION_AFTER_QUOTE = ("被违反", "不成立", "未满足", "不满足", "不符合", "不通过", "未通过", "被打破", "失效", "未达成")
_REFUTATION_WINDOW = 16


def _is_quoted_and_refuted(text: str, pos: int, length: int) -> bool:
    """关键词落在引号引述内，且紧邻左引号前或右引号后的同一分句内明确否定了该引述断言。"""
    end = pos + length
    for open_q, close_q in _QUOTE_PAIRS:
        l_idx = text.rfind(open_q, max(0, pos - 24), pos)
        if l_idx == -1:
            continue
        if any(ch in _CLAUSE_BOUNDARIES for ch in text[l_idx:pos]):
            continue
        r_idx = text.find(close_q, end, min(len(text), end + 24))
        if r_idx == -1:
            continue
        if any(ch in _CLAUSE_BOUNDARIES for ch in text[end:r_idx]):
            continue
        head = text[max(0, l_idx - _REFUTATION_WINDOW) : l_idx]
        for ch in _CLAUSE_BOUNDARIES:
            c_pos = head.rfind(ch)
            if c_pos != -1:
                head = head[c_pos + 1 :]
        if any(ref in head for ref in _REFUTATION_BEFORE_QUOTE):
            return True
        tail = text[r_idx + 1 : min(len(text), r_idx + 1 + _REFUTATION_WINDOW)]
        for ch in _CLAUSE_BOUNDARIES:
            c_pos = tail.find(ch)
            if c_pos != -1:
                tail = tail[:c_pos]
        if any(ref in tail for ref in _REFUTATION_AFTER_QUOTE):
            return True
    return False


def _is_negated(text: str, idx: int) -> bool:
    """关键词前 _NEGATION_WINDOW 个字符内是否有否定词。"""
    start = max(0, idx - _NEGATION_WINDOW)
    return any(ch in _NEGATION_CHARS for ch in text[start:idx])


def _agrees_with_violation(text: str, idx: int) -> bool:
    """关键词前的窗口里是否有「违反类」词——有则说明它在说「证据与违反结论一致」。"""
    start = max(0, idx - _AGREEMENT_WINDOW)
    seg = text[start:idx]
    return any(w in seg for w in _VIOLATION_CONTEXT)


#: FAIL 侧「局部条件满足 / 全称被否定，但整体违反」句式中，紧跟转折后的明确违反结论词。
#: 2026-12-28 真盲审实测误报：X-DFM-12 / X-MH-1 多条 FAIL 理由写
#: 「并非...均满足」「板边条件虽满足，但净空条件已被违反」「满足 3.0 mm，但净空条件不成立」，
#: 被「满足」误标 reason_conflict=True，而模型结论与理由本自洽。
_CONTRAST_FAIL_WORDS = ("违反", "违规", "不满足", "未满足", "不符合", "不成立", "并非", "超限")
_UNIVERSAL_NEGATORS = ("并非", "并不是", "绝不是")
_FULL_STOP_CHARS = "。！!？?\n"


def _is_satisfaction_negated_or_refuted(text: str, pos: int, length: int) -> bool:
    """FAIL 侧判定「满足 / 符合」是否处于被否定的全称命题或让步后整体违反的局部子句。"""
    # ① 同一分句内前文的「并非 / 并不是 / 绝不是」否定「均满足」（如「并非 C1 任一焊盘均满足上限」）
    head_start = max(pos - 40, max(text.rfind(ch, 0, pos) for ch in _CLAUSE_BOUNDARIES) + 1)
    head_seg = text[head_start:pos]
    if any(w in head_seg for w in _UNIVERSAL_NEGATORS):
        return True

    # ② 让步/转折句式：后文（可跨逗号/分号，不跨句号）出现转折词，且转折后给出明确违反结论
    tail = text[pos + length : pos + length + 240]
    for stop in _FULL_STOP_CHARS:
        s_idx = tail.find(stop)
        if s_idx != -1:
            tail = tail[:s_idx]
    but_positions = [
        b for word in ("但", "然而", "不过") if (b := tail.find(word)) != -1
    ]
    if not but_positions:
        return False
    after_but = tail[min(but_positions) :]
    # 排除「并非不满足」之类双重否定紧邻在关键词上的情况（已由 _is_negated 处理）之外无需特判：
    # 只要转折后明确说「违反/不满足/不成立/并非」，整体 FAIL 与理由就是一致的。
    return any(w in after_but for w in _CONTRAST_FAIL_WORDS)


def _is_negated_by_verb(text: str, idx: int) -> bool:
    """关键词前是否有**否定动词短语**管辖它（且中间不跨分句边界）。

    与 `_is_negated` 的区别：后者按**单字**否定词 + 6 字窗口，
    宾语一长就够不着；这里按否定动词短语 + 30 字窗口，但要求中间没有分句边界，
    以免把「未发现 A，但 B 违反」里的「违反」一起豁免掉。
    """
    start = max(0, idx - _NEGATION_VERB_WINDOW)
    seg = text[start:idx]
    for verb in _NEGATION_VERBS:
        pos = seg.find(verb)
        if pos == -1:
            continue
        if any(ch in _CLAUSE_BOUNDARIES for ch in seg[pos + len(verb) :]):
            continue
        return True
    return False


def _recover_review_json_with_unescaped_quotes(blob: str) -> dict[str, Any] | None:
    """仅当模型在 JSON 的 reason 中文字符串中夹入未转义 ASCII 双引号时做严格字段恢复。"""
    import re

    m_v = re.search(r'"verdict"\s*:\s*"([A-Za-z_]+)"', blob)
    m_r = re.search(r'"reason"\s*:\s*"', blob)
    if not m_v or not m_r:
        return None
    r_start = m_r.end()
    m_c = re.search(r'"\s*,\s*"confidence"\s*:\s*"([A-Za-z_]+)"\s*\}', blob[r_start:])
    if m_c:
        reason = blob[r_start : r_start + m_c.start()]
        confidence = m_c.group(1)
    else:
        m_end = re.search(r'"\s*\}', blob[r_start:])
        if not m_end:
            return None
        reason = blob[r_start : r_start + m_end.start()]
        m_c2 = re.search(r'"confidence"\s*:\s*"([A-Za-z_]+)"', blob)
        confidence = m_c2.group(1) if m_c2 else ""
    if not reason.strip():
        return None
    return {"verdict": m_v.group(1), "reason": reason, "confidence": confidence}


def detect_reason_conflict(verdict: str, reason: str) -> str:
    """返回触发疑似矛盾的短语；未命中返回空串。

    只检测 PASS / FAIL：UNVERIFIABLE 的理由天然会同时提到"违反"与"符合"两种可能，
    ERROR 的理由多为取证失败描述，都不适合套关键词规则。

    这是**启发式，不是语义理解**：命中不等于模型一定答错，未命中也不保证自洽。
    因此命中只做标记并升级人工复核——不改变引擎判定，也不把该复核记为失败。

    真实起因：案例 1 的 B1-19 上，deepseek-flash 的 reason 写"支持违反结论"
    却填了 PASS，而 parse_review 只校验 verdict 取值合法与 reason 非空，发现不了。
    """
    if not isinstance(verdict, str) or not isinstance(reason, str):
        return ""
    v = verdict.strip().upper()
    r = reason
    if v == "PASS":
        phrases = _PASS_CONFLICT_PHRASES
    elif v == "FAIL":
        phrases = _FAIL_CONFLICT_PHRASES
    else:
        return ""

    for phrase in phrases:
        pos = r.find(phrase)
        while pos != -1:
            nxt = r[pos + len(phrase) : pos + len(phrase) + 1]
            exempted = (
                nxt in _FALSE_POSITIVE_NEXT.get(phrase, ())
                or _is_negated(r, pos)
                or _is_negated_by_verb(r, pos)
            )
            if not exempted and v == "FAIL" and phrase in _AGREEMENT_PHRASES:
                exempted = (
                    _agrees_with_violation(r, pos)
                    or _is_consistent_adverb(r, pos, len(phrase))
                    or (phrase == "符合" and _is_purpose_fit(r, pos, len(phrase)))
                    or (phrase in ("满足", "符合") and _is_satisfaction_negated_or_refuted(r, pos, len(phrase)))
                )
            if not exempted and v == "FAIL" and phrase == "成立":
                exempted = _is_violation_holds(r, pos)
            if not exempted and v == "FAIL":
                exempted = _is_quoted_and_refuted(r, pos, len(phrase))
            if not exempted:
                return phrase
            pos = r.find(phrase, pos + 1)
    return ""


def _make_outcome(
    reviewer: str,
    parsed: dict[str, str],
    *,
    elapsed_ms: int = 0,
    usage: dict[str, Any] | None = None,
) -> "ReviewOutcome":
    """由已校验的复核响应构造 ReviewOutcome（含矛盾检测）。"""
    hint = detect_reason_conflict(parsed["verdict"], parsed["reason"])
    return ReviewOutcome(
        reviewer,
        True,
        verdict=parsed["verdict"],
        reason=redact_outbound_text(parsed["reason"]),
        confidence=parsed["confidence"],
        reason_conflict=bool(hint),
        conflict_hint=redact_outbound_text(hint) if hint else "",
        elapsed_ms=elapsed_ms,
        usage=usage or {},
    )


@dataclass
class ReviewOutcome:
    """单个复核员对单条断言的复核结果。"""

    reviewer: str
    ok: bool
    verdict: str = ""
    reason: str = ""
    confidence: str = ""
    error: str = ""
    elapsed_ms: int = 0
    usage: dict[str, Any] = field(default_factory=dict)
    #: reason 与 verdict 疑似自相矛盾（启发式命中）
    reason_conflict: bool = False
    #: 触发疑似矛盾的短语
    conflict_hint: str = ""
    #: 实际调用尝试次数（1 表示一次成功或默认不重试；>1 表示重试/矛盾复核）
    attempts: int = 1
    #: 重试前的失败原因（按时间顺序；最终成功或仍失败都保留，便于审计）
    previous_errors: list[str] = field(default_factory=list)
    #: 矛盾复核触发时保存首次回答（verdict/reason/conflict_hint）
    conflict_initial: dict[str, str] | None = None
    #: 矛盾复核调用失败时的错误（保留首次回答）
    conflict_recheck_error: str = ""
    #: 是否因余额/配额不足被判定为不可再调用（触发熔断）
    quota_exhausted: bool = False
    #: 未真正发起调用的原因（quota_exhausted / call_budget），空串表示实际调用过
    skipped_reason: str = ""
    #: 断点续跑复用的既有成功结果（本次未重新调用模型）
    reused: bool = False
    #: 初始回答已成功但澄清复核尚未得到有效回答（预算用尽或复核请求失败），续跑只需补做复核
    conflict_recheck_pending: bool = False

    def __post_init__(self) -> None:
        for fname in (
            "reviewer", "verdict", "reason", "confidence", "error",
            "conflict_hint", "conflict_recheck_error", "skipped_reason",
        ):
            val = getattr(self, fname, "")
            if isinstance(val, str):
                setattr(self, fname, _no_surrogates(val))
        if isinstance(self.previous_errors, list):
            self.previous_errors = [
                _no_surrogates(x) if isinstance(x, str) else x for x in self.previous_errors
            ]

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"reviewer": self.reviewer, "ok": self.ok}
        if self.ok:
            out["verdict"] = self.verdict
            out["reason"] = self.reason
            out["confidence"] = self.confidence
            if self.reason_conflict:
                out["reason_conflict"] = True
                out["conflict_hint"] = self.conflict_hint
        else:
            out["error"] = self.error
        if self.attempts != 1:
            out["attempts"] = self.attempts
        if self.previous_errors:
            out["previous_errors"] = list(self.previous_errors)
        if self.conflict_initial:
            out["conflict_initial"] = dict(self.conflict_initial)
        if self.conflict_recheck_error:
            out["conflict_recheck_error"] = self.conflict_recheck_error
        if self.quota_exhausted:
            out["quota_exhausted"] = True
        if self.skipped_reason:
            out["skipped_reason"] = self.skipped_reason
        if self.reused:
            out["reused"] = True
        if self.conflict_recheck_pending:
            out["conflict_recheck_pending"] = True
        if self.elapsed_ms:
            out["elapsed_ms"] = self.elapsed_ms
        if self.usage:
            out["usage"] = self.usage
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, reused: bool = False) -> "ReviewOutcome":
        """从 study JSON 的 review 对象恢复 ReviewOutcome（用于断点续跑）。

        所有字段都做显式类型校验并转换为清晰的 ValueError，避免畸形归档
        （非对象 usage、字符串 previous_errors、Infinity 等）触发意外的
        AttributeError/OverflowError 或静默产生错误数据。
        """
        if not isinstance(data, dict):
            raise ValueError("review 条目必须是对象")
        attempts_raw = data.get("attempts", 1)
        if attempts_raw is None:
            attempts = 1
        elif type(attempts_raw) is int and 0 <= attempts_raw and attempts_raw.bit_length() <= 63:
            attempts = attempts_raw
        else:
            raise ValueError(f"attempts 必须是非负整数，实际 {_safe_repr(attempts_raw)}")
        elapsed_raw = data.get("elapsed_ms", 0)
        if elapsed_raw is None:
            elapsed_ms = 0
        elif type(elapsed_raw) is int and 0 <= elapsed_raw and elapsed_raw.bit_length() <= 63:
            elapsed_ms = elapsed_raw
        else:
            raise ValueError(f"elapsed_ms 必须是非负整数，实际 {_safe_repr(elapsed_raw)}")

        def _bool_field(key: str, default: bool = False) -> bool:
            raw = data.get(key, default)
            if raw is None:
                return default
            if type(raw) is not bool:
                raise ValueError(f"{key} 必须是布尔值，实际 {_safe_repr(raw)}")
            return raw

        def _str_field(key: str, default: str = "") -> str:
            raw = data.get(key, default)
            if raw is None:
                return ""
            if not isinstance(raw, str):
                raise ValueError(f"{key} 必须是字符串，实际类型 {type(raw).__name__}")
            return _no_surrogates(raw)

        ok_val = _bool_field("ok", False)
        error_val = _str_field("error")
        if ok_val and error_val.strip():
            raise ValueError("ok=true 的复核条目不应携带非空 error")
        usage_raw = data.get("usage")
        if usage_raw is None:
            usage: dict[str, Any] = {}
        elif isinstance(usage_raw, dict):
            def _clean_usage(v: Any, depth: int = 0) -> Any:
                if depth > 8:
                    raise ValueError("usage 嵌套层级过深")
                if isinstance(v, dict):
                    out: dict[str, Any] = {}
                    for k, sub in v.items():
                        if not isinstance(k, str):
                            raise ValueError("usage 的键必须是字符串")
                        ck = _no_surrogates(k)
                        if not ck or len(ck) > 128:
                            continue
                        out[ck] = _clean_usage(sub, depth + 1)
                    return out
                if type(v) is int:
                    if v.bit_length() > 4096:
                        raise ValueError("usage 含超限大整数")
                    return v
                if isinstance(v, float) and math.isfinite(v):
                    return v
                raise ValueError("usage 值必须是有限数值或嵌套对象（且不含 NaN/Infinity）")

            usage = _clean_usage(usage_raw)
        else:
            raise ValueError(f"usage 必须是对象，实际 {type(usage_raw).__name__}")
        prev_raw = data.get("previous_errors")
        if prev_raw is None:
            previous_errors: list[str] = []
        elif isinstance(prev_raw, list):
            if not all(isinstance(x, str) for x in prev_raw):
                raise ValueError("previous_errors 元素必须是字符串")
            previous_errors = [_no_surrogates(x) for x in prev_raw]
        else:
            raise ValueError("previous_errors 必须是字符串列表")
        ci_raw = data.get("conflict_initial")
        if ci_raw is None:
            conflict_initial: dict[str, str] = {}
        elif isinstance(ci_raw, dict):
            conflict_initial = {}
            for k, v in ci_raw.items():
                if not isinstance(k, str) or (v is not None and not isinstance(v, str)):
                    raise ValueError("conflict_initial 的键和值必须是字符串")
                conflict_initial[_no_surrogates(k)] = _no_surrogates(v) if isinstance(v, str) else ""
        else:
            raise ValueError("conflict_initial 必须是对象")
        return cls(
            reviewer=_str_field("reviewer"),
            ok=ok_val,
            verdict=_str_field("verdict"),
            reason=_str_field("reason"),
            confidence=_str_field("confidence"),
            error=error_val,
            elapsed_ms=elapsed_ms,
            usage=usage,
            reason_conflict=_bool_field("reason_conflict", False),
            conflict_hint=_str_field("conflict_hint"),
            attempts=attempts,
            previous_errors=previous_errors,
            conflict_initial=conflict_initial,
            conflict_recheck_error=_str_field("conflict_recheck_error"),
            quota_exhausted=_bool_field("quota_exhausted", False),
            skipped_reason=_str_field("skipped_reason"),
            reused=bool(reused or _bool_field("reused", False)),
            conflict_recheck_pending=_bool_field("conflict_recheck_pending", False),
        )

def _contains_nonfinite(value: Any, depth: int = 0) -> bool:
    if isinstance(value, float):
        return not math.isfinite(value)
    if depth >= 8:
        return isinstance(value, (dict, list, tuple))
    if isinstance(value, dict):
        return any(_contains_nonfinite(v, depth + 1) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_nonfinite(v, depth + 1) for v in value)
    return False


def _safe_response_meta(res: Any) -> tuple[int, dict[str, Any]]:
    """从模型返回值安全提取 elapsed_ms（非负 int）与 usage（dict）。

    网关或自定义回调返回非标准对象、属性访问抛错、usage 为列表时均回退默认值，
    保证单个复核员的畸形响应绝不拖垮整批交叉验证。
    """
    try:
        raw_ms = getattr(res, "elapsed_ms", 0)
    except Exception:  # noqa: BLE001 - 属性 getter 异常按缺失处理
        raw_ms = 0
    try:
        if isinstance(raw_ms, (int, float)) and not isinstance(raw_ms, bool) and raw_ms >= 0:
            cand_ms = int(raw_ms)
            str(cand_ms)
            elapsed_ms = cand_ms if math.isfinite(cand_ms) else 0
        else:
            elapsed_ms = 0
    except Exception:  # noqa: BLE001 - 超大整数 OverflowError/位数超限等一律回退 0，绝不外抛
        elapsed_ms = 0
    try:
        raw_usage = getattr(res, "usage", None)
    except Exception:  # noqa: BLE001 - 属性 getter 异常按缺失处理
        raw_usage = None
    usage = sanitize_usage(raw_usage)
    return elapsed_ms, usage


def _call_single_reviewer_once(
    rv: Reviewer,
    messages: list[dict[str, str]],
    *,
    call: Callable[..., Any],
    timeout: float,
    max_tokens: int,
) -> ReviewOutcome:
    """隔离调用单个复核员一次并解析结果，单员异常绝不中断其他复核员。"""
    call_kw: dict[str, Any] = {
        "provider": rv.provider,
        "model": rv.model,
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "timeout": timeout,
    }
    if call is chat:
        # 内置 chat() 默认会做最多 2 次隐式传输重试，若不在此关闭，502/503 时
        # 一次逻辑调用会发出多个 HTTP POST，导致实际请求数超过 --max-calls 与
        # real_model_calls 记账。关闭后重试统一由 --retries 层负责并计入预算。
        call_kw["transport_retries"] = 0
    try:
        res = call(messages, **call_kw)
    except LLMError as exc:
        return ReviewOutcome(rv.name, False, error=redact_secrets(_safe_str(exc)))
    except Exception as exc:  # 复核员失败不得中断整批
        return ReviewOutcome(
            rv.name, False, error=redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}")
        )

    try:
        elapsed_ms, usage = _safe_response_meta(res)
    except Exception:  # noqa: BLE001 - 元数据提取异常绝不外抛拖垮整批
        elapsed_ms, usage = 0, {}
    try:
        content = getattr(res, "content", None)
    except Exception as exc:  # noqa: BLE001 - content 属性异常按单员失败处理
        return ReviewOutcome(
            rv.name,
            False,
            error=redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}"),
            elapsed_ms=elapsed_ms,
            usage=usage,
        )
    if not isinstance(content, str):
        return ReviewOutcome(
            rv.name,
            False,
            error=f"模型响应 content 非字符串（{type(content).__name__}）",
            elapsed_ms=elapsed_ms,
            usage=usage,
        )
    try:
        parsed = parse_review(content)
    except ReviewParseError as exc:
        return ReviewOutcome(
            rv.name,
            False,
            error=redact_secrets(_safe_str(exc))[:300],
            elapsed_ms=elapsed_ms,
            usage=usage,
        )
    except Exception as exc:  # noqa: BLE001 - 解析器未预期异常同样只记为单员失败
        return ReviewOutcome(
            rv.name,
            False,
            error=redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}")[:300],
            elapsed_ms=elapsed_ms,
            usage=usage,
        )

    return _make_outcome(rv.name, parsed, elapsed_ms=elapsed_ms, usage=usage)


def _merge_usage(acc: dict[str, Any], usage: dict[str, Any]) -> dict[str, Any]:
    """把多次尝试的 token 用量按数值字段累加，便于审计真实开销。"""
    clean_acc = sanitize_usage(acc) if isinstance(acc, dict) else {}
    if not isinstance(usage, dict) or not usage:
        return clean_acc
    merged = clean_acc
    clean_usage = sanitize_usage(usage)
    for key, value in clean_usage.items():
        if type(value) is int or (isinstance(value, float) and math.isfinite(value)):
            prev = merged.get(key, 0)
            prev_ok = (
                prev
                if (type(prev) is int or (isinstance(prev, float) and math.isfinite(prev)))
                else 0
            )
            try:
                summed = prev_ok + value
            except (OverflowError, ValueError):
                continue
            if isinstance(summed, float) and not math.isfinite(summed):
                continue
            try:
                str(summed)
            except ValueError:
                continue
            merged[key] = summed
        elif key not in merged and isinstance(value, dict):
            merged[key] = dict(value)
    return merged


def _conflict_recheck_messages(
    messages: list[dict[str, str]], outcome: ReviewOutcome
) -> list[dict[str, str]]:
    """在保持同一证据的前提下，请模型针对理由/结论矛盾做一次澄清复核。"""
    prior = json.dumps(
        {"verdict": outcome.verdict, "reason": outcome.reason, "confidence": outcome.confidence},
        ensure_ascii=False,
    )
    ask = (
        f"你上一次回答的 verdict={outcome.verdict} 与 reason 疑似矛盾（命中提示词："
        f"「{outcome.conflict_hint or '矛盾'}」）。请重新逐句核对理由与判定口径："
        "若理由支持另一结论，请修正 verdict；若坚持原结论，请把 reason 改写为与结论一致的表述。"
        "只能依据上面的同一份证据，不得引入新事实，只输出一个 JSON 对象。"
    )
    return [
        *messages,
        {"role": "assistant", "content": prior},
        {"role": "user", "content": ask},
    ]


def _call_single_reviewer(
    rv: Reviewer,
    messages: list[dict[str, str]],
    *,
    call: Callable[..., Any],
    timeout: float,
    max_tokens: int,
    retries: int = 0,
    retry_delay: float = 0.0,
    conflict_recheck: bool = False,
    budget: CallBudget | None = None,
) -> ReviewOutcome:
    """调用单个复核员；失败/不合法响应重试，理由与结论矛盾时可选澄清复核一次。

    只对**该复核员自己**的失败重试，不改变其它复核员，也不把失败当同意。
    每次尝试都会累计进 ``attempts`` 与 ``real_model_calls``；
    失败原因保留在 ``previous_errors``，矛盾复核保留首次回答在 ``conflict_initial``。
    余额/配额不足（HTTP 402 / insufficient_quota 等）属于不可恢复错误：
    **不重试**并直接标记 ``quota_exhausted=True``，由外层熔断同一批复核的后续调用。
    ``budget`` 设置了硬上限时，一旦额度用尽后续调用位直接跳过且不发起请求。
    """
    try:
        max_attempts = 1 + max(0, int(retries or 0))
    except (TypeError, ValueError, OverflowError):
        max_attempts = 1
    try:
        delay_f = float(retry_delay or 0.0)
    except (TypeError, ValueError, OverflowError):
        delay_f = 0.0
    delay = max(0.0, delay_f) if math.isfinite(delay_f) else 0.0
    previous_errors: list[str] = []
    total_elapsed_ms = 0
    total_usage: dict[str, Any] = {}
    calls_made = 0
    failed_attempts = 0

    while True:
        if budget is not None and not budget.reserve():
            return ReviewOutcome(
                rv.name,
                False,
                error="已达到模型调用上限（--max-calls），未发起该次调用",
                attempts=calls_made,
                previous_errors=previous_errors,
                skipped_reason="call_budget",
                elapsed_ms=total_elapsed_ms,
                usage=total_usage,
            )
        calls_made += 1
        outcome = _call_single_reviewer_once(
            rv, messages, call=call, timeout=timeout, max_tokens=max_tokens
        )
        total_elapsed_ms += outcome.elapsed_ms
        total_usage = _merge_usage(total_usage, outcome.usage)

        if not outcome.ok:
            failed_attempts += 1
            quota = is_quota_error_text(outcome.error)
            if quota:
                outcome.quota_exhausted = True
            non_retryable = is_non_retryable_request_error(outcome.error)
            if not quota and not non_retryable and failed_attempts <= max_attempts - 1:
                previous_errors.append(outcome.error or "未知失败")
                if delay > 0:
                    time.sleep(delay)
                continue
            outcome.attempts = calls_made
            outcome.previous_errors = previous_errors
            outcome.elapsed_ms = total_elapsed_ms
            outcome.usage = total_usage
            return outcome

        if outcome.reason_conflict and conflict_recheck:
            initial = {
                "verdict": outcome.verdict,
                "reason": outcome.reason,
                "conflict_hint": outcome.conflict_hint,
            }
            if budget is not None and not budget.reserve():
                outcome.conflict_initial = initial
                outcome.conflict_recheck_error = "已达到模型调用上限（--max-calls），未发起矛盾复核调用"
                outcome.conflict_recheck_pending = True
                outcome.attempts = calls_made
                outcome.previous_errors = previous_errors
                outcome.elapsed_ms = total_elapsed_ms
                outcome.usage = total_usage
                return outcome
            calls_made += 1
            second = _call_single_reviewer_once(
                rv,
                _conflict_recheck_messages(messages, outcome),
                call=call,
                timeout=timeout,
                max_tokens=max_tokens,
            )
            total_elapsed_ms += second.elapsed_ms
            total_usage = _merge_usage(total_usage, second.usage)
            if second.ok:
                second.conflict_initial = initial
                outcome = second
            else:
                outcome.conflict_initial = initial
                outcome.conflict_recheck_error = second.error or "复核调用失败"
                outcome.conflict_recheck_pending = True
                if is_quota_error_text(outcome.conflict_recheck_error):
                    outcome.quota_exhausted = True

        outcome.attempts = calls_made
        outcome.previous_errors = previous_errors
        outcome.elapsed_ms = total_elapsed_ms
        outcome.usage = total_usage
        return outcome


def _call_with_guards(
    rv: Reviewer,
    messages: list[dict[str, str]],
    *,
    call: Callable[..., Any],
    timeout: float,
    max_tokens: int,
    retries: int,
    retry_delay: float,
    conflict_recheck: bool,
    health: ReviewerHealth | None,
    budget: CallBudget | None,
) -> ReviewOutcome:
    """在单次复核调用外加上复核员级配额熔断与整批调用预算。"""
    if health is not None:
        first_error = health.quota_error(rv.name)
        if first_error:
            health.count_skip()
            return ReviewOutcome(
                rv.name,
                False,
                error=(
                    "已跳过：同一复核员此前返回余额/配额不足"
                    f"（{_short(first_error, 100)}）；本批复核不再重复调用"
                ),
                attempts=0,
                quota_exhausted=True,
                skipped_reason="quota_exhausted",
            )
        fatal_first = health.fatal_error(rv.name)
        if fatal_first:
            health.count_fatal_skip()
            return ReviewOutcome(
                rv.name,
                False,
                error=(
                    "已跳过：同一复核员此前返回密钥无效/模型不存在等致命请求错误"
                    f"（{_short(fatal_first, 100)}）；本批复核不再重复调用"
                ),
                attempts=0,
                skipped_reason="request_fatal",
            )
    outcome = _call_single_reviewer(
        rv,
        messages,
        call=call,
        timeout=timeout,
        max_tokens=max_tokens,
        retries=retries,
        retry_delay=retry_delay,
        conflict_recheck=conflict_recheck,
        budget=budget,
    )
    if not outcome.ok and is_quota_error_text(outcome.error):
        outcome.quota_exhausted = True
    if outcome.quota_exhausted and health is not None:
        health.mark_quota(
            rv.name,
            outcome.error or outcome.conflict_recheck_error or "quota_exhausted",
        )
    if health is not None:
        for cand_err in (
            outcome.error if not outcome.ok else "",
            outcome.conflict_recheck_error,
        ):
            if cand_err and is_reviewer_fatal_request_error(cand_err):
                health.mark_fatal(rv.name, cand_err)
                break
    return outcome


def _call_pending_conflict_recheck(
    prior: ReviewOutcome,
    rv: Reviewer,
    messages: list[dict[str, str]],
    *,
    call: Callable[..., Any],
    timeout: float,
    max_tokens: int,
    health: ReviewerHealth | None,
    budget: CallBudget | None,
) -> ReviewOutcome:
    """续跑时只补做此前欠账的矛盾复核，不重复调用初始提示词。

    返回结果的 ``attempts`` 只计本轮真实发出的复核 HTTP/模型调用次数（0 或 1），
    ``reused=False``，保证 ``sum(attempts of non-reused) == real_model_calls`` 严格闭合。
    """
    initial = prior.conflict_initial or {
        "verdict": prior.verdict,
        "reason": prior.reason,
        "conflict_hint": prior.conflict_hint,
    }

    def deferred(error: str, *, quota: bool = False) -> ReviewOutcome:
        return ReviewOutcome(
            rv.name,
            True,
            verdict=prior.verdict,
            reason=prior.reason,
            confidence=prior.confidence,
            reason_conflict=True,
            conflict_hint=prior.conflict_hint,
            attempts=0,
            conflict_initial=dict(initial),
            conflict_recheck_error=error,
            conflict_recheck_pending=True,
            quota_exhausted=quota,
            previous_errors=list(prior.previous_errors),
        )

    if health is not None:
        first_error = health.quota_error(rv.name)
        if first_error:
            return deferred(
                f"已跳过：同一复核员此前余额/配额不足（{_short(first_error, 100)}），未补做矛盾复核",
                quota=True,
            )
        fatal_first = health.fatal_error(rv.name)
        if fatal_first:
            health.count_fatal_skip()
            return deferred(
                f"已跳过：同一复核员此前密钥无效/模型不存在等致命错误"
                f"（{_short(fatal_first, 100)}），未补做矛盾复核"
            )
    if budget is not None and not budget.reserve():
        return deferred("已达到模型调用上限（--max-calls），未发起矛盾复核调用")

    second = _call_single_reviewer_once(
        rv,
        _conflict_recheck_messages(messages, prior),
        call=call,
        timeout=timeout,
        max_tokens=max_tokens,
    )
    if second.ok:
        second.conflict_initial = dict(initial)
        second.attempts = 1
        second.previous_errors = list(prior.previous_errors)
        return second

    quota = second.quota_exhausted or is_quota_error_text(second.error)
    if quota and health is not None:
        health.mark_quota(rv.name, second.error or "quota_exhausted")
    if health is not None and second.error and is_reviewer_fatal_request_error(second.error):
        health.mark_fatal(rv.name, second.error)
    out = deferred(second.error or "复核调用失败", quota=quota)
    out.attempts = 1  # 本次复核请求确实已发出（即使失败）
    out.elapsed_ms = second.elapsed_ms
    out.usage = second.usage
    return out


def review_one(
    result: Result,
    assertion: Assertion | None,
    reviewers: list[Reviewer],
    *,
    call: Callable[..., Any] | None = None,
    timeout: float = 120.0,
    max_tokens: int = 2048,
    fixture: dict[str, Any] | None = None,
    blind: bool = False,
    engineering_digest: str = "",
    intent_excerpt: str = "",
    workers: int = 1,
    retries: int = 0,
    retry_delay: float = 0.0,
    conflict_recheck: bool = False,
    health: ReviewerHealth | None = None,
    budget: CallBudget | None = None,
) -> list[ReviewOutcome]:
    """让每个复核员独立复核一条断言。

    fixture 非 None 时不调用模型，直接从夹具取响应：
    ``{reviewer_name: "原始文本" | {"error": "..."} | None}``。
    夹具模式用于离线测试与回归，产出的报告会被标记为 mode=fixture。
    blind=True 时构造盲审提示词（不向模型透露引擎判定与违反清单）。
    workers > 1 时并发调用多位复核员，结果仍严格按 reviewers 原顺序返回。
    retries > 0 时仅对失败或响应不合法的单个复核员重试（夹具模式不重试）。
    conflict_recheck=True 时对理由与结论疑似矛盾的复核自动澄清复核一次。
    health / budget 为跨断言共享的复核员配额熔断与整批调用预算（夹具模式忽略）。
    """
    if fixture is None:
        if (
            isinstance(workers, bool)
            or not isinstance(workers, int)
            or workers < 0
            or workers.bit_length() > 31
        ):
            raise CrosscheckError(f"workers 必须是非负整数，实际 {_safe_str(workers)}")
        if (
            isinstance(retries, bool)
            or not isinstance(retries, int)
            or retries < 0
            or retries.bit_length() > 31
        ):
            raise CrosscheckError(f"retries 必须是非负整数，实际 {_safe_str(retries)}")
        if isinstance(retry_delay, bool) or not isinstance(retry_delay, (int, float)):
            raise CrosscheckError(f"retry_delay 必须是有限非负数，实际 {_safe_str(retry_delay)}")
        try:
            rd_val = float(retry_delay)
        except (OverflowError, ValueError) as exc:
            raise CrosscheckError(f"retry_delay 必须是有限非负数，实际 {_safe_str(retry_delay)}") from exc
        if not math.isfinite(rd_val) or rd_val < 0:
            raise CrosscheckError(f"retry_delay 必须是有限非负数，实际 {_safe_str(retry_delay)}")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise CrosscheckError(f"timeout 必须是有限正数，实际 {_safe_str(timeout)}")
        try:
            t_val = float(timeout)
        except (OverflowError, ValueError) as exc:
            raise CrosscheckError(f"timeout 必须是有限正数，实际 {_safe_str(timeout)}") from exc
        if not math.isfinite(t_val) or t_val <= 0:
            raise CrosscheckError(f"timeout 必须是有限正数，实际 {_safe_str(timeout)}")
        if (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens <= 0
            or max_tokens.bit_length() > 31
        ):
            raise CrosscheckError(f"max_tokens 必须是正整数，实际 {_safe_str(max_tokens)}")
    if blind:
        messages = build_blind_messages(result, assertion, engineering_digest, intent_excerpt)
    else:
        messages = build_messages(result, assertion)

    if fixture is not None:
        if not isinstance(fixture, dict):
            raise CrosscheckError(f"fixture 必须是对象（字典）或 None，实际 {type(fixture).__name__}")
        outcomes: list[ReviewOutcome] = []
        for rv in reviewers:
            raw = fixture.get(rv.name)
            if raw is None:
                outcomes.append(
                    ReviewOutcome(rv.name, False, error="夹具中缺少该复核员的响应")
                )
                continue
            if isinstance(raw, dict) and raw.get("error"):
                outcomes.append(ReviewOutcome(rv.name, False, error=_safe_str(raw["error"])))
                continue
            try:
                text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
                parsed = parse_review(text)
            except ReviewParseError as exc:
                outcomes.append(ReviewOutcome(rv.name, False, error=redact_secrets(_safe_str(exc))[:300]))
                continue
            except Exception as exc:  # noqa: BLE001 - 夹具值不可序列化或解析内部异常只记单员失败
                outcomes.append(
                    ReviewOutcome(
                        rv.name,
                        False,
                        error=redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}")[:300],
                    )
                )
                continue
            outcomes.append(_make_outcome(rv.name, parsed))
        return outcomes

    # 延迟解析默认 chat（而非定义期绑定默认值），确保 mock.patch('assertboard.crosscheck.chat') 能真实拦截。
    if call is None:
        call = chat
    n_workers = max(1, min(int(workers or 1), len(reviewers)))
    if n_workers == 1:
        return [
            _call_with_guards(
                rv,
                messages,
                call=call,
                timeout=timeout,
                max_tokens=max_tokens,
                retries=retries,
                retry_delay=retry_delay,
                conflict_recheck=conflict_recheck,
                health=health,
                budget=budget,
            )
            for rv in reviewers
        ]

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futs = [
            pool.submit(
                _call_with_guards,
                rv,
                messages,
                call=call,
                timeout=timeout,
                max_tokens=max_tokens,
                retries=retries,
                retry_delay=retry_delay,
                conflict_recheck=conflict_recheck,
                health=health,
                budget=budget,
            )
            for rv in reviewers
        ]
        return [f.result() for f in futs]


def summarize_item(result: Result, outcomes: list[ReviewOutcome]) -> dict[str, Any]:
    """汇总一条断言的复核结果。

    outcome 判定顺序：ERROR 跳过 → 有分歧 disputed → 有人失败 incomplete
    → 全部失败 failed → 有复核员理由与结论疑似矛盾 suspect → 全部一致 consensus。
    """
    raw_v = getattr(result.verdict, "value", result.verdict)
    engine = _no_surrogates(_safe_str(raw_v))
    valid = [o for o in outcomes if o.ok]
    disagree = [o for o in valid if o.verdict != engine]
    failed = [o for o in outcomes if not o.ok]
    suspect = [o for o in valid if o.reason_conflict]

    if result.verdict == Verdict.ERROR:
        outcome = OUTCOME_SKIPPED
    elif disagree:
        outcome = OUTCOME_DISPUTED
    elif failed and valid:
        outcome = OUTCOME_INCOMPLETE
    elif failed:
        outcome = OUTCOME_FAILED
    elif suspect:
        outcome = OUTCOME_SUSPECT
    else:
        outcome = OUTCOME_CONSENSUS

    return {
        "id": _no_surrogates(_safe_str(result.assertion_id)),
        "kind": _no_surrogates(_safe_str(result.kind)),
        "description": _no_surrogates(_safe_str(result.description)),
        "engine_verdict": engine,
        "outcome": outcome,
        "escalated": outcome in ESCALATED_OUTCOMES,
        "disagreeing": [_safe_str(o.reviewer) for o in disagree],
        "suspect_reviewers": [_safe_str(o.reviewer) for o in suspect],
        "failed_reviewers": [_safe_str(o.reviewer) for o in failed],
        "reviews": [o.to_dict() for o in outcomes],
    }


def select_results(
    report: Report,
    *,
    scope: str = "non-pass",
    ids: list[str] | None = None,
) -> list[Result]:
    """选出要复核的断言结果。

    默认只复核非 PASS 项：PASS 项的边际价值低（模型看不到工程文件，
    很难仅凭证据发现"漏检"），而调用成本与条数成正比。
    """
    if ids is not None:
        if isinstance(ids, (str, bytes)) or not isinstance(ids, (list, tuple, set, frozenset)):
            raise CrosscheckError(f"ids 必须是字符串序列或 None，实际类型 {type(ids).__name__}")
        if not ids:
            raise CrosscheckError(
                "ids 不能为空序列；如需按 scope 复核请传 ids=None（拒绝空 ids 静默放大为按 scope 全选）"
            )
        for i in ids:
            if not isinstance(i, str) or not i.strip():
                raise CrosscheckError(f"ids 元素必须是非空字符串，实际类型 {type(i).__name__}")
    if ids:
        known = {r.assertion_id for r in report.results}
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise CrosscheckError(f"断言 ID 不存在于本次报告: {unknown}")
        wanted = set(ids)
        return [r for r in report.results if r.assertion_id in wanted]

    if scope == "all":
        return list(report.results)
    if scope != "non-pass":
        raise CrosscheckError(f"未知 scope: {_safe_str(scope)!r}（可选 non-pass / all）")
    return [r for r in report.results if r.verdict != Verdict.PASS]


def _read_validated_prior_study(
    resume_from: str,
    *,
    case_name: str,
    blind: bool,
    prompt_version: str,
    prompt_sha: str,
    digest_sha256: str,
) -> dict[str, Any]:
    """读取并校验断点续跑 study 文件的头部与结构（纯本地，不发任何模型请求）。

    与 ``run_crosscheck`` 共用同一实现，保证错误文案、短路顺序与容错缺省完全一致；
    供批量执行器在扫描磁盘历史轮次文件时预筛可用候选（避免坏文件直接中断案例）。
    """
    resume_s = _coerce_path(resume_from, "续跑文件路径")
    try:
        with open(resume_s, encoding="utf-8-sig") as f:
            prior_study = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError as exc:
        raise CrosscheckError(f"续跑文件不存在: {_safe_str(resume_s)}") from exc
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise CrosscheckError(f"续跑文件不可读或不是合法 JSON: {exc}") from exc
    if not isinstance(prior_study, dict):
        raise CrosscheckError("续跑文件顶层必须是 study JSON 对象（crosscheck --json 的输出）")
    if prior_study.get("mode") != "live":
        raise CrosscheckError("续跑文件不是真实模型运行结果（mode=live），不能复用")
    if prior_study.get("case") != case_name:
        raise CrosscheckError(
            f"续跑文件案例不一致：{_safe_repr(prior_study.get('case'))} != {_safe_repr(case_name)}"
        )
    prior_blind = prior_study.get("blind")
    if not isinstance(prior_blind, bool) or prior_blind != bool(blind):
        raise CrosscheckError("续跑文件的 blind 口径与本次不一致，拒绝复用")
    if prior_study.get("prompt_version") != prompt_version:
        raise CrosscheckError("续跑文件的提示词版本与本次不一致，拒绝复用")
    if prior_study.get("prompt_sha256") != prompt_sha:
        raise CrosscheckError("续跑文件的提示词指纹与本次不一致，拒绝复用")
    if blind and prior_study.get("digest_sha256") != digest_sha256:
        raise CrosscheckError("续跑文件的盲审摘要指纹与本次不一致，拒绝复用")
    prior_calls_raw = prior_study.get("real_model_calls", 0)
    if type(prior_calls_raw) is not int or prior_calls_raw < 0:
        raise CrosscheckError(
            f"续跑文件 real_model_calls 必须是非负整数，实际 {_safe_repr(prior_calls_raw)}"
        )
    prior_items = prior_study.get("items", [])
    if prior_items is None:
        prior_items = []
    if not isinstance(prior_items, list):
        raise CrosscheckError("续跑文件 items 必须是数组")
    for it in prior_items:
        if not isinstance(it, dict):
            raise CrosscheckError("续跑文件 items 存在非对象条目")
        aid = _safe_str(it.get("id") or "")
        prior_reviews = it.get("reviews", [])
        if prior_reviews is None:
            prior_reviews = []
        if not isinstance(prior_reviews, list):
            raise CrosscheckError(f"续跑文件 {aid or '?'} 的 reviews 必须是数组")
        for rv_data in prior_reviews:
            if not isinstance(rv_data, dict):
                raise CrosscheckError(f"续跑文件 {aid or '?'} 的 reviews 存在非对象条目")
    return prior_study


def evaluate_resume_candidate(
    resume_from: str,
    *,
    case_name: str,
    spec_hashes: dict[str, str],
    blind: bool = True,
    prompt_version: str | None = None,
    prompt_sha: str | None = None,
    digest_sha256: str = "",
    candidate_ids: list[str] | None = None,
    reviewer_names: list[str] | None = None,
) -> dict[str, int] | None:
    """纯离线评估候选续跑文件的可复用健康槽位数；不可安全续跑时返回 ``None``。

    复用 ``_read_validated_prior_study`` 头部校验，再按 ``run_crosscheck`` 装载短路顺序
    预演 ``from_dict`` / reviewer / verdict / 重复槽位检查（不预演 messages_sha 上下文项，
    因此采用保守超集判重：此处判定可用的文件交给 ``run_crosscheck`` 装载必然零异常）。
    返回 ``{"score", "reusable_slots", "recheck_only_slots"}``；绝不发起网络请求。
    """
    if not isinstance(spec_hashes, dict):
        return None
    if candidate_ids is not None and (
        isinstance(candidate_ids, (str, bytes))
        or not isinstance(candidate_ids, (list, tuple, set, frozenset))
    ):
        return None
    if reviewer_names is not None and (
        isinstance(reviewer_names, (str, bytes))
        or not isinstance(reviewer_names, (list, tuple, set, frozenset))
    ):
        return None
    if candidate_ids is not None and not all(isinstance(x, str) for x in candidate_ids):
        return None
    if reviewer_names is not None and not all(isinstance(x, str) for x in reviewer_names):
        return None
    pv = prompt_version or (BLIND_PROMPT_VERSION if blind else PROMPT_VERSION)
    ps = prompt_sha or prompt_fingerprint(blind=blind)
    try:
        prior_study = _read_validated_prior_study(
            resume_from,
            case_name=case_name,
            blind=blind,
            prompt_version=pv,
            prompt_sha=ps,
            digest_sha256=digest_sha256,
        )
    except CrosscheckError:
        return None
    cand_set = set(candidate_ids) if candidate_ids is not None else None
    rev_set = set(reviewer_names) if reviewer_names is not None else None
    seen_keys: set[tuple[str, str]] = set()
    reusable = 0
    recheck_only = 0
    prior_items = prior_study.get("items")
    for it in prior_items if isinstance(prior_items, list) else []:
        aid = _safe_str(it.get("id") or "")
        current_spec = spec_hashes.get(aid, "")
        prior_spec = _safe_str(it.get("spec_sha256") or "")
        if not (bool(current_spec) and prior_spec == current_spec):
            continue
        for rv_data in it.get("reviews") or []:
            if rv_data.get("ok") is not True:
                continue
            if rv_data.get("skipped_reason") or rv_data.get("quota_exhausted"):
                continue
            try:
                rv_obj = ReviewOutcome.from_dict(rv_data, reused=True)
            except (TypeError, ValueError, AttributeError, OverflowError, RecursionError):
                return None
            if not rv_obj.reviewer or rv_obj.verdict not in VALID_VERDICTS:
                return None
            key = (aid, rv_obj.reviewer)
            if key in seen_keys:
                return None
            seen_keys.add(key)
            if cand_set is not None and aid not in cand_set:
                continue
            if rev_set is not None and rv_obj.reviewer not in rev_set:
                continue
            if (
                rv_data.get("conflict_recheck_pending") is True
                or (
                    rv_obj.reason_conflict
                    and (
                        bool(str(rv_obj.conflict_recheck_error).strip())
                        or not rv_obj.conflict_initial
                    )
                )
            ):
                recheck_only += 1
            else:
                reusable += 1
    return {
        "score": reusable + recheck_only,
        "reusable_slots": reusable,
        "recheck_only_slots": recheck_only,
    }


def run_crosscheck(
    case_dir: str,
    *,
    assertion_file: str | None = None,
    reviewers: list[Reviewer],
    scope: str = "non-pass",
    ids: list[str] | None = None,
    call: Callable[..., Any] | None = None,
    timeout: float = 120.0,
    max_tokens: int = 2048,
    fixture: dict[str, Any] | None = None,
    report: Report | None = None,
    blind: bool = False,
    workers: int = 1,
    retries: int = 0,
    retry_delay: float = 0.0,
    conflict_recheck: bool = False,
    max_calls: int = 0,
    resume_from: str | None = None,
) -> dict[str, Any]:
    """执行交叉验证，返回可序列化的结果字典。

    fixture 非 None 时为离线夹具模式：real_model_calls 恒为 0，
    报告与运行记录都会带 mode=fixture，避免被当成真实模型运行记录。
    blind=True 时采用真盲审：只给模型断言规格与原始工程数据摘要，
    不透露引擎判定与违反清单；引擎判定仍不被模型票数翻转。
    workers > 1 时并发调度各 (断言, 复核员) 独立任务，输出顺序严格确定。
    retries > 0 时对失败/响应不合法的单个复核员重试（夹具模式不重试）；
    real_model_calls 统计真实尝试次数（含重试），并保留每次失败原因。
    max_calls > 0 时整批真实模型调用硬上限，用尽后的调用位跳过不发请求。
    resume_from 指向上次 `--json` 结果时，复用同案例/同提示词/同盲审摘要且
    断言规格指纹（spec_sha256）一致的成功（ok=true）复核，仅补跑缺失、失败或
    规格已变的调用位；real_model_calls 只计本次新增。
    """
    if not isinstance(reviewers, (list, tuple)):
        raise CrosscheckError("reviewers 必须是复核员列表")
    if len(reviewers) < 2:
        raise CrosscheckError(
            f"交叉验证至少需要 2 个复核员，当前只有 {len(reviewers)} 个。"
            "单模型属自查，不构成交叉验证。"
        )
    seen_reviewers: set[str] = set()
    for rv in reviewers:
        if not isinstance(rv, Reviewer):
            raise CrosscheckError(
                f"复核员必须是 Reviewer 对象，实际为 {type(rv).__name__}"
            )
        if (
            not isinstance(rv.provider, str)
            or not isinstance(rv.model, str)
            or not rv.provider.strip()
            or not rv.model.strip()
        ):
            raise CrosscheckError(f"复核员厂商和模型名不能为空：{rv!r}")
        if rv.name in seen_reviewers:
            raise CrosscheckError(
                f"复核员重复: {rv.name}（同一模型复核两次不构成交叉验证）"
            )
        seen_reviewers.add(rv.name)
    if not isinstance(blind, bool):
        raise CrosscheckError(f"blind 必须是布尔值，实际 {_safe_repr(blind)}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or (isinstance(timeout, int) and timeout.bit_length() > 1024)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise CrosscheckError(f"timeout 必须是有限正数，实际 {_safe_repr(timeout)}")
    if (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or max_tokens <= 0
        or max_tokens.bit_length() > 31
    ):
        raise CrosscheckError(f"max_tokens 必须是正整数，实际 {_safe_repr(max_tokens)}")
    if (
        isinstance(workers, bool)
        or not isinstance(workers, int)
        or workers < 0
        or workers.bit_length() > 31
    ):
        raise CrosscheckError(f"workers 必须是非负整数，实际 {_safe_repr(workers)}")
    if (
        isinstance(retries, bool)
        or not isinstance(retries, int)
        or retries < 0
        or retries.bit_length() > 31
    ):
        raise CrosscheckError(f"retries 必须是非负整数，实际 {_safe_repr(retries)}")
    if (
        isinstance(retry_delay, bool)
        or not isinstance(retry_delay, (int, float))
        or (isinstance(retry_delay, int) and retry_delay.bit_length() > 1024)
        or not math.isfinite(retry_delay)
        or retry_delay < 0
    ):
        raise CrosscheckError(f"retry_delay 必须是有限非负数，实际 {_safe_repr(retry_delay)}")
    if (
        isinstance(max_calls, bool)
        or not isinstance(max_calls, int)
        or max_calls < 0
        or max_calls.bit_length() > 63
    ):
        raise CrosscheckError(f"max_calls 必须是非负整数，实际 {_safe_repr(max_calls)}")
    case_dir = _coerce_path(case_dir, "case_dir")
    if assertion_file is not None:
        assertion_file = _coerce_path(assertion_file, "assertion_file")
    if resume_from is not None:
        resume_from = _coerce_path(resume_from, "resume_from")
    retries = int(retries)
    retry_delay = float(retry_delay)
    max_calls = int(max_calls)
    if fixture is not None:
        if not isinstance(fixture, dict):
            raise CrosscheckError("夹具顶层必须是对象（断言ID → 复核员 → 响应）")
        for aid, entry in fixture.items():
            if not isinstance(entry, dict):
                raise CrosscheckError(
                    f"夹具中断言 {_safe_repr(aid)} 的响应必须是对象（复核员 → 响应），实际为 {type(entry).__name__}"
                )
    if assertion_file is None:
        assertion_file = os.path.join(case_dir, "assertions.json")

    if report is None:
        report = run_case(case_dir, assertion_file)

    with open(assertion_file, "rb") as f:
        assertions_sha256 = hashlib.sha256(f.read()).hexdigest()
    meta, assertions = load_assertions(assertion_file)
    amap = {a.id: a for a in assertions}
    spec_hashes = {a.id: assertion_spec_sha256(a) for a in assertions}

    engineering_digest = ""
    digest_sha256 = ""
    prompt_version = BLIND_PROMPT_VERSION if blind else PROMPT_VERSION
    prompt_sha = prompt_fingerprint(blind=blind)
    if blind:
        engineering_digest = build_blind_digest(
            case_dir, meta.get("project") if isinstance(meta, dict) else None
        )
        digest_sha256 = hashlib.sha256(engineering_digest.encode("utf-8")).hexdigest()[:16]

    targets = select_results(report, scope=scope, ids=ids)
    intent_map: dict[str, str] = {}
    if blind:
        for r in targets:
            a = amap.get(r.assertion_id)
            intent_map[r.assertion_id] = extract_intent_excerpt(
                case_dir, a.source if a else ""
            )
    messages_sha_by_id: dict[str, str] = {}
    for r in targets:
        if r.verdict == Verdict.ERROR:
            continue
        a = amap.get(r.assertion_id)
        msgs = (
            build_blind_messages(r, a, engineering_digest, intent_map.get(r.assertion_id, ""))
            if blind
            else build_messages(r, a)
        )
        canonical = json.dumps(_clean_json_strings(msgs), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        messages_sha_by_id[r.assertion_id] = hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()
    reused: dict[tuple[str, str], ReviewOutcome] = {}
    pending_rechecks: dict[tuple[str, str], ReviewOutcome] = {}
    prior_study: dict[str, Any] | None = None
    prior_real_calls = 0
    stale_spec_skipped = 0
    stale_context_skipped = 0
    if resume_from is not None:
        if fixture is not None:
            raise CrosscheckError("夹具模式不能与断点续跑（--resume）同时使用")
        prior_study = _read_validated_prior_study(
            resume_from,
            case_name=report.case,
            blind=bool(blind),
            prompt_version=prompt_version,
            prompt_sha=prompt_sha,
            digest_sha256=digest_sha256,
        )
        prior_real_calls = prior_study.get("real_model_calls", 0)
        stale_spec_skipped = 0
        prior_items = prior_study.get("items")
        if not isinstance(prior_items, list):
            prior_items = []
        for it in prior_items:
            aid = _safe_str(it.get("id") or "")
            current_spec = spec_hashes.get(aid, "")
            prior_spec = _safe_str(it.get("spec_sha256") or "")
            spec_matches = bool(current_spec) and prior_spec == current_spec
            current_msg_sha = messages_sha_by_id.get(aid, "")
            prior_msg_sha = _safe_str(it.get("messages_sha256") or "")
            context_matches = bool(current_msg_sha) and prior_msg_sha == current_msg_sha
            for rv_data in (it.get("reviews") or []):
                if rv_data.get("ok") is not True:
                    continue
                if not spec_matches:
                    # 同 ID 但断言规格/参数已变（或旧版续跑文件没有规格指纹）：
                    # 旧结论是针对旧规格给出的，不能复用。
                    stale_spec_skipped += 1
                    continue
                if not context_matches:
                    # 同规格但实际发给复核员的提示词上下文变了（非盲审的引擎判定/证据/备注、
                    # 盲审的意图摘录等），旧复核结论不可复用；旧版文件无输入指纹同样拒绝复用。
                    stale_context_skipped += 1
                    continue
                if rv_data.get("skipped_reason") or rv_data.get("quota_exhausted"):
                    continue
                try:
                    rv_obj = ReviewOutcome.from_dict(rv_data, reused=True)
                except (TypeError, ValueError, AttributeError, OverflowError, RecursionError) as exc:
                    raise CrosscheckError(
                        f"续跑文件条目无法解析：{aid or '?'} × {_safe_str(rv_data.get('reviewer'))}: "
                        f"{_safe_str(exc)}"
                    ) from exc
                if not rv_obj.reviewer:
                    raise CrosscheckError(f"续跑文件条目缺少 reviewer：{aid or '?'}")
                if rv_obj.verdict not in VALID_VERDICTS:
                    raise CrosscheckError(
                        f"续跑文件复核结论非法：{aid or '?'} × {rv_obj.reviewer}: "
                        f"{rv_obj.verdict!r}"
                    )
                key = (aid, rv_obj.reviewer)
                if key in reused or key in pending_rechecks:
                    raise CrosscheckError(
                        f"续跑文件存在重复复核记录：{aid} × {rv_obj.reviewer}，拒绝复用"
                    )
                if conflict_recheck and (
                    rv_data.get("conflict_recheck_pending") is True
                    or (
                        rv_obj.reason_conflict
                        and (
                            bool(str(rv_obj.conflict_recheck_error).strip())
                            or not rv_obj.conflict_initial
                        )
                    )
                ):
                    # 初始回答已成功但欠一次有效矛盾复核（含此前未开 --conflict-recheck
                    # 导致 conflict_initial 为空的情形）：只补做 recheck，不重发初始提示词；
                    # 已澄清过（conflict_initial 非空）仍矛盾的结论仍走 reused 幂等复用。
                    pending_rechecks[key] = rv_obj
                else:
                    reused[key] = rv_obj
    items: list[dict[str, Any]] = []
    real_calls = 0
    eff_workers = 1 if fixture is not None else max(1, int(workers or 1))
    # 延迟解析默认 chat，避免定义期默认参数绑定导致 monkeypatch 失效、测试误发真实请求。
    if call is None:
        call = chat
    health = ReviewerHealth()
    budget = CallBudget(max_calls)

    if eff_workers > 1 and fixture is None:
        live_jobs: list[tuple[int, int, Result, Reviewer, list[dict[str, str]]]] = []
        outcomes_by_idx: dict[int, list[ReviewOutcome | None]] = {}
        for idx, r in enumerate(targets):
            if r.verdict == Verdict.ERROR:
                continue
            a = amap.get(r.assertion_id)
            msgs = (
                build_blind_messages(r, a, engineering_digest, intent_map.get(r.assertion_id, ""))
                if blind
                else build_messages(r, a)
            )
            outcomes_by_idx[idx] = [None] * len(reviewers)
            for rv_idx, rv in enumerate(reviewers):
                cached = reused.get((r.assertion_id, rv.name))
                if cached is not None:
                    outcomes_by_idx[idx][rv_idx] = cached
                else:
                    live_jobs.append((idx, rv_idx, r, rv, msgs))

        if live_jobs:
            with ThreadPoolExecutor(max_workers=min(eff_workers, len(live_jobs))) as pool:
                fut_map = []
                for idx, rv_idx, job_r, rv, msgs in live_jobs:
                    prior_initial = pending_rechecks.get((job_r.assertion_id, rv.name))
                    if prior_initial is not None:
                        fut = pool.submit(
                            _call_pending_conflict_recheck,
                            prior_initial,
                            rv,
                            msgs,
                            call=call,
                            timeout=timeout,
                            max_tokens=max_tokens,
                            health=health,
                            budget=budget,
                        )
                    else:
                        fut = pool.submit(
                            _call_with_guards,
                            rv,
                            msgs,
                            call=call,
                            timeout=timeout,
                            max_tokens=max_tokens,
                            retries=retries,
                            retry_delay=retry_delay,
                            conflict_recheck=conflict_recheck,
                            health=health,
                            budget=budget,
                        )
                    fut_map.append((idx, rv_idx, fut))
                for idx, rv_idx, fut in fut_map:
                    outcomes_by_idx[idx][rv_idx] = fut.result()

        for idx, r in enumerate(targets):
            if r.verdict == Verdict.ERROR:
                # 引擎 ERROR 项不发模型请求，但同样携带规格/意图/消息指纹字段（空串消息指纹），
                # 保持 study["items"] 字段结构恒定，避免 study_to_record 写出空串规格指纹。
                item = summarize_item(r, [])
                a = amap.get(r.assertion_id)
                item["intent_source"] = a.source if a else ""
                item["spec_sha256"] = spec_hashes.get(r.assertion_id, "")
                item["messages_sha256"] = messages_sha_by_id.get(r.assertion_id, "")
                items.append(item)
                continue
            outcomes = [o for o in outcomes_by_idx[idx] if o is not None]
            real_calls += sum(o.attempts for o in outcomes if not o.reused)
            item = summarize_item(r, outcomes)
            a = amap.get(r.assertion_id)
            item["intent_source"] = a.source if a else ""
            item["spec_sha256"] = spec_hashes.get(r.assertion_id, "")
            item["messages_sha256"] = messages_sha_by_id.get(r.assertion_id, "")
            items.append(item)
    else:
        for r in targets:
            if r.verdict == Verdict.ERROR:
                # 引擎判定为 ERROR 说明取证或断言定义本身失败，
                # 模型复核无意义（它同样拿不到可用证据）。直接跳过，不浪费调用。
                # 同样补齐规格/意图/消息指纹字段，保证 items 结构与非跳过项一致。
                item = summarize_item(r, [])
                a = amap.get(r.assertion_id)
                item["intent_source"] = a.source if a else ""
                item["spec_sha256"] = spec_hashes.get(r.assertion_id, "")
                item["messages_sha256"] = messages_sha_by_id.get(r.assertion_id, "")
                items.append(item)
                continue

            if fixture is not None:
                item_fixture = fixture.get(r.assertion_id) or {}
                outcomes = review_one(
                    r,
                    amap.get(r.assertion_id),
                    reviewers,
                    fixture=item_fixture,
                    blind=blind,
                    engineering_digest=engineering_digest,
                    intent_excerpt=intent_map.get(r.assertion_id, ""),
                )
            else:
                slot_outcomes: list[ReviewOutcome | None] = [
                    reused.get((r.assertion_id, rv.name)) for rv in reviewers
                ]
                missing = [
                    rv
                    for rv, slot in zip(reviewers, slot_outcomes)
                    if slot is None
                    and (r.assertion_id, rv.name) not in pending_rechecks
                ]
                if missing:
                    fresh_outcomes = review_one(
                        r,
                        amap.get(r.assertion_id),
                        missing,
                        call=call,
                        timeout=timeout,
                        max_tokens=max_tokens,
                        blind=blind,
                        engineering_digest=engineering_digest,
                        intent_excerpt=intent_map.get(r.assertion_id, ""),
                        retries=retries,
                        retry_delay=retry_delay,
                        conflict_recheck=conflict_recheck,
                        health=health,
                        budget=budget,
                    )
                    fresh_map = {o.reviewer: o for o in fresh_outcomes}
                    for i, rv in enumerate(reviewers):
                        if slot_outcomes[i] is None and (r.assertion_id, rv.name) not in pending_rechecks:
                            slot_outcomes[i] = fresh_map[rv.name]
                    real_calls += sum(o.attempts for o in fresh_outcomes if not o.reused)
                for i, rv in enumerate(reviewers):
                    prior_initial = pending_rechecks.get((r.assertion_id, rv.name))
                    if prior_initial is not None and slot_outcomes[i] is None:
                        a = amap.get(r.assertion_id)
                        msgs = (
                            build_blind_messages(
                                r, a, engineering_digest, intent_map.get(r.assertion_id, "")
                            )
                            if blind
                            else build_messages(r, a)
                        )
                        recheck_out = _call_pending_conflict_recheck(
                            prior_initial,
                            rv,
                            msgs,
                            call=call,
                            timeout=timeout,
                            max_tokens=max_tokens,
                            health=health,
                            budget=budget,
                        )
                        slot_outcomes[i] = recheck_out
                        real_calls += recheck_out.attempts
                outcomes = [o for o in slot_outcomes if o is not None]

            item = summarize_item(r, outcomes)
            a = amap.get(r.assertion_id)
            item["intent_source"] = a.source if a else ""
            item["spec_sha256"] = spec_hashes.get(r.assertion_id, "")
            item["messages_sha256"] = messages_sha_by_id.get(r.assertion_id, "")
            items.append(item)

    def _n(outcome: str) -> int:
        return sum(1 for i in items if i["outcome"] == outcome)

    study: dict[str, Any] = {
        "case": _safe_str(report.case),
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "mode": "fixture" if fixture is not None else "live",
        "blind": bool(blind),
        "assertion_file": _safe_str(os.path.basename(assertion_file)),
        "assertions_sha256": assertions_sha256,
        "prompt_version": prompt_version,
        "prompt_sha256": prompt_sha,
        "real_model_calls": real_calls,
        "reviewers": [_safe_str(rv.name) for rv in reviewers],
        "scope": "ids" if ids else _safe_str(scope),
        "engine_summary": report.summary,
        "summary": {
            "reviewed": len(items),
            "consensus": _n(OUTCOME_CONSENSUS),
            "disputed": _n(OUTCOME_DISPUTED),
            "suspect": _n(OUTCOME_SUSPECT),
            # 条目级计数：只要有复核员被标记矛盾就计入，无论 outcome 落在哪一类
            "suspect_flagged": sum(
                1 for i in items if i.get("suspect_reviewers")
            ),
            "incomplete": _n(OUTCOME_INCOMPLETE),
            "failed": _n(OUTCOME_FAILED),
            "skipped": _n(OUTCOME_SKIPPED),
            "escalated": sum(1 for i in items if i["escalated"]),
        },
        "items": items,
    }
    if blind:
        study["digest_sha256"] = digest_sha256
    if retries > 0 or retry_delay > 0:
        study["retry_policy"] = {
            "retries": retries,
            "retry_delay_s": retry_delay,
            "applies_to": "failed_or_invalid_single_reviewer",
            "mode": "fixture_ignored" if fixture is not None else "live",
        }
    if conflict_recheck:
        study["conflict_recheck"] = {
            "max_rechecks": 1,
            "applies_to": "reason_verdict_conflict_single_reviewer",
            "mode": "fixture_ignored" if fixture is not None else "live",
        }
    quota_summary = health.summary()
    if quota_summary["triggered"]:
        study["quota_circuit_breaker"] = quota_summary
    fatal_summary = health.fatal_summary()
    if fatal_summary["triggered"]:
        study["request_circuit_breaker"] = fatal_summary
    if max_calls > 0:
        budget_summary = budget.summary()
        budget_summary["mode"] = "fixture_ignored" if fixture is not None else "live"
        study["call_budget"] = budget_summary
    if prior_study is not None:
        reused_count = sum(
            1 for it in items for rev in it["reviews"] if rev.get("reused")
        )
        study["resume"] = {
            "source": _safe_str(os.path.basename(resume_from or "")),
            "prior_generated_at": _safe_str(prior_study.get("generated_at") or ""),
            "reused": reused_count,
            "recheck_only": len(pending_rechecks),
            "new_model_calls": real_calls,
            "prior_real_model_calls": prior_real_calls,
            "stale_spec_skipped": stale_spec_skipped,
            "stale_context_skipped": stale_context_skipped,
        }
    return study


def _short(text: Any, limit: int = 160) -> str:
    t = " ".join(_safe_str(text).split())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def render_report(study: dict[str, Any]) -> str:
    """渲染人可读的交叉验证报告。"""
    s = study["summary"]
    lines: list[str] = []
    lines.append(f"# 多模型交叉验证报告：{study['case']}")
    lines.append("")
    lines.append(f"生成时间：{study['generated_at']}")
    lines.append(f"复核员：{'、'.join(study['reviewers'])}")
    lines.append(f"复核范围：{study['scope']}")
    if study.get("blind"):
        lines.append(
            f"盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 {study.get('digest_sha256', '?')}）"
        )
    lines.append(
        f"提示词版本：{study.get('prompt_version', '(未记录)')}"
        f"（指纹 {study.get('prompt_sha256', '?')}）"
    )
    retry_policy = study.get("retry_policy")
    if retry_policy:
        if retry_policy.get("mode") == "fixture_ignored":
            lines.append("重试策略：夹具模式忽略重试设置（未发起模型调用）")
        else:
            lines.append(
                f"重试策略：失败或响应不合法的单个复核员最多重试 "
                f"{retry_policy.get('retries', 0)} 次（间隔 {retry_policy.get('retry_delay_s', 0):g} 秒）；"
                "`real_model_calls` 统计真实调用尝试次数"
            )
    conflict_policy = study.get("conflict_recheck")
    if conflict_policy:
        if conflict_policy.get("mode") == "fixture_ignored":
            lines.append("矛盾复核策略：夹具模式忽略（未发起模型调用）")
        else:
            lines.append(
                "矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次"
                "（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）"
            )
    quota = study.get("quota_circuit_breaker")
    if quota and quota.get("triggered"):
        reviewers_txt = "；".join(
            f"{name}: {_short(err, 100)}" for name, err in (quota.get("reviewers") or {}).items()
        )
        lines.append(
            f"配额熔断：以下复核员返回余额/配额不足后不再重试，并跳过后续调用位 "
            f"{quota.get('skipped_calls', 0)} 次 — {reviewers_txt}"
        )
    req_cb = study.get("request_circuit_breaker")
    if req_cb and req_cb.get("triggered"):
        reviewers_txt = "；".join(
            f"{name}: {_short(err, 100)}" for name, err in (req_cb.get("reviewers") or {}).items()
        )
        lines.append(
            f"致命请求错误熔断：以下复核员返回密钥无效/模型不存在等永久性错误后不再重试，"
            f"并跳过后续调用位 {req_cb.get('skipped_calls', 0)} 次 — {reviewers_txt}"
        )
    budget_policy = study.get("call_budget")
    if budget_policy:
        if budget_policy.get("mode") == "fixture_ignored":
            lines.append("模型调用预算：夹具模式忽略（未发起模型调用）")
        else:
            lines.append(
                f"模型调用预算：上限 {budget_policy.get('limit', 0)} 次，"
                f"实际使用 {budget_policy.get('used', 0)} 次，"
                f"预算耗尽跳过 {budget_policy.get('blocked', 0)} 次"
            )
    resume = study.get("resume")
    if resume:
        lines.append(
            f"断点续跑：复用前次成功复核 {resume.get('reused', 0)} 条"
            f"（来源 {resume.get('source') or '?'}，前次调用 "
            f"{resume.get('prior_real_model_calls', 0)} 次），本次新增调用 "
            f"{resume.get('new_model_calls', 0)} 次"
        )
    lines.append("")

    if study["mode"] == "fixture":
        lines.append(
            "> ⚠️ **夹具模式**：本次未调用任何模型（real_model_calls = 0），"
            "响应来自本地夹具文件。**不得作为模型运行记录使用。**"
        )
        lines.append("")

    lines.append("## 汇总")
    lines.append("")
    lines.append("| 项 | 数量 |")
    lines.append("|---|---|")
    lines.append(f"| 真实模型调用次数 | {study.get('real_model_calls', 0)} |")
    lines.append(f"| 复核条数 | {s['reviewed']} |")
    lines.append(f"| 一致 consensus | {s['consensus']} |")
    lines.append(f"| 分歧 disputed | {s['disputed']} |")
    lines.append(f"| 疑似自相矛盾 suspect | {s.get('suspect', 0)} |")
    lines.append(
        f"| 含疑似自相矛盾复核的条目 | {s.get('suspect_flagged', 0)} |"
    )
    lines.append(f"| 不完整 incomplete | {s['incomplete']} |")
    lines.append(f"| 全部失败 failed | {s['failed']} |")
    lines.append(f"| 跳过 skipped | {s['skipped']} |")
    lines.append(f"| **升级为人工复核** | **{s['escalated']}** |")
    lines.append("")

    escalated = [i for i in study["items"] if i["escalated"]]
    if escalated:
        lines.append("## 升级为人工复核（分歧或不完整）")
        lines.append("")
        for it in escalated:
            lines.append(f"### {it['id']} — {it['description']}")
            lines.append("")
            lines.append(f"- 引擎判定：`{it['engine_verdict']}`（**不因模型结论改变**）")
            lines.append(f"- 复核状态：`{it['outcome']}`")
            if it["disagreeing"]:
                lines.append(f"- 分歧复核员：{'、'.join(it['disagreeing'])}")
            if it["failed_reviewers"]:
                lines.append(f"- 失败复核员：{'、'.join(it['failed_reviewers'])}")
            if it.get("suspect_reviewers"):
                lines.append(
                    f"- 疑似自相矛盾的复核员：{'、'.join(it['suspect_reviewers'])}"
                )
            for rv in it["reviews"]:
                if rv["ok"]:
                    mark = "≠ 引擎" if rv["verdict"] != it["engine_verdict"] else "= 引擎"
                    warn = ""
                    if rv.get("attempts", 1) > 1:
                        warn += f"（共尝试 {rv['attempts']} 次后成功）"
                    if rv.get("conflict_initial"):
                        init = rv["conflict_initial"]
                        warn += (
                            f"（矛盾复核前为 {init.get('verdict', '?')}，"
                            f"命中「{init.get('conflict_hint', '')}」）"
                        )
                    if rv.get("reason_conflict"):
                        warn += (
                            " ⚠️**理由与结论疑似矛盾**"
                            f"（触发词：{rv.get('conflict_hint', '')}）"
                        )
                    lines.append(
                        f"- `{rv['reviewer']}` → `{rv['verdict']}`（{mark}，"
                        f"置信 {rv['confidence']}）：{_short(rv['reason'])}{warn}"
                    )
                else:
                    attempts_txt = (
                        f"（共尝试 {rv['attempts']} 次）" if rv.get("attempts", 1) > 1 else ""
                    )
                    lines.append(
                        f"- `{rv['reviewer']}` → **失败**{attempts_txt}：{_short(rv['error'])}"
                    )
            lines.append("")

    agreed = [i for i in study["items"] if i["outcome"] == OUTCOME_CONSENSUS]
    if agreed:
        lines.append("## 一致项")
        lines.append("")
        lines.append("| ID | 引擎判定 | 复核员 | 理由摘要 |")
        lines.append("|---|---|---|---|")
        for it in agreed:
            reasons = "；".join(
                f"{rv['reviewer']}: {_short(rv['reason'], 60)}"
                + (f"（尝试 {rv['attempts']} 次）" if rv.get("attempts", 1) > 1 else "")
                for rv in it["reviews"]
                if rv["ok"]
            )
            lines.append(
                f"| {it['id']} | `{it['engine_verdict']}` | "
                f"{len(it['reviews'])} 个 | {reasons} |"
            )
        lines.append("")

    skipped = [i for i in study["items"] if i["outcome"] == OUTCOME_SKIPPED]
    if skipped:
        lines.append("## 跳过项（引擎判定为 ERROR）")
        lines.append("")
        for it in skipped:
            lines.append(
                f"- **{it['id']}** {it['description']} — "
                "取证或断言定义本身失败，模型复核无意义，需人工修正断言或取证"
            )
        lines.append("")

    lines.append("## 这份报告能说明什么、不能说明什么")
    lines.append("")
    lines.append("- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。")
    lines.append("- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。")
    lines.append("- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。")
    lines.append("- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。")
    lines.append(
        "- 理由与结论疑似矛盾的复核会被标记并升级人工复核；"
        "该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。"
    )
    lines.append("")
    return "\n".join(lines)
