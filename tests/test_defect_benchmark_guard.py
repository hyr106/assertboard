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
        self.assertIn("injected=102", proc.stdout)
        self.assertIn("expected=122/122", proc.stdout)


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


if __name__ == "__main__":
    unittest.main()
