# PCB 工程线宽规则复验

`pcb_track_width` 支持 `use_project_rules: true`。案例 1 的 `B3-6` 读取 `.epcb2` 中已启用的默认 `TRACK` 规则，再用 `LINE.width` 核查带网名的直线走线。违反项给出网络、铜层、图元 ID、线段中点及实测与下限。意图直接给定最小线宽时使用 `min_width_mm`。可以用 `nets`、`layer_ids` 限定范围，范围内有指定网络或铜层未取得可判定的走线时返回需人工确认。

## 用嘉立创 EDA DRC 对照

在 `breath-led` 的工程副本上使用 `lceda-pro 4.1.126` 采集 DRC。PCB 的 `unit` 字段为 `mm`，但用 EDA 的 `Track Error` 复核可知，默认规则 `copperThickness1oz` 的 `stroMin=5` 表示 5 mil（0.127 mm）。备用规则 `copperThickness2oz` 没有出现在默认规则的判定结果中。[嘉立创文件格式](https://github.com/easyeda/easyeda-client-cli/blob/main/easyeda-format.md) · [原生 DRC 与 AssertBoard 判定记录](native-drc.json)

| 工程副本 | 嘉立创 EDA | AssertBoard `B3-6` |
| --- | --- | --- |
| 原始对照 D00 | 0 项 DRC 违反 | 198 段直线走线通过 |
| D10，顶层 `N2_LED` 一段改为 3 mil | `copperThickness1oz` 报 1 项，允许 5–100 mil | 违反，定位到 `N2_LED` 顶层线段 |
| 底层 `GND` 一段改为 3 mil | 同一规则报 1 项，允许 5–100 mil | 违反，定位到 `GND` 底层线段 |
| 对照，顶层 `N2_LED` 一段改为 6 mil | 0 项 DRC 违反 | 通过 |

在两个 6 mil 样本中另写入 `RULE_SELECTOR` 以验证覆盖规则。客户端均报 0 项违反，其中单独将该网络绑定到 2 oz 规则的临界样本也未提示违反，现有观察无法确认这些写入的绑定在客户端生效。AssertBoard 遇到 `TRACK` 选择器时返回 `UNVERIFIABLE`。[规则与选择器格式](https://prodocs.easyeda.com/cn/format/pcb/rule/) · [原生 DRC 与 AssertBoard 判定记录](native-drc.json)

### 四层板内层线宽复验

2026-12-08 在本机嘉立创 4.1.126 上打开官方徽章四层板的三个临时副本。每份副本从首批合适的电源网络直线段中选取八段，依次布置在顶层、底层、Inner1、Inner2，每层两段。以 DRC 返回的图元 ID 与断言逐段对照。局部移动走线还会产生连通性或间距诊断，本试验比较 `Track Error`。[四层实测 JSON](inner-layer-native.json)

| 副本 | 源文件中设定的规则与走线 | 嘉立创 DRC | AssertBoard |
| --- | --- | --- | --- |
| 统一下限 | 保留默认单行 `layerId=1`、下限 5 mil，每层各放一段 3 mil 和 6 mil | 四段 3 mil 走线均报错，四段 6 mil 走线未报宽度错 | 与 DRC 命中相同的四个图元，覆盖两层内层 |
| 多行下限 | 顶层、底层、Inner1、Inner2 分别写入 5、7、8、9 mil，每层各放一段 6 mil 和 10 mil | 未对预期临界段报告线宽错误 | 需人工确认规则实际生效口径 |
| 部分分层 | 顶层写 5 mil、Inner1 写 8 mil，每层各放一段 6 mil 和 10 mil | 未对 Inner1 的 6 mil 段报告线宽错误 | 需人工确认规则实际生效口径 |

保留默认单行规则时，原始双层呼吸灯的 198 段和原始四层徽章的 2475 段直线均通过。原始四层板的直线在两个外层，内层覆盖由上述实测副本给出。按设计方单独提供的阈值也能验收内层。例如对多行副本的 Inner1 给出 0.2 mm 下限，断言检出 6 mil 走线并提供图元和坐标。

```json
{
  "id": "PCB-WIDTH-IN1",
  "kind": "pcb_track_width",
  "description": "Inner1 的直线走线至少 0.2 mm",
  "source": "填写项目中规定该阈值的图纸或制造要求",
  "params": { "min_width_mm": 0.2, "layer_ids": [15] }
}
```

当前的工程规则模式覆盖经过原生 DRC 实证的统一下限。源中出现多行规则、规则选择器或无有效直线段时返回需人工确认。

## 用同一批 13 种注入缺陷比较断言集

| 断言集 | 注入检出 | PCB 注入检出 | 检出 D10 |
| --- | --- | --- | --- |
| 手写断言 | 13/13 | 4/4 | `B3-6` |
| `gpt-6.2-sol`，此前工程摘要 | 12/13 | 3/4 | 漏检 |
| `gpt-6.2-sol`，加入线宽规则证据 | 12/13 | 3/4 | 漏检 |
| `gpt-6.2-sol`，加入线宽规则证据并同步已有验收意图 | 13/13 | 4/4 | `G-33`，调用 `use_project_rules: true` |

本轮两次模型调用的系统提示与工程摘要 SHA-256 一致。第一次保留原意图，模型未生成线宽断言。第二次把手写 `B3-6` 已有的交付要求同步到[案例意图](../../../cases/breath-led/intent.md)，模型据此生成 `G-33`。每种条件各调用一次。手写断言经完整注入实验检出 13/13，D00 对照组零误报。模型断言集在原板上的其他发现需逐项核对。[仅补证据时的断言](evidence-only/gpt-6.2-sol.assertions.json) · [仅补证据的调用记录](evidence-only/gpt-6.2-sol.record.json) · [补充意图后的断言](gpt-6.2-sol.assertions.json) · [补充意图后的调用记录](gpt-6.2-sol.record.json) · [逐缺陷对照](quality.md)

## 复跑

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard inject cases/breath-led --defects D00,D10 --keep --work tmp/track-verify
python -m assertboard runtime tmp/track-verify/D10 --out tmp/D10.runtime.json
python -m unittest discover -s tests -p test_pcb.py -q
```

```powershell
$dir = 'docs/assertion-quality/project-track-rules'
python -m assertboard quality cases/breath-led --no-default `
  --set '手写断言集=cases/breath-led/assertions.json' `
  --set 'gpt-6.2-sol 原摘要=docs/assertion-quality/engineering-evidence/gpt-6.2-sol.assertions.json' `
  --set "gpt-6.2-sol 补规则证据=$dir/evidence-only/gpt-6.2-sol.assertions.json" `
  --set "gpt-6.2-sol 补规则证据与意图=$dir/gpt-6.2-sol.assertions.json"
```
