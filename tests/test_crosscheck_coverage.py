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
        self.assertEqual(self.summary["total_kinds"], 144)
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
        self.assertFalse(cov._is_countable_call({**good, "reviewer": "   "}))
        self.assertFalse(cov._is_countable_call({**good, "assertion_id": "  "}))
        self.assertFalse(cov._is_countable_call({**good, "assertion_id": 123}))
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

        # 非 dict 顶层合法 JSON 记录与畸形 assertions.json 不得使 collect() 抛异常，也不改变有效条目统计
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            tr = Path(td)
            rec_dir = tr / "docs" / "crosscheck-runs" / "sub"
            rec_dir.mkdir(parents=True)
            for i, raw_rec in enumerate(("[1, 2, 3]", "null", "123", '"str"')):
                (rec_dir / f"r{i}.record.json").write_text(raw_rec, encoding="utf-8")
            # 正常但缺本地工程事实的记录（非 dict case 字段等）也不崩溃
            (rec_dir / "r_ok_noncase.record.json").write_text(
                json.dumps({"mode": "live", "blind": True, "case": ["bad"], "calls": [good]}),
                encoding="utf-8",
            )
            for cname, raw_as in (
                ("c_list_top", '["not-dict-top"]'),
                ("c_none_assertions", '{"assertions": null}'),
                ("c_dict_assertions", '{"assertions": {"a": 1}}'),
                (
                    "c_mixed_items",
                    '{"assertions": [null, "str", {"id": ["unhash"], "kind": ["unhash"]},'
                    ' {"id": "A1", "kind": "net_exists"}]}',
                ),
            ):
                cdir = tr / "cases" / cname
                cdir.mkdir(parents=True)
                (cdir / "assertions.json").write_text(raw_as, encoding="utf-8")
            with mock.patch.object(cov, "ROOT", tr):
                s_tmp = cov.collect()
            self.assertEqual(s_tmp["scanned_records"], 5)
            self.assertEqual(s_tmp["records_with_blind_calls"], 0)
            ne_row = next(r for r in s_tmp["kinds"] if r["kind"] == "net_exists")
            self.assertEqual(ne_row["assertion_count"], 1)
            self.assertEqual(ne_row["case_count"], 1)

    def test_load_json_rejects_duplicate_keys(self):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dup.json"
            p.write_text('{"kinds":[],"kinds":[]}', encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                cov._load_json(p)
            self.assertIn("重复字段", str(ctx.exception))

    def test_crosscheck_and_inject_reject_bytes_pathlike_and_blank(self):
        from assertboard import crosscheck as cc
        from assertboard import inject as inj

        class _BytesPath:
            def __fspath__(self):
                return b"path"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        revs = [cc.Reviewer("p1", "m1"), cc.Reviewer("p2", "m2")]
        d0 = inj.Defect(id="D00", name="control", layer="control", description="ctrl", apply=lambda _d: None)
        for bad in (_BytesPath(), _BrokenPath(), "   ", b"path"):
            with self.subTest(bad=bad):
                with self.assertRaises(cc.CrosscheckError):
                    cc.reviewers_from_manifest(bad)  # type: ignore[arg-type]
                with self.assertRaises(cc.CrosscheckError):
                    cc._read_validated_prior_study(
                        bad,  # type: ignore[arg-type]
                        case_name="x",
                        blind=False,
                        prompt_version="v1",
                        prompt_sha="0" * 64,
                        digest_sha256="",
                    )
                with self.assertRaises(cc.CrosscheckError):
                    cc.run_crosscheck(bad, reviewers=revs, fixture={})  # type: ignore[arg-type]
                with self.assertRaises(cc.CrosscheckError):
                    cc.run_crosscheck("case", reviewers=revs, assertion_file=bad, fixture={})  # type: ignore[arg-type]
                with self.assertRaises(cc.CrosscheckError):
                    cc.run_crosscheck("case", reviewers=revs, resume_from=bad, fixture={})  # type: ignore[arg-type]
                self.assertEqual(cc.extract_intent_excerpt(bad, "intent.md §1"), "")  # type: ignore[arg-type]
                with self.assertRaises(inj.InjectionError):
                    inj.make_variant(bad, "dst", d0)  # type: ignore[arg-type]
                with self.assertRaises(inj.InjectionError):
                    inj.make_variant("src", bad, d0)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
