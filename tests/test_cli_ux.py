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

    def test_crosscheck_fixture_and_runtime_meta_reject_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            fix_path = os.path.join(tmp, "dup_fixture.json")
            with open(fix_path, "w", encoding="utf-8") as f:
                f.write('{"A-1":{"deepseek/deepseek-chat":"PASS"},"A-1":{"deepseek/deepseek-chat":"FAIL"}}')
            rc, _out, err = _invoke(
                [
                    "crosscheck",
                    CASE1,
                    "--reviewer",
                    "deepseek/deepseek-chat",
                    "--reviewer",
                    "zeoapi/gpt-6.2-astra",
                    "--responses",
                    fix_path,
                ]
            )
            self.assertEqual(rc, 2)
            self.assertIn("重复字段", err)

            with open(os.path.join(tmp, "assertions.json"), "w", encoding="utf-8") as f:
                f.write('{"project":{"pcb":"a.epcb2"},"project":{"pcb":"b.epcb2"},"assertions":[]}')
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                meta = cli._runtime_project_meta(tmp)
            self.assertEqual(meta, {})
            self.assertIn("重复字段", stderr.getvalue())

    def test_doctor_probe_rejects_duplicate_json_keys_and_non_bool_ok(self):
        import types
        from unittest.mock import patch

        from assertboard import doctor

        def _fake_run(stdout: str):
            return types.SimpleNamespace(stdout=stdout, stderr="", returncode=0)

        with patch.object(doctor, "cli_available", return_value=True), patch.object(
            doctor, "cli_path", return_value="lceda-pro"
        ):
            with patch.object(doctor.subprocess, "run", return_value=_fake_run('{"ok": true, "ok": false}')):
                dup = doctor._probe_lceda_cli(check_eda=True)
            self.assertFalse(dup["doctor_ok"])
            self.assertIn("重复字段", dup.get("doctor_error", ""))

            with patch.object(
                doctor.subprocess,
                "run",
                return_value=_fake_run('{"ok": "false", "value": {"cliVersion": "4.1.148"}}'),
            ):
                bad_ok = doctor._probe_lceda_cli(check_eda=True)
            self.assertFalse(bad_ok["doctor_ok"])

            with patch.object(
                doctor.subprocess,
                "run",
                return_value=_fake_run('{"ok": true, "value": {"cliVersion": "4.1.148"}}'),
            ):
                good = doctor._probe_lceda_cli(check_eda=True)
            self.assertTrue(good["doctor_ok"])
            self.assertEqual(good["version"], "4.1.148")

    def test_doctor_handles_nonfinite_counts_and_bytes_pathlike_cases_root(self):
        from assertboard import doctor

        class _BytesPath:
            def __fspath__(self):
                return b"cases"

        txt = doctor.render_doctor_text(
            {
                "ok": False,
                "assertboard_version": "0.15.0",
                "python": {"version": "3.12", "ok": True},
                "assertion_kinds_count": float("nan"),
                "llm": {"registered_count": float("inf"), "configured_vendors": []},
                "cases": {"root_ok": True, "count": True, "invalid": [], "items": []},
            }
        )
        self.assertIn("0 类", txt)
        self.assertIn("已注册 0 家", txt)
        self.assertIn("0 个案例", txt)

        diag_bytes = doctor.run_doctor(check_eda=False, cases_root=_BytesPath())  # type: ignore[arg-type]
        self.assertFalse(diag_bytes["cases"]["root_ok"])
        self.assertFalse(diag_bytes["ok"])

        diag_ws = doctor.run_doctor(check_eda=False, cases_root="   ")
        self.assertFalse(diag_ws["cases"]["root_ok"])
        self.assertFalse(diag_ws["ok"])


if __name__ == "__main__":
    unittest.main()
