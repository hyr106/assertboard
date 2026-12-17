# 多模型交叉验证报告：dfm-prod-min

生成时间：2026-12-17T11:09:19
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：all
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 c46cf0e25daa6037）
提示词版本：crosscheck-blind-prompt/1（指纹 9fe9a68021d5）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 54 |
| 一致 consensus | 39 |
| 分歧 disputed | 15 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **15** |

## 升级为人工复核（分歧或不完整）

### C1-1 — 全部 18 个引脚的归属必须与意图一致

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：minimax/minimax-m4
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：网表与板上焊盘网络一致：U1 的 8=VCC、4/7/1/2/3=GND、5=SDA、6=SCL，J1 的 1=VCC、2=SDA、3=SCL、4=GND，R1 的 1=SDA/2=VCC，R2 的 1=SCL/2=VCC，C1 的 1=VCC/2=GND，18 个引脚归属全部与断言一致且无悬空引脚。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：网表与板上焊盘均显示：U1 的 1、2、3、4、7 脚属于 GND，5、6、8 脚分别属于 SDA、SCL、VCC；J1 的 1 至 4 脚依次属于 VCC、SDA、SCL、GND。R1 的 1、2 脚分别属于 SDA、VCC，R2 的 1、2 脚分别属于 SCL、VCC，C1 的 1、2 脚分别属于 VCC、GND…
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：网表与 PCB 焊盘网络均一致：U1.8=VCC、U1.5=SDA、U1.6=SCL、U1.1/2/3/4/7=GND，且 J1、R1、R2、C1 共 18 个引脚的连接也与断言所列一致。但摘要未提供 intent.md 的电气意图及 24C02 数据手册，无法判断这些归属是否与意图和引脚定义相符。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要中网表与 PCB 焊盘网络均显示 U1.1/2/3/4/7 为 GND、U1.5 为 SDA、U1.6 为 SCL、U1.8 为 VCC，J1.1-4 依次为 VCC/SDA/SCL/GND，R1.1/R1.2 为 SDA/VCC，R2.1/R2.2 为 SCL/VCC，C1.1/C1.2 为 VCC/GND，1…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：摘要 4.2 板上焊盘网络与断言中全部 18 个引脚归属逐项一致：U1.8=VCC、U1.4=GND、U1.5=SDA、U1.6=SCL、U1.1/2/3/7=GND，J1.1=VCC、J1.2=SDA、J1.3=SCL、J1.4=GND，R1.1=SDA、R1.2=VCC、R2.1=SCL、R2.2=VCC，C1.…

### C2-4 — 全部焊盘中心必须落在板框内

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框尺寸 29.997×19.990 mm 与 5 个器件的中心坐标（如 C1 24.130,10.160、J1 5.080,10.160），未提供 18 个焊盘各自的坐标或封装焊盘偏移，无法据此判断全部焊盘中心是否落在板框内。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框尺寸 29.997 × 19.990 mm 和器件位置，例如 J1 的器件坐标为（5.080, 10.160）mm。未给出 18 个焊盘各自的中心坐标及同一坐标系下的板框顶点，无法核实全部焊盘中心是否位于板框内。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框尺寸 29.997 × 19.990 mm，以及 C1、J1、R1、R2、U1 的器件坐标，未提供板框坐标原点或顶点，也未提供各器件 18 个焊盘的中心坐标。因此无法在 margin_mm=0 条件下判断全部焊盘中心是否落在板框内。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框 29.997×19.990 mm 及 5 个器件中心坐标（如 C1 24.130,10.160、R2 13.970,4.572），未给出 18 个焊盘的中心坐标或封装焊盘几何，无法精确判断全部焊盘中心是否均落在板框内。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要只给出板框总尺寸 29.997 × 19.990 mm 和 5 个器件的中心坐标（C1/J1/R1/R2/U1），未提供板框原点坐标及各器件焊盘相对器件中心的偏移量与焊盘几何，无法计算全部 18 个焊盘中心是否落在板框内。

### C2-5 — PCB 器件坐标/层/角度必须与坐标文件一致（含底层 90° 的 C1，用于证伪旋转与镜像假设）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：CPL 与 PCB 的 X/Y/层/封装对 5 个器件均一致（如 C1 24.13/10.16、B 面、C0603），但摘要中 PCB 板上器件表未给出旋转角度，无法核对 C1 的 90° 旋转，故无法确认坐标文件与 PCB 角度一致。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：五个器件的 PCB 坐标与 CPL 坐标偏差均为 0 mm，所在层也逐一对应。CPL 将 C1 标为底层 90°，将 J1、R1、R2、U1 标为顶层 0°，但 PCB 摘要未列出器件旋转角度，因此无法核实角度是否一致。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：PCB 中 C1、J1、R1、R2、U1 的坐标和层面分别与 CPL 文件一致，且 C1 在 CPL 中为 BOTTOM、90°。但摘要的板上器件表未提供 PCB 器件角度，无法验证 C1 的 90° 是否与 PCB 一致，故不能完成坐标/层/角度全项核对。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：坐标文件给出 C1 为 B 面 90°、其余器件为 T 面 0°，PCB 摘要中 C1 位于 BOTTOM、J1/R1/R2/U1 位于 TOP，且 X/Y 坐标与坐标文件一致；但 PCB 器件表未提供任何器件的旋转角度，无法核对 C1 的 90° 及各器件角度是否一致。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要中 PCB 板上器件表（4.1）仅提供各器件的 X/Y 坐标与面（层），未提供板上器件的旋转角度，因此无法对 C1 的 90° 旋转及各器件角度与坐标文件逐项核对。位置与层方面（如 C1=24.130/10.160/BOTTOM、U1=16.510/10.160/TOP 等）与 CPL 一致，但断言要求的角度一致…

### C2-8 — PCB 解析必须完整：不得有解析失败记录（墓碑记录不算失败）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：断言要求 PCB 解析不得有失败记录（墓碑记录除外），但摘要仅给出解析后的统计（器件 5 个、焊盘 18 个、走线 36 段、过孔 6 个）与文件头校验，未提供任何解析失败/墓碑记录清单或解析日志，无法确认是否存在失败记录。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：PCB1.epcb2 摘要列出已解析的 36 段走线和 6 个过孔，但未给出排除墓碑记录后的解析失败数，因此无法确认是否满足 max_bad_records=0。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 PCB1.epcb2 的解析统计（器件 5 个、焊盘 18 个、走线 36 段、过孔 6 个），未提供解析失败记录或逐条解析结果，无法确认失败记录数是否为 0。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅给出 PCB 解析后的统计量（器件 5 个、焊盘 18 个、走线 36 段、过孔 6 个），未提供解析失败记录数或墓碑记录清单，无法核对 max_bad_records=0；intent 提到的 29 条空 body LINE 与 6 条空 body VIA 是否全部为墓碑记录也无从确认。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅给出器件 5 个、焊盘 18 个、走线 36 段、过孔 6 个等解析结果统计，但未提供 PCB 解析过程的失败记录数或空 body LINE/VIA（墓碑记录）的具体数量，无法确认坏记录数为 0。

### C3-1 — GND 铺铜是否确实把 7 个 GND 焊盘连通，需人工确认

