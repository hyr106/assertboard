# Changelog

## [0.16.0] - 2027-01-02

- **双分支正式整合**：完成 `main`（145 提交）与 `codex/assertboard-acceptance`（67 提交）统一合并（`b14513e`），保留双方完整提交历史；统一基线为 **144 类断言 / 19 个可运行案例 / 2,067 项全绿回归测试 / 152/152 缺陷检出、0 误报**。
- **离线供应、数据手册与 SPICE 快照全链路加固**：
  - 公共层 `_snapshot_json.py`：拒绝任意层重复键（`unique_fields`）与空字节/异常 `PathLike`/非路径类型（`require_file_path`），并支持合法 `pathlib.Path`。
  - 供应快照（`supply.py`、`supply_fetch.py`）：`parse_supply_float` 阻止 JSON 与 HTML 商品页价格/主库存下溢误写成零；拦截 `productModel` 非字符串值、币种矛盾与推荐商品误采，异常报价与库存独立隔离。
  - 数据手册快照（`datasheet.py`）：`parse_datasheet_float` 与 `field_value_as` 阻止 JSON 读取与单位换算将非零极小值下溢为零；严格校验 `package`/`parsed.package`/`lcsc`/`source` 类型与 `pdf_sha256` 来源一致性；支持单料号错误隔离。
  - SPICE 快照与求值（`spice.py`、`evaluators_snapshots.py`、`snapshot_digest.py`、`reasons.py`）：支持仅支路电流工作点；拒绝空工作点表吞入模型参数及损坏行遮蔽冲突；使用独立高精 `Decimal` 环境核算预算/降额/热余量；离线结果与盲审摘要隐藏本机绝对目录。
- **单板交互式 HTML 报告升级（`src/assertboard/html_report.py`）**：默认快照面板统一沿用引擎校验；隔离异常 SPICE/手册/供应记录并展示复验提示；供应面板显示 MOQ 与完整阶梯价；手册面板支持规范单位换算、不可换算提示、可展开原文与完整 PDF SHA256；标注自定义手册来源，隐去绝对来源目录。
- **PCB/原理图/生产/CLI/MCP 鲁棒性深化**：拦截截断与非有限 `R`/`CIRCLE`/`ARC`/`L` 路径参数穿透及顶点错位；旋转焊盘包围盒先缩放再相加、酸陷阱点积先归一化避免假溢出；补齐 `engine`/`schematic`/`production`/`doctor`/`generate` 空字节与异常 `PathLike` 防护及布尔标志严格解析。
- **测试基线对齐**：更新 `tests/test_parser_and_evaluator_boundaries.py` 的 `AO3400A` MPN 测试夹具；修正 `tests/test_robustness.py` 3 项滞后的极端几何溢出断言预期。

## [0.15.0] - 2026-12-31

- **修复 `render_gate_html` 阻断断言 ID 漏显 bug 并实现 `diff`/`gate` HTML 交互对齐**：此前单报告门禁视图只读 `gate.blocking_ids`（`gate_report()` 实际写入 `release.blocking_ids` 与顶层 `fail_ids`），导致有真实 FAIL 时仍显示「阻断断言：无」；现按 `gate.blocking_ids` → `release.blocking_ids` → `fail_ids` 准确回退展示。`render_diff_html` 新增严重度下拉框（`#dsev-filter`）与带 UTF-8 BOM 的筛选 CSV 导出（`exportDiffCsv`）；`render_gate_html` 新增判定标签（`ALL`/`FAIL`/`UNVERIFIABLE`/`ERROR`）、严重度筛选（`#gsev-filter`）、搜索框与筛选 CSV 导出（`exportGateCsv`）。JS 字符串全部在 f-string 外预计算，保持 Python 3.9/3.10 兼容。
- **SARIF 2.1.0 规则描述与去重指纹增强（`src/assertboard/diff.py`）**：`_rules_for` 惰性读取 `describe_kind` 填充中文 `shortDescription.text` 与 `properties.default_severity`（未知类型安全回退）；`report_to_sarif` 与 `diff_to_sarif` 统一输出稳定的 `partialFingerprints["assertboard/v1"]`（`{case}::{id}::{kind}`），便于 GitHub Code Scanning 跨提交去重。
- **评委 3 分钟离线体验包扩展至 5 份报告（`tools/try_demo.py`）**：新增 `05-official-6layer-gate.html`（官方六层示例 `pix-esp32-p4` 单报告 CI 门禁视图，直接展示 `P6-04` 阻断断言 ID），完整覆盖 `run`/`diff`/`gate` 三大 HTML 引擎；页头页脚动态引用 `__version__`；同步 `docs/try-it-task-card.md` 与 `tests/test_try_demo.py`。
- **新增回归与边界测试**：`tests/test_diff_sarif_and_gate_html.py`（5 项），覆盖 gate/diff HTML 交互控件与 XSS/孤立代理字符、SARIF 增强与指纹稳定性、含控制字符与三种策略的 JUnit XML 合法性解析，以及 `intent_coverage` 对 UTF-8 BOM、围栏代码块与转义竖线表格的处理。

## [0.14.1] - 2026-12-31

- **修复 `src/assertboard/html_report.py` 在 Python 3.9/3.10 下的 f-string 反斜杠语法错误**：`v0.14.0` 中 `REPORT_CASE_NAME` 内联表达式在 f-string `{...}` 内含 `\\/`，导致 CI Python 3.10 矩阵报 `SyntaxError`、`ruff`（`target-version = "py39"`）报错；现改为在 f-string 外预计算 `case_js`。
- **新增永久 Python 3.9 语法兼容守卫**：在 `tests/test_html_and_skill_ux.py` 增加 `test_all_python_sources_parse_under_python_3_9`，用 `ast.parse(..., feature_version=(3, 9))` 扫描 `src/`、`mcp/`、`skill/`、`tests/` 全部 Python 源码，防止今后再次混入 Python 3.12 专属语法。

## [0.14.0] - 2026-12-31

- **交互式 HTML 报告体验打磨（`src/assertboard/html_report.py`）**：新增严重度下拉筛选（`#sev-filter`：`blocker`/`major`/`minor`/`info`，与判定/关键词联动，`focusAssertion` 自动重置）、PCB 2D SVG 缩放控制（`0.5×–4×` 缩小/放大/百分比指示/重置，打印自动隐藏）以及当前筛选可见行一键导出 RFC-4180 CSV（含 UTF-8 BOM `\uFEFF`，兼容 Excel 中文显示）；保持零外部依赖与严格 XSS 转义。
- **Skill 脚本安全与体验增强**：`skill/assertboard/scripts/preflight.py` 新增 `--intent-coverage`（可选附意图章节覆盖率与来源可追溯率摘要）、`--quiet`、`--diff-html` 缺 `--since` 拦截与输出路径只读守卫（禁写入案例目录内、禁覆盖输入或双输出同名互覆）；`repair_preview.py` 新增 `--level` 等级过滤、`--quiet` 与同口径输出路径守卫；同步 `skill/assertboard/SKILL.md`。
- **核心工程解析器边界加固**：`src/assertboard/evidence/nominal.py` 提前拦截非 `ohm`/`F`/`H` 未知量纲，扩展尾置 `R` 分支支持小数分流阻值（如 `0.1R`、`4.7R`、`.25R`）；`src/assertboard/evidence/schematic.py` 对 `META.title` 做 `.strip()`，避免纯空白标题覆盖文件名回退。
- **深度边界与 UX 测试套件**：新增 `tests/test_parser_and_evaluator_boundaries.py`（9 项）与 `tests/test_html_and_skill_ux.py`（3 项），覆盖标称值量纲与小数 `R`、原理图多页/旋转镜像/墓碑记录/非有限坐标、数据手册 PDF 异常与单位换算、`component_derating`/`thermal_margin` 边界与封装失配、覆铜实心与内孔挖空精确距离、HTML 交互控件与 XSS 转义，以及 Skill 脚本全部新参数与路径守卫。

## [0.13.0] - 2026-12-31

- **CLI 交互体验升级（`kinds` 筛选与 `run` 终端过滤）**：`assertboard kinds` 新增 `--search`、`--severity`（`blocker`/`major`/`minor`/`info`）、`--prefix` 筛选（支持 `--json` 且与 `--describe` 互斥）；`assertboard run` 新增 `--fail-only` 与 `--summary-only` 终端输出控制（不影响保存的 JSON/MD/HTML 报告与退出码，彼此互斥）。
- **只读 MCP Server 扩展至 15 个工具**：`list_assertion_kinds` 新增 `search`/`severity`/`prefix` 筛选；新增 `inspect_snapshots`（只读检查 `supply-snapshot.json` / `datasheet-snapshot.json` / `spice-operating-point.json` 完整性，防路径穿越、省略本地 PDF 路径）与 `check_project_format`（只读预检 `.eprj3` 清单与 `.epcb2`/`.esch2`/`.epan2`/`.ecfg` 源码格式，默认纯离线校验 `HEAD||DATA|` 协议并兼容真实嘉立创空 DATA 墓碑行 `|||`，传 `use_cli=true` 调用官方 `format validate`）；全 15 工具保持严格只读、零模型调用、零写回工程。
- **核心工程证据与快照断言加固**：
  - `src/assertboard/evidence/spice.py`：新增 `_NONFINITE_LINE_RE`，在工作点表内遇到 `nan`/`inf`/`-inf` 立即抛 `SpiceError`（杜绝静默截断）；`_validate_map` 拦截归一后重复键（如 `vout`/`VOUT`、`3v3`/`V(3v3)`、`v1`/`v1#branch`）。
  - `src/assertboard/evidence/supply.py`：`load_supply_snapshot` 捕获 `RecursionError` 转为 `SnapshotError`；`unit_price_at` 拦截非正/布尔 `qty` 与非法布尔阶梯档位。
  - `src/assertboard/evaluators_snapshots.py`：`eval_lcsc_supply_status` 增加 `math.isfinite(total_cost)` 校验，总成本溢出时诚实返回 `UNVERIFIABLE`。
  - `src/assertboard/evidence/production.py`：`inspect_gerber` 补充捕获 `zlib.error` / `ValueError`，损坏压缩流安全回报 `magic_ok=False`。
- **测试覆盖深化**：新增 `tests/test_cli_ux.py`（4 项）、`tests/test_evidence_hardening.py`（5 项），并在 `tests/test_mcp.py` 补充 3 项（64 → 67 项），覆盖 15 个 MCP 工具、CLI 筛选/输出过滤及核心取证与断言边界。

## [0.12.0] - 2026-12-31

- **统一缺陷注入基准扩面至 17 案例 / 152 缺陷（覆盖全部 17 个含本地文件案例，100% 检出、0 误报）**：新增 `upstream-rc-filter` 缺陷池（`UR00` 对照 + `UR01` 网表断路 + `UR02–UR08` 模拟运行时异常读数：`UR03` 同步追加 Inner1/Inner2 铜层明细以满足叠层自洽校验）；`DEFECT_BENCHMARK_GUARD: PASS (cases=17, injected=152, detected=152, expected=176/176, unv=0, false_alarm_cases=0)`。
- **阶段 4 49 类补齐与 16 厂商同版本 × 同样例受控执行器**：新增零依赖 `tools/run_stage4_compat.py`（默认 `--dry-run` 零 API 调用，`--execute` 受 `2027-02-01` 日期硬门禁保护并支持 `--allow-early`/`--budget-cap`/`--resume`/`--auto-configured`，绝不泄露密钥；`--mode verify-compat` 校验 `mode=live`、`blind=true`、基准 `assertions_sha256`/`digest_sha256` 一致性并严格按厂商去重只计 1 次）；新增 8 项离线单测 `tests/test_run_stage4_compat.py` 并在 `ci.yml` 新增 dry-run 冒烟检查。
- **修复 `tools/sync_doc_numbers.py` 合规表尾换行吞没 bug**：收紧 `_CASE_TABLE_RE` 不再吞掉末行 `\n` 并恢复 `docs/contest-compliance.md` 表格与引用块之间的空行；新增回归测试 `test_update_compliance_table_preserves_trailing_newline`。
- **现行赛事交付文档对齐**：刷新 `docs/contest-compliance.md`、`docs/submission-intro.md`、`docs/goal-alignment.md`、`docs/optimization-plan-2027-02-10.md`、`docs/ci-gate.md`、`docs/try-it-task-card.md`、`README.md` 与 `README.en.md`（保留历史快照不动）；`reusable-gate.yml` 固定 `@v0.12.0`。

## [0.11.0] - 2026-12-31

- **统一缺陷注入基准扩面至 16 案例 / 144 缺陷（100% 检出、0 误报）**：新增 `crystal-guard-min`、`diff-pair-min`、`hv-creepage-min`、`led-matrix-min`、`mounting-holes-m3`、`qfn-fanout-min`、`smt-fiducial-min` 7 个最小夹具缺陷池（各 1 对照 + 2 手术级缺陷，共 +14 缺陷；其中 `DP01`/`LM01`/`LM02` 如实标注为修改变体副本 `runtime/evidence.json` 模拟异常运行时读数）；`DEFECT_BENCHMARK_GUARD: PASS (cases=16, injected=144, detected=144, expected=168/168, unv=0, false_alarm_cases=0)`。
- **GitHub Action / 可复用工作流 / CI 闭环升级**：`action.yml` 与 `tools/github_action.py` 新增 `gate-html` 输入与输出；`.github/workflows/reusable-gate.yml` 支持 `html-report` 与 `gate-html` 并随产物上传；`.github/workflows/ci.yml` 新增 `plan_stage4_compat.py --check` 守卫并在 `CI gate smoke` 中验证 `--html artifacts/gate.html`。
- **Skill 预检脚本增量对比 HTML**：`skill/assertboard/scripts/preflight.py` 新增 `--report-json`、`--since`、`--fail-on` 与 `--diff-html`，支持宿主 Agent 一键产出验收报告与改版增量 HTML（缺省参数完全保持向后兼容）。
- **评委与社区 3 分钟离线体验包**：新增零依赖 `tools/try_demo.py`（一键生成总览页 `index.html` 与 4 份交互式 HTML 报告：呼吸灯 `NO_GO`、电源快照板、上游改版增量对比、8 层高速板 `PASS`）与 `docs/try-it-task-card.md` 统一体验任务卡。

## [0.10.0] - 2026-12-31

- **交互式 HTML 报告全面升级（`run --html` / `diff --html` / `gate --html`）**：`run --html` 新增「离线快照证据摘要」卡片（LCSC 供应、数据手册额定与 PDF SHA、SPICE 工作点）、覆铜（`layer-pours`）与丝印（`layer-silk`）独立图层开关及运行时取证来源条；新增 `render_diff_html` 与 `render_gate_html` 并接入 `assertboard diff --html` / `gate --html`（含单报告与 `--since` 增量模式、8 项 KPI 筛选、关键词检索、打印/导出 PDF 排版、XSS 转义与输出路径防覆盖）。
- **统一缺陷注入基准扩面至 9 案例 / 130 缺陷（100% 检出、0 误报）**：新增 `power-snapshot-min`（`P00` 对照 + `P01–P08` 覆盖供应/降额/热余量/SPICE 快照缺陷）与 `schematic-blocks-min`（`S00` 对照 + `S01–S04/S06–S18` 覆盖 17 类原理图域缺陷；`X-SCH-5` 因已锁定断言集仅声明单条电源轨如实跳过并注明）；`DEFECT_BENCHMARK_GUARD: PASS (cases=9, injected=130, detected=130, expected=153/153, unv=0, false_alarm_cases=0)`。
- **阶段 4 离线准备与 16 厂商兼容性规划工具**：新增零依赖 `tools/plan_stage4_compat.py`（支持 `--check` 防漂移）生成 `docs/stage4-compat-plan.md`，将剩余 49 类非 5 厂商断言收敛为 10 个最小批次（基础 74 次 / 最坏 148 次调用），并列出全部 16 家已注册厂商的同版本×同样例兼容性验证方案（对齐专家评审兼容性加分规则，2027-02-01 前不调用真实 API）。
- **JLCEDA CLI 4.1.128 兼容性与赛事话题/合规同步**：核实原生正常工程在 CLI 4.1.128 lenient 模式下报字段级 `SCHEMA_TYPE` 错误时 `eval_pcb_format_crosscheck` 诚实返回 `UNVERIFIABLE`，更新 `TestRealCli` 覆盖两种合法分支（本机 40/40 全绿）；`README.md` 顶部补充官方无空格可跳转话题 `#嘉立创EDAAI生态热身赛`，并刷新 `docs/contest-compliance.md` 与 `docs/optimization-plan-2027-02-10.md`。

## [0.9.287] - 2026-12-31

- **共享几何、连通性与圆弧基元溢出/NaN 吞没加固**：`connectivity.py`（`point_to_segment` / `segment_to_segment` / `sample_arc_segments`）、`geometry.py`（`point_rect_distance` / `segment_rect_distance` / `rect_rect_distance` / `segment_polygon_distance` / `rect_polygon_distance` / `arc_points` / `arc_rect_distance`）与 `pcb.py`（`PcbArc.length_mil` / `PcbArc.midpoint_mil`）统一在入口、旋转/插值与归约循环校验有限性：极端坐标（±1e308）与 NaN/inf 不再被 `min(...)` 吞没或返回 `inf`，而是显式返回 `NaN` / 空列表；`sample_arc_segments` 改为在计算采样步数前先校验 `max_step_deg` 有限性；`PcbArc.midpoint_mil` 改为 `x1/2 + x2/2` 避免大坐标求和溢出。`tests/test_geometry.py` 新增回归测试，19 个案例基线判定零变化。
- **只读 MCP server 扩展至 13 个工具**：`mcp/assertboard_mcp.py` 新增 `check_intent_coverage`（评测 `intent.md` 章节/表格细项覆盖率与来源可追溯率，支持可选 `include_markdown`）与 `check_environment`（只读环境与就绪度自检，默认 `check_eda=false` 保持离线且绝不泄露 API 密钥），严格维持只读、零外部模型调用、不写回工程约束；`tests/test_mcp.py` 补齐正常路径、错误路径与密钥脱敏测试。
- **文档与 Skill 同步及 `CHANGELOG.md` 孤立 NUL 字节修复**：修复 `CHANGELOG.md` 历史条目中 1 处误入的 NUL 字节（`不再因 \x00 == 0 判 PASS` → `不再因 0 == 0 判 PASS`），避免 Git 与文本工具将其误判为二进制文件；同步 `skill/assertboard/SKILL.md`（13 个 MCP 工具、离线快照 CLI `supply`/`datasheet`/`spice` 与可复用工作流/pre-commit）、`docs/ci-gate.md`、`docs/goal-alignment.md`、`docs/contest-compliance.md`（18 → 19 个案例）、`README.en.md` 与 `README.md`。

## [0.9.286] - 2026-12-28

- **可见位号 `Designator` `ATTR` 纳入丝印图元模型与摘要**：`PcbSilkMark` 新增 `is_designator` / `font_size_mil` / `origin` / `angle_deg` 可选字段；`load_pcb` 将 `board_doc` 中 `valueVisible=true`、位于丝印层（3/4）、几何有限的位号 `ATTR` 文字收集为 `kind="string"` 的丝印图元（坐标与层号已是最终板坐标/丝印层，不做封装局部二次变换），摘要 4.10 以 `string[位号]` 展示并注明锚点与字形外接框区别。`eval_pcb_silkscreen_pin1_marker` 排除位号文字作为 1 脚/极性标记候选，避免位号冒充极性标识；`pcb_silkscreen_over_pad` / `silkscreen_over_via` 亦将其纳入真实丝印油墨核对。19 个案例基线判定零变化。
- **`detect_reason_conflict` FAIL 侧复合句式去误报**：新增 `_is_satisfaction_negated_or_refuted`，对同一分句内「并非/并不是/绝不是…满足（符合）」的全称否定，以及「…满足/符合…但（然而/不过）…违反/不满足/不成立/并非」的局部满足后整体违反句式不再误标 `reason_conflict=True`；`PASS` 下的违反描述、`FAIL` 下的「断言成立」等真矛盾保持原检出能力，模型 `verdict` 与 `reason` 均不被改写。
- **4 厂商真盲审复测（6 案例 12 条候选 × 4 厂商 = 48 槽位，48/48 `ok=true`）**：客观选取上一轮复测全部 11 条候选 + 受位号丝印修复直接针对的历史分歧项 `EL-18`。`EL-18` 由历史 3 家全 FAIL 变为 4/4 全票 PASS（模型理由明确引用 `string[位号]` 行）；同口径 11 条模型 PASS 32→34、`UNVERIFIABLE` 5→4、`FAIL` 7→6（全票 PASS 5→4，`X-DFM-3` 因字形外接框问题回落 3/4 原样保留）；12 条合计 PASS 38、`UNVERIFIABLE` 4、`FAIL` 6。覆盖矩阵保持 144/144 `covered`，`manual-pack` 与 `docs/crosscheck-expansion/verification.json` 同步刷新。详见 `docs/crosscheck-runs/blind-silk-designator-4vendor-2026-12-28/`。
- **测试基线**：新增 `tests/test_silk_designator_and_conflict.py`（10 项测试），全仓回归 1798 → **1808** 项（69 → 70 个测试文件）。

## [0.9.285] - 2026-12-28

- **高压爬电补查 `POURED` 铺铜实际铜皮**：`reference_plane.py` 新增解析基元级线段到铜皮距离（线段与圆/圆弧用二次方程显式求交并按扫角筛选，不漏非相切横穿点）、旋转矩形到铜皮距离、铺铜孤岛间距离与多孤岛包装函数（任一孤岛畸形抛 `ValueError`）；`eval_pcb_creepage_hv_clearance` 纳入同层高压铺铜×低压离散、低压铺铜×高压离散、高压铺铜×低压铺铜配对，内孔挖空区精确处理，缺填充或解析异常判 UNVERIFIABLE，不再静默略过铺铜通道。
- **立碑热对称消除无走线静默跳过假 PASS**：`eval_pcb_tombstone_pad_symmetry` 对连接走线宽为 0（如仅靠铺铜连接的 `C1.2`）的候选焊盘不再 `continue` 略过，记入未核对清单；有其余器件超比例违规仍优先 FAIL，无违规则诚实判 UNVERIFIABLE。`dfm-prod-min` 的 `X-DFM-6` 由假 PASS 转 UNVERIFIABLE，案例基线更新为 `70 = 66 PASS / 0 FAIL / 4 UNVERIFIABLE`（`CONDITIONAL`），37/37 缺陷注入与统一缺陷基准（105/105 注入、126/126 预期断言、对照误报 0）保持通过。
- **开槽净距精确旋转矩形与铜圆弧补查**：`eval_pcb_slot_and_board_cutout_clearance` 焊盘由外接圆近似改为 `rect_rect_distance` 精确旋转矩形距离，消除细长/斜放焊盘假违规；新增 `board.arcs` 铜圆弧段净距核对。按 `intent.md` §9 明确验收对象限定为「焊盘、过孔与走线」，不强加铺铜项。
- **意图摘录支持节号与多 Markdown 文件**：`extract_intent_excerpt` 支持 `§x.y` / `第 N 节` 引用与自动包含下级子章节，支持 `source` 中显式点名的纯文件名 `.md`（如 `selection.md`）分段抽取，白名单拒绝路径穿越与含 `assertion` 文件名、非 UTF-8 安全跳过，剔除含判定词行；每个文件独立预算。此前 241 条含 `intent.md` 来源中 77 条空摘录（如 `intent.md §7`）现已正常返回原文。
- **符号引脚名与盲审纯几何事实补齐**：`SchComponent` 新增 `pin_names`（从 `.esch2` 符号库 `Pin Number`/`Pin Name` 属性解析，处理墓碑与撤销属性），摘要新增 1.4 符号引脚号与 Pin Name 对照；盲审摘要新增 4.16 同面器件焊盘外包络 AABB 净距、4.17 同网同层走线端点交汇出射内夹角、4.18 丝印油墨边到同面贴片焊盘铜边最小净距、4.19 铺铜 POURED 实际铜皮与同层异网离散铜图元最小净距及网络铜层分布，4.4 显式说明包络非处处有铜。全部 17 个可构建盲审摘要 <120,000 字符且无判定词/断言 ID/本机绝对路径。
- **4 厂商真盲审复测（11 条上轮未全票 PASS 候选）**：44/44 槽位 `ok=true`，模型 PASS 26→32、`UNVERIFIABLE` 11→5（−54.55%）、`FAIL` 7→7（`X-DFM-14` 的模型 FAIL 由 1 降为 0），4/4 全票 PASS 候选 0→5（`X-DFM-3`、`X-DFM-5`、`X-DFM-7`、`X-HV-1`、`X-LDO-9`）；模型结论原样保留，逐条归因归档于 `docs/crosscheck-runs/blind-pour-pin-facts-4vendor-2026-12-28/`，覆盖矩阵保持 144/144 `covered`。同步刷新 `manual-pack` 与 `docs/crosscheck-expansion/verification.json`（对已并入候选 `X-DFM-6` 的基线内 UNVERIFIABLE 显式白名单化并钉死在测试中）。
- **测试基线**：新增 `tests/test_copper_pour_and_facts.py`（18 项测试），全仓回归 1780 → **1798** 项（68 → 69 个测试文件）。

## [0.9.284] - 2026-12-28

- **丝印油墨线宽、圆弧与闭合轮廓真实建模**：`PcbSilkMark` 解析并携带 `width_mil`（`POLY`/`LINE`/`ARC` 的 `width` 与 `STRING` 的 `strokeWidth`，缺失/非法记 `NaN` 触发不可判定）；`POLY` 支持显式闭合首尾重复判定（开放折线与单段圆弧拐角绝不补假闭合弦）、`R` 旋转矩形与 `CIRCLE` 完整圆环、`ARC` 弧中段采样；`silkscreen_over_pad` 与 `silkscreen_over_via` 从中心线口径改为油墨边口径（计入 `width/2` 半宽，线宽缺失判 UNVERIFIABLE）。
- **安装孔非豁免铺铜实际铜皮净空闭环**：新增 `point_to_pour_copper_distance_mil` 与 `pour_copper_bbox_mil`（按 `POURED` 裁剪后铜皮的 L/A/C 解析基元精确求点到铜皮距离，内孔挖空区正确返回正距离，`0.1 mil` 单位换算为 mil）；`pcb_mounting_hole_clearance` 在器件/走线/过孔之外补查外层非豁免铺铜实际铜皮，缺填充记录或解析异常判 UNVERIFIABLE，不伪装 PASS。
- **盲审摘要几何与库字段事实补齐**：4.1 新增 `footprint_uuid` 到封装文档名/位号对照；4.4 输出覆铜孤岛数、精确包络及大钻孔孔心到各铺铜实际铜边的最近距离；4.10 输出真实丝印 `width` 替代「未提供线宽」错误说明；新增 4.14 异网焊盘-焊盘最小铜边净距与 4.15 按无序网络对汇总最小铜净距；运行时摘要新增 `production.sch.table` 器件属性表与系统库 `otherProperty`（`Supplier Footprint`/`Manufacturer Part`/`Value`）明细表。新增 `tests/test_silk_pour_geometry.py`（13 项测试），全仓回归 1767 → 1780。

## [0.9.283] - 2026-12-28

- **修复 `pcb_mounting_hole_clearance` 板外假 PASS 漏洞（5 厂商真盲审抓出）**：旧实现只算孔心到板框线段距离，孔心落在板框外越远，距离反而越大，导致 `mounting-holes-m3` 的 H2（位于板外 61 mm）「距板边 >= 3.0 mm」判 PASS。现用 `_point_in_polygon` 判定孔心必须在板框轮廓内部，中心在板外时净距记负并判 FAIL（附 Violation 说明）。
- **修正 `mounting-holes-m3` 安装孔坐标与口径**：构建脚本原 H2 坐标 `(3600, 200)` mil 超出板宽 `1181` mil，且原 H1 `(200, 200)` mil 的 6 mm 焊盘与非 GND 走线重叠 0.127 mm；现将 H1/H2 移至中心对称干净位置 `(160, 625)` / `(1021, 625)` mil（距板边约 4.06 mm，非 GND 走线距孔心 >5.5 mm），`intent.md` 明确中心须在板框内；`MH-1`/`MH-2`/`X-MH-1` 基线 3/3 PASS，新增板外/贴边/干净位置正负例测试。
- **新增运行时归档事实盲审摘要 `runtime_digest.py`**：从 `runtime/evidence.json` 与 `runtime/format-validation.json` 渲染生产导出文件字节数与 BOM 数量合计、叠层总厚源值与 mil→mm 换算及分层厚度、DRC `drcGate` 与分组计数、ERC `ercGate` 与规则统计、系统库命中立创编号清单，以及官方 `format validate` 归档计数与当前本地 PCB sha256 一致性事实。严格过滤判定词、断言编号与本机绝对路径；接入 `baseline.build_digest` 与 `crosscheck.build_blind_digest` 回退路径，无运行时证据案例摘要逐字节不变，有完整 DRC/ERC 归档时第 6 节不再误列「未提供 ERC / DRC 检查报告」。
- **4 厂商真实盲审复测验证改善**：对第七轮中 4 家作答厂商未全票 PASS 的 24 条候选，用新摘要与修复后案例在 DeepSeek/MiniMax/Moonshot/Gemini 上复测（96/96 槽位成功；欠费 zeoapi 不做注定失败的调用）。模型判 PASS 29→76、`UNVERIFIABLE` 55→16（−71%）、`FAIL` 12→4（−67%），4/4 全票 PASS 候选 0→10 条。8 份新 `live/blind` 记录、预检与前后对比归档于 `docs/crosscheck-runs/blind-rt-digest-4vendor-2026-12-28/`，摘要哈希可用仓库内断言集独立重算一致；历史 `expansion-2026-12-27` 原记录不改写；覆盖矩阵保持 **144/144 `covered`**。
- **测试基线**：全仓回归测试 1758 → **1767** 项（`mounting-holes-m3` 新增 3 项、`test_runtime_digest.py` 新增 6 项）。

## [0.9.282] - 2026-12-27

