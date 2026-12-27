# 多模型交叉验证报告：power-snapshot-min

生成时间：2026-12-27T21:29:56
复核员：deepseek/deepseek-v4-pro、moonshot/kimi-k3、minimax/minimax-m4、gemini/gemini-4-neon、zeoapi/gpt-6.2-astra
复核范围：all
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 ad1b4e7c7329b742）
提示词版本：crosscheck-blind-prompt/2（指纹 d1803f6e809d）
重试策略：失败或响应不合法的单个复核员最多重试 1 次（间隔 2 秒）；`real_model_calls` 统计真实调用尝试次数
矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 58 |
| 复核条数 | 11 |
| 一致 consensus | 10 |
| 分歧 disputed | 1 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### PSM-DER-Q1-VGS — Q1 栅极驱动 VGS 应力 3.3V 不超过 vgs_max 的 0.8 倍

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-v4-pro
- `deepseek/deepseek-v4-pro` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要中Q1(AO3400A)的vgs_max为12V，0.8倍限值为9.6V；但网表仅显示Q1.1与R3.1组成GATE_DRV网络并经R3下拉到地，SPICE工作点也未给出GATE_DRV电压或该网络连接至3.3V，无法证实实际VGS应力为3.3V。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：Q1（AO3400A，C20917）手册字段 vgs_max=12.0V，按 0.8 倍降额上限为 9.6V；网表显示 Q1.1 栅极接 GATE_DRV，断言按 3.3V 逻辑直驱核算，3.3V ≤ 9.6V，满足降额要求。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：Q1（AO3400A，C20917）的数据手册快照给出 vgs_max=12.0 V；按 limit_ratio=0.8，降额上限为 9.6 V，断言采用的 VGS 应力 3.3 V 不超过该上限。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：网表中位号 Q1 对应型号 AO3400A（封装 SOT-23，立创编号 C20917），数据手册快照 datasheet-snapshot.json 中其 vgs_max 额定值为 12.0 V（原文 Gate-Source Voltage ±12 V）。按降额核对口径 limit_ratio = 0.8 计算，允…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：网表中 Q1 为 AO3400A（C20917），手册快照给出的 vgs_max 为 12.0 V（额定范围 ±12 V）。按 0.8 倍降额计算，VGS 幅值上限为 9.6 V，高于断言指定的 3.3 V 应力。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| PSM-COMP-COUNT | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 原始工程数据摘要的网表明确列出 8 个器件：C1、C2、Q1、R1、R2、R3、R4、U1，与断言的器件总数及位号一致。；moonshot/kimi-k3: 网表摘要明确标注器件 8 个，且列出的位号恰为 U1（AMS1117-3.3）、Q1（AO3400A）、R1–R4（1…；minimax/minimax-m4: 网表摘要明确写明“器件 8 个”，并逐一列出 U1、Q1、R1、R2、R3、R4、C1、C2 共 8 个器件，与断言要…；gemini/gemini-4-neon: 网表 power-snapshot-min-netlist.net 明确列出器件共 8 个，具体位号为 U1、Q1、R…；zeoapi/gpt-6.2-astra: 网表列出的位号为 U1、Q1、R1、R2、R3、R4、C1、C2，共 8 个，与断言要求的位号和总数一致。 |
| PSM-SUP-STOCK | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 网表中 8 个位号均有非空立创编号，且供应快照显示 C15850（C1/C2 需求 200）库存 1769800、C2…；moonshot/kimi-k3: 所有 8 个位号均有非空立创编号，且快照中 C15850、C20917、C25804、C6186 生命周期均为 act…；minimax/minimax-m4: 网表8个位号均具非空立创编号；按100块核算，C15850需200件、C20917需100件、C25804需400件、…；gemini/gemini-4-neon: 网表全部 8 个位号均有非空立创编号，按 100 块板需求核对：C15850（C1、C2）需 200 件、库存 176…；zeoapi/gpt-6.2-astra: 网表中全部 8 个位号均有立创编号，供应快照中对应的 4 个编号生命周期均为 active。按 100 块板汇总，各编… |
| PSM-SUP-BUDGET | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 按 100 块板核算：C15850×200 适用单价 0.0167，成本 3.34；C20917×100 适用 0.0…；moonshot/kimi-k3: 按口径核算：C15850需求200件取0.0167价档计3.34 USD；C20917需求100件取0.0622档计6…；minimax/minimax-m4: 按100块核算：C15850需200件×0.0167 USD，C20917需100件×0.0622 USD，C2580…；gemini/gemini-4-neon: 网表全部 8 个器件均具立创编号，在 100 块板规模下生命周期均为 active 且库存充足：C15850（C1/C…；zeoapi/gpt-6.2-astra: 按 100 块板的需求量和快照阶梯单价核算：C1、C2（C15850）为 200×0.0167＝3.34 USD，Q1… |
| PSM-DER-Q1-VDS | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 原始摘要中 Q1（AO3400A）的 vds_max 为 30 V，0.8 倍为 24 V；网表显示 Q1.2 接 G…；moonshot/kimi-k3: Q1（AO3400A，C20917）的 vds_max=30.0V，0.8 倍降额为 24V；关断时 Q1.3 经 R…；minimax/minimax-m4: Q1（AO3400A）的数据手册快照给出 vds_max=30.0 V，0.8 倍降额上限为24.0 V；断言核算的关…；gemini/gemini-4-neon: 网表显示 Q1 为立创编号 C20917（型号 AO3400A、SOT-23 封装），其引脚 Q1.2 接 GND、Q…；zeoapi/gpt-6.2-astra: Q1（AO3400A，C20917）的手册快照给出 vds_max = 30.0 V，按 0.8 倍降额后的上限为 2… |
| PSM-DER-U1-VIN | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 网表显示 U1.3 连接至 VIN 网络，SPICE 直流工作点给出 vin=5.0V；数据手册快照中 C6186/A…；moonshot/kimi-k3: U1 为 AMS1117-3.3（立创编号 C6186），datasheet-snapshot.json 中 vin_…；minimax/minimax-m4: U1（C6186，AMS1117-3.3）的数据手册快照给出 vin_max=15.0 V，SPICE 直流工作点显示…（尝试 2 次）；gemini/gemini-4-neon: 网表显示位号U1为立创编号C6186（型号AMS1117-3.3、封装SOT-223），其引脚U1.3接至VIN网络，…；zeoapi/gpt-6.2-astra: 网表显示 U1（AMS1117-3.3，C6186）的 3 脚接 VIN，SPICE 直流工作点给出 VIN 为 5.… |
| PSM-DER-R1-V | `PASS` | 5 个 | deepseek/deepseek-v4-pro: R1 使用立创编号 C25804，datasheet-snapshot 中 0603 封装的 voltage_rati…；moonshot/kimi-k3: R1 型号 0603WAF1002T5E（0603 封装），datasheet-snapshot 中 voltage_…；minimax/minimax-m4: R1（0603，型号0603WAF1002T5E）的 voltage_rating 为75.0 V，0.8倍限值为60…；gemini/gemini-4-neon: 网表显示 R1 为 0603 封装 10k 电阻（立创编号 C25804，型号 0603WAF1002T5E），连接于…（尝试 2 次）；zeoapi/gpt-6.2-astra: R1（C25804，0603 封装）的手册快照给出 voltage_rating 为 75.0 V，按 0.8 倍降额… |
| PSM-TH-U1-AMBIENT25 | `PASS` | 5 个 | deepseek/deepseek-v4-pro: 摘要中 U1 的立创编号 C6186 数据手册给出 r_theta_ja=90 °C/W、tj_max=125 °C；…；moonshot/kimi-k3: 按摘要中 C6186（AMS1117-3.3，SOT-223）的 r_theta_ja=90°C/W 与 tj_max…；minimax/minimax-m4: U1（AMS1117-3.3，C6186）的 r_theta_ja 为 90.0°C/W、tj_max 为 125.0…；gemini/gemini-4-neon: 网表显示 U1 为 AMS1117-3.3（SOT-223 封装，立创编号 C6186），对应数据手册快照中 r_th…；zeoapi/gpt-6.2-astra: U1（C6186，SOT-223）的手册快照给出 RθJA = 90 °C/W、Tj,max = 125 °C。在 2… |
| PSM-TH-U1-AMBIENT70 | `FAIL` | 5 个 | deepseek/deepseek-v4-pro: U1 的 C6186 数据手册快照给出 tj_max=125°C、r_theta_ja=90°C/W，按 70°C 环…；moonshot/kimi-k3: 按摘要口径核算：Tj = 70 + 0.34 × 90 = 100.6°C，超过允许上限 tj_max × 0.8 =…；minimax/minimax-m4: U1（AMS1117-3.3，C6186）的 r_theta_ja 为 90°C/W、tj_max 为 125°C；按…；gemini/gemini-4-neon: 网表中 U1（AMS1117-3.3，封装 SOT-223，立创编号 C6186）在数据手册快照中的 r_theta_…；zeoapi/gpt-6.2-astra: U1（C6186，SOT-223）的手册热阻为 90 °C/W，按指定工况计算，结温为 70 °C + 0.34 W … |
| PSM-SP-NODES | `PASS` | 5 个 | deepseek/deepseek-v4-pro: SPICE 直流工作点快照显示 vin=5.0V 在 [4.9,5.1]V 内，3v3=3.3V 在 [3.2,3.4…；moonshot/kimi-k3: SPICE 工作点快照显示 vin=5.0V ∈ [4.9,5.1]、3v3=3.3V ∈ [3.2,3.4]、v_s…；minimax/minimax-m4: SPICE 工作点摘要明确给出 vin=5.0 V、3v3=3.3 V、v_sense=1.65 V，分别落在断言窗口…；gemini/gemini-4-neon: 根据 spice-operating-point.json 直流工作点结果，节点电压 vin 为 5.0 V（落在 […（尝试 2 次）；zeoapi/gpt-6.2-astra: SPICE 工作点快照显示：vin 为 5.0 V，位于 [4.9, 5.1] V；3v3 为 3.3 V，位于 [3… |
| PSM-SP-CURRENTS | `PASS` | 5 个 | deepseek/deepseek-v4-pro: SPICE 工作点快照中 v_in#branch 为 -0.205 A，落在 [-0.22, -0.19] A 窗口内…；moonshot/kimi-k3: 快照中 v_in#branch = -0.205 A 落在 [-0.22, -0.19] 窗口内，v_ldo#bran…；minimax/minimax-m4: SPICE 工作点原始值显示 v_in#branch = -0.205 A，位于 [-0.22, -0.19] A；v…；gemini/gemini-4-neon: 根据 spice-operating-point.json 的 SPICE 直流工作点结果，v_in#branch（对…；zeoapi/gpt-6.2-astra: 按 ngspice 的带符号电流约定，工作点快照中的 v_in#branch 为 -0.205 A，落在 [-0.22… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
