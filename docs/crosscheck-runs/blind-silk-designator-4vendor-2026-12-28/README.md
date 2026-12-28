# v0.9.286 位号丝印修复与复合句式去误报后 4 厂商真盲审复测（2026-12-28）

本目录为 AssertBoard v0.9.286 的**真实模型在线盲审**归档（`mode=live`、`blind=true`），不含 fixture，不改写任何模型 `verdict`、`reason` 或 `digest_sha256` / `assertions_sha256`。

## 1. 复核员、预检与选样规则

- 4 家在线复核员（欠费的 `zeoapi/gpt-6.2-astra` 不参与）：
  - `deepseek/deepseek-chat`（DS）
  - `minimax/minimax-m4`（MM）
  - `moonshot/kimi-k3`（MS）
  - `gemini/gemini-4-neon`（GM）
- `preflight.json`：`probe_reviewers` 预检 **4/4 `ok=true`**（23.2 s）。
- **代码与 `cases/*` 冻结后**执行复测。选样规则客观固定：
  1. 上一轮复测 [`../blind-pour-pin-facts-4vendor-2026-12-28/`](../blind-pour-pin-facts-4vendor-2026-12-28/) 的**全部 11 条候选**原样重跑（既检验上轮 5 条新增全票 PASS 是否保持，也追踪剩余分歧）；
  2. 加入本轮位号丝印修复直接针对的 **`EL-18`**（历史归档 `v7-coverage-gap` 中 3 家模型一致判 FAIL 而引擎 PASS）。
- 合计 **6 个案例、12 条候选 × 4 厂商 = 48 槽位**。

### 关于失败槽位恢复的如实说明

- 首轮运行 44/48 槽位一次成功；`dfm-prod-min` 3 槽与 `hv-creepage-min` 1 槽因模型响应超时或格式校验失败（`ok=false`）未过。
- 通过 `resume_from` 缓存只补跑失败槽位（不重复请求已成功模型），`hv-creepage-min` 补满 4/4，`dfm-prod-min` 恢复至 27/28；剩余 `X-DFM-6` × `moonshot/kimi-k3` 1 槽在携带前序错误提示（`verdict 取值非法: ''`）的自动重试链中 3 次失败（末次报 `缺少 reason`）。
- 最终对 `X-DFM-6` 这**一整条断言**发起全新上下文的独立 4 厂商盲审（不携带历史错误反馈）：一次即 **4/4 `ok=true`**。经核对新条目的 `messages_sha256` 与 `spec_sha256` 与原缓存**完全一致**，整体替换该条 item，并按 `crosscheck.py` 原生公式重算 `study.summary` 后由 `study_to_record` 导出。最终 6 份记录 **48/48 `ok=true`**，模型原始 `verdict`/`reason` 未作任何修改。

## 2. 独立哈希复算（6/6 全部匹配）

| 案例 | `digest_sha256`（前 16 位） | `assertions_sha256` 核对 | 盲审字符数 | `ok` 槽位 |
| --- | --- | --- | --- | --- |
| `dfm-prod-min` | 见 `recheck-comparison.json` / `.record.json` | 6/6 文件字节 SHA-256 一致 | 33957 | 28/28 |
| `eight-layer-hs` | 同上 | 一致 | 31795 | 4/4 |
| `hv-creepage-min` | 同上 | 一致 | 29644 | 4/4 |
| `ldo-3v3-min` | 同上 | 一致 | 33841 | 4/4 |
| `mounting-holes-m3` | 同上 | 一致 | 32278 | 4/4 |
| `schematic-blocks-min` | 同上 | 一致 | 5319 | 4/4 |

独立复算方法：对每个案例调用 `build_blind_digest(case_dir, meta["project"])` 取 UTF-8 字节 `hashlib.sha256(...).hexdigest()[:16]`，与 `record.json` 的 `digest_sha256` 比对；直接读取 `assertions.json` 原始字节计算完整 SHA-256 与 `assertions_sha256` 比对。

## 3. 前后对比矩阵

说明：`P=PASS`、`F=FAIL`、`U=UNVERIFIABLE`；引擎实判本轮全程未变（`X-DFM-6` 为 `UNVERIFIABLE`，其余 11 条为 `PASS`）。

