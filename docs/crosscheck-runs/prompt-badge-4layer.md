# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-06T13:43:01
复核员：deepseek/deepseek-flash、deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
复核范围：non-pass
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 3 |
| 一致 consensus | 3 |
| 分歧 disputed | 0 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **0** |

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PB-3 | `FAIL` | 4 个 | deepseek/deepseek-flash: 证据显示 PCB1 的 DRC 运行结果为 state=failed、totalCount=1，其中 Netlist …；deepseek/deepseek-v4-pro: 证据显示PCB DRC存在1个Netlist Error（PCB与原理图网表不匹配），总违规数为1，不符合“0违规”的…；zeoapi/gpt-6.2-astra: 证据显示 PCB DRC 存在 1 个 Netlist Error，且报告状态为 failed；这违反了严格要求各类别…；zeoapi/gpt-6.2-sol: 证据显示 PCB DRC 存在 1 项 Netlist Error，且 PCB 与原理图网络表不匹配。严格要求各类别违… |
| PB-18 | `FAIL` | 4 个 | deepseek/deepseek-flash: 证据显示 pcb 侧存在 1 颗器件（U6）立创编号为空，违反「每颗料都必须有立创编号（不豁免 U6）」的严格口径，断…；deepseek/deepseek-v4-pro: 证据明确显示PCB侧存在1个缺立创编号的器件（U6，编号为空），不满足“每颗料都必须有立创编号”的严格口径，断言被违反。；zeoapi/gpt-6.2-astra: PCB 侧 295 个器件中，U6 的立创编号为空。严格口径不豁免 U6，因此即使其余器件使用的 18 个唯一编号均命…；zeoapi/gpt-6.2-sol: PCB 侧器件 U6 的立创编号为空，且严格口径不豁免 U6。已有的 18 个唯一编号虽全部命中系统库，但仍未满足每颗… |
| PB-20 | `UNVERIFIABLE` | 4 个 | deepseek/deepseek-flash: 证据为空，没有提供任何关于这 18 个立创编号库存状态的取证结果；断言称需人工确认，而当前既无证据支持其成立，也无证据…；deepseek/deepseek-v4-pro: 证据为空，且工具说明接口无库存字段，无法核实18个编号是否都有货，故无法得出确定结论。；zeoapi/gpt-6.2-astra: 未提供这18个立创编号逐一核对库存的结果，也没有库存字段或其他库存证据，无法判断是否全部有货。现有证据仅说明需要人工确…；zeoapi/gpt-6.2-sol: 现有取证结果不含库存字段，且未提供这 18 个编号在嘉立创贴片库的人工核对记录，无法确认是否全部有货。 |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
