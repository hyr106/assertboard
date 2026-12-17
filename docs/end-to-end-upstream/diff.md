# AssertBoard 版本增量验收报告

- 旧版本：`upstream-rc-filter` · 2026-12-17T10:19:06 · 不可投板
- 新版本：`upstream-rc-filter+REPAIR` · 2026-12-17T10:19:31 · 不可投板
- 门禁策略：`new-fail`（仅新增 FAIL/ERROR 阻断）→ **通过**

## 增量汇总

| 已修复 | 新引入 FAIL | 仍存在 | 新变为 UNVERIFIABLE | UNV 已可判定 | 未变 | 新增断言 | 移除断言 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 0 | 1 | 0 | 0 | 5 | 0 | 0 |

## 基线已存在、仍未修复（1）

| ID | 类型 | 严重度 | 旧判定 | 新判定 | 描述 |
|---|---|---|---|---|---|
| RC-8 | `pcb_drc_detailed_clean` | major | FAIL | FAIL | PCB 客户端详细 DRC 无违反项 |

## 已修复（2）

| ID | 类型 | 严重度 | 旧判定 | 新判定 | 描述 |
|---|---|---|---|---|---|
| RC-2 | `component_value` | major | FAIL | PASS | R1 为 10 kΩ |
| RC-3 | `component_value` | major | FAIL | PASS | C1 为 100 nF |
