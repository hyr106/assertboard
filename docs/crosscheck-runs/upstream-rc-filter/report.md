# 多模型交叉验证报告：upstream-rc-filter

生成时间：2026-12-09T10:02:57
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra
复核范围：non-pass
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 3 |
| 一致 consensus | 0 |
| 分歧 disputed | 2 |
| 疑似自相矛盾 suspect | 1 |
| 含疑似自相矛盾复核的条目 | 1 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **3** |

## 升级为人工复核（分歧或不完整）

### RC-2 — R1 为 10 kΩ

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：证据仅显示 lib_Device 的 otherProperty['Value'] 为空字符串，未给出 R1 的实际阻值，无法据此判定 R1 是否为 10kΩ；工具判 FAIL 缺乏直接证据支撑。
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：证据显示 R1 的 Value 属性为空字符串，而非“10k”，因此不满足“R1 为 10 kΩ”的断言。

### RC-3 — C1 为 100 nF

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：证据仅显示 lib_Device 的 Value 属性为空字符串，未给出 C1 在原理图中的实际容值，无法据此判定 C1 是否为 100nF，也无法确认断言被违反。
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：证据显示 C1 的 Value 字段为空，而非 100nF，且记录明确列出其期望值为 100nF，表明该断言未满足。

### RC-8 — PCB 客户端详细 DRC 无违反项

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`suspect`
- 疑似自相矛盾的复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra
- `deepseek/deepseek-chat` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 详细 DRC 存在 1 项 Netlist Error（原理图与 PCB 网表不匹配），totalCount=1，违反“无违反项”的断言，故断言不成立。 ⚠️**理由与结论疑似矛盾**（触发词：无违反）
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：PCB1 的详细 DRC 报告明确列出 1 项网表错误：PCB 网表与原理图网表不匹配。仅此一项就足以否定“无违反项”的断言。 ⚠️**理由与结论疑似矛盾**（触发词：无违反）

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
