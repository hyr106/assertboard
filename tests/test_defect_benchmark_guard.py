"""统一缺陷注入基准归档守护测试（只读，不重跑实验）。"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)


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


if __name__ == "__main__":
    unittest.main()