# v0.9.285 真实铺铜通道/立碑假 PASS 修复与摘要事实补齐后盲审复测（4 厂商，2026-12-28）

## 背景与选样规则

v0.9.285 针对上一轮 4 厂商盲审复测（`../blind-geom-facts-4vendor-2026-12-28/`）剩余的非全票 PASS 理由做源码与原始 `.epcb2`/`.esch2` 交叉核查，修复了 4 处引擎/工具缺陷并补齐了盲审摘要中的纯几何与符号事实：

1. **评估器真实铜通道与静默跳过修复（引擎侧）**：
   - `pcb_creepage_hv_clearance` 原先只核对离散走线/圆弧/焊盘/过孔，漏掉 `POURED` 铺铜实际铜皮。本轮新增解析线段/旋转矩形/铺铜孤岛到铺铜铜皮的精确距离（L/A/C 解析边界基元，线段与圆弧显式二次求交，非弦离散近似；含内孔挖空区），按共享铜层补查「高压铺铜×低压离散」「低压铺铜×高压离散」「高压铺铜×低压铺铜」；缺填充或轮廓异常记 `uncertain_geom` 判 `UNVERIFIABLE`，不静默略过。`hv-creepage-min` 的 `HV_DC` 仅在顶层 L1，`GND_BOTTOM` 铺铜在底层 L2（不同层），`X-HV-1` 引擎维持 PASS。
   - `pcb_tombstone_pad_symmetry` 原代码对某焊盘连接走线宽 `<= 0`（如 `C1.2` 仅靠铺铜连接、直连走线 0 段）直接 `continue` 静默跳过，再拿其余阻容凑出 PASS。本轮把这类候选如实记入未核对清单：无其他违规时判 `UNVERIFIABLE`（已检出超比例违规仍优先 FAIL，不遮蔽缺陷）。`dfm-prod-min` 的 `X-DFM-6` 由假 PASS 改为诚实 `UNVERIFIABLE`，`dfm-prod-min` 基线由 `70 = 67 PASS / 0 FAIL / 3 UNVERIFIABLE` 变为 `70 = 66 PASS / 0 FAIL / 4 UNVERIFIABLE`（`CONDITIONAL`，`conditional_ids = ['C2-3', 'C3-0', 'C3-1', 'X-DFM-6']`）。37/37 缺陷注入检出与统一缺陷基准（105/105 注入、126/126 预期断言、对照误报 0）均保持全过。
   - `pcb_slot_and_board_cutout_clearance` 焊盘由外接圆 `max(w,h)/2` 近似改为精确旋转矩形距离 `rect_rect_distance`（消除细长/斜放焊盘假违规），并补查 `board.arcs` 铜圆弧段。核查 `cases/dfm-prod-min/intent.md` §9 原文：该槽为预留铣槽验收矩形（`.epcb2` 无槽孔实体），明确限定对象为「所有**焊盘、过孔与走线**铜边」，故**刻意不把铺铜强塞进该断言**，避免违背设计意图。`X-DFM-14` 引擎仍 PASS（最小净距 3.0537 mm ≥ 1.0 mm）。
2. **意图摘录与盲审摘要事实补齐（只读原始几何/符号字段，不读断言参数或阈值）**：
   - `extract_intent_excerpt` 原先只匹配 `「...」`，241 条含 `intent.md` 的 `source` 中有 77 条摘录为空（如 `intent.md §7`、`第 1 节`），且从不读 `selection.md`。本轮支持 `§x.y`、`第 N 节`、显式点名 `.md` 文件名分段引用（白名单纯文件名、拒绝路径穿越与含 `assertion` 文件名、非 UTF-8 安全跳过），自动带下级子章节并剔除含判定词的行；每个文件独立预算。
   - `SchComponent.pin_names` 从 `.esch2` 符号库 PIN 下挂的 `Pin Number`/`Pin Name` 属性解析（处理墓碑与撤销属性），摘要新增 **1.4 符号引脚号与 Pin Name 对照**（仅陈述符号原始标识与所属网络，不附带极性判定结论）。
   - 盲审摘要新增 **4.16** 同面器件焊盘外包络 AABB 与两两包络净距、**4.17** 同网同层直线走线端点交汇出射内夹角（明确直行 180°、45° 行进转向对应内夹角 135°）、**4.18** 丝印油墨边（含线宽半宽）到同面贴片焊盘铜边最小净距（默认不含通孔焊盘）、**4.19** 铺铜 POURED 实际铜皮与同层异网离散铜图元最小净距及各网络离散铜图元所在铜层分布；4.4 包络处显式注明「包络是外接矩形，内部含避让/挖空，不能按包络覆盖推断实心铜」。17 个可构建盲审摘要全部 `<120,000` 字符（最大 `led-matrix-min` 94,970），无 `PASS`/`FAIL`/`UNVERIFIABLE`/`assertions` 字样、无断言 ID 子串、无本机绝对路径。

