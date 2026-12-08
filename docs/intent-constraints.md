# 新增三类工程意图断言

| 断言 | 适用的设计意图 | 取证与判定 |
| --- | --- | --- |
| `component_value_range` | 允许某电阻、电容或电感采用一个标称值区间 | 从原理图网表取 `Value`，换算至 `ohm`、`F` 或 `H` 后比较，包括两端。支持 `4K7`、`0R`、`100 nF`、`4µ7H` 等写法。缺值、格式不明或量纲不符时需人工确认。 |
| `component_mpn_allowlist` | 某位号只能采用批准的厂商料号或替代料号 | 读取原理图网表的 `Manufacturer Part` 做精确比对。没有字段时需人工确认。批准清单由设计方给出。 |
| `net_forbidden_members` | 已知的一组引脚禁止连接到某个网络 | 按位号、引脚编号核对实际网络。发现真实接入就给出违反项；目标网络或指定引脚缺少证据时需人工确认。 |

断言参数示例，来源字段应填项目的设计要求、物料批准清单或评审条款。

```json
{
  "assertions": [
    {"id": "RANGE-1", "kind": "component_value_range", "description": "定时电阻 R1 为 9.5–10.5 kΩ", "source": "设计规格 §3", "params": {"designator": "R1", "unit": "ohm", "min_si": 9500, "max_si": 10500}},
    {"id": "PART-1", "kind": "component_mpn_allowlist", "description": "U1 使用批准型号", "source": "批准物料表 §2", "params": {"designator": "U1", "allowed_mpn": ["TLV75533PDBVR"]}},
    {"id": "NET-1", "kind": "net_forbidden_members", "description": "U2.5 禁止接入 VBUS", "source": "接口规格 §4", "params": {"net": "VBUS", "members": ["U2.5"]}}
  ]
}
```

标称值检查覆盖工程声明的参数。器件实测值、额定功率、工作条件下容值和库存需要另外取证。新类型已注册到 CLI、MCP 类型清单和模型生成规格。

在呼吸灯工程副本用嘉立创 EDA 现场取证，7 条能力验证得到 3 通过、3 违反、1 需人工确认。三个真实违反分别为 R5 的 100 Ω 落在实验区间之外、U1 的 `LMC555CMX/NOPB` 与批准清单中的 `LMC555CMX` 不同，以及 R6.2 实际接入禁止的 GND。找不到 R6.99 的引脚证据时标记为需人工确认。[断言参数与逐项结果](intent-constraints-result.json)
