# 盲评材料 V06

> 设计意图见**上一级目录**的 `intent.md`（所有编号共用同一份设计意图）。
> 你要判断的是：这份工程数据是否满足设计意图。
> 本文件只含工程事实，不含任何判定结论。

---

# 工程数据摘要

> 本摘要由导出文件与 PCB 文件解析得到，只含工程事实，不含任何判定结论。

## 1. 网表（breath-led-netlist.net）

器件 20 个，网络 16 个。

### 1.1 器件属性（来自器件库属性）

- C1: Value=10uF | 库封装=0603 | 立创编号=C19702 | 型号=CL10A106KP8NNNC
- C2: Value=10uF | 库封装=0603 | 立创编号=C19702 | 型号=CL10A106KP8NNNC
- C3: Value=10uF | 库封装=0603 | 立创编号=C19702 | 型号=CL10A106KP8NNNC
- C4: Value=100nF | 库封装=0603 | 立创编号=C14663 | 型号=CC0603KRX7R9BB104
- C5: Value=100nF | 库封装=0603 | 立创编号=C14663 | 型号=CC0603KRX7R9BB104
- C6: Value=100nF | 库封装=0603 | 立创编号=C14663 | 型号=CC0603KRX7R9BB104
- D1: Value=(空) | 库封装=LED0603 | 立创编号=C9900005326 | 型号=LED0603-R
- J1: Value=(空) | 库封装=SMD | 立创编号=C165948 | 型号=TYPE-C-31-M-12
- J2: Value=(空) | 库封装=XH2.54-2PSMD | 立创编号=C9900004348 | 型号=XH2.54-2P
- R1: Value=10kΩ | 库封装=0603 | 立创编号=C25804 | 型号=0603WAF1002T5E
- R2: Value=47kΩ | 库封装=0603 | 立创编号=C176147 | 型号=QR0603F47K0P05Z
- R3: Value=10kΩ | 库封装=0603 | 立创编号=C25804 | 型号=0603WAF1002T5E
- R4: Value=47kΩ | 库封装=0603 | 立创编号=C176147 | 型号=QR0603F47K0P05Z
- R5: Value=100Ω | 库封装=0603 | 立创编号=C22775 | 型号=0603WAF1000T5E
- R6: Value=5.1kΩ | 库封装=0402 | 立创编号=C25905 | 型号=0402WGF5101TCE
- R7: Value=5.1kΩ | 库封装=0402 | 立创编号=C25905 | 型号=0402WGF5101TCE
- R8: Value=2kΩ | 库封装=0603 | 立创编号=C22975 | 型号=0603WAF2001T5E
- U1: Value=(空) | 库封装=SOIC-8 | 立创编号=C90760 | 型号=LMC555CMX/NOPB
- U2: Value=(空) | 库封装=SOIC-8 | 立创编号=C90760 | 型号=LMC555CMX/NOPB
- U3: Value=(空) | 库封装=ESOP-8 | 立创编号=C9900002169 | 型号=TP4056

### 1.2 网络成员（位号.引脚号）

- BAT（3 个成员）: C6.1, J2.1, U3.5
- CC1（2 个成员）: J1.A5, R6.1
- CC2（2 个成员）: J1.B5, R7.1
- GND（24 个成员）: C1.2, C2.2, C3.2, C4.2, C5.2, C6.2, D1.1, J1.1, J1.2, J1.3, J1.4, J1.A1B12, J1.B1A12, J2.2, J2.3, J2.4, R6.2, R7.2, R8.2, U1.1, U2.1, U3.1, U3.3, U3.9
- N1_CV（2 个成员）: C4.1, U1.5
- N1_DC（3 个成员）: R1.1, R2.1, U1.7
- N1_OUT（2 个成员）: R3.1, U1.3
- N1_TH（4 个成员）: C1.1, R2.2, U1.2, U1.6
- N2_CV（3 个成员）: C3.1, R3.2, U2.5
- N2_DC（2 个成员）: R4.1, U2.7
- N2_LED（2 个成员）: D1.2, R5.2
- N2_OUT（2 个成员）: R5.1, U2.3
- N2_TH（3 个成员）: C5.1, U2.2, U2.6
- PROG（2 个成员）: R8.1, U3.2
- VBUS（3 个成员）: C2.1, J1.A4B9, U3.4
- VCC（7 个成员）: R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8

