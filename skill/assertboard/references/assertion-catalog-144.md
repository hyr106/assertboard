# AssertBoard 144 类断言全目录速查（按工程域分类）

> 由 `src/assertboard/llm/prompt.py` 中的 `KIND_SPECS` 与 `src/assertboard/severity.py` 中的默认分级同步生成（共 144 类）。任何手写断言或 `assertboard generate` 均须严格使用下表精确 `kind` 名称与参数键，禁止杜撰未注册类型。逐条规格、默认严重度、UNVERIFIABLE 原因码与补齐建议、关联 `suggest` 模板包可用 `python -m assertboard kinds --describe <kind> --json` 查询全量字段。

## 一、电路拓扑、网络连通与器件属性（25 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `net_connectivity` | `blocker` | 指定引脚必须属于指定网络 | `connections` |
| `pin_voltage_window` | `blocker` | 引脚实际连接的电源网络，其声明电压区间必须完全落在引脚允许区间内 | `designator`, `pin`, `allowed_v`, `rails_v` |
| `pin_floating` | `major` | 悬空引脚集合必须等于预期集合 | `expected`, `allow_extra` |
| `same_name_pins` | `blocker` | 同名多引脚必须全部接入网络 | `designator`, `pins`, `net` |
| `net_exists` | `major` | 指定网络必须存在，且成员数符合预期 | `net`, `min_members`, `members` |
| `net_forbidden_members` | `blocker` | 指定引脚不得接入指定原理图网络 | `net`, `members` |
| `component_value` | `major` | 器件值必须等于设计意图 | `designator`, `value` |
| `component_value_range` | `major` | 电阻、电容或电感的工程标称值须在设计明确要求的范围内 | `designator`, `unit`, `min_si`, `max_si` |
| `component_mpn_allowlist` | `major` | 原理图器件的厂商型号必须在设计方明确批准的型号列表中 | `designator`, `allowed_mpn` |
| `component_mpn_pcb_footprint_pair` | `major` | 网表厂商型号和 PCB 实际封装 UUID 必须是批准清单中同一项的组合 | `designator`, `allowed_parts` |
| `component_footprint` | `major` | 器件封装必须等于设计意图 | `designator`, `footprint` |
| `component_lcsc` | `major` | 器件必须有立创编号，且符合预期 | `designator`, `lcsc` |
| `all_components_lcsc` | `major` | 全部器件必须有立创编号 | `exclude` |
| `component_count` | `major` | 器件总数必须符合预期 | `count` |
| `topology_path` | `blocker` | 两个端点之间必须存在仅经由指定类别器件的通路 | `from`, `to`, `via`, `max_hops`, `exclude_nets` |
| `topology_isolated` | `blocker` | 两个端点之间不得直接短接，且不得存在经由指定类别器件的异常通路。注意：检查电源隔离时务必在 exclude_nets 排除 GND 且不要把电容 C 放进 via；若两端本就应经某电阻相连（如 555 的 TH 与 DC 经定时电阻相连），不要把 R 放进 topology_isolated 的 via，而应用 net_connectivity 确认分属不同网络并配对 topology_path(via=["R"]) 核对正向电阻通路 | `from`, `to`, `via`, `max_hops`, `exclude_nets`, `allow_same_net` |
| `power_net_supply_source` | `blocker` | 板内供电网络必须有供电来源（可追溯到供电入口网络） | `power_net`, `entry_nets`, `source_connectors`, `via`, `max_hops`, `exclude_nets`, `datasheet` |
| `sch_erc_clean` | `blocker` | 原理图 ERC 不得有 error / fatalError（运行时取证，需 lceda-pro CLI） | `fail_on_warning` |
| `sch_component_no_overlap` | `minor` | 原理图同一图页内器件的画布包围盒不得相交（运行时取证，需 lceda-pro CLI） | （无参数） |
| `pull_resistor_present` | `major` | 检查指定信号网络是否各经电阻连接至指定电源/地轨（上拉/下拉），并可选核对阻值窗口 | `nets`, `rail_net`, `value_range_ohm`, `resistor_prefixes` |
| `decoupling_cap_present` | `major` | 检查目标 IC 电源引脚是否配备跨接电源/地的去耦电容、容值是否在窗，并可选校核 PCB 距离 | `designator`, `power_pin`, `power_net`, `gnd_net`, `min_cap_count`, `cap_range_f`, `max_distance_mm` |
| `voltage_divider_ratio` | `major` | 检查 feedback/采样分压网络 input_net→mid_net→gnd_net 的等效分压比与反推输出电压区间 | `input_net`, `mid_net`, `gnd_net`, `ratio_range`, `vref_v`, `expected_vout_range_v` |
| `polarized_component_orientation` | `blocker` | 检查极性器件（电解电容/钽电容/二极管/LED/TVS）正负极接向，防止反接上电损坏 | `components` |
| `net_no_short_between_rails` | `blocker` | 检查多个声明的电源/地网络之间不存在未授权的零欧姆/低阻桥接短接 | `rails`, `allow_bridge_designators`, `check_zero_ohm_resistors` |
| `net_single_pin_orphan_check` | `minor` | 检查全网表是否存在仅连接 1 个引脚的孤立命名网络（高概率为网络标号拼写错误导致断连） | `exempt_nets`, `exempt_prefixes` |

