# 统一 API 检验执行手册（阶段 4：2027-02-01 ~ 2027-02-05）

> 本手册只准备离线步骤与预算表；**2027-02-01 之前不调用任何真实模型 API**。
> 断点与中间产物写入 `.verify/`（已在 `.gitignore` 忽略），正式证据归档到 `docs/crosscheck-runs/`。

## 1. 固定复核员（5 厂商）

| 厂商 | 复核员标识 | API key 环境变量 |
|---|---|---|
| DeepSeek | `deepseek/deepseek-chat` | `DEEPSEEK_API_KEY` |
| zeoapi | `zeoapi/gpt-6.2-astra` | `ZEOAPI_API_KEY` |
| MiniMax | `minimax/minimax-m4` | `MINIMAX_API_KEY` |
| Moonshot | `moonshot/kimi-k3` | `MOONSHOT_API_KEY` |
| Gemini | `gemini/gemini-4-neon` | `GEMINI_API_KEY` |

> 网关可用 `ASSERTBOARD_LLM_BASE_URL_<PROVIDER>` 按厂商覆盖；密钥只放环境变量，不入库。
>
> **单模型自查基线离线稳健性（与阶段 4 交叉验证同源）**：`run_single_model_baseline` 与 `tools/exp_baseline_single_model.py` 新增 `max_calls`/`--max-calls`（含重试的累计调用硬预算，真实 `chat` 强制 `transport_retries=0`）、`retries`（仅瞬态错误重试，尊重 429 `Retry-After`；401/模型级致命与 402 欠费分别按模型隔离触发 `request_fatal`/`quota_exhausted` 跳过）、`resume_from`/`--resume`（校验提示词指纹绑定 + 变体 `digest_sha256` 精确匹配 + 先前槽位成功；复用 `findings` 但按当前签名重新打分，拒绝跨提示词版本复用）与 `on_update` 增量检查点回调。CLI 逐变体原子写 `result.partial.json` 与 `raw/*.json`，存在失败/跳过/预算未完成时返回 `1` 且不覆盖正式 `result.json`（除非 `--allow-partial`），参数/路径重叠/重复模型在入口拒绝返回 `2`；汇总层对重复条目幂等去重（防 `detected` 翻倍致检出率 >1）并单列 `skipped` 与 `not_evaluated`（与 `missed` 严格区分、闭合账目，检出率保持保守分母口径），所有异常文本经 `redact_secrets` 脱敏、`usage` 经 `sanitize_usage` 清洗并支持 `allow_nan=False` 严格 JSON 落盘。
>
> **API Key 复制粘贴容错与前置拦截**：`resolve_config` 对 `api_key` / `base_url` / `model` 自动剔除网页、PDF、PowerShell 复制时常见的零宽不可见字符（`\u200b`/`\u200c`/`\u200d`/`\u2060`/`\ufeff`/`\u00ad`）及首尾成对单/双引号；离线预检 `check_reviewer_configs`（`--check-config`）检测到环境变量含外层引号或零宽字符而自动净化时给出非阻断 `warnings`（按变量名去重、不输出密钥本体），且 `_resolve_endpoint_for_provider` 与 `resolve_config` 对 URL 净化口径一致（保证端点绑定哈希比对不误报漂移）。对无法安全自动修正的格式问题——误带 `Bearer ` 前缀、Key 内部含空白/换行控制字符、含中文全角标点等非 ASCII 字符——在 `resolve_config` 阶段直接抛出不含密钥本体的清晰 `LLMError`（`--check-config` 标记 `config_ok=false`），不发任何网络请求，避免真实预检时产生无谓 401 或 HTTP `InvalidHeader` 崩溃。
>
> **传输与出站防泄密约束**：非本机回环端点（非 `localhost` / `127.0.0.0/8` / `::1`）一律要求 `https://`，禁止 `http://` 明文发送 Bearer API Key 与提示词（可信局域网自建模型确需明文时可显式设置 `ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP=1` 豁免；`doctor`、离线 `check_reviewer_configs` 与 `resolve_config` 共用同一校验）。发往外部模型的提示词（`crosscheck` 盲审/非盲消息、`baseline` 意图与摘要）与直连 `chat()` 请求体均经幂等脱敏（通用 `sk-...`/`AIza...`/`Bearer`/`api_key=` 模式 + 当前环境变量中已配置的非占位 `*_API_KEY` 精确值），脱敏在 `messages_sha256` 计算之前完成，故不含密钥的提示词消息哈希与历史完全不变，含密钥提示词的归档哈希与实际发送内容严格一致；模型返回的 `reason`/`conflict_hint` 在写入 `study`/`record.json` 前亦做同样脱敏，防止回显密钥入库。

## 2. 调用预算总表

暂存候选共 **75 条 / 14 个案例 / 65 个 `no_local_case` kind**，全部为 PASS 且证据含量化数字。

| 项目 | 调用数 | 说明 |
|---|---:|---|
| 预检 | 5 | 每厂商 1 条极小请求，不重试 |
| 候选基础盲审 | 375 | 75 条 × 5 厂商 |
| 矛盾自动复核最坏上限 | 375 | 每条最多 1 次澄清复核，最坏翻倍 |
| 合计硬上限 | 755 | 5 次预检 + 750 次最坏候选调用 |

`crosscheck --retries` 保持默认 **0**（失败通过下一轮 `--resume` 补齐），不要用重试放大调用数。

### 按案例拆分

