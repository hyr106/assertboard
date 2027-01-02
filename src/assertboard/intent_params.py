"""Shared parameter validation for inputs derived from explicit design intent."""

from __future__ import annotations

import math
import re


def _finite_number(value: object) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def numeric_window(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    if any(not _finite_number(v) for v in value):
        return None
    low, high = value
    if low > high:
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
    return _finite_number(value) and value > 0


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
    if "nets" in params:
        items = params["nets"]
        if not (isinstance(items, list) and items and all(isinstance(x, str) and x.strip() for x in items)):
            return "nets 须为非空网络名列表"
    if "exclude_designators" in params:
        items = params["exclude_designators"]
        if not (isinstance(items, list) and items and all(isinstance(x, str) and x.strip() for x in items)):
            return "exclude_designators 若传入须为非空器件位号列表（无需排除时请省略该字段）"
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
    if (
        not valid_layer_ids(req_layers)
        or len(req_layers) < 2
        or len(set(req_layers)) != len(req_layers)
    ):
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
    if "required_side" in params:
        rs = params["required_side"]
        if not isinstance(rs, str) or rs.upper() not in ("TOP", "BOTTOM", "ANY"):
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
            return "zones 若传入须为非空矩形坐标字典列表（查工程自带 PROHIBIT REGION 请省略 zones，改用 zone_names）"
        for z in zs:
            for k in ("x_min_mm", "y_min_mm", "x_max_mm", "y_max_mm"):
                if not _finite_number(z.get(k)):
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


def _str_list_ok(value: object, *, allow_empty: bool = False) -> bool:
    if not isinstance(value, list):
        return False
    if not allow_empty and not value:
        return False
    return all(isinstance(s, str) and s.strip() for s in value)


def pull_resistor_present_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("nets")):
        return "nets 须为非空信号网络名列表"
    rail = params.get("rail_net")
    if not isinstance(rail, str) or not rail.strip():
        return "rail_net 须为非空上拉/下拉目标网络名（如 3V3 或 GND）"
    if "value_range_ohm" in params:
        rng = params["value_range_ohm"]
        if not (isinstance(rng, list) and len(rng) == 2 and positive_mm(rng[0]) and positive_mm(rng[1]) and float(rng[0]) <= float(rng[1])):
            return "value_range_ohm 须为两个有限正数 [min_ohm, max_ohm] 且 min <= max"
    if "resistor_prefixes" in params and not _str_list_ok(params["resistor_prefixes"]):
        return "resistor_prefixes 须为非空前缀列表"
    return ""


def decoupling_cap_present_intent_error(params: dict) -> str:
    for k in ("designator", "power_pin", "power_net", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["power_net"].strip() == params["gnd_net"].strip():
        return "power_net 与 gnd_net 不能相同"
    if "min_cap_count" in params and (type(params["min_cap_count"]) is not int or params["min_cap_count"] < 1):
        return "min_cap_count 须为 >= 1 的整数"
    if "cap_range_f" in params:
        rng = params["cap_range_f"]
        if not (isinstance(rng, list) and len(rng) == 2 and positive_mm(rng[0]) and positive_mm(rng[1]) and float(rng[0]) <= float(rng[1])):
            return "cap_range_f 须为两个有限正数 [min_f, max_f]（单位法拉）"
    if "max_distance_mm" in params and not positive_mm(params["max_distance_mm"]):
        return "max_distance_mm 须为有限正数"
    return ""


def esd_tvs_protection_present_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("nets")):
        return "nets 须为非空接口信号网络列表"
    gnd = params.get("gnd_net")
    if not isinstance(gnd, str) or not gnd.strip():
        return "gnd_net 须为非空参考地网络名"
    if "esd_designators" in params and not _str_list_ok(params["esd_designators"]):
        return "esd_designators 须为非空器件位号列表"
    if "esd_prefixes" in params and not _str_list_ok(params["esd_prefixes"]):
        return "esd_prefixes 须为非空前缀列表"
    has_conn = "connector_designator" in params
    has_dist = "max_distance_mm" in params
    if has_conn != has_dist:
        return "connector_designator 与 max_distance_mm 须成对提供"
    if has_conn:
        if not isinstance(params["connector_designator"], str) or not params["connector_designator"].strip():
            return "connector_designator 须为非空位号"
        if not positive_mm(params["max_distance_mm"]):
            return "max_distance_mm 须为有限正数"
    return ""


