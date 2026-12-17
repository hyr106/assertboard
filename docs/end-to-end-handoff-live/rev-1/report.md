# 验收报告：upstream-rc-filter

生成时间：2026-12-17T10:59:48

## 汇总

| 项 | 数量 |
|---|---|
| 断言总数 | 8 |
| 通过 PASS | 5 |
| 违反 FAIL | 3 |
| 需人工确认 UNVERIFIABLE | 0 |

## 投板结论

**不可投板（NO_GO）** — 3 项阻断/重大问题未通过或关键项无法验证

- 阻断项：RC-2, RC-3, RC-8
- 可判定率：8/8（100.0%）

## 违反项（需修复）

### RC-2 — R1 为 10 kΩ

- 断言类型：`component_value`
- 取证来源：lib_Device otherProperty['Value'] = ''
- **违反**：R1 | 图页 P1(300,160) | PCB(10.7102,8.636)mm | 期望 '10k' / 实际 '' | 立创编号  / 型号 RES

### RC-3 — C1 为 100 nF

- 断言类型：`component_value`
- 取证来源：lib_Device otherProperty['Value'] = ''
- **违反**：C1 | 图页 P1(440,160) | PCB(14.3368,8.636)mm | 期望 '100nF' / 实际 '' | 立创编号  / 型号 CAP

### RC-8 — PCB 客户端详细 DRC 无违反项

- 断言类型：`pcb_drc_detailed_clean`
- 取证来源：运行时 PCB DRC 详细结果：PCB PCB1 state=failed totalCount=1 failedItems=0；分组 Clearance Error=0、Clearance Error in the same footprint=0、Physical Error=0、Differential Pair Error=0、Connection Error=0、Netlist Error=1、Panel Interference=0、Creepage Error=0；来源 fresh（CLI 4.1.128）
- **违反**：期望 'PCB DRC 各类别违规数之和为 0' / 实际 'Import Changes / Netlist Error：PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.' | 对象 (Schematic Netlist)；图层 []；位置 mil(0,0)；PCB PCB1

## 通过项

| ID | 断言 | 取证 |
|---|---|---|
| RC-1 | 接口、串联电阻及旁路电容遵循 RC 拓扑 | sch_Netlist.getNetlist('JLCEDA')，核对 7/7 个引脚 |
| RC-4 | 板框约为 25 × 20 mm | 板信息文件：984mil x 787mil = 24.994mm x 19.99mm；来源 fresh（CLI 4.1.128） |
| RC-5 | 铜层数为 2 | 运行时叠层：PCB PCB1 铜层数=2，铜层序列=['TOP', 'BOTTOM']，总厚 62.994 mil；来源 fresh（CLI 4.1.128） |
| RC-6 | 图页与 PCB 网表器件及引脚网络一致 | 原理图↔PCB 网表差异：仅原理图 0 个、仅 PCB 0 个、引脚级差异 0 条；来源 fresh（CLI 4.1.128） |
| RC-7 | 3 个网络全部布通 | 板信息文件：网络总计 3，未布线 0；来源 fresh（CLI 4.1.128） |
