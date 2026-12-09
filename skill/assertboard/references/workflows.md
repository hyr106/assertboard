# AssertBoard 四大端到端标准作业流程（Playbooks）

本手册面向宿主 Agent（Antigravity / Claude Code / Cursor / Codex / CLI 编排器），给出四个典型场景的确定性执行链路与门禁退出码约定。

---

## 流程 A：上游画板 Agent 无人值守交接（MCP 8 工具闭环 / `handoff`）

**适用场景**：上游画板 Agent 已保存 `.eprj3` 工程，需要投板前独立放行门禁，且**不调用外部付费模型、不写回源工程**。

### CLI 形态
```bash
export PYTHONPATH=src
# 1. 一键环境自检（确认 Python / 120 类断言 / 本地 lceda-pro 就绪）
python -m assertboard doctor

# 2. 无人值守交接（自动在副本打开 .eprj3、取证、判定、输出 gate.json + report.html + repair-proposals.json）
python -m assertboard handoff path/to/board.eprj3 \
    --assertions path/to/approved-assertions.json \
    --out path/to/job-run-001
```

### MCP 形态（8 个严格只读工具）
1. `inspect_board_summary(case_dir)` — 审视器件、网络、层叠、过孔明细与板框事实摘要。
2. `audit_assertions(case_dir, assertions_file)` — 零成本 5 层静态体检（Schema + 意图绑定 + B1–B10 覆盖盲区）。
3. `run_handoff(project, assertions_file, output_dir)` — 在副本上执行端到端取证与门禁判定。
4. 若 `gate.json` 为 `rejected`：调用 `propose_repairs(case_dir)` 向人工呈报三级修复提案（`mechanical` / `needs_decision` / `needs_design`）及连带影响。

### 门禁决策表
| `gate.json` 状态 | 退出码 | 下游动作 |
|---|---:|---|
| `passed` | `0` | 允许进入投板 / 下游打包 |
| `rejected` | `1` | 阻断放行，按位号/引脚/网络/坐标回传违反项 |
| `blocked` | `2` | 阻断放行，检查 `lceda-pro` 运行态或证据缺失原因 |
| `needs_review` | `3` | 暂停放行，将 `UNVERIFIABLE` 项交人工逐条签字确认 |

---

## 流程 B：自然语言意图 → 自动生成断言 → 零 ERROR 闭环 → 多厂商盲审

**适用场景**：从一份 `intent.md` 出发，自动生成高检出率断言集，并防范单模型盲区（如「把未短接当拓扑正确」「同型号多实例漏检」「瞎编 kind 名」）。

```bash
export PYTHONPATH=src
export ASSERTBOARD_LLM_STREAM=1

# 1. 带工程证据 + 意图路由 + B1–B10 盲区自审 + 零定义 ERROR 闭环生成断言
python -m assertboard generate cases/eight-layer-hs \
    --intent-file cases/eight-layer-hs/intent.md \
    --provider minimax --model minimax-m4 \
    --with-engineering-evidence \
    --out cases/eight-layer-hs/assertions.generated.json \
    --record docs/model-runs/eight-layer-hs/minimax-m4.record.json \
    --verify

# 2. 多厂商并行真盲审（至少 2 家不同厂商模型，默认 --workers 并发）
python -m assertboard crosscheck cases/eight-layer-hs \
    --assertions cases/eight-layer-hs/assertions.generated.json \
    --reviewer minimax/minimax-m4 \
    --reviewer moonshot/kimi-k3 \
    --reviewer gemini/gemini-4-neon \
    --blind --workers 4 \
    --json out.crosscheck.json --md out.crosscheck.md --record out.crosscheck.record.json
```

