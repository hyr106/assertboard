# 盲审扩面候选断言（已完成阶段 4 并入的候选档案）

> 校验命令：`python tools/check_crosscheck_expansion.py --check`（校验归档与当前「已并入」状态一致）
> 数据文件：[`candidates.json`](candidates.json)（保留原始字节不改） · 离线预演归档：[`verification.json`](verification.json)（`coverage_status="merged"`）

## 当前状态（2026-12-27 阶段 4 已执行并入）

这 75 条候选已在 2026-12-27 完成真实盲审并经 `tools/merge_expansion_candidates.py` 正式并入 14 个案例的
`assertions.json`（不是只存在暂存区）。合并后：

- 覆盖矩阵 `covered` 达 **144/144**，`partial=0`、`missing=0`、`no_local_case=0`；
- `candidates.json` 作为已并入候选的原始档案保留，`validate_candidates` 对已并入条目要求**与案例内定义逐字段完全一致且对应 kind 已 `covered`**；若未来追加新候选（ID 不在案例内），仍严格要求其 kind 属于当时 `no_local_case` 缺口；
- `--stage-dir` 对已在案例中的候选做幂等去重（不重复追加），暂存输出的 `candidate_ids` 仍完整列出 75 条候选供复核引用。

### 真实盲审与法定人数口径（诚实留痕）

