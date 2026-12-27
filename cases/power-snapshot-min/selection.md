# 选型与证据来源说明（power-snapshot-min）

## 1. 器件选型

| 位号 | 立创编号 | 型号 MPN | 封装 | 角色 | 选型理由 |
|---|---|---|---|---|---|
| U1 | C6186 | AMS1117-3.3 | SOT-223 | 5V→3.3V 线性稳压器 | 常见降压 LDO；数据手册含明确 AMR `Input Voltage 15V`、结温上限 125°C 与 SOT-223 专属热阻/功耗注记 |
| Q1 | C20917 | AO3400A | SOT-23 | 低边 NMOS 负载开关 | 经典 SOT-23 N-MOS；手册给出 `VDS=30V`、`VGS=±12V`、`TA=70°C` 下 `PD=0.9W`、`Tj=150°C`、`RθJA=90°C/W` |
| R1–R4 | C25804 | 0603WAF1002T5E | 0603 | 10kΩ 分压/下拉/漏极负载电阻 | 0603 封装家族矩阵手册可按 `--package 0603` 精确抽取 `1/10W`、`75V` 工作电压、`150V` 过载电压 |
| C1–C2 | C15850 | CL21A106KAYNNNE | 0805 | 10µF 输入/输出滤波电容 | AMS1117 输入/输出各一颗 10µF 陶瓷电容，满足常见最小有效电容量要求 |

## 2. 三类离线证据的产生与复核方式

1. **供应快照 `supply-snapshot.json`**
   - 来源：立创商城国际站（`https://www.lcsc.com/product-detail/<编号>.html`）商品页 HTML（含 `__NEXT_DATA__`），通过 `assertboard supply --html ...` 离线解析生成，未使用任何手工填写的库存数。
   - 币种为 **USD**（国际站美元报价），库存与价格为采集时刻快照（`captured_at` 字段记录采集时间）；生命周期由商品页 `productCycle` 映射（本批 4 项原始值均为 `normal` → `active`）。

2. **数据手册快照 `datasheet-snapshot.json`**
   - 来源：上述 3 款有自动抽取额定值/热参数型号的官方数据手册 PDF（`supply-snapshot.json` 内对应条目的 `pdf_url` 可直接下载原件）。
   - 由 `assertboard datasheet <pdf> --lcsc <编号> --mpn <型号> --package <封装> --snapshot ...`（v0.9.280，含 `--merge`）抽取生成：
     - `C20917` 使用 `--package SOT-23`；`C6186` 使用 `--package SOT-223`（故 `r_theta_ja=90`、`pd_max=1.2` 为 SOT-223 专属值，且 `vin_max=15` 来自 AMR 章节）；`C25804` 使用 `--package 0603`（`pd_max=0.1W`、`voltage_rating=75V`、`overload_voltage_max=150V`）。
   - **PDF 文件不随 git 分发**（避免搬运第三方手册二进制与本地绝对路径），改为记录 `pdf_sha256` 与原文行 `line`。复核者从 `pdf_url` 下载 PDF 后执行 `certutil -hashfile <pdf> SHA256`（或 `sha256sum`）比对 `pdf_sha256` 即可确认手册版本一致；`pdf` 字段仅为抽取时的相对文件名标记。

3. **SPICE 工作点快照 `spice-operating-point.json`**
   - 由真实 ngspice-41（`ngspice_con.exe`）以批处理模式实跑生成：
     `ngspice -b -o spice/op.out spice/power-snapshot-min-op.cir`
   - 随后经 `assertboard spice spice/op.out --json spice-operating-point.json` 解析导出（解析器已支持 ngspice 对数字开头网络名输出的 `V(3v3)` 格式）。
   - 原始 `.cir` 网表与 `.out` 日志均归档在 `spice/` 目录，任何装有 ngspice 的环境均可复现同一工作点数值。

## 3. 关于 `PSM-TH-U1-AMBIENT70` 的预期不通过

`intent.md` 的「热设计余量要求」提出两档环境工况：室温 25°C 与密闭机箱 70°C 均要求结温 ≤ 0.8 × 125°C = 100°C。

- 25°C 工况：`Tj = 25 + 0.34 × 90 = 55.60 °C ≤ 100 °C`，余量充足。
- 70°C 工况：`Tj = 70 + 0.34 × 90 = 100.60 °C > 100 °C`，超出 0.8 降额结温限值 **0.60 °C**（未超过绝对最高结温 125°C，属于「超出降额后的结温限值」而非烧毁级超限）。

保留这一条不通过断言是有意设计：它真实反映 5V→3.3V/0.2A 配置在 70°C 无风冷密闭机箱内散热裕量不足，用于验证引擎与盲审模型都能识别出「余量被吃掉的临界超限」，而不是只报硬性超绝对最大额定值。
