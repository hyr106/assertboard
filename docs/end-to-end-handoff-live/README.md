# 现场链路归档：真实 lceda-pro 的 handoff → gate → 下一版 diff

本目录记录一次**真实调用本机 `lceda-pro` CLI** 的无人值守验收闭环，不使用 mock/stub 取证：

```text
watch 收件箱（rev-1 / rev-2）
  → handoff 逐版采集真实运行时证据（fresh，CLI 4.1.128）
  → rev-1 gate.json（无基线）
  → rev-2 gate.json（自动以 rev-1 为基线，增量门禁）
  → 独立 gate CLI（--since 增量 / 无 --since 全量）
  → diff.json / diff.md / SARIF / JUnit 归档
```

## 环境

- 时间：2026-12-17（UTC+8）
- `assertboard doctor`（未跳过 EDA）：`嘉立创 CLI 已检测到 | doctor=OK | lceda-pro`；运行时步骤中 bridge 版本 `4.1.128.eafc08c8`
- 工程：`cases/upstream-rc-filter/project`（双层 RC 低通，25 × 20 mm）
- 断言集：`cases/upstream-rc-filter/assertions.json`（8 条，SHA-256 `3dca934c…79f4d`）

## 两个版本

| 版本 | 来源 | 工程快照 SHA-256 | 结果摘要 |
|---|---|---|---|
| `rev-1` | `cases/upstream-rc-filter/project` 原样副本 | `8f271ff323cfbc50f367aaa2a18c81b1ebd4264eaf4e772b646d72b9567c4dbf` | 8 = 5 PASS / 3 FAIL（RC-2、RC-3、RC-8）/ 0 UNV |
| `rev-2` | 在副本上经 **lceda-pro Source API 实际写回** R1=`10k`、C1=`100nF`，回读确认并保存 | `d80ca6fd1a1054eeb01c2ea2af849ef74e1ce44bd76ca767b440a3c5987db3c4` | 8 = 7 PASS / 1 FAIL（RC-8）/ 0 UNV |

`rev-2` 的写回证据见 `live-source-api-patch.json` 与 `live-source-api-steps/`：
`eda.sch_PrimitiveComponent.modify` 修改 `R1.Value` / `C1.Value`，`get` 回读 `verified: ["RC-2","RC-3"]`，且 `format_validation.status = passed`（lceda-pro format validate）。
说明：该次 `repair --apply-confirmed --live-source-api` 命令自身的回归步骤没有在写回后刷新运行时证据，所以它自己的 `regression` 字段把运行时断言记为 UNVERIFIABLE 并返回 `regression_failed`；本归档不采用它的回归结论，而是把修复后的工程副本作为 `rev-2` 重新走真实 `handoff` 采集 fresh 证据，最终结果以 `rev-2/report.json` 为准。

更新（v0.7.1）：上述限制已修复并完成现场复验（`status=passed / exit 0`，副本回归 5 PASS/3 FAIL → 7 PASS/1 FAIL，仅剩存量 `RC-8`），证据见 [`../end-to-end-handoff-live-recheck/`](../end-to-end-handoff-live-recheck/)；本目录历史记录保持原样。
另修复了 `make_variant` 未复制案例内 `project/` 子目录的问题（否则 live Source API 在副本上找不到 `.eprj3`）。

## 命令

```powershell
# 收件箱：final/inbox/rev-1 与 final/inbox/rev-2 均有 .ready 标记
python -m assertboard watch tmp/live-handoff/final/inbox \
  --assertions cases/upstream-rc-filter/assertions.json \
  --out tmp/live-handoff/final/jobs --idle-timeout 0

# 独立门禁：增量（new-fail）通过；全量（any-fail）被存量 RC-8 阻断
python -m assertboard gate .../rev-2/report.json --since .../rev-1/report.json \
  --json gate-incremental.json --sarif gate-incremental.sarif --junit gate-incremental.junit.xml
python -m assertboard gate .../rev-2/report.json --json gate-full.json
```

## 关键结果

- `rev-1/gate.json`：`status=rejected`，`exit_code=1`，`incremental = {available: false, reason: "未找到同断言集的上一版报告"}`
- `rev-2/gate.json`：`status=rejected`（全量严格门禁因 RC-8 拒绝），但 **`incremental.passed=true`**：
  - `baseline_report = "../rev-1/report.json"`（自动发现，未显式传 `--since`）
  - `policy=new-fail`，`fixed_ids=["RC-2","RC-3"]`，`persisting=1`（RC-8），`new_fail_ids=[]`
  - 输出目录同时生成 `diff.json`、`diff.md`
- `gate-incremental.json`：增量门禁 `PASS`（exit 0）；`gate-full.json`：全量门禁 `BLOCK`（exit 1，RC-8 仍为存量 FAIL）
- 结果与离线 `docs/end-to-end-upstream/`（before 5/3/0 → after 7/1/0）一致，但本次证据来自本机真实 lceda-pro 运行时采集。

## 文件说明

| 路径 | 内容 |
|---|---|
| `watch-output.jsonl` | `watch` 逐版输出的两行门禁 JSON（含 `revision`、`output_dir`） |
| `rev-1/`、`rev-2/` | 每版 `report.json` / `report.md` / `gate.json` / `format-validation.json` / `snapshot-files.json`；`rev-2` 另有 `report.html`、`diff.json`、`diff.md` |
| `rev-*/runtime-evidence.json`、`rev-*/runtime-steps/` | 每版 fresh 运行时证据与原始 CLI 步骤 JSON（doctor / open / probe_env / probe_sch / probe_pcb / probe_production / session_close） |
| `gate-incremental.*`、`gate-full.json` | 独立 `gate` 命令的增量与全量输出（JSON / SARIF / JUnit） |
| `live-source-api-patch.json`、`live-source-api-steps/` | rev-2 的官方 Source API 写回审计（脚本调用、回读校验、格式校验、会话关闭） |