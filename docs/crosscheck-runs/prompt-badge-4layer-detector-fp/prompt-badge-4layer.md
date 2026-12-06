# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-06T13:34:30
复核员：deepseek/deepseek-flash、deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
复核范围：non-pass
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 3 |
| 一致 consensus | 2 |
| 分歧 disputed | 0 |
| 疑似自相矛盾 suspect | 1 |
| 含疑似自相矛盾复核的条目 | 1 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### PB-18 — PCB 侧每颗料都必须有立创编号（严格口径，不豁免 U6）

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`suspect`
- 疑似自相矛盾的复核员：deepseek/deepseek-flash
- `deepseek/deepseek-flash` → `FAIL`（= 引擎，置信 high）：证据显示 pcb 侧 295 个器件中有 1 个（U6）编号为空，严格口径下不豁免 U6，因此「每颗料都必须有立创编号」被违反。取证数据与违反项一致，足以支撑 FAIL 结论。 ⚠️**理由与结论疑似矛盾**（触发词：一致）
- `deepseek/deepseek-v4-pro` → `FAIL`（= 引擎，置信 high）：证据显示PCB侧缺编号1个，违规器件为U6，编号为空，直接违反了“每颗料都必须有立创编号”的严格口径。
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：证据明确显示 PCB 侧存在 1 个缺少立创编号的器件，且该器件为 U6；因此不满足每颗料都必须有立创编号的严格要求。
- `zeoapi/gpt-6.2-sol` → `FAIL`（= 引擎，置信 high）：PCB 侧的 U6 立创编号为空，且严格口径不豁免 U6，因此违反了每颗器件都必须有立创编号的要求。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PB-3 | `FAIL` | 4 个 | deepseek/deepseek-flash: 证据显示 PCB DRC 总违规数为 1，其中 Netlist Error 为 1（PCB 与原理图网表不匹配），其余…；deepseek/deepseek-v4-pro: 证据显示 PCB DRC totalCount=1，且 Netlist Error=1，存在 1 项违规，不满足 0 …；zeoapi/gpt-6.2-astra: 证据显示 PCB DRC 存在 1 个 Netlist Error，提示 PCB 与原理图网表不匹配，且违规总数不为 …；zeoapi/gpt-6.2-sol: DRC 详细结果显示 PCB1 的 totalCount 为 1，且 Netlist Error 分组记录了 1 项 … |
| PB-20 | `UNVERIFIABLE` | 4 个 | deepseek/deepseek-flash: 证据为空，且客户端 API 的 otherProperty 不含库存字段，因此没有任何证据能证明 18 个编号在嘉立创…；deepseek/deepseek-v4-pro: 证据为空，且工具说明无库存/可贴装字段、无取证接口，无法确认18个编号在嘉立创贴片库是否都有货。；zeoapi/gpt-6.2-astra: 未提供这18个立创编号在嘉立创贴片库的库存核对结果，且现有证据不包含库存或可贴装字段，因此无法确认断言成立或被违反。；zeoapi/gpt-6.2-sol: 未提供任何关于这18个立创编号当前库存或可贴装状态的证据，无法确认断言成立或被违反。 |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
