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
    build_blind_digest,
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
                    "attempts": 1,
                    "reused": False,
                }
                for aid in ("X-1", "X-2")
                for rv in REVIEWERS
            ],
            "real_model_calls": 4,
            "summary": {
                "reviewed": 2,
                "consensus": 2,
                "disputed": 0,
                "suspect": 0,
                "suspect_flagged": 0,
                "incomplete": 0,
                "failed": 0,
                "skipped": 0,
                "escalated": 0,
            },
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

            # 批次 W：--json 不得覆盖 manifest / 记录文件 / staged 断言集 / 候选档案，也不得写入 cases/ 或目录
            import contextlib as _ctx_w
            import io as _io_w

            rec_file_w = records / "demo.record.json"
            m_raw_w = mpath.read_bytes()
            r_raw_w = rec_file_w.read_bytes()
            stg_file_w = mpath.parent / json.loads(mpath.read_text(encoding="utf-8"))["targets"][0]["assertions_file"]
            stg_raw_w = stg_file_w.read_bytes()
            protected_w = [mpath, rec_file_w, stg_file_w]
            err_w = _io_w.StringIO()
            with _ctx_w.redirect_stderr(err_w), _ctx_w.redirect_stdout(_io_w.StringIO()):
                for prot_w in protected_w:
                    rc_p = guard.main([
                        "--manifest", str(mpath), "--records-dir", str(records),
                        "--json", str(prot_w),
                    ])
                    self.assertEqual(rc_p, 1)
                # --json 指向任意未列名的 .record.json 槽位也拒绝
                rc_unlisted = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--json", str(records / "other-case.record.json"),
                ])
                self.assertEqual(rc_unlisted, 1)
                # 已存在目录、写不进的路径、以及 cases/ 目录内部路径均返回 1（不抛裸 OSError traceback）
                cases_dir_w = guard.ROOT / "cases"
                rc_dir = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--json", str(tmp),
                ])
                self.assertEqual(rc_dir, 1)
                rc_cases = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--json", str(cases_dir_w / "batch-w-guard-should-not-exist.json"),
                    "--repo-root", str(guard.ROOT),
                ])
                self.assertEqual(rc_cases, 1)
                self.assertFalse((cases_dir_w / "batch-w-guard-should-not-exist.json").exists())
                blocker_w = tmp / "blocker-file"
                blocker_w.write_text("x", encoding="utf-8")
                rc_blocked = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--json", str(blocker_w / "sub" / "report.json"),
                ])
                self.assertEqual(rc_blocked, 1)
            self.assertIn("--json", err_w.getvalue())
            self.assertEqual(mpath.read_bytes(), m_raw_w)
            self.assertEqual(rec_file_w.read_bytes(), r_raw_w)
            self.assertEqual(stg_file_w.read_bytes(), stg_raw_w)
            self.assertFalse((records / "other-case.record.json").exists())
            # 被 --preflight 指定的预检文件同样受保护
            pf_protect_w = tmp / "pf-protect-w.json"
            pf_protect_w.write_text("{\"keep\": true}", encoding="utf-8")
            with _ctx_w.redirect_stderr(_io_w.StringIO()), _ctx_w.redirect_stdout(_io_w.StringIO()):
                rc_pf_prot = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                    "--preflight", str(pf_protect_w), "--json", str(pf_protect_w),
                ])
            self.assertEqual(rc_pf_prot, 1)
            self.assertEqual(pf_protect_w.read_text(encoding="utf-8"), "{\"keep\": true}")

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

    def test_manifest_duplicates_and_summary_drift_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            manifest["summary"] = {
                "cases": 1,
                "candidates": 99,
                "base_calls": 4,
                "worst_case_calls_with_conflict_recheck": 8,
                "preflight_calls": 2,
            }
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            report, errors = guard.verify_records(mpath, records)
            self.assertFalse(report["summary"]["all_complete"])
            joined = "\n".join(errors)
            self.assertIn("manifest.summary.candidates 与实算不一致", joined)

            manifest["targets"].append(dict(manifest["targets"][0]))
            manifest["summary"] = {
                "cases": 2,
                "candidates": 4,
                "base_calls": 8,
                "worst_case_calls_with_conflict_recheck": 16,
                "preflight_calls": 2,
            }
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _report2, errors2 = guard.verify_records(mpath, records)
            joined2 = "\n".join(errors2)
            self.assertIn("manifest 中重复出现同一案例", joined2)
            self.assertIn("候选 ID 在 manifest 中跨案例重复", joined2)

            # 批次 W：schema 与 summary 计数字段拒绝 bool / float 冒充整数（True == 1 漏洞）
            m_mut_path_w = mpath.parent / "manifest-w-mut.json"
            m_base_w = json.loads(mpath.read_text(encoding="utf-8"))
            m_schema_w = json.loads(json.dumps(m_base_w))
            m_schema_w["schema"] = True
            m_mut_path_w.write_text(json.dumps(m_schema_w, ensure_ascii=False), encoding="utf-8")
            m_ret_w, m_errs_w = guard.verify_manifest(m_mut_path_w)
            self.assertIsNone(m_ret_w)
            self.assertTrue(any("schema=1" in e for e in m_errs_w))

            for fake_num_w in (float(len(m_base_w["targets"])), True):
                m_sum_w = json.loads(json.dumps(m_base_w))
                # 只把 summary.cases 设为等值非 int（2.0 或 True），其余 summary 字段同步设为合法值以隔离变量
                m_sum_w["summary"] = {
                    "cases": fake_num_w,
                    "candidates": sum(len(t["candidate_ids"]) for t in m_base_w["targets"]),
                    "base_calls": sum(len(t["candidate_ids"]) for t in m_base_w["targets"]) * len(m_base_w["reviewers"]),
                    "worst_case_calls_with_conflict_recheck": 2 * sum(len(t["candidate_ids"]) for t in m_base_w["targets"]) * len(m_base_w["reviewers"]),
                    "preflight_calls": len(m_base_w["reviewers"]),
                }
                m_mut_path_w.write_text(json.dumps(m_sum_w, ensure_ascii=False), encoding="utf-8")
                _mr_w, me_w = guard.verify_manifest(m_mut_path_w)
                self.assertTrue(
                    any("manifest.summary.cases 与实算不一致" in e for e in me_w),
                    f"应拒绝非严格 int 的 summary.cases={fake_num_w!r}: {me_w}",
                )

    def test_staged_candidates_must_match_current_candidates_archive(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            staged_doc = json.loads(
                (mpath.parent / "demo.assertions.json").read_text(encoding="utf-8")
            )
            cand = {"targets": [{"case": "demo", "assertions": staged_doc["assertions"]}]}
            cand_path = tmp / "candidates.json"
            cand_path.write_text(json.dumps(cand, ensure_ascii=False), encoding="utf-8")
            manifest["source_candidates"] = str(cand_path)
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _report, errors = guard.verify_records(mpath, records)
            self.assertEqual(errors, [])

            cand["targets"][0]["assertions"][0]["description"] = "候选文本已改动"
            cand_path.write_text(json.dumps(cand, ensure_ascii=False), encoding="utf-8")
            _report2, errors2 = guard.verify_records(mpath, records)
            joined2 = "\n".join(errors2)
            self.assertIn("staged 候选定义与当前候选档案不一致", joined2)

            cand["targets"][0]["assertions"] = cand["targets"][0]["assertions"][1:]
            cand_path.write_text(json.dumps(cand, ensure_ascii=False), encoding="utf-8")
            _report3, errors3 = guard.verify_records(mpath, records)
            joined3 = "\n".join(errors3)
            self.assertIn("当前候选档案已无此候选", joined3)

    def test_preflight_duplicates_unknown_and_count_mismatch_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            preflight = {
                "probe_version": PROBE_PROMPT_VERSION,
                "ok": True,
                "probed": 4,
                "passed": 99,
                "failed": 0,
                "quota_exhausted": [],
                "results": [
                    {"reviewer": REVIEWERS[0], "ok": True, "error": ""},
                    {"reviewer": REVIEWERS[0], "ok": True, "error": ""},
                    {"reviewer": "other/extra-model", "ok": True, "error": ""},
                    "not-an-object",
                ],
            }
            pf = tmp / "preflight-bad-shape.json"
            pf.write_text(json.dumps(preflight), encoding="utf-8")
            report, errors = guard.verify_records(mpath, records, pf)
            self.assertFalse(report["summary"]["all_complete"])
            joined = "\n".join(errors)
            self.assertIn("预检结果重复列出复核员", joined)
            self.assertIn("预检结果含期望之外的复核员", joined)
            self.assertIn("预检 results[3] 缺少合法 reviewer", joined)
            self.assertIn("预检 passed 与 results 不一致", joined)
            self.assertIn("预检结果缺少复核员", joined)

            preflight["results"] = "not-a-list"
            preflight["probed"] = 0
            preflight["passed"] = 0
            pf.write_text(json.dumps(preflight), encoding="utf-8")
            _report2, errors2 = guard.verify_records(mpath, records, pf)
            self.assertIn("预检 results 必须是数组", "\n".join(errors2))

            good_pf = {
                "probe_version": PROBE_PROMPT_VERSION,
                "ok": True,
                "probed": len(REVIEWERS),
                "passed": len(REVIEWERS),
                "failed": 0,
                "quota_exhausted": [],
                "results": [{"reviewer": rv, "ok": True} for rv in REVIEWERS],
            }
            for mutate in (
                lambda d: d.pop("failed"),
                lambda d: d.update(failed=None),
                lambda d: d.update(failed=False),
                lambda d: d.update(probed=True),
                lambda d: d.update(passed=False),
                lambda d: d.update(quota_exhausted="none"),
                lambda d: d["results"][0].update(error="unexpected 402"),
                lambda d: d.update(rate_limited=[REVIEWERS[0]]),
                lambda d: d.update(rate_limited="bad"),
                lambda d: d.update(non_retryable=[REVIEWERS[0]]),
                lambda d: d.update(non_retryable=123),
                lambda d: d.update(suspect_non_model_reply=[REVIEWERS[0]]),
                lambda d: d.update(suspect_non_model_reply="bad"),
                lambda d: d["results"][0].update(rate_limited=True),
                lambda d: d["results"][0].update(non_retryable=True),
                lambda d: d["results"][0].update(suspect_non_model_reply=True),
            ):
                import copy
                cand = copy.deepcopy(good_pf)
                mutate(cand)
                pf.write_text(json.dumps(cand, ensure_ascii=False), encoding="utf-8")
                pf_errors = guard.verify_preflight(pf, REVIEWERS)
                self.assertTrue(pf_errors, f"应拒绝异常预检字段: {cand}")
            pf.write_text(json.dumps(good_pf, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(guard.verify_preflight(pf, REVIEWERS), [])

            # 批次 N：预检 base_url 绑定校验（可选参数：归档审计默认不绑当前环境，批次执行器传 expected_base_urls 强绑）
            import copy as _cp

            bound_urls = {rv: f"https://gw{i}.example.com/v1" for i, rv in enumerate(REVIEWERS)}
            bound_pf = _cp.deepcopy(good_pf)
            for i, it in enumerate(bound_pf["results"]):
                it["base_url"] = bound_urls[REVIEWERS[i]]
                it["base_url_host"] = f"gw{i}.example.com"
            pf.write_text(json.dumps(bound_pf, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(guard.verify_preflight(pf, REVIEWERS), [])
            self.assertEqual(
                guard.verify_preflight(pf, REVIEWERS, expected_base_urls=bound_urls), []
            )
            drift_urls = dict(bound_urls)
            drift_urls[REVIEWERS[1]] = "https://drifted-gw.example.com/v1"
            drift_errs = guard.verify_preflight(pf, REVIEWERS, expected_base_urls=drift_urls)
            self.assertTrue(any("端点与当前环境不一致" in e for e in drift_errs), drift_errs)
            # 同一文件做历史归档审计（不传 expected_base_urls）不受当前环境漂移影响
            self.assertEqual(guard.verify_preflight(pf, REVIEWERS), [])
            # 旧版无 base_url 条目在强绑模式下被拒绝
            pf.write_text(json.dumps(good_pf, ensure_ascii=False), encoding="utf-8")
            legacy_errs = guard.verify_preflight(pf, REVIEWERS, expected_base_urls=bound_urls)
            self.assertTrue(any("缺少 base_url 端点绑定" in e for e in legacy_errs), legacy_errs)
            for bad_b in ("", 123, "https://user:pw@gw0.example.com/v1", "https://gw0.example.com/v1/?q=1"):
                cand_b = _cp.deepcopy(bound_pf)
                cand_b["results"][0]["base_url"] = bad_b
                pf.write_text(json.dumps(cand_b, ensure_ascii=False), encoding="utf-8")
                self.assertTrue(guard.verify_preflight(pf, REVIEWERS), f"应拒绝 base_url={bad_b!r}")
            cand_bh = _cp.deepcopy(bound_pf)
            cand_bh["results"][0]["base_url_host"] = 123
            pf.write_text(json.dumps(cand_bh, ensure_ascii=False), encoding="utf-8")
            self.assertTrue(guard.verify_preflight(pf, REVIEWERS))

            # 批次 O：ok=true 预检条目 usage 非对象或含 NaN/Inf 必须拒绝；正常数值 usage 允许
            for bad_u in ("bad-usage", {"total_tokens": float("nan")}, {"x": {"y": float("inf")}}):
                cand_u = _cp.deepcopy(good_pf)
                cand_u["results"][0]["usage"] = bad_u
                pf.write_text(json.dumps(cand_u, ensure_ascii=False), encoding="utf-8")
                self.assertTrue(guard.verify_preflight(pf, REVIEWERS), f"应拒绝 usage={bad_u!r}")
            cand_u_ok = _cp.deepcopy(good_pf)
            cand_u_ok["results"][0]["usage"] = {"total_tokens": 5}
            pf.write_text(json.dumps(cand_u_ok, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(guard.verify_preflight(pf, REVIEWERS), [])

            # 批次 AM：usage 内非数值/布尔/超大整数在预检守卫与记录守卫中一致拒绝
            for bad_u_am in (
                {"total_tokens": "5"}, {"total_tokens": True},
                {"total_tokens": None}, {"total_tokens": [5]}, {"x": 10**5000},
            ):
                self.assertIsNotNone(
                    guard.review_call_defect_reason({
                        "ok": True, "verdict": "PASS", "reason": "ok", "usage": bad_u_am,
                    }),
                    "usage 非纯数值应判缺陷",
                )
            cand_ub = _cp.deepcopy(good_pf)
            cand_ub["results"][0]["usage"] = {"total_tokens": "5"}
            pf.write_text(json.dumps(cand_ub, ensure_ascii=False), encoding="utf-8")
            self.assertTrue(guard.verify_preflight(pf, REVIEWERS))
            raw_big_pf = json.dumps(cand_u_ok, ensure_ascii=True).replace('"total_tokens": 5', '"total_tokens": ' + ("9" * 5000))
            pf.write_text(raw_big_pf, encoding="utf-8")
            self.assertTrue(guard.verify_preflight(pf, REVIEWERS))

            # 批次 AM：预检错误回显含孤立代理时，错误列表与 _write_json_atomic 输出均可安全编码
            cand_sur_pf = _cp.deepcopy(good_pf)
            cand_sur_pf["results"][0]["ok"] = False
            cand_sur_pf["results"][0]["error"] = "401 无效" + chr(0xD800) + "token"
            pf.write_text(json.dumps(cand_sur_pf, ensure_ascii=True), encoding="utf-8")
            errs_sur_pf = guard.verify_preflight(pf, REVIEWERS)
            self.assertTrue(errs_sur_pf)
            for _e_sp in errs_sur_pf:
                _ = _e_sp.encode("utf-8")
            _sur_pf_out = pf.parent / "pf-sur-report.json"
            guard._write_json_atomic(_sur_pf_out, {"errors": errs_sur_pf})
            _ = _sur_pf_out.read_bytes().decode("utf-8")

            # 批次 W：预检参数防真空通过、防绑定静默缺失、探测参数类型自洽
            pf_w = tmp / "pf-batch-w.json"
            pf_good_w = _cp.deepcopy(good_pf)
            pf_good_w["timeout"] = 30.0
            pf_good_w["max_tokens"] = 256
            pf_w.write_text(json.dumps(pf_good_w, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(guard.verify_preflight(pf_w, REVIEWERS), [])
            # 旧版无 timeout/max_tokens 归档仍兼容通过
            pf_no_mt_w = _cp.deepcopy(good_pf)
            pf_no_mt_w.pop("timeout", None)
            pf_no_mt_w.pop("max_tokens", None)
            pf_w.write_text(json.dumps(pf_no_mt_w, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(guard.verify_preflight(pf_w, REVIEWERS), [])
            for bad_to_w in (0, -1, True, "30", float("nan"), float("inf")):
                cand_t_w = _cp.deepcopy(pf_good_w)
                cand_t_w["timeout"] = bad_to_w
                pf_w.write_text(json.dumps(cand_t_w, allow_nan=True), encoding="utf-8")
                self.assertTrue(guard.verify_preflight(pf_w, REVIEWERS), f"timeout={bad_to_w!r}")
            for bad_mt_w in (0, -5, True, "256", 256.5):
                cand_m_w = _cp.deepcopy(pf_good_w)
                cand_m_w["max_tokens"] = bad_mt_w
                pf_w.write_text(json.dumps(cand_m_w, ensure_ascii=False), encoding="utf-8")
                self.assertTrue(guard.verify_preflight(pf_w, REVIEWERS), f"max_tokens={bad_mt_w!r}")
            for bad_exp_w in ([], [REVIEWERS[0], REVIEWERS[0]], [123, "a/b"], "not-a-list", None, 123, {"r": 1}):
                self.assertTrue(
                    guard.verify_preflight(pf_w, bad_exp_w), f"expected_reviewers={bad_exp_w!r}"
                )
            # 极端真空场景：空 results + 空 expected_reviewers 也不得判 PASS
            vac_w = {"probe_version": PROBE_PROMPT_VERSION, "ok": True, "failed": 0, "probed": 0, "passed": 0, "results": []}
            pf_vac_w = tmp / "pf-vac-w.json"
            pf_vac_w.write_text(json.dumps(vac_w), encoding="utf-8")
            self.assertTrue(guard.verify_preflight(pf_vac_w, []))

            bound_all_w = {rv: f"https://gw-{i}.example.com/v1" for i, rv in enumerate(REVIEWERS)}
            bound_pf_w = _cp.deepcopy(pf_good_w)
            for it_bw in bound_pf_w["results"]:
                it_bw["base_url"] = bound_all_w[it_bw["reviewer"]]
            pf_w.write_text(json.dumps(bound_pf_w, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(
                guard.verify_preflight(pf_w, REVIEWERS, expected_base_urls=bound_all_w), []
            )
            partial_b_w = {REVIEWERS[0]: bound_all_w[REVIEWERS[0]]}
            blank_b_w = {rv: "   " for rv in REVIEWERS}
            for bad_burls_w in ("not-a-dict", {}, partial_b_w, blank_b_w, [1, 2]):
                self.assertTrue(
                    guard.verify_preflight(pf_w, REVIEWERS, expected_base_urls=bad_burls_w),
                    f"expected_base_urls={bad_burls_w!r} 应被拒绝",
                )
            for bad_ok_w in ("yes", 1, None, 0):
                cand_ok_w = _cp.deepcopy(bound_pf_w)
                cand_ok_w["results"][0]["ok"] = bad_ok_w
                pf_w.write_text(json.dumps(cand_ok_w, ensure_ascii=False), encoding="utf-8")
                self.assertTrue(guard.verify_preflight(pf_w, REVIEWERS), f"ok={bad_ok_w!r}")
            # 不可哈希 expected_reviewers 元素不得导致 TypeError 崩溃，只返回校验错误
            self.assertTrue(guard.verify_preflight(pf_w, [{"bad": 1}, "a/b"]))

            # 批次 BI：复核员标识大小写/首尾空白规范化后统一匹配，且拦截规范化后重名
            pf_w.write_text(json.dumps(bound_pf_w, ensure_ascii=False), encoding="utf-8")
            mixed_exp_bi = [f" {rv.split('/', 1)[0].upper()} / {rv.split('/', 1)[1]} " for rv in REVIEWERS]
            self.assertEqual(
                guard.verify_preflight(pf_w, mixed_exp_bi, expected_base_urls=bound_all_w),
                [],
            )
            mixed_keys_bu = {f" {k} ": v for k, v in bound_all_w.items()}
            self.assertEqual(
                guard.verify_preflight(pf_w, REVIEWERS, expected_base_urls=mixed_keys_bu),
                [],
            )
            _p0_bi, _m0_bi = REVIEWERS[0].split("/", 1)
            canon_dup_bi = f"{_p0_bi.upper()}/ {_m0_bi} "
            self.assertTrue(guard.verify_preflight(pf_w, [REVIEWERS[0], canon_dup_bi]))

            _m_dir_bi = tmp / "bi_canon_manifest"
            _m_dir_bi.mkdir()
            _mp_bi, _rec_bi, _ = self._make(_m_dir_bi)
            _m_doc_bi = json.loads(_mp_bi.read_text(encoding="utf-8"))
            _m_doc_bi["reviewers"] = [REVIEWERS[0], canon_dup_bi]
            _mp_bi.write_text(json.dumps(_m_doc_bi, ensure_ascii=False), encoding="utf-8")
            _, _m_errs_bi = guard.verify_manifest(_mp_bi)
            self.assertIn("规范化后重复", "\n".join(_m_errs_bi))

            # 批次 BK：--check-config 的离线配置检查报告（mode=offline_config_check）不是真实预检，
            # verify_preflight 给出单条清晰拒绝（而不是一串缺字段/版本不一致错误）
            _cfg_bk = tmp / "pf-check-config-bk.json"
            _cfg_bk.write_text(
                json.dumps(
                    {
                        "mode": "offline_config_check",
                        "ok": True,
                        "checked": 2,
                        "ready": 2,
                        "results": [{"reviewer": rv, "config_ok": True} for rv in REVIEWERS],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            _errs_bk = guard.verify_preflight(_cfg_bk, REVIEWERS)
            self.assertEqual(len(_errs_bk), 1)
            self.assertIn("offline_config_check", _errs_bk[0])
            self.assertIn("--check-config", _errs_bk[0])
        # 批次 AY：review_call_defect_reason 对非 dict 槽位记录返回可读缺陷说明而非 TypeError/AttributeError
        for _bad_c_ay in (None, "bad", 123, [1, 2]):
            self.assertIsNotNone(guard.review_call_defect_reason(_bad_c_ay))
        self.assertIsNone(
            guard.review_call_defect_reason({"ok": True, "error": "", "usage": {"prompt_tokens": 5}})
        )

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

            # 批次 BH：候选集合完全相同（仅排列顺序不同）判一致；缺项/多项/重复仍拒绝
            sub_dir = Path(td) / "bh_perm"
            sub_dir.mkdir()
            mpath3, records3, rec3 = self._make(sub_dir)
            rec3["reviewed_ids"] = ["X-2", "X-1"]
            (records3 / "demo.record.json").write_text(
                json.dumps(rec3, ensure_ascii=False), encoding="utf-8"
            )
            rep3, errs3 = guard.verify_records(mpath3, records3)
            self.assertEqual(errs3, [])
            self.assertTrue(rep3["summary"]["all_complete"])

            # 批次 BI：manifest 位于上级目录、assertions_file 带子目录前缀（stage/xxx.json）时，
            # record["assertion_file"] 为 basename（run_crosscheck 行为）也应判一致；错文件名仍拒绝。
            sub_af_bi = Path(td) / "bi_sub_af"
            sub_af_bi.mkdir()
            mpath4, records4, rec4 = self._make(sub_af_bi)
            _m_root_bi = sub_af_bi / "manifest.json"
            _m_doc4 = json.loads(mpath4.read_text(encoding="utf-8"))
            _m_doc4["targets"][0]["assertions_file"] = "stage/demo.assertions.json"
            _m_root_bi.write_text(json.dumps(_m_doc4, ensure_ascii=False), encoding="utf-8")
            _, _m_errs4 = guard.verify_manifest(_m_root_bi)
            self.assertEqual(_m_errs4, [])
            (records4 / "demo.record.json").write_text(
                json.dumps(rec4, ensure_ascii=False), encoding="utf-8"
            )
            rep4, errs4 = guard.verify_records(_m_root_bi, records4)
            self.assertEqual(errs4, [])
            self.assertTrue(rep4["summary"]["all_complete"])
            rec4["assertion_file"] = "stage/evil-other.assertions.json"
            (records4 / "demo.record.json").write_text(
                json.dumps(rec4, ensure_ascii=False), encoding="utf-8"
            )
            _rep4b, errs4b = guard.verify_records(_m_root_bi, records4)
            self.assertIn("assertion_file 与 manifest 不一致", "\n".join(errs4b))

            for bad_ids in (["X-2"], ["X-1", "X-1"], ["X-1", "X-2", "X-3"], ["X-2", "X-99"]):
                rec3["reviewed_ids"] = bad_ids
                (records3 / "demo.record.json").write_text(
                    json.dumps(rec3, ensure_ascii=False), encoding="utf-8"
                )
                _r, e_bad = guard.verify_records(mpath3, records3)
                self.assertIn("reviewed_ids 与 manifest.candidate_ids 不一致", "\n".join(e_bad))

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

    def test_optional_digest_recompute_catches_mismatch(self):
        import check_crosscheck_expansion as expansion

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            stage = tmp / "stage"
            full_manifest = expansion.stage_candidates(stage)
            target = next(
                t for t in full_manifest["targets"] if t["case"] == "i2c-pullup-min"
            )
            reviewers = list(full_manifest["reviewers"][:2])
            mpath = stage / "mini-manifest.json"
            mpath.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "reviewers": reviewers,
                        "targets": [target],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            afile = stage / target["assertions_file"]
            meta, assertions = load_assertions(str(afile))
            by_id = {a.id: a for a in assertions}
            candidate_ids = list(target["candidate_ids"])
            digest = hashlib.sha256(
                build_blind_digest(
                    str(ROOT / "cases" / "i2c-pullup-min"),
                    meta.get("project") if isinstance(meta, dict) else None,
                ).encode("utf-8")
            ).hexdigest()[:16]
            record = {
                "mode": "live",
                "blind": True,
                "case": "i2c-pullup-min",
                "prompt_version": BLIND_PROMPT_VERSION,
                "prompt_sha256": prompt_fingerprint(blind=True),
                "digest_sha256": digest,
                "assertion_file": target["assertions_file"],
                "assertions_sha256": target["assertions_sha256"],
                "reviewed_ids": candidate_ids,
                "reviewers": reviewers,
                "assertion_specs_sha256": {
                    cid: assertion_spec_sha256(by_id[cid]) for cid in candidate_ids
                },
                "calls": [
                    {
                        "assertion_id": cid,
                        "reviewer": rv,
                        "ok": True,
                        "verdict": "PASS",
                        "attempts": 1,
                        "reused": False,
                    }
                    for cid in candidate_ids
                    for rv in reviewers
                ],
                "real_model_calls": len(candidate_ids) * len(reviewers),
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
            records = tmp / "records"
            records.mkdir()
            rpath = records / "i2c-pullup-min.record.json"
            rpath.write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(
                mpath, records, verify_digest=True, repo_root=ROOT
            )
            self.assertEqual(errors, [])
            self.assertTrue(report["summary"]["all_complete"])

            record["digest_sha256"] = "0" * 16
            rpath.write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report2, errors2 = guard.verify_records(
                mpath, records, verify_digest=True, repo_root=ROOT
            )
            self.assertFalse(report2["summary"]["all_complete"])
            self.assertIn("盲审摘要指纹与当前工程摘要不一致", "\n".join(errors2))

    def test_duplicate_unexpected_and_quota_blocked_calls_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["reviewers"].append("other/extra-model")
            record["calls"].append(dict(record["calls"][0]))  # 同一调用位重复两次
            record["calls"][1]["quota_exhausted"] = True  # X-1 × 第二家
            record["calls"].append(
                {"assertion_id": "X-99", "reviewer": REVIEWERS[0], "ok": True, "verdict": "PASS"}
            )
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            s = report["summary"]
            self.assertFalse(s["all_complete"])
            self.assertEqual(s["expected_calls"], 4)
            self.assertEqual(s["ok_calls"], 2)
            self.assertEqual(s["failed_calls"], 2)
            joined = "\n".join(errors)
            self.assertIn("调用记录重复 2 次", joined)
            self.assertIn("标记余额/配额不足", joined)
            self.assertIn("调用记录不在本轮候选/复核员范围内", joined)
            self.assertIn("记录含 manifest 之外的复核员", joined)

        # 欠账矛盾复核（ok=True 但 recheck 未完成）必须判为未通过；已完成的矛盾结论（升级人工）仍允许通过
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            rpath = records / "demo.record.json"

            def _check(record_mutate):
                rec = json.loads(json.dumps(record))
                record_mutate(rec)
                rpath.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                return guard.verify_records(mpath, records)

            def _pend(rec):
                rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_pending": True,
                    "conflict_recheck_error": "HTTP 500 recheck boom",
                })

            rep_p, errs_p = _check(_pend)
            self.assertFalse(rep_p["summary"]["all_complete"])
            self.assertEqual(rep_p["summary"]["ok_calls"], 3)
            self.assertIn("矛盾复核欠账", "\n".join(errs_p))

            def _legacy_err(rec):
                rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_error": "timeout",
                })

            rep_l, errs_l = _check(_legacy_err)
            self.assertFalse(rep_l["summary"]["all_complete"])
            self.assertIn("矛盾复核欠账", "\n".join(errs_l))

            def _bad_type(rec):
                rec["calls"][0]["conflict_recheck_pending"] = "yes"

            rep_t, errs_t = _check(_bad_type)
            self.assertFalse(rep_t["summary"]["all_complete"])
            self.assertIn("conflict_recheck_pending 必须是布尔值", "\n".join(errs_t))

            def _resolved_conflict(rec):
                rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_pending": False,
                    "conflict_recheck_error": "",
                    "conflict_initial": {
                        "verdict": "PASS",
                        "reason": "违反要求",
                        "conflict_hint": "违反",
                    },
                })

            rep_ok, errs_ok = _check(_resolved_conflict)
            self.assertEqual(errs_ok, [])
            self.assertTrue(rep_ok["summary"]["all_complete"])

            # 真实「未澄清」拦截 + _slot_counts 与 verify_records 的 ok 集合一致性
            import run_stage4_batches as batch_runner

            manifest_doc = json.loads(mpath.read_text(encoding="utf-8"))
            cand_ids = list(manifest_doc["targets"][0]["candidate_ids"])
            rv_names = list(manifest_doc["reviewers"])

            def _counts_for(rec):
                by_slot = {}
                for c in rec["calls"]:
                    if isinstance(c.get("assertion_id"), str):
                        by_slot.setdefault(c["assertion_id"], []).append(c)
                study_like = {
                    "items": [
                        {"id": cid, "reviews": by_slot.get(cid, [])} for cid in cand_ids
                    ]
                }
                return batch_runner._slot_counts(study_like, cand_ids, rv_names)

            rec_res = json.loads(json.dumps(record))
            _resolved_conflict(rec_res)
            rpath.write_text(json.dumps(rec_res, ensure_ascii=False), encoding="utf-8")
            rep_r, _errs_r = guard.verify_records(mpath, records)
            self.assertTrue(rep_r["summary"]["all_complete"])
            self.assertEqual(_counts_for(rec_res)["ok"], rep_r["summary"]["ok_calls"])

            for mut in (
                lambda rec: rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_pending": False,
                    "conflict_recheck_error": "",
                    "conflict_initial": None,
                }),
                lambda rec: rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_pending": False,
                    "conflict_recheck_error": "",
                }),
                lambda rec: rec["calls"][0].update({
                    "reason_conflict": "false",
                    "conflict_initial": None,
                }),
                lambda rec: rec["calls"][0].update({
                    "conflict_initial": "not-a-dict",
                }),
                lambda rec: rec["calls"][0].update({
                    "conflict_recheck_pending": "no",
                }),
                lambda rec: rec["calls"][0].update({"error": "leftover HTTP 500"}),
                lambda rec: rec["calls"][0].update({"error": 500}),
                lambda rec: rec["calls"][0].update({
                    "conflict_recheck_error": "timeout",
                    "conflict_recheck_pending": False,
                    "reason_conflict": False,
                }),
                lambda rec: rec["calls"][0].update({"previous_errors": "not-a-list"}),
                lambda rec: rec["calls"][0].update({"usage": "not-a-dict"}),
                lambda rec: rec["calls"][0].update({"usage": {"total_tokens": float("nan")}}),
                lambda rec: rec["calls"][0].update({"elapsed_ms": -5}),
                lambda rec: rec["calls"][0].update({"quota_exhausted": 0}),
                lambda rec: rec.update({"quota_circuit_breaker": "not-a-dict"}),
                lambda rec: rec.update({"call_budget": "not-a-dict"}),
                lambda rec: rec.update({"request_circuit_breaker": {"triggered": "yes"}}),
                lambda rec: rec["calls"][0].update({"attempts": 0}),
                lambda rec: rec["calls"][0].update({"attempts": True}),
                lambda rec: rec["calls"][0].update({"attempts": -1}),
                lambda rec: rec["calls"][0].update({"attempts": "1"}),
                lambda rec: rec["calls"][0].update({"reused": "yes"}),
                lambda rec: rec["calls"][0].update({"skipped_reason": 0}),
                lambda rec: rec["calls"][0].update({"reason": ""}),
                lambda rec: rec["calls"][0].update({"reason": "   "}),
                lambda rec: rec["calls"][0].update({"reason": 123}),
                lambda rec: rec["calls"][0].update({"confidence": "super-high"}),
                lambda rec: rec["calls"][0].update({"confidence": 123}),
                lambda rec: rec["calls"][0].update({"conflict_hint": 123}),
                lambda rec: rec["calls"][0].update({
                    "conflict_initial": {"verdict": "MAYBE", "reason": "x"},
                }),
                lambda rec: rec["calls"][0].update({
                    "conflict_initial": {"verdict": "PASS", "reason": 99},
                }),
                lambda rec: rec["calls"][0].update({
                    "conflict_initial": {"verdict": "PASS", "confidence": "bogus"},
                }),
            ):
                rep_x, _errs_x = _check(mut)
                self.assertFalse(rep_x["summary"]["all_complete"])
                rec_x = json.loads(rpath.read_text(encoding="utf-8"))
                self.assertEqual(
                    _counts_for(rec_x)["ok"],
                    rep_x["summary"]["ok_calls"],
                )

            # 合法元数据字段组合仍判通过，且 _slot_counts 与 verify_records 一致
            rec_good_meta = json.loads(json.dumps(record))
            rec_good_meta["calls"][0].update({
                "usage": {"total_tokens": 10, "completion_tokens_details": {"reasoning_tokens": 2}},
                "previous_errors": ["prev timeout"],
                "elapsed_ms": 123,
                "quota_exhausted": False,
                "conflict_recheck_error": "",
                "reused": False,
                "attempts": 1,
                "reason": "模型给出的非空判定理由",
                "confidence": "unknown",
                "conflict_hint": "",
            })
            rpath.write_text(json.dumps(rec_good_meta, ensure_ascii=False), encoding="utf-8")
            rep_gm, errs_gm = guard.verify_records(mpath, records)
            self.assertEqual(errs_gm, [])
            self.assertTrue(rep_gm["summary"]["all_complete"])
            self.assertEqual(_counts_for(rec_good_meta)["ok"], rep_gm["summary"]["ok_calls"])

            # 批次 AM：usage 非纯数值缺陷在 verify_records 与 _slot_counts 的 ok 计数严格一致
            for _bad_u_rec in (
                {"total_tokens": "10"}, {"total_tokens": False},
                {"detail": [1, 2]},
            ):
                rep_bu, _ = _check(lambda rec, u=_bad_u_rec: rec["calls"][0].update({"usage": u}))
                self.assertFalse(rep_bu["summary"]["all_complete"])
                rec_bu_now = json.loads(rpath.read_text(encoding="utf-8"))
                self.assertEqual(_counts_for(rec_bu_now)["ok"], rep_bu["summary"]["ok_calls"])

            # 批次 AM：记录 ok=False 携带孤立代理 error 时 verify_records 错误与 --json 写盘不崩溃
            rec_sur_am = json.loads(json.dumps(rec_good_meta))
            rec_sur_am["calls"][0]["ok"] = False
            rec_sur_am["calls"][0]["error"] = "调用失败含代理" + chr(0xD800)
            rpath.write_text(json.dumps(rec_sur_am, ensure_ascii=True), encoding="utf-8")
            rep_sur_am, errs_sur_am = guard.verify_records(mpath, records)
            self.assertFalse(rep_sur_am["summary"]["all_complete"])
            self.assertTrue(errs_sur_am)
            _ = json.dumps(rep_sur_am, ensure_ascii=False, allow_nan=False).encode("utf-8")
            for _e_s in errs_sur_am:
                _ = _e_s.encode("utf-8")
            _rec_sur_out = rpath.parent / "sur-verify-report.json"
            guard._write_json_atomic(_rec_sur_out, rep_sur_am)
            _ = _rec_sur_out.read_bytes().decode("utf-8")
            self.assertIsNotNone(guard.case_name_problem("bad" + chr(0xD800)))

            # 批次 W：重复槽位在 _slot_counts 与 verify_records 中同步扣减 ok（旧版 _slot_counts 字典覆盖漏计）
            rec_dup_w = json.loads(json.dumps(rec_good_meta))
            rec_dup_w["calls"].append(json.loads(json.dumps(rec_dup_w["calls"][0])))
            rpath.write_text(json.dumps(rec_dup_w, ensure_ascii=False), encoding="utf-8")
            rep_dup_w, _errs_dup_w = guard.verify_records(mpath, records)
            self.assertFalse(rep_dup_w["summary"]["all_complete"])
            _counts_dup_w = _counts_for(rec_dup_w)
            self.assertEqual(_counts_dup_w["ok"], rep_dup_w["summary"]["ok_calls"])
            self.assertEqual(_counts_dup_w["ok"], rep_gm["summary"]["ok_calls"] - 1)
            self.assertGreaterEqual(_counts_dup_w["failed"], 1)

            # study["items"] 中非字符串 id（如 123）不得经 str() 强转冒充字符串候选 "123"
            one_rev_call = {
                "reviewer": rv_names[0], "ok": True, "verdict": "PASS",
                "reason": "满足要求", "attempts": 1,
            }
            sc_non_str_w = batch_runner._slot_counts(
                {"items": [{"id": 123, "reviews": [one_rev_call]}]},
                ["123"],
                [rv_names[0]],
            )
            self.assertEqual(sc_non_str_w["ok"], 0)
            self.assertEqual(sc_non_str_w["missing"], 1)
            # 重复 reviewer 同槽位两条记录同步判 failed（不计入 ok）
            sc_dup_items_w = batch_runner._slot_counts(
                {"items": [{"id": "c1", "reviews": [one_rev_call, dict(one_rev_call)]}]},
                ["c1"],
                [rv_names[0]],
            )
            self.assertEqual(sc_dup_items_w["ok"], 0)
            self.assertEqual(sc_dup_items_w["failed"], 1)

            # 清理现场：恢复干净记录文件，避免影响本测试后续断言
            rpath.write_text(json.dumps(rec_good_meta, ensure_ascii=False), encoding="utf-8")

            # 非字符串 assertion_id / reviewer 不得被 str() 强转混同到合法槽位
            for bad_field in ("assertion_id", "reviewer"):
                for bad_val in (123, None, True, ["x"]):
                    rec_typed = json.loads(json.dumps(record))
                    orig_val = rec_typed["calls"][0][bad_field]
                    rec_typed["calls"][0][bad_field] = bad_val
                    rpath.write_text(
                        json.dumps(rec_typed, ensure_ascii=False), encoding="utf-8"
                    )
                    rep_typed, errs_typed = guard.verify_records(mpath, records)
                    self.assertFalse(
                        rep_typed["summary"]["all_complete"],
                        msg=f"{bad_field}={bad_val!r} 不应通过（原值 {orig_val}）",
                    )
                    self.assertTrue(
                        any("必须是字符串" in e for e in errs_typed),
                        msg=f"{bad_field}={bad_val!r} 报错未指明字符串约束: {errs_typed}",
                    )
                    self.assertEqual(
                        _counts_for(rec_typed)["ok"],
                        rep_typed["summary"]["ok_calls"],
                    )
            rpath.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

            # 严格 JSON 原子写入：拒绝 NaN/Inf 且不破坏已有文件
            strict_p = tmp / "strict.json"
            guard._write_json_atomic(strict_p, {"v": 1})
            for bad_v in (float("nan"), float("inf"), float("-inf")):
                with self.assertRaises(ValueError):
                    guard._write_json_atomic(strict_p, {"v": bad_v})
            self.assertEqual(json.loads(strict_p.read_text(encoding="utf-8")), {"v": 1})
            self.assertFalse(list(tmp.glob(".strict.json.*.tmp")))

            rep_uncl, errs_uncl = _check(
                lambda rec: rec["calls"][0].update({
                    "reason_conflict": True,
                    "conflict_recheck_pending": False,
                    "conflict_recheck_error": "",
                    "conflict_initial": None,
                })
            )
            self.assertIn("conflict_initial 为空", "\n".join(errs_uncl))

            # 顶层 conflict_recheck 策略若存在必须处于 live 模式
            rbase = json.loads(json.dumps(record))
            rbase["conflict_recheck"] = {"mode": "fixture_ignored", "max_rechecks": 1}
            rpath.write_text(json.dumps(rbase, ensure_ascii=False), encoding="utf-8")
            rep_pf, errs_pf = guard.verify_records(mpath, records)
            self.assertFalse(rep_pf["summary"]["all_complete"])
            self.assertIn("conflict_recheck 策略字段", "\n".join(errs_pf))

            rbase["conflict_recheck"] = {"mode": "live", "max_rechecks": 1}
            rpath.write_text(json.dumps(rbase, ensure_ascii=False), encoding="utf-8")
            rep_live, errs_live = guard.verify_records(mpath, records)
            self.assertEqual(errs_live, [])
            self.assertTrue(rep_live["summary"]["all_complete"])

    def test_malformed_reviewers_and_call_entries_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["reviewers"] = "bad-shape"
            record["calls"].append("not-an-object")
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            joined = "\n".join(errors)
            self.assertFalse(report["summary"]["all_complete"])
            self.assertIn("reviewers 必须是复核员标识字符串数组", joined)
            self.assertIn("记录缺少复核员", joined)
            self.assertIn("calls 存在非对象条目", joined)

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


    def test_record_summary_and_real_calls_must_be_consistent(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["summary"]["consensus"] = 0
            record["summary"]["suspect"] = 1
            record["summary"]["suspect_flagged"] = 0
            record["summary"]["escalated"] = 3
            record["real_model_calls"] = 3
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            joined = "\n".join(errors)
            self.assertFalse(report["summary"]["all_complete"])
            self.assertIn("summary 各结论计数之和与 reviewed 不一致", joined)
            self.assertIn("summary.suspect_flagged", joined)
            self.assertIn("summary.escalated 不能大于 reviewed", joined)
            self.assertIn("real_model_calls 与 calls 中未复用条目的 attempts 总和不一致", joined)

    def test_record_real_calls_excludes_reused_and_validates_attempt_fields(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["calls"][0]["attempts"] = 2
            record["calls"][0]["reused"] = True
            record["real_model_calls"] = 3  # 复用条目不计数，仅 2 条非复用 × 1 次
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report, errors = guard.verify_records(mpath, records)
            self.assertEqual(errors, [])
            self.assertTrue(report["summary"]["all_complete"])

            record["real_model_calls"] = 5  # 错把复用条目的 attempts 也算进去
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report2, errors2 = guard.verify_records(mpath, records)
            self.assertIn(
                "real_model_calls 与 calls 中未复用条目的 attempts 总和不一致",
                "\n".join(errors2),
            )

            record["calls"][1]["attempts"] = -1
            record["calls"][1]["reused"] = "no"
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            report3, errors3 = guard.verify_records(mpath, records)
            joined = "\n".join(errors3)
            self.assertFalse(report3["summary"]["all_complete"])
            self.assertIn("attempts 必须是非负整数", joined)
            self.assertIn("reused 必须是布尔值", joined)


    def test_manifest_reviewer_and_candidate_id_schema_is_strict(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            manifest["reviewers"] = [REVIEWERS[0], REVIEWERS[0]]
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors = guard.verify_manifest(mpath)
            self.assertIn("manifest.reviewers 存在重复复核员", "\n".join(errors))

            manifest["reviewers"] = [REVIEWERS[0], "missing-model-part/"]
            manifest["targets"][0]["candidate_ids"] = ["X-1", ""]
            manifest["source_candidates"] = ["bad-shape"]
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors2 = guard.verify_manifest(mpath)
            joined = "\n".join(errors2)
            self.assertIn("每项都必须是 '厂商/模型'", joined)
            self.assertIn("candidate_ids 每项必须是非空字符串", joined)
            self.assertIn("source_candidates 必须是非空路径字符串", joined)

            # 非数组字段（整数/字符串/字典）不得让 verify_records 抛 TypeError
            base_manifest = json.loads(mpath.read_text(encoding="utf-8"))
            for bad_reviewers in (123, "p/m", {"a": 1}):
                m = dict(base_manifest, reviewers=bad_reviewers)
                mpath.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
                _r, errs = guard.verify_records(mpath, records)
                self.assertTrue(errs)
            for bad_ids in (5, "X-1", {"x": 1}):
                m = json.loads(json.dumps(base_manifest))
                m["targets"][0]["candidate_ids"] = bad_ids
                mpath.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
                _r, errs = guard.verify_records(mpath, records)
                self.assertTrue(errs)
            cand_file = tmp / "bad-cand.json"
            cand_file.write_text(json.dumps({"targets": 123}), encoding="utf-8")
            m = json.loads(json.dumps(base_manifest))
            m["source_candidates"] = str(cand_file)
            mpath.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
            _r, errs = guard.verify_records(mpath, records)
            self.assertTrue(any("targets 必须是数组" in e for e in errs))


    def test_reviewed_ids_types_and_extra_specs_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, record = self._make(tmp)
            record["reviewed_ids"] = ["X-1", 2]
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            _report, errors = guard.verify_records(mpath, records)
            self.assertIn("reviewed_ids 每项必须是字符串", "\n".join(errors))

            record["reviewed_ids"] = ["X-1", "X-2"]
            record["assertion_specs_sha256"]["X-99"] = "0" * 64
            (records / "demo.record.json").write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            _report2, errors2 = guard.verify_records(mpath, records)
            self.assertIn("规格指纹含候选范围之外的 ID: ['X-99']", "\n".join(errors2))


    def test_manifest_case_and_assertions_file_paths_are_strict(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, _records, _record = self._make(tmp)
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            manifest["targets"][0]["case"] = 123
            manifest["targets"][0]["assertions_file"] = "../escape.json"
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors = guard.verify_manifest(mpath)
            self.assertIn("case 必须是非空字符串", "\n".join(errors))

            manifest["targets"][0]["case"] = "../escape"
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors_case = guard.verify_manifest(mpath)
            self.assertIn("case 必须是单级案例目录名", "\n".join(errors_case))

            manifest["targets"][0]["case"] = "demo"
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors2 = guard.verify_manifest(mpath)
            self.assertIn("assertions_file 不得越出 manifest 所在目录", "\n".join(errors2))

            manifest["targets"][0]["assertions_file"] = "demo.assertions.json"
            manifest["targets"].append(
                {**manifest["targets"][0], "case": "demo-copy", "candidate_ids": ["X-9"]}
            )
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            _m, errors3 = guard.verify_manifest(mpath)
            self.assertIn("重复指向同一文件", "\n".join(errors3))

            # 批次 R 补充：case_name_problem 拦截冒号 ADS/盘符逃逸、保留设备名、别名与控制字符
            for ok_name in ("i2c-pullup-min", "demo.copy-1", "案例甲"):
                self.assertIsNone(guard.case_name_problem(ok_name), ok_name)
            bad_names = (
                "C:", "foo:bar", "NUL", "con", "COM1", "lpt9.txt", "CONIN$",
                " leading", "trailing ", "trailing.", "a\nb", "a\x00b", "x" * 101, "CON.txt",
            )
            for bad_name in bad_names:
                self.assertIsNotNone(guard.case_name_problem(bad_name), bad_name)

            manifest_clean = json.loads(mpath.read_text(encoding="utf-8"))
            manifest_clean["targets"] = [manifest_clean["targets"][0]]
            for bad_case in ("C:evil", "foo:stream", "NUL", "con.state", "bad\nname", "trail. ", "nul"):
                m_bad = json.loads(json.dumps(manifest_clean))
                m_bad["targets"][0]["case"] = bad_case
                mpath.write_text(json.dumps(m_bad, ensure_ascii=False), encoding="utf-8")
                _m_b, errs_b = guard.verify_manifest(mpath)
                self.assertTrue(errs_b, bad_case)

            # run_batches 在写 state/record 或发起调用前即被 verify_manifest 拒绝
            sys_tools = str(Path(__file__).resolve().parents[1] / "tools")
            if sys_tools not in sys.path:
                sys.path.insert(0, sys_tools)
            import run_stage4_batches as _rbs_r

            m_path_case = m_bad
            m_path_case["targets"][0]["case"] = "CON"
            m_path_case["reviewers"] = [
                "deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra",
            ]
            mpath.write_text(json.dumps(m_path_case, ensure_ascii=False), encoding="utf-8")
            work_r = tmp / "batch-work-should-stay-empty"
            rec_r = tmp / "batch-rec-should-stay-empty"
            with self.assertRaisesRegex(ValueError, "manifest 校验未通过"):
                _rbs_r.run_batches(mpath, rec_r, work_r, call=lambda *a, **k: None)
            self.assertFalse(work_r.exists())
            self.assertFalse(rec_r.exists())

            # candidates.json 带冒号案例名时 validate_candidates 报错、stage_candidates 不建目录
            import check_crosscheck_expansion as _cce_r
            cand_src = _cce_r.DEFAULT_CANDIDATES
            cand_doc = json.loads(cand_src.read_text(encoding="utf-8"))
            cand_doc["targets"][0]["case"] = "i2c:evil"
            cand_tmp = tmp / "bad-candidates.json"
            cand_tmp.write_text(json.dumps(cand_doc, ensure_ascii=False), encoding="utf-8")
            v_errs = _cce_r.validate_candidates(cand_tmp)
            self.assertTrue(any("冒号" in e for e in v_errs), v_errs)
            stage_target = tmp / "stage-out-should-not-exist"
            with self.assertRaises(ValueError):
                _cce_r.stage_candidates(stage_target, cand_tmp)
            self.assertFalse(stage_target.exists())


    def test_malformed_encoding_is_reported_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath, records, _record = self._make(tmp)
            (records / "demo.record.json").write_bytes(b"\xff\xfe\x00")
            report, errors = guard.verify_records(mpath, records)
            self.assertFalse(report["summary"]["all_complete"])
            self.assertIn("记录不可读或不是合法 JSON", "\n".join(errors))

            pf = tmp / "preflight.bin"
            pf.write_bytes(b"\xff\xfe\x00")
            pf_errors = guard.verify_preflight(pf, REVIEWERS)
            self.assertIn("预检文件不可读或不是合法 JSON", "\n".join(pf_errors))

            mpath.write_bytes(b"\xff\xfe\x00")
            manifest, errors2 = guard.verify_manifest(mpath)
            self.assertIsNone(manifest)
            self.assertIn("manifest 不可读或不是合法 JSON", "\n".join(errors2))
            # 批次 AD：超大整数 JSON（普通 ValueError）与深层嵌套 JSON（旧版 RecursionError）均报告而非崩溃
            import contextlib as _ctx_ad
            import io as _io_ad
            (tmp / "ad").mkdir(parents=True, exist_ok=True)
            mpath2, records2, _rec2 = self._make(tmp / "ad")
            big_int_payload = '{"schema": 1, "x": ' + "9" * 5000 + '}'
            # 批次 BU：Python 3.15 起 json 解码器可迭代解析深嵌套（不再抛 RecursionError），深层
            # payload 会成功解析为 dict 后被 schema/语义校验拒绝；只要求「不崩溃 + 被拒绝」，
            # 不绑定某条具体错误文案（3.13 及更早仍是「不可读或不是合法 JSON」）。
            deep_payload = '{"a":' + "[" * 20000 + "]" * 20000 + '}'

            mpath2.write_text(big_int_payload, encoding="utf-8")
            m_obj, m_errs = guard.verify_manifest(mpath2)
            self.assertIsNone(m_obj)
            self.assertIn("manifest 不可读或不是合法 JSON", "\n".join(m_errs))
            pf_bad = tmp / "ad-pf.json"
            pf_bad.write_text(big_int_payload, encoding="utf-8")
            pf_errs = guard.verify_preflight(pf_bad, REVIEWERS)
            self.assertIn("预检文件不可读或不是合法 JSON", "\n".join(pf_errs))
            with _ctx_ad.redirect_stdout(_io_ad.StringIO()), _ctx_ad.redirect_stderr(_io_ad.StringIO()):
                rc_ad = guard.main([
                    "--manifest", str(mpath2), "--records-dir", str(records2),
                ])
            self.assertEqual(rc_ad, 1)

            mpath2.write_text(deep_payload, encoding="utf-8")
            m_obj, m_errs = guard.verify_manifest(mpath2)
            self.assertIsNone(m_obj)
            self.assertTrue(m_errs, "深层嵌套 manifest 必须被拒绝")
            pf_bad.write_text(deep_payload, encoding="utf-8")
            self.assertTrue(guard.verify_preflight(pf_bad, REVIEWERS), "深层嵌套预检必须被拒绝")
            with _ctx_ad.redirect_stdout(_io_ad.StringIO()), _ctx_ad.redirect_stderr(_io_ad.StringIO()):
                rc_ad = guard.main([
                    "--manifest", str(mpath2), "--records-dir", str(records2),
                ])
            self.assertEqual(rc_ad, 1)

            # 记录文件超深/超大整数同样降级（不崩溃、all_complete=False、有错误）
            (tmp / "ad-rec").mkdir(parents=True, exist_ok=True)
            mpath2_clean, records2_clean, _ = self._make(tmp / "ad-rec")
            (records2_clean / "demo.record.json").write_text(big_int_payload, encoding="utf-8")
            rep_ad, errs_ad = guard.verify_records(mpath2_clean, records2_clean)
            self.assertFalse(rep_ad["summary"]["all_complete"])
            self.assertIn("记录不可读或不是合法 JSON", "\n".join(errs_ad))
            (records2_clean / "demo.record.json").write_text(deep_payload, encoding="utf-8")
            rep_ad, errs_ad = guard.verify_records(mpath2_clean, records2_clean)
            self.assertFalse(rep_ad["summary"]["all_complete"])
            self.assertTrue(errs_ad, "深层嵌套记录必须被拒绝")

            # source_candidates 为超深/超大整数 JSON 时 verify_manifest 不崩且拒绝
            m_doc_c = json.loads(mpath2_clean.read_text(encoding="utf-8"))
            cand_ad = mpath2_clean.parent / "cand-ad.json"
            m_doc_c["source_candidates"] = cand_ad.name
            mpath2_clean.write_text(json.dumps(m_doc_c, ensure_ascii=False), encoding="utf-8")
            cand_ad.write_text(big_int_payload, encoding="utf-8")
            _mo, errs_src = guard.verify_manifest(mpath2_clean)
            self.assertTrue(any("候选档案不可读" in e for e in errs_src), errs_src)
            cand_ad.write_text(deep_payload, encoding="utf-8")
            _mo, errs_src = guard.verify_manifest(mpath2_clean)
            self.assertTrue(errs_src, "深层嵌套 source_candidates 必须被拒绝")
            # 批次 AD：预检 timeout 为超 int->float 范围大整数时返回错误列表而非 OverflowError
            pf_to = tmp / "ad-pf-to.json"
            pf_to.write_text('{"timeout": ' + "9" * 400 + ', "results": []}', encoding="utf-8")
            pf_to_errs = guard.verify_preflight(pf_to, REVIEWERS)
            self.assertTrue(any("timeout 必须是有限正数" in e for e in pf_to_errs), pf_to_errs)
            # 批次 AD：路径类型防 fd 误开、str 路径兼容、--json 参数强校验
            m_int, e_int = guard.verify_manifest(0)
            self.assertIsNone(m_int)
            self.assertTrue(e_int)
            m_str_ok, e_str_ok = guard.verify_manifest(str(mpath2_clean))
            self.assertIsNotNone(m_str_ok, e_str_ok)
            rep_str, _err_str = guard.verify_records(str(mpath2_clean), str(records2_clean))
            self.assertIn("summary", rep_str)
            _r_bad, e_r_bad = guard.verify_records(mpath2_clean, 0)
            self.assertTrue(any("records_dir 必须是非空路径" in e for e in e_r_bad))
            with self.assertRaises(ValueError):
                guard._guard_json_output(
                    123, manifest_path=mpath2_clean, preflight_path=None,
                    records_dir=records2_clean, root=tmp,
                )


class TestExpansionRecordsQuorum(unittest.TestCase):
    def _four_setup(self, tmp: Path, *, fail_one: bool = True):
        mpath, records, record = TestExpansionRecordsGuard()._make(tmp)
        revs = [
            "deepseek/deepseek-chat",
            "minimax/minimax-m4",
            "moonshot/kimi-k3",
            "gemini/gemini-4-neon",
        ]
        mdoc = json.loads(mpath.read_text(encoding="utf-8"))
        mdoc["reviewers"] = revs
        mpath.write_text(json.dumps(mdoc, ensure_ascii=False, indent=2), encoding="utf-8")
        calls = [
            {
                "assertion_id": aid,
                "reviewer": rv,
                "ok": True,
                "verdict": "PASS",
                "skipped_reason": "",
                "error": "",
                "attempts": 1,
                "reused": False,
            }
            for aid in ("X-1", "X-2")
            for rv in revs
        ]
        summary = dict(record["summary"])
        if fail_one:
            for c in calls:
                if c["assertion_id"] == "X-1" and c["reviewer"] == revs[-1]:
                    c["ok"] = False
                    c["error"] = "HTTP 403 insufficient_user_quota (simulated)"
            summary["consensus"] = 1
            summary["incomplete"] = 1
        record = dict(record, reviewers=list(revs), calls=calls, real_model_calls=8, summary=summary)
        (records / "demo.record.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return mpath, records, record

    def test_quorum_allows_partial_slot_and_preserves_strict_flags(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with tempfile.TemporaryDirectory() as td:
            mpath, records, _rec = self._four_setup(Path(td), fail_one=True)
            rep_def, errs_def = guard.verify_records(mpath, records)
            self.assertNotEqual(errs_def, [])
            self.assertFalse(rep_def["summary"]["all_complete"])
            self.assertNotIn("min_reviewers", rep_def["summary"])

            rep_q, errs_q = guard.verify_records(mpath, records, min_reviewers=3)
            self.assertEqual(errs_q, [], errs_q)
            self.assertTrue(rep_q["summary"]["quorum_satisfied"])
            self.assertFalse(rep_q["summary"]["all_complete"])
            self.assertEqual(rep_q["summary"]["ok_calls"], 7)
            self.assertEqual(len(rep_q["targets"][0]["non_quorum_slots"]), 1)
            self.assertTrue(rep_q["targets"][0]["ok"])

            with redirect_stdout(StringIO()):
                rc_q = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records), "--min-reviewers", "3",
                ])
                rc_default = guard.main([
                    "--manifest", str(mpath), "--records-dir", str(records),
                ])
            self.assertEqual((rc_q, rc_default), (0, 1))

    def test_quorum_rejects_below_threshold_and_invalid_params(self):
        with tempfile.TemporaryDirectory() as td:
            mpath, records, _rec = self._four_setup(Path(td), fail_one=True)
            rep_q4, errs_q4 = guard.verify_records(mpath, records, min_reviewers=4)
            self.assertNotEqual(errs_q4, [])
            self.assertFalse(rep_q4["summary"]["quorum_satisfied"])
            for bad_val in (True, 2, 0, "3", 5, -1):
                with self.subTest(bad_val=bad_val):
                    _r, errs_bad = guard.verify_records(mpath, records, min_reviewers=bad_val)
                    self.assertTrue(errs_bad)

    def test_merge_candidates_respects_quorum_gate(self):
        import merge_expansion_candidates as merger

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            case_dir = root / "cases" / "demo"
            case_dir.mkdir(parents=True)
            (case_dir / "assertions.json").write_text(
                json.dumps({"case": "demo", "assertions": []}), encoding="utf-8"
            )
            mpath, records, _rec = self._four_setup(root, fail_one=True)
            with self.assertRaises(ValueError):
                merger.merge_candidates(mpath, records, root=root, dry_run=True)
            plan = merger.merge_candidates(
                mpath, records, root=root, dry_run=True, min_reviewers=3
            )
            self.assertEqual(plan["summary"]["would_add"], 2)
            self.assertEqual(plan["review_quorum"]["min_reviewers"], 3)
            self.assertFalse(plan["review_quorum"]["strict_all_complete"])
            self.assertTrue(plan["review_quorum"]["quorum_satisfied"])

    def test_expansion_tool_json_loaders_reject_duplicate_keys(self):
        import check_crosscheck_expansion as exp_checker
        import merge_expansion_candidates as merger

        with tempfile.TemporaryDirectory() as td:
            dup = Path(td) / "dup.json"
            dup.write_text('{"schema":1,"schema":2}', encoding="utf-8")
            for name, fn in (
                ("check_expansion_records", guard._load_json),
                ("check_crosscheck_expansion", exp_checker._load_json),
                ("merge_expansion_candidates", merger._load_json),
            ):
                with self.subTest(tool=name):
                    with self.assertRaises(ValueError) as ctx:
                        fn(dup)
                    self.assertIn("重复字段", str(ctx.exception))
            _m, errs = guard.verify_manifest(dup)
            self.assertIsNone(_m)
            self.assertTrue(any("重复字段" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
