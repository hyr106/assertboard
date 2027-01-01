---
name: assertboard
description: >-
  Run AssertBoard for pre-fabrication acceptance of JLCEDA / EasyEDA Pro
  projects. Accept an upstream .eprj3 handoff unattended, or audit an existing
  case against design intent. Use for schematic and PCB verification, export
  consistency, defect location, assertion studies, and model cross-checks.
  Trigger on: "assertboard", "板级验收", "断言验收", "投板前检查", "投板前验收",
  "网表核对", "BOM 一致性", "PCB 连通性", "设计意图是否符合", "验收报告".
---

# AssertBoard — 断言式板级验收（144 类断言 · 19 个可运行案例）

投板前的**独立验收层**：不生成设计，只审计工程文件。
判定基准是用户给出的**设计意图**，不是工艺规则——这正是 ERC/DRC 查不出的部分。
支持双层、四层、六层与八层高速板，覆盖**电路拓扑、端口/总线/调试防呆、功率/模拟/电源/复位安全、高速多层 SI/PI、PCB DFM/高压安规/SMT 良率/结构限高、BOM 与运行时取证**六大域共 **144 类**确定性断言。

## 定位与边界（先读这段）

- 只依据工程文件里的真实数据判定，**不采信生成过程的自述**。
- **不替代 ERC/DRC**，也不承诺 DFM（个人版 API 不可用）。
- 无法机械判定的项必须如实标为 `UNVERIFIABLE`，**不得当作通过**。
- 引擎**只读**工程文件，不写回、不改板。`repair` 命令也只出**提案**并在**副本**上做回归验证，写回一律由人在 EDA 里完成。

## 模块化参考文档与预检脚本（按需加载）

本 Skill 包采用渐进式组织，执行不同子任务时按需查阅下列文件，不必一次性读全：

| 资源 | 路径 | 何时查阅 / 调用 |
|---|---|---|
| 144 类断言全目录速查 | `references/assertion-catalog-144.md` | 编写或审阅断言集、核对精确 `kind` 名称与参数键时 |
| 四大标准作业流程 | `references/workflows.md` | 执行上游交接 / 意图生成+盲审 / 6-8 层高速验收 / 分级修复回归时 |
| `intent.md` 标准模板 | `references/intent-templates.md` | 帮用户从零整理双层 MCU、Type-C、多总线或 8 层高速设计意图时 |
| 零依赖一键预检脚本 | `scripts/preflight.py` | 宿主 Agent 想用一条命令串联 `doctor` + B1–B10 盲区审计 + `run --html` 时 |
| 一键只读修复回归预览 | `scripts/repair_preview.py` | 验收失败后在临时副本预览分级修复提案、连带回归及人工确认 CLI 模板时 |

```bash
# 一键预检示例（零第三方依赖，输出结构化门禁 JSON 与可选 HTML 交互报告，含逐铜层开关、网表高亮、严重度筛选、PCB 缩放、筛选 CSV 导出与 PDF 打印）
python skill/assertboard/scripts/preflight.py cases/breath-led --html out/report.html --intent-coverage
# 导出基线报告并做增量对比（输出交互式 diff HTML）
python skill/assertboard/scripts/preflight.py cases/i2c-pullup-min --report-json out/base.json --since out/base.json --diff-html out/diff.html --quiet --json out/preflight.json

# 一键只读修复提案 + 临时副本回归预览（源工程零修改，出现新增回归退出码 3；可用 --level 筛选等级）
python skill/assertboard/scripts/repair_preview.py cases/breath-led --level mechanical --md out/repair.md --json out/repair.json --quiet
```

## 准备

仓库根目录记为 `$REPO`（含 `src/`、`cases/`）。无需安装任何第三方依赖，Python ≥ 3.9。

```bash
cd "$REPO"
export PYTHONPATH=src        # Windows PowerShell: $env:PYTHONPATH="src"
python -m assertboard kinds
# 写断言前先查单类规格（摘要 / 参数说明 / 参数类型 / 示例），或导出 144 类全量 JSON 规格
python -m assertboard kinds --describe pin_floating
python -m assertboard kinds --json
```

## 上游工程交接

拿到上游已保存的 `.eprj3` 和验收方确认的断言集时，调用 MCP `run_handoff`，也可直接运行下列 CLI。两种入口共用同一条取证和判定链路，用本机 `lceda-pro` 打开工程副本。

```bash
python -m assertboard handoff path/to/board.eprj3 --assertions path/to/approved-assertions.json --out path/to/new-job
```

