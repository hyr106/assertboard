# 多模型交叉验证报告：dfm-prod-min

生成时间：2026-12-17T14:58:57
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 5d5bb709bf5d9df3）
提示词版本：crosscheck-blind-prompt/1（指纹 9fe9a68021d5）
重试策略：失败或响应不合法的单个复核员最多重试 2 次（间隔 3 秒）；`real_model_calls` 统计真实调用尝试次数

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 75 |
| 复核条数 | 15 |
| 一致 consensus | 11 |
| 分歧 disputed | 4 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 2 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **4** |

## 升级为人工复核（分歧或不完整）

### C1-1 — 全部 18 个引脚的归属必须与意图一致

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：minimax/minimax-m4
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：网表与板上焊盘网络一致：U1.8=VCC、U1.4/7/1/2/3=GND、U1.5=SDA、U1.6=SCL；J1.1=VCC、J1.2=SDA、J1.3=SCL、J1.4=GND；R1.1=SDA/R1.2=VCC、R2.1=SCL/R2.2=VCC、C1.1=VCC/C1.2=GND，18 个引脚归属全部与断言…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：网表（1.2）与板上焊盘网络（4.2）均与断言所列的 18 项引脚归属逐项一致。U1 的 1、2、3、4、7 脚均为 GND，5、6、8 脚依次为 SDA、SCL、VCC；J1 的 1 至 4 脚依次为 VCC、SDA、SCL、GND。R1.1 为 SDA，R2.1 为 SCL，两者的 2 脚均为 VCC；C1.1 …
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：网表及 PCB 焊盘网络均显示全部 18 个引脚与断言 connections 参数一致，例如 U1.8=VCC、U1.5=SDA、U1.6=SCL，且无悬空引脚。但摘要未提供 intent.md 的电气意图及 24C02 数据手册内容，无法确认这些归属确实与意图一致。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要 1.2 网表与 4.2 板上焊盘网络均显示 U1.8=VCC、U1.4/7/1/2/3=GND、U1.5=SDA、U1.6=SCL，J1.1=VCC、J1.2=SDA、J1.3=SCL、J1.4=GND，R1.1=SDA/R1.2=VCC、R2.1=SCL/R2.2=VCC、C1.1=VCC/C1.2=GND，…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要1.2网表成员及4.2板上焊盘网络数据，U1引脚8=VCC、4=GND、5=SDA、6=SCL、7=GND、1-3=GND；J1引脚1=VCC、2=SDA、3=SCL、4=GND；R1引脚1=SDA、2=VCC；R2引脚1=SCL、2=VCC；C1引脚1=VCC、2=GND。所有18个引脚的网络归属均与断言中…

### DFM-07 — I2C 的 SDA/SCL 走线长度差不得超过 5.0 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- 疑似自相矛盾的复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `FAIL`（≠ 引擎，置信 medium）：按 4.8 走线几何累加，SCL 网络 9 段总长约 20.72 mm（1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827），SDA 网络 6 段总长约 16.56 mm（4.727+0.667+1.324+1.192+2.623+6.030），两者长度差约 4… ⚠️**理由与结论疑似矛盾**（触发词：成立）
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按摘要第 4.8 节的走线中心线长度求和，SDA 的 6 段共 16.563 mm，SCL 的 9 段共 20.721 mm。两者长度差为 4.158 mm，未超过 5.0 mm 上限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：SDA 的 6 段走线总长为 16.563 mm，SCL 的 9 段走线总长为 20.721 mm，长度差为 4.158 mm，未超过 5.0 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：按4.8节走线中心线长度求和，SCL共20.721mm（9段），SDA共16.563mm（6段），差值为4.16mm，未超过5.0mm限值，因此该断言成立。SCL另有1个过孔、SDA无过孔，若计入过孔垂直长度会改变差值，但摘要未给出板厚，故此处以走线长度口径判定。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要4.8走线几何数据计算：SCL网络总长度为1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827=20.721mm；SDA网络总长度为4.727+0.667+1.324+1.192+2.623+6.030=16.563mm。两者长度差为|20.721-16.…