### 1.3 悬空引脚（net 为空）

- J1.A6（引脚名 无）
- J1.A7（引脚名 无）
- J1.A8（引脚名 无）
- J1.B4A9（引脚名 无）
- J1.B6（引脚名 无）
- J1.B7（引脚名 无）
- J1.B8（引脚名 无）
- U3.6（引脚名 无）
- U3.7（引脚名 无）

## 2. BOM（breath-led-bom.xlsx）

| 位号 | 值 | 封装 | 立创编号 | 型号 | 数量 |
|---|---|---|---|---|---|
| C1,C2,C3 | 10uF | C0603 | C19702 | CL10A106KP8NNNC | 3 |
| C4,C5,C6 | 100nF | C0603 | C14663 | CC0603KRX7R9BB104 | 3 |
| D1 |  | LED0603-R-RD | C9900005326 | LED0603-R | 1 |
| J1 |  | USB-C_SMD-TYPE-C-31-M-12_1 | C165948 | TYPE-C-31-M-12 | 1 |
| J2 |  | CONN-SMD_2P-P2.50-WT | C9900004348 | XH2.54-2P | 1 |
| R1,R3 | 10kΩ | R0603 | C25804 | 0603WAF1002T5E | 2 |
| R2,R4 | 47kΩ | R0603 | C176147 | QR0603F47K0P05Z | 2 |
| R5 | 100Ω | R0603 | C22775 | 0603WAF1000T5E | 1 |
| R6,R7 | 5.1kΩ | R0402 | C25905 | 0402WGF5101TCE | 2 |
| R8 | 2kΩ | R0603 | C22975 | 0603WAF2001T5E | 1 |
| U1,U2 |  | SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL | C90760 | LMC555CMX/NOPB | 2 |
| U3 |  | ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP | C9900002169 | TP4056 | 1 |

## 3. 贴片坐标文件（breath-led-cpl.xlsx）

| 位号 | 封装 | Mid X | Mid Y | 层 | 旋转 |
|---|---|---|---|---|---|
| C1 | C0603 | 32.08mm | 1.778mm | T | 0 |
| C2 | C0603 | 16.84mm | 6.985mm | T | 0 |
| C3 | C0603 | 20.65mm | 17.399mm | T | 0 |
| C4 | C0603 | 28.27mm | 1.778mm | T | 0 |
| C5 | C0603 | 24.46mm | 17.399mm | T | 0 |
| C6 | C0603 | 13.03mm | 9.271mm | T | 0 |
| D1 | LED0603-R-RD | 24.511mm | 21.463mm | T | 0 |
| J1 | USB-C_SMD-TYPE-C-31-M-12_1 | 6.096mm | 14.529mm | T | 0 |
| J2 | CONN-SMD_2P-P2.50-WT | 6.274mm | 23.952mm | T | 0 |
| R1 | R0603 | 20.701mm | 1.778mm | T | 0 |
| R2 | R0603 | 24.511mm | 1.778mm | T | 0 |
| R3 | R0603 | 20.701mm | 13.335mm | T | 0 |
| R4 | R0603 | 24.511mm | 13.335mm | T | 0 |
| R5 | R0603 | 20.701mm | 21.463mm | T | 0 |
| R6 | R0402 | 14.224mm | 20.32mm | T | 0 |
| R7 | R0402 | 17.78mm | 20.32mm | T | 0 |
| R8 | R0603 | 13.081mm | 6.985mm | T | 0 |
| U1 | SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL | 22.606mm | 7.036mm | T | 0 |
| U2 | SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL | 31.496mm | 7.036mm | T | 0 |
| U3 | ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP | 15.24mm | 14.986mm | T | 0 |

## 4. PCB（PCB1.epcb2）

