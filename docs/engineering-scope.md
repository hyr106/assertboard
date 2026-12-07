# DFM 取证与修复交付范围

## DFM

2026-12-07 用官方 `lceda-pro 4.1.126` 在 `breath-led` 工程副本上重新采集。`PCB1` 的 `eda.pcb_Dfm.getDfmAvailability()` 返回 `available=false`、`reason=NOT_PRIVATE`、`buildType=unknown`。同一会话取到了原理图、PCB、两侧网表、BOM、贴片坐标与 Gerber 的数据。DFM 在这个环境中标为**需人工确认**，可复查返回值与工程清单哈希。[受支持的取证与修复结果](engineering-scope-result.json)

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard runtime cases/breath-led --out tmp/breath-led.runtime.json
```

运行时证据的 `pcb.pcbs[].dfm` 字段保存接口的可用性。能使用私有化构建时，需要再运行对应 DFM 检查并归档结果，才可以声明具体规则通过。

## 修复与工程写回

本次交付包括违反项定位、分级提案、受影响的器件与交付物，以及将机械提案应用到副本后的回归报告。案例 1 的 9 条提案中，3 条可在副本上机械验证，6 条需要人工设计。实际工程的值、封装、选型和布线由设计人员在嘉立创 EDA 专业版中确认后修改，再重新导出并运行验收。

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard repair cases/breath-led --regress --json tmp/repair.json --md tmp/repair.md
```

本轮回归尝试应用 `B1-3`、`B1-4a` 和 `B1-4b`，新增 `B1-15c`（BOM 与网表封装不一致）和 `B1-27`（换值或换封装后未重新选型），回归判为未通过并返回 3。原始案例清单哈希前后一致。Source API 工程写回留待未来验证。[修复实验](repair/experiment.md)