- 引擎判定：`UNVERIFIABLE`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要仅给出 GND 覆铜边框（层 2，GND_BOTTOM）及 GND 网络 7 个焊盘成员（C1.2、J1.4、U1.1/2/3/4/7）与 5 个过孔，并明确标注未提供覆铜裁剪后的实际铜皮几何，因此无法确认铺铜是否实际连通这 7 个 GND 焊盘，需人工在 EDA 或 Gerber 中核对。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（= 引擎，置信 high）：C1.2、J1.4、U1.1～U1.4 和 U1.7 共 7 个焊盘均标为 GND，但网络归属不能证明实际导通。摘要仅给出第 2 层 GND_BOTTOM 的覆铜边框和 5 个 GND 过孔，未提供裁剪后的铜皮几何，无法确认这 7 个焊盘是否通过铺铜连通。
- `minimax/minimax-m4` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要仅提供 GND 铺铜边框，且明确未提供裁剪后的实际铜皮几何；虽然 GND 有 7 个网络成员（C1.2、J1.4、U1.1/2/3/4/7）并存在 5 个过孔，但无法据此确认这些焊盘是否实际由底层铺铜连通。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要第 4.4 节仅给出 GND 覆铜边框（层 2，GND_BOTTOM），第 6 节明确标注未提供覆铜裁剪后的实际铜皮几何；GND 网络走线 0 段、仅 5 个过孔，7 个 GND 焊盘（C1.2、J1.4、U1.1/2/3/4/7）是否被铜皮实际连通无法从摘要判定，需按断言所述在 EDA 或 Gerber 中人工…
- `gemini/gemini-4-neon` → `PASS`（≠ 引擎，置信 high）：摘要 4.4 明确只提供 GND_BOTTOM 覆铜边框（层 2，网络 GND），并在第 6 节声明未提供裁剪后的实际铜皮几何，故无法从数据判定 7 个 GND 焊盘（C1.2、J1.4、U1.1/2/3/4/7）是否被铺铜连通。摘要还显示 GND 无走线、仅 5 个过孔，进一步说明连通性依赖铺铜，确实需要按断言所述…

### DFM-01 — 同面丝印图元不得压覆接触外层过孔铜环

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出丝印标记图元共 52 条、过孔 6 个（最小孔径 0.305 mm、最小焊环 0.152 mm）及器件坐标，但未提供任何丝印图元的具体坐标/形状，也未提供过孔坐标与所在面，无法判断丝印是否压覆外层过孔铜环。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出 52 条丝印图元及 6 个过孔（GND 5 个、SCL 1 个），但未提供各丝印图元的所在面与几何轮廓，也未提供各过孔的中心坐标。仅凭最小焊环 0.152 mm，无法判断在 margin_mm=0 时同面丝印是否与过孔铜环接触或重叠。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅说明TOP/BOTTOM各有丝印文件及“丝印标记图元: 52条”，并给出6个过孔的最小孔径0.305 mm、最小焊环0.152 mm，但未提供各过孔与同面丝印图元的坐标或压覆检查结果，无法进行0 mm边距的几何判定。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出丝印图元数量（52 条）与过孔数量（6 个）及最小孔径 0.305 mm、最小焊环 0.152 mm，未提供任何丝印图元坐标或过孔坐标/所在面，无法判断同面丝印是否压覆外层过孔铜环；且摘要明确未提供 DRC 报告。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出丝印图元共 52 条与过孔数量/几何摘要（最小孔径 0.305 mm、最小焊环 0.152 mm），但未提供各丝印图元的坐标与各过孔的坐标，无法判断丝印是否压覆过孔铜环。

### DFM-04 — J1 通孔焊盘最小孔环宽度不得小于 0.20 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔几何（最小孔径 0.305 mm、最小焊环 0.152 mm，共 6 个过孔），未提供 J1 通孔焊盘的孔径与焊盘外径尺寸，无法计算其孔环宽度是否不小于 0.20 mm。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要未给出 J1 的 1～4 号通孔焊盘的铜盘尺寸和孔径，无法核算其最小孔环宽度是否达到 0.20 mm。所列最小焊环 0.152 mm 仅适用于板上的 6 个过孔，不适用于 J1 焊盘。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出了6个过孔的最小孔径0.305 mm和最小焊环0.152 mm，以及J1的封装信息，但未提供J1各通孔焊盘的孔径与焊盘外径，无法计算其环形宽度并判断是否小于0.20 mm。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔几何（最小孔径 0.305 mm、最小焊环 0.152 mm，共 6 个过孔），未提供 J1（CONN-TH_4P-P2.50-XH2.54-4P）通孔焊盘的焊盘直径与钻孔直径，无法计算其孔环宽度是否≥0.20 mm。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要未提供 J1 通孔焊盘的焊盘尺寸与钻孔孔径（Drill 文件内容未解析列出），无法计算孔环宽度是否≥0.20 mm。摘要中仅有 J1 封装 CONN-TH_4P-P2.50-XH2.54-4P 及过孔几何（最小孔径0.305/最小焊环0.152 mm，属过孔而非J1焊盘），不足以判定。

### DFM-07 — I2C 的 SDA/SCL 走线长度差不得超过 5.0 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 SDA 走线 6 段、SCL 走线 9 段及线宽 10 mil、过孔数，未提供各段走线的坐标或长度数据，无法计算 SDA 与 SCL 的实际走线长度差是否超过 5.0 mm。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅列出 SDA 有 6 段走线、SCL 有 9 段走线，未给出各段长度、端点坐标或两网的走线总长。仅凭段数无法判断长度差是否超过 5.0 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 SDA、SCL 的走线段数（分别为 6 段、9 段）及焊盘网络，未提供各网络走线的实际长度或精确几何坐标，无法计算两者长度差是否不超过 5.0 mm。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 SCL 走线 9 段、SDA 走线 6 段及线宽 10 mil、过孔数（SCL 1 个、SDA 0 个），未提供任何走线长度或各段坐标数据，无法计算 SDA 与 SCL 的长度差是否不超过 5.0 mm。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 SDA 6 段走线、SCL 9 段走线及过孔数（SDA 0 个、SCL 1 个），但未提供各网络实际布线长度或走线几何坐标，无法计算两条网络（SDA/SCL）的长度差是否不超过 5.0 mm。NET_LENGTH_TOLERANCE 规则值为 1000 mm，也不能直接证明该断言成立。

### DFM-08 — J1 的 1.05 mm 通孔孔径须落在 1.0–1.1 mm 窗口（仅作显式指定位号通孔孔径窗口的历史回归；真实独立 M3 安装孔语义由 cases/mounting-holes-m3 覆盖）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 J1 的封装名 CONN-TH_4P-P2.50-XH2.54-4P 与坐标，未列出 J1 各通孔焊盘的钻孔孔径数值（仅给出过孔最小孔径 0.305 mm），无法核对 1.05 mm 是否落在 1.0–1.1 mm 窗口内。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出了 J1 的通孔封装 CONN-TH_4P-P2.50-XH2.54-4P，但未给出其焊盘孔径。0.305 mm 是板上 6 个过孔的最小孔径，不能用于确认 J1 至少有一个通孔落在 1.0–1.1 mm 窗口内。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅说明 J1 使用 CONN-TH_4P-P2.50-XH2.54-4P 插件封装，并给出 6 个过孔的最小孔径 0.305 mm，但未提供 J1 各焊盘的实际通孔孔径数据。无法确认是否存在 1.0–1.1 mm 孔径及其是否满足 1.05 mm 断言。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 J1 的封装 CONN-TH_4P-P2.50-XH2.54-4P、坐标 (5.080, 10.160) 及网络连接，未提供 J1 各通孔焊盘的钻孔孔径数据（仅给出过孔最小孔径 0.305 mm），Gerber 中 Drill_PTH_Through.DRL 内容也未解析，因此无法核对 J1 通孔孔径是否…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 J1 的封装 CONN-TH_4P-P2.50-XH2.54-4P、坐标与焊盘网络，未提供任何焊盘或钻孔的通孔孔径数据（过孔几何摘要仅涉及 6 个过孔，不含器件焊盘孔）。无法确认 J1 的 1.05 mm 通孔孔径是否落在 1.0–1.1 mm 窗口。

