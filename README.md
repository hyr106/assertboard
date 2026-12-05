# AssertBoard — 断言式板级验收 Agent

`#嘉立创EDA AI生态热身赛`
`#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

> 赛事页与灵感库页对「统一参赛话题」给出了两种写法，为确保完整保留，两者均已标注。
>
> 嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目 · AI Agent 赛道
> 立项日期：2026-12-04 · 仓库于赛事期间新建 · 开发记录连续留痕

## 一、当前完成度（据实说明）

**阶段：立项完成 + 技术底座已验证 + 断言引擎已实现 + 案例 1 可运行。**

| 赛事要求项 | 状态 | 说明 |
|---|---|---|
| GitHub 公开仓库 | ✅ | 本仓库，赛事期间新建 |
| 中文 README | ✅ | 本文件 |
| 目标验收表 | ✅ | [`docs/acceptance-table.md`](docs/acceptance-table.md) |
| 真实、连续开发记录 | ✅ | 从 2026-12-04 立项起逐次提交，不临近截止才上传 |
| 实质接入嘉立创 EDA CLI / `.eprj3` | ✅ | 案例 1 全流程由 `lceda-pro` CLI 自动化产出 |
| ≥3 个可运行测试案例 | 🔨 1/4 | **案例 1 已可运行**（见第三节）；案例 2/3/4 待开发 |
| 统一参赛话题 | ✅ | 本文件顶部 |
| AI Agent 赛道接入模型 | ❌ 未实现 | 判定引擎已实现；断言生成待接入模型 |
| 模型运行记录（厂商/版本/样例/命令） | ❌ 未实现 | 依赖上项 |
| 项目演示视频 | ❌ 未开始 | 作品提交前完成 |

本仓库不包含任何虚构功能或预设结果。所有已声明的能力均有实测记录支撑，见 `docs/practice-log.md`。

## 二、项目定位

面向「AI 参与绘制原理图与 PCB 之后、投板之前」这一环节，做**独立验收层**：

- 不生成设计，只审计设计结果
- 不采信生成过程的自述，只采信工程文件里的真实数据
- 定位为画板类 Agent 的下游关卡，二者串联使用，不竞争

### 痛点依据

嘉立创官方教程明确指出当前 AI 画板的核心风险：AI 生成的原理图需人工逐项核对网表，且每次生成的网表与 BOM 都不一致。DRC/ERC 只能查规则违反，查不出「与设计意图不符」——该接的没接、上下拉缺失、封装与 BOM 不匹配、替代料选错。漏检直接转化为打板返工。

### 与 DFM 类选题的边界

DFM 管**工艺可制造性**，本项目管**电气意图符合性**。两者重叠但不同。

### 与官方灵感库相近方向的边界（自选题，防雷同）

本项目为自选题。官方灵感库中有三个方向与本项目存在表面重叠，此处明确划界：

| 官方方向 | 关注点 | 本项目差异 |
|---|---|---|
| AI 辅助 DFM 检查 | 制板、钢网、贴装的**工艺风险** | 本项目不查工艺，只查**电气意图符合性**；且 DFM API 在个人版不可用，已从承诺中剔除 |
| 跨手册深度语义与电气安全裕量审查 | 电源树时序、跨电压域直连、SOA、热降额等**安全裕量** | 本项目不做手册级安全裕量推理，聚焦**设计意图与工程数据的一致性**（该接的接了、值与封装对不对） |
| 制造几何反向提取与生产包全等价核验 | 从 Gerber 反向重建网表，核验**生产包等价性** | 本项目从工程侧（网表、器件属性、DRC）取证，不做 Gerber 几何反向重建 |

核心区分点：本项目的判定基准是**用户给出的设计意图**（自然语言需求、数据手册要点、评审 checklist），而非工艺规则或安全规范。断言由意图生成，不是固定规则库。

## 三、安装与运行

### 环境要求

**运行断言引擎（验收案例）只需 Python 3.9+，零第三方依赖。**

| 项 | 要求 | 必需性 |
|---|---|---|
| Python | ≥ 3.9（仅用标准库） | **必需** |
| 嘉立创EDA专业版 | `lceda-pro` ≥ 4.1.118 | 仅重新生成工程时需要 |
| Node.js | ≥ 18 | 仅用 CLI 画板时需要 |

> 断言引擎直接解析已导出的工程文件（网表 JSON、BOM/坐标 xlsx、Gerber zip），**不需要启动 EDA 客户端**。这保证了评审复现的确定性——不依赖客户端版本、登录状态或桥接服务。
>
> 若要重新生成工程或扩展案例，才需要 EDA 客户端。版本是硬门槛：`waitForPersistReady`（4.1.106 引入）与 `waitForAllDocsConsistent`（4.1.118 引入）必须成对使用，缺一个就会读到旧数据。

### 安装步骤

```bash
# 1. 克隆本仓库
git clone https://github.com/hyr106/assertboard.git
cd assertboard