**选样规则（客观固定，非事后挑拣）**：上一轮复测 `blind-geom-facts-4vendor-2026-12-28` 中，4 家作答厂商**未获 4/4 全票 PASS** 的全部 **11 条候选**（5 个案例）：

- `dfm-prod-min`：`X-DFM-3`、`X-DFM-5`、`X-DFM-6`、`X-DFM-7`、`X-DFM-12`、`X-DFM-13`、`X-DFM-14`（7 条）
- `hv-creepage-min`：`X-HV-1`（1 条）
- `ldo-3v3-min`：`X-LDO-9`（1 条）
- `mounting-holes-m3`：`X-MH-1`（1 条）
- `schematic-blocks-min`：`X-SCH-5`（1 条）

使用与上一轮相同的 4 家厂商（`deepseek/deepseek-chat`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon`）执行 `mode=live, blind=True`（`max_tokens=8192`、`timeout=180s`）。`zeoapi/gpt-6.2-astra` 因欠费继续排除，不做注定 403 的无效调用，其历史槽位完整保留在原归档中。

## 改善前后对比（同 4 家厂商、同 11 条候选，前后均 44/44 槽位 `ok=true`）

| 指标 | 复测前（上一轮记录中的同 4 家同 11 条） | 复测后（本目录新摘要） |
|---|---|---|
| 成功作答槽位 | 44 / 44 | 44 / 44 |
| 模型判 PASS 次数 | 26 | **32** |
| 模型判 UNVERIFIABLE 次数 | 11 | **5**（下降 54.55%） |
| 模型判 FAIL 次数 | 7 | **7** |
| 4/4 全票 PASS 的候选数 | 0 | **5** |

4 厂商预检（4/4 通过）见 `preflight.json`；逐候选前后判定矩阵、逐模型理由与 `reason_conflict` 标记见 `recheck-comparison.json`。模型 `verdict` 与 `reason` 原样保留，未做任何改写。

### 逐候选前后判定矩阵

| 候选 | 引擎本轮判定 | 复测前（DS / MM / MS / GM） | 复测后（DS / MM / MS / GM） | 变化说明 |
|---|---|---|---|---|
| `X-DFM-3`（丝印压盘） | PASS | PASS / UNV / PASS / UNV | **PASS / PASS / PASS / PASS** | 4.18 给出 52 条丝印全量油墨边净距（最小 0.1035 mm） |
| `X-DFM-5`（外包络间距） | PASS | UNV / PASS / PASS / UNV | **PASS / PASS / PASS / PASS** | 4.16 给出 6 对同面 AABB 包络净距（最小 1.6561 mm） |
| `X-DFM-6`（立碑热对称） | **UNVERIFIABLE**（修复假 PASS） | PASS / UNV / UNV / PASS | **PASS / UNV / PASS / PASS** | 引擎转 UNV；3 家模型只核 R1/R2 判 PASS，minimax 指出 C1.2 无直连走线判 UNV（与引擎一致） |
| `X-DFM-7`（酸陷阱夹角） | PASS | UNV / PASS / PASS / FAIL | **PASS / PASS / PASS / PASS** | 4.17 给出 34 处交汇出射内夹角（最小 90.00°），纠正 45° 偏转角误读 |
| `X-DFM-12`（「任一」量词） | PASS | FAIL / FAIL / FAIL / PASS | FAIL / FAIL / FAIL / PASS | 「任一」存在量词 vs 全称量词语义歧义保留（deepseek 理由与判定自相矛盾，`reason_conflict=true`） |
| `X-DFM-13`（TOP 限高区） | PASS | PASS / FAIL / PASS / PASS | PASS / FAIL / UNV / FAIL | 文案 TOP 面限定与 C1 实际 BOTTOM 面、J1 中心/包络口径边界（minimax/gemini FAIL，moonshot 因高度数值只在 intent 中判 UNV） |
| `X-DFM-14`（开槽净距） | PASS | FAIL / UNV / PASS / PASS | **PASS / UNV / UNV / PASS**（FAIL 归零） | 4.4「包络非实心铜」说明消除 deepseek 假 FAIL；2 家 UNV 因考虑槽区铺铜且摘要未给槽-铺铜净距（见下） |
| `X-HV-1`（高压安规） | PASS | PASS / UNV / PASS / PASS | **PASS / PASS / PASS / PASS** | 4.19 明确 HV_DC 离散铜仅在 L1、GND 铺铜在 L2，无同层配对 |
| `X-LDO-9`（LED 极性） | PASS | PASS / UNV / PASS / PASS | **PASS / PASS / PASS / PASS** | 1.4 符号 Pin Name（pin2=`+`、pin1=`-`）+ `selection.md` 摘录含 D1 极性表 |
| `X-MH-1`（安装孔净空） | PASS | FAIL / PASS / PASS / PASS | **FAIL / FAIL / PASS / PASS** | deepseek 仍把 GND 铺铜计入；minimax 改把孔自身 6.0 mm 空网焊盘铜环算作「非 GND 铜皮」（见下） |
| `X-SCH-5`（引脚电压窗） | PASS | PASS / UNV / PASS / PASS | PASS / UNV / PASS / PASS | 规则 5 禁止用 `intent_excerpt` 数值代替工程实测电压事实，诚实保留 |

## 未转全票 PASS 项的独立核查与诚实归因（不改写模型结论）

1. **`X-DFM-6`（模型 3P+1U vs 引擎 UNV）**：引擎修复后拒绝把 `C1` 当不存在（`C1.2` 无同层直连走线，宽度比不可计算），判 `UNVERIFIABLE`。deepseek、moonshot、gemini 三家仍只看 R1/R2 判模型侧 PASS，未把 C1 缺走线当作不可判定条件；minimax 明确指出 `C1.2` 仅靠 `GND_BOTTOM` 覆铜、宽度比无法确定而判 `UNVERIFIABLE`（与引擎判定一致）。引擎判定不被模型票数翻转，也不为凑模型一致去削弱修复。
2. **`X-DFM-12`（FAIL 3 次）**：描述写「C1 **任一**焊盘到 U1 pin8 中心距 ≤ 10.0 mm」。实测 `C1.1` 到 `U1.8` 约 `10.08 mm`（略超 10.0），`C1.2` 约 `9.71 mm`；引擎口径取最近焊盘中心距判 PASS。minimax/moonshot 把「任一」按全称理解判 FAIL；deepseek 判 FAIL 但理由正文写「均不超过 10.0 mm，断言成立」，自相矛盾已被交叉验证器的 `reason_conflict` 机制自动标出（`conflict_hint="成立"`）。属中文量词歧义与模型自身矛盾，不改参数讨好票数。
3. **`X-DFM-13`（1 FAIL→2 FAIL、1 PASS→1 UNV）**：断言描述写「TOP 面限高区」，但 C1 在 PCB 实际位于 BOTTOM 面；J1 中心 `(5.080, 10.160)` 在 `x=8–30` 区外，其 `J1.1` 焊盘在 `x=8.83`、包络右界 `9.68 mm`。minimax/gemini 因 J1 焊盘/包络伸入区域判 FAIL，moonshot 因器件高度数值（0.55/1.75 mm）只出现在 `intent_excerpt` 中、按规则 5 不能替代工程高度数据而判 UNV。属案例文案层别/位置口径与摘要未提供 3D 高度的真实边界。
4. **`X-DFM-14`（FAIL 1→0，UNV 1→2）**：deepseek 的误报 FAIL 被「包络非实心铜」说明消除。minimax/moonshot 认可离散焊盘/走线/过孔距槽远超 1.0 mm，但主动把底层 `GND_BOTTOM` 铺铜纳入考量，并指出摘要未给出铺铜逐顶点或铺铜到该槽矩形的净距而判 UNV。独立核查：`intent.md` §9 明确限定验收对象为「焊盘、过孔与走线铜边」且槽为预留验收矩形（`.epcb2` 无槽孔实体），引擎按该范围算得最小铜边净距 3.0537 mm，PASS 正确；盲审摘要纪律禁止读取断言参数（槽坐标）去定制输出，故不为消除这两条 UNV 而向摘要注入参数坐标。
5. **`X-MH-1`（FAIL 1→2）**：`intent.md`「螺帽净空检查口径」原文规定「净空区内不得有非 GND **走线、过孔或其他器件**」，评估器亦豁免安装孔自身位号（`hole_des_set` 排除 H1/H2 自身焊盘与自身器件）。模型把 `X-MH-1` 描述里的「非 GND 铜皮」扩展到更宽对象：deepseek 把 GND 铺铜（孔心距铺铜边 0.0000 mm）与自身空网焊盘算入，minimax 本轮改把 H1/H2 自身 `6.0 mm` 空网焊盘铜环（孔径 3.2 mm，铜环在 r=1.6..3.0 mm）算作「非 GND 铜环」判 FAIL。属「描述里的非 GND 铜皮」与 `intent.md` 具体口径（走线/过孔/其他器件 + 自身孔豁免）之间的字面范围分歧，引擎 PASS 与 `intent.md` 一致。
6. **`X-SCH-5`（1 UNV）**：`crosscheck.py` 规则 5 明确 `intent_excerpt` 只用于理解语义、不能替代工程数据摘要中的实测事实。minimax 认为摘要未提供 `VOUT_3V3` 的声明电压区间与允许范围，按规则 5 判 UNV。本轮刻意不把断言阈值或 intent 电压值硬塞进工程摘要，保留该诚实边界，不硬凑 100%。

## 独立复算验证

以下脚本可在仓库根目录用 `PYTHONPATH=src` 运行，独立重算 5 份记录的 `digest_sha256`（16 位前缀）与 `assertions_sha256`（64 位文件哈希）并核对记录完整性与盲审纪律：

```python
import hashlib, json
from pathlib import Path
from assertboard.crosscheck import build_blind_digest