### DFM-10 — Gerber ZIP 内 Gerber/钻孔条目必须非空（>=32 字节）且至少含 .gtl/.gbl/.gts/.gbs/.drl

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅列出 Gerber ZIP 的 15 个条目名称（含 Gerber_TopLayer.GTL、Gerber_BottomLayer.GBL、Gerber_TopSolderMaskLayer.GTS、Gerber_BottomSolderMaskLayer.GBS、Drill_PTH_Through.DRL 等…
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：条目清单包含所需的 .GTL、.GBL、.GTS、.GBS 和 .DRL。摘要仅给出 dfm-prod-min-gerber.zip 的总大小为 23202 字节，未列出各条目的大小，无法确认每个 Gerber 和钻孔条目均至少为 32 字节。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要第5节确认压缩包含 Gerber_TopLayer.GTL、Gerber_BottomLayer.GBL、Gerber_TopSolderMaskLayer.GTS、Gerber_BottomSolderMaskLayer.GBS 及 Drill_PTH_Through.DRL，扩展名要求可满足；但摘要仅给出 Z…
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：Gerber 压缩包 15 个条目中确实包含 Gerber_TopLayer.GTL、Gerber_BottomLayer.GBL、Gerber_TopSolderMaskLayer.GTS、Gerber_BottomSolderMaskLayer.GBS 及 Drill_PTH_Through.DRL/Drill_…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出了 Gerber ZIP 的 15 个条目，包含断言要求的 .gtl、.gbl、.gts、.gbs 及两个 .drl 文件，扩展名要求满足；但摘要未提供每个条目的字节数，无法验证条目是否非空（>=32 字节）。

### DFM-12 — 过孔铜环边缘到异网焊盘边缘的间距不得小于 0.10 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔数量（6 个）、最小孔径 0.305 mm 与最小焊环 0.152 mm，未提供各过孔坐标、所属网络及与异网焊盘边缘的实际间距，且明确缺少 DRC 检查报告，无法核对 0.10 mm 间距要求。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出 GND 的 5 个过孔和 SCL 的 1 个过孔，但未给出各过孔的中心坐标、铜环外径及各焊盘的铜边界。最小焊环宽度 0.152 mm 并非过孔到异网焊盘的边缘间距，且未提供 DRC 报告，无法确认该间距是否均不小于 0.10 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅提供6个过孔及其网络分布、最小孔径0.305 mm和最小焊环0.152 mm，但未提供各过孔与异网焊盘的具体坐标、焊盘尺寸及边缘几何，无法计算过孔铜环边缘到异网焊盘边缘的实际间距是否满足0.10 mm。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔总数 6 个、最小孔径 0.305 mm、最小焊环 0.152 mm，未提供各过孔坐标、焊盘几何尺寸及异网间距数据，也未提供 DRC 报告，因此无法计算过孔铜环边缘到异网焊盘边缘的间距是否不小于 0.10 mm。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔数量、最小孔径 0.305 mm 和最小焊环 0.152 mm，未提供 6 个过孔的坐标及各焊盘的精确几何位置，无法计算过孔铜环边缘到异网焊盘边缘的间距；且摘要明确说明未提供 DRC 检查报告，故无法确认 0.10 mm 间距要求是否满足。

### DFM-13 — 任意两个钻孔的孔壁间距不得小于 0.90 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔数量（6 个）、最小孔径 0.305 mm 与最小焊环 0.152 mm，以及 J1 为插件封装，但未提供任何钻孔坐标或孔壁间距数据，也未提供 DRC 报告，无法核对任意两钻孔孔壁间距是否不小于 0.90 mm。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要给出 6 个过孔的最小孔径为 0.305 mm、J1 的引脚间距为 2.50 mm，但未列出各钻孔的孔心坐标及对应孔径。无法据此计算全板最小孔壁间距，也无 DRC 报告可核对 0.90 mm 限值。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 unknown）：摘要仅给出 J1 的4个通孔及6个过孔的数量、最小孔径0.305 mm，但未提供各钻孔的坐标、孔径明细和孔壁间距计算结果，无法核验任意两孔是否满足不小于0.90 mm；OTHER:otherClearance 的 holeClearance=11.811 也不能替代实际孔位几何检查。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔数量 6 个、最小孔径 0.305 mm、最小焊环 0.152 mm 及 J1 为插件封装，未提供任何钻孔坐标或孔间实际距离，无法计算任意两孔孔壁间距是否 ≥0.90 mm；PCB 规则中 OTHER:otherClearance 的 holeClearance=11.811 只是规则设定值，不能代表实…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出过孔数量与最小孔径/焊环统计（6 个过孔、最小孔径 0.305 mm），未提供任意两个钻孔（含 J1 插件孔与过孔）的实际坐标与孔径明细，无法计算孔壁间距。OTHER:otherClearance 中的 holeClearance=11.811 按 TRACK 规则说明源单位为 mil，约 0.30 mm，…

### DFM-15 — PCB 铜图元网络名必须存在于网表中，不得残留孤儿走线

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅给出各网络走线段数（GND 0 段、SCL 9 段、SDA 6 段、VCC 21 段）与过孔数，未列出每段走线/铜图元所携带的网络名，也未提供孤儿走线或未命名铜图元的清单，因此无法核对是否存在网表中不存在的网络名或残留孤儿走线。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：PCB 的 36 段走线全部归入网表中的 SCL（9 段）、SDA（6 段）和 VCC（21 段），无走线引用网表外的网络名。6 个过孔分别归入 GND（5 个）和 SCL（1 个），18 个焊盘的网络名及覆铜边框 GND_BOTTOM 的网络 GND 也均在网表中。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：网表仅含 GND、SCL、SDA、VCC 四个网络，PCB 中 36 段走线也全部归属这四个网络：GND 0 段、SCL 9 段、SDA 6 段、VCC 21 段；覆铜边框网络 GND 同样存在于网表，未见无网络名的孤儿铜图元。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：网表仅含 GND、SCL、SDA、VCC 四个网络，PCB 铜图元统计中走线 36 段（GND 0、SCL 9、SDA 6、VCC 21）与过孔 6 个（GND 5、SCL 1）全部归属这四个网络，未出现网表之外的网络名，也无未归属的孤儿走线；板上焊盘网络（如 C1.1=VCC、U1.5=SDA、J1.3=SCL）亦…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：PCB 铜图元归属网络仅有 GND、SCL、SDA、VCC 四种：走线 36 段按网络分解为 GND 0 段、SCL 9 段、SDA 6 段、VCC 21 段，过孔 6 个为 GND 5 个、SCL 1 个，覆铜边框亦为 GND，与网表 4 个网络（GND/SCL/SDA/VCC）完全一致，未出现孤儿走线或网表外网络。

