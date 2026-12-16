# 模型运行记录

`#嘉立创EDA AI生态热身赛`

> 赛事要求：AI Agent 赛道须接入模型，并记录**厂商、模型名称与版本、测试样例、预期结果、运行命令**。
> 本目录下的记录全部来自**真实调用**，无任何模拟响应或预设结果。

## 零、最新实测汇总：5 家厂商 / 6 模型全线 13/13 与 8 层高速板零 ERROR 生成

在保留下文早期 v1（2 厂商 / 4 模型发现「单模型盲区」）完整基线记录的基础上，Agent 升级**工程摘要注入 + 意图驱动 120 类 kind 路由 + B1–B10 静态盲区自审 + 零定义 ERROR dry-run 闭环**后，已在 **5 家厂商**完成实测：

### 0.1 模型厂商兼容矩阵（16 家零依赖预置兼容，5 家 / 7 模型真机实测留痕）

`src/assertboard/llm/provider.py` 仅用 Python 标准库 `urllib` 预置 **16 家主流 OpenAI 兼容厂商**（含本地免 API Key 的 `ollama`，并通过 `ASSERTBOARD_LLM_BASE_URL_<PROVIDER>` 支持任意自建/代理网关，更换或并跑多家厂商无需修改编排代码）：

- **已真机实测留痕（5 家厂商 / 7 个模型）**：
  - `zeoapi`（`gpt-6.2-astra`、`gpt-6.2-sol`）
  - `deepseek`（`deepseek-flash`、`deepseek-v4-pro`、`deepseek-chat`、`deepseek-reasoner` —— 低成本模型跨双/六/八层累计检出 **30/31**，单次耗时 9–13 s）
  - `minimax`（`minimax-m4`）
  - `moonshot`（`kimi-k3`）
  - `gemini`（`gemini-4-neon`）
- **已注册统一兼容并通过 16 厂商单元测试矩阵验证（`tests/test_provider_matrix.py`）**：
  - `openai`、`anthropic`、`dashscope`（通义千问）、`zhipu`（智谱 GLM）、`volcengine`（字节豆包/火山方舟）、`hunyuan`（腾讯混元）、`stepfun`（阶跃星辰）、`siliconflow`（硅基流动）、`openrouter`、`xai`（Grok）、`ollama`（本地免 Key 开源模型）。

| 厂商 | 协议 | 已实测模型 | 备注 |
|---|---|---|---|
| zeoapi | OpenAI 兼容 | `gpt-6.2-astra`、`gpt-6.2-sol` | v1 基线 + v2 防盲区复测 |
| DeepSeek | OpenAI 兼容 | `deepseek-flash`、`deepseek-v4-pro`、`deepseek-chat`、`deepseek-reasoner` | 低成本模型跨双/六/八层 30/31 |
| MiniMax | OpenAI 兼容 | `minimax-m4` | `breath-led` + 6 层 + 8 层实测 |
| Moonshot | OpenAI 兼容 | `kimi-k3` | `breath-led` + 6 层 + 8 层 + 5 厂商盲审 |
| Gemini | OpenAI 兼容 | `gemini-4-neon` | `breath-led` + 6 层 + 8 层 + 5 厂商盲审 |

### 0.2 `cases/breath-led` 防盲区 v2 量化对照（5 家厂商 / 6 模型全线 13/13）

> 完整量化数据见 [`breath-led-anti-blindspot/quality.md`](breath-led-anti-blindspot/quality.md) 与 [`quality.json`](breath-led-anti-blindspot/quality.json)。

| 模型（厂商） | 断言数 | 基线 FAIL | 注入检出（非 PCB + PCB） | U2 缺 RB | 0 定义 ERROR |
|---|---:|---:|---|---|---|
| 手写断言集（参考基准） | 53 | 9 | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |
| `gemini-4-neon`（Gemini） | 50 | **9（精确一致）** | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |
| `minimax-m4`（MiniMax） | 54 | **9（精确一致）** | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |
| `kimi-k3`（Moonshot） | 60 | **9（精确一致）** | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |
| `gpt-6.2-sol`（zeoapi） | 58 | 9 | **13 / 13**（9/9 + 4/4） | ✅ | 4 项参数 ERROR（促使引入 dry-run 闭环） |
| `deepseek-chat`（DeepSeek） | 45 | 10 | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |
| `deepseek-reasoner`（DeepSeek） | 51 | 8 | **13 / 13**（9/9 + 4/4） | ✅ | ✅ |