- 板框: 40.005 × 29.997 mm（含弧段: 否）
- 铜层: TOP, BOTTOM
- 器件 20 个，焊盘 75 个，走线 198 段，过孔 11 个
- PCB 解析统计: 总行 1580，坏头 0，坏体 0，空体 {"POLY": 2, "RULE_SELECTOR": 1}（坏头/坏体才是解析失败记录；空体为空体墓碑记录，不计入解析失败）
- 设计规则（节选自 PCB 文件）:
  - AUTO_ROUTER:Common: {"ruleState": "DEFAULT", "ruleContext": {"routingCorner": "L45", "isKeep": 1, "viaQuantity": "LESS", "routingEffectPriority": "COMPLETION_FIRST", "layers": [1, 2, 12], "ignoreNets": []}}
  - BLIND:blindVia: {"ruleState": "DEFAULT", "ruleContext": {"blinds": {"content": []}}}
  - COPPER:copperRegion: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "sglPad": {"isOpen": true, "content": [{"layerId": 1, "connType": "DIVERGENCE", "spoSpac": 10, "spoWidth": 10, "spoAng": 90}]}, "mulPad": {"isOpen": true, "content": [{"layerId": 1, "connType": "DIVERGENCE", "spoSpac": 10, "spoWidth": 10, "spoAng": 90}]}, "track": {"isOpen": true, "content": [{"layerId": 1, "connType": "DIRECT"}]}}}
  - CREEPAGE:creepage: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "creepageDistance": 0, "ignoreLayer": true}}
  - DIFFER_ENTAIL:differentialPair: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "stroWidth": {"isOpen": true, "content": [{"layerId": 1, "stroMin": 5, "stroMax": 100, "stroDef": 10}]}, "spacing": {"isOpen": true, "content": [{"layerId": 1, "spacMin": 6, "spacDef": 6}]}, "differPairLenTolerMax": 10, "toleranceUnit": "mm"}}
  - NET_LENGTH:netLength: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "netLenMin": 0, "netLenMax": 0}}
  - NET_LENGTH_TOLERANCE:netLengthTolerance: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "netLengthTolerance": 1000}}
  - OTHER:otherClearance: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "deviceClearance": 0, "thru2SmdClearance": 0, "holeClearance": 11.811}}
  - PASTE:pasteMaskExpansion: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "padTopExpan": 0, "padBotExpan": 0, "testPointTopExpan": -1000, "testPointBotExpan": -1000}}
  - PLANE:innerPlane: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "mulPad": {"isOpen": true, "content": [{"layerId": 1, "connType": "DIVERGENCE", "spoSpac": 10, "spoWidth": 10, "spoAng": 90}]}}}
  - RADIUS:viaSize: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "minRadius": 9.8425, "defRadius": 12.0079, "maxRadius": 196.8504, "minInner": 5.9055, "defInner": 6.0039, "maxInner": 124.0157}}
  - SAFE:copperThickness1oz: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "isForAll": "ALL", "safeSpacing": [{"layerId": 1, "isOpen": true, "content": [[4.0157], [5.9843, 5.9843], [5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [10, 10, 10, 10, 10, 10, 10, 10], [11.811, 6, 6, 6, 6, 6, 6, 10, 6], [6, 6, 6, 6, 6, 6, 6, 10, 11.811, 6], [6, 6, 6, 6, 6, 6, 6, 10, 6, 6, 6], [11.8, 11.8, 11.8, 11.8, 11.8, 11.8, 11.8, 10, 11.8, 11.8, 11.8], [6.929, 6.929, 6.929, 6.929, 6.929, 6.929, 6.929, 10, 6.929, 6.929, 6.929, 6.929]], "columnNames": []}]}}
  - SAFE:copperThickness2oz: {"ruleState": "NORMAL", "ruleContext": {"unit": "mm", "isForAll": "ALL", "safeSpacing": [{"layerId": 1, "isOpen": true, "content": [[7.9921], [5.9843, 5.9843], [5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843], [10, 10, 10, 10, 10, 10, 10, 10], [11.811, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 10, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 10, 5.9843, 5.9843], [5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 5.9843, 10, 5.9843, 5.9843, 5.9843], [11.811, 11.811, 11.811, 11.811, 11.811, 11.811, 11.811, 10, 11.811, 11.811, 11.811], [6.929, 6.929, 6.929, 6.929, 6.929, 6.929, 6.929, 10, 6.929, 6.929, 6.929, 6.929]], "columnNames": []}]}}
  - SOLDER:solderMaskExpansion: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "padTopExpan": 2, "padBotExpan": 2, "viaTopExpan": -1000, "viaBotExpan": -1000, "testPointTopExpan": 2, "testPointBotExpan": 2}}
  - TRACK:copperThickness1oz: {"ruleState": "DEFAULT", "ruleContext": {"unit": "mm", "track": {"isOpen": true, "content": [{"layerId": 1, "stroMin": 5, "stroDef": 10, "stroMax": 100}]}}}
  - TRACK:copperThickness2oz: {"ruleState": "NORMAL", "ruleContext": {"unit": "mm", "track": {"isOpen": true, "content": [{"layerId": 1, "stroMin": 7.9921, "stroDef": 10, "stroMax": 100}]}}}

