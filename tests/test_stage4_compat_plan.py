"""阶段 4 离线补齐与 16 厂商兼容性计划工具测试。"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "tools"))

import plan_stage4_compat as planner  # noqa: E402
from assertboard.llm.provider import PROVIDERS  # noqa: E402


class Stage4CompatPlanTest(unittest.TestCase):
    def test_plan_covers_all_sub5_kinds_and_all_providers(self):
        plan = planner.build_stage4_compat_plan(REPO)
        self.assertEqual(plan["total_kinds"], 144)
        self.assertEqual(plan["sub5_kinds"], 49)
        self.assertEqual(plan["unmapped_kinds"], [])
        self.assertGreater(plan["topup_base_calls"], 0)
        self.assertEqual(plan["topup_worst_case_calls"], plan["topup_base_calls"] * 2)
        self.assertEqual(plan["registered_providers_count"], len(PROVIDERS))
        names = {p["provider"] for p in plan["providers"]}
        self.assertEqual(names, set(PROVIDERS))
        ollama = next(p for p in plan["providers"] if p["provider"] == "ollama")
        self.assertFalse(ollama["requires_api_key"])
        self.assertEqual(len(plan["standard_sample"]["assertion_ids"]), 5)

    def test_cli_check_passes(self):
        env = dict(os.environ, PYTHONPATH=os.path.join(REPO, "src"))
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "tools", "plan_stage4_compat.py"), "--check"],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("STAGE4_COMPAT_PLAN: PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main()