### DFM-16 — 走线边缘到异网焊盘边缘的间距不得小于 0.01 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出走线段数、线宽（10 mil）与焊盘网络，未提供走线到异网焊盘的实际几何间距数据，且明确标注缺少 DRC 检查报告与覆铜裁剪后的实际铜皮几何，无法核对 0.01 mm 的最小间距要求。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要给出 SCL、SDA、VCC 走线的线宽均为 10 mil，但未给出各走线段的端点坐标及焊盘的实际铜边界，也未提供 DRC 检查报告，因此无法确定走线与异网焊盘的最小边缘间距是否达到 0.01 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 SCL、SDA、VCC 等网络的走线段数、线宽及器件中心坐标，未提供各走线与异网焊盘的具体几何坐标、焊盘尺寸和实际边缘间距。虽然 PCB 的 OTHER:otherClearance 规则中 deviceClearance、thru2SmdClearance、holeClearance 分别为 0、0、1…
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出各网络走线段数（如 VCC 21 段、SCL 9 段、SDA 6 段）、线宽 10 mil 及焊盘网络归属，未提供走线坐标、焊盘几何尺寸或 DRC 检查报告，且明确标注缺少 DRC 报告，因此无法计算走线边缘到异网焊盘边缘的实际间距是否不小于 0.01 mm。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅提供规则数值（如 SAFE 间距矩阵、TRACK 线宽）和走线段数统计，未提供各走线段与异网焊盘的实际几何坐标，也未提供 DRC 报告，无法计算走线边缘到异网焊盘边缘的最小间距是否≥0.01 mm。