### 4.1 板上器件（坐标为 mm；板上封装取自 PCB 实际分配的封装）

| 位号 | X | Y | 面 | 旋转(°) | 板上封装 |
|---|---|---|---|---|---|
| C1 | 32.080 | 1.778 | TOP | 0 | C0603 |
| C2 | 16.840 | 6.985 | TOP | 0 | C0603 |
| C3 | 20.650 | 17.399 | TOP | 0 | C0603 |
| C4 | 28.270 | 1.778 | TOP | 0 | C0603 |
| C5 | 24.460 | 17.399 | TOP | 0 | C0603 |
| C6 | 13.030 | 9.271 | TOP | 0 | C0603 |
| D1 | 24.511 | 21.463 | TOP | 0 | LED0603-R-RD |
| J1 | 6.096 | 14.529 | TOP | 0 | USB-C_SMD-TYPE-C-31-M-12_1 |
| J2 | 6.274 | 23.952 | TOP | 0 | CONN-SMD_2P-P2.50-WT |
| R1 | 20.701 | 1.778 | TOP | 0 | R0603 |
| R2 | 24.511 | 1.778 | TOP | 0 | R0603 |
| R3 | 20.701 | 13.335 | TOP | 0 | R0603 |
| R4 | 24.511 | 13.335 | TOP | 0 | R0603 |
| R5 | 20.701 | 21.463 | TOP | 0 | R0603 |
| R6 | 14.224 | 20.320 | TOP | 0 | R0402 |
| R7 | 17.780 | 20.320 | TOP | 0 | R0402 |
| R8 | 13.081 | 6.985 | TOP | 0 | R0603 |
| U1 | 22.606 | 7.036 | TOP | 0 | SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL |
| U2 | 31.496 | 7.036 | TOP | 0 | SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL |
| U3 | 15.240 | 14.986 | TOP | 0 | ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP |
- 封装文档 UUID 对照（`footprint_uuid` → 板上封装文档名；使用位号）：
  - `1b764a5a8bf4214d` → R0603；位号：R1, R2, R3, R4, R5, R8
  - `246d7c2d5ce992b0` → USB-C_SMD-TYPE-C-31-M-12_1；位号：J1
  - `2af3f2318ae8e1dc` → C0603；位号：C1, C2, C3, C4, C5, C6
  - `37fd8afee699e8ba` → R0402；位号：R6, R7
  - `576aa9a25178aa29` → SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL；位号：U1, U2
  - `630444c7c96a3fb1` → LED0603-R-RD；位号：D1
  - `6c079a24f5be5b7e` → CONN-SMD_2P-P2.50-WT；位号：J2
  - `befb3c8b49e2834b` → ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP；位号：U3

### 4.2 板上焊盘网络（位号.引脚号=网络）

- C1: 1=N1_TH, 2=GND
- C2: 1=VBUS, 2=GND
- C3: 1=N2_CV, 2=GND
- C4: 1=N1_CV, 2=GND
- C5: 1=N2_TH, 2=GND
- C6: 1=BAT, 2=GND
- D1: 1=GND, 2=N2_LED
- J1: 1=GND, 2=GND, 3=GND, 4=GND, A1B12=GND, A4B9=VBUS, A5=CC1, A6=(空), A7=(空), A8=(空), B1A12=GND, B4A9=VBUS, B5=CC2, B6=(空), B7=(空), B8=(空)
- J2: 1=BAT, 2=GND, 3=GND, 4=GND
- R1: 1=N1_DC, 2=VCC
- R2: 1=N1_DC, 2=N1_TH
- R3: 1=N1_OUT, 2=N2_CV
- R4: 1=N2_DC, 2=VCC
- R5: 1=N2_OUT, 2=N2_LED
- R6: 1=CC1, 2=GND
- R7: 1=CC2, 2=GND
- R8: 1=PROG, 2=GND
- U1: 1=GND, 2=N1_TH, 3=N1_OUT, 4=VCC, 5=N1_CV, 6=N1_TH, 7=N1_DC, 8=VCC
- U2: 1=GND, 2=N2_TH, 3=N2_OUT, 4=VCC, 5=N2_CV, 6=N2_TH, 7=N2_DC, 8=VCC
- U3: 1=GND, 2=PROG, 3=GND, 4=VBUS, 5=BAT, 6=(空), 7=(空), 8=VCC, 9=GND

