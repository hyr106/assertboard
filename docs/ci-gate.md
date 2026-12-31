# 版本增量对比与 CI 门禁

AssertBoard 除了单次验收（`assertboard run`）之外，还可以把两次验收报告做**版本增量对比**，并按策略返回 CI 退出码，同时输出 SARIF 2.1.0 与 JUnit XML，便于接入 GitHub Code Scanning、GitLab 等平台。

## 1. 命令

```powershell
# 1) 对当前工程验收，产出报告
python -m assertboard run <case-dir> --json current.json --html current.html --md current.md

# 2) 与基线报告比较（默认 new-fail：只有新引入的 FAIL/ERROR 阻断）
python -m assertboard diff baseline.json current.json --json diff.json --md diff.md --sarif diff.sarif --junit diff.junit.xml

# 3) CI 门禁：有 --since 走增量策略（默认 new-fail），没有 --since 走全量策略（默认 any-fail）
python -m assertboard gate current.json --since baseline.json --sarif gate.sarif --junit gate.junit.xml --json gate.json
python -m assertboard gate current.json --fail-on any-fail
```

退出码：`0` 通过；`1` 门禁阻断（有新增问题或全量策略下存在 FAIL）；`2` 报告无法读取。

### 上游交接与 `watch` 自动增量门禁

`handoff` 与 `watch` 在产出 `report.json` 后会自动对比同断言集的上一版报告，无需手工串联 `diff`/`gate`：

```powershell
# 单次交接：自动发现同级目录中同断言集上一版报告（也可用 --since 显式指定）
python -m assertboard handoff path/to/board.eprj3 --assertions approved.json --out jobs/rev-2
python -m assertboard handoff path/to/board.eprj3 --assertions approved.json --out jobs/rev-2 \
    --since jobs/rev-1/report.json --fail-on new-fail-or-unverifiable

# 监听交给目录：每个 revision 输出到 <out>/<revision.name>，自动与上一版同断言集报告对比
python -m assertboard watch inbox --assertions approved.json --out jobs --fail-on new-fail
```

- 自动基线筛选条件：同父目录下、含 `report.json` 与 `gate.json`、`assertions_sha256` 相同、报告 `case` 相同；优先取字典序小于当前作业的最近一版，否则取候选中最新一版。
- 成功对比时，作业目录额外写出 `diff.json` / `diff.md`，并在 `gate.json` 增加 `incremental` 字段：`available`、`baseline_report`（相对作业目录的 posix 路径）、`baseline_case`、`baseline_generated_at`、`policy`、`rule`、`passed`、`summary`、`new_fail_ids`、`fixed_ids`、`diff_json`、`diff_md`。
- 找不到上一版时 `incremental.available=false`；显式 `--since` 指定的基线损坏会在 `input` 阶段直接 `blocked`（退出码 2），不会调用取证。
- **注意**：`handoff`/`watch` 的 `gate.json` 顶层 `status` 与退出码仍按**全量**报告判定（`rejected`/`needs_review`/`passed`），`incremental.passed` 记录增量策略结论，二者不要混淆。现场两版 `watch` 实测（真实 `lceda-pro`）见 [`docs/end-to-end-handoff-live/`](end-to-end-handoff-live/README.md)。

## 2. 增量桶与策略

`diff` 把断言结果分为：`fixed`（已修复）、`new_fail`（新引入 FAIL/ERROR）、`persisting`（仍存在）、`new_unverifiable`（可判定→不可判定）、`unverifiable_resolved`（不可判定→可判定）、`added`（新增断言）、`removed`（移除断言）。

| `--fail-on` | 阻断条件 | 典型用途 |
|---|---|---|
| `new-fail`（`diff` 默认；`gate --since` 默认） | 只阻断**新引入** FAIL/ERROR | PR 增量门禁：允许存量债务继续跟踪，但禁止新增 |
| `new-fail-or-unverifiable` | 新引入 FAIL/ERROR，或新变为 UNVERIFIABLE | 对证据完整性敏感的发布前检查 |
| `any-fail`（`gate` 无 `--since` 默认） | 报告里存在任意 FAIL/ERROR | 全量发布门禁 |

注意：**UNVERIFIABLE 不计入 FAIL**；它在报告里单独统计，并给出原因码与补齐建议。全量投板结论还会把任何 UNVERIFIABLE 纳入「有条件放行」理由，避免把无法验证当作通过。

## 3. 投板结论（release）

`run --json` 的报告顶层包含 `release` 与 `decidability`：

