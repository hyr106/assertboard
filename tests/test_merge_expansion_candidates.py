"""暂存候选合并工具测试（仅操作临时目录，纯离线）。"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_expansion_records as records_guard  # noqa: E402
import merge_expansion_candidates as merger  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    assertion_spec_sha256,
    prompt_fingerprint,
)
from assertboard.engine import load_assertions  # noqa: E402

REVIEWERS = ["deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra"]


class TestMergeExpansionCandidates(unittest.TestCase):
    def _make(self, tmp: Path, *, record_ok: bool = True):
        base_assertion = {
            "id": "BASE-1",
            "kind": "component_count",
            "description": "基础断言",
            "params": {"count": 2},
            "source": "intent.md",
        }
        cand1 = {
            "id": "X-1",
            "kind": "component_count",
            "description": "候选 1",
            "params": {"count": 2},
            "source": "intent.md §1",
        }
        cand2 = {
            "id": "X-2",
            "kind": "component_count",
            "description": "候选 2",
            "params": {"count": 2},
            "source": "intent.md §2",
        }
        root = tmp / "repo"
        case_dir = root / "cases" / "demo"
        case_dir.mkdir(parents=True)
        base_doc = {"case": "demo", "project": {"name": "demo"}, "assertions": [base_assertion]}
        (case_dir / "assertions.json").write_text(
            json.dumps(base_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        stage = tmp / "stage"
        stage.mkdir()
        staged_doc = {
            "case": "demo",
            "project": {"name": "demo"},
            "assertions": [base_assertion, cand1, cand2],
        }
        staged_path = stage / "demo.assertions.json"
        raw = (json.dumps(staged_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        staged_path.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        manifest = {
            "schema": 1,
            "reviewers": REVIEWERS,
            "targets": [
                {
                    "case": "demo",
                    "assertions_file": staged_path.name,
                    "assertions_sha256": sha,
                    "candidate_ids": ["X-1", "X-2"],
                }
            ],
        }
        mpath = stage / "manifest.json"
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        _meta, assertions = load_assertions(str(staged_path))
        specs = {a.id: assertion_spec_sha256(a) for a in assertions if a.id.startswith("X-")}
        calls = [
            {
                "assertion_id": aid,
                "reviewer": rv,
                "ok": record_ok,
                "verdict": "PASS" if record_ok else "",
                "skipped_reason": "",
                "error": "" if record_ok else "HTTP 500",
                "attempts": 1,
                "reused": False,
            }
            for aid in ("X-1", "X-2")
            for rv in REVIEWERS
        ]
        record = {
            "mode": "live",
            "blind": True,
            "case": "demo",
            "prompt_version": BLIND_PROMPT_VERSION,
            "prompt_sha256": prompt_fingerprint(blind=True),
            "digest_sha256": "0123456789abcdef",
            "assertion_file": staged_path.name,
            "assertions_sha256": sha,
            "reviewed_ids": ["X-1", "X-2"],
            "reviewers": list(REVIEWERS),
            "assertion_specs_sha256": specs,
            "calls": calls,
            "real_model_calls": len(calls),
            "summary": {
                "reviewed": 2,
                "consensus": 2 if record_ok else 0,
                "disputed": 0,
                "suspect": 0,
                "suspect_flagged": 0,
                "incomplete": 0,
                "failed": 0 if record_ok else 2,
                "skipped": 0,
                "escalated": 0,
            },
        }
        records = tmp / "records"
        records.mkdir()
        (records / "demo.record.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return root, mpath, records

    def test_refuses_when_records_are_incomplete(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp, record_ok=False)
            case_path = root / "cases" / "demo" / "assertions.json"
            before = case_path.read_text(encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                merger.merge_candidates(mpath, records, root=root)
            self.assertIn("记录校验未通过", str(ctx.exception))
            self.assertEqual(case_path.read_text(encoding="utf-8"), before)
            rc = merger.main([
                "--manifest", str(mpath),
                "--records-dir", str(records),
                "--root", str(root),
            ])
            self.assertEqual(rc, 1)

    def test_dry_run_then_merge_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            case_path = root / "cases" / "demo" / "assertions.json"
            before = case_path.read_text(encoding="utf-8")
            before_sha = hashlib.sha256(case_path.read_bytes()).hexdigest()

            dry = merger.merge_candidates(mpath, records, root=root, dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["summary"]["would_add"], 2)
            self.assertEqual(dry["summary"]["added"], 0)
            self.assertEqual(case_path.read_text(encoding="utf-8"), before)
            self.assertEqual(dry["targets"][0]["sha256_before"], before_sha)
            planned_sha = dry["targets"][0]["sha256_after"]
            self.assertNotEqual(planned_sha, before_sha)

            merged = merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(merged["summary"]["added"], 2)
            self.assertEqual(merged["summary"]["skipped_existing"], 0)
            self.assertEqual(merged["targets"][0]["sha256_before"], before_sha)
            self.assertEqual(merged["targets"][0]["sha256_after"], planned_sha)
            self.assertEqual(
                hashlib.sha256(case_path.read_bytes()).hexdigest(), planned_sha
            )
            doc = json.loads(case_path.read_text(encoding="utf-8"))
            self.assertEqual([a["id"] for a in doc["assertions"]], ["BASE-1", "X-1", "X-2"])

            again = merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(again["summary"]["added"], 0)
            self.assertEqual(again["summary"]["skipped_existing"], 2)
            self.assertEqual(again["targets"][0]["sha256_before"], planned_sha)
            self.assertEqual(again["targets"][0]["sha256_after"], planned_sha)
            doc2 = json.loads(case_path.read_text(encoding="utf-8"))
            self.assertEqual(doc2, doc)

    def test_conflicting_existing_candidate_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            case_path = root / "cases" / "demo" / "assertions.json"
            doc = json.loads(case_path.read_text(encoding="utf-8"))
            doc["assertions"].append({
                "id": "X-1",
                "kind": "component_count",
                "description": "已有但描述不同",
                "params": {"count": 2},
                "source": "intent.md §1",
            })
            case_path.write_text(
                json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            before = case_path.read_text(encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                merger.merge_candidates(mpath, records, root=root)
            self.assertIn("内容不同", str(ctx.exception))
            self.assertEqual(case_path.read_text(encoding="utf-8"), before)

    def test_conflict_in_later_case_leaves_earlier_case_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = tmp / "repo"
            stage = tmp / "stage"
            records = tmp / "records"
            stage.mkdir()
            records.mkdir()
            targets = []
            for case, conflict in (("a", False), ("b", True)):
                base = {
                    "id": "BASE-1",
                    "kind": "component_count",
                    "description": "基础断言",
                    "params": {"count": 2},
                    "source": "intent.md",
                }
                cand = {
                    "id": "X-1",
                    "kind": "component_count",
                    "description": f"{case} 候选",
                    "params": {"count": 2},
                    "source": "intent.md §1",
                }
                case_dir = root / "cases" / case
                case_dir.mkdir(parents=True)
                existing = [base]
                if conflict:
                    existing.append({**cand, "description": "已有但内容不同"})
                (case_dir / "assertions.json").write_text(
                    json.dumps(
                        {"case": case, "project": {"name": case}, "assertions": existing},
                        ensure_ascii=False,
                        indent=2,
                    ) + "\n",
                    encoding="utf-8",
                )
                staged_path = stage / f"{case}.assertions.json"
                raw = (
                    json.dumps(
                        {
                            "case": case,
                            "project": {"name": case},
                            "assertions": [base, cand],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ) + "\n"
                ).encode("utf-8")
                staged_path.write_bytes(raw)
                sha = hashlib.sha256(raw).hexdigest()
                targets.append(
                    {
                        "case": case,
                        "assertions_file": staged_path.name,
                        "assertions_sha256": sha,
                        "candidate_ids": ["X-1"],
                    }
                )
                _meta, assertions = load_assertions(str(staged_path))
                specs = {
                    a.id: assertion_spec_sha256(a)
                    for a in assertions
                    if a.id == "X-1"
                }
                record = {
                    "mode": "live",
                    "blind": True,
                    "case": case,
                    "prompt_version": BLIND_PROMPT_VERSION,
                    "prompt_sha256": prompt_fingerprint(blind=True),
                    "digest_sha256": "0123456789abcdef",
                    "assertion_file": staged_path.name,
                    "assertions_sha256": sha,
                    "reviewed_ids": ["X-1"],
                    "reviewers": list(REVIEWERS),
                    "assertion_specs_sha256": specs,
                    "calls": [
                        {
                            "assertion_id": "X-1",
                            "reviewer": rv,
                            "ok": True,
                            "verdict": "PASS",
                            "attempts": 1,
                            "reused": False,
                        }
                        for rv in REVIEWERS
                    ],
                    "real_model_calls": len(REVIEWERS),
                    "summary": {
                        "reviewed": 1,
                        "consensus": 1,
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
            mpath = stage / "manifest.json"
            mpath.write_text(
                json.dumps(
                    {"schema": 1, "reviewers": REVIEWERS, "targets": targets},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            before_a = (root / "cases" / "a" / "assertions.json").read_text(
                encoding="utf-8"
            )
            before_b = (root / "cases" / "b" / "assertions.json").read_text(
                encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(
                (root / "cases" / "a" / "assertions.json").read_text(encoding="utf-8"),
                before_a,
            )
            self.assertEqual(
                (root / "cases" / "b" / "assertions.json").read_text(encoding="utf-8"),
                before_b,
            )
            self.assertEqual(list(root.rglob("*.merge.tmp")), [])

    def test_base_assertion_drift_after_staging_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            case_path = root / "cases" / "demo" / "assertions.json"
            doc = json.loads(case_path.read_text(encoding="utf-8"))
            doc["assertions"][0]["description"] = "staged 之后被修改的基础断言"
            case_path.write_text(
                json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            before = case_path.read_text(encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                merger.merge_candidates(mpath, records, root=root)
            self.assertIn("基础断言集与 staged 合并集不一致", str(ctx.exception))
            self.assertEqual(case_path.read_text(encoding="utf-8"), before)

    def test_verify_digest_flag_wires_digest_recompute_into_merge(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            case_path = root / "cases" / "demo" / "assertions.json"
            before = case_path.read_text(encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                merger.merge_candidates(
                    mpath, records, root=root, verify_digest=True
                )
            self.assertIn("计算盲审摘要指纹失败", str(ctx.exception))
            self.assertEqual(case_path.read_text(encoding="utf-8"), before)

    def test_guard_accepts_matching_records(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records = self._make(tmp)[1:]
            report, errors = records_guard.verify_records(mpath, records)
            self.assertEqual(errors, [])
            self.assertTrue(report["summary"]["all_complete"])


    def test_failed_temp_validation_cleans_up_temp_file(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            before = (root / "cases" / "demo" / "assertions.json").read_text(
                encoding="utf-8"
            )
            with mock.patch(
                "assertboard.engine.load_assertions",
                side_effect=RuntimeError("boom"),
            ):
                with self.assertRaises(ValueError):
                    merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(
                (root / "cases" / "demo" / "assertions.json").read_text(
                    encoding="utf-8"
                ),
                before,
            )
            leftovers = list(root.rglob("*.merge.tmp"))
            self.assertEqual(leftovers, [])

        # 第二阶段第 2 个文件 os.replace 失败时，第 1 个已替换文件必须回滚且不留临时文件
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root = tmp / "repo"
            stage = tmp / "stage"
            records = tmp / "records"
            stage.mkdir()
            records.mkdir()
            targets = []
            before_texts = {}
            for case in ("a", "b"):
                cand_id = f"X-{case.upper()}"
                base = {
                    "id": "BASE-1", "kind": "component_count",
                    "description": "基础断言", "params": {"count": 2}, "source": "intent.md",
                }
                cand = {
                    "id": cand_id, "kind": "component_count",
                    "description": f"{case} 候选", "params": {"count": 2}, "source": "intent.md §1",
                }
                case_dir = root / "cases" / case
                case_dir.mkdir(parents=True)
                txt = json.dumps(
                    {"case": case, "project": {"name": case}, "assertions": [base]},
                    ensure_ascii=False, indent=2,
                ) + "\n"
                (case_dir / "assertions.json").write_text(txt, encoding="utf-8")
                before_texts[case] = txt
                staged_path = stage / f"{case}.assertions.json"
                raw = (
                    json.dumps(
                        {"case": case, "project": {"name": case}, "assertions": [base, cand]},
                        ensure_ascii=False, indent=2,
                    ) + "\n"
                ).encode("utf-8")
                staged_path.write_bytes(raw)
                sha = hashlib.sha256(raw).hexdigest()
                targets.append({
                    "case": case, "assertions_file": staged_path.name,
                    "assertions_sha256": sha, "candidate_ids": [cand_id],
                })
                _meta, assertions = load_assertions(str(staged_path))
                specs = {a.id: assertion_spec_sha256(a) for a in assertions if a.id == cand_id}
                record = {
                    "mode": "live", "blind": True, "case": case,
                    "prompt_version": BLIND_PROMPT_VERSION,
                    "prompt_sha256": prompt_fingerprint(blind=True),
                    "digest_sha256": "0123456789abcdef",
                    "assertion_file": staged_path.name, "assertions_sha256": sha,
                    "reviewed_ids": [cand_id], "reviewers": list(REVIEWERS),
                    "assertion_specs_sha256": specs,
                    "calls": [
                        {"assertion_id": cand_id, "reviewer": rv, "ok": True,
                         "verdict": "PASS", "attempts": 1, "reused": False}
                        for rv in REVIEWERS
                    ],
                    "real_model_calls": len(REVIEWERS),
                    "summary": {
                        "reviewed": 1, "consensus": 1, "disputed": 0, "suspect": 0,
                        "suspect_flagged": 0, "incomplete": 0, "failed": 0,
                        "skipped": 0, "escalated": 0,
                    },
                }
                (records / f"{case}.record.json").write_text(
                    json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            mpath = stage / "manifest.json"
            mpath.write_text(
                json.dumps({"schema": 1, "reviewers": REVIEWERS, "targets": targets}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            real_replace = merger.os.replace
            calls = {"n": 0}

            def flaky_replace(src, dst):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("locked by another process")
                return real_replace(src, dst)

            with mock.patch.object(merger.os, "replace", side_effect=flaky_replace):
                with self.assertRaises(ValueError) as ctx:
                    merger.merge_candidates(mpath, records, root=root)
            self.assertIn("回滚", str(ctx.exception))
            for case in ("a", "b"):
                self.assertEqual(
                    (root / "cases" / case / "assertions.json").read_text(encoding="utf-8"),
                    before_texts[case],
                )
            self.assertEqual(list(root.rglob("*.merge.tmp")), [])

        # 预先存在的同名诱饵文件 assertions.json.merge.tmp 不被覆盖也不被清理（改用唯一 mkstemp 临时文件）
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            decoy = root / "cases" / "demo" / "assertions.json.merge.tmp"
            decoy.write_text("DECOY-DO-NOT-TOUCH", encoding="utf-8")
            rep = merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(rep["summary"]["added"], 2)
            self.assertEqual(decoy.read_text(encoding="utf-8"), "DECOY-DO-NOT-TOUCH")
            self.assertEqual(list(root.rglob("*.merge.tmp")), [decoy])

        # finally 清理临时文件抛 OSError 不影响已成功的合并
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            real_unlink = Path.unlink

            def unlink_fail_for_mergetmp(self_p, *a, **kw):
                if self_p.name.endswith(".merge.tmp"):
                    raise OSError("simulated lock on cleanup")
                return real_unlink(self_p, *a, **kw)

            with mock.patch.object(Path, "unlink", unlink_fail_for_mergetmp):
                rep_u = merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(rep_u["summary"]["added"], 2)

    def test_cli_json_report_writes_complete_file_without_temp_leftovers(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            out = tmp / "merge-report.json"
            rc = merger.main(
                [
                    "--manifest",
                    str(mpath),
                    "--records-dir",
                    str(records),
                    "--root",
                    str(root),
                    "--json",
                    str(out),
                ]
            )
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["added"], 2)
            leftovers = [p.name for p in tmp.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

        # --json 指向目录等不可写目标时不抛裸 traceback，返回退出码 1（dry-run 不改案例）
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            before = (root / "cases" / "demo" / "assertions.json").read_bytes()
            rc_bad = merger.main(
                [
                    "--manifest", str(mpath),
                    "--records-dir", str(records),
                    "--root", str(root),
                    "--dry-run",
                    "--json", str(tmp),  # 目录路径，写入必抛 OSError
                ]
            )
            self.assertEqual(rc_bad, 1)
            self.assertEqual(
                (root / "cases" / "demo" / "assertions.json").read_bytes(), before
            )
            # 合并本身已成功的场景下报告写失败同样返回 1，但断言确实已并入（保持幂等）
            rc_merged_bad_report = merger.main(
                [
                    "--manifest", str(mpath),
                    "--records-dir", str(records),
                    "--root", str(root),
                    "--json", str(tmp),
                ]
            )
            self.assertEqual(rc_merged_bad_report, 1)
            # 幂等重跑（不带坏 --json）返回 0 且不重复添加
            rc_again = merger.main(
                [
                    "--manifest", str(mpath),
                    "--records-dir", str(records),
                    "--root", str(root),
                ]
            )
            self.assertEqual(rc_again, 0)


        # 批次 P：--json 不得覆盖 staged 输入断言集或 source_candidates 候选档案，拒绝在任何写盘前发生
        import contextlib as _ctx_m
        import io as _io_m

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            staged_p = mpath.parent / "demo.assertions.json"
            staged_raw = staged_p.read_bytes()
            case_raw = (root / "cases" / "demo" / "assertions.json").read_bytes()
            err_buf_s = _io_m.StringIO()
            with _ctx_m.redirect_stderr(err_buf_s):
                rc_s = merger.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--root", str(root), "--json", str(staged_p),
                ])
            self.assertEqual(rc_s, 1)
            self.assertIn("staged 断言集", err_buf_s.getvalue())
            self.assertEqual(staged_p.read_bytes(), staged_raw)
            self.assertEqual((root / "cases" / "demo" / "assertions.json").read_bytes(), case_raw)

            cand_file = mpath.parent / "candidates-archive.json"
            cand_file.write_text('{"targets": []}\n', encoding="utf-8")
            cand_raw = cand_file.read_bytes()
            m_doc = json.loads(mpath.read_text(encoding="utf-8"))
            m_doc["source_candidates"] = cand_file.name  # 相对 manifest 目录
            mpath.write_text(json.dumps(m_doc, ensure_ascii=False), encoding="utf-8")
            err_buf_c = _io_m.StringIO()
            with _ctx_m.redirect_stderr(err_buf_c):
                rc_c = merger.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--root", str(root), "--json", str(cand_file),
                ])
            self.assertEqual(rc_c, 1)
            self.assertIn("source_candidates 候选档案", err_buf_c.getvalue())
            self.assertEqual(cand_file.read_bytes(), cand_raw)
            self.assertEqual((root / "cases" / "demo" / "assertions.json").read_bytes(), case_raw)

            # 严格 JSON 原子写：NaN/Infinity 抛 ValueError 且保留旧报告、不留临时文件；正常负载可写
            strict_rep = tmp / "strict-merge-report.json"
            strict_rep.write_bytes(b'{"old": true}\n')
            for bad_v in (float("nan"), float("inf"), float("-inf")):
                with self.assertRaises(ValueError):
                    merger._write_json_atomic(strict_rep, {"nested": {"x": bad_v}})
                self.assertEqual(strict_rep.read_bytes(), b'{"old": true}\n')
            self.assertEqual([p.name for p in tmp.iterdir() if p.name.endswith(".tmp")], [])
            merger._write_json_atomic(strict_rep, {"ok": True, "items": [1, 2]})
            self.assertEqual(
                json.loads(strict_rep.read_text(encoding="utf-8")),
                {"ok": True, "items": [1, 2]},
            )

            # 向后兼容：不传 extra_protected 直接调用 _guard_report_output 仍保护 manifest 且允许常规路径
            with self.assertRaises(ValueError):
                merger._guard_report_output(
                    str(mpath), manifest_path=mpath, preflight_path=None,
                    records_dir=records, root=root, cases=["demo"],
                )
            merger._guard_report_output(
                str(tmp / "plain-report.json"), manifest_path=mpath, preflight_path=None,
                records_dir=records, root=root, cases=["demo"],
            )


        # 批次 Q：带 UTF-8 BOM 的 manifest / 记录 / staged 断言集（经记事本另存场景）均可正常解析合并
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            staged_p = mpath.parent / "demo.assertions.json"
            staged_bom_raw = b"\xef\xbb\xbf" + staged_p.read_bytes()
            staged_p.write_bytes(staged_bom_raw)
            staged_bom_sha = hashlib.sha256(staged_bom_raw).hexdigest()

            m_doc = json.loads(mpath.read_text(encoding="utf-8"))
            m_doc["targets"][0]["assertions_sha256"] = staged_bom_sha
            mpath.write_bytes(
                b"\xef\xbb\xbf" + json.dumps(m_doc, ensure_ascii=False, indent=2).encode("utf-8")
            )
            rec_p = records / "demo.record.json"
            r_doc = json.loads(rec_p.read_text(encoding="utf-8"))
            r_doc["assertions_sha256"] = staged_bom_sha
            rec_p.write_bytes(
                b"\xef\xbb\xbf" + json.dumps(r_doc, ensure_ascii=False, indent=2).encode("utf-8")
            )

            with _ctx_m.redirect_stdout(_io_m.StringIO()), _ctx_m.redirect_stderr(_io_m.StringIO()):
                rc_bom_m = merger.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--root", str(root),
                ])
            self.assertEqual(rc_bom_m, 0)
            out_case_raw = (root / "cases" / "demo" / "assertions.json").read_bytes()
            self.assertFalse(out_case_raw.startswith(b"\xef\xbb\xbf"))
            out_case_doc = json.loads(out_case_raw.decode("utf-8"))
            self.assertEqual([a["id"] for a in out_case_doc["assertions"]], ["BASE-1", "X-1", "X-2"])

        # 批次 AE：merge_candidates 接受 str 路径并拒绝非法路径类型与非布尔 dry_run/verify_digest
        from unittest import mock as _mock_mg_ae

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            root, mpath, records = self._make(tmp)
            before_case = (root / "cases" / "demo" / "assertions.json").read_bytes()
            dry_rep = merger.merge_candidates(str(mpath), str(records), root=str(root), dry_run=True)
            self.assertTrue(dry_rep["dry_run"])
            self.assertEqual(dry_rep["summary"]["would_add"], 2)
            for bad_kw in (
                {"manifest_path": 0}, {"manifest_path": "   "},
                {"records_dir": 123}, {"records_dir": None},
                {"root": 0}, {"root": "  "},
                {"dry_run": "false"}, {"dry_run": 0},
                {"verify_digest": "yes"}, {"verify_digest": 1},
                {"preflight_path": 0}, {"preflight_path": "  "},
            ):
                base_kw: dict = dict(
                    manifest_path=mpath, records_dir=records, root=root, dry_run=True
                )
                base_kw.update(bad_kw)
                m_arg = base_kw.pop("manifest_path")
                r_arg = base_kw.pop("records_dir")
                with self.subTest(bad_kw=repr(bad_kw)):
                    with self.assertRaises(ValueError):
                        merger.merge_candidates(m_arg, r_arg, **base_kw)
            self.assertEqual(
                (root / "cases" / "demo" / "assertions.json").read_bytes(), before_case
            )

            # --json 非路径类型或空白串抛 ValueError 而非裸 TypeError
            for bad_jp in (123, ["x"], "   ", True):
                with self.subTest(bad_jp=repr(bad_jp)):
                    with self.assertRaises(ValueError):
                        merger._guard_report_output(
                            bad_jp, manifest_path=mpath, preflight_path=None,
                            records_dir=records, root=root, cases=["demo"],
                        )

            # 合并内部二次读取 manifest 遇到深层嵌套 RecursionError / 超大整数 ValueError 统一转 ValueError
            with _mock_mg_ae.patch.object(merger, "_load_json", side_effect=RecursionError("deep json")):
                with self.assertRaises(ValueError):
                    merger.merge_candidates(mpath, records, root=root)
            with _mock_mg_ae.patch.object(merger, "_load_json", side_effect=ValueError("int limit")):
                with self.assertRaises(ValueError):
                    merger.merge_candidates(mpath, records, root=root)
            self.assertEqual(
                (root / "cases" / "demo" / "assertions.json").read_bytes(), before_case
            )

            # manifest targets 非数组时 CLI 不抛裸 TypeError 且返回 1、不动案例文件
            bad_m = tmp / "bad-targets-manifest.json"
            m_doc_bt = json.loads(mpath.read_text(encoding="utf-8"))
            m_doc_bt["targets"] = 123
            bad_m.write_text(json.dumps(m_doc_bt, ensure_ascii=False), encoding="utf-8")
            err_bt = _io_m.StringIO()
            with _ctx_m.redirect_stderr(err_bt):
                rc_bt = merger.main([
                    "--manifest", str(bad_m), "--records-dir", str(records),
                    "--root", str(root),
                ])
            self.assertEqual(rc_bt, 1)
            self.assertTrue(err_bt.getvalue().strip())
            self.assertEqual(
                (root / "cases" / "demo" / "assertions.json").read_bytes(), before_case
            )

            # 合并报告原子写抛 RecursionError 时 CLI 同样捕获返回 1
            with _mock_mg_ae.patch.object(
                merger, "_write_json_atomic", side_effect=RecursionError("report too deep")
            ):
                with _ctx_m.redirect_stderr(_io_m.StringIO()):
                    rc_rp = merger.main([
                        "--manifest", str(mpath), "--records-dir", str(records),
                        "--root", str(root), "--dry-run", "--json", str(tmp / "rp.json"),
                    ])
            self.assertEqual(rc_rp, 1)


if __name__ == "__main__":
    unittest.main()
