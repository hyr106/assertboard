# 目标验收表

`#嘉立创EDA AI生态热身赛`
`#嘉立创EDA CLI API AI硬件开发工具生态热身赛`

> 本表是 AssertBoard 的**验收契约**：每一行声明本项目承诺交付什么、如何判定、依据什么判定。
> 判定依据均来自 2026-12-04 赛前练习的实测结果（见 `docs/practice-log.md`），不含未经实测的承诺。
>
> **状态图例**：`✅ 已完成` · `🔨 开发中` · `⬜ 未开始` · `⚠️ 不可机械判定（需人工确认）`

## 2026-12-17 新增验证（v0.7.0：现场增量闭环 + 新 20 类断言盲审 + 元数据）

| 立项目标 | 本轮结果 | 可复核依据 |
|---|---|---|
| 新 20 类断言全覆盖盲审 | `dfm-prod-min` 全量 54 条（含 `DFM-01..19` 覆盖 19 个新 kind）+ `ldo-3v3-min` `D1-11`（`led_current_limit_resistor`）：5 厂商真盲审共 **55 条 × 5 家 = 275 次真实调用，0 失败 / 0 不完整**，40 一致 / 15 分歧（全部自动升级人工，引擎判定零翻转；`D1-11` 5/5 一致 PASS） | [`docs/crosscheck-runs/v6-5vendor/`](crosscheck-runs/v6-5vendor/README.md) · 第四节之八 |
| 版本增量门禁接入 `handoff` / `watch` | 自动发现同断言集上一版报告；写 `diff.json` / `diff.md` 与 `gate.json["incremental"]`（相对路径 `baseline_report`）；新增 `--since` / `--fail-on`；真实 `lceda-pro 4.1.128` 两版 `watch` 现场闭环：rev-1 5 PASS / 3 FAIL → rev-2 7 PASS / 1 FAIL（自动增量 0 新 FAIL，修复 RC-2/RC-3；全量门禁仍因存量 RC-8 阻断） | [`docs/end-to-end-handoff-live/`](end-to-end-handoff-live/README.md) · [`docs/ci-gate.md`](ci-gate.md) · `tests/test_handoff.py` 12 项 |
| 真实安装孔样例与负例 | 第 11 个案例 `mounting-holes-m3`：真实 H1/H2 独立 M3 安装孔（3.2 mm 孔径），显式位号与无位号前缀扫描两条断言 **2/2 PASS**；6 项正/负例覆盖缺孔、孔径过大/过小、数量不足；`dfm-prod-min` 的 `DFM-08` 保留为历史回归并指向新案例 | `cases/mounting-holes-m3/` · `tests/test_mounting_holes.py` · `tools/build_mounting_holes_case.py` |
| LED 限流电阻判定收紧 | `led_current_limit_resistor` 要求串联电阻另一端网络除该电阻外至少还有其它器件引脚，防止单端悬空真空通过；补正常/单端悬空/GPIO 串联用例；F27 注入复跑 1/1 检出 `D1-11` | `tests/test_coverage_140.py` · `src/assertboard/inject.py` |
| 断言元数据与模板包说明 | `kinds --json` / `--describe` 增加 `severity` / `severity_label`、7 个 `unverifiable_reason_codes`（标签 + 补齐建议）与 `suggest_templates`；144 类目录补默认严重度列、UNV 原因码表与 6 个 `suggest` 模板包说明；Skill 文档同步 | `skill/assertboard/references/assertion-catalog-144.md` · `skill/assertboard/SKILL.md` · `tests/test_kinds_spec_cli.py` |
| 演示报告刷新与全量回归 | `docs/demo-reports/*.html` 与 `docs/assets/report-preview.png` 刷新为 v0.6+ 格式（含投板结论、可判定率、风险分级）；全量回归 **1023 项全绿**，`check_submission.py` 静态 **22/22**、全量 **33/33**，`sync_doc_numbers.py --check` **8/8**，`ruff` 全绿 | `docs/demo-reports/` · `docs/baselines/current.json` |

## 2026-12-26 新增能力（v0.9.278：器件离线快照 + GitHub 生态补全）

| 目标 | 实现与证据 | 可复核依据 |
|---|---|---|
| 贴片库存 / 价格 / EOL 从 UNVERIFIABLE 变为可判定 | 新增离线供应快照 `supply-snapshot.json` 与 `lcsc_supply_status` 断言：库存不足 / EOL / 超预算 FAIL，快照缺失或未覆盖编号仍 UNVERIFIABLE | [`device-snapshots.md`](device-snapshots.md) · `tests/test_snapshots.py` |
| 数据手册 PDF 抽取、降额、热、SPICE | `assertboard datasheet <pdf>` / `assertboard spice <file>` 离线解析；`component_derating` / `thermal_margin` / `spice_operating_point`（额定值与热参数可内联或取自 `datasheet-snapshot.json`） | [`device-snapshots.md`](device-snapshots.md) · `tests/test_snapshots.py` |
| GitHub 生态补全 | 复合 Action 支持 sticky PR 评论；可复用工作流 `reusable-gate.yml`（`workflow_call`）；pre-commit 钩子 `.pre-commit-hooks.yaml`；文档 Action 引用固定 `v0.9.278` | `.github/workflows/reusable-gate.yml` · `.pre-commit-hooks.yaml` · [`ci-gate.md`](ci-gate.md) |
| MCP 工具补全 | 新增只读 `diff_reports` / `gate_report` / `suggest_assertions`（共 11 个，不写文件、不调用模型） | `mcp/assertboard_mcp.py` · `tests/test_mcp.py` |

## 2026-12-09 新增验证（120 类全覆盖断言 + POURED 铜皮孤岛连通 + GitHub CI + 6/8 层案例 + 5 厂商并发盲审 + HTML 可视化 + Source API 门禁）

| 立项目标 | 本轮结果 | 可复核依据 |
|---|---|---|
| **嘉立创 EDA Pro `4.1.128` 升级全链路复验** | 升级本机桌面端至 **`4.1.128.eafc08c8`**，`assertboard doctor` 识别 `bridgeVersion=4.1.128.eafc08c8` / `doctor=OK`；重跑 `tests/test_format_crosscheck.py` **28/28 全绿**，现场刷新 `cases/six-layer-hs`（24/24 PASS）与 `cases/eight-layer-hs`（25/25 PASS）运行时取证（8 步原始 JSON 全部落盘），8 个案例与全仓 **902 项回归测试全绿**。 | [本机验收记录](local-verification.md) · `cases/six-layer-hs/runtime/evidence.json` · `cases/eight-layer-hs/runtime/evidence.json` |
| **Agent 路由 + B1–B10 自审 + 零 ERROR dry-run + 模块化 Skill + 交互 HTML 升级** | 新增 120 类意图驱动 `kind` 路由、B1–B10 静态盲区审计与无结论泄露的零定义 `ERROR` dry-run 闭环；升级 `skill/assertboard/` 为模块化 Skill 包（含 120 类速查、`workflows.md`、`intent-templates.md`、`scripts/preflight.py`、`scripts/repair_preview.py`）；MCP `propose_repairs` 新增可选 `include_regression=true` 临时副本回归预览；单文件 HTML 报告新增**逐铜层独立开关**、**网表检索与双向高亮**及 **`@media print` PDF 打印排版**；在 6 层 + 8 层高速板完成 4 厂商跨板型量化实测（全部 0 参数 ERROR，三板型 31 缺陷累计 `gemini-4-neon` 31/31、`kimi-k3` 31/31、`minimax-m4` 30/31、`deepseek-chat` 30/31）。 | [6 层 4 厂商报告](model-runs/six-layer-hs/quality.md) · [8 层 4 厂商报告](model-runs/eight-layer-hs/quality.md) · [six-layer-hs.html](demo-reports/six-layer-hs.html) · `tests/test_agent_skill_upgrades.py` |
| 120 类投板前全场景覆盖 + `POURED` 铜皮孤岛连通 + GitHub CI（100 → 120 类） | 新增模块化 `evaluators_extended.py` 补齐最后 20 类高频投板防呆断言：功率/模拟/电源（`mosfet_gate_drive_network`、`opamp_feedback_stability`、`buck_boost_inductor_and_diode`、`battery_charger_safety_network`、`power_sequencing_enable_pull`）、通信/存储/调试（`sd_emmc_bus_pullups`、`audio_rf_ac_coupling_cap`、`debug_swd_jtag_header_present`、`ethernet_usb_differential_termination`、`i2c_pullup_bus_integrity`）、高级 PCB DFM/结构/SI/网表孤立（`pcb_solder_mask_bridge_check`、`pcb_bga_escape_via_pitch`、`pcb_slot_and_board_cutout_clearance`、`pcb_component_height_zone`、`pcb_antenna_and_crystal_guard`、`pcb_stub_trace_max_length`、`pcb_pad_to_pad_clearance`、`pcb_component_rotation_alignment`、`pcb_layer_copper_usage_balance`、`net_single_pin_orphan_check`）；升级 `connectivity.py`/`reference_plane.py` 支持 `POURED.pourFill` 实心铜皮孤岛连通（`include_filled_pours: true`）并新增 `.github/workflows/ci.yml` 自动回归与密钥防泄漏门禁。 | `tests/test_extended_120.py` · `src/assertboard/evaluators_extended.py` · `.github/workflows/ci.yml` |
| 100 类投板前全场景覆盖里程碑（90 → 100 类） | 新增 10 类高频投板防呆断言：电路/接口侧新增 `usb_cc_and_vbus_protection`（Type-C CC1/CC2 独立 5.1kΩ 防短接与 VBUS 去耦）、`can_rs485_termination_present`（120Ω 单/分裂终端）、`reset_rc_and_boot_strap`（MCU NRST RC 与 BOOT 确定电平）、`current_sense_kelvin_and_shunt`（检流电阻与开尔文采样）、`ldo_buck_in_out_caps`（电源芯片输入输出电容与 EN/距离）；PCB 安规/DFM 侧新增 `pcb_creepage_hv_clearance`（高压安规净距）、`pcb_tombstone_pad_symmetry`（小封装阻容热对称防立碑）、`pcb_fiducial_markers_present`（SMT Mark 点数量/板边/非共线）、`pcb_via_to_via_clearance`（孔壁到孔壁最小净距防破壁）、`pcb_silkscreen_over_pad`（丝印压贴片焊盘防虚焊）；100 类求值器/提示词规格/示例参数与 `breath-led`/`ldo-3v3-min` 真实工程全部通过验证。 | `tests/test_hundred_assertions.py` · `src/assertboard/evaluators.py` |
| Agent 生成器与 Skill 反盲区优化（5 厂商 6 模型全过「U2 缺 RB」） | 重构精简 90 类系统提示词（40.3K→18.6K 字符）并加入 5 条通用反盲区铁律；新增第 5 层确定性盲区审计 `audit_assertion_coverage` + 自动自审补漏轮、零依赖 SSE 流式、504/524 自动重试、注册 `gemini` 厂商与按厂商网关覆盖 `ASSERTBOARD_LLM_BASE_URL_<PROVIDER>`，并同步升级 `SKILL.md`。在 `cases/breath-led` 实跑 **5 家厂商 6 款模型**，全部成功检出 **U2 缺 RB** 且 13 种注入缺陷全部达到 **13/13（100%，非 PCB 9/9 + PCB 4/4）**：`gemini-4-neon`（9/9 精准基线 FAIL、0 误报、0 ERROR、13/13）、`minimax-m4`（9/9 精准基线 FAIL、0 误报、0 ERROR、13/13）、`kimi-k3`（9/9 精准基线 FAIL、0 误报、0 ERROR、13/13）、`gpt-6.2-sol`（6/13→13/13，9 FAIL 零误报）、`deepseek-chat`（8/13→13/13）、`deepseek-reasoner`（8/13→13/13，8 FAIL 零误报）。 | [5 厂商 6 模型实测对比](model-runs/breath-led-anti-blindspot/quality.md) · `tests/test_llm_validation.py` |
| 投板前全场景问题覆盖扩展（75 → 90 类） | 新增 15 类确定性断言，覆盖电路拓扑（上下拉、去耦+距离、ESD/TVS、分压比、晶振负载）、总线防呆（UART 交叉、SPI 四线与独立 CS）、电源安全（极性防反接、多电源域防短接）、SMT/DFM（器件包络防撞、盘中孔禁用、安装孔螺帽净空、锐角酸陷阱）、IPC-2221 载流线宽与 BOM 完备性/DNP 校验；在真实 `i2c-pullup-min` 与 `eight-layer-hs` 工程及 18 项专项单测中全绿验证。 | `tests/test_full_coverage_90.py` · [板级与全覆盖断言说明](board-checks.md) |
| 八层高速模板 + 圆弧蛇形等长 + 工程 DFM/DFT 断言（68 → 75 类） | 升级 `pcb.py` 精确解析 `TPcbArc` 圆弧弧长、`PROHIBIT REGION` 禁布区与丝印标记；新增 `pcb_parallel_crosstalk_3w`、`pcb_diff_pair_coupling_and_split`、`pcb_power_via_array`、`pcb_silkscreen_pin1_marker`、`pcb_testpoint_coverage`、`pcb_thermal_via_array`、`pcb_keepout_zone_clear` 共 7 类断言；构建 8 层案例 `cases/eight-layer-hs`（本机 `format validate` `error_count=0`，桌面端半离线实采 **25/25 PASS**）及 10 种缺陷注入 **10/10 检出、0 误报**（全仓 6 组累计 **64/64**）。 | [八层板缺陷注入报告](defect-injection-8layer/report.md) · `cases/eight-layer-hs/runtime/evidence.json` · `tests/test_eight_layer_and_engineering.py` |
| 六层高速板完整案例与 4 类专属断言（64 → 68 类） | 新增 `pcb_diff_pair_length_match`、`pcb_via_stub_max`、`pcb_signal_layer_reference_adjacent`、`pcb_via_track_clearance`；构建标准 6 层 1.6mm 叠层并通过 `lceda-pro 4.1.126 format validate --lenient true`（`error_count=0`）的案例 `cases/six-layer-hs`，已用本机桌面端半离线模式现场采集真实 `runtime/evidence.json` 与 8 步原始 JSON，**24/24 PASS（0 FAIL / 0 UNVERIFIABLE）**；8 种六层缺陷注入 **8/8 检出、0 误报**。 | [六层板缺陷注入报告](defect-injection-6layer/report.md) · `cases/six-layer-hs/runtime/evidence.json` · `tests/test_six_layer_highspeed.py` |
| 2.1 工程证据摘要与双模型生成 | `--with-engineering-evidence` 补齐 `layer_ids`、过孔最小孔径/焊环、BLIND 规则与弧线网络摘要；`cases/i2c-pullup-min` 双厂商均第 1 次尝试过检（`zeoapi` 5/6、PCB 3/3；`deepseek` 4/6）。 | [质量量化报告](model-runs/i2c-pullup-min-with-evidence/quality.md) |
| 2.2 / 3 每步 CLI 原始 JSON 留证 | `runtime.py` / `handoff` / `runtime` 将每步 `lceda-pro` CLI 原始返回 JSON 落盘至 `runtime/steps/*.json`（重试自动分片不覆盖），并在 `evidence.json` / `gate.json` 留索引。 | `tests/test_runtime.py` · `tests/test_handoff.py` |
| 2.3 真盲审多模型并发交叉验证（5 厂商 42s 零失败） | 新增 `crosscheck --blind --workers`（多线程并发 + `provider.py` 瞬断退避重试与余额/配额不足提醒 + `parse_review` 未转义引号恢复），实跑 `breath-led` **5 厂商**（`deepseek-chat` / `gpt-6.2-astra` / `minimax-m4` / `kimi-k3` / `gemini-4-neon`）由 5 分 34 秒提速至 **42 秒（8.0×）**、**25/25 零失败、零不完整、零引擎翻转**：`B1-3`/`B1-4c`/`B1-26` **5/5 一致 FAIL**、`B1-21` **4/5 独立 FAIL** 一家分歧升级、`B1-10` **5/5 诚实返回 `UNVERIFIABLE`**。 | [5 厂商并发盲审报告](crosscheck-runs/blind-5vendor-breath-led/crosscheck.md) · [4 厂商盲审报告](crosscheck-runs/blind-4vendor-breath-led/crosscheck.md) · `tests/test_phase2_upgrades.py` |
| 交互式 HTML PCB 缺陷可视化报告 + 8 工具只读 MCP + 8 层跨板型实测 | 新增零依赖单文件交互式 HTML 报告（`assertboard run --html`，2D SVG PCB 视图 + 红色缺陷坐标钉 + 筛选表 + 分级提案）；MCP 扩展至 8 个严格只读工具（新增 `propose_repairs` / `audit_assertions` / `inspect_board_summary`，40/40 单测全绿）；`build_digest()` 兼容纯多层工程并在 `cases/eight-layer-hs` 现场验证 `minimax-m4` 生成 44 条 8 层断言（第 2 次校验通过，23 PASS，无 `via_ids` 时诚实降级 `manual_confirm`）。 | [breath-led.html](demo-reports/breath-led.html) · [eight-layer-hs.html](demo-reports/eight-layer-hs.html) · [8 层实测记录](model-runs/eight-layer-hs/minimax-m4.record.json) · `tests/test_mcp.py` |
| 核心工程模块加固（圆弧铜连通性 + Handoff HTML/提案 + 多层过孔摘要 + `doctor` 自检） | 升级 `connectivity.py` 建模合法 `TPcbArc`（DOT/CENT）圆弧铜连通性（消除高速圆弧走线假分裂，裸无效 `ARC` 仍保守降级 `UNVERIFIABLE`）；`handoff.py` 自动产出 `report.html` 与失败时的 `repair-proposals.json` 并写入 `gate.json`；`baseline.py` 为多层/盲埋孔工程输出 `via_ids` 与钻孔跨层表；新增 `assertboard doctor [--json] [--no-eda]` 一键环境自检且严禁泄露密钥。 | `tests/test_phase3_engineering.py` · `src/assertboard/doctor.py` · `src/assertboard/evidence/connectivity.py` |
| 2.4 / 3 经人工确认的 Source API 写回门禁 | 新增 `repair_source.py` 与 `repair --apply-confirmed`：强制 `--confirm-proposal` + `--confirmed-by`、拒非机械提案、锁定源工程只读、生成含官方 `modify`/`get`/`save`/`waitForAllDocsConsistent`/`waitForPersistReady` 脚本并在副本上回归阻断（新违反退出码 3）；严格不暴露给 MCP。 | `tests/test_repair_source.py` · `tests/test_mcp.py` |
| 扩展板级断言（59 → 64 类）与引脚级定位 | 新增回流过孔、差分过孔对称、板边铜距、过孔最小焊环与网络走线总长区间 5 类断言，升级引脚级原理图坐标与跨段参考铜合并；全部在官方四层板等真实 `.epcb2` 上通过 `lceda-pro format validate --lenient true`（`error_count=0`）正反验证。 | [板级断言实测](board-checks.md) · [焊环与走线总长实测](via-annular-and-net-length-verification.json) |

## 2026-12-07 新增验证

