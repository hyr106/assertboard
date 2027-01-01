"""Read per-layer minimum widths from the verified default TRACK rule."""

from __future__ import annotations

import math

from .pcb import PcbBoard, mil_to_mm


def project_track_minima(board: PcbBoard) -> tuple[str, dict[int, float], str]:
    """Return the rule name, active copper layer minima in mil, and any evidence gap."""
    parse_stats = getattr(board, "parse_stats", None)
    bad_records = (
        parse_stats.get("bad_records", 0)
        if isinstance(parse_stats, dict)
        else getattr(parse_stats, "bad_records", 0)
    )
    if bad_records:
        return "", {}, "PCB 存在无法解析的记录，无法确认完整规则"
    selectors = getattr(board, "rule_selectors", None)
    if selectors is None:
        selectors = []
    if not isinstance(selectors, (list, tuple)):
        return "", {}, "规则选择器格式异常，需人工确认实际生效规则"
    for selector in selectors:
        if not isinstance(selector, dict):
            return "", {}, "规则选择器格式异常，需人工确认实际生效规则"
        bindings = selector.get("ruleKeyValue")
        if not isinstance(bindings, dict) or any(not isinstance(key, str) for key in bindings):
            return "", {}, "规则选择器格式异常，需确认实际生效规则"
        if any(key.upper() == "TRACK" for key in bindings):
            return "", {}, "存在 TRACK 规则选择器，需确认实际生效规则"

    rules = getattr(board, "rules", None)
    if not isinstance(rules, dict):
        return "", {}, "PCB 设计规则格式异常，无法确认默认 TRACK 规则"
    defaults = []
    for key, rule in rules.items():
        if not isinstance(key, str) or not key.startswith("TRACK:"):
            continue
        if not isinstance(rule, dict):
            return "", {}, "存在格式异常的 TRACK 规则，无法确认实际生效线宽下限"
        if rule.get("ruleState") == "DEFAULT":
            defaults.append((key.removeprefix("TRACK:"), rule))
    if len(defaults) != 1:
        return "", {}, "无法确定唯一默认 TRACK 规则"
    name, rule = defaults[0]
    context = rule.get("ruleContext")
    track = context.get("track") if isinstance(context, dict) else None
    if not isinstance(track, dict) or track.get("isOpen") is not True:
        return name, {}, "默认 TRACK 规则的线宽检查未启用或缺少配置"
    if not board.copper_layer_ids:
        return name, {}, "未取得启用的铜层清单"
    if not isinstance(board.copper_layer_ids, (list, tuple, set, frozenset)):
        return name, {}, "PCB 铜层清单格式异常"
    if any(type(layer_id) is not int or layer_id <= 0 for layer_id in board.copper_layer_ids):
        return name, {}, "PCB 铜层清单包含非法层号"
    rows = track.get("content")
    if (not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict)
            or type(rows[0].get("layerId")) is not int or rows[0]["layerId"] != 1):
        return name, {}, "默认 TRACK 规则的分层配置尚无法确认实际生效的线宽下限"
    # 单行 layerId=1 在双层、四层工程的原生 DRC 中覆盖全部启用的铜层。
    width = rows[0].get("stroMin")
    if type(width) not in (int, float):
        return name, {}, "默认 TRACK 规则缺少有效的正数线宽下限"
    try:
        finite_width = math.isfinite(width)
    except OverflowError:
        finite_width = False
    if not finite_width or width <= 0:
        return name, {}, "默认 TRACK 规则缺少有效的正数线宽下限"
    return name, {layer_id: float(width) for layer_id in board.copper_layer_ids}, ""


def track_rule_summary(board: PcbBoard) -> str:
    name, minima, reason = project_track_minima(board)
    if not minima or not board.tracks:
        return f"- TRACK 规则需人工确认：{reason or 'PCB 未提取到直线走线'}"
    limits = "、".join(
        f"铜层 {layer_id} {minimum:g} mil（{mil_to_mm(minimum):.6g} mm）"
        for layer_id, minimum in sorted(minima.items(), key=lambda item: str(item[0]))
    )
    return (f"- pcb_track_width 可用 use_project_rules=true 核对直线走线。"
            f"项目默认 TRACK 规则 {name} 的下限为 {limits}。TRACK 源数值单位为 mil，unit 仅控制显示。")