## 二、接口、总线、时钟、调试、模拟与电源安全（21 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `i2c_address_unique` | `blocker` | 同一 SDA/SCL 网络对上的已声明 I²C 从机，7 位地址必须唯一 | `devices`, `low_net`, `high_net` |
| `esd_tvs_protection_present` | `major` | 检查外部接口信号网络是否接入带参考地的 ESD/TVS 保护器件，并可选核对距接口连接器的 PCB 距离 | `nets`, `gnd_net`, `esd_designators`, `esd_prefixes`, `connector_designator`, `max_distance_mm` |
| `crystal_load_network` | `major` | 检查晶振两端负载电容完整性、容值与对称性，并可选校验连至 MCU 及 PCB 距离 | `crystal_designator`, `pin_a`, `pin_b`, `gnd_net`, `cap_range_f`, `max_cap_mismatch_pct`, `mcu_designator`, `max_distance_mm` |
| `uart_tx_rx_crossover` | `major` | 检查两器件间 UART TX↔RX 是否正确交叉互连，拦截 TX-TX/RX-RX 直连反接与短接 | `device_a`, `device_b`, `allow_series_resistor` |
| `spi_bus_integrity` | `major` | 检查 SPI 主从机 SCK/MOSI/MISO 四线连通以及各从机片选 CS 非悬空且互不冲突 | `master`, `slaves`, `require_unique_cs` |
| `usb_cc_and_vbus_protection` | `blocker` | 检查 Type-C 的 CC1/CC2 必须分属独立网络并各自经独立下拉电阻（默认 5.1kΩ±10%）接地，严禁共用单颗电阻；可选核对 VBUS 去耦电容 | `connector`, `cc1_pin`, `cc2_pin`, `gnd_net`, `cc_resistor_range_ohm`, `vbus_net`, `require_vbus_cap` |
| `can_rs485_termination_present` | `major` | 检查 CAN / RS-485 差分总线是否跨接标准终端匹配电阻（默认 120Ω±10%）或分裂终端（2×60Ω + 中心电容接地） | `net_p`, `net_n`, `resistor_range_ohm`, `allow_split_termination`, `gnd_net` |
| `reset_rc_and_boot_strap` | `major` | 检查 MCU 复位引脚（NRST）的上拉电阻与对地滤波电容，以及 BOOT 启动配置引脚确定电平（不得悬空） | `mcu`, `reset_pin`, `vcc_net`, `gnd_net`, `pullup_range_ohm`, `cap_range_f`, `boot_pins` |
| `current_sense_kelvin_and_shunt` | `major` | 检查检流电阻（Shunt）阻值窗口以及两端到检流放大器/ADC 差分采样脚的独立连通性（防短路或漏接） | `shunt`, `amp`, `sense_plus_pin`, `sense_minus_pin`, `shunt_range_ohm`, `allow_series_filter` |
| `ldo_buck_in_out_caps` | `blocker` | 检查 LDO / Buck 电源芯片的输入与输出对地稳压电容、容值窗口、使能脚 EN 不悬空及可选 PCB 物理距离上限 | `regulator`, `vin_net`, `vout_net`, `gnd_net`, `vin_cap_range_f`, `vout_cap_range_f`, `en_pin`, `max_distance_mm` |
| `mosfet_gate_drive_network` | `major` | 检查开关 MOSFET 栅极限流电阻与栅-源极下拉/上拉泄放电阻，防上电浮空误导通或振铃 | `mosfet`, `gate_pin`, `source_pin`, `require_series_resistor`, `require_gs_bleed`, `series_range_ohm`, `bleed_range_ohm` |
| `opamp_feedback_stability` | `major` | 检查运放反相输入端到输出端是否存在负反馈通路（直连跟随器或电阻/电容反馈，防开环饱和） | `opamp`, `in_minus_pin`, `out_pin`, `allow_direct_follower`, `require_cap` |
| `buck_boost_inductor_and_diode` | `blocker` | 检查 DC-DC 开关节点 SW 功率电感（可选感值窗口）及可选自举电容/异步续流二极管 | `sw_net`, `out_net`, `inductor_range_h`, `bst_net`, `gnd_net`, `require_freewheel_diode` |
| `battery_charger_safety_network` | `blocker` | 检查锂电充电芯片输入/电池去耦、电流设定 PROG 电阻窗口与 TEMP/NTC 热敏脚防悬空 | `charger`, `vin_net`, `bat_net`, `gnd_net`, `prog_pin`, `prog_range_ohm`, `temp_pin` |
| `power_sequencing_enable_pull` | `major` | 检查多电源域使能/控制脚（EN/PG/SHDN）非悬空且按要求接至确定上拉/下拉轨 | `enable_pins` |
| `sd_emmc_bus_pullups` | `major` | 检查 SD/TF/eMMC 总线 CMD 与 DATA 上拉电阻，并禁止 CLK 误加上拉 | `cmd_net`, `data_nets`, `vcc_net`, `clk_net`, `forbid_clk_pullup`, `pullup_range_ohm` |
| `audio_rf_ac_coupling_cap` | `major` | 检查高速 SerDes/PCIe/USB3/音频信号链必须串联交流耦合（隔直）电容 | `net_pairs`, `cap_range_f` |
| `debug_swd_jtag_header_present` | `minor` | 检查 SWD/JTAG/ISP 调试烧录接口引出完整性（防回板无法烧录） | `required_nets`, `header`, `allow_testpoints`, `header_prefixes` |
| `ethernet_usb_differential_termination` | `major` | 检查 USB D+/D- 串联匹配或以太网差分端接电阻成对存在与阻值对称 | `src_p`, `dst_p`, `src_n`, `dst_n`, `resistor_range_ohm`, `require_matched_values` |
| `i2c_pullup_bus_integrity` | `blocker` | 检查 I2C 总线 SDA/SCL 双线均上拉至同一目标电源轨且阻值对称 | `sda_net`, `scl_net`, `vcc_net`, `value_range_ohm`, `require_symmetric_value` |
| `led_matrix_connectivity` | `major` | LED 矩阵每颗灯必须两脚都接进行列网络，且 (行,列) 组合无缺无重（运行时取证；需在 project.production_detail_prefixes 里声明前缀） | `prefix`, `count`, `pins_per_led`, `row_net_regex`, `col_net_regex`, `rows`, `cols` |

