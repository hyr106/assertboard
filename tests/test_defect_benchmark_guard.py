"""统一缺陷注入基准归档守护测试（只读，不重跑实验）。"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "tools"))

import check_defect_benchmark as benchmark_guard  # noqa: E402


class DefectBenchmarkGuardTest(unittest.TestCase):
    def test_guard_passes_and_totals_over_100(self):
        env = dict(os.environ, PYTHONPATH=os.path.join(REPO, "src"))
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "tools", "check_defect_benchmark.py")],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("DEFECT_BENCHMARK_GUARD: PASS", proc.stdout)
        self.assertIn("cases=17", proc.stdout)
        self.assertIn("injected=152", proc.stdout)
        self.assertIn("expected=176/176", proc.stdout)

    def test_fixture_cases_dispatch_defect_pools(self):
        from assertboard import inject

        mapping = {
            "crystal-guard-min": inject.CRYSTAL_GUARD_DEFECTS,
            "diff-pair-min": inject.DIFF_PAIR_DEFECTS,
            "hv-creepage-min": inject.HV_CREEPAGE_DEFECTS,
            "led-matrix-min": inject.LED_MATRIX_DEFECTS,
            "mounting-holes-m3": inject.MOUNTING_HOLES_DEFECTS,
            "qfn-fanout-min": inject.QFN_FANOUT_DEFECTS,
            "smt-fiducial-min": inject.SMT_FIDUCIAL_DEFECTS,
        }
        for name, pool in mapping.items():
            self.assertIs(inject.defects_for(f"cases/{name}"), pool)
            self.assertEqual(len([d for d in pool if d.layer != "control"]), 2)

    def test_schematic_blocks_defects_dispatch_and_detect_all(self):
        import tempfile

        from assertboard import inject

        self.assertIs(inject.defects_for("cases/schematic-blocks-min"), inject.SCHEMATIC_BLOCKS_DEFECTS)
        with tempfile.TemporaryDirectory() as td:
            study = inject.run_study(os.path.join(REPO, "cases", "schematic-blocks-min"), td)
        s = study["summary"]
        self.assertEqual(s["injected"], 17)
        self.assertEqual(s["detected"], 17)
        self.assertEqual(s["missed"], [])
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["false_alarm_in_control"], [])

    def test_power_snapshot_defects_dispatch_and_detect_all(self):
        import tempfile

        from assertboard import inject

        self.assertIs(inject.defects_for("cases/power-snapshot-min"), inject.POWER_SNAPSHOT_DEFECTS)
        with tempfile.TemporaryDirectory() as td:
            study = inject.run_study(os.path.join(REPO, "cases", "power-snapshot-min"), td)
        s = study["summary"]
        self.assertEqual(s["injected"], 8)
        self.assertEqual(s["detected"], 8)
        self.assertEqual(s["missed"], [])
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["false_alarm_in_control"], [])

    def test_upstream_rc_defects_dispatch_and_detect_all(self):
        import tempfile

        from assertboard import inject

        self.assertIs(inject.defects_for("cases/upstream-rc-filter"), inject.UPSTREAM_RC_DEFECTS)
        with tempfile.TemporaryDirectory() as td:
            study = inject.run_study(os.path.join(REPO, "cases", "upstream-rc-filter"), td)
        s = study["summary"]
        self.assertEqual(s["injected"], 8)
        self.assertEqual(s["detected"], 8)
        self.assertEqual(s["missed"], [])
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["false_alarm_in_control"], [])


    def test_guard_rejects_missing_detail_duplicates_and_bad_results_shape(self):
        path = os.path.join(REPO, "docs", "defect-injection-unified", "summary.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        bad = copy.deepcopy(data)
        bad["summary"]["case_count"] = 99
        bad["cases_summary"].append(copy.deepcopy(bad["cases_summary"][0]))
        bad["cases"] = [r for r in bad["cases"] if r["case"] != "breath-led"]
        bad["cases"][0]["results"] = "not-a-list"
        errors = benchmark_guard.validate_benchmark_data(bad)
        joined = "\n".join(errors)
        self.assertIn("归档案例数 99", joined)
        self.assertIn("cases_summary 重复案例", joined)
        self.assertIn("缺少案例明细行: ['breath-led']", joined)
        self.assertIn("results 必须是数组", joined)

        non_object = copy.deepcopy(data)
        non_object["cases"][0]["results"].append("bad-row")
        errors2 = benchmark_guard.validate_benchmark_data(non_object)
        self.assertIn("results 存在非对象条目", "\n".join(errors2))

        # 批次 BA：非 dict 顶层、cases_summary 多余案例、control_false_alarms 非空、超大整数/深嵌套 JSON 容错
        import contextlib
        import io
        import tempfile

        self.assertIn("顶层必须是 JSON 对象", "\n".join(benchmark_guard.validate_benchmark_data(["bad"])))

        bad_extra = copy.deepcopy(data)
        bad_extra["cases_summary"].append({**bad_extra["cases_summary"][0], "case": "unexpected-extra-case"})
        joined_extra = "\n".join(benchmark_guard.validate_benchmark_data(bad_extra))
        self.assertIn("cases_summary 含现行之外案例", joined_extra)
        self.assertIn("unexpected-extra-case", joined_extra)

        bad_cfa = copy.deepcopy(data)
        bad_cfa["summary"]["control_false_alarms"] = [{"case": "breath-led"}]
        self.assertIn("control_false_alarms", "\n".join(benchmark_guard.validate_benchmark_data(bad_cfa)))

        with tempfile.TemporaryDirectory() as td:
            fake_repo = os.path.join(td, "repo")
            doc_dir = os.path.join(fake_repo, "docs", "defect-injection-unified")
            os.makedirs(doc_dir)
            arch_path = os.path.join(doc_dir, "summary.json")
            huge_int_json = '{"summary": {"x": ' + ("9" * 5000) + "}}"
            with open(arch_path, "w", encoding="utf-8") as f:
                f.write(huge_int_json)
            deep_json = "[" * 1500 + "]" * 1500
            orig_repo = benchmark_guard.REPO
            try:
                benchmark_guard.REPO = fake_repo
                buf_huge = io.StringIO()
                with contextlib.redirect_stdout(buf_huge):
                    rc_huge = benchmark_guard.main()
                self.assertEqual(rc_huge, 1)
                self.assertIn("DEFECT_BENCHMARK_GUARD: FAIL", buf_huge.getvalue())

                with open(arch_path, "w", encoding="utf-8") as f:
                    f.write(deep_json)
                buf_deep = io.StringIO()
                with contextlib.redirect_stdout(buf_deep):
                    rc_deep = benchmark_guard.main()
                self.assertEqual(rc_deep, 1)
                self.assertIn("DEFECT_BENCHMARK_GUARD: FAIL", buf_deep.getvalue())
            finally:
                benchmark_guard.REPO = orig_repo

        # run_defect_benchmark.main 在跑昂贵注入前先拦截危险 --outdir，且不覆盖受保护归档
        if os.path.join(REPO, "tools") not in sys.path:
            sys.path.insert(0, os.path.join(REPO, "tools"))
        import run_defect_benchmark as bench_runner  # noqa: E402

        self.assertEqual(bench_runner.BENCHMARK_CASES, list(benchmark_guard.current_defect_totals()))
        cov_summary = os.path.join(REPO, "docs", "crosscheck-coverage", "summary.json")
        with open(cov_summary, "rb") as f:
            cov_before = f.read()
        err_cov = io.StringIO()
        with contextlib.redirect_stderr(err_cov):
            rc_cov = bench_runner.main(["--outdir", os.path.join(REPO, "docs", "crosscheck-coverage")])
        self.assertEqual(rc_cov, 2)
        self.assertIn("盲审覆盖矩阵台账", err_cov.getvalue())
        with open(cov_summary, "rb") as f:
            self.assertEqual(f.read(), cov_before)

        err_cases = io.StringIO()
        with contextlib.redirect_stderr(err_cases):
            rc_cases = bench_runner.main(["--outdir", os.path.join(REPO, "cases", "bench-forbidden-outdir")])
        self.assertEqual(rc_cases, 2)
        self.assertFalse(os.path.exists(os.path.join(REPO, "cases", "bench-forbidden-outdir")))

        with tempfile.TemporaryDirectory() as td:
            reg_file = os.path.join(td, "regular-file")
            with open(reg_file, "w", encoding="utf-8") as f:
                f.write("keep")
            err_reg = io.StringIO()
            with contextlib.redirect_stderr(err_reg):
                rc_reg = bench_runner.main(["--outdir", reg_file])
            self.assertEqual(rc_reg, 2)
            with open(reg_file, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")


if __name__ == "__main__":
    unittest.main()
