# 多模型交叉验证报告：breath-led

生成时间：2026-12-16T16:19:44
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 1f4eed706a19ab56）
提示词版本：crosscheck-blind-prompt/1（指纹 9fe9a68021d5）

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 37 |
| 一致 consensus | 30 |
| 分歧 disputed | 6 |
| 疑似自相矛盾 suspect | 1 |
| 含疑似自相矛盾复核的条目 | 1 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **7** |

## 升级为人工复核（分歧或不完整）

### B1-3b — R8（PROG 设定）应为 2kΩ，对应约 580mA 充电电流

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：minimax/minimax-m4
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：网表与BOM均显示R8值为2kΩ（型号0603WAF2001T5E），且R8.1接PROG网络、R8.2接GND，与U3(TP4056)的PROG引脚相连，符合PROG设定电阻为2kΩ的断言。
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：网表与 BOM 均将 R8 标为 2kΩ。R8.1 与 U3（TP4056）的 2 脚同属 PROG 网络，R8.2 接 GND，符合断言对 PROG 设定电阻的阻值要求。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要明确给出 R8=2kΩ、0603，且 R8.1 接 PROG（U3.2）、R8.2 接 GND，证明其用于 TP4056 的 PROG 设定。但摘要未提供器件数据手册内容，无法核实 2kΩ 是否对应约 580mA 充电电流。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要中网表与 BOM 均标明 R8: Value=2kΩ（库封装 0603，型号 0603WAF2001T5E），且 R8.1 接 PROG 网络、U3（TP4056）的 2 脚同为 PROG，即 R8 确为 TP4056 的 PROG 设定电阻。阻值 2kΩ 与断言参数完全一致；按 TP4056 手册公式 I_BA…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：网表与 BOM 均显示 R8 为 2kΩ（型号 0603WAF2001T5E），且 R8.1 接 PROG 网络与 U3.2（TP4056 的 PROG 引脚）相连，R8.2 接 GND。按 TP4056 数据手册 PROG 电阻决定充电电流，2kΩ 对应约 580mA，断言成立。

### B1-15c — BOM 的封装必须与网表的封装一致（限定到命名体系可比的 18 个器件；J1/J2 的连接器封装命名跨来源不可比，需人工核对）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`suspect`
- 疑似自相矛盾的复核员：moonshot/kimi-k3
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 high）：18 个限定器件的 BOM 封装与网表库封装在命名体系上逐一对应：C1-C6 为 C0603 对 0603，R1-R5/R8 为 R0603 对 0603，R6/R7 为 R0402 对 0402，D1 为 LED0603-R-RD 对 LED0603，U1/U2 为 SOIC-8_L4.9-W3.9-P1.27-L…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：C1–C6 的 BOM 封装 C0603、R1–R5 和 R8 的 R0603 均对应网表的 0603；R6、R7 的 R0402 对应网表的 0402。D1 的 LED0603-R-RD 对应网表的 LED0603；U1、U2 的 BOM 封装名以 SOIC-8 开头，U3 的以 ESOP-8 开头，分别与网表封装…
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：在限定的18个器件中，BOM封装与网表库封装均可命名体系对应：C1-C6为0603/C0603，R1-R8为0603或0402/R0603或R0402，U1/U2为SOIC-8及其详细命名，U3为ESOP-8及其带EP详细命名；D1为LED0603与LED0603-R-RD，型号均为LED0603-R。J1/J2按断…
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：对限定可比的 18 个器件逐一核对：网表库封装与 BOM 封装在尺寸/器件类别上完全一致——C1–C6 为 0603 对应 C0603，R1–R5、R8 为 0603 对应 R0603，R6、R7 为 0402 对应 R0402，D1 为 LED0603 对应 LED0603-R-RD，U1、U2 为 SOIC-8 … ⚠️**理由与结论疑似矛盾**（触发词：冲突）
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 medium）：18 个可比器件逐一核对：C1–C6 网表 0603 对 BOM C0603，R1–R5/R8 网表 0603 对 BOM R0603，R6/R7 网表 0402 对 BOM R0402，D1 网表 LED0603 对 BOM LED0603-R-RD，U1/U2 网表 SOIC-8 对 BOM SOIC-8_L4.…

