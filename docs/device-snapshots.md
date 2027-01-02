# 器件离线快照证据：供应 / 数据手册 / 降额 / 热 / SPICE

AssertBoard 的定位是**离线、零依赖、可复核**：同一份证据必须能复现同一判定。但有一类
器件级事实在工程文件与嘉立创 EDA 客户端 API 里都取不到：

| 事实 | 客户端 API 现状 | 解决方式 |
|---|---|---|
| 贴片库存 / 价格 / EOL 生命周期 | `LIB_Device.getByLcscIds` 返回的 `otherProperty` **没有库存字段**；`doc api --search stock` 0 命中 | 归档**离线供应快照** `supply-snapshot.json`，用 `lcsc_supply_status` 判定 |
| 数据手册额定值 / 热阻 / 最高结温 | 工程文件只有型号与封装 | 归档**数据手册快照** `datasheet-snapshot.json`；PDF 可用 `assertboard datasheet` 离线抽取 |
| SPICE 工作点 | 引擎不运行仿真器 | 归档**工作点快照** `spice-operating-point.json`（或 ngspice 文本输出），用 `spice_operating_point` 核对窗口 |

对应 4 类新断言（断言类型总数 140 → **144**）：

| `kind` | 作用 | 证据来源 |
|---|---|---|
| `lcsc_supply_status` | 库存 ≥ 需求数量、生命周期在允许集合内、BOM 成本 ≤ 预算 | 案例目录 `supply-snapshot.json` + 网表（位号 → 立创编号） |
| `component_derating` | 每项工作应力 ≤ 额定值 × 降额系数 | 内联 `rated` 或 `datasheet-snapshot.json` 的 `rated_key` |
| `thermal_margin` | `Tj = Ta + P × RθJA ≤ Tj,max × limit_ratio` | 内联热参数或 `datasheet-snapshot.json` |
| `spice_operating_point` | 节点电压 / 支路电流落在设计窗口 `[min, max]` | `spice-operating-point.json` 或 ngspice 表格式文本 |

批量核对降额或 SPICE 工作点时，JSON 报告的 `violations` 按检查顺序保留全部已确认的违反项。定位时可读取降额项的 `designator`、节点的 `net` 和支路的 `expected`。同一条断言即使有 30 项以上违反，也只计作一条失败断言。

HTML 面板展示生成报告时案例目录中的默认快照。若降额或热核算断言通过 `snapshot` 读取了另一份手册，结果会注明指定文件，相对路径保留子目录，成功读取的绝对路径仅显示文件名。完全使用内联参数时不会将指定文件列为依据。

离线断言的结果与解析错误中，快照路径、供应记录的 `source` 和工作点的 `netlist` 若为本机或网络共享绝对路径，仅显示文件名。此处理不修改原始快照，也不清理用户自行填写的描述或手册原文。分享报告前仍需检查这些内容。

供应、降额和 SPICE 批量检查会列出所有缺证项。需人工确认时查看 JSON 的 `note`。同一断言已有明确违反时，判定为失败，其他缺证项仍列在 `evidence` 中。

统一的证据纪律：

- **缺失即 UNVERIFIABLE**：快照文件不存在、编号/字段/节点未收录、PDF 抽不出文本，一律
  `UNVERIFIABLE` 并写明原因，绝不当作通过；
- **能证明的违规即 FAIL**：库存不足、EOL、超降额、超温、超窗口都给到可比对的期望/实际值；
- **快照畸形即 UNVERIFIABLE**，不抛异常；**参数非法即 ERROR**（`check_param_types` 同步校验）；
- 降额与热余量断言先核对网表位号，即使额定值和热参数全部内联，也需要能唯一定位器件。查找时去掉首尾空白并忽略大小写，报告采用网表中的位号拼写。找不到目标、编号含 `?` 或同一位号对应多个器件时，相关检查需复核。内联参数齐全时可不提供立创编号。
- 供应、手册与工作点快照的 JSON 对象在任意层级出现重复键时，相关证据需复核。手册字段名忽略大小写和首尾空白后也必须唯一。例如同一器件同时写有 `vds_max` 和 ` VDS_MAX `，不能任选一个额定值判通过。版本号使用整数 `1`，兼容旧快照缺省版本。
- 每份 ngspice 文本只核对一个工作点。同类表头重复或同一信号重复时，请按工作点拆分原始日志，保留各自的节点电压表和电源电流表，再分别验收。
- 如果表内出现截断的指数（如 `1.23e+`）、逗号小数、星号溢出占位符（至少三个星号）或数值后多出一列，整份工作点日志需人工确认。请重新导出使用小数点的两列表格，避免损坏行遮住后续冲突读数。
- SPICE 文本和 JSON 中的非零数值若在读取时下溢为零，工作点转为 `UNVERIFIABLE`，不能据此证明零漏电。原始记录明确写为 `0.00e-400` 时仍按零处理。
- 判定只读快照与网表，**不联网、不调用模型、不修改工程**。

无人值守时，如果任何待复核项都应阻止投板，请在生成报告后对该份报告执行严格门禁。单独运行 `run` 时，只有待复核项且没有违反或错误，退出码仍为 0。例如同一份手册快照含两条相互冲突的额定电压，所有依赖该快照的检查都需要复核。下面第二条命令在遇到这种情况时返回 1。

```bash
python -m assertboard run cases/power-snapshot-min --json tmp/power-report.json
python -m assertboard gate tmp/power-report.json --fail-on new-fail-or-unverifiable
```

---

## 1. 贴片供应快照 `supply-snapshot.json`

放在案例目录（或由断言参数 `snapshot` 指定相对路径）：

```json
{
  "schema": 1,
  "captured_at": "2026-12-26T20:00:00+08:00",
  "source": "lcsc-web-export",
  "currency": "CNY",
  "parts": {
    "C3001172": {
      "mpn": "CH32V203C8T6",
      "stock": 15230,
      "lifecycle": "active",
      "unit_price": 4.2,
      "price_tiers": [
        {"qty": 1, "unit_price": 4.2},
        {"qty": 100, "unit_price": 3.8}
      ],
      "moq": 1,
      "lead_time_days": 3
    }
  }
}
```