| 案例 | 候选数 | 基础调用（×5） | 含矛盾复核硬上限（×10） |
|---|---:|---:|---:|
| `i2c-pullup-min` | 7 | 35 | 70 |
| `ldo-3v3-min` | 12 | 60 | 120 |
| `breath-led` | 6 | 30 | 60 |
| `dfm-prod-min` | 16 | 80 | 160 |
| `schematic-blocks-min` | 18 | 90 | 180 |
| `six-layer-hs` | 2 | 10 | 20 |
| `mounting-holes-m3` | 1 | 5 | 10 |
| `upstream-rc-filter` | 7 | 35 | 70 |
| `smt-fiducial-min` | 1 | 5 | 10 |
| `crystal-guard-min` | 1 | 5 | 10 |
| `qfn-fanout-min` | 1 | 5 | 10 |
| `hv-creepage-min` | 1 | 5 | 10 |
| `diff-pair-min` | 1 | 5 | 10 |
| `led-matrix-min` | 1 | 5 | 10 |
| **合计** | **75** | **375** | **750** |

**`--max-calls` 建议**：每案例先用「含矛盾复核硬上限」作为单批硬顶，或按更紧预算设为「基础调用」并接受本轮可能有调用位被跳过、下一轮 `--resume` 再补齐。无论选哪种，单轮实际花费不会超过传入的 `--max-calls`。

## 3. 执行步骤

### 3.1 离线生成阶段 4 断言集（不调用 API、不改 `cases/`）

```bash
python tools/check_crosscheck_expansion.py --check
python tools/check_crosscheck_expansion.py --stage-dir .verify/crosscheck-stage
```

生成 14 个 `<case>.assertions.json`（既有断言 + 候选断言，工程路径已转绝对路径）和 `manifest.json`：

- `targets[].candidate_ids`：该案例本轮要复核的候选 ID，传给 `--ids`；
- `targets[].assertions_file` / `assertions_sha256`：断点前核对文件未被改动；
- `summary.base_calls=375`、`summary.worst_case_calls_with_conflict_recheck=750`、`summary.preflight_calls=5`。

案例目录名安全约束（`case_name_problem`，由 `verify_manifest` 与候选 `validate_candidates` 共同执行）：除单级目录名外，拒绝盘符/NTFS ADS 冒号（`C:`、`a:b`）、控制字符、首尾空白或尾随点（Windows 目录归一化别名）、Windows 保留设备名（`CON`/`PRN`/`AUX`/`NUL`/`COM0-9`/`LPT0-9`/`CONIN$`/`CONOUT$`，防 `NUL.state.json` 写入设备黑洞）以及超过 100 字符的超长目录名；非法 `case` 在写任何暂存/批次状态文件或发起模型调用前直接拒绝。

`--stage-dir` 落盘采用**整组原子提交与回滚**：先将 14 个断言集与 `manifest.json` 以 `allow_nan=False` 序列化并预写同目录隐藏临时文件（逐个 sha256 自检），再按序替换 14 个 `<case>.assertions.json`、最后替换 `manifest.json`；任一替换或自检失败立即整组回滚（原已存在文件恢复原始字节与权限位、本次新建文件全部删除，不留 `.tmp` 残留），杜绝「前 N 个断言集已更新而 manifest 仍是旧版哈希」的半提交破损。路径与错误处理守卫：`--stage-dir` 不得位于 `cases/` 内、不得指向已存在的普通文件，且其 `manifest.json` 不得与源候选档案同路径；`--out` 不得覆盖源候选档案/覆盖矩阵、不得写入 `cases/` 内或指向已存在目录；暂存/归档写入失败统一打印 `[FAIL]` 并返回退出码 `1`（不裸抛 traceback）。

**UTF-8 BOM 兼容（Windows 记事本 / PowerShell `Set-Content` 另存场景）**：阶段 4 链路的 JSON 与夹具文本解析统一按 `utf-8-sig` 读取（断言文件 `load_assertions`、`manifest.json`、`preflight.json`、`.record.json`、`candidates.json`、`.state.json`、`--resume` 历史轮文件、`--responses` 夹具、`--intent-file` 文本），对无 BOM 文件与 `utf-8` 完全等价、对带 UTF-8 BOM 文件自动剥离 BOM。原始字节 sha256 哈希口径完全不变（含 BOM 的断言文件仍按磁盘实际字节哈希与 `assertions_sha256` 比对）；UTF-16 BOM 或其他非 UTF-8 字节仍按 `UnicodeDecodeError` 拒绝，不静默按其他编码解码。

该通路有离线守卫：`tests/test_crosscheck_expansion.py` 验证 14 个 staged 断言集均可构造盲审摘要，并用 fixture 验证 `crosscheck --assertions <staged> --ids X-FID-1 --blind` 能正常产出盲审结果（不调用真实模型）。

### 3.2 预检余额与连通性（5 次调用）

```bash
python -m assertboard probe-reviewers \
  --reviewer deepseek/deepseek-chat \
  --reviewer zeoapi/gpt-6.2-astra \
  --reviewer minimax/minimax-m4 \
  --reviewer moonshot/kimi-k3 \
  --reviewer gemini/gemini-4-neon \
  --timeout 60 --max-tokens 8192 --json .verify/crosscheck-preflight/preflight.json
```

> 环境说明（Windows PowerShell）：若未 `pip install -e .`，先执行 `$env:PYTHONPATH="src"` 再运行 `python -m assertboard ...`（Git Bash/Linux 写作 `PYTHONPATH=src python -m assertboard ...`，与 README 一致）；未开启 UTF-8 模式的 GBK 控制台下，CLI 输出中无法用 GBK 编码的字符（如 `⚠️`、`↔`）会显示为 `?` 而不是中断命令（`harden_stdio_encoding` 兜底）。