### 0.3 跨板型 4 厂商高速多层板实测（6 层 + 8 层高速板量化对照）

> 全部 8 份多层板断言集均在升级后的 Agent（意图驱动 120 类路由 + B1–B10 盲区自审 + 零定义 ERROR dry-run 闭环）下真实调用生成，**参数/定义级 `ERROR` 全部为 0**（`gemini-4-neon` 试跑报告中的 2 项 `ERROR` 均属本工程未导出可选 BOM/坐标文件的预期豁免，详见各自 `quality.md`）。

#### 6 层高速盲埋孔板 `cases/six-layer-hs`（8 种注入缺陷）

完整量化报表见 [`six-layer-hs/quality.md`](six-layer-hs/quality.md) 与 [`six-layer-hs/quality.json`](six-layer-hs/quality.json)。

| 模型（厂商） | 断言数 | 通过尝试 | 基线 FAIL | 注入检出 | 检出率 | 参数定义 ERROR |
|---|---:|---|---:|---|---|---:|
| 手写断言集（参考基准） | 24 | — | 0 | **8 / 8** | **100.0%** | 0 |
| `gemini-4-neon`（Gemini） | 39 | 第 1 次（47.0 s） | 3 | **8 / 8** | **100.0%** | 0 |
| `kimi-k3`（Moonshot） | 40 | 第 1 次（96.5 s） | 1 | **8 / 8** | **100.0%** | 0 |
| `deepseek-chat`（DeepSeek） | 35 | 第 1 次（9.3 s） | 2 | **8 / 8** | **100.0%** | 0 |
| `minimax-m4`（MiniMax） | 39 | 第 2 次（55.2 s） | 5 | **7 / 8**（漏 S05） | **87.5%** | 0 |

#### 8 层高速弧线蛇形/3W/过孔阵列板 `cases/eight-layer-hs`（10 种注入缺陷）

完整量化报表见 [`eight-layer-hs/quality.md`](eight-layer-hs/quality.md) 与 [`eight-layer-hs/quality.json`](eight-layer-hs/quality.json)。

| 模型（厂商） | 断言数 | 通过尝试 | 基线 FAIL | 注入检出 | 检出率 | 参数定义 ERROR |
|---|---:|---|---:|---|---|---:|
| 手写断言集（参考基准） | 25 | — | 0 | **10 / 10** | **100.0%** | 0 |
| `minimax-m4`（MiniMax） | 40 | 第 1 次（49.2 s） | 5 | **10 / 10** | **100.0%** | 0 |
| `gemini-4-neon`（Gemini） | 67 | 第 3 次（dry-run 拦截 G-46 后自修） | 13 | **10 / 10** | **100.0%** | 0 |
| `kimi-k3`（Moonshot） | 38 | 第 1 次（116.7 s） | 2 | **10 / 10** | **100.0%** | 0 |
| `deepseek-chat`（DeepSeek） | 40 | 第 1 次（13.3 s） | 7 | **9 / 10**（漏 E02） | **90.0%** | 0 |

#### 双层 RC 低通测试板 `cases/upstream-rc-filter`（新板型，3 条真实基线缺陷，2026-12-16）

意图逐字取自上游 Agent 交接的原始需求（`docs/upstream-agent/prompt.txt`），工程只有 3 个器件（J1 三路、R1 10kΩ、C1 100nF）、仅有网表导出。标尺是手写 8 条断言在原始工程上的 3 条真实 FAIL（R1/C1 的 Value 为空 + 客户端 DRC 报 `Import Changes / Netlist Error`）。完整报告见 [`upstream-rc-filter/eval.md`](upstream-rc-filter/eval.md) 与 [`eval.json`](upstream-rc-filter/eval.json)。

| 模型（厂商） | 断言数 | 通过尝试 | 基线 FAIL | 检出真实缺陷 | 误报 FAIL | 参数定义 ERROR |
|---|---:|---|---:|---|---:|---:|
| 手写断言集（基准） | 8 | — | 3 | **3 / 3** | 0 | 0 |
| `minimax-m4`（MiniMax） | 26 | 第 2 次（线宽依据冲突，校验器打回） | 3 | **3 / 3**（R1、C1、`pcb_drc_gate`） | 0 | 0 |
| `deepseek-chat`（DeepSeek） | 27 | 第 1 次（8.0 s） | 4 | **2 / 3**（R1、C1） | **2**（`topology_isolated` 语义误用） | 0 |
| `gemini-4-neon`（Gemini） | 19 | 第 2 次（`topology_isolated` 缺 `via`，校验器提示改 `topology_path`） | 2 | **2 / 3**（R1、C1） | 0 | 0 |
| `kimi-k3`（Moonshot） | 22 | 第 1 次（241 s） | 0 | **0 / 3**（值缺失用 `component_value_range` 判 UNV；无 DRC 断言） | 0 | 0 |