字段口径：

- `stock` 为非负整数。每个编号的采购量取用量（位号数 × `boards`）与快照声明的最小起订量 `moq` 的较大值。库存不足采购量即 FAIL。
  例如用量 20 颗、MOQ 100 颗时，库存和成本均按 100 颗核算。MOQ 不是包装倍数，用量 102 颗时按 102 颗核算。
- `lifecycle`：`active` / `nrnd` / `eol` / `obsolete` / `discontinued` / `unknown` 之一（大小写不敏感）；
  默认只允许 `["active"]`，可显式写 `allowed_lifecycle: ["active", "nrnd"]` 说明口径；
- 预算按快照顶层 `currency` 计价。若币种缺失、为空，或所用型号、阶梯价格另标不同币种，
  预算转人工确认，不自动换汇。已证实的缺货或停产仍会报告。币种比较忽略首尾空白和大小写。
  直接导入的 JSON 如保留商品页字段 `currencyType`，快照顶层、型号和各档的该字段也须与顶层 `currency` 一致。
  合并时若原快照顶层两项冲突，会拒绝合并，以免刷新时丢掉冲突证据。
- 价格：`unit_price` 或 `price_tiers`。按采购量取「档位数量 ≤ 采购量」中最大的一档；
  采购量小于最小档位时按最小档位单价计价。未设 `max_total_cost` 时价格缺失不影响判定；
  成本按十进制累加，比较前不按分取整。单价 0.0014 元买 3 颗时报告 0.0042 元，预算 0.004 元判超支，预算 0.0042 元通过。
  在 Python 宿主中调用时，预算、降额、热核算与手册单位换算使用独立的十进制计算环境。宿主为显示金额设置的低精度不会把 10.04 元的成本舍入为 10 元后放行。
  若预算币种与各编号采购量明确，部分编号缺价、未收录或币种冲突时，仅合计其余同币种报价。已知小计是总额下限。例如预算 5 元，已确认的人民币小计为 6 元，另一项只有美元报价，仍判超预算。若预算为 6 元，则需人工确认。计算溢出时保留已确认的缺货和停产违反。
- 同一编号先去除首尾空白并统一大写，再汇总数量和选取价格档位。例如 10 块板各用一颗 `C1` 和一颗 `c1`，需要共 20 颗，库存 15 颗时判缺货。
- 读取供应快照或从商品页生成快照时，非零报价若下溢为零（如 `1e-400`），该料全部档位的报价无效，不能按免费计入预算。商品页中的文本小数也做此检查。明确记录的零价仍有效，库存不足和停产等违规仍会报告。若下溢发生在主库存字段，拒绝该商品页，避免误报缺货。
- 单板 HTML 的供应面板列出库存、最小起订量（MOQ）和按数量升序排列的阶梯价。若报价损坏、未声明币种或币种冲突，价格列提示原因，保留可核实的库存和生命周期。无效记录只显示编号及复核提示。
- 若只有单价或阶梯价格式异常，舍弃该编号的全部报价，重新校验其余字段。库存与生命周期仍可独立核对，预算按缺价处理。若起订量、库存等也有错误，隔离整条记录并报告受影响的编号、位号和字段。其他编号的缺货、停产和已知小计超预算仍可判定。未使用的异常编号不影响验收。编号冲突、重复键或顶层结构异常仍拒绝整份快照，合并时严格校验所有记录。
- 若供应快照声明 `mpn`，逐个位号核对网表 `Manufacturer Part`。缺失或不一致的位号转人工确认，
  不据此判定整板预算。其余已核实位号的需求量若已超过库存，仍报告缺货。
- 报告将型号无法核实、缺供应记录、缺单价和币种冲突归为 `EVIDENCE_MISSING`。
  `remediation` 列出对应的补证步骤，同一供应断言有多项缺口时可同时给出多条建议。
- 全部位号豁免、缺位号、编号含 `?` 或位号重复时，不能给出全部有货或预算达标的结论。例如网表同时出现 `Q1` 和 `q1`，无法确认应采购一颗还是两颗。其他可定位器件若已证实缺料，仍判 FAIL。
- `parts` 必须非空。重复 JSON 字段、重复编号（仅大小写不同）、负库存、未知
  生命周期、重复档位等一律视为快照无效（UNVERIFIABLE）；
- 网表里缺立创编号的位号（未在 `ignore_designators` 中豁免）记 FAIL：没有编号就无法核对
  库存与生命周期。

断言示例（把 `PB-20`「贴片库有货」从 `manual_confirm` 人工确认变为可判定）：

```json
{
  "id": "PB-20S",
  "kind": "lcsc_supply_status",
  "description": "全部贴片器件在供应快照中库存充足、生命周期为 active，10 块板 BOM 成本不超过 300 元",
  "params": {
    "snapshot": "supply-snapshot.json",
    "boards": 10,
    "allowed_lifecycle": ["active"],
    "ignore_designators": ["U6"],
    "max_total_cost": 300
  }
}
```

> 注意：快照本身是「采集时刻的事实」。采集时间、来源写在 `captured_at` / `source` 并出现在
> 证据文本里；评审方需要核对快照的可信度与时效。没有快照时，`lcsc_supply_status` 仍如实
> 返回 `UNVERIFIABLE`，不会退化回 PASS。

### 1.1 用 CLI 生成快照（默认离线，联网须显式 `--fetch`）

```powershell
# 方式 A：先用浏览器另存商品页 HTML，再纯离线生成（绝不发起网络请求）
python -m assertboard supply --html C25804.html --html C20917.html --json supply-snapshot.json

# 方式 B：显式允许联网抓取立创编号对应的商品页（lcsc.com）
python -m assertboard supply --lcsc C25804 --lcsc C20917 --fetch --json supply-snapshot.json

# 向已有快照补充新型号（同币种），保留已有型号
python -m assertboard supply --html C6186.html --merge --json supply-snapshot.json
```