### 4.3 各网络铜（走线段数 / 线宽 mil / 过孔数）

- BAT: 走线 10 段，线宽 10，过孔 3 个
- CC1: 走线 5 段，线宽 10，过孔 0 个
- CC2: 走线 6 段，线宽 10，过孔 2 个
- GND: 走线 71 段，线宽 10，过孔 0 个
- N1_CV: 走线 3 段，线宽 10，过孔 0 个
- N1_DC: 走线 7 段，线宽 10，过孔 0 个
- N1_OUT: 走线 4 段，线宽 10，过孔 0 个
- N1_TH: 走线 15 段，线宽 10，过孔 0 个
- N2_CV: 走线 7 段，线宽 10，过孔 2 个
- N2_DC: 走线 4 段，线宽 10，过孔 0 个
- N2_LED: 走线 1 段，线宽 10，过孔 0 个
- N2_OUT: 走线 8 段，线宽 10，过孔 0 个
- N2_TH: 走线 7 段，线宽 10，过孔 0 个
- PROG: 走线 4 段，线宽 10，过孔 0 个
- VBUS: 走线 12 段，线宽 10，过孔 0 个
- VCC: 走线 34 段，线宽 10，过孔 4 个

## 5. 生产文件

| 文件 | 大小（字节） | 文件头校验 |
|---|---|---|
| breath-led-netlist.net | 43447 | JSON 起始正常 |
| breath-led-bom.xlsx | 7633 | ZIP 魔数正常 |
| breath-led-cpl.xlsx | 8833 | ZIP 魔数正常 |
| breath-led-gerber.zip | 39532 | ZIP 魔数正常 |

Gerber 压缩包条目（15 个）: Drill_NPTH_Through.DRL, Drill_PTH_Through.DRL, Drill_PTH_Through_Via.DRL, FlyingProbeTesting.json, Gerber_BoardOutlineLayer.GKO, Gerber_BottomLayer.GBL, Gerber_BottomSilkscreenLayer.GBO, Gerber_BottomSolderMaskLayer.GBS, Gerber_DocumentLayer.GDL, Gerber_DrillDrawingLayer.GDD, Gerber_TopLayer.GTL, Gerber_TopPasteMaskLayer.GTP, Gerber_TopSilkscreenLayer.GTO, Gerber_TopSolderMaskLayer.GTS, PCB下单必读.txt

Gerber 各条目字节数:
- Drill_NPTH_Through.DRL: 238 字节
- Drill_PTH_Through.DRL: 600 字节
- Drill_PTH_Through_Via.DRL: 402 字节
- FlyingProbeTesting.json: 7789 字节
- Gerber_BoardOutlineLayer.GKO: 737 字节
- Gerber_BottomLayer.GBL: 1758 字节
- Gerber_BottomSilkscreenLayer.GBO: 631 字节
- Gerber_BottomSolderMaskLayer.GBS: 802 字节
- Gerber_DocumentLayer.GDL: 1638 字节
- Gerber_DrillDrawingLayer.GDD: 83651 字节
- Gerber_TopLayer.GTL: 9533 字节
- Gerber_TopPasteMaskLayer.GTP: 20524 字节
- Gerber_TopSilkscreenLayer.GTO: 22003 字节
- Gerber_TopSolderMaskLayer.GTS: 4237 字节
- PCB下单必读.txt: 94 字节

## 运行时归档证据事实（EDA 会话采集与官方工具输出）

