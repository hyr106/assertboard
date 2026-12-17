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