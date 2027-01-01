# AssertBoard —— 面向「AI 参与画原理图与 PCB 之后、投板之前」的独立板级验收 Agent

它不生成设计，只独立审计工程文件：把自然语言设计意图、数据手册要点与评审 Checklist 转为**可判定、可定位、可复核、可回归验证**的投板前断言关卡。

## 【为什么做它】

ERC/DRC 只能查规则违反，查不出「与设计意图不符」：阻值/封装错、上拉缺失、电源网络无供电来源、I2C 地址冲突、换值未重新选型、换层缺回流过孔等。案例 1 双 555 呼吸灯板在 **ERC 0 error、DRC 0 项错误**的情况下，AssertBoard 直接拦截了 **9 处真实缺陷**（含 LED 常亮不呼吸、VCC 仅连 TP4056 使能脚而板内无供电来源）。

## 【核心能力（运行期零第三方依赖，Python ≥ 3.9 直接可跑）】

1. **144 类断言**：覆盖电路拓扑与总线防呆、功率/模拟/电源安全、高速多层 SI/PI、PCB DFM/高压安规/SMT 良率/结构限高、生产文件与 BOM/CPL 交叉核对、嘉立创 EDA 运行时取证及离线快照（供应/降额/热/SPICE）七大投板前验收域。
2. **引脚级双坐标系定位**：同时输出原理图图页坐标（引脚级校准）与 PCB 毫米坐标，定位直指故障焊盘。
3. **真盲审多模型交叉验证（`crosscheck --blind`）**：多厂商模型不看引擎判定、仅凭原始工程摘要（含 4.12/4.13 精确几何实测）与过滤判定词的意图摘录独立复核，`--conflict-recheck` 自动澄清理由与结论自相矛盾，分歧自动升级人工复核，**引擎判定零翻转**；已实测 5 家厂商 7 个模型（16 家零依赖适配），144 类断言盲审覆盖台账 **144/144 类已覆盖（95 类 5 厂商 + 49 类待阶段 4 补满）**。
4. **分级修复提案与人工确认 Source API 门禁**：修复分 `mechanical` / `needs_decision` / `needs_design` 三级并列连带影响，经人工确认后仅在**工程副本**执行回归与格式校验，出现新增违反立即以退出码 3 阻断，且严格不暴露给 MCP 宿主。
5. **三种交付形态**：独立 CLI + Agent Skill + 零依赖 stdio MCP；支持上游画板 Agent 无人值守交接（`handoff` / `watch`），每步 `lceda-pro` CLI 原始 JSON 落盘留证。

## 【真实工程与量化验证】

- **19 个可运行案例**：含离线快照证据案例 `power-snapshot-min`（5V→3.3V LDO + AO3400A 负载开关纯网表，归档真实 LCSC 商品页解析供应快照、真实 PDF 抽取手册快照与 ngspice-41 `.op` 工作点，11 条断言 = 10 PASS / 1 FAIL / 0 UNVERIFIABLE，验证供应、降额、热余量与 SPICE 工作点并接入多模型盲审）、官方教程四层徽章板（96.5 × 49.5 mm / 294 器件 / 256 颗 LED 8×32 矩阵）、**官方六层 AI 设计示例 pix-esp32-p4**（作者自述「首板一把过」，本工具独立复核出 DRC 网表不一致：12 PASS / 1 FAIL / 2 需人工确认）、I2C 地址冲突、上游画板 Agent 交接、自建 **6 层高速板（26/26 PASS）** 与 **8 层高速板（25/25 PASS）**，以及 DFM/生产文件案例 `dfm-prod-min`（70 = 66 PASS / 0 FAIL / 4 UNVERIFIABLE）、真实 M3 安装孔案例 `mounting-holes-m3`（3/3 PASS）、纯网表原理图覆盖夹具 `schematic-blocks-min`（57 器件，覆盖 18 类原理图断言场景）与 SMT Mark 点 / 晶振净空 / QFN 扇出过孔 / 高压安规净距 / 差分等长 / 8×32 LED 矩阵六个确定性夹具；
- **17 组缺陷注入统一基准：152 / 152（100%）非对照缺陷检出，预期断言 176 / 176 命中、0 次 UNVERIFIABLE，对照组 0 误报**（覆盖全部 17 个含本地文件案例：网表、BOM、CPL、Gerber、PCB 几何、旋转焊盘/圆弧精确净距、多层盲埋孔、离线快照与运行时证据）；
- **全量回归：2005 项全绿**（2026-12-31 本机复核；本机 PATH 有 `lceda-pro` 时含 3 项官方格式交叉验证，无客户端环境该 3 项自动跳过）；
- 模型侧：已真机实测 **5 家厂商 7 个模型**；跨双层/六层/八层板 **8 次真实生成全部 0 参数定义 `ERROR`**，三板型 31 种注入缺陷累计检出 30–31 / 31，运行记录、命令与预期结果全部归档。

## 【三行零依赖复现】

```bash
git clone https://github.com/hyr106/assertboard.git && cd assertboard
PYTHONPATH=src python -m assertboard kinds
PYTHONPATH=src python -m assertboard run cases/six-layer-hs --quiet   # 退出码 0：6 层板 26/26 PASS
```

> 想看不通过的案例：`PYTHONPATH=src python -m assertboard run cases/breath-led` —— 退出码 **1** 表示检出了 9 处真实设计缺陷（这是预期行为，不是工具故障）。

开源仓库（含中文 README、目标验收表、运行记录与实测案例）：
<https://github.com/hyr106/assertboard>

#嘉立创EDAAI生态热身赛
#嘉立创EDA AI生态热身赛
#嘉立创EDA CLI API AI硬件开发工具生态热身赛
