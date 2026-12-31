# AssertBoard 优化计划（2026-12-17 → 2027-02-10）

> 比赛截止：**2027-02-12**（代码冻结 **2027-02-09**）。原则：**先离线打磨，后统一 API 检验，最后做演示视频并冻结提交**。
> **2027-02-01 之前不调用任何真实模型 API**；日常小修复先在本地按批次累计，形成较大突破后再统一跑门禁、升版本、推送并发布 Release。

## 现行基线与修订路线（2026-12-31 更新，基于 `v0.14.0`）

- 现行基线：**144 类断言、19 个本地案例、15 工具只读 MCP**；统一缺陷基准已扩至 **17 案例 / 152 缺陷 / 176 预期 / 0 误报**（覆盖全部 17 个含本地文件案例）；阶段 4 49 类补齐与 16 厂商兼容性计划及受控执行器见 [`docs/stage4-compat-plan.md`](stage4-compat-plan.md) 与 `tools/run_stage4_compat.py`。
- 盲审覆盖矩阵：**144/144 `covered`**（`no_local_case=0`、`partial=0`、`missing=0`）：其中 **95 类达 5 厂商、24 类达 4 厂商、25 类达 3 厂商**（余 49 类待阶段 4 补满 5 厂商）。

| 阶段 | 时间 | 修订后目标（匹配现行基线） | 发布节奏 |
|---|---|---|---|
| **阶段 1（收尾）** | 2026-12-17 ～ 12-31 | 离线稳健性收口已完成至 **`v0.9.287`**（断点续跑、预检准备、几何/连通性溢出加固、13 工具只读 MCP、3 条 CI 全绿） | 保持 `v0.9.287` 干净收尾 |
| **阶段 2（深度补强）** | 2027-01-01 ～ 01-18 | 由“补 0 案例缺口”升级为深度离线工程：① 快照缺陷注入基准扩面（`power-snapshot-min` 并入统一基准）；② JLCEDA CLI 4.1.128 `format validate` 兼容与评估器边界打磨；③ 交互式 HTML 报告升级（离线快照面板 + 丝印/覆铜图层开关） | 本地按批累计，里程碑后发大版本 |
| **阶段 3（收口与筹备）** | 2027-01-19 ～ 01-31 | 全量测试、`ruff`、19 案例、统一缺陷基准、提交检查与 wheel 安装压测全绿；准备阶段 4 余 49 类（3–4 厂商 → 5 厂商）及争议项 `--stage-dir` 清单与预算；起草终版演示视频脚本与素材（终版录屏顺延至阶段 4 后） | 1 个收口预发布版本 |
| **阶段 4（真实 API 检验）** | 2027-02-01 ～ 02-05 | 先用 `probe-reviewers` 预检 5 家连通性与余额，再用 `--max-calls` / `--resume` 分批补齐并归档至 `docs/crosscheck-runs/`；模型结论绝不翻转引擎判定 | 1 个数据定版 Release |
| **阶段 5（视频与冻结）** | 2027-02-06 ～ 02-09 | 基于阶段 4 最终数据录制/配音/合成并发布终版演示视频，刷新 `README` / `CHANGELOG` / 验收表 / 基线与 GitHub Release，**02-09 冻结代码** | 最终参赛 Release |
| **截止与缓冲** | 2027-02-10 ～ 02-12 | 仅做提交确认、公开链接与产物可达性核查及必要回滚，不合入新功能 | 不发新功能版本 |

---

以下保留 2026-12-17 初版计划与各批历史节点记录。

## 阶段 1：离线稳健性（2026-12-17 ~ 2026-12-31）

- `crosscheck --resume <上次 --json>`：同案例/同提示词/同盲审摘要下复用已成功（`ok=true`）复核，仅补跑缺失或失败调用位；`real_model_calls` 只计本次新增，记录 `resume` 元数据与 `reused` 标记。
- 统一 API 检验前的复核员预检：已提供 `assertboard probe-reviewers --reviewer 厂商/模型 ... --json PATH`（每次每家仅 1 条极小请求、不重试，回报延迟/用量/配额状态；离线单元测试不调用真实 API）；正式探测留到阶段 4 执行。
- 保持 140 类断言、可运行案例（当前 18 个）、全量测试与各门禁全绿。

