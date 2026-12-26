"""断言严重度与实际投板结论。

判定语义（PASS / FAIL / UNVERIFIABLE / ERROR）保持不变；本模块只在其上叠加
风险分级与放行结论，供 CLI、HTML 报告与 CI 门禁共用：

- blocker：电气安全、关键连接、生产文件缺失等阻断级问题
- major：功能、PCB 工艺、封装/选型等重大问题
- minor：丝印、可读性、测试点覆盖等改进项
- info：仅记录，不参与放行判断（可由断言显式指定）

投板结论规则：
- 不可投板：存在 blocker/major 的 FAIL/ERROR；
- 有条件放行：无上述阻断，但存在 minor FAIL/ERROR 或任何 UNVERIFIABLE（含关键项待人工复核）；
- 通过：全部 PASS（无 FAIL / ERROR / UNVERIFIABLE），且断言集非空。
"""

from __future__ import annotations

from typing import Any, Iterable

SEVERITIES = ("info", "minor", "major", "blocker")
SEVERITY_LABELS = {
    "blocker": "阻断",
    "major": "重大",
    "minor": "一般",
    "info": "提示",
}

# 默认 major；仅显式列出 blocker / minor，避免新增 kind 时漏配。
BLOCKER_KINDS = frozenset({
    "battery_charger_safety_network",
    "bom_netlist_match",
    "buck_boost_inductor_and_diode",
    "gerber_members_nonempty",
    "i2c_address_unique",
    "i2c_pullup_bus_integrity",
    "key_part_present",
    "ldo_buck_in_out_caps",
    "manufacture_files_nonempty",
    "net_connectivity",
    "net_forbidden_members",
    "net_no_short_between_rails",
    "netlist_source_consistency",
    "nets_all_routed",
    "pcb_board_outline_valid",
    "pcb_component_inside_board",
    "pcb_copper_net_sync",
    "pcb_creepage_hv_clearance",
    "pcb_drc_gate",
    "pcb_keepout_zone_clear",
    "pcb_net_routed",
    "pcb_net_sync",
    "pcb_parse_integrity",
    "pin_voltage_window",
    "pins_common_net",
    "polarized_component_orientation",
    "power_net_supply_source",
    "production_file",
    "same_name_pins",
    "sch_erc_clean",
    "topology_isolated",
    "topology_path",
    "usb_cc_and_vbus_protection",
})

MINOR_KINDS = frozenset({
    "component_attribute_present",
    "component_value_parseable",
    "debug_swd_jtag_header_present",
    "manual_confirm",
    "net_single_pin_orphan_check",
    "pcb_component_height_zone",
    "pcb_component_rotation_alignment",
    "pcb_fiducial_markers_present",
    "pcb_layer_copper_usage_balance",
    "pcb_silkscreen_over_pad",
    "pcb_silkscreen_over_via",
    "pcb_silkscreen_pin1_marker",
    "pcb_testpoint_coverage",
    "pcb_tombstone_pad_symmetry",
    "sch_component_no_overlap",
})

DECISION_LABELS = {
    "NO_GO": "不可投板",
    "CONDITIONAL": "有条件放行",
    "PASS": "通过",
}


def normalize_severity(value: Any) -> str:
    """返回合法严重度；空值或非法值返回空串（由调用方回退默认分级）。"""
    if not isinstance(value, str):
        return ""
    v = value.strip().lower()
    return v if v in SEVERITIES else ""


def _safe_str(value: Any) -> str:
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


def kind_severity(kind: str) -> str:
    """按断言类型返回默认严重度。"""
    k = _safe_str(kind).strip()
    if k in BLOCKER_KINDS:
        return "blocker"
    if k in MINOR_KINDS:
        return "minor"
    return "major"


def resolve_severity(kind: str, override: Any = "") -> str:
    """优先使用断言显式 severity，否则按 kind 取默认分级。"""
    return normalize_severity(override) or kind_severity(kind)


def _field(item: Any, name: str, default: Any = "") -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def release_summary(results: Iterable[Any]) -> dict[str, Any]:
    """根据一组结果（Result 对象或报告 JSON 的 result dict）算投板结论。

    每个条目使用 ``severity`` 字段；缺省时按 kind 回退默认分级，因此可以
    直接读取旧版报告 JSON。
    """
    if results is None:
        items: list[Any] = []
    elif isinstance(results, dict) and isinstance(results.get("results"), list):
        items = list(results["results"])
    else:
        try:
            items = list(results)
        except TypeError:
            items = [results]
    counts: dict[str, dict[str, int]] = {
        sev: {"PASS": 0, "FAIL": 0, "UNVERIFIABLE": 0, "ERROR": 0} for sev in SEVERITIES
    }
    blocking: list[str] = []
    conditional: list[str] = []
    invalid: list[str] = []

    for item in items:
        raw_verdict = _field(item, "verdict", "")
        verdict = _safe_str(getattr(raw_verdict, "value", raw_verdict) or "").strip().upper()
        kind = _safe_str(_field(item, "kind", "") or "")
        severity = resolve_severity(kind, _field(item, "severity", ""))
        rid = _safe_str(_field(item, "id", "") or _field(item, "assertion_id", "") or "?")
        if verdict not in counts[severity]:
            invalid.append(rid)
            continue
        counts[severity][verdict] += 1
        if severity == "info":
            # info 仅记录，不影响放行结论；即使 FAIL/ERROR/UNVERIFIABLE 也不得阻断或降级。
            continue
        if verdict in ("FAIL", "ERROR"):
            if severity in ("blocker", "major"):
                blocking.append(rid)
            else:
                conditional.append(rid)
        elif verdict == "UNVERIFIABLE":
            conditional.append(rid)

    if not items:
        decision = "NO_GO"
        reason = "断言集为空，不能给出通过结论"
    elif invalid:
        decision = "NO_GO"
        reason = f"{len(invalid)} 项判定值无效，不能给出通过结论"
    elif blocking:
        decision = "NO_GO"
        reason = f"{len(blocking)} 项阻断/重大问题未通过或关键项无法验证"
    elif conditional:
        decision = "CONDITIONAL"
        reason = f"无阻断项，但仍有 {len(conditional)} 项需人工确认或修复"
    else:
        decision = "PASS"
        reason = "全部断言通过，无待人工确认项"

    return {
        "decision": decision,
        "label": DECISION_LABELS[decision],
        "reason": reason,
        "blocking_ids": blocking,
        "conditional_ids": conditional,
        "invalid_ids": invalid,
        "severity_counts": counts,
    }