- `release.decision`：`PASS`（通过）/ `CONDITIONAL`（有条件放行）/ `NO_GO`（不可投板）；
- `blocker` / `major` 级别的 FAIL/ERROR → `NO_GO`；
- 仅 `minor` FAIL/ERROR 或存在任意 UNVERIFIABLE → `CONDITIONAL`；
- 否则 `PASS`。

断言级可通过 `severity` 覆盖默认分级（`blocker` / `major` / `minor` / `info`）。

## 4. SARIF 与 JUnit

- **SARIF 2.1.0**：`diff --sarif` 只输出新引入 FAIL（level=error）与新变为 UNVERIFIABLE（level=warning）；`gate --sarif` 输出当前报告全部 FAIL/UNVERIFIABLE（有 `--since` 时仍按增量）。
- **JUnit XML**：每个断言一个 `testcase`；FAIL/ERROR/新增 UNVERIFIABLE 记 `<failure>`，其余通过；门禁汇总（passed/blocked）写入成对的 `gate_incremental` / `gate_full` 测试用例。

## 5. GitHub Actions 接入

### 5.1 复合 Action（推荐）

仓库根目录的 [`action.yml`](../action.yml) 是可直接 `uses:` 的复合 Action（`AssertBoard Gate`）：
一次调用完成「验收 → 门禁 → Job Summary → 可选 sticky PR 评论 → 步骤输出」，不需要自己拼接命令或捕获 `run` 的退出码。

```yaml
name: AssertBoard Gate
on: [pull_request]

permissions:
  contents: read
  security-events: write   # 仅上传 SARIF 到 Code Scanning 时需要
  pull-requests: write     # 仅 pr-comment 写 PR 评论时需要

jobs:
  assertboard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hyr106/assertboard@v0.15.0
        id: gate
        with:
          case-dir: cases/your-case
          baseline-report: baselines/your-case.json   # 留空则全量门禁（any-fail）
          fail-on: new-fail
          sarif: artifacts/gate.sarif
          junit: artifacts/gate.junit.xml
          gate-json: artifacts/gate.json
          html: artifacts/report.html
          pr-comment: auto   # pull_request 事件下创建/原地更新 sticky 评论；false 可关闭
      - name: Upload SARIF
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: artifacts/gate.sarif
      - name: Upload reports
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: assertboard-results
          path: artifacts/
```

行为要点：

- **退出码只由门禁决定**：`assertboard run` 在有 FAIL/ERROR 时按设计返回 1，Action 只要求它产出报告，再由 `gate` 判定是否阻断。因此 `baseline-report` 增量模式下存量 FAIL 不会误伤 CI，只有新引入问题才阻断；Job Summary 无论放行或阻断都会写出。
- **sticky PR 评论**（`pr-comment`，默认 `auto`）：仅在 `pull_request` / `pull_request_target` 事件、事件里带 PR 编号且提供 `GITHUB_TOKEN` 时触发；用 `<!-- assertboard-gate:sticky -->` 标记定位同一评论并**原地 PATCH 更新**（不会每次推送刷出新评论），不存在则新建。正文给出案例、门禁结论与策略、投板结论、断言汇总、增量统计、阻断项与 UNVERIFIABLE 位号及本次运行链接。评论失败（如 fork PR 只读 token、缺 `pull-requests: write`）只打印警告，**不改变门禁结论与退出码**。
- **步骤输出**：`steps.gate.outputs.release_decision`（`PASS` / `CONDITIONAL` / `NO_GO`）、`gate_exit_code`（0/1/2）、`report`、`gate_json`、`pr_comment`（`created` / `updated` / `skipped` / `failed`）；可在后续步骤作为发布/评审条件。
- **零第三方依赖**：Action 只安装 Python（`python-version` 输入，默认 `3.12`）并调用仓库内 `tools/github_action.py`，验收引擎仍是标准库实现。
- 需要 `lceda-pro` 现场取证的案例在云端 Runner 上应使用归档的 `runtime/evidence.json`（archived 模式）；Action 与本地 `run`/`gate` 的判定完全一致。

