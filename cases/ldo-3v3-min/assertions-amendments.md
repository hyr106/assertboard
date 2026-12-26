# 断言集修订记录：ldo-3v3-min

> 本文件如实记录**画板之后**对断言集所做的全部变更：1 处修订（D1-10a，修正写错的断言）
> 与 1 处追加（D1-11，v0.6.0 让新断言类别 `led_current_limit_resistor` 进入真实案例）。
> 修订**不是**为了让结果好看：板子一个焊盘、一条走线都没有改；
> 修订的是断言本身写错的地方，且修订前后的判定结果都留有记录。

## 冻结与哈希

| 阶段 | SHA-256（`assertions.json`） | 说明 |
|---|---|---|
| 画板前冻结 | `6219cff8e0fd3325a0d8bfec04c5b76f5029c64e4e5cfbb859fec994c83715d3` | 写完断言集、开始建工程之前记录 |
| 修订 D1-10a 后 | `af8a76c3a9f96714dec2410c8e4870ba239aa374b51c0369fb70e0617f9e2d28` | 仅 D1-10a 一条断言变化 |
| 追加 D1-11 后（现行） | `eff0b425fe8c85ab69f04f2bddc83644ff4768ca69043aad87bfad2045875fb7` | v0.6.0（`1f5580f`）追加 1 条 D1-11 并重排格式；53 → 54 条 |

> 哈希口径：对 git 中的 LF 换行 blob 计算。Windows 上 `core.autocrlf=true` 检出的工作树文件为 CRLF，
> 其 sha256 为 `eebcaa77db978bd052c9c64d489952530095e510e0b2c775365990ca3cb091cf`；`assertions.sha256` 记录 LF blob 值（现行）。

## 修订 1：D1-10a 去掉 Gerber 的 `drl` 层要求

| 项 | 内容 |
|---|---|
| 断言 | `D1-10a` `production_file`（Gerber 制版文件必须存在、非空、含必要层） |
| 修订前 | `require_layers: ["gtl", "gbl", "gko", "drl"]` |
| 修订后 | `require_layers: ["gtl", "gbl", "gko"]` |
| 首次运行判定 | **FAIL**：`含 drl 层 / 缺失` |
| 触发原因 | 本板**零过孔、零通孔**（全贴片），嘉立创EDA「一键导出」因此不生成钻孔文件（`.DRL`）；Gerber 包内 12 个条目，含 `Gerber_DrillDrawingLayer.GDD`（钻孔图）但无钻孔文件 |
| 为什么这是断言写错而不是板子缺陷 | `intent.md` 只要求「Gerber 制版文件必须存在、非空、含必要层」，**没有要求板上有孔**；无孔板不需要钻孔文件是制版常识。要求「必须含 drl 层」等于凭空给设计加了一条意图之外的约束 |
| 为什么不去改板子 | 若为了满足这条断言而加安装孔或过孔，就是**让设计迁就写错的断言**——与本项目的纪律相反，且会污染案例 4「全部走线连通、不铺铜」的验证目的 |
| 意图是否仍被覆盖 | 是。其余层要求（顶层铜 `gtl`、底层铜 `gbl`、板框 `gko`）与 `min_entries: 10` 仍在；本板是否「零孔」由 `pcb_via_size`（D2-7，证据写明「核对 0 个过孔」）与 Gerber 条目共同佐证 |

## 未修订但需要说明的一处：D1-8d

`D1-8d`（`topology_path` VIN → 3V3 via `["U1"]`）首次运行判 **FAIL**，
但原因是**引擎缺陷**：拓扑模型按约定不把多引脚器件当作可穿越的边，
旧实现把「引擎无法穿越 IC」误报成「板子上没有这条通路」。

处理方式是**改引擎而不是改断言**：

- `src/assertboard/evidence/topology.py` 新增 `Topology.multinet` 与 `via_blocked_by_multinet()`
- `topology_path` / `topology_isolated` 在「via 只匹配到跨接多网络的器件且无可穿越边」时判 **UNVERIFIABLE** 并给出原因
- 两条不得降级的边界写成了测试：via 中仍有可穿越边时必须 FAIL；via 完全匹配不到器件时必须 FAIL
- 断言集**一字未改**，D1-8d 现在判 UNVERIFIABLE 并说明「请改用 net_connectivity / same_name_pins 判定引脚归属」

意图「VIN 与 3V3 只能经 U1 相连」的可判定部分仍由 D1-1（`net_connectivity`）、
D1-3（`same_name_pins`：U1 的 pin2 与 tab pin4 都接 3V3）、D1-8e（`topology_isolated`：
不得经 R/C/L/D 短接）覆盖。

## 回归验证

- 全量测试 **393 项全绿**（原 387 + 新增 6 项拓扑降级测试）
- 案例 1 基线不变：49 = 36 PASS / 7 FAIL / 6 UNVERIFIABLE（退出码 1）
- 案例 3 基线不变：34 = 31 PASS / 0 FAIL / 3 UNVERIFIABLE（退出码 0）

## 变更 2（追加）：v0.6.0 补入 D1-11（`led_current_limit_resistor`）

| 项 | 内容 |
|---|---|
| 时间与提交 | 2026-12-17，v0.6.0（`1f5580f`） |
| 变更 | 追加 1 条断言 `D1-11`（`led_current_limit_resistor`，`designators: ["D1"]`），断言集 53 → 54 条；同提交对文件做了缩进/换行重排 |
| 断言内容 | 「D1 指示灯必须经串联限流电阻 R1 接到第三个网络（非跨接 LED 两端的并联电阻）」 |
| 意图依据 | `intent.md` §2「电源指示」：`3V3` 经限流电阻 R1（1kΩ）驱动红色 LED D1 到 `GND`——该要求写于画板之前，未改意图（同提交仅更新了 §6 的基线条数注记） |
| 为什么追加 | 第 140 类断言 `led_current_limit_resistor`（新 20 类之一）此前没有任何真实案例使用；接入本案例使新类别获得真实 PASS 数据，并同步新增缺陷注入 `F27`（LED 无限流电阻，命中 `D1-11`） |
| 判定 | `D1-11` 判 **PASS**；5 厂商真盲审 5/5 一致 PASS（`docs/crosscheck-runs/v6-5vendor/ldo-d1-11.md`）。追加当时基线 54 = 50 PASS / 0 FAIL / 4 UNVERIFIABLE |
| 后续口径变化 | v0.9.117 起 `D2-7`（`pcb_via_size`）因本板零过孔由 PASS 改判 UNVERIFIABLE（引擎收紧空证据口径，断言集未改），现行基线 54 = 49 PASS / 0 FAIL / 5 UNVERIFIABLE，退出码 0 |
