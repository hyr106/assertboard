# 模型运行记录

`#嘉立创EDA AI生态热身赛`

> 赛事要求：AI Agent 赛道须接入模型，并记录**厂商、模型名称与版本、测试样例、预期结果、运行命令**。
> 本目录下的记录全部来自**真实调用**，无任何模拟响应或预设结果。

## 一、接入信息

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
| `breath-led.generated.deepseek-v4-pro.json` | deepseek-v4-pro 断言集（30 条） |

## 九、安全说明

运行记录中**不含 API key**——密钥仅通过环境变量传入，已全仓库扫描确认。
本次使用的两个密钥曾出现在对话记录中，已提示轮换。
