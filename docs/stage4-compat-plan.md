# 阶段 4 离线准备清单：49 类补满 5 厂商 + 16 厂商同版本兼容性验证

> 本文件由 `python tools/plan_stage4_compat.py` 确定性生成（`--check` 防漂移），**不含任何真实 API 调用**。
> 执行窗口：**2027-02-01 ～ 2027-02-05**（此前不调用任何真实模型 API）。

## 一、5 厂商盲审覆盖补齐总览

- 现行断言总数：**144 类**（已 5 厂商覆盖：**95 类**，待补齐：**49 类**，未映射：**0 类**）
- 缺失厂商分布：`gemini` 缺 25 类、`moonshot` 缺 25 类、`zeoapi` 缺 24 类
- 最小化补齐预算：基础调用 **74 次**，含矛盾复核最坏上限 **148 次**

### 分案例 × 缺失厂商补齐批次

| 案例 | 缺失复核员 | 补齐断言数 | 涉及 kind 数 | 基础调用 | 最坏调用（×2） | `--ids` |
|---|---|---:|---:|---:|---:|---|
| `dfm-prod-min` | `zeoapi/gpt-6.2-astra` | 7 | 7 | 7 | 14 | `X-DFM-10,X-DFM-11,X-DFM-12,X-DFM-13,X-DFM-14,X-DFM-15,X-DFM-16` |
| `eight-layer-hs` | `gemini/gemini-4-neon` | 17 | 17 | 17 | 34 | `EL-10,EL-11,EL-12,EL-13,EL-14,EL-15,EL-16,EL-17,EL-19,EL-20,EL-21,EL-22,EL-23,EL-24,EL-25,EL-8,EL-9` |
| `eight-layer-hs` | `moonshot/kimi-k3` | 17 | 17 | 17 | 34 | `EL-10,EL-11,EL-12,EL-13,EL-14,EL-15,EL-16,EL-17,EL-19,EL-20,EL-21,EL-22,EL-23,EL-24,EL-25,EL-8,EL-9` |
| `i2c-address-shared` | `gemini/gemini-4-neon` | 1 | 1 | 1 | 2 | `I2C-ADDR` |
| `i2c-address-shared` | `moonshot/kimi-k3` | 1 | 1 | 1 | 2 | `I2C-ADDR` |
| `schematic-blocks-min` | `zeoapi/gpt-6.2-astra` | 17 | 17 | 17 | 34 | `X-SCH-1,X-SCH-10,X-SCH-11,X-SCH-12,X-SCH-13,X-SCH-14,X-SCH-15,X-SCH-16,X-SCH-17,X-SCH-18,X-SCH-2,X-SCH-4,X-SCH-5,X-SCH-6,X-SCH-7,X-SCH-8,X-SCH-9` |
| `six-layer-hs` | `gemini/gemini-4-neon` | 3 | 3 | 3 | 6 | `SL-17,SL-18,SL-19` |
| `six-layer-hs` | `moonshot/kimi-k3` | 3 | 3 | 3 | 6 | `SL-17,SL-18,SL-19` |
| `upstream-rc-filter` | `gemini/gemini-4-neon` | 4 | 4 | 4 | 8 | `RC-4,RC-6,RC-7,RC-8` |
| `upstream-rc-filter` | `moonshot/kimi-k3` | 4 | 4 | 4 | 8 | `RC-4,RC-6,RC-7,RC-8` |

## 二、同版本 × 同样例多厂商兼容性加分计划（对齐专家评审规则）

官方专家评审明确：「**使用同一作品版本和同一组测试样例验证不同厂商，只统计实测通过的厂商，同一家厂商只计一次；鼓励挑战兼容十余家。**」

- 固定标准样例：`cases/i2c-pullup-min`（盲审摘要约 `30485` 字符，轻量快速）
- 固定断言子集：`C1-0,C1-1,C1-2,C1-3a,C1-3b`（5 条）
- 已注册厂商总数：**16 家**（含本地免 Key `ollama`）

