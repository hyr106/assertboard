# 断言生成评测：新板型 `upstream-rc-filter`（双层 RC 低通，2026-12-16）

**目的**：把断言生成评测从「双层 LED（13 注入缺陷）+ 六层/八层高速板（8/10 注入缺陷）」扩到**另一类板型**——3 个器件的纯模拟双层 RC 低通板，且没有缺陷注入集，标尺改为**手写断言集实测的 3 条真实基线缺陷**。

**设计意图**：[`cases/upstream-rc-filter/intent.md`](../../../cases/upstream-rc-filter/intent.md)（逐字取自 `docs/upstream-agent/prompt.txt`，上游 Agent 交接实测的原始需求）。

**运行命令**（工程证据摘要含导出网表与 PCB，缺 BOM/CPL/Gerber 会在摘要中如实声明；`--with-engineering-evidence`）：

```powershell
$env:PYTHONPATH = 'src'
foreach ($m in @(@('deepseek','deepseek-chat'),@('gemini','gemini-4-neon'),@('minimax','minimax-m4'),@('moonshot','kimi-k3'))) {
  python -m assertboard generate cases/upstream-rc-filter `
    --intent-file cases/upstream-rc-filter/intent.md --with-engineering-evidence `
    --provider $m[0] --model $m[1] `
    --out docs/model-runs/upstream-rc-filter/$($m[1]).assertions.json `
    --record docs/model-runs/upstream-rc-filter/$($m[1]).record.json `
    --verify --force --max-tokens 16384 --timeout 600
}
```

## 标尺：手写断言集（8 条）在原始工程上 5 PASS / 3 FAIL

| 真实缺陷 | 手写断言 | 说明 |
|---|---|---|
| RC-D1 | `RC-2` | 网表里 `R1` 的 `Value` 为空（设计意图 10 kΩ） |
| RC-D2 | `RC-3` | 网表里 `C1` 的 `Value` 为空（设计意图 100 nF） |
| RC-D3 | `RC-8` | `pcb_drc_detailed_clean`：客户端 DRC 报 `Import Changes / Netlist Error` |

## 结果（4 厂商 / 4 模型，全部真实调用）

| 模型（厂商） | 断言数 | 通过尝试 | tokens | 基线 PASS/FAIL/UNV/ERROR | 检出缺陷 | 误报 FAIL | 参数定义 ERROR |
|---|---:|---|---:|---|---|---:|---:|
| 手写断言集（基准） | 8 | — | — | 5 / 3 / 0 / 0 | 3 / 3 | 0 | 0 |
| `minimax-m4`（MiniMax） | 26 | 第 2 次（首轮 `pcb_track_width` 同时给了两种线宽依据，校验器打回） | 37,575 | 18 / 3 / 5 / 0 | **3 / 3**（`G-2` R1 值、`G-3` C1 值、`G-23 pcb_drc_gate`） | 0 | 0 |
| `deepseek-chat`（DeepSeek，服务端回报 `deepseek-flash`） | 27 | 第 1 次（8.0 s） | 18,111 | 18 / 4 / 5 / 0 | **2 / 3**（`G-8` R1 值、`G-9` C1 值；漏 DRC） | **2**（`G-6`/`G-7` 误用 `topology_isolated`） | 0 |
| `gemini-4-neon`（Gemini） | 19 | 第 2 次（首轮 `topology_isolated` 的 `via` 为空数组，校验器提示应改用 `net_connectivity` + `topology_path`） | 14,748 | 17 / 2 / 0 / 0 | **2 / 3**（`G-2` R1 值、`G-3` C1 值；漏 DRC） | 0 | 0 |
| `kimi-k3`（Moonshot） | 22 | 第 1 次（241 s） | 26,100 | 16 / 0 / 6 / 0 | **0 / 3**（R1/C1 用 `component_value_range`，值缺失时返回 UNVERIFIABLE 而不是 FAIL；未生成 DRC 断言） | 0 | 0 |

合计 4 模型 / 6 次模型调用 / 96,534 tokens，**参数定义 ERROR 全部为 0**（dry-run 闭环生效）。

## 关键发现

- **新板型上四家都能生成合法断言集，没有一家编造 kind 或引用不存在的位号/引脚**；dry-run 闭环在 Gemini、MiniMax 上各拦下一次参数语义错误并自动修正。
- **值缺失能否判 FAIL 取决于 kind 选择**：三家直接用 `component_value` 的模型都检出了 `R1`/`C1` 空值；Kimi 选择 `component_value_range ±5%`，空值无法落入数值窗而返回 `UNVERIFIABLE`（语义上偏保守，但让 2 条真实缺陷从 FAIL 降级为待人工确认）。
- **DRC 类断言仍是盲区**：只有 MiniMax 生成了 `pcb_drc_gate` 并命中真实 DRC 违规；其余三家在摘要含运行时说明的前提下仍未把「布线检查通过」转成运行时 DRC 断言。
- **`topology_isolated` 语义误用**：DeepSeek 把「IN 与 OUT 不得直连、必须经 R1」写成 `topology_isolated(via=['R','L'])`，而 `topology_isolated` 检的是**不得经该类器件连通**，结果 R1 正常串联反而被报 FAIL（2 条误报）。Gemini 初版也往这个方向写（`via` 为空被校验器拦下）。说明提示词里「必须经某类器件连接 → 用 `topology_path`」还需要更醒目的约束；本轮只如实记录，不改提示词。
- **缺导出文件的处理**：三家在无 BOM/CPL/Gerber 时生成了 `manual_confirm` 待导出复核（Kimi / MiniMax / DeepSeek），Gemini 未生成对应项——与 6/8 层评测观察一致。

## 边界说明

- 本案例没有缺陷注入集，3 条「真实缺陷」来自手写断言在原始工程上的 FAIL（两条值属性为空 + 一条客户端 DRC 报错）；「误报 FAIL」指生成断言集的 FAIL 无法归到这三条之一。
- 归档证据：`*-assertions.json`（各模型断言集）、`*.record.json`（原始模型调用记录，含耗时/tokens/每次尝试错误）、本文件与 `eval.json`。