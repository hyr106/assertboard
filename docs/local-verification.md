# AssertBoard 0.3.0 本机验收记录

## 2026-12-09 嘉立创 EDA Pro `4.1.128.eafc08c8` 全量复验（8 案例 / 120 类断言 / 902 项测试）

升级本机客户端至最新 **嘉立创 EDA 专业版 `4.1.128.eafc08c8`** 后，执行全链路复验：

- **环境与桥接体检**：`assertboard doctor` 返回 `READY`（Python `3.12.10`，`120` 类断言，`lceda-pro` `v4.1.128.eafc08c8` / `doctor=OK` / `connected=true` / `versionMatch=true`）。
- **官方格式交叉验证**：`tests/test_format_crosscheck.py` 在 `4.1.128` 下 **28/28 全绿**（含真实 CLI `format validate` 调用）。
- **现场运行时取证刷新**：在 `4.1.128` 下重新于副本打开并采集 `cases/six-layer-hs`（清单哈希 `0887d820761bb135`，8 步原始 JSON 全部落盘）与 `cases/eight-layer-hs`（清单哈希 `287f9064b3692961`，8 步原始 JSON 全部落盘）。
- **无人值守 `handoff` 现场复验**：`cases/upstream-rc-filter/project` 现场交接返回 `gate=rejected`（精准复现 5 PASS / 3 FAIL），自动产出 `report.html`、`repair-proposals.json` 与 7 步原始 CLI JSON；无原理图图页的纯 PCB 工程走 `handoff` 严格快速失败为 `blocked`，零伪装通过。
- **全仓 8 个案例判定结果（220 条断言，0 ERROR）**：

| 案例 | 通过 PASS | 违反 FAIL | 需人工确认 | 求值错误 ERROR |
| --- | ---: | ---: | ---: | ---: |
| 呼吸灯 `breath-led`（双层） | 38 | 9 | 6 | 0 |
| I²C 上拉 `i2c-pullup-min`（双层） | 32 | 0 | 3 | 0 |
| I²C 地址共享 `i2c-address-shared` | 1 | 0 | 0 | 0 |
| LDO `ldo-3v3-min`（双层） | 49 | 0 | 4 | 0 |
| 官方四层徽章 `prompt-badge-4layer` | 18 | 2 | 1 | 0 |
| RC 上游交接 `upstream-rc-filter` | 5 | 3 | 0 | 0 |
| 六层高速板 `six-layer-hs`（`4.1.128` 实采） | 24 | 0 | 0 | 0 |
| 八层高速板 `eight-layer-hs`（`4.1.128` 实采） | 25 | 0 | 0 | 0 |

- **全量回归与跨板型 4 厂商实测**：离线回归 **874 项全绿** + `test_format_crosscheck` **28 项全绿** = **902/902 全绿**；6 组缺陷注入累计 **64/64（100%）检出、0 误报**；6/8 层高速板 4 厂商真实模型生成全部 **0 参数定义 ERROR**，三板型 31 种缺陷累计检出 `gemini-4-neon` 31/31、`kimi-k3` 31/31、`minimax-m4` 30/31、`deepseek-chat` 30/31。

---

## 2026-12-08 历史基线（嘉立创 EDA 专业版 `4.1.126`）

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