- **阶段 4 真实盲审扩面完成，144/144 类断言全部达到盲审 `covered`**：将 `docs/crosscheck-expansion/candidates.json` 暂存的 75 条可追溯候选断言（覆盖此前剩余 65 个 `no_local_case` kind）正式并入 14 个 `cases/*/assertions.json`（可运行案例仍为 19 个）。并入后 75 条候选引擎复跑全部 PASS（合计全 PASS），既有断言判定零漂移；覆盖矩阵 `covered` 由 79 → **144**（`no_local_case` 65 → **0**，`partial=0`、`missing=0`），其中 94 类获 5 厂商覆盖、24 类获 4 厂商、26 类获 3 厂商。
- **真实 5 厂商盲审与诚实额度留痕**：5 家预检（`--timeout 120 --max-tokens 8192`）全部 READY，归档于 `docs/crosscheck-runs/preflight-2026-12-27.json`；盲审记录（`mode=live`、`blind=true`）归档于 `docs/crosscheck-runs/expansion-2026-12-27/`。共 `ok_calls=351/375`：`deepseek/deepseek-chat`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon` 四家各 **75/75** 成功，`zeoapi/gpt-6.2-astra` 完成 **51/75** 后因账户预扣余额不足返回 HTTP 403 `insufficient_user_quota`（24 个失败槽位与上游原始报错原样保留，未删改、未伪造成功）。75 条候选中模型与引擎一致 31 条、分歧 25 条、槽位不完整 19 条（共 44 条自动升级人工复核，引擎 PASS 判定不被模型投票翻转）。执行中途曾遇本地代理约 2 分钟全链路 SSL EOF/Tunnel 502 瞬断，恢复后通过 `--resume` 仅补未完成槽位跑齐其余 4 家。
- **新增可选法定人数参数 `--min-reviewers`**（`tools/check_expansion_records.py` 与 `tools/merge_expansion_candidates.py`）：**缺省不传时严格全员模式完全不变**（要求 manifest 全员 `ok=true`，全部既有测试原样通过）。显式传入 `3..N_reviewers` 整数时按每候选最少有效复核员数放行，但 `summary.all_complete` 仍保持严格全员完成口径（未全员 ok 即为 `False`），另给出 `quorum_satisfied` 与逐目标 `non_quorum_slots` 失败明细；哈希、规格指纹、`--verify-digest`、去重与 `real_model_calls` 自洽检查一概不豁免。本轮并入使用显式 `--min-reviewers 4` 与 `--verify-digest`（14 案例摘要指纹重算全过）。
- **阶段 2 守卫支持已并入归档生命周期**：`validate_candidates` 对已在案例中的候选要求与案例内定义逐字段完全一致且对应 kind 已达 `covered`（防归档后漂移）；对未并入的新 ID 候选仍严格要求属于当前 `no_local_case` 开放缺口；`_merged_assertions_doc` 幂等去重，`build_verification` 按是否已全部并入输出 `coverage_status="merged"`，`verification.json` 已同步重建。`candidates.json` 原始字节保持不变。新增结构化执行摘要 `docs/crosscheck-expansion/stage4-execution.json`。
- 测试与文档：新增 4 项单元测试（已并入候选定义篡改/未覆盖拒绝 1 项，`min_reviewers` 放行留痕、低阈值与非法参数拒绝、合并器法定人数门禁 3 项），测试基线 1754 → **1758**；更新 README/README.en/CHANGELOG/`docs/api-verification-plan.md`/`docs/crosscheck-expansion/README.md`/`docs/optimization-plan-2027-02-10.md` 与 `docs/baselines/current.json`；修正 `README.en.md` 遗留的 18 runnable cases 旧表述。

- **案例 4 缺陷注入补盲（F28–F30）与现行归档同步**：并入 12 条候选后，`ldo-3v3-min` 新增 4 个此前未被注入触发的类别（`component_mpn_allowlist`、`component_mpn_pcb_footprint_pair`、`net_no_short_between_rails`、`net_forbidden_members`）。未削弱类别级覆盖守卫，而是新增 F28（稳压器 MPN 错料）、F29（VIN/3V3 经 0Ω 电阻短接）、F30（输出电容错挂 VIN）三个真实网表缺陷；案例 4 注入由 27/27 提升至 **30/30 检出、0 误报、除 `manual_confirm` 外全部类别均被触发**，7 组统一缺陷基准由 102/102（预期 122/122）提升至 **105/105（预期 126/126）**，`docs/defect-injection-unified/` 已重算刷新。`docs/repair/` 现行确定性归档（`result.json`、`report.md`、`exp-bom-sync.json`）与各案例基线测试同步到并入后口径（如 `breath-led` 59=43/9/7、`six-layer-hs` 26/26、`dfm-prod-min` 70=67/0/3、`ldo-3v3-min` 66=61/0/5）；阶段 4 合并演练测试改为先在临时副本剔除候选重建并入前基线。

## [0.9.281] - 2026-12-27

- 盲审摘要离线快照证据通道（新增 `src/assertboard/evidence/snapshot_digest.py`，接入 `baseline.build_digest` 与 `crosscheck.build_blind_digest` 回退分支）：当案例根目录存在默认离线快照（`supply-snapshot.json`、`datasheet-snapshot.json`、`spice-operating-point.json`）时，盲审摘要自动纳入库存/生命周期/阶梯价格/MOQ、数据手册额定与热参数（规范单位、`value`、原文行 `line`、`package` 与 `pdf_sha256`）以及 SPICE 节点电压与支路电流原始带符号值，并附阶梯单价/降额/热核算/符号约定口径说明；同步精确维护「未提供的数据」清单。无默认快照的既有案例盲审摘要逐字节不变；输出不含判定词、`assertions` 元数据、断言编号或本机绝对路径，损坏快照如实标注「无法解析、事实不可用」。
- 修复 `spice` 解析器对 ngspice 数字开头网络名写法的截断缺陷：ngspice-41 对网络 `3v3` 输出 `V(3v3)`，原 `_NODE_LINE_RE` 不匹配且触发「读到数据后遇非匹配行即结束表」，导致 `V(3v3)` 及其后的 `vin` 整行漏掉。现支持 `V(...)` 包裹与数字开头裸名，节点键归一化为裸名，`lookup_signal` 对 `3v3` 与 `V(3v3)` 双向等价查找（实测真实 ngspice-41 日志三节点 `v_sense=1.65 / 3v3=3.3 / vin=5.0` 全部解析）。
- 新增第 19 个可运行案例 `cases/power-snapshot-min/`：5V→3.3V LDO（AMS1117-3.3 `C6186`）+ AO3400A（`C20917`）低边开关纯网表工程，归档真实证据——4 份真实 LCSC 商品页 HTML 经 `assertboard supply` 解析的 `supply-snapshot.json`（USD 计价、`active`）、3 份真实 PDF 经 `assertboard datasheet --package ... --snapshot ... --merge` 抽取的 `datasheet-snapshot.json`（记录 `pdf_sha256` 与原文行，官方链接 `pdf_url` 可追溯）、真实 ngspice-41 `.op` 原始日志与 `.cir`（`spice/` 目录）及导出快照。11 条断言 = 10 PASS / 1 FAIL（`PSM-TH-U1-AMBIENT70` 在 70°C 密闭机箱工况下 `Tj=100.60°C > 100°C` 降额限值，余量 -0.60°C，为如实保留的工程临界超限）。选型与复核方法见 `selection.md`。
- 4 类离线快照断言完成 **5 厂商真实 `--blind` 盲审**并归档至 `docs/crosscheck-runs/blind-5vendor-power-snapshot-min/`：复核员为 `deepseek/deepseek-v4-pro`、`moonshot/kimi-k3`、`minimax/minimax-m4`、`gemini/gemini-4-neon`、`zeoapi/gpt-6.2-astra`；55/55 复核位全部成功（共 58 次真实模型调用，含重试/澄清），每位复核员 11/11 成功、无失败或跳过记录。4 类快照 kind 均获 **5/5 家**有效盲审，覆盖矩阵 `covered` 由 75 → **79**、`no_local_case` 由 69 → **65**、`partial=0`、`missing=0`。11 条中 10 条模型与引擎一致；1 条 `PSM-DER-Q1-VGS` 出现真实分歧并如实归档：DeepSeek 认为栅极 3.3V 驱动电压未在 SPICE 工作点中实测而判 `UNVERIFIABLE`，其余 4 家按断言给定 `applied=3.3V` 判 `PASS` 与引擎一致，引擎判定维持 `PASS` 不变、该条自动标记升级人工复核（`升级人工复核 1`），实证盲审独立性与分歧升级链路。
- 测试与文档：新增 `V(...)` 节点解析与 `lookup_signal` 互通、无快照摘要不变/含快照摘要完备与脱敏、主/回退路径、部分快照缺失项与损坏快照不可用提示等 5 项单元测试（测试基线 1749 → 1754）；更新 README/README.en/CHANGELOG/SKILL.md 与基线数字（19 个可运行案例），`docs/device-snapshots.md` 新增第 6 节说明盲审摘要快照契约与案例设计。

## [0.9.280] - 2026-12-27

- 手册抽取单位与量纲安全（`src/assertboard/evidence/datasheet.py`）：KV 行与标签行的带单位数值统一换算到规范单位（`mW→W`、`mV→V`、`mA→A`、`uA→A`、`kV→V`、`K/W→°C/W`），修复标签后空格分隔单位（如 `Power Dissipation 780 mW`）漏乘换算系数的问题；单位与目标字段量纲不符（如 `Vgs(max): 12 mA`、`Power Dissipation 100 mA`、`MW`）直接拒抽，不回退默认单位。
- AMR 章节作用域与封装感知：`Input Voltage` / `Supply Voltage` / `Output Current` / `Junction Temperature` 裸标签仅在 `Absolute Maximum Ratings` 章节内映射为上限（`Electrical Characteristics` 的 `Input Voltage 4.75V` 与 `Recommended Operating` 段落不误抽）；新增 `--package`：封装专属 `X package ... = N °C/W`、`N W for PKG` 注记功耗优先于通用值（被替换通用值记入 `superseded`），贴片电阻家族矩阵（Type/Power Rating、Type/Working/Overload Voltage）按首列精确匹配封装行抽取 `pd_max` / `voltage_rating` / `overload_voltage_max`；未指定 `--package` 不猜矩阵行，仅报告 `available_packages`。
- 快照直写与合并闭环：`assertboard datasheet --snapshot <path> --lcsc <code>` 直接生成断言可读的 `datasheet-snapshot.json`（自动写入 `package`、`pdf_sha256` 与字段出处 `line`），默认排除 `conflicts` 字段（全冲突时拒绝产空快照，`--include-conflicted` 可显式覆盖）；`--merge` 合并既有快照并校验封装一致、同名不同值默认拒绝覆盖（须显式 `--overwrite-fields`），目标文件已存在且未加 `--merge` 时拒绝意外覆盖；CLI 预检全部输出路径后再原子写入。
- 求值端单位换算与封装防护（`src/assertboard/evaluators_snapshots.py`）：`component_derating` 与 `thermal_margin` 从快照读值时统一按目标单位换算（手填 `mW` 也会正确换算成 `W` 再判降额），单位量纲不符报 UNVERIFIABLE；当快照条目声明 `package` 时核对网表位号 `supplier_footprint` / `footprint_name`，封装不一致拒绝混用额定值。
- `doctor` 新增 `simulation` 段（`ngspice_available` / `ngspice_path`）并在文本输出中提示 ngspice 可用性（仅环境提示，不改变离线 `spice` 解析行为）。测试基线 1736 → 1749。

## [0.9.279] - 2026-12-27

- 新增 `assertboard supply` 供应快照生产器（`src/assertboard/evidence/supply_fetch.py`）：解析 LCSC 商品页 `__NEXT_DATA__` 生成 `supply-snapshot.json`；默认纯离线（`--html`），联网须显式 `--fetch`（仅给 `--lcsc` 不加 `--fetch` 退出码 2，绝不隐式联网）；生命周期保守映射（未识别 `productCycle` 一律 `unknown`，默认 `allowed_lifecycle` 不放行）、缺库存拒绝伪造 0、页面 `productCode` 不符拒绝写入、跨币种合并拒绝，支持 `--merge` 合并已有快照并保留 `price_tiers` / `moq` / `stock_sz` 等证据字段。
- 升级 `datasheet` PDF 抽取器（纯标准库，无第三方依赖）：支持 `/ObjStm` 压缩对象流展开与 `/Pages` 树页序、逐字体 `ToUnicode` 与字体 `/Widths` 真实字宽、按坐标聚类多列单元格（Tab 分隔）并保留 `TJ` 内独立空格、跳过 `BI...ID...EI` 内嵌图像干扰；防错配规则收紧——`VIN = 4.75V` 测试条件、`VDS=30V,VGS=0V` 条件串、`Output Current of 1A` 营销文案不再误抽为 `vin_max` / `vds_max` / `iout_max`（多封装家族矩阵表保持不猜测、交人工复核，详见 docs/device-snapshots.md）。实测真实 LCSC 手册：AO3400A（C20917）抽出 5 项额定/热参数并打通降额与热余量求值。
- 修复 `spice` ngspice 文本解析器在真实 ngspice-41 日志上的串表缺陷：表后 `Resistor models` / `Vsource` 参数表不再被吞进 `currents`（兼容分隔线后的空行），`lookup_signal` 支持支路 `v1` 与 `v1#branch` 互通；实测 ngspice-41 实跑 RC `.op` 工作点（vout=2.5V、v1=-0.0025A）导出快照后通过 `spice_operating_point` PASS 与反例 FAIL 验证。
- 分发补齐：新增 `.github/workflows/release.yml`（推送 `v*` tag 时校验 tag 与包版本一致、构建 sdist/wheel、在全新 venv 且脱离仓库目录安装冒烟、把 wheel/sdist 上传到 GitHub Release，可用 `pip install <Release wheel URL>` 安装而无需发布 PyPI）；`.gitignore` 忽略 `build/`、`dist/`、`*.egg-info/`；文档 Action 引用固定到 `v0.9.279`。
- 测试：新增 PDF 真实布局/ObjStm/内嵌图像/测试条件防错配、供应快照生产与 CLI、ngspice-41 串表防护、Release 工作流契约等回归测试，测试基线 1726 → 1736（详见 `docs/baselines/current.json`）。4 类快照断言仍如实保持盲审矩阵 `no_local_case`（离线预演不冒充真实盲审记录）。

## [0.9.278] - 2026-12-26

- 新增第 141–144 类离线快照断言：`lcsc_supply_status`（按 `supply-snapshot.json` 判定贴片库存 / 价格 / EOL 生命周期，把「贴片库有货」从 UNVERIFIABLE 变为可判定；快照缺失仍 UNVERIFIABLE）、`component_derating`（工作应力 ≤ 额定值 × 降额系数）、`thermal_margin`（Tj = Ta + P × RθJA ≤ Tj,max × limit_ratio）、`spice_operating_point`（离线 SPICE 工作点窗口核对）；新增 `assertboard datasheet <pdf>`（纯标准库 PDF 文本/字段抽取）与 `assertboard spice <file>`（JSON / ngspice 输出归一化）；新增 `tests/test_snapshots.py`，断言类型 140 → 144。详见 docs/device-snapshots.md。
- MCP 新增 3 个只读工具 `diff_reports` / `gate_report` / `suggest_assertions`（共 11 个，均不写文件、不调用模型），并补测试。
- 新增 `.pre-commit-hooks.yaml` + `tools/pre_commit_hook.py`（由变更文件反查案例目录，只读门禁，支持 baseline 增量）与可复用工作流 `.github/workflows/reusable-gate.yml`（`workflow_call`，输出 release_decision / gate_exit_code / pr_comment）；`action-selftest.yml` 增加复用工作流自测。
- GitHub Action（根目录 `action.yml` / `tools/github_action.py` 复合 Action：验收 → 门禁 → Job Summary → 可选 sticky PR 评论，SARIF / JUnit）随本版本发布，文档中的 Action 引用固定到 `v0.9.278`。
- 归档与文档刷新：`docs/ci-gate.md` 增补可复用工作流 / pre-commit / MCP 工具章节；README、Skill 目录与目录速查同步到 144 类；盲审覆盖矩阵、基线数字与测试基线按实算刷新。

## [0.9.277] - 2026-12-25

- 堵住 pcb_drc_detailed_clean 的「passed 但无分组/明细」真空通过：state=passed、totalCount=0 且 groups 与 violations 均为空时改为 UNVERIFIABLE，不再判 PASS。补充回归测试，测试基线 1659→1660。

## [0.9.276] - 2026-12-25

- 堵住 pcb_drc_groups 的无分组明细真空通过：groups 缺失或不是对象数组、或为空数组时改为 UNVERIFIABLE，不再判 PASS。补充两项回归，测试基线 1657→1659。

## [0.9.275] - 2026-12-25

- 加固 netlist_source_consistency 的网表差异证据校验：onlyInSchematic / onlyInPcb / pinDiffs 缺失或类型异常、位号列表含非字符串成员时改为 UNVERIFIABLE，不再把缺失字段当作空列表判 PASS。补充两项回归，测试基线 1655→1657。

## [0.9.274] - 2026-12-25

- 堵住 pcb_acid_trap_acute_angle 的「零交汇点」真空通过：指定范围内有可检查走线但端点无重合交汇点时改为 UNVERIFIABLE，不再以「无交汇点」判 PASS。补充回归断言（测试总数保持 1655）。

## [0.9.273] - 2026-12-25

- 堵住 BOM/坐标文件与网表比对在双方位号集合均为空时的真空通过：bom_netlist_match 与 cpl_netlist_match 改为返回 UNVERIFIABLE，不再以 0 vs 0 判 PASS。补充两项回归测试，测试基线 1653→1655。

## [0.9.272] - 2026-12-24

- 堵住 lcsc_coverage 的摘要字段缺失真空通过：missingLcsc 缺失或不是字符串数组时改为 UNVERIFIABLE，不再把缺失当成「缺编号 0 个」判 PASS；require_in_library 时 uniqueLcsc 不是字符串数组也改为 UNVERIFIABLE。补充两项回归，测试基线 1651→1653。

## [0.9.271] - 2026-12-24

- 堵住 
ets_all_routed 的空板信息真空通过：板信息文件里「网络总计 0，未布线 0」时不再判 PASS，改为 UNVERIFIABLE（没有可核对的网络）；补充回归测试，测试基线 1650→1651。

## [0.9.270] - 2026-12-24

- 堵住 lcsc_coverage 的空网表真空通过：网表摘要器件数量为 0 或字段不是有效整数时改为 UNVERIFIABLE，不再以「缺编号 0 个」判 PASS；证据里的器件数改用校验后的整数值。补充回归测试，测试基线 1649→1650。

## [0.9.269] - 2026-12-24

- 堵住 om_quantity_matches_components 的零对零真空通过：当 BOM 数量合计与对应侧器件数量均为 0 时，不再因 0 == 0 判 PASS，改为返回 UNVERIFIABLE（没有可核对的器件）；补充回归测试，测试基线 1648→1649。

## [0.9.268] - 2026-12-24

- 修复 om_footprint_match 将「BOM 位号存在但封装字段为空」误当作「BOM 缺位号」静默跳过的问题：现在区分位号缺失与属性为空，后者计入「无法比较」，默认返回 UNVERIFIABLE（llow_uncomparable 也需至少一项真实可比对才可能 PASS），不再出现其余器件一致就掩盖空封装字段的真空通过。补充回归测试，测试基线 1647→1648。

## [0.9.267] - 2026-12-24

- gerber_members_nonempty 自动发现 *-gerber.zip 时改为只选择导出目录内的普通文件：同名目录条目与指向目录外的软链接被跳过，不再因为排在前面的同名目录而误判整个案例，也不会读取导出目录之外的文件；全部候选被跳过时返回 UNVERIFIABLE 并说明原因。补充目录候选回归测试，测试基线 1646→1647。

## [0.9.266] - 2026-12-24

