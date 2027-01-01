"""文档数字自动化校验（tools/sync_doc_numbers.py）的回归测试。

锁住四件事：
1. 仓库里的 `docs/baselines/current.json` 与实算一致，README 基线块与当前状态文档数字一致；
2. 文档里残留过期数字（例如旧的「946 项全绿」、README 验收表的旧回归数、旧提交检查项数、
   旧格式校验测试数）必须被检出失败，不能静默通过；
3. README 基线块可被 sync 正确替换；
4. 基线文件包含格式校验测试数与提交检查项数；
5. README「案例 1 预期结果」示例块与现行 `run cases/breath-led` 实跑输出一致，不得过期；
6. README `tests/` 测试树项数与 `tests/` 实际 `def test_` 计数一致，且全仓 `def test_` 总数等于基线测试数；
7. README / docs / cases / skill 里所有 `python -m assertboard ...` 命令示例都能被现行 argparse 解析器接受，`python tools/*.py ...` 示例的选项均被对应脚本 `--help` 接受；
8. `skill/assertboard/SKILL.md` 标题的断言类数与可运行案例数与基线一致；
9. 5 个现行缺陷注入归档与 `docs/assertion-quality/current/result.json` 保留现行 CLI 字段（`unverifiable_expected` / `baseline_errors`）且计数一致，历史快照目录（defect-injection-case4 / assertion-quality / runtime-evidence）不被 live 文档的复跑命令覆盖；
10. 历史归档 `docs/defect-injection-case4/coverage.md` 保留历史注记且复现命令输出到 `tmp/`（不写回自身），`tools/gen_case4_coverage.py` 默认拒绝覆盖该归档（实跑 rc=2、哈希不变）；两个历史实验脚本（exp_runtime_evidence / gen_case4_coverage）的用法 docstring 也必须指向 `tmp/` 复跑输出；
11. 现行单模型自查基线归档 `docs/baselines/single-model/{result.json,report.md}` 与当前 `--rescore` 离线重算输出逐字段/逐行一致（含 `control_defect_id` / 保守口径汇总字段），核心分值 10/13 与 12/13 不变；
12. 现行官方四层板验收归档 `docs/official-4layer/{result.json,report.md}` 与当前 CLI 从归档证据重算的输出一致（除 `generated_at` 外逐字段、报告除生成时间行外逐行），判定保持 21 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE、退出码 1，且含 `decidability` / `release` / `runtime_provenance` / `severity` 字段与「投板结论」「运行时取证来源」章节；
13. `docs/board-checks.md` 文末对官方四层板的转述必须区分 2026-12-09 时点（18/2/1）与 2026-12-16 改判后的现行基线（17/2/2），不得只留旧口径；
14. 盲评包模板 `docs/baselines/manual-pack/` 与当前 `manual_baseline_pack.py prepare` 输出逐文件一致（README 含 `reviewed: true` 协议、摘要为现行格式且 PCB 标题唯一，`manual-pack-key.json` 映射一致），仍为 0 份填写（空包 score 拒绝出分）；
15. 修复归档 `docs/repair/{result.json,report.md,exp-bom-sync.json}` 与当前 `assertboard repair --regress`（退出码 3）及 `exp_repair_with_bom_sync.py --out` 重算一致，提案 9 条 / 应用 3 条、新增违反 B1-15c/B1-27、回归未通过等核心结论不变；
16. 去耦距离实验归档 `docs/decoupling-distance/{result.json,report.md}` 与当前 `exp_decoupling_distance.py` 重算一致（阈值 5/15mm 翻转结论不变）；
17. 文档化工具脚本（manual_baseline_pack / exp_decoupling_distance / exp_runtime_evidence / exp_repair_with_bom_sync / gen_case4_coverage）的输出写出统一走 `tools/_atomic_io.write_text_atomic`（失败保留旧文件并清理临时文件）。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import re
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def _load_tool():
    path = os.path.join(ROOT, "tools", "sync_doc_numbers.py")
    spec = importlib.util.spec_from_file_location("sync_doc_numbers", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestDocNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_tool()

    def test_repository_baseline_is_current(self):
        computed, checks = self.mod.check_all(ROOT)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"文档数字校验未通过: {failed}")
        self.assertEqual(computed["kinds"], 144)

        # 批次 BS：README「案例 1 预期结果」示例块必须与现行 CLI 实跑输出一致（只忽略随运行时刻变化的「生成时间」行）
        from assertboard import cli

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["run", os.path.join(ROOT, "cases", "breath-led")])
        self.assertEqual(code, 1)
        actual = "\n".join(
            ln for ln in buf.getvalue().splitlines() if not ln.startswith("生成时间: ")
        ).rstrip("\n")
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        start = readme.index("### 案例 1 预期结果")
        fence = readme.index("```", start)
        body_start = readme.index("\n", fence) + 1
        body_end = readme.index("```", body_start)
        documented = readme[body_start:body_end].rstrip("\n")
        self.assertEqual(documented, actual, "README 案例 1 预期结果代码块与现行 CLI 输出不一致")

        # 批次 BT：README 测试树项数、quickstart 测试数与 tests/ 静态 def test_ 计数、基线一致
        counts = {}
        for fn in sorted(os.listdir(os.path.join(ROOT, "tests"))):
            if fn.startswith("test_") and fn.endswith(".py"):
                with open(os.path.join(ROOT, "tests", fn), encoding="utf-8") as f:
                    counts[fn] = len(re.findall(r"^\s+def test_", f.read(), re.M))
        self.assertEqual(
            sum(counts.values()),
            computed["tests"],
            f"tests/ 静态 def test_ 总数 {sum(counts.values())} 与基线 {computed['tests']} 不一致",
        )
        tree_counts = {}
        for line in readme.splitlines():
            m = re.match(r"^[│├└─\s]*(test_[a-z0-9_]+\.py)\s", line)
            if not m:
                continue
            nm = re.search(r"（(\d+)\s*项", line)
            self.assertIsNotNone(nm, f"README 测试树条目缺少项数: {line.strip()}")
            tree_counts[m.group(1)] = int(nm.group(1))
        self.assertGreaterEqual(len(tree_counts), 21)
        self.assertEqual(
            tree_counts,
            {k: counts[k] for k in tree_counts},
            "README 测试树项数与 tests/ 实际 def test_ 计数不一致",
        )
        # 快速入门指向自动生成的唯一计数，避免在命令注释中维护第二份数字。
        self.assertIn(
            "# 运行测试套件（零依赖，当前数量见现行基线）\n"
            "PYTHONPATH=src python -m unittest discover -s tests -v", readme,
        )
        self.assertIn(
            f"| {computed['kinds']} 类 | {computed['tests']} 项 | {len(computed['cases'])} 个 |",
            readme.split("<!-- ASSERTBOARD:BASELINE:BEGIN -->", 1)[1].split(
                "<!-- ASSERTBOARD:BASELINE:END -->", 1
            )[0],
        )

        # 批次 BV：SKILL.md 标题的断言类数与可运行案例数必须与基线一致
        with open(os.path.join(ROOT, "skill", "assertboard", "SKILL.md"), encoding="utf-8") as f:
            skill_text = f.read()
        skill_m = re.search(r"^# AssertBoard — 断言式板级验收（(\d+) 类断言 · (\d+) 个可运行案例）$", skill_text, re.M)
        self.assertIsNotNone(skill_m, "SKILL.md 标题缺少断言类数/可运行案例数")
        self.assertEqual(int(skill_m.group(1)), computed["kinds"])
        self.assertEqual(int(skill_m.group(2)), len(computed["cases"]))

        # 批次 BT：全仓 Markdown 的 assertboard CLI 示例必须能被现行 argparse 解析
        self._assert_documented_cli_examples_parse()

        # 批次 BW：现行缺陷注入归档字段与历史快照保护
        self._assert_historical_snapshots_preserved()

        # 批次 BZ：全仓 Markdown 的 tools/*.py 命令示例选项必须被对应脚本接受
        self._assert_documented_tool_examples_parse()

    def _assert_historical_snapshots_preserved(self):
        import json

        # 批次 BW：5 个现行缺陷注入归档必须与现行 inject 输出同行（含 unverifiable_expected），计数为零漏检零误报
        current = {
            "docs/defect-injection/result.json": 13,
            "docs/defect-injection-case3/result.json": 6,
            "docs/defect-injection-6layer/result.json": 8,
            "docs/defect-injection-8layer/result.json": 10,
            "docs/defect-injection-i2c-address/result.json": 1,
        }
        for rel, injected in current.items():
            with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as f:
                data = json.load(f)
            s = data.get("summary", {})
            self.assertEqual(s.get("injected"), injected, f"{rel} 注入缺陷数与预期不符")
            self.assertEqual(s.get("detected"), injected, f"{rel} 检出数异常")
            self.assertEqual(s.get("expected_hit"), injected, f"{rel} 预期断言命中数异常")
            self.assertEqual(s.get("undetected"), [], f"{rel} 存在未检出缺陷")
            self.assertEqual(s.get("missed"), [], f"{rel} 存在未命中的预期断言")
            self.assertEqual(s.get("false_alarm_in_control"), [], f"{rel} 对照组存在误报")
            for row in data.get("results", []):
                self.assertIn(
                    "unverifiable_expected",
                    row,
                    f"{rel} 归档缺少 inject 现行字段 unverifiable_expected（需按现行 CLI 刷新）",
                )

        # 批次 BX：现行规格质量对照归档必须与现行 quality 输出同行（含 baseline_errors），四套断言集计数与检出保持
        with open(os.path.join(ROOT, "docs", "assertion-quality", "current", "result.json"), encoding="utf-8") as f:
            current_quality = json.load(f)
        expected_quality = {
            "手写断言集": (53, 13),
            "deepseek-flash": (32, 8),
            "gpt-6.2-astra": (31, 8),
            "gpt-6.2-sol": (30, 8),
        }
        qrows = current_quality.get("results", [])
        self.assertEqual({q.get("name") for q in qrows}, set(expected_quality), "质量对照归档断言集名称不符")
        for q in qrows:
            count, detected = expected_quality[q["name"]]
            self.assertEqual(q.get("assertion_count"), count, f"{q.get('name')} 断言数不符")
            self.assertEqual(len(q.get("detected", [])), detected, f"{q.get('name')} 检出数不符")
            self.assertIn(
                "baseline_errors",
                q,
                "docs/assertion-quality/current/result.json 缺少 quality 现行字段 baseline_errors（需按 current/README.md 复跑刷新）",
            )

        # 批次 BW：历史快照必须保留，且 README / SKILL.md 的复跑命令不得写回历史快照目录
        with open(os.path.join(ROOT, "docs", "defect-injection-case4", "result.json"), encoding="utf-8") as f:
            case4 = json.load(f)
        self.assertEqual(case4.get("summary", {}).get("injected"), 26, "case4 应保留 F01–F26 原始归档")
        with open(os.path.join(ROOT, "docs", "defect-injection-case4", "coverage.md"), encoding="utf-8") as f:
            case4_coverage = f.read()
        self.assertIn("历史归档，保留原样不重算", case4_coverage, "case4 覆盖分析缺少历史归档注记")
        self.assertNotIn(
            "--json docs/defect-injection-case4/result.json",
            case4_coverage,
            "case4 覆盖分析复现命令仍写回历史快照自身",
        )
        self.assertIn("--study-dir tmp/defect-injection-case4", case4_coverage, "case4 覆盖分析复现命令缺少 tmp study-dir")

        # 批次 CB：历史实验脚本的用法 docstring 不得再把复跑输出指向历史快照；gen_case4_coverage 默认必须拒绝覆盖
        tool_doc_expectations = {
            "tools/exp_runtime_evidence.py": (
                "--json tmp/runtime-evidence/breath-led.json",
                "--json docs/runtime-evidence/",
            ),
            "tools/gen_case4_coverage.py": (
                "--study-dir tmp/defect-injection-case4",
                "写出 docs/defect-injection-case4/coverage.md",
            ),
        }
        import ast

        for rel, (must, banned) in tool_doc_expectations.items():
            with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as f:
                tool_text = f.read()
            tool_doc = ast.get_docstring(ast.parse(tool_text)) or ""
            self.assertIn(must, tool_doc, f"{rel} 用法 docstring 未指向 tmp/ 复跑输出")
            self.assertNotIn(banned, tool_doc, f"{rel} 用法 docstring 仍引导覆盖历史快照")

        import hashlib
        import subprocess
        import sys

        cov_path = os.path.join(ROOT, "docs", "defect-injection-case4", "coverage.md")
        with open(cov_path, "rb") as f:
            before_hash = hashlib.sha256(f.read()).hexdigest()
        env = dict(os.environ)
        env["PYTHONPATH"] = os.path.join(ROOT, "src") + os.pathsep + os.path.join(ROOT, "tools")
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "gen_case4_coverage.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.assertEqual(proc.returncode, 2, f"gen_case4_coverage.py 默认调用应拒绝覆盖历史归档（rc=2），实际 {proc.returncode}")
        self.assertIn("历史归档", (proc.stdout or "") + (proc.stderr or ""), "gen_case4_coverage.py 默认拒绝时缺少历史归档说明")
        with open(cov_path, "rb") as f:
            after_hash = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(before_hash, after_hash, "gen_case4_coverage.py 默认调用改动了历史 coverage.md")

        # 批次 CC：docs/baselines/single-model 是现行单模型自查基线归档，必须与当前 --rescore 离线重算输出一致
        import shutil

        baseline_dir = os.path.join(ROOT, "docs", "baselines", "single-model")
        with open(os.path.join(baseline_dir, "result.json"), encoding="utf-8") as f:
            baseline_archived = json.load(f)
        self.assertIs(baseline_archived.get("rescored"), True, "single-model 归档应为 --rescore 重算结果")
        self.assertEqual(baseline_archived.get("control_defect_id"), "D00", "single-model 归档缺少 control_defect_id")
        baseline_summary = baseline_archived.get("summary", {})
        self.assertEqual(baseline_summary.get("variant_errors"), [], "single-model 归档变体构建失败列表异常")
        self.assertIn("保守口径", str(baseline_summary.get("detection_rate_policy", "")), "single-model 归档缺少保守口径说明")
        expected_baseline = {
            "deepseek/deepseek-chat": (10, ["D08", "D10", "D11"], 0, 3),
            "zeoapi/gpt-6.2-astra": (12, ["D08"], 0, 5),
        }
        baseline_models = baseline_summary.get("per_model", {})
        self.assertEqual(set(baseline_models), set(expected_baseline), "single-model 归档模型集合不符")
        for name, (detected, missed, control_fp, control_recall) in expected_baseline.items():
            slot = baseline_models[name]
            self.assertEqual(len(slot.get("detected", [])), detected, f"{name} 检出数不符")
            self.assertEqual(slot.get("missed"), missed, f"{name} 漏检列表不符")
            self.assertEqual(slot.get("control_false_positives"), control_fp, f"{name} 对照组误报不符")
            self.assertEqual(slot.get("control_known_real_recall"), control_recall, f"{name} 对照组命中不符")
            self.assertEqual(slot.get("skipped"), [], f"{name} 归档缺少/异常 skipped 字段")
            self.assertEqual(slot.get("not_evaluated"), [], f"{name} 归档缺少/异常 not_evaluated 字段")
        with open(os.path.join(baseline_dir, "report.md"), encoding="utf-8") as f:
            baseline_report = f.read()
        self.assertIn(
            "| 模型 | 检出 | 漏检 | 未成功评估 | 跳过 | 检出率（保守口径） | 对照组误报 | 对照组命中已知真实违反 | 失败调用 |",
            baseline_report,
            "single-model report.md 汇总表缺少保守口径列（需按当前 --rescore 输出刷新）",
        )
        self.assertIn("保守口径：检出率分母为签名声明的全部注入缺陷数", baseline_report, "single-model report.md 缺少保守口径脚注")
        self.assertIn("`rescored=true`", baseline_report, "single-model report.md 缺少重算声明")
        with tempfile.TemporaryDirectory() as td:
            shutil.copyfile(
                os.path.join(baseline_dir, "result.json"), os.path.join(td, "result.json")
            )
            proc_baseline = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "tools", "exp_baseline_single_model.py"),
                    "--rescore",
                    "--case",
                    "cases/breath-led",
                    "--signatures",
                    "docs/baselines/signatures-breath-led.json",
                    "--out",
                    td,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_baseline.returncode,
                0,
                f"single-model --rescore 复算失败: rc={proc_baseline.returncode}，{(proc_baseline.stderr or proc_baseline.stdout or '')[-300:]}",
            )
            with open(os.path.join(td, "result.json"), encoding="utf-8") as f:
                baseline_rescored = json.load(f)
            self.assertEqual(
                baseline_rescored,
                baseline_archived,
                "docs/baselines/single-model/result.json 与当前 --rescore 输出不一致（需按 docs/baselines/README.md 重算刷新）",
            )
            with open(os.path.join(td, "report.md"), encoding="utf-8") as f:
                rescored_report = f.read()
            self.assertEqual(
                rescored_report.replace("\r\n", "\n"),
                baseline_report.replace("\r\n", "\n"),
                "docs/baselines/single-model/report.md 与当前 --rescore 输出不一致（需重算刷新）",
            )

        # 批次 CF：盲评包模板必须与当前 manual_baseline_pack.py prepare 输出逐文件一致（固定种子映射不变）
        pack_archived = os.path.join(ROOT, "docs", "baselines", "manual-pack")
        with open(os.path.join(pack_archived, "README.md"), encoding="utf-8") as f:
            pack_readme = f.read()
        self.assertIn(
            '"reviewed": true',
            pack_readme,
            "manual-pack/README.md 仍是旧版空白表单说明，缺少 reviewed=true 声明协议（需重生成盲评包模板）",
        )
        with open(os.path.join(pack_archived, "V01", "digest.md"), encoding="utf-8") as f:
            pack_digest = f.read()
        self.assertIn("- PCB 解析统计: 总行 ", pack_digest, "manual-pack 摘要缺少现行 PCB 解析统计行")
        self.assertEqual(pack_digest.count("## 4. PCB（"), 1, "manual-pack 摘要中 PCB 章节标题重复")

        def _tree_bytes(root_dir):
            tree = {}
            for dp, _dn, fnames in os.walk(root_dir):
                for fn in fnames:
                    full = os.path.join(dp, fn)
                    with open(full, "rb") as fh:
                        raw = fh.read()
                    tree[os.path.relpath(full, root_dir).replace(os.sep, "/")] = raw.replace(b"\r\n", b"\n")
            return tree

        with tempfile.TemporaryDirectory() as td:
            fresh_pack = os.path.join(td, "pack")
            proc_pack = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "tools", "manual_baseline_pack.py"),
                    "prepare",
                    "--case",
                    "cases/breath-led",
                    "--signatures",
                    "docs/baselines/signatures-breath-led.json",
                    "--out",
                    fresh_pack,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_pack.returncode,
                0,
                f"manual_baseline_pack.py prepare 复算失败: rc={proc_pack.returncode}，{(proc_pack.stderr or proc_pack.stdout or '')[-300:]}",
            )
            self.assertEqual(
                _tree_bytes(fresh_pack),
                _tree_bytes(pack_archived),
                "docs/baselines/manual-pack 与当前 prepare 输出不一致（需按 docs/baselines/README.md 重生成模板）",
            )
            with open(os.path.join(td, "pack-key.json"), "rb") as fh:
                fresh_key = fh.read().replace(b"\r\n", b"\n")
            with open(os.path.join(ROOT, "docs", "baselines", "manual-pack-key.json"), "rb") as fh:
                archived_key = fh.read().replace(b"\r\n", b"\n")
            self.assertEqual(fresh_key, archived_key, "manual-pack-key.json 映射与当前 prepare 输出不一致")

        # 批次 CD：docs/official-4layer 是现行官方四层板验收归档，必须与当前 CLI 从归档证据重算的输出一致（generated_at 例外）
        official_dir = os.path.join(ROOT, "docs", "official-4layer")
        with open(os.path.join(official_dir, "result.json"), encoding="utf-8") as f:
            official_archived = json.load(f)
        official_summary = official_archived.get("summary", {})
        self.assertEqual(
            (
                official_summary.get("total"),
                official_summary.get("pass"),
                official_summary.get("fail"),
                official_summary.get("unverifiable"),
                official_summary.get("error"),
            ),
            (21, 17, 2, 2, 0),
            "official-4layer 归档判定汇总不符（应为 21 = 17 PASS / 2 FAIL / 2 UNVERIFIABLE / 0 ERROR）",
        )
        self.assertEqual(official_archived.get("decidability", {}).get("decidable"), 19, "official-4layer 归档缺少 decidability 字段")
        self.assertEqual(official_archived.get("release", {}).get("decision"), "NO_GO", "official-4layer 归档缺少 release 投板结论")
        self.assertEqual(official_archived.get("release", {}).get("blocking_ids"), ["PB-3", "PB-18"], "official-4layer 阻断项不符")
        self.assertEqual(official_archived.get("release", {}).get("conditional_ids"), ["PB-20", "PB-21"], "official-4layer 待确认项不符")
        self.assertEqual(
            official_archived.get("runtime_provenance", {}).get("source"),
            "archived",
            "official-4layer 归档缺少 runtime_provenance 来源",
        )
        for row in official_archived.get("results", []):
            self.assertIn("severity", row, f"official-4layer 归档结果 {row.get('id')} 缺少 severity 字段（需按现行 CLI 刷新）")
        with open(os.path.join(official_dir, "report.md"), encoding="utf-8") as f:
            official_report = f.read()
        for marker in (
            "## 投板结论",
            "**不可投板（NO_GO）**",
            "## 运行时取证来源",
            "PB-20 [minor] [EVIDENCE_MISSING]",
            "PB-21 [major] [EVIDENCE_MISSING]",
        ):
            self.assertIn(marker, official_report, f"official-4layer report.md 缺少现行报告内容: {marker}")
        with tempfile.TemporaryDirectory() as td:
            official_json = os.path.join(td, "result.json")
            official_md = os.path.join(td, "report.md")
            proc_official = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "assertboard",
                    "run",
                    "cases/prompt-badge-4layer",
                    "--json",
                    official_json,
                    "--md",
                    official_md,
                    "--quiet",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_official.returncode,
                1,
                f"official-4layer 复算退出码应为 1（存在真实 FAIL），实际 {proc_official.returncode}：{(proc_official.stderr or proc_official.stdout or '')[-300:]}",
            )
            with open(official_json, encoding="utf-8") as f:
                official_fresh = json.load(f)
            official_archived_cmp = dict(official_archived)
            official_archived_cmp.pop("generated_at", None)
            official_fresh_cmp = dict(official_fresh)
            official_fresh_cmp.pop("generated_at", None)
            self.assertEqual(
                official_fresh_cmp,
                official_archived_cmp,
                "docs/official-4layer/result.json 与当前 CLI 重算不一致（generated_at 除外；需按 README 运行命令刷新归档）",
            )
            with open(official_md, encoding="utf-8") as f:
                official_fresh_md = f.read()

            def _normalize_official(text):
                text = text.replace("\r\n", "\n")
                return re.sub(r"^生成时间：.*$", "生成时间：<generated_at>", text, count=1, flags=re.M)

            self.assertEqual(
                _normalize_official(official_fresh_md),
                _normalize_official(official_report),
                "docs/official-4layer/report.md 与当前 CLI 重算不一致（生成时间行除外；需刷新归档）",
            )

        # 批次 CE：board-checks.md 对官方四层板的转述必须区分 2026-12-09 时点与现行 17/2/2 口径
        with open(os.path.join(ROOT, "docs", "board-checks.md"), encoding="utf-8") as f:
            board_checks_text = f.read()
        self.assertIn(
            "官方四层板在本页 2026-12-09 时点为 18 通过、2 违反、1 需人工确认",
            board_checks_text,
            "board-checks.md 缺少 2026-12-09 时点口径说明",
        )
        self.assertIn(
            "现行基线为 17 通过、2 违反、2 需人工确认",
            board_checks_text,
            "board-checks.md 未标注 2026-12-16 改判后的现行 17/2/2 基线（仍只留旧口径）",
        )
        with open(os.path.join(ROOT, "docs", "assertion-quality", "report.md"), encoding="utf-8") as f:
            quality_report = f.read()
        self.assertIn("本报告不重跑、不改数，以免把快照伪装成现状", quality_report)
        with open(os.path.join(ROOT, "docs", "runtime-evidence", "breath-led.md"), encoding="utf-8") as f:
            runtime_report = f.read()
        self.assertIn(
            "**历史快照（2026-12-06 加注，未重跑）**",
            runtime_report,
            "runtime-evidence 历史快照声明丢失",
        )
        live_docs = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "README.en.md")]
        for dp, _dn, fnames in os.walk(os.path.join(ROOT, "skill")):
            live_docs.extend(os.path.join(dp, fn) for fn in fnames if fn.endswith(".md"))
        for path in live_docs:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            m = re.search(
                r"--(?:json|md|out)\s+docs/(defect-injection-case4|assertion-quality|runtime-evidence)/", text
            )
            self.assertIsNone(
                m,
                f"{os.path.relpath(path, ROOT)} 的复跑命令写入了历史快照目录 {m.group(0) if m else ''}，应改为输出到 tmp/",
            )

        # 批次 CG：docs/repair 与 docs/decoupling-distance 是现行确定性实验归档，必须与当前工具离线重算一致
        repair_dir = os.path.join(ROOT, "docs", "repair")
        with open(os.path.join(repair_dir, "result.json"), encoding="utf-8") as f:
            repair_archived = json.load(f)
        self.assertEqual(len(repair_archived.get("proposals", [])), 9, "repair 归档提案数不符")
        self.assertEqual(repair_archived.get("applied"), ["B1-3", "B1-4a", "B1-4b"], "repair 归档应用提案列表不符")
        repair_reg = repair_archived.get("regression", {})
        self.assertIs(repair_reg.get("passed"), False, "repair 归档回归结论应为未通过")
        self.assertEqual(repair_reg.get("new_violation"), ["B1-15c", "B1-27"], "repair 归档新增违反不符")
        self.assertEqual(
            repair_reg.get("before_summary"),
            {"total": 59, "pass": 43, "fail": 9, "unverifiable": 7, "error": 0},
            "repair 归档修复前汇总不符",
        )
        self.assertEqual(
            repair_reg.get("after_summary"),
            {"total": 59, "pass": 45, "fail": 8, "unverifiable": 6, "error": 0},
            "repair 归档修复后汇总不符",
        )
        with open(os.path.join(repair_dir, "report.md"), encoding="utf-8") as f:
            repair_report = f.read()
        for marker in ("**回归未通过**", "新增违反：B1-15c, B1-27"):
            self.assertIn(marker, repair_report, f"docs/repair/report.md 缺少现行结论: {marker}")
        with tempfile.TemporaryDirectory() as td:
            repair_json = os.path.join(td, "result.json")
            repair_md = os.path.join(td, "report.md")
            proc_repair = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "assertboard",
                    "repair",
                    "cases/breath-led",
                    "--regress",
                    "--json",
                    repair_json,
                    "--md",
                    repair_md,
                    "--quiet",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_repair.returncode,
                3,
                f"repair --regress 复算退出码应为 3（回归未通过），实际 {proc_repair.returncode}："
                f"{(proc_repair.stderr or proc_repair.stdout or '')[-300:]}",
            )
            with open(repair_json, encoding="utf-8") as f:
                self.assertEqual(
                    json.load(f),
                    repair_archived,
                    "docs/repair/result.json 与当前 repair --regress 输出不一致（需刷新归档）",
                )
            with open(repair_md, encoding="utf-8") as f:
                self.assertEqual(
                    f.read().replace("\r\n", "\n"),
                    repair_report.replace("\r\n", "\n"),
                    "docs/repair/report.md 与当前 repair --regress 输出不一致（需刷新归档）",
                )

        exp_bom_path = os.path.join(repair_dir, "exp-bom-sync.json")
        with open(exp_bom_path, encoding="utf-8") as f:
            exp_bom_archived = json.load(f)
        self.assertEqual(len(exp_bom_archived.get("applied_proposals", [])), 3, "exp-bom-sync 归档应用提案数不符")
        bom_changes = [
            (c.get("designator"), c.get("field"), c.get("from"), c.get("to"))
            for c in exp_bom_archived.get("bom_changes", [])
        ]
        self.assertEqual(
            bom_changes,
            [("R5", "Value", "100Ω", "220Ω"), ("R6", "Footprint", "R0402", "R0603"), ("R7", "Footprint", "R0402", "R0603")],
            "exp-bom-sync 归档 BOM 同步记录不符",
        )
        exp_bom_reg = exp_bom_archived.get("regression", {})
        self.assertIs(exp_bom_reg.get("passed"), False, "exp-bom-sync 回归结论应为未通过")
        self.assertEqual(exp_bom_reg.get("new_violation"), ["B1-27"], "exp-bom-sync 新增违反不符")
        self.assertEqual(
            exp_bom_archived.get("reselection_verdicts_after"),
            {"B1-27": "FAIL"},
            "exp-bom-sync 重新选型断言判定不符",
        )
        with tempfile.TemporaryDirectory() as td:
            fresh_bom = os.path.join(td, "exp-bom-sync.json")
            proc_bom = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "tools", "exp_repair_with_bom_sync.py"),
                    "--out",
                    fresh_bom,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_bom.returncode,
                0,
                f"exp_repair_with_bom_sync.py --out 复算失败: rc={proc_bom.returncode}，"
                f"{(proc_bom.stderr or proc_bom.stdout or '')[-300:]}",
            )
            with open(fresh_bom, encoding="utf-8") as f:
                self.assertEqual(
                    json.load(f),
                    exp_bom_archived,
                    "docs/repair/exp-bom-sync.json 与当前 exp_repair_with_bom_sync.py 输出不一致（需刷新归档）",
                )

        dec_dir = os.path.join(ROOT, "docs", "decoupling-distance")
        with open(os.path.join(dec_dir, "result.json"), encoding="utf-8") as f:
            dec_archived = json.load(f)
        self.assertEqual(dec_archived.get("thresholds_mm"), [5.0, 15.0], "去耦距离归档阈值不符")
        self.assertIs(dec_archived.get("added_to_any_case_assertions"), False, "去耦距离实验不得加入案例断言")
        dec_pairs = [
            (p.get("case"), round(p.get("control_distance_mm", 0.0), 3), round(p.get("variant_distance_mm", 0.0), 3))
            for p in dec_archived.get("pairs", [])
        ]
        self.assertEqual(
            dec_pairs,
            [("i2c-pullup-min", 9.713, 16.75), ("ldo-3v3-min", 4.282, 24.928), ("ldo-3v3-min", 8.183, 23.554)],
            "去耦距离归档实测距离不符",
        )
        with open(os.path.join(dec_dir, "report.md"), encoding="utf-8") as f:
            dec_report = f.read()
        with tempfile.TemporaryDirectory() as td:
            dec_json = os.path.join(td, "result.json")
            dec_md = os.path.join(td, "report.md")
            proc_dec = subprocess.run(
                [
                    sys.executable,
                    os.path.join(ROOT, "tools", "exp_decoupling_distance.py"),
                    "--json",
                    dec_json,
                    "--md",
                    dec_md,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            self.assertEqual(
                proc_dec.returncode,
                0,
                f"exp_decoupling_distance.py 复算失败: rc={proc_dec.returncode}，"
                f"{(proc_dec.stderr or proc_dec.stdout or '')[-300:]}",
            )
            with open(dec_json, encoding="utf-8") as f:
                self.assertEqual(
                    json.load(f),
                    dec_archived,
                    "docs/decoupling-distance/result.json 与当前 exp_decoupling_distance.py 重算不一致",
                )
            with open(dec_md, encoding="utf-8") as f:
                self.assertEqual(
                    f.read().replace("\r\n", "\n"),
                    dec_report.replace("\r\n", "\n"),
                    "docs/decoupling-distance/report.md 与当前 exp_decoupling_distance.py 重算不一致",
                )

    def _assert_documented_tool_examples_parse(self):
        import shlex
        import subprocess
        import sys

        files = [
            os.path.join(ROOT, "README.md"),
            os.path.join(ROOT, "README.en.md"),
            os.path.join(ROOT, "CHANGELOG.md"),
        ]
        for sub in ("docs", "cases", "skill"):
            for dp, _dn, fnames in os.walk(os.path.join(ROOT, sub)):
                for fn in fnames:
                    if fn.endswith(".md"):
                        files.append(os.path.join(dp, fn))

        commands = []
        for path in sorted(set(files)):
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            in_fence = False
            cur = None
            for lineno, line in enumerate(lines, 1):
                s = line.strip()
                if s.startswith("```"):
                    if cur is not None:
                        commands.append((path, cur[0], cur[1]))
                        cur = None
                    in_fence = not in_fence
                    continue
                if not in_fence:
                    continue
                if cur is None:
                    if re.search(r"(?:tools|skill/assertboard/scripts)[/\\][a-zA-Z0-9_./\\-]+\.py(?:\s|$)", s) and not s.startswith("#"):
                        if s.endswith(("\\", "`")):
                            cur = [lineno, s[:-1].rstrip()]
                        else:
                            commands.append((path, lineno, s))
                elif s.endswith(("\\", "`")):
                    cur[1] += " " + s[:-1].rstrip()
                else:
                    cur[1] += " " + s
                    commands.append((path, cur[0], cur[1]))
                    cur = None
            if cur is not None:
                commands.append((path, cur[0], cur[1]))

        help_cache = {}

        def _help(script, sub=None):
            key = (script, sub)
            if key not in help_cache:
                env = dict(
                    os.environ,
                    PYTHONUTF8="1",
                    PYTHONPATH=os.pathsep.join(["src", "tools"]),
                )
                argv = [sys.executable, "-X", "utf8", os.path.join(ROOT, *script.split("/"))]
                if sub:
                    argv.append(sub)
                argv.append("--help")
                r = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, timeout=30)
                out = (r.stdout + r.stderr).decode("utf-8", "replace")
                opts = set(re.findall(r"--[A-Za-z0-9][A-Za-z0-9-]*", out))
                subs = set()
                first = out.splitlines()[0] if out.splitlines() else ""
                for m in re.findall(r"\{([^{}\s]+(?:,[^{}\s]+)+)\}", first):
                    subs.update(m.split(","))
                help_cache[key] = (r.returncode, opts, subs)
            return help_cache[key]

        ops = {"|", "||", "&&", ";", "&", ">", ">>", "2>", "2>>", "<"}
        # 批次 CG：exp_repair_with_bom_sync 已支持 --help（新增 --out）；无 argparse 的脚本仍在此跳过探测
        skip_scripts = set()
        checked = 0
        bad = []
        for path, lineno, cmd in commands:
            m = re.search(r"((?:tools|skill/assertboard/scripts)[/\\][A-Za-z0-9_./\\-]+\.py)(?:\s+(.*))?$", cmd)
            if not m:
                continue
            script = m.group(1).replace("\\", "/")
            if script in skip_scripts:
                continue
            rest = re.split(r"\s+#\s", (m.group(2) or "").strip())[0].strip()
            try:
                tokens = shlex.split(rest)
            except ValueError:
                continue
            argv = []
            for t in tokens:
                if t in ops or t.startswith("|") or re.match(r"^\d?>>?", t):
                    break
                if re.fullmatch(r"<[^<>]+>", t):
                    break
                argv.append(t)
            if not argv or argv[0] in ("--help", "-h"):
                continue
            rc, opts, subs = _help(script)
            if rc != 0 or not opts:
                bad.append(f"{os.path.relpath(path, ROOT)}:{lineno} {script} --help 不可用 rc={rc}")
                continue
            sub = None
            unknown = []
            for t in argv:
                if t.startswith("-"):
                    pool = opts
                    if sub is not None:
                        _src, sopts, _ss = _help(script, sub)
                        pool = opts | sopts
                    if t.split("=", 1)[0] not in pool:
                        unknown.append(t.split("=", 1)[0])
                elif sub is None and t in subs:
                    sub = t
            checked += 1
            if unknown:
                bad.append(
                    f"{os.path.relpath(path, ROOT)}:{lineno} {script} 未识别选项 {unknown}: {cmd[:160]}"
                )
        self.assertGreaterEqual(checked, 20, "扫描到的 tools/*.py 与 skill 脚本命令示例数量异常（期望 >= 20）")
        self.assertEqual(bad, [], "文档中的 tools/*.py 与 skill 脚本命令示例使用了脚本不接受的选项:\n" + "\n".join(bad))

    def _assert_documented_cli_examples_parse(self):
        import argparse
        import shlex

        from assertboard import cli

        captured = {}
        orig_parse = argparse.ArgumentParser.parse_args

        def _capture(self, args=None, namespace=None):
            captured["parser"] = self
            raise SystemExit(0)

        argparse.ArgumentParser.parse_args = _capture
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    cli.main(["--help"])
                except SystemExit:
                    pass
        finally:
            argparse.ArgumentParser.parse_args = orig_parse
        parser = captured["parser"]
        subcommands = {}
        for action in parser._actions:
            if getattr(action, "dest", "") == "command" and isinstance(getattr(action, "choices", None), dict):
                subcommands = action.choices
        self.assertIn("run", subcommands)

        files = [
            os.path.join(ROOT, "README.md"),
            os.path.join(ROOT, "README.en.md"),
            os.path.join(ROOT, "CHANGELOG.md"),
        ]
        for sub in ("docs", "cases", "skill"):
            for dp, _dn, fnames in os.walk(os.path.join(ROOT, sub)):
                for fn in fnames:
                    if fn.endswith(".md"):
                        files.append(os.path.join(dp, fn))

        commands = []
        for path in sorted(set(files)):
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            in_fence = False
            cur = None
            for lineno, line in enumerate(lines, 1):
                s = line.strip()
                if s.startswith("```"):
                    if cur is not None:
                        commands.append((path, cur[0], cur[1]))
                        cur = None
                    in_fence = not in_fence
                    continue
                if not in_fence:
                    continue
                if cur is None:
                    if re.search(r"-m assertboard(?:\s|$)", s) and not s.startswith("#"):
                        if s.endswith(("\\", "`")):
                            cur = [lineno, s[:-1].rstrip()]
                        else:
                            commands.append((path, lineno, s))
                elif s.endswith(("\\", "`")):
                    cur[1] += " " + s[:-1].rstrip()
                else:
                    cur[1] += " " + s
                    commands.append((path, cur[0], cur[1]))
                    cur = None
            if cur is not None:
                commands.append((path, cur[0], cur[1]))
        self.assertGreater(len(commands), 100, "扫描到的文档 CLI 示例数量异常")

        ops = {"|", "||", "&&", ";", "&", ">", ">>", "2>", "2>>", "<"}
        bad = []
        for path, lineno, cmd in commands:
            m = re.search(r"-m assertboard(?:\s+(.*))?$", cmd)
            rest = (m.group(1) or "").strip() if m else ""
            if not rest or rest.startswith(("--help", "-h", "--version", "help")):
                continue
            rest = re.split(r"\s+#\s", rest)[0].strip()
            try:
                tokens = shlex.split(rest)
            except ValueError:
                continue
            argv = []
            for t in tokens:
                if re.fullmatch(r"<[^<>]+>", t):
                    argv.append(t)
                    continue
                if t in ops or t.startswith("|") or re.match(r"^\d?>>?", t):
                    break
                argv.append(t)
            if not argv or argv[0] in ("--help", "-h", "--version", "help"):
                continue
            if argv[0] not in subcommands:
                bad.append(f"{os.path.relpath(path, ROOT)}:{lineno} 未知子命令 {argv[0]}")
                continue
            if any(re.search(r"[<>{}*$]|\.\.\.|…", a) for a in argv):
                continue
            err = io.StringIO()
            try:
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    parser.parse_args(argv)
            except SystemExit:
                bad.append(f"{os.path.relpath(path, ROOT)}:{lineno} 参数无法解析: {cmd[:160]}")
        self.assertEqual(bad, [], "文档中的 assertboard CLI 示例无法被现行解析器接受:\n" + "\n".join(bad))

    def _baseline(self, tests: int = 954) -> dict:
        return {
            "schema": 1,
            "kinds": 120,
            "pcb_kinds": 69,
            "tests": tests,
            "format_tests": 33,
            "location_tests": 21,
            "crosscheck_tests": 82,
            "crosscheck_guard_tests": 52,
            "submission_static": 22,
            "submission_full": 40,
            "cases": [{"name": "demo", "total": 1, "pass": 1, "fail": 0,
                       "unverifiable": 0, "error": 0, "exit_code": 0}],
        }

    def _write_docs(self, work: str, baseline: dict, *, readme_extra: str = "",
                    goal_extra: str = "", brief_extra: str = "",
                    intro_body: str = "全量回归 **954 项全绿**\n",
                    readme_block: str | None = None) -> None:
        block = readme_block or self.mod.render_block(baseline)
        standard = (
            f"\n{baseline['pcb_kinds']} 类 PCB 断言\n"
            f"定位失败不改变判定（{baseline['location_tests']} 项测试）\n"
            f"三条硬规则 + {baseline['crosscheck_tests'] + baseline['crosscheck_guard_tests']} "
            f"项测试（{baseline['crosscheck_tests']} + {baseline['crosscheck_guard_tests']}）\n"
        )
        with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
            f.write("# t\n\n120 类断言\n\n" + readme_extra + standard + block + "\n")
        os.makedirs(os.path.join(work, "docs"))
        for rel in self.mod.SNAPSHOT_DOCS:
            if rel.endswith("submission-intro.md"):
                body = intro_body
            elif rel.endswith("contest-compliance.md"):
                body = "全量回归 **954 项全绿**\n\n" + self.mod.render_case_table(baseline) + "\n"
            elif rel.endswith("goal-alignment.md"):
                body = "全量回归 **954 项全绿**\n" + (goal_extra or
                                                       "静态 **22/22**、全量 **40/40**\n")
            elif rel.endswith("project-brief.md"):
                body = "全量回归 **954 项全绿**\n" + (brief_extra or
                                                       "format validate（33/33 测试）\n")
            else:
                body = "全量回归 **954 项全绿**\n"
            with open(os.path.join(work, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write(body)

    def test_stale_snapshot_doc_number_fails(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             intro_body="全量回归 **946 项全绿**（旧数字）\n")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("submission-intro.md", bad[0])

    def test_stale_readme_acceptance_number_fails(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline, readme_extra="全仓回归 **946 项全绿**")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(bad, ["README 全仓回归测试数与基线一致"], bad)

    def test_stale_submission_and_format_counts_fail(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             goal_extra="静态 **33/33**、全量 **33/33**\n",
                             brief_extra="format validate（28/28 测试）\n")
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertIn("目标对齐提交检查项数与基线一致", bad)
        self.assertIn("项目简述格式校验测试数与基线一致", bad)
        self.assertEqual(len(bad), 2, bad)

    def test_stale_readme_subsystem_test_counts_fail(self):
        baseline = self._baseline()
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(
                work, baseline,
                readme_extra=(
                    "全仓回归 **954 项全绿**\n"
                    "9 类 PCB 断言\n"
                    "定位失败不改变判定（20 项测试）\n"
                    "三条硬规则 + 112 项测试（60 + 52）\n"
                ),
            )
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(
            sorted(bad),
            sorted([
                "README PCB 断言类数与基线一致",
                "README 定位测试数与基线一致",
                "README 交叉验证测试数与基线一致",
            ]),
        )

    def test_stale_readme_block_fails(self):
        baseline = self._baseline()
        stale = self.mod.render_block({"schema": 1, "kinds": 120, "tests": 946, "cases": []})
        with tempfile.TemporaryDirectory(prefix="assertboard-docnum-") as work:
            self._write_docs(work, baseline,
                             readme_extra="全仓回归 **954 项全绿**",
                             readme_block=stale)
            checks = self.mod.check_docs(work, baseline)
        bad = [n for n, ok, _d in checks if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("基线块", bad[0])

    def test_update_readme_block_replaces_only_marked_region(self):
        baseline = {"schema": 1, "kinds": 120, "tests": 954, "cases": []}
        text = "前言\n" + self.mod.BEGIN + "\n旧内容\n" + self.mod.END + "\n后记\n"
        updated = self.mod.update_readme_block(text, self.mod.render_block(baseline))
        self.assertIsNotNone(updated)
        self.assertIn("前言", updated)
        self.assertIn("后记", updated)
        self.assertNotIn("旧内容", updated)
        self.assertIsNone(self.mod.update_readme_block("没有标记块", "x"))

    def test_update_compliance_table_preserves_trailing_newline(self):
        baseline = self._baseline()
        text = (
            "前置\n\n"
            "| 案例 | 条数 | PASS | FAIL | UNVERIFIABLE |\n"
            "|---|---|---|---|---|\n"
            "| old | 1 | 1 | 0 | 0 |\n"
            "\n"
            "> FAIL 不是缺陷：保留空白行\n"
        )
        updated = self.mod.update_compliance_table(text, baseline)
        self.assertIn("| demo | 1 | 1 | 0 | 0 |\n\n> FAIL 不是缺陷：保留空白行\n", updated)
        self.assertNotIn("|> FAIL", updated)


if __name__ == "__main__":
    unittest.main()
