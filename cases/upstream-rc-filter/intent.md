# 设计意图：小型 RC 低通测试板

制作一个小型 RC 低通测试板。三路接口 J1 含 IN、OUT、GND，R1 10 kΩ 串联 IN 到 OUT，C1 100 nF 并在 OUT 与 GND，双层板，板框约 25 × 20 mm。可参考上游 recipe 的电气拓扑，自行确定布局和布线，依照上游脚本执行构建、布线检查、网表比对。请使用离线库可获取的器件，避免依赖在线器件库。

> 来源：`docs/upstream-agent/prompt.txt`（上游 Agent 交接实测的原始需求，逐字保留）。
## 交付与生产验收

- 本板共 3 个器件：接口 J1、电阻 R1、电容 C1；原理图/PCB BOM 数量合计均须等于对应网表器件数；
- 原理图 ERC 不得有 error / fatalError（warning 不阻断）；
- 编辑器叠层总厚须落在 1.5–1.7 mm（标准 1.6 mm 板厚窗口）；
- 生产导出 `gerber`、`pcbBom`、`pnp` 必须存在且非空。