| 厂商 | 默认模型 | 环境变量 | 需 Key | 优先级 | 归档路径模板 |
|---|---|---|---|---|---|
| `anthropic` | `claude-sonnet-4-5` | `ANTHROPIC_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/anthropic.record.json` |
| `dashscope` | `qwen-plus` | `DASHSCOPE_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/dashscope.record.json` |
| `deepseek` | `deepseek-chat` | `DEEPSEEK_API_KEY` | 是 | 1（已验证 5 家） | `docs/crosscheck-runs/compat-2027-02/deepseek.record.json` |
| `gemini` | `gemini-2.5-pro` | `GEMINI_API_KEY` | 是 | 1（已验证 5 家） | `docs/crosscheck-runs/compat-2027-02/gemini.record.json` |
| `hunyuan` | `hunyuan-turbo` | `HUNYUAN_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/hunyuan.record.json` |
| `minimax` | `MiniMax-M4` | `MINIMAX_API_KEY` | 是 | 1（已验证 5 家） | `docs/crosscheck-runs/compat-2027-02/minimax.record.json` |
| `moonshot` | `moonshot-v1-8k` | `MOONSHOT_API_KEY` | 是 | 1（已验证 5 家） | `docs/crosscheck-runs/compat-2027-02/moonshot.record.json` |
| `ollama` | `qwen2.5:14b` | `OLLAMA_API_KEY` | 否（本地） | 0（本地免费） | `docs/crosscheck-runs/compat-2027-02/ollama.record.json` |
| `openai` | `gpt-4o-mini` | `OPENAI_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/openai.record.json` |
| `openrouter` | `openai/gpt-4o-mini` | `OPENROUTER_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/openrouter.record.json` |
| `siliconflow` | `Qwen/Qwen2.5-72B-Instruct` | `SILICONFLOW_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/siliconflow.record.json` |
| `stepfun` | `step-2-mini` | `STEPFUN_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/stepfun.record.json` |
| `volcengine` | `doubao-1-5-pro-32k-250115` | `ARK_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/volcengine.record.json` |
| `xai` | `grok-3-mini` | `XAI_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/xai.record.json` |
| `zeoapi` | `gpt-6.2-astra` | `ZEOAPI_API_KEY` | 是 | 1（已验证 5 家） | `docs/crosscheck-runs/compat-2027-02/zeoapi.record.json` |
| `zhipu` | `glm-4-plus` | `ZHIPU_API_KEY` | 是 | 2（扩展加分） | `docs/crosscheck-runs/compat-2027-02/zhipu.record.json` |

### 阶段 4 统一执行命令模板（2027-02-01 后执行）

```bash
# 1. 先做 1 次预检（确认余额与连通性，不重试）
python -m assertboard probe-reviewers --reviewer ollama/qwen2.5:7b --timeout 60 --json .verify/probe-ollama.json

# 2. 同一作品版本 × 同一组样例（建议每次搭配 1 个已验证对照复核员，保持交叉验证 ≥2 家）
python -m assertboard crosscheck cases/i2c-pullup-min \
  --ids C1-0,C1-1,C1-2,C1-3a,C1-3b \
  --reviewer deepseek/deepseek-chat \
  --reviewer <目标厂商>/<模型名> \
  --blind --retries 0 --max-calls 20 \
  --json .verify/compat/<目标厂商>.json \
  --record docs/crosscheck-runs/compat-2027-02/<目标厂商>.record.json
```

### 一键计划预览 / 核验脚本（零 API 调用）

```bash
python tools/run_stage4_compat.py --mode topup --dry-run
python tools/run_stage4_compat.py --mode compat --providers ollama,deepseek --dry-run
python tools/run_stage4_compat.py --mode verify-compat --records-dir docs/crosscheck-runs/compat-2027-02
```