def voltage_divider_ratio_intent_error(params: dict) -> str:
    for k in ("input_net", "mid_net", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空网络名"
    if len({params["input_net"].strip(), params["mid_net"].strip(), params["gnd_net"].strip()}) != 3:
        return "input_net、mid_net 与 gnd_net 须互不相同"
    has_ratio = "ratio_range" in params
    has_vout = "vref_v" in params or "expected_vout_range_v" in params
    if not has_ratio and not has_vout:
        return "须提供 ratio_range 或 (vref_v + expected_vout_range_v)"
    if has_ratio:
        rr = params["ratio_range"]
        if not (isinstance(rr, list) and len(rr) == 2 and positive_mm(rr[0]) and positive_mm(rr[1]) and 0 < float(rr[0]) <= float(rr[1]) < 1.0):
            return "ratio_range 须为 (0, 1) 内的两个有限正数 [min_ratio, max_ratio]"
    if has_vout:
        if "vref_v" not in params or "expected_vout_range_v" not in params:
            return "vref_v 与 expected_vout_range_v 须成对提供"
        if not positive_mm(params["vref_v"]):
            return "vref_v 须为有限正数"
        vr = params["expected_vout_range_v"]
        if not (isinstance(vr, list) and len(vr) == 2 and positive_mm(vr[0]) and positive_mm(vr[1]) and float(vr[0]) <= float(vr[1])):
            return "expected_vout_range_v 须为两个有限正数 [min_v, max_v]"
    return ""


def crystal_load_network_intent_error(params: dict) -> str:
    for k in ("crystal_designator", "pin_a", "pin_b", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["pin_a"].strip() == params["pin_b"].strip():
        return "pin_a 与 pin_b 不能相同"
    if "cap_range_f" in params:
        rng = params["cap_range_f"]
        if not (isinstance(rng, list) and len(rng) == 2 and positive_mm(rng[0]) and positive_mm(rng[1]) and float(rng[0]) <= float(rng[1])):
            return "cap_range_f 须为两个有限正数 [min_f, max_f]"
    if "max_cap_mismatch_pct" in params:
        m = params["max_cap_mismatch_pct"]
        if not (type(m) in (int, float) and m == 0) and not positive_mm(m):
            return "max_cap_mismatch_pct 须为有限非负数"
    if "mcu_designator" in params and (not isinstance(params["mcu_designator"], str) or not params["mcu_designator"].strip()):
        return "mcu_designator 须为非空位号"
    if "max_distance_mm" in params and not positive_mm(params["max_distance_mm"]):
        return "max_distance_mm 须为有限正数"
    return ""


def uart_tx_rx_crossover_intent_error(params: dict) -> str:
    for side in ("device_a", "device_b"):
        obj = params.get(side)
        if not isinstance(obj, dict):
            return f"{side} 须为包含 designator/tx_pin/rx_pin 的对象"
        for k in ("designator", "tx_pin", "rx_pin"):
            if not isinstance(obj.get(k), str) or not obj[k].strip():
                return f"{side}.{k} 须为非空字符串"
        if obj["tx_pin"].strip() == obj["rx_pin"].strip():
            return f"{side} 的 tx_pin 与 rx_pin 不能相同"
    if params["device_a"]["designator"].strip() == params["device_b"]["designator"].strip():
        return "device_a 与 device_b 的位号不能相同"
    if "allow_series_resistor" in params and type(params["allow_series_resistor"]) is not bool:
        return "allow_series_resistor 须为布尔值"
    return ""


def spi_bus_integrity_intent_error(params: dict) -> str:
    master = params.get("master")
    if not isinstance(master, dict):
        return "master 须为包含 designator/sck_pin/mosi_pin/miso_pin 的对象"
    for k in ("designator", "sck_pin", "mosi_pin", "miso_pin"):
        if not isinstance(master.get(k), str) or not master[k].strip():
            return f"master.{k} 须为非空字符串"
    slaves = params.get("slaves")
    if not isinstance(slaves, list) or not slaves:
        return "slaves 须为非空从机列表"
    for idx, sl in enumerate(slaves):
        if not isinstance(sl, dict):
            return f"slaves[{idx}] 须为对象"
        for k in ("designator", "sck_pin", "mosi_pin", "miso_pin", "cs_pin"):
            if not isinstance(sl.get(k), str) or not sl[k].strip():
                return f"slaves[{idx}].{k} 须为非空字符串"
    if "require_unique_cs" in params and type(params["require_unique_cs"]) is not bool:
        return "require_unique_cs 须为布尔值"
    return ""


def polarized_component_orientation_intent_error(params: dict) -> str:
    items = params.get("components")
    if not isinstance(items, list) or not items:
        return "components 须为非空极性器件列表"
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            return f"components[{idx}] 须为对象"
        for k in ("designator", "positive_pin", "negative_pin", "higher_net", "lower_net"):
            if not isinstance(it.get(k), str) or not it[k].strip():
                return f"components[{idx}].{k} 须为非空字符串"
        if it["positive_pin"].strip() == it["negative_pin"].strip():
            return f"components[{idx}] 的 positive_pin 与 negative_pin 不能相同"
        if it["higher_net"].strip() == it["lower_net"].strip():
            return f"components[{idx}] 的 higher_net 与 lower_net 不能相同"
        raw_mode = it.get("mode", "forward")
        if not isinstance(raw_mode, str) or raw_mode.lower() not in ("forward", "reverse_bias"):
            return f"components[{idx}].mode 仅限 forward 或 reverse_bias"
    return ""


def net_no_short_between_rails_intent_error(params: dict) -> str:
    rails = params.get("rails")
    if not _str_list_ok(rails) or len(set(r.strip() for r in rails)) < 2:
        return "rails 须包含至少两个互不相同的电源/地网络名"
    if "allow_bridge_designators" in params and not _str_list_ok(params["allow_bridge_designators"], allow_empty=True):
        return "allow_bridge_designators 须为非空字符串列表"
    if "check_zero_ohm_resistors" in params and type(params["check_zero_ohm_resistors"]) is not bool:
        return "check_zero_ohm_resistors 须为布尔值"
    return ""


def component_courtyard_clearance_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    if "courtyard_margin_mm" in params:
        m = params["courtyard_margin_mm"]
        if not (type(m) in (int, float) and m == 0) and not positive_mm(m):
            return "courtyard_margin_mm 须为有限非负数"
    if "exclude_designators" in params and not _str_list_ok(params["exclude_designators"], allow_empty=True):
        return "exclude_designators 须为字符串列表"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空位号列表"
    return ""


def via_in_pad_check_intent_error(params: dict) -> str:
    if "min_edge_clearance_mm" in params:
        m = params["min_edge_clearance_mm"]
        if not (type(m) in (int, float) and m == 0) and not positive_mm(m):
            return "min_edge_clearance_mm 须为有限非负数"
    if "allow_designators" in params and not _str_list_ok(params["allow_designators"], allow_empty=True):
        return "allow_designators 须为字符串列表"
    if "allow_nets" in params and not _str_list_ok(params["allow_nets"], allow_empty=True):
        return "allow_nets 须为字符串列表"
    return ""


def mounting_hole_clearance_intent_error(params: dict) -> str:
    if "designators" not in params and "min_hole_mm" not in params:
        return "须提供 designators 或 min_hole_mm 以识别安装孔"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空安装孔位号列表"
    if "min_hole_mm" in params and not positive_mm(params["min_hole_mm"]):
        return "min_hole_mm 须为有限正数"
    if not positive_mm(params.get("keepout_radius_mm")):
        return "keepout_radius_mm 须为有限正数"
    if "min_board_edge_mm" in params and not positive_mm(params["min_board_edge_mm"]):
        return "min_board_edge_mm 须为有限正数"
    if "exempt_nets" in params and not _str_list_ok(params["exempt_nets"], allow_empty=True):
        return "exempt_nets 须为字符串列表"
    return ""


def acid_trap_acute_angle_intent_error(params: dict) -> str:
    ang = params.get("min_angle_deg", 85.0)
    if not positive_mm(ang) or float(ang) >= 180.0:
        return "min_angle_deg 须在 (0, 180) 范围内"
    if "nets" in params and not _str_list_ok(params["nets"]):
        return "nets 须为非空网络名列表"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须为非空正整数铜层 ID 列表"
    return ""


def trace_current_capacity_intent_error(params: dict) -> str:
    net = params.get("net")
    if not isinstance(net, str) or not net.strip():
        return "net 须为非空电源网络名"
    if not positive_mm(params.get("current_a")):
        return "current_a 须为有限正数（安培）"
    if "copper_oz" in params and not positive_mm(params["copper_oz"]):
        return "copper_oz 须为有限正数（盎司，如 1.0 或 2.0）"
    if "temp_rise_c" in params and not positive_mm(params["temp_rise_c"]):
        return "temp_rise_c 须为有限正数（温升 ℃，如 10.0）"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须为非空正整数铜层 ID 列表"
    return ""


def _range_ok(value: object) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and positive_mm(value[0])
        and positive_mm(value[1])
        and float(value[0]) <= float(value[1])
    )


def usb_cc_and_vbus_protection_intent_error(params: dict) -> str:
    for k in ("connector", "cc1_pin", "cc2_pin"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["cc1_pin"].strip() == params["cc2_pin"].strip():
        return "cc1_pin 与 cc2_pin 不能相同"
    if "gnd_net" in params and (not isinstance(params["gnd_net"], str) or not params["gnd_net"].strip()):
        return "gnd_net 须为非空地网络名"
    if "cc_resistor_range_ohm" in params and not _range_ok(params["cc_resistor_range_ohm"]):
        return "cc_resistor_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "vbus_net" in params and (not isinstance(params["vbus_net"], str) or not params["vbus_net"].strip()):
        return "vbus_net 须为非空网络名"
    if "require_vbus_cap" in params and type(params["require_vbus_cap"]) is not bool:
        return "require_vbus_cap 须为布尔值"
    return ""


def can_rs485_termination_present_intent_error(params: dict) -> str:
    for k in ("net_p", "net_n"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空差分总线网络名"
    if params["net_p"].strip() == params["net_n"].strip():
        return "net_p 与 net_n 不能相同"
    if "resistor_range_ohm" in params and not _range_ok(params["resistor_range_ohm"]):
        return "resistor_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "allow_split_termination" in params and type(params["allow_split_termination"]) is not bool:
        return "allow_split_termination 须为布尔值"
    if "gnd_net" in params and (not isinstance(params["gnd_net"], str) or not params["gnd_net"].strip()):
        return "gnd_net 须为非空地网络名"
    return ""


def reset_rc_and_boot_strap_intent_error(params: dict) -> str:
    for k in ("mcu", "reset_pin", "vcc_net", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["vcc_net"].strip() == params["gnd_net"].strip():
        return "vcc_net 与 gnd_net 不能相同"
    if "pullup_range_ohm" in params and not _range_ok(params["pullup_range_ohm"]):
        return "pullup_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "cap_range_f" in params and not _range_ok(params["cap_range_f"]):
        return "cap_range_f 须为两个有限正数 [min_f, max_f]"
    if "boot_pins" in params:
        bp = params["boot_pins"]
        if not (isinstance(bp, list) and bp and all(isinstance(x, dict) for x in bp)):
            return "boot_pins 须为非空字典列表 [{pin, target_net, via_resistor?}]"
        for item in bp:
            for rk in ("pin", "target_net"):
                rv = item.get(rk)
                if not isinstance(rv, str) or not rv.strip():
                    return f"boot_pins 条目缺少非空字段 {rk}"
            if "via_resistor" in item and type(item["via_resistor"]) is not bool:
                return "boot_pins 条目 via_resistor 须为布尔值"
    return ""


def current_sense_kelvin_and_shunt_intent_error(params: dict) -> str:
    for k in ("shunt", "amp", "sense_plus_pin", "sense_minus_pin"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["sense_plus_pin"].strip() == params["sense_minus_pin"].strip():
        return "sense_plus_pin 与 sense_minus_pin 不能相同"
    if "shunt_range_ohm" in params and not _range_ok(params["shunt_range_ohm"]):
        return "shunt_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "allow_series_filter" in params and type(params["allow_series_filter"]) is not bool:
        return "allow_series_filter 须为布尔值"
    return ""


def ldo_buck_in_out_caps_intent_error(params: dict) -> str:
    for k in ("regulator", "vin_net", "vout_net", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if len({params["vin_net"].strip(), params["vout_net"].strip(), params["gnd_net"].strip()}) < 3:
        return "vin_net、vout_net 与 gnd_net 必须互不相同"
    if "vin_cap_range_f" in params and not _range_ok(params["vin_cap_range_f"]):
        return "vin_cap_range_f 须为两个有限正数 [min_f, max_f]"
    if "vout_cap_range_f" in params and not _range_ok(params["vout_cap_range_f"]):
        return "vout_cap_range_f 须为两个有限正数 [min_f, max_f]"
    if "en_pin" in params and (not isinstance(params["en_pin"], str) or not params["en_pin"].strip()):
        return "en_pin 须为非空引脚号"
    if "max_distance_mm" in params and not positive_mm(params["max_distance_mm"]):
        return "max_distance_mm 须为有限正数"
    return ""


def creepage_hv_clearance_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("hv_nets")):
        return "hv_nets 须为非空高压网络名列表"
    if "lv_nets" in params and not _str_list_ok(params["lv_nets"]):
        return "lv_nets 须为非空低压/安全网络名列表"
    if "lv_nets" in params:
        overlap = {n.strip() for n in params["hv_nets"]} & {n.strip() for n in params["lv_nets"]}
        if overlap:
            return f"hv_nets 与 lv_nets 不能包含同名网络: {', '.join(sorted(overlap))}"
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须为非空正整数铜层 ID 列表"
    return ""


def tombstone_pad_symmetry_intent_error(params: dict) -> str:
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空器件位号列表"
    if "prefixes" in params and not _str_list_ok(params["prefixes"]):
        return "prefixes 须为非空位号前缀列表"
    ratio = params.get("max_width_ratio", 2.5)
    if not positive_mm(ratio) or float(ratio) < 1.0:
        return "max_width_ratio 须为 >= 1.0 的有限正数"
    if "small_pad_max_mm" in params and not positive_mm(params["small_pad_max_mm"]):
        return "small_pad_max_mm 须为有限正数"
    return ""


def fiducial_markers_present_intent_error(params: dict) -> str:
    if "min_count" in params and (type(params["min_count"]) is not int or params["min_count"] < 2):
        return "min_count 须为 >= 2 的整数"
    if "prefixes" in params and not _str_list_ok(params["prefixes"]):
        return "prefixes 须为非空 Mark 点位号前缀列表"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空 Mark 点位号列表"
    if "min_edge_mm" in params and not positive_mm(params["min_edge_mm"]):
        return "min_edge_mm 须为有限正数"
    if "min_spacing_mm" in params and not positive_mm(params["min_spacing_mm"]):
        return "min_spacing_mm 须为有限正数"
    if "require_non_collinear" in params and type(params["require_non_collinear"]) is not bool:
        return "require_non_collinear 须为布尔值"
    return ""


def via_to_via_clearance_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_hole_wall_mm")):
        return "min_hole_wall_mm 须为有限正数"
    if "same_net_only" in params and type(params["same_net_only"]) is not bool:
        return "same_net_only 须为布尔值"
    if "diff_net_only" in params and type(params["diff_net_only"]) is not bool:
        return "diff_net_only 须为布尔值"
    if params.get("same_net_only") and params.get("diff_net_only"):
        return "same_net_only 与 diff_net_only 不能同时为 true"
    if "nets" in params and not _str_list_ok(params["nets"]):
        return "nets 须为非空网络名列表"
    return ""


def silkscreen_over_pad_intent_error(params: dict) -> str:
    if "margin_mm" in params:
        m = params["margin_mm"]
        if not _finite_number(m) or m < 0:
            return "margin_mm 须为非负有限数"
    if "exempt_designators" in params and not _str_list_ok(params["exempt_designators"], allow_empty=True):
        return "exempt_designators 须为字符串列表"
    if "include_through_hole" in params and type(params["include_through_hole"]) is not bool:
        return "include_through_hole 须为布尔值"
    return ""


# ---------- 101–120 扩展断言参数校验 ----------


def mosfet_gate_drive_network_intent_error(params: dict) -> str:
    for k in ("mosfet", "gate_pin", "source_pin"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["gate_pin"].strip() == params["source_pin"].strip():
        return "gate_pin 与 source_pin 不能相同"
    if "require_series_resistor" in params and type(params["require_series_resistor"]) is not bool:
        return "require_series_resistor 须为布尔值"
    if "require_gs_bleed" in params and type(params["require_gs_bleed"]) is not bool:
        return "require_gs_bleed 须为布尔值"
    if "series_range_ohm" in params and not _range_ok(params["series_range_ohm"]):
        return "series_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "bleed_range_ohm" in params and not _range_ok(params["bleed_range_ohm"]):
        return "bleed_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    return ""


def opamp_feedback_stability_intent_error(params: dict) -> str:
    for k in ("opamp", "in_minus_pin", "out_pin"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if params["in_minus_pin"].strip() == params["out_pin"].strip():
        return "in_minus_pin 与 out_pin 不能相同"
    if "allow_direct_follower" in params and type(params["allow_direct_follower"]) is not bool:
        return "allow_direct_follower 须为布尔值"
    if "require_cap" in params and type(params["require_cap"]) is not bool:
        return "require_cap 须为布尔值"
    return ""


def buck_boost_inductor_and_diode_intent_error(params: dict) -> str:
    for k in ("sw_net", "out_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空网络名"
    if params["sw_net"].strip() == params["out_net"].strip():
        return "sw_net 与 out_net 不能相同"
    if "inductor_range_h" in params and not _range_ok(params["inductor_range_h"]):
        return "inductor_range_h 须为两个有限正数 [min_h, max_h]（单位亨利）"
    if "bst_net" in params and (not isinstance(params["bst_net"], str) or not params["bst_net"].strip()):
        return "bst_net 须为非空自举网络名"
    if "gnd_net" in params and (not isinstance(params["gnd_net"], str) or not params["gnd_net"].strip()):
        return "gnd_net 须为非空地网络名"
    if "require_freewheel_diode" in params and type(params["require_freewheel_diode"]) is not bool:
        return "require_freewheel_diode 须为布尔值"
    return ""


def battery_charger_safety_network_intent_error(params: dict) -> str:
    for k in ("charger", "vin_net", "bat_net", "gnd_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空字符串"
    if "prog_pin" in params and (not isinstance(params["prog_pin"], str) or not params["prog_pin"].strip()):
        return "prog_pin 须为非空引脚号"
    if "prog_range_ohm" in params and not _range_ok(params["prog_range_ohm"]):
        return "prog_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "temp_pin" in params and (not isinstance(params["temp_pin"], str) or not params["temp_pin"].strip()):
        return "temp_pin 须为非空热敏引脚号"
    return ""


def power_sequencing_enable_pull_intent_error(params: dict) -> str:
    pins = params.get("enable_pins")
    if not (isinstance(pins, list) and pins and all(isinstance(x, dict) for x in pins)):
        return "enable_pins 须为非空字典列表 [{designator, pin, pull_net?, require_resistor?}]"
    for item in pins:
        for k in ("designator", "pin"):
            v = item.get(k)
            if not isinstance(v, str) or not v.strip():
                return f"enable_pins 条目缺少非空字段 {k}"
        if "pull_net" in item and (not isinstance(item["pull_net"], str) or not item["pull_net"].strip()):
            return "enable_pins 条目 pull_net 须为非空字符串"
        if "require_resistor" in item and type(item["require_resistor"]) is not bool:
            return "enable_pins 条目 require_resistor 须为布尔值"
    return ""


def sd_emmc_bus_pullups_intent_error(params: dict) -> str:
    for k in ("cmd_net", "vcc_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空网络名"
    if not _str_list_ok(params.get("data_nets")):
        return "data_nets 须为非空数据线网络名列表（如 [\"SD_D0\"] 或 D0..D3）"
    if "clk_net" in params and (not isinstance(params["clk_net"], str) or not params["clk_net"].strip()):
        return "clk_net 须为非空时钟网络名"
    if "forbid_clk_pullup" in params and type(params["forbid_clk_pullup"]) is not bool:
        return "forbid_clk_pullup 须为布尔值"
    if "pullup_range_ohm" in params and not _range_ok(params["pullup_range_ohm"]):
        return "pullup_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    return ""


def audio_rf_ac_coupling_cap_intent_error(params: dict) -> str:
    pairs = params.get("net_pairs")
    if not (isinstance(pairs, list) and pairs and all(isinstance(p, list) and len(p) == 2 for p in pairs)):
        return "net_pairs 须为非空二元网络对列表 [[src_net, dst_net], ...]"
    for a_, b_ in pairs:
        if not (isinstance(a_, str) and a_.strip() and isinstance(b_, str) and b_.strip() and a_.strip() != b_.strip()):
            return "net_pairs 每个条目须为两个不同的非空网络名"
    if "cap_range_f" in params and not _range_ok(params["cap_range_f"]):
        return "cap_range_f 须为两个有限正数 [min_f, max_f]"
    return ""


def debug_swd_jtag_header_present_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("required_nets")):
        return "required_nets 须为非空调试信号网络名列表（如 [\"SWDIO\", \"SWCLK\", \"GND\"]）"
    if "header" in params and (not isinstance(params["header"], str) or not params["header"].strip()):
        return "header 须为非空调试连接器位号"
    if "allow_testpoints" in params and type(params["allow_testpoints"]) is not bool:
        return "allow_testpoints 须为布尔值"
    if "header_prefixes" in params and not _str_list_ok(params["header_prefixes"]):
        return "header_prefixes 须为非空位号前缀列表"
    return ""


def ethernet_usb_differential_termination_intent_error(params: dict) -> str:
    for k in ("src_p", "dst_p", "src_n", "dst_n"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空网络名"
    if "resistor_range_ohm" in params and not _range_ok(params["resistor_range_ohm"]):
        return "resistor_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "require_matched_values" in params and type(params["require_matched_values"]) is not bool:
        return "require_matched_values 须为布尔值"
    return ""


def i2c_pullup_bus_integrity_intent_error(params: dict) -> str:
    for k in ("sda_net", "scl_net", "vcc_net"):
        v = params.get(k)
        if not isinstance(v, str) or not v.strip():
            return f"{k} 须为非空网络名"
    if params["sda_net"].strip() == params["scl_net"].strip():
        return "sda_net 与 scl_net 不能相同"
    if "value_range_ohm" in params and not _range_ok(params["value_range_ohm"]):
        return "value_range_ohm 须为两个有限正数 [min_ohm, max_ohm]"
    if "require_symmetric_value" in params and type(params["require_symmetric_value"]) is not bool:
        return "require_symmetric_value 须为布尔值"
    return ""


def solder_mask_bridge_check_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_pad_gap_mm")):
        return "min_pad_gap_mm 须为有限正数（毫米，如 0.18）"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空器件位号列表"
    if "min_pin_count" in params and (type(params["min_pin_count"]) is not int or params["min_pin_count"] < 2):
        return "min_pin_count 须为 >= 2 的整数"
    return ""


def bga_escape_via_pitch_intent_error(params: dict) -> str:
    d = params.get("designator")
    if not isinstance(d, str) or not d.strip():
        return "designator 须为非空多引脚器件位号"
    if not positive_mm(params.get("min_via_pitch_mm")):
        return "min_via_pitch_mm 须为有限正数"
    if "max_hole_mm" in params and not positive_mm(params["max_hole_mm"]):
        return "max_hole_mm 须为有限正数"
    if "max_diameter_mm" in params and not positive_mm(params["max_diameter_mm"]):
        return "max_diameter_mm 须为有限正数"
    if "margin_mm" in params and not positive_mm(params["margin_mm"]):
        return "margin_mm 须为有限正数"
    return ""


def slot_and_board_cutout_clearance_intent_error(params: dict) -> str:
    cuts = params.get("cutouts")
    if not (isinstance(cuts, list) and cuts and all(isinstance(z, dict) for z in cuts)):
        return "cutouts 须为非空开槽矩形列表 [{name?, x_min_mm, y_min_mm, x_max_mm, y_max_mm}]"
    for z in cuts:
        for k in ("x_min_mm", "y_min_mm", "x_max_mm", "y_max_mm"):
            if not _finite_number(z.get(k)):
                return f"cutouts 条目缺少有限数值坐标 {k}"
        if float(z["x_min_mm"]) >= float(z["x_max_mm"]) or float(z["y_min_mm"]) >= float(z["y_max_mm"]):
            return "cutouts 条目须满足 x_min_mm < x_max_mm 且 y_min_mm < y_max_mm"
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    return ""


def component_height_zone_intent_error(params: dict) -> str:
    zones = params.get("zones")
    if not (isinstance(zones, list) and zones and all(isinstance(z, dict) for z in zones)):
        return "zones 须为非空限高区列表 [{name?, x_min_mm, y_min_mm, x_max_mm, y_max_mm, max_height_mm, side?}]"
    for z in zones:
        for k in ("x_min_mm", "y_min_mm", "x_max_mm", "y_max_mm", "max_height_mm"):
            if not _finite_number(z.get(k)):
                return f"zones 条目缺少有限数值字段 {k}"
        if float(z["x_min_mm"]) >= float(z["x_max_mm"]) or float(z["y_min_mm"]) >= float(z["y_max_mm"]):
            return "zones 条目须满足 x_min_mm < x_max_mm 且 y_min_mm < y_max_mm"
        if float(z["max_height_mm"]) <= 0:
            return "zones 条目 max_height_mm 须为正数"
    hm = params.get("heights_mm")
    if not (isinstance(hm, dict) and hm and all(isinstance(k, str) and positive_mm(v) for k, v in hm.items())):
        return "heights_mm 须为非空字典 {位号: 高度mm}"
    return ""


def antenna_and_crystal_guard_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("designators")):
        return "designators 须为非空晶振/天线/RF 器件位号列表"
    if "margin_mm" in params:
        m = params["margin_mm"]
        if not _finite_number(m) or m < 0:
            return "margin_mm 须为非负有限数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须为非空正整数铜层 ID 列表"
    if "exempt_nets" in params and not _str_list_ok(params["exempt_nets"], allow_empty=True):
        return "exempt_nets 须为字符串列表"
    return ""


def stub_trace_max_length_intent_error(params: dict) -> str:
    if not _str_list_ok(params.get("nets")):
        return "nets 须为非空高速网络名列表"
    if not positive_mm(params.get("max_stub_mm")):
        return "max_stub_mm 须为有限正数"
    if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
        return "layer_ids 须为非空正整数铜层 ID 列表"
    return ""


def pad_to_pad_clearance_intent_error(params: dict) -> str:
    if not positive_mm(params.get("min_clearance_mm")):
        return "min_clearance_mm 须为有限正数"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空器件位号列表"
    if "nets" in params and not _str_list_ok(params["nets"]):
        return "nets 须为非空网络名列表"
    if "same_net_exempt" in params and type(params["same_net_exempt"]) is not bool:
        return "same_net_exempt 须为布尔值"
    return ""


def component_rotation_alignment_intent_error(params: dict) -> str:
    allowed = params.get("allowed_angles_deg", [0, 90, 180, 270])
    if not (isinstance(allowed, list) and allowed and all(_finite_number(x) for x in allowed)):
        return "allowed_angles_deg 须为非空有限角度数组（如 [0, 90, 180, 270]）"
    if "tolerance_deg" in params:
        t = params["tolerance_deg"]
        if not _finite_number(t) or t < 0:
            return "tolerance_deg 须为非负有限数"
    if "designators" in params and not _str_list_ok(params["designators"]):
        return "designators 须为非空器件位号列表"
    if "prefixes" in params and not _str_list_ok(params["prefixes"]):
        return "prefixes 须为非空前缀列表"
    return ""


def layer_copper_usage_balance_intent_error(params: dict) -> str:
    pairs = params.get("layer_pairs")
    if not (isinstance(pairs, list) and pairs and all(isinstance(p, list) and len(p) == 2 for p in pairs)):
        return "layer_pairs 须为非空对称铜层 ID 对列表 [[layer_a, layer_b], ...]"
    for a_, b_ in pairs:
        if type(a_) is not int or type(b_) is not int or a_ <= 0 or b_ <= 0 or a_ == b_:
            return "layer_pairs 每个条目须为两个不同的正整数铜层 ID"
    ratio = params.get("max_length_ratio", 3.0)
    if not positive_mm(ratio) or float(ratio) < 1.0:
        return "max_length_ratio 须为 >= 1.0 的有限正数"
    if "min_total_length_mm" in params and not positive_mm(params["min_total_length_mm"]):
        return "min_total_length_mm 须为有限正数"
    return ""


def net_single_pin_orphan_check_intent_error(params: dict) -> str:
    if "exempt_nets" in params and not _str_list_ok(params["exempt_nets"], allow_empty=True):
        return "exempt_nets 须为字符串列表"
    if "exempt_prefixes" in params and not _str_list_ok(params["exempt_prefixes"], allow_empty=True):
        return "exempt_prefixes 须为字符串列表"
    return ""


def bom_dnp_and_value_sanity_intent_error(params: dict) -> str:
    if "forbid_dnp" in params and type(params["forbid_dnp"]) is not bool:
        return "forbid_dnp 须为布尔值"
    if "expected_dnp" in params and not _str_list_ok(params["expected_dnp"], allow_empty=True):
        return "expected_dnp 须为位号字符串列表"
    if "require_value" in params and type(params["require_value"]) is not bool:
        return "require_value 须为布尔值"
    if "require_footprint" in params and type(params["require_footprint"]) is not bool:
        return "require_footprint 须为布尔值"
    if "max_unique_parts" in params and (type(params["max_unique_parts"]) is not int or params["max_unique_parts"] < 1):
        return "max_unique_parts 须为 >= 1 的整数"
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


COVERAGE_KINDS = frozenset({
    "component_attribute_present",
    "pins_common_net",
    "component_value_parseable",
    "led_current_limit_resistor",
    "netlist_designators_valid",
    "pcb_track_pad_clearance",
    "pcb_via_pad_clearance",
    "pcb_hole_to_hole_clearance",
    "pcb_pad_annular_ring",
    "pcb_track_width_window",
    "pcb_net_group_length_match",
    "pcb_net_via_count_limit",
    "pcb_mounting_holes_present",
    "pcb_board_outline_valid",
    "pcb_copper_net_sync",
    "cpl_excludes_dnp",
    "cpl_designator_unique",
    "gerber_members_nonempty",
    "bom_supplier_part_present",
    "pcb_silkscreen_over_via",
})


def _optional_str_list(params: dict, key: str, *, allow_empty: bool = False) -> str:
    if key in params and not _str_list_ok(params[key], allow_empty=allow_empty):
        return f"{key} 须为由非空字符串组成的列表"
    return ""


def _optional_positive_mm(params: dict, key: str, *, allow_zero: bool = False) -> str:
    if key not in params:
        return ""
    value = params[key]
    ok = _finite_number(value) and (value >= 0 if allow_zero else value > 0)
    return "" if ok else f"{key} 须为{'非负' if allow_zero else '有限正'}数"


def coverage_intent_error(kind: str, params: dict) -> str:
    """121–140 类覆盖扩展断言的参数语义校验。"""
    if kind not in COVERAGE_KINDS:
        return ""
    if not isinstance(params, dict):
        return "params 须为对象（dict）"
    if kind == "component_attribute_present":
        fields = params.get("fields", ["value_or_mpn"])
        allowed = {"value", "value_or_mpn", "footprint", "mpn", "lcsc"}
        if not _str_list_ok(fields):
            return "fields 须为非空字符串数组"
        bad = [f for f in fields if f not in allowed]
        if bad:
            return f"fields 仅支持 {sorted(allowed)}，收到 {bad}"
        for key in ("designators", "exclude"):
            err = _optional_str_list(params, key)
            if err:
                return err
        return ""
    if kind == "pins_common_net":
        pins = params.get("pins")
        if not _str_list_ok(pins) or len(pins) < 2:
            return "pins 须为至少两个 位号.引脚号 标识组成的非空数组"
        cleaned = [p.strip() for p in pins]
        if any(p.count(".") != 1 or any(not part.strip() for part in p.split(".")) or " " in p for p in cleaned):
            return "pins 元素必须使用 位号.引脚号（如 U1.8）"
        if len(set(cleaned)) != len(cleaned):
            return "pins 不得包含重复引脚"
        if "expected_net" in params and (not isinstance(params["expected_net"], str) or not params["expected_net"].strip()):
            return "expected_net 须为非空字符串"
        return ""
    if kind == "component_value_parseable":
        prefixes = params.get("prefixes", ["R", "C", "L"])
        if not _str_list_ok(prefixes):
            return "prefixes 须为非空字符串数组"
        for key in ("designators", "exclude"):
            err = _optional_str_list(params, key)
            if err:
                return err
        return ""
    if kind == "led_current_limit_resistor":
        for key in ("designators", "exclude", "exempt_designators"):
            err = _optional_str_list(params, key)
            if err:
                return err
        if "resistor_prefixes" in params and not _str_list_ok(params["resistor_prefixes"]):
            return "resistor_prefixes 须为非空字符串数组"
        return ""
    if kind == "netlist_designators_valid":
        if "require_annotated" in params and type(params["require_annotated"]) is not bool:
            return "require_annotated 须为布尔值"
        return _optional_str_list(params, "exempt_designators")
    if kind in ("pcb_track_pad_clearance", "pcb_via_pad_clearance"):
        if not positive_mm(params.get("min_clearance_mm")):
            return "min_clearance_mm 须为有限正数"
        for key in ("nets", "designators", "exclude_designators"):
            err = _optional_str_list(params, key)
            if err:
                return err
        if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
            return "layer_ids 须为非空正整数铜层 ID 数组"
        if "same_net_exempt" in params and type(params["same_net_exempt"]) is not bool:
            return "same_net_exempt 须为布尔值"
        return ""
    if kind == "pcb_hole_to_hole_clearance":
        if not positive_mm(params.get("min_clearance_mm")):
            return "min_clearance_mm 须为有限正数"
        for key in ("designators", "exclude_designators"):
            err = _optional_str_list(params, key)
            if err:
                return err
        for key in ("include_vias", "include_pads", "same_designator_exempt"):
            if key in params and type(params[key]) is not bool:
                return f"{key} 须为布尔值"
        return ""
    if kind == "pcb_pad_annular_ring":
        if not positive_mm(params.get("min_ring_mm")):
            return "min_ring_mm 须为有限正数"
        for key in ("designators", "exclude_designators"):
            err = _optional_str_list(params, key)
            if err:
                return err
        return _optional_positive_mm(params, "min_hole_mm")
    if kind == "pcb_track_width_window":
        low, high = params.get("min_width_mm"), params.get("max_width_mm")
        if low is None and high is None:
            return "须至少给出 min_width_mm 或 max_width_mm 之一"
        for name, value in (("min_width_mm", low), ("max_width_mm", high)):
            if value is not None and not positive_mm(value):
                return f"{name} 须为有限正数"
        if low is not None and high is not None and low > high:
            return "min_width_mm 不得大于 max_width_mm"
        for key in ("nets", "exclude_nets"):
            err = _optional_str_list(params, key)
            if err:
                return err
        if "layer_ids" in params and not valid_layer_ids(params["layer_ids"]):
            return "layer_ids 须为非空正整数铜层 ID 数组"
        return ""
    if kind == "pcb_net_group_length_match":
        nets = params.get("nets")
        if not _str_list_ok(nets) or len(nets) < 2 or len(set(nets)) != len(nets):
            return "nets 须为至少两个互不重复的字符串组成的数组"
        if "max_skew_mm" not in params:
            return "max_skew_mm 须为有限非负数"
        return _optional_positive_mm(params, "max_skew_mm", allow_zero=True)
    if kind == "pcb_net_via_count_limit":
        nets = params.get("nets")
        if not _str_list_ok(nets) or len(set(nets)) != len(nets):
            return "nets 须为非空且不重复的字符串数组"
        if type(params.get("max_vias")) is not int or params["max_vias"] < 0:
            return "max_vias 须为 >= 0 的整数"
        return ""
    if kind == "pcb_mounting_holes_present":
        if type(params.get("min_count")) is not int or params["min_count"] < 1:
            return "min_count 须为 >= 1 的整数"
        err = _optional_positive_mm(params, "min_hole_mm")
        if err:
            return err
        err = _optional_positive_mm(params, "max_hole_mm")
        if err:
            return err
        if ("min_hole_mm" in params and "max_hole_mm" in params
                and params["min_hole_mm"] > params["max_hole_mm"]):
            return "min_hole_mm 不得大于 max_hole_mm"
        for key in ("designators", "prefixes", "exclude_designators"):
            err = _optional_str_list(params, key)
            if err:
                return err
        return ""
    if kind == "pcb_board_outline_valid":
        err = _optional_positive_mm(params, "min_area_mm2")
        if err:
            return err
        err = _optional_positive_mm(params, "max_area_mm2")
        if err:
            return err
        if ("min_area_mm2" in params and "max_area_mm2" in params
                and params["min_area_mm2"] > params["max_area_mm2"]):
            return "min_area_mm2 不得大于 max_area_mm2"
        if "min_vertices" in params and (type(params["min_vertices"]) is not int or params["min_vertices"] < 3):
            return "min_vertices 须为 >= 3 的整数"
        return ""
    if kind == "pcb_copper_net_sync":
        return _optional_str_list(params, "ignore_nets", allow_empty=True)
    if kind == "cpl_excludes_dnp":
        return _optional_str_list(params, "dnp_designators")
    if kind == "cpl_designator_unique":
        return ""
    if kind == "gerber_members_nonempty":
        if "file" in params and (not isinstance(params["file"], str) or not params["file"].strip()):
            return "file 须为非空文件名字符串"
        if "min_bytes" in params and (type(params["min_bytes"]) is not int or params["min_bytes"] < 0):
            return "min_bytes 须为 >= 0 的整数"
        for key in ("extensions", "required_extensions"):
            if key in params:
                vals = params[key]
                if not _str_list_ok(vals) or any(not v.strip().startswith(".") for v in vals):
                    return f"{key} 须为非空且以 . 开头的扩展名数组"
        return ""
    if kind == "bom_supplier_part_present":
        return _optional_str_list(params, "exclude")
    if kind == "pcb_silkscreen_over_via":
        return _optional_positive_mm(params, "margin_mm", allow_zero=True)
    return ""


def _non_negative_int(value: object) -> bool:
    return type(value) is int and value >= 0


def _non_negative_mm(value: object) -> bool:
    return _finite_number(value) and value >= 0


def production_intent_error(kind: str, params: dict) -> str:
    """Validate runtime production / netlist assertion parameters before probing evidence."""
    if not isinstance(params, dict):
        handled = (
            "runtime_board_size", "runtime_component_count", "netlist_source_consistency",
            "led_matrix_connectivity", "pcb_pour_net", "manufacture_files_nonempty",
            "bom_quantity_matches_components", "key_part_present", "lcsc_coverage",
            "nets_all_routed", "pcb_drc_groups",
        )
        return "params 须为对象（dict）" if kind in handled else ""
    if kind == "runtime_board_size":
        if not positive_mm(params.get("width_mm")) or not positive_mm(params.get("height_mm")):
            return "width_mm 与 height_mm 须为有限正数"
        if "tolerance_mm" in params and not _non_negative_mm(params["tolerance_mm"]):
            return "tolerance_mm 须为有限非负数"
    elif kind == "runtime_component_count":
        if params.get("side", "schematic") not in ("schematic", "pcb"):
            return 'side 须为 "schematic" 或 "pcb"'
        if not _non_negative_int(params.get("count")):
            return "count 须为非负整数"
        if "tolerance" in params and not _non_negative_int(params["tolerance"]):
            return "tolerance 须为非负整数"
    elif kind == "netlist_source_consistency":
        for key in ("allow_pcb_only", "allow_schematic_only"):
            if key in params:
                if not _str_list_ok(params[key], allow_empty=True):
                    return f"{key} 须为字符串数组"
                if len(set(params[key])) != len(params[key]):
                    return f"{key} 不能包含重复位号"
        if "max_pin_diffs" in params and not _non_negative_int(params["max_pin_diffs"]):
            return "max_pin_diffs 须为非负整数"
    elif kind == "led_matrix_connectivity":
        prefix = params.get("prefix")
        if not isinstance(prefix, str) or not prefix.strip():
            return "prefix 须为非空位号前缀"
        for key in ("count", "rows", "cols"):
            if type(params.get(key)) is not int or params[key] < 1:
                return f"{key} 须为正整数"
        if "pins_per_led" in params and (
            type(params["pins_per_led"]) is not int or params["pins_per_led"] < 1
        ):
            return "pins_per_led 须为正整数"
        for key in ("row_net_regex", "col_net_regex"):
            pattern = params.get(key)
            if not isinstance(pattern, str) or not pattern.strip():
                return f"{key} 须为非空正则字符串"
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                return f"{key} 正则不合法: {exc}"
            if compiled.groups < 1:
                return f"{key} 须包含至少一个捕获组"
    elif kind == "pcb_pour_net":
        expect = params.get("expect")
        if not isinstance(expect, list) or not expect:
            return "expect 须为非空数组，每项包含 layer 与 net"
        for i, item in enumerate(expect):
            if not isinstance(item, dict):
                return f"expect[{i}] 须为对象"
            layer = item.get("layer")
            net = item.get("net")
            if not ((isinstance(layer, str) and layer.strip()) or (type(layer) is int and layer > 0)):
                return f"expect[{i}].layer 须为非空图层名或正整数图层 ID"
            if not isinstance(net, str) or not net.strip():
                return f"expect[{i}].net 须为非空网络名"
    elif kind == "manufacture_files_nonempty":
        required = params.get("required")
        allowed = {"gerber", "pnp", "pcbBom", "schBom", "schNetlist", "pcbNetlist", "pcbInfo"}
        if not _str_list_ok(required):
            return "required 须为非空文件键数组"
        unknown = sorted(set(required) - allowed)
        if unknown:
            return f"required 含不支持的导出文件键 {unknown}；仅支持 {sorted(allowed)}"
        if "min_bytes" in params and (
            type(params["min_bytes"]) is not int or params["min_bytes"] < 1
        ):
            return "min_bytes 须为正整数"
    elif kind == "bom_quantity_matches_components":
        if params.get("bom", "pcbBom") not in ("pcbBom", "schBom"):
            return 'bom 须为 "pcbBom" 或 "schBom"'
        if params.get("side", "pcb") not in ("pcb", "schematic"):
            return 'side 须为 "pcb" 或 "schematic"'
        if "tolerance" in params and not _non_negative_int(params["tolerance"]):
            return "tolerance 须为非负整数"
    elif kind == "key_part_present":
        parts = params.get("parts")
        if not isinstance(parts, list) or not parts:
            return "parts 须为非空关键器件数组"
        allowed = {"designator", "mpn", "lcsc", "footprint", "value", "device"}
        seen: set[str] = set()
        for i, item in enumerate(parts):
            if not isinstance(item, dict):
                return f"parts[{i}] 须为对象"
            if not isinstance(item.get("designator"), str) or not item["designator"].strip():
                return f"parts[{i}].designator 须为非空位号"
            des = item["designator"].strip()
            if des in seen:
                return f"parts[{i}].designator 重复: {des}"
            seen.add(des)
            unknown = sorted(set(item) - allowed, key=str)
            if unknown:
                return f"parts[{i}] 含不支持的字段 {unknown}；仅支持 {sorted(allowed)}"
            for key in ("mpn", "lcsc", "footprint", "value", "device"):
                if key in item and (
                    not isinstance(item[key], str) or not item[key].strip()
                ):
                    return f"parts[{i}].{key} 须为非空字符串"
    elif kind == "lcsc_coverage":
        if params.get("side", "schematic") not in ("schematic", "pcb"):
            return 'side 须为 "schematic" 或 "pcb"'
        for key in ("require_all", "require_in_library"):
            if key in params and type(params[key]) is not bool:
                return f"{key} 须为布尔值"
        if params.get("require_all", True) is False and params.get("require_in_library", False) is False:
            return "require_all 与 require_in_library 不能同时为 False（不产生任何编号或库核对项，会空转通过）"
        if "ignore_designators" in params and not _str_list_ok(
            params["ignore_designators"], allow_empty=True
        ):
            return "ignore_designators 须为字符串数组"
    elif kind == "nets_all_routed":
        if "max_unrouted" in params and not _non_negative_int(params["max_unrouted"]):
            return "max_unrouted 须为非负整数"
        if "expected_nets" in params and (
            type(params["expected_nets"]) is not int or params["expected_nets"] < 1
        ):
            return "expected_nets 须为正整数"
    elif kind == "pcb_drc_groups":
        if "ignore_groups" in params and not _str_list_ok(params["ignore_groups"], allow_empty=True):
            return "ignore_groups 须为字符串数组"
        if "max_count" in params and not _non_negative_int(params["max_count"]):
            return "max_count 须为非负整数"
    return ""


# --------------------------------------------------------------------------
# 141–144 类：器件离线快照断言（供应状态 / 降额 / 热余量 / SPICE 工作点）
# --------------------------------------------------------------------------

SNAPSHOT_KINDS = frozenset({
    "lcsc_supply_status",
    "component_derating",
    "thermal_margin",
    "spice_operating_point",
})


def _positive_int(value: object) -> bool:
    return type(value) is int and value >= 1


def _snapshot_path_ok(params: dict) -> str:
    if "snapshot" not in params:
        return ""
    val = params["snapshot"]
    if not isinstance(val, str) or not val.strip():
        return "snapshot 须为非空路径字符串"
    return ""


def snapshot_intent_error(kind: str, params: dict) -> str:
    """校验 141–144 类快照断言的参数语义；合法返回空串。"""
    if kind not in SNAPSHOT_KINDS:
        return ""
    if not isinstance(params, dict):
        return "params 须为对象（dict）"

    if kind == "lcsc_supply_status":
        err = _snapshot_path_ok(params)
        if err:
            return err
        if "boards" in params and not _positive_int(params["boards"]):
            return "boards 须为正整数"
        if "allowed_lifecycle" in params:
            from .evidence.supply import LIFECYCLE_VALUES

            allowed = params["allowed_lifecycle"]
            if not _str_list_ok(allowed):
                return "allowed_lifecycle 须为非空字符串数组"
            bad = [x for x in allowed if x.strip().lower() not in LIFECYCLE_VALUES]
            if bad:
                return f"allowed_lifecycle 含不支持的生命周期 {bad}；仅支持 {list(LIFECYCLE_VALUES)}"
        if "ignore_designators" in params:
            if not _str_list_ok(params["ignore_designators"], allow_empty=True):
                return "ignore_designators 须为字符串数组"
        if "max_total_cost" in params:
            cost = params["max_total_cost"]
            if not _finite_number(cost) or cost <= 0:
                return "max_total_cost 须为有限正数"
        return ""

    if kind == "component_derating":
        err = _snapshot_path_ok(params)
        if err:
            return err
        checks = params.get("checks")
        if not isinstance(checks, list) or not checks:
            return "checks 须为非空数组，每项包含 designator / applied 与 rated 或 rated_key"
        allowed_keys = {"designator", "stress", "applied", "rated", "rated_key", "limit_ratio"}
        for i, item in enumerate(checks):
            if not isinstance(item, dict):
                return f"checks[{i}] 须为对象"
            unknown = sorted(set(item) - allowed_keys, key=str)
            if unknown:
                return f"checks[{i}] 含不支持的字段 {unknown}；仅支持 {sorted(allowed_keys)}"
            des = item.get("designator")
            if not isinstance(des, str) or not des.strip():
                return f"checks[{i}].designator 须为非空位号"
            applied = item.get("applied")
            if not _finite_number(applied) or applied < 0:
                return f"checks[{i}].applied 须为有限非负数"
            if "stress" in item and (not isinstance(item["stress"], str) or not item["stress"].strip()):
                return f"checks[{i}].stress 须为非空字符串"
            has_rated = "rated" in item and item["rated"] is not None
            has_key = "rated_key" in item and item["rated_key"] is not None
            if not has_rated and not has_key:
                return f"checks[{i}] 必须给出 rated（内联额定值）或 rated_key（手册快照字段名）"
            if has_rated:
                rated = item["rated"]
                if not _finite_number(rated) or rated <= 0:
                    return f"checks[{i}].rated 须为有限正数"
            if has_key:
                key = item["rated_key"]
                if not isinstance(key, str) or not key.strip():
                    return f"checks[{i}].rated_key 须为非空字符串"
            if "limit_ratio" in item:
                ratio = item["limit_ratio"]
                if not _finite_number(ratio) or not (0 < ratio <= 1):
                    return f"checks[{i}].limit_ratio 须为 (0, 1] 内的有限数"
        return ""

    if kind == "thermal_margin":
        err = _snapshot_path_ok(params)
        if err:
            return err
        allowed_keys = {
            "designator", "power_w", "ambient_c", "r_theta_ja", "r_theta_key",
            "tj_max", "tj_max_key", "limit_ratio", "snapshot",
        }
        unknown = sorted(set(params) - allowed_keys, key=str)
        if unknown:
            return f"thermal_margin 含不支持的字段 {unknown}；仅支持 {sorted(allowed_keys)}"
        des = params.get("designator")
        if not isinstance(des, str) or not des.strip():
            return "designator 须为非空位号"
        power = params.get("power_w")
        if not _finite_number(power) or power < 0:
            return "power_w 须为有限非负数"
        ambient = params.get("ambient_c")
        if not _finite_number(ambient) or ambient < -273.15 or ambient > 300:
            return "ambient_c 须为 -273.15..300 之间的有限数"
        for key in ("r_theta_ja", "tj_max"):
            if key in params and (not _finite_number(params[key]) or params[key] <= 0):
                return f"{key} 须为有限正数"
        from .evidence.datasheet import known_field_key

        selected = set()
        for key, quantity in (("r_theta_key", "r_theta_ja"), ("tj_max_key", "tj_max")):
            if key in params and (not isinstance(params[key], str) or not params[key].strip()):
                return f"{key} 须为非空字符串"
            if quantity in params:
                continue  # Inline values take precedence over the corresponding lookup.
            field = params.get(key, quantity).strip().lower()
            known = known_field_key(field)
            if known and known != quantity:
                return f"{key} 指向 {known}，不能代替 {quantity}，请核对手册字段"
            if field in selected:
                return "r_theta_key 与 tj_max_key 不能使用同一手册字段"
            selected.add(field)
        if "limit_ratio" in params:
            ratio = params["limit_ratio"]
            if not _finite_number(ratio) or not (0 < ratio <= 1):
                return "limit_ratio 须为 (0, 1] 内的有限数"
        return ""

    # spice_operating_point
    err = _snapshot_path_ok(params)
    if err:
        return err
    checks = params.get("checks")
    if not isinstance(checks, list) or not checks:
        return "checks 须为非空数组，每项包含 kind（node/current）、name 与 min 或 max"
    allowed_keys = {"kind", "name", "min", "max"}
    for i, item in enumerate(checks):
        if not isinstance(item, dict):
            return f"checks[{i}] 须为对象"
        unknown = sorted(set(item) - allowed_keys, key=str)
        if unknown:
            return f"checks[{i}] 含不支持的字段 {unknown}；仅支持 {sorted(allowed_keys)}"
        kind_v = item.get("kind")
        if kind_v not in ("node", "current"):
            return f'checks[{i}].kind 须为 "node" 或 "current"'
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            return f"checks[{i}].name 须为非空节点/支路名"
        has_min = "min" in item and item["min"] is not None
        has_max = "max" in item and item["max"] is not None
        if not has_min and not has_max:
            return f"checks[{i}] 至少给出 min 或 max 之一"
        for key in ("min", "max"):
            if key in item and item[key] is not None and not _finite_number(item[key]):
                return f"checks[{i}].{key} 须为有限数"
        if has_min and has_max and item["min"] > item["max"]:
            return f"checks[{i}] 的 min 不得大于 max"
    return ""