- 退出码 `0` = 5 家全部 ready；`1` = 有失败，按 `quota_exhausted` / `rate_limited`（限流稍后重试）/ `non_retryable`（401 密钥无效、模型名不存在、上下文超限等不可重试请求错误，需改配置而非重试）/ 延迟决定是否补足余额或更换配置；
- 网关假通过防护：若某家以 HTTP 200 返回 HTML 错误页（如反代 502 页面）或 JSON `error` 对象（中转网关未透传状态码），预检判 `ok=false` 并标记 `suspect_non_model_reply`，不会被当成 READY 放进正式交叉验证；普通非 `OK` 文本仍算连通（另记 `reply_matches_probe` 供参考）；`error` 与 `reply` 均经 `redact_secrets` 脱敏（含裸 `sk-...`、Gemini `AIza...`、JSON `api_key` 字段）；
- 也可直接用 `--manifest .verify/crosscheck-stage/manifest.json` 替代 5 行 `--reviewer`（直接读取 manifest 的复核员列表，两者二选一），避免手敲拼错或与 manifest 不一致；
- 阶段 1 离线准备或发请求前自检可加 `--check-config`（配 `--manifest` 或 `--reviewer`）：只做本地配置解析（校验 API Key 环境变量、base_url、模型名），**不发任何网络请求**，退出码 `0` 表示全部配置就绪、`1` 表示缺 Key 或配置无效（`--json` 只记录环境变量名与主机名，不落 Key 明文）；
- 防误写输入保护（联网与 `--check-config` 均在发请求前检查，违规退出码 `2`）：`probe-reviewers` 的 `--json` 不得与 `--manifest` 同路径，也不得写入任何 `cases/` 目录内；`crosscheck` 的 `--json`/`--md`/`--record` 不得与 `--assertions`/`--responses` 输入文件同路径，也不得写入所验收案例目录内部（避免破坏案例指纹与 `--resume` 复用）；
- 预检每条结果同时记录去敏规范化后的 `base_url` 与 `base_url_host`（经 `sanitize_base_url` 剥离 `user:pass@` 内嵌凭据、query token 与 fragment，并先去 query 再去尾部 `/chat/completions`，绝不落 URL 密码）；`verify_preflight` 若携带 `expected_base_urls` 参数则强制逐家核对 `base_url` 与之一致（缺省不传时只做环境无关的历史归档审计，不受事后换 shell 环境变量影响）；
- 预检归档复制到 `docs/crosscheck-runs/preflight-2027-02-01.json`（或运行 `run_stage4_batches.py` 时用 `--preflight` 指向预检 JSON）；注意 `--check-config` 产出的离线配置检查报告（`mode: offline_config_check`，不含 `probe_version`/`failed`/`results[*].ok` 等真实探测字段）不是真实预检，不能替代预检归档：`verify_preflight` 会按 `mode=offline_config_check` 直接拒绝并提示先不带 `--check-config` 运行 `probe-reviewers`；`verify_preflight` 同时拒绝 `ok=true` 却携带 `rate_limited`/`non_retryable`/`suspect_non_model_reply` 等异常标记或顶层列表非空的矛盾归档；
- 上方预检命令带 `--max-tokens 8192`，与 `run_stage4_batches.py` 默认批量 `--max-tokens 8192` 对齐：预检报告顶层记录 `max_tokens`，若小于批量值，执行器给出非阻断 `[WARN]`（只证明较小 token 预算可通，模型硬上限低于批量 `max_tokens` 时批量阶段仍可能 HTTP 400 触发 `request_error_paused`）；
- 预检失败不要直接开始候选复核。

### 3.3 分案例盲审（每条候选 × 5 厂商）

以 `i2c-pullup-min` 为例（`--ids` 从 `manifest.json` 该案例的 `candidate_ids` 取，以逗号连接）：

```bash
python -m assertboard crosscheck cases/i2c-pullup-min \
  --assertions .verify/crosscheck-stage/i2c-pullup-min.assertions.json \
  --ids X-I2C-1,X-I2C-2,X-I2C-3,X-I2C-4,X-I2C-5,X-I2C-6,X-I2C-7 \
  --reviewer deepseek/deepseek-chat \
  --reviewer zeoapi/gpt-6.2-astra \
  --reviewer minimax/minimax-m4 \
  --reviewer moonshot/kimi-k3 \
  --reviewer gemini/gemini-4-neon \
  --blind --workers 5 --max-tokens 8192 --timeout 240 \
  --max-calls 70 \
  --json .verify/crosscheck-runs/i2c-pullup-min.json \
  --md .verify/crosscheck-runs/i2c-pullup-min.md \
  --record docs/crosscheck-runs/expansion-2027-02-01/i2c-pullup-min.record.json
```

- 14 个案例全部按上表依次执行（每个案例换 `case`、`--assertions`、`--ids` 与 `--max-calls`）；
- 14 个案例均为 `blind_capable`，统一加 `--blind`；
- 首次先跑完整 5 厂商；若中途断网或触发 `--max-calls`，保留 `.verify/crosscheck-runs/<case>.json` 并执行断点续跑：

```bash
python -m assertboard crosscheck cases/i2c-pullup-min \
  --assertions .verify/crosscheck-stage/i2c-pullup-min.assertions.json \
  --ids X-I2C-1,X-I2C-2,X-I2C-3,X-I2C-4,X-I2C-5,X-I2C-6,X-I2C-7 \
  --reviewer deepseek/deepseek-chat \
  --reviewer zeoapi/gpt-6.2-astra \
  --reviewer minimax/minimax-m4 \
  --reviewer moonshot/kimi-k3 \
  --reviewer gemini/gemini-4-neon \
  --blind --workers 5 --max-tokens 8192 --timeout 240 \
  --resume .verify/crosscheck-runs/i2c-pullup-min.json \
  --max-calls 70 \
  --json .verify/crosscheck-runs/i2c-pullup-min.pass2.json \
  --md .verify/crosscheck-runs/i2c-pullup-min.pass2.md \
  --record docs/crosscheck-runs/expansion-2027-02-01/i2c-pullup-min.record.json
```

