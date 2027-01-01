"""断言生成：自然语言意图 -> 断言集。

核心立场：**模型输出不可信**。

模型生成的断言集在写入文件前必须通过四层校验：
1. 结构  —— 顶层是对象，含 assertions 数组
2. 字段  —— 每条断言 id/kind/description/params 齐全，id 唯一，kind 已注册
3. 语义  —— 引用的位号与引脚号必须真实存在于网表（防模型幻觉）
4. 加载  —— 断言集必须能加载为引擎使用的断言对象，CLI 的 `--verify` 可继续逐条求值

任何一层不过，就把具体错误回灌给模型要求修正，最多重试 max_retries 次。
全部尝试失败则报错退出，**绝不写入未经校验的断言集**。

关于第 3 层的边界：位号与引脚号是「我在检查谁」，必须真实存在；
网络名是「我期望它是什么」，允许不存在——断言某网络未接入正是有效的缺陷检出。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any

from ..evaluators import available_kinds
from ..evidence import Netlist
from ..severity import SEVERITIES, normalize_severity
from .prompt import (
    build_system_prompt,
    check_param_types,
    format_recommended_kinds_hint,
    netlist_summary,
)
from .provider import ChatResult, LLMError, chat, strip_think_blocks


class GenerationError(RuntimeError):
    """断言生成失败。"""


def _safe_str(value: Any) -> str:
    try:
        return str(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _is_finite_number(value: Any) -> bool:
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def _check_utf8_text(value: str, label: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise GenerationError(f"{label} 含无法 UTF-8 编码的非法代理字符") from exc


def _utf8_safe(value: Any) -> str:
    """返回可按 UTF-8 编码的字符串（孤立代理替换为 '?'），用于错误记录与归档序列化。"""
    text = value if isinstance(value, str) else _safe_str(value)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _safe_chat_record(chat_meta: Any) -> dict[str, Any]:
    """清洗运行记录里的 chat 元信息，保证键值均可 JSON/UTF-8 安全序列化。"""
    if not isinstance(chat_meta, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in chat_meta.items():
        key = _utf8_safe(k)
        if isinstance(v, (str,)):
            out[key] = _utf8_safe(v)
        elif isinstance(v, (int, float, bool)) or v is None:
            out[key] = v
        else:
            out[key] = _utf8_safe(v)
    return out


def _audit_item_values(item: dict[str, Any], label: str) -> list[str]:
    """迭代扫描断言中的字符串/数值/对象键，提前拦截会让 json.dumps 或 UTF-8 落盘崩溃的值。

    - 孤立代理字符（模型 JSON 含单个反斜杠代理转义即可产生）能过 json.loads，但写 UTF-8 文件必崩；
    - 数组/嵌套对象内的 NaN/Infinity（如 1e999 溢出）不被外层 array/object 类型校验覆盖；
    - 超过位数上限的超大整数会在 json.dumps 时抛 ValueError；
    - 非字符串键（仅程序化调用可能遇到）会被 json.dumps 拒绝。
    用迭代栈 + 容器 id 去重，深嵌套不触发 RecursionError，循环引用也不会死循环。
    """
    has_bad_utf8 = False
    has_bad_float = False
    has_bad_int = False
    has_bad_key = False
    seen_containers: set[int] = set()
    stack: list[Any] = [item]
    steps = 0
    while stack and steps < 200000:
        steps += 1
        cur = stack.pop()
        if isinstance(cur, str):
            if not has_bad_utf8:
                try:
                    cur.encode("utf-8")
                except UnicodeEncodeError:
                    has_bad_utf8 = True
        elif isinstance(cur, bool) or cur is None:
            continue
        elif isinstance(cur, float):
            if not has_bad_float and not math.isfinite(cur):
                has_bad_float = True
        elif isinstance(cur, int):
            if not has_bad_int:
                try:
                    str(cur)
                except ValueError:
                    has_bad_int = True
        elif isinstance(cur, dict):
            if id(cur) in seen_containers:
                continue
            seen_containers.add(id(cur))
            for k, v in cur.items():
                if not isinstance(k, str):
                    has_bad_key = True
                elif not has_bad_utf8:
                    try:
                        k.encode("utf-8")
                    except UnicodeEncodeError:
                        has_bad_utf8 = True
                stack.append(v)
        elif isinstance(cur, list):
            if id(cur) in seen_containers:
                continue
            seen_containers.add(id(cur))
            stack.extend(cur)
    errs: list[str] = []
    if has_bad_utf8:
        errs.append(f"{label}: 含无法 UTF-8 编码的非法代理字符，请使用正常 Unicode 文本")
    if has_bad_float:
        errs.append(f"{label}: 含非有限数值（NaN/Infinity），数值参数必须是有限实数")
    if has_bad_int:
        errs.append(f"{label}: 含超出可序列化范围的超大整数")
    if has_bad_key:
        errs.append(f"{label}: 对象键必须是字符串")
    return errs


@dataclass
class Attempt:
    """一次生成尝试的记录。"""

    index: int
    errors: list[str] = field(default_factory=list)
    chat: dict[str, Any] = field(default_factory=dict)
    accepted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt": self.index,
            "accepted": self.accepted,
            "errors": [_utf8_safe(e) for e in self.errors] if isinstance(self.errors, list) else [],
            "chat": _safe_chat_record(self.chat),
        }


@dataclass
class GenerationResult:
    """生成结果与完整运行记录。"""

    assertions: dict[str, Any]
    attempts: list[Attempt]
    intent: str
    system_prompt_sha256: str = ""
    engineering_evidence_sha256: str = ""
    coverage_audit: list[str] = field(default_factory=list)
    critique_applied: bool = False

    @property
    def accepted_attempt(self) -> Attempt | None:
        for a in self.attempts:
            if a.accepted:
                return a
        return None

    def to_record(self) -> dict[str, Any]:
        """产出可归档的模型运行记录（赛事要求：厂商/版本/样例/命令）。"""
        acc = self.accepted_attempt
        raw_items = self.assertions.get("assertions") if isinstance(self.assertions, dict) else None
        return {
            "intent": _utf8_safe(self.intent),
            "system_prompt_sha256": self.system_prompt_sha256,
            "engineering_evidence_sha256": self.engineering_evidence_sha256,
            "accepted_on_attempt": acc.index if acc else None,
            "total_attempts": len(self.attempts),
            "critique_applied": self.critique_applied,
            "coverage_audit": [_utf8_safe(x) for x in self.coverage_audit] if isinstance(self.coverage_audit, list) else [],
            "model": _safe_chat_record(acc.chat) if acc else {},
            "attempts": [a.to_dict() for a in self.attempts],
            "assertion_count": len(raw_items) if isinstance(raw_items, list) else 0,
        }


# --------------------------------------------------------------------------
# JSON 提取
# --------------------------------------------------------------------------

_FENCE = re.compile(
    r"(?:`{3,}|~{3,})[ \t]*(?:json)?[ \t]*\r?\n?(.*?)(?:`{3,}|~{3,})",
    re.S | re.I,
)


class _DuplicateJsonKeyError(ValueError):
    """模型输出 JSON 含重复键时立即中止，避免回退 raw_decode 解析内层子对象。"""


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateJsonKeyError(f"JSON 存在重复字段: {_utf8_safe(str(k))!r}")
        out[k] = v
    return out


def extract_json(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象。

    容忍四种常见情况：纯 JSON、markdown 代码块包裹、JSON 前后有说明文字、
    说明文字中夹带大括号。多个合法对象并列时取第一个可解析的对象。
    """
    if not isinstance(text, str):
        raise GenerationError(f"模型输出不是字符串（{type(text).__name__}）")
    t_clean = strip_think_blocks(text)
    candidates: list[str] = []

    for m in _FENCE.finditer(t_clean):
        candidates.append(m.group(1).strip())
    # 围栏候选仍优先（保持「多个对象取第一个合法 JSON」与优先代码块语义）；
    # 若围栏里都是说明文字/坏示例，仍回退尝试全文裸 JSON，避免漏掉围栏外的最终答案。
    fallback_text = t_clean.strip()
    if fallback_text and (not candidates or candidates[-1] != fallback_text):
        candidates.append(fallback_text)

    for cand in candidates:
        start = cand.find("{")
        if start == -1:
            continue
        # 先走 O(1) 的常规路径：第一个 { 到最后一个 } 正好是 JSON
        end = cand.rfind("}")
        if end > start:
            try:
                data = json.loads(
                    cand[start : end + 1], object_pairs_hook=_unique_json_fields
                )
            except _DuplicateJsonKeyError as exc:
                raise GenerationError(f"模型输出 JSON 存在重复字段：{exc}") from exc
            except (ValueError, RecursionError):
                data = None
            if isinstance(data, dict):
                return data
        # 说明文字带大括号或多个对象时，逐个 { 用 raw_decode 尝试
        decoder = json.JSONDecoder(object_pairs_hook=_unique_json_fields)
        pos = start
        while pos != -1:
            try:
                data, _ = decoder.raw_decode(cand, pos)
            except _DuplicateJsonKeyError as exc:
                raise GenerationError(f"模型输出 JSON 存在重复字段：{exc}") from exc
            except (ValueError, RecursionError):
                pos = cand.find("{", pos + 1)
                continue
            if isinstance(data, dict):
                return data
            pos = cand.find("{", pos + 1)

    raise GenerationError(
        "模型输出中找不到合法 JSON 对象（已剥离思维链）。前 400 字符：\n" + _utf8_safe(t_clean[:400])
    )


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------