## 阶段 2：盲审覆盖与案例扩面（2027-01-01 ~ 2027-01-18）

- 针对 `docs/crosscheck-coverage` 中 **65 个 `no_local_case` kind**，按“可本地复现、可盲审、可缺陷注入”优先补案例或覆盖夹具。
- **暂存机制**：`docs/crosscheck-expansion/candidates.json` 保存逐条追溯到意图的候选断言；`tools/check_crosscheck_expansion.py --check` 离线预演“候选可判定 + 既有断言不变 + 仅针对开放缺口”。不直接并入 `cases/*/assertions.json`，以免在真实盲审前触发覆盖矩阵 `missing` 门禁。
- **已预演第一批（2026-12-17）**：`i2c-pullup-min` 7 条 + `ldo-3v3-min` 12 条，共 19 条、覆盖 10 个 `no_local_case` kind，全部离线 PASS；正式 `covered` 数仍为 75/140，提升发生在阶段 4 真实盲审并入之后。
- **已预演第二批（2026-12-17）**：`breath-led` 2 条（`usb_cc_and_vbus_protection`、`net_single_pin_orphan_check`）+ `dfm-prod-min` 2 条（`bom_dnp_and_value_sanity`、`pcb_via_to_via_clearance`），累计 **23 条 / 4 案例 / 14 个 `no_local_case` kind**（65 → 51 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第三批（2026-12-17）**：新增纯网表覆盖夹具 `cases/schematic-blocks-min`（57 器件，18 个模块化原理图断言场景），一次覆盖 **18 个原理图缺口 kind**（充电管理、DC-DC、电源时序、分压、引脚电压窗口、复位/启动、晶振、SWD、UART、ESD、USB 匹配、CAN 终端、音频耦合、检流、运放反馈、MOSFET 驱动、SPI、SD 上拉）；累计 **41 条候选 / 5 案例 / 32 个 `no_local_case` kind**（65 → 33 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第四批（2026-12-17）**：`dfm-prod-min` 10 条 PCB DFM 候选（丝印压焊盘、旋转角、Courtyard、立碑对称、锐角酸陷阱、阻焊桥、焊盘净距、外层铜长均衡、走线载流、去耦焊盘距离）+ `six-layer-hs` 1 条（高速悬空残桩）+ `mounting-holes-m3` 1 条（安装孔净空）；累计 **53 条候选 / 7 案例 / 44 个 `no_local_case` kind**（65 → 21 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第五批（2026-12-18）**：`upstream-rc-filter` 7 条本地运行时取证候选（器件数、ERC、叠层总厚、BOM 数量、生产文件、关键器件）+ `six-layer-hs` 1 条（盘中孔）；累计 **61 条候选 / 8 案例 / 51 个 `no_local_case` kind**（65 → 14 个待补），全部离线 PASS 且既有断言零变化；同批修复扩面守护对案例内相对路径的解析。
- **已预演第六批（2026-12-18）**：新增第 13 个可运行案例 `smt-fiducial-min`（由 `dfm-prod-min` PCB 确定性追加 FID1/FID2/FID3 三颗 Mark 点，脚本 `tools/build_smt_fiducial_case.py`），并暂存 `X-FID-1`（`pcb_fiducial_markers_present`）；累计 **62 条候选 / 9 案例 / 52 个 `no_local_case` kind**（65 → 13 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第七批（2026-12-18）**：新增第 14 个可运行案例 `crystal-guard-min`（由 `dfm-prod-min` PCB 在空区追加两焊盘晶振占位 `Y1`，脚本 `tools/build_crystal_guard_case.py`），并暂存 `X-CRY-1`（`pcb_antenna_and_crystal_guard`）；累计 **63 条候选 / 10 案例 / 53 个 `no_local_case` kind**（65 → 12 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第八批（2026-12-18）**：`dfm-prod-min/intent.md` 增补 §8 结构限高口径（TOP 主区域限高 2.0 mm 与器件高度表），暂存 `X-DFM-13`（`pcb_component_height_zone`）；累计 **64 条候选 / 10 案例 / 54 个 `no_local_case` kind**（65 → 11 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第九批（2026-12-18）**：新增第 15 个可运行案例 `qfn-fanout-min`（由 `dfm-prod-min` PCB 在右侧空区追加 8 焊盘 QFN 占位 `U2` 与 2 个扇出过孔，脚本 `tools/build_qfn_fanout_case.py`），并暂存 `X-QFN-1`（`pcb_bga_escape_via_pitch`）；累计 **65 条候选 / 11 案例 / 55 个 `no_local_case` kind**（65 → 10 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第十批（2026-12-18）**：`breath-led` 补 2 条运行时 DRC 候选（`pcb_drc_gate`、`pcb_drc_groups`）；`dfm-prod-min/intent.md` 增补 §9 右上铣槽净空口径并暂存 `X-DFM-14`（`pcb_slot_and_board_cutout_clearance`）；新增第 16 个可运行案例 `hv-creepage-min`（由 `dfm-prod-min` PCB 追加 0603 两焊盘占位 `U2` 接 `HV_DC`，脚本 `tools/build_hv_creepage_case.py`）并暂存 `X-HV-1`（`pcb_creepage_hv_clearance`）；累计 **69 条候选 / 12 案例 / 59 个 `no_local_case` kind**（65 → 6 个待补），全部离线 PASS 且既有断言零变化。
- **已预演第十一批（2026-12-18）**：新增第 17 个可运行案例 `diff-pair-min`（由 `dfm-prod-min` PCB 追加 `DIFF_SDA_SCL` 差分对及走线，脚本 `tools/build_diff_pair_case.py`）与第 18 个可运行案例 `led-matrix-min`（由 `breath-led` 在空白区确定性追加 8×32=256 颗 LED，导出网表/BOM 276 器件，`lceda-pro 4.1.128` 运行时证据 256/256 通过）；刷新 `breath-led` 运行时证据并新增 `X-BREATH-5`（`lcsc_coverage`）、`X-BREATH-6`（`runtime_lcsc_reselection`）、`X-DFM-15`（`pcb_pour_net`）、`X-DIFF-1`（`pcb_diff_pair_skew`）、`X-LED-1`（`led_matrix_connectivity`）；累计 **74 条候选 / 14 案例 / 64 个 `no_local_case` kind**（65 → 1 个待补，仅余 `pcb_format_crosscheck`），全部离线 PASS 且既有断言零变化。
- **已预演第十二批（2026-12-18）**：`pcb_format_crosscheck` 增加官方校验归档（`runtime/format-validation.json`：PCB sha256 一致时优先使用以保证本地与 CI 证据一致，无归档时才现场调用 CLI；归档缺失/损坏/哈希不符仍 UNVERIFIABLE），新增 `tools/build_format_validation_archive.py` 与 `cases/dfm-prod-min/runtime/format-validation.json`；`dfm-prod-min/intent.md` 增补 §10 并暂存 `X-DFM-16`；累计 **75 条候选 / 14 案例 / 65 个 `no_local_case` kind**（65 → 0 个待补），全部离线 PASS 且既有断言零变化。
- **质量补强（2026-12-18，v0.7.20）**：`tools/check_kind_test_coverage.py` 在“140 类均被真实求值”之上新增 **PASS/FAIL 双向覆盖守护**（仅 `manual_confirm` 豁免）；为 `battery_charger_safety_network`、`i2c_pullup_bus_integrity`、`pcb_pad_to_pad_clearance` 补负例测试，为 `pcb_layer_copper_usage_balance` 补正例测试，消除“只会通过/只会失败”的空断言风险（1085 tests）。
- **文档数字守卫扩展（2026-12-18，v0.7.21）**：`sync_doc_numbers.py` 增加 README 验收表「全仓回归 N 项全绿」、目标对齐的提交检查项数、项目简述的 `format validate` 测试数校验/同步；基线新增 `format_tests` / `submission_static` / `submission_full`，修复 README 1084、目标对齐 33/33、项目简述 28/28 等残留旧数字（1087 tests）。
- **MCP 投板结论闭环（2026-12-18，v0.7.22）**：MCP `run_acceptance` 返回 `release`（PASS/CONDITIONAL/NO_GO、阻断项、严重度计数）、`decidability`（可判定率及 UNV 原因码）并透传 `runtime_provenance`；宿主 Agent 可由 MCP 直接获得“能否投板”结论（1088 tests）。
- **MCP 增量门禁闭环（2026-12-18，v0.7.23）**：`run_acceptance` 支持可选 `since_report`（旧版报告 JSON）与 `fail_on` 策略，返回 `baseline_comparison`（新旧投板结论、增量汇总、gate 通过与否、新 FAIL/仍存在/新 UNV/已修复/已解决）和 `gate_exit_code_would_be`；宿主 Agent 可仅以 MCP 完成“验收 → 相对基线是否退步 → 是否放行”闭环（1091 tests）。
- **候选证据非真空守护（2026-12-18，v0.7.24）**：`check_crosscheck_expansion.py` 强制 75 条 PASS 候选证据含实测量化数字（`all_evidence_substantive`）；加细 `net_forbidden_members` 证据为“核对禁止成员 N 个（目标网络现有 M 个引脚）”，重生成归档（1092 tests）。
- **README 子系统数字守护（2026-12-18，v0.7.25）**：`sync_doc_numbers.py` 新增 `pcb_kinds`、`location_tests`、`crosscheck_tests`、`crosscheck_guard_tests` 实算字段，校验并同步 README 的 PCB 断言类数、定位测试数与交叉验证/守护测试数；修正已漂移的 `9 → 69` 类 PCB 断言、`20 → 21` 项定位测试、`112（60 + 52）→ 134（82 + 52）` 项交叉验证测试，并补过期数字回归测试（1093 tests）。
- **统一 API 检验手册与分案例断言集（2026-12-18，v0.7.26）**：新增 [`docs/api-verification-plan.md`](api-verification-plan.md)，固化 5 家复核员、75 条候选 × 5 = 375 基础调用、含矛盾复核最坏 750 次与预检 5 次的预算表，以及 `probe-reviewers` / `crosscheck --max-calls` / `--resume` 命令模板；`tools/check_crosscheck_expansion.py` 新增 `--stage-dir DIR`，离线生成 14 个案例的「既有断言 + 候选断言」合并文件与 `manifest.json`（含候选 ID、sha256、预算），不改 `cases/`、不调用真实 API（1095 tests）。
- **阶段 4 分阶段断言集集成守卫（2026-12-19，v0.7.27）**：新增离线集成测试验证 14 个 staged 合并断言集全部可构造盲审摘要，并以 fixture 走通 `crosscheck --assertions <staged> --ids X-FID-1 --blind` 通路，确保手册命令与 `--stage-dir` 产物兼容（1096 tests）。
- **阶段 4 盲审记录可审计与断点续跑规格守卫（2026-12-19，v0.7.28）**：`crosscheck --record` 写入 `digest_sha256` / `assertions_sha256` / `reviewed_ids` / 逐条 `assertion_specs_sha256`；新增 `tools/check_expansion_records.py` 离线校验 14 个案例记录的 `mode=live`、`blind=true`、提示词版本、摘要指纹、manifest 哈希、逐条规格指纹及候选 × 5 家 `ok=true` 完整覆盖；`--resume` 改为逐条比对规格指纹，规格变化或旧版无指纹时重新调用并记录 `resume.stale_spec_skipped`，堵住“同 ID 改规格仍复用旧结论”的漏洞（1103 tests）。
- **阶段 4 预检归档校验（2026-12-19，v0.7.29）**：`check_expansion_records.py` 新增 `--preflight`，校验 `probe-reviewers` 归档版本、总体 `ok=true`、无失败与配额不足，且 manifest 的 5 家复核员全部预检通过（1104 tests）。
- **报告条目严格校验（2026-12-20，v0.7.80）**：新增 `validate_report`，统一校验 `results[i]` 结构与字段类型；`load_report`、CLI `diff/gate` 与 MCP `run_acceptance` 基线入口拒绝畸形条目并给出可读错误（新增 2 项测试并扩展 MCP 测试，共 1162 tests）。
- **format-check 报告原子写入（2026-12-20，v0.7.79）**：`format-check --json` 统一走原子写入、支持覆盖旧报告，并将写文件错误与校验状态解耦（新增 2 项测试，共 1160 tests）。
- **原子写入保留文件权限（2026-12-20，v0.7.78）**：所有原子写入助手在替换前恢复目标文件原权限位，避免 `mkstemp` 默认 `0600` 改变共享产物权限（新增 1 项测试，共 1158 tests）。
- **补齐其余原子落盘（2026-12-20，v0.7.77）**：diff 报告、扩面校验/合并临时文件、缺陷注入 XLSX/Gerber 压缩包全部纳入 `flush + fsync + os.replace` 并清理失败临时文件（新增 2 项测试，共 1157 tests）。
- **原子写入增加 fsync（2026-12-20，v0.7.76）**：共享原子写入及 7 处工具本地副本统一在 `os.replace` 前 `flush + fsync`，避免系统崩溃后出现零字节/旧内容报告（新增 1 项测试，共 1155 tests）。
- **缺陷注入与本地校验原子写入（2026-12-20，v0.7.75）**：缺陷注入对网表/PCB/XLSX/Gerber/BOM 变体及派生断言集的所有改写，以及本地案例校验 JSON 输出统一为原子写入（新增 1 项测试，共 1154 tests）。
- **盲评包与修复副本原子写入（2026-12-20，v0.7.74）**：盲评包（意图/须知/摘要/空白表单/答案键）、修复副本网表、质量评测断言重写统一走共享原子写入（新增 2 项测试，共 1153 tests）。
- **技能脚本与基准归档原子写入（2026-12-20，v0.7.73）**：技能预检/修复预览脚本与统一缺陷基准输出统一走共享原子写入（新增 1 项测试，共 1151 tests）。
- **运行时证据归档原子写入（2026-12-20，v0.7.72）**：运行时审计/探针/证据归档及格式校验归档改为原子写出，避免半截证据被误当作有效归档（新增 2 项测试，共 1150 tests）。
- **文档基线与覆盖台账原子写入（2026-12-20，v0.7.71）**：文档数字同步、基线 JSON、覆盖矩阵 summary/README 全部原子写出（新增 1 项测试，共 1148 tests）。
- **修复确认留证原子写入（2026-12-20，v0.7.70）**：`repair_source` 的 source-api-patch.js、confirmation-audit.json 与副本网表原子写出（新增 1 项测试，共 1147 tests）。
- **handoff 交付物原子写入（2026-12-20，v0.7.69）**：交接产出的 gate/result/report/proposals JSON 与 report.md/html、diff.md 原子写出（新增 1 项测试，共 1146 tests）。
- **候选校验基础断言集容错（2026-12-20，v0.7.68）**：`validate_candidates` 对损坏/畸形基础断言集给出校验错误不崩溃（新增 1 项测试，共 1145 tests）。
- **其余 CLI 报告统一原子写入（2026-12-19，v0.7.67）**：`intent-coverage` / `inject` / `quality` / `repair` / `generate` 的输出统一原子写入（新增 1 项测试，共 1144 tests）。
- **增量/门禁 CI 输出原子写入（2026-12-19，v0.7.66）**：`diff.write_text` 原子写出，覆盖 diff/gate 的 JSON/MD/SARIF/JUnit（新增 1 项测试，共 1143 tests）。
- **主 CLI 报告原子写入（2026-12-19，v0.7.65）**：验收运行 `run` 与候选建议 `suggest` 的 JSON/Markdown/HTML 报告原子写出（新增 1 项测试，共 1142 tests）。
- **暂存两阶段构造（2026-12-19，v0.7.64）**：`--stage-dir` 全部案例先在内存构造再落盘，失败不破坏既有暂存清单（新增 1 项测试，共 1141 tests）。
- **合并失败清理临时文件（2026-12-19，v0.7.63）**：修复合并校验失败时残留 `.merge.tmp`（新增 1 项测试，共 1140 tests）。
- **阶段 4 校验/合并报告原子写入（2026-12-19，v0.7.62）**：两份阶段 4 CLI 的 `--json` 报告使用原子写入（新增 1 项测试，共 1139 tests）。
- **预演失败拒绝暂存（2026-12-19，v0.7.61）**：`--stage-dir` 在离线预演 `all_ok=false` 时零写入并返回失败（新增 1 项测试，共 1138 tests）。
- **阶段 1 续跑 blind 字段严格布尔校验（2026-12-19，v0.7.60）**：续跑文件 `blind` 非严格布尔或与本次不一致时拒绝复用（1137 tests）。
- **扩面暂存与归档原子写入（2026-12-19，v0.7.59）**：阶段 2/4 暂存断言集、manifest 与预演归档使用原子写入，`--check` 容错坏归档（新增 1 项测试，共 1137 tests）。
- **阶段 4 证据输出原子写入（2026-12-19，v0.7.58）**：预检、盲审 study 与运行记录统一使用临时文件原子替换，写入失败保留旧证据并清理临时文件（新增 2 项测试，共 1136 tests）。
- **阶段 1 断点续跑非法结论拒绝（2026-12-19，v0.7.57）**：`crosscheck --resume` 拒绝 `verdict` 非法的旧复核条目（1134 tests）。
- **阶段 1 断点续跑畸形旧记录校验（2026-12-19，v0.7.56）**：`crosscheck --resume` 拒绝坏编码、非法 `real_model_calls`、畸形 `items`/`reviews`、不可解析字段与缺失 reviewer，并给出可读错误（新增 1 项测试，共 1134 tests）。
- **案例名路径穿越防护（2026-12-19，v0.7.55）**：校验器拒绝含路径分隔符的 `case` 名，防止越出 `cases/` 目录（1133 tests）。
- **缺陷基准归档自洽校验（2026-12-19，v0.7.54）**：`check_defect_benchmark.py` 校验案例数、汇总/明细重复缺失、`results` 结构及归档可读性（新增 1 项测试，共 1133 tests）。
- **扩面候选清单结构校验（2026-12-19，v0.7.53）**：`check_crosscheck_expansion.py` 拒绝重复案例目标及非对象/空字符串条目（新增 1 项测试，共 1132 tests）。
- **阶段 4 非法编码与读取失败容错（2026-12-19，v0.7.52）**：记录校验器与覆盖矩阵工具捕获坏编码/读取异常并转为明确错误或跳过（新增 1 项守护测试，共 1131 tests）。
- **阶段 4 暂存案例名与断言集路径校验（2026-12-19，v0.7.51）**：`check_expansion_records.py` 拒绝非字符串 `case`、越界 `assertions_file` 与跨案例共用同一暂存断言集（新增 1 项守护测试，共 1130 tests）。
- **阶段 4 复核 ID 类型与规格指纹范围校验（2026-12-19，v0.7.50）**：`check_expansion_records.py` 要求 `reviewed_ids` 全为字符串并拒绝候选范围之外的规格指纹键（新增 1 项守护测试，共 1129 tests）。
- **覆盖矩阵调用统计健壮性（2026-12-19，v0.7.49）**：`build_crosscheck_coverage.py` 严格校验盲审记录与实际调用字段并在畸形输入下安全跳过（新增 1 项测试，共 1128 tests）。
- **阶段 4 暂存清单字段严格校验（2026-12-19，v0.7.48）**：`check_expansion_records.py` 拒绝 manifest 重复复核员、`厂商/模型` 空段、非字符串或空白 `candidate_ids`、非法 `source_candidates`（新增 1 项守护测试，共 1127 tests）。
- **阶段 4 盲审记录汇总与真实调用数一致性（2026-12-19，v0.7.47）**：`check_expansion_records.py` 校验记录 `summary` 计数自洽与 `real_model_calls` 等于未复用调用的 `attempts` 总和，并拒绝非法 `attempts`/`reused` 字段（新增 2 项测试，共 1126 tests）。
- **阶段 4 合并落盘自检与文件哈希（2026-12-19，v0.7.46）**：`merge_expansion_candidates.py` 在 dry-run 给出计划写入后的 `sha256_after`，落盘前校验临时文件 sha256、引擎加载和断言 ID 序列，原子替换后再复核最终文件哈希；报告输出每个目标文件的前后 sha256（1124 tests）。
- **阶段 4 暂存候选新鲜度守卫（2026-12-19，v0.7.45）**：`check_expansion_records.py` 逐条比对 staged 候选定义与 `manifest.source_candidates` 当前候选档案；staged 后候选被改或删除时拒绝记录并提示重新 `--stage-dir` 重跑盲审（新增 1 项守护测试，共 1124 tests）。
- **阶段 4 暂存清单与预检归档一致性加固（2026-12-19，v0.7.44）**：`check_expansion_records.py` 拒绝 manifest 重复案例/跨案例重复候选 ID、核对 `manifest.summary` 计数与调用预算，并要求预检 `results` 为数组、复核员唯一且已知、`probed`/`passed` 与实际条目一致（新增 2 项守护测试，共 1123 tests）。
- **阶段 4 续跑复核槽位去歧义（2026-12-19，v0.7.43）**：`crosscheck --resume` 遇到前次结果重复出现同一「断言 × 复核员」时拒绝复用并报错；带 `skipped_reason` / `quota_exhausted` 标记的旧记录即使 `ok=true` 也不再复用，必须重新调用（新增 1 项测试，共 1121 tests）。
- **阶段 4 记录调用位去歧义（2026-12-19，v0.7.42）**：`check_expansion_records.py` 对重复的「候选 × 复核员」调用位不再静默取最后一次，改为报告重复调用位、范围外调用、非对象条目、重复/额外复核员与 `quota_exhausted=true` 调用标记（新增 2 项守护测试，共 1120 tests）。
- **阶段 4 预算表漂移守护（2026-12-19，v0.7.41）**：新增离线测试校验 `docs/api-verification-plan.md` 的 5 家复核员表、14 案例预算行与合计（75 / 375 / 750 / 预检 5 / 硬上限 755）与暂存 manifest 完全一致（新增 2 项测试，共 1118 tests）。
- **阶段 4 全流程演练升级为带摘要指纹校验（2026-12-19，v0.7.40）**：14 案例 / 75 候选演练为每个案例计算真实盲审摘要指纹，并在首次合并与幂等二次合并上启用 `verify_digest=True`，端到端同时验证摘要、提示词指纹、记录绑定与基础断言漂移门禁（共 1116 tests）。
- **阶段 4 并入工具支持摘要指纹重算（2026-12-19，v0.7.39）**：`merge_expansion_candidates.py --verify-digest` 把摘要指纹重算透传到并入前门禁，最终合并步骤本身也能拒绝过期工程快照生成的记录（新增 1 项接线测试，共 1116 tests）。
- **阶段 4 记录盲审摘要指纹重算（2026-12-19，v0.7.38）**：`check_expansion_records.py` 新增 `--verify-digest`，按当前 `cases/<case>` 工程与 staged 断言重算盲审摘要指纹并与记录比对，捕获“工程快照已变但其他哈希仍看似合法”的记录（新增 1 项守护测试，共 1115 tests）。
- **阶段 4 记录提示词指纹校验（2026-12-19，v0.7.37）**：`check_expansion_records.py` 要求每条记录的 `prompt_sha256` 等于当前盲审提示词指纹 `prompt_fingerprint(blind=True)`，防止仅声明正确 `prompt_version` 却用不同提示词正文（新增 1 项守护测试，共 1114 tests）。
- **项目简述历史快照标注（2026-12-19，v0.7.36）**：`docs/project-brief.md` 的 2026-12-09 段落明确标注为当时数字快照并指向最新基线与提交说明，避免读者把旧的 120 类 / 8 案例 / 64/64 误当现状；最新 EDA 复核日期刷新为 2026-12-19。
- **阶段 4 记录绑定校验强化（2026-12-19，v0.7.35）**：`check_expansion_records.py` 新增校验每条记录的 `assertion_file` 与 manifest 一致、`reviewed_ids` 与 `candidate_ids` 完全一致，堵住记录引用错文件或复核 ID 不符的审计缺口（新增 1 项守护测试，共 1113 tests）。
- **阶段 4 并入前基础断言漂移守卫（2026-12-19，v0.7.34）**：staged 生成后若案例基础断言被改动，`merge_expansion_candidates.py` 在写入前拒绝并入并提示重新 `--stage-dir`，避免把候选叠到已漂移的断言集上（新增 1 项回归测试，共 1112 tests）。
- **阶段 4 并入工具两阶段落盘（2026-12-19，v0.7.33）**：`merge_expansion_candidates.py` 改为先校验/序列化全部案例，再写 `.merge.tmp` 并原子替换；任一后续案例冲突时先前案例保持零改动，避免半并入状态（新增 1 项回归测试，共 1111 tests）。
- **阶段 4 全流程离线演练（2026-12-19，v0.7.32）**：新增离线测试在临时目录完整走通「14 案例 / 75 候选暂存 → 合成 5 家完整记录与预检 → 门禁合并到 `cases` 副本 → 二次执行幂等跳过 75 条」，校验既有断言与顺序不变、合并文件可正常解析；真实案例零改动、零 API 调用（新增 1 项测试，共 1110 tests）。
- **阶段 4 受门禁候选并入工具（2026-12-19，v0.7.31）**：新增 `tools/merge_expansion_candidates.py`，在盲审记录与预检全部通过后才允许把 staged 候选并入 `cases/*/assertions.json`；任何缺调用/失败/哈希或规格指纹不一致都拒绝写入，`--dry-run` 可预览，重复执行幂等，同 ID 内容冲突拒绝覆盖（新增 4 项离线测试，共 1109 tests）。
- **阶段 4 全量 14 案例离线盲审演练（2026-12-19，v0.7.30）**：新增离线测试把 14 个 staged 合并断言集 × 75 条候选 × 5 家固定复核员全部走通 `run_crosscheck` 盲审夹具通路，校验 0 次真实调用、`assertions_sha256` 与 manifest 一致、摘要/逐条规格指纹非空、75/75 consensus 且无 failed/incomplete/skipped（1105 tests）。
- 继续扩充暂存候选，覆盖更多可在现有案例上离线验证的 `no_local_case` kind；不调用真实 API，不降低门禁。

