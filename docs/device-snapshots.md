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

统一的证据纪律：

- **缺失即 UNVERIFIABLE**：快照文件不存在、编号/字段/节点未收录、PDF 抽不出文本，一律
  `UNVERIFIABLE` 并写明原因，绝不当作通过；
- **能证明的违规即 FAIL**：库存不足、EOL、超降额、超温、超窗口都给到可比对的期望/实际值；
- **快照畸形即 UNVERIFIABLE**，不抛异常；**参数非法即 ERROR**（`check_param_types` 同步校验）；
- 判定只读快照与网表，**不联网、不调用模型、不修改工程**。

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

- `stock`：非负整数；需求数量 = 使用该编号的位号数 × `boards`，`stock < 需求` 即 FAIL；
- `lifecycle`：`active` / `nrnd` / `eol` / `obsolete` / `discontinued` / `unknown` 之一（大小写不敏感）；
  默认只允许 `["active"]`，可显式写 `allowed_lifecycle: ["active", "nrnd"]` 说明口径；
- 价格：`unit_price` 或 `price_tiers`。按需求数量取「档位数量 ≤ 需求」中最大的一档；
  需求小于最小档位时按最小档位（起订量）计价。未设 `max_total_cost` 时价格缺失不影响判定；
  设了预算且任一编号缺单价 → `UNVERIFIABLE`（无法核算成本，不判通过）；
- 编号按大小写不敏感匹配；`parts` 必须非空；重复编号（仅大小写不同）、负库存、未知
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
  `stock` 取 `stockNumber`（同时另存 `stock_sz` 备查）；页面缺库存字段时报错，**不伪造库存 0**；
  页面 `productCode` 与请求编号不符时拒绝写入，防张冠李戴。
- **生命周期保守映射**：`productCycle` 为 `normal` / `active` 等明确量产值才映射为 `active`；
  `nrnd` / `eol` / `obsolete` / `discontinued` 按原语义映射；**任何未识别或缺失值一律写
  `unknown`**——默认 `allowed_lifecycle=["active"]` 下不会放行，需人工核实后显式调整。
- **币种不混算**：`currency` 取自页面 `currencyType`（国际站 `lcsc.com` 通常是 `USD`，不是
  `CNY`）。`max_total_cost` 使用快照币种计价；不同币种混入同一快照会直接报错退出。
- **MOQ 与阶梯价**：`price_tiers` 按 `ladder` 升序去重，`moq` 取 `minBuyNumber`；按需求数量
  计价时，若需求数量小于最小档位（含 MOQ），`unit_price_at` 按最小档位价计。

---

## 2. 数据手册抽取与快照 `datasheet-snapshot.json`

### 2.1 从 PDF 抽取（纯标准库，离线）

```powershell
# 打印抽取结果（字段、冲突、片段；默认不带全文）
python -m assertboard datasheet <datasheet.pdf>

# 写入 JSON 并附带完整文本，便于人工核对
python -m assertboard datasheet <datasheet.pdf> --lcsc C3001172 --mpn CH32V203C8T6 --text --json tmp/datasheet.json
```

抽取器为纯标准库实现（无第三方 PDF 依赖），支持：

- FlateDecode 内容流与 `/ObjStm` 压缩对象流展开，按 `/Pages` 树 `/Kids` 顺序遍历页面；
- 逐字体 `ToUnicode` CMap 与字体 `/Widths` 字宽（同一 PDF 混用 1 字节与 2 字节 Type0 字体不串码）；
- 只在 `BT ... ET` 内识别 `Tj` / `TJ` / `'` / `"` 文本算子，并跳过 `BI ... ID ... EI` 内嵌图像数据；
- 按 `(Tm/Td/TD/T*/cm)` 坐标把同行单元格聚类：大间距写为 Tab、小间距写为空格，保留 TJ 内的独立空格元素。

识别行格式：

- `键: 值 单位` / `键 = 值 单位`（如 `VDS(max): 30 V`、`RthJA = 62.5 °C/W`、`Tj(max): 150 °C`）
- 坐标重建表格行（如 `Drain-Source Voltage\tVDS\t30\tV`、`Maximum Junction-to-Ambient ...\t70\t90\t°C/W`）
- 描述性范围行（如 `Junction and Storage Temperature Range -55 to 150 °C` 取上限 150）

可识别的规范字段（别名见 `src/assertboard/evidence/datasheet.py`）：

| 字段 | 常见写法 | 单位 |
|---|---|---|
| `vds_max` / `vgs_max` | `VDS(max)` / `Drain-Source Voltage` 或表格列 `VDS` | V |
| `pd_max` | `Pd(max)` / `Power Dissipation` / `Rated Power` | W |
| `tj_max` / `ta_max` | `Tj(max)` / `Maximum Junction Temperature` | °C |
| `r_theta_ja` / `r_theta_jc` | `RθJA` / `RthJA` / `Maximum Junction-to-Ambient` | °C/W |
| `vin_max` / `vout` / `iout_max` | `VIN(max)` / `Maximum Input Voltage`、`Nominal Output Voltage`、`IOUT(max)` | V / V / A |
| `esd_hbm_v` | `ESD(HBM)` | V |