以该次输出目录的 `gate.json` 为准。只有 `passed`（退出 0）允许继续下游流程。`rejected`（1）回传报告中的违反项，`blocked`（2）回传执行或取证原因，`needs_review`（3）回传需确认项。缺少 `gate.json` 表示作业未完成。上游交付新版本时用新输出目录跑一次，历史报告绑定原项目哈希。若输入只是现成的含导出物案例，使用下文的 `run`。

若交接返回 `format_review_files`，按 `format_review_id` 定位独立的格式复核项，结合 `format-validation.json` 回报文件、字段和行号。此时即使电气断言全部通过也需复核。若同时检出电气违反，优先报告违反位置，再列出格式复核项。

## 核心命令

```bash
# 1. 验收一个案例（最常用，可附 --html 生成零依赖单文件交互式 PCB 缺陷可视化报告）
python -m assertboard run cases/breath-led
python -m assertboard run cases/breath-led --json out.json --md out.md --html out.html
python -m assertboard run cases/ldo-3v3-min   # 案例 4：3.3V LDO 最小板

# 2. 缺陷注入对照实验：量化检出率与误报率（源案例只读）
python -m assertboard inject cases/breath-led \
    --json docs/defect-injection/result.json --md docs/defect-injection/report.md

# 3. 断言集质量量化：同一批注入缺陷上比较多个断言集（docs/assertion-quality/ 是历史快照，复跑输出到 tmp/，勿覆盖归档）
python -m assertboard quality cases/breath-led \
    --json tmp/assertion-quality/result.json --md tmp/assertion-quality/report.md

# 4. 多模型交叉验证：分歧项自动升级为人工复核（可加 --blind 启用真盲审，默认多线程并发 --workers，会调用外部模型）
python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-chat \
    --reviewer zeoapi/gpt-6.2-astra \
    --blind --workers 5 --retries 2 --retry-delay 3 --max-calls 100 \
    --conflict-recheck --json out.json --md out.md --record record.json

# 5. 用模型把设计意图转成断言集（自动启用：意图驱动 144 类 kind 路由 + B1–B10 盲区自审 + 零定义 ERROR dry-run 闭环）
python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md \
    --with-engineering-evidence \
    --out cases/breath-led/assertions.generated.json \
    --record docs/model-runs/run.json --verify

# 6. 修复提案（只读）+ 副本回归验证；经人工确认后可生成 Source API 补丁并在副本回归
python -m assertboard repair cases/breath-led \
    --regress --json out.json --md out.md
python -m assertboard repair cases/breath-led \
    --apply-confirmed --confirm-proposal B1-3 --confirmed-by <确认人> --json out.json

# 7. 工程源码格式预检（不打开编辑器，本地校验 .eprj3/.esch2/.epcb2 结构）
python -m assertboard format-check cases/upstream-rc-filter/project --json out.json

# 8. 领域断言模板包建议（只读：按网表自动检测模块并输出候选断言，绝不自动写入 assertions.json）
python -m assertboard suggest cases/i2c-pullup-min --modules i2c --md out/suggest.md
python -m assertboard suggest cases/breath-led --all --json out/suggest.json

# 9. 版本增量对比（旧版 vs 新版报告；可导出 Markdown / 交互式 HTML / SARIF 2.1.0 / JUnit XML）
python -m assertboard diff before.json after.json --md diff.md --html diff.html --sarif diff.sarif --junit diff.xml

# 10. CI 门禁（策略 new-fail / new-fail-or-unverifiable / any-fail；退出码 0 通过 / 1 阻断 / 2 读失败）
python -m assertboard gate after.json --since before.json --fail-on new-fail --json gate.json --html gate.html
python -m assertboard gate after.json --fail-on any-fail --sarif gate.sarif --junit gate.xml

# 11. 一键环境与就绪度自检（Python / 144 类断言 / lceda-pro CLI / 模型配置 / 案例健康度）
python -m assertboard doctor --no-eda

# 12. 复核员 API 预检（正式多模型检验前逐个探测可用性/余额，每次每家仅 1 条极小请求、不重试）
python -m assertboard probe-reviewers --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra --json out/probe.json

# 13. 意图 → 断言覆盖率评测（章节覆盖 / 来源可追溯 / 表格细项命中，可配合 generate 输出）
python -m assertboard intent-coverage cases/dfm-prod-min --json out/intent-coverage.json --md out/intent-coverage.md
python -m assertboard generate cases/breath-led --intent-file cases/breath-led/intent.md \
    --with-engineering-evidence --out out/assertions.json \
    --coverage-json out/coverage.json --coverage-md out/coverage.md

# 14. 器件离线快照工具（供应/手册额定/SPICE 工作点，默认离线不联网，支持 --merge 原子合并）
python -m assertboard supply --lcsc C25804 --html page.html --json supply-snapshot.json
python -m assertboard datasheet path/to/part.pdf --lcsc C25804 --package 0603 --snapshot datasheet-snapshot.json --merge
python -m assertboard spice path/to/op.out --json spice-operating-point.json
```

