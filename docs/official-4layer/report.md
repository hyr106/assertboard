# 验收报告：prompt-badge-4layer

生成时间：2026-12-26T17:39:50

## 汇总

| 项 | 数量 |
|---|---|
| 断言总数 | 21 |
| 通过 PASS | 17 |
| 违反 FAIL | 2 |
| 需人工确认 UNVERIFIABLE | 2 |

## 投板结论

**不可投板（NO_GO）** — 2 项阻断/重大问题未通过或关键项无法验证

- 阻断项：PB-3, PB-18
- 待确认/改进项：PB-20, PB-21
- 可判定率：19/21（90.5%）
- UNVERIFIABLE 原因分布：EVIDENCE_MISSING×2

## 运行时取证来源

- 状态：可用；来源：`archived`
- 工程清单哈希（SHA-256）：`f3da60a2263ecb8d3d2bcfd6e91969d39c775facb938a37ecbe66bf30aeb5626`
- 采集时间：2026-12-06T13:03:24；CLI 版本：4.1.126
- 外部工程：https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai @ 84560a02a06a（board/rev3-4layer）

## 违反项（需修复）

### PB-3 — PCB DRC 必须 0 违规（严格口径，不做任何豁免）

- 断言类型：`pcb_drc_detailed_clean`
- 取证来源：运行时 PCB DRC 详细结果：PCB PCB1 state=failed totalCount=1 failedItems=0；分组 Clearance Error=0、Clearance Error in the same footprint=0、Physical Error=0、Differential Pair Error=0、Connection Error=0、Netlist Error=1、Panel Interference=0、Creepage Error=0；来源 archived（CLI 4.1.126）
- **违反**：期望 'PCB DRC 各类别违规数之和为 0' / 实际 'Import Changes / Netlist Error：PCB and schematic netlist does not match. You can click on the rule name "Import Changes" to view the difference.' | 对象 (Schematic Netlist)；图层 []；位置 mil(0,0)；PCB PCB1

### PB-18 — PCB 侧每颗料都必须有立创编号（严格口径，不豁免 U6）

- 断言类型：`lcsc_coverage`
- 取证来源：pcb 侧：器件 295 个、唯一立创编号 18 个、缺编号 1 个；系统库 0819f05c4eef4c71ace90d822a990e87 命中 18/18 个编号；来源 archived（CLI 4.1.126）
- **违反**：U6 | 期望 '有立创编号' / 实际 '编号为空' | 无编号的器件无法在贴片时选料，投产会缺料

## 需人工确认（无法机械判定）

- **PB-20 [minor] [EVIDENCE_MISSING]** 18 个立创编号在嘉立创贴片库是否都有货，需人工确认
  - lib_Device.getByLcscIds 返回的 otherProperty 里没有库存/可贴装字段，CLI 侧无任何可取证的库存接口；建议验证方法：在嘉立创商城或贴片库页面逐个核对 18 个编号（C130719、C135339、C1525、C1554、C19666、C25744、C25900、C25905、C2765186、C3001172、C32713270、C45783、C52923、C5444737、C720477、C82942、C9002、C967633）是否有货
  - 补齐建议：在嘉立创商城或贴片库页面逐个核对 18 个编号（C130719、C135339、C1525、C1554、C19666、C25744、C25900、C25905、C2765186、C3001172、C32713270、C45783、C52923、C5444737、C720477、C82942、C9002、C967633）是否有货
- **PB-21 [major] [EVIDENCE_MISSING]** 换值或换封装后必须重新选型：器件的立创编号必须与它在工程里的值 / 封装 / 型号自洽
  - 267 个器件有字段未能比对（两侧均无 267 项），不能判定为一致：F1：Value（两侧均无）；J1：Value（两侧均无）；J2：Value（两侧均无）；LED1：Value（两侧均无）；LED10：Value（两侧均无）；LED100：Value（两侧均无）；LED101：Value（两侧均无）；LED102：Value（两侧均无） …（共 267 个器件）。声明字段必须在工程与系统库两侧都比中一致才算通过（可用 params.fields 限定到可比对的字段），否则需人工核对
  - 补齐建议：补齐缺失的导出文件、运行时证据或系统库属性后重新运行断言

## 通过项

