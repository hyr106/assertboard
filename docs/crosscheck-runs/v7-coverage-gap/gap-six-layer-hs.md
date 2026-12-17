# 多模型交叉验证报告：six-layer-hs

生成时间：2026-12-17T15:48:15
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 ce71aafaf0e58053）
提示词版本：crosscheck-blind-prompt/2（指纹 d1803f6e809d）
重试策略：失败或响应不合法的单个复核员最多重试 2 次（间隔 3 秒）；`real_model_calls` 统计真实调用尝试次数
矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 39 |
| 复核条数 | 13 |
| 一致 consensus | 10 |
| 分歧 disputed | 3 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **3** |

## 升级为人工复核（分歧或不完整）

### SL-19 — Inner2 上 HS_P 投影到 Inner1 GND 参考平面的连续缺铜 <= 0.30 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出层15 GND_IN1 的覆铜边框，明确标注未提供覆铜裁剪后的实际铜皮几何，因此无法测量 HS_P（层16 走线 tr_hsp_in2，X=11.049）投影到层15 GND 参考平面的连续缺铜宽度是否 <=0.30 mm。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：层 16 的 HS_P 走线长 7.620 mm，投影路径已知，但摘要仅提供层 15 的 GND_IN1 覆铜边框，未提供裁剪后的实际铜皮几何。因此无法确定该路径上的最大连续缺铜长度是否不超过 0.30 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：Inner2 的 HS_P 走线位于 X=11.049 mm、线宽 0.203 mm，而 Inner1 仅提供 GND_IN1 的覆铜边框，摘要明确未提供裁剪后的实际铜皮几何。缺少该实际铜皮在 HS_P 投影处的边界，无法计算连续缺铜距离是否 <= 0.30 mm。

### SL-23 — HS_P 过孔残桩 <= 0.30 mm（需运行时物理叠层，离线未取证时如实判需人工确认）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 HS_P 三个过孔（via_hsp_1/2/3，规则 L1-L3、L3-L4、L1-L4）的坐标与钻孔跨层，未提供物理叠层厚度/介质层参数，无法计算过孔残桩长度是否 <= 0.30 mm；断言本身亦注明离线未取证时需人工确认。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：HS_P 的 via_hsp_1、via_hsp_2、via_hsp_3 钻孔跨层分别为 L1–L3、L3–L4、L1–L4。摘要未提供运行时物理叠层或残桩长度实测值，仅凭跨层编号无法确认三者的残桩是否均不超过 0.30 mm，需人工复核。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 HS_P 的三个过孔 via_hsp_1、via_hsp_2、via_hsp_3 及其钻孔跨层/接触铜层（如 1..16、16..17、1..17），未提供运行时物理叠层厚度及各参考平面位置，无法计算过孔残桩长度是否不超过 0.30 mm。

