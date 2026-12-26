# ldo-3v3-min 断言覆盖分析（缺陷注入实验的配套分析）

> 本文件由 `tools/gen_case4_coverage.py` 从
> `docs/defect-injection-case4/result.json` 与
> `cases/ldo-3v3-min/assertions.json` 计算生成，数字未手工填写。
> 复现口径见文末。
>
> **2026-12-26 注：本文件是 F01–F26 时点的历史归档，保留原样不重算。**
> 当前 `cases/ldo-3v3-min/assertions.json` 已增至 54 条 / 27 类（新增 `D1-11`），直接用本目录旧 `result.json`
> 重算会得到「26 种缺陷 + 27 类断言」的混合口径；`tools/gen_case4_coverage.py` 在不指定 `--study-dir` 时会拒绝覆盖本归档。
> 现行复跑命令见文末，输出到 `tmp/defect-injection-case4/`：现行 27 种缺陷为类别触发 26 / 27、条目触发 33 / 54。

## 为什么要做覆盖分析

「26 种注入缺陷全部检出」这个数字本身说明不了断言集的质量——
如果所有缺陷都只落在少数几类断言上，检出率再高也可能是**覆盖面很窄的巧合**。
首轮实验（F01–F12）跑完后本分析显示：26 类断言中有 **9 类从未被任何缺陷触发**，
因此补了第二批缺陷（F13–F26）专门覆盖这些盲区。本文件是补完之后的结果。

## 汇总

| 项 | 值 |
|---|---|
| 断言总数 | 53 |
| 断言类别数 | 26 |
| 注入缺陷数（不含对照组） | 26 |
| 被至少一种缺陷触发的**类别** | 25 / 26 |
| 未被触发的类别 | 无（`manual_confirm` 按设计不可机械触发） |
| 被至少一种缺陷触发的**断言条目** | 32 / 53 |
| 从未被触发的断言条目 | 21 |

## 各类别的触发情况

| 断言类别 | 触发 / 总数 | 未触发的条目 |
|---|---|---|
| `all_components_lcsc` | 1 / 1 | — |
| `bom_footprint_match` | 1 / 1 | — |
| `bom_netlist_match` | 1 / 1 | — |
| `component_count` | 1 / 1 | — |
| `component_footprint` | 1 / 7 | D1-5a, D1-5c, D1-5d, D1-5e, D1-5f, D1-5g |
| `component_lcsc` | 1 / 7 | D1-6a, D1-6b, D1-6c, D1-6e, D1-6f, D1-6g |
| `component_value` | 1 / 3 | D1-4b, D1-4c |
| `cpl_netlist_match` | 1 / 1 | — |
| `manual_confirm` | 0 / 3 | D3-0, D3-1, D3-2 |
| `net_connectivity` | 1 / 1 | — |
| `net_exists` | 4 / 4 | — |
| `pcb_board_size` | 1 / 1 | — |
| `pcb_component_footprint` | 2 / 5 | D2-9b, D2-9c, D2-9d |
| `pcb_component_inside_board` | 1 / 1 | — |
| `pcb_cpl_match` | 1 / 1 | — |
| `pcb_layer_count` | 1 / 1 | — |
| `pcb_net_routed` | 1 / 1 | — |
| `pcb_net_sync` | 1 / 1 | — |
| `pcb_parse_integrity` | 1 / 1 | — |
| `pcb_track_width` | 1 / 1 | — |
| `pcb_via_size` | 1 / 1 | — |
| `pin_floating` | 1 / 1 | — |
| `production_file` | 2 / 2 | — |
| `same_name_pins` | 1 / 1 | — |
| `topology_isolated` | 1 / 1 | — |
| `topology_path` | 3 / 4 | D1-8d |

## 从未被任何注入缺陷触发的断言（逐条说明原因）

| 断言 | 类别 | 说明 |
|---|---|---|
| D1-4b | `component_value` | 同类别已有条目被触发（D1-4a），本条为同类兄弟条目，未单独构造缺陷 |
| D1-4c | `component_value` | 同类别已有条目被触发（D1-4a），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5a | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5c | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5d | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5e | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5f | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-5g | `component_footprint` | 同类别已有条目被触发（D1-5b），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6a | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6b | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6c | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6e | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6f | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-6g | `component_lcsc` | 同类别已有条目被触发（D1-6d），本条为同类兄弟条目，未单独构造缺陷 |
| D1-8d | `topology_path` | 引擎建模边界：拓扑模型不把多引脚器件当可穿越边，`via=["U1"]` 只匹配到跨接多网络器件且无可穿越边 → 判 UNVERIFIABLE；该断言在任何注入下都不会变成 FAIL（已由测试固化） |
| D2-9b | `pcb_component_footprint` | 同类别已有条目被触发（D2-9a, D2-9e），本条为同类兄弟条目，未单独构造缺陷 |
| D2-9c | `pcb_component_footprint` | 同类别已有条目被触发（D2-9a, D2-9e），本条为同类兄弟条目，未单独构造缺陷 |
| D2-9d | `pcb_component_footprint` | 同类别已有条目被触发（D2-9a, D2-9e），本条为同类兄弟条目，未单独构造缺陷 |
| D3-0 | `manual_confirm` | 按设计不可机械判定（温升纹波 / ESR 稳定窗口 / LED 亮度需人工核算），注入无法触发 |
| D3-1 | `manual_confirm` | 按设计不可机械判定（温升纹波 / ESR 稳定窗口 / LED 亮度需人工核算），注入无法触发 |
| D3-2 | `manual_confirm` | 按设计不可机械判定（温升纹波 / ESR 稳定窗口 / LED 亮度需人工核算），注入无法触发 |

