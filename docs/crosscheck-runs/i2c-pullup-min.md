# 多模型交叉验证报告：i2c-pullup-min

生成时间：2026-12-05T16:58:20
复核员：zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol、deepseek/deepseek-flash、deepseek/deepseek-v4-pro
复核范围：non-pass

## 汇总

| 项 | 数量 |
|---|---|
| 复核条数 | 3 |
| 一致 consensus | 2 |
| 分歧 disputed | 1 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **1** |

## 升级为人工复核（分歧或不完整）

### C2-3 — 全部网络焊盘必须被铜连通；GND 靠铺铜连通时应判为不可判定而非违反

- 引擎判定：`UNVERIFIABLE`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：zeoapi/gpt-6.2-astra、zeoapi/gpt-6.2-sol、deepseek/deepseek-flash
- `zeoapi/gpt-6.2-astra` → `PASS`（≠ 引擎，置信 high）：证据表明 GND 的焊盘分组可能通过未建模的覆铜连通，且实际存在 POURED 覆铜记录，无法据此确认分裂或连通。因此将该情况判为 UNVERIFIABLE，符合断言中对铺铜连通的要求。
- `zeoapi/gpt-6.2-sol` → `PASS`（≠ 引擎，置信 high）：证据明确显示 GND 焊盘被判为分裂，但存在未建模的同网络覆铜，无法排除通过铺铜连通。因此按断言要求应判为不可判定，工具给出的 UNVERIFIABLE 与证据一致。
- `deepseek/deepseek-flash` → `PASS`（≠ 引擎，置信 high）：断言明确要求 GND 靠铺铜连通时判为不可判定而非违反；引擎记录显示 GND 存在孤立分组，但同网络在 layer 2 有 GND_BOTTOM 覆铜且铜皮记录为 POURED、几何未被引擎建模，无法排除经铺铜导通的可能，故 UNVERIFIABLE 与证据一致。判定口径与断言自述完全吻合，证据也足以支撑这一不确定结…
- `deepseek/deepseek-v4-pro` → `UNVERIFIABLE`（= 引擎，置信 high）：证据仅显示GND被初步判为分裂，但存在未建模的GND_BOTTOM铺铜和POURED记录，无法排除经铺铜导通；其他网络亦无完整连通证据，因此无法认定断言成立或违反。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| C3-0 | `UNVERIFIABLE` | 4 个 | zeoapi/gpt-6.2-astra: 证据为空，未提供实际总线电容、通信速率、供电电压或上升时间等核算所需数据，无法判断4.7kΩ是否匹配。该断言本身定义明…；zeoapi/gpt-6.2-sol: 证据为空，未提供实际总线电容、速率、供电电压或上升时间等参数，无法核算4.7kΩ是否匹配。该断言本身要求人工核算，并非…；deepseek/deepseek-flash: 证据字段为空，未提供任何总线电容、速率或供电电压数据，无法核算 4.7kΩ 上拉是否满足上升时间与灌电流约束。该断言本…；deepseek/deepseek-v4-pro: 证据为空，该断言本身要求人工核算上拉电阻匹配性，现有证据不足以支撑成立或违反的结论。 |
| C3-1 | `UNVERIFIABLE` | 4 个 | zeoapi/gpt-6.2-astra: 未提供任何实际铺铜或连通性证据，无法确认 7 个 GND 焊盘是否确实连通。该断言明确要求在 EDA 或 Gerber…；zeoapi/gpt-6.2-sol: 现有证据为空，未提供底层铺铜或 Gerber 中 7 个 GND 焊盘连通情况。该断言要求人工检查，而工具仅说明无法解…；deepseek/deepseek-flash: 证据为空，没有任何关于底层铺铜实际覆盖范围或 GND 焊盘连通性的可读证据。该断言是人工确认项，需要查看铺铜几何或 G…；deepseek/deepseek-v4-pro: 证据为空，无法验证GND铺铜是否连通7个GND焊盘；引擎亦明确不解释铺铜几何，需人工或Gerber核对，故不足以支撑任… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
