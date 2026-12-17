# 多模型交叉验证报告：dfm-prod-min

生成时间：2026-12-17T11:54:55
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 8d6f487aad858086）
提示词版本：crosscheck-blind-prompt/1（指纹 9fe9a68021d5）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 15 |
| 一致 consensus | 8 |
| 分歧 disputed | 6 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 1 |
| 不完整 incomplete | 1 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **7** |

## 升级为人工复核（分歧或不完整）

### C1-1 — 全部 18 个引脚的归属必须与意图一致

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：minimax/minimax-m4
- 失败复核员：zeoapi/gpt-6.2-astra
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：网表与板上焊盘网络一致：U1.8=VCC、U1.4/7/1/2/3=GND、U1.5=SDA、U1.6=SCL；J1.1=VCC、J1.2=SDA、J1.3=SCL、J1.4=GND；R1.1=SDA/R1.2=VCC、R2.1=SCL/R2.2=VCC；C1.1=VCC/C1.2=GND，18 个引脚归属全部与断言…
- `zeoapi/gpt-6.2-astra` → **失败**：模型调用超时（240.0s）：https://www.zeoapi.com/v1/chat/completions
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：网表与 PCB 焊盘网络均显示 18 个引脚，U1.8=VCC、U1.4/7=GND、U1.5=SDA、U1.6=SCL，且 J1、R1、R2、C1 的连接也与断言所列一致。但摘要未提供 intent.md「电气意图」及 24C02 数据手册内容，无法确认这些归属是否均符合意图与引脚定义。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：断言列出的 18 个引脚连接与摘要 1.2 网表网络成员完全一致：GND 含 C1.2/J1.4/U1.1-4/U1.7，SDA 含 J1.2/R1.1/U1.5，SCL 含 J1.3/R2.1/U1.6，VCC 含 C1.1/J1.1/R1.2/R2.2/U1.8；4.2 板上焊盘网络与 4.7 焊盘几何表亦逐脚吻…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：摘要 4.2/4.7 焊盘网络与断言逐项一致：U1.8=VCC、U1.4/7/1/2/3=GND、U1.5=SDA、U1.6=SCL，J1.1=VCC、J1.2=SDA、J1.3=SCL、J1.4=GND，R1.1=SDA、R1.2=VCC，R2.1=SCL、R2.2=VCC，C1.1=VCC、C1.2=GND；18…

### C2-4 — 全部焊盘中心必须落在板框内

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：zeoapi/gpt-6.2-astra、moonshot/kimi-k3
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：板框范围为 X 0.000..29.997 mm、Y 0.000..19.990 mm，18 个焊盘中心坐标全部落在该矩形内（最靠边为 J1.4 的 X=1.330 mm，其余如 C1.1 的 X=24.130 mm、U1.5 的 Y=12.760 mm 均在范围内），满足 margin_mm=0 的要求。
- `zeoapi/gpt-6.2-astra` → **失败**：模型调用超时（240.0s）：https://www.zeoapi.com/v1/chat/completions
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：板框范围为 X=0.000~29.997 mm、Y=0.000~19.990 mm，且摘要列出的全部18个焊盘中心坐标均在该范围内，例如最靠左的J1.4为(1.330,10.160)、最靠右的C1.1/C1.2为(24.130,9.460/10.860)。因此在margin_mm=0条件下，全部焊盘中心均落在板框内。
- `moonshot/kimi-k3` → **失败**：verdict 取值非法: None
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：板框范围为 X 0.000..29.997、Y 0.000..19.990 mm。摘要 4.7 列出全部 18 个焊盘中心坐标，最贴近边界的为 J1.4 (1.330,10.160)、C1.2 (24.130,10.860)、C1.1 (24.130,9.460)，均落在板框内且距边界有明显余量，故全部焊盘中心位于板…

