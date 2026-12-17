# 多模型交叉验证报告：upstream-rc-filter

生成时间：2026-12-17T15:53:48
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 428e659cdb46b101）
提示词版本：crosscheck-blind-prompt/2（指纹 d1803f6e809d）
重试策略：失败或响应不合法的单个复核员最多重试 2 次（间隔 3 秒）；`real_model_calls` 统计真实调用尝试次数
矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 15 |
| 复核条数 | 5 |
| 一致 consensus | 3 |
| 分歧 disputed | 2 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **2** |

## 升级为人工复核（分歧或不完整）

### RC-6 — 图页与 PCB 网表器件及引脚网络一致

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 unknown）：网表与 PCB 焊盘网络逐引脚一致：C1.1=OUT、C1.2=GND，J1.1=IN、J1.2=OUT、J1.3=GND，R1.1=IN、R1.2=OUT，器件均为 C1/J1/R1 三个且无悬空引脚，引脚网络差异为 0，满足 max_pin_diffs=0。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：导出网表与 PCB 均列有 C1、J1、R1，且 7 个引脚在 IN、OUT、GND 上的归属逐一相同。但摘要明确未提供原理图图页，无法独立核对图页上的器件及引脚网络，因而不能确认图页与 PCB 之间的引脚差异数为 0。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要给出网表与 PCB 焊盘网络一致：C1.1/C1.2=OUT/GND，J1.1/J1.2/J1.3=IN/OUT/GND，R1.1/R1.2=IN/OUT，且 PCB 器件同为 C1、J1、R1。但摘要明确未提供原理图图页与图页坐标，无法直接核验图页器件及引脚网络是否与 PCB 完全一致。

### RC-8 — PCB 客户端详细 DRC 无违反项

- 引擎判定：`FAIL`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：断言要求“PCB 客户端详细 DRC 无违反项”，但摘要第 6 节明确标注未提供 ERC/DRC 检查报告，且未给出覆铜实际铜皮几何等数据，无法据此确认详细 DRC 结果；摘要中的净距、线宽等实测数据不能替代 DRC 报告本身。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要第 6 节明确未提供 DRC 检查报告。GND 走线至 C1.1（OUT）的净距实测为 0.8476 mm，但该数据不能证明 PCB 客户端详细 DRC 的违反项数为零。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要明确未提供 ERC / DRC 检查报告，无法证明“PCB 客户端详细 DRC 无违反项”。现有数据虽显示走线最小净距为 0.8476 mm、异网走线交叉为 0 处，但不能替代客户端详细 DRC 结果。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| RC-4 | `PASS` | 3 个 | deepseek/deepseek-chat: PCB 板框实测为 24.994 × 19.990 mm（X 范围 0.000..24.994，Y 范围 0.000.…；zeoapi/gpt-6.2-astra: PCB1.epcb2 的板框尺寸为 24.994 × 19.990 mm，与目标 25 × 20 mm 相比，宽度和高…；minimax/minimax-m4: PCB1.epcb2 的板框尺寸为 24.994 × 19.990 mm；与要求的 25 × 20 mm 相比，宽差 … |
| RC-5 | `PASS` | 3 个 | deepseek/deepseek-chat: PCB 摘要明确列出铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，即铜层数为 2，与断言一致。；zeoapi/gpt-6.2-astra: PCB1.epcb2 的启用铜层 ID 为 [1, 2]，分别对应顶层 TOP 和底层 BOTTOM，共 2 层，符合…；minimax/minimax-m4: PCB（PCB1.epcb2）明确列出铜层为 TOP、BOTTOM，且启用铜层 ID 为 [1, 2]，因此铜层数为 … |
| RC-7 | `PASS` | 3 个 | deepseek/deepseek-chat: 网表共 3 个网络 GND、IN、OUT，PCB 走线网络清单同样为 GND、IN、OUT，且各网络均有走线（GND …；zeoapi/gpt-6.2-astra: 顶层走线分别直连 GND 的 J1.3 与 C1.2、IN 的 J1.1 与 R1.1。OUT 的三段顶层走线在 (1…；minimax/minimax-m4: PCB 中 GND、IN、OUT 三个网络均有铜走线，且几何端点分别连接全部对应焊盘：GND 连接 J1.3 与 C1… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
