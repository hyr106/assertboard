# 练习日志：555 呼吸灯板（breath-led）

> 嘉立创EDA「AI驱动硬件开发工具生态热身赛」赛前练习。
> 目的不只是画出一块板，而是**摸清 CLI 的真实能力边界与坑**——这些是 AssertBoard 项目的技术底座。

## 环境（已实测）

| 项 | 值 |
|---|---|
| 客户端 | `lceda-pro` 4.1.126.e878aa07，国内版，半离线 `HALF_OFFLINE` |
| 安装目录 | `D:/LCEDA Pro` |
| 桥接 | `connected:true`，`versionMatch:true` |
| 工程根白名单 | `C:/Users/Administrator/Documents/LCEDA-Pro/projects` |
| 器件库联网 | 正常 |
| Skill | `C:/Users/Administrator/.workbuddy/skills/easyeda-cli`（装在 WorkBuddy 技能目录，非 README 说的 `.claude/skills`） |

### 升级前后的关键差异（4.1.105 → 4.1.126）

4.1.105 **缺失**、4.1.126 才有的 API：

| API | 引入版本 | 缺失后果 |
|---|---|---|
| `SCH_SourceDocument.waitForPersistReady` | 4.1.106 | 无法确认数据落盘 |
| `SCH_SourceDocument.getPersistState` | 4.1.106 | 同上 |
| `SCH_Document.waitForAllDocsConsistent` | 4.1.118 | DRC/网表可能读到旧数据 |
| `SCH_SourcePin.setNoConnect` | — | 无法标记悬空引脚 |
| `SCH_Document.checkComponentOverlaps` | — | 无法查器件重叠 |
| `mode query` 子命令 | — | 无法读运行模式 |

**结论：4.1.105 画板可行但无法给出可信验收。升级是必要前提。**

---

## 已发现的 CLI 缺陷（对 AssertBoard 极重要）

### 缺陷 1：`LIB_Device.batchSearchDevices` 内部错误
```
{"code":"EXECUTION_ERROR","message":"unexpected batch-search response shape: \"result.lists\" is not an array",
 "cause":{"name":"SYS_ApiError","code":"INTERNAL_ERROR"}}
```
官方文档推荐批量选型用它，实际直接报 `INTERNAL_ERROR`。**必须回退到逐个 `search` 或 `getByLcscIds`。**

### 缺陷 2：`supplierId` 顶层字段已废弃但仍返回
`LIB_Device.search` 返回的 `item.supplierId` 有值，但文档明确说该字段已废弃，
真实编号在 `otherProperty['Supplier Part']`。二者多数情况一致，但**不能依赖顶层字段**。

### 缺陷 3：模糊搜索对阻值/容值命中极差
搜索 `0603 10KΩ` 返回：0603 电容（C9900021180）、2W 水泥电阻、BGA 排阻。
搜索 `47K 0603` 返回 MELF 电阻、直插电阻。
**被动器件选型必须用 `getByLcscIds` 按已知编号精确查询**，
或用 `searchByProperties`（会退化为关键字+本地过滤，结果可能不等价）。

### 缺陷 4：`createProject` 后 `waitForReady` 假失败
`createProject` 返回 UUID 后立即 `waitForReady(uuid, 60000)` → `false`，
`getAllProjectsUuid()` → 空数组，`getCurrentProjectInfo()` → `null`。
但**磁盘文件已正确生成**（`.eprj3` 内容完整）。
必须 `session close --destroy` 后用 `open --path` 重新打开才正常。
重新打开后 `readyState:"ready"`，且**客户端自动创建了 Board1/Schematic1/P1/PCB1**。

### 缺陷 5：加载瞬间的时序假象
`open --path` 后立刻 `getCurrentProjectInfo()` 仍可能返回 `null`，
但同一批次的 `getReadyState()` 已返回 `"ready"`。**不能凭单次 null 判定失败**，需重试。

---

## 设计方案（方案 B：双 555 真呼吸）

### 关键设计陷阱：NE555 不能用
NE555 工作电压 **4.5V–16V**，单节锂电 3.0–4.2V，**直接供电不工作**。
改用 **LMC555**（CMOS，工作电压可低至 1.5V）。
> 这正是 AI 画板最易犯的错——不查数据手册的电气参数。AssertBoard 的「数据手册参数类断言」就针对这类缺陷。

### 电路拓扑
- **U1 LMC555**：低频无稳态，~1.4Hz（R1=10k, R2=47k, C=10µF）。其定时电容电压在 1/3 VCC 与 2/3 VCC 间指数充放电。
- **U2 LMC555**：高频无稳态，~138Hz（R=10k, R2=47k, C=100nF）。**CV 脚（pin5）被 U1 的缓变电压调制** → 占空比平滑起伏 → 真 PWM 呼吸。
- **LED 直接由 U2 pin3 驱动**（LMC555 CMOS 轨到轨输出，电流足够），**省去 MOSFET**。

### 重要设计注意点
不能把 U1 定时电容直接接 U2 的 CV 脚：CV 脚内部是 5k-5k-5k 分压器抽头，
等效阻抗约 3.3kΩ，会严重拉偏 U1 定时。改由 **U1 pin3（低阻抗）经 R-C 滤波**送入 CV。

### 充电与接口
- TP4056 PROG 接 2kΩ → 充电电流约 580mA（比默认 1A 对小容量电池更稳妥）
- Type-C CC1/CC2 各接 5.1kΩ 下拉，识别为受电设备

## 选型（全部经 getByLcscIds 精确核对，13/13 命中）

| 位号 | 器件 | 立创编号 | 值/封装 | 类别 |
|---|---|---|---|---|
| U1,U2 | LMC555CMX/NOPB | C90760 | SOIC-8 | Extended |
| U3 | TP4056 | C9900002169 | ESOP-8 | Extended |
| J1 | TYPE-C-31-M-12 | C165948 | SMD | Extended |
| J2 | XH2.54-2P | C9900004348 | XH2.54-2PSMD | Extended |
| D1 | LED0603-R | C9900005326 | LED0603 | Extended |
| R | 0603WAF1002T5E | C25804 | 10kΩ 0603 | Basic |
| R | QR0603F47K0P05Z | C176147 | 47kΩ 0603 | Extended |
| R | 0603WAF2001T5E | C22975 | 2kΩ 0603 | Basic |
| R | 0402WGF5101TCE | C25905 | 5.1kΩ 0402 | Basic |
| R | 0603WAF1000T5E | C22775 | 100Ω 0603 | Basic |
| C | CC0603KRX7R9BB104 | C14663 | 100nF 0603 | Basic |
| C | CL10A106KP8NNNC | C19702 | 10µF 0603 | Basic |

---

## 原理图阶段踩到的坑（AssertBoard 的核心素材）

### 坑 1：符号引脚坐标重合 ≠ 电气连接
电源符号锚点与器件引脚坐标完全重合时，网表仍显示**未连接**。
必须用导线连接，导线端点落在符号引脚坐标上（符号引脚就在锚点处）。
验证：`addNetFlag` 后 pin8.net 为空 → 加一段短线后变为 `VCC`。

### 坑 2：同名多引脚被覆盖（Type-C 的致命陷阱）
`getGeometry` 按 `pinName` 建索引时，**同名引脚互相覆盖**。
TYPE-C-31-M-12 有 **两个 VBUS**（A4B9/B4A9）和 **两个 GND**（A1B12/B1A12）。
按 pinName 索引只会拿到一个 → 另一个悬空 → **板子不工作**。
**必须按 `pinNumber` 索引。**

### 坑 3：标签锚点邻近会被判定为同一网络（踩了 3 次）
器件引脚间距 10 单位时，给相邻引脚都加标签（锚点相距 10），
结果 PROG 和 CC2 被 GND 吞掉。
**解法：差异化引线长度**，让各标签锚点 X 坐标错开：
U3 左侧 VCC→x=250、GND→x=220、PROG→x=190、TEMP→x=160。
> 这是 AI 画板极易产生且**极难人工发现**的缺陷——网表看起来"有网络"，但归属错误。

### 坑 4：`add` 只绑定 Symbol，不绑定 Device/Footprint
13 个器件出现 `MISSDEVICE`(error) + `MISSFOOTPRINT`(fatalError)。
原因：`add` 按 name 匹配时，多个器件共用同名符号，只取了 Symbol。
**解法：`SCH_SourcePrimitiveComponent.replace`**，传完整 libraryUuid + name。
注意 `replace` 的 `primitiveId` 是 **Source 层 ID**（放置时返回的），
不是网表里的 `Unique ID`（ggeN）——用错会报 `PRIMITIVE_NOT_FOUND`。

### 坑 5：T 型连接不渲染 junction，DRC 报 SHOWDANDLING
文档已警告，实测复现。横线与竖线端点落在横线中段时电气连通但不渲染 junction。
**本项目最终通过"每条导线独立成段 + 标签连接"规避。**

### 坑 6：导线删除是级联的
删除导线会连带删除其 NET 标签图元。
清理时容易误删其他网络——曾误删 C5 地线导致 C5.2 掉出 GND，**必须每次清理后重新验收网表**。

### 坑 7：`getElementsInRegion` 是唯一的全页查询入口
选项字段名是 `minX/minY/maxX/maxY`（不是 x1/y1）。
返回结构含 `type`（Wire/NetLabel）、`net`、`line`、`parentId`。
超框图元、悬空导线都靠它定位。

### 坑 8：`SCH_Drc.check` 字段名是 `rule` 不是 `code`
返回数组元素：`{type, rule, primitives:[{primitiveId, sheet, name}]}`。
`type` 取值 `fatalError` / `error` / `warn`。

---

## 原理图验收结果（ERC）

| 阶段 | error | fatalError | warn |
|---|---|---|---|
| 初次 | 13 | 13 | 9 |
| replace 修复 Device 后 | 0 | 0 | 9 |
| 最终 | **0** | **0** | **2** |

剩余 2 条 warning：
- `ATTRMATCHCODE`（1）：C4/C5/C6 属性匹配提示
- `CHECKFLOATPIN`（1）：悬空引脚 = Type-C 的 DP/DN/SBU ×6 + TP4056 的 STDBY/CHRG ×2，**均为设计预期**

## 最终网表（16 网络 / 20 器件）

| 网络 | 组成 |
|---|---|
| VBUS | J1.A4B9, J1.B4A9, U3.4(VCC), C2.1 |
| GND | 24 脚（含 J1 双 GND + 4 屏蔽脚 + U3.9 散热焊盘） |
| CC1 | J1.A5 → R6.1（R6.2→GND，5.1kΩ 下拉） |
| CC2 | J1.B5 → R7.1（R7.2→GND，5.1kΩ 下拉） |
| PROG | U3.2 → R8.1（R8.2→GND，2kΩ → 580mA） |
| BAT | U3.5 → J2.1 + C6.1 |
| VCC | U1.4, U1.8, U2.4, U2.8, U3.8, R1.2, R4.2 |
| N1_DC | U1.7, R1.1, R2.1 |
| N1_TH | U1.2, U1.6, R2.2, C1.1 |
| N1_CV | U1.5, C4.1 |
| N1_OUT | U1.3, R3.1 |
| N2_DC | U2.7, R4.1 |
| N2_TH | U2.2, U2.6, C5.1 |
| N2_CV | U2.5, R3.2, C3.1 |
| N2_OUT | U2.3, R5.1 |
| N2_LED | R5.2 → D1.2(K)，D1.1(A)→GND |

关键拓扑校验：
- U1/U2 的 **TH 与 DC 未短接**（经 R2/R4 分开）→ 无稳态振荡正确
- U1 输出经 R3 调制 U2 的 CV 脚 → 真 PWM 呼吸
- C1/C5 定时电容接 TH 节点，另一端接地

## 进度

- [x] 环境验证与版本升级（4.1.105 → 4.1.126）
- [x] CLI 能力边界核查
- [x] 器件选型（13 种 / 20 个，全部核对）
- [x] 工程创建 `breath-led`（UUID `9b801fde...deb81c`）
- [x] 工程加载验证（Board1/Schematic1/P1/PCB1 已自动创建）
- [x] 原理图绘制（20 器件 / 16 网络 / ERC 0 error）
- [x] PCB 板框 + 布局（40×30mm 双面板，20 器件零重叠零越界）
- [x] 自动布线（布通率 100%，198 条导线）
- [x] DRC 清零 + 生产文件导出（Gerber / BOM / 坐标 / 网表）
- [x] 复盘

---

# PCB 阶段

## PCB API 能力边界（实测，与 skill 标注「alpha」有出入）

### 关键结论：Source 层不可用，但画布层完整
`PCB_SourcePrimitiveComponent` **确实没有任何方法下发到 help**（skill 标注属实），
`doc api --search PCB_Source` 只返回 3 个选项/结果类型，无可用方法。

**但画布层接口是完整的**，这才是 PCB 自动化的实际入口：

| 类 | 方法 |
|---|---|
| `PCB_PrimitiveComponent` | create/delete/modify/get/getAll/getAllPinsByPrimitiveId |
| `PCB_PrimitiveLine` | create/delete/modify/get/getAllPrimitiveId/getAll |
| `PCB_PrimitivePolyline` | 同上 |
| `PCB_PrimitivePad` | 同上 |
| `PCB_Document` | importChanges / autoLayout / autoRouting / startAutoRouting / getAutoJobStatus / save / clearRouting 等 31 个方法 |

### 板框绘制方式
`PCB_PrimitivePolyline.create(net, layer, polygon, lineWidth, primitiveLock)`
- 板框层 `EPCB_LayerId.BOARD_OUTLINE = 11`
- 多边形用 `eda.pcb_MathPolygon.createPolygon([x0,y0,'L', x1,y1, ...])`
- **多边形必须首尾重复坐标才闭合**（`0,0 → W,0 → W,H → 0,H → 0,0`），否则只是折线
- **`lineWidth` 不能为 0**（传 0 会让 `create` 返回 `null`，报 `Cannot read properties of null`）
- **PCB 数据单位是 mil**（1mm = 39.3700787mil）

### 原理图 → PCB 的正确路径
**不是** `PCB_SourcePrimitiveComponent.add`（无此方法），而是：
```
eda.pcb_Document.importChanges(undefined, true)   // force=true 跳过弹窗并等待完成
```
实测 2.4 秒完成，20 个器件全部导入，封装与网表自动关联。
**不做这一步 PCB 是空的**——`importChanges` 是 PCB 自动化的必经入口。

## PCB 阶段踩到的坑

### 坑 9：`getState_BBox` / `getState_Mirror` 不存在
`IPCB_PrimitiveComponent` 的真实方法只有：
`getState_PrimitiveId / Component / Footprint / Layer / X / Y / Rotation / PrimitiveLock /
AddIntoBom / Model3D / Designator / Pads / Name / UniqueId / Manufacturer / ManufacturerId /
Supplier / SupplierId / OtherProperty`
**没有 `BBox` 和 `Mirror`。** 需要包围盒时用 `getAllPins()` 拿焊盘坐标自行推算。

### 坑 10：DRC 间距错误必须看 `errData`，不能只看错误名
`pcb_Drc.check(true,false,true)` 返回分组树（顶层数组长度是**类别数**不是错误总数）：
```
[{name:"Clearance Error", count:2, list:[...]}, {name:"Connection Error", count:66, list:[...]}]
```
每类下还有一层按网络/规则分的子组。真实定位信息在叶子节点的
`obj2.suffix`（如 `"SMD Pad"(BAT): J2_1`）和 `pos`（`{x,y}`）。
> 只看 `count` 无法定位问题器件——必须下钻到 `list[].list[]`。

### 坑 11：连接器必须贴板边，不能套用通用边距规则
我用「焊盘外扩 25mil + 距板框 45mil」的自定规则做越界检查，
把 J1（Type-C）和 J2（电池座）判为越界。但 **DRC 并未报间距错误**——
连接器本就该贴板边。**自定的几何规则不能替代 DRC 判定。**

真正的间距错误是另一回事：J2 底部焊盘距板框 **0mil**（要求 ≥11.8mil），
这是因为 J2 锚点 y=1000 + 外壳固定脚下探超出了板框。**必须用 DRC 定位，不能凭几何估算。**

### 坑 12：手工调布局会陷入「按下葫芦浮起瓢」
我连续 6 轮手工微调坐标，每轮修掉的重叠都会制造新的重叠。
**根因：0603 阻容的实际占位比我估算的宽**（焊盘跨距 60mil + 本体，需按 120×60mil 规划，
而非 60×30mil）。

**有效解法：写一个区域内布局求解器。**
```
for 每个器件（按面积从大到小）:
  for cy in 区域内网格:
    for cx in 区域内网格:
      if 包围盒(含 GAP) 不与已放置器件重叠: 记录位置, break
```
把板子按信号流向划成功能区（电源输入 / 振荡 / 调制输出），
器件只在各自区域内求解——**既保证拓扑合理，又保证间距合法**。
20 个器件一次求解成功，零重叠零越界。

### 坑 13：`autoRouting` 必须走作业模型，不能用阻塞接口
`PCB_Document.autoRouting()` 有 **900 秒硬上限**，`--timeout` 无法覆盖，
且**超时/取消都不保留已算出的几何**。
正确做法：
```
const h = await eda.pcb_Document.startAutoRouting({optimization:1, layers:[1,2]});
// 立即返回 jobId，后续轮询
await eda.pcb_Document.getAutoJobStatus(jobId)  // {state, progress, result}
```
实测：40×30mm / 20 器件 / 16 网络 → **约 40 秒完成，布通率 100%**（`routabitity:1`），生成 198 条导线。
`optimization` 取值：`FASTER=0` / `COMPLETION=1` / `ULTRA_FAST=2`（后者只能走作业模型）。

## DFM：**个人版不可用**（对 AssertBoard 选题有实质影响）

```
PCB_Dfm.checkDfm()          → SYS_ApiError: DFM 仅在私有化构建可用
PCB_Dfm.getDfmAvailability()→ SYS_ApiError: 扩展 API 不可用
PCB_Dfm.getDfmRules()       → SYS_ApiError: DFM 仅在私有化构建可用
```
文档标注「仅私有化构建可用」，实测确认。

**影响**：我原先在项目目标简述里把 DFM 列为取证能力之一，**这条在个人版拿不到**。
AssertBoard 的取证来源应调整为：网表 / 器件属性 / 封装几何 / 焊盘坐标 / DRC / 生产文件，
DFM 只能作为「私有化环境下的可选增强」，不能在验收表里承诺。

## 导出生产文件（实测全部成功）

导出接口 `PCB_ManufactureData.*` 返回 `File` 对象，**`invoke` 沙箱内禁用 `node:fs`**
（`Failed to fetch dynamically imported module: node:fs`），
`SYS_FileSystem.saveFile` 走浏览器/Electron 下载（非交互环境不可靠）。

**可行落盘路径：把 File 转 base64 随 JSON 返回，在宿主侧解码写盘。**
```js
const b=new Uint8Array(await f.arrayBuffer());
let s=""; for(let i=0;i<b.length;i+=0x8000) s+=String.fromCharCode.apply(null,b.subarray(i,i+0x8000));
return btoa(s);
```

| 文件 | 大小 | 魔数校验 | 内容 |
|---|---|---|---|
| `breath-led-gerber.zip` | 39532 B | `504b0304` (ZIP) | 15 个条目：GTL/GBL/GTO/GBO/GTS/GBS/GTP/GKO/GDL/GDD + 3 个 DRL + 飞针测试 json + 下单必读 |
| `breath-led-bom.xlsx` | 7633 B | `504b0304` | 12 类物料 / 20 器件，全部带立创编号 |
| `breath-led-cpl.xlsx` | 8833 B | `504b0304` | 20 行坐标（mm，含 Mid/Ref/Pad X/Y、层、旋转） |
| `breath-led-netlist.net` | 43451 B | `7b0a2020` (JSON) | JLCEDA 格式网表，可直接解析 |

### 坑 14：BOM / 坐标的 csv 实际是 UTF-16LE
文档已警告：`fileType='csv'` 时 BOM 是 UTF-16（`b"\xff\xfe"` 魔数），
坐标文件是 UTF-16LE + TAB 分隔且**无扩展名**。
**直接用 `xlsx` 最省事**，免去编码判定。

### 坑 15：首次导出调用会超时
第一次调 `getBomFile` 90 秒超时（`REQUEST_TIMEOUT`），但**会话并未卡死**
（`doctor` 正常、invoke 仍响应）。重试一次 180ms 就成功。
**判断：首次调用有初始化开销，不是接口不可用。** 遇到超时先验会话存活性再重试，不要直接判定失败。

## PCB 验收结果

| 项 | 结果 |
|---|---|
| DRC 门禁 `check(true,false,false)` | **`true`** |
| DRC 详细 | **0 项**（起始 2 间距 + 67 连接） |
| 布通率 | **100%** |
| 导线数 | 198 |
| 器件数 | 20 |
| 重叠 / 越界 | 0 / 0 |

### 网表一致性交叉验证（原理图 vs PCB）
用导出的 PCB 网表独立解析，与原理图网表逐项比对：
**20 器件 / 16 网络 / 8 悬空引脚，全部一致，导入零丢失。**

## 我自己的两个选型失误（如实记录）

日志第 97-99 行的选型表里我记的阻值/封装，与最终 BOM 实际值有偏差：

| 位号 | 我设计时认为 | BOM 实际值 | 影响 |
|---|---|---|---|
| R5（LED 限流） | 220Ω | **100Ω** | 3.7V 下 LED 电流约 17mA（(3.7-2.0)/100）。LMC555 输出能力约 100mA，**安全可接受**，但偏离原设计 |
| R6/R7（CC 下拉） | 0603 | **0402** | 焊盘跨距 34mil 而非 60mil，这就是我布局时估算尺寸出错的原因 |

**根因**：选型阶段我用模糊关键词搜索，`C22775` / `C25905` 这两个编号被搜出来时
我直接采信了，没用 `getByLcscIds` 核对 `Value` 和 `Supplier Footprint`。
**这正好是一个真实的「AI 选型缺陷」样本**——编号对了，但值和封装与设计意图不符。
如果 AssertBoard 早一步存在，它会直接报出这两条。

## 产物位置

```
C:/Users/Administrator/Documents/LCEDA-Pro/projects/breath-led/
├── breath-led.eprj3            工程主文件
├── sch/Schematic1/P1.esch2    原理图
├── pcb/PCB1.epcb2             PCB（439 KB）
└── export/
    ├── breath-led-gerber.zip  制版文件（15 条目）
    ├── breath-led-bom.xlsx    BOM（12 类物料）
    ├── breath-led-cpl.xlsx    贴片坐标（20 行）
    └── breath-led-netlist.net 网表（JLCEDA JSON）
```

---

# 复盘：AssertBoard 的技术底座（练习的真实价值）

## 可机械判定的断言类型（有实测依据）

| 断言类型 | 判定依据 | 可靠性 |
|---|---|---|
| 网表连通性（该接的接了） | `sch_Netlist.getNetlist('JLCEDA')` 解析 `pinInfoMap[pin].net` | **高**，有 2 次独立交叉验证 |
| 引脚悬空 | 同上，`net` 为空 | **高** |
| 器件值/封装/立创编号 | `lib_Device.getByLcscIds` 的 `otherProperty` | **高** |
| 电源/地符号连接 | 同网表 | **高** |
| 器件重叠 | 焊盘包围盒几何计算 / `sch_Document.checkComponentOverlaps` | **高** |
| 图元越框 | `sch_Drc.check` 的 `OBJECTOUTSIDESHEET` | **高** |
| PCB 间距/连接 | `pcb_Drc.check` 详细模式 | **高** |
| 封装与 BOM 匹配 | BOM 导出 vs 器件属性 | **高** |
| 布通率 | `getAutoJobStatus` 的 `routabitity` | **高** |

## 关键实现约束（踩过才知道）

1. **读数时机**：`waitForPersistReady` + `waitForAllDocsConsistent` 必须成对使用，
   缺一个就会读到旧数据。这两个 API 4.1.106/4.1.118 才有——**客户端版本是硬门槛**。
2. **同名多引脚必须按 `pinNumber` 索引**——Type-C 双 VBUS/双 GND 是最高频的 AI 画板缺陷。
3. **标签邻近误判是隐性缺陷**：网表「有网络」但归属错误，人工几乎发现不了。
   这类缺陷只有交叉验证能抓——正是 AssertBoard 的价值所在。
4. **必须以工程真实数据为唯一依据**：网表/器件属性/DRC 都可回读，
   而 `PCB_Dfm` 在个人版不可用（不能承诺）。
5. **PCB 断言可基于画布层 API**：`PCB_PrimitiveComponent.getAllPins()` 能拿到焊盘绝对坐标，
   足够做布局/间距/连通性断言。

## 尚不可机械判定的（必须在验收表里诚实标注）