### C2-8 — PCB 解析必须完整：不得有解析失败记录（墓碑记录不算失败）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：zeoapi/gpt-6.2-astra
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：PCB 解析统计显示总行 703、坏头 0、坏体 0，即解析失败记录为 0，满足 max_bad_records=0；空体记录（LINE 29、NET 1、RULE_SELECTOR 1、VIA 6）属墓碑记录，按断言口径不计为失败。
- `zeoapi/gpt-6.2-astra` → `FAIL`（≠ 引擎，置信 high）：PCB 解析统计虽显示坏头 0、坏体 0，但空体记录除已知的 29 条 LINE 和 6 条 VIA 外，还存在 1 条 NET 与 1 条 RULE_SELECTOR；摘要未将后两类标注为墓碑记录，因此存在未被豁免的解析失败记录，超过 max_bad_records=0。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：PCB1.epcb2 的解析统计为“坏头 0，坏体 0”，不存在解析失败记录；摘要中的 29 条空 body LINE 和 6 条空 body VIA 属于墓碑/空体记录，按断言口径不算失败。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要第4节 PCB 解析统计显示：总行 703，坏头 0，坏体 0，即解析失败记录数为 0，满足 max_bad_records=0；空体记录（LINE 29 条、VIA 6 条、NET 1 条、RULE_SELECTOR 1 条）按断言定义属墓碑记录，不计为失败，与 intent.md 已知遗留一致。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：摘要第 4 节 PCB 解析统计显示坏头 0、坏体 0，空体记录为 LINE 29 条、VIA 6 条、NET 1 条、RULE_SELECTOR 1 条，与断言「空 body 记录为遗留墓碑、不算失败」及 max_bad_records=0 一致，故无解析失败记录，断言成立。

### C3-1 — GND 铺铜是否确实把 7 个 GND 焊盘连通，需人工确认

- 引擎判定：`UNVERIFIABLE`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（= 引擎，置信 unknown）：摘要仅给出 GND 覆铜边框（层 2，GND_BOTTOM）及 5 个 GND 过孔，并明确标注“覆铜裁剪后的实际铜皮几何（只给了边框）”未提供，无法确认铺铜是否实际连通 C1.2、J1.4、U1.1/2/3/4/7 这 7 个 GND 焊盘，需按断言所述在 EDA 或 Gerber 中人工核对。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（= 引擎，置信 high）：C1.2、J1.4、U1.1～U1.4 和 U1.7 共 7 个焊盘均标为 GND，但网络归属和 5 个 GND 过孔不能证明焊盘间实际连通。摘要仅给出底层 GND_BOTTOM 铺铜边框，未提供裁剪后的铜皮几何，因此无法确认这 7 个焊盘是否由同一片连续铜皮连通。
- `minimax/minimax-m4` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要列出 GND 的 7 个焊盘成员，并在底层 2 设置了 GND_BOTTOM 铺铜及 5 个 GND 过孔，但明确未提供覆铜裁剪后的实际铜皮几何，仅给出铺铜边框。因此无法确认该铺铜是否实际连通全部 7 个 GND 焊盘，需在 EDA 中查看或核对 Gerber_GBL 层。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要仅给出 GND 铺铜边框（GND_BOTTOM，层 2）与 5 个 GND 过孔位置，明确标注未提供裁剪后的实际铜皮几何，也无 ERC/DRC 报告；虽然 4.11 显示铺铜网络为 GND，但无法确认 7 个 GND 焊盘（如 J1.4、C1.2、U1.1-4、U1.7）是否被实际铜皮全部连通，需按断言要求在 E…
- `gemini/gemini-4-neon` → `PASS`（≠ 引擎，置信 high）：摘要明确指出覆铜仅有 GND_BOTTOM 边框（4.4 节）且未提供裁剪后的实际铜皮几何（第 6 节），GND 网络无走线（4.3 节走线 0 段），仅靠 5 个 GND 过孔（4.9 节）无法证明 7 个 GND 焊盘（C1.2、J1.4、U1.1~U1.4、U1.7）已被铺铜连通，也没有 DRC 报告佐证。因此…