- `--resume` 只复用同案例/同提示词/同摘要下已成功（`ok=true`）且未被标记 `skipped_reason` / `quota_exhausted` 的复核，记录里 `real_model_calls` 只计本次新增；**逐条核对断言规格指纹（`spec_sha256`）**，同 ID 但描述/参数/来源已变的断言不复用旧结论，并计入 `resume.stale_spec_skipped`；旧版没有规格指纹的续跑文件一律不复用；同一「断言 × 复核员」在续跑文件中重复出现时直接报错拒绝复用，绝不静默取最后一条；
- `--record` 额外写入 `digest_sha256`（盲审摘要指纹）、`assertions_sha256`（所用断言集文件 sha256，与 manifest 对齐）、`reviewed_ids` 与 `assertion_specs_sha256`（逐条断言规格指纹），供阶段 4 离线校验；
- 每轮结束后检查记录中的 `real_model_calls`、`resume.reused`、`resume.stale_spec_skipped`、`resume.new_model_calls` 与失败/跳过项；失败项留到下一轮续跑，不手工伪造成功。

### 3.3.1 自动分批执行器（推荐：`tools/run_stage4_batches.py`）

上述逐案例、逐轮手工命令也可用 `tools/run_stage4_batches.py` 自动完成「预检硬校验 → 多案例分批 → 链式 `--resume` 续跑 → 逐轮归档 → 收口校验」，避免手工拼 `--ids` 或续跑错轮次文件：

```bash
# 默认按所选案例 worst-case 预算封顶；也可加 --batch-max-calls 35 --global-max-calls 375 控制首批只花基础预算
python tools/run_stage4_batches.py \
  --manifest .verify/crosscheck-stage/manifest.json \
  --preflight docs/crosscheck-runs/preflight-2027-02-01.json \
  --records-dir docs/crosscheck-runs/expansion-2027-02-01 \
  --work-dir .verify/crosscheck-runs
```

