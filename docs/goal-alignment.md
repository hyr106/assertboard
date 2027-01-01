# 立项目标 × 实现现状 对照（2026-12-10）

> 依据：项目立项书「场景与痛点 / 核心功能 / EDA 接入方案 / 预期交付与验证」四节。
> 原则：只写仓库里能点开核对的证据；未做到的写「差距」，不写成「已实现」。
> 2026-12-31 复核：全量测试 **1997 项全绿**，`python tools/check_submission.py` 静态 **25/25**、全量 **44/44**；断言规格可用 `assertboard kinds --json` / `--describe <kind>`（MCP 同名工具带 `describe` 参数）查询。

## 一、逐条对照

### 1. 场景与痛点

| 目标 | 现状 | 证据 | 判定 |
|---|---|---|---|
| ERC/DRC 查不出「与设计意图不符」 | 案例 1 在 ERC 0 error / DRC 0 项错误下被拦下 9 条真实违反 | `cases/breath-led`（59 条 = 43 PASS / 9 FAIL / 7 UNVERIFIABLE；`B1-27` 自 2026-12-16 起为 UNVERIFIABLE） | ✅ |
| 把验收变成可判定、可复核、可定位的断言 | 144 类断言 + 双坐标系定位 + 证据文本 | `assertboard kinds`；`enrich_location` | ✅ |

### 2. 核心功能

| 目标 | 现状 | 证据 | 判定 |
|---|---|---|---|
| （1）意图 → 断言生成，带来源与判定条件 | `assertboard generate`：类型/自洽校验、零定义 ERROR dry-run、意图路由 | `llm/generate.py`、`llm/prompt.py`、`docs/model-runs/` | ✅ |
| 与手写断言集在同一批注入缺陷上量化比较 | `assertboard quality`：13 种注入缺陷为标尺，多套断言集对比 | `docs/assertion-quality/report.md` | ✅ |
| 无意图依据的断言不加 | 案例 3 的去耦距离断言明确不进任何案例，由测试锁住 | `tests/test_pcb_pad_distance.py::test_not_used_by_any_case` | ✅ |
| （2）CLI + `.eprj3` 读回真实数据 | 网表 / 器件 / 封装 / 焊盘 / DRC / 生产文件 / 运行时证据 | `evidence/`、`runtime/evidence.json` | ✅ |
| DRC / **DFM** 结果 | **DRC 已取证；DFM 只探测可用性，个人版返回 `NOT_PRIVATE`，无 DFM 判定断言** | `evidence/runtime.py`（仅 `getDfmAvailability`）；`README.md`「DFM 在个人版不可用，不列入验收承诺」 | ⚠️ **表述需收窄** |
| 取证不足返回「需人工确认」 | 网表损坏 → 依赖断言 `ERROR`；PCB 解析失败 / 铺铜未建模 → `UNVERIFIABLE` | `tests/test_robustness.py`、`tests/test_module_hygiene.py` | ✅ |
| （3）多模型交叉验证、分歧升级、零翻转 | `crosscheck --blind`：5 厂商 25/25 真实调用，零翻转；矛盾自动标记 | `docs/crosscheck-runs/blind-5vendor-breath-led/` | ✅ |
| 「计划接入 MiniMax 等」 | **已完成**：16 家厂商零依赖适配，实测 5 家 7 个模型（含 MiniMax `minimax-m4`） | `src/assertboard/llm/provider.py`、`docs/model-runs/` | ✅（原文是「计划」，已过期） |
| （4）定位 + 分级修复 + 写回前人工确认 + 副本回归 | 三级提案、`--confirm-proposal`/`--confirmed-by` 门禁、副本格式校验与全量回归、新增违反退出码 3 | `repair.py`、`repair_source.py`、`docs/repair/experiment.md` | ✅ |
| （5）不生成设计，只做下游验收 | 与画板 Agent 的边界写在 README 与验收表 | `README.md` 第二节、`docs/acceptance-table.md` | ✅ |

### 3. EDA 接入方案

| 目标 | 现状 | 证据 | 判定 |
|---|---|---|---|
| `doctor` → `open --path` → `invoke` → `session close --destroy` | 全部落在 `runtime.py`，会话即用即销、工程在副本上打开 | `evidence/runtime.py:967`、`:1153` | ✅ |
| `eda.sch_*` / `pcb_*` / `lib_*` / `dmt_*` 取证 | 8 页原理图 / 2 块 PCB / 53 颗器件库的现场证据 | `cases/official-6layer-esp32p4/runtime/evidence.json` | ✅ |
| `doc api` / `doc format` 查签名与规范 | **代码里没有调用**；这是开发期人工核对方式，不是工具链路的一部分 | 全仓 grep 无 `doc api` 调用 | ⚠️ 措辞需改为「开发期用官方文档核对」 |
| 官方 `format validate` 交叉验证 | 实现为第 27 类断言；本机 40 项测试需 `lceda-pro` 在 PATH | `evidence/format_check.py`、`tests/test_format_crosscheck.py` | ✅（本机跳过 3 项） |
| 等待屏障 / 每步 JSON 落盘 | `waitForReady` / `waitForAllDocsConsistent` / `waitForPersistReady`；`runtime/steps/*.json` | `evidence/runtime.py`、`cases/*/runtime/steps/` | ✅ |
| DFM（`IPCB_DfmCheckOptions/Result`） | **未实现判定**，仅可用性探测；个人版不可用 | 同上 | ❌ 需从目标里删掉或标为「视构建而定」 |

