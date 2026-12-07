# 上游 Agent 工程交接实测

用 [RC 低通板需求](prompt.txt) 建立一个全新的双层工程。预先固定电气拓扑、器件库几何和板框，独立调用 `zeoapi/gpt-6.2-sol` 输出原理图布置、引脚支线、PCB 布局及走线路径，由嘉立创官方 `easyeda-eprj3` 生成 `.eprj3`。上游输入只包含设计需求、官方格式、器件几何与工具反馈。下游通过接收工程目录重新读取客户端数据。

首次测试的独立 Codex CLI 因进程服务不可用而结束，随后使用模型与官方构建器组成的独立上游流程完成实测。[模型调用记录](upstream-run.json) · [模型生成设计与预设电路](design.json) · [上游构建报告](build.json) · [上游网表核验](netlist-audit.json)

| 阶段 | 实测证据 |
|---|---|
| 上游生成 | 3 个器件、7 段原理图支线、5 段铜走线、0 个过孔。官方构建器退出码 0，内置 DRC 为 0 错误、1 条无铺铜警告，原理图与 PCB 网表 7 个引脚一致。 |
| 下游取证 | `lceda-pro 4.1.126` 打开工程副本并回读现场网表、PCB、板信息与 DRC。程序自动生成验收报告并以退出码 1 报告断言违反。 |
| 下游判定 | **8 条断言，5 条通过、3 条违反**。引脚网络、板尺寸、叠层、两侧引脚级比较与布通项通过。客户端原理图网表中 R1 和 C1 的 `Value` 为空，且 PCB DRC 报 1 条 `Import Changes / Netlist Error`。两侧引脚级比较采用单独口径，结果与客户端 DRC 分别保留。 |

[AssertBoard 报告](report.md) · [来源工程和归档取证](../../cases/upstream-rc-filter/)

后续核对了生成链路。上游 [设计 JSON](design.json) 声明 `R1.value=10k` 和 `C1.value=100nF`，交接版本的 `.esch2` 与 `.epcb2` 源记录均未出现 `ATTR` 的 `Value` 属性，客户端网表回读值同样为空。因此本案例的两条值断言仍以实际工程证据判为违反。若修改构建器或库映射，需要重新生成工程并复采证据；当前参赛记录保留这次可复现的发现。[交接工程源文件](../../cases/upstream-rc-filter/project/)

## 复现

从仓库根目录执行，安装有嘉立创 EDA 专业版的环境可重新做现场取证。评审也可直接用归档数据复跑判定。

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard run cases/upstream-rc-filter
python tools/accept_upstream_handoff.py --project cases/upstream-rc-filter/project `
  --output tmp/rc-verify --assertions docs/upstream-agent/acceptance.json
```

重新生成工程时，取得 [官方 eprj3 Skill](https://github.com/easyeda/easyeda-eprj3-skill) 的 `acb1ed3a8c25cd4365cff95198885e46902b054d`，并在同一目录下将 [官方格式资料](https://github.com/easyeda/easyeda-pro-format-skill) 检出为 `easyeda-pro-format`，版本 `fd1cfea3aa6c2bfcb98f13f3ea04a6ee94602704`。构建时可直接用本轮冻结的 `design.json`。需要重跑模型布局时，先配置 `ZEOAPI_API_KEY`，再执行以下命令。

```powershell
python tools/exp_upstream_handoff.py --builder tmp/handoff-agent/easyeda-eprj3 `
  --output tmp/rc-upstream-new --prompt docs/upstream-agent/prompt.txt `
  --provider zeoapi --model gpt-6.2-sol
```

工程生成用到的官方 eprj3 Skill 和模板采用 [MIT 许可证](https://github.com/easyeda/easyeda-eprj3-skill/blob/acb1ed3a8c25cd4365cff95198885e46902b054d/LICENSE)。
