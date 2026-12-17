# 增强工程摘要后复跑 15 条盲审分歧项（v0.7.1，2026-12-17）

针对 [`../v6-5vendor/`](../v6-5vendor/) 中 `dfm-prod-min` 的 15 条分歧项，本轮先增强盲审工程摘要（补齐 PCB 原始几何、焊盘/孔径、走线长度、过孔接触层、丝印图元、铜图元网络、Gerber 条目字节数与 PCB 解析统计），再用同一组 5 家厂商、同一盲审提示词复跑。

- 盲审摘要指纹：`8d6f487aad858086`（`dfm-prod-min`，16705 字符；旧摘要指纹 `c46cf0e25daa6037`）。
- 提示词：`crosscheck-blind-prompt/1`（指纹 `9fe9a68021d5`）。
- 复核员：`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`。
- 15 条 ID：`C1-1`、`C2-4`、`C2-5`、`C2-8`、`C3-1`、`DFM-01`、`DFM-04`、`DFM-07`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-13`、`DFM-15`、`DFM-16`、`DFM-18`。

## 命令

```powershell
$env:PYTHONPATH='src'
python -m assertboard crosscheck cases/dfm-prod-min `
  --ids C1-1,C2-4,C2-5,C2-8,C3-1,DFM-01,DFM-04,DFM-07,DFM-08,DFM-10,DFM-12,DFM-13,DFM-15,DFM-16,DFM-18 `
  --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra `
  --reviewer minimax/minimax-m4 --reviewer moonshot/kimi-k3 --reviewer gemini/gemini-4-neon `
  --blind --workers 5 --timeout 240 --max-tokens 8192 `
  --json docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-disputed-15.json `
  --md docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-disputed-15.md `
  --record docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-disputed-15.record.json

# 首轮有 1 条不完整（zeoapi 超时 ×2、moonshot 空响应 ×1），对受影响 2 条用 420s 超时重试
python -m assertboard crosscheck cases/dfm-prod-min --ids C1-1,C2-4 `
  --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra `
  --reviewer minimax/minimax-m4 --reviewer moonshot/kimi-k3 --reviewer gemini/gemini-4-neon `
  --blind --workers 5 --timeout 420 --max-tokens 8192 `
  --json docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-retry-2.json `
  --md docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-retry-2.md `
  --record docs/crosscheck-runs/v6-5vendor-digest2/dfm-prod-min-retry-2.record.json
```

## 结果

首轮 `dfm-prod-min-disputed-15.*`：75 次真实调用，`reviewed=15`，8 一致 / 6 分歧 / 1 不完整 / 0 失败 / 0 疑矛盾（1 条含矛盾复核条目）；7 条升级人工。

重试 `dfm-prod-min-retry-2.*`：10 次真实调用，`reviewed=2`，2 一致 / 0 分歧 / 0 不完整 / 0 失败；`C1-1` 与 `C2-4` 均为 **5/5 PASS**。重试仅更新这 2 条，其余 13 条沿用首轮结果。

**合并后的 15 条口径（含重试）**：

| 指标 | 首轮 | 合并重试后 |
|---|---:|---:|
| 复核条数 | 15 | 15 |
| 5/5 一致 | 8 | **10** |
| 分歧升级人工 | 7 | **5** |
| 不完整 | 1 | **0** |
| 全部失败 | 0 | 0 |
| 真实调用次数 | 75 | 85（含重试 10） |

- 10 条一致：`C1-1`、`C2-4`、`C2-5`、`DFM-04`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-13`、`DFM-15`、`DFM-18`，全部 5/5 判 `PASS`（与引擎一致）。
- 5 条仍分歧、全部升级人工（**引擎判定零翻转**）：
  - `C2-8`（引擎 PASS）：4 PASS + zeoapi FAIL（把空体 `NET 1`/`RULE_SELECTOR 1` 计为坏记录）。
  - `C3-1`（引擎 UNVERIFIABLE）：4 UNV + gemini PASS（摘要仍明确不含覆铜裁剪后的实际铜皮几何）。
  - `DFM-01`（引擎 PASS）：3 PASS + zeoapi/minimax UNV（摘要未给出丝印线宽，按中心线退让判定）。
  - `DFM-07`（引擎 PASS）：4 PASS + deepseek FAIL（理由与结论矛盾，已标记 `suspect_flagged` 并升级人工）。
  - `DFM-16`（引擎 PASS）：4 PASS + deepseek UNV（要求摘要直接给出间距实测值而非由几何核算）。
- 首轮 `C1-1`（zeoapi 240s 超时 + minimax UNV）与 `C2-4`（zeoapi 240s 超时 + moonshot 空响应）在 420s 重试中均 5/5 一致 PASS；如实保留首轮的 3 次调用异常记录，不删除也不覆盖。

## 与上一轮（旧摘要）对比

- 旧摘要（`v6-5vendor/`）：15 条全部分歧，其中 11 条 5/5 `UNVERIFIABLE`，4 条混合分歧。
- 增强摘要后：10 条转为 5/5 一致 PASS（含原先 11 条 5/5 UNV 中的 8 条：`C2-5`、`DFM-04`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-13`、`DFM-15`、`DFM-18`），加上重试解决的 `C1-1`、`C2-4`；剩余 5 条分歧均如实归档并保留人工升级。
- 结论：摘要粒度和超时预算不足曾导致大量保守拒判；补齐几何/生产事实后多数断言可被独立复核，但剩余 5 条仍指向摘要口径边界（丝印线宽、空体记录定义、覆铜实际铜皮、直接间距测量值），本轮不做模型结论驱动改判。

## 归档文件

- `dfm-prod-min-disputed-15.{json,md,record.json}`：首轮 15 条完整结果与每次调用记录。
- `dfm-prod-min-retry-2.{json,md,record.json}`：对 `C1-1`、`C2-4` 的 420s 重试结果。
- 完整分析见 [`../README.md`](../README.md)「零、最新进展」。