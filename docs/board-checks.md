# 双层、四层与多层板级验收

2026-12-09 更新。断言规格现有 **144 类**（覆盖双层/四层/六层/八层高速 SI/PI、PCB DFM/高压安规/SMT 良率/结构限高、电路拓扑、总线防呆、功率/模拟安全与运行时取证），以下板级/工程断言均可在交接断言集中引用，也可通过 MCP `list_assertion_kinds` 或 [`skill/assertboard/references/assertion-catalog-144.md`](../skill/assertboard/references/assertion-catalog-144.md) 查询全部 120 类规格。最新全量已在本机 **嘉立创 EDA Pro `4.1.128.eafc08c8`** 上完成 `format validate` 与现场运行时证据复验。

| 断言 | 判定依据 | 参数 |
| --- | --- | --- |
| `pcb_stackup_thickness` | 编辑器 `getStackup()` 返回的总厚度或指定铜层、介质层厚度。报告同时保留原始值与换算后的毫米值。 | `range_mm` 为正数闭区间，选填 `layer_id`。 |
| `pcb_net_track_layers` | PCB 源文件的 LINE、ARC 和已启用铜层。直线违反项附网络、层和中点坐标，弧线附网络、层和图元 ID。 | `net` 为网络名，`allowed_layer_ids` 为允许的铜层 ID 列表。 |
| `pcb_track_pair_clearance` | 两网同层 LINE 的中心线距离扣除两段各自半线宽，取每个铜层的最小铜边间距。报告附网络、铜层、两个图元 ID 和第一段线的中点坐标。 | `nets` 为两个不同网络名，`min_clearance_mm` 为设计规定的最小间距，选填 `layer_ids`。 |
| `pcb_diff_pair_skew` | 嘉立创编辑器已定义的焊盘对组及组内两对焊盘各自的最短布线路径长度。 | `pad_pair_group`、`positive_pads`、`negative_pads` 和 `max_skew_mm`。 |
| `pcb_diff_pair_via_symmetry` | PCB 的 VIA 与 BLIND 规则。检查差分正负网络换层过孔数是否对称、能否在半径内一一配对且钻孔跨层与可接触铜层一致。 | `positive_net`、`negative_net`、`max_pair_distance_mm`，选填 `max_vias_per_net`、`require_same_span`。 |
| `pcb_reference_plane_gap` | 已保存的 `POURED` 面铜。检查指定直线走线中心线投影及跨共享端点的连续缺口长度与中点坐标。 | `signal_net`、`signal_layer_id`、`reference_net`、`reference_layer_id` 和 `max_gap_mm`，选填 `track_ids`。 |
| `pcb_return_via_proximity` | PCB 的 VIA、BLIND 规则与 `unusedInnerLayers`。检查每个指定信号过孔在给定半径内是否存在桥接全部 `reference_layer_ids` 的参考网络回流过孔。 | `signal_net`、`reference_net`、`reference_layer_ids`、`max_distance_mm`，选填 `via_ids`。 |
| `pcb_copper_edge_clearance` | PCB 板框多边形（支持 `L` 与 `["R", x, y, w, h, rot, radius]`）到焊盘、过孔与直线走线铜边的最小净距。 | `min_clearance_mm`，选填 `include`、`nets`、`exclude_designators`、`layer_ids`。 |
| `pcb_via_annular_ring` | PCB 的 VIA 与 BLIND 规则。检查 `(外径 - 孔径) / 2 >= min_ring_mm`，定位违规过孔 ID、网络与坐标。 | `min_ring_mm`，选填 `nets`、`layer_ids`。 |
| `pcb_net_length_window` | PCB 源文件的直线与 `TPcbArc` 圆弧/蛇形走线精确总长（mm），检查是否落在 `[min_mm, max_mm]`；未建模弧线直段已超上限仍判 FAIL，其余降级需人工确认。 | `net`、`range_mm`（`[min, max]`），选填 `layer_ids`。 |
| `pcb_diff_pair_length_match` | PCB 源文件的差分正负网络直线 + `TPcbArc` 圆弧蛇形精确总长差（mm），无需焊盘对组；遇未建模弧线保守降级需人工确认。 | `positive_net`、`negative_net`、`max_skew_mm`，选填 `layer_ids`。 |
| `pcb_via_stub_max` | 结合 `getStackup()` 物理层厚、过孔钻孔跨层与实际连接铜层，计算高速过孔未使用孔壁残桩长度（mm）。 | `net`、`max_stub_mm`，选填 `via_ids`。 |
| `pcb_signal_layer_reference_adjacent` | 结合物理 `zIndex` 叠层与覆铜网络，检查高速信号层是否紧邻指定参考平面且介质厚度不超限。 | `signal_layer_ids`、`reference_nets`，选填 `max_dielectric_mm`。 |
| `pcb_via_track_clearance` | 按过孔可接触铜层（尊重盲埋孔与 `unusedInnerLayers`）检查异网过孔到直线走线的同层铜边净距。 | `via_net`、`track_net`、`min_clearance_mm`，选填 `layer_ids`。 |
| `pcb_parallel_crosstalk_3w` | 检查同层两网平行走线（重叠 >= `min_parallel_run_mm`）是否满足 3W 或指定倍数中心距，忽略短交叠与正交跨越。 | `nets`、`min_parallel_run_mm`，选填 `min_center_w_factor`、`max_angle_deg`、`layer_ids`。 |
| `pcb_diff_pair_coupling_and_split` | 检查差分对内平行耦合铜边间距窗口，并可选结合 `POURED` 同步检查双线是否跨越参考平面分割缺口。 | `positive_net`、`negative_net`、`gap_range_mm`，选填 `layer_ids`、`reference_net`、`reference_layer_id`、`max_split_gap_mm`。 |
| `pcb_power_via_array` | 检查电源网络桥接指定铜层的合格过孔数量与载流预算（尊重盲埋孔、孔径下限与器件周边半径）。 | `net`、`required_layer_ids`、`min_via_count`，选填 `min_hole_mm`、`around_designator`、`radius_mm`、`current_per_via_a`、`min_total_current_a`。 |
| `pcb_silkscreen_pin1_marker` | 检查指定器件对应丝印层（3/4）的位号可见性与 1 脚/极性丝印标记（支持板级与封装库丝印变换，自动过滤大外形框）。 | `designators`，选填 `require_refdes_visible`、`require_pin1_marker`、`marker_max_distance_mm`、`pin1_name`。 |
| `pcb_testpoint_coverage` | 检查关键网络的测试点（`TP*` 器件或达标外层探针焊盘）覆盖率与单面探测要求。 | `required_nets`，选填 `min_coverage_ratio`、`min_per_net`、`tp_prefixes`、`allow_outer_pad_diameter_mm`、`required_side`。 |
| `pcb_thermal_via_array` | 检查功率/QFN 器件热焊盘下散热过孔数量、导热跨层与防回流焊漏锡的最大孔径限制。 | `designator`、`thermal_net`、`min_via_count`，选填 `thermal_pad_pin`、`required_layer_ids`、`pad_margin_mm`、`min_hole_mm`、`max_hole_mm`。 |
| `pcb_keepout_zone_clear` | 检查 `.epcb2` `PROHIBIT REGION` 或显式矩形禁布区内是否违规存在器件、过孔、走线或覆铜。 | 选填 `zone_names`、`zones`、`prohibit_types`、`exempt_nets`、`exempt_designators`。 |
| `pcb_component_courtyard_clearance` | 按同面器件焊盘外包络（Courtyard）核对相邻器件净距，防止 SMT 贴片机械碰撞。 | `min_clearance_mm`，选填 `courtyard_margin_mm`、`exclude_designators`、`designators`。 |
| `pcb_via_in_pad_check` | 检查贴片 SMD 焊盘内是否违规放置盘中孔（Via-in-Pad，防止回流焊漏锡立碑）。 | 选填 `min_edge_clearance_mm`、`allow_designators`、`allow_nets`。 |
| `pcb_mounting_hole_clearance` | 检查安装孔螺帽净空半径内是否存在违规器件、走线或过孔，及孔心到板边安全距离。 | `keepout_radius_mm`、`designators` 或 `min_hole_mm`，选填 `min_board_edge_mm`、`exempt_nets`。 |
| `pcb_acid_trap_acute_angle` | 检查同网同层直线走线交汇处内夹角，拦截 `< min_angle_deg`（默认 85°）的锐角酸陷阱。 | 选填 `min_angle_deg`、`nets`、`layer_ids`。 |
| `pcb_trace_current_capacity` | 按 IPC-2221 公式（区分内外层、铜厚与温升）校验电源走线载流线宽。 | `net`、`current_a`，选填 `copper_oz`、`temp_rise_c`、`layer_ids`。 |
| `pull_resistor_present` / `decoupling_cap_present` / `esd_tvs_protection_present` / `voltage_divider_ratio` / `crystal_load_network` | 电路拓扑与参数级专项：上下拉电阻、去耦电容+距离、ESD/TVS 保护、分压比/目标电压、晶振双负载电容与对称性。 | 见 `assertboard kinds` 或 MCP `list_assertion_kinds`。 |
| `uart_tx_rx_crossover` / `spi_bus_integrity` / `polarized_component_orientation` / `net_no_short_between_rails` / `bom_dnp_and_value_sanity` | 接口总线防呆、电源极性防反接、多电源域防短接及 BOM 完备性/重复位号/DNP 校验。 | 见 `assertboard kinds` 或 MCP `list_assertion_kinds`。 |
| `pcb_via_span` | PCB 的 VIA 记录，结合 BLIND 规则的起止铜层。违反项附网络、图元 ID、实际层对及坐标。 | `allowed_spans` 是设计允许的铜层 ID 对，`nets` 可选。 |

