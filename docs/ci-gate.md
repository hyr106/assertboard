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

## 5. GitHub Actions 示例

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