d = Path("docs/crosscheck-runs/blind-pour-pin-facts-4vendor-2026-12-28")
for p in sorted(d.glob("*.record.json")):
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert rec["mode"] == "live" and rec["blind"] is True
    case_dir = Path("cases") / rec["case"]
    meta_bytes = (case_dir / "assertions.json").read_bytes()
    meta = json.loads(meta_bytes.decode("utf-8"))
    digest = build_blind_digest(str(case_dir), meta.get("project"))
    assert hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16] == rec["digest_sha256"]
    assert hashlib.sha256(meta_bytes).hexdigest() == rec["assertions_sha256"]
    assert len(rec["calls"]) == 4 * len(rec["reviewed_ids"])
    assert all(c["ok"] for c in rec["calls"])
    assert len(digest) < 120000
    for tok in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
        assert tok not in digest
    print(rec["case"], "OK", rec["digest_sha256"], len(digest))
```

5 份记录独立重算结果：

| 案例 | `digest_sha256`（16 位） | `assertions_sha256`（64 位） | 成功槽位 | 盲审摘要字符数 |
|---|---|---|---|---|
| `dfm-prod-min` | `4b8a1a978fe0dd15` | `f62fb57c0c7d9086641c96137c85c80545f34740c88084b9b4b29b3546a08c48` | 28/28 | 32,766 |
| `hv-creepage-min` | `1bcd62c2f6e5915d` | `1896604a6b248086ea50f63d4736899f53034a1e8a9c2ac0ce76e6fa7abf4add` | 4/4 | 28,453 |
| `ldo-3v3-min` | `c9380dc993ab0ff9` | `1ba2e5f7382271c1ce5f6b004960cc59b3b0727cb0d7b4dfb81c2138793cd267` | 4/4 | 32,233 |
| `mounting-holes-m3` | `e9754017169848a9` | `a2bb3bd717f91d6978719f865969610f1537fe439640f9e931114ed0c35ac678` | 4/4 | 31,465 |
| `schematic-blocks-min` | `4be6b4f7b0a651e9` | `1ff360817b92de703c2933a6f3b5139356a3f93f7e8e80a46c61e0c1a347618a` | 4/4 | 5,319 |