- **电路功能正确性**（555 会不会振荡、呼吸效果好不好看）——需仿真或实测，CLI 无 SPICE
- **时序参数是否合理**（1.4Hz / 138Hz 是否符合意图）——可算但需人确认意图
- **模拟性能**（LED 亮度曲线是否平滑）——无客观判据
- **DFM 工艺问题**——个人版 API 不可用

## CLI 缺陷汇总（15 个，均已实测）

| # | 缺陷 | 影响 |
|---|---|---|
| 1 | `batchSearchDevices` 报 INTERNAL_ERROR | 批量选型不可用 |
| 2 | `supplierId` 顶层字段已废弃但仍返回 | 误用会拿到错编号 |
| 3 | 模糊搜索对阻值/容值命中极差 | 必须用编号精确查询 |
| 4 | `createProject` 后 `waitForReady` 假失败 | 需重开会话 |
| 5 | 加载瞬间时序假象（单次 null） | 需重试 |
| 6 | `doc api` 枚举显示成员名，实际要传枚举值 | 照文档写全踩坑（`POWER` vs `Power`） |
| 7 | 符号坐标重合 ≠ 电气连接 | 必须加导线 |
| 8 | 同名多引脚按 pinName 索引会覆盖 | 板子不工作 |
| 9 | 标签锚点邻近被判定为同一网络 | 隐性网络归属错误 |
| 10 | `add` 只绑 Symbol 不绑 Device | 缺封装，DRC fatalError |
| 11 | T 型连接不渲染 junction | DRC 报 SHOWDANDLING |
| 12 | 导线删除级联删标签 | 清理易误伤 |
| 13 | `getState_BBox` / `getState_Mirror` 不存在 | 需自行推算包围盒 |
| 14 | BOM/坐标 csv 是 UTF-16LE | 用 xlsx 规避 |
| 15 | 首次导出调用超时（非不可用） | 重试即可 |

---

# 2026-12-05 追加：PCB 层取证（解析 `.epcb2`）

## 为什么要做这一层

网表只描述电气连接意图，生产文件只描述导出结果，**PCB 文件是唯一的物理实现证据**。
只查网表无法发现：原理图改过但 PCB 未同步、网络只有焊盘没有铜、器件摆出板框、线宽低于规则下限。
DRC 报告可能来自缓存，也可能只统计飞线数量——不能作为唯一依据。

## `.epcb2` 格式实测结论

| 项 | 实测结论 |
|---|---|
| 整体结构 | 多文档拼接文本，每行 `{"type","id"}||{body}|`，以 `DOCHEAD` 分块，共 33 块 |
| **哪一块是 PCB** | **最后一块**（533 条记录）；前面 32 块是符号库与封装库。整文件当一个文档解析会得到错误结果 |
| 长度单位 | **mil**（1 mil = 0.0254 mm）。与练习时记录的「PCB 数据单位是 mil」一致 |
| 坐标轴 | y 轴向上（`CANVAS.yAxisDirection = "up"`） |
| 板框 | `POLY` 记录且 `layerId = 11`（Board Outline），`path` 形如 `[0,0,"L",0,1181,1575,1181,1575,0,0,0]` |
| 器件实例 | `COMPONENT`（`id`/`x`/`y`/`angle`/`layerId`），**位号不在其中**，在 `ATTR` 记录里按 `parentId` 关联、`key = "Designator"` |
| 焊盘网络 | `PAD_NET`，`id` 为 JSON 数组字符串 `["PAD_NET",componentId,pinNumber,padId]`，body 的 `padNet` 是网络名 |
| 焊盘几何 | 在**封装库文档**里（按 `ATTR key="Footprint"` 的 uuid 找到对应 `DOCHEAD.uuid` 的那一块），`PAD` 记录含 `centerX/centerY`（相对封装原点）、`num`（引脚号）、`defaultPad.width/height` |
| 走线 | `LINE`：`netName` / `layerId` / `width` / 起止坐标 |
| 过孔 | `VIA`：`netName` / `holeDiameter` / `viaDiameter` / 中心坐标 |
| 设计规则 | `RULE`，`id` 为 `["RULE",类别,名称]`，如 `TRACK:copperThickness1oz` 内含 `stroMin/stroDef/stroMax` |

### 踩坑：记录的 `id` 是 JSON 数组字符串，不是数组

`PAD_NET` 与 `RULE` 的 `id` 形如 `'["PAD_NET","0dd368e35f0b8535","2","e14"]'`，
直接当数组用会拿到空结果（焊盘数 0、规则数 0），而且**不会报错**——只会让所有 PCB 断言静默变空。
必须 `json.loads` 后再取下标。

### 焊盘绝对坐标还原

```
绝对坐标 = 器件坐标 + R(器件 angle) · 焊盘相对坐标
```

验证：C1 器件 `x = 1263 mil`，pad1 相对 `-27.56 mil` → `1235.44 mil = 31.38 mm`，
与坐标文件 `Pad X = 31.38mm` 完全一致。**20 个器件的首脚坐标全部零误差吻合**。

### 解析结果与独立来源交叉印证

| 项 | 解析结果 | 独立来源 | 结论 |
|---|---|---|---|
| 走线数 | 198 段 | 练习记录「自动布线生成 198 条导线」 | 吻合 |
| 板框 | 1575×1181 mil = 40.005×29.997mm | 设计说明 40×30mm | 吻合 |
| 器件数 | 20 | 网表 20 / 坐标文件 20 | 吻合 |
| 焊盘数 | 75 | 网表引脚总数 75 | 吻合 |
| 焊盘网络 | 75/75 与网表一致 | 网表 `pinInfoMap` | 吻合 |

## 铜连通性重建（不采信 DRC）

判定规则（保守，宁可判连通也不轻易报 FAIL）：

- 走线-走线：**同层**，且中心线最小距离 ≤ (w1 + w2) / 2
- 走线-焊盘：中心线到焊盘中心距离 ≤ 焊盘外接圆半径 + w / 2，且层兼容
- 走线-过孔：距离 ≤ 过孔半径 + w / 2（通孔，任意层）
- 过孔-焊盘 / 过孔-过孔：距离 ≤ 半径之和
- 层兼容：通孔焊盘（layerId 12 或有孔）任意层；贴片焊盘要求同层

实测：16 个网络全部单一连通分组。

### 对抗性验证（不做这一步，结论不可信）

| 验证 | 做法 | 结果 |
|---|---|---|
| 缺陷注入 | 删除 `N2_LED` 唯一走线 | 检出分裂 |
| 缺陷注入 | 删除 `CC1` 一条走线 | 检出分裂 |
| 缺陷注入 | 把 `VBUS` 一条走线改成别的网络 | 检出分裂 |
| 层语义 | 把 7 个无过孔网络的走线全部换到底层 | 7 个网络全部断开（贴片焊盘不与底层走线导通） |
| 阈值敏感性 | 判定容差整体收紧 4 倍 | 结论不变 |
| 阈值敏感性 | 焊盘判定收紧到内切圆 | 结论不变 |
| 极端收紧 | 线宽容差归零（仅中心线重合才算连） | `GND`/`VBUS` 分裂——说明存在靠铜带重叠导通的 T 型连接（中心线距离 4.9~8.1mil < 10mil 线宽），属真实导通 |

**结论**：连通性判定对注入缺陷敏感，且当前工程的"全部连通"结论不依赖宽松假设。

### 已知局限

- 不解析铺铜（`POLY` 铜皮区域）：靠铺铜连通的网络会被误判为未连通。
- 焊盘用外接圆近似，旋转矩形焊盘略被放宽；弧形走线未建模（本案例无）。
- **旋转方向与底层镜像无法从本案例证伪**（20 个器件全在顶层、角度全为 0）。
  处理方式：不当作事实，由 `pcb_cpl_match` 断言用坐标文件反向校验——
  公式若错，该断言 FAIL，而不是让其它 PCB 断言给出错误 PASS。

## 新增断言类型（8 类）

`pcb_board_size` · `pcb_layer_count` · `pcb_net_sync` · `pcb_net_routed` ·
`pcb_component_inside_board` · `pcb_cpl_match` · `pcb_track_width` · `pcb_via_size`

设计要点：

- **不做自定边距越界判定**。练习坑 11 已证明「焊盘外扩 25mil + 距板框 45mil」会把贴边连接器误判为越界，
  而 DRC 并未报错。因此 `pcb_component_inside_board` 默认只要求焊盘中心在板框内（`margin_mm = 0`）。
- **证据缺失不伪装通过**：未提供 PCB 文件时，8 类断言全部返回 `UNVERIFIABLE`；参数缺失返回 `ERROR`。
- 规格表与参数类型同步（`prompt.KIND_SPECS` / `PARAM_TYPES`），导入时交叉校验，新增 `number` 类型校验。

---

# 2026-12-05 追加：缺陷注入对照实验（案例 2）

## 做法

复制案例 1 工程文件（只复制引擎读取的 `export/` 与 `pcb/`），用脚本精确改写：

| 层 | 改写方式 |
|---|---|
| 网表 | 读 JSON → 改 `props` / `pinInfoMap` → 写回 |
| PCB | 逐行解析 `head||body|`，按条件改 body 或丢弃整行 |
| BOM | 重写 `xl/worksheets/sheet1.xml`，正则删除目标 `<row>` |
| 坐标 | 追加 `sharedStrings.xml` 条目 + 只改目标单元格索引（不改既有条目，避免影响共享该字符串的其它单元格） |
| Gerber | 改前 4 字节魔数 |

**源案例目录只读**；断言集的 `project` 路径改写为变体内部相对路径，
否则 `engine._resolve` 的向上回溯策略会找到**原始文件**，实验静默失效。

## 踩坑：注入"跑完了"不等于"生效了"

D07（PCB 未与原理图同步）第一轮显示**漏检**。排查发现不是断言缺陷，而是注入根本没生效：
`PAD_NET` 记录的 `id` 是 JSON 数组字符串 `["PAD_NET",componentId,pin,padId]`，
注入脚本用整个 `id` 去查位号映射，查不到 → 条件不匹配 → 一行都没改。

**这类失败最危险**：脚本正常退出、文件格式合法、解析器读得到，
报告却把"没注入"记成"没检出"，直接得出错误的检出率结论。

修复与固化：

1. `PAD_NET` 改为解析 `id` 取 `componentId` 再查位号。
2. **每个缺陷增加注入后回读校验**（`Defect.verify`）：用取证解析器重新读文件，
   确认目标数据确实改变；不通过直接抛 `InjectionError`。
3. `run_study` 捕获注入异常并记入 `error` 字段，**不静默跳过、不算成未检出**。
4. 测试固化：每个缺陷必须有 `verify`；源案例文件哈希前后一致。

## 实测结果

| 指标 | 结果 |
|---|---|
| 检出率 | 12 / 13 = 92.3% |
| 有预期断言的缺陷命中 | 12 / 12 |
| 对照组（不注入）新 FAIL | 无（零误报） |
| 完全未检出 | D02（意图未规定 R8 封装，如实保留为盲区） |

**三类只有 PCB 层能检出的缺陷全部命中**：PCB 未同步（B3-2）、网络未布通（B3-3）、
器件越框（B3-4 + B3-5）。这三类网表自洽、ERC/DRC 通过。

**附带检出全部核实为真实连带影响，不是误报**：
改网表 → PCB 同步断言 FAIL；改焊盘网络 / 移动器件 → 该网络铜连通性 FAIL。

## 关于盲区 D02 的处理原则

R8 封装改为 0402 未被检出，因为设计意图只规定了 R6/R7 的封装。
**没有补一条没有意图依据的断言去抬高检出率**——断言集不覆盖意图之外的要求，
这是设计边界，不是缺陷。盲区如实写进报告。

---

# 2026-12-05 追加：断言集质量量化与一个静默降级缺陷

## 做法

把案例 2 的 13 个注入变体当作标尺，对每套断言集（手写 + 4 份已归档的模型生成结果）
分别跑一遍，统计「相对该断言集自身基线的新 FAIL」。

关键实现细节：断言集的 `project` 路径必须改写为指向变体目录。
否则 `engine._resolve` 的向上回溯策略会找到原始案例文件，
13 个变体退化成同一个工程，全部检出数变成 0 且不报错。

## 结果

| 断言集 | 非 PCB 层 | PCB 层 | 总检出 |
|---|---|---|---|
| 手写断言集 | 8 / 9 | 4 / 4 | 12 / 13 |
| gpt-6.2-astra | 8 / 9 | 0 / 4 | 8 / 13 |
| gpt-6.2-sol | 6 / 9 | 0 / 4 | 6 / 13 |
| deepseek-flash | 8 / 9 | 0 / 4 | 8 / 13 |
| deepseek-v4-pro | 8 / 9 | 0 / 4 | 8 / 13 |

- 非 PCB 层：三个模型与手写断言集能力相当（8/9），sol 因缺 `production_file` 与器件值覆盖只有 6/9。
- PCB 层全为 0 是**口径差异**：模型断言集生成于 PCB 层断言加入之前，规格表里没有 `pcb_*` 类型。
- 基线 FAIL 全部指向真实缺陷，**无误报型错误**；模型断言集的问题集中在漏检（断言必要但不充分）。
- 所有断言集共同漏检 D02（R8 封装）——意图未规定 R8 封装，属意图盲区。

## 踩坑：静默降级比报错危险得多

第一轮量化时，模型断言集对 D13（Gerber 魔数损坏）全部漏检。排查发现不是模型没写断言——
三份断言集都生成了 `production_file` 断言，参数是 `magic: "504b0304"`。

而求值器当时只认 `"zip"` / `"json"` 两个关键字：

```python
if want_magic == "zip":      ...
elif want_magic == "json":   ...
# "504b0304" 两个分支都不进 → 魔数与条目校验被跳过
```

结果：断言看起来做了魔数校验，实际只检查了「文件存在」，**损坏的 Gerber 也能 PASS**。

根因是提示词规格表与实现的漂移：`KIND_SPECS` 里写的是「期望魔数十六进制串，如 `504b0304`」，
实现却只认关键字。`PARAM_TYPES` 的类型校验（`str`）管不到取值域，所以漂移没被发现。

修复：

1. 求值器兼容 4 字节十六进制魔数串（真正比较文件头 4 字节）。
2. **无法识别的 `magic` 取值返回 `ERROR`**，不再静默跳过校验。
3. 同步修正 `KIND_SPECS` 的描述。
4. 新增 `tests/test_evaluators.py`（7 项）：十六进制写法生效、损坏文件被拦下、
   未知取值返回 `ERROR`、不填 magic 时只做存在性检查。

修复后 D13 恢复检出，模型检出率由 7/13 升至 8/13。

**教训**：

- 「校验通过」不等于「断言有效」——四层校验只能保证断言能被执行。
- 参数类型正确不代表取值域正确；**取值域漂移会静默降级**，不报错、不进报告。
- 这类缺陷只有把断言放到已知缺陷上跑（对抗性验证）才会暴露。

---

# 2026-12-05 追加：拓扑层断言（通路搜索）

## 为什么要做这一层

U2 缺 RB 这一真实缺陷，原先靠 `net_exists min_members>=4`（B1-19）作代理指标：
「`N2_TH` 成员数不足 4 → 判定缺定时电阻」。

代理指标的漏洞很直接：**成员数与拓扑是否成立没有必然联系**。
实测对抗用例：把 J1 的两个悬空引脚（B7、B8）改接到 `N2_TH`，
成员数由 3 升至 5，B1-19 立刻 PASS——但 U2 依然缺 RB，缺陷被完全掩盖。

拓扑断言直接问「pin7 与 pin6 之间是否存在仅经电阻的通路」，无法用「多接引脚」骗过。

## 实现

`evidence/topology.py`：把网表还原成「网络—器件」图，在图上做受限通路搜索。

- **可穿越的边**：恰好 2 个非悬空引脚、且分属 2 个不同网络的二端器件。
- **不可穿越**：多引脚器件（IC / 连接器）。原因见下。
- 搜索用迭代加深，返回跳数最少且 `>= min_hops` 的**简单通路**（不重复经过同一网络，
  避免把环路当成通路）。
- `exclude_nets`：不可作为中间节点的网络，用于排除电源/地这类「什么都能连上」的枢纽。

实测：U1 经 `R2(N1_DC↔N1_TH)` 连通；U2 搜索 8 个状态后判定无通路，
诊断信息指出「`N2_TH` 上的器件为 C5(C), U2(U)」——即只有电容和 IC 自身，没有电阻。

## 关键约束：多引脚器件不可穿越

网表只描述引脚归属，**不描述器件内部导通关系**。若把 IC 当成可穿越的边，
U2 自身就同时跨接 `N2_DC` 与 `N2_TH`，B1-21 会被误判为 PASS，缺陷被完全掩盖。

已写成测试 `test_allowing_ic_traversal_would_mask_the_defect`：
故意构造错误建模，验证它确实会得出「连通」的假结论——用测试证明这条约束不是多余的。

## 踩坑一：隔离断言的「地网络绕路」陷阱

写 `topology_isolated` 后第一件事是验证「VBUS 与 VCC 不可混接」，结果 **FAIL**：

```
存在通路：C2(VBUS↔GND) → C1(N1_TH↔GND) → R2(N1_DC↔N1_TH) → R1(N1_DC↔VCC)
```

这不是设计缺陷，而是建模边界：任何两个网络都可能经 GND 间接相连。
若不排除 GND，`topology_isolated` 会退化成**永远 FAIL 的假断言**。

排除 GND 后 PASS。但这里有个更隐蔽的问题：第一版提示逻辑是
「仅当仍可达其它网络时才提示」，结果排除 GND 后 VBUS 只剩自己可达，提示被省略——
而「排除网络只是让搜索不走它，不代表该网络电气上不存在」这一风险依然存在。

修正为**通过时无条件给出建模边界提示**，并把原「无提示」的测试改为
「必须提示且点名被排除的网络」。测试失败暴露的是提示逻辑的缺口，不是测试写错。

## 踩坑二：自己写了一条语义相反的断言

给 U1 也加了 `topology_isolated`（「TH 与 DC 不可直接短接」），运行后 FAIL：
`存在通路：R2(N1_DC↔N1_TH)`。

问题在断言本身：**U1 的 TH 与 DC 本来就应该经 R2 相连**，
`topology_isolated` 的语义是「不得存在通路」，与意图正好相反。
「不可直接短接」的真实含义是「两端必须分属不同网络」，已由 B1-1b 覆盖。

这条断言已删除。**一条必 FAIL 的假断言比没有断言更糟**——它会稀释真实缺陷的信号。
教训：新增断言后必须逐条核对判定结果，FAIL 不一定是引擎发现了缺陷，也可能是断言写错了。

## 实测结果

| 项 | 结果 |
|---|---|
| 断言类型 | 21 → 23 类 |
| 测试 | 82 → 108 项，全部通过 |
| 案例 1 | 46 条断言：35 PASS / 5 FAIL / 6 UNVERIFIABLE |
| 缺陷注入检出率 | 12/13 = 92.3%（不变） |
| 对照组误报 | 无（拓扑断言未引入误报） |

**基线 FAIL 由 4 增至 5**：B1-21 与 B1-19 指向同一缺陷（U2 缺 RB）的两种判定方式。

**附带价值**：缺陷注入 D06（U1 pin7 网络归属错误，使 TH 与 DC 短接）
原先仅 B1-1b 能检出，现由 B1-22 拓扑断言独立检出。

---

# 2026-12-05 追加：解析完整性断言 + 未建模铜皮降级

## 起因：想补铺铜，结果先撞上两个更基础的问题

原计划是「解析铺铜区域，消除靠铺铜连通会被误判为未连通」的局限。
动手前先查案例 1 的实际数据，两个发现改变了做法：

1. **案例 1 完全没有铺铜**。PCB 文档里只有 3 条 `POLY`：1 条是板框（`layerId=11`），
   另 2 条 **body 为空**（原始行是 `{"type":"POLY",...}|||`）。
   也就是说，铺铜解析**没有任何实测数据可验证**——凭猜测写几何解释，
   等于新增一个无法证伪的假设，而这类假设已经害过我们一次（旋转方向与底层镜像）。
2. **空 body 记录被解析器静默丢弃**。这与已踩过两次的坑同类：
   `PAD_NET` 的 id 未 `json.loads` → 焊盘数静默变 0；`magic` 取值漂移 → 校验被静默跳过。
   解析失败从不报错，只会让数据变少，然后断言在残缺数据上"通过"。

## 做法一：解析完整性（守住取证层本身可信）

`ParseStats` 逐行统计三类情况，**分开计数**：

| 类别 | 含义 | 是否算失败 |
|---|---|---|
| `bad_head` | head 不是合法 JSON | 是 |
| `bad_body` | body 存在但不是合法 JSON | 是 |
| `empty_body` | 完全没有 body（按记录类型分组） | **否**，单独统计 |

空 body 必须与解析失败区分：案例 1 实测有 3 条空 body 记录
（`POLY` 2 条、`RULE_SELECTOR` 1 条），若算成失败，真实工程会被误判为「解析不完整」。

新增断言 `pcb_parse_integrity`：

- `max_bad_records`（默认 0）：解析失败记录数上限；
- `forbid_empty_types`：不允许出现空 body 的记录类型。

反向用例：`forbid_empty_types: ["POLY"]` 在案例 1 上必须 FAIL——
这条断言不是恒真的。

顺带修正一处判定口径：铜层识别原先把 `layerType ∈ {TOP, BOTTOM, SIGNAL}` 的层全部计入，
结果混进了 32 个**未启用**的内层（`Inner1..Inner32`，`use=false`）。
未启用层上即使残留多边形也不构成成品铜皮，计入会导致误判，因此改为只认 `use=true`。

## 做法二：未建模铜皮 → 降级为不可判定，而不是误报 FAIL

铺铜的成品形状由 EDA 按规则裁剪（避让其它网络的焊盘与走线），
**文件中的 `path` 未必等于实际铜皮**。用它证明导通，会掩盖真实缺陷。
所以：只识别、不解释几何，只用于判断「连通性结论是否可能不完整」。

`NetConnectivity.uncertain` 在网络被判分裂、且板上存在以下任一情况时置位：

- 同网络的铺铜多边形；
- 未标注网络、但落在已启用铜层的多边形（无法排除与本网络导通）；
- 本模块未建模的铜几何记录（`ARC` / `REGION` / `POUR` / `FILL` / `SOLID` 等）。

`pcb_net_routed` 遇到 `uncertain` 的分裂网络时返回 **UNVERIFIABLE**，
并给出人工确认方法（查看铺铜区域与孤立焊盘是否相连，或导出 Gerber 核对铜皮覆盖）。

**降级不能滥用**，三条边界都写成了测试：

- 没有铺铜时，分裂必须照常 FAIL；
- **其它网络**的铺铜与本网络无关，不得降级（否则会掩盖真实缺陷）；
- 已连通的网络即使有铺铜也不降级。

## 变异检验：确认测试真有约束力

新测试写完后做了一次变异检验，避免"测试通过但什么都没测"：

| 变异 | 结果 |
|---|---|
| 把 `unmodeled_copper_reason` 改成恒返回空串（模拟忘了做降级） | 降级测试 4/8 失败 |
| 把空 body 计入 `bad_records`（模拟口径写错） | 解析统计与完整性测试共 8/12 失败 |

若不变异，这两处回归都能悄悄溜过。

## 实测

| 项 | 结果 |
|---|---|
| 断言类型 | 23 → 24 类 |
| 测试 | 108 → 128 项，全部通过 |
| 案例 1 | 47 条断言：36 PASS / 5 FAIL / 6 UNVERIFIABLE |
| B3-9 证据 | 1580 行记录、解析失败 0 条、空 body 3 条（POLY 2 / RULE_SELECTOR 1） |
| 缺陷注入 | 12/13 = 92.3%，对照组零误报（无回归） |
| 断言集质量量化 | 手写 12/13、三个模型非 PCB 层 8/9、sol 6/9（无变化） |

## 仍然未解决

- 案例 1 无铺铜，**降级路径只用合成数据验证过**，尚未在含铺铜的真实工程上跑过。
  这条限制与「旋转方向/底层镜像未证伪」同类，必须等案例 3 这类新工程才能实测。
- 铺铜几何解释仍不做。要做的话，前提是找到能验证裁剪结果的数据源
  （例如同时拿到 Gerber 铜皮层），否则只是把一个不可证伪的假设换成另一个。

---

# 2026-12-05 追加：案例 3 `i2c-pullup-min`（独立工程，证伪两个假设）

## 起因

上一阶段留了两条「必须等新工程才能实测」的限制：

1. **旋转方向与底层镜像未证伪**——案例 1 的 20 个器件全在顶层且角度为 0，
   坐标变换公式写错也不会被任何断言发现。
2. **未建模铜皮降级只用合成数据验证过**——案例 1 完全没有铺铜。

案例 3 的设计直接围绕这两条安排，而不是随手画一块板。

