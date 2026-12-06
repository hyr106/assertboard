# 设计意图：官方四层板 AI 设计教程参考工程（PROMPT BADGE rev3）

本案例是项目简述 4(a) 的落地：**用官方教程的参考工程检验 AssertBoard 能否在零人工介入下给出可执行的验收报告**。

## 1. 工程来源与许可

| 项 | 值 |
|---|---|
| 来源仓库 | `https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai` |
| 路径 | `board/rev3-4layer` |
| 固定 commit | `84560a02a06ae3804fc7fb548f816f890463e947` |
| LICENSE | **无**（上游仓库未附许可） |
| 官方教程 | <https://oshwhub.com/article/article_lbarnkya> |

因为上游无 LICENSE，本仓库**不搬运工程文件与导出产物**，只归档：

- 验收报告与断言判定结果；
- 派生事实（器件数、网络数、LED 矩阵行列组合、覆铜网络、导出文件大小等）；
- 工程源文件的逐文件 SHA-256 与整体清单哈希（`runtime/evidence.json` 的 `project_files` / `project_sha256`）。

复现取证：按上表 commit 拉取工程后执行

```powershell
python -m assertboard runtime cases/prompt-badge-4layer --project <工程目录>
```

归档证据里带 `external_project: true` 与 `upstream`，本地没有工程文件时仍可用归档证据判定（`load_archived` 会跳过工程哈希核对并在 `note` 里写明）。

## 2. 这块板子是什么

PROMPT BADGE rev3 —— 32×8 LED 矩阵徽章，四层板。

- 主控 CH32V203C8T6（LQFP-48）
- 两颗 HT16K33A-28SOP 驱动左右各 16 列
- LSM6DS3TR-C 六轴传感器
- ME6211C33M5G-N 3.3V LDO、Type-C 供电与充电、保险丝 ASMD1206-075
- 12 MHz 晶振、三个按键、1×4 SWD 排针
- 256 颗 LED（位号 `LED1..LED256`）

## 3. 官方验收清单（原文要点，来源：四层板 AI 设计教程）

1. **外形**：96.5 × 49.5 mm（3800 × 1950 mil）。
2. **叠层**：L1 信号 / In1 GND / In2 5V / L4 信号。
3. **DRC**：打开 PCB 跑一遍设计规则检查，报告应为 0 个错误。
4. **BOM**：每颗料都有立创编号，并且嘉立创贴片库有货。参考工程是 294 个器件；BOM 导出 295 行，多出来的是只放在 PCB 上的 U6 嘉立创二维码。
5. **导出**：Gerber（通常是压缩包）、BOM（CSV/XLSX）和坐标文件都要存在且非空。
6. **原理图**：256 颗 LED、两颗 HT16K33A、CH32V203C8T6、12 MHz 晶振、USB-C、保险丝、ME6211、LSM6DS3TR-C、三个按键、1×4 SWD 排针。
7. **网表**：人工核对网表是否正确；AI 生成的原理图可能有连接错误，每次生成的网表也可能不同。

## 4. 本项目追加的交付要求

以下三条不是官方清单原文，而是本项目在案例 1 中已经由设计方确认过的交付要求，这里一并适用：

- **ERC 无 error / fatalError**（warning 列入证据，不判违反）；
- **换值或换封装后必须重新选型**：器件的立创编号必须与它在工程里的值 / 封装 / 型号自洽；
- **原理图器件不得重叠**（画布包围盒判据）。

## 5. 已知的口径差（本案例要暴露的东西，不是要掩盖的东西）

1. **DRC 不为 0**：官方清单写「应为 0 个错误」，但参考工程实测 `state=failed`、`totalCount=1`，
   唯一一条是 `Netlist Error / Import Changes`（PCB 与原理图网表不一致），根因正是官方自己写明的
   「只放在 PCB 上的 U6 嘉立创二维码」。因此本案例用**两条断言**表达：
   - 严格口径（`pcb_drc_detailed_clean`）如实判 FAIL；
   - 豁免口径（`pcb_drc_groups`，`ignore_groups=["Netlist Error"]`）判 PASS，并把豁免写在参数里。
2. **「BOM 导出 295 行」CLI 复现不了**：`getBomFile` 只能导出**按物料分组**的 BOM（19 行、数量合计 295）。
   因此断言比的是「数量合计 = 网表器件数」，并在证据里同时给出分组行数，避免把口径差当成缺陷。
3. **「贴片库有货」无 API 可取证**：`lib_Device.getByLcscIds` 返回的 `otherProperty` 不含任何库存字段。
   本案例只验「编号非空 + 编号能在系统库查到属性」，库存落 `manual_confirm`，**不把查不到库存写成有货**。
4. **U6 无立创编号**：PCB 侧严格口径的编号覆盖断言会 FAIL，豁免 U6 的那一条 PASS。

## 6. 取证方式

本案例是 `runtime_only`：仓库里没有网表与导出目录，全部断言依据 `lceda-pro` CLI 在编辑器内取回的运行时证据
（`cases/prompt-badge-4layer/runtime/evidence.json`）。为避免把整份网表落进仓库，
只有 `project.production_detail_prefixes` 声明的前缀（`LED`）保留引脚级明细，其余器件只留 BOM 级属性。
