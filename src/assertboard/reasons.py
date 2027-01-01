"""UNVERIFIABLE 的结构化原因码、补齐建议与可判定率。

引擎对无法机械判定的断言返回 UNVERIFIABLE，但自由文本 note 不利于统计与
批量处理。本模块把原因归入稳定的原因码，并给出可执行的补齐建议；
同时计算报告的可判定率 ``(PASS + FAIL) / total``。
"""

from __future__ import annotations

from typing import Any, Iterable


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text

REASON_LABELS = {
    "EVIDENCE_MISSING": "证据缺失/不可取证",
    "GEOMETRY_INCOMPLETE": "几何数据不完整",
    "TOPOLOGY_UNDECIDABLE": "拓扑无法判定",
    "MANUAL_JUDGMENT": "需人工实测/工程判断",
    "RULE_NOT_APPLICABLE": "对象不适用",
    "MODEL_DISAGREEMENT": "多模型分歧",
    "OTHER": "其他",
}

REASON_HINTS = {
    "EVIDENCE_MISSING": "补齐缺失的导出文件、运行时证据或系统库属性后重新运行断言",
    "GEOMETRY_INCOMPLETE": "检查封装/板框/铺铜几何记录，或在 EDA 中人工复核该区域",
    "TOPOLOGY_UNDECIDABLE": "改用 net_connectivity / same_name_pins 判定引脚归属，或人工确认器件内部通路",
    "MANUAL_JUDGMENT": "按断言说明完成实测或工程核算后人工确认",
    "RULE_NOT_APPLICABLE": "确认断言是否适用于当前板型，必要时调整参数或移除",
    "MODEL_DISAGREEMENT": "由人工复核分歧项并给定结论",
    "OTHER": "人工复核该断言",
}


def _unresolved_snapshot_device(kind: str, text: str) -> bool:
    return kind in ("lcsc_supply_status", "component_derating", "thermal_margin") and any(
        marker in text for marker in (
            "网表里没有位号", "无法唯一定位器件", "尚未完成编号", "缺位号器件",
        )
    )


def _snapshot_hint(kind: str, text: str) -> str:
    """只匹配取证缺口明细，不能将汇总中的「快照未覆盖 0」当成缺料。"""
    if kind == "spice_operating_point":
        if "缺少 SPICE 工作点快照" in text:
            return "从仿真器导出 .op 工作点结果，按断言的 snapshot 路径归档后复验"
        if "SPICE 工作点快照" in text and "格式无效" in text:
            return "核对 JSON 或 ngspice 单次工作点表中的重复信号和非有限值，用 assertboard spice <文件> 验证后复验"
        hints = []
        if "结果中无此节点" in text:
            hints.append("核对节点名称，补导同一工作点的 Node Voltage 表或 JSON nodes 电压值")
        if "结果中无此支路" in text:
            hints.append("核对电压源编号与 #branch 后缀，补导同一工作点的 Source Current 表或 JSON currents 带符号电流值")
        return "；".join(hints)
    if kind not in ("lcsc_supply_status", "component_derating", "thermal_margin"):
        return ""
    hints = []
    if "无法确认器件型号" in text:
        hints.append("按立创编号核对网表 Manufacturer Part 与快照 mpn，确认型号一致后重新取证")
    if kind == "lcsc_supply_status":
        if "供应记录格式无效:" in text:
            hints.append("按立创编号核对供应快照中标明的错误字段，重新采集该型号后复验")
        if "快照未覆盖:" in text or "缺少离线供应快照" in text:
            hints.append("按网表立创编号补采缺少的供应记录并归档到指定快照")
        if "缺单价编号:" in text:
            hints.append("为缺价编号补齐 unit_price 或完整的 price_tiers，核对起订量后重算预算")
        if "未声明预算币种" in text or "阶梯价币种与快照不一致" in text:
            hints.append("核对供应快照 currency 与各型号和阶梯价币种，使用同一币种的报价复验")
    return "；".join(hints)