### DFM-01 — 同面丝印图元不得压覆接触外层过孔铜环

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 unknown）：6 个过孔（GND 5 个、SCL 1 个）外径均为 0.610mm，坐标集中在 (14.605~18.415, 7.559~12.761) 与 (10.854, 6.039)；顶层丝印（L3）中 U1 的图元位于 y=8.639~11.681、x=13.984~19.036 的边框线及引脚短线，与各过孔中心距离均大…
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：SCL 过孔中心 (10.854, 6.039) 到 J1 顶层丝印线段 e18 的距离为 0.696 mm，扣除铜环外半径 0.305 mm 后，丝印中心线距铜环外缘 0.391 mm。摘要未给出丝印笔画宽度，因此无法确定实际丝印边缘是否接触或压覆铜环。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 unknown）：摘要给出了6个过孔的坐标、孔径/外径（均为0.305/0.610 mm）及52条丝印折线坐标，但未提供丝印图元的实际线宽，无法按0 mm裕量精确判断丝印是否压覆同面的过孔铜环。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：逐一核对 6 个过孔（外径 0.610mm，半径约 0.305mm）与 52 条丝印图元：顶层 U1 丝印最近线为 y=8.639 与 y=11.681，而 GND 过孔行在 y=7.559、y=12.761，间距约 1.08mm，大于铜环半径；SCL 过孔 (10.854,6.039) 距 J1 丝印底边 y=6.…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 medium）：逐点核算：顶层过孔位于 (14.605/15.875/17.145/18.415, 7.559)、(15.875, 12.761)、(10.854, 6.039)，外径 0.610mm（半径 0.305mm）。最近的丝印为 U1 边框 y=8.639 与 y=11.681 线，距过孔中心约 1.08mm；J1 边框底…

### DFM-07 — I2C 的 SDA/SCL 走线长度差不得超过 5.0 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- 疑似自相矛盾的复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `FAIL`（≠ 引擎，置信 medium）：按 4.8 走线几何累加，SCL 网络 9 段总长约 20.72 mm（1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827），SDA 网络 6 段总长约 16.56 mm（4.727+0.667+1.324+1.192+2.623+6.030），两者长度差约 4… ⚠️**理由与结论疑似矛盾**（触发词：成立）
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按摘要 4.8 所列走线段长度求和，SDA 的 6 段共 16.563 mm，SCL 的 9 段共 20.721 mm。两者长度差为 4.158 mm，未超过 5.0 mm 上限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：摘要给出的 SDA 全部 6 段走线总长约为 16.563 mm，SCL 全部 9 段走线总长约为 20.721 mm，长度差约为 4.158 mm，低于 5.0 mm 的限值。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：根据4.8走线几何，SCL共9段合计约20.72mm（1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827），SDA共6段合计约16.56mm（4.727+0.667+1.324+1.192+2.623+6.030），长度差约4.16mm，未超过5.0mm限值。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：SDA 走线总长 4.727+0.667+1.324+1.192+2.623+6.030=16.563mm，SCL 走线总长 1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827=20.721mm，长度差约 4.158mm，不超过 5.0mm。