- 预检缺失或任一复核员未通过（`ok=false` / `quota_exhausted`）时直接拒绝启动（退出码 2），不发任何候选请求；同时默认强绑预检端点：逐家核对预检记录的 `base_url` 与当前环境实际将调用的 `base_url`（`current_base_urls_by_reviewer`，与 `resolve_config` 优先级一致）一致，若预检后修改了 `ASSERTBOARD_LLM_BASE_URL` / `ASSERTBOARD_LLM_BASE_URL_<厂商>` 或预检归档缺 `base_url` 字段则拒绝启动并提示重新运行 `probe-reviewers`（确认无需重检时可显式传 `--allow-endpoint-drift` 放行）；`--preflight` 不得指向执行器会覆写的记录/汇总/状态归档文件，CLI `--json` 汇总路径在启动前检查不得覆盖 `--manifest`/`--preflight`/`batch-summary.json`、不得指向目录或写入 `cases/`、`records_dir` 内部及轮次/状态归档名；
- 单轮上限取 `--batch-max-calls`（0 时取该案例 `worst_case_calls_with_conflict_recheck`）与该轮全局剩余预算的较小值；默认全局硬上限为所选案例 `worst_case_calls_with_conflict_recheck` 合计（全量 14 案例为 750）；
- 每轮 `study` 独立写入 `<case>.round-NNNN.json`（不覆盖旧轮；轮次序号保证严格大于磁盘上所有已有轮文件与 `.state.json` 记录值，绝不回退覆盖），并原子刷新 `<case>.record.json` 与 `<case>.state.json`；
- 中断或重启后重跑同一命令优先从 `.state.json` 记录的最新一轮 `--resume`（含欠账矛盾复核只补 recheck），并通过共享的 `_read_validated_prior_study` 与纯离线预筛 `evaluate_resume_candidate`（复用 `run_crosscheck` 的头部与短路校验规则，0 网络调用）自动容错：当 `.state.json` 缺失、损坏为非法 JSON、落后于磁盘最新轮文件（如写完轮文件后写 state 前断电）、`assertions_sha256` 已重新暂存但仍含未变更断言，或最新轮文件本身截断损坏/提示词指纹过期/存在重复槽位时，自动在最近若干 `<case>.round-NNNN.json` 候选中按「可安全装载且可复用健康槽位数最多」挑选最佳恢复起点（保守超集判重保证选中的文件在 `run_crosscheck` 装载阶段绝不抛 `CrosscheckError` 中断案例），所有历史轮文件与坏文件原样保留只读不动，偏离 state 原记录恢复时在案例摘要中附带 `resume_recovered`（`source_round`/`state_last_round`/`reusable_slots`）；已通过完整性校验的案例直接跳过（`already_complete`）；只跑子集可加 `--case i2c-pullup-min --case mounting-holes-m3`；
- 触发 402/硬欠费配额熔断时全批安全暂停（`quota_paused`）；若是 HTTP 429 速率限流（含 Gemini 式 `Quota exceeded ... per minute` 每分钟限流文案，不误判为欠费），执行器先冷却 `--rate-limit-sleep` 秒（默认 `20`）再 `--resume` 补齐（冷却秒数同时参考 provider 写入错误文本的上游 `Retry-After: N` 秒数提示：取本轮限流错误中的最大秒数，只延长不缩短基础冷却，且不超过 `--max-rate-limit-sleep`（默认 `300` 秒，与基础冷却取较大者为顶）以防上游返回天文数字挂起批次；HTTP-date 等非数字秒数的 `Retry-After` 不解析、回退基础冷却）；连续 `--max-rate-limit-stalls` 轮（默认 `3`）无新增完成槽位才安全暂停（`rate_limit_paused`），稍后原命令重跑即可恢复；
- 欠账/未澄清矛盾复核在 `verify_records` 与执行器中均判为未完成，只补发矛盾复核提示词、不重发初始提示词，补齐前拒绝合并。判定口径三处一致：`conflict_recheck_pending=true`、或 `reason_conflict=true` 且 `conflict_recheck_error` 非空、或 `reason_conflict=true` 但缺少 `conflict_initial`（例如此前未开 `--conflict-recheck` 跑出矛盾结论、后来补开 `--conflict-recheck --resume` 的情形）；已澄清过（`conflict_initial` 非空）仍矛盾升级人工的结论幂等复用，不会在续跑时反复重澄清；`reason_conflict`/`conflict_recheck_pending` 非布尔、`conflict_initial` 非对象或 null、顶层 `conflict_recheck.mode` 非 `"live"` 均判不通过；此外 `verify_records` 与执行器 `_slot_counts` 共享 `review_call_defect_reason` 槽位硬缺陷判定（`ok=true` 携带非空或非字符串 `error`、`quota_exhausted` 非布尔、`conflict_recheck_error` 非字符串或非空但复核状态不一致、`previous_errors` 非字符串数组、`usage` 非对象或含 `NaN`/`Infinity`、`elapsed_ms` 负数或非整数；以及字段存在时的严格校验：`attempts` 非整数或 `<1`（`ok=true` 必须有真实模型尝试，零尝试伪成功拒绝）、`reused` 非布尔、`skipped_reason` 非字符串、`reason` 非字符串或空白、`confidence` 非字符串或不在 `high/medium/low/unknown`（与 `parse_review` 产出契约一致）、`conflict_hint` 非字符串、`conflict_initial` 内层 `verdict`/`reason`/`confidence`/`conflict_hint` 类型或取值非法）；且 `verify_records` 的顶层 `calls` 数组要求 `assertion_id` 与 `reviewer` 必须是字符串，禁止 `str()` 隐式强转把 `int`/`None`/列表等异型键混同到合法候选槽位及顶层 `call_budget`/`quota_circuit_breaker`/`request_circuit_breaker` 结构检查，保证两处 `ok` 计数严格一致；
- 归档严格 JSON 与续跑字段强校验：`study`/`record`/`round`/`batch-summary` 等所有 JSON 落盘统一 `allow_nan=False`（只输出合法 RFC 8259 JSON，写入失败不破坏原文件、不残留临时文件）；`usage` 在 provider JSON/SSE 解析入口、交叉验证 `_safe_response_meta` 与预检 `probe_reviewers` 三处经 `sanitize_usage` 清洗（仅保留有限数值与数值子对象，剔除 `NaN`/`Infinity`/布尔/字符串/列表），`_merge_usage` 仅累加有限数值；`ReviewOutcome.from_dict` 对 `ok`/`reason_conflict`/`quota_exhausted`/`conflict_recheck_pending`/`reused` 严格校验布尔类型（拒绝 `"false"` 等字符串被强转成 `True` 而触发幽灵复核或错误复用）、拒绝 `ok=true` 携带非空 `error` 及含非有限数值的 `usage`；`--resume` 对 `conflict_recheck_pending=true` 的记录与 `verify_records` 一致地只补做 recheck 而不直接复用（即使 `reason_conflict` 字段被篡改）；`provider.py` 超时错误的 URL 同样脱敏 userinfo 口令，`ReviewParseError` 落盘 `error` 统一 `redact_secrets` 并截断至 300 字符内；
- 永久性请求错误防空耗：若某轮新发起的模型调用全部命中永久性请求错误（上下文长度或 `max_tokens` 超限 / `context_length_exceeded`、HTTP 401 / `invalid_api_key`、模型名不存在等，明确排除欠费与 429 限流）且槽位未齐，立即停止全批并置 `status="request_error_paused"`，避免在相同超限/无效参数上跑满 `--max-rounds` 空耗预算（同轮混有 5xx/超时/限流等瞬态错误时仍照常多轮 `--resume`）；此外单次复核与批量执行器对不可重试错误做分层处理：`_call_single_reviewer` 对任何永久性请求错误均**不做 `retries` 重发**（即使 `--retries > 0`，上下文超限也只尝试 1 次）；其中 401 密钥无效/认证失败/模型不存在或无权限属**复核员级致命错误**（`is_reviewer_fatal_request_error`），触发独立的 `request_circuit_breaker`（与 402 `quota_circuit_breaker` 分离），同复核员本批后续槽位直接跳过（`skipped_reason="request_fatal"`、`attempts=0` 不发请求），批量执行器检测到该熔断后立即以 `request_error_paused` 安全暂停全批（坏 Key 只发 1 次真实请求而非每断言重发，修复后重跑 `--resume` 自动复用其他健康复核员结果、只补该复核员）；而 `context_length_exceeded` 属**提示词级错误**，只跳过重试、**不触发**复核员级熔断（同模型后续较短提示词仍有机会成功），整批全部超限时再由上一条全量不可重试规则兜底暂停；`batch-summary.json` 每个案例附带纯本地估算的 `digest_chars`（盲审摘要字符数，超 80,000 字符时给出 `context_hint` 提示核对模型上下文窗口）；
- 某轮新增调用为 0 且仍不完整时停止空转并如实标记 `stalled`；单案例达到 `--max-rounds` 未齐时标记 `max_rounds_reached` 后继续下一案例；
- 执行器只写 `--records-dir` 与 `--work-dir`（拒绝指向 `cases/` 内）及显式指定的安全 `--json` 汇总路径，不改动 `cases/*/assertions.json`；候选并入仍按 3.4 节在人工核对后运行 `merge_expansion_candidates.py`（`main` 返回 `0` 表示所选案例全部通过完整性校验，`1` 表示未齐或安全暂停，`2` 表示预检/配置/输入错误）。

### 3.4 收口与并入案例

1. 14 个案例的 5 厂商记录全部完整（无失败/不完整；分歧与矛盾复核按既有规则升级人工）；
2. 运行记录完整性校验器（只读、离线）：

