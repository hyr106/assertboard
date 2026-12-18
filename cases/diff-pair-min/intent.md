# 设计意图：差分对等长偏差最小案例（diff-pair-min）

## 板子做什么

本案例是**差分对等长偏差断言的最小回归工程变体**：工程文件由
`cases/dfm-prod-min` 复制而来，只在 PCB 文档中追加一个编辑器原生的焊盘对组
`DIFF_SDA_SCL`，含两条焊盘对：

- 正线：`J1:2 → U1:5`（SDA 网络）
- 负线：`J1:3 → U1:6`（SCL 网络）

用于验证 `pcb_diff_pair_skew` 读取编辑器量测的焊盘对最短导线长度并计算偏差的
判定语义。生成脚本见 `tools/build_diff_pair_case.py`。

## 等长要求

- 焊盘对组 `DIFF_SDA_SCL` 的正线与负线最短导线长度差须 `<= 4.0 mm`。
- 量测值来自 lceda-pro 编辑器对 `EDa.pcb_Drc.getPadPairGroupMinWireLength` 的运行时取证。

## 板框基准

- 板框尺寸 30 × 20 mm（0.1 mm 容差），由 `DP-BASE-1` 一起回归验证。

## 不在本案例范围

- 本案例只验证差分对等长偏差断言与板框尺寸基准，不复用其他 DFM/叠层/运行时断言。
- 焊盘对组仅用于语法/几何量测回归，不代表真实高速差分接口的阻抗或耦合要求；本案例不验证阻抗、耦合间距或信号完整性仿真。
- 由于运行期证据由本机 lceda-pro 采集，`pcb_diff_pair_skew` 在无 CLI 的环境中会按规格判为 UNVERIFIABLE（不会伪装通过）。