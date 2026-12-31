# 赛事合规对照与提交清单

> 赛事：嘉立创EDA「AI驱动硬件开发工具生态热身赛」 · 赛道：**AI Agent**
> 报名立项/提交窗口：2026-12-03 – **2027-02-12**；评审公示：2027-03-01 – 03-08
> 本文件按赛事页公开规则逐条对照本仓库，只写可核验的证据，不写推断。
> 规则原文以赛事页为准：<https://oshwhub.com/activities/ai-hardware-tool-ecosystem>

## 一、一键自检

```bash
python tools/check_submission.py            # 全量：文件/README/验收表/pyproject + 19 个案例实跑
python tools/check_submission.py --skip-run # 静态检查（CI 每次推送都跑这一档）
```

2026-12-31 本机复核：静态 **25/25**、全量 **44/44** 全部通过（含 CI 工作流 YAML 合法性与文档数字与现行基线一致；全量测试 1823 项全绿）。其中案例实跑输出：

| 案例 | 条数 | PASS | FAIL | UNVERIFIABLE |
|---|---|---|---|---|
| breath-led | 59 | 43 | 9 | 7 |
| crystal-guard-min | 2 | 2 | 0 | 0 |
| dfm-prod-min | 70 | 66 | 0 | 4 |
| diff-pair-min | 2 | 2 | 0 | 0 |
| eight-layer-hs | 25 | 25 | 0 | 0 |
| hv-creepage-min | 2 | 2 | 0 | 0 |
| i2c-address-shared | 1 | 1 | 0 | 0 |
| i2c-pullup-min | 42 | 39 | 0 | 3 |
| ldo-3v3-min | 66 | 61 | 0 | 5 |
| led-matrix-min | 2 | 2 | 0 | 0 |
| mounting-holes-m3 | 3 | 3 | 0 | 0 |
| official-6layer-esp32p4 | 15 | 12 | 1 | 2 |
| power-snapshot-min | 11 | 10 | 1 | 0 |
| prompt-badge-4layer | 21 | 17 | 2 | 2 |
| qfn-fanout-min | 2 | 2 | 0 | 0 |
| schematic-blocks-min | 19 | 19 | 0 | 0 |
| six-layer-hs | 26 | 26 | 0 | 0 |
| smt-fiducial-min | 2 | 2 | 0 | 0 |
| upstream-rc-filter | 15 | 12 | 3 | 0 |> FAIL 不是缺陷：`breath-led` 的 9 条 FAIL 是仓库刻意保留的真实设计缺陷（U2 缺 RB、VCC 无供电来源等），
> `prompt-badge-4layer` / `upstream-rc-filter` 是外部工程的真实问题，用于证明「工具能检出问题」。

## 二、规则逐条对照

### A. 报名与项目资格

| 规则 | 现状 | 证据 | 状态 |
|---|---|---|---|
| 每人仅报名一次、只提交一个项目 | 单仓库单项目；模型数量与案例数量不拆分投稿 | 本仓库 | ✅ 需你在报名页确认 |
| 每个项目只选一个赛道 | 本项目为 **AI Agent 赛道**（CLI/Skill/MCP 三种交付形态） | `README.md` 第一、七节 | ✅ 需你在报名页确认 |
| 赛事期间新立项，不接受已有项目 | 2026-12-04 立项，仓库赛事期间新建 | `git log` 首个提交、`docs/practice-log.md` | ✅ |
| 原创、不侵犯第三方知识产权 | 自有代码 MIT；外部工程只归档报告与哈希，不搬运工程文件 | `LICENSE`、`README.md` 第九节、`docs/official-4layer/` | ✅ |

### B. 作品提交材料

| 规则 | 现状 | 证据 | 状态 |
|---|---|---|---|
| GitHub 公开仓库，评审期间可访问 | `https://github.com/hyr106/assertboard` 公开可访问 | GitHub 页面 | ✅ |
| 中文 README + 目标验收表 | README 1440 行；验收表 1346 行 | `README.md`、`docs/acceptance-table.md` | ✅ |
| 真实、连续的 Commit/PR 记录 | 2026-12-04 起逐次提交，无临期一次性上传 | `git log` | ✅ |
| 至少 3 个可运行案例 | **19 个**（双层/四层/六层/八层/外部工程/最小板/官方六层示例/快照案例与 7 个确定性几何/矩阵夹具） | `cases/*/assertions.json` | ✅ |
| README 写明安装、运行命令、各案例预期结果 | 第三节「安装与运行」含三种运行方式与预期结果表 | `README.md` 第三节 | ✅ |
| 项目演示视频，清晰展示实际功能 | 已发布 v1 阶段演示（B站/抖音/快手/小红书） | `README.md` 赛事要求表 | ⚠️ 最终版待补 |
| 视频内容含：使用场景 / 操作演示 / 完成情况（含限制与复现） | 脚本已按赛事要求逐条对齐并做语速校验 | `docs/demo-video/` | ⚠️ 需核对成片是否覆盖三项 |
| README 与视频简介保留官方话题 `#嘉立创EDAAI生态热身赛`（社媒 `AI` 前无空格） | README 顶部已完整保留 `#嘉立创EDAAI生态热身赛` 与 `#嘉立创EDA AI生态热身赛` | `python tools/check_submission.py` | ✅ README 通过；视频平台请点选无空格官方可跳转话题 |