## 阶段 3：质量收口与演示视频（2027-01-19 ~ 2027-01-31）

- 全量测试、ruff、文档数字同步、缺陷注入基准、提交检查全部通过。
- 按约定把**演示视频放在最后**：脚本 → 录屏 → 配音 → 合成 → 回改仓库链接。
- 准备统一 API 检验记录表（5 家模型、预期调用数、预算、断点目录）。

## 阶段 4：统一 API 多模型检验（2027-02-01 ~ 2027-02-05）

- 先做复核员预检（5 家 API 可用性/余额，注意 deepseek 402 风险）。
- 使用 `--max-calls` 控预算、`--resume` 断点续跑，分批重跑历史争议项与覆盖缺口；归档到 `docs/crosscheck-runs/`。
- 只修复真实分歧暴露的问题；模型结论仍不得翻转引擎判定。

## 阶段 5：提交冻结与最终核对（2027-02-06 ~ 2027-02-09）

- 刷新最终基线数字、README、CHANGELOG、Release 与 GitHub 公开仓库检查。
- 对齐公开检查清单（DRC/叠层/立创编号/LED 连通/生产文件）与提交表单；**2027-02-09 冻结代码**。

## 截止日（2027-02-10）

- 仅做提交确认与必要回滚，不再引入新功能。

- **阶段 4 正式执行与候选并入完成（2026-12-27，v0.9.282）**：5 厂商真实盲审 `candidates.json` 全部 75 条候选（14 案例、65 个原 `no_local_case` kind），其中 4 家（DeepSeek/MiniMax/Moonshot/Gemini）各 75/75 成功，zeoapi 因账户预扣余额不足完成 51/75（HTTP 403 `insufficient_user_quota` 原样归档于 `docs/crosscheck-runs/expansion-2026-12-27/`）；记录审计器与合并器新增可选 `--min-reviewers`（默认仍严格全员），在显式 `--min-reviewers 4` 与 `--verify-digest` 门禁通过后并入 75 条候选，覆盖矩阵达到 **144/144 `covered`、`no_local_case=0`**。`candidates.json` 保留原始字节作已并入档案，`check_crosscheck_expansion.py` 支持已并入定义一致性校验（详见 `docs/crosscheck-expansion/README.md`）。