"""阶段 4 全流程离线演练：14 案例 staged → 合成合法记录/预检 → 门禁合并 → 幂等。

所有写操作仅在临时目录的 ``cases/`` 副本上完成，不修改仓库真实案例，不调用 API。
"""

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_crosscheck_expansion as expansion  # noqa: E402
import merge_expansion_candidates as merger  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    VALID_VERDICTS,
    assertion_spec_sha256,
    build_blind_digest,
    prompt_fingerprint,
)
from assertboard.engine import load_assertions  # noqa: E402
from assertboard.llm.preflight import PROBE_PROMPT_VERSION  # noqa: E402


class TestStage4PipelineRehearsal(unittest.TestCase):
    def test_full_14_case_merge_only_in_temp_copy(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            stage = tmp / "stage"
            manifest = expansion.stage_candidates(stage)
            manifest_path = stage / "manifest.json"
            reviewers = list(manifest["reviewers"])
            self.assertEqual(len(reviewers), 5)
            self.assertEqual(manifest["summary"]["candidates"], 75)

            repo = tmp / "repo"
            records = tmp / "records"
            records.mkdir()
            base_by_case = {}
            for target in manifest["targets"]:
                case = target["case"]
                src = ROOT / "cases" / case / "assertions.json"
                dst = repo / "cases" / case / "assertions.json"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                base_doc = json.loads(dst.read_text(encoding="utf-8"))
                base_by_case[case] = list(base_doc["assertions"])

                afile = stage / target["assertions_file"]
                meta, assertions = load_assertions(str(afile))
                by_id = {a.id: a for a in assertions}
                candidate_ids = list(target["candidate_ids"])
                specs = {
                    cid: assertion_spec_sha256(by_id[cid]) for cid in candidate_ids
                }
                digest = hashlib.sha256(
                    build_blind_digest(
                        str(repo / "cases" / case),
                        meta.get("project") if isinstance(meta, dict) else None,
                    ).encode("utf-8")
                ).hexdigest()[:16]
                calls = [
                    {
                        "assertion_id": cid,
                        "reviewer": rv,
                        "ok": True,
                        "verdict": VALID_VERDICTS[0],
                        "attempts": 1,
                        "reused": False,
                    }
                    for cid in candidate_ids
                    for rv in reviewers
                ]
                record = {
                    "mode": "live",
                    "blind": True,
                    "case": case,
                    "prompt_version": BLIND_PROMPT_VERSION,
                    "prompt_sha256": prompt_fingerprint(blind=True),
                    "digest_sha256": digest,
                    "assertion_file": target["assertions_file"],
                    "assertions_sha256": target["assertions_sha256"],
                    "reviewed_ids": candidate_ids,
                    "reviewers": reviewers,
                    "assertion_specs_sha256": specs,
                    "calls": calls,
                    "real_model_calls": len(calls),
                    "summary": {
                        "reviewed": len(candidate_ids),
                        "consensus": len(candidate_ids),
                        "disputed": 0,
                        "suspect": 0,
                        "suspect_flagged": 0,
                        "incomplete": 0,
                        "failed": 0,
                        "skipped": 0,
                        "escalated": 0,
                    },
                }
                (records / f"{case}.record.json").write_text(
                    json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            preflight = tmp / "preflight.json"
            preflight.write_text(
                json.dumps(
                    {
                        "probe_version": PROBE_PROMPT_VERSION,
                        "ok": True,
                        "failed": 0,
                        "quota_exhausted": [],
                        "results": [{"reviewer": rv, "ok": True} for rv in reviewers],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            report = merger.merge_candidates(
                manifest_path,
                records,
                preflight_path=preflight,
                root=repo,
                verify_digest=True,
            )
            self.assertEqual(report["summary"]["cases"], 14)
            self.assertEqual(report["summary"]["total_candidates"], 75)
            self.assertEqual(report["summary"]["added"], 75)
            self.assertEqual(report["summary"]["skipped_existing"], 0)
            for target in manifest["targets"]:
                case = target["case"]
                merged_doc = json.loads(
                    (repo / "cases" / case / "assertions.json").read_text(
                        encoding="utf-8"
                    )
                )
                base = base_by_case[case]
                self.assertEqual(merged_doc["assertions"][: len(base)], base)
                tail_ids = [
                    a["id"]
                    for a in merged_doc["assertions"][len(base) :]
                ]
                self.assertEqual(tail_ids, list(target["candidate_ids"]))
                _meta, parsed = load_assertions(
                    str(repo / "cases" / case / "assertions.json")
                )
                self.assertEqual(
                    len(parsed), len(base) + len(target["candidate_ids"])
                )

            again = merger.merge_candidates(
                manifest_path,
                records,
                preflight_path=preflight,
                root=repo,
                verify_digest=True,
            )
            self.assertEqual(again["summary"]["added"], 0)
            self.assertEqual(again["summary"]["skipped_existing"], 75)


if __name__ == "__main__":
    unittest.main()