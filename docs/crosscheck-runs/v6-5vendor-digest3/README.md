# 摘要语义补注 + 复核自动重试后复跑 15 条盲审分歧项（v0.7.2 开发中，2026-12-17）

在 [`../v6-5vendor-digest2/`](../v6-5vendor-digest2/) 的基础上，本轮做两项改动后用同一组 5 家厂商、同一盲审提示词复跑 `dfm-prod-min` 的 15 条分歧项：

1. 盲审工程摘要补语义注记：铜层 ID 约定（1=顶层、2=底层、12=多层通孔）、焊盘外接矩形与钻孔 0 口径、走线中心线长度/线宽可用于边缘净距核算、丝印中心线口径、PCB 解析统计中「坏头/坏体」与「空体墓碑」的区分。
2. 交叉验证新增 `--retries` / `--retry-delay`：单个复核员调用失败或返回非法响应时自动重试并累计真实调用次数、耗时与 usage。

- 盲审摘要指纹：`5d5bb709bf5d9df3`（`dfm-prod-min`，16925 字符 / 287 行；digest2 为 `8d6f487aad858086`，16705 字符）。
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
  --blind --workers 5 --timeout 300 --max-tokens 8192 --retries 2 --retry-delay 3 `
  --json docs/crosscheck-runs/v6-5vendor-digest3/dfm-prod-min-disputed-15.json `
  --md docs/crosscheck-runs/v6-5vendor-digest3/dfm-prod-min-disputed-15.md `
  --record docs/crosscheck-runs/v6-5vendor-digest3/dfm-prod-min-disputed-15.record.json
```

## 结果

单轮完成，**75 次真实调用（15 条 × 5 家）全部一次成功**（`attempts=1`，重试策略已启用但本轮未触发）：`reviewed=15`，**11 一致 / 4 分歧 / 0 不完整 / 0 失败 / 0 疑矛盾（2 条含矛盾复核条目）**；4 条分歧全部升级人工，引擎判定零翻转。

| 指标 | digest2 合并重试后 | digest3 单轮 |
|---|---:|---:|
| 复核条数 | 15 | 15 |
| 一致（5/5） | 10 | **11** |
| 分歧升级人工 | 5 | **4** |
| 不完整 | 0 | 0 |
| 全部失败 | 0 | 0 |
| 真实调用次数 | 85（含重试 10） | **75** |

- 11 条一致：`C2-4`、`C2-5`、`C2-8`、`DFM-01`、`DFM-04`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-15`、`DFM-18` 均 5/5 判 `PASS`（与引擎一致）；`C3-1` 5/5 判 `UNVERIFIABLE`（与引擎一致，摘要仍不含覆铜裁剪后的实际铜皮几何）。
- 4 条分歧、全部升级人工（引擎判定零翻转）：
  - `C1-1`（引擎 PASS）：4 PASS + minimax UNVERIFIABLE。理由认可 18 个引脚网络与断言 `connections` 参数一致，但认为摘要未包含 `intent.md` 原文，无法确认「与意图一致」——反映断言描述中的意图措辞与盲审可见证据边界存在张力。
  - `DFM-07`（引擎 PASS）：4 PASS + deepseek FAIL；deepseek 理由自算长度差约 4.16 mm（≤5.0 mm）却判 FAIL，理由与结论矛盾，已标记 `suspect_flagged`。
  - `DFM-13`（引擎 PASS）：4 PASS + gemini FAIL；gemini 理由自算 J1 孔壁间距 1.45 mm（>0.90 mm）满足，却判 FAIL，理由与结论矛盾，已标记 `suspect_flagged`。
  - `DFM-16`（引擎 PASS）：3 PASS + deepseek UNVERIFIABLE + minimax FAIL（minimax 声称顶层 SDA 与 VCC 走线在 (18.450,14.424) 相交，需人工核对；其余 3 家按 4.7/4.8 几何核算判 PASS）。

## 与 digest2 对比

- digest2 合并重试后的 5 条分歧中，本轮 **3 条转为一致**：
  - `C2-8`：4 PASS + zeoapi FAIL → **5/5 PASS**（解析统计口径注记明确空体墓碑不计入解析失败）。
  - `C3-1`：4 UNV + gemini PASS → **5/5 UNVERIFIABLE**（与引擎一致）。
  - `DFM-01`：3 PASS + 2 UNV → **5/5 PASS**（丝印中心线口径注记消除了线宽缺失的保守拒判）。
- 同时 **2 条从一致变为分歧**：`C1-1`（minimax 改判 UNV，理由指向 `intent.md` 未入摘要）与 `DFM-13`（gemini 改判 FAIL 且理由自相矛盾，已标记 suspect）；两次结果均如实保留，不做模型结论驱动的改判。
- `DFM-07`、`DFM-16` 仍分歧。
- 首轮 75 次调用无超时、无空响应，说明摘要补注与 `--timeout 300` 预算下不再需要额外重试轮次；重试机制由单测覆盖，并在 CLI 参数与记录中可追溯。

## 归档文件

- `dfm-prod-min-disputed-15.{json,md,record.json}`：15 条完整结果与每次调用记录（含 `attempts` / `retry_policy` / 真实调用次数 75）。
- 完整分析见 [`../README.md`](../README.md)「零、最新进展」。