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
import os
import re
from dataclasses import dataclass, field
from typing import Any

from ..evaluators import available_kinds
from ..evidence import Netlist
from .prompt import build_system_prompt, check_param_types, netlist_summary
from .provider import ChatResult, LLMError, chat


class GenerationError(RuntimeError):
    """断言生成失败。"""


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
            "errors": self.errors,
            "chat": self.chat,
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
        return {
            "intent": self.intent,
            "system_prompt_sha256": self.system_prompt_sha256,
            "engineering_evidence_sha256": self.engineering_evidence_sha256,
            "accepted_on_attempt": acc.index if acc else None,
            "total_attempts": len(self.attempts),
            "critique_applied": self.critique_applied,
            "coverage_audit": list(self.coverage_audit),
            "model": acc.chat if acc else {},
            "attempts": [a.to_dict() for a in self.attempts],
            "assertion_count": len(self.assertions.get("assertions") or []),
        }


# --------------------------------------------------------------------------
# JSON 提取
# --------------------------------------------------------------------------

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象。

    容忍三种常见情况：纯 JSON、markdown 代码块包裹、JSON 前后有说明文字。
    不容忍：多个 JSON 对象并列（无法判断该用哪个）。
    """
    candidates: list[str] = []

    for m in _FENCE.finditer(text):
        candidates.append(m.group(1).strip())
    if not candidates:
        candidates.append(text.strip())

    for cand in candidates:
        # 截取第一个 { 到最后一个 } 之间的内容
        start = cand.find("{")
        end = cand.rfind("}")
        if start == -1 or end == -1 or end <= start:
            continue
        blob = cand[start : end + 1]
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data

    raise GenerationError(
        "模型输出中找不到合法 JSON 对象。前 400 字符：\n" + text[:400]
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
        if key not in params:
            errs.append(f"{where}: 缺少必填参数 {key!r}（kind={kind}）")
    return errs


def validate_assertions(data: dict[str, Any], nl: Netlist) -> list[str]:
    """四层校验中的前三层。返回错误列表，空列表表示通过。"""
    errs: list[str] = []

    # ---- 1. 结构 ----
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

        aid = str(item.get("id", "")).strip()
        kind = str(item.get("kind", "")).strip()
        desc = str(item.get("description", "")).strip()
        params = item.get("params")

        # ---- 2. 字段 ----
        if not aid:
            errs.append(f"{where}: 缺少 id")
        elif aid in seen_ids:
            errs.append(f"{where}: id {aid!r} 重复")
        else:
            seen_ids.add(aid)

        if not kind:
            errs.append(f"{where} (id={aid or '?'}): 缺少 kind")
            continue
        if kind not in kinds:
            errs.append(
                f"{where} (id={aid}): kind {kind!r} 未注册。"
                f"只能用: {', '.join(sorted(kinds))}"
            )
            continue
        if not desc:
            errs.append(f"{where} (id={aid}): 缺少 description")

        if params is None:
            params = {}
        if not isinstance(params, dict):
            errs.append(f"{where} (id={aid}): params 必须是对象")
            continue

        errs.extend(_check_required_params(kind, params, f"{where} (id={aid})"))
        errs.extend(
            f"{where} (id={aid}): {e}"
            for e in check_param_types(kind, params)
        )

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
                des = str(e.get("designator", "")).strip()
                pin = str(e.get("pin", "")).strip()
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
            des = str(params.get("designator", "")).strip()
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
                        if comp.pin(str(p)) is None:
                            errs.append(
                                f"{where} (id={aid}): {des} 不存在引脚号 {p!r}。"
                                f"真实引脚号: {', '.join(sorted(comp.pins))}"
                            )

        elif kind == "pcb_pad_distance":
            for key in ("from", "to"):
                spec = params.get(key)
                if not isinstance(spec, dict):
                    continue  # 结构/类型错误已由必填与类型校验报出
                des = str(spec.get("designator", "")).strip()
                if des and des not in designators:
                    errs.append(
                        f"{where} (id={aid}): params.{key} 引用了网表中不存在的位号 {des!r}。"
                        f"真实位号: {', '.join(sorted(designators))}"
                    )
                    continue
                comp = nl.by_designator(des) if des else None
                pin = str(spec.get("pin", "")).strip()
                if comp is not None and pin and comp.pin(pin) is None:
                    errs.append(
                        f"{where} (id={aid}): params.{key} 引用了 {des} 不存在的引脚号 {pin!r}。"
                        f"{des} 的真实引脚号: {', '.join(sorted(comp.pins))}"
                    )

        elif kind in ("component_value", "component_footprint", "component_lcsc"):
            des = str(params.get("designator", "")).strip()
            if des and des not in designators:
                errs.append(
                    f"{where} (id={aid}): 引用了网表中不存在的位号 {des!r}。"
                    f"真实位号: {', '.join(sorted(designators))}"
                )

        elif kind == "all_components_lcsc":
            exclude = params.get("exclude")
            if isinstance(exclude, list):
                for des in exclude:
                    if str(des) not in designators:
                        errs.append(
                            f"{where} (id={aid}): exclude 引用了不存在的位号 {des!r}"
                        )

        elif kind == "component_count":
            cnt = params.get("count")
            if not isinstance(cnt, int) or isinstance(cnt, bool):
                errs.append(f"{where} (id={aid}): count 必须是整数，实际 {cnt!r}")

    return errs


# --------------------------------------------------------------------------
# 第 5 层：通用确定性覆盖盲区审计（不硬编码具体案例，只识别通用电路与验收盲区）
# --------------------------------------------------------------------------


def _endpoint_tokens(spec: object, nl: Netlist) -> set[str]:
    """把 topology_path / topology_isolated 的 from/to 归一化为位号与网络集合。"""
    tokens: set[str] = set()
    if not isinstance(spec, dict):
        return tokens
    des = str(spec.get("designator", "") or "").strip()
    pin = str(spec.get("pin", "") or "").strip()
    net = str(spec.get("net", "") or "").strip()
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
    items = [a for a in (data.get("assertions") or []) if isinstance(a, dict)]
    kinds_present = {str(a.get("kind", "")).strip() for a in items}
    warnings: list[str] = []

    # 收集所有正向拓扑通路断言覆盖的器件、引脚与网络
    path_tokens: set[str] = set()
    path_des_count: dict[str, int] = {}
    any_des_count: dict[str, int] = {}

    for a in items:
        k = str(a.get("kind", "")).strip()
        p = a.get("params") or {}
        if not isinstance(p, dict):
            continue
        # 统计各器件被断言覆盖的次数
        if k == "net_connectivity":
            for c in p.get("connections") or []:
                if isinstance(c, dict) and c.get("designator"):
                    d = str(c["designator"]).strip()
                    any_des_count[d] = any_des_count.get(d, 0) + 1
        elif k in ("component_value", "component_footprint", "pcb_component_footprint", "component_lcsc"):
            d = str(p.get("designator", "") or "").strip()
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
            for n in p.get("nets") or []:
                if isinstance(n, str) and n.strip():
                    path_tokens.add(f"N:{n.strip()}")
            for key in ("designator", "crystal_designator", "mcu_designator"):
                d = str(p.get(key, "") or "").strip()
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
                f"【未短接≠拓扑正确】断言 {a.get('id', '?')} 仅用 topology_isolated 检查隔离未短接，"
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

    return warnings


# --------------------------------------------------------------------------
# 生成主流程
# --------------------------------------------------------------------------


def generate_assertions(
    intent: str,
    nl: Netlist,
    *,
    case_name: str = "generated",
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
    if not intent.strip():
        raise GenerationError("设计意图为空")

    system = build_system_prompt()
    summary = engineering_evidence or netlist_summary(nl)
    guidance = "请据此生成断言集 JSON。"
    if engineering_evidence:
        guidance += (
            "请分别考虑原理图电气意图、PCB 实现和生产文件。"
            "如果需求规定某器件封装，分别检查器件属性与板上实际封装。"
            "如果意图要求物理连通，分别检查网表与 PCB 焊盘网络一致以及必连网络的铜连通。"
            "当工程摘要明确支持 use_project_rules=true，且意图要求线宽符合 PCB 已配置的规则时，"
            "用 pcb_track_width 的 use_project_rules=true，由引擎核对工程默认下限，避免猜测或复制源数值。"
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
                f"{guidance}"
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
            attempt.errors = [f"模型调用失败: {exc}"]
            raise GenerationError(str(exc)) from exc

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
            messages.append({"role": "assistant", "content": res.content})
            messages.append(
                {
                    "role": "user",
                    "content": "输出格式错误：必须是单个 JSON 对象，不要解释文字。请重新输出。",
                }
            )
            log(f"[生成] JSON 提取失败，重试")
            continue

        errors = validate_assertions(data, nl)
        if errors:
            attempt.errors = errors
            last_errors = errors
            log(f"[生成] 校验未通过，{len(errors)} 个问题：")
            for e in errors[:10]:
                log(f"        - {e}")
            messages.append({"role": "assistant", "content": res.content})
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

        # ---- 4. 加载为引擎使用的断言对象 ----
        from ..assertion import Assertion

        dry_errors: list[str] = []
        assertions = [Assertion.from_dict(a) for a in data["assertions"]]
        for a in assertions:
            if not a.id or not a.kind:
                dry_errors.append(f"断言加载后字段缺失: {a}")
        if dry_errors:
            attempt.errors = dry_errors
            last_errors = dry_errors
            log(f"[生成] 干跑失败：{dry_errors[0]}")
            messages.append({"role": "assistant", "content": res.content})
            messages.append(
                {"role": "user", "content": "断言加载失败，请重新输出。"}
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
            messages.append({"role": "assistant", "content": res.content})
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
                    c_assertions = [Assertion.from_dict(a) for a in c_data["assertions"]]
                    if c_assertions and all(a.id and a.kind for a in c_assertions):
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
                        c_attempt.errors = ["修订版断言加载后字段缺失，保留初版"]
                else:
                    c_attempt.errors = c_errs
                    log(f"[自审] 修订版未通过校验（{len(c_errs)} 个问题），安全回退保留初版")
            except (GenerationError, LLMError) as exc:
                c_attempt.errors = [f"自审轮失败，保留初版: {exc}"]
                log(f"[自审] 修订轮异常（{exc}），安全回退保留初版")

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
