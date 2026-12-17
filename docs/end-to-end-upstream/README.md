# 端到端上游验收 → 修复提案 → 回归 → 增量门禁闭环归档

本目录把已有的上游生成/交接案例 `cases/upstream-rc-filter` 走完下半程，形成一条可复跑的闭环证据链：

```
上游生成工程（既有归档 docs/upstream-agent/）
   → 验收报告 before.json（8 条断言：5 PASS / 3 FAIL）
   → repair 提案（3 条：RC-2、RC-3 可机械修复；RC-8 需人工设计）
   → 在副本上应用 mechanical 提案（RC-2 R1.Value=10k、RC-3 C1.Value=100nF）
   → 回归报告 after.json（8 条断言：7 PASS / 1 FAIL）
   → diff：已修复 2、新引入 0、仍存在 1（RC-8）
   → gate：增量策略 new-fail 通过；全量 any-fail 阻断（RC-8）
```

## 产物

| 文件 | 说明 |
|---|---|
| `before.json` / `before.md` / `before.html` | 修复前验收报告（投板结论 NO_GO，阻断 RC-2/RC-3/RC-8） |
| `repair.json` / `repair.md` | 修复提案与回归结果（3 条提案：2 mechanical + 1 needs_design；退出码 3，因 RC-8 仍需人工设计） |
| `repair-work/repaired/` | 只读原案例的修复副本：仅在导出的 `schematic-netlist.net` 上写入 R1=10k、C1=100nF，并补齐原工程 `project/` 源目录供运行时证据校验 |
| `after.json` / `after.md` / `after.html` | 修复副本复验报告（RC-2/RC-3 转 PASS，RC-8 仍 FAIL；投板结论 NO_GO） |
| `diff.json` / `diff.md` / `diff.sarif` / `diff.junit.xml` | 版本增量对比与 CI 格式输出 |
| `gate-incremental.json` / `gate-incremental.sarif` / `gate-incremental.junit.xml` | `gate --since before.json`（默认 new-fail）结果：通过，退出码 0 |
| `gate-full.json` | `gate after.json --fail-on any-fail` 结果：阻断，退出码 1（RC-8 仍存在） |

## 复现命令

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard run cases/upstream-rc-filter --json docs/end-to-end-upstream/before.json --md docs/end-to-end-upstream/before.md --html docs/end-to-end-upstream/before.html
python -m assertboard repair cases/upstream-rc-filter --regress --work docs/end-to-end-upstream/repair-work --json docs/end-to-end-upstream/repair.json --md docs/end-to-end-upstream/repair.md
Copy-Item cases/upstream-rc-filter/project docs/end-to-end-upstream/repair-work/repaired/project -Recurse
python -m assertboard run docs/end-to-end-upstream/repair-work/repaired --json docs/end-to-end-upstream/after.json --md docs/end-to-end-upstream/after.md --html docs/end-to-end-upstream/after.html
python -m assertboard diff docs/end-to-end-upstream/before.json docs/end-to-end-upstream/after.json --json docs/end-to-end-upstream/diff.json --md docs/end-to-end-upstream/diff.md --sarif docs/end-to-end-upstream/diff.sarif --junit docs/end-to-end-upstream/diff.junit.xml
python -m assertboard gate docs/end-to-end-upstream/after.json --since docs/end-to-end-upstream/before.json --json docs/end-to-end-upstream/gate-incremental.json --sarif docs/end-to-end-upstream/gate-incremental.sarif --junit docs/end-to-end-upstream/gate-incremental.junit.xml
python -m assertboard gate docs/end-to-end-upstream/after.json --fail-on any-fail --json docs/end-to-end-upstream/gate-full.json
```

## 如实标注的边界

- **没有重新走 EDA 客户端写回**：`repair` 的 mechanical 应用只改副本的导出网表属性，不会也不应直接改 `.eprj3`；因此这里的 after 报告证明的是「修复提案 + 回归 + 增量门禁」算法链路，不代表工程源文件已被修改。真正落地仍需在 EDA 里写回并重采运行时证据（`--live-source-api` 路径另见源码与测试）。
- **RC-8（PCB DRC `Import Changes / Netlist Error`）保留为 FAIL**：属 needs_design，引擎不伪造修复；它同时验证了 `gate --fail-on any-fail` 在全量口径下会阻断，而 `--since` 增量口径只拦新增问题、允许存量债务继续跟踪。
- **上游生成阶段的原始证据**仍在 `docs/upstream-agent/` 与 `cases/upstream-rc-filter/`，本目录只做其下游闭环，不改写原始记录。