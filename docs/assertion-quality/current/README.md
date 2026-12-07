# 现行规格下的断言生成对照

后续 [工程取证摘要实验](../engineering-evidence/README.md) 在同一批变体上复跑，增加实际 PCB 和生产文件事实及相应生成提示。

2026-12-07 冻结同一套 **48 类**生成规格和呼吸灯 `intent.md`，分别调用三个模型。三个运行记录的 `system_prompt_sha256` 一致，模型均通过生成器的结构和参数校验。生成文件绑定同一份真实网表、原理图和 PCB，保留模型实际产出的断言。对照组和 13 个缺陷变体在各断言集之间复用。

| 断言集 | 断言数 | 检出 | PCB 层 |
|---|---:|---:|---:|
| 手写 | 53 | 13/13 | 4/4 |
| `deepseek-flash` | 32 | 8/13 | 0/4 |
| `gpt-6.2-astra`，经 zeoapi | 31 | 8/13 | 0/4 |
| `gpt-6.2-sol`，经 zeoapi | 30 | 8/13 | 0/4 |

三套模型输出都未生成 `pcb_*` 断言，均未检出 D07–D10 四种 PCB 缺陷和 D13 的 Gerber 文件头损坏。三套都检出 D02（BOM 与网表封装冲突）。这组结果衡量本轮的端到端生成策略，其工程事实输入是原理图网表摘要，生成规则另外提供了 PCB 类型和参数规格。手写库还包含此前人工确认的板级检查细则。每个模型本轮保留一份通过校验的输出。[逐缺陷报告](report.md) · [结构化结果](result.json)

`deepseek-v4-pro` 的生成尝试一次触发输出截断，提高上限后请求超时，本轮无可计分的有效断言集。MiniMax 已登记官方兼容端点，现有凭据仅覆盖 DeepSeek 和 zeoapi，后者当前的模型清单没有 MiniMax，因此兼容性实测待有授权凭据后执行。[MiniMax 文档](https://platform.minimax.io/docs/api-reference/text-openai-api)

## 复现

在仓库根目录设置 `$env:PYTHONPATH='src'`，按下列命令对已归档断言集重新评分，无需模型凭据。

```powershell
python -m assertboard quality cases/breath-led --no-default `
  --set '手写断言集=cases/breath-led/assertions.json' `
  --set deepseek-flash=docs/assertion-quality/current/deepseek-flash.assertions.json `
  --set gpt-6.2-astra=docs/assertion-quality/current/gpt-6.2-astra.assertions.json `
  --set gpt-6.2-sol=docs/assertion-quality/current/gpt-6.2-sol.assertions.json
```

重新生成时使用 `python -m assertboard generate cases/breath-led --intent-file cases/breath-led/intent.md --provider <deepseek或zeoapi> --model <模型名> --out <新断言文件> --record <新运行记录> --max-tokens 16000 --timeout 230`。重新生成的输出以新实测为准。