CI 与钩子生态：除 CLI / Skill / MCP 外，仓库提供 composite GitHub Action（`action.yml`）、可复用工作流 [`.github/workflows/reusable-gate.yml`](../../.github/workflows/reusable-gate.yml) 与 pre-commit 钩子 [`.pre-commit-hooks.yaml`](../../.pre-commit-hooks.yaml)。

盲审口径（v0.7.3+）：盲审摘要含 PCB 几何实测 4.12（同层异网走线/圆弧-焊盘最小净距，焊盘按旋转后矩形精确计算，不含覆铜实际铜皮）与 4.13（走线交叉与最小线间距）；payload 附带从 `intent.md` 抽取的 `intent_excerpt`（过滤判定词，仅助理解断言语义，不得替代工程摘要事实）。`--conflict-recheck`（默认开启）在某复核员单次结论的 `reason` 与 `verdict` 自相矛盾时追加一次澄清追问，以第二次自洽结果为准并在记录中保留 `conflict_initial`；`--retries` 处理失败/非法响应。提示词版本 `crosscheck-blind-prompt/2`。`run` / `handoff` 报告会输出「运行时取证来源」`runtime_provenance`（工程清单 SHA-256、采集时间、CLI 版本、降级原因）。

调用预算保护（v0.7.4+）：`--max-calls N` 为整批真实调用（含重试/矛盾复核）硬上限，用尽后剩余调用位跳过并记 `skipped_reason=call_budget`；复核员一旦返回 HTTP 402/余额或配额不足，**不重试**并在本批后续断言中熔断跳过该复核员（`skipped_reason=quota_exhausted`、`attempts=0`），记录与报告输出 `quota_circuit_breaker` / `call_budget`。`intent-coverage` 额外输出 `uncovered_subitems`（细项+行号）与未覆盖章节的 `suggested_kinds` 确定性补盲建议。

断点续跑（v0.7.5+）：`--resume <上次 --json 输出>` 在同案例/同盲审口径/同提示词版本与指纹/同盲审摘要指纹下复用已成功（`ok=true`）的复核，仅补跑缺失/失败调用位；复用项标记 `reused=true`，`real_model_calls` 只计本次新增，study/记录/报告输出 `resume`（`reused/new_model_calls/prior_real_model_calls`）。夹具模式、口径不一致或文件不合法时直接报错拒绝。

复核员预检（v0.7.6+）：`probe-reviewers --reviewer 厂商/模型 ...` 逐家发 1 条极小请求（不重试），报告 `ok/error/elapsed_ms/usage/quota_exhausted`，`--json PATH` 留证；退出码 0 全通过、1 有失败、2 参数错误。预检允许单个复核员；真实调用请留到统一 API 检验窗口，日常离线测试用假调用注入。

普通 `run` 在仅有 `UNVERIFIABLE` 时仍返回 0，逐条结果以报告为准；报告同时给出风险分级（`severity`）、投板结论（`release.decision`：`NO_GO` / `CONDITIONAL` / `PASS`）、可判定率（`decidability`）与 UNVERIFIABLE 原因码/补齐建议。`suggest` 输出仅为候选建议（`auto_write: false`），需人工确认意图依据后再合并进断言集。`crosscheck` 的 1 表示升级复核。`repair --regress` 的 3 表示副本回归未通过。`diff` / `gate` 的 1 表示门禁阻断，2 表示报告读取失败。

### 元数据：严重度 / UNV 原因码 / 补齐建议 / `suggest` 模板包

`python -m assertboard kinds --json` 与 `kinds --describe <kind> [--json]` 除摘要、参数说明、参数类型和示例外，还返回以下字段（`--describe` 文本模式同样打印）：

