# 多模型交叉验证报告：prompt-badge-4layer

生成时间：2026-12-16T16:22:50
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：ids
提示词版本：crosscheck-prompt/2（指纹 b044f22469ca）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 17 |
| 一致 consensus | 16 |
| 分歧 disputed | 1 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### PB-16 — 关键器件必须在位且型号 / 立创编号 / 封装符合设计意图

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：证据仅给出「核对关键器件 12 个（命中 12 个）」的汇总计数，未列出各器件的位号、型号、立创编号与封装的实际比对结果，无法确认型号/编号/封装是否与设计意图一致，故不足以支撑断言成立。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：证据载明 12 个关键器件全部命中，但未说明“命中”是否要求各器件的型号、立创编号及指定的封装或频率均匹配。仅凭命中数量，无法确认断言中的全部要求均已满足。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：证据明确显示所列 12 个关键器件全部命中（12/12），且未报告任何型号、立创编号或封装不符项，足以支持断言成立。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：证据表明按参数清单核对的 12 个关键器件全部命中（12/12），覆盖了设计意图中的主控、两颗 HT16K33A、ME6211、LSM6DS3TR-C、USB-C、SWD 排针、12 MHz 晶振、保险丝与三个按键，且无违规项，支持断言成立。证据为汇总计数而非逐器件属性明细，故置信度为中等。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：断言参数共列出 12 个关键器件（U1–U5、J1–J2、Y1、F1、SW1–SW3），工具从 archived 工程数据中核对全部 12 个器件且全部命中（12/12），violations 为空。现有证据明确支持该断言成立。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PB-1 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示板外形为 3800 × 1950 mil，换算为 96.52 × 49.53 mm，与目标 96.5 × 49…；zeoapi/gpt-6.2-astra: 板信息文件记录的外形为 96.52 × 49.53 mm，宽、高与目标值的偏差分别为 0.02 mm 和 0.03 m…；minimax/minimax-m4: 证据给出的板子尺寸为96.52 mm × 49.53 mm，与要求值96.5 mm × 49.5 mm的偏差均为0.0…；moonshot/kimi-k3: 实测外形 3800×1950 mil，即 96.52×49.53 mm，与目标 96.5×49.5 mm 的偏差分别为…；gemini/gemini-4-neon: 板信息文件显示板子实际外形为 3800mil × 1950mil（即 96.52mm × 49.53mm），与目标尺寸… |
| PB-2 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB1 铜层数为 4，铜层序列为 TOP/SIGNAL/SIGNAL/BOTTOM，与断言要求的铜层数=4…；zeoapi/gpt-6.2-astra: 运行时叠层明确记录 PCB1 的铜层数为 4，且铜层序列列出四层，满足 PB-2 的要求。内层网络归属不在本断言范围内。；minimax/minimax-m4: 运行时证据明确显示 PCB1 的铜层数为 4，铜层序列包含 TOP、两个 SIGNAL 层和 BOTTOM，满足断言要…；moonshot/kimi-k3: 证据显示运行时叠层铜层数=4，层序为 TOP/SIGNAL/SIGNAL/BOTTOM，与断言要求的 4 层铜完全一致…；gemini/gemini-4-neon: 证据明确显示 PCB1 的运行时叠层铜层数为 4（铜层序列为 ['TOP', 'SIGNAL', 'SIGNAL', … |
| PB-4 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB DRC 各分组中除 Netlist Error=1 外其余分组计数均为 0，而 Netlist Er…；zeoapi/gpt-6.2-astra: PCB DRC 共报告 1 项错误，位于参数明确豁免的 Netlist Error 组；其余各组计数均为 0，符合断言…；minimax/minimax-m4: 证据显示，除已明确豁免的 Netlist Error=1 外，其余 PCB DRC 分组计数均为 0，符合 max_c…；moonshot/kimi-k3: 证据显示 PCB DRC 八个分组中除 Netlist Error=1 外其余七组均为 0，而 Netlist Err…；gemini/gemini-4-neon: 证据显示 PCB1 的 DRC 总错误数为 1，且该唯一错误位于参数 ignore_groups 明确豁免的 Netl… |
| PB-5 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示运行时 ERC 的 error 与 fatalError 均为 0，仅存在 2 条 warning，且断言口径…；zeoapi/gpt-6.2-astra: ERC 记录显示 error 和 fatalError 均为 0。两项 warning 已列入证据，且断言明确设置 f…；minimax/minimax-m4: 证据显示运行时 ERC 的 error 为 0、fatalError 为 0，满足「不得有 error / fatal…；moonshot/kimi-k3: 断言口径为「无 error / fatalError」且 fail_on_warning=false，证据显示 err…；gemini/gemini-4-neon: 证据显示原理图运行时 ERC 检查结果为 error 0、fatalError 0，满足断言不得有 error / f… |
| PB-6 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示对 294 个器件逐一取得有效包围盒并完成重叠检查，疑似重叠 0 对且无未检查器件，支持「原理图器件无重叠」这…；zeoapi/gpt-6.2-astra: 全部 294 个器件均取得有效画布包围盒，无未检查器件；按该判据检出的疑似重叠为 0 对，证据支持断言成立。；minimax/minimax-m4: 证据显示已检查全部294个器件，疑似重叠为0对，且所有器件均取得有效包围盒，足以支持原理图器件不存在重叠。；moonshot/kimi-k3: 证据显示 294 个器件全部取得有效包围盒且经两两检查后疑似重叠为 0 对，与断言采用的画布包围盒判据一致，支持“无重…；gemini/gemini-4-neon: 运行时器件重叠检查已覆盖全部294个器件，且所有器件均取得了有效画布包围盒（uncheckedComponents 为… |
| PB-7 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示原理图网表器件数为 294 个，与断言要求的 294 个器件一致，且无违规项。；zeoapi/gpt-6.2-astra: 证据记录的原理图网表器件数为 294 个，与断言要求完全一致。；minimax/minimax-m4: 证据明确显示原理图网表中的器件数量为 294 个，与断言要求的 294 个完全一致。；moonshot/kimi-k3: 证据显示原理图网表器件数为 294 个，与断言要求的 294 个完全一致，无违规记录。；gemini/gemini-4-neon: 证据显示原理图网表中的器件数量为 294 个，与断言要求原理图网表必须包含 294 个器件完全一致，且无违反记录。 |
| PB-8 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB 网表器件数为 295，与断言要求的 295 个器件一致，且无违规项，支持断言成立。；zeoapi/gpt-6.2-astra: 断言检查的是 PCB 网表的器件总数；网表记录为 295 个，与要求的 295 个一致。；minimax/minimax-m4: 证据明确显示 PCB 网表器件数量为 295 个，与断言要求的 295 个器件一致。；moonshot/kimi-k3: 证据明确给出 PCB 网表器件数为 295，与断言要求的数量（294 + 仅置于 PCB 的 U6）一致，直接支持断言…；gemini/gemini-4-neon: 证据显示 PCB 网表的器件数量为 295 个，与断言要求的数量参数（pcb 侧 295 个器件）完全一致，且无违规记… |
| PB-9 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示仅 PCB 器件 1 个且已按参数豁免 U6，仅原理图器件 0 个，引脚级网络差异 0 条，满足器件集合一致与…；zeoapi/gpt-6.2-astra: 原理图侧无独有器件，PCB 侧唯一的独有器件 U6 属于明确豁免项。排除 U6 后，两侧器件集合一致，引脚级网络差异为…；minimax/minimax-m4: 证据显示唯一仅存在于 PCB 的器件为已豁免的 U6，豁免后器件集合一致，且引脚级网络差异为 0 条，符合断言要求。；moonshot/kimi-k3: 证据显示仅原理图侧差异为 0，仅 PCB 侧差异 1 个且即为已豁免的 U6，引脚级网络差异 0 条，满足断言中 ma…；gemini/gemini-4-neon: 证据显示原理图与PCB网表比对结果为仅原理图0个、仅PCB1个（已豁免U6）、引脚级差异0条且无违规项。除允许仅放置于… |
| PB-10 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示四层覆铜网络分别为 L1=GND、In1=GND、In2=5V、L4=GND，与断言要求的期望值逐层一致，无违…；zeoapi/gpt-6.2-astra: 证据列出的四块覆铜分别为 L1=GND、In1=GND、In2=5V、L4=GND，逐层与断言要求一致。；minimax/minimax-m4: 证据明确给出四块覆铜的网络归属：L1=GND、In1=GND、In2=5V、L4=GND，与断言中的四项要求逐项一致。；moonshot/kimi-k3: 证据列出 4 块覆铜，L1=GND、In1=GND、In2=5V、L4=GND，与断言期望的四层网络分配逐条一致，无遗…；gemini/gemini-4-neon: 证据显示共有 4 块覆铜，分别位于 L1(GND)、In1(GND)、In2(5V) 和 L4(GND)，与断言要求的… |
| PB-11 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 256 颗 LED 每颗 2 脚，行号 8 种、列号 32 种，(行,列) 组合共 256 个且重复 0 组…；zeoapi/gpt-6.2-astra: 256 颗双脚 LED 对应 256 个互不重复的（行,列）组合，说明每颗 LED 均接入一行一列。8 行与 32 列…；minimax/minimax-m4: 证据显示共 256 颗 LED，覆盖 8 种行号与 32 种列号，形成全部 256 个且无重复的行列组合，满足 8×3…；moonshot/kimi-k3: 证据显示 256 颗 LED 各 2 脚，行号 8 种、列号 32 种，(行,列) 组合共 256 个且重复 0 组；…；gemini/gemini-4-neon: 证据显示共有 256 颗 2 脚 LED，覆盖 8 种行号与 32 种列号，形成 256 个 (行,列) 组合且重复为… |
| PB-12 | `PASS` | 5 个 | deepseek/deepseek-chat: 板信息文件实测网络总计 74、未布线 0，与断言要求的 74 个网络全部完成布线（未布线 0）一致，证据直接支撑断言成…；zeoapi/gpt-6.2-astra: 板信息文件记录网络总数为 74，未布线数为 0，两项均符合断言要求。；minimax/minimax-m4: 证据明确显示网络总数为 74 且未布线数量为 0，满足“74 个网络必须全部完成布线（未布线 0）”的断言。；moonshot/kimi-k3: 板信息文件实测网络总数 74 与断言期望值一致，未布线数为 0，满足 max_unrouted=0 的要求，证据直接支…；gemini/gemini-4-neon: 证据显示板信息文件中网络总计为 74，未布线数量为 0，且无违规记录，直接满足断言要求的所有 74 个网络全部完成布线… |
| PB-13 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示六类必需导出文件（gerber、pcbBom、schBom、pnp、schNetlist、pcbNetlist…；zeoapi/gpt-6.2-astra: 导出记录列出了 Gerber、PCB 与原理图 BOM、坐标文件以及两侧网表，六项齐全。最小的文件为原理图 BOM（6…；minimax/minimax-m4: 证据列出了 Gerber、PCB BOM、原理图 BOM、坐标文件及两侧网表，且每项文件大小均大于 1 字节，支持所有…；moonshot/kimi-k3: 证据逐项列出了全部六类必需文件（gerber、pcbBom、schBom、pnp、schNetlist、pcbNetl…；gemini/gemini-4-neon: 证据显示断言要求的全部 6 类文件（gerber、pcbBom、schBom、pnp、schNetlist、pcbNe… |
| PB-14 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 pcbBom 分组数量合计为 295，与 pcb 侧网表器件数 295 完全一致，容差为 0 也满足，断言成…；zeoapi/gpt-6.2-astra: PCB BOM 的 19 个分组数量合计为 295，与 PCB 侧网表的 295 个器件相等，差值为 0，满足零容差要…；minimax/minimax-m4: 证据显示 pcbBom 的数量合计为 295，与 pcb 侧网表器件数 295 相等，满足数量必须相等且容差为 0 的…；moonshot/kimi-k3: 证据显示 pcbBom 按物料分组为 19 行，数量合计为 295，与 pcb 侧网表器件数 295 完全一致，满足容…；gemini/gemini-4-neon: 证据显示 pcbBom 按物料分组共 19 行、数量合计为 295，与 pcb 侧网表器件数 295 个完全相等，满足… |
| PB-15 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 schBom 分组数量合计为 294，与原理图网表器件数 294 一致，容差为 0 时满足断言要求。；zeoapi/gpt-6.2-astra: schBom 的 18 个分组数量合计为 294，与原理图网表的 294 个器件完全相等，满足零容差要求。；minimax/minimax-m4: 证据显示原理图 BOM 的 18 行分组数量合计为 294，且原理图侧网表器件数同样为 294，二者在零容差下相等，支…；moonshot/kimi-k3: 证据明确给出 schBom 数量合计为 294，且原理图网表器件数为 294，两者在容差 0 下精确相等，直接支持断言…；gemini/gemini-4-neon: 证据显示 schBom 数量合计为 294，schematic 侧网表器件数为 294，两者完全相等且差值为 0，符合… |
| PB-17 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示原理图侧 294 个器件均无缺编号（缺编号 0 个），且 18 个唯一立创编号在系统库中命中 18/18，满足…；zeoapi/gpt-6.2-astra: 原理图侧 294 个器件均有立创编号，所用的 18 个唯一编号全部在系统库中命中，满足断言的两项要求。；minimax/minimax-m4: 证据显示原理图侧294个器件均有立创编号，缺编号为0个；涉及的唯一18个编号也全部在系统库命中并可查到属性，支持该断言…；moonshot/kimi-k3: 证据显示 schematic 侧 294 个器件缺编号 0 个，满足「每颗料都有立创编号」；18 个唯一编号在系统库中…；gemini/gemini-4-neon: 证据显示原理图侧 294 个器件缺少立创编号的数量为 0，且 18 个唯一编号全部在系统库中命中，满足要求。 |
| PB-19 | `PASS` | 5 个 | deepseek/deepseek-chat: 证据显示 PCB 侧 295 个器件中缺立创编号为 0（U6 已按豁免口径排除），18 个唯一编号在系统库中命中 18…；zeoapi/gpt-6.2-astra: 豁免 U6 后，PCB 侧缺少立创编号的器件数为 0，且所用的 18 个唯一立创编号全部命中系统库。；minimax/minimax-m4: 证据显示 PCB 侧除已豁免的 U6 外缺编号数为 0，且全部 18 个唯一立创编号均在指定系统库中命中，满足断言要求。；moonshot/kimi-k3: 证据直接覆盖断言的两个条件：PCB 侧 295 个器件在豁免参数指定的 U6 后缺编号为 0，满足"每颗料都有立创编号…；gemini/gemini-4-neon: 证据显示 PCB 侧 295 个器件在豁免 U6 后缺编号数量为 0，满足除 U6 外每颗料均具备立创编号的要求；同时… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