生产器口径与防错规则：

- **默认零联网**：只给 `--lcsc` 而不加 `--fetch` 时直接退出码 2 报错，不会偷偷联网；
  `--html` 模式全程离线，适合 CI 复核与评审留档（HTML 原件可与快照一起归档）。
- **数据源**：解析商品页 `<script id="__NEXT_DATA__">` 中的 `productCode` /
  `productModel` / `stockNumber` / `productPriceList` / `productCycle` / `minBuyNumber`。
  `stock` 优先取 `stockNumber`，仅缺字段或值为 `null` 时回退到 `stockSz`。明确的零库存保留为零。
  库存必须是非负整数，已声明的非空 `minBuyNumber` 必须是正整数。数据无效时拒绝写入，避免虚报库存或低估采购量。
  页面 `productCode` 与请求编号不符时拒绝写入，防张冠李戴。
  `productModel` 缺失或为 `null` 时不提供型号证据。其余值必须是字符串，数字型号请保留引号与前导零。类型错误时 CLI 返回 2，已有快照保持原样。
  商品页须有唯一且完整的 `id="__NEXT_DATA__"` 脚本。注释和 `data-id` 不作为来源。
  脚本重复、同一脚本重复声明 id 或 JSON 任意层出现重复字段时，拒绝写入并保留原快照。
  页面提供 `props.pageProps.webData` 时，只接受该主商品。字段为空、结构错误、缺少 `productCode` 或编号与请求不符时拒绝采集，即使推荐商品中有唯一的同编号记录也不采用。
  仅当页面没有该字段时才尝试其他布局，多个候选无法区分时拒绝采集。
- **批量采集与刷新**。同批多页命中同一立创编号时，解析出的器件数据完全一致才去重。
  库存、型号或价格等信息相互矛盾时，整批拒绝写入，输入顺序不影响结果。
  `--merge` 允许刷新同型号的库存和价格。若原快照已有 MPN，新页面型号缺失或不一致时保留原文件。
- **生命周期保守映射**：`productCycle` 为 `normal` / `active` 等明确量产值才映射为 `active`；
  `nrnd` / `eol` / `obsolete` / `discontinued` 按原语义映射；**任何未识别或缺失值一律写
  `unknown`**——默认 `allowed_lifecycle=["active"]` 下不会放行，需人工核实后显式调整。
- **币种不混算**：`currency` 取自页面 `currencyType`（国际站 `lcsc.com` 通常是 `USD`，不是
  `CNY`）。`max_total_cost` 使用快照币种计价；不同币种混入同一快照会直接报错退出。
  采集支持 USD、CNY、HKD、EUR、JPY 和 GBP。页面或待合并快照缺少币种或币种不受支持时拒绝写入，不从货币符号猜测。
  只有 USD 页面能用 `usdPrice` 补充单价。其他币种若某档仅提供美元价，保留库存与生命周期，整组阶梯价留空，预算需人工确认。
  商品页各档未标币种时沿用页面币种。主商品额外提供的 `currency` 以及各档提供的 `currencyType` 或 `currency`，去除首尾空白并转大写后都必须与页面币种一致。任一额外声明为空、格式异常或冲突时，同样保留库存与生命周期，舍弃整组价格。
  直接调用 `build_supply_snapshot` 组装时，若传入的条目顶层同时声明两种互相矛盾的币种，拒绝该批次，避免合并时丢失冲突证据。
- **MOQ 与阶梯价**：`price_tiers` 按 `ladder` 升序去重，`moq` 取 `minBuyNumber`。
  同一数量档位只有价格相同才合并。若同档异价、档位无效或缺少有效价格，采集时保留库存和生命周期，
  不写该型号的单价及阶梯价，避免按相邻档位误算预算。
  求值器先应用 MOQ，再调用 `unit_price_at` 选择单价。缺少 MOQ 时不从价格档位推断起订量。

---

## 2. 数据手册抽取与快照 `datasheet-snapshot.json`

### 2.1 从 PDF 抽取并直写快照（纯标准库，离线）

```text
# 打印抽取报告（字段、冲突、被封装专属值替换的通用值 superseded、候选封装列表）
python -m assertboard datasheet <datasheet.pdf>

# 写入详细抽取 JSON（可附完整文本供人工核对）
python -m assertboard datasheet <datasheet.pdf> --lcsc C20917 --mpn AO3400A --package SOT-23 --text --json tmp/datasheet.json

# 直接生成可供断言读取的 datasheet-snapshot.json（必须显式给 --lcsc）
python -m assertboard datasheet <datasheet.pdf> --lcsc C20917 --mpn AO3400A --package SOT-23 --snapshot datasheet-snapshot.json

# 追加合并第二个型号到同一快照（保留已有型号与未冲突字段；绝不隐式覆盖已有文件）
python -m assertboard datasheet <resistor.pdf> --lcsc C25804 --package 0603 --snapshot datasheet-snapshot.json --merge
```

抽取器为纯标准库实现（无第三方 PDF 依赖），支持：

- FlateDecode 内容流与 `/ObjStm` 压缩对象流展开，按 `/Pages` 树 `/Kids` 顺序遍历页面；
- 逐字体 `ToUnicode` CMap 与字体 `/Widths` 字宽（同一 PDF 混用 1 字节与 2 字节 Type0 字体不串码）；
- 只在 `BT ... ET` 内识别 `Tj` / `TJ` / `'` / `"` 文本算子，并跳过 `BI ... ID ... EI` 内嵌图像数据；
- 按 `(Tm/Td/TD/T*/cm)` 坐标把同行单元格聚类：大间距写为 Tab、小间距写为空格，保留 TJ 内的独立空格元素。

