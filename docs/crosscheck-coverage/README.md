# AssertBoard 盲审覆盖矩阵（kind × 真实复核员）

> 本文件由 `python tools/build_crosscheck_coverage.py` 自动生成；CI 运行 `--check` 校验台账与仓库记录一致，且不存在 `partial` / `missing`。

## 口径

- **covered**：该断言种类至少有 3 个不同的真实复核员在 `--blind` 模式下给出合法结论（`PASS` / `FAIL` / `UNVERIFIABLE`）。
- **partial**：不足 3 个复核员（CI 不允许）。
- **missing**：该种类存在于可盲审案例的断言集，但尚无任何真实盲审记录（CI 不允许）。
- **no_local_case**：该种类只出现在单测，或只出现在缺少本地工程事实、无法构造盲审摘要的案例中；不是“判定通过”，而是**当前无法进行真实模型盲审**，如实列为缺口。

## 汇总

| 指标 | 数值 |
|---|---|
| 断言种类总数 | 144 |
| 可盲审案例 | 17 个（`breath-led`, `crystal-guard-min`, `dfm-prod-min`, `diff-pair-min`, `eight-layer-hs`, `hv-creepage-min`, `i2c-address-shared`, `i2c-pullup-min`, `ldo-3v3-min`, `led-matrix-min`, `mounting-holes-m3`, `power-snapshot-min`, `qfn-fanout-min`, `schematic-blocks-min`, `six-layer-hs`, `smt-fiducial-min`, `upstream-rc-filter`） |
| 盲审记录文件（扫描 / 含有效盲审调用） | 75 / 54 |
| covered（≥3 家） | 144 |
| partial | 0 |
| missing | 0 |
| no_local_case（无法盲审的缺口） | 0 |

## covered 明细

