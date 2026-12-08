# AssertBoard 0.3.0 本机验收记录

2026-12-08 在 Windows 和嘉立创 EDA 专业版 4.1.126 上，逐个重跑仓库六个案例，现场采证七份工程。两个 I²C 同总线工程分别作为对照与地址冲突变体。现场流程全部在副本上取证，源工程哈希前后一致。[完整汇总与工程哈希](local-verification-result.json)

| 案例 | 通过 | 违反 | 需人工确认 | 求值错误 |
| --- | ---: | ---: | ---: | ---: |
| 呼吸灯 `breath-led` | 38 | 9 | 6 | 0 |
| I²C 上拉 `i2c-pullup-min` | 32 | 0 | 3 | 0 |
| LDO `ldo-3v3-min` | 49 | 0 | 4 | 0 |
| 官方四层徽章 `prompt-badge-4layer` | 18 | 2 | 1 | 0 |
| RC 上游交接 `upstream-rc-filter` | 5 | 3 | 0 | 0 |
| I²C 地址对照工程 | 1 | 0 | 0 | 0 |
| I²C 地址冲突工程 | 0 | 1 | 0 | 0 |

四组缺陷注入分别检出 13/13、6/6、26/26 和 1/1，共 46/46。四组对照均无新增误报。官方徽章取证前核对了固定提交的五份工程文件哈希。[官方源工程说明](official-4layer/report.md)

在独立 Python 虚拟环境全新安装 0.3.0 wheel，确认 `assertboard --version`、归档案例和自带 `.eprj3` 的 `handoff` 均能运行。Codex App Server 在干净工作目录的项目级 `.agents/skills` 中发现了启用的 `assertboard`。模型执行 Skill 的自然语言流程需宿主账号和模型服务。本轮另通过 713 项回归测试。[Windows 安装命令](../README.md#windows-发布版快速验证) · [项目 Skill](../skill/assertboard/SKILL.md)

复跑时先获取并验证官方板源工程，再执行以下命令。报告目录分别保留现场证据、归档重跑、实际判定与注入变体。

```powershell
$env:PYTHONPATH = 'src'
python tools/fetch_official_4layer.py --dest tmp/official-release
python tools/verify_local_cases.py --work tmp/local-release-test `
  --official-project tmp/official-release/prompt-badge-4layer
```