> 以下内容由案例 `runtime/` 目录内归档的 JSON 原样提取，仅整理字段名、原始数值与单位换算，不含任何断言的引擎判定结论。数值对应采集时刻的工程状态，请与断言参数自行核对。

### 运行时取证元信息（来自 `runtime/evidence.json`）

- 证据来源标记 source=fresh；编辑器 CLI 版本 4.1.128；采集时间 2026-12-18T11:47:08
- 下列数据由编辑器运行时 API 在采集时刻返回并归档；与本地静态文件导出目录相互独立。

### 运行时导出的生产文件清单与 BOM 汇总（`production.files`）

> 这是采集时刻通过编辑器导出接口生成的文件记录。若前文静态目录扫描写「本工程未导出 …」，那只表示本地导出目录未落盘该文件；下方字节数与数量合计来自上述运行时导出记录。

| 导出键 | 归档文件名 | 字节数 size | 数据行数 | 数量合计 | 缺立创编号行数 |
|---|---|---|---|---|---|
| gerber | assertboard_gerber | 39529 | - | - | - |
| pcbBom | assertboard_pcb_bom.csv | 1938 | 12 | 20 | 0 |
| pcbInfo | assertboard_pcbinfo | 710 | - | - | - |
| pcbNetlist | assertboard_pcb_netlist.enet | 43451 | - | - | - |
| pnp | assertboard_pnp | 8442 | 20 | - | - |
| schBom | assertboard_sch_bom.csv | 1938 | 12 | 20 | 0 |
| schNetlist | assertboard_sch_netlist.enet | 63316 | - | - | - |

- 运行时原理图侧（sch）器件统计：器件 20 个、引脚 75 个、网络 16 个
  - 运行时统计到的唯一立创编号（12 个）：C14663, C165948, C176147, C19702, C22775, C22975, C25804, C25905, C90760, C9900002169, C9900004348, C9900005326
- 运行时PCB 侧（pcb）器件统计：器件 20 个、引脚 75 个、网络 16 个
  - 运行时统计到的唯一立创编号（12 个）：C14663, C165948, C176147, C19702, C22775, C22975, C25804, C25905, C90760, C9900002169, C9900004348, C9900005326
### 运行时原理图器件属性表（`production.sch.table`）

> 取自采集时刻编辑器器件属性表的 `lcsc`/`mpn`/`footprint`/`value` 原值；可与下节系统库 `otherProperty` 同名字段逐字段对照（空表示该侧该字段为空）。

| 位号 | 立创编号 lcsc | MPN (mpn) | Supplier Footprint (footprint) | Value (value) |
|---|---|---|---|---|
| C1 | C19702 | CL10A106KP8NNNC | 0603 | 10uF |
| C2 | C19702 | CL10A106KP8NNNC | 0603 | 10uF |
| C3 | C19702 | CL10A106KP8NNNC | 0603 | 10uF |
| C4 | C14663 | CC0603KRX7R9BB104 | 0603 | 100nF |
| C5 | C14663 | CC0603KRX7R9BB104 | 0603 | 100nF |
| C6 | C14663 | CC0603KRX7R9BB104 | 0603 | 100nF |
| D1 | C9900005326 | LED0603-R | LED0603 | (空) |
| J1 | C165948 | TYPE-C-31-M-12 | SMD | (空) |
| J2 | C9900004348 | XH2.54-2P | XH2.54-2PSMD | (空) |
| R1 | C25804 | 0603WAF1002T5E | 0603 | 10kΩ |
| R2 | C176147 | QR0603F47K0P05Z | 0603 | 47kΩ |
| R3 | C25804 | 0603WAF1002T5E | 0603 | 10kΩ |
| R4 | C176147 | QR0603F47K0P05Z | 0603 | 47kΩ |
| R5 | C22775 | 0603WAF1000T5E | 0603 | 100Ω |
| R6 | C25905 | 0402WGF5101TCE | 0402 | 5.1kΩ |
| R7 | C25905 | 0402WGF5101TCE | 0402 | 5.1kΩ |
| R8 | C22975 | 0603WAF2001T5E | 0603 | 2kΩ |
| U1 | C90760 | LMC555CMX/NOPB | SOIC-8 | (空) |
| U2 | C90760 | LMC555CMX/NOPB | SOIC-8 | (空) |
| U3 | C9900002169 | TP4056 | ESOP-8 | (空) |