## 建板流程（`lceda-pro` 4.1.126，全程 CLI）

最小 I2C 从机板：AT24C02 EEPROM（24C02CT-I/SN，SOIC-8）+ 4 针接口 J1 + R1/R2（4.7kΩ 上拉）+ C1（100nF 去耦）。
30×20mm 双面板，5 器件 / 4 网络 / 18 引脚。

1. 创建工程 → 重开（自动生成 `Schematic1/P1`、`Board1/PCB1`）
2. 放置 5 个器件 → 连线 + 网络标签（不同网络锚点 X 间距 ≥30，沿用案例 1 的防合并策略）
3. ERC → `importChanges` → 布局（**C1 放底层并旋转 90°**）
4. 板框 30×20mm → `startAutoRouting` 作业模型（产出 60 段走线）
5. **删除 GND 走线，在 5 个 GND 焊盘中心各加一个过孔**（via-in-pad）→ 底层 GND 覆铜
6. DRC 门禁 `true`、详细 0 项错误 → 导出 Gerber / BOM / CPL / 网表

## 踩坑一：`add` 只绑定符号，器件缺封装

放置 `24C02C-E/SN`（C615144）时报 `来源器件未绑定符号`。逐个候选尝试后改用
`24C02CT-I/SN`（C2061172，SOIC-8）放置成功。

放置后 C1 出现 `MISSDEVICE` + `MISSFOOTPRINT`（与练习坑 4 同源：`sch_SourcePrimitiveComponent.add`
只绑定 Symbol）。用 `sch_SourcePrimitiveComponent.replace({...id, primitiveId, libraryUuid, name})`
补绑 Device；替换后确认引脚坐标未变、连线未断。

## 踩坑二：手工加的 GND 短线与自动布线重叠

我手工从焊盘拉了 GND 短线到过孔，DRC 报 Track-to-Track 间距错误（距离 0mil）——
短线与自动布线的其它网络走线重叠。改为**过孔直接放焊盘中心**（via-in-pad），
删除短线后重建覆铜，DRC 门禁 `true`、详细 0 错误。

## 踩坑三：ERC 1 条 warning 消不掉

C1 有 1 条 `ATTRMATCHCODE` warning。尝试 `update properties` 与二次 `replace` 均未消除；
电气数据（Value / 封装 / 立创编号）读取正确，判定为库侧警告，如实记入 `intent.md`「已知遗留」，
不为了让报告好看而换器件。

## 解析器缺陷一：底层器件焊盘层误判（真实数据触发）

**现象**：C1 在底层，但解析器按封装库 PAD 记录的 `layerId=1` 判为顶层，
于是底层 VCC 走线被判不导通 → **VCC 假分裂**，与 DRC 0 错误矛盾。

**根因**：封装库里的 PAD 记录描述的是**库定义**的层，不随器件翻面变化。
贴片焊盘的实际层必须由**器件所在面**决定。

**修复**：

```python
geo_layer = geo.get("layerId")
if hole_w > 0 or geo_layer == MULTI_LAYER_ID:
    pad_layer = int(geo_layer or MULTI_LAYER_ID)   # 通孔：跨层
elif comp.layer_id == BOTTOM_LAYER_ID:
    pad_layer = BOTTOM_LAYER_ID                     # 贴片：跟随器件所在面
else:
    pad_layer = int(geo_layer or comp.layer_id)
```

修复后 VCC 恢复连通。

## 解析器缺陷二：墓碑记录变成幽灵过孔

**现象**：删除图元后 `.epcb2` 残留空 body 记录（本板 29 条 LINE + 6 条 VIA）。
6 条空 VIA 被解析成 `(0,0)`、孔径 0 的过孔 → `pcb_via_size` 会**误报 FAIL**。

**修复**：所有解析循环（LAYER / RULE / POLY / POUR / COMPONENT / ATTR / PAD_NET / LINE / VIA）
加 `if not b: continue`。空 body 记录不含数据，既不产生图元，也不计为解析失败
（`empty_body` 独立统计）。

## 假设一已证实：旋转方向与底层镜像

C1 放在底层并旋转 90°，由 `pcb_cpl_match` 用贴片坐标文件独立反向校验：

| 器件 | 层 | 角度 | pad1 与坐标文件误差 |
|---|---|---|---|
| C1 | BOTTOM | 90° | **0.0000 mm** |
| 其余 4 个 | TOP | 0° | 全部 ≤ 0.0004 mm |

结论：**逆时针旋转、底层不镜像**的坐标变换公式成立。
这条假设在案例 1 中无法证伪（20 个器件全在顶层、角度为 0），现由真实数据确认。

## 假设二已证实：未建模铜皮降级在真实覆铜上生效

本板 GND **只靠底层覆铜连通、不走线**（5 个 GND 焊盘各加过孔下到底层，由覆铜汇接）。

| 网络 | 铜分组数 | uncertain | `pcb_net_routed` |
|---|---|---|---|
| GND | 7 | 是 | **UNVERIFIABLE**（附人工确认方法） |
| SDA / SCL / VCC | 1 | 否 | PASS |

既没有误报「未布通」，也没有因为铺铜存在就谎称连通。上一阶段的降级路径首次在真实数据上验证。

## 对覆铜表示的认知修正（实测）

上一阶段写的是「无法获得实际铜皮」。实测后需要修正：

| 记录 | 实际含义 |
|---|---|
| `POUR` | **边框**（含 `netName` / `layerId` / `path` / `name` / `pourType`），不等于实际铜皮 |
| `POURED` | `pourFill` 是裁剪后的**实际铜皮**（含 ARC 段） |

本板实测 1 条 `POUR`（`GND_BOTTOM` / GND / layer 2 / SOLID）与 1 条 `POURED`（`fill_count > 0`）。

**修正后的结论**：实际铜皮**可从文件获得**，但几何解释（含 ARC 段与孤岛裁剪）尚未实现，
当前按降级处理。这是待评估的后续项，不是数据不可得。
同时 `UNMODELED_COPPER_TYPES` 中移除了 `POUR` / `POURED`（已单独识别）。

## 踩坑四：我自己写错了一条断言

初稿的 **C1-7e「A0 不得连到 VCC」**在原理上必然 FAIL：A0 按意图就接 GND，
而去耦电容 C1 使 GND↔VCC 之间存在通路。地址引脚的归属已由 C1-1（`net_connectivity`）覆盖，
该断言没有新增判定能力，已删除（断言数 34 → 33）。

这与案例 1 的 B1-24 是同类错误：**断言必须对应意图中的一条独立要求，
不能靠「看起来合理」来凑数**。

## 变异检验：确认修复真有约束力

| 变异 | 结果 |
|---|---|
| 撤销底层焊盘层修正 | 5 项测试失败 |
| 撤销墓碑过滤 | 4 项测试失败 |
| 还原 | 全通过 |

## 实测

| 项 | 结果 |
|---|---|
| 案例 3 | 33 条断言：30 PASS / 0 FAIL / 3 UNVERIFIABLE |
| 断言类型覆盖 | 24 类中用到 23 类（未用 `same_name_pins`，本板无同名多引脚器件） |
| C2-8 证据 | 703 行记录、解析失败 0 条、空 body 37 条（LINE 29 / VIA 6 / NET 1 / RULE_SELECTOR 1） |
| 测试 | 128 → 152 项，全部通过 |
| 案例 1（回归） | 47 条：36 PASS / 5 FAIL / 6 UNVERIFIABLE（无变化） |
| 缺陷注入（回归） | 12/13 = 92.3%，对照组零误报（无变化） |
| 断言集质量量化（回归） | 手写 12/13、三个模型非 PCB 层 8/9、sol 6/9（无变化） |

## 案例 3 解决了什么、没解决什么

**已解决**：

- 旋转方向与底层镜像假设——由真实数据证实。
- 未建模铜皮降级路径——在真实覆铜上验证。
- 两个解析器缺陷（底层焊盘层、墓碑记录）——修复并经变异检验。

**仍未解决**：

- 覆铜几何解释（`POURED.pourFill`）仍未实现。实际铜皮已确认可获得，
  但要安全地用于连通性判定，需要先有能验证裁剪结果的对照数据源与对抗用例。
- 案例 3 的 ERC `ATTRMATCHCODE` warning 未消除（库侧）。
- 案例 4（第三方画板 Agent 产出）与演示视频仍未完成。

---

# 2026-12-05 追加：多模型交叉验证 + Skill / MCP 交付形态

## 起因：对照规划逐项核对，发现两处承诺空缺

把仓库现状与 `docs/project-brief.md` 逐段对照后，两处是**明确承诺但完全空缺**的能力：

1. **2(3) 多模型交叉验证**——规划写「同一断言集由多个模型独立判定，分歧项自动升级为人工复核项」。
   实际只做了「多模型各自**生成**断言集，再用注入缺陷比较检出能力」，**没有分歧升级机制**。
2. **3 交付形态**——规划写「CLI + Skill 两种形态，另提供 MCP 模式」。
   实际只有裸 CLI（`python -m assertboard`），无 Skill 包、无 MCP server、无打包文件。

其余缺口（图页/坐标定位、修复补丁、去耦距离断言、徽章 4 层板、人工核对基线、案例 4、演示视频）
如实列入 `docs/acceptance-table.md` 的 D6 节，不在本轮硬塞。

## 做法一：crosscheck 的三条硬规则

交叉验证最容易被做成「多模型投票背书」：模型一致就当成结论更可信，分歧就悄悄取多数。
因此先定规则再写代码：

| 规则 | 为什么必须有 | 实现 |
|---|---|---|
| 模型票数**不得翻转**引擎判定 | 引擎判定来自工程真实数据；模型看不到工程文件，让它改判等于用猜测覆盖取证 | `engine_verdict` 恒为引擎原值，模型结论只影响 `outcome` 与是否升级 |
| **不完整即升级** | 把失败的复核员当成"同意"，等于用更少的模型冒充更多的模型 | 任一复核员失败或响应不合法 → `incomplete` 并升级 |
| 复核员**互相不可见** | 第二个模型看到第一个的结论就只会附和，交叉验证退化为复读 | 提示词只含断言、意图来源与引擎证据；独立性靠构造保证，不靠提示词里一句"请独立判断" |

判定状态：`consensus` / `disputed` / `incomplete` / `failed` / `skipped`。
**分歧优先于失败上报**——否则「有人失败」会掩盖真实分歧。
引擎判 `ERROR` 的项直接跳过：模型同样拿不到可用证据，复核无意义且浪费调用。

模型复核**不替代取证**：它只能发现「判定与证据不一致」或「证据不足」，
发现不了取证层本身的盲区。报告末尾固定写明这一边界，并写明「一致不等于正确」——
案例 1 已证明多个模型会共享同一盲区（D02 四个断言集全部漏检）。

## 做法二：离线夹具模式（因为没有可用密钥）

当前环境没有可用 API key，且已暴露的两个 key 待轮换。
若只实现真实调用路径，代码无法测试；若用假响应冒充运行记录，就是伪造。

因此 `--responses` 明确做成**夹具模式**：

- 报告与运行记录都带 `mode=fixture` 与 `real_model_calls=0`；
- Markdown 报告开头有醒目警告「不得作为模型运行记录使用」；
- 真实调用路径仍完整实现（`temperature=0`、逐复核员独立调用、失败不中断整批）。

**如实结论**：crosscheck 已实现并测试，但**缺真实模型复核记录**，这是待办项，不是已完成项。

## 做法三：MCP 故意不暴露会花钱的工具

MCP server 暴露 4 个只读工具：`list_assertion_kinds`、`list_cases`、
`run_acceptance`、`run_defect_injection`。

**故意不暴露 `crosscheck` 与 `generate`**：它们会调用外部模型并产生费用，
是否调用应由人决定，不该由宿主 Agent 自行触发。这条约束写成了测试，
变异检验中「偷偷加回 crosscheck」会导致 4 项测试失败。

其他约束：不写案例目录（缺陷注入只作用于临时副本，源案例全文件哈希前后一致；
临时目录用完即删）、stdout 只写协议帧、工具异常转成 `isError` 可读文本而非让 server 崩掉。

## 踩坑：MCP 的 stdout 污染风险

stdio 协议按行解析 JSON-RPC，任何多余的 `print` 都会破坏协议帧。
因此 server 内所有日志与 traceback 一律走 stderr，stdout 只写响应。
测试里用真实子进程验证：3 条请求 → 恰好 3 行响应，每行都是合法 JSON。

## 踩坑：Skill 包必须写清"不许做什么"

Skill 给宿主 Agent 用，风险不是不会用，而是**用得太热心**。因此 SKILL.md 里写死 5 条硬规则：
不得补无意图依据的断言凑检出率、不得伪造模型运行记录、模型结论不翻转引擎判定、
不得手改工程文件、失败如实说。报告读法用表格写明 `UNVERIFIABLE` 不得当成通过。

## 变异检验

crosscheck（6 项，全部被捕获）：

| 变异 | 结果 |
|---|---|
| 把失败当同意（删 incomplete 分支） | 1 项失败 |
| 升级恒为 False | 8 项失败 |
| 允许单复核员 | 2 项失败 |
| 接受缺 reason 的响应 | 1 项失败 |
| `engine_verdict` 被模型覆盖 | 1 项失败 |
| 分歧被失败掩盖 | 1 项失败 |

MCP（5 项，全部被捕获）：

| 变异 | 结果 |
|---|---|
| 偷偷暴露 crosscheck 工具 | 4 项失败 |
| 不清理临时目录 | 1 项失败 |
| 把通知当成请求响应 | 4 项失败 |
| initialize 盲目回显客户端版本 | 1 项失败 |
| 工具异常直接抛出（server 崩） | 测试报错 |

## 实测

| 项 | 结果 |
|---|---|
| 测试 | 152 → **246 项**，全部通过 |
| crosscheck 测试 | 60 项 |
| MCP 测试 | 34 项（含真实子进程 stdio 冒烟） |
| 案例 1 / 案例 3 | 无回归（47 条 36/5/6；33 条 30/0/3） |
| 缺陷注入 | 12/13 = 92.3%，对照组零误报（无回归） |
| 打包 | `pyproject.toml` 解析通过，入口 `assertboard.cli:main` 可解析；运行期依赖为空 |
| Skill | frontmatter 含 `name` / `description`，name 与目录名一致 |

## 本轮没有解决什么

- **crosscheck 缺真实模型运行记录**（需可用 API key）。
- 规划 2(4) 的**图页 / 坐标定位**与**修复补丁 + 回归验证**仍未实现。
- 规划 2(1) 举例的**去耦距离 < 5mm** 几何断言未实现。
- 规划 4(b) 的**人工核对基线**未做；注入缺陷未含「I2C 上拉缺失」「地址冲突」。
- 规划 4(a) 的**徽章 4 层板**未做（已改为自建 breath-led），4 层叠层未覆盖。
- **案例 4** 与**演示视频**仍未完成（视频是赛事必需项）。

---

# 2026-12-05（续）：违反项定位 + BOM 封装一致性 + 案例 3 缺陷注入

本轮把规划 2(4) 的「图页 + 坐标」补齐，并补上案例 2 未覆盖的三类注入缺陷。

## 违反项定位：图页 + 双坐标系

`Violation` 新增 5 个字段，两套坐标**不可混用**：

| 字段 | 含义 | 来源 |
|---|---|---|
| `sch_page` / `sch_x` / `sch_y` | 图页名与图页坐标（原理图单位） | 新增 `evidence/schematic.py`，解析 `.esch2` |
| `pcb_x_mm` / `pcb_y_mm` | 板内坐标（毫米） | `evidence/pcb.py`；带引脚取**焊盘坐标**，否则取器件原点 |

实现位置的选择：定位补全放在 `evaluate` 出口统一做（`enrich_location`），
而不是改 25 个求值器——避免某个求值器忘了补导致定位能力不一致。

### 踩坑：原理图取证的两个陷阱

| 陷阱 | 现象 | 处置 |
|---|---|---|
| `.esch2` 最后一块才是图页本体 | 整文件当一个文档解析会得到错误结果（与 `.epcb2` 同类坑） | 只取最后一块 |
| 无位号的 `COMPONENT` 是电源/地符号 | 会被当成器件，导致「器件不在任何图页上」的假象 | 无位号一律不计入器件 |

另有一条必须成立的对齐关系：原理图器件的 `unique_id` 必须与网表 components 的 key 对应（`gge1..gge5`），
否则按位号补定位会张冠李戴。

### 踩坑：定位增强失败会连带毁掉判定

变异检验发现：**去掉 `enrich_location` 外层的 try/except 后，测试全绿**——
即「定位失败连带把判定变成 ERROR」这条风险没有被任何测试守住。已补
`test_enrichment_failure_does_not_lose_verdict` 固化。

定位的三条硬约束（均由测试固化）：只补空字段不覆盖；取证缺失时判定原样返回；
PCB 坐标必须与坐标文件（CPL）吻合（否则说明单位换算错了）。

## 第 25 类断言：`bom_footprint_match`

BOM 的封装与网表的封装必须一致。判定口径按**可比较的封装 token**（尺寸码 / IC 封装族 + 引脚数）：

- 两侧都有同类 token 且不一致 → FAIL
- 任一侧提取不出可比较 token（如连接器 `CONN-TH_4P-P2.50` vs `插件,P=2.5mm`）→ 该器件「无法比较」；
  存在此类器件且无 FAIL 时返回 **UNVERIFIABLE**，不伪装成 PASS

## 案例 3 的缺陷注入对照实验

`inject.py` 由固定缺陷表改为 `defects_for(case_dir)`，按案例选择缺陷池；
`quality.py` 的对照组编号不再写死 `D00`，改为按 `layer=control` 识别（案例 1 是 D00，案例 3 是 E00）。

| 编号 | 缺陷 | 层 | 检出断言 |
|---|---|---|---|
| E00 | 对照：不注入 | control | 零误报 |
| E01 | I2C 上拉缺失（R1 的 VCC 端悬空） | netlist | C1-7a（拓扑级）+ C1-1 / C1-2 |
| E02 | I2C 地址引脚配置错误（A0 由 GND 改 VCC） | netlist | C1-1 / C1-6 |
| E03 | 封装与 BOM 不匹配（BOM 封装 0603→0402） | bom | C1-8c |
| E04 | PCB 网络未布通（删除 SDA 全部走线） | pcb | C2-3 |
| E05 | PCB 未与原理图同步（U1.5 焊盘网络 SDA→VCC） | pcb | C2-2 |

**5 / 5 检出，对照组零误报。**

两点如实记录：

- **E02 不是真正的「两个从机地址相同」冲突**——本板只有一个从机，注入的是地址冲突的**成因**。
- **E03 的检出断言 C1-8c 不是为这条缺陷补的**——它的意图来源是「交付要求：交叉验证」，与 C1-8a 同源。
  补断言前 E03 实测未检出。也就是说：这条缺陷是**先有断言、后才发现它能兜住一类真实缺陷**，
  而不是为了让检出率好看而补断言。

## 实测

| 项 | 结果 |
|---|---|
| 测试 | 246 → **307 项**，全部通过 |
| 新增测试 | `test_location.py` 20 项、`test_bom_footprint.py` 18 项、`test_case3_injection.py` 23 项 |
| 断言类型 | 24 → **25 类** |
| 案例 3 | 33 → **34 条断言**：31 PASS / 0 FAIL / 3 UNVERIFIABLE |
| 案例 1（回归） | 47 条：36 PASS / 5 FAIL / 6 UNVERIFIABLE（判定无变化，仅违反项多出定位） |
| 缺陷注入（案例 1 回归） | 12/13 = 92.3%，对照组零误报（无变化） |

## 本轮没有解决什么

- **修复补丁生成与回归验证**仍未做（引擎只读不写）。
- **引脚级图页坐标**未取；纯网络级违反项（无位号）不做定位。
- **去耦距离 < 5mm** 几何断言仍未实现。
- **人工核对基线**未做。
- `doc format` / `format validate` 仍未接入。
- **crosscheck 真实模型运行记录**仍缺（需可用 API key）。
- **案例 4** 与**演示视频**仍未完成。

---

# 2026-12-05（续二）：接入官方 format validate 做解析器交叉验证

## 为什么做

`pcb_parse_integrity` 只能证明「我的解析器没丢记录」，**证明不了「我读到的记录数是对的」**——
解析器统计自己，是自证。官方 `lceda-pro format validate` 是独立实现，
用它报告的数量反查本解析器，才算两个独立实现互相印证。

`evidence/format_check.py` 此前已写好但**没有任何调用方、没有测试**（孤儿模块），本轮把它接线。

## 设计：只比对三项结构性事实

| 项 | 官方 | 本解析器 |
|---|---|---|
| 文件记录数 | `input.records` | `parse_stats.lines` |
| 文档数 | `docs` 数量 | 新增 `PcbBoard.doc_count` |
| PCB 文档记录数 | 最后一个 PCB 文档的 `records` | 新增 `PcbBoard.board_doc_records` |

实测两个案例**三项全部一致**：

| 案例 | 记录数 | 文档数 | PCB 文档记录数 |
|---|---|---|---|
| breath-led | 1580 | 33 | 536 |
| i2c-pullup-min | 703 | 13 | 273 |

## 踩坑：官方字段级 error 不能当门禁

实测官方在 **lenient 模式**下对编辑器自己产出的正常工程仍报 5 条 `SCHEMA_REQUIRED`
（缺 `preferenceConfig` / `display`）。如果把它们当门禁，正常工程会被判成损坏。

因此判定口径定为：

| 情况 | 判定 |
|---|---|
| 三项一致且官方无 error | PASS |
| 任一项不一致 | **FAIL**（两个独立实现对不上，必须人工查） |
| lenient 模式仍报 error | UNVERIFIABLE（本工具不解释其字段级语义，既不判通过也不判失败） |
| CLI 不可用 / 超时 / 输出不可解析 | UNVERIFIABLE，写明「**未做交叉验证**」，绝不当作通过 |

## 一个刻意的取舍：默认不写进案例断言集

这条断言依赖本机装有嘉立创EDA CLI。放进案例会让「预期结果」随环境变化：
无 CLI 的机器上案例 3 会多出 1 条需人工确认项，**退出码由 0 变 1**。
为了让三个案例的预期结果在任何机器上都稳定，默认不启用，启用方式写在 README。

## 实测

| 项 | 结果 |
|---|---|
| 测试 | 307 → **333 项**，全部通过 |
| 新增测试 | `test_format_crosscheck.py` 26 项（CLI 可用时真跑两个案例；不可用时整组跳过，不伪造结果） |
| 断言类型 | 25 → **26 类** |
| 案例 1 / 案例 3 | 无回归（47 条 36/5/6；34 条 31/0/3） |
| 真实 CLI | 两个案例三项计数一致，PASS |

## 本轮没有解决什么

- **`.esch2` 的官方校验**未接入交叉验证（目前只覆盖 `.epcb2`）。
- **官方字段级 error / warning 的语义**未建模，因此不据此判定。
- 修复补丁、去耦距离几何断言、人工核对基线、crosscheck 真实模型记录、案例 4、演示视频仍未完成。

---

# 2026-12-05（续三）：补齐多模型交叉验证的真实运行记录

## 起因

`crosscheck` 的实现与 60 项测试早已完成，但一直**没有真实模型运行记录**——此前没有可用 API key。
本轮拿到两把可用密钥（ZeoAPI + DeepSeek），把这条缺口补上。

## 接入

| 厂商 | 模型 | 端点 |
|---|---|---|
| zeoapi | `gpt-6.2-astra`、`gpt-6.2-sol` | `https://www.zeoapi.com/v1/chat/completions` |
| DeepSeek | `deepseek-flash`、`deepseek-v4-pro` | `https://api.deepseek.com/v1/chat/completions` |

密钥只走环境变量，存放在**仓库之外**（`C:/Users/Administrator/.assertboard/keys.env`）；
仓库 `.gitignore` 另补 `.env` / `.env.*` / `*.key` 作为防御。产出记录已扫描确认无 `sk-` 密钥串。

一个发现：`deepseek-chat` 这个模型名在服务端会被解析成 `deepseek-flash`。
运行记录里的模型名以**服务端回报的 `model` 字段**为准，不以请求参数为准。

## 实测

| 案例 | 复核条数 | 一致 | 分歧 | 失败 | 升级 | 真实调用 |
|---|---|---|---|---|---|---|
| `breath-led` | 11 | 9 | 2 | 0 | 2 | 44 |
| `i2c-pullup-min` | 3 | 2 | 1 | 0 | 1 | 12 |

**56 次调用零失败、零响应不合法**；三条硬规则在真实数据上成立，引擎判定一条都没被翻转。

## 真实运行暴露的三个问题（两条是我方实现问题）

这是本轮最有价值的产出——**分歧没有改判任何一条，却暴露了我自己的两个缺陷**。

### 问题一：取证口径（分歧 `B1-4b`）