- `severity` / `severity_label`：该类型默认严重度（`blocker` / `major` / `minor` / `info` 及中文标签）。断言集里的 `severity` 字段可覆盖它；`blocker`/`major` 的 FAIL 或 ERROR 直接使 `release.decision=NO_GO`，`minor` FAIL/ERROR 或任意 UNVERIFIABLE 使结论为 `CONDITIONAL`，全部 PASS 才是 `PASS`。
- `unverifiable_reason_codes`：`UNVERIFIABLE` 的稳定原因码、中文标签与默认补齐建议数组：
  - `EVIDENCE_MISSING`（证据缺失/不可取证）：补齐缺失的导出文件、运行时证据或系统库属性后重跑；
  - `GEOMETRY_INCOMPLETE`（几何数据不完整）：检查封装/板框/铺铜几何记录，或在 EDA 中人工复核；
  - `TOPOLOGY_UNDECIDABLE`（拓扑无法判定）：改用 `net_connectivity` / `same_name_pins` 或人工确认器件内部通路；
  - `MANUAL_JUDGMENT`（需人工实测/工程判断）：按断言说明完成实测或工程核算后人工确认；
  - `RULE_NOT_APPLICABLE`（对象不适用）：确认断言是否适用，必要时调整参数或移除；
  - `MODEL_DISAGREEMENT`（多模型分歧）：由人工复核分歧项给定结论；
  - `OTHER`（其他）：人工复核。断言 `note` 内写有「建议验证方法：…」时，报告优先采用该针对性建议。
- `suggest_templates`：会产出该 `kind` 候选断言的领域模板包列表（`{"module","name"}`）。目前内置 6 个只读模板包：`mcu_min`（MCU 最小系统）、`i2c`（I2C 总线）、`usb_c`（USB Type-C）、`power`（LDO/Buck 电源）、`charger`（锂电充电）、`can_rs485`（CAN/RS-485）。`assertboard suggest <case> [--modules ...] [--all] [--json out.json] [--md out.md]` 只读输出候选，`auto_write=false`；候选 `source` 均为待补占位，`inferred=false` 的候选还带 `needs_input`，必须补齐意图依据后才能合并进 `assertions.json`。

完整的分域断言目录、默认严重度列、UNV 原因码表和模板包清单见 `references/assertion-catalog-144.md` 附表。

## 报告怎么读

| 判定 | 含义 | 你该怎么处理 |
|---|---|---|
| `PASS` | 断言成立 | 无需动作 |
| `FAIL` | 断言被违反，附位号/引脚/网络/期望/实际，器件与引脚级违反项另附原理图页精确坐标（引脚级优先）与 PCB 坐标（mm） | 逐条报告给用户，**不要自行改板** |
| `UNVERIFIABLE` | 无法机械判定（附稳定原因码与补齐建议，计入可判定率） | 如实转述为"需人工确认"，**不得说成通过** |
| `ERROR` | 断言定义有误或取证失败 | 报告为工具问题，不要当成设计缺陷 |

报告顶部的 `release` 是投板结论：存在 blocker/major 级 FAIL 或 ERROR → `NO_GO`（阻断项列入 `blocking_ids`）；无阻断但有 minor FAIL/ERROR 或任何 UNVERIFIABLE → `CONDITIONAL`；全部 PASS 才 `PASS`。比较 AI 改板前后时优先用 `diff` / `gate` 看新增 FAIL 与新增 UNVERIFIABLE。


### 一个容易误读的地方：拓扑断言的 UNVERIFIABLE

`topology_path` / `topology_isolated` 只把**二端器件**当作可穿越的边（IC、连接器等多引脚器件不可穿越，
否则器件自身会掩盖缺陷）。因此当 `via` 只匹配到跨接多个网络的器件、且其中没有任何可穿越边时，
引擎判 **UNVERIFIABLE 并写明原因**，而不是判 FAIL——「引擎无法穿越 IC」不等于「板子没有这条通路」。

遇到这类 UNVERIFIABLE，请转述为「该通路需人工确认」，**不要当成板子缺陷，也不要当成通过**。

### 网表不可用时的 ERROR

网表文件损坏（非 JSON）时引擎**不会崩溃**，但**依赖网表的断言会一律降级为 `ERROR`**，理由写明「网表不可用……该断言依赖网表证据，无法求值」。此时：

- 坏掉的网表本身由生产文件断言（`production_file`，如 `D1-10b`）照常判 **FAIL** —— 那才是真实缺陷；
- 其余 `ERROR` 是**证据缺失**，**不得转述为板子缺陷，也不得转述为通过**；
- 与网表无关的断言（PCB 层：板框 / 层数 / 线宽 / 过孔 / 布通等）仍照常给出判定。

