"""修复补丁提案（只读）与回归验证。

为什么是「提案」而不是「补丁写回」
--------------------------------
本模块**绝不写回工程文件**。原因有三条，都来自实测而不是谨慎：

1. 断言只证明「现状与意图不符」，不证明「改哪一个字段就对了」。
   属性级改动（值 / 封装 / 立创编号）在真实 EDA 里等于**换料**，
   连带 BOM、板上封装、坐标都要跟着变，引擎无法替设计方决定。
2. 跨来源矛盾（BOM 与网表不一致）没有机械答案：改哪一侧取决于哪一侧才是意图，
   引擎只能指出矛盾，不能替人判定。
3. 拓扑 / 几何类违反（缺上拉、缺回路、封装放错）必须由人重新设计。

因此本模块只产出两类东西：
- **提案**：每条违反项对应的修复方向、可机械执行的字段级改动、以及**连带影响**清单；
- **回归验证**：把「可机械执行的提案」应用到**案例副本**上，重跑同一断言集，
  逐条对比修复前后，要求**无新增违反**才算通过。

回归验证是本模块最有价值的部分：它会暴露「只改网表属性会引入新的跨来源矛盾」，
从而把「必须连带同步 BOM / PCB」从口头提醒变成可判定的结论。

安全边界（由测试固化）
----------------------
- 源案例目录只读：任何写入都发生在副本目录（默认临时目录）。
- 应用提案后必须**回读校验**改动确实生效（脚本跑完不等于改成功）。
- 只应用 `mechanical` 级提案；`needs_decision` / `needs_design` 一律不自动应用。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from .cli import _write_text_atomic
from .assertion import Assertion, Report, Result, Verdict, Violation
from .engine import build_context, load_assertions, run_case
from .evidence import load_netlist


def _safe_text(value: object) -> str:
    """安全转字符串（容忍异常 __str__ 与超大整数）并剔除孤立代理字符。"""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _md_cell_text(value: object) -> str:
    return _safe_text(value).replace("\n", " ").replace("|", "\\|")



# 提案级别
LEVEL_MECHANICAL = "mechanical"  # 属性级单值替换，可机械执行（仍需人工确认后才写回工程）
LEVEL_NEEDS_DECISION = "needs_decision"  # 需人工判定（跨来源矛盾 / 没有目标值）
LEVEL_NEEDS_DESIGN = "needs_design"  # 需人工设计（拓扑 / 几何 / 生产文件）

# 可机械执行的属性级断言：kind -> (网表属性名, 展示名)
MECHANICAL_FIELDS: dict[str, tuple[str, str]] = {
    "component_value": ("Value", "值"),
    "component_footprint": ("Supplier Footprint", "封装"),
    "component_lcsc": ("Supplier Part", "立创编号"),
}

# 需人工设计的断言类别 -> 原因说明
_DESIGN_REASONS: dict[str, str] = {
    "net_connectivity": "缺连接：必须由人决定接哪个引脚、是否加器件",
    "net_exists": "网络成员不足：必须由人补接器件或改网络，引擎无法决定补什么",
    "topology_path": "缺通路：必须由人补器件或改连线",
    "topology_isolated": "本应隔离的网络被连通：必须由人拆线或换器件",
    "pin_floating": "引脚悬空：必须由人决定接哪个网络",
    "same_name_pins": "同名引脚处理：必须由人确认接法",
    "component_count": "器件数量不符：必须由人增删器件",
    "pcb_component_footprint": "板上实际封装错误：换封装等于重新布局，必须人工设计",
    "pcb_component_inside_board": "器件越出板框：必须由人重新布局",
    "pcb_net_routed": "网络未布通：必须由人布线",
    "pcb_reference_plane_gap": "参考铜缺口超限：复核覆铜、避让和走线路径，再重新铺铜验证",
    "pcb_return_via_proximity": "信号换层过孔缺少就近回流过孔：须由设计者在对应参考铜层间补打回流过孔并复核钻孔跨层",
    "pcb_diff_pair_via_symmetry": "差分对换层过孔不对称或跨层不一致：须由设计者成对调整差分过孔位置、数量或盲埋孔规则",
    "pcb_copper_edge_clearance": "铜皮距板边净距不足：须由设计者内移焊盘、过孔或走线，或复核板边连接器豁免",
    "pcb_net_sync": "PCB 与原理图网表不同步：必须由人同步工程",
    "pcb_track_width": "线宽不符：改线宽涉及载流与工艺，必须人工确认",
    "pcb_track_pair_clearance": "两网走线间距不足：复核报告中的铜层及图元，由设计者重新布线",
    "pcb_diff_pair_skew": "差分路径长度差超限：由设计者根据两对焊盘检查走线并调整长度",
    "pcb_via_size": "过孔尺寸不符：必须人工确认",
    "pcb_via_annular_ring": "过孔焊环宽度不足：须由设计者增大过孔外径或缩小钻孔并复核间距与板厂工艺下限",
    "pcb_net_length_window": "网络走线总长超出设计区间：须由设计者调整走线拓扑、绕线长度或器件布局",
    "pcb_diff_pair_length_match": "差分正负网络直线走线长度差超限：须由设计者做蛇形等长绕线并复核耦合与过孔对称",
    "pcb_via_stub_max": "高速过孔未使用孔壁残桩超限：须由设计者改用盲埋孔、背钻或调整换层目标层",
    "pcb_signal_layer_reference_adjacent": "高速信号层缺少合格的紧邻参考平面或介质过厚：须由设计者调整多层板叠层结构与内层覆铜分配",
    "pcb_via_track_clearance": "过孔与异网走线同层铜边净距不足：须由设计者绕避走线、挪动过孔或使用盲埋孔避开该内层",
    "pcb_parallel_crosstalk_3w": "平行走线违反 3W 串扰间距：须由设计者拉大线距、缩短平行长度或换层正交走线",
    "pcb_diff_pair_coupling_and_split": "差分对内耦合间距超差或跨参考平面分割：须由设计者重布差分对并保持连续参考平面",
    "pcb_power_via_array": "电源换层过孔阵列数量或载流不足：须由设计者补齐跨目标电源/地铜层的过孔阵列",
    "pcb_silkscreen_pin1_marker": "器件丝印位号或极性/1脚标记缺失：须由设计者在对应丝印层补全可见位号与极性标识",
    "pcb_testpoint_coverage": "关键网络测试点覆盖率不足：须由设计者为缺失网络增补可探测测试点",
    "pcb_thermal_via_array": "热焊盘散热过孔阵列数量或孔径不达标：须由设计者在热焊盘下补齐合规格散热过孔",
    "pcb_keepout_zone_clear": "禁布区 Keepout 内存在违规图元：须由设计者将违规器件、走线、过孔或覆铜移出禁布区",
    "pull_resistor_present": "信号网络缺少上下拉电阻或阻值超窗：须由设计者补接或调整对应上下拉电阻",
    "decoupling_cap_present": "电源引脚去耦电容缺失、容值不符或距离过远：须由设计者就近补放合格去耦电容",
    "esd_tvs_protection_present": "外部接口缺少 ESD/TVS 保护器件或距连接器过远：须由设计者就近接口补加 TVS/ESD 保护",
    "voltage_divider_ratio": "反馈/采样分压比与目标电压不符：须由设计者核对上下拉电阻阻值与接法，避免烧毁后级电源域",
    "crystal_load_network": "晶振起振网络缺负载电容、容值失配或距离过远：须由设计者补齐对称负载电容并紧靠 MCU 布局",
    "uart_tx_rx_crossover": "UART TX/RX 接线未交叉或短路：须由设计者将 TX 与对端 RX 交叉互连",
    "spi_bus_integrity": "SPI 总线时钟/数据线断连或片选 CS 冲突：须由设计者修正总线连接并为每颗从机分配独立 CS",
    "polarized_component_orientation": "极性器件（电解电容/二极管/LED/TVS）正负极反接：须由设计者立即核对方向，防止上电损坏",
    "net_no_short_between_rails": "不同电源/地网络存在短路或未授权零欧桥接：须由设计者拆开短接或改用指定隔离磁珠/桥接件",
    "pcb_component_courtyard_clearance": "PCB 同面器件外包络净距不足存在贴片碰撞风险：须由设计者挪动器件留足装配间隙",
    "pcb_via_in_pad_check": "贴片焊盘存在禁用盘中孔（Via-in-Pad）：须由设计者扇出过孔移出焊盘，或显式确认采用树脂塞孔工艺",
    "pcb_mounting_hole_clearance": "安装孔螺帽净空区侵入或距板边过近：须由设计者移开周边器件/铜皮或调整安装孔位置",
    "pcb_acid_trap_acute_angle": "同网走线交汇存在锐角酸陷阱：须由设计者改用 45°/135° 钝角走线消除蚀刻与阻抗风险",
    "pcb_trace_current_capacity": "电源走线宽度低于 IPC-2221 载流下限：须由设计者加宽电源线、改走外层/厚铜或改用铺铜平面",
    "bom_dnp_and_value_sanity": "BOM 存在重复位号、空参数/占位符或 DNP 清单不符：须由设计者核对 BOM 与原理图属性后重新导出",
    "usb_cc_and_vbus_protection": "Type-C CC1/CC2 缺少独立 5.1kΩ 下拉电阻、发生短接或 VBUS 缺去耦电容：须由设计者拆分独立 CC 网络并补齐下拉与去耦",
    "can_rs485_termination_present": "CAN/RS-485 差分总线缺少终端匹配电阻或阻值偏离 120Ω：须由设计者在总线末端补接标准终端或分裂终端",
    "reset_rc_and_boot_strap": "MCU 复位脚缺上拉/滤波电容或 BOOT 启动脚悬空：须由设计者补齐 RC 复位网络与确定电平配置电阻",
    "current_sense_kelvin_and_shunt": "检流电阻阻值超窗或差分采样引脚短接/未跨接检流电阻两端：须由设计者修正开尔文采样连接",
    "ldo_buck_in_out_caps": "电源芯片缺少输入/输出稳压电容、EN 使能脚悬空或电容距芯片过远：须由设计者就近补齐合规输入/输出电容并确定 EN 电平",
    "pcb_creepage_hv_clearance": "高压网络与低压/安全网络间铜边安规净距不足：须由设计者拉大强弱电间距或开槽隔离以满足安规爬电距离",
    "pcb_tombstone_pad_symmetry": "小封装贴片阻容两焊盘相连走线热不对称：须由设计者采用等宽引出线或热焊盘风车连接以防回流焊立碑",
    "pcb_fiducial_markers_present": "SMT 光学定位 Mark 点数量不足、过近板边或共线：须由设计者在板面非共线位置补足至少 3 个 Mark 点",
    "pcb_via_to_via_clearance": "过孔钻孔孔壁间距过近存在破壁或 CAF 风险：须由设计者挪开邻近过孔满足板厂孔壁最小净距",
    "pcb_silkscreen_over_pad": "同面丝印图元压覆贴片焊盘存在虚焊风险：须由设计者挪动丝印位号或裁剪极性框避开裸铜焊盘",
    "mosfet_gate_drive_network": "开关 MOSFET 栅极缺限流电阻或栅-源极泄放电阻：须由设计者补齐栅极驱动网络以防浮空误导通或振铃",
    "opamp_feedback_stability": "运放反相输入端到输出端缺失负反馈通路：须由设计者补齐负反馈电阻/电容或电压跟随连线",
    "buck_boost_inductor_and_diode": "开关电源 SW 节点缺少合规功率电感、自举电容或续流二极管：须由设计者核对功率级拓扑与电感选型",
    "battery_charger_safety_network": "锂电充电芯片缺去耦电容、PROG 阻值超窗或 TEMP 悬空：须由设计者补齐安全外围以防无法充电或过流",
    "power_sequencing_enable_pull": "电源使能/时序控制脚悬空或缺少规定上下拉电阻：须由设计者确定使能电平与上电顺序",
    "sd_emmc_bus_pullups": "SD/eMMC 总线 CMD/DATA 缺上拉或 CLK 误加上拉：须由设计者修正总线上拉配置",
    "audio_rf_ac_coupling_cap": "高速/音频信号链缺少串联交流耦合电容或容值超窗：须由设计者补齐隔直电容",
    "debug_swd_jtag_header_present": "SWD/JTAG 烧录调试接口信号引出不全：须由设计者将缺失信号引出至调试座或测试点",
    "ethernet_usb_differential_termination": "USB/以太网差分串联匹配或端接电阻缺失或阻值不对称：须由设计者补齐对称匹配电阻",
    "i2c_pullup_bus_integrity": "I2C SDA/SCL 缺少对称上拉电阻或上拉至不同电源域：须由设计者补齐对称上拉",
    "pcb_solder_mask_bridge_check": "密脚 IC 相邻异网焊盘间隙不足无法形成绿油阻焊桥：须由设计者核对封装焊盘尺寸或改用小焊盘",
    "pcb_bga_escape_via_pitch": "BGA/QFN 扇出过孔中心距过密或孔径/外径超限：须由设计者优化扇出过孔规格与位置",
    "pcb_slot_and_board_cutout_clearance": "铜图元距板内开槽过近存在铣刀露铜短路风险：须由设计者退让走线、焊盘或过孔",
    "pcb_component_height_zone": "限高区内器件超限存在结构干涉风险：须由设计者更换矮封装料号或移出限高区",
    "pcb_antenna_and_crystal_guard": "晶振/天线正下方存在无关信号走线穿越：须由设计者绕避净空区以防停振或 EMI 超标",
    "pcb_stub_trace_max_length": "高速网络存在超长悬空分叉残桩：须由设计者修剪残桩改用菊花链拓扑消除信号反射",
    "pcb_pad_to_pad_clearance": "异网贴片焊盘最小铜边净距不足：须由设计者拉大器件间距或优化封装",
    "pcb_component_rotation_alignment": "器件摆放角度偏离正交对齐规范：须由设计者旋转对齐至标准角度",
    "pcb_layer_copper_usage_balance": "多层板对称铜层布线分布严重失衡：须由设计者均衡各层布线与覆铜以防压合翘曲",
    "net_single_pin_orphan_check": "存在未豁免的单引脚孤立命名网络（疑似网络标签拼写错误）：须由设计者核对原理图网络名并修复断连",
    "pcb_via_span": "过孔跨层范围不符：由设计者复核通孔或盲埋孔规则及相关走线",
    "pcb_board_size": "板框尺寸不符：必须人工改板框",
    "pcb_layer_count": "层数不符：必须人工改叠层",
    "pcb_pad_distance": "焊盘距离不符：必须由人重新布局",
    "power_net_supply_source": "供电网络缺来源：必须由人设计供电路径（接电池/入口网络，或改用有电源输出的器件），引擎不能替你决定电源方案",
    "pcb_cpl_match": "坐标文件与 PCB 不一致：必须由人重新导出或改板",
    "pcb_parse_integrity": "PCB 解析完整性异常：先查文件是否损坏，再谈修复",
    "production_file": "生产文件缺失或损坏：必须由人重新导出",
    "bom_netlist_match": "BOM 与网表器件集合不一致：必须由人核对导入/导出",
    "cpl_netlist_match": "坐标文件与网表器件集合不一致：必须由人核对导出",
    "sch_component_no_overlap": (
        "原理图器件重叠：必须在编辑器里挪动器件（引擎只读，不改工程）。"
        "重叠量与方向已在违反项里给出，但挪到哪、是否需要重排连线必须由人决定"
    ),
    "lcsc_reselection": (
        "值或封装与立创编号不自洽：必须由人重新选型——"
        "换成与实际值/封装匹配的立创编号，或把值/封装改回该编号对应的规格。"
        "引擎不能替你决定选哪个料号"
    ),
    "manual_confirm": "本就标注为人工确认项",
    "all_components_lcsc": "部分器件缺失立创编号：须由设计者补全选型编号并核对 BOM/网表一致性",
    "bom_quantity_matches_components": "BOM 数量与网表展开位号数量不符：须核对合并位号、DNP 标记并重新导出 BOM",
    "bom_supplier_part_present": "BOM 存在缺立创编号行：须在原理图补全选型属性并重新导出 BOM",
    "component_attribute_present": "器件缺少意图要求的属性字段：须在原理图补全对应字段并重新导出网表",
    "component_derating": "器件工作应力超过额定降额上限：须更换更高耐压/功率器件或降低工作应力后复核",
    "component_mpn_allowlist": "器件制造商料号（MPN）不在批准清单内：须替换为核准料号或更新设计选型审批",
    "component_mpn_pcb_footprint_pair": "MPN 与 PCB 实际封装组合不符合批准映射：须同步选型料号与 PCB 封装布局",
    "component_value_parseable": "器件标称值不可解析或存在占位符：须规范化阻容感数值写法并重新导出",
    "component_value_range": "器件标称值超出设计允许窗口：须更换合规规格器件并联动核对立创编号与 BOM",
    "cpl_designator_unique": "贴片坐标文件（CPL）存在重复位号：须检查拼板/导出设置并重新导出坐标文件",
    "cpl_excludes_dnp": "CPL 包含标为 DNP 的不贴装器件：须核对不贴装属性并重新导出坐标文件",
    "gerber_members_nonempty": "Gerber 压缩包缺少关键层文件或成员为空：须在 EDA 重新生成完整 Gerber 并核对层表",
    "i2c_address_unique": "同一 I2C 总线上从机地址冲突：须调整 A0/A1/A2 地址配置电阻或更换不同地址版本料号",
    "key_part_present": "设计意图规定的关键器件缺失或数量不符：须在原理图补放并核对位号/型号与连线",
    "lcsc_coverage": "立创编号覆盖率低于设计阈值：须补齐缺号器件选型并复核贴片工艺覆盖范围",
    "lcsc_supply_status": "供应链库存不足、生命周期异常或 BOM 成本超限：须核对最新快照并确认替代料方案",
    "led_current_limit_resistor": "LED 串联限流电阻缺失或阻值偏离要求：须补齐合规限流电阻以防过流烧毁",
    "led_matrix_connectivity": "LED 矩阵行列连通拓扑不符：须核对阵列公共端与驱动引脚接线并重新布线/连线",
    "manufacture_files_nonempty": "生产制造文件缺失或体积过小：须重新导出 Gerber / BOM / 坐标文件并复核内容",
    "net_forbidden_members": "禁止接入该网络的器件引脚发生误连：须断开违规连接并核对电源域或信号意图",
    "netlist_designators_valid": "网表存在空位号、未编号（?）或重复位号：须执行原理图重新编号并重新导出网表",
    "netlist_source_consistency": "原理图侧与导出网表不一致：须保存全部文档后重新导出网表并确认无未同步改动",
    "nets_all_routed": "存在未布通的目标网络：须在 PCB 编辑器内补全走线或过孔连接并重新铺铜",
    "pcb_board_outline_valid": "板框轮廓未闭合、自交或尺寸异常：须在边框层修正板框图形并确认加工轮廓",
    "pcb_copper_net_sync": "PCB 铜皮图元网络与原理图网表不一致：须执行更新 PCB/同步网表并复核孤立铜皮",
    "pcb_drc_detailed_clean": "PCB 详细 DRC 报告存在违反项：须按规则类别逐项定位修复并在编辑器内复跑 DRC",
    "pcb_drc_gate": "PCB DRC 门禁未通过：须先清零报错项或在设计评审中记录明确豁免依据",
    "pcb_drc_groups": "指定 DRC 规则组存在未清零违反：须针对报告分组定位走线/间距/钻孔问题并重跑 DRC",
    "pcb_format_crosscheck": "本解析器与官方 format validate 计数不一致：须检查工程文件完整性及解析兼容版本",
    "pcb_hole_to_hole_clearance": "钻孔孔壁间距低于板厂工艺下限：须挪动过孔或安装孔以避免破壁及板材开裂",
    "pcb_mounting_holes_present": "M3 等安装孔缺失、孔径不符或数量不足：须按结构图补齐安装孔并核对螺帽净空",
    "pcb_net_group_length_match": "总线组内网络等长偏差超限：须调整组内走线绕长或拓扑以满足时序偏斜约束",
    "pcb_net_track_layers": "指定网络走线分布在未允许的铜层：须迁移违规线段至规定信号/电源层并复核过孔",
    "pcb_net_via_count_limit": "网络过孔数量超出高速/阻抗上限：须优化布线减少不必要换层过孔",
    "pcb_pad_annular_ring": "通孔焊盘焊环宽度不足：须增大焊盘外径或缩小钻孔并复核间距与板厂工艺",
    "pcb_pour_net": "指定铜层缺少目标网络覆铜或未保存填充：须补绘覆铜区域、执行重铺铜并保存工程",
    "pcb_silkscreen_over_via": "丝印图元压覆过孔可能导致印字断裂或孔内进墨：须微调丝印位置避开过孔",
    "pcb_stackup": "多层板叠层顺序或铜层数量与设计意图不符：须在叠层管理器中核对并修正层结构",
    "pcb_stackup_thickness": "整板或单层介质/铜厚超出设计范围：须核对板厂叠层压合参数与设计要求",
    "pcb_track_pad_clearance": "走线与异网焊盘同层净距不足：须绕避走线或微调布局满足安全间距",
    "pcb_track_width_window": "走线宽度超出设计允许窗口（含阻抗线宽上限）：须按载流/阻抗要求调整线宽",
    "pcb_via_pad_clearance": "过孔与异网焊盘铜边净距不足：须挪动过孔或调整扇出路径满足间距规则",
    "pin_voltage_window": "器件引脚所接网络电压超出允许区间：须核对电源轨连接，防止误接高压或欠压",
    "pins_common_net": "应直连的多个器件引脚未共网：须在原理图补接导线或核对网络标签拼写",
    "runtime_board_size": "运行时读取的板框尺寸与意图不符：须在 PCB 编辑器内修正板框并重新保存",
    "runtime_component_count": "运行时读取的器件数量与意图不符：须核对原理图与 PCB 同步状态及未放置器件",
    "runtime_lcsc_reselection": "运行时检测值或封装变更后未重新选型：须在库中重新匹配对应的立创编号",
    "sch_erc_clean": "原理图 ERC 检查存在报错或未处理警告：须按编辑器 ERC 列表逐项修正并复跑",
    "spice_operating_point": "SPICE 工作点电压/电流偏离设计窗口：须核对电路参数、激励源与器件模型后重新仿真",
    "thermal_margin": "器件估计结温超过允许热余量：须增大散热铜箔/散热过孔阵列、降低功耗或更换封装",
}


@dataclass
class Proposal:
    """一条违反项对应的修复提案。"""

    assertion_id: str
    kind: str
    description: str
    source: str
    level: str
    designator: str = ""
    action: str = ""
    field_name: str = ""  # 网表属性名（仅 mechanical）
    from_value: str = ""
    to_value: str = ""
    side_effects: list[str] = field(default_factory=list)
    reason: str = ""
    location: str = ""

    def to_dict(self) -> dict[str, Any]:
        if isinstance(self.side_effects, (list, tuple)):
            effects = [_safe_text(x) for x in self.side_effects]
        elif self.side_effects is None:
            effects = []
        else:
            effects = [_safe_text(self.side_effects)]
        return {
            "assertion_id": _safe_text(self.assertion_id),
            "kind": _safe_text(self.kind),
            "description": _safe_text(self.description),
            "source": _safe_text(self.source),
            "level": _safe_text(self.level),
            "designator": _safe_text(self.designator),
            "action": _safe_text(self.action),
            "field": _safe_text(self.field_name),
            "from": _safe_text(self.from_value),
            "to": _safe_text(self.to_value),
            "side_effects": effects,
            "reason": _safe_text(self.reason),
            "location": _safe_text(self.location),
        }


# --------------------------------------------------------------------------
# 提案生成
# --------------------------------------------------------------------------


def _bom_index(ctx) -> dict[str, Any]:
    """位号 -> BOM 行（展开合并写法）。BOM 不可用时返回空表。"""
    out: dict[str, Any] = {}
    try:
        rows = ctx.bom()
    except Exception:
        return out
    for row in rows or []:
        for part in str(getattr(row, "designator", "")).replace(";", ",").split(","):
            part = part.strip()
            if part:
                out[part] = row
    return out


def _side_effects_for_field(ctx, designator: str, kind: str, bom_rows: dict) -> list[str]:
    """按实际工程数据算出连带影响，不写死文案。

    连带影响是本模块的核心价值：属性级改动在真实工程里几乎总会牵连其它数据源，
    而这些牵连**本身就是新违反的来源**（回归验证会证实这一点）。
    """
    effects: list[str] = []
    comp = ctx.netlist.by_designator(designator) if designator else None
    row = bom_rows.get(designator)

    if kind in ("component_value", "component_footprint"):
        if comp is not None and comp.supplier_part:
            effects.append(
                f"立创编号需重新选型：当前 {comp.supplier_part}"
                f"（型号 {comp.device_name or '未知'}）对应的是旧{'值' if kind == 'component_value' else '封装'}"
            )
        else:
            effects.append("立创编号需重新选型（当前为空）")

    if kind == "component_value":
        bom_val = str(getattr(row, "value", "") or "") if row is not None else ""
        if row is not None:
            effects.append(f"BOM 的值需同步：当前 BOM 值 {bom_val!r}")
        else:
            effects.append("BOM 中该位号缺失，需先核对 BOM")
    elif kind == "component_footprint":
        bom_fp = str(getattr(row, "footprint", "") or "") if row is not None else ""
        if row is not None:
            effects.append(f"BOM 的封装需同步：当前 BOM 封装 {bom_fp!r}")
        else:
            effects.append("BOM 中该位号缺失，需先核对 BOM")
        effects.append("PCB 板上实际分配的封装需同步（换封装等于重新布局，须人工完成）")
    elif kind == "component_lcsc":
        effects.append("换料后值 / 封装 / 型号可能随之变化，需重跑同一断言集复核")

    return effects


def _mechanical_target(assertion: Assertion, v: Violation) -> tuple[str, str] | None:
    """返回 (属性名, 目标值)；没有明确目标值时返回 None。"""
    kind = assertion.kind
    if kind not in MECHANICAL_FIELDS:
        return None
    prop, _label = MECHANICAL_FIELDS[kind]
    params = assertion.params if isinstance(assertion.params, dict) else {}

    if kind == "component_value":
        want = _safe_text(params.get("value", "") or v.expected)
    elif kind == "component_footprint":
        want = _safe_text(params.get("footprint", "") or v.expected)
    else:  # component_lcsc
        want = params.get("lcsc")
        want = _safe_text(want) if want else ""
    want = want.strip()
    if not want:
        return None
    return prop, want


def build_proposals(
    case_dir: str,
    assertion_file: str | None = None,
    report: Report | None = None,
) -> list[Proposal]:
    """把报告里的违反项转成修复提案（只读，不改任何文件）。

    只处理 FAIL；UNVERIFIABLE / ERROR 不产生提案（它们不是「违反」，
    强行给提案会把「无法判定」伪装成「可修复」）。
    """
    meta, assertions, ctx = build_context(case_dir, assertion_file)
    if report is None:
        report = run_case(case_dir, assertion_file)

    by_id = {a.id.strip(): a for a in assertions}
    bom_rows = _bom_index(ctx)
    proposals: list[Proposal] = []

    rows = report.results if isinstance(report.results, (list, tuple)) else []
    for r in rows:
        if not isinstance(r, Result) or r.verdict != Verdict.FAIL:
            continue
        r_aid = _safe_text(r.assertion_id)
        a = by_id.get(r_aid.strip())
        if a is None:
            # 报告来自别处（例如归档的模型断言集）时仍要给出方向，不能静默丢弃。
            a = Assertion(id=r_aid, kind=_safe_text(r.kind), description=_safe_text(r.description))

        raw_v = r.violations
        if isinstance(raw_v, (list, tuple)):
            v_list = list(raw_v) or [Violation()]
        elif isinstance(raw_v, Violation):
            v_list = [raw_v]
        else:
            v_list = [Violation()]
        for v in v_list:
            if not isinstance(v, Violation):
                v = Violation()
            proposals.append(_proposal_for(a, r, v, ctx, bom_rows, assertions))

    return _merge_design_proposals(proposals)


def _merge_design_proposals(proposals: list[Proposal]) -> list[Proposal]:
    """同一断言的多条 needs_design 提案合并成一条。

    needs_design 的 action 与 reason 对同一断言的每条违反项都相同（引擎不给具体改法），
    逐条输出只会让报告出现看起来一模一样的重复行。合并后**保留全部定位信息**
    （`location` / `designator` 去重拼接），不丢任何一条违反项的位置。

    mechanical / needs_decision 提案**不合并**：它们的 action 指向具体器件与字段，
    一条违反项对应一条可执行动作。
    """
    merged: list[Proposal] = []
    design_by_id: dict[str, Proposal] = {}
    for p in proposals:
        if p.level != LEVEL_NEEDS_DESIGN:
            merged.append(p)
            continue
        first = design_by_id.get(p.assertion_id)
        if first is None:
            design_by_id[p.assertion_id] = p
            merged.append(p)
            continue
        existing_locs = {
            loc.strip() for loc in (first.location or "").split("；") if loc.strip()
        }
        for loc in (p.location or "").split("；"):
            loc = loc.strip()
            if loc and loc not in existing_locs:
                first.location = f"{first.location}；{loc}" if first.location else loc
                existing_locs.add(loc)
        existing_des = {
            des.strip() for des in (first.designator or "").split(",") if des.strip()
        }
        for des in (p.designator or "").split(","):
            des = des.strip()
            if des and des not in existing_des:
                first.designator = f"{first.designator},{des}" if first.designator else des
                existing_des.add(des)
    return merged


def _proposal_for(
    a: Assertion,
    r: Result,
    v: Violation,
    ctx,
    bom_rows: dict,
    assertions: list[Assertion],
) -> Proposal:
    base = Proposal(
        assertion_id=_safe_text(r.assertion_id),
        kind=_safe_text(r.kind),
        description=_safe_text(r.description),
        source=_safe_text(a.source),
        level=LEVEL_NEEDS_DESIGN,
        designator=_safe_text(v.designator),
        location=_safe_text(v.describe()),
    )

    target = _mechanical_target(a, v)
    if target is not None:
        prop, want = target
        label = MECHANICAL_FIELDS[a.kind][1]
        base.level = LEVEL_MECHANICAL
        base.field_name = prop
        base.from_value = v.actual
        base.to_value = want
        base.action = f"把 {v.designator} 的{label}由 {v.actual!r} 改为 {want!r}（网表属性 {prop}）"
        base.side_effects = _side_effects_for_field(ctx, v.designator, a.kind, bom_rows)
        base.reason = "属性级单值替换：目标值由断言的意图依据给出，可机械执行"
        return base

    if a.kind in MECHANICAL_FIELDS:
        # 该类断言 FAIL 但没有目标值（如只要求「立创编号非空」）
        base.level = LEVEL_NEEDS_DECISION
        base.action = f"为 {v.designator} 选定{MECHANICAL_FIELDS[a.kind][1]}（引擎不给具体值）"
        base.reason = "断言只要求非空 / 未给出目标值，选型必须由人决定"
        base.side_effects = ["换料后值 / 封装 / 型号可能变化，需重跑同一断言集复核"]
        return base

    if a.kind == "bom_footprint_match":
        base.level = LEVEL_NEEDS_DECISION
        base.action = (
            f"判定 {v.designator} 的封装以哪一侧为准（网表 {v.expected!r} / BOM {v.actual!r}），"
            "再同步另一侧"
        )
        base.reason = "跨来源矛盾没有机械答案：改哪一侧取决于哪一侧才符合意图"
        # 若意图已规定该器件封装，指出应以意图为准（仍不自动改 BOM 命名）。
        hints = [
            f"{x.id} 规定 {x.params.get('designator')} 封装为 {x.params.get('footprint')!r}"
            for x in assertions
            if x.kind == "component_footprint"
            and str(x.params.get("designator", "")) == v.designator
        ]
        if hints:
            base.reason += "；该器件的意图依据：" + "；".join(hints)
        base.side_effects = [
            "改网表侧会与 BOM 冲突，改 BOM 侧会与网表冲突——只改一侧必然留下新违反",
            "BOM 用封装库全名、网表用简称，命名映射需人工确认，不能机械拼接",
        ]
        return base

    base.level = LEVEL_NEEDS_DESIGN
    base.action = "需人工设计，引擎不给出具体改法"
    base.reason = _DESIGN_REASONS.get(
        a.kind, "该类断言的违反无法归因为单字段改动，必须由人重新设计"
    )
    return base


# --------------------------------------------------------------------------
# 应用到副本（绝不写回源案例）
# --------------------------------------------------------------------------


class RepairError(RuntimeError):
    """提案应用失败或回读校验失败。"""


def apply_to_copy(src_case: str, dst_case: str, proposals: list[Proposal]) -> list[Proposal]:
    """把 mechanical 提案应用到案例副本，返回实际应用的提案。

    只改**网表属性**（Value / Supplier Footprint / Supplier Part）。
    BOM / PCB 的连带同步**不做**：那是需要人工确认的连带影响，
    自动改会让「回归验证」失去意义（它正是用来暴露这些连带矛盾的）。
    """
    from .inject import Defect, InjectionError, make_variant  # 同包复用，避免两套复制逻辑漂移

    plist = proposals if isinstance(proposals, (list, tuple)) else []
    applied = [
        p for p in plist
        if getattr(p, "level", None) == LEVEL_MECHANICAL
        and isinstance(getattr(p, "field_name", None), str)
        and p.field_name
        and p.field_name not in ("__proto__", "prototype", "constructor")
        and isinstance(getattr(p, "designator", None), str)
        and p.designator
    ]

    def _apply(case: str) -> None:
        netlist = _netlist_path(case)
        data = _read_netlist_json(netlist)
        for p in applied:
            comp = _find_comp(data, p.designator)
            props = comp.get("props")
            if props is None:
                props = {}
                comp["props"] = props
            elif not isinstance(props, dict):
                raise RepairError(f"网表器件 {p.designator} 的 props 必须是 JSON 对象")
            props[p.field_name] = _safe_text(p.to_value)
        _write_text_atomic(netlist, json.dumps(data, ensure_ascii=False, indent=2))

    def _verify(case: str) -> bool:
        netlist = _netlist_path(case)
        data = _read_netlist_json(netlist)
        for p in applied:
            comp = _find_comp(data, p.designator)
            if _safe_text((comp.get("props") or {}).get(p.field_name, "")) != _safe_text(p.to_value):
                return False
        return True

    defect = Defect(
        id="REPAIR",
        name="应用机械修复提案（仅网表属性）",
        layer="netlist",
        description="把 mechanical 级提案写入副本的网表属性，用于回归验证",
        apply=_apply,
        expected=[p.assertion_id for p in applied],
        verify=_verify if applied else None,
    )
    try:
        make_variant(src_case, dst_case, defect)
    except InjectionError as exc:
        if isinstance(exc.__cause__, RepairError):
            raise exc.__cause__ from exc
        raise
    return applied


def _netlist_path(case: str) -> str:
    d = os.path.join(case, "export")
    if not os.path.isdir(d):
        raise RepairError(f"案例缺少目录: {d}")
    try:
        hits = sorted(
            f
            for f in os.listdir(d)
            if f.endswith("-netlist.net") and os.path.isfile(os.path.join(d, f))
        )
    except OSError as exc:
        raise RepairError(f"导出目录不可读: {d}: {_safe_text(exc)}") from exc
    if len(hits) != 1:
        raise RepairError(f"{d} 中匹配 -netlist.net 的文件应恰好 1 个，实际 {len(hits)} 个: {hits}")
    return os.path.join(d, hits[0])


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_text(k)!r}")
        out[k] = v
    return out


def _read_netlist_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise RepairError(f"网表不可读: {_safe_text(path)}: {_safe_text(exc)}") from exc


def _find_comp(data: dict, designator: str) -> dict:
    if not isinstance(data, dict):
        raise RepairError("网表顶层必须是 JSON 对象")
    comps = data.get("components")
    if comps is not None and not isinstance(comps, dict):
        raise RepairError("网表 components 必须是 JSON 对象")
    matches: list[dict] = []
    for c in (comps or {}).values():
        if not isinstance(c, dict):
            raise RepairError("网表 components 条目必须是 JSON 对象")
        props = c.get("props")
        if props is not None and not isinstance(props, dict):
            raise RepairError("网表器件 props 必须是 JSON 对象")
        if isinstance(props, dict) and props.get("Designator") == designator:
            matches.append(c)
    if not matches:
        raise RepairError(f"网表中找不到器件 {designator}")
    if len(matches) > 1:
        raise RepairError(f"网表中存在重复位号 {designator}（{len(matches)} 条），拒绝机械修改")
    return matches[0]


# --------------------------------------------------------------------------
# 回归验证
# --------------------------------------------------------------------------


def compare_reports(before: Report, after: Report) -> dict[str, Any]:
    """逐条对比修复前后的判定。

    分类：
    - fixed            修复前 FAIL，修复后 **PASS**
    - still_violated   修复前 FAIL，修复后仍 FAIL
    - unverified_after 修复前 FAIL，修复后既不是 FAIL 也不是 PASS
                       （证据缺失 / 取证失败）——**绝不能算已修复**
    - new_violation    修复前非 FAIL，修复后 FAIL  ← 阻断项
    - new_error        修复前非 ERROR，修复后 ERROR ← 阻断项
    - missing_after    修复前存在的断言在修复后报告里消失  ← 阻断项
    - verdict_changed  其它判定变化（需人工复核，不阻断）

    为什么必须把 `unverified_after` 单列
    ------------------------------------
    运行时断言依赖归档证据 + 工程文件清单哈希。修复补丁改了工程文件后，
    归档证据即失效，相关断言会如实降级为 UNVERIFIABLE。若把「不再是 FAIL」
    一律算作已修复，就会把「验证不了」谎报成「修好了」——
    这正是本项目最不能犯的错。
    """
    def _vstr(v: Any) -> str:
        raw = v.value if isinstance(v, Verdict) else v
        return _safe_text(raw).strip().upper()

    def _collect(rows: Any) -> dict[str, Any]:
        items = rows if isinstance(rows, (list, tuple)) else []
        out: dict[str, Any] = {}
        for r in items:
            if not isinstance(r, (Result, dict)):
                continue
            rid = _safe_text(r.get("id") if isinstance(r, dict) else r.assertion_id).strip()
            if rid:
                out[rid] = r
        return out

    def _vof(r: Any) -> str:
        return _vstr(r.get("verdict") if isinstance(r, dict) else getattr(r, "verdict", None))

    b = _collect(before.results)
    a = _collect(after.results)

    fixed: list[str] = []
    still: list[str] = []
    unverified_after: list[str] = []
    new_violation: list[str] = []
    new_error: list[str] = []
    missing_after: list[str] = []
    changed: list[dict[str, str]] = []

    for aid in sorted(set(b) | set(a)):
        rb = b.get(aid)
        ra = a.get(aid)
        if rb is None:
            changed.append({"id": aid, "before": "(缺失)", "after": _vof(ra)})
            continue
        if ra is None:
            # 修复前有的断言在修复后消失，无法证明已修复，必须阻断而不是静默跳过。
            missing_after.append(aid)
            changed.append({"id": aid, "before": _vof(rb), "after": "(缺失)"})
            continue

        vb, va = _vof(rb), _vof(ra)
        if vb == va:
            if va == Verdict.FAIL:
                still.append(aid)
            continue

        if vb == Verdict.FAIL:
            if va == Verdict.PASS:
                fixed.append(aid)
            elif va == Verdict.FAIL:
                still.append(aid)
            else:
                unverified_after.append(aid)
                changed.append({"id": aid, "before": vb, "after": va})
            continue

        if va == Verdict.FAIL:
            new_violation.append(aid)
            changed.append({"id": aid, "before": vb, "after": va})
            continue

        if va == Verdict.ERROR:
            new_error.append(aid)
            changed.append({"id": aid, "before": vb, "after": va})
            continue

        changed.append({"id": aid, "before": vb, "after": va})

    passed = (
        not new_violation
        and not new_error
        and not unverified_after
        and not missing_after
    )
    return {
        "passed": passed,
        "fixed": fixed,
        "still_violated": still,
        "unverified_after": unverified_after,
        "new_violation": new_violation,
        "new_error": new_error,
        "missing_after": missing_after,
        "verdict_changed": changed,
        "before_summary": before.summary,
        "after_summary": after.summary,
    }


def run_repair_study(
    case_dir: str,
    work_dir: str,
    assertion_file: str | None = None,
    refresh_runtime: bool = False,
) -> dict[str, Any]:
    """完整流程：出提案 → 应用到副本 → 重跑 → 对比。源案例只读。

    `refresh_runtime=True` 时会在**副本**上重新采集运行时证据：
    补丁改了工程文件后，源案例的归档证据对副本已失效，
    不重新采集就会让运行时断言降级为 UNVERIFIABLE，回归也就失去意义。
    默认**不**采集（不临时拉起编辑器，单元测试与无 CLI 环境行为一致）；
    CLI 不可用或未采集时，回归会如实把这些项列进 `unverified_after`，
    **不会**把它们算作已修复。
    """
    if (
        not isinstance(case_dir, (str, os.PathLike))
        or not str(case_dir).strip()
        or not isinstance(work_dir, (str, os.PathLike))
        or not str(work_dir).strip()
    ):
        raise ValueError("案例目录与回归工作目录必须是非空字符串或路径对象")
    src_abs = os.path.normcase(os.path.abspath(os.fspath(case_dir)))
    work_abs = os.path.normcase(os.path.abspath(os.fspath(work_dir)))
    try:
        common = os.path.commonpath([src_abs, work_abs])
    except ValueError:
        common = None
    if common is not None and (common == src_abs or common == work_abs):
        raise ValueError(
            "回归工作目录不能与源案例目录重叠（相同、位于源案例内或包含源案例）: "
            f"case={_safe_text(case_dir)}, work={_safe_text(work_dir)}"
        )
    before = run_case(case_dir, assertion_file)
    proposals = build_proposals(case_dir, assertion_file, report=before)

    dst = os.path.join(work_dir, "repaired")
    applied = apply_to_copy(case_dir, dst, proposals)
    _install_study_assertions(case_dir, dst, assertion_file)

    runtime_refresh = _refresh_runtime_evidence(dst) if refresh_runtime else None
    after = run_case(dst, os.path.join(dst, "assertions.json"))

    regression = compare_reports(before, after)
    return {
        "case": before.case,
        "proposals": [p.to_dict() for p in proposals],
        "applied": [p.assertion_id for p in applied],
        "runtime_refresh": runtime_refresh,
        "regression": regression,
    }


def _install_study_assertions(src_case: str, dst_case: str, assertion_file: str | None) -> None:
    """回归验证使用的断言集必须与修复前一致；自定义断言集也要重写路径后写入副本。"""
    if assertion_file is None:
        return
    src_default = os.path.join(src_case, "assertions.json")
    try:
        if os.path.samefile(assertion_file, src_default):
            return
    except OSError:
        pass
    load_assertions(assertion_file)
    try:
        with open(assertion_file, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise RepairError(f"断言集不可读: {_safe_text(assertion_file)}: {_safe_text(exc)}") from exc
    from .inject import rewrite_variant_assertions

    rewritten = rewrite_variant_assertions(data, "REPAIR")
    _write_text_atomic(
        os.path.join(dst_case, "assertions.json"),
        json.dumps(rewritten, ensure_ascii=True, indent=2),
    )


def _refresh_runtime_evidence(case_dir: str) -> dict[str, Any]:
    """在副本上重新采集运行时证据并覆盖归档。失败时如实记录，不抛异常。"""
    from .evidence import runtime as rt

    archive = os.path.join(case_dir, "runtime", "evidence.json")
    # 案例目录通常把 .eprj3 放在 <case>/project/ 下；rt.collect 要的是工程目录本身。
    project_dir = os.path.join(case_dir, "project")
    try:
        has_project_manifest = os.path.isdir(project_dir) and any(
            fn.lower().endswith(".eprj3")
            and os.path.isfile(os.path.join(project_dir, fn))
            for fn in os.listdir(project_dir)
        )
    except OSError as exc:
        return {
            "refreshed": False,
            "reason": f"工程目录不可读: {project_dir}: {_safe_text(exc)}",
        }
    if not has_project_manifest:
        project_dir = case_dir
    try:
        cli_ok = rt.cli_available()
        cli_path = rt.cli_path() if not cli_ok else ""
    except Exception as exc:
        return {
            "refreshed": False,
            "reason": f"运行时 CLI 可用性检测异常: {type(exc).__name__}: {_safe_text(exc)}",
        }
    if not cli_ok:
        return {
            "refreshed": False,
            "reason": f"{cli_path} 不可用：副本上的运行时断言将降级为 UNVERIFIABLE",
        }
    try:
        netlist = _netlist_path(case_dir)
        ids = sorted(
            {
                c.supplier_part
                for c in load_netlist(netlist).components.values()
                if c.supplier_part
            }
        )
    except Exception as exc:  # 网表坏了不影响采集其它证据
        ids = []
        netlist = f"(网表不可读：{type(exc).__name__})"

    try:
        ev = rt.collect(project_dir, lcsc_ids=ids)
    except Exception as exc:
        return {
            "refreshed": False,
            "reason": f"运行时证据采集异常: {type(exc).__name__}: {_safe_text(exc)}",
        }
    if not ev.available:
        return {"refreshed": False, "reason": _safe_text(ev.reason)}
    try:
        rt.save_archived(ev, archive)
    except Exception as exc:
        return {
            "refreshed": False,
            "reason": f"运行时证据归档写入失败: {archive}: {type(exc).__name__}: {_safe_text(exc)}",
        }
    return {
        "refreshed": True,
        "cli_version": _safe_text(ev.cli_version),
        "collected_at": _safe_text(ev.collected_at),
        "project_sha256": _safe_text(ev.project_sha256)[:16],
        "archive": os.path.relpath(archive, case_dir).replace("\\", "/"),
    }


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------

_LEVEL_LABEL = {
    LEVEL_MECHANICAL: "可机械执行（须人工确认后写回）",
    LEVEL_NEEDS_DECISION: "需人工判定",
    LEVEL_NEEDS_DESIGN: "需人工设计",
}


def render_markdown(study: dict[str, Any]) -> str:
    if not isinstance(study, dict):
        raise ValueError(f"修复研究数据必须是 dict，实际为 {type(study).__name__}")
    lines: list[str] = []
    lines.append(f"# 修复提案与回归验证：{_safe_text(study.get('case'))}")
    lines.append("")
    lines.append("> 本报告**不写回工程文件**。可机械执行的提案只应用到案例副本，用于回归验证。")
    lines.append("")

    props = study.get("proposals") or []
    lines.append("## 一、修复提案")
    lines.append("")
    if not props:
        lines.append("无违反项，无需修复。")
        lines.append("")
    else:
        counts: dict[str, int] = {}
        for p in props:
            lvl = p.get("level") if isinstance(p, dict) else None
            key = lvl if isinstance(lvl, str) else _safe_text(lvl)
            counts[key] = counts.get(key, 0) + 1
        lines.append("| 级别 | 条数 |")
        lines.append("|---|---|")
        for lvl in (LEVEL_MECHANICAL, LEVEL_NEEDS_DECISION, LEVEL_NEEDS_DESIGN):
            if counts.get(lvl):
                lines.append(f"| {_LEVEL_LABEL[lvl]} | {counts[lvl]} |")
        lines.append("")

        for p in props:
            if not isinstance(p, dict):
                continue
            lvl = p.get("level")
            level_label = (_LEVEL_LABEL.get(lvl, lvl) if isinstance(lvl, str) else _safe_text(lvl))
            lines.append(f"### {_safe_text(p.get('assertion_id'))} — {_safe_text(p.get('description'))}")
            lines.append("")
            lines.append(f"- 断言类型：`{_safe_text(p.get('kind'))}`")
            lines.append(f"- 级别：**{_safe_text(level_label)}**")
            if p.get("designator"):
                lines.append(f"- 位号：{_safe_text(p['designator'])}")
            lines.append(f"- 现状：{_safe_text(p.get('location'))}")
            lines.append(f"- 提案：{_safe_text(p.get('action'))}")
            lines.append(f"- 理由：{_safe_text(p.get('reason'))}")
            if p.get("source"):
                lines.append(f"- 意图依据：{_safe_text(p['source'])}")
            effects = p.get("side_effects") or []
            if isinstance(effects, str):
                effects = [effects]
            if effects:
                lines.append("- **连带影响（必须同时处理）**：")
                for s in effects if isinstance(effects, (list, tuple)) else []:
                    lines.append(f"  - {_safe_text(s)}")
            lines.append("")

    reg = study.get("regression")
    lines.append("## 二、回归验证")
    lines.append("")
    if reg is None:
        lines.append("未执行（加 `--regress` 才会把提案应用到副本并重跑）。")
        lines.append("")
        return "\n".join(lines)

    applied_txt = ", ".join(_safe_text(x) for x in (study.get("applied") or []))
    lines.append(f"已应用提案：{applied_txt or '无'}")
    lines.append("")

    rr = study.get("runtime_refresh")
    if rr is not None and not isinstance(rr, dict):
        rr = {"refreshed": False, "reason": _safe_text(rr)}
    if rr is not None:
        if rr.get("refreshed") is True:
            lines.append(
                f"副本上的运行时证据已重新采集（CLI {_safe_text(rr.get('cli_version'))}，"
                f"{_safe_text(rr.get('collected_at'))}，工程清单哈希 {_safe_text(rr.get('project_sha256'))}）。"
            )
        else:
            lines.append(f"副本上的运行时证据**未**重新采集：{_safe_text(rr.get('reason'))}")
        lines.append("")

    lines.append("| 项 | 修复前 | 修复后 |")
    lines.append("|---|---|---|")
    bs = reg.get("before_summary") or {}
    as_ = reg.get("after_summary") or {}
    for key, label in (("total", "断言总数"), ("pass", "PASS"), ("fail", "FAIL"), ("unverifiable", "UNVERIFIABLE"), ("error", "ERROR")):
        lines.append(f"| {label} | {_safe_text(bs.get(key, 0)) if isinstance(bs, dict) else '0'} | {_safe_text(as_.get(key, 0)) if isinstance(as_, dict) else '0'} |")
    lines.append("")

    def _join_ids(items: object) -> str:
        if not isinstance(items, (list, tuple)):
            return ""
        return ", ".join(_safe_text(x) for x in items)

    lines.append("| 分类 | 断言 |")
    lines.append("|---|---|")
    lines.append(f"| 已修复（FAIL→PASS） | {_md_cell_text(_join_ids(reg.get('fixed')) or '无')} |")
    lines.append(f"| 仍违反 | {_md_cell_text(_join_ids(reg.get('still_violated')) or '无')} |")
    lines.append(
        f"| **修复后无法验证**（不得算已修复） | {_md_cell_text(_join_ids(reg.get('unverified_after')) or '无')} |"
    )
    lines.append(f"| **新增违反** | {_md_cell_text(_join_ids(reg.get('new_violation')) or '无')} |")
    lines.append(f"| 新增求值错误 | {_md_cell_text(_join_ids(reg.get('new_error')) or '无')} |")
    lines.append(
        f"| **修复后断言结果缺失**（不得算已修复） | {_md_cell_text(_join_ids(reg.get('missing_after')) or '无')} |"
    )
    lines.append("")
    if reg.get("verdict_changed"):
        lines.append("判定变化明细：")
        lines.append("")
        lines.append("| 断言 | 修复前 | 修复后 |")
        lines.append("|---|---|---|")
        for c in reg["verdict_changed"]:
            if not isinstance(c, dict):
                continue
            lines.append(f"| {_md_cell_text(c.get('id'))} | {_md_cell_text(c.get('before'))} | {_md_cell_text(c.get('after'))} |")
        lines.append("")

    lines.append("## 三、结论")
    lines.append("")
    if reg.get("passed") is True:
        lines.append("**回归通过**：无新增违反、无新增求值错误，且没有「修复后无法验证」的项。")
    else:
        lines.append(
            "**回归未通过**：出现新增违反 / 新增求值错误 / 修复后无法验证 / 修复后结果缺失的项，"
            "说明只应用属性级提案会引入新的不一致，**不得单独写回**。"
        )
        if reg.get("new_violation"):
            lines.append("")
            lines.append(f"新增违反：{_safe_text(_join_ids(reg['new_violation']))}")
        if reg.get("unverified_after"):
            lines.append("")
            lines.append(
                f"修复后无法验证（证据缺失或取证失败，**不算已修复**）："
                f"{_safe_text(_join_ids(reg['unverified_after']))}"
            )
        if reg.get("missing_after"):
            lines.append("")
            lines.append(
                f"修复后断言结果缺失（**不得算已修复**）：{_safe_text(_join_ids(reg['missing_after']))}"
            )
    lines.append("")
    return "\n".join(lines)