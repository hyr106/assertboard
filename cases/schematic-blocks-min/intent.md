# 设计意图：多模块原理图覆盖夹具（`schematic-blocks-min`）

> 本案例是阶段 2 盲审扩面的**纯网表覆盖夹具**：用一块包含常见功能模块的虚拟原理图，
> 为尚无本地工程事实的原理图断言种类提供可本地复现、可盲审的最小工程数据。本案例只验
> 原理图网表语义，不包含 PCB、BOM/CPL/Gerber 或运行时取证，不作为真实投板产品。

## 1. 电源与充电

- Type-C 输入 `VBUS` 经 `U3`（TP4056 类充电管理）给单节锂电池 `BAT` 充电：
  `VBUS` 与 `GND` 之间跨接 `C1 = 10µF`；`BAT` 与 `GND` 之间跨接 `C2 = 10µF`。
- `U3` pin1（`TEMP`）接地以禁用温控；pin2（`PROG`）经 `R1 = 2kΩ` 到 `GND`，
  设定充电电流。
- `U2`（异步 Buck）由 `VIN_5V` 供电：pin1（`SW`）经功率电感 `L1 = 4.7µH` 连接到
  `VOUT_3V3`；pin2（`BST`）与 `SW` 之间跨接自举电容 `C3 = 100nF`；`SW` 与 `GND`
  之间接续流二极管 `D1`；pin5（`EN`）经 `R2 = 100kΩ` 上拉到 `VIN_5V`。
- `U4`（LDO）由 `VIN_5V` 产生 `VOUT_1V8`，输出经 `C8 = 10µF` 到 `GND`；
  pin3（`EN`）经 `R3 = 100kΩ` 上拉到 `VIN_5V`。

## 2. 分压与引脚电压

- `VOUT_3V3` 经 `R4 = 10kΩ` 与 `R5 = 10kΩ` 到 `GND` 分压，中点为 `FB_1V65`；
  分压比 `R_bot / (R_top + R_bot)` 应在 `[0.49, 0.51]` 内（标称 0.500）。
- `U1` pin3（`VDD`）接 `VOUT_3V3`；该 3.3 V 电源轨声明电压区间为 `3.135–3.465 V`
  （±5%），而 `U1` pin3 允许输入电压区间为 `3.0–3.6 V`，实际供电区间应落在允许范围内。

## 3. 复位、启动与时钟

- `U1` pin1（`NRST`）接复位网络 `NRST`：`R6 = 10kΩ` 上拉到 `VOUT_3V3`，
  `C4 = 100nF` 到 `GND`，构成 RC 上拉滤波网络。
- `U1` pin2（`BOOT0`）接入 `BOOT0` 网络，并经 `R7 = 10kΩ` 下拉到 `GND`；
  `BOOT0` 不得直接短接 `GND`，必须经电阻下拉。
- `Y1` 晶振 pin1/pin2 分别接 `OSC_IN`/`OSC_OUT` 并连到 `U1` pin5/pin6；
  两端各接 `C5 = C6 = 22pF` 负载电容到 `GND`，两侧容值一致，偏差不超过 5%。

## 4. 调试、串口与 USB

- SWD 调试座 `J1` 完整引出 `SWDIO`（pin1）、`SWCLK`（pin2）、`GND`（pin3）与
  `VOUT_3V3`（pin4）；`U1` pin7/pin8 分别接 `SWDIO`/`SWCLK`。
- UART 接口 `J2` 与 `U1` 交叉连接：`J2` pin1（`RXD`）接 `U1` pin9（`TX`）所在的
  `UART_TX` 网络；`J2` pin2（`TXD`）接 `U1` pin10（`RX`）所在的 `UART_RX` 网络。
- `UART_TX` 与 `UART_RX` 各接一只对地 TVS：`D2` 跨接 `UART_TX–GND`，
  `D3` 跨接 `UART_RX–GND`。
- USB 连接器 `J3` 的 `D+`（pin3）与 `D-`（pin2）分别经 `R8 = R9 = 22Ω` 串联匹配
  电阻接 `U1` pin11（`USB_DP`）与 pin12（`USB_DN`），正负两侧阻值对称。

## 5. 差分总线、模拟与音视频

- CAN 收发器 `U5` 的 pin1（`CANH`）/pin2（`CANL`）引出到连接器 `J4`；
  `CANH` 与 `CANL` 之间跨接 `R10 = 120Ω` 终端匹配电阻。
- 音频 DAC `U6` pin1（`AUDIO_OUT`）经 `C7 = 1µF` 串联隔直耦合电容接音频 Codec
  `U7` pin1（`CODEC_IN`）。
- 检流电阻 `R11 = 10mΩ` 接在 `ISENSE_P` 与 `ISENSE_N` 之间并引出到 `J5`；
  电流采样放大器 `U8` pin1（`IN+`）接 `ISENSE_P`、pin2（`IN-`）接 `ISENSE_N`。
- 运放 `U9` pin2（`IN-`）与 pin3（`OUT`）之间接 `R12 = 10kΩ` 负反馈电阻，
  不得开环或直接短接。

## 6. 功率驱动、SPI 与 SD

- `U1` pin22（`PWM`）经 `R13 = 100Ω` 栅极限流电阻接 `Q1` pin1（`GATE`）；
  `Q1` pin1（`GATE`）经 `R14 = 10kΩ` 栅-源泄放电阻接 `GND`；`Q1` pin2（`SOURCE`）
  接 `GND`，pin3（`DRAIN`）经负载 `R15 = 100Ω` 接 `VOUT_3V3`。
- SPI 主机 `U1`（SCK=pin13、MOSI=pin14、MISO=pin15）连接两颗从机：
  `U10`（pin1 SCK、pin2 MOSI、pin3 MISO、pin4 CS）片选接 `U1` pin16 的 `SPI_CS0`；
  `U11` 同样引脚定义，片选接 `U1` pin17 的 `SPI_CS1`；两颗从机片选网络互相独立且不悬空。
- SD 接口 `J6`：`CMD`（pin1）、`CLK`（pin2）、`D0`（pin3）、`D1`（pin4）
  分别接 `U1` pin18–pin21；`SD_CMD`、`SD_D0`、`SD_D1` 各经
  `R16/R17/R18 = 10kΩ` 上拉到 `VOUT_3V3`；`SD_CLK` 不加上拉。
- 2×3 LED 矩阵：`LED1`–`LED6` 每颗 1 脚接行网络 `ROW1`/`ROW2`、2 脚接列网络
  `COL1`/`COL2`/`COL3`，六格 `(行,列)` 组合各出现一次，无缺无重；行网络引出到 `J7`，
  列网络引出到 `J8`。