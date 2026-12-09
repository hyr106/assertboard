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


def parallel_crosstalk_3w_intent_error(params: dict) -> str:
    nets = params.get("nets")
    if not (isinstance(nets, list) and len(nets) == 2 and all(isinstance(n, str) and n.strip() for n in nets)):
        return "nets 须为恰好两个非空网络名"
    if nets[0].strip() == nets[1].strip():
        return "nets 须为两个不同的网络名"
    if not positive_mm(params.get("min_parallel_run_mm")):
        return "min_parallel_run_mm 须为有限正数"
    if "min_center_w_factor" in params:
        f = params["min_center_w_factor"]
        if not positive_mm(f) or float(f) <= 1.0:
            return "min_center_w_factor 须为大于 1 的有限正数（3W 规则为 3.0）"
    if "max_angle_deg" in params:
        a = params["max_angle_deg"]
        if not positive_mm(a) or float(a) > 45.0:
            return "max_angle_deg 须在 (0, 45] 范围内"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    return ""


def diff_pair_coupling_and_split_intent_error(params: dict) -> str:
    nets = [params.get(k) for k in ("positive_net", "negative_net")]
    if not all(isinstance(n, str) and n.strip() for n in nets) or nets[0].strip() == nets[1].strip():
        return "positive_net 与 negative_net 须为不同的非空网络名"
    rng = params.get("gap_range_mm")
    if not (isinstance(rng, list) and len(rng) == 2 and positive_mm(rng[0]) and positive_mm(rng[1]) and float(rng[0]) <= float(rng[1])):
        return "gap_range_mm 须为两个有限正数 [min_mm, max_mm] 且 min <= max"
    if "min_parallel_run_mm" in params and not positive_mm(params["min_parallel_run_mm"]):
        return "min_parallel_run_mm 须为有限正数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须包含至少一个正整数铜层 ID"
    has_ref_net = "reference_net" in params
    has_ref_layer = "reference_layer_id" in params
    if has_ref_net != has_ref_layer:
        return "reference_net 与 reference_layer_id 须成对提供"
    if has_ref_net:
        if not isinstance(params["reference_net"], str) or not params["reference_net"].strip():
            return "reference_net 须为非空网络名"
        if type(params["reference_layer_id"]) is not int or params["reference_layer_id"] <= 0:
            return "reference_layer_id 须为正整数铜层 ID"
    if "max_split_gap_mm" in params:
        g = params["max_split_gap_mm"]
        if not (type(g) in (int, float) and g == 0) and not positive_mm(g):
            return "max_split_gap_mm 须为有限非负数"
    return ""


def power_via_array_intent_error(params: dict) -> str:
    net = params.get("net")
    if not isinstance(net, str) or not net.strip():
        return "net 须为非空电源网络名"
    req_layers = params.get("required_layer_ids")
    if not valid_layer_ids(req_layers) or len(req_layers) < 2:
        return "required_layer_ids 须包含至少两个不重复的正整数铜层 ID"
    mvc = params.get("min_via_count")
    if type(mvc) is not int or mvc < 1:
        return "min_via_count 须为 >= 1 的整数"
    if "min_hole_mm" in params and not positive_mm(params["min_hole_mm"]):
        return "min_hole_mm 须为有限正数"
    has_des = "around_designator" in params
    has_rad = "radius_mm" in params
    if has_des != has_rad:
        return "around_designator 与 radius_mm 须成对提供"
    if has_des:
        if not isinstance(params["around_designator"], str) or not params["around_designator"].strip():
            return "around_designator 须为非空位号"
        if not positive_mm(params["radius_mm"]):
            return "radius_mm 须为有限正数"
    has_cpv = "current_per_via_a" in params
    has_mtc = "min_total_current_a" in params
    if has_cpv != has_mtc:
        return "current_per_via_a 与 min_total_current_a 须成对提供"
    if has_cpv:
        if not positive_mm(params["current_per_via_a"]) or not positive_mm(params["min_total_current_a"]):
            return "current_per_via_a 与 min_total_current_a 须为有限正数"
    return ""


def silkscreen_pin1_marker_intent_error(params: dict) -> str:
    des = params.get("designators")
    if not (isinstance(des, list) and des and all(isinstance(d, str) and d.strip() for d in des)):
        return "designators 须为非空器件位号列表"
    if "require_refdes_visible" in params and type(params["require_refdes_visible"]) is not bool:
        return "require_refdes_visible 须为布尔值"
    if "require_pin1_marker" in params and type(params["require_pin1_marker"]) is not bool:
        return "require_pin1_marker 须为布尔值"
    if "marker_max_distance_mm" in params and not positive_mm(params["marker_max_distance_mm"]):
        return "marker_max_distance_mm 须为有限正数"
    if "marker_max_span_mm" in params and not positive_mm(params["marker_max_span_mm"]):
        return "marker_max_span_mm 须为有限正数"
    if "pin1_name" in params and (not isinstance(params["pin1_name"], str) or not params["pin1_name"].strip()):
        return "pin1_name 须为非空引脚号"
    return ""