## 三、高速多层 PCB SI / PI 与布线约束（21 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `pcb_layer_count` | `major` | 已启用的铜层数必须等于预期 | `count` |
| `pcb_via_span` | `major` | 核对实际 PCB 过孔的起止铜层 ID 是否在设计允许范围内 | `allowed_spans`, `nets` |
| `pcb_stackup` | `major` | 铜层数与铜层类型序列符合物理叠层要求（运行时取证，需 lceda-pro CLI） | `copper_layers`, `copper_types` |
| `pcb_stackup_thickness` | `major` | 编辑器叠层总厚或指定铜层、介质层厚度落在设计给定的毫米范围 | `range_mm`, `layer_id` |
| `pcb_diff_pair_skew` | `major` | 按工程已有焊盘对组的路径长度，检查差分正负线的长度差 | `pad_pair_group`, `positive_pads`, `negative_pads`, `max_skew_mm` |
| `pcb_reference_plane_gap` | `major` | 将每条指定直线走线的中心线投影到参考层，检查已保存的面铜缺口长度 | `signal_net`, `signal_layer_id`, `reference_net`, `reference_layer_id`, `max_gap_mm`, `track_ids` |
| `pcb_return_via_proximity` | `major` | 检查指定信号网络的换层过孔附近是否存在桥接指定参考铜层的回流过孔 | `signal_net`, `reference_net`, `reference_layer_ids`, `max_distance_mm`, `via_ids` |
| `pcb_diff_pair_via_symmetry` | `major` | 检查差分对正负网络的换层过孔数量对称、一一配对距离以及钻孔跨层一致性 | `positive_net`, `negative_net`, `max_pair_distance_mm`, `max_vias_per_net`, `require_same_span` |
| `pcb_net_length_window` | `major` | 检查指定网络的 PCB 直线走线总长是否落在设计允许的 [min_mm, max_mm] 区间内 | `net`, `range_mm`, `layer_ids` |
| `pcb_diff_pair_length_match` | `major` | 按 PCB 源码直线走线总长核对差分正负网络的等长偏差（无需焊盘对组） | `positive_net`, `negative_net`, `max_skew_mm`, `layer_ids` |
| `pcb_via_stub_max` | `major` | 结合多层板物理叠层厚度与钻孔跨层，检查高速信号过孔的未使用孔壁残桩长度（stub） | `net`, `max_stub_mm`, `via_ids` |
| `pcb_signal_layer_reference_adjacent` | `major` | 检查多层板物理叠层中指定信号层是否紧邻允许参考网络的完整平面层，且介质间距不超限 | `signal_layer_ids`, `reference_nets`, `max_dielectric_mm` |
| `pcb_via_track_clearance` | `major` | 按过孔实际可接触铜层检查指定网络过孔与另一网络同层直线走线的铜边净距（尊重盲埋孔跨层） | `via_net`, `track_net`, `min_clearance_mm`, `layer_ids` |
| `pcb_parallel_crosstalk_3w` | `major` | 检查两网络同层平行走线的 3W（或指定倍数）串扰间距规则，忽略短于 min_parallel_run_mm 的短交叠 | `nets`, `min_parallel_run_mm`, `min_center_w_factor`, `max_angle_deg`, `layer_ids` |
| `pcb_diff_pair_coupling_and_split` | `major` | 检查差分对内平行耦合间距是否落在设计区间，并可选同步核对双线是否跨越指定参考平面分割缺口 | `positive_net`, `negative_net`, `gap_range_mm`, `min_parallel_run_mm`, `layer_ids`, `reference_net`, `reference_layer_id`, `max_split_gap_mm` |
| `pcb_power_via_array` | `major` | 检查电源网络跨指定铜层的过孔阵列数量与载流预算（尊重盲埋孔跨层与隐藏内层焊盘） | `net`, `required_layer_ids`, `min_via_count`, `min_hole_mm`, `around_designator`, `radius_mm`, `current_per_via_a`, `min_total_current_a` |
| `pcb_trace_current_capacity` | `major` | 按 IPC-2221 载流公式（区分内外层与铜厚/温升）校验指定电源网络的走线载流线宽 | `net`, `current_a`, `copper_oz`, `temp_rise_c`, `layer_ids` |
| `pcb_via_to_via_clearance` | `major` | 检查过孔钻孔孔壁到孔壁的最小净距（防钻孔破壁连锡或 CAF 失效） | `min_hole_wall_mm`, `same_net_only`, `diff_net_only`, `nets` |
| `pcb_antenna_and_crystal_guard` | `major` | 检查晶振/天线/RF 器件正下方（含外扩边距）禁止非豁免信号走线穿越 | `designators`, `margin_mm`, `layer_ids`, `exempt_nets` |
| `pcb_stub_trace_max_length` | `major` | 检查高速网络中未端接悬空分叉残桩（Open Stub）的最大长度 | `nets`, `max_stub_mm`, `layer_ids` |
| `pcb_net_track_layers` | `major` | 指定网络的 PCB 直线和弧线走线只落在设计允许的铜层 | `net`, `allowed_layer_ids` |

