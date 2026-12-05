# 多模型交叉验证运行记录（真实调用）

`#嘉立创EDA AI生态热身赛`

> 赛事要求：使用模型的作品须提供**可复现的运行记录**，至少验证一家厂商；
> 每家通过验证的厂商须注明**模型名称及版本**，并附**测试样例、预期结果、运行命令**。
> 本目录下的记录全部来自真实调用（`mode: live`），无夹具、无模拟响应。

## 一、接入信息（2 家厂商 / 4 个模型）

| 厂商 | 端点 | 协议 | 模型 | 备注 |
|---|---|---|---|---|
| zeoapi | `https://www.zeoapi.com/v1/chat/completions` | OpenAI 兼容 | `gpt-6.2-astra` | 服务端回报模型名 `gpt-6.2-astra` |
| zeoapi | 同上 | OpenAI 兼容 | `gpt-6.2-sol` | 服务端回报模型名 `gpt-6.2-sol` |
| DeepSeek | `https://api.deepseek.com/v1/chat/completions` | OpenAI 兼容 | `deepseek-flash`（V4.1-Flash） | 服务端回报模型名 `deepseek-flash` |
| DeepSeek | 同上 | OpenAI 兼容 | `deepseek-v4-pro`（V4-Pro） | 服务端回报模型名 `deepseek-v4-pro` |

- 接入方式：标准库 `urllib`，零第三方依赖（`src/assertboard/llm/provider.py`）。
- 复核参数：`temperature=0.0`、`max_tokens=4096`、`timeout=300s`。
- **模型版本以服务端回报的 `model` 字段为准**，记录在 `*.record.json` 的每次调用里。
- 复核员互相不可见：每个模型只看到断言、意图来源与引擎证据（`build_messages` 不含其他复核员结论）。

## 二、运行命令

```bash
export ZEOAPI_API_KEY="<key>"
export DEEPSEEK_API_KEY="<key>"
export PYTHONPATH=src

# 案例 1（11 条非 PASS 项 × 4 复核员 = 44 次调用）
python -m assertboard crosscheck cases/breath-led \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --scope non-pass \
    --json docs/crosscheck-runs/breath-led.json \
    --md   docs/crosscheck-runs/breath-led.md \
    --record docs/crosscheck-runs/breath-led.record.json \
    --timeout 300 --max-tokens 4096

# 案例 3（3 条非 PASS 项 × 4 复核员 = 12 次调用）
python -m assertboard crosscheck cases/i2c-pullup-min \
    --reviewer zeoapi/gpt-6.2-astra --reviewer zeoapi/gpt-6.2-sol \
    --reviewer deepseek/deepseek-flash --reviewer deepseek/deepseek-v4-pro \
    --scope non-pass \
    --json docs/crosscheck-runs/i2c-pullup-min.json \
    --md   docs/crosscheck-runs/i2c-pullup-min.md \
    --record docs/crosscheck-runs/i2c-pullup-min.record.json \
    --timeout 300 --max-tokens 4096
```

**退出码**：`1` 表示存在升级为人工复核的项（本次两个案例都是 `1`），符合设计——
分歧不自动改判，只触发人工复核。

## 三、测试样例与预期结果

**测试样例**：`cases/breath-led` 与 `cases/i2c-pullup-min` 的**全部非 PASS 判定**
（`--scope non-pass`）。只复核非 PASS 项是刻意的：模型看不到工程文件，
很难仅凭证据发现「漏检」，而调用成本与条数成正比。

**预期结果**（可复现，不依赖模型）：

| 项 | 预期 |
|---|---|
| 引擎判定 | **不被模型结论翻转**（`engine_verdict` 恒等于 `assertboard run` 的判定） |
| 复核范围 | 案例 1 共 11 条（5 FAIL + 6 UNVERIFIABLE）；案例 3 共 3 条（3 UNVERIFIABLE） |
| 失败处理 | 任一复核员失败即该项 `incomplete`，不得计入一致 |
| 一致项 | 6 条 `UNVERIFIABLE`（B2-1/2/3/5/6、B3-8）与 4 条 `FAIL`（B1-3、B1-4a、B1-21 等）预期一致 |

