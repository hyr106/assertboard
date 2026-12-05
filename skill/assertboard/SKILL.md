---
name: assertboard
description: >-
  Run AssertBoard — an assertion-based board-level acceptance agent for
  JLCEDA / EasyEDA Pro projects. Audits exported engineering data (netlist,
  BOM, CPL, Gerber, .epcb2 PCB) against design intent before fabrication:
  reports PASS / FAIL / UNVERIFIABLE with designator, pin, net, expected and
  actual values. Also runs defect-injection studies, assertion-set quality
  comparison, and multi-model cross-checking. Use when asked to verify a board
  before fab, check whether a schematic matches intent, find missing pull-ups
  or decoupling, cross-check BOM against netlist, or quantify assertion
  coverage.
  Trigger on: "assertboard", "板级验收", "断言验收", "投板前检查", "投板前验收",
  "网表核对", "BOM 一致性", "PCB 连通性", "设计意图是否符合", "验收报告".
---

# AssertBoard — 断言式板级验收

投板前的**独立验收层**：不生成设计，只审计工程文件。
判定基准是用户给出的**设计意图**，不是工艺规则——这正是 ERC/DRC 查不出的部分。

## 定位与边界（先读这段）

- 只依据工程文件里的真实数据判定，**不采信生成过程的自述**。
- **不替代 ERC/DRC**，也不承诺 DFM（个人版 API 不可用）。
- 无法机械判定的项必须如实标为 `UNVERIFIABLE`，**不得当作通过**。
- 引擎**只读**工程文件，不写回、不改板。修复由人决定。

## 准备

仓库根目录记为 `$REPO`（含 `src/`、`cases/`）。无需安装任何第三方依赖，Python ≥ 3.9。

```bash
cd "$REPO"
export PYTHONPATH=src        # Windows PowerShell: $env:PYTHONPATH="src"
python -m assertboard kinds  # 确认可用（应列出 28 类断言）
```

## 核心命令

```bash
# 1. 验收一个案例（最常用）
python -m assertboard run cases/breath-led
python -m assertboard run cases/breath-led --json out.json --md out.md
python -m assertboard run cases/ldo-3v3-min   # 案例 4：3.3V LDO 最小板

# 2. 缺陷注入对照实验：量化检出率与误报率（源案例只读）
python -m assertboard inject cases/breath-led \
    --json docs/defect-injection/result.json --md docs/defect-injection/report.md

# 3. 断言集质量量化：同一批注入缺陷上比较多个断言集
python -m assertboard quality cases/breath-led \
    --json docs/assertion-quality/result.json --md docs/assertion-quality/report.md

# 4. 多模型交叉验证：分歧项自动升级为人工复核（会调用外部模型，需 API key）
python -m assertboard crosscheck cases/breath-led \
    --reviewer deepseek/deepseek-chat \
    --reviewer zeoapi/gpt-6.2-astra \
    --json out.json --md out.md --record record.json

# 5. 用模型把设计意图转成断言集（会调用外部模型，需 API key）
python -m assertboard generate cases/breath-led \
    --intent-file cases/breath-led/intent.md \
    --out cases/breath-led/assertions.generated.json \
    --record docs/model-runs/run.json --verify
```

**退出码**：`0` 无违反项；`1` 存在违反项 / 需人工复核项；`2` 执行失败。可直接用作 CI 门禁。

## 报告怎么读

| 判定 | 含义 | 你该怎么处理 |
|---|---|---|
| `PASS` | 断言成立 | 无需动作 |
| `FAIL` | 断言被违反，附位号/引脚/网络/期望/实际，器件级违反项另附图页坐标与 PCB 坐标 | 逐条报告给用户，**不要自行改板** |
| `UNVERIFIABLE` | 无法机械判定 | 如实转述为"需人工确认"，**不得说成通过** |
| `ERROR` | 断言定义有误或取证失败 | 报告为工具问题，不要当成设计缺陷 |


### 一个容易误读的地方：拓扑断言的 UNVERIFIABLE