### B1-20 — U2 的 DC（7 脚）与 TH（6 脚）必须经定时电阻 RB 相连，而非各自独立成网

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `FAIL`（≠ 引擎，置信 high）：网表与板上焊盘网络均显示 N2_DC 仅含 R4.1 与 U2.7，而 U2.6 属于 N2_TH（C5.1、U2.2、U2.6），两网互不相连；R4 另一端接 VCC 而非 N2_TH，故 U2 的 DC 与 TH 未经定时电阻 RB 相连，断言被违反。
- `zeoapi/gpt-6.2-astra` → `FAIL`（≠ 引擎，置信 high）：N2_DC 仅含 U2.7 和 R4.1，而 47 kΩ 电阻 R4 的另一端 R4.2 接 VCC。N2_TH 仅含 U2.6、U2.2 和 C5.1，没有电阻引脚，因此 U2 的 7 脚与 6 脚之间没有定时电阻 RB 跨接。
- `minimax/minimax-m4` → `FAIL`（≠ 引擎，置信 high）：网表显示 U2.7 位于 N2_DC，R4.1 也位于 N2_DC，但 R4.2 接至 VCC；而 N2_TH 仅含 C5.1、U2.2、U2.6，未与 R4 相连。因此 U2 的 DC（7 脚）与 TH（6 脚）并未经定时电阻 RB 相连。
- `moonshot/kimi-k3` → `FAIL`（≠ 引擎，置信 high）：网表与板上焊盘网络均显示 N2_DC 仅含 R4.1 与 U2.7，N2_TH 仅含 C5.1、U2.2、U2.6，两网之间无任何定时电阻相连；R4 的第二引脚接的是 VCC（R4: 1=N2_DC, 2=VCC），并不像对照级 U1 中 R2 那样桥接 N1_DC 与 N1_TH（R2: 1=N1_DC, 2=N1…
- `gemini/gemini-4-neon` → `FAIL`（≠ 引擎，置信 high）：网表中 N2_DC 仅含 R4.1 与 U2.7，N2_TH 含 C5.1、U2.2、U2.6，两网络无公共成员，U2 的 7 脚与 6 脚未通过定时电阻相连（对比 U1 处 R2 跨接 N1_DC 与 N1_TH 的正确接法）。焊盘网络数据同样确认 U2.7=N2_DC、U2.6=N2_TH 相互独立。

### B3-3 — 全部网络的焊盘必须被铜连通（几何重建，独立复核 DRC 的布通率 100%）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出各网络走线段数、线宽与过孔数（如 GND 71 段、VCC 34 段、N2_LED 1 段），未提供走线端点坐标或焊盘连通性几何重建结果，且明确标注缺少 DRC 报告与覆铜实际铜皮几何，无法据此确认全部 16 个网络焊盘均被铜连通。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：例如，N2_LED 的 D1.2 与 R5.2 属于同一网络，摘要列有 1 段 10 mil 走线，但未给出线段端点和焊盘铜面几何，无法确认该线段是否接触两个焊盘。全板 198 段走线和 11 个过孔的计数也不能替代几何重建，因此无法独立确认 16 个网络的布通率为 100%。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 unknown）：摘要仅给出各网络的走线段数和过孔数，例如 BAT 为10段/3个过孔、GND 为71段/0个过孔，并列出了焊盘网络归属；但未提供走线端点、过孔连接关系及具体坐标，无法进行铜几何连通性重建，也不能证明每个网络内全部焊盘均已连通。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要第 4.3 节仅给出各网络走线段数与过孔数（如 GND 71 段/0 过孔对应 24 个焊盘成员、N2_LED 仅 1 段连接 D1.2 与 R5.2、VCC 34 段/4 过孔），但未提供走线端点坐标、过孔坐标及所属层等几何数据，第 6 节亦明确缺少裁剪后的实际铜皮几何与 DRC 报告，无法进行独立的几何重建连…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出各网络的走线段数、线宽与过孔数（如 GND 71 段、VCC 34 段/4 过孔），未提供走线端点坐标或 Gerber 几何数据，无法进行几何重建验证全部焊盘铜连通。摘要第 6 节也明确未提供覆铜裁剪后的实际铜皮几何。

### B3-4 — 全部焊盘中心必须落在板框内（不做自定边距，避免把贴边连接器误判为越界）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出板框尺寸 40.005×29.997 mm 与 20 个器件的中心坐标（如 J1 在 6.096,14.529、C1 在 32.080,1.778），未提供 75 个焊盘各自的坐标或封装焊盘几何，无法判断每个焊盘中心是否落在板框内。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要给出了板框尺寸 40.005 × 29.997 mm，但未给出 75 个焊盘各自的中心坐标。J1 的（6.096，14.529）mm 是器件贴片坐标，不能代替其各焊盘中心坐标，因此即使边距为 0 mm，也无法确认全部焊盘中心均在板框内。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 unknown）：摘要仅给出板框尺寸40.005 × 29.997 mm、器件中心坐标及焊盘数量75个，未提供各焊盘中心坐标或板框原点/轮廓坐标，无法以0 mm边距判断全部焊盘中心是否落在板框内。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅给出器件中心坐标（如 J1 中心 X=6.096mm、J2 中心 X=6.274mm）与板框尺寸 40.005×29.997mm，未提供 75 个焊盘各自的中心坐标、封装内焊盘相对原点偏移，也未给出板框原点/角点坐标，无法精确计算各焊盘中心是否落在板框内；贴边连接器 J1/J2 的焊盘位置尤其无法确定。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要只给出板框总尺寸 40.005×29.997 mm 和各器件中心坐标，但未提供板框原点位置、各器件焊盘的具体坐标及焊盘尺寸，无法精确计算如 J1(6.096,14.529)、J2(6.274,23.952) 等贴边连接器焊盘中心是否全部落在板框内。缺少精确几何数据，依据硬性要求须判 UNVERIFIABLE。

