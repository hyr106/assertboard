# 多模型交叉验证报告：eight-layer-hs

生成时间：2026-12-17T15:51:17
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 a25bd3cc91a2e357）
提示词版本：crosscheck-blind-prompt/2（指纹 d1803f6e809d）
重试策略：失败或响应不合法的单个复核员最多重试 2 次（间隔 3 秒）；`real_model_calls` 统计真实调用尝试次数
矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 53 |
| 复核条数 | 17 |
| 一致 consensus | 12 |
| 分歧 disputed | 5 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 0 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **5** |

## 升级为人工复核（分歧或不完整）

### EL-11 — Inner2 上 HS_P/HS_N 对内耦合铜边间距在 [0.12, 0.25] mm 且不跨越 Inner1 GND 分割

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：Inner2（层16）上 HS_P 与 HS_N 的线边缘最小间距实测为 0.1524 mm，落在 [0.12,0.25] mm 内，但摘要明确说明覆铜仅给出边框、未提供裁剪后的实际铜皮几何，因此无法判断 HS_P/HS_N 是否跨越 Inner1（层15）GND 分割，也无法确认圆弧段（HS_P 层16 的 TPc…
- `zeoapi/gpt-6.2-astra` → `FAIL`（≠ 引擎，置信 high）：层16上，HS_P 的 180° 圆弧两端同在 x=6.096 mm，纵向相距 0.711 mm，故弧顶横向偏移约 0.356 mm。HS_N 中心线在 x=6.401 mm，两线均宽 0.152 mm：若圆弧朝向 HS_N，两条中心线必相交；若背离 HS_N，弧顶处铜边间距约为 0.509 mm，两种情况均违反 […
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：Inner2（层16）的 HS_P 与 HS_N 走线边缘间距实测为 0.1524 mm，处于 [0.12, 0.25] mm 范围内；但摘要明确仅提供 Inner1（层15）GND_INNER1 覆铜边框，未提供裁剪后的实际铜皮几何，无法判定差分对是否跨越 Inner1 GND 分割及其分割间隙是否不大于 0.2 …

### EL-18 — J1/J2/U1/U2 须有可见顶层位号丝印及距 1 脚 <= 2.0 mm 的 1 脚标识

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `FAIL`（≠ 引擎，置信 high）：丝印图元中仅有 4 条字符串丝印（silk_p1_j1/j2/u1/u2，text=1），没有任何 J1/J2/U1/U2 的位号丝印（如 "J1"、"U1"），不满足 require_refdes_visible=true；虽 1 脚标识存在且距 1 脚焊盘约 1.1 mm（如 J1.1 在 5.080,5.080…
- `zeoapi/gpt-6.2-astra` → `FAIL`（≠ 引擎，置信 high）：第 4.10 节完整列出 40 条丝印图元，其中仅有的 4 条顶层文字均为“1”，用于标记引脚，而非器件位号。J1、J2、U1、U2 均缺少断言要求的可见顶层位号丝印。（共尝试 2 次后成功）（矛盾复核前为 FAIL，命中「满足」）
- `minimax/minimax-m4` → `FAIL`（≠ 引擎，置信 high）：顶层丝印清单完整展示了40条图元，其中 J1/J2/U1/U2 仅有 text=1 的1脚标识，未见可见位号文本（如 J1、J2、U1、U2）；因此不满足 require_refdes_visible。各1脚标识分别位于(4.191,4.445)、(4.191,32.385)、(21.971,9.525)、(21.9…

### EL-20 — 天线禁布区 ANT_KEEPOUT 内严禁放置器件、过孔、走线或覆铜

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅说明存在 1 个禁布区 ANT_KEEPOUT，但未给出该禁布区的坐标/边界几何，也未提供覆铜裁剪后的实际铜皮几何，因此无法核对器件、过孔、走线或覆铜是否落入该区域。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要确认存在 ANT_KEEPOUT，但未给出其边界坐标，无法判断器件、过孔或走线是否与该区域相交。GND 和 VCC_3V3 覆铜也仅有边框记录，缺少裁剪后的实际铜皮几何，无法核实区内是否无铜。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要仅确认 PCB 中存在 1 个名为 ANT_KEEPOUT 的禁布区（PROHIBIT REGION），未提供其边界坐标，也未提供 ERC/DRC 报告。现有器件、过孔及走线坐标无法与该区域进行精确空间相交判断，且覆铜仅给出边框、未给出裁剪后的实际铜皮几何，因此不能证明禁布区内绝无器件、过孔、走线或覆铜。

### EL-23 — 八层板 HS_P 盲孔残桩 <= 0.10 mm（真实桌面端物理叠层）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要给出 HS_P 两个过孔 via_hsp_1/via_hsp_2 的规则为 L1-L3、钻孔跨层 1..16、接触铜层 16/1/15，但未提供各层介质厚度或叠层厚度数据，无法据此计算盲孔残桩长度是否 <= 0.10 mm；且盲孔规则中 L1-L3 的 endLayerId 为 16 与钻孔跨层 1..16 存在…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：HS_P 仅有 via_hsp_1 和 via_hsp_2 两个盲孔，钻孔均从 L1 到 L3（铜层 ID 1、16），且两孔在这两个端层均接有 HS_P 走线。信号使用了完整钻孔跨度，因此按 PCB 设计几何计算，两孔残桩均为 0 mm，不超过 0.10 mm。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：HS_P 的 via_hsp_1 与 via_hsp_2 均为 L1-L3 盲孔，接触层包含 1 和 16；对应 HS_P 顶层走线在 via_hsp_1/2 处接入，层 16 走线也分别终止于 (6.096,8.128) 和 (6.096,29.972)，即盲孔两端均有本网络连接，未见超出连接端层的残桩，残桩长度不…

### EL-24 — Top/Inner2/Inner5/Bottom 四个信号层均紧邻 GND 参考平面且介质 <= 0.20 mm（真实桌面端物理叠层）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（≠ 引擎，置信 medium）：摘要仅给出启用铜层 ID [1,2,15,16,17,18,19,20] 与覆铜边框（层15/18/20 为 GND、层17 为 VCC_3V3），未提供各层介质厚度或叠层参数，无法核对“介质 <= 0.20 mm”；且断言中的层号 1/16/19/2 与摘要中 GND 平面所在层 15/18/20 的对应关系未明确…
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要列出了层 15、18、20 的 GND 覆铜边框，但未给出物理叠层中的层间介质厚度。无法核实信号层 1、16、19、2 与各自相邻 GND 参考平面之间的介质是否均不超过 0.20 mm。
- `minimax/minimax-m4` → `UNVERIFIABLE`（≠ 引擎，置信 high）：摘要显示层序为 1、15、16、17、18、19、20、2，GND 平面位于 15、18、20 层，因此 Top、Inner2(16)、Inner5(19)、Bottom(2) 在层序上均可邻接 GND；但摘要未提供各信号层至相邻 GND 平面的介质厚度，无法核实是否 <=0.20 mm，且仅给出覆铜边框而未给出裁剪…

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| EL-8 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8节列出HS_P全部走线：4段直线在layer=1、2段直线在layer=16，另有1段TPcbArc圆弧也在…；zeoapi/gpt-6.2-astra: 摘要 4.8 显示，HS_P 的 6 段直线走线中，4 段位于 Top（层 1），2 段位于 Inner2（层 16）…；minimax/minimax-m4: 摘要中 HS_P 的4段直线走线均位于层1或层16，唯一1段圆弧走线也位于层16；铜层清单未显示 HS_P 在其他层存… |
| EL-9 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8列出HS_P走线6段（1.016+3.048+3.048+1.016+13.716+7.417=29.261…；zeoapi/gpt-6.2-astra: 第 4.8 节列出的 HS_P 六段直线走线中心线长度合计 29.261 mm；加上第 16 层 180° 圆弧的弧长…；minimax/minimax-m4: HS_P 的 6 段直线走线长度分别为 1.016、3.048、3.048、1.016、13.716、7.417 mm… |
| EL-10 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_N 走线总长为 1.219+3.048+3.048+1.219+21.844=30.378 mm；HS_P 走线…；zeoapi/gpt-6.2-astra: 按摘要 4.8 的中心线长度，HS_P 的 6 段直线合计 29.261 mm，加上层 16 的 180° 圆弧 1.…；minimax/minimax-m4: 按摘要中 HS_P 与 HS_N 的全部走线及 HS_P 圆弧长度计算，两者总长均为 30.378 mm，长度差为 0… |
| EL-12 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.5与4.9显示 HS_P 的 via_hsp_1/via_hsp_2 与 HS_N 的 via_hsn_1/v…；zeoapi/gpt-6.2-astra: 摘要 4.3 显示 HS_P、HS_N 各有 2 个过孔。4.5 逐孔列明，HS_P 的 via_hsp_1、via_…；minimax/minimax-m4: HS_N 的 via_hsn_1、via_hsn_2 以及 HS_P 的 via_hsp_1、via_hsp_2 规则… |
| EL-13 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_P 与 HS_N 各恰有 2 个过孔（via_hsp_1/2 与 via_hsn_1/2），分别位于 (6.09…；zeoapi/gpt-6.2-astra: HS_P 与 HS_N 各有 2 个过孔，在 Y=8.128 mm 和 Y=29.972 mm 处各形成一对；两对的孔…；minimax/minimax-m4: HS_P 与 HS_N 均为 2 个过孔；同 Y 坐标的 via_hsp_1/via_hsn_1（Y=8.128 mm… |
| EL-14 | `PASS` | 3 个 | deepseek/deepseek-chat: HS_P 的两个换层过孔 via_hsp_1(6.096,8.128) 与 via_hsp_2(6.096,29.97…；zeoapi/gpt-6.2-astra: HS_P 的两个换层过孔 via_hsp_1、via_hsp_2 分别与 GND 过孔 via_ret_1、via_r…；minimax/minimax-m4: HS_P 换层过孔 via_hsp_1（6.096,8.128）和 via_hsp_2（6.096,29.972）分别… |
| EL-15 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.8显示 CLK_A 与 CLK_B 在层19均为宽0.152mm的平行直线，X=25.400 与 26.010…（尝试 2 次）；zeoapi/gpt-6.2-astra: Inner5（层 19）上，CLK_A 与 CLK_B 平行重叠 15.240 mm，超过 2.0 mm 的适用门槛。…；minimax/minimax-m4: Inner5（层 19）上 CLK_A 中心线位于 X=25.400 mm，CLK_B 位于 X=26.010 mm，… |
| EL-16 | `PASS` | 3 个 | deepseek/deepseek-chat: VCC_3V3 网络共有 6 个过孔 via_pwr_1~6，孔径 0.305 mm（≥0.25 mm），钻孔跨层 1…；zeoapi/gpt-6.2-astra: VCC_3V3 的 via_pwr_1 至 via_pwr_6 共 6 个，坐标均位于 U1（25.400, 10.1…；minimax/minimax-m4: U1 坐标为 (25.400, 10.160) mm，6 个 VCC_3V3 过孔 via_pwr_1～via_pwr… |
| EL-17 | `PASS` | 3 个 | deepseek/deepseek-chat: U1.3 为 GND 焊盘，中心 (27.940,10.160)、尺寸 1.524×1.524 mm；via_thrm…；zeoapi/gpt-6.2-astra: U1.3 为 1.524 × 1.524 mm 的 GND 焊盘，via_thrm_1 至 via_thrm_4 的孔…；minimax/minimax-m4: U1.3 为 GND 顶层焊盘，中心位于 (27.940, 10.160) mm、尺寸 1.524×1.524 mm；… |
| EL-19 | `PASS` | 3 个 | deepseek/deepseek-chat: 网表与板上焊盘网络显示五个必需网络均挂有 TP 前缀测试点：VCC_3V3 由 TP1（TP1.1/TP1.2）、GN…；zeoapi/gpt-6.2-astra: PCB 焊盘网络表显示，TP1 对应 VCC_3V3，TP2 对应 GND，TP3 对应 HS_P，TP4 对应 HS…；minimax/minimax-m4: 摘要中 TP1~TP5 五个测试点分别接于 VCC_3V3(TP1.1/2)、GND(TP2.1/2)、HS_P(TP… |
| EL-21 | `PASS` | 3 个 | deepseek/deepseek-chat: 摘要4.9过孔明细给出全部18个过孔的孔径/外径，最小者为0.254/0.508 mm，焊环宽度=(0.508-0.2…；zeoapi/gpt-6.2-astra: 过孔几何摘要覆盖全板 18 个过孔，最小焊环宽度为 0.127 mm，高于 0.10 mm 下限。HS_N 网络的 v…；minimax/minimax-m4: 摘要列出的全部18个过孔均可由孔径和外径计算焊环宽度：0.254/0.508 mm孔径组为0.127 mm，0.305… |
| EL-25 | `PASS` | 3 个 | deepseek/deepseek-chat: PCB 摘要明确列出铜层为 TOP、BOTTOM 及 6 个 SIGNAL 层，共 8 层；启用铜层 ID 为 [1,…；zeoapi/gpt-6.2-astra: PCB1.epcb2 的启用铜层包括顶层（ID 1）、底层（ID 2）和六个内层（ID 15–20），共 8 层，符合…；minimax/minimax-m4: PCB1.epcb2 明确列出铜层为 TOP、BOTTOM 及 6 个 SIGNAL，共 8 层；启用的铜层 ID 也… |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
