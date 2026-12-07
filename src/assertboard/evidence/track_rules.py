"""Read the verified uniform default TRACK lower bound from PCB evidence."""

from __future__ import annotations

import math

from .pcb import PcbBoard, mil_to_mm


def project_track_minimum(board: PcbBoard) -> tuple[str, float | None, str]:
    """Return the default rule name, lower bound in mil, and any evidence gap."""
    if board.parse_stats.bad_records:
        return "", None, "PCB 存在无法解析的记录，无法确认完整规则"
    for selector in board.rule_selectors:
        bindings = selector.get("ruleKeyValue")
        if not isinstance(bindings, dict) or any(key.upper() == "TRACK" for key in bindings):
            return "", None, "存在 TRACK 规则选择器，需确认实际生效规则"

    defaults = [
        (key.removeprefix("TRACK:"), rule)
        for key, rule in board.rules.items()
        if key.startswith("TRACK:") and rule.get("ruleState") == "DEFAULT"
    ]
    if len(defaults) != 1:
        return "", None, "无法确定唯一默认 TRACK 规则"
    name, rule = defaults[0]
    context = rule.get("ruleContext")
    track = context.get("track") if isinstance(context, dict) else None
    if not isinstance(track, dict) or track.get("isOpen") is not True:
        return name, None, "默认 TRACK 规则的线宽检查未启用或缺少配置"
    rows = track.get("content")
    if (not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict) or rows[0].get("layerId") != 1):
        return name, None, "默认 TRACK 规则缺少已验证的统一线宽下限"
    # The editor applies this single-row form to both outer copper layers,
    # and interprets its stored dimensions in mil even with display unit mm.
    width = rows[0].get("stroMin")
    if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        return name, None, "默认 TRACK 规则缺少有效的正数线宽下限"
    return name, float(width), ""


def track_rule_summary(board: PcbBoard) -> str:
    name, minimum, reason = project_track_minimum(board)
    if minimum is None or not board.tracks:
        return f"- TRACK 规则需人工确认：{reason or 'PCB 未提取到直线走线'}"
    return (f"- pcb_track_width 可用 use_project_rules=true 核对直线走线。"
            f"项目默认 TRACK 规则 {name} 的下限为 {minimum:g} mil"
            f"（{mil_to_mm(minimum):.6g} mm）。TRACK 源数值单位为 mil，unit 仅控制显示。")
