# 多模型交叉验证报告：dfm-prod-min

生成时间：2026-12-17T15:57:06
复核员：deepseek/deepseek-chat、zeoapi/gpt-6.2-astra、minimax/minimax-m4、moonshot/kimi-k3、gemini/gemini-4-neon
复核范围：ids
盲审模式：是（复核员看不到引擎判定与违反清单，仅依据原始工程数据摘要独立判断；摘要指纹 993997264787542f）
提示词版本：crosscheck-blind-prompt/2（指纹 d1803f6e809d）
重试策略：失败或响应不合法的单个复核员最多重试 2 次（间隔 3 秒）；`real_model_calls` 统计真实调用尝试次数
矛盾复核策略：理由与结论疑似矛盾时对该复核员自动澄清复核 1 次（保留首次回答于 conflict_initial，仍矛盾则继续升级人工）

## 汇总

| 项 | 数量 |
|---|---|
| 真实模型调用次数 | 91 |
| 复核条数 | 15 |
| 一致 consensus | 6 |
| 分歧 disputed | 1 |
| 疑似自相矛盾 suspect | 0 |
| 含疑似自相矛盾复核的条目 | 0 |
| 不完整 incomplete | 8 |
| 全部失败 failed | 0 |
| 跳过 skipped | 0 |
| **升级为人工复核** | **9** |

## 升级为人工复核（分歧或不完整）

### C3-1 — GND 铺铜是否确实把 7 个 GND 焊盘连通，需人工确认

- 引擎判定：`UNVERIFIABLE`（**不因模型结论改变**）
- 复核状态：`disputed`
- 分歧复核员：minimax/minimax-m4
- `deepseek/deepseek-chat` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要仅给出 GND 覆铜边框（层 2，GND_BOTTOM）与 5 个 GND 过孔，并明确标注未提供覆铜裁剪后的实际铜皮几何，无法确认 7 个 GND 焊盘（C1.2、J1.4、U1.1/2/3/4/7）是否被实际铜皮连通，需人工在 EDA 或 Gerber 中核对。
- `zeoapi/gpt-6.2-astra` → `UNVERIFIABLE`（= 引擎，置信 high）：U1.1、U1.2、U1.3、U1.4、U1.7 各有一个 GND 过孔通到底层，C1.2 是底层 GND 焊盘，J1.4 是 GND 通孔焊盘。摘要仅提供第 2 层 GND_BOTTOM 的覆铜边框，未提供裁剪后的铜皮几何，无法确认这 7 个焊盘是否由同一片连续铜皮连通。
- `minimax/minimax-m4` → `PASS`（≠ 引擎，置信 high）：摘要列出 GND 的 7 个成员 C1.2、J1.4、U1.1/U1.2/U1.3/U1.4/U1.7，但仅提供 GND_BOTTOM 铺铜边框，并明确未提供裁剪后的实际铜皮几何；虽然 GND 有 5 个过孔且无走线，仍无法据此确认 7 个焊盘实际连通，因此确实需要在 EDA 或 Gerber 底铜层中人工复核。
- `moonshot/kimi-k3` → `UNVERIFIABLE`（= 引擎，置信 high）：摘要 4.4 明确只提供 GND 铺铜边框（GND_BOTTOM，层 2），并声明「覆铜裁剪后的实际铜皮几何」未提供；4.3 显示 GND 网络走线 0 段、仅 5 个 GND 过孔（位于 U1.1/U1.2/U1.3/U1.4/U1.7 附近），而 GND 焊盘共 7 个（另有 C1.2、J1.4），无法据此确认铺…
- `gemini/gemini-4-neon` → `UNVERIFIABLE`（= 引擎，置信 high）：断言要求确认GND铺铜是否连通7个焊盘，但摘要第6节明确指出“未提供覆铜裁剪后的实际铜皮几何（只给了边框）”，且第4.4节仅列出GND铺铜边框名称。由于缺少实际铜皮数据，无法验证铺铜是否真正覆盖并连通了C1.2、J1.4及U1的5个GND引脚对应的过孔/焊盘区域。

