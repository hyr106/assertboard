# live Source API 修复回归复验（v0.7.1，2026-12-17）

针对 [`../end-to-end-handoff-live/`](../end-to-end-handoff-live/) 中如实记录的旧限制——`repair --apply-confirmed --live-source-api` 写回副本后没有像离线修复那样刷新运行时证据，导致上游案例的运行时断言降级为 `UNVERIFIABLE` 并误报 `regression_failed`——本目录归档修复后的真实复验结果。

## 修复内容

1. `repair_source.apply_confirmed_via_source_api` 的 live 分支在 Source API 写回与 `lceda-pro format validate` 通过后、副本回归之前，调用 `_refresh_runtime_evidence` 在副本上重新采集运行时证据，并把结果记入返回 JSON 的 `runtime_refresh`。
2. 同步修正 `repair._refresh_runtime_evidence` 的目录解析：案例目录把 `.eprj3` 放在 `<case>/project/` 下，`rt.collect` 需要的是工程目录本身。首次复验仍失败（`工程目录下没有 .eprj3 文件`）正是暴露了这一层问题；修正后重新复验通过。该修正同时让离线修复回归的 `--refresh-runtime` 受益。

## 复验命令

```powershell
$env:PYTHONPATH='src'
python -m assertboard repair cases/upstream-rc-filter `
  --apply-confirmed --confirm-proposal RC-2 --confirm-proposal RC-3 `
  --confirmed-by "user-directed-v0.7.1-recheck" `
  --live-source-api --work "D:\Workbudyy1\2026-12-04-22-13-55\assertboard\tmp\live-repair-v071b" `
  --keep --json "tmp/live-repair-v071b-result.json"
```

## 结果

| 项 | 结果 |
|---|---|
| 执行模式 | `live_source_api` |
| 状态 / 退出码 | `passed` / `0` |
| 副本回归前 | 8 条：5 PASS / 3 FAIL / 0 UNVERIFIABLE |
| 副本回归后 | 8 条：7 PASS / 1 FAIL / 0 UNVERIFIABLE（仅剩存量 `RC-8`） |
| 已修复 | `RC-2`、`RC-3` |
| 新增违反 / 新增求值错误 | 无 / 无 |
| 运行时证据刷新 | 成功；`cli_version=4.1.128`，`project_sha256=90577e6f68f92b35`，`collected_at=2026-12-17T11:51:54` |
| 主工程是否被修改 | 否（`source_immutable=true`） |

## 归档文件

- `repair-result.json`：`repair` 返回的完整 JSON（含 `steps_dir`、`format_validation`、`runtime_refresh`、`regression`）。
- `cli-output.txt`：命令行原始输出。
- `confirmation-audit.json`、`source-api-patch.js`、`steps/01..04-*.json`：人工确认记录、生成的 Source API 补丁脚本与四步原始 JSON 留证。
- `refreshed-runtime-evidence.json`：刷新后的副本运行时证据（指纹对应修复后的副本工程）。

> `repair-result.json` 中的 `script_path` / `confirmation_audit_path` / `steps_dir` 为采集时本机工作目录的绝对路径，对应文件已全部复制归档到本目录。

历史现场记录 [`../end-to-end-handoff-live/`](../end-to-end-handoff-live/) 保持原样，未覆盖。