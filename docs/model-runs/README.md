# 模型运行记录

`#嘉立创EDA AI生态热身赛`

> 赛事要求：AI Agent 赛道须接入模型，并记录**厂商、模型名称与版本、测试样例、预期结果、运行命令**。
> 本目录下的记录全部来自**真实调用**，无任何模拟响应或预设结果。

## 一、接入信息

| 项 | 值 |
|---|---|
| 厂商 | zeoapi（OpenAI 兼容网关） |
| 端点 | `https://www.zeoapi.com/v1/chat/completions` |
| 协议 | OpenAI Chat Completions |
| 接入方式 | 标准库 `urllib`，零第三方依赖 |
| temperature | `0.0`（断言生成是确定性任务） |
| 调用日期 | 2026-12-05 |

实测可用模型（经 `/v1/models` 查询）：

| 模型 ID | 用途 |
|---|---|
| `gpt-6.2-astra` | 主测模型 |
| `gpt-6.2-sol` | 交叉验证模型 |

## 二、运行命令

```bash
export ZEOAPI_API_KEY="<你的 key>"
export ASSERTBOARD_LLM_PROVIDER=zeoapi

# 主测：gpt-6.2-astra
PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md \
    --model gpt-6.2-astra \
    --out docs/model-runs/breath-led.generated.json \
    --record docs/model-runs/breath-led.zeoapi-gpt-6.2-astra.json \
    --verify --force --timeout 300

# 交叉验证：gpt-6.2-sol
PYTHONPATH=src python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md \
    --model gpt-6.2-sol \
    --out docs/model-runs/breath-led.generated.sol.json \
    --record docs/model-runs/breath-led.zeoapi-gpt-6.2-sol.json \
    --verify --force --timeout 300
```

**测试样例**：[`cases/breath-led/intent.md`](../../cases/breath-led/intent.md)
——取自 `docs/practice-log.md` 记录的真实设计意图，未做美化或事后调整。

## 三、实测结果

| 项 | gpt-6.2-astra | gpt-6.2-sol |
|---|---|---|
| 生成断言数 | 30 | 22 |
| 通过校验 | 第 1 次尝试 | 第 1 次尝试 |
| 耗时 | 92,972 ms | 102,908 ms |
| prompt tokens | 3,956 | 3,956 |
| completion tokens | 4,480 | 3,576 |
| reasoning tokens | 71 | 516 |
| finish_reason | `stop` | `stop` |
| 试跑 PASS | 22 | 17 |
| 试跑 FAIL | **4** | 3 |
| 试跑 UNVERIFIABLE | 4 | 2 |

两个模型均**首次即通过四层校验**，未触发重试。这说明提示词中的 kind 规格表与网表摘要足以约束模型输出。

## 四、两个模型共同检出的缺陷

以下 3 项**两个模型独立检出**，与我手写断言集（`cases/breath-led/assertions.json`）结论一致：

| 断言（astra / sol） | 期望 | 实际 | 立创编号 / 型号 |
|---|---|---|---|
| G-20 / G-5 | R5 = 220Ω | **100Ω** | C22775 / 0603WAF1000T5E |
| G-21 / G-6 | R6 封装 0603 | **0402** | C25905 / 0402WGF5101TCE |
| G-22 / G-7 | R7 封装 0603 | **0402** | 同上 |

这三项是练习阶段的选型偏差。该板 ERC 0 error、DRC 0 项错误、网表连通性正常、立创编号齐全——现有工具链全部通过。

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
`gpt-6.2-sol` 生成的 G-18 恰好也是这条错误断言，且在当前工程上**通过了**。

这暴露的是**断言设计方法论**问题，不是模型能力问题：
- 我和 sol 都把「不短接」当成了「拓扑正确」
- astra 从 U1 的正确拓扑（N1_TH 有 4 个成员）反推出「定时节点必须含电阻端」，
  用成员数这一可机械判定的代理指标检出了缺陷

### 对本项目的意义

这正是 AssertBoard 的立项前提——**DRC/ERC 通过不等于设计正确**。
而本次实证还多出一层：**手写断言同样会有盲区，模型生成能补上手写遗漏**。
反过来，模型生成的断言也可能是错的（sol 的 G-18），
所以模型输出必须经引擎校验 + 人工复核，两者缺一不可。

### 后续处理

本缺陷是 `cases/breath-led` 案例的真实属性，**不修改案例工程**——
它使案例 1 成为有真实缺陷可检的样本，比"全部通过"的完美案例更有验证价值。
但必须在文档中如实声明：该板**不可直接投板生产**。

## 六、复现方式

```bash
# 复跑任一模型的生成结果（不消耗 API 额度）
PYTHONPATH=src python -m assertboard run cases/breath-led \
    --assertions docs/model-runs/breath-led.generated.json

PYTHONPATH=src python -m assertboard run cases/breath-led \
    --assertions docs/model-runs/breath-led.generated.sol.json
```

预期输出与本文件第三节表格一致。

## 七、文件清单

| 文件 | 内容 |
|---|---|
| `breath-led.zeoapi-gpt-6.2-astra.json` | astra 运行记录（厂商/模型/耗时/tokens/尝试次数） |
| `breath-led.zeoapi-gpt-6.2-sol.json` | sol 运行记录 |
| `breath-led.generated.json` | astra 生成的断言集（30 条） |
| `breath-led.generated.sol.json` | sol 生成的断言集（22 条） |

## 八、安全说明

运行记录中**不含 API key**——密钥仅通过环境变量传入。
调用所用的密钥曾出现在一次对话记录中，已在产出本记录后轮换。
