# 双层与四层板级验收

2026-12-08 在本机嘉立创 EDA 专业版 4.1.126 复验。断言规格现有 56 类，以下断言均可在交接断言集中引用，也可通过 MCP 查询类型。

| 断言 | 判定依据 | 参数 |
| --- | --- | --- |
| `pcb_stackup_thickness` | 编辑器 `getStackup()` 返回的总厚度或指定铜层、介质层厚度。报告同时保留原始值与换算后的毫米值。 | `range_mm` 为正数闭区间，选填 `layer_id`。 |
| `pcb_net_track_layers` | PCB 源文件的 LINE、ARC 和已启用铜层。直线违反项附网络、层和中点坐标，弧线附网络、层和图元 ID。 | `net` 为网络名，`allowed_layer_ids` 为允许的铜层 ID 列表。 |
| `pcb_track_pair_clearance` | 两网同层 LINE 的中心线距离扣除两段各自半线宽，取每个铜层的最小铜边间距。报告附网络、铜层、两个图元 ID 和第一段线的中点坐标。 | `nets` 为两个不同网络名，`min_clearance_mm` 为设计规定的最小间距，选填 `layer_ids`。 |

`pcb_stackup` 继续检查层数和铜层类型顺序。铜层数与叠层明细相互矛盾、铜层物理顺序无法确定时返回需人工确认。新断言的厚度范围、允许走线层须有设计或制造依据。找不到指定层、缺少厚度单位、没有读到指定网络的走线时返回需人工确认。

| 本机原工程 | 总厚度 | 单层厚度 | 走线层 |
| --- | --- | --- | --- |
| RC 双层板 | 1.60005 mm | 顶层铜 0.0350266 mm | OUT 有 3 段顶层走线，限定顶层通过，限定底层违反。 |
| 官方徽章四层板 | 1.69368 mm | 介质层 Dielectric2 为 0.0118182 mm | 3V3 有 107 段走线，允许顶层和底层通过，只允许顶层违反。 |

每个工程对总厚和单层厚分别执行一组范围内、一组范围外的断言。两块板合计 **6 条通过、6 条违反，均符合预期**。这些范围用于验证求值器，项目设计要求仍取各自的已冻结意图。另在四层板副本中把一段 5V 走线从顶层移到 Inner2。顶层限定断言由通过变为违反，定位到铜层 ID 16 和中点 `(12.0625, -30.5919) mm`。

现有板级检查还包括板框、叠层、指定层覆铜、原理图和 PCB 网表一致性、布通以及 DRC。走线层断言覆盖 LINE 和 ARC。统一默认线宽规则已在四层板的外层和两个内层逐段对照嘉立创 DRC，另可按铜层传入设计方给定的最小线宽。[四层线宽实测](assertion-quality/project-track-rules/README.md#四层板内层线宽复验)

平面覆铜和回流连续性、自动解析工程间距规则、阻抗与差分长度、盲埋孔跨层范围、制造方工艺限制需要各自的工程证据。六层及更多层采用相同的断言机制，实测覆盖需由对应层数的真实工程及注入缺陷建立。

## 指定网络的同层走线间距

以下断言适用于设计已经给出两网走线最小间距的工程。填写实际网络名和铜层 ID。省略 `layer_ids` 时，核对两网都有可用直线的铜层。

```json
{
  "id": "CLEAR-1",
  "kind": "pcb_track_pair_clearance",
  "description": "Inner1 的 USB_DP 与 USB_DM 直线走线铜边至少相距 0.20 mm",
  "source": "本机对照实验的预设要求",
  "params": {"nets": ["USB_DP", "USB_DM"], "min_clearance_mm": 0.2, "layer_ids": [15]}
}
```

在 RC 双层板顶层和官方徽章四层板 Inner1 的临时副本上放置两段平行的 8 mil 走线。对照组的中心间距为 20 mil，铜边净距为 12 mil。注入组将中心间距收窄至 10 mil，铜边净距为 2 mil。AssertBoard 使用预先设定的 0.20 mm 下限，嘉立创使用工程中已有的 DRC 规则。两边均通过指定图元 ID 核对这两段走线。[嘉立创设计规则](https://prodocs.lceda.cn/cn/pcb/design-design-rule/) · [本机逐图元记录](track-clearance-native.json)

| 工程和指定层 | 对照组 | 注入组 |
| --- | --- | --- |
| RC 双层板顶层，`IN / OUT` | 0.3048 mm，通过。嘉立创未对目标线对报间距违反。 | 0.0508 mm，违反。嘉立创报出相同两个图元。 |
| 徽章四层板 Inner1，`USB_DP / USB_DM` | 0.3048 mm，通过。嘉立创未对目标线对报间距违反。 | 0.0508 mm，违反。嘉立创报出相同两个图元。 |

断言的范围是指定两网的同层直线铜边，完整的板级间距仍通过嘉立创 DRC 检查。缺少两网的同层配对、指定铜层证据不足、直线缺少有效几何或检查范围出现弧线时需要复核。已经定位到的直线间距违反仍会报告。

## 工程格式预检

从仓库根目录运行以下 PowerShell 命令。输出路径须为新文件。

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard format-check cases/upstream-rc-filter/project --json tmp/rc-format.json
```

`format-check` 用 JSON 解析器读取 `.eprj3` 清单，对 `.esch2`、`.epcb2`、`.epan2`、`.ecfg` 逐文件运行 `lceda-pro format validate --lenient true`。报告保留文件相对路径、官方代码、严重程度，以及官方提供的行号、图元 ID 和文档类型。源码预检覆盖已交付的文档，工程内跨文档一致性由后续客户端取证和断言继续检查。[嘉立创目录工程格式](https://github.com/easyeda/easyeda-eprj3-format/blob/main/README.md)

独立命令退出码为 0 通过预检、1 源码结构损坏、2 校验证据缺失、3 需人工复核。交接调用先在快照上预检，再打开工程取证。交接遇到结构损坏返回 `blocked`、退出码 2，并在 `format-validation.json` 中保留证据。

这次预检通过了 **7 份本机工程**。RC 双层板、同总线双 EEPROM 对照和冲突原理图各有一处库符号图片引用缺失，经本机工程回读核对后标为格式提示。原始官方错误保留，电气断言照常运行。RC 双层工程随后完成现场交接，得到 5 通过、3 违反，和原有验收记录一致。官方徽章工程记录了 28 条官方告警，正常完成预检。[RC 工程原始交接记录](upstream-agent/README.md)

对 RC 工程的五份临时副本分别注入损坏。五份均在 `stage=format` 阻断，未进入现场取证。

| 注入 | 诊断 | 位置 |
| --- | --- | --- |
| PCB 走线载荷不是 JSON | `DATA_NOT_JSON` | `pcb/PCB1.epcb2` 第 367 行 |
| PCB 走线记录头不是 JSON | `HEAD_NOT_JSON` | `pcb/PCB1.epcb2` 第 367 行 |
| PCB 源文件为空 | `EMPTY_INPUT` | `pcb/PCB1.epcb2` |
| 删除第一条文档头 | `DOCHEAD_NOT_FIRST` | `pcb/PCB1.epcb2` 第 1 行 |
| 清单 JSON 不合法 | `MANIFEST_NOT_JSON` | `upstream-rc-filter.eprj3` 第 2 行 |

六个案例在七份源工程上复采，工程哈希一致。四组既有电气缺陷全部检出，共 46/46，对照组无新增误报。官方四层板仍为 18 通过、2 违反、1 需人工确认。[本机复验入口](../tools/verify_local_cases.py) · [官方四层板验收报告](official-4layer/report.md)