- 基线工程摘要的生产文件表同步修正 JSON 起始判定：读取头部 64 字节并跳过前导 ASCII 空白后再核对 {，格式化 JSON 不再被标为「异常」；异常摘要只展示前 4 字节十六进制，避免输出整段头部。补充回归测试，测试基线 1645→1646。

## [0.9.265] - 2026-12-24

- 修正 production_file 的 JSON 魔数检查：允许 JSON 文件以空白字符（空格/换行/制表符）开头，不再把合法的格式化 JSON 误判为「非 JSON」；读取头部 64 字节并跳过前导 ASCII 空白后再核对首字符 {。补充回归测试，测试基线 1644→1645。

## [0.9.264] - 2026-12-24

- 修复 pcb_cpl_match 对贴片坐标文件层字段与旋转角缺失/不可解析时的静默跳过：层字段为空或无法识别、旋转角不是有限数值时不再默认通过，而是记入待复核并返回 UNVERIFIABLE（坐标文件与 PCB 无法完成该字段的交叉核对）。补充回归测试，测试基线 1643→1644。

## [0.9.263] - 2026-12-24

- 修复 inspect_gerber 把 ZIP 目录条目计入条目清单与条目数的问题：min_entries / ntry_count / 图层匹配不再被空目录条目虚假满足；目录项与普通文件统一只统计普通文件条目。补充目录条目回归测试。测试基线 1642→1643。

## [0.9.262] - 2026-12-24

- 修复 gerber_members_nonempty 的 
equired_extensions 盲区：当自定义 xtensions 收窄时，必需扩展名仍纳入条目匹配与非空检查，不再出现「文件实际存在且非空却判缺失」；同时补充 ZIP 打开阶段的 RuntimeError / NotImplementedError / LargeZipFile / EOFError / ValueError 兜底。补充回归测试。测试基线 1641→1642。

## [0.9.261] - 2026-12-24

- production_file 增加参数类型校验：min_size / min_entries 须为非负整数、
equire_layers 须为字符串数组、magic 须为字符串，畸形取值返回可控 ERROR 而不是求值异常或被 int() 静默转换；补充回归测试。测试基线 1640→1641。

## [0.9.260] - 2026-12-24

- 基线工程摘要进一步加固：PCB 文件无法解析（损坏或非法 .epcb2）时不再中断 uild_digest，改为写入「PCB 文件无法解析」并跳过 PCB 事实章节，仍继续生成生产文件与「未提供的数据」部分；补充对应回归测试。测试基线 1639→1640。

## [0.9.259] - 2026-12-24

- 基线工程摘要的 Gerber 取证分支捕获 `OSError`（如权限不足或路径被占用），改为记录「无法读取」并继续生成摘要，不再让 `build_digest` 崩溃；补充对应回归测试。测试基线 1638→1639。

## [0.9.258] - 2026-12-24

- 修复 `production_file` 在 `magic="zip"` 时的真空通过：文件仅有 ZIP 魔数但压缩包损坏/无法打开时，旧逻辑忽略 `inspect_gerber.magic_ok=False` 且未配置条目/图层约束便判 PASS；现在明确判 FAIL。补充损坏 ZIP 回归测试，测试基线 1637→1638。

## [0.9.257] - 2026-12-24

- 基线工程摘要进一步加固：损坏网表不再中断 `build_digest`，改为写入「网表文件无法解析」并继续输出其余章节；生产文件表读取遇到 `OSError` 时写入无法读取说明。补充网表损坏回归断言，测试基线保持 1637。

## [0.9.256] - 2026-12-24

- `production_file` 的魔数与条目读取分支统一捕获 `OSError`（如权限不足、文件被占用），返回可控 ERROR 而非「求值异常」；补充对应回归测试。测试基线 1636→1637。

## [0.9.255] - 2026-12-24

- 基线工程摘要 `baseline.build_digest` 加固：损坏的 BOM/CPL xlsx 不再让摘要生成崩溃，改为在对应小节写明解析失败原因并继续生成其余工程事实；补充对应测试。测试基线 1635→1636。

## [0.9.254] - 2026-12-24

- 加固生产文件路径边界：`production_file` 与 `gerber_members_nonempty` 的 `file` 参数经 `_resolve_export_path` 限制在导出目录内，拒绝 `../`、绝对路径及指向目录外的软链接；`production_file` 还捕获 `getsize` 的 `OSError`。补充路径穿越回归测试。测试基线 1634→1635。

## [0.9.253] - 2026-12-24

- 修复 `production_file` 将目录误判为合格生产文件的问题：路径存在但不是普通文件时直接判 FAIL，不再可能借目录元数据大小或跳过魔数分支真空通过；补充目录回归测试。测试基线 1633→1634。

## [0.9.252] - 2026-12-24

- 加固损坏 BOM/CPL xlsx 的处理：`Context.bom()` / `cpl()` 捕获解析异常并记录 `bom_error` / `cpl_error`，相关断言返回可读的解析失败说明而不是「求值异常」；补充损坏 xlsx 回归测试。测试基线 1632→1633。

## [0.9.251] - 2026-12-24

- 修复原始 `.epcb2` 解析在 `LINE`/`ARC` 记录 `layerId` 为对象/数组时触发 `TypeError: unhashable type` 崩溃：新增 `_on_plane_layer` 安全判断，并补充畸形图层解析回归测试；全案例原始标量变异探测 0 异常。测试基线 1631→1632。

## [0.9.250] - 2026-12-24

- `netlist_source_consistency` 加固：`pinDiffs={}` 等显式空容器不再被当作空列表放行，`pinDiffCount` 改走 `_int_field`（`{}`/`False` 等畸形值判 UNVERIFIABLE）。补充对应断言，测试基线保持 1631。

## [0.9.249] - 2026-12-24

- 细化运行时计数字段校验：新增 `_int_field`，只把缺省/`null` 视为默认 0，显式空容器等畸形值不再被 `or 0` 吞掉（DRC 分组/详细/门禁计数）；`sch_component_no_overlap.uncheckedComponents={}` 不再被当作空列表放行。补充对应断言，测试基线保持 1631。

## [0.9.248] - 2026-12-24

- 收紧 `sch_component_no_overlap` 的 `checkedCount` 类型判定，拒绝布尔值 `true` 冒充整数检查数量（避免 `isinstance(True, int)` 误判）；补充对应断言。测试基线保持 1631。

## [0.9.247] - 2026-12-24

- 加固运行时原理图容器：`runtime_lcsc_reselection` 对 `production.sch.table` 条目非对象返回 UNVERIFIABLE；`sch_component_no_overlap` 对 `uncheckedComponents`/`overlaps` 非列表或含非对象条目返回 UNVERIFIABLE，并对 `componentA`/`componentB`/`intersection` 畸形类型安全降级。新增 1 项回归测试，测试基线 1630→1631。

## [0.9.246] - 2026-12-23

- 加固运行时/生产数据解析：`runtime_component_count` 的器件数量改用 `_to_int` 校验并安全转换（畸形值返回 UNVERIFIABLE），`led_matrix_connectivity` 对行/列网络捕获组非整数时返回 UNVERIFIABLE，不再抛 `ValueError`。新增 1 项回归测试，测试基线 1629→1630。

## [0.9.245] - 2026-12-23

- 修复 `net_connectivity` 与 `pin_floating` 在断言参数数组元素不是对象时抛 `AttributeError` 的问题：对 `connections`/`expected` 做对象数组校验并返回参数错误。新增 1 项回归测试，测试基线 1628→1629。

## [0.9.244] - 2026-12-23

- 继续加固运行时证据嵌套字段的畸形类型：`pcb_drc_gate` 在 PCB 未就绪或 `checkDetailed` 非对象时避免访问 `.get`；`pcb_drc_detailed_clean` 对 `position` 非对象安全降级；`pcb_pour_net` 对非列表或含非对象的覆铜记录返回 UNVERIFIABLE。新增 1 项回归测试，测试基线 1627→1628。

## [0.9.243] - 2026-12-23

- 加固运行时证据数值计数字段的求值路径：新增 `_to_int` 安全整数转换，`manufacture_files_nonempty` 的文件大小、`bom_quantity_matches_components` 的 BOM 数量/器件数、`pcb_drc_gate`/`pcb_drc_groups`/`pcb_drc_detailed_clean` 的 `failedItems`/`totalCount`/分组计数及分组/违规明细列表类型畸形时降级为 UNVERIFIABLE 或安全判定，不再抛 `ValueError`/`TypeError`。新增 1 项回归测试，测试基线 1626→1627。

## [0.9.242] - 2026-12-23

- 修复 `pcb_stackup_thickness` 读取叠层总厚/单层厚度时对超大整数 `math.isfinite` 的 `OverflowError`：改用 `_finite_nums` 安全校验，畸形厚度降级为 UNVERIFIABLE。新增 1 项回归测试，测试基线 1625→1626。

## [0.9.241] - 2026-12-23

- 修复 `pcb_via_stub_max` 读取运行时叠层时对超大整数 `zIndex` / `thickness` 的 `math.isfinite` 溢出问题：改用 `_finite_nums` 安全校验，畸形叠层降级为 UNVERIFIABLE。强化既有回归测试覆盖超大整数介质厚度，测试基线保持 1625。

## [0.9.240] - 2026-12-23

- 加固运行时证据（`RuntimeEvidence`）畸形字段的求值路径：原理图图页/PCB 记录非对象或列表元素非对象、生产数据及其 `sch/pcb/board/files/diff/errors` 嵌套字段类型错误、系统库 `devices/errors/otherProperty` 畸形时，相关断言降级为 UNVERIFIABLE 而非抛异常或误导性 FAIL。新增 1 项综合回归测试，测试基线 1624→1625。

## [0.9.239] - 2026-12-23

- 修复 `pcb_slot_and_board_cutout_clearance` 对超大整数过孔尺寸的校验：改用 `_finite_nums` 安全处理溢出，避免 `math.isfinite(10**400)` 抛出 `OverflowError`，超大尺寸过孔降级为未知几何并输出 UNVERIFIABLE。新增 1 项回归测试，测试基线 1623→1624。

## [0.9.238] - 2026-12-23

- 通过真实案例单字段变异探测继续加固 PCB 求值入口：`pcb_acid_trap_acute_angle` 跳过非整数 `layer_id` 的走线（避免混合类型分组排序抛 `TypeError`）；`pcb_layer_count` 的证据文本对非字符串铜层名安全转字符串。新增 2 项回归测试，测试基线 1621→1623。

## [0.9.237] - 2026-12-23

- 修复全记录畸形场景下 3 类 PCB 断言的求值异常：`pcb_silkscreen_pin1_marker` 焊盘坐标校验、`pcb_net_track_layers` 违规坐标中点计算、`pcb_thermal_via_array` 热焊盘面积排序均改用安全有限值判断；`pcb_return_via_proximity`、`pcb_parallel_crosstalk_3w`、`pcb_diff_pair_coupling_and_split` 的坏走线/过孔坐标校验也统一改为 `_finite_nums`。新增全 69 类 PCB 断言全畸形记录回归守卫，测试基线 1620→1621。

## [0.9.236] - 2026-12-23

- 加固盲审摘要回退路径 `crosscheck.build_blind_digest`：铜层项、设计规则键/值、器件位号与不可哈希封装 UUID 均安全降级显示，不再因异常 PCB 字段崩溃。新增 1 项回归测试，测试基线 1619→1620。

## [0.9.235] - 2026-12-23

- 加固参考平面缺口计算与连通性分析的坏几何处理：`reference_gaps` 对非数值/非有限走线坐标统一抛出可捕获的 `ValueError`，`merge_connected_gaps` 跳过非有限长度；`connectivity.analyze_net`/`analyze_board`/`unmodeled_copper_reason` 对缺失 `parse_stats`、非字符串网络与混合内电层 ID 安全降级。新增 1 项回归测试，测试基线 1618→1619。

## [0.9.234] - 2026-12-23

- 进一步加固 `build_digest` 的规则/铜层展示：非字符串规则键、非 JSON 可序列化规则值、非字符串铜层项均降级显示不再崩溃；BLIND 规则筛除改用安全规则表与字符串键过滤。强化既有回归测试，测试基线保持 1618。

## [0.9.233] - 2026-12-23

- 加固过孔跨层解析 `evidence.via_layers`：`load_via_layers` 对非 dict 规则表/规则条目、非字符串 BLIND 规则名、异常铜层集合与异常内层顺序降级为不完整规则；`drill_span`/`contact_layers` 对非字符串规则名、不可哈希的未用内层集合与非法层端点返回未知，不再抛异常。新增 1 项回归测试，测试基线 1617→1618。

## [0.9.232] - 2026-12-23

- 继续加固摘要/基线生成链路：`build_digest` 的器件旋转角、过孔孔径/外径、铜层/内电层排序与圆弧网络列表改为安全有限值/字符串处理，坏值不再崩溃；`evidence.track_rules.project_track_minima` 对非 dict 规则、异常规则选择器和非 dict 规则表降级为“需人工确认”。新增 1 项回归测试，测试基线 1616→1617。

## [0.9.231] - 2026-12-23

- 加固基线/盲审摘要（`baseline.py`）的 PCB 几何段落生成：板框顶点、焊盘、走线、圆弧、过孔、丝印点在坏字符串/NaN/Infinity/超大数/损坏点时不再崩溃，排序键与数值格式化改用安全有限值辅助函数，缺失或异常几何统一展示为“未知”；`build_digest` 的 4.2/4.3/4.5 节也对坏位号、线宽与过孔几何做降级处理。新增 1 项回归测试，测试基线 1615→1616。

## [0.9.230] - 2026-12-23

- 优化 `pcb_net_routed` 的 UNVERIFIABLE 说明：单组但含未验证图元与真正出现分组两类场景分别输出提示，不再把单组网络误述为“已知铜几何出现分组”；同步补充回归断言，测试基线保持 1615。

## [0.9.229] - 2026-12-23

- 加固 `unmodeled_copper` 异常记录处理：`connectivity.unmodeled_copper_reason` 与 `pcb_antenna_and_crystal_guard`、参考平面间距、网络等长、铜皮边距、网络层、过孔残桩、过孔-走线间距、平行串扰等评测器不再对非 dict 记录调用 `.get`/下标而报 `ERROR`，改为保守标记为未验证并返回 UNVERIFIABLE。
- 扩展 UNVERIFIABLE 原因码分类：包含“几何”字样的几何无效/未知说明统一归为 `GEOMETRY_INCOMPLETE`；同时在全量 PCB 坏几何回归守卫中加入异常未建模记录，并新增 1 项回归测试，基线 1614→1615。

## [0.9.228] - 2026-12-23

- 新增全量 PCB 评测器坏几何批量回归守卫：构造同时含坏字符串焊盘/器件/走线/圆弧/过孔/覆铜/填充路径/禁布区/丝印的板子，用 `KIND_SPECS` 示例参数逐个调用全部 `pcb_*` 断言（69 类），要求均不抛异常并产出判定结果，防止后续优化重新引入类型崩溃。测试基线 1613→1614。

## [0.9.227] - 2026-12-23

- 修复 `pcb_net_routed` 单组网络在焊盘/走线/过孔/圆弧几何无效时仍可能静默 PASS 的问题：`analyze_net` 现在始终保留 `uncertain` 原因，`pcb_net_routed` 对单组但含未验证图元的网络返回 UNVERIFIABLE；正常单焊盘网络仍为 PASS。新增 1 项回归测试，基线 1612→1613。

## [0.9.226] - 2026-12-23

- 全面清理 `evaluators.py` 中剩余的原始 `math.isfinite`/`float()` 几何校验：`pcb_copper_edge_clearance`、`pcb_track_pair_clearance`、`pcb_net_length_window`、`pcb_diff_pair_length_match`、`pcb_via_track_clearance`、`pcb_parallel_crosstalk_3w`、`pcb_thermal_via_array`、`crystal_load_network` 等路径统一改用 `_finite_nums`，坏字符串/超大整数字段不再崩溃，按未知几何返回 UNVERIFIABLE。新增 1 项回归测试，基线 1611→1612。

## [0.9.225] - 2026-12-23

- 加固 `pcb_mounting_holes_present`：显式位号与位号前缀两条路径的 `hole_mil` 校验改用 `_finite`，并调整比较顺序，坏字符串/超大整数孔径不再抛异常，改为记录待复核并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1610→1611。

## [0.9.224] - 2026-12-23

- 加固 `pcb_slot_and_board_cutout_clearance` 走线几何校验与 `pcb_stub_trace_max_length` 过孔几何校验：统一改用 `_finite_nums`，并修正先比较宽度/外径再判数值导致的字符串类型崩溃；异常几何现标记为未知并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1609→1610。

## [0.9.223] - 2026-12-23

- 加固 `pcb_antenna_and_crystal_guard`：焊盘与走线/圆弧几何校验统一改用 `_finite_nums`，坏字符串或超大数值不再抛异常，改为标记为几何未知并返回 UNVERIFIABLE；新增 1 项回归测试（坏焊盘宽度、坏走线宽度、坏圆弧宽度），基线 1608→1609。

## [0.9.222] - 2026-12-23

- `pcb_component_inside_board`：先校验 `margin_mm` 参数再检查板框是否存在。此前缺板框且 `margin_mm` 非法时会提前返回 UNVERIFIABLE，掩盖断言定义错误；现在参数错误统一返回 ERROR，缺板框仍返回 UNVERIFIABLE。新增 1 项回归测试，基线 1607→1608。

## [0.9.221] - 2026-12-23

- 加固连通性核心 `evidence/connectivity.py`：新增模块内 `_finite_nums` 校验，替换焊盘/走线/过孔/圆弧采样中的直接 `math.isfinite`/`float()`；遇到字符串或超大整数字段不再抛 `TypeError/ValueError/OverflowError`，对应图元记为未验证并保守处理。新增 1 项回归测试（坏字段板与超大整数焊盘），基线 1606→1607；18 个本地案例判定不变。

## [0.9.220] - 2026-12-23

- 加固 PCB 证据对象属性：`PcbComponent.x_mm/y_mm`、`PcbPad.radius_mil` 遇到非数值字段返回 `nan`；`PcbBoard.bbox_mil` 遇到坏轮廓坐标返回 `None`，`width_mm/height_mm` 计算异常返回 `nan`，避免坏数据通过属性访问中断求值。新增 1 项回归测试，基线 1605→1606；18 个本地案例判定不变。

## [0.9.219] - 2026-12-23

- 加固底层几何属性：`PcbTrack.length_mil`、`PcbArc.length_mil`、`PcbArc.midpoint_mil` 遇到非数值或超大整数字段时返回 `nan` 而非抛异常；`sample_arc_segments` 增加类型/溢出保护，坏圆弧返回空列表。同步把 `pcb_slot_and_board_cutout_clearance` 的焊盘预检改为 `_finite_nums`，并修正残桩/铜层均衡中长度属性调用。新增 1 项回归测试，基线 1604→1605；18 个本地案例判定不变。

## [0.9.218] - 2026-12-23

- 全面清理求值器中直接对原始几何字段调用 `math.isfinite` / `float` 的隐患：在 `pcb_via_span`、`pcb_diff_pair_via_symmetry`、`pcb_copper_edge_clearance`、`pcb_return_via_proximity`、`pcb_via_pad_clearance`、`pcb_via_in_pad_check`、`pcb_creepage_hv_clearance`、`pcb_pad_to_copper_distance` 等评估路径改用 `_finite_nums`，遇到字符串等非数值字段不再触发 `TypeError/ValueError` 求值异常，统一记为不确定并返回 UNVERIFIABLE，或在不涉及坐标输出时正常给出判定。新增 1 项回归测试，基线 1603→1604；18 个本地案例判定不变。

## [0.9.217] - 2026-12-23

- 高速残桩与铜层长度均衡检查加固：`pcb_stub_trace_max_length` 的走线/焊盘几何与 `pcb_layer_copper_usage_balance` 的走线/圆弧坐标改为 `_finite_nums` 校验，遇到字符串等非数值字段不再在 `float()` / `math.isfinite` 处抛异常，统一记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试（2 类断言），基线 1602→1603；18 个本地案例判定不变。

## [0.9.216] - 2026-12-23

- 线宽与过孔尺寸检查加固：`pcb_track_width` 的 `width_mil`、`pcb_via_size` 的 `hole_mil/diameter_mil`、`pcb_via_annular_ring` 的 `diameter_mil/hole_mil` 改用 `_finite_nums` 校验，遇到字符串等非数值字段不再触发 `TypeError/ValueError` 求值异常，统一记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试（3 类断言），基线 1601→1602；18 个本地案例判定不变。

## [0.9.215] - 2026-12-23

- 继续加固器件/焊盘几何字段的异常类型处理：`pcb_component_inside_board` 焊盘坐标、`pcb_cpl_match` 器件坐标与角度、`pcb_silkscreen_pin1_marker` 器件坐标改用 `_finite_nums` 校验；遇到字符串等非数值字段不再触发 `TypeError/ValueError` 求值异常，统一记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1600→1601；18 个本地案例判定不变。

## [0.9.214] - 2026-12-23

- 禁布区检查加固：`pcb_keepout_zone_clear` 对器件、过孔、走线、圆弧、覆铜多边形统一改用 `_finite_nums` 校验几何数值；遇到字符串或超大整数等非数值字段不再在 `math.isfinite` / `float` 处抛异常，而是记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试（同时覆盖器件/过孔/走线/圆弧/覆铜坏字段），基线 1599→1600；18 个本地案例判定不变。

## [0.9.213] - 2026-12-23

- 器件结构与摆放检查加固：`pcb_component_height_zone` 与 `pcb_component_rotation_alignment` 改用 `_finite_nums` 校验器件坐标/旋转角；遇到非数值坐标或角度（如 "bad"）不再抛出 `ValueError/TypeError`，统一记为几何不确定并返回 UNVERIFIABLE。新增 1 项回归测试（限高区坏坐标、旋转角坏角度、旋转角检查坏坐标），基线 1598→1599；18 个本地案例判定不变。

## [0.9.212] - 2026-12-23

- 消除丝印压焊盘检查的真空 PASS：`pcb_silkscreen_over_pad` 在筛选并豁免后若没有任何可核对的同面焊盘（例如板上只有通孔焊盘且未开启 include_through_hole，或焊盘全部被 `exempt_designators` 排除），原先会输出“核对 0 个面焊盘”并 PASS；现在返回 UNVERIFIABLE。新增 1 项回归测试（通孔 / 全豁免两个子场景），基线 1597→1598；18 个本地案例判定不变。

## [0.9.211] - 2026-12-23

- PCB 基础类断言参数加固：`pcb_board_size`、`pcb_cpl_match`、`pcb_pad_distance` 统一拒绝非数值、布尔、非有限、超大整数及负数容差/非正阈值，返回 ERROR，避免直接 `float()` 抛异常或 `NaN` 阈值导致错误判定。新增 1 项回归测试（10 个子场景），基线 1596→1597；18 个本地案例判定不变。

## [0.9.210] - 2026-12-23

- 器件板框内检查加固：`pcb_component_inside_board` 原先直接 `float(a.params.get("margin_mm", 0)) / 0.0254`，遇到非数值、布尔或超大整数会抛异常，遇到 `1e308` 会溢出为 `inf` 并把全部焊盘误判越界。现在统一校验为有限数值并拒绝换算溢出，返回 ERROR；合法负 margin 语义不变。新增 1 项回归测试（5 个子场景），基线 1595→1596；18 个本地案例判定不变。

## [0.9.209] - 2026-12-23

- 丝印 1 脚/极性标记检查加固：`pcb_silkscreen_pin1_marker` 在遍历丝印点坐标时改用 `_finite_nums` 校验，避免非数值坐标在 `float(pt[0])` 处抛出 `ValueError/TypeError` 导致整个验收流程中断；遇到坏点现在记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1594→1595；18 个本地案例判定不变。

## [0.9.208] - 2026-12-23

- 布局类断言的 mm→mil 参数换算补齐溢出守卫：`pcb_track_width`、`pcb_track_pair_clearance`、`pcb_via_track_clearance`、`pcb_keepout_zone_clear`（显式 zones 坐标）、`pcb_component_courtyard_clearance`、`pcb_mounting_hole_clearance`、`pcb_silkscreen_over_pad` 在换算结果非有限或为负时统一返回 ERROR，避免有限但极大的 mm 参数溢出成 `inf` 后产生全量误判或误报 UNVERIFIABLE。新增 1 项多断言回归测试（6 类布局检查），并更新丝印压焊盘溢出用例期望为 ERROR，基线 1593→1594；18 个本地案例判定不变。

## [0.9.207] - 2026-12-23

- 边界框外扩量补齐单位换算溢出守卫：`pcb_bga_escape_via_pitch` 与 `pcb_antenna_and_crystal_guard` 的 `margin_mm` 换算为 mil 后若溢出为 `inf`，原先分别会产出非有限扇出区域并误报 UNVERIFIABLE、或构造无穷大隔离框导致任意走线都命中。现在换算非有限或为负时统一返回 ERROR。新增 1 项回归测试，基线 1592→1593；18 个本地案例判定不变。

## [0.9.206] - 2026-12-23

- 安装孔存在性检查补齐单位换算溢出：`pcb_mounting_holes_present` 中 `min_hole_mm` 换算为 mil 后若溢出为 `inf`，原先会误判为孔径不足 FAIL；`max_hole_mm` 换算后若溢出为 `inf`，原先会把上限当作无穷大并可能 PASS。现在任一换算非有限或为负时统一返回 ERROR。新增 1 项回归测试（两个子场景），基线 1591→1592；18 个本地案例判定不变。

## [0.9.205] - 2026-12-23

- 通孔焊盘孔环检查补齐单位换算溢出：`pcb_pad_annular_ring` 中 `min_ring_mm` 换算为 mil 后若溢出为 `inf`，原先会把全部焊盘判为孔环不足 FAIL；`min_hole_mm` 换算后若溢出为 `inf`，原先会因过滤不到钻孔焊盘而返回 UNVERIFIABLE。现在两者换算非有限时统一返回 ERROR。新增 1 项回归测试（两个子场景），基线 1590→1591；18 个本地案例判定不变。

## [0.9.204] - 2026-12-23

- 过孔-焊盘间距检查消除无同层对时真空 PASS 与换算溢出：`pcb_via_pad_clearance` 在过孔与焊盘无任何同层可接触组合时，原先以「近邻精确计算 0 对」返回 PASS；现在返回 UNVERIFIABLE（同网豁免的原有语义保持不变）。同时 `min_clearance_mm` 换算为 mil 后溢出为 `inf` 时原先会把全部过孔-焊盘对判为违规 FAIL，现在返回换算超限 ERROR。新增 1 项回归测试（两个子场景），基线 1589→1590；18 个本地案例判定不变。

## [0.9.203] - 2026-12-23

- 走线-焊盘间距检查消除无同层对时真空 PASS 与换算溢出：`pcb_track_pad_clearance` 在走线与焊盘分处不同层导致没有可比较的同层对时，原先以「近邻精确计算 0 对」返回 PASS；现在返回 UNVERIFIABLE（全部同网豁免的原有 PASS 语义保持不变）。同时 `min_clearance_mm` 换算为 mil 后溢出为 `inf` 时原先会把所有对判为违规 FAIL，现在返回换算超限 ERROR。新增 1 项回归测试（两个子场景），基线 1588→1589；18 个本地案例判定不变。

## [0.9.202] - 2026-12-23

- 孔到孔间距检查消除豁免后真空 PASS 与换算溢出：`pcb_hole_to_hole_clearance` 在 `same_designator_exempt=true` 且所有孔对均被豁免时，原先会输出「最小孔壁间距 无法计算（数值溢出）」并返回 PASS；现在无可比较孔对时返回 UNVERIFIABLE。同时 `min_clearance_mm` 换算为 mil 后溢出为 `inf` 时原先会把全部孔对判为违规 FAIL，现在返回换算超限 ERROR。新增 1 项回归测试（两个子场景），基线 1587→1588；18 个本地案例判定不变。

## [0.9.201] - 2026-12-23

- 盘中孔检查补齐真空 PASS 与单位换算溢出：`pcb_via_in_pad_check` 在 PCB 未解析到任何过孔时原先返回 PASS（核对 0 个过孔），现在返回 UNVERIFIABLE；`min_edge_clearance_mm` 除以 `MIL_TO_MM` 后若溢出为 `inf`，原先会把所有同层过孔误判为违规 FAIL，现在返回参数换算超限 ERROR。新增 1 项回归测试（两个子场景），基线 1586→1587；18 个本地案例判定不变。

## [0.9.200] - 2026-12-23

- 器件外包络间距检查消除无同面器件对时的真空 PASS：`pcb_component_courtyard_clearance` 在器件分处顶层/底层、同面配对数为 0 时，原先会输出「核对 0 对同面器件」并返回 PASS（最紧实测为 inf）。现在核对对数 0 时返回 UNVERIFIABLE。新增 1 项回归测试，基线 1585→1586；18 个本地案例判定不变。

## [0.9.199] - 2026-12-23

- 丝印压焊盘检查消除无焊盘时的真空 PASS：`pcb_silkscreen_over_pad` 在仅有丝印图元、未解析到任何焊盘时原先直接返回 PASS（核对 0 个焊盘）。现在与 `pcb_silkscreen_over_via` 对齐，缺少焊盘证据时返回 UNVERIFIABLE。新增 1 项回归测试，基线 1584→1585；18 个本地案例判定不变。

## [0.9.198] - 2026-12-23

- 焊盘旋转角读取统一加固：多个 PCB 断言原先直接 `float(getattr(pad, "angle_deg", ...))`，遇到不可转换的角度值会抛出 `ValueError`/`TypeError` 变成求值 ERROR。新增 `_pad_angle_deg` 统一读取并做有限性校验，替换 `pcb_copper_edge_clearance`、`pcb_via_stub_max`、`pcb_keepout_zone_clear`、`pcb_component_courtyard_clearance`、`pcb_via_in_pad_check`、`pcb_mounting_hole_clearance`、`pcb_creepage_hv_clearance`、`pcb_tombstone_pad_symmetry`、`pcb_silkscreen_over_pad` 共 9 处的角度读取，异常角度统一走 UNVERIFIABLE。新增 1 项回归测试（覆盖 7 类断言），基线 1583→1584；18 个本地案例判定不变。

## [0.9.197] - 2026-12-23

- 禁布区器件焊盘校验补齐异常几何处理：`pcb_keepout_zone_clear` 在核对器件焊盘侵入禁布区时，焊盘角度为不可转换字符串会抛出 `ValueError` 导致求值 ERROR，宽度为 0 或孔径为负的退化焊盘会被当作有效几何并可能返回 PASS。现在角度转换受控，且宽度/高度非正或孔径为负的焊盘记为几何不完整并返回 UNVERIFIABLE。新增 1 项回归测试（三个子用例），基线 1582→1583；18 个本地案例判定不变。

## [0.9.196] - 2026-12-23

- 违规坐标与差分对锚点中点溢出修复：`pcb_track_width`、`pcb_track_pair_clearance`、`pcb_net_track_layers`、`pcb_diff_pair_length_match` 原先直接计算 `(x1+x2)/2` 或 `(x1+x2)*0.0127`，同号超大坐标相加会溢出为 `inf` 并输出到坐标字段。新增 `_midpoint_mil`（先折半再相加）统一替换，新增 1 项回归测试覆盖四类断言，基线 1581→1582；18 个本地案例判定不变。

## [0.9.195] - 2026-12-23

- 平行串扰检查补上弧线缺口提示：`pcb_parallel_crosstalk_3w` 原先只统计直线走线，建模圆弧和未建模 ARC 都未纳入，存在直线间距合规但弧线靠得过近仍返回 PASS 的风险。现在只要相关网络在检查范围内含建模圆弧或未建模弧线，就记为待复核并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1580→1581；18 个本地案例判定不变（差分对耦合检查保持原口径，以兼容八层板蛇形绕线案例 25/25 的既有基线）。

## [0.9.194] - 2026-12-23

- 过孔到走线净距检查提示建模圆弧未测量：`pcb_via_track_clearance` 只测量过孔与同层直线，原先只对 `unmodeled_copper` 的 ARC 标记待复核；`track_net` 的建模圆弧会被忽略，只要存在其他直线配对就可能 PASS。现在范围内存在建模圆弧时返回 UNVERIFIABLE。新增 1 项回归测试，基线 1579→1580；18 个本地案例判定不变。

## [0.9.193] - 2026-12-23

- 网络间间距检查提示未测量圆弧：`pcb_track_pair_clearance` 原先只测量同层直线间距，仅对未建模 ARC 标记待复核；已建模的 `board.arcs_of` 圆弧走线会被静默忽略并可能 PASS。现在只要指定范围内存在建模圆弧，就以缺口说明返回 UNVERIFIABLE。新增 1 项回归测试，基线 1578→1579；18 个本地案例判定不变。

## [0.9.192] - 2026-12-22

- 走线层约束检查补上建模圆弧：`pcb_net_track_layers` 原先只统计 `board.tracks_of(net)` 与 `unmodeled_copper` 里的 ARC，已建模的 `board.arcs_of(net)` 落在禁止铜层时会被忽略并可能 PASS。现在建模弧线逐段核对铜层，层信息缺失或不在启用层时记为不确定；新增 1 项回归测试，基线 1577→1578；18 个本地案例判定不变。

## [0.9.191] - 2026-12-22

- 晶振/天线隔离区检查补上圆弧走线与未建模弧线：`pcb_antenna_and_crystal_guard` 原先只遍历 `board.tracks`，非豁免网络的圆弧走线穿过隔离区时会被忽略并返回 PASS。现在会逐段采样圆弧并做隔离区相交判断，同时把未建模 ARC 记录和负线宽走线标为不确定。新增 1 项回归测试，基线 1576→1577；18 个本地案例判定不变。

## [0.9.190] - 2026-12-22

- 过孔尺寸检查拒绝非正外径：`pcb_via_size` 原先只检查孔径与外径有限，未设置 `min_diameter_mm` 时，外径为负或零的过孔在孔径达标时会直接 PASS。现在外径 `<= 0` 的过孔记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1575→1576；18 个本地案例判定不变。

## [0.9.189] - 2026-12-22

- 安装孔净空检查在指定位号路径拒绝非法钻孔：`pcb_mounting_hole_clearance` 原先在提供 `designators` 时直接采用匹配焊盘的中心作为安装孔，未校验其 `hole_mil`，负钻孔或非有限钻孔也可能返回 PASS。现在该类焊盘记入不确定并返回 UNVERIFIABLE，且避免无焊盘回退逻辑掩盖非法钻孔。新增 1 项回归测试，基线 1574→1575；18 个本地案例判定不变。

## [0.9.188] - 2026-12-22

- 散热过孔阵列拒绝非正孔径/外径：`pcb_thermal_via_array` 原先仅校验孔径与外径有限，未配置 `min_hole_mm`/`max_hole_mm` 时，负孔径或负外径的过孔会被当成合格散热过孔计入数量并返回 PASS。现在孔径或外径 `<= 0` 一律记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试覆盖负孔径与负外径两种情况，基线 1573→1574；18 个本地案例判定不变。

## [0.9.187] - 2026-12-22

- 走线-焊盘间距检查拒绝负线宽：`pcb_track_pad_clearance` 原先对走线/圆弧线宽只校验有限性，随后用 `max(width_mil, 0.0)` 折半，负线宽会被当成零宽图元继续计算；当焊盘较远时可能直接 PASS。现在负线宽走线或圆弧均记为不确定并返回 UNVERIFIABLE。新增 1 项回归测试覆盖负线宽走线与圆弧，基线 1572→1573；18 个本地案例判定不变。

## [0.9.186] - 2026-12-22

- 修复违规坐标中点的大数溢出：`pcb_solder_mask_bridge_check`、`pcb_bga_escape_via_pitch`、`pcb_pad_to_pad_clearance` 原先用 `(x1 + x2) / 2.0` 计算违规位置，两个约 `1e308` 的同号坐标相加会溢出成 `inf`，导致 FAIL 记录的 `pcb_x_mm/pcb_y_mm` 变成 `inf`。现统一改为先折半再相加（`_midpoint_mil`），并在新增回归测试中同时验证三类断言在超大坐标违规时坐标仍为有限值。基线 1571→1572；判定逻辑与 18 个本地案例不变。

## [0.9.185] - 2026-12-22

- 立碑热对称检查拒绝负钻孔焊盘：`pcb_tombstone_pad_symmetry` 原只校验 `hole_mil` 有限，`hole_mil < 0` 时 `hole_mil > 0` 为假，会落入贴片器件分支参与对称性检查，钻孔数据非法时仍可能返回 PASS。现在负钻孔记入 `uncertain_geom` 并按 UNVERIFIABLE 处理。新增 1 项回归测试（两焊盘负钻孔的对称走线不得 PASS），基线 1570→1571；18 个本地案例判定与 baseline 一致。

## [0.9.184] - 2026-12-22

- 器件占位间距检查不再静默跳过无焊盘器件：`pcb_component_courtyard_clearance` 原先把 `pads_of(des)` 为空的器件直接 `continue`，若其余有焊盘器件两两远离会返回 PASS，但该器件实际未参与占位检查。现在无焊盘器件记入 `uncertain_geom`，按 UNVERIFIABLE 处理。新增 1 项回归测试（含无焊盘器件时不得 PASS），基线 1569→1570；18 个本地案例判定与 baseline 一致。

## [0.9.183] - 2026-12-22

- 高速残桩检查按过孔实际接触层判定端接：`pcb_stub_trace_max_length` 原先只要走线端点靠近任意同网过孔（按外径/2+snap 判定）就当作已端接，忽略盲埋孔是否真正接触走线所在铜层；例如内层 16 的走线端靠近 L1-L2 盲孔会被误判端接，悬空残桩因此漏报并可能返回 PASS。现在通过 `load_via_layers` 解析每个过孔的接触层，仅当走线所在层在接触层集合内才算端接；无法解析接触层记待复核并按 UNVERIFIABLE 处理。新增 1 项回归测试（6 层板内层走线不接触 L1-L2 盲孔须 FAIL），基线 1568→1569；18 个本地案例判定与 baseline 一致。

## [0.9.182] - 2026-12-22

- 焊盘间净距检查补齐通孔焊盘跨层语义：`pcb_pad_to_pad_clearance` 原先只在 `layer_id == 12` 时把焊盘当作跨层，`layer_id=1, hole_mil>0` 的 THT 焊盘与另一面（层 2）焊盘会被当作不同层跳过；同层另有一对远离焊盘时整体可能返回 PASS，漏报跨面重叠违规。现按 `layer_id == 12 or hole_mil > 0` 判定跨层，并把 `hole_mil` 纳入有限/非负校验（非法记待复核）。新增 1 项回归测试（THT 焊盘与底层焊盘重叠须 FAIL），基线 1567→1568；18 个本地案例判定与 baseline 一致。

## [0.9.181] - 2026-12-22

- 丝印压焊盘检查拒绝负钻孔焊盘：`pcb_silkscreen_over_pad` 原先只校验几何数值有限，`hole_mil < 0` 会落入 `hole_mil > 0` 为假的普通贴片分支参与检查，钻孔数据非法时仍可能返回 PASS。现在负钻孔记入 `uncertain` 并按 UNVERIFIABLE 处理。新增 1 项回归测试（负钻孔焊盘远离丝印时不得 PASS），基线 1566→1567；18 个本地案例判定与 baseline 一致。

## [0.9.180] - 2026-12-22

- BGA/QFN 扇出检查拒绝负孔径/负外径过孔：`pcb_bga_escape_via_pitch` 原先只在 `hole_mm > max_hole` 或 `dia_mm > max_dia` 时记违规，负孔径/负外径是有限数且不超上限，会被当作合格过孔并返回 PASS。现在 `hole_mm < 0` 或 `dia_mm < 0` 记入 `uncertain`，按 UNVERIFIABLE 处理。新增 1 项回归测试（扇出区域仅含负孔径或负外径过孔时不得 PASS），基线 1565→1566；18 个本地案例判定与 baseline 一致。

## [0.9.179] - 2026-12-22

- 安装孔净空检查拒绝负钻孔候选：`pcb_mounting_hole_clearance` 在按孔径筛选安装孔时原先把 `hole_mil < 0` 的焊盘静默跳过（不满足 `hole_mil >= min_hole_mm`），若板上另有合法安装孔会返回 PASS。现在负钻孔焊盘记入待复核并按 UNVERIFIABLE 处理。新增 1 项回归测试（合法安装孔 + 负钻孔焊盘不得 PASS），基线 1564→1565；18 个本地案例判定与 baseline 一致。

## [0.9.178] - 2026-12-22

- 电源过孔阵列检查拒绝负孔径过孔：`pcb_power_via_array` 原先把 `hole_mil <= 0` 统一计入 `rejected_hole`（孔径不足），负孔径非法数据会被当作普通不合格过孔；当其它过孔数量已满足要求时会返回 PASS。现在 `hole_mil < 0` 记入 `uncertain` 并按 UNVERIFIABLE 处理。新增 1 项回归测试（4 个合格过孔 + 1 个负孔径过孔不得 PASS），基线 1563→1564；18 个本地案例判定与 baseline 一致。

## [0.9.177] - 2026-12-22

- 安装孔存在性检查拒绝负钻孔：`pcb_mounting_holes_present` 在前缀识别路径原先把 `hole_mil <= 0` 一并 `continue`，负钻孔候选被静默忽略；在显式位号路径负钻孔也被 `hole_mil > 0` 过滤成“未找到钻孔焊盘”而误 FAIL。现在两条路径都把 `hole_mil < 0` 记入 `uncertain` 并按 UNVERIFIABLE 处理。新增 1 项回归测试（合法安装孔 + 负钻孔 H3，在前缀与显式位号两种参数下均不得 PASS/FAIL），基线 1562→1563；18 个本地案例判定与 baseline 一致。

## [0.9.176] - 2026-12-22

- 孔环宽度检查不再静默过滤负钻孔焊盘：`pcb_pad_annular_ring` 的焊盘过滤条件 `hole_mil >= max(min_hole_mm, 1e-9)` 会把 `hole_mil < 0` 的非法焊盘直接排除，若其它通孔焊盘孔环合格会返回 PASS。现在负钻孔焊盘保留进入检查并记 `uncertain=True`，按 UNVERIFIABLE 处理。新增 1 项回归测试（合法通孔焊盘 + 负钻孔焊盘不得 PASS），基线 1561→1562；18 个本地案例判定与 baseline 一致。

## [0.9.175] - 2026-12-22

- 盘中孔检查拒绝负钻孔焊盘冒充贴片焊盘：`pcb_via_in_pad_check` 原先仅跳过 `hole_mil > 1e-6` 的通孔焊盘，`hole_mil < 0` 会落入 SMD 分支正常检查，钻孔数据非法时仍可能返回 PASS。现在负钻孔记入待复核并按 UNVERIFIABLE 处理。新增 1 项回归测试（负钻孔焊盘远离过孔时不得 PASS），基线 1560→1561；18 个本地案例判定与 baseline 一致。

## [0.9.174] - 2026-12-22

- 圆弧采样修复超大坐标中点溢出：`arc_points` 与 `sample_arc_segments` 原用 `(x1+x2)/2`，两个约 `1e308` 的临近坐标相加会溢出成 `inf`，继而算出 `nan/inf` 弦段并混入连通性图，导致实际由圆弧导通的焊盘被误判为分裂（可能误 FAIL），且 `uncertain` 为空。改用 `x1 + (x2-x1)/2`，对非有限采样结果拒绝输出，并在 `analyze_net` 对无法离散的圆弧记录未纳入说明（降级 UNVERIFIABLE）。新增 1 项回归测试（超大坐标圆弧采样全有限且两焊盘连通），基线 1559→1560；18 个本地案例判定与 baseline 一致。

## [0.9.173] - 2026-12-22

- 孔到孔间距检查不再静默跳过负钻孔焊盘：`pcb_hole_to_hole_clearance` 原先在有限性校验前就执行 `p.hole_mil <= 0: continue`，`hole_mil < 0` 的非法焊盘会被当作无钻孔跳过，若其它有效孔间距全部合格会返回 PASS。现在先做有限性/负值校验，非有限或负钻孔记 `uncertain=True` 并按 UNVERIFIABLE 处理。新增 1 项回归测试（含负钻孔焊盘时不得 PASS），基线 1558→1559；18 个本地案例判定与 baseline 一致。

## [0.9.172] - 2026-12-22

- 阻焊桥检查拒绝负钻孔焊盘冒充贴片焊盘：`pcb_solder_mask_bridge_check` 原先把 `hole_mil < 0` 落入 `hole <= 0` 分支当作 SMD 焊盘正常参与间距计算，可能在钻孔数据非法时仍给出 PASS/FAIL。现在 `hole_mil < 0` 记入 `unknown` 并按 UNVERIFIABLE 处理，与其它检查的负钻孔语义一致。新增 1 项回归测试（6 个负钻孔焊盘应判 UNVERIFIABLE），基线 1557→1558；18 个本地案例判定与 baseline 一致。

## [0.9.171] - 2026-12-22

- 过孔残桩检查补齐通孔焊盘跨层语义：`pcb_via_stub_max` 原先只把 `layer_id == 12` 的焊盘当作接触全部铜层，`hole_mil > 0` 但 `layer_id=1` 的通孔焊盘只按第 1 层处理，会把实际通过通孔焊盘连接到的层漏算，可能把无残桩的盲孔误判为连接层不足（UNVERIFIABLE）。现在按 `layer_id == 12 or hole_mil > 0` 使用过孔全部接触层，并把 `hole_mil` 纳入有限性与非负校验。新增 1 项回归测试（通孔焊盘连接 L1-L2 盲孔两端应判 PASS），基线 1556→1557；18 个本地案例判定与 baseline 一致。

## [0.9.170] - 2026-12-22

- 板边铜距检查修复通孔焊盘被 `layer_ids` 错误过滤：`pcb_copper_edge_clearance` 原先只按 `layer_id == 12` 判断焊盘跨所有层，`layer_id=1` 但 `hole_mil > 0` 的通孔焊盘会在 `layer_ids=[2]` 等过滤下被静默跳过；若同层另有合格走线，可能整体返回 PASS 而漏报近板边焊盘违规。现在按 `layer_id == 12 or hole_mil > 0` 识别跨层焊盘，并在层过滤前先校验 `hole_mil` 有限且非负（无法确定所在层时记待复核）。新增 1 项回归测试（跨层焊盘违规 FAIL + NaN 钻孔 UNVERIFIABLE），基线 1555→1556；18 个本地案例判定与 baseline 一致。

## [0.9.169] - 2026-12-22

- 走线/过孔-焊盘间距检查修复通孔焊盘跨层遗漏：`pcb_track_pad_clearance` 与 `pcb_via_pad_clearance` 原先只用 `layer_id == 12` 判断焊盘跨所有层，未把 `hole_mil > 0` 的通孔焊盘视为跨层（与解析器及其它求值器的判定不一致）。当通孔焊盘 `layer_id=1` 而走线/盲孔在底层或内层时，检查会直接跳过该焊盘，可能漏报真实间距违规甚至返回 PASS。现在两处均按 `layer_id == 12 or hole_mil > 0` 处理跨层，并把 `hole_mil` 纳入有限性/非负校验。新增 1 项回归测试（跨层走线-焊盘、L2-L3 盲孔-通孔焊盘两种场景），基线 1554→1555；18 个本地案例判定与 baseline 一致。

## [0.9.168] - 2026-12-22

- 铜连通性重建修复无效焊盘几何导致假连通：`evidence/connectivity.py` 的 `analyze_net` 原先直接用 `width_mil`/`height_mil` 计算半径并参与并集，未拒绝非有限或负的焊盘尺寸、非有限钻孔及无效层号；例如 `width=inf` 的坏焊盘半径无穷大，会把同层任意走线与该焊盘连通，进而把本不连通的焊盘判成连通 PASS。现在无效焊盘不参与任何并集（走线-焊盘、过孔-焊盘、铺铜孤岛-焊盘）并记录待复核说明；网络出现分组时返回 UNVERIFIABLE。新增 1 项回归测试（inf 宽高与负宽高两种坏焊盘），基线 1553→1554；18 个本地案例判定与 baseline 一致。

## [0.9.167] - 2026-12-22

- 过孔残桩检查修复未知铜层/几何图元被静默过滤：`pcb_via_stub_max` 原先在收集网络走线和圆弧时直接过滤掉 `source_layer_known=False` 或 `source_geometry_known=False` 的记录，既不入证据也不记待复核，可能在存在未知铜皮时仍凭已知连接层给出确定结论。现在保留有效图元参与计算，同时对存在未知层/几何走线或圆弧的网络追加待复核说明，无确定违规时返回 UNVERIFIABLE。新增 1 项回归测试（未知几何走线、未知铜层走线、未知铜层圆弧），基线 1552→1553；18 个本地案例判定与 baseline 一致。

## [0.9.166] - 2026-12-22

- 安装孔螺帽净空检查修复负尺寸图元导致假通过：`pcb_mounting_hole_clearance` 对走线和过孔只检查坐标/尺寸有限，未拒绝负的走线线宽或过孔外径；负半径会让 `距离 - 半径` 反而变大，孔心附近的坏图元被算成净距充足而 PASS。现在负线宽走线、负外径过孔记为待复核，无确定违规时返回 UNVERIFIABLE。新增 1 项回归测试，基线 1551→1552；18 个本地案例判定与 baseline 一致。

## [0.9.165] - 2026-12-22

- 铜连通性重建修复忽略走线几何/铜层未知标志导致的假通过：`evidence/connectivity.py` 的 `analyze_net` 原先直接使用所有 `PcbTrack` 坐标建图，未检查 `source_geometry_known`/`source_layer_known` 及非有限/负线宽；源码中字段解析失败、坐标回退为 0 或层号回退为默认层的坏走线，可能被当有效铜皮把本不连通的焊盘判为连通。现在这类走线不参与并集，记录待复核说明；若网络仍出现分组，求值器返回 UNVERIFIABLE 而非 PASS。新增 1 项回归测试（有效走线 PASS 对照 + 未知层/未知几何/NaN 坐标/负线宽四种坏走线），基线 1550→1551；18 个本地案例判定与 baseline 一致。

## [0.9.164] - 2026-12-22

- 高速走线残桩检查修复两类不确定几何被误处理：`pcb_stub_trace_max_length` 原先先按 `layer_ids` 过滤再检查 `source_layer_known`，铜层未知的走线在指定层过滤时被静默丢弃（可能漏检残桩或误判其它走线悬空）；改为先识别未知层/几何/长度并记待复核，再执行层过滤。另修复网络内存在 `source_position_known=False` 的过孔时端接判定直接忽略它，可能把实际连到该过孔的走线误判为悬空残桩而 FAIL；现整网记待复核，无确定违规时返回 UNVERIFIABLE。新增 1 项回归测试，基线 1549→1550；18 个本地案例判定与 baseline 一致。

## [0.9.163] - 2026-12-22

- 板内开槽安全铜距检查修复负尺寸图元导致假通过：`pcb_slot_and_board_cutout_clearance` 对焊盘和过孔只检查坐标/尺寸有限，未拒绝负的焊盘宽高或过孔外径；负半径会让 `距离 - 半径` 反而变大，靠近开槽的坏图元被算成净距充足而 PASS。现在负宽高焊盘、负外径过孔记为待复核（`unknown`），无确定违规时返回 UNVERIFIABLE；同时核对 0 个图元时若存在非法/不完整图元会在说明中带出。新增 1 项回归测试（覆盖负焊盘尺寸与负过孔外径），基线 1548→1549；18 个本地案例判定与 baseline 一致。

## [0.9.162] - 2026-12-22

- 禁布区检查修复短多边形轮廓被静默忽略导致的假通过：`pcb_keepout_zone_clear` 原先遍历禁布区 `polygons` 时对点数小于 3 的轮廓直接 `continue` 且不记待复核；同一禁布区若另有合法闭合轮廓且未检出违规，断言会返回 PASS，而残缺轮廓覆盖的区域内侵入可能被漏掉。现在这类残缺轮廓会记入待复核，无确定违规时返回 UNVERIFIABLE；全部轮廓均无效时的既有说明保持不变。新增 1 项回归测试，基线 1547→1548；18 个本地案例判定与 baseline 一致。

## [0.9.161] - 2026-12-22

- 修复按 `layer_ids` 过滤时未知铜层走线被静默跳过导致的假通过：`pcb_acid_trap_acute_angle` 与 `pcb_trace_current_capacity` 原先先判断 `layer_id not in layer_filter` 再检查 `source_layer_known`，铜层未知的走线（默认层号不在筛选列表）会在几何/线宽核对前被丢弃且不记待复核；若筛选层内另有合格走线，断言会返回 PASS。现在先处理 `source_layer_known=False` 走线并计入未知/待复核，再执行层过滤，无确定违规时返回 UNVERIFIABLE。新增 1 项回归测试（同时覆盖锐角酸陷阱与 IPC-2221 载流检查），基线 1546→1547；18 个本地案例判定与 baseline 一致。

## [0.9.160] - 2026-12-22

- 对称铜层布线均衡检查修复未知/非有限铜长被静默跳过导致的假通过：`pcb_layer_copper_usage_balance` 原先只统计 `source_layer_known` 与 `source_geometry_known` 均为真的走线/圆弧，且圆弧 `length_mil` 非有限时直接不累加也不记待复核；未知层属、未知几何或角度异常导致弧长非有限的铜线会被漏算，同层仍有其他走线时断言可能返回 PASS。现在对已跟踪铜层的走线/圆弧逐项检查：铜层未知、几何未知、几何字段非有限、圆弧长度非有限均记入待复核，无确定违规时返回 UNVERIFIABLE；18 个本地案例判定与基线保持一致。新增 1 项回归测试（覆盖零角度弧、未知几何弧、未知几何走线、未知层走线四种情况），基线 1545→1546。

## [0.9.159] - 2026-12-22

- 结构限高区检查修复缺少高度数据的区内器件被静默跳过导致的假通过：`pcb_component_height_zone` 原先在 `des not in heights_mm` 时直接 `continue`，若限高区内已有其他已映射且合格的器件，未提供高度的区内器件完全不参与核对，断言会返回 PASS。现在先判断器件是否位于限高区内（侧别、坐标非有限仍记待复核），区内部件若缺少高度数据会记为待复核，无确定违规时返回 UNVERIFIABLE；区外未映射器件不受影响。待复核证据文案改为中性的「待复核」，并补充核对 0 颗时的待复核明细。新增 1 项回归测试，基线 1544→1545；18 个本地案例判定与基线保持一致。

## [0.9.158] - 2026-12-22

- BGA/QFN 扇出过孔检查修复未知位置过孔被静默跳过导致的假通过：`pcb_bga_escape_via_pitch` 原先遇到 `source_position_known=False` 的过孔直接 `continue` 且不记待复核，未知位置过孔可能落在扇出区域内违反孔径/外径/间距要求却完全不参与核对；同区域另有合格过孔时断言会返回 PASS。现在将位置未知的过孔记为待复核，无确定违规时返回 UNVERIFIABLE，并在无区域过孔时的提示中区分「坐标未知或非有限」。新增 1 项回归测试，基线 1543→1544；18 个本地案例判定与基线保持一致。

## [0.9.157] - 2026-12-22

- 安装孔净空检查修复钻孔数据异常焊盘被静默跳过导致的假通过：`pcb_mounting_hole_clearance` 在默认按 `min_hole_mm` 识别安装孔时直接用 `mil_to_mm(pad.hole_mil) >= min_hole_mm` 判断，钻孔孔径为 `NaN` 的焊盘比较为假，既不纳入安装孔也不记待复核；同板存在其他合格安装孔时断言会返回 PASS。现在按阈值识别时（未显式指定 `designators`）遇到钻孔数据非有限或非数值的焊盘会记为待复核，无确定违规时返回 UNVERIFIABLE；显式指定 `designators` 的既有路径保持不变。新增 1 项回归测试，基线 1542→1543；18 个本地案例判定与基线保持一致。

## [0.9.156] - 2026-12-22

- 过孔孔壁间距检查修复无效过孔被静默跳过导致的假通过：`pcb_via_to_via_clearance` 原先用列表过滤只保留 `source_position_known` 且坐标有限、钻孔孔径大于 0 的过孔，孔径为 `NaN`、坐标为 `NaN` 或位置未知的过孔会在比对前直接消失且不记待复核；同板若另有至少两个相距足够的有效过孔，断言会直接返回 PASS。现在先按网络范围收集候选过孔，再把几何/位置/孔径不完整的过孔计数并写入证据，在无确定违规时返回 UNVERIFIABLE；有效过孔不足两个时也在说明中带出不完整数量。新增 1 项回归测试（覆盖 `NaN` 孔径、`NaN` 坐标与位置未知三种情况），基线 1541→1542；18 个本地案例判定与基线保持一致。

## [0.9.155] - 2026-12-22

- 通孔焊盘孔环检查修复钻孔数据异常被静默排除导致的假通过：`pcb_pad_annular_ring` 原先在候选过滤阶段直接用 `p.hole_mil >= max(min_hole_mil, 1e-9)` 比较，钻孔孔径为 `NaN`（或非数值）时比较结果为假，该焊盘在后续有限性检查之前就被丢弃且不记待复核；同一块板若另外存在合格通孔焊盘，断言会直接返回 PASS，漏报坏焊盘。现在过滤条件对非有限/非数值孔径保留候选，交由循环记录为几何数据不完整并返回 UNVERIFIABLE（设计器筛选与排除清单仍先于孔径条件生效）。新增 1 项回归测试，基线 1540→1541；18 个本地案例判定与基线保持一致。

## [0.9.154] - 2026-12-22

- 散热过孔阵列修复焊盘外扩参数换算溢出导致的假通过：`pcb_thermal_via_array` 原先把 `pad_margin_mm` 除以 `0.0254` 换算成 mil，参数接近浮点上界时结果溢出为 `inf`，与远处过孔坐标差溢出为 `inf` 后 `inf > inf` 为假，任意远的同网过孔都被计入热焊盘区域，`min_via_count` 因此被虚假满足并返回 PASS；现在统一换算到 mm 再比较（`mil_to_mm` 为乘 0.0254，有限坐标不会溢出），并保持原 mil 容差等价换算。新增 1 项回归测试。
- 禁布区检查修复空覆铜轮廓静默跳过后假通过：`pcb_keepout_zone_clear` 的 `COPPER/FILL/PLANE` 分支遇到 `polygons=[]` 或不足 3 点的覆铜多边形时循环体不执行、也没有记入待复核，整条断言会返回 PASS；现在标记为「缺少有效多边形轮廓」并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1538→1540；18 个本地案例判定与基线保持一致。

## [0.9.153] - 2026-12-22

- 铜连通性重建修复大线宽/大孔径/大焊盘溢出造成的假连通：`evidence/connectivity.analyze_net` 原先用 `(w1+w2)/2`、`(d1+d2)/2` 计算两根走线/两个过孔的接触阈值，线宽或孔径接近浮点上界时求和溢出为 `inf`，任意有限距离都被判为重叠，物理上分离的网络被合并成一组，`pcb_net_routed` 因此静默返回 PASS；`PcbPad.radius_mil` 先 `hypot(width,height)` 再乘 0.5 同样会溢出为 `inf`，把远处走线误判为压在大焊盘上。现在统一改为先各自除以 2 再相加/求 `hypot`。`baseline.py` 的线边净距报告同步改用半宽求和。
- 差分对铜边间距修复线宽求和溢出：`pcb_diff_pair_coupling_and_split` 原先 `0.5*(w1+w2)` 溢出为 `inf`，把真实为 `2.54e302 mm` 的铜边间距吞成 `0.0000 mm` 误报 FAIL；`_parallel_overlap_and_center_dist_mil` 的投影中点也改为各自除以 2 再相加。新增 4 项回归测试（走线、过孔、大焊盘假连通与差分对净距），基线 1534→1538；18 个本地案例判定与基线保持一致。

## [0.9.152] - 2026-12-22

- 禁布区侵入判定修复大坐标射线法溢出导致的静默漏检：`evaluators._point_in_poly` 仍是旧的未归一化射线法，超大禁布多边形（如 `±1e200 mil` 菱形）下 `(py-y1)*(x2-x1)` 溢出使 `x_int` 失真，位于禁布区内的过孔中心与无焊盘器件中心被误判为区外；`pcb_keepout_zone_clear` 因此对禁布区内过孔/器件静默返回 PASS。现在射线法前按点与多边形最大坐标归一化，`_segment_intersects_poly` 中点改为各自除以 2 再相加避免求和溢出。新增 1 项回归测试，基线 1533→1534；18 个本地案例判定与基线保持一致。

## [0.9.151] - 2026-12-22

- 铜距/板框包含判定修复大坐标浮点溢出：`evaluators._point_in_polygon` 与 `evidence.geometry.point_in_polygon` 原先直接计算 `x1 + (py-y1)*(x2-x1)/(y2-y1)`，在超大板框（如 `±1e200 mil` 菱形）下中间乘积溢出为 `±inf/NaN`，把板内焊盘误判为板外，`pcb_copper_edge_clearance` 因此给出巨大负净距并错误 FAIL；现在射线法前先按点与多边形坐标最大绝对值归一化，边界判定仍使用原始坐标的 `segment_to_segment` 检查。新增 2 项回归测试（单测几何函数与铜边净距求值器）。
- 过孔距离计算溢出保护：`pcb_diff_pair_via_symmetry` 与 `pcb_return_via_proximity` 在焊盘/过孔坐标差溢出为 `inf` 时，原先会把 `inf mm` 当作普通“超距未配对/无回流过孔”输出 FAIL；现在距离非有限时记入待复核证据，在无其他确定违规时返回 UNVERIFIABLE，不再输出 `inf` 数值证据或错误结论。新增 2 项回归测试，基线 1529→1533；18 个本地案例判定与基线保持一致。

## [0.9.150] - 2026-12-22

- 板框合法性断言修复大坐标下的内部异常与自交漏检：`pcb_board_outline_valid` 在有限大坐标（如 `1e307 mil`、面积仍有限）做重复顶点哈希时 `x*1000` 溢出为 `inf`，`round(inf)` 抛 `OverflowError` 使求值降级为 ERROR；现在缩放可表示时按 0.001 mil 量化，否则退回精确浮点比较。非相邻边自交的叉积同样会在大坐标下溢出成 `inf`/`NaN`，使顶点接触型自交静默漏检而误判 PASS；现先将四点按最大坐标归一化到 [-1, 1] 再做方向值符号与相对容差接触判定。新增 1 项回归测试（含重复顶点溢出与归一化后检出接触型自交）。
- 丝印 1 脚/极性标记断言修复大坐标溢出导致的误报 FAIL：`pcb_silkscreen_pin1_marker` 计算丝印图元跨度或到焊盘距离时，坐标差/平方和可能溢出为 `inf`，原先超跨度图元被当成大型外形框直接跳过、超距离图元无法更新最近距离，最终被误判为“无任何合格标记” FAIL；现在跨度或距离非有限时记入待复核证据并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1527→1529；18 个本地案例判定与基线保持一致。

## [0.9.149] - 2026-12-22

- 线段相交判定修复大坐标溢出与乘积下溢：`evidence/connectivity._segments_intersect` 原先直接对原始坐标计算方向叉积，坐标跨度大时乘积溢出为 `inf`/`NaN` 导致相交误判为不相交；现按所有坐标的最大绝对值统一归一化，并改用方向值逐项符号比较，避免交叉叉积下溢。大跨度走线穿越晶振/天线隔离区时，`pcb_antenna_and_crystal_guard` 原先因相交漏判而静默 PASS，现在能正确检出并判 FAIL。
- `pcb_antenna_and_crystal_guard` 的隔离区命中判断补齐非有限处理：线段到禁区边距离非有限时不再当作未命中，而是记入不确定几何并最终返回 UNVERIFIABLE；证据中点改用各自除以 2 再相加，避免坐标求和溢出。新增 1 项大跨度走线穿越隔离区回归测试，基线 1526→1527；18 个本地案例判定与基线保持一致。

## [0.9.148] - 2026-12-22

- 点到线段距离计算修复大坐标平方溢出：`evidence/connectivity.point_to_segment` 原先直接计算 `dx²+dy²`，当线段两端跨度很大但长度仍有限时 `l2` 溢出为 `inf`，投影参数 `t` 算出 `NaN` 后被钳到端点，真实经过该线段的点被算成数亿毫米之外，进而让 `pcb_stub_trace_max_length` 把已连接走线误报为悬空残桩。现在按线段最长轴归一化方向向量，用缩放后的点积计算投影参数，仅对原始坐标差或点差本身溢出返回 `inf`；新增 1 项对角线大跨段连接回归测试，基线 1525→1526；18 个本地案例判定与基线保持一致。

## [0.9.147] - 2026-12-22

- 板内开槽/异形铣槽铜距断言修复极端坐标溢出造成的误报与漏检：`pcb_slot_and_board_cutout_clearance` 在开槽坐标极大时换算为 mil 的矩形边溢出为 `inf`，`segment_to_segment` 算出 `NaN` 后被 `max(0.0, nan)` 吞成 0 mm，普通走线被误判紧贴开槽；焊盘/过孔的原始净距若溢出也会被静默当成通过或零违规。现在焊盘、过孔与走线的原始净距及换算结果均做有限性校验，开槽矩形边非有限时跳过无法可信计算的走线距离并记入不确定状态，最终返回 UNVERIFIABLE；违规证据中的走线中点改为各自除以 2 再相加避免求和溢出。新增 1 项回归测试，基线 1524→1525；18 个本地案例判定与基线保持一致。

## [0.9.146] - 2026-12-22

- 高压安规净距断言修复 `NaN` 被 `max(0.0, nan)` 吞成 0 mm 的误报：`pcb_creepage_hv_clearance` 中焊盘矩形/过孔点/线段间距计算在极端坐标下可能返回 `NaN`，原先会得到 0.0 mm 并误判 FAIL；现在统一经 `_gap_mm` 先校验原始距离有限性，非有限时记入不确定证据并最终返回 UNVERIFIABLE，同时证据中点改用各自除以 2 相加避免求和溢出。
- 过孔到走线净距断言修复长走线距离溢出静默 PASS：`pcb_via_track_clearance` 在走线端点跨度过大导致 `point_to_segment` 算出 `inf` 时，`gap_mil` 变成 `inf`，原先不触发违规并以“最紧净距 inf mm”静默返回 PASS；现在对 `dist_mil`、铜边净距及过孔外径做有限性校验，异常记入不确定证据并返回 UNVERIFIABLE。新增 2 项回归测试，基线 1522→1524；18 个本地案例判定与基线保持一致。

## [0.9.145] - 2026-12-22

- 禁布区断言补齐边界距离溢出保护：`pcb_keepout_zone_clear` 校验过孔铜环侵入时，`point_to_segment` 在坐标差溢出后返回 `inf`/`NaN`，原先比较恒假而静默当作未侵入；走线 `segment_polygon_distance` 非有限时也被直接 `continue` 跳过；圆弧采样同样静默跳过非有限距离。现在三类图元遇到边界距离非有限都会记入不确定证据并最终返回 UNVERIFIABLE（若其他边界或线段已确认侵入仍正常判 FAIL）；违规证据中点改用各自除以 2 再相加，避免坐标求和溢出。新增 1 项回归测试，基线 1521→1522；18 个本地案例判定与基线保持一致。

## [0.9.144] - 2026-12-22

- 丝印压过孔断言补齐距离溢出保护：`pcb_silkscreen_over_via` 在过孔与丝印图元坐标相差极大时，点距或线段距计算会溢出为 `inf`/`NaN`，原先 `<= r` 比较恒假而被静默跳过、可能误判 PASS；现在逐点逐段检查坐标差与距离有限性，溢出时记入不确定状态并返回 UNVERIFIABLE，同时校验 `margin_mm` 换算为 mil 后仍为有限非负数、过孔有效半径有限。新增 1 项回归测试，基线 1520→1521；18 个本地案例判定与基线保持一致。

## [0.9.143] - 2026-12-22

- 晶振负载网络断言补齐容值失配与测距溢出保护：`crystal_load_network` 原先将超长容值 `Decimal` 直接转 `float` 可能得到 `inf`，两侧容值均值溢出后 `pct` 变成 `NaN`，失配比较恒假而静默判 PASS；即使两侧都是有限大容值，均值 `(a+b)/2` 也可能溢出为 `inf` 使偏差被算成 0。现在仅对有限正浮点参与失配比较，均值改为各自除以 2 再相加，差值、均值或比例非有限时记入不确定证据并返回 UNVERIFIABLE；晶振到 MCU 的 PCB 坐标或距离非有限时也返回 UNVERIFIABLE，不再静默放行或输出 `inf` 距离。新增 1 项回归测试，基线 1519→1520；18 个本地案例判定与基线保持一致。

## [0.9.142] - 2026-12-22

- 过孔孔壁间距断言补齐溢出保护：`pcb_via_to_via_clearance` 在两个过孔坐标相差极大导致中心距溢出为 `inf` 时，原先 `wall_mm=inf` 不触发最小孔壁净距违规且会静默判 PASS；现在对坐标差、中心距、孔径半径和与孔壁净距逐级做有限性校验，异常记入溢出计数并最终返回 UNVERIFIABLE；违规证据中点坐标改用除以 2 再相加避免求和溢出。新增 1 项回归测试，基线 1518→1519；18 个本地案例判定与基线保持一致。

## [0.9.141] - 2026-12-22

- 孔到孔间距断言补齐溢出保护：`pcb_hole_to_hole_clearance` 在两个钻孔坐标相差极大导致中心距溢出为 `inf` 时，原先 `gap=inf` 不会触发最小间距违规，可能静默判 PASS；两个孔径极大导致孔径和溢出时又会产生 `-inf` 证据。现在对坐标差、中心距、半径和与净距逐级做有限性校验，异常记入不确定证据并返回 UNVERIFIABLE；半径改用孔径各自除以 2 再相加，避免求和溢出，最小间距无法计算时证据明确标注。新增 1 项回归测试，基线 1517→1518；18 个本地案例判定与基线保持一致。

## [0.9.140] - 2026-12-22

- 走线载流断言补齐算术溢出保护：`pcb_trace_current_capacity` 在极端 `copper_oz` 下铜厚换算溢出为 `inf`，所需线宽被算成 0 从而对任意细走线静默判 PASS；在极端 `current_a` 下所需线宽溢出为 `inf` 又会被当作“超过上限”误报 FAIL。现在对铜厚、温升系数、电流密度、截面积与所需线宽逐级做有限性/正数校验，任一步溢出或非有限时返回 UNVERIFIABLE 并说明原因；违规证据中的走线中点改用除以 2 再相加避免求和溢出。新增 1 项回归测试（覆盖两种溢出路径），基线 1516→1517；18 个本地案例判定与基线保持一致。

## [0.9.139] - 2026-12-21

- 平行走线几何计算补齐溢出保护：`pcb_parallel_crosstalk_3w` 与 `pcb_diff_pair_coupling_and_split` 共用的平行重叠/中心距计算在极端坐标下会出现 `dx/dy`、投影、半宽或中点溢出，产生 `NaN`；原先 `NaN` 比较恒为假，会静默判为 PASS（或只报告无耦合段）。现在对方向向量、投影、重叠长度、插值点、中心距与中点逐级校验有限性，任一派生量非有限时返回标记值并由调用方记为不确定证据，最终返回 UNVERIFIABLE；中点改用除以 2 再相加避免求和溢出。新增 1 项回归测试（覆盖两个断言），基线 1515→1516；18 个本地案例判定与基线保持一致。

## [0.9.138] - 2026-12-21

- 分压比断言补齐极端阻值保护：`voltage_divider_ratio` 在电阻值超长（超出浮点可表示范围）时，原先 `float()` 得 `inf` 后取倒数触发除零并抛出 ERROR；在上下臂阻值均为极大有限值、求和溢出为 `inf` 时，分压比会被算成 0 并误报 FAIL；反推 `Vout` 溢出时也可能误判。现在对单阻值解析、并联电导累加、等效阻值、总阻值、分压比与 `Vout` 逐级做有限性/非正保护，无法计算时改记不确定证据并返回 UNVERIFIABLE。新增 2 项回归测试，基线 1513→1515；18 个本地案例判定与基线保持一致。

## [0.9.137] - 2026-12-21

- 器件外包络间距断言补齐旋转/坐标溢出保护：`pcb_component_courtyard_clearance` 在焊盘尺寸极大且旋转（或包络坐标、间距溢出）时，原先会把无穷大包络带入比较并误报碰撞 FAIL；现在逐焊盘校验旋转后的半宽高与包围盒坐标是否有限，并校验器件对间距与净距是否有限，异常改记不确定证据并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1512→1513；18 个本地案例判定与基线保持一致。

## [0.9.136] - 2026-12-21

- 网络走线总长区间断言补齐累加溢出保护：`pcb_net_length_window` 在多个有限长度走线/圆弧累计求和溢出为 `inf` 时，原先会把总长当成无穷大并误报“超过上限”的 FAIL；现在改记为不确定证据并返回 UNVERIFIABLE，同时改用不会溢出的中点坐标计算并校验圆弧端点几何。新增 1 项回归测试，基线 1511→1512；18 个本地案例判定与基线保持一致。

## [0.9.135] - 2026-12-21

- 安装孔净空断言补齐距离溢出保护：`pcb_mounting_hole_clearance` 在器件、走线或过孔到安装孔的距离因极端坐标溢出为 `inf` 时，原先不会触发净空违规而可能误判 PASS；现在改记为不确定证据并返回 UNVERIFIABLE。新增 1 项回归测试。
- 板边铜距断言补齐极端几何保护：`pcb_copper_edge_clearance` 的过孔/走线/弧线距离溢出原先可能误判违规（FAIL）或静默通过，零圆心角弧线还会因除零抛出 ERROR；现在对坐标、弧长、弓高与净距做有限性检查，退化或非有限几何改记不确定证据并返回 UNVERIFIABLE。新增 2 项回归测试，基线 1508→1511；18 个本地案例判定与基线保持一致。

## [0.9.134] - 2026-12-21

- SMT 光学定位 Mark 点断言补齐退化板框保护：当板框所有顶点重合、包围盒宽或高为 0 时，`pcb_fiducial_markers_present` 原先会把零长度边当作真实边，可能因距离为 0 误报 Mark 点距板边过近；现在改记为不确定证据并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1507→1508；18 个本地案例判定与基线保持一致。

## [0.9.133] - 2026-12-21

- 安装孔净空断言补齐退化板框保护：当板框所有顶点重合、包围盒宽或高为 0 时，`pcb_mounting_hole_clearance` 原先会把零长度边当作真实边，可能因距离为 0 误报安装孔距板边过近；现在改记为不确定证据并返回 UNVERIFIABLE。新增 1 项回归测试，基线 1506→1507；18 个本地案例判定与基线保持一致。

## [0.9.132] - 2026-12-21

- 三处长度累加断言补齐溢出保护：`pcb_net_group_length_match`、`pcb_diff_pair_length_match`、`pcb_layer_copper_usage_balance` 在单段长度有限但累计求和溢出为 `inf` 时，原先会因 `inf-inf=nan` 导致偏差/比值比较静默通过，现在改记为不确定证据并返回 UNVERIFIABLE；负长度或非有限段也纳入保护。新增 3 项回归测试，基线 1503→1506；18 个本地案例判定与基线保持一致。

## [0.9.131] - 2026-12-21

- `pcb_component_inside_board`：补充退化板框保护；当板框所有顶点重合导致包围盒宽/高为 0 时，原先会把焊盘中心落在单点边界内而误判 PASS，现在返回 UNVERIFIABLE 并说明板框退化。新增 1 项回归测试，基线 1502→1503；18 个本地案例判定与基线保持一致。

## [0.9.130] - 2026-12-21

- `pcb_keepout_zone_clear`：禁布区多边形坐标改为逐点校验有限数值；此前多边形含 NaN/None/非数值坐标时会抛 TypeError 使求值器返回 ERROR（证据损坏被当成内部异常），现在跳过无效多边形并返回 UNVERIFIABLE 说明待复核；多块多边形中有效部分仍可检出确定违规。新增 1 项回归测试，基线 1501→1502；18 个本地案例判定与基线保持一致。

## [0.9.129] - 2026-12-21

- 三处电源/接口物理距离断言补齐几何证据保护：`decoupling_cap_present`、`esd_tvs_protection_present`、`ldo_buck_in_out_caps` 在焊盘坐标/距离非有限、焊盘或器件焊盘缺失时不再因 `best_mm=inf/nan` 误判 FAIL，而是返回 UNVERIFIABLE 并说明待复核原因；LDO/Buck 断言同时覆盖稳压芯片焊盘缺失与已满足距离要求时的确定 PASS。新增 3 项回归测试，基线 1498→1501；18 个本地案例判定与基线保持一致。

## [0.9.128] - 2026-12-21

- `pcb_silkscreen_over_pad`：焊盘角度解析异常降级为待复核；退让后的扩展宽高、点到矩形距离、线段到矩形距离均做非有限/异常保护，此前极大 `margin_mm` 造成距离 NaN 时会被静默当作“未压覆”而误判 PASS，现在返回 UNVERIFIABLE。新增 1 项回归测试，基线 1497→1498；18 个本地案例判定与基线保持一致。

## [0.9.127] - 2026-12-21

- `pcb_bga_escape_via_pitch`：补上扇出区域与过孔几何边界守卫——目标器件焊盘几何无效时返回 UNVERIFIABLE；坐标非有限的过孔记入待复核；过孔钻孔/外径非有限时不再静默跳过最大孔径/外径检查；过孔中心距计算溢出记入待复核而非当作无违规。新增 1 项回归测试，基线 1496→1497；18 个本地案例判定与基线保持一致。

## [0.9.126] - 2026-12-21

- 焊盘净距/阻焊桥几何证据加固：
  - `_pad_edge_gap_mm` 统一校验两焊盘坐标、宽高、角度可解析且有限、宽高为正；`rect_rect_distance` 的解析/溢出异常降级为 NaN，由调用方记入待复核。
  - `pcb_solder_mask_bridge_check` 对 `hole_mil` 非有限或不可解析的焊盘不再按 SMD 焊盘参与阻焊桥判定，改为记入待复核，避免未知钻孔信息造成误判。
  - 覆盖 `pcb_pad_to_pad_clearance`、`pcb_solder_mask_bridge_check` 的 NaN 角度/钻孔边界，新增 1 项回归测试，基线 1495→1496；18 个本地案例判定与基线保持一致。

## [0.9.125] - 2026-12-21

- `pcb_acid_trap_acute_angle`：极端大坐标（如 ±1e308）会让线段向量、点积或模长乘积溢出为 inf/nan，此前可能漏算交汇点或把夹角算成假 0°/90°；现将向量差、模长、分母/点积/余弦非有限的情况统一计入待复核，返回 UNVERIFIABLE 而非静默 PASS/误报。新增 1 项回归测试，基线 1495；18 个本地案例判定与基线保持一致。

## [0.9.124] - 2026-12-21

- `pcb_copper_edge_clearance`：板框顶点统一做可解析与有限性校验，非法坐标返回 UNVERIFIABLE 而非抛出异常；新增 1 项回归测试，基线 1494；18 个本地案例判定与基线保持一致。

## [0.9.123] - 2026-12-21

- 板框/安装孔几何证据边界加固：
  - `pcb_board_outline_valid`：板框顶点无法解析为数值（非数值/缺失）时返回 UNVERIFIABLE 而非抛出异常；鞋带面积改用 `math.fsum` 并对乘积/求和溢出、面积非有限显式返回 UNVERIFIABLE，避免极端大坐标导致面积误判或 `round()` 崩溃。
  - `pcb_mounting_hole_clearance`：板框坐标解析与有限性校验统一放入 try/except，无法解析的板框降级为待复核；安装孔到板边距离非有限时记入待复核而非误判。
  - 新增 2 项回归测试，基线 1491→1493；18 个本地案例判定与基线保持一致。

## [0.9.122] - 2026-12-21

- 补齐剩余两处几何/叠层证据边界：
  - `_extract_stackup_profile`：叠层 `zIndex` 必须为有限数（此前仅校验厚度），防止 NaN 排序键破坏铜层/介质层顺序；影响 `pcb_via_stub_max`、`pcb_signal_layer_reference_adjacent` 及相关叠层断言。
  - `pcb_signal_layer_reference_adjacent`：相邻介质厚度求和为非有限值时记入待复核，不再因 `inf <= max_dielectric` 为 False 误报缺少参考平面。
  - `pcb_testpoint_coverage`：启用 `allow_outer_pad_diameter_mm` 且焊盘尺寸非有限/为负时记入待复核；覆盖率不足时改判 UNVERIFIABLE 而不是误报覆盖 FAIL。
  - 新增 2 项回归测试覆盖叠层 zIndex/厚度溢出与测试点焊盘尺寸边界，基线 1489→1491；18 个本地案例判定与基线保持一致。

## [0.9.121] - 2026-12-21

- 继续补齐非 `evaluators.py` 模块与组合几何断言的 NaN/Infinity 边界：
  - `pcb_component_height_zone`：高度表内器件坐标非有限时累计待复核，避免 `x0 <= nan <= x1` 为 False 导致组件被静默跳过而 PASS。
  - `pcb_antenna_and_crystal_guard`：目标器件焊盘几何非有限/为负时记入待复核；走线坐标/线宽非有限或层/几何未知时记入 unknown，不再静默放行。
  - `pcb_stub_trace_max_length`：目标网络走线、焊盘、过孔的几何/线宽/长度非有限或未知时跳过该网络并记入待复核，不再把 NaN 残桩长度当成“无违规”。
  - `pcb_component_rotation_alignment`：器件旋转角非有限时改判 UNVERIFIABLE，不再因 `nan % 360` 比较为 False 误报角度违规。
  - `pcb_layer_copper_usage_balance`：对称层组内走线/圆弧坐标或角度非有限时记入待复核，不再把 NaN 长度累加后静默 PASS。
  - `pcb_pad_distance`：任一所选焊盘坐标非有限或距离非有限时返回 UNVERIFIABLE，不再误报超距 FAIL。
  - `pcb_component_courtyard_clearance`：器件焊盘坐标/尺寸/钻孔/角度非有限或为负时跳过该器件并记待复核，存在未知几何且无确定违规时不 PASS。
  - `pcb_fiducial_markers_present`：Mark 点坐标或板框顶点非有限时记入待复核；共线性判定仅在几何齐全时给出违规，避免 NaN 面积被当成共线误报。
  - 新增 8 项回归测试覆盖以上边界，基线 1481→1489；18 个本地案例判定与基线保持一致。

## [0.9.120] - 2026-12-21

- 完成字段级 NaN/Infinity 边界加固（v0.9.119 同批审计确认的 7 个断言函数）：
  - `pcb_copper_edge_clearance`：焊盘旋转角、边距计算与非有限圆弧角纳入守卫，避免 NaN 比较静默给出 PASS。
  - `pcb_keepout_zone_clear`：器件焊盘旋转角非有限或矩形-多边形距离计算异常时记入 uncertain，不再静默跳过。
  - `pcb_via_stub_max`：校验过孔外径有限性；接触层同网走线/圆弧/焊盘的坐标、线宽、角度非有限或无法采样时记 uncertain，跳过该过孔并在无确定结果时返回 UNVERIFIABLE。
  - `pcb_via_in_pad_check`：逐焊盘校验坐标/尺寸/钻孔/旋转角有限性，距离非有限记 uncertain，避免 NaN 距离被当成“不在盘中”。
  - `pcb_mounting_hole_clearance`：焊盘旋转角与旋转矩形距离纳入有限性检查。
  - `pcb_creepage_hv_clearance`：走线、圆弧、焊盘、过孔的铜层/坐标/尺寸/角度非有限或间距计算非有限时统一累计 uncertain；保留确定违规优先 FAIL。
  - `pcb_tombstone_pad_symmetry`：焊盘几何/角度与同网走线坐标/线宽非有限时记 uncertain，跳过该器件并在无确定结果时返回 UNVERIFIABLE。
  - 新增 7 项回归测试覆盖以上边界，基线 1474→1481；18 个本地案例判定与基线保持一致。

## [0.9.119] - 2026-12-21

- 继续收口分几何类别 NaN/Infinity 场景下的剩余静默 PASS 与漏检，并补齐丝印图元/实际覆铜填充探针：
  - `pcb_component_inside_board`：板框 bbox 或板宽/板高非有限时返回 UNVERIFIABLE，避免 NaN 板框比较全为 False 导致真空 PASS。
  - `pcb_power_via_array`：`around_designator` 参考器件坐标非有限时返回 UNVERIFIABLE；启用 `min_hole_mm` 时过孔孔径非有限记入待复核并跳过，不再当成合格过孔计入数量/载流。
  - `pcb_silkscreen_over_via`：丝印图元采样点坐标非有限时累计 uncertain 并跳过，避免 NaN 距离比较静默漏检压孔；无违规但存在未知几何时返回 UNVERIFIABLE。
  - `pcb_silkscreen_over_pad`：焊盘坐标/尺寸/角度/钻孔或丝印图元点坐标非有限时累计 uncertain；焊盘尺寸非正也不参与命中判定，存在未知几何时不再真空 PASS。
  - 新增 5 项回归测试（含 `pcb_reference_plane_gap` 覆铜填充路径含 NaN 的 UNVERIFIABLE 验证与正常几何 PASS 对照），基线 1469→1474；用分几何类别探针复查 18 个案例的 `silk_marks` / `filled_pours` / `keepouts` 置 NaN 场景，原 PASS 断言中已无相关误判 PASS 或误报 FAIL。

## [0.9.118] - 2026-12-21

- 将 PCB 几何字段为 `NaN`/`Infinity` 的场景从“静默 PASS / 误报 FAIL”统一收口为 UNVERIFIABLE 或已声明的不确定项：
  - `pcb_board_size`：板框 bbox / 宽高非有限时返回 UNVERIFIABLE，不再因 `abs(nan - want) > tol` 为 False 而真空 PASS。
  - `pcb_cpl_match`：CPL 数值解析拒绝非有限值；PCB 器件坐标/角度非有限改为待复核；同时补齐“PCB 无器件记录”空目标守卫。
  - `pcb_parallel_crosstalk_3w`、`pcb_diff_pair_coupling_and_split`：收集走线时校验坐标与线宽均为有限值，避免 NaN 走线被跳过导致真空 PASS。
  - `pcb_keepout_zone_clear`：器件坐标/焊盘几何、过孔坐标/外径、走线/圆弧坐标与线宽、覆铜多边形顶点非有限时累计 uncertain，不再静默跳过。
  - `pcb_mounting_hole_clearance`：安装孔/器件/焊盘/走线/过孔/板框非有限几何均转 uncertain；存在具体侵入违规仍 FAIL。
  - `pcb_mounting_holes_present`：指定或前缀匹配的安装孔钻孔孔径非有限时不再误报“未找到钻孔焊盘/安装孔不足”，改为 UNVERIFIABLE。
  - `pcb_slot_and_board_cutout_clearance`：走线坐标/线宽非有限归入 unknown，避免 `max(0.0, nan)` 把未知间距误报成 0 mm 违规。
  - `pcb_acid_trap_acute_angle`、`pcb_trace_current_capacity`：过滤掉的几何/线宽缺失走线不再静默消失，无违规时降级 UNVERIFIABLE。
  - `pcb_thermal_via_array`：热焊盘坐标/尺寸或过孔孔径非有限时返回 UNVERIFIABLE；存在无法核对过孔时不再把数量不足直接判 FAIL。
  - `pcb_silkscreen_pin1_marker`：器件/焊盘/丝印标记坐标非有限时累计 uncertain，不把坐标未知误报为“无合格丝印标记”。
- 新增 11 项 NaN 几何回归测试（`tests/test_robustness.py::TestNanGeometryGuards`），并用“全部 PCB 几何置 NaN”探针复查 18 个本地案例：原 PASS 断言中不再出现几何误判 PASS 或误报 FAIL；基线 1458→1469。

## [0.9.117] - 2026-12-21

- 清理 8 类“空证据/空目标仍判 PASS”的剩余边界：`pcb_net_sync`（两侧均空或 nets 过滤后均无对象）、`pcb_net_routed`（0 个可核对网络）、`pcb_parse_integrity`（解析统计 0 行）、`pcb_component_inside_board`（0 个有效坐标焊盘）、`pcb_via_size`（0 个过孔）、`pcb_via_to_via_clearance`（不足 2 个过孔或过滤后 0 对）、`net_no_short_between_rails`（网表缺少声明电源网络）、`pcb_net_via_count_limit`（指定网络在 PCB 上完全不存在）全部降级为 UNVERIFIABLE，不再以“核对 0 个对象”真空通过。
- 同时对 `pcb_via_size` / `pcb_component_inside_board` 的 NaN/Infinity 几何坐标补 UNVERIFIABLE 守卫；为 `pcb_via_to_via_clearance` 的 `diff_net_only/same_net_only` 过滤后 0 对过孔补守卫。
- 修正真实案例 `ldo-3v3-min` 的 `D2-7 pcb_via_size`：该板无过孔，旧基线把“核对 0 个过孔”判 PASS，现为 UNVERIFIABLE；ldo 基线更新为 54 = 49 PASS / 0 FAIL / 5 UNVERIFIABLE，同步刷新 `docs/crosscheck-expansion/verification.json` 归档与文档数字。
- 新增 3 项空白证据守卫测试（全 140 类示例逐类探测空板+空网表，仅剩板框与层数 2 条合法 PASS），基线 1455→1458。

## [0.9.116] - 2026-12-21

- 在 `evaluate` 入口统一做参数健全性检查：迭代遍历整棵 params 树，拦截 `NaN`/`Infinity`/溢出整数（含嵌套列表与字典，兼容极深与循环引用参数不崩溃），并复用 `check_param_types` 拒绝字符串 `"nan"` 冒充数值、布尔冒充整数等类型错误，统一返回 ERROR。
- 修复非法数值参数导致的静默真空 PASS：现有案例中 `pcb_board_size`（width/height/tolerance）、`pcb_cpl_match`（tolerance）、`pcb_via_size`（min_hole/min_diameter）、`pcb_component_inside_board`（margin）在 `NaN` 或 `"nan"` 参数下原本会因比较式为 False 而判 PASS；现在全部拒绝为 ERROR。
- 新增 3 项回归测试（含嵌套非有限值、`10**400`、`"nan"`、3000 层深嵌套与循环引用参数），基线 1452→1455。

## [0.9.115] - 2026-12-21

- 修复 v0.9.114 在 GitHub Actions Python 3.12.16 上的 1 项测试失败：3000 层嵌套 JSON 在该版本可被解析为 list，随后被顶层类型校验拒绝（错误文案为“夹具顶层必须是对象”），而本地 3.13 触发 `RecursionError`（“夹具文件不是合法 JSON”）。测试改为断言退出码 2、无 traceback 且命中任意一种可读夹具错误，不再依赖解释器递归阈值。
- 测试数保持 1452 不变，恢复 3.10/3.12 跨版本双绿。

## [0.9.114] - 2026-12-21

- 清理 8 类“证据不足却真空 PASS / 几何未知却误报 FAIL”的判定边界：
  - `pcb_via_pad_clearance`：焊盘角度为 `NaN`/`Infinity` 时 `max(0.0, nan)` 会把未知间距误报成 0 mm 违规；现显式检查有限几何并降级为 UNVERIFIABLE，同时层过滤后没有任何可核对过孔-焊盘对时不再真空 PASS。
  - `pcb_track_pad_clearance`：焊盘角度纳入有限性检查；`layer_ids` 过滤后若没有任何位于目标层的走线/圆弧，返回 UNVERIFIABLE。
  - `pcb_solder_mask_bridge_check`、`pcb_pad_to_pad_clearance`：同层异网焊盘对为空（全同网或不同层）时不再以“最小间距 无”判 PASS；存在非有限角度的焊盘时降级为 UNVERIFIABLE。
  - `pcb_slot_and_board_cutout_clearance`：PCB 无焊盘/过孔/走线或几何未知时不再真空 PASS。
  - `pcb_component_height_zone`：限高区与高度表没有交集（核对 0 颗器件）时不再真空 PASS。
  - `pcb_antenna_and_crystal_guard`：存在层/几何信息未知的走线时降级为 UNVERIFIABLE。
  - `pcb_stub_trace_max_length`：目标网络无可用走线或部分网络缺走线数据时不再以 0 mm 残桩真空 PASS。
  - `pcb_layer_copper_usage_balance`、`net_single_pin_orphan_check`：所有层对总长不足阈值 / 网表没有任何网络时不再真空 PASS。
- 病态 JSON 输入加固：CLI `crosscheck --responses` 夹具读取、工程清单 `_validate_manifest` 均捕获超长整数 `ValueError` 与深层嵌套 `RecursionError`，分别返回可读错误（exit 2 / 清单标记 invalid），不再泄漏 traceback。
- 新增 13 项回归测试，基线 1439→1452。

## [0.9.113] - 2026-12-21

- 修复 GitHub Actions 在 Python 3.12.16 上的 4 项测试失败：病态 JSON 测试原先假定 3000 层嵌套必然触发解释器 `RecursionError`，但该版本可正常解析；改为用 mock 稳定覆盖 `ValueError`/`RecursionError` 两条错误包装路径，同时保留无对象超长整数与无效输入的真实失败断言，测试不再依赖解释器递归阈值。
- 测试数保持不变（1439），CI 3.10/3.12 双版本恢复全绿，停止每次推送后触发失败通知。

## [0.9.112] - 2026-12-21

- 修复缺陷注入/修复改写 BOM、坐标 xlsx 单元格时的共享字符串处理：索引统计现在覆盖带属性的 `<si ...>` 与自闭合的 `<si/>`，避免新增字符串与已有空条目重号导致单元格指向错误内容；新写入文本统一做 XML 转义并保留首尾空白，缺失 `</sst>` 闭合标签时返回失败而不是写出损坏文件。
- 新增 1 项回归测试，基线 1438→1439。

## [0.9.111] - 2026-12-21

- 加固 BOM/坐标 xlsx 读取器的解压与内存边界：损坏的 deflate 压缩流不再泄漏 `zlib.error`，统一转为可读的 `ValueError`；对工作表单元格总数与补齐后的 `行数×列宽` 双重设限，避免极少数行把列号拉到 XFD 后配合大量行撑爆内存。
- 新增 2 项回归测试，基线 1436→1438。

## [0.9.110] - 2026-12-21

- 修复 `led_matrix_connectivity` 在畸形 `rows`/`cols` 下的内存放大问题：不再按 `rows×cols` 物化完整行列集合，改为仅统计实际出现的格点并按行优先最多扫描到前 10 个缺口，扫描步数受实际格点数 + 10 限制，`rows=cols=10**9` 也能立即给出正确缺失计数与提示。
- 新增 1 项回归测试，基线 1435→1436。

## [0.9.109] - 2026-12-21

- 修复模型调用 504/524 流式兜底可能被前面的瞬时重试耗尽次数挤掉的问题：流式回退单独记账，即使 502/503 等重试已用完，也保证真正发出一次 SSE 请求后再判定失败。
- 复核员 API 预检 `probe_reviewers` 遇到 `NaN`/`Infinity`/超大整数/负数的耗时字段时，回退为本地实测耗时，不再把已拿到有效回复的复核员误判为失败。
- 交接自动基线查找 `_find_previous_report` 捕获畸形 `gate.json` 引起的 `RecursionError` 并跳过该候选作业，不再中断整个交接流程。
- 修复回归应用时网表器件 `props` 缺失 `None` 的显式初始化，并对非对象 `props` 给出可读 `RepairError`。
- 新增 3 项回归测试，基线 1432→1435。

## [0.9.108] - 2026-12-21

- 统一防御病态 JSON 输入（超过 4300 位的大整数触发 `ValueError`、深层嵌套触发 `RecursionError`）：LLM 响应解析（`provider._parse_chat_json` / `_parse_sse_stream`）、断言生成 `extract_json`、交叉验证 `parse_review`、基线 `parse_findings` 均转为明确的失败/跳过，不再中断整批任务。
- 交叉验证 `ReviewOutcome.from_dict` 严格校验断点续跑字段：拒绝 `Infinity` 耗时、负值、非对象 `usage`、非数组 `previous_errors`、布尔型 `attempts` 等畸形记录并给出可读 `CrosscheckError`；`parse_review` 同步支持波浪线围栏与夹带说明文字。
- 解决盲评空 findings 口径矛盾：`findings: []` 必须同时声明 `"reviewed": true` 或填写非空 `reviewer` 才视为已审阅，空白模板不会误算成「看过且无问题」；`reviewer`/`minutes` 原样保留在打分记录中，并同步更新盲评指南。
- 项目文件与归档 JSON 读取统一降级：断言集、网表、PCB、原理图、注入器、格式检查、质量量化、意图覆盖、修复、报告对比、运行时归档以及 CLI 输出解析在遇到超长整数/深层嵌套时给出可读错误或跳过坏记录，不再泄漏 `ValueError`/`RecursionError`。
- 断言生成的数值参数校验 `check_param_types` 拒绝 `NaN`/`Infinity` 与溢出整数，避免畸形数值写入断言集后在求值层溢出。
- 新增 10 项回归测试，基线 1422→1432。

## [0.9.107] - 2026-12-21

- 统一加固超大整数（如 `10**400`）的有限数判定：PCB 解析器 `_finite_number`、`_safe_float`、`_safe_int`，以及丝印图元、圆弧字段不再抛 `OverflowError`，而是降级/跳过。
- 原理图解析的符号引脚与器件坐标转换同时捕获 `OverflowError`，超大整数坐标按无效记录跳过。
- 覆铜参考平面 `_number`、PCB 几何 `_finite`、扩展断言 `_finite`、默认 TRACK 规则线宽校验统一防御超大整数溢出。
- 扩展参数校验器（禁布区、丝印焊盘、开槽、限高区、晶振/天线保护区、旋转对齐）改用 `_finite_number`，不再在超大数值上崩溃。
- 新增 3 项回归测试，基线 1419→1422。

## [0.9.106] - 2026-12-21

- 修复引擎路径解析 `engine._resolve` 只按首个同名目录锚点截断的问题：路径里多次出现案例目录名时改取最内层锚点，避免命中错误目录。
- 加固盲评包生成 `prepare_manual_pack` 的保管边界：key 路径必须位于盲评包目录之外且不得写入源案例目录，已存在的 key 文件拒绝覆盖；盲评包输出目录与变体工作目录重叠也会提前拒绝，避免尚未生成任何文件就造成泄露或覆盖。
- 新增 2 项回归测试，基线 1417→1419。

## [0.9.105] - 2026-12-21

- 修复变体断言集路径改写只匹配首个锚点目录的问题：`inject.rewrite_variant_assertions` 与 `quality._rewrite_project` 现在选取最内层 `export`/`pcb`/`sch` 锚点，父目录同名时不再截断成错误路径；路径恰好止于锚点目录时返回锚点本身而非 `sch/sch`。
- `rewrite_variant_assertions` 不再为缺少 `netlist` 的断言集凭空写入 `export/` 目录占位，保留缺省状态交给后续校验。
- 基线盲评输出解析支持 `~~~` 波浪线围栏、更长围栏及代码块前后夹带说明文字，单行围栏同样兼容。
- 修复 `info` 严重度断言仍会把投板结论降级为 `CONDITIONAL` 的问题：`info` 结果计入统计但不再参与阻断或人工确认判断，与「仅记录，不参与放行判断」口径一致。
- LLM JSON 提取支持 `~~~` 围栏与大小写不敏感的 `JSON` 语言标识；新增 3 项回归测试，基线 1414→1417。

## [0.9.104] - 2026-12-21

- 统一数值参数有限性校验：`positive_mm`、`_optional_positive_mm`、`_non_negative_mm`、`numeric_window` 现在拒绝超大整数（如 `10**400`）与 NaN/Inf，直接返回可读参数错误，不再在 `math.isfinite` 处抛 `OverflowError`；覆盖环形焊盘、网络组等距等可选参数路径。
- CLI 修复回归输出补齐阻断桶：`repair --apply-confirmed` 与 `repair --regress` 现在同时打印 `修复后无法验证`、`修复后结果缺失` 和 `仍违反`，与 JSON/Markdown 报告及退出码口径一致，不再出现退出码 3 但屏幕看不出原因的情况。
- 扩充 `test_required_geometry_limits_missing_return_error` 覆盖超大整数参数，测试总数保持 1414。

## [0.9.103] - 2026-12-21

- 修复 5 类 PCB 几何/DFM 断言的参数校验与求值器不一致：`pcb_track_pad_clearance`、`pcb_via_pad_clearance`、`pcb_hole_to_hole_clearance` 的 `min_clearance_mm`、`pcb_pad_annular_ring` 的 `min_ring_mm`、`pcb_net_group_length_match` 的 `max_skew_mm` 此前缺失时绕过校验并在求值阶段抛 `KeyError`，现统一在参数校验阶段返回可读 `ERROR`。
- `pcb_net_group_length_match` 的 `max_skew_mm` 允许为 0（精确等长），负数/非有限数仍判参数错误。
- 新增 1 项回归测试覆盖 6 组缺失或非法参数，基线 1413→1414。

## [0.9.102] - 2026-12-21

- 加固 `key_part_present` 参数校验：拒绝重复位号、未知字段及非字符串/空白的型号/编号/封装/值/器件名字段，避免拼写错误被静默忽略；匹配前对位号做首尾去空白。
- 修复 `xlsx_reader` 忽略缺少 `r` 引用的合法单元格的问题：无引用单元格按当前行已出现列顺序顺延一列，避免 BOM/坐标表列错位。
- 修复 `intent_coverage` 的 Markdown 围栏解析：支持 `~~~` 围栏与按围栏长度匹配关闭（如 ```` 内置 ``` 不提前闭合），避免围栏内标题被误计为意图章节。
- 新增 3 项回归测试，基线 1410→1413。

## [0.9.101] - 2026-12-21

- 修复基线对照模块硬编码对照组编号 `D00` 的问题：签名文件新增可选字段 `control`（非空字符串），未声明时兼容历史默认 `D00`；单模型基线、重算、汇总、报告与人工盲评打分统一按配置的对照组编号判定。
- `load_signatures` 对可选的 `control` 字段做类型/非空校验，避免畸形配置静默退回默认值。
- 新增 2 项回归测试，基线 1408→1410。

## [0.9.100] - 2026-12-21

- 修复 MCP `tools/call` 对 falsy 非对象 `arguments`（如 `[]`、`0`、空串、`false`）被当作空对象放行的问题，现按协议返回 `-32602`。
- MCP 工具调用新增按 `inputSchema` 的确定性参数校验：必填参数、未声明参数、基础类型与 `enum` 不匹配时返回可读的 `isError` 工具结果，不再依赖各 handler 各自兜底。
- 新增 3 项 MCP 参数校验回归测试，基线 1405→1408。

## [0.9.99] - 2026-12-21

- 修复 `diff` 增量门禁：旧报告 FAIL 变为新报告 ERROR 属于新出现的求值错误，现归入 `new_fail` 阻断桶；旧 ERROR 保持不变仍记为存量 `persisting`。
- 加固 `xlsx_reader`：内部 XML 读取改为流式累计实际解压字节并在超限时立即中止，不再只信任 zip 目录声明的 `file_size`。
- 新增 2 项回归测试，基线 1403→1405。

## [0.9.98] - 2026-12-21

- 修复 `repair` 回归对比：修复前存在的断言若在修复后报告中缺失，现单列为阻断项 `missing_after`，不再被静默计入普通 `verdict_changed` 而可能让回归判通过。
- 修复 `intent_coverage` 覆盖率统计：章节命中与表格细项命中改用位置下标作键，重复章节标题下的细项命中不再串用到同名章节。
- 新增 2 项回归测试，基线 1401→1403。

## [0.9.97] - 2026-12-21

### Fixed
- 新增 `production_intent_error` 统一校验运行时生产/网表类断言参数：`runtime_board_size` 必填宽高、`runtime_component_count` 合法 side/count、`netlist_source_consistency` 豁免列表与差异上限、`led_matrix_connectivity` 必填计数/行列/带捕获组正则、`pcb_pour_net` 条目、`manufacture_files_nonempty` 文件键与最小字节数、`bom_quantity_matches_components` 侧别、`key_part_present` 位号、`lcsc_coverage` 布尔/side、`nets_all_routed` 上限/网络数、`pcb_drc_groups` 豁免列表/上限；缺参或畸形参数返回 ERROR，不再真空 PASS、误走默认值或抛异常。
- `runtime_board_size` 修复 `tolerance_mm=0` 被真值回退为默认 0.05 的缺陷，零容差现在严格按精确尺寸比较。
- 运行时参数校验同时接入 `evaluators_production._production` 与 `llm.prompt` 生成校验，并移除非空校验后的 `or` 默认值回退。

### Tests
- 新增运行时生产类断言 22 组缺参/畸形参数 ERROR 回归及零容差精确比较回归（tests 1399→1401）。

## [0.9.96] - 2026-12-21

### Fixed
- `pcb_via_stub_max` 的过孔-焊盘连接判定改用旋转焊盘矩形到孔心精确距离，外接圆不再把长条/旋转焊盘附近本不相连的过孔误计入已用铜层。
- `pcb_via_stub_max` 的过孔-圆弧连接判定改用 `sample_arc_segments` 全程弦段求距，覆盖圆弧中段经过过孔的真实连接，不再只看两端点而漏判连接层、错估残桩。
- `pcb_tombstone_pad_symmetry` 的走线-焊盘热连接判定改用 `segment_rect_distance` 精确矩形距离，避免焊盘外接圆把附近不相连粗线误算为热连接而误报立碑。
- `pcb_creepage_hv_clearance` 参数校验拒绝 `hv_nets` 与 `lv_nets` 含同名网络，避免把配置冲突当成 0 mm 间距设计缺陷。

### Tests
- 新增过孔-旋转焊盘/圆弧中段连接精确性、立碑热连接精确性、高低压网络列表重叠拒绝回归（tests 1397→1399）。

## [0.9.95] - 2026-12-21

### Fixed
- `pcb_keepout_zone_clear` 器件检查除中心点外，新增各焊盘旋转矩形与禁布区多边形重叠判定，修复器件中心在区外但焊盘铜边/本体侵入漏报。
- `pcb_keepout_zone_clear` 走线检查计入线宽半宽（中心线距边界小于半宽即判侵入），并把 `TPcbArc` 圆弧走线按弦段纳入同口径检查，不再漏报细长侵入。
- `pcb_mounting_hole_clearance` 其他器件净空改按“器件中心或旋转焊盘矩形铜边到孔心的最近距离”判定，既捕获焊盘边缘侵入，也避免把旋转后实际更远的焊盘误判为侵入。
- `crosscheck --resume` 严格校验 `real_model_calls` 为非负整数，不再把 `false`/`null`/空串经真值转换当作 0 接受。
- `pcb_power_via_array` 参数校验拒绝重复的 `required_layer_ids`，与报错文案“不重复的正整数铜层 ID”一致。

### Tests
- 新增禁布区旋转焊盘/线宽/圆弧侵入、安装孔旋转焊盘精确净空、重复层 ID 拒绝与续跑字段校验回归（tests 1393→1397）。

## [0.9.94] - 2026-12-21

### Fixed
- `pcb_creepage_hv_clearance` 的焊盘改用可旋转矩形精确铜边净距（焊盘-焊盘、焊盘-过孔、焊盘-走线/圆弧），不再用 `max(W,H)/2` 圆形近似：
  修复 45° 旋转方形高压焊盘外角伸出圆外导致的漏报 PASS，同时消除长条焊盘短边方向被圆放大导致的误报 FAIL；焊盘几何不完整时降级 UNVERIFIABLE。
- 抽取 `evidence.geometry.rect_rect_distance` 供 `pcb_pad_to_pad_clearance` / `pcb_solder_mask_bridge_check` / `pcb_creepage_hv_clearance` 共用，消除重复实现。

### Tests
- 新增高压净距旋转方形漏报与长条焊盘误报双向回归测试（tests 1392→1393）。

## [0.9.93] - 2026-12-21

### Fixed
- `pcb_copper_edge_clearance` 的焊盘板边净距改为旋转矩形到板框边界的精确距离，不再按 `max(W,H)/2` 估算：
  修复 45° 旋转方形焊盘真实净距 0.074 mm 被算成 0.127 mm 的漏报 PASS，同时消除长条焊盘距水平板边时因高估半尺寸导致的误报 FAIL。

### Tests
- 新增旋转方形焊盘漏报与长条焊盘误报双向回归测试（tests 1391→1392）。

## [0.9.92] - 2026-12-21

### Fixed
- `pcb_component_courtyard_clearance` 器件外包络改用各焊盘旋转后的 AABB 计算，修复 45° 旋转焊盘包络被低估导致器件碰撞漏报 PASS。
- `pcb_via_in_pad_check` 改用旋转矩形点距判定过孔是否落入贴片焊盘，修复旋转焊盘真实盘中孔漏报。
- `pcb_silkscreen_over_pad` 改用旋转矩形点/线段精确距离判定丝印压焊盘，同时修复长条焊盘上线段仅按内切圆半径判断导致贯穿焊盘漏报。

### Tests
- 新增旋转焊盘包络/盘中孔与旋转/长条焊盘丝印压覆回归测试（tests 1389→1391）。

## [0.9.91] - 2026-12-21

### Fixed
- `pcb_pad_to_pad_clearance` 与 `pcb_solder_mask_bridge_check` 共用的焊盘铜边净距计算改为可旋转矩形精确距离（含完全包含判定）。此前忽略 `angle_deg` 按未旋转宽高计算，45° 等旋转焊盘可能把真实净距 0.114 mm 算成 0.203 mm 而漏检为 PASS。

### Tests
- 新增旋转 45° 双焊盘净距回归测试（tests 1388→1389）。

## [0.9.90] - 2026-12-21

### Fixed
- `pcb_track_pad_clearance` 的包围盒下界预筛改用旋转后轴对齐包围盒（AABB）：此前按未旋转宽高计算，45° 等旋转焊盘投影变大时可能被误筛掉，造成真实间距不足漏检为 PASS。
- `component_value_parseable` 显式 `designators` 中不存在的位号现在判 FAIL 并给出违反项，不再静默忽略（部分缺失时也不会只靠其余位号判 PASS）。

### Tests
- 新增旋转 45° 焊盘走线间距漏检回归测试与显式缺失位号回归测试（tests 1386→1388）。

## [0.9.89] - 2026-12-21

### Fixed
- `llm.provider._parse_chat_json` 对齐流式解析的错误处理：非流式响应只要携带非空 `error` 字段就抛出 `LLMError`（即使同时夹带 `choices`），并且 `error` 缺少 `message` 时保留 `detail` 或完整 JSON 细节，不再诊断成 `"None"`。
- `llm.provider.chat` 的截断错误构造在 `usage` 非字典时安全降级，显示“未知 tokens”而不是抛出 `AttributeError`。

### Tests
- 新增非流式 error 对象 JSON 细节与截断非字典 usage 回归测试（tests 1384→1386）。

## [0.9.88] - 2026-12-21

### Fixed
- `reasons.classify_unverifiable` 调整原因码判定优先级：几何线索（铺铜/铜皮/几何数据/层信息未知等）先于泛化的「缺失/不可用」判断，`铺铜几何数据缺失` 这类说明不再被误归为 `EVIDENCE_MISSING`，而是稳定的 `GEOMETRY_INCOMPLETE`。

### Tests
- 新增几何线索优先于通用缺失措辞的原因码回归测试（tests 1383→1384）。

## [0.9.87] - 2026-12-21

### Fixed
- `quality._rewrite_project` 与 `inject.rewrite_variant_assertions` 在把断言集工程路径改写到变体目录时保留 `export/`、`pcb/`、`sch/` 之后的相对子目录层级，不再用 basename 压平嵌套路径导致变体里找不到嵌套网表/PCB/原理图目录。

### Tests
- 新增嵌套 export/pcb/sch 路径改写回归测试（tests 1382→1383）。

## [0.9.86] - 2026-12-21

### Fixed
- `crosscheck.parse_review` 严格校验 `reason` 类型：`null`、数字、数组或对象不再被 `str()` 转成 `"None"` 等字符串而误通过，统一抛出 `ReviewParseError`。
- `crosscheck._parse_reviewer_list` 将厂商名规范化为小写（与 `provider.resolve_config` 对齐），支持 `DeepSeek/deepseek-chat` 这类大小写混写输入。

### Tests
- 新增非字符串/null reason 拒绝与厂商名规范化回归测试（tests 1380→1382）。

## [0.9.85] - 2026-12-21

### Fixed
- `diff.report_to_sarif` / `diff.diff_to_sarif` 对 `artifactLocation.uri` 中的案例名做 RFC 3986 百分号编码，避免空格、中文或斜杠导致 SARIF 2.1.0 消费端拒绝；空 `kind` 统一回退为 `unknown` ruleId。
- `doctor.render_doctor_text` 对非法 JSON 案例标注 `JSON无效`，不再只显示 0 条断言而缺少原因提示。

### Tests
- 新增 SARIF URI 编码/空 kind 回退与 doctor 非法案例标记回归测试（tests 1378→1380）。

## [0.9.84] - 2026-12-21

### Fixed
- `engine.render_markdown` 对 Markdown 表格单元格统一转义 `|` 并把换行折叠为空格，同时对标题/违反项/需人工确认/错误项文本做单行化处理，避免断言描述、证据或修复建议中的竖线与换行破坏报告结构。

### Tests
- 新增 Markdown 报告竖线与换行转义回归测试（tests 1377→1378）。

## [0.9.83] - 2026-12-21

### Fixed
- `doctor` 对通用 `ASSERTBOARD_LLM_API_KEY` 的就绪度判断与 `provider.resolve_config` 对齐：未设置有效 `ASSERTBOARD_LLM_PROVIDER` 时不再把全部厂商误报为“已配置/READY”，而是输出 `generic_key_unassigned`、`selected_provider` 字段并在文本中明确提示；同时把 `ASSERTBOARD_LLM_PROVIDER` 规范化后参与厂商配置判断。
- 收敛 `baseline._strip_fence` 的尾行围栏判断，仅在行首/行尾确为围栏标记时剥离，避免误改包含反引号的 JSON 字符串。

### Tests
- 新增通用 Key 未指定厂商与指定 `ASSERTBOARD_LLM_PROVIDER` 两种 doctor 场景回归测试（tests 1376→1377）。

## [0.9.82] - 2026-12-21

### Fixed
- `crosscheck._strip_fence` 与 `baseline._strip_fence` 支持单行围栏（如 ```` ```json {...} ``` ````）以及收尾围栏与 JSON 同行的响应，不再把合法的模型 JSON 输出误判为空/非 JSON；`baseline` 同时处理末尾行仅含同行关闭围栏的情况。

### Tests
- 新增交叉验证与基线解析的单行/同行关闭围栏回归测试（tests 1374→1376）。

## [0.9.81] - 2026-12-21

### Fixed
- `llm.provider._parse_sse_stream`：流中一旦出现非空 `error` 帧，即使此前已收到部分内容也立即抛出 `LLMError`，避免把截断的半截输出当作成功结果；错误对象缺少 `message` 时回退保留 `detail` 或完整 JSON 细节。
- `llm.provider.chat`：截断检测对 `finish_reason` 做大小写与别名兼容（`length` / `max_tokens` / `max_output_tokens`），并在错误信息中附带实际 finish_reason。

### Tests
- 新增流式半截后错误帧、无 message 错误帧与变体截断 finish_reason 回归测试（tests 1372→1374）。

## [0.9.80] - 2026-12-21

### Fixed
- `templates._power_candidates` 统一使用 `_gnd_net()` 识别 GNDA/GND1/PGND 等地网络家族，并扩展 `VCC_3V3`/`VDD33`/`3V3A` 等输出电源别名，避免已存在的电源网络被误标为待补占位。
- `templates._charger_candidates` 识别 PROG/TEMP 引脚时同时匹配引脚名与网络名（兼容 ISET、THERM 等网络命名），不再因网络名不含关键字而漏掉引脚号。

### Tests
- 新增电源模板地家族/输出别名回归测试与充电模板引脚名回退回归测试（tests 1370→1372）。

All notable changes to AssertBoard are recorded here. This project is under active development during the 嘉立创 EDA AI Hardware Development Tool Ecosystem Warm-up Contest (2026-12-03 – 2027-02-12).

## [0.9.79] — 2026-12-21

### Fixed

- **Module detection false positives**: `detect_modules()` now detects charger and CAN / RS-485 packs by whole net-name tokens (`VBAT`/`BAT`/`BATTERY`, `CAN_H`/`CAN_L`/`CAN1_TX`, `RS485_A`/`RS485_B`) instead of raw substring matching, so signals like `SCAN_EN` or `COMBAT_STAT` no longer trigger unrelated packs. Common aliases (`CAN1_TX`, `RS485_A`, `BATTERY`) are still recognized.
- **Provider selection diagnostics**: `resolve_config()` now gives a specific error when a generic `ASSERTBOARD_LLM_API_KEY` or explicit `api_key` is present but no provider was specified, telling the user to set `ASSERTBOARD_LLM_PROVIDER` / pass `provider=` instead of claiming no API key was found.
- **Handoff watcher input errors**: `watch_handoffs()` now converts an unreadable assertion file into a clear `ValueError` (`交接断言集不可读`) consistent with its other input validation errors instead of leaking a raw `FileNotFoundError` / `OSError`.

## [0.9.78] — 2026-12-21

### Fixed

- **Intent coverage whitespace matching**: `evaluate_intent_coverage()` only stripped ASCII spaces from assertion `source` text before matching headings, so tabs/newlines/full-width whitespace inside a source citation could miss a heading that `normalize_heading()` had normalized. Source matching now removes all whitespace consistently.
- **Intent coverage Markdown table integrity**: escaped pipes (`\|`) in intent table labels are now decoded as one cell instead of being split into two columns; coverage report headings, assertion IDs, section names and uncovered table items are escaped/single-lined before rendering Markdown tables.
- **Skill preflight report write failures**: `skill/assertboard/scripts/preflight.py` now catches Markdown/HTML export errors and returns a structured `blocked` payload with exit code 2 instead of raising an uncaught traceback; already-written outputs are recorded in `outputs`.

## [0.9.77] — 2026-12-21

### Fixed

- **Ground / supply rail family recognition in template packs**: `_gnd_net()` now recognizes common ground-family names such as `GNDA`, `GNDD`, `PGND`, `VSSA`, `VSSD`, `GND1`; `_rail_net()` now recognizes compact supply names such as `VCC_3V3`, `VCC3V3`, `VDD33`, `3V3A`, `VCCA`, `VDDA` and `5VD`. Signal-style names such as `GND_SENSE` / `VDD_EN` are deliberately not treated as ground or supply rails, so candidate inference stays honest.
- **Deep netlist grounding for nested template params**: `_enforce_netlist_grounding()` now recursively checks nested `*_net` fields (e.g. `boot_pins[].target_net`), `*_nets` lists and `net_pairs`, downgrading inferred candidates and recording the exact parameter path when a placeholder network is not in the netlist.
- **Suggest Markdown table escaping**: candidate case names, parameter summaries, `needs_input` text and descriptions are now escaped/single-lined before being written into Markdown tables, so `|` or newlines in net names no longer break table rendering.
- **Quality CLI `--set` validation**: duplicate `--set` names now fail fast instead of silently overwriting the earlier set, blank paths are rejected explicitly, and surrounding whitespace in `名称=路径` is trimmed before checking file existence.

## [0.9.76] — 2026-12-21

### Fixed

- **Module auto-detection consistency**: `detect_modules()` now uses the same token-aware net matching as the I2C/USB-C template packs. It detects I2C boards using `SDA1`/`SCL1` tokens, ignores SPI `SCLK`, and detects USB-C from a `USB_CC1`/`USB_CC2` pair (and `USB-C` component text) instead of only exact `CC1`/`CC2` names. Added a regression test.

## [0.9.75] — 2026-12-21

### Fixed

- **I2C template false net matches**: `_find_net(..., contains=True)` previously matched substrings on normalized names, so `SCL` could match SPI `SCLK` and a loose `SDA_ADC` could beat an exact `I2C_SDA` depending on sort order. Now exact / normalized matches are checked across all candidates first, and contains-mode matches whole delimiter-separated tokens (with optional numeric suffix such as `SDA1`/`SCL1`). Added a regression test for both cases.

## [0.9.74] — 2026-12-21

### Fixed

- **USB diff pair alias detection**: `_usb_diff_nets()` now also recognizes `D_P`/`D_N`/`D_POS`/`D_NEG` style names (including `USB_D_P`, `USB_D_N`) and hyphenated `USB-D+`/`USB-D-`, while avoiding false matches like `USB_D_PORT`, `D_PWR`, `DP83848_INT`.
- **Suggest CLI blank `--modules`**: `assertboard suggest --modules ","` (or `--modules ""`) previously produced an empty successful result; now it fails fast with exit code 2 before loading the case.

## [0.9.73] — 2026-12-21

### Fixed

- **Template netlist grounding for list params**: `_enforce_netlist_grounding()` now also checks `nets` and `required_nets` list parameters (not just `*_net` scalars), downgrading inferred candidates and recording placeholder values in `needs_input`.
- **Quality CLI blank `--set` name**: `assertboard quality --set "=path"` previously accepted an empty comparison-set name; now it fails fast with exit code 2 before building any variants.

## [0.9.72] — 2026-12-21

### Fixed

- **MCU debug template partial signal inference**: `debug_swd_jtag_header_present` previously marked `inferred=true` as soon as any single debug-like net (for example `SWDIO` without `SWCLK`) was found. Now inference requires a complete pair (`SWDIO`+`SWCLK` or `TCK`+`TMS`); otherwise `inferred=false` and the specific missing line is written into `needs_input`. Added a regression test covering partial and complete netlists.

## [0.9.71] — 2026-12-21

### Fixed

- **Template inference netlist grounding**: added a post-condition in `suggest_for_context()` so any candidate marked `inferred=true` whose `*_net` parameter is not actually present in the netlist is downgraded to `inferred=false` and the missing net is appended to `needs_input` (covers MCU reset/decoupling and any future template pack). Added a fake-MCU regression test plus a guard in `test_all_candidates_params_valid` over all real cases.

## [0.9.70] — 2026-12-21

### Fixed

- **Power template placeholder rails**: `ldo_buck_in_out_caps` previously set `inferred=true` whenever a regulator was recognized, even when `vin_net` / `vout_net` / `gnd_net` were not present in the netlist and remained placeholder guesses (for example `schematic-blocks-min` reported `vout_net=3V3` with no `3V3` net). `inferred` now requires all three nets to be found, and any missing net is listed in `needs_input`. Added a regression test covering both a placeholder-only fake netlist and the real `ldo-3v3-min` case.

## [0.9.69] — 2026-12-21

### Fixed

- **USB Type-C template partial inference**: `usb_cc_and_vbus_protection` previously marked `inferred=true` whenever a connector and CC1 matched, even if CC2 was missing or its pin could not be resolved (placeholder `B5` with no `needs_input`). Now `inferred` is true only when the connector and both CC pin numbers are resolved from the netlist; otherwise each unresolved item is listed in `needs_input`. Added a partial-netlist regression test.

## [0.9.68] — 2026-12-21

### Fixed

- **MCU template explicit fallback coverage**: `assertboard suggest --all` (and `--modules mcu_min`) on boards without a recognized MCU previously emitted only `debug_swd_jtag_header_present` and `reset_rc_and_boot_strap`, omitting the declared `decoupling_cap_present` candidate. Added the same KIND_SPECS-based fallback candidate so all packs always cover every kind declared in `TEMPLATE_KINDS`, plus a guard assertion in `test_all_candidates_params_valid`.

## [0.9.67] — 2026-12-21

### Fixed

- **USB template D+/D- net detection**: the USB Type-C template previously compared `D+` / `D-` keywords against normalized net names that strip `+`/`-`, so boards using nets literally named `D+` / `D-` fell back to placeholder `USB_DP` / `USB_DM` with `inferred=false`. Added `_usb_diff_nets()` with token/raw-name matching (so `GND`/`VDD`/`SDA` are not falsely matched) and a regression test.

## [0.9.66] — 2026-12-21

### Fixed

- **Baseline parsing and rescoring validation**: `parse_findings()` now rejects non-string `designator` / `issue` / `evidence` values instead of stringifying lists/objects; `rescore_study()` validates each variant's `defect_id` (non-empty string, normalized), `reviewer` (non-empty string if present), and `score` (object or null) before scoring/summarizing, preventing `KeyError`/`AttributeError` on malformed archived studies. Added regression tests.

## [0.9.65] — 2026-12-21

### Fixed

- **Skill repair preview error handling**: `skill/assertboard/scripts/repair_preview.py` now returns structured JSON with `error`, `read_only=true`, `regression_ok=false` and exit code 2 when `run_repair_study` fails (e.g. missing/invalid assertions), instead of emitting a traceback. Added subprocess test.

## [0.9.64] — 2026-12-21

### Fixed

- **Skill preflight malformed-case handling**: `skill/assertboard/scripts/preflight.py` now returns structured JSON with `gate=blocked` and exit code 2 when `assertions.json` is missing, unreadable, invalid JSON, or when the engine fails to run, instead of emitting a traceback; unreadable `intent.md` is treated as empty intent. Added subprocess test.

## [0.9.63] — 2026-12-21

### Fixed

- **Generated assertion field normalization**: after `generate_assertions()` validates a model response, `id` / `kind` / `description` / `source` are trimmed and valid `severity` values are canonicalized to lowercase before dry-run and return. Previously a response like `"kind": " component_count "` passed validation (which trimmed internally) but was written with padding and could fail when loaded by the engine. Added test.

## [0.9.62] — 2026-12-21

### Fixed

- **Format validation evidence boundary**: `validate_file()` rejects empty or non-path inputs before invoking the CLI, `save_validation_archive()` returns `None` when hashing the PCB fails instead of leaking `OSError`, and `load_validation_archive()` requires the archived `lenient` field to be a real boolean (a string like `"false"` previously passed via truthiness). Added tests.

## [0.9.61] — 2026-12-21

### Fixed

- **Doctor offline base-URL readiness**: `doctor` now flags configured providers whose effective base URL is invalid or fails URL parsing (including malformed IPv6 URLs), reports them in `llm.invalid_base_urls`, degrades overall `ok` / text status, and `resolve_config()` wraps `urlparse` failures as readable `LLMError` instead of raw `ValueError`. Added tests.
- **Doctor library timeout validation**: `run_doctor()` now rejects non-numeric, boolean, non-finite or non-positive `timeout` directly, matching the CLI preflight.

## [0.9.60] — 2026-12-21

### Fixed

- **Watch/handoff library input validation**: `watch_handoffs()` now rejects negative, non-finite, boolean or non-numeric `idle_timeout` before creating any output directory (a NaN timeout previously kept the watcher alive forever). Path resolution failures for handoff project/output/baseline/since/inbox entries are wrapped as readable `ValueError`s, and `_find_previous_report()` skips sibling entries whose path cannot be resolved. Added tests.

## [0.9.59] — 2026-12-21

### Fixed

- **Reviewer probe library validation**: `probe_reviewers()` now validates its `reviewers` argument directly (list/tuple, at least one distinct valid `Reviewer` with non-empty provider/model) before any request, raising `ValueError` instead of crashing on malformed entries. Added test.
- **Chat request/protocol errors**: `chat()` validates that `messages` is a non-empty array of objects, wraps non-serializable request payloads (`TypeError`) and `http.client.HTTPException` protocol failures as readable `LLMError`s instead of leaking raw exceptions. Added test.

## [0.9.58] — 2026-12-21

### Fixed

- **Crosscheck reviewer list validation**: `run_crosscheck()` now validates its `reviewers` argument directly (must be a list/tuple with at least 2 distinct `Reviewer` objects, non-empty provider/model names) and requires `blind` to be a boolean, instead of relying solely on the CLI parser and silently running an invalid one-model "crosscheck". Added tests.

## [0.9.57] — 2026-12-21

### Fixed

- **Generated assertion field types**: `validate_assertions()` now rejects non-string `id` / `kind` / `description` / `source` fields and non-string or unknown `severity` values instead of silently coercing them through `str()` / permissive loading, so malformed model output can no longer be accepted and written into generated assertion files. Added tests.

## [0.9.56] — 2026-12-21

### Fixed

- **Runtime capture copy failure**: `runtime.collect()` now converts `shutil.copytree` failures (unreadable files, disk full, etc.) into an `available=False` result with a `copy` step and readable reason instead of leaking `OSError` / `shutil.Error`; temporary workspace cleanup still runs.
- **Runtime CLI error paths**: `assertboard runtime` wraps unexpected collection exceptions and archive write failures with exit code 2 and a readable stderr message instead of a traceback.
- **Doctor timeout validation**: `assertboard doctor --timeout` now rejects non-finite, non-positive or boolean values with exit code 2 before probing. Added tests.

## [0.9.55] — 2026-12-21

### Fixed

- **Generation and chat sampling limits**: `generate_assertions()` and `chat()` now reject invalid `temperature` (non-finite, negative or bool), non-positive / non-integer `max_tokens`, non-finite or non-positive `timeout`, and (for generation) non-positive `max_retries` before constructing prompts or issuing network requests. Added tests.
- **Injection path resolution**: `make_variant()` wraps symlink-loop / unreadable path resolution failures for source or destination paths as a readable `InjectionError`. Added test.

## [0.9.54] — 2026-12-21

### Fixed

- **Fail-fast validation for crosscheck / probe-reviewer limits**: `run_crosscheck()` now rejects non-finite or non-positive `timeout`, invalid `max_tokens`, negative `workers` / `retries` / `retry_delay` / `max_calls` up front instead of silently clamping or sending invalid values to a live API; `probe_reviewers()` applies the same validation before any request. CLI `crosscheck` and `probe-reviewers` now exit with code 2 and a readable error for these invalid arguments (including `--workers -1`, `--max-calls -1`, `--timeout nan`). Added tests.
- **Project format-check path errors**: `validate_project()` reports unresolvable project/manifest paths (e.g. symlink loops) as a readable `ValueError` instead of leaking `RuntimeError`. Added test.

## [0.9.53] — 2026-12-21

### Fixed

- **Provider transport errors and SSE compatibility**: `provider.resolve_config()` rejects non-HTTP(S) or host-less base URLs up front; `chat()` wraps `ValueError` / `http.client.InvalidURL` / `UnicodeError` and other `OSError` transport failures (including raw SSL errors) in `LLMError`; `_parse_sse_stream()` surfaces SSE `error` payloads when no content arrives and falls back to plain `chat/completions` JSON when a gateway ignores `stream=true`. Added tests.
- **Handoff manifest/watcher robustness**: final `gate.json` now uses the atomic writer directly; `_snapshot_manifest()` reports unresolvable paths (e.g. symlink loops) as a readable `ValueError`; `watch_handoffs()` skips entries whose `resolve()`/stat fails instead of aborting the whole watcher. Added tests.

## [0.9.52] — 2026-12-21

### Fixed

- **OpenAI-compatible response compatibility**: `provider` now normalizes provider names and explicit `model` / `base_url` / `api_key` whitespace, surfaces gateway `error.message` payloads instead of a generic missing-`choices` error, and extracts text from content-block arrays in both non-streaming and SSE responses (including reasoning-only fallbacks). Added tests.
- **Fail-fast output preflight for remaining local commands**: `format-check`, `intent-coverage`, and `runtime` now validate `--json` / `--md` / `--out` targets (and runtime `--audit-dir` directory type) before doing work or launching `lceda-pro`. Added CLI tests.
- **Variant generation wraps filesystem failures**: `inject.make_variant()` now converts copy/write `OSError` and `shutil.Error` into `InjectionError` with the target path while still removing partial output; `rewrite_variant_assertions()` handles a missing/null case name. Added tests.
- **Runtime refresh no-throw hardening**: `repair._refresh_runtime_evidence()` now catches non-`OSError` archive serialization/write failures too and reports `refreshed: false` with the exception type. Added test.
- **Encrypted/unsupported ZIP members degrade cleanly**: `xlsx_reader` converts encrypted or unsupported-compression `RuntimeError` / `NotImplementedError` into readable `ValueError`; `inspect_gerber()` treats them like corrupt archives (`magic_ok=false`). Added tests.
- **Doctor tolerates unreadable case entries**: `_probe_cases()` skips a case whose directory/file checks raise `OSError` instead of aborting the whole health scan.

## [0.9.51] — 2026-12-21

### Fixed

- **Guard against oversized XML members in BOM/CPL workbooks**: `xlsx_reader` now checks the declared uncompressed size of `sharedStrings.xml` and `sheet1.xml` (64 MiB cap) before reading, rejecting decompression-bomb style workbooks with a readable `ValueError`. Added regression test.

## [0.9.50] — 2026-12-21

### Improved

- **Tolerant JSON extraction from model prose**: `extract_json()` keeps the fast first-`{`-to-last-`}` path but now falls back to `JSONDecoder.raw_decode` scanning when prose contains stray braces or multiple candidate objects, returning the first valid JSON object instead of retrying. Added tests.
- **Tolerant reviewer-response parsing**: `parse_review()` now scans candidate JSON objects with `JSONDecoder.raw_decode` when prose contains stray braces before the real verdict object, and rejects non-string responses with `ReviewParseError` instead of `AttributeError`. Added tests.

## [0.9.49] — 2026-12-21

### Improved

- **Report commands preflight output paths before evaluating**: `run`, `diff`, `gate`, and `suggest` now validate their `--json` / `--md` / `--html` / `--sarif` / `--junit` targets up front and fail fast with exit code 2 on an invalid path instead of doing the work first. Added CLI regression tests.

## [0.9.48] — 2026-12-21

### Improved

- **Local study commands preflight output paths before running**: `inject`, `quality`, and `repair` now validate `--json` / `--md` output targets up front, so an invalid path fails fast with code 2 instead of after running the whole injection/quality/regression study. Added CLI regression tests.

## [0.9.47] — 2026-12-20

### Fixed

- **Runtime evidence refresh never raises from capture/archive failures**: `_refresh_runtime_evidence()` now catches unexpected capture exceptions and archive write `OSError`s and returns `refreshed: false` with a descriptive reason, keeping the repair regression alive. Added regression test.

## [0.9.46] — 2026-12-20

### Fixed

- **Generation audit tolerates malformed optional `nets` fields**: `audit_assertion_coverage()` now only iterates `params.nets` when it is a list, so a model returning a number for an untyped optional field cannot crash the audit with `TypeError`. Also `extract_json()` and `generate_assertions()` now raise `GenerationError` on non-string model output / intent instead of `TypeError`/`AttributeError`. Added regression tests.

## [0.9.45] — 2026-12-20

### Fixed

- **Variant injection wraps filesystem errors as `InjectionError`**: unreadable output/source directories, failed cleanup of a previously generated variant, and failed output directory creation now surface with clear path-specific messages; a failed variant population still cleans up its partial directory. Added regression tests.

## [0.9.44] — 2026-12-20

### Fixed

- **Runtime evidence capture tolerates unreadable project directories**: `collect()` now returns an `available=false` evidence record with the folder and OS error when listing the project directory raises `OSError`, instead of aborting the whole capture. Added regression test.

## [0.9.43] — 2026-12-20

### Fixed

- **Runtime evidence refresh honors its no-throw contract**: an unreadable `<case>/project` directory during repair verification now returns `refreshed: false` with the folder and OS error in `reason` instead of letting `OSError` abort the repair regression. Added regression test.

## [0.9.42] — 2026-12-20

### Fixed

- **Format pre-check directory traversal errors**: an `OSError` while walking the project tree for source documents is now reported as a readable `ValueError` with the project folder and OS details, instead of a raw unhandled exception. Added regression test.

## [0.9.41] — 2026-12-20

### Fixed

- **Post-write repair scan failure returns a blocked result**: after a live Source API patch, an `OSError` from locating the copied `.eprj3` now yields a structured `blocked` result with the original source immutability flag, instead of escaping and losing the audit result. Added regression test.

## [0.9.40] — 2026-12-20

### Fixed

- **Full `/chat/completions` base URLs are normalized**: gateways often advertise the complete endpoint URL (as pasted in API docs). `resolve_config` / `doctor` now strip a trailing `/chat/completions` and slashes before `chat()` appends its own path, avoiding duplicated `/chat/completions/chat/completions` requests. Added regression test.

## [0.9.39] — 2026-12-20

### Fixed

- **Handoff snapshot read/traverse errors carry context**: `_snapshot_manifest` wraps `OSError` when walking the project tree or hashing a file with a readable `ValueError` naming the directory/file instead of leaking a raw platform error into `gate.json`.
- **Watcher reports unreadable inbox clearly**: `watch_handoffs` converts `inbox.iterdir()` `OSError` into a readable `ValueError` instead of terminating the watch loop with an unexplained traceback. Added regression tests.

## [0.9.38] — 2026-12-20

### Fixed

- **Generate validates outputs before spending model calls**: `generate` now checks `--out` existence (`--force` required to overwrite) and preflights `--out`, `--coverage-json`, `--coverage-md` and `--record` before invoking the model. Previously an existing output file was rejected only after generation finished. Added regression test asserting zero calls on invalid targets.

## [0.9.37] — 2026-12-20

### Fixed

- **MCP server rejects non-object `params` without crashing**: `handle_message` previously called `params.get(...)` on a list/string and killed the stdio loop. It now returns JSON-RPC `-32602` for invalid params while still ignoring notifications with no `id`.
- **MCP `list_cases` reports unreadable roots cleanly**: an `OSError` from `os.listdir` becomes a readable `isError` result instead of escaping the handler. Added regression tests.

## [0.9.36] — 2026-12-20

### Fixed

- **Probe output path is validated before any API call**: `probe-reviewers --json` now uses the same output-target preflight as `crosscheck`, so an invalid path returns exit code 2 without spending model calls. Expanded the regression test to assert zero calls.
- **XLSX reader rejects absurd column references**: `evidence.xlsx_reader.read_xlsx_rows` now rejects cell references beyond Excel's 16384-column limit with a clear `ValueError`, preventing huge allocations from malformed BOM/CPL workbooks. Added regression test.

## [0.9.35] — 2026-12-20

### Fixed

- **Crosscheck validates output targets before paid model calls**: `crosscheck --json/--md/--record` now preflights each output path (existing directory, uncreatable or unwritable parent) before invoking any reviewer, returns exit code 2 with a readable error, and wraps unexpected write-time `OSError`s cleanly. This avoids spending API calls only to lose the archived report. Added regression test.

## [0.9.34] — 2026-12-20

### Fixed

- **Nominal value parser tolerates non-string input**: `evidence.nominal.nominal_si` now returns `None` for `None`, numbers or empty strings instead of raising `AttributeError`, and guards `Decimal` conversion against invalid values.
- **Probe record write failure returns a clean CLI error**: `probe-reviewers --json` now catches `OSError` when the output path cannot be written (e.g. points at a directory), prints a readable error and exits 2 instead of crashing with a traceback. Added regression tests.

## [0.9.33] — 2026-12-20

### Fixed

- **Baseline fixture lookup wraps unreadable directories**: `baseline._find_one` converts `os.listdir` `OSError` into `BaselineError("案例目录不可读: ...")` instead of leaking a raw permission/platform error. Added regression test.
- **LLM provider transport handling tolerates bad retry input and reports URL timeouts clearly**: `llm.provider.chat` falls back to the default retry count when `transport_retries` is not an integer, and `URLError` wrapping a `TimeoutError` now raises the same readable `模型调用超时（...s）` error as a direct timeout. Added regression tests.

## [0.9.32] — 2026-12-20

### Fixed

- **PCB parsing safely degrades malformed numeric fields**: `evidence/pcb.py` now centralizes tolerant `_safe_float`/`_safe_int`/`_finite_number` helpers and uses them for component positions/angles/layers, pad geometry and rotation, track geometry, and via dimensions. Invalid types or `NaN`/`Inf` values fall back to defaults instead of raising during `load_pcb`, while `source_geometry_known`/`source_position_known` become `False` so downstream assertions degrade conservatively. Non-dict `defaultPad`/`hole` payloads no longer cause attribute errors.
- **PCB polygon paths and polygon pad extents ignore non-finite coordinates**: `_parse_path` and `_polygon_pad_extent` reject booleans, `NaN`, and `Inf` numbers so poisoned coordinates cannot enter geometry checks or pad dimensions. Added regression tests covering malformed paths and a synthetic board with invalid numeric fields.

## [0.9.31] — 2026-12-20

### Fixed

- **Probe preflight rendering tolerates malformed reports**: `llm.preflight.render_probe_text` now handles non-dict reports, non-list/malformed `results` entries, non-list `quota_exhausted`, and non-string `reply`/`error` values without crashing while keeping the normal summary format. Added regression tests.
- **Quality evaluation names missing control variant directory**: `quality.evaluate_set` now raises a clear `ValueError("缺陷集缺少对照组目录...")` when the control layer exists but its variant directory is absent, instead of leaking `KeyError`. Added regression test.
- **Confirmation gate normalizes confirm-id input safely**: `repair_source.validate_confirmed_proposals` accepts a single string as one proposal ID and skips non-string items instead of raising `AttributeError` on `.strip()`. Added regression test.

## [0.9.30] — 2026-12-20

### Fixed

- **LLM assertion validation treats null fields as missing and rejects null required params**: `llm.generate.validate_assertions` now normalizes JSON `null` in `id`/`kind`/`description` to empty strings instead of literal `"None"`, and `_check_required_params` rejects required params whose value is `None` instead of counting the key as present. `audit_assertion_coverage` ignores non-list `assertions` and treats `intent=None` as empty instead of raising `TypeError`. Added regression tests.
- **Handoff previous-report lookup tolerates unreadable job directories**: `handoff._find_previous_report` returns `None` when listing sibling jobs raises `OSError`, so incremental lookup falls back cleanly. Added regression test.
- **Format project validation reports missing/unreadable directories as `ValueError`**: `evidence.format_check.validate_project` raises path-contextual `ValueError` when the project folder does not exist or cannot be listed, matching other evidence loaders. Added regression tests.
- **Live source patch handles unreadable copy directory**: `repair_source._execute_live_source_patch` returns a blocked reason instead of letting `OSError` escape from `_find_eprj`. Added regression test.

## [0.9.29] — 2026-12-20

### Fixed

- **Assertion model validates shape and normalizes null fields**: `Assertion.from_dict` now rejects non-mapping definitions and non-object `params` with descriptive `ValueError`s, and converts JSON `null` in `id`/`kind`/`description`/`source` to empty strings instead of literal `"None"`. Added regression tests.
- **Engine assertion loading wraps read errors and normalizes project metadata**: `engine.load_assertions` converts unreadable/non-UTF-8/bad-JSON assertion files into `ValueError("断言集不可读或不是合法 JSON: ...")` (missing files stay `FileNotFoundError`); `build_context` treats `null` project paths as empty instead of resolving a literal `"None"` path; `run_case` falls back to the case directory name when `case` is null. Added regression tests.
- **Repair netlist lookup wraps directory listing failures**: `repair._netlist_path` converts `os.listdir` `OSError` into `RepairError("导出目录不可读: ...")`, matching its other error paths. Added regression test.
- **Failed variant generation cleans up partial directories**: `inject.make_variant` now delegates population to `_populate_variant` and removes the newly created destination directory on any validation/apply/verify failure, so no marked half-built variant is left behind for later runs to mistake for a valid one. Added regression test.

## [0.9.28] — 2026-12-20

### Fixed

- **Netlist null fields normalize to empty strings instead of literal `"None"`**: `evidence/netlist._prop` and `parse_netlist` now treat JSON `null` in `version`, `projectId`, component props, and pin `number`/`name`/`net` as empty (pin number falls back to its map key), so null fields cannot masquerade as real designators, values, or nets. Added regression test.
- **Schematic parsing skips non-finite geometry and wraps unreadable directories**: `parse_schematic` drops components whose `x`/`y`/`rotation` is NaN or infinite instead of letting them poison layout and distance checks; `load_schematic` wraps `os.listdir` `OSError` into `SchematicParseError("原理图目录不可读: ...")`. Added regression tests.
- **Corrupt Gerber archives degrade gracefully**: `evidence/production.inspect_gerber` catches `OSError`/`EOFError` alongside `BadZipFile`, returning `magic_ok=False` with empty entries instead of aborting the audit. Added regression test.
- **Report loader wraps read/decode/JSON errors with path context**: `diff.load_report` converts non-encoding/parse failures into `ValueError("报告不可读或不是合法 JSON: ...")` while keeping missing files as `FileNotFoundError`, matching the rest of the evidence loaders. Added regression test.

## [0.9.27] — 2026-12-20

### Fixed

- **Repair regression keeps a custom assertion file consistent before/after**: extracted `inject.rewrite_variant_assertions` from `make_variant`; `repair.run_repair_study` now rewrites an external/custom assertion set into the repaired copy before the after-run, instead of silently evaluating the repaired copy with the case's default `assertions.json`. Regression comparison now uses the same assertion set on both sides. Added regression test.
- **PCB reader wraps file and UTF-8 decoding errors with path context**: `evidence/pcb._read_records` catches `OSError` / `UnicodeDecodeError` and raises `ValueError("PCB 文件不可读或不是合法 UTF-8: ...")`, so malformed encodings produce an auditable error instead of a bare codec exception. Added regression test.
## [0.9.26] — 2026-12-20

### Fixed

- **Runtime CLI helpers tolerate decode failures and malformed error payloads**: `evidence/runtime._run` now catches `UnicodeError` alongside `OSError` so undecodable CLI stdout returns an explicit failure instead of crashing; `_invoke` normalizes non-object `error` values (string/list/null) into readable text and keeps `{code, message}` formatting for object errors. Added regression tests.
- **Handoff validates production netlist input and records optional artifact failures**: `_project_netlist` rejects non-object `production` / `sch` shapes and non-dict `errors` values with clear `ValueError` messages; `run_handoff` now writes `repair_proposals_error` / `report_html_error` into `gate.json` when optional proposal generation or HTML rendering fails instead of silently omitting the artifacts. Added regression tests.
- **Quality study validates output scope and control group before generating variants**: `run_quality` rejects a `work_dir` that equals, is inside, or contains the source case directory, and rejects defect selections without a `control` defect before creating any variant directories. Added regression tests confirming no files are created on failure.
- **Doctor case scan tolerates per-case glob failures**: `_probe_cases` catches `OSError` from per-case `.eprj3` / runtime scans and reports the flags as false instead of aborting the whole doctor diagnosis. Added regression test.

## [0.9.25] — 2026-12-20

### Fixed

- **Live Source API repair no longer deletes pre-existing `source-repair-copy`**: `repair_source.apply_confirmed_via_source_api` stopped unconditionally calling `shutil.rmtree(copy_dir)` before `make_variant`. It now relies on the variant marker check, so a non-empty user directory named `source-repair-copy` inside the work directory is refused and preserved instead of being silently removed. Added regression test.
- **Baseline variant cleanup only removes tool-generated directories**: `baseline.build_variant_digests` previously deleted `variant-<id>` on any exception when `keep=False`, which would also delete a pre-existing external directory that `make_variant` had just refused to overwrite. Cleanup now requires `inject.is_generated_variant_dir` (new public read-only wrapper around the marker/legacy check), preserving external directories while still cleaning partial generated variants. Added regression test.
- **Doctor probes tolerate malformed CLI JSON and unreadable case directories**: `_probe_lceda_cli` reports non-object JSON payloads as `doctor_ok=False` with an explicit `doctor_error` instead of an `AttributeError`; `_probe_cases` returns an empty list when the case root cannot be listed (`OSError`) instead of aborting `doctor`. Added regression tests.

## [0.9.24] — 2026-12-20

### Fixed

- **Variant generation no longer deletes arbitrary existing directories**: `inject.make_variant` now writes an `.assertboard-variant.json` marker and, when the destination already exists, only overwrites it if it is empty or recognized as a previously generated variant (marker matching the same defect, or legacy `assertions.json` case ending in `+<defect_id>` with an `export/` directory). Non-empty user directories and variants belonging to another defect are refused with `InjectionError`, preserving their contents. Added regression tests for refusal and safe re-generation.
- **Quality assertion-set loader reports unreadable input clearly**: `quality._load_assertion_set` wraps `OSError`/`UnicodeDecodeError`/`JSONDecodeError` into `ValueError("断言集不可读或不是合法 JSON: ...")` while keeping missing files as `FileNotFoundError`. Added regression tests for bad JSON and non-UTF-8 files.
- **Template suggestion validates `modules` argument type**: `templates.suggest_for_context` rejects a bare string or non-list `modules` value and non-string module entries with clear `ValueError` messages instead of iterating characters or failing on `join`. Extended existing test.
- **Baseline rescore validates archived study structure**: `baseline.rescore_study` now raises descriptive `BaselineError` when the study is not an object or `variants`/`model_results`/`findings` have wrong shapes, rather than crashing with `AttributeError`. Added regression tests.

## [0.9.23] — 2026-12-20

### Fixed

- **Single-model baseline survives malformed model responses**: `run_single_model_baseline` now reads `content`/`usage` defensively inside the per-call try block, normalizes non-string content and non-dict usage, and records malformed response objects (`None` or attribute errors) as per-model errors instead of aborting the entire baseline run. Added regression tests.
- **Manual review pack refuses source-case overlap**: `prepare_manual_pack` now rejects an `out_dir` or `work_dir` that equals, is inside, or contains the source case directory before creating anything, preventing blind-pack files from being written into the source case. Added regression tests.
- **Schematic record errors are classified correctly**: `evidence/schematic.py` counts non-object JSON heads as `bad_head` (previously `bad_body`) and wraps unreadable/non-UTF-8 schematic files in `SchematicParseError` with the path. Added regression tests.
- **Coverage audit tolerates non-object documents**: `llm/generate.py::audit_assertion_coverage` returns no warnings for a list/string/number/null document instead of crashing; `repair_source.py` also replaces the string-prefix containment check for assertion files with resolved `Path.relative_to`, making in-case relocation robust to path normalization.

## [0.9.22] — 2026-12-20

### Fixed

- **PCB record reader rejects non-object JSON without crashing**: `evidence/pcb.py::_read_records` now counts lines whose head or body parses to a JSON array/string/number as `bad_head` / `bad_body` instead of letting `list.get` raise `AttributeError` in document splitting or board parsing. Added a regression test alongside the existing integrity cases.
- **XLSX reader tolerates malformed cells and reports bad archives clearly**: `evidence/xlsx_reader.py` turns non-numeric shared-string indexes into an empty cell instead of raising `ValueError` mid-parse, and wraps non-zip files, missing worksheet entries and broken XML into descriptive `ValueError` messages with the file path (missing files still raise `FileNotFoundError`). Added regression tests for malformed shared-string indexes, non-zip input, missing sheets and invalid XML.
- **Live Source API repair validates CLI JSON shapes**: `repair_source.py::_execute_live_source_patch` now treats non-object doctor/open/invoke/session-close payloads as blocked steps instead of calling `.get` on lists/strings, normalizes non-list `errors` / `missing` values before joining them, and requires `consistentAfter` / `persistAfter` to be objects before reading `ok`. Added regression tests with malformed runner payloads.
- **Assertion validator handles non-object documents**: `llm/generate.py::validate_assertions` returns a clear schema error when the top-level document is a list/string/number/null instead of raising `AttributeError`. Added a regression test.

## [0.9.21] — 2026-12-20

### Fixed

- **Model provider parser hardened against malformed gateway responses**: `llm/provider.py` now extracts non-stream response parsing into `_parse_chat_json`, returning clear `LLMError` instead of `AttributeError`/`UnicodeDecodeError` when the endpoint returns a non-object top level, non-list `choices`, non-object `choices[0]`/`message`, or non-UTF-8 bytes; non-object `usage`/`model` degrade safely. SSE frames with non-object JSON, non-list `choices`, non-object choice objects or non-object `delta` are skipped instead of aborting the whole stream. Truncation diagnostics also tolerate non-object usage details. Added regression tests covering malformed non-stream bodies and SSE frames.
- **Reviewer preflight survives malformed per-reviewer results**: `llm/preflight.py` normalizes non-string `content`/`model`/`finish_reason`, invalid `elapsed_ms` and non-dict `usage`, and catches malformed result objects so one broken reviewer cannot abort probing the rest. Added regression tests.
- **Netlist parser validates structure with field-level errors**: `evidence/netlist.py` now raises descriptive `ValueError` when the top level, `components`, component entries, `props`, `pinInfoMap` or pin entries have wrong JSON types, and wraps read/decode/JSON errors with the netlist path. Engine degradation to netlist-dependent `ERROR` is unchanged. Added regression tests for malformed shapes and non-UTF-8 files.
- **Crosscheck CLI reports unreadable fixture paths cleanly**: a directory or unreadable `--responses` path now exits with code 2 and an explicit message instead of relying on the generic top-level handler. Added a regression test.

## [0.9.20] — 2026-12-20

### Fixed

- **Crosscheck resume now binds to the exact per-item prompt context**: each study item records `messages_sha256` (the full system+user messages actually sent to reviewers). `--resume` no longer reuses a prior review when only the assertion spec hash matches but non-blind engine verdict/evidence/note or blind intent excerpt changed; legacy study files without the hash are treated as stale rather than reused. `resume` reports `stale_context_skipped`. Added regression tests for changed evidence and legacy records.
- **Design-proposal merging preserves distinct locations/designators**: `_merge_design_proposals` now deduplicates `location` and `designator` tokens by exact split values instead of substring checks, so `"U1"` is no longer dropped when `"U10"` is already present. Added a regression test.
- **Confirmed repair rejects overlapping work directories**: `apply_confirmed_via_source_api` now fails before reading or writing when `work_dir` equals, is inside, or contains the source case directory. Added a regression test verifying the source hash and no directory creation.
- **Doctor tolerates legacy non-object `client` field**: `_probe_lceda_cli` no longer crashes when `lceda-pro doctor` returns `"client"` as a string; it falls back to other version fields. Added a regression test.

## [0.9.19] — 2026-12-20

### Fixed

- **Variant output can no longer overlap the source case**: `make_variant` now rejects a destination equal to, inside, or containing the source directory before calling `rmtree`, preventing accidental deletion of the source case when `inject`/`quality`/`repair` receive a bad output path. Added a regression test covering same-dir, parent-dir and nested destination cases.
- **Manual blind-review pack generation refuses to overwrite existing files**: `prepare_manual_pack` now errors when the output directory is non-empty or is a file, so re-running pack generation cannot silently erase filled `findings.json` forms. Added a regression test verifying the existing review file is preserved.
- **Intent coverage reports clear file errors**: non-UTF-8 or unreadable `intent.md` and assertion-set files now raise contextual `ValueError` messages ("设计意图文件不可读" / "断言集不可读或不是合法 JSON") instead of raw codec/JSON errors, with CLI returning exit code 2. Added a regression test for both files.
- **Runtime archive loading handles unreadable project directories**: `load_archived` catches `OSError` from `os.listdir(project_dir)` and returns unavailable runtime evidence instead of propagating an exception. Added a regression test via mocked permission failure.
- **Markdown diff rendering tolerates legacy report metadata**: `render_diff_markdown` accepts missing or non-object `release` fields, and escapes `|` and newlines in table cells so report metadata cannot break the generated Markdown table. Added a regression test.

## [0.9.18] — 2026-12-20

### Fixed

- **Manual baseline key labels are constrained to single path components**: `score_manual_pack` now rejects labels containing `/`, `\\`, NUL, `.`/`..` or otherwise resolving outside the label name, preventing a malformed key file from reading `findings.json` outside the blind-review pack. Expanded the malformed-key regression test with traversal labels (1212 tests total).

## [0.9.17] — 2026-12-20

### Fixed

- **Structurally malformed runtime archives are treated as unavailable**: `load_archived` now rejects non-object JSON and catches `AttributeError`/`TypeError`/`ValueError` from `RuntimeEvidence.from_dict` (e.g. non-object `project_files` or unexpected `steps` keys), returning the standard unavailable evidence instead of propagating exceptions. Added a regression test over three malformed archive shapes (1212 tests total).

## [0.9.16] — 2026-12-20

### Fixed

- **Non-UTF-8 runtime evidence archives degrade cleanly**: `load_archived` now catches `UnicodeDecodeError` and returns an unavailable `RuntimeEvidence` with the standard "归档证据不可读" reason instead of propagating an exception that turned runtime assertions into `ERROR` and blocked `auto` mode fallback. Added a regression test (1211 tests total).

## [0.9.15] — 2026-12-20

### Fixed

- **Non-UTF-8 format-validation archives degrade cleanly**: `load_validation_archive` now catches `UnicodeDecodeError` and returns `None` as documented, so a corrupted archive falls back to live CLI or `UNVERIFIABLE` instead of surfacing as an assertion evaluation `ERROR`. Added a regression test covering direct loading and the offline evaluator path (1210 tests total).

## [0.9.14] — 2026-12-20

### Fixed

- **HTML report inline handlers no longer break on quotes/newlines**: all dynamic `onclick` arguments (`focusAssertion` for assertion/proposal IDs and `highlightNet` for net names) are now JSON-encoded and HTML-attribute-escaped, preventing malformed reports or script injection when IDs/nets contain quotes, backslashes or control characters. Added a regression test with quote/payload/newline inputs (1209 tests total).

## [0.9.13] — 2026-12-20

### Fixed

- **JUnit XML strips characters illegal in XML 1.0**: `report_to_junit` and `junit_for_diff` now sanitize control characters and lone surrogates in case names, assertion IDs, descriptions, evidence and notes before escaping, so reports whose evidence contains raw bytes/ANSI codes remain parseable by CI report consumers. Added a regression test covering both single-report and diff JUnit output (1208 tests total).

## [0.9.12] — 2026-12-20

### Fixed

- **Handoff always writes `gate.json` even on unexpected exceptions**: `run_handoff` now catches any `Exception` during snapshot/capture/evaluation and records a blocked gate, preventing a half-written job directory without `gate.json` from stalling `watch_handoffs` (which skips existing job directories). Added 1 regression test with an injected `KeyError` (1207 tests total).

## [0.9.11] — 2026-12-20

### Fixed

- **Baseline signature matching no longer matches designator substrings**: `match_signature` now requires a whole alphanumeric token for each designator (e.g. signature `R8` no longer matches `R80` / `R8A` in reviewer text), while still accepting adjacency to Chinese text or punctuation. Reduces false-positive detection scoring in single-model baseline reports. Added 1 regression test (1206 tests total).

## [0.9.10] — 2026-12-20

### Fixed

- **`quality.run_quality` rejects empty assertion-set maps and unknown defect IDs before building variants**: an empty `assertion_sets` dict previously produced an empty study with no error; unknown `defect_ids` previously fell through to a misleading missing-control error or empty study. Both now raise clear `ValueError`s up front, leaving the work directory untouched. Added 2 regression tests (1205 tests total).

## [0.9.9] — 2026-12-20

### Fixed

- **`inject.run_study` rejects unknown defect IDs instead of returning an empty study**: when given IDs outside the target case's defect pool, it now raises `InjectionError` listing valid IDs for that case, before running the baseline and before writing any files. This closes a vacuous-success path for library callers (CLI/MCP already validated). Added 1 regression test (1203 tests total).

## [0.9.8] — 2026-12-20

### Fixed

- **Malformed runtime metadata in `project` no longer crashes `build_context`**: non-object `project.upstream` now degrades to `{}` and non-list `project.production_detail_prefixes` degrades to `[]`, consistent with the runtime command's defensive parsing, instead of raising `TypeError`/`ValueError` while constructing the evaluation context. Added 1 regression test (1202 tests total).

## [0.9.7] — 2026-12-20

### Fixed

- **Empty reviewer list can no longer pass API preflight vacuously**: `probe_reviewers([])` previously returned `ok: true` / READY with 0 probed reviewers. It now raises `ValueError("至少需要 1 个复核员进行 API 预检...")`. Added 1 regression test (1201 tests total).

## [0.9.6] — 2026-12-20

### Fixed

- **Explicit empty module selection in `suggest_for_context` no longer falls back to auto-detection**: passing `modules=[]` now means "select no modules" and returns empty `selected_modules` / `candidates`, instead of treating the empty list as `None` and silently auto-selecting detected modules. Added assertions to the existing suggest test (1200 tests total).

## [0.9.5] — 2026-12-20

### Fixed

- **MCP `run_defect_injection` validates defect IDs against the target case's defect pool**: previously it checked IDs against the global `DEFECTS` list (case 1 only), rejecting valid case-specific IDs such as `E01` for `i2c-pullup-min` and listing the wrong available set. It now uses `defects_for(case_dir)`, matching the CLI behavior. Added 1 regression test (1200 tests total).

## [0.9.4] — 2026-12-20

### Fixed

- **MCP `audit_assertions` reports unreadable default `intent.md` cleanly**: reading the case default intent file now catches `OSError` and `UnicodeDecodeError`, returning a clear `设计意图文件不可读` tool error instead of leaking a raw exception through the MCP dispatcher. Added 1 regression test (1199 tests total).

## [0.9.3] — 2026-12-20

### Fixed

- **Non-UTF-8 intent.md no longer crashes crosscheck excerpt extraction**: `crosscheck.extract_intent_excerpt` now treats `UnicodeDecodeError` like an unreadable file and returns an empty excerpt. Added 1 regression test (1198 tests total).

## [0.9.2] — 2026-12-20

### Fixed

- **Baseline intent reading wraps errors and fails early**: added `baseline._read_intent_text` used by both single-model baseline and manual pack preparation; missing/unreadable/non-UTF-8 `intent.md` now raises `BaselineError("设计意图文件不可读: ...")`. Manual pack preparation also reads intent before creating the output directory/variants, avoiding partial output directories on failure. Added 1 regression test (1197 tests total).

## [0.9.1] — 2026-12-20

### Fixed

- **Quality evaluation validates all assertion sets before variant generation**: `quality.run_quality` now pre-validates every input assertion set, so malformed sets fail immediately instead of after generating all defect variants and leaving useless work directories. Added 1 regression test (1196 tests total).

## [0.9.0] — 2026-12-20

### Fixed

- **`generate` reports unreadable netlists cleanly**: `_cmd_generate` now wraps `load_netlist` in a `try/except`, printing `错误: 网表不可读: ...` and returning exit code 2 instead of leaking a Python traceback on malformed JSON or non-object netlist input. Added 1 regression test (1195 tests total).

## [0.8.9] — 2026-12-20

### Fixed

- **Baseline signature/key file errors wrapped**: `baseline.load_signatures` and `score_manual_pack` now convert file read, encoding and JSON decode failures into clear `BaselineError` messages (`签名文件不可读` / `盲评 key 不可读`) instead of leaking `FileNotFoundError`/`JSONDecodeError`. Added 1 regression test (1194 tests total).

## [0.8.8] — 2026-12-20

### Fixed

- **Repair netlist reads wrap I/O and JSON errors**: `repair.apply_to_copy` now loads the copy's netlist through `_read_netlist_json`, converting `OSError`/`UnicodeDecodeError`/`JSONDecodeError` into a clear `RepairError("网表不可读: ...")` instead of leaking `InjectionError`/`JSONDecodeError`. Added 1 regression test (1193 tests total).

## [0.8.7] — 2026-12-20

### Fixed

- **Variant apply exceptions wrapped as InjectionError**: `inject.make_variant` now catches exceptions raised by a defect's `apply` callback (e.g. malformed netlist shapes) and re-raises them as `InjectionError` with original exception type/message, instead of leaking `KeyError`/`AttributeError`. Added 1 regression test (1192 tests total).

## [0.8.6] — 2026-12-20

### Fixed

- **Assertion loader validates optional `project` object**: `engine.load_assertions` now rejects a non-object top-level `project` (e.g. string) with a clear `ValueError`, preventing `AttributeError` later in `build_context`/`run_case` when resolving project paths. Extended the bad-shape regression cases (1191 tests total).

## [0.8.5] — 2026-12-20

### Fixed

- **Baseline signatures validate element types**: `baseline.load_signatures` now requires non-empty string `case`, all `keywords_any` entries to be non-empty strings, and optional `designators` to be a list of non-empty strings; previously malformed elements were silently stringified and could distort matching. Extended malformed-shape regression payloads (1191 tests total).

## [0.8.4] — 2026-12-20

### Fixed

- **Variant verification exceptions wrapped as InjectionError**: `inject.make_variant` now catches exceptions raised by a defect's `verify` callback (e.g. malformed netlist shapes) and re-raises them as `InjectionError` with the original exception type/message, instead of leaking `AttributeError`/`ValueError`. Added 1 regression test (1191 tests total).

## [0.8.3] — 2026-12-20

### Fixed

- **Repair netlist lookup validates shape**: `repair._find_comp` now rejects non-object top-level, non-object `components`, non-object component entries and non-object `props` with clear `RepairError` messages instead of `AttributeError`/`TypeError`. Added 1 regression test covering all four shapes (1190 tests total).

## [0.8.2] — 2026-12-20

### Fixed

- **Variant builder validates case assertion sets**: `inject.make_variant` now validates the source `assertions.json` via `load_assertions` and checks `project` is an object before rewriting paths, raising a clear `InjectionError` instead of `AttributeError`/`JSONDecodeError`. Added 2 regression tests (1189 tests total).

## [0.8.1] — 2026-12-20

### Fixed

- **Runtime project metadata reading tolerates malformed shapes**: `_cmd_runtime` now loads `project` metadata via `_runtime_project_meta`, warning and ignoring non-object top-level/project values instead of crashing at `meta_project.get(...)`; non-object `upstream` and non-list `production_detail_prefixes` also degrade safely. Added 2 regression tests (1187 tests total).

## [0.8.0] — 2026-12-20

### Fixed

- **PCB injector tolerates non-object JSON lines**: `inject._rewrite_pcb` now skips lines whose head or body is valid JSON but not an object (arrays, strings, scalars) instead of raising `AttributeError`; such lines are preserved verbatim. Added 1 regression test (1185 tests total).

## [0.7.99] — 2026-12-20

### Fixed

- **Quality evaluation rejects malformed assertion sets cleanly**: `quality._load_assertion_set` validates the top-level object, `project` object shape, and delegates to `engine.load_assertions`; `evaluate_set`/`_prepare_assertion_file` now raise a readable `ValueError` instead of `AttributeError`/`TypeError` on malformed input. Added 2 regression tests (1184 tests total).

## [0.7.98] — 2026-12-20

### Fixed

- **Assertion loader rejects non-string IDs and non-object params**: `engine.load_assertions` now requires `assertions[i].id` to be a JSON string (numeric IDs are no longer silently coerced to `"123"`) and `params` to be an object when present (lists/strings/scalars rejected with a readable `ValueError`). Extended the existing bad-shape test cases (1182 tests total).

## [0.7.97] — 2026-12-20

### Fixed

- **Manual blind scoring tolerates malformed findings files**: `score_manual_pack` now catches unreadable or invalid JSON in a reviewer's `findings.json`, records the label as unfilled with a parse error, and continues scoring the remaining forms instead of aborting the whole baseline. Added 1 regression test (1182 tests total).

## [0.7.96] — 2026-12-20

### Fixed

- **Crosscheck fixture shapes are validated before use**: `run_crosscheck` rejects non-object fixture roots and non-object per-assertion entries with `CrosscheckError`, so malformed fixture JSON (e.g. `{"B1-3": "oops"}`) exits 2 with a readable error instead of raising `AttributeError`. Added 2 regression tests (1181 tests total).

## [0.7.95] — 2026-12-20

### Fixed

- **Baseline signature and blind-key loaders validate shapes**: `load_signatures` rejects non-object top-level JSON and non-object `injected`/`known_real` groups with `BaselineError` instead of raising `TypeError`/`AttributeError`; `score_manual_pack` rejects non-object/empty key files and non-string defect IDs. Added 2 regression tests (1179 tests total).

## [0.7.94] — 2026-12-20

### Fixed

- **MCP `list_cases` validates each case via `load_assertions`**: malformed case files (non-object top-level, missing/non-list `assertions`, empty set, duplicate/empty IDs, non-object entries) now appear as per-case `error` entries instead of crashing the whole listing with `AttributeError`. Added 1 regression test (1177 tests total).

## [0.7.93] — 2026-12-20

### Fixed

- **`intent-coverage` rejects empty or malformed assertion sets**: `intent_coverage.load_assertions` now enforces non-empty lists of object entries with unique non-empty string IDs (and validates `assertions` is a list when using the object form), instead of silently dropping invalid entries and reporting zero-assertion coverage with exit 0. Added 1 regression test (1176 tests total).

## [0.7.92] — 2026-12-20

### Fixed

- **`handoff` auto-baseline skips malformed sibling jobs**: `_find_previous_report` now requires `gate.json` to be a JSON object and validates each candidate `report.json` through `load_report`. A corrupted newer sibling job can no longer crash the current handoff with `AttributeError` or block fallback to an older valid baseline. Added 1 regression test (1175 tests total).

## [0.7.91] — 2026-12-20

### Fixed

- **`doctor --cases-root` no longer reports READY for a missing/invalid path**: explicitly supplied roots that do not exist, are not directories, or are empty now set `cases.root_ok=false`, populate `cases.error`, and force `ok=false` / `DEGRADED` instead of showing "0 个案例（全部合法）". Added 1 regression test (1174 tests total).

## [0.7.90] — 2026-12-20

### Fixed

- **Duplicate result IDs in reports are rejected**: `diff.validate_report` now enforces unique non-empty `results[i].id`. Previously `_index` silently kept only the last duplicate while `release_summary` counted all rows, so tampered or merged reports could pass gates with conflicting verdicts. `gate_report`, `compare_reports`, `report_to_sarif` and `report_to_junit` inherit the guard. Added 1 regression test (1173 tests total).

## [0.7.89] — 2026-12-20

### Fixed

- **Non-UTF-8 input files now fail readably instead of tracebacking**: `cli.main` catches `UnicodeDecodeError` and prints `错误: 文件编码错误（需要 UTF-8）` with exit 2; `crosscheck --responses` additionally reports `夹具文件不是合法 UTF-8`. Covers `generate --intent-file`, fixtures, and other text inputs. Added 1 regression test (1172 tests total).

## [0.7.88] — 2026-12-20

### Fixed

- **`doctor` case health now matches engine assertion validation**: `_probe_cases` delegates to `load_assertions` instead of assuming any parseable JSON is healthy, so empty assertion sets, duplicate IDs, non-object entries and non-object top-level files are reported in `cases.invalid` and make `doctor` return `ok=false` rather than READY. Added 1 regression test (1171 tests total).

## [0.7.87] — 2026-12-20

### Fixed

- **CLI `main` catches unhandled `OSError`**: remaining commands that write outputs outside `run`/`diff`/`gate` (e.g. `suggest --json/--md`) now print a readable `文件操作失败` error to stderr and return exit code 2 instead of a traceback; atomic writers still preserve existing files. Added 1 regression test using `suggest` (1170 tests total).

## [0.7.86] — 2026-12-20

### Fixed

- **`assertboard run` report write failures return exit 2 with a readable error**: `--json` / `--md` / `--html` writes are wrapped in `OSError` handling; the atomic writer preserves any existing output file and the CLI no longer raises a traceback on disk-full or permission errors. Updated the existing run-write-failure regression test to assert exit code 2 + stderr (1169 tests total).

## [0.7.85] — 2026-12-20

### Fixed

- **Defect injector binary/zip rewrites are fully atomic**: `_rewrite_zip_atomic` now uses a unique `mkstemp` temp file, preserves the original file mode, flushes/fsyncs before `os.replace`, and cleans temp files on failure; the two Gerber corruption injectors now go through a new fsync'd `_write_bytes_atomic` helper instead of direct `open(..., "wb")` overwrites. Added 1 test and strengthened the zip-failure test (1169 tests total).

## [0.7.84] — 2026-12-20

### Fixed

- **`diff` / `gate` output write failures return exit 2 with a readable error**: wrapping `--json` / `--md` / `--sarif` / `--junit` writes in `OSError` handling prevents tracebacks on disk-full or permission errors; the atomic writer still preserves any existing output file. Added 1 CLI regression test (1168 tests total).

## [0.7.83] — 2026-12-20

### Fixed

- **Empty/invalid assertion sets blocked at load time**: `load_assertions` now rejects non-object top-level JSON, missing `assertions` list, empty assertion sets, non-object entries, empty IDs and duplicate assertion IDs with readable `ValueError`s. `assertboard run` therefore exits `2` instead of `0` for an empty assertion file, and MCP `run_acceptance` returns a readable error; duplicate IDs can no longer collapse silently in diff indexing.
- **SARIF/JUnit exporters validate input**: `report_to_sarif` and `report_to_junit` now call `validate_report`, so direct API callers cannot turn an unknown verdict into a silently omitted SARIF result or a passing JUnit testcase. Added 3 tests and extended the unknown-verdict test (1167 tests total).

## [0.7.82] — 2026-12-20

### Fixed

- **Unknown verdict values no longer vacuum-pass**: `validate_report` now restricts `results[i].verdict` to `PASS/FAIL/UNVERIFIABLE/ERROR`; `load_report`, `gate_report`, `compare_reports` and MCP baseline validation reject typos such as `MAYBE`/`FIAL` instead of treating them as non-failing entries.
- **`release_summary` defense in depth**: unknown verdicts are collected in `invalid_ids` and force `NO_GO` ("判定值无效"), so a non-empty list of unrecognized verdicts can never be reported as "全部断言通过". Added 1 test (1164 tests total).

## [0.7.81] — 2026-12-20

### Fixed

- **Empty assertion results no longer vacuum-pass gates**: `gate_report` and `compare_reports` now refuse to pass a report whose `results` list is empty (or a new report that is empty), returning a readable rule instead of a contradictory PASS alongside `NO_GO`.
- **Stricter report validation**: `validate_report` now requires every `results[i]` to carry non-empty string `id` and `verdict`; `gate_report` and `compare_reports` validate both reports at entry so malformed dicts passed via API cannot be silently skipped by diff indexing. Added 1 test and strengthened the malformed-report test (1163 tests total).

## [0.7.80] — 2026-12-20

### Fixed

- **Malformed report entries no longer crash diff/gate/MCP**: added `validate_report` requiring every `results[i]` to be an object with string `id`/`verdict` when present; `load_report` and the MCP `run_acceptance --since_report` path now reject bad entries with a readable error instead of raising `AttributeError`. Added 2 tests and extended the MCP baseline test (1162 tests total).

## [0.7.79] — 2026-12-20

### Fixed

- **`format-check --json` atomic overwrite + separated error path**: the JSON report is now written via the shared atomic writer and can overwrite an older report; a write failure returns exit code 2 with a readable stderr message instead of being misreported as a validation `unavailable` status. Added 2 regression tests (1160 tests total).

## [0.7.78] — 2026-12-20

### Fixed

- **Atomic writers preserve existing file permissions**: all atomic text writers now read the target's current mode before `mkstemp` (which defaults to `0600`) and restore it on the temp file before `os.replace`, so regenerating shared docs/reports on POSIX no longer silently tightens their permissions. Added 1 regression test (1158 tests total).

## [0.7.77] — 2026-12-20

### Changed

- **Complete durable atomic-write coverage**: `diff.write_text`, `tools/check_crosscheck_expansion.py`, `tools/merge_expansion_candidates.py` temp writes, and `assertboard.inject` XLSX/Gerber zip rewrites now `flush + fsync` before `os.replace`; zip rewrites also clean up their `.tmp` on failure while preserving the original archive. Added 2 regression tests (1157 tests total).

## [0.7.76] — 2026-12-20

### Changed

- **Durable atomic writes**: all atomic text/JSON writers (`cli`, `handoff`, `repair_source`, runtime evidence, doc sync, coverage ledger, expansion merge/record tools) now `flush` + `os.fsync` the temp file before `os.replace`, so a host crash after rename cannot leave a zero-length or stale report. Added 1 regression test (1155 tests total).

## [0.7.75] — 2026-12-20

### Changed

- **Atomic defect-injection writes**: every file rewrite in `assertboard.inject` (netlist/PCB/XLSX/Gerber/BOM variants and derived `assertions.json`) and `tools/verify_local_cases.py` JSON outputs now write atomically, so an interrupted injection or verification pass cannot leave a half-written variant file. Added 1 regression test (1154 tests total).

## [0.7.74] — 2026-12-20

### Changed

- **Atomic blind-review package and repair/quality artifacts**: baseline blind-review packages (`intent.md`, `README.md`, per-variant `digest.md`/`findings.json`, answer key), quality assertion rewrites, and repaired-copy netlists now write atomically via the shared writer. Added 2 regression tests (1153 tests total).

## [0.7.73] — 2026-12-20

### Changed

- **Atomic Skill helper and benchmark outputs**: `skill/assertboard/scripts/preflight.py` (`--md`/`--html`/`--json`), `repair_preview.py` (`--md`/`--json`), and `tools/run_defect_benchmark.py` (`summary.json`/`README.md`) now write atomically via the shared writer. Added 1 regression test (1151 tests total).

## [0.7.72] — 2026-12-20

### Changed

- **Atomic runtime evidence archives**: runtime audit records, probe scripts, `save_archived`, and official `format validate` archives now write atomically, so interrupted evidence collection cannot leave truncated JSON that would later be mistaken for valid archived evidence. Added 2 regression tests (1150 tests total).

## [0.7.71] — 2026-12-20

### Changed

- **Atomic doc-baseline and coverage-ledger writes**: `tools/sync_doc_numbers.py` and `tools/build_crosscheck_coverage.py` now write baseline JSON, README/doc number updates, and coverage `summary.json` / `README.md` atomically, so an interrupted sync/build cannot leave a truncated doc or ledger. Added 1 regression test (1148 tests total).

## [0.7.70] — 2026-12-20

### Changed

- **Atomic source-repair audit artifacts**: confirmed-repair script (`source-api-patch.js`), `confirmation-audit.json`, and the regenerated copy netlist now use atomic text writes, so interrupted confirmation/audit output cannot truncate an existing audit file. Added 1 regression test (1147 tests total).

## [0.7.69] — 2026-12-20

### Changed

- **Atomic handoff deliverables**: `handoff._write_json` (gate/result/report/proposals JSON) and the handoff `report.md` / `report.html` / `diff.md` writers now use same-directory temp files plus `os.replace`; interrupted handoff output preserves prior files and cleans temp files. Added 1 regression test (1146 tests total).

## [0.7.68] — 2026-12-20

### Fixed

- **Malformed base assertions no longer crash candidate validation**: `check_crosscheck_expansion.validate_candidates` now catches unreadable/invalid-JSON `cases/<case>/assertions.json`, non-object top levels, and non-array `assertions` fields, returning explicit validation errors instead of raising `AttributeError`/`TypeError`. Added 1 regression test (1145 tests total).

## [0.7.67] — 2026-12-19

### Changed

- **All remaining CLI report artifacts are atomic**: `intent-coverage`, `inject`, `quality`, `repair`, and `generate` (`--out`/`--coverage-json`/`--coverage-md`/`--record`) now use the shared atomic text writer, so failed or interrupted writes preserve prior reports and clean temp files. Added 1 regression test (1144 tests total).

## [0.7.66] — 2026-12-19

### Changed

- **Atomic diff/gate CI artifacts**: `diff.write_text` now writes JSON/Markdown/SARIF/JUnit outputs atomically (same-directory temp file + replace), so interrupted `diff`/`gate` writes cannot leave truncated CI artifacts. Added 1 regression test (1143 tests total).

## [0.7.65] — 2026-12-19

### Changed

- **Atomic primary CLI reports**: `assertboard run --json/--md/--html` and `assertboard suggest --json/--md` now use the shared atomic text writer. A failed or interrupted report write preserves the previous report and removes temporary files. Added 1 regression test (1142 tests total).

## [0.7.64] — 2026-12-19

### Changed

- **Two-phase stage-4 staging**: `stage_candidates()` now builds all merged assertion documents in memory before touching the output directory, then atomically writes assertion files followed by `manifest.json` last. A construction failure on any later case leaves an existing staged manifest/assertion files unchanged. Added 1 regression test (1141 tests total).

## [0.7.63] — 2026-12-19

### Fixed

- **Merge temp-file cleanup on validation failure**: `merge_expansion_candidates.py` registered a `.merge.tmp` file only after writing and validating it, so a failure while writing or loading the temp file left a stale `.merge.tmp` in `cases/<case>/`. The temp path is now registered before writing, guaranteeing cleanup while leaving the original `assertions.json` untouched. Added 1 regression test (1140 tests total).

## [0.7.62] — 2026-12-19

### Changed

- **Atomic stage-4 JSON reports**: `check_expansion_records.py --json` and `merge_expansion_candidates.py --json` now write reports through same-directory temp files plus `os.replace`, so interrupted report generation cannot truncate a prior audit report. Added 1 CLI JSON regression test (1139 tests total).

## [0.7.61] — 2026-12-19

### Fixed

- **Refuse staging when offline verification fails**: `check_crosscheck_expansion.py --stage-dir` now checks `summary.all_ok` before writing anything; previously it wrote merged assertions and `manifest.json` even when a candidate failed the offline engine run and only then returned non-zero. Added 1 regression test (1138 tests total).

## [0.7.60] — 2026-12-19

### Fixed

- **Strict boolean blind flag on resume**: `run_crosscheck(..., resume_from=...)` now requires the prior study `blind` field to be a real JSON boolean equal to the current mode; values like `0` or `"false"` that previously coerced via `bool()` and could pass a non-blind resume check are rejected with a clear `CrosscheckError`. Extended the resume malformed-input test (1137 tests total).

## [0.7.59] — 2026-12-19

### Fixed

- **Expansion staging/archive atomic writes and corrupt-archive handling**: `check_crosscheck_expansion.py` now writes staged assertions, `manifest.json` and `verification.json` via same-directory temp files plus `os.replace`, and `--check` reports unreadable or malformed archives with a clear FAIL instead of crashing. Added 1 guard test (1137 tests total).

## [0.7.58] — 2026-12-19

### Changed

- **Atomic CLI evidence outputs**: `probe-reviewers --json`, `crosscheck --json/--md` and `crosscheck --record` now write via a same-directory temporary file plus `os.replace`; a crash or write failure preserves the previous study/record/preflight file instead of truncating it, and temp files are cleaned up on failure. Added 2 atomic-output tests (1136 tests total).

## [0.7.57] — 2026-12-19

### Fixed

- **Resume rejects illegal prior verdicts**: `run_crosscheck(..., resume_from=...)` now refuses to reuse an `ok=true` prior review whose `verdict` is not one of PASS/FAIL/UNVERIFIABLE, raising a clear `CrosscheckError` instead of silently accepting a tampered/invalid verdict into the new study. Extended the resume malformed-input test (1134 tests total).

## [0.7.56] — 2026-12-19

### Fixed

- **Resume-file malformed-shape guards**: `run_crosscheck(..., resume_from=...)` now reports bad encoding/read errors, non-integer `real_model_calls`, non-array `items`/`reviews`, non-object entries, unparsable review fields and missing reviewer names as clear `CrosscheckError` messages instead of crashing or silently skipping malformed prior reviews. Added 1 resume test (1134 tests total).

## [0.7.55] — 2026-12-19

### Security

- **Case-name path traversal guard**: `check_expansion_records.py` and `check_crosscheck_expansion.py` now reject case names containing `/`, `\`, or equal to `.`/`..`, preventing manifest/candidate targets from escaping the `cases/` directory during staging, record verification or merging. Existing guard tests were extended (1133 tests total).

## [0.7.54] — 2026-12-19

### Fixed

- **Defect-benchmark archive validation completeness**: `check_defect_benchmark.py` now validates `summary.case_count`, duplicate/missing/extra case rows in both `cases_summary` and `cases`, requires `results` to be an array of objects, and reports unreadable/non-object archive files cleanly instead of raising `KeyError`/`TypeError` or silently ignoring missing detail cases. Added 1 guard test (1133 tests total).

## [0.7.53] — 2026-12-19

### Changed

- **Expansion candidate schema guards**: `check_crosscheck_expansion.py` now rejects duplicate case targets and malformed entries (non-object target/assertion, non-string or blank case/id/kind/source) during static validation, so bad candidate archives fail with readable errors instead of crashing validation/staging or silently overwriting one staged case with another. Added 1 guard test (1132 tests total).

## [0.7.52] — 2026-12-19

### Fixed

- **Malformed-encoding JSON inputs reported cleanly**: `check_expansion_records.py` and `build_crosscheck_coverage.py` now catch `UnicodeDecodeError`/`OSError` alongside `JSONDecodeError` when reading manifests, staged assertions, preflight archives, live records and coverage ledgers, so binary or truncated files produce explicit validation errors/skips instead of crashing the offline gates. Added 1 guard test (1131 tests total).

## [0.7.51] — 2026-12-19

### Changed

- **Manifest case names and staged-file paths tightened**: `check_expansion_records.py` now requires `targets[].case` and `targets[].assertions_file` to be non-empty strings, rejects `assertions_file` escaping the manifest directory via `..`/absolute paths, and rejects two different cases pointing at the same staged assertions file. Added 1 guard test (1130 tests total).

## [0.7.50] — 2026-12-19

### Changed

- **Strict review-id and spec-fingerprint scope**: `check_expansion_records.py` now requires every entry of `reviewed_ids` to be a string (no implicit integer coercion) and rejects `assertion_specs_sha256` keys outside the manifest candidate set, closing a misbinding gap where stale or unrelated specs could hide alongside valid ones. Added 1 guard test (1129 tests total).

## [0.7.49] — 2026-12-19

### Fixed

- **Coverage-matrix call counting robustness**: `build_crosscheck_coverage.py` now requires `mode=live` and strict boolean `blind=true`, and counts only call entries with non-empty string `assertion_id`/`reviewer`, strict boolean `ok=true`, no `error`/`skipped_reason`/`quota_exhausted`, and a legal verdict. Malformed records (including an unhashable `assertion_id`) can no longer crash the matrix build or be counted as coverage evidence. Added 1 guard test (1128 tests total).

## [0.7.48] — 2026-12-19

### Changed

- **Strict staged-manifest schema guards**: `check_expansion_records.py` now rejects duplicate reviewer identifiers, malformed `vendor/model` reviewer entries with an empty side, non-string or blank `candidate_ids`, and non-string/blank `source_candidates`; duplicate reviewers previously could distort preflight coverage and call-budget totals. Added 1 guard test (1127 tests total).

## [0.7.47] — 2026-12-19

### Added

- **Record-level summary and real-call consistency guards**: `check_expansion_records.py` now requires every live record to carry `summary` (valid `reviewed`, outcome counts summing to `reviewed`, `suspect_flagged` bounds, `escalated <= reviewed`) and an integer `real_model_calls`; each `calls[]` entry must have non-negative integer `attempts` and boolean `reused`, and `real_model_calls` must equal the sum of `attempts` across non-reused calls so resumed studies cannot inflate or under-report real API usage. Added 2 guard tests (1126 tests total).

## [0.7.46] — 2026-12-19

### Changed

- **Merge write-path self-check and file hashes**: `merge_expansion_candidates.py` now serializes planned outputs during dry-run as well and records `sha256_before` / `sha256_after` for every target assertions file. Before atomic replacement, each temp file must match the planned sha256, load successfully through the assertion engine, and preserve the exact assertion ID sequence; after replacement the final file sha256 is re-checked. The idempotence test now locks these hashes (1124 tests total).

## [0.7.45] — 2026-12-19

### Added

- **Staged-candidate freshness guard**: `check_expansion_records.py` now compares each staged candidate definition against `manifest.source_candidates` (the candidate archive used by `--stage-dir`). If a candidate was edited or removed after staging, records are rejected with a re-stage/re-review hint instead of merging stale reviewed candidates. Added 1 guard test (1124 tests total).

## [0.7.44] — 2026-12-19

### Changed

- **Manifest/preflight ambiguity and count guards**: `check_expansion_records.py` now rejects duplicate case targets or candidate IDs across the staged manifest, validates optional `manifest.summary` counts/budgets against recomputed values, and requires preflight `results` to be a list with unique known reviewers and `probed`/`passed` counts consistent with the actual entries. Added 2 guard tests (1123 tests total).

## [0.7.43] — 2026-12-19

### Changed

- **Resume refuses ambiguous duplicate reviews**: `crosscheck --resume` now raises `CrosscheckError` if the prior study contains the same `(assertion, reviewer)` slot more than once instead of silently keeping the last one, and it no longer reuses a prior review that is flagged `skipped_reason` or `quota_exhausted` even when `ok=true`. Added 1 cross-check test (1121 tests total).

## [0.7.42] — 2026-12-19

### Changed

- **Stage-4 record guard rejects ambiguous call slots**: `check_expansion_records.py` no longer silently keeps the last entry when a `(candidate, reviewer)` slot appears multiple times; duplicates, calls outside the staged candidate/reviewer scope, malformed `reviewers`/`calls` entries, extra/duplicate reviewer IDs and `quota_exhausted` call flags are now reported as failures. Added 2 guard tests (1120 tests total).

## [0.7.41] — 2026-12-19

### Added

- **API verification plan drift guard**: new offline tests parse `docs/api-verification-plan.md` and assert its 5-reviewer table matches the staged manifest reviewers, its 14-case budget rows match every target's candidate/base/worst-case counts, and totals equal 75 candidates / 375 base calls / 750 worst-case calls / 5 preflight / 755 hard cap. Added 2 tests (1118 tests total).

## [0.7.40] — 2026-12-19

### Changed

- **Full stage-4 rehearsal now verifies blind digests**: the 14-case pipeline rehearsal test computes each case's real blind digest (`build_blind_digest`) for its synthetic 5-reviewer record and runs both the first merge and the idempotent second merge with `verify_digest=True`. All 14 cases / 75 candidates pass strict digest, prompt-fingerprint, record-binding and base-drift gates end-to-end in the temp copy (1116 tests total).

## [0.7.39] — 2026-12-19

### Added

- **Digest verification flag on the candidate merger**: `tools/merge_expansion_candidates.py --verify-digest` passes digest recomputation into the pre-merge record guard (using the same `cases/<case>` root being merged), so the final merge step itself can reject records from a stale project snapshot. Added a wiring test (1116 tests total).

## [0.7.38] — 2026-12-19

### Added

- **Optional blind-digest recomputation check**: `tools/check_expansion_records.py --verify-digest` now rebuilds each case's blind engineering digest from the current `cases/<case>` project + staged assertions via `build_blind_digest` and compares its sha256 prefix against `record.digest_sha256`. Catches records produced from a different/stale project snapshot even if all other hashes look valid. Added a test using the real staged `i2c-pullup-min` case (1115 tests total).

## [0.7.37] — 2026-12-19

### Added

- **Prompt fingerprint enforced for stage-4 records**: `tools/check_expansion_records.py` now requires `prompt_sha256` to equal `prompt_fingerprint(blind=True)`, so a record cannot pass merely by declaring the right `prompt_version` string while using a different blind prompt body. Added a guard test (1114 tests total).

## [0.7.36] — 2026-12-19

### Changed

- **Clarified project brief historical snapshot**: relabeled the 2026-12-09 section in `docs/project-brief.md` as a dated snapshot (120 kinds / 8 cases / 64/64 were that day's numbers) with a pointer to the current baseline in `docs/submission-intro.md` and README, and refreshed the EDA recheck date to 2026-12-19. Prevents readers from mistaking archived numbers for the current 140-kind / 18-case baseline.

## [0.7.35] — 2026-12-19

### Added

- **Record binding checks for reviewed IDs and assertion file**: `tools/check_expansion_records.py` now requires each stage-4 record's `assertion_file` to equal the manifest target's `assertions_file` and `reviewed_ids` to exactly equal `manifest.candidate_ids`, closing an audit gap where a record could list extra/missing reviewed IDs or reference a different input file. Added a guard test (1113 tests total).

## [0.7.34] — 2026-12-19

### Fixed

- **Base-assertion drift guard before stage-4 merge**: `tools/merge_expansion_candidates.py` now verifies that the staged combined assertion set minus candidate IDs exactly equals the current case assertions (excluding already-merged candidate IDs) before appending anything. If a base case was edited after `--stage-dir` staging, merge refuses with a clear re-stage message instead of silently merging onto drifted assertions. Added a regression test (1112 tests total).

## [0.7.33] — 2026-12-19

### Fixed

- **Two-phase merge prevents partial writes**: `tools/merge_expansion_candidates.py` now validates and serializes every case before writing anything, then writes `.merge.tmp` files and atomically replaces targets. A content conflict in a later case leaves all earlier `assertions.json` files untouched (previously earlier cases could already be modified). Added a regression test (1111 tests total).

## [0.7.32] — 2026-12-19

### Added

- **Full stage-4 pipeline rehearsal test**: an offline test stages all 14 cases / 75 candidates, synthesizes complete 5-reviewer records and a ready preflight archive in a temp directory, runs the gated merger against a temp copy of `cases/*/assertions.json`, and asserts exactly 75 candidates appended (base assertions untouched, order preserved, merged files parse), plus idempotent second run with 75 skips. Real cases remain untouched and no API is called (1110 tests total).

## [0.7.31] — 2026-12-19

### Added

- **Gated candidate merger (`tools/merge_expansion_candidates.py`)**: after stage-4 blind records and preflight pass, this tool re-runs the same `verify_records` guard, refuses to write on any incomplete/failed/mismatched record, supports `--dry-run`, merges only candidate IDs from each staged combined assertion set into `cases/<case>/assertions.json`, is idempotent for identical existing assertions, and refuses to overwrite an existing ID whose content differs. Added 4 offline tests (1109 tests total).

## [0.7.30] — 2026-12-19

### Added

- **Full 14-case offline blind rehearsal**: new test runs every staged merged assertion set through `run_crosscheck` in fixture mode with all 5 reviewers and all 75 candidate IDs, asserting zero real model calls, matching `assertions_sha256`, non-empty digest/spec fingerprints, and 75/75 consensus reviews with zero failed/incomplete/skipped outcomes. Catches ID/path/manifest mismatches before the 375-call API window. 1105 tests total.

## [0.7.29] — 2026-12-19

### Added

- **Optional preflight archive check in the stage-4 record guard**: `tools/check_expansion_records.py --preflight <probe-reviewers JSON>` now verifies that all expected reviewers are present and `ok=true` in the preflight report (`probe_version=reviewer-probe/1`, overall `ok=true`, no `quota_exhausted`, no failed probes) before any records are accepted for merge. Added a guard test (1104 tests total).

## [0.7.28] — 2026-12-19

### Added

- **Stage-4 blind-record completeness guard (offline)**: new `tools/check_expansion_records.py` validates a full round of 5-vendor records against the `--stage-dir` manifest: per-case `mode=live`, `blind=true`, prompt version, `digest_sha256`, `assertions_sha256` matching the manifest, per-candidate assertion-spec fingerprints, and complete `ok=true` verdict coverage for every candidate × reviewer slot; reports missing/failed/binding-mismatch items with exit code 1.
- **Auditable record binding**: `crosscheck --record` now writes `digest_sha256`, `assertion_file`, `assertions_sha256`, `reviewed_ids`, and `assertion_specs_sha256` so archived records can be tied to the exact staged assertion set; each study item carries `spec_sha256`.

### Fixed

- **`crosscheck --resume` no longer reuses stale reviews after an assertion spec changes**: resume now compares a per-assertion semantic fingerprint (`id/kind/description/params/source/severity`). Reviews for a changed (or legacy fingerprint-less) assertion are re-called instead of reused, and counted in `resume.stale_spec_skipped`; results keep engine verdicts unchanged. Added 7 offline tests (1103 tests total).

## [0.7.27] — 2026-12-19

### Added

- **Offline integration guard for staged assertion sets**: `tests/test_crosscheck_expansion.py` now verifies that all 14 staged merged assertion sets can build a blind digest, and runs the `crosscheck --assertions <staged> --ids X-FID-1 --blind` fixture path end-to-end (no real API calls), matching the unified-API runbook commands. 1096 tests total.

## [0.7.26] — 2026-12-18

### Added

- **Unified-API verification preparation**: `tools/check_crosscheck_expansion.py --stage-dir DIR` generates merged assertion sets (`existing + staged candidates`) for all 14 cases and a `manifest.json` with candidate IDs, file sha256 values, base call budgets (375) and worst-case conflict-recheck budgets (750), without touching `cases/`. Added `docs/api-verification-plan.md` with the fixed 5 reviewers, 375 base calls + 5 preflight calls + 750 worst-case cap, exact per-case breakdown, `probe-reviewers` / `crosscheck --blind --max-calls` / `--resume` command templates, and failure handling. Added 2 offline tests (1095 tests total).

## [0.7.25] — 2026-12-18

### Fixed

- **Stale subsystem counts in README now guarded and synced**: `tools/sync_doc_numbers.py` adds four computed baseline fields (`pcb_kinds`, `location_tests`, `crosscheck_tests`, `crosscheck_guard_tests`) and checks/syncs three more README current-state numbers: `N 类 PCB 断言`, `定位失败不改变判定（N 项测试）`, and `三条硬规则 + N 项测试（A + B）`. Fixed drifted values `9 → 69` PCB kinds, `20 → 21` locator tests, and `112 (60 + 52) → 134 (82 + 52)` crosscheck + guard tests. Added a regression test that stale values of all three patterns must fail (1093 tests total).

## [0.7.24] — 2026-12-18

### Added

- **Anti-vacuous evidence guard for staged crosscheck candidates**: `tools/check_crosscheck_expansion.py` now requires every PASS candidate's evidence to contain at least one numeric measurement (`all_evidence_substantive`), closing the gap where an empty/generic PASS message could hide an assertion that checked nothing. `net_forbidden_members` PASS evidence now reports both checked forbidden-member count and existing pin count on the target net (`X-LDO-11` becomes quantified); regenerated `docs/crosscheck-expansion/verification.json` and added a guard unit test (1092 tests total).

## [0.7.23] — 2026-12-18

### Added

- **MCP incremental gate after baseline comparison**: `run_acceptance` accepts optional `since_report` (path to a previous `assertboard run --json` report) and `fail_on` (`new-fail` default / `new-fail-or-unverifiable` / `any-fail`). Response adds `baseline_comparison` with old/new release decisions, increment summary, gate pass/fail, new failures, persisting failures, new UNVERIFIABLE, fixed and resolved items, plus `gate_exit_code_would_be`. Malformed baselines, missing files and unknown policies return readable MCP errors. Added 3 tests (identical baseline passes, regression against clean baseline blocks, invalid baseline/policy errors); 1091 tests total.

## [0.7.22] — 2026-12-18

### Added

- **MCP `run_acceptance` now returns release verdict and decidability**: payload includes `release` (`PASS` / `CONDITIONAL` / `NO_GO`, label, reason, blocking/conditional IDs, per-severity counts) and `decidability` (decidable rate plus UNVERIFIABLE reason breakdown), and passes through `runtime_provenance` when the case uses runtime evidence. Host agents no longer have to infer whether a board can be released from raw summary counts. Tests cover `NO_GO` (`breath-led`), `CONDITIONAL` (`i2c-pullup-min`) and runtime provenance passthrough (`six-layer-hs`); 1088 tests total.

## [0.7.21] — 2026-12-18

### Fixed

- **Document-number guard extended beyond the baseline block**: `tools/sync_doc_numbers.py` now also checks and syncs README's acceptance-table `全仓回归 **N 项全绿**` line, `docs/goal-alignment.md`'s `check_submission.py` static/full check counts, and `docs/project-brief.md`'s `format validate（N/N 测试）` count. The baseline JSON gains `format_tests`, `submission_static` and `submission_full`; fixed the stale README `1084` line and stale `33/33` / `28/28` counts. Added two regression tests for stale acceptance/submission/format numbers (1087 tests total).

## [0.7.20] — 2026-12-18

### Added

- **Bidirectional PASS/FAIL kind-coverage guard**: `tools/check_kind_test_coverage.py` now records each evaluator's actual verdict during the full regression suite and fails if any kind other than `manual_confirm` lacks either a PASS or a FAIL evaluation. This closes the gap where 4 kinds had only PASS tests and 1 kind had only FAIL tests.
- **Tests for the four gaps**: negative cases for `battery_charger_safety_network` (PROG out of range + floating TEMP, expecting two violations), `i2c_pullup_bus_integrity` (missing pull-up and asymmetric values), `pcb_pad_to_pad_clearance` (copper-edge gap below threshold), plus a balanced PASS case for `pcb_layer_copper_usage_balance` and a regression test that archived `pcb_format_crosscheck` evidence is identical whether or not the CLI is on PATH (1085 tests total).

## [0.7.19] — 2026-12-18

### Fixed

- **CI determinism for `pcb_format_crosscheck`**: when a case ships `runtime/format-validation.json` whose PCB sha256 matches, the evaluator now prefers that archived official result in both local and CLI-less CI environments (live `lceda-pro` is only called when no verified archive exists). Evidence text and `docs/crosscheck-expansion/verification.json` therefore stay byte-identical with or without the CLI; fixes the v0.7.18 CI failure in `test_verification_archive_matches_current_runs` and `test_check_mode_passes_on_committed_archive`. Stale or tampered archives still fail hashing and fall back to live CLI / `UNVERIFIABLE`.

## [0.7.18] — 2026-12-18

### Added

- **Archived official format-validation fallback**: `pcb_format_crosscheck` now falls back to `runtime/format-validation.json` only when `lceda-pro` is unavailable AND the archive's PCB sha256 matches the current `.epcb2`. Archived evidence is labelled explicitly; missing, malformed or stale archives still yield `UNVERIFIABLE`. Added `tools/build_format_validation_archive.py` and `cases/dfm-prod-min/runtime/format-validation.json` (official result: records 703 / docs 13 / PCB records 273 / error 0 / warning 5).
- **Blind-review expansion staging, batch 12**: `dfm-prod-min/intent.md` gains §10 parser structural-count acceptance criteria and stages `X-DFM-16` (`pcb_format_crosscheck`). Staging now holds **75 candidates / 14 cases / 65 `no_local_case` kinds** (65 → 0 remaining), all decidable offline with zero verdict drift; `verification.json` refreshed. Added four archive-fallback and tamper-rejection unit tests (1084 tests total).

## [0.7.17] — 2026-12-18

### Added

- **17th runnable case `diff-pair-min`**: deterministic fixture variant of `dfm-prod-min` (`tools/build_diff_pair_case.py`, board 30×20 mm) adding differential pair pads `DIFF_SDA_SCL` with J1:2→U1:5 positive and J1:3→U1:6 negative tracks; `intent.md` requires skew ≤4.0 mm (measured ≈3.566 mm). Base assertion `pcb_board_size` PASS; candidate `X-DIFF-1` (`pcb_diff_pair_skew`) PASS.
- **18th runnable case `led-matrix-min`**: generated from `breath-led` with 8×32=256 LEDs (`LED1`–`LED256`, anodes on `ROW0`–`ROW7`, cathodes on `COL0`–`COL31`, 512 wired segments) added deterministically in the blank schematic area; exported netlist and BOM contain 276 components. Fresh `lceda-pro 4.1.128` runtime evidence confirms 256/256 LEDs and 512/512 pins map uniquely to row/column nets (`bad 0`, `duplicates 0`). Base assertion `pcb_board_size` (40×30 mm) PASS; candidate `X-LED-1` (`led_matrix_connectivity`) PASS.
- **Blind-review expansion staging, batch 11**: refreshes `breath-led` runtime evidence on CLI 4.1.128 and adds `X-BREATH-5` (`lcsc_coverage`), `X-BREATH-6` (`runtime_lcsc_reselection`, fields limited to `Supplier Footprint`/`Manufacturer Part`); adds `dfm-prod-min` `X-DFM-15` (`pcb_pour_net`, Bottom Layer GND), `diff-pair-min` `X-DIFF-1`, and `led-matrix-min` `X-LED-1`. Staging now holds **74 candidates / 14 cases / 64 `no_local_case` kinds** (65 → 1 remaining, `pcb_format_crosscheck`), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.16] — 2026-12-18

### Added

- **16th runnable case `hv-creepage-min`**: deterministic PCB fixture variant (`tools/build_hv_creepage_case.py`, board 30×20 mm) adding a 0603 two-pad geometric placeholder `U2` at `(27.0, 17.0) mm` whose both pads carry net `HV_DC`. Base assertion `pcb_board_size` PASS; candidate `X-HV-1` (`pcb_creepage_hv_clearance`, ≥2.0 mm) PASS with measured minimum copper-edge clearance 7.3118 mm.
- **Blind-review expansion staging, batch 10**: adds two runtime DRC candidates on `breath-led` (`X-BREATH-3` `pcb_drc_gate`, `X-BREATH-4` `pcb_drc_groups` with no ignored groups), a slot-cutout candidate on `dfm-prod-min` (`X-DFM-14` `pcb_slot_and_board_cutout_clearance`, §9 cutout x=22–25 mm/y=15–17 mm, ≥1.0 mm copper clearance), and `X-HV-1`; staging now holds **69 candidates / 12 cases / 59 `no_local_case` kinds** (65 → 6 remaining), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.15] — 2026-12-18

### Added

- **15th runnable case `qfn-fanout-min`**: deterministic PCB fixture variant (`tools/build_qfn_fanout_case.py`, board 30×20 mm) adding an 8-pad QFN geometric placeholder `U2` at `(26.0, 15.0) mm` with two fanout vias (1.3 mm pitch, 0.3048 mm hole, 0.6096 mm diameter; empty nets). Base assertion `pcb_board_size` PASS; case supports blind digest.
- **Blind-review expansion staging, batch 9 (QFN fanout via pitch)**: adds `X-QFN-1` (`pcb_bga_escape_via_pitch`) traceable to `qfn-fanout-min/intent.md`; staging now holds **65 candidates / 11 cases / 55 `no_local_case` kinds** (65 → 10 remaining), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.14] — 2026-12-18

### Added

- **Blind-review expansion staging, batch 8 (component height zone)**: `dfm-prod-min/intent.md` gains §8 structural height baseline (TOP main area x=8–30 mm, y=0–20 mm limited to ≤2.0 mm; height table C1/R1/R2=0.55 mm, U1=1.75 mm, J1=7.00 mm). Candidate `X-DFM-13` (`pcb_component_height_zone`) staged; staging now holds **64 candidates / 10 cases / 54 `no_local_case` kinds** (65 → 11 remaining), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.13] — 2026-12-18

### Added

- **14th runnable case `crystal-guard-min`**: deterministic PCB fixture variant (`tools/build_crystal_guard_case.py`, board 30×20 mm) adding a two-pad crystal placeholder `Y1` in an empty top-left area (2.0 mm pad pitch, 0.5 mm guard margin) with no non-GND tracks crossing its keepout box. Base assertion `pcb_board_size` PASS; case supports blind digest.
- **Blind-review expansion staging, batch 7 (crystal keepout)**: adds `X-CRY-1` (`pcb_antenna_and_crystal_guard`) traceable to `crystal-guard-min/intent.md`; staging now holds **63 candidates / 10 cases / 53 `no_local_case` kinds** (65 → 12 remaining), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.12] — 2026-12-18

### Added

- **13th runnable case `smt-fiducial-min`**: deterministic PCB fixture variant (`tools/build_smt_fiducial_case.py`, board 30×20 mm) adding three 1.0 mm circular SMT fiducial markers `FID1/FID2/FID3` (3.5 mm from board edge, ≥12 mm apart, non-collinear). Base assertion `pcb_board_size` PASS; case supports blind digest (18,474 chars).
- **Blind-review expansion staging, batch 6 (fiducial markers)**: adds `X-FID-1` (`pcb_fiducial_markers_present`) traceable to `smt-fiducial-min/intent.md`; staging now holds **62 candidates / 9 cases / 52 `no_local_case` kinds** (65 → 13 remaining), all PASS offline with zero verdict drift; `verification.json` refreshed.

## [0.7.11] — 2026-12-18

### Added

- **Blind-review expansion staging, batch 5 (runtime + via-in-pad)**: adds 8 intent-traceable candidates — `upstream-rc-filter` 7 (`runtime_component_count`, `sch_erc_clean`, `pcb_stackup_thickness`, `bom_quantity_matches_components` ×2, `manufacture_files_nonempty`, `key_part_present`) and `six-layer-hs` 1 (`pcb_via_in_pad_check`). Staging now holds **61 candidates / 8 cases / 51 `no_local_case` kinds** (65 → 14 remaining); all 61 PASS offline with zero verdict drift; `verification.json` refreshed.
- **Expansion guard path resolution**: candidate preflight now resolves relative `project` paths against repo root first, then case directory, so case-local projects (e.g. `upstream-rc-filter`) preview correctly.

## [0.7.10] — 2026-12-17

### Added

- **Blind-review expansion staging, batch 4 (PCB DFM geometry)**: adds 12 intent-traceable candidates across `dfm-prod-min` (10: `pcb_silkscreen_over_pad`, `pcb_component_rotation_alignment`, `pcb_component_courtyard_clearance`, `pcb_tombstone_pad_symmetry`, `pcb_acid_trap_acute_angle`, `pcb_solder_mask_bridge_check`, `pcb_pad_to_pad_clearance`, `pcb_layer_copper_usage_balance`, `pcb_trace_current_capacity`, `pcb_pad_distance`), `six-layer-hs` (1: `pcb_stub_trace_max_length`) and `mounting-holes-m3` (1: `pcb_mounting_hole_clearance`). Staging area now holds **53 candidates / 7 cases / 44 `no_local_case` kinds** (65 → 21 remaining); all 53 evaluate to PASS offline with zero drift in existing verdicts; `verification.json` refreshed. Intent docs add §7 DFM process baseline on `dfm-prod-min`, a high-speed stub clause on `six-layer-hs`, and keepout-radius clauses on `mounting-holes-m3`. No real model API calls.

## [0.7.9] — 2026-12-17

### Added

- **Schematic coverage fixture `cases/schematic-blocks-min`** (12th runnable case): a 57-component netlist-only fixture with six intent modules (power/charger/buck/LDO enabling, divider/pin voltage window, reset/boot/crystal, debug/UART/ESD/USB matching, CAN/audio/current-sense/op-amp feedback, MOSFET drive/SPI/SD pullups). Its base assertion `component_count=57` passes offline.
- **Blind-review expansion staging, batch 3**: adds 18 intent-traceable candidates on `schematic-blocks-min` covering 18 schematic `no_local_case` kinds (`audio_rf_ac_coupling_cap`, `battery_charger_safety_network`, `buck_boost_inductor_and_diode`, `can_rs485_termination_present`, `crystal_load_network`, `current_sense_kelvin_and_shunt`, `debug_swd_jtag_header_present`, `esd_tvs_protection_present`, `ethernet_usb_differential_termination`, `mosfet_gate_drive_network`, `opamp_feedback_stability`, `pin_voltage_window`, `power_sequencing_enable_pull`, `reset_rc_and_boot_strap`, `sd_emmc_bus_pullups`, `spi_bus_integrity`, `uart_tx_rx_crossover`, `voltage_divider_ratio`). Staging area now holds **41 candidates / 5 cases / 32 `no_local_case` kinds** (65 → 33 remaining); all 41 evaluate to PASS offline with zero drift in existing assertion verdicts; `verification.json` and coverage ledger refreshed. No real model API calls.

## [0.7.8] — 2026-12-17

### Added

- **Blind-review expansion staging, batch 2** (`docs/crosscheck-expansion/`): adds 4 intent-traceable candidates across 2 more blind-capable cases — `breath-led` (`usb_cc_and_vbus_protection`, `net_single_pin_orphan_check`) and `dfm-prod-min` (`bom_dnp_and_value_sanity`, `pcb_via_to_via_clearance`). The staging area now holds **23 candidates / 4 cases / 14 `no_local_case` kinds** (65 → 51 gaps remaining); all 23 evaluate to PASS offline with zero drift in existing assertion verdicts. Candidates remain unmerged until the Feb 1–5 unified API window; `check_crosscheck_expansion.py --check` archive refreshed.

## [0.7.7] — 2026-12-17

### Added

- **Stage-2 blind-review expansion staging** (`docs/crosscheck-expansion/`): adds `candidates.json` with 19 intent-traceable candidate assertions across 2 blind-capable cases (`i2c-pullup-min` 7, `ldo-3v3-min` 12), covering 10 of the 65 `no_local_case` kinds while keeping `cases/*/assertions.json` and the coverage guard untouched until the Feb 1–5 API window. All 19 candidates evaluate to PASS offline and all existing assertion verdicts remain unchanged.
- **Expansion preflight guard** (`tools/check_crosscheck_expansion.py`): validates candidate IDs/sources/target gap kinds, temporarily merges candidates to run the full engine per case, verifies candidates are PASS/FAIL (never ERROR/UNVERIFIABLE) with zero drift in existing verdicts, and writes deterministic `verification.json`; `--check` enforces archive freshness. CI now runs this guard; 4 new offline tests in `tests/test_crosscheck_expansion.py`. No real model API calls.

## [0.7.6] — 2026-12-17

### Added

- **Reviewer API preflight (`assertboard probe-reviewers`)**: before the unified 5-vendor validation window, probe one or more reviewers with a single minimal request each (`--reviewer vendor/model`, repeatable; preflight allows a single reviewer while `crosscheck` still requires ≥2). No retries are performed, quota/balance errors (`HTTP 402`, `insufficient_quota`, `余额不足`) are labeled via `quota_exhausted`, and results record ok/error, latency, token usage, observed model and truncated reply. Supports `--timeout`, `--max-tokens`, `--json PATH` (archiveable evidence) and `--quiet`; exit code 0 = all ready, 1 = any failure, 2 = bad arguments. 9 offline tests in `tests/test_preflight.py` (no real API calls).

## [0.7.5] — 2026-12-17

### Added

- **Crosscheck resumable runs (`--resume <prior-study.json>`)**: reuses successful (`ok=true`) reviews from a prior `crosscheck --json` study when case, blind mode, prompt version/fingerprint and blind digest fingerprint all match; only missing or failed call slots are re-run. `real_model_calls` counts only new calls this run, `ReviewOutcome.from_dict` restores prior verdict/reason/confidence/attempt metadata, each reused review is tagged `reused=true`, and study/record/report expose `resume` (`source`, `prior_generated_at`, `reused`, `new_model_calls`, `prior_real_model_calls`). Fixture mode and incompatible studies are rejected with `CrosscheckError`. 3 new tests cover sequential/parallel resume, rejection, and zero-call CLI resume.
- **Optimization plan 2026-12-17 → 2027-02-10** (`docs/optimization-plan-2027-02-10.md`): offline hardening → coverage expansion → quality/demo video → unified 5-vendor API validation (Feb 1–5) → freeze & submit (deadline Feb 10).

## [0.7.4] — 2026-12-17

### Added

- **Crosscheck quota circuit breaker** (`crosscheck.py`, `llm/provider.py`): `is_quota_error_text` recognizes HTTP 402 / `insufficient_quota` / 余额不足 formatted errors; a quota failure is **never retried** and marks the reviewer exhausted via thread-safe `ReviewerHealth`, skipping the remaining call slots of that reviewer across all assertions (recorded as `skipped_reason="quota_exhausted"` with `attempts=0`). Study/record/report expose `quota_circuit_breaker` (`triggered`, `reviewers`, `skipped_calls`); a fault mid-batch no longer burns `1+retries` calls per remaining item.
- **Crosscheck call budget hard limit** (`--max-calls N`): thread-safe `CallBudget` caps real model requests for the whole batch (including retries and conflict rechecks); once exhausted, remaining slots are skipped without issuing requests (`skipped_reason="call_budget"`), study/record expose `call_budget` (`limit`, `used`, `blocked`, `exhausted`), fixture mode records `mode="fixture_ignored"`. Intended for controlled API validation batches.
- **Intent coverage v2** (`intent_coverage.py`): `summary.uncovered_subitems` lists every uncovered Markdown table sub-item with section and line; each uncovered section carries `suggested_kinds` from the deterministic `recommend_kinds_for_intent` router; Markdown report adds the suggestion inline and a dedicated uncovered-sub-item table. 4 new tests in `tests/test_crosscheck.py` and updated coverage tests.

## [0.7.3] — 2026-12-17

### Added

- **Exact PCB geometry for spacing assertions** (`evidence/geometry.py`, `evidence/pcb.py`, `evaluators_coverage.py`): rotated rectangular pads (`PcbPad.angle_deg` parsed from pad rotation + component angle), point/segment/arc-to-rect exact distances, 64-segment sampling for `DOT`/`CENT` arcs; `pcb_track_pad_clearance` now checks tracks + arcs against rotated pads and `pcb_via_pad_clearance` drops the axis-aligned bounding-box prefilter. Blind digest adds `4.12` (same-layer different-net track/arc-to-pad minimum clearance, 407 pairs on `dfm-prod-min`, min `0.0361 mm`) and `4.13` (track crossings 0, minimum track spacing `0.1047 mm`), explicitly excluding poured-copper actual geometry. 7 new tests in `tests/test_geometry.py`.
- **Blind-review prompt /2 with intent excerpt and conflict recheck** (`crosscheck.py`, `cli.py`): payload now carries an `intent_excerpt` extracted from `intent.md` by the assertion's source (verdict keywords filtered out; semantic aid only, digest facts still authoritative); `--conflict-recheck/--no-conflict-recheck` (default on) asks a reviewer once more when a single response's `reason` contradicts its own `verdict`, records `conflict_initial`, and keeps `suspect` if the second answer still conflicts. Prompt version `crosscheck-blind-prompt/2`; `dfm-prod-min` digest 18,078 chars / 314 lines (sha256 prefix `993997264787542f`). 5 new tests in `tests/test_crosscheck.py`.
- **Blind-review coverage matrix and guard** (`tools/build_crosscheck_coverage.py`, `docs/crosscheck-coverage/`): scans 140 kinds × case assertions × real blind records (only `ok`, no error, valid verdict, deduped by vendor/model), writes `summary.json` / `README.md`, `--check` fails on stale ledger or any `partial`/`missing`. Gap sweep on 26 actionable kinds (4 cases, 3 vendors, 110 real calls) archived in `docs/crosscheck-runs/v7-coverage-gap/`; ledger: **75 covered / 0 partial / 0 missing / 65 no_local_case**, CI now runs the guard; 3 new tests in `tests/test_crosscheck_coverage.py`.
- **Unified defect-injection benchmark 100+** (`inject.py`, `tools/run_defect_benchmark.py`, `tools/check_defect_benchmark.py`): `G20–G37` add 18 second-form DFM defects; all 7 injection cases total **102 non-control defects, 102 detected, 122/122 expected assertions hit, 0 expected UNVERIFIABLE, 0 control false alarms**; `VariantResult.unverifiable_expected` exposes reasons; archived under `docs/defect-injection-unified/` with CI guard `DEFECT_BENCHMARK_GUARD: PASS` and 1 new test.
- **Runtime evidence provenance** (`evidence/runtime.py`, `assertion.py`, `engine.py`, `handoff.py`): `RuntimeEvidence.provenance()` (source, manifest SHA-256, collected_at, CLI version, upstream, degraded steps) is written to `Report.runtime_provenance`, rendered as a "运行时取证来源" section, and embedded as `gate.runtime_provenance` in handoff; 2 new tests in `tests/test_runtime.py`.
- **Intent → assertion coverage evaluation** (`intent_coverage.py`, CLI `intent-coverage`, `generate --coverage-json/--coverage-md`): measures intent section coverage, source traceability and bullet/table sub-item hits; `dfm-prod-min` hand-written set: sections 5/6 (83.3%), traceable 41/54 (75.9%), table sub-items 7/23 (30.4%); 5 new tests in `tests/test_intent_coverage.py`.
- **v7 disputed-item rerun** (`docs/crosscheck-runs/v7-5vendor-digest4/`): digest4 + prompt /2 + conflict recheck; main round 91 real calls → 6 items 5/5 consensus PASS, `C3-1` disputed (4 UNV vs minimax PASS), 8 items incomplete only because deepseek returned HTTP 402 (balance exhausted); 4-vendor supplement (33 calls) gives 7 more 4/4 consensus PASS and `DFM-12` disputed (3 PASS vs gemini UNV); merged **13 of 15 consensus, 2 escalated, 0 engine flips**.
- Skill documentation synced for `--conflict-recheck`, `--retries`, `intent-coverage`, `generate --coverage-*`, 4.12/4.13 digest scope and runtime provenance.

### Added

- **Blind-review digest semantics notes**: `build_digest` now states copper layer ID conventions (1=top, 2=bottom, 12=multi-layer through-hole), pad bounding-box/drill-0 semantics, track centerline length and width basis for edge-clearance calculation, silkscreen centerline basis, and clarifies in PCB parse statistics that bad-header/bad-body are parse failures while empty-body tombstones are not. `dfm-prod-min` blind digest grows to 16,925 chars / 287 lines (sha256 prefix `5d5bb709bf5d9df3`).
- **Crosscheck per-reviewer retries**: `crosscheck --retries N` / `--retry-delay S` retries single-reviewer calls that fail or return invalid responses, accumulating `attempts`, `previous_errors`, elapsed time, usage, and `real_model_calls`; `retry_policy` is written to JSON/record (fixture mode reports `fixture_ignored`); report table adds real-call count and reports attempts; CLI record entries expose `attempts` / `previous_errors`. Seven new tests in `tests/test_crosscheck.py`.
- **Blind digest integrity guard across all cases** (`tests/test_digest_all_cases.py`): every local-project case's blind digest stays within size bounds, contains project facts, leaks no verdict keyword / assertion ID / host path; runtime-only/external cases must fail with the explicit "盲审模式需要本地工程事实" error.
- **Blind-review re-run with digest3 + retry policy** (`docs/crosscheck-runs/v6-5vendor-digest3/`): 15 disputed `dfm-prod-min` items × 5 vendors = 75 real calls, all single-attempt, 0 failed / 0 incomplete, 11 consensus / 4 disputed (digest2 merged: 10 / 5). `C2-8`, `C3-1`, `DFM-01` became consensus; `C1-1` and `DFM-13` became disputed; remaining disputes escalated to manual review, engine verdicts unchanged.

## [0.7.1] — 2026-12-17

### Added

- **Enriched blind-review digest**: `build_digest(..., include_track_rule_scope=True)` now includes board outline vertices/range, pad geometry and drill holes, track/arc segment lengths, via positions/contact layers, silkscreen geometry, copper-primitive net inventory, component rotation, BOM DNP flag, PCB parse statistics, and per-entry Gerber byte sizes; `GerberInfo.entry_sizes` records zip member sizes. For `dfm-prod-min` the blind digest grows from ~7.6k to 16,705 chars with no verdict/assertion-ID leakage; bounded tables explicitly state truncation counts. Four new tests in `tests/test_digest_geometry.py`.
- **Re-run of the 15 disputed blind-review items with the enriched digest** (`docs/crosscheck-runs/v6-5vendor-digest2/`): 75 real calls first round (8 consensus / 6 disputed / 1 incomplete) plus a 420s retry for `C1-1`/`C2-4` (2 consensus, 10 calls); merged 10 of 15 now 5/5 consensus PASS, 5 remain disputed and escalated, engine verdicts unchanged (85 real calls total, 0 failed in merged result).
- **Live repair recheck archive** (`docs/end-to-end-handoff-live-recheck/`): after fixing runtime evidence refresh, real `lceda-pro 4.1.128` run on `upstream-rc-filter` returns `passed / exit 0`; copy regression 5 PASS/3 FAIL → 7 PASS/1 FAIL (only residual `RC-8`), runtime evidence refreshed (`90577e6f68f92b35`), source project untouched.

### Fixed

- **Live Source API repair now refreshes runtime evidence on the copy** before regression (`repair_source.apply_confirmed_via_source_api`), preventing runtime assertions from degrading to `UNVERIFIABLE` after a successful write-back; result JSON exposes `runtime_refresh` and CLI reports refresh status.
- **`repair._refresh_runtime_evidence` resolves `<case>/project/*.eprj3`** instead of passing the case root to `runtime.collect`; this affected both offline `--refresh-runtime` and live repair and was surfaced by the first live recheck attempt (`工程目录下没有 .eprj3 文件`).
- Baseline regenerated: 140 assertion kinds, 1028 unit tests, 11 runnable cases.

## [0.7.0] — 2026-12-17

### Added

- **11th runnable case `mounting-holes-m3`**: real independent M3 mounting holes `H1`/`H2` (3.2 mm drill, unplated) with explicit-designator and prefix-scan assertions (2 PASS); six positive/negative tests cover missing holes, oversized/undersized holes and insufficient count; `tools/build_mounting_holes_case.py` reproduces the case. `dfm-prod-min` `DFM-08` is kept only as a historical regression and points to the new case.
- **`handoff` / `watch` automatic incremental gate**: new `--since` and `--fail-on {new-fail,new-fail-or-unverifiable,any-fail}` options; auto-discovers the previous report of the same assertion set, writes `diff.json` / `diff.md`, and adds `incremental` to `gate.json` (relative `baseline_report` path, summary, policy/rule, passed, new/fixed IDs); explicit invalid `--since` blocks at `input` without probing. Documented in `docs/ci-gate.md`.
- **Live `lceda-pro` handoff → gate → diff archive** (`docs/end-to-end-handoff-live/`): two revisions through `watch` with real `lceda-pro 4.1.128` runtime evidence (rev-1 5 PASS / 3 FAIL → rev-2 7 PASS / 1 FAIL; incremental gate 0 new FAIL, RC-2/RC-3 fixed; full gate still blocks on residual RC-8). Also records the live Source API patch and its honest limitation (the repair command's own post-patch regression did not refresh runtime evidence, so that sub-result is not relied upon).
- **5-vendor blind review of all 20 new assertion kinds** (`docs/crosscheck-runs/v6-5vendor/`): `dfm-prod-min` all 54 assertions + `ldo-3v3-min` `D1-11` = 55 × 5 = 275 real calls, 0 failed/incomplete; 40 consensus / 15 disputed (all escalated, engine verdicts unchanged); `D1-11` 5/5 PASS. Honest note: 11 disputes are 5/5 UNVERIFIABLE because the blind digest omits detailed PCB geometry/silkscreen/Gerber entries.
- **Assertion metadata**: `kinds --json` / `--describe` now include `severity`, `severity_label`, `unverifiable_reason_codes` (7 codes + labels + remediation hints) and `suggest_templates` (template packs that can produce the kind); `assertion-catalog-140.md` adds a default severity column plus UNV-reason and `suggest` template-pack appendices; Skill docs updated.
- **Demo reports refreshed**: `docs/demo-reports/{breath-led,six-layer-hs,eight-layer-hs}.html` regenerated with release decision, decidability and severity display; `docs/assets/report-preview.png` recaptured.

### Changed

- **`led_current_limit_resistor` tightened**: the net on the other side of the series resistor must have at least one pin other than that resistor, preventing a single-end floating chain from passing; tests cover normal, single-end floating and GPIO series cases; F27 injection now creates a single-end floating net and still detects `D1-11` (1/1).
- **`inject.make_variant` copies `project/`** in addition to `panel/` and `runtime/`, fixing live Source API tests on cases with a project directory.
- Baseline regenerated: 140 assertion kinds, 1023 unit tests, 11 runnable cases.

### Fixed

- `handoff.py` incremental `baseline_report` path is stored relative to the output job directory (posix), avoiding absolute machine-specific paths in `gate.json`.
- `watch_handoffs` forwards `fail_on` to each revision job.

## [0.6.0] — 2026-12-17

### Added

- **Risk grading and fab-release decision** (`severity.py`): 33 blocker kinds, 15 minor kinds, remaining kinds default major; reports now carry `release` (`NO_GO` / `CONDITIONAL` / `PASS`, label, reason, blocking/conditional IDs and severity counts) and per-result `severity`. CLI `run` and HTML report show the decision, blocking items, severity chips and decidability.
- **Structured UNVERIFIABLE reason codes** (`reasons.py`): 7 stable codes (`EVIDENCE_MISSING`, `GEOMETRY_INCOMPLETE`, `TOPOLOGY_UNDECIDABLE`, `MANUAL_JUDGMENT`, `RULE_NOT_APPLICABLE`, `MODEL_DISAGREEMENT`, `OTHER`), remediation hints extracted from notes, and `decidability` summary (`(PASS+FAIL)/total`, counts by reason).
- **Version diff and CI gate** (`diff.py`, CLI `diff` / `gate`): buckets `fixed` / `new_fail` / `persisting` / `new_unverifiable` / `unverifiable_resolved` / `unchanged` / `added` / `removed`; policies `new-fail`, `new-fail-or-unverifiable`, `any-fail`; exit codes 0 pass / 1 blocked / 2 read error; Markdown, SARIF 2.1.0 and JUnit XML output. Documented in `docs/ci-gate.md`; GitHub Actions adds an offline gate smoke test.
- **Domain assertion template packs** (`templates.py`, CLI `suggest`): `mcu_min`, `i2c`, `usb_c`, `power`, `charger`, `can_rs485`; auto-detects modules from netlist part numbers and net names, validates candidate params against `check_param_types`, and is strictly read-only (`auto_write=False`).
- **10th runnable case `dfm-prod-min`**: 54 assertions = 51 PASS / 0 FAIL / 3 UNVERIFIABLE, `DFM-01..DFM-19` cover 19 new assertion kinds; `led_current_limit_resistor` joins `ldo-3v3-min` as `D1-11` (case 4 baseline now 54 = 50 PASS / 0 FAIL / 4 UNVERIFIABLE).
- **Defect injection for new assertions** (`inject.py`): `DFM_CASE` with control `G00` + `G01–G19` (19/19 detected, 0 false alarms in control); case 4 adds `F27` (LED without current-limit resistor) hitting `D1-11` (27/27 injected defects detected).
- **End-to-end upstream archive** (`docs/end-to-end-upstream/`): acceptance → repair proposals → repaired copy → regression → incremental and full gates, based on `cases/upstream-rc-filter` (before 5 PASS / 3 FAIL `NO_GO`; after 7 PASS / 1 FAIL; RC-2/RC-3 fixed, RC-8 persists; incremental gate passes, full gate blocks). Explicitly notes mechanical repair only edits the exported netlist copy, not the `.eprj3` project.

### Changed

- `evidence/pcb.py`: `_polygon_pad_extent` derives bounding width/height for polygon pads (e.g. Type-C pads with no `width`/`height`), removing zero-size pad geometry and turning `pcb_via_pad_clearance` from UNVERIFIABLE to PASS on `breath-led`.
- `cases/breath-led`: B1-20 description/source clarified to match its actual scope (U2 DC → R4.1 on `N2_DC`; RB bridging is judged by B1-21); baseline unchanged at 53 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE; amendment section 22 records the rationale.
- `tests/test_pcb.py`: renet test now renames the whole VBUS track set, reflecting realistic Type-C pad geometry after polygon pad parsing.
- Baseline regenerated: 140 assertion kinds, 1012 unit tests, 10 runnable cases; README / Skill docs / snapshot numbers synchronized.

### Fixed

- Polygon pads parsed as 0×0 no longer cause false UNVERIFIABLE geometry results or invalid pad-clearance checks.
- Legacy tests and comments updated for case 4's 54-assertion baseline and 27 injected defects.

## [0.5.0] — 2026-12-16

### Added

- **Assertion engine: 120 → 140 kinds** (20 new coverage assertions):
  - Netlist/attribute: `component_attribute_present`, `pins_common_net`, `component_value_parseable`, `led_current_limit_resistor`, `netlist_designators_valid`.
  - PCB geometry/DFM: `pcb_track_pad_clearance`, `pcb_via_pad_clearance`, `pcb_hole_to_hole_clearance`, `pcb_pad_annular_ring`, `pcb_track_width_window`, `pcb_net_group_length_match`, `pcb_net_via_count_limit`, `pcb_mounting_holes_present`, `pcb_board_outline_valid`, `pcb_copper_net_sync`.
  - Production/silkscreen: `cpl_excludes_dnp`, `cpl_designator_unique`, `gerber_members_nonempty`, `bom_supplier_part_present`, `pcb_silkscreen_over_via`.
- Parameter semantic validation (`coverage_intent_error`), `KIND_SPECS`/`PARAM_TYPES` entries, netlist-dependency registration, Skill catalog `assertion-catalog-140.md`, and per-kind positive/negative tests.
- `PcbPad.hole_type` exposes SLOT hole metadata; `pcb_pad_annular_ring` reports slotted pads as UNVERIFIABLE instead of applying the round-hole formula.

### Changed

- Baseline regenerated: 140 assertion kinds, 980 unit tests, 9 runnable cases; README/skill docs and submission snapshot numbers synchronized.

## [0.4.0] — 2026-12-16

First public GitHub release. Highlights:

### Added

- **Assertion engine**: 120 assertion kinds spanning schematic topology, bus/interface protection, power/analog/reset safety, high-speed multi-layer SI/PI, PCB DFM/HV safety/SMT yield, and production/BOM/runtime evidence.
- **Real evidence sources**: zero-dependency readers for exported netlist / BOM / CPL / Gerber, `.epcb2` PCB geometry, plus `lceda-pro` CLI runtime evidence (ERC/DRC/overlap/stackup/library/production) with hash-guarded archives.
- **CLI**: `run`, `generate`, `inject`, `quality`, `crosscheck`, `repair`, `handoff`, `watch`, `runtime`, `format-check`, `kinds --json/--describe`, `doctor`.
- **Multi-model assertion generation**: intent → assertions with engineering evidence digest, anti-blindspot prompt, static coverage audit and zero-definition-ERROR dry-run repair loop. Four-vendor evaluation across three board types (2-layer / 6-layer / 8-layer) plus a new 2-layer RC low-pass board (`upstream-rc-filter`).
- **Multi-model cross-check**: blind review, disagreement escalates to human review, engine verdicts never flipped. 2026-12-16 full 5-vendor coverage of all 74 current assertions in cases 1 & 5 (370 live calls, 0 failed/incomplete).
- **Read-only MCP server** (`mcp/assertboard_mcp.py`, 8 tools) and an Agent Skill package (`skill/assertboard/`).
- **9 runnable cases** including both official contest tutorial boards (`prompt-badge-4layer`, `official-6layer-esp32p4`) and six-layer / eight-layer high-speed boards.
- **Docs & tooling**: baseline numbers auto-sync (`tools/sync_doc_numbers.py`), `tools/check_submission.py` 31-item checklist, CI workflow, `tools/check_kind_test_coverage.py` (120/120 evaluator coverage guard).

### Changed

- `lcsc_reselection` / `runtime_lcsc_reselection`: declared fields must match on **both** project and library sides; otherwise `UNVERIFIABLE`. Case 5 `PB-21` and case 1 `B1-27` moved from `PASS` to `UNVERIFIABLE`.
- Cross-check reason–verdict conflict detector: fixes for four classes of Chinese phrasing false positives, with regression tests.

### Fixed

- `bom_footprint_match` / related assertions no longer vacuously PASS when `compared = 0`; unknown designators become `UNVERIFIABLE`.
- Netlist parse failures degrade to `UNVERIFIABLE` instead of crashing.
- `generate` now supports case layouts where the EDA project lives under `<case>/project/`.

### Known issues

- Case 1 assertion `B1-20` has a description/parameter mismatch (description asks for U2 DC↔TH through RB, parameters only check `U2.7` and `R4.1` on `N2_DC`). Engine says `PASS`, 5/5 blind reviewers said `FAIL`. Kept unchanged pending design-owner decision; see `docs/crosscheck-runs/README.md` §四之七 and §八 item 14.

## [0.3.0] — earlier dev milestone

- Expanded from 59 to 120 assertion kinds with full coverage tests.
- Added official six-layer AI board case `official-6layer-esp32p4`, runtime-only evidence support and `pcb_name` / `sch_name` selectors.
- Added `assertboard kinds --json / --describe`, MCP `describe`, and KIND_SPECS consistency guard.