- **关键观察**：新板型上 4 家均生成合法断言集、0 定义 ERROR；值缺失用 `component_value` 即可判 FAIL，换成 `component_value_range` 会退化为 UNVERIFIABLE；运行时 DRC 仍只有 1 家生成；`topology_isolated`「必须经器件相连」误用会造成 2 条误报（已在 `eval.md` 留痕，未改提示词）。

#### 三板型（双层 13 + 六层 8 + 八层 10 = 31 种缺陷）跨厂商总览

| 模型（厂商） | 双层 `breath-led` | 六层 `six-layer-hs` | 八层 `eight-layer-hs` | 跨板型累计检出 |
|---|---|---|---|---|
| `gemini-4-neon`（Gemini） | 13 / 13 | 8 / 8 | 10 / 10 | **31 / 31（100.0%）** |
| `kimi-k3`（Moonshot） | 13 / 13 | 8 / 8 | 10 / 10 | **31 / 31（100.0%）** |
| `minimax-m4`（MiniMax） | 13 / 13 | 7 / 8 | 10 / 10 | **30 / 31（96.8%）** |
| `deepseek-chat`（DeepSeek） | 13 / 13 | 8 / 8 | 9 / 10 | **30 / 31（96.8%）** |

- **关键观察**：`gemini-4-neon` 在 8 层板第 2 次尝试时，静态 schema 已全部通过，但**零定义 ERROR dry-run 闭环**现场捕获 `G-46 (power_net_supply_source)` 缺必填 `entry_nets` 并驱动第 3 次自动修正，最终实现 10/10 全检出；所有四家厂商均成功引用 `4.5 过孔明细` 真实 `via_ids` 与高频高速断言类别，无一家编造未注册 `kind` 名。

---

## 一、历史基线接入信息（早期 v1：2 厂商 / 4 模型）

| 厂商 | 端点 | 协议 | 模型 |
|---|---|---|---|
| zeoapi | `https://www.zeoapi.com/v1/chat/completions` | OpenAI 兼容 | `gpt-6.2-astra`、`gpt-6.2-sol` |
| DeepSeek | `https://api.deepseek.com/v1/chat/completions` | OpenAI 兼容 | `deepseek-flash`（V4.1-Flash）、`deepseek-v4-pro`（V4-Pro） |

接入方式：标准库 `urllib`，零第三方依赖。`temperature=0.0`（断言生成是确定性任务）。

## 二、运行命令

```bash
# zeoapi
export ZEOAPI_API_KEY="<key>"
export ASSERTBOARD_LLM_PROVIDER=zeoapi
PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md --model gpt-6.2-astra \
    --out docs/model-runs/breath-led.generated.json \
    --record docs/model-runs/breath-led.zeoapi-gpt-6.2-astra.json \
    --verify --force --timeout 600

# DeepSeek
export DEEPSEEK_API_KEY="<key>"
export ASSERTBOARD_LLM_PROVIDER=deepseek
PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md --model deepseek-flash \
    --out docs/model-runs/breath-led.generated.deepseek-flash.json \
    --record docs/model-runs/breath-led.deepseek-flash.json \
    --verify --force --timeout 600
```

**测试样例**：[`cases/breath-led/intent.md`](../../cases/breath-led/intent.md)
——取自 `docs/practice-log.md` 记录的真实设计意图，未做美化或事后调整。

## 三、实测结果（4 个模型 / 2 家厂商）

| 模型 | 厂商 | 断言数 | 通过校验 | 耗时 | tokens | reasoning |
|---|---|---|---|---|---|---|
| `gpt-6.2-astra` | zeoapi | 30 | 第 1 次 | 92,972 ms | 8,507 | 71 |
| `gpt-6.2-sol` | zeoapi | 22 | 第 1 次 | 102,908 ms | 8,048 | 516 |
| `deepseek-flash` | deepseek | 30 | 第 1 次 | 21,319 ms | 11,026 | 2,398 |
| `deepseek-v4-pro` | deepseek | 30 | 第 1 次 | 118,648 ms | 18,780 | 11,243 |

**四个模型均首次即通过四层校验**，未触发重试。

## 四、缺陷检出能力对比（核心结论）

