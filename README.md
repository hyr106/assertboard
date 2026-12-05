# AssertBoard — 断言式板级验收 Agent

`#嘉立创EDA AI生态热身赛`
`#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

> 赛事页与灵感库页对「统一参赛话题」给出了两种写法，为确保完整保留，两者均已标注。
>
> 嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目 · AI Agent 赛道
> 立项日期：2026-12-04 · 仓库于赛事期间新建 · 开发记录连续留痕

## 一、当前完成度（据实说明）

**阶段：立项完成 + 技术底座已验证 + 测试案例 1 工程就绪。Agent 主体与判定引擎尚未实现。**

| 赛事要求项 | 状态 | 说明 |
|---|---|---|
| GitHub 公开仓库 | 进行中 | 本仓库，赛事期间新建 |
| 中文 README | ✅ | 本文件 |
| 目标验收表 | ✅ | [`docs/acceptance-table.md`](docs/acceptance-table.md) |
| 真实、连续开发记录 | ✅ | 从 2026-12-04 立项起逐次提交，不临近截止才上传 |
| 实质接入嘉立创 EDA CLI / `.eprj3` | ✅ | 案例 1 全流程由 `lceda-pro` CLI 自动化产出 |
| AI Agent 赛道接入模型 | ❌ 未实现 | 断言生成与判定引擎待开发 |
| 模型运行记录（厂商/版本/样例/命令） | ❌ 未实现 | 依赖上项 |
| ≥3 个可运行测试案例 | ⚠️ 1/3 | 案例 1 工程已就绪，判定脚本未实现；案例 2、3 待开发 |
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

| 项 | 要求 |
|---|---|
| 嘉立创EDA专业版 | `lceda-pro` **≥ 4.1.118**（低于此版本缺少等待屏障，判定结果不可信） |
| 运行模式 | 半离线 `HALF_OFFLINE` |
| 客户端状态 | 必须处于运行中（CLI 桥接服务由客户端进程提供） |
| 工程位置 | 须位于客户端工程目录白名单下，默认 `Documents/LCEDA-Pro/projects` |
| Node.js | 用于运行本仓库脚本 |

> 版本是硬门槛：`waitForPersistReady`（4.1.106 引入）与 `waitForAllDocsConsistent`（4.1.118 引入）必须成对使用，缺一个就会读到旧数据。

### 安装步骤

```bash
# 1. 安装最新版嘉立创EDA专业版并启动一次
#    https://lceda.cn/page/download

# 2. 克隆本仓库
git clone https://github.com/<你的账号>/assertboard.git
cd assertboard

# 3. 安装嘉立创EDA CLI Skill（官方）
#    https://github.com/easyeda/easyeda-cli-skill

# 4. 把测试案例工程复制到客户端工程目录白名单下
cp -r cases/breath-led "<工程目录>/breath-led"

# 5. 确认桥接正常
lceda-pro doctor        # 期望 connected:true 且 versionMatch:true
```

### 运行命令

```bash
# 打开工程并建立会话
lceda-pro open --path "<工程目录>/breath-led/breath-led.eprj3"

# 在会话内执行取证脚本
lceda-pro invoke --session <sessionId> --code-file <script.js>

# 用完销毁会话
lceda-pro session close --destroy
```

### 各案例预期结果

| 案例 | 状态 | 预期结果 |
|---|---|---|
| 案例 1 `breath-led` | 工程就绪，判定脚本待实现 | 见下表「案例 1 实测基线」 |
| 案例 2 缺陷注入对照工程 | 待开发 | 量化缺陷检出率与误报率 |
| 案例 3 第三方画板 Agent 产出工程 | 待开发 | 零人工介入下产出可执行验收报告 |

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

## 六、目录结构

```
assertboard/
├── README.md                     本文件
├── docs/
│   ├── acceptance-table.md       目标验收表（赛事要求）
│   ├── project-brief.md          项目目标简述（报名立项表单可直接引用）
│   ├── practice-log.md           赛前练习完整开发记录（技术底座来源）
│   └── eprj3-intro.md            .eprj3 工程格式说明（CLI 导出）
└── cases/
    └── breath-led/               测试案例 1：555 呼吸灯板（真实工程）
        ├── breath-led.eprj3      工程主文件
        ├── sch/Schematic1/       原理图
        ├── pcb/PCB1.epcb2        PCB
        ├── panel/Panel1.epan2    面板
        └── export/               生产文件（Gerber / BOM / 坐标 / 网表）
```

## 七、后续开发计划

1. **判定引擎**：按 `docs/acceptance-table.md` 的断言定义，实现取证与判定脚本，使案例 1 成为可运行测试案例
2. **模型接入**：接入大模型做断言生成，记录厂商、模型版本、测试样例、预期结果与运行命令
3. **案例 2**：缺陷注入对照工程，量化检出率与误报率
4. **案例 3**：第三方画板 Agent 现场产出的工程，零人工介入验收
5. **演示视频**：使用场景、真实操作、可核验结果、异常处理、限制说明

## 八、许可

待定。仓库内 `cases/breath-led` 为本项目自建工程。
