"""阶段 4 执行手册预算表与暂存 manifest 的一致性守护（纯离线，不调用 API）。"""

import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_crosscheck_expansion as expansion  # noqa: E402

PLAN = ROOT / "docs" / "api-verification-plan.md"


class TestApiVerificationPlan(unittest.TestCase):
    def setUp(self):
        self.text = PLAN.read_text(encoding="utf-8")

    def test_reviewer_table_matches_manifest_reviewers(self):
        with tempfile.TemporaryDirectory() as td:
            manifest = expansion.stage_candidates(Path(td) / "stage")
        rows = re.findall(
            r"^\| [^|]+ \| `([a-z]+/[^`]+)` \| `([A-Z0-9_]+)` \|$",
            self.text,
            re.M,
        )
        self.assertEqual([r[0] for r in rows], manifest["reviewers"])
        self.assertTrue(all(r[1].endswith("_API_KEY") for r in rows))

    def test_case_budget_table_matches_staged_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            manifest = expansion.stage_candidates(Path(td) / "stage")
        rows = {
            case: (int(count), int(base), int(worst))
            for case, count, base, worst in re.findall(
                r"^\| `([a-z0-9-]+)` \| (\d+) \| (\d+) \| (\d+) \|$",
                self.text,
                re.M,
            )
        }
        expected = {
            t["case"]: (
                int(t["candidate_count"]),
                int(t["base_calls"]),
                int(t["worst_case_calls_with_conflict_recheck"]),
            )
            for t in manifest["targets"]
        }
        self.assertEqual(len(rows), 14)
        self.assertEqual(rows, expected)
        total = re.search(
            r"^\| \*\*合计\*\* \| \*\*(\d+)\*\* \| \*\*(\d+)\*\* \| \*\*(\d+)\*\* \|$",
            self.text,
            re.M,
        )
        self.assertIsNotNone(total)
        assert total is not None
        self.assertEqual(
            tuple(int(g) for g in total.groups()),
            (
                manifest["summary"]["candidates"],
                manifest["summary"]["base_calls"],
                manifest["summary"]["worst_case_calls_with_conflict_recheck"],
            ),
        )
        self.assertEqual(manifest["summary"]["candidates"], 75)
        self.assertEqual(manifest["summary"]["base_calls"], 375)
        self.assertEqual(manifest["summary"]["worst_case_calls_with_conflict_recheck"], 750)
        self.assertEqual(manifest["summary"]["preflight_calls"], 5)
        self.assertIn("| 预检 | 5 |", self.text)
        self.assertIn("| 合计硬上限 | 755 |", self.text)


if __name__ == "__main__":
    unittest.main()