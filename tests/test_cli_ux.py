"""CLI UX 增强测试：kinds 筛选（--search/--severity/--prefix）与 run 终端输出控制（--fail-only/--summary-only）。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
SRC = os.path.join(REPO, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from assertboard import cli  # noqa: E402

CASE1 = os.path.join(REPO, "cases", "breath-led")


def _invoke(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


class CliUxTest(unittest.TestCase):
    def test_kinds_filters_text_and_json(self):
        rc, out, err = _invoke(["kinds", "--prefix", "pcb_", "--severity", "blocker", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertGreater(data["count"], 0)
        self.assertEqual(data["total"], 144)
        self.assertTrue(all(k.startswith("pcb_") for k in data["kinds"]))
        self.assertTrue(all(v["severity"] == "blocker" for v in data["kinds"].values()))

        rc_txt, out_txt, _ = _invoke(["kinds", "--search", "ngspice"])
        self.assertEqual(rc_txt, 0)
        self.assertIn("spice_operating_point", out_txt)
        self.assertIn("匹配的断言类型", out_txt)

        rc_empty, out_empty, _ = _invoke(["kinds", "--search", "__no_such_assertion_xyz__"])
        self.assertEqual(rc_empty, 0)
        self.assertIn("（无匹配断言类型）", out_empty)

    def test_kinds_describe_conflicts_with_filters(self):
        rc, _out, err = _invoke(["kinds", "--describe", "pin_floating", "--search", "pin"])
        self.assertEqual(rc, 2)
        self.assertIn("不能与", err)

    def test_run_fail_only_and_summary_only_keep_saved_json_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            j1 = os.path.join(tmp, "fail-only.json")
            rc1, out1, err1 = _invoke(["run", CASE1, "--fail-only", "--json", j1])
            self.assertEqual(rc1, 1, err1)
            self.assertIn("=== 违反项 ===", out1)
            self.assertNotIn("=== 需人工确认 ===", out1)
            with open(j1, encoding="utf-8") as f:
                r1 = json.load(f)
            self.assertEqual(len(r1["results"]), 59)
            self.assertEqual(r1["summary"]["unverifiable"], 7)

            j2 = os.path.join(tmp, "summary-only.json")
            rc2, out2, err2 = _invoke(["run", CASE1, "--summary-only", "--json", j2])
            self.assertEqual(rc2, 1, err2)
            self.assertIn("投板结论", out2)
            self.assertNotIn("=== 违反项 ===", out2)
            self.assertNotIn("=== 需人工确认 ===", out2)
            with open(j2, encoding="utf-8") as f:
                r2 = json.load(f)
            self.assertEqual(len(r2["results"]), 59)
            self.assertEqual(r2["summary"]["fail"], 9)

    def test_run_fail_only_and_summary_only_mutually_exclusive(self):
        rc, _out, err = _invoke(["run", CASE1, "--fail-only", "--summary-only"])
        self.assertEqual(rc, 2)
        self.assertIn("不能同时指定", err)


if __name__ == "__main__":
    unittest.main()
