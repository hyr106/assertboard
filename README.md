# AssertBoard — 断言式板级验收 Agent

[![CI](https://github.com/hyr106/assertboard/actions/workflows/ci.yml/badge.svg)](https://github.com/hyr106/assertboard/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/hyr106/assertboard)](https://github.com/hyr106/assertboard/releases)
[![License](https://img.shields.io/github/license/hyr106/assertboard)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[English README](README.en.md)

**不信任生成过程，只信任工程文件。** AssertBoard 是面向「AI 参与画原理图 / PCB 之后、投板之前」的独立验收关卡：把设计意图转成可判定的电气断言（144 类），从嘉立创 EDA 真实工程文件与运行时取证，输出可定位、可回归的 PASS / FAIL / UNVERIFIABLE 报告。它不画板，只审计画板结果——定位为画板 Agent 的下游关卡，可与任意生成工具串联。

![AssertBoard HTML 验收报告预览：53 条断言（37 PASS / 9 FAIL / 7 UNVERIFIABLE），含投板结论 NO_GO / 可判定率 46/53（86.8%）与 PCB 2D 缺陷定位视图](docs/assets/report-preview.png)

`#嘉立创EDAAI生态热身赛`
`#嘉立创EDA AI生态热身赛`
`#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

> 社媒平台请选用可点击跳转的官方无空格话题 `#嘉立创EDAAI生态热身赛`（`AI` 前无空格，输入时点击平台提示项）；同时保留赛事页与灵感库页的另外两种写法以确保完整覆盖。
>
> 嘉立创EDA「AI驱动硬件开发工具生态热身赛」参赛项目 · AI Agent 赛道
> 立项日期：2026-12-04 · 仓库于赛事期间新建 · 开发记录连续留痕

## 现行基线（自动生成）

> 下表由 `python tools/sync_doc_numbers.py` 实跑生成，并被 `tools/check_submission.py` 与 CI 校验；请勿手改数字。

<!-- ASSERTBOARD:BASELINE:BEGIN -->
| 断言类型 | 全量测试 | 可运行案例 |
|---|---:|---:|
| 144 类 | 2067 项 | 19 个 |

| 案例 | 断言数 | PASS | FAIL | UNVERIFIABLE | ERROR | 退出码 |
|---|---:|---:|---:|---:|---:|---:|
| `breath-led` | 59 | 43 | 9 | 7 | 0 | 1 |
| `crystal-guard-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `dfm-prod-min` | 70 | 66 | 0 | 4 | 0 | 0 |
| `diff-pair-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `eight-layer-hs` | 25 | 25 | 0 | 0 | 0 | 0 |
| `hv-creepage-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `i2c-address-shared` | 1 | 1 | 0 | 0 | 0 | 0 |
| `i2c-pullup-min` | 42 | 39 | 0 | 3 | 0 | 0 |
| `ldo-3v3-min` | 66 | 61 | 0 | 5 | 0 | 0 |
| `led-matrix-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `mounting-holes-m3` | 3 | 3 | 0 | 0 | 0 | 0 |
| `official-6layer-esp32p4` | 15 | 12 | 1 | 2 | 0 | 1 |
| `power-snapshot-min` | 11 | 10 | 1 | 0 | 0 | 1 |
| `prompt-badge-4layer` | 21 | 17 | 2 | 2 | 0 | 1 |
| `qfn-fanout-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `schematic-blocks-min` | 19 | 19 | 0 | 0 | 0 | 0 |
| `six-layer-hs` | 26 | 26 | 0 | 0 | 0 | 0 |
| `smt-fiducial-min` | 2 | 2 | 0 | 0 | 0 | 0 |
| `upstream-rc-filter` | 15 | 12 | 3 | 0 | 0 | 1 |
<!-- ASSERTBOARD:BASELINE:END -->

## 一、当前完成度（据实说明）

现行共 144 类断言，覆盖**原理图电路拓扑、总线与接口防呆、功率/模拟/电源/复位安全、高速多层 SI/PI、PCB DFM/高压安规/SMT 良率/结构限高、生产文件/BOM/运行时取证**六大投板前全场景验收域。
- **v0.16.0 里程碑版：双分支正式整合、离线快照全链路加固与 PCB/解析器极端边界防溢出（2027-01-02）**：① **正式整合 `main` 与 `codex/assertboard-acceptance` 双线成果**：保留双方全部历史（merge commit `b14513e`），统一 144 类断言、19 个可运行案例与 **2,067 项全绿回归测试**。② **离线供应/手册/SPICE 快照全链路加固**：统一重复键拒绝（`_snapshot_json.unique_fields`）与路径校验（`require_file_path` 拦截空字节与异常 `PathLike`）；阻止 JSON 读取与单位换算将非零极小值下溢写成零（`supply`/`supply_fetch`/`datasheet`/`spice`）；严格校验商品页 `productModel` 与手册 `package`/`lcsc`/`source` 类型；单料异常隔离、十进制独立精度计算与绝对路径脱敏。③ **单板交互式 HTML 快照面板升级**：沿用引擎校验展示 SPICE/手册/供应证据，补齐 MOQ 与完整阶梯价、单位换算与可展开原文/完整 PDF SHA256、自定义手册来源标注，保留 XSS/孤立代理转义。④ **PCB/原理图/生产/CLI/MCP 鲁棒性深化**：加固非有限与截断 `R`/`CIRCLE`/`ARC`/`L` 路径解析、旋转焊盘包围盒与酸陷阱点积归一化、布尔参数严格解析及 `engine`/`schematic`/`production`/`doctor`/`generate` 路径防护；对齐 `tests/test_robustness.py` 3 项滞后极端几何溢出预期。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.15.0 里程碑版：门禁/增量 HTML 交互补齐与阻断 ID 修复、SARIF 2.1.0 增强及 5 报告体验包（2026-12-31）**：① **修复 `render_gate_html` 阻断断言显示为「无」的 bug 并补齐交互能力**：从 `gate.blocking_ids` / `release.blocking_ids` / `fail_ids` 依次回退正确展示阻断断言 ID；`render_diff_html` 与 `render_gate_html` 均补齐严重度筛选下拉框（`#dsev-filter` / `#gsev-filter`）与带 UTF-8 BOM 的筛选 CSV 导出（`exportDiffCsv` / `exportGateCsv`），`render_gate_html` 同步增加判定筛选标签与搜索框，全部 JS 常量外置预计算保持 Python 3.9/3.10 兼容。② **SARIF 2.1.0 规则描述与去重指纹增强**：`diff.py` `_rules_for` 自动从 `describe_kind` 填充中文摘要与 `default_severity`；`report_to_sarif` 与 `diff_to_sarif` 统一输出 `partialFingerprints["assertboard/v1"]`（`{case}::{id}::{kind}`），支持 GitHub Code Scanning 跨提交稳定去重。③ **3 分钟离线体验包升级至 5 份报告**：`tools/try_demo.py` 新增 `05-official-6layer-gate.html`（官方六层示例 `pix-esp32-p4` 单报告 CI 门禁视图，展示 `P6-04` 阻断项），页头/页脚动态展示版本号，并同步 `docs/try-it-task-card.md`。④ **新增回归测试**：`tests/test_diff_sarif_and_gate_html.py`（5 项：gate/diff HTML 交互与孤立代理/XSS、SARIF 规则描述与指纹、含控制字符与三种策略的 JUnit XML 解析、`intent_coverage` 围栏代码块与转义竖线表格解析），`tests/test_try_demo.py` 扩展校验第 5 份门禁报告。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.14.1 补丁版：修复 `html_report.py` 的 Python 3.9/3.10 f-string 反斜杠兼容问题并新增 py39 AST 守卫（2026-12-31）**：将 `REPORT_CASE_NAME` 的 `json.dumps(...).replace("</", "<\\/")` 移至 f-string 外预计算为 `case_js`，彻底修复 Python 3.9/3.10 `SyntaxError` 与 `ruff` 报错（`AssertBoard CI` 3.10/3.12 矩阵）；在 `tests/test_html_and_skill_ux.py` 新增 `test_all_python_sources_parse_under_python_3_9` 永久守卫 `src/`、`mcp/`、`skill/`、`tests/` 全部 Python 源码兼容 Python 3.9 语法。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.14.0 里程碑版：交互式 HTML 报告/Skill 体验打磨与解析器/高阶评估器边界深化（2026-12-31）**：① **交互式 HTML 报告升级**：`run --html` 新增严重度下拉筛选（`#sev-filter`：`blocker`/`major`/`minor`/`info`，点击缺陷钉自动重置）、PCB 2D SVG 缩放控制（`0.5×–4×` 放大/缩小/重置，打印自动隐藏）与当前筛选行一键导出带 UTF-8 BOM 的 Excel 友好 CSV（`exportVisibleCsv`）。② **Skill 脚本安全与易用性加固**：`skill/assertboard/scripts/preflight.py` 新增 `--intent-coverage`、`--quiet`、`--diff-html` 缺 `--since` 拦截与只读输出路径守卫（禁写入案例目录/互覆/覆盖输入）；`repair_preview.py` 新增 `--level` 等级筛选、`--quiet` 与同口径输出路径守卫；同步 `SKILL.md`。③ **工程解析器边界加固**：`nominal.py` 拦截未知量纲并支持小数 `R` 分流阻值（`0.1R`、`4.7R`、`.25R`）；`schematic.py` 对纯空白 `META.title` 剥离并回退 `.esch2` 文件名。④ **深度边界测试**：新增 `tests/test_parser_and_evaluator_boundaries.py`（9 项：标称值/原理图墓碑与旋转镜像/PDF 异常与单位换算/降额与热余量封装失配和边界/小数 `R` 范围/覆铜实心与内孔挖空距离）与 `tests/test_html_and_skill_ux.py`（3 项：HTML 控件与 XSS/Skill 脚本与路径守卫），全仓 19 案例基线零变化。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.13.0 里程碑版：CLI/MCP 15 工具体验升级与核心取证/快照模块加固（2026-12-31）**：① **CLI 交互效率提升**：`assertboard kinds` 新增 `--search` / `--severity`（`blocker`/`major`/`minor`/`info`）/ `--prefix` 筛选（与 `--describe` 互斥，支持 `--json`）；`assertboard run` 新增 `--fail-only` 与 `--summary-only` 终端输出过滤（绝不影响保存的 JSON/MD/HTML 报告与退出码）。② **只读 MCP Server 扩至 15 个工具**：`list_assertion_kinds` 同步支持 `search`/`severity`/`prefix` 筛选；新增 `inspect_snapshots`（只读检查供应/手册/SPICE 三类离线快照完整性，防路径穿越、不泄露本地 PDF 路径）与 `check_project_format`（只读预检 `.eprj3` 清单与 `.epcb2`/`.esch2`/`.epan2`/`.ecfg` 源码结构，默认纯离线快速校验 `HEAD||DATA|` 协议并兼容真实嘉立创空 DATA 墓碑行 `|||`，传 `use_cli=true` 调用官方 `format validate`）。③ **核心工程证据与快照断言加固**：`spice.py` 立即拒绝工作点表中的 `nan`/`inf`/`-inf` 行（防止静默截断）及归一后重复的节点/支路键（如 `3v3`/`V(3v3)`、`v1`/`v1#branch`）；`supply.py` 捕获深嵌套 `RecursionError` 并在 `unit_price_at` 拦截非正/布尔 `qty`；`evaluators_snapshots.py` 防护 BOM 总成本浮点溢出（`inf` 降级 `UNVERIFIABLE`）；`production.py` 补充 `zlib.error`/`ValueError` 容错损坏 Gerber 压缩包。④ **测试覆盖深化**：新增 `tests/test_cli_ux.py`（4 项）、`tests/test_evidence_hardening.py`（5 项）与 `tests/test_mcp.py` 3 项（共 67 项），覆盖全部 15 个 MCP 工具、CLI 过滤与核心取证/断言边界。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.12.0 里程碑版：17 案例 / 152 缺陷统一基准、阶段 4 受控执行器与赛事文档收口（2026-12-31）**：① **统一缺陷注入基准扩面至 17 案例 / 152 缺陷（覆盖全部 17 个含本地文件案例，100% 检出、0 误报）**：新增 `upstream-rc-filter` 缺陷池（`UR00` 对照 + `UR01` 网表断路 + `UR02–UR08` 模拟运行时异常读数；`UR03` 同步追加 Inner1/Inner2 铜层明细保持叠层自洽），实测 **`cases=17, injected=152, detected=152, expected=176/176, unv=0, false_alarm_cases=0`**。② **阶段 4 受控执行与兼容性核验器**：新增零依赖 [`tools/run_stage4_compat.py`](tools/run_stage4_compat.py)（默认 `--dry-run` 零 API 调用，`--execute` 受 `2027-02-01` 日期硬门禁保护，支持 `--budget-cap` / `--resume` / `--auto-configured` 密钥零泄露；`--mode verify-compat` 校验 `mode=live`、`blind=true`、`assertions_sha256`/`digest_sha256` 一致并严格按厂商去重只计 1 次）；新增 8 项离线单测 `tests/test_run_stage4_compat.py` 并在 `ci.yml` 增加 dry-run 冒烟。③ **修复 `sync_doc_numbers.py` 合规表尾换行吞没 bug**：收紧 `_CASE_TABLE_RE` 并恢复 `docs/contest-compliance.md` 表格后空行，新增回归测试。④ **现行赛事文档全面收口**：刷新 `docs/contest-compliance.md`、`docs/submission-intro.md`、`docs/goal-alignment.md`、`docs/optimization-plan-2027-02-10.md`、`docs/ci-gate.md`、`docs/try-it-task-card.md` 与 `README.en.md`（保留历史快照不动）；`reusable-gate.yml` 固定 `@v0.12.0`。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.11.0 里程碑版：16 案例 / 144 缺陷统一基准、Action/Skill `gate-html` 闭环与 3 分钟离线体验包（2026-12-31）**：① **统一缺陷注入基准扩面至 16 案例 / 144 缺陷（100% 检出、0 误报）**：新增 `crystal-guard-min`、`diff-pair-min`、`hv-creepage-min`、`led-matrix-min`、`mounting-holes-m3`、`qfn-fanout-min`、`smt-fiducial-min` 7 个最小夹具（各含 1 对照 + 2 手术级缺陷，共 +14 缺陷；`DP01`/`LM01`/`LM02` 如实标注为修改变体 `runtime/evidence.json` 模拟异常运行时读数），实测 **`cases=16, injected=144, detected=144, expected=168/168, unv=0, false_alarm_cases=0`**。② **GitHub Action / 可复用工作流 / CI 闭环**：`action.yml` 与 `tools/github_action.py` 新增 `gate-html` 输入与输出；`reusable-gate.yml` 支持 `html-report` / `gate-html` 并上传产物；`ci.yml` 新增 `plan_stage4_compat.py --check` 守卫并在 `CI gate smoke` 中验证 `--html artifacts/gate.html`。③ **Skill 预检脚本增量 HTML**：`skill/assertboard/scripts/preflight.py` 新增 `--report-json`、`--since`、`--fail-on` 与 `--diff-html`，支持宿主 Agent 一键产出当前验收与改版增量 HTML。④ **评委与社区 3 分钟离线体验包**：新增 `tools/try_demo.py`（一键生成总览页 `index.html` 与 4 份交互式 HTML 报告，零外部依赖/零 CDN）与 [`docs/try-it-task-card.md`](docs/try-it-task-card.md) 统一体验任务卡。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.10.0 里程碑版：交互式 `diff/gate --html`、9 案例/130 缺陷统一基准、阶段 4 16 厂商兼容性规划与 CLI 4.1.128 兼容（2026-12-31）**：① **交互式 HTML 报告全面升级**：`run --html` 新增「离线快照证据摘要」卡片（供应/手册额定与 PDF SHA/SPICE 工作点）、覆铜（`layer-pours`）与丝印（`layer-silk`）独立图层开关及运行时取证来源条；新增 `assertboard diff --html` 与 `assertboard gate --html`（含单报告与 `--since` 增量双模式、8 项 KPI 筛选、关键词检索、打印/导出 PDF 排版、XSS 转义与输出路径防覆盖）。② **统一缺陷注入基准扩面（7 → 9 案例，105 → 130 缺陷）**：并入 `power-snapshot-min`（`P00` 对照 + `P01–P08` 覆盖供应/降额/热余量/SPICE）与 `schematic-blocks-min`（`S00` 对照 + `S01–S04/S06–S18` 覆盖 17 类原理图域；`X-SCH-5` 因已锁定断言集仅声明单轨如实跳过并注明），实测 **130/130 检出、153/153 预期命中、0 UNVERIFIABLE、0 误报**。③ **阶段 4 离线准备工具**：新增零依赖 `tools/plan_stage4_compat.py`（含 `--check` 防漂移）生成 [`docs/stage4-compat-plan.md`](docs/stage4-compat-plan.md)，把剩余 49 类非 5 厂商断言收敛为 **10 个最小批次（基础 74 次 / 最坏 148 次调用）**，并列出全部 **16 家已注册厂商**同版本×同样例兼容性验证清单。④ **JLCEDA CLI 4.1.128 兼容与话题规范同步**：核实原生工程在 CLI 4.1.128 lenient 模式下报字段级 `SCHEMA_TYPE` 错误时引擎诚实返回 `UNVERIFIABLE`，同步 `TestRealCli` 校验双侧计数（本机 **40/40 全绿**）；README 补充无空格官方可跳转话题 `#嘉立创EDAAI生态热身赛` 并刷新 `docs/contest-compliance.md` 与 `docs/optimization-plan-2027-02-10.md`。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.287 共享几何/连通性/圆弧溢出与 NaN 吞没加固、只读 MCP 扩至 13 工具与文档修复同步（2026-12-31）**：① `connectivity.py`、`geometry.py` 与 `pcb.py`（`PcbArc`）统一在入口、旋转/插值与归约循环校验有限性：±1e308 极端坐标与 NaN/inf 不再被 `min(...)` 吞没或返回 `inf`，统一显式返回 `NaN` / `[]`；`sample_arc_segments` 在计算采样步数前先校验 `max_step_deg`；`PcbArc.midpoint_mil` 改用 `x1/2 + x2/2` 防止求和溢出（19 个案例基线判定零变化）。② `mcp/assertboard_mcp.py` 新增 `check_intent_coverage` 与 `check_environment`（默认 `check_eda=false` 离线且绝不泄露 API 密钥），只读工具由 **11 → 13 个**，维持零外部模型调用与零工程写回约束。③ 修复 `CHANGELOG.md` 历史条目中 1 处误入的 NUL 字节（避免 Git 误判为二进制），同步 `skill/assertboard/SKILL.md`、`docs/ci-gate.md`、`docs/goal-alignment.md`、`docs/contest-compliance.md`（19 个案例）与 `README.en.md`。详见 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.286 位号丝印文字模型补齐与冲突标记复合句式去误报（2026-12-28）**：针对全量历史盲审「引擎 PASS 但模型集体 FAIL」信号复盘源码与原始 `.epcb2`——① `eight-layer-hs` 位号在源文件中以 `ATTR(key="Designator", valueVisible=true, layerId=3/4)` 存在，是真实丝印层文字油墨；此前 `load_pcb` 只写入 `comp.designator_visible` 而未纳入 `board.silk_marks`，导致摘要 4.10 只看到 `"1"` 等文字、看不到 `"J1"`/`"U1"` 位号文字，使历史 3 家模型一致误判 `EL-18` 缺位号丝印（与引擎 PASS 冲突）。现把可见位号 `ATTR` 纳入 `silk_marks` 与 4.10（`string[位号]`，附 `fontSize`/`origin`/`angle`，坐标取板坐标绝对值不二次变换），并在 `pcb_silkscreen_pin1_marker` 中排除位号文字冒充 1 脚极性标记；`silkscreen_over_pad` 亦将其视为真实丝印文字。19 个案例基线零翻转，17 个盲审摘要仍全部 <120,000 字符且无泄露。② `detect_reason_conflict` 在 FAIL 侧原把「局部满足但整体违反」与「全称否定」误判为理由支持 PASS（如「并非…均满足」「板边条件虽满足，但净空条件已被违反」）；现对这两类句式不再误标，而 `PASS` 写「被违反」、`FAIL` 写「故断言成立」等真矛盾全部保留。历史两轮归档重算 4 条误报全消、3 条真矛盾全留；本轮 48 槽位 `reason_conflict` 与检测器 48/48 一致（仅 1 条边缘人工复核提示，不改结论）。③ 对上一轮全部 11 条候选 + `EL-18`（共 6 案例 12 条 × 4 厂商 = 48 槽位，预检 4/4，最终 48/48 `ok=true`）重跑 4 厂商真盲审：`EL-18` 由历史 3 家全 FAIL 变为 **4/4 全票 PASS**（模型理由直接引用 `comp_j1_des` 等 `string[位号]` 行）；同口径 11 条模型 `PASS` **32→34**、`UNVERIFIABLE` **5→4**、`FAIL` **7→6**（4/4 全票候选 **5→4**：4 条保持全票，`X-DFM-3` 因 MM 提出字符串字形外接框边界问题转 3/4，原样保留不回改）；全部 12 条合计模型 `PASS` **38/48**、`UNVERIFIABLE` **4/48**、`FAIL` **6/48**，覆盖矩阵保持 144/144 `covered`。全仓回归 1798 → **1808** 项（69 → 70 个测试文件）。详见 [复测报告](docs/crosscheck-runs/blind-silk-designator-4vendor-2026-12-28/README.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.285 真实铺铜几何与立碑假 PASS 闭环、意图摘录与盲审定向事实补齐（2026-12-28）**：针对上一轮盲审剩余非全票 PASS 理由继续交叉核查源码、`.epcb2` 与 `.esch2`——① `pcb_creepage_hv_clearance` 原漏查 `POURED` 铺铜实际铜皮；新增 L/A/C 解析边界基元上线段（含显式二次求交防漏横穿点）/旋转矩形/铺铜孤岛到铺铜铜皮的精确距离，按共享铜层补查铺铜-离散与铺铜-铺铜净距，内孔挖空区精确计算，缺填充/轮廓异常判 UNVERIFIABLE。② `pcb_tombstone_pad_symmetry` 原对无直连走线焊盘（如 `dfm-prod-min` 的 `C1.2` 仅靠铺铜连接）静默 `continue` 再拿其余阻容凑 PASS；现如实列入未核对清单，无其他违规判 UNVERIFIABLE、已有超比例违规仍优先 FAIL，`X-DFM-6` 由假 PASS 诚实转 UNVERIFIABLE（`dfm-prod-min` 基线 70 = **66 PASS / 0 FAIL / 4 UNVERIFIABLE**，37/37 缺陷注入与统一基准 105/105、126/126 保持全过）。③ `pcb_slot_and_board_cutout_clearance` 焊盘改精确旋转矩形距离（消除细长焊盘外接圆假违规）并补查铜圆弧段；核对 `intent.md` §9 确认槽区对象为「焊盘、过孔与走线」，不强行混入铺铜。④ `extract_intent_excerpt` 原漏 `§7`/`第 N 节` 引用（77/241 条空摘录）且不读 `selection.md`；现支持节号、点名 `.md` 分段引用（白名单防路径穿越）与下级子章节。盲审摘要新增 1.4 符号 Pin Number/Pin Name 对照（`.esch2` 符号属性解析入 `SchComponent.pin_names`）、4.16 同面器件焊盘外包络 AABB 净距、4.17 同网走线交汇出射内夹角、4.18 丝印油墨边到贴片焊盘铜边最小净距、4.19 铺铜实际铜皮同层异网净距与网络铜层分布，并在 4.4 注明包络非实心铜。对上一轮未获 4/4 全票 PASS 的全部 **11 条候选**重跑 4 厂商真盲审（44/44 槽位 `ok=true`，不含欠费 zeoapi）：模型 PASS **26→32**、`UNVERIFIABLE` **11→5**（−54.55%）、`FAIL` **7→7**（`X-DFM-14` 模型 FAIL 1→0、`X-MH-1` 1→2，逐条独立核查为对象范围/量词/规则 5 语义分歧，原样保留不改写），4/4 全票 PASS 候选 **0→5**（`X-DFM-3`、`X-DFM-5`、`X-DFM-7`、`X-HV-1`、`X-LDO-9`）。全仓回归 1780 → **1798**（68 → 69 个测试文件）。详见 [复测报告](docs/crosscheck-runs/blind-pour-pin-facts-4vendor-2026-12-28/README.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.284 丝印油墨/铺铜几何真实建模与摘要定向事实补齐（2026-12-28）**：针对上一轮盲审剩余非全票 PASS 理由交叉核查源码与原始 `.epcb2`——① 丝印评估原按中心线算压盘且摘要误写「未提供线宽」，`POLY` 圆弧/`CIRCLE` 解析失真；本轮解析真实 `width`/`strokeWidth` 与闭合属性（首尾点显式重复才闭合，开放折线/单段圆弧拐角不补假弦，补全 `R`/`CIRCLE`/`ARC` 几何），`silkscreen_over_pad`/`silkscreen_over_via` 改计油墨半宽、缺宽判 UNVERIFIABLE。② 安装孔净空原只查器件/走线/过孔、漏查非豁免铺铜实际铜皮；新增 `POURED` L/A/C 解析基元精确点距与包络计算（内孔挖空区返回正距离），非豁免铺铜实际铜皮侵入判 FAIL、缺填充判 UNVERIFIABLE。③ 盲审摘要补 4.1 `footprint_uuid` 映射、4.4 覆铜孤岛/精确包络/大钻孔孔心到实际铜边距离、4.10 真实丝印 `width`、4.14 异网焊盘-焊盘净距、4.15 按网络对最小铜净距，以及器件属性表 `production.sch.table` 与系统库 `Supplier Footprint` 等 `otherProperty` 明细。对上一轮未获 4/4 全票 PASS 的全部 14 条候选重跑 4 厂商真盲审（56/56 槽位 `ok=true`，不含欠费 zeoapi）：模型 PASS **36→38**、`UNVERIFIABLE` **16→11**（−31.25%）、`FAIL` **4→7**（逐条独立核查确认新增 FAIL 均为模型把包络当实心铜、把 45° 行进转角当内夹角、忽略「非 GND」豁免或原有「任一」量词歧义，原样保留不改写），4/4 全票 PASS 候选 **0→3**（`X-BREATH-6`、`X-LDO-8`、`X-DFM-9`）。全仓回归 1767 → **1780**（67 → 68 个测试文件）。详见 [复测报告](docs/crosscheck-runs/blind-geom-facts-4vendor-2026-12-28/README.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.283 运行时事实摘要增强与安装孔板外假 PASS 闭环（2026-12-28）**：第七轮 5 厂商盲审暴露两个真实根因——① 盲审摘要只扫本地 `export/` 目录，漏渲染引擎实际使用的 `runtime/evidence.json` 与 `format-validation.json` 归档事实，误写「未导出 BOM/Gerber」「未提供 ERC/DRC」，导致 8 条候选被 4~5 家模型一致判 `UNVERIFIABLE`、2 条被判全票 `FAIL`；② `pcb_mounting_hole_clearance` 只算孔心到板边线段距离，未做板内多边形包含判定，`mounting-holes-m3` 的 H2 被构建脚本写在板外 61 mm（`(3600,200)` mil）反而「距板边 61 mm ≥3 mm」假 PASS（被 5 家盲审全票抓出）。本轮新增 `src/assertboard/evidence/runtime_digest.py` 渲染运行时生产文件字节数/BOM 数量、叠层厚度（含 mil→mm 换算）、DRC/ERC 原始门禁布尔与分组计数、系统库命中编号清单与 `format validate` sha256 核对事实，并精确修正第 6 节缺失项；安装孔评估器补 `_point_in_polygon`（板外净距记负），H1/H2 移至板内中心对称干净坐标 `(160,625)`/`(1021,625)` mil。用新摘要与修复后案例对原「4 家未全票 PASS」的 24 条候选重跑 4 厂商真实盲审（96/96 槽位 `ok=true`，不含欠费 zeoapi）：模型判 PASS **29→76**、`UNVERIFIABLE` **55→16**（−71%）、`FAIL` **12→4**（−67%），4/4 全票 PASS 候选 **0→10 条**（含 `X-MH-1` 由 4×FAIL 变为 3 PASS+1 UNV、0 FAIL），记录与摘要哈希可 clone 后独立重算。全仓回归测试 1758 → **1767**。详见 [复测报告](docs/crosscheck-runs/blind-rt-digest-4vendor-2026-12-28/README.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.282 阶段 4 真实盲审扩面并入：144/144 类断言全部达到盲审 `covered`（2026-12-27）**：执行既定阶段 4 统一 API 检验（[`docs/api-verification-plan.md`](docs/api-verification-plan.md)），将 `candidates.json` 暂存的 **75 条可追溯候选断言**（覆盖此前全部 65 个 `no_local_case` kind，逐条追溯到各案例 `intent.md`/`selection.md`）正式并入 14 个案例的 `assertions.json`，案例总数仍为 **19**、全仓回归测试 1754 → **1758**。真实盲审 5 厂商共 351/375 槽位 `ok=true`：DeepSeek、MiniMax、Moonshot、Gemini 四家各 **75/75** 全成功，`zeoapi/gpt-6.2-astra` 完成 **51/75** 后账户预扣余额耗尽（真实 HTTP 403 `insufficient_user_quota` 原样留痕）；记录审计器与合并器新增可选 `--min-reviewers` 法定人数参数（**默认严格全员模式完全不变**），在显式 `--min-reviewers 4` 法定人数门禁与 `--verify-digest` 摘要重算全过后并入，24 个未完成槽位与 `strict all_complete=False` 如实保留。重建覆盖矩阵后 **144/144 类 `covered`（`partial=0`、`missing=0`、`no_local_case=0`）**，其中 94 类达 5 厂商、24 类达 4 厂商、26 类达 3 厂商。75 条候选在引擎端全部 PASS（既有断言判定零漂移），模型盲审一致 31 条、分歧 25 条、槽位不完整 19 条（44 条自动升级人工复核，引擎判定不被模型投票翻转），盲审记录归档于 `docs/crosscheck-runs/expansion-2026-12-27/`，预检归档于 `docs/crosscheck-runs/preflight-2026-12-27.json`。同时针对案例 4 并入后新增类别补齐 `F28–F30` 三个真实注入缺陷（未削弱类别级覆盖守卫），案例 4 注入 27/27 → **30/30** 检出、7 组统一缺陷基准 102/102 → **105/105**（预期断言 122/122 → **126/126**），现行 repair 与统一基准归档同步重算。详见 [`docs/crosscheck-expansion/README.md`](docs/crosscheck-expansion/README.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.281 离线快照盲审证据链与首个快照验收案例、5 厂商真实盲审覆盖（2026-12-27）**：盲审摘要（`build_blind_digest` 主路径与回退路径）在案例根目录存在默认离线快照（`supply-snapshot.json` / `datasheet-snapshot.json` / `spice-operating-point.json`）时自动纳入库存/阶梯单价/生命周期、手册额定与热参数（含规范单位、原文行、`pdf_sha256`）和 SPICE 节点/支路电流事实，并同步更新「未提供的数据」清单（无快照的既有案例摘要逐字节不变、不含判定词与本地路径）；修复 ngspice-41 把数字开头网络名输出为 `V(3v3)` 时节点表被截断漏读的问题（`lookup_signal` 支持 `3v3` 与 `V(3v3)` 互通）。新增第 19 个可运行案例 `power-snapshot-min`（真实 C20917/C6186/C25804 手册 PDF 抽取快照 + 4 份真实 LCSC 商品页供应快照 + 真实 ngspice-41 `.op` 归档），4 类离线快照断言全部通过 5 厂商真实模型 `--blind` 盲审达到 ≥3 家覆盖（`covered` 75 → 79，`no_local_case` 69 → 65），盲审记录归档于 `docs/crosscheck-runs/blind-5vendor-power-snapshot-min/`。详见 [`docs/device-snapshots.md`](docs/device-snapshots.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.280 手册抽取单位安全与封装感知、快照直写闭环（2026-12-27）**：`assertboard datasheet` 新增 `--package`（家族矩阵按封装精确选行，封装专属热阻/注记功耗优先于通用值）、`--snapshot`（直接产出可供断言读取的 `datasheet-snapshot.json`）与 `--merge`（保留其他型号、默认拒绝覆盖已复核的不同数值与冲突字段，冲突字段默认排除）；所有带单位数值统一换算到规范单位（mW→W、mV→V、mA→A），异量纲直接拒抽；`Input Voltage` 等裸标签仅在 Absolute Maximum Ratings 章节内映射为上限；求值端同样做单位换算并校验快照封装与位号网表封装一致（不一致报 UNVERIFIABLE 而非错用额定值）；`doctor` 新增 ngspice 可用性探测。实测 C25804 0603/0402 分别抽出 0.1W/75V 与 0.0625W/50V，C6186 SOT-223 抽出 AMR 15V、90°C/W、1.2W。详见 [`docs/device-snapshots.md`](docs/device-snapshots.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.279 快照生产工具与真实解析器加固（2026-12-27）**：新增 `assertboard supply`（默认离线解析 LCSC 商品页 `__NEXT_DATA__` 生成 `supply-snapshot.json`，联网须显式 `--fetch`，生命周期保守映射、拒绝混算币种与伪造库存、支持 `--merge`）；PDF 抽取器支持 `/ObjStm` 压缩对象流与逐字体 `/Widths`、跳过内嵌图像、拒绝把 `VIN=4.75V` 等测试条件误当最大额定值；修复 ngspice-41 工作点解析把模型参数表误吞进电流表的问题并支持 `v1`↔`v1#branch` 互通；新增 `release.yml` 自动构建 wheel/sdist 并附到 GitHub Release（可直接 `pip` 安装 Release wheel，无需 PyPI）。详见 [`docs/device-snapshots.md`](docs/device-snapshots.md)、[`docs/ci-gate.md`](docs/ci-gate.md) 第 9 节与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.9.278 器件离线快照、GitHub 生态与 MCP 补全（2026-12-26）**：新增 4 类离线快照断言——`lcsc_supply_status`（按 `supply-snapshot.json` 判定贴片库存/价格/EOL 生命周期，把「贴片库有货」从 UNVERIFIABLE 变为可判定）、`component_derating`、`thermal_margin`、`spice_operating_point`；新增 `assertboard datasheet <pdf>` 与 `assertboard spice <file>` 离线解析；MCP 增加 `diff_reports` / `gate_report` / `suggest_assertions`（共 11 个只读工具）；新增可复用工作流 [`.github/workflows/reusable-gate.yml`](.github/workflows/reusable-gate.yml) 与 pre-commit 钩子 [`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml)；GitHub Action 支持 sticky PR 评论并随 `v0.9.278` 发布（文档引用固定到该 tag）。详见 [`docs/device-snapshots.md`](docs/device-snapshots.md) 与 [CHANGELOG.md](CHANGELOG.md)。
- **v0.7.80 报告条目严格校验（2026-12-20）**：`load_report` 与 MCP 基线报告入口统一校验 `results[i]` 必须为对象且 `id`/`verdict` 为字符串，畸形报告在 diff/gate/MCP 中返回可读错误而非崩溃（1162 tests）。
- **v0.7.79 format-check 报告原子写入（2026-12-20）**：`format-check --json` 改为原子写入并允许覆盖旧报告，写失败明确报错返回 2，不再误报为校验 `unavailable`（1160 tests）。
- **v0.7.78 原子写入保留文件权限（2026-12-20）**：覆盖已有文件前恢复其原权限位，避免 POSIX 下共享文档/报告被静默收紧为 `0600`（1158 tests）。
- **v0.7.77 补齐其余原子落盘（2026-12-20）**：`diff`、扩面校验/合并临时文件、缺陷注入 XLSX/Gerber 压缩包改为 `flush + fsync` 后替换，失败保留原件并清理 `.tmp`（1157 tests）。
- **v0.7.76 原子写入增加 fsync（2026-12-20）**：全部原子写入辅助函数在替换前执行 `flush + fsync`，提升断电/崩溃后的落盘可靠性（1155 tests）。
- **v0.7.75 缺陷注入与本地校验原子写入（2026-12-20）**：`inject.py` 全部缺陷变体文件改写与 `verify_local_cases.py` JSON 输出改为原子写出（1154 tests）。
- **v0.7.74 盲评包与修复副本原子写入（2026-12-20）**：盲评包各文件、修复副本网表、质量评测断言文件统一原子写出（1153 tests）。
- **v0.7.73 技能脚本与基准归档原子写入（2026-12-20）**：`preflight.py`、`repair_preview.py`、`run_defect_benchmark.py` 输出统一原子写出（1151 tests）。
- **v0.7.72 运行时证据归档原子写入（2026-12-20）**：运行时审计记录、探针脚本、`evidence.json` 与格式校验归档均原子写出（1150 tests）。
- **v0.7.71 文档基线与覆盖台账原子写入（2026-12-20）**：`sync_doc_numbers.py` 与 `build_crosscheck_coverage.py` 的输出改为原子写入（1148 tests）。
- **v0.7.70 修复确认留证原子写入（2026-12-20）**：`repair_source` 的修复脚本、确认审计 JSON 与副本网表改用原子写入（1147 tests）。
- **v0.7.69 handoff 交付物原子写入（2026-12-20）**：handoff 的 JSON、report.md/html、diff.md 全部原子写出（1146 tests）。
- **v0.7.68 候选校验基础断言集容错（2026-12-20）**：基础 `assertions.json` 损坏、非对象或 `assertions` 非数组时返回明确校验错误而非崩溃（1145 tests）。
- **v0.7.67 其余 CLI 报告统一原子写入（2026-12-19）**：`intent-coverage`、`inject`、`quality`、`repair`、`generate` 输出全部改为原子写出（1144 tests）。
- **v0.7.66 增量/门禁 CI 输出原子写入（2026-12-19）**：`diff`/`gate` 写 JSON/Markdown/SARIF/JUnit 改为原子写出（1143 tests）。
- **v0.7.65 主 CLI 报告原子写入（2026-12-19）**：`run --json/--md/--html` 与 `suggest --json/--md` 改用原子写出，写出失败保留旧报告并清理临时文件（1142 tests）。
- **v0.7.64 暂存两阶段构造（2026-12-19）**：`check_crosscheck_expansion.py --stage-dir` 先在内存构造全部 14 个合并断言集，任一案例构造失败不触碰目标目录，最后写 manifest（1141 tests）。
- **v0.7.63 合并失败清理临时文件（2026-12-19）**：`merge_expansion_candidates.py` 写入前先登记 `.merge.tmp`，哈希/引擎校验失败也会清理临时文件且不改原 `assertions.json`（1140 tests）。
- **v0.7.62 阶段 4 校验/合并报告原子写入（2026-12-19）**：`check_expansion_records.py --json` 与 `merge_expansion_candidates.py --json` 改用同目录临时文件 + 原子替换，报告写出中断不再破坏旧报告（1139 tests）。
- **v0.7.61 预演失败拒绝暂存（2026-12-19）**：`check_crosscheck_expansion.py --stage-dir` 先确认 `summary.all_ok` 再写暂存断言集与 manifest；候选离线引擎预演失败时不再落盘一份看似可用的暂存集后才返回失败（1138 tests）。
- **v0.7.60 续跑 blind 字段严格布尔校验（2026-12-19）**：`crosscheck --resume` 要求旧 study 的 `blind` 必须是真实布尔值且与本次一致，拒绝 `0`/字符串等经 `bool()` 隐式转真值混过校验（1137 tests）。
- **v0.7.59 扩面暂存与归档原子写入（2026-12-19）**：`check_crosscheck_expansion.py` 的暂存断言集、`manifest.json`、`verification.json` 改为原子替换写入；`--check` 遇到坏归档给出明确 FAIL 而不是崩溃（1137 tests）。
- **v0.7.58 阶段 4 证据输出原子写入（2026-12-19）**：`probe-reviewers --json`、`crosscheck --json/--md` 与 `--record` 改为同目录临时文件 + 原子替换，写入中断不再截断旧 study/记录/预检归档，失败时清理临时文件（1136 tests）。
- **v0.7.57 断点续跑非法结论拒绝（2026-12-19）**：`crosscheck --resume` 对 `ok=true` 但 `verdict` 不在 PASS/FAIL/UNVERIFIABLE 的旧复核拒绝复用并抛明确错误，防止被篡改的旧结论混入新研究（1134 tests）。
- **v0.7.56 断点续跑畸形旧记录校验（2026-12-19）**：`run_crosscheck` 对续跑文件坏编码、非法 `real_model_calls`、非数组 `items`/`reviews`、非对象条目、无法解析的复核字段与缺失 reviewer 统一抛明确 `CrosscheckError`，不再崩溃或静默跳过（1134 tests）。
- **v0.7.55 案例名路径穿越防护（2026-12-19）**：`check_expansion_records.py` 与 `check_crosscheck_expansion.py` 拒绝含 `/`、`\` 或为 `.`/`..` 的案例名，防止 manifest/候选目标越出 `cases/` 目录读取或写入（1133 tests）。
- **v0.7.54 缺陷基准归档自洽校验（2026-12-19）**：`check_defect_benchmark.py` 增加 `case_count` 校验、汇总/明细重复及缺失案例检查、`results` 必须为对象数组，并容错归档坏编码/非对象顶层，堵住缺失明细或畸形 results 静默通过（1133 tests）。
- **v0.7.53 扩面候选清单结构校验（2026-12-19）**：`check_crosscheck_expansion.py` 静态校验阶段拒绝重复案例目标和畸形条目（非对象 target/assertion、非字符串或空白的 case/id/kind/source），坏候选档案给出可读错误而非崩溃或在暂存时互相覆盖（1132 tests）。
- **v0.7.52 非法编码与读取失败容错（2026-12-19）**：`check_expansion_records.py` 与 `build_crosscheck_coverage.py` 读取 manifest、暂存断言集、预检归档、盲审记录和覆盖台账时同时捕获 `UnicodeDecodeError`/`OSError`，坏编码或截断文件现在报明确校验错误或在扫描时安全跳过，不再使离线门禁崩溃（1131 tests）。
- **v0.7.51 暂存案例名与断言集路径校验（2026-12-19）**：`check_expansion_records.py` 要求 `case` 与 `assertions_file` 为非空字符串，拒绝 `assertions_file` 越出 manifest 目录或两个案例指向同一暂存断言文件（1130 tests）。
- **v0.7.50 复核 ID 类型与规格指纹范围校验（2026-12-19）**：`check_expansion_records.py` 要求 `reviewed_ids` 每项必须是字符串（不再隐式整数转字符串），并拒绝 `assertion_specs_sha256` 含 manifest 候选范围之外的 ID，避免无关规格指纹混入记录（1129 tests）。
- **v0.7.49 覆盖矩阵调用统计健壮性（2026-12-19）**：`build_crosscheck_coverage.py` 只统计 `mode=live`、`blind=true`（严格布尔）且调用字段合法、无错误/跳过/配额不足的成功盲审记录；畸形记录（含不可哈希的 `assertion_id`）不再导致矩阵构建崩溃或被误计为覆盖证据（1128 tests）。
- **v0.7.48 暂存清单字段严格校验（2026-12-19）**：`check_expansion_records.py` 拒绝 manifest 中重复复核员、`厂商/模型` 空段、非字符串或空白 `candidate_ids`，以及类型错误或空白的 `source_candidates`，避免重复复核员扭曲预检覆盖率与调用预算（1127 tests）。
- **v0.7.47 盲审记录汇总与真实调用数一致性校验（2026-12-19）**：`check_expansion_records.py` 强制记录包含 `summary`（`reviewed`、各结论计数之和、`suspect_flagged` 边界、`escalated` 上限）和整数 `real_model_calls`；逐条 `calls` 校验 `attempts` / `reused` 类型，并要求 `real_model_calls` 等于未复用条目的 `attempts` 总和，防止续跑记录高报或漏报真实 API 调用（1126 tests）。
- **v0.7.46 合并落盘自检与文件哈希（2026-12-19）**：`merge_expansion_candidates.py` 在 dry-run 阶段也给出计划写入后的 `sha256_after`，落盘前核对临时文件 sha256、经断言引擎加载且断言 ID 序列一致，原子替换后再复核最终文件 sha256，报告记录 `sha256_before` / `sha256_after` 便于审计（1124 tests）。
- **v0.7.45 暂存候选新鲜度守卫（2026-12-19）**：`check_expansion_records.py` 逐条比对 staged 候选定义与 `manifest.source_candidates` 当前候选档案；staged 之后候选被改或删除时拒绝记录并提示重新 `--stage-dir` 重跑盲审，避免合入过期审过的候选（1124 tests）。
- **v0.7.44 暂存清单与预检归档一致性加固（2026-12-19）**：`check_expansion_records.py` 拒绝 manifest 重复案例/跨案例重复候选 ID、核对 `manifest.summary` 计数与调用预算，并要求预检 `results` 为数组、复核员唯一且已知、`probed`/`passed` 与实际条目一致（1123 tests）。
- **v0.7.43 断点续跑拒绝歧义复核记录（2026-12-19）**：`crosscheck --resume` 遇到前次结果中同一「断言 × 复核员」出现多次时直接报错拒绝复用；带 `skipped_reason` 或 `quota_exhausted` 标记的旧记录即使 `ok=true` 也不再复用（1121 tests）。
- **v0.7.42 阶段 4 记录调用位去歧义（2026-12-19）**：`check_expansion_records.py` 不再对重复的「候选 × 复核员」调用位静默取最后一次，改为报告重复调用位、范围外调用、非对象条目、重复/额外复核员以及 `quota_exhausted=true` 调用标记（1120 tests）。
- **v0.7.41 阶段 4 预算表漂移守护（2026-12-19）**：新增离线测试校验 `docs/api-verification-plan.md` 的 5 家复核员表、14 案例预算行与合计（75 / 375 / 750 / 预检 5 / 硬上限 755）与暂存 manifest 完全一致（1118 tests）。
- **v0.7.40 全流程演练升级为带摘要指纹校验（2026-12-19）**：14 案例 / 75 候选演练为每个案例计算真实盲审摘要指纹，并在首次合并与幂等二次合并上启用 `verify_digest=True`，端到端同时验证摘要、提示词指纹、记录绑定与基础断言漂移门禁（1116 tests）。
- **v0.7.39 并入工具支持摘要指纹重算（2026-12-19）**：`merge_expansion_candidates.py --verify-digest` 把摘要指纹重算透传到并入前门禁，最终合并步骤本身也能拒绝过期工程快照生成的记录（1116 tests）。
- **v0.7.38 记录盲审摘要指纹重算（2026-12-19）**：`check_expansion_records.py --verify-digest` 可按当前 `cases/<case>` 工程与 staged 断言重算盲审摘要指纹并与记录比对，捕获“工程快照已变但其他哈希仍看似合法”的记录（1115 tests）。
- **v0.7.37 阶段 4 记录提示词指纹校验（2026-12-19）**：`check_expansion_records.py` 要求记录 `prompt_sha256` 等于当前盲审提示词指纹 `prompt_fingerprint(blind=True)`，防止声明正确版本号却使用不同提示词正文（1114 tests）。
- **v0.7.36 项目简述历史快照标注（2026-12-19）**：`project-brief.md` 的 2026-12-09 段落明确标注为当时数字快照并指向最新基线，最新 EDA 复核日期同步为 2026-12-19。
- **v0.7.35 记录绑定校验强化（2026-12-19）**：`check_expansion_records.py` 新增校验每条记录的 `assertion_file` 与 manifest 一致、`reviewed_ids` 与 `candidate_ids` 完全一致，堵住记录引用错文件或复核 ID 不符的审计缺口（1113 tests）。
- **v0.7.34 并入前基础断言漂移守卫（2026-12-19）**：staged 生成后若案例基础断言被改动，`merge_expansion_candidates.py` 拒绝并入并提示重新 `--stage-dir`，避免把候选叠到漂移断言集上（1112 tests）。
- **v0.7.33 候选并入改为两阶段落盘（2026-12-19）**：`merge_expansion_candidates.py` 先校验/序列化全部案例，再写临时文件并原子替换；后续案例内容冲突时，先前案例的 `assertions.json` 保持零改动（1111 tests）。
- **v0.7.32 阶段 4 全流程离线演练（2026-12-19）**：新增测试在临时目录完整走通「14 案例 / 75 候选暂存 → 合成 5 家完整记录与预检 → 门禁合并到 `cases` 副本 → 二次执行幂等跳过 75 条」，校验既有断言与顺序不变；真实案例零改动、零 API 调用（1110 tests）。
- **v0.7.31 阶段 4 受门禁的候选并入工具（2026-12-19）**：新增 `tools/merge_expansion_candidates.py`，先复跑记录/预检门禁，不通过拒绝写入；支持 `--dry-run` 预览、幂等跳过、同 ID 内容冲突拒绝覆盖（1109 tests）。
- **v0.7.30 阶段 4 全量 14 案例离线盲审演练（2026-12-19）**：
  - 新增离线演练测试：14 个 staged 合并断言集 × 75 条候选 × 5 家固定复核员全部走通 `run_crosscheck` 盲审夹具通路，校验 `real_model_calls=0`、`assertions_sha256` 与 manifest 一致、摘要指纹与逐条规格指纹非空、75/75 条均为 consensus 且无 failed/incomplete/skipped；在真实 API 窗口前拦截 ID/路径/清单错配（全量 1105 项测试）。
- **v0.7.29 阶段 4 预检归档校验（2026-12-19）**：
  - `tools/check_expansion_records.py` 新增可选 `--preflight <probe-reviewers JSON>`：核对预检版本 `reviewer-probe/1`、总体 `ok=true`、无失败与 `quota_exhausted`，且 manifest 中 5 家复核员在预检结果里全部 `ok=true`；预检未通过时拒绝放行记录校验（全量 1104 项测试）。
- **v0.7.28 阶段 4 盲审记录可审计与断点续跑规格守卫（2026-12-19）**：
  - **记录强制绑定**：`crosscheck --record` 写入 `digest_sha256`、`assertions_sha256`、`reviewed_ids` 与逐条 `assertion_specs_sha256`；新增只读校验器 `tools/check_expansion_records.py`，逐案例核对 `mode=live`、`blind=true`、提示词版本、摘要指纹、staged 断言集哈希、逐条规格指纹，以及全部候选 × 5 家复核员均有合法 `ok=true` 结论。
  - **断点续跑不再误复用**：`--resume` 逐条比对断言规格指纹，同 ID 但描述/参数/来源已变（或旧版无指纹）的复核位重新调用并计入 `resume.stale_spec_skipped`；新增 7 项离线单测，全量 1103 项测试。
- **v0.7.27 阶段 4 分阶段断言集离线集成守卫（2026-12-19）**：
  - 新增集成测试验证 14 个 staged 合并断言集全部可构造盲审摘要，并以 fixture 走通 `crosscheck --assertions <staged> --ids X-FID-1 --blind` 通路（离线、零真实 API 调用）。
  - 固化 [`docs/api-verification-plan.md`](docs/api-verification-plan.md) 中 staged 断言集与 `--assertions` / `--ids` 命令的兼容性，全量 1096 项测试。
- **v0.7.26 统一 API 检验准备：分案例断言集与执行手册（2026-12-18）**：
  - **分案例断言集**：`tools/check_crosscheck_expansion.py --stage-dir .verify/crosscheck-stage` 离线生成 14 个案例的「既有断言 + 候选断言」合并文件与 `manifest.json`（候选 ID、sha256、预算），不改动 `cases/*/assertions.json`，供阶段 4 用 `crosscheck --assertions` 直接引用。
  - **执行手册与预算表**：新增 [`docs/api-verification-plan.md`](docs/api-verification-plan.md)，固化 5 家复核员、75 条候选 × 5 = 375 次基础调用、含矛盾复核最坏 750 次、预检 5 次的预算，以及 `probe-reviewers` / `crosscheck --max-calls` / `--resume` 命令模板与异常处理；新增 2 项离线单测（共 1095 项测试）。
- **v0.7.25 文档子系统数字守护补齐（2026-12-18）**：
  - **新增基线实算字段**：`sync_doc_numbers.py` 计算 `pcb_kinds`、`location_tests`、`crosscheck_tests`、`crosscheck_guard_tests`，并校验/同步 README 的「N 类 PCB 断言」「定位失败不改变判定（N 项测试）」「三条硬规则 + N 项测试（A + B）」三处现状数字。
  - **修正已漂移数字**：PCB 断言 `9 → 69` 类，定位测试 `20 → 21` 项，交叉验证与守护测试 `112（60 + 52）→ 134（82 + 52）` 项；新增过期数字回归测试（共 1093 项测试）。
- **v0.7.24 扩面候选证据非真空守护（2026-12-18）**：
  - **证据量化门禁**：`tools/check_crosscheck_expansion.py` 要求 75 条暂存候选的 PASS 证据必须含实测量化信息（至少一个数字，`all_evidence_substantive`），防止空泛 PASS 证据掩盖未实际检查；`net_forbidden_members` 证据加细为“核对禁止成员 N 个（目标网络现有 M 个引脚）”，重生成 `verification.json`。
  - 新增守护单测（共 1092 项测试）。
- **v0.7.23 MCP `run_acceptance` 支持基线增量门禁（2026-12-18）**：
  - 传入可选 `since_report`（旧版 `assertboard run --json` 报告路径）与 `fail_on`（`new-fail` / `new-fail-or-unverifiable` / `any-fail`），返回 `baseline_comparison`（新旧投板结论、增量汇总、`gate.passed`、新引入 FAIL、仍存在、新 UNV、已修复与已可判定项）和 `gate_exit_code_would_be`。
  - 基线文件缺失、JSON 损坏或策略非法均返回可读的 MCP `isError`；新增 3 项测试覆盖一致基线放行、干净基线回归阻断与错误输入（共 1091 项测试）。
- **v0.7.22 MCP `run_acceptance` 返回投板结论与可判定率（2026-12-18）**：
  - **宿主 Agent 直接拿到能否投板**：`run_acceptance` 返回体新增 `release`（`PASS` / `CONDITIONAL` / `NO_GO`、标签、原因、阻断/条件项 ID、严重度计数）与 `decidability`（可判定率及 UNVERIFIABLE 原因码分布），并在案例使用运行时证据时透传 `runtime_provenance`。
  - **回归覆盖**：`breath-led` 断言 `NO_GO` 与阻断项、`i2c-pullup-min` 断言 `CONDITIONAL`、`six-layer-hs` 断言运行时来源透传（共 1088 项测试）。
- **v0.7.21 文档数字守卫扩展到验收表/提交检查/格式校验（2026-12-18）**：
  - **自动校验范围扩大**：`tools/sync_doc_numbers.py` 除基线块与四份现状文档外，现同时校验并自动同步 README 验收表的「全仓回归 N 项全绿」、`docs/goal-alignment.md` 的 `check_submission.py` 静态/全量项数、`docs/project-brief.md` 的 `format validate（N/N 测试）`；基线新增 `format_tests` / `submission_static` / `submission_full` 三个实算字段。
  - **修复过时数字**：README 验收表 1084 → 1087（同步后最新测试数），目标对齐 33/33 → 静态 24/24、全量 42/42，项目简述格式校验 28/28 → 33/33；新增 2 项过期数字检出回归测试（共 1087 项测试）。
- **v0.7.20 断言 PASS/FAIL 双向覆盖守护（2026-12-18）**：
  - **双向覆盖门禁**：`tools/check_kind_test_coverage.py` 除确认 144 类断言均被真实求值外，还要求除纯人工判定的 `manual_confirm` 外每类都至少被测试求值出一次 PASS 和一次 FAIL，防止“只会通过/只会失败”的空断言。
  - **补齐测试**：为 `battery_charger_safety_network`（PROG 超窗 + TEMP 悬空）、`i2c_pullup_bus_integrity`（缺上拉 + 阻值不对称）、`pcb_pad_to_pad_clearance`（净距不足）补负例，为 `pcb_layer_copper_usage_balance` 补均衡正例；新增归档证据在有无 CLI 时完全一致的回归测试（1085 tests）。
- **v0.7.19 归档证据 CI 确定性修复（2026-12-18）**：
  - **归档优先**：`pcb_format_crosscheck` 在案例附带 PCB sha256 一致的 `runtime/format-validation.json` 时优先使用归档官方结果（本地与无 CLI 的 CI 证据文本完全一致），无归档时才现场调用 `lceda-pro`；修复 v0.7.18 CI 的 `test_verification_archive_matches_current_runs` 失败并恢复全绿。
- **v0.7.18 官方格式校验归档回退与盲审扩面第十二批（最后 1 个缺口收口，2026-12-18）**：
  - **归档回退**：`pcb_format_crosscheck` 在无 `lceda-pro` 的环境（如 CI）可读取 `runtime/format-validation.json` 中的官方 `format validate` 结果，但必须先核对当前 PCB sha256 与归档一致；证据明确标注「归档官方 format validate」。生成工具 `tools/build_format_validation_archive.py`；`dfm-prod-min` 归档记录 703 / 文档 13 / PCB 文档记录 273 / error 0 / warning 5。归档缺失、损坏或哈希不符仍为 `UNVERIFIABLE`。
  - **`docs/crosscheck-expansion/`**：`dfm-prod-min/intent.md` 增补 §10 解析器结构性计数验收口径并暂存 `X-DFM-16`（`pcb_format_crosscheck`）。暂存累计 **75 条 / 14 案例 / 65 个缺口 kind**（65 → 0 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.17 第 17/18 个案例与盲审扩面第十一批（运行时 LCSC / 底层覆铜 / 差分等长 / LED 矩阵，2026-12-18）**：
  - **第 17 个案例 `diff-pair-min`**：由 `dfm-prod-min` PCB 在左侧空区确定性追加两对差分焊盘并布线，生成脚本 `tools/build_diff_pair_case.py`；`intent.md「等长要求」`要求 `DIFF_SDA_SCL` 正线（J1:2→U1:5）与负线（J1:3→U1:6）最短导线长度差 <=4.0 mm（实测约 3.566 mm），基础断言 `pcb_board_size` PASS。
  - **第 18 个案例 `led-matrix-min`**：由 `breath-led` 扩展，在原理图空白区确定性追加 8×32=256 颗 LED（`LED1`–`LED256`，1 脚 A 接 `ROW0`–`ROW7`、2 脚 K 接 `COL0`–`COL31`），导出网表与 BOM 均为 276 器件；重新采运行时证据确认 256 颗 LED 的 512 个引脚网络无缺无重（`leds 256 / bad 0 / cells 256 / dups 0`），基础断言 `pcb_board_size`（40×30 mm）PASS。
  - **`docs/crosscheck-expansion/`**：刷新 `breath-led` 运行时证据并新增 `X-BREATH-5`（`lcsc_coverage`）、`X-BREATH-6`（`runtime_lcsc_reselection`）；新增 `dfm-prod-min` `X-DFM-15`（`pcb_pour_net`）、`diff-pair-min` `X-DIFF-1`（`pcb_diff_pair_skew`）、`led-matrix-min` `X-LED-1`（`led_matrix_connectivity`）。暂存累计 **74 条 / 14 案例 / 64 个缺口 kind**（65 → 1 个待补，仅余 `pcb_format_crosscheck`），全部离线 PASS 且既有断言零变化。
- **v0.7.16 第 16 个案例与盲审扩面第十批（DRC 分组 / 板内开槽 / 高压安规净距，2026-12-18）**：
  - **第 16 个案例 `hv-creepage-min`**：由 `dfm-prod-min` PCB 在右上空区确定性追加 0603 两焊盘占位 `U2`（中心 `(27.0, 17.0) mm`，两焊盘接 `HV_DC` 网络），生成脚本 `tools/build_hv_creepage_case.py`；基础断言 `pcb_board_size` PASS，可构造盲审摘要。
  - **`docs/crosscheck-expansion/`**：`breath-led` 补 2 条运行时 DRC 候选（`pcb_drc_gate`、`pcb_drc_groups`）；`dfm-prod-min/intent.md` 增补 §9 右上铣槽净空口径并暂存 `X-DFM-14`（`pcb_slot_and_board_cutout_clearance`）；`hv-creepage-min` 暂存 `X-HV-1`（`pcb_creepage_hv_clearance`，实测最小铜边净距 7.3118 mm）。暂存累计 **69 条 / 12 案例 / 59 个缺口 kind**（65 → 6 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.15 第 15 个案例与盲审扩面第九批（QFN 扇出过孔，2026-12-18）**：
  - **第 15 个案例 `qfn-fanout-min`**：由 `dfm-prod-min` PCB 在右侧空区确定性追加 8 焊盘 QFN 占位 `U2` 与 2 个扇出过孔（中心距 1.3 mm、孔径 0.3048 mm、外径 0.6096 mm），生成脚本 `tools/build_qfn_fanout_case.py`；基础断言 `pcb_board_size` PASS，可构造盲审摘要。
  - **`docs/crosscheck-expansion/`**：新增 `X-QFN-1`（`pcb_bga_escape_via_pitch`），暂存累计 **65 条 / 11 案例 / 55 个缺口 kind**（65 → 10 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.14 盲审扩面第八批（结构限高，2026-12-18）**：
  - **`dfm-prod-min` §8 结构限高口径**：明确 TOP 主区域（`x=8–30 mm`、`y=0–20 mm`）限高 <=2.0 mm，并给出器件高度表（C1/R1/R2=0.55 mm、U1=1.75 mm、J1=7.00 mm）。
  - **`docs/crosscheck-expansion/`**：新增 `X-DFM-13`（`pcb_component_height_zone`），暂存累计 **64 条 / 10 案例 / 54 个缺口 kind**（65 → 11 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.13 第 14 个案例与盲审扩面第七批（晶振净空，2026-12-18）**：
  - **第 14 个案例 `crystal-guard-min`**：由 `dfm-prod-min` PCB 在左上无走线区确定性追加两焊盘晶振占位 `Y1`（焊盘中心距 2.0 mm），验证焊盘外包络外扩 0.5 mm 内无走线穿越的净空几何语义，生成脚本 `tools/build_crystal_guard_case.py`；基础断言 `pcb_board_size` PASS，可构造盲审摘要。
  - **`docs/crosscheck-expansion/`**：新增 `X-CRY-1`（`pcb_antenna_and_crystal_guard`），暂存累计 **63 条 / 10 案例 / 53 个缺口 kind**（65 → 12 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.12 第 13 个案例与盲审扩面第六批（SMT Mark 点，2026-12-18）**：
  - **第 13 个案例 `smt-fiducial-min`**：由 `dfm-prod-min` PCB 确定性追加 `FID1/FID2/FID3` 三颗 1.0 mm 圆形表贴 Mark 点（距板边 3.5 mm、间距 >=12 mm、非共线），生成脚本 `tools/build_smt_fiducial_case.py`；基础断言 `pcb_board_size` PASS，可构造盲审摘要。
  - **`docs/crosscheck-expansion/`**：新增 `X-FID-1`（`pcb_fiducial_markers_present`），暂存累计 **62 条 / 9 案例 / 52 个缺口 kind**（65 → 13 个待补），全部离线 PASS 且既有断言零变化。
- **v0.7.11 盲审扩面第五批（运行时与盘中孔，2026-12-18）**：
  - **`docs/crosscheck-expansion/`**：新增 8 条可追溯候选（`upstream-rc-filter` 7 条：`runtime_component_count`、`sch_erc_clean`、`pcb_stackup_thickness`、`bom_quantity_matches_components`、`manufacture_files_nonempty`、`key_part_present`；`six-layer-hs` 1 条：`pcb_via_in_pad_check`）；暂存累计 **61 条 / 8 案例 / 51 个缺口 kind**（65 → 14 个待补），全部离线 PASS 且既有断言零变化。
  - 修复 `check_crosscheck_expansion.py` 对案例内相对路径的解析（先仓库根、再案例目录），使 `upstream-rc-filter` 的 `project_dir=project` 等案例内路径可正确预演。
- **v0.7.10 盲审扩面第四批（PCB DFM 几何，2026-12-17）**：
  - **`docs/crosscheck-expansion/`**：新增 12 条可追溯候选（`dfm-prod-min` 10 + `six-layer-hs` 1 + `mounting-holes-m3` 1），覆盖丝印压焊盘、旋转角、Courtyard、立碑对称、锐角酸陷阱、阻焊桥、焊盘净距、外层铜长均衡、IPC-2221 走线载流、去耦电容焊盘距离、高速悬空残桩、安装孔净空共 12 个 PCB `no_local_case` kind；暂存累计 **53 条 / 7 案例 / 44 个缺口 kind**（65 → 21 个待补），全部离线 PASS 且既有断言零变化。
  - 同步在 `dfm-prod-min` 增补 §7 通用 DFM 工艺验收基线、`six-layer-hs` 增补 §4 高速残桩工艺基线、`mounting-holes-m3` 增补螺帽净空口径，使候选参数可逐条回溯该案例 `intent.md`。
- **v0.7.9 原理图覆盖夹具与盲审扩面第三批（2026-12-17）**：
  - **第 12 个案例 `schematic-blocks-min`**：57 器件的纯网表覆盖夹具（`intent.md` 逐模块写明电路要求，不含 PCB/生产文件/运行时取证），把 18 个原理图 `no_local_case` kind（充电管理、DC-DC、电源时序、分压、引脚电压窗口、复位/启动、晶振、SWD、UART、ESD、USB 匹配、CAN 终端、音频耦合、检流、运放反馈、MOSFET 驱动、SPI、SD 上拉）变成可本地复现、可盲审的候选场景；基础断言 `component_count` 离线 PASS。
  - **`docs/crosscheck-expansion/`**：暂存候选累计 **41 条 / 5 案例 / 32 个 `no_local_case` kind**（65 → 33 个待补）；全部离线判定 PASS 且既有断言零变化，统一 API 窗口再并入并补盲审记录。
  - **`tools/check_crosscheck_expansion.py --check`**：静态校验 + 临时并入跑引擎的离线预演守护，已接入 CI；4 项离线测试，未调用真实模型 API。
- **v0.7.8 盲审扩面第二批（2026-12-17）**：`breath-led` 2 条（`usb_cc_and_vbus_protection`、`net_single_pin_orphan_check`）+ `dfm-prod-min` 2 条（`bom_dnp_and_value_sanity`、`pcb_via_to_via_clearance`）；累计 23 条 / 4 案例 / 14 个缺口 kind，全部离线 PASS，暂不并入案例以避免真实盲审前触发 `missing` 门禁。
- **v0.7.6 复核员 API 预检（2026-12-17）**：
  - **`assertboard probe-reviewers --reviewer 厂商/模型 ...`**：正式 5 厂商统一检验前，逐个复核员发 1 条极小请求确认可用性，不重试；输出通过/失败、延迟、token 用量与 `quota_exhausted`（HTTP 402 / `insufficient_quota` / 余额不足），支持 `--timeout` / `--max-tokens` / `--json PATH` / `--quiet`；退出码 0 全通过、1 有失败、2 参数错误。预检允许单个复核员，`crosscheck` 仍强制至少 2 个。9 项离线测试，未调用真实 API。
- **v0.7.5 交叉验证断点续跑与 2027-02-10 优化计划（2026-12-17）**：
  - **`crosscheck --resume <上次 --json>`**：同案例、同提示词指纹、同盲审摘要指纹下，复用既有成功（`ok=true`）复核，只补跑缺失或失败调用位；每条复用结果标记 `reused=true`，`real_model_calls` 只计本次新增，study/记录/报告输出 `resume` 元数据；夹具模式或不兼容续跑文件直接拒绝，避免错误复用。
  - **优化计划**：见 `docs/optimization-plan-2027-02-10.md`（离线稳健性 → 盲审覆盖扩面 → 质量与演示视频 → 2027-02-01~05 统一 5 厂商 API 检验 → 02-06~09 冻结提交，02-10 截止）。
- **v0.7.4 交叉验证预算保护与意图覆盖下钻（2026-12-17）**：
  - **配额熔断**：复核员返回 HTTP 402 / 配额不足时**不再重试**，并在本批后续断言中跳过该复核员的调用位（`skipped_reason=quota_exhausted`、`attempts=0`），报告/记录输出 `quota_circuit_breaker`；避免余额耗尽后仍按 `1+retries` 空烧请求。
  - **调用预算硬上限**：`crosscheck --max-calls N` 对整批真实模型调用（含重试与矛盾复核）设置线程安全上限，耗尽后的调用位直接跳过并记录 `call_budget`（`limit/used/blocked/exhausted`），适合 2027-02-11 统一 API 检验时控制开销。
  - **意图覆盖下钻**：`intent-coverage` 新增 `uncovered_subitems` 逐项行号清单与未覆盖章节的 `suggested_kinds` 确定性补盲建议，Markdown 报告增加未覆盖细项表。
- **v0.7.3 精确几何 / 盲审覆盖 / 100+ 缺陷基准 / 意图覆盖（2026-12-17）**：
  - **精确 PCB 几何**：新增 `evidence/geometry.py`，焊盘按旋转后矩形（解析焊盘旋转角 + 器件角）、走线/圆弧精确求距并支持 `DOT`/`CENT` 圆弧采样；`pcb_track_pad_clearance` 同时核对直线与圆弧，`pcb_via_pad_clearance` 取消轴对齐包围盒预筛。盲审摘要新增 `4.12`（同层异网走线/圆弧–焊盘最小净距，实测 407 对、最小 `0.0361 mm`）与 `4.13`（走线交叉 0 处、最小线间距 `0.1047 mm`），并明确不含覆铜实际铜皮；7 项几何单测。
  - **盲审提示词 /2 与矛盾复核**：payload 附带从 `intent.md` 抽取且过滤判定词的 `intent_excerpt`（仅助理解语义）；`--conflict-recheck`（默认开启）在单家理由与结论自相矛盾时追加一次澄清追问并保留 `conflict_initial`；`dfm-prod-min` 摘要 18,078 字符 / 314 行（sha256 `993997264787542f`）。15 条历史争议项复跑归档 [`docs/crosscheck-runs/v7-5vendor-digest4/`](docs/crosscheck-runs/v7-5vendor-digest4/README.md)：主轮 deepseek 中途 HTTP 402 余额不足如实记为 8 条不完整，4 家补跑后合并 **13/15 一致、2 条升级人工（`C3-1`、`DFM-12`）、引擎零翻转**。
  - **盲审覆盖矩阵（现行 144 类）**：`tools/build_crosscheck_coverage.py` 生成 [`docs/crosscheck-coverage/`](docs/crosscheck-coverage/README.md) 并与 CI `--check` 门禁；对 26 个可补 kind 在 4 个案例用 3 家复核员补 110 次真实调用（归档 [`v7-coverage-gap`](docs/crosscheck-runs/v7-coverage-gap/README.md)，11 条分歧升级人工），台账 **75 covered / 0 partial / 0 missing / 65 no_local_case**。
  - **统一缺陷注入基准 100+**：`inject.py` 新增 `G20–G37` 18 个 DFM 第二形态缺陷，7 个案例合计 **102 个非对照缺陷 102/102 检出、预期断言 122/122 命中、0 次预期 UNVERIFIABLE、对照组 0 误报**（[`docs/defect-injection-unified/`](docs/defect-injection-unified/README.md)，CI 守护 `DEFECT_BENCHMARK_GUARD`）。
  - **运行时取证来源**：`Report.runtime_provenance` / `gate.runtime_provenance` 记录取证来源、工程清单 SHA-256、采集时间、CLI 版本、外部工程 upstream 与降级步骤，报告新增「运行时取证来源」段。
  - **意图 → 断言覆盖评测**：新增 `intent-coverage` 命令与 `generate --coverage-json/--coverage-md`，统计章节覆盖、来源可追溯与表格细项命中；`dfm-prod-min` 手写断言集章节 5/6（83.3%）、可追溯 41/54（75.9%）、细项 7/23（30.4%）。
- **v0.7.1 盲审摘要补全与 live 修复闭环（2026-12-17）**：
  - **盲审工程摘要增强**：摘要新增板框顶点、焊盘几何与钻孔、走线/圆弧长度、过孔接触层、丝印图元、铜图元网络、器件旋转角、BOM DNP、PCB 解析统计与 Gerber 条目字节数；`dfm-prod-min` 摘要由约 7.6k 增至 16705 字符，且不泄露判定/断言编号，新增 4 项专项测试。
  - **15 条盲审分歧项复跑**：新摘要下首轮 75 次真实调用（8 一致 / 6 分歧 / 1 不完整），对超时影响的 `C1-1`、`C2-4` 以 420 秒超时重试取得 5/5 一致 PASS；合并后 **10/15 转为 5/5 一致 PASS、5 条仍分歧升级人工、引擎零翻转**，归档 [`docs/crosscheck-runs/v6-5vendor-digest2/`](docs/crosscheck-runs/v6-5vendor-digest2/README.md)。
  - **live Source API 修复回归刷新运行时证据**：写回副本后、回归前重新采集运行时证据，同时修正 `<case>/project/*.eprj3` 目录解析；真实 `lceda-pro 4.1.128` 复验 `upstream-rc-filter` 返回 `passed / exit 0`（5 PASS/3 FAIL → 7 PASS/1 FAIL，仅剩 `RC-8`），证据归档 [`docs/end-to-end-handoff-live-recheck/`](docs/end-to-end-handoff-live-recheck/README.md)。
- **v0.7.0 现场闭环与可发现性增强（2026-12-17）**：
  - **第 11 个案例 `mounting-holes-m3`**：真实追加 H1/H2 两个独立 M3 安装孔（孔径 3.2 mm）及封装/Device 文档，2 条断言（显式位号 `MH-1` 与无位号前缀扫描 `MH-2`）均 PASS；`tests/test_mounting_holes.py` 6 项正/负例覆盖缺孔、孔径过大/过小、数量不足；`dfm-prod-min` 的 `DFM-08` 仅保留作历史回归并指向新案例。
  - **`led_current_limit_resistor` 判定收紧**：串联电阻另一端网络除该电阻外必须至少还有其它器件引脚，防止单端悬空被真空判 PASS；补单端悬空/正常/GPIO 串联用例，`F27` 注入改为制造单端悬空并复跑 1/1 检出。
  - **`handoff` / `watch` 自动增量门禁**：新增 `--since`、`--fail-on {new-fail,new-fail-or-unverifiable,any-fail}`；自动发现同断言集上一版报告并写出 `diff.json` / `diff.md`，`gate.json` 增加 `incremental` 字段（含相对路径 `baseline_report`）。真实 `lceda-pro 4.1.128` 两版 `watch` 现场闭环归档于 [`docs/end-to-end-handoff-live/`](docs/end-to-end-handoff-live/README.md)（rev-1 5/3/0 → rev-2 7/1/0，自动增量 0 新 FAIL、修复 RC-2/RC-3）。
  - **新 20 类断言 5 厂商盲审**：`dfm-prod-min` 全量 54 条 + `ldo-3v3-min` `D1-11` 共 55 条 × 5 家 = **275 次真实调用，0 失败/不完整**，40 一致 / 15 分歧（全部升级人工，引擎判定零翻转）；归档 [`docs/crosscheck-runs/v6-5vendor/`](docs/crosscheck-runs/v6-5vendor/)。
  - **断言元数据与文档**：`kinds --json` / `--describe` 新增 `severity` / `severity_label`、7 个 `unverifiable_reason_codes`（含补齐建议）与 `suggest_templates`；`assertion-catalog-144.md` 增加默认严重度列与 UNV/模板包附表；Skill 文档同步；`docs/demo-reports/*.html` 与 `docs/assets/report-preview.png` 刷新为 v0.6+ 格式（含投板结论/可判定率/风险分级）。
- **v0.6.0 工程闭环增强（2026-12-17）**：
  - **风险分级与投板结论**：新增 `severity.py`，按 blocker（33 类）/ major / minor（15 类）分级，报告输出「不可投板 / 有条件放行 / 通过」结论与阻断项清单；`run` 与 HTML 报告同步展示。
  - **UNVERIFIABLE 原因码与可判定率**：新增 `reasons.py`，把 UNVERIFIABLE 归入 7 个稳定原因码（证据缺失/几何不完整/拓扑无法判定/需人工判断/规则不适用/模型分歧/其他），给出补齐建议并统计可判定率。
  - **版本增量对比与 CI 门禁**：新增 `assertboard diff <旧.json> <新.json>` 与 `assertboard gate <报告.json> [--since 基线.json]`，支持 `new-fail` / `new-fail-or-unverifiable` / `any-fail` 三种策略、退出码 0/1/2，并可导出 SARIF 2.1.0 与 JUnit XML；`docs/ci-gate.md` 给出 GitHub Actions 接法，CI 增加门禁冒烟步骤。
  - **领域断言模板包**：新增 `assertboard suggest <案例> [--modules ...] [--all]`，内置 `mcu_min` / `i2c` / `usb_c` / `power` / `charger` / `can_rs485` 6 个模板包，按网表型号与网络名自动检测模块并输出候选断言；**只读建议、绝不自动写入 assertions.json**。
  - **新 20 类断言全部进入真实案例与缺陷注入**：新增第 10 个案例 `dfm-prod-min`（54 条 = 51 PASS / 0 FAIL / 3 UNVERIFIABLE，19 条 `DFM-01..19` 覆盖 19 个新 kind；`led_current_limit_resistor` 以 `D1-11` 接入 `ldo-3v3-min`，案例 4 基线变为 54 = 50 PASS / 0 FAIL / 4 UNVERIFIABLE）；`inject.py` 新增 `G00` 对照 + `G01–G19` 缺陷注入 **19/19 检出、对照组 0 误报**，并新增案例 4 缺陷 `F27`（LED 无限流电阻，命中 `D1-11`，案例 4 注入 27/27）。
  - **端到端上游验收→修复提案→回归闭环归档**：`docs/end-to-end-upstream/` 基于 `cases/upstream-rc-filter` 保留完整链路产物（修复前 5 PASS / 3 FAIL `NO_GO` → 修复后 7 PASS / 1 FAIL，RC-2/RC-3 已修复、RC-8 存量仍阻断；增量门禁 `new-fail` 通过、全量门禁 `any-fail` 阻断），并如实声明机械修复仅改导出网表副本、未写回 `.eda` 工程。
  - **B1-20 口径说明**：修改 `cases/breath-led/assertions.json` 中 B1-20 的描述与来源，明确该断言只判定 U2.DC 接 R4.1（N2_DC），RB 是否跨接由 B1-21 拓扑判定；基线保持 53 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE，历史交叉验证归档不改写，留痕见 `assertions-amendments.md` 第 22 节。
- 2026-12-09 完成全链路、六层/八层高速板与全覆盖断言扩展：
- **覆盖补盲扩展（120 → 140 类）**：新增 5 类网表属性/拓扑断言（`component_attribute_present`、`pins_common_net`、`component_value_parseable`、`led_current_limit_resistor`、`netlist_designators_valid`）、10 类 PCB 几何/DFM 断言（`pcb_track_pad_clearance`、`pcb_via_pad_clearance`、`pcb_hole_to_hole_clearance`、`pcb_pad_annular_ring`、`pcb_track_width_window`、`pcb_net_group_length_match`、`pcb_net_via_count_limit`、`pcb_mounting_holes_present`、`pcb_board_outline_valid`、`pcb_copper_net_sync`）与 5 类生产/丝印断言（`cpl_excludes_dnp`、`cpl_designator_unique`、`gerber_members_nonempty`、`bom_supplier_part_present`、`pcb_silkscreen_over_via`），均带参数语义校验、正反例单测与真实工程冒烟验证。
- **断言能力扩展（59 → 120 类）**：
  - **高速/多层 SI/PI 专项**：新增 `pcb_return_via_proximity`（换层回流过孔距离与跨层桥接）、`pcb_diff_pair_via_symmetry`（差分对换层过孔对称配对）、`pcb_copper_edge_clearance`（铜边到板框净距，兼容圆弧走线）、`pcb_via_annular_ring`（过孔最小焊环）、`pcb_net_length_window` / `pcb_diff_pair_length_match`（支持 `.epcb2` `TPcbArc` 圆弧/蛇形精确弧长）、`pcb_via_stub_max`（叠层物理过孔残桩）、`pcb_signal_layer_reference_adjacent`（高速层紧邻参考平面与介质厚度）、`pcb_via_track_clearance`（按盲埋孔跨层检查过孔到异网走线净距）、`pcb_parallel_crosstalk_3w`（平行串扰 3W 间距）、`pcb_diff_pair_coupling_and_split`（差分对内耦合间距与跨参考平面分割）、`pcb_power_via_array`（电源过孔阵列与载流预算）、`pcb_trace_current_capacity`（IPC-2221 载流宽度）、`pcb_stub_trace_max_length`（高速悬空分叉残桩长度上限）及 `pcb_layer_copper_usage_balance`（多层对称铜层布线均衡防翘曲）；
  - **电路拓扑、接口/总线/调试防呆与功率/模拟/电源安全专项**：新增 `pull_resistor_present`、`decoupling_cap_present`、`esd_tvs_protection_present`、`voltage_divider_ratio`、`crystal_load_network`、`uart_tx_rx_crossover`、`spi_bus_integrity`、`polarized_component_orientation`、`net_no_short_between_rails`、`usb_cc_and_vbus_protection`（Type-C CC1/CC2 独立 5.1kΩ 下拉防短接共用）、`can_rs485_termination_present`（120Ω 单/分裂终端）、`reset_rc_and_boot_strap`（MCU 复位 RC 与 BOOT 确定电平）、`current_sense_kelvin_and_shunt`（检流电阻与开尔文采样防短接）、`ldo_buck_in_out_caps`（LDO/Buck 输入输出电容与 EN/距离）、`mosfet_gate_drive_network`（MOSFET 栅极限流与栅-源泄放）、`opamp_feedback_stability`（运放负反馈防开环饱和）、`buck_boost_inductor_and_diode`（开关电源电感/自举/续流）、`battery_charger_safety_network`（锂电充电芯片去耦/PROG/TEMP 防锁死）、`power_sequencing_enable_pull`（电源使能/时序脚确定电平）、`sd_emmc_bus_pullups`（SD/eMMC CMD/DATA 上拉且禁 CLK 上拉）、`audio_rf_ac_coupling_cap`（高速/音频隔直交流耦合电容）、`debug_swd_jtag_header_present`（SWD/JTAG 烧录接口引出防变砖）、`ethernet_usb_differential_termination`（USB/以太网差分匹配电阻对称）、`i2c_pullup_bus_integrity`（I2C 双线对称上拉）及 `net_single_pin_orphan_check`（全网表孤立单引脚网络防标号拼写错误）；
  - **PCB DFM / 高压安规 / SMT 良率 / 结构干涉与 BOM 专项**：新增 `pcb_silkscreen_pin1_marker`、`pcb_testpoint_coverage`、`pcb_thermal_via_array`、`pcb_keepout_zone_clear`、`pcb_component_courtyard_clearance`、`pcb_via_in_pad_check`、`pcb_mounting_hole_clearance`、`pcb_acid_trap_acute_angle`、`pcb_creepage_hv_clearance`（高压安规净距）、`pcb_tombstone_pad_symmetry`（贴片阻容热对称防立碑）、`pcb_fiducial_markers_present`（SMT Mark 点数量/板边/非共线）、`pcb_via_to_via_clearance`（孔壁到孔壁防破壁）、`pcb_silkscreen_over_pad`（丝印压焊盘防虚焊）、`pcb_solder_mask_bridge_check`（密脚 IC 阻焊桥间隙防连锡）、`pcb_bga_escape_via_pitch`（BGA/QFN 扇出过孔间距与尺寸）、`pcb_slot_and_board_cutout_clearance`（板内开槽安全铜距）、`pcb_component_height_zone`（3D 结构限高区防干涉）、`pcb_antenna_and_crystal_guard`（晶振/天线下方禁止无关走线穿越）、`pcb_pad_to_pad_clearance`（通用异网焊盘最小净距）、`pcb_component_rotation_alignment`（正交贴装角度对齐）及 `bom_dnp_and_value_sanity`；
  - 同步升级 `connectivity.py` 支持 `POURED.pourFill` 实心铜皮孤岛连通性（`pcb_net_routed` 可选 `include_filled_pours: true`，默认保持保守降级）并新增 GitHub Actions 自动化 CI（[ci.yml](.github/workflows/ci.yml)）。
  - 升级 `pcb_reference_plane_gap` 支持跨共享端点连续缺口合并，升级原理图定位至**引脚级图页坐标**（67/67 非悬空引脚与官方四层板旋转器件实测校准），并修复多层板 `L1..L<N>` 叠层别名与 `pcb.py` 官方 `["R", ...]`/`TPcbArc`/`TPcbRegion`/`TPcbString` 解析。[板级断言用法与实测](docs/board-checks.md)
- **六层与八层高速板独立可运行案例（`cases/six-layer-hs`、`cases/eight-layer-hs`）**：均基于嘉立创官方 `.epcb2` 协议结构与标准 1.6 mm 多层物理叠层构建，先后通过本机 `lceda-pro 4.1.126` 与最新 **`4.1.128.eafc08c8`** `format validate --lenient true` 校验（均为 `error_count=0`），并已用最新 **`4.1.128`** 桌面端现场采集真实运行时证据 `runtime/evidence.json` 与 8 步原始 CLI JSON（`runtime/steps/*.json`）：
  - `cases/six-layer-hs`（6 铜层 + 盲埋孔差分换层）：**26/26 条断言全部 PASS**，8 种六层缺陷注入 **8/8（100%）检出、对照组 0 误报**（[六层板缺陷注入报告](docs/defect-injection-6layer/report.md)）；
  - `cases/eight-layer-hs`（8 铜层 + 圆弧蛇形等长 + 3W 串扰 + 电源/散热过孔阵列 + 丝印 1 脚 + 测试点 + 天线禁布区 Keepout）：**25/25 条断言全部 PASS**，10 种八层与工程缺陷注入 **10/10（100%）检出、对照组 0 误报**（[八层板缺陷注入报告](docs/defect-injection-8layer/report.md)）；全仓缺陷注入统一基准 7 组 **102/102 非对照缺陷检出、0 误报**（v0.7.3 详见 [`docs/defect-injection-unified/`](docs/defect-injection-unified/README.md)）。
- **For AI 每步原始 JSON 留证**：`evidence/runtime.py`、`handoff` 与 `runtime` 命令已将每一步 `lceda-pro` CLI 返回的原始 JSON 按序号落盘至 `runtime/steps/*.json`（重试自动加 `attempt2-` 前缀，不覆盖首次记录），`gate.json` 与 `RuntimeStep.audit_file` 双向索引。
- **真盲审多模型并发交叉验证（`crosscheck --blind --workers --retries`）**：复核员不接触引擎判定、违反清单或引擎证据文本，仅凭断言规格与原始工程事实摘要独立判定，引擎判定仍零翻转；升级零依赖线程池并发（`--workers`）、失败/非法响应自动重试（`--retries` / `--retry-delay`，累计 `attempts` 与真实调用次数）、网络瞬断自动退避重试（`WinError 10054` / `RemoteDisconnected` / 502–524）、余额/配额不足明确提醒（HTTP 402/429/`insufficient_quota`）与中文理由未转义引号恢复解析；盲审摘要在 v0.7.1 几何明细基础上补充铜层 ID、焊盘外接矩形、走线中心线与丝印口径注记（v0.7.2，`dfm-prod-min` 摘要指纹 `5d5bb709bf5d9df3`）。在 `cases/breath-led` 实跑 **5 家厂商 5 个模型**（`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`），耗时由顺序 5 分 34 秒压至 **42 秒（提速 8.0×）**，**25/25 真实调用零失败、零不完整、零引擎翻转**：`B1-3` / `B1-4c` / `B1-26` **5/5 独立一致判 FAIL**；`B1-21`（U2 缺 RB）**4/5 独立判 FAIL**、1 家误判 PASS 自动升级人工复核；`B1-10`（原理图重叠，摘要有意不含原理图坐标）**5/5 全部如实返回 `UNVERIFIABLE`** 无一编造。[5 厂商并发盲审报告](docs/crosscheck-runs/blind-5vendor-breath-led/crosscheck.md) · [4 厂商零失败盲审报告](docs/crosscheck-runs/blind-4vendor-breath-led/crosscheck.md) · [2 厂商初版盲审报告](docs/crosscheck-runs/blind-breath-led/crosscheck.md)
- **核心工程模块加固（圆弧铜连通性 + Handoff HTML/提案自动交付 + 多层过孔摘要 + `doctor` 自检）**：
  - 升级 [connectivity.py](src/assertboard/evidence/connectivity.py) 支持合法 `TPcbArc`（`DOT` / `CENT`）圆弧走线按弦段离散纳入并查集铜连通性重建，彻底消除高速蛇形圆弧走线的假分裂/假降级，同时保持裸无效 `ARC` 保守降级为 `UNVERIFIABLE`；
  - 升级 [handoff.py](src/assertboard/handoff.py) 在无人值守交接与 `watch` 作业目录中自动产出零依赖交互式 `report.html` 与只读 `repair-proposals.json`（失败时）并双向索引至 `gate.json`；
  - 升级 [baseline.py](src/assertboard/baseline.py) 在多层/盲埋孔工程摘要中输出 `4.5 过孔明细`（含 `via_id` / 坐标 / 盲埋孔规则 / 钻孔跨层），支撑模型直接生成 `pcb_via_stub_max` 与 `pcb_return_via_proximity` 断言；
  - 新增 `assertboard doctor [--json] [--no-eda]`（[doctor.py](src/assertboard/doctor.py)）一键自检 Python、144 类断言引擎、`lceda-pro` CLI 桥接（已实测解析 `v4.1.128.eafc08c8`）、**16 家模型厂商**（含本地免 Key 的 `ollama`）环境变量状态（绝不输出任何密钥明文）与全部 16 个本地案例健康度。
- **零依赖单文件交互式 HTML 可视化报告（`assertboard run --html`）**：[html_report.py](src/assertboard/html_report.py) 直接解析 `.epcb2` 真实坐标渲染交互式 2D SVG PCB 视图（顶/底/逐内层走线、圆弧、过孔、焊盘、禁布区、位号 + 点击联动高亮的红色脉动缺陷坐标钉），支持**按实际物理叠层逐铜层独立开关（Top / Inner1..Inner6 / Bottom / 焊盘 / 过孔 / 禁布区 / 位号 / 缺陷钉 + 全选/重置）**、**网表实时检索与双向联动高亮（下拉搜索 + 点击断言表格网络标签自动高亮对应走线/弧线/焊盘/过孔）**及**打印 / 导出 PDF 浅色排版优化（`@media print` + 顶部一键打印按钮）**，无外部 CDN 可离线直接分发。实测生成案例示例：[breath-led.html](docs/demo-reports/breath-led.html) · [six-layer-hs.html](docs/demo-reports/six-layer-hs.html) · [eight-layer-hs.html](docs/demo-reports/eight-layer-hs.html)。
- **只读 MCP Server（11 工具含副本回归预览）与 6/8 层高速板 4 厂商跨板型实测**：[assertboard_mcp.py](mcp/assertboard_mcp.py) 提供 `propose_repairs`（支持可选 `include_regression=true` 在临时目录副本预览回归影响）、`audit_assertions`（零成本 5 层静态规范与 B1–B10 盲区审计）与 `inspect_board_summary`（结构化工程事实摘要），严格只读、零外部模型调用、零写回（`tests/test_mcp.py` 40 项全绿）；并在 **6 层（8 缺陷）+ 8 层（10 缺陷）高速板** 完成 4 厂商实测（全部 0 参数定义 ERROR）：**`gemini-4-neon` 31/31（100%）**、**`kimi-k3` 31/31（100%）**、**`minimax-m4` 30/31（96.8%）**、**`deepseek-chat` 30/31（96.8%）**，详见 [6 层 4 厂商量化报告](docs/model-runs/six-layer-hs/quality.md) 与 [8 层 4 厂商量化报告](docs/model-runs/eight-layer-hs/quality.md)。
- **经人工确认的 Source API 写回门禁（`repair --apply-confirmed`）**：新增 `repair_source.py`，强制要求 `--confirm-proposal <ID>` 与 `--confirmed-by <确认人>`，拒绝非 `mechanical` 提案，源工程严格只读，生成含官方 `waitForReady` / `waitForAllDocsConsistent` / `waitForPersistReady` 屏障与 `SCH_PrimitiveComponent.modify` + `get` 回读校验的脚本并在副本上做格式校验与全量回归（新增违反即退出码 3 阻断），且严格不暴露给 MCP 宿主。
- **Agent 生成器与模块化 Skill 包深度优化（意图路由 + B1–B10 盲区自审 + 零定义 ERROR dry-run 闭环）**：
  - 升级 [prompt.py](src/assertboard/llm/prompt.py) 新增零成本确定性 **144 类意图驱动 kind 路由**（`recommend_kinds_for_intent` / `format_recommended_kinds_hint`），杜绝模型编造未注册 `kind` 名，并注入 5 条通用硬件反盲区铁律（**「未短接 ≠ 拓扑正确」**、同型号多实例对称覆盖、绝不照抄网表现状、六维全层检查）；
  - 升级 [generate.py](src/assertboard/llm/generate.py) 将第 5 层静态盲区审计 `audit_assertion_coverage` 扩展至 **B1–B10**（新增 Type-C 独立 CC1/CC2、多层 `4.5 过孔明细` `via_ids`、单脚孤立网、总线/安规/3W/禁布与线宽提醒），并加入**零定义 ERROR dry-run 闭环**（`_dry_run_definition_errors` 严格屏蔽 `PASS`/`FAIL`/`UNVERIFIABLE` 防结论泄露，仅拦截参数/定义级 `ERROR` 并豁免可选导出文件缺失）；
  - 将 [skill/assertboard/](skill/assertboard/SKILL.md) 升级为渐进式模块化 Skill 包：内含 [144 类断言全目录速查](skill/assertboard/references/assertion-catalog-144.md)、[四大标准作业流程](skill/assertboard/references/workflows.md)、[`intent.md` 标准模板](skill/assertboard/references/intent-templates.md)、零依赖一键预检脚本 [preflight.py](skill/assertboard/scripts/preflight.py)（串联 `doctor` + B1–B10 审计 + `run --html`）与一键只读修复回归预览脚本 [repair_preview.py](skill/assertboard/scripts/repair_preview.py)（临时副本回归 + 人工确认命令模板）。
  - 在 `cases/breath-led` 现场实测 **5 家厂商 6 款模型**，全部独立检出 **U2 缺 RB + R5=100Ω + R6/R7=0402（网表+PCB）+ VCC 供电缺失 + U3×U1 重叠**，13 种缺陷注入检出率全部达到 **13/13（100%，非 PCB 9/9 + PCB 4/4，追平手写金标准）**：`gemini/gemini-4-neon`（50 条，**9/9 精准基线 FAIL、0 误报、0 ERROR、13/13**）、`minimax/minimax-m4`（54 条，**9/9 精准基线 FAIL、0 误报、0 ERROR、13/13**）、`moonshot/kimi-k3`（60 条，**9/9 精准基线 FAIL、0 误报、0 ERROR、13/13**）、`zeoapi/gpt-6.2-sol`（6/13 → **13/13**，9 条基线 FAIL 零误报）、`deepseek/deepseek-chat`（8/13 → **13/13**）、`deepseek/deepseek-reasoner`（8/13 → **13/13**，8 条基线 FAIL 零误报）。[反盲区 5 厂商 6 模型实测对比](docs/model-runs/breath-led-anti-blindspot/quality.md)
- **工程证据摘要增强与双模型生成实测**：`--with-engineering-evidence` 新增启用铜层 `layer_ids`、过孔最小孔径/焊环、盲埋孔规则与弧线网络摘要；在 `cases/i2c-pullup-min` 实跑双厂商均一次通过校验（`zeoapi` 25 条检出 5/6、PCB 3/3；`deepseek` 36 条检出 4/6）。[带工程证据生成质量对比](docs/model-runs/i2c-pullup-min-with-evidence/quality.md)

- **新增第 9 个案例：赛事官方「六层板 AI 设计示例」`official-6layer-esp32p4`**（MIT 许可，AI 画板生成，工程不随仓库分发）：15 条断言 = **12 PASS / 1 FAIL / 2 UNVERIFIABLE**（`P6-14` 自 2026-12-16 起按「声明字段须两侧都比中」口径改判为 UNVERIFIABLE：23 个器件两侧均无 `Value`）。作者自述「首板一把过」，本工具独立复核出 **DRC `Import Changes / Netlist Error`**（编辑器内 PCB 与原理图网表不一致），而同一次导出到磁盘的两侧网表逐引脚一致——两个事实并列呈现，不替设计方下结论。为支持多板 / 多原理图工程，板级与图页级断言新增可选 `params.pcb_name` / `params.sch_name` 定向参数（缺省行为不变）。详见 [案例说明](cases/official-6layer-esp32p4/intent.md)。
- **工程加固（2026-12-10，判定零漂移）**：清除 `llm/prompt.py` 中整段重复的意图路由表与两个函数（后一份静默覆盖前一份）、`inject.py` 中 10 个重名缺陷构造器（八层板 `_e01`–`_e10` 与案例 3 同名，此前靠导入顺序侥幸正确，现已重命名为 `_el01`–`_el10`）与被覆盖的死函数；修复 3 处循环闭包捕获（ruff B023）、14 处未使用导入与 5 处无占位 f-string；PCB 解析失败时透出原始异常（区分「文件不存在」与「解析失败」）；新增 `ruff` 静态门禁（`E9/F/B`）与「模块内禁止重名顶层定义」回归测试。全量 **908 项通过 / 3 项因本机无 `lceda-pro` 跳过**，8 个案例逐条判定与改动前**完全一致**。详见 [工程加固记录](docs/engineering-hardening-20261210.md)。
- **规格可发现性与测试补盲（2026-12-16）**：`assertboard kinds` 新增 `--json`（144 类全量规格：摘要 / 参数说明 / 参数类型 / 示例）与 `--describe <kind>`（单类规格），MCP `list_assertion_kinds` 同步支持 `describe` 参数（工具数现为 11 个），宿主 Agent 不必读源码即可写出参数合法的断言；补齐 `pin_floating` / `cpl_netlist_match` / `i2c_address_unique` 三类此前没有直接单测的断言（正向 + 负向 + 参数非法），并新增「140 类规格表一致性」守护测试（`KIND_SPECS` / `PARAM_TYPES` / 示例 kind / 参数类型键 ⊆ 参数说明键）；顺带把系统提示词里过时的「共 90 类」改为动态计数、补全 `pcb_net_routed.include_filled_pours` 参数说明。全量 **946 项全绿**（本机 `lceda-pro` 在 PATH，含 3 项格式交叉验证）。

- **两条「待决策」判定口径按设计方拍板修正（2026-12-16）**：① `lcsc_reselection` / `runtime_lcsc_reselection` 原先把「两侧均无该属性」记作 `不适用` 放行（只要 ≥1 个字段比中且零差异即 PASS），现改为**声明字段必须在工程与系统库两侧都比中一致**——「两侧均无」与「仅单侧有」都算未能比对，无确定差异时判 `UNVERIFIABLE` 并在原因里列出具体器件与字段（可用 `params.fields` 限定到可比对的字段；有确定差异仍优先判 `FAIL`）。改判后案例 1 `B1-27`（6 个器件无 `Value`）由 PASS → UNVERIFIABLE，案例 5 `PB-21`（267 个器件无 `Value`）由 PASS → UNVERIFIABLE；② `bom_footprint_match` 的「位号全部不存在时 `compared=0` 仍判 PASS（真空通过）」核查确认**已于 2026-12-07 提交 `5b97567` 改为 `UNVERIFIABLE`** 并有 4 项测试锁住，本轮只补文档。全量 **949 项全绿**。
2026-12-07 完成 [上游 Agent 工程交接](docs/upstream-agent/README.md)、[双 EEPROM 地址冲突案例](docs/defect-injection-i2c-address/report.md)、[现行规格模型断言对照](docs/assertion-quality/current/README.md) 与 [DFM／修复交付实测](docs/engineering-scope.md)，并补充引脚电压区间及批准料号和 PCB 封装的组合校验。[意图断言用法](docs/intent-constraints.md)

断言生成现可选用 `--with-engineering-evidence`，把实际 PCB 及生产文件摘要一并提供给模型。封装断言需要至少一项有效比对，断言文件放在案例外也可以加载该案例的运行时证据。[补充工程证据后的复跑](docs/assertion-quality/engineering-evidence/README.md)

`pcb_track_width` 已把实证的统一默认线宽规则覆盖到四层板的内层和外层。嘉立创 DRC 和 AssertBoard 均定位到四段低于 5 mil 的注入走线，也可用 `layer_ids` 检查设计方指定的独立阈值。补充规则证据并同步案例中已有的线宽验收要求后，`gpt-6.2-sol` 在同一批注入缺陷上检出 **13/13**，含此前漏检的 D10。[PCB 线宽与模型断言复验](docs/assertion-quality/project-track-rules/README.md)

上游可用 CLI `handoff` 或 MCP `run_handoff` 发起无人值守验收。一次调用完成工程快照、源码格式预检、现场取证、断言执行和门禁报告，工作流按 `gate.json` 决定后续动作。[上游交接与门禁复现](docs/upstream-agent/README.md#无人值守门禁)

上游也可发布已保存的工程版本到 `watch` 值守的收件目录。每个版本自动生成独立的审计报告，修正版继续使用同一批断言。[工程版本自动复验](docs/upstream-agent/README.md#工程版本自动复验)

0.3.0 已在本机复跑全部案例与四组缺陷注入，并验证了干净环境安装、现场验收与 Codex 项目 Skill 发现。[本机验收记录](docs/local-verification.md)

**阶段：断言引擎（144 类断言）、19 个可运行案例、PCB 与运行时取证、违反项定位、多模型交叉验证（含 5 厂商盲审记录）、CLI + Skill + MCP 交付均已实现；盲审扩面 75 条候选已完成离线预演，统一 API 检验窗口安排在 2027-02-01 ~ 02-05。**

| 赛事要求项 | 状态 | 说明 |
|---|---|---|
| GitHub 公开仓库 | ✅ | 本仓库，赛事期间新建 |
| 中文 README | ✅ | 本文件 |
| 目标验收表 | ✅ | [`docs/acceptance-table.md`](docs/acceptance-table.md) |
| 真实、连续开发记录 | ✅ | 从 2026-12-04 立项起逐次提交，不临近截止才上传 |
| 实质接入嘉立创 EDA CLI / `.eprj3` | ✅ | 案例 1 全流程由 `lceda-pro` CLI 自动化产出 |
| PCB 层取证（板框/焊盘网络/铜连通性） | ✅ | 直接解析 `.epcb2`，不依赖 DRC 报告；69 类 PCB 断言已实现并通过反向用例验证 |
| 运行时取证（`lceda-pro` CLI + `eda.sch_*` / `pcb_*` / `lib_*`） | ✅ | 144 类总断言中含 18 类运行时取证与生产数据/LED 矩阵/覆铜断言；默认读归档证据并校验工程文件清单哈希，不一致即 `UNVERIFIABLE`；最新已在 **`lceda-pro 4.1.128.eafc08c8`** 完成 `doctor`、`format validate`（33/33 测试）、`handoff` 及 6/8 层高速板现场取证刷新，见 [`docs/local-verification.md`](docs/local-verification.md) 与 [`docs/official-4layer/`](docs/official-4layer/report.md) |
| ≥3 个可运行测试案例 | ✅ **19/19** | **19 个案例全部可运行**（`breath-led`、`i2c-pullup-min`、`i2c-address-shared`、`ldo-3v3-min`、官方四层徽章 `prompt-badge-4layer`、官方六层示例 `official-6layer-esp32p4`、`upstream-rc-filter`、6 层高速 `six-layer-hs`、8 层高速 `eight-layer-hs`、DFM/生产文件案例 `dfm-prod-min`、真实 M3 安装孔案例 `mounting-holes-m3`、纯网表原理图覆盖夹具 `schematic-blocks-min`、SMT Mark 点夹具 `smt-fiducial-min`、晶振净空夹具 `crystal-guard-min`、QFN 扇出过孔夹具 `qfn-fanout-min`、高压安规净距夹具 `hv-creepage-min`、差分等长夹具 `diff-pair-min`、8×32 LED 矩阵夹具 `led-matrix-min`、离线快照证据案例 `power-snapshot-min`）；全仓回归 **2067 项全绿**（本机 `lceda-pro` 在 PATH 时含 3 项格式交叉验证；无客户端时该 3 项自动跳过） |
| 违反项定位到图页与坐标 | ✅ | 违反项含**图页名 + 图页坐标 + PCB 坐标（mm）**；带引脚的违反项取焊盘坐标；定位失败不改变判定（26 项测试） |
| 统一参赛话题 | ✅ | 本文件顶部 |
| AI Agent 赛道接入模型 | ✅ | **16 家全球/国内主流厂商零依赖兼容**（DeepSeek / OpenAI / Anthropic / Gemini / MiniMax / Moonshot / 阿里云百炼 / 智谱 GLM / 字节火山方舟 / 腾讯混元 / 阶跃星辰 / 硅基流动 / OpenRouter / xAI / ZeoAPI / 本地免 Key `ollama`）；**已真机实测留痕 5 家厂商 7 个模型**（低成本 `deepseek-chat` 跨双/六/八层 30/31，更换/并跑厂商零改代码） |
| 模型运行记录（厂商/版本/样例/命令） | ✅ | [`docs/model-runs/`](docs/model-runs/README.md) 与 [`docs/model-runs/breath-led-anti-blindspot/`](docs/model-runs/breath-led-anti-blindspot/quality.md)（含 5 厂商 6 模型 13/13 全检出实测记录） |
| 断言集质量量化 | ✅ | 13 种注入缺陷作标尺，手写 vs 4 份模型断言集；见 [`docs/assertion-quality/`](docs/assertion-quality/report.md) |
| 多模型交叉验证 | ✅ 已实现并有真实运行记录 | `crosscheck` 命令 + 三条硬规则 + 156 项测试（104 + 52）；2026-12-16 起 **5 厂商全量覆盖案例 1+5 全部 74 条断言（370 次真实调用，0 失败、0 不完整，60 一致 / 13 分歧 / 1 疑矛盾，引擎判定零翻转）**，2026-12-17 再完成 **`dfm-prod-min` 54 条 + `ldo-3v3-min` `D1-11` 的 5 厂商盲审（55 条 × 5 家 = 275 次调用，0 失败/不完整，40 一致 / 15 分歧全部升级人工）**，见 [`docs/crosscheck-runs/`](docs/crosscheck-runs/README.md) 第四节之七/之八；历史 2 厂商 / 4 模型正式记录累计 248 次（v2 80 + v3 56 + v4 60 + 案例 5 12 + PASS 项抽样 40；v1 在 `prompt-v1/`、截断尝试在 `ldo-3v3-min-max4096/`、误报首轮在 `*-detector-fp/` 均原样归档），连同这两轮合计 893 次；分歧全部自动升级、矛盾复核被自动标记 |
| 交付形态：CLI + Skill + MCP + GitHub Action + 可复用工作流 + pre-commit | ✅ | 独立 CLI（含 `--html` 交互可视化报告、`doctor` 自检、`kinds --json / --describe` 断言规格查询、`diff` / `gate` 增量门禁与 SARIF/JUnit/HTML 导出、`suggest` 领域模板建议、`datasheet` / `spice` 离线解析与 `supply` 快照生成、`pyproject.toml` 可安装且 Release 附 wheel/sdist）、根目录 [`action.yml`](action.yml) 复合 GitHub Action（验收 + 门禁 + Job Summary + sticky PR 评论，可 `uses: hyr106/assertboard@v0.16.0`）、可复用工作流 [`reusable-gate.yml`](.github/workflows/reusable-gate.yml) 与 pre-commit 钩子 [`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml)、模块化 [`skill/assertboard/`](skill/assertboard/SKILL.md)（含 144 类速查、4 大流程、意图模板与 `scripts/preflight.py`）、零依赖 15 工具只读 [`mcp/`](mcp/assertboard_mcp.py)（`list_assertion_kinds` 支持 `describe` 与 `search`/`severity`/`prefix` 筛选；新增 `diff_reports` / `gate_report` / `suggest_assertions` / `check_intent_coverage` / `check_environment` / `inspect_snapshots` / `check_project_format`）、4 类离线快照断言（供应/降额/热/SPICE，见 [`docs/device-snapshots.md`](docs/device-snapshots.md)）、评委/社区 3 分钟体验包 [`tools/try_demo.py`](tools/try_demo.py)（见 [`docs/try-it-task-card.md`](docs/try-it-task-card.md)） |
| 项目演示视频 | ✅ v1 阶段演示已发布 | [哔哩哔哩](https://b23.tv/Tw1zx9h) · [抖音](https://v.douyin.com/PdJ-gCZ0Vi8/) · [快手](https://v.kuaishou.com/JRw92dbJ) · [小红书](https://xhslink.com/o/4kiLwN3z235)（v1 阶段演示 1080p 9 分 16 秒，含脚本/字幕/11 条实跑素材；全功能最终版视频后续补充） |

本仓库不包含任何虚构功能或预设结果。所有已声明的能力均有实测记录支撑，见 `docs/practice-log.md`。

**提交前自检**：`python tools/check_submission.py`（静态：文件/话题标签/验收表/**CI 工作流 YAML 合法性**/pyproject/**文档数字与现行基线一致**；全量：额外实跑 19 个案例），`--skip-run` 静态 25/25、全量 44/44 均通过。逐条赛事规则对照与提交清单见 [赛事合规对照](docs/contest-compliance.md)。

### ⚠️ 案例 1 存在真实设计缺陷，不可直接投板

模型接入的实测过程中，`gpt-6.2-astra` 生成的断言**独立检出了我手写断言集遗漏的一处缺陷**：

**U2（LMC555 高频振荡器）缺少定时电阻 RB** —— `N2_TH` 网络仅含 `C5.1`、`U2.2`、`U2.6`，
与 VCC 之间无任何通路，C5 无充电回路。后果是 **U2 不振荡，LED 常亮，不产生呼吸效果**。

该板 ERC 0 error、DRC 0 项错误、网表连通性正常——现有工具链全部通过。
详细分析、电气推演与我的验收盲区记录见 [`docs/model-runs/README.md`](docs/model-runs/README.md) 第五节。

> 案例工程**保持原样不修改**——真实缺陷比"全部通过"的完美案例更有验证价值。
> 已补入断言 B1-18/B1-19/B1-20/B2-6，手写断言集现在同样能检出该缺陷。
> 2026-12-05 追加 PCB 层断言 B3-0~B3-8（板框、铜层、焊盘网络同步、铜连通性、越界、坐标交叉验证、线宽、过孔）。
> 2026-12-05 追加拓扑断言 B1-21~B1-23（通路搜索，精确判定 U2 缺 RB）。
> 2026-12-05 追加解析完整性断言 B3-9，并把「未建模铜皮」从误报风险改为降级为不可判定，断言集共 47 条。
> 2026-12-05 追加第 27 类断言 `pcb_component_footprint`（B1-4c / B1-4d：PCB **板上实际封装** vs 设计意图），断言集共 49 条。
> 2026-12-05 追加案例 3 `i2c-pullup-min`（独立工程，34 条断言），验证跨工程通用性。
> 2026-12-05 追加违反项定位：图页名 + 图页坐标 + PCB 坐标（mm），带引脚的违反项取焊盘坐标。
> 2026-12-05 追加第 25 类断言 `bom_footprint_match`（BOM 封装与网表封装一致性），并新增案例 3 的缺陷注入对照实验（5 种缺陷全部检出，对照组零误报）。
> 2026-12-05 追加第 26 类断言 `pcb_format_crosscheck`：用官方 `lceda-pro format validate` 交叉验证本解析器的结构性计数（两个案例实测一致）。
> 2026-12-05 补齐**多模型交叉验证的真实运行记录**：2 家厂商 / 4 个模型 / 56 次真实调用零失败，3 条分歧全部升级人工复核，并由此产出 3 项待办（见 `docs/crosscheck-runs/README.md`）。
> 2026-12-05 **实现这 3 项改进并用提示词 v2 复跑**：64 次真实调用零失败；板上封装证据让 B1-4c/B1-4d 获得 4/4 一致，提示词修正让 C2-3 由 3/4 误答变为 4/4 一致，矛盾检测在真实运行中命中 1 次。
> 2026-12-05 补上**案例 4 的多模型交叉验证**：4 条非 PASS 项 × 4 个模型 = 16 次真实调用，**4/4 一致**（含 D1-8d 拓扑边界项——模型独立支持「判 UNVERIFIABLE 而非 FAIL」）；首次按 `max_tokens=4096` 运行时 1 条被推理模型的 reasoning 预算截断，该次尝试已归档，改用 8192 重跑后零不完整。
> 2026-12-05 追加**案例 4 `ldo-3v3-min`**（3.3V LDO 最小板）：先写意图与 53 条断言、再用 CLI 现场画板，零人工介入验收 49 PASS / 0 FAIL / 4 UNVERIFIABLE；真实运行暴露 1 处引擎缺陷（拓扑断言把「引擎无法穿越 IC」误报成板子缺陷）与 1 处断言过度规定（零孔板不生成钻孔文件），均已处理并如实留痕。
> 2026-12-05 追加**案例 4 的缺陷注入对照实验**：26 种缺陷 100% 检出、对照组零误报、断言类别级覆盖 25 / 26；并补上了此前一直没做的「板上封装被换成错误封装」类缺陷。
> 2026-12-05 修复注入实验暴露的**两个口径缺口**：网表文件损坏（非 JSON）不再让引擎崩溃——依赖网表的断言降级为 ERROR（取证失败），由生产文件断言检出且不误报成板子缺陷；空网表下 `all_components_lcsc` 不再「真空通过」。新增缺陷 F26 与 13 项回归测试，覆盖分析生成器入库为 `tools/gen_case4_coverage.py`。
> 2026-12-05 案例 3 回补板上封装断言 `C2-9`（U1 板上封装须为 SOIC-8，意图依据 `intent.md`「板子做什么」）：断言集 34 → 35 条（32 PASS / 0 FAIL / 3 UNVERIFIABLE，工程文件未改）；并新增注入缺陷 `E06`「板上封装错误（IC）」，案例 3 注入实验 5 → 6 种、6 / 6 检出。
> 2026-12-05 新增第 28 类断言 `pcb_pad_distance`（两组焊盘最小中心距 ≤ 阈值）。**三个案例的意图都没有规定去耦距离阈值**，按「无意图依据不加断言」的纪律，它**不进任何案例的断言集**（由 `test_not_used_by_any_case` 锁住）；改为做真实文件级能力验证实验：把去耦电容挪到板框内最远一角，15mm 阈值下判定由 PASS 翻转为 FAIL。实测按 5mm 经验值，案例 3 的 C1（9.713mm）与案例 4 的 C2（8.183mm）都不达标——这是拓扑断言完全看不见的信息。报告见 [`docs/decoupling-distance/report.md`](docs/decoupling-distance/report.md)。
> 2026-12-05 **案例 1 的 `D02` 盲区已解决**：实测发现它不需要知道 R8 的设计封装就能检出（BOM 与网表互相矛盾本身是交付物缺陷），缺的只是意图依据；**设计方确认交付要求包含「BOM 中的封装必须与网表一致」后**新增 `B1-15c`，案例 1 变 50 条 = 37 PASS / 7 FAIL / 6 UNVERIFIABLE，注入实验 12 / 13 → **13 / 13**、对照组零误报。补的是意图依据，不是凭经验补断言（修订留痕见 `cases/breath-led/assertions-amendments.md`）。
> 2026-12-05 **实现修复提案（只读）与回归验证**（规划 2(4) 的后半段）：每条违反项给出分级提案——`mechanical`（属性级，目标值来自断言的意图依据）/ `needs_decision`（跨来源矛盾，不猜改哪一侧）/ `needs_design`（拓扑与几何，必须人工设计），并按真实工程数据列出**连带影响**。回归验证把机械提案应用到**案例副本**、重跑同一断言集逐条对比：**只改网表属性会引入新增违反 `B1-15c`（BOM 仍为 `R0402`），回归判未通过、退出码 3**；再同步 BOM 后回归通过（3 条已修复 / 4 条仍违反 / 无新增），并暴露一条**断言集盲区**——立创编号未重新选型没有任何断言能检出（**该盲区已于同日由 `B1-27` 堵上，见下方运行时取证条目**）。**引擎不写回工程文件**（源案例哈希由测试固化）。见 [`docs/repair/experiment.md`](docs/repair/experiment.md)。
> 2026-12-05 **补上「单模型自查」基线（规划 4(b)）**：模型只拿到「设计意图 + 工程数据摘要」（不接触断言集与任何判定），自行报缺陷，再用与注入实验同一批缺陷、同一套签名打分。实测 28 次真实调用零失败：`deepseek-chat` **10 / 13**（漏 D08 未布通、D10 线宽、D11 BOM 遗漏）、`gpt-6.2-astra` **12 / 13**（漏 D08），引擎为 **13 / 13**。过程中修掉一条会**低估基线误报**的打分漏洞并用归档响应重算（对照组误报 0 → 1）。基线还报出一条**引擎未覆盖的候选盲区**：VCC 网络 7 个成员里没有任何连接器引脚或稳压器输出，疑似无供电来源——**无意图依据不加断言**，待设计方确认。人工核对基线的盲评包与评分器已就绪，**尚未填写**。见 [`docs/baselines/README.md`](docs/baselines/README.md)。
> 2026-12-05 **修正人工核对盲评包的一处不公平并加防呆**：单模型基线拿到的是「设计意图 + 数据摘要」，而盲评包原先只给评审员摘要——没有意图，人无法判断「与意图不符」，人工基线会被系统性低估；现已把 `intent.md` 与评审须知随包发出（固定种子下编号映射未变）。同时给评分器加了**未填完拒分**：空白表单与「确实没发现问题」在文件里长得一样，只要还有空白表单就拒绝生成结果文件（退出码 2），避免提前跑出一个「0 / 13」的假结果。新增 3 项测试，全量 **521 项全绿**。
> 2026-12-05 **演示视频的录制前准备**（视频本身仍未录）：按赛事页「功能演示」要求逐条对齐脚本；新增 `tools/make_demo_subtitles.py` 生成字幕（145 条）并**校验语速**——首轮校验发现原脚本镜头 8 把 717 字塞进 40 秒（17.9 字/秒，根本念不完），已把该镜头拆成「完成情况」与「限制与复现」两个镜头并按实际字数重排时间轴，全片 2253 字 / 8 分 15 秒 / 4.6 字/秒；新增 `tools/prepare_demo_materials.py` 把 7 条要展示的命令**实跑**落盘并核对退出码（录制前若仓库与脚本不一致会直接报错）。见 [`docs/demo-video/`](docs/demo-video/)。
> 2026-12-05 **新增第 29 类断言 `power_net_supply_source`（板内供电网络必须有供电来源），并首次用于案例 1**：单模型基线曾报出「VCC 疑似无供电来源」，当时无意图依据不加断言；本轮**设计方拍板「VCC 供电要求按项目的来」**，核实意图原文（「单节锂电池供电」「VCC 是板内供电网络」「U1/U2 的 VCC 必须正确接电」）后补交付要求与 TP4056 引脚功能要点，新增 `B1-26`。只读核实工程：`VCC`（7 成员）与入口网络 `BAT`/`VBUS` 之间**唯一**的联系是 `U3`，无任何二端器件桥接；按数据手册 `U3.8` 是 `CE`（使能输入）而非电源输出 → **案例 1 的 U1/U2 第 8 脚无电、板子上不了电，而 ERC 0 error、DRC 0 项错误**。案例 1 变 51 条 = 37 PASS / **8 FAIL** / 6 UNVERIFIABLE；注入实验仍 13/13、对照组零误报、零连带；单模型基线重算后 `gpt-6.2-astra` 在对照组那条 VCC 报告由**误报转为命中已知真实违反**（误报 1 → 0、命中 4 → 5）。引擎**不把多引脚器件当可穿越的边**，无数据手册声明时只判 `UNVERIFIABLE`；**未改板子**（引擎只读）。见 `cases/breath-led/assertions-amendments.md` 第二部分。
> 2026-12-05 **按现行状态重跑案例 1 的多模型交叉验证（v3），并修掉矛盾检测器的一处子串误报**：非 PASS 项由 13 条变 14 条后，v2 记录覆盖不到 `B1-26`，故按同一提示词重跑。**56 次真实调用零失败、零不完整**，11 条一致 / 3 条分歧（`B1-4a`、`B1-4b`、`B1-26`）全部升级人工复核，**引擎判定零翻转**。`B1-26` 上 `deepseek-flash` 判 `PASS` 而理由写「通路不存在、U3.8 是 CE」，被矛盾检测自动标记。过程中**跑了三次**：第 1 次暴露检测器把「仅**通过** R1/R4」「网络的**通路**」误判成「判定通过」（已修：`FAIL` 侧只认「通过校验 / 判定通过」等搭配，并排除「一致性」，新增 3 项测试）；第 2 次按默认 `max_tokens=2048` 被推理预算截断 + 一条超时；第 3 次放宽到 `8192` / `240s` 后干净。第 1 次完整归档（`v3-detector-fp/`）；**第 2 次归档不完整**——它与第 3 次写进同一目录，结果文件被第 3 次覆盖，只留命令行输出（`v3-max2048/console.log`），原因如实写在该目录 `README.md` 里。同一断言三次给出 FAIL / 截断 / PASS 三种结果，正是「分歧只升级、不改判」的理由。见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之二。
> 2026-12-05 **补上运行时取证（`lceda-pro` CLI + `invoke` 调 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*`）并首次用于案例 1**：此前引擎只解析导出文件与 `.epcb2` / `.esch2`，**没有任何断言真正调用过 EDA 扩展 API**。本轮实现取证层 `evidence/runtime.py` 与 6 类新断言（`sch_erc_clean`、`sch_component_no_overlap`、`pcb_drc_gate`、`pcb_drc_detailed_clean`、`pcb_stackup`、`lcsc_reselection`，断言类型 29 → **35**），并在真实 CLI 4.1.126 上做能力验证实验（`docs/runtime-evidence/`）：未改动工程上 ERC PASS、**器件重叠 FAIL（U3×U1）**、DRC 门禁与详细结果 PASS、叠层 PASS、重新选型 PASS；把 C1 改成「10uF（改值未换料号）」后重新选型由 PASS 翻成 FAIL；`ASSERTBOARD_RUNTIME=off` 时 6 类全部 `UNVERIFIABLE`，无一伪装成 PASS。**设计方确认两条交付要求后**加进案例 1：`B1-10`（器件不得重叠，**FAIL**）与 `B1-27`（换值/换封装必须重新选型，PASS）；**ERC / DRC / 叠层仍只是引擎能力，未进断言集**（意图无此要求，按纪律不加）。案例 1 变 **53 条 = 38 PASS / 9 FAIL / 6 UNVERIFIABLE**；注入实验仍 **13 / 13**、对照组零误报，且 `B1-27` 在 D01 / D02 上各多出一条预期命中；**修复回归的新增违反由 `B1-15c` 一条变为 `B1-15c` + `B1-27`，同步 BOM 后回归依然未通过**——原先那条「立创编号未重新选型无断言覆盖」的盲区已被堵上。证据默认读归档并校验工程文件清单哈希，不一致即 `UNVERIFIABLE`；`tests/test_runtime.py` 56 项，全量 **602 项全绿**。见 `cases/breath-led/assertions-amendments.md` 第三部分与验收表 D17 节。
> 2026-12-06 **把项目简述 4(a)「官方教程四层板工程」落进仓库，新增案例 5 `prompt-badge-4layer`**（外部工程，`runtime_only`）：上游 `easyeda/using-easyeda-cli-to-design-pcb-with-ai` 的 `board/rev3-4layer`，按固定 commit `84560a0` 拉取；**该仓库无 LICENSE，因此只归档验收报告、派生事实与逐文件 SHA-256，不搬运其工程文件**（`tools/fetch_official_4layer.py` 可一键复现并核对哈希）。取证扩展到**生产数据**（两侧网表构件表与摘要、原理图↔PCB 差异、Gerber/BOM/坐标导出记录、板尺寸、覆铜网络、叠层），**新增 12 类断言（35 → 47）**：`runtime_board_size`、`runtime_component_count`、`netlist_source_consistency`、`led_matrix_connectivity`、`pcb_pour_net`、`manufacture_files_nonempty`、`bom_quantity_matches_components`、`key_part_present`、`lcsc_coverage`、`nets_all_routed`、`pcb_drc_groups`、`runtime_lcsc_reselection`。现场取证实测 **21 条断言 = 18 PASS / 2 FAIL / 1 UNVERIFIABLE**：FAIL 是 `PB-3`（PCB DRC 严格口径，实测 1 条 `Import Changes / Netlist Error`，根因 `U6` 是嘉立创二维码封装）与 `PB-18`（PCB 侧严格立创编号口径，`U6` 编号为空）；两条豁免口径（`PB-4` 豁免 `Netlist Error`、`PB-19` 豁免 `U6`）均 PASS，**豁免写在断言参数里、不掩盖严格口径**；UNVERIFIABLE 是 `PB-20`（贴片库有货无 API 可取证）。板尺寸实测 3800×1950 mil = **96.52×49.53 mm**，铜层 4，覆铜 L1/In1=GND、In2=5V、L4=GND，**256 颗 LED（行 `LROW0-7`/`RROW0-7` × 列 `COL0-31`）256 个行列交点无缺无重**，74 个网络未布线 0，294 个共有器件引脚级差异 0，18 个唯一立创编号全部命中系统库。**踩到并修掉一个真实误报**：`pcb_Layer.getAllLayers()` 是图层清单（列出未使用的 Inner3+ 且对内外层一律报 `SIGNAL`），首次运行把 `In2` 错解析成底层铜层而误报 FAIL；现改为**以 `getStackup()` 为权威**解析 L1/In{n}/L4 别名，图层清单仅作补充，解析不出即 `UNVERIFIABLE`（不误报 FAIL）。`tests/test_runtime_production.py` 56 项，全量 **658 项全绿**。见 [`docs/official-4layer/report.md`](docs/official-4layer/report.md) 与验收表 D18 节。
> 2026-12-06 **补上案例 5 与案例 1 的多模型交叉验证（先做第三项，演示视频留到最后）**：同一提示词 v2（指纹 `b044f22469ca`）、同一组参数（`--scope non-pass --max-tokens 8192 --timeout 240`）。**案例 1 v4**：15 条非 PASS 项 × 4 复核员 = **60 次真实调用零失败、零不完整**，13 一致 / 2 分歧 / 1 条含矛盾复核 / 2 条升级人工复核，**引擎判定零翻转**——`B1-10`（器件不得重叠）**首次进入交叉验证覆盖**，v3 记录的这个缺口补上了；`B1-10` 上 `deepseek-flash` 判 `PASS` 而理由写「交集 31×55 直接支持断言被违反」→ 真实自相矛盾，被 `PASS` 侧关键词「违反」正确标记；`B1-4a` 上 `gpt-6.2-sol` 仍判 `UNVERIFIABLE`（该断言只拿库属性，异议成立）；v3 里的 `B1-4b` 分歧与 `B1-26` 的矛盾这次没再出现——同一断言、同一提示词两次结论不同，正是「分歧只升级、不改判」的理由。**案例 5**：3 条非 PASS 项（`PB-3` / `PB-18` FAIL、`PB-20` UNVERIFIABLE）× 4 复核员 = **12 次真实调用、4/4 与引擎一致、0 分歧、0 升级**。**首次运行暴露矛盾检测器的第二处误报**：`PB-18` 上 `deepseek-flash` 判 FAIL 且理由支持违反，却因「取证数据与违反项**一致**」被 `FAIL` 侧关键词「一致」误标成自相矛盾；修法不是放宽规则——`FAIL` 侧「一致 / 符合 / 满足」在前 10 字窗口内出现违反类词时判为「证据与违反结论一致」、不再标记，只作用于这三个词，`PASS` 侧与否定窗口未动；新增 4 项测试（该文件 37 → **41 项全绿**），首次运行原样归档在 `prompt-badge-4layer-detector-fp/`，修完重跑后 **0 疑似矛盾**。另写脚本用新检测器按条目级标记重算两份记录：**v4 零差异（记录继续有效、不重跑）**，案例 5 仅 `PB-18` 的误标消失。全量 **662 项全绿**（658 → 662）。见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之三。
> 2026-12-06 **PASS 项抽样交叉验证（`--ids B1-27`，4 次真实调用）**：此前所有记录都只复核非 PASS 项，PASS 项的「漏检」从未被模型侧看过。选 `B1-27`（换值/换封装必须重新选型）——它在原始工程上是 PASS 项，且 PASS 来自运行时器件库查询，是引擎**逐器件比对**后的结论。结果：3 个模型判 `PASS`（= 引擎），`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE` → **1 条分歧、升级人工复核、退出码 1、引擎判定不翻转**。**这条分歧指向证据粒度而非引擎判定**：`eval_lcsc_reselection` 确实逐器件、逐字段比对了 `Value` / `Supplier Footprint` / `Manufacturer Part`（`PASS` = 20 个器件都至少比中一个字段且零差异），但**写进报告、给到模型的证据只有一行摘要**（范围 / 可核对数 / 字段名 / 来源）加空的 `violations`——逐器件比对结果不在证据里，模型无法独立复核「零差异」，只能相信引擎摘要或判不可判定。**结论：PASS 项交叉验证的瓶颈是证据粒度，不只是成本**；是否把中间事实（每器件比中的字段数、差异计数）写进证据属于**口径变更**（会改变证据文本、影响既有记录与测试），**本轮不做、留作待决策项**。未为「让它看起来一致」而重跑或换模型。记录归档在 `docs/crosscheck-runs/pass-sample/`，见该目录 README 第四节之四与第八节第 10 项。
> 2026-12-06 **设计方批准「先做 A，B」：加细 PASS 项证据 + 扩大 PASS 项抽样（本轮 32 次真实调用，零失败零不完整）**。**A（证据加细）**：`lcsc_reselection` 与 `runtime_lcsc_reselection` 共用 `_reselection_evidence_text`，按「加细可复核的中间事实、**不含属性原值**」实现——比对字段合计、差异项数、每器件比中字段数区间、按字段覆盖、「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」两类计数，≤30 器件时附逐器件明细；新增 12 项测试，全量 662 → **679 项全绿**。**三轮加细各由一次成立的模型异议推动**，`B1-27` 因此重跑三次（v2 / v3 / v4，各 4 次调用，全部归档未覆盖）：① 只加计数 → 模型指出「6 个器件只比中 2 个字段，未说明是哪两个」；② 加按字段覆盖与未比中字段名 → 模型指出「`Value` 只覆盖 14/20」；③ 核查 `cases/breath-led/runtime/evidence.json` 确认那 6 个器件（LED / Type-C / XH2.54 / LMC555 / TP4056）**库侧与工程侧都没有 `Value` 属性**——连接器、IC、LED 本来就没有「值」，于是「未比中 `Value`」这个说法**本身不准确**，改为区分两种情况 → **4/4 一致、0 分歧、0 升级、退出码 0**，四个模型的理由都明确引用了这一区分。**判定口径未变**（≥1 个字段可比且零差异即 `PASS`）；是否改为「值与封装都必须比中」属口径变更，**未做、待决策**。同一改动在案例 5 的 `PB-21` 上暴露更明显：`Value` 只比中 **27/294**，其余 267 个器件两侧均无该属性，已如实写进证据。过程中修掉检测器**第三处误报**（`PASS` 侧「不一致」，否定动词「未发现」离关键词 13 字、超出 6 字否定窗口）：新增 `_is_negated_by_verb`——只认否定动词短语、窗口 30 字、**不得跨分句边界**，不是放宽规则（无否定动词时真实矛盾照样命中），新增 5 项测试（该文件 41 → 46）。**B（扩大抽样，5 条 / 20 次调用）**：案例 1 `B1-15c`（BOM↔网表封装一致）**1 条分歧**——两个 deepseek 模型判 `UNVERIFIABLE`，理由是证据只有「比对 18 个器件封装一致」一句、无两侧取值与逐器件明细，与 `B1-27` 第一次**完全同型**，说明「PASS 项证据粒度不足」是**系统性问题**而非个案；案例 5 的 `PB-9` / `PB-11` / `PB-14` / `PB-21` **4/4 一致、零升级**。`bom_footprint_match` 的证据加细属新口径变更，**本轮不做**。**边界**：一致 ≠ 该 `PASS` 被证明正确——模型复核的是「判定与证据是否自洽」，看不到工程文件与编辑器。见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之五与第八节第 10–12 项。

> 2026-12-06 **设计方批准「要加细」：`bom_footprint_match` 的 PASS 证据加细 + `B1-15c` 重跑（4 次真实调用，1 一致 / 0 分歧 / 0 升级 / 退出码 0）**。上一轮 `B1-15c` 的分歧（两个 deepseek 模型判 `UNVERIFIABLE`：证据只有「比对 18 个器件封装一致」一句）与 `B1-27` 第一次**完全同型**。**这一类的加细口径与 `lcsc_reselection` 有意不同**：两侧封装取值**本身就是被比对的事实**，不写出来复核者无从判断，因此逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」；同时**必须写明比对口径**「只比尺寸码与 IC 封装族+引脚数，**不直接比完整字符串**——两侧完整封装名不同属正常」，否则复核者看到 `D1` 网表 `LED0603` vs BOM `LED0603-R-RD` 会误判为不一致。证据结构（原摘要句逐字保留）：摘要 → `范围 / 可比对 / 一致 / 差异 / 无法比较` 计数 →（有则）`BOM 缺位号 X 个（属 bom_netlist_match 职责，此处不判定）` → `比对口径` → `逐器件明细`（`_FOOTPRINT_DETAIL_LIMIT = 30`，超出只给聚合；范围内无器件写「（无器件进入比对）」），`PASS` 与 `FAIL` 两路共用 `_bom_footprint_evidence_text`。重跑后四个模型置信度均为 high、理由都直接引用了逐器件明细与口径句；`astra` / `sol` 还明确指出 `J1` / `J2` 不在本断言的比对范围内（与 `params.designators` 一致）。**加细前记录原样归档**在 `pass-sample/breath-led-b1-15c-evidence-v1/`，未覆盖。**基线判定零翻转**：案例 1 53 = 38 / 9 / 6、案例 3 35 = 32 / 0 / 3、案例 4 53 = 49 / 0 / 4；`docs/defect-injection*/result.json` 只记录 `fail_ids` / `detected`、**不含证据文本**，无需重生成。新增 7 项测试（`tests/test_bom_footprint.py` 18 → 25），全量 **679 → 686 项全绿**；正式记录累计 244 → **248** 次真实调用。**顺带暴露一处既有行为（判定口径，未改）**：`params.designators` 指向网表里不存在的位号时 `compared = 0` 却判 `PASS`（真空通过）——加细后证据会如实写「范围 0 个器件 …（无器件进入比对）」，是否改为 `UNVERIFIABLE` 属口径变更，**未做、待决策**。见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之六与第八节第 11 / 13 项。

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
| 嘉立创EDA专业版 | `lceda-pro` ≥ 4.1.118 | 现场采证、工程交接或重新生成工程时需要 |
| Node.js | ≥ 18 | 仅用 CLI 画板时需要 |

> 断言引擎直接解析已导出的工程文件（网表 JSON、BOM/坐标 xlsx、Gerber zip），**不需要启动 EDA 客户端**。这保证了评审复现的确定性——不依赖客户端版本、登录状态或桥接服务。
>
> 现场取证使用 `waitForPersistReady` 与 `waitForAllDocsConsistent` 等待项目保存和文档同步。仓库的归档案例可直接用 Python 检查。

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

# 对案例 3（独立最小工程）执行验收
PYTHONPATH=src python -m assertboard run cases/i2c-pullup-min

# 对案例 5（官方教程四层板，外部工程；证据已归档，无需本机装有 EDA 客户端）
PYTHONPATH=src python -m assertboard run cases/prompt-badge-4layer

# 同时输出机器可核验的 JSON 与人可读的 Markdown 报告
PYTHONPATH=src python -m assertboard run cases/breath-led \
    --json report.json --md report.md

# 静默模式（仅写文件，不打印摘要）
PYTHONPATH=src python -m assertboard run cases/breath-led --quiet --json report.json

# 列出全部断言类型
PYTHONPATH=src python -m assertboard kinds

# 查看单类断言的规格（摘要、参数说明、参数类型与示例）或导出 144 类全量规格 JSON
PYTHONPATH=src python -m assertboard kinds --describe pin_floating
PYTHONPATH=src python -m assertboard kinds --json > kinds.json

# 缺陷注入对照实验（案例 2）
PYTHONPATH=src python -m assertboard inject cases/breath-led \
    --json docs/defect-injection/result.json --md docs/defect-injection/report.md

# 缺陷注入对照实验（案例 3 独立工程）
PYTHONPATH=src python -m assertboard inject cases/i2c-pullup-min \
    --json docs/defect-injection-case3/result.json --md docs/defect-injection-case3/report.md

# 缺陷注入对照实验（案例 4：3.3V LDO 最小板；docs/defect-injection-case4/ 保留 F01–F26 原始归档，复跑输出到 tmp/）
PYTHONPATH=src python -m assertboard inject cases/ldo-3v3-min \
    --json tmp/defect-injection-case4/result.json --md tmp/defect-injection-case4/report.md

# 断言集质量量化（同一批注入缺陷上比较手写与模型断言集；docs/assertion-quality/ 是历史快照，复跑输出到 tmp/）
PYTHONPATH=src python -m assertboard quality cases/breath-led \
    --json tmp/assertion-quality/result.json --md tmp/assertion-quality/report.md

# 多模型交叉验证（分歧项升级为人工复核；需 API key）
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra \
    --json crosscheck.json --md crosscheck.md --record crosscheck-record.json

# 修复提案（只读，不写回工程）+ 回归验证
PYTHONPATH=src python -m assertboard repair cases/breath-led --regress \
    --json docs/repair/result.json --md docs/repair/report.md

# 运行测试套件（零依赖，当前数量见现行基线）
PYTHONPATH=src python -m unittest discover -s tests -v

# 运行时取证（重新采集；需本机装有 lceda-pro CLI；docs/runtime-evidence/ 是历史快照，复跑输出到 tmp/）
PYTHONPATH=src python -m assertboard runtime cases/breath-led \
    --out tmp/runtime-evidence/breath-led.json

# 案例 5（外部工程）：从上游仓库按固定 commit 拉取并核对逐文件哈希
python tools/fetch_official_4layer.py --dest /tmp/prompt-badge-4layer --verify-only
# 重新现场取证（需本机装有 lceda-pro CLI；工程副本不要放进本仓库）
PYTHONPATH=src python -m assertboard runtime cases/prompt-badge-4layer \
    --project /tmp/prompt-badge-4layer
```

### 安装为独立 CLI（可选）

```bash
# 方式一：直接从 GitHub Release 安装构建好的 wheel（无需 clone、不依赖 PyPI，版本号随已发布标签）
python -m pip install https://github.com/hyr106/assertboard/releases/download/v0.16.0/assertboard-0.16.0-py3-none-any.whl

# 方式二：在仓库内安装
pip install -e .          # 零运行期依赖；之后可直接用 assertboard 命令
assertboard kinds
```

不安装也完全可用：`PYTHONPATH=src python -m assertboard ...` 等价。

#### Windows 发布版快速验证

```powershell
git clone --branch v0.3.0 --depth 1 https://github.com/hyr106/assertboard.git
Set-Location assertboard
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\assertboard.exe --version
.\.venv\Scripts\assertboard.exe run cases/i2c-pullup-min
```

归档案例的预期结果为 35 条，32 通过、0 违反、3 需人工确认。要接入 Codex，在仓库根目录执行下面两条命令，再用 Codex 打开该仓库并选择 `assertboard` Skill。

```powershell
New-Item -ItemType Directory -Path .agents/skills -Force | Out-Null
Copy-Item -LiteralPath skill/assertboard -Destination .agents/skills -Recurse
```

验收自己的工程时，使用 `assertboard handoff`，传入保存好的 `.eprj3`、设计方确认的断言集和新作业目录。返回状态保存在 `gate.json`。 [工程交接复现](docs/upstream-agent/README.md#无人值守门禁)

**退出码**：`run` / `repair` 均为 `0` = 无违反项；`1` = 存在违反项或求值错误；`2` = 执行失败（路径不存在等）。
`repair --regress` 另有 `3` = **回归验证未通过**（出现新增违反或新增求值错误），可用于 CI 门禁。

### 案例 1 预期结果

运行 `PYTHONPATH=src python -m assertboard run cases/breath-led` 应输出（首行 `生成时间` 随运行时刻变化，下略）：

```
案例: breath-led

断言总数        59
通过 PASS       43
违反 FAIL       9
需人工确认      7
投板结论        不可投板（NO_GO）— 8 项阻断/重大问题未通过或关键项无法验证
可判定率        52/59 (88.1%)
阻断项          B1-3, B1-4a, B1-4b, B1-4c, B1-4d, B1-19, B1-21, B1-26

=== 违反项 ===
[FAIL][major] B1-3  R5（LED 限流）设计意图为 220Ω
       R5 | 图页 P1(1120,180) | PCB(20.701,21.463)mm | 期望 '220Ω' / 实际 '100Ω' | 立创编号 C22775 / 型号 0603WAF1000T5E

[FAIL][major] B1-4a  R6（CC1 下拉）设计意图为 0603 封装
       R6 | 图页 P1(340,620) | PCB(14.224,20.32)mm | 期望 '0603' / 实际 '0402' | 立创编号 C25905 / 型号 0402WGF5101TCE

[FAIL][major] B1-4b  R7（CC2 下拉）设计意图为 0603 封装
       R7 | 图页 P1(340,700) | PCB(17.78,20.32)mm | 期望 '0603' / 实际 '0402' | 立创编号 C25905 / 型号 0402WGF5101TCE

[FAIL][major] B1-4c  R6 在 PCB 上实际分配的封装应为 0603（板上封装，非器件库属性）
       R6 | 图页 P1(340,620) | PCB(14.224,20.32)mm | 期望 '0603' / 实际 'R0402' | 尺寸码 意图=['0603'] 板上=['0402']（PCB 实际封装与设计意图不符）

[FAIL][major] B1-4d  R7 在 PCB 上实际分配的封装应为 0603（板上封装，非器件库属性）
       R7 | 图页 P1(340,700) | PCB(17.78,20.32)mm | 期望 '0603' / 实际 'R0402' | 尺寸码 意图=['0603'] 板上=['0402']（PCB 实际封装与设计意图不符）

[FAIL][major] B1-19  U2 定时节点 N2_TH 必须含定时电阻端（标准无稳态拓扑要求 pin7 与 pin6 之间有 RB）
       net=N2_TH | 期望 '>=4 个成员' / 实际 '3 个'

[FAIL][blocker] B1-21  U2 的 DC(7脚) 与 TH(6脚) 之间必须经定时电阻 RB 相连（拓扑级精确判定，替代 B1-19 的成员数代理指标）
       net=N2_TH | 期望 "N2_DC 与 N2_TH 之间存在经 ['R'] 的通路" / 实际 '未找到通路' | 从 N2_DC 经 ['R'] 类器件可达 ['N2_DC']；N2_TH 上的器件为 C5(C), U2(U)；已排除网络 ['VCC', 'GND']

[FAIL][blocker] B1-26  板内供电网络 VCC 必须有供电来源：可直接接电池 BAT / Type-C 的 VBUS，或经电阻/电感等无源二端器件、或经器件的电源输出引脚接到入口网络；仅经 IC 的非电源输出引脚（如 TP4056 的 CE 使能脚）相连不算来源
       net=VCC | 期望 "VCC 必须有供电来源（直接接入口网络 ['BAT', 'VBUS']，或经无源器件 / 电源输出脚接到入口网络）" / 实际 '未找到任何供电来源' | VCC 成员: R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8；经 ['R', 'L'] 的无源通路不存在；唯一相连的多引脚器件经数据手册核对后都不是电源输出
       U3.8 | net=VCC | 图页 P1(400,310) | PCB(13.335,17.8943)mm | 期望 '电源输出脚' / 实际 'TP4056 的 8 脚不是电源输出' | 数据手册声明：8=CE

[FAIL][minor] B1-10  原理图同一图页内的器件不得相互重叠：任一器件的画布包围盒都不得与另一器件相交
       U3 | 图页 P1(350,300) | PCB(15.24,14.986)mm | 期望 'U3 与 U1 的画布包围盒不得相交' / 实际 'U3 × U1 relation=partial；交集 x[359.5,390.5] y[272.5,327.5]；重叠 31×55，方向 right' | 图页 P1；本接口是画布轴对齐包围盒的视觉初筛，不等同于符号本体轮廓碰撞或 DRC 结论

=== 需人工确认 ===
[UNVERIFIABLE][minor] [MANUAL_JUDGMENT] B2-1  LMC555 能正常起振
       补齐建议: 上电实测 U1/U2 pin3 输出波形，或外部 SPICE 仿真
[UNVERIFIABLE][minor] [MANUAL_JUDGMENT] B2-2  呼吸效果平滑（真 PWM 而非闪烁）
       补齐建议: 示波器抓 U2 pin5（CV）波形，确认占空比平滑起伏
[UNVERIFIABLE][minor] [MANUAL_JUDGMENT] B2-3  振荡频率 1.4Hz / 138Hz 是否符合意图
       补齐建议: 按 f=1.44/((R1+2R2)C) 核算，与需求对比
[UNVERIFIABLE][minor] [EVIDENCE_MISSING] B2-5  DFM 工艺问题
       补齐建议: 私有化环境下可启用；个人版需人工检查或使用板厂 DFM 工具
[UNVERIFIABLE][minor] [MANUAL_JUDGMENT] B2-6  U2 缺 RB 导致 C5 无充电回路，LED 将常亮不呼吸。需在原理图中补一个 RB（设计意图为 47kΩ）跨接 N2_DC 与 N2_TH
       补齐建议: 在原理图中于 U2 pin7 与 pin6/pin2 之间补接定时电阻 RB，重新导出网表后 B1-19 应转为 PASS
[UNVERIFIABLE][minor] [MANUAL_JUDGMENT] B3-8  电源网络（VBUS/VCC/GND）线宽 0.254mm 是否满足 TP4056 约 580mA 充电电流的载流与温升要求，需人工核算
       补齐建议: 按 1oz 铜厚、外层走线、允许温升 10K 核算 0.254mm 线宽的载流能力，与 580mA 充电电流及板内供电峰值电流比较
[UNVERIFIABLE][major] [EVIDENCE_MISSING] B1-27  换值或换封装后必须重新选型：器件的立创编号必须与它实际使用的值、封装自洽（工程属性与该立创编号在系统库中的属性一致）
       补齐建议: 补齐缺失的导出文件、运行时证据或系统库属性后重新运行断言
```

退出码为 `1`（存在违反项）。

> `B1-10` / `B1-27` 依赖**运行时取证**（`lceda-pro` CLI 在编辑器内调 `eda.sch_*` / `eda.lib_*`）。
> 默认只读归档证据 `cases/breath-led/runtime/evidence.json` 并校验工程文件清单哈希，
> 哈希对不上即 `UNVERIFIABLE`——工程改动后必须重新执行
> `PYTHONPATH=src python -m assertboard runtime cases/breath-led`。
> 环境变量 `ASSERTBOARD_RUNTIME` 可取 `archived`（默认）/ `fresh` / `auto` / `off`。

**违反项的定位粒度**：器件级违反项同时给出**图页坐标**（原理图单位，如 `图页 P1(1120,180)`）与
**PCB 坐标**（毫米，如 `PCB(20.701,21.463)mm`）；带引脚的违反项取**焊盘坐标**而非器件原点。
两个坐标系不可混用——PCB 坐标已与坐标文件（CPL）交叉核对一致（见 `tests/test_location.py`）。

**这 9 条违反项是本项目的核心实证**：R5 阻值、R6/R7 封装（库属性与板上两侧）与设计意图不符，
U2 定时回路缺失，板内 VCC 无供电来源，原理图上 U3 与 U1 器件重叠；
但 ERC 0 error、DRC 0 项错误、网表连通性正常——**现有工具链查不出，只有意图断言能查出**。

**9 条可机械判定的 PCB 层断言（B3-0~B3-7、B3-9）全部 PASS，且每条都有具体证据**：板框 40.005×29.997mm、
2 个铜层、75 个焊盘网络与网表逐脚一致、16 个网络铜连通（198 段走线 + 11 个过孔）、75 个焊盘中心均在板框内、
20 个器件坐标/层/角度与坐标文件一致（容差 0.05mm）、最小线宽 0.254mm ≥ 规则下限 0.127mm、
过孔孔径 0.305mm ≥ 0.2mm、1580 行记录解析失败 0 条。其中 198 段走线与练习记录中自动布线产出的导线数**独立吻合**。

> PCB 层断言不是"再查一遍 DRC"。它直接解析 `.epcb2` 工程文件重建几何与网络，
> 不依赖 DRC 报告（可能是缓存），因此能独立回答"焊盘网络是否与原理图同步""铜是否真的连上"。

### 各案例预期结果

| 案例 | 状态 | 预期结果 |
|---|---|---|
| 案例 1 `breath-led` | ✅ **可运行** | 53 断言：37 PASS / 9 FAIL / 7 UNVERIFIABLE，退出码 1（`B1-27` 自 2026-12-16 起为 UNVERIFIABLE，见上） |
| 案例 2 缺陷注入对照实验 | ✅ **可运行** | 13 种注入缺陷检出 13 种（100%），对照组零误报，退出码 0 |
| 案例 3 `i2c-pullup-min` | ✅ **可运行** | 35 断言：32 PASS / 0 FAIL / 3 UNVERIFIABLE，退出码 0；另有 6 种注入缺陷全部检出的对照实验（含板上封装错误） |
| 案例 4 `ldo-3v3-min` | ✅ **可运行** | 54 断言：49 PASS / 0 FAIL / 5 UNVERIFIABLE，退出码 0（`D2-7` 自 v0.9.117 起因本板零过孔改判 UNVERIFIABLE）；另有 27 种注入缺陷全部检出的对照实验（类别级覆盖 26 / 27）。**被测工程由本 Agent 自产自验，不是第三方画板 Agent 产出** |
| 案例 5 `prompt-badge-4layer`（官方教程四层板） | ✅ **可运行** | 21 断言：**17 PASS / 2 FAIL / 2 UNVERIFIABLE**，退出码 1。外部工程（`runtime_only`）：证据已归档，**不需本机装有 EDA 客户端**；上游仓库无 LICENSE，故**只归档报告、派生事实与逐文件 SHA-256**。FAIL 为 `PB-3`（PCB DRC 严格口径，1 条 `Netlist Error`）与 `PB-18`（PCB 侧严格立创编号口径，`U6` 编号为空）；UNVERIFIABLE 为 `PB-20`（贴片库有货无 API 可取证）与 `PB-21`（267 个器件两侧均无 `Value`，未能全部比对，2026-12-16 起）。报告见 [`docs/official-4layer/report.md`](docs/official-4layer/report.md) |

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

### 已知缺陷（如实记录，未修正）

**缺陷 A：器件选型偏差**

| 位号 | 设计意图 | BOM 实际值 | 影响 |
|---|---|---|---|
| R5（LED 限流） | 220Ω | **100Ω** | 3.7V 下 LED 电流约 17mA，LMC555 输出能力约 100mA，安全可接受，但偏离原设计 |
| R6/R7（CC 下拉） | 0603 | **0402** | 焊盘跨距 34mil 而非 60mil，布局尺寸估算曾因此出错 |

根因：选型阶段使用模糊关键词搜索，拿到立创编号后未用 `getByLcscIds` 核对 `Value` 与 `Supplier Footprint`。

**缺陷 B：U2 定时回路缺失（功能性缺陷，2026-12-05 由模型断言检出）**

| 项 | 内容 |
|---|---|
| 现象 | `N2_TH` 网络仅含 `C5.1`、`U2.2`、`U2.6`，与 VCC 之间无任何通路 |
| 根因 | U2 缺少跨接 pin7(DC) 与 pin6(TH) 的定时电阻 RB；实际只放了 R4（47kΩ）且接在 RA 位置 |
| 后果 | **C5 无充电回路 → U2 不振荡 → LED 常亮，无呼吸效果** |
| 检出者 | `gpt-6.2-astra` 生成的 G-17；已补为手写断言 B1-19 |
| 为何工具链全通过 | ERC 只查电气规则，DRC 只查几何/间距，均不涉及「拓扑是否完整」 |

标准 555 无稳态拓扑要求 `VCC-[RA]-pin7-[RB]-pin6/2-[C]-GND`。
U1 完整（R1=RA、R2=RB、C1）；U2 缺 RB。

**这两类缺陷是本项目最直接的样本**——ERC/DRC 全部通过，只有意图断言能检出。
缺陷 B 还额外证明：**手写断言同样有盲区，模型生成能补上遗漏**。

### 案例 2：缺陷注入对照实验（已实现）

量化断言集对**已知缺陷**的检出能力。完整结果见
[`docs/defect-injection/report.md`](docs/defect-injection/report.md)。

**注入方式（如实声明）**：复制案例 1 工程文件后，用脚本精确改写导出文件与 PCB 文件
（网表 JSON / `.epcb2` / BOM xlsx / 坐标 xlsx / Gerber zip），**未操作 EDA 客户端**；
源案例目录只读。每次注入后回读真实数据校验，校验不通过直接报错。

```bash
PYTHONPATH=src python -m assertboard inject cases/breath-led \
    --json docs/defect-injection/result.json --md docs/defect-injection/report.md
```

| 指标 | 结果 |
|---|---|
| 检出率 | **13 / 13 = 100%** |
| 有预期断言的缺陷命中 | 13 / 13 |
| 对照组（不注入任何缺陷）新 FAIL | **无（零误报）** |
| 完全未检出 | 无（D02 曾是盲区，2026-12-05 已由 `B1-15c` 检出，见下） |
| 源案例被修改 | 无（文件哈希前后一致，由测试固化） |

**D02 从盲区到检出的经过（如实记录）**：D02 把 R8 的网表封装由 0603 改成 0402，而 BOM 仍是 `R0603`。
它长期检不出来，被如实记为断言集盲区——因为意图只规定了 R6/R7 的封装，没有规定 R8。
本轮实测发现**它不需要知道 R8 的设计封装就能检出**：BOM 与网表互相矛盾本身就是交付物缺陷，
引擎的 `bom_footprint_match` 早有能力（案例 3 的 `C1-8c` 在用），缺的只是意图依据。
**设计方确认交付要求包含「BOM 中的封装必须与网表一致」后**，案例 1 新增 `B1-15c`
（限定 18 个命名体系可比的器件，J1/J2 连接器跨来源不可比、仍需人工核对）：
对照组 PASS（零误报）、D02 FAIL、零连带。**补的是意图依据，不是凭经验补断言**——
修订留痕见 [`cases/breath-led/assertions-amendments.md`](cases/breath-led/assertions-amendments.md)。

**三类只有 PCB 层能检出的缺陷全部命中**：

| 缺陷 | 网表层 | ERC/DRC | PCB 层断言 |
|---|---|---|---|
| PCB 未与原理图同步（C1.2 焊盘网络被改） | 查不出（网表自洽） | 通过 | ✅ B3-2 |
| 网络未布通（删除 N2_LED 全部走线） | 查不出 | DRC 报告可能是缓存 | ✅ B3-3 |
| 器件摆出板框（J2 移到板外） | 查不出 | 依赖 DRC 规则 | ✅ B3-4 + B3-5 |

**附带检出全部核实为真实连带影响，不是误报**：改网表会让 PCB 同步断言 FAIL；
改焊盘网络或移动器件会让该网络铜连通性 FAIL。

**这项实验本身踩过一个坑**：D07（PCB 未同步）最初显示"漏检"，
实际是注入脚本对 `PAD_NET` 记录取不到位号、**注入根本没有生效**。
现在每个缺陷都有注入后回读校验，校验不通过直接抛 `InjectionError`，
不允许把"脚本跑完"当成"注入成功"。

### 案例 3：i2c-pullup-min（独立最小工程，已实现）

案例 2 派生自案例 1，评审可能视为非独立案例。案例 3 是**完全独立设计、由 CLI 重新画板**的工程：
一块最小 I2C 从机板（AT24C02 EEPROM + 4 针接口 + 2 只 4.7kΩ 上拉 + 100nF 去耦），
30×20mm 双面板，5 器件 / 4 网络 / 18 引脚。

```bash
PYTHONPATH=src python -m assertboard run cases/i2c-pullup-min
```

实测结果：**35 条断言 / 32 PASS / 0 FAIL / 3 UNVERIFIABLE**，退出码 `0`。

| 断言组 | 条数 | 覆盖内容 |
|---|---|---|
| C1-0~C1-9b | 23 | 器件数、18 个引脚归属、零悬空、阻值/封装/立创编号、GND 成员数、4 条拓扑断言、BOM/CPL 交叉验证、**BOM 封装与网表封装一致性（C1-8c）**、生产文件 |
| C2-0~C2-9 | 10 | 板框、铜层、焊盘同步、铜连通性、越框、坐标交叉验证、线宽、过孔、解析完整性、**板上封装（C2-9，只断言 U1）** |
| C3-0~C3-1 | 2 | 上拉阻值匹配、GND 铺铜连通性（人工确认） |

**本案例的核心价值不是"全部通过"，而是它证伪了两个此前无法检验的假设。**

案例 1 的 20 个器件全在顶层且角度为 0，因此「旋转方向」与「底层是否镜像」
这两个坐标变换假设**无法从数据证伪**。案例 3 刻意把 C1 放在**底层并旋转 90°**：

| 器件 | 层 | 角度 | pad1 与坐标文件误差 |
|---|---|---|---|
| C1 | BOTTOM | 90° | 0.0000 mm |
| 其余 4 个 | TOP | 0° | 全部 ≤ 0.0004 mm |

结论：**逆时针旋转、底层不镜像**的坐标变换公式成立。若公式有误，`pcb_cpl_match` 会 FAIL 而不是给出错误 PASS。

**降级路径首次在真实数据上验证**：本板 GND **只靠底层覆铜连通、不走线**
（U1 的 GND 焊盘各加一个过孔下到底层，由覆铜汇接）。默认口径下引擎不解释铺铜几何，
因此 `pcb_net_routed` 对 GND 返回 **UNVERIFIABLE 并附人工确认方法**，而非误报"未布通"，
也没有因为铺铜存在就谎称连通。其余 3 个网络（SDA / SCL / VCC）正常判为连通。

> 这条设计是刻意的（见 `cases/i2c-pullup-min/intent.md` 第 4 节）：
> 若这两处被误判，本案例的验收即为失败。

**本案例暴露并修复了两个解析器缺陷**（均由真实数据触发，案例 1 无覆盖）：

| 缺陷 | 现象 | 修复 |
|---|---|---|
| 底层器件焊盘层误判 | C1 在底层，但按封装库 PAD 记录的 `layerId=1` 判为顶层 → 底层 VCC 走线被判不导通 → VCC 假分裂（与 DRC 0 错误矛盾） | 贴片焊盘的实际层由**器件所在面**决定；通孔焊盘与过孔仍按 `layerId=12` 跨层 |
| 墓碑记录变幽灵过孔 | 删除图元后 `.epcb2` 残留空 body 记录，6 条空 VIA 被解析成 `(0,0)`、孔径 0 的过孔 → `pcb_via_size` 会误报 FAIL | 所有解析循环跳过空 body 记录；空 body **不计为解析失败**（`empty_body` 独立统计） |

两项修复均经**变异检验**确认有约束力：撤销底层焊盘层修正 → 5 项测试失败；
撤销墓碑过滤 → 4 项测试失败；还原后全通过。

**对覆铜表示的认知修正（实测）**：`POUR` 记录是**边框**（含 `netName` / `layerId` / `path` / `name` / `pourType`），
不等于实际铜皮；`POURED` 记录的 `pourFill` 才是裁剪后的**实际铜皮**（含 ARC 段）。
本板实测 1 条 `POUR`（`GND_BOTTOM` / GND / layer 2 / SOLID）与 1 条 `POURED`（`fill_count > 0`）。
因此此前"无法获得实际铜皮"的说法需修正为：**实际铜皮可获得，但几何解释（含 ARC 段与孤岛裁剪）尚未实现，
当前按降级处理**——这是待评估的后续项，不是数据不可得。

**已知遗留（如实记录）**：原理图 ERC 有 1 条库侧 warning（`ATTRMATCHCODE`，C1），无 error / fatalError；
电气数据（Value / 封装 / 立创编号）读取正确。板上曾删除 GND 走线与过孔，
`.epcb2` 残留 29 条空 body 的 LINE 与 6 条空 body 的 VIA 墓碑记录（不含数据，解析器正确忽略）。

**我也写错过一条断言**：初稿的 C1-7e「A0 不得连到 VCC」在原理上必然 FAIL——
A0 按意图就接 GND，而去耦电容 C1 使 GND↔VCC 之间存在通路。地址引脚的归属已由 C1-1 覆盖，
该断言没有新增判定能力，已删除（断言数 34 → 33）。这与案例 1 的 B1-24 是同类错误：
**断言必须对应意图中的一条独立要求，不能靠"看起来合理"来凑数**。

### 案例 3 的缺陷注入对照实验（已实现）

案例 2 的 13 种注入缺陷全部派生自案例 1。为验证断言集在**另一块独立工程**上同样有效，
案例 3 另做了一组注入实验，完整结果见
[`docs/defect-injection-case3/report.md`](docs/defect-injection-case3/report.md)。

```bash
PYTHONPATH=src python -m assertboard inject cases/i2c-pullup-min \
    --json docs/defect-injection-case3/result.json --md docs/defect-injection-case3/report.md
```

| 指标 | 结果 |
|---|---|
| 注入缺陷数 | 5 |
| 检出数 | **5 / 5 = 100%** |
| 对照组（E00，不注入）新 FAIL | **无（零误报）** |
| 源案例被修改 | 无（缺陷注入只作用于临时副本） |

| 编号 | 缺陷 | 层 | 检出断言 |
|---|---|---|---|
| E01 | I2C 上拉缺失（R1 的 VCC 端悬空） | netlist | C1-7a（拓扑级）+ C1-1 / C1-2 |
| E02 | I2C 地址引脚配置错误（A0 由 GND 改 VCC，地址 0x50→0x51） | netlist | C1-1 / C1-6 |
| E03 | 封装与 BOM 不匹配（BOM 中 R1/R2 封装 0603→0402） | bom | C1-8c（`bom_footprint_match`） |
| E04 | PCB 网络未布通（删除 SDA 全部走线） | pcb | C2-3 |
| E05 | PCB 未与原理图同步（U1.5 焊盘网络 SDA→VCC） | pcb | C2-2 |

这组实验补上了案例 2 未覆盖的三类缺陷：**I2C 上拉缺失、地址冲突成因、封装与 BOM 不匹配**。

两点如实说明：

- **E02 不是真正的「两个从机地址相同」冲突**——本板只有一个 I2C 从机，无法构造地址冲突；
  此处注入的是地址冲突的**成因**（地址引脚配置错误），报告中原样标注。
- **E03 的检出断言 C1-8c 并非为这条缺陷而补**——它的意图来源是「交付要求：交叉验证」，
  与 C1-8a 同源。补断言前 E03 实测未检出，这一缺口如实记录在案。

### 案例 4：ldo-3v3-min（3.3V LDO 最小板，CLI 现场绘制 + 零人工介入验收）

案例 4 由**同一个 Agent 用 `lceda-pro` CLI 现场绘制、并由同一 Agent 自行验收**——
这一点必须如实标注：自产自验缺乏独立性，因此它的价值不在「通过了」，
而在**它把引擎逼出了两个真实问题**，以及**缺陷注入给出了独立性证据**。

板子：AMS1117-3.3 LDO + 2×10µF + 1kΩ + 红色 LED + 2 个 XH2.54-2P 接口，
30×20mm 双面板，7 器件 / 5 网络 / 20 焊盘，42 段走线全在顶层、零过孔、零铺铜。
纪律是**先写意图与断言、再画板**：53 条断言在画板前写好并冻结哈希（v0.6.0 以 `D1-11` 补入 `led_current_limit_resistor` 后为 54 条，留痕见 `cases/ldo-3v3-min/assertions-amendments.md`）。

```bash
PYTHONPATH=src python -m assertboard run cases/ldo-3v3-min
```

实测结果：**54 条断言 / 49 PASS / 0 FAIL / 5 UNVERIFIABLE**，退出码 `0`。

5 条 UNVERIFIABLE：D1-8d（VIN 经 U1 到 3V3——引擎建模边界，见下）
+ D2-7（`pcb_via_size`：本板零过孔，旧口径「核对 0 个过孔」判 PASS 自 v0.9.117 起改判 UNVERIFIABLE）
+ D3-0 / D3-1 / D3-2（温升纹波、输出电容 ESR 稳定窗口、LED 亮度，需人工核算）。

首次运行是 **48 PASS / 2 FAIL / 3 UNVERIFIABLE（退出码 1）**，两条 FAIL 都不是板子缺陷：

| 首次 FAIL | 真实原因 | 处置 |
|---|---|---|
| D1-8d `topology_path` VIN→3V3 via `["U1"]` | **引擎缺陷**：拓扑模型按约定不把多引脚器件当可穿越边，旧实现把「引擎无法穿越 IC」误报成「板子没有这条通路」 | 改引擎：`via` 只匹配到跨接多网络器件且无可穿越边时判 **UNVERIFIABLE 并写明原因**；守住两条边界（via 中仍有可穿越边必须 FAIL；via 完全匹配不到器件必须 FAIL）；新增 6 项测试，案例 1/3 基线不变 |
| D1-10a `production_file` 要求 Gerber 含 `drl` 层 | **断言过度规定**：本板零过孔零通孔，客户端一键导出不生成钻孔文件（包内 12 条目，有 `Gerber_DrillDrawingLayer.GDD` 无 DRL）；意图未要求板上有孔 | 修订 `require_layers` → `["gtl","gbl","gko"]`，写入 `cases/ldo-3v3-min/assertions-amendments.md`（记录画板前冻结哈希与修订后哈希；板子一个焊盘一条走线都没改） |

**处置原则：不削弱断言，只修引擎缺陷与过度规定。**

#### 案例 4 的缺陷注入对照实验（已实现）

```bash
# 复跑现行 27 种缺陷；docs/defect-injection-case4/ 保留 F01–F26 原始归档，勿把输出指回该目录
PYTHONPATH=src python -m assertboard inject cases/ldo-3v3-min \
    --json tmp/defect-injection-case4/result.json --md tmp/defect-injection-case4/report.md
```

| 指标 | 结果 |
|---|---|
| 注入缺陷数 | 27（F01–F27）+ 对照组 F00 |
| 检出数 | **27 / 27 = 100%** |
| 有预期断言但未命中 | 无 |
| 对照组（F00，不注入）新 FAIL | **无（零误报）** |
| 断言**类别**覆盖 | **26 / 27 类被触发**（仅 `manual_confirm` 按设计不可机械触发） |
| 断言**条目**覆盖 | 33 / 54 条被触发 |

第一批（F01–F12）跑完后做了覆盖分析，发现当时 26 类断言里有 **9 类从未被触发**，
于是补了第二批（F13–F25）专门覆盖盲区——**100% 检出率如果只靠几类断言刷出来，没有意义**。
第三批只加了 F26（网表文件损坏）：它此前会让引擎直接崩溃、只能记成「执行出错」，
本轮修好引擎容错之后，它才有资格作为「可检出的缺陷」进入实验。
v0.6.0 追加 `D1-11`（`led_current_limit_resistor`）时又补了 F27（LED 无限流电阻，命中 `D1-11`），
案例 4 现为 **27 个非对照缺陷 27/27 检出**、类别级覆盖 26 / 27、条目级覆盖 33 / 54。
现行结果归档于统一缺陷注入基准 [`docs/defect-injection-unified/`](docs/defect-injection-unified/README.md)；
[`docs/defect-injection-case4/`](docs/defect-injection-case4/report.md) 保留 F01–F26 时点的原始归档（26 / 25 / 32 等为当时口径），复跑命令写到 `tmp/defect-injection-case4/`，不覆盖该归档。

本板特有风险与对应缺陷：

| 本板特有风险 | 缺陷 | 检出断言 |
|---|---|---|
| 散热 tab 与 pin2 同名 VOUT，漏接 | F02 | D1-3 `same_name_pins` |
| LED 极性反接 | F03 | **只有** D1-1 引脚归属（见下） |
| 板上封装被换成错误封装（此前一直没做；案例 3 现已补 E06 / C2-9） | F08 / F24 | D2-9e / D2-9a `pcb_component_footprint` |
| 不铺铜场景下的「网络未布通」 | F05 | D2-3 `pcb_net_routed`（**不铺铜场景首次拿到真实 PASS/FAIL 数据**；案例 3 只验证了铺铜 → UNVERIFIABLE） |
| 零过孔板上的过孔工艺下限 | F23 | D2-7 `pcb_via_size`（本板原本 0 个过孔，只能靠「新增违规过孔」触发） |

三点如实记录：

1. **F03 的预期我写错过一次**：首轮把 D1-7b（GND 成员数 6）写进预期，实测未命中。
   原因是极性互换后 GND 与 LED_A 的成员数都不变（6→6、2→2）——
   **成员数代理指标对极性反接完全无效**，只有引脚归属断言能检出。
   已更正预期并在缺陷 note 中写明；板子与断言集均未改动。
2. **F08 / F24 是简化注入**：只改封装文档标题（板上封装名），不改焊盘几何，报告中如实标注。案例 3 的 `E06` 同为简化注入。
3. **两个曾经的口径缺口已修复（用测试锁住修复后的行为）**：
   - F19 把网表截断成空 JSON 时，`all_components_lcsc` 曾因「核对 0 个器件」判 PASS（**真空通过**）
     → 现改为 **ERROR（证据缺失）**，由 `tests/test_robustness.py::TestEmptyNetlist` 锁住，防止被改回真空通过；
   - F26（非 JSON 网表）曾让引擎直接崩溃、这类缺陷根本无法检出
     → 现已容错：依赖网表的断言降级为 **ERROR**，由生产文件断言 D1-10b 检出，
     且**不把证据缺失误报成板子缺陷**（F26 的新 FAIL 只有 D1-10b 一条）。

D1-8d 在任何注入下都**不会**变成 FAIL（`test_multinet_via_assertion_never_false_fails` 固化）——
这正是引擎降级修复的回归防线。

现行完整结果见统一缺陷注入基准 [`docs/defect-injection-unified/README.md`](docs/defect-injection-unified/README.md)；
[`docs/defect-injection-case4/report.md`](docs/defect-injection-case4/report.md) 与
[`docs/defect-injection-case4/coverage.md`](docs/defect-injection-case4/coverage.md) 为 F01–F26 时点的原始归档。

### 案例 5：prompt-badge-4layer（官方教程四层板，外部工程；4(a) 已落地）

被测对象：官方《四层板 AI 设计教程》配套的提示符徽章 4 层板——
96.5×49.5mm、294 器件、CH32V203C8T6 + 2×HT16K33A + LSM6DS3TR-C、256 颗 LED 点阵。

**它与前四个案例的区别**：

- **外部工程**：来自上游仓库 `easyeda/using-easyeda-cli-to-design-pcb-with-ai`（`board/rev3-4layer`），
  按固定 commit `84560a0` 拉取；**上游无 LICENSE**，所以本仓库**只归档验收报告、派生事实与逐文件 SHA-256**，
  不搬运工程文件（`tools/fetch_official_4layer.py` 可一键复现并逐文件核对哈希，不一致即退出 1）。
- **`runtime_only`**：断言全部依赖编辑器内取证（网表 / 生产数据 / 覆铜 / 叠层 / DRC / 库），
  案例目录里**没有**导出网表、BOM、坐标与 PCB 文件；`engine.build_context()` 为此支持缺网表运行，
  并把外部工程来源（repo / commit / path）写进上下文，**非 `runtime_only` 的既有行为不变**（缺网表仍报错）。
- **官方验收清单逐条对齐**：DRC 为 0、叠层 L1/In1-GND/In2-5V/L4、每颗料有立创编号且贴片库有货、
  256 颗 LED 网表连通、Gerber/BOM/坐标文件非空。

**运行命令**（证据已归档，不需本机装有 EDA 客户端）：

```bash
PYTHONPATH=src python -m assertboard run cases/prompt-badge-4layer \
    --json docs/official-4layer/result.json --md docs/official-4layer/report.md
```

**实测结果**：21 条断言 = **17 PASS / 2 FAIL / 2 UNVERIFIABLE**（2026-12-16 起 `PB-21` 按「声明字段须两侧都比中」口径改判为 UNVERIFIABLE），退出码 `1`。

> 2026-12-26 归档刷新：用现行 CLI 从归档证据重算重写 `docs/official-4layer/{result.json,report.md}`（**未重新采集运行时证据**），判定保持 **17 PASS / 2 FAIL / 2 UNVERIFIABLE**、退出码 `1`；补齐 `decidability`（可判定 19/21 = 90.5%）、`release`（投板结论 `NO_GO`：阻断项 PB-3 / PB-18，待确认项 PB-20 / PB-21）、`runtime_provenance`（`source=archived`）与逐条 `severity` / `[EVIDENCE_MISSING]` 字段，报告新增「投板结论」「运行时取证来源」两节并更新生成时间。

| 项 | 实测事实 |
|---|---|
| 板尺寸 | 3800×1950 mil = **96.52×49.53 mm**（断言容差 ±0.05mm） |
| 铜层 / 覆铜 | 铜层 4；L1=GND、In1=GND、**In2=5V**、L4=GND |
| 网表 | 原理图 294 器件 / PCB 295（仅 PCB 有 `U6` 嘉立创二维码 `JLC-QRCODE-5x5`，0 焊盘、无立创编号）；294 个共有器件**引脚级差异 0** |
| LED 矩阵 | `LED1..LED256`，行网 `LROW0-7` / `RROW0-7`、列网 `COL0-15` / `COL16-31`；256 颗 2 脚全接，**256 个（行,列）交点无缺无重** |
| 网络 / 布线 | 74 个网络，**未布线 0** |
| 生产数据 | Gerber 513,020 B；PCB BOM 19 行（分组，数量合计 295，`U6` 行缺编号）；原理图 BOM 18 行（合计 294）；坐标文件 127,988 B（295 数据行） |
| 立创编号 | 18 个唯一编号（Basic 10 / Extended 8）**全部命中系统库**；`otherProperty` **无任何库存字段** |
| ERC | 0 error / 0 fatalError + 2 warning（`ATTRMATCHCODE` U1、`CHECKFLOATPIN`） |
| PCB DRC | `state=failed totalCount=1 failedItems=0`，8 个分组只有 `Netlist Error=1`（`Import Changes`） |

**两条 FAIL 都是真实口径差，不是引擎误报**，处理方式是**严格口径与豁免口径两条断言并存**：

| 断言 | 口径 | 结果 |
|---|---|---|
| `PB-3` `pcb_drc_detailed_clean` | 严格：DRC 违规必须为 0 | ❌ **FAIL**（1 条 `Import Changes / Netlist Error`：PCB 与原理图网表不一致） |
| `PB-4` `pcb_drc_groups` | 豁免 `Netlist Error` 后其余分组必须为 0 | ✅ PASS（并注明「需评审方确认」） |
| `PB-18` `lcsc_coverage`（PCB 侧） | 严格：每颗料必须有立创编号 | ❌ **FAIL**（`U6` 编号为空） |
| `PB-19` `lcsc_coverage`（PCB 侧，豁免 `U6`） | 豁免二维码器件 | ✅ PASS |

**2 条 UNVERIFIABLE 如实标注**：

- `PB-20`「18 个立创编号在嘉立创贴片库是否都有货」——`LIB_Device.getByLcscIds` 返回的 `otherProperty` **没有库存字段**，`doc api --search stock` 0 命中，**无 API 可取证**，因此案例 5 仍如实保留人工确认项、不伪装成 PASS。现已提供**离线供应快照 + `lcsc_supply_status` 断言**：归档 `supply-snapshot.json` 后即可机械判定库存/生命周期/成本，无快照时仍 `UNVERIFIABLE`（见 [docs/device-snapshots.md](docs/device-snapshots.md)）。
- `PB-21`「换值或换封装后必须重新选型」——`Value` 只在 27/294 个器件两侧都比中，其余 **267 个器件两侧均无 `Value`**，按 2026-12-16 口径「声明字段须两侧都比中」判为未能比对（`EVIDENCE_MISSING`），不伪装成 PASS。

**新增的 12 类断言（35 → 47）**：`runtime_board_size`、`runtime_component_count`、
`netlist_source_consistency`、`led_matrix_connectivity`、`pcb_pour_net`、`manufacture_files_nonempty`、
`bom_quantity_matches_components`、`key_part_present`、`lcsc_coverage`、`nets_all_routed`、
`pcb_drc_groups`、`runtime_lcsc_reselection`（第 12 类让外部工程也能表达「换值/换封装必须重新选型」）。

**取证口径与纪律**：

- 证据逐项 `try/catch`，生产探针失败只记 `errors.__probe__`，不影响已有证据；**证据缺失一律 `UNVERIFIABLE`，绝不当作通过**。
- 归档证据只对 `production_detail_prefixes` 声明的前缀（本案例为 `LED`）保留**引脚级**明细，
  其余器件只留 BOM 级属性 + `pinCount` + `pinDetail:false`——避免把整份网表落进归档。
- **图层解析以叠层为权威**：`pcb_Layer.getAllLayers()` 是图层清单（含未使用的 Inner3+，且对内外层一律报 `SIGNAL`），
  只有 `getStackup()` 带 `kind: copper` / `layerType` / `zIndex`。首次运行曾因此把 `In2` 错解析成底层铜层而**误报 FAIL**，
  已修正；解析不出或图层不在叠层里一律 `UNVERIFIABLE`。
- **官方「BOM 导出 295 行」CLI 复现不了**（`getBomFile` 只能导出 19 行分组 BOM，数量合计 295），已在 `cases/prompt-badge-4layer/intent.md` 如实记录。

完整报告见 [`docs/official-4layer/report.md`](docs/official-4layer/report.md)，案例说明见
[`cases/prompt-badge-4layer/intent.md`](cases/prompt-badge-4layer/intent.md)，验收表见 D18 节。

## 五、技术底座结论（详见 `docs/practice-log.md`）


### 可机械判定的断言类型（均有实测依据）

| 断言类型 | 判定依据 | 可靠性 |
|---|---|---|
| 网表连通性 | 网表 `pinInfoMap[pin].net` | 高（2 次独立交叉验证） |
| 引脚悬空 | 同上，`net` 为空 | 高 |
| 器件值 / 封装 / 立创编号 | 网表 `props` 的 `otherProperty` | 高 |
| 电源地符号连接 | 同网表 | 高 |
| BOM / 坐标文件与网表一致 | xlsx 解析 vs 网表 | 高 |
| 生产文件完整性 | 魔数 + zip 条目 + 层清单 | 高 |
| **PCB 板框 / 铜层** | `.epcb2` 的 `POLY`(layerId=11) 与 `LAYER` 记录 | 高（与设计说明 40×30mm 吻合） |
| **PCB 焊盘网络同步** | `.epcb2` 的 `PAD_NET` 记录 vs 网表逐脚比对 | 高（75/75 一致） |
| **PCB 铜连通性** | 走线/过孔/焊盘几何重建，不采信 DRC 报告 | 高（注入缺陷全部检出，见下） |
| **PCB 器件坐标 vs 坐标文件** | `COMPONENT` 记录 vs CPL，同时自校验坐标变换 | 高（案例 1：20/20；案例 3：5/5，含底层 90° 器件，误差 ≤0.0004mm） |
| **PCB 线宽 / 过孔尺寸** | `LINE.width`、`VIA.holeDiameter` | 高 |
| **PCB 解析完整性** | 逐行解析统计（`ParseStats`），区分解析失败与空 body 墓碑记录 | 高（案例 3：703 行，失败 0 条，空 body 37 条） |
| 器件重叠 / 图元越框 / DRC 间距 | `sch_Drc.check`、`pcb_Drc.check`（需 CLI） | 高（案例 1 已在练习中实测） |
| 布通率 | `getAutoJobStatus` 的 `routabitity`（需 CLI） | 高 |

### 违反项定位：图页 + 双坐标系

违反项要能直接拿去改板，必须同时给出「在原理图哪儿」和「在板子上哪儿」。

| 字段 | 含义 | 来源 |
|---|---|---|
| `sch_page` / `sch_x` / `sch_y` | 图页名与图页坐标（**原理图单位**） | 解析 `.esch2` |
| `pcb_x_mm` / `pcb_y_mm` | 板内坐标（**毫米**） | 解析 `.epcb2`；带引脚时取**焊盘坐标**，否则取器件原点 |

三条实现约束（均由测试固化）：

1. **两个坐标系不可混用**——PCB 坐标与坐标文件（CPL）交叉核对一致，否则说明单位换算错了。
2. **定位是呈现层，不得改变判定**——定位补全在 `evaluate` 出口统一做；
   原理图缺失时判定原样返回，只是没有图页定位；补定位内部抛异常也不得让判定变成 `ERROR`。
3. **只补空字段**——求值器已填的定位不被覆盖；没有位号的违反项（如纯网络级）不补。

原理图取证的两个坑（均由真实数据触发并固化为测试）：`.esch2` **最后一块才是图页本体**；
没有位号的 `COMPONENT` 是**电源/地符号**，不得当成器件。

### 解析器自证不够：与官方 format validate 交叉验证

`pcb_parse_integrity` 只能证明「我的解析器没丢记录」，**无法证明「我读到的记录数是对的」**——
解析器自己统计自己，天然有自证嫌疑。

因此新增第 26 类断言 `pcb_format_crosscheck`，用官方 `lceda-pro format validate`
（**独立实现**）反查本解析器的三项结构性计数：

| 项 | 官方 | 本解析器 | 案例 1 | 案例 3 |
|---|---|---|---|---|
| 文件记录数 | `input.records` | `parse_stats.lines` | 1580 | 703 |
| 文档数 | `docs` 数量 | `doc_count` | 33 | 13 |
| PCB 文档记录数 | 最后一个 PCB 文档的 `records` | `board_doc_records` | 536 | 273 |

两个案例实测**三项全部一致**（见 `tests/test_format_crosscheck.py`，CLI 可用时真跑）。

三条边界，均由测试固化：

1. **只比对结构性事实，不采纳字段级 error / warning**——实测官方在 lenient 模式下
   对编辑器自己产出的正常工程仍报 5 条 `SCHEMA_REQUIRED`（缺 `preferenceConfig` / `display`）。
   把它们当门禁会把正常工程判成损坏。
2. **计数不一致即 FAIL**——两个独立实现对不上，说明至少一方读错或漏读；
   在查清之前，该文件上的其他 PCB 断言结果都不可信。
3. **CLI 不可用 / 超时 / 输出不可解析 → 需人工确认**——写明「未做交叉验证」，
   **绝不当作通过**；官方在 lenient 模式下仍报 error 时同样不判 PASS（本工具不解释其字段级语义）。

**默认不写进案例断言集**：这条断言依赖本机装有嘉立创EDA CLI。
放进案例会让「预期结果」随环境变化（无 CLI 时案例 3 会多出 1 条需人工确认项、退出码由 0 变 1）。
需要时在断言集中加一条即可：

```json
{
  "id": "C2-9",
  "kind": "pcb_format_crosscheck",
  "description": "解析器结构性计数与官方 format validate 一致",
  "params": {}
}
```

### PCB 层取证：为什么不采信 DRC 报告


DRC 报告可能来自缓存，也可能只统计飞线数量。2026-12-05 起，AssertBoard 直接解析
`.epcb2` 工程文件重建几何与网络，形成**独立于网表与生产文件的第三类证据**：

| 能力 | 实现方式 | 对抗性验证 |
|---|---|---|
| 焊盘绝对坐标 | 器件坐标 + 旋转 · 封装内焊盘相对坐标 | 案例 1：20/20 器件零误差；案例 3：含底层 90° 的 C1，误差 0.0000mm |
| 铜连通性 | 同网络内走线/过孔/焊盘的铜皮重叠判定（并查集） | 删走线、改网络、换层三类注入缺陷**全部检出**；判定容差收紧 4 倍结论不变；焊盘判定收紧到内切圆结论不变 |
| 层语义 | 贴片焊盘要求同层，通孔与过孔跨层；**贴片焊盘的实际层由器件所在面决定** | 把无过孔网络的走线全部换层 → 7 个网络全部断开；案例 3 的底层器件曾因按封装库 `layerId` 判层而假分裂（已修复） |
| 墓碑记录 | 空 body 记录不含数据，解析时跳过且不计为失败 | 案例 3 实测 29 条空 LINE + 6 条空 VIA；撤销过滤后 `pcb_via_size` 会误报 FAIL（变异检验确认） |

**已知局限（如实声明）**：

- **默认口径下铺铜不参与连通性判定，但也不会被误报**：铜层 POLY 铜皮与 ARC/REGION 等未建模铜几何只被识别、不被解释。
  若某网络被判分裂、而板上存在可能与它导通的未建模铜几何，`pcb_net_routed` 返回 **UNVERIFIABLE 而非 FAIL**，
  并给出人工确认方法。**案例 3 首次在真实数据上验证了这条降级路径**（GND 只靠底层覆铜连通 → UNVERIFIABLE，
  其余 3 个网络正常判为连通）；案例 1 无任何铺铜。
- **覆铜表示的实测结论**：`POUR` 记录是**边框**（含 `netName` / `layerId` / `path` / `name` / `pourType`），
  不等于实际铜皮；`POURED` 记录的 `pourFill` 才是裁剪后的**实际铜皮**（含 ARC 段）。
  `point_in_pour_island` 已实现按外轮廓 + 洞 + ARC 段判定点是否落在铜皮内，`pcb_net_routed`
  可用 `include_filled_pours: true` 显式启用（默认关闭，保持既有基线不被悄悄放宽）。
  启用后若铜皮几何解析受限，仍降级为 `UNVERIFIABLE`，不会臆造连通。
- 焊盘用外接圆近似；弧形走线未建模（两个案例均无）。
- **旋转方向与底层镜像假设已由案例 3 证实**（逆时针旋转、底层不镜像）。
  案例 1 因 20 个器件全在顶层且角度为 0 而**无法证伪**，因此仍由 `pcb_cpl_match`
  用坐标文件反向校验——公式若错，该断言会 FAIL 而不是给出错误 PASS。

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

## 六、模型接入（断言生成）

把自然语言设计意图转成断言集。**代码已实现并通过 38 项校验链路测试（`tests/test_llm_validation.py`），已完成 2 家厂商 4 个模型的真实调用。**

### 设计立场：模型输出不可信

模型生成的断言在写入文件前必须通过四层校验，任何一层不过就把具体错误回灌给模型要求修正：

| 层 | 校验内容 | 拦下什么 |
|---|---|---|
| 1 结构 | 顶层是对象且含 `assertions` 数组 | 模型答非所问、输出解释文字 |
| 2 字段 | `id`/`kind`/`description`/`params` 齐全，`id` 唯一，`kind` 已注册 | 发明不存在的断言类型 |
| 3 语义 | 引用的位号与引脚号**必须真实存在于网表** | 模型幻觉出 `R99` 这类不存在的器件 |
| 4 干跑 | 断言集能被引擎加载并逐条求值 | 表面合法但引擎无法处理 |

连续 `max_retries` 次失败则报错退出，**绝不写入未经校验的断言集**。

**第 3 层的边界判断**：位号与引脚号是「我在检查谁」，必须真实存在；网络名是「我期望它是什么」，允许不存在——断言某网络未接入正是有效的缺陷检出。这条边界由 `tests/test_llm_validation.py::test_absent_net_name_allowed` 固化。

### 防漂移机制

提示词里的断言类型规格表（`llm/prompt.py::KIND_SPECS`）与求值器注册表在**模块导入时交叉校验**。新增求值器却忘了写规格（或反之）会在导入阶段立刻抛 `SpecDriftError`，而不是等到模型生成断言、引擎加载失败才暴露。

手写的清单必然随代码演进漂移，漂移后模型会生成引擎加载不了的断言——这道校验是针对这个具体风险的。

### 零依赖

模型调用只用标准库 `urllib`，不引入 `requests` 或 `openai` SDK。这与取证层保持同一原则：评审复现只需 Python 3.9+，无需 `pip install`。

### 配置

```bash
# 任选一家，设置对应环境变量即可
export DEEPSEEK_API_KEY="sk-..."        # 或
export DASHSCOPE_API_KEY="sk-..."       # 通义千问
export ZHIPU_API_KEY="..."              # 智谱
export MOONSHOT_API_KEY="sk-..."        # Moonshot
export OPENAI_API_KEY="sk-..."

# 通用覆盖项（可选）
export ASSERTBOARD_LLM_PROVIDER="deepseek"
export ASSERTBOARD_LLM_MODEL="deepseek-chat"
export ASSERTBOARD_LLM_BASE_URL="https://api.deepseek.com/v1"
```

未显式指定厂商时，按已设置的 key 自动推断。

### 运行命令

```bash
PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent "Type-C 充电，TP4056 充电电流约 580mA，CC1/CC2 各接 5.1kΩ 下拉" \
    --out cases/breath-led/assertions.generated.json \
    --record docs/model-runs/deepseek-run-1.json \
    --verify
```

`--record` 产出赛事要求的模型运行记录（厂商、模型、耗时、token 用量、每次尝试的错误与最终是否接受）。

### 真实运行记录（已完成）

**完整记录见 [`docs/model-runs/README.md`](docs/model-runs/README.md)。**

实测 **2 家厂商 4 个模型**，均首次即通过四层校验：

| 模型 | 厂商 | 断言数 | 耗时 | tokens | reasoning |
|---|---|---|---|---|---|
| `gpt-6.2-astra` | zeoapi | 30 | 92,972 ms | 8,507 | 71 |
| `gpt-6.2-sol` | zeoapi | 22 | 102,908 ms | 8,048 | 516 |
| `deepseek-flash` | deepseek | 30 | 21,319 ms | 11,026 | 2,398 |
| `deepseek-v4-pro` | deepseek | 30 | 118,648 ms | 18,780 | 11,243 |

```bash
export DEEPSEEK_API_KEY="<key>"
export ASSERTBOARD_LLM_PROVIDER=deepseek

PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md --model deepseek-flash \
    --out docs/model-runs/breath-led.generated.deepseek-flash.json \
    --record docs/model-runs/breath-led.deepseek-flash.json \
    --verify --force --timeout 600
```

### 关键实证：校验通过率 ≠ 断言质量（及 2026-12-09 反盲区升级前后对比）

**v1 初版提示词实测（2026-12-04 发现盲区）**：

| 模型（v1 初版） | R5=100Ω | R6/R7=0402 | **U2 缺 RB** |
|---|---|---|---|
| `gpt-6.2-astra` | ✅ | ✅ | ✅ **当时唯一检出** |
| `gpt-6.2-sol` | ✅ | ✅ | ❌ |
| `deepseek-flash` | ✅ | ✅ | ❌ |
| `deepseek-v4-pro` | ✅ | ✅ | ❌ |

初版实测中，三处选型偏差四个模型全部检出，但 **U2 缺定时电阻只有 astra 检出**——另外三个模型都生成了「TH 与 DC 不直接短接」这条**不充分断言**，且在当前工程上通过了（把「未短接」当成「拓扑正确」）。

**v2 反盲区提示词 + 第 5 层静态盲区审计 + 自审补漏轮实测（2026-12-09，5 家厂商 6 款模型全部翻转攻克）**：

针对上述盲区，我们对生成器提示词、确定性静态审计 `audit_assertion_coverage` 与自审补漏循环（`--critique`）做了系统升级，并在同一 `cases/breath-led` 上重新实测 **5 家厂商 6 款模型**（含此前漏检的模型与新接入厂商）：

| 厂商 / 模型（v2 反盲区升级后） | 生成断言数 | 基线 FAIL / 误报 / ERROR | R5=100Ω | R6/R7=0402（网表+PCB） | VCC 供电缺失 | U3×U1 重叠 | **U2 缺 RB** |
|---|---:|---:|:---:|:---:|:---:|:---:|:---:|
| **Google / `gemini-4-neon`** | 50 | **9 / 0 / 0** | ✅ | ✅ | ✅ | ✅ | ✅ **双命中** |
| **MiniMax / `minimax-m4`** | 54 | **9 / 0 / 0** | ✅ | ✅ | ✅ | ✅ | ✅ **双命中** |
| **Moonshot / `kimi-k3`** | 60 | **9 / 0 / 0** | ✅ | ✅ | ✅ | ✅ | ✅ **双命中** |
| **zeoapi / `gpt-6.2-sol`** | 58 | 9 / 0 / 4 | ✅ | ✅ | ✅ | ✅ | ✅ **翻转检出** |
| **DeepSeek / `deepseek-chat`** | 45 | 10 / 1 / 0 | ✅ | ✅ | ✅ | ✅ | ✅ **翻转检出** |
| **DeepSeek / `deepseek-reasoner`** | 51 | 8 / 0 / 0 | ✅ | ✅ | ✅ | ✅ | ✅ **翻转检出** |

> 结论演进：仅靠「语法校验通过」仍不足以替代人工复核，但将**工程反盲区铁律 + 静态覆盖盲区审计 + 工程事实摘要**沉淀进 Agent 与 Skill 后，此前漏检的模型与新接入厂商全部攻克了「U2 缺 RB」盲区。详细记录见 [`docs/model-runs/breath-led-anti-blindspot/quality.md`](docs/model-runs/breath-led-anti-blindspot/quality.md)。

### 断言集质量的量化（v1 历史基线 vs v2 5 厂商 6 模型全员 13/13）

「校验通过率」只说明断言能被引擎执行，不说明能检出缺陷。
用案例 2 的 13 种注入缺陷作标尺，将手写金标准、2026-12-04 初版 4 份模型断言集与 **2026-12-09 反盲区升级后的 5 家厂商 6 款模型断言集** 放在同一批变体上量化对比：

| 断言集 | 版本/阶段 | 断言数 | 基线 FAIL | 非 PCB 层检出 | PCB 层检出 | 总检出 | 检出率 |
|---|---|---:|---:|---:|---:|---:|---:|
| **手写断言集（现行金标准）** | 现行 | 53 | 9 | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| `gpt-6.2-astra` | v1（2026-12-04） | 30 | 4 | 8 / 9 | 0 / 4 | 8 / 13 | 61.5% |
| `gpt-6.2-sol` | v1（2026-12-04） | 22 | 3 | 6 / 9 | 0 / 4 | 6 / 13 | 46.2% |
| `deepseek-flash` | v1（2026-12-04） | 30 | 3 | 8 / 9 | 0 / 4 | 8 / 13 | 61.5% |
| `deepseek-v4-pro` | v1（2026-12-04） | 30 | 3 | 8 / 9 | 0 / 4 | 8 / 13 | 61.5% |
| **`gemini-4-neon-v2`（Google）** | **v2（2026-12-09）** | 50 | **9** | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| **`minimax-m4-v2`（MiniMax）** | **v2（2026-12-09）** | 54 | **9** | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| **`kimi-k3-v2`（Moonshot）** | **v2（2026-12-09）** | 60 | **9** | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| **`gpt-6.2-sol-v2`（zeoapi）** | **v2（2026-12-09）** | 58 | **9** | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| **`deepseek-chat-v2`（DeepSeek）** | **v2（2026-12-09）** | 45 | 10 | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |
| **`deepseek-reasoner-v2`（DeepSeek）** | **v2（2026-12-09）** | 51 | 8 | **9 / 9** | **4 / 4** | **13 / 13** | **100.0%** |

最新完整逐缺陷对比见 [`docs/model-runs/breath-led-anti-blindspot/quality.md`](docs/model-runs/breath-led-anti-blindspot/quality.md)，历史初版归档见 [`docs/assertion-quality/report.md`](docs/assertion-quality/report.md)。

**三项核心结论**：

1. **反盲区工程优化直接拉满跨厂商检出率**：v1 阶段模型受限于未接入 PCB 规格与「未短接≠拓扑正确」盲区，检出率仅 46.2%–61.5%；v2 启用 `--with-engineering-evidence` + 5 条反盲区铁律 + 静态覆盖盲区审计后，**5 家厂商 6 款模型全部达到 13 / 13（100.0%，非 PCB 9/9 + PCB 4/4）**，追平手写金标准。
2. **`gemini-4-neon` / `minimax-m4` / `kimi-k3` 实现精准零误报零错误**：三款模型在原始带缺陷工程上均精准命中 **9/9 真实基线 FAIL、0 误报、0 ERROR**，并在全部 13 种注入缺陷上拿到满分。
3. **历史 D02 盲区同样彻底闭环**：2026-12-04 所有断言集共同漏检 D02（R8 网表封装与 BOM 矛盾）；2026-12-05 设计方补齐「BOM 封装须与网表一致」意图依据后，现行手写集与 v2 全部 6 款模型均稳定检出 D02。

### 这次量化暴露并修复了一个真实缺陷

模型生成的 `production_file` 断言使用 `magic="504b0304"`（十六进制串），
而求值器当时只认 `"zip"` / `"json"`——两个分支都不匹配，
于是**魔数与条目校验被静默跳过**，断言退化成「文件存在」检查，损坏的 Gerber 也能 PASS。

这类失败不报错、不出现在报告里，只有把断言放到注入缺陷上跑才会暴露。
修复后 D13 恢复检出（模型检出率 7/13 → 8/13），并加了两条防线：

- 求值器兼容 4 字节十六进制魔数串；
- **无法识别的 `magic` 取值返回 `ERROR`，不再静默降级**。

> 教训：规格表与实现的漂移不会自己报错。参数类型校验（`str`）通过，
> 不代表取值域正确——静默降级比报错危险得多。

### 多模型交叉验证（已实现，已有真实运行记录）

规划里的核心功能之一：**同一批判定结果由多个模型独立复核，分歧项自动升级为人工复核项**。

```bash
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-flash \
    --reviewer zeoapi/gpt-6.2-astra \
    --json out.json --md out.md --record record.json
```

退出码：`0` 全部一致；`1` 存在需人工复核项；`2` 执行失败。

**三条硬规则**（违反任何一条，交叉验证就退化成「多模型投票背书」）：

| 规则 | 实现方式 | 对抗用例 |
|---|---|---|
| **模型票数不得翻转引擎判定** | 报告里 `engine_verdict` 恒为引擎原值，模型结论只影响 `outcome` 与是否升级 | 全部复核员反对时，`engine_verdict` 仍为 `FAIL`（`test_engine_verdict_never_flipped`） |
| **不完整即升级** | 任一复核员失败或响应不合法，该项不得算作一致 | 1 个同意 + 1 个失败 → `incomplete` 并升级（`test_one_failure_with_one_agree_is_incomplete`） |
| **复核员互相不可见** | 每个模型只看到断言、意图来源与引擎证据，提示词里不含其他复核员名称或结论 | `test_reviewer_independence` |

判定状态：`consensus`（全部一致）/ `disputed`（有分歧）/ `incomplete`（有人失败）/ `failed`（全部失败）/ `skipped`（引擎判 ERROR，不调用模型）。
除 `consensus` 外全部升级为人工复核。分歧优先于失败上报，避免「有人失败」掩盖真实分歧。

**模型复核不替代取证**：模型看不到工程文件，只判断「判定与证据是否一致、证据是否充分」。
它能发现「判定与证据不一致」，发现不了取证层本身的盲区。报告末尾固定写明这一点，
并写明「一致不等于正确」——案例 1 已证明多个模型会共享同一盲区（当时的 D02 全部漏检；
该盲区已于 2026-12-05 因补齐意图依据而消除，但「模型共享盲区」这个结论本身仍然成立）。

**真实运行记录**（[`docs/crosscheck-runs/`](docs/crosscheck-runs/README.md)，全部用提示词 v2，指纹 `b044f22469ca`）：

| 案例 | 记录 | 复核条数 | 一致 | 分歧 | 含矛盾复核条目 | 不完整 | 升级人工复核 | 真实调用 | 退出码 |
|---|---|---|---|---|---|---|---|---|---|
| `breath-led` | v2 | 13 | 11 | 2 | **1** | 0 | **2** | 52 | 1 |
| `i2c-pullup-min` | v2 | 3 | 3 | 0 | 0 | 0 | 0 | 12 | 0 |
| `ldo-3v3-min` | v2 | 4 | 4 | 0 | 0 | 0 | 0 | 16 | 0 |
| `breath-led` | v3 | 14 | 11 | 3 | **1** | 0 | **3** | 56 | 1 |
| `breath-led` | **v4（现行）** | 15 | 13 | 2 | **1** | 0 | **2** | **60** | 1 |
| `prompt-badge-4layer`（案例 5） | **正式** | 3 | **3** | 0 | 0 | 0 | **0** | **12** | 0 |
| `breath-led`（PASS 项抽样 v1，加细前） | `pass-sample/breath-led-b1-27-evidence-v1/` | 1 | 0 | **1** | 0 | 0 | **1** | **4** | 1 |
| `breath-led`（PASS 项抽样 v2 / v3，加细中） | `pass-sample/…-evidence-v2-counts/`、`…-v3-coverage/` | 1 + 1 | 0 | **1 + 1** | 1 + 0 | 0 | **1 + 1** | **4 + 4** | 1 |
| `breath-led`（**PASS 项抽样 v4，现行**） | `pass-sample/breath-led-b1-27.*` | 1 | **1** | 0 | 0 | 0 | **0** | **4** | 0 |
| `breath-led`（**PASS 项抽样 `B1-15c`，加细前**） | `pass-sample/breath-led-b1-15c-evidence-v1/` | 1 | 0 | **1** | 0 | 0 | **1** | **4** | 1 |
| `breath-led`（**PASS 项抽样 `B1-15c`，加细后，现行**） | `pass-sample/breath-led-b1-15c.*` | 1 | **1** | 0 | 0 | 0 | **0** | **4** | 0 |
| `prompt-badge-4layer`（**PASS 项抽样 4 条**） | `pass-sample/prompt-badge-4layer-pass-sample.*` | 4 | **4** | 0 | 0 | 0 | **0** | **16** | 0 |

2 家厂商 / 4 个模型（`gpt-6.2-astra`、`gpt-6.2-sol`、`deepseek-flash`、`deepseek-v4-pro`），
正式记录累计 **248 次真实调用零失败、零不完整**，引擎判定一条都没被翻转。

**2026-12-16 起升级为 5 厂商全量复核**（`docs/crosscheck-runs/v5-5vendor/` + `pass-all-5vendor/`）：复核员为 `deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`；案例 1 53/53 条、案例 5 21/21 条**全部覆盖**（非 PASS 项 + 全部 PASS 项），合计 **370 次真实调用、0 失败、0 不完整**，按项计 60 一致 / 13 分歧 / 1 疑矛盾（14 项升级人工复核），引擎判定零翻转。正式记录累计 **618 次**。本轮修掉矛盾检测器第 4 类误报（首轮结果归档在 `v5-5vendor-detector-fp/`），并由 PASS 项盲审发现一处真实断言缺陷：`B1-20` 描述要求「U2 DC/TH 经 RB 相连」，参数却只核对 `U2.7` / `R4.1` 同在 `N2_DC`，引擎 PASS 而 **5/5 模型独立判 FAIL**（`R4.2` 实际接 VCC）；断言集本轮未改，待决定处置方式。详见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之七与第八节第 14–15 项。

案例 4 的 4 条全是 `UNVERIFIABLE`：其中 `D1-8d`（VIN 经 U1 到 3V3）正是上一轮「把引擎无法穿越 IC 从 FAIL 降级为 UNVERIFIABLE」的那条，4 个模型独立给出 4/4 一致的 UNVERIFIABLE。

**2026-12-06 的两条新记录**：案例 1 **v4** 首次覆盖运行时取证断言 `B1-10`（`deepseek-flash` 判 `PASS` 而理由支持违反 → 真实自相矛盾，被自动标记）；案例 5 的 3 条非 PASS 项 **4/4 与引擎一致**。案例 5 的首次运行还暴露了矛盾检测器的**第二处误报**（`FAIL` 侧「一致」在违反类语境下被误标），已修 + 4 项测试，首次运行原样归档在 `prompt-badge-4layer-detector-fp/`。详见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之三。

**PASS 项抽样与证据加细（2026-12-06，设计方批准「先做 A，B」）**：

- 第一次抽样（`--ids B1-27`）：3 个模型判 `PASS`，`gpt-6.2-sol` 判 `UNVERIFIABLE` → 1 条分歧。
  **这条分歧指向证据粒度而非引擎判定**：引擎确实逐器件比对了 `Value` / `Supplier Footprint` / `Manufacturer Part`，
  但给到模型的证据只有一行摘要（范围 / 可核对数 / 字段名 / 来源）加空的 `violations`——模型无法独立复核「零差异」。
- 批准加细后**三轮加细、三次重跑**（各 4 次调用，全部归档未覆盖），每一轮都由**成立的**模型异议推动：
  ① 计数 → 模型指出「6 个器件只比中 2 个字段，未说明是哪两个」；
  ② 按字段覆盖 + 未比中字段名 → 模型指出「`Value` 只覆盖 14/20」；
  ③ 核查后确认那 6 个器件（LED / Type-C / XH2.54 / LMC555 / TP4056）**库侧与工程侧都没有 `Value` 属性**——
  于是「未比中 `Value`」这个说法**本身不准确**，改为区分「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」→
  **4/4 一致、0 分歧、0 升级**。四个模型的理由都明确引用了这一区分，**一致可追溯到证据**。
- 同一改动在案例 5 的 `PB-21` 上暴露得更明显：`Value` 只比中 **27/294**，其余 267 个器件两侧均无该属性。
  **判定口径未变**（≥1 个字段可比且零差异即 `PASS`）；是否改为「值与封装都必须比中」属口径变更，**未做、待决策**。
- **扩大抽样**（5 条 / 20 次调用）：案例 1 `B1-15c` **1 条分歧**（两个 deepseek 模型判 `UNVERIFIABLE`：证据只有「比对 18 个器件封装一致」一句）；
  案例 5 的 `PB-9` / `PB-11` / `PB-14` / `PB-21` **4/4 一致**。
  `B1-15c` 复现了与 `B1-27` 第一次**完全同型**的问题，说明「PASS 项证据粒度不足」是**系统性问题**；
  `bom_footprint_match` 的证据加细当时属新口径变更、未做——**同日设计方批准后已完成，见下一条**。
- **`bom_footprint_match` 证据加细 + `B1-15c` 重跑（4 次调用，1 一致 / 0 分歧 / 0 升级 / 退出码 0）**：
  这一类的两侧封装取值**本身就是被比对的事实**（与 `lcsc_reselection`「不含属性原值」的口径有意不同），
  因此逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」，并**写明比对口径**「只比尺寸码与 IC 封装族+引脚数、
  不直接比完整字符串——两侧完整封装名不同属正常」，否则复核者会把 `LED0603` vs `LED0603-R-RD` 误判为不一致。
  四个模型置信度均为 high、理由都引用了逐器件明细与口径句；`astra` / `sol` 还指出 `J1` / `J2` 不在本断言范围内。
  加细前记录原样归档在 `pass-sample/breath-led-b1-15c-evidence-v1/`；三个案例基线判定零翻转；
  新增 7 项测试（`tests/test_bom_footprint.py` 18 → 25），全量 **679 → 686** 项全绿。
  **顺带暴露一处既有行为（判定口径，未改）**：`designators` 指向网表不存在的位号时 `compared = 0` 仍判 `PASS`（真空通过），
  加细后证据如实写「范围 0 个器件 …（无器件进入比对）」，是否改为 `UNVERIFIABLE` 待决策。
- 过程中还修掉检测器**第三处误报**（`PASS` 侧「不一致」，否定动词「未发现」离关键词 13 字、超出 6 字否定窗口）+ 5 项测试。
- **边界**：一致 ≠ 该 `PASS` 被证明正确——模型复核的是「判定与证据是否自洽」，看不到工程文件与编辑器。
  详见 [`docs/crosscheck-runs/README.md`](docs/crosscheck-runs/README.md) 第四节之四、第四节之五、第四节之六与第八节第 10–13 项。

**2026-12-16 全量 5 厂商复核（现行覆盖状态）**：

- 范围：改判后的现行基线——案例 1（37 PASS / 9 FAIL / 7 UNVERIFIABLE）与案例 5（17 PASS / 2 FAIL / 2 UNVERIFIABLE）的**每一条**都用 5 家厂商复核过（非 PASS 用 `--scope non-pass`，PASS 用 `--ids`）。
- 结果：案例 1 非 PASS 16 条 = 11 一致 / 5 分歧（80 次）；案例 1 PASS 37 条 = 30 一致 / 6 分歧 / 1 疑矛盾（185 次）；案例 5 非 PASS 4 条 = 3 一致 / 1 分歧（20 次）；案例 5 PASS 17 条 = 16 一致 / 1 分歧（85 次）。合计 **74 条 / 370 次调用 / 0 失败 / 0 不完整**，引擎判定零翻转。
- 检测器第 4 类误报：首轮 6 句真实理由被「理由与结论矛盾」启发式误标（「一致」作副词、「符合…用途」「被违反成立」「与…缺陷一致」），修 `crosscheck.py` + 加 5 项回归测试后重跑；首轮原样归档 `v5-5vendor-detector-fp/`。
- PASS 项盲审的主要产出：发现 `B1-20` 断言描述与参数不符（5/5 判 FAIL vs 引擎 PASS，见上）；其余 PASS 分歧多为盲审摘要粒度（未给坐标/解析日志/数据手册）导致模型保守判 `UNVERIFIABLE`，不是引擎错判。

**v1 的三条分歧暴露了三个真实问题**（两条指向我方实现，而非模型），**现已全部实现并复跑验证**：

| v1 分歧 | 暴露的问题 | 处置 | v2 实证 |
|---|---|---|---|
| `B1-4b` 封装 | `component_footprint` 判的是**器件库属性**，未比对 **PCB 实际封装**（`.epcb2` 里有 `footprint_uuid`，可取证） | ✅ 新增第 27 类断言 `pcb_component_footprint`（B1-4c / B1-4d） | 板上封装证据让两条新断言获得 **4/4 一致**；仅拿库属性的 `B1-4a` 仍被两个模型判 UNVERIFIABLE——**异议成立且已被回答** |
| `B1-19` 成员数 | `deepseek-flash` 理由写「支持违反结论」却填 `PASS`——**结论与理由自相矛盾**，现有校验发现不了 | ✅ 新增 `detect_reason_conflict`（否定感知关键词匹配），命中即标记并升级 | v2 中 `deepseek-flash` **再次**自相矛盾，被自动标记（触发词「违反」） |
| `C2-3` 铺铜 | 3/4 模型把「**引擎这样判对不对**」当成「**断言是否成立**」——**我的提示词有语义歧义** | ✅ 提示词 v2 + `PROMPT_VERSION` / 指纹写入记录 | `C2-3` 由「3/4 答 PASS」变为 **4/4 答 UNVERIFIABLE**（与引擎一致） |

v1 的记录完整保留在 `docs/crosscheck-runs/prompt-v1/` 作对照——只留 v2 会掩盖问题是怎么发现的。

`--responses` 夹具模式的输出带 `mode=fixture` 与 `real_model_calls=0`，
报告开头有醒目警告，**不得作为模型运行记录提交**。

## 七、架构与目录结构

### 架构

```
断言集 (assertions.json)          工程文件
   设计意图 → 可判定条件            网表 / BOM / 坐标 / Gerber / PCB(.epcb2)
          │                                │
          └──────────┬─────────────────────┘
                     ▼
            ┌─────────────────┐
            │  取证层 evidence │  零依赖解析，读回真实数据
            └────────┬────────┘
                     │  + 运行时取证（lceda-pro CLI → eda.sch_* / pcb_* / lib_*）
                     ▼
            ┌─────────────────┐
            │ 求值器 evaluators │  35 类断言，逐条判定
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
- **证据缺失不误报成缺陷**——网表不可解析时，依赖网表的断言一律降级为 `ERROR`（取证失败），
  不拿空网表继续求值；坏掉的网表本身由生产文件断言照常判 `FAIL`
- **零对象不算核对过**——`all_components_lcsc` 在没有可核对器件时返回 `ERROR`，不判 `PASS`
- **定位到可修复的粒度**——违反项含位号、引脚、网络、期望值、实际值、立创编号，以及图页坐标与 PCB 坐标

### 断言类型（共 144 类）

> 下表按工程域列出高频 **53 类**（含全部运行时取证与生产数据断言）；其余类型见
> [144 类断言全目录速查](skill/assertboard/references/assertion-catalog-144.md)（由 `KIND_SPECS` 同步生成，含参数键）。

**网表 / 器件 / 生产文件（15 类）**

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
| `bom_footprint_match` | BOM 的封装必须与网表的封装一致（按尺寸码 / IC 封装族+引脚数比对；无法跨来源比较时返回需人工确认，不伪装成通过） |
| `cpl_netlist_match` | 坐标文件与网表器件集合必须一致（交叉验证） |
| `production_file` | 生产文件必须存在、非空、魔数正确、含必要层 |
| `power_net_supply_source` | 板内供电网络**必须有供电来源**：直接接入口网络、经 `via` 允许的无源二端器件、或经器件的**电源输出引脚**接到入口网络。**多引脚器件不可穿越**；未声明引脚功能时判 `UNVERIFIABLE`（要求人工用数据手册核对），不猜、不判 PASS |
| `manual_confirm` | 显式标注为需人工确认 |

**PCB 物理实现（12 类）**

| 类型 | 判定内容 |
|---|---|
| `pcb_board_size` | 板框尺寸必须等于设计意图（OUTLINE 层 POLY） |
| `pcb_layer_count` | 已启用的铜层数必须等于预期 |
| `pcb_net_sync` | PCB 焊盘网络必须与网表逐脚一致（检出原理图改了但 PCB 未同步） |
| `pcb_net_routed` | 每个网络的全部焊盘必须被铜连通（几何重建，不依赖 DRC 报告） |
| `pcb_reference_plane_gap` | 指定层直线走线中心线投影到参考层的实际面铜，检查每段连续缺铜长度；报告包含走线 ID、铜层与缺口中点。 |
| `pcb_component_inside_board` | 全部焊盘中心必须落在板框内 |
| `pcb_cpl_match` | PCB 器件坐标/层/角度必须与坐标文件一致（同时自校验坐标变换） |
| `pcb_track_width` | 走线宽度不得低于给定下限（可限定网络） |
| `pcb_net_track_layers` | 指定网络的直线和弧线走线仅出现在允许的铜层 |
| `pcb_track_pair_clearance` | 两个指定网络的同层直线走线铜边间距达到设计下限，可指定铜层 |
| `pcb_diff_pair_skew` | 根据工程焊盘对组的运行时证据，核对指定差分端点之间的路径长度差 |
| `pcb_via_span` | 核对指定网络过孔的钻孔起止铜层是否满足设计允许的层对 |
| `pcb_via_size` | 过孔孔径与外径不得低于工艺下限 |
| `pcb_parse_integrity` | PCB 解析必须完整：不得有解析失败记录（守住取证层可信的前提） |
| `pcb_format_crosscheck` | 本解析器的**文件记录数 / 文档数 / PCB 文档记录数**必须与官方 `lceda-pro format validate` 一致（两个独立实现互相印证；CLI 不可用时降级为需人工确认，绝不当作通过） |
| `pcb_component_footprint` | **PCB 板上实际分配**的封装必须等于设计意图（取器件 `footprint_uuid` 指向的封装文档，而非器件库属性；取不到板上封装时返回需人工确认，绝不用库属性顶替） |
| `pcb_pad_distance` | 两组焊盘之间的**最小中心距**不得超过阈值（几何断言，如去耦电容距电源引脚）。**阈值必须来自设计意图原文**；意图没有规定距离就不生成这条断言（凭经验设阈值属于过度规定）。距离为 2D 中心距，不含焊盘尺寸与过孔回路，跨层时会低估真实回路长度（证据里写明两层） |

**拓扑（2 类）**

| 类型 | 判定内容 |
|---|---|
| `topology_path` | 两个端点之间必须存在仅经由指定类别器件的通路 |
| `topology_isolated` | 两个端点之间不得存在经由指定类别器件的通路，也不得直接短接 |

拓扑断言把「U2 缺 RB」这类缺陷从代理指标升级为精确判定。
原 `net_exists min_members>=4` 只需在 `N2_TH` 上多接两个引脚即可骗过（已固化为测试），
而 `topology_path` 直接搜索 pin7↔pin6 之间是否存在经电阻的通路，无法绕过。

建模边界（已在代码与报告中声明）：只有二端器件可作为通路上的边。
IC / 连接器等多引脚器件不可穿越——网表不描述其内部导通关系，
若允许穿越，U2 自身就跨接 `N2_DC` 与 `N2_TH`，缺陷会被完全掩盖。

**多引脚器件边界的降级处理（案例 4 首次触发）**：当 `via` 只匹配到「跨接多个网络的器件」
且其中没有任何可穿越边时，引擎判 **UNVERIFIABLE 并写明原因**，而不是判 FAIL——
否则「引擎无法穿越 IC」会被误报成「板子没有这条通路」。两条边界由测试固化：
`via` 中仍有可穿越边时必须 FAIL；`via` 完全匹配不到器件时必须 FAIL。
案例 4 的 D1-8d（VIN 经 U1 到 3V3）走的就是这条降级路径，且在任何注入缺陷下都不会变成 FAIL。

**运行时取证（6 类，需本机 `lceda-pro` CLI）**

这六类的证据**只能**由 CLI 在编辑器内取到（`eda.sch_*` / `eda.pcb_*` / `eda.lib_*`），文件层解析拿不到。

| 类型 | 判定内容 |
|---|---|
| `sch_erc_clean` | 原理图 ERC 必须 `error === 0 && fatalError === 0`（warning 如实列出，不判 FAIL） |
| `sch_component_no_overlap` | 同一图页内任一器件的画布包围盒不得与另一器件相交。**口径**：画布轴对齐包围盒的视觉初筛，不等同于符号轮廓碰撞或 DRC 结论（证据里写明） |
| `pcb_drc_gate` | PCB DRC 门禁必须返回 `true` |
| `pcb_drc_detailed_clean` | `checkDetailed` 必须 passed 且 `failedItems === 0`、`uncheckedComponents` 为空；接口抛 `INCOMPLETE_RESULT` 或门禁与详细结果自相矛盾时判 `UNVERIFIABLE` |
| `pcb_stackup` | 铜层序列与层数必须符合设计意图（按 `zIndex` 升序 = 从顶层到底层） |
| `pcb_stackup_thickness` | 总厚度或指定铜层、介质层厚度落在设计给定的毫米范围 |
| `lcsc_reselection` | 换值 / 换封装后**必须重新选型**：网表器件属性必须与系统库中立创编号对应器件的属性自洽（`LIB_Device.getByLcscIds`）。「贴片库有货」无 API 可取证，只能 `UNVERIFIABLE` |

证据模式由 `ASSERTBOARD_RUNTIME` 控制：`archived`（**默认**，只读归档证据并校验工程文件清单哈希，
不一致即 `UNVERIFIABLE`）/ `fresh`（强制现场采集）/ `auto`（先归档后采集）/ `off`（完全不用，6 类全降级）。
**工程改动后必须重新执行 `assertboard runtime <case>`**，否则运行时断言会如实降级为 `UNVERIFIABLE`，
绝不拿过期证据判定。

**生产数据取证（12 类，2026-12-06 新增；案例 5 首次使用）**

这 12 类的证据来自**生产数据导出与编辑器内读回**（`getNetlistFile('JLCEDA')` 构件表、导出文件记录、
板信息文本、覆铜与叠层、库命中），是外部工程（不搬运工程文件、只归档证据）能被验收的关键。
**它们全部只读运行时证据**，不读仓库里的网表文件——因此对外部工程同样有效。

| 类型 | 判定内容 |
|---|---|
| `runtime_board_size` | 板尺寸必须等于设计意图（板信息文本解析 mil→mm，带容差） |
| `runtime_component_count` | 原理图 / PCB 侧器件数必须等于预期 |
| `netlist_source_consistency` | 原理图网表与 PCB 网表必须一致：只允许 `allow_pcb_only` 声明的差异，引脚级差异数不得超过 `max_pin_diffs` |
| `led_matrix_connectivity` | LED 点阵：每颗灯 2 脚必须分别落在行网与列网上，且（行,列）交点**无缺无重**；**未保留引脚明细时判 `UNVERIFIABLE`**，不猜 |
| `pcb_pour_net` | 指定图层上的覆铜网络必须等于预期。**图层以 `getStackup()` 为权威解析** `L1` / `In{n}` / `L4` 别名；图层清单（`getAllLayers()`，内外层一律报 `SIGNAL`、且列出未使用的内层）仅作补充，解析不出即 `UNVERIFIABLE` |
| `manufacture_files_nonempty` | 指定生产文件（Gerber / BOM / 坐标 / 网表 / 板信息）必须存在且非空，缺文件或导出报错即 FAIL 并给出原因 |
| `bom_quantity_matches_components` | BOM 数量合计必须等于对应侧器件数（分组 BOM 的行数 ≠ 器件数，按数量合计判定） |
| `key_part_present` | 关键器件必须存在且型号 / 立创编号 / 封装符合意图 |
| `lcsc_coverage` | 指定侧每颗料必须有立创编号（可豁免位号）；可选要求编号在系统库命中，库不可用即 `UNVERIFIABLE` |
| `nets_all_routed` | 未布线数不得超过上限，网络数可与预期比对 |
| `pcb_drc_groups` | 按 DRC **分组**判定：豁免分组（如 `Netlist Error`）后其余分组必须为 0；`failedItems > 0`、接口报错或「有总数无分组」一律 `UNVERIFIABLE` |
| `runtime_lcsc_reselection` | 换值 / 换封装后必须重新选型（判据同 `lcsc_reselection`，证据取运行时器件属性表，让外部工程也能表达这条交付要求） |


**器件离线快照 / 降额 / 热 / SPICE（4 类，第 141–144 类）**

| 类型 | 判定内容 |
|---|---|
| `lcsc_supply_status` | 按离线供应快照 `supply-snapshot.json` 判定贴片库存、EOL 生命周期与 BOM 成本（把「贴片库有货」从 `UNVERIFIABLE` 变为可判定；快照缺失/未覆盖编号仍 `UNVERIFIABLE`） |
| `component_derating` | 工作应力 ≤ 额定值 × 降额系数（默认 0.8）；额定值可内联或按 `rated_key` 取自 `datasheet-snapshot.json` |
| `thermal_margin` | `Tj = Ta + P × RθJA ≤ Tj,max × limit_ratio`；热阻/最高结温可内联或取自手册快照 |
| `spice_operating_point` | 离线 SPICE 工作点（JSON 或 ngspice 表格式文本）中节点电压/支路电流落在设计窗口内 |

详见 [`docs/device-snapshots.md`](docs/device-snapshots.md)。

### 交付形态：CLI / Skill / MCP / GitHub Action / 可复用工作流 / pre-commit

| 形态 | 位置 | 用途 |
|---|---|---|
| **独立 CLI** | `pyproject.toml` + `src/assertboard/cli.py` | `pip install -e .` 后得到 `assertboard` 命令；不安装也可 `PYTHONPATH=src python -m assertboard` |
| **Skill 包** | [`skill/assertboard/SKILL.md`](skill/assertboard/SKILL.md) | 供宿主 Agent 按需加载：命令、报告读法、5 条硬规则（不得补断言凑数、不得伪造模型记录、模型不翻转判定、不得手改工程文件、失败如实说） |
| **MCP 模式** | [`mcp/assertboard_mcp.py`](mcp/assertboard_mcp.py) | 零依赖 stdio JSON-RPC server，提供 11 个工具，交接只写新作业目录 |
| **GitHub Action** | [`action.yml`](action.yml) + [`tools/github_action.py`](tools/github_action.py) | 复合 Action「AssertBoard Gate」：一次调用完成验收 → 门禁 → Job Summary → 步骤输出；支持基线增量（存量 FAIL 不误伤）、SARIF / JUnit、Job Summary 与可选 sticky PR 评论（原地更新，不刷屏），阻断时仍写出报告；接入示例与输入输出表见 [docs/ci-gate.md](docs/ci-gate.md) |
| **可复用工作流** | [`.github/workflows/reusable-gate.yml`](.github/workflows/reusable-gate.yml) | `workflow_call`：`uses:` 一次完成检出 → 验收与门禁 → 产物上传，输出 `release_decision` / `gate_exit_code` / `pr_comment`；支持基线增量与 SARIF / JUnit，见 [docs/ci-gate.md](docs/ci-gate.md) 第 6 节 |
| **pre-commit 钩子** | [`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml) + [`tools/pre_commit_hook.py`](tools/pre_commit_hook.py) | 由变更文件反查案例目录并运行验收与门禁（只读）；默认 `any-fail`，带 `--baseline` 走增量 `new-fail`，见 [docs/ci-gate.md](docs/ci-gate.md) 第 7 节 |

MCP 工具包括 `list_assertion_kinds`、`list_cases`、`run_acceptance`、`run_handoff`、`run_defect_injection`、`propose_repairs`、`audit_assertions`、`inspect_board_summary`、`diff_reports`、`gate_report` 和 `suggest_assertions`。其中 `run_acceptance` 直接返回风险分级投板结论（`release`：`PASS` / `CONDITIONAL` / `NO_GO`、阻断项与分级计数）和可判定率摘要（`decidability`，含 UNVERIFIABLE 原因码），宿主 Agent 无须自己从 summary 推断能否投板；传入可选的 `since_report`（旧版 `assertboard run --json` 报告路径）和 `fail_on` 还会返回相对基线的增量对比 `baseline_comparison`（新引入 FAIL / 仍存在 / 已修复 / 新 UNV、`gate.passed`）及 `gate_exit_code_would_be`。

**故意不暴露 `crosscheck` 与 `generate`**——它们会花钱调用外部模型，
是否调用应由人决定，不该由宿主 Agent 自行触发。该约束由测试固化
（`test_model_calling_tools_not_exposed`），变异检验中「偷偷加回 crosscheck」会导致 4 项测试失败。

MCP 的其他约束：所有工具**只读**（缺陷注入只作用于临时副本，源案例哈希由测试校验前后一致，
临时目录用完即删）；stdout 只写协议帧；工具失败用 `isError` 返回可读文本而非让 server 崩掉。

### 目录结构

```
assertboard/
├── README.md                     本文件
├── pyproject.toml                独立 CLI 打包（零运行期依赖）
├── src/assertboard/
│   ├── assertion.py              断言与判定结果的数据模型
│   ├── evaluators.py             大部分断言的求值器 + 违反项定位补全
│   ├── evaluators_production.py  生产数据类断言（12 类，只读运行时证据）
│   ├── evaluators_snapshots.py   离线快照类断言（4 类：供应/降额/热/SPICE）
│   ├── engine.py                 验收调度与报告渲染
│   ├── cli.py                    命令行入口（run / kinds / generate / inject / quality / crosscheck / repair / runtime）
│   ├── inject.py                 缺陷注入对照实验（按案例选择缺陷池）
│   ├── repair.py                 修复提案（只读）+ 回归验证（副本上应用，逐条对比）
│   ├── baseline.py               基线对照（单模型自查 / 人工核对盲评包 + 签名打分）
│   ├── quality.py                断言集质量量化（同一批缺陷上比较检出能力）
│   ├── crosscheck.py             多模型交叉验证（分歧项升级为人工复核）
│   ├── evidence/                 取证层（零依赖）
│   │   ├── netlist.py            JLCEDA 网表解析
│   │   ├── xlsx_reader.py        xlsx 读取（zip + XML）
│   │   ├── production.py         BOM / 坐标 / Gerber 取证
│   │   ├── pcb.py                .epcb2 解析（板框/器件/焊盘/走线/过孔/规则）
│   │   ├── schematic.py          .esch2 解析（图页/器件位号/图页坐标）
│   │   ├── format_check.py       官方 format validate 封装（结构性计数交叉验证）
│   │   ├── runtime.py            运行时取证（lceda-pro CLI + invoke → eda.sch_*/pcb_*/lib_*；归档 + 清单哈希校验）
│   │   ├── connectivity.py       铜连通性几何重建（并查集）
│   │   ├── supply.py             离线供应快照（库存/价格/EOL）校验
│   │   ├── datasheet.py          数据手册 PDF 抽取与快照校验
│   │   ├── spice.py              SPICE 工作点（JSON / ngspice 文本）解析
│   │   └── topology.py           网表拓扑图与受限通路搜索
│   └── llm/                      模型接入（零依赖，urllib）
│       ├── provider.py           OpenAI 兼容接口调用
│       ├── prompt.py             提示词与 kind 规格表（导入时交叉校验）
│       └── generate.py           生成 + 四层校验 + 重试
├── mcp/
│   └── assertboard_mcp.py        零依赖 stdio MCP server
├── skill/assertboard/
│   └── SKILL.md                  宿主 Agent 用的 Skill 包
├── tests/
│   ├── test_llm_validation.py    模型输出校验链路测试（77 项）
│   ├── test_pcb.py               PCB 取证与求值器测试（45 项，含反向用例）
│   ├── test_injection.py         缺陷注入实验测试（20 项，含「变体上运行时断言仍可判定」）
│   ├── test_evaluators.py        求值器不静默降级测试（7 项）
│   ├── test_topology.py          拓扑断言测试（32 项，含代理指标可被绕过的对抗用例）
│   ├── test_pcb_integrity.py     解析完整性与未建模铜皮降级测试（29 项，含变异检验）
│   ├── test_case_i2c.py          案例 3 真实数据测试（24 项，含底层焊盘层、墓碑记录、旋转镜像假设、降级路径）
│   ├── test_location.py          违反项定位测试（26 项，含「定位不得改变判定」与坐标不混用）
│   ├── test_bom_footprint.py     BOM 封装一致性断言测试（28 项，含证据粒度）
│   ├── test_case3_injection.py   案例 3 缺陷注入测试（24 项，含注入生效回读校验）
│   ├── test_case4_injection.py   案例 4 缺陷注入测试（29 项，含类别级覆盖与 F26 崩溃回归）
│   ├── test_robustness.py        取证鲁棒性测试（266 项，含网表损坏不崩溃、零器件不真空通过）
│   ├── test_format_crosscheck.py 官方 format validate 交叉验证测试（43 项，含真实 CLI 调用与降级路径）
│   ├── test_crosscheck.py        多模型交叉验证测试（104 项，含三条硬规则的对抗用例）
│   ├── test_crosscheck_guard.py    提示词版本 + 理由与结论矛盾标记测试（52 项，含否定语境与违反类语境不误报）
│   ├── test_pcb_footprint.py       PCB 板上实际封装断言测试（20 项，含「不得用库属性顶替」）
│   ├── test_repair.py            修复提案与回归验证测试（41 项，含「源案例只读」「半截修复必须被拦」「未重新选型必须被拦」）
│   ├── test_runtime.py           运行时取证测试（94 项，含每条必须降级的边界 + 归档/新鲜度）
│   ├── test_runtime_production.py 生产数据类断言测试（75 项，含证据缺失必须 UNVERIFIABLE 与叠层解析）
│   ├── test_baseline.py          基线对照测试（56 项，含「摘要不得泄漏断言」与「打分豁免漏洞回归锁」）
│   └── test_mcp.py               MCP server 测试（73 项，含子进程 stdio 冒烟与源案例哈希校验）
├── tools/
│   ├── github_action.py          GitHub Action 执行核心（验收 → 门禁 → 摘要/PR 评论 → 输出）
│   ├── pre_commit_hook.py        pre-commit 钩子（变更文件反查案例并门禁，只读）
│   ├── gen_case4_coverage.py     断言覆盖分析生成器（coverage.md 的数字全部由脚本计算）
│   ├── exp_decoupling_distance.py 去耦距离能力验证实验（pcb_pad_distance）
│   ├── exp_repair_with_bom_sync.py 修复提案 + BOM 同步后的回归验证实验
│   ├── exp_baseline_single_model.py 单模型自查基线实验（真实模型调用 / --rescore 重算）
│   ├── exp_runtime_evidence.py   运行时取证能力验证实验（真实 CLI；含改值不换料号翻转与 off 降级）
│   ├── fetch_official_4layer.py  按固定 commit 拉取官方四层板工程并逐文件核对归档哈希（案例 5 复现用）
│   ├── manual_baseline_pack.py   人工核对基线：生成盲评包 / 给填好的表单打分（未填完拒分）
│   ├── prepare_demo_materials.py 演示视频素材：实跑 7 条只读命令并核对退出码
│   └── make_demo_subtitles.py    演示视频字幕生成 + 旁白语速校验
├── docs/
│   ├── acceptance-table.md       目标验收表（赛事要求）
│   ├── device-snapshots.md       器件离线快照证据（供应/手册/降额/热/SPICE）
│   ├── project-brief.md          项目目标简述（报名立项表单可直接引用）
│   ├── practice-log.md           赛前练习完整开发记录（技术底座来源）
│   ├── eprj3-intro.md            .eprj3 工程格式说明（CLI 导出）
│   ├── model-runs/               模型真实运行记录与生成断言集
│   ├── crosscheck-runs/          多模型交叉验证真实运行记录（正式记录累计 618 次调用：历史 2 厂商 248 次 + 2026-12-16 五厂商全量复核 370 次；v1 归档在 prompt-v1/）
│   ├── defect-injection/         缺陷注入实验结果与报告（案例 2）
│   ├── defect-injection-case3/   缺陷注入实验结果与报告（案例 3）
│   ├── defect-injection-case4/   缺陷注入实验结果、报告与断言覆盖分析（案例 4）
│   ├── repair/                   修复提案与回归验证（result.json / report.md / experiment.md / exp-bom-sync.json）
│   ├── runtime-evidence/         运行时取证能力验证实验归档（真实 CLI 4.1.126）
│   ├── official-4layer/          案例 5（官方教程四层板）验收报告与机器可核验结果
│   ├── baselines/                基线对照（README / 签名 / 单模型自查实测 / 人工核对盲评包）
│   ├── demo-video/               演示视频脚本、录制清单、字幕（subtitles.srt）、语速校验与实跑素材
│   └── assertion-quality/        断言集质量量化结果与报告
└── cases/
    ├── breath-led/               测试案例 1：555 呼吸灯板（真实工程）
    │   ├── assertions.json       断言集（53 条）
    │   ├── assertions-amendments.md  断言集修订留痕（B1-15c / B1-26 / B1-10 + B1-27：补意图依据）
    │   ├── intent.md             设计意图（模型生成的输入）
    │   ├── runtime/evidence.json 运行时取证归档证据（只读；判定时校验工程文件清单哈希）
    │   ├── breath-led.eprj3      工程主文件
    │   ├── sch/Schematic1/       原理图
    │   ├── pcb/PCB1.epcb2        PCB
    │   ├── panel/Panel1.epan2    面板
    │   └── export/               生产文件（Gerber / BOM / 坐标 / 网表）
    ├── i2c-pullup-min/           测试案例 3：最小 I2C 从机板（独立工程）
    │   ├── assertions.json       断言集（35 条）
    │   ├── assertions-amendments.md  断言集修订记录（回补 C2-9）
    │   ├── intent.md             设计意图（含两条「故意为之」的验证安排）
    │   ├── i2c-pullup-min.eprj3  工程主文件
    │   ├── sch/Schematic1/       原理图
    │   ├── pcb/PCB1.epcb2        PCB（含底层 90° 器件与底层 GND 覆铜）
    │   ├── panel/Panel1.epan2    面板
    │   └── export/               生产文件（Gerber / BOM / 坐标 / 网表）
    └── ldo-3v3-min/              测试案例 4：3.3V LDO 最小板（CLI 现场绘制，自产自验）
        ├── assertions.json       断言集（现行 66 条；画板前冻结 53 条，v0.6.0 追加 D1-11，v0.9.282 并入 12 条扩面候选）
        ├── assertions.sha256     断言集哈希（现行，追加 D1-11 后）
        ├── assertions-amendments.md  断言修订留痕（D1-10a 修订 + v0.6.0 追加 D1-11）
        ├── intent.md             设计意图
        ├── selection.md          选型记录（立创编号）
        ├── ldo-3v3-min.eprj3     工程主文件
        ├── sch/Schematic1/       原理图
        ├── pcb/PCB1.epcb2        PCB（零过孔、零铺铜）
        ├── panel/Panel1.epan2    面板
        └── export/               生产文件（Gerber / BOM / 坐标 / 网表）
    ├── prompt-badge-4layer/      测试案例 5：官方教程四层板（外部工程，runtime_only）
    │   ├── assertions.json       断言集（21 条；project 块声明外部工程来源与明细前缀）
    │   ├── intent.md             验收意图（官方清单原文要点 + 追加交付要求 + 已知口径差）
    │   └── runtime/evidence.json 现场取证归档证据（真实 CLI 采集；含 production / 逐文件 SHA-256 / 上游来源）
    │                              —— 工程文件本身不归档（上游无 LICENSE），用 tools/fetch_official_4layer.py 复现
    ├── six-layer-hs/             测试案例 6：六层高速盲埋孔板（26/26 PASS + 8/8 缺陷注入）
    ├── eight-layer-hs/           测试案例 7：八层高速圆弧蛇形/3W/禁布区/热过孔板（25/25 PASS + 10/10 缺陷注入）
    └── upstream-rc-filter/       测试案例 8：上游画板 Agent 无人值守交接 RC 低通滤波板（15 条断言）
```

> 说明：`tests/` 树列出早期 21 个测试文件及各文件当前项数（按 `def test_` 实计）；现行 `tests/` 共 72 个测试文件、1823 项，总数以 `docs/baselines/current.json` 与 `tools/sync_doc_numbers.py --check` 为准。

## 八、后续开发计划

按优先级排序：

1. ~~**演示视频**~~ **已发布（2026-12-09）**：[哔哩哔哩](https://b23.tv/Tw1zx9h) · [抖音](https://v.douyin.com/PdJ-gCZ0Vi8/) · [快手](https://v.kuaishou.com/JRw92dbJ) · [小红书](https://xhslink.com/o/4kiLwN3z235)；脚本、107 条音频精确对齐字幕 `docs/demo-video/subtitles.srt` 与 11 条实跑素材 `docs/demo-video/materials/` 均已归档。
2. ~~由真实交叉验证产生的三项改进~~ **已完成**（v2 复跑验证，见 `docs/crosscheck-runs/README.md` 第五节）。
   由此产生两项新待办：
   - ~~案例 3 补 `pcb_component_footprint`~~ **已完成**（`C2-9`：U1 板上封装须为 SOIC-8；
     意图只规定 U1，故阻容与连接器不加断言）。案例 3 注入实验同步新增 `E06`「板上封装错误（IC）」，
     6 / 6 检出；案例 4 的 F08 / F24 是同类缺陷。修订留痕见 `cases/i2c-pullup-min/assertions-amendments.md`；
   - ~~案例 1 的 `D02`（R8 库属性封装 0603→0402）~~ **已解决**（2026-12-05）：实测发现它**不需要知道 R8 的设计封装**
     就能检出——BOM 与网表互相矛盾本身就是交付物缺陷，引擎的 `bom_footprint_match` 早有能力，
     缺的只是意图依据。**设计方确认交付要求包含「BOM 中的封装必须与网表一致」后**，
     案例 1 新增 `B1-15c`（限定 18 个命名可比器件）：对照组零误报、D02 检出、零连带，
     注入实验 12 / 13 → **13 / 13**。修订留痕见 `cases/breath-led/assertions-amendments.md`。
     刻意没做的：没有加「R8 封装必须是 0603」这类无意图依据的断言。
3. ~~**案例 4**~~ **已完成**（`ldo-3v3-min`）：CLI 现场绘制 + 零人工介入验收 + 缺陷注入对照实验（现行 27 种，F01–F27）。
   该板由同一个 Agent 画板与验收。独立上游产出的验证于 2026-12-07 使用 [RC 低通案例](docs/upstream-agent/README.md) 完成，自动取证结果为 5 PASS / 3 FAIL。
4. ~~**修复补丁与回归验证（规划 2(4)）~~ **已完成（只读提案 + 副本回归验证）**：违反项定位、
   分级修复提案、连带影响清单、回归验证均已实现（`assertboard repair [--regress]`，
   见 `docs/repair/experiment.md`）。**引擎仍然只读不写**：提案不写回工程文件，
   回归验证只在案例副本上应用机械提案。
   实测结论（现行）：只改网表属性会引入新增违反 `B1-15c` **与 `B1-27`**（回归未通过、退出码 3）；
   **同步 BOM 后回归依然未通过**（新增违反 `B1-27`：换了值/封装却没换立创编号），
   仍违反 6 条（板上封装 2 条 + 缺定时电阻 2 条 + VCC 无供电来源 1 条 + 器件重叠 1 条），全属人工设计范畴。
   遗留边界：不提供写回开关；BOM / PCB 同步刻意不自动执行；MCP 未暴露 repair 工具。
5. ~~去耦距离等几何断言（规划 2(1) 的举例）~~ **引擎能力已完成，但未进任何案例**：第 28 类断言
   `pcb_pad_distance` 已实现并通过真实文件级能力验证实验（`docs/decoupling-distance/report.md`）。
   **三个案例的意图都没有规定去耦距离阈值**（案例 4 的 `intent.md` 明写本板不含该断言），
   因此按纪律不加进任何案例的断言集——若将来某个案例补上了距离要求，应同时更新该案例断言集与
   `tests/test_pcb_pad_distance.py::test_not_used_by_any_case`。
   遗留边界：距离为 2D 焊盘中心距，不含焊盘尺寸、过孔与回路面积；跨层时低估；4 层板未验证。
6. ~~**与「人工核对」「单模型自查」两种基线对比（规划 4(b)）**~~ **单模型自查已完成，人工核对待填写**：
   单模型自查已实测（`docs/baselines/`）：`deepseek-chat` 10 / 13、`gpt-6.2-astra` 12 / 13，引擎 13 / 13；
   过程中修掉一条会低估基线误报的打分漏洞并重算。
   **人工核对基线仍未完成**：盲评包（`docs/baselines/manual-pack/`，14 个变体、编号打乱、key 在包外）
   与评分器已就绪，等真人评审员填写。
   遗留边界：每个变体每个模型只跑一次（无方差）；命中判定是关键词 + 位号的机械规则；
   摘要由本项目取证层生成，取证层的盲区是基线与引擎的共同盲区。
7. ~~**候选盲区待设计方确认**：基线报出「VCC 网络无供电来源」~~ **2026-12-05 已转正**：
   设计方拍板「VCC 供电要求按项目的来」，核实意图原文后补交付要求与 TP4056 引脚功能要点，
   新增第 29 类断言 `power_net_supply_source` 与案例 1 的 `B1-26`（**FAIL**）。
   遗留边界：**板子未修**（引擎只读，修法只在修复提案里）；无数据手册声明时只能判 `UNVERIFIABLE`；
   默认 `via` 不含二极管（网表不含方向）；案例 3 / 4 的意图没有该要求，故未加断言。
   同类的「换值 / 换封装后立创编号必须重新选型」也已在同日转正为 `B1-27`（见第 13 项）。
8. ~~**断言生成质量的口径对齐与反盲区复跑**~~ **2026-12-09 已完成（5 厂商 6 模型全员 13/13）**：启用工程事实摘要 + 反盲区铁律 + 静态覆盖盲区审计后，Google `gemini-4-neon`、MiniMax `minimax-m4`、Moonshot `kimi-k3`、zeoapi `gpt-6.2-sol`、DeepSeek `deepseek-chat` / `deepseek-reasoner` 全部攻克「U2 缺 RB」并在 13 种注入缺陷上拿到 **13/13（100%）**，见 [5 厂商 6 模型实测报告](docs/model-runs/breath-led-anti-blindspot/quality.md)。
9. ~~**连通性增强（圆弧走线 + `POURED.pourFill` 铜皮孤岛）**~~ **2026-12-09 已完成**：`connectivity.py` 已完整建模合法 `TPcbArc`（DOT/CENT）圆弧铜连通性，并在 `reference_plane.py` + `pcb_net_routed` 支持可选 `include_filled_pours: true` 实心铜皮孤岛连通判定（默认仍保守降级 `UNVERIFIABLE`，兼顾既有基线与对抗测试）。
10. ~~**多层板（4/6/8 层）文件层与运行时联合验证**~~ **2026-12-09 已完成**：除案例 5 官方 4 层板外，已新增独立可运行的 **6 层高速板 `cases/six-layer-hs`（24/24 PASS + 8/8 注入）** 与 **8 层高速板 `cases/eight-layer-hs`（25/25 PASS + 10/10 注入）**，`.epcb2` 多层文件解析器与本机桌面端（半离线模式）运行时取证均已实测打通。
11. **案例 3 的 ERC warning**：`ATTRMATCHCODE`（C1）为库侧警告，可评估是否可通过更换器件消除。
12. **密钥轮换**：本次真实运行使用的两个 API key 曾出现在对话记录中，建议赛后轮换。
13. ~~**运行时取证（规划 3 的 `lceda-pro` CLI + `eda.sch_*` / `eda.pcb_*` / `eda.lib_*` 链路）**~~ **已完成**：
    `evidence/runtime.py` + 6 类新断言（`sch_erc_clean`、`sch_component_no_overlap`、`pcb_drc_gate`、
    `pcb_drc_detailed_clean`、`pcb_stackup`、`lcsc_reselection`，断言类型 29 → 35），
    真实 CLI 4.1.126 的能力验证实验归档在 `docs/runtime-evidence/`；
    案例 1 按设计方确认的交付要求采用 `B1-10`（**FAIL**：U3×U1 重叠）与 `B1-27`（自 2026-12-16 起为 UNVERIFIABLE：6 个器件两侧均无 `Value`）。
    **ERC / PCB DRC / 图元越界 / 叠层仍只是引擎能力，未进案例 1 的断言集**（意图无此要求）；
    是否补意图依据需设计方决定。
    遗留边界：「贴片库有货」无 API 可取证（案例内仍为 `UNVERIFIABLE`；可另附离线供应快照用 `lcsc_supply_status` 判定）；布通率接口需会改板的 jobId → 刻意不做；
    DFM 在非私有化构建不可用；**工程改动后必须重新执行 `assertboard runtime <case>`**，
    否则运行时断言会如实降级为 `UNVERIFIABLE`。
14. ~~**官方四层板案例（规划 4(a)）**~~ **2026-12-06 已完成**：案例 5 `prompt-badge-4layer`
    （`runtime_only` 外部工程）——按固定 commit `84560a0` 拉取上游 `board/rev3-4layer`，
    **上游无 LICENSE，故只归档验收报告、派生事实与逐文件 SHA-256**；取证扩展到生产数据并新增 12 类断言（35 → 47），
    实测 **21 条 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE**（`PB-21` 自 2026-12-16 起为 UNVERIFIABLE），报告见 `docs/official-4layer/report.md`。
    遗留边界：官方「BOM 导出 295 行」CLI 复现不了（只能导出 19 行分组 BOM、数量合计 295）；
    「贴片库有货」仍无 API 可取证（`PB-20` 人工确认；现已可用离线供应快照 + `lcsc_supply_status` 判定）；
    严格口径的 2 条 FAIL（`PB-3` / `PB-18`）根因是 `U6` 嘉立创二维码封装，
    豁免写法是否可接受需评审方确认。

## 九、许可

AssertBoard 自有代码、文档和自建示例采用 [MIT 许可证](LICENSE)。
案例 5 使用的上游四层板工程及其导出产物遵循上游项目的授权，来源见 [案例 5 工程说明](cases/prompt-badge-4layer/intent.md)。