识别行格式：

- `键: 值 单位` / `键 = 值 单位`（如 `VDS(max): 30 V`、`Pd(max): 500 mW`、`RthJA = 62.5 °C/W`）
- 坐标重建表格行（如 `Drain-Source Voltage\tVDS\t30\tV`、`Maximum Junction-to-Ambient ...\t70\t90\t°C/W`）
- 描述性范围行（如 `Junction and Storage Temperature Range -55 to 150 °C` 取上限 150）

可识别的规范字段（别名见 `src/assertboard/evidence/datasheet.py`）：

| 字段 | 常见写法 | 规范单位 |
|---|---|---|
| `vds_max` / `vgs_max` | `VDS(max)` / `Drain-Source Voltage` 或表格列 `VDS` | V |
| `pd_max` | `Pd(max)` / `Power Dissipation` / `Rated Power` | W |
| `tj_max` / `ta_max` | `Tj(max)` / `Maximum Junction Temperature` | °C |
| `r_theta_ja` / `r_theta_jc` | `RθJA` / `RthJA` / `Maximum Junction-to-Ambient` | °C/W |
| `vin_max` / `vout` / `iout_max` | `VIN(max)` / `Maximum Input Voltage`、`Nominal Output Voltage`、`IOUT(max)` | V / V / A |
| `voltage_rating` / `overload_voltage_max` | 电阻家族矩阵 `Working Voltage` / `Overload Voltage`（需 `--package`） | V |
| `esd_hbm_v` | `ESD(HBM)` | V |

#### 单位安全（防 mW 当 W、防异量纲混用）

- 凡抽到带单位数值，一律换算到上表的**规范单位**后写入 `fields`（例如 `Pd(max): 500 mW` → `value=0.5, unit="W"`，
  `VDS(max): 30000 mV` → `value=30, unit="V"`）；无论单位紧贴数值（`500mW`）还是空格分隔（`500 mW`）都会乘换算系数。
- **量纲不符直接拒抽**：如 `Vgs(max): 12 mA`、标签行数值后跟异量纲独立单位（`Power Dissipation 100 mA`）、
  或表外量纲（`MW` 兆瓦不当 `mW`）均不生成该字段，绝不静默回退默认单位。
- 人工编写的快照若保留原始单位（如 `{"value": 500, "unit": "mW"}`），求值端读取时同样按目标单位换算后再判定。

#### AMR 章节作用域与防错配（宁可漏报、不可错配）

- `Input Voltage`、`Supply Voltage`、`Output Current`、`Junction Temperature` 等**裸标签只在
  `Absolute Maximum Ratings`（绝对最大额定值）章节内**才映射为 `vin_max` / `iout_max` / `tj_max`；
  遇到 `Electrical Characteristics`、`Recommended Operating Conditions` 等后续章节标题即退出该作用域。
- 不把测试条件或营销文案当成最大额定值：`VIN = 4.75V`（最小工作电压测试条件）、`VDS=30V,VGS=0V`
  （击穿电压条件）、`Output Current of 1A`（特性宣传句）均不生成上限字段；裸符号后带 `=` 或 `:` 时直接跳过。
- `vds_max` 在 `Max` 列场景取末列上限；`tj_max` / `ta_max` 取多值中的最大值；`r_theta_ja` 取 Max 列（更大热阻更保守）。
  `pd_max` 若出现在 `TA=70°C` 条件行，取到的是对应温度下的功率，**必须核对输出里的 `line` 原文与测试条件**后再写入快照。

#### `--package` 封装感知抽取

多封装家族手册里功率/电压/热阻随封装变化。指定 `--package <封装>`（如 `0603`、`SOT-223`、`TO-252`）后：

- **封装热阻行**：如 `SOT-223 package ... = 90 °C/W` 优先写入 `r_theta_ja`；
- **注记封装功耗**：如 `1.2 W for SOT-223`（含跨行拼接与 `and ...` 并列分句）优先写入 `pd_max`；
- **家族矩阵按封装精确选行**：表头含 `Type`/`Package` 的 `Power Rating` 表与 `Working / Overload Voltage` 表
  （含表头折行），只在首列封装归一化后与 `--package` 完全相等时抽取该行 `pd_max` / `voltage_rating` / `overload_voltage_max`；
- **优先级与留痕**：封装专属值优先于通用抽取值，被替换的通用值记入输出 `superseded`；同一封装来源内部仍出现不同值时记入 `conflicts`；
- **不给 `--package` 不猜矩阵行**：抽取器只把识别到的候选封装列表放进 `available_packages` 供人工选择。

真实 LCSC 手册实测（2026-12-27）：

- **AO3400A（C20917）**：`vds_max=30V`、`vgs_max=12V`、`pd_max=0.9W(TA=70°C)`、`tj_max=150°C`、`r_theta_ja=90°C/W`；
- **AMS1117（C6186）**：AMR 段抽出 `vin_max=15V`（不再误抽 EC 段 `4.75V`），`tj_max=125°C`；加 `--package SOT-223`
  额外抽出 `r_theta_ja=90°C/W`、`pd_max=1.2W`，加 `--package TO-252` 则为 `80°C/W`、`2.2W`；
- **贴片电阻家族手册（C25804）**：不给 `--package` 时如实 0 字段并列出 `01005…2512` 候选；给 `--package 0603`
  抽出 `pd_max=0.1W(1/10W)`、`voltage_rating=75V`、`overload_voltage_max=150V`，给 `--package 0402` 抽出 `0.0625W / 50V / 100V`。

同名参数出现多次时**保留首次值**，其余取值写入 `conflicts`，提醒手册可能有多个测试条件。
加密 PDF、非 PDF、解压后没有任何文本（扫描件）或超过大小上限时命令以退出码 2 报错，
不会返回空结果冒充成功。

### 2.2 手册快照格式、构建规则与合并保护

