# 多模型交叉验证报告：breath-led

生成时间：2026-12-06T18:07:23
复核员：deepseek/deepseek-flash、deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
复核范围：ids
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 1 |
| 一致 consensus | 1 |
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
| B1-27 | `PASS` | 4 个 | deepseek/deepseek-flash: 运行时库核对覆盖 20 个可核对器件，共比对 54 个字段、差异 0 项；Supplier Footprint 与 M…；deepseek/deepseek-v4-pro: 证据显示20个器件均可核对，Value、Supplier Footprint、Manufacturer Part等字段…；zeoapi/gpt-6.2-astra: 20 个器件的工程属性均已按立创编号与系统库核对，封装和制造商料号全部一致。14 个有 Value 属性的器件取值全部…；zeoapi/gpt-6.2-sol: 20 个器件均已按立创编号与运行时库核对，封装和制造商料号全部匹配。有 Value 属性的 14 个器件取值均匹配，其… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
