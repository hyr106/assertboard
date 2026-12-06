# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-06T18:11:28
复核员：deepseek/deepseek-flash、deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
复核范围：ids
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 4 |
| 一致 consensus | 4 |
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
| PB-9 | `PASS` | 4 个 | deepseek/deepseek-flash: 网表比对结果显示：仅原理图 0 个、仅 PCB 1 个、引脚级差异 0 条；仅 PCB 的 1 个器件属于豁免列表中的…；deepseek/deepseek-v4-pro: 引脚级差异为0条，仅PCB多出的1个器件已按U6豁免，符合断言的同源与豁免要求。；zeoapi/gpt-6.2-astra: 网表比对未发现仅在原理图中的器件，PCB 独有的唯一器件为获准豁免的 U6。排除 U6 后，两侧器件集合一致，引脚级网…；zeoapi/gpt-6.2-sol: 原理图无独有器件，PCB 唯一独有器件为断言明确豁免的 U6。豁免后器件集合一致，且引脚级网络差异为 0 条，满足断言。 |
| PB-11 | `PASS` | 4 个 | deepseek/deepseek-flash: 证据显示 256 颗 LED 均为 2 脚，行号 8 种、列号 32 种，(行,列) 组合共 256 个且重复 0 组…；deepseek/deepseek-v4-pro: 证据表明256颗LED每颗2脚，行号8种、列号32种，且(行,列)组合共256个、重复0组，正好覆盖8×32矩阵的全部…；zeoapi/gpt-6.2-astra: 256 颗 LED 各有两脚，共形成 256 个互不重复的行列组合。8 个行号与 32 个列号恰有 256 个可能交点…；zeoapi/gpt-6.2-sol: 证据显示共有256颗LED且每颗2脚，行网络覆盖8种、列网络覆盖32种，并形成256个无重复的行列组合。8×32正好为… |
| PB-14 | `PASS` | 4 个 | deepseek/deepseek-flash: 证据显示 pcbBom 数量合计为 295，pcb 侧网表器件数亦为 295，两者在容差 0 下一致，断言成立。；deepseek/deepseek-v4-pro: 证据显示PCB BOM数量合计为295，pcb侧网表器件数也为295，两者相等且容差为0，断言成立。；zeoapi/gpt-6.2-astra: 证据显示 PCB BOM 按分组计为19行，但数量合计为295，且 PCB 侧网表器件数也是295，满足数量合计相等的…；zeoapi/gpt-6.2-sol: 证据显示 PCB BOM 数量合计为295，且PCB侧网表器件数为295，满足数量合计相等且容差为0的断言。 |
| PB-21 | `PASS` | 4 个 | deepseek/deepseek-flash: 证据汇总显示 294 个器件全部可核对，Value、Supplier Footprint、Manufacturer P…；deepseek/deepseek-v4-pro: 294个器件全部可核对，Value、Supplier Footprint、Manufacturer Part 合计61…；zeoapi/gpt-6.2-astra: 294 个器件的封装和制造商型号均已与对应立创编号的库记录核对。27 个器件的 Value 也已核对，其余 267 个…；zeoapi/gpt-6.2-sol: 294 个器件均可核对，封装和型号字段全覆盖；Value 在 27 个适用器件上完成比对，其余 267 个器件在两侧均… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
