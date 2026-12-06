# 多模型交叉验证报告：breath-led

生成时间：2026-12-06T18:03:50
复核员：deepseek/deepseek-flash、deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
复核范围：ids
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 1 |
| 一致 consensus | 0 |
| 分歧 disputed | 1 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### B1-27 — 换值或换封装后必须重新选型：器件的立创编号必须与它实际使用的值、封装自洽（工程属性与该立创编号在系统库中的属性一致）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-v4-pro、zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol
- `deepseek/deepseek-flash` → `PASS`（= 引擎，置信 medium）：20 个器件全部完成运行时库核对，Supplier Footprint 与 Manufacturer Part 覆盖 20/20、Value 覆盖全部 14 个无源器件，合计 54 项字段比对差异为 0，每器件至少比中 2 个字段，未出现立创编号与实际值/封装不自洽的情况，证据支持断言成立。其余 6 个（二极管、连接…
- `deepseek/deepseek-v4-pro` → `UNVERIFIABLE`（≠ 引擎，置信 high）：证据显示已比中的封装、制造商料号及14个Value字段均无差异，但D1、J1、J2、U1、U2、U3共6个器件的Value未比中，无法确认这些器件的值与库中属性一致，证据不足以支撑对全部器件的自洽结论。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：运行时库比对显示差异为 0，但 Value 字段仅覆盖 14/20 个器件，D1、J1、J2、U1、U2、U3 未比中 Value。因断言要求实际使用值与立创编号全部自洽，现有证据不足以证明剩余器件满足该条件。
- `zeoapi/gpt-6.2-sol` → `UNVERIFIABLE`（≠ 引擎，置信 high）：证据显示 20 个器件的 Supplier Footprint 和 Manufacturer Part 均已核对且无差异，但 Value 仅覆盖 14/20 个器件，D1、J1、J2、U1、U2、U3 的实际值未完成比对。因此不足以确认全部器件的立创编号与实际使用值、封装均自洽。

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