### DFM-07 — I2C 的 SDA/SCL 走线长度差不得超过 5.0 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按摘要 4.8 的走线中心线长度求和，SDA 的 6 段共 16.563 mm，SCL 的 9 段共 20.721 mm。两者相差 4.158 mm，未超过 5.0 mm 上限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：根据走线几何汇总，SDA 的 6 段总长度为 16.563 mm，SCL 的 9 段总长度为 20.721 mm，长度差为 4.158 mm，不超过 5.0 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 medium）：依据 4.8 走线几何逐段累加：SDA 共 6 段（4.727+0.667+1.324+1.192+2.623+6.030）≈16.563 mm；SCL 共 9 段（1.536+1.276+5.556+0.381+1.192+1.536+0.514+2.903+5.827）≈20.721 mm；长度差约 4.158 …
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要4.8节提供的走线几何数据，SDA网络总长度为16.563mm（各段长度之和），SCL网络总长度为20.721mm（含过孔处连接）。两者长度差为 |16.563 - 20.721| = 4.158 mm，小于断言要求的最大偏差 5.0 mm。

### DFM-08 — J1 的 1.05 mm 通孔孔径须落在 1.0–1.1 mm 窗口（仅作显式指定位号通孔孔径窗口的历史回归；真实独立 M3 安装孔语义由 cases/mounting-holes-m3 覆盖）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：摘要 4.7 显示，J1.1 至 J1.4 的四个通孔焊盘钻孔直径均为 1.050 mm，均落在 1.0–1.1 mm 窗口内，满足至少 1 个的数量要求。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：PCB 焊盘几何显示 J1.1、J1.2、J1.3、J1.4 的钻孔孔径均为 1.050 mm，均落在 1.0–1.1 mm 窗口内，数量满足至少 1 个。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要 4.7 焊盘几何显示 J1.1、J1.2、J1.3、J1.4 四个通孔的钻孔均为 1.050 mm（ROUND，铜层 12 多层通孔），完整落在 1.0–1.1 mm 窗口内，满足指定 J1 通孔孔径要求。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据 PCB 焊盘几何数据（4.7节），J1 的四个引脚（J1.1, J1.2, J1.3, J1.4）均为通孔焊盘，其钻孔直径（孔径）明确记录为 1.050 mm。该数值落在断言要求的 1.0–1.1 mm 窗口内，且满足最小数量要求。

### DFM-10 — Gerber ZIP 内 Gerber/钻孔条目必须非空（>=32 字节）且至少含 .gtl/.gbl/.gts/.gbs/.drl

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：dfm-prod-min-gerber.zip 包含全部五种必需扩展名：.GTL、.GBL、.GTS、.GBS 和 .DRL。所有 Gerber 和钻孔条目中，最小的是 Drill_PTH_Through_Via.DRL（345 字节），因此每个条目均达到 32 字节下限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：Gerber ZIP 内含 15 个条目，包含 .GTL、.GBL、.GTS、.GBS 和 .DRL 必需扩展名；这些条目大小分别至少为 2283、7729、1353、1080、447 字节，均达到至少 32 字节的非空要求。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：Gerber ZIP 内共 15 个条目，其中 Gerber_TopLayer.GTL（2283 字节）、Gerber_BottomLayer.GBL（7729 字节）、Gerber_TopSolderMaskLayer.GTS（1353 字节）、Gerber_BottomSolderMaskLayer.GBS（10…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：Gerber ZIP 内包含 .gtl (2283字节), .gbl (7729字节), .gts (1353字节), .gbs (1080字节) 以及 .drl (447/345字节)，所有必需扩展名均存在且文件大小远大于 32 字节。

### DFM-12 — 过孔铜环边缘到异网焊盘边缘的间距不得小于 0.10 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按接触铜层核对全部 6 个过孔与异网焊盘的外接矩形，最小净距出现在 GND 过孔 6fe879562aebfc36 与顶层 U1.6（SCL）、U1.8（VCC）之间。两对的横向中心距均为 1.270 mm，扣除焊盘半宽 0.294 mm 和过孔铜环外半径 0.305 mm，净距均为 0.671 mm，大于 0.10…
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：摘要中 6 个过孔外径均为 0.610 mm、半径 0.305 mm；逐一对照 18 个异网焊盘矩形边缘，最小净距为 GND 过孔（15.875,12.761）至 U1.6（SCL）焊盘的约 0.671 mm，大于要求的 0.10 mm。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要中 6 个过孔外径 0.610 mm、焊环 0.305 mm：5 个 GND 过孔落在 U1.1/U1.2/U1.3/U1.4/U1.7 同网 GND 焊盘上，不构成异网间距问题；唯一 SCL 过孔 (10.854,6.039) 距最近的异网焊盘（如 U1 引脚、R1.1、J1 焊盘）均超过 3 mm。按 4.7…
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要4.9，所有6个过孔的外径均为0.610 mm（半径0.305 mm）。通过计算各过孔中心到异网焊盘中心的距离并减去焊盘半宽/半高及过孔半径，最小间距出现在SCL过孔(10.854, 6.039)与R2.1 SCL焊盘(13.217, 4.572)之间（同网络不计入违规），以及GND过孔与VCC/SDA/SC…