### DFM-13 — 任意两个钻孔的孔壁间距不得小于 0.90 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：gemini/gemini-4-neon
- 疑似自相矛盾的复核员：gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 medium）：摘要给出全部钻孔位置与孔径：J1 四个通孔（孔径1.050mm，间距2.5mm，孔壁净距约1.45mm）、6个过孔（孔径0.305mm，最近两孔中心距约1.27mm，孔壁净距约0.965mm），以及过孔与J1焊盘间距离均大于0.90mm，未发现任何孔壁间距小于0.90mm的钻孔对。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按 J1 的 4 个通孔和板上 6 个过孔的孔心坐标及孔径逐对核算，最小孔壁间距出现在 Y=7.559 mm 的相邻 GND 过孔之间。其孔心距为 1.270 mm，孔径均为 0.305 mm，孔壁间距为 1.270−0.305=0.965 mm，高于 0.90 mm 下限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：全部钻孔包括 J1 的 4 个 1.050 mm 通孔及 6 个 0.305 mm 过孔；最小孔壁间距出现在相邻 GND 过孔之间，中心距为 1.270 mm，扣除两侧孔径后净距为 1.270-0.305=0.965 mm，大于要求的 0.90 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：摘要中全部钻孔只有 J1 的 4 个 1.050 mm 通孔和 6 个 0.305 mm 过孔：J1 相邻孔中心距 2.50 mm，孔壁间距 2.50-1.05=1.45 mm；过孔最近中心距为 1.27 mm（如 14.605,7.559 与 15.875,7.559），孔壁间距 1.27-0.305=0.965 …
- `gemini/gemini-4-neon` → `FAIL`（≠ 引擎，置信 high）：断言要求任意两个钻孔的孔壁间距不得小于 0.90 mm。根据摘要 4.7 和 4.9，J1 连接器引脚（如 J1.1, J1.2）为直径 1.05 mm 的通孔焊盘，其中心距为 2.5 mm（由封装 P=2.5mm 及坐标 X=8.830/6.330 等确认）。计算孔壁间距：2.5 mm - 1.05 mm = 1.… ⚠️**理由与结论疑似矛盾**（触发词：满足）