同理，`all_components_lcsc` 在**没有可核对器件**时（网表为空或全部被 `exclude` 排除）返回 `ERROR`，不判 PASS——核对 0 个器件等于没核对。

## 防模型盲区：生成与评审自查清单（B1–B10，所有宿主 Agent 与模型通用）

历史实测表明，多个模型生成断言集时**校验通过率 100% 并不等于检出质量高**——最常见的盲区是把「未短接」误当成「拓扑正确」（例如双 555 振荡器里只查 `TH` 与 `DC` 不短接，漏查定时电容到电阻/电源的正向充放电通路，导致缺定时电阻的致命缺陷逃逸）。无论是宿主 Agent 手写断言，还是调用 `assertboard generate`，引擎都会自动执行 **意图路由 + B1–B10 静态盲区自审 + 零定义 ERROR dry-run 闭环**，同时须人工核对以下防线：

1. **未短接 ≠ 拓扑正确（B1）**：凡意图要求「A 与 B 不短接，须经电阻/无源器件连接」或涉及充放电/RC/振荡/上下拉/分压/限流/晶振回路时，**禁止只写 `topology_isolated`**，必须同时配对正向通路断言（`topology_path` 显式指定 `via: ["R*"]`，或使用 `pull_resistor_present` / `decoupling_cap_present` / `voltage_divider_ratio` / `crystal_load_network` / `uart_tx_rx_crossover` / `spi_bus_integrity`）。
2. **同型号多实例必须对称覆盖（B2）**：板上存在多颗同型号核心 IC（如双 555 `U1/U2`、双 EEPROM、多通道差分/电源）时，必须逐颗核对是否生成了同等完整的供电、引脚与通路断言，防止只覆盖第一颗而漏掉第二颗。
3. **绝不照抄网表/PCB 现状当期望值（B3–B5）**：网表和 PCB 摘要是**可能带缺陷的被测对象**；所有阻值、封装、拓扑与供电来源的期望必须取自**设计意图与数据手册**，绝不因当前工程缺少某颗器件而跳过断言。
4. **高频工程域全覆盖自查（B6–B10）**：自动核查 Type-C 独立 CC1/CC2 电阻（B6）、多层高速板 `4.5 过孔明细` `via_ids` 残桩与回流地孔（B7）、单脚孤立悬空网络（B8）、总线/复位/禁布/3W/高压安规专项（B9）及电源/信号线宽约束（B10）。
5. **零定义 ERROR 闭环 + 多厂商真盲审**：`assertboard generate` 会在真实工程上静默 dry-run，只回传参数/定义级 `ERROR`（严禁泄露 `PASS`/`FAIL` 结论给模型），杜绝 `via_ids` 漏填或伪造 `kind` 名；生成完成后再对关键项跑 `assertboard crosscheck --blind`（至少 2 家不同厂商模型）独立盲审，分歧自动升级人工确认。

## 硬规则

1. **不得为了让报告好看而补断言**。断言必须对应意图中的一条独立要求；
   意图没覆盖的要求靠补断言凑检出率是自欺（案例 1 的 D02 曾长期检不出，正是这条的原因）。
   **反之，若设计方确认某条交付要求确实存在，就补意图依据再补断言**——
   案例 1 的 `B1-15c` 就是这么来的（设计方确认「BOM 封装必须与网表一致」后新增，D02 转为检出）。
2. **不得伪造模型运行记录**。`crosscheck --responses` 是离线夹具模式，
   产出的报告带 `mode=fixture` 与 `real_model_calls=0`，**不能当作模型运行记录提交**。
3. **模型结论不翻转引擎判定**。交叉验证只把分歧项升级为人工复核；
   报告里的 `engine_verdict` 永远来自工程数据。
4. **不得手改 `.eprj3` / `.epcb2` 等工程文件**。要改设计就用嘉立创 EDA 的 CLI
   （见 `easyeda-cli` skill），改完重新导出再验收。
5. **失败要如实说**。断言集漏检、证据不足、工具报错都要写进结论，不要静默通过。
6. **不得只看检出率**。缺陷注入实验跑完后要核对**断言类别覆盖**：
   若 100% 检出率只由少数几类断言支撑，说明覆盖面窄
   （案例 4 首轮实验即暴露 26 类断言中有 9 类从未被触发）。