| kind | 复核员数 | 厂商数 | 复核员 | 可盲审案例 |
|---|---|---|---|---|
| `all_components_lcsc` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min |
| `audio_rf_ac_coupling_cap` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `battery_charger_safety_network` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `bom_dnp_and_value_sanity` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `bom_footprint_match` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `bom_netlist_match` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `bom_quantity_matches_components` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `bom_supplier_part_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `buck_boost_inductor_and_diode` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `can_rs485_termination_present` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `component_attribute_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `component_count` | 6 | 5 | deepseek/deepseek-chat, deepseek/deepseek-v4-pro, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min, power-snapshot-min, schematic-blocks-min, six-layer-hs |
| `component_derating` | 5 | 5 | deepseek/deepseek-v4-pro, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | power-snapshot-min |
| `component_footprint` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `component_lcsc` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `component_mpn_allowlist` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | i2c-pullup-min, ldo-3v3-min |
| `component_mpn_pcb_footprint_pair` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `component_value` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, six-layer-hs, upstream-rc-filter |
| `component_value_parseable` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `component_value_range` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | i2c-pullup-min, ldo-3v3-min |
| `cpl_designator_unique` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `cpl_excludes_dnp` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `cpl_netlist_match` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `crystal_load_network` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `current_sense_kelvin_and_shunt` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `debug_swd_jtag_header_present` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `decoupling_cap_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | i2c-pullup-min, ldo-3v3-min |
| `esd_tvs_protection_present` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `ethernet_usb_differential_termination` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `gerber_members_nonempty` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `i2c_address_unique` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | i2c-address-shared |
| `i2c_pullup_bus_integrity` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | i2c-pullup-min |
| `key_part_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `lcsc_coverage` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `lcsc_reselection` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `lcsc_supply_status` | 5 | 5 | deepseek/deepseek-v4-pro, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | power-snapshot-min |
| `ldo_buck_in_out_caps` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `led_current_limit_resistor` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `led_matrix_connectivity` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | led-matrix-min |
| `manual_confirm` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `manufacture_files_nonempty` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `mosfet_gate_drive_network` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `net_connectivity` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, upstream-rc-filter |
| `net_exists` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `net_forbidden_members` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `net_no_short_between_rails` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `net_single_pin_orphan_check` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `netlist_designators_valid` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `netlist_source_consistency` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `nets_all_routed` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `opamp_feedback_stability` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `pcb_acid_trap_acute_angle` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_antenna_and_crystal_guard` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | crystal-guard-min |
| `pcb_bga_escape_via_pitch` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | qfn-fanout-min |
| `pcb_board_outline_valid` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_board_size` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, crystal-guard-min, dfm-prod-min, diff-pair-min, eight-layer-hs, hv-creepage-min, i2c-pullup-min, ldo-3v3-min, led-matrix-min, qfn-fanout-min, six-layer-hs, smt-fiducial-min |
| `pcb_component_courtyard_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_component_footprint` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `pcb_component_height_zone` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_component_inside_board` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min |
| `pcb_component_rotation_alignment` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_copper_edge_clearance` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_copper_net_sync` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_cpl_match` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `pcb_creepage_hv_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | hv-creepage-min |
| `pcb_diff_pair_coupling_and_split` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_diff_pair_length_match` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_diff_pair_skew` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | diff-pair-min |
| `pcb_diff_pair_via_symmetry` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_drc_detailed_clean` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `pcb_drc_gate` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `pcb_drc_groups` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `pcb_fiducial_markers_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | smt-fiducial-min |
| `pcb_format_crosscheck` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_hole_to_hole_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_keepout_zone_clear` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_layer_copper_usage_balance` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_layer_count` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_mounting_hole_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | mounting-holes-m3 |
| `pcb_mounting_holes_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min, mounting-holes-m3 |
| `pcb_net_group_length_match` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_net_length_window` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_net_routed` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_net_sync` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_net_track_layers` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_net_via_count_limit` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_pad_annular_ring` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_pad_distance` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_pad_to_pad_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_parallel_crosstalk_3w` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_parse_integrity` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, eight-layer-hs, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_pour_net` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_power_via_array` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_reference_plane_gap` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | six-layer-hs |
| `pcb_return_via_proximity` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_signal_layer_reference_adjacent` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_silkscreen_over_pad` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_silkscreen_over_via` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_silkscreen_pin1_marker` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_slot_and_board_cutout_clearance` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_solder_mask_bridge_check` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_stackup` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, upstream-rc-filter |
| `pcb_stackup_thickness` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `pcb_stub_trace_max_length` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | six-layer-hs |
| `pcb_testpoint_coverage` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_thermal_via_array` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs |
| `pcb_tombstone_pad_symmetry` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_trace_current_capacity` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | dfm-prod-min |
| `pcb_track_pad_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_track_pair_clearance` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | six-layer-hs |
| `pcb_track_width` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_track_width_window` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_via_annular_ring` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_via_in_pad_check` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | six-layer-hs |
| `pcb_via_pad_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_via_size` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `pcb_via_span` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_via_stub_max` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | eight-layer-hs, six-layer-hs |
| `pcb_via_to_via_clearance` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `pcb_via_track_clearance` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | six-layer-hs |
| `pin_floating` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `pin_voltage_window` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `pins_common_net` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | dfm-prod-min |
| `polarized_component_orientation` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | ldo-3v3-min |
| `power_net_supply_source` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `power_sequencing_enable_pull` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | schematic-blocks-min |
| `production_file` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `pull_resistor_present` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | i2c-pullup-min |
| `reset_rc_and_boot_strap` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `runtime_board_size` | 3 | 3 | deepseek/deepseek-chat, minimax/minimax-m4, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `runtime_component_count` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `runtime_lcsc_reselection` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `same_name_pins` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, ldo-3v3-min |
| `sch_component_no_overlap` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `sch_erc_clean` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | upstream-rc-filter |
| `sd_emmc_bus_pullups` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `spi_bus_integrity` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `spice_operating_point` | 5 | 5 | deepseek/deepseek-v4-pro, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | power-snapshot-min |
| `thermal_margin` | 5 | 5 | deepseek/deepseek-v4-pro, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | power-snapshot-min |
| `topology_isolated` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min |
| `topology_path` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led, dfm-prod-min, i2c-pullup-min, ldo-3v3-min, six-layer-hs |
| `uart_tx_rx_crossover` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |
| `usb_cc_and_vbus_protection` | 5 | 5 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3, zeoapi/gpt-6.2-astra | breath-led |
| `voltage_divider_ratio` | 4 | 4 | deepseek/deepseek-chat, gemini/gemini-4-neon, minimax/minimax-m4, moonshot/kimi-k3 | schematic-blocks-min |

## 无本地工程事实、无法盲审的 kind