**防错配原则（宁可漏报、不可错配）**：

- 不把测试条件或营销文案当成最大额定值：例如 `VIN = 4.75V`（最小工作电压测试条件）、
  `VDS=30V,VGS=0V`（击穿电压条件）、`Output Current of 1A`（特性宣传句）均不会生成
  `vin_max` / `vds_max` / `iout_max`。`vin` 等裸符号后带 `=` 或 `:` 时直接跳过。
- `vds_max` 在 `Max` 列场景取末列上限；`tj_max` / `ta_max` 取多值中的最大值；`r_theta_ja` 取
  Max 列（更大热阻更保守）。`pd_max` 若出现在 `TA=70°C` 条件行（如 0.9W 而 25°C 为 1.4W），
  取到的是对应温度下的保守功率，**必须核对输出里的 `line` 原文与测试条件**后再写入快照。
- 多封装家族选型表（例如同一份电阻手册按 0402/0603/0805 列多行功率/电压矩阵）无法仅凭 PDF
  断定当前料号对应哪一行，抽取器**不猜**，需人工对照封装把额定值填入 `datasheet-snapshot.json`。
- 真实手册实测（2026-12-27）：AOS AO3400A（C20917，5 页 PDF）抽出
  `vds_max=30V / vgs_max=12V / pd_max=0.9W(TA=70°C) / tj_max=150°C / r_theta_ja=90°C/W`；
  AMS1117（C6186）抽出 `tj_max=125°C` 且不再误报 `VIN=4.75V` 为最大输入电压；某 9 页贴片电阻
  家族手册（C25804）因矩阵表对应关系不明保持 0 自动字段，交由人工复核填写。

同名参数出现多次时**保留首次值**，其余取值写入 `conflicts`，提醒手册可能有多个测试条件。
加密 PDF、非 PDF、解压后没有任何文本（扫描件）或超过大小上限时命令以退出码 2 报错，
不会返回空结果冒充成功。

### 2.2 手册快照

```json
{
  "schema": 1,
  "captured_at": "2026-12-26",
  "source": "pdf-extract + manual-review",
  "parts": {
    "C3001172": {
      "mpn": "CH32V203C8T6",
      "pdf": "datasheets/ch32v203.pdf",
      "fields": {
        "vds_max": {"value": 30, "unit": "V"},
        "tj_max": {"value": 150, "unit": "°C"},
        "r_theta_ja": {"value": 62.5, "unit": "°C/W"}
      }
    }
  }
}
```

`fields` 的每个值可写 `{"value": 数值, "unit": "单位"}`，也可直接写数值；`value` 必须是有限数。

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
- 判定：`applied > rated × limit_ratio` 为 FAIL；超过 `rated` 本身时 `detail` 标明「超过绝对
  最大额定值」。边界值等于限值算通过。证据缺失（位号不在网表、无立创编号、字段缺失）→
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
- `r_theta_ja` / `tj_max` 可内联，缺省的用 `r_theta_key`（默认 `r_theta_ja`）/ `tj_max_key`
  （默认 `tj_max`）从手册快照取；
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

- `Source Current` 表中的电压源支路名写作 `v1#branch`；快照保留原始键名，断言 `checks`
  里写 `"name": "v1"` 或 `"name": "v1#branch"` 都能命中（支路查询对 `#branch` 后缀等价互通）。
- `.op` 日志在 `Source Current` 表后紧跟 `Resistor models` / `Resistor` / `Vsource` 参数表；
  解析器在已读到数据行后遇到空行或非数值行即结束当前表，不会把 `rsh`、`narrow`、`i`、`p`
  等模型参数误当成支路电流。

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
  错配回归、字段解析（冲突与片段）、降额与热余量、SPICE（JSON / ngspice 文本与 CLI）。
- 新增 4 类断言均有 PASS 与 FAIL 双向求值覆盖（`tools/check_kind_test_coverage.py` 守护），
  未加入任何既有案例的断言集，因此既有案例的基线计数保持不变；盲审覆盖矩阵中它们
  如实列为 `no_local_case`（尚无真实模型盲审记录）。
- 已知边界：`datasheet` 抽取器不是完整 PDF 渲染器（不支持非 FlateDecode 文本流滤波器、
  扫描件 OCR、复杂跨页家族矩阵自动选行）；供应快照与手册数值的**真实性**由采集者与评审方
  负责，引擎只负责「按快照机械判定 + 证据可复核」。