## 四、PCB 几何、DFM、高压安规、SMT 良率与结构（34 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `pcb_component_footprint` | `major` | PCB 上实际分配的封装必须等于设计意图（取 PCB 器件 footprint_uuid 指向的封装文档，而非器件库属性） | `designator`, `footprint`, `require_library_match` |
| `pcb_board_size` | `major` | PCB 板框尺寸必须等于设计意图 | `width_mm`, `height_mm`, `tolerance_mm` |
| `pcb_net_sync` | `blocker` | PCB 焊盘网络必须与网表一致（双向比对，检出原理图与 PCB 不同步） | `nets` |
| `pcb_net_routed` | `blocker` | 从 PCB 铜几何与过孔实际跨层范围重建连通性，核对指定网络的全部焊盘 | `nets` |
| `pcb_parse_integrity` | `blocker` | PCB 文件解析必须完整，不得静默丢记录（守住取证层可信的前提） | `max_bad_records`, `forbid_empty_types` |
| `pcb_format_crosscheck` | `major` | 用官方 lceda-pro format validate 交叉验证本解析器的记录数/文档数（仅结构性比对） | （无参数） |
| `pcb_component_inside_board` | `blocker` | 全部焊盘中心必须落在板框内 | `margin_mm` |
| `pcb_track_width` | `major` | 直线走线宽度不得低于工程默认 TRACK 下限或明确给定的下限 | `min_width_mm`, `use_project_rules`, `nets`, `layer_ids` |
| `pcb_via_size` | `major` | 过孔孔径与外径不得低于工艺下限 | `min_hole_mm`, `min_diameter_mm` |
| `pcb_pad_distance` | `major` | 两组焊盘之间的最小中心距必须不超过阈值（几何断言，如去耦电容距电源引脚） | `from`, `to`, `max_mm` |
| `pcb_drc_gate` | `blocker` | PCB DRC 门禁必须通过（运行时取证，需 lceda-pro CLI） | （无参数） |
| `pcb_drc_detailed_clean` | `major` | PCB DRC 详细结果零违规，含各类别分组计数（运行时取证，需 lceda-pro CLI） | （无参数） |
| `pcb_track_pair_clearance` | `major` | 核对两个指定网络在同一铜层上的直线走线铜边间距 | `nets`, `min_clearance_mm`, `layer_ids` |
| `pcb_copper_edge_clearance` | `major` | 检查焊盘、过孔和直线走线的铜边到板框多边形的最小安全净距 | `min_clearance_mm`, `include`, `nets`, `exclude_designators`, `layer_ids` |
| `pcb_via_annular_ring` | `major` | 检查 PCB 过孔最小焊环宽度（(外径 - 孔径) / 2 >= min_ring_mm），防止制板破孔 | `min_ring_mm`, `nets`, `layer_ids` |
| `pcb_silkscreen_pin1_marker` | `minor` | 检查指定器件对应丝印层的位号可见性与 1 脚 / 极性丝印标识 | `designators`, `require_refdes_visible`, `require_pin1_marker`, `marker_max_distance_mm`, `marker_max_span_mm`, `pin1_name` |
| `pcb_testpoint_coverage` | `minor` | 检查关键网络的测试点（DFT）覆盖率（识别 TP 前缀器件或满足直径要求的外层测试焊盘） | `required_nets`, `min_coverage_ratio`, `min_per_net`, `tp_prefixes`, `allow_outer_pad_diameter_mm`, `required_side` |
| `pcb_thermal_via_array` | `major` | 检查功率/QFN 器件热焊盘下的散热过孔数量、导热跨层与防漏锡孔径区间 | `designator`, `thermal_net`, `min_via_count`, `thermal_pad_pin`, `required_layer_ids`, `pad_margin_mm`, `min_hole_mm`, `max_hole_mm` |
| `pcb_keepout_zone_clear` | `blocker` | 检查 PCB 禁布区（PROHIBIT REGION 或显式声明区域）内是否严禁存在器件、过孔、走线或覆铜 | `zone_names`, `zones`, `prohibit_types`, `exempt_nets`, `exempt_designators` |
| `pcb_component_courtyard_clearance` | `major` | 检查同面 PCB 器件焊盘外包络（Courtyard）最小间距，防止 SMT 贴片机械碰撞 | `min_clearance_mm`, `courtyard_margin_mm`, `exclude_designators`, `designators` |
| `pcb_via_in_pad_check` | `major` | 检查贴片 SMD 焊盘内是否违规存在盘中孔（Via-in-Pad，防止回流焊漏锡/立碑） | `min_edge_clearance_mm`, `allow_designators`, `allow_nets` |
| `pcb_mounting_hole_clearance` | `major` | 检查安装孔螺帽净空半径内是否存在违规器件/走线/过孔，并可选校验距板边最小距离 | `designators`, `min_hole_mm`, `keepout_radius_mm`, `min_board_edge_mm`, `exempt_nets` |
| `pcb_acid_trap_acute_angle` | `major` | 检查同网同层走线交汇内夹角，拦截低于 min_angle_deg（默认 85°）的锐角酸陷阱 | `min_angle_deg`, `nets`, `layer_ids` |
| `pcb_creepage_hv_clearance` | `blocker` | 检查高压网络与低压/安全网络之间任意铜图元（走线/圆弧/焊盘/过孔/POURED 铺铜实际铜皮）的最小安规铜边净距 | `hv_nets`, `lv_nets`, `min_clearance_mm`, `layer_ids` |
| `pcb_tombstone_pad_symmetry` | `minor` | 检查小封装二端贴片阻容两焊盘相连走线宽度的热对称比值，预防回流焊立碑（Tombstoning） | `designators`, `prefixes`, `max_width_ratio`, `small_pad_max_mm` |
| `pcb_fiducial_markers_present` | `minor` | 检查 SMT 光学定位 Mark 点数量、距板边净距、两两间距与非共线性 | `min_count`, `prefixes`, `designators`, `min_edge_mm`, `min_spacing_mm`, `require_non_collinear` |
| `pcb_silkscreen_over_pad` | `minor` | 检查同面丝印图元（顶层丝印 3 / 底层丝印 4）是否压覆贴片焊盘裸铜区（防 SMT 虚焊） | `margin_mm`, `exempt_designators`, `include_through_hole` |
| `pcb_solder_mask_bridge_check` | `major` | 检查密脚 IC 相邻异网贴片焊盘铜边净距是否满足阻焊桥工艺下限（防无绿油桥连锡） | `min_pad_gap_mm`, `designators`, `min_pin_count` |
| `pcb_bga_escape_via_pitch` | `major` | 检查 BGA/QFN 器件区域扇出过孔最小中心距、最大孔径与最大外径 | `designator`, `min_via_pitch_mm`, `max_hole_mm`, `max_diameter_mm`, `margin_mm` |
| `pcb_slot_and_board_cutout_clearance` | `major` | 检查板内开槽/异形铣槽区距周边铜图元（焊盘/过孔/走线/铜圆弧）的最小安全铣槽净距 | `cutouts`, `min_clearance_mm` |
| `pcb_component_height_zone` | `minor` | 结合器件高度表检查结构限高区内器件是否超限（防外壳/屏幕机械干涉） | `zones`, `heights_mm` |
| `pcb_pad_to_pad_clearance` | `major` | 检查同面贴片焊盘两两最小铜边净距（通用防连锡/爬电校验） | `min_clearance_mm`, `designators`, `nets`, `same_net_exempt` |
| `pcb_component_rotation_alignment` | `minor` | 检查贴片器件旋转角度是否符合允许的离散对齐角度（如 0/90/180/270°） | `allowed_angles_deg`, `tolerance_deg`, `designators`, `prefixes` |
| `pcb_layer_copper_usage_balance` | `minor` | 检查多层板对称铜层的走线总长分布均衡性（预防压合板弯翘曲） | `layer_pairs`, `max_length_ratio`, `min_total_length_mm` |