# 2. 无需安装任何依赖。验证环境：
python --version          # 期望 >= 3.9

# 3. 列出可用的断言类型（验证安装成功）
PYTHONPATH=src python -m assertboard kinds
```

Windows PowerShell 下把 `PYTHONPATH=src python` 换成 `$env:PYTHONPATH="src"; python`。

### 运行命令

```bash
# 对案例 1 执行验收
PYTHONPATH=src python -m assertboard run cases/breath-led

# 同时输出机器可核验的 JSON 与人可读的 Markdown 报告
PYTHONPATH=src python -m assertboard run cases/breath-led \
    --json report.json --md report.md

# 静默模式（仅写文件，不打印摘要）
PYTHONPATH=src python -m assertboard run cases/breath-led --quiet --json report.json
```

**退出码**：`0` = 无违反项；`1` = 存在违反项或求值错误；`2` = 执行失败（路径不存在等）。可用于 CI 门禁。

### 案例 1 预期结果

运行 `PYTHONPATH=src python -m assertboard run cases/breath-led` 应输出：

```
案例: breath-led
断言总数        29
通过 PASS       22
违反 FAIL       3
需人工确认      4

=== 违反项 ===
[FAIL] B1-3  R5（LED 限流）设计意图为 220Ω
       R5 | 期望 '220Ω' / 实际 '100Ω' | 立创编号 C22775 / 型号 0603WAF1000T5E

[FAIL] B1-4a  R6（CC1 下拉）设计意图为 0603 封装
       R6 | 期望 '0603' / 实际 '0402' | 立创编号 C25905 / 型号 0402WGF5101TCE

[FAIL] B1-4b  R7（CC2 下拉）设计意图为 0603 封装
       R7 | 期望 '0603' / 实际 '0402' | 立创编号 C25905 / 型号 0402WGF5101TCE