`topology_path` / `topology_isolated` 只把**二端器件**当作可穿越的边（IC、连接器等多引脚器件不可穿越，
否则器件自身会掩盖缺陷）。因此当 `via` 只匹配到跨接多个网络的器件、且其中没有任何可穿越边时，
引擎判 **UNVERIFIABLE 并写明原因**，而不是判 FAIL——「引擎无法穿越 IC」不等于「板子没有这条通路」。

遇到这类 UNVERIFIABLE，请转述为「该通路需人工确认」，**不要当成板子缺陷，也不要当成通过**。

### 另一个容易误读的地方：网表不可用时的 ERROR

网表文件损坏（非 JSON）时引擎**不会崩溃**，但**依赖网表的 16 类断言会一律降级为 `ERROR`**，
理由写明「网表不可用……该断言依赖网表证据，无法求值」。此时：

- 坏掉的网表本身由生产文件断言（`production_file`，如 `D1-10b`）照常判 **FAIL** —— 那才是真实缺陷；
- 其余 `ERROR` 是**证据缺失**，**不得转述为板子缺陷，也不得转述为通过**；
- 与网表无关的断言（PCB 层：板框 / 层数 / 线宽 / 过孔 / 布通等）仍照常给出判定。

同理，`all_components_lcsc` 在**没有可核对器件**时（网表为空或全部被 `exclude` 排除）返回 `ERROR`，
不判 PASS——核对 0 个器件等于没核对。

## 硬规则

1. **不得为了让报告好看而补断言**。断言必须对应意图中的一条独立要求；
   意图没覆盖的要求靠补断言凑检出率是自欺（案例 1 的 D02 曾长期检不出，正是这条的原因）。
   **反之，若设计方确认某条交付要求确实存在，就补意图依据再补断言**——
   案例 1 的 `B1-15c` 就是这么来的（设计方确认「BOM 封装必须与网表一致」后新增，D02 转为检出）。
2. **不得伪造模型运行记录**。`crosscheck --responses` 是离线夹具模式，
   产出的报告带 `mode=fixture` 与 `real_model_calls=0`，**不能当作模型运行记录提交**。
3. **模型结论不翻转引擎判定**。交叉验证只把分歧项升级为人工复核；
   报告里的 `engine_verdict` 永远来自工程数据。
4. **不得手改 `.eprj3` / `.epcb2` 等工程文件**。要改设计就用嘉立创 EDA 的 CLI
   （见 `easyeda-cli` skill），改完重新导出再验收。
5. **失败要如实说**。断言集漏检、证据不足、工具报错都要写进结论，不要静默通过。
6. **不得只看检出率**。缺陷注入实验跑完后要核对**断言类别覆盖**：
   若 100% 检出率只由少数几类断言支撑，说明覆盖面窄
   （案例 4 首轮实验即暴露 26 类断言中有 9 类从未被触发）。
7. **证据缺失不得当作通过，也不得当作缺陷**。网表不可解析时，依赖网表的断言一律降级为 `ERROR`；
   不得拿空网表继续求值把「证据缺失」误报成「板子缺陷」（案例 4 的 F26 是这条的回归防线）。

## MCP 模式

仓库提供零依赖 stdio MCP server，把只读验收能力暴露给宿主 Agent：

```json
{"command": "python", "args": ["<仓库>/mcp/assertboard_mcp.py"]}
```

工具：`list_assertion_kinds`、`list_cases`、`run_acceptance`、`run_defect_injection`。

**故意不暴露** `crosscheck` 与 `generate`——它们会花钱调用外部模型，
是否调用应由人决定，不该由宿主 Agent 自行触发。

## 常见追问

- **"能帮我把板子改对吗？"** → 不能自动改。给出违反项定位与修复方向，由用户决定。
- **"为什么 ERC/DRC 都过了你还报 FAIL？"** → 因为判定基准是设计意图，
  ERC/DRC 只查规则违反。案例 1 的 5 条 FAIL 在 ERC 0 error、DRC 0 错误的情况下全部成立。
- **"UNVERIFIABLE 能不能算通过？"** → 不能。它是独立判定结果，含义是"需要人确认"。