### B3-5 — PCB 器件坐标/层/角度必须与贴片坐标文件一致（同时自校验 PCB 坐标变换公式）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：CPL 与 PCB 的 20 个位号在 X/Y 坐标、层（均为 TOP）和封装上逐项一致（如 C1 32.080/1.778、U3 15.240/14.986），但摘要中 PCB 器件表未给出旋转角度，CPL 全部为 0 无法与 PCB 实际角度比对，且未提供镜像/坐标变换公式的校验数据，故无法确认角度与变换公式一致…
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：20 个器件的 PCB 坐标与贴片坐标逐项相同，均在 0.05 mm 容差内，且均为顶层；例如 J1 在两表中均为（6.096，14.529）mm。贴片文件的旋转角均为 0°，但 PCB 器件表未列旋转角，也未给出变换前的坐标，因此无法核对角度或独立校验旋转与镜像变换公式。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要显示20个器件的PCB坐标与贴片坐标文件逐项一致，且均为TOP层，例如C1为(32.080,1.778)、U3为(15.240,14.986)。但PCB器件表未提供旋转角度，也未给出PCB坐标变换公式或变换参数，无法核对角度一致性及完成公式自校验。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：全部 20 个器件的 PCB 坐标与 CPL 逐位一致，差异仅为小数位表示（如 C1 为 32.08/1.778 对 32.080/1.778，R7 为 17.78/20.32 对 17.780/20.320），远小于 0.05mm 容差；层别 CPL 全为 T 与 PCB 全为 TOP 对应一致；CPL 中所有器件…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：第3节贴片坐标文件（breath-led-cpl.xlsx）与第4.1节PCB板上器件（PCB1.epcb2）中全部20个器件（C1~C6、D1、J1~J2、R1~R8、U1~U3）的X/Y坐标及所在层（T/TOP）均完全一致，满足0.05mm容差要求。但第4.1节仅提供了器件的X、Y、面及板上封装，未提供PCB中各…