=== 需人工确认 ===
[UNVERIFIABLE] B2-1  LMC555 能正常起振
[UNVERIFIABLE] B2-2  呼吸效果平滑（真 PWM 而非闪烁）
[UNVERIFIABLE] B2-3  振荡频率 1.4Hz / 138Hz 是否符合意图
[UNVERIFIABLE] B2-5  DFM 工艺问题
```

退出码为 `1`（存在违反项）。

**这 3 条违反项是本项目的核心实证**：R5 阻值与 R6/R7 封装与设计意图不符，但 ERC 0 error、DRC 0 项错误、网表连通性正常——**现有工具链查不出，只有意图断言能查出**。

### 各案例预期结果

| 案例 | 状态 | 预期结果 |
|---|---|---|
| 案例 1 `breath-led` | ✅ **可运行** | 29 断言：22 PASS / 3 FAIL / 4 UNVERIFIABLE，退出码 1 |
| 案例 2 `breath-led-defects` | ⬜ 待开发 | 注入 7 种缺陷，量化检出率与误报率 |
| 案例 3 `i2c-pullup-min` | ⬜ 待开发 | 独立最小工程，验证跨工程通用性 |
| 案例 4 第三方画板 Agent 产出 | ⬜ 待开发 | 零人工介入下产出可执行验收报告 |

## 四、测试案例 1：breath-led

锂电池供电的 555 呼吸灯板，Type-C 充电。由嘉立创EDA CLI（`lceda-pro` 4.1.126）全流程自动化产出，**非手工绘制**。

### 设计方案

双 LMC555 方案（真 PWM 呼吸）：

- **U1 LMC555**：低频无稳态，约 1.4Hz（R1=10k, R2=47k, C=10µF）
- **U2 LMC555**：高频无稳态，约 138Hz（R=10k, R2=47k, C=100nF）
- U1 输出经 R3/C3 调制 U2 的 CV 脚（pin5），占空比平滑起伏 → 真呼吸
- LMC555 CMOS 轨到轨输出直接经限流电阻驱动 LED，省去 MOSFET
- TP4056 充电管理，PROG 接 2kΩ → 约 580mA
- Type-C CC1/CC2 各接 5.1kΩ 下拉，识别为受电设备

关键选型依据：NE555 工作电压 4.5–16V，单节锂电 3.0–4.2V 无法直接驱动，故改用 LMC555（可低至 1.5V）。**这正是 AI 画板最易犯的错——不查数据手册电气参数。**

### 案例 1 实测基线（判定脚本的对照真值）

| 项 | 实测结果 |
|---|---|
| 原理图 ERC | 0 error / 0 fatalError / 2 warning（悬空引脚，设计预期） |
| PCB DRC 门禁 | `true` |
| PCB DRC 详细 | 0 项错误（起始 2 间距 + 67 未连线） |
| 布通率 | 100%，198 条导线 |
| 布局 | 40×30mm 双面板，20 器件零重叠零越界 |
| 网表一致性 | 原理图 vs PCB 独立解析比对：20 器件 / 16 网络 / 8 悬空引脚，完全一致 |
| 生产文件 | Gerber(15 条目) / BOM(12 类物料) / 坐标(20 行) / 网表，魔数全部校验通过 |

### 已知选型偏差（如实记录，未修正）

| 位号 | 设计意图 | BOM 实际值 | 影响 |
|---|---|---|---|
| R5（LED 限流） | 220Ω | **100Ω** | 3.7V 下 LED 电流约 17mA，LMC555 输出能力约 100mA，安全可接受，但偏离原设计 |
| R6/R7（CC 下拉） | 0603 | **0402** | 焊盘跨距 34mil 而非 60mil，布局尺寸估算曾因此出错 |

根因：选型阶段使用模糊关键词搜索，拿到立创编号后未用 `getByLcscIds` 核对 `Value` 与 `Supplier Footprint`。

**这两条是本项目最直接的缺陷样本**——编号正确，但值与封装不符设计意图，ERC/DRC 均无法检出。若 AssertBoard 早一步存在，它会直接报出。

## 五、技术底座结论（详见 `docs/practice-log.md`）

### 可机械判定的断言类型（均有实测依据）

| 断言类型 | 判定依据 | 可靠性 |
|---|---|---|
| 网表连通性 | `sch_Netlist.getNetlist('JLCEDA')` 解析 `pinInfoMap[pin].net` | 高（2 次独立交叉验证） |
| 引脚悬空 | 同上，`net` 为空 | 高 |
| 器件值 / 封装 / 立创编号 | `lib_Device.getByLcscIds` 的 `otherProperty` | 高 |
| 电源地符号连接 | 同网表 | 高 |
| 器件重叠 | 焊盘包围盒几何 / `sch_Document.checkComponentOverlaps` | 高 |
| 图元越框 | `sch_Drc.check` 的 `OBJECTOUTSIDESHEET` | 高 |
| PCB 间距 / 连接 | `pcb_Drc.check` 详细模式 | 高 |
| 封装与 BOM 匹配 | BOM 导出 vs 器件属性 | 高 |
| 布通率 | `getAutoJobStatus` 的 `routabitity` | 高 |

### 尚不可机械判定（验收表中已诚实标注为需人工确认）

- 电路功能正确性（555 是否振荡、呼吸效果是否平滑）——CLI 无 SPICE 仿真
- 时序参数合理性（1.4Hz / 138Hz 是否符合意图）——可计算，但意图需人确认
- 模拟性能（LED 亮度曲线）——无客观判据
- DFM 工艺问题——**个人版 API 不可用**

### 关键实现约束

1. **客户端版本是硬门槛**：`waitForPersistReady` 与 `waitForAllDocsConsistent` 必须成对使用，缺一个就会读到旧数据。4.1.105 画板可行但无法给出可信验收。
2. **同名多引脚必须按 `pinNumber` 索引**：Type-C 有两个 VBUS 和两个 GND，按 `pinName` 索引会互相覆盖，板子直接不工作。
3. **标签锚点邻近会被判定为同一网络**：网表「看起来有网络」但归属错误，人工几乎发现不了。需差异化引线长度使锚点错开。
4. **PCB 自动化入口是画布层**：`PCB_SourcePrimitiveComponent` 无可用方法，实际入口是 `pcb_Document.importChanges(undefined, true)`。
5. **自动布线必须走作业模型**：`autoRouting()` 有 900 秒硬上限且超时丢弃全部结果；用 `startAutoRouting` + `getAutoJobStatus` 轮询。
6. **取证来源限定**：网表 / 器件属性 / 封装几何 / 焊盘坐标 / DRC / 生产文件。**DFM 在个人版不可用，不列入验收承诺。**

### 已记录的 CLI 缺陷

共 15 个，全部实测复现，见 `docs/practice-log.md` 末尾汇总表。对断言工具影响最大的三个：

- `LIB_Device.batchSearchDevices` 报 `INTERNAL_ERROR`，批量选型不可用
- `SCH_SourcePrimitiveComponent.add` 只绑定 Symbol 不绑定 Device，缺封装导致 DRC fatalError，但网表正常
- 导线删除会级联删除其 NET 标签，清理时易误伤其他网络

## 六、架构与目录结构

### 架构

```
断言集 (assertions.json)          工程导出文件
   设计意图 → 可判定条件            网表 / BOM / 坐标 / Gerber
          │                                │
          └──────────┬─────────────────────┘
                     ▼
            ┌─────────────────┐
            │  取证层 evidence │  零依赖解析，读回真实数据
            └────────┬────────┘
                     ▼
            ┌─────────────────┐
            │ 求值器 evaluators │  13 类断言，逐条判定
            └────────┬────────┘
                     ▼
            ┌─────────────────┐
            │  报告 Report      │  PASS / FAIL / UNVERIFIABLE
            └─────────────────┘  JSON（机器可核验）+ Markdown（人可读）