## 五、BOM、坐标、立创选型与生产导出（7 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `production_file` | `blocker` | 生产文件必须存在、非空、魔数正确 | `file`, `magic`, `min_size`, `min_entries`, `require_layers` |
| `bom_netlist_match` | `blocker` | BOM 与网表的器件集合必须一致 | （无参数） |
| `cpl_netlist_match` | `major` | 贴片坐标文件与网表的器件集合必须一致 | （无参数） |
| `bom_footprint_match` | `major` | BOM 的封装必须与网表的封装一致（按尺寸码 / IC 封装族+引脚数比对） | `designators`, `allow_uncomparable` |
| `pcb_cpl_match` | `major` | PCB 器件坐标/层/角度必须与贴片坐标文件一致 | `tolerance_mm` |
| `bom_dnp_and_value_sanity` | `major` | 检查 BOM 是否存在重复位号、未编号 ?/TBD 占位符、缺失值/封装、DNP 一致性与物料种类上限 | `forbid_dnp`, `expected_dnp`, `require_value`, `require_footprint`, `max_unique_parts` |
| `lcsc_reselection` | `major` | 器件的立创编号必须与其实测值 / 封装自洽——换值或换封装后必须重新选型（运行时取证，需 lceda-pro CLI） | `designators`, `fields` |