### 立创系统库器件查询记录（`library`）

- 系统库 UUID：0819f05c4eef4c71ace90d822a990e87
- 系统库返回的器件条目数（按立创编号索引）：12
- 在系统库返回记录中的立创编号清单：C14663, C165948, C176147, C19702, C22775, C22975, C25804, C25905, C90760, C9900002169, C9900004348, C9900005326
- 编号对应型号名（部分示例）：C14663→CC0603KRX7R9BB104，C165948→TYPE-C-31-M-12，C176147→QR0603F47K0P05Z，C19702→CL10A106KP8NNNC，C22775→0603WAF1000T5E，C22975→0603WAF2001T5E，C25804→0603WAF1002T5E，C25905→0402WGF5101TCE，C90760→LMC555CMX/NOPB，C9900002169→TP4056，C9900004348→XH2.54-2P，C9900005326→LED0603-R

系统库 `otherProperty` 字段明细：

| 立创编号 | name | Manufacturer Part | Supplier Footprint | Value |
|---|---|---|---|---|
| C14663 | CC0603KRX7R9BB104 | CC0603KRX7R9BB104 | 0603 | 100nF |
| C165948 | TYPE-C-31-M-12 | TYPE-C-31-M-12 | SMD | (空) |
| C176147 | QR0603F47K0P05Z | QR0603F47K0P05Z | 0603 | 47kΩ |
| C19702 | CL10A106KP8NNNC | CL10A106KP8NNNC | 0603 | 10uF |
| C22775 | 0603WAF1000T5E | 0603WAF1000T5E | 0603 | 100Ω |
| C22975 | 0603WAF2001T5E | 0603WAF2001T5E | 0603 | 2kΩ |
| C25804 | 0603WAF1002T5E | 0603WAF1002T5E | 0603 | 10kΩ |
| C25905 | 0402WGF5101TCE | 0402WGF5101TCE | 0402 | 5.1kΩ |
| C90760 | LMC555CMX/NOPB | LMC555CMX/NOPB | SOIC-8 | (空) |
| C9900002169 | TP4056 | TP4056 | ESOP-8 | (空) |
| C9900004348 | XH2.54-2P | XH2.54-2P | XH2.54-2PSMD | (空) |
| C9900005326 | LED0603-R | LED0603-R | LED0603 | (空) |

### 原理图 ERC 运行时记录（`sch.pages`）

- 图页 P1：ERC 门禁接口返回值 ercGate = false；ERC 明细条数 = 2
  - 类型=warn、规则标识=ATTRMATCHCODE：1 条明细，涉及图元共 3 个
  - 类型=warn、规则标识=CHECKFLOATPIN：1 条明细，涉及图元共 8 个

### PCB 叠层与 DRC 运行时记录（`pcb.pcbs`）

- 厚度换算口径：`mm = mil × 0.0254`；区间判定时比较换算后的 mm 数值。

- PCB `PCB1`：
- 声明铜层数 copperLayerCount = 2
- 叠层总厚 totalThickness = 62.994 mil，按 1 mil = 0.0254 mm 换算为 **1.60005 mm**（原始精度 6 位有效数字为 1.60005 mm）
- 铜层与介质层厚度明细（按源单位 mil/mm 换算）：
  - 层ID 1 `Top Layer`（copper）：厚 1.379 mil = 0.0350 mm
  - 层ID 361 `Dielectric1`（dielectric）：厚 59.449 mil = 1.5100 mm
  - 层ID 2 `Bottom Layer`（copper）：厚 1.378 mil = 0.0350 mm
- PCB DRC 门禁接口返回值（`drcGate`，即 DRC 检查布尔返回）= **true**
- checkDetailed 统计：totalCount=0，failedItems=0
- DRC 分组计数（原始分组名与数量）：Clearance Error=0；Clearance Error in the same footprint=0；Physical Error=0；Differential Pair Error=0；Connection Error=0；Netlist Error=0；Panel Interference=0；Creepage Error=0

## 6. 本摘要未提供的数据（不得据此认为其不存在）

- 原理图图页与图页坐标
- 覆铜裁剪后的实际铜皮几何（只给了边框或仅部分铺铜可解析，详见 4.4）
- 器件数据手册内容