# 每种 kind 引用了哪些「被测对象」字段：(位号字段, 引脚字段, 网络字段)
_REFS: dict[str, list[tuple[str, str, str]]] = {
    "net_connectivity": [("connections", "designator", "pin")],
    "pin_floating": [("expected", "designator", "pin")],
    "same_name_pins": [],
    "net_exists": [],
    "component_value": [],
    "component_footprint": [],
    "component_lcsc": [],
    "all_components_lcsc": [],
    "component_count": [],
    "production_file": [],
    "bom_netlist_match": [],
    "cpl_netlist_match": [],
    "manual_confirm": [],
}


def _check_required_params(kind: str, params: dict[str, Any], where: str) -> list[str]:
    """按 kind 检查必填参数。规格见 prompt.KIND_SPECS。"""
    errs: list[str] = []
    required: dict[str, list[str]] = {
        "net_connectivity": ["connections"],
        "pin_floating": ["expected"],
        "same_name_pins": ["designator", "pins"],
        "net_exists": ["net"],
        "component_value": ["designator", "value"],
        "component_footprint": ["designator", "footprint"],
        "component_lcsc": ["designator"],
        "component_count": ["count"],
        "production_file": ["file"],
        "manual_confirm": ["reason", "method"],
        "pcb_pad_distance": ["from", "to", "max_mm"],
        "power_net_supply_source": ["power_net", "entry_nets"],
    }
    for key in required.get(kind, []):
        if key not in params or params[key] is None:
            errs.append(f"{where}: 缺少必填参数 {key!r}（kind={kind}）")
    return errs


def _strip_text_field(
    item: dict[str, Any], key: str, where: str, errs: list[str]
) -> str:
    """读取必须为字符串的字段；类型错误直接记入 errs，不做 str() 宽容转换。"""
    value = item.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        errs.append(f"{where}: {key} 必须是字符串，实际为 {type(value).__name__}")
        return ""
    return value.strip()


def _normalize_generated_fields(data: dict[str, Any]) -> None:
    """校验通过后规范化生成字段，保证写出文件能直接回灌引擎。"""
    items = data.get("assertions")
    if not isinstance(items, list):
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("id", "kind", "description", "source"):
            value = item.get(key)
            if isinstance(value, str):
                item[key] = value.strip()
        severity = item.get("severity")
        if isinstance(severity, str):
            normalized = normalize_severity(severity)
            if normalized:
                item["severity"] = normalized