`gpt-6.2-sol` 对「R7 封装 0402 ≠ 意图 0603」答 UNVERIFIABLE，理由是：
证据只显示**供应商封装属性**，未显示 **PCB 中实际分配的封装**。

**这个异议成立**：`component_footprint` 判的是器件库属性，而 `.epcb2` 的 `COMPONENT` 记录里
有 `footprint_uuid`——「PCB 实际用了哪个封装」本来就可取证，但**没有断言去比对它**。
已列入待办：新增「PCB 实际封装 vs 设计意图」断言。

### 问题二：提示词语义歧义（分歧 `C2-3`）

3/4 的模型对「GND 靠铺铜连通应判不可判定」这条答 `PASS`，
但它们的理由都在说「引擎判为不可判定是符合断言要求的」。

它们回答的是「**引擎这样判对不对**」，而我要的是「**这条断言本身是否成立**」。
根因在我的 `SYSTEM_PROMPT`：「复核一条断言的判定是否成立」本身就有歧义。
**这是提示词设计缺陷，不是模型能力问题。** 已列入待办：修正提示词 + 给运行记录加提示词版本标识。

### 问题三：结论与理由自相矛盾（分歧 `B1-19`）

`deepseek-flash` 的理由写「实际仅 3 个成员…支持违反结论」，`verdict` 却填 `PASS`。
`parse_review` 只校验 verdict 取值合法与 reason 非空，**发现不了这类矛盾**。
升级机制本次兜住了，但这类响应需要专门的标记。已列入待办。

## 这次运行让我修正的一个认知

我原本以为「真实运行记录」只是把已有功能跑一遍、留个证据。
实际结果是：**56 次调用里最有价值的不是 11 条一致项，而是 3 条分歧**——
其中 2 条指向我自己的实现（取证口径、提示词），1 条指向校验盲区（理由与结论矛盾）。

这与项目立项前提一致：**验证通过不等于没有问题**，真正的问题往往出现在不一致的地方。

## 本轮没有解决什么

- 上述三项改进均**未实现**（只记录，未动手）。
- 修复补丁、去耦距离几何断言、人工核对基线、案例 4、演示视频仍未完成。
- 本次只复核非 PASS 项，未覆盖 PASS 项的漏检。

## 2026-12-05（续四）由真实交叉验证暴露的三项改进 + 提示词 v2 复跑

本轮起因：v1 真实交叉验证（56 次调用）的三条分歧里，有两条指向**我方实现**而非模型。
按「先修我方缺陷、再复跑验证」的顺序推进。

| 项 | 变化 |
|---|---|
| 断言类型 | 26 → **27 类**（新增 `pcb_component_footprint`） |
| 案例 1 | 47 → **49 条**：36 PASS / **7 FAIL** / 6 UNVERIFIABLE（新增 B1-4c / B1-4d） |
| 案例 3 | 34 条：31 PASS / 0 FAIL / 3 UNVERIFIABLE（无变化） |
| 测试 | 333 → **387 项**（+20 板上封装断言，+34 提示词版本与矛盾标记） |
| 变异检验 | 新增 7 项（3 + 4），**全部被捕获** |
| crosscheck 提示词 | v1 → **v2**（`crosscheck-prompt/2`，指纹 `b044f22469ca`） |
| 真实调用 | v1 56 次 → v2 **64 次**，两次均零失败 |

### 改进①：PCB 板上实际封装断言

v1 中 `gpt-6.2-sol` 对 `B1-4b` 提的异议成立：`component_footprint` 判的是器件库属性
`Supplier Footprint`，而板上真正用的封装由 PCB 器件的 `footprint_uuid` 决定。

实现要点：

- `load_pcb` 把每个 `FOOTPRINT` 文档的 `META.title`（回退 `ATTR` 的 `Footprint` / `Name`）
  抽成 `PcbBoard.footprint_names`；**只认 `docType == FOOTPRINT`**，SYMBOL / DEVICE 文档不参与。
- 新断言用 `footprint_uuid` 查板上封装名，与设计意图按可比较 token 比对。
- **取不到板上封装时返回 UNVERIFIABLE，绝不用库属性顶替**——那正是它要修的口径问题。
- 可选 `require_library_match` 额外检查板上封装与库属性是否一致。

真实数据：案例 1 的 R6/R7 板上为 `R0402`（库属性 `0402`），意图 `0603`
→ `B1-4c` / `B1-4d` 判 FAIL，与 `B1-4a` / `B1-4b` 结论一致，违反项带图页与 PCB 坐标。

**只接到案例 1**：案例 3 的意图只规定 U1 为 SOIC-8，未规定阻容封装；
且不改动已完成的案例 3 缺陷注入基线。不为了让覆盖数字好看而加无意图依据的断言。

### 改进②：提示词去歧义 + 版本标识

v1 的 `SYSTEM_PROMPT` 写「独立复核一条断言的判定是否成立」——「判定是否成立」
既可读作「断言是否成立」，也可读作「引擎判定是否成立」。`C2-3` 上 3/4 模型选了后者：
理由都在说「引擎判为不可判定是合理的」，却填 `PASS`。

v2 明确 `verdict` 是复核员**自己对断言的结论**，写入真实反例，并要求 reason 与 verdict 一致；
新增 `PROMPT_VERSION` 与 `prompt_fingerprint()`（SHA-256 前 12 位）写进每份结果、报告与运行记录
——版本号可能忘记递增，指纹不会。

**v2 实证**：`C2-3` 由「3/4 答 PASS」变为 **4/4 答 UNVERIFIABLE**（与引擎一致），
案例 3 因此从 1 条分歧变为 0 分歧、退出码由 1 变 0。

### 改进③：理由与结论疑似矛盾标记

v1 中 `deepseek-flash` 在 `B1-19` 上理由写「支持违反结论」却填 `PASS`，
而 `parse_review` 只校验 verdict 取值合法与 reason 非空，发现不了。

实现：`detect_reason_conflict(verdict, reason)` 做**否定感知**的关键词匹配
（关键词前 6 字内有否定词则不算命中）。命中只标记并升级人工复核：
**不改引擎判定、不把该复核记为失败**。汇总同时给出 `suspect`（按 outcome）
与 `suspect_flagged`（按条目）——矛盾且分歧时 outcome 记为 disputed，只报 outcome 会低估。

**v2 实证**：`deepseek-flash` 在 `B1-19` 上**再次**自相矛盾，这次被自动标记（触发词「违反」）。

### 复跑与过程性事实（如实记录）

- v2 首次跑案例 3 用默认 `max_tokens=2048`，`deepseek-v4-pro` 在 `C2-3` 因
  `finish_reason='length'` 截断失败，该项按「不完整即升级」处理；改用 4096 重跑后 12 次全成功。
  **提交的是 4096 的记录**，那次失败运行的文件已被覆盖、未保留。
- 案例 1 在最终代码下重跑一次（汇总新增 `suspect_flagged` 字段，保证两份记录同一版代码）。
- **两次 v2 运行结论有波动**：`B1-4b` 一次分歧一次一致；`B1-19` 一次一致、一次分歧且矛盾。
  最终提交的那次如实记录在 `docs/crosscheck-runs/`。
- 引擎判定零翻转；案例 1 退出码 1（有升级项），案例 3 退出码 0。

### 连带影响

- 案例 1 缺陷注入实验产物已重新生成：基线 FAIL 由 5 条变 7 条（含 B1-4c / B1-4d），
  13 种注入缺陷检出 12 种、对照组零误报；**`D02` 仍完全未检出**——
  它改的是 R8 的库属性封装，属**断言集盲区**（意图未规定 R8 封装，
  也无 BOM↔网表封装一致性断言），不是引擎缺口。引擎已有 `bom_footprint_match` 能力，
  但无意图依据不加断言。
- 测试基线同步更新：`test_mcp`（类型 26→27、案例 1 47→49 / FAIL 5→7）、
  `test_crosscheck`（案例 1 非 PASS 复核范围 11→13）、`test_injection`（基线 FAIL 集合 +2）。


---

## 2026-12-05（续五）案例 4：CLI 现场绘制 + 零人工介入验收 + 缺陷注入对照实验

### 这一轮做了什么

1. **先写意图与断言，再画板**：`cases/ldo-3v3-min/intent.md`、`selection.md` 与 53 条断言（26 类），
   画板前冻结断言集哈希 `6219cff8e0fd3325a0d8bfec04c5b76f5029c64e4e5cfbb859fec994c83715d3`。
   静态校验：ID 无重复、kind 全部已注册、参数键/类型符合 `PARAM_TYPES`、每条都有 description 与 source。
2. **用 `lceda-pro` CLI 现场建板**：建工程 → 放 7 个器件（一次绑定 Device + Footprint）→
   16 段引线 + 16 个网标签（相邻引脚用 30/60/90 差异化引线长度，避开「标签锚点邻近被判同一网络」的坑）→
   `importChanges(undefined, true)` 导入 PCB → 画 30×20mm 板框 → 布局 → `startAutoRouting` 作业模型 →
   导出 Gerber / BOM / CPL / 网表。
3. **零人工介入验收**：53 = 49 PASS / 0 FAIL / 4 UNVERIFIABLE，退出码 0。
4. **缺陷注入对照实验**：25 种缺陷 25 / 25 检出，对照组零误报，断言类别级覆盖 25 / 26。

### 真实运行暴露的两个问题（都不是板子缺陷）

| 问题 | 性质 | 处置 |
|---|---|---|
| `topology_path` / `topology_isolated` 把「引擎无法穿越多引脚器件」误报成 FAIL | **引擎缺陷** | `evidence/topology.py` 新增 `Topology.multinet` 与 `via_blocked_by_multinet()`；两个求值器在「via 只匹配到跨接多网络器件且无可穿越边」时判 UNVERIFIABLE 并给出原因。守住两条边界：via 中仍有可穿越边必须 FAIL；via 完全匹配不到器件必须 FAIL。新增 6 项测试（用案例 4 真实网表），全量测试 387 → 393，案例 1/3 基线不变 |
| 断言 D1-10a 要求 Gerber 必须含 `drl` 层 | **断言过度规定** | 本板零过孔零通孔，客户端一键导出不生成钻孔文件（包内 12 条目，有 `Gerber_DrillDrawingLayer.GDD` 无 DRL）；意图未要求板上有孔。修订为 `["gtl","gbl","gko"]`，并新建 `assertions-amendments.md` 记录前后哈希与理由 |

**我自己写的补丁脚本出过一次错**：`tmp/patch_multinet.py` 对同一文件的多处补丁按路径覆盖，
只保留了最后一处，导致 7 failures + 2 errors；改用「按文件累积 + 锚点必须恰好命中 1 次」的
`tmp/patch_multinet_fix.py` 后 393 项全绿。**多处补丁必须累积替换，否则会互相覆盖**——
这条已在本轮后续所有补丁脚本中固化。

### 这一轮新踩的坑（API / 工具侧）

- `createProject` 后立即读确实没有文档（官方 remarks 正确），但**重开后客户端会自动创建**
  Board1 / Schematic1 / P1 / PCB1 / Panel1；探测用会话应先关闭再用 `open --path` 重开。
- `sch_Netlist.getNetlist('JLCEDA')` 在**图页未打开**时返回空串，必须先
  `dmt_EditorControl.openDocument(pageUuid)` + `waitForDocumentReady`。
- 网表 JSON 的 `components` 是**以 `ggeN` 为键的对象**（含 `props` + `pinInfoMap`），不是数组。
- `sch_SourcePrimitiveComponent.add` 用系统库 uuid + 器件名可**一次绑定 Device + Footprint**（无需 `replace`）。
- `getAutoJobStatus` 只返回 `{jobId, state, progress}`，未见到 `result` / `routabitity`。
- 导出须把 File 转 base64 随 JSON 返回、宿主侧落盘；首次导出调用可能超时但会话未死，重试即可。
- PowerShell 需 `| Out-String`，且首行常混入 crashpad ERROR 行会破坏 `ConvertFrom-Json`（取 `{"ok"` 那一行解析）。

### 缺陷注入实验的两次自我更正（如实记录）

1. **F03（LED 极性反接）的预期写错**：首轮把 D1-7b（GND 成员数 6）写进预期，实测未命中。
   极性互换后 GND 与 LED_A 的成员数都不变（6→6、2→2）——**成员数代理指标对极性反接完全无效**，
   只有引脚归属断言 D1-1 能检出。已更正预期并在缺陷 note 中写明；板子与断言集均未改动。
2. **检出率 100% 不等于断言集合格**：首轮 12 种缺陷跑完做覆盖分析，发现 26 类断言中有 **9 类从未被触发**。
   补了第二批 13 种缺陷（F13–F25）专门覆盖盲区后，类别级覆盖才达到 25 / 26。

### 补上的既有缺口

- **「板上封装被换成错误封装」类注入缺陷**（原 E06 候选）此前一直没做，本轮由 F08（D1 LED）与
  F24（U1 IC）补上，均被第 27 类断言 `pcb_component_footprint` 检出。
  注入方式是**简化注入**：只改封装文档标题（板上封装名），不改焊盘几何，报告中如实标注。
- **不铺铜场景的 `pcb_net_routed` 真实数据**：案例 3 只验证了「铺铜 → UNVERIFIABLE」，
  案例 4 零铺铜，首次拿到该断言的真实 PASS（F05 删除 3V3 走线后转 FAIL）。

### 本轮没有解决什么

- **案例 4 的独立性**：被测工程由本 Agent 自产自验，**第三方画板 Agent 的产出仍未验证**。
  独立性只由缺陷注入弥补，没有第三方来源的板子。
- **网表文件不可解析时引擎会崩**：`Context` 构造时直接 `load_netlist`，文件损坏会抛异常，
  因此「网表损坏（非 JSON）」这类缺陷目前无法被检出。F19 用「截断成空 JSON」绕开，
  同时暴露了 `all_components_lcsc` 的**真空通过**盲区（0 个器件也判 PASS），已用测试锁住并如实记录。
  **（这两条已在「续六」修复，本节保留当时的记录。）**
- **D1-8d 无法被注入覆盖**：引擎建模边界所致，测试固化「任何注入都不得让它变成 FAIL」。
- **案例 4 未做多模型交叉验证**；`pcb_format_crosscheck` 按一致原则刻意不入案例 4。**（交叉验证已在「续七」补上。）**
- **演示视频**仍未开始（赛事必需项）。

---

## 2026-12-05（续六）取证鲁棒性：证据缺失不得当作通过，也不得误报成缺陷

### 背景

用户决定**先完善项目、演示视频放到最后**（理由：项目还会改，视频录完又要返工）。
于是本轮不再推进视频，转而处理「续五」如实记录的两个口径缺口——它们都属于
**证据不完整时引擎怎么判**的问题，而这类问题恰恰是验收工具最不能含糊的地方。

### 修复一：网表不可解析不再崩溃

- 现象：`Context.__init__` 直接 `load_netlist(netlist_path)`，网表文件非 JSON 时抛异常，
  整个验收跑不起来 → **这类缺陷永远检不出来**，注入实验里只能记成「执行出错」。
- 做法：加载失败时退化为空网表并记录 `netlist_error`；
  在 `evaluate()` 分发处对**依赖网表的 16 类断言**（`NETLIST_DEPENDENT_KINDS`）一律返回 `ERROR`（取证失败）。
  与网表无关的断言（PCB 层、生产文件）照常求值。
- 为什么不能「拿空网表继续算」：那样会把**证据缺失**误报成**板子缺陷**
  （例如器件总数 0 ≠ 7 判 FAIL）。坏掉的网表本身由生产文件断言 `D1-10b` 照常判 FAIL。
- 边界：断言集指向的网表文件**根本不存在**仍抛 `FileNotFoundError`——
  那是案例配置错误，必须大声报错，不能静默降级。

### 修复二：零器件不再「真空通过」

`all_components_lcsc` 在没有可核对器件时（网表为空，或 `exclude` 排除了全部器件）
返回 `ERROR`，不再判 PASS。核对 0 个器件等于没核对。

### 新增缺陷 F26 并复跑注入实验

- `F26`「网表文件损坏（非 JSON）」：内容写成半截文本，首字节不是 `{`。
  校验函数 `_verify_netlist_corrupted` **真的尝试解析 JSON**，不能只看文件大小（否则与 F19 混淆）。
- 复跑结果：**26 种缺陷 26 / 26 检出，对照组零误报**，类别级覆盖 25 / 26、条目 32 / 53。
  F26 的新 FAIL **只有 `D1-10b` 一条**——这正是「证据缺失不被误报成板子缺陷」的实证。
- F19 的备注同步更新：它曾记录真空通过盲区，现改为记录「已修复为 ERROR」。

### 覆盖分析生成器入库

`docs/defect-injection-case4/coverage.md` 一直声称「数字由脚本计算」，但生成脚本躺在 `tmp/`（未入库），
而且部分数字是手写的。本轮把它整理为 `tools/gen_case4_coverage.py` 并入库，
条目级/类别级覆盖、未触发条目分类全部由脚本计算，文档末尾写明复现命令。

### 回归

- 全量测试 **434 项全绿**（421 → 434：新增 `tests/test_robustness.py` 12 项 + 案例 4 注入测试 29 项）。
- 三个案例基线均未变化：案例 1 = 49（36 / 7 / 6）、案例 3 = 34（31 / 0 / 3）、案例 4 = 53（49 / 0 / 4）。

### 我自己出的一次错（如实记录）

用编辑工具给 `evaluate()` 插入降级分支时，一次替换**误删了 `except` 行**，
函数体一度语法不完整；读回该段后立即补回并重跑全量测试。
教训：**改完必须先 `import` 校验再跑测试**，不要直接跑全量。

### 本轮没有解决什么

- **演示视频仍未录制**（赛事必需项）：脚本与清单已就绪，等项目定稿后再录。
- **推送受阻**：本轮改动与上一轮的演示视频文档提交都在本地，GitHub 连接失败
  （`Failed to connect to github.com:443` / `Recv failure: Connection was reset`，
  本机代理端口 `127.0.0.1:19828` 无监听），待网络恢复后推送。
- 其余既有缺口未变：案例 3 未补板上封装断言、案例 1 的 D02 仍是断言集盲区、
  4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、修复补丁与回归验证未做、
  案例 4 未做多模型交叉验证（已在「续七」补上）、未做人工核对基线、两把 API key 建议赛后轮换。
- **只对网表做了容错**：PCB / BOM / CPL / Gerber 的取证失败仍按原方式降级，未做统一改造。


---

## 2026-12-05（续七）案例 4 的多模型交叉验证（补上最后一个「未做」）

### 背景

「续六」结束时，案例 4 是唯一没做过多模型交叉验证的案例。本轮按用户选择把它补上
（演示视频仍按用户要求放到最后）。

### 怎么跑的

- 范围：`--scope non-pass`，案例 4 的 4 条非 PASS 项（`D1-8d`、`D3-0`、`D3-1`、`D3-2`）
  × 4 个复核员 = **16 次真实调用**。
- 复核员与案例 1/3 相同：2 家厂商 4 个模型（`deepseek-flash`、`deepseek-v4-pro`、
  `gpt-6.2-astra`、`gpt-6.2-sol`）。
- 提示词版本 `crosscheck-prompt/2`（指纹 `b044f22469ca`），与案例 1/3 的 v2 运行同一版本。

### 第一次运行被截断（如实记录）

按案例 1/3 的 `--max-tokens 4096` 跑，`deepseek-v4-pro` 在 `D3-2` 上的输出被截断
（`finish_reason='length'`，4096 tokens 全部是 `reasoning_tokens`），该项被记为 `incomplete`
并升级人工复核，退出码 1。**推理模型的 `reasoning_tokens` 计入 `max_tokens` 预算**——
这是工具口径问题，不是模型分歧。

处置：这次尝试完整归档到 `docs/crosscheck-runs/ldo-3v3-min-max4096/`
（16 次调用、3 一致 / 1 不完整），**不计入正式记录**；改用 `--max-tokens 8192` 重跑。

### 正式结果

**4 条全部一致（4/4 consensus），0 分歧、0 疑似矛盾、0 不完整；16 次调用全部成功，退出码 0。**

| 断言 | 引擎判定 | 4 个模型 |
|---|---|---|
| `D1-8d` VIN 必须经 U1 连到 3V3 | UNVERIFIABLE | 4/4 UNVERIFIABLE |
| `D3-0` 输出能力 / 温升 / 纹波 | UNVERIFIABLE | 4/4 UNVERIFIABLE |
| `D3-1` 输出电容有效容值与 ESR | UNVERIFIABLE | 4/4 UNVERIFIABLE |
| `D3-2` 电源指示 LED 亮度 | UNVERIFIABLE | 4/4 UNVERIFIABLE |

**`D1-8d` 这次复核的意义**：它正是案例 4 首轮暴露的引擎缺陷所在——旧实现把
「引擎无法穿越多引脚器件」误报成 FAIL，修复后降级为 UNVERIFIABLE。4 个模型独立给出的理由都是
「网表不描述器件内部导通关系，现有证据既不能确认也不能排除 VIN 经 U1 到 3V3」，
等于为「降级而不是判 FAIL」提供了模型侧的独立支持。**注意：一致不等于正确，模型看不到工程文件。**

另外 3 条是 `manual_confirm`，4/4 一致判 UNVERIFIABLE 属于预期——这类项目本就不该由机械取证判定。

### 累计

交叉验证真实调用累计 **80 次**（案例 1 的 52 + 案例 3 的 12 + 案例 4 的 16），全部成功，引擎判定零翻转。
文档已同步：`docs/crosscheck-runs/README.md`、README、验收表（A17 / D4 / D6）、项目简述、
演示视频脚本与清单。

### 本轮没有解决什么

- **PASS 项仍未纳入复核**：`--scope non-pass` 是刻意选择（模型看不到工程文件，很难发现漏检，
  而成本与条数成正比）。案例 4 若改用 `--scope all`，是 53 × 4 = 212 次调用。
- **演示视频仍未录制**（赛事必需项）。
- 两把 API key 建议赛后轮换。


---

## 2026-12-05（续八）案例 3 回补板上封装断言 + 新增注入缺陷 E06

### 背景

「续六」与验收表 D9-4 都记着同一条遗留：**案例 3 未加板上封装断言**——
意图只规定 U1 为 SOIC-8，未规定阻容封装，且当时以「不改动已完成的案例 3 缺陷注入基线」为由没有回补。
本轮按用户选择把它补上（演示视频仍按用户要求放到最后）。

### 做了什么

- 新增断言 `C2-9`（`pcb_component_footprint`）：**U1 在 PCB 上实际分配的封装必须为 SOIC-8**。
  意图依据只有一条：`intent.md`「板子做什么」写明板载 AT24C02（24C02CT-I/SN，**SOIC-8**）。
  它与 `C1-4a`（`component_footprint`，读器件库属性）同源，但取**板上证据**：
  PCB 器件记录的 `footprint_uuid` 指向的封装文档标题。
- 板上实测封装为 `SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL` → 判 **PASS**。
  **工程文件一个字节都没改**，只加断言。
- 新增注入缺陷 `E06`「板上封装错误（IC）」：把 U1 所用封装文档标题改为 `SOIC-16_...`
  （**焊盘几何未改**，与案例 4 的 F08 / F24 同为简化注入）。

### 基线与注入实验的变化

| | 断言数 | PASS | FAIL | UNVERIFIABLE | 退出码 |
|---|---|---|---|---|---|
| 回补前 | 34 | 31 | 0 | 3 | 0 |
| 回补后 | 35 | 32 | 0 | 3 | 0 |

| | 缺陷数 | 检出 | 对照组误报 |
|---|---|---|---|
| 回补前 | 5（E01–E05） | 5 | 无 |
| 回补后 | 6（E01–E06） | 6 | 无 |

`E06` 的新 FAIL **只有 `C2-9` 一条**，无连带检出——板上封装名被换错不会污染其它断言的判定。

修订前后断言集哈希、为什么不用 `require_library_match`、以及「修订前哈希不是画板前冻结」这一点，
都记在 `cases/i2c-pullup-min/assertions-amendments.md`。

### 刻意没做的

- **不给 R1 / R2 / C1 / J1 加板上封装断言**：`intent.md` 没有规定它们的封装。
  这与案例 1 的 `D02` 盲区是同一条纪律——没有意图依据就不加断言，检出率不能靠补断言抬高。
- **没有重跑案例 3 的多模型交叉验证**：那份记录复核的是 3 条非 PASS 项（`C2-3` / `C3-0` / `C3-1`），
  `C2-9` 是 PASS 项、不在 `--scope non-pass` 范围内，结论不受影响。已在
  `docs/crosscheck-runs/README.md` 第八节注明。

### 回归

- 全量测试 **435 项全绿**（434 → 435：案例 3 注入测试新增 1 项
  「板上封装被换错必须由 `C2-9` 检出且零连带」）。