**先跑引擎即可复现预期基线**（不消耗 API 额度）：

```bash
PYTHONPATH=src python -m assertboard run cases/breath-led
PYTHONPATH=src python -m assertboard run cases/i2c-pullup-min
```

## 四、实测结果

**合计 56 次真实调用，56 次成功，0 次失败、0 次响应不合法。**

| 案例 | 复核条数 | 一致 | 分歧 | 不完整 | 全部失败 | 升级人工复核 | 真实调用 |
|---|---|---|---|---|---|---|---|
| `breath-led` | 11 | 9 | 2 | 0 | 0 | **2** | 44 |
| `i2c-pullup-min` | 3 | 2 | 1 | 0 | 0 | **1** | 12 |

按复核员统计（成功数 / 调用数 / 总耗时 / completion tokens）：

| 复核员 | 案例 1 | 案例 3 |
|---|---|---|
| `deepseek/deepseek-flash` | 11/11 · 20.7 s · 3,303 | 3/3 · 4.8 s · 797 |
| `deepseek/deepseek-v4-pro` | 11/11 · 71.3 s · 4,632 | 3/3 · 45.1 s · 3,143 |
| `zeoapi/gpt-6.2-astra` | 11/11 · 110.9 s · 995 | 3/3 · 38.8 s · 497 |
| `zeoapi/gpt-6.2-sol` | 11/11 · 99.3 s · 996 | 3/3 · 38.1 s · 363 |

**一致项（11 条）**：案例 1 的 B1-3、B1-4a、B1-21（FAIL）与 B2-1、B2-2、B2-3、B2-5、B2-6、B3-8（UNVERIFIABLE）；
案例 3 的 C3-0、C3-1（UNVERIFIABLE）。四个模型结论完全相同。

## 五、三条分歧——本次运行最有价值的产出

分歧**没有**改变任何引擎判定，但暴露了三个真实问题。逐条如实记录：

### 分歧 1：`B1-4b`（R7 封装意图 0603 / 实际 0402）——**取证口径问题**

| 复核员 | 结论 |
|---|---|
| `gpt-6.2-astra` / `deepseek-flash` / `deepseek-v4-pro` | FAIL（= 引擎） |
| `gpt-6.2-sol` | **UNVERIFIABLE**（≠ 引擎） |

sol 的理由：证据只显示 R7 的**供应商封装属性**为 0402，**未显示其在 PCB 中实际分配的封装**，
两者差异不足以确认 PCB 封装违规。

**这个异议成立。** `component_footprint` 断言判定依据是器件库属性（`Supplier Footprint`），
而 `.epcb2` 的 `COMPONENT` 记录里**确实存有 `footprint_uuid`**——即「PCB 实际用了哪个封装」是可取证的，
但目前没有断言去比对它。

**处置**：引擎判定保持 FAIL 不变；**新增「PCB 实际封装 vs 设计意图」断言**列入待办（见第七节）。

### 分歧 2：`B1-19`（N2_TH 成员数 ≥ 4）——**模型结论与理由自相矛盾**

| 复核员 | 结论 |
|---|---|
| `gpt-6.2-astra` / `gpt-6.2-sol` / `deepseek-v4-pro` | FAIL（= 引擎） |
| `deepseek-flash` | **PASS**（≠ 引擎） |

`deepseek-flash` 给出的理由原文是「证据显示实际仅 3 个成员…**支持『N2_TH 缺 RB、网络成员不足』**」，
却把 `verdict` 填成 `PASS`。**结论与自己的理由相互矛盾。**

**这说明**：`parse_review` 只能校验 `verdict` 取值合法与 `reason` 非空，
**无法发现「理由与结论不一致」**。这类响应必须靠人工复核兜住——升级机制本次确实兜住了。

**处置**：报告模板已把分歧项完整列出；**「理由与结论一致性」检查**列入待办。