- 预检归档：[`docs/crosscheck-runs/preflight-2026-12-27.json`](../crosscheck-runs/preflight-2026-12-27.json)（`reviewer-probe/1`，5 家全部 `ok=true`）。
- 5 厂商盲审记录目录：[`docs/crosscheck-runs/expansion-2026-12-27/`](../crosscheck-runs/expansion-2026-12-27/)（14 份 `*.record.json`，全部 `mode=live`、`blind=true`）。
- 有效调用 `ok_calls=351/375`：`deepseek/deepseek-chat`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon` 四家各 **75/75** 成功；`zeoapi/gpt-6.2-astra` 完成 **51/75** 后账户预扣余额不足（HTTP 403 `insufficient_user_quota` 原文完整保存在失败槽位中，未删改）。
- 因此并入使用显式法定人数 `--min-reviewers 4`（默认不带该参数时审计器与合并器仍要求全员 5/5 成功）：75 条候选每条均有 4 家独立厂商有效结论（满足覆盖矩阵 ≥3 家 `covered` 定义），审计报告保留 `all_complete=False`（严格 5/5 口径）与 24 个未计入槽位明细。

## 历史暂存批次（75 条候选 / 14 个案例 / 65 个原缺口 kind）

| 案例 | 并入前基础断言 | 并入候选后 | 候选数 | 原 `no_local_case` kind |
|---|---:|---:|---:|---|
| `i2c-pullup-min` | 35 | 42 | 7 | `i2c_pullup_bus_integrity`、`pull_resistor_present`、`decoupling_cap_present`、`component_value_range`、`component_mpn_allowlist` |
| `ldo-3v3-min` | 54 | 66 | 12 | `ldo_buck_in_out_caps`、`decoupling_cap_present`、`component_value_range`、`component_mpn_allowlist`、`component_mpn_pcb_footprint_pair`、`polarized_component_orientation`、`net_no_short_between_rails`、`net_forbidden_members` |
| `breath-led` | 53 | 59 | 6 | `usb_cc_and_vbus_protection`、`net_single_pin_orphan_check`、`pcb_drc_gate`、`pcb_drc_groups`、`lcsc_coverage`、`runtime_lcsc_reselection` |
| `dfm-prod-min` | 54 | 70 | 16 | `bom_dnp_and_value_sanity`、`pcb_acid_trap_acute_angle`、`pcb_component_courtyard_clearance`、`pcb_component_height_zone`、`pcb_component_rotation_alignment`、`pcb_format_crosscheck`、`pcb_layer_copper_usage_balance`、`pcb_pad_distance`、`pcb_pad_to_pad_clearance`、`pcb_pour_net`、`pcb_silkscreen_over_pad`、`pcb_slot_and_board_cutout_clearance`、`pcb_solder_mask_bridge_check`、`pcb_tombstone_pad_symmetry`、`pcb_trace_current_capacity`、`pcb_via_to_via_clearance` |
| `schematic-blocks-min` | 1 | 19 | 18 | `audio_rf_ac_coupling_cap`、`battery_charger_safety_network`、`buck_boost_inductor_and_diode`、`can_rs485_termination_present`、`crystal_load_network`、`current_sense_kelvin_and_shunt`、`debug_swd_jtag_header_present`、`esd_tvs_protection_present`、`ethernet_usb_differential_termination`、`mosfet_gate_drive_network`、`opamp_feedback_stability`、`pin_voltage_window`、`power_sequencing_enable_pull`、`reset_rc_and_boot_strap`、`sd_emmc_bus_pullups`、`spi_bus_integrity`、`uart_tx_rx_crossover`、`voltage_divider_ratio` |
| `six-layer-hs` | 24 | 26 | 2 | `pcb_stub_trace_max_length`、`pcb_via_in_pad_check` |
| `mounting-holes-m3` | 2 | 3 | 1 | `pcb_mounting_hole_clearance` |
| `upstream-rc-filter` | 8 | 15 | 7 | `bom_quantity_matches_components`、`key_part_present`、`manufacture_files_nonempty`、`pcb_stackup_thickness`、`runtime_component_count`、`sch_erc_clean` |
| `smt-fiducial-min` | 1 | 2 | 1 | `pcb_fiducial_markers_present` |
| `crystal-guard-min` | 1 | 2 | 1 | `pcb_antenna_and_crystal_guard` |
| `qfn-fanout-min` | 1 | 2 | 1 | `pcb_bga_escape_via_pitch` |
| `hv-creepage-min` | 1 | 2 | 1 | `pcb_creepage_hv_clearance` |
| `diff-pair-min` | 1 | 2 | 1 | `pcb_diff_pair_skew` |
| `led-matrix-min` | 1 | 2 | 1 | `led_matrix_connectivity` |

去重后共 65 个原覆盖矩阵中的 `no_local_case` 缺口（现已全部转为 `covered`），
75 条候选全部离线判定为 `PASS` 且 PASS 证据均含量化数字（`all_evidence_substantive=true`），并入前后既有断言逐条判定一致。

## 逐条来源

- `i2c-pullup-min`：`intent.md §2` 明确要求 SDA/SCL 各经 4.7kΩ 上拉至 VCC、VCC-GND 跨接 100nF；
  `§1` 明确 U1 型号为 `24C02CT-I/SN`。
- `ldo-3v3-min`：`intent.md §2` 明确输入/输出各配一只 10µF 电容、R1=1kΩ、LED 指示、
  VIN 与 3V3 隔离不得经无源器件短接；`selection.md §1/§2/§4` 提供 U1/D1 型号与
  U1 的 SOT-223 封装 UUID。
- `breath-led`：`intent.md「供电与充电」`明确 Type-C 的 CC1/CC2 各经 5.1kΩ 下拉到 GND；
  `intent.md「已知且可接受的悬空引脚」`明确除所列引脚外不应有悬空引脚，因此禁止单引脚孤立命名网络；
  `intent.md` 旁注的「ERC 0 error、DRC 0 项错误」给出 `pcb_drc_gate` 与 `pcb_drc_groups`（不豁免任何分组）依据；
  `intent.md「设计约束」`要求全部器件有立创编号、换值/换封装后重新选型自洽，给出 `lcsc_coverage` 与
  `runtime_lcsc_reselection`（按运行时属性表与系统库比对 `Supplier Footprint`、`Manufacturer Part`）。
- `dfm-prod-min`：`intent.md §6「BOM / CPL」「位号」「属性」`要求非 DNP 行有效、位号唯一、
  Value/MPN 至少一项有效；`§6「间距」`要求孔-孔 >= 0.90 mm；`§7 通用 DFM 工艺验收基线`声明
  丝印不压焊盘、旋转角、Courtyard 0.10 mm、立碑线宽比、酸陷阱、阻焊桥 0.15 mm、焊盘净距 0.10 mm、
  外层铜长均衡 3.0×、VCC 0.1 A 载流与 C1→U1.8 中心距 <=10 mm。
- `dfm-prod-min`：`intent.md §8「结构限高验收口径」`定义 TOP 主区域 `x=8–30 mm`、`y=0–20 mm`
  限高 <=2.0 mm，并给出 C1/R1/R2=0.55 mm、U1=1.75 mm、J1=7.00 mm 的器件高度表；
  `§9「板内开槽铣槽净空验收口径」`定义右上铣槽区 `x=22–25 mm`、`y=15–17 mm`，周边铜边净距 >=1.0 mm；
  `§10「解析器结构性计数验收口径」`要求本解析器三项结构计数与官方 `format validate` 一致，
  给出 `X-DFM-16`（`pcb_format_crosscheck`；PCB sha256 一致的归档官方结果优先使用，无归档时才现场调用 CLI）；
  `§1「设计要点」`要求 GND 只靠底层铺铜连通、不走线，给出 `X-DFM-15`（`pcb_pour_net`，Bottom Layer 覆铜为 GND）。
- `six-layer-hs`：`intent.md §4 高速残桩工艺基线`要求 `HS_P/HS_N` 悬空分叉残桩 <=0.50 mm；
  `§4 工艺与间距`要求贴片焊盘禁止盘中孔（Via-in-Pad）。
- `mounting-holes-m3`：`intent.md「螺帽净空检查口径」`要求 H1/H2 半径 2.5 mm 净空区内无非 GND
  铜皮/其他器件，且距板边 >=3.0 mm。
- `upstream-rc-filter`：`intent.md「交付与生产验收」`要求 3 个器件、ERC 无 error/fatalError、
  叠层总厚 1.5–1.7 mm、BOM 数量合计等于网表器件数、gerber/pcbBom/pnp 非空、J1/R1/C1 关键器件在位。
- `smt-fiducial-min`：`intent.md「SMT 定位 Mark 点」`要求 3 颗 `FID1/FID2/FID3` 圆形表贴 Mark 点，
  任意两颗间距 >=10.0 mm、距板边 >=3.0 mm 且不得共线。
- `crystal-guard-min`：`intent.md「晶振净空要求」`要求 `Y1` 焊盘外包络外扩 0.5 mm 的净空区内
  不得有非 GND 走线穿越。
- `qfn-fanout-min`：`intent.md「QFN 扇出过孔要求」`要求 `U2` 扇出区域过孔中心距 >=1.0 mm、
  钻孔 <=0.40 mm、外径 <=0.80 mm。
- `hv-creepage-min`：`intent.md「高压安规净距要求」`要求高压网络 `HV_DC` 与其余低压网络
  铜图元最小铜边净距 >=2.0 mm（0603 两焊盘几何占位，实测最小 7.3118 mm）。
- `diff-pair-min`：`intent.md「等长要求」`要求差分对 `DIFF_SDA_SCL` 正线 J1:2→U1:5 与负线
  J1:3→U1:6 的最短导线长度差 <=4.0 mm（实测约 3.566 mm），给出 `X-DIFF-1`（`pcb_diff_pair_skew`）。
- `led-matrix-min`：`intent.md「LED 矩阵连通要求」`要求 256 颗 LED 组成 8×32 矩阵，每颗两脚分别接行网络
  `ROW0–ROW7` 与列网络 `COL0–COL31`，且 256 个 (行,列) 交点无缺无重；`assertions.json` 以 40×30 mm
  板框作基础断言，给出 `X-LED-1`（`led_matrix_connectivity`，运行时明细 256/256 通过）。
- `schematic-blocks-min`：纯网表覆盖夹具（57 器件），`intent.md` 六个模块逐条声明电路要求：
  电源与充电（充电管理/DC-DC/使能上拉）、分压与引脚电压、复位/启动/晶振、调试/UART/ESD/USB 匹配、
  CAN/音频/检流/运放反馈、MOSFET 驱动/SPI/SD 上拉。该案例不包含 PCB、BOM/CPL/Gerber 或运行时
  取证，仅用于把 18 个原理图 `no_local_case` kind 变为可本地复现、可盲审、可后续缺陷注入的候选。

## 后续步骤（阶段 4）

> 执行细节、5 厂商预算表与 `--max-calls` / `--resume` 命令模板见
> [`docs/api-verification-plan.md`](../api-verification-plan.md)。可先离线运行
> `python tools/check_crosscheck_expansion.py --stage-dir .verify/crosscheck-stage`
> 生成 14 个案例的合并断言集与调用预算 `manifest.json`（不修改 `cases/`、不调用 API）。
> 盲审完成后用 `python tools/check_expansion_records.py --manifest .verify/crosscheck-stage/manifest.json --records-dir docs/crosscheck-runs/expansion-2027-02-01 --preflight docs/crosscheck-runs/preflight-2027-02-01.json`
> 校验（`--preflight` 可选）：预检 5 家全部 ready，记录 `mode=live`、`blind=true`、提示词版本、
> 盲审摘要指纹、`assertions_sha256` 与 manifest 一致、逐条候选规格指纹一致、全部候选 × 5 家均有合法 `ok=true` 结论。

1. 5 厂商盲审这些新增断言并写入 `docs/crosscheck-runs/expansion-2027-02-01/` 的 `<case>.record.json`（`blind=true`），用 `check_expansion_records.py` 校验记录与预检全部通过；
2. 用 `python tools/merge_expansion_candidates.py --manifest .verify/crosscheck-stage/manifest.json --records-dir docs/crosscheck-runs/expansion-2027-02-01 --preflight docs/crosscheck-runs/preflight-2027-02-01.json`（可先加 `--dry-run`）把候选并入对应 `cases/<case>/assertions.json`——该工具重跑同一套门禁，不通过即拒绝写入且重复执行幂等；并入后同步 `assertions.sha256` / 基线 / 文档数字；
3. 覆盖矩阵重建后，确认这 65 个 kind 变为 `covered`，再把本批候选从暂存区移出。