def testpoint_coverage_intent_error(params: dict) -> str:
    nets = params.get("required_nets")
    if not (isinstance(nets, list) and nets and all(isinstance(n, str) and n.strip() for n in nets)):
        return "required_nets 须为非空网络名列表"
    if "min_coverage_ratio" in params:
        r = params["min_coverage_ratio"]
        if not positive_mm(r) or float(r) > 1.0:
            return "min_coverage_ratio 须在 (0, 1.0] 范围内"
    if "min_per_net" in params and (type(params["min_per_net"]) is not int or params["min_per_net"] < 1):
        return "min_per_net 须为 >= 1 的整数"
    if "tp_prefixes" in params:
        pf = params["tp_prefixes"]
        if not (isinstance(pf, list) and pf and all(isinstance(p, str) and p.strip() for p in pf)):
            return "tp_prefixes 须为非空前缀字符串列表"
    if "allow_outer_pad_diameter_mm" in params and not positive_mm(params["allow_outer_pad_diameter_mm"]):
        return "allow_outer_pad_diameter_mm 须为有限正数"
    if "required_side" in params and str(params["required_side"]).upper() not in ("TOP", "BOTTOM", "ANY"):
        return "required_side 须为 TOP、BOTTOM 或 ANY"
    return ""


def thermal_via_array_intent_error(params: dict) -> str:
    des = params.get("designator")
    if not isinstance(des, str) or not des.strip():
        return "designator 须为非空器件位号"
    net = params.get("thermal_net")
    if not isinstance(net, str) or not net.strip():
        return "thermal_net 须为非空散热网络名"
    mvc = params.get("min_via_count")
    if type(mvc) is not int or mvc < 1:
        return "min_via_count 须为 >= 1 的整数"
    if "thermal_pad_pin" in params and (not isinstance(params["thermal_pad_pin"], str) or not params["thermal_pad_pin"].strip()):
        return "thermal_pad_pin 须为非空焊盘引脚号"
    if "required_layer_ids" in params and not valid_layer_ids(params["required_layer_ids"]):
        return "required_layer_ids 须为非空正整数铜层 ID 列表"
    if "pad_margin_mm" in params:
        m = params["pad_margin_mm"]
        if not (type(m) in (int, float) and m == 0) and not positive_mm(m):
            return "pad_margin_mm 须为有限非负数"
    if "min_hole_mm" in params and not positive_mm(params["min_hole_mm"]):
        return "min_hole_mm 须为有限正数"
    if "max_hole_mm" in params and not positive_mm(params["max_hole_mm"]):
        return "max_hole_mm 须为有限正数"
    if "min_hole_mm" in params and "max_hole_mm" in params:
        if float(params["min_hole_mm"]) > float(params["max_hole_mm"]):
            return "min_hole_mm 不得大于 max_hole_mm"
    return ""


def keepout_zone_clear_intent_error(params: dict) -> str:
    valid_types = {"COMPONENT", "VIA", "TRACK", "COPPER", "FILL", "PLANE"}
    if "zone_names" in params:
        zn = params["zone_names"]
        if not (isinstance(zn, list) and zn and all(isinstance(s, str) and s.strip() for s in zn)):
            return "zone_names 须为非空禁布区名称列表"
    if "prohibit_types" in params:
        pt = params["prohibit_types"]
        if not (isinstance(pt, list) and pt and all(isinstance(s, str) and s.upper() in valid_types for s in pt)):
            return f"prohibit_types 须为非空列表且元素属于 {sorted(valid_types)}"
    if "exempt_nets" in params:
        en = params["exempt_nets"]
        if not (isinstance(en, list) and all(isinstance(s, str) and s.strip() for s in en)):
            return "exempt_nets 须为非空字符串列表"
    if "exempt_designators" in params:
        ed = params["exempt_designators"]
        if not (isinstance(ed, list) and all(isinstance(s, str) and s.strip() for s in ed)):
            return "exempt_designators 须为非空字符串列表"
    if "zones" in params:
        zs = params["zones"]
        if not (isinstance(zs, list) and zs and all(isinstance(z, dict) for z in zs)):
            return "zones 须为非空禁布区定义字典列表"
        for z in zs:
            for k in ("x_min_mm", "y_min_mm", "x_max_mm", "y_max_mm"):
                if type(z.get(k)) not in (int, float) or not math.isfinite(float(z[k])):
                    return f"zones 条目缺少有限数值坐标 {k}"
            if float(z["x_min_mm"]) >= float(z["x_max_mm"]) or float(z["y_min_mm"]) >= float(z["y_max_mm"]):
                return "zones 条目须满足 x_min_mm < x_max_mm 且 y_min_mm < y_max_mm"
            if "layer_ids" in z and not valid_layer_ids(z["layer_ids"]):
                return "zones 条目 layer_ids 须为非空正整数铜层 ID 列表"
            if "prohibit" in z:
                pr = z["prohibit"]
                if not (isinstance(pr, list) and pr and all(isinstance(s, str) and s.upper() in valid_types for s in pr)):
                    return f"zones 条目 prohibit 须为非空列表且元素属于 {sorted(valid_types)}"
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