```bash
python tools/check_expansion_records.py \
  --manifest .verify/crosscheck-stage/manifest.json \
  --records-dir docs/crosscheck-runs/expansion-2027-02-01 \
  --preflight docs/crosscheck-runs/preflight-2027-02-01.json \
  --verify-digest \
  --json .verify/crosscheck-records-report.json
```

   `--verify-digest` 额外按当前 `cases/<case>` 工程与 staged 断言重算盲审摘要指纹并与记录比对（需完整案例工程；记录须为当前工程快照生成）。退出码 `0` 表示预检归档 5 家全部 ready（`probe_version=reviewer-probe/1`、`ok=true`、无 `quota_exhausted`，`results` 为数组且复核员唯一、全部属于 manifest 复核员，`probed`/`passed` 与 `results` 实际条目一致），且 14 个案例全部完整（每个案例的 `mode=live`、`blind=true`、提示词版本匹配、`prompt_sha256` 与当前盲审提示词指纹一致、`digest_sha256` 合法且与重算结果一致、`assertions_sha256` 与 manifest 一致、`assertion_file` 与 manifest 一致、`reviewed_ids` 与 `candidate_ids` 完全一致、每条候选规格指纹一致、staged 候选定义与 `manifest.source_candidates` 当前候选档案一致（不一致或已删除则须重新 `--stage-dir` 并重跑盲审）、全部候选 × 5 家复核员均有 `ok=true` 的合法结论，且没有重复/范围外调用位、重复或额外的 `reviewers` 条目、非对象 `calls`/`reviewers` 结构，调用项 `quota_exhausted` 不为 true）；否则逐项列出缺失/失败/绑定不一致项，先 `--resume` 补齐再合并；
3. 用 `tools/merge_expansion_candidates.py` 并入候选（内置同一套记录/预检校验，任何一项未通过都拒绝写入；支持先 `--dry-run` 预览，重复执行幂等，同 ID 内容冲突拒绝覆盖；第一阶段严格拒绝断言集内非对象条目、空/纯空白 `id` 与重复 `id`，任何冲突均在写盘前报错而不产生部分并入；第二阶段临时文件恢复原文件权限位再原子替换，若中途某案例落盘失败，已替换案例按原始字节原子回滚并做 sha256 复核、清理全部临时文件；合并报告与并入断言集均按 `allow_nan=False` 严格 JSON 序列化（非有限浮点参数在写盘前直接拒绝）；若指定 `--json` 合并报告路径，在合并开始前检查不得指向 `--manifest`/`--preflight`/各案例 `.record.json`/staged 输入断言文件/`manifest.source_candidates` 候选档案（相对路径按 `manifest` 所在目录解析）或写入 `cases/` 目录内，防止合并成功后报告反向覆盖刚写好的 `assertions.json`、清单或输入证据档案，违规退出码 `1`）：

```bash
python tools/merge_expansion_candidates.py \
  --manifest .verify/crosscheck-stage/manifest.json \
  --records-dir docs/crosscheck-runs/expansion-2027-02-01 \
  --preflight docs/crosscheck-runs/preflight-2027-02-01.json \
  --verify-digest \
  --dry-run
# 确认计划无误后去掉 --dry-run 执行并入（保留 --verify-digest）
```

   并入后刷新 `assertions` 哈希、基线数字与文档；
4. 重建覆盖矩阵并确认 `no_local_case` 清零（`python tools/build_crosscheck_coverage.py`），再提交归档。

## 4. 异常处理

| 现象 | 处理 |
|---|---|
| 预检返回 `quota_exhausted` | 停止该厂商调用，充值或换 key 后重新预检；不要用重试刷请求 |
| 单条调用失败/不完整 | 保留记录，下一轮 `--resume` 补齐；不在归档中手工改结论 |
| 触发 `--max-calls` | 记录 `call_budget.blocked`，下一轮提高/沿用上限并 `--resume` |
| 续跑时 `stale_spec_skipped > 0` | 同 ID 断言的规格指纹已变化（或旧版记录没有指纹），这些调用位不复用并重新调用；属保护行为，不要关闭 |
| 模型结论与引擎不一致 | 仅升级人工复核，**模型投票不得翻转引擎判定** |
| 网络中断 | 已写入的 JSON 保留，按同一断言集与同一 `--ids` 续跑 |

## 批次 V 补充：阶段 4 参数边界与预检-批量 token 预算落差防呆

- `tools/run_stage4_batches.py`（`run_batches`）入口严格参数校验：
  - `timeout` 必须是有限正数（拦截 `NaN`、`+inf`、`-inf`、布尔、字符串、非正数，统一抛 `ValueError`；CLI `--timeout nan` 返回 `2` 且不创建运行目录）。
  - `verify_digest` 必须为 `bool`。
  - `cases` 若指定必须是非空案例名列表且每项为非空白字符串：明确拒绝 `cases=[]`（旧版 `if cases:` 会把空列表当 falsy 静默放大为全量运行），如需全量必须显式传 `None`；`cases` 选择匹配为空时也拒绝。
- 预检 token 预算落差预警：
  - `probe_reviewers` 返回报告新增 `timeout` 与 `max_tokens` 字段，`render_probe_text` 同步展示探测参数（旧版无该字段的归档仍正常渲染）。
  - `run_batches` 在预检门禁通过后读取预检归档，若其中 `max_tokens` 为正整数且小于本轮批量 `max_tokens`（例如预检默认 256 而批量默认 8192），写入 `summary["warnings"]` 非阻断预警，CLI 同步向 stderr 打印 `[WARN]`，提醒小 token 预检全绿并不证明更大 `max_tokens` 不会触发 HTTP 400 `max_tokens` 超限。