## 六、运行时编辑器取证与人工确认（lceda-pro Runtime API）（12 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `manual_confirm` | `minor` | 无法机械判定，需人工确认 | `reason`, `method` |
| `runtime_board_size` | `major` | 板子外形尺寸必须等于设计意图（取自 PCB 板信息文件，运行时取证） | `width_mm`, `height_mm`, `tolerance_mm` |
| `runtime_component_count` | `major` | 网表里的器件数量必须等于设计意图（运行时取证） | `side`, `count`, `tolerance` |
| `netlist_source_consistency` | `blocker` | 原理图网表与 PCB 网表必须同源：除显式豁免的「只放在 PCB 上」的器件外，两侧器件集合与引脚级网络必须一致（运行时取证） | `allow_pcb_only`, `allow_schematic_only`, `max_pin_diffs` |
| `pcb_pour_net` | `major` | 指定图层上的覆铜必须接在指定网络上（运行时取证） | `expect` |
| `manufacture_files_nonempty` | `blocker` | 生产导出文件必须存在且非空（运行时取证） | `required`, `min_bytes` |
| `bom_quantity_matches_components` | `major` | BOM 的数量合计必须等于网表里的器件数（运行时取证）。注意 CLI 导出的 BOM 按物料分组，比的是数量合计而不是行数 | `bom`, `side`, `tolerance` |
| `key_part_present` | `blocker` | 关键器件必须在原理图网表里，且型号 / 立创编号 / 封装符合设计意图（运行时取证） | `parts` |
| `lcsc_coverage` | `major` | 每颗料都必须有立创编号（可按位号豁免），并可要求编号命中系统库（运行时取证）。「贴片库有货」在客户端 API 里没有可取证字段，库存必须人工确认 | `side`, `require_all`, `ignore_designators`, `require_in_library` |
| `nets_all_routed` | `blocker` | PCB 上的网络必须全部完成布线（取自板信息文件，运行时取证） | `max_unrouted`, `expected_nets` |
| `pcb_drc_groups` | `major` | PCB DRC 除显式豁免的分组外必须为 0（运行时取证）。豁免口径写在 ignore_groups 里，让口径差暴露在断言集中 | `ignore_groups`, `max_count` |
| `runtime_lcsc_reselection` | `major` | 器件的立创编号必须与它在工程里的值 / 封装 / 型号自洽——换值或换封装后必须重新选型（运行时取证；判据同 lcsc_reselection，但证据来自运行时器件属性表，可用于工程不随仓库分发的外部案例） | `designators`, `fields` |

