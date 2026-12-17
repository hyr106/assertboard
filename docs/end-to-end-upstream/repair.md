# 修复提案与回归验证：upstream-rc-filter

> 本报告**不写回工程文件**。可机械执行的提案只应用到案例副本，用于回归验证。

## 一、修复提案

| 级别 | 条数 |
|---|---|
| 可机械执行（须人工确认后写回） | 2 |
| 需人工设计 | 1 |

### RC-2 — R1 为 10 kΩ

- 断言类型：`component_value`
- 级别：**可机械执行（须人工确认后写回）**
- 位号：R1
- 现状：R1 | 期望 '10k' / 实际 '' | 立创编号  / 型号 RES
- 提案：把 R1 的值由 '' 改为 '10k'（网表属性 Value）
- 理由：属性级单值替换：目标值由断言的意图依据给出，可机械执行
- 意图依据：prompt.txt 阻值
- **连带影响（必须同时处理）**：
  - 立创编号需重新选型（当前为空）
  - BOM 中该位号缺失，需先核对 BOM

### RC-3 — C1 为 100 nF

- 断言类型：`component_value`
- 级别：**可机械执行（须人工确认后写回）**
- 位号：C1
- 现状：C1 | 期望 '100nF' / 实际 '' | 立创编号  / 型号 CAP
- 提案：把 C1 的值由 '' 改为 '100nF'（网表属性 Value）
- 理由：属性级单值替换：目标值由断言的意图依据给出，可机械执行
- 意图依据：prompt.txt 容值
- **连带影响（必须同时处理）**：
  - 立创编号需重新选型（当前为空）
  - BOM 中该位号缺失，需先核对 BOM

### RC-8 — PCB 客户端详细 DRC 无违反项

- 断言类型：`pcb_drc_detailed_clean`
- 级别：**需人工设计**
- 现状：期望 'PCB DRC 各类别违规数之和为 0' / 实际 'Import Changes / Netlist Error：PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.' | 对象 (Schematic Netlist)；图层 []；位置 mil(0,0)；PCB PCB1
- 提案：需人工设计，引擎不给出具体改法
- 理由：该类断言的违反无法归因为单字段改动，必须由人重新设计
- 意图依据：prompt.txt 布线检查要求

## 二、回归验证

已应用提案：RC-2, RC-3

| 项 | 修复前 | 修复后 |
|---|---|---|
| 断言总数 | 8 | 8 |
| PASS | 5 | 3 |
| FAIL | 3 | 0 |
| UNVERIFIABLE | 0 | 5 |
| ERROR | 0 | 0 |

| 分类 | 断言 |
|---|---|
| 已修复（FAIL→PASS） | RC-2, RC-3 |
| 仍违反 | 无 |
| **修复后无法验证**（不得算已修复） | RC-8 |
| **新增违反** | 无 |
| 新增求值错误 | 无 |

判定变化明细：

| 断言 | 修复前 | 修复后 |
|---|---|---|
| RC-4 | PASS | UNVERIFIABLE |
| RC-5 | PASS | UNVERIFIABLE |
| RC-6 | PASS | UNVERIFIABLE |
| RC-7 | PASS | UNVERIFIABLE |
| RC-8 | FAIL | UNVERIFIABLE |

## 三、结论

**回归未通过**：出现新增违反 / 新增求值错误 / 修复后无法验证的项，说明只应用属性级提案会引入新的不一致，**不得单独写回**。

修复后无法验证（证据缺失或取证失败，**不算已修复**）：RC-8