- 限流冷却与熔断同轮重叠时不白睡：
  - 当某轮同时出现 `HTTP 429` 限流冷却需求与「不可重试全熔断 / 请求致命熔断即将导致 `request_error_paused`」时，跳过 `time.sleep` 限流冷却直接收尾退出；不改变各暂停状态的优先级、`global_paused_reason` 文案及 `rate_limit_stalls` 计数语义。


## 批次 W 补充：记录审计器 --json 防覆盖与预检/槽位口径自洽

- `tools/check_expansion_records.py` CLI `--json` 防覆盖与写盘保护（与合并器、批量执行器、预检 CLI 口径一致）：
  - 在跑校验前先检查 `--json` 路径，拒绝覆盖 `--manifest`、`--preflight`、任何 `<case>.record.json`（含记录目录下未列名的 `*.record.json`）、staged 断言集文件与 `source_candidates` 候选档案；拒绝指向已存在目录或写入 `cases/` 目录内。
  - 路径非法或落盘 `OSError`/`ValueError` 时打印 `[FAIL] ...` 到 stderr 并返回退出码 `1`（该脚本约定 `0` 通过、`1` 校验/写入失败、`2` 参数解析错误），不再抛裸 traceback 破坏旧报告。
- `verify_preflight` 入参防真空通过与字段类型自洽：
  - `expected_reviewers` 必须是非空、无重复、元素为非空白字符串的列表（空列表 + 空 `results` 不再真空判 PASS；`None`/字符串/字典/不可哈希元素等非法入参只报错不抛 `TypeError`）。
  - `expected_base_urls` 若指定必须是 `dict`，且覆盖每个 `expected_reviewers` 的非空字符串 `base_url`，防止传部分字典或非 `dict` 静默跳过端点绑定校验；条目 `ok` 字段必须是布尔值。
  - 批次 V 新增的 `timeout`/`max_tokens` 字段若存在则强校验（有限正数 `timeout`、正整数 `max_tokens`），旧版无该字段归档继续兼容通过。
- `verify_manifest` 严格整数类型：`schema` 与 `summary` 计数字段必须用 `type(x) is int` 校验，拦截 Python 中 `True == 1` 导致的布尔值冒充 `1` 及 `1.0` 冒充整数。
- `run_stage4_batches._slot_counts` 槽位口径与 `verify_records` 完全对齐：
  - 同一 `(assertion_id, reviewer)` 出现多条记录时计入 `failed` 而非字典覆盖后仍计 `ok`，保证 `ok` 数与 `verify_records` 的 `ok_calls` 相等；
  - `study["items"]` 中 `id` 非字符串时不经 `str()` 强转混入合法槽位（按 `missing` 处理）。


## 批次 X 补充：推理模型思维链（<think>）剥离与代码围栏解析加固

- 新增共享纯函数 `assertboard.llm.provider.strip_think_blocks`（同步从 `assertboard.llm` 导出）：线性深度计数扫描剥离 `<think>` / `<thinking>` 标签块（兼容大小写、属性、多块与嵌套），丢弃未闭合 `<think>` 起的全部尾部草稿，移除孤立闭合标签；不含思维链标签的正常文本原样返回 `strip()`。
- 思维链防护接入四条模型输出解析/预检路径（防止未开启 reasoning-parser 的中转网关或把思维链混进 `content` 的模型污染结论）：
  - `crosscheck.parse_review`（盲审交叉验证）：先剥离思维链再剥离围栏与解析 JSON，杜绝思维链内草稿 `{"verdict": ...}` 覆盖正文最终结论；剥离后为空抛 `ReviewParseError`（信息保留「响应为空」前缀，按失败进 `incomplete` 而不误判同意）。
  - `baseline.parse_findings`（单模型自查基线）：先剥离思维链再解析 JSON，杜绝思考草稿假缺陷计入检出率；剥离后为空抛 `BaselineParseError`。
  - `generate.extract_json`（意图转断言生成）：先剥离思维链再扫描 Markdown 围栏与 JSON 对象，防止命中思维链内的 schema 示例对象。
  - `preflight.probe_reviewers`（API 连通性预检）：`reply_matches_probe` 改为在剥离思维链后的可见正文上做词边界匹配（独立单词 `ok`，不再因含 `token`/`broken` 子串而误报 `True`）；普通非 OK 可见文本仍保持 `ok=True` 连通通过契约，但仅含 `<think>` 思维链（或未闭合思维链截断）而无可见正文时判预检失败。