| 模型 | R5=100Ω | R6/R7=0402 | **U2 缺 RB** |
|---|---|---|---|
| `gpt-6.2-astra` | ✅ | ✅ | ✅ **唯一检出** |
| `gpt-6.2-sol` | ✅ | ✅ | ❌ |
| `deepseek-flash` | ✅ | ✅ | ❌ |
| `deepseek-v4-pro` | ✅ | ✅ | ❌ |

三处选型偏差（R5 阻值、R6/R7 封装）**四个模型全部检出**——这类缺陷有明确的期望值，判定直接。

但 **U2 缺定时电阻 RB 只有 `gpt-6.2-astra` 检出**。另外三个模型生成的断言都落在
「TH 与 DC 不直接短接」这一错误方向上，且在当前工程上**通过了**。

### 这个对比说明什么

**「校验通过率」不等于「断言质量」。** 四个模型校验通过率都是 100%，
但只有一个生成了能检出真实功能缺陷的断言。

另外三个模型的共同盲区，与我练习时的盲区完全一致：
把「TH 与 DC 未短接」当成「拓扑正确」。而「未短接」只是必要条件——
它排除不了「该接的电阻没接」。

**对工程实践的含义**：模型生成的断言集必须经人工复核。
把「模型生成 + 引擎校验通过」当成验收完成，会漏掉 astra 检出而其他模型漏掉的那类缺陷。

## 五、仅 astra 检出的缺陷：U2 定时回路缺失（重要）

**这是本次模型接入最有价值的产出，也是本项目自身的一处真实设计缺陷。**

### 检出过程

`gpt-6.2-astra` 生成的 G-17 断言：

```json
{
  "id": "G-17",
  "kind": "net_exists",
  "description": "U2 的定时节点除 2、6 脚及 C5 外，至少还须有定时电阻端接入；仅有前三个引脚不能构成所要求的定时通路。",
  "source": "呼吸效果实现：U2 必须经定时电阻连接",
  "params": { "net": "N2_TH", "min_members": 4 }
}
```

判定结果：`net=N2_TH | 期望 '>=4 个成员' / 实际 '3 个'` → **FAIL**

### 缺陷事实

555 无稳态振荡的标准拓扑（数据手册）：

```
VCC --[RA]--> pin7(DC) --[RB]--> pin6(TH) + pin2(TRIG) --[C]--> GND
```

实际网表对照：

| 振荡器 | RA | RB | C | 拓扑 |
|---|---|---|---|---|
| U1（低频） | R1 10kΩ | R2 47kΩ | C1 10µF | ✅ 完整 |
| U2（高频） | R4 47kΩ | **缺失** | C5 100nF | ❌ **不完整** |

`N2_TH` 网络的**全部**成员为 `C5.1`、`U2.2`、`U2.6`：

- `U2.2`（TRIG）与 `U2.6`（TH）是比较器输入，高阻，不提供电流
- `C5.1` 是电容本身

**结论：N2_TH 与 VCC 之间不存在任何通路，C5 无充电回路。**

### 电气后果

C5 电压无法上升 → `pin2`（TRIG）始终低于 1/3 VCC → 输出 `pin3` 保持高电平
→ **LED 常亮，不产生呼吸效果**。U2 不振荡。

设计意图（`docs/practice-log.md` 第 75 行）是「U2 高频无稳态 ~138Hz（R=10k, R2=47k, C=100nF）」，
即应有两个定时电阻。实际只放了 R4 一个，且接在 RA 位置，**RB 位置空缺**。

### 我的验收盲区（须如实记录）

练习阶段我用这条检查"验证"过 U2：

> U1/U2 的 **TH 与 DC 未短接**（经 R2/R4 分开）→ 无稳态振荡正确

**这条断言是错的。** 「TH 与 DC 未短接」只是必要条件，不是充分条件——
它能排除"误短接"，但排除不了"该接的电阻没接"。
`gpt-6.2-sol`、`deepseek-flash`、`deepseek-v4-pro` 生成的断言恰好都是这一条，
且在当前工程上**通过了**。

astra 则从 U1 的正确拓扑（`N1_TH` 有 4 个成员）反推出「定时节点必须含电阻端」，
用成员数这一可机械判定的代理指标检出了缺陷。

### 对本项目的意义

这正是 AssertBoard 的立项前提——**DRC/ERC 通过不等于设计正确**。
而本次实证还多出两层：

1. **手写断言同样会有盲区**，模型生成能补上手写遗漏
2. **模型生成的断言也可能是错的**（4 个模型中 3 个生成了错误断言）

