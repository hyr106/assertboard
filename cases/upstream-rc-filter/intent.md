# 设计意图：小型 RC 低通测试板

制作一个小型 RC 低通测试板。三路接口 J1 含 IN、OUT、GND，R1 10 kΩ 串联 IN 到 OUT，C1 100 nF 并在 OUT 与 GND，双层板，板框约 25 × 20 mm。可参考上游 recipe 的电气拓扑，自行确定布局和布线，依照上游脚本执行构建、布线检查、网表比对。请使用离线库可获取的器件，避免依赖在线器件库。

> 来源：`docs/upstream-agent/prompt.txt`（上游 Agent 交接实测的原始需求，逐字保留）。