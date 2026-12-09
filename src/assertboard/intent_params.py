"""Shared parameter validation for inputs derived from explicit design intent."""

from __future__ import annotations

import math


def numeric_window(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    if any(type(v) not in (int, float) for v in value):
        return None
    low, high = value
    if any(type(v) is float and not math.isfinite(v) for v in value) or low > high:
        return None
    return low, high


def valid_rail_windows(rails: object) -> bool:
    return isinstance(rails, dict) and bool(rails) and all(
        isinstance(net, str) and bool(net.strip()) and numeric_window(window) is not None
        for net, window in rails.items()
    )


def thickness_window(value: object) -> tuple[float, float] | None:
    window = numeric_window(value)
    return window if window and window[0] > 0 else None


def valid_layer_ids(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(type(item) is int and item > 0 for item in value)


def layer_span(value: object) -> tuple[int, int] | None:
    if not (valid_layer_ids(value) and len(value) == 2 and value[0] != value[1]):
        return None
    return min(value), max(value)


def via_span_intent_error(params: dict) -> str:
    spans = params.get("allowed_spans")
    if not (isinstance(spans, list) and spans and all(layer_span(span) is not None for span in spans)):
        return "allowed_spans 须为非空起止层列表，每对包含两个不同的正整数铜层 ID"
    nets = params.get("nets")
    if nets is not None and not (
        isinstance(nets, list) and nets and all(isinstance(net, str) and net.strip() for net in nets)
    ):
        return "nets 须为非空网络名列表"
    return ""


def positive_mm(value: object) -> bool:
    try:
        return type(value) in (int, float) and value > 0 and math.isfinite(value / 0.0254)
    except OverflowError:
        return False


def pad_pair(value: object) -> tuple[str, str] | None:
    if not (
        isinstance(value, list) and len(value) == 2
        and all(isinstance(pad, str) and pad.strip() for pad in value) and value[0] != value[1]
    ):
        return None
    first, second = sorted(value)
    return first, second


def diff_pair_skew_intent_error(params: dict) -> str:
    group = params.get("pad_pair_group")
    if not isinstance(group, str) or not group.strip():
        return "须指定工程已有的 pad_pair_group"
    positive = pad_pair(params.get("positive_pads"))
    negative = pad_pair(params.get("negative_pads"))
    if positive is None or negative is None or not set(positive).isdisjoint(negative):
        return "positive_pads 与 negative_pads 须各包含两个有效且互不重复的焊盘标识"
    limit = params.get("max_skew_mm")
    if not (type(limit) in (int, float) and limit == 0) and not positive_mm(limit):
        return "max_skew_mm 须为有限非负数"
    return ""


def track_clearance_intent_error(params: dict) -> str:
    nets = params.get("nets")
    if not (
        isinstance(nets, list) and len(nets) == 2
        and all(isinstance(net, str) and net.strip() for net in nets) and nets[0] != nets[1]
    ):
        return "nets 须包含两个不同的非空网络名"
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    layer_ids = params.get("layer_ids")
    if layer_ids is not None and not valid_layer_ids(layer_ids):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def reference_plane_intent_error(params: dict) -> str:
    nets = [params.get(key) for key in ("signal_net", "reference_net")]
    if not all(isinstance(net, str) and net.strip() for net in nets) or nets[0] == nets[1]:
        return "signal_net 与 reference_net 须为不同的非空网络名"
    layers = [params.get(key) for key in ("signal_layer_id", "reference_layer_id")]
    if layer_span(layers) is None:
        return "signal_layer_id 与 reference_layer_id 须为不同的正整数铜层 ID"
    limit = params.get("max_gap_mm")
    if not (type(limit) in (int, float) and limit == 0) and not positive_mm(limit):
        return "max_gap_mm 须为有限非负数"
    if "track_ids" in params:
        ids = params["track_ids"]
        if not (isinstance(ids, list) and ids and all(isinstance(i, str) and i.strip() for i in ids)
                and len(set(ids)) == len(ids)):
            return "track_ids 须为非空且不重复的走线图元 ID 列表"
    return ""


def return_via_proximity_intent_error(params: dict) -> str:
    nets = [params.get(key) for key in ("signal_net", "reference_net")]
    if not all(isinstance(net, str) and net.strip() for net in nets) or nets[0] == nets[1]:
        return "signal_net 与 reference_net 须为不同的非空网络名"
    layers = params.get("reference_layer_ids")
    if not (valid_layer_ids(layers) and len(layers) >= 2 and len(set(layers)) == len(layers)):
        return "reference_layer_ids 须包含至少两个互不相同的正整数铜层 ID"
    if not positive_mm(params.get("max_distance_mm")):
        return "max_distance_mm 须为有限正数"
    if "via_ids" in params:
        ids = params["via_ids"]
        if not (isinstance(ids, list) and ids and all(isinstance(i, str) and i.strip() for i in ids)
                and len(set(ids)) == len(ids)):
            return "via_ids 须为非空且不重复的过孔图元 ID 列表"
    return ""


def diff_pair_via_symmetry_intent_error(params: dict) -> str:
    nets = [params.get(key) for key in ("positive_net", "negative_net")]
    if not all(isinstance(net, str) and net.strip() for net in nets) or nets[0] == nets[1]:
        return "positive_net 与 negative_net 须为不同的非空网络名"
    if not positive_mm(params.get("max_pair_distance_mm")):
        return "max_pair_distance_mm 须为有限正数"
    if "max_vias_per_net" in params:
        limit = params["max_vias_per_net"]
        if type(limit) is not int or limit < 0:
            return "max_vias_per_net 须为非负整数"
    if "require_same_span" in params and type(params["require_same_span"]) is not bool:
        return "require_same_span 须为布尔值"
    return ""


def copper_edge_clearance_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    if "include" in params:
        inc = params["include"]
        valid = {"pads", "vias", "tracks"}
        if not (isinstance(inc, list) and inc and all(isinstance(x, str) and x in valid for x in inc)
                and len(set(inc)) == len(inc)):
            return "include 须为非空且不重复的列表，元素仅限 pads、vias、tracks"
    for key, label in (("nets", "网络名"), ("exclude_designators", "器件位号")):
        if key in params:
            items = params[key]
            if not (isinstance(items, list) and items and all(isinstance(x, str) and x.strip() for x in items)):
                return f"{key} 须为非空{label}列表"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def via_annular_ring_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_ring_mm")):
        return "min_ring_mm 须为有限正数"
    if "nets" in params:
        nets = params["nets"]
        if not (isinstance(nets, list) and nets and all(isinstance(n, str) and n.strip() for n in nets)):
            return "nets 须为非空网络名列表"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def net_length_window_intent_error(params: dict) -> str:
    net = params.get("net")
    if not isinstance(net, str) or not net.strip():
        return "net 须为非空网络名"
    window = numeric_window(params.get("range_mm"))
    if window is None or window[0] < 0 or window[1] <= 0:
        return "range_mm 须为非负有限区间 [min_mm, max_mm] 且 max_mm > 0"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def diff_pair_length_match_intent_error(params: dict) -> str:
    nets = [params.get(k) for k in ("positive_net", "negative_net")]
    if not all(isinstance(n, str) and n.strip() for n in nets) or nets[0].strip() == nets[1].strip():
        return "positive_net 与 negative_net 须为不同的非空网络名"
    limit = params.get("max_skew_mm")
    if not (type(limit) in (int, float) and limit == 0) and not positive_mm(limit):
        return "max_skew_mm 须为有限非负数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def via_stub_max_intent_error(params: dict) -> str:
    net = params.get("net")
    if not isinstance(net, str) or not net.strip():
        return "net 须为非空网络名"
    limit = params.get("max_stub_mm")
    if not (type(limit) in (int, float) and limit == 0) and not positive_mm(limit):
        return "max_stub_mm 须为有限非负数"
    if "via_ids" in params:
        ids = params["via_ids"]
        if not (isinstance(ids, list) and ids and all(isinstance(i, str) and i.strip() for i in ids)
                and len(set(ids)) == len(ids)):
            return "via_ids 须为非空且不重复的过孔图元 ID 列表"
    return ""


def signal_layer_reference_adjacent_intent_error(params: dict) -> str:
    if not valid_layer_ids(params.get("signal_layer_ids")):
        return "signal_layer_ids 须为非空正整数铜层 ID 列表"
    refs = params.get("reference_nets")
    if not (isinstance(refs, list) and refs and all(isinstance(n, str) and n.strip() for n in refs)):
        return "reference_nets 须为非空参考网络名列表"
    if "max_dielectric_mm" in params and not positive_mm(params["max_dielectric_mm"]):
        return "max_dielectric_mm 须为有限正数"
    return ""


def via_track_clearance_intent_error(params: dict) -> str:
    nets = [params.get(k) for k in ("via_net", "track_net")]
    if not all(isinstance(n, str) and n.strip() for n in nets) or nets[0].strip() == nets[1].strip():
        return "via_net 与 track_net 须为不同的非空网络名"
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def track_width_intent_error(params: dict) -> str:
    use_project = params.get("use_project_rules", False)
    explicit = params.get("min_width_mm")
    if type(use_project) is not bool:
        return "use_project_rules 必须是布尔值"
    if (explicit is not None) == use_project:
        return "须在 min_width_mm 和 use_project_rules=true 中恰好选择一种线宽依据"
    if explicit is not None and not positive_mm(explicit):
        return "min_width_mm 必须是有限正数"
    nets = params.get("nets")
    if nets is not None and not (
        isinstance(nets, list) and all(isinstance(net, str) and net.strip() for net in nets)
    ):
        return "nets 必须是非空网络名组成的列表"
    layer_ids = params.get("layer_ids")
    if layer_ids is not None and not valid_layer_ids(layer_ids):
        return "layer_ids 必须包含至少一个正整数铜层 ID"
    return ""


def approved_part_pairs(value: object) -> list[tuple[str, str]] | None:
    if not isinstance(value, list) or not value:
        return None
    pairs = []
    for entry in value:
        if not isinstance(entry, dict):
            return None
        mpn, footprint = entry.get("mpn"), entry.get("footprint_uuid")
        if not isinstance(mpn, str) or not mpn.strip() or not isinstance(footprint, str) or not footprint.strip():
            return None
        pairs.append((mpn.strip(), footprint.strip()))
    return list(dict.fromkeys(pairs))