### C. AI Agent 赛道接入要求

| 规则 | 现状 | 证据 | 状态 |
|---|---|---|---|
| 接入模型（云端 API / Agent 宿主 / 本地模型） | 16 家厂商零依赖接入，含本地免 Key `ollama` | `src/assertboard/llm/provider.py`、`assertboard doctor` | ✅ |
| 可复现运行记录，至少验证一家厂商 | 已真机实测 **5 家厂商 7 个模型**，运行记录与命令齐全 | `docs/model-runs/` | ✅ |
| 注明模型名称及版本、测试样例、预期结果、运行命令 | 每份运行记录含 `provider/model/commands/quality` | `docs/model-runs/*/quality.md`、`*.record.json` | ✅ |
| 同一作品版本 + 同一组样例验证不同厂商 | 反盲区一轮：5 厂商 6 模型跑同一 `cases/breath-led` + 同一批 13 种注入缺陷 | `docs/model-runs/breath-led-anti-blindspot/quality.md` | ✅ |
| 只统计实测通过的厂商，同厂商只计一次 | 记录按厂商去重，未通过项如实标注 | 同上 | ✅ |

### D. 评审可配合项

| 规则 | 现状 | 证据 | 状态 |
|---|---|---|---|
| 可进行功能测试与真实性核验 | `python tools/check_submission.py` 一键复现；`assertboard doctor` 自检环境 | `tools/check_submission.py` | ✅ |
| 干净环境可按 README 跑通 | 2026-12-10 在 `python -m venv` 新环境 `pip install .` 后 `assertboard --version` / `run cases/breath-led` 实测通过（零运行期依赖） | 本轮实测 | ✅ |

## 三、提交前必须处理（按优先级）

1. **把本地未提交改动提交并推送**（当前 `main` 与 `origin/main` 同步，但工作区有未提交内容）：
   - `src/assertboard/evidence/pcb.py`：LAYER 记录 `layerId` 缺失时的回退解析、SMD 焊盘极小占位孔径归零；
   - `src/assertboard/evidence/runtime.py`：多图页原理图取网表的续页逻辑；
   - `cases/official-6layer-esp32p4/`：**已补齐**（`intent.md` + 15 条断言，12 PASS / 1 FAIL / 2 UNVERIFIABLE），
     成为第 9 个可运行案例；配套新增 `params.pcb_name` / `params.sch_name` 以支持多板 / 多原理图工程。
   - 本轮工程加固（`docs/engineering-hardening-20261210.md`）：去重、闭包修复、PCB 诊断、ruff 门禁。
2. **最终版演示视频**：现发布的是 v1 阶段版本，未覆盖 140 类断言、6/8 层高速板、交互式 HTML 报告、
   `handoff`/`watch` 门禁与 MCP。按「完成情况（已实现功能、现有限制、复现方法）」重录或补一条终版。
3. **视频简介/标题点选官方话题**：`#嘉立创EDAAI生态热身赛`（**`AI` 前无空格**，输入时点击平台提示的官方可跳转话题；README 已同时保留无空格与带空格写法）。
4. **API key 轮换**：真实运行用过的两把 key 曾出现在对话记录中，赛后轮换（README 第八节第 12 项）。
5. **人工核对基线**：14 份盲评表单仍待真人填写；未填就如实标注「人工项暂无实测」，不要写成已完成。

## 四、可在评审中主动展示的差异化证据

| 能力 | 一句话证据 |
|---|---|
| 真盲审而非自证 | 5 厂商全量复核案例 1+5 全部 74/74 条断言（370 次真实调用、0 失败、0 引擎翻转）；2026-12-17 再完成 `dfm-prod-min` 54 条 + `ldo-3v3-min` `D1-11` 盲审（55 条 × 5 = 275 次真实调用，0 失败/不完整，40 一致 / 15 分歧全部升级人工）；分歧只升级不改判 |
| 缺陷注入标尺 | 16 组统一基准 **144/144 非对照缺陷检出、预期断言 168/168 命中、0 次 UNVERIFIABLE、0 误报**（双层/六层/八层/最小板/DFM/I2C/共享地址/离线快照/多模块原理图/7 个几何与矩阵夹具）；`DEFECT_BENCHMARK_GUARD: PASS` |
| 判定不臆造 | 证据缺失一律 `UNVERIFIABLE`；网表损坏时依赖网表的断言降级 `ERROR`，不误报成板子缺陷 |
| 现场取证 | `lceda-pro 4.1.128` 下 8 步原始 CLI JSON 逐条落盘，`gate.json` 双向索引 |
| 可复现 | 零运行期依赖；`tools/check_submission.py` 一条命令跑完 19 个案例 |
