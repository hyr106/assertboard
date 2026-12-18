# 设计意图：SMT 光学定位 Mark 点最小案例（smt-fiducial-min）

## 板子做什么

本案例是一个**SMT 光学定位 Mark 点断言的最小回归工程变体**：PCB 由
`cases/dfm-prod-min` 的 `PCB1.epcb2` 复制而来，仅追加三颗独立 Mark 点器件
`FID1`、`FID2`、`FID3` 及其单焊盘表贴封装记录，用于验证
`pcb_fiducial_markers_present` 对 Mark 点数量、非共线性、距板边净距与最小间距的真实语义。

## SMT 定位 Mark 点

- 板上有 **3 颗** SMT 光学定位 Mark 点，位号为 `FID1`、`FID2`、`FID3`。
- 每颗 Mark 点为单焊盘圆形表贴铜盘，直径 **1.0 mm**，无钻孔，不接入任何电气网络。
- 任意两颗 Mark 点中心距 **>= 10.0 mm**，且三颗点**不得共线**（校准三角形面积 >= 1.0 mm²）。
- 每颗 Mark 点中心距板框边 **>= 3.0 mm**。

## 板框基准

- 板框尺寸 30 × 20 mm（0.1 mm 容差），由 `DFM-1` 一起回归验证。

## 不在本案例范围

- 本案例只验证 Mark 点断言与板框尺寸基准，不复用 `dfm-prod-min` 的网表/DFM/叠层等其他断言。
- `FID1`/`FID2`/`FID3` 为机械定位标记，不接入任何电气网络（`PAD_NET` 的 `padNet` 为空）。
- 生成脚本见 `tools/build_smt_fiducial_case.py`，可复现 PCB 变体。