"""阶段 4 扩面盲审记录完整性校验器测试（纯离线）。"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_expansion_records as guard  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    assertion_spec_sha256,
    prompt_fingerprint,
)
from assertboard.engine import load_assertions  # noqa: E402
from assertboard.llm.preflight import PROBE_PROMPT_VERSION  # noqa: E402

REVIEWERS = ["deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra"]


class TestExpansionRecordsGuard(unittest.TestCase):
    def _make(self, tmp: Path):
        stage = tmp / "stage"
        stage.mkdir()
        doc = {
            "case": "demo",
            "project": {"name": "demo"},
            "assertions": [
                {
                    "id": "X-1",
                    "kind": "component_count",
                    "description": "器件数应为 2",
                    "params": {"count": 2},
                    "source": "intent.md",
                },
                {
                    "id": "X-2",
                    "kind": "component_count",
                    "description": "器件数应为 3",
                    "params": {"count": 3},
                    "source": "intent.md",
                },
            ],
        }
        afile = stage / "demo.assertions.json"
        raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        afile.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        manifest = {
            "schema": 1,
            "reviewers": REVIEWERS,
            "targets": [
                {
                    "case": "demo",
                    "assertions_file": afile.name,
                    "assertions_sha256": sha,
                    "candidate_ids": ["X-1", "X-2"],
                }
            ],
        }
        mpath = stage / "manifest.json"
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        _meta, assertions = load_assertions(str(afile))
        specs = {a.id: assertion_spec_sha256(a) for a in assertions}
        record = {
            "mode": "live",
            "blind": True,
            "case": "demo",
            "prompt_version": BLIND_PROMPT_VERSION,
            "prompt_sha256": prompt_fingerprint(blind=True),
            "digest_sha256": "0123456789abcdef",
            "assertion_file": afile.name,
            "assertions_sha256": sha,
            "reviewed_ids": ["X-1", "X-2"],
            "reviewers": list(REVIEWERS),
            "assertion_specs_sha256": specs,
            "calls": [
                {
                    "assertion_id": aid,
                    "reviewer": rv,
                    "ok": True,
                    "verdict": "PASS",
                    "skipped_reason": "",
                    "error": "",
                }
                for aid in ("X-1", "X-2")
                for rv in REVIEWERS
            ],
        }
        records = tmp / "records"
        records.mkdir()
        rpath = records / "demo.record.json"
        rpath.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return mpath, records, record

    def test_complete_records_pass_and_report_json(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            report, errors = guard.verify_records(mpath, records)
            self.assertEqual(errors, [])
            s = report["summary"]
            self.assertTrue(s["all_complete"])
            self.assertEqual(s["cases"], 1)
            self.assertEqual(s["cases_complete"], 1)
            self.assertEqual(s["expected_calls"], 4)
            self.assertEqual(s["ok_calls"], 4)
            out = tmp / "report.json"
            rc = guard.main([
                "--manifest", str(mpath),
                "--records-dir", str(records),
                "--json", str(out),
            ])
            self.assertEqual(rc, 0)
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(saved["summary"]["all_complete"])

    def test_missing_or_failed_calls_are_reported(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["calls"] = record["calls"][:-1]  # 少一个调用位
            record["calls"][0]["ok"] = False
            record["calls"][0]["error"] = "HTTP 500"
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            s = report["summary"]
            self.assertFalse(s["all_complete"])
            self.assertEqual(s["missing_calls"], 1)
            self.assertEqual(s["failed_calls"], 1)
            self.assertEqual(s["ok_calls"], 2)
            joined = "\n".join(errors)
            self.assertIn("调用失败", joined)
            self.assertIn("缺少调用记录", joined)
            rc = guard.main(["--manifest", str(mpath), "--records-dir", str(records)])
            self.assertEqual(rc, 1)

    def test_binding_mismatch_and_non_blind_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["assertions_sha256"] = "0" * 64
            record["assertion_specs_sha256"]["X-1"] = "0" * 16
            record["blind"] = False
            record["prompt_version"] = "crosscheck-blind-prompt/0"
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            self.assertFalse(report["summary"]["all_complete"])
            joined = "\n".join(errors)
            self.assertIn("assertions_sha256 与 manifest 不一致", joined)
            self.assertIn("规格指纹不一致", joined)
            self.assertIn("blind 必须为 true", joined)
            self.assertIn("提示词版本不一致", joined)

    def test_optional_preflight_archive_must_be_all_ready(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            good = {
                "probe_version": PROBE_PROMPT_VERSION,
                "ok": True,
                "probed": len(REVIEWERS),
                "passed": len(REVIEWERS),
                "failed": 0,
                "quota_exhausted": [],
                "results": [
                    {"reviewer": rv, "ok": True, "error": "", "quota_exhausted": False}
                    for rv in REVIEWERS
                ],
            }
            good_path = tmp / "preflight-good.json"
            good_path.write_text(json.dumps(good), encoding="utf-8")
            report, errors = guard.verify_records(mpath, records, good_path)
            self.assertEqual(errors, [])
            self.assertTrue(report["preflight"]["ok"])
            self.assertTrue(report["summary"]["all_complete"])

            bad = dict(good)
            bad["ok"] = False
            bad["passed"] = 1
            bad["failed"] = 1
            bad["quota_exhausted"] = [REVIEWERS[1]]
            bad["results"] = [
                {"reviewer": REVIEWERS[0], "ok": True, "error": "", "quota_exhausted": False},
                {
                    "reviewer": REVIEWERS[1],
                    "ok": False,
                    "error": "HTTP 402",
                    "quota_exhausted": True,
                },
            ]
            bad_path = tmp / "preflight-bad.json"
            bad_path.write_text(json.dumps(bad), encoding="utf-8")
            report2, errors2 = guard.verify_records(mpath, records, bad_path)
            joined = "\n".join(errors2)
            self.assertFalse(report2["preflight"]["ok"])
            self.assertFalse(report2["summary"]["all_complete"])
            self.assertIn("预检总状态 ok 不为 true", joined)
            self.assertIn("余额/配额不足", joined)
            self.assertIn("预检未通过", joined)

            missing_path = tmp / "no-such-preflight.json"
            _report3, errors3 = guard.verify_records(mpath, records, missing_path)
            self.assertIn("预检文件不存在", "\n".join(errors3))

    def test_reviewed_ids_and_assertion_file_binding_are_enforced(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["assertion_file"] = "other.assertions.json"
            record["reviewed_ids"] = ["X-1", "X-2", "X-99"]
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            _report, errors = guard.verify_records(mpath, records)
            joined = "\n".join(errors)
            self.assertIn("assertion_file 与 manifest 不一致", joined)
            self.assertIn("reviewed_ids 与 manifest.candidate_ids 不一致", joined)

            record.pop("reviewed_ids")
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            _report2, errors2 = guard.verify_records(mpath, records)
            self.assertIn("缺少 reviewed_ids 数组", "\n".join(errors2))

    def test_prompt_sha256_must_match_current_blind_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["prompt_sha256"] = "0" * 12
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            self.assertFalse(report["summary"]["all_complete"])
            self.assertIn("提示词指纹不一致", "\n".join(errors))

    def test_tampered_staged_assertions_and_missing_record(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            stage = mpath.parent
            afile = stage / "demo.assertions.json"
            afile.write_text(afile.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            (records / "demo.record.json").unlink()
            report, errors = guard.verify_records(mpath, records)
            joined = "\n".join(errors)
            self.assertIn("sha256 与 manifest 不一致", joined)
            self.assertIn("缺少记录文件", joined)
            self.assertFalse(report["summary"]["all_complete"])


if __name__ == "__main__":
    unittest.main()