### DFM-13 — 任意两个钻孔的孔壁间距不得小于 0.90 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：按孔心距减去两孔半径之和，核对 J1 的 4 个通孔与 6 个过孔组成的全部 45 对钻孔。全板最小孔壁间距出现在相邻 GND 过孔之间：孔心距为 1.270 mm，孔径均为 0.305 mm，故净距为 0.965 mm，大于 0.90 mm。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：J1.1～J1.4 的 1.05 mm 通孔中心距为 2.50 mm，孔壁间距为 2.50−1.05=1.45 mm；最密集的 GND 过孔（如 14.605,7.559 与 15.875,7.559）中心距为 1.270 mm，孔径均为 0.305 mm，孔壁间距为 1.270−0.305=0.965 mm。所有已…
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要给出全部 10 个钻孔（J1 四个 1.05 mm 通孔焊盘 + 6 个 0.305 mm 过孔）的坐标与孔径：相邻 GND 过孔中心距 1.27 mm，孔壁间距 1.27−0.305=0.965 mm，为全板最小值，仍 ≥0.90 mm；J1 引脚中心距 2.5 mm，孔壁间距 1.45 mm，其余孔对间距更大。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要4.7和4.9，板上钻孔包括J1的4个通孔（孔径1.05mm）和6个过孔（孔径0.305mm）。计算任意两个钻孔中心距与半径之和的差值：J1相邻孔间距2.5mm，孔壁净距为2.5 - (1.05/2 + 1.05/2) = 1.45mm > 0.90mm；过孔之间及过孔与其他孔的最小中心距均大于1.27mm（…

### DFM-15 — PCB 铜图元网络名必须存在于网表中，不得残留孤儿走线

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：PCB 的 36 段走线全部归属 SCL（9 段）、SDA（6 段）或 VCC（21 段）；过孔归属 GND 或 SCL，铺铜归属 GND，无铜层圆弧。上述网络名均列于网表第 1.2 节，不存在网络名缺失或引用网表外网络的走线。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：铜图元网络清单中的走线网络 SCL、SDA、VCC，过孔网络 GND、SCL 及铺铜网络 GND，均存在于网表网络 GND、SCL、SDA、VCC 中，未发现网表外的孤儿走线或其他铜图元网络。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：铜图元网络清单中走线为 SCL/SDA/VCC，过孔为 GND/SCL，铺铜为 GND，全部包含于网表的 GND、SCL、SDA、VCC 四个网络，未发现网表之外的孤儿网络。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要 4.11，PCB 铜图元（走线、过孔、铺铜）涉及的网络为 SCL, SDA, VCC, GND。对照摘要 1.2 网表定义，这四个网络均存在于网表中。未发现任何不属于网表的孤儿网络名。

### DFM-16 — 走线边缘到异网焊盘边缘的间距不得小于 0.01 mm

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：摘要第 4.12 节统计了全板 407 对同层异网走线与焊盘的边缘净距；最小值出现在顶层 VCC 走线与 U1.6（SCL）焊盘之间，为 0.0361 mm，高于 0.01 mm 下限。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：摘要对407对同层异网走线/圆弧与焊盘组合进行了实测，全板最小净距为0.0361 mm，高于断言要求的0.01 mm；该最小值出现在顶层VCC走线至U1.6（SCL）焊盘。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要 4.12 节实测同层异网走线–焊盘最小净距为 0.0361 mm（VCC 走线 record=09a1eae98c8018e9 L1 → U1.6(SCL) 焊盘），全板 407 对中最小值 0.0361 mm 仍大于 0.01 mm 阈值，故断言成立。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要 4.12 节「同层异网走线/圆弧-焊盘最小净距实测」，全板计算出的最小净距为 0.0361 mm（VCC 走线到 U1.6 SCL 焊盘），该值大于断言要求的最小间距 0.01 mm。