| 断言 | 引擎实判 | v0.9.285 复测（或历史基线） | v0.9.286 复测（DS/MM/MS/GM） | 变化 |
| --- | --- | --- | --- | --- |
| `X-DFM-3` | PASS | P / P / P / P | P / U / P / P | MM 由 P 转 U（提出字符串丝印字形外接框缺失） |
| `X-DFM-5` | PASS | P / P / P / P | P / P / P / P | 保持 4/4 |
| `X-DFM-6` | UNVERIFIABLE | P / U / P / P | P / U / P / P | 不变（引擎 UNV，MM 与引擎一致 UNV） |
| `X-DFM-7` | PASS | P / P / P / P | P / P / P / P | 保持 4/4 |
| `X-DFM-12` | PASS | F / F / F / P | F / F / P / P | MS 由 F 转 P；DS 的 FAIL 理由不再自相矛盾（`conflict=False`） |
| `X-DFM-13` | PASS | P / F / U / F | P / F / P / F | MS 由 U 转 P；MM/GM 仍因 J1 实体侵入限高区判 F |
| `X-DFM-14` | PASS | P / U / U / P | P / U / P / P | MS 由 U 转 P（2 PASS → 3 PASS） |
| `X-HV-1` | PASS | P / P / P / P | P / P / P / P | 保持 4/4 |
| `X-LDO-9` | PASS | P / P / P / P | P / P / P / P | 保持 4/4 |
| `X-MH-1` | PASS | F / F / P / P | F / F / P / P | 判定分布不变，但 DS/MM 两条 FAIL 的误报 `reason_conflict=True` 均消除（现 `False`） |
| `X-SCH-5` | PASS | P / U / P / P | P / U / P / P | 不变（MM 坚持缺数据手册/电源轨实测区间，规则 5 边界） |
| `EL-18` | PASS | 历史 3 家：F / F（zeoapi）/ F | **P / P / P / P** | **3 家全 FAIL → 4/4 全票 PASS** |

汇总口径（严格区分同口径与全量）：

- **同口径 11 条共同候选**（与 v0.9.285 直接可比）：
  - 模型判 `PASS`：**32 → 34**（+2）
  - 模型判 `UNVERIFIABLE`：**5 → 4**（−1）
  - 模型判 `FAIL`：**7 → 6**（−1）
  - 4/4 全票 PASS 候选数：**5 → 4**（`X-DFM-5`、`X-DFM-7`、`X-HV-1`、`X-LDO-9` 保持全票；`X-DFM-3` 因 MM 提出字形外接框问题由 4/4 变为 3/4，如实保留，不回改模型结论）。
- **全部 12 条候选合计**：模型判 `PASS` **38/48（79.17%）**、`UNVERIFIABLE` **4/48（8.33%）**、`FAIL` **6/48（12.50%）**；4/4 全票 PASS 候选 **5 条**（上述 4 条 + `EL-18`）。

## 4. 本轮核心修复在盲审中的直接验证

1. **位号丝印 `ATTR` 纳入丝印图元模型（`EL-18` 根因闭环）**：
   - 原始 `.epcb2` 中器件位号以 `ATTR(key="Designator", valueVisible=true, layerId=3/4)` 存储，是真实的丝印层文字油墨；此前只写入 `comp.designator_visible` 而未进入 `board.silk_marks`，导致摘要 4.10 只列出 `"1"` 等字符串、看不到 `"J1"` 等位号文字，令历史 3 家模型一致误判「缺位号丝印」。
   - 本轮将可见 `Designator` `ATTR`（`x, y` 为板坐标绝对值、`layerId` 为最终丝印层，不再走封装局部二次变换）纳入 `silk_marks` 与 4.10（标 `string[位号]`，附 `fontSize`/`origin`/`angle`），并在 `pcb_silkscreen_pin1_marker` 中排除位号文字冒充 1 脚极性标记。
   - 本轮 `EL-18` 四家模型理由全部直接引用了新行（`comp_j1_des`/`comp_j2_des`/`comp_u1_des`/`comp_u2_des`、`string[位号]`）与 `"1"` 标识距离（约 1.093 mm ≤ 2.0 mm）判 PASS。引擎 `EL-18` 与 `DFM-01`/`X-DFM-3` 基线均保持 PASS（19 个案例基线整体零翻转）。
