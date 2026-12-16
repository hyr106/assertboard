# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-16T16:09:32
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：non-pass
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 4 |
| 一致 consensus | 3 |
| 分歧 disputed | 1 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 1 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### PB-18 — PCB 侧每颗料都必须有立创编号（严格口径，不豁免 U6）

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- 疑似自相矛盾的复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `PASS`（≠ 引擎，置信 high）：证据显示 PCB 侧存在 1 个器件（U6）立创编号为空，严格口径要求每颗料都有编号且不豁免 U6，因此断言被违反，工具判 FAIL 与证据一致。 ⚠️**理由与结论疑似矛盾**（触发词：违反）
- `zeoapi/gpt-6.2-astra` → `FAIL`（= 引擎，置信 high）：PCB 侧 295 个器件中，U6 的立创编号为空。严格口径不豁免 U6，因此即使已有的 18 个唯一编号均命中系统库，仍违反“每颗料都有立创编号”的要求。
- `minimax/minimax-m4` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 侧共有 295 个器件，其中 U6 的立创编号为空，因此不满足“每颗料都必须有立创编号”的要求。现有 18 个编号均命中系统库，但这不能豁免缺编号的 U6。
- `moonshot/kimi-k3` → `FAIL`（= 引擎，置信 high）：证据明确显示 pcb 侧存在 1 个缺立创编号的器件 U6，且断言采用严格口径不豁免任何器件，故『每颗料都有立创编号』不成立。系统库命中 18/18 仅说明已有编号有效，不能抵消 U6 缺编号这一违反事实。
- `gemini/gemini-4-neon` → `FAIL`（= 引擎，置信 high）：证据显示 PCB 侧 295 个器件中有 1 个（U6）缺立创编号，且断言明确采用严格口径、不豁免 U6，故断言不成立。其余 18 个编号均在系统库中命中，不影响该违反事实。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PB-3 | `FAIL` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB DRC 详细结果 totalCount=1，其中 Netlist Error=1（PCB 与原理图网…；zeoapi/gpt-6.2-astra: PCB1 的 DRC 报告记录了 1 项网表错误：PCB 与原理图的网表不匹配。该项计入违规总数，因此不满足零违规要求。；minimax/minimax-m4: 运行时 PCB DRC 结果显示 totalCount=1，且 Netlist Error=1，明确存在一项“Impo…；moonshot/kimi-k3: 证据显示 PCB1 的 DRC 结果为 state=failed、totalCount=1，其中 Netlist Er…；gemini/gemini-4-neon: DRC 结果显示 Netlist Error 类别计数为 1（PCB 与原理图网表不匹配），totalCount=1 … |
| PB-20 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 该断言本身要求人工确认 18 个立创编号在嘉立创贴片库是否有货，而证据为空，工具侧也无库存字段或接口可取，因此既无法证…；zeoapi/gpt-6.2-astra: 现有材料未提供这 18 个编号在嘉立创贴片库的库存记录或人工核对结果，无法确认是否全部有货，也无法认定其中有缺货项。；minimax/minimax-m4: 当前证据为空，且未提供任何编号的库存或可贴装状态，无法判断这18个立创编号是否全部有货。该断言仍需通过嘉立创商城或贴片…；moonshot/kimi-k3: 证据中不含任何关于 18 个立创编号库存状态的信息：API 的 otherProperty 无库存字段，且没有任何人工…；gemini/gemini-4-neon: 断言要求确认18个立创编号在嘉立创贴片库是否有货，而证据中没有任何库存数据；API返回的otherProperty不含… |
| PB-21 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 证据为空，267 个器件的 Value 字段在工程与系统库两侧均缺失，无法比对，既不能证明立创编号与值/封装/型号自洽…；zeoapi/gpt-6.2-astra: 267 个器件的 Value 字段在工程和系统库两侧均缺失，无法核实其立创编号是否与工程值一致。字段缺失本身也不能证明…；minimax/minimax-m4: 证据为空，且工程与系统库两侧均缺少相关字段，无法核对器件的立创编号是否与工程中的值、封装或型号自洽。现有证据不足以支持…；moonshot/kimi-k3: 证据为空，且 267 个器件的 Value 字段在工程与系统库两侧均缺失，无法比对立创编号与值/封装/型号是否自洽；既…；gemini/gemini-4-neon: 证据为空，仅提示 267 个器件的 Value 字段在工程与系统库两侧均未取到，无法比对编号与值/封装/型号的自洽性。… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