**核心保障机制**：
- **意图驱动 kind 路由**：自动根据意图关键词与工程摘要（如 8 层板、`4.5 过孔明细`、`Type-C`、`I2C`）提示精确的 `kind` 名与参数键，杜绝编造未注册断言名。
- **B1–B10 静态盲区自审**：自动拦截孤立 `topology_isolated`、多实例不对称、信号电容无串联电阻、缺供电来源/跨文件封装、缺 Type-C CC1/CC2、多层板漏用 `via_ids` 查残桩/回流地孔、漏查单脚悬空网与线宽约束。
- **零定义 ERROR 闭环（无判定泄露）**：生成与补漏阶段自动在真实工程上做静默 dry-run，**仅回传参数/定义级 `ERROR`**（严格屏蔽 `PASS`/`FAIL`/`UNVERIFIABLE`），确保生成结果零定义错误且不迎合板子现状。
- **盲审防翻转**：`crosscheck --blind` 隐藏引擎判定让多模型独立背靠背复核，分歧自动升级 `escalated`，且模型绝不翻转确定性引擎结论。

---

## 流程 C：六层 / 八层高速板 SI/PI + DFM 专项验收

**适用场景**：高速差分对（PCIe / USB3 / MIPI / DDR / SerDes）、盲埋孔、背钻残桩、参考平面跨分割与 DFM 良率检查。

```bash
export PYTHONPATH=src

# 1. 源码格式预检（不启动 EDA，直接校验 .eprj3/.esch2/.epcb2 完整性）
python -m assertboard format-check cases/eight-layer-hs/project --json format.json

# 2. 运行高速/多层与 DFM 全量断言并输出交互式 HTML 可视化报告
python -m assertboard run cases/eight-layer-hs \
    --json report.json --md report.md --html report.html

# 3. 缺陷注入回归验证检出率与零误报率
python -m assertboard inject cases/eight-layer-hs --json inject.json --md inject.md
```

**高速板必查重点（参考 `4.5 过孔明细` 与 `assertion-catalog-120.md` 第三、四域）**：
1. 叠层与参考邻接：`pcb_layer_count`、`pcb_stackup`、`pcb_stackup_thickness`、`pcb_signal_layer_reference_adjacent`。
2. 差分与等长：`pcb_diff_pair_length_match`、`pcb_diff_pair_coupling_and_split`、`pcb_diff_pair_via_symmetry`、`pcb_bus_length_match`、`pcb_stub_trace_max_length`。
3. 过孔残桩与回流：`pcb_via_stub_max`（配合 `via_ids`）、`pcb_return_via_proximity`（配合 `via_ids`）、`pcb_via_span`、`pcb_power_via_array`。
4. DFM 与安规：`pcb_parallel_crosstalk_3w`、`pcb_via_annular_ring`、`pcb_solder_mask_bridge_check`、`pcb_acid_trap_acute_angle`、`pcb_creepage_hv_clearance`。

---

## 流程 D：分级修复提案 → 人工确认 → 副本 Source API 回归验证

**适用场景**：验收报 `FAIL` 后，需要给出可执行修复路径并验证补丁是否引入回归缺陷。

```bash
export PYTHONPATH=src

# 1. 只读生成分级修复提案 + 副本回归评估（或调用 Skill 零依赖一键预览脚本）
python -m assertboard repair cases/breath-led \
    --regress --json repair.json --md repair.md
python skill/assertboard/scripts/repair_preview.py cases/breath-led --md repair.md

# 2. 仅当人工明确审阅并指定提案 ID 与确认人时，在工程副本生成并验证官方 Source API 补丁
python -m assertboard repair cases/breath-led \
    --apply-confirmed --confirm-proposal B1-3 --confirmed-by "engineer-name" \
    --json repair-applied.json
```

**硬性安全约束**：
- 只允许对 `mechanical` 级提案生成机械补丁；`needs_decision` 与 `needs_design` 一律拒绝自动生成。
- 源工程 SHA-256 哈希严格不变；补丁仅在副本上运行回归和格式校验。
- 副本回归只要出现任意新增违反项即以退出码 `3` 阻断；所有连带影响（BOM / PCB 封装 / 立创编号重选）必须显式列出交人工确认。