所以模型输出必须经引擎校验 **+ 人工复核**，两者缺一不可。

### 后续处理

本缺陷是 `cases/breath-led` 案例的真实属性，**不修改案例工程**——
它使案例 1 成为有真实缺陷可检的样本，比"全部通过"的完美案例更有验证价值。
但必须在文档中如实声明：该板**不可直接投板生产**。

已补入断言 B1-18/B1-19/B1-20/B2-6，手写断言集现在同样能检出该缺陷
（33 条断言 → 24 PASS / 4 FAIL / 5 UNVERIFIABLE）。

## 六、接入过程中修复的实现缺陷

真实调用暴露了三个问题，均已修复并由测试固化：

| 缺陷 | 根因 | 修法 |
|---|---|---|
| DeepSeek 三次生成全部失败 | `max_tokens=4096` 过小。推理模型的 `reasoning_tokens` 计入该预算，实测 2324 reasoning tokens 吃掉大半，正文写到 G-17 中途被硬截断（`finish_reason='length'`） | 默认提到 16384；CLI 新增 `--max-tokens`；截断时显式报错而非伪装成「JSON 格式错误」 |
| 引擎报 `TypeError: 'int' object is not iterable` | **提示词规格写错**：`net_exists` 的 `members` 标注为「整数，精确成员数」，而求值器把它当字符串数组遍历。模型照规格生成整数，引擎崩溃 | 修正规格；新增 `PARAM_TYPES` 类型约束表与 `check_param_types()`，生成阶段即拦截 |
| 参数类型漂移无法被发现 | 既有防漂移自检只校验 kind 是否注册，不校验参数类型 | `_selfcheck` 扩展为同时校验 `KIND_SPECS` 与 `PARAM_TYPES` 覆盖全部已注册 kind |

测试由 30 项增至 38 项，全部通过。

**第二项是本次最重要的教训**：我原本以为「kind 规格表与求值器注册表交叉校验」足以防漂移，
但那只覆盖了「kind 存不存在」，没覆盖「参数类型对不对」。模型合理地照规格生成了整数，
是我的规格本身写错了——**防漂移机制必须覆盖类型层，而不只是存在性**。

## 七、复现方式

```bash
# 复跑任一模型的生成结果（不消耗 API 额度）
PYTHONPATH=src python -m assertboard run cases/breath-led \
    --assertions docs/model-runs/breath-led.generated.json

PYTHONPATH=src python -m assertboard run cases/breath-led \
    --assertions docs/model-runs/breath-led.generated.deepseek-flash.json
```

预期输出与本文件第三、四节一致。

## 八、文件清单

| 文件 | 内容 |
|---|---|
| `breath-led.zeoapi-gpt-6.2-astra.json` | astra 运行记录 |
| `breath-led.zeoapi-gpt-6.2-sol.json` | sol 运行记录 |
| `breath-led.deepseek-flash.json` | deepseek-flash 运行记录 |
| `breath-led.deepseek-v4-pro.json` | deepseek-v4-pro 运行记录 |
| `breath-led.generated.json` | astra 断言集（30 条） |
| `breath-led.generated.sol.json` | sol 断言集（22 条） |
| `breath-led.generated.deepseek-flash.json` | deepseek-flash 断言集（30 条） |
| `breath-led.generated.deepseek-v4-pro.json` | deepseek-v4-pro v1 断言集（30 条） |
| `breath-led-anti-blindspot/` | **5 厂商 / 6 模型防盲区 v2 完整运行记录与 `quality.md` / `quality.json`（全线 13/13）** |
| `six-layer-hs/` | **6 层高速板 4 厂商实测与 `quality.md` / `quality.json`（3 家 8/8、1 家 7/8，0 参数 ERROR）** |
| `eight-layer-hs/` | **8 层高速板 4 厂商实测与 `quality.md` / `quality.json`（3 家 10/10、1 家 9/10，0 参数 ERROR）** |
| `upstream-rc-filter/` | **新板型：双层 RC 低通板 4 厂商生成评测与 `eval.md` / `eval.json`（MiniMax 3/3，Gemini/DeepSeek 2/3，Kimi 0/3，0 参数 ERROR）** |
| `i2c-pullup-min-with-evidence/` | 案例 3 带工程摘要生成对照（DeepSeek / zeoapi） |

## 九、安全说明

运行记录中**不含 API key**——密钥仅通过环境变量传入，已全仓库扫描确认。
本次使用的两个密钥曾出现在对话记录中，已提示轮换。