- 案例 1（49 = 36 / 7 / 6）与案例 4（53 = 49 / 0 / 4）基线未变化。
- 固化的数字同步更新：`tests/test_mcp.py` 两处（断言数 34 → 35）、README、验收表（D2 / D3 / D9-4 / D10 回归）、
  项目简述、演示视频脚本与清单、`docs/crosscheck-runs/README.md` 第八节。

### 本轮没有解决什么

- 演示视频仍未录制（赛事必需项）。
- 其余既有缺口未变：案例 1 的 `D02` 仍是断言集盲区、去耦距离几何断言未做、
  修复补丁与回归验证未做、4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、
  未做人工核对基线、两把 API key 建议赛后轮换。


---

## 2026-12-05（续九）第 28 类断言 `pcb_pad_distance` + 去耦距离能力验证实验

### 背景

「续八」与验收表 D6 都记着同一条遗留：**规划 2(1) 举例的「去耦距离 < 5mm」几何断言未做**，
引擎只有拓扑级判定。本轮按用户选择把它补上（演示视频仍按用户要求放到最后）。

### 先做调查，结论改变了做法

动手前先查了三个案例的意图，结论是：**没有任何一个案例规定了去耦距离阈值**；
案例 4 的 `intent.md` 甚至明写「本板不含去耦距离几何断言」。

这意味着「把 5mm 写进案例断言集」会直接违反项目自己的纪律
（案例 1 的 `D02` 盲区、案例 4 的 `D1-10a` 断言过度规定，都是这条纪律的来源）。
因此本轮交付的是**引擎能力 + 真实数据的能力验证实验**，而不是任何案例的新断言。

### 做了什么

- 新增第 28 类断言 `pcb_pad_distance`（`src/assertboard/evaluators.py`）：
  `from` / `to`（对象，可指定 pin；省略 pin 取该器件全部焊盘）+ `max_mm`（必填正数），
  判定两组焊盘的**最小 2D 中心距**是否 ≤ 阈值。
  取不到坐标一律 `UNVERIFIABLE`（位号不存在 / 引脚不存在 / 无焊盘记录 / 未配置 PCB）；
  断言定义有误一律 `ERROR`（缺参、阈值非正或类型错、from 与 to 同一焊盘集合——距离恒为 0，
  报 ERROR 而不是白送一个 PASS）。
- LLM 规格表同步（`llm/prompt.py` 的 `PARAM_TYPES` + `KIND_SPECS`）：
  在 `max_mm` 的说明里写明「**阈值必须来自设计意图原文；意图没有规定距离就不要生成这条断言
  （凭经验设阈值属于过度规定）**」；生成期校验（`llm/generate.py`）补必填参数与网表存在性校验。
- 新增 `tests/test_pcb_pad_distance.py` **27 项**：真实板实测与回归锁、阈值边界含等、from/to 对称、
  多焊盘取最小、内存变异翻转、跨层照常判定、UNVERIFIABLE 4 种、ERROR 5 种、规格同步，
  以及**纪律锁 `test_not_used_by_any_case`**（任何案例的断言集出现该 kind 即测试失败）。
- 新增能力验证实验 `tools/exp_decoupling_distance.py`，归档在 `docs/decoupling-distance/`：
  真实**文件级**注入（改写 `.epcb2` 的 `COMPONENT` 坐标，把去耦电容挪到板框内最远一角），
  注入后**回读校验**器件坐标确实变了、距离确实变大，否则判实验无效；
  脚本内另写一份独立的最小中心距实现，与求值器证据里的数字逐项比对（偏差 > 0.001mm 即无效）；
  报告里「拓扑断言都是 PASS」这句话也由脚本现场跑案例核对，不空口断言。

### 实测结果（阈值由实验设定，不是任何案例的意图）

| 案例 | 配对 | 原始距离 | 5mm | 15mm | 挪远后 | 5mm | 15mm |
|---|---|---|---|---|---|---|---|
| `i2c-pullup-min` | C1 ↔ U1.8（VCC） | 9.713mm | FAIL | PASS | 16.750mm | FAIL | FAIL |
| `ldo-3v3-min` | C1 ↔ U1.3（VIN） | 4.282mm | PASS | PASS | 24.928mm | FAIL | FAIL |
| `ldo-3v3-min` | C2 ↔ U1.2（3V3） | 8.183mm | FAIL | PASS | 23.554mm | FAIL | FAIL |

三组配对在 15mm 阈值下全部「原始 PASS → 挪远 FAIL」，说明判定确实由几何证据驱动。

**这组数字的价值**：按 5mm 经验值，案例 3 的 C1 与案例 4 的 C2 都不达标——
而这两块板子的去耦拓扑断言（`C1-7c` / `D1-8a` / `D1-8b`）**全部 PASS**。
**电容离电源引脚有多远，拓扑断言完全看不见**，这正是本类断言要补的缺口。

### 刻意没做的

- **没有把该断言加进任何案例的断言集**：三个案例的意图都没有规定距离阈值。
  案例 3 的 C1 放底层并旋转 90° 是 `intent.md` 故意为之的验证安排，9.713mm 是该安排的结果，
  是否接受由工程师判断——引擎只负责把证据摆出来。
- **没有替任何案例补写意图**：意图只能由设计方给出，助手不得代写。
- **没有改任何案例的工程文件**：实验只读源工程，脚本内校验源 PCB 哈希前后一致。

### 回归

- 全量测试 **462 项全绿**（435 → 462：新增 27 项）。
- 三案例基线未变化：案例 1 = 49 = 36 / 7 / 6（退出码 1）；案例 3 = 35 = 32 / 0 / 3；案例 4 = 53 = 49 / 0 / 4。
- 文档同步：README（28 类 / 462 项 / 断言类型表 / 后续开发计划第 5 项）、
  验收表（新增 A19 与 D11 节、D3 与 D-4 的类别统计、D6 缺口表）、
  项目简述、`skill/assertboard/SKILL.md`、案例 4 的 `intent.md` 与 `selection.md`、
  演示视频脚本与清单。

### 本轮没有解决什么

- **演示视频仍未录制**（赛事必需项）。
- 距离是**焊盘中心 2D 距离**，不含焊盘尺寸、层间过孔与回路面积；跨层时会低估真实回路长度
  （证据里写明两层）。4 层板、内电层未验证。
- 其余既有缺口未变：案例 1 的 `D02` 仍是断言集盲区、修复补丁与回归验证未做、
  铺铜 `POURED.pourFill` 几何未解释、未做人工核对基线、
  PASS 项未纳入交叉验证复核、两把 API key 建议赛后轮换。


---

## 2026-12-05（续十）案例 1 的 D02 盲区：补齐意图依据后解决

### 背景

「续九」与验收表 D6 都记着同一条遗留：**案例 1 的 `D02` 长期检不出来**——
它把 R8 的网表 `Supplier Footprint` 由 0603 改成 0402，而 BOM 仍是 `R0603`。
当时判断这是**断言集盲区**：意图只规定了 R6/R7 的封装，没有规定 R8，
补一条没有意图依据的断言只会抬高检出率，所以如实保留为盲区（12 / 13）。

### 动手前先实测，结论改变了做法

只读探测（源案例未动，D02 变体建在临时目录）：

| 场景 | `bom_footprint_match`（限定 18 个命名可比器件） |
|---|---|
| 原始工程（对照） | **PASS**「比对 18 个器件封装一致」——零误报 |
| 注入 D02 | **FAIL**「R8 expected=0402 actual=R0603」 |

关键发现：**D02 不需要知道 R8 的设计封装就能检出**——BOM 与网表互相矛盾本身就是交付物缺陷，
引擎的 `bom_footprint_match` 早有这个能力（案例 3 的 `C1-8c` 一直在用）。
缺的只是**意图依据**：交付要求是否包含「BOM 中的封装必须与网表一致」。

### 做了什么

- **`intent.md` 交付要求补一条**：「BOM 中的封装必须与网表一致（命名体系不可比的连接器除外，需人工核对）」，
  并附「2026-12-05 补充（设计方确认，非引擎自行补断言）」说明块，写明原文只写了位号集合。
  **该要求由设计方明确确认，引擎不代写意图。**
- **新增断言 `B1-15c`**（`bom_footprint_match`）：限定 18 个命名体系可比的器件
  （排除 J1 / J2 两个连接器）。不限定时整条断言会因「跨来源不可比」降级为 UNVERIFIABLE，
  在真实工程上就没有判定能力了。
- **更新缺陷定义**：`D02` 的 `expected` 由 `[]` 改为 `["B1-15c"]`，
  说明改为记录「曾经是盲区、现由跨来源矛盾检出」。

### 基线与注入实验的变化

| | 断言数 | PASS | FAIL | UNVERIFIABLE | 退出码 |
|---|---|---|---|---|---|
| 修订前 | 49 | 36 | 7 | 6 | 1 |
| 修订后 | 50 | 37 | 7 | 6 | 1 |

| | 缺陷数 | 检出 | 漏检 | 对照组误报 |
|---|---|---|---|---|
| 修订前 | 13 | 12 | D02 | 无 |
| 修订后 | 13 | **13** | 无 | 无 |

`D02` 的新 FAIL **只有 `B1-15c` 一条**，零连带（`collateral=[]`）。
修订前后 `assertions.json` / `intent.md` 的哈希、为什么限定 18 个器件，都记在
`cases/breath-led/assertions-amendments.md`。

### 刻意没做的

- **没有加「R8 封装必须是 0603」这类断言**：意图仍然没有规定 R8 的设计封装。
  本轮补的是**交付物自洽**（BOM 与网表不得互相矛盾），不是替设计方规定 R8 的封装。
- **没有改 `pcb_component_footprint` 的适用范围**：它比对 PCB 板上实际封装，
  D02 只改器件库属性，因此它依然不命中——这是正确的，不是漏检。
- **没有重跑案例 1 的多模型交叉验证**：`B1-15c` 在原始工程上是 PASS 项，
  不在 `--scope non-pass` 范围内。已在 `docs/crosscheck-runs/README.md` 第八节注明。
- **没有重跑断言集质量量化**：模型断言集未重新生成，`docs/assertion-quality/report.md`
  保留为历史快照并加注说明，不改数、不重跑。

### 一个连带更正

案例 3 早期相对案例 1 的**类型层面**优势（新增 `bom_footprint_match`）随着 `B1-15c` 消失了。
验收表 D2 / D-4 已更正：案例 3 的价值转为**数据形态覆盖**（底层器件、非零旋转、真实覆铜、墓碑记录）。
类别统计同步更新为：案例 1 用 26 类、案例 3 用 25 类、案例 4 用 26 类，并集仍 26 类。

### 回归

- 全量测试 **463 项全绿**（462 → 463：新增「D02 由 `B1-15c` 检出且零连带」与
  「`B1-15c` 在未注入工程上必须 PASS」两项，替换掉原先的「盲区必须未检出」锁）。
- 案例 3（35 = 32 / 0 / 3）与案例 4（53 = 49 / 0 / 4）基线未变化。
- 文档同步：README（各案例预期结果、注入指标、D02 经过、断言集质量快照注、目录结构、后续开发计划）、
  验收表（新增 A20 与 D12 节，更正 D2 / D3 / D-4 / D6 / D9-4 / D11 的相关表述）、
  项目简述、`skill/assertboard/SKILL.md` 硬规则第 1 条、案例 1 的 `intent.md` 与新增的修订留痕、
  案例 3 / 4 的 `intent.md` 引用措辞、演示视频脚本与清单、`docs/assertion-quality/report.md`、
  `docs/crosscheck-runs/README.md` 第八节。

### 本轮没有解决什么

- **演示视频仍未录制**（赛事必需项）。
- **J1 / J2 的封装一致性仍需人工核对**：两个连接器的封装命名跨来源不可比
  （网表 `SMD` / `XH2.54-2PSMD` vs BOM `USB-C_SMD-TYPE-C-31-M-12_1` / `CONN-SMD_2P-P2.50-WT`）。
- **第三方画板 Agent 的产出仍未验证**（案例 4 是自产自验）。
- 其余既有缺口未变：修复补丁与回归验证未做、4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、
  未做人工核对基线、模型断言集未按含 PCB 的规格重新生成、PASS 项未纳入交叉验证复核、
  两把 API key 建议赛后轮换。
## 2026-12-05（续十一）修复提案（只读）+ 回归验证：把规划 2(4) 的后半段补上

### 背景

验收表 D6 长期挂着一条**未做**：「生成可执行的修复补丁并回归验证」。
在此之前，违反项只能定位到「图页 / 位号 / 引脚 / 网络 / 坐标」，但「怎么改」全靠人。
简述 2(4) 写的是「生成可执行的修复补丁（写回工程前需人工确认），并回归验证」——
前半句（定位）早已实现，后半句一直没做。本轮补上，并刻意把「写回」排除在外。

### 做了什么

1. **引擎重构**：`engine.py` 拆出 `build_context(case_dir, assertion_file)` 返回
   `(meta, assertions, ctx)`，`run_case` 改为调用它，行为不变。`repair` 复用同一套路径解析与取证，
   避免两处口径漂移。
2. **新建 `src/assertboard/repair.py`**：
   - 提案分三级——`mechanical`（属性级单值替换，**目标值只取自断言参数，即意图依据**）、
     `needs_decision`（跨来源矛盾或断言未给目标值，**不猜改哪一侧、不给具体值**）、
     `needs_design`（拓扑与几何，必须人工设计）。
   - `MECHANICAL_FIELDS` 只有三对：`component_value` → `Value`、
     `component_footprint` → `Supplier Footprint`、`component_lcsc` → `Supplier Part`。
   - **连带影响按真实工程数据算出**（立创编号需重新选型、BOM 值/封装需同步、PCB 板上封装需同步），只列清单不执行。
   - `apply_to_copy` 复用 `inject.make_variant`，只在**副本**上改网表属性并回读校验。
   - `compare_reports` 逐条分类 `fixed` / `still_violated` / `new_violation` / `new_error` / `verdict_changed`，
     **新增违反或新增错误即阻断**。
   - 只对 `FAIL` 出提案；`UNVERIFIABLE` / `ERROR` 不产生提案。
3. **CLI 新增 `repair` 子命令**：`--assertions` / `--regress` / `--work` / `--keep` / `--json` / `--md` / `--quiet`；
   退出码 `0` 无违反 / `1` 有违反 / `2` 执行失败 / `3` **回归未通过**。
4. **新建 `tests/test_repair.py`（29 项）**：含「目标值必须来自断言参数」「所有已注册 kind 都必须有明确分级
   （不得静默落到 mechanical）」「源案例哈希前后一致」「副本里 BOM/PCB 不得被改」
   「半截修复必须被拦（`new_violation` 含 `B1-15c`）」「未知位号必须抛 `RepairError`」「两次应用确定性」。

### 实测：主流程回归**未通过**，这才是有价值的结论

案例 1 基线 50 = 37 PASS / 7 FAIL / 6 UNVERIFIABLE（未变）。7 条违反 → 3 条 `mechanical`
（B1-3 R5 值 100Ω→220Ω、B1-4a/B1-4b R6/R7 封装 0402→0603）+ 4 条 `needs_design`
（B1-4c/B1-4d 板上封装、B1-19/B1-21 缺定时电阻）。

| 场景 | PASS | FAIL | UNVERIFIABLE | 新增违反 | 结论 |
|---|---|---|---|---|---|
| 基线 | 37 | 7 | 6 | — | — |
| 只改网表属性 | 39 | 5 | 6 | **B1-15c** | **未通过，退出码 3** |
| 再同步 BOM（对照实验） | 40 | 4 | 6 | 无 | 通过 |

`B1-15c` 的来历正是上一轮：只把网表改成 `R0603` 而 BOM 仍写 `R0402`，等于**制造了一个新的跨来源矛盾**。
所以结论是：**属性级补丁不得单独写回**——回归验证拦住半截修复，这正是它该干的事。

### 对照实验与必须声明的假设

`tools/exp_repair_with_bom_sync.py` 在副本上额外同步 BOM 的 `Footprint` / `Value` 两列
（列字母 E / F；不碰 PCB、不碰立创编号）。必须在报告里写明的假设：

- `R0402 → R0603` 属**命名映射假设**，须人工确认；
- 立创编号**不改动**、PCB **不改动**；
- 所有写入只在**临时副本**。

脚本曾有一处记录错误：R7 的「from」读到了已被 R6 改过的同一 BOM 行（`R0603`），
已改为从**源案例** BOM 读原始值后重跑修正。

### 暴露的一条断言集盲区（如实记录，未补断言）

修复后立创编号仍指向旧料（R5 `C22775`、R6/R7 `C25905`），而值/封装已改。
案例 1 **没有**这三个位号的 `component_lcsc` 断言（`all_components_lcsc` 只要求编号非空），
因此「编号与值/封装不自洽」**没有任何断言能检出**。按纪律**未补断言**——
需设计方确认「换值/换封装必须同步重新选型」这条交付要求后，才补意图依据再补断言。

### 刻意没做的

- **不写回工程文件**，也不提供写回开关。
- **BOM / PCB 同步不自动执行**：那需要人工确认（尤其命名映射是假设），自动改会让回归验证失去意义。
- **MCP 未暴露 `repair`**：保持 4 个只读工具。
- **PCB 层提案一律 `needs_design`**：换板上封装等于重新布局，引擎不给具体改法。
- **没有重跑三个案例的基线与注入实验**：本轮只碰 `repair` 与 `engine` 的重构口，
  三案例基线与 13 / 13、6 / 6、26 / 26 的注入结果均未变化（492 项测试覆盖）。

### 回归

- 全量测试 **492 项全绿**（463 → 492，新增 `tests/test_repair.py` 29 项）。
  一次失败已修：`_FakeCtx` 缺 `netlist` 属性导致 `AttributeError`，补上后 29 项全绿。
- 三案例基线未变：案例 1 = 50 = 37 / 7 / 6；案例 3 = 35 = 32 / 0 / 3；案例 4 = 53 = 49 / 0 / 4。
- 归档：`docs/repair/{result.json,report.md,exp-bom-sync.json,experiment.md}`。
- 文档同步：README（记录行、CLI 用法与退出码、测试数、目录结构、后续开发计划第 4 项）、
  验收表（新增 A21 与 D13 节，更正 D6 与「不承诺能力」的「自动修复写回」条目）、
  项目简述 2(4) 行、`skill/assertboard/SKILL.md`（`repair` 命令、退出码 3、硬规则第 8/9 条、MCP 不暴露说明）、
  演示视频脚本与清单。

### 本轮没有解决什么

- **演示视频仍未录制**（赛事必需项）。
- **回归通过 ≠ 板子没问题**：同步 BOM 后仍违反 4 条（板上封装 2 条 + 缺定时电阻 2 条）。
- **「立创编号未重新选型」无断言覆盖**（见上，未补断言）。
- **第三方画板 Agent 的产出仍未验证**（按用户指示本项目不做画板 Agent，4(c) 如实标未做）。
- 其余既有缺口未变：4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、案例 3 的 `ATTRMATCHCODE` ERC warning 未消除、
  未做人工核对基线与「单模型自查」基线、模型断言集未按含 PCB 的规格重新生成、PASS 项未纳入交叉验证复核、
  两把 API key 建议赛后轮换。
## 2026-12-05（续十二）基线对照：单模型自查已实测，人工核对待填写

### 背景

简述 4(b) 要求把缺陷检出率与误报率**与「人工核对」和「单模型自查」两种基线对比**。
此前只做了「手写断言集 vs 4 份模型断言集」，两条基线都没做——这是验收表 D6 长期挂着的缺口。
本轮先做不需要人参与的那一条：单模型自查。

### 做了什么

1. **新建 `src/assertboard/baseline.py`**：
   - `build_digest`：只读 `export/` 与 `pcb/`，整理网表器件属性 / 网络成员 / 悬空引脚、BOM、贴片坐标、
     PCB 板上器件与板上封装、焊盘网络、各网络铜、生产文件头校验与 Gerber 条目；
     **不读 `assertions.json`、不含任何判定或期望值**；末尾显式列出「未提供的数据」。
   - `build_messages` / `parse_findings`：固定提示词（带版本与指纹）+ 严格 JSON 输出解析。
   - `load_signatures` / `match_signature` / `score_findings`：签名命中规则与打分；
     **只把本变体实际注入的缺陷计入检出**；误报只在对照组统计。
   - `build_variant_digests`：复用 `inject.make_variant` 生成变体与摘要，源案例只读。
   - `run_single_model_baseline` / `rescore_study` / `render_report` / `prepare_manual_pack` / `score_manual_pack`。
2. **新建签名文件** `docs/baselines/signatures-breath-led.json`：13 条注入缺陷签名 + 4 条已知真实违反签名
   （按根因合并，对应引擎在原始案例上的 7 条 FAIL）。签名在跑实验之前写定。
3. **新建 `tools/exp_baseline_single_model.py`**（含 `--rescore`：用归档响应重算，不调用模型）与
   **`tools/manual_baseline_pack.py`**（盲评包生成与打分）。
4. **新建 `tests/test_baseline.py`（26 项）**：含「摘要不得泄漏断言 ID 与判定」「没有 assertions.json 也能生成摘要」
   「签名必须覆盖全部注入缺陷」「已知真实违反必须与引擎 FAIL 集合一致」「只把本变体缺陷计入检出」
   「命中别的注入缺陷签名不得豁免」「源案例哈希前后一致」「盲评包编号不得泄漏缺陷编号、key 不在包内」。

### 实测（28 次真实调用零失败）

| 评审方 | 检出 | 漏检 | 对照组误报 | 命中已知真实违反 |
|---|---|---|---|---|
| AssertBoard 引擎 | **13 / 13** | 无 | **0** | 7 / 7 |
| `deepseek/deepseek-chat` | 10 / 13 | D08 未布通、D10 线宽、D11 BOM 遗漏 | 0 | 3 / 4 |
| `zeoapi/gpt-6.2-astra` | 12 / 13 | D08 未布通 | **1** | 4 / 4 |

两个模型都漏 D08（删除 N2_LED 全部走线）：摘要里表现为「该网络走线 0 段」，
模型没把「焊盘在、铜没了」当缺陷——这正是断言式判定的价值。

### 一次打分规则修正（会让基线变好看的漏洞）

首轮规则把「命中其它注入缺陷签名」的报告排除在未覆盖报告之外。一个变体只注入一种缺陷，
对照组上更不该出现任何注入缺陷——这条豁免会**低估对照组误报**。
实测中 zeoapi 在对照组报的 VCC 问题正好命中 D03 的签名，被豁免掉了。
修正后用归档响应重算（`--rescore`，无新调用），对照组误报 0 → 1，并由回归测试锁住。

### 基线报出、引擎未覆盖的候选盲区：VCC 无供电来源

`gpt-6.2-astra` 在对照组上报「BAT 没有为板内 VCC 供电的路径」，14 个变体里出现 7 次。
只读核实：VCC 的 7 个成员是 `R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8`——
**没有连接器引脚，也没有稳压器输出**；`U3` 是 TP4056，按数据手册第 8 脚是 CE 而非电源输出。
意图只写「U1 与 U2 的 VCC（8 脚）与 GND（1 脚）必须正确接电」，
**没有规定「板内供电网络必须有供电来源」**；`B1-2` 只判定 VCC 引脚是否接在 VCC 网络上——
接对了网络、但没有电源驱动，查不出来。

**按纪律不加断言**（与 D02 同一处理）：需设计方确认该交付要求后才补意图依据再补断言。
另需注意：摘要未提供器件数据手册，模型对 TP4056 引脚功能的判断来自自身记忆，需人用数据手册复核。

### 人工核对基线：协议就绪，尚未填写

`docs/baselines/manual-pack/` 含 14 个变体的摘要与空白表单（`V01`–`V14`），
编号由固定种子打乱，评审员不知道注入了什么、也不知道哪个是对照组；
编号 → 缺陷映射 `manual-pack-key.json` 放在**包外**。
**当前 0 份表单已填写 → 人工核对基线仍未完成。**

### 刻意没做的

- **没有把基线做成 CLI 子命令**：它是实验工具，不是验收能力；Skill 与 MCP 都不暴露。
- **没有为了让基线好看而放宽签名**：签名在实验前写定，跑完只修了会低估误报的规则漏洞。
- **没有替设计方确认 VCC 供电要求**：无意图依据不加断言。
- **没有重复采样**：每个变体每个模型只跑一次，不给方差。

### 回归

- 全量测试 **518 项全绿**（492 → 518，新增 `tests/test_baseline.py` 26 项）。
- 三案例基线未变：案例 1 = 50 = 37 / 7 / 6；案例 3 = 35 = 32 / 0 / 3；案例 4 = 53 = 49 / 0 / 4。
- 源案例只读（哈希由测试固化）；盲评包生成不改动源案例。
- 归档：`docs/baselines/{README.md,signatures-breath-led.json,single-model/,manual-pack/,manual-pack-key.json}`。
- 文档同步：README（记录行、目录结构、测试数 492 → 518、后续开发计划新增基线与候选盲区两项）、
  验收表（新增 A22 与 D14 节，更新 D6 的 4(b) 行）、项目简述 4(b) 行、演示视频脚本与清单。

