# 统一缺陷注入基准（17 案例 / 100+ 缺陷）

> 本文件由 `python tools/run_defect_benchmark.py` 自动生成。所有变体均复制真实案例工程文件、
> 用脚本精确改写导出文件或 PCB 文件后跑完整断言引擎；原始案例目录只读。

## 总览

| 指标 | 数值 |
|---|---|
| 覆盖案例 | 17 个（`breath-led`, `crystal-guard-min`, `dfm-prod-min`, `diff-pair-min`, `eight-layer-hs`, `hv-creepage-min`, `i2c-pullup-min`, `i2c-address-shared`, `ldo-3v3-min`, `led-matrix-min`, `mounting-holes-m3`, `power-snapshot-min`, `qfn-fanout-min`, `schematic-blocks-min`, `six-layer-hs`, `smt-fiducial-min`, `upstream-rc-filter`） |
| 注入缺陷（非对照） | 152 |
| 检出缺陷 | 152 |
| 缺陷检出率 | 100.0% |
| 预期断言检查 / 命中 | 176 / 176（100.0%） |
| 预期断言 UNVERIFIABLE 次数 | 0 |
| 对照组误报案例数 | 0 |
| 预期断言未命中缺陷 | 无 |

## 分案例结果

| 案例 | 注入缺陷 | 检出 | 检出率 | 预期断言命中（缺陷数） | 未命中预期断言 | 完全未检出 | 对照组新 FAIL |
|---|---|---|---|---|---|---|---|
| `breath-led` | 13 | 13 | 100.0% | 13/13 | 无 | 无 | 无（零误报） |
| `crystal-guard-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `dfm-prod-min` | 37 | 37 | 100.0% | 37/37 | 无 | 无 | 无（零误报） |
| `diff-pair-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `eight-layer-hs` | 10 | 10 | 100.0% | 10/10 | 无 | 无 | 无（零误报） |
| `hv-creepage-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `i2c-pullup-min` | 6 | 6 | 100.0% | 6/6 | 无 | 无 | 无（零误报） |
| `i2c-address-shared` | 1 | 1 | 100.0% | 1/1 | 无 | 无 | 无（零误报） |
| `ldo-3v3-min` | 30 | 30 | 100.0% | 30/30 | 无 | 无 | 无（零误报） |
| `led-matrix-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `mounting-holes-m3` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `power-snapshot-min` | 8 | 8 | 100.0% | 8/8 | 无 | 无 | 无（零误报） |
| `qfn-fanout-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `schematic-blocks-min` | 17 | 17 | 100.0% | 17/17 | 无 | 无 | 无（零误报） |
| `six-layer-hs` | 8 | 8 | 100.0% | 8/8 | 无 | 无 | 无（零误报） |
| `smt-fiducial-min` | 2 | 2 | 100.0% | 2/2 | 无 | 无 | 无（零误报） |
| `upstream-rc-filter` | 8 | 8 | 100.0% | 8/8 | 无 | 无 | 无（零误报） |

## 按断言 kind 汇总（检出率 / UNVERIFIABLE 原因）

| kind | 覆盖缺陷数 | 预期检查 | 命中 | 命中率 | UNVERIFIABLE（缺陷:原因） | 未命中 |
|---|---|---|---|---|---|---|
| `all_components_lcsc` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `audio_rf_ac_coupling_cap` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `battery_charger_safety_network` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `bom_footprint_match` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `bom_netlist_match` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `bom_quantity_matches_components` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `bom_supplier_part_present` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `buck_boost_inductor_and_diode` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `can_rs485_termination_present` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_attribute_present` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `component_count` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_derating` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `component_footprint` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_lcsc` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_mpn_allowlist` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_mpn_pcb_footprint_pair` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `component_value` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `component_value_parseable` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `cpl_designator_unique` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `cpl_excludes_dnp` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `cpl_netlist_match` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `crystal_load_network` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `current_sense_kelvin_and_shunt` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `debug_swd_jtag_header_present` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `esd_tvs_protection_present` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `ethernet_usb_differential_termination` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `gerber_members_nonempty` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `i2c_address_unique` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `lcsc_reselection` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `lcsc_supply_status` | 3 | 5 | 5 | 100.0% | 无 | 无 |
| `led_current_limit_resistor` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `led_matrix_connectivity` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `manufacture_files_nonempty` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `mosfet_gate_drive_network` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `net_connectivity` | 7 | 7 | 7 | 100.0% | 无 | 无 |
| `net_exists` | 6 | 6 | 6 | 100.0% | 无 | 无 |
| `net_forbidden_members` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `net_no_short_between_rails` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `netlist_designators_valid` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `netlist_source_consistency` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `nets_all_routed` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `opamp_feedback_stability` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_antenna_and_crystal_guard` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_bga_escape_via_pitch` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_board_outline_valid` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_board_size` | 4 | 4 | 4 | 100.0% | 无 | 无 |
| `pcb_component_footprint` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `pcb_component_inside_board` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_copper_net_sync` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_cpl_match` | 4 | 4 | 4 | 100.0% | 无 | 无 |
| `pcb_creepage_hv_clearance` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_diff_pair_coupling_and_split` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_diff_pair_length_match` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_diff_pair_skew` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_diff_pair_via_symmetry` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_fiducial_markers_present` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_hole_to_hole_clearance` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_keepout_zone_clear` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_layer_count` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `pcb_mounting_hole_clearance` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_mounting_holes_present` | 3 | 4 | 4 | 100.0% | 无 | 无 |
| `pcb_net_group_length_match` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_net_routed` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `pcb_net_sync` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `pcb_net_via_count_limit` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_pad_annular_ring` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_parallel_crosstalk_3w` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_parse_integrity` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_power_via_array` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_reference_plane_gap` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_return_via_proximity` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_silkscreen_over_via` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_silkscreen_pin1_marker` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_stackup` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_stackup_thickness` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_testpoint_coverage` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_thermal_via_array` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_track_pad_clearance` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_track_width` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_track_width_window` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_via_annular_ring` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_via_pad_clearance` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_via_size` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `pcb_via_span` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pcb_via_track_clearance` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `pin_floating` | 3 | 3 | 3 | 100.0% | 无 | 无 |
| `pins_common_net` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `power_sequencing_enable_pull` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `production_file` | 4 | 4 | 4 | 100.0% | 无 | 无 |
| `reset_rc_and_boot_strap` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `runtime_board_size` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `same_name_pins` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `sd_emmc_bus_pullups` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `spi_bus_integrity` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `spice_operating_point` | 2 | 2 | 2 | 100.0% | 无 | 无 |
| `thermal_margin` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `topology_isolated` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `topology_path` | 4 | 4 | 4 | 100.0% | 无 | 无 |
| `uart_tx_rx_crossover` | 1 | 1 | 1 | 100.0% | 无 | 无 |
| `voltage_divider_ratio` | 1 | 1 | 1 | 100.0% | 无 | 无 |

## 全部变体明细

| 案例 | 缺陷 | 名称 | 层 | 是否检出 | 命中预期 | 未命中预期 | 新 FAIL 数 |
|---|---|---|---|---|---|---|---|
| `breath-led` | D01 | 器件值与意图不符 | netlist | 是 | B1-27, B1-3b | — | 2 |
| `breath-led` | D02 | 器件库属性封装被改（BOM 与网表互相矛盾） | netlist | 是 | B1-15c, B1-27 | — | 2 |
| `breath-led` | D03 | 电源引脚漏接 | netlist | 是 | B1-2 | — | 2 |
| `breath-led` | D04 | 同名多引脚漏接 | netlist | 是 | B1-2, B1-7a | — | 3 |
| `breath-led` | D05 | 立创编号缺失 | netlist | 是 | B1-5d | — | 1 |
| `breath-led` | D06 | 网络归属错误（标签锚点邻近） | netlist | 是 | B1-1b | — | 3 |
| `breath-led` | D07 | PCB 未与原理图同步 | pcb | 是 | B3-2 | — | 2 |
| `breath-led` | D08 | 网络未布通 | pcb | 是 | B3-3 | — | 1 |
| `breath-led` | D09 | 器件摆出板框 | pcb | 是 | B3-4, B3-5 | — | 3 |
| `breath-led` | D10 | 线宽低于设计规则下限 | pcb | 是 | B3-6 | — | 1 |
| `breath-led` | D11 | BOM 遗漏器件 | bom | 是 | B1-15 | — | 1 |
| `breath-led` | D12 | 坐标文件位号错误 | cpl | 是 | B1-15b, B3-5 | — | 2 |
| `breath-led` | D13 | 生产文件损坏 | gerber | 是 | B1-17a | — | 1 |
| `crystal-guard-min` | CG01 | 噪声走线穿越晶振 Y1 禁布区 | pcb | 是 | X-CRY-1 | — | 1 |
| `crystal-guard-min` | CG02 | 板框宽度收缩（30mm → 22.86mm） | pcb | 是 | CRY-BASE-1 | — | 1 |
| `dfm-prod-min` | G01 | 丝印压覆过孔铜环 | pcb | 是 | DFM-01 | — | 2 |
| `dfm-prod-min` | G02 | 公共电源节点断链 | netlist | 是 | DFM-02 | — | 4 |
| `dfm-prod-min` | G03 | 网表位号非法 | netlist | 是 | DFM-03 | — | 6 |
| `dfm-prod-min` | G04 | 通孔焊盘孔环过窄 | pcb | 是 | DFM-04 | — | 1 |
| `dfm-prod-min` | G05 | CPL 位号重复 | cpl | 是 | DFM-05 | — | 3 |
| `dfm-prod-min` | G06 | BOM 缺失立创编号 | bom | 是 | DFM-06 | — | 1 |
| `dfm-prod-min` | G07 | I2C 组内长度偏差超限 | pcb | 是 | DFM-07 | — | 2 |
| `dfm-prod-min` | G08 | 通孔孔径超出安装孔窗口 | pcb | 是 | DFM-08 | — | 1 |
| `dfm-prod-min` | G09 | DNP 位号仍出现在 CPL | bom | 是 | DFM-09 | — | 1 |
| `dfm-prod-min` | G10 | Gerber 图层条目内容过短 | gerber | 是 | DFM-10 | — | 1 |
| `dfm-prod-min` | G11 | 器件 Value 无法解析 | netlist | 是 | DFM-11 | — | 2 |
| `dfm-prod-min` | G12 | 过孔侵入异网焊盘 | pcb | 是 | DFM-12 | — | 1 |
| `dfm-prod-min` | G13 | 孔到孔间距不足 | pcb | 是 | DFM-13 | — | 2 |
| `dfm-prod-min` | G14 | 走线宽度超上限 | pcb | 是 | DFM-14 | — | 1 |
| `dfm-prod-min` | G15 | PCB 残留孤儿铜网络 | pcb | 是 | DFM-15 | — | 2 |
| `dfm-prod-min` | G16 | 走线穿越异网焊盘 | pcb | 是 | DFM-16 | — | 1 |
| `dfm-prod-min` | G17 | 关键属性为占位符 | netlist | 是 | DFM-17 | — | 1 |
| `dfm-prod-min` | G18 | 板框自交 | pcb | 是 | DFM-18 | — | 1 |
| `dfm-prod-min` | G19 | GND 过孔数量超上限 | pcb | 是 | DFM-19 | — | 2 |
| `dfm-prod-min` | G20 | 公共电源节点断链（R1.2→SDA） | netlist | 是 | DFM-02 | — | 4 |
| `dfm-prod-min` | G21 | 网表位号格式非法（1R） | netlist | 是 | DFM-03 | — | 7 |
| `dfm-prod-min` | G22 | 通孔焊盘孔环过窄（外径 50mil） | pcb | 是 | DFM-04 | — | 1 |
| `dfm-prod-min` | G23 | CPL 位号重复（C1 出现两次） | cpl | 是 | DFM-05 | — | 3 |
| `dfm-prod-min` | G24 | BOM 缺失立创编号（N/A） | bom | 是 | DFM-06 | — | 1 |
| `dfm-prod-min` | G25 | I2C 组内长度偏差超限（SCL 加长） | pcb | 是 | DFM-07 | — | 2 |
| `dfm-prod-min` | G26 | 通孔孔径超上限（60mil） | pcb | 是 | DFM-08 | — | 2 |
| `dfm-prod-min` | G27 | DNP 位号仍出现在 CPL（R1） | bom | 是 | DFM-09 | — | 1 |
| `dfm-prod-min` | G28 | Gerber 底层线路层过短（GBL） | gerber | 是 | DFM-10 | — | 1 |
| `dfm-prod-min` | G29 | 电容 Value 无法解析（nonsense） | netlist | 是 | DFM-11 | — | 2 |
| `dfm-prod-min` | G30 | 过孔侵入异网焊盘（U1.6 SCL） | pcb | 是 | DFM-12 | — | 3 |
| `dfm-prod-min` | G31 | 孔到孔间距不足（过孔另一侧） | pcb | 是 | DFM-13 | — | 2 |
| `dfm-prod-min` | G32 | 走线宽度低于下限（5mil） | pcb | 是 | DFM-14 | — | 1 |
| `dfm-prod-min` | G33 | PCB 残留孤儿铜网络（过孔） | pcb | 是 | DFM-15 | — | 2 |
| `dfm-prod-min` | G34 | 走线穿越异网焊盘（U1.6 SCL） | pcb | 是 | DFM-16 | — | 1 |
| `dfm-prod-min` | G35 | 关键属性为占位符（Value 空 + MPN TBD） | netlist | 是 | DFM-17 | — | 1 |
| `dfm-prod-min` | G36 | 板框自交（反向蝴蝶结） | pcb | 是 | DFM-18 | — | 1 |
| `dfm-prod-min` | G37 | GND 过孔数量超上限（第二颗） | pcb | 是 | DFM-19 | — | 2 |
| `diff-pair-min` | DP01 | 差分对长度偏斜超限（runtime 测得偏斜 13.7mm > 4mm） | runtime | 是 | X-DIFF-1 | — | 1 |
| `diff-pair-min` | DP02 | 板框宽度收缩（30mm → 22.86mm） | pcb | 是 | DP-BASE-1 | — | 1 |
| `eight-layer-hs` | E01 | 八层板退化为六层板 | pcb | 是 | EL-5 | — | 1 |
| `eight-layer-hs` | E02 | 圆弧蛇形等长失配 | pcb | 是 | EL-10 | — | 1 |
| `eight-layer-hs` | E03 | 差分对内耦合间距超限 | pcb | 是 | EL-11 | — | 1 |
| `eight-layer-hs` | E04 | 差分对跨参考平面分割 | pcb | 是 | EL-11 | — | 1 |
| `eight-layer-hs` | E05 | 内层平行时钟违反 3W 串扰间距 | pcb | 是 | EL-15 | — | 1 |
| `eight-layer-hs` | E06 | 电源过孔阵列数量与载流不足 | pcb | 是 | EL-16 | — | 1 |
| `eight-layer-hs` | E07 | 热焊盘散热过孔孔径超防漏锡上限 | pcb | 是 | EL-17 | — | 1 |
| `eight-layer-hs` | E08 | 器件丝印位号隐藏与 1 脚标识缺失 | pcb | 是 | EL-18 | — | 1 |
| `eight-layer-hs` | E09 | 关键网络测试点覆盖率不足 | pcb | 是 | EL-19 | — | 2 |
| `eight-layer-hs` | E10 | 天线禁布区 Keepout 违规走线侵入 | pcb | 是 | EL-20 | — | 1 |
| `hv-creepage-min` | HV01 | GND 走线逼近 HV_DC 焊盘（< 2mm） | pcb | 是 | X-HV-1 | — | 1 |
| `hv-creepage-min` | HV02 | 板框宽度收缩（30mm → 22.86mm） | pcb | 是 | HV-BASE-1 | — | 1 |
| `i2c-pullup-min` | E01 | I2C 上拉缺失 | netlist | 是 | C1-1, C1-2, C1-7a | — | 6 |
| `i2c-pullup-min` | E02 | I2C 地址引脚配置错误 | netlist | 是 | C1-1, C1-6 | — | 3 |
| `i2c-pullup-min` | E03 | 封装与 BOM 不匹配 | bom | 是 | C1-8c | — | 1 |
| `i2c-pullup-min` | E04 | PCB 网络未布通 | pcb | 是 | C2-3 | — | 1 |
| `i2c-pullup-min` | E05 | PCB 未与原理图同步 | pcb | 是 | C2-2 | — | 1 |
| `i2c-pullup-min` | E06 | 板上封装错误（IC） | pcb | 是 | C2-9 | — | 1 |
| `i2c-address-shared` | I01 | 同一 I²C 总线地址冲突 | netlist | 是 | I2C-ADDR | — | 1 |
| `ldo-3v3-min` | F01 | 输入电容未接 | netlist | 是 | D1-1, D1-7a, D1-8a | — | 7 |
| `ldo-3v3-min` | F02 | 散热 tab 未接输出 | netlist | 是 | D1-1, D1-3, D1-7c | — | 5 |
| `ldo-3v3-min` | F03 | LED 极性反接 | netlist | 是 | D1-1 | — | 3 |
| `ldo-3v3-min` | F04 | 封装与 BOM 不匹配 | bom | 是 | D1-9c | — | 1 |
| `ldo-3v3-min` | F05 | PCB 网络未布通 | pcb | 是 | D2-3 | — | 1 |
| `ldo-3v3-min` | F06 | PCB 未与原理图同步 | pcb | 是 | D2-2 | — | 2 |
| `ldo-3v3-min` | F07 | 器件摆出板框 | pcb | 是 | D2-4, D2-5 | — | 3 |
| `ldo-3v3-min` | F08 | 板上封装被换成错误封装 | pcb | 是 | D2-9e | — | 1 |
| `ldo-3v3-min` | F09 | 线宽低于工艺下限 | pcb | 是 | D2-6 | — | 1 |
| `ldo-3v3-min` | F10 | 坐标文件位号错误 | cpl | 是 | D1-9b, D2-5 | — | 2 |
| `ldo-3v3-min` | F11 | 生产文件损坏 | gerber | 是 | D1-10a | — | 1 |
| `ldo-3v3-min` | F12 | BOM 遗漏器件 | bom | 是 | D1-9a | — | 1 |
| `ldo-3v3-min` | F13 | 器件值错误 | netlist | 是 | D1-4a | — | 2 |
| `ldo-3v3-min` | F14 | 库属性封装错误 | netlist | 是 | D1-5b | — | 2 |
| `ldo-3v3-min` | F15 | 立创编号缺失 | netlist | 是 | D1-6d, D1-6h | — | 2 |
| `ldo-3v3-min` | F16 | 器件缺失 | netlist | 是 | D1-0 | — | 9 |
| `ldo-3v3-min` | F17 | 板框尺寸错误 | pcb | 是 | D2-0 | — | 1 |
| `ldo-3v3-min` | F18 | PCB 记录损坏 | pcb | 是 | D2-8 | — | 1 |
| `ldo-3v3-min` | F19 | 网表导出被截断 | netlist | 是 | D1-10b | — | 15 |
| `ldo-3v3-min` | F20 | 输出电容未接 | netlist | 是 | D1-7c, D1-8b | — | 6 |
| `ldo-3v3-min` | F21 | 指示灯链路断开 | netlist | 是 | D1-7d, D1-8c | — | 6 |
| `ldo-3v3-min` | F22 | 输入电容错接 | netlist | 是 | D1-7b, D1-8e | — | 6 |
| `ldo-3v3-min` | F23 | 违规过孔 | pcb | 是 | D2-7 | — | 1 |
| `ldo-3v3-min` | F24 | 板上封装错误（IC） | pcb | 是 | D2-9a | — | 1 |
| `ldo-3v3-min` | F25 | 铜层数错误 | pcb | 是 | D2-1 | — | 1 |
| `ldo-3v3-min` | F26 | 网表文件损坏（非 JSON） | netlist | 是 | D1-10b | — | 1 |
| `ldo-3v3-min` | F27 | LED 无限流电阻（直接跨电源） | netlist | 是 | D1-11 | — | 5 |
| `ldo-3v3-min` | F28 | 稳压器错料号（封装未变） | netlist | 是 | X-LDO-6, X-LDO-8 | — | 2 |
| `ldo-3v3-min` | F29 | 输入输出电源轨 0Ω 短接 | netlist | 是 | X-LDO-10 | — | 9 |
| `ldo-3v3-min` | F30 | 输出电容错挂输入轨 | netlist | 是 | X-LDO-11 | — | 6 |
| `led-matrix-min` | LM01 | LED1 行网络断接（runtime 引脚表 ROW0 → ROW_OPEN） | runtime | 是 | X-LED-1 | — | 1 |
| `led-matrix-min` | LM02 | LED2 列网络重叠（runtime 引脚表 COL1 → COL0） | runtime | 是 | X-LED-1 | — | 1 |
| `mounting-holes-m3` | MH01 | 非豁免走线侵入 H1 安装孔净空 | pcb | 是 | X-MH-1 | — | 1 |
| `mounting-holes-m3` | MH02 | M3 安装孔孔径缩小（125.984 → 40 mil） | pcb | 是 | MH-1, MH-2 | — | 2 |
| `power-snapshot-min` | P01 | LCSC 库存不足（C6186 降至 10 颗） | snapshot | 是 | PSM-SUP-BUDGET, PSM-SUP-STOCK | — | 2 |
| `power-snapshot-min` | P02 | 器件生命周期转为 EOL（C20917） | snapshot | 是 | PSM-SUP-BUDGET, PSM-SUP-STOCK | — | 2 |
| `power-snapshot-min` | P03 | 采购总成本超预算（C6186 单价涨至 0.50 USD） | snapshot | 是 | PSM-SUP-BUDGET | — | 1 |
| `power-snapshot-min` | P04 | Q1 VDS 降额越限（vds_max 降至 6.0V） | snapshot | 是 | PSM-DER-Q1-VDS | — | 1 |
| `power-snapshot-min` | P05 | U1 VIN 降额越限（vin_max 降至 6.0V） | snapshot | 是 | PSM-DER-U1-VIN | — | 1 |
| `power-snapshot-min` | P06 | U1 室温结温超限（RθJA 升至 250°C/W） | snapshot | 是 | PSM-TH-U1-AMBIENT25 | — | 1 |
| `power-snapshot-min` | P07 | SPICE 节点电压越窗（3v3 跌至 3.05V） | snapshot | 是 | PSM-SP-NODES | — | 1 |
| `power-snapshot-min` | P08 | SPICE 支路电流越窗（v_ldo 升至 -0.35A） | snapshot | 是 | PSM-SP-CURRENTS | — | 1 |
| `qfn-fanout-min` | QF01 | QFN 扇出过孔间距过近（< 1.0mm） | pcb | 是 | X-QFN-1 | — | 1 |
| `qfn-fanout-min` | QF02 | QFN 扇出过孔钻孔超上限（> 0.4mm） | pcb | 是 | X-QFN-1 | — | 1 |
| `schematic-blocks-min` | S01 | 充电 PROG 电阻误配（R1=10kΩ） | netlist | 是 | X-SCH-1 | — | 1 |
| `schematic-blocks-min` | S02 | Buck 功率电感误配（L1=10uH） | netlist | 是 | X-SCH-2 | — | 1 |
| `schematic-blocks-min` | S03 | EN 上拉断开（R2.2 改接 OPEN_EN） | netlist | 是 | X-SCH-3 | — | 1 |
| `schematic-blocks-min` | S04 | 分压比偏移（R4=100kΩ） | netlist | 是 | X-SCH-4 | — | 1 |
| `schematic-blocks-min` | S06 | 复位上拉阻值越窗（R6=100kΩ） | netlist | 是 | X-SCH-6 | — | 1 |
| `schematic-blocks-min` | S07 | 晶振负载电容失配（C5=47pF） | netlist | 是 | X-SCH-7 | — | 1 |
| `schematic-blocks-min` | S08 | SWD 时钟脚断线（J1.2 改接 NC_SWCLK） | netlist | 是 | X-SCH-8 | — | 1 |
| `schematic-blocks-min` | S09 | UART TX/RX 未交叉（交换 J2.1/J2.2） | netlist | 是 | X-SCH-9 | — | 1 |
| `schematic-blocks-min` | S10 | ESD TVS 断线（D2.1 改接 NC_ESD） | netlist | 是 | X-SCH-10 | — | 1 |
| `schematic-blocks-min` | S11 | USB 差分串联匹配失配（R8=47Ω） | netlist | 是 | X-SCH-11 | — | 1 |
| `schematic-blocks-min` | S12 | CAN 终端电阻错误（R10=10kΩ） | netlist | 是 | X-SCH-12 | — | 1 |
| `schematic-blocks-min` | S13 | 音频耦合电容误配（C7=100nF） | netlist | 是 | X-SCH-13 | — | 1 |
| `schematic-blocks-min` | S14 | 检流电阻误配（R11=100mΩ） | netlist | 是 | X-SCH-14 | — | 1 |
| `schematic-blocks-min` | S15 | 运放负反馈开路（R12.2 改接 NC_OP） | netlist | 是 | X-SCH-15 | — | 1 |
| `schematic-blocks-min` | S16 | MOSFET 栅极驱动电阻误配（R13=1kΩ） | netlist | 是 | X-SCH-16 | — | 1 |
| `schematic-blocks-min` | S17 | SPI 片选冲突（U11.4 改接 SPI_CS0） | netlist | 是 | X-SCH-17 | — | 1 |
| `schematic-blocks-min` | S18 | SD 上拉阻值越窗（R16=100kΩ） | netlist | 是 | X-SCH-18 | — | 1 |
| `six-layer-hs` | S01 | 内层铜层停用退化为四层板 | pcb | 是 | SL-5 | — | 1 |
| `six-layer-hs` | S02 | 高速差分改用通孔破坏盲埋孔跨层 | pcb | 是 | SL-12, SL-16 | — | 2 |
| `six-layer-hs` | S03 | 差分换层过孔不对称拉远 | pcb | 是 | SL-16 | — | 3 |
| `six-layer-hs` | S04 | 差分正负线长度失配 | pcb | 是 | SL-15 | — | 2 |
| `six-layer-hs` | S05 | 内层 GND 参考平面缺铜 | pcb | 是 | SL-19 | — | 1 |
| `six-layer-hs` | S06 | 换层回流过孔未桥接参考层 | pcb | 是 | SL-20 | — | 1 |
| `six-layer-hs` | S07 | 内层 GND 过孔逼近 HS_P 走线 | pcb | 是 | SL-18 | — | 1 |
| `six-layer-hs` | S08 | 过孔焊环宽度不足 | pcb | 是 | SL-13, SL-14 | — | 2 |
| `smt-fiducial-min` | FD01 | 三颗 Mark 点共线 | pcb | 是 | X-FID-1 | — | 1 |
| `smt-fiducial-min` | FD02 | 缺失第 3 颗 Mark 点 FID3 | pcb | 是 | X-FID-1 | — | 1 |
| `upstream-rc-filter` | UR01 | R1.2 脱离 OUT 网络（断路） | netlist | 是 | RC-1 | — | 1 |
| `upstream-rc-filter` | UR02 | 板框尺寸超差（runtime pcbInfo 984×787 → 1500×787 mil） | runtime | 是 | RC-4 | — | 1 |
| `upstream-rc-filter` | UR03 | 铜层数不符（runtime 2 层 → 一致的 4 层叠层） | runtime | 是 | RC-5 | — | 1 |
| `upstream-rc-filter` | UR04 | 原理图与 PCB 网表不同源（pinDiffCount=1） | runtime | 是 | RC-6 | — | 1 |
| `upstream-rc-filter` | UR05 | 存在未布线网络（runtime 未布线 0 → 1） | runtime | 是 | RC-7 | — | 1 |
| `upstream-rc-filter` | UR06 | 叠层总厚超标（runtime 62.994 → 95.0 mil ≈ 2.41mm） | runtime | 是 | X-UP-3 | — | 1 |
| `upstream-rc-filter` | UR07 | 原理图 BOM 数量与器件数不一致（3 → 2） | runtime | 是 | X-UP-4 | — | 1 |
| `upstream-rc-filter` | UR08 | Gerber 导出文件为空（size=0） | runtime | 是 | X-UP-6 | — | 1 |