### SL-24 — Top/Inner2/Inner3/Bottom 须紧邻 GND 参考平面且介质 <= 0.25 mm（需运行时物理叠层）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出启用铜层 ID [1,2,15,16,17,18] 与 GND 覆铜边框（层 15 GND_IN1、层 18 GND_IN4），未提供各层介质厚度/叠层物理参数，无法核对 Top/Inner2/Inner3/Bottom 是否紧邻 GND 参考平面且介质 ≤ 0.25 mm；断言本身亦注明需运行时物理叠层。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出了层 15 的 GND_IN1 和层 18 的 GND_IN4 覆铜边框，但未提供运行时物理叠层及层间介质厚度，无法核实信号层 1、16、17、2 是否各自紧邻 GND 参考平面且介质厚度均不超过 0.25 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要显示信号层为 1/16/17/2，且 GND 覆铜位于内层 15（GND_IN1）和 18（GND_IN4），但未提供运行时物理叠层及层间介质厚度，无法确认各信号层是否紧邻 GND 参考平面及介质是否 ≤0.25 mm。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| SL-9 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8列出HS_P共5段走线，层ID分别为1、1、1、16、17，全部落在允许的Top(1)/Inner2(16)…；zeoapi/gpt-6.2-astra: 摘要第 4.8 节列出了 HS_P 的全部 5 段走线：Top（层 1）有 3 段，Inner2（层 16）和 Inn…；minimax/minimax-m4: 摘要中 HS_P 的 5 段走线仅位于层 1、16、17：层 1 有 3 段，层 16 和层 17 各有 1 段，未出… |
| SL-12 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_N 的 3 个过孔 via_hsn_1/2/3 钻孔跨层分别为 1..16、16..17、1..17，HS_P …；zeoapi/gpt-6.2-astra: 过孔明细显示，HS_P 和 HS_N 各有 3 个过孔，每个网络的钻孔跨层分别为 [1,16]、[16,17]、[1,…；minimax/minimax-m4: HS_P 与 HS_N 各有 3 个过孔，钻孔跨层分别为 1..16、16..17、1..17，均属于断言允许的盲埋孔… |
| SL-14 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.9节列出全部14个过孔孔径/外径均为0.254/0.508 mm，焊环宽度=(0.508-0.254)/2=0…；zeoapi/gpt-6.2-astra: 第 4.5 节列出的全板 14 个过孔外径均为 0.508 mm，孔径均为 0.254 mm，因此焊环宽度均为 (0.…；minimax/minimax-m4: 摘要列出的全部14个过孔（如 via_hsn_1、via_hsp_1、via_gnd_th1）均为孔径0.254 mm… |
| SL-15 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8中HS_P与HS_N各有5段走线，长度分别为2.691+1.082+2.097+7.620+6.604=20…；zeoapi/gpt-6.2-astra: 摘要 4.8 列出 HS_P 与 HS_N 各自全部 5 段直线走线，中心线长度均为 2.691、1.082、2.09…；minimax/minimax-m4: HS_N 的 5 段直线长度合计为 2.691+1.082+2.097+7.620+6.604=20.094 mm；H… |
| SL-16 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_P 与 HS_N 各 3 个过孔（via_hsp_1/2/3 与 via_hsn_1/2/3），单边均不超过 3…；zeoapi/gpt-6.2-astra: HS_P 与 HS_N 各有 3 个换层过孔，满足单边最多 3 个的限制。按相同 Y 坐标一一配对后，三对过孔的中心距…；minimax/minimax-m4: HS_P 与 HS_N 各有 3 个换层过孔，满足单边不超过 3 个；对应过孔分别为 via_hsp_1/via_hs… |
| SL-17 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.13给出同层异网走线最小线间距：HS_P(tr_hsp_in2)↔HS_N(tr_hsn_in2) 在 L16…；zeoapi/gpt-6.2-astra: 摘要 4.13 显示，HS_P 与 HS_N 在 L16 和 L17 上的最小走线铜边净距均为 0.5588 mm，均…；minimax/minimax-m4: 摘要 4.13 给出的 HS_P 与 HS_N 同层走线铜边最小间距均为 0.5588 mm：Inner2（层 16）… |
| SL-18 | `PASS` | 3 个 | deepseek/deepseek-chat: Inner2/Inner3（层16/17）上 HS_P 走线为 x=11.049 的竖直线（线宽0.203mm），GN…；zeoapi/gpt-6.2-astra: 层16、17的 HS_P 走线中心线均位于 X=11.049 mm，最近的 GND 过孔中心距为 1.016 mm；v…；minimax/minimax-m4: Inner2/Inner3（层16/17）的 HS_P 走线中心线位于 X=11.049 mm、线宽0.203 mm；… |
| SL-20 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_P 的三个换层过孔 via_hsp_1(11.049,7.620)、via_hsp_2(11.049,15.24…；zeoapi/gpt-6.2-astra: HS_P 换层过孔 via_hsp_1、via_hsp_2、via_hsp_3 分别与 GND 过孔 via_gnd_…；minimax/minimax-m4: HS_P 的三个换层过孔 via_hsp_1(11.049,7.620)、via_hsp_2(11.049,15.24… |
| SL-21 | `PASS` | 3 个 | deepseek/deepseek-chat: 板框为 0..40.005 × 0..29.997 mm 矩形，全部焊盘（J1/J2 位于 Y=5.080 与 24.…；zeoapi/gpt-6.2-astra: 按矩形板框四边核算，8 个焊盘中，J1.1～J1.3 距 Y=0 板边最近，铜边净距为 5.080−1.524/2=4…；minimax/minimax-m4: 板框范围为 X=0.000..40.005 mm、Y=0.000..29.997 mm；8个焊盘中距最近板框的 J1.… |
| SL-22 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8列出HS_P共5段走线：2.691+1.082+2.097+7.620+6.604=20.094 mm，落在…；zeoapi/gpt-6.2-astra: 按摘要第 4.8 节，HS_P 的 5 段直线走线中心线总长为 2.691 + 1.082 + 2.097 + 7.6…；minimax/minimax-m4: HS_P 的 5 段走线长度分别为 2.691、1.082、2.097、7.620、6.604 mm，总长为 20.0… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