`--snapshot` 生成的 `datasheet-snapshot.json` 结构如下（也可人工编写/复核修改）：

```json
{
  "schema": 1,
  "captured_at": "2026-12-27T12:00:00+08:00",
  "source": "pdf-extract",
  "parts": {
    "C25804": {
      "mpn": "",
      "pdf": "datasheets/C25804.pdf",
      "pdf_sha256": "…64 位十六进制…",
      "package": "0603",
      "fields": {
        "pd_max": {"value": 0.1, "unit": "W", "line": "0603 1/10W …"},
        "voltage_rating": {"value": 75.0, "unit": "V", "line": "0603 75V 150V …"},
        "overload_voltage_max": {"value": 150.0, "unit": "V", "line": "0603 75V 150V …"}
      }
    }
  }
}
```

`fields` 的每个值可写 `{"value": 数值, "unit": "单位", "line": "原文行"}`，也可直接写数值；`value` 必须是有限数，
`line` 记录手册原文供复核追溯（手工快照无 `line` 时校验器补空串）。

非零数值在读取 JSON 时下溢为零（如 `1e-400`、`-1e-400`），或单位换算时下溢为零（如 `1e-322 mV` 换算为 `V`），不会静默变成 `0`。严格校验与合并会拒绝整份文件，求值、盲审摘要和单板 HTML 会按料号隔离或标为“不可换算”；明确记录的零值（如 `0`、`0.0`、`0e-400`）仍保留为零。

所有离线快照与手册 PDF 加载器（供应、数据手册、PDF 抽取与摘要、SPICE 工作点）在打开文件前统一校验路径合法性：拒绝空路径、含空字节（`\x00`）、`bytes`/`int`/`bool` 与异常 `PathLike`，统一抛出各自的领域异常（`SnapshotError` / `DatasheetError` / `SpiceError`），并支持合法的 `pathlib.Path` 对象。

构建与合并手册快照时，`package`、`parsed.package` 与 `source`（若提供）必须是字符串，合并时的立创编号必须是非空且不含空白的字符串，防止非字符串元数据被强制转为字符串键或触发 `TypeError`。

手工快照可省略 PDF 来源。填写时，`pdf` 应为文件名或路径字符串，非空 `pdf_sha256` 去掉首尾空白后必须为 64 位十六进制字符串，读取时统一转为小写。格式错误时拒绝合并。降额与热核算只将受影响料号转为需人工确认，其他料号仍独立判定。离线读取只校验摘要格式，核实文件版本还需用原始 PDF 重算摘要并比对。

单个料号的型号、封装或字段结构错误时，求值与盲审摘要会隔离该料号，其他料号的超温和降额违反仍会报告。若快照顶层结构错误、编号归一化后重复或 JSON 存在重复键，整份快照不可用。写入与合并始终严格校验全部料号。

单板 HTML 的手册面板使用相同的校验规则。异常行仅显示立创编号和复核提示，其他料号的额定值仍可查看。整份快照无法读取时，面板提示文件不可用，不展示其中的数值。

手册面板按求值单位显示参数，例如将 500 mW 显示为 0.5 W。展开参数可核对换算前的归档值和已保存的手册原文。量纲不兼容时显示“不可换算”，自定义字段保留原单位。展开 PDF SHA256 可复制完整摘要，与原始文件比对。

直写与合并的安全规则：

- **冲突字段默认不入快照**：凡出现在 `conflicts`（同优先级多次取值不一致）中的字段默认排除，避免替工程师在
  两个测试条件之间擅自拍板（相关断言对缺失字段如实报 `UNVERIFIABLE`）。CLI 会在 stderr 列出被排除字段；
  人工核对确认采用首次值后可显式加 `--include-conflicted`。若过滤后一个字段都不剩，拒绝生成空快照。
- **拒绝意外覆盖文件**：目标 `--snapshot` 已存在且未加 `--merge` 时退出码 2；`--merge` 要求目标文件已存在。
- **型号核对**。同一立创编号下，新旧 MPN 均非空时，去掉首尾空白后必须完全一致。
  型号冲突时即使指定 `--overwrite-fields`，也会退出并保留原文件。省略 MPN 不会清除原有型号。
- **`--merge` 合并语义**：其他型号原样保留；同一型号封装（归一化后）不同拒绝合并；同名字段若换算后数值一致，
  保留原有已复核字段（含原 `line`）；若数值不同，默认拒绝合并并提示 `--overwrite-fields`，不静默覆盖人工复核值。
  比较换算后的数值时不加绝对或相对容差。例如 `1e-12 A` 与 `1e-6 uA` 等价，改为 `5e-13 A` 则需要确认覆盖。
  每个编号只能记录一份 PDF 出处。若保留旧字段并加入新字段或替换部分字段，两份记录的 `pdf_sha256` 必须一致，双方都没有摘要时要求 `pdf` 一致。来源冲突时即使指定 `--overwrite-fields` 也会拒绝合并，请将新版另存为独立快照复核。全部沿用旧字段时保留原出处，全部替换时采用新出处。
  自定义字段没有规范单位，合并时要求单位去掉首尾空白后完全一致，区分大小写。比如原值为 10 mA，
  新值为 10 A 或未标单位，默认均拒绝合并。确认要更换单位时，也要核对相关断言中的 `applied`。
- `--merge` / `--overwrite-fields` 非法组合（如 `--overwrite-fields` 不带 `--merge`）直接退出码 2；
  所有输出目标先预检再原子写入，避免半文件落盘。

#### 求值端的二次防护