`pcb_stackup` 继续检查层数和铜层类型顺序。铜层数与叠层明细相互矛盾、铜层物理顺序无法确定时返回需人工确认。新断言的厚度范围、允许走线层须有设计或制造依据。找不到指定层、缺少厚度单位、没有读到指定网络的走线时返回需人工确认。

| 本机原工程 | 总厚度 | 单层厚度 | 走线层 |
| --- | --- | --- | --- |
| RC 双层板 | 1.60005 mm | 顶层铜 0.0350266 mm | OUT 有 3 段顶层走线，限定顶层通过，限定底层违反。 |
| 官方徽章四层板 | 1.69368 mm | 介质层 Dielectric2 为 0.0118182 mm | 3V3 有 107 段走线，允许顶层和底层通过，只允许顶层违反。 |

每个工程对总厚和单层厚分别执行一组范围内、一组范围外的断言。两块板合计 **6 条通过、6 条违反，均符合预期**。这些范围用于验证求值器，项目设计要求仍取各自的已冻结意图。另在四层板副本中把一段 5V 走线从顶层移到 Inner2。顶层限定断言由通过变为违反，定位到铜层 ID 16 和中点 `(12.0625, -30.5919) mm`。

现有板级检查还包括板框、叠层、指定层覆铜、原理图和 PCB 网表一致性、布通以及 DRC。走线层断言覆盖 LINE 和 ARC。统一默认线宽规则已在四层板的外层和两个内层逐段对照嘉立创 DRC，另可按铜层传入设计方给定的最小线宽。[四层线宽实测](assertion-quality/project-track-rules/README.md#四层板内层线宽复验)

全路径回流连续性、自动解析工程间距规则、特性阻抗与传播时延、过孔电气接触和制造方工艺限制需要各自的工程证据。六层及更多层采用相同的断言机制，实测覆盖需由对应层数的真实工程及注入缺陷建立。

## 换层回流过孔距离

`pcb_return_via_proximity` 补齐信号换层位置的回流过孔检查，复用与 `pcb_via_span` / `pcb_net_routed` 相同的 `ViaLayers.contact_layers` 规则解析。每个被检信号过孔必须在 `max_distance_mm` 内存在至少一个 `reference_net` 过孔，且该参考过孔的可接触铜层包含全部 `reference_layer_ids`。若范围内仅有跨层不足的盲埋孔或隐藏了目标内层焊盘（`unusedInnerLayers`）的过孔，报告仍判 `FAIL` 并在详情中点出该近邻过孔及缺失的铜层；若范围内存在跨层或坐标无法解析的参考过孔，则保守返回 `UNVERIFIABLE`。

```json
{
  "id": "RET-USB-1",
  "kind": "pcb_return_via_proximity",
  "description": "USB_DP 换层过孔 1.5 mm 内必须有桥接 Inner1(15) 与 Inner2(16) 的 GND 回流过孔",
  "source": "官方四层徽章板源工程与对照变体的预设阈值",
  "params": {
    "signal_net": "USB_DP",
    "reference_net": "GND",
    "reference_layer_ids": [15, 16],
    "max_distance_mm": 1.5,
    "via_ids": ["f077a55a2c14e31f"]
  }
}
```

在官方徽章四层板（`board/rev3-4layer`，清单哈希 `f3da60a2263ecb8d`）及三份源工程变体上验证，四份 `.epcb2` 均通过本机 `lceda-pro 4.1.126 format validate --lenient true`（`error_count=0`）：未改动基线的 `USB_DP` 过孔 `f077a55a2c14e31f` 最近有效 `GND` 过孔距 **2.03531 mm**（超 1.5 mm 判 `FAIL`，定位 `(53.5599, -29.7819) mm`）；在 `(2070, -1172.5) mil`（距 **0.981926 mm**）补放 `GND` 通孔后判 `PASS`；同坐标换成顶层到 Inner1 的盲孔或隐藏 Inner2 焊盘（`unusedInnerLayers=[16]`）后均判 `FAIL` 并定位原因。[四层回流过孔验证记录](return-via-4layer-verification.json)

### 六层/八层高速板与工程 DFM/DFT 独立案例（`cases/six-layer-hs`、`cases/eight-layer-hs`）

修复了 `pcb_pour_net` 图层别名解析的多层板隐患：原实现将 `L4` 硬编码映射到 `BOTTOM`，在六层/八层板上会误检底层而非第 4 层铜，且无法解析 `L6`/`L8`。现改为按叠层物理 `zIndex` 顺序解析 `L1..L<N>`，越界层号返回 `UNVERIFIABLE`。

- **六层高速案例 `cases/six-layer-hs`**：采用嘉立创标准 6 层 1.6 mm 物理叠层（`0.10 / 0.15 / 0.90 / 0.15 / 0.10 mm`），先后通过 `lceda-pro 4.1.126` 与 **`4.1.128`** `format validate --lenient true`（`error_count=0`，`records=403, docs=10, pcb_records=214`），并已由最新 **`4.1.128`** 桌面端现场采集 `runtime/evidence.json` 及 8 步原始 JSON：**24/24 条断言全部 PASS**，8 种六层缺陷注入 **8/8（100%）检出、0 误报**（[六层板缺陷注入报告](defect-injection-6layer/report.md) · [4 厂商量化对照](model-runs/six-layer-hs/quality.md)）。
- **八层高速与工程 DFM/DFT 案例 `cases/eight-layer-hs`**：采用标准 8 层 1.6 mm 物理叠层（`Top / Inner1-GND / Inner2-SIG / Inner3-PWR / Inner4-GND / Inner5-SIG / Inner6-GND / Bottom`），集成真实 `TPcbArc` 180° 圆弧蛇形补偿、紧密差分耦合与参考面跨分割检查、内层 3W 串扰检查、6 孔 `VCC_3V3` 电源过孔载流阵列、4 孔防漏锡散热过孔阵列、顶层丝印 1 脚标识、5 路测试点覆盖与全层 `ANT_KEEPOUT` 禁布区。先后通过 `lceda-pro 4.1.126` 与 **`4.1.128`** `format validate --lenient true`（`error_count=0`，`records=465, docs=10, pcb_records=276`），并已由最新 **`4.1.128`** 现场采集真实运行时证据：**25/25 条断言全部 PASS**，10 种八层与工程缺陷注入 **10/10（100%）检出、0 误报**（[八层板缺陷注入报告](defect-injection-8layer/report.md) · [4 厂商量化对照](model-runs/eight-layer-hs/quality.md)）。
- **100 → 120 类扩展与 `POURED.pourFill` 实心铜皮孤岛连通**：`src/assertboard/evaluators_extended.py` 补充 20 类功率/模拟/高速接口/DFM/结构限高/孤立单脚网断言，`connectivity.py` 支持 `POURED.pourFill` 铜皮孤岛连通重建（`pcb_net_routed` 可选 `include_filled_pours: true`）。

## 差分过孔对称与板边铜距

- **`pcb_diff_pair_via_symmetry`**：使用精确二分图最大匹配核对差分正负网络的换层过孔一一配对距离与跨层一致性（通孔/盲埋孔与 `unusedInnerLayers`）。在官方徽章四层板（`USB_DP` / `USB_DM`，`max_pair_distance_mm=1.0`）上验证：原始工程 2 对通孔分别相距 **0.7087 mm** 与 **0.8000 mm**（`PASS`）；删去 1 孔、拉远配对孔 60 mil（至 **2.324 mm**）或将一侧改为 `Top ↔ Inner1` 盲孔后均判 `FAIL`，全部变体通过 `lceda-pro 4.1.126 format validate --lenient true`（`error_count=0`）。
- **`pcb_copper_edge_clearance`**：核对焊盘、过孔与直线走线铜边到板框多边形的最小安全净距，支持 `exclude_designators` 豁免板边连接器；遇到含圆弧板框或范围内弧线走线时返回 `UNVERIFIABLE`。同步修正了 `pcb.py` 对官方 `TPcbSinglePolygon` 矩形 `["R", x, y, w, h, rot, radius]` 及 `ARC`/`CARC` 指令的解析。在 RC 双层板实测：未改动对照通过（`min_clearance_mm=0.3`），距板边 `0.127 mm` 的注入走线被精准拦截。[差分过孔与板边铜距验证记录](diff-pair-via-and-edge-verification.json)

## 过孔最小焊环与网络走线总长

- **`pcb_via_annular_ring`**：直接按 `(外径 - 孔径) / 2` 核对过孔焊环宽度，支持按网络与按可接触铜层 `layer_ids`（含盲埋孔）筛选。在官方徽章四层板（380 个过孔）与呼吸灯双层板（11 个过孔）上验证：原板最紧焊环分别为 **0.1079 mm** 与 **0.1525 mm**（`min_ring_mm=0.075` 均 `PASS`）；将单个过孔外径缩小至焊环 **0.0508 mm** 后两块板均精准定位违规过孔与坐标并判 `FAIL`，且原始与变异 `.epcb2` 均通过 `lceda-pro 4.1.126 format validate --lenient true`（`error_count=0`）。
- **`pcb_net_length_window`**：汇总指定网络（可选 `layer_ids`）的 PCB 直线走线总长并核对 `[min_mm, max_mm]` 区间；若范围内存在未建模弧线走线，直段总长已超过上限时仍确定判 `FAIL`，其余保守返回 `UNVERIFIABLE`。在官方四层板（`3V3` 共 107 段、总长 **135.3470 mm**）与呼吸灯板（`BAT` 共 10 段、总长 **28.2189 mm**）完成区间内 `PASS` 与超限 `FAIL` 实测。[过孔焊环与网络走线总长验证记录](via-annular-and-net-length-verification.json)

## 参考铜覆盖

同网同层、两个端点完全相同的直线记录，即使方向相反，重合的同一缺口也只计一次。例如 10 mil 的缺口被正反各导出一次，实测长度仍是 10 mil。不同网络或铜层的记录分别判定。

在编辑器中重铺目标参考层并保存，再提交工程给 `handoff`。断言根据设计意图指定信号网络、参考网络、各自铜层和可接受的单段最长缺口。取证按覆铜父图元查找 `POURED`，用实际面铜的边缘与空洞计算直线中心线覆盖区间。直线及圆弧轮廓都可参与计算。缺少保存的填充、遇到负片参考层或无法解释的轮廓时，返回需人工确认。选定整网时发现弧线走线也会标记需人工确认；明确超限的直线缺口仍会报违反。[嘉立创多边形格式](https://prodocs.lceda.cn/en/format/pcb/shape/) · [嘉立创实际填充读回接口](https://prodocs.lceda.cn/cn/api/reference/pro-api.ipcb_primitivepoured.getstate_pourfills.html)

```json
{
  "id": "RP-1",
  "kind": "pcb_reference_plane_gap",
  "description": "顶层指定 USB_DP 线段下方的 Inner1 GND 连续缺铜长度至多为 0.3 mm",
  "source": "本机四层板对照实验的预设阈值",
  "params": {
    "signal_net": "USB_DP",
    "signal_layer_id": 1,
    "reference_net": "GND",
    "reference_layer_id": 15,
    "track_ids": ["fa042276fee05308"],
    "max_gap_mm": 0.3
  }
}
```

本机在官方徽章四层板的两个副本中，用嘉立创重铺 Inner1 GND。对照副本的目标走线覆盖完整。注入副本在目标线段下方添加禁止覆铜区域，重铺后检出 **1.22428 mm** 缺口，定位中点为 **(55.6859, −31.2674) mm**。0.3 mm 用于本次对照实验，实际项目按设计意图独立设置。[本机对照与门禁结果](reference-plane-native.json)

这条断言支持单段及**跨共享端点连续多段**（含折弯/分段打断）直线中心线下的面铜覆盖合并计算。它只统计填充面，热焊盘连筋等细铜线不计入；过孔换层回流已由 `pcb_return_via_proximity` 覆盖，阻抗与传播时延需要另行取证。

### 跨拐点的连续缺铜

对同网、同层、端点相接的无分支直线走线，沿完整路径累计连续缺铜长度，并按路径长度定位中点。直线段数超过 16 时也能完整计算。复杂分支搜索达到上限时，已证明超限的路径仍报违反，其余无法确定的情况标为需复核。该计算也用于差分对跨分割检查。

嘉立创专业版 4.1.148 在双层和四层板的独立副本上重铺 GND。每组只在注入副本的信号拐角下方增加禁止覆铜区域。实验取 1 mm 上限，两组对照的目标走线都读到 0 mm 缺口。下表为注入副本的结果。[本机交接与分段复算记录](reference-plane-bend-native.json)

| 目标 | 最长单段缺口 | 沿路径连续缺口 | 缺口中点（mm） | 交接 |
| --- | ---: | ---: | --- | --- |
| 双层 SDA，参考底层 | 0.607674 mm | 1.07474 mm | (18.3652, 14.0016) | 拦截 |
| 四层 USB_DP，参考 Inner1 | 0.603865 mm | 1.11500 mm | (55.6531, −30.4212) | 拦截 |

现场工程各用两段走线。另在内存中将两段走线等分为 64 段，逆序输入相同的已保存铜皮，分别有 43 段、38 段落在缺口内，累计长度与中点均与现场结果一致。

## 过孔跨层范围

`pcb_via_span` 按工程中的实际铜层 ID 核对过孔的钻孔起止层。无规则绑定的普通通孔使用顶层 ID 1 与底层 ID 2。盲埋孔以 VIA 的 `ruleName` 查找已有规则，读取编辑器保存的 `staLayerId`、`endLayerId`。遇到未找到规则、重名、引用未启用铜层或未验证的过孔类型，返回需人工确认。焊盘在内层的实际电气接触和制造可行性另有验收依据。[嘉立创过孔格式](https://prodocs.lceda.cn/cn/format/pcb/pad_via/) · [盲埋孔规则管理](https://prodocs.lceda.cn/cn/pcb/design-design-rule/)

```json
{
  "id": "VIA-SPAN-1",
  "kind": "pcb_via_span",
  "description": "USB_DP 只允许通孔或顶层到 Inner1 的盲孔",
  "source": "本机对照实验的预设层对",
  "params": {"nets": ["USB_DP"], "allowed_spans": [[1, 2], [1, 15]]}
}
```

本机嘉立创 4.1.126 在双层呼吸灯板回读了 4 个 VCC 通孔。四层徽章板副本上，先由编辑器保存顶层到 Inner1 的规则，再用同样的实测规则结构构造 Inner1 到 Inner2 的对照。两种过孔的图元坐标分别出现在 `Drill_PTH_Top_to_Inner1.DRL`、`Drill_PTH_Inner1_to_Inner2.DRL`。实验中的规则层编号与图层 ID 有区别，例如规则名称“1-2”对应图层 ID 1 和 15。断言使用真实图层 ID。

四层板正常交接报告核对了 4 个 `USB_DP` 过孔。允许三个实测层对的对照断言通过，限定只有通孔和顶层到 Inner1 的断言仅命中埋孔，定位到层对 15 ↔ 16 和坐标 `(32.0040, -24.8920) mm`。客户端对错误字段的副本把三个测试图元回读为普通通孔，AssertBoard 对其原始规则证据返回需人工确认。[本机逐过孔与钻孔坐标记录](via-span-native.json)

### 盲埋孔参与布通判定

`pcb_net_routed` 使用与 `pcb_via_span` 相同的规则解析。走线、焊盘和过孔之间只有在可接触的铜层上才建立连接，同层几何关系仍按铜边范围计算。跨多个内层的盲埋孔使用工程记录的物理层序。隐藏焊盘所在层不会用于证明连通。可能依赖未知过孔或尚未重建的负片内电层、弧线、覆铜的分组返回需人工确认。具有明确禁止区域类型的 `REGION` 作为设计约束处理。[嘉立创层顺序格式](https://prodocs.lceda.cn/cn/format/pcb/common/) · [嘉立创禁止区域](https://prodocs.lceda.cn/cn/pcb/place-prohibited-region/)

在四层徽章板临时副本中，将 `USB_DP` 的一个顶到底通孔替换为顶层到 Inner1 的盲孔。走线、网络名和过孔坐标均保持相同。嘉立创测量的 `J1:A6 → U1:33` 路径从约 982.3665 mil 变为 0，另一条 USB 路径的测量保持一致。修复前几何断言在两份副本上均通过。修复后，通孔对照通过，盲孔副本报告孤立焊盘 `U1.33`，并给出过孔 ID、层对和坐标。[本机路径测量与交接记录](via-connectivity-native.json)

## 差分路径长度差

在嘉立创 PCB 中为目标差分路径保存一个焊盘对组。交接断言填写工程里的组名和正负线各自的起止焊盘。运行时只读已有焊盘对组，并把每对焊盘的测量值留在归档证据中。[嘉立创焊盘对组管理](https://prodocs.lceda.cn/en/pcb/design-pad-pair-group-manager/) · [最短路径长度接口](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_drc.getpadpairgroupminwirelength.html)

```json
{
  "id": "USB-SKEW",
  "kind": "pcb_diff_pair_skew",
  "description": "连接器 A 面至 MCU 的两条 USB 路径长度差至多为 0.10 mm",
  "source": "本机对照实验的预设要求",
  "params": {
    "pad_pair_group": "AB_ROUTE",
    "positive_pads": ["J1:A6", "U1:33"],
    "negative_pads": ["J1:A7", "U1:32"],
    "max_skew_mm": 0.1
  }
}
```

双层 RC 副本上，两条指定路径原长 180 mil、220.68 mil。加入总长 100 mil 的绕线后，第一条变为 280 mil。长度差从 1.03327 mm 变为 1.50673 mm，以预设的 1.2 mm 为界由通过变为违反。

官方四层徽章板有 A、B 两组 USB 连接器焊盘。编辑器实测整网长度为 1083.088 mil、1136.790 mil，从 A6/A7 到 MCU 的两条指定路径均约为 982.366 mil。整网差值约 1.364 mm，指定 A 面路径差值约 0.000028 mm。在副本内拉长正线 16 mil 后，指定路径差值变为 0.406428 mm，默认交接流程以 0.10 mm 的预设限值返回 `rejected`，报告保留了四个焊盘标识和两条路径实测值。工程的量产限值应取项目规格。[本机四组测量及交接记录](diff-pair-native.json)

断言比较编辑器返回的焊盘对路径长度。焊盘对组缺失、同名组无法唯一确定、指定端点和组内记录不符或路径返回 0 时，报告标为需人工确认。采用旧的证据归档时，需重新采集本项加入之后的现场证据。

## 指定网络的同层走线间距

以下断言适用于设计已经给出两网走线最小间距的工程。填写实际网络名和铜层 ID。省略 `layer_ids` 时，核对两网都有可用直线的铜层。

```json
{
  "id": "CLEAR-1",
  "kind": "pcb_track_pair_clearance",
  "description": "Inner1 的 USB_DP 与 USB_DM 直线走线铜边至少相距 0.20 mm",
  "source": "本机对照实验的预设要求",
  "params": {"nets": ["USB_DP", "USB_DM"], "min_clearance_mm": 0.2, "layer_ids": [15]}
}
```

在 RC 双层板顶层和官方徽章四层板 Inner1 的临时副本上放置两段平行的 8 mil 走线。对照组的中心间距为 20 mil，铜边净距为 12 mil。注入组将中心间距收窄至 10 mil，铜边净距为 2 mil。AssertBoard 使用预先设定的 0.20 mm 下限，嘉立创使用工程中已有的 DRC 规则。两边均通过指定图元 ID 核对这两段走线。[嘉立创设计规则](https://prodocs.lceda.cn/cn/pcb/design-design-rule/) · [本机逐图元记录](track-clearance-native.json)

| 工程和指定层 | 对照组 | 注入组 |
| --- | --- | --- |
| RC 双层板顶层，`IN / OUT` | 0.3048 mm，通过。嘉立创未对目标线对报间距违反。 | 0.0508 mm，违反。嘉立创报出相同两个图元。 |
| 徽章四层板 Inner1，`USB_DP / USB_DM` | 0.3048 mm，通过。嘉立创未对目标线对报间距违反。 | 0.0508 mm，违反。嘉立创报出相同两个图元。 |

断言的范围是指定两网的同层直线铜边，完整的板级间距仍通过嘉立创 DRC 检查。缺少两网的同层配对、指定铜层证据不足、直线缺少有效几何或检查范围出现弧线时需要复核。已经定位到的直线间距违反仍会报告。

## 工程格式预检

4.1.148 实测发现部分编辑器保存的工程含显示属性空值、图层颜色格式和封装库元数据类型诊断。若每条错误都能对应到已验证的元数据类型，交接可继续在副本取证，同时把格式问题作为独立复核项写入报告。两组对照的电气断言通过，门禁均为 `needs_review`。两组注入副本均为 `rejected`。查看 `gate.json` 中的 `format_review_files`、`format_review_id` 和 `format-validation.json` 中的原始诊断。缺失诊断、未知错误、PCB 自身的规则错误或结构损坏仍在打开编辑器前停止。

从仓库根目录运行以下 PowerShell 命令。输出路径须为新文件。

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard format-check cases/upstream-rc-filter/project --json tmp/rc-format.json
```

`format-check` 用 JSON 解析器读取 `.eprj3` 清单，对 `.esch2`、`.epcb2`、`.epan2`、`.ecfg` 逐文件运行 `lceda-pro format validate --lenient true`。报告保留文件相对路径、官方代码、严重程度，以及官方提供的行号、图元 ID 和文档类型。源码预检覆盖已交付的文档，工程内跨文档一致性由后续客户端取证和断言继续检查。[嘉立创目录工程格式](https://github.com/easyeda/easyeda-eprj3-format/blob/main/README.md)

独立命令退出码为 0 通过预检、1 源码结构损坏、2 校验证据缺失、3 需人工复核。交接调用先在快照上预检，再打开工程取证。交接遇到结构损坏返回 `blocked`、退出码 2，并在 `format-validation.json` 中保留证据。

这次预检通过了 **7 份本机工程**。RC 双层板、同总线双 EEPROM 对照和冲突原理图各有一处库符号图片引用缺失，经本机工程回读核对后标为格式提示。原始官方错误保留，电气断言照常运行。RC 双层工程随后完成现场交接，得到 5 通过、3 违反，和原有验收记录一致。官方徽章工程记录了 28 条官方告警，正常完成预检。[RC 工程原始交接记录](upstream-agent/README.md)

对 RC 工程的五份临时副本分别注入损坏。五份均在 `stage=format` 阻断，未进入现场取证。

| 注入 | 诊断 | 位置 |
| --- | --- | --- |
| PCB 走线载荷不是 JSON | `DATA_NOT_JSON` | `pcb/PCB1.epcb2` 第 367 行 |
| PCB 走线记录头不是 JSON | `HEAD_NOT_JSON` | `pcb/PCB1.epcb2` 第 367 行 |
| PCB 源文件为空 | `EMPTY_INPUT` | `pcb/PCB1.epcb2` |
| 删除第一条文档头 | `DOCHEAD_NOT_FIRST` | `pcb/PCB1.epcb2` 第 1 行 |
| 清单 JSON 不合法 | `MANIFEST_NOT_JSON` | `upstream-rc-filter.eprj3` 第 2 行 |

六个案例在七份源工程上复采，工程哈希一致。四组既有电气缺陷全部检出，共 46/46，对照组无新增误报。官方四层板在本页 2026-12-09 时点为 18 通过、2 违反、1 需人工确认；因 2026-12-16 起 `PB-21` 按「声明字段须两侧都比中」改判，**现行基线为 17 通过、2 违反、2 需人工确认**（2026-12-26 注记，见[官方四层板验收报告](official-4layer/report.md)）。[本机复验入口](../tools/verify_local_cases.py)