| 立项目标 | 本轮结果 | 可复核依据 |
|---|---|---|
| **嘉立创 EDA Pro `4.1.128` 升级全链路复验** | 升级本机桌面端至 **`4.1.128.eafc08c8`**，`assertboard doctor` 识别 `bridgeVersion=4.1.128.eafc08c8` / `doctor=OK`；重跑 `tests/test_format_crosscheck.py` **28/28 全绿**，现场刷新 `cases/six-layer-hs`（24/24 PASS）与 `cases/eight-layer-hs`（25/25 PASS）运行时取证（8 步原始 JSON 全部落盘），8 个案例与全仓 **902 项回归测试全绿**。 | [本机验收记录](local-verification.md) · `cases/six-layer-hs/runtime/evidence.json` · `cases/eight-layer-hs/runtime/evidence.json` |
| **Agent 路由 + B1–B10 自审 + 零 ERROR dry-run + 模块化 Skill + 交互 HTML 升级** | 新增 120 类意图驱动 `kind` 路由、B1–B10 静态盲区审计与无结论泄露的零定义 `ERROR` dry-run 闭环；升级 `skill/assertboard/` 为模块化 Skill 包（含 120 类速查、`workflows.md`、`intent-templates.md`、`scripts/preflight.py`、`scripts/repair_preview.py`）；MCP `propose_repairs` 新增可选 `include_regression=true` 临时副本回归预览；单文件 HTML 报告新增**逐铜层独立开关**、**网表检索与双向高亮**及 **`@media print` PDF 打印排版**；在 6 层 + 8 层高速板完成 4 厂商跨板型量化实测（全部 0 参数 ERROR，三板型 31 缺陷累计 `gemini-4-neon` 31/31、`kimi-k3` 31/31、`minimax-m4` 30/31、`deepseek-chat` 30/31）。 | [6 层 4 厂商报告](model-runs/six-layer-hs/quality.md) · [8 层 4 厂商报告](model-runs/eight-layer-hs/quality.md) · [six-layer-hs.html](demo-reports/six-layer-hs.html) · `tests/test_agent_skill_upgrades.py` |
| 2.1 模型断言与手写对照 | 网表摘要条件下手写检出 13/13，三套模型各 8/13。为 `gpt-6.2-sol` 补充工程摘要后检出 12/13。进一步核实默认线宽规则并将已有 `B3-6` 要求同步至案例意图，模型检出 13/13。 | [网表摘要对照](assertion-quality/current/README.md) · [补充工程取证的复跑](assertion-quality/engineering-evidence/README.md) · [线宽规则与 D10 复验](assertion-quality/project-track-rules/README.md) |
| 2.2、2.4、3 DFM 与修复 | 公共客户端实测返回 `NOT_PRIVATE`。机械提案用副本回归，实际工程由设计人员在 EDA 编辑。 | [范围说明与实测记录](engineering-scope.md) |
| 4b I²C 地址冲突 | 两颗 24C02C 共用两根总线，`0x50/0x51` 对照通过，`0x50/0x50` 冲突定位到 U1、U2。 | [同总线对照实验](defect-injection-i2c-address/report.md) |
| 4b 人工核对基线 | 盲评包和评分器就绪，真人填写 0 份，人工项暂无实测。 | [基线记录](baselines/README.md#6-人工核对基线盲评包尚未填写) |
| 4c 上游画板 Agent 联调 | 新生成 RC 工程并自动交接。客户端取证后，8 条断言中 5 通过、3 违反。 | [上游与下游证据](upstream-agent/README.md) |

2026-12-08 将交接提升为正式 CLI 和 MCP 入口，Skill 可直接触发。只有提交的断言全部通过，门禁才放行当前工程版本。[无人值守门禁](upstream-agent/README.md#无人值守门禁)

收件目录验收在同一组断言下复验两版工程，首版被拦截，修正版通过，重启后已处理版本未重跑。社区 `easyeda-agent v1.25.0` 已现场验证板框写入、保存与验收交接。断言扩展包括引脚电压范围和替代料与 PCB 封装的组合校验。[社区连接器实测](upstream-agent/community-connector-result.json) · [新增断言](intent-constraints.md)

0.3.0 已在本机重跑六个案例，现场采证七份工程，四组注入共检出 46/46，713 项回归测试通过。[本机验收记录](local-verification.md)

运行时取证已补上 `doctor` 和持久化等待。生产探针须确认原理图同步才继续读取工程数据。桥接明确退出时允许一次新会话重试。[屏障和失败路径复验](runtime-readiness.md)

---

## A. 作品级验收（对照赛事要求）

| # | 验收项 | 判定条件 | 判定依据 | 状态 |
|---|---|---|---|---|
| A1 | GitHub 公开仓库 | 仓库为 Public，评审期间可正常访问 | 仓库设置页回读 | ✅ |
| A2 | 中文 README | 含安装步骤、运行命令、各案例预期结果 | `README.md` | ✅ |
| A3 | 目标验收表 | 本文件 | `docs/acceptance-table.md` | ✅ |
| A4 | 真实连续开发记录 | 自 2026-12-04 立项起有多次提交，非临近截止一次性上传 | `git log` | ✅ |
| A5 | 实质接入嘉立创 EDA | 案例工程由 `lceda-pro` CLI 实际读写产出，非预设假结果 | `docs/practice-log.md` 全流程 JSON 留证 | ✅ |
| A6 | 统一参赛话题 | README 与视频简介均含 `#嘉立创EDA AI生态热身赛` | 文本检索 | ✅（README 与视频均已保留） |
| A7 | ≥3 个可运行测试案例 | 每个案例有安装步骤、运行命令、预期结果，且实际可跑 | 逐案例执行 | ✅ **9/9 案例全部可运行**（`breath-led`、缺陷注入对照、`i2c-pullup-min`、`i2c-address-shared`、`ldo-3v3-min`、官方四层板 `prompt-badge-4layer`、官方六层示例 `official-6layer-esp32p4`、`upstream-rc-filter`、6 层高速 `six-layer-hs`、8 层高速 `eight-layer-hs`） |
| A8 | 接入模型（AI Agent 赛道） | 至少验证一家厂商，注明模型名称与版本；兼容更多主流厂商与低成本模型可获加分 | 模型运行记录 + `tests/test_provider_matrix.py` | ✅ **16 家主流厂商零依赖统一兼容**（含本地免 Key `ollama`）；**已真机实测留痕 5 家厂商 7 个模型**（zeoapi / DeepSeek / MiniMax / Moonshot / Gemini；低成本 `deepseek-chat` 跨双/六/八层累计 30/31） |
| A9 | 模型可复现运行记录 | 附测试样例、预期结果、运行命令 | `docs/model-runs/` | ✅ **多板型完整真实调用记录**：双层 5 厂商 6 模型全线 13/13、6 层 4 厂商（3 家 8/8、1 家 7/8）、8 层 4 厂商（3 家 10/10、1 家 9/10），全部含厂商/版本/tokens/耗时/命令 |
| A10 | 项目演示视频 | 评审期间可查看；含使用场景、真实操作、可核验结果、异常处理、完成情况与限制 | [哔哩哔哩](https://b23.tv/Tw1zx9h) · [抖音](https://v.douyin.com/PdJ-gCZ0Vi8/) · [快手](https://v.kuaishou.com/JRw92dbJ) · [小红书](https://xhslink.com/o/4kiLwN3z235) | ✅ **已发布 v1 阶段演示**（2026-12-09，1080p 9 分 16 秒，含 107 条精确对齐字幕与 11 条实跑素材；最终全功能版视频后续补充） |
| A11 | 原创且赛事期间新立项 | 仓库于赛事期间新建，非已有成品改名 | 首次提交时间 | ✅ |
| A12 | 多模型交叉验证（规划 2(3)） | 同一批判定由多个模型独立复核，分歧项自动升级为人工复核 | `crosscheck` 命令 + `--blind` 并行盲审 + 106+ 项测试 | ✅ 已实现，真实运行记录见 A17 |
| A13 | 交付形态：CLI + Skill + MCP（规划 3） | 独立 CLI 可安装、Skill 包可被宿主加载、MCP 可接入任意宿主 Agent | `pyproject.toml`（含 `--html` / `doctor`） / 模块化 `skill/assertboard/`（含 120 类速查 + `preflight.py` + `repair_preview.py`） / 8 工具只读 `mcp/assertboard_mcp.py`（40 项测试） | ✅ |
| A14 | 违反项定位到图页与坐标（规划 2(4)） | 违反项含图页名 + 图页坐标 + PCB 坐标（mm）；定位失败不改变判定 | `tests/test_location.py` 20 项 | ✅ |
| A15 | 缺陷注入覆盖案例 2 未含的类别 | I2C 上拉缺失 / 地址冲突成因 / 封装与 BOM 不匹配 / 6 层与 8 层高速缺陷 | 6 组注入累计 **64/64（100%）检出、0 误报** | ✅ |
| A16 | 取证层自证之外另有独立实现印证（规划 3） | 用官方 `format validate` 反查本解析器的结构性计数 | `evidence/format_check.py` + `tests/test_format_crosscheck.py` **28 项**（含 `lceda-pro 4.1.128` 真实 CLI 调用） | ✅ |
| A17 | 多模型交叉验证的真实运行记录（规划 2(3)） | 至少 2 个复核员真实复核，分歧升级人工复核，引擎判定不被翻转 | `docs/crosscheck-runs/` 正式记录累计 **618 次真实调用零失败、零不完整**。**2026-12-16 五厂商全量复核（现行）**：5 家厂商（DeepSeek / ZeoAPI / MiniMax / Moonshot / Gemini）覆盖案例 1 与案例 5 全部 **74/74** 条断言（370 次调用：60 一致 / 13 分歧 / 1 疑矛盾，14 项升级，引擎判定零翻转，见第四节之七）。历史 2 家厂商 / 4 模型 248 次：v2 80 次（案例 1 的 52 + 案例 3 的 12 + 案例 4 的 16）、v3 56 次（案例 1，14 条）、**v4 60 次（案例 1，15 条，首次覆盖 `B1-10`）**、**案例 5 12 次（3 条 4/4 一致、零升级）**、**PASS 项抽样 40 次**（`B1-27` 四次运行 16 次 + `B1-15c` 加细前后各 4 次共 8 次 + 案例 5 四条 16 次）；分歧全部自动升级、矛盾复核被自动标记，**引擎判定零翻转**；v1（56 次）归档在 `prompt-v1/` | ✅ |
| A18 | 由真实交叉验证产生的三项改进 | ①「PCB 实际封装 vs 意图」断言；②提示词去歧义 + 版本标识；③「理由与结论疑似矛盾」标记 | 第 27 类断言 `pcb_component_footprint`（20 项测试 + 3 项变异检验）；`crosscheck-prompt/2` + 指纹；`detect_reason_conflict`（34 项测试 + 4 项变异检验）；v2 复跑逐条验证，见 D9 节。**2026-12-06 追加第 4 项**：案例 5 首次运行暴露检测器**第二处误报**（`FAIL` 侧「一致」在违反类语境下被误标），已修 + 新增 4 项测试，见 D4 节与 `docs/crosscheck-runs/README.md` 第四节之三。**同日追加第 5 项**：PASS 项抽样暴露检测器**第三处误报**（`PASS` 侧「不一致」，否定动词「未发现」离关键词 13 字、超出 6 字否定窗口），已修（否定动词短语 + 30 字窗口 + 不跨分句边界）+ 5 项测试，该文件 41 → 46 项全绿 | ✅ |
| A19 | 去耦距离几何断言（规划 2(1) 的举例） | 引擎能判定「两组焊盘最小中心距 ≤ 阈值」，且判定由几何证据驱动；**无意图依据不得加进任何案例** | 第 28 类断言 `pcb_pad_distance`（`tests/test_pcb_pad_distance.py` 27 项）+ 真实文件级能力验证实验（`tools/exp_decoupling_distance.py`、`docs/decoupling-distance/`）；三个案例均未使用（`test_not_used_by_any_case` 锁住），见 D11 节 | ✅ 引擎能力已完成；案例未采用 |
| A20 | 案例 1 的 `D02` 盲区 | 补齐**设计方确认的意图依据**后，跨来源矛盾必须可检出且对照组零误报；不得靠无意图依据的断言凑检出率 | 案例 1 新增 `B1-15c`（`bom_footprint_match`，限定 18 个命名可比器件）：当时基线 50 = 37 / 7 / 6，注入实验 12 / 13 → **13 / 13**、对照组零误报；修订留痕 `cases/breath-led/assertions-amendments.md`，见 D12 节。**现行基线与 D02 的命中情况已变**（`B1-27` 加入后 D02 由 `B1-15c` + `B1-27` 双命中），见 D17 节 | ✅ |
| A21 | 修复提案与回归验证（规划 2(4) 后半段） | 每条违反项给出分级提案与**连带影响**；回归验证在**副本**上应用机械提案并逐条对比，出现新增违反即判未通过；**不得写回工程文件** | `assertboard repair [--regress]`（`src/assertboard/repair.py`）+ `tests/test_repair.py`；实测：只改网表属性 → 新增违反 `B1-15c` **与 `B1-27`**、退出码 3；**同步 BOM 后回归依然未通过**（新增违反 `B1-27`：换了值/封装却没重新选型），见 D13 节 | ✅ 提案与回归已完成；**不写回**（写回由人在 EDA 完成） |
| A22 | 与「单模型自查」基线对比（规划 4(b)） | 基线不得接触引擎的断言与判定；同一批注入缺陷、同一套签名规则打分；检出率与误报率可复现 | `src/assertboard/baseline.py` + `tools/exp_baseline_single_model.py` + `tests/test_baseline.py`；实测 28 次真实调用零失败：`deepseek-chat` **10 / 13**、`gpt-6.2-astra` **12 / 13**、引擎 **13 / 13**；对照组误报 **0 / 0**（2026-12-05 新增 K5 签名后重算：`gpt-6.2-astra` 那条 VCC 报告由误报转为命中已知真实违反，命中 4 → 5），见 D14 节 | ✅ 单模型自查已完成；**人工核对基线未完成**（盲评包与评分器已就绪） |
| A23 | 板内供电网络必须有供电来源（由基线报出的候选盲区转正） | 供电来源必须能追溯到意图声明的入口网络；**多引脚器件不可穿越**；无数据手册声明时只能判 `UNVERIFIABLE` | 第 29 类断言 `power_net_supply_source`（`tests/test_power_supply.py` 18 项）+ 案例 1 新增 `B1-26`：当时基线 51 = 37 / **8** / 6；注入实验仍 13 / 13、对照组零误报、零连带；设计方确认意图依据，修订留痕见 `cases/breath-led/assertions-amendments.md` 第二部分与 D16 节 | ✅ 引擎与案例均已完成；**未改板子**（引擎只读） |
| A24 | 运行时取证（规划 3 的 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*` 链路） | 断言判定只依据编辑器内取到的真实工程数据；证据缺失或过期一律 `UNVERIFIABLE`，不得伪装成 PASS | `src/assertboard/evidence/runtime.py` + 6 类新求值器 + `tests/test_runtime.py`；真实 CLI（4.1.126）能力验证实验归档在 `docs/runtime-evidence/`；案例 1 采用 `B1-10` / `B1-27`，现行基线 **53 = 37 / 9 / 7**（`B1-27` 自 2026-12-16 起为 UNVERIFIABLE）；注入实验仍 **13 / 13**、对照组零误报，见 D17 节。**2026-12-06 扩展到生产数据取证（12 类，35 → 47）并落地官方四层板案例 5，见 D18 节** | ✅ 已实现；案例 1 只采用有意图依据的两条 |
| A25 | 官方教程四层板验收（规划 4(a)） | 官方公开检查清单逐条可判定；外部工程不搬运文件、只归档报告/派生事实/逐文件哈希；证据缺失不伪装成通过 | 案例 5 `cases/prompt-badge-4layer/`（`runtime_only`）+ `tools/fetch_official_4layer.py`（固定 commit 拉取 + 逐文件 SHA-256 核对）+ `tests/test_runtime_production.py` 62 项；实测 **21 条 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE**（`PB-21` 自 2026-12-16 起为 UNVERIFIABLE），见 D18 节 | ✅ 已完成（2 条严格口径 FAIL 与 2 条人工确认项如实保留） |

---

## B. 案例级验收：案例 1 `breath-led`

被测对象：锂电池供电双 LMC555 呼吸灯板，Type-C 充电，40×30mm 双面板，20 器件 / 16 网络。

### B1. 断言集（可机械判定）

**当前状态**：53 条断言已实现并可运行。37 PASS / 9 FAIL / 7 UNVERIFIABLE（2026-12-16 起 `B1-27` 由 PASS 改判为 UNVERIFIABLE：6 个器件两侧均无 `Value`，未能全部比对）。
（新增 B1-4c / B1-4d：R6、R7 的 **PCB 板上实际封装** 判定，与 B1-4a / B1-4b 的库属性判定结论一致；
新增 B1-15c：BOM↔网表封装一致性，见 D12 节；
新增 B1-26：板内供电网络 VCC 必须有供电来源，见 D16 节——该条 **FAIL**，
案例 1 按当前网表 U1/U2 第 8 脚无电，而 ERC 0 error、DRC 0 项错误；
新增 B1-10 / B1-27：**运行时取证**类断言，见 D17 节——`B1-10` **FAIL**（U3 与 U1 画布包围盒重叠），
`B1-27` PASS（未改动工程上零误报）。）

（其中 B1-0~B1-20 为网表/器件/生产文件类，B1-21~B1-23 为拓扑类，B2-* 为人工确认类，B3-0~B3-8 为 PCB 层，详见 B3、B4 节。）

| # | 断言 | 判定条件 | 取证 API | 预期结果 | 状态 |
|---|---|---|---|---|---|
| B1-0 | 器件总数 | 器件数 === 20 | 网表 `components` | 20 | ✅ PASS |
| B1-1a | U1 电源与地 | pin4/pin8 = VCC，pin1 = GND | 网表 `pinInfoMap[pin].net` | 符合 | ✅ PASS |
| B1-1b | U1 振荡回路 | TH 与 DC 必须经 R2 分开 | 同上 | N1_TH / N1_DC 分离 | ✅ PASS |
| B1-1c | U1 调制 U2 CV 脚 | U1.3 → R3 → U2.5 | 同上 | 链路完整 | ✅ PASS |
| B1-1d | U2 振荡与 LED 驱动 | U2.3 → R5 → D1 | 同上 | 链路完整 | ✅ PASS |
| B1-1e | TP4056 充电链路 | VBUS / BAT / PROG | 同上 | 链路完整 | ✅ PASS |
| B1-2 | 悬空引脚必须为预期 | 悬空集合 === 预期 8 个 | 同上，`net` 为空 | 8 个：J1 DP/DN/SBU ×6 + U3 STDBY/CHRG ×2 | ✅ PASS |
| B1-3 | R5 阻值 | `Value` === 220Ω | `otherProperty['Value']` | **实际 100Ω** | ❌ **FAIL** |
| B1-3b | R8 阻值 | `Value` === 2kΩ | 同上 | 2kΩ（580mA） | ✅ PASS |
| B1-3c | R6 阻值 | `Value` === 5.1kΩ | 同上 | 5.1kΩ | ✅ PASS |
| B1-4a | R6 封装 | `Supplier Footprint` === 0603 | `otherProperty['Supplier Footprint']` | **实际 0402** | ❌ **FAIL** |
| B1-4b | R7 封装 | `Supplier Footprint` === 0603 | 同上 | **实际 0402** | ❌ **FAIL** |
| B1-5a | U1 必须为 LMC555 | `Supplier Part` === C90760 | `otherProperty['Supplier Part']` | C90760 | ✅ PASS |
| B1-5b | U2 必须为 LMC555 | `Supplier Part` === C90760 | 同上 | C90760 | ✅ PASS |
| B1-5c | U3 必须为 TP4056 | `Supplier Part` === C9900002169 | 同上 | C9900002169 | ✅ PASS |
| B1-5d | 全部器件有立创编号 | 20 个器件 `Supplier Part` 非空 | 同上 | 20/20 | ✅ PASS |
| B1-6 | GND 网络成员数 | `>= 20` | 网表网络成员 | 24 | ✅ PASS |
| B1-7a | Type-C 双 VBUS | `A4B9` 与 `B4A9` 均在 VBUS | 按 `pinNumber` 索引 | 均接入 | ✅ PASS |
| B1-7b | Type-C 双 GND | `A1B12` 与 `B1A12` 均在 GND | 按 `pinNumber` 索引 | 均接入 | ✅ PASS |
| B1-15 | BOM 与网表一致 | 位号集合相等 | BOM xlsx vs 网表 | 一致 | ✅ PASS |
| B1-15b | 坐标文件与网表一致 | 位号集合相等 | CPL xlsx vs 网表 | 一致 | ✅ PASS |
| B1-17a | Gerber 完整性 | 存在、非空、ZIP 魔数、≥10 条目、含 GTL/GBL/GKO/DRL | zipfile + 魔数 | 15 条目 | ✅ PASS |
| B1-17b | BOM 文件 | 存在、ZIP 魔数、≥1KB | 魔数校验 | 7633 B | ✅ PASS |
| B1-17c | 坐标文件 | 存在、ZIP 魔数、≥1KB | 魔数校验 | 8833 B | ✅ PASS |
| B1-17d | 网表文件 | 存在、JSON、≥1KB | 魔数校验 | 43451 B | ✅ PASS |
| B1-10 | 原理图器件无重叠 | `eda.sch_Document.checkComponentOverlaps` 无相交对 | **运行时取证**（`lceda-pro invoke`，归档证据） | **U3 × U1 `relation=partial`，交集 x[359.5,390.5] y[272.5,327.5]，重叠 31×55** | ❌ **FAIL** |
| B1-27 | 换值/换封装必须重新选型 | 网表器件属性与系统库中立创编号对应器件的属性自洽 | **运行时取证**（`LIB_Device.getByLcscIds` + 网表属性） | 范围 20 个器件、比对字段合计 54、差异 0；但 D1/J1/J2/U1/U2/U3 共 6 个器件两侧均无 `Value`，声明字段未能在两侧全部比中 | ⚠️ **UNVERIFIABLE**（2026-12-16 前按「≥1 字段可比即通过」判 PASS） |

**9 条 FAIL 都是真实缺陷，不是引擎误报**：

| 断言 | 缺陷 |
|---|---|
| B1-3 / B1-4a / B1-4b | R5 阻值、R6/R7 库属性封装与设计意图不符 |
| B1-4c / B1-4d | R6/R7 的 **PCB 板上实际封装** 仍是 0402 |
| B1-19 / B1-21 | U2 缺定时电阻 RB（成员数代理指标 + 拓扑级精确判定，同一根因） |
| B1-26 | 板内 VCC 无供电来源（见 D16） |
| B1-10 | 原理图上 U3 与 U1 画布包围盒重叠（运行时取证，见 D17） |

ERC 0 error、DRC 0 项错误、网表连通性正常——现有工具链查不出，只有意图断言能查出。

（U2 缺 RB 的详细分析见 B2 节与 `docs/model-runs/README.md`。）

**运行时取证类断言（2026-12-05 新增，见 D17 节）**：

> 这六类断言的证据**只能**由 `lceda-pro` CLI 在编辑器内取到（`eda.sch_*` / `eda.pcb_*` / `eda.lib_*`），
> 文件层解析拿不到。判定默认读**归档证据**并校验工程文件清单哈希，哈希对不上即 `UNVERIFIABLE`，
> 绝不拿过期证据判定。

| # | 断言 | 判定条件 | 取证 API | 状态 |
|---|---|---|---|---|
| B1-8 | 原理图 ERC 无错误 | `error === 0 && fatalError === 0` | `sch_Drc.check` | ✅ 引擎能力已实现（`sch_erc_clean`）；**案例 1 未采用**（意图无此要求） |
| B1-9 | 图元未越出图框 | 无 `OBJECTOUTSIDESHEET` | 同上 | ⬜ 未实现（无对应求值器） |
| B1-10 | 器件无重叠 | 画布包围盒两两不相交 | `sch_Document.checkComponentOverlaps` | ✅ **已实现并采用**（案例 1 实测 FAIL） |
| B1-11 | PCB DRC 门禁通过 | 返回 `true` | `pcb_Drc.check(true,false,false)` | ✅ 引擎能力已实现（`pcb_drc_gate`）；**案例 1 未采用**（意图无此要求） |
| B1-12 | PCB DRC 详细零错误 | `checkDetailed` 通过且 `failedItems === 0` | `pcb_Drc.check(true,false,true)` | ✅ 引擎能力已实现（`pcb_drc_detailed_clean`）；**案例 1 未采用** |
| B1-13 | 布通率 100% | `routabitity === 1` | `pcb_Document.getAutoJobStatus` | ⬜ **刻意不做**：该接口需要 `startAutoRouting` 的 jobId（会改板），引擎只读；已由 B3-3 几何重建独立复核 |
| B1-14 | 器件不越板框 | 焊盘坐标在板框多边形内 | `pcb_PrimitiveComponent.getAllPins()` | ✅ **已实现为 B3-4**（改为解析 `.epcb2`，不依赖 CLI） |
| B1-16 | 封装与 BOM 匹配 | BOM 行封装 === 器件属性封装 | BOM vs `otherProperty` | ✅ **已实现为 B1-15c**（`bom_footprint_match`，见 D12 节）；本行为早期占位，已过时 |
| — | 叠层结构 | 铜层序列与层数符合意图 | `pcb_Document` 叠层信息 | ✅ 引擎能力已实现（`pcb_stackup`）；**案例 1 未采用**（意图未规定叠层） |

### B3. PCB 层断言（物理实现证据，2026-12-05 新增）

取证来源：直接解析 `cases/breath-led/pcb/PCB1.epcb2`（**不依赖 CLI，不采信 DRC 报告**）。
PCB 文件是唯一的物理实现证据：板框、走线、过孔、焊盘网络、器件实际坐标。

| # | 断言 | 判定条件 | 取证记录 | 实测结果 | 状态 |
|---|---|---|---|---|---|
| B3-0 | 板框尺寸 | 40×30mm ±0.1mm | `POLY`(layerId=11) 路径 | 40.005×29.997mm | ✅ PASS |
| B3-1 | 铜层数 | === 2 | `LAYER` 记录 `use=true` | TOP + BOTTOM | ✅ PASS |
| B3-2 | 焊盘网络与网表同步 | 双向逐脚一致 | `PAD_NET` vs 网表 `pinInfoMap` | 75/75 一致 | ✅ PASS |
| B3-3 | 铜连通性 | 每个网络全部焊盘铜连通 | 走线/过孔/焊盘几何重建（并查集） | 16/16 网络连通（198 段走线 + 11 过孔） | ✅ PASS |
| B3-4 | 焊盘不越板框 | 焊盘中心在板框内 | 焊盘绝对坐标 vs 板框 bbox | 75/75 在框内 | ✅ PASS |
| B3-5 | 器件坐标与坐标文件一致 | 坐标/层/角度一致（容差 0.05mm） | `COMPONENT` vs CPL | 20/20 一致 | ✅ PASS |
| B3-6 | 最小线宽 | 读取启用的默认 `TRACK` 下限，本工程为 5 mil（0.127 mm） | `RULE`、`RULE_SELECTOR`、`LINE.width` | 198 段带网名的顶层和底层直线走线符合下限。[DRC 复验](assertion-quality/project-track-rules/README.md) | ✅ PASS |
| B3-7 | 过孔尺寸 | 孔径 ≥ 0.2mm、外径 ≥ 0.4mm | `VIA.holeDiameter` | 0.305 / 0.610mm | ✅ PASS |
| B3-8 | 电源线载流 | 0.254mm 是否满足约 580mA | 需 IPC-2152 人工核算 | — | ⚠️ 人工确认 |
| B3-9 | PCB 解析必须完整（不得静默丢记录） | 解析失败记录数 <= 0 | 逐行解析统计（`ParseStats`） | 1580 行、失败 0 条、空 body 3 条（POLY 2 / RULE_SELECTOR 1） | ✅ PASS |

**交叉印证**：B3-3 解析出的走线数 198 段，与练习记录中自动布线产出的「198 条导线」完全一致（独立来源吻合）。

**对抗性验证（每条求值器都有能 FAIL 的反向用例，见 `tests/test_pcb.py`）**：

| 验证项 | 方法 | 结果 |
|---|---|---|
| 连通性算法敏感性 | 删除某网络走线 / 改走线网络 / 把无过孔网络走线全部换层 | 三类注入缺陷**全部检出** |
| 结论不依赖宽松假设 | 判定容差收紧 4 倍；焊盘判定收紧到内切圆 | 结论不变（仍 16/16 连通） |
| 求值器非恒真 | 每条 PCB 求值器构造违规参数（如期望 50×30mm、线宽下限 0.3mm、内缩 20mm） | 全部返回 FAIL |
| 证据缺失不伪装通过 | 不提供 PCB 文件时执行全部 9 类 PCB 断言 | 全部返回 UNVERIFIABLE |
| 解析完整性可 FAIL | 注入 head/body 非 JSON 的坏行；`forbid_empty_types: ["POLY"]` | 分别返回 FAIL（案例 1 实测存在 2 条空 body 的 POLY 记录） |
| 未建模铜皮降级 | 制造分裂网络 + 注入同网络铺铜 / 未标注网络的铜层多边形 / ARC 记录 | 全部降级为 UNVERIFIABLE；其它网络的铺铜不降级（仍 FAIL） |
| 参数缺失不静默 | 缺 `width_mm` / `count` / `min_width_mm` / `min_hole_mm` | 全部返回 ERROR |

**已知局限（如实声明）**：

- **铺铜不参与连通性判定，但不会被误报成缺陷**：铜层 POLY 铜皮与 ARC/REGION 等未建模铜几何只被识别、不被解释。
  若某网络被判分裂、而板上存在可能与它导通的未建模铜几何，`pcb_net_routed` 返回 **UNVERIFIABLE 而非 FAIL**，
  并给出人工确认方法。案例 1 实测无任何铺铜；**案例 3 首次在真实覆铜数据上验证了该降级路径**（见 D 节）。
- **覆铜表示的实测结论**：`POUR` 是**边框**（含 `netName` / `layerId` / `path` / `name` / `pourType`），
  不等于实际铜皮；`POURED` 的 `pourFill` 才是裁剪后的**实际铜皮**（含 ARC 段）。
  实际铜皮可从文件获得，但几何解释（含 ARC 段与孤岛裁剪）尚未实现，当前按降级处理。
- 焊盘用外接圆近似；弧形走线未建模（两个案例均无）。
- **旋转方向与底层镜像假设已由案例 3 证实**（逆时针旋转、底层不镜像；C1 底层 90°，与坐标文件误差 0.0000mm）。
  案例 1 因 20 个器件全在顶层且角度为 0 而无法证伪，仍由 B3-5 用坐标文件反向校验：
  公式若错，B3-5 会 FAIL，而不是让其它 PCB 断言给出错误 PASS。
- **贴片焊盘的实际层由器件所在面决定**：案例 3 的底层器件曾因按封装库 PAD 的 `layerId` 判层而假分裂，已修复
  （见 `docs/practice-log.md`）。通孔焊盘与过孔仍按 `layerId=12` 跨层。

### B4. 拓扑层断言（通路搜索，2026-12-05 新增）

取证来源：把网表还原成「网络—器件」图（`evidence/topology.py`），
在图上做受限通路搜索。**只有二端器件可作为通路上的边**。

| # | 断言 | 判定条件 | 实测结果 | 状态 |
|---|---|---|---|---|
| B1-21 | U2 的 DC(7) 与 TH(6) 必须经定时电阻相连 | 存在仅经 R 类器件的通路 | **未找到通路**（N2_TH 上只有 C5） | ❌ **FAIL** |
| B1-22 | U1 的 DC(7) 与 TH(6) 必须经定时电阻相连 | 同上（与 B1-21 同构，作能 PASS 的对照） | 经 R2 连通 | ✅ PASS |
| B1-23 | VBUS 与 VCC 不可混接 | 两端不同网，且无经 R/C/L/D 的通路 | 无通路 | ✅ PASS |

**为什么需要这一层**：`net_exists min_members>=4`（B1-19）只是代理指标。
对抗验证已证明它可被绕过——把两个悬空引脚改接到 `N2_TH`，成员数由 3 升至 5，
B1-19 随即 PASS，但 U2 依然缺 RB。`topology_path` 搜索的是 pin7↔pin6 之间
是否存在经电阻的通路，无法用「多接引脚」骗过。该用例已固化在 `tests/test_topology.py`。

**建模边界（如实声明）**：

- **多引脚器件不可穿越**。网表不描述 IC / 连接器内部导通关系。
  若允许穿越，U2 自身就同时跨接 `N2_DC` 与 `N2_TH`，B1-21 会被误判为 PASS，缺陷被完全掩盖。
  该错误建模已写成测试，用于证明这条约束的必要性。
- **隔离断言不等于电气独立**。`topology_isolated` 只证明「不经 via 类器件连通」。
  不排除 GND 时，VBUS 与 VCC 会经 C2→GND→C1→R2→R1 连通——这是建模边界，不是设计缺陷。
  求值器在 PASS 时无条件给出该提示，防止把结论读过头。
- 只判断「经由哪些二端器件可达」，不判断阻值是否合理（阻值由 `component_value` 负责）。

**附带价值**：缺陷注入 D06（U1 pin7 网络归属错误，使 TH 与 DC 短接）
原先仅 B1-1b 能检出，现由 B1-22 拓扑断言独立检出。

### B2. 断言集（不可机械判定，需人工确认）

| # | 断言 | 为何不可机械判定 | 处理方式 |
|---|---|---|---|
| B2-1 | LMC555 能正常起振 | CLI 无 SPICE 仿真 | ⚠️ 标为人工确认项；建议实测或外部仿真 |
| B2-2 | 呼吸效果平滑（真 PWM 而非闪烁） | 亮度曲线无客观判据 | ⚠️ 人工确认；可用示波器抓 CV 脚波形佐证 |
| B2-3 | 振荡频率 1.4Hz / 138Hz 是否符合意图 | 可由 RC 计算，但「意图」需人确认 | ⚠️ 输出计算值，人工确认 |
| B2-4 | LED 电流是否在安全范围 | 可计算，但安全裕量属工程判断 | ⚠️ 输出计算值（当前约 17mA），人工确认 |
| B2-5 | DFM 工艺问题 | **个人版 `PCB_Dfm` API 不可用** | ⚠️ 不列入承诺；仅在私有化环境作为可选增强 |
| B2-6 | U2 缺 RB 导致 C5 无充电回路 | 断言只能证明 `N2_TH` 成员数不足，无法证明应补哪个位号与阻值 | ⚠️ 人工确认；补接 RB 后 B1-19 应转为 PASS |
| B3-8 | 电源网络线宽是否满足载流 | 载流能力取决于铜厚、温升上限与走线长度 | ⚠️ 人工按 IPC-2152 核算；断言只证明线宽数值 |

---

## C. 案例 2：缺陷注入对照实验（已实现）

目的：量化**缺陷检出率**与**误报率**，并暴露断言集自身的盲区。

**注入方式（如实声明）**：复制案例 1 的工程文件后，用脚本精确改写导出文件与 PCB 文件
（网表 JSON / `.epcb2` / BOM xlsx / 坐标 xlsx / Gerber zip），**未操作 EDA 客户端**。
原始案例目录只读。改写保持文件格式合法，解析器能正常读取；每次注入后**回读真实数据校验**，
校验不通过直接报错，不允许静默当成「未检出」。

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard inject cases/breath-led \
    --json docs/defect-injection/result.json --md docs/defect-injection/report.md
```

**实测结果**（13 种注入缺陷 + 1 个对照组）：

| 指标 | 结果 |
|---|---|
| 检出率 | **13 / 13 = 100%** |
| 有预期断言的缺陷命中 | 13 / 13 |
| 对照组（不注入）新 FAIL | **无（零误报）** |
| 完全未检出 | 无（D02 曾是盲区，2026-12-05 已由 `B1-15c` 检出，见下） |
| 源案例被修改 | 无（文件哈希前后一致，由测试固化） |

| # | 注入缺陷 | 层 | 期望被哪条断言检出 | 实测 |
|---|---|---|---|---|
| D01 | 器件值与意图不符（R8 2kΩ→1kΩ） | 网表 | B1-3b + **B1-27**（改了值没换料号） | ✅ 命中 |
| D02 | 器件库属性封装被改（R8 0603→0402，BOM 仍为 R0603） | 网表 | B1-15c（**跨来源矛盾**）+ **B1-27**（改了封装没换料号） | ✅ 命中 |
| D03 | 电源引脚漏接（U2 pin8 悬空） | 网表 | B1-2 | ✅ 命中 |
| D04 | 同名多引脚漏接（Type-C 第二个 VBUS 悬空） | 网表 | B1-7a + B1-2 | ✅ 命中 |
| D05 | 立创编号缺失（C3） | 网表 | B1-5d | ✅ 命中 |
| D06 | 网络归属错误（标签锚点邻近，U1 TH/DC 短接） | 网表 | B1-1b | ✅ 命中 |
| D07 | **PCB 未与原理图同步**（C1.2 焊盘网络被改） | PCB | B3-2 | ✅ 命中 |
| D08 | **网络未布通**（删除 N2_LED 全部走线） | PCB | B3-3 | ✅ 命中 |
| D09 | **器件摆出板框**（J2 移到板外） | PCB | B3-4 + B3-5 | ✅ 命中 |
| D10 | 线宽低于规则下限（10mil→3mil） | PCB | B3-6 | ✅ 命中 |
| D11 | BOM 遗漏器件（删 C6 行） | BOM | B1-15 | ✅ 命中 |
| D12 | 坐标文件位号错误（C6→C66） | 坐标 | B1-15b + B3-5 | ✅ 命中 |
| D13 | 生产文件损坏（Gerber 魔数破坏） | Gerber | B1-17a | ✅ 命中 |

**D02 从盲区到检出（如实记录）**：它长期检不出来，被如实保留为盲区——设计意图只规定了 R6/R7 的封装，
未规定 R8，补一条没有意图依据的断言只会抬高数字。2026-12-05 的实测改变了判断：
**D02 不需要知道 R8 的设计封装就能检出**——BOM 与网表互相矛盾本身就是交付物缺陷，
引擎的 `bom_footprint_match` 早有能力（案例 3 的 `C1-8c` 在用），缺的只是意图依据。
设计方确认交付要求包含「BOM 中的封装必须与网表一致」后，案例 1 新增 `B1-15c`
（限定 18 个命名体系可比的器件；J1/J2 连接器跨来源不可比、仍需人工核对）：
对照组 PASS（零误报）、D02 FAIL、零连带。详见 D12 节与 `cases/breath-led/assertions-amendments.md`。

**D07~D09 的价值**：这三类缺陷**网表层完全查不出**（网表自洽、ERC/DRC 通过），
只有 PCB 层取证能检出。它们是 2026-12-05 新增 PCB 层断言的直接收益证明。

**附带检出均已核实为真实连带影响，非误报**：

- 改网表（D03/D04/D06）→ B3-2 FAIL：PCB 焊盘网络与网表不再一致。
- 改 PCB 焊盘网络（D07）→ B3-3 FAIL：该焊盘在新网络内无铜连通。
- 器件移出板框（D09）→ B3-3 FAIL：焊盘离开走线，所在网络断开。

**风险说明**：本案例派生自案例 1，评审可能视为非独立案例。因此另设案例 3 作为完全独立的工程。

### C2. 断言集质量量化（已实现）

目的：把「校验通过率」与「断言质量」分开——前者只说明断言能被引擎执行。

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard quality cases/breath-led \
    --json docs/assertion-quality/result.json --md docs/assertion-quality/report.md
```

**实测结果**（标尺 = 案例 2 的 13 种注入缺陷）：

| 断言集 | 断言数 | 非 PCB 层检出 | PCB 层检出 | 总检出 |
|---|---|---|---|---|
| 手写断言集 | 47 | **8 / 9** | **4 / 4** | 12 / 13 |
| `gpt-6.2-astra` | 30 | 8 / 9 | 0 / 4 | 8 / 13 |
| `gpt-6.2-sol` | 22 | 6 / 9 | 0 / 4 | 6 / 13 |
| `deepseek-flash` | 30 | 8 / 9 | 0 / 4 | 8 / 13 |
| `deepseek-v4-pro` | 30 | 8 / 9 | 0 / 4 | 8 / 13 |

> **本表是 2026-12-04 的历史快照**：当时手写断言集 47 条。现行手写集已 53 条
> （后续新增 `B1-4c` / `B1-4d` / `B1-15c` / `B1-26` / `B1-10` / `B1-27`），在同一批 13 种缺陷上检出 **13 / 13**。
> 模型断言集未重新生成，模型侧数字保持原样；「重新生成含 PCB 规格的模型断言集再跑同一标尺」
> 仍是未做项（见 D6）。

结论：

1. **非 PCB 层能力相当**：三个模型与手写断言集同为 8/9；sol 因缺 `production_file` 与器件值覆盖只有 6/9。
2. **PCB 层为 0 是口径差异**：模型断言集生成于 PCB 层断言加入之前，规格表无 `pcb_*` 类型。
   要评估模型在含 PCB 规格下的表现，必须重新生成。
3. **模型断言集的问题是漏检不是误报**：所有断言集在案例 1 上的 FAIL 都指向真实缺陷，
   无「在无缺陷处报 FAIL」。模型生成的断言多为「必要但不充分」。
4. **当时共同漏检 D02**：意图未规定 R8 封装，属意图盲区，不靠补断言凑数。
   2026-12-05 补齐意图依据后，手写集已能检出（见 D12）；模型断言集仍会漏检——这恰好说明
   「模型共享同一盲区」这个结论仍然成立。

**本次量化暴露并修复了一个真实缺陷**（详见 `docs/practice-log.md`）：
`production_file` 的 `magic` 参数在规格表里写「十六进制魔数串」，
实现却只认 `zip` / `json` 关键字 → 魔数与条目校验被**静默跳过**，损坏的 Gerber 也能 PASS。
现已兼容十六进制写法，且无法识别的取值返回 `ERROR` 而非静默降级。
修复后 D13 恢复检出（模型检出率 7/13 → 8/13）。

---

## D. 案例 3：独立最小工程 `i2c-pullup-min`（已实现）

目的：验证断言引擎的**跨工程通用性**，避免「只对 breath-led 一块板有效」的质疑。
被测对象：最小 I2C 从机板（AT24C02 EEPROM + 4 针接口 + 2 只 4.7kΩ 上拉 + 100nF 去耦），
30×20mm 双面板，5 器件 / 4 网络 / 18 引脚。**由 `lceda-pro` CLI 完整重新画板，非派生。**

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard run cases/i2c-pullup-min
```

**实测结果**：**35 条断言 / 32 PASS / 0 FAIL / 3 UNVERIFIABLE**，退出码 `0`。

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D1 | 工程与案例 1 无关 | 独立设计，非派生 | 独立 `.eprj3` / 原理图 / PCB / 生产文件，由 CLI 重新生成 | ✅ |
| D2 | 覆盖不同断言类型 | 至少覆盖案例 1 未涉及的断言 | **类型层面**：案例 3 早期相对案例 1 新增 1 类（`bom_footprint_match`），但 2026-12-05 案例 1 补 `B1-15c` 后**案例 1 也用了这一类**，类型层面已无新增；案例 3 的真实价值转为**数据形态覆盖**（见下） | ✅ |
| D3 | 断言集可复用 | 同一套断言类型经参数化后适用于两个工程 | **29 类**中案例 1 用到 27 类、案例 3 用到 25 类、案例 4 用到 26 类，三案例并集覆盖 26 类；未覆盖的 `pcb_format_crosscheck` 是**刻意**的（依赖本机 CLI，见 D8）；第 28 类 `pcb_pad_distance` **三个案例都没用**——三个案例的意图都没有规定去耦距离阈值，按纪律不加断言（见 D11）；案例 3 未用 `same_name_pins`（本板无同名多引脚器件）；案例 3 的 `pcb_component_footprint` 只断言 U1（意图未规定阻容封装） | ✅ |
| D4 | 证伪旋转/镜像假设 | 底层 + 非零角度器件与坐标文件一致 | C1（底层 90°）pad1 误差 0.0000mm；5 器件全部 ≤0.0004mm | ✅ |
| D5 | 验证覆铜降级路径 | 靠铺铜连通的网络必须 UNVERIFIABLE 而非 FAIL | GND → UNVERIFIABLE（附人工确认方法）；SDA/SCL/VCC 正常连通 | ✅ |
| D6 | 解析完整性 | 墓碑记录不得算失败、不得产生幽灵图元 | 703 行、失败 0 条、空 body 37 条（LINE 29 / VIA 6 / NET 1 / RULE_SELECTOR 1） | ✅ |

### D-1. 断言集构成

| 断言组 | 条数 | 覆盖内容 |
|---|---|---|
| C1-0~C1-9b | 23 | 器件数、18 个引脚归属、零悬空、阻值/封装/立创编号、GND 成员数、4 条拓扑断言、BOM/CPL 交叉验证、BOM 封装与网表封装一致性（C1-8c）、生产文件 |
| C2-0~C2-8 | 9 | 板框、铜层、焊盘同步、铜连通性、越框、坐标交叉验证、线宽、过孔、解析完整性 |
| C3-0~C3-1 | 2 | 上拉阻值匹配、GND 铺铜连通性（人工确认） |

### D-2. 本案例暴露并修复的两个解析器缺陷

均由真实数据触发，案例 1 无覆盖。两项修复均经**变异检验**确认有约束力。

| 缺陷 | 现象 | 修复 | 变异检验 |
|---|---|---|---|
| 底层器件焊盘层误判 | C1 在底层，但按封装库 PAD 记录的 `layerId=1` 判为顶层 → 底层 VCC 走线被判不导通 → VCC 假分裂（与 DRC 0 错误矛盾） | 贴片焊盘的实际层由**器件所在面**决定；通孔焊盘与过孔仍按 `layerId=12` 跨层 | 撤销修正 → 5 项测试失败 |
| 墓碑记录变幽灵过孔 | 删除图元后 `.epcb2` 残留空 body 记录，6 条空 VIA 被解析成 `(0,0)`、孔径 0 的过孔 → `pcb_via_size` 会误报 FAIL | 所有解析循环跳过空 body 记录；空 body **不计为解析失败**（`empty_body` 独立统计） | 撤销过滤 → 4 项测试失败 |

### D-3. 已知遗留（如实记录）

- 原理图 ERC 有 1 条库侧 warning（`ATTRMATCHCODE`，C1），无 error / fatalError。
  尝试 `update properties` 与二次 `replace` 均未消除；电气数据（Value / 封装 / 立创编号）读取正确。
- 板上曾删除 GND 走线与过孔，`.epcb2` 残留 29 条空 body 的 LINE 与 6 条空 body 的 VIA 墓碑记录
  （不含数据，解析器正确忽略）。
- **我也写错过一条断言**：初稿 C1-7e「A0 不得连到 VCC」在原理上必然 FAIL（A0 按意图接 GND，
  去耦电容使 GND↔VCC 存在通路）。地址引脚归属已由 C1-1 覆盖，该断言无新增判定能力，已删除（34 → 33）。
  与案例 1 的 B1-24 同类错误：断言必须对应意图中的一条独立要求。

### D-4. 断言集模板复用的说明

D3 的「可复用」指**断言类型（求值器）可复用**，不是同一份 `assertions.json` 直接套用——
断言由各自的设计意图生成，参数必然不同。案例 3 用到 28 类中的 25 类，
未用的 `same_name_pins`（本板无同名多引脚器件）与 `pcb_pad_distance`（意图未规定去耦距离阈值）
均与本板意图无关，不强行补断言
（与案例 1 的 D02 同一原则：断言必须对应意图中的一条独立要求；D02 本身已在补齐意图依据后解决，见 D12）。
（`pcb_component_footprint` 早期因「意图未规定阻容封装」未用，现已按意图回补 `C2-9` 只断言 U1。）

**如实说明 D2 的边界**：案例 3 相对案例 1 的**类型层面**优势已经消失——
早期它新增了 `bom_footprint_match`，但 2026-12-05 案例 1 补 `B1-15c` 后也用了这一类。
案例 3 剩下的真实价值是把这批求值器放到案例 1 未覆盖的**数据形态**上——底层器件、非零旋转、
真实覆铜、墓碑记录——从而暴露并修复了两个解析器缺陷（见 D-2）。

### D-5. 案例 3 的缺陷注入对照实验（已实现）

目的：验证断言集在**另一块独立工程**上同样能检出缺陷，并补上案例 2 未覆盖的缺陷类别。

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard inject cases/i2c-pullup-min \
    --json docs/defect-injection-case3/result.json --md docs/defect-injection-case3/report.md
```

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D5-1 | 检出率 | 注入缺陷必须被预期断言命中 | 5 / 5 = **100%** | ✅ |
| D5-2 | 零误报 | 对照组（E00，不注入）不得出现新 FAIL | 无新 FAIL | ✅ |
| D5-3 | 源案例不被修改 | 注入只作用于临时副本 | 源案例目录文件哈希前后一致（测试固化） | ✅ |
| D5-4 | 注入必须生效 | 注入后回读真实数据校验，不通过即报错 | 每种缺陷均有回读校验，失败抛 `InjectionError` | ✅ |
| D5-5 | 覆盖案例 2 未含的缺陷类别 | I2C 上拉缺失 / 地址冲突 / 封装与 BOM 不匹配 | E01 上拉缺失、E02 地址引脚配置错误、E03 封装与 BOM 不匹配，均命中 | ✅ |

**两点如实说明**：

- **E02 不是真正的「两个从机地址相同」冲突**：本板只有一个 I2C 从机，无法构造地址冲突。
  注入的是地址冲突的**成因**（A0 由 GND 改 VCC，地址 0x50 → 0x51），报告中原样标注。
- **E03 的检出断言 C1-8c 不是为这条缺陷补的**：其意图来源是「交付要求：交叉验证」，与 C1-8a 同源。
  补断言前 E03 实测未检出，该缺口如实记录在 `docs/defect-injection-case3/report.md`。


---

## D2. 案例 4：零人工介入验收（已实现；被测工程为本 Agent 自产自验）

目的：验证本工具在**零人工介入**下对现场绘制的工程给出可执行验收报告。

> **独立性必须如实标注**：被测工程 `ldo-3v3-min` 由**本项目的同一个 Agent** 用 `lceda-pro` CLI 现场绘制，
> 并由同一 Agent 自动验收。该案例验证零人工介入的验收流程，缺陷注入实验提供检出能力的对照。
> 独立上游产出与自动交接另见 [RC 低通案例](upstream-agent/README.md)。

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard run cases/ldo-3v3-min
```

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D2-1 | 被测工程来源 | 由画板工具现场生成（非派生、非手工） | 由 `lceda-pro` CLI 现场绘制：7 器件 / 5 网络 / 30×20mm 双面板；**来源是本 Agent，不是第三方画板 Agent** | ⚠️ 部分 |
| D2-2 | 零人工介入 | 从打开工程到产出报告无人工输入 | 全流程无人工输入；断言集在**画板之前**写好并冻结哈希 | ✅ |
| D2-3 | 报告可执行 | 每条违反项含图页、位号、引脚、网络、坐标 | 54 条断言：49 PASS / 0 FAIL / 5 UNVERIFIABLE，退出码 0 | ✅ |
| D2-4 | 先写断言再画板 | 断言集画板前冻结，事后修订须留痕 | 画板前哈希 `6219cff8…`；修订 D1-10a 后 `af8a76c3…`；v0.6.0 追加 `D1-11`（`led_current_limit_resistor`）后 `eff0b425…`，见 `cases/ldo-3v3-min/assertions-amendments.md` | ✅ |
| D2-5 | 缺陷注入对照实验 | 注入缺陷必须被检出且对照组零误报 | 27 种缺陷 **27 / 27 检出**，对照组零误报，断言类别级覆盖 26 / 27 | ✅ |

**首次运行暴露的两条 FAIL 都不是板子缺陷**：

| 首次 FAIL | 真实原因 | 处置 |
|---|---|---|
| D1-8d `topology_path`（VIN 经 U1 到 3V3） | **引擎缺陷**：拓扑模型不把多引脚器件当可穿越边，旧实现把「引擎无法穿越 IC」误报成「板子没有这条通路」 | 改引擎：判 UNVERIFIABLE 并写明原因；守住两条边界（via 中仍有可穿越边必须 FAIL；via 完全匹配不到器件必须 FAIL）；新增 6 项测试；案例 1/3 基线不变 |
| D1-10a `production_file` 要求 Gerber 含 `drl` 层 | **断言过度规定**：本板零过孔零通孔，客户端导出不生成钻孔文件；意图未要求板上有孔 | 修订 `require_layers` 为 `["gtl","gbl","gko"]` 并留痕；板子未改动 |

**缺陷注入的配套覆盖分析**：首轮 12 种缺陷跑完后，当时 26 类断言中有 **9 类从未被触发**，
因此补了第二批（F13–F25）专门覆盖盲区；补完后类别级覆盖 25 / 26（仅 `manual_confirm` 不可机械触发）。
第三批只加了 F26（网表文件损坏）：它此前会让引擎直接崩溃，修好容错后才成为「可检出的缺陷」（见 D10）。
v0.6.0 追加 `D1-11` 时再补 F27（LED 无限流电阻）：现为 27 种缺陷、类别级覆盖 26 / 27、条目级覆盖 33 / 54。
现行完整结果见 `docs/defect-injection-unified/README.md`；`docs/defect-injection-case4/report.md` 与 `coverage.md`
（由 `tools/gen_case4_coverage.py` 生成，数字不手写）为 F01–F26 时点的原始归档。

---


---

## D3. 案例数量与独立性的说明

官方要求「至少 3 个可运行的测试案例」。本项目设置 **5 个案例**，原因是案例 1 为官方指定练习题的产物（`breath-led`），案例 2 派生自案例 1，两者都可能不被计入「独立案例」。5 个案例可覆盖不同评审口径：

| 评审口径 | 计入案例 | 数量 |
|---|---|---|
| 全部计入 | 1 + 2 + 3 + 4 + 5 | 5 |
| 排除官方练习题产物 | 2 + 3 + 4 + 5 | 4 |
| 排除派生案例 | 1 + 3 + 4 + 5 | 4 |
| 同时排除练习题产物与派生案例 | 3 + 4 + 5 | 3 ✅ |

**2026-12-06 新增案例 5 解决了最后一种极端口径下不足 3 个的问题**：案例 5 `prompt-badge-4layer`
既不是官方练习题产物、也不是任何案例的派生——它是**官方教程的参考工程**（外部来源，固定 commit），
由本工具在**零人工介入**下验收（见 D18 节）。

**案例 4 的独立性必须如实标注**：案例 4（`ldo-3v3-min`）由**本项目的同一个 Agent** 用 EDA CLI 现场绘制，
并由同一 Agent 自动验收。该案例的缺陷注入对照检出全部 27 种缺陷，对照组零误报，断言类别级覆盖 26 / 27。
独立上游流程的现场交接数据见 [RC 低通案例](upstream-agent/README.md)。

---

## D4. 多模型交叉验证（规划 2(3)，已实现）

目的：让多个模型对同一批判定**独立**复核，分歧项自动升级为人工复核，
避免「单模型自查」与「多模型投票背书」两种伪验证。

**运行命令**：

```bash
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra \
    --json crosscheck.json --md crosscheck.md --record crosscheck-record.json
```

**三条硬规则**（违反任一条，交叉验证即退化为投票背书）：

| # | 规则 | 实现方式 | 对抗用例 |
|---|---|---|---|
| D4-1 | 模型票数不得翻转引擎判定 | `engine_verdict` 恒为引擎原值；模型结论只影响 `outcome` 与是否升级 | 全部复核员反对时 `engine_verdict` 仍为 `FAIL` |
| D4-2 | 不完整即升级 | 任一复核员失败或响应不合法，该项不得算作一致 | 1 同意 + 1 失败 → `incomplete` 并升级 |
| D4-3 | 复核员互相不可见 | 提示词只含断言、意图来源与引擎证据，不含其他复核员名称或结论 | `test_reviewer_independence` |

**判定状态**：`consensus` / `disputed` / `incomplete` / `failed` / `skipped`（引擎判 ERROR 时不调用模型）。
除 `consensus` 外全部升级为人工复核；分歧优先于失败上报，避免「有人失败」掩盖真实分歧。

**能力边界（报告末尾固定写明）**：模型看不到工程文件，只判断「判定与证据是否一致、证据是否充分」。
它能发现判定与证据不一致，**发现不了取证层本身的盲区**；且「一致不等于正确」——
案例 1 已证明多个模型会共享同一盲区（当时的 D02 全部漏检；该盲区后来因补齐意图依据而消除，
但「模型会共享同一盲区」这个结论本身仍然成立）。

**测试与变异检验**：

| 项 | 结果 |
|---|---|
| 测试（`tests/test_crosscheck.py`） | 60 项，全部通过 |
| 测试（`tests/test_crosscheck_guard.py`：矛盾检测 + 提示词版本） | **41 项，全部通过**（37 → 41，本轮 +4：检测器第二处误报的修复与边界） |
| 变异：把失败当同意（删 incomplete 分支） | 被捕获 |
| 变异：升级恒为 False | 8 项失败 |
| 变异：允许单复核员 | 2 项失败 |
| 变异：接受缺 reason 的响应 | 被捕获 |
| 变异：engine_verdict 被模型覆盖 | 被捕获 |
| 变异：分歧被失败掩盖 | 被捕获 |

**真实运行覆盖**（全部 `mode: live`，记录见 `docs/crosscheck-runs/`）：

| 案例 | 记录 | 复核条数 | 一致 | 分歧 | 含矛盾复核条目 | 不完整 | 真实调用 | 退出码 |
|---|---|---|---|---|---|---|---|---|
| `breath-led` | v2 | 13 | 11 | 2 | **1** | 0 | 52 | 1 |
| `i2c-pullup-min` | v2 | 3 | 3 | 0 | 0 | 0 | 12 | 0 |
| `ldo-3v3-min` | v2 | 4 | 4 | 0 | 0 | 0 | 16 | 0 |
| `breath-led` | v3 | 14 | 11 | 3 | **1** | 0 | 56 | 1 |
| `breath-led` | **v4（现行）** | 15 | 13 | 2 | **1** | 0 | **60** | 1 |
| `prompt-badge-4layer`（案例 5） | **正式** | 3 | **3** | 0 | 0 | 0 | **12** | 0 |
| `breath-led`（**PASS 项抽样 v1**，加细前） | `pass-sample/breath-led-b1-27-evidence-v1/` | 1 | 0（3/4 与引擎一致） | **1** | 0 | 0 | **4** | 1 |
| `breath-led`（PASS 项抽样 v2，第 1 轮加细） | `pass-sample/breath-led-b1-27-evidence-v2-counts/` | 1 | 0 | **1** | **1**（检测器误报） | 0 | **4** | 1 |
| `breath-led`（PASS 项抽样 v3，第 2 轮加细） | `pass-sample/breath-led-b1-27-evidence-v3-coverage/` | 1 | 0 | **1** | 0 | 0 | **4** | 1 |
| `breath-led`（**PASS 项抽样 v4，现行**） | `pass-sample/breath-led-b1-27.*` | 1 | **1** | 0 | 0 | 0 | **4** | 0 |
| `breath-led`（**PASS 项抽样 `B1-15c`，加细前**） | `pass-sample/breath-led-b1-15c-evidence-v1/` | 1 | 0（2/4 与引擎一致） | **1** | 0 | 0 | **4** | 1 |
| `breath-led`（**PASS 项抽样 `B1-15c`，加细后，现行**） | `pass-sample/breath-led-b1-15c.*` | 1 | **1** | 0 | 0 | 0 | **4** | 0 |
| `prompt-badge-4layer`（**PASS 项抽样 4 条**） | `pass-sample/prompt-badge-4layer-pass-sample.*` | 4 | **4** | 0 | 0 | 0 | **16** | 0 |

正式记录合计 **248 次真实调用（80 + 56 + 60 + 12 + 4 + 32 + 4）、0 次失败、0 次不完整**，引擎判定零翻转。
案例 4 首次按 `max_tokens=4096` 运行时有 1 条被推理模型的 reasoning 预算截断（记为 `incomplete`），该次尝试完整归档在 `ldo-3v3-min-max4096/`，**不计入正式记录**；正式记录为 `max_tokens=8192` 的重跑。v3 / v4 / 案例 5 统一用 `--max-tokens 8192 --timeout 240`。

**2026-12-06 本轮新增（v4 + 案例 5，72 次调用）**：
- **案例 1 v4** 首次把运行时取证断言 `B1-10`（器件不得重叠，FAIL）纳入交叉验证：15 条 / 60 次调用 / 13 一致 / 2 分歧 / 0 不完整。
  `B1-4a` 上 `zeoapi/gpt-6.2-sol` 仍判 `UNVERIFIABLE`（该断言只拿库属性，异议成立）；
  `B1-10` 上 `deepseek/deepseek-flash` 判 `PASS` 而理由写「交集 31×55 直接支持断言被违反」→ **真实自相矛盾**，被 `PASS` 侧关键词「违反」正确标记并升级人工复核。
  v3 里的 `B1-4b` 分歧与 `B1-26` 的矛盾这次都没有再出现——**同一断言、同一提示词，两次运行结论不同**，这正是「分歧只升级、不改判」的理由。
- **案例 5 首次有交叉验证记录**：3 条非 PASS 项（`PB-3` FAIL、`PB-18` FAIL、`PB-20` UNVERIFIABLE）**4/4 与引擎一致、零升级**。
  首次运行暴露矛盾检测器**第二处误报**：`PB-18` 上 `deepseek-flash` 判 FAIL 且理由支持违反，
  却因「取证数据与违反项**一致**」被 `FAIL` 侧关键词「一致」误标。已修（`FAIL` 侧「一致 / 符合 / 满足」
  在违反类语境下豁免，只作用于这三个词；`PASS` 侧与否定窗口未动）+ 4 项测试；首次运行原样归档在
  `prompt-badge-4layer-detector-fp/`，修完重跑后 **0 疑似矛盾**。用脚本按条目级标记重算两份记录：
  **v4 零差异（记录继续有效、不重跑）**，案例 5 仅 `PB-18` 的误标消失。

**PASS 项抽样（2026-12-06）**：

*第一版（`--ids B1-27`，4 次调用，加细前）*

- 选 `B1-27`（换值/换封装必须重新选型）是因为它在原始工程上是 **PASS 项**，而它的 PASS 来自运行时器件库查询——
  引擎**逐器件比对**后才得到结论，最值得让模型独立看一眼。
- 结果：3 个模型判 `PASS`（= 引擎），`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE` → **1 条分歧、升级人工复核、退出码 1，引擎判定不翻转**。
- **这条分歧指向证据粒度，不是引擎判定**：`eval_lcsc_reselection` 确实逐器件、逐字段比对了
  `Value` / `Supplier Footprint` / `Manufacturer Part`（`PASS` = 20 个器件都至少比中一个字段且零差异），
  但**写进报告、给到模型的证据只有一行摘要**（范围 / 可核对数 / 字段名 / 来源）加空的 `violations`——
  逐器件比对结果不在证据里，模型无法独立复核「零差异」，只能相信引擎摘要或判不可判定。

*设计方批准加细后（同日「先做 A，B」，`B1-27` 重跑 3 次共 12 次调用，全部归档未覆盖）*

| 轮次 | 证据新增 | 结果 |
|---|---|---|
| v2 | 比对字段合计 / 差异项数 / 每器件比中字段数区间 / 逐器件计数 | 0 一致 / 1 分歧：「6 个器件只比中 2 个字段，未说明是哪两个」；并暴露检测器**第三处误报**（已修） |
| v3 | 按字段覆盖 + 逐器件未比中的字段名 | 0 一致 / 1 分歧：3 个模型指出「`Value` 只覆盖 14/20」 |
| v4 | 区分「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」 | **1 一致 / 0 分歧 / 0 升级 / 退出码 0** |

- **v3 → v4 的核实是本轮最重要的发现**：那 6 个器件（LED / Type-C / XH2.54 / LMC555 / TP4056 等）
  **库侧与工程侧都没有 `Value` 属性**——连接器、IC、LED 本来就没有「值」。因此 v3 写「未比中 `Value`」**本身不准确**
  （读起来像漏核对）。v4 把两种情况分开写后，四个模型的理由都明确引用了这一区分，**一致可追溯到证据**。
- 同一改动在案例 5 的 `PB-21` 上更明显：`Value` 只比中 **27/294**，其余 **267 个器件两侧均无该属性**。
  **判定口径未变**（≥1 个字段可比且零差异即 `PASS`）；是否改成「值与封装都必须比中」属口径变更，未做（当时待决策）。
  **2026-12-16 设计方拍板改判**：声明字段必须在工程与系统库两侧都比中一致，「两侧均无」与「仅单侧有」都算未能比对，无确定差异时判 `UNVERIFIABLE`——
  `B1-27`（6 个器件无 `Value`）与 `PB-21`（267 个器件无 `Value`）均变为 UNVERIFIABLE；可用 `params.fields` 显式收窄到可比对字段。
- **边界**：一致 ≠ 该 `PASS` 被证明正确。模型复核的是「判定与证据是否自洽」，看不到工程文件与编辑器。

*扩大抽样（5 条 / 20 次调用）*

| 案例 | ID | 结果 |
|---|---|---|
| 1 | `B1-15c`（BOM↔网表封装一致） | **分歧**：两个 deepseek 模型判 `UNVERIFIABLE`——证据只有「比对 18 个器件封装一致」一句，无两侧取值与逐器件明细；升级人工复核 1 条。<br>**同日已加细并重跑：1 一致 / 0 分歧 / 0 升级 / 退出码 0**（见下） |
| 5 | `PB-9` / `PB-11` / `PB-14` / `PB-21` | **4/4 一致、零升级**；`PB-21` 的理由明确引用 v4 证据 |

- **B 最重要的产出**：`B1-15c` 复现了与 `B1-27` v1 **完全同型**的问题，说明「PASS 项证据粒度不足」是**系统性问题**而非个案。
  `bom_footprint_match` 的证据加细当时属新的口径变更、**未做**；**同日设计方批准后已完成，见下一小节**。

*`bom_footprint_match` 证据加细与 `B1-15c` 重跑（2026-12-06，4 次调用）*

- **口径与 `lcsc_reselection` 有意不同**：这一类的两侧封装取值**本身就是被比对的事实**，不写出来复核者无从判断，
  因此逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」；并**写明比对口径**「只比尺寸码与 IC 封装族+引脚数，
  不直接比完整字符串——两侧完整封装名不同属正常」，否则复核者会把 `LED0603` vs `LED0603-R-RD` 误判为不一致。
- **证据结构**（原摘要句逐字保留）：`比对 N 个器件封装一致` → `范围 / 可比对 / 一致 / 差异 / 无法比较` 计数
  →（有则）`BOM 缺位号 X 个（属 bom_netlist_match 职责，此处不判定）` → `比对口径：…` → `逐器件明细：…`
  （>30 器件只给聚合；范围内无器件写「（无器件进入比对）」）。`PASS` 与 `FAIL` 两路共用 `_bom_footprint_evidence_text`。
- **重跑结果**：1 条 / 4 次调用 / **1 一致 / 0 分歧 / 0 升级 / 退出码 0**；四个模型置信度均为 high，
  理由都直接引用了逐器件明细与比对口径；`astra` / `sol` 还指出 `J1` / `J2` 不在本断言范围内（与 `params.designators` 一致）。
  6,756 tokens，0 失败 / 0 不完整，**引擎判定零翻转**；正式记录累计 **244 → 248** 次。
- **基线零翻转**：案例 1 53 = 38 / 9 / 6、案例 3 35 = 32 / 0 / 3、案例 4 53 = 49 / 0 / 4；
  `docs/defect-injection*/result.json` 不含证据文本，无需重生成。
- **顺带暴露的既有行为（判定口径，未改）**：`designators` 指向网表不存在的位号时 `compared = 0` 仍判 **PASS**（真空通过）；
  加细后证据如实写「范围 0 个器件 …（无器件进入比对）」，是否改为 `UNVERIFIABLE` 待决策。
  **2026-12-16 核查：已于 2026-12-07 提交 `5b97567` 改为 `UNVERIFIABLE`**（`eval_bom_footprint_match` 中 `if absent or not compared: return _unverifiable(a, ev)`），
  由 `tests/test_bom_footprint.py` 的 `test_unknown_designator_requires_confirmation` / `test_partly_unknown_scope_requires_confirmation` /
  `test_empty_scope_is_visible_in_evidence` / `test_allow_uncomparable_requires_some_comparison` 四项锁住。
- 新增 7 项测试（`tests/test_bom_footprint.py` 18 → 25），全量 **679 → 686** 项全绿。
- 详见 [`docs/crosscheck-runs/README.md`](crosscheck-runs/README.md) 第四节之四、第四节之五、第四节之六与第八节第 10–13 项。

`--responses` 夹具模式的输出带 `mode=fixture` 与 `real_model_calls=0`，报告开头有醒目警告，**不得作为模型运行记录提交**。

---

## D5. 交付形态：CLI + Skill + MCP（规划 3，已实现）

| 形态 | 位置 | 说明 |
|---|---|---|
| 独立 CLI | `pyproject.toml` + `src/assertboard/cli.py` | `pip install -e .` 得到 `assertboard` 命令；零运行期依赖；不安装亦可用 `PYTHONPATH=src python -m assertboard` |
| Skill 包 | `skill/assertboard/SKILL.md` | 供宿主 Agent 加载：命令、报告读法、7 条硬规则（不得补断言凑数、不得伪造模型记录、模型不翻转判定、不得手改工程文件、失败如实说、不得只看检出率、证据缺失不得当作通过或缺陷） |
| MCP 模式 | `mcp/assertboard_mcp.py` | 零依赖 stdio JSON-RPC server，支持已准备案例和新工程交接 |

MCP 工具包括 `list_assertion_kinds`、`list_cases`、`run_acceptance`、`run_handoff`、`run_defect_injection`、`propose_repairs`、`audit_assertions` 和 `inspect_board_summary`。`run_acceptance` 返回体包含 `release`（投板结论、阻断项、严重度计数）与 `decidability`（可判定率及 UNVERIFIABLE 原因码）；传入可选 `since_report` 时返回 `baseline_comparison`（增量分类与 `gate.passed`）。

**MCP 的安全约束（均由测试固化）**：

| 约束 | 验证方式 |
|---|---|
| 不暴露 `crosscheck` / `generate`（会花钱调用外部模型） | `test_model_calling_tools_not_exposed`；变异「偷偷加回 crosscheck」→ 4 项失败 |
| 不写案例目录 | 缺陷注入前后案例目录全文件哈希一致（`test_source_case_not_modified`） |
| 临时副本用完即删 | 系统临时目录中 `assertboard-mcp-inject-*` 数量前后一致 |
| stdout 只写协议帧 | 子进程 stdio 冒烟：3 条请求 → 3 行响应，每行均为合法 JSON |
| 工具异常不得让 server 崩 | 变异「工具异常直接抛出」→ 测试报错 |

**测试**：34 项，全部通过（含真实子进程 stdio 冒烟）。

---

## D6. 规划中仍未实现的部分（如实列出）


对照项目简述（`docs/project-brief.md`），以下承诺**尚未兑现**：

| 规划项 | 现状 | 缺口 |
|---|---|---|
| 2(4) 缺陷定位：输出**图页**与**坐标** | ✅ **已实现** | 见 D7 节。仍缺**引脚级图页坐标**；纯网络级违反项不做定位 |
| 2(4) 生成**可执行修复补丁**并回归验证 | ✅ **已实现（只读提案 + 副本回归验证）** | `assertboard repair [--regress]`，见 D13 节。**不写回工程文件**（写回由人在 EDA 完成）；BOM / PCB 同步刻意不自动执行；「立创编号未重新选型」这条连带影响**已由 `B1-27` 覆盖**（2026-12-05 设计方确认交付要求后新增），因此同步 BOM 后回归**依然不通过**——如实记录 |
| 3 运行时取证（`lceda-pro` CLI + `invoke` 调 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*`） | ✅ **已实现** | `src/assertboard/evidence/runtime.py` + 6 类求值器，见 D17 节；**2026-12-06 扩展到生产数据取证（12 类，35 → 47），见 D18 节**。遗留缺口：「贴片库有货」无 API 可取证（只能 `UNVERIFIABLE`）；布通率接口需会改板的 jobId → 刻意不做；DFM 在非私有化构建不可用；案例 1 只采用有意图依据的两条（`B1-10` / `B1-27`） |
| 2(1) 举例：去耦电容**距离 < 5mm** | ✅ **引擎能力已实现，案例未采用** | 第 28 类断言 `pcb_pad_distance` + 真实文件级能力验证实验，见 D11 节。**三个案例的意图都没有规定距离阈值**，按纪律不加进任何案例的断言集；遗留边界：2D 焊盘中心距、不含过孔与回路面积、跨层低估、4 层板未验证 |
| 3 `doc format` / `format validate` | ✅ **已接入** | `pcb_format_crosscheck` 比对 PCB 解析的三项结构性计数。工程交接预检逐文件校验原理图、PCB、拼板和设计规则，定位结构错误，并在打开嘉立创前拦截。清单另行校验 JSON。[七份工程与五种损坏注入实测](board-checks.md#工程格式预检) |
| 4(a) 官方教程徽章 4 层板（294 器件） | ✅ **2026-12-06 已完成** | 案例 5 `prompt-badge-4layer`（`runtime_only` 外部工程）：4 层叠层、内电层覆铜、256 颗 LED 连通、Gerber/BOM/坐标非空均已实测；「贴片库有货」无 API 可取证（`PB-20` 人工确认）；官方「BOM 295 行」CLI 复现不了（只能 19 行分组 BOM）。**3 条非 PASS 项已由 2 家厂商 / 4 个模型交叉验证（12 次调用、4/4 一致、零升级）**。见 D18 节 |
| 4(b) 与「人工核对」「单模型自查」两种基线对比 | 部分（**单模型自查已做**） | **单模型自查基线已实测**：`deepseek-chat` 10 / 13、`gpt-6.2-astra` 12 / 13、引擎 13 / 13，对照组误报 0 / 1 / 0（见 D14 节）；**人工核对基线仍未做**：盲评包与评分器已就绪，等真人评审员填写。注入缺陷已补齐「I2C 上拉缺失」「地址冲突成因」「封装与 BOM 不匹配」（见 D-5） |
| 4(c) 上游画板 Agent 现场产出 | ✅ 独立上游流程已联调 | `gpt-6.2-sol` 生成设计，嘉立创 `easyeda-eprj3` 构建工程，AssertBoard 独立取证。社区 `easyeda-agent` 已完成测试板两版板框写入、保存与自动验收交接。[现场交接记录](upstream-agent/README.md) |
| 交付：演示视频 | ✅ **2026-12-09 已发布** | [哔哩哔哩](https://b23.tv/Tw1zx9h) · [抖音](https://v.douyin.com/PdJ-gCZ0Vi8/) · [快手](https://v.kuaishou.com/JRw92dbJ) · [小红书](https://xhslink.com/o/4kiLwN3z235)；脚本、107 条音频精确对齐字幕 `docs/demo-video/subtitles.srt` 与 11 条命令实跑素材 `docs/demo-video/materials/` 均已归档 |
| 多模型交叉验证的真实运行记录 | ✅ **已做** | 2 家厂商 / 4 个模型 / v2 **80 次真实调用零失败**（覆盖案例 1/3/4）；2 条分歧全部升级、1 条矛盾复核被自动标记，案例 3/4 全部一致，引擎判定零翻转；v1 归档在 `prompt-v1/`；记录见 `docs/crosscheck-runs/` |
| 由真实交叉验证产生的三项改进 | ✅ **已做** | 见 D9 节。遗留边界：矛盾检测是启发式（关键词 + 否定窗口，非语义理解）；案例 3 的板上封装断言只覆盖 U1；案例 1 的 `D02` 盲区已于 2026-12-05 解决（见 D12） |

---

## D7. 违反项定位：图页 + 双坐标系（规划 2(4)，已实现）

目的：违反项必须能直接拿去改板——既要指出「在原理图哪儿」，也要指出「在板子上哪儿」。

| 字段 | 含义 | 取证来源 |
|---|---|---|
| `sch_page` / `sch_x` / `sch_y` | 图页名与图页坐标（**原理图单位**） | 解析 `.esch2` |
| `pcb_x_mm` / `pcb_y_mm` | 板内坐标（**毫米**） | 解析 `.epcb2`；带引脚时取**焊盘坐标**，无引脚时取器件原点 |

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D7-1 | 器件级违反项必须同时给出两套坐标 | 图页坐标与 PCB 坐标均非空 | 案例 1 的 B1-3 / B1-4a / B1-4b 全部给出（如 `图页 P1(1120,180)` / `PCB(20.701,21.463)mm`） | ✅ |
| D7-2 | 两个坐标系不得混用 | PCB 坐标必须与坐标文件（CPL）一致 | 案例 1 R5 的 PCB 坐标与 CPL 行吻合（`test_pcb_coordinate_matches_cpl`） | ✅ |
| D7-3 | 带引脚的违反项取焊盘坐标 | 不得用器件原点冒充引脚位置 | `test_pin_level_violation_uses_pad_coordinate` | ✅ |
| D7-4 | 定位不得改变判定 | 取证缺失或补全失败时，判定结果原样返回 | 原理图缺失 → 判定不变、仅无图页定位；补定位抛异常 → 判定仍为 FAIL 而非 ERROR（`test_enrichment_failure_does_not_lose_verdict`） | ✅ |
| D7-5 | 只补空字段 | 求值器已填的定位不被覆盖 | `test_existing_location_is_not_overwritten` | ✅ |
| D7-6 | 原理图取证正确 | 最后一块才是图页本体；无位号的 COMPONENT 是电源/地符号 | 案例 1 读出 20 个器件、案例 3 读出 5 个，均无无位号器件 | ✅ |

**测试**：`tests/test_location.py` 20 项，全部通过。

**如实说明边界**：
- 纯网络级违反项（无位号，如 B1-19 / B1-21）**不做定位**——没有可指向的器件。
- 原理图取证目前只取**器件级**图页坐标，未取**引脚级**图页坐标。

---

## D8. 官方 format validate 交叉验证（规划 3，已实现）

**问题**：`pcb_parse_integrity` 只能证明「我的解析器没丢记录」，无法证明「我读到的记录数是对的」——
解析器统计自己，属于自证。

**做法**：新增第 26 类断言 `pcb_format_crosscheck`，用官方 `lceda-pro format validate`
（独立实现）反查本解析器的三项结构性计数。

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D8-1 | 三项结构性计数一致 | 文件记录数 / 文档数 / PCB 文档记录数 | 案例 1：1580 / 33 / 536；案例 3：703 / 13 / 273，**两侧完全一致** | ✅ |
| D8-2 | 只比对结构性事实 | 不采纳官方字段级 error / warning | 官方 lenient 模式对正常工程仍报 5 条 `SCHEMA_REQUIRED`（缺 `preferenceConfig` / `display`），未导致 FAIL | ✅ |
| D8-3 | 计数不一致即 FAIL | 两个独立实现对不上必须暴露 | 三类不一致各 1 项测试，且不一致优先于「不解释字段级 error」 | ✅ |
| D8-4 | 环境缺失不得当作通过 | CLI 不可用 / 超时 / 输出不可解析 | 一律降级为需人工确认，并写明「未做交叉验证」 | ✅ |
| D8-5 | 官方报 error 时不判 PASS | 本工具不解释其字段级语义 | lenient 模式仍报 error 时返回需人工确认 | ✅ |
| D8-6 | 输出解析健壮 | Electron 噪声行、缺字段、超时、OSError | 各 1 项测试，均有确定行为 | ✅ |

**测试**：`tests/test_format_crosscheck.py` 26 项（CLI 可用时真跑两个案例；不可用时整组跳过，不伪造结果）。

**如实说明边界**：

- **默认不写进案例断言集**。这条断言依赖本机装有嘉立创EDA CLI；放进案例会让「预期结果」随环境变化
  （无 CLI 时案例 3 会多出 1 条需人工确认项、退出码由 0 变 1）。启用方式见 README。
- **只覆盖 `.epcb2`**。`.esch2` 的官方校验结果尚未接入交叉验证。
- **不解释字段级 error / warning**。官方校验的字段语义本工具未建模，因此不据此判定。

---

## D9. 由真实交叉验证产生的三项改进（已实现，v2 复跑验证）

v1 的真实运行（`docs/crosscheck-runs/prompt-v1/`）暴露三个问题，其中两个是我方缺陷。
三项改进均已实现，并用提示词 v2 复跑验证（`docs/crosscheck-runs/`）。

### D9-1 新增第 27 类断言 `pcb_component_footprint`

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D9-1a | 板上实际封装可取证 | 由器件 `footprint_uuid` 找到封装文档并取名 | 案例 1 读出 8 个封装文档（`R0603` / `R0402` / `C0603` / `SOIC-8_...` 等），案例 3 读出 4 个 | ✅ |
| D9-1b | 只认板上封装，不认库属性 | 取不到板上封装时返回需人工确认，不得用库属性顶替 | 专项测试：把 `footprint_uuid` 指向工程外文档 → 需人工确认 | ✅ |
| D9-1c | 跨命名体系不误报 | 按尺寸码 / IC 封装族+引脚数比对 | 意图 `0603` vs 板上 `R0603` → 通过；意图 `0603` vs 板上 `R0402` → 违反 | ✅ |
| D9-1d | 真实数据可判违反 | 案例 1 的 R6/R7 板上为 `R0402`，意图 `0603` | `B1-4c` / `B1-4d` 判 FAIL，与库属性断言 `B1-4a` / `B1-4b` 结论一致 | ✅ |
| D9-1e | 违反项带定位 | 与其他器件级违反项一致 | 两条新违反项均含 `图页 P1(x,y)` 与 `PCB(x,y)mm` | ✅ |
| D9-1f | 可选库属性一致性检查 | `require_library_match` 时额外比对板上封装与库属性 | 库属性与板上封装不一致 → FAIL；无法比较 → 需人工确认 | ✅ |

**测试**：`tests/test_pcb_footprint.py` 20 项。**变异检验 3 项全部被捕获**：
不抽取封装名（11 失败 + 1 错误）、用库属性顶替板上封装（5 失败）、去掉不一致判定（3 失败）。

**模型侧实证（v2）**：两条新断言获得 **4/4 模型一致 FAIL**；
而仅拿库属性的 `B1-4a` 仍被 `gpt-6.2-astra` / `gpt-6.2-sol` 判 UNVERIFIABLE
（理由：供应商属性不能证明板上实际封装）。**该异议成立，且已被板上证据回答。**

### D9-2 提示词去歧义 + 版本标识

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D9-2a | verdict 语义无歧义 | 提示词明确「verdict 是复核员自己对断言的结论，不是评价引擎」并含真实反例 | `SYSTEM_PROMPT` 含「你自己对这条断言的结论」与 C2-3 反例 | ✅ |
| D9-2b | 版本可追溯 | 每份结果 / 报告 / 运行记录写入版本与指纹 | `prompt_version=crosscheck-prompt/2`、`prompt_sha256=b044f22469ca` | ✅ |
| D9-2c | 指纹防「忘了递增版本号」 | 改动提示词后指纹必变 | 专项测试：临时改动提示词 → 指纹变化 | ✅ |
| D9-2d | 修正有效 | 语义歧义导致的误答应消失 | `C2-3` 由 v1 的「3/4 答 PASS」变为 v2 的 **4/4 答 UNVERIFIABLE**（与引擎一致） | ✅ |

### D9-3 理由与结论疑似矛盾标记

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D9-3a | 能发现自相矛盾 | `PASS` 的理由说「违反 / 证据不足 / 不可判定」，或 `FAIL` 的理由说「符合 / 成立 / 通过」 | 真实案例（B1-19、B1-4b 口径、C2-3 口径）各 1 项测试命中 | ✅ |
| D9-3b | 否定语境不误报 | 「未发现违反」「不符合」「未发现与意图不一致」不得标记 | 4 项不误报测试 | ✅ |
| D9-3c | 命中只升级、不改判、不记失败 | 引擎判定不变；该复核仍为 `ok` | 专项测试：命中后 `engine_verdict` 不变、`ok=True` | ✅ |
| D9-3d | 汇总不低估 | 同时给出按 outcome 与按条目两个计数 | 矛盾且分歧时 `suspect=0` 而 `suspect_flagged=1` | ✅ |
| D9-3e | 真实运行命中 | 不是只在夹具里有效 | v2 案例 1 的 `B1-19`：`deepseek-flash` 再次自相矛盾，被自动标记（触发词「违反」） | ✅ |

**测试**：`tests/test_crosscheck_guard.py` 34 项。**变异检验 4 项全部被捕获**：
否定检测失效（3 失败）、检测整体失效（9 失败 + 1 错误）、命中不升级（1 失败）、
命中把复核记为失败（4 失败 + 1 错误）。

### D9-4 如实说明边界

- **矛盾检测是启发式**：关键词 + 否定窗口（前 6 字内无否定词），不是语义理解。
  命中不等于模型一定答错，未命中也不保证自洽。命中只保证「可疑的会被看见」。
- **只检测 PASS / FAIL**：`UNVERIFIABLE` 的理由天然同时提到「违反」与「符合」，
  `ERROR` 的理由多为取证失败描述，都不适合套关键词规则。
- **案例 3 的板上封装断言只覆盖 U1**：`C2-9` 已补（意图规定 U1 为 SOIC-8），
  阻容与连接器封装意图未规定，因此不加断言；对应注入缺陷 `E06` 已加入案例 3 缺陷集（6 / 6 检出）。
- **案例 1 的 `D02` 盲区已于 2026-12-05 解决**（见 D12 节）：它改的是 R8 的**器件库属性**封装，
  早期既无意图依据、也没有 BOM↔网表封装一致性断言。本轮实测发现**跨来源矛盾本身不需要知道
  R8 的设计封装**，设计方确认交付要求后新增 `B1-15c`，D02 转为检出。
  **纪律没有变**：仍然没有加「R8 封装必须是 0603」这种无意图依据的断言。
- **模型复核有方差**：同一断言在不同次运行里结论可能不同
  （`B1-4b`、`B1-19` 在两次 v2 运行中结论不同）。这正是「分歧只升级、不改判」的理由。
---

## D10. 取证鲁棒性：证据缺失不得当作通过，也不得误报成缺陷（已实现）

**问题**（由案例 4 注入实验暴露）：两个缺口都属于「证据不完整时的口径」问题。

| 缺口 | 后果 | 处置 |
|---|---|---|
| 网表文件损坏（非 JSON） | `Context` 构造时直接 `load_netlist` 抛异常 → 引擎崩溃，这类缺陷**永远检不出来**，只能看到「执行出错」 | 加载失败时退化为空网表并记录原因；`evaluate()` 对**依赖网表的 16 类断言**一律降级为 `ERROR`（取证失败），不拿空网表求值 |
| 网表为空（0 个器件） | `all_components_lcsc`「核对 0 个器件」判 `PASS` —— 真空通过，等于没检查 | 零可核对器件时返回 `ERROR`，不判 `PASS` |

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D10-1 | 证据损坏不崩溃 | 网表非 JSON 时仍能产出完整报告 | 案例 4 全部 54 条断言均有结果，无求值器抛异常 | ✅ |
| D10-2 | 证据缺失不误报成缺陷 | 依赖网表的断言只能 `ERROR`，不得 `FAIL` | 注入 F26 后新 FAIL **只有** D1-10b（网表文件本身）一条 | ✅ |
| D10-3 | 坏文件本身仍要检出 | 生产文件断言照常工作 | F26 由 `D1-10b` 检出（JSON 魔数 + 最小长度） | ✅ |
| D10-4 | 与网表无关的断言不受影响 | PCB 层断言照常求值 | 网表损坏时 `D2-0`（板框尺寸）仍 `PASS` | ✅ |
| D10-5 | 零对象不算核对过 | 无可核对器件时不得 `PASS` | 空网表下 `D1-6h` 为 `ERROR`；`D1-0`（器件总数 0 ≠ 7）仍 `FAIL` | ✅ |
| D10-6 | 依赖清单不许漏登记 | 任何读 `ctx.netlist` / `ctx.topology()` 的求值器必须在 `NETLIST_DEPENDENT_KINDS` 中 | 源码扫描测试：漏登记即测试失败 | ✅ |
| D10-7 | 案例配置错误仍要大声报错 | 断言集指向的网表文件根本不存在时不得静默降级 | 仍抛 `FileNotFoundError` | ✅ |

**测试**：`tests/test_robustness.py` 12 项；案例 4 注入测试增至 29 项（含 F26 崩溃回归）。
**回归**：案例 1（49 = 36 / 7 / 6）与案例 4（53 = 49 / 0 / 4）基线未变化；案例 3 因后续回补 `C2-9` 变为 35 = 32 / 0 / 3（见 `cases/i2c-pullup-min/assertions-amendments.md`）；全量 435 项全绿。

**如实说明边界**：

- 降级为 `ERROR` 的断言**不算检出也不算通过**：`ERROR` 是「工具/取证问题」，报告里必须与 `FAIL`（设计缺陷）区分开。
- 只对**网表**做了容错。PCB / BOM / CPL / Gerber 的取证失败仍按原有方式降级为需人工确认或 `ERROR`，未做统一改造。
- 依赖清单是**手工维护 + 测试扫描**的双保险，不是自动推导；新增断言类型时仍需人工判断是否读网表。

---

## D11. 去耦距离几何断言：引擎能力已实现，但按纪律不进任何案例（已实现）

**缺口来源**：项目简述的意图举例里有「所有电源引脚 100nF 去耦且**距离 < 5mm**」，
而引擎此前只有拓扑级判定——`topology_path` 能证明「电容跨接在电源与地之间」，
**证明不了「电容离电源引脚够近」**。

**为什么没有直接加进案例**：三个案例的意图**都没有规定去耦距离阈值**，
案例 4 的 `intent.md` 明写「本板不含去耦距离几何断言」。
按纪律（案例 1 的 `D02` 曾长期检不出、案例 4 的 `D1-10a` 过度规定），**没有意图依据就不加断言**；
凭经验设 5mm 写进断言集，等于替设计方凭空加了一条意图之外的约束。
因此本项交付的是**引擎能力 + 能力验证实验**，不是任何案例的新断言。
（对比 D12：那里补的是**设计方确认的意图依据**，所以可以加断言；这里没有意图依据，所以不加。）

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D11-1 | 距离可取证 | 由 PCB 焊盘绝对坐标算出两组焊盘的最小中心距 | 案例 3 `C1↔U1.8` = 9.713mm（跨层）、`C1↔U1.4` = 6.023mm；案例 4 `C1↔U1.3` = 4.282mm、`C2↔U1.2` = 8.183mm、`C2↔U1.4` = 14.123mm | ✅ |
| D11-2 | 判定由几何证据驱动，不是常数 | 真实文件级注入把电容挪远后，同一阈值下的判定必须翻转 | 三组配对在 15mm 阈值下全部「原始 PASS → 挪远 FAIL」；案例 4 的 `C1↔U1.3` 在 5mm 下「PASS → FAIL」 | ✅ |
| D11-3 | 注入必须回读校验 | 脚本跑完不等于注入生效 | 重新解析 PCB 校验器件坐标已变、距离已变大，否则实验判为无效；源案例 PCB 哈希校验未变 | ✅ |
| D11-4 | 数字须经独立实现交叉核对 | 求值器给出的距离不能只由求值器自己说了算 | 脚本内另写一份最小中心距实现，与求值器证据逐项比对，偏差 > 0.001mm 即判实验无效 | ✅ |
| D11-5 | 阈值边界含等 | `max_mm` 等于实测距离判 PASS，略小判 FAIL | 专项测试覆盖边界 | ✅ |
| D11-6 | 省略 pin 取全部焊盘的最小值 | `from` / `to` 不写 pin 时取该器件全部焊盘 | 案例 3 `C1 × U1` 取全局最小 6.023mm，证据写明「8 个焊盘 × 2 个焊盘」 | ✅ |
| D11-7 | 取不到坐标不伪装成通过 | 位号不存在 / 引脚不存在 / 无焊盘记录 / 未配置 PCB → UNVERIFIABLE | 4 项专项测试；引脚不存在时证据列出真实焊盘号 | ✅ |
| D11-8 | 断言定义有误必须 ERROR | 缺参、`max_mm` 非正或类型错、`from`/`to` 非对象、缺 designator、from 与 to 同一焊盘集合 | 5 项专项测试（同一焊盘集合距离恒为 0，必须报错而不是白送 PASS） | ✅ |
| D11-9 | 纪律锁 | 任何案例的断言集出现 `pcb_pad_distance` 即测试失败 | `test_not_used_by_any_case` 扫描 `cases/*/assertions.json` | ✅ |
| D11-10 | 报告里的拓扑结论须现场核对 | 「拓扑断言都是 PASS」不能空口断言 | 脚本现场跑案例核对 `C1-7c` / `D1-8a` / `D1-8b` 均为 PASS，否则判实验无效 | ✅ |

**测试**：`tests/test_pcb_pad_distance.py` 27 项（24 项求值器 + 3 项实验脚本与归档一致性）。
**回归**：三案例基线未变化（案例 1 = 49 = 36 / 7 / 6；案例 3 = 35 = 32 / 0 / 3；案例 4 = 53 = 49 / 0 / 4）；
全量 **462 项全绿**（435 → 462）。

**实验给出的真实信息**（按 5mm 经验值，阈值由实验设定、不是任何案例的意图）：
案例 3 的 C1（9.713mm）与案例 4 的 C2（8.183mm）都不达标，案例 4 的 C1（4.282mm）达标。
这三块板子的去耦拓扑断言全部 PASS——**距离是拓扑断言完全看不见的信息**。
是否接受超限由工程师判断（案例 3 的 C1 放底层并旋转 90° 是 `intent.md` 故意为之的验证安排），引擎只负责把证据摆出来。

**如实说明边界**：

- 距离是**焊盘中心的 2D 距离**，不含焊盘尺寸、层间过孔与回路面积；
  电容在底层、经 via 回到顶层时 2D 距离会**低估**真实回路长度（证据里写明两层）。
- 阈值必须来自设计意图原文；本实验的 5mm / 15mm 只是实验设定，**不构成推荐值**。
- 只在两块 2 层自建板上验证过；4 层板、内电层未覆盖。
- 本项**不修改任何案例的断言集**；若将来某个案例补上距离要求，须同时更新该案例断言集与 `test_not_used_by_any_case`。

---

## D12. 案例 1 的 `D02` 盲区：补齐意图依据后解决（已实现）

**缺口**：`D02`（R8 的网表 `Supplier Footprint` 由 0603 改为 0402，BOM 仍为 `R0603`）
长期检不出来，被如实记为断言集盲区——意图只规定了 R6/R7 的封装，没有规定 R8。

**本轮实测改变了判断**：只读探测显示，**D02 不需要知道 R8 的设计封装就能检出**——
BOM 与网表互相矛盾本身就是交付物缺陷，而引擎的 `bom_footprint_match` 早有这个能力
（案例 3 的 `C1-8c` 在用）。缺的只是**意图依据**：交付要求是否包含「BOM 封装与网表一致」。

**处置**：该要求由**设计方在 2026-12-05 明确确认**后写进案例 1 的 `intent.md` 交付要求
（并留补充说明，注明原文只写位号集合），断言集新增 `B1-15c`。引擎不代写意图。

| # | 验收项 | 判定条件 | 实测 | 状态 |
|---|---|---|---|---|
| D12-1 | 能力早已存在 | 引擎能用 `bom_footprint_match` 比对 BOM 与网表封装 | 案例 3 的 `C1-8c` 早已在用 | ✅ |
| D12-2 | 对照组零误报 | 未注入的原始工程必须 PASS | 原始工程 PASS「比对 18 个器件封装一致」 | ✅ |
| D12-3 | D02 可检出且零连带 | 注入后新 FAIL 只能是 `B1-15c` | 当时 `new_fail_ids = ["B1-15c"]`、`collateral = []`；**2026-12-05 加入 `B1-27` 后为 `["B1-15c", "B1-27"]`，两者都是预期命中，仍零连带** | ✅ |
| D12-4 | 不因不可比而降级 | 限定到命名体系可比的器件后仍能判定 | 不限定时整条断言因 J1/J2 不可比降级为 UNVERIFIABLE；限定 18 个器件后对照组 PASS、D02 FAIL | ✅ |
| D12-5 | 检出依据不是「R8 应为 0603」 | 断言集里不得出现无意图依据的 R8 封装要求 | 断言集仍无 R8 封装断言；`B1-15c` 判的是跨来源矛盾 | ✅ |
| D12-6 | 纪律仍然成立 | 补的是意图依据，不是凭经验补断言 | `intent.md` 有设计方确认的补充说明；`cases/breath-led/assertions-amendments.md` 留痕 | ✅ |

**基线与注入实验的变化**：

| | 断言数 | PASS | FAIL | UNVERIFIABLE | 退出码 |
|---|---|---|---|---|---|
| 修订前 | 49 | 36 | 7 | 6 | 1 |
| 修订后 | 50 | 37 | 7 | 6 | 1 |

| | 缺陷数 | 检出 | 漏检 | 对照组误报 |
|---|---|---|---|---|
| 修订前 | 13 | 12 | D02 | 无 |
| 修订后 | 13 | **13** | 无 | 无 |

**测试**：`tests/test_injection.py` 新增「D02 由 `B1-15c` 检出且零连带」与
「`B1-15c` 在未注入工程上必须 PASS」两项，替换掉原先的「盲区必须未检出」锁；
`tests/test_mcp.py` 同步 49 → 50、PASS 36 → 37、检出 12 → 13、`undetected` 由 `["D02"]` 变为 `[]`。
**回归**：全量 **463 项全绿**（462 → 463）；案例 3（35 = 32 / 0 / 3）与案例 4（53 = 49 / 0 / 4）基线未变化。

**如实说明边界**：

- **J1 / J2 的封装一致性仍需人工核对**：两个连接器的封装命名跨来源不可比
  （网表 `SMD` / `XH2.54-2PSMD` vs BOM `USB-C_SMD-TYPE-C-31-M-12_1` / `CONN-SMD_2P-P2.50-WT`），
  引擎不肯伪装成一致，因此排除在 `B1-15c` 之外。
- **没有加「R8 封装必须是 0603」**：意图仍未规定 R8 的设计封装，本轮补的是交付物自洽。
- **案例 3 相对案例 1 的类型优势消失**：早期案例 3 新增的 `bom_footprint_match` 现在案例 1 也用了，
  案例 3 的价值转为数据形态覆盖（底层器件、非零旋转、真实覆铜、墓碑记录）。已在 D2 / D-4 更正。
- **未重跑案例 1 的多模型交叉验证**：`B1-15c` 在原始工程上是 PASS 项，不在 `--scope non-pass` 范围内。
- **模型断言集未重新生成**：`docs/assertion-quality/` 的手写集数字是 47 条时的历史快照，已加注说明。

---

## D13. 修复提案与回归验证（规划 2(4) 后半段，已实现）

**缺口**：违反项定位早已实现，但「生成可执行的修复补丁并回归验证」一直未做。

**实现**（`src/assertboard/repair.py` + `assertboard repair [--regress]`）：

| 能力 | 做法 | 边界 |
|---|---|---|
| 提案分级 | `mechanical` / `needs_decision` / `needs_design` | 目标值只来自断言的意图依据；引擎不猜值 |
| 连带影响 | 按真实工程数据算出（立创编号、BOM、板上封装） | 只列清单，不自动执行 |
| 回归验证 | 机械提案应用到**案例副本**，重跑同一断言集逐条对比 | 源案例只读（哈希由测试固化） |
| 阻断判据 | 出现**新增违反**或**新增求值错误**即未通过（退出码 3） | 可当 CI 门禁 |

**案例 1 实测（现行：9 条违反 → 3 条机械 + 6 条需人工设计）**：

| 场景 | 已修复 | 仍违反 | 新增违反 | 结论 |
|---|---|---|---|---|
| 只改网表属性 | B1-3 / B1-4a / B1-4b | B1-4c / B1-4d / B1-19 / B1-21 / B1-26 / **B1-10** | **B1-15c** + **B1-27** | **未通过**（BOM 仍为 `R0402`；且换值/换封装没换料号） |
| 再同步 BOM | 同上 | 同上 | **B1-27** | **未通过**（`B1-27` 判 FAIL：编号与值/封装不自洽） |

> 2026-12-05 之前，第二行是「通过」。变化原因不是引擎变严，而是设计方确认
> 「换值/换封装后立创编号必须重新选型」为交付要求后新增了 `B1-27`，
> 原来漏检的那条连带影响现在被检出了。详见 D17 节与 `docs/repair/experiment.md`。

**如实说明边界**：

- **不写回工程文件**，也不提供写回开关；写回由人在 EDA 里完成。
- **BOM / PCB 同步刻意不自动执行**：那需要人工确认（尤其 BOM 用库全名、网表用简称，
  命名映射是假设），自动改会让回归验证失去意义。对照实验里用到的
  `R0402 → R0603` 映射在 `tools/exp_repair_with_bom_sync.py` 中显式声明为假设。
- **回归通过 ≠ 板子没问题**：即便重新选型后回归能通过，仍违反 6 条
  （板上封装 2 条 + 缺定时电阻 2 条 + VCC 无供电来源 1 条 + 器件重叠 1 条），全属人工设计范畴。
- **「编号与值/封装不自洽」已不再是盲区**：`B1-27`（`lcsc_reselection`）覆盖了它。
  修复要真正通过，必须由人重新选型；引擎只把这条连带影响列出来，不猜编号。
- **MCP 未暴露 repair 工具**：保持 4 个只读工具不变。
- **PCB 层提案一律 `needs_design`**：换板上封装等于重新布局，引擎不给具体改法。

**回归**：本节实现时全量 **492 项全绿**（463 → 492：新增 `tests/test_repair.py` 29 项）；
现行全量与三案例基线见 D17 节（602 项；案例 1 = 53 = 38 / 9 / 6）。

---

## D14. 基线对照：单模型自查已实测，人工核对待填写（规划 4(b)）

**缺口**：4(b) 要求把检出率与误报率和「人工核对」「单模型自查」两种基线对比；此前只做了
「手写断言集 vs 4 份模型断言集」，两条基线都没做。

**实现**（`src/assertboard/baseline.py` + `tools/exp_baseline_single_model.py` + `tools/manual_baseline_pack.py`）：

| 能力 | 做法 | 边界 |
|---|---|---|
| 数据摘要 | 只读 `export/` 与 `pcb/`，整理网表 / BOM / 坐标 / PCB / 生产文件事实 | **不读 `assertions.json`，不含任何判定或期望值**（测试锁住） |
| 单模型自查 | 每个模型独立构成一条基线，只拿「设计意图 + 摘要」自行报缺陷 | 不做多模型汇总，不参考引擎判定 |
| 打分 | 事先写定的签名（位号 + 关键词），只把本变体注入的缺陷计入检出 | 机械规则，非语义理解；原始响应全部落盘 |
| 人工核对 | 盲评包：14 个变体、编号打乱、key 放包外；同一套签名打分 | **0 份表单已填写 → 该基线仍未完成** |

**实测（案例 1，13 种注入缺陷 + 1 个对照组，28 次真实调用零失败）**：

| 评审方 | 检出 | 漏检 | 对照组误报 | 命中已知真实违反 |
|---|---|---|---|---|
| AssertBoard 引擎 | **13 / 13** | 无 | **0** | 7 / 7（断言级） |
| `deepseek/deepseek-chat` | 10 / 13 | D08 未布通、D10 线宽、D11 BOM 遗漏 | 0 | 3 / 4 |
| `zeoapi/gpt-6.2-astra` | 12 / 13 | D08 未布通 | **1** | 4 / 4 |

**如实说明边界**：

- **每个变体每个模型只跑一次**（temperature=0），没有方差。
- **摘要由本项目取证层生成**：取证层的盲区是基线与引擎的共同盲区，不是基线的独立发现。
- **修掉一条会低估基线误报的打分漏洞**：早期版本把「命中其它注入缺陷签名」的报告豁免出未覆盖报告，
  恰好把对照组上 zeoapi 报的 VCC 问题豁免掉了；已修正并用归档响应重算（`--rescore`，不产生新调用），
  由 `test_matching_another_injected_signature_is_not_exempt` 锁住。
- **注入变体上的额外报告不计入误报率**，其中既有可能是真实缺陷，也有错误报告
  （deepseek 在 D05 变体上报「U1 的 TH 与 DC 被短接」，实测不成立）。
- **基线报出一条引擎未覆盖的候选盲区**（见下）——**2026-12-05 已转正**，见 D16 节。

**候选盲区：VCC 无供电来源（当时未补断言 → 2026-12-05 已转正为 `B1-26`）**

`gpt-6.2-astra` 在**对照组**上报：「BAT 没有为板内 VCC 供电的路径」；同一问题在 14 个变体中的 7 个里出现。
只读核实：VCC 的 7 个成员是 `R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8`——
**没有连接器引脚，也没有稳压器输出**；`U3` 是 TP4056，按数据手册第 8 脚是 CE 而非电源输出。
意图只写了「U1 与 U2 的 VCC（8 脚）与 GND（1 脚）必须正确接电」，**没有规定「板内供电网络必须有供电来源」**，
而 `B1-2` 只判定「VCC 引脚是否接在 VCC 网络上」——接对了网络、但没有电源驱动，查不出来。

当时按纪律**不加断言**（与 D02 同一处理）。**本轮设计方拍板「VCC 供电要求按项目的来」**，
核实意图原文后补交付要求与数据手册要点，新增第 29 类断言与 `B1-26`（见 D16 节）；
用 4 家数据手册**独立复核**了模型当年的判断（TP4056 第 8 脚确为 CE、无电源输出引脚）。
基线重算后，这条报告由**误报转为命中已知真实违反**（`gpt-6.2-astra` 对照组误报 1 → 0、命中 4 → 5）。

**回归**：全量 **518 项全绿**（492 → 518：新增 `tests/test_baseline.py` 26 项）；
三案例基线未变化；源案例只读（哈希由测试固化）。

---

## D15. 人工核对盲评包修正 + 演示视频录制前准备（2026-12-05）

**盲评包的一处不公平已修正**：单模型基线拿到的是「设计意图 + 数据摘要」，
而盲评包原先**只给评审员数据摘要**——没有意图，人无法判断「与意图不符」，人工基线会被系统性低估。
现在 `manual-pack/intent.md`（所有变体共用）与评审须知 `manual-pack/README.md` 随包发出，
每份 `digest.md` 顶部指向意图；重新生成后**编号映射未变**（固定种子 20261205）。

**评分器加了防呆**：空白表单与「确实没发现问题」在文件里长得一样，
所以 `score` 会检测未填写的表单——只要还有空白就**拒绝生成结果文件**（退出码 2），
避免提前跑出一个「0 / 13」的假结果；调试可加 `--allow-incomplete`（结果带 `incomplete: true`）。
实测：当前 14 份表单全空白 → 拒分、退出码 2、未生成结果文件。

**演示视频录制前准备**（成片仍未录）：

| 项 | 状态 |
|---|---|
| 脚本对齐赛事页「功能演示」四项要求 | ✅ 使用场景 / 真实输入+操作过程+可核验结果 / 条件变化或异常处理 / 完成情况+限制+复现方法；统一话题 `#嘉立创EDA AI生态热身赛` |
| 旁白语速校验 | ✅ 首轮校验发现原镜头 8 把 **717 字塞进 40 秒（17.9 字/秒）**，念不完；已拆成「完成情况」与「限制与复现」两个镜头并按字数重排时间轴 → 2253 字 / 8 分 15 秒 / 4.6 字/秒。<br>**2026-12-05 二次重排**：加入 `B1-26`（VCC 无供电来源）与交叉验证 v3 的旁白后，镜头 2、7 一度过快（6.4 / 7.7 字/秒），按 `make_demo_subtitles.py --suggest` 重排全片时间轴 → **2440 字 / 8 分 26 秒 / 4.8 字/秒**，11 个镜头仍全部落在 3.5–6.0 字/秒。<br>**2026-12-05 三次重排**：把交叉验证 v3 旁白里「三次运行都原样归档」改成如实表述（第 2 次只留控制台日志）后，镜头 7 升到 5.6 字/秒，按建议把镜头 7 加长 8 秒并顺延后续镜头 → **2479 字 / 8 分 34 秒 / 4.8 字/秒**，字幕 159 条 |
| 字幕 | ✅ `docs/demo-video/subtitles.srt`，**159 条**（三次重排后重新生成），由 `tools/make_demo_subtitles.py` 从脚本生成 |
| 实跑素材 | ✅ `docs/demo-video/materials/`：7 条只读命令实跑落盘 + 退出码核对（`tools/prepare_demo_materials.py`）；顺带修正脚本事实——`repair` 有提案时退出码是 1，`--regress` 未通过是 3 |
| 录制 / 配音 / 发布 | ⬜ **未做**（需要真人录屏；配音可用真人或 AI，用 AI 须在简介标注） |

**回归**：全量 **543 项全绿**（521 → 543：新增第 29 类断言的 18 项测试、盲评打分口径 1 项、修复提案合并 1 项、矛盾检测器误报修复 3 项，并同步更新案例 1 的固化数字）；
案例 3 / 4 基线未变，**案例 1 基线已变**（51 = 37 / 8 / 6，见 D16）；源案例只读（哈希由测试固化）。

---

## D16. 板内供电网络必须有供电来源：第 29 类断言 `power_net_supply_source`（2026-12-05）

**来源**：单模型自查基线曾报出「VCC 网络 7 个成员里没有任何连接器引脚或稳压器输出，疑似无供电来源」。
当时**无意图依据，按纪律不加断言**，记为候选盲区。本轮设计方拍板「VCC 供电要求按项目的来」，
核实意图原文后补依据并转正。

### 意图依据（不是凭经验补断言）

| 意图原文 | 推论 |
|---|---|
| 「一块用单节锂电池供电、可通过 Type-C 充电的 555 呼吸灯板」 | 供电入口是电池与 Type-C |
| 「VBUS 网络来自 Type-C，**VCC 是板内供电网络**，两者不可混接」 | VCC 是被供电网络，不是入口 |
| 「U1 与 U2 的 VCC（8 脚）与 GND（1 脚）**必须正确接电**」 | 「正确接电」必然要求该网络存在供电来源 |

新增交付要求条目与「数据手册要点」（TP4056 引脚功能）由**设计方确认**后写入 `cases/breath-led/intent.md`，
引擎不代写意图。修订留痕见 `cases/breath-led/assertions-amendments.md` 第二部分（含前后 SHA-256）。

### 工程事实（只读核实）

| 网络 | 成员 |
|---|---|
| `VCC`（7） | `R1.2, R4.2, U1.4, U1.8, U2.4, U2.8, U3.8` |
| `BAT`（3） | `C6.1, J2.1, U3.5` |
| `VBUS`（4） | `C2.1, J1.A4B9, J1.B4A9, U3.4` |

`VCC` 与入口网络之间**唯一**的联系是 `U3`（多引脚器件），**没有任何二端器件桥接**。
按 TP4056 数据手册（4 家来源一致），`U3.8` 是 **CE（芯片使能输入）**，TP4056 **没有电源输出引脚**。
网表 `pinInfoMap` 的 `name` 字段全为空，**无法从工程文件证明引脚功能**。

**结论：按当前网表，案例 1 的 U1/U2 第 8 脚无电，板子上不了电；而 ERC 0 error、DRC 0 项错误。**

### 判定口径（四态）

| 情形 | 判定 |
|---|---|
| `power_net` 本身是入口网络 / 意图声明的供电连接器引脚落在其上 / 经 `via` 无源二端器件有通路 / 已声明的电源输出脚落在其上 | PASS |
| 只有多引脚器件相连且**未声明**引脚功能 | UNVERIFIABLE（要求人工用数据手册核对） |
| 二端器件相连但不在意图允许的 `via` 内（如二极管，网表不含方向） | UNVERIFIABLE |
| 已声明但落在该网络上的引脚都不是电源输出 / 无任何器件联系 / `power_net` 不存在 | FAIL |
| 入口网络一个都不存在 | UNVERIFIABLE |
| 参数错误 | ERROR |

**引擎不把多引脚器件当作可穿越的边**——否则「BAT 经 U3 到 VCC」会被当成有来源，而网表并不描述 U3 内部导通关系。
默认 `via=["R","L"]` 不含二极管，因为网表不含方向信息；默认 `exclude_nets=["GND"]`，
否则任何网络都能经 GND 假装有来源。两条边界由 `tests/test_power_supply.py` 固化（18 项）。

### 实测

| 项 | 结果 |
|---|---|
| 案例 1 基线 | 51 = 37 PASS / **8 FAIL** / 6 UNVERIFIABLE，退出码 1；`B1-26` FAIL，定位到 `VCC` 与 `U3.8`（图页 `P1(350,300)`、PCB `(13.335, 17.8943) mm`） |
| 零连带 | 其它 50 条断言判定未变；注入实验仍 13/13、对照组零误报，且 `B1-26` 在 13 个注入变体中无任何附带检出 |
| 修复提案 | `needs_design`（引擎不能替你决定电源方案）；回归验证中保持「仍违反」，不影响既有回归结论 |
| 单模型基线重算 | `--rescore`（未调用模型）：`gpt-6.2-astra` 对照组误报 1 → **0**、命中已知真实违反 4 → **5**；`deepseek-chat` 不变（10/13、误报 0、命中 3） |
| 案例 3 / 案例 4 | **未加该断言**（意图没有规定供电来源要求），由 `TestCaseUsage` 锁住 |

### 刻意没做的

- **没有改板子**：引擎只读、不写回工程。修法（VCC 接 BAT 或经二极管；`U3.8`(CE) 应接高电平或 GND）
  只能写进修复提案与文档，由设计方决定。案例 1 作为被测工程保留该缺陷。
- **没有加「VCC 必须等于某电压」这类断言**：意图没有规定电压值。

**回归**：全量 **543 项全绿**；源案例只读（哈希由测试固化）。

---

## D17. 运行时取证：`lceda-pro` CLI + `invoke` 调 `eda.sch_*` / `eda.pcb_*` / `eda.lib_*`（2026-12-05）

**缺口**：项目简述第 3 节承诺「通过 CLI 与 `.eprj3` 读回实际网表、器件属性、封装、坐标与 DRC/DFM 结果」，
但此前引擎只解析导出文件与 `.epcb2` / `.esch2`，**没有任何一条断言真正调用过 EDA 扩展 API**。
本轮把它补上，并按设计方确认把两条新交付要求落进案例 1。

### 能力与口径

| 项 | 做法 | 边界 |
|---|---|---|
| 取证入口 | `lceda-pro doctor` → `open --path <.eprj3>` → `invoke` 执行只读探针 JS → `session close --destroy` | 探针只用查询类 API；**在工程副本上取证**，不手改工程文件 |
| 6 类新断言 | `sch_erc_clean`、`sch_component_no_overlap`、`pcb_drc_gate`、`pcb_drc_detailed_clean`、`pcb_stackup`、`lcsc_reselection`（断言类型 29 → **35**） | 只依据编辑器内取到的真实数据，不采信生成过程自述 |
| 证据模式 | `ASSERTBOARD_RUNTIME` = `archived`（**默认**）/ `fresh` / `auto` / `off` | 默认只读归档证据并校验**工程文件清单哈希**，不一致即 `UNVERIFIABLE`；评审环境不会临时拉起编辑器，结果可复现 |
| 不得视为通过 | `checkDetailed` 抛 `INCOMPLETE_RESULT`、`failedItems > 0`、`uncheckedComponents` 非空、`waitForAllDocsConsistent` 返回 `ok=false & timeout=false`、门禁 false 但详细结果 passed 且 0 违规（自相矛盾） | 一律 `UNVERIFIABLE` |
| 修复回归口径 | `fixed` 只收 FAIL→PASS；新增 `unverified_after`（FAIL→UNVERIFIABLE/ERROR）；`passed` 要求无新增违反、无新增错误**且无 `unverified_after`** | 补丁改了工程文件后归档证据失效，不得把「验证不了」谎报成「修好了」 |

**实测踩到的工程事实（全部靠实测，不靠猜）**：

- `open --path` 只接受 `.eprj3` **文件**，传目录返回 `INVALID_ARGS: unsupported file type`。
- **工程是异步载入的**：`open` 约 0.4s 返回，但 `eda.dmt_Project.waitForReady()` 前 3–9 次返回 `false`；
  立刻读列表会拿到空工程树。最终方案是在环境探针内**以官方屏障为准做有限次重试**（最多 40 次、间隔 500ms），
  始终不就绪即判取证失败，**绝不在空工程树上继续**。
- 图页列表的权威来源是 `getAllSchematicsInfo()` 里每个原理图的 `page` 数组；
  `getAllSchematicPagesInfo()` 在部分情况返回不可迭代值，已弃用。
- `LIB_Device.getByLcscIds` **只接受单个 C 编号字符串**（复数名有误导），且必须传 `libraryUuid`
  （`lib_LibrariesList.getSystemLibraryUuid()`）才能命中；返回的 `otherProperty` **没有库存字段**
  → 「贴片库有货」**无法取证**，只能如实标 `UNVERIFIABLE`。
- 叠层 `zIndex` 自顶向下递增（实测 TOP=1000 / SUBSTRATE=1001 / BOTTOM=9000），铜层序列按 `zIndex` 升序即「从顶层到底层」。
- 已验证做不通、**不再重复试**的死路：`lceda-pro --version`（`UNKNOWN_FLAG`）；`doc api --search stock`（0 命中）；
  DFM（非私有化构建 `NOT_PRIVATE`）；`getAutoJobStatus`（需 `startAutoRouting` 的 jobId，会改板）→ 布通率不做运行时断言。

### 能力验证实验（真实 CLI）

`PYTHONPATH=src python tools/exp_runtime_evidence.py` → `docs/runtime-evidence/breath-led.{json,md}`
（CLI `4.1.126`，模式 `HALF_OFFLINE`，`doctor` 报 `connected=true` / `versionMatch=true`）：

| 断言类型 | 未改动工程上的判定 |
|---|---|
| `sch_erc_clean` | PASS（0 error / 0 fatalError / 2 条 warn：`ATTRMATCHCODE` C4/C5/C6；`CHECKFLOATPIN` J1 的 B8/B7/A6/A7/B6/A8 与 U3 的 7、6 脚） |
| `sch_component_no_overlap` | **FAIL**（U3 × U1，`relation=partial`，交集 x[359.5,390.5] y[272.5,327.5]，重叠 31×55，方向 right，`checkedCount=20`、`uncheckedComponents=[]`） |
| `pcb_drc_gate` | PASS（门禁 true） |
| `pcb_drc_detailed_clean` | PASS（`state=passed` / `totalCount=0` / `failedItems=0`，8 个类别计数全 0） |
| `pcb_stackup` | PASS（铜层 2、叠层 9 层、总厚 62.994 mil） |
| `lcsc_reselection` | PASS（12/12 编号库命中，工程属性与库属性**零差异**） |

- **翻转验证**：把 C1（`C19702`）的值改成「10uF（改值未换料号）」后，`lcsc_reselection` 由 PASS 翻成 FAIL——判定不是恒真。
- **降级验证**：`ASSERTBOARD_RUNTIME=off` 时 6 类全部 `UNVERIFIABLE`，**无一伪装成 PASS**。
- DFM：`available=false, reason=NOT_PRIVATE`（如实记录，不承诺）。

### 案例 1 的采用（只加有意图依据的两条）

设计方在 2026-12-05 确认两条交付要求，写进 `cases/breath-led/intent.md`「补充三（设计方确认）」：

1. **原理图上器件不得重叠** → `B1-10`（`sch_component_no_overlap`）——实测 **FAIL**；
2. **换值 / 换封装后立创编号必须重新选型** → `B1-27`（`lcsc_reselection`）——实测 PASS（未改动板上零误报）。

**ERC / PCB DRC / 图元越界 / 叠层仍只是引擎能力，没有进案例 1 的断言集**：`intent.md` 原文没有这些要求，
按纪律（无意图依据不加断言）不加。是否补意图依据需设计方决定。

| | 断言数 | PASS | FAIL | UNVERIFIABLE | 退出码 |
|---|---|---|---|---|---|
| 修订前 | 51 | 37 | 8 | 6 | 1 |
| 修订后 | **53** | **38** | **9** | 6 | 1 |

### 注入实验与修复回归的连带变化（如实记录）

- **注入变体必须带上工程源文件与 `runtime/` 归档**：否则变体缺 `.eprj3`，清单哈希必然对不上，
  运行时断言会全部降级为 `UNVERIFIABLE`，注入实验根本测不到它们。
  注入器本身不改这些文件，因此复制它们不会掩盖任何缺陷：只改导出文件的变体仍与归档证据一致；
  改了 `.epcb2` / `.esch2` 的变体哈希会变，运行时断言**如实降级**。
- 注入实验仍 **13 / 13 检出、对照组零误报**；`B1-27` 在 D01（改值不换料号）与 D02（改封装不换料号）上
  各多出一条**预期命中**（已把 `B1-27` 写进这两个缺陷的 `expected`，不再算附带检出）。
- 修复回归：9 条提案 = 3 条 `mechanical` + 6 条 `needs_design`；已修复 3 条、仍违反 6 条（含 `B1-10`）；
  **新增违反 `B1-15c` + `B1-27`**；`unverified_after` 为空（补丁只改导出网表，清单哈希不变，归档证据仍有效）。
  **同步 BOM 后回归依然未通过**（新增违反 `B1-27`）——原「盲区」已被这条断言堵上。

**测试**：`tests/test_runtime.py` 56 项（含每条必须降级的边界 + 归档/新鲜度）；
`tests/test_injection.py` 新增「变体上运行时断言仍可判定」「D01 改值不换料号必须被 `B1-27` 命中」；
`tests/test_repair.py` 改为「FAIL→UNVERIFIABLE 绝不算已修复」「回归必须拦住未重新选型」。
**回归**：全量 **602 项全绿**；案例 3（35 = 32 / 0 / 3）与案例 4（53 = 49 / 0 / 4）基线未变。

### 刻意没做 / 仍缺的

- **「贴片库有货」无 API 可取证** → 只能 `UNVERIFIABLE`（官方四层板案例的验收清单里有这一项，见 4(a)）。
- **布通率不做运行时断言**（接口需会改板的 jobId）；已由 `B3-3` 几何重建独立复核。
- **DFM 在非私有化构建不可用**，不列入承诺。
- **工程改动后必须重新执行 `assertboard runtime <case>`** 重新采集，否则运行时断言降级为 `UNVERIFIABLE`。
- **官方四层板案例（4(a)）已做**（2026-12-06）：官方教程的参考工程在
  `github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai`（`board/rev3-4layer/prompt-badge-4layer.eprj3`），
  该仓库**没有 LICENSE**，因此按固定 commit 拉取、只把验收报告、派生事实与逐文件哈希写进本仓库，不搬运其工程文件。
  落地过程与实测见 D18 节。

---

## D18. 案例 5：官方教程四层板 `prompt-badge-4layer`（规划 4(a)，2026-12-06 已完成）

目的：把项目简述 4(a) 承诺的「官方教程提示符徽章 4 层板工程」真正落进仓库——
**外部工程、零人工介入、验收项对齐官方公开检查清单**，同时补上此前完全没覆盖的数据形态
（4 层叠层、内电层覆铜、256 颗 LED 点阵、生产数据导出）。

### 交付边界（先说清楚不做什么）

| 项 | 处置 | 原因 |
|---|---|---|
| 工程文件是否搬进仓库 | **不搬** | 上游仓库**无 LICENSE**；只归档验收报告、派生事实与逐文件 SHA-256 |
| 复现方式 | `tools/fetch_official_4layer.py --dest <目录>` | 按固定 commit `84560a02a06ae3804fc7fb548f816f890463e947` 拉取 `board/rev3-4layer`，并与归档的 `project_files` 逐文件核对 SHA-256，**不一致即退出 1** |
| 运行时取证在哪做 | **工程副本**上做（`copy` → `open` → 探针 → `session close --destroy` → `cleanup`） | `.eprj3` 与编辑器双向同步，不手改工程文件 |
| 案例目录里有什么 | `intent.md` / `assertions.json` / `runtime/evidence.json` | **没有**导出网表、BOM、坐标与 PCB 文件 → 案例是 `runtime_only` |
| `runtime_only` 会不会削弱判定 | 不会 | `engine.build_context()` 在 `project.runtime_only=true` 时不因缺网表报错，并把外部工程来源写进上下文；**非 `runtime_only` 的既有行为不变**（缺网表仍抛 `FileNotFoundError`，由测试锁住） |
| 归档证据要不要校验工程哈希 | 外部工程在 `archived` 模式且本地无 `.eprj3` 时**跳过**哈希核对，并在 `note` 写明复现方式 | 否则评审环境（无工程、无编辑器）根本跑不了这个案例 |

### 新增的 12 类生产数据断言（35 → 47）

`runtime_board_size`、`runtime_component_count`、`netlist_source_consistency`、`led_matrix_connectivity`、
`pcb_pour_net`、`manufacture_files_nonempty`、`bom_quantity_matches_components`、`key_part_present`、
`lcsc_coverage`、`nets_all_routed`、`pcb_drc_groups`、`runtime_lcsc_reselection`。

**纪律**：这 12 类**全部只读运行时证据**（模块内不出现 `ctx.netlist` / `ctx.topology(`，由源码扫描测试锁住），
因此对外部工程同样有效；证据缺失一律 `UNVERIFIABLE`，绝不当作通过。

### 实测基线：21 条断言 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE（退出码 1；2026-12-16 起 `PB-21` 改判 UNVERIFIABLE）

**采集过程**（真实 CLI `lceda-pro` 4.1.126）：`copy` → `open`（sessionId `bff1e609…`）→ `probe_env`
（编辑器 4.1.126，第 5 次屏障就绪，图页 1 / PCB 1）→ `probe_sch` → `probe_pcb` → `probe_production`
→ `probe_library`（18/18 命中）→ `session_close` → `cleanup`；工程清单哈希 `f3da60a2263ecb8d`，
采集于 2026-12-06T13:03:24，逐文件哈希 5 个。

| 断言 | 官方验收项 | 实测 | 状态 |
|---|---|---|---|
| `PB-1` `runtime_board_size` | 外形 96.5×49.5mm | 3800×1950 mil = **96.52×49.53 mm**（容差 ±0.05mm） | ✅ PASS |
| `PB-2` `pcb_stackup` | 4 层板 | 铜层数 4，铜层序列 `['TOP','SIGNAL','SIGNAL','BOTTOM']`，总厚 66.68 mil | ✅ PASS |
| `PB-3` `pcb_drc_detailed_clean` | DRC 为 0（**严格口径**） | `state=failed totalCount=1 failedItems=0`；8 分组仅 `Netlist Error=1`（`Import Changes`：PCB 与原理图网表不一致） | ❌ **FAIL** |
| `PB-4` `pcb_drc_groups` | DRC 为 0（**豁免 `Netlist Error`**） | 其余 7 组全 0；**报告注明「需评审方确认」** | ✅ PASS |
| `PB-5` `sch_erc_clean` | ERC 无错误 | 0 error / 0 fatalError + 2 warning（`ATTRMATCHCODE` U1、`CHECKFLOATPIN`） | ✅ PASS |
| `PB-6` `sch_component_no_overlap` | 器件不得重叠 | 检查器件 294 个，疑似重叠 **0 对** | ✅ PASS |
| `PB-7` `runtime_component_count` | 原理图 294 器件 | 器件 294 / 引脚 717 / 网络 74 | ✅ PASS |
| `PB-8` `runtime_component_count` | PCB 295 器件（294 + 只在 PCB 的 U6） | 器件 295 / 引脚 717 / 网络 74 | ✅ PASS |
| `PB-9` `netlist_source_consistency` | 网表同源 | 仅 PCB 1 个（`U6`，已豁免）；**引脚级差异 0 条** | ✅ PASS |
| `PB-10` `pcb_pour_net` | 叠层 L1/In1-GND、In2-5V、L4 | 覆铜 4 块：L1(id=1)=GND、In1(id=15)=GND、**In2(id=16)=5V**、L4(id=2)=GND | ✅ PASS |
| `PB-11` `led_matrix_connectivity` | 256 颗 LED 网表连通 | 256 颗（每颗 2 脚）；行号 8 种 / 列号 32 种；**(行,列) 组合 256 个、重复 0 组** | ✅ PASS |
| `PB-12` `nets_all_routed` | 网络全部布通 | 网络总计 74，**未布线 0** | ✅ PASS |
| `PB-13` `manufacture_files_nonempty` | Gerber/BOM/坐标/网表非空 | Gerber 513,020 B、PCB BOM 6,586 B、原理图 BOM 6,510 B、坐标 127,988 B、原理图网表 985,038 B、PCB 网表 741,590 B | ✅ PASS |
| `PB-14` `bom_quantity_matches_components` | PCB BOM 合计 = PCB 器件数 | 19 行（**分组**）、数量合计 **295** = PCB 网表 295 | ✅ PASS |
| `PB-15` `bom_quantity_matches_components` | 原理图 BOM 合计 = 原理图器件数 | 18 行（分组）、数量合计 **294** = 原理图网表 294 | ✅ PASS |
| `PB-16` `key_part_present` | 关键器件在位 | 核对 12 个关键器件，**命中 12 个**（U1 CH32V203C8T6 `C3001172` LQFP-48(7x7)、U2/U3 HT16K33A-28SOP `C5444737`、U4 ME6211 `C82942`、U5 LSM6DS3TR-C `C967633`、J1 TYPE-C `C2765186`、J2 `C32713270`、Y1 12MHz `C9002`、F1 `C135339`、SW1-3 `C720477`） | ✅ PASS |
| `PB-17` `lcsc_coverage`（原理图侧 + 库命中） | 每颗料有立创编号 | 器件 294、唯一编号 18、**缺编号 0**；系统库 `0819f05c…` **命中 18/18** | ✅ PASS |
| `PB-18` `lcsc_coverage`（PCB 侧**严格**） | 每颗料有立创编号 | `U6` 编号为空（库命中仍 18/18） | ❌ **FAIL** |
| `PB-19` `lcsc_coverage`（PCB 侧**豁免 `U6`**） | 每颗料有立创编号 | 器件 295、缺编号 0（已豁免 `U6`）；库命中 18/18 | ✅ PASS |
| `PB-20` `manual_confirm` | 贴片库有货 | `otherProperty` **无任何库存字段**；`doc api --search stock` 0 命中（另：归档离线供应快照后可用 `lcsc_supply_status` 机械判定，见 [device-snapshots.md](device-snapshots.md)） | ⚠️ **UNVERIFIABLE**（案例 5 归档口径；快照可用时改为可判定） |
| `PB-21` `runtime_lcsc_reselection` | 换值/换封装必须重新选型 | 范围 294 个器件、可核对 294 个（字段 `Value` / `Supplier Footprint` / `Manufacturer Part`），差异 0；但 `Value` 仅比中 27/294，其余 **267 个器件两侧均无 `Value`**，未能全部比对 | ⚠️ **UNVERIFIABLE**（2026-12-16 前判 PASS） |

**两条 FAIL 是真实口径差，不是引擎误报**——`U6` 是嘉立创二维码封装 `JLC-QRCODE-5x5`（0 焊盘、无立创编号），
它只存在于 PCB 侧，因此既让 DRC 报 `Import Changes / Netlist Error`，也让 PCB 侧编号覆盖不完整。
处理方式是**严格口径如实 FAIL + 豁免口径并存**，豁免写在断言参数里、报告注明需评审方确认，不掩盖严格结论。

### 踩到并修掉的一个真实误报（必须留痕）

`pcb_pour_net` 首次运行把 `In2` **错解析成底层铜层**（id=2），导致覆铜网络断言误报 FAIL。根因：

- `pcb_Layer.getAllLayers()` 返回的是**图层清单**：包含**未使用**的 `Inner3..InnerN`，且对内外层**一律**报 `type: "SIGNAL"`；
- 只有 `pcb_Layer.getStackup()` 带 `kind: copper` / `layerType`（`TOP` / `SIGNAL` / `BOTTOM`）/ `zIndex`。

修复：**以叠层为权威来源**解析 `L1` / `In{n}` / `L4` 别名，图层清单仅作补充；
解析不出、或图层只存在于清单而不在叠层里（未使用），一律 `UNVERIFIABLE`——**不误报 FAIL**。
该行为由 `tests/test_runtime_production.py` 的
`test_alias_resolves_via_stackup_not_palette` / `test_unused_palette_layer_is_unverifiable` 锁住。

### 取证与归档的工程细节

| 项 | 做法 | 边界 |
|---|---|---|
| 生产探针 | 逐项 `try/catch`；只对第一张就绪图页 / 第一块就绪板取数；失败只记 `errors.__probe__`，不影响已有证据 | 生产探针超时单独放宽（`PRODUCTION_TIMEOUT_MS = 600_000`） |
| 引脚级明细 | 只对 `production_detail_prefixes` 声明的前缀（本案例 `LED`）保留引脚明细；其余只留 BOM 级属性 + `pinCount` + `pinDetail:false` | 避免把整份网表落进归档；**未保留明细时 LED 断言判 `UNVERIFIABLE`，不猜** |
| 工程文件哈希 | `project_files_sha256()` 逐文件哈希；**`project_manifest_sha256` 算法保持不变** | 已归档哈希不失效（测试锁住） |
| TSV 解析 | 去引号 | 导出文件带引号时不会把引号算进字段 |

### 如实说明边界

- **官方「BOM 导出 295 行」CLI 复现不了**：`getBomFile` 只能导出 19 行**分组** BOM（数量合计 295），已在 `intent.md` 记录。
- **「贴片库有货」无 API 可取证** → `PB-20` 人工确认；是否接受这一处理需评审方确认。现已提供离线供应快照 + `lcsc_supply_status` 作为可判定路径（见 [device-snapshots.md](device-snapshots.md)），快照缺失时仍如实 UNVERIFIABLE。
- **严格口径的 2 条 FAIL 是否可豁免需评审方确认**；本工具不替评审方做决定，两条口径都给出。
- **文件层 `.epcb2` 解析器仍未在四层板上验证**：案例 5 是 `runtime_only`，不含工程文件。
- **未对案例 5 做缺陷注入对照实验**：外部工程只归档证据、不含可改写的导出文件，注入器无从下手；
  其检出能力由 12 类断言的对抗性测试（`tests/test_runtime_production.py` 56 项，含每类必须 FAIL 的反向用例）承担。

**测试**：`tests/test_runtime_production.py` 56 项（含「证据缺失必须 UNVERIFIABLE」「不得读仓库网表」「外部工程归档可无本地工程运行」）。
**回归**：全量 **658 项全绿**（602 → 658）；案例 1（53 = 38 / 9 / 6）、案例 3（35 = 32 / 0 / 3）、案例 4（53 = 49 / 0 / 4）基线未变。

### 多模型交叉验证（2026-12-06 追加）

案例 5 的 3 条非 PASS 项（`PB-3` FAIL、`PB-18` FAIL、`PB-20` UNVERIFIABLE）由 2 家厂商 / 4 个模型独立复核：
**12 次真实调用、0 失败、0 不完整、3 条 4/4 与引擎一致、0 分歧、0 升级人工复核**，
记录在 `docs/crosscheck-runs/prompt-badge-4layer.{json,md,record.json}`。
同一轮还把案例 1 的交叉验证补到 **v4**（15 条 / 60 次调用，首次覆盖 `B1-10`），并修掉矛盾检测器
在 `PB-18` 上暴露的**第二处误报**（`FAIL` 侧「一致」在违反类语境下被误标），详见 D4 节与
[`docs/crosscheck-runs/README.md`](crosscheck-runs/README.md) 第四节之三。

**这次复核没有改变案例 5 的任何判定**，也没有回答「两条严格口径 FAIL 是否可豁免」——
那仍需评审方确认（模型看不到 `.eprj3`，无法独立验证 DRC 结果本身）。
**边界**：18 条 PASS 项未纳入复核；案例 5 是外部工程、无法做缺陷注入对照实验，
因此 PASS 项的漏检在案例 5 上**没有任何实验手段覆盖**。

**回归（2026-12-06 交叉验证这一轮）**：检测器修复后全量 **662 项全绿**（658 → 662）；
案例 1（53 = 38 / 9 / 6）、案例 3（35 = 32 / 0 / 3）、案例 4（53 = 49 / 0 / 4）、案例 5（21 = 18 / 2 / 1）基线均未变。

---

## E. 明确不承诺的能力

| 项 | 原因 |
|---|---|
| DFM 检查 | 个人版 `PCB_Dfm.checkDfm()` / `getDfmAvailability()` / `getDfmRules()` 均返回 `SYS_ApiError: DFM 仅在私有化构建可用`。仅可作为私有化环境的可选增强。 |
| 电路功能仿真 | CLI 不提供 SPICE 仿真能力 |
| 自动修复写回工程 | 修复提案只读；写回必须由人在 EDA 里确认后完成，不做无人值守改板（见 D13） |
| 低于 4.1.118 客户端的支持 | 缺少 `waitForAllDocsConsistent`，读回数据可能为旧值，判定不可信 |
| 模型复核替代取证 | 模型看不到工程文件，只判断判定与证据是否一致；一致不等于正确 |
| MCP 触发模型调用 | `crosscheck` / `generate` 故意不暴露给宿主 Agent，避免未经人确认的花费 |

---

## F. 验收执行原则

1. **只依据工程真实数据**：网表、器件属性、封装几何、焊盘坐标、DRC、生产文件。不采信生成过程的自述。
2. **读数前必须过等待屏障**：`waitForPersistReady` + `waitForAllDocsConsistent` 成对使用，不使用固定 sleep。
3. **每步落盘留证**：所有取证结果以 JSON 落盘，可回溯复核。
4. **会话即用即销**：`session close --destroy`。
5. **不可判定项必须显式标注**：不允许把「无法验证」伪装成「通过」。