- **单位换算**：`component_derating`（读 `rated_key`）与 `thermal_margin`（读 `r_theta_key` / `tj_max_key`）
  从快照取值时按规范单位换算（`mW→W` 等）；若快照字段单位与目标量纲不符（如把 `mA` 单位字段当电压用），
  返回 `UNVERIFIABLE` 并说明量纲不兼容。
  降额检查对已收录的字段别名也执行单位换算。例如 `rated_key` 和快照均写 `Rated Power`，
  额定值为 500 mW，降额系数为 0.8，允许值就是 0.4 W，施加 0.45 W 时判定为 `FAIL`。
  别名只用于识别单位。快照只有 `PD` 时，指定 `pd_max` 仍会提示缺少证据。自定义字段的施加值须与快照同单位。
  盲审摘要沿用同一换算规则，换算后附原始数值和单位，未标单位时显式说明。量纲冲突时标为“不可换算”，不把原始值当作规范值。
- **制造商型号核对**。降额与热余量断言从快照取值时，若快照声明了 `mpn`，网表的 `Manufacturer Part`
  必须与它去掉首尾空白后完全一致。缺失或冲突时返回 `UNVERIFIABLE`，即使立创编号相同、快照未声明封装也会核对。
  全部额定值由断言内联提供时不读取手册参数。
- **封装一致性核对**：当快照条目声明了非空 `package` 时，求值器检查对应位号网表的 `supplier_footprint` /
  `footprint_name`。至少一个字段需给出可识别的封装，所有识别出的型号须与快照唯一对应。比如供应商写 `0603`、封装名为 `R0805`，两者冲突，即使手册写了 `0603`，也会返回 `UNVERIFIABLE`。报告列出两个网表字段，方便复核。
  `SOIC-8` 与 `SO-8` 按已有别名处理，`SOT-23-5`、`SOT-23-6` 与无后缀的 `SOT-23` 分开核对。无法识别的自定义封装需人工复核。快照未声明 `package` 时不额外推断封装。

---

## 3. 降额与热余量断言

### 3.1 `component_derating`（降额）

```json
{
  "id": "D-Q1-VDS",
  "kind": "component_derating",
  "description": "Q1 的 VDS 在 24V 工作电压下不超过 30V 额定值的 80%",
  "params": {
    "checks": [
      {"designator": "Q1", "stress": "VDS", "applied": 24, "rated": 30, "limit_ratio": 0.8},
      {"designator": "U1", "stress": "PD", "applied": 0.45, "rated_key": "pd_max", "limit_ratio": 0.8}
    ],
    "snapshot": "datasheet-snapshot.json"
  }
}
```

- `applied` 为**最坏工况**应力（来自设计分析/计算，不是典型值）；`limit_ratio` 默认 `0.8`；
- 额定值可内联 `rated`，也可给 `rated_key` 按位号 → 立创编号取手册快照字段；
- 快照额定值必须为正数。零或负数转人工确认。按十进制计算降额限值，不另加固定容差。
  例如额定 1 nA、系数 0.8 时，0.8 nA 通过，0.9 nA 超过降额限值，1.1 nA 超过绝对额定值。
- 判定：`applied > rated × limit_ratio` 为 FAIL；超过 `rated` 本身时 `detail` 标明「超过绝对
  最大额定值」。边界值等于限值算通过。证据缺失（位号不在网表、查手册时无立创编号或字段缺失）→
  `UNVERIFIABLE`；已有违规同时存在缺证据项时给 FAIL，并在证据里列出无法核对项。

### 3.2 `thermal_margin`（热余量）

```json
{
  "id": "TH-U1",
  "kind": "thermal_margin",
  "description": "U1 在 0.5W 功耗、40°C 环境下结温不超过 150°C 的 80%",
  "params": {
    "designator": "U1",
    "power_w": 0.5,
    "ambient_c": 40,
    "r_theta_ja": 62.5,
    "tj_max": 150,
    "limit_ratio": 0.8
  }
}
```

- 估算 `Tj = ambient_c + power_w × RθJA`，限值 `tj_max × limit_ratio`（默认 0.8）；
- 按十进制计算，等于限值时通过。报告保留区分临界值所需的小数位，例如 100.001°C 对 100.00°C 的余量为 −0.001°C。
  小数位表示计算结果，不代表测量精度。计算结果超出浮点范围时转人工确认。
- `r_theta_ja` / `tj_max` 可内联，缺省的用 `r_theta_key`（默认 `r_theta_ja`）/ `tj_max_key`
  （默认 `tj_max`）从手册快照取；
- 用快照取值时，热阻和最高结温必须映射到不同字段。即使单位相同，结到外壳热阻 `r_theta_jc` 也不能代替结到环境热阻 `r_theta_ja`，环境温度上限 `ta_max` 不能代替最高结温 `tj_max`。已知字段错配会返回 `ERROR`。自定义字段应由设计者确认物理含义，内联值优先于同一参数的字段映射。
- 证据文本给出完整算式、余量与来源；`Tj > 限值` 为 FAIL（区分「超过降额后的结温限值」与
  「超过最高结温 Tj,max」），缺快照/字段/位号 → `UNVERIFIABLE`。
- 局限：一阶稳态模型，`RθJA` 依赖铜箔面积与风冷条件；不替代热仿真，只把「已声明的热预算
  是否自洽」变成可回归的硬断言。

---

## 4. SPICE 工作点快照与 `spice_operating_point`

引擎**不直接运行 ngspice**；先用外部 ngspice 导出工作点，再核对窗口：

```powershell
# 0) 外部先用 ngspice 批处理跑出 .op 日志（本仓库不绑定仿真器路径）
#    ngspice -b -o tmp/op.out rc_op.cir

# 1) ngspice 批处理输出（Node/Voltage、Source/Current 表格）归一化为 JSON 快照
python -m assertboard spice tmp/op.out --json tmp/spice-operating-point.json

# 2) 直接读取 JSON 快照并打印归一化结果
python -m assertboard spice tmp/spice-operating-point.json
```

真实 ngspice-41 批处理日志的兼容细节（已实测）：