def validate_assertions(data: dict[str, Any], nl: Netlist) -> list[str]:
    """四层校验中的前三层。返回错误列表，空列表表示通过。"""
    errs: list[str] = []

    # ---- 1. 结构 ----
    if not isinstance(data, dict):
        return [f"断言集顶层必须是 JSON 对象，实际为 {type(data).__name__}"]
    raw = data.get("assertions")
    if not isinstance(raw, list):
        return ["顶层缺少 assertions 数组，或它不是数组"]
    if not raw:
        return ["assertions 数组为空：未生成任何断言"]

    kinds = set(available_kinds())
    designators = set(nl.designators())
    seen_ids: set[str] = set()

    for i, item in enumerate(raw):
        where = f"assertions[{i}]"

        if not isinstance(item, dict):
            errs.append(f"{where}: 不是对象")
            continue

        aid = _strip_text_field(item, "id", where, errs)
        kind = _strip_text_field(item, "kind", where, errs)
        desc = _strip_text_field(item, "description", where, errs)
        params = item.get("params")
        errs.extend(_audit_item_values(item, f"{where} (id={aid or '?'})"))

        # ---- 2. 字段 ----
        raw_id = item.get("id")
        if not aid:
            if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
                errs.append(f"{where}: 缺少 id")
        elif aid in seen_ids:
            errs.append(f"{where}: id {aid!r} 重复")
        else:
            seen_ids.add(aid)

        raw_kind = item.get("kind")
        if not kind:
            if raw_kind is None or (
                isinstance(raw_kind, str) and not raw_kind.strip()
            ):
                errs.append(f"{where} (id={aid or '?'}): 缺少 kind")
            continue
        if kind not in kinds:
            errs.append(
                f"{where} (id={aid}): kind {kind!r} 未注册。"
                f"只能用: {', '.join(sorted(kinds))}"
            )
            continue
        raw_desc = item.get("description")
        if not desc:
            if raw_desc is None or (
                isinstance(raw_desc, str) and not raw_desc.strip()
            ):
                errs.append(f"{where} (id={aid}): 缺少 description")

        source_raw = item.get("source")
        if source_raw is not None and not isinstance(source_raw, str):
            errs.append(
                f"{where} (id={aid}): source 必须是字符串，"
                f"实际为 {type(source_raw).__name__}"
            )
        severity_raw = item.get("severity")
        if severity_raw is not None:
            if not isinstance(severity_raw, str):
                errs.append(
                    f"{where} (id={aid}): severity 必须是字符串，"
                    f"实际为 {type(severity_raw).__name__}"
                )
            elif not normalize_severity(severity_raw):
                errs.append(
                    f"{where} (id={aid}): severity 非法 {severity_raw!r}"
                    f"（可选: {', '.join(SEVERITIES)}）"
                )

        if params is None:
            params = {}
        if not isinstance(params, dict):
            errs.append(f"{where} (id={aid}): params 必须是对象")
            continue

        try:
            req_errs = _check_required_params(kind, params, f"{where} (id={aid})")
            type_errs = check_param_types(kind, params)
        except Exception as exc:
            # 校验器内部异常转成可回灌模型重试的错误，绝不以裸异常打穿生成重试链
            errs.append(f"{where} (id={aid}): 参数校验执行异常（{type(exc).__name__}），已按校验不通过处理")
        else:
            errs.extend(req_errs)
            errs.extend(f"{where} (id={aid}): {_utf8_safe(e)}" for e in type_errs)

        # ---- 3. 语义：被测对象必须真实存在 ----
        if kind in ("net_connectivity", "pin_floating"):
            field_name = "connections" if kind == "net_connectivity" else "expected"
            entries = params.get(field_name)
            if entries is None:
                continue
            if not isinstance(entries, list):
                errs.append(f"{where} (id={aid}): {field_name} 必须是数组")
                continue
            for j, e in enumerate(entries):
                if not isinstance(e, dict):
                    errs.append(f"{where} (id={aid}): {field_name}[{j}] 不是对象")
                    continue
                des = _safe_str(e.get("designator", "")).strip()
                pin = _safe_str(e.get("pin", "")).strip()
                if des not in designators:
                    errs.append(
                        f"{where} (id={aid}): {field_name}[{j}] 引用了网表中不存在的位号 {des!r}。"
                        f"真实位号: {', '.join(sorted(designators))}"
                    )
                    continue
                comp = nl.by_designator(des)
                if comp is not None and pin and comp.pin(pin) is None:
                    errs.append(
                        f"{where} (id={aid}): {field_name}[{j}] 引用了 {des} 不存在的引脚号 {pin!r}。"
                        f"{des} 的真实引脚号: {', '.join(sorted(comp.pins))}"
                    )

        elif kind == "same_name_pins":
            des = _safe_str(params.get("designator", "")).strip()
            if des and des not in designators:
                errs.append(
                    f"{where} (id={aid}): 引用了网表中不存在的位号 {des!r}。"
                    f"真实位号: {', '.join(sorted(designators))}"
                )
            else:
                comp = nl.by_designator(des) if des else None
                pins = params.get("pins")
                if comp is not None and isinstance(pins, list):
                    for p in pins:
                        if comp.pin(_safe_str(p)) is None:
                            errs.append(
                                f"{where} (id={aid}): {des} 不存在引脚号 {_safe_repr(p)}。"
                                f"真实引脚号: {', '.join(sorted(comp.pins))}"
                            )

        elif kind == "pcb_pad_distance":
            for key in ("from", "to"):
                spec = params.get(key)
                if not isinstance(spec, dict):
                    continue  # 结构/类型错误已由必填与类型校验报出
                des = _safe_str(spec.get("designator", "")).strip()
                if des and des not in designators:
                    errs.append(
                        f"{where} (id={aid}): params.{key} 引用了网表中不存在的位号 {des!r}。"
                        f"真实位号: {', '.join(sorted(designators))}"
                    )
                    continue
                comp = nl.by_designator(des) if des else None
                pin = _safe_str(spec.get("pin", "")).strip()
                if comp is not None and pin and comp.pin(pin) is None:
                    errs.append(
                        f"{where} (id={aid}): params.{key} 引用了 {des} 不存在的引脚号 {pin!r}。"
                        f"{des} 的真实引脚号: {', '.join(sorted(comp.pins))}"
                    )

        elif kind in ("component_value", "component_footprint", "component_lcsc"):
            des = _safe_str(params.get("designator", "")).strip()
            if des and des not in designators:
                errs.append(
                    f"{where} (id={aid}): 引用了网表中不存在的位号 {des!r}。"
                    f"真实位号: {', '.join(sorted(designators))}"
                )

        elif kind == "all_components_lcsc":
            exclude = params.get("exclude")
            if isinstance(exclude, list):
                for des in exclude:
                    if _safe_str(des) not in designators:
                        errs.append(
                            f"{where} (id={aid}): exclude 引用了不存在的位号 {_safe_repr(des)}"
                        )

        elif kind == "component_count":
            cnt = params.get("count")
            if not isinstance(cnt, int) or isinstance(cnt, bool):
                errs.append(f"{where} (id={aid}): count 必须是整数，实际 {_safe_repr(cnt)}")

    return errs