## 七、覆盖扩展：网表属性 / PCB 几何 / 生产与丝印补盲（20 类）

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `component_attribute_present` | `minor` | 器件关键属性（Value / MPN / 封装 / 立创编号，或 Value 或 MPN 至少一项）非空且非占位符 | `fields`, `designators`, `exclude` |
| `pins_common_net` | `blocker` | 多个指定引脚必须位于同一网络，可选核对公共网络名 | `pins`, `expected_net` |
| `component_value_parseable` | `minor` | R / C / L 器件的 Value 能按 Ω / F / H 解析为有效标称值 | `prefixes`, `designators`, `exclude` |
| `led_current_limit_resistor` | `major` | LED 至少一侧网络须串联限流电阻到第三网络（排除两端并联假串联） | `designators`, `exclude`, `exempt_designators`, `resistor_prefixes` |
| `netlist_designators_valid` | `major` | 网表位号非空、不含 ?、符合前缀+编号格式且大小写不敏感唯一 | `require_annotated`, `exempt_designators` |
| `pcb_track_pad_clearance` | `major` | 走线边缘到异网焊盘边缘最小间距 | `min_clearance_mm`, `nets`, `designators`, `exclude_designators`, `layer_ids`, `same_net_exempt` |
| `pcb_via_pad_clearance` | `major` | 过孔铜环边缘到异网焊盘边缘最小间距（按实际接触铜层） | `min_clearance_mm`, `nets`, `designators`, `exclude_designators`, `layer_ids`, `same_net_exempt` |
| `pcb_hole_to_hole_clearance` | `major` | 任意两钻孔（过孔/通孔焊盘）孔壁最小间距 | `min_clearance_mm`, `include_vias`, `include_pads`, `same_designator_exempt`, `designators`, `exclude_designators` |
| `pcb_pad_annular_ring` | `major` | 通孔焊盘最小孔环宽度（槽孔不适用圆孔公式并如实标 UNVERIFIABLE） | `min_ring_mm`, `min_hole_mm`, `designators`, `exclude_designators` |
| `pcb_track_width_window` | `major` | 指定网络或全板走线/圆弧线宽必须落在上下限窗口内 | `min_width_mm`, `max_width_mm`, `nets`, `exclude_nets`, `layer_ids` |
| `pcb_net_group_length_match` | `major` | 一组网络总布线长度（走线+圆弧）最大最小偏差上限 | `nets`, `max_skew_mm` |
| `pcb_net_via_count_limit` | `major` | 指定网络过孔总数不得超过上限 | `nets`, `max_vias` |
| `pcb_mounting_holes_present` | `major` | 安装孔数量与孔径范围达标（可按位号列表或位号前缀识别） | `min_count`, `min_hole_mm`, `max_hole_mm`, `designators`, `prefixes`, `exclude_designators` |
| `pcb_board_outline_valid` | `blocker` | 板框闭合简单多边形检查（顶点数/面积/零长度边/重复顶点/自交；含圆弧标 UNVERIFIABLE） | `min_area_mm2`, `max_area_mm2`, `min_vertices` |
| `pcb_copper_net_sync` | `blocker` | 铜图元（走线/圆弧/过孔/铺铜）网络名必须存在于网表 | `ignore_nets` |
| `cpl_excludes_dnp` | `major` | BOM 标记 DNP / 不贴的位号不得出现在贴片坐标中 | `dnp_designators` |
| `cpl_designator_unique` | `major` | 贴片坐标位号非空且唯一 | （无参数） |
| `gerber_members_nonempty` | `blocker` | Gerber ZIP 内生产图层条目非空（>= min_bytes）且包含必需扩展名图层 | `file`, `min_bytes`, `extensions`, `required_extensions` |
| `bom_supplier_part_present` | `major` | 非 DNP BOM 物料行须有有效立创编号（Supplier Part） | `exclude` |
| `pcb_silkscreen_over_via` | `minor` | 同面丝印不得压覆接触对应外层的过孔铜环（可按 margin_mm 退让） | `margin_mm` |

## 八、器件离线快照：供应 / 降额 / 热 / SPICE（4 类）

> 这四类断言只读随案例归档的离线快照（`supply-snapshot.json`、`datasheet-snapshot.json`、`spice-operating-point.json`），不联网、不运行仿真器；快照或字段缺失一律 UNVERIFIABLE。手册字段可用 `python -m assertboard datasheet <pdf>` 抽取，工作点可用 `python -m assertboard spice <file>` 归一化。

| `kind` | 默认严重度 | 判定能力 | 参数键 |
|---|---|---|---|
| `lcsc_supply_status` | `major` | 按离线供应快照判定贴片库存、EOL 生命周期与 BOM 成本（把「贴片库有货」从 UNVERIFIABLE 变为可判定） | `snapshot`, `boards`, `allowed_lifecycle`, `ignore_designators`, `max_total_cost` |
| `component_derating` | `major` | 逐项核对工作应力 ≤ 额定值 × 降额系数；额定值可内联或按 `rated_key` 取自数据手册快照 | `checks`, `snapshot` |
| `thermal_margin` | `major` | 按 Tj = Ta + P × RθJA 估算结温并核对降额后的结温限值 | `designator`, `power_w`, `ambient_c`, `r_theta_ja`, `r_theta_key`, `tj_max`, `tj_max_key`, `limit_ratio`, `snapshot` |
| `spice_operating_point` | `major` | 核对离线 SPICE 工作点（JSON 或 ngspice 输出）中节点电压/支路电流是否落在设计窗口内 | `snapshot`, `checks` |