```

**设计原则**：

- **不采信生成过程，只采信工程文件**——所有判定依据来自导出文件，不依赖生成时的自述
- **不可判定必须显式标注**——`UNVERIFIABLE` 是独立判定结果，不伪装成 `PASS`
- **取证失败不静默通过**——求值异常返回 `ERROR`，不会变成 `PASS`
- **定位到可修复的粒度**——违反项含位号、引脚、网络、期望值、实际值、立创编号

### 断言类型（13 类）

| 类型 | 判定内容 |
|---|---|
| `net_connectivity` | 指定引脚必须属于指定网络 |
| `pin_floating` | 悬空引脚集合必须等于预期集合 |
| `same_name_pins` | 同名多引脚必须全部接入（防 Type-C 双 VBUS/GND 漏接） |
| `net_exists` | 网络必须存在且成员数符合预期 |
| `component_value` | 器件值必须等于设计意图 |
| `component_footprint` | 器件封装必须等于设计意图 |
| `component_lcsc` | 指定器件的立创编号必须正确 |
| `all_components_lcsc` | 全部器件必须有立创编号 |
| `component_count` | 器件总数必须符合预期 |
| `bom_netlist_match` | BOM 与网表器件集合必须一致（交叉验证） |
| `cpl_netlist_match` | 坐标文件与网表器件集合必须一致（交叉验证） |
| `production_file` | 生产文件必须存在、非空、魔数正确、含必要层 |
| `manual_confirm` | 显式标注为需人工确认 |

### 目录结构

```
assertboard/
├── README.md                     本文件
├── src/assertboard/
│   ├── assertion.py              断言与判定结果的数据模型
│   ├── evaluators.py             13 类断言的求值器
│   ├── engine.py                 验收调度与报告渲染
│   ├── cli.py                    命令行入口
│   └── evidence/                 取证层（零依赖）
│       ├── netlist.py            JLCEDA 网表解析
│       ├── xlsx_reader.py        xlsx 读取（zip + XML）
│       └── production.py         BOM / 坐标 / Gerber 取证
├── docs/
│   ├── acceptance-table.md       目标验收表（赛事要求）
│   ├── project-brief.md          项目目标简述（报名立项表单可直接引用）
│   ├── practice-log.md           赛前练习完整开发记录（技术底座来源）
│   └── eprj3-intro.md            .eprj3 工程格式说明（CLI 导出）
└── cases/
    └── breath-led/               测试案例 1：555 呼吸灯板（真实工程）
        ├── assertions.json       断言集（29 条）
        ├── breath-led.eprj3      工程主文件
        ├── sch/Schematic1/       原理图
        ├── pcb/PCB1.epcb2        PCB
        ├── panel/Panel1.epan2    面板
        └── export/               生产文件（Gerber / BOM / 坐标 / 网表）
```

## 七、后续开发计划

按优先级排序：

1. **模型接入**（AI Agent 赛道硬要求）：接入大模型做断言生成——把自然语言需求 / 数据手册要点转为 `assertions.json`。需记录厂商、模型版本、测试样例、预期结果、运行命令。鼓励横向实测多家厂商。
2. **案例 2 `breath-led-defects`**：向案例 1 注入 7 种缺陷，量化检出率、误报率、定位精度，并与「人工核对」「单模型自查」两种基线对比。
3. **案例 3 `i2c-pullup-min`**：完全独立的最小 I2C 从机工程，验证断言引擎的跨工程通用性。
4. **案例 4**：第三方画板 Agent 现场产出的工程，验证零人工介入验收。
5. **PCB 层断言**：当前断言基于导出文件；后续接入 `lceda-pro` CLI 读回焊盘坐标与 DRC，覆盖布局/间距/连通性断言。
6. **演示视频**：使用场景、真实操作、可核验结果、异常处理、限制说明。

## 八、许可

待定。仓库内 `cases/breath-led` 为本项目自建工程。