2. **`detect_reason_conflict` 复合句式去误报（只改工具提示标记，不改模型结论）**：
   - 对历史两轮归档重算：原先误报为 `reason_conflict=True` 的 4 条让步/全称否定句（`并非...均满足`、`虽满足，但...已违反`、`满足...但...不成立`）全部不再标记；原先 3 条真矛盾（PASS 写「被违反」、FAIL 写「故断言成立」×2）全部保留。
   - 本轮 48 条记录的 `reason_conflict` 与归档时 `detect_reason_conflict` 输出 **48/48 一致**；仅 `X-DFM-12` MM 的 `虽然 C1.2 ...，但断言要求 C1 任一焊盘均满足` 命中 1 次边缘启发式标记（`suspect_flagged=1`），按工具既定语义仅作人工复核提示，不改变结论与统计。

## 5. 剩余 10 个非 PASS 槽位的独立核查归因（原样保留）

- `X-DFM-3` MM `UNVERIFIABLE`（1 槽）：MM 指出摘要已声明「字符串丝印给出文字锚点而非完整字形外接框」，因此无法确认位号文字完整油墨不压焊盘。这是字符串丝印缺乏字体矢量轮廓数据的诚实几何边界——`.epcb2` 只存 `fontFamily="default"` 参数、不存字形轮廓，本轮刻意不编造字宽倍数去改判压盘 FAIL。引擎 `DFM-01` 按现行中心线+线宽口径 PASS。
- `X-DFM-6` MM `UNVERIFIABLE`（1 槽）与引擎一致；DS/MS/GM 仍判 PASS：MM 与引擎都确认 `C1.2(GND)` 无直连走线、仅靠底层铺铜连接，连接走线宽度比不可算（v0.9.285 修复的假 PASS 口径未回退）；其余 3 家模型仍只取有走线的焊盘算宽度比判 PASS，模型分歧如实保留。
- `X-DFM-12` DS/MM `FAIL`（2 槽）：`pcb_pad_distance`「多焊盘取最小中心距」是 `tests/test_pcb_pad_distance.py` 明确锁定的契约（锁定用例专门断言取 C1.2 的 9.713 mm）。DS 本轮按 C1.1 算出 10.08 mm 超限判 FAIL（其文中对 C1.2 距离写成 10.25 mm 系模型算术误差，未改）；MM 按「任一」全称解读判 FAIL（附带 1 次边缘 `conflict` 提示）。量词与最小距契约边界如实保留。
- `X-DFM-13` MM/GM `FAIL`（2 槽）：模型用 4.16 的 J1 焊盘 AABB（右界 9.68 mm）与丝印外框侵入 `x=8` 限高区来反驳「J1 在区外」，而 `intent.md` §8 表格明确写 J1「位于限高区外」，引擎按器件原点核对限高区（已锁定口径）；高度表本身为意图名义值而非板文件可测属性（`substrateHeight` 只是板材高度），不为取悦模型改判定。
- `X-DFM-14` MM `UNVERIFIABLE`（1 槽）：MM 要求 GND_BOTTOM 铺铜逐顶点全文坐标；4.4/4.19 已给出精确包络与铜皮净距事实，且 `intent.md` §9 明确验收对象限为「焊盘、过孔与走线」。不为覆盖该模型偏好而向盲审摘要注入断言参数坐标。
- `X-MH-1` DS/MM `FAIL`（2 槽）：DS 把豁免网络 `GND` 的底层铺铜计入「半径 2.5 mm 内存在铜皮」，MM 把安装孔自身 6.0 mm 焊盘铜环算作非豁免铜环；而 `intent.md` 原文为「净空区内不得有非 GND 走线、过孔或其他器件」、`exempt_nets=["GND"]`，安装孔自身焊盘属安装孔本体。两条理由均自洽（`conflict=False`），分歧属于豁免范围语义理解，原样保留。
- `X-SCH-5` MM `UNVERIFIABLE`（1 槽）：电源轨区间 `3.135–3.465 V` 与引脚允许区间 `3.0–3.6 V` 是断言/intent 参数而非网表实测值；按 `crosscheck` 规则 5 模型拒绝拿 `intent_excerpt` 替代工程事实，属诚实证据边界。

## 6. 覆盖矩阵联动

本归档 6 份 `.record.json` 纳入 `tools/build_crosscheck_coverage.py` 重建后，144 类断言保持 **144 `covered` / 0 `partial` / 0 `missing` / 0 `no_local_case`**。