### 分歧 3：`C2-3`（GND 靠铺铜连通 → 应判不可判定）——**我的提示词有语义歧义**

| 复核员 | 结论 |
|---|---|
| `gpt-6.2-astra` / `gpt-6.2-sol` / `deepseek-flash` | **PASS**（≠ 引擎） |
| `deepseek-v4-pro` | UNVERIFIABLE（= 引擎） |

三个模型的**理由都在说**「引擎判为不可判定是符合断言要求的」，却把 `verdict` 填成 `PASS`。
它们回答的是「**引擎这样判对不对**」，而我要求的是「**这条断言本身是否成立**」。

**根因在我的提示词**：`SYSTEM_PROMPT` 写的是「独立复核一条断言的判定是否成立」，
「判定是否成立」既可读作「断言是否成立」，也可读作「引擎判定是否成立」。
3/4 的模型选了后者——**这是提示词设计缺陷，不是模型能力问题**。

**处置**：修正提示词，明确 `verdict` 指的是**断言本身是否成立**（不是引擎判定是否合理），并补反例；
同时给运行记录加**提示词版本标识**，避免新旧记录混用。列入待办（见第七节）。

## 六、这份记录能说明什么、不能说明什么

**能说明**：

- 交叉验证在真实环境可用：56 次调用零失败，三条硬规则（不翻转判定 / 不完整即升级 / 复核员互不可见）在真实数据上成立。
- 升级机制有效：三条分歧全部被自动挑出并升级人工复核，引擎判定一条都没被改。
- 模型复核能发现**取证口径与提示词层面的问题**——这三条分歧里，有两条指向我方实现，而非模型。

**不能说明**：

- **一致不等于正确**：11 条一致项只说明四个模型与引擎判断相同，不构成「判定正确」的证明。
- 模型复核**不替代取证**：模型看不到工程文件，发现不了取证层盲区。
- 本次只复核了**非 PASS 项**，未覆盖 PASS 项的漏检。

## 七、待办（由本次真实运行产生）

| # | 待办 | 来源 |
|---|---|---|
| 1 | 新增「PCB 实际封装（`footprint_uuid`）vs 设计意图」断言 | 分歧 1 |
| 2 | 修正 `crosscheck` 提示词语义歧义，并给运行记录加提示词版本标识 | 分歧 3 |
| 3 | 增加「理由与结论疑似矛盾」的标记（至少在报告中提示人工核对） | 分歧 2 |

## 八、复现方式

```bash
# 1. 复现预期基线（不花钱）：引擎判定
PYTHONPATH=src python -m assertboard run cases/breath-led

# 2. 复现交叉验证的判定逻辑（不花钱）：用夹具模式
PYTHONPATH=src python -m assertboard crosscheck cases/breath-led \
    --reviewer zeoapi/gpt-6.2-astra --reviewer deepseek/deepseek-flash \
    --responses <夹具.json> --json out.json --md out.md
# 夹具模式报告带 mode=fixture，不得当作模型运行记录

# 3. 真实复跑（消耗 API 额度）：见第二节命令
```

## 九、文件清单

| 文件 | 内容 |
|---|---|
| `breath-led.json` / `breath-led.md` | 案例 1 交叉验证结果与可读报告（11 条） |
| `breath-led.record.json` | 案例 1 模型调用记录（44 次，含模型名、耗时、token 用量） |
| `i2c-pullup-min.json` / `i2c-pullup-min.md` | 案例 3 交叉验证结果与可读报告（3 条） |
| `i2c-pullup-min.record.json` | 案例 3 模型调用记录（12 次） |

## 十、安全说明

- 运行记录中**不含 API key**：密钥仅通过环境变量传入，已对本目录全部文件扫描确认无 `sk-` 开头密钥串。
- 本次使用的两个密钥曾出现在对话记录中，**建议赛后轮换**（与 `docs/model-runs/README.md` 的处理一致）。
- 仓库 `.gitignore` 已补 `.env` / `.env.*` / `*.key` 作为防御性规则；密钥实际存放在仓库之外。