### DFM-18 — 板框必须为闭合简单多边形（至少 4 顶点、面积 >=100 mm²、无自交）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅给出板框尺寸 29.997 × 19.990 mm（含弧段: 否），据此可推算面积约 599.6 mm² 满足 >=100 mm²，但未提供板框顶点数、是否闭合及是否自交的几何信息，无法确认其为至少 4 顶点的闭合简单多边形。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框尺寸 29.997 × 19.990 mm，并注明无弧段，未提供板框各边的端点坐标及连接关系。仅凭这些尺寸无法确认板框是否闭合且无自交、是否至少有 4 个顶点，也无法确定实际围成的面积是否达到 100 mm²。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出 PCB1.epcb2 的板框尺寸 29.997 × 19.990 mm 且不含弧段，未提供板框顶点、闭合状态及边段相交关系，无法确认是否至少 4 顶点、是否闭合简单多边形或无自交；也缺少 Gerber_BoardOutlineLayer.GKO 的具体轮廓数据。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：摘要给出板框尺寸 29.997 × 19.990 mm 且标注“含弧段: 否”，即矩形闭合轮廓，含 4 个顶点，面积约 599.6 mm²，满足 min_vertices=4 与 min_area_mm2=100 的要求。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：摘要第4节明确板框为 29.997 × 19.990 mm 的矩形（含弧段：否），面积约 599.6 mm²，远大于要求的 100 mm²，且矩形至少含 4 顶点、为闭合简单多边形。生产文件中亦有 Gerber_BoardOutlineLayer.GKO 板框文件佐证。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| C1-0 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表明确标注器件 5 个，BOM 与贴片坐标文件、PCB 板上器件表均列出 C1、J1、R1、R2、U1 共 5 个位…；zeoapi/gpt-6.2-astra: PCB 板上器件表恰好列出 U1、J1、R1、R2、C1，共 5 个；网表列出的位号和总数与之相同。；minimax/minimax-m4: 网表明确列出器件 5 个，分别为 C1、J1、R1、R2、U1；PCB 板上器件表及“器件 5 个”统计也一致。；moonshot/kimi-k3: 网表明确列出器件 5 个（C1、J1、R1、R2、U1），BOM 中 R1,R2 数量为 2 合计 5 个，PCB 板…；gemini/gemini-4-neon: 摘要中网表、BOM、贴片坐标与 PCB 板上器件均一致列出 5 个器件：C1、J1、R1、R2、U1，与断言的器件总数… |
| C1-2 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 1.3 节明确列出悬空引脚（net 为空）为“无”，且 4.2 节板上焊盘网络显示 C1、J1、R1、R2、U1…；zeoapi/gpt-6.2-astra: 网表第 1.3 节明确记录悬空引脚（net 为空）为“无”。PCB 焊盘网络表也列明，C1、J1、R1、R2、U1 的…；minimax/minimax-m4: 网表“悬空引脚（net 为空）”明确标注为“无”，且 PCB 焊盘网络中 C1、J1、R1、R2、U1 的全部引脚均已…；moonshot/kimi-k3: 网表第 1.3 节明确列出悬空引脚（net 为空）为「无」，且 5 个器件的全部 18 个引脚均归属 GND/SCL/…；gemini/gemini-4-neon: 网表明确列出悬空引脚为「无」，且 4.2 节显示全部 18 个焊盘（C1.1/C1.2、J1.1-J1.4、R1.1/… |
| C1-3a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与BOM均显示R1的Value为4.7kΩ（型号0603WAF4701T5E），且R1.1接SDA、R1.2接VC…；zeoapi/gpt-6.2-astra: 网表器件属性明确显示 R1 的 Value=4.7kΩ，且 R1.1 连接 SDA、R1.2 连接 VCC，符合 SD…；minimax/minimax-m4: 网表器件属性明确记录 R1 Value=4.7kΩ，BOM 也列出 R1 的值为 4.7kΩ；且 R1.1 连接 SD…；moonshot/kimi-k3: 网表与 BOM 均显示 R1 的 Value=4.7kΩ（型号 0603WAF4701T5E，封装 0603），且网络…；gemini/gemini-4-neon: 网表与 BOM 均显示 R1 Value=4.7kΩ（型号 0603WAF4701T5E），且 R1.1 接 SDA、… |
| C1-3b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与 BOM 均显示 R2 的 Value=4.7kΩ（型号 0603WAF4701T5E），且网络成员中 R2.1…；zeoapi/gpt-6.2-astra: 网表和 BOM 均将 R2 的阻值标为 4.7kΩ。R2.1 接 SCL，R2.2 接 VCC，确认 R2 是 SCL…；minimax/minimax-m4: 网表器件属性明确标注 R2 的 Value=4.7kΩ、封装为 0603，且 BOM 中 R1、R2 均为 4.7kΩ…；moonshot/kimi-k3: 网表与 BOM 均显示 R2 的 Value=4.7kΩ（型号 0603WAF4701T5E，封装 0603），且网络…；gemini/gemini-4-neon: 网表与 BOM 均显示 R2 Value=4.7kΩ（型号 0603WAF4701T5E），且 R2.1 接 SCL、… |
| C1-3c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性与 BOM 均显示 C1 的 Value=100nF（型号 CC0603KRX7R9BB104，封装 06…；zeoapi/gpt-6.2-astra: 网表器件属性与 BOM 均将 C1 的标称容值列为 100nF，与断言要求一致。；minimax/minimax-m4: 网表器件属性与 BOM 均明确记录 C1 的值为 100nF，型号为 CC0603KRX7R9BB104；且 C1.1…；moonshot/kimi-k3: 网表器件属性中 C1 的 Value=100nF（型号 CC0603KRX7R9BB104，封装 0603），BOM …；gemini/gemini-4-neon: 网表器件属性与 BOM 均显示 C1 Value=100nF（型号 CC0603KRX7R9BB104，0603 封装… |
| C1-4a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性中 U1 的库封装为 SOIC-8，BOM 与贴片坐标文件中 U1 封装为 SOIC-8_L4.9-W3.…；zeoapi/gpt-6.2-astra: PCB 实际分配给 U1 的封装为 SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL，网表也将 U1 的…；minimax/minimax-m4: 原始数据中 U1 的库封装明确为 SOIC-8，且 BOM、贴片坐标文件及 PCB 实际分配封装均为 SOIC-8_L…；moonshot/kimi-k3: 网表器件属性中 U1 的库封装为 SOIC-8（型号 24C02CT-I/SN，立创编号 C2061172），BOM …；gemini/gemini-4-neon: 摘要中 U1（型号 24C02CT-I/SN）在器件库属性、BOM、贴片坐标及 PCB 板上器件中封装均标注为 SOI… |
| C1-4b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性中 R1、R2 的库封装均为 0603，BOM 中 R1,R2 封装为 R0603，CPL 与 PCB 板…；zeoapi/gpt-6.2-astra: PCB 实际分配给 R1 和 R2 的封装均为 R0603，网表中两者的库封装也均为 0603，符合断言要求。；minimax/minimax-m4: 器件库属性显示 R1 和 R2 的库封装均为 0603，BOM、贴片坐标文件及 PCB 板上封装也均标记为 R0603。；moonshot/kimi-k3: 网表中 R1、R2 的库封装均为 0603（型号 0603WAF4701T5E，立创编号 C23162），BOM 中封…；gemini/gemini-4-neon: 摘要中 R1、R2 在网表库封装、BOM 封装（R0603）、贴片坐标文件及 PCB 板上封装均为 0603（R060… |
| C1-4c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性中 C1 的库封装为 0603，BOM 中 C1 封装为 C0603，贴片坐标文件与 PCB 板上封装（B…；zeoapi/gpt-6.2-astra: PCB 实际分配给 C1 的封装为 C0603，网表中 C1 的库封装也明确标为 0603，符合断言要求。；minimax/minimax-m4: 摘要多处明确表明 C1 为 0603 封装：网表器件属性记录“库封装=0603”，BOM 记录“C0603”，贴片坐标…；moonshot/kimi-k3: 网表器件属性中 C1 的库封装为 0603，BOM 与贴片坐标文件中 C1 封装均为 C0603，PCB 板上实际分配…；gemini/gemini-4-neon: 摘要显示 C1 库封装=0603，BOM 封装为 C0603，PCB 板上封装为 C0603，三处一致，型号 CC06… |
| C1-5a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性与 BOM 中 U1 的立创编号均为 C2061172，与断言要求一致。；zeoapi/gpt-6.2-astra: 网表器件属性明确显示 U1 的立创编号为 C2061172，BOM 中 U1 的立创编号也为 C2061172，与断言…；minimax/minimax-m4: 网表器件属性明确记载 U1 的立创编号为 C2061172，BOM 中 U1 的立创编号同样为 C2061172，与断…；moonshot/kimi-k3: 网表器件属性中 U1 的立创编号为 C2061172，BOM 中 U1 的立创编号同样为 C2061172，与断言要求…；gemini/gemini-4-neon: 网表器件属性与 BOM 中 U1 的立创编号均为 C2061172，与断言要求一致。 |
| C1-5b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性中 R1 的立创编号为 C23162，BOM 中 R1,R2 行的立创编号亦为 C23162，与断言要求一…；zeoapi/gpt-6.2-astra: 网表中 R1 的立创编号为 C23162，BOM 中 R1、R2 合并条目的立创编号也是 C23162，与断言一致。；minimax/minimax-m4: 器件库属性明确记录 R1 的立创编号为 C23162，BOM 中合并项“R1,R2”的立创编号同样为 C23162，足…；moonshot/kimi-k3: 网表器件属性中 R1 的立创编号为 C23162（型号 0603WAF4701T5E，封装 0603），BOM 中 R…；gemini/gemini-4-neon: 摘要中 R1 的立创编号在网表器件属性和 BOM 中均为 C23162，与断言一致。 |
| C1-5c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性中 C1 的立创编号为 C14663，BOM 表中 C1 行的立创编号同样为 C14663，两处一致，断言…；zeoapi/gpt-6.2-astra: 网表器件属性与 BOM 均将 C1 的立创编号列为 C14663，与断言要求一致。；minimax/minimax-m4: 网表器件属性与BOM均明确记录C1的立创编号为C14663，型号为CC0603KRX7R9BB104，与断言要求一致。；moonshot/kimi-k3: 网表器件属性中 C1 的立创编号为 C14663，BOM 中 C1 的立创编号同样为 C14663，与断言要求一致。；gemini/gemini-4-neon: 摘要中器件库属性与 BOM 均显示 C1 的立创编号为 C14663，与断言要求一致。 |
| C1-5d | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与BOM中全部5个器件均标注了立创编号：C1=C14663、J1=C920792、R1/R2=C23162、U1=…；zeoapi/gpt-6.2-astra: 网表与 BOM 均列出了板上全部 5 个器件的立创编号：C1 为 C14663，J1 为 C920792，R1 和 R…；minimax/minimax-m4: 摘要中的全部 5 个器件均具备立创编号：C1=C14663、J1=C920792、R1/R2=C23162、U1=C2…；moonshot/kimi-k3: 摘要中 5 个器件 C1、J1、R1、R2、U1 均具备立创编号（C14663、C920792、C23162、C231…；gemini/gemini-4-neon: 摘要中全部 5 个器件（C1=C14663、J1=C920792、R1/R2=C23162、U1=C2061172）在… |
| C1-6 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 1.2 节明确列出 GND 网络共 7 个成员（C1.2、J1.4、U1.1、U1.2、U1.3、U1.4、U1…；zeoapi/gpt-6.2-astra: 网表明确列出 GND 网络有 7 个成员：C1.2、J1.4、U1.1、U1.2、U1.3、U1.4、U1.7，且 P…；minimax/minimax-m4: 网表明确列出 GND 网络共有 7 个成员：C1.2、J1.4、U1.1、U1.2、U1.3、U1.4、U1.7，成员…；moonshot/kimi-k3: 网表明确列出 GND 网络有 7 个成员（C1.2、J1.4、U1.1、U1.2、U1.3、U1.4、U1.7），PC…；gemini/gemini-4-neon: 网表明确列出 GND 网络（7 个成员）: C1.2, J1.4, U1.1, U1.2, U1.3, U1.4, U… |
| C1-7a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 SDA 网络包含 R1.1，而 R1.2 属于 VCC 网络，R1 阻值为 4.7kΩ，即 …；zeoapi/gpt-6.2-astra: 网表与板上焊盘网络均显示 R1.1 接 SDA、R1.2 接 VCC，因此 SDA 经 4.7 kΩ 电阻 R1 上拉…；minimax/minimax-m4: 网表与板上焊盘网络均显示 R1.1 连接 SDA、R1.2 连接 VCC；R1 值为 4.7kΩ，因此 SDA 经电阻…；moonshot/kimi-k3: 网表显示 SDA 网络成员为 J1.2、R1.1、U1.5，而 R1 的另一引脚 R1.2 属于 VCC 网络（VCC…；gemini/gemini-4-neon: 网表与 PCB 焊盘网络均显示 SDA 经 R1（4.7kΩ）连接 VCC：R1.1=SDA，R1.2=VCC，满足 … |
| C1-7b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表中 SCL 网络成员为 J1.3、R2.1、U1.6，而 R2.2 属于 VCC 网络，且 R2 阻值为 4.7k…；zeoapi/gpt-6.2-astra: 网表显示 SCL 网络连接 J1.3、U1.6 和 R2.1，R2 的另一端 R2.2 连接 VCC；R2 阻值为 4…；minimax/minimax-m4: 网表与板上焊盘网络均显示 SCL 经 R2.1 连接至 R2.2，而 R2.2 连接 VCC，构成 SCL—R2（4.…；moonshot/kimi-k3: 网表显示 SCL 网络成员为 J1.3、R2.1、U1.6，而 R2 的另一端 R2.2 属于 VCC 网络，且 R2…；gemini/gemini-4-neon: 网表与 PCB 焊盘网络均显示 R2.1 接 SCL、R2.2 接 VCC，即 SCL 经电阻 R2（4.7kΩ，06… |
| C1-7c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 C1.1 接 VCC、C1.2 接 GND，且 C1 为 100nF 0603 电容，构成 …；zeoapi/gpt-6.2-astra: 网表与 PCB 焊盘网络均显示 C1.1 接 VCC、C1.2 接 GND，因此 100 nF 电容 C1 跨接在 V…；minimax/minimax-m4: 网表与PCB焊盘网络均明确显示：去耦电容C1的1脚连接VCC、2脚连接GND，C1值为100nF。因此VCC与GND之…；moonshot/kimi-k3: 网表与板上焊盘网络均显示 C1 的 1 脚接 VCC、2 脚接 GND，且 C1 为 100nF（0603，CC060…；gemini/gemini-4-neon: 网表与板上焊盘网络均显示 C1.1 接 VCC、C1.2 接 GND，C1 为 100nF 电容（C0603），即 V… |
| C1-7d | `PASS` | 5 个 | deepseek/deepseek-chat: 网表中 SDA 仅含 J1.2、R1.1、U1.5，SCL 仅含 J1.3、R2.1、U1.6，两网络无共同成员；R1…；zeoapi/gpt-6.2-astra: 网表中 SDA 与 SCL 是不同网络，分别经 R1、R2（均为 4.7 kΩ）上拉至 VCC。C1 仅连接 VCC …；minimax/minimax-m4: SDA仅连接J1.2、R1.1、U1.5，SCL仅连接J1.3、R2.1、U1.6；两者经R1、R2上拉后均止于被排除…；moonshot/kimi-k3: 网表中 SDA（J1.2、R1.1、U1.5）与 SCL（J1.3、R2.1、U1.6）为两个独立网络，无共同成员；R…；gemini/gemini-4-neon: 网表与板上焊盘网络均显示 SDA（J1.2, R1.1, U1.5）与 SCL（J1.3, R2.1, U1.6）为两… |
| C1-8a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件为 C1、J1、R1、R2、U1 共 5 个，BOM 位号为 C1、J1、R1/R2（数量 2）、U1，合计同…；zeoapi/gpt-6.2-astra: 将 BOM 中数量为 2 的 R1、R2 合并行按位号展开后，BOM 与网表均包含且仅包含 C1、J1、R1、R2、U…；minimax/minimax-m4: 网表器件集合为 C1、J1、R1、R2、U1，共5个；BOM 位号同样为 C1、J1、R1、R2、U1，其中 R1、R…；moonshot/kimi-k3: 网表器件为 C1、J1、R1、R2、U1 共 5 个，BOM 位号为 C1、J1、R1,R2、U1（数量 2），两者器…；gemini/gemini-4-neon: 网表器件 C1/J1/R1/R2/U1 共 5 个，BOM 覆盖 C1、J1、R1,R2（数量2）、U1，位号集合与数… |
| C1-8b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件为 C1、J1、R1、R2、U1 共 5 个，贴片坐标文件同样列出 C1、J1、R1、R2、U1 共 5 个，…；zeoapi/gpt-6.2-astra: 坐标文件与网表均列出且仅列出 C1、J1、R1、R2、U1 五个位号，器件集合一致。；minimax/minimax-m4: 网表器件集合为 C1、J1、R1、R2、U1，共 5 个；坐标文件 dfm-prod-min-cpl.xlsx 也包含…；moonshot/kimi-k3: 网表器件为 C1、J1、R1、R2、U1 共 5 个，贴片坐标文件（CPL）同样列出 C1、J1、R1、R2、U1 共…；gemini/gemini-4-neon: 网表器件为 C1、J1、R1、R2、U1 共 5 个，坐标文件（cpl.xlsx）中的位号集合与之一致，封装也一一对应… |
| C1-8c | `PASS` | 5 个 | deepseek/deepseek-chat: BOM 中 C1 封装 C0603、R1/R2 封装 R0603、U1 封装 SOIC-8_L4.9-W3.9-P1.…；zeoapi/gpt-6.2-astra: BOM 中 R1、R2 的 R0603 和 C1 的 C0603 均与各自网表标注的 0603 封装一致，R、C 前缀…；minimax/minimax-m4: 网表中 C1、R1、R2 的库封装为 0603，U1 为 SOIC-8；BOM 中对应为 C0603、R0603 和 …；moonshot/kimi-k3: 网表库封装 C1/R1/R2 为 0603、U1 为 SOIC-8，BOM 对应为 C0603、R0603 与 SOI…；gemini/gemini-4-neon: 逐项比对：C1 网表库封装 0603 与 BOM 封装 C0603 为同一 0603 封装；R1/R2 网表 0603… |
| C1-9a | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节显示 dfm-prod-min-gerber.zip 存在，大小 23202 字节（≥1024），文件头 Z…；zeoapi/gpt-6.2-astra: dfm-prod-min-gerber.zip 已列入生产文件，ZIP 魔数正常，大小为 23202 字节，超过 10…；minimax/minimax-m4: 生产文件摘要显示 dfm-prod-min-gerber.zip 存在且大小为 23202 字节，文件头校验为 ZIP…；moonshot/kimi-k3: 摘要第5节显示 dfm-prod-min-gerber.zip 存在且大小为 23202 字节（≥1024），文件头 …；gemini/gemini-4-neon: 摘要第5节显示 dfm-prod-min-gerber.zip 存在且为23202字节（>1024），ZIP魔数正常，… |
| C1-9b | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节显示 dfm-prod-min-netlist.net 存在，大小 11805 字节（≥1024），文件头校…；zeoapi/gpt-6.2-astra: 生产文件表列有 dfm-prod-min-netlist.net，大小为 11805 字节，超过 1024 字节的最低…；minimax/minimax-m4: 生产文件表明确列出 dfm-prod-min-netlist.net，大小为 11805 字节，超过要求的 1024 …；moonshot/kimi-k3: 摘要第5节生产文件表显示 dfm-prod-min-netlist.net 存在，大小 11805 字节（≥1024）…；gemini/gemini-4-neon: 摘要第5节显示 dfm-prod-min-netlist.net 存在，大小 11805 字节 ≥ 1024，文件头校… |
| C2-0 | `PASS` | 5 个 | deepseek/deepseek-chat: PCB 摘要给出板框为 29.997 × 19.990 mm，与断言要求的 30×20mm 偏差分别为 0.003mm…；zeoapi/gpt-6.2-astra: PCB1.epcb2 的板框为 29.997 × 19.990 mm，与目标 30 × 20 mm 相比，宽度和高度的…；minimax/minimax-m4: PCB1.epcb2 的板框尺寸为 29.997 × 19.990 mm，与目标 30 × 20 mm 的偏差分别为 …；moonshot/kimi-k3: PCB 文件解析出的板框为 29.997 × 19.990 mm，与断言要求的 30 × 20 mm 相比，宽度偏差 …；gemini/gemini-4-neon: 摘要第4节明确给出板框为 29.997 × 19.990 mm，与断言要求的 30×20mm 偏差分别为 0.003m… |
| C2-1 | `PASS` | 5 个 | deepseek/deepseek-chat: PCB 摘要明确列出铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，且 Gerber 仅含 TopLa…；zeoapi/gpt-6.2-astra: PCB1.epcb2 仅启用 TOP 和 BOTTOM 两个铜层（layer_ids 为 [1, 2]），符合双面板要…；minimax/minimax-m4: PCB1.epcb2 明确列出铜层 TOP、BOTTOM，启用铜层 ID 为 [1, 2]；生产文件也包含 Gerbe…；moonshot/kimi-k3: PCB 摘要明确列出铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，且 Gerber 仅含 TopLa…；gemini/gemini-4-neon: PCB 摘要明确铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，无内层；Gerber 文件清单也仅含 … |
| C2-2 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与 PCB 焊盘网络逐脚一致：GND 为 C1.2、J1.4、U1.1/2/3/4/7，SCL 为 J1.3、R2…；zeoapi/gpt-6.2-astra: 逐脚比对 §1.2 的网表成员与 §4.2 的 PCB 焊盘网络，C1、J1、R1、R2、U1 的全部 18 个焊盘均…；minimax/minimax-m4: PCB 板上焊盘网络与网表逐脚一致：C1.1=C1.2 对应 VCC/GND，J1.1～J1.4 对应 VCC/SDA…；moonshot/kimi-k3: 网表与 PCB 焊盘网络逐脚一致：C1.1=VCC/C1.2=GND、J1.1~4=VCC/SDA/SCL/GND、R…；gemini/gemini-4-neon: 逐脚比对：网表 1.2 中 GND(C1.2,J1.4,U1.1/2/3/4/7)、SCL(J1.3,R2.1,U1.… |
| C2-3 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 摘要显示 GND 网络走线 0 段、仅 5 个过孔，且覆铜只给出 GND_BOTTOM 边框而未提供裁剪后的实际铜皮几…；zeoapi/gpt-6.2-astra: PCB 摘要显示 GND 无走线、使用 5 个过孔并存在 BOTTOM 层 GND_BOTTOM 覆铜边框，但明确未提…；minimax/minimax-m4: GND 包含 C1.2、J1.4、U1.1/2/3/4/7 等 7 个成员，摘要仅显示 GND 有 5 个过孔、0 段…；moonshot/kimi-k3: GND 网络走线 0 段、仅 5 个过孔，覆铜只给出 GND_BOTTOM 边框而未提供裁剪后的实际铜皮几何，无法确认…；gemini/gemini-4-neon: 摘要显示 GND 网络走线 0 段（仅 5 个过孔），依靠底层覆铜 GND_BOTTOM 连通，但摘要明确只给出覆铜边… |
| C2-6 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要中 TRACK 规则 copperThickness1oz 的 stroMin 为 5 mil（0.127 mm）…；zeoapi/gpt-6.2-astra: SCL 的 9 段、SDA 的 6 段和 VCC 的 21 段合计为全部 36 段走线，线宽均为 10 mil（0.2…；minimax/minimax-m4: 摘要显示各网络走线宽度均为10 mil：SCL走线9段、SDA走线6段、VCC走线21段，均不低于项目默认TRACK规…；moonshot/kimi-k3: PCB 的 TRACK 规则 copperThickness1oz 下限为 5 mil（0.127 mm），而摘要 4…；gemini/gemini-4-neon: TRACK 规则下限为 5mil（0.127mm），摘要 4.3 显示 SCL/SDA/VCC 全部走线线宽均为 10… |
| C2-7 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要给出过孔几何：最小孔径 0.305 mm、最小焊环 0.152 mm（6 个过孔），故最小外径为 0.305+2×…；zeoapi/gpt-6.2-astra: 全部 6 个过孔的最小孔径为 0.305 mm，高于 0.2 mm 的孔径下限。最小焊环宽度为 0.152 mm，因此…；minimax/minimax-m4: PCB 摘要显示 6 个过孔的最小孔径为 0.305 mm，高于下限 0.2 mm；最小焊环为 0.152 mm，对应…；moonshot/kimi-k3: 摘要给出 6 个过孔的最小孔径为 0.305 mm、最小焊环为 0.152 mm，对应最小外径约 0.609 mm，均…；gemini/gemini-4-neon: 摘要4节给出过孔几何：最小孔径0.305 mm ≥ 工艺下限0.2 mm；最小焊环0.152 mm意味着最小外径约为0… |
| C2-9 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要 4.1 节「板上器件」明确给出 U1 的板上封装为 SOIC-8_L4.9-W3.9-P1.27-LS6.0-B…；zeoapi/gpt-6.2-astra: PCB 实际分配的板上封装表明确显示 U1 的板上封装为 SOIC-8_L4.9-W3.9-P1.27-LS6.0-B…；minimax/minimax-m4: PCB 实际器件表明确列出 U1 位于 TOP 面、坐标 (16.510, 10.160)，板上封装为“SOIC-8_…；moonshot/kimi-k3: 摘要 4.1 节「板上器件」表显示 U1 的板上封装为 SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL…；gemini/gemini-4-neon: PCB 板上器件表中 U1 实际分配的板上封装为 SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL，属于… |
| C3-0 | `UNVERIFIABLE` | 5 个 | deepseek/deepseek-chat: 摘要仅给出 R1/R2 为 4.7kΩ 且分别上拉 SDA/SCL 至 VCC，未提供总线电容、走线长度、I2C 速率…；zeoapi/gpt-6.2-astra: R1、R2 均为 4.7 kΩ，分别将 SDA、SCL 上拉至 VCC。摘要未给出两条总线的实际电容、I²C 工作速率…；minimax/minimax-m4: 摘要仅确认 R1、R2 均为 4.7kΩ 并分别上拉 SDA、SCL，且 C1 的 100nF 是 VCC-GND 去…；moonshot/kimi-k3: 摘要仅能确认 R1、R2 为 4.7kΩ 且分别将 SDA、SCL 上拉至 VCC（U1.5/U1.6 与 J1.2/…；gemini/gemini-4-neon: 摘要仅有 R1/R2=4.7kΩ 上拉至 VCC、SCL/SDA 网络连接关系及走线段数/线宽，未提供 VCC 电压、… |
| DFM-02 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 VCC 网络成员为 C1.1、J1.1、R1.2、R2.2、U1.8，与断言要求的五个引脚完全一致；PCB 焊盘…；zeoapi/gpt-6.2-astra: 网表第 1.2 节将 C1.1、R1.2、R2.2、U1.8 和 J1.1 全部列为 VCC 网络成员，第 4.2 节…；minimax/minimax-m4: 网表与板上焊盘网络均明确显示 C1.1、R1.2、R2.2、U1.8、J1.1 属于同一 VCC 网络。；moonshot/kimi-k3: 网表 VCC 网络成员为 C1.1、J1.1、R1.2、R2.2、U1.8，与断言要求的五个引脚完全一致；PCB 焊盘…；gemini/gemini-4-neon: 网表显示 VCC 网络成员为 C1.1、J1.1、R1.2、R2.2、U1.8，与断言要求的引脚完全一致；PCB 焊盘… |
| DFM-03 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件位号为 C1、J1、R1、R2、U1，均非空、不含 ?、格式合法且互不重复，BOM 与贴片坐标文件中的位号也一…；zeoapi/gpt-6.2-astra: 网表中全部 5 个器件的位号为 C1、J1、R1、R2、U1，均非空、不含问号，符合字母前缀加数字序号的格式，且互不重…；minimax/minimax-m4: 网表共列出5个器件位号：C1、J1、R1、R2、U1，均非空、不含“?”，且格式均为字母前缀加数字；各器件在网表、BO…；moonshot/kimi-k3: 网表共 5 个器件，位号为 C1、J1、R1、R2、U1，均非空、不含“?”、符合字母加数字的合法格式且互不重复；BO…；gemini/gemini-4-neon: 摘要中网表、BOM、CPL 与 PCB 的位号均为 C1、J1、R1、R2、U1，共 5 个，非空、不含 ?、格式合法… |
| DFM-05 | `PASS` | 5 个 | deepseek/deepseek-chat: CPL 表共 5 行，位号分别为 C1、J1、R1、R2、U1，均非空且互不重复，与 BOM 及 PCB 板上器件位号…；zeoapi/gpt-6.2-astra: 贴片坐标文件 dfm-prod-min-cpl.xlsx 的五行位号分别为 C1、J1、R1、R2、U1，均非空且各出…；minimax/minimax-m4: 贴片坐标文件 dfm-prod-min-cpl.xlsx 中列出的位号为 C1、J1、R1、R2、U1，均非空且无重复…；moonshot/kimi-k3: 贴片坐标文件 dfm-prod-min-cpl.xlsx 共 5 行，位号分别为 C1、J1、R1、R2、U1，均非空…；gemini/gemini-4-neon: CPL 文件包含 C1、J1、R1、R2、U1 共 5 行，位号均非空且互不重复，与网表和 BOM 中的 5 个器件一… |
| DFM-06 | `PASS` | 5 个 | deepseek/deepseek-chat: BOM 中全部 4 个物料行（C1、J1、R1/R2、U1）均填写了有效立创编号 C14663、C920792、C23…；zeoapi/gpt-6.2-astra: BOM 的全部 4 个物料行均已填写立创编号：C1 为 C14663，J1 为 C920792，R1、R2 合并行为 …；minimax/minimax-m4: BOM 中 C1、J1、R1/R2、U1 各物料行均未标记为 DNP，且分别给出了立创编号 C14663、C92079…；moonshot/kimi-k3: BOM 共 4 行物料（C1、J1、R1/R2、U1），每行均给出立创编号 C14663、C920792、C23162…；gemini/gemini-4-neon: BOM 中全部 4 行非 DNP 物料（C1、J1、R1/R2、U1）均填有立创编号（C14663、C920792、C… |
| DFM-09 | `PASS` | 5 个 | deepseek/deepseek-chat: BOM 中 C1、J1、R1/R2、U1 均未标注 DNP，且 CPL 中的 5 个位号与 BOM 完全一致，不存在 …；zeoapi/gpt-6.2-astra: CPL 中仅列有 C1、J1、R1、R2、U1，这五个位号在 BOM 中均未标记为 DNP。；minimax/minimax-m4: BOM 表中 C1、J1、R1、R2、U1 均未标记为 DNP；CPL 仅包含这些位号，因此不存在 BOM 标记为 D…；moonshot/kimi-k3: BOM 中 5 个位号 C1、J1、R1、R2、U1 均无 DNP 标记（BOM 表无 DNP 字段，数量与位号一一对…；gemini/gemini-4-neon: BOM 中列出的位号 C1、J1、R1、R2、U1 均无任何 DNP/不贴装标记，CPL 中的位号 C1、J1、R1、… |
| DFM-11 | `PASS` | 5 个 | deepseek/deepseek-chat: R/C 器件共 3 个：C1 的 Value=100nF、R1 与 R2 的 Value=4.7kΩ，均为可解析的有效…；zeoapi/gpt-6.2-astra: 摘要显示 C1 的 Value=100nF，R1 和 R2 的 Value=4.7kΩ，均为可解析的有效电容或电阻标称…；minimax/minimax-m4: 摘要中所有 R/C 器件（prefixes R、C）的 Value 均非空且为有效标称值：C1=100nF，R1=4.…；moonshot/kimi-k3: 摘要中前缀为 R/C 的器件共 3 个：C1 的 Value=100nF、R1 与 R2 的 Value=4.7kΩ，…；gemini/gemini-4-neon: 工程中 R/C 器件仅 C1、R1、R2，其 Value 分别为 100nF、4.7kΩ、4.7kΩ，均可解析为有效标… |
| DFM-14 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要 4.3 节列出全部走线网络：SCL 9 段、SDA 6 段、VCC 21 段，线宽均为 10 mil（0.254…；zeoapi/gpt-6.2-astra: 全板 36 段走线中，SCL 有 9 段、SDA 有 6 段、VCC 有 21 段，GND 无走线。全部走线的线宽均为…；minimax/minimax-m4: PCB1.epcb2 中 SCL 的 9 段、SDA 的 6 段及 VCC 的 21 段走线线宽均为 10 mil，即…；moonshot/kimi-k3: 摘要 4.3 节显示全板走线仅存在于 SCL（9 段）、SDA（6 段）、VCC（21 段），线宽均为 10 mil，…；gemini/gemini-4-neon: 摘要4.3显示全板实际走线仅SCL(9段)、SDA(6段)、VCC(21段)，线宽均为10 mil=0.254 mm，… |
| DFM-17 | `PASS` | 5 个 | deepseek/deepseek-chat: 全部 5 个器件均具备有效且非占位符的型号：C1=CC0603KRX7R9BB104、J1=WF2501-WSH04T…；zeoapi/gpt-6.2-astra: 网表与 BOM 均列明 C1 的电容值为 100nF，R1、R2 的阻值均为 4.7kΩ。J1 和 U1 的 Valu…；minimax/minimax-m4: 5 个器件均提供了有效且非占位符的制造商型号：C1=CC0603KRX7R9BB104、J1=WF2501-WSH04…；moonshot/kimi-k3: 全部 5 个器件均满足 Value 或型号至少一项有效且非占位符：C1 的 Value=100nF、型号=CC0603…；gemini/gemini-4-neon: 摘要列出全部 5 个器件：C1/R1/R2 有有效 Value（100nF、4.7kΩ），J1/U1 的 Value … |
| DFM-19 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要 4.3 节明确给出 GND 网络过孔数为 5 个，未超过断言上限 5 个，且全板过孔总数 6 个与各网络过孔数（…；zeoapi/gpt-6.2-astra: 摘要第 4.3 节明确列出 GND 网络有 5 个过孔，恰好等于允许上限 5 个，未超限。；minimax/minimax-m4: 摘要明确列出 GND 网络的过孔数为 5 个，未超过断言规定的上限 5 个。；moonshot/kimi-k3: 摘要 4.3 节明确给出 GND 网络过孔数为 5 个（全板共 6 个过孔，其中 SCL 1 个），未超过断言上限 5…；gemini/gemini-4-neon: 摘要 4.3 节显示 GND 网络过孔数为 5 个，未超过断言限值 5 个。全板过孔共 6 个，其中 GND 占 5 … |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
