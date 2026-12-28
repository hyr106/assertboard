# v0.9.284 丝印/铺铜几何与摘要事实增强后盲审复测（4 厂商，2026-12-28）

## 背景与选样规则

v0.9.284 针对上一轮 4 厂商盲审复测（`../blind-rt-digest-4vendor-2026-12-28/`）剩余的非全票 PASS 槽位做了两类改进：

1. **评估器与几何解析修正（引擎侧）**：
   - `PcbSilkMark` 解析实际线宽 `width_mil`（`POLY`/`LINE`/`ARC` 的 `width`、`STRING` 的 `strokeWidth`），`POLY` 按首尾点显式重复判定闭合（开放折线与单段圆弧拐角不补假闭合弦），补全 `R` 旋转矩形、`CIRCLE` 圆环与 `ARC` 弧中段采样；`pcb_silkscreen_over_pad` / `pcb_silkscreen_over_via` 改按油墨边（中心线 ± width/2）判定，缺线宽判 UNVERIFIABLE。
   - `pcb_mounting_hole_clearance` 补查外层**非豁免**铺铜的实际 `POURED` 铜皮：新增解析基元（L/A/C）点到铜皮精确距离（含内孔挖空区）与铜皮包络计算，缺填充记录或解析失败判 UNVERIFIABLE。
2. **盲审摘要纯事实补齐（不输出判定词、不读取断言阈值）**：4.1 `footprint_uuid`→封装文档名/位号对照；4.4 覆铜孤岛数、精确包络与大钻孔孔心到各铺铜实际铜边距离；4.10 真实丝印 `width` 替代「未提供线宽」错误说明；新增 4.14 异网焊盘-焊盘最小铜边净距与 4.15 按网络对汇总最小铜净距；运行时摘要补 `production.sch.table` 器件属性表与系统库 `otherProperty` 字段明细。

**选样规则（客观固定，非事后挑拣）**：上一轮复测 `blind-rt-digest-4vendor-2026-12-28` 中，4 家作答厂商**未获 4/4 全票 PASS** 的全部 14 条候选（6 个案例）：

- `breath-led`：`X-BREATH-6`
- `dfm-prod-min`：`X-DFM-3`、`X-DFM-5`、`X-DFM-6`、`X-DFM-7`、`X-DFM-9`、`X-DFM-12`、`X-DFM-13`、`X-DFM-14`
- `hv-creepage-min`：`X-HV-1`
- `ldo-3v3-min`：`X-LDO-8`、`X-LDO-9`
- `mounting-holes-m3`：`X-MH-1`
- `schematic-blocks-min`：`X-SCH-5`

