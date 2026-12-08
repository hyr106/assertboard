# 工程意图断言扩展

| 断言 | 适用的设计意图 | 取证与判定 |
| --- | --- | --- |
| `component_value_range` | 允许某电阻、电容或电感采用一个标称值区间 | 从原理图网表取 `Value`，换算至 `ohm`、`F` 或 `H` 后比较，包括两端。支持 `4K7`、`0R`、`100 nF`、`4µ7H` 等写法。缺值、格式不明或量纲不符时需人工确认。 |
| `component_mpn_allowlist` | 某位号只能采用批准的厂商料号或替代料号 | 读取原理图网表的 `Manufacturer Part` 做精确比对。没有字段时需人工确认。批准清单由设计方给出。 |
| `net_forbidden_members` | 已知的一组引脚禁止连接到某个网络 | 按位号、引脚编号核对实际网络。发现真实接入就给出违反项；目标网络或指定引脚缺少证据时需人工确认。 |
| `pin_voltage_window` | 指定引脚只允许接入某个电压范围的电源网络 | 按网表查到实际网络，将该网络声明的 `[最小电压, 最大电压]` 与该引脚允许区间比较。整个电源电压区间都需要落在允许范围内。实际网络从网表取证，电压上下限由意图声明。 |
| `component_mpn_pcb_footprint_pair` | 每种批准替代料只允许搭配对应的 PCB 封装 | 比较原理图厂商料号与 PCB `footprint_uuid` 的组合。两个字段都需要来自同一条批准记录。缺任一侧证据时需人工确认。 |

断言参数示例，来源字段应填项目的设计要求、物料批准清单或评审条款。

```json
{
  "assertions": [
    {"id": "RANGE-1", "kind": "component_value_range", "description": "定时电阻 R1 为 9.5–10.5 kΩ", "source": "设计规格 §3", "params": {"designator": "R1", "unit": "ohm", "min_si": 9500, "max_si": 10500}},
    {"id": "PART-1", "kind": "component_mpn_allowlist", "description": "U1 使用批准型号", "source": "批准物料表 §2", "params": {"designator": "U1", "allowed_mpn": ["TLV75533PDBVR"]}},
    {"id": "NET-1", "kind": "net_forbidden_members", "description": "U2.5 禁止接入 VBUS", "source": "接口规格 §4", "params": {"net": "VBUS", "members": ["U2.5"]}},
    {"id": "RAIL-1", "kind": "pin_voltage_window", "description": "U1.8 只能接兼容的电源轨", "source": "引脚额定值与电源设计规格", "params": {"designator": "U1", "pin": "8", "allowed_v": [3.0, 3.6], "rails_v": {"3V3": [3.15, 3.45], "VBUS": [4.75, 5.25]}}},
    {"id": "PAIR-1", "kind": "component_mpn_pcb_footprint_pair", "description": "U1 使用批准的料号和封装组合", "source": "替代料批准表 §1", "params": {"designator": "U1", "allowed_parts": [{"mpn": "EXAMPLE-A", "footprint_uuid": "0123456789abcdef0123456789abcdef"}]}}
  ]
}
```

标称值检查覆盖工程声明的参数。器件实测值、额定功率、工作条件下容值和库存需要另外取证。新类型已注册到 CLI、MCP 类型清单和模型生成规格。

在呼吸灯工程副本用嘉立创 EDA 现场取证，7 条能力验证得到 3 通过、3 违反、1 需人工确认。三个真实违反分别为 R5 的 100 Ω 落在实验区间之外、U1 的 `LMC555CMX/NOPB` 与批准清单中的 `LMC555CMX` 不同，以及 R6.2 实际接入禁止的 GND。找不到 R6.99 的引脚证据时标记为需人工确认。[断言参数与逐项结果](intent-constraints-result.json)

0.3.0 版在本机从 LDO 工程副本取证后，两条新断言均通过。把现场证据在内存中派生为两种缺陷，分别将 `C2.1` 错接到 `VIN`、将 `U1` 的原料号搭配另一个批准项的 PCB 封装，均被检出。再将电源轨或 PCB 封装证据置为未知，两项均返回需人工确认。实验保留工程哈希、声明上下限和实际封装 UUID。[两项断言的逐条结果](intent-constraints-release-result.json)