- `crosscheck.py` 与 `baseline.py` 的 `_strip_fence` 同步加固：支持 `结论：```json` 这类散文与起始代码围栏同行写法，避免漏识别开栏而把末尾闭合围栏误当开栏返回空串。

## 5. 法定人数参数 `--min-reviewers` 与首次正式执行记录（2026-12-27）

### 5.1 `--min-reviewers` 语义（默认严格模式不变）

- `tools/check_expansion_records.py` 与 `tools/merge_expansion_candidates.py` 新增可选参数 `--min-reviewers N`（函数参数 `min_reviewers: int | None = None`）。
- **不传该参数（默认）**：行为与此前完全一致，要求 manifest 全部复核员对每条候选均 `ok=true` 且无欠账矛盾复核；报告 `all_complete` 为严格全员完成口径。
- **显式传入 `N`（须满足 `3 <= N <= len(manifest.reviewers)`，拒绝布尔/字符串/非整数）**：每条候选至少 `N` 位复核员通过全部槽位体检（含 `review_call_defect_reason`、矛盾复核已结清）。仍未达标时照常报全部失败槽位错误；达标时目标 `ok=true`，但：
  - `summary.all_complete` **仍只表示严格全员完成**（未全员 ok 时保持 `False`，绝不因法定人数通过而伪报全齐）；
  - 新增 `summary.quorum_satisfied`（法定人数是否整体满足）与 `summary.min_reviewers`；
  - 每个目标新增 `non_quorum_slots` 数组，逐条列出未计入法定人数的失败/缺失槽位及原始报错，不静默丢弃失败证据。
- 所有哈希、规格指纹、`reviewed_ids`、`assertion_file`、摘要指纹（`--verify-digest`）、`summary` 计数自洽、`attempts`/`reused` 与 `real_model_calls` 一致性检查在两种模式下完全一致，不因法定人数而豁免。

### 5.2 2026-12-27 首次正式执行结果（已并入并覆盖 144/144）

- 预检：5 厂商首次 `--max-tokens 8192 --timeout 60` 预检有 2 家网关超时，按手册批量量级 `--timeout 120` 复测 **5/5 READY**，原样归档于 `docs/crosscheck-runs/preflight-2026-12-27.json`。
- 分批执行：`run_stage4_batches.py` 默认开启矛盾复核。执行中 22:39–22:41 本地代理出现全链路 SSL EOF / Tunnel 502 瞬断，部分批次触发多轮自动重试；网络恢复后以 `--resume` 仅补未完成槽位完成（历史轮文件保留在 `.verify/`）。随后 `zeoapi/gpt-6.2-astra` 因账户预扣余额不足返回 HTTP 403 `insufficient_user_quota`（剩余约 ¥0.092，4096 `max_tokens` 预扣仍需约 ¥0.123），未继续无效刷请求。
- 最终结果（`docs/crosscheck-runs/expansion-2026-12-27/`，共 14 份 `.record.json`）：`ok_calls=351/375`。其中 `deepseek/deepseek-chat`、`minimax/minimax-m4`、`moonshot/kimi-k3`、`gemini/gemini-4-neon` 各 **75/75** 成功；`zeoapi/gpt-6.2-astra` **51/75** 成功、24 槽位如实记失败。严格全员模式审计返回 `exit=1`（24 条错误全部指向 zeoapi 未完成槽位）。
- 审计与并入（显式法定人数 4 家，且 `--verify-digest` 全过）：以下两条命令中的 `.verify/crosscheck-stage` 为执行当机的本地暂存目录（未入库；staged 断言文件内的 `project` 为本机绝对路径，`assertions_sha256` 与该序列化字节绑定）。在本机执行现场可直接复跑；在新克隆仓库或其他机器上核验归档盲审覆盖请运行跨机器只读门禁 `python tools/build_crosscheck_coverage.py --check` 与 `python tools/check_crosscheck_expansion.py --check`（均已通过）。

```bash
python tools/check_expansion_records.py   --manifest .verify/crosscheck-stage/manifest.json   --records-dir docs/crosscheck-runs/expansion-2026-12-27   --preflight docs/crosscheck-runs/preflight-2026-12-27.json   --verify-digest --min-reviewers 4   --json .verify/expansion-quorum4-report.json

python tools/merge_expansion_candidates.py   --manifest .verify/crosscheck-stage/manifest.json   --records-dir docs/crosscheck-runs/expansion-2026-12-27   --preflight docs/crosscheck-runs/preflight-2026-12-27.json   --verify-digest --min-reviewers 4 --dry-run
```

- 并入结果：75 条候选全部并入 14 个案例的 `assertions.json`（引擎复跑全部 PASS，既有断言零漂移）；覆盖矩阵 `covered` 达 **144/144**（94 类 5 厂商、24 类 4 厂商、26 类 3 厂商），`partial=missing=no_local_case=0`。若日后补足 zeoapi 余额，可对同一 staged 目录原命令重跑 `run_stage4_batches.py`（不传 `--min-reviewers`）并 `--resume` 补齐剩余槽位后再做严格 5/5 复核。

## 6. 运行时事实摘要增强、安装孔漏洞修复与复测（2026-12-28，v0.9.283）

1. **根因复盘**：第七轮 5 厂商盲审中 `X-MH-1`、`X-UP-6` 出现全票 FAIL，`X-BREATH-3/4/5` 等 8 条出现全票 UNVERIFIABLE。核查确认：
   - `X-MH-1` 同时暴露了真实案例坐标错误（H2 在板外 61 mm）与评估器缺少板内包含判定的假 PASS 漏洞，盲审「模型与引擎不一致升级人工」机制发挥了对引擎查漏的作用；
   - `X-UP-*` 等 UNVERIFIABLE / 假 FAIL 源于盲审摘要只扫本地 `export/` 目录，未渲染引擎实际读取的运行时归档（`runtime/evidence.json`、`format-validation.json`），并在摘要末尾固定写明「未提供 ERC / DRC 检查报告」。
2. **工具与引擎改动**：新增 `src/assertboard/evidence/runtime_digest.py`（无运行时归档的案例摘要字节不变）；`eval_pcb_mounting_hole_clearance` 增加 `_point_in_polygon` 判定（中心在板外净距记负并判违规）。
3. **复测结果**：用相同 4 家厂商（DeepSeek、MiniMax、Moonshot、Gemini）对原未全票 PASS 的 24 条候选复测（96/96 槽位成功），模型 PASS 29→76、UNVERIFIABLE 55→16、FAIL 12→4，4/4 全票 PASS 候选 0→10。新记录直接引用仓库内 `cases/<case>/assertions.json`，可用 [`blind-rt-digest-4vendor-2026-12-28/README.md`](crosscheck-runs/blind-rt-digest-4vendor-2026-12-28/README.md) 中的脚本离线重算摘要 sha256。
4. **历史记录 `--verify-digest` 口径说明**：`expansion-2026-12-27/` 的 `digest_sha256` 绑定运行当时的摘要文本版本。摘要升级后用当前代码对其做 `--verify-digest` 会出现预期的摘要指纹不一致；历史记录的槽位计数、哈希自洽与 `--min-reviewers` 审计仍照常有效（不加 `--verify-digest` 即可），切勿为「重算通过」去篡改历史 `digest_sha256` 字段。