| ID | 断言 | 取证 |
|---|---|---|
| PB-1 | 板子外形必须是 96.5 × 49.5 mm | 板信息文件：3800mil x 1950mil = 96.52mm x 49.53mm；来源 archived（CLI 4.1.126） |
| PB-2 | 必须是 4 层板（铜层数 = 4） | 运行时叠层：PCB PCB1 铜层数=4，铜层序列=['TOP', 'SIGNAL', 'SIGNAL', 'BOTTOM']，总厚 66.68046545454546 mil；来源 archived（CLI 4.1.126） |
| PB-4 | 除「网表一致性」这一组外，PCB DRC 其余分组必须为 0（豁免口径，豁免写在参数里） | 运行时 PCB DRC 分组：PCB PCB1 state=failed totalCount=1；分组 Clearance Error=0、Clearance Error in the same footprint=0、Physical Error=0、Differential Pair Error=0、Connection Error=0、Netlist Error=1、Panel Interference=0、Creepage Error=0；已豁免 ['Netlist Error=1']；来源 archived（CLI 4.1.126） |
| PB-5 | 原理图 ERC 不得有 error / fatalError（warning 列入证据） | 运行时 ERC：error 0 / fatalError 0 / warning 2；图页 1 张；来源 archived（CLI 4.1.126）；warning：ERC warn / ATTRMATCHCODE：U1($1I690)；ERC warn / CHECKFLOATPIN：U4, U1, U1, U1, U1, U1, U1, U1 … |
| PB-6 | 原理图器件不得重叠（画布包围盒判据） | 运行时器件重叠检查：检查器件 294 个，疑似重叠 0 对；来源 archived（CLI 4.1.126） |
| PB-7 | 原理图网表必须是 294 个器件 | 原理图网表：器件 294 个 / 引脚 717 个 / 网络 74 个；来源 archived（CLI 4.1.126） |
| PB-8 | PCB 网表必须是 295 个器件（294 + 只放在 PCB 上的 U6） | PCB 网表：器件 295 个 / 引脚 717 个 / 网络 74 个；来源 archived（CLI 4.1.126） |
| PB-9 | 除只放在 PCB 上的 U6 外，原理图与 PCB 网表必须同源（器件集合一致、引脚级网络差异 0 条） | 原理图↔PCB 网表差异：仅原理图 0 个、仅 PCB 1 个、引脚级差异 0 条；已豁免 ['U6']；来源 archived（CLI 4.1.126） |
| PB-10 | 覆铜网络必须是 L1=GND / In1=GND / In2=5V / L4=GND | 覆铜 4 块；L1(id=1):GND；In1(id=15):GND；In2(id=16):5V；L4(id=2):GND；来源 archived（CLI 4.1.126） |
| PB-11 | 256 颗 LED 必须组成 8×32 矩阵：每颗两脚都接行列网络，(行,列) 组合无缺无重 | 256 颗 LED（每颗 2 脚）；行号 8 种 / 列号 32 种；(行,列) 组合 256 个，重复 0 组；来源 archived（CLI 4.1.126） |
| PB-12 | 74 个网络必须全部完成布线（未布线 0） | 板信息文件：网络总计 74，未布线 0；来源 archived（CLI 4.1.126） |
| PB-13 | Gerber、BOM（原理图与 PCB）、坐标文件与两侧网表都必须导出且非空 | 导出文件：gerber:assertboard_gerber(513020B)；pcbBom:assertboard_pcb_bom.csv(6586B)；schBom:assertboard_sch_bom.csv(6510B)；pnp:assertboard_pnp(127988B)；schNetlist:assertboard_sch_netlist.enet(985038B)；pcbNetlist:assertboard_pcb_netlist.enet(741590B)；来源 archived（CLI 4.1.126） |
| PB-14 | PCB BOM 的数量合计必须等于 PCB 网表器件数（295） | pcbBom：19 行（分组）、数量合计 295；pcb 侧网表器件 295 个；来源 archived（CLI 4.1.126） |
| PB-15 | 原理图 BOM 的数量合计必须等于原理图网表器件数（294） | schBom：18 行（分组）、数量合计 294；schematic 侧网表器件 294 个；来源 archived（CLI 4.1.126） |
| PB-16 | 关键器件必须在位且型号 / 立创编号 / 封装符合设计意图 | 核对关键器件 12 个（命中 12 个）；来源 archived（CLI 4.1.126） |
| PB-17 | 原理图侧每颗料都必须有立创编号，且编号能在系统库查到属性 | schematic 侧：器件 294 个、唯一立创编号 18 个、缺编号 0 个；系统库 0819f05c4eef4c71ace90d822a990e87 命中 18/18 个编号；来源 archived（CLI 4.1.126） |
| PB-19 | PCB 侧除 U6（二维码，无编号）外每颗料都必须有立创编号且命中系统库（豁免口径） | pcb 侧：器件 295 个、唯一立创编号 18 个、缺编号 0 个（已豁免 ['U6']）；系统库 0819f05c4eef4c71ace90d822a990e87 命中 18/18 个编号；来源 archived（CLI 4.1.126） |
