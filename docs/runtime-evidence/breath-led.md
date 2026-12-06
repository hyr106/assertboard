# 运行时取证能力验证：cases/breath-led

> **历史快照（2026-12-06 加注，未重跑）**：本文件是 `tools/exp_runtime_evidence.py` 产出的**能力验证实验**，
> 需要真实编辑器现场取证，因此**不随证据加细重跑**。其中的 `lcsc_reselection` 证据文本是
> **加细前格式**（只有「范围 / 可核对数 / 字段名 / 来源」一行摘要）；现行代码已按
> 「加细可复核的中间事实、不含属性原值」追加比对字段合计、差异项数、按字段覆盖与
> 「两侧均无该属性（不适用）/ 仅单侧有该属性（无法比对）」两类计数（见
> [`docs/crosscheck-runs/README.md`](../crosscheck-runs/README.md) 第四节之五）。
> 判定口径与结论不受影响。

- 客户端：`lceda-pro 4.1.126`；采集时间 2026-12-05T23:23:00
- 工程文件清单哈希：`fef5386db8fc1a20`
- 发现：图页 1 张、PCB 1 块

## 取证步骤

| 步骤 | 结果 | 说明 |
|---|---|---|
| copy | OK | 已复制工程副本到 C:\Users\ADMINI~1\AppData\Local\Temp\assertboard-runtime-h8polhmf\breath-led |
| open | OK | sessionId=18e76de7-4835-4212-8e9c-163ffecda9d3 |
| probe_env | OK | 编辑器 4.1.126，工程树就绪（第 7 次屏障），图页 1 / PCB 1 |
| probe_sch | OK | 图页 1 张 |
| probe_pcb | OK | PCB 1 块 |
| probe_library | OK | 查询 12 个编号，命中 12 个 |
| session_close | OK | sessionId=18e76de7-4835-4212-8e9c-163ffecda9d3 |
| cleanup | OK | 已删除临时副本 |

## 6 类断言在未改动工程上的结论

| kind | 判定 | 证据 |
|---|---|---|
| `sch_erc_clean` | **PASS** | 运行时 ERC：error 0 / fatalError 0 / warning 2；图页 1 张；来源 fresh（CLI 4.1.126）；warning：ERC warn / ATTRMATCHCODE：C4($1I19), C5($1I20), C6($1I21)；ERC warn / CHECKFLOATPIN：J1, J1, J1, J1, J1, J1, U3, U3 |
| `sch_component_no_overlap` | **FAIL** | 运行时器件重叠检查：检查器件 20 个，疑似重叠 1 对；来源 fresh（CLI 4.1.126） |
| `pcb_drc_gate` | **PASS** | 运行时 PCB DRC 门禁：PCB PCB1 门禁=True；checkDetailed state=passed totalCount=0 failedItems=0；来源 fresh（CLI 4.1.126） |
| `pcb_drc_detailed_clean` | **PASS** | 运行时 PCB DRC 详细结果：PCB PCB1 state=passed totalCount=0 failedItems=0；分组 Clearance Error=0、Clearance Error in the same footprint=0、Physical Error=0、Differential Pair Error=0、Connection Error=0、Netlist Error=0、Panel Interference=0、Creepage Error=0；来源 fresh（CLI 4.1.126） |
| `pcb_stackup` | **PASS** | 运行时叠层：PCB PCB1 铜层数=2，铜层序列=['TOP', 'BOTTOM']，总厚 62.994 mil；来源 fresh（CLI 4.1.126） |
| `lcsc_reselection` | **PASS** | 运行时库核对：范围 20 个器件，可核对 20 个，字段 ['Value', 'Supplier Footprint', 'Manufacturer Part']；来源 fresh（CLI 4.1.126） |

## 翻转验证：改值不换料号

把 C1（C19702）的值从 `10uF` 改成 `10uF（改值未换料号）`、立创编号保持不变后：

- `lcsc_reselection` 判定：**FAIL**
  - 期望 库内 C19702 的 Value = '10uF'；实际 工程内 Value = '10uF（改值未换料号）'

## 降级验证（`ASSERTBOARD_RUNTIME=off`）

| kind | 判定 |
|---|---|
| `sch_erc_clean` | **UNVERIFIABLE** |
| `sch_component_no_overlap` | **UNVERIFIABLE** |
| `pcb_drc_gate` | **UNVERIFIABLE** |
| `pcb_drc_detailed_clean` | **UNVERIFIABLE** |
| `pcb_stackup` | **UNVERIFIABLE** |
| `lcsc_reselection` | **UNVERIFIABLE** |

证据不可用时全部为 UNVERIFIABLE，没有任何一条被伪装成 PASS。