## 每条被触发的断言由哪些缺陷触发

| 断言 | 类别 | 触发它的缺陷 |
|---|---|---|
| D1-0 | `component_count` | F16, F19 |
| D1-1 | `net_connectivity` | F01, F02, F03, F16, F19, F20, F21, F22 |
| D1-10a | `production_file` | F11 |
| D1-10b | `production_file` | F19, F26 |
| D1-2 | `pin_floating` | F01, F02, F19, F20, F21 |
| D1-3 | `same_name_pins` | F02 |
| D1-4a | `component_value` | F13 |
| D1-5b | `component_footprint` | F14 |
| D1-6d | `component_lcsc` | F15 |
| D1-6h | `all_components_lcsc` | F15 |
| D1-7a | `net_exists` | F01, F19 |
| D1-7b | `net_exists` | F16, F19, F22 |
| D1-7c | `net_exists` | F02, F16, F19, F20 |
| D1-7d | `net_exists` | F19, F21 |
| D1-8a | `topology_path` | F01 |
| D1-8b | `topology_path` | F16, F20 |
| D1-8c | `topology_path` | F21 |
| D1-8e | `topology_isolated` | F22 |
| D1-9a | `bom_netlist_match` | F12, F16, F19 |
| D1-9b | `cpl_netlist_match` | F10, F16, F19 |
| D1-9c | `bom_footprint_match` | F04, F14 |
| D2-0 | `pcb_board_size` | F17 |
| D2-1 | `pcb_layer_count` | F25 |
| D2-2 | `pcb_net_sync` | F01, F02, F03, F06, F16, F19, F20, F21, F22 |
| D2-3 | `pcb_net_routed` | F05, F06, F07 |
| D2-4 | `pcb_component_inside_board` | F07 |
| D2-5 | `pcb_cpl_match` | F07, F10 |
| D2-6 | `pcb_track_width` | F09 |
| D2-7 | `pcb_via_size` | F23 |
| D2-8 | `pcb_parse_integrity` | F18 |
| D2-9a | `pcb_component_footprint` | F24 |
| D2-9e | `pcb_component_footprint` | F08 |

## 已知盲区与边界（如实记录）

1. **D1-8d 无法被注入覆盖**：见上表说明。这是引擎的建模边界，不是板子缺陷。
2. **条目级覆盖 32 / 53**：未触发的 21 条中，17 条是同类别的兄弟条目（例如只对 R1 注入了值错误，未对 C1/C2 单独注入），3 条是 `manual_confirm`，1 条是 D1-8d。**未为凑覆盖率而补缺陷**——每种缺陷都必须对应本板可能真实发生的错误。
3. **网表损坏类缺陷已可检出**：F26（非 JSON 网表）此前会让引擎直接崩溃，只能记为「执行出错」而无法检出；现已容错，由生产文件断言 D1-10b 检出，依赖网表的断言降级为 ERROR（取证失败），不误报为板子缺陷。
4. **空网表不再真空通过**：F19 把网表截断成空 JSON 后，`all_components_lcsc` 曾因「核对 0 个器件」判 PASS；现改为 ERROR，由 `tests/test_robustness.py::TestEmptyNetlist` 锁住。

## 复现口径

> 下列命令复跑现行口径（27 种缺陷），输出到 `tmp/`，不覆盖本历史归档。

```bash
PYTHONPATH=src python -m assertboard inject cases/ldo-3v3-min \
    --json tmp/defect-injection-case4/result.json --md tmp/defect-injection-case4/report.md
PYTHONPATH=src python tools/gen_case4_coverage.py --study-dir tmp/defect-injection-case4
```

计算方式：遍历 `result.json` 中所有 `layer != "control"` 的变体，
取其 `new_fail_ids`（相对基线的新增 FAIL）并集，
再与 `assertions.json` 的 `id → kind` 映射求交。
类别级覆盖由 `tests/test_case4_injection.py::test_every_mechanical_kind_is_exercised` 固化为回归测试。
