"""阶段 4 49 类补齐与 16 厂商兼容性执行器离线单元测试（零网络/零真实 API）。"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = Path(TESTS_DIR).parent
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tools"))

import run_stage4_compat as compat  # noqa: E402


def _fake_study(task: dict, *, calls: int | None = None) -> dict:
    ids = task["assertion_ids"]
    reviewers = task["reviewers"]
    n_calls = calls if calls is not None else len(ids) * len(reviewers)
    return {
        "mode": "live",
        "blind": True,
        "prompt_version": "crosscheck-blind-prompt/1",
        "prompt_sha256": "abc123",
        "digest_sha256": "dig123",
        "assertion_file": "assertions.json",
        "assertions_sha256": "sha123",
        "real_model_calls": n_calls,
        "reviewers": reviewers,
        "case": task["case"],
        "generated_at": "2027-02-01T12:00:00",
        "scope": "ids",
        "summary": {"reviewed": len(ids), "consensus": len(ids), "failed": 0, "skipped": 0},
        "items": [
            {
                "id": aid,
                "spec_sha256": f"spec-{aid}",
                "reviews": [
                    {
                        "reviewer": rv,
                        "ok": True,
                        "verdict": "PASS",
                        "reason": "ok",
                        "confidence": 0.9,
                        "attempts": 1,
                        "reused": False,
                    }
                    for rv in reviewers
                ],
            }
            for aid in ids
        ],
    }


def _make_record(
    *,
    reviewer: str,
    case: str = "i2c-pullup-min",
    ids: list[str] | None = None,
    digest_sha: str = "dig-ref",
    assertions_sha: str = "ash-ref",
    ok: bool = True,
    quota_exhausted: bool = False,
    skipped_reason: str = "",
) -> dict:
    std_ids = ids or ["C1-0", "C1-1", "C1-2", "C1-3a", "C1-3b"]
    return {
        "mode": "live",
        "blind": True,
        "case": case,
        "reviewed_ids": std_ids,
        "assertions_sha256": assertions_sha,
        "digest_sha256": digest_sha,
        "reviewers": ["deepseek/deepseek-chat", reviewer],
        "calls": [
            {
                "assertion_id": aid,
                "reviewer": reviewer,
                "ok": ok,
                "verdict": "PASS" if ok else "",
                "error": "" if ok else "boom",
                "quota_exhausted": quota_exhausted,
                "skipped_reason": skipped_reason,
            }
            for aid in std_ids
        ],
    }


class RunStage4CompatTest(unittest.TestCase):
    def test_topup_dry_run_plans_all_batches_with_zero_calls(self):
        with tempfile.TemporaryDirectory() as td:
            res = compat.execute_topup(repo_root=REPO, out_dir=Path(td) / "out", execute=False)
        self.assertFalse(res["execute"])
        self.assertEqual(res["total_batches"], 10)
        self.assertEqual(res["plan_base_calls"], 74)
        self.assertEqual(res["plan_worst_case_calls"], 148)
        self.assertEqual(res["calls_used"], 0)
        self.assertTrue(all(r["status"] == "planned_dry_run" for r in res["results"]))

    def test_compat_dry_run_cli_and_no_secret_leak(self):
        secret = "sk-" + "fake-compat-unit-secret-xyz"
        env = dict(os.environ, PYTHONPATH=str(REPO / "src"), GEMINI_API_KEY=secret)
        with tempfile.TemporaryDirectory() as td:
            sj = os.path.join(td, "summary.json")
            sm = os.path.join(td, "summary.md")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO / "tools" / "run_stage4_compat.py"),
                    "--mode",
                    "compat",
                    "--providers",
                    "ollama,deepseek,gemini",
                    "--dry-run",
                    "--summary-json",
                    sj,
                    "--summary-md",
                    sm,
                ],
                cwd=str(REPO),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("STAGE4_COMPAT: execute=False providers=3", proc.stdout)
            self.assertNotIn(secret, proc.stdout + proc.stderr)
            self.assertNotIn(secret, Path(sj).read_text(encoding="utf-8"))
            self.assertNotIn(secret, Path(sm).read_text(encoding="utf-8"))

    def test_auto_configured_detects_ollama_and_env_without_exposing_values(self):
        secret = "sk-" + "fake-auto-env-987654"
        found = compat.detect_configured_providers({"SILICONFLOW_API_KEY": secret})
        names = [item["provider"] for item in found]
        self.assertIn("ollama", names)
        self.assertIn("siliconflow", names)
        self.assertNotIn(secret, json.dumps(found))

    def test_date_guard_blocks_before_2027_02_01_and_allow_early_permits_mock(self):
        called = 0

        def _mock(task: dict) -> dict:
            nonlocal called
            called += 1
            return _fake_study(task)

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError, "日期硬门禁"):
                compat.execute_compat(
                    providers=["ollama"],
                    repo_root=REPO,
                    out_dir=Path(td) / "out1",
                    execute=True,
                    allow_early=False,
                    runner=_mock,
                    today_fn=lambda: dt.date(2026, 12, 31),
                )
            self.assertEqual(called, 0)

            res = compat.execute_compat(
                providers=["ollama"],
                repo_root=REPO,
                out_dir=Path(td) / "out2",
                execute=True,
                allow_early=True,
                runner=_mock,
                today_fn=lambda: dt.date(2026, 12, 31),
            )
            self.assertEqual(called, 1)
            self.assertEqual(res["calls_used"], 10)
            self.assertTrue((Path(td) / "out2" / "ollama.record.json").is_file())

    def test_budget_cap_stops_cleanly_before_exceeding(self):
        seen: list[str] = []

        def _mock(task: dict) -> dict:
            seen.append(task["vendor"])
            return _fake_study(task, calls=10)

        with tempfile.TemporaryDirectory() as td:
            res = compat.execute_compat(
                providers=["ollama", "gemini", "moonshot"],
                repo_root=REPO,
                out_dir=Path(td) / "out",
                execute=True,
                allow_early=True,
                budget_cap=15,
                runner=_mock,
                today_fn=lambda: dt.date(2027, 2, 1),
            )
        self.assertEqual(seen, ["ollama"])
        self.assertEqual(res["calls_used"], 10)
        statuses = {r["vendor"]: r["status"] for r in res["results"]}
        self.assertEqual(statuses["ollama"], "executed")
        self.assertEqual(statuses["gemini"], "budget_capped")
        self.assertEqual(statuses["moonshot"], "budget_capped")

    def test_rejects_out_dir_inside_cases(self):
        proc = subprocess.run(
            [
                sys.executable,
                str(REPO / "tools" / "run_stage4_compat.py"),
                "--mode",
                "compat",
                "--providers",
                "ollama",
                "--dry-run",
                "--out-dir",
                str(REPO / "cases" / "forbidden-compat-out"),
            ],
            cwd=str(REPO),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cases/", proc.stderr)

    def test_resume_skips_completed_records(self):
        calls = 0

        def _mock(task: dict) -> dict:
            nonlocal calls
            calls += 1
            return _fake_study(task)

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            compat.execute_compat(
                providers=["ollama"],
                repo_root=REPO,
                out_dir=out,
                execute=True,
                allow_early=True,
                runner=_mock,
                today_fn=lambda: dt.date(2027, 2, 1),
            )
            self.assertEqual(calls, 1)
            res2 = compat.execute_compat(
                providers=["ollama"],
                repo_root=REPO,
                out_dir=out,
                execute=True,
                allow_early=True,
                resume=True,
                runner=_mock,
                today_fn=lambda: dt.date(2027, 2, 1),
            )
            self.assertEqual(calls, 1)
            self.assertEqual(res2["results"][0]["status"], "skipped_complete")

    def test_verify_compat_dedupes_vendors_and_rejects_bad_records(self):
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            # 同一厂商 gemini 跑 2 次 → 去重只计 1 次
            (rdir / "gemini-1.record.json").write_text(
                json.dumps(_make_record(reviewer="gemini/gemini-2.5-pro")), encoding="utf-8"
            )
            (rdir / "gemini-2.record.json").write_text(
                json.dumps(_make_record(reviewer="gemini/gemini-4-neon")), encoding="utf-8"
            )
            # ollama 正常通过
            (rdir / "ollama.record.json").write_text(
                json.dumps(_make_record(reviewer="ollama/qwen2.5:14b")), encoding="utf-8"
            )
            # minimax 额度耗尽 → 不计入通过
            (rdir / "minimax.record.json").write_text(
                json.dumps(_make_record(reviewer="minimax/minimax-m4", ok=False, quota_exhausted=True)),
                encoding="utf-8",
            )
            # moonshot 摘要哈希不一致 → 不计入通过
            (rdir / "moonshot.record.json").write_text(
                json.dumps(_make_record(reviewer="moonshot/kimi-k3", digest_sha="wrong-digest")),
                encoding="utf-8",
            )

            audit = compat.verify_compat_directory(rdir, repo_root=REPO)
            self.assertEqual(audit["passed_vendor_count"], 2)
            self.assertEqual(audit["passed_vendors"], ["gemini", "ollama"])
            failed_vendors = {r["vendor"] for r in audit["failed_or_incomplete"]}
            self.assertEqual(failed_vendors, {"minimax", "moonshot"})
            md = compat.render_compat_report_md(audit)
            self.assertIn("去重通过厂商数：2", md)
            self.assertIn("quota_exhausted", md)
            self.assertIn("digest_sha256", md)

    def test_compat_record_loaders_reject_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            dup = rdir / "dup.record.json"
            dup.write_text(
                '{"mode":"dry_run","mode":"live","blind":true,"case":"i2c-pullup-min"}',
                encoding="utf-8",
            )
            self.assertFalse(compat._is_record_complete_for(dup, "gemini/gemini-2.5-pro", ["I1"], "i2c-pullup-min"))
            audit = compat.verify_compat_directory(rdir, repo_root=REPO)
            self.assertEqual(audit["passed_vendor_count"], 0)
            self.assertIn("ValueError", audit["failed_or_incomplete"][0]["reasons"][0])


if __name__ == "__main__":
    unittest.main()