### B3-9 — PCB 文件解析必须完整：不得有解析失败的记录（守住取证层可信的前提）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
- `deepseek/deepseek-chat` → `PASS`（= 引擎，置信 medium）：摘要显示 PCB1.epcb2 解析结果完整：器件 20 个、焊盘 75 个、走线 198 段、过孔 11 个，且 20 个位号与网表/BOM/CPL 一一对应，焊盘网络（如 C1.1=N1_TH、U3.5=BAT）与网表成员一致，未出现解析失败或记录缺失的迹象。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要显示 PCB 已解析出 20 个器件、75 个焊盘、198 段走线和 11 个过孔，但未提供解析失败记录清单、失败计数或解析日志。因此无法确认解析失败记录数是否为 0。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要虽给出 PCB1.epcb2 的 20 个器件、75 个焊盘、198 段走线、11 个过孔及板上焊盘网络，但未提供解析失败记录或失败计数，无法确认 max_bad_records=0 是否满足。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要第4节给出了 PCB1.epcb2 的解析结果（器件 20 个、焊盘 75 个、走线 198 段、过孔 11 个等），但全文未提供解析日志或“解析失败记录数”这一指标，无法确认失败记录数为 0；第6节所列缺失数据也未覆盖解析完整性状态，故不能判定断言成立或被违反。
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要第 4 节仅列出了 PCB1.epcb2 解析后的统计结果（器件 20 个、焊盘 75 个、走线 198 段、过孔 11 个、丝印标记图元 176 条），未提供 PCB 解析器的解析失败记录数（bad_records）或解析异常日志。仅凭当前摘要无法确认解析过程中是否存在静默丢弃或解析失败的记录，因此无法判定是否…

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| B1-0 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表摘要明确标注器件 20 个，BOM 与贴片坐标文件、PCB 板上器件表均列出 C1-C6、D1、J1-J2、R1-…；zeoapi/gpt-6.2-astra: 网表与 PCB 板上器件表均列出 C1–C6、D1、J1–J2、R1–R8、U1–U3，按位号计数为 6+1+2+8+…；minimax/minimax-m4: 网表摘要明确记载“器件 20 个”，PCB 摘要也明确记载“器件 20 个”，且板上器件表列出 C1～C6、D1、J1…；moonshot/kimi-k3: 摘要中网表明确标注器件 20 个，PCB 文件亦标注器件 20 个；BOM 各行数量合计 3+3+1+1+1+2+2+…；gemini/gemini-4-neon: 摘要明确列出器件20个（网表第1节及PCB第4节均标注"器件 20 个"），位号清单C1-C6、D1、J1-J2、R1… |
| B1-1a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 U1.4=VCC、U1.8=VCC、U1.1=GND，与 LMC555 的 pin4/pin…；zeoapi/gpt-6.2-astra: 网表和 PCB 焊盘网络均显示，U1.4 与 U1.8 接 VCC，U1.1 接 GND，三项连接均符合断言要求。；minimax/minimax-m4: 网表与板上焊盘网络均显示 U1.4=VCC、U1.8=VCC、U1.1=GND，且U1型号为LMC555CMX/NOP…；moonshot/kimi-k3: 网表 VCC 网络（7 个成员）包含 U1.4 与 U1.8，GND 网络（24 个成员）包含 U1.1；板上焊盘网络…；gemini/gemini-4-neon: 网表与板上焊盘网络均显示 U1.4=VCC、U1.8=VCC、U1.1=GND，与 LMC555 pin4/pin8 … |
| B1-1b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 U1.2、U1.6 属 N1_TH，U1.7 属 N1_DC，两网络不同；R2（47kΩ）跨…；zeoapi/gpt-6.2-astra: 网表与板上焊盘网络均显示：U1.2、U1.6 接 N1_TH，U1.7 接 N1_DC，U1.3 接 N1_OUT。R…；minimax/minimax-m4: U1 的 2、6 脚属于 N1_TH，7 脚属于 N1_DC，两个网络彼此独立；R2（47kΩ）连接 N1_DC 与 …；moonshot/kimi-k3: 网表与板上焊盘网络均显示 U1.2 与 U1.6 属 N1_TH，U1.7 属 N1_DC，两网络为不同网络；R2（4…；gemini/gemini-4-neon: 网表与板上焊盘网络均显示 U1.2 与 U1.6 同属 N1_TH，U1.7 属 N1_DC，U1.3 属 N1_OU… |
| B1-1c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 N1_OUT 连接 U1.3 与 R3.1，N2_CV 连接 R3.2、U2.5 与 C3.…；zeoapi/gpt-6.2-astra: 网表与 PCB 焊盘网络均显示，U1.3 与 R3.1 同属 N1_OUT，R3.2、U2.5 与 C3.1 同属 N…；minimax/minimax-m4: 网表与板上焊盘网络均显示 U1.3 接 N1_OUT，经 R3（1=N1_OUT、2=N2_CV）连接至 U2.5 的…；moonshot/kimi-k3: 网表与 PCB 焊盘网络一致证实：N1_OUT 成员为 U1.3 与 R3.1，N2_CV 成员为 R3.2、U2.5…；gemini/gemini-4-neon: 网表显示 U1.3 与 R3.1 同属 N1_OUT，R3.2 与 C3.1、U2.5 同属 N2_CV，PCB 焊盘… |
| B1-1d | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 U2.2、U2.6 同属 N2_TH，U2.7 属 N2_DC，U2.3 与 R5.1 同属…；zeoapi/gpt-6.2-astra: 网表与板上焊盘网络均显示，U2.2、U2.6 同接 N2_TH，U2.7 接 N2_DC。U2.3 与 R5.1 同接…；minimax/minimax-m4: 网表与板上焊盘网络一致：U2.2、U2.6均连接N2_TH，U2.7连接N2_DC，U2.3连接N2_OUT；R5.1…；moonshot/kimi-k3: 网表与 PCB 焊盘网络完全一致：U2.2 与 U2.6 同属 N2_TH（成员 C5.1、U2.2、U2.6），U2…；gemini/gemini-4-neon: 网表与焊盘网络均确认：U2.2/U2.6=N2_TH，U2.7=N2_DC，U2.3=N2_OUT；R5.1=N2_O… |
| B1-1e | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络一致显示 U3.4=VBUS、U3.5=BAT、U3.2=PROG、U3.8=VCC，R8.1=PR…；zeoapi/gpt-6.2-astra: 网表与板上焊盘网络均显示，U3（TP4056）的 4 脚接 VBUS，5 脚与 J2.1 同接 BAT，8 脚接 VC…；minimax/minimax-m4: 网表与 PCB 焊盘网络一致确认：U3.4=VBUS、U3.5=BAT、U3.2=PROG、U3.8=VCC，R8.1…；moonshot/kimi-k3: 网表与 PCB 焊盘网络均确认全部 7 条连接：U3.4=VBUS、U3.5=BAT、U3.2=PROG、U3.8=V…；gemini/gemini-4-neon: 摘要网表与焊盘网络显示 U3.4=VBUS、U3.5=BAT、U3.2=PROG、U3.8=VCC，R8.1=PROG… |
| B1-2 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与PCB焊盘网络均显示悬空引脚恰为 J1.A6/A7/A8/B6/B7/B8（Type-C DP/DN/SBU）与…；zeoapi/gpt-6.2-astra: 网表第 1.3 节列出的悬空引脚恰为 J1 的 A6、A7、A8、B6、B7、B8 和 U3 的 6、7，与预期的 8…；minimax/minimax-m4: 网表悬空引脚清单与PCB焊盘网络均显示：J1.A6、A7、A8、B6、B7、B8（USB-C DP/DN/SBU）与U…；moonshot/kimi-k3: 摘要 1.3 悬空引脚清单恰好为 J1.A6/A7/A8/B6/B7/B8 与 U3.6/U3.7 共 8 个，与断言…；gemini/gemini-4-neon: 网表悬空引脚列表与 PCB 焊盘网络完全一致：J1.A6/A7/A8/B6/B7/B8 与 U3.6/7 均为空网络，… |
| B1-7a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 VBUS 网络成员包含 J1.A4B9 与 J1.B4A9，且 PCB 焊盘网络同样显示 J1.A4B9=VBU…；zeoapi/gpt-6.2-astra: 网表第 1.2 节将 J1.A4B9 和 J1.B4A9 分别列为 VBUS 网络成员；第 4.2 节的 PCB 焊盘…；minimax/minimax-m4: 网表中 J1.A4B9 与 J1.B4A9 均列为 VBUS 网络成员；PCB 板上焊盘网络也明确显示 J1.A4B9…；moonshot/kimi-k3: 网表 VBUS 网络成员（4 个）明确包含 J1.A4B9 与 J1.B4A9（另含 C2.1、U3.4），板上焊盘网…；gemini/gemini-4-neon: 网表 VBUS 网络成员同时包含 J1.A4B9 与 J1.B4A9，PCB 焊盘网络亦显示 J1 的 A4B9=VB… |
| B1-7b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 GND 网络成员包含 J1.A1B12 与 J1.B1A12，PCB 焊盘网络亦显示 J1 的 A1B12=GN…；zeoapi/gpt-6.2-astra: 网表的 GND 网络成员包含 J1.A1B12 和 J1.B1A12，PCB 焊盘网络也将这两个焊盘均列为 GND。；minimax/minimax-m4: 网表显示 J1.A1B12 和 J1.B1A12 均属于 GND 网络；PCB 板上焊盘网络也明确标注二者均为 GND…；moonshot/kimi-k3: 网表 GND 网络成员明确包含 J1.A1B12 与 J1.B1A12，且 PCB 板上焊盘网络中 J1: A1B12…；gemini/gemini-4-neon: 网表 GND 网络成员包含 J1.A1B12 与 J1.B1A12，板上焊盘网络亦显示 J1 的 A1B12=GND、… |
| B1-3c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与BOM均显示R6、R7的Value为5.1kΩ（型号0402WGF5101TCE），且R6.1接CC1、R6.2…；zeoapi/gpt-6.2-astra: 网表和 BOM 均将 R6、R7 标为 5.1kΩ。板上焊盘网络显示，J1.A5（CC1）经 R6 接 GND，J1.…；minimax/minimax-m4: 网表与BOM均明确显示R6、R7值为5.1kΩ、封装为0402；PCB焊盘网络中R6/R7分别连接CC1/CC2并下拉…；moonshot/kimi-k3: 摘要中 R6 与 R7 的 Value 均为 5.1kΩ（型号 0402WGF5101TCE，BOM 同列 5.1kΩ…；gemini/gemini-4-neon: 网表与BOM均显示R6、R7值为5.1kΩ（型号0402WGF5101TCE），且R6.1接CC1、R7.1接CC2，… |
| B1-5a | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与 BOM 均显示 U1、U2 的立创编号为 C90760、型号为 LMC555CMX/NOPB，封装 SOIC-…；zeoapi/gpt-6.2-astra: 网表与 BOM 均将 U1、U2 列为 LMC555CMX/NOPB，立创编号均为 C90760，符合指定型号及料号要…；minimax/minimax-m4: 网表器件属性明确记载 U1 的立创编号为 C90760、型号为 LMC555CMX/NOPB，BOM 中 U1/U2 …；moonshot/kimi-k3: 网表器件属性与 BOM 均显示 U1、U2 的立创编号为 C90760、型号为 LMC555CMX/NOPB，封装 S…；gemini/gemini-4-neon: 网表与 BOM 显示 U1、U2 的立创编号均为 C90760，型号为 LMC555CMX/NOPB，封装 SOIC-… |
| B1-5b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性与 BOM 均显示 U2 的立创编号为 C90760、型号为 LMC555CMX/NOPB（SOIC-8）…；zeoapi/gpt-6.2-astra: 网表和 BOM 均列明 U2 的型号为 LMC555CMX/NOPB，立创编号为 C90760，与断言要求一致。；minimax/minimax-m4: 摘要器件属性与BOM均显示 U2 的立创编号为 C90760、型号 LMC555CMX/NOPB（SOIC-8 封装）…；moonshot/kimi-k3: 网表器件属性中 U2 的立创编号为 C90760、型号为 LMC555CMX/NOPB，BOM 中 U1,U2 行同样…；gemini/gemini-4-neon: 网表与 BOM 均显示 U2 立创编号为 C90760，型号 LMC555CMX/NOPB，封装 SOIC-8，与断言… |
| B1-5c | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件属性与 BOM 均显示 U3 的立创编号为 C9900002169、型号为 TP4056（封装 ESOP-8）…；zeoapi/gpt-6.2-astra: 网表器件属性与 BOM 均明确列出 U3 的型号为 TP4056、立创编号为 C9900002169，两项均与断言一致。；minimax/minimax-m4: 网表器件属性与BOM均明确记录：U3 型号为 TP4056，立创编号为 C9900002169，封装为 ESOP-8，…；moonshot/kimi-k3: 网表器件属性中 U3 的立创编号为 C9900002169、型号为 TP4056（ESOP-8 封装），BOM 中 U…；gemini/gemini-4-neon: 网表器件属性与 BOM 均显示 U3 立创编号为 C9900002169、型号 TP4056，封装 ESOP-8，与断… |
| B1-5d | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与 BOM 均列出 20 个器件（C1-C6、D1、J1、J2、R1-R8、U1-U3），且每个器件都带有非空的立…；zeoapi/gpt-6.2-astra: BOM 的 12 行覆盖 C1–C6、D1、J1–J2、R1–R8、U1–U3 共 20 个位号，每行均填有立创编号。…；minimax/minimax-m4: 器件属性中明确列出全部20个器件且每个均有立创编号：包括C1-C6、D1、J1、J2、R1-R8、U1-U3。对应BO…；moonshot/kimi-k3: 摘要网表器件属性与 BOM 均显示全部 20 个器件（C1~C6、D1、J1、J2、R1~R8、U1~U3）均带有非空…；gemini/gemini-4-neon: 器件清单共 20 个（C1-C6、D1、J1、J2、R1-R8、U1-U3），每个器件的库属性均列出非空立创编号（如 … |
| B1-6 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 GND 共 24 个成员，超过 min_members=20；其中包含 J1 的 A1B12…；zeoapi/gpt-6.2-astra: 网表列出 GND 共 24 个成员，超过至少 20 个的要求。网表和板上焊盘记录均显示，Type-C 的两个接地脚 J…；minimax/minimax-m4: 网表明确列出 GND 共 24 个成员，达到 min_members=20；其中 J1.1～J1.4、J1.A1B12…；moonshot/kimi-k3: 摘要 1.2 节网表明确列出 GND 网络共 24 个成员，达到 min_members=20 的阈值；且成员中包含 …；gemini/gemini-4-neon: 网表显示 GND 网络共 24 个成员（≥ min_members 20），与设计说明的 24 脚一致。成员包含 Ty… |
| B1-15 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件 20 个（C1-C6、D1、J1、J2、R1-R8、U1-U3），BOM 位号合并后同样为这 20 个且数量…；zeoapi/gpt-6.2-astra: 展开 BOM 的分组位号后，BOM 与网表的器件集合均为 C1–C6、D1、J1–J2、R1–R8、U1–U3，共 2…；minimax/minimax-m4: 网表与BOM的器件位号集合完全一致，均包含 C1～C6、D1、J1、J2、R1～R8、U1～U3 共20个器件，且数量…；moonshot/kimi-k3: 网表器件共20个（C1-C6、D1、J1、J2、R1-R8、U1-U3），BOM 合并行展开后位号为 C1,C2,C3…；gemini/gemini-4-neon: 网表列出 20 个器件（C1-C6、D1、J1、J2、R1-R8、U1-U3），BOM 覆盖相同 20 个位号且数量一… |
| B1-15b | `PASS` | 5 个 | deepseek/deepseek-chat: 网表器件共20个（C1-C6、D1、J1、J2、R1-R8、U1-U3），贴片坐标文件同样列出这20个位号，且PCB板…；zeoapi/gpt-6.2-astra: 贴片坐标文件与网表均列出 C1–C6、D1、J1–J2、R1–R8、U1–U3，共 20 个不同位号。逐项核对无缺失或…；minimax/minimax-m4: 贴片坐标文件包含 C1～C6、D1、J1、J2、R1～R8、U1～U3 共20个位号，与网表所列20个器件位号集合完全…；moonshot/kimi-k3: 网表器件 20 个（C1-C6、D1、J1、J2、R1-R8、U1-U3），贴片坐标文件恰好含同一组 20 个位号，无…；gemini/gemini-4-neon: 网表器件 20 个（C1-C6, D1, J1, J2, R1-R8, U1-U3），cpl 文件恰好列出这 20 个… |
| B1-17a | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节显示 breath-led-gerber.zip 存在，大小 39532 字节（≥1024），文件头 ZIP…；zeoapi/gpt-6.2-astra: breath-led-gerber.zip 大小为 39532 字节，超过 1024 字节下限，且 ZIP 魔数正常。…；minimax/minimax-m4: 生产文件摘要明确列出 breath-led-gerber.zip，大小为 39532 字节且 ZIP 魔数正常，满足非…；moonshot/kimi-k3: 摘要第 5 节确认 breath-led-gerber.zip 存在，大小 39532 字节（≥1024），ZIP 魔…；gemini/gemini-4-neon: 摘要第5节显示 breath-led-gerber.zip 存在且为39532字节（>1024），ZIP魔数正常，含1… |
| B1-17b | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节生产文件表显示 breath-led-bom.xlsx 存在，大小 7633 字节（≥1024），文件头校验…；zeoapi/gpt-6.2-astra: 生产文件清单列出了 breath-led-bom.xlsx，大小为 7633 字节，超过 1024 字节下限，且 ZI…；minimax/minimax-m4: 生产文件清单明确列出 breath-led-bom.xlsx，大小为 7633 字节，且 ZIP 魔数校验正常，满足文…；moonshot/kimi-k3: 摘要第5节生产文件清单中 breath-led-bom.xlsx 存在，大小 7633 字节（>1024），文件头校验…；gemini/gemini-4-neon: 摘要第5节显示 breath-led-bom.xlsx 存在，大小 7633 字节，大于最小要求 1024 字节，且文… |
| B1-17c | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节显示 breath-led-cpl.xlsx 存在，大小 8833 字节（≥1024），文件头校验为 ZIP…；zeoapi/gpt-6.2-astra: 生产文件清单列有 breath-led-cpl.xlsx，大小为 8833 字节，超过 1024 字节下限，且 ZIP…；minimax/minimax-m4: 生产文件列表中明确存在 breath-led-cpl.xlsx，大小为 8833 字节，满足不小于 1024 字节的要…；moonshot/kimi-k3: 摘要第5节生产文件清单显示 breath-led-cpl.xlsx 存在，大小 8833 字节（大于 min_size…；gemini/gemini-4-neon: 摘要第5节显示 breath-led-cpl.xlsx 存在，大小 8833 字节（>1024），文件头校验为 ZIP… |
| B1-17d | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要第5节显示 breath-led-netlist.net 存在，大小 43451 字节（≥1024），文件头校验为…；zeoapi/gpt-6.2-astra: 生产文件表列明 breath-led-netlist.net 存在，大小为 43451 字节，超过 1024 字节下限…；minimax/minimax-m4: 生产文件清单明确包含 breath-led-netlist.net，大小为 43451 字节，超过 1024 字节要求…；moonshot/kimi-k3: 摘要第5节生产文件清单明确给出 breath-led-netlist.net 存在，大小 43451 字节（大于 mi…；gemini/gemini-4-neon: 生产文件表中 breath-led-netlist.net 存在，大小 43451 字节（>1024），文件头校验为 … |
| B1-18 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表显示 N1_TH 含 4 个成员 C1.1、R2.2、U1.2、U1.6，满足 min_members=4；其中 …；zeoapi/gpt-6.2-astra: N1_TH 含 C1.1、R2.2、U1.2 和 U1.6 共 4 个成员，满足 min_members=4。R2.1…；minimax/minimax-m4: N1_TH 含 4 个成员：C1.1、R2.2、U1.2、U1.6；其中 R2 为 47kΩ 定时电阻，R2.1 接 …；moonshot/kimi-k3: 摘要中网表与 PCB 焊盘网络均显示 N1_TH 含 4 个成员：C1.1、R2.2、U1.2、U1.6，满足 min…；gemini/gemini-4-neon: N1_TH 网络含 4 个成员：C1.1、R2.2、U1.2、U1.6，满足 min_members=4。R2.1 接… |
| B3-0 | `PASS` | 5 个 | deepseek/deepseek-chat: PCB 摘要中板框为 40.005 × 29.997 mm，与断言要求的 40×30mm 偏差分别为 0.005mm …；zeoapi/gpt-6.2-astra: PCB1.epcb2 的板框尺寸为 40.005 × 29.997 mm，相对目标 40 × 30 mm，宽度偏差为 …；minimax/minimax-m4: PCB 摘要明确给出板框为 40.005 × 29.997 mm，分别相对 40 × 30 mm 的偏差为 0.005…；moonshot/kimi-k3: 摘要第4节明确给出板框为 40.005 × 29.997 mm，与断言目标 40×30mm 的偏差分别为 0.005m…；gemini/gemini-4-neon: PCB 数据摘要明确给出板框为 40.005 × 29.997 mm，与断言的 40×30 mm 在 ±0.1 mm … |
| B3-1 | `PASS` | 5 个 | deepseek/deepseek-chat: PCB 摘要明确列出铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，且 Gerber 仅含 Gerbe…；zeoapi/gpt-6.2-astra: PCB1.epcb2 的启用铜层 ID 为 [1, 2]，铜层列表仅含 TOP 和 BOTTOM，共 2 个铜层，符合…；minimax/minimax-m4: PCB1.epcb2 明确列出铜层为 TOP、BOTTOM，共 2 个铜层，且启用铜层 ID 为 [1, 2]，证明该…；moonshot/kimi-k3: PCB 文件解析明确给出铜层为 TOP、BOTTOM 两层，启用铜层 ID 为 [1, 2]；Gerber 压缩包也仅…；gemini/gemini-4-neon: PCB 摘要明确记载铜层为 TOP、BOTTOM，启用铜层 ID 为 [1, 2]，即 2 个铜层。Gerber 条目… |
| B3-2 | `PASS` | 5 个 | deepseek/deepseek-chat: 逐引脚比对网表 1.2 与 PCB 4.2 焊盘网络：16 个网络成员完全一致（如 BAT=C6.1/J2.1/U3.…；zeoapi/gpt-6.2-astra: 按位号和引脚号逐项比对，PCB 上 20 个器件的 75 个焊盘与网表完全一致：67 个有网络的焊盘在两侧归属相同，例…；minimax/minimax-m4: 摘要中网表与 PCB 板上焊盘网络逐项一致：例如 C1.1=N1_TH、C1.2=GND，U1.8=VCC，U3.5=…；moonshot/kimi-k3: 逐网络比对网表 1.2 与板上焊盘网络 4.2，16 个网络的成员完全一致：如 GND 的 24 个成员（含 J1.A…；gemini/gemini-4-neon: 逐网络比对网表与 PCB 焊盘网络：16 个网络（BAT、CC1、CC2、GND、N1_CV、N1_DC、N1_OUT… |
| B3-6 | `PASS` | 5 个 | deepseek/deepseek-chat: 默认启用的 TRACK 规则 copperThickness1oz 规定铜层1/2 的 stroMin=5mil（0.…；zeoapi/gpt-6.2-astra: 默认 TRACK 规则 copperThickness1oz 在顶层和底层的线宽下限均为 5 mil（0.127 mm…；minimax/minimax-m4: 工程默认 TRACK:copperThickness1oz 规则在铜层 1、2 的 stroMin 均为 5 mil，…；moonshot/kimi-k3: 摘要第 4.3 节列出全部 16 个带网名网络（BAT、CC1、CC2、GND、N1_CV~N2_TH、PROG、VB…；gemini/gemini-4-neon: PCB 默认 TRACK 规则 TRACK:copperThickness1oz（ruleState=DEFAULT）… |
| B3-7 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要中过孔几何摘要明确给出最小孔径 0.305 mm，高于断言要求的 0.2 mm 工艺下限（11 个过孔），且最小焊…；zeoapi/gpt-6.2-astra: PCB 上全部 11 个过孔的最小孔径为 0.305 mm，高于 0.2 mm 下限。最小焊环宽度为 0.153 mm…；minimax/minimax-m4: PCB1.epcb2 的过孔几何摘要显示共 11 个过孔，最小孔径为 0.305 mm，高于断言要求的 0.2 mm …；moonshot/kimi-k3: 摘要第4节过孔几何摘要明确给出全板 11 个过孔的最小孔径为 0.305 mm，高于断言要求的 0.2 mm 工艺下限…；gemini/gemini-4-neon: 根据 PCB1.epcb2 的过孔几何摘要，全板共 11 个过孔（分布于 BAT、CC2、N2_CV、VCC 网络），… |
| B1-22 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表显示 U1.7 属 N1_DC（成员 R1.1、R2.1、U1.7），U1.6 属 N1_TH（成员 C1.1、R…；zeoapi/gpt-6.2-astra: 网表与板上焊盘网络均显示，U1.7 与 R2.1 同属 N1_DC，R2.2 与 U1.6 同属 N1_TH。因此 U…；minimax/minimax-m4: U1.7 位于 N1_DC 网络，经 R2（47kΩ，0603）连接至 R2.2；R2.2 位于 N1_TH 网络，而…；moonshot/kimi-k3: 网表与板上焊盘数据一致显示：U1.7 属于 N1_DC（成员 R1.1、R2.1、U1.7），U1.6 属于 N1_T…；gemini/gemini-4-neon: 网表及 PCB 焊盘网络均显示，U1.7 位于网络 N1_DC（含 R2.1、U1.7），U1.6 位于网络 N1_T… |
| B1-23 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表中 VBUS 仅含 C2.1、J1.A4B9、J1.B4A9、U3.4，VCC 仅含 R1.2、R4.2、U1.4…；zeoapi/gpt-6.2-astra: 网表与板上焊盘均将 VBUS（U3.4）和 VCC（U3.8）列为不同网络，拓扑上未直接短接。VBUS 上唯一的 R/…；minimax/minimax-m4: 网表与板上焊盘网络一致：VBUS 仅连接 C2.1、J1 USB-C VBUS 焊盘及 U3.4，VCC 连接 R1.…；moonshot/kimi-k3: 网表中 VBUS（C2.1, J1.A4B9, J1.B4A9, U3.4）与 VCC（R1.2, R4.2, U1.…；gemini/gemini-4-neon: 网表与PCB焊盘网络均显示VBUS（C2.1、J1.A4B9、J1.B4A9、U3.4）与VCC（R1.2、R4.2、… |
| B1-25 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表与板上焊盘网络均显示 U2.6 属于 N2_TH（与 C5.1、U2.2 同网），U2.7 属于 N2_DC（与 …；zeoapi/gpt-6.2-astra: 网表与 PCB 焊盘记录均显示，U2.6（TH）属于 N2_TH，U2.7（DC）属于 N2_DC，两脚满足分属不同网…；minimax/minimax-m4: 网表及板上焊盘网络均显示：U2.6（TH）属于 N2_TH，U2.7（DC）属于 N2_DC，两者为不同网络，未直接短…；moonshot/kimi-k3: 网表与板上焊盘网络一致显示 U2.6 属 N2_TH（成员 C5.1、U2.2、U2.6），U2.7 属 N2_DC（…；gemini/gemini-4-neon: 依据网表 1.2 节与 PCB 焊盘网络 4.2 节，U2（LMC555CMX/NOPB）的 6 脚（TH）连接在网络… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
