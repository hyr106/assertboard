# 多模型交叉验证运行记录（真实调用）

`#嘉立创EDA AI生态热身赛`

> 赛事要求：使用模型的作品须提供**可复现的运行记录**，至少验证一家厂商；
> 每家通过验证的厂商须注明**模型名称及版本**，并附**测试样例、预期结果、运行命令**。
> 本目录下的记录全部来自真实调用（`mode: live`），无夹具、无模拟响应。

**当前所有正式记录都用提示词 v2（`crosscheck-prompt/2`，指纹 `b044f22469ca`）**：
根目录的 v2（案例 1/3/4）、`v3/`（案例 1，14 条）、`v4/`（案例 1，15 条，现行状态）、
`prompt-badge-4layer.*`（案例 5）、`pass-sample/`（PASS 项抽样，`--ids B1-27`）。提示词只在 v1 → v2 变过一次，之后的 v3 / v4 / 案例 5 都是**同一提示词**
在断言集变化后的重跑——所以它们的差异只能来自断言集与模型方差，不能来自提示词。
v1 的记录完整保留在 [`prompt-v1/`](prompt-v1/) 作对照——它是"发现三个问题"的那次运行，
v2 是"修完三个问题后复跑"的那次运行。两版都不可互相替代：
只留 v2 会掩盖问题是怎么发现的，只留 v1 会让人以为问题还没修。

## 零、最新进展：摘要语义补注 + 复核自动重试后复跑 15 条分歧项（v0.7.2 开发中，2026-12-17，`v6-5vendor-digest3/`）

在 `v6-5vendor-digest2/` 的基础上，本轮给盲审工程摘要补充语义注记（铜层 ID 约定、焊盘外接矩形/钻孔 0 口径、走线中心线长度与线宽可用于边缘净距核算、丝印中心线口径、坏头/坏体与空体墓碑的解析统计口径），并给 `crosscheck` 新增 `--retries` / `--retry-delay`（失败或非法响应自动重试并累计真实调用次数与耗时）。同一 5 家厂商与同一盲审提示词（`crosscheck-blind-prompt/1`，指纹 `9fe9a68021d5`）复跑 `dfm-prod-min` 的 15 条分歧项，摘要指纹由 `8d6f487aad858086` 变为 `5d5bb709bf5d9df3`（`dfm-prod-min`，16925 字符 / 287 行）。

- 单轮 15 条 × 5 家 = **75 次真实调用全部一次成功**（`attempts=1`，重试策略已启用但未触发，耗时预算 `--timeout 300`）：**11 一致 / 4 分歧 / 0 不完整 / 0 失败 / 0 疑矛盾（2 条含矛盾复核条目）**，4 条分歧全部升级人工，引擎判定零翻转。
- 11 条一致：`C2-4`、`C2-5`、`C2-8`、`DFM-01`、`DFM-04`、`DFM-08`、`DFM-10`、`DFM-12`、`DFM-15`、`DFM-18` 共 10 条 5/5 `PASS`（与引擎 PASS 一致），`C3-1` 5/5 `UNVERIFIABLE`（与引擎 UNVERIFIABLE 一致）。
- 相比 digest2 合并重试后的 10 一致 / 5 分歧：`C2-8`（→ 5/5 PASS）、`C3-1`（→ 5/5 UNV）、`DFM-01`（→ 5/5 PASS）转为一致；`C1-1`（minimax 改判 UNV，理由指向摘要未含 `intent.md` 原文）与 `DFM-13`（gemini 改判 FAIL 但理由自算 1.45 mm > 0.90 mm 满足，已标记 `suspect`）转为分歧；`DFM-07`（deepseek 矛盾 FAIL，`suspect`）与 `DFM-16`（3 PASS + deepseek UNV + minimax FAIL）仍分歧。
- 归档见 [`v6-5vendor-digest3/`](v6-5vendor-digest3/)；完整数据与命令见该目录 README。

## 零（前一版）、增强工程摘要后复跑 15 条分歧项（v0.7.1，2026-12-17，`v6-5vendor-digest2/`）

在 `v6-5vendor/` 的 15 条分歧基础上，v0.7.1 先增强盲审工程摘要（补齐板框顶点、焊盘几何与孔径、走线/圆弧长度、过孔接触层、丝印图元、铜图元网络、器件旋转角、BOM DNP、PCB 解析统计、Gerber 各条目字节数），再用同一 5 家厂商与同一盲审提示词（`crosscheck-blind-prompt/1`，指纹 `9fe9a68021d5`）复跑，摘要指纹由 `c46cf0e25daa6037` 变为 `8d6f487aad858086`（`dfm-prod-min`，16705 字符）。

- 首轮 15 条 × 5 家 = 75 次真实调用：8 一致 / 6 分歧 / 1 不完整 / 0 失败；`zeoapi` 在 `C1-1`、`C2-4` 超时 240s，`moonshot` 在 `C2-4` 返回空响应。
- 对受影响 2 条用 420s 超时重试（10 次真实调用）：`C1-1`、`C2-4` 均 **5/5 PASS**，0 分歧 / 0 不完整。
- 合并重试后 15 条：**10 条 5/5 一致 PASS / 5 条分歧升级人工 / 0 不完整 / 0 失败**；相比旧摘要时 15 条全部分歧（11 条 5/5 `UNVERIFIABLE`），8 条从 5/5 拒判转为一致 PASS，另有 `C1-1`、`C2-4` 经重试转为一致。全部 10 条一致项均与引擎 PASS 一致，引擎判定零翻转。
- 剩余 5 条分歧如实保留：`C2-8`（4 PASS + zeoapi FAIL，空体 `NET`/`RULE_SELECTOR` 是否算坏记录）、`C3-1`（4 UNV + gemini PASS，仍缺覆铜裁剪后实际铜皮几何）、`DFM-01`（3 PASS + 2 UNV，摘要未含丝印线宽）、`DFM-07`（4 PASS + deepseek FAIL，理由与结论矛盾已标 `suspect`）、`DFM-16`（4 PASS + deepseek UNV，要求直接给出实测间距）。
- 归档见 [`v6-5vendor-digest2/`](v6-5vendor-digest2/)；完整数据与命令见该目录 README。

## 零（前一版）、v0.6 新 20 类断言盲审（2026-12-17，`v6-5vendor/`）

对 v0.6 新增的 20 类断言做 5 厂商真盲审：`dfm-prod-min` 全量 54 条（`DFM-01..DFM-19` 覆盖 19 个新 kind，另 35 条为同案例既有断言）+ `ldo-3v3-min` 的 `D1-11`（第 20 个新 kind `led_current_limit_resistor`），共 **55 条 × 5 家 = 275 次真实调用**。复核员与参数沿用上一轮：`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`，`--blind --workers 5 --max-tokens 8192 --timeout 240`，提示词 `crosscheck-blind-prompt/1`（指纹 `9fe9a68021d5`）。