| 输入 | 默认 | 说明 |
|---|---|---|
| `case-dir`（必填） | — | 案例目录（含 `assertions.json` 与工程证据） |
| `assertions-file` | 空 | 自定义断言集路径；留空用案例目录内 `assertions.json` |
| `report` | `assertboard-report.json` | 验收报告 JSON 输出路径 |
| `markdown` | 空 | Markdown 报告路径；留空时用临时文件写 Job Summary |
| `html` | 空 | 交互式 HTML 报告输出路径 |
| `baseline-report` | 空 | 基线报告 JSON；填写后走 `gate --since` 增量门禁 |
| `fail-on` | 空 | `new-fail` / `new-fail-or-unverifiable` / `any-fail`；留空时增量默认 `new-fail`、全量默认 `any-fail` |
| `gate-json` | 空 | 门禁结论 JSON 路径；留空为 `<report>.gate.json` |
| `sarif` / `junit` | `assertboard.sarif` / `assertboard.junit.xml` | 置空字符串可不生成 |
| `github-summary` | `true` | 是否把 Markdown 报告写入 `GITHUB_STEP_SUMMARY` |
| `pr-comment` | `auto` | PR 评论策略：`auto` 仅 PR 事件尝试 / `true` 尽力尝试 / `false` 关闭；失败只告警 |
| `python-version` | `3.12` | 运行验收与门禁的 Python 版本（3.9+） |

仓库自身的 [`.github/workflows/action-selftest.yml`](../.github/workflows/action-selftest.yml) 在每次改动
`action.yml` / `tools/github_action.py` / `tests/test_github_action.py` 时实跑三类核心场景（全 PASS 案例放行、含 FAIL 案例阻断、同案例以自身为基线增量放行），并在同仓 `pull_request` 上额外验证 sticky PR 评论的创建/更新。

### 5.2 不使用 Action 时的手动步骤

本仓库的 `.github/workflows/ci.yml` 已包含一个离线门禁冒烟步骤（用 `docs/end-to-end-upstream/` 里的前后报告跑 `gate --since`，退出码必须为 0）。接入真实工程时可以这样写：

```yaml
name: AssertBoard Gate
on: [pull_request]
jobs:
  assertboard:
    runs-on: ubuntu-latest
    env:
      PYTHONPATH: src
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Run acceptance
        run: python -m assertboard run cases/your-case --json current.json --html current.html
      - name: Fetch baseline report (artifact / previous tag / repo file)
        run: cp baselines/your-case.json baseline.json
      - name: Gate (incremental)
        run: |
          python -m assertboard gate current.json --since baseline.json \
            --json gate.json --sarif gate.sarif --junit gate.junit.xml
      - name: Upload SARIF
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: gate.sarif
      - name: Upload JUnit / HTML
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: assertboard-results
          path: |
            gate.json
            gate.junit.xml
            current.html
```

> 离线仓库测试不需要嘉立创 EDA 客户端；依赖运行时取证的案例在 CI 中应使用归档 `runtime/evidence.json`（`run` 的 archived 模式），或只跑离线可判定的断言子集。

## 6. 可复用工作流（`workflow_call`）

[`.github/workflows/reusable-gate.yml`](../.github/workflows/reusable-gate.yml) 把「检出 → 验收与门禁 →
产物上传」封装成可复用工作流，其它仓库直接 `uses:` 即可（固定到发布 tag，避免上游变更影响调用方）：

```yaml
name: Board gate

on: [pull_request]

permissions:
  contents: read
  pull-requests: write   # 仅 pr-comment 写 sticky 评论时需要

jobs:
  assertboard:
    uses: hyr106/assertboard/.github/workflows/reusable-gate.yml@v0.15.0
    with:
      case-dir: cases/your-case
      baseline-report: baselines/your-case.json
      fail-on: new-fail
      pr-comment: auto

  publish-decision:
    needs: assertboard
    runs-on: ubuntu-latest
    steps:
      - env:
          DECISION: ${{ needs.assertboard.outputs.release_decision }}
          CODE: ${{ needs.assertboard.outputs.gate_exit_code }}
        run: echo "release=$DECISION gate_exit_code=$CODE"
```

- 输入：`case-dir`（必填）、`assertions-file`、`baseline-report`、`fail-on`、`pr-comment`、
  `report-path`、`gate-json`、`sarif`、`junit`、`artifact-name`、`python-version`；
- 输出：`release_decision`（`PASS` / `CONDITIONAL` / `NO_GO`）、`gate_exit_code`（0/1/2）、
  `pr_comment`（`created` / `updated` / `skipped` / `failed`）；
- 无论放行或阻断，产物（报告 JSON / 门禁 JSON / SARIF / JUnit）都以 `if: always()` 上传；
- 本仓库的 `.github/workflows/action-selftest.yml` 内置了 `reusable-workflow-case` 与
  `verify-reusable-outputs`，在真实 Runner 上验证复用链路与 outputs 回传。