### 4. 预期交付与验证

| 目标 | 现状 | 证据 | 判定 |
|---|---|---|---|
| GitHub 公开仓库 + 中文 README + 验收表 + ≥3 案例 + 连续记录 | 公开仓库；**19 个可运行案例**；README 与验收表齐全 | `tools/check_submission.py` | ✅ |
| CLI + Skill + MCP | 三种形态齐全，MCP 15 工具严格只读 | `mcp/assertboard_mcp.py`、`skill/assertboard/` | ✅ |
| 演示视频 | v1 阶段版已发布；**最终版未录** | `README.md` 赛事要求表 | ⚠️ 待补 |
| （a）官方四层板对齐公开检查清单 | 21 条断言覆盖板尺寸/叠层/DRC/ERC/器件重叠/网表同源/LED 矩阵/立创编号/重新选型/生产文件 | `cases/prompt-badge-4layer/assertions.json` | ✅ 覆盖 |
| 官方四层板全部通过？ | **否**：17 PASS / **2 FAIL** / 2 UNVERIFIABLE（严格口径；`PB-21` 自 2026-12-16 起为 UNVERIFIABLE） | 见下方「如实结论」 | ⚠️ 表述需如实 |
| （b）注入缺陷全部检出、对照零误报 | 17 组统一基准 **152/152（100%）**，预期断言 176/176 命中、0 次预期 UNVERIFIABLE，对照组 0 误报 | `docs/defect-injection-unified/summary.json` | ✅ |
| （b）与「单模型自查」基线对比 | 已做：`deepseek-chat` 10/13、`gpt-6.2-astra` 12/13，引擎 13/13 | `docs/baselines/single-model/` | ✅ |
| （b）与「人工核对」基线对比 | **未完成**：14 份盲评表单 0 份填写，评分器就绪 | `docs/baselines/manual-pack/`、`README.md` 第 6 项 | ❌ 缺口 |
| （c）用 easyeda-agent 现场生成并零人工验收 | 已做：RC 低通案例 8 条断言 5 PASS / 3 FAIL | `docs/upstream-agent/` | ✅ |

## 二、必须如实修正的三处表述

### 1. DFM

原文：「…与 DRC/DFM 结果…」「DFM（`IPCB_DfmCheckOptions / Result`）」

事实：个人版客户端 DFM 接口返回 `NOT_PRIVATE`，工具只记录可用性，**没有任何 DFM 判定**。

建议改为：

> DRC 与 ERC 为实际取证项；DFM 仅探测接口可用性（个人版构建不可用），不列入验收承诺。

### 2. 官方四层板的验收结果

原文：「验收项对齐其公开检查清单：…DRC 为 0…每颗料有立创编号…」

事实（严格口径）：

| 断言 | 结果 | 原因 |
|---|---|---|
| PB-3 PCB DRC 0 违规 | **FAIL** | `Import Changes / Netlist Error`：原理图与 PCB 网表不一致（PCB 多出只放板上的 U6） |
| PB-18 PCB 每颗料有立创编号 | **FAIL** | U6 为嘉立创二维码封装，编号为空 |
| PB-20 贴片库有货 | **UNVERIFIABLE**（案例 5 归档时点） | 无库存查询 API；现提供离线供应快照 + `lcsc_supply_status` 断言，归档快照后可机械判定（见 [device-snapshots.md](device-snapshots.md)） |
| PB-21 换值/换封装必须重新选型 | **UNVERIFIABLE** | 267 个器件两侧均无 `Value` 属性，未能全部比对（2026-12-16 口径变更前为 PASS） |

同一工程的豁免口径 `PB-4` / `PB-19`（显式声明豁免 U6 与网表差异）为 PASS。

建议改为：

> 官方徽章板 21 条断言：17 PASS / 2 FAIL / 2 需人工确认。两条 FAIL 均为 U6 二维码封装所致
> （PCB 侧无立创编号、PCB 网表比原理图多 U6），严格口径如实判 FAIL；显式豁免 U6 后为 PASS。
> 豁免写法是否可接受由评审方确认——这本身就是「工具只报事实、不替设计方拍板」的体现。

### 3. `doc api` 与「计划接入」

- `doc api` / `doc format` 是开发期人工核对接口签名的方式，工具运行时只调用 `format validate`；
  若写成链路的一环，评委会以为工具自动查文档。
- MiniMax 等厂商**已经接入并实测**（16 家适配、5 家 7 模型），不应再写「计划接入」。

## 三、按立项目标，当前最该补的三件事

1. **人工核对基线**（目标 4(b) 明确要求）：14 份盲评表单需要真人填写；未填前只能标注「未完成」。
2. **最终版演示视频**（目标 4 交付物）：现有 v1 未覆盖 144 类断言、6/8 层板、HTML 报告与门禁。
3. ~~补完 `cases/official-6layer-esp32p4`~~ **已完成（2026-12-10）**：15 条断言 = 12 PASS / 1 FAIL / 2 UNVERIFIABLE（`P6-14` 自 2026-12-16 起为 UNVERIFIABLE）；
   独立复核出作者「首板一把过」之外的 DRC 网表不一致，并新增 `pcb_name` / `sch_name` 定向参数支持多板工程。

## 四、附：可复现命令

```bash
PYTHONPATH=src python -m assertboard run cases/breath-led            # 9 条真实违反
PYTHONPATH=src python -m assertboard run cases/prompt-badge-4layer   # 17/2/2
python tools/check_submission.py                                     # 44/44
```
