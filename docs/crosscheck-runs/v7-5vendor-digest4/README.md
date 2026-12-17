# 15 条历史争议项复跑（v7：digest4 + 意图摘录 + 矛盾复核，盲审提示词 /2）

> 范围：`cases/dfm-prod-min` 的 15 条历史盲审争议项 `C1-1,C2-4,C2-5,C2-8,C3-1,DFM-01,DFM-04,DFM-07,DFM-08,DFM-10,DFM-12,DFM-13,DFM-15,DFM-16,DFM-18`。
> 盲审摘要：18,078 字符 / 314 行，sha256 前缀 `993997264787542f`，新增 4.12（同层异网走线/圆弧-焊盘最小净距，旋转焊盘矩形精确求距）与 4.13（走线交叉与最小线间距）。
> 提示词版本：`crosscheck-blind-prompt/2`；payload 附带从 `intent.md` 抽取的 `intent_excerpt`（过滤判定词）。
> 参数：`--blind --workers 5 --timeout 300 --max-tokens 8192 --retries 2 --retry-delay 3 --conflict-recheck`（默认开启）。

## 主轮：5 家复核员（`dfm-prod-min-disputed-15.*`）

| 指标 | 数值 |
|---|---|
| 真实模型调用 | 91（成功 67，deepseek 402 重试 8×3=24） |
| 复核条数 | 15 |
| 一致 | 6（`C1-1`、`C2-4`、`C2-5`、`C2-8`、`DFM-01`、`DFM-04`，均 5/5 PASS） |
| 分歧 | 1（`C3-1`：4 家 `UNVERIFIABLE`、minimax `PASS`，引擎 `UNVERIFIABLE`） |
| 疑似自相矛盾 / 矛盾复核触发 | 0 / 0 |
| 不完整 | 8（`DFM-07`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-13`、`DFM-15`、`DFM-16`、`DFM-18`：均为 deepseek 运行到第 8 条起返回 HTTP 402 账户余额不足，其余 4 家全部成功） |
| 引擎判定翻转 | 0 |

**如实说明**：主轮 deepseek 前 7 条成功、后 8 条因 API 账户余额不足（HTTP 402）重试 3 次仍失败。未修改/伪造任何记录；该 8 条另以 4 家可用厂商补跑（下节）。

## 补充轮：4 家可用厂商补跑 8 条（`dfm-prod-min-8items-4vendor-supplement.*`）

复核员：`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`；同摘要/同提示词/同重试参数。

| 指标 | 数值 |
|---|---|
| 真实模型调用 | 33（32 个复核位全部成功；`DFM-07`/gemini 首次非法响应自动重试 1 次后成功） |
| 复核条数 | 8 |
| 一致 | 7（`DFM-07`、`DFM-08`、`DFM-10`、`DFM-13`、`DFM-15`、`DFM-16`、`DFM-18`，均 4/4 PASS） |
| 分歧 | 1（`DFM-12`：3 家 PASS、gemini `UNVERIFIABLE`，引擎 PASS） |
| 疑似自相矛盾 / 矛盾复核触发 | 0 / 0 |
| 不完整 / 失败 | 0 / 0 |
| 引擎判定翻转 | 0 |

## 合并口径（15 条）

- **13 条一致**：6 条 5/5 PASS（主轮）+ 7 条 4/4 PASS（补充轮，deepseek 因余额不可用）。
- **2 条分歧升级人工**：
  - `C3-1`（GND 铺铜是否连通 7 焊盘）：引擎 `UNVERIFIABLE`；4 家 `UNVERIFIABLE`、minimax `PASS`；
  - `DFM-12`（过孔铜环到异网焊盘净距 ≥0.10 mm）：引擎 `PASS`；主轮 4 家可用复核员均 PASS，补充轮 gemini 改判 `UNVERIFIABLE`（同摘要同提示词下的非确定性），按分歧升级人工。
- 与 v0.7.2 基线对比（当时 11 一致 / 4 分歧：`C1-1`、`DFM-07`、`DFM-13`、`DFM-16` 为争议项）：`C1-1` 本轮 5/5 PASS 一致；`DFM-07`、`DFM-13`、`DFM-16` 本轮均 4/4 PASS 一致（deepseek 不可用未计入）；`DFM-12` 新增为非确定性争议，`C3-1` 维持争议。
- 矛盾复核未触发（没有单家「结论与理由自相矛盾」的样本），`conflict_recheck.mode=live` 已记录；后续由单测 `TestIntentExcerptAndConflictRecheck` 锁定行为。
- 原始记录：`dfm-prod-min-disputed-15.{json,md,record.json}`、`dfm-prod-min-8items-4vendor-supplement.{json,md,record.json}`。历史归档目录 `v6-*` 未改动。