# 盲审扩面候选断言（阶段 2 暂存区）

> 校验命令：`python tools/check_crosscheck_expansion.py --check`
> 数据文件：[`candidates.json`](candidates.json) · 离线预演归档：[`verification.json`](verification.json)

## 为什么先暂存、不直接并入 `cases/*/assertions.json`

盲审覆盖矩阵门禁（`tools/build_crosscheck_coverage.py --check`）规定：只要某个
`no_local_case` 种类出现在可盲审案例的断言集里、却还没有 ≥3 家真实复核员的盲审
记录，就会变成 `missing` 并阻断 CI。当前仍处于「统一 API 检验前不调用真实模型」
阶段，因此候选断言先集中保存在本目录：

- 逐条追溯到 `intent.md` / `selection.md`，不新增无意图依据的断言；
- 离线并入对应案例跑完整引擎，确认候选为 **PASS/FAIL 可判定** 且**既有断言判定不变**；
- 到 2027-02-01 ~ 02-05 统一 API 检验窗口，再并入案例、补 5 厂商盲审记录并刷新覆盖矩阵，
  把对应 `kind` 从 `no_local_case` 转为 `covered`。

## 当前批次（23 条候选 / 4 个案例 / 14 个缺口 kind）

| 案例 | 既有断言 | 并入候选后 | 候选数 | 覆盖的 `no_local_case` kind |
|---|---:|---:|---:|---|
| `i2c-pullup-min` | 35 | 42 | 7 | `i2c_pullup_bus_integrity`、`pull_resistor_present`、`decoupling_cap_present`、`component_value_range`、`component_mpn_allowlist` |
| `ldo-3v3-min` | 54 | 66 | 12 | `ldo_buck_in_out_caps`、`decoupling_cap_present`、`component_value_range`、`component_mpn_allowlist`、`component_mpn_pcb_footprint_pair`、`polarized_component_orientation`、`net_no_short_between_rails`、`net_forbidden_members` |
| `breath-led` | 53 | 55 | 2 | `usb_cc_and_vbus_protection`、`net_single_pin_orphan_check` |
| `dfm-prod-min` | 54 | 56 | 2 | `bom_dnp_and_value_sanity`、`pcb_via_to_via_clearance` |

去重后共 14 个当前覆盖矩阵中的 `no_local_case` 缺口（65 → 51 个待补），
23 条候选全部离线判定为 `PASS`，并入前后既有断言逐条判定一致。

## 逐条来源

- `i2c-pullup-min`：`intent.md §2` 明确要求 SDA/SCL 各经 4.7kΩ 上拉至 VCC、VCC-GND 跨接 100nF；
  `§1` 明确 U1 型号为 `24C02CT-I/SN`。
- `ldo-3v3-min`：`intent.md §2` 明确输入/输出各配一只 10µF 电容、R1=1kΩ、LED 指示、
  VIN 与 3V3 隔离不得经无源器件短接；`selection.md §1/§2/§4` 提供 U1/D1 型号与
  U1 的 SOT-223 封装 UUID。
- `breath-led`：`intent.md「供电与充电」`明确 Type-C 的 CC1/CC2 各经 5.1kΩ 下拉到 GND；
  `intent.md「已知且可接受的悬空引脚」`明确除所列引脚外不应有悬空引脚，因此禁止单引脚孤立命名网络。
- `dfm-prod-min`：`intent.md §6「BOM / CPL」「位号」「属性」`要求非 DNP 行有效、位号唯一、
  Value/MPN 至少一项有效；`§6「间距」`要求孔-孔 >= 0.90 mm。

## 后续步骤（阶段 4）

1. 将 `candidates.json` 中每个 target 的断言并入 `cases/<case>/assertions.json`，
   同步已归档的 `assertions.sha256` / 基线 / 文档数字；
2. 5 厂商盲审这些新增断言并写入 `docs/crosscheck-runs/` 的 `*.record.json`（`blind=true`）；
3. 覆盖矩阵重建后，确认这 14 个 kind 变为 `covered`，再把本批候选从暂存区移出。