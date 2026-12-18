"""阶段 2 盲审扩面候选断言守护测试（纯离线）。"""

import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_crosscheck_expansion as expansion  # noqa: E402


class TestCrosscheckExpansion(unittest.TestCase):
    def test_candidates_are_valid_and_target_open_gaps(self):
        errors = expansion.validate_candidates()
        self.assertEqual(errors, [])
        data = expansion._load_json(expansion.DEFAULT_CANDIDATES)
        gaps = expansion._open_gap_kinds()
        kinds = {
            a["kind"] for t in data["targets"] for a in t["assertions"]
        }
        self.assertEqual(kinds - gaps, set())
        self.assertGreaterEqual(len(kinds), 65)
        self.assertEqual(sum(len(t["assertions"]) for t in data["targets"]), 75)

    def test_verification_archive_matches_current_runs(self):
        result = expansion.build_verification()
        self.assertTrue(result["summary"]["all_ok"])
        self.assertEqual(result["coverage_status"], "staged_not_merged")
        self.assertEqual(result["summary"]["cases"], 14)
        self.assertEqual(result["summary"]["assertions"], 75)
        self.assertEqual(len(result["summary"]["open_gap_kinds"]), 65)
        archived = expansion._load_json(expansion.DEFAULT_OUT)
        self.assertEqual(archived, result)
        for target in result["targets"]:
            self.assertTrue(target["existing_unchanged"])
            self.assertTrue(target["all_decidable"])
            self.assertTrue(target["all_evidence_substantive"])
            self.assertEqual(
                target["merged_total"] - target["base_total"], len(target["candidates"])
            )

    def test_evidence_substantive_requires_quantified_evidence(self):
        self.assertFalse(expansion.evidence_substantive(""))
        self.assertFalse(expansion.evidence_substantive("原理图网表核对 VIN 的禁止成员"))
        self.assertTrue(expansion.evidence_substantive("核对 3 个禁止成员"))
        self.assertTrue(expansion.evidence_substantive("间距 0.35 mm >= 0.2 mm"))

    def test_validate_rejects_bad_kind_duplicate_and_missing_source(self):
        bad = copy.deepcopy(expansion._load_json(expansion.DEFAULT_CANDIDATES))
        first = bad["targets"][0]["assertions"][0]
        first["kind"] = "pcb_track_width"  # 已覆盖，不是开放缺口
        first["source"] = "随手写的"
        bad["targets"][0]["assertions"][1]["id"] = first["id"]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(bad, f, ensure_ascii=False)
            errors = expansion.validate_candidates(p)
        text = "\n".join(errors)
        self.assertIn("不是当前 no_local_case 缺口", text)
        self.assertIn("source 未追溯到", text)
        self.assertIn("候选 ID 冲突", text)

    def test_stage_candidates_writes_merged_assertions_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            manifest = expansion.stage_candidates(out)
            self.assertEqual(
                manifest["summary"],
                {
                    "cases": 14,
                    "candidates": 75,
                    "base_calls": 375,
                    "worst_case_calls_with_conflict_recheck": 750,
                    "preflight_calls": 5,
                },
            )
            self.assertEqual(
                manifest["reviewers"],
                [
                    "deepseek/deepseek-chat",
                    "zeoapi/gpt-6.2-astra",
                    "minimax/minimax-m4",
                    "moonshot/kimi-k3",
                    "gemini/gemini-4-neon",
                ],
            )
            self.assertTrue((out / "manifest.json").is_file())
            for target in manifest["targets"]:
                path = out / target["assertions_file"]
                raw = path.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), target["assertions_sha256"])
                doc = json.loads(raw.decode("utf-8"))
                self.assertEqual(len(doc["assertions"]), target["merged_total"])
                ids = {a["id"] for a in doc["assertions"]}
                self.assertTrue(set(target["candidate_ids"]) <= ids)
                self.assertEqual(target["candidate_count"], len(target["candidate_ids"]))
                self.assertEqual(target["base_calls"], target["candidate_count"] * 5)
                for value in (doc.get("project") or {}).values():
                    if isinstance(value, str) and value:
                        self.assertTrue(Path(value).is_absolute(), value)

    def test_stage_dir_rejects_check_mode_combination(self):
        with redirect_stdout(io.StringIO()):
            code = expansion.main(["--check", "--stage-dir", "unused"])
        self.assertEqual(code, 2)

    def test_check_mode_passes_on_committed_archive(self):
        self.assertEqual(expansion.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()