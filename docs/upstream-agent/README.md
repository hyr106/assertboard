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
python -m assertboard handoff cases/upstream-rc-filter/project/upstream-rc-filter.eprj3 `
  --assertions docs/upstream-agent/acceptance.json --out tmp/rc-verify
```

### 无人值守门禁

上游保存工程后，流水线传入 `.eprj3` 与事先约定的断言集。`handoff` 复制工程、预检源码格式、通过客户端现场采证并运行断言。当前入口接受一个原理图文档和一块 PCB。`gate.json` 记录结果、工程与断言集哈希、证据和报告路径。`snapshot-files.json` 保留交接目录的逐文件哈希，验收过程中的工程更新会触发拦截。每个作业应使用新的输出目录，方便复查前后版本。

预检在打开嘉立创之前执行，逐文件诊断写入 `format-validation.json`。源码结构损坏、源码不足或未取得官方校验结果时返回 `blocked`。其他需要判断的官方错误返回 `needs_review`。两种情况下 `gate.json` 的 `stage` 都是 `format`。兼容性告警和已确认的库符号缺图诊断保存在预检报告中。[格式校验范围和实测](../board-checks.md#工程格式预检)

取证前执行 `doctor` 并核对副本哈希。工程树就绪后检查 `waitForPersistReady`，原理图与生产数据探针须确认 `waitForAllDocsConsistent` 成功才读取网表。原理图未同步时会跳过依赖它的 PCB DRC，PCB 的叠层等独立证据仍可保留。未取得有效网表的交接会返回 `blocked`，原因与步骤保存在 `runtime/evidence.json`。 [本机屏障复验](../runtime-readiness.md)

MCP 宿主可调用 `run_handoff`，参数为 `project`、`assertions_file` 和 `output_dir`。返回内容含门禁状态及作业目录，可直接用于上游流程分支。

| `gate.json` 的 `status` | 退出码 | 后续动作 |
| --- | --- | --- |
| `passed` | 0 | 当前版本的提交断言全部通过，继续流水线 |
| `rejected` | 1 | 将 `report.json` 中的违反项交回上游 |
| `blocked` | 2 | 处理 `stage` 和 `reason` 记录的输入、格式、取证、求值或版本问题 |
| `needs_review` | 3 | 将无法机械判定的条目转人工确认 |

进程被中断时，未写出 `gate.json` 的作业视为未完成。归档可用时仍可用 `run` 复查报告，放行以最新工程的 `handoff` 结果为准。项目断言可使用客户端取得的网表、原理图、PCB 和生产数据元信息。需要 XLSX 内容的断言应走准备好导出文件的 `run` 案例入口。

本机嘉立创 EDA 4.1.126 的 LDO 工程预设检查通过 5/5，覆盖网络连接、板框、层数、网表同步和 PCB 布通（`D1-1`、`D2-0` 至 `D2-3`）。RC 工程以 5 通过、3 违反返回 `rejected`。CLI 路径不可用时，交接会在格式预检阶段返回 `blocked`，并留存失败诊断。

### 工程版本自动复验

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard watch tmp/incoming --assertions docs/upstream-agent/acceptance.json --out tmp/jobs
```

每次保存完工程后，上游在收件目录内以新的版本名放好工程文件，最后在该版本目录创建 `.ready` 文件。官方构建器实验的 `--publish-ready` 参数会在成功构建后自动创建该标记。验收进程每个版本生成一个 `jobs/<版本>/gate.json`，在 stdout 输出一行对应的 JSON，可由上游用于流转。进程启动时载入一次断言集。同名版本已有作业目录时跳过，已中断的任务可用新版本目录重投。需要单次扫描时传 `--idle-timeout 0`。

本机实验使用同一个冻结的 RC 设计输入，从官方构建器生成两版新工程。首版宽度 945 mil，五条固定检查中 `RC-4` 板框断言违反；预定修正版回到 984 mil，五条通过。上游实验脚本收到首版门禁结果后自动发布修正版，两次均由同一个后台验收进程接收。重启扫描没有重复消费已处理版本。完整 RC 验收中的值与 DRC 仍以该案例原报告为准。[实验结果与两版哈希](revisions-result.json)

```powershell
python tools/exp_handoff_revisions.py --builder tmp/handoff-agent/easyeda-eprj3 --work tmp/rc-revision-test
```

### 社区 `easyeda-agent` 现场交接

在本机嘉立创 EDA 4.1.126 中启用社区连接器 `v1.25.0` 后，CLI 健康检查确认已连通。用官方构建器建立一个新的 RC 测试板，再让社区工具通过 `pcb outline-set` 和 `pcb save` 写入并保存两个板框版本。每次 `outline-get` 回读与磁盘上的 `.epcb2` 尺寸一致后，上游才发布工程。首版的目标板宽设为 945 mil，验收得到 `RC-4` 违反；上游脚本只在收到该项违反时提交预设的 984 mil 修正版，第二版用相同的断言文件通过 5/5。 [连接器实测、工程哈希与断言范围](community-connector-result.json)

另从零走线的 RC 布置草稿调用社区 `pcb route-short`，实际写入并保存了 5 段铜线，覆盖 `GND`、`IN` 和 `OUT`。第一次交接时 `.eprj3` 清单仍在变化，门禁拦截。关闭写入会话后重新验收，三网布通项通过，嘉立创 DRC 仍报告 `Import Changes / Netlist Error`，因此完整门禁为 5 通过、1 违反。 [实际布线与严格 DRC 记录](community-routing-result.json)

初始原理图与器件布局来自已有 RC 设计输入。社区工具从空白项目完成选型、原理图及布局的过程仍需单独验证。 [社区连接器安装与 CLI 文档](https://github.com/zhoushoujianwork/easyeda-agent/blob/v1.25.0/docs/quick-start.md)

重新生成工程时，取得 [官方 eprj3 Skill](https://github.com/easyeda/easyeda-eprj3-skill) 的 `acb1ed3a8c25cd4365cff95198885e46902b054d`，并在同一目录下将 [官方格式资料](https://github.com/easyeda/easyeda-pro-format-skill) 检出为 `easyeda-pro-format`，版本 `fd1cfea3aa6c2bfcb98f13f3ea04a6ee94602704`。构建时可直接用本轮冻结的 `design.json`。需要重跑模型布局时，先配置 `ZEOAPI_API_KEY`，再执行以下命令。

```powershell
python tools/exp_upstream_handoff.py --builder tmp/handoff-agent/easyeda-eprj3 `
  --output tmp/rc-upstream-new --prompt docs/upstream-agent/prompt.txt `
  --provider zeoapi --model gpt-6.2-sol
```

工程生成用到的官方 eprj3 Skill 和模板采用 [MIT 许可证](https://github.com/easyeda/easyeda-eprj3-skill/blob/acb1ed3a8c25cd4365cff95198885e46902b054d/LICENSE)。