# --------------------------------------------------------------------------
# 第 5 层：通用确定性覆盖盲区审计（不硬编码具体案例，只识别通用电路与验收盲区）
# --------------------------------------------------------------------------


def _endpoint_tokens(spec: object, nl: Netlist) -> set[str]:
    """把 topology_path / topology_isolated 的 from/to 归一化为位号与网络集合。"""
    tokens: set[str] = set()
    if not isinstance(spec, dict):
        return tokens
    des = _safe_str(spec.get("designator", "") or "").strip()
    pin = _safe_str(spec.get("pin", "") or "").strip()
    net = _safe_str(spec.get("net", "") or "").strip()
    if des:
        tokens.add(f"D:{des}")
        if pin:
            tokens.add(f"P:{des}.{pin}")
            comp = nl.by_designator(des)
            if comp is not None:
                p = comp.pin(pin)
                if p is not None and p.net:
                    tokens.add(f"N:{p.net}")
    if net:
        tokens.add(f"N:{net}")
    return tokens


def audit_assertion_coverage(
    data: dict[str, Any],
    nl: Netlist,
    intent: str = "",
    engineering_evidence: str = "",
) -> list[str]:
    """基于通用硬件验收规则，静态扫描模型生成断言集的高频漏检盲区。

    注意：本函数**绝不自行注入断言**，只输出待模型对照设计意图自查的盲区提示；
    若设计意图确实未包含对应要求，模型应保持不加（严守「无意图依据不加断言」纪律）。
    """
    if not isinstance(data, dict):
        return []
    raw_assertions = data.get("assertions")
    if not isinstance(raw_assertions, list):
        return []
    items = [a for a in raw_assertions if isinstance(a, dict)]
    intent = intent if isinstance(intent, str) else ""
    engineering_evidence = engineering_evidence if isinstance(engineering_evidence, str) else ""
    kinds_present = {_safe_str(a.get("kind", "") or "").strip() for a in items}
    warnings: list[str] = []

    # 收集所有正向拓扑通路断言覆盖的器件、引脚与网络
    path_tokens: set[str] = set()
    path_des_count: dict[str, int] = {}
    any_des_count: dict[str, int] = {}

    for a in items:
        k = _safe_str(a.get("kind", "") or "").strip()
        p = a.get("params") or {}
        if not isinstance(p, dict):
            continue
        # 统计各器件被断言覆盖的次数
        if k == "net_connectivity":
            conns = p.get("connections")
            for c in conns if isinstance(conns, list) else []:
                if isinstance(c, dict) and c.get("designator"):
                    d = _safe_str(c["designator"]).strip()
                    any_des_count[d] = any_des_count.get(d, 0) + 1
        elif k in ("component_value", "component_footprint", "pcb_component_footprint", "component_lcsc"):
            d = _safe_str(p.get("designator", "") or "").strip()
            if d:
                any_des_count[d] = any_des_count.get(d, 0) + 1
        elif k == "topology_path":
            t_from = _endpoint_tokens(p.get("from"), nl)
            t_to = _endpoint_tokens(p.get("to"), nl)
            path_tokens |= t_from | t_to
            for tok in t_from | t_to:
                if tok.startswith("D:"):
                    d = tok[2:]
                    path_des_count[d] = path_des_count.get(d, 0) + 1
                    any_des_count[d] = any_des_count.get(d, 0) + 1
        elif k in ("pull_resistor_present", "voltage_divider_ratio", "decoupling_cap_present", "crystal_load_network"):
            for key in ("net", "input_net", "mid_net", "power_net"):
                if isinstance(p.get(key), str) and p[key].strip():
                    path_tokens.add(f"N:{p[key].strip()}")
            raw_nets = p.get("nets")
            if isinstance(raw_nets, list):
                for n in raw_nets:
                    if isinstance(n, str) and n.strip():
                        path_tokens.add(f"N:{n.strip()}")
            for key in ("designator", "crystal_designator", "mcu_designator"):
                d = _safe_str(p.get(key, "") or "").strip()
                if d:
                    path_tokens.add(f"D:{d}")
                    path_des_count[d] = path_des_count.get(d, 0) + 1

    # 盲区 B1：未短接 ≠ 拓扑正确（只查了 topology_isolated，却没有配对的正向 topology_path）
    for a in items:
        if a.get("kind") != "topology_isolated":
            continue
        p = a.get("params") or {}
        if not isinstance(p, dict):
            continue
        iso_tokens = _endpoint_tokens(p.get("from"), nl) | _endpoint_tokens(p.get("to"), nl)
        pin_or_net = {t for t in iso_tokens if t.startswith(("P:", "N:"))}
        if pin_or_net and not (pin_or_net & path_tokens):
            warnings.append(
                f"【未短接≠拓扑正确】断言 {_safe_str(a.get('id', '?'))} 仅用 topology_isolated 检查隔离未短接，"
                "但相关引脚/网络没有任何正向 topology_path（或上下拉/分压/晶振）通路断言；"
                "若设计意图要求经电阻/无源器件形成充放电、定时、偏置或驱动回路，请补齐对应正向通路断言。"
            )

    # 盲区 B2：同型号多颗 IC 对称性漏检（如双 555 U1/U2、双 EEPROM 等）
    ic_groups: dict[str, list[str]] = {}
    for comp in nl.components.values():
        if len(comp.pins) < 4:
            continue
        sig = (comp.supplier_part or comp.device_name or "").strip().upper()
        if not sig:
            continue
        ic_groups.setdefault(sig, []).append(comp.designator)
    for sig, group in sorted(ic_groups.items()):
        if len(group) < 2:
            continue
        group_sorted = sorted(group)
        counts = {d: path_des_count.get(d, 0) for d in group_sorted}
        hi_des = max(group_sorted, key=lambda d: counts[d])
        lo_des = min(group_sorted, key=lambda d: counts[d])
        if counts[hi_des] > 0 and counts[lo_des] == 0:
            warnings.append(
                f"【同型号对称覆盖】网表中有多颗同型号器件 {group_sorted}（{sig}），"
                f"其中 {hi_des} 已有 {counts[hi_des]} 条 topology_path 正向通路断言，但 {lo_des} 为 0 条；"
                f"请对照设计意图核查是否遗漏了 {lo_des} 的同类功能回路断言。"
            )

    # 盲区 B3：信号网络上存在电容接在多引脚 IC 脚上却没有任何电阻连接（经典 RC/定时/滤波缺电阻风险）
    if any(kw in intent for kw in ("定时", "振荡", "充放电", "RC", "滤波", "上拉", "下拉", "分压", "限流")):
        members = nl.net_members()
        power_like = {"GND", "AGND", "DGND", "PGND", "VCC", "VDD", "VBUS", "BAT", "3V3", "5V", "12V", "VIN", "VOUT"}
        for net_name, pin_list in sorted(members.items()):
            if net_name.upper() in power_like or len(pin_list) < 2:
                continue
            if f"N:{net_name}" in path_tokens:
                continue
            has_cap = False
            has_res = False
            ic_pins: list[str] = []
            for des, pnum in pin_list:
                c = nl.by_designator(des)
                if c is None:
                    continue
                up = des.upper()
                if up.startswith("C") and len(c.pins) == 2:
                    has_cap = True
                elif up.startswith("R") and len(c.pins) == 2:
                    has_res = True
                elif len(c.pins) >= 4:
                    ic_pins.append(f"{des}.{pnum}")
            if has_cap and ic_pins and not has_res:
                warnings.append(
                    f"【疑似缺电阻回路】网络 {net_name} 连接了电容与 IC 引脚（{', '.join(ic_pins)}），"
                    "但网表中该网络没有任何电阻连接，且当前断言集未对该节点建立正向通路校验；"
                    "请对照设计意图核查该节点是否需要经电阻连接至电源/定时/偏置节点（绝不因现状缺失而跳过断言）。"
                )

    # 盲区 B4：设计意图明确提到供电来源但缺少 power_net_supply_source
    if ("供电来源" in intent or "追溯到" in intent) and "power_net_supply_source" not in kinds_present:
        warnings.append(
            "【供电来源盲区】设计意图明确要求板内供电网络具有可追溯的供电来源，但未生成 `power_net_supply_source` 断言；"
            "请结合数据手册要点（IC 是否有电源输出引脚）补齐 `power_net_supply_source`。"
        )

    # 盲区 B5：跨来源封装/重叠/重新选型意图漏检
    if "BOM" in intent and "封装" in intent and "bom_footprint_match" not in kinds_present:
        warnings.append(
            "【BOM 封装一致性】设计意图明确要求 BOM 封装与网表一致，但未生成 `bom_footprint_match` 断言。"
        )
    if engineering_evidence and "component_footprint" in kinds_present and "pcb_component_footprint" not in kinds_present:
        warnings.append(
            "【板上实际封装】已提供 PCB 工程摘要且意图规定了器件封装，但仅检查了网表库属性 `component_footprint`，"
            "未检查 PCB 板上实际封装 `pcb_component_footprint`。"
        )
    if "重叠" in intent and "sch_component_no_overlap" not in kinds_present:
        warnings.append(
            "【原理图重叠】设计意图明确要求原理图器件不得重叠，但未生成 `sch_component_no_overlap` 断言。"
        )
    if "重新选型" in intent and not ({"lcsc_reselection", "runtime_lcsc_reselection"} & kinds_present):
        warnings.append(
            "【换值/换封装重新选型】设计意图明确要求换值或换封装后必须重新选型，但未生成 `lcsc_reselection` 断言。"
        )

    # 盲区 B6：Type-C CC1/CC2 独立下拉防短接盲区
    low_intent = intent.lower()
    if any(k in low_intent for k in ("type-c", "usb-c", "cc1", "cc2")):
        if not ({"usb_cc_and_vbus_protection", "pull_resistor_present", "topology_path", "net_connectivity"} & kinds_present):
            warnings.append(
                "【Type-C CC 独立下拉盲区】设计意图涉及 Type-C / CC1 / CC2，建议用 `usb_cc_and_vbus_protection`"
                "（或分别校验 CC1/CC2 独立下拉电阻）防止 CC1/CC2 短接共用单颗 5.1kΩ 电阻。"
            )

    # 盲区 B7：多层高速与过孔 ID 可用性盲区（4.5 过孔明细已提供时提醒利用 via_ids）
    has_via_table = "### 4.5 过孔明细" in (engineering_evidence or "")
    if has_via_table and any(k in intent for k in ("残桩", "stub", "回流过孔")):
        if "残桩" in intent or "stub" in low_intent:
            if "pcb_via_stub_max" not in kinds_present:
                warnings.append(
                    "【高速过孔残桩盲区】工程摘要 4.5 已提供精确 `via_id` 与钻孔跨层，且意图要求核对过孔残桩，"
                    "请直接引用摘要中的真实 `via_id` 生成 `pcb_via_stub_max`，不要降级为 `manual_confirm`。"
                )
        if "回流过孔" in intent and "pcb_return_via_proximity" not in kinds_present:
            warnings.append(
                "【回流过孔盲区】工程摘要 4.5 已提供精确 `via_id` 列表，且意图要求换层就近回流过孔，"
                "请直接引用换层信号过孔 `via_id` 生成 `pcb_return_via_proximity`，不要降级为 `manual_confirm`。"
            )

    # 盲区 B8：全网表孤立单引脚命名网络提醒（标号拼写错误高危）
    orphan_nets = [
        net for net, pins in nl.net_members().items()
        if len(pins) == 1 and not net.upper().startswith(("NC", "TP", "TEST", "DNP"))
    ]
    if orphan_nets and "net_single_pin_orphan_check" not in kinds_present:
        warnings.append(
            f"【疑似孤立单引脚网络】网表存在 {len(orphan_nets)} 个仅连 1 个引脚的命名网络（如 {orphan_nets[:3]}），"
            "若非故意悬空测试点，极可能是标号拼写断连；建议核查是否需要补充 `net_single_pin_orphan_check`。"
        )

    # 盲区 B9：专用总线/复位/功率级/安规意图匹配提醒
    domain_checks = (
        (("i2c", "sda", "scl"), {"i2c_pullup_bus_integrity", "pull_resistor_present", "i2c_address_unique"}, "I2C 总线（建议 `i2c_pullup_bus_integrity` / `i2c_address_unique`）"),
        (("can_h", "rs485", "rs-485", "120ω", "120Ω"), {"can_rs485_termination_present"}, "CAN/RS-485 终端匹配（建议 `can_rs485_termination_present`）"),
        (("nrst", "复位", "boot0"), {"reset_rc_and_boot_strap"}, "MCU 复位与启动配置（建议 `reset_rc_and_boot_strap`）"),
        (("swdio", "swclk", "jtag", "烧录口"), {"debug_swd_jtag_header_present"}, "烧录调试接口（建议 `debug_swd_jtag_header_present`）"),
        (("禁布区", "keepout"), {"pcb_keepout_zone_clear"}, "禁布区 Keepout（建议 `pcb_keepout_zone_clear`）"),
        (("3w", "串扰"), {"pcb_parallel_crosstalk_3w", "pcb_track_pair_clearance"}, "平行串扰 3W（建议 `pcb_parallel_crosstalk_3w`）"),
        (("高压", "爬电"), {"pcb_creepage_hv_clearance"}, "高压安规净距（建议 `pcb_creepage_hv_clearance`）"),
    )
    for kws, expected_kinds, label in domain_checks:
        if any(kw in low_intent or kw in intent for kw in kws) and not (expected_kinds & kinds_present):
            warnings.append(f"【专项覆盖提醒】设计意图明确涉及 {label}，但当前断言集未覆盖该类检查。")

    # 盲区 B10：已提供 PCB 摘要时的基础物理层同步检查
    if engineering_evidence and "pcb" in engineering_evidence.lower():
        if any(k in intent for k in ("线宽", "最小线宽", "TRACK")) and "pcb_track_width" not in kinds_present:
            warnings.append("【线宽规则盲区】意图涉及走线最小线宽且已提供 PCB 摘要，但未生成 `pcb_track_width`。")

    return warnings


