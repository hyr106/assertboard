# 加入工程取证摘要后的断言对照

在相同的 `breath-led` 设计意图和 48 类规格下，开启 `generate --with-engineering-evidence`，补充 PCB 板上器件、焊盘网络、走线与设计规则，以及 BOM、贴片坐标和生产文件的事实摘要。模型输入还提示逐项考虑 PCB 实现和文件格式，期望值须有设计意图、数据手册或工程声明的规则支持。模型看不到手写断言、已有验收结论或缺陷变体。三套断言仍使用原来的 13 种注入缺陷评分。[上一轮对照](../current/README.md) · [本轮逐缺陷结果](report.md)

重点看两处实际覆盖。PCB 的 D07–D10 用来区分器件焊盘网络、铜连通与规则线宽，D13 用来检查损坏的 Gerber ZIP。`gpt-6.2-sol` 本轮为规则线宽保留人工核对，原因是摘要不足以确认两套规则各自适用的范围。它因此漏检 D10，仍检出另外三项 PCB 缺陷。[模型断言原件](gpt-6.2-sol.assertions.json)

本轮也复现了两个工具问题。断言集归档到案例目录外后，运行时证据现在仍按用户指定的案例目录加载。模型曾生成过 `max_hops=0`，现已在参数校验阶段拒绝该取值。报告单列对照组求值错误，检出计数只认注入后新出现的 `FAIL`。

这一轮同时调整了提示和工程事实输入，结果体现两项调整共同作用下的表现。每份断言集都保留一份校验通过的模型输出，检出结果仅覆盖本案例中的这批变体。[结构化报告](result.json)

| 断言集 | 断言数 | 本轮检出 | PCB 层检出 |
|---|---:|---:|---:|
| 手写 | 53 | 13/13 | 4/4 |
| `deepseek-flash` | 47 | 13/13 | 4/4 |
| `gpt-6.2-astra`，经 zeoapi | 42 | 13/13 | 4/4 |
| `gpt-6.2-sol`，经 zeoapi | 41 | 12/13 | 3/4 |

最终归档的各组对照均未出现 `ERROR`。两组报出的既有违反项数量不同，原始呼吸灯工程本身存在真实缺陷，误报率需要单独逐项核对。[完整判定统计](report.md)

## 复现

以下命令直接复跑归档断言集，无需模型凭据。

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard quality cases/breath-led --no-default `
  --set '手写断言集=cases/breath-led/assertions.json' `
  --set 'deepseek-flash=docs/assertion-quality/engineering-evidence/deepseek-flash.assertions.json' `
  --set 'gpt-6.2-astra=docs/assertion-quality/engineering-evidence/gpt-6.2-astra.assertions.json' `
  --set 'gpt-6.2-sol=docs/assertion-quality/engineering-evidence/gpt-6.2-sol.assertions.json'
```

重新生成时使用以下命令，提供已授权的模型凭据与模型名。模型运行记录保存系统提示和工程证据各自的 SHA-256，以便核对输入。

```powershell
python -m assertboard generate cases/breath-led --intent-file cases/breath-led/intent.md `
  --provider deepseek --model deepseek-flash --with-engineering-evidence `
  --out tmp/new.assertions.json --record tmp/new.record.json --max-tokens 16000 --timeout 105
```