7. **证据缺失不得当作通过，也不得当作缺陷**。网表不可解析时，依赖网表的断言一律降级为 `ERROR`；
   不得拿空网表继续求值把「证据缺失」误报成「板子缺陷」（案例 4 的 F26 是这条的回归防线）。
8. **`repair` 默认只出提案、绝不自动写回**。提案分三级：`mechanical`（属性级单值替换，目标值**只取自断言的意图依据**）、
   `needs_decision`（跨来源矛盾或断言未给目标值——**不猜改哪一侧、不给具体值**）、
   `needs_design`（拓扑与几何，必须人工设计）。BOM / PCB / 立创编号的同步**刻意不自动执行**，
   只作为连带影响列出。`repair --apply-confirmed` 仅在人工显式提供 `--confirm-proposal` 与 `--confirmed-by` 时生成官方 Source API 补丁并**只在工程副本**执行回归与格式校验（拒绝非 `mechanical` 提案，源工程哈希严格不变，新增违反即退出码 3 阻断），且绝不暴露给 MCP 宿主。
9. **回归通过 ≠ 板子没问题**。案例 1 同步 BOM 后回归通过，但仍违反 4 条
   （板上封装 2 条 + 缺定时电阻 2 条）；且「立创编号未随值/封装重新选型」这一连带影响
   **没有任何断言能检出**（无意图依据，故未补断言）——汇报时必须一并说明。

## MCP 模式

仓库提供零依赖 stdio MCP server，把只读验收能力暴露给宿主 Agent：

```json
{"command": "python", "args": ["<仓库>/mcp/assertboard_mcp.py"]}
```

工具共 15 个（全部严格只读、零外部模型调用、不写回工程）：`list_assertion_kinds`（可选 `describe=<kind>` 查询单类断言完整规格，或按 `search`/`severity`/`prefix` 筛选；`severity` 取值 `blocker`/`major`/`minor`/`info`）、`list_cases`、`run_acceptance`（返回 `release` 投板结论与 `decidability` 可判定率摘要；可选 `since_report=<旧版报告JSON>` + `fail_on` 返回增量对比 `baseline_comparison` 与 `gate_exit_code_would_be`）、`run_handoff`、`run_defect_injection`、`propose_repairs`（分级修复提案与连带影响）、`audit_assertions`（零成本 5 层静态规范与盲区审计）、`inspect_board_summary`（结构化工程事实摘要）、`diff_reports`（新旧验收报告增量对比）、`gate_report`（单报告或增量 CI 门禁结论）、`suggest_assertions`（按网表推荐 6 个领域模板包的候选断言）、`check_intent_coverage`（评测 `intent.md` 章节/表格细项覆盖率与来源可追溯率）、`check_environment`（离线环境与就绪度自检，绝不输出任何 API 密钥值）、`inspect_snapshots`（只读检查供应/数据手册/SPICE 三类离线快照完整性，不泄露本地 PDF 路径）和 `check_project_format`（只读预检 `.eprj3` 清单与 `.epcb2`/`.esch2`/`.epan2`/`.ecfg` 源码结构，默认纯离线快速校验 HEAD||DATA| 协议，传 `use_cli=true` 调用官方 `format validate`）。`run_handoff` 的参数为 `project`、`assertions_file` 和 `output_dir`，返回状态及报告目录。工具成功返回只表示作业完成，是否放行由状态决定。

**故意不暴露** `crosscheck`、`generate` 与 `repair --apply-confirmed`——前两者会花钱调用外部模型，是否调用应由人决定；`repair --apply-confirmed` 涉及人工确认与 Source API 补丁写回，必须由人在 CLI 显式指定 `--confirm-proposal` 与 `--confirmed-by`。MCP 仅提供只读的 `propose_repairs`（呈报分级建议与连带影响），绝不修改工程文件。

## 常见追问

- **"能帮我把板子改对吗？"** → 不能自动改。给出违反项定位、**分级修复提案与连带影响**，
  由用户决定；`repair --regress` 可在副本上验证"改完会不会引入新问题"。
- **"为什么 ERC/DRC 都过了你还报 FAIL？"** → 因为判定基准是设计意图，
  ERC/DRC 只查规则违反。案例 1 的 5 条 FAIL 在 ERC 0 error、DRC 0 错误的情况下全部成立。
- **"UNVERIFIABLE 能不能算通过？"** → 不能。它是独立判定结果，含义是"需要人确认"。