# 运行时因缺少可选导出文件（而非断言参数写错）导致的 ERROR 关键词，干跑校验中豁免
_MISSING_FILE_ERROR_HINTS = (
    "BOM 文件不存在",
    "坐标文件不存在",
    "Gerber",
    "未导出",
    "网表不可用",
)


def _dry_run_definition_errors(data: dict[str, Any], case_dir: str | None) -> list[str]:
    """在临时文件上用引擎干跑，仅拦截因参数/定义错误触发 Verdict.ERROR 的断言。

    严格纪律：绝不读取 PASS/FAIL/UNVERIFIABLE 结论，绝不修改源案例目录。
    """
    if not case_dir or not os.path.isdir(case_dir):
        return []
    import tempfile
    from ..assertion import Verdict
    from ..engine import run_case

    errs: list[str] = []
    tmp_path = ""
    try:
        # 绝不向 case_dir 写入任何临时文件；将 probe["project"] 里的相对路径解析为基于 case_dir 的绝对路径
        probe = dict(data)
        raw_proj = probe.get("project")
        if isinstance(raw_proj, dict):
            resolved_proj: dict[str, Any] = {}
            abs_case = os.path.abspath(case_dir)
            for pk, pv in raw_proj.items():
                if isinstance(pv, str) and pv.strip() and not os.path.isabs(pv):
                    match_path = (
                        os.path.isdir
                        if pk == "export_dir"
                        else (os.path.isfile if pk in ("netlist", "pcb") else os.path.exists)
                    )
                    cand = os.path.join(abs_case, pv)
                    if match_path(cand):
                        resolved_proj[pk] = os.path.abspath(cand)
                    else:
                        # 尝试相对仓库根（形如 cases/breath-led/export/...）
                        cur = abs_case
                        found = ""
                        for _ in range(5):
                            c2 = os.path.join(cur, pv)
                            if match_path(c2):
                                found = os.path.abspath(c2)
                                break
                            parent = os.path.dirname(cur)
                            if parent == cur:
                                break
                            cur = parent
                        resolved_proj[pk] = found or pv
                else:
                    resolved_proj[pk] = pv
            probe["project"] = resolved_proj
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            tmp_path = tf.name
            json.dump(probe, tf, ensure_ascii=False, allow_nan=False)
        report = run_case(case_dir, tmp_path)
        for r in report.results:
            if r.verdict != Verdict.ERROR:
                continue
            note = r.note or ""
            if any(h in note for h in _MISSING_FILE_ERROR_HINTS):
                continue
            errs.append(f"id={r.assertion_id} (kind={r.kind}) 引擎干跑报 ERROR：{note}")
    except Exception:
        return []
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return errs