### 本轮没有解决什么

- **人工核对基线仍未完成**（等真人评审员填盲评表单）。
- **VCC 无供电来源**是候选盲区，待设计方确认意图依据。
- 「换值 / 换封装后立创编号必须重新选型」仍是候选盲区（上一轮暴露）。
- **演示视频仍未录制**（赛事必需项）。
- 其余既有缺口未变：4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、案例 3 的 `ATTRMATCHCODE` ERC warning 未消除、
  模型断言集未按含 PCB 的规格重新生成、PASS 项未纳入交叉验证复核、第三方画板 Agent 产出（4(c)）按用户指示不做、
  两把 API key 建议赛后轮换。

## 2026-12-05（续十三）人工核对盲评包修正 + 演示视频录制前准备

### 做了什么

- **盲评包补设计意图**（修正一处会让人工基线被系统性低估的不公平）：
  单模型基线拿到的是「设计意图 + 数据摘要」，盲评包原先只给评审员摘要。
  没有意图，人无法判断「与意图不符」。现在 `intent.md`（所有变体共用）与评审须知 `README.md` 随包发出，
  每份 `digest.md` 顶部指向意图；重新生成后**编号映射未变**（固定种子 20261205）。
- **评分器加防呆**：空白表单与「确实没发现问题」在文件里长得一样，
  所以 `score` 检测未填写的表单——只要还有空白就**拒绝生成结果文件**并以退出码 2 结束
  （调试可加 `--allow-incomplete`，结果里带 `incomplete: true`）。结果文件默认改到包外。
- **演示视频录制前准备**（成片未录）：
  - 按赛事页「作品提交要求 → 02 功能演示」逐条对齐脚本（使用场景 / 真实输入与操作过程与可核验结果 /
    条件变化或异常处理 / 完成情况与限制与复现方法 / 统一话题）。
  - 新增 `tools/make_demo_subtitles.py`：生成字幕 + **校验语速**。
    首轮校验发现原脚本镜头 8 把 **717 字塞进 40 秒（17.9 字/秒）**，根本念不完；镜头 5、6 也超速。
    已把镜头 8 拆成「完成情况」与「限制与复现」两个镜头，并按实际字数重排时间轴：
    全片 **2253 字 / 8 分 15 秒 / 4.6 字/秒**，11 个镜头全部落在 3.5–6.0 字/秒。
  - 新增 `tools/prepare_demo_materials.py`：把 7 条要展示的**只读**命令实跑落盘并核对退出码，
    不一致直接报错——开录前就能发现「仓库改了但脚本没改」。
  - 顺带修正一处脚本事实：`repair` 有提案时退出码是 **1**（不是 0），`--regress` 未通过是 3。

### 回归

- 全量测试 **521 项全绿**（518 → 521，新增 3 项：意图随包、空白判未填写、填满后 incomplete 清除）。
- 三案例基线未变：案例 1 = 50 = 37 / 7 / 6；案例 3 = 35 = 32 / 0 / 3；案例 4 = 53 = 49 / 0 / 4。
- 盲评包 14 份表单仍为空白（人工核对基线**仍未完成**）；`score` 实测拒绝出分、退出码 2、未生成结果文件。
- 素材包 7 条命令实跑，退出码全部与脚本一致。

### 本轮没有解决什么

- **人工核对基线仍未完成**（等真人评审员填 14 份盲评表单）。
- **演示视频仍未录制**：脚本、字幕、语速校验、实跑素材都已就绪，剩下录制、配音、发布。
- VCC 无供电来源、「换值/换封装后立创编号必须重新选型」两条候选盲区仍待设计方确认。
- 其余既有缺口未变：4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、案例 3 的 `ATTRMATCHCODE` ERC warning 未消除、
  模型断言集未按含 PCB 的规格重新生成、PASS 项未纳入交叉验证复核、第三方画板 Agent 产出（4(c)）按用户指示不做、
  两把 API key 建议赛后轮换。

## 2026-12-05（续十四）第 29 类断言 `power_net_supply_source` + 案例 1 交叉验证 v3

### 起因：设计方拍板「VCC 供电要求按项目的来」

上一轮单模型自查基线报出「VCC 疑似无供电来源」，因意图未规定该要求，按纪律只记为候选盲区。
本轮设计方明确：**按案例 1 自身的设计意图执行**。核实意图原文三句话——
「单节锂电池供电」「VCC 是板内供电网络，与 VBUS 不可混接」「U1 与 U2 的 VCC 与 GND 必须正确接电」——
「必须正确接电」在工程上必然要求该网络存在供电来源，因此这是**意图的直接推论**，不是凭经验补断言。

### 工程事实（只读核实）

| 网络 | 成员 |
|---|---|
| `VCC`（7） | `R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8` |
| `BAT`（3） | `C6.1, J2.1, U3.5` |
| `VBUS`（4） | `C2.1, J1.A4B9, J1.B4A9, U3.4` |

- `VCC` 与入口网络之间**唯一**的联系是 `U3`（多引脚器件），**没有任何二端器件桥接**。
- TP4056（ESOP-8）引脚：`1=TEMP、2=PROG、3=GND、4=VCC、5=BAT、6=STDBY、7=CHRG、8=CE、9=EPAD`，
  **没有电源输出引脚**；4 家数据手册（拓微 / 拓品微 / 友台 / Mouser）一致。
- 网表 `pinInfoMap` 的 `name` 字段全为空 → **无法从工程文件证明引脚功能**。

结论：**按当前网表，案例 1 的 U1/U2 第 8 脚无电、板子上不了电；而 ERC 0 error、DRC 0 项错误。**

### 新增第 29 类断言 `power_net_supply_source`

- 参数：`power_net`（必填）、`entry_nets`（必填，须来自意图）、`source_connectors`、`via`（默认 `["R","L"]`）、
  `max_hops`（默认 4）、`exclude_nets`（默认 `["GND"]`）、`datasheet`（位号 → 引脚功能 + `supply_output_pins`）。
- 四态口径：直接接入口 / 声明的供电连接器 / 经 `via` 无源通路 / 已声明的电源输出脚 → PASS；
  多引脚器件未声明引脚功能、或二端器件不在 `via` 内（如二极管，方向未知）→ UNVERIFIABLE；
  已声明但都不是电源输出 / 无任何器件联系 / `power_net` 不存在 → FAIL；入口网络都不存在 → UNVERIFIABLE；参数错误 → ERROR。
- **两条硬边界**：①多引脚器件**不可穿越**（否则「BAT 经 U3 到 VCC」会被当成有来源）；
  ②默认排除 `GND`（否则任何网络都能经 GND 假装有来源）。均由测试固化。
- 配套同步：`llm/prompt.py`（`PARAM_TYPES` / `KIND_SPECS`，示例 `P-10`）、`llm/generate.py`（必填参数）、
  `repair.py`（`_DESIGN_REASONS`：供电网络缺来源 → 需人工设计供电路径）。
- 新增 `tests/test_power_supply.py` **18 项**：规格齐备、案例 1 真实网表三种声明情形、合成网表 8 种拓扑、
  参数错误、以及「只有案例 1 能用这条断言」的纪律锁。

### 案例 1 的落地与连带重跑

| 项 | 结果 |
|---|---|
| `intent.md` | 补交付要求条目 + 「数据手册要点」+ 补充说明（设计方确认） |
| `assertions.json` | 50 → **51** 条，新增 `B1-26`；SHA-256 `bacec121…` → `48d07108…` |
| 基线 | 51 = 37 PASS / **8 FAIL** / 6 UNVERIFIABLE，退出码 1；`B1-26` FAIL，定位到 `VCC` 与 `U3.8`（图页 `P1(350,300)`、PCB `(13.335, 17.8943) mm`） |
| 注入实验 | 仍 **13/13**、对照组零误报；`B1-26` 在 13 个变体中**零附带检出** |
| 修复提案 | 8 条 = 3 `mechanical` + 5 `needs_design`；`B1-26` 属 `needs_design` |
| 回归验证 | 只改属性 → 仍新增 `B1-15c`、退出码 3；同步 BOM 后 40 PASS / **5 FAIL** / 6 UNVERIFIABLE、无新增违反 |
| 单模型基线 | `--rescore`（未调用模型）：`gpt-6.2-astra` 对照组误报 1 → **0**、命中已知真实违反 4 → **5**；`deepseek-chat` 不变 |

顺带修掉两处实现问题：

1. `repair` 对同一断言的多条 `needs_design` 提案会输出重复行（`B1-26` 有网络级与引脚级两条违反项）。
   现按断言合并、**保留全部定位信息**；`mechanical` / `needs_decision` 不合并（一条违反项对应一条可执行动作）。
   CLI 同时补印 `needs_design` 的**原因**与**定位**。
2. 打分口径回归锁 `test_matching_another_injected_signature_is_not_exempt` 因 `K5` 生效而失效
   （那条 VCC 报告已能命中已知真实违反）。改用一条**只命中 D03、不命中任何已知真实违反**的报告继续锁住规则，
   并新增 `test_vcc_supply_finding_is_known_real_not_false_positive`。

### 案例 1 的多模型交叉验证 v3（真实调用）

非 PASS 项 13 → 14 条后，v2 记录覆盖不到 `B1-26`，按同一提示词（`crosscheck-prompt/2`，指纹 `b044f22469ca`）重跑。

| 项 | 值 |
|---|---|
| 复核条数 | 14（8 FAIL + 6 UNVERIFIABLE） |
| 一致 / 分歧 / 含矛盾复核条目 | 11 / 3 / 1 |
| 不完整 / 全部失败 | 0 / 0 |
| 真实调用 | **56 次，0 失败、0 不完整**，total tokens 56,082 |
| 引擎判定翻转 | **0** |
| 升级人工复核 | 3（`B1-4a`、`B1-4b`、`B1-26`） |

**跑了三次。第 1 次完整归档；第 2 次只留控制台日志（结果文件被第 3 次覆盖，如实说明）**：

1. `v3-detector-fp/`：4/4 模型都判 FAIL、与引擎一致，但其中 2 条被**矛盾检测器误标**——
   「仅**通过** R1/R4」「入口网络的**通路**」里的「通过」被当成「判定通过」。这是**子串误报**。
   修法不是放宽规则，而是把 `FAIL` 侧的「通过」换成明确表示「判定通过」的搭配
   （通过校验 / 通过检查 / 通过断言 / 通过验证 / 判定通过 / 应通过 / 已通过 / 测试通过），并排除「一致性」；
   `PASS` 侧关键词与否定窗口未动。新增 3 项测试锁住。
2. `v3-max2048/`：默认 `max_tokens=2048` 下，`B1-26` 的两条 deepseek 复核被推理模型的 `reasoning_tokens` 预算截断、
   `B1-19` 一条 120s 超时 → 2 条 incomplete。
   **这次归档不完整**：与第 3 次写进同一目录，结果文件被第 3 次覆盖，只剩 `console.log`（14 条逐条结论都在）。
   原因是我重跑前没有先复制一份——第 1 次因为先复制到 `v3-detector-fp/` 才完整保留。
3. `v3/`（正式记录）：`--max-tokens 8192 --timeout 240` 后零不完整、零失败。

`B1-26` 在三次运行里分别得到 FAIL / 截断 / PASS——**同一断言、同一提示词，单模型复核本身不稳定**，
这正是「分歧只升级、不改判」的理由。最终记录里 `deepseek-flash` 判 `PASS` 而理由写「通路不存在、U3.8 是 CE」，
被矛盾检测自动标记（`conflict_hint = 违反`）。

### 演示视频脚本二次重排

加入 `B1-26` 与交叉验证 v3 的旁白后，镜头 2、7 一度过快（6.4 / 7.7 字/秒）。
按 `tools/make_demo_subtitles.py --suggest` 重排全片时间轴：
**2440 字 / 8 分 26 秒 / 4.8 字/秒**，11 个镜头全部落在 3.5–6.0 字/秒；字幕重新生成 **156 条**。
随后又把镜头 7 里「三次运行都原样归档」改成如实表述（第 2 次运行只留控制台日志），镜头 7 升到 5.6 字/秒，
按建议把镜头 7 加长 8 秒并顺延后续镜头 → **2479 字 / 8 分 34 秒 / 4.8 字/秒**，字幕 **159 条**。
7 条实跑素材重跑，退出码全部与脚本一致。

### 回归

- 全量测试 **543 项全绿**（521 → 543：新增第 29 类断言 18 项、盲评打分口径 1 项、修复提案合并 1 项、
  矛盾检测器误报修复 3 项，并同步更新案例 1 的固化数字）。
- 案例 3 = 35 = 32 / 0 / 3、案例 4 = 53 = 49 / 0 / 4，未变；**两个案例都没有加供电来源断言**（意图无此要求）。
- 源案例只读（哈希由测试固化）；**案例 1 的板子一个字节都没改**。

### 本轮没有解决什么

- **板子没修**：`B1-26` 是真实缺陷，但引擎只读、不写回工程。修法（VCC 接 BAT 或经二极管；`U3.8`(CE) 应接高电平或 GND）
  只写进修复提案，由设计方决定；案例 1 作为被测工程保留该缺陷。
- **人工核对基线仍未完成**（等真人评审员填 14 份盲评表单）。
- **演示视频仍未录制**：脚本、字幕、语速校验、实跑素材都已就绪，剩下录制、配音、发布。
- 「换值 / 换封装后立创编号必须重新选型」仍是候选盲区，待设计方确认。
- 交叉验证仍只覆盖非 PASS 项；模型断言集未按含 PCB 的规格重新生成。
- 其余既有缺口未变：4 层板未覆盖、铺铜 `POURED.pourFill` 几何未解释、案例 3 的 `ATTRMATCHCODE` ERC warning 未消除、
  第三方画板 Agent 产出（4(c)）按用户指示不做、两把 API key 建议赛后轮换。

---

## 2026-12-05（续十五）运行时取证：`lceda-pro` CLI + `invoke` 调 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*`

### 起因：项目简述第 3 节承诺过，但此前一条断言都没真正调用过 EDA 扩展 API