### DFM-18 — 板框必须为闭合简单多边形（至少 4 顶点、面积 >=100 mm²、无自交）

- 引擎判定：`PASS`（**不因模型结论改变**）
- 复核状态：`incomplete`
- 失败复核员：deepseek/deepseek-chat
- `deepseek/deepseek-chat` → **失败**（共尝试 3 次）：模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足 【余额/额度提醒】检测到 deepseek/deepseek-chat 可能余额不足或配额耗尽，请检查充值或更换 DEEPSEEK_API_KEY。 响应: {"error":{"message":"Insufficie…
- `zeoapi/gpt-6.2-astra` → `PASS`（= 引擎，置信 high）：摘要 4.6 的板框顶点按顺序构成矩形，首尾均为 (0.000, 0.000)，故板框闭合、无自交，且有 4 个不同顶点。矩形面积为 29.997 mm × 19.990 mm ≈ 599.64 mm²，大于 100 mm²。
- `minimax/minimax-m4` → `PASS`（= 引擎，置信 high）：板框由5个按序顶点（首尾重复）构成4个有效顶点：(0,0)、(0,19.990)、(29.997,19.990)、(29.997,0)，形成闭合矩形且无自交。其面积为29.997×19.990≈599.82 mm²，满足至少4顶点及面积≥100 mm²的要求。
- `moonshot/kimi-k3` → `PASS`（= 引擎，置信 high）：摘要 4.6 显示板框为 5 个顶点（首尾闭合点 (0,0) 重复，实际 4 个独立顶点），闭合矩形 X 0–29.997 mm、Y 0–19.990 mm，面积约 599.6 mm²，满足顶点数 >=4、面积 >=100 mm² 且无自交的简单多边形要求。
- `gemini/gemini-4-neon` → `PASS`（= 引擎，置信 high）：根据摘要 4.6，板框顶点数为 5（满足 >=4），坐标序列为 (0,0)->(0,19.99)->(29.997,19.99)->(29.997,0)->(0,0)，构成闭合矩形且无自交；其面积约为 29.997 * 19.990 ≈ 599.6 mm²，远大于 100 mm² 的要求。

## 一致项

| ID | 引擎判定 | 复核员 | 理由摘要 |
|---|---|---|---|
| C1-1 | `PASS` | 5 个 | deepseek/deepseek-chat: 网表 1.2 与 PCB 焊盘网络 4.2 一致：U1.8=VCC、U1.4/1/2/3/7=GND、U1.5=SDA…；zeoapi/gpt-6.2-astra: 网表（1.2）与板上焊盘网络（4.2）均显示：U1 的 1、2、3、4、7 脚归属 GND，5、6、8 脚依次归属 S…；minimax/minimax-m4: 网表及 PCB 板上18个焊盘网络与断言逐项一致：U1 的 pin8=VCC、pin4/7/1/2/3=GND、pin…；moonshot/kimi-k3: 网表与 PCB 焊盘网络表逐项吻合：GND 包含 U1.1/2/3/4/7、J1.4、C1.2；SDA 为 U1.5、…；gemini/gemini-4-neon: 根据工程数据摘要中的网表（1.2节）和板上焊盘网络（4.2节），U1、J1、R1、R2、C1 共 18 个引脚的网络归… |
| C2-4 | `PASS` | 5 个 | deepseek/deepseek-chat: 板框范围为 X 0.000..29.997 mm、Y 0.000..19.990 mm；4.7 节列出的 18 个焊盘…；zeoapi/gpt-6.2-astra: 矩形板框的范围为 X=0.000–29.997 mm、Y=0.000–19.990 mm。全部 18 个焊盘中心的 X…；minimax/minimax-m4: 板框矩形范围为 X=0.000..29.997 mm、Y=0.000..19.990 mm；摘要列出的全部18个焊盘中…；moonshot/kimi-k3: 板框范围为 X 0.000..29.997 mm、Y 0.000..19.990 mm；摘要 4.7 列出的全部 18…；gemini/gemini-4-neon: 板框范围为 X: 0.000-29.997 mm, Y: 0.000-19.990 mm。检查所有焊盘中心坐标（如 C… |
| C2-5 | `PASS` | 5 个 | deepseek/deepseek-chat: CPL 中 C1 为 Mid X=24.13mm、Mid Y=10.16mm、层 B、旋转 90°，PCB 4.1 中…；zeoapi/gpt-6.2-astra: 逐位号对照第 3 节 CPL 与第 4.1 节 PCB 记录，5 个器件的坐标偏差均为 0 mm，小于 0.05 mm…；minimax/minimax-m4: 坐标文件与 PCB 实际器件数据完全一致：C1 在 CPL 与 PCB 中均为坐标 (24.13,10.16) mm、…；moonshot/kimi-k3: 坐标文件与 PCB 实际器件表逐项一致：C1 位于 (24.13, 10.16)，在底层且旋转 90°，其焊盘 C1.…；gemini/gemini-4-neon: 对比坐标文件（第3节）与PCB板上器件数据（第4.1节），所有5个器件（C1, J1, R1, R2, U1）的X/Y… |
| C2-8 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要中 PCB 解析统计显示总行 703、坏头 0、坏体 0，解析失败记录为 0，满足 max_bad_records…；zeoapi/gpt-6.2-astra: PCB1.epcb2 的 703 行解析统计中，坏头和坏体均为 0，解析失败记录数满足 max_bad_records…；minimax/minimax-m4: PCB 解析统计显示坏头 0、坏体 0，即解析失败记录数为 0，满足 max_bad_records=0。空体中的 2…；moonshot/kimi-k3: 摘要中 PCB 解析统计明确给出总行 703、坏头 0、坏体 0，坏头/坏体才是解析失败记录，因此失败记录为 0，满足…；gemini/gemini-4-neon: 原始工程数据摘要第4节明确记录 PCB 解析统计中“坏头 0，坏体 0”，且指出空体（LINE: 29, VIA: 6… |
| DFM-01 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要给出全部 6 个过孔坐标（外径 0.610 mm，铜环半径 0.305 mm）与 52 条丝印图元中心线坐标，逐条…；zeoapi/gpt-6.2-astra: 按摘要规定的丝印中心线口径，52 条丝印图元与 6 个过孔的同面铜环之间，最小净距出现在 J1 顶层丝印 e18 与 …；minimax/minimax-m4: 摘要给出6个过孔的外径均为0.610 mm，并提供了全部52条同面丝印中心线几何；检查L3/L4丝印与各过孔铜环边缘，…；moonshot/kimi-k3: 已核对6个过孔与同面丝印：最近的是SCL过孔(10.854,6.039)，其外径0.610mm（铜环半径0.305mm…；gemini/gemini-4-neon: 根据摘要4.9，板上共有6个过孔（5个GND，1个SCL），其坐标分别为(15.875, 12.761), (18.4… |
| DFM-04 | `PASS` | 5 个 | deepseek/deepseek-chat: 摘要4.7节显示 J1 四个通孔焊盘（J1.1–J1.4）外接尺寸均为 1.700×1.700 mm、钻孔 1.050…；zeoapi/gpt-6.2-astra: 摘要 4.7 显示，J1.1 至 J1.4 的通孔焊盘均为 1.700 × 1.700 mm，圆孔直径均为 1.050…；minimax/minimax-m4: 摘要中 J1.1～J1.4 均为通孔焊盘，焊盘外接尺寸为 1.700×1.700 mm、钻孔直径为 1.050 mm；…；moonshot/kimi-k3: 摘要中 J1 的四个通孔焊盘（J1.1–J1.4）外接尺寸均为 1.700×1.700 mm，钻孔均为 1.050 m…；gemini/gemini-4-neon: 根据摘要 4.7 节，J1 的四个通孔焊盘（J1.1-J1.4）均为圆形（ROUND），焊盘尺寸为 1.700 mm … |

## 这份报告能说明什么、不能说明什么

- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。
- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。
- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。
- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。
- 理由与结论疑似矛盾的复核会被标记并升级人工复核；该检测是启发式关键词匹配，命中不等于模型答错，未命中也不保证自洽。