# --------------------------------------------------------------------------
# 生成主流程
# --------------------------------------------------------------------------


def generate_assertions(
    intent: str,
    nl: Netlist,
    *,
    case_name: str = "generated",
    case_dir: str | None = None,
    project: dict[str, str] | None = None,
    engineering_evidence: str = "",
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    max_retries: int = 3,
    temperature: float = 0.0,
    max_tokens: int = 16384,
    timeout: float = 120.0,
    critique: bool = False,
    log=print,
) -> GenerationResult:
    """把设计意图转成断言集。

    intent:  自然语言描述的设计意图
    nl:      真实网表，提供给模型作为唯一事实来源
    project: 写入断言集的工程元信息（netlist / export_dir 等）。
             缺省时生成的断言集不含 project 段，`assertboard run` 将无法
             定位网表——因此调用方应尽量传入。
    engineering_evidence: 可选的 PCB 与导出文件事实摘要，不含已有验收结论。
    """
    if not isinstance(intent, str) or not intent.strip():
        raise GenerationError("设计意图为空")
    _check_utf8_text(intent, "设计意图")
    if (
        isinstance(max_retries, bool)
        or not isinstance(max_retries, int)
        or max_retries < 1
        or max_retries.bit_length() > 31
    ):
        raise GenerationError(f"max_retries 必须是正整数且不超过 2^31-1，实际 {_safe_repr(max_retries)}")
    if (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or max_tokens < 1
        or max_tokens.bit_length() > 31
    ):
        raise GenerationError(f"max_tokens 必须是正整数且不超过 2^31-1，实际 {_safe_repr(max_tokens)}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not _is_finite_number(timeout)
        or timeout <= 0
    ):
        raise GenerationError(f"timeout 必须是有限正数，实际 {_safe_repr(timeout)}")
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, (int, float))
        or not _is_finite_number(temperature)
        or temperature < 0
    ):
        raise GenerationError(f"temperature 必须是有限非负数，实际 {_safe_repr(temperature)}")
    if not isinstance(case_name, str) or not case_name.strip():
        raise GenerationError(f"case_name 必须是非空字符串，实际为 {type(case_name).__name__}")
    _check_utf8_text(case_name, "case_name")
    if case_dir is not None:
        if not isinstance(case_dir, (str, os.PathLike)):
            raise GenerationError(f"case_dir 必须是非空路径或 None，实际为 {type(case_dir).__name__}")
        try:
            case_dir_raw = os.fspath(case_dir)
        except (TypeError, ValueError) as exc:
            raise GenerationError(f"case_dir 路径对象无效: {_safe_str(exc)}") from exc
        if not isinstance(case_dir_raw, str) or not case_dir_raw.strip():
            raise GenerationError(f"case_dir 必须是非空文本路径或 None，实际为 {type(case_dir_raw).__name__}")
        case_dir = case_dir_raw
    if not isinstance(engineering_evidence, str):
        raise GenerationError(f"engineering_evidence 必须是字符串，实际为 {type(engineering_evidence).__name__}")
    _check_utf8_text(engineering_evidence, "engineering_evidence")
    if project is not None:
        if not isinstance(project, dict):
            raise GenerationError(f"project 必须是对象或 None，实际为 {type(project).__name__}")
        if any(not isinstance(k, str) for k in project):
            raise GenerationError("project 的键必须是字符串")
        try:
            json.dumps(project, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise GenerationError(f"project 含不可 JSON 序列化或非法编码的值: {_safe_str(exc)}") from exc
    if not isinstance(critique, bool):
        raise GenerationError(f"critique 必须是布尔值，实际为 {type(critique).__name__}")
    if not callable(log):
        raise GenerationError(f"log 必须可调用，实际为 {type(log).__name__}")

    system = build_system_prompt()
    summary = engineering_evidence or netlist_summary(nl)
    rec_hint = format_recommended_kinds_hint(intent, engineering_evidence)
    guidance = "请据此生成断言集 JSON。"
    if engineering_evidence:
        guidance += (
            "请分别考虑原理图电气意图、PCB 实现和生产文件。"
            "如果需求规定某器件封装，分别检查器件属性与板上实际封装。"
            "如果意图要求物理连通，分别检查网表与 PCB 焊盘网络一致以及必连网络的铜连通。"
            "当工程摘要明确支持 use_project_rules=true，且意图要求线宽符合 PCB 已配置的规则时，"
            "用 pcb_track_width 的 use_project_rules=true，由引擎核对工程默认下限，避免猜测或复制源数值。"
            "当工程摘要 4.5 已给出精确过孔 via_id 时，直接引用这些 via_id 编写 pcb_via_stub_max / pcb_return_via_proximity，不要降级为 manual_confirm。"
            "如果摘要说明本工程未导出 BOM/坐标/Gerber 文件，对未导出文件的核对可改用 manual_confirm 注明待导出后复核。"
            "如果要求有效 Gerber ZIP，应校验 ZIP 魔数等格式条件。"
            "尺寸、线宽实测值等工程观察是证据；期望值必须来自设计意图、数据手册或工程声明的规则。"
            "不要将观察值直接写成期望值。"
        )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": (
                f"案例名：{case_name}\n\n"
                f"## 设计意图\n\n{intent}\n\n"
                f"{summary}\n\n"
                + (f"{rec_hint}\n\n" if rec_hint else "")
                + f"{guidance}"
            ),
        },
    ]

    attempts: list[Attempt] = []
    last_errors: list[str] = []

    for idx in range(1, max_retries + 1):
        attempt = Attempt(index=idx)
        attempts.append(attempt)

        log(f"[生成] 第 {idx}/{max_retries} 次调用模型…")
        try:
            res: ChatResult = chat(
                messages,
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        except LLMError as exc:
            # 网络/鉴权类错误重试无意义，直接上抛
            detail = _safe_str(exc)
            attempt.errors = [f"模型调用失败: {detail}"]
            raise GenerationError(detail) from exc

        attempt.chat = res.to_dict()
        log(
            f"[生成] 模型 {res.provider}/{res.model} 响应 {res.elapsed_ms}ms"
            + (f"，tokens {res.usage.get('total_tokens')}" if res.usage else "")
        )

        try:
            data = extract_json(res.content)
        except GenerationError as exc:
            attempt.errors = [str(exc)]
            last_errors = attempt.errors
            messages.append({"role": "assistant", "content": _utf8_safe(res.content) if isinstance(res.content, str) else ""})
            messages.append(
                {
                    "role": "user",
                    "content": "输出格式错误：必须是单个 JSON 对象，不要解释文字。请重新输出。",
                }
            )
            log("[生成] JSON 提取失败，重试")
            continue

        errors = validate_assertions(data, nl)
        if errors:
            attempt.errors = errors
            last_errors = errors
            log(f"[生成] 校验未通过，{len(errors)} 个问题：")
            for e in errors[:10]:
                log(f"        - {e}")
            messages.append({"role": "assistant", "content": _utf8_safe(res.content)})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "断言集校验未通过，请修正后重新输出完整 JSON。问题清单：\n"
                        + "\n".join(f"- {e}" for e in errors[:20])
                        + "\n\n注意：只能引用网表摘要中真实存在的位号与引脚号；"
                        "kind 只能用已列出的类型。"
                    ),
                }
            )
            continue

        # ---- 4. 加载为引擎使用的断言对象 + 零 ERROR 干跑校验 ----
        _normalize_generated_fields(data)
        from ..assertion import Assertion

        dry_errors: list[str] = []
        try:
            assertions = [Assertion.from_dict(a) for a in data["assertions"]]
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            assertions = []
            dry_errors.append(f"断言对象加载失败：{type(exc).__name__}: {_safe_str(exc)}")
        for a in assertions:
            if not a.id or not a.kind:
                dry_errors.append(f"断言加载后字段缺失: {a}")
        if not dry_errors and case_dir:
            probe_doc = dict(data)
            probe_doc.setdefault("case", case_name)
            if project:
                probe_doc["project"] = dict(project)
            try:
                dry_errors.extend(_dry_run_definition_errors(probe_doc, case_dir))
            except Exception as exc:
                dry_errors.append(f"干跑校验执行异常（{type(exc).__name__}），请检查参数与工程配置后重试")
        if dry_errors:
            attempt.errors = dry_errors
            last_errors = dry_errors
            log(f"[生成] 干跑校验未通过（{len(dry_errors)} 项 ERROR）：{dry_errors[0]}")
            messages.append({"role": "assistant", "content": _utf8_safe(res.content)})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "以下断言在引擎干跑时返回求值错误（ERROR），请修正参数后重新输出完整 JSON：\n"
                        + "\n".join(f"- {e}" for e in dry_errors[:15])
                    ),
                }
            )
            continue

        attempt.accepted = True
        data.setdefault("case", case_name)
        if project:
            # 模型不负责工程路径，由调用方注入，保证断言集自包含可复跑
            data["project"] = dict(project)
        log(f"[生成] 校验通过，共 {len(assertions)} 条断言（第 {idx} 次尝试）")

        audit_notes = audit_assertion_coverage(data, nl, intent=intent, engineering_evidence=engineering_evidence)
        critique_applied = False
        if critique and audit_notes:
            log(f"[自审] 发现 {len(audit_notes)} 项疑似覆盖盲区，触发一轮盲区复核：")
            for w in audit_notes:
                log(f"        ! {w}")
            messages.append({"role": "assistant", "content": _utf8_safe(res.content)})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "你的初版断言集已通过格式与语义校验，但静态覆盖审计发现了以下疑似盲区：\n"
                        + "\n".join(f"- {w}" for w in audit_notes)
                        + "\n\n请逐条对照【设计意图】审视：\n"
                        "1. 若设计意图（或数据手册要点）确实包含该要求，请保留现有全部有效断言并补齐缺失断言（不要删除原有有效断言，id 保持唯一）；\n"
                        "2. 若设计意图未要求某项，则不要凭空编造。\n"
                        "请输出修订后的完整单个 JSON 对象。"
                    ),
                }
            )
            c_attempt = Attempt(index=len(attempts) + 1)
            attempts.append(c_attempt)
            try:
                c_res: ChatResult = chat(
                    messages,
                    provider=provider,
                    model=model,
                    base_url=base_url,
                    api_key=api_key,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                )
                c_attempt.chat = c_res.to_dict()
                c_data = extract_json(c_res.content)
                c_errs = validate_assertions(c_data, nl)
                if not c_errs:
                    _normalize_generated_fields(c_data)
                    c_assertions = [Assertion.from_dict(a) for a in c_data["assertions"]]
                    c_probe = dict(c_data)
                    c_probe.setdefault("case", case_name)
                    if project:
                        c_probe["project"] = dict(project)
                    c_dry = _dry_run_definition_errors(c_probe, case_dir) if case_dir else []
                    if c_assertions and all(a.id and a.kind for a in c_assertions) and not c_dry:
                        c_attempt.accepted = True
                        attempt.accepted = False
                        c_data.setdefault("case", case_name)
                        if project:
                            c_data["project"] = dict(project)
                        data = c_data
                        critique_applied = True
                        audit_notes = audit_assertion_coverage(
                            data, nl, intent=intent, engineering_evidence=engineering_evidence
                        )
                        log(f"[自审] 修订版校验通过，共 {len(c_assertions)} 条断言（剩余提示 {len(audit_notes)} 条）")
                    else:
                        c_attempt.errors = c_dry or ["修订版断言加载后字段缺失，保留初版"]
                        log(f"[自审] 修订版干跑存在 ERROR（{len(c_attempt.errors)} 项），安全回退保留初版")
                else:
                    c_attempt.errors = c_errs
                    log(f"[自审] 修订版未通过校验（{len(c_errs)} 个问题），安全回退保留初版")
            except Exception as exc:
                # 自审修订轮任何非系统异常（含 from_dict/审计器异常）都安全回退保留初版，绝不拖垮已通过结果
                c_attempt.errors = [f"自审轮失败，保留初版: {_safe_str(exc)}"]
                log(f"[自审] 修订轮异常（{_safe_str(exc)}），安全回退保留初版")

        return GenerationResult(
            assertions=data,
            attempts=attempts,
            intent=intent,
            system_prompt_sha256=hashlib.sha256(system.encode("utf-8")).hexdigest(),
            engineering_evidence_sha256=hashlib.sha256(engineering_evidence.encode("utf-8")).hexdigest()
            if engineering_evidence else "",
            coverage_audit=audit_notes,
            critique_applied=critique_applied,
        )

    raise GenerationError(
        f"连续 {max_retries} 次生成均未通过校验。最后一轮问题：\n"
        + "\n".join(f"- {e}" for e in last_errors[:20])
    )