- 允许仅导出 `Source Current` 表。JSON 中 `nodes` 与 `currents` 可省略其一或写成空对象，至少保留一个有效测量值。仅有支路电流时，缺失的节点电压需人工确认，已经越界的电流仍会报告。显式写入的表必须是对象。
- 单板 HTML 报告读取默认工作点文件时沿用引擎校验。若文件存在但含重复信号、非有限值或下溢为零的非零值，面板提示快照不可用并给出复验命令，不展示该文件中的测量值。
- 工作点面板将节点 `V(3V3)` 和支路 `V_IN#branch` 分别显示为 `V(3V3)` 和 `I(V_IN)`，悬停可核对快照中的原始名称。来源为本机绝对路径或网络共享路径时只显示文件名，案例内相对路径照常显示。
- `Source Current` 表中的电压源支路名写作 `v1#branch`；快照保留原始键名，断言 `checks`
  里写 `"name": "v1"` 或 `"name": "v1#branch"` 都能命中（支路查询对 `#branch` 后缀等价互通）。
- `.op` 日志在 `Source Current` 表后紧跟 `Resistor models` / `Resistor` / `Vsource` 参数表；
  首条测量前允许空行和分隔线。遇到模型标题等非数据行时，即使当前表为空也立即结束该表，
  防止将 `rsh`、`narrow` 等模型参数误当成测量值。另一张表中的有效测量仍可核对。

JSON 快照格式：

```json
{
  "schema": 1,
  "simulator": "ngspice-42",
  "netlist": "spice/rc-filter.cir",
  "captured_at": "2026-12-26T20:00:00+08:00",
  "nodes": {"vin": 5.0, "vout": 3.312},
  "currents": {"v1": -0.0006624}
}
```

断言示例：

```json
{
  "id": "SPICE-VOUT",
  "kind": "spice_operating_point",
  "description": "RC 滤波输出节点 vout 在 3.234V–3.366V 之间",
  "params": {
    "snapshot": "spice-operating-point.json",
    "checks": [
      {"kind": "node", "name": "vout", "min": 3.234, "max": 3.366},
      {"kind": "current", "name": "v1", "max": 0}
    ]
  }
}
```

- 节点/支路名大小写不敏感；`min` / `max` 至少给一个，同时给出时 `min ≤ max`；
- 工作点窗口包含两个端点。直接比较读入的数值，额外容差由设计者体现在上下限中。例如漏电流上限为 `1e-12` A 时，`1e-12` A 通过，`1.5e-12` A 超限。报告保留区分实测值与限值所需的数字。
- 电流支路 `v1` 和 `V1#branch` 双向等价。匹配时保留完整的电源编号，因此只有 `v10#branch` 的日志不能证明 `v1` 达标。缺失的信号会列在报告里，即使其他信号已经越界。
- 缺少工作点文件、文件格式无效或缺少所需信号时，未能判定的断言标记为 `EVIDENCE_MISSING`。报告的 `remediation` 指出应核对的路径、格式或信号表。补采的节点电压与支路电流必须来自同一工作点。
- ngspice-41 对数字开头的网络名（如 `3V3`）在 `Node Voltage` 表中会输出为 `V(3v3)`：解析器支持该 `V(...)` 写法，
  归一化为裸网络名 `3v3` 存储且不再提前截断后续行；`lookup_signal` 对 `3v3` 与 `V(3v3)` 双向等价查找；
- 能读到的信号越界 → FAIL（即使还有信号缺失）；无越界但有信号缺失或全部缺失 → `UNVERIFIABLE`；
  全部落在窗口内 → PASS；
- 局限：只核对已导出的工作点（`.op`）。瞬态/AC/噪声/温度扫描需要分别导出对应结果或另行
  扩展；判定不验证网表本身的正确性，只验证「仿真结果是否落在设计窗口」。

---

## 5. 验证与测试

- `tests/test_snapshots.py` 覆盖：快照校验（合法/畸形/重复/越界值）、供应快照生产器（离线 HTML
  解析、生命周期保守映射、缺库存拒绝伪造、编号不符拒绝、混币种拒绝、CLI `--merge` 合并、默认
  不联网与 `--fetch` 显式联网 mock）、供应状态求值、PDF 抽取（Flate / ObjStm 压缩对象流 /
  坐标多列单元格 / TJ 内嵌空格 / BI 内嵌图像跳过 / 转义括号 / 加密 / 非 PDF / CLI）、防测试条件
  错配回归、AMR 章节作用域、单位换算与异量纲拒绝（含空格分隔 `mW` 回归）、`--package` 家族矩阵选行与封装热阻/注记功耗、
  快照构建冲突排除与合并保护、CLI `--snapshot`/`--merge` 端到端与参数守卫、求值器单位换算与封装不一致防护、
  `doctor` ngspice 探测、字段解析（冲突与片段）、降额与热余量、SPICE（JSON / ngspice 文本与 CLI）。
- 新增 4 类断言均有 PASS 与 FAIL 双向求值覆盖（`tools/check_kind_test_coverage.py` 守护），
  未改动任何既有案例的断言集，因此既有案例的逐项基线计数保持不变；
  4 类断言在案例 `power-snapshot-min` 与盲审记录归档中的真实覆盖情况见第 6 节与 `docs/crosscheck-coverage/` 台账。
- 已知边界：`datasheet` 抽取器不是完整 PDF 渲染器（不支持非 FlateDecode 文本流滤波器、
  扫描件 OCR、跨页断裂且未识别表头的复杂家族矩阵自动选行——此类未覆盖布局仍需结合 `--text` 与 `line` 人工复核）；
  供应快照与手册数值的**真实性**由采集者与评审方
  负责，引擎只负责「按快照机械判定 + 证据可复核」。

---

## 6. 盲审摘要的离线快照证据通道与案例 `power-snapshot-min`

### 6.1 为什么盲审摘要必须包含快照数据

盲审模型只看「原始工程数据摘要 + 断言规格 + 意图摘录」，不看引擎判定。若摘要只有网表与 PCB 而写死
「器件数据手册与立创库存未提供」，则即使归档了供应/手册/SPICE 快照，盲审模型也只会因缺少摘要内事实而给出证据不足判定，
无法真正复核这 4 类断言。