简述第 3 节写的是「`invoke` 在编辑器内执行 JS 调用 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*` / `eda.dmt_*` 取证」。
而此前引擎只解析导出文件与 `.epcb2` / `.esch2`——**ERC、DRC、叠层、器件重叠、立创编号与系统库属性的一致性，
全都没有任何断言能判**。本轮把它补上。

同时设计方确认两条新的交付要求：①原理图上器件不得重叠；②换值/换封装后立创编号必须重新选型（按 VCC 那条的流程处理）。

### 探针阶段：全部靠实测，不靠猜

| 发现 | 结论 |
|---|---|
| `open --path` 传目录 | `INVALID_ARGS: unsupported file type`——只接受 `.eprj3` **文件** |
| 工程载入是异步的 | `open` 约 0.4s 返回，但 `eda.dmt_Project.waitForReady()` 前 3–9 次返回 `false`；立刻读列表会拿到空工程树（`project=null`、`schematics=null`）。方案：环境探针内**以官方屏障为准有限次重试**（最多 40 次、间隔 500ms），始终不就绪即判取证失败，**绝不在空工程树上继续** |
| 图页列表来源 | `getAllSchematicsInfo()` 里每个原理图的 `page` 数组；`getAllSchematicPagesInfo()` 可能返回不可迭代值，弃用 |
| `LIB_Device.getByLcscIds` | **只接受单个 C 编号字符串**（复数名有误导），且必须传 `libraryUuid`（`lib_LibrariesList.getSystemLibraryUuid()`，本机 `0819f05c…`）才命中；返回的 `otherProperty` **没有库存字段** → 「贴片库有货」无法取证 |
| 叠层 `zIndex` | 自顶向下递增（实测 TOP=1000 / SUBSTRATE=1001 / BOTTOM=9000），铜层序列按 `zIndex` 升序即「从顶层到底层」 |
| 已验证的死路（不再重复试） | `lceda-pro --version`（`UNKNOWN_FLAG`）；`doc api --search stock`（0 命中）；DFM（非私有化构建 `NOT_PRIVATE`）；`getAutoJobStatus`（需 `startAutoRouting` 的 jobId，会改板）→ 布通率不做运行时断言 |

会话纪律：每轮取证后 `session close --destroy`，`session list` 核对无残留；取证只在**工程副本**上做。

### 实现

- `src/assertboard/evidence/runtime.py`：`collect` / `obtain` / `load_archived` / `save_archived` /
  `project_manifest_sha256` + 4 段只读探针 JS + `RuntimeEvidence` / `RuntimeStep`。
- 6 类新求值器（断言类型 29 → **35**）：`sch_erc_clean`、`sch_component_no_overlap`、`pcb_drc_gate`、
  `pcb_drc_detailed_clean`、`pcb_stackup`、`lcsc_reselection`；
  `NETLIST_DEPENDENT_KINDS` 加入 `lcsc_reselection`；`llm/prompt.py` 的 `PARAM_TYPES` / `KIND_SPECS` 同步（导入期自校验要求全覆盖）。
- **证据模式**：`ASSERTBOARD_RUNTIME` = `archived`（**默认**）/ `fresh` / `auto` / `off`。
  默认只读归档证据并校验工程文件清单哈希，不一致即 `UNVERIFIABLE`。
  选 `archived` 为默认的理由：结果可复现、评审环境不必临时拉起编辑器、且**工程改动后不会拿过期证据判定**。
- 官方接口「不得视为通过」的情形逐条落到判定里：`checkDetailed` 抛 `INCOMPLETE_RESULT`、`failedItems>0`、
  `uncheckedComponents` 非空、`waitForAllDocsConsistent` 返回 `ok=false & timeout=false`（接口不可用，非超时）、
  门禁 false 但详细结果 passed 且 0 违规（自相矛盾）→ 一律 `UNVERIFIABLE`。
- 过程中发现并修掉**自己的一个口径缺陷**：修复回归原先把「修复前 FAIL、修复后不再是 FAIL」一律算 `fixed`。
  补丁改了工程文件后归档证据失效，运行时断言会降级为 UNVERIFIABLE，于是「验证不了」会被谎报成「修好了」。
  现改为：`fixed` 只收 FAIL→PASS，新增 `unverified_after`，且 `passed` 要求无新增违反、无新增错误**且无 `unverified_after`**；
  `run_repair_study` 增加 `refresh_runtime`（CLI 侧 `--refresh-runtime`）。

### 能力验证实验（真实 CLI `4.1.126`，`HALF_OFFLINE`，`doctor` 报 `connected=true` / `versionMatch=true`）

`tools/exp_runtime_evidence.py` → `docs/runtime-evidence/breath-led.{json,md}`：

| 断言类型 | 未改动工程上的判定 |
|---|---|
| `sch_erc_clean` | PASS（0 error / 0 fatalError / 2 warn：`ATTRMATCHCODE` C4/C5/C6；`CHECKFLOATPIN` J1 的 B8/B7/A6/A7/B6/A8 与 U3 的 7、6 脚） |
| `sch_component_no_overlap` | **FAIL**（U3 × U1，`relation=partial`，交集 x[359.5,390.5] y[272.5,327.5]，重叠 31×55，方向 right，`checkedCount=20`、`uncheckedComponents=[]`） |
| `pcb_drc_gate` | PASS |
| `pcb_drc_detailed_clean` | PASS（`state=passed` / `totalCount=0` / `failedItems=0`，8 个类别计数全 0） |
| `pcb_stackup` | PASS（铜层 2、叠层 9 层、总厚 62.994 mil） |
| `lcsc_reselection` | PASS（12/12 编号库命中，工程属性与库属性零差异） |

- 翻转验证：把 C1（`C19702`）的值改成「10uF（改值未换料号）」→ `lcsc_reselection` 由 PASS 翻成 FAIL。
- 降级验证：`ASSERTBOARD_RUNTIME=off` → 6 类全部 `UNVERIFIABLE`，无一伪装成 PASS。

### 案例 1 的采用（只加有意图依据的两条）

| 项 | 结果 |
|---|---|
| `intent.md` | 「补充三（设计方确认）」：器件不得重叠；换值/换封装必须重新选型 |
| `assertions.json` | 51 → **53** 条，新增 `B1-10`（`sch_component_no_overlap`）与 `B1-27`（`lcsc_reselection`）；SHA-256 `48d07108…` → `8250795c…` |
| 归档证据 | `cases/breath-led/runtime/evidence.json`（CLI 4.1.126，图页 1 / PCB 1，库命中 12/12，工程清单哈希 `fef5386db8fc1a20`） |
| 基线 | **53 = 38 PASS / 9 FAIL / 6 UNVERIFIABLE**，退出码 1；`B1-10` FAIL、`B1-27` PASS |
| 注入实验 | 仍 **13/13**、对照组零误报；`B1-27` 在 D01 / D02 上各多一条**预期命中**（已写进两个缺陷的 `expected`） |
| 修复回归 | 9 条提案 = 3 `mechanical` + 6 `needs_design`；新增违反 `B1-15c` **+ `B1-27`**；`unverified_after` 为空；**同步 BOM 后依然未通过** |

**注入变体必须带上工程源文件与 `runtime/` 归档**——这是本轮踩到的一个实验设计问题：
`make_variant` 原先只复制 `export` / `pcb` / `sch`，变体缺 `.eprj3`，清单哈希必然对不上，
于是所有变体的运行时断言都是 `UNVERIFIABLE`，注入实验根本测不到新断言。
现已复制 `.eprj3` / `panel` / `.ecfg` 与 `runtime/`（注入器本身不改这些文件，不会掩盖任何缺陷）；
改了 `.epcb2` / `.esch2` 的变体哈希会变，运行时断言**如实降级**。

**原「断言集盲区」被堵上**：上一轮如实记录的「立创编号未重新选型没有任何断言能检出」，
在设计方确认交付要求后由 `B1-27` 覆盖，因此 `docs/repair/experiment.md` 第三节的结论
从「同步 BOM 后回归通过」改为「**依然未通过**，新增违反 `B1-27`」。

### 刻意没做的

- **ERC / PCB DRC / 图元越界 / 叠层没有进案例 1 的断言集**：`intent.md` 原文无此要求，按纪律不加
  （这四类引擎能力已实现并有真实 CLI 实验归档）。是否补意图依据需设计方决定。
- **不承诺「贴片库有货」**：无 API 可取证，只能 `UNVERIFIABLE`。
- **不改板子**：`B1-10` 的修法是在编辑器里挪器件，属 `needs_design`。
- **未重跑案例 1 的多模型交叉验证**：`B1-10` 是 FAIL 项、会进入 `--scope non-pass`，
  现有 `docs/crosscheck-runs/` 记录尚未包含 `B1-10` / `B1-27`，如实留作未做项。

### 回归

- 全量测试 **602 项全绿**；`tests/test_runtime.py` 56 项。
- 案例 3 = 35 = 32 / 0 / 3、案例 4 = 53 = 49 / 0 / 4，未变。
- 源案例只读（哈希由测试固化）；**案例 1 的板子一个字节都没改**。

### 本轮没有解决什么

- **官方四层板案例（4(a)）仍未做**：官方教程的参考工程在
  `github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai`（`board/rev3-4layer/prompt-badge-4layer.eprj3`），
  该仓库**没有 LICENSE**，因此按固定 commit 拉取、只把验收报告与哈希写进本仓库，不搬运其工程文件。
- 人工核对基线仍未完成（等真人评审员填 14 份盲评表单）。
- 演示视频仍未录制（音色已选 A，脚本/字幕/语速校验/实跑素材就绪）。
- 交叉验证仍只覆盖非 PASS 项；模型断言集未按含 PCB 的规格重新生成。
- 其余既有缺口未变：铺铜 `POURED.pourFill` 几何未解释、引脚级图页坐标仍缺、案例 3 的 `ATTRMATCHCODE` warning 未消除、
  第三方画板 Agent 产出（4(c)）按用户指示不做、两把 API key 建议赛后轮换。

---

## 续十六（2026-12-06）：官方教程四层板工程落进仓库（规划 4(a)）

**目标**：把项目简述 4(a) 承诺的「官方教程提示符徽章 4 层板工程」真正落进仓库——
外部工程、零人工介入、验收项对齐官方公开检查清单，并补上此前完全没覆盖的数据形态
（4 层叠层、内电层覆铜、256 颗 LED 点阵、生产数据导出）。

### 一、交付边界（先说清楚不做什么）

| 项 | 处置 | 原因 |
|---|---|---|
| 工程文件是否搬进仓库 | **不搬** | 上游仓库 `easyeda/using-easyeda-cli-to-design-pcb-with-ai` **无 LICENSE** |
| 复现方式 | `tools/fetch_official_4layer.py --dest <目录> [--verify-only]` | 固定 commit `84560a02a06ae3804fc7fb548f816f890463e947` 拉取 `board/rev3-4layer`，并与归档 `project_files` 逐文件核对 SHA-256，**不一致即退出 1** |
| 现场取证在哪做 | **工程副本**上做 | `.eprj3` 与编辑器双向同步，不手改工程文件 |
| 案例目录内容 | `intent.md` / `assertions.json` / `runtime/evidence.json` | 没有导出网表 / BOM / 坐标 / PCB 文件 → 案例是 `runtime_only` |
| `runtime_only` 的风险 | 已守住 | `engine.build_context()` 在 `project.runtime_only=true` 时不因缺网表报错，并把外部工程来源写进 `ctx.runtime_*`；**非 `runtime_only` 的既有行为不变**（`test_missing_netlist_still_raises` 仍通过） |
| 归档证据是否校验工程哈希 | 外部工程 + `archived` 模式 + 本地无 `.eprj3` → **跳过**，并在 `note` 写明复现方式 | 否则评审环境（无工程、无编辑器）根本跑不了这个案例 |

### 二、取证层扩展（`evidence/runtime.py`）

新增 `PROBE_PRODUCTION`（只读；逐项 `try/catch`；只对第一张就绪图页 / 第一块就绪板取数；超时单独放宽到 `600_000 ms`）：

- 两侧网表 `getNetlistFile('JLCEDA')` → 构件表 `designator → {device, mpn, lcsc, footprint, value, partClass, pins}` + summary
  （components / pins / nets / missingLcsc / uniqueLcsc / emptyNetPins）；
- 原理图↔PCB 差异（onlyInSchematic / onlyInPcb / pinDiffCount / pinDiffs≤60）；
- 导出文件信息（gerber / pnp / pcbBom / schBom / schNetlist / pcbNetlist / pcbInfo 的名称、大小、TSV 行数、数量合计、缺编号行）；
- `board`（pcbInfoText、pours、layers、netNames、pcbComponentPrimitives、pcbOnlyComponents）。

配套改动：

- `stripPins`：**只对 `production_detail_prefixes` 声明的前缀保留引脚级明细**，其余只留 BOM 级属性 + `pinCount` + `pinDetail:false`
  ——避免把整份网表落进归档；**未保留明细时 LED 断言判 `UNVERIFIABLE`，不猜**。
- `project_files_sha256()`：逐文件哈希；**`project_manifest_sha256` 算法保持不变**，避免已归档哈希失效。
- `parseTsv` 去引号。
- 生产探针失败只记 `errors.__probe__`，**不影响已有证据**；`collect()` / `obtain()` / `load_archived()` 新增外部工程与明细前缀参数。

### 三、新增 12 类生产数据断言（35 → 47）

`runtime_board_size`、`runtime_component_count`、`netlist_source_consistency`、`led_matrix_connectivity`、
`pcb_pour_net`、`manufacture_files_nonempty`、`bom_quantity_matches_components`、`key_part_present`、
`lcsc_coverage`、`nets_all_routed`、`pcb_drc_groups`、`runtime_lcsc_reselection`。

**纪律**：这 12 类**全部只读运行时证据**——`evaluators_production.py` 内不出现 `ctx.netlist` / `ctx.topology(`，
由源码扫描测试锁住（`test_no_production_kind_reads_repo_netlist`）；证据缺失一律 `UNVERIFIABLE`，绝不当作通过。
`llm/prompt.py` 的 `PARAM_TYPES` 与 `KIND_SPECS` 同步新增 12 项（`_selfcheck` 通过，47/47）。

### 四、现场取证与实测

采集过程（真实 CLI `lceda-pro` 4.1.126，后台任务）：`copy` → `open`（sessionId `bff1e609-6c3e-4630-9566-7140962d0180`）
→ `probe_env`（编辑器 4.1.126，第 5 次屏障就绪，图页 1 / PCB 1）→ `probe_sch` → `probe_pcb` → `probe_production`
（原理图 294 / PCB 295、仅 PCB 1 个、引脚级差异 0、导出 7 个文件）→ `probe_library`（18/18 命中）
→ `session_close` → `cleanup`；工程清单哈希 `f3da60a2263ecb8d`，采集于 2026-12-06T13:03:24，逐文件哈希 5 个。

**实测基线：21 条断言 = 18 PASS / 2 FAIL / 1 UNVERIFIABLE（退出码 1）**

| 断言 | 实测 | 状态 |
|---|---|---|
| `PB-1` 板尺寸 | 3800×1950 mil = **96.52×49.53 mm** | ✅ |
| `PB-2` 铜层 | 4 层，序列 `TOP/SIGNAL/SIGNAL/BOTTOM`，总厚 66.68 mil | ✅ |
| `PB-3` DRC 严格口径 | `state=failed totalCount=1 failedItems=0`；8 分组仅 `Netlist Error=1`（`Import Changes`） | ❌ **FAIL** |
| `PB-4` DRC 豁免 `Netlist Error` | 其余 7 组全 0，报告注明需评审方确认 | ✅ |
| `PB-5` ERC | 0 error / 0 fatalError + 2 warning（`ATTRMATCHCODE` U1、`CHECKFLOATPIN`） | ✅ |
| `PB-6` 器件重叠 | 检查 294 个器件，疑似重叠 0 对 | ✅ |
| `PB-7` / `PB-8` 器件数 | 原理图 294 / PCB 295（引脚均 717、网络均 74） | ✅ |
| `PB-9` 网表同源 | 仅 PCB 多 `U6`（已豁免），引脚级差异 0 | ✅ |
| `PB-10` 覆铜 | L1(id1)=GND、In1(id15)=GND、**In2(id16)=5V**、L4(id2)=GND | ✅ |
| `PB-11` LED 矩阵 | 256 颗 × 2 脚；行 8 种 / 列 32 种；(行,列) 组合 256 个、重复 0 组 | ✅ |
| `PB-12` 布线 | 网络 74、未布线 0 | ✅ |
| `PB-13` 生产文件 | Gerber 513,020 B、PCB BOM 6,586 B、原理图 BOM 6,510 B、坐标 127,988 B、两侧网表 985,038 / 741,590 B | ✅ |
| `PB-14` / `PB-15` BOM 合计 | PCB BOM 19 行（分组）合计 295 = PCB 295；原理图 BOM 18 行合计 294 = 原理图 294 | ✅ |
| `PB-16` 关键器件 | 核对 12 个，命中 12 个 | ✅ |
| `PB-17` 编号（原理图侧） | 缺编号 0；库命中 18/18 | ✅ |
| `PB-18` 编号（PCB 侧严格） | `U6` 编号为空 | ❌ **FAIL** |
| `PB-19` 编号（PCB 侧豁免 `U6`） | 缺编号 0；库命中 18/18 | ✅ |
| `PB-20` 贴片库有货 | `otherProperty` 无库存字段；`doc api --search stock` 0 命中 | ⚠️ **UNVERIFIABLE** |
| `PB-21` 重新选型 | 范围 294 个器件、可核对 294 个 | ✅ |

**两条 FAIL 是真实口径差，不是引擎误报**：`U6` 是嘉立创二维码封装 `JLC-QRCODE-5x5`（0 焊盘、无立创编号），
只存在于 PCB 侧，因此既让 DRC 报 `Import Changes / Netlist Error`，也让 PCB 侧编号覆盖不完整。
处理方式是**严格口径如实 FAIL + 豁免口径并存**，豁免写在断言参数里、报告注明需评审方确认。

### 五、踩到并修掉的一个真实误报（必须留痕）

`pcb_pour_net` 首次运行把 `In2` **错解析成底层铜层**（id=2），覆铜断言误报 FAIL。根因：

- `pcb_Layer.getAllLayers()` 返回的是**图层清单**：包含**未使用**的 `Inner3..InnerN`，且对内外层**一律**报 `type: "SIGNAL"`；
- 只有 `pcb_Layer.getStackup()` 带 `kind: copper` / `layerType`（`TOP` / `SIGNAL` / `BOTTOM`）/ `zIndex`。

修复：**以叠层为权威来源**解析 `L1` / `In{n}` / `L4` 别名，图层清单仅作补充；
解析不出、或图层只存在于清单而不在叠层里（未使用），一律 `UNVERIFIABLE`——**不误报 FAIL**。
该行为由 `tests/test_runtime_production.py` 的 `test_alias_resolves_via_stackup_not_palette` /
`test_unused_palette_layer_is_unverifiable` 锁住。

### 六、如实说明边界

- **官方「BOM 导出 295 行」CLI 复现不了**：`getBomFile` 只能导出 19 行**分组** BOM（数量合计 295），已在 `intent.md` 记录。
- **「贴片库有货」无 API 可取证** → `PB-20` 人工确认；是否接受这一处理需评审方确认。
- **严格口径的 2 条 FAIL 是否可豁免需评审方确认**；本工具不替评审方做决定，两条口径都给出。
- **文件层 `.epcb2` 解析器仍未在四层板上验证**：案例 5 是 `runtime_only`，不含工程文件。
- **未对案例 5 做缺陷注入对照实验**：外部工程只归档证据、不含可改写的导出文件，注入器无从下手；
  检出能力由 12 类断言的对抗性测试承担（每类都有必须 FAIL 的反向用例）。

### 七、回归

- 新增 `tests/test_runtime_production.py` **56 项**（含「证据缺失必须 UNVERIFIABLE」「不得读仓库网表」「外部工程归档可无本地工程运行」）。
- 全量测试 **658 项全绿**（602 → 658）。
- 案例 1 = 53 = 38 / 9 / 6、案例 3 = 35 = 32 / 0 / 3、案例 4 = 53 = 49 / 0 / 4，基线未变。
- 案例 5 报告归档：`docs/official-4layer/{result.json,report.md}`（由 `assertboard run --json/--md` 生成，数字不手写）。

### 八、本轮没有解决什么

- 人工核对基线仍未完成（等真人评审员填 14 份盲评表单）。
- 演示视频仍未录制（音色已选 A；脚本 / 字幕 / 语速校验 / 实跑素材就绪）。
- 案例 5 未做多模型交叉验证；案例 1 的交叉验证记录仍不覆盖 `B1-10` / `B1-27`。
- 其余既有缺口未变：铺铜 `POURED.pourFill` 几何未解释、引脚级图页坐标仍缺、案例 3 的 `ATTRMATCHCODE` warning 未消除、
  第三方画板 Agent 产出（4(c)）按用户指示不做、两把 API key 建议赛后轮换。

## 续十七（2026-12-06）：案例 5 与案例 1 补多模型交叉验证（先做第三项，视频留到最后）

### 一、起因：两处覆盖缺口

1. **案例 1 的 v3 记录（14 条）早于运行时取证断言 `B1-10`**——加入 `B1-10`（器件不得重叠，FAIL）后，
   非 PASS 项由 14 条变 15 条，v3 覆盖不到它。
2. **案例 5（官方教程四层板）完全没有交叉验证记录**，而它是外部工程、零人工介入的验收结果，最需要独立复核。

两次运行用**同一提示词**（`crosscheck-prompt/2`，指纹 `b044f22469ca`）与**同一组参数**
（`--scope non-pass --max-tokens 8192 --timeout 240`，沿用 v3 第 3 次的教训）。案例 3 / 4 未变，仍以 v2 为准。

### 二、实测结果

| 案例 | 复核条数 | 一致 | 分歧 | 含矛盾复核条目 | 不完整 | 升级人工复核 | 真实调用 | 退出码 |
|---|---|---|---|---|---|---|---|---|
| `breath-led`（v4） | 15（9 FAIL + 6 UNVERIFIABLE） | 13 | 2 | **1** | 0 | **2** | **60** | 1 |
| `prompt-badge-4layer`（案例 5） | 3（2 FAIL + 1 UNVERIFIABLE） | **3** | 0 | 0 | 0 | **0** | **12** | 0 |

**合计 72 次真实调用，0 失败、0 不完整、0 响应不合法，引擎判定零翻转。**
按复核员（成功/调用 · 总耗时 · total tokens）：案例 1 v4 为 flash 15/15 · 19.1 s · 14,575、
v4-pro 15/15 · 85.9 s · 19,007、astra 15/15 · 133.5 s · 14,316、sol 15/15 · 91.7 s · 14,075（合计 61,973）；
案例 5 为 flash 3/3 · 3.5 s · 2,940、v4-pro 3/3 · 9.1 s · 3,171、astra 3/3 · 28.0 s · 3,215、
sol 3/3 · 27.4 s · 2,842（合计 12,168）。

**案例 1 v4 的两条分歧**：

- `B1-4a`：`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE`，理由仍是「0402 来自供应商属性，不能证明板上实际封装」——
  与 v3 同一异议，**异议成立**（那条断言确实只拿了库属性）。
- `B1-10`：`deepseek/deepseek-flash` 判 **`PASS`**，理由却写「交集 31×55 直接支持断言被违反」→
  **真实自相矛盾**，被 `PASS` 侧关键词「违反」正确标记并升级人工复核；其余 3 个模型判 FAIL（= 引擎）。

**`B1-10` 首次进入交叉验证覆盖，v3 的缺口补上了。** v3 里的 `B1-4b` 分歧与 `B1-26` 的矛盾这次都没有再出现
（两条都 4/4 一致）——同一断言、同一提示词，两次运行结论不同，这正是「分歧只升级、不改判」的理由。

**案例 5 的 3 条 4/4 一致**：`PB-3`（DRC 严格口径）、`PB-18`（PCB 侧严格立创编号口径）四个模型都判 FAIL，
`PB-20`（贴片库有货）四个模型都判 UNVERIFIABLE，与引擎完全相同。
这说明判定与证据自洽；**不说明** DRC 结果本身被独立验证过（模型看不到 `.eprj3`），
也**没有回答**「两条严格口径 FAIL 是否可豁免」——那仍需评审方确认。

### 三、踩到并修掉的第二处检测器误报（必须留痕）

**案例 5 首次运行**：3 条 / 12 次调用 / 0 失败 0 不完整；`PB-3` 与 `PB-20` 各 4/4 一致；
`PB-18` 上四个模型**都判 FAIL（= 引擎）**，但 `deepseek/deepseek-flash` 被标成「理由与结论疑似矛盾」。

**根因是检测器误报，不是模型答错**：它的理由写「**取证数据与违反项一致**」——判 FAIL、理由也支持违反，
而 `FAIL` 侧的关键词「一致」被当成了「与意图一致」。

**修法**（`src/assertboard/crosscheck.py`，不是放宽规则）：

- `FAIL` 侧的「一致 / 符合 / 满足」若前 10 字窗口内出现违反类词
  （违反 / 违规 / 不符 / 不满足 / 不一致 / 冲突 / 失败 / `FAIL` / `fail`），判为「证据与违反结论一致」，**不再标记**；
- **只作用于这三个词**，不扩大到「成立」「无违反」「通过校验」——它们仍照常命中；
- `PASS` 侧关键词与否定窗口**未动**。

**测试**：`tests/test_crosscheck_guard.py` 新增 4 项（真实误报句不标 / 「与意图一致」仍命中 /
「不满足要求却称断言成立」仍命中 / `PASS` 侧不受影响），该文件 **37 → 41 项全绿**。

**修完后的正式重跑**：案例 5 **3 条 4/4 一致、0 分歧、0 疑似矛盾、0 升级**，误标消失；
首次运行的三个文件原样归档在 `prompt-badge-4layer-detector-fp/`，**不删**。

### 四、一致性核对（不产生任何新调用）

写临时脚本按条目级 `suspect_reviewers` 用新检测器重算两份记录：

- **案例 1 v4：零差异** → 记录继续有效，**不重跑**（不重复消耗额度）；
- **案例 5：仅 `PB-18` 上 `deepseek-flash` 的标记消失** → 与正式重跑的结果一致。

即：这次检测器修复**没有改动任何既有正式记录的有效性**。核对脚本是临时的，不入库。

### 五、回归

- `tests/test_crosscheck_guard.py` **41 项全绿**；全量 **662 项全绿**（658 → 662）。
- 案例 1（53 = 38 / 9 / 6）、案例 3（35 = 32 / 0 / 3）、案例 4（53 = 49 / 0 / 4）、案例 5（21 = 18 / 2 / 1）基线均未变。
- 文档已同步：`docs/crosscheck-runs/README.md`（第四节之三 / 第七节 / 第八节第 8、9 项 / 第十节文件清单）、
  `docs/acceptance-table.md`（A12、A17、A18、D4、D18）、`README.md`（完成度表、changelog、交叉验证小节、文件树）。

### 六、本轮没有解决什么

- **`B1-27` 仍未复核**：它在原始工程上是 PASS 项，不在 `--scope non-pass` 范围内（`--ids` 可做，代价与价值待权衡）。
- **PASS 项仍未系统纳入交叉验证**；案例 5 的 18 条 PASS 项同样未复核，而案例 5 是外部工程、
  无法做缺陷注入对照实验——**PASS 项漏检在案例 5 上没有任何实验手段覆盖**，这是它的主要边界。
- `PB-3` / `PB-18` 的严格口径 FAIL 与 `PB-20` 的豁免/人工确认处理是否可接受，**需评审方确认**。
- `B1-10` 上那条自相矛盾的复核已升级人工复核；**引擎判定不翻转**，是否据此调整由设计方决定。
- 其余既有缺口未变：人工核对基线 14 份盲评表单仍需真人填写；演示视频成片未录（用户要求留到最后）；
  铺铜 `POURED.pourFill` 几何未解释；引脚级图页坐标仍缺；案例 3 的 `ATTRMATCHCODE` warning 未消除；
  第三方画板 Agent 产出（4(c)）按用户指示不做；两把 API key 建议赛后轮换。

## 续十八（2026-12-06）：PASS 项抽样交叉验证（`--ids B1-27`）

### 一、为什么做、为什么选这一条

此前**所有**交叉验证记录都只复核非 PASS 项（`--scope non-pass`），PASS 项的「漏检」从未被模型侧看过一眼。
选 `B1-27`（换值/换封装必须重新选型）的理由：它在原始工程上是 **PASS 项**，而它的 PASS 来自运行时器件库查询——
是引擎**逐器件比对**之后才得到的结论，最值得让模型独立看一眼。

`--ids` 的语义（已核对源码）：`select_results` 在 `ids` 非空时**绕过 scope 过滤**、直接按 ID 选，
ID 不存在于本次报告则报错退出；报告的 `scope` 记为 `ids`。所以 PASS 项是可以复核的，之前没做是取舍，不是不能。

### 二、实测（4 次真实调用）

| 项 | 值 |
|---|---|
| 复核条数 | 1（PASS 项） |
| 与引擎一致 | 3（都判 `PASS`） |
| 分歧 | **1** |
| 疑似自相矛盾 / 含矛盾复核条目 | 0 / 0 |
| 不完整 / 全部失败 / 跳过 | 0 / 0 / 0 |
| 升级人工复核 | **1** |
| 引擎判定翻转 | **0**（`engine_verdict` 恒为 `PASS`） |
| 退出码 | 1（有升级项） |
| token / 耗时 | 合计 5,334（flash 1,242 / v4-pro 2,202 / astra 845 / sol 1,045）；2.7 / 18.2 / 5.8 / 17.0 s |

**分歧**：`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE`，理由是「证据只说明 20 个器件均可核对、并列出核对字段；
空违规列表未提供实际比对结果，无法确认各器件的工程值和封装均与对应立创编号的库属性一致」。
另外 3 个模型判 `PASS`（= 引擎），理由都是「20 个器件均经运行时库核对
`Value` / `Supplier Footprint` / `Manufacturer Part`，未发现不一致」。

**没有为了「让它看起来一致」而重跑或换模型**——这条分歧本身就是这次抽样的产出。

### 三、这条分歧指向的是证据粒度，不是引擎判定（我核对了求值器与实际证据）

- **引擎侧确实做了逐器件、逐字段比对**：`eval_lcsc_reselection`（`src/assertboard/evaluators.py`）
  对每个器件取工程属性与 `eda.lib_Device.getByLcscIds` 查回的库属性，归一化后逐字段比较；
  不一致产出一条违反项，`compared_fields == 0` 的器件进 `unverifiable_notes`。
  所以 `PASS` 的含义是「20 个器件都至少比中一个字段、且零差异」，**不是「没查」**。
  该能力另有注入实验支撑：D01 / D02 上 `B1-27` 各多出一条预期命中。
- **但写进报告、因而给到模型的证据只有一行摘要**：
  `运行时库核对：范围 20 个器件，可核对 20 个，字段 ['Value', 'Supplier Footprint', 'Manufacturer Part']；来源 archived（CLI 4.1.126）`，
  外加空的 `violations`。**逐器件的比对结果不在证据里。**
- 因此 `gpt-6.2-sol` 的异议**成立**：站在模型的角度，它无法从证据复核「零差异」，只能相信引擎摘要或判不可判定。
  这正是「模型复核不替代取证」在 **PASS 项**上的具体表现：非 PASS 项的证据里至少有违反项明细可看，
  PASS 项的证据里只有「没查出问题」这一句。

### 四、结论与刻意没做的

- **PASS 项交叉验证的瓶颈是证据粒度，不只是成本。** 3/4 一致只说明「在相信引擎摘要的前提下，模型与引擎结论相同」，
  **一致不等于这条 PASS 被独立验证过**。
- **刻意没做**：把可比对的中间事实（每器件比中的字段数、差异计数）写进证据。
  这会**改变证据文本**、进而影响既有记录与测试，属于**口径变更**；而且「证据写多细」是
  报告可读性 vs 可复核性的设计取舍，应由设计方拍板，不该由一次抽样结果倒推。留作待决策项。
- **仍只抽了 1 条**：案例 1 其余 37 条 PASS 项、案例 5 的 18 条 PASS 项未复核。

### 五、回归与归档

- 引擎与检测器**未改动**（本轮只新增一条运行记录与文档），全量测试仍 **662 项全绿**；
  案例 1（53 = 38 / 9 / 6）、案例 3（35 = 32 / 0 / 3）、案例 4（53 = 49 / 0 / 4）、案例 5（21 = 18 / 2 / 1）基线未变。
- 归档：`docs/crosscheck-runs/pass-sample/breath-led-b1-27.{json,md,record.json}`（与 `--scope non-pass` 的记录分开存放）。
- 文档同步：`docs/crosscheck-runs/README.md`（第二 / 三节、第四节之四、第六 / 七 / 八 / 十节）、
  `docs/acceptance-table.md`（A17、D4 覆盖表与 PASS 抽样段）、`README.md`（完成度表、changelog、交叉验证小节、文件树）。
- 正式记录累计 **212 次真实调用**（80 + 56 + 60 + 12 + 4），零失败、零不完整，引擎判定零翻转。

### 六、本轮没有解决什么

- PASS 项仍只抽 1 条，未系统覆盖；证据粒度是否加细**待设计方决策**。
- `B1-27` 上那条 `UNVERIFIABLE` 分歧已升级人工复核，**引擎判定不翻转**；
  是否需要把「PASS 项证据加细」纳入下一轮由设计方决定。
- 其余既有缺口未变：人工核对基线 14 份盲评表单待真人填写；演示视频成片未录（留到最后）；
  铺铜 `POURED.pourFill` 几何未解释；引脚级图页坐标仍缺；案例 3 的 `ATTRMATCHCODE` warning 未消除；
  第三方画板 Agent 产出（4(c)）按用户指示不做；两把 API key 建议赛后轮换。

## 续十九（2026-12-06）：PASS 项证据加细（三轮）+ 扩大 PASS 项抽样（设计方批准「先做 A，B」）

### 一、起因与批准口径

续十八的 `B1-27` 抽样留下一个待决策项：PASS 项给模型的证据只有一行摘要，模型无法独立复核「零差异」。
设计方回复「先做 A，B」——**A** = 按「加细可复核的中间事实、**不含属性原值**」落地并补测试、重跑受影响记录；
**B** = 扩大 PASS 项抽样。演示视频（音色 A）按要求留到最后。

### 二、A：三轮加细，每一轮都由一次**成立的**模型异议推动

`lcsc_reselection`（`src/assertboard/evaluators.py`）与 `runtime_lcsc_reselection`（`evaluators_production.py`）
是同形求值器，共用新助手 `_reselection_evidence_text`。`B1-27` 因此重跑三次（各 4 次调用），
**三次全部归档、一次都没覆盖**：

| 轮次 | 证据新增 | `B1-27` 结果 |
|---|---|---|
| v1（续十八） | 仅摘要 | 3 一致 / 1 分歧（`sol` 判 `UNVERIFIABLE`：空违规列表未提供实际比对结果） |
| v2 | 比对字段合计 / 差异项数 / 每器件比中字段数区间 / 逐器件计数 | 0 一致 / 1 分歧：`astra` + `sol` 指出「6 个器件只比中 2 个字段，未说明是哪两个」 |
| v3 | 按字段覆盖 + 逐器件未比中的字段名 | 0 一致 / 1 分歧：3 个模型指出「`Value` 只覆盖 14/20」 |
| v4 | 区分「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」 | **1 一致 / 0 分歧 / 0 升级 / 退出码 0** |

**v3 → v4 的核实是本轮最重要的发现**：那 6 个器件是 `D1`（LED0603-R）、`J1`（TYPE-C-31-M-12）、
`J2`（XH2.54-2P）、`U1`（LMC555CMX/NOPB）、`U2`（TP4056）等——查 `cases/breath-led/runtime/evidence.json`
的库属性确认：**库侧与工程侧都没有 `Value` 属性**。连接器、IC、LED 本来就没有「值」。
所以 v3 写「未比中 `Value`」**本身不准确**：它读起来像「有 6 个器件漏核对」，而事实是「无从比对」。
v4 把两种情况分开写后，四个模型的理由都明确引用了这一区分——**一致可追溯到证据，不是模型凑数**。

**这不是「调到模型同意为止」**：v3 的一致率是 0/4、v4 是 4/4，差别只来自一处**事实性修正**，
而修正依据是直接核查库属性，不是模型反馈。若模型在 v4 仍判 `UNVERIFIABLE`，同样会如实归档。

### 三、顺带修掉检测器第三处误报

v2 重跑里 `deepseek-v4-pro` 判 `PASS`、理由「…合计 54 项比对差异为 0，**未发现**立创编号与实际值、封装**不一致**」，
被 `PASS` 侧关键词「不一致」误标：`未发现` 离关键词 13 字，超出 6 字否定窗口。

修法：新增 `_is_negated_by_verb`——只认否定动词短语（未发现 / 未见 / 未检出 / 未检测到 / 未观察到 / 未出现 /
未报告 / 没有发现 / 并未发现 / 没有出现 / 不存在 / 并无），窗口 30 字，且**中间不得跨分句边界**
（「未发现封装不一致，但阻值违反意图」里的「违反」仍须命中）。**不是放宽规则**：无否定动词时真实矛盾照样命中。
新增 5 项测试（`tests/test_crosscheck_guard.py` 41 → 46）。用新检测器重算 v3 记录：仅 `v4-pro` 那一条标记消失。

### 四、B：扩大 PASS 项抽样（5 条 / 20 次调用）

| 案例 | ID | 结果 |
|---|---|---|
| 1 | `B1-15c`（BOM↔网表封装一致） | **分歧**：`deepseek-flash` / `deepseek-v4-pro` 判 `UNVERIFIABLE`——证据只有「比对 18 个器件封装一致」一句，无两侧取值与逐器件明细；升级人工复核 1 条，引擎判定不翻转 |
| 5 | `PB-9` / `PB-11` / `PB-14` / `PB-21` | **4/4 一致、零升级**；`PB-21` 的理由明确引用 v4 证据（`Value` 27/294，其余 267 个两侧均无该属性） |

**B 最重要的产出**：`B1-15c` 复现了与 `B1-27` 第一次**完全同型**的问题，说明「PASS 项证据粒度不足」
是**系统性问题**而非个案。`bom_footprint_match` 的证据加细属新口径变更，**本轮不做**。
**得到分歧后没有再重跑**——分歧本身就是产出。

### 五、判定口径未变（必须写明）

器件只要有 ≥1 个字段可比且零差异即 `PASS`。v4 只是把覆盖面如实写进证据，**没有**把「两侧均无该属性」改成 `UNVERIFIABLE`。
若改为「值与封装都必须比中」，`B1-27`（6 个器件无 `Value`）与 `PB-21`（267 个器件无 `Value`）都会变成 `UNVERIFIABLE`，
两条基线都要重跑。两种口径都站得住（这些器件**确实**没有「值」这个属性），**需设计方拍板**。

### 六、回归与归档

- 全量 **679 项全绿**（662 → 679）：检测器 +5、证据加细 +12。
- 案例 5 归档已重生成（`docs/official-4layer/{result.json,report.md}`，仅 `PB-21` 证据变化，基线仍 21 = 18 / 2 / 1）。
- 案例 1（53 = 38 / 9 / 6）、案例 3（35 = 32 / 0 / 3）、案例 4（53 = 49 / 0 / 4）基线未变。
- 归档：`pass-sample/breath-led-b1-27-evidence-v1/`（续十八那次）、`…-evidence-v2-counts/`、`…-evidence-v3-coverage/`、
  现行 `pass-sample/breath-led-b1-27.*`、`pass-sample/breath-led-b1-15c.*`、
  `pass-sample/prompt-badge-4layer-pass-sample.*`。
- `docs/runtime-evidence/breath-led.{json,md}` 是历史能力验证实验（需真实编辑器），**未重跑**，已加注说明其证据文本为加细前格式。
- 本轮真实调用 **32 次**（`B1-27` 三次重跑 12 + `B1-15c` 4 + 案例 5 四条 16），合计 48,446 tokens，
  全部 `ok=true`、0 不完整、0 失败、**引擎判定零翻转**；正式记录累计 **212 → 244** 次。

### 七、本轮没有解决什么

- `bom_footprint_match` 的 PASS 证据未加细（待决策）；「两侧均无该属性是否应判 `UNVERIFIABLE`」未决（待决策）。
- PASS 项仍只抽 6 条（案例 1 两条、案例 5 四条），未系统覆盖。
- 其余既有缺口未变：人工核对基线 14 份盲评表单待真人填写；演示视频成片未录（留到最后）；
  铺铜 `POURED.pourFill` 几何未解释；引脚级图页坐标仍缺；案例 3 的 `ATTRMATCHCODE` warning 未消除；
  第三方画板 Agent 产出（4(c)）按设计方指示不做；两把 API key 建议赛后轮换。

## 续二十（2026-12-06）：`bom_footprint_match` 证据加细 + `B1-15c` 重跑（设计方批准「要加细」）

### 一、承接上一轮

续十九的 B 抽样里，案例 1 的 `B1-15c` 得到 **1 条分歧**：两个 deepseek 模型判 `UNVERIFIABLE`，
理由是证据只有「比对 18 个器件封装一致」一句，既没有 BOM 与网表两侧的封装实际取值，也没有逐器件明细。
它与 `B1-27` 第一次**完全同型**，因此上一轮把它记为「PASS 项证据粒度不足是系统性问题」，
并把 `bom_footprint_match` 的加细列为待决策项。**本轮设计方明确回复「要加细」**。

### 二、这一类的加细口径与 `lcsc_reselection` 有意不同

`lcsc_reselection` 加细时明确「**不含属性原值**」——那里的两侧属性值不是被比对的事实。
而 `bom_footprint_match` 的两侧封装取值**本身就是被比对的事实**：不写出来，复核者无从判断「一致」是否成立。
因此这一类逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」。

同时**必须写明比对口径**：只比尺寸码与 IC 封装族+引脚数，**不直接比完整字符串**。
否则复核者看到 `D1` 网表 `LED0603` vs BOM `LED0603-R-RD` 会误判为不一致——两侧完整封装名不同属正常。

### 三、实现

`src/assertboard/evaluators.py`：

- 新增模块级 `_FOOTPRINT_DETAIL_LIMIT = 30`。
- 新增 `_bom_footprint_evidence_text(...)`，`PASS` 与 `FAIL` 两条路径共用。
- `eval_bom_footprint_match` 新增 `scope_count` / `bom_missing` / `detail_lines` 采集。
- **原摘要句逐字保留**为 `head`（`比对 N 个器件封装一致` / `比对 N 个器件，M 个封装不一致`），
  既有引用（`cases/breath-led/intent.md`、`assertions-amendments.md`、`docs/baselines/manual-pack/intent.md`）因此仍准确。
- `UNVERIFIABLE` 分支的 note **未改**（本来就已含两侧取值）。

证据结构：摘要 → `范围 N 个器件，可比对 M 个，一致 K 个，差异 D 项，无法比较 U 个`
→（有则）`BOM 缺位号 X 个（属 bom_netlist_match 职责，此处不判定）：…` → `比对口径：…`
→ `逐器件明细：R1 网表'0603'/BOM'R0603'→尺寸码 0603 一致；…`
（>30 器件只给聚合；范围内无器件写「（无器件进入比对）」）。

### 四、重跑结果（4 次真实调用）

加细前记录**先归档**到 `pass-sample/breath-led-b1-15c-evidence-v1/`（未覆盖），再重跑：

| 项 | 加细前 | 加细后（现行） |
|---|---|---|
| 一致 / 分歧 / 升级 | 0 / **1** / 1 | **1 / 0 / 0** |
| 退出码 | 1 | 0 |
| 两个 deepseek 模型 | `UNVERIFIABLE`（无两侧取值、无逐器件明细） | `PASS`，理由引用逐器件明细与比对口径 |

四个模型置信度均为 high；`astra` / `sol` 还明确指出 `J1` / `J2` 不在本断言的比对范围内
（与 `params.designators` 限定的 18 个器件一致）。合计 6,756 tokens，0 失败 / 0 不完整，**引擎判定零翻转**；
正式记录累计 **244 → 248** 次。

### 五、核对过、确认不需要重生成的东西

- 三个案例基线判定零翻转：案例 1 53 = 38 / 9 / 6、案例 3 35 = 32 / 0 / 3、案例 4 53 = 49 / 0 / 4
  （`B1-15c` / `C1-8c` / `D1-9c` 仍为 `PASS`，仅证据文本变长）。
- `docs/defect-injection*/result.json` 只记录 `fail_ids` / `detected` 等，**不含证据文本**，不受加细影响。
- `docs/runtime-evidence/breath-led.{json,md}` 本就不含该断言，仍是历史快照、未重跑。

### 六、测试

新增 7 项测试（`tests/test_bom_footprint.py` 18 → 25），覆盖：逐器件明细含两侧取值与 token、比对口径句、
计数句、`BOM 缺位号` 计数、>30 器件明细省略、`FAIL` 证据含「不一致」明细、范围 0 器件时的「（无器件进入比对）」。

### 七、顺带暴露的既有行为（判定口径，未改）

`params.designators` 指向网表里不存在的位号时，`compared = 0` 却判 **PASS**（真空通过）。
加细后证据会如实写「范围 0 个器件 … 逐器件明细：（无器件进入比对）」，**判定未改**
（行为由 `tests/test_bom_footprint.py::test_unknown_designator_is_ignored` 锁定）。
改为 `UNVERIFIABLE` 属判定口径变更：现行三个案例的 `designators` 全部命中网表、**不影响任何现行基线**，
但能让「位号写错」这类用户错误不再静默通过——**未做、待设计方拍板**。

### 八、本轮没有解决什么

- 「两侧均无该属性是否应判 `UNVERIFIABLE`」仍未决（`B1-27` 6 个器件 / `PB-21` 267 个器件无 `Value`）。
- PASS 项仍只抽 6 条（案例 1 两条、案例 5 四条），未系统覆盖。
- 其余既有缺口未变：人工核对基线 14 份盲评表单待真人填写；演示视频成片未录（留到最后）；
  铺铜 `POURED.pourFill` 几何未解释；引脚级图页坐标仍缺；案例 3 的 `ATTRMATCHCODE` warning 未消除；
  第三方画板 Agent 产出（4(c)）按设计方指示不做；两把 API key 建议赛后轮换。

---

## 2026-12-09 连续开发记录：120 类全覆盖断言、Agent/Skill/HTML 深度升级、跨板型多厂商实测与嘉立创 EDA `4.1.128` 全链路复验

### 一、断言引擎扩展至 120 类与几何建模升级
- 通过模块化 `src/assertboard/evaluators_extended.py` 与 `src/assertboard/evaluators.py` 将注册断言类型从早期 47 类逐步扩展至 **120 类**，完整覆盖双/四/六/八层高速 SI/PI、PCB DFM/高压安规/SMT 良率/结构限高、电路拓扑、接口/总线/调试防呆、功率/模拟/电源/复位安全与运行时取证六大域；`KIND_SPECS == PARAM_TYPES == available_kinds() == 120` 由导入期自检与单元测试强制锁定。
- `src/assertboard/evidence/connectivity.py` 升级支持合法 `TPcbArc`（`DOT` / `CENT`）圆弧走线与 `POURED.pourFill` 实心铜皮孤岛连通建模（`pcb_net_routed` 可选 `include_filled_pours: true`，默认保持保守降级不引入误报）。
- 落地六层高速盲埋孔案例 `cases/six-layer-hs`（24/24 PASS，8/8 注入检出）与八层高速弧线蛇形/3W/过孔阵列/禁布区案例 `cases/eight-layer-hs`（25/25 PASS，10/10 注入检出）；全仓 6 组缺陷注入累计 **64/64（100%）检出、0 误报**。

### 二、Agent、模块化 Skill、MCP 与交互式 HTML 报告升级
- **Agent 升级**：新增零成本 120 类意图驱动 `kind` 路由（`recommend_kinds_for_intent`）、B1–B10 静态盲区覆盖自审（`audit_assertion_coverage`）及严格屏蔽 `PASS`/`FAIL`/`UNVERIFIABLE` 的零定义 `ERROR` dry-run 校验闭环（`_dry_run_definition_errors`）。
- **模块化 Skill 包**：升级 `skill/assertboard/` 为渐进式结构，新增 `references/assertion-catalog-120.md`（120 类全目录速查）、`references/workflows.md`、`references/intent-templates.md` 及零依赖脚本 `scripts/preflight.py` 与只读副本回归预览脚本 `scripts/repair_preview.py`。
- **8 工具只读 MCP**：`mcp/assertboard_mcp.py` 扩展至 8 个严格只读工具（`propose_repairs` 新增可选 `include_regression=true` 临时副本回归预览，`audit_assertions` 接入完整 B1–B10 工程摘要审计）。
- **零依赖单文件交互式 HTML 报告**：`src/assertboard/html_report.py` 升级支持**按实际物理铜层逐层独立开关**（Top / Inner1..Inner6 / Bottom / 焊盘 / 过孔 / 禁布区 / 位号 / 缺陷钉 + 全选/重置）、**网表搜索与双向联动高亮**及 **`@media print` 打印/导出 PDF 浅色排版**；同步生成 `docs/demo-reports/{breath-led,six-layer-hs,eight-layer-hs}.html`。
- **GitHub Actions CI**：新增 `.github/workflows/ci.yml`（Python 3.10 & 3.12 矩阵），每次推送自动执行全量离线回归、120 类防漂移校验与密钥防泄漏门禁。

### 三、5 家厂商跨板型真实调用与并发盲审
- **双层 `breath-led` 防盲区 v2**：5 家厂商 6 款模型（`gemini-4-neon`、`minimax-m4`、`kimi-k3`、`gpt-6.2-sol`、`deepseek-chat`、`deepseek-reasoner`）**全线 13/13（100%）检出且全部捕获 `U2 缺 RB`**。
- **5 厂商并行真盲审**：`crosscheck --blind --workers` 在 42 秒内完成 25/25 真实调用（提速 8.0×），零失败、零不完整、零引擎翻转。
- **6 层 + 8 层高速板 4 厂商跨板型实测**：8 次真实生成全部 **0 参数定义 ERROR**；三板型（31 种注入缺陷）累计检出：`gemini-4-neon` **31/31（100%）**、`kimi-k3` **31/31（100%）**、`minimax-m4` **30/31（96.8%）**、`deepseek-chat` **30/31（96.8%）**。

### 四、本机升级嘉立创 EDA Pro `4.1.128.eafc08c8` 全链路复验
- 升级 `src/assertboard/doctor.py` 正确解析 `lceda-pro doctor` 的 `value.bridgeVersion` 字段，实测输出 `v4.1.128.eafc08c8 | doctor=OK | READY`。
- 在 **`4.1.128`** 上完成 `tests/test_format_crosscheck.py` **28/28 全绿**，现场刷新 `cases/six-layer-hs`（24/24 PASS）与 `cases/eight-layer-hs`（25/25 PASS）运行时证据与 8 步原始 JSON，并复验 `cases/upstream-rc-filter/project` 无人值守 `handoff`（`gate=rejected` + 自动产出 `report.html` 与 `repair-proposals.json`）。
- 全仓最终回归：**874 项离线单测 + 28 项 `lceda-pro 4.1.128` 格式交叉验证 = 902/902 全绿**，全仓密钥扫描 `ZERO_SECRET_KEYS_FOUND`。

---

## 2026-12-16 连续开发记录：断言规格可发现性（`kinds --json / --describe` + MCP `describe`）与测试补盲

### 一、基线核对
- GitHub `hyr106/assertboard` `main` = `8a93970`（2026-12-10）；主工作副本快进到该提交后仅 2 个既有未跟踪项；另一本地副本（ChatGPT 目录，`dc96634`）的 15 个被改工程文件经比对只是换行差异（CRLF/LF），无独有而未推送的代码；`lingxi` 工作区与远端 501 个文件逐字节一致。
- 基线复跑：全量测试 926 项通过（本机 `lceda-pro` 在 PATH，无跳过）、`python tools/check_submission.py` 30/30、`assertboard doctor` READY；对 120 类断言做了畸形参数健壮性探测（11 组非法 params × 120 类 = 1320 次 `evaluate`，0 崩溃）。

### 二、本轮改动
- **规格可发现性**：`src/assertboard/llm/prompt.py` 新增 `describe_kind(kind)`（摘要 / 参数说明 / 参数类型 / 示例）；`assertboard kinds` 新增 `--json`（120 类全量规格）与 `--describe KIND`（单类规格，未知类型退出码 2）；MCP `list_assertion_kinds` 新增可选 `describe` 参数（工具总数仍为 8）。
- **提示词与规格漂移修复**：系统提示词中「可用断言类型（共 90 类…）」改为 `len(KIND_SPECS)` 动态计数；`pcb_net_routed` 的 `PARAM_TYPES` 有 `include_filled_pours` 而 `KIND_SPECS.params` 漏写说明，已补全（现 120 类「参数类型键 ⊆ 参数说明键」全部成立，新增守护测试）。
- **测试补盲**：新增 `tests/test_kinds_spec_cli.py`（18 项）：`kinds --json / --describe` 行为、120 类规格表一致性守护，以及 `pin_floating`、`cpl_netlist_match`、`i2c_address_unique` 三类此前没有直接单测的断言（正向 / 负向 / 缺少证据 / 参数非法）；`tests/test_mcp.py` 新增 2 项 `describe` 测试。
- **文档同步**：README（测试数 686 → 946；正文残留的「923 项通过 / 3 项跳过」改为 946 项全绿）、`docs/submission-intro.md`、`docs/project-brief.md`、`docs/goal-alignment.md`（28/28、27/27 → 30/30）、`docs/contest-compliance.md`（复核日期 2026-12-16）、`skill/assertboard/SKILL.md`（新增 `kinds --describe / --json` 与 MCP `describe` 说明）。

### 三、验证
| 项 | 结果 |
|---|---|
| 全量单测 | **946 项全绿**（926 → 946，新增 20 项；本机 `lceda-pro` 在 PATH，无跳过） |
| 9 个案例判定 | 0 处变化（53/35/53/24/25/21/15/8/1 条与改动前一致） |
| `python tools/check_submission.py` | 30/30 |
| `python -m assertboard doctor` | READY |

### 四、本轮未改（判定口径维持原状，待设计方拍板）
- `bom_footprint_match` 的 `designators` 全部不存在时 `compared=0` 仍判 PASS（真空通过）；
- 「两侧均无某属性是否应判 UNVERIFIABLE」；
- 人工核对基线（14 份盲评表单仍待真人填写）与最终版演示视频（仍待真人录制）。

---

## 2026-12-16（续）连续开发记录：两条「待决策」判定口径按设计方拍板修正

设计方指出上一节遗留的两条判定口径，要求「先看电脑上有没有修，没有就把错误改回来」。

### 一、核查结果
- 工作副本（`D:\Workbudyy1\...\assertboard`，`5851c7b`）、GitHub `main`（仍为 `5851c7b`，无新分支/PR）、另两份本地副本（`ChatGPT\嘉立创热身赛\assertboard` = `dc96634`，仅 15 个工程文件换行差异；`lingxi` 副本 = `8a93970` 内容）均无这两条修正。
- **规则 ①「`bom_footprint_match` 位号全部不存在时 `compared=0` 仍判 PASS（真空通过）」：已修**。提交 `5b97567`（2026-12-07「用工程证据改进断言生成并修正验收判定」）已在 `eval_bom_footprint_match` 中加入 `if absent or not compared: return _unverifiable(a, ev)`，并有 4 项测试锁住（`test_unknown_designator_requires_confirmation` / `test_partly_unknown_scope_requires_confirmation` / `test_empty_scope_is_visible_in_evidence` / `test_allow_uncomparable_requires_some_comparison`）。只是 README、验收表、交叉验证文档里的文字还写着「未改 / 待决策」，属文档滞后——本轮只补文档。
- **规则 ②「两侧均无某属性是否改判 `UNVERIFIABLE`」：未修**。`eval_lcsc_reselection` 与 `eval_runtime_lcsc_reselection` 都把「两侧均无该属性」记作 `field_not_applicable`（证据写「不适用」）放行，只要器件 ≥1 个字段比中且零差异即 PASS。

### 二、本轮改动（规则 ② 按「声明字段必须在两侧都比中一致」改判）
- `src/assertboard/evaluators.py`：新增 `_uncompared_field_message(missing_per_device)`，在 `note` 里列出「N 个器件有字段未能比对（两侧均无 n 项 / 仅单侧有 n 项）」及具体器件与字段（最多列 8 个，其余给总数），并说明可用 `params.fields` 收窄；`_reselection_evidence_text` 中「两侧均无该属性（不适用）」改为「（无法比对）」；`eval_lcsc_reselection` 在「有确定差异 → FAIL」优先之后，只要有未比中字段即 `UNVERIFIABLE`。
- `src/assertboard/evaluators_production.py`：`eval_runtime_lcsc_reselection` 同步同一口径（复用 `_uncompared_field_message`）。
- `src/assertboard/llm/prompt.py`：两类断言的 `params.fields` 说明补上「声明字段必须两侧都比中一致，否则无确定差异时判 UNVERIFIABLE」。
- 边界：有确定差异时仍优先 `FAIL`；没有新增 `allow_*` 放行开关，需要放行时用 `params.fields` 显式收窄到可比对字段。
- 测试：`tests/test_runtime.py` 改写 5 个旧口径测试并新增「仅单侧有 → UNVERIFIABLE」；`tests/test_runtime_production.py` 新增 3 项（两侧均无 → UNVERIFIABLE + `params.fields` 排除后 PASS、仅单侧有 → UNVERIFIABLE、有确定差异仍 FAIL）；`tests/test_crosscheck.py`、`tests/test_mcp.py` 的固定计数同步。

### 三、改判后的基线（实测）
| 案例 | 改判前 | 改判后 | 变化项 |
|---|---|---|---|
| 案例 1 `breath-led` | 53 = 38 PASS / 9 FAIL / 6 UNVERIFIABLE | **53 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE**，退出码 1 | `B1-27` PASS → UNVERIFIABLE（D1/J1/J2/U1/U2/U3 共 6 个器件两侧均无 `Value`；比对字段合计 54、差异 0） |
| 案例 5 `prompt-badge-4layer` | 21 = 18 PASS / 2 FAIL / 1 UNVERIFIABLE | **21 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE**，退出码 1 | `PB-21` PASS → UNVERIFIABLE（`Value` 仅比中 27/294，267 个器件两侧均无 `Value`） |
| 其余 7 个案例 | — | 判定 0 处变化 | — |
| 缺陷注入 / 修复回归 | 以「新 FAIL 相对基线 FAIL 集合」计 | 不变（PASS → UNVERIFIABLE 不影响命中与误报统计） | — |

### 四、验证与同步
- 全量单测 **949 项全绿**（946 → 949）；`assertboard run` 重跑案例 1、案例 5；`docs/official-4layer/{result.json,report.md}` 与 `docs/demo-reports/breath-led.html` 重生成；`docs/demo-video/materials/shot02-*`、`shot04-*` 用 `tools/prepare_demo_materials.py` 实跑刷新，脚本与工具里的案例计数同步为 37/9/7 与 17/2/2。
- 文档同步：README（新增 2026-12-16 条目、案例表与实测结果、测试数 949）、`docs/acceptance-table.md`（A24 / A25 / 当前状态 / B1-27 与 PB-21 行 / D18 实测基线 / D18 与交叉验证小节补记）、`docs/goal-alignment.md`（案例 1 基线、官方四层板结论、如实结论表加 `PB-21` 行）、`docs/crosscheck-runs/README.md`（第八节第 12 项由「待决策」改为「2026-12-16 拍板改判」并保留历史记录说明）。
- **未改历史归档**：`docs/crosscheck-runs/` 下既有交叉验证记录（复核的是当时的 PASS 判定与证据）原样保留，作为历史记录；2026-12-06 及更早的实践日志条目不改。



