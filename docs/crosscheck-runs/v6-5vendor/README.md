# v0.6 新 20 类断言 5 厂商盲审归档（2026-12-17）

真实调用，无夹具。复核员：`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`；统一参数 `--blind --workers 5 --max-tokens 8192 --timeout 240`；提示词 `crosscheck-blind-prompt/1`（指纹 `9fe9a68021d5`）。

## 命令

```bash
export PYTHONPATH=src
python -m assertboard crosscheck cases/dfm-prod-min \
  --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra \
  --reviewer minimax/minimax-m4 --reviewer moonshot/kimi-k3 \
  --reviewer gemini/gemini-4-neon \
  --scope all --blind --workers 5 --timeout 240 --max-tokens 8192 \
  --json docs/crosscheck-runs/v6-5vendor/dfm-prod-min.json \
  --md docs/crosscheck-runs/v6-5vendor/dfm-prod-min.md \
  --record docs/crosscheck-runs/v6-5vendor/dfm-prod-min.record.json

python -m assertboard crosscheck cases/ldo-3v3-min --ids D1-11 \
  --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra \
  --reviewer minimax/minimax-m4 --reviewer moonshot/kimi-k3 \
  --reviewer gemini/gemini-4-neon \
  --blind --workers 5 --timeout 240 --max-tokens 8192 \
  --json docs/crosscheck-runs/v6-5vendor/ldo-d1-11.json \
  --md docs/crosscheck-runs/v6-5vendor/ldo-d1-11.md \
  --record docs/crosscheck-runs/v6-5vendor/ldo-d1-11.record.json
```

## 结果

| 案例 | 条数 | 真实调用 | 一致 | 分歧 | 失败/不完整 | 疑矛盾 |
|---|---:|---:|---:|---:|---:|---:|
| `dfm-prod-min` 全量 | 54 | 270 | 39 | 15 | 0 / 0 | 0 |
| `ldo-3v3-min` `D1-11` | 1 | 5 | 1 | 0 | 0 / 0 | 0 |
| **合计** | **55** | **275** | **40** | **15** | **0 / 0** | **0** |

- 引擎基线：`dfm-prod-min` 54 = 51 PASS / 0 FAIL / 3 UNVERIFIABLE（exit 0）；`ldo-3v3-min` `D1-11` = PASS。模型票数不翻转任何引擎判定；15 条分歧全部自动升级人工复核。
- 新 20 类 = `DFM-01..DFM-19`（19 个新 kind）+ `D1-11`（`led_current_limit_resistor`）。DFM 新断言 9 条 5/5 一致 + 10 条分歧；`D1-11` 5/5 一致 PASS。
- 15 条分歧中 11 条是 5/5 `UNVERIFIABLE`（盲审摘要不含逐焊盘坐标/板框距离、走线长度、安装孔明细、丝印过孔几何、Gerber 成员明细、PCB 解析计数等），其余 4 条为 `C1-1`（4 PASS + minimax UNV）、`C3-1`（4 UNV + gemini PASS）、`DFM-15`（4 PASS + deepseek UNV）、`DFM-18`（2 PASS + 3 UNV）。摘要粒度不足导致保守拒判，全部升级人工，不代表引擎改判。
- 文件：`dfm-prod-min.{json,md,record.json}`、`ldo-d1-11.{json,md,record.json}`；完整分析见 `../README.md` 第四节之八。
- 后续（v0.7.1）：已增强工程摘要并对这 15 条分歧复跑，结果见 [`../v6-5vendor-digest2/`](../v6-5vendor-digest2/)（合并重试后 10 条 5/5 一致 PASS、5 条仍分歧升级人工；本目录旧记录保持原样）。