### DFM-16 — 走线边缘到异网焊盘边缘的间距不得小于 0.01 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要虽给出 36 段走线中心线坐标与 18 个焊盘外接矩形，但未提供 DRC 检查报告，且覆铜裁剪后的实际铜皮几何缺失，无法对全部走线边缘到异网焊盘边缘的间距做精确核对，故无法确认是否均不小于 0.01 mm。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：将全部 36 段走线与同层异网焊盘的外接矩形逐一比较（J1 通孔焊盘计入两层），以中心线到矩形的最短距离减去半线宽 0.127 mm，所得净距均大于 0.01 mm。最小值约为 0.036 mm，出现在顶层 VCC 斜线段 (17.780,13.549)→(17.378,13.952) 与 U1.6（SCL）焊盘的右…
- `minimax/minimax-m4` → `FAIL`（≠ 引擎，置信 high）：顶层存在不同网络走线交叉：SDA 走线 (17.943,14.424)→(13.217,14.424) 与 VCC 走线 (17.126,15.748)→(19.041,13.833) 均在层 1、线宽 0.254 mm，并在 (18.450,14.424) 相交，铜边缘重叠，间距小于 0.01 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要给出了全部 18 个焊盘的外接矩形和 36 段走线的坐标与线宽，可按同层逐段核算边缘净距：最接近的几处如 VCC 竖线 x=19.053 与 U1.5/U1.4 焊盘边缘约 0.21 mm、VCC 横线 y=13.952 与 U1 焊盘上缘约 0.17 mm、SDA 横线 y=14.424 与 U1 焊盘上缘约 …
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要4.7和4.8提供的焊盘与走线几何数据，经抽样计算（如SCL层1走线到R2.1 SDA焊盘、VCC层1走线到U1.5 SDA焊盘等），异网铜皮边缘间距均远大于0.01mm。例如SCL走线(13.217,4.953)到R2.1(SDA)焊盘边缘净距约0.68mm，VCC走线(14.605,12.760)到U1.…

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| C2-4 | `PASS` | 5 个 | deepseek/deepseek-chat: 板框范围为 X 0.000..29.997 mm、Y 0.000..19.990 mm，18 个焊盘中心坐标全部落在该…；zeoapi/gpt-6.2-astra: 矩形板框范围为 X=0.000～29.997 mm、Y=0.000～19.990 mm。全部 18 个焊盘中心的 X …；minimax/minimax-m4: 板框范围为 X=0.000..29.997 mm、Y=0.000..19.990 mm，摘要列出的全部18个焊盘中心坐…；moonshot/kimi-k3: 板框范围为 X 0.000..29.997 mm、Y 0.000..19.990 mm；摘要 4.7 列出的 18 个…；gemini/gemini-4-neon: 根据摘要4.6，板框范围为X: 0.000~29.997 mm, Y: 0.000~19.990 mm。检查摘要4.7… |
| C2-5 | `PASS` | 5 个 | deepseek/deepseek-chat: CPL 与 PCB 板上器件逐项一致：C1 为 24.13/10.16mm、B 层、90°，J1 为 5.08/10.…；zeoapi/gpt-6.2-astra: 逐项对照第 3 节 CPL 与第 4.1 节 PCB，5 个器件的坐标偏差均为 0 mm，满足 0.05 mm 容差。…；minimax/minimax-m4: 坐标文件中5个器件的坐标、层和旋转均与PCB实际数据一致，坐标误差为0 mm，满足0.05 mm容差。C1在两处均记录…；moonshot/kimi-k3: 坐标文件与 PCB 板上器件逐一对应且完全一致：C1 为 24.13/10.16、B 面、90°，J1 为 5.08/…；gemini/gemini-4-neon: 对比坐标文件（第3节）与PCB板上器件数据（第4.1节），所有5个器件（C1, J1, R1, R2, U1）的X/Y… |
| C2-8 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要中 PCB 解析统计明确给出总行 703、坏头 0、坏体 0，即解析失败记录为 0，满足 max_bad_reco…；zeoapi/gpt-6.2-astra: PCB1.epcb2 共解析 703 行，坏头和坏体均为 0，解析失败记录数为 0，满足 max_bad_record…；minimax/minimax-m4: PCB 解析统计明确显示“坏头 0，坏体 0”，即解析失败记录数为 0；LINE 29、VIA 6 等均为空体墓碑记录…；moonshot/kimi-k3: 摘要明确给出 PCB 解析统计：总行 703，坏头 0、坏体 0，解析失败记录数为 0，满足 max_bad_reco…；gemini/gemini-4-neon: 根据摘要第4节PCB解析统计，坏头（bad header）和坏体（bad body）数量均为0，即不存在解析失败记录。… |
| C3-1 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 摘要第4.4节明确只给出 GND 底层覆铜边框（GND_BOTTOM），第6节声明未提供覆铜裁剪后的实际铜皮几何，因此…；zeoapi/gpt-6.2-astra: 摘要仅给出底层 GND_BOTTOM 的铺铜边框，未提供裁剪后的实际铜皮几何。虽然 U1.1～U1.4、U1.7 各有…；minimax/minimax-m4: 网表显示 GND 有 7 个焊盘成员（C1.2、J1.4、U1.1～U1.4、U1.7），且 GND 仅列出 5 个过…；moonshot/kimi-k3: 摘要 4.4 明确标注覆铜只有边框「网络 GND，层 2，名称 GND_BOTTOM」，未给出裁剪后的实际铜皮几何，且…；gemini/gemini-4-neon: 断言要求确认GND铺铜是否连通7个焊盘，但摘要第6节明确指出未提供“覆铜裁剪后的实际铜皮几何”，仅提供了边框信息。由于… |
| DFM-01 | `PASS` | 5 个 | deepseek/deepseek-chat: 6 个过孔外径均为 0.610mm（半径 0.305mm），顶层丝印（L3）图元中心线最近点距各过孔中心均大于 0.3…；zeoapi/gpt-6.2-astra: 按摘要规定的中心线口径，52 条丝印图元与 6 个过孔的同面铜环之间，最小净距出现在 J1 顶层丝印 e18 与 SC…；minimax/minimax-m4: 6 个通孔均接触 TOP/BOTTOM，铜环半径为 0.305 mm；其坐标与 52 条同面丝印中心线核对后，最近的 …；moonshot/kimi-k3: 6 个过孔的外径均为 0.610 mm（半径 0.305 mm），最近一处丝印与过孔的关系是 J1 顶层丝印竖线 e1…；gemini/gemini-4-neon: 经核对，顶层丝印（L3）图元主要位于J1、R1、R2、U1的封装轮廓附近，底层丝印（L4）位于C1周围。所有6个过孔（… |
| DFM-04 | `PASS` | 5 个 | deepseek/deepseek-chat: J1 四个通孔焊盘（J1.1~J1.4）焊盘外接尺寸均为 1.700×1.700 mm、钻孔 1.050 mm，孔环宽…；zeoapi/gpt-6.2-astra: J1.1 至 J1.4 的通孔焊盘尺寸均为 1.700 × 1.700 mm，圆孔直径均为 1.050 mm。四者的设…；minimax/minimax-m4: J1.1～J1.4 均为多层通孔 ROUND 焊盘，外径 1.700 mm、孔径 1.050 mm，单侧孔环宽度为 (…；moonshot/kimi-k3: J1 的四个通孔焊盘（J1.1~J1.4）焊盘尺寸均为 1.700×1.700 mm，钻孔均为 1.050 mm，单边…；gemini/gemini-4-neon: 根据摘要4.7节，J1的四个通孔焊盘（J1.1-J1.4）均为圆形（ROUND），焊盘直径为1.700 mm，钻孔直径… |
| DFM-08 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要 4.7 焊盘几何显示 J1 的 4 个引脚（J1.1–J1.4）钻孔均为 1.050 mm、ROUND 通孔，落…；zeoapi/gpt-6.2-astra: 摘要 4.7 列明 J1.1 至 J1.4 均为圆形通孔，钻孔直径均为 1.050 mm。四个孔均落在 1.0–1.1…；minimax/minimax-m4: 摘要4.7焊盘几何显示 J1 的 4 个焊盘(J1.1~J1.4)钻孔孔径均为 1.050 mm（ROUND，多层通孔…；moonshot/kimi-k3: 摘要 4.7 焊盘几何显示 J1.1–J1.4 四个焊盘均为铜层 12 的 ROUND 通孔，钻孔孔径均为 1.050…；gemini/gemini-4-neon: 根据 PCB 焊盘几何数据（4.7节），J1 的引脚 J1.1、J1.2、J1.3、J1.4 均为通孔焊盘，其钻孔直径… |
| DFM-10 | `PASS` | 5 个 | deepseek/deepseek-chat: Gerber ZIP 共 15 个条目，均非空且最小为 PCB下单必读.txt 的 94 字节（>=32 字节）；所需…；zeoapi/gpt-6.2-astra: dfm-prod-min-gerber.zip 包含所需的 .GTL、.GBL、.GTS、.GBS 和 .DRL 五种…；minimax/minimax-m4: Gerber ZIP 共 15 个条目，相关 Gerber/钻孔文件均非空且不少于 32 字节；例如 Gerber_T…；moonshot/kimi-k3: Gerber 压缩包 15 个条目均远大于 32 字节（最小为 PCB下单必读.txt 94 字节，Gerber 条目…；gemini/gemini-4-neon: Gerber ZIP 内包含 .gtl (2283字节), .gbl (7729字节), .gts (1353字节),… |
| DFM-12 | `PASS` | 5 个 | deepseek/deepseek-chat: 6 个过孔外径均为 0.610 mm（焊环 0.152 mm），其中 5 个 GND 过孔位于 U1 的 GND 焊盘…；zeoapi/gpt-6.2-astra: 按接触铜层核对全部 6 个过孔与异网焊盘，铜环外缘到焊盘外接矩形的最小净距出现在 (15.875, 12.761) m…；minimax/minimax-m4: 摘要给出了全部6个过孔及18个焊盘的坐标和网络，可完成几何核算；其中外径0.610 mm的GND过孔位于(15.875…；moonshot/kimi-k3: 6 个过孔的外径均为 0.610 mm（铜环半径 0.305 mm），逐一与异网焊盘比对后，最近的一处是 GND 过孔…；gemini/gemini-4-neon: 根据摘要4.9，所有6个过孔的外径均为0.610 mm（半径0.305 mm）。经计算各过孔中心到最近异网焊盘中心的距… |
| DFM-15 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表网络为 GND、SCL、SDA、VCC 四个；4.11 铜图元网络清单中走线网络为 SCL/SDA/VCC、过孔网…；zeoapi/gpt-6.2-astra: 全部 36 段走线均归属网表中的网络：SCL 9 段、SDA 6 段、VCC 21 段，无空网络或网表外网络的走线。过…；minimax/minimax-m4: PCB铜图元网络清单仅包含走线网络SCL、SDA、VCC，过孔网络GND、SCL及铺铜网络GND；这四个网络均存在于网…；moonshot/kimi-k3: 铜图元网络清单（4.11）中走线为 SCL/SDA/VCC，过孔为 GND/SCL，铺铜为 GND，全部在网表 1.2…；gemini/gemini-4-neon: 根据摘要4.11，PCB铜图元（走线、过孔、铺铜）涉及的网络为SCL、SDA、VCC和GND。对照摘要1.2网表定义，… |
| DFM-18 | `PASS` | 5 个 | deepseek/deepseek-chat: 板框顶点为 (0,0)→(0,19.990)→(29.997,19.990)→(29.997,0)→(0,0)，首尾闭…；zeoapi/gpt-6.2-astra: 摘要 4.6 的板框顶点依次沿矩形四角排列，末点与起点同为 (0.000, 0.000)，因此板框闭合、无自交，且有 …；minimax/minimax-m4: 板框由 (0,0)、(0,19.990)、(29.997,19.990)、(29.997,0) 四个不同顶点构成矩形并…；moonshot/kimi-k3: 摘要 4.6 显示板框顶点为 (0,0)、(0,19.990)、(29.997,19.990)、(29.997,0)，…；gemini/gemini-4-neon: 根据摘要4.6节，板框顶点数为5（含闭合点，有效顶点4个），满足至少4顶点的条件；X范围0-29.997mm，Y范围0… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