- `dfm-prod-min`：54 条 / 270 次调用，**39 一致 / 15 分歧 / 0 失败 / 0 不完整 / 0 疑矛盾**；引擎判定零翻转。
- `ldo-3v3-min` `D1-11`：1 条 / 5 次调用，**5/5 一致判 PASS**，0 分歧。
- 合计 55 条：**40 一致 / 15 分歧 / 0 失败 / 0 不完整**，15 条分歧全部自动升级人工复核；`.json` / `.md` / `.record.json` 三件套归档于 [`v6-5vendor/`](v6-5vendor/)。
- **如实说明盲审摘要边界**：`dfm-prod-min` 的 15 条分歧中有 11 条是 5 家全部返回 `UNVERIFIABLE`（9 条涉及 PCB 几何/丝印/钻孔明细，2 条涉及 Gerber/解析计数），原因是盲审工程摘要未包含逐项几何、丝印与压缩包条目明细，模型按硬规则 2 保守拒判——属于格式/摘要粒度差异，不是引擎改判，全部升级人工；详见[第四节之八](#四之八v06-新-20-类断言盲审2026-12-17v6-5vendor)。

## 零（前一轮，2026-12-16）、5 厂商覆盖现行全部断言（`v5-5vendor/` + `pass-all-5vendor/`）

在保留下文全部历史记录的基础上，本轮用同一组 5 家厂商（`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`）把案例 1 与案例 5 的**全部现行断言**复核了一遍：

- 非 PASS 项（改判后现行基线：案例 1 16 条 = 9 FAIL + 7 UNVERIFIABLE；案例 5 4 条 = 2 FAIL + 2 UNVERIFIABLE）→ `v5-5vendor/`
- 全部 PASS 项（案例 1 37 条；案例 5 17 条）→ `pass-all-5vendor/`
- 合计 **74 条 × 5 家 = 370 次真实调用**，0 失败 / 0 不完整；案例 1 53/53、案例 5 21/21 全覆盖。可见第八节第 4、9 项已不再成立（详见第四节之七）。
- 发现一处真实断言缺陷：案例 1 `B1-20` 的描述要求「U2 的 DC/TH 经定时电阻 RB 相连」，参数却只核对 `U2.7` 与 `R4.1` 同属 `N2_DC`，引擎判 PASS，而 **5/5 盲审模型独立判 FAIL**（R4.2 接的是 VCC 不是 N2_TH）。已如实记录，断言集未改，见第八节第 14 项。

早先的 5 厂商并发抽样盲审（`docs/crosscheck-runs/blind-5vendor-breath-led/`，5 条 × 5 厂商 = 25 次调用）：

- **5 家独立厂商 / 5 模型**：`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`
- **真盲审机制**（`crosscheck-blind-prompt/1`，指纹 `9fe9a68021d5`）：复核员**看不到引擎判定与违反清单**，仅凭原始工程摘要（指纹 `5c0bfe09cc7e65ad`）背靠背独立推理。
- **并发加速与实测结果**：5 条核心断言 × 5 厂商 = **25 次真实调用，25/25 零失败、零不完整**；多线程并发（`--workers`）将总耗时由串行 **5m34s 压缩至 42s（8.0× 加速）**。
- **工程价值验证**：
  - `B1-3`（R5 阻值偏差）与 `B1-26`（VCC 供电缺失）：**5/5 厂商背靠背独立一致判 `FAIL`**；
  - `B1-21`（U2 缺定时电阻 RB）：4 家独立判 `FAIL`、1 家幻觉判 `PASS` → 自动标为 `disputed` 升级人工复核，**引擎判定严格不翻转**；
  - `B1-10`（原理图器件重叠）：5/5 厂商如实识别摘要不含原理图画布包围盒并独立判 `UNVERIFIABLE`（绝不盲目附和引擎）；
  - `B1-4c`（R6 板上封装）：5/5 独立判 `FAIL`，其中 1 条因措辞含「一致」触发启发式自相矛盾守卫并自动升级人工确认。

```bash
# 复现 5 厂商并行真盲审（真实调用）
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra \
    --reviewer minimax/minimax-m4 --reviewer moonshot/kimi-k3 \
    --reviewer gemini/gemini-4-neon \
    --ids B1-3,B1-4c,B1-21,B1-26,B1-10 --blind --workers 5 \
    --json docs/crosscheck-runs/blind-5vendor-breath-led/crosscheck.json \
    --md   docs/crosscheck-runs/blind-5vendor-breath-led/crosscheck.md \
    --record docs/crosscheck-runs/blind-5vendor-breath-led/record.json
```

---

## 一、历史基线接入信息（早期 2 家厂商 / 4 个模型）

| 厂商 | 端点 | 协议 | 模型 | 备注 |
|---|---|---|---|---|
| zeoapi | `https://www.zeoapi.com/v1/chat/completions` | OpenAI 兼容 | `gpt-6.2-astra` | 服务端回报模型名 `gpt-6.2-astra` |
| zeoapi | 同上 | OpenAI 兼容 | `gpt-6.2-sol` | 服务端回报模型名 `gpt-6.2-sol` |
| DeepSeek | `https://api.deepseek.com/v1/chat/completions` | OpenAI 兼容 | `deepseek-flash`（V4.1-Flash） | 服务端回报模型名 `deepseek-flash` |
| DeepSeek | 同上 | OpenAI 兼容 | `deepseek-v4-pro`（V4-Pro） | 服务端回报模型名 `deepseek-v4-pro` |

- 接入方式：标准库 `urllib`，零第三方依赖（`src/assertboard/llm/provider.py`）。
- v2 实际使用的复核参数：`temperature=0.0`、`timeout=120s`（CLI 默认值）；`max_tokens` 在案例 1/3 为 `4096`，
  在案例 4 为 `8192`——推理模型的 `reasoning_tokens` 计入该预算，4096 时 D3-2 被截断（见第二节）。
  v1 使用的是 `--timeout 300`；差异如实记录，不影响判定口径。
- **v3 / v4 / 案例 5 统一用 `--max-tokens 8192 --timeout 240`**（沿用 v3 第 3 次运行的教训：
  2048 会被推理预算截断、120s 会超时）。案例 5 与案例 1 v4 的参数与 v3 完全相同，提示词也未变。
- **模型版本以服务端回报的 `model` 字段为准**，记录在 `*.record.json` 的每次调用里。
- **提示词版本与指纹**写入每份结果与记录：`prompt_version = crosscheck-prompt/2`、
  `prompt_sha256 = b044f22469ca`（`SYSTEM_PROMPT` 的 SHA-256 前 12 位）。
  版本号可能忘记递增，指纹不会——改动提示词而没改版本号，记录会自相矛盾。
- 复核员互相不可见：每个模型只看到断言、意图来源与引擎证据（`build_messages` 不含其他复核员结论）。

## 二、运行命令

```bash
export ZEOAPI_API_KEY="<key>"
export DEEPSEEK_API_KEY="<key>"
export PYTHONPATH=src

# 案例 1（13 条非 PASS 项 × 4 复核员 = 52 次调用）
python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --scope non-pass --max-tokens 4096 \
    --json docs/crosscheck-runs/breath-led.json \
    --md   docs/crosscheck-runs/breath-led.md \
    --record docs/crosscheck-runs/breath-led.record.json

# 案例 3（3 条非 PASS 项 × 4 复核员 = 12 次调用）
python -m assertboard crosscheck cases/i2c-pullup-min \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --scope non-pass --max-tokens 4096 \
    --json docs/crosscheck-runs/i2c-pullup-min.json \
    --md   docs/crosscheck-runs/i2c-pullup-min.md \
    --record docs/crosscheck-runs/i2c-pullup-min.record.json

# 案例 4（4 条非 PASS 项 × 4 复核员 = 16 次调用）
python -m assertboard crosscheck cases/ldo-3v3-min \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --scope non-pass --max-tokens 8192 \
    --json docs/crosscheck-runs/ldo-3v3-min.json \
    --md   docs/crosscheck-runs/ldo-3v3-min.md \
    --record docs/crosscheck-runs/ldo-3v3-min.record.json

# 案例 1 v4（15 条非 PASS 项 × 4 复核员 = 60 次调用；覆盖 v3 漏掉的 B1-10）
python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --scope non-pass --max-tokens 8192 --timeout 240 \
    --json docs/crosscheck-runs/v4/breath-led.json \
    --md   docs/crosscheck-runs/v4/breath-led.md \
    --record docs/crosscheck-runs/v4/breath-led.record.json

# 案例 5（3 条非 PASS 项 × 4 复核员 = 12 次调用）
python -m assertboard crosscheck cases/prompt-badge-4layer \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --scope non-pass --max-tokens 8192 --timeout 240 \
    --json docs/crosscheck-runs/prompt-badge-4layer.json \
    --md   docs/crosscheck-runs/prompt-badge-4layer.md \
    --record docs/crosscheck-runs/prompt-badge-4layer.record.json

# PASS 项抽样（--ids 绕过 scope 过滤，可复核 PASS 项；报告 scope 记为 ids）
python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --ids B1-27 --max-tokens 8192 --timeout 240 \
    --json docs/crosscheck-runs/pass-sample/breath-led-b1-27.json \
    --md   docs/crosscheck-runs/pass-sample/breath-led-b1-27.md \
    --record docs/crosscheck-runs/pass-sample/breath-led-b1-27.record.json
```

**案例 4 为什么用 `--max-tokens 8192`**：首次按案例 1/3 的 4096 运行时，`deepseek-v4-pro` 在 D3-2 上的
输出被截断（`finish_reason='length'`，4096 tokens 全部是 `reasoning_tokens`），该项被记为 `incomplete`。
那次尝试**完整保留**在 [`ldo-3v3-min-max4096/`](ldo-3v3-min-max4096/)（16 次调用、3 一致 / 1 不完整），
**不计入正式记录**；正式记录是调大预算后的重跑（16 次调用、4 一致 / 0 不完整）。

**退出码**：`1` 表示存在升级为人工复核的项（案例 1 的 v2 / v3 / v4 均为 `1`），`0` 表示全部一致
（案例 3、案例 4、案例 5 为 `0`）。分歧不自动改判，只触发人工复核。

## 三、测试样例与预期结果

**测试样例**：`cases/breath-led`、`cases/i2c-pullup-min` 与 `cases/ldo-3v3-min` 的**全部非 PASS 判定**
（`--scope non-pass`）。只复核非 PASS 项是刻意的：模型看不到工程文件，
很难仅凭证据发现「漏检」，而调用成本与条数成正比。
**PASS 项不是不能复核**：`--ids` 可指定任意断言 ID（含 PASS 项），报告的 `scope` 记为 `ids`；
2026-12-06 已按此对案例 1 的 `B1-27` 做过一次抽样，见第四节之四。

**预期结果**（可复现，不依赖模型）：

| 项 | 预期 |
|---|---|
| 引擎判定 | **不被模型结论翻转**（`engine_verdict` 恒等于 `assertboard run` 的判定） |
| 复核范围 | 案例 1 在 v2 时为 13 条（7 FAIL + 6 UNVERIFIABLE），**2026-12-05 起为 14 条**（8 FAIL + 6 UNVERIFIABLE，新增 `B1-26`），见第四节之二；**同日加入运行时取证断言 `B1-10` 后为 15 条**（9 FAIL + 6 UNVERIFIABLE），**已由 v4 记录覆盖**，见第四节之三；案例 3 共 3 条（3 UNVERIFIABLE）；案例 4 共 4 条（4 UNVERIFIABLE：D1-8d、D3-0、D3-1、D3-2）；**案例 5 共 3 条**（`PB-3` FAIL、`PB-18` FAIL、`PB-20` UNVERIFIABLE），见第四节之三 |
| 失败处理 | 任一复核员失败即该项 `incomplete`，不得计入一致 |
| 矛盾处理 | 理由与结论疑似矛盾的复核不得计入一致（`suspect` / `suspect_flagged`） |
| 一致项 | 6 条 `UNVERIFIABLE`（B2-1/2/3/5/6、B3-8）与 `FAIL` 项（B1-3、B1-4c、B1-4d、B1-21）预期一致 |

**先跑引擎即可复现预期基线**（不消耗 API 额度）：

```bash
PYTHONPATH=src python -m assertboard run cases/breath-led
PYTHONPATH=src python -m assertboard run cases/i2c-pullup-min
PYTHONPATH=src python -m assertboard run cases/ldo-3v3-min
```

## 四、实测结果（v2）

**合计 80 次真实调用（案例 1 的 52 + 案例 3 的 12 + 案例 4 的 16），80 次成功，0 次失败、0 次响应不合法。引擎判定零翻转。**

| 案例 | 复核条数 | 一致 | 分歧 | 含矛盾复核条目 | 不完整 | 全部失败 | 升级人工复核 | 真实调用 | 退出码 |
|---|---|---|---|---|---|---|---|---|---|
| `breath-led` | 13 | 11 | 2 | **1** | 0 | 0 | **2** | 52 | 1 |
| `i2c-pullup-min` | 3 | 3 | 0 | 0 | 0 | 0 | 0 | 12 | 0 |
| `ldo-3v3-min` | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 16 | 0 |

按复核员统计（成功数 / 调用数 / 总耗时 / total tokens）：

| 复核员 | 案例 1 | 案例 3 | 案例 4 |
|---|---|---|---|
| `deepseek/deepseek-flash` | 13/13 · 17.2 s · 11,872 | 3/3 · 4.0 s · 2,896 | 4/4 · 6.6 s · 4,012 |
| `deepseek/deepseek-v4-pro` | 13/13 · 100.5 s · 16,646 | 3/3 · 27.2 s · 4,270 | 4/4 · 49.9 s · 6,550 |
| `zeoapi/gpt-6.2-astra` | 13/13 · 117.3 s · 12,679 | 3/3 · 26.2 s · 2,789 | 4/4 · 39.4 s · 3,545 |
| `zeoapi/gpt-6.2-sol` | 13/13 · 128.2 s · 12,557 | 3/3 · 39.3 s · 2,975 | 4/4 · 31.2 s · 3,645 |

**一致项（18 条）**：

- 案例 1（11 条）：`B1-3`、`B1-4b`、`B1-4c`、`B1-4d`、`B1-21`（FAIL）与
  `B2-1`、`B2-2`、`B2-3`、`B2-5`、`B2-6`、`B3-8`（UNVERIFIABLE）——四个模型结论完全相同。
- 案例 3（3 条）：`C2-3`、`C3-0`、`C3-1`（UNVERIFIABLE）——四个模型结论完全相同。
- 案例 4（4 条）：`D1-8d`、`D3-0`、`D3-1`、`D3-2`（UNVERIFIABLE）——四个模型结论完全相同。

**分歧项（2 条，均在案例 1）**：

| ID | 引擎 | 分歧复核员 | 分歧理由（摘要） |
|---|---|---|---|
| `B1-4a` R6 封装（库属性） | FAIL | `gpt-6.2-astra`、`gpt-6.2-sol` → UNVERIFIABLE | 0402 来自**供应商属性**，不能证明 R6 在 PCB 上**实际分配**的封装 |
| `B1-19` N2_TH 成员数 | FAIL | `deepseek-flash` → PASS | 理由写"实际仅 3 个成员…**支持断言被违反**"，却填 `PASS`（**自相矛盾**） |

`B1-19` 的矛盾复核被 `detect_reason_conflict` 命中（触发词「违反」），
因此该条目同时计入 `suspect_flagged`；因它与引擎判定也分歧，`outcome` 记为 `disputed`。

### 案例 4 这次复核说明了什么

`D1-8d`（VIN 必须经 U1 连到 3V3）是案例 4 首轮验收暴露的**引擎缺陷**所在：
旧实现把「引擎无法穿越多引脚器件」误报成 FAIL，修复后降级为 UNVERIFIABLE。
本次 4 个模型**独立给出 4/4 一致的 UNVERIFIABLE**，理由都是「网表不描述器件内部导通关系，
现有证据无法确认也无法排除 VIN 经 U1 到 3V3」——这为「降级为 UNVERIFIABLE 而不是判 FAIL」
提供了模型侧的独立支持（注意：一致不等于正确，模型看不到工程文件）。

另外 3 条（`D3-0` 温升纹波、`D3-1` 输出电容 ESR 稳定窗口、`D3-2` LED 亮度）都是 `manual_confirm`，
4/4 一致判 UNVERIFIABLE 属于预期：这类项目本就不该由机械取证判定。

## 四之二、实测结果（v3，2026-12-05；案例 1 的现行状态）

**背景**：2026-12-05 案例 1 新增第 29 类断言 `power_net_supply_source` 与 `B1-26`
（板内 VCC 无供电来源），非 PASS 项由 13 条变为 **14 条**（8 FAIL + 6 UNVERIFIABLE）。
v2 的记录是 13 条时的状态，**不重跑就覆盖不到 `B1-26`**，因此按同一提示词
（`crosscheck-prompt/2`，指纹 `b044f22469ca`）重跑案例 1。案例 3 / 4 未变，仍以 v2 记录为准。

| 项 | 值 |
|---|---|
| 复核条数 | 14（8 FAIL + 6 UNVERIFIABLE） |
| 一致 / 分歧 / 含矛盾复核条目 | 11 / 3 / 1 |
| 不完整 / 全部失败 / 跳过 | 0 / 0 / 0 |
| 升级人工复核 | 3 |
| 真实调用 | **56 次（14 × 4），0 失败、0 不完整** |
| total tokens 合计 | 56,082 |
| 引擎判定翻转 | **0** |
| 运行参数 | `--max-tokens 8192 --timeout 240`（原因见下） |

**分歧 3 条**：

- `B1-4a`、`B1-4b`：`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE`，理由是「0402 来自供应商封装属性，
  不是 PCB 上实际采用的封装」。这与 `B1-4c` / `B1-4d`（板上实际封装断言）正好互补——
  引擎两侧都查，模型只看得到库属性一侧。
- `B1-26`：`deepseek/deepseek-flash` 判 `PASS`，但理由写的是「经 R/L 的通路不存在、
  唯一相连的 U3 落在 VCC 上的是 8 脚 CE 使能」——**理由支持违反、结论却填 PASS**，
  被矛盾检测标记（`conflict_hint = 违反`），按规则不计入一致并升级人工复核。
  其余 3 个模型判 FAIL，与引擎一致。

**`B1-26` 在三次运行里出现了三种结果，三次都留了证据（第 2 次只留控制台日志，见下）**：

| 运行 | 目录 | 结果 |
|---|---|---|
| 第 1 次 | `v3-detector-fp/` | 4/4 模型都判 FAIL、与引擎一致，但其中 2 条被**矛盾检测器误标**：<br>「仅**通过** R1/R4」「入口网络的**通路**」里的「通过」被当成「判定通过」。<br>这是检测器的**子串误报**，已修（`FAIL` 侧只认「通过校验 / 通过检查 / 判定通过 / 应通过 / 已通过」等搭配，<br>并排除「一致性」），新增 3 项测试锁住；该次运行原样归档，不删。 |
| 第 2 次 | `v3-max2048/`<br>（**只有 `console.log`**） | 按默认 `max_tokens=2048` 跑：`B1-26` 的两条 deepseek 复核被推理模型的<br>`reasoning_tokens` 预算截断、`B1-19` 一条 120s 超时 → **2 条 incomplete**。<br>**归档不完整**：这次与第 3 次都写进 `v3/`，JSON / MD / 记录被第 3 次**覆盖**，<br>只剩当时的命令行完整输出（14 条逐条结论都在）。原因与范围见该目录的 `README.md`。 |
| 第 3 次 | `v3/`（本节） | 放宽到 `--max-tokens 8192 --timeout 240` 后 **0 不完整、0 失败**。 |

**这三次运行说明了什么**：同一断言、同一提示词，模型三次给出 FAIL / 截断 / PASS 三种结果，
**单模型复核本身不稳定**——交叉验证与「分歧只升级、不改判」不是形式主义。
引擎判定在三次运行中一次都没被翻转。

**顺带修掉的检测器缺陷**（`src/assertboard/crosscheck.py`）：
`FAIL` 侧关键词「通过」在中文里常作「经由」或出现在「通路」中，直接当关键词会误报。
修法不是放宽规则，而是把关键词换成明确表示「判定通过」的搭配；
`PASS` 侧关键词与否定窗口**未动**，`test_matching_another_injected_signature_is_not_exempt` 等既有锁全部保持。

## 四之三、实测结果（v4 + 案例 5，2026-12-06；案例 1 与案例 5 的现行状态）

**背景**：两处缺口。

1. **案例 1 的 v3 记录（14 条）早于运行时取证断言 `B1-10`**——加入 `B1-10`（FAIL）后非 PASS 项变为 15 条，v3 覆盖不到它。
2. **案例 5（官方教程四层板）此前完全没有交叉验证记录**，而它是外部工程、零人工介入的验收结果，最需要独立复核。

两次运行用同一提示词（`crosscheck-prompt/2`，指纹 `b044f22469ca`）与同一组参数
（`--scope non-pass --max-tokens 8192 --timeout 240`），案例 3 / 4 未变，仍以 v2 记录为准。

| 案例 | 复核条数 | 一致 | 分歧 | 含矛盾复核条目 | 不完整 | 全部失败 | 升级人工复核 | 真实调用 | 退出码 |
|---|---|---|---|---|---|---|---|---|---|
| `breath-led`（v4） | 15（9 FAIL + 6 UNVERIFIABLE） | 13 | 2 | **1** | 0 | 0 | **2** | **60** | 1 |
| `prompt-badge-4layer`（案例 5） | 3（2 FAIL + 1 UNVERIFIABLE） | **3** | 0 | 0 | 0 | 0 | **0** | **12** | 0 |

**合计 72 次真实调用（60 + 12），0 次失败、0 次不完整、0 次响应不合法。引擎判定零翻转。**

按复核员统计（成功数 / 调用数 / 总耗时 / total tokens）：

| 复核员 | 案例 1 v4 | 案例 5 |
|---|---|---|
| `deepseek/deepseek-flash` | 15/15 · 19.1 s · 14,575 | 3/3 · 3.5 s · 2,940 |
| `deepseek/deepseek-v4-pro` | 15/15 · 85.9 s · 19,007 | 3/3 · 9.1 s · 3,171 |
| `zeoapi/gpt-6.2-astra` | 15/15 · 133.5 s · 14,316 | 3/3 · 28.0 s · 3,215 |
| `zeoapi/gpt-6.2-sol` | 15/15 · 91.7 s · 14,075 | 3/3 · 27.4 s · 2,842 |
| 合计 tokens | 61,973 | 12,168 |

### 案例 1 v4 的两条分歧

| ID | 引擎 | 分歧复核员 | 分歧理由（摘要） |
|---|---|---|---|
| `B1-4a` R6 封装（库属性） | FAIL | `zeoapi/gpt-6.2-sol` → UNVERIFIABLE | 0402 来自**供应商属性**，不能证明 R6 在 PCB 上**实际分配**的封装（与 v3 同一异议，仍成立——该断言确实只拿了库属性） |
| `B1-10` 器件不得重叠 | FAIL | `deepseek/deepseek-flash` → **PASS** | 理由写「交集 31×55 直接支持断言被违反」，却填 `PASS` → **真实自相矛盾**，被 `PASS` 侧关键词「违反」正确标记 |

`B1-10` **首次进入交叉验证覆盖**（v3 记录未覆盖它），第八节第 8 项的缺口由此补上。
`B1-27` 在原始工程上是 PASS 项，不在 `--scope non-pass` 范围内，**仍未复核**。
其余 3 个模型在 `B1-10` 上与引擎一致判 FAIL；`B1-4a` 上另外 3 个模型判 FAIL。
v3 里的 `B1-4b` 分歧在 v4 **没有再出现**（4/4 一致），`B1-26` 这次 4/4 一致 FAIL——
这正是第六节「模型复核有方差」的又一个实例：同一断言、同一提示词，两次运行结论不同。

### 案例 5：3 条非 PASS 项 4/4 一致

| ID | 引擎 | 四个模型的结论 |
|---|---|---|
| `PB-3` PCB DRC 严格口径（`Import Changes / Netlist Error`） | FAIL | 4/4 FAIL（= 引擎） |
| `PB-18` PCB 侧严格立创编号口径（`U6` 编号为空） | FAIL | 4/4 FAIL（= 引擎） |
| `PB-20` 贴片库有货（无 API 可取证） | UNVERIFIABLE | 4/4 UNVERIFIABLE（= 引擎） |

**这条记录能说明什么**：官方四层板的两条严格口径 FAIL 与一条人工确认项，
四个独立模型在只看「断言 + 意图来源 + 引擎证据」的情况下给出与引擎完全相同的结论——
即判定与证据自洽。**不能说明什么**：模型看不到 `.eprj3`，无法独立验证 DRC 结果本身；
一致不等于正确（第六节）。`PB-3` / `PB-18` 是否可豁免仍需评审方确认，本工具不替评审方决定。

### 踩到并修掉的第二处检测器误报（必须留痕）

**案例 5 首次运行**（已完整归档在 [`prompt-badge-4layer-detector-fp/`](prompt-badge-4layer-detector-fp/)）：
3 条 / 12 次调用 / 0 失败 0 不完整；`PB-3` 与 `PB-20` 各 4/4 一致；
`PB-18` 上四个模型**都判 FAIL（= 引擎）**，但 `deepseek/deepseek-flash` 被标成「理由与结论疑似矛盾」。

**根因是检测器误报，不是模型答错**：该模型的理由写「**取证数据与违反项一致**」——
它判 FAIL、理由也支持违反，而 `FAIL` 侧的关键词「一致」被当成了「与意图一致」。
**修法**（`src/assertboard/crosscheck.py`，不是放宽规则）：

- `FAIL` 侧的「一致 / 符合 / 满足」若前 10 字窗口内出现违反类词
  （违反 / 违规 / 不符 / 不满足 / 不一致 / 冲突 / 失败 / `FAIL` / `fail`），判定为「证据与违反结论一致」，**不再标记**；
- 只作用于这三个词，**不扩大**到「成立」「无违反」「通过校验」等——它们仍照常命中；
- `PASS` 侧关键词与否定窗口**未动**。

**测试**：`tests/test_crosscheck_guard.py` 新增 4 项（真实误报句不标 / 「与意图一致」仍命中 /
「不满足要求却称断言成立」仍命中 / `PASS` 侧不受影响），该文件 **41 项全绿**（37 → 41）。

**修完后的正式重跑**（本节表格里的案例 5 那一行）：**3 条 4/4 一致、0 分歧、0 疑似矛盾、0 升级人工复核**，
误标消失；首次运行的三个文件原样保留在 `prompt-badge-4layer-detector-fp/`，不删。

**一致性核对（不产生任何新调用）**：写脚本按条目级 `suspect_reviewers` 用新检测器重算两份记录——
案例 1 v4 **零差异**（记录继续有效，**不重跑**）；案例 5 仅 `PB-18` 上 `deepseek-flash` 的标记消失
（与正式重跑的结果一致）。即：检测器这次修复**没有**改动任何既有正式记录的有效性。

## 四之四、PASS 项抽样（2026-12-06，`--ids B1-27`）

**为什么做**：此前所有记录都只复核非 PASS 项（`--scope non-pass`），**PASS 项的「漏检」从未被模型侧看过一眼**。
选 `B1-27`（换值/换封装必须重新选型）是因为它在原始工程上是 PASS 项，而它的 PASS 来自运行时器件库查询——
是引擎**逐器件比对**之后才得到的结论，最值得让模型独立看一眼。

**运行**：`--ids B1-27`（报告 `scope` 记为 `ids`），同一提示词 v2、同一组参数。
**4 次真实调用、0 失败、0 不完整**，合计 5,334 tokens
（flash 1,242 / v4-pro 2,202 / astra 845 / sol 1,045；耗时 2.7 / 18.2 / 5.8 / 17.0 s）。

| 项 | 值 |
|---|---|
| 复核条数 | 1（**PASS 项**） |
| 与引擎一致 | 3（都判 `PASS`） |
| 分歧 | **1** |
| 疑似自相矛盾 / 含矛盾复核条目 | 0 / 0 |
| 不完整 / 全部失败 / 跳过 | 0 / 0 / 0 |
| 升级人工复核 | **1** |
| 引擎判定翻转 | **0**（`engine_verdict` 恒为 `PASS`） |
| 退出码 | 1（有升级项） |

**分歧**：`zeoapi/gpt-6.2-sol` 判 `UNVERIFIABLE`，理由是「证据只说明 20 个器件均可核对、并列出核对字段；
空违规列表未提供实际比对结果，无法确认各器件的工程值和封装均与对应立创编号的库属性一致」。
另外 3 个模型判 `PASS`（= 引擎），理由都是「20 个器件均经运行时库核对
`Value` / `Supplier Footprint` / `Manufacturer Part`，未发现不一致」。

### 这条分歧指向的是证据粒度，不是引擎判定

我核对了求值器与实际证据，两边都如实写在这里：

- **引擎侧确实做了逐器件、逐字段比对**：`eval_lcsc_reselection`（`src/assertboard/evaluators.py`）
  对每个器件取工程属性与 `eda.lib_Device.getByLcscIds` 查回的库属性，归一化后逐字段比较；
  不一致产出一条违反项，`compared_fields == 0` 的器件进 `unverifiable_notes`。
  所以 `PASS` 的含义是「20 个器件都至少比中一个字段、且零差异」，**不是「没查」**。
  （该能力另有注入实验支撑：D01 / D02 上 `B1-27` 各多出一条预期命中。）
- **但写进报告、因而给到模型的证据只有一行摘要**：
  `运行时库核对：范围 20 个器件，可核对 20 个，字段 ['Value', 'Supplier Footprint', 'Manufacturer Part']；来源 archived（CLI 4.1.126）`，
  外加空的 `violations`。**逐器件的比对结果不在证据里。**
- 因此 `gpt-6.2-sol` 的异议**成立**：站在模型的角度，它无法从证据复核「零差异」这个结论，
  只能选择相信引擎摘要、或判不可判定——它选了后者。
  这正是「模型复核不替代取证」在 **PASS 项**上的具体表现：非 PASS 项的证据里至少有违反项明细可看，
  PASS 项的证据里只有「没查出问题」这一句。

### 这次抽样说明了什么、没说明什么

- **PASS 项交叉验证的瓶颈是证据粒度，不只是成本。** 要让 PASS 项的交叉验证真正有意义，
  需要把可比对的中间事实写进证据（例如每器件比中的字段数、差异计数）。
  **后续**：设计方在同日批准加细（「先做 A，B」），三轮加细与四次重跑的结果见**第四节之五**；
  第八节第 10 项已从「待决策」转为「已做 + 遗留」。
- 3/4 一致只说明：在「相信引擎摘要」这个前提下，模型与引擎结论相同；
  **一致不等于这条 PASS 被独立验证过**。
- 引擎判定没有被翻转，分歧按规则升级人工复核（1 条），退出码 1。
- **没有解决**：仍只抽了 1 条 PASS 项；案例 1 其余 37 条 PASS 项、案例 5 的 18 条 PASS 项未复核。
  （同日已扩大抽样到 6 条，见第四节之五的 B 部分。）

## 四之五、PASS 项证据加细与扩大抽样（2026-12-06，设计方批准「先做 A、B」）

### A：加细 `lcsc_reselection` / `runtime_lcsc_reselection` 的 PASS 证据

批准口径：加细**可复核的中间事实**，**不含属性原值**（原值在违反项里已经给出，PASS 时不堆进证据）。

**三轮加细，每一轮都由模型异议推动**——这是本节最重要的事实：加细不是为了「让模型改口」，
而是因为异议**成立**。`B1-27` 因此重跑了三次（v2 / v3 / v4），每次 4 次调用，全部归档、一次都没覆盖。

| 轮次 | 证据新增内容 | `B1-27` 重跑结果 |
|---|---|---|
| v1（已提交于 `e5429e8`） | 仅摘要：范围 / 可核对数 / 字段名 / 来源 | 3 一致 / 1 分歧：`gpt-6.2-sol` 判 `UNVERIFIABLE`（空违规列表未提供实际比对结果） |
| v2（`pass-sample/breath-led-b1-27-evidence-v2-counts/`） | + 比对字段合计、差异项数、每器件比中字段数区间、逐器件计数（≤30 器件） | 0 一致 / 1 分歧：`astra` + `sol` 判 `UNVERIFIABLE`——「6 个器件只比中了三个候选字段中的两个，证据未说明具体是哪两个」；`v4-pro` 判 `PASS` 却被矛盾检测器**误标** |
| v3（`pass-sample/breath-led-b1-27-evidence-v3-coverage/`） | + 按字段覆盖、逐器件未比中的字段名；并修掉检测器第三处误报 | 0 一致 / 1 分歧：3 个模型判 `UNVERIFIABLE`——「`Value` 只覆盖 14/20，`D1`/`J1`/`J2`/`U1`/`U2`/`U3` 未比中 `Value`」 |
| v4（现行，`pass-sample/breath-led-b1-27.*`） | + 区分「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」 | **1 一致 / 0 分歧 / 0 升级 / 退出码 0** |

**v3 → v4 的核实（本轮最重要的发现）**：v3 的异议是「6 个器件的 `Value` 未比中」。
核查 `cases/breath-led/runtime/evidence.json` 的库属性后确认：这 6 个器件是
`D1`（LED0603-R）、`J1`（TYPE-C-31-M-12）、`J2`（XH2.54-2P）、`U1`（LMC555CMX/NOPB）、`U2`（TP4056）等——
**库侧与工程侧都没有 `Value` 属性**（连接器 / IC / LED 本来就没有「值」）。
于是 v3 证据里写「未比中 `Value`」**本身不准确**：它读起来像「有 6 个器件漏核对」，
而事实是「这些器件没有该属性，无从比对」。v4 把两种情况分开写之后，四个模型的理由都明确引用了这一区分
（「其余 6 个在工程与库中均无该属性」）——**一致可追溯到证据，不是模型凑数**。

同一改动在案例 5 的 `PB-21` 上暴露得更明显：`Value` 只比中 **27/294**，
其余 **267 个器件两侧均无该属性**（256 颗 LED 等）。判定口径未变（见本节末尾）。

**必须说清的边界**：一致 ≠ 这条 `PASS` 被证明正确。四个模型复核的是「判定与证据是否自洽」，
它们看不到工程文件与编辑器。本轮真正被验证的是：**证据写得足够让独立第三方复核「零差异」这个结论**。

### 踩到并修掉的第三处检测器误报（必须留痕）

v2 重跑里 `deepseek-v4-pro` 判 `PASS`、理由「…合计 54 项比对差异为 0，**未发现**立创编号与实际值、封装**不一致**，支持断言成立」，
被 `PASS` 侧关键词「不一致」标为「理由与结论疑似矛盾」：`未发现` 离关键词 13 字，超出 6 字否定窗口。

修法（`src/assertboard/crosscheck.py`）：新增 `_is_negated_by_verb`——只认**否定动词短语**
（未发现 / 未见 / 未检出 / 未检测到 / 未观察到 / 未出现 / 未报告 / 没有发现 / 并未发现 / 没有出现 / 不存在 / 并无），
窗口 30 字，且**中间不得跨分句边界**（「未发现封装不一致，但阻值违反意图」里的「违反」仍须命中）。
**不是放宽规则**：没有否定动词时真实矛盾照样命中。新增 5 项测试（`tests/test_crosscheck_guard.py` 41 → 46，全绿）。

一致性核对（不产生新调用）：用新检测器重算 v3 记录，**仅 `v4-pro` 那一条标记消失**（1 处 DIFF，其余 SAME）。
v3 与 v4 两次运行都在修完检测器的代码下进行。

### B：扩大 PASS 项抽样（5 条 / 20 次调用）

| 案例 | ID | 断言 | 结果 |
|---|---|---|---|
| 1 | `B1-15c` | BOM 封装与网表封装一致（限定 18 个命名体系可比的器件） | **分歧**：`deepseek-flash` 与 `deepseek-v4-pro` 判 `UNVERIFIABLE`——「证据仅为一句『比对 18 个器件封装一致』，未给出 BOM 与网表两侧的封装实际取值，也无逐器件明细」；`astra` / `sol` 判 `PASS`。升级人工复核 1 条，引擎判定不翻转。<br>**同日已加细并重跑，转为 4/4 一致**，见第四节之六；加细前记录原样归档在 `pass-sample/breath-led-b1-15c-evidence-v1/` |
| 5 | `PB-9` | 原理图与 PCB 网表同源（豁免只放在 PCB 上的 U6） | 4/4 一致 |
| 5 | `PB-11` | 256 颗 LED 组成 8×32 矩阵，无缺无重 | 4/4 一致 |
| 5 | `PB-14` | PCB BOM 数量合计 = PCB 网表器件数（295） | 4/4 一致 |
| 5 | `PB-21` | 换值 / 换封装必须重新选型（294 器件） | 4/4 一致；理由明确引用 v4 证据（`Value` 27/294，其余 267 个两侧均无该属性） |

**B 最重要的产出**：`B1-15c` 复现了与 `B1-27` v1 **完全同型**的问题——`PASS` 项的证据只有一句结论性陈述。
这说明「PASS 项证据粒度不足」不是个别断言的问题，而是**一类系统性问题**：
断言 `PASS` 时不写中间事实，模型就只能相信摘要。
案例 5 的 `PB-9` / `PB-11` / `PB-14` 一致，说明这类**计数型**断言的证据（合计数 + 差异数 + 覆盖数）本身已足够可复核；
`PB-21` 则是在加细之后才一致。

### 本轮用量与边界

- 本轮真实调用 **32 次**（`B1-27` 三次重跑 12 + `B1-15c` 4 + 案例 5 四条 16），
  全部 `ok=true`、**0 不完整 / 0 失败 / 引擎判定零翻转**；合计 48,446 tokens。
  正式记录累计 **212 → 244** 次。
- `bom_footprint_match`（`B1-15c`）的证据当时**未加细**（属新的口径变更，需设计方拍板）——**同日已获批准并完成，见第四节之六**。
- 仍只抽了 6 条 `PASS` 项（案例 1 两条、案例 5 四条）；案例 1 其余 36 条、案例 5 其余 14 条未复核。
- **判定口径未变**：器件只要有 ≥1 个字段可比且零差异即 `PASS`。v4 只是把「两侧均无该属性」如实写进证据，
  **没有**把它改成 `UNVERIFIABLE`。是否要改成「值与封装都必须比中」是口径变更，未做（第八节第 12 项）。
  > 2026-12-16 补记：设计方已拍板改判为「声明字段必须两侧都比中一致，否则 `UNVERIFIABLE`」，
  > 案例 1 `B1-27` 与案例 5 `PB-21` 均由 PASS 变为 UNVERIFIABLE；本节记录的是改判前的历史运行。

## 四之六、`bom_footprint_match` 证据加细与 `B1-15c` 重跑（2026-12-06，设计方批准「要加细」）

### 这一类的口径与 A 有意不同

`lcsc_reselection` 加细时明确「**不含属性原值**」——那里的两侧属性值不是被比对的事实。
而 `bom_footprint_match` 的两侧封装取值**本身就是被比对的事实**：不写出来，复核者无从判断「一致」是否成立。
因此这一类逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」。

同时**必须写明比对口径**：只比尺寸码与 IC 封装族+引脚数，**不直接比完整字符串**。
否则复核者看到 `D1` 网表 `LED0603` vs BOM `LED0603-R-RD` 会误判为不一致——两侧完整封装名不同属正常。

### 证据结构（原摘要句逐字保留，其后追加）

`比对 18 个器件封装一致`（原句）→ `范围 N 个器件，可比对 M 个，一致 K 个，差异 D 项，无法比较 U 个`
→（有则）`BOM 缺位号 X 个（属 bom_netlist_match 职责，此处不判定）：…`
→ `比对口径：…`
→ `逐器件明细：R1 网表'0603'/BOM'R0603'→尺寸码 0603 一致；…`

超过 `_FOOTPRINT_DETAIL_LIMIT = 30` 个器件只给聚合（写「逐器件明细未附（… > 阈值 30）」）；
范围内没有器件时写「（无器件进入比对）」。`PASS` 与 `FAIL` 两条路径共用
`_bom_footprint_evidence_text`，`UNVERIFIABLE` 分支的 note 本来就含两侧取值，未改。

### 重跑结果（4 次调用）

| 项 | 加细前（`pass-sample/breath-led-b1-15c-evidence-v1/`） | 加细后（现行 `pass-sample/breath-led-b1-15c.*`） |
|---|---|---|
| 一致 / 分歧 / 升级 | 0 / **1** / 1 | **1 / 0 / 0** |
| 退出码 | 1 | 0 |
| 两个 deepseek 模型 | 判 `UNVERIFIABLE`（无两侧取值、无逐器件明细） | 判 `PASS`，理由直接引用逐器件明细与比对口径 |

四个模型置信度均为 high；`astra` / `sol` 还明确指出 `J1` / `J2` 不在本断言的比对范围内
（与 `params.designators` 限定的 18 个器件一致）。本轮 4 次调用全部 `ok=true`、
**0 不完整 / 0 失败 / 引擎判定零翻转**，合计 6,756 tokens；正式记录累计 **244 → 248** 次。

新增 7 项测试（`tests/test_bom_footprint.py` 18 → 25），全量 **679 → 686** 项全绿。

### 判定口径未变，但顺带暴露一处既有行为

`params.designators` 指向网表里不存在的位号时，`compared = 0` 却判 **PASS**（真空通过）。
加细后证据会如实写「范围 0 个器件 … 逐器件明细：（无器件进入比对）」，**判定未改**
（该行为由 `tests/test_bom_footprint.py::test_unknown_designator_is_ignored` 锁定）。
该历史行为已于后续回归中修正为 `UNVERIFIABLE`，见第八节第 13 项。

### 核对过、确认不需要重生成的东西

- 三个案例基线判定零翻转：案例 1 53 = 38 / 9 / 6、案例 3 35 = 32 / 0 / 3、案例 4 53 = 49 / 0 / 4
  （`B1-15c` / `C1-8c` / `D1-9c` 三条仍为 `PASS`，仅证据文本变长）。
- `docs/defect-injection*/result.json` 只记录 `fail_ids` / `detected` 等，**不含证据文本**，不受加细影响。
- `cases/breath-led/intent.md`、`cases/breath-led/assertions-amendments.md`、
  `docs/baselines/manual-pack/intent.md` 里引用的「比对 18 个器件封装一致」是证据**首句**，
  加细后逐字保留，引用仍准确。

## 四之七、现行基线全量 5 厂商复核（2026-12-16，`v5-5vendor/` + `pass-all-5vendor/`）

**口径**：对改判后的现行基线（案例 1 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE；案例 5 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE）做**全量**复核——非 PASS 项用 `--scope non-pass`，PASS 项用 `--ids` 列表。复核员固定 5 家：`deepseek/deepseek-chat`、`zeoapi/gpt-6.2-astra`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`；运行参数统一 `--workers 5 --max-tokens 8192 --timeout 240`。案例 1 用 `--blind` 真盲审；案例 5 是 `runtime_only` 案例没有本地工程文件，`--blind` 不可用，按既有约定走非盲审。

### 结果总表（全部为真实调用）

| 案例 | 复核范围 | 条数 | 一致 | 分歧 | 疑矛盾条目 | 升级人工复核 | 真实调用 | 失败/不完整 |
|---|---|---|---|---|---|---|---|---|
| `breath-led` | 非 PASS（9 FAIL + 7 UNV） | 16 | 11 | 5 | 0 | 5 | 80 | 0 / 0 |
| `breath-led` | 全部 PASS | 37 | 30 | 6 | 1 | 7 | 185 | 0 / 0 |
| `prompt-badge-4layer` | 非 PASS（2 FAIL + 2 UNV） | 4 | 3 | 1 | 0 | 1 | 20 | 0 / 0 |
| `prompt-badge-4layer` | 全部 PASS | 17 | 16 | 1 | 0 | 1 | 85 | 0 / 0 |
| **合计** | 两案例全部 74 条 | **74** | **60** | **13** | **1** | **14** | **370** | **0 / 0** |

合并两段后：案例 1 53/53 条全覆盖（41 一致 / 11 分歧 / 1 疑矛盾，12 升级），案例 5 21/21 条全覆盖（19 一致 / 2 分歧，2 升级）。引擎判定零翻转。

### 非 PASS 项（`v5-5vendor/`）

**案例 1（16 条，80 次调用，盲审）**

- 一致 11 条：`B1-3`、`B1-4a`、`B1-4b`、`B1-4c`、`B1-4d`、`B1-19`、`B1-26`（5/5 判 FAIL）；`B2-1`、`B2-2`、`B2-5`、`B3-8`（5/5 判 UNVERIFIABLE）。
- 分歧 5 条：
  | ID | 引擎 | 5 家结论 | 说明 |
  |---|---|---|---|
  | `B2-3`（振荡频率是否符合意图） | UNVERIFIABLE | 4 UNV + kimi-k3 FAIL | kimi 结论与理由自相矛盾，被标 `suspect_reviewers` |
  | `B2-6`（应补 RB 的修复建议） | UNVERIFIABLE | 3 PASS + 2 UNV | 模型对「manual_confirm 是否可给 PASS」理解不一 |
  | `B3-8`（电源线宽载流） | UNVERIFIABLE | 4 UNV + minimax-m4 PASS | 载流核算需人工 |
  | `B1-21`（topology_path：U2 缺 RB） | FAIL | 4 FAIL + deepseek-chat PASS | deepseek 理由写「被违反成立」却填 PASS，被标 `suspect_reviewers`（检测器已知边界） |
  | `B1-10`（原理图器件重叠） | FAIL | **5/5 UNVERIFIABLE** | 盲审摘要有意不含原理画画布包围盒坐标，模型无法复核运行时证据，判 UNV 属如实 |

**案例 5（4 条，20 次调用，非盲审）**：`PB-3` 5/5 FAIL、`PB-20` 5/5 UNVERIFIABLE、`PB-21` 5/5 UNVERIFIABLE（与改判后引擎一致）；`PB-18` 4 FAIL + deepseek-chat PASS（理由写「被违反…与证据一致」，被标 `suspect_reviewers`），引擎 FAIL。

### 全部 PASS 项（`pass-all-5vendor/`）

**案例 1（37 条，185 次调用，盲审）**：一致 30 条（5/5 PASS = 引擎）；分歧 6 条、疑矛盾 1 条：

| ID | 引擎 | 5 家结论 | 性质 |
|---|---|---|---|
| `B1-3b`（R8 2kΩ ≈ 580mA） | PASS | 4 PASS + minimax-m4 UNV | 盲审摘要不含数据手册，无法核公式；其余 4 家认 PASS |
| `B1-20`（U2 DC/TH 经 RB 相连） | PASS | **5/5 FAIL** | **真实断言缺陷**：参数只核对 U2.7 与 R4.1 同在 N2_DC，未检查 R4.2 是否接 N2_TH；模型从摘要看到 R4.2=VCC、N2_TH 无电阻，独立判 FAIL。见第八节第 14 项 |
| `B3-3`（几何重建铜连通） | PASS | 5/5 UNV | 摘要只有核对条数，未给逐网络连通结果 |
| `B3-4`（焊盘中心在板框内） | PASS | 5/5 UNV | 摘要未给逐焊盘坐标/边距 |
| `B3-5`（PCB 坐标 / CPL 一致） | PASS | 4 UNV + kimi-k3 PASS | 摘要未给旋转角逐项明细 |
| `B3-9`（PCB 解析完整性） | PASS | 1 PASS + 4 UNV | 摘要未给解析失败计数 / 日志（deepseek 从统计量推断 PASS） |
| `B1-15c`（BOM↔网表封装一致） | PASS | 5/5 PASS，但 kimi-k3 被标疑矛盾 | kimi 原话「无任一器件出现封装冲突」中的「冲突」被 PASS 侧启发式误触发；5/5 结论均 PASS，理由均引用逐器件明细 |

**案例 5（17 条，85 次调用，非盲审）**：一致 16 条（5/5 PASS）；分歧 1 条 `PB-16`：3 PASS + 2 UNVERIFIABLE（deepseek-chat、gpt-6.2-astra 认为摘要证据不足以确认），引擎 PASS。

### 检测器第 4 类误报修复（首轮结果原样归档于 `v5-5vendor-detector-fp/`）

首轮非 PASS 复核里 6 句真实模型理由被「理由与结论矛盾」启发式误报，全部是中文搭配/语境问题：

- `一致` 作副词：「一致记录」「四处一致显示」「三处均一致为」——新增 `_CONSISTENT_ADVERB_NEXT` 豁免；
- 「符合…用途」——新增 `_PURPOSE_FIT_NEXT` 豁免；
- 「被违反成立」——新增 `_VIOLATION_HOLDS_BEFORE` 豁免；
- 「与…缺陷一致」——`_VIOLATION_CONTEXT` 增补「缺陷」。

已在 `tests/test_crosscheck_guard.py` 新增 5 个回归测试（真实 6 句 + 反例，该文件 52 项通过），随后**重跑**得到 `v5-5vendor/` 正式记录；首轮结果不删，原样留作对照。

### 边界说明

- 5 家模型仍看不到工程文件（案例 1 只给脱敏摘要，案例 5 给运行时摘要），PASS 项分歧绝大多数是「摘要粒度不够 → 模型保守判 UNVERIFIABLE」，不是引擎判定错误；案例 5 非盲审同理。
- 本轮消耗：合计 370 次调用。所有正式记录累计调用次数见各目录 `.record.json`。
- 已知未修的两处启发式边界：`B1-21` / `PB-18` 的「理由写被违反却填 PASS」属真实矛盾（正确标记）；`B1-15c` 的「无…冲突」属误触发（见上表）。

## 四之八、v0.6 新 20 类断言盲审（2026-12-17，`v6-5vendor/`）

**口径**：`docs/crosscheck-runs/v6-5vendor/` 保存 v0.6 新增 20 类断言与 `dfm-prod-min` 全量断言的 5 厂商真盲审原始结果（`--blind --workers 5 --max-tokens 8192 --timeout 240`，提示词 `crosscheck-blind-prompt/1`，指纹 `9fe9a68021d5`）。

| 案例 | 复核范围 | 条数 | 一致 | 分歧 | 疑矛盾 | 升级 | 真实调用 | 失败/不完整 | 摘要指纹 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `dfm-prod-min` | 全量 54 条（51 PASS / 0 FAIL / 3 UNV） | 54 | 39 | 15 | 0 | 15 | 270 | 0 / 0 | `c46cf0e25daa6037` |
| `ldo-3v3-min` | `--ids D1-11` | 1 | 1 | 0 | 0 | 0 | 5 | 0 / 0 | `f857d40db6a04510` |
| **合计** | 新 20 类全覆盖 | **55** | **40** | **15** | **0** | **15** | **275** | **0 / 0** | — |

### `dfm-prod-min` 19 个新 kind（DFM-01..DFM-19）

| ID | 新断言 kind | 引擎 | 5 家结论 | 汇总 |
|---|---|---|---|---|
| `DFM-01` | `pcb_silkscreen_over_via` | PASS | 5 UNV | 分歧→人工 |
| `DFM-02` | `pins_common_net` | PASS | 5 PASS | 一致 |
| `DFM-03` | `netlist_designators_valid` | PASS | 5 PASS | 一致 |
| `DFM-04` | `pcb_pad_annular_ring` | PASS | 5 UNV | 分歧→人工 |
| `DFM-05` | `cpl_designator_unique` | PASS | 5 PASS | 一致 |
| `DFM-06` | `bom_supplier_part_present` | PASS | 5 PASS | 一致 |
| `DFM-07` | `pcb_net_group_length_match` | PASS | 5 UNV | 分歧→人工 |
| `DFM-08` | `pcb_mounting_holes_present` | PASS | 5 UNV | 分歧→人工 |
| `DFM-09` | `cpl_excludes_dnp` | PASS | 5 PASS | 一致 |
| `DFM-10` | `gerber_members_nonempty` | PASS | 5 UNV | 分歧→人工 |
| `DFM-11` | `component_value_parseable` | PASS | 5 PASS | 一致 |
| `DFM-12` | `pcb_via_pad_clearance` | PASS | 5 UNV | 分歧→人工 |
| `DFM-13` | `pcb_hole_to_hole_clearance` | PASS | 5 UNV | 分歧→人工 |
| `DFM-14` | `pcb_track_width_window` | PASS | 5 PASS | 一致 |
| `DFM-15` | `pcb_copper_net_sync` | PASS | 4 PASS + deepseek UNV | 分歧→人工 |
| `DFM-16` | `pcb_track_pad_clearance` | PASS | 5 UNV | 分歧→人工 |
| `DFM-17` | `component_attribute_present` | PASS | 5 PASS | 一致 |
| `DFM-18` | `pcb_board_outline_valid` | PASS | 2 PASS（kimi/gemini）+ 3 UNV | 分歧→人工 |
| `DFM-19` | `pcb_net_via_count_limit` | PASS | 5 PASS | 一致 |
| `D1-11` | `led_current_limit_resistor`（`ldo-3v3-min`） | PASS | 5 PASS | 一致 |

- **新 20 类结果**：19 条 DFM 新断言中 **9 条 5/5 一致 PASS**、10 条分歧升级；加上 `D1-11` 5/5 一致 PASS，新 20 类共 10 条直接一致、10 条分歧升级人工。`led_current_limit_resistor` 的 3V3→R1→LED_A→D1→GND 串联路径被 5 家全部准确复述并一致判 PASS。
- **54 条全量中另外 35 条旧断言**：29 条一致（含 `C2-3` 5/5 UNV、`C3-0` 5/5 UNV），6 条分歧：`C1-1`（4 PASS + minimax UNV）、`C2-4`/`C2-5`/`C2-8`（各 5 UNV），`C3-1`（4 UNV + gemini PASS）。
- **11 条 5/5 UNVERIFIABLE 的原因**：盲审摘要（`build_blind_digest`，7.6k 字符）包含网表、BOM/CPL 摘要、器件属性与部分生产文件计数，但**不包含**逐焊盘坐标/板框距离、逐段走线长度、安装孔焊盘明细、丝印与过孔几何、Gerber 压缩包逐条成员、PCB 解析失败计数等原始事实；模型按盲审硬规则「摘要缺失必须选 UNVERIFIABLE」保守拒判。这是摘要粒度边界，不应解读为引擎误判或模型否定断言；对应分歧全部自动升级人工复核。
- **判定口径未变**：引擎基线仍是 `dfm-prod-min` 54 = 51 PASS / 0 FAIL / 3 UNVERIFIABLE（`exit 0`），`ldo-3v3-min` 的 `D1-11` 为 PASS；模型票数不翻转任何引擎判定。

## 五、v1 → v2 对照：三个问题是否真的被修掉

v1 的三条分歧（原文见 [`prompt-v1/*.md`](prompt-v1/) 与本文件的 git 历史）
指向三个问题，其中两个是我方缺陷。v2 是修完后的复跑，逐条对照：

| 项 | v1（`crosscheck-prompt/1`） | v2（`crosscheck-prompt/2`） |
|---|---|---|
| 案例 1 断言数 | 47 | **49**（新增 `B1-4c` / `B1-4d`） |
| 案例 1 复核条数 | 11 | 13 |
| 案例 1 一致 / 分歧 | 9 / 2 | 11 / 2 |
| 案例 3 一致 / 分歧 | 2 / 1 | **3 / 0** |
| 理由与结论矛盾标记 | 无（矛盾靠人工发现） | 有，**真实命中 1 次** |
| 合计真实调用 | 56 | 64 |
| 调用失败 | 0 | 0 |

### 改进①：新增「PCB 实际封装 vs 设计意图」断言（`pcb_component_footprint`）

**v1 的问题**：`component_footprint` 判的是器件库属性 `Supplier Footprint`（库声明），
而板上真正用的封装由 PCB 器件记录的 `footprint_uuid` 指向的封装文档决定。
`gpt-6.2-sol` 对 `B1-4b` 提的异议成立——**当时确实没有板上封装的证据**。

**做法**：`load_pcb` 把每个 `FOOTPRINT` 文档的 `META.title`（回退 `ATTR` 的 `Footprint` / `Name`）
抽成 `PcbBoard.footprint_names`；新断言用 `footprint_uuid` 查到这个**板上实际封装名**，
再与设计意图按可比较 token（尺寸码 / IC 封装族+引脚数）比对。
取不到板上封装时返回 `UNVERIFIABLE`，**绝不用库属性顶替**（那正是它要修的口径问题）。
可选 `require_library_match` 额外检查板上封装与库属性是否一致。

**v2 实证**：

| 断言 | 取证口径 | 四个模型的结论 |
|---|---|---|
| `B1-4a` / `B1-4b` | 器件库属性（0402） | `B1-4a` 仍被两个模型判 UNVERIFIABLE；`B1-4b` 四个模型一致 FAIL |
| `B1-4c` / `B1-4d` | **PCB 板上封装**（`R0402`） | **四个模型一致 FAIL** |

即：模型提的异议是真的，而板上证据把它回答了——同一缺陷现在有库属性与板上封装两条独立证据，
且两条证据结论一致（都是 0402）。`B1-4a` 保留分歧是**正确行为**：那条断言本身确实只拿了库属性。

**测试**：`tests/test_pcb_footprint.py` 20 项（含"取不到板上封装不得用库属性顶替"）；
3 项变异检验全部被捕获（不抽封装名 / 用库属性顶替 / 去掉不一致判定）。

### 改进②：提示词去歧义 + 版本标识

**v1 的问题**：`SYSTEM_PROMPT` 写「独立复核一条断言的判定是否成立」，
「判定是否成立」既可读作「断言是否成立」，也可读作「引擎判定是否成立」。
`C2-3` 上 3/4 模型选了后者——理由都在说"引擎判为不可判定是合理的"，却填 `PASS`。

**做法**：v2 明确 `verdict` 是**复核员自己对断言的结论**，并写入真实反例；
新增 `PROMPT_VERSION` 与 `prompt_fingerprint()`，写进每份结果、报告与运行记录。

**v2 实证**：`C2-3` 由 v1 的「3/4 答 PASS」变为 **4/4 答 UNVERIFIABLE（与引擎一致）**，
案例 3 因此从 1 条分歧变为 0 分歧、退出码由 1 变为 0。

**测试**：`tests/test_crosscheck_guard.py` 中 7 项针对提示词版本与语义。

### 改进③：理由与结论疑似矛盾标记

**v1 的问题**：`B1-19` 上 `deepseek-flash` 的理由写「支持违反结论」却填 `PASS`，
而 `parse_review` 只校验 `verdict` 取值合法与 `reason` 非空，**发现不了**。

**做法**：`detect_reason_conflict(verdict, reason)` 做否定感知的关键词匹配
（`PASS` 的理由出现「违反 / 不符 / 证据不足 / 不可判定」等，或 `FAIL` 的理由出现「符合 / 成立 / 通过」等，
且关键词前 6 字内无否定词）。命中只**标记并升级人工复核**——不改引擎判定、不把该复核记为失败。
汇总同时给出 `suspect`（按 outcome）与 `suspect_flagged`（按条目）两个计数：
矛盾且分歧时 outcome 记为 `disputed`，只报 outcome 会低估矛盾数量。

**v2 实证**：`B1-19` 上 `deepseek-flash` **再次**给出自相矛盾的响应，这次被自动标记
（`conflict_hint = 违反`），无需人工从理由里读出来。

**测试**：`tests/test_crosscheck_guard.py` 共 34 项（含"否定语境不得误报"）；
4 项变异检验全部被捕获（否定检测失效 / 检测整体失效 / 命中不升级 / 命中把复核记为失败）。

## 六、这份记录能说明什么、不能说明什么

**能说明**：

- 交叉验证在真实环境可用：v2 的 64 次调用零失败，三条硬规则
  （不翻转判定 / 不完整即升级 / 复核员互不可见）在真实数据上成立。
- **改进是可验证的**：板上封装证据让 `B1-4c`/`B1-4d` 获得 4/4 一致；
  提示词修正让 `C2-3` 从 3/4 误答变为 4/4 一致；矛盾检测在真实运行中命中 1 次。
- 升级机制有效：v2 的 2 条分歧全部自动升级，引擎判定一条都没被改；
  v3 的 3 条分歧同样全部自动升级（含 1 条理由与结论自相矛盾的复核），引擎判定零翻转；
  v4 的 2 条分歧全部自动升级（含 `B1-10` 上 1 条自相矛盾的复核），案例 5 的 3 条 4/4 一致、零升级，引擎判定同样零翻转。

**不能说明**：

- **一致不等于正确**：一致项只说明四个模型与引擎判断相同，不构成「判定正确」的证明。
- **模型复核有方差**：同一断言在不同次运行里结论可能不同
  （`B1-4b` 在 v1 被判 UNVERIFIABLE、v2 两次运行里一次分歧一次一致；
  `B1-19` 在两次 v2 运行里一次一致、一次分歧且矛盾）。这正是"分歧只升级、不改判"的理由。
- 模型复核**不替代取证**：模型看不到工程文件，发现不了取证层盲区。
- **PASS 项只抽了 1 条**（`B1-27`，见第四节之四）：它暴露的是「PASS 项的证据只有摘要」这个粒度问题，
  而不是「PASS 项被系统复核过」。案例 1 其余 37 条、案例 5 的 18 条 PASS 项仍未复核。
- **矛盾检测是启发式**：关键词 + 否定窗口，不是语义理解。命中不等于模型一定答错，
  未命中也不保证自洽——它只保证"可疑的会被看见"。

## 七、过程性事实（如实记录）

1. **v2 首次跑案例 3 时用了默认 `max_tokens=2048`**，`deepseek-v4-pro` 在 `C2-3` 上
   因 `finish_reason='length'` 被截断而失败，该项按「不完整即升级」处理。
   随后改用 `--max-tokens 4096` 重跑，12 次调用全部成功。
   **提交的是 4096 的记录**；那次失败运行的文件已被覆盖，未保留。
2. **案例 1 在最终代码下重跑了一次**：因为汇总新增了 `suspect_flagged` 字段，
   为保证两份记录由同一版代码产出。上面第四节是这次重跑的结果。
3. **两次 v2 运行结论有波动**（见第六节），本文件只描述最终提交的那次，
   不挑选"更好看"的一次——被覆盖的那次同样如实写在过程性事实里。
4. **v3 跑了三次**：检测器误报（`v3-detector-fp/`，完整归档）、预算截断与超时（`v3-max2048/`）、
   放宽预算后的正式记录（`v3/`）。
   **第 2 次的归档不完整**：它与第 3 次写进了同一个目录，三个结果文件被第 3 次覆盖，
   只剩命令行输出（`v3-max2048/console.log`）。这是操作失误，如实记录、不补造文件。
   两次非正式运行分别是「检测器会误报」与「推理模型吃 token 预算」的实证。
5. **案例 5 跑了两次**：第 1 次暴露矛盾检测器的**第二处误报**（`FAIL` 侧「一致」被当成「与意图一致」），
   完整归档在 `prompt-badge-4layer-detector-fp/`；第 2 次是修完检测器后的正式记录（本目录根下的
   `prompt-badge-4layer.*`）。**两次都完整保留**，与 v3 第 2 次不同——这次没有覆盖。
6. **案例 1 v4 没有重跑第二遍**：修检测器后，写脚本用新检测器重算 v4 记录，**条目级标记零差异**，
   因此 v4 记录继续有效、不重复消耗额度（核对脚本是临时的，不入库）。
   **案例 5 则是真重跑**（12 次调用），因为它的那条记录确实会被新检测器改写。
7. **PASS 项抽样只跑了一次、只抽 1 条**（`--ids B1-27`，4 次调用）：结果 3 一致 / 1 分歧、退出码 1。
   **没有为了「让它看起来一致」而重跑或换模型**——分歧本身就是这次抽样的产出（证据粒度问题，见第四节之四）。
   归档在 `pass-sample/`，与正式记录分开存放，不与 `--scope non-pass` 的记录混在一起。
8. **设计方批准加细后，`B1-27` 又跑了三次**（v2 / v3 / v4，各 4 次调用，共 12 次）：
   每一轮加细都**先有模型异议、再改证据**，不是先改证据再去找一个「好看」的结果。
   三次运行全部完整归档（`evidence-v2-counts/`、`evidence-v3-coverage/`、现行目录），**一次都没覆盖**。
   v2 顺带暴露检测器第三处误报，已修（见第四节之五）。
9. **v4 的「一致」不是靠多跑几次挑出来的**：v3 的一致率为 0/4，v4 是 4/4，
   差别只来自一处**事实性修正**——把「未比中 `Value`」改成「两侧均无该属性（不适用）」。
   修正的依据是直接核查库属性（`cases/breath-led/runtime/evidence.json`），不是模型反馈。
10. **`B1-15c` 抽样得到 1 条分歧后没有再重跑**：它的证据加细属新口径变更，未获批准，本轮不做，
    分歧按规则升级人工复核（第八节第 11 项）。

## 八、仍未做 / 已知边界

| # | 事项 | 性质 |
|---|---|---|
| 1 | 案例 3 的 `pcb_component_footprint` 只断言 U1（`C2-9`）：意图只规定 U1 为 SOIC-8，未规定阻容封装 | 断言集**部分**覆盖；板上封装错误已由案例 3 的 `E06` 与案例 4 的 F08 / F24 验证检出能力 |
| 2 | ~~案例 1 的 `D02`（R8 库属性封装 0603→0402）仍完全未检出~~ **2026-12-05 已解决** | 当时是**断言集盲区**：意图未规定 R8 封装，也没有 BOM↔网表封装一致性断言。引擎**已有** `bom_footprint_match` 能力，但无意图依据不加断言。<br>后续：实测发现**跨来源矛盾本身不需要知道 R8 的设计封装**；设计方确认交付要求包含「BOM 中的封装必须与网表一致」后，案例 1 新增 `B1-15c`，D02 转为检出（注入实验 12/13 → 13/13，对照组零误报、零连带）。见 `cases/breath-led/assertions-amendments.md` 与验收表 D12。**本节记录未重跑**：`B1-15c` 在原始工程上是 PASS 项，不在 `--scope non-pass` 范围内 |
| 3 | 矛盾检测未做语义级判断 | 启发式边界，已在报告与本文档声明 |
| 4 | ~~未复核 PASS 项~~ **2026-12-16 已全量复核** | 早期只抽样 6 条；2026-12-16 用 5 厂商把案例 1 全部 37 条 PASS、案例 5 全部 17 条 PASS 都复核了一遍（`pass-all-5vendor/`，270 次调用，0 失败）。案例 1 30 一致 / 6 分歧 / 1 疑矛盾；案例 5 16 一致 / 1 分歧。与同日非 PASS 复核合并后两案例达 **53/53 + 21/21 = 100% 覆盖**，见第四节之七 |
| 5 | `pcb_component_footprint` 只在 2 层板、三个自建工程（案例 1 / 3 / 4）上验证过 | 与其余 PCB 断言相同的边界 |
| 6 | 案例 1 的 v2 记录（13 条）早于 `B1-26` | 已用 v3（14 条）覆盖案例 1 的现行状态；v2 记录保留作对照，**案例 3 / 4 仍以 v2 为准**（它们的非 PASS 项未变） |
| 7 | 案例 3 的复核记录早于案例 3 回补 `C2-9` | 该记录复核的是 3 条非 PASS 项（`C2-3` / `C3-0` / `C3-1`）；`C2-9` 为 PASS 项、不在 `--scope non-pass` 范围内，结论不受影响，故**未重跑** |
| 8 | ~~**案例 1 的 v3 记录（14 条）早于运行时取证断言 `B1-10` / `B1-27`**~~ **2026-12-06 已解决（两条都覆盖了）** | 2026-12-05 加入 `B1-10`（**FAIL**）后，案例 1 的非 PASS 项由 14 条变为 **15 条**（9 FAIL + 6 UNVERIFIABLE）。**`B1-10` 已用 v4 记录覆盖**（60 次调用，见第四节之三）；**`B1-27`（PASS 项）已用 `--ids` 抽样覆盖**（4 次调用，见第四节之四）。<br>另需注意：`B1-10` 的证据来自编辑器内运行时取证（`eda.sch_Document.checkComponentOverlaps`），而交叉验证的提示词只给模型「断言 + 意图来源 + 引擎证据」，模型看不到工程文件——它能复核「判定与证据是否一致」，复核不了画布几何本身。 |
| 9 | ~~**案例 5 的交叉验证只覆盖 3 条非 PASS 项**~~ **2026-12-16 已全量覆盖** | 案例 5 是外部工程、无法做缺陷注入对照实验，因此 PASS 项的漏检只能靠交叉验证守住边界。2026-12-16 已用 5 厂商把 21/21 条全部复核（非 PASS 4 条 + PASS 17 条，105 次调用，0 失败）：19 一致 / 2 分歧（`PB-18` 与 `PB-16`），无引擎翻转，见第四节之七 |
| 10 | ~~PASS 项的证据粒度是否要加细（待决策）~~ **2026-12-06 已做（三轮），遗留见第 11 / 12 项** | 已按「加细可复核的中间事实、不含属性原值」实现：`lcsc_reselection` 与 `runtime_lcsc_reselection` 共用 `_reselection_evidence_text`，证据含比对字段合计、差异项数、每器件比中字段数区间、按字段覆盖、「两侧均无该属性（不适用）」与「仅单侧有该属性（无法比对）」两类计数，≤30 器件时附逐器件明细。新增 12 项测试，全量 662 → **679** 项全绿。<br>**加细过程中发现的事实**：案例 5 的 `PB-21` 里 `Value` 只比中 27/294，其余 267 个器件两侧均无该属性——`PASS` 的覆盖面比摘要给人的印象窄，已如实写进证据 |
| 11 | ~~`bom_footprint_match`（`B1-15c`）的 PASS 证据未加细（待决策）~~ **2026-12-06 已做并重跑** | 第四节之五的 B 抽样里 `B1-15c` 只有「比对 18 个器件封装一致」一句，两个 deepseek 模型因此判 `UNVERIFIABLE`（无两侧取值、无逐器件明细），与 `B1-27` v1 **完全同型**。设计方批准加细后：这一类的两侧封装取值**本身就是被比对的事实**，因此逐器件给出「网表值 / BOM 值 / 可比较 token」，并写明「只比尺寸码与 IC 封装族+引脚数、不直接比完整字符串」的比对口径（否则复核者会把 `LED0603` vs `LED0603-R-RD` 误判为不一致）。重跑 **1 一致 / 0 分歧 / 0 升级 / 退出码 0**，见第四节之六。新增 7 项测试，全量 679 → **686** 项全绿 |
| 12 | ~~**「两侧均无该属性」时是否应判 `UNVERIFIABLE`（待决策）**~~ **2026-12-16 设计方拍板改判** | 新口径：`lcsc_reselection` 与 `runtime_lcsc_reselection` 的**声明字段必须在工程与系统库两侧都比中一致**；「两侧均无」与「仅单侧有」都算未能比对，无确定差异时判 `UNVERIFIABLE`（原因 `note` 列出具体器件与字段；有确定差异仍优先判 `FAIL`；可用 `params.fields` 限定到可比对的字段）。改判后案例 1 `B1-27`（6 个器件无 `Value`）与案例 5 `PB-21`（267 个器件无 `Value`）均由 `PASS` 变为 `UNVERIFIABLE`：案例 1 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE，案例 5 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE；证据文本中「两侧均无该属性（不适用）」改为「（无法比对）」。归档的交叉验证记录（复核的是当时的 PASS 判定与证据）保留原样不改，作为历史记录。<br>改判前口径：器件只要 ≥1 个字段可比且零差异即 `PASS` |
| 13 | **空范围和未命中的位号已改判 `UNVERIFIABLE`** | 实际完成至少一项比对才允许通过。显式填写的位号只要有一项不存在，就在结果里写明缺失位号并进入人工确认。确定的封装不一致仍优先报 `FAIL`。覆盖空列表、未知位号、混合位号及放行但没有任何可比项的测试均通过。 |
| 14 | **`B1-20` 描述与参数不符（2026-12-16 全量复核发现，待设计方决定是否修）** | `B1-20`（`net_connectivity`）描述写「U2 的 DC（7 脚）与 TH（6 脚）必须经定时电阻 RB 相连」，`params` 实际只核对 `U2.7 → N2_DC` 与 `R4.1 → N2_DC`——两条在原工程里本来就成立，因此引擎判 PASS；5 厂商盲审从摘要里看到 `R4.2=VCC`、`N2_TH` 只有 `C5.1/U2.2/U2.6`，**5/5 独立判 FAIL**。该断言是案例 1 早期为「U2 缺 RB」补入的，后来已有精确的 `B1-21 topology_path` 覆盖同一意图。本轮未改断言集：改/删会牵动 53 条基线计数、注入实验的 13/13 统计与全部快照文档，需设计方拍板（候选：① 删除 `B1-20`（与 `B1-21` 重复）；② 改参数为核对 `R4.1=N2_DC` 且 `R4.2=N2_TH`，引擎将转 FAIL；③ 仅把描述改成参数实际检查的内容） |
| 15 | **`B1-15c` 疑矛盾标记属启发式误触发（2026-12-16 全量复核发现，未改检测器）** | `pass-all-5vendor/` 中 `B1-15c` 被记为 `suspect`（5/5 均 PASS）：`kimi-k3` 理由末句「无任一器件出现封装**冲突**」里的「冲突」被 PASS 侧矛盾词命中。属否定语境未豁免，结论与引擎一致、不影响判定；同批 `B1-21`（deepseek-chat 理由写「被违反成立」却填 PASS）与 `PB-18` 的 `suspect_reviewers` 是真实自相矛盾，标记正确 |

## 九、复现方式

```bash
# 1. 复现预期基线（不花钱）：引擎判定
PYTHONPATH=src python -m assertboard run cases/breath-led

# 2. 复现交叉验证的判定逻辑（不花钱）：用夹具模式
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer zeoapi/gpt-6.2-astra --reviewer deepseek/deepseek-flash \
    --responses <夹具.json> --json out.json --md out.md
# 夹具模式报告带 mode=fixture，不得当作模型运行记录

# 3. 复现矛盾检测与提示词版本（不花钱）
python -m unittest tests.test_crosscheck_guard tests.test_pcb_footprint

# 4. 真实复跑（消耗 API 额度）：见第二节命令
```

## 十、文件清单

| 文件 | 内容 |
|---|---|
| `breath-led.json` / `breath-led.md` | 案例 1 v2 交叉验证结果与可读报告（13 条） |
| `breath-led.record.json` | 案例 1 v2 模型调用记录（52 次，含模型名、耗时、token 用量、矛盾标记） |
| `i2c-pullup-min.json` / `i2c-pullup-min.md` | 案例 3 v2 交叉验证结果与可读报告（3 条） |
| `i2c-pullup-min.record.json` | 案例 3 v2 模型调用记录（12 次） |
| `ldo-3v3-min.json` / `ldo-3v3-min.md` | 案例 4 v2 交叉验证结果与可读报告（4 条，`max_tokens=8192`） |
| `ldo-3v3-min.record.json` | 案例 4 v2 模型调用记录（16 次，含模型名、耗时、token 用量） |
| `v3/` | **案例 1 v3 正式记录**（14 条 / 56 次调用 / 0 失败 / 0 不完整，`--max-tokens 8192 --timeout 240`） |
| `v4/` | **案例 1 v4 正式记录（案例 1 的现行状态）**：15 条 / **60 次调用** / 13 一致 / 2 分歧 / 1 含矛盾条目 / 0 失败 / 0 不完整，`--max-tokens 8192 --timeout 240`；首次覆盖 `B1-10` |
| `prompt-badge-4layer.json` / `.md` | **案例 5 正式记录**：3 条 / **12 次调用** / 3 一致 / 0 分歧 / 0 疑似矛盾 / 0 失败 / 0 不完整（修完检测器后的重跑） |
| `prompt-badge-4layer.record.json` | 案例 5 模型调用记录（12 次，含模型名、耗时、token 用量） |
| `prompt-badge-4layer-detector-fp/` | **案例 5 第 1 次运行归档**：3 条 4/4 与引擎一致，但 `PB-18` 上 `deepseek-flash` 被矛盾检测器**误标**（「取证数据与违反项一致」的「一致」），已修检测器后重跑；原样保留 |
| `pass-sample/breath-led-b1-27.json` / `.md` | **PASS 项抽样记录（现行，v4 证据）**：`--ids B1-27`，`scope=ids`；1 条 / 4 次调用 / **1 一致 / 0 分歧 / 0 升级** / 引擎判定不翻转 / 退出码 0 |
| `pass-sample/breath-led-b1-27.record.json` | 上述抽样的模型调用记录（4 次，含模型名、耗时、token 用量） |
| `pass-sample/breath-led-b1-27-evidence-v1/` | **加细前的首次 PASS 抽样**（已提交于 `e5429e8`）：证据只有摘要；3 一致 / 1 分歧（`gpt-6.2-sol` 判 `UNVERIFIABLE`） |
| `pass-sample/breath-led-b1-27-evidence-v2-counts/` | **第 1 轮加细（计数）后的重跑**：0 一致 / 1 分歧；两个模型指出「6 个器件只比中 2 个字段，未说明是哪两个」；`v4-pro` 被检测器误标（第三处误报的来源） |
| `pass-sample/breath-led-b1-27-evidence-v3-coverage/` | **第 2 轮加细（按字段覆盖 + 未比中字段名）后的重跑**：0 一致 / 1 分歧；3 个模型指出「`Value` 只覆盖 14/20」。核查后确认这 6 个器件两侧均无 `Value` 属性 |
| `pass-sample/breath-led-b1-15c.json` / `.md` / `.record.json` | **加细后的 `B1-15c` 重跑（现行）**：1 条 / 4 次调用 / **1 一致 / 0 分歧 / 0 升级 / 退出码 0**；四个模型理由均引用逐器件明细与比对口径；引擎判定不翻转 |
| `pass-sample/breath-led-b1-15c-evidence-v1/` | **加细前的 `B1-15c` 抽样归档**：1 条 / 4 次调用 / 0 一致 / **1 分歧 / 1 升级**（两个 deepseek 模型判 `UNVERIFIABLE`：证据只有一句结论）；原样保留 |
| `pass-sample/prompt-badge-4layer-pass-sample.json` / `.md` / `.record.json` | **B 抽样（案例 5 四条 PASS 项）**：`PB-9` / `PB-11` / `PB-14` / `PB-21`；4 条 / 16 次调用 / **4 一致 / 0 分歧 / 0 升级** |
| `v3-detector-fp/` | **v3 第 1 次运行归档**：4/4 一致但 2 条被矛盾检测器**误标**（「通过」作「经由」/「通路」），已修检测器后重跑 |
| `v3-max2048/` | **v3 第 2 次运行归档（不完整）**：`max_tokens=2048` 下 2 条 incomplete（推理预算截断 + 超时）；结果文件被第 3 次运行覆盖，只留 `console.log` 与说明 `README.md` |
| `ldo-3v3-min-max4096/` | **被截断的首次尝试归档**（16 次调用、1 条 incomplete），不计入正式记录 |
| `v5-5vendor/` | **2026-12-16 现行非 PASS 项 5 厂商复核**：案例 1 16 条（11 一致 / 5 分歧 / 80 次调用 / 盲审）、案例 5 4 条（3 一致 / 1 分歧 / 20 次调用 / 非盲审），0 失败 |
| `v5-5vendor-detector-fp/` | 上述首轮运行归档：6 句真实模型理由被矛盾检测器误报（第 4 类误报），已修检测器后重跑，原样保留 |
| `pass-all-5vendor/` | **2026-12-16 现行全部 PASS 项 5 厂商复核**：案例 1 37 条（30 一致 / 6 分歧 / 1 疑矛盾 / 185 次调用 / 盲审）、案例 5 17 条（16 一致 / 1 分歧 / 85 次调用 / 非盲审），0 失败；发现 `B1-20` 断言缺陷（见第八节第 14 项） |
| `blind-4vendor-breath-led/` | **4 厂商真盲审归档**：`deepseek-chat` / `gpt-6.2-astra` / `minimax-m4` / `kimi-k3`（20/20 零失败） |
| `blind-5vendor-breath-led/` | **5 厂商并行真盲审归档**：加入 `gemini-4-neon`（25/25 零失败，多线程并发 42s 完成，8.0× 加速） |
| `prompt-v1/` | **v1 归档**：`breath-led.*`（11 条 / 44 次）与 `i2c-pullup-min.*`（3 条 / 12 次），提示词 v1 |

## 十一、安全说明

- 运行记录中**不含 API key**：密钥仅通过环境变量传入，已对本目录（含 `prompt-v1/`）全部文件扫描确认无 `sk-` 开头密钥串。
- 本次使用的两个密钥曾出现在对话记录中，**建议赛后轮换**（与 `docs/model-runs/README.md` 的处理一致）。
- 仓库 `.gitignore` 已补 `.env` / `.env.*` / `*.key` 作为防御性规则；密钥实际存放在仓库之外。
