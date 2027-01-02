"""断言生成提示词。

设计要点：
1. kind 规格表与求值器注册表在导入时交叉校验（见 _selfcheck）。
   手写的规格清单必然随代码演进漂移，漂移后模型会生成引擎加载不了的断言。
   与其等到运行时报错，不如在导入阶段就暴露不一致。
2. 网表摘要由真实工程数据生成，模型不凭空猜测位号与网络名。
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from ..evaluators import available_kinds
from ..intent_params import (
    acid_trap_acute_angle_intent_error, antenna_and_crystal_guard_intent_error,
    approved_part_pairs, audio_rf_ac_coupling_cap_intent_error,
    battery_charger_safety_network_intent_error, bga_escape_via_pitch_intent_error,
    bom_dnp_and_value_sanity_intent_error, buck_boost_inductor_and_diode_intent_error,
    can_rs485_termination_present_intent_error, component_courtyard_clearance_intent_error,
    component_height_zone_intent_error, component_rotation_alignment_intent_error,
    copper_edge_clearance_intent_error, creepage_hv_clearance_intent_error,
    crystal_load_network_intent_error, current_sense_kelvin_and_shunt_intent_error,
    debug_swd_jtag_header_present_intent_error, decoupling_cap_present_intent_error,
    diff_pair_coupling_and_split_intent_error, diff_pair_length_match_intent_error,
    diff_pair_skew_intent_error, diff_pair_via_symmetry_intent_error,
    esd_tvs_protection_present_intent_error, ethernet_usb_differential_termination_intent_error,
    fiducial_markers_present_intent_error, i2c_pullup_bus_integrity_intent_error,
    keepout_zone_clear_intent_error, layer_copper_usage_balance_intent_error,
    ldo_buck_in_out_caps_intent_error, mosfet_gate_drive_network_intent_error,
    mounting_hole_clearance_intent_error, net_length_window_intent_error,
    net_no_short_between_rails_intent_error, net_single_pin_orphan_check_intent_error,
    numeric_window, opamp_feedback_stability_intent_error,
    pad_to_pad_clearance_intent_error, parallel_crosstalk_3w_intent_error,
    polarized_component_orientation_intent_error, power_sequencing_enable_pull_intent_error,
    power_via_array_intent_error, pull_resistor_present_intent_error,
    reference_plane_intent_error, reset_rc_and_boot_strap_intent_error,
    return_via_proximity_intent_error, sd_emmc_bus_pullups_intent_error,
    signal_layer_reference_adjacent_intent_error, silkscreen_over_pad_intent_error,
    silkscreen_pin1_marker_intent_error, slot_and_board_cutout_clearance_intent_error,
    solder_mask_bridge_check_intent_error, spi_bus_integrity_intent_error,
    stub_trace_max_length_intent_error, testpoint_coverage_intent_error,
    thermal_via_array_intent_error, thickness_window, tombstone_pad_symmetry_intent_error,
    trace_current_capacity_intent_error, track_clearance_intent_error,
    track_width_intent_error, uart_tx_rx_crossover_intent_error,
    usb_cc_and_vbus_protection_intent_error, valid_layer_ids, valid_rail_windows,
    via_annular_ring_intent_error, via_in_pad_check_intent_error, via_span_intent_error,
    via_stub_max_intent_error, via_to_via_clearance_intent_error,
    via_track_clearance_intent_error, voltage_divider_ratio_intent_error,
    coverage_intent_error, production_intent_error, snapshot_intent_error,
)

# kind -> 参数类型约束。用于生成阶段的类型校验。
#
# 起因：net_exists 的提示词规格曾把 members 写成「整数，精确成员数」，
# 而求值器实际把它当字符串数组遍历。模型照规格生成了整数，
# 引擎运行时报 TypeError: 'int' object is not iterable。
#
# 教训：仅校验 kind 已注册不足以防漂移，参数类型同样会漂移。
# 本表与 KIND_SPECS 同处一个模块，便于人工对照；并由 _selfcheck 校验
# 覆盖了全部已注册 kind。
PARAM_TYPES: dict[str, dict[str, str]] = {
    "net_connectivity": {"connections": "array"},
    "i2c_address_unique": {"devices": "array", "low_net": "str", "high_net": "str"},
    "pin_floating": {"expected": "array", "allow_extra": "bool"},
    "pin_voltage_window": {"designator": "str", "pin": "str", "allowed_v": "array", "rails_v": "object"},
    "same_name_pins": {"designator": "str", "pins": "array", "net": "str"},
    "net_exists": {"net": "str", "min_members": "int", "members": "array"},
    "net_forbidden_members": {"net": "str", "members": "array"},
    "component_value": {"designator": "str", "value": "str"},
    "component_value_range": {"designator": "str", "unit": "str", "min_si": "number", "max_si": "number"},
    "component_mpn_allowlist": {"designator": "str", "allowed_mpn": "array"},
    "component_mpn_pcb_footprint_pair": {"designator": "str", "allowed_parts": "array"},
    "component_footprint": {"designator": "str", "footprint": "str"},
    "component_lcsc": {"designator": "str", "lcsc": "str"},
    "all_components_lcsc": {"exclude": "array"},
    "component_count": {"count": "int"},
    "production_file": {
        "file": "str",
        "magic": "str",
        "min_size": "int",
        "min_entries": "int",
        "require_layers": "array",
    },
    "bom_netlist_match": {},
    "bom_footprint_match": {
        "designators": "选填。字符串列表，只检查这些位号；缺省检查全部",
        "allow_uncomparable": "选填。布尔，默认 false",
    },
    "pcb_component_footprint": {
        "designator": "str",
        "footprint": "str",
        "require_library_match": "bool",
    },
    "pcb_pad_distance": {"from": "object", "to": "object", "max_mm": "number"},
    "power_net_supply_source": {
        "power_net": "str",
        "entry_nets": "array",
        "source_connectors": "array",
        "via": "array",
        "max_hops": "int",
        "exclude_nets": "array",
        "datasheet": "object",
    },
    "cpl_netlist_match": {},
    "pcb_board_size": {"width_mm": "number", "height_mm": "number", "tolerance_mm": "number"},
    "pcb_layer_count": {"count": "int"},
    "pcb_net_sync": {"nets": "array"},
    "pcb_net_routed": {"nets": "array", "include_filled_pours": "bool"},
    "pcb_parse_integrity": {"max_bad_records": "number", "forbid_empty_types": "array"},
    "pcb_format_crosscheck": {},
    "pcb_component_inside_board": {"margin_mm": "number"},
    "pcb_cpl_match": {"tolerance_mm": "number"},
    "pcb_track_width": {"min_width_mm": "number", "use_project_rules": "bool", "nets": "array", "layer_ids": "array"},
    "pcb_via_size": {"min_hole_mm": "number", "min_diameter_mm": "number"},
    "topology_path": {
        "from": "object",
        "to": "object",
        "via": "array",
        "max_hops": "int",
        "exclude_nets": "array",
    },
    "topology_isolated": {
        "from": "object",
        "to": "object",
        "via": "array",
        "max_hops": "int",
        "exclude_nets": "array",
        "allow_same_net": "bool",
    },
    "manual_confirm": {"reason": "str", "method": "str"},
    # ---- 运行时取证类（需 lceda-pro CLI 在编辑器内取证） ----
    "sch_erc_clean": {"fail_on_warning": "bool", "sch_name": "str"},
    "sch_component_no_overlap": {"sch_name": "str"},
    "pcb_drc_gate": {"pcb_name": "str"},
    "pcb_drc_detailed_clean": {"pcb_name": "str"},
    "pcb_stackup": {"copper_layers": "int", "copper_types": "array", "pcb_name": "str"},
    "pcb_stackup_thickness": {"range_mm": "array", "layer_id": "int", "pcb_name": "str"},
    "pcb_net_track_layers": {"net": "str", "allowed_layer_ids": "array"},
    "pcb_diff_pair_skew": {"pad_pair_group": "str", "positive_pads": "array",
                          "negative_pads": "array", "max_skew_mm": "number"},
    "pcb_via_span": {"allowed_spans": "array", "nets": "array"},
    "pcb_track_pair_clearance": {"nets": "array", "min_clearance_mm": "number", "layer_ids": "array"},
    "pcb_reference_plane_gap": {"signal_net": "str", "signal_layer_id": "int", "reference_net": "str",
                                "reference_layer_id": "int", "max_gap_mm": "number", "track_ids": "array"},
    "pcb_return_via_proximity": {"signal_net": "str", "reference_net": "str", "reference_layer_ids": "array",
                                 "max_distance_mm": "number", "via_ids": "array"},
    "pcb_diff_pair_via_symmetry": {"positive_net": "str", "negative_net": "str", "max_pair_distance_mm": "number",
                                   "max_vias_per_net": "int", "require_same_span": "bool"},
    "pcb_copper_edge_clearance": {"min_clearance_mm": "number", "include": "array", "nets": "array",
                                  "exclude_designators": "array", "layer_ids": "array"},
    "pcb_via_annular_ring": {"min_ring_mm": "number", "nets": "array", "layer_ids": "array"},
    "pcb_net_length_window": {"net": "str", "range_mm": "array", "layer_ids": "array"},
    "pcb_diff_pair_length_match": {"positive_net": "str", "negative_net": "str", "max_skew_mm": "number", "layer_ids": "array"},
    "pcb_via_stub_max": {"net": "str", "max_stub_mm": "number", "via_ids": "array"},
    "pcb_signal_layer_reference_adjacent": {"signal_layer_ids": "array", "reference_nets": "array", "max_dielectric_mm": "number"},
    "pcb_via_track_clearance": {"via_net": "str", "track_net": "str", "min_clearance_mm": "number", "layer_ids": "array"},
    "pcb_parallel_crosstalk_3w": {
        "nets": "array", "min_parallel_run_mm": "number", "min_center_w_factor": "number",
        "max_angle_deg": "number", "layer_ids": "array",
    },
    "pcb_diff_pair_coupling_and_split": {
        "positive_net": "str", "negative_net": "str", "gap_range_mm": "array",
        "min_parallel_run_mm": "number", "layer_ids": "array",
        "reference_net": "str", "reference_layer_id": "int", "max_split_gap_mm": "number",
    },
    "pcb_power_via_array": {
        "net": "str", "required_layer_ids": "array", "min_via_count": "int",
        "min_hole_mm": "number", "around_designator": "str", "radius_mm": "number",
        "current_per_via_a": "number", "min_total_current_a": "number",
    },
    "pcb_silkscreen_pin1_marker": {
        "designators": "array", "require_refdes_visible": "bool", "require_pin1_marker": "bool",
        "marker_max_distance_mm": "number", "marker_max_span_mm": "number", "pin1_name": "str",
    },
    "pcb_testpoint_coverage": {
        "required_nets": "array", "min_coverage_ratio": "number", "min_per_net": "int",
        "tp_prefixes": "array", "allow_outer_pad_diameter_mm": "number", "required_side": "str",
    },
    "pcb_thermal_via_array": {
        "designator": "str", "thermal_net": "str", "min_via_count": "int",
        "thermal_pad_pin": "str", "required_layer_ids": "array", "pad_margin_mm": "number",
        "min_hole_mm": "number", "max_hole_mm": "number",
    },
    "pcb_keepout_zone_clear": {
        "zone_names": "array", "zones": "array", "prohibit_types": "array",
        "exempt_nets": "array", "exempt_designators": "array",
    },
    "pull_resistor_present": {
        "nets": "array", "rail_net": "str", "value_range_ohm": "array", "resistor_prefixes": "array",
    },
    "decoupling_cap_present": {
        "designator": "str", "power_pin": "str", "power_net": "str", "gnd_net": "str",
        "min_cap_count": "int", "cap_range_f": "array", "max_distance_mm": "number",
    },
    "esd_tvs_protection_present": {
        "nets": "array", "gnd_net": "str", "esd_designators": "array", "esd_prefixes": "array",
        "connector_designator": "str", "max_distance_mm": "number",
    },
    "voltage_divider_ratio": {
        "input_net": "str", "mid_net": "str", "gnd_net": "str",
        "ratio_range": "array", "vref_v": "number", "expected_vout_range_v": "array",
    },
    "crystal_load_network": {
        "crystal_designator": "str", "pin_a": "str", "pin_b": "str", "gnd_net": "str",
        "cap_range_f": "array", "max_cap_mismatch_pct": "number",
        "mcu_designator": "str", "max_distance_mm": "number",
    },
    "uart_tx_rx_crossover": {
        "device_a": "object", "device_b": "object", "allow_series_resistor": "bool",
    },
    "spi_bus_integrity": {
        "master": "object", "slaves": "array", "require_unique_cs": "bool",
    },
    "polarized_component_orientation": {
        "components": "array",
    },
    "net_no_short_between_rails": {
        "rails": "array", "allow_bridge_designators": "array", "check_zero_ohm_resistors": "bool",
    },
    "pcb_component_courtyard_clearance": {
        "min_clearance_mm": "number", "courtyard_margin_mm": "number",
        "exclude_designators": "array", "designators": "array",
    },
    "pcb_via_in_pad_check": {
        "min_edge_clearance_mm": "number", "allow_designators": "array", "allow_nets": "array",
    },
    "pcb_mounting_hole_clearance": {
        "designators": "array", "min_hole_mm": "number", "keepout_radius_mm": "number",
        "min_board_edge_mm": "number", "exempt_nets": "array",
    },
    "pcb_acid_trap_acute_angle": {
        "min_angle_deg": "number", "nets": "array", "layer_ids": "array",
    },
    "pcb_trace_current_capacity": {
        "net": "str", "current_a": "number", "copper_oz": "number",
        "temp_rise_c": "number", "layer_ids": "array",
    },
    "bom_dnp_and_value_sanity": {
        "forbid_dnp": "bool", "expected_dnp": "array", "require_value": "bool",
        "require_footprint": "bool", "max_unique_parts": "int",
    },
    "usb_cc_and_vbus_protection": {
        "connector": "str", "cc1_pin": "str", "cc2_pin": "str", "gnd_net": "str",
        "cc_resistor_range_ohm": "array", "vbus_net": "str", "require_vbus_cap": "bool",
    },
    "can_rs485_termination_present": {
        "net_p": "str", "net_n": "str", "resistor_range_ohm": "array",
        "allow_split_termination": "bool", "gnd_net": "str",
    },
    "reset_rc_and_boot_strap": {
        "mcu": "str", "reset_pin": "str", "vcc_net": "str", "gnd_net": "str",
        "pullup_range_ohm": "array", "cap_range_f": "array", "boot_pins": "array",
    },
    "current_sense_kelvin_and_shunt": {
        "shunt": "str", "amp": "str", "sense_plus_pin": "str", "sense_minus_pin": "str",
        "shunt_range_ohm": "array", "allow_series_filter": "bool",
    },
    "ldo_buck_in_out_caps": {
        "regulator": "str", "vin_net": "str", "vout_net": "str", "gnd_net": "str",
        "vin_cap_range_f": "array", "vout_cap_range_f": "array", "en_pin": "str", "max_distance_mm": "number",
    },
    "pcb_creepage_hv_clearance": {
        "hv_nets": "array", "lv_nets": "array", "min_clearance_mm": "number", "layer_ids": "array",
    },
    "pcb_tombstone_pad_symmetry": {
        "designators": "array", "prefixes": "array", "max_width_ratio": "number", "small_pad_max_mm": "number",
    },
    "pcb_fiducial_markers_present": {
        "min_count": "int", "prefixes": "array", "designators": "array",
        "min_edge_mm": "number", "min_spacing_mm": "number", "require_non_collinear": "bool",
    },
    "pcb_via_to_via_clearance": {
        "min_hole_wall_mm": "number", "same_net_only": "bool", "diff_net_only": "bool", "nets": "array",
    },
    "pcb_silkscreen_over_pad": {
        "margin_mm": "number", "exempt_designators": "array", "include_through_hole": "bool",
    },
    "mosfet_gate_drive_network": {
        "mosfet": "str", "gate_pin": "str", "source_pin": "str",
        "require_series_resistor": "bool", "require_gs_bleed": "bool",
        "series_range_ohm": "array", "bleed_range_ohm": "array",
    },
    "opamp_feedback_stability": {
        "opamp": "str", "in_minus_pin": "str", "out_pin": "str",
        "allow_direct_follower": "bool", "require_cap": "bool",
    },
    "buck_boost_inductor_and_diode": {
        "sw_net": "str", "out_net": "str", "inductor_range_h": "array",
        "bst_net": "str", "gnd_net": "str", "require_freewheel_diode": "bool",
    },
    "battery_charger_safety_network": {
        "charger": "str", "vin_net": "str", "bat_net": "str", "gnd_net": "str",
        "prog_pin": "str", "prog_range_ohm": "array", "temp_pin": "str",
    },
    "power_sequencing_enable_pull": {"enable_pins": "array"},
    "sd_emmc_bus_pullups": {
        "cmd_net": "str", "data_nets": "array", "vcc_net": "str",
        "clk_net": "str", "forbid_clk_pullup": "bool", "pullup_range_ohm": "array",
    },
    "audio_rf_ac_coupling_cap": {"net_pairs": "array", "cap_range_f": "array"},
    "debug_swd_jtag_header_present": {
        "required_nets": "array", "header": "str", "allow_testpoints": "bool", "header_prefixes": "array",
    },
    "ethernet_usb_differential_termination": {
        "src_p": "str", "dst_p": "str", "src_n": "str", "dst_n": "str",
        "resistor_range_ohm": "array", "require_matched_values": "bool",
    },
    "i2c_pullup_bus_integrity": {
        "sda_net": "str", "scl_net": "str", "vcc_net": "str",
        "value_range_ohm": "array", "require_symmetric_value": "bool",
    },
    "pcb_solder_mask_bridge_check": {
        "min_pad_gap_mm": "number", "designators": "array", "min_pin_count": "int",
    },
    "pcb_bga_escape_via_pitch": {
        "designator": "str", "min_via_pitch_mm": "number",
        "max_hole_mm": "number", "max_diameter_mm": "number", "margin_mm": "number",
    },
    "pcb_slot_and_board_cutout_clearance": {"cutouts": "array", "min_clearance_mm": "number"},
    "pcb_component_height_zone": {"zones": "array", "heights_mm": "dict"},
    "pcb_antenna_and_crystal_guard": {
        "designators": "array", "margin_mm": "number", "layer_ids": "array", "exempt_nets": "array",
    },
    "pcb_stub_trace_max_length": {"nets": "array", "max_stub_mm": "number", "layer_ids": "array"},
    "pcb_pad_to_pad_clearance": {
        "min_clearance_mm": "number", "designators": "array", "nets": "array", "same_net_exempt": "bool",
    },
    "pcb_component_rotation_alignment": {
        "allowed_angles_deg": "array", "tolerance_deg": "number", "designators": "array", "prefixes": "array",
    },
    "pcb_layer_copper_usage_balance": {
        "layer_pairs": "array", "max_length_ratio": "number", "min_total_length_mm": "number",
    },
    "net_single_pin_orphan_check": {"exempt_nets": "array", "exempt_prefixes": "array"},
    "lcsc_reselection": {"designators": "array", "fields": "array"},
    # ---- 生产数据与网表类（运行时取证；可用于工程不随仓库分发的外部案例） ----
    "runtime_board_size": {"width_mm": "number", "height_mm": "number", "tolerance_mm": "number"},
    "runtime_component_count": {"side": "str", "count": "int", "tolerance": "int"},
    "netlist_source_consistency": {
        "allow_pcb_only": "array",
        "allow_schematic_only": "array",
        "max_pin_diffs": "int",
    },
    "led_matrix_connectivity": {
        "prefix": "str",
        "count": "int",
        "pins_per_led": "int",
        "row_net_regex": "str",
        "col_net_regex": "str",
        "rows": "int",
        "cols": "int",
    },
    "pcb_pour_net": {"expect": "array"},
    "manufacture_files_nonempty": {"required": "array", "min_bytes": "int"},
    "bom_quantity_matches_components": {"bom": "str", "side": "str", "tolerance": "int"},
    "key_part_present": {"parts": "array"},
    "lcsc_coverage": {
        "side": "str",
        "require_all": "bool",
        "ignore_designators": "array",
        "require_in_library": "bool",
    },
    "nets_all_routed": {"max_unrouted": "int", "expected_nets": "int"},
    "pcb_drc_groups": {"ignore_groups": "array", "max_count": "int", "pcb_name": "str"},
    "runtime_lcsc_reselection": {"designators": "array", "fields": "array"},
    "component_attribute_present": {"fields": "array", "designators": "array", "exclude": "array"},
    "pins_common_net": {"pins": "array", "expected_net": "str"},
    "component_value_parseable": {"prefixes": "array", "designators": "array", "exclude": "array"},
    "led_current_limit_resistor": {
        "designators": "array", "exclude": "array", "exempt_designators": "array", "resistor_prefixes": "array",
    },
    "netlist_designators_valid": {"require_annotated": "bool", "exempt_designators": "array"},
    "pcb_track_pad_clearance": {
        "min_clearance_mm": "number", "nets": "array", "designators": "array",
        "exclude_designators": "array", "layer_ids": "array", "same_net_exempt": "bool",
    },
    "pcb_via_pad_clearance": {
        "min_clearance_mm": "number", "nets": "array", "designators": "array",
        "exclude_designators": "array", "layer_ids": "array", "same_net_exempt": "bool",
    },
    "pcb_hole_to_hole_clearance": {
        "min_clearance_mm": "number", "include_vias": "bool", "include_pads": "bool",
        "same_designator_exempt": "bool", "designators": "array", "exclude_designators": "array",
    },
    "pcb_pad_annular_ring": {
        "min_ring_mm": "number", "min_hole_mm": "number", "designators": "array", "exclude_designators": "array",
    },
    "pcb_track_width_window": {
        "min_width_mm": "number", "max_width_mm": "number", "nets": "array", "exclude_nets": "array",
        "layer_ids": "array",
    },
    "pcb_net_group_length_match": {"nets": "array", "max_skew_mm": "number"},
    "pcb_net_via_count_limit": {"nets": "array", "max_vias": "int"},
    "pcb_mounting_holes_present": {
        "min_count": "int", "min_hole_mm": "number", "max_hole_mm": "number",
        "designators": "array", "prefixes": "array", "exclude_designators": "array",
    },
    "pcb_board_outline_valid": {
        "min_area_mm2": "number", "max_area_mm2": "number", "min_vertices": "int",
    },
    "pcb_copper_net_sync": {"ignore_nets": "array"},
    "cpl_excludes_dnp": {"dnp_designators": "array"},
    "cpl_designator_unique": {},
    "gerber_members_nonempty": {
        "file": "str", "min_bytes": "int", "extensions": "array", "required_extensions": "array",
    },
    "bom_supplier_part_present": {"exclude": "array"},
    "pcb_silkscreen_over_via": {"margin_mm": "number"},
    "lcsc_supply_status": {
        "snapshot": "str", "boards": "int", "allowed_lifecycle": "array",
        "ignore_designators": "array", "max_total_cost": "number",
    },
    "component_derating": {"checks": "array", "snapshot": "str"},
    "thermal_margin": {
        "designator": "str", "power_w": "number", "ambient_c": "number",
        "r_theta_ja": "number", "r_theta_key": "str", "tj_max": "number",
        "tj_max_key": "str", "limit_ratio": "number", "snapshot": "str",
    },
    "spice_operating_point": {"snapshot": "str", "checks": "array"},
}


def _safe_param_repr(val: Any) -> str:
    """大整数等对象 repr 超限时安全回退，保证类型错误信息本身绝不抛异常。"""
    try:
        return repr(val)
    except Exception:
        return f"<{type(val).__name__}>"


def _int_serializable(val: int) -> bool:
    """超过解释器整数字符串位数上限的 int 会在 json.dumps 时抛 ValueError，须提前拒绝。"""
    try:
        str(val)
    except (ValueError, OverflowError):
        return False
    return True


def check_param_types(kind: str, params: dict[str, Any]) -> list[str]:
    """校验 params 的类型与已声明的取值约束。返回错误列表。

    只校验 PARAM_TYPES 中声明的键；未声明的键不限制（避免过度约束模型）。
    """
    errors = []
    if not isinstance(kind, str):
        return [f"kind 必须是字符串，实际为 {type(kind).__name__}"]
    if not isinstance(params, dict):
        return [f"params 必须是对象（dict），实际为 {type(params).__name__}"]
    coverage_error = coverage_intent_error(kind, params)
    if coverage_error:
        errors.append(coverage_error)
    snapshot_error = snapshot_intent_error(kind, params)
    if snapshot_error:
        errors.append(snapshot_error)
    spec = PARAM_TYPES.get(kind, {})

    for key, expect in spec.items():
        if key not in params:
            continue
        val = params[key]
        if key == "max_hops":
            if type(val) is not int or val < 1 or not _int_serializable(val):
                errors.append(f"参数 max_hops 取值错误（kind={kind}）：必须是大于等于 1 的整数")
            continue
        if val is None:
            continue

        if expect == "str":
            ok = isinstance(val, str)
        elif expect == "int":
            ok = isinstance(val, int) and not isinstance(val, bool) and _int_serializable(val)
        elif expect == "bool":
            ok = isinstance(val, bool)
        elif expect == "array":
            ok = isinstance(val, list)
        elif expect == "object":
            ok = isinstance(val, dict)
        elif expect == "number":
            ok = isinstance(val, (int, float)) and not isinstance(val, bool)
            if ok:
                # 模型输出可能带 NaN/Infinity 或 10**400 这类超大整数；
                # 先在这里拒绝，避免写进断言集后在求值层溢出。
                try:
                    ok = math.isfinite(val)
                except OverflowError:
                    ok = False
        else:
            ok = True

        if not ok:
            got = type(val).__name__
            errors.append(
                f"参数 {_safe_param_repr(key)} 类型错误（kind={kind}）：期望 {expect}，实际 {got}（{_safe_param_repr(val)}）"
            )

    if kind == "pcb_track_width":
        error = track_width_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_track_pair_clearance":
        error = track_clearance_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_diff_pair_skew":
        error = diff_pair_skew_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_reference_plane_gap":
        error = reference_plane_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_return_via_proximity":
        error = return_via_proximity_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_diff_pair_via_symmetry":
        error = diff_pair_via_symmetry_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_copper_edge_clearance":
        error = copper_edge_clearance_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_via_annular_ring":
        error = via_annular_ring_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_net_length_window":
        error = net_length_window_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_diff_pair_length_match":
        error = diff_pair_length_match_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_via_stub_max":
        error = via_stub_max_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_signal_layer_reference_adjacent":
        error = signal_layer_reference_adjacent_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_via_track_clearance":
        error = via_track_clearance_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_parallel_crosstalk_3w":
        error = parallel_crosstalk_3w_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_diff_pair_coupling_and_split":
        error = diff_pair_coupling_and_split_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_power_via_array":
        error = power_via_array_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_silkscreen_pin1_marker":
        error = silkscreen_pin1_marker_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_testpoint_coverage":
        error = testpoint_coverage_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_thermal_via_array":
        error = thermal_via_array_intent_error(params)
        if error:
            errors.append(error)
    if kind == "pcb_keepout_zone_clear":
        error = keepout_zone_clear_intent_error(params)
        if error:
            errors.append(error)
    _intent_checks = {
        "pull_resistor_present": pull_resistor_present_intent_error,
        "decoupling_cap_present": decoupling_cap_present_intent_error,
        "esd_tvs_protection_present": esd_tvs_protection_present_intent_error,
        "voltage_divider_ratio": voltage_divider_ratio_intent_error,
        "crystal_load_network": crystal_load_network_intent_error,
        "uart_tx_rx_crossover": uart_tx_rx_crossover_intent_error,
        "spi_bus_integrity": spi_bus_integrity_intent_error,
        "polarized_component_orientation": polarized_component_orientation_intent_error,
        "net_no_short_between_rails": net_no_short_between_rails_intent_error,
        "pcb_component_courtyard_clearance": component_courtyard_clearance_intent_error,
        "pcb_via_in_pad_check": via_in_pad_check_intent_error,
        "pcb_mounting_hole_clearance": mounting_hole_clearance_intent_error,
        "pcb_acid_trap_acute_angle": acid_trap_acute_angle_intent_error,
        "pcb_trace_current_capacity": trace_current_capacity_intent_error,
        "bom_dnp_and_value_sanity": bom_dnp_and_value_sanity_intent_error,
        "usb_cc_and_vbus_protection": usb_cc_and_vbus_protection_intent_error,
        "can_rs485_termination_present": can_rs485_termination_present_intent_error,
        "reset_rc_and_boot_strap": reset_rc_and_boot_strap_intent_error,
        "current_sense_kelvin_and_shunt": current_sense_kelvin_and_shunt_intent_error,
        "ldo_buck_in_out_caps": ldo_buck_in_out_caps_intent_error,
        "pcb_creepage_hv_clearance": creepage_hv_clearance_intent_error,
        "pcb_tombstone_pad_symmetry": tombstone_pad_symmetry_intent_error,
        "pcb_fiducial_markers_present": fiducial_markers_present_intent_error,
        "pcb_via_to_via_clearance": via_to_via_clearance_intent_error,
        "pcb_silkscreen_over_pad": silkscreen_over_pad_intent_error,
        "mosfet_gate_drive_network": mosfet_gate_drive_network_intent_error,
        "opamp_feedback_stability": opamp_feedback_stability_intent_error,
        "buck_boost_inductor_and_diode": buck_boost_inductor_and_diode_intent_error,
        "battery_charger_safety_network": battery_charger_safety_network_intent_error,
        "power_sequencing_enable_pull": power_sequencing_enable_pull_intent_error,
        "sd_emmc_bus_pullups": sd_emmc_bus_pullups_intent_error,
        "audio_rf_ac_coupling_cap": audio_rf_ac_coupling_cap_intent_error,
        "debug_swd_jtag_header_present": debug_swd_jtag_header_present_intent_error,
        "ethernet_usb_differential_termination": ethernet_usb_differential_termination_intent_error,
        "i2c_pullup_bus_integrity": i2c_pullup_bus_integrity_intent_error,
        "pcb_solder_mask_bridge_check": solder_mask_bridge_check_intent_error,
        "pcb_bga_escape_via_pitch": bga_escape_via_pitch_intent_error,
        "pcb_slot_and_board_cutout_clearance": slot_and_board_cutout_clearance_intent_error,
        "pcb_component_height_zone": component_height_zone_intent_error,
        "pcb_antenna_and_crystal_guard": antenna_and_crystal_guard_intent_error,
        "pcb_stub_trace_max_length": stub_trace_max_length_intent_error,
        "pcb_pad_to_pad_clearance": pad_to_pad_clearance_intent_error,
        "pcb_component_rotation_alignment": component_rotation_alignment_intent_error,
        "pcb_layer_copper_usage_balance": layer_copper_usage_balance_intent_error,
        "net_single_pin_orphan_check": net_single_pin_orphan_check_intent_error,
    }
    if kind in _intent_checks:
        error = _intent_checks[kind](params)
        if error:
            errors.append(error)
    error = production_intent_error(kind, params)
    if error:
        errors.append(error)

    if kind in ("topology_path", "topology_isolated"):
        if "via" in params:
            via = params.get("via")
            if not isinstance(via, list) or not via:
                errors.append(f"params.via 必须是非空数组（kind={kind}）；查两引脚不直接短接且本就经电阻相连请用 net_connectivity + topology_path")
    elif kind in ("lcsc_reselection", "runtime_lcsc_reselection"):
        fields = params.get("fields")
        allowed_fields = {"Value", "Supplier Footprint", "Manufacturer Part"}
        if isinstance(fields, list):
            bad_f = [f for f in fields if not isinstance(f, str) or f not in allowed_fields]
            if bad_f:
                errors.append(
                    f"params.fields 含不支持的字段 {_safe_param_repr(bad_f)}，"
                    f"仅支持 {sorted(allowed_fields)}（区分大小写）"
                )
    elif kind == "production_file":
        magic = params.get("magic")
        if isinstance(magic, str) and magic:
            ml = magic.strip().lower()
            if ml not in ("zip", "json") and not re.fullmatch(r"[0-9a-f]{8}", ml):
                errors.append(f"params.magic 取值 {magic!r} 无效，仅支持 'zip'、'json' 或 8 位十六进制魔数（如 '504b0304'）")
    if kind == "pcb_via_span":
        error = via_span_intent_error(params)
        if error:
            errors.append(error)

    if kind == "pin_voltage_window":
        if (not params.get("designator") or not params.get("pin")
                or numeric_window(params.get("allowed_v")) is None
                or not valid_rail_windows(params.get("rails_v"))):
            errors.append("电压网络与引脚限制均须给出有效的 [min_v, max_v]，并注明位号与引脚号")
    elif kind == "pcb_stackup_thickness":
        layer = params.get("layer_id")
        if thickness_window(params.get("range_mm")) is None or (
            layer is not None and (type(layer) is not int or layer <= 0)
        ):
            errors.append("须给出正数范围 range_mm=[min,max]，可指定正整数 layer_id")
    elif kind == "pcb_net_track_layers":
        net = params.get("net")
        if not isinstance(net, str) or not net.strip() or not valid_layer_ids(params.get("allowed_layer_ids")):
            errors.append("须给出网络名和明确允许的铜层 ID（正整数列表）")
    elif kind == "component_mpn_pcb_footprint_pair":
        if not params.get("designator") or approved_part_pairs(params.get("allowed_parts")) is None:
            errors.append("须给出位号与经确认的 MPN / PCB 封装 UUID 组合")
    elif kind == "component_value_range":
        low, high = params.get("min_si"), params.get("max_si")
        if (type(low) not in (int, float) or type(high) not in (int, float)
                or any(type(x) is float and not math.isfinite(x) for x in (low, high))
                or not 0 <= low <= high):
            errors.append("须给出有限数值范围 0 ≤ min_si ≤ max_si")
        if params.get("unit") not in ("ohm", "F", "H") or not params.get("designator"):
            errors.append("须给出位号和明确单位 ohm/F/H")
    elif kind in ("component_mpn_allowlist", "net_forbidden_members"):
        field = "allowed_mpn" if kind == "component_mpn_allowlist" else "members"
        subject = "designator" if kind == "component_mpn_allowlist" else "net"
        values = params.get(field)
        if (not params.get(subject) or not isinstance(values, list) or not values
                or any(not isinstance(value, str) or not value.strip() for value in values)):
            errors.append(f"须给出 {subject} 和非空字符串数组 {field}")
        elif kind == "net_forbidden_members" and any(not re.fullmatch(r"\S+\.[^.\s]+", value) for value in values):
            errors.append("members 元素必须使用位号.引脚号")

    return errors


# kind -> 规格。params 字段必须与 evaluators.py 中实际读取的键一致。
KIND_SPECS: dict[str, dict[str, Any]] = {
    "i2c_address_unique": {
        "summary": "同一 SDA/SCL 网络对上的已声明 I²C 从机，7 位地址必须唯一",
        "params": {
            "devices": "必填。至少两个对象，每项含 designator、sda_pin、scl_pin、base_address（7 位整数）与 address_pins（低位到高位的引脚号数组）。固定地址设备的 address_pins 为空。地址位及引脚必须有数据手册依据。",
            "low_net": "必填。地址配置脚直接接入此网时，该位为 0",
            "high_net": "必填。地址配置脚直接接入此网时，该位为 1",
        },
        "example": {
            "id": "I2C-1",
            "kind": "i2c_address_unique",
            "description": "两颗 24C02C 在同一总线上使用不同的 7 位地址",
            "source": "24C02C 数据手册及总线设计要求",
            "params": {"low_net": "GND", "high_net": "VCC", "devices": [
                {"designator": name, "sda_pin": "5", "scl_pin": "6", "base_address": 80, "address_pins": ["1", "2", "3"]}
                for name in ("U1", "U2")
            ]},
        },
    },
    "net_connectivity": {
        "summary": "指定引脚必须属于指定网络",
        "params": {
            "connections": "必填。数组，每项 {designator, pin, net}。pin 用引脚号（不是引脚名）",
        },
        "example": {
            "id": "N-1",
            "kind": "net_connectivity",
            "description": "U1 的 8 脚必须接 VCC",
            "params": {"connections": [{"designator": "U1", "pin": "8", "net": "VCC"}]},
        },
    },
    "pin_voltage_window": {
        "summary": "引脚实际连接的电源网络，其声明电压区间必须完全落在引脚允许区间内",
        "params": {"designator": "必填。位号", "pin": "必填。引脚号字符串",
                   "allowed_v": "必填。数据手册或设计明确规定的 [最小值, 最大值]（V）",
                   "rails_v": "必填。已知实际网络名到声明电压区间的映射，不允许从名称猜测"},
        "example": {"id": "N-1b", "kind": "pin_voltage_window", "description": "U1.8 的供电范围必须在 3.0–3.6 V",
                    "params": {"designator": "U1", "pin": "8", "allowed_v": [3.0, 3.6],
                               "rails_v": {"3V3": [3.15, 3.45], "VBUS": [4.75, 5.25]}}},
    },
    "pin_floating": {
        "summary": "悬空引脚集合必须等于预期集合",
        "params": {
            "expected": "必填。数组，每项 {designator, pin}，列出允许悬空的引脚",
            "allow_extra": "选填。布尔，默认 false；true 表示允许出现未列出的悬空引脚",
        },
        "example": {
            "id": "N-2",
            "kind": "pin_floating",
            "description": "仅 Type-C 的 DP/DN/SBU 允许悬空",
            "params": {"expected": [{"designator": "J1", "pin": "A6"}], "allow_extra": False},
        },
    },
    "same_name_pins": {
        "summary": "同名多引脚必须全部接入网络",
        "params": {
            "designator": "必填。器件位号",
            "pins": "必填。引脚号数组，按引脚号索引",
            "net": "选填。期望网络名；省略则只要求非悬空",
        },
        "example": {
            "id": "N-3",
            "kind": "same_name_pins",
            "description": "Type-C 两个 VBUS 引脚都必须接入 VBUS",
            "params": {"designator": "J1", "pins": ["A4B9", "B4A9"], "net": "VBUS"},
        },
    },
    "net_exists": {
        "summary": "指定网络必须存在，且成员数符合预期",
        "params": {
            "net": "必填。网络名",
            "min_members": "选填。整数，最少成员数",
            "members": "选填。字符串数组，精确成员列表，元素形如 \"U1.4\"",
        },
        "example": {
            "id": "N-4",
            "kind": "net_exists",
            "description": "GND 网络至少 8 个成员",
            "params": {"net": "GND", "min_members": 8},
        },
    },
    "net_forbidden_members": {
        "summary": "指定引脚不得接入指定原理图网络",
        "params": {"net": "必填。被限制的网络", "members": "必填。非空位号.引脚号数组"},
        "example": {"id": "N-4b", "kind": "net_forbidden_members", "description": "U1.3 不得接到 VBUS",
                    "params": {"net": "VBUS", "members": ["U1.3"]}},
    },
    "component_value": {
        "summary": "器件值必须等于设计意图",
        "params": {"designator": "必填。器件位号", "value": "必填。期望值，如 '220Ω'"},
        "example": {
            "id": "N-5",
            "kind": "component_value",
            "description": "R5 为 220Ω",
            "params": {"designator": "R5", "value": "220Ω"},
        },
    },
    "component_value_range": {
        "summary": "电阻、电容或电感的工程标称值须在设计明确要求的范围内",
        "params": {"designator": "必填。位号", "unit": "必填。ohm、F 或 H",
                   "min_si": "必填。下限，基础单位", "max_si": "必填。上限，基础单位"},
        "example": {"id": "N-5b", "kind": "component_value_range", "description": "R1 标称值 9.5–10.5 kΩ",
                    "params": {"designator": "R1", "unit": "ohm", "min_si": 9500, "max_si": 10500}},
    },
    "component_mpn_allowlist": {
        "summary": "原理图器件的厂商型号必须在设计方明确批准的型号列表中",
        "params": {"designator": "必填。位号", "allowed_mpn": "必填。一个或多个已批准的精确型号"},
        "example": {"id": "N-5c", "kind": "component_mpn_allowlist", "description": "U1 采用已批准的稳压器型号",
                    "params": {"designator": "U1", "allowed_mpn": ["TLV75533PDBVR"]}},
    },
    "component_mpn_pcb_footprint_pair": {
        "summary": "网表厂商型号和 PCB 实际封装 UUID 必须是批准清单中同一项的组合",
        "params": {"designator": "必填。位号",
                   "allowed_parts": "必填。对象数组，每项含经批准的 mpn 和明确给出的 footprint_uuid"},
        "example": {"id": "N-5d", "kind": "component_mpn_pcb_footprint_pair", "description": "U1 的料号和封装必须成对批准",
                    "params": {"designator": "U1", "allowed_parts": [
                        {"mpn": "EXAMPLE-A", "footprint_uuid": "0123456789abcdef0123456789abcdef"}]}},
    },
    "component_footprint": {
        "summary": "器件封装必须等于设计意图",
        "params": {"designator": "必填。器件位号", "footprint": "必填。期望封装，如 '0603'"},
        "example": {
            "id": "N-6",
            "kind": "component_footprint",
            "description": "R6 封装为 0603",
            "params": {"designator": "R6", "footprint": "0603"},
        },
    },
    "component_lcsc": {
        "summary": "器件必须有立创编号，且符合预期",
        "params": {
            "designator": "必填。器件位号",
            "lcsc": "选填。期望立创编号，如 'C22775'；省略则只要求编号存在",
        },
        "example": {
            "id": "N-7",
            "kind": "component_lcsc",
            "description": "U1 立创编号为 C7593",
            "params": {"designator": "U1", "lcsc": "C7593"},
        },
    },
    "all_components_lcsc": {
        "summary": "全部器件必须有立创编号",
        "params": {"exclude": "选填。位号数组，排除不参与核对的器件"},
        "example": {
            "id": "N-8",
            "kind": "all_components_lcsc",
            "description": "所有器件都有立创编号",
            "params": {"exclude": []},
        },
    },
    "component_count": {
        "summary": "器件总数必须符合预期",
        "params": {"count": "必填。整数，期望器件总数"},
        "example": {
            "id": "N-9",
            "kind": "component_count",
            "description": "共 20 个器件",
            "params": {"count": 20},
        },
    },
    "production_file": {
        "summary": "生产文件必须存在、非空、魔数正确",
        "params": {
            "file": "必填。相对 export 目录的文件名",
            "magic": "选填。'zip' / 'json'，或 4 字节十六进制魔数串（如 '504b0304'）；不填则不校验魔数",
            "min_size": "选填。整数，最小字节数",
            "min_entries": "选填。整数，压缩包内最少条目数",
            "require_layers": "选填。数组，压缩包内必须包含的层名",
        },
        "example": {
            "id": "N-10",
            "kind": "production_file",
            "description": "Gerber 压缩包格式正确",
            "params": {"file": "breath-led-gerber.zip", "magic": "504b0304", "min_entries": 5},
        },
    },
    "bom_netlist_match": {
        "summary": "BOM 与网表的器件集合必须一致",
        "params": {},
        "example": {
            "id": "N-11",
            "kind": "bom_netlist_match",
            "description": "BOM 与网表器件集合一致",
            "params": {},
        },
    },
    "cpl_netlist_match": {
        "summary": "贴片坐标文件与网表的器件集合必须一致",
        "params": {},
        "example": {
            "id": "N-12",
            "kind": "cpl_netlist_match",
            "description": "坐标文件与网表器件集合一致",
            "params": {},
        },
    },
    "bom_footprint_match": {
        "summary": "BOM 的封装必须与网表的封装一致（按尺寸码 / IC 封装族+引脚数比对）",
        "params": {
            "designators": "选填。字符串列表，只检查这些位号；缺省检查全部",
            "allow_uncomparable": "选填。布尔，默认 false；"
                                  "存在无法跨来源比较的封装时返回需人工确认而非通过",
        },
        "example": {
            "id": "N-13",
            "kind": "bom_footprint_match",
            "description": "BOM 封装与网表封装一致",
            "params": {"designators": ["R1", "R2", "C1", "U1"]},
        },
    },
    "pcb_component_footprint": {
        "summary": "PCB 上实际分配的封装必须等于设计意图（取 PCB 器件 footprint_uuid 指向的封装文档，而非器件库属性）",
        "params": {
            "designator": "必填。器件位号",
            "footprint": "必填。设计意图封装，如 '0603' / 'SOIC-8'",
            "require_library_match": "选填。布尔，默认 false；true 时额外要求板上封装与器件库属性一致",
        },
        "example": {
            "id": "P-9",
            "kind": "pcb_component_footprint",
            "description": "R6 在 PCB 上实际使用 0603 封装",
            "params": {"designator": "R6", "footprint": "0603"},
        },
    },
    "pcb_board_size": {
        "summary": "PCB 板框尺寸必须等于设计意图",
        "params": {
            "width_mm": "必填。数值，期望板宽（毫米）",
            "height_mm": "必填。数值，期望板高（毫米）",
            "tolerance_mm": "选填。数值，容差（毫米），默认 0.1",
        },
        "example": {
            "id": "P-1",
            "kind": "pcb_board_size",
            "description": "板框为 40×30mm",
            "params": {"width_mm": 40, "height_mm": 30, "tolerance_mm": 0.1},
        },
    },
    "pcb_layer_count": {
        "summary": "已启用的铜层数必须等于预期",
        "params": {"count": "必填。整数，期望铜层数（双面板为 2）"},
        "example": {
            "id": "P-2",
            "kind": "pcb_layer_count",
            "description": "双面板，2 个铜层",
            "params": {"count": 2},
        },
    },
    "pcb_net_sync": {
        "summary": "PCB 焊盘网络必须与网表一致（双向比对，检出原理图与 PCB 不同步）",
        "params": {"nets": "选填。字符串数组，限定要核对的网络名；省略则核对全部"},
        "example": {
            "id": "P-3",
            "kind": "pcb_net_sync",
            "description": "PCB 焊盘网络与网表完全一致",
            "params": {},
        },
    },
    "pcb_net_routed": {
        "summary": "从 PCB 铜几何与过孔实际跨层范围重建连通性，核对指定网络的全部焊盘",
        "params": {
            "nets": "选填。字符串数组，限定网络；省略则检查全部网络",
            "include_filled_pours": "选填。布尔，默认 false（未建模覆铜一律保守降级）；设为 true 时把已保存的实心覆铜孤岛纳入铜连通性重建",
        },
        "example": {
            "id": "P-4",
            "kind": "pcb_net_routed",
            "description": "所有网络均已布通",
            "params": {},
        },
    },
    "pcb_parse_integrity": {
        "summary": "PCB 文件解析必须完整，不得静默丢记录（守住取证层可信的前提）",
        "params": {
            "max_bad_records": "选填。数值，允许的解析失败记录数，默认 0",
            "forbid_empty_types": "选填。字符串数组，不允许出现空 body 的记录类型，如 ['POLY']",
        },
        "example": {
            "id": "P-9",
            "kind": "pcb_parse_integrity",
            "description": "PCB 解析无失败记录",
            "params": {"max_bad_records": 0},
        },
    },
    "pcb_format_crosscheck": {
        "summary": "用官方 lceda-pro format validate 交叉验证本解析器的记录数/文档数（仅结构性比对）",
        "params": {},
        "example": {
            "id": "P-10",
            "kind": "pcb_format_crosscheck",
            "description": "PCB 解析器的结构性计数与官方 format validate 一致",
            "params": {},
        },
    },
    "pcb_component_inside_board": {
        "summary": "全部焊盘中心必须落在板框内",
        "params": {"margin_mm": "选填。数值，要求距板边的最小距离（毫米），默认 0"},
        "example": {
            "id": "P-5",
            "kind": "pcb_component_inside_board",
            "description": "所有焊盘在板框内",
            "params": {"margin_mm": 0},
        },
    },
    "pcb_cpl_match": {
        "summary": "PCB 器件坐标/层/角度必须与贴片坐标文件一致",
        "params": {"tolerance_mm": "选填。数值，坐标容差（毫米），默认 0.05"},
        "example": {
            "id": "P-6",
            "kind": "pcb_cpl_match",
            "description": "PCB 器件位置与坐标文件一致",
            "params": {"tolerance_mm": 0.05},
        },
    },
    "pcb_track_width": {
        "summary": "直线走线宽度不得低于工程默认 TRACK 下限或明确给定的下限",
        "params": {
            "min_width_mm": "选填。数值，意图明确给出的最小线宽（毫米），与 use_project_rules 二选一",
            "use_project_rules": "选填。设为 true 时由引擎读取工程默认 TRACK 规则，无法确定规则时需人工确认",
            "nets": "选填。字符串数组，限定网络（常用于电源网络加宽检查）",
            "layer_ids": "选填。实际层 ID 的正整数列表，意图指定铜层时使用",
        },
        "example": {
            "id": "P-7",
            "kind": "pcb_track_width",
            "description": "直线走线满足工程默认 TRACK 最低线宽",
            "params": {"use_project_rules": True},
        },
    },
    "pcb_via_span": {
        "summary": "核对实际 PCB 过孔的起止铜层 ID 是否在设计允许范围内",
        "params": {
            "allowed_spans": "必填。设计允许的层对列表，每对给出两个不同的实际铜层 ID，不以物理层序号替代图层 ID",
            "nets": "选填。列出设计明确约束的网络，否则核查 PCB 中所有过孔",
        },
        "example": {
            "id": "P-8a", "kind": "pcb_via_span",
            "description": "CLK 的过孔只允许顶层到 Inner1（铜层 ID 1 和 15）",
            "params": {"allowed_spans": [[1, 15]], "nets": ["CLK"]},
        },
    },
    "pcb_via_size": {
        "summary": "过孔孔径与外径不得低于工艺下限",
        "params": {
            "min_hole_mm": "必填。数值，最小孔径（毫米）",
            "min_diameter_mm": "选填。数值，最小外径（毫米）",
        },
        "example": {
            "id": "P-8",
            "kind": "pcb_via_size",
            "description": "过孔孔径不小于 0.2mm",
            "params": {"min_hole_mm": 0.2, "min_diameter_mm": 0.4},
        },
    },
    "topology_path": {
        "summary": "两个端点之间必须存在仅经由指定类别器件的通路",
        "params": {
            "from": "必填。起点，{'designator': 'U2', 'pin': '7'} 或 {'net': 'N2_DC'}",
            "to": "必填。终点，格式同 from",
            "via": "必填。非空数组，允许穿越的器件类别前缀（如 'R'）或具体位号（如 'R2'）",
            "max_hops": "选填。整数，最大跳数，默认 8",
            "exclude_nets": "选填。字符串数组，不可作为中间节点的网络（常用于排除 VCC/GND）",
        },
        "example": {
            "id": "T-1",
            "kind": "topology_path",
            "description": "U2 的 DC(7脚) 与 TH(6脚) 之间必须经定时电阻相连",
            "params": {
                "from": {"designator": "U2", "pin": "7"},
                "to": {"designator": "U2", "pin": "6"},
                "via": ["R"],
                "exclude_nets": ["VCC", "GND"],
            },
        },
    },
    "topology_isolated": {
        "summary": (
            "两个端点之间不得直接短接，且不得存在经由指定类别器件的异常通路。"
            "注意：检查电源隔离时务必在 exclude_nets 排除 GND 且不要把电容 C 放进 via；"
            "若两端本就应经某电阻相连（如 555 的 TH 与 DC 经定时电阻相连），不要把 R 放进 topology_isolated 的 via，"
            "而应用 net_connectivity 确认分属不同网络并配对 topology_path(via=[\"R\"]) 核对正向电阻通路"
        ),
        "params": {
            "from": "必填。起点，{'designator': 'U2', 'pin': '7'} 或 {'net': 'N2_DC'}",
            "to": "必填。终点，格式同 from",
            "via": "必填。非空数组，禁止穿越的异常器件类别前缀或具体位号（查直流隔离常用 [\"R\", \"L\"]，勿包含对地电容 C）",
            "max_hops": "选填。整数，最大跳数，默认 8",
            "exclude_nets": "选填。字符串数组，不可作为中间节点的网络（检查隔离时建议排除 [\"GND\"]）",
            "allow_same_net": "选填。布尔，默认 false；是否允许两端本就在同一网络",
        },
        "example": {
            "id": "T-2",
            "kind": "topology_isolated",
            "description": "VBUS 与 VCC 不可混接（不得直连或经电阻/电感直流桥接）",
            "params": {
                "from": {"net": "VBUS"},
                "to": {"net": "VCC"},
                "via": ["R", "L"],
                "exclude_nets": ["GND"],
            },
        },
    },
    "pcb_pad_distance": {
        "summary": "两组焊盘之间的最小中心距必须不超过阈值（几何断言，如去耦电容距电源引脚）",
        "params": {
            "from": "必填。对象 {\"designator\": 位号} 或 {\"designator\": 位号, \"pin\": 引脚号}；省略 pin 表示取该器件的全部焊盘",
            "to": "必填。格式同 from",
            "max_mm": "必填。数值，阈值（毫米）。**阈值必须来自设计意图原文**；意图没有规定距离就不要生成这条断言（凭经验设阈值属于过度规定）",
        },
        "example": {
            "id": "P-9",
            "kind": "pcb_pad_distance",
            "description": "去耦电容 C1 距 U1 的 VCC 引脚不超过 5mm",
            "params": {
                "from": {"designator": "C1"},
                "to": {"designator": "U1", "pin": "8"},
                "max_mm": 5,
            },
        },
    },
    "power_net_supply_source": {
        "summary": "板内供电网络必须有供电来源（可追溯到供电入口网络）",
        "params": {
            "power_net": "必填。板内供电网络名，如 'VCC'",
            "entry_nets": "必填。供电入口网络数组，如 ['BAT', 'VBUS']；**必须来自设计意图**",
            "source_connectors": "选填。意图声明的供电连接器位号数组；其引脚落在 power_net 上即视为有来源",
            "via": "选填。允许穿越的无源二端器件类别或位号数组，默认 ['R', 'L']（二极管默认不允许：网表不含方向信息）",
            "max_hops": "选填。整数，默认 4",
            "exclude_nets": "选填。不可作为中间节点的网络数组，默认 ['GND']",
            "datasheet": "选填。**数据手册要点**：位号 -> {'part': 型号, 'pins': {引脚号: 功能}, 'supply_output_pins': [电源输出脚号]}；"
            "只有声明为电源输出的引脚才算来源；未声明的多引脚器件会被判为需人工确认",
        },
        "example": {
            "id": "P-10",
            "kind": "power_net_supply_source",
            "description": "板内 VCC 必须有供电来源（来自电池 BAT 或 Type-C 的 VBUS）",
            "params": {
                "power_net": "VCC",
                "entry_nets": ["BAT", "VBUS"],
                "via": ["R", "L"],
                "datasheet": {
                    "U3": {
                        "part": "TP4056",
                        "pins": {"4": "VCC", "5": "BAT", "8": "CE"},
                        "supply_output_pins": [],
                    }
                },
            },
        },
    },
    # ---- 运行时取证类断言 ----
    # 这些 kind 依赖 lceda-pro CLI 在编辑器内取证（ERC/DRC 官方结论、画布几何、
    # 物理叠层、系统库属性）。CLI 不可用或证据缺失时一律 UNVERIFIABLE，不得当作通过。
    "sch_erc_clean": {
        "summary": "原理图 ERC 不得有 error / fatalError（运行时取证，需 lceda-pro CLI）",
        "params": {
            "fail_on_warning": "选填。布尔，默认 false；true 表示连 warning 也不允许",
            "sch_name": "选填。多板工程里指定判定哪一张原理图（按图页记录的 schematic 字段精确匹配，如 'USB Display'）；缺省时全部图页参与判定",
        },
        "example": {
            "id": "R-1",
            "kind": "sch_erc_clean",
            "description": "原理图 ERC 不得有错误",
            "params": {},
        },
    },
    "sch_component_no_overlap": {
        "summary": "原理图同一图页内器件的画布包围盒不得相交（运行时取证，需 lceda-pro CLI）",
        "params": {
            "sch_name": "选填。多板工程里指定判定哪一张原理图（按图页记录的 schematic 字段精确匹配，如 'USB Display'）；缺省时全部图页参与判定",
        },
        "example": {
            "id": "R-2",
            "kind": "sch_component_no_overlap",
            "description": "原理图器件不得相互重叠",
            "params": {},
        },
    },
    "pcb_drc_gate": {
        "summary": "PCB DRC 门禁必须通过（运行时取证，需 lceda-pro CLI）",
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
        },
        "example": {
            "id": "R-3",
            "kind": "pcb_drc_gate",
            "description": "PCB DRC 门禁必须通过",
            "params": {},
        },
    },
    "pcb_drc_detailed_clean": {
        "summary": "PCB DRC 详细结果零违规，含各类别分组计数（运行时取证，需 lceda-pro CLI）",
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
        },
        "example": {
            "id": "R-4",
            "kind": "pcb_drc_detailed_clean",
            "description": "PCB DRC 各类别违规数之和必须为 0",
            "params": {},
        },
    },
    "pcb_stackup": {
        "summary": "铜层数与铜层类型序列符合物理叠层要求（运行时取证，需 lceda-pro CLI）",
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
            "copper_layers": "必填。正整数，期望的铜层数",
            "copper_types": (
                "选填。字符串数组，按 zIndex 从顶层到底层的铜层 layerType 序列，"
                '如 ["TOP", "SIGNAL", "SIGNAL", "BOTTOM"]'
            ),
        },
        "example": {
            "id": "R-5",
            "kind": "pcb_stackup",
            "description": "必须是 4 层板，叠层铜层类型依次为 TOP、SIGNAL、SIGNAL、BOTTOM",
            "params": {
                "copper_layers": 4,
                "copper_types": ["TOP", "SIGNAL", "SIGNAL", "BOTTOM"],
            },
        },
    },
    "pcb_stackup_thickness": {
        "summary": "编辑器叠层总厚或指定铜层、介质层厚度落在设计给定的毫米范围",
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
            "range_mm": "必填。正数闭区间 [最小厚度, 最大厚度]，单位毫米，须来自设计或制造规格",
            "layer_id": "选填。取自现场叠层的正整数 ID，缺省时检查叠层总厚",
        },
        "example": {"id": "R-5b", "kind": "pcb_stackup_thickness", "description": "设计要求叠层总厚为 1.50–1.70 mm",
                    "params": {"range_mm": [1.5, 1.7]}},
    },
    "pcb_diff_pair_skew": {
        "summary": "按工程已有焊盘对组的路径长度，检查差分正负线的长度差",
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
            "pad_pair_group": "必填。嘉立创工程里已定义的焊盘对组名",
            "positive_pads": "必填。正线两个实际端点，使用工程焊盘标识，例如 J1:A6",
            "negative_pads": "必填。负线两个实际端点，使用工程焊盘标识，例如 J1:A7",
            "max_skew_mm": "必填。设计意图给定的最大长度差（毫米），允许 0",
        },
        "example": {
            "id": "R-5d", "kind": "pcb_diff_pair_skew",
            "description": "明确两个端点的 USB 差分路径长度差不超过 0.10 mm",
            "params": {"pad_pair_group": "USB_PORT_A", "positive_pads": ["J1:A6", "U1:33"],
                       "negative_pads": ["J1:A7", "U1:32"], "max_skew_mm": 0.1},
        },
    },
    "pcb_track_pair_clearance": {
        "summary": "核对两个指定网络在同一铜层上的直线走线铜边间距",
        "params": {
            "nets": "必填。两个实际存在且互不相同的网络名",
            "min_clearance_mm": "必填。由设计意图明确给出的最小铜边间距（毫米）",
            "layer_ids": "选填。正整数铜层 ID 列表，省略时检查含两网直线的所有铜层",
        },
        "example": {
            "id": "P-7b", "kind": "pcb_track_pair_clearance",
            "description": "Inner1 上的 CLK1 与 CLK2 直线走线至少间隔 0.20 mm",
            "params": {"nets": ["CLK1", "CLK2"], "min_clearance_mm": 0.2, "layer_ids": [15]},
        },
    },
    "pcb_reference_plane_gap": {
        "summary": "将每条指定直线走线的中心线投影到参考层，检查已保存的面铜缺口长度",
        "params": {
            "signal_net": "必填。设计意图中明确指定的信号网络名",
            "signal_layer_id": "必填。工程的信号铜层 ID",
            "reference_net": "必填。设计意图中明确指定的参考铜网络名",
            "reference_layer_id": "必填。工程的参考铜层 ID，与信号铜层不同",
            "max_gap_mm": "必填。意图给定的单段连续缺口长度上限，毫米，可为 0。缺少明确上限时不生成",
            "track_ids": "选填。意图明确指定的实际走线图元 ID 列表。省略时检查信号层该网络的所有直线走线",
        },
        "example": {
            "id": "PCB-REF-1", "kind": "pcb_reference_plane_gap",
            "description": "顶层 USB_DP 投影到 Inner1 GND 时，每段直线的连续缺铜长度不得超过 0.3 mm",
            "params": {"signal_net": "USB_DP", "signal_layer_id": 1, "reference_net": "GND",
                       "reference_layer_id": 15, "max_gap_mm": 0.3},
        },
    },
    "pcb_return_via_proximity": {
        "summary": "检查指定信号网络的换层过孔附近是否存在桥接指定参考铜层的回流过孔",
        "params": {
            "signal_net": "必填。需要检查换层回流的信号网络名",
            "reference_net": "必填。回流参考网络名（如 GND），与 signal_net 不同",
            "reference_layer_ids": "必填。回流过孔必须同时接触的铜层 ID 列表（至少两个互不相同的正整数）",
            "max_distance_mm": "必填。意图给定的信号过孔到最近有效回流过孔的中心距上限，毫米，正数",
            "via_ids": "选填。意图明确指定的信号过孔图元 ID 列表。省略时检查该信号网络的全部过孔",
        },
        "example": {
            "id": "PCB-RET-1", "kind": "pcb_return_via_proximity",
            "description": "USB_DP 过孔 2.0 mm 内必须有桥接 Inner1 与 Inner2 的 GND 回流过孔",
            "params": {"signal_net": "USB_DP", "reference_net": "GND", "reference_layer_ids": [15, 16],
                       "max_distance_mm": 2.0},
        },
    },
    "pcb_diff_pair_via_symmetry": {
        "summary": "检查差分对正负网络的换层过孔数量对称、一一配对距离以及钻孔跨层一致性",
        "params": {
            "positive_net": "必填。差分正线网络名",
            "negative_net": "必填。差分负线网络名，与 positive_net 不同",
            "max_pair_distance_mm": "必填。意图给定的配对正负换层过孔中心距上限，毫米，正数",
            "max_vias_per_net": "选填。单边允许的最大换层过孔数（非负整数）",
            "require_same_span": "选填。布尔值，默认 true，要求配对过孔的钻孔跨层与可接触铜层完全一致",
        },
        "example": {
            "id": "PCB-DPV-1", "kind": "pcb_diff_pair_via_symmetry",
            "description": "USB_DP 与 USB_DM 换层过孔须成对对称，配对间距不超过 1.0 mm 且跨层一致",
            "params": {"positive_net": "USB_DP", "negative_net": "USB_DM", "max_pair_distance_mm": 1.0,
                       "max_vias_per_net": 2, "require_same_span": True},
        },
    },
    "pcb_copper_edge_clearance": {
        "summary": "检查焊盘、过孔和直线走线的铜边到板框多边形的最小安全净距",
        "params": {
            "min_clearance_mm": "必填。意图或制板规范给定的最小板边铜距，毫米，正数",
            "include": "选填。检查范围列表，元素仅限 pads、vias、tracks，默认三类全查",
            "nets": "选填。只检查指定网络的铜皮图元",
            "exclude_designators": "选填。允许贴边或越边的器件位号（如板边 Type-C 连接器 J1）",
            "layer_ids": "选填。只检查指定铜层 ID 的铜皮图元",
        },
        "example": {
            "id": "PCB-EDGE-1", "kind": "pcb_copper_edge_clearance",
            "description": "除板边连接器 J1 外，所有铜皮边缘距板框至少 0.3 mm",
            "params": {"min_clearance_mm": 0.3, "exclude_designators": ["J1"]},
        },
    },
    "pcb_via_annular_ring": {
        "summary": "检查 PCB 过孔最小焊环宽度（(外径 - 孔径) / 2 >= min_ring_mm），防止制板破孔",
        "params": {
            "min_ring_mm": "必填。意图或板厂工艺要求的最小过孔焊环宽度，毫米，正数",
            "nets": "选填。只检查指定网络的过孔",
            "layer_ids": "选填。只检查接触指定铜层 ID 的过孔",
        },
        "example": {
            "id": "PCB-RING-1", "kind": "pcb_via_annular_ring",
            "description": "全板过孔焊环宽度不小于 0.10 mm",
            "params": {"min_ring_mm": 0.1},
        },
    },
    "pcb_net_length_window": {
        "summary": "检查指定网络的 PCB 直线走线总长是否落在设计允许的 [min_mm, max_mm] 区间内",
        "params": {
            "net": "必填。需要检查总长的网络名",
            "range_mm": "必填。允许的总长闭区间 [min_mm, max_mm]（毫米，0 <= min <= max 且 max > 0）",
            "layer_ids": "选填。只统计指定铜层 ID 上的直线走线",
        },
        "example": {
            "id": "PCB-LEN-1", "kind": "pcb_net_length_window",
            "description": "晶振网络 XTAL_IN 直线走线总长不超过 15 mm",
            "params": {"net": "XTAL_IN", "range_mm": [0, 15.0]},
        },
    },
    "pcb_diff_pair_length_match": {
        "summary": "按 PCB 源码直线走线总长核对差分正负网络的等长偏差（无需焊盘对组）",
        "params": {
            "positive_net": "必填。差分正线网络名",
            "negative_net": "必填。差分负线网络名，与 positive_net 不同",
            "max_skew_mm": "必填。设计意图允许的最大总长差（毫米，非负）",
            "layer_ids": "选填。只统计指定铜层 ID 上的直线走线",
        },
        "example": {
            "id": "PCB-DPLEN-1", "kind": "pcb_diff_pair_length_match",
            "description": "PCIE_TX_P 与 PCIE_TX_N 的直线走线总长差不超过 0.25 mm",
            "params": {"positive_net": "PCIE_TX_P", "negative_net": "PCIE_TX_N", "max_skew_mm": 0.25},
        },
    },
    "pcb_via_stub_max": {
        "summary": "结合多层板物理叠层厚度与钻孔跨层，检查高速信号过孔的未使用孔壁残桩长度（stub）",
        "params": {
            "net": "必填。需要检查残桩的高速信号网络名",
            "max_stub_mm": "必填。允许的最大过孔残桩长度（毫米，非负）",
            "via_ids": "选填。限定检查的过孔图元 ID 列表",
        },
        "example": {
            "id": "PCB-STUB-1", "kind": "pcb_via_stub_max",
            "description": "六层板高速网络 HS_P 的过孔残桩不得超过 0.30 mm",
            "params": {"net": "HS_P", "max_stub_mm": 0.3},
        },
    },
    "pcb_signal_layer_reference_adjacent": {
        "summary": "检查多层板物理叠层中指定信号层是否紧邻允许参考网络的完整平面层，且介质间距不超限",
        "params": {
            "signal_layer_ids": "必填。需要核对的高速信号铜层 ID 列表",
            "reference_nets": "必填。允许作为紧邻参考平面的网络名列表（如 [\"GND\"]）",
            "max_dielectric_mm": "选填。信号层到紧邻参考平面的最大介质厚度（毫米，正数）",
        },
        "example": {
            "id": "PCB-ADJ-1", "kind": "pcb_signal_layer_reference_adjacent",
            "description": "六层板 Inner2 与 Inner3 高速信号层须紧邻 GND 平面且介质 <= 0.25 mm",
            "params": {"signal_layer_ids": [16, 17], "reference_nets": ["GND"], "max_dielectric_mm": 0.25},
        },
    },
    "pcb_via_track_clearance": {
        "summary": "按过孔实际可接触铜层检查指定网络过孔与另一网络同层直线走线的铜边净距（尊重盲埋孔跨层）",
        "params": {
            "via_net": "必填。过孔所属网络名",
            "track_net": "必填。走线所属网络名，与 via_net 不同",
            "min_clearance_mm": "必填。设计意图给定的最小铜边净距（毫米，正数）",
            "layer_ids": "选填。只检查指定铜层 ID",
        },
        "example": {
            "id": "PCB-VTC-1", "kind": "pcb_via_track_clearance",
            "description": "Inner2 上 GND 过孔与 HS_P 走线的铜边净距不小于 0.20 mm",
            "params": {"via_net": "GND", "track_net": "HS_P", "min_clearance_mm": 0.2, "layer_ids": [16]},
        },
    },
    "pcb_parallel_crosstalk_3w": {
        "summary": "检查两网络同层平行走线的 3W（或指定倍数）串扰间距规则，忽略短于 min_parallel_run_mm 的短交叠",
        "params": {
            "nets": "必填。两个不同的网络名",
            "min_parallel_run_mm": "必填。触发 3W 规则的最小平行重叠长度（毫米，正数）",
            "min_center_w_factor": "选填。中心距/最大线宽倍数，默认 3.0（即 3W 规则）",
            "max_angle_deg": "选填。平行夹角容差（度，0~45），默认 5.0",
            "layer_ids": "选填。只检查指定铜层 ID",
        },
        "example": {
            "id": "PCB-3W-1", "kind": "pcb_parallel_crosstalk_3w",
            "description": "Inner2 上 CLK 与 DATA 平行超过 2.0 mm 时中心距须 >= 3W",
            "params": {"nets": ["CLK", "DATA"], "min_parallel_run_mm": 2.0, "min_center_w_factor": 3.0, "layer_ids": [16]},
        },
    },
    "pcb_diff_pair_coupling_and_split": {
        "summary": "检查差分对内平行耦合间距是否落在设计区间，并可选同步核对双线是否跨越指定参考平面分割缺口",
        "params": {
            "positive_net": "必填。差分正线网络名",
            "negative_net": "必填。差分负线网络名",
            "gap_range_mm": "必填。允许的差分对内铜边耦合间距闭区间 [min_mm, max_mm]",
            "min_parallel_run_mm": "选填。纳入耦合检查的最小平行长度，默认 1.0 mm",
            "layer_ids": "选填。只检查指定铜层 ID",
            "reference_net": "选填。与 reference_layer_id 成对给出，同步检查参考平面跨分割",
            "reference_layer_id": "选填。参考平面铜层 ID",
            "max_split_gap_mm": "选填。允许的最大参考面连续缺口（毫米），默认 0.25",
        },
        "example": {
            "id": "PCB-DPC-1", "kind": "pcb_diff_pair_coupling_and_split",
            "description": "Inner2 上 HS_P/HS_N 对内耦合间距须在 0.12–0.25 mm 内，且不跨越 Inner1 GND 分割",
            "params": {
                "positive_net": "HS_P", "negative_net": "HS_N", "gap_range_mm": [0.12, 0.25],
                "layer_ids": [16], "reference_net": "GND", "reference_layer_id": 15, "max_split_gap_mm": 0.2,
            },
        },
    },
    "pcb_power_via_array": {
        "summary": "检查电源网络跨指定铜层的过孔阵列数量与载流预算（尊重盲埋孔跨层与隐藏内层焊盘）",
        "params": {
            "net": "必填。电源网络名",
            "required_layer_ids": "必填。每个合格过孔必须同时接触的铜层 ID 列表（至少两个）",
            "min_via_count": "必填。最少合格过孔数量（正整数）",
            "min_hole_mm": "选填。单孔最小钻孔直径（毫米）",
            "around_designator": "选填。与 radius_mm 成对给出，仅统计该器件附近区域过孔",
            "radius_mm": "选填。统计半径（毫米）",
            "current_per_via_a": "选填。与 min_total_current_a 成对给出，单孔载流预算（A）",
            "min_total_current_a": "选填。过孔阵列总载流要求（A）",
        },
        "example": {
            "id": "PCB-PVIA-1", "kind": "pcb_power_via_array",
            "description": "VCC_3V3 在顶层到 Inner3 电源平面间至少有 6 个载流过孔（>= 3.0 A）",
            "params": {
                "net": "VCC_3V3", "required_layer_ids": [1, 17], "min_via_count": 6,
                "current_per_via_a": 0.5, "min_total_current_a": 3.0,
            },
        },
    },
    "pcb_silkscreen_pin1_marker": {
        "summary": "检查指定器件对应丝印层的位号可见性与 1 脚 / 极性丝印标识",
        "params": {
            "designators": "必填。需要核对的器件位号列表",
            "require_refdes_visible": "选填。是否要求位号丝印可见且位于对应丝印层，默认 true",
            "require_pin1_marker": "选填。是否要求 1 脚/极性焊盘附近有丝印标识，默认 true",
            "marker_max_distance_mm": "选填。1 脚焊盘到最近丝印标记的最大距离（毫米），默认 2.5",
            "marker_max_span_mm": "选填。排除大型外形框的最大标记跨度（毫米），默认 3.0",
            "pin1_name": "选填。指定作为 1 脚/极性的引脚号，默认优先 1/A/K/+",
        },
        "example": {
            "id": "PCB-SILK-1", "kind": "pcb_silkscreen_pin1_marker",
            "description": "U1 与 J1 须有可见丝印位号及距 1 脚 <= 2.5 mm 的丝印极性标识",
            "params": {"designators": ["U1", "J1"], "marker_max_distance_mm": 2.5},
        },
    },
    "pcb_testpoint_coverage": {
        "summary": "检查关键网络的测试点（DFT）覆盖率（识别 TP 前缀器件或满足直径要求的外层测试焊盘）",
        "params": {
            "required_nets": "必填。需要测试点覆盖的网络名列表",
            "min_coverage_ratio": "选填。最低覆盖率 (0, 1.0]，默认 1.0",
            "min_per_net": "选填。每个网络最少测试点数，默认 1",
            "tp_prefixes": "选填。测试点位号前缀列表，默认 [\"TP\"]",
            "allow_outer_pad_diameter_mm": "选填。允许直接探针探测的外层焊盘最小直径（毫米）",
            "required_side": "选填。测试点允许所在面：TOP / BOTTOM / ANY，默认 ANY",
        },
        "example": {
            "id": "PCB-TP-1", "kind": "pcb_testpoint_coverage",
            "description": "电源与高速关键网络测试点覆盖率须达 100%",
            "params": {"required_nets": ["VCC_3V3", "GND", "HS_P", "HS_N"], "min_coverage_ratio": 1.0},
        },
    },
    "pcb_thermal_via_array": {
        "summary": "检查功率/QFN 器件热焊盘下的散热过孔数量、导热跨层与防漏锡孔径区间",
        "params": {
            "designator": "必填。功率器件位号",
            "thermal_net": "必填。热焊盘与散热过孔网络名（如 GND）",
            "min_via_count": "必填。热焊盘下最少合格散热过孔数",
            "thermal_pad_pin": "选填。热焊盘引脚号（如 EP/9）；省略时取该器件上接 thermal_net 的最大焊盘",
            "required_layer_ids": "选填。散热过孔须桥接的铜层 ID，默认 [1, 2]",
            "pad_margin_mm": "选填。热焊盘区域容差外扩（毫米），默认 0.15",
            "min_hole_mm": "选填。散热过孔最小孔径（毫米）",
            "max_hole_mm": "选填。散热过孔最大孔径（毫米，防回流焊漏锡）",
        },
        "example": {
            "id": "PCB-THRM-1", "kind": "pcb_thermal_via_array",
            "description": "U1 的 GND 热焊盘下须至少有 4 个顶到底散热过孔且孔径 <= 0.35 mm",
            "params": {"designator": "U1", "thermal_net": "GND", "min_via_count": 4, "max_hole_mm": 0.35},
        },
    },
    "pcb_keepout_zone_clear": {
        "summary": "检查 PCB 禁布区（PROHIBIT REGION 或显式声明区域）内是否严禁存在器件、过孔、走线或覆铜",
        "params": {
            "zone_names": "选填。筛选工程内 PROHIBIT REGION 禁布区名称列表（查工程自带禁布区时只填此项，省略 zones）",
            "zones": "选填。仅用于自定义矩形坐标区域 [{name, x_min_mm, y_min_mm, x_max_mm, y_max_mm, layer_ids, prohibit}]（无坐标时不要传）",
            "prohibit_types": "选填。强制检查的禁止图元类型（COMPONENT/VIA/TRACK/COPPER/FILL/PLANE）",
            "exempt_nets": "选填。豁免网络列表",
            "exempt_designators": "选填。豁免器件位号列表",
        },
        "example": {
            "id": "PCB-KO-1", "kind": "pcb_keepout_zone_clear",
            "description": "天线禁布区 ANT_KEEPOUT 内严禁放置器件、走线、过孔与覆铜",
            "params": {"zone_names": ["ANT_KEEPOUT"]},
        },
    },
    "pull_resistor_present": {
        "summary": "检查指定信号网络是否各经电阻连接至指定电源/地轨（上拉/下拉），并可选核对阻值窗口",
        "params": {
            "nets": "必填。需要上下拉保护的信号网络列表",
            "rail_net": "必填。上拉目标电源网（如 3V3）或下拉目标地网（GND）",
            "value_range_ohm": "选填。允许的阻值闭区间 [min_ohm, max_ohm]",
            "resistor_prefixes": "选填。电阻位号前缀列表，默认 [\"R\"]",
        },
        "example": {
            "id": "CKT-PULL-1", "kind": "pull_resistor_present",
            "description": "I2C_SCL 与 I2C_SDA 须各经 1k–10kΩ 上拉电阻接至 3V3",
            "params": {"nets": ["I2C_SCL", "I2C_SDA"], "rail_net": "3V3", "value_range_ohm": [1000, 10000]},
        },
    },
    "decoupling_cap_present": {
        "summary": "检查目标 IC 电源引脚是否配备跨接电源/地的去耦电容、容值是否在窗，并可选校核 PCB 距离",
        "params": {
            "designator": "必填。目标 IC 位号",
            "power_pin": "必填。目标电源引脚号",
            "power_net": "必填。电源网络名",
            "gnd_net": "必填。参考地网络名",
            "min_cap_count": "选填。最少去耦电容数量，默认 1",
            "cap_range_f": "选填。容值闭区间 [min_f, max_f]（单位法拉，如 100nF=[8e-8,1.2e-7]）",
            "max_distance_mm": "选填。PCB 上电容焊盘到该 IC 电源焊盘的最大中心距（毫米）",
        },
        "example": {
            "id": "CKT-DEC-1", "kind": "decoupling_cap_present",
            "description": "U1.8(3V3) 须配有至少 1 颗 100nF 对地去耦电容且距焊盘 <= 5 mm",
            "params": {
                "designator": "U1", "power_pin": "8", "power_net": "3V3", "gnd_net": "GND",
                "cap_range_f": [8e-8, 1.2e-7], "max_distance_mm": 5.0,
            },
        },
    },
    "esd_tvs_protection_present": {
        "summary": "检查外部接口信号网络是否接入带参考地的 ESD/TVS 保护器件，并可选核对距接口连接器的 PCB 距离",
        "params": {
            "nets": "必填。需防护的外部接口信号网络列表",
            "gnd_net": "必填。ESD 泄放地网络名",
            "esd_designators": "选填。显式指定 ESD/TVS 器件位号列表",
            "esd_prefixes": "选填。ESD 器件位号前缀，默认 [\"D\", \"TVS\", \"ESD\", \"U\"]",
            "connector_designator": "选填。与 max_distance_mm 成对，接口连接器位号",
            "max_distance_mm": "选填。ESD 器件距连接器的最大距离（毫米）",
        },
        "example": {
            "id": "CKT-ESD-1", "kind": "esd_tvs_protection_present",
            "description": "USB_DP / USB_DM 须接至对地 TVS 保护且距连接器 J1 <= 10 mm",
            "params": {
                "nets": ["USB_DP", "USB_DM"], "gnd_net": "GND",
                "esd_designators": ["D1"], "connector_designator": "J1", "max_distance_mm": 10.0,
            },
        },
    },
    "voltage_divider_ratio": {
        "summary": "检查 feedback/采样分压网络 input_net→mid_net→gnd_net 的等效分压比与反推输出电压区间",
        "params": {
            "input_net": "必填。分压上端输入/输出电压网络名",
            "mid_net": "必填。分压中点（如 FB / ADC_IN）网络名",
            "gnd_net": "必填。分压下端参考地网络名",
            "ratio_range": "选填。分压比 R_bot/(R_top+R_bot) 允许闭区间 [min, max]",
            "vref_v": "选填。与 expected_vout_range_v 成对，稳压器基准电压（V）",
            "expected_vout_range_v": "选填。按 Vref*(1+R_top/R_bot) 反推的输出电压目标区间 [min_v, max_v]",
        },
        "example": {
            "id": "CKT-DIV-1", "kind": "voltage_divider_ratio",
            "description": "DC-DC 反馈分压网络（Vref=0.8V）须将 VOUT 设定在 3.25–3.35 V",
            "params": {
                "input_net": "VOUT_3V3", "mid_net": "FB", "gnd_net": "GND",
                "vref_v": 0.8, "expected_vout_range_v": [3.25, 3.35],
            },
        },
    },
    "crystal_load_network": {
        "summary": "检查晶振两端负载电容完整性、容值与对称性，并可选校验连至 MCU 及 PCB 距离",
        "params": {
            "crystal_designator": "必填。晶振位号（如 Y1）",
            "pin_a": "必填。晶振第一信号脚号",
            "pin_b": "必填。晶振第二信号脚号",
            "gnd_net": "必填。参考地网络名",
            "cap_range_f": "选填。负载电容容值闭区间 [min_f, max_f]",
            "max_cap_mismatch_pct": "选填。两侧负载电容最大允许偏差百分比（如 5.0）",
            "mcu_designator": "选填。主控芯片位号（同时校核晶振两端是否连到 MCU）",
            "max_distance_mm": "选填。PCB 上晶振距 MCU 的最大中心距（毫米）",
        },
        "example": {
            "id": "CKT-XTAL-1", "kind": "crystal_load_network",
            "description": "Y1 晶振两端各接 18–22 pF 对称负载电容至 GND 且接入 U1",
            "params": {
                "crystal_designator": "Y1", "pin_a": "1", "pin_b": "3", "gnd_net": "GND",
                "cap_range_f": [1.8e-11, 2.2e-11], "max_cap_mismatch_pct": 5.0, "mcu_designator": "U1",
            },
        },
    },
    "uart_tx_rx_crossover": {
        "summary": "检查两器件间 UART TX↔RX 是否正确交叉互连，拦截 TX-TX/RX-RX 直连反接与短接",
        "params": {
            "device_a": "必填。对象 {designator, tx_pin, rx_pin}",
            "device_b": "必填。对象 {designator, tx_pin, rx_pin}",
            "allow_series_resistor": "选填。是否允许中间串联单颗阻尼电阻，默认 true",
        },
        "example": {
            "id": "BUS-UART-1", "kind": "uart_tx_rx_crossover",
            "description": "MCU U1 与 USB 转串口 U2 的 UART TX/RX 须交叉互连",
            "params": {
                "device_a": {"designator": "U1", "tx_pin": "9", "rx_pin": "10"},
                "device_b": {"designator": "U2", "tx_pin": "2", "rx_pin": "3"},
            },
        },
    },
    "spi_bus_integrity": {
        "summary": "检查 SPI 主从机 SCK/MOSI/MISO 四线连通以及各从机片选 CS 非悬空且互不冲突",
        "params": {
            "master": "必填。对象 {designator, sck_pin, mosi_pin, miso_pin}",
            "slaves": "必填。对象数组，每项 {designator, sck_pin, mosi_pin, miso_pin, cs_pin}",
            "require_unique_cs": "选填。是否要求每颗从机使用独立 CS 网络，默认 true",
        },
        "example": {
            "id": "BUS-SPI-1", "kind": "spi_bus_integrity",
            "description": "U1 与 Flash U2、传感器 U3 的 SPI 四线连通且各自使用独立 CS",
            "params": {
                "master": {"designator": "U1", "sck_pin": "1", "mosi_pin": "2", "miso_pin": "3"},
                "slaves": [
                    {"designator": "U2", "sck_pin": "6", "mosi_pin": "5", "miso_pin": "2", "cs_pin": "1"},
                    {"designator": "U3", "sck_pin": "4", "mosi_pin": "6", "miso_pin": "7", "cs_pin": "8"},
                ],
            },
        },
    },
    "polarized_component_orientation": {
        "summary": "检查极性器件（电解电容/钽电容/二极管/LED/TVS）正负极接向，防止反接上电损坏",
        "params": {
            "components": "必填。数组，每项 {designator, positive_pin, negative_pin, higher_net, lower_net, mode(forward|reverse_bias)}",
        },
        "example": {
            "id": "PWR-POL-1", "kind": "polarized_component_orientation",
            "description": "电解电容 C1 正极接 5V 负极接 GND，保护 TVS D1 反向钳位接法正确",
            "params": {
                "components": [
                    {"designator": "C1", "positive_pin": "1", "negative_pin": "2", "higher_net": "5V", "lower_net": "GND", "mode": "forward"},
                    {"designator": "D1", "positive_pin": "2", "negative_pin": "1", "higher_net": "5V", "lower_net": "GND", "mode": "reverse_bias"},
                ]
            },
        },
    },
    "net_no_short_between_rails": {
        "summary": "检查多个声明的电源/地网络之间不存在未授权的零欧姆/低阻桥接短接",
        "params": {
            "rails": "必填。需保持电气隔离的电源/地网络名列表（至少 2 个）",
            "allow_bridge_designators": "选填。明确授权用于单点桥接的磁珠/跳线位号列表",
            "check_zero_ohm_resistors": "选填。是否拦截 <= 0.5Ω 零欧短接件，默认 true",
        },
        "example": {
            "id": "PWR-ISO-1", "kind": "net_no_short_between_rails",
            "description": "VBUS_5V / 3V3 / 1V8 / GND 之间不得存在未授权零欧短接",
            "params": {"rails": ["VBUS_5V", "3V3", "1V8", "GND"]},
        },
    },
    "pcb_component_courtyard_clearance": {
        "summary": "检查同面 PCB 器件焊盘外包络（Courtyard）最小间距，防止 SMT 贴片机械碰撞",
        "params": {
            "min_clearance_mm": "必填。同面相邻器件外包络最小净距（毫米，正数）",
            "courtyard_margin_mm": "选填。焊盘外扩丝印/本体余量（毫米），默认 0",
            "exclude_designators": "选填。豁免器件位号列表",
            "designators": "选填。仅检查指定器件集合",
        },
        "example": {
            "id": "DFM-CY-1", "kind": "pcb_component_courtyard_clearance",
            "description": "所有同面器件焊盘外包络间距至少 0.25 mm",
            "params": {"min_clearance_mm": 0.25},
        },
    },
    "pcb_via_in_pad_check": {
        "summary": "检查贴片 SMD 焊盘内是否违规存在盘中孔（Via-in-Pad，防止回流焊漏锡/立碑）",
        "params": {
            "min_edge_clearance_mm": "选填。过孔中心到 SMD 焊盘边缘的最小退让距离（毫米），默认 0",
            "allow_designators": "选填。允许盘中孔的器件位号（如已订购树脂塞孔的 BGA/散热焊盘器件）",
            "allow_nets": "选填。允许盘中孔的网络（如 GND 散热焊盘）",
        },
        "example": {
            "id": "DFM-VIP-1", "kind": "pcb_via_in_pad_check",
            "description": "除 GND 散热焊盘外，所有贴片焊盘禁止盘中孔",
            "params": {"allow_nets": ["GND"]},
        },
    },
    "pcb_mounting_hole_clearance": {
        "summary": "检查安装孔螺帽净空半径内是否存在违规器件/走线/过孔，并可选校验距板边最小距离",
        "params": {
            "designators": "选填。安装孔位号列表（与 min_hole_mm 至少填其一）",
            "min_hole_mm": "选填。按钻孔直径自动识别安装孔的最小孔径（毫米，如 2.5）",
            "keepout_radius_mm": "必填。螺帽/铜柱净空半径（毫米，如 M3 为 3.2）",
            "min_board_edge_mm": "选填。安装孔中心到板边的最小安全距离（毫米）",
            "exempt_nets": "选填。允许接入金属螺柱的接地网络（如 GND）",
        },
        "example": {
            "id": "DFM-MH-1", "kind": "pcb_mounting_hole_clearance",
            "description": "安装孔 H1–H4 半径 3.2 mm 螺帽区内禁放器件与非 GND 铜皮，距板边 >= 3.0 mm",
            "params": {"designators": ["H1", "H2", "H3", "H4"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0, "exempt_nets": ["GND"]},
        },
    },
    "pcb_acid_trap_acute_angle": {
        "summary": "检查同网同层走线交汇内夹角，拦截低于 min_angle_deg（默认 85°）的锐角酸陷阱",
        "params": {
            "min_angle_deg": "选填。允许的最小走线交汇内角（度，默认 85.0）",
            "nets": "选填。仅检查指定网络",
            "layer_ids": "选填。仅检查指定铜层 ID",
        },
        "example": {
            "id": "DFM-ACID-1", "kind": "pcb_acid_trap_acute_angle",
            "description": "全板同网走线交汇不得出现 < 85° 的锐角酸陷阱",
            "params": {"min_angle_deg": 85.0},
        },
    },
    "pcb_trace_current_capacity": {
        "summary": "按 IPC-2221 载流公式（区分内外层与铜厚/温升）校验指定电源网络的走线载流线宽",
        "params": {
            "net": "必填。电源网络名",
            "current_a": "必填。设计工作电流（安培，正数）",
            "copper_oz": "选填。铜厚（oz），默认 1.0",
            "temp_rise_c": "选填。允许温升（℃），默认 10.0",
            "layer_ids": "选填。仅检查指定铜层 ID",
        },
        "example": {
            "id": "PWR-CUR-1", "kind": "pcb_trace_current_capacity",
            "description": "VBUS_5V 走线须满足 2.0 A / 1 oz / ΔT=10℃ 的 IPC-2221 载流线宽",
            "params": {"net": "VBUS_5V", "current_a": 2.0, "copper_oz": 1.0, "temp_rise_c": 10.0},
        },
    },
    "bom_dnp_and_value_sanity": {
        "summary": "检查 BOM 是否存在重复位号、未编号 ?/TBD 占位符、缺失值/封装、DNP 一致性与物料种类上限",
        "params": {
            "forbid_dnp": "选填。是否禁止出现 DNP/不贴项，默认 false",
            "expected_dnp": "选填。期望的 DNP 位号列表",
            "require_value": "选填。非 DNP 行是否必须有有效 Value，默认 true",
            "require_footprint": "选填。非 DNP 行是否必须有有效 Footprint，默认 true",
            "max_unique_parts": "选填。允许的最大 BOM 物料种类行数",
        },
        "example": {
            "id": "PROD-BOM-1", "kind": "bom_dnp_and_value_sanity",
            "description": "BOM 无重复位号、无空值/空封装且无未声明 DNP",
            "params": {"forbid_dnp": True, "require_value": True, "require_footprint": True},
        },
    },
    "usb_cc_and_vbus_protection": {
        "summary": "检查 Type-C 的 CC1/CC2 必须分属独立网络并各自经独立下拉电阻（默认 5.1kΩ±10%）接地，严禁共用单颗电阻；可选核对 VBUS 去耦电容",
        "params": {
            "connector": "必填。Type-C 连接器位号（如 J1）",
            "cc1_pin": "必填。CC1 引脚号（如 A5）",
            "cc2_pin": "必填。CC2 引脚号（如 B5）",
            "gnd_net": "选填。地网络名，默认 GND",
            "cc_resistor_range_ohm": "选填。CC 下拉阻值闭区间 [min_ohm, max_ohm]，默认 [4590, 5610]",
            "vbus_net": "选填。VBUS 网络名",
            "require_vbus_cap": "选填。是否要求 VBUS 对地去耦电容，默认 false",
        },
        "example": {
            "id": "USB-CC-1", "kind": "usb_cc_and_vbus_protection",
            "description": "J1 的 CC1/CC2 必须各自接独立 5.1kΩ 下拉电阻且 VBUS 有去耦电容",
            "params": {"connector": "J1", "cc1_pin": "A5", "cc2_pin": "B5", "vbus_net": "VBUS", "require_vbus_cap": True},
        },
    },
    "can_rs485_termination_present": {
        "summary": "检查 CAN / RS-485 差分总线是否跨接标准终端匹配电阻（默认 120Ω±10%）或分裂终端（2×60Ω + 中心电容接地）",
        "params": {
            "net_p": "必填。差分正总线名（如 CAN_H / RS485_A）",
            "net_n": "必填。差分负总线名（如 CAN_L / RS485_B）",
            "resistor_range_ohm": "选填。终端阻值区间 [min_ohm, max_ohm]，默认 [108, 132]",
            "allow_split_termination": "选填。是否接受分裂终端，默认 true",
            "gnd_net": "选填。分裂终端中心电容接地网络，默认 GND",
        },
        "example": {
            "id": "BUS-CAN-1", "kind": "can_rs485_termination_present",
            "description": "CAN_H 与 CAN_L 之间须跨接 120Ω 终端匹配电阻",
            "params": {"net_p": "CAN_H", "net_n": "CAN_L"},
        },
    },
    "reset_rc_and_boot_strap": {
        "summary": "检查 MCU 复位引脚（NRST）的上拉电阻与对地滤波电容，以及 BOOT 启动配置引脚确定电平（不得悬空）",
        "params": {
            "mcu": "必填。MCU 位号（如 U1）",
            "reset_pin": "必填。复位引脚号",
            "vcc_net": "必填。上拉电源网络名",
            "gnd_net": "必填。地网络名",
            "pullup_range_ohm": "选填。复位上拉阻值区间 [min_ohm, max_ohm]",
            "cap_range_f": "选填。复位滤波电容容值区间 [min_f, max_f]",
            "boot_pins": "选填。启动引脚配置列表 [{pin, target_net, via_resistor?}]",
        },
        "example": {
            "id": "MCU-RST-1", "kind": "reset_rc_and_boot_strap",
            "description": "U1 复位脚配 10kΩ 上拉与 100nF 对地电容，BOOT0 经电阻下拉到 GND",
            "params": {"mcu": "U1", "reset_pin": "7", "vcc_net": "3V3", "gnd_net": "GND", "boot_pins": [{"pin": "44", "target_net": "GND", "via_resistor": True}]},
        },
    },
    "current_sense_kelvin_and_shunt": {
        "summary": "检查检流电阻（Shunt）阻值窗口以及两端到检流放大器/ADC 差分采样脚的独立连通性（防短路或漏接）",
        "params": {
            "shunt": "必填。检流电阻位号（如 R_SHUNT）",
            "amp": "必填。检流放大器/ADC 位号",
            "sense_plus_pin": "必填。差分采样正输入引脚号",
            "sense_minus_pin": "必填。差分采样负输入引脚号",
            "shunt_range_ohm": "选填。检流阻值闭区间 [min_ohm, max_ohm]",
            "allow_series_filter": "选填。是否允许串接滤波电阻，默认 true",
        },
        "example": {
            "id": "ANA-CS-1", "kind": "current_sense_kelvin_and_shunt",
            "description": "检流电阻 R10（50mΩ）两端分别接入放大器 U4 的 IN+/IN- 差分采样引脚",
            "params": {"shunt": "R10", "amp": "U4", "sense_plus_pin": "3", "sense_minus_pin": "4", "shunt_range_ohm": [0.04, 0.06]},
        },
    },
    "ldo_buck_in_out_caps": {
        "summary": "检查 LDO / Buck 电源芯片的输入与输出对地稳压电容、容值窗口、使能脚 EN 不悬空及可选 PCB 物理距离上限",
        "params": {
            "regulator": "必填。电源芯片位号（如 U1）",
            "vin_net": "必填。输入电源网络名",
            "vout_net": "必填。输出电源网络名",
            "gnd_net": "必填。地网络名",
            "vin_cap_range_f": "选填。输入电容容值区间 [min_f, max_f]",
            "vout_cap_range_f": "选填。输出电容容值区间 [min_f, max_f]",
            "en_pin": "选填。芯片使能引脚号（校验非悬空）",
            "max_distance_mm": "选填。输入/输出电容距芯片焊盘的最大中心距（毫米）",
        },
        "example": {
            "id": "PWR-LDO-1", "kind": "ldo_buck_in_out_caps",
            "description": "LDO U1 的 5V 输入与 3V3 输出均须配对地电容且距芯片 <= 12mm",
            "params": {"regulator": "U1", "vin_net": "VBUS", "vout_net": "3V3", "gnd_net": "GND", "max_distance_mm": 12.0},
        },
    },
    "pcb_creepage_hv_clearance": {
        "summary": "检查高压网络与低压/安全网络之间任意铜图元（走线/圆弧/焊盘/过孔）的最小安规铜边净距",
        "params": {
            "hv_nets": "必填。高压网络名列表（如 [\"AC_L\", \"AC_N\"]）",
            "lv_nets": "选填。低压/安全网络名列表（省略则与其余全部异网比对）",
            "min_clearance_mm": "必填。最小安规净距下限（毫米，正数）",
            "layer_ids": "选填。限定铜层 ID 列表",
        },
        "example": {
            "id": "PCB-HV-1", "kind": "pcb_creepage_hv_clearance",
            "description": "高压母线 HV_BUS 与低压地 GND 之间最小铜边安规净距 >= 2.5 mm",
            "params": {"hv_nets": ["HV_BUS"], "lv_nets": ["GND"], "min_clearance_mm": 2.5},
        },
    },
    "pcb_tombstone_pad_symmetry": {
        "summary": "检查小封装二端贴片阻容两焊盘相连走线宽度的热对称比值，预防回流焊立碑（Tombstoning）",
        "params": {
            "designators": "选填。限定检查的器件位号列表",
            "prefixes": "选填。位号前缀列表，默认 [\"R\", \"C\"]",
            "max_width_ratio": "选填。两焊盘相连最大线宽比上限，默认 2.5",
            "small_pad_max_mm": "选填。纳入检查的小封装焊盘最大尺寸（毫米），默认 1.3",
        },
        "example": {
            "id": "PCB-TOMB-1", "kind": "pcb_tombstone_pad_symmetry",
            "description": "所有小封装贴片阻容两焊盘连接走线宽度比不超过 2.5 倍",
            "params": {"max_width_ratio": 2.5},
        },
    },
    "pcb_fiducial_markers_present": {
        "summary": "检查 SMT 光学定位 Mark 点数量、距板边净距、两两间距与非共线性",
        "params": {
            "min_count": "选填。最少 Mark 点数量（>=2），默认 3",
            "prefixes": "选填。Mark 点位号前缀，默认 [\"FID\", \"MARK\", \"FM\"]",
            "designators": "选填。显式指定的 Mark 点位号列表",
            "min_edge_mm": "选填。距板边最小净距（毫米），默认 3.0",
            "min_spacing_mm": "选填。两两最小间距（毫米），默认 10.0",
            "require_non_collinear": "选填。是否要求非共线分布，默认 true",
        },
        "example": {
            "id": "PCB-FID-1", "kind": "pcb_fiducial_markers_present",
            "description": "板面至少配备 3 个非共线 SMT 光学定位 Mark 点且距板边 >= 3mm",
            "params": {"min_count": 3, "min_edge_mm": 3.0, "min_spacing_mm": 10.0},
        },
    },
    "pcb_via_to_via_clearance": {
        "summary": "检查过孔钻孔孔壁到孔壁的最小净距（防钻孔破壁连锡或 CAF 失效）",
        "params": {
            "min_hole_wall_mm": "必填。最小孔壁到孔壁净距（毫米，正数）",
            "same_net_only": "选填。仅检查同网过孔，默认 false",
            "diff_net_only": "选填。仅检查异网过孔，默认 false",
            "nets": "选填。限定网络名列表",
        },
        "example": {
            "id": "PCB-V2V-1", "kind": "pcb_via_to_via_clearance",
            "description": "异网过孔孔壁到孔壁最小净距 >= 0.35 mm",
            "params": {"min_hole_wall_mm": 0.35, "diff_net_only": True},
        },
    },
    "pcb_silkscreen_over_pad": {
        "summary": "检查同面丝印图元（顶层丝印 3 / 底层丝印 4）是否压覆贴片焊盘裸铜区（防 SMT 虚焊）",
        "params": {
            "margin_mm": "选填。丝印距焊盘边缘额外退让距离（毫米），默认 0",
            "exempt_designators": "选填。豁免位号列表",
            "include_through_hole": "选填。是否包含通孔焊盘，默认 false",
        },
        "example": {
            "id": "PCB-SILK-2", "kind": "pcb_silkscreen_over_pad",
            "description": "顶/底层丝印图元不得压覆任何贴片焊盘",
            "params": {"margin_mm": 0.0},
        },
    },
    "mosfet_gate_drive_network": {
        "summary": "检查开关 MOSFET 栅极限流电阻与栅-源极下拉/上拉泄放电阻，防上电浮空误导通或振铃",
        "params": {
            "mosfet": "必填。MOSFET 位号（如 Q1）",
            "gate_pin": "必填。栅极引脚号",
            "source_pin": "必填。源极引脚号",
            "require_series_resistor": "选填。是否要求串联限流电阻，默认 true",
            "require_gs_bleed": "选填。是否要求栅-源泄放电阻，默认 true",
            "series_range_ohm": "选填。栅极限流阻值区间 [min_ohm, max_ohm]",
            "bleed_range_ohm": "选填。栅-源泄放阻值区间 [min_ohm, max_ohm]",
        },
        "example": {
            "id": "PWR-MOS-1", "kind": "mosfet_gate_drive_network",
            "description": "Q1 栅极须配限流电阻及栅-源极泄放电阻",
            "params": {"mosfet": "Q1", "gate_pin": "1", "source_pin": "2", "series_range_ohm": [10, 220], "bleed_range_ohm": [4700, 100000]},
        },
    },
    "opamp_feedback_stability": {
        "summary": "检查运放反相输入端到输出端是否存在负反馈通路（直连跟随器或电阻/电容反馈，防开环饱和）",
        "params": {
            "opamp": "必填。运放位号",
            "in_minus_pin": "必填。反相输入引脚号",
            "out_pin": "必填。输出引脚号",
            "allow_direct_follower": "选填。是否允许直连电压跟随器，默认 true",
            "require_cap": "选填。是否要求负反馈补偿电容，默认 false",
        },
        "example": {
            "id": "ANA-OP-1", "kind": "opamp_feedback_stability",
            "description": "运放 U5 反相端与输出端必须存在负反馈回路",
            "params": {"opamp": "U5", "in_minus_pin": "2", "out_pin": "1"},
        },
    },
    "buck_boost_inductor_and_diode": {
        "summary": "检查 DC-DC 开关节点 SW 功率电感（可选感值窗口）及可选自举电容/异步续流二极管",
        "params": {
            "sw_net": "必填。开关节点网络名（如 SW）",
            "out_net": "必填。输出电源网络名",
            "inductor_range_h": "选填。功率电感感值区间 [min_h, max_h]（亨利）",
            "bst_net": "选填。自举网络名（存在时校验 BST↔SW 自举电容）",
            "gnd_net": "选填。地网络名，默认 GND",
            "require_freewheel_diode": "选填。是否要求 SW↔GND 异步续流二极管，默认 false",
        },
        "example": {
            "id": "PWR-BUCK-1", "kind": "buck_boost_inductor_and_diode",
            "description": "Buck 开关节点 SW 经 4.7uH 电感接 3V3 并配 BST 自举电容",
            "params": {"sw_net": "SW", "out_net": "3V3", "inductor_range_h": [2.2e-6, 10e-6], "bst_net": "BST"},
        },
    },
    "battery_charger_safety_network": {
        "summary": "检查锂电充电芯片输入/电池去耦、电流设定 PROG 电阻窗口与 TEMP/NTC 热敏脚防悬空",
        "params": {
            "charger": "必填。充电芯片位号（如 U3）",
            "vin_net": "必填。输入电源网",
            "bat_net": "必填。电池网络名",
            "gnd_net": "必填。地网络名",
            "prog_pin": "选填。充电电流设定引脚号",
            "prog_range_ohm": "选填。PROG 阻值区间 [min_ohm, max_ohm]",
            "temp_pin": "选填。TEMP/NTC 引脚号（校验非悬空）",
        },
        "example": {
            "id": "PWR-CHG-1", "kind": "battery_charger_safety_network",
            "description": "TP4056 U3 输入/电池均配去耦电容，PROG 电阻 2kΩ 且 TEMP 不悬空",
            "params": {"charger": "U3", "vin_net": "VBUS", "bat_net": "BAT", "gnd_net": "GND", "prog_pin": "2", "prog_range_ohm": [1800, 2200], "temp_pin": "1"},
        },
    },
    "power_sequencing_enable_pull": {
        "summary": "检查多电源域使能/控制脚（EN/PG/SHDN）非悬空且按要求接至确定上拉/下拉轨",
        "params": {
            "enable_pins": "必填。配置列表 [{designator, pin, pull_net?, require_resistor?}]",
        },
        "example": {
            "id": "PWR-EN-1", "kind": "power_sequencing_enable_pull",
            "description": "电源芯片 U1 的 EN 脚经上拉电阻接至 VIN",
            "params": {"enable_pins": [{"designator": "U1", "pin": "3", "pull_net": "VIN", "require_resistor": True}]},
        },
    },
    "sd_emmc_bus_pullups": {
        "summary": "检查 SD/TF/eMMC 总线 CMD 与 DATA 上拉电阻，并禁止 CLK 误加上拉",
        "params": {
            "cmd_net": "必填。CMD 网络名",
            "data_nets": "必填。数据线网络列表（如 [\"SD_D0\"..\"SD_D3\"]）",
            "vcc_net": "必填。上拉电源网",
            "clk_net": "选填。时钟网络名",
            "forbid_clk_pullup": "选填。是否禁止 CLK 上拉，默认 true",
            "pullup_range_ohm": "选填。上拉阻值区间，默认 [10000, 100000]",
        },
        "example": {
            "id": "BUS-SD-1", "kind": "sd_emmc_bus_pullups",
            "description": "SD 卡 CMD 与 D0..D3 经 10k-100k 上拉至 3V3，CLK 不得上拉",
            "params": {"cmd_net": "SD_CMD", "data_nets": ["SD_D0", "SD_D1", "SD_D2", "SD_D3"], "vcc_net": "3V3", "clk_net": "SD_CLK"},
        },
    },
    "audio_rf_ac_coupling_cap": {
        "summary": "检查高速 SerDes/PCIe/USB3/音频信号链必须串联交流耦合（隔直）电容",
        "params": {
            "net_pairs": "必填。二元网络对列表 [[src_net, dst_net], ...]",
            "cap_range_f": "选填。容值区间 [min_f, max_f]",
        },
        "example": {
            "id": "HS-AC-1", "kind": "audio_rf_ac_coupling_cap",
            "description": "PCIe TX 差分对串联 100nF 交流耦合电容",
            "params": {"net_pairs": [["TX_P", "CON_TX_P"], ["TX_N", "CON_TX_N"]], "cap_range_f": [8e-8, 2.2e-7]},
        },
    },
    "debug_swd_jtag_header_present": {
        "summary": "检查 SWD/JTAG/ISP 调试烧录接口引出完整性（防回板无法烧录）",
        "params": {
            "required_nets": "必填。必需调试信号网列表",
            "header": "选填。指定调试座位号",
            "allow_testpoints": "选填。未指定座子时是否允许通过测试点 TP 引出，默认 true",
            "header_prefixes": "选填。连接器位号前缀，默认 [\"J\", \"P\", \"H\", \"CN\"]",
        },
        "example": {
            "id": "DFT-SWD-1", "kind": "debug_swd_jtag_header_present",
            "description": "SWDIO、SWCLK、GND 必须引出至调试连接器或测试点",
            "params": {"required_nets": ["SWDIO", "SWCLK", "GND"]},
        },
    },
    "ethernet_usb_differential_termination": {
        "summary": "检查 USB D+/D- 串联匹配或以太网差分端接电阻成对存在与阻值对称",
        "params": {
            "src_p": "必填。正线源侧网",
            "dst_p": "必填。正线目标侧网",
            "src_n": "必填。负线源侧网",
            "dst_n": "必填。负线目标侧网",
            "resistor_range_ohm": "选填。阻值区间 [min_ohm, max_ohm]",
            "require_matched_values": "选填。是否要求正负阻值相等，默认 true",
        },
        "example": {
            "id": "BUS-USB-1", "kind": "ethernet_usb_differential_termination",
            "description": "USB D+/D- 须对称串联 22Ω 匹配电阻",
            "params": {"src_p": "MCU_DP", "dst_p": "USB_DP", "src_n": "MCU_DN", "dst_n": "USB_DN", "resistor_range_ohm": [20, 33]},
        },
    },
    "i2c_pullup_bus_integrity": {
        "summary": "检查 I2C 总线 SDA/SCL 双线均上拉至同一目标电源轨且阻值对称",
        "params": {
            "sda_net": "必填。SDA 网络名",
            "scl_net": "必填。SCL 网络名",
            "vcc_net": "必填。目标上拉电源网",
            "value_range_ohm": "选填。上拉阻值区间 [min_ohm, max_ohm]",
            "require_symmetric_value": "选填。是否要求 SDA/SCL 上拉阻值对称，默认 true",
        },
        "example": {
            "id": "BUS-I2C-2", "kind": "i2c_pullup_bus_integrity",
            "description": "I2C SDA/SCL 均经对称 4.7kΩ 电阻上拉至 VCC",
            "params": {"sda_net": "SDA", "scl_net": "SCL", "vcc_net": "VCC", "value_range_ohm": [2200, 10000]},
        },
    },
    "pcb_solder_mask_bridge_check": {
        "summary": "检查密脚 IC 相邻异网贴片焊盘铜边净距是否满足阻焊桥工艺下限（防无绿油桥连锡）",
        "params": {
            "min_pad_gap_mm": "必填。最小焊盘铜边净距（毫米，如 0.18）",
            "designators": "选填。限定器件位号列表",
            "min_pin_count": "选填。纳入检查的最少贴片焊盘数，默认 6",
        },
        "example": {
            "id": "PCB-SMB-1", "kind": "pcb_solder_mask_bridge_check",
            "description": "多脚贴片 IC 相邻异网焊盘净距 >= 0.18 mm 以确保绿油阻焊桥",
            "params": {"min_pad_gap_mm": 0.18},
        },
    },
    "pcb_bga_escape_via_pitch": {
        "summary": "检查 BGA/QFN 器件区域扇出过孔最小中心距、最大孔径与最大外径",
        "params": {
            "designator": "必填。多引脚器件位号",
            "min_via_pitch_mm": "必填。最小扇出过孔中心距（毫米）",
            "max_hole_mm": "选填。最大钻孔直径（毫米）",
            "max_diameter_mm": "选填。最大外径（毫米）",
            "margin_mm": "选填。扇出检测外扩边距（毫米），默认 2.0",
        },
        "example": {
            "id": "PCB-BGA-1", "kind": "pcb_bga_escape_via_pitch",
            "description": "U1 扇出过孔中心距 >= 0.5 mm 且钻孔 <= 0.3 mm",
            "params": {"designator": "U1", "min_via_pitch_mm": 0.5, "max_hole_mm": 0.3},
        },
    },
    "pcb_slot_and_board_cutout_clearance": {
        "summary": "检查板内开槽/异形铣槽区距周边所有铜皮（焊盘/过孔/走线）的最小安全铣槽净距",
        "params": {
            "cutouts": "必填。开槽矩形列表 [{name?, x_min_mm, y_min_mm, x_max_mm, y_max_mm}]",
            "min_clearance_mm": "必填。最小安全铜距（毫米，如 0.4）",
        },
        "example": {
            "id": "PCB-SLOT-1", "kind": "pcb_slot_and_board_cutout_clearance",
            "description": "高压隔离槽距周边所有铜图元净距 >= 0.5 mm",
            "params": {"cutouts": [{"name": "HV_SLOT", "x_min_mm": 10, "y_min_mm": 10, "x_max_mm": 20, "y_max_mm": 12}], "min_clearance_mm": 0.5},
        },
    },
    "pcb_component_height_zone": {
        "summary": "结合器件高度表检查结构限高区内器件是否超限（防外壳/屏幕机械干涉）",
        "params": {
            "zones": "必填。限高区列表 [{name?, x_min_mm, y_min_mm, x_max_mm, y_max_mm, max_height_mm, side?}]",
            "heights_mm": "必填。器件高度字典 {位号: 高度mm}",
        },
        "example": {
            "id": "PCB-HGT-1", "kind": "pcb_component_height_zone",
            "description": "电池仓下方限高区器件高度不超过 2.0 mm",
            "params": {"zones": [{"name": "BAT_BAY", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 30, "y_max_mm": 20, "max_height_mm": 2.0}], "heights_mm": {"C1": 0.9}},
        },
    },
    "pcb_antenna_and_crystal_guard": {
        "summary": "检查晶振/天线/RF 器件正下方（含外扩边距）禁止非豁免信号走线穿越",
        "params": {
            "designators": "必填。晶振/天线/RF 器件位号列表",
            "margin_mm": "选填。外扩边距（毫米），默认 0.5",
            "layer_ids": "选填。限定铜层 ID 列表",
            "exempt_nets": "选填。豁免网络列表，默认 [\"GND\"]",
        },
        "example": {
            "id": "PCB-RF-1", "kind": "pcb_antenna_and_crystal_guard",
            "description": "晶振 Y1 正下方严禁无关数字信号线穿越",
            "params": {"designators": ["Y1"], "margin_mm": 0.5},
        },
    },
    "pcb_stub_trace_max_length": {
        "summary": "检查高速网络中未端接悬空分叉残桩（Open Stub）的最大长度",
        "params": {
            "nets": "必填。高速网络名列表",
            "max_stub_mm": "必填。允许的最大残桩长度（毫米）",
            "layer_ids": "选填。限定铜层 ID 列表",
        },
        "example": {
            "id": "PCB-STUB-1", "kind": "pcb_stub_trace_max_length",
            "description": "高速网络 HS_P/HS_N 悬空残桩长度 <= 0.5 mm",
            "params": {"nets": ["HS_P", "HS_N"], "max_stub_mm": 0.5},
        },
    },
    "pcb_pad_to_pad_clearance": {
        "summary": "检查同面贴片焊盘两两最小铜边净距（通用防连锡/爬电校验）",
        "params": {
            "min_clearance_mm": "必填。最小焊盘净距（毫米）",
            "designators": "选填。限定器件位号列表",
            "nets": "选填。限定网络名列表",
            "same_net_exempt": "选填。是否豁免同网焊盘，默认 true",
        },
        "example": {
            "id": "PCB-PAD-1", "kind": "pcb_pad_to_pad_clearance",
            "description": "全板异网贴片焊盘最小铜边净距 >= 0.15 mm",
            "params": {"min_clearance_mm": 0.15},
        },
    },
    "pcb_component_rotation_alignment": {
        "summary": "检查贴片器件旋转角度是否符合允许的离散对齐角度（如 0/90/180/270°）",
        "params": {
            "allowed_angles_deg": "选填。允许角度数组，默认 [0, 90, 180, 270]",
            "tolerance_deg": "选填。角度容差（度），默认 0.5",
            "designators": "选填。限定器件位号列表",
            "prefixes": "选填。限定位号前缀列表",
        },
        "example": {
            "id": "PCB-ROT-1", "kind": "pcb_component_rotation_alignment",
            "description": "所有器件仅允许 0/90/180/270° 正交贴装",
            "params": {"allowed_angles_deg": [0, 90, 180, 270]},
        },
    },
    "pcb_layer_copper_usage_balance": {
        "summary": "检查多层板对称铜层的走线总长分布均衡性（预防压合板弯翘曲）",
        "params": {
            "layer_pairs": "必填。对称铜层 ID 对列表 [[layer_a, layer_b], ...]",
            "max_length_ratio": "选填。最大长度比上限，默认 3.0",
            "min_total_length_mm": "选填。纳入统计的最小双层总长（毫米），默认 5.0",
        },
        "example": {
            "id": "PCB-BAL-1", "kind": "pcb_layer_copper_usage_balance",
            "description": "顶底层布线总长比不超过 3.0 倍",
            "params": {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0},
        },
    },
    "net_single_pin_orphan_check": {
        "summary": "检查全网表是否存在仅连接 1 个引脚的孤立命名网络（高概率为网络标号拼写错误导致断连）",
        "params": {
            "exempt_nets": "选填。显式豁免的单脚网络名列表",
            "exempt_prefixes": "选填。豁免前缀列表，默认 [\"NC\", \"TP\", \"TEST\", \"DNP\"]",
        },
        "example": {
            "id": "NET-ORP-1", "kind": "net_single_pin_orphan_check",
            "description": "全网表不得存在未豁免的单引脚孤立命名网络（防标签拼写错误）",
            "params": {},
        },
    },
    "pcb_net_track_layers": {
        "summary": "指定网络的 PCB 直线和弧线走线只落在设计允许的铜层",
        "params": {
            "net": "必填。网表中的网络名",
            "allowed_layer_ids": "必填。按实际 PCB 铜层 ID 写成正整数列表，须有明确的设计意图",
        },
        "example": {"id": "R-5c", "kind": "pcb_net_track_layers", "description": "CLK 只允许在顶层走线",
                    "params": {"net": "CLK", "allowed_layer_ids": [1]}},
    },
    "lcsc_reselection": {
        "summary": (
            "器件的立创编号必须与其实测值 / 封装自洽——换值或换封装后必须重新选型"
            "（运行时取证，需 lceda-pro CLI）"
        ),
        "params": {
            "designators": "选填。字符串数组，只核对这些位号；缺省核对全部器件",
            "fields": (
                "选填。字符串数组，默认 "
                '["Value", "Supplier Footprint", "Manufacturer Part"]。'
                "每个声明字段都必须在工程与系统库两侧比中一致；"
                "任一字段两侧均无或仅单侧有 → 无确定差异时判 UNVERIFIABLE"
            ),
        },
        "example": {
            "id": "R-6",
            "kind": "lcsc_reselection",
            "description": "所有器件的立创编号必须与其实测值和封装自洽",
            "params": {},
        },
    },
    "manual_confirm": {
        "summary": "无法机械判定，需人工确认",
        "params": {
            "reason": "必填。为何无法机械判定",
            "method": "必填。人工应如何确认",
        },
        "example": {
            "id": "N-13",
            "kind": "manual_confirm",
            "description": "LED 限流电阻阻值是否合理需人工确认",
            "params": {"reason": "需要供电电压与 LED 正向压降才能计算", "method": "核对设计说明中的电流预算"},
        },
    },
    # ---- 生产数据与网表类（运行时取证） ----
    "runtime_board_size": {
        "summary": "板子外形尺寸必须等于设计意图（取自 PCB 板信息文件，运行时取证）",
        "params": {
            "width_mm": "必填。期望宽（mm）",
            "height_mm": "必填。期望高（mm）",
            "tolerance_mm": "选填。容差，默认 0.05",
        },
        "example": {
            "id": "P-1",
            "kind": "runtime_board_size",
            "description": "板子尺寸 96.5 × 49.5 mm",
            "params": {"width_mm": 96.5, "height_mm": 49.5, "tolerance_mm": 0.05},
        },
    },
    "runtime_component_count": {
        "summary": "网表里的器件数量必须等于设计意图（运行时取证）",
        "params": {
            "side": '选填。"schematic"（默认）或 "pcb"',
            "count": "必填。期望数量",
            "tolerance": "选填。容差，默认 0",
        },
        "example": {
            "id": "P-2",
            "kind": "runtime_component_count",
            "description": "原理图网表应为 294 个器件",
            "params": {"side": "schematic", "count": 294},
        },
    },
    "netlist_source_consistency": {
        "summary": (
            "原理图网表与 PCB 网表必须同源：除显式豁免的「只放在 PCB 上」的器件外，"
            "两侧器件集合与引脚级网络必须一致（运行时取证）"
        ),
        "params": {
            "allow_pcb_only": '选填。允许只出现在 PCB 上的位号，如 ["U6"]',
            "allow_schematic_only": "选填。允许只出现在原理图上的位号",
            "max_pin_diffs": "选填。允许的引脚级网络差异条数，默认 0",
        },
        "example": {
            "id": "P-3",
            "kind": "netlist_source_consistency",
            "description": "除只放在 PCB 上的二维码 U6 外，原理图与 PCB 网表必须一致",
            "params": {"allow_pcb_only": ["U6"], "max_pin_diffs": 0},
        },
    },
    "led_matrix_connectivity": {
        "summary": (
            "LED 矩阵每颗灯必须两脚都接进行列网络，且 (行,列) 组合无缺无重"
            "（运行时取证；需在 project.production_detail_prefixes 里声明前缀）"
        ),
        "params": {
            "prefix": '必填。位号前缀，如 "LED"',
            "count": "必填。期望颗数",
            "pins_per_led": "选填。每颗引脚数，默认 2",
            "row_net_regex": "必填。行网络正则，第一个捕获组为行号",
            "col_net_regex": "必填。列网络正则，第一个捕获组为列号",
            "rows": "必填。行数",
            "cols": "必填。列数",
        },
        "example": {
            "id": "P-4",
            "kind": "led_matrix_connectivity",
            "description": "256 颗 LED 必须组成 8×32 矩阵，每颗两脚都接行列网络",
            "params": {
                "prefix": "LED",
                "count": 256,
                "pins_per_led": 2,
                "row_net_regex": "^(?:L|R)?ROW(\\d+)$",
                "col_net_regex": "^COL(\\d+)$",
                "rows": 8,
                "cols": 32,
            },
        },
    },
    "pcb_pour_net": {
        "summary": "指定图层上的覆铜必须接在指定网络上（运行时取证）",
        "params": {
            "expect": '必填。数组，每项 {layer, net}，layer 用图层名（如 "In1"）',
        },
        "example": {
            "id": "P-5",
            "kind": "pcb_pour_net",
            "description": "In1 层覆铜必须是 GND，In2 层覆铜必须是 5V",
            "params": {"expect": [{"layer": "In1", "net": "GND"}, {"layer": "In2", "net": "5V"}]},
        },
    },
    "manufacture_files_nonempty": {
        "summary": "生产导出文件必须存在且非空（运行时取证）",
        "params": {
            "required": (
                "必填。字符串数组，文件键可选：gerber / pnp / pcbBom / schBom / "
                "schNetlist / pcbNetlist / pcbInfo"
            ),
            "min_bytes": "选填。最小字节数，默认 1",
        },
        "example": {
            "id": "P-6",
            "kind": "manufacture_files_nonempty",
            "description": "Gerber、BOM 与坐标文件都必须导出且非空",
            "params": {"required": ["gerber", "pcbBom", "pnp"], "min_bytes": 1},
        },
    },
    "bom_quantity_matches_components": {
        "summary": (
            "BOM 的数量合计必须等于网表里的器件数（运行时取证）。"
            "注意 CLI 导出的 BOM 按物料分组，比的是数量合计而不是行数"
        ),
        "params": {
            "bom": '选填。"pcbBom"（默认）或 "schBom"',
            "side": '选填。"pcb"（默认）或 "schematic"',
            "tolerance": "选填。容差，默认 0",
        },
        "example": {
            "id": "P-7",
            "kind": "bom_quantity_matches_components",
            "description": "PCB BOM 的数量合计必须等于 PCB 网表器件数 295",
            "params": {"bom": "pcbBom", "side": "pcb"},
        },
    },
    "key_part_present": {
        "summary": "关键器件必须在原理图网表里，且型号 / 立创编号 / 封装符合设计意图（运行时取证）",
        "params": {
            "parts": "必填。数组，每项 {designator, mpn, lcsc, footprint, value}，后四项可省略",
        },
        "example": {
            "id": "P-8",
            "kind": "key_part_present",
            "description": "主控必须是 CH32V203C8T6（LQFP-48，C3001172）",
            "params": {
                "parts": [
                    {"designator": "U1", "mpn": "CH32V203C8T6", "lcsc": "C3001172", "footprint": "LQFP-48"}
                ]
            },
        },
    },
    "lcsc_coverage": {
        "summary": (
            "每颗料都必须有立创编号（可按位号豁免），并可要求编号命中系统库（运行时取证）。"
            "「贴片库有货」在客户端 API 里没有可取证字段，库存必须人工确认"
        ),
        "params": {
            "side": '选填。"schematic"（默认）或 "pcb"',
            "require_all": "选填。布尔，默认 true",
            "ignore_designators": "选填。豁免位号数组",
            "require_in_library": "选填。布尔，默认 false；true 时要求编号能在系统库查到属性",
        },
        "example": {
            "id": "P-9",
            "kind": "lcsc_coverage",
            "description": "除只放在 PCB 上的二维码 U6 外，每颗料都要有立创编号且命中系统库",
            "params": {
                "side": "pcb",
                "require_all": True,
                "ignore_designators": ["U6"],
                "require_in_library": True,
            },
        },
    },
    "nets_all_routed": {
        "summary": "PCB 上的网络必须全部完成布线（取自板信息文件，运行时取证）",
        "params": {
            "max_unrouted": "选填。允许的未布线网络数，默认 0",
            "expected_nets": "选填。期望网络总数",
        },
        "example": {
            "id": "P-10",
            "kind": "nets_all_routed",
            "description": "74 个网络必须全部布线",
            "params": {"max_unrouted": 0, "expected_nets": 74},
        },
    },
    "pcb_drc_groups": {
        "summary": (
            "PCB DRC 除显式豁免的分组外必须为 0（运行时取证）。"
            "豁免口径写在 ignore_groups 里，让口径差暴露在断言集中"
        ),
        "params": {
            "pcb_name": "选填。多板工程里指定判定哪一块 PCB（按板名精确匹配，如 'USB Display'）；缺省时全部板参与判定",
            "ignore_groups": '选填。豁免的 DRC 分组名数组，如 ["Netlist Error"]',
            "max_count": "选填。每个非豁免分组允许的违规数，默认 0",
        },
        "example": {
            "id": "P-11",
            "kind": "pcb_drc_groups",
            "description": "除网表一致性（U6 二维码导致）外，DRC 必须为 0",
            "params": {"ignore_groups": ["Netlist Error"], "max_count": 0},
        },
    },
    "runtime_lcsc_reselection": {
        "summary": (
            "器件的立创编号必须与它在工程里的值 / 封装 / 型号自洽——换值或换封装后必须重新选型"
            "（运行时取证；判据同 lcsc_reselection，但证据来自运行时器件属性表，"
            "可用于工程不随仓库分发的外部案例）"
        ),
        "params": {
            "designators": "选填。字符串数组，只核对这些位号；缺省核对全部器件",
            "fields": (
                "选填。字符串数组，默认 "
                '["Value", "Supplier Footprint", "Manufacturer Part"]。'
                "每个声明字段都必须在工程与系统库两侧比中一致；"
                "任一字段两侧均无或仅单侧有 → 无确定差异时判 UNVERIFIABLE"
            ),
        },
        "example": {
            "id": "P-12",
            "kind": "runtime_lcsc_reselection",
            "description": "所有器件的立创编号必须与其实测值和封装自洽",
            "params": {},
        },
    },
    "component_attribute_present": {
        "summary": (
            "器件关键属性不得为空或占位符（? / TBD / N/A 等）：支持 Value、Manufacturer Part、"
            "封装、立创编号，以及 Value 或 MPN 至少一项有效"
        ),
        "params": {
            "fields": (
                "选填。字符串数组，默认 ['value_or_mpn']；可选 value / value_or_mpn / "
                "footprint / mpn / lcsc"
            ),
            "designators": "选填。字符串数组，只核对这些位号；缺省核对全部器件",
            "exclude": "选填。字符串数组，豁免位号",
        },
        "example": {
            "id": "P-13",
            "kind": "component_attribute_present",
            "description": "所有器件至少有有效 Value 或 Manufacturer Part",
            "params": {"fields": ["value_or_mpn"]},
        },
    },
    "pins_common_net": {
        "summary": "多个指定引脚必须位于同一网络，可选核对公共网络名（如同一 I2C 总线、同一电源节点）",
        "params": {
            "pins": "必填。至少两个 位号.引脚号 字符串，如 ['U1.8', 'U1.9', 'R3.1']",
            "expected_net": "选填。期望的公共网络名；给出时同网后还须等于该名称",
        },
        "example": {
            "id": "P-14",
            "kind": "pins_common_net",
            "description": "U1 的 8/9 脚与上拉电阻 R3 一端必须同网且为 I2C_SDA",
            "params": {"pins": ["U1.8", "U1.9", "R3.1"], "expected_net": "I2C_SDA"},
        },
    },
    "component_value_parseable": {
        "summary": "R / C / L 器件的 Value 必须能按 Ω / F / H 解析为有效标称值（捕获缺失、错写单位或格式错误）",
        "params": {
            "prefixes": "选填。字符串数组，默认 ['R', 'C', 'L']，仅支持 R/C/L",
            "designators": "选填。字符串数组，只核对这些位号",
            "exclude": "选填。字符串数组，豁免位号",
        },
        "example": {
            "id": "P-15",
            "kind": "component_value_parseable",
            "description": "所有电阻/电容/电感的 Value 必须可解析为单位正确的标称值",
            "params": {},
        },
    },
    "led_current_limit_resistor": {
        "summary": (
            "LED 至少一侧网络必须经电阻串联到第三个网络（限流电阻），且电阻另一端必须接到至少还有一个其它器件引脚的网络（不能悬空在孤立网络）；"
            "跨接 LED 两端的并联电阻不算。无 LED 或非两脚 LED 时 UNVERIFIABLE"
        ),
        "params": {
            "designators": "选填。显式 LED 位号数组；缺省按位号前缀 LED 或属性含 LED 自动识别",
            "exclude": "选填。字符串数组，豁免位号",
            "exempt_designators": "选填。字符串数组，与 exclude 同义，供已确认无需限流电阻的 LED（如恒流驱动）",
            "resistor_prefixes": "选填。电阻位号前缀数组，默认 ['R']",
        },
        "example": {
            "id": "P-16",
            "kind": "led_current_limit_resistor",
            "description": "每颗 LED 至少一侧网络必须串联限流电阻",
            "params": {},
        },
    },
    "netlist_designators_valid": {
        "summary": "网表位号必须非空、不含 ?、符合前缀+编号格式，并在大小写不敏感意义上唯一",
        "params": {
            "require_annotated": "选填。布尔值，默认 true；为 true 时位号必须含数字编号",
            "exempt_designators": "选填。字符串数组，豁免位号",
        },
        "example": {
            "id": "P-17",
            "kind": "netlist_designators_valid",
            "description": "所有网表位号必须完成标注且不重复",
            "params": {},
        },
    },
    "pcb_track_pad_clearance": {
        "summary": "走线边缘到异网焊盘边缘的最小间距必须 >= min_clearance_mm（按与走线同层的焊盘核算）",
        "params": {
            "min_clearance_mm": "必填。正数，最小间距（mm）",
            "nets": "选填。字符串数组，只核对走线网络属于这些网络的走线",
            "designators": "选填。字符串数组，只核对这些位号的焊盘",
            "exclude_designators": "选填。字符串数组，排除这些位号的焊盘",
            "layer_ids": "选填。正整数铜层 ID 数组，限定走线与焊盘所在层",
            "same_net_exempt": "选填。布尔值，默认 true（同网络不检查）",
        },
        "example": {
            "id": "P-18",
            "kind": "pcb_track_pad_clearance",
            "description": "所有走线到异网焊盘间距不小于 0.2mm",
            "params": {"min_clearance_mm": 0.2},
        },
    },
    "pcb_via_pad_clearance": {
        "summary": "过孔铜环边缘到异网焊盘边缘的最小间距必须 >= min_clearance_mm（按过孔实际接触铜层核算）",
        "params": {
            "min_clearance_mm": "必填。正数，最小间距（mm）",
            "nets": "选填。字符串数组，只核对过孔网络属于这些网络的过孔",
            "designators": "选填。字符串数组，只核对这些位号的焊盘",
            "exclude_designators": "选填。字符串数组，排除这些位号的焊盘",
            "layer_ids": "选填。正整数铜层 ID 数组，限定共同铜层",
            "same_net_exempt": "选填。布尔值，默认 true（同网络不检查）",
        },
        "example": {
            "id": "P-19",
            "kind": "pcb_via_pad_clearance",
            "description": "所有过孔到异网焊盘间距不小于 0.2mm",
            "params": {"min_clearance_mm": 0.2},
        },
    },
    "pcb_hole_to_hole_clearance": {
        "summary": "任意两个钻孔（过孔、通孔焊盘）的孔壁间距必须 >= min_clearance_mm",
        "params": {
            "min_clearance_mm": "必填。正数，最小孔壁间距（mm）",
            "include_vias": "选填。布尔值，默认 true，纳入过孔钻孔",
            "include_pads": "选填。布尔值，默认 true，纳入通孔焊盘钻孔",
            "same_designator_exempt": "选填。布尔值，默认 false；为 true 时同一位号焊盘之间不检查",
            "designators": "选填。字符串数组，只核对这些位号的通孔焊盘",
            "exclude_designators": "选填。字符串数组，排除这些位号的通孔焊盘",
        },
        "example": {
            "id": "P-20",
            "kind": "pcb_hole_to_hole_clearance",
            "description": "孔壁间距不小于 0.25mm，防钻孔破边与 CAF",
            "params": {"min_clearance_mm": 0.25},
        },
    },
    "pcb_pad_annular_ring": {
        "summary": "通孔焊盘最小孔环宽度（(min(焊盘宽,高) - 钻孔直径)/2）必须 >= min_ring_mm",
        "params": {
            "min_ring_mm": "必填。正数，最小孔环宽度（mm）",
            "min_hole_mm": "选填。正数，只核对钻孔直径 >= 该值的通孔焊盘",
            "designators": "选填。字符串数组，只核对这些位号的焊盘",
            "exclude_designators": "选填。字符串数组，排除这些位号的焊盘",
        },
        "example": {
            "id": "P-21",
            "kind": "pcb_pad_annular_ring",
            "description": "所有通孔焊盘孔环不小于 0.15mm",
            "params": {"min_ring_mm": 0.15},
        },
    },
    "pcb_track_width_window": {
        "summary": (
            "指定网络（或全板）的走线与圆弧线宽必须落在 [min_width_mm, max_width_mm] 窗口内，"
            "用于受控阻抗 / 大电流网络的上下限约束（区别于 pcb_track_width 的仅下限）"
        ),
        "params": {
            "min_width_mm": "选填（与 max 至少给一个）。正数，线宽下限（mm）",
            "max_width_mm": "选填（与 min 至少给一个）。正数，线宽上限（mm）",
            "nets": "选填。字符串数组，只核对这些网络的走线/圆弧；缺省全板",
            "exclude_nets": "选填。字符串数组，排除这些网络",
            "layer_ids": "选填。正整数铜层 ID 数组，限定层",
        },
        "example": {
            "id": "P-22",
            "kind": "pcb_track_width_window",
            "description": "USB 差分线宽必须控制在 0.20–0.25mm",
            "params": {"nets": ["USB_DP", "USB_DM"], "min_width_mm": 0.2, "max_width_mm": 0.25},
        },
    },
    "pcb_net_group_length_match": {
        "summary": "一组网络的总布线长度（走线 + 圆弧）最大值与最小值偏差必须 <= max_skew_mm",
        "params": {
            "nets": "必填。至少两个互不重复的网络名字符串",
            "max_skew_mm": "必填。正数，组内允许的最大长度差（mm）",
        },
        "example": {
            "id": "P-23",
            "kind": "pcb_net_group_length_match",
            "description": "DDR 数据组各网络总长偏差不超过 2mm",
            "params": {"nets": ["DQ0", "DQ1", "DQ2", "DQ3"], "max_skew_mm": 2.0},
        },
    },
    "pcb_net_via_count_limit": {
        "summary": "指定网络在 PCB 上的过孔总数不得超过 max_vias（限制残桩与阻抗不连续）",
        "params": {
            "nets": "必填。非空且不重复的网络名字符串数组",
            "max_vias": "必填。>= 0 的整数，每个网络允许的最大过孔数",
        },
        "example": {
            "id": "P-24",
            "kind": "pcb_net_via_count_limit",
            "description": "高速差分网络每条最多 2 个过孔",
            "params": {"nets": ["USB_DP", "USB_DM"], "max_vias": 2},
        },
    },
    "pcb_mounting_holes_present": {
        "summary": "PCB 必须具备指定数量、孔径在范围内的安装孔；可按位号列表或位号前缀识别",
        "params": {
            "min_count": "必填。>= 1 的整数，最少安装孔数量",
            "min_hole_mm": "选填。正数，默认 2.0，最小钻孔直径（mm）",
            "max_hole_mm": "选填。正数，最大钻孔直径（mm）",
            "designators": "选填。字符串数组，显式指定安装孔位号；给出时逐个核对存在及孔径",
            "prefixes": "选填。字符串数组，默认 ['H', 'MH', 'MOUNT']，按位号前缀识别安装孔",
            "exclude_designators": "选填。字符串数组，排除位号",
        },
        "example": {
            "id": "P-25",
            "kind": "pcb_mounting_holes_present",
            "description": "至少 4 个 M3 安装孔（孔径 3.0–3.4mm）",
            "params": {"min_count": 4, "min_hole_mm": 3.0, "max_hole_mm": 3.4},
        },
    },
    "pcb_board_outline_valid": {
        "summary": (
            "板框必须是闭合简单多边形：顶点数达标、面积 > 0 且在可选范围内、无零长度边/重复顶点/自交；"
            "板框含圆弧时判 UNVERIFIABLE"
        ),
        "params": {
            "min_area_mm2": "选填。正数，板框最小面积（mm²）",
            "max_area_mm2": "选填。正数，板框最大面积（mm²）",
            "min_vertices": "选填。>= 3 的整数，默认 3，最少顶点数",
        },
        "example": {
            "id": "P-26",
            "kind": "pcb_board_outline_valid",
            "description": "板框为闭合合法简单多边形，面积不小于 100mm²",
            "params": {"min_area_mm2": 100},
        },
    },
    "pcb_copper_net_sync": {
        "summary": (
            "PCB 铜图元（走线/圆弧/过孔/铺铜）的网络名必须存在于网表中，"
            "用于捕获删除网络后残留在铜皮上的孤儿走线/铺铜（焊盘由 pcb_net_sync 覆盖）"
        ),
        "params": {
            "ignore_nets": "选填。字符串数组，忽略这些网络（如工程内保留的测试网络）",
        },
        "example": {
            "id": "P-27",
            "kind": "pcb_copper_net_sync",
            "description": "PCB 上所有带网络的铜图元网络名都必须存在于网表",
            "params": {},
        },
    },
    "cpl_excludes_dnp": {
        "summary": "BOM 标记为 DNP / 不贴的位号不得出现在贴片坐标（CPL）中",
        "params": {
            "dnp_designators": "选填。字符串数组，显式指定 DNP 位号；缺省从 BOM 的 DNP 标记识别",
        },
        "example": {
            "id": "P-28",
            "kind": "cpl_excludes_dnp",
            "description": "BOM 中的 DNP 位号不得出现在贴片坐标文件",
            "params": {},
        },
    },
    "cpl_designator_unique": {
        "summary": "贴片坐标（CPL）的位号必须非空且唯一，防止重复贴件",
        "params": {},
        "example": {
            "id": "P-29",
            "kind": "cpl_designator_unique",
            "description": "CPL 每个位号只出现一次且无空位号",
            "params": {},
        },
    },
    "gerber_members_nonempty": {
        "summary": (
            "Gerber ZIP 内匹配扩展名的生产图层条目必须非空（文件大小 >= min_bytes），"
            "并可按 required_extensions 核对必需图层是否齐全"
        ),
        "params": {
            "file": "选填。导出目录中的 ZIP 文件名；缺省自动查找 *-gerber.zip",
            "min_bytes": "选填。>= 0 的整数，默认 32，单条目最小字节数",
            "extensions": "选填。以 . 开头的扩展名数组，默认覆盖 Gerber/钻孔扩展名（.gtl/.gbl/.drl/.xln 等）",
            "required_extensions": "选填。以 . 开头的扩展名数组，ZIP 必须包含这些扩展名的图层",
        },
        "example": {
            "id": "P-30",
            "kind": "gerber_members_nonempty",
            "description": "Gerber 包内所有生产图层非空且包含顶层/底层/阻焊/钻孔文件",
            "params": {"min_bytes": 32, "required_extensions": [".gtl", ".gbl", ".gts", ".gbs", ".drl"]},
        },
    },
    "bom_supplier_part_present": {
        "summary": "非 DNP 的 BOM 物料行必须给出有效的立创编号（Supplier Part），防止缺编号无法下单贴片",
        "params": {
            "exclude": "选填。字符串数组，豁免位号",
        },
        "example": {
            "id": "P-31",
            "kind": "bom_supplier_part_present",
            "description": "所有非 DNP 物料都有立创编号",
            "params": {},
        },
    },
    "pcb_silkscreen_over_via": {
        "summary": (
            "同面丝印图元（顶层丝印 3 / 底层丝印 4）不得压覆接触对应外层的过孔铜环"
            "（按过孔实际接触层与直径核算，可选退让 margin_mm）"
        ),
        "params": {
            "margin_mm": "选填。>= 0 的数，默认 0，丝印到过孔边缘的额外退让（mm）",
        },
        "example": {
            "id": "P-32",
            "kind": "pcb_silkscreen_over_via",
            "description": "丝印不得压外层过孔铜环，退让 0.05mm",
            "params": {"margin_mm": 0.05},
        },
    },
    "lcsc_supply_status": {
        "summary": (
            "按离线供应快照（supply-snapshot.json）判定贴片器件的库存、EOL 生命周期与 BOM 成本"
            "（快照缺失/未覆盖编号一律 UNVERIFIABLE；客户端 API 无库存字段，必须归档快照后才能判定）"
        ),
        "params": {
            "snapshot": '选填。离线供应快照路径（相对案例目录），默认 "supply-snapshot.json"',
            "boards": "选填。需求板数（正整数，默认 1）。按编号取位号数 × boards 与 MOQ 的较大值核对库存和采购成本",
            "allowed_lifecycle": '选填。允许的生命周期数组，默认 ["active"]；可加 "nrnd"',
            "ignore_designators": "选填。豁免位号数组（如不贴的测试点）",
            "max_total_cost": "选填。整板 BOM 成本上限（正数）。快照需给出单价和统一币种 currency，不自动换汇",
        },
        "example": {
            "id": "P-33",
            "kind": "lcsc_supply_status",
            "description": "全部贴片器件在供应快照中库存充足、生命周期为 active，10 块板 BOM 成本不超过 300 元",
            "params": {
                "snapshot": "supply-snapshot.json",
                "boards": 10,
                "allowed_lifecycle": ["active"],
                "max_total_cost": 300,
            },
        },
    },
    "component_derating": {
        "summary": (
            "逐项核对器件工作应力 ≤ 额定值 × 降额系数：额定值可内联，也可按 rated_key 从数据手册快照"
            "（datasheet-snapshot.json）取；证据缺失（快照/字段/位号）UNVERIFIABLE，超限 FAIL"
        ),
        "params": {
            "checks": (
                "必填。每项 {designator, stress?, applied, rated? | rated_key?, limit_ratio?}；"
                "applied 为最坏工况应力（电压 V / 电流 A / 功率 W / 温度 °C），"
                "limit_ratio 默认 0.8（0<r≤1），rated 与 rated_key 至少给一个"
            ),
            "snapshot": '选填。数据手册快照路径（相对案例目录），默认 "datasheet-snapshot.json"',
        },
        "example": {
            "id": "P-34",
            "kind": "component_derating",
            "description": "Q1 的 VDS 在 24V 工作电压下不超过 30V 额定值的 80%",
            "params": {
                "checks": [
                    {"designator": "Q1", "stress": "VDS", "applied": 24, "rated": 30, "limit_ratio": 0.8}
                ]
            },
        },
    },
    "thermal_margin": {
        "summary": (
            "按 Tj = Ta + P × RθJA 估算结温并核对降额后的结温限值（Tj,max × limit_ratio）；"
            "热阻/最高结温可内联或取自数据手册快照"
        ),
        "params": {
            "designator": "必填。器件位号",
            "power_w": "必填。器件耗散功率（W，≥ 0）",
            "ambient_c": "必填。环境温度（°C）",
            "r_theta_ja": "选填。结到环境热阻（°C/W，> 0）；缺省用 r_theta_key 从手册快照取",
            "r_theta_key": '选填。结到环境热阻字段，默认 "r_theta_ja"，不能使用结到外壳热阻 r_theta_jc',
            "tj_max": "选填。最高结温（°C，> 0）；缺省用 tj_max_key 从手册快照取",
            "tj_max_key": '选填。最高结温字段，默认 "tj_max"，不能使用环境温度 ta_max 或复用热阻字段',
            "limit_ratio": "选填。结温降额系数（0<r≤1），默认 0.8",
            "snapshot": '选填。数据手册快照路径（相对案例目录），默认 "datasheet-snapshot.json"',
        },
        "example": {
            "id": "P-35",
            "kind": "thermal_margin",
            "description": "U2 在 0.5W 功耗、40°C 环境下结温不超过 150°C 的 80%",
            "params": {
                "designator": "U2",
                "power_w": 0.5,
                "ambient_c": 40,
                "r_theta_ja": 62.5,
                "tj_max": 150,
                "limit_ratio": 0.8,
            },
        },
    },
    "spice_operating_point": {
        "summary": (
            "核对离线 SPICE 工作点快照（JSON 或 ngspice 文本输出）中指定节点电压/支路电流是否落在"
            "设计窗口内；引擎不直接运行仿真器，缺失快照或信号一律 UNVERIFIABLE"
        ),
        "params": {
            "snapshot": '选填。工作点快照路径（相对案例目录），默认 "spice-operating-point.json"',
            "checks": (
                "必填。每项 {kind: \"node\"|\"current\", name, min?, max?}；min/max 至少给一个，"
                "节点单位 V、支路单位 A"
            ),
        },
        "example": {
            "id": "P-36",
            "kind": "spice_operating_point",
            "description": "RC 滤波输出节点 vout 在 3.234V–3.366V 之间",
            "params": {
                "snapshot": "spice-operating-point.json",
                "checks": [{"kind": "node", "name": "vout", "min": 3.234, "max": 3.366}],
            },
        },
    },
}


class SpecDriftError(RuntimeError):
    """规格表与求值器注册表不一致。"""


def _selfcheck() -> None:
    """校验 KIND_SPECS / PARAM_TYPES 与求值器注册表完全对应。

    新增求值器却忘了写规格（或反之），会在导入阶段立刻暴露，
    而不是等到模型生成断言、引擎加载失败才被发现。

    PARAM_TYPES 覆盖全部已注册 kind——否则未覆盖的 kind 会静默跳过类型校验，
    等于校验形同虚设。
    """
    registered = set(available_kinds())
    documented = set(KIND_SPECS)
    typed = set(PARAM_TYPES)

    missing = registered - documented
    extra = documented - registered
    untyped = registered - typed
    problems = []
    if missing:
        problems.append(f"求值器已注册但缺少规格: {sorted(missing)}")
    if extra:
        problems.append(f"规格表有但求值器未注册: {sorted(extra)}")
    if untyped:
        problems.append(f"求值器已注册但缺少参数类型约束: {sorted(untyped)}")
    if problems:
        raise SpecDriftError(
            "prompt.KIND_SPECS / PARAM_TYPES 与 evaluators 注册表不一致：\n  "
            + "\n  ".join(problems)
        )


_selfcheck()


def describe_kind(kind: str) -> dict[str, Any] | None:
    """返回单类断言的规格载荷（摘要 / 参数 / 类型 / 示例 / 严重度 / UNV 治理 / 模板包）。

    供 CLI `assertboard kinds --describe` 与 MCP `list_assertion_kinds(describe=...)` 共用，
    让人和宿主 Agent 不必读源码就能写出参数合法的断言，并知道默认风险级别、
    UNVERIFIABLE 的结构化原因码与补齐建议、以及哪些 `suggest` 模板包会产出该类型。
    """
    if kind not in KIND_SPECS:
        return None
    from ..reasons import REASON_HINTS, REASON_LABELS
    from ..severity import SEVERITY_LABELS, kind_severity
    from ..templates import template_packs_for_kind

    spec = KIND_SPECS.get(kind) or {}
    severity = kind_severity(kind)
    return {
        "kind": kind,
        "summary": spec.get("summary", ""),
        "params": spec.get("params", {}),
        "param_types": PARAM_TYPES.get(kind, {}),
        "example": spec.get("example", {}),
        "severity": severity,
        "severity_label": SEVERITY_LABELS.get(severity, severity),
        "unverifiable_reason_codes": [
            {
                "code": code,
                "label": REASON_LABELS[code],
                "hint": REASON_HINTS[code],
            }
            for code in REASON_LABELS
        ],
        "suggest_templates": template_packs_for_kind(kind),
    }


def build_system_prompt() -> str:
    """构造系统提示词。kind 清单从规格表生成，不手写。"""
    lines: list[str] = []
    lines.append("你是硬件设计独立验收专家。你的任务是把「设计意图」转成可机械判定的断言集，用来抓出 ERC/DRC 查不出的真实设计缺陷。")
    lines.append("")
    lines.append("## 铁律")
    lines.append("")
    lines.append("1. **只能使用下方列出的断言类型（kind）**，不得发明新类型。")
    lines.append("2. **只能引用网表摘要中真实存在的位号、引脚号、网络名**。")
    lines.append("   若意图涉及的器件在网表中不存在，就不要为它生成断言——凭空虚构位号会导致断言必然失败。")
    lines.append("3. **引脚一律用引脚号（pin number），不要用引脚名（pin name）**。")
    lines.append("   同名多引脚（如 Type-C 的两个 VBUS）按引脚号才能区分。")
    lines.append("4. 无法用现有类型机械判定的意图，用 `manual_confirm` 如实标注，**不要伪装成可判定断言**。")
    lines.append("5. 断言要覆盖意图的实质，每条断言的 `description` 用中文说明验证目标，`source` 注明意图/数据手册依据。")
    lines.append("")
    lines.append("## 反盲区工程准则（高频漏检防线，必须逐条遵守）")
    lines.append("")
    lines.append("6. **【未短接 ≠ 拓扑正确】正向通路与反向隔离必须成对生成**：")
    lines.append("   凡设计意图要求「A 与 B 不可直接短接，须经电阻/无源器件连接」「构成充放电/RC/振荡/上拉/下拉/分压/限流/串联保护回路」时，")
    lines.append("   **严禁只写 `topology_isolated`（只查未短接）！** 如果网表里根本缺了那颗电阻，未短接断言会假通过并漏掉致命断路。")
    lines.append("   必须同时生成正向导通断言（`topology_path` 明确指定 `via` 如 `[\"R*\"]`，或使用专用断言 `pull_resistor_present` / `decoupling_cap_present` / `voltage_divider_ratio` / `crystal_load_network` / `uart_tx_rx_crossover` / `spi_bus_integrity`）。")
    lines.append("   例如：555 无稳态振荡器不仅要查 TH 与 DC 不短接（`topology_isolated`），更必须查 **TH 经电阻通向 DC 且经电阻通向 VCC**（`topology_path`，`via: [\"R*\"]`），确保定时电容存在充放电回路。")
    lines.append("7. **【同型号多实例必须对称覆盖】**：")
    lines.append("   当网表中存在多颗同型号/同类核心器件（如双 555 `U1`/`U2`、双 EEPROM、多路驱动/电源通道）时，")
    lines.append("   **必须为每一颗实例生成同等完整的供电、引脚与功能回路（`topology_path`）断言**，严禁只覆盖第一颗而漏掉第二颗。")
    lines.append("8. **【绝不照抄网表现状当期望值】**：")
    lines.append("   网表摘要是**可能包含缺陷的待测现状**（例如阻值错误、封装错误、缺定时电阻、电源网络悬空无来源）。")
    lines.append("   期望值必须严格来自**设计意图与数据手册**；绝不能因为当前网表缺少某颗电阻或某个值不同就迎合现状、跳过该断言——**让缺陷触发 FAIL 正是验收的价值**。")
    lines.append("9. **【六维全层检查，优先用专用强断言】**：")
    lines.append("   对照意图逐维覆盖：① 供电来源与多电源隔离（`power_net_supply_source`、`net_no_short_between_rails`）；")
    lines.append("   ② 核心功能回路与接口总线（`topology_path`、`pull_resistor_present`、`decoupling_cap_present`、`voltage_divider_ratio`、`crystal_load_network`、`uart_tx_rx_crossover`、`spi_bus_integrity`、`i2c_address_unique`）；")
    lines.append("   ③ 器件值/封装/立创编号与极性（`component_value`、`component_footprint`、`all_components_lcsc`、`polarized_component_orientation`）；")
    lines.append("   ④ 跨文件一致性与重新选型（`bom_netlist_match`、`bom_footprint_match`、`cpl_netlist_match`、`pcb_component_footprint`、`lcsc_reselection`、`sch_component_no_overlap`）；")
    lines.append("   ⑤ PCB 物理实现、高速多层与 DFM/DFT（`pcb_net_sync`、`pcb_net_routed`、`pcb_track_width`、`pcb_via_size` 等）；")
    lines.append("   ⑥ 生产文件交付物（`production_file`、`bom_dnp_and_value_sanity`）。")
    lines.append("   注意：无意图依据的断言不瞎加；意图明确提及的要求必须逐条落地。")
    lines.append("")
    lines.append(f"## 可用断言类型（共 {len(KIND_SPECS)} 类；格式：`kind` — 摘要 | `params` 示例）")
    lines.append("")

    for kind in sorted(KIND_SPECS):
        spec = KIND_SPECS[kind]
        ex_params = (spec.get("example") or {}).get("params", {})
        param_keys = list((spec.get("params") or {}).keys())
        keys_note = f"参数键[{','.join(param_keys)}]" if param_keys else "无参数"
        lines.append(
            f"- `{kind}`：{spec['summary']}｜{keys_note}｜"
            f"示例params=`{json.dumps(ex_params, ensure_ascii=False, separators=(',', ':'))}`"
        )

    lines.append("")
    lines.append("## 输出格式")
    lines.append("")
    lines.append("只输出一个 JSON 对象，不要任何解释文字、不要 markdown 标题。")
    lines.append("对象结构：")
    lines.append("```json")
    lines.append(
        '{\n  "case": "案例名",\n  "assertions": [\n    { "id": "...", "kind": "...", '
        '"description": "...", "source": "意图来源", "params": {} }\n  ]\n}'
    )
    lines.append("```")
    lines.append("")
    lines.append("id 必须唯一，建议用 `G-1`、`G-2` 递增编号。")

    return "\n".join(lines)


# 意图关键词 -> 高相关断言 kind 精确路由表（消除 140 类下模型拼错 kind 名与漏用专用断言）
_INTENT_KIND_ROUTES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("type-c", "usb-c", "cc1", "cc2"), ("usb_cc_and_vbus_protection", "same_name_pins", "pull_resistor_present")),
    (("tp4056", "充电", "锂电池", "prog", "ntc", "temp"), ("battery_charger_safety_network", "power_net_supply_source")),
    (("i2c", "sda", "scl", "eeprom"), ("i2c_pullup_bus_integrity", "i2c_address_unique", "pull_resistor_present")),
    (("spi", "mosi", "miso", "sck", "片选"), ("spi_bus_integrity",)),
    (("uart", "tx", "rx", "串口"), ("uart_tx_rx_crossover",)),
    (("can", "rs485", "rs-485", "120"), ("can_rs485_termination_present",)),
    (("swd", "jtag", "烧录", "调试", "swdio", "swclk"), ("debug_swd_jtag_header_present",)),
    (("nrst", "reset", "复位", "boot0", "boot1", "启动脚"), ("reset_rc_and_boot_strap",)),
    (("mosfet", "nmos", "pmos", "栅极", "泄放"), ("mosfet_gate_drive_network",)),
    (("运放", "opamp", "反馈", "跟随器"), ("opamp_feedback_stability",)),
    (("buck", "boost", "dcdc", "dc-dc", "电感", "自举", "续流"), ("buck_boost_inductor_and_diode", "ldo_buck_in_out_caps")),
    (("ldo", "稳压器", "去耦"), ("ldo_buck_in_out_caps", "decoupling_cap_present")),
    (("检流", "shunt", "开尔文", "采样电阻"), ("current_sense_kelvin_and_shunt", "voltage_divider_ratio")),
    (("sd卡", "tf卡", "emmc", "sd_cmd"), ("sd_emmc_bus_pullups",)),
    (("隔直", "交流耦合", "pcie", "serdes", "音频"), ("audio_rf_ac_coupling_cap",)),
    (("usb", "d+", "d-", "以太网", "eth"), ("ethernet_usb_differential_termination", "esd_tvs_protection_present")),
    (("晶振", "xtal", "负载电容", "天线"), ("crystal_load_network", "pcb_antenna_and_crystal_guard")),
    (("差分", "等长", "蛇形", "圆弧", "耦合", "跨分割"), (
        "pcb_diff_pair_length_match", "pcb_diff_pair_coupling_and_split",
        "pcb_diff_pair_via_symmetry", "pcb_diff_pair_skew", "pcb_net_length_window",
    )),
    (("3w", "串扰", "平行"), ("pcb_parallel_crosstalk_3w", "pcb_track_pair_clearance")),
    (("盲孔", "埋孔", "残桩", "stub", "回流过孔", "换层"), (
        "pcb_via_stub_max", "pcb_return_via_proximity", "pcb_via_span",
        "pcb_via_track_clearance", "pcb_stub_trace_max_length",
    )),
    (("六层", "八层", "四层", "叠层", "参考平面", "介质"), (
        "pcb_layer_count", "pcb_stackup", "pcb_stackup_thickness",
        "pcb_signal_layer_reference_adjacent", "pcb_reference_plane_gap",
        "pcb_layer_copper_usage_balance",
    )),
    (("过孔阵列", "载流", "散热", "热焊盘"), ("pcb_power_via_array", "pcb_thermal_via_array", "pcb_trace_current_capacity")),
    (("禁布区", "keepout", "prohibit"), ("pcb_keepout_zone_clear",)),
    (("丝印", "极性", "一脚", "1脚"), ("pcb_silkscreen_pin1_marker", "pcb_silkscreen_over_pad", "polarized_component_orientation")),
    (("测试点", "tp", "覆盖率"), ("pcb_testpoint_coverage",)),
    (("高压", "爬电", "安规", "隔离槽", "开槽"), ("pcb_creepage_hv_clearance", "pcb_slot_and_board_cutout_clearance")),
    (("立碑", "mark", "fiducial", "阻焊桥", "bga", "限高", "孔壁", "盘中孔", "安装孔", "锐角"), (
        "pcb_tombstone_pad_symmetry", "pcb_fiducial_markers_present", "pcb_solder_mask_bridge_check",
        "pcb_bga_escape_via_pitch", "pcb_component_height_zone", "pcb_via_to_via_clearance",
        "pcb_via_in_pad_check", "pcb_mounting_hole_clearance", "pcb_acid_trap_acute_angle",
    )),
    (("孤立", "拼写", "悬空"), ("net_single_pin_orphan_check", "pin_floating")),
    (("限流电阻", "led灯", "led_", "led1", "led2", "发光二极管"), ("led_current_limit_resistor", "polarized_component_orientation")),
    (("同一网络", "同网", "共网", "连接在一起"), ("pins_common_net", "net_connectivity")),
    (("位号", "标注", "编号"), ("netlist_designators_valid", "component_attribute_present")),
    (("属性", "占位符", "tbd", "缺失值", "标称值"), ("component_attribute_present", "component_value_parseable")),
    (("线宽窗口", "线宽上限", "线宽上下限", "受控阻抗", "大电流线宽"), ("pcb_track_width_window", "pcb_trace_current_capacity")),
    (("等长组", "长度偏差", "长度差", "skew"), ("pcb_net_group_length_match", "pcb_diff_pair_length_match")),
    (("过孔数", "过孔数量", "过孔上限"), ("pcb_net_via_count_limit", "pcb_via_size")),
    (("板框", "外形尺寸", "自交", "闭合多边形"), ("pcb_board_outline_valid", "pcb_board_size")),
    (("走线间距", "线到焊盘", "铜到焊盘", "过孔到焊盘", "孔距", "孔壁间距"), (
        "pcb_track_pad_clearance", "pcb_via_pad_clearance",
        "pcb_hole_to_hole_clearance", "pcb_via_to_via_clearance",
    )),
    (("孔环", "焊环", "annular"), ("pcb_pad_annular_ring", "pcb_via_annular_ring")),
    (("安装孔", "定位孔", "螺丝孔", "m3"), ("pcb_mounting_holes_present", "pcb_mounting_hole_clearance")),
    (("dnp", "不贴", "空贴", "贴片坐标", "cpl"), (
        "cpl_excludes_dnp", "cpl_designator_unique", "cpl_netlist_match",
    )),
    (("gerber", "生产文件", "钻孔文件", "图层文件"), ("gerber_members_nonempty", "production_file")),
    (("立创编号", "supplier part", "lcsc", "下单"), (
        "bom_supplier_part_present", "component_attribute_present",
        "lcsc_coverage", "lcsc_reselection",
    )),
    (("丝印压过孔", "丝印到过孔", "过孔上丝印"), ("pcb_silkscreen_over_via", "pcb_silkscreen_over_pad")),
    (("孤儿铜", "残留走线", "铜网络同步", "网络同步"), ("pcb_copper_net_sync", "pcb_net_sync")),
    (("库存", "有货", "缺货", "贴片库", "生命周期", "eol", "nrnd", "停产", "bom 成本", "bom成本"), ("lcsc_supply_status",)),
    (("降额", "derating", "额定值", "绝对最大", "耐压余量"), ("component_derating",)),
    (("结温", "热阻", "温升", "热预算", "thermal", "rθja", "rthja"), ("thermal_margin", "pcb_thermal_via_array")),
    (("spice", "仿真", "工作点", "静态工作点", "op 分析"), ("spice_operating_point",)),
)


def recommend_kinds_for_intent(intent: str, engineering_evidence: str = "") -> list[str]:
    """根据设计意图与工程事实摘要确定性推荐最相关的精确断言 kind 名（零模型开销）。"""
    blob = f"{intent}\n{engineering_evidence}".lower()
    valid = set(available_kinds())
    out: list[str] = []
    seen: set[str] = set()
    for triggers, kinds in _INTENT_KIND_ROUTES:
        if any(t in blob for t in triggers):
            for k in kinds:
                if k in valid and k not in seen:
                    seen.add(k)
                    out.append(k)
    return out


def format_recommended_kinds_hint(intent: str, engineering_evidence: str = "", *, limit: int = 18) -> str:
    """生成紧凑的「本板高相关精确 kind 速查」片段，降低模型拼错 kind 名与漏用专用断言的概率。"""
    rec = recommend_kinds_for_intent(intent, engineering_evidence)[:limit]
    if not rec:
        return ""
    lines = ["### 本板高相关精确 kind 速查（仅参考准确名称与参数键，仍须严格以设计意图为准）"]
    for k in rec:
        spec = KIND_SPECS.get(k) or {}
        pkeys = ", ".join(list((spec.get("params") or {}).keys())[:6])
        lines.append(f"- `{k}` ({pkeys})")
    return "\n".join(lines)


def netlist_summary(nl) -> str:
    """把网表压缩成模型可读的摘要。

    只提供事实，不做推断。摘要必须足够完整，否则模型会因信息不足而虚构。
    """
    lines: list[str] = []
    lines.append("## 工程网表摘要（真实数据，务必以此为准）")
    lines.append("")
    lines.append(f"器件总数：{len(nl.components)}")
    lines.append(f"网络总数：{len(nl.net_names())}")
    lines.append("")

    lines.append("### 器件清单")
    lines.append("")
    lines.append("| 位号 | 值 | 封装 | 立创编号 | 型号 |")
    lines.append("|---|---|---|---|---|")
    for des in nl.designators():
        c = nl.by_designator(des)
        lines.append(
            f"| {des} | {c.value or '-'} | {c.supplier_footprint or '-'} "
            f"| {c.supplier_part or '-'} | {c.device_name or '-'} |"
        )
    lines.append("")

    members_by_net = nl.net_members()
    lines.append("### 网络与成员引脚")
    lines.append("")
    for net in nl.net_names():
        members = members_by_net.get(net) or []
        desc = ", ".join(f"{d}.{p}" for d, p in members) if members else "(无成员)"
        lines.append(f"- **{net}**（{len(members)} 个引脚）：{desc}")
    lines.append("")

    floating = nl.floating_pins()
    lines.append("### 悬空引脚（无网络归属）")
    lines.append("")
    if floating:
        for des, pnum, pname in floating:
            label = f"{des}.{pnum}"
            if pname:
                label += f"（引脚名 {pname}）"
            lines.append(f"- {label}")
    else:
        lines.append("- 无")
    lines.append("")

    return "\n".join(lines)