## 附一、默认严重度与投板结论

默认严重度由 `severity.kind_severity(kind)` 给出，断言自身的 `severity` 字段可覆盖它：

- `blocker`（阻断）：电气安全、关键连接、生产文件缺失等；其 FAIL/ERROR 直接进入 `release.blocking_ids` 并判 `NO_GO`。
- `major`（重大）：功能、PCB 工艺、封装/选型等重大问题；其 FAIL/ERROR 同样判 `NO_GO`。
- `minor`（一般）：丝印、可读性、测试点覆盖等改进项；单独出现时判 `CONDITIONAL`。
- `info`（提示）：仅记录，不参与放行判断。

投板结论 `release.decision`：存在 blocker/major 的 FAIL 或 ERROR → `NO_GO`；否则只要有 minor FAIL/ERROR 或任何 UNVERIFIABLE → `CONDITIONAL`；全部 PASS 才 `PASS`。

## 附二、UNVERIFIABLE 原因码与补齐建议

报告为每条 UNVERIFIABLE 写入稳定 `reason_code` 与 `suggestion`，并按原因码统计进 `decidability.unverifiable_by_reason`。可判定率 `decidability.decidable_rate = (PASS + FAIL) / total`。

| 原因码 | 含义 | 默认补齐建议 |
|---|---|---|
| `EVIDENCE_MISSING` | 证据缺失/不可取证 | 补齐缺失的导出文件、运行时证据或系统库属性后重新运行断言 |
| `GEOMETRY_INCOMPLETE` | 几何数据不完整 | 检查封装/板框/铺铜几何记录，或在 EDA 中人工复核该区域 |
| `TOPOLOGY_UNDECIDABLE` | 拓扑无法判定 | 改用 net_connectivity / same_name_pins 判定引脚归属，或人工确认器件内部通路 |
| `MANUAL_JUDGMENT` | 需人工实测/工程判断 | 按断言说明完成实测或工程核算后人工确认 |
| `RULE_NOT_APPLICABLE` | 对象不适用 | 确认断言是否适用于当前板型，必要时调整参数或移除 |
| `MODEL_DISAGREEMENT` | 多模型分歧 | 由人工复核分歧项并给定结论 |
| `OTHER` | 其他 | 人工复核该断言 |

若断言 `note` 中带有「建议验证方法：…」，报告优先采用该条针对性建议；否则回落到上表默认建议。`kinds --describe <kind>` 的 `unverifiable_reason_codes` 字段列出上述全部原因码、中文标签和建议。

## 附三、`suggest` 领域断言模板包

`suggest` 只读扫描案例网表并输出候选断言，`auto_write` 恒为 `false`，绝不会写入 `assertions.json`。候选的 `source` 均为「待补」占位，必须补齐 `intent.md` 条款或数据手册依据；`inferred=false` 的候选还需按 `needs_input` 核对占位参数。

```bash
python -m assertboard suggest cases/i2c-pullup-min --modules i2c --md out/suggest.md
python -m assertboard suggest cases/breath-led --all --json out/suggest.json
```

| 模块 ID | 模板包 | 产出断言类型 | 网表自动检测信号 |
|---|---|---|---|
| `mcu_min` | MCU 最小系统 | `debug_swd_jtag_header_present`、`reset_rc_and_boot_strap`、`decoupling_cap_present` | 型号含 STM32/CH32/ESP32/ATmega/MSP430/GD32/RP2040/NRF5/PIC1/LPC1/SAMD/STM8 等 |
| `i2c` | I2C 总线 | `i2c_pullup_bus_integrity`、`pull_resistor_present`、`i2c_address_unique` | 网络名含 SDA/SCL |
| `usb_c` | USB Type-C | `usb_cc_and_vbus_protection`、`esd_tvs_protection_present` | 同时有 CC1/CC2 网络，或器件型号/属性含 TYPE-C/TYPEC |
| `power` | LDO / Buck 电源 | `ldo_buck_in_out_caps` | 型号含 AMS1117/LM1117/ME6211/XC6206/LM317/TPS7/LDO/LM2596/MP1584/MP2307/TPS54/BUCK 等 |
| `charger` | 锂电充电 | `battery_charger_safety_network` | 型号含 TP4056/TP5100/IP2312/CN3791/LP4068/BQ2xx/4056，或网络含 VBAT/BAT |
| `can_rs485` | CAN / RS-485 总线 | `can_rs485_termination_present` | 网络名含 CAN 或 RS485 |

`--modules <id,id>` 可指定模块（也允许对未自动检测到的模块显式取样例）；`--all` 输出全部 6 个模板包。`python -m assertboard kinds --describe <kind> --json` 的 `suggest_templates` 字段可反查会产出该 `kind` 的模板包。