def classify_unverifiable(kind: str, note: str = "", evidence: str = "") -> str:
    """把 UNVERIFIABLE 的自由文本归入稳定原因码。"""
    k = _safe_text(kind).strip()
    text = f"{_safe_text(note)} {_safe_text(evidence)}"
    low = text.lower()

    if "分歧" in text or "disagree" in low:
        return "MODEL_DISAGREEMENT"
    if _unresolved_snapshot_device(k, text) or _snapshot_hint(k, text):
        return "EVIDENCE_MISSING"
    if k in ("component_derating", "thermal_margin") and "网表封装核对未通过" in text:
        return "EVIDENCE_MISSING"
    # 几何线索要先于泛化的「缺失/不可用」判断：例如「铺铜几何数据缺失」
    # 的根因是几何证据不完整，而不是普通导出文件缺失。
    if any(w in text for w in ("铺铜", "铜皮", "几何", "零尺寸", "孔径/坐标未知", "层信息未知")):
        return "GEOMETRY_INCOMPLETE"
    if (
        "两侧均无" in text
        or "未能比对" in text
        or "没有库存" in text
        or "无任何可取证的" in text
        or "不可用" in text
        or "缺失" in text
        or "未归档" in text
        or "缺少" in text
    ):
        return "EVIDENCE_MISSING"
    if any(w in text for w in ("通路无法判定", "多引脚器件", "拓扑无法", "内部导通关系")):
        return "TOPOLOGY_UNDECIDABLE"
    if any(w in text for w in ("没有匹配", "仅提取到", "没有适用", "不适用")):
        return "RULE_NOT_APPLICABLE"
    if k == "manual_confirm" or any(w in text for w in ("人工", "实测", "SPICE", "无客观判据", "取决于", "需确认")):
        return "MANUAL_JUDGMENT"
    return "OTHER"


def extract_remediation(note: str, code: str) -> str:
    """从 note 中抽取「建议验证方法：」后的内容；没有则按原因码给默认建议。"""
    text = _safe_text(note).strip()
    for marker in ("建议验证方法：", "建议验证方法:"):
        if marker in text:
            tail = text.split(marker, 1)[1].strip()
            if tail:
                return tail
    return REASON_HINTS.get(_safe_text(code), REASON_HINTS["OTHER"])


def annotation_for(kind: str, note: str = "", evidence: str = "") -> tuple[str, str]:
    """返回 (原因码, 补齐建议)。"""
    code = classify_unverifiable(kind, note, evidence)
    if code == "EVIDENCE_MISSING":
        hint = _snapshot_hint(_safe_text(kind).strip(), f"{_safe_text(note)} {_safe_text(evidence)}")
        if hint:
            return code, hint
    if code == "EVIDENCE_MISSING" and "网表封装核对未通过" in _safe_text(note):
        return code, "核对网表的供应商封装、实际封装名和手册 package，确认对应封装的额定值与热参数后复验"
    if code == "EVIDENCE_MISSING" and _unresolved_snapshot_device(
        _safe_text(kind).strip(), f"{_safe_text(note)} {_safe_text(evidence)}"
    ):
        return code, "核对断言与原理图中的位号，确认每个位号只对应一个器件，重新导出网表后复验"
    return code, extract_remediation(note, code)


def decidability_summary(results: Iterable[Any]) -> dict[str, Any]:
    """统计可判定率与 UNVERIFIABLE 原因分布。

    ``results`` 可以是 Result 对象或报告 JSON 里的 result dict。
    """
    if results is None:
        items: list[Any] = []
    elif isinstance(results, dict) and isinstance(results.get("results"), list):
        items = results["results"]
    else:
        try:
            items = list(results)
        except TypeError:
            items = []
    by_reason: dict[str, int] = {}
    pass_n = fail_n = unv_n = error_n = 0
    for r in items:
        if isinstance(r, dict):
            raw_v = r.get("verdict", "")
            raw_c = r.get("reason_code", "")
        else:
            raw_v = getattr(r, "verdict", "")
            raw_c = getattr(r, "reason_code", "")
        v_val = getattr(raw_v, "value", raw_v)
        verdict = _safe_text(v_val).strip().upper()
        code = _safe_text(raw_c).strip()
        if verdict == "PASS":
            pass_n += 1
        elif verdict == "FAIL":
            fail_n += 1
        elif verdict == "UNVERIFIABLE":
            unv_n += 1
            code = code or "OTHER"
            by_reason[code] = by_reason.get(code, 0) + 1
        elif verdict == "ERROR":
            error_n += 1
    total = len(items)
    decidable = pass_n + fail_n
    return {
        "total": total,
        "decidable": decidable,
        "decidable_rate": round(decidable / total, 4) if total else 0.0,
        "pass": pass_n,
        "fail": fail_n,
        "unverifiable": unv_n,
        "error": error_n,
        "unverifiable_by_reason": dict(sorted(by_reason.items())),
    }