## 7. pre-commit 钩子

仓库根目录的 [`.pre-commit-hooks.yaml`](../.pre-commit-hooks.yaml) 声明了 `assertboard-gate`
钩子（`language: system`，入口 `tools/pre_commit_hook.py`，只读、零第三方依赖）：

```yaml
# 目标仓库的 .pre-commit-config.yaml
repos:
  - repo: https://github.com/hyr106/assertboard
    rev: v0.15.0
    hooks:
      - id: assertboard-gate
        # 只检查指定案例；带存量 FAIL 的案例用 baseline 走增量门禁
        args: [--case-dir, cases/your-case, --baseline, baselines/your-case.json]
```

```bash
# 手工运行等价命令
python tools/pre_commit_hook.py --case-dir cases/crystal-guard-min
python tools/pre_commit_hook.py --case-dir cases/breath-led --baseline tmp/breath-baseline.json
# 也可传文件路径（pre-commit 的行为）：从变更文件向上查找含 assertions.json 的案例目录
python tools/pre_commit_hook.py cases/breath-led/assertions.json
```

- 不给 `--case-dir` 时由变更文件反查案例目录；同一案例多个变更文件只检查一次；未触及任何案例则跳过（退出码 0）；
- 未给 `--baseline` 默认 `any-fail`；给了 `--baseline` 默认 `new-fail`；`--fail-on` 可覆盖；
- 退出码：0 通过/跳过，1 被门禁阻断（列出前 5 个阻断项），2 参数/路径/基线错误；
- `--assertions` 可换用另一份断言集（仅单案例时可用）。钩子不修改案例目录，源目录哈希由测试校验。

## 8. MCP 的对比 / 门禁 / 建议 / 覆盖率 / 自检工具

`mcp/assertboard_mcp.py` 在既有 8 个只读工具之外新增 5 个（共 13 个），全部不写文件、不调用模型：

| 工具 | 作用 | 与 CLI 的关系 |
|---|---|---|
| `diff_reports` | 对比新旧两份报告：已修复 / 新引入 / 仍存在 / 新 UNVERIFIABLE / 新增与移除，附增量门禁结论 | 等价 `assertboard diff old.json new.json --json`（CLI 另支持 `--html` 交互式增量报告） |
| `gate_report` | 单报告全量门禁或带 `since_report` 的增量门禁 | 等价 `assertboard gate report.json [--since old.json]`（CLI 另支持 `--html` 门禁报告，不写 SARIF/JUnit） |
| `suggest_assertions` | 按案例网表推荐 6 个领域模板包的候选断言 | 等价 `assertboard suggest <case-dir> --json` |
| `check_intent_coverage` | 评测 `intent.md` 章节/表格细项覆盖率与来源可追溯率，附 `suggested_kinds` 参考 | 等价 `assertboard intent-coverage <case-dir> --json` |
| `check_environment` | 环境与就绪度自检（默认离线 `check_eda=false`，绝不泄露 API 密钥值） | 等价 `assertboard doctor --no-eda --json` |

返回体中 `gate_exit_code_would_be` 给出与 CLI 一致的退出语义（0 放行 / 1 阻断）；空结果报告按
门禁规则拒绝放行（`passed=false`），畸形报告以 `isError` 返回可读原因。

## 9. 从 GitHub Release 安装 wheel（无需 PyPI）

每次推送 `v*` 标签，[`.github/workflows/release.yml`](../../.github/workflows/release.yml) 会自动构建
`sdist`（`.tar.gz`）与 `wheel`（`.whl`），在全新 venv 且脱离仓库目录的环境安装冒烟通过后，作为附件
上传到对应 GitHub Release。发布包零第三方运行期依赖，可直接用 `pip` 从 Release 下载地址安装：

```bash
# 无需 clone 仓库、无需从 PyPI 安装（把版本号替换为已发布标签）
python -m pip install https://github.com/hyr106/assertboard/releases/download/v0.15.0/assertboard-0.15.0-py3-none-any.whl
assertboard --help
assertboard supply --lcsc C25804 --fetch --json supply-snapshot.json
```

说明：`wheel` 包含完整的 `assertboard` Python 包与 `assertboard` 命令行入口（含 `datasheet` / `spice` /
`supply` / `run` / `gate` 等全部子命令）。`mcp/` 与 `skill/` 仍建议从仓库检出目录使用；单独拷出其中的脚本时，
只要当前 Python 环境已安装 `assertboard` 包，脚本会自动改用已安装的包，不再依赖旁边的 `src/` 目录。
