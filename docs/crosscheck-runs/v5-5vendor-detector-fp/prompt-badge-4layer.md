# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-16T16:01:58
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：non-pass
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 4 |
| 一致 consensus | 3 |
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
- 疑似自相矛盾的复核员：moonshot/kimi-k3
- `deepseek/deepseek-chat` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 侧存在 1 个器件（U6）立创编号为空，严格口径下不豁免 U6，因此“每颗料都有立创编号”的断言被违反。
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：PCB 侧 295 个器件中，U6 的立创编号为空。断言要求每个器件都有立创编号且不豁免 U6，因此即使已有的 18 个唯一编号均命中系统库，仍不满足要求。
- `minimax/minimax-m4` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 侧共 295 个器件，其中 U6 的立创编号为空，不满足“每颗料都必须有立创编号”的严格断言。系统库命中其余 18 个编号不影响 U6 缺失这一违规事实。
- `moonshot/kimi-k3` → `FAIL`（= 引擎，置信 high）：证据明确记录 PCB 侧 295 个器件中有 1 个（U6）立创编号为空，且违规条目具体指向 U6。断言采用严格口径（require_all，不豁免 U6），任何一颗缺编号即构成违反，故断言被违反成立。 ⚠️**理由与结论疑似矛盾**（触发词：成立）
- `gemini/gemini-4-neon` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 侧 295 个器件中有 1 个（U6）缺立创编号，严格口径 require_all=true 下即构成违反，断言不成立。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PB-3 | `FAIL` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB1 的 DRC 状态为 failed，totalCount=1，其中 Netlist Error=1（…；zeoapi/gpt-6.2-astra: PCB1 的 DRC 报告列出 1 项 Netlist Error：PCB 与原理图网表不匹配。该项计入违规总数，因此…；minimax/minimax-m4: 证据显示 PCB DRC 的 Netlist Error 为 1，且明确记录了 PCB 与原理图网表不匹配的错误，违规…；moonshot/kimi-k3: 断言要求严格口径下 DRC 报告为 0 错误，而证据显示本次 DRC 运行 state=failed、totalCou…；gemini/gemini-4-neon: 运行时 PCB DRC 详细结果显示 PCB1 的检查状态为 failed，totalCount=1，存在 1 项 N… |
| PB-20 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 证据为空，仅说明 CLI 侧无库存接口可取，未提供任何 18 个立创编号在嘉立创贴片库的库存核对结果，因此既不能确认有…；zeoapi/gpt-6.2-astra: 现有材料未提供这 18 个编号的贴片库库存数据或人工核对结果，无法确认是否全部有货，也不能认定其中有编号缺货。；minimax/minimax-m4: 证据为空，且现有证据明确说明客户端接口不包含库存或可贴装字段，未提供逐个核对这 18 个立创编号库存状态的结果。因此无…；moonshot/kimi-k3: 该断言要求确认 18 个立创编号在嘉立创贴片库均有货，但证据为空，且取证方说明客户端 API 不含库存字段、CLI 侧…；gemini/gemini-4-neon: 断言要求确认 18 个编号在嘉立创贴片库是否有货，但证据中未包含任何库存信息，取证接口也不含库存字段，无法据此得出有货… |
| PB-21 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 证据为空，仅有引擎说明称 267 个器件的 Value 字段在工程与系统库两侧均缺失、无法比对，未给出任何可支撑“立创…；zeoapi/gpt-6.2-astra: 267 个器件的 Value 字段在工程和系统库两侧均缺失，无法核对其立创编号是否与工程值相符。字段缺失本身不证明选型…；minimax/minimax-m4: 证据未提供具体器件字段比对结果，且有267个器件存在两侧字段缺失，无法据此证明立创编号与工程中的值、封装或型号一致或不…；moonshot/kimi-k3: 证据显示 267 个器件的 Value 字段在工程侧与系统库两侧均缺失，无法完成立创编号与值/封装/型号的一致性比对，…；gemini/gemini-4-neon: 证据显示 267 个器件的 Value 字段在工程与系统库两侧均缺失，无法比对立创编号与值/封装/型号的自洽性。无有效… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
