"""盲审覆盖矩阵台账一致性守护测试。"""

from __future__ import annotations

import json
import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "tools"))

import build_crosscheck_coverage as cov  # noqa: E402


class CoverageLedgerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = cov.collect()
        cls.path = os.path.join(REPO, "docs", "crosscheck-coverage", "summary.json")

    def test_committed_summary_matches_recomputation(self):
        self.assertTrue(os.path.isfile(self.path))
        with open(self.path, encoding="utf-8") as f:
            committed = json.load(f)
        self.assertEqual(committed, self.summary)

    def test_no_actionable_gap_and_threshold(self):
        counts = self.summary["counts"]
        self.assertEqual(counts["partial"], 0)
        self.assertEqual(counts["missing"], 0)
        self.assertEqual(self.summary["min_reviewers"], 3)
        self.assertEqual(self.summary["total_kinds"], 140)
        for row in self.summary["kinds"]:
            if row["status"] == "covered":
                self.assertGreaterEqual(row["reviewer_count"], 3, row["kind"])
            elif row["status"] == "no_local_case":
                self.assertEqual(row["reviewer_count"], 0, row["kind"])
                self.assertEqual(row["local_cases"], [], row["kind"])

    def test_markdown_matches_generator(self):
        md = cov.render_markdown(self.summary)
        path = os.path.join(REPO, "docs", "crosscheck-coverage", "README.md")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), md)


    def test_coverage_summary_write_failure_preserves_existing_file(self):
        from unittest import mock
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "summary.json"
            path.write_text("old-summary\n", encoding="utf-8")
            with mock.patch.object(cov.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    cov._write_text_atomic(path, "new-summary\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "old-summary\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_strict_call_counting_rules(self):
        good = {
            "assertion_id": "X-1",
            "reviewer": "deepseek/deepseek-chat",
            "ok": True,
            "verdict": "PASS",
        }
        self.assertTrue(cov._is_countable_call(good))
        for bad in (
            "not-a-dict",
            {**good, "assertion_id": ["unhashable"]},
            {**good, "reviewer": ""},
            {**good, "ok": "true"},
            {**good, "error": "HTTP 500"},
            {**good, "skipped_reason": "call_budget"},
            {**good, "quota_exhausted": True},
            {**good, "verdict": "MAYBE"},
        ):
            self.assertFalse(cov._is_countable_call(bad), bad)


if __name__ == "__main__":
    unittest.main()