自 v0.9.281 起，`src/assertboard/evidence/snapshot_digest.py` 的 `render_offline_snapshots_facts` 被接入
`baseline.build_digest` 与 `crosscheck.build_blind_digest` 的回退分支（两条分支都覆盖）：

- **触发方式**：读取案例根目录下三个默认文件名的文件——`supply-snapshot.json`、`datasheet-snapshot.json`、
  `spice-operating-point.json`（即求值器在 `params` 不写 `snapshot` 时的默认路径）。自定义 `snapshot` 文件名不会被盲审摘要读取。
- **输出内容**：纯事实数值、规范单位、库存、生命周期、阶梯价格与 MOQ、手册 `package`/`pdf_sha256`/字段原文行 `line`、
  SPICE 节点电压与支路电流原始带符号值，以及阶梯单价/降额/热核算/支路符号约定的口径说明。
  盲审摘要按料号隔离 PDF 来源格式错误。摘要仅提示受影响的编号，保留其他料号的手册参数。若没有可展示的手册记录，摘要将手册标为缺失，不生成空参数表。
- **安全与脱敏**：绝不调用引擎求值；输出不含 `PASS`/`FAIL`/`UNVERIFIABLE` 判定词与 `assertions` 元数据字样，不含断言编号，
  也不输出本地 `pdf` 路径（不泄露盘符绝对路径），只给 `pdf_sha256` 与字段值；快照存在但格式校验失败时写明「无法解析、事实不可用」，
  绝不伪造数据或把坏文件当正常数据。
  编号、参数名及 SPICE 信号名无法安全展示时，摘要会省略整条记录并提示数量。表格中的竖线会转义。
  这些处理仅影响盲审摘要，确定性引擎仍核对原始快照。
- **向后兼容**：案例根目录不存在上述默认快照时返回空串，所有未归档这些快照的既有案例盲审摘要**逐字节不变**，
  对应 `digest_sha256` 与历史盲审归档不受影响；仅当数据手册快照成功纳入时，「未提供的数据」清单里才移除对应的缺失项。

### 6.2 可运行案例 `power-snapshot-min`（第 19 个案例）

- **电路与网表**：8 器件纯网表最小工程事实——U1（AMS1117-3.3，`C6186`，SOT-223）5V→3.3V 稳压，`C1`/`C2`（10µF，`C15850`，0805）
  输入/输出滤波，`R1`/`R2`（10kΩ，`C25804`，0603）分压出 `V_SENSE`，Q1（AO3400A，`C20917`，SOT-23）低边开关（栅极带 10kΩ 下拉 `R3`，漏极经 10kΩ `R4` 上拉到 `VIN`）。
- **证据全部来自真实采集与实跑**：
  - 供应快照：4 份真实 LCSC 国际站商品页 HTML 由 `assertboard supply --html` 离线解析，币种 USD，生命周期均为 `active`；
  - 手册快照：`C20917`、`C6186`、`C25804` 三份真实 PDF 由 `assertboard datasheet --package ... --snapshot ... --merge` 抽取生成，
    PDF 本体不入库，靠 `pdf_sha256` + `pdf_url`（在供应快照内）+ 原文行 `line` 复核；
  - SPICE 工作点：真实 ngspice-41 实跑 `spice/power-snapshot-min-op.cir` 得到 `spice/op.out`，再由 `assertboard spice` 导出快照（含 `V(3v3)` → `3v3` 解析）。
- **断言与预期结果**：共 11 条 = 10 PASS / 1 FAIL / 0 UNVERIFIABLE。唯一 FAIL 为 `PSM-TH-U1-AMBIENT70`：
  在 `intent.md` 规定的 70°C 密闭机箱工况下，`Tj = 70 + 0.34 × 90 = 100.60°C > 0.8 × 125 = 100°C`（余量 -0.60°C，属降额限值超限而非超过绝对最大结温），
  真实体现「高温环境把裕量吃掉」的边界场景。
- 选型与来源明细见 `cases/power-snapshot-min/selection.md`；真实模型盲审记录见 `docs/crosscheck-runs/blind-5vendor-power-snapshot-min/` 与 `docs/crosscheck-coverage/` 台账。

### 6.3 5 厂商真实盲审结果（2026-12-27 实跑）

- 复核员（5 家不同厂商）：`deepseek/deepseek-v4-pro`、`moonshot/kimi-k3`、`minimax/minimax-m4`、`gemini/gemini-4-neon`、`zeoapi/gpt-6.2-astra`。
- 执行方式：`crosscheck cases/power-snapshot-min --blind --scope all`（提示词版本 `crosscheck-blind-prompt/2`）。
- 完成度：55/55 复核位全部成功（实际发起 58 次真实模型调用，差额来自内置重试与理由矛盾澄清），每位复核员 11/11 条有有效判定、0 失败、0 跳过。
- 覆盖矩阵变化：`covered` 75 → **79**（4 类快照 kind 各 5 家，`vendor_count=5`），`no_local_case` 69 → **65**，`partial=0`、`missing=0`，CI 覆盖守卫通过（注：此为 v0.9.281 时点快照；v0.9.282 阶段 4 并入后已达 **144/144 `covered`、`no_local_case=0`**）。
- 一致性情况：11 条中 10 条与引擎判定一致；唯一分歧 `PSM-DER-Q1-VGS`（Q1 `VGS` 降额）如实保留在归档中——DeepSeek 认为栅极 3.3V 驱动电压未在 SPICE 工作点里实测而判 `UNVERIFIABLE`，其余 4 家按断言给定的 `applied=3.3V` 判 `PASS`（与引擎一致）。引擎判定按原则不随模型改变（维持 `PASS`），该条被标记 `DISPUTED` 并计入「升级人工复核 1」。这正体现了盲审不是橡皮图章、且分歧能被自动识别并升级。