### DFM-16 — 走线边缘到异网焊盘边缘的间距不得小于 0.01 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要虽给出 36 段走线坐标/线宽与 18 个焊盘几何，但未提供任何走线到异网焊盘边缘间距的实测或 DRC 检查结果，且明确标注缺少 ERC/DRC 报告与覆铜裁剪后实际铜皮几何，无法据此确认最小间距是否不小于 0.01 mm。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按同层异网配对核对全部36段走线与18个焊盘，以焊盘宽高外接矩形保守估算，扣除走线半宽0.127 mm后，各边缘间距均大于0.01 mm。其中，顶层VCC斜段（17.780,13.549）至（17.378,13.952）与U1.6（SCL）焊盘外接矩形的边缘净距约为0.036 mm。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 medium）：摘要完整列出了36段走线及18个异网焊盘的层、坐标、线宽和几何尺寸，可核算最小净距。其中较紧处为VCC走线边缘与U1.6的SCL焊盘边缘，间距约0.165 mm，仍大于要求的0.01 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：依据 4.7 焊盘几何与 4.8 走线几何抽查所有异网邻近情形：走线网络仅 SCL/SDA/VCC，GND 无走线；各走线与异网焊盘的最近间距（如 VCC 顶层 x=19.053 纵线与 U1.4 GND 焊盘右缘 18.709 之间约 0.22mm、SCL 走线与 U1.7 GND 焊盘约 0.79mm、SDA 斜…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 medium）：依据4.7焊盘几何与4.8走线几何逐段核算，各走线段边缘到异网焊盘边缘的最小间距均大于0.01 mm：最紧处为VCC走线段(14.694,13.952)→(14.605,13.863)相对U1.8焊盘(VCC同网除外最近异网如U1.7、U1.6)及U1.8自身同网，其余异网对如U1.6(17.145,12.760)与…

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| C2-5 | `PASS` | 5 个 | deepseek/deepseek-chat: CPL 与 PCB 板上器件逐项一致：C1 为 24.13/10.16、B 面、90°，J1 为 5.08/10.16…；zeoapi/gpt-6.2-astra: 逐位号对照 PCB 与坐标文件，C1、J1、R1、R2、U1 的坐标偏差均为 0 mm，在 0.05 mm 容差内。两…；minimax/minimax-m4: 坐标文件中5个器件的坐标、层、角度与PCB板上器件数据均一致，偏差为0 mm，满足0.05 mm容差。包括C1位于BO…；moonshot/kimi-k3: 坐标文件与 PCB 板上器件逐项一致：C1 为 24.13/10.16、B 面、90°（PCB 24.130/10.1…；gemini/gemini-4-neon: 对比 4.1 板上器件与 CPL 文件：C1 (24.130,10.160,BOTTOM,90°)、J1 (5.080… |
| DFM-04 | `PASS` | 5 个 | deepseek/deepseek-chat: J1 四个通孔焊盘（J1.1~J1.4）焊盘尺寸均为 1.700×1.700 mm、钻孔 1.050 mm，单边孔环宽…；zeoapi/gpt-6.2-astra: J1.1 至 J1.4 的焊盘尺寸均为 1.700 × 1.700 mm，圆形钻孔直径均为 1.050 mm。最小孔环…；minimax/minimax-m4: J1.1～J1.4 均为圆形通孔焊盘，焊盘尺寸为 1.700×1.700 mm、钻孔为 1.050 mm，因此各焊盘孔…；moonshot/kimi-k3: 摘要 4.7 给出 J1 四个通孔焊盘（J1.1~J1.4）焊盘宽×高均为 1.700×1.700 mm、钻孔 1.0…；gemini/gemini-4-neon: 摘要 4.7 显示 J1.1~J1.4 四个通孔焊盘均为 1.700×1.700 mm、钻孔 1.050 mm，最小孔… |
| DFM-08 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要 4.7 焊盘几何显示 J1 的 4 个引脚（J1.1–J1.4）钻孔均为 1.050 mm、孔类型 ROUND，…；zeoapi/gpt-6.2-astra: 第 4.7 节显示，J1.1 至 J1.4 的四个圆形通孔孔径均为 1.050 mm，均落在 1.0–1.1 mm 窗…；minimax/minimax-m4: PCB焊盘几何显示 J1.1、J1.2、J1.3、J1.4 均为 ROUND 通孔，钻孔径均为 1.050 mm，落在…；moonshot/kimi-k3: 焊盘几何表中 J1 的 4 个通孔焊盘（J1.1–J1.4）钻孔均为 1.050 mm，落在断言要求的 1.0–1.1…；gemini/gemini-4-neon: 摘要 4.7 焊盘几何显示 J1 的 4 个引脚（J1.1–J1.4）钻孔孔径均为 1.050 mm，落在断言要求的 … |
| DFM-10 | `PASS` | 5 个 | deepseek/deepseek-chat: Gerber 压缩包 15 个条目均非空且最小为 PCB下单必读.txt 的 94 字节（>=32），并包含 Gerb…；zeoapi/gpt-6.2-astra: dfm-prod-min-gerber.zip 包含所需的 .GTL、.GBL、.GTS、.GBS 和 .DRL 条目…；minimax/minimax-m4: Gerber ZIP 共 15 个条目，相关制造文件均非空且不小于 32 字节：Gerber_TopLayer.GTL…；moonshot/kimi-k3: Gerber ZIP 共 15 个条目，包含 Gerber_TopLayer.GTL（2283 字节）、Gerber_…；gemini/gemini-4-neon: Gerber ZIP 内条目 Gerber_TopLayer.GTL(2283字节)、Gerber_BottomLay… |
| DFM-12 | `PASS` | 5 个 | deepseek/deepseek-chat: 6 个过孔外径均为 0.610 mm（半径 0.305 mm），其中 5 个 GND 过孔位于 U1 的 GND 焊盘…；zeoapi/gpt-6.2-astra: 按接触铜层比较全部 6 个过孔与异网焊盘，最小边缘间距出现在 (15.875, 12.761) mm 的 GND 过孔…；minimax/minimax-m4: 摘要给出6个过孔的外径均为0.610 mm，以及全部18个异网焊盘的坐标和尺寸；按矩形焊盘边缘与过孔铜环边缘计算，最小…；moonshot/kimi-k3: 6 个过孔外径均为 0.610mm（半径 0.305mm）。5 个 GND 过孔位于 U1 的 GND 焊盘（同网络）…；gemini/gemini-4-neon: 摘要给出全部 6 个过孔与 18 个焊盘几何。GND 网络的 5 个过孔（如 14.605/15.875/17.145… |
| DFM-13 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要给出全部钻孔坐标与孔径：J1 四个 1.050 mm 通孔间距 2.5 mm（孔壁间距 1.45 mm），6 个过…；zeoapi/gpt-6.2-astra: 按孔心距减去两孔半径之和核对 J1 的 4 个插件孔和板上 6 个过孔，最小孔壁间距出现在 Y=7.559 mm 的相…；minimax/minimax-m4: 全部钻孔包括 J1 的4个 Ø1.050 mm 通孔及6个 Ø0.305 mm 过孔。J1 相邻孔中心距为2.500 …；moonshot/kimi-k3: 摘要给出了全部钻孔坐标与孔径：J1 四个插件孔（Ø1.050mm）孔距 2.5mm，孔壁间距 1.45mm；6 个过孔…；gemini/gemini-4-neon: 全板钻孔仅有 J1 四个 1.05mm 通孔（相邻孔中心距 2.5mm，孔壁间距 2.5−1.05=1.45mm）和 … |
| DFM-15 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表网络为 GND、SCL、SDA、VCC；4.11 铜图元网络清单中走线网络 SCL/SDA/VCC、过孔网络 GN…；zeoapi/gpt-6.2-astra: 全部 36 段走线均归属网表中的网络：SCL 9 段、SDA 6 段、VCC 21 段，无空网络或网表外网络的走线。6…；minimax/minimax-m4: PCB 的 36 段走线均分配至 SCL、SDA、VCC，过孔为 GND、SCL，铺铜为 GND；这些网络名均存在于网…；moonshot/kimi-k3: 摘要 4.11 列出全部铜图元网络为 SCL、SDA、VCC（走线）、GND、SCL（过孔）、GND（铺铜），而 1.…；gemini/gemini-4-neon: 摘要 4.11 铜图元网络清单为走线 SCL/SDA/VCC、过孔 GND/SCL、铺铜 GND，全部存在于 1.2 … |
| DFM-18 | `PASS` | 5 个 | deepseek/deepseek-chat: 板框顶点为 (0,0)→(0,19.990)→(29.997,19.990)→(29.997,0)→(0,0)，首尾闭…；zeoapi/gpt-6.2-astra: 第 4.6 节的板框依次连接矩形的 4 个不同顶点，末点回到起点 (0.000, 0.000)，形成无自交的闭合多边形…；minimax/minimax-m4: PCB1.epcb2 板框记录 5 个顶点且首尾点重复闭合，实际形成矩形四角；无圆弧，各边仅水平或垂直，不存在自交。板…；moonshot/kimi-k3: 摘要 4.6 给出板框原始顶点 5 个（含首尾闭合重复点），独立顶点 4 个 (0,0)/(0,19.990)/(29…；gemini/gemini-4-neon: 板框顶点为 (0,0)→(0,19.990)→(29.997,19.990)→(29.997,0)→(0,0)，首尾闭… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
