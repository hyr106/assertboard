# 案例：official-6layer-esp32p4（赛事官方「六层板 AI 设计示例」）

## 1. 来源与许可

| 项 | 内容 |
|---|---|
| 上游工程 | <https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb>（pix-esp32-p4） |
| 作者 | 立创开发板（嘉立创官方） |
| 开源协议 | MIT License |
| 上游时间 | 创建 2026-12-02，更新 2026-12-03 |
| 本仓归档 | **只归档运行时证据与逐文件 SHA-256**，不搬运工程文件（与案例 5 同口径） |
| 取证版本 | `lceda-pro 4.1.128`，采集时间 2026-12-09T23:15:43，commit 标识 `epro2-2026-12-09` |

## 2. 设计意图（唯一原文依据）

上游简介全文：

> 简介：我就向 AI 许了个愿，把手头的立创泰山派 10.1 英寸 MIPI 屏做成电脑副屏。
> PCB 怎么排、线怎么走，我没给任何专项提示词。但首板一把过。

由此可机械化的意图只有两类：

1. **功能意图**：这块板是把泰山派 10.1 英寸 MIPI 屏做成**电脑副屏**的 USB 显示板。
   因此它必须具备：主控（泰山派核心 ESP32-P4）、USB 接口、MIPI 屏 FPC 接口、程序存储 Flash 与主晶振。
2. **形态意图**：赛事页把它列为「六层板 AI 设计示例」，即主控板为 **6 铜层**。

> 「首板一把过」是作者自述，本案例的价值正在于**用工程文件独立复核这句话**，
> 而不是采信它。

## 3. 断言依据分级

| 级别 | 内容 | 对应断言 |
|---|---|---|
| A. 上游原文直接支持 | 6 铜层；USB 显示板必需的关键器件在位 | P6-01、P6-11 |
| B. 本项目通用交付要求（与案例 5 同口径，案例 1 已由设计方确认） | ERC 无 error、器件不重叠、每颗料有立创编号、换值/换封装重新选型 | P6-02、P6-03、P6-12、P6-13、P6-14 |
| C. 投板前通用前置条件 | 网表同源、全部网络布通、生产文件非空、BOM 数量与器件数一致、DRC | P6-04～P6-10 |
| D. 无法机械取证 | 贴片库库存 | P6-15（返回「需人工确认」） |

**刻意不加的断言（无意图依据）**：板尺寸、叠层厚度、铺铜接哪个网络、线宽/阻抗、
差分等长、测试点覆盖率等——上游没有给任何专项要求，按纪律不凭经验补断言。

## 4. 工程事实（仅记录，不作断言）

| 项 | 实测值 |
|---|---|
| 板子尺寸 | 1496.1 × 1181.1 mil（38.00 × 30.00 mm） |
| 铜层 | 总计 26 层，铜箔层 6 |
| 器件 | 134 个（顶层 54 / 底层 80），53 种物料 / 24 种封装 |
| 网络 | 80 个，未布线 0 |
| 焊盘 / 过孔 | 494 焊盘；237 个通孔，0 盲埋孔 |
| 铺铜 | 28 个区域 |
| 原理图 | 8 页（7 页属 `USB Display`，1 页 `P1` 属 `Schematic1`） |
| PCB | 2 块：`PCB1`（2 铜层）与 **`USB Display`（6 铜层，验收对象）** |

## 5. 预期结果

`PYTHONPATH=src python -m assertboard run cases/official-6layer-esp32p4` → **退出码 1**

| 汇总 | 数量 |
|---|---|
| 断言总数 | 15 |
| PASS | 13 |
| FAIL | 1（P6-04） |
| UNVERIFIABLE | 1（P6-15） |

| 断言 | 判定 | 说明 |
|---|---|---|
| P6-01 `pcb_stackup` | PASS | `USB Display` 铜层数 6，序列 TOP/SIGNAL×4/BOTTOM |
| P6-02 `sch_erc_clean` | PASS | 无 error / fatalError；`ATTRMATCHCODE` warning 已列在证据里 |
| P6-03 `sch_component_no_overlap` | PASS | `USB Display` 原理图无器件重叠 |
| P6-04 `pcb_drc_detailed_clean` | **FAIL** | DRC 报 `Import Changes / Netlist Error`：PCB 与原理图网表不一致 |
| P6-05 `pcb_drc_groups` | PASS | 豁免 `Netlist Error` 后其余分组为 0（口径写在参数里） |
| P6-06 `netlist_source_consistency` | PASS | 导出的两侧网表：器件集合一致、引脚级差异 0 |
| P6-07 `nets_all_routed` | PASS | 80 个网络，未布线 0 |
| P6-08 `manufacture_files_nonempty` | PASS | Gerber / 两侧 BOM / 坐标 / 两侧网表均非空 |
| P6-09 / P6-10 `bom_quantity_matches_components` | PASS | BOM 数量合计 134 = 两侧器件数 134 |
| P6-11 `key_part_present` | PASS | 5 个关键器件全部在位（U1 / J101 / J201 / U2 / X1） |
| P6-12 / P6-13 `lcsc_coverage` | PASS | 134 器件、53 个编号，缺编号 0，系统库命中 53/53 |
| P6-14 `runtime_lcsc_reselection` | PASS | 378 个字段比对、差异 0 |
| P6-15 `manual_confirm` | UNVERIFIABLE | 库存无 API 可取证，附 53 个编号的人工核对方法 |

## 6. 值得注意的矛盾（工具如实报出，不替设计方下结论）

- **P6-04 FAIL** 与 **P6-06 PASS** 同时成立：编辑器内 DRC 判定「PCB 与原理图网表不一致」，
  而导出到磁盘的两侧网表逐引脚一致。两者不矛盾——DRC 看的是**编辑器内**的网表状态，
  导出文件可能已是最新（或反之）。结论：投板前必须在编辑器里执行一次 Import Changes 复核，
  不能只看导出文件。
- 作者自述「首板一把过」，本工具给出的是「**13 项通过、1 项违反、1 项需人工确认**」，
  两者的差异正是独立验收存在的意义。

## 7. 复现

```bash
PYTHONPATH=src python -m assertboard run cases/official-6layer-esp32p4
python tools/check_submission.py          # 9 个案例全量实跑
```

运行时证据归档在 `runtime/evidence.json`（450 KB，含 12 步 CLI 原始返回），
由 `assertboard runtime cases/official-6layer-esp32p4` 在装有嘉立创 EDA 专业版桌面端的环境重新采集。