使用与上一轮相同的 4 家厂商（`deepseek/deepseek-chat`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`）执行 `mode=live, blind=True`。`zeoapi/gpt-6.2-astra` 因第七轮欠费（预扣超过余额）未纳入，不做注定 403 的无效调用，其历史槽位完整保留在原归档中。

## 改善前后对比（同 4 家厂商、同 14 条候选，前后均 56/56 槽位 `ok=true`）

| 指标 | 复测前（上一轮记录中的同 4 家同 14 条） | 复测后（本目录新摘要） |
|---|---|---|
| 成功作答槽位 | 56 / 56 | 56 / 56 |
| 模型判 PASS 次数 | 36 | **38** |
| 模型判 UNVERIFIABLE 次数 | 16 | **11**（下降 31.25%） |
| 模型判 FAIL 次数 | 4 | **7** |
| 4/4 全票 PASS 的候选数 | 0 | **3** |

4 厂商预检（4/4 通过）见 `preflight.json`；逐候选前后判定矩阵见 `recheck-comparison.json`。

**转 4/4 全票 PASS 的 3 条（精准对应本轮补齐的事实）**：
- `X-BREATH-6`（2 PASS + 2 UNV → **4 PASS**）：补入 `production.sch.table` 与系统库 `otherProperty` 的 `Supplier Footprint`/`Manufacturer Part` 字段。
- `X-LDO-8`（3 PASS + 1 UNV → **4 PASS**）：补入 4.1 `footprint_uuid` 到封装文档名的对照。
- `X-DFM-9`（2 PASS + 2 UNV → **4 PASS**）：补入 4.15 按网络对汇总的最小铜净距（走线-焊盘、走线-走线、焊盘-焊盘合并取最小）。

### 未转全票 PASS 项的独立核查与诚实归因（不改写模型结论）

本轮 `UNVERIFIABLE` 净降 5 次，但 `FAIL` 从 4 升至 7。逐条核查原始工程数据与评估器代码后确认：**没有任何一条模型新 FAIL 构成引擎真漏检**，FAIL 增加全部来自模型对几何/量词语义的误读（模型 `verdict` 与 `reason` 原样保留）：

1. **`X-DFM-12`（2P+2F → 1P+3F）**：描述为「C1 **任一**焊盘到 U1 pin8 中心距 ≤ 10.0 mm」。模型把「任一」按全称量词（所有焊盘）理解：C1.1 到 U1.8 约 10.08 mm（略超 10.0），C1.2 约 9.72 mm；引擎口径取最近焊盘中心距判 PASS。属中文「任一」在存在量词与全称量词之间的语义歧义，不为讨好票数修改断言或参数。
2. **`X-DFM-13`（2P+2F → 3P+1F）**：描述写「TOP 面限高区内 C1/... 高度限制」，而 C1 在 PCB 实际位于 BOTTOM 面；模型同时指出通孔器件 J1 的 J1.1 焊盘位于区域内。属案例文案 TOP 面限定与实际封装层别的字面歧义。
3. **`X-DFM-14`（3P+1U → 2P+1U+1F）**：deepseek 把本轮新给出的 `GND_BOTTOM` 铺铜**外接包络**（X 0.358..29.639 mm、Y 0.358..19.632 mm）直接当成「实心覆盖铜皮」，推断包络与铣槽重叠即净距 0 mm 判 FAIL。独立几何核查：包络是外接矩形，内部含避让与挖空区（同条理由下 minimax 就明确指出「仅给包络、无完整顶点，不能确定」判 UNV）；引擎按实际铜边计算铣槽周边最小铜距为 **3.0537 mm ≥ 1.0 mm**，PASS 正确。下一轮可在 4.4 包络行显式注明「外接矩形包络，内部可能含挖空，非处处有铜」消除该误读（本轮为保持已归档摘要哈希稳定未再改动）。
4. **`X-DFM-7`（3P+1U → 2P+1U+1F）**：gemini 判 FAIL 称 SCL 在 `(13.217, 7.640)` mm 处两走线「夹角约 45° < 85°」。核查实际走线：一段来自 `(17.145, 11.568)`（45° 东北方向），一段去往 `(13.217, 7.126)`（正南方向）。模型算的是**行进方向转向角（45° 偏转）**；评估器与酸陷阱定义计算的是**两条出射线的内夹角 135°**（180° − 45°），即标准 45° 走线拐角（内夹角 135°），并非酸陷阱。全板 34 处同网走线交汇最尖内夹角确为 90.00°，引擎 PASS 无误。
5. **`X-MH-1`（3P+1U → 3P+1F）**：描述为「半径 2.5 mm 净空区内无**非 GND** 铜皮/其他器件」，`exempt_nets=['GND']`。4.4 新表给出 H1/H2 孔心到 GND 铺铜铜边距离 `0.0000 mm`（孔心位于 GND 铜皮内，GND 属豁免网络，引擎 PASS 正确）。deepseek 理由中明确承认「该铺铜为 GND 网络」，却又忽略「非 GND」与豁免参数按「不得有任何铜皮」判 FAIL，属模型自身推理前后矛盾。上一轮指出的「未给铺铜实际铜皮」证据缺口已消除（gemini 本轮转 PASS）。
6. **仍属真实数据/建模边界的 UNV**：
   - `X-DFM-5`（Courtyard 外框轮廓未建模，2 家 UNV 理由成立）；
   - `X-LDO-9`（D1 的 `NCD0805R1` 引脚极性需器件数据手册/引脚定义佐证）；
   - `X-SCH-5`（3.135–3.465 V 设计电压区间与引脚 3.0–3.6 V 允许区间的器件手册依据未在工程文件中提供）；
   - `X-HV-1`（minimax 本轮转 UNV，因铺铜与低压网络的铜边间距矩阵未提供，只提供了焊盘/走线及网络对焊盘/走线最小值；gemini 由 UNV 转 PASS，总数仍 3P+1U）；
   - `X-DFM-3`（2P+2U：摘要 4.10 对超 8 顶点的长折线只列部分顶点并标注「另有 N 点」，模型据此保守判 UNV；引擎使用完整顶点与半宽计算）；
   - `X-DFM-6`（C1.2 为 GND 铺铜直连、无独立走线段，模型认为「连接走线宽度比」缺少铺铜等效宽度口径）。

## 运行透明度说明

- **1 次输出截断恢复**：首轮批跑 `max_tokens=2048`，`minimax/minimax-m4` 对 `X-DFM-7` 的推理 token 占满预算（`finish_reason='length'`，`ok=false`）。随后通过 `run_crosscheck(..., resume_from=...)` 保持代码、断言与摘要完全不变，仅以 `max_tokens=8192` 补跑该 1 个 `ok=false` 槽位（复用其余 31 个 `ok=true` 槽位，新增真实调用 1 次），补跑结果为 PASS。`dfm-prod-min.record.json` 的 `retry_policy` 中记录了该说明；`real_model_calls` 为累计真实请求次数（含首轮重试与补跑）。
- **脚本本地序列化重跑**：首轮脚本在 `breath-led` 返回后因误取 `study["calls"]`（正确结构为 `study["items"]` 经 `study_to_record` 转换）抛 `KeyError` 退出，随后修正脚本并将已生成的 `preflight.json` 复用、重新完整执行了 `breath-led` 盲审。归档的 6 份 record 各自对应一次完整、独立的 `run_crosscheck` 结果，`input_snapshot`（全部 `src/**/*.py`、`pyproject.toml`、6 个案例的 `assertions.json` 与 `intent.md` 的 sha256）在正式批次前后完全一致。
- 未调用欠费厂商；未修改任何模型的 `verdict`/`reason`；未改动 `cases/*/assertions.json` 或历史归档的 `digest_sha256`。

## 可复算校验

本目录 6 份 `<case>.record.json` 直接对应仓库内 `cases/<case>/assertions.json`（`assertions_sha256` 为该文件全 sha256，`digest_sha256` 为当前 `build_blind_digest` 的 sha256 前 16 位）。clone 仓库后可直接重算：

```bash
PYTHONPATH=src python - <<'PY'
import glob, hashlib, json
from assertboard.crosscheck import build_blind_digest

for path in sorted(glob.glob("docs/crosscheck-runs/blind-geom-facts-4vendor-2026-12-28/*.record.json")):
    with open(path, encoding="utf-8") as fh:
        r = json.load(fh)
    case = r["case"]
    with open(f"cases/{case}/assertions.json", encoding="utf-8") as fh:
        meta = json.load(fh)
    digest = build_blind_digest(f"cases/{case}", meta.get("project"))
    fp = hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16]
    with open(f"cases/{case}/assertions.json", "rb") as fh:
        a_sha = hashlib.sha256(fh.read()).hexdigest()
    assert r["mode"] == "live" and r["blind"] is True
    assert fp == r["digest_sha256"], (case, "digest mismatch")
    assert a_sha == r["assertions_sha256"], (case, "assertions sha256 mismatch")
    assert all(c["ok"] for c in r["calls"])
    print(f"{case}: OK ({fp}, {len(r['calls'])} calls)")
PY
```
