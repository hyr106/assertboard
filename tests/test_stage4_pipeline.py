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
                # 候选已正式并入主仓案例；演练需先剔除候选重建「并入前基线」，
                # 才能验证首次并入 added=75 与二次幂等 skipped_existing=75。
                cand_id_set = set(target["candidate_ids"])
                base_doc["assertions"] = [
                    a for a in base_doc.get("assertions", [])
                    if a.get("id") not in cand_id_set
                ]
                dst.write_text(
                    json.dumps(base_doc, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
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

        # ── 阶段 4 分批执行器 run_stage4_batches 端到端（离线 mock call，repo cases 只读）──
        import run_stage4_batches as batch_runner
        from assertboard.crosscheck import Reviewer
        from assertboard.llm.preflight import probe_reviewers
        from assertboard.llm.provider import ChatResult, LLMError

        rv_objs = [Reviewer(*rv.split("/", 1)) for rv in reviewers]
        pf_real = probe_reviewers(
            rv_objs,
            call=lambda m, **kw: ChatResult(
                content="OK", model=kw.get("model", "m"), provider=kw.get("provider", "p"), elapsed_ms=1
            ),
        )
        self.assertTrue(pf_real["ok"])

        subset = ["i2c-pullup-min", "mounting-holes-m3"]

        def forbidden_call(messages, **kw):
            raise AssertionError("该场景绝不应发起模型调用")

        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            stg = t / "stage"
            expansion.stage_candidates(stg)
            mpath = stg / "manifest.json"
            pf_path = t / "preflight-real.json"
            pf_path.write_text(json.dumps(pf_real, ensure_ascii=False, indent=2), encoding="utf-8")

            # 1) 预检未通过 / 缺预检 / 目录指向 cases/ 内：硬拒绝且 0 模型调用
            bad_pf = t / "bad-pf.json"
            bad_pf.write_text(json.dumps({"probe_version": pf_real["probe_version"], "ok": False, "failed": 1, "results": []}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "预检"):
                batch_runner.run_batches(
                    mpath, t / "r1", t / "w1", preflight_path=bad_pf,
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )
            with self.assertRaisesRegex(ValueError, "preflight"):
                batch_runner.run_batches(
                    mpath, t / "r2", t / "w2", preflight_path=None,
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )
            with self.assertRaisesRegex(ValueError, "不得位于案例目录"):
                batch_runner.run_batches(
                    mpath, ROOT / "cases", t / "w3", preflight_path=pf_path,
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )
            # 批次 AD：run_batches 路径参数类型、已存在普通文件、--json 类型均抛 ValueError 且 0 调用
            with self.assertRaisesRegex(ValueError, "manifest_path"):
                batch_runner.run_batches(
                    0, t / "r_cfg", t / "w_cfg", preflight_path=pf_path,
                    repo_root=ROOT, call=forbidden_call,
                )
            rec_file_ad = t / "rec-is-file"
            rec_file_ad.write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "普通文件"):
                batch_runner.run_batches(
                    mpath, rec_file_ad, t / "w_file", preflight_path=pf_path,
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )
            with self.assertRaises(ValueError):
                batch_runner._guard_batch_summary_output(
                    123, manifest_path=mpath, preflight_path=pf_path,
                    records_dir=t / "r", work_dir=t / "w", root_dir=ROOT,
                )
            # 批次 AD：state 文件深层嵌套损坏时不抛 RecursionError，自动按无 state 恢复
            deep_state_txt = "[" * 20000 + "]" * 20000
            bad_state_p = t / "bad-deep.state.json"
            bad_state_p.write_text(deep_state_txt, encoding="utf-8")
            self.assertEqual(batch_runner._load_state(bad_state_p), {})
            # 批次 AD：单案例 run_crosscheck 抛 OSError（权限/目录占用）只标该案例 error 并落盘汇总
            from unittest import mock as _mock_ad
            with _mock_ad.patch.object(
                batch_runner, "run_crosscheck",
                side_effect=PermissionError("simulated read permission denied"),
            ):
                s_perm = batch_runner.run_batches(
                    mpath, t / "rec_perm_ad", t / "work_perm_ad", preflight_path=pf_path,
                    repo_root=ROOT, cases=["i2c-pullup-min"], call=forbidden_call,
                    workers=1, max_rounds=2,
                )
            self.assertEqual(s_perm["cases"][0]["status"], "error")
            self.assertIn("PermissionError", s_perm["cases"][0].get("error", ""))
            self.assertTrue((t / "work_perm_ad" / "batch-summary.json").is_file())

            # 2) 多轮小预算 + 瞬时 503 失败 → max_rounds 暂停 → 跨进程恢复完成 → 再次运行幂等零调用
            calls_n = {"n": 0}

            def flaky_then_ok(messages, **kw):
                calls_n["n"] += 1
                if calls_n["n"] <= 9:
                    raise LLMError("HTTP 503 transient overload")
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "数值 3.3V 满足范围", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=5,
                )

            b1 = batch_runner.run_batches(
                mpath, t / "rec", t / "work", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=4, max_rounds=2, cases=subset,
                workers=1, verify_digest=True, call=flaky_then_ok,
            )
            self.assertFalse(b1["ok"])
            c1_i2c = next(c for c in b1["cases"] if c["case"] == "i2c-pullup-min")
            self.assertEqual(c1_i2c["status"], "max_rounds_reached")
            self.assertTrue((t / "work" / "i2c-pullup-min.round-0001.json").is_file())
            self.assertTrue((t / "work" / "i2c-pullup-min.round-0002.json").is_file())
            r1_round1_before = (t / "work" / "i2c-pullup-min.round-0001.json").read_bytes()

            # 模拟进程重启后第二次调用（无内存状态），从 state 记录的第 2 轮自动 resume
            b2 = batch_runner.run_batches(
                mpath, t / "rec", t / "work", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=5, max_rounds=50, cases=subset,
                workers=3, verify_digest=True, call=flaky_then_ok,
            )
            self.assertTrue(b2["ok"], json.dumps(b2, ensure_ascii=False)[:1500])
            self.assertTrue(all(c["status"] in ("complete", "already_complete") for c in b2["cases"]))
            c2_i2c = next(c for c in b2["cases"] if c["case"] == "i2c-pullup-min")
            self.assertEqual(c2_i2c["status"], "complete")
            self.assertGreaterEqual(c2_i2c["rounds_total"], 3)
            self.assertGreaterEqual(c2_i2c["rounds_this_run"], 1)
            # 历史轮文件绝不覆盖
            self.assertEqual(
                (t / "work" / "i2c-pullup-min.round-0001.json").read_bytes(),
                r1_round1_before,
            )
            self.assertTrue((t / "work" / "i2c-pullup-min.round-0003.json").is_file())

            b3 = batch_runner.run_batches(
                mpath, t / "rec", t / "work", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=5, max_rounds=50, cases=subset,
                workers=3, verify_digest=True, call=forbidden_call,
            )
            self.assertTrue(b3["ok"])
            self.assertEqual(b3["session_new_model_calls"], 0)
            self.assertTrue(all(c["status"] == "already_complete" for c in b3["cases"]))

            # 完成子集的记录通过权威 verify_records（含 verify_digest）
            _rep, errs = batch_runner.records_guard.verify_records(
                mpath, t / "rec", pf_path, verify_digest=True, repo_root=ROOT
            )
            sub_target_reports = [x for x in _rep["targets"] if x["case"] in subset]
            self.assertTrue(all(x["ok"] for x in sub_target_reports), errs[:3])

            # 3) 全局预算硬顶：实际 call 次数与 real_model_calls 均不超过 global_max_calls
            cap_calls = {"n": 0}

            def ok_counter(messages, **kw):
                cap_calls["n"] += 1
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足 12 项指标", "confidence": "high"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            bg = batch_runner.run_batches(
                mpath, t / "rec-g", t / "work-g", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=3, global_max_calls=7, max_rounds=50,
                cases=subset, workers=1, verify_digest=True, call=ok_counter,
            )
            self.assertFalse(bg["ok"])
            self.assertTrue(bg["global_paused_reason"])
            self.assertLessEqual(bg["session_new_model_calls"], 7)
            self.assertEqual(cap_calls["n"], bg["session_new_model_calls"])

            # 4) 配额熔断：某厂商 402 时全局安全暂停，不继续烧其它案例请求
            q_calls = {"deepseek": 0, "total": 0}

            def quota_call(messages, **kw):
                q_calls["total"] += 1
                if kw.get("provider") == "deepseek":
                    q_calls["deepseek"] += 1
                    raise LLMError("HTTP 402 insufficient_quota 余额不足")
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足 5 项指标"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            bq = batch_runner.run_batches(
                mpath, t / "rec-q", t / "work-q", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=20, max_rounds=10,
                cases=subset, workers=1, verify_digest=True, call=quota_call,
            )
            self.assertFalse(bq["ok"])
            self.assertIn("配额", bq["global_paused_reason"])
            self.assertEqual(len(bq["cases"]), 1)
            self.assertEqual(bq["cases"][0]["status"], "quota_paused")
            self.assertLessEqual(q_calls["deepseek"], 2)

            # 5) 速率限流 429（含 quota exceeded 文案）：不触发欠费熔断，连续无进展达到阈值后 rate_limit_paused，稍后恢复
            rl_state = {"on": True, "calls": 0}

            def rate_limit_call(messages, **kw):
                rl_state["calls"] += 1
                if rl_state["on"] and kw.get("provider") == "gemini":
                    raise LLMError(
                        '模型调用失败 HTTP 429 响应: {"error":{"message":"Quota exceeded for generate_content_requests_per_minute"}}'
                    )
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足 8 项要求"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            br1 = batch_runner.run_batches(
                mpath, t / "rec-rl", t / "work-rl", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=20, max_rounds=20,
                cases=subset, workers=1, verify_digest=True, call=rate_limit_call,
                rate_limit_sleep_s=0, max_rate_limit_stalls=2,
            )
            self.assertFalse(br1["ok"])
            self.assertIn("限流", br1["global_paused_reason"])
            self.assertEqual(len(br1["cases"]), 1)
            self.assertEqual(br1["cases"][0]["status"], "rate_limit_paused")
            # 前两轮仍在补预算跳过的非 gemini 槽位（ok 数仍增长），第 3、4 轮只剩 gemini 429 空转触发停滞阈值 2
            self.assertEqual(br1["cases"][0]["rounds_this_run"], 4)
            self.assertEqual(br1["cases"][0]["slots"]["quota_exhausted"], 0)
            self.assertGreater(br1["cases"][0]["slots"]["rate_limited"], 0)

            # 限流窗口过去后重新执行：从 state 记录的轮次恢复并完成所选案例
            rl_state["on"] = False
            br2 = batch_runner.run_batches(
                mpath, t / "rec-rl", t / "work-rl", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=20, max_rounds=20,
                cases=subset, workers=1, verify_digest=True, call=rate_limit_call,
                rate_limit_sleep_s=0, max_rate_limit_stalls=3,
            )
            self.assertTrue(br2["ok"], json.dumps(br2, ensure_ascii=False)[:1200])
            self.assertTrue(all(c["status"] in ("complete", "already_complete") for c in br2["cases"]))

            # 5b) Retry-After 轮间动态冷却：采纳上游秒数、封顶 max_rate_limit_sleep_s、NaN usage 不入归档
            from unittest import mock as _mock

            m_doc_cap = json.loads(mpath.read_text(encoding="utf-8"))
            n_cand_cap = len(next(
                t for t in m_doc_cap["targets"] if t["case"] == "i2c-pullup-min"
            )["candidate_ids"])
            ra_state = {"moonshot_calls": 0}

            def ra_call_45(messages, **kw):
                if kw.get("provider") == "moonshot" and ra_state["moonshot_calls"] < n_cand_cap:
                    ra_state["moonshot_calls"] += 1
                    raise LLMError(
                        "模型调用失败 HTTP 429\n【速率限流提示】请稍后重跑（Retry-After: 45）"
                    )
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足 8 项要求"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                    usage={
                        "total_tokens": 10,
                        "bad": float("nan"),
                        "completion_tokens_details": {"reasoning_tokens": 3, "bad2": float("inf")},
                    },
                )

            with _mock.patch.object(batch_runner.time, "sleep") as m_sleep_45:
                br_ra45 = batch_runner.run_batches(
                    mpath, t / "rec-ra45", t / "work-ra45", preflight_path=pf_path,
                    repo_root=ROOT, batch_max_calls=100, max_rounds=10,
                    cases=["i2c-pullup-min"], workers=1, verify_digest=True, call=ra_call_45,
                    rate_limit_sleep_s=5, max_rate_limit_sleep_s=120, max_rate_limit_stalls=5,
                )
            self.assertTrue(br_ra45["ok"], json.dumps(br_ra45, ensure_ascii=False)[:1000])
            sleeps_45 = [c.args[0] for c in m_sleep_45.call_args_list]
            self.assertEqual(sleeps_45, [45.0])
            r45_text = (t / "work-ra45" / "i2c-pullup-min.round-0001.json").read_text(encoding="utf-8")
            self.assertNotIn("NaN", r45_text)
            self.assertNotIn("Infinity", r45_text)
            r45_doc = json.loads(
                r45_text,
                parse_constant=lambda c: (_ for _ in ()).throw(ValueError(f"非法 JSON 常量: {c}")),
            )
            ok_rvs = [
                rv for it in r45_doc["items"] for rv in it["reviews"] if rv.get("ok") is True
            ]
            self.assertTrue(ok_rvs)
            self.assertTrue(
                all("bad" not in rv.get("usage", {}) for rv in ok_rvs)
            )
            self.assertTrue(
                all(
                    rv.get("usage", {}).get("completion_tokens_details") == {"reasoning_tokens": 3}
                    for rv in ok_rvs
                )
            )

            # 首轮所有 moonshot 槽位（恰好 n_cand 个）429 带超大 Retry-After，第二轮全部成功
            ra_big_state = {"moonshot_calls": 0}

            def ra_capped_rounds(messages, **kw):
                if kw.get("provider") == "moonshot" and ra_big_state["moonshot_calls"] < n_cand_cap:
                    ra_big_state["moonshot_calls"] += 1
                    raise LLMError("HTTP 429（Retry-After: 999999）")
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足 8 项要求"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            with _mock.patch.object(batch_runner.time, "sleep") as m_sleep_cap:
                br_cap = batch_runner.run_batches(
                    mpath, t / "rec-racap", t / "work-racap", preflight_path=pf_path,
                    repo_root=ROOT, batch_max_calls=100, max_rounds=10,
                    cases=["i2c-pullup-min"], workers=1, verify_digest=True, call=ra_capped_rounds,
                    rate_limit_sleep_s=10, max_rate_limit_sleep_s=30, max_rate_limit_stalls=5,
                )
            self.assertTrue(br_cap["ok"], json.dumps(br_cap, ensure_ascii=False)[:1000])
            cap_sleeps = [c.args[0] for c in m_sleep_cap.call_args_list]
            self.assertEqual(cap_sleeps, [30.0])

            # HTTP-date 形式的 Retry-After 不解析为数字秒数，回退默认冷却；纯辅助函数直接校验
            study_hdr_date = {
                "items": [{"id": "X", "reviews": [
                    {"ok": False, "error": "HTTP 429（Retry-After: Wed, 25 Dec 2026 10:00:00 GMT）"}
                ]}]
            }
            self.assertEqual(batch_runner._rate_limit_sleep_seconds(study_hdr_date, 12.0, 60.0), 12.0)

            for bad_cap in (-1, True, float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    batch_runner.run_batches(
                        mpath, t / "r-badcap", t / "w-badcap", preflight_path=pf_path,
                        repo_root=ROOT, max_rate_limit_sleep_s=bad_cap,
                    )

            import io as _io
            import contextlib as _ctx
            with _ctx.redirect_stderr(_io.StringIO()):
                rc_cli = batch_runner.main([
                    "--manifest", str(mpath), "--preflight", str(pf_path),
                    "--records-dir", str(t / "r-cli-cap"), "--work-dir", str(t / "w-cli-cap"),
                    "--max-rate-limit-sleep", "-3",
                ])
            self.assertEqual(rc_cli, 2)

            # 6) 欠账矛盾复核（ok=True 但 recheck 500 未成功）不得被 verify_records 判 complete，
            #    也不得在下一轮批量执行器启动时被当作 already_complete 跳过
            pend_state = {"recheck_ok": False, "initial_calls": 0, "recheck_calls": 0}

            def pending_recheck_call(messages, **kw):
                content = str(messages[-1].get("content", "")) if messages else ""
                if "请重新逐句核对理由与判定口径" in content:
                    pend_state["recheck_calls"] += 1
                    if not pend_state["recheck_ok"]:
                        raise LLMError("HTTP 500 recheck transient error")
                    return ChatResult(
                        content=json.dumps({"verdict": "PASS", "reason": "复核确认满足 8 项要求"}),
                        model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                    )
                pend_state["initial_calls"] += 1
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "违反要求但按测试故意答 PASS"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            bp1 = batch_runner.run_batches(
                mpath, t / "rec-pend", t / "work-pend", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=200, max_rounds=1,
                cases=subset, workers=1, verify_digest=True, call=pending_recheck_call,
                rate_limit_sleep_s=0,
            )
            self.assertEqual(bp1["cases"][0]["status"], "max_rounds_reached")
            # 初始 7×5=35 全部 ok=True 完成，recheck 均 500 → 35 个欠账槽位
            self.assertEqual(bp1["cases"][0]["slots"]["ok"], 0)
            self.assertEqual(bp1["cases"][0]["slots"]["pending_recheck"], 35)
            vr_pend, _errs_pend = batch_runner.records_guard.verify_records(
                Path(mpath), t / "rec-pend", pf_path, verify_digest=True, repo_root=ROOT
            )
            self.assertTrue(all(not t["ok"] for t in vr_pend["targets"]))
            self.assertFalse(vr_pend["summary"]["all_complete"])
            expected_pend = sum(c["slots"]["pending_recheck"] for c in bp1["cases"])
            self.assertEqual(expected_pend, 40)  # 7 + 1 条候选 × 5 家复核员

            init_before = pend_state["initial_calls"]
            recheck_before = pend_state["recheck_calls"]
            pend_state["recheck_ok"] = True
            bp2 = batch_runner.run_batches(
                mpath, t / "rec-pend", t / "work-pend", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=200, max_rounds=5,
                cases=subset, workers=1, verify_digest=True, call=pending_recheck_call,
                rate_limit_sleep_s=0,
            )
            self.assertTrue(bp2["ok"], json.dumps(bp2, ensure_ascii=False)[:1200])
            self.assertEqual(bp2["cases"][0]["status"], "complete")
            # 只补发欠账 recheck，绝不重发初始提示词
            self.assertEqual(pend_state["initial_calls"], init_before)
            self.assertEqual(pend_state["recheck_calls"] - recheck_before, expected_pend)

            # 7) 历史轮归档绝不覆盖：即使 .state.json 丢失/序号归零，旧 round-0001.json 仍原样保留
            arch_work = t / "work-arch"

            def pass_call(messages, **kw):
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足要求"}),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            ba = batch_runner.run_batches(
                mpath, t / "rec-arch1", arch_work, preflight_path=pf_path,
                repo_root=ROOT, cases=["i2c-pullup-min"], workers=1,
                verify_digest=True, call=pass_call, rate_limit_sleep_s=0,
            )
            self.assertTrue(ba["ok"])
            old_rounds = {
                p.name: p.read_bytes()
                for p in arch_work.glob("i2c-pullup-min.round-*.json")
            }
            self.assertIn("i2c-pullup-min.round-0001.json", old_rounds)
            # 人为把 state 改坏（模拟旧代 state / assertions_sha256 变化），并使用全新 records_dir 避免 already_complete
            state_file = arch_work / "i2c-pullup-min.state.json"
            st_obj = json.loads(state_file.read_text(encoding="utf-8"))
            st_obj["assertions_sha256"] = "0" * 64
            st_obj["rounds_total"] = 0
            state_file.write_text(json.dumps(st_obj), encoding="utf-8")

            bb = batch_runner.run_batches(
                mpath, t / "rec-arch2", arch_work, preflight_path=pf_path,
                repo_root=ROOT, cases=["i2c-pullup-min"], workers=1,
                verify_digest=True, call=pass_call, rate_limit_sleep_s=0,
            )
            self.assertTrue(bb["ok"])
            self.assertEqual(bb["cases"][0]["status"], "complete")
            for name, raw_bytes in old_rounds.items():
                self.assertEqual((arch_work / name).read_bytes(), raw_bytes)
            self.assertTrue((arch_work / "i2c-pullup-min.round-0002.json").is_file())

            # 8) 永久性请求错误（上下文超长/模型名不存在）防空耗：首轮全部命中即安全暂停，
            #    不跑满 max_rounds；混有瞬态 500 时不误触发立即暂停
            perm_counter = {"n": 0}

            def perm_error_call(messages, **kw):
                perm_counter["n"] += 1
                raise LLMError(
                    "模型调用失败 HTTP 400：This model's maximum context length is 32768 tokens (context_length_exceeded)"
                )

            bn1 = batch_runner.run_batches(
                mpath, t / "rec-nr1", t / "work-nr1", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=40, max_rounds=20,
                cases=["i2c-pullup-min"], workers=2, verify_digest=True,
                call=perm_error_call, rate_limit_sleep_s=0,
            )
            self.assertFalse(bn1["ok"])
            self.assertIn("永久性请求错误", bn1["global_paused_reason"])
            self.assertEqual(len(bn1["cases"]), 1)
            nc = bn1["cases"][0]
            self.assertEqual(nc["status"], "request_error_paused")
            self.assertEqual(nc["rounds_this_run"], 1)
            self.assertGreater(nc["slots"]["non_retryable"], 0)
            self.assertEqual(nc["slots"]["quota_exhausted"], 0)
            self.assertEqual(nc["slots"]["rate_limited"], 0)
            self.assertEqual(bn1["session_new_model_calls"], nc["new_model_calls"])
            self.assertEqual(perm_counter["n"], nc["new_model_calls"])
            # 首轮 workers=2 并发可能部分超预算未发出，但发出的调用数远小于 20 轮预算
            self.assertLessEqual(nc["new_model_calls"], 40)
            self.assertGreater(nc["digest_chars"], 500)

            mix_counter = {"n": 0}

            def mixed_call(messages, **kw):
                mix_counter["n"] += 1
                if kw.get("provider") == "deepseek":
                    raise LLMError("HTTP 400 context_length_exceeded maximum context length")
                raise LLMError("HTTP 500 transient upstream error")

            bn2 = batch_runner.run_batches(
                mpath, t / "rec-nr2", t / "work-nr2", preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=30, max_rounds=3,
                cases=["i2c-pullup-min"], workers=1, verify_digest=True,
                call=mixed_call, rate_limit_sleep_s=0,
            )
            self.assertFalse(bn2["ok"])
            # 首轮既有永久 400 又有瞬态 500，不能当作纯永久性错误在首轮立即全局暂停
            self.assertNotEqual(bn2["cases"][0]["status"], "request_error_paused")
            self.assertEqual(bn2["cases"][0]["rounds_this_run"], 3)

            # 9) 合并器深层加固：非 dict/空 id/重复 ID 在写盘前干净拒绝（零部分写入）、
            #    POSIX 权限保持、第 2 案例 replace 失败原子回滚第 1 案例、--json 防覆盖合并输出
            import os
            import stat
            from unittest import mock

            m9root = t / "m9"
            repo9 = m9root / "repo"
            stage9 = m9root / "stage"
            rec9 = m9root / "records"
            for d in (stage9, rec9):
                d.mkdir(parents=True, exist_ok=True)
            m9 = stage9 / "manifest.json"
            pf9 = m9root / "pf.json"
            pf9.write_text('{"ok": true}', encoding="utf-8")
            rec_dummy = rec9 / "case-a.record.json"
            rec_dummy.write_text("REC-SENTINEL-DO-NOT-CLOBBER", encoding="utf-8")

            src_doc9 = json.loads(
                (ROOT / "cases" / "i2c-pullup-min" / "assertions.json").read_text(encoding="utf-8")
            )
            real_items9 = list(src_doc9["assertions"])

            def _reset_m9() -> None:
                for case, cid in (("case-a", "M9-CAND-A"), ("case-b", "M9-CAND-B")):
                    base_doc = dict(src_doc9)
                    b0 = dict(real_items9[0])
                    b0["id"] = f"M9-BASE-{case}"
                    cand = dict(real_items9[1 % len(real_items9)])
                    cand["id"] = cid
                    base_doc["assertions"] = [b0]
                    out_p = repo9 / "cases" / case / "assertions.json"
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    out_p.write_text(json.dumps(base_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    stg_doc = dict(base_doc)
                    stg_doc["assertions"] = [b0, cand]
                    (stage9 / f"{case}.json").write_text(
                        json.dumps(stg_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                m9.write_text(
                    json.dumps(
                        {
                            "reviewers": ["r1/m1", "r2/m2"],
                            "targets": [
                                {"case": "case-a", "candidate_ids": ["M9-CAND-A"], "assertions_file": "case-a.json"},
                                {"case": "case-b", "candidate_ids": ["M9-CAND-B"], "assertions_file": "case-b.json"},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )

            out_a9 = repo9 / "cases" / "case-a" / "assertions.json"
            out_b9 = repo9 / "cases" / "case-b" / "assertions.json"

            with mock.patch.object(merger.records_guard, "verify_records", return_value=({"ok": True}, [])):
                # (a) 正常合并 + POSIX 权限保持 + 幂等
                _reset_m9()
                os.chmod(out_a9, 0o644)
                r_m9 = merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(r_m9["summary"]["added"], 2)
                self.assertEqual(len(load_assertions(str(out_a9))[1]), 2)
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(out_a9.stat().st_mode), 0o644)
                r_m9b = merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(r_m9b["summary"]["added"], 0)
                self.assertEqual(r_m9b["summary"]["skipped_existing"], 2)

                # (b1) 后一个案例（case-b）含非 dict 条目：第一阶段抛 ValueError（非 AttributeError），case-a 零写入
                _reset_m9()
                snap_a = out_a9.read_bytes()
                bdoc = json.loads(out_b9.read_text(encoding="utf-8"))
                bdoc["assertions"].append("not-a-dict-entry")
                raw_b_bad = json.dumps(bdoc, ensure_ascii=False).encode("utf-8")
                out_b9.write_bytes(raw_b_bad)
                with self.assertRaises(ValueError):
                    merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(out_a9.read_bytes(), snap_a)
                self.assertEqual(out_b9.read_bytes(), raw_b_bad)

                # (b2) staged 候选 ID 重复：第一阶段拒绝，两个案例均不写盘
                _reset_m9()
                stg_a_p = stage9 / "case-a.json"
                sdoc = json.loads(stg_a_p.read_text(encoding="utf-8"))
                sdoc["assertions"].append(dict(sdoc["assertions"][1]))
                stg_a_p.write_text(json.dumps(sdoc, ensure_ascii=False), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "重复断言 ID"):
                    merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(out_a9.read_bytes(), snap_a)

                # (b3) 空/纯空白 id：第一阶段抛 ValueError
                _reset_m9()
                sdoc2 = json.loads(stg_a_p.read_text(encoding="utf-8"))
                sdoc2["assertions"][1]["id"] = "   "
                stg_a_p.write_text(json.dumps(sdoc2, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(ValueError):
                    merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(out_a9.read_bytes(), snap_a)

                # (c) 第二阶段 case-b 的 os.replace 失败：已替换的 case-a 原子回滚为逐字节一致且无残留临时文件
                _reset_m9()
                raw_a9 = out_a9.read_bytes()
                raw_b9 = out_b9.read_bytes()
                real_os_replace = os.replace

                def fail_on_b_replace(src, dst):
                    if os.path.normcase(str(dst)) == os.path.normcase(str(out_b9)):
                        raise OSError("simulated case-b replace failure")
                    return real_os_replace(src, dst)

                with mock.patch.object(merger.os, "replace", side_effect=fail_on_b_replace):
                    with self.assertRaisesRegex(ValueError, "已回滚 1 个已替换文件"):
                        merger.merge_candidates(m9, rec9, root=repo9)
                self.assertEqual(out_a9.read_bytes(), raw_a9)
                self.assertEqual(out_b9.read_bytes(), raw_b9)
                for case_p in (out_a9, out_b9):
                    leftovers = [n for n in os.listdir(case_p.parent) if n.endswith(".tmp")]
                    self.assertEqual(leftovers, [], f"残留临时文件: {leftovers}")

            # (d) main --json 报告路径防覆盖：在任何合并与 verify_records 调用之前返回 1（本工具 ValueError 契约）
            _reset_m9()
            pre_a9 = out_a9.read_bytes()
            pre_m9 = m9.read_bytes()
            bad_json_targets = [
                str(m9),
                str(out_a9),
                str(out_b9.parent / "nested" / "report.json"),
                str(rec_dummy),
                str(pf9),
            ]
            with mock.patch.object(
                merger.records_guard,
                "verify_records",
                side_effect=AssertionError("verify_records must NOT run when --json guard fails"),
            ):
                for bad_j in bad_json_targets:
                    with self.subTest(json_guard=bad_j):
                        rc_g = merger.main([
                            "--manifest", str(m9), "--records-dir", str(rec9),
                            "--preflight", str(pf9), "--root", str(repo9), "--json", bad_j,
                        ])
                        self.assertEqual(rc_g, 1)
            self.assertEqual(out_a9.read_bytes(), pre_a9)
            self.assertEqual(m9.read_bytes(), pre_m9)
            self.assertEqual(rec_dummy.read_text(encoding="utf-8"), "REC-SENTINEL-DO-NOT-CLOBBER")
            self.assertFalse((out_b9.parent / "nested" / "report.json").exists())

            # 合法外部 --json 路径正常写入报告
            ok_j = m9root / "merge-report-ok.json"
            with mock.patch.object(merger.records_guard, "verify_records", return_value=({"ok": True}, [])):
                rc_ok_j = merger.main([
                    "--manifest", str(m9), "--records-dir", str(rec9),
                    "--preflight", str(pf9), "--root", str(repo9), "--json", str(ok_j),
                ])
            self.assertEqual(rc_ok_j, 0)
            self.assertEqual(json.loads(ok_j.read_text(encoding="utf-8"))["summary"]["added"], 2)

            # 10) 批次 N 跨模块集成：预检端点绑定防漂移（--allow-endpoint-drift 显式放行）、
            #     单复核员 401 致命熔断首轮即停且坏 Key 只发 1 次请求、main --json 路径防覆盖
            minimax_rv = next(rv for rv in reviewers if rv.startswith("minimax/"))
            with mock.patch.dict(
                os.environ,
                {"ASSERTBOARD_LLM_BASE_URL_MINIMAX": "https://another-gateway.example.com/v1"},
                clear=False,
            ):
                # 默认严格绑定：在案例选择/模型调用之前即因端点漂移拒绝（用不存在案例名区分先后）
                with self.assertRaisesRegex(ValueError, "端点与当前环境不一致"):
                    batch_runner.run_batches(
                        mpath, t / "r-drift", t / "w-drift", preflight_path=pf_path,
                        repo_root=ROOT, cases=["no-such-case-xyz"], call=forbidden_call,
                    )
                # 显式 allow_endpoint_drift=True：越过预检门禁，走到后面的未知案例名检查
                with self.assertRaisesRegex(ValueError, "不在 manifest"):
                    batch_runner.run_batches(
                        mpath, t / "r-drift2", t / "w-drift2", preflight_path=pf_path,
                        repo_root=ROOT, cases=["no-such-case-xyz"], call=forbidden_call,
                        allow_endpoint_drift=True,
                    )
                # CLI 层 --allow-endpoint-drift 透传验证（返回 2 但 stderr 为未知案例而非端点漂移）
                import contextlib
                import io
                err_buf = io.StringIO()
                with contextlib.redirect_stderr(err_buf):
                    rc_cli = batch_runner.main([
                        "--manifest", str(mpath), "--preflight", str(pf_path),
                        "--records-dir", str(t / "r-dcli"), "--work-dir", str(t / "w-dcli"),
                        "--root", str(ROOT), "--case", "no-such-case-xyz",
                        "--allow-endpoint-drift",
                    ])
                self.assertEqual(rc_cli, 2)
                self.assertIn("不在 manifest", err_buf.getvalue())
            with self.assertRaisesRegex(ValueError, "allow_endpoint_drift"):
                batch_runner.run_batches(
                    mpath, t / "r-nb", t / "w-nb", preflight_path=pf_path,
                    repo_root=ROOT, cases=subset, call=forbidden_call, allow_endpoint_drift="yes",
                )
            # 旧版无 base_url 字段的预检归档默认拒绝在批次执行器中使用
            pf_legacy = t / "pf-legacy.json"
            pf_leg_data = json.loads(json.dumps(pf_real))
            for it_l in pf_leg_data["results"]:
                it_l.pop("base_url", None)
            pf_legacy.write_text(json.dumps(pf_leg_data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "缺少 base_url"):
                batch_runner.run_batches(
                    mpath, t / "r-leg", t / "w-leg", preflight_path=pf_legacy,
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )
            # --preflight 指向执行器将覆写的案例记录路径：启动前拒绝
            with self.assertRaisesRegex(ValueError, "覆写"):
                batch_runner.run_batches(
                    mpath, t / "r-self", t / "w-self",
                    preflight_path=(t / "r-self" / "i2c-pullup-min.record.json"),
                    repo_root=ROOT, cases=subset, call=forbidden_call,
                )

            # 单复核员 401 致命熔断：其余 4 家正常 PASS，坏 Key 只发 1 次真实请求即首轮暂停
            bad_rv_name = minimax_rv
            bad_prov, bad_mod = bad_rv_name.split("/", 1)
            fatal_calls = {"bad": 0, "good": 0}

            def one_bad_key_call(messages, **kw):
                if kw.get("provider") == bad_prov and kw.get("model") == bad_mod:
                    fatal_calls["bad"] += 1
                    raise LLMError("HTTP 401 unauthorized: invalid_api_key")
                fatal_calls["good"] += 1
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "证据充分数值正常", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw.get("model", "m"), provider=kw.get("provider", "p"), elapsed_ms=1,
                )

            bf = batch_runner.run_batches(
                mpath, t / "rec-fatal", t / "work-fatal", preflight_path=pf_path,
                repo_root=ROOT, max_rounds=20, workers=1, verify_digest=True,
                cases=["i2c-pullup-min"], call=one_bad_key_call, rate_limit_sleep_s=0,
            )
            self.assertFalse(bf["ok"])
            bf_case = bf["cases"][0]
            self.assertEqual(bf_case["status"], "request_error_paused")
            self.assertEqual(bf_case["rounds_this_run"], 1)
            self.assertEqual(fatal_calls["bad"], 1)
            self.assertIn("永久性请求错误熔断", bf["global_paused_reason"])
            self.assertIn(bad_rv_name, bf["global_paused_reason"])
            self.assertGreater(fatal_calls["good"], 0)
            rec_f = json.loads(
                (t / "rec-fatal" / "i2c-pullup-min.record.json").read_text(encoding="utf-8")
            )
            self.assertTrue(rec_f["request_circuit_breaker"]["triggered"])

            # main --json 防覆盖：指向 manifest / preflight / records_dir / cases/ / 目录均返回 2 且不改原文件
            m_b_raw = mpath.read_bytes()
            pf_b_raw = pf_path.read_bytes()
            rec_b_raw = (t / "rec-fatal" / "i2c-pullup-min.record.json").read_bytes()
            bad_batch_jsons = [
                str(mpath),
                str(pf_path),
                str(t / "work-x" / "batch-summary.json"),
                str(t / "rec-fatal" / "batch-summary-extra.json"),
                str(ROOT / "cases" / "batch-report.json"),
                str(t),  # 目录
                str(t / "work-x" / "i2c-pullup-min.state.json"),
            ]
            for bjp in bad_batch_jsons:
                with self.subTest(batch_json_guard=bjp):
                    rc_bj = batch_runner.main([
                        "--manifest", str(mpath), "--preflight", str(pf_path),
                        "--records-dir", str(t / "rec-fatal"),
                        "--work-dir", str(t / "work-x"),
                        "--root", str(ROOT), "--json", bjp,
                    ])
                    self.assertEqual(rc_bj, 2)
            self.assertEqual(mpath.read_bytes(), m_b_raw)
            self.assertEqual(pf_path.read_bytes(), pf_b_raw)
            self.assertEqual(
                (t / "rec-fatal" / "i2c-pullup-min.record.json").read_bytes(), rec_b_raw
            )
            # 合法 --json 路径可穿过预检路径守卫进入 run_batches（此处因 records_dir 已有失败记录而跑完或暂停，均生成 JSON 汇总）
            ok_batch_json = t / "batch-out-ok.json"
            rc_ok_bj = batch_runner.main([
                "--manifest", str(mpath), "--preflight", str(pf_path),
                "--records-dir", str(t / "rec-bj-empty"), "--work-dir", str(t / "work-bj-ok"),
                "--root", str(ROOT), "--case", "no-such-case-xyz", "--json", str(ok_batch_json),
            ])
            self.assertEqual(rc_ok_bj, 2)
            self.assertFalse(ok_batch_json.exists())

            # 10b) 批次 V：timeout/verify_digest/cases 严格防呆（空列表绝不静默放大为全量，NaN 拒绝）
            for bad_to_v in (float("nan"), float("inf"), float("-inf"), 0, -3, True, "60"):
                with self.subTest(bad_timeout_v=bad_to_v):
                    with self.assertRaisesRegex(ValueError, "timeout"):
                        batch_runner.run_batches(
                            mpath, t / "rec-v-to", t / "work-v-to", preflight_path=pf_path,
                            repo_root=ROOT, call=forbidden_call, timeout=bad_to_v,
                        )
            with self.assertRaisesRegex(ValueError, "verify_digest"):
                batch_runner.run_batches(
                    mpath, t / "rec-v-vd", t / "work-v-vd", preflight_path=pf_path,
                    repo_root=ROOT, call=forbidden_call, verify_digest="false",
                )
            for bad_cases_v in ([], "", "i2c-pullup-min", ["  "], [123], ("",)):
                with self.subTest(bad_cases_v=bad_cases_v):
                    with self.assertRaisesRegex(ValueError, "cases"):
                        batch_runner.run_batches(
                            mpath, t / "rec-v-c", t / "work-v-c", preflight_path=pf_path,
                            repo_root=ROOT, call=forbidden_call, cases=bad_cases_v,
                        )
            # CLI --timeout nan 被 argparse 解析为 float('nan')，也必须在进入模型调用前拒绝并返回 2
            import contextlib as _ctx_v
            import io as _io_v
            err_nan_v = _io_v.StringIO()
            with _ctx_v.redirect_stderr(err_nan_v):
                rc_nan_v = batch_runner.main([
                    "--manifest", str(mpath), "--preflight", str(pf_path),
                    "--records-dir", str(t / "rec-v-nan"), "--work-dir", str(t / "work-v-nan"),
                    "--root", str(ROOT), "--timeout", "nan",
                ])
            self.assertEqual(rc_nan_v, 2)
            self.assertIn("timeout", err_nan_v.getvalue())
            self.assertFalse((t / "work-v-nan").exists())

            # 预检 max_tokens 小于批量 max_tokens 时给出非阻断预警；一致时零预警
            pf_mt_v = t / "pf-mt-128.json"
            pf_mt_doc_v = json.loads(pf_path.read_text(encoding="utf-8-sig"))
            pf_mt_doc_v["max_tokens"] = 128
            pf_mt_v.write_text(json.dumps(pf_mt_doc_v, ensure_ascii=False), encoding="utf-8")

            def fake_ok_v(messages, **kw):
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足全部检查项"}, ensure_ascii=False),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=1,
                )

            w_high_v = batch_runner.run_batches(
                mpath, t / "rec-v-mth", t / "work-v-mth", preflight_path=pf_mt_v,
                repo_root=ROOT, cases=[subset[0]], batch_max_calls=1, max_rounds=1,
                workers=1, verify_digest=False, call=fake_ok_v, max_tokens=8192,
            )
            self.assertTrue(any("max_tokens=128" in w and "max_tokens=8192" in w for w in w_high_v["warnings"]))
            self.assertIsInstance(w_high_v["warnings"], list)
            # CLI 预警打印到 stderr 且不落错误码：通过 mock run_batches 返回带 warnings 的 summary 离线验证
            fake_summary_v = dict(w_high_v, warnings=["预检测试预警ABC"])
            err_w_v = _io_v.StringIO()
            with mock.patch.object(batch_runner, "run_batches", return_value=fake_summary_v), \
                    _ctx_v.redirect_stderr(err_w_v), \
                    _ctx_v.redirect_stdout(_io_v.StringIO()):
                rc_w_v = batch_runner.main([
                    "--manifest", str(mpath), "--preflight", str(pf_mt_v),
                    "--records-dir", str(t / "rec-v-mtw"), "--work-dir", str(t / "work-v-mtw"),
                    "--root", str(ROOT),
                ])
            self.assertIn("[WARN]", err_w_v.getvalue())
            self.assertIn("预检测试预警ABC", err_w_v.getvalue())
            self.assertIn(rc_w_v, (0, 1))

            w_same_v = batch_runner.run_batches(
                mpath, t / "rec-v-mts", t / "work-v-mts", preflight_path=pf_mt_v,
                repo_root=ROOT, cases=[subset[0]], batch_max_calls=1, max_rounds=1,
                workers=1, verify_digest=False, call=fake_ok_v, max_tokens=128,
            )
            self.assertEqual(w_same_v["warnings"], [])

            # 限流冷却 sleep 与致命熔断同轮出现时：不白睡冷却直接按 request_error_paused 收尾
            def mixed_401_429_v(messages, **kw):
                prov = kw.get("provider")
                if prov == "deepseek":
                    raise LLMError("HTTP 401 invalid_api_key 鉴权失败")
                if prov == "gemini":
                    raise LLMError(
                        '模型调用失败 HTTP 429 响应: {"error":{"message":"Quota exceeded for generate_content_requests_per_minute"}}'
                    )
                return ChatResult(
                    content=json.dumps({"verdict": "PASS", "reason": "满足全部要求"}, ensure_ascii=False),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=2,
                )

            with mock.patch.object(batch_runner.time, "sleep") as mock_sleep_v:
                w_mix_v = batch_runner.run_batches(
                    mpath, t / "rec-v-mix", t / "work-v-mix", preflight_path=pf_path,
                    repo_root=ROOT, cases=[subset[0]], max_rounds=5,
                    workers=1, verify_digest=False, call=mixed_401_429_v,
                    rate_limit_sleep_s=45, max_rate_limit_sleep_s=100, max_rate_limit_stalls=5,
                )
            self.assertEqual(mock_sleep_v.call_count, 0)
            self.assertEqual(w_mix_v["cases"][0]["status"], "request_error_paused")

            # 9) 批次 P：state 损坏/落后 + 磁盘坏轮文件干扰下的最佳轮次自恢复（离线预筛，零异常跳过）
            from assertboard.crosscheck import (  # noqa: F811
                CrosscheckError as _CCErrorP,
                evaluate_resume_candidate as _eval_cand_p,
                run_crosscheck as _run_cc_p,
            )

            case_p = "i2c-pullup-min"
            m_doc_p = json.loads(mpath.read_text(encoding="utf-8"))
            tgt_p = next(x for x in m_doc_p["targets"] if x["case"] == case_p)
            cand_ids_p = [str(x) for x in tgt_p["candidate_ids"]]
            rev_names_p = [str(x) for x in m_doc_p["reviewers"]]
            afile_p = mpath.parent / str(tgt_p["assertions_file"])
            spec_hashes_p = {a.id: assertion_spec_sha256(a) for a in load_assertions(str(afile_p))[1]}
            total_slots_p = len(cand_ids_p) * len(rev_names_p)
            self.assertGreater(total_slots_p, 12)
            good_payload_p = json.dumps(
                {"verdict": "PASS", "reason": "参数核对一致结论成立", "confidence": "high"},
                ensure_ascii=False,
            )

            def make_pass_call_p(sent_log):
                def _call(messages, **kw):
                    sent_log.append(str(kw.get("model", "")))
                    return ChatResult(
                        content=good_payload_p,
                        model=kw["model"], provider=kw["provider"], elapsed_ms=2,
                    )
                return _call

            # P1: 先以 batch_max_calls=6 跑 2 轮，得到 round-0001（6 槽健康）与 round-0002（12 槽健康）
            sent_p1 = []
            w_p = t / "w-resume-p"
            r_p = t / "r-resume-p"
            bp_p1 = batch_runner.run_batches(
                mpath, r_p, w_p, preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=6, max_rounds=2,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_p1),
                rate_limit_sleep_s=0,
            )
            self.assertFalse(bp_p1["ok"])
            self.assertEqual(len(sent_p1), 12)
            r1p_path = w_p / f"{case_p}.round-0001.json"
            r2p_path = w_p / f"{case_p}.round-0002.json"
            self.assertTrue(r1p_path.is_file() and r2p_path.is_file())
            r1p_bytes = r1p_path.read_bytes()
            r2p_bytes = r2p_path.read_bytes()
            r2p_doc = json.loads(r2p_bytes.decode("utf-8"))
            n_ok_r2 = sum(
                1 for it in r2p_doc["items"] for rv in it["reviews"]
                if rv.get("ok") is True and not rv.get("skipped_reason")
            )
            self.assertEqual(n_ok_r2, 12)
            rem_expected_p = total_slots_p - n_ok_r2
            self.assertGreater(rem_expected_p, 0)

            # P2: state.json 损坏为非法 JSON → 自动从磁盘 round-0002 恢复 12 个健康槽位，只补剩余
            (w_p / f"{case_p}.state.json").write_text("{broken json", encoding="utf-8")
            sent_pa = []
            bpa = batch_runner.run_batches(
                mpath, r_p, w_p, preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=200, max_rounds=10,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_pa),
                rate_limit_sleep_s=0,
            )
            self.assertTrue(bpa["ok"], json.dumps(bpa, ensure_ascii=False)[:1200])
            self.assertEqual(len(sent_pa), rem_expected_p)
            self.assertEqual(bpa["session_new_model_calls"], rem_expected_p)
            ca_p = next(c for c in bpa["cases"] if c["case"] == case_p)
            self.assertEqual(ca_p["status"], "complete")
            self.assertEqual(ca_p["resume_recovered"]["source_round"], f"{case_p}.round-0002.json")
            self.assertEqual(ca_p["resume_recovered"]["state_last_round"], "")
            self.assertEqual(ca_p["resume_recovered"]["reusable_slots"], n_ok_r2)
            self.assertGreaterEqual(ca_p["rounds_total"], 3)
            self.assertTrue((w_p / f"{case_p}.round-0003.json").is_file())
            self.assertEqual(r1p_path.read_bytes(), r1p_bytes)
            self.assertEqual(r2p_path.read_bytes(), r2p_bytes)

            # P3: 与 run_crosscheck 真实装载对照：预筛判可用的候选必能装载，判 None 的必抛 CrosscheckError
            info_r2 = _eval_cand_p(
                str(r2p_path), case_name=case_p, spec_hashes=spec_hashes_p,
                blind=True, digest_sha256=str(r2p_doc["digest_sha256"]),
                candidate_ids=cand_ids_p, reviewer_names=rev_names_p,
            )
            self.assertIsNotNone(info_r2)
            self.assertEqual(info_r2["score"], n_ok_r2)

            sup_items = []
            first_aid_used = None
            for it in r2p_doc["items"]:
                ok_rv0 = next((rv for rv in it["reviews"] if rv.get("ok") is True), None)
                if ok_rv0 is not None:
                    it_one = dict(it)
                    it_one["reviews"] = [dict(ok_rv0)]
                    sup_items.append(it_one)
                    first_aid_used = str(it.get("id"))
                    break
            sup_items.append({
                "id": f"{case_p}-stale-skip",
                "spec_sha256": "0" * 64,
                "messages_sha256": "stale-msg",
                "reviews": [
                    {"ok": True, "reviewer": "ghost-dup", "verdict": "GARBAGE_VERDICT"},
                    {"ok": True, "reviewer": "ghost-dup", "verdict": "GARBAGE_VERDICT"},
                ],
            })
            sup_doc = {k: v for k, v in r2p_doc.items() if k != "items"}
            sup_doc["items"] = sup_items
            sup_path = t / "superset-cand.json"
            sup_path.write_text(json.dumps(sup_doc, ensure_ascii=False), encoding="utf-8")
            sup_info = _eval_cand_p(
                str(sup_path), case_name=case_p, spec_hashes=spec_hashes_p,
                blind=True, digest_sha256=str(sup_doc["digest_sha256"]),
            )
            # stale-spec 条目里的非法 verdict/重复键在 run_crosscheck 短路顺序下根本不会执行 → 可用
            self.assertEqual(sup_info, {"score": 1, "reusable_slots": 1, "recheck_only_slots": 0})
            single_rev_name = str(sup_items[0]["reviews"][0]["reviewer"])
            self.assertTrue(any(r.name == single_rev_name for r in rv_objs))
            sup_calls: list = []

            def counting_cc_sup(messages, **kw):
                sup_calls.append(1)
                return ChatResult(
                    content=good_payload_p,
                    model=kw["model"], provider=kw["provider"], elapsed_ms=2,
                )

            n_other_rvs = sum(1 for r in rv_objs if r.name != single_rev_name)
            cc_sup = _run_cc_p(
                str(ROOT / "cases" / case_p), assertion_file=str(afile_p),
                reviewers=rv_objs, ids=[first_aid_used], blind=True,
                max_calls=0, workers=1, call=counting_cc_sup, resume_from=str(sup_path),
            )
            self.assertEqual(cc_sup["resume"]["reused"], 1)
            self.assertEqual(cc_sup["resume"]["stale_spec_skipped"], 2)
            self.assertEqual(cc_sup["real_model_calls"], n_other_rvs)
            self.assertEqual(len(sup_calls), n_other_rvs)

            # P4: 非法文件（截断 JSON / prompt 漂移 / 重复槽位）预筛返回 None 且 run_crosscheck 抛 CrosscheckError
            w_pb = t / "w-resume-pb"
            r_pb = t / "r-resume-pb"
            sent_pb1 = []
            batch_runner.run_batches(
                mpath, r_pb, w_pb, preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=6, max_rounds=2,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_pb1),
                rate_limit_sleep_s=0,
            )
            rb1_path = w_pb / f"{case_p}.round-0001.json"
            rb2_path = w_pb / f"{case_p}.round-0002.json"
            rb1_bytes_before = rb1_path.read_bytes()
            rb2_bytes_before = rb2_path.read_bytes()

            bad_trunc_p = w_pb / f"{case_p}.round-9001.json"
            bad_trunc_p.write_bytes(b'{"mode": "live", "case": "i2c-pullup-min", "items": [')
            stale_prompt_doc = json.loads(rb2_bytes_before.decode("utf-8"))
            stale_prompt_doc["prompt_sha256"] = "0" * 64
            bad_prompt_p = w_pb / f"{case_p}.round-9002.json"
            bad_prompt_p.write_text(json.dumps(stale_prompt_doc, ensure_ascii=False), encoding="utf-8")
            dup_doc = json.loads(rb2_bytes_before.decode("utf-8"))
            for it in dup_doc["items"]:
                ok_rvs_d = [rv for rv in it["reviews"] if rv.get("ok") is True]
                if ok_rvs_d:
                    it["reviews"].append(dict(ok_rvs_d[0]))
                    break
            bad_dup_p = w_pb / f"{case_p}.round-9003.json"
            bad_dup_p.write_text(json.dumps(dup_doc, ensure_ascii=False), encoding="utf-8")
            decoys_bytes_p = {p: p.read_bytes() for p in (bad_trunc_p, bad_prompt_p, bad_dup_p)}
            dig_sha_p = str(dup_doc["digest_sha256"])

            for bad_p in (bad_trunc_p, bad_prompt_p, bad_dup_p):
                self.assertIsNone(
                    _eval_cand_p(
                        str(bad_p), case_name=case_p, spec_hashes=spec_hashes_p,
                        blind=True, digest_sha256=dig_sha_p,
                    )
                )
            with self.assertRaises(_CCErrorP):
                _run_cc_p(
                    str(ROOT / "cases" / case_p), assertion_file=str(afile_p),
                    reviewers=rv_objs, ids=cand_ids_p, blind=True,
                    call=forbidden_call, resume_from=str(bad_dup_p),
                )
            with self.assertRaises(_CCErrorP):
                _run_cc_p(
                    str(ROOT / "cases" / case_p), assertion_file=str(afile_p),
                    reviewers=rv_objs, ids=cand_ids_p, blind=True,
                    call=forbidden_call, resume_from=str(bad_prompt_p),
                )

            # state 落后指向 round-0001，且目录里混着 9001~9003 坏文件 → 跳过坏文件、恢复更优的 round-0002
            st_pb_path = w_pb / f"{case_p}.state.json"
            st_pb = json.loads(st_pb_path.read_text(encoding="utf-8"))
            self.assertEqual(st_pb["last_round_file"], f"{case_p}.round-0002.json")
            st_pb["last_round_file"] = f"{case_p}.round-0001.json"
            st_pb_path.write_text(json.dumps(st_pb, ensure_ascii=False), encoding="utf-8")

            sent_pb2 = []
            bpb2 = batch_runner.run_batches(
                mpath, r_pb, w_pb, preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=200, max_rounds=10,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_pb2),
                rate_limit_sleep_s=0,
            )
            self.assertTrue(bpb2["ok"], json.dumps(bpb2, ensure_ascii=False)[:1200])
            self.assertEqual(len(sent_pb2), rem_expected_p)
            cb_p = next(c for c in bpb2["cases"] if c["case"] == case_p)
            self.assertEqual(cb_p["status"], "complete")
            self.assertEqual(cb_p["resume_recovered"]["source_round"], f"{case_p}.round-0002.json")
            self.assertEqual(cb_p["resume_recovered"]["state_last_round"], f"{case_p}.round-0001.json")
            self.assertGreaterEqual(cb_p["rounds_total"], 9004)
            self.assertTrue((w_pb / f"{case_p}.round-9004.json").is_file())
            self.assertFalse((w_pb / f"{case_p}.round-0003.json").exists())
            for dp, db in decoys_bytes_p.items():
                self.assertEqual(dp.read_bytes(), db)
            self.assertEqual(rb1_path.read_bytes(), rb1_bytes_before)
            self.assertEqual(rb2_path.read_bytes(), rb2_bytes_before)


            # 10) 批次 Q：UTF-8 BOM 文件在续跑/预检中正常兼容，UTF-16 BOM 明确拒绝且不抛裸异常
            w_bom = t / "w-resume-bom"
            r_bom = t / "r-resume-bom"
            sent_bom1 = []
            bb1 = batch_runner.run_batches(
                mpath, r_bom, w_bom, preflight_path=pf_path,
                repo_root=ROOT, batch_max_calls=6, max_rounds=1,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_bom1),
                rate_limit_sleep_s=0,
            )
            self.assertFalse(bb1["ok"])
            self.assertEqual(len(sent_bom1), 6)
            rbom_r1 = w_bom / f"{case_p}.round-0001.json"
            rbom_st = w_bom / f"{case_p}.state.json"
            rbom_r1.write_bytes(b"\xef\xbb\xbf" + rbom_r1.read_bytes())
            rbom_st.write_bytes(b"\xef\xbb\xbf" + rbom_st.read_bytes())

            pf_bom_path = t / "preflight-bom.json"
            pf_bom_path.write_bytes(b"\xef\xbb\xbf" + pf_path.read_bytes())
            self.assertEqual(
                batch_runner.records_guard.verify_preflight(pf_bom_path, reviewers), []
            )
            pf_u16_path = t / "preflight-utf16.json"
            pf_u16_path.write_bytes(
                b"\xff\xfe" + pf_path.read_text(encoding="utf-8").encode("utf-16-le")
            )
            errs_u16 = batch_runner.records_guard.verify_preflight(pf_u16_path, reviewers)
            self.assertTrue(errs_u16)
            self.assertTrue(any("预检文件不可读" in e for e in errs_u16))

            sent_bom2 = []
            bb2 = batch_runner.run_batches(
                mpath, r_bom, w_bom, preflight_path=pf_bom_path,
                repo_root=ROOT, batch_max_calls=200, max_rounds=10,
                cases=[case_p], workers=1, verify_digest=True, call=make_pass_call_p(sent_bom2),
                rate_limit_sleep_s=0,
            )
            self.assertTrue(bb2["ok"], json.dumps(bb2, ensure_ascii=False)[:1200])
            self.assertEqual(len(sent_bom2), total_slots_p - 6)
            cb_bom = next(c for c in bb2["cases"] if c["case"] == case_p)
            self.assertEqual(cb_bom["status"], "complete")
            self.assertNotIn("resume_recovered", cb_bom)
            self.assertTrue(rbom_r1.read_bytes().startswith(b"\xef\xbb\xbf"))

            # 夹具 --responses 带 UTF-8 BOM 时 CLI crosscheck 正常加载（0 模型调用、fixture 模式）
            from assertboard.cli import main as _cli_main_bom

            fx_bom_path = t / "fixture-bom.json"
            fx_bom_path.write_bytes(
                b"\xef\xbb\xbf" + json.dumps({
                    cand_ids_p[0]: {
                        rev_names_p[0]: good_payload_p,
                        rev_names_p[1]: good_payload_p,
                    }
                }, ensure_ascii=False).encode("utf-8")
            )
            fx_out_p = t / "fixture-bom-study.json"
            with _ctx.redirect_stderr(_io.StringIO()):
                rc_fxbom = _cli_main_bom([
                    "crosscheck", str(ROOT / "cases" / case_p),
                    "--assertions", str(afile_p),
                    "--ids", cand_ids_p[0],
                    "--reviewer", rev_names_p[0],
                    "--reviewer", rev_names_p[1],
                    "--responses", str(fx_bom_path),
                    "--blind", "--json", str(fx_out_p), "--quiet",
                ])
            self.assertEqual(rc_fxbom, 0)
            fx_doc_p = json.loads(fx_out_p.read_text(encoding="utf-8"))
            self.assertEqual(fx_doc_p["mode"], "fixture")
            self.assertEqual(fx_doc_p["summary"]["consensus"], 1)

            # 批次 AM：run_batches 超大 int 参数在预检/目录创建/模型调用前统一抛 ValueError
            from unittest import mock as _mock_am

            def _ok_am(messages, **kw):
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "证据充分正常", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw.get("model", "m"), provider=kw.get("provider", "p"), elapsed_ms=1,
                )

            for _kw_am, _needle_am in [
                ({"timeout": 10**5000}, "timeout"),
                ({"rate_limit_sleep_s": 10**5000}, "rate_limit_sleep_s"),
                ({"max_rate_limit_sleep_s": 10**5000}, "max_rate_limit_sleep_s"),
                ({"max_tokens": 10**5000}, "max_tokens"),
                ({"batch_max_calls": 10**100}, "batch_max_calls"),
                ({"workers": 10**100}, "workers"),
                ({"global_max_calls": 10**100}, "global_max_calls"),
            ]:
                with self.assertRaises(ValueError) as _ctx_am:
                    batch_runner.run_batches(
                        mpath, t / "rec_am_cfg", t / "work_am_cfg",
                        preflight_path=pf_path, repo_root=ROOT, call=_ok_am, **_kw_am,
                    )
                _msg_am = str(_ctx_am.exception)
                self.assertIn(_needle_am, _msg_am)
                self.assertNotIn("Exceeds the limit", _msg_am)
            self.assertFalse((t / "work_am_cfg").exists())
            self.assertEqual(batch_runner._rate_limit_sleep_seconds({"items": []}, 10**5000, 10**5000), 0.0)

            # 批次 AM：归档 record 转换抛 ValueError 不再外泄中断全批，标 error 并正常写 batch-summary.json
            with _mock_am.patch.object(
                batch_runner, "study_to_record", side_effect=ValueError("模拟归档转换 ValueError")
            ):
                _s_arc_am = batch_runner.run_batches(
                    mpath, t / "rec_am_arc", t / "work_am_arc",
                    preflight_path=pf_path, repo_root=ROOT, cases=["i2c-pullup-min"],
                    call=_ok_am, workers=1, max_rounds=1, verify_digest=False, rate_limit_sleep_s=0,
                )
            self.assertEqual(_s_arc_am["cases"][0]["status"], "error")
            self.assertIn("ValueError", _s_arc_am["cases"][0].get("error", ""))
            self.assertTrue((t / "work_am_arc" / "batch-summary.json").is_file())

            # 批次 AM：run_crosscheck 抛损坏 __str__ 或含孤立代理的异常对象时单案例隔离且汇总可编码
            class _BadStrExcAm(Exception):
                def __str__(self) -> str:
                    raise RuntimeError("__str__ broken")

            with _mock_am.patch.object(
                batch_runner, "run_crosscheck", side_effect=_BadStrExcAm("x")
            ):
                _s_bstr_am = batch_runner.run_batches(
                    mpath, t / "rec_am_bstr", t / "work_am_bstr",
                    preflight_path=pf_path, repo_root=ROOT, cases=["i2c-pullup-min"],
                    call=_ok_am, workers=1, max_rounds=1, verify_digest=False,
                )
            self.assertEqual(_s_bstr_am["cases"][0]["status"], "error")
            _bstr_txt = (t / "work_am_bstr" / "batch-summary.json").read_text(encoding="utf-8")
            self.assertIn("error", json.loads(_bstr_txt)["cases"][0])

            # 批次 AN：_round_attempt_breakdown 遇超大整数 error 不抛 ValueError
            _bd_an = batch_runner._round_attempt_breakdown(
                {
                    "items": [
                        {
                            "reviews": [
                                {"ok": False, "error": 10**5000, "attempts": 2},
                                {"ok": False, "error": "401 Unauthorized", "attempts": 1},
                                {"ok": False, "error": 123, "previous_errors": [10**5000], "attempts": 1},
                            ]
                        }
                    ]
                }
            )
            self.assertEqual(_bd_an["called"], 4)
            self.assertGreaterEqual(_bd_an["non_retryable"], 0)

            # 批次 AN：merge_candidates 独立防护重复 candidate_ids 与含孤立代理候选的 UTF-8 序列化
            import copy as _copy_an
            from unittest import mock as _mock_an

            _mroot_an = t / "m_an"
            _repo_an = _mroot_an / "repo"
            _stage_an = _mroot_an / "stage"
            _rec_an = _mroot_an / "rec"
            for _d_an in (_stage_an, _rec_an):
                _d_an.mkdir(parents=True, exist_ok=True)
            _src_doc_an = json.loads(
                (ROOT / "cases" / "i2c-pullup-min" / "assertions.json").read_text(encoding="utf-8")
            )
            _real_an = list(_src_doc_an["assertions"])
            _m_an = _stage_an / "manifest.json"
            _out_a_an = _repo_an / "cases" / "case-an" / "assertions.json"

            def _write_m_an() -> bytes:
                _bd0 = dict(_src_doc_an)
                _b_an = _copy_an.deepcopy(_real_an[0])
                _b_an["id"] = "AN-BASE-1"
                _c_an = _copy_an.deepcopy(_real_an[1 % len(_real_an)])
                _c_an["id"] = "AN-CAND-1"
                _bd0["assertions"] = [_b_an]
                _out_a_an.parent.mkdir(parents=True, exist_ok=True)
                _out_a_an.write_text(
                    json.dumps(_bd0, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
                )
                _sd0 = dict(_bd0)
                _sd0["assertions"] = [_b_an, _c_an]
                (_stage_an / "case-an.json").write_text(
                    json.dumps(_sd0, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
                )
                _m_an.write_text(
                    json.dumps(
                        {
                            "reviewers": ["r1/m1", "r2/m2"],
                            "targets": [
                                {
                                    "case": "case-an",
                                    "candidate_ids": ["AN-CAND-1"],
                                    "assertions_file": "case-an.json",
                                }
                            ],
                        },
                        ensure_ascii=True,
                    ),
                    encoding="utf-8",
                )
                return _out_a_an.read_bytes()

            with _mock_an.patch.object(
                merger.records_guard, "verify_records", return_value=({"ok": True}, [])
            ):
                # 重复 candidate_ids：dry_run 与正式合并均在写盘前抛 ValueError，零部分写入
                _before_an = _write_m_an()
                _mdata_an = json.loads(_m_an.read_text(encoding="utf-8"))
                _mdata_an["targets"][0]["candidate_ids"] = ["AN-CAND-1", "AN-CAND-1"]
                _m_an.write_text(json.dumps(_mdata_an, ensure_ascii=True), encoding="utf-8")
                for _dry_an in (True, False):
                    with self.assertRaisesRegex(ValueError, "candidate_ids 存在重复"):
                        merger.merge_candidates(
                            _m_an, _rec_an, root=_repo_an, dry_run=_dry_an
                        )
                self.assertEqual(_out_a_an.read_bytes(), _before_an)

                # 候选含 JSON \ud800 转义（文件本身纯 ASCII）→ 合并结果 UTF-8 编码失败被包装为契约 ValueError
                _before_an = _write_m_an()
                _sp_an = _stage_an / "case-an.json"
                _sdata_an = json.loads(_sp_an.read_text(encoding="utf-8"))
                _sdata_an["assertions"][1]["description"] = "候选理由含孤立代理" + chr(0xD800)
                _sp_an.write_text(
                    json.dumps(_sdata_an, ensure_ascii=True, indent=2) + "\n",
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ValueError, "无法序列化为严格 JSON") as _cm_mg_an:
                    merger.merge_candidates(_m_an, _rec_an, root=_repo_an)
                _ = str(_cm_mg_an.exception).encode("utf-8")
                self.assertEqual(_out_a_an.read_bytes(), _before_an)

        # ── 批次 AY：分批执行器轮号/状态恢复、证据覆盖守卫、按案例预算字段防呆与非 dict 容错 ──
        import run_stage4_batches as _rb_ay

        # AY-1：非 dict study / 非法 max_candidates / 超长数字轮号后缀容错
        self.assertEqual(_rb_ay._slot_counts(None, ["A1"], ["p/m1"])["missing"], 1)
        self.assertEqual(_rb_ay._slot_counts("bad-study", ["A1"], ["p/m1"])["ok"], 0)
        self.assertEqual(_rb_ay._slot_counts({}, None, None)["expected"], 0)
        self.assertEqual(_rb_ay._rate_limit_sleep_seconds(None, 2.5), 2.5)
        self.assertEqual(_rb_ay._rate_limit_sleep_seconds("bad", 1.0, 10.0), 1.0)
        self.assertEqual(_rb_ay._round_attempt_breakdown(None), {"called": 0, "non_retryable": 0})
        self.assertEqual(_rb_ay._round_attempt_breakdown("bad"), {"called": 0, "non_retryable": 0})
        with tempfile.TemporaryDirectory() as _td_ay:
            _wd_ay = Path(_td_ay)
            # 30 位数字轮号文件在磁盘上真实存在（47 字符，NTFS 合法），但属于异常轮号，不得污染 rounds_done_total
            (_wd_ay / ("caseAY.round-" + ("9" * 30) + ".json")).write_text("{}", encoding="utf-8")
            _rf_ay, _rdt_ay, _ = _rb_ay._select_case_resume_start(
                _wd_ay, case="caseAY", state={"rounds_total": 10 ** 4000},
                afile=_wd_ay / "a.json", case_dir=_wd_ay, candidate_ids=["A1"], reviewer_names=["p/m1"],
            )
            self.assertIsNone(_rf_ay)
            self.assertEqual(_rdt_ay, 0)
            # 正常 round-0005.json 仍按轮号恢复，且畸形 max_candidates 不抛异常
            (_wd_ay / "caseAY.round-0005.json").write_text("{}", encoding="utf-8")
            _rf2_ay, _rdt2_ay, _ = _rb_ay._select_case_resume_start(
                _wd_ay, case="caseAY", state=None, max_candidates="abc",
                afile=_wd_ay / "a.json", case_dir=_wd_ay, candidate_ids=["A1"], reviewer_names=["p/m1"],
            )
            self.assertEqual(_rdt2_ay, 5)
            self.assertEqual(_rb_ay._select_case_resume_start(
                _wd_ay, case="", state={}, afile=_wd_ay / "a.json", case_dir=_wd_ay,
                candidate_ids=["A1"], reviewer_names=["p/m1"],
            )[0], None)

        # AY-2：构造真实通过 verify_manifest 与 verify_preflight(allow_endpoint_drift=True) 的最小两案例夹具
        with tempfile.TemporaryDirectory() as _td_ay2:
            _rt_ay = Path(_td_ay2)
            _stage_ay = _rt_ay / "stage"
            _stage_ay.mkdir(parents=True)
            _revs_ay = ["deepseek/deepseek-chat", "minimax/MiniMax-M2"]
            _targets_ay = []
            _archive_targets_ay = []
            for _cn_ay, _cid_ay in (("caseAY1", "AY1"), ("caseAY2", "AY2")):
                (_rt_ay / "cases" / _cn_ay).mkdir(parents=True)
                _as_ay = {"id": _cid_ay, "kind": "net_exists", "params": {"net": "GND"}, "description": "t"}
                _af_ay = _stage_ay / f"{_cn_ay}.assertions.json"
                _af_ay.write_text(
                    json.dumps({"project": _cn_ay, "assertions": [_as_ay]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                _archive_targets_ay.append({"case": _cn_ay, "assertions": [_as_ay]})
                _targets_ay.append({
                    "case": _cn_ay,
                    "assertions_file": f"stage/{_cn_ay}.assertions.json",
                    "assertions_sha256": hashlib.sha256(_af_ay.read_bytes()).hexdigest(),
                    "candidate_ids": [_cid_ay],
                    "worst_case_calls_with_conflict_recheck": 4,
                })
            _src_cand_ay = _rt_ay / "candidates-source.json"
            _src_cand_ay.write_text(
                json.dumps({"targets": _archive_targets_ay}, ensure_ascii=False),
                encoding="utf-8",
            )
            _mp_ay = _rt_ay / "manifest.json"
            _mp_ay.write_text(
                json.dumps({
                    "schema": 1, "reviewers": _revs_ay, "targets": _targets_ay,
                    "source_candidates": str(_src_cand_ay),
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            _pf_ay = _rt_ay / "preflight.json"
            _pf_ay.write_text(
                json.dumps({
                    "probe_version": PROBE_PROMPT_VERSION, "ok": True, "failed": 0,
                    "probed": 2, "passed": 2,
                    "results": [{"reviewer": r, "ok": True} for r in _revs_ay],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            _manifest_obj_ay = _rb_ay.records_guard.verify_manifest(_mp_ay)
            self.assertIsNotNone(_manifest_obj_ay[0])
            self.assertEqual(_manifest_obj_ay[1], [])
            self.assertEqual(
                _rb_ay.records_guard.verify_preflight(_pf_ay, _revs_ay, expected_base_urls=None),
                [],
            )

            # staged 断言集与 source_candidates 均不可作为 --json 汇总输出（支持传 str 或 Path）
            for _bad_out_ay in (
                _stage_ay / "caseAY1.assertions.json",
                str(_stage_ay / "caseAY1.assertions.json"),
                _src_cand_ay,
                str(_src_cand_ay),
            ):
                with self.assertRaisesRegex(ValueError, "不得覆盖"):
                    _rb_ay._guard_batch_summary_output(
                        _bad_out_ay, manifest_path=str(_mp_ay), preflight_path=str(_pf_ay),
                        records_dir=str(_rt_ay / "rec"), work_dir=str(_rt_ay / "work"),
                        root_dir=str(_rt_ay),
                    )
            # CLI 端到端：--json 指向 staged 断言文件时在调用模型前返回 2，原文件字节不变
            _af0_ay = _stage_ay / "caseAY1.assertions.json"
            _before_af_ay = _af0_ay.read_bytes()
            _rc_ay = _rb_ay.main([
                "--manifest", str(_mp_ay), "--preflight", str(_pf_ay),
                "--records-dir", str(_rt_ay / "rec"), "--work-dir", str(_rt_ay / "work"),
                "--root", str(_rt_ay), "--allow-endpoint-drift",
                "--json", str(_af0_ay),
            ])
            self.assertEqual(_rc_ay, 2)
            self.assertEqual(_af0_ay.read_bytes(), _before_af_ay)

            # AY-3：按案例 worst_case_calls_with_conflict_recheck 为负数/非 int 时抛 ValueError 且零模型调用、不误停后续案例
            def _forbid_call_ay(*_a, **_k):
                raise AssertionError("预算字段配置错误时不允许发起模型调用")

            for _bad_w_ay in (-5, "abc", {"x": 1}, [3], True, 2.5):
                _m_ay = json.loads(_mp_ay.read_text(encoding="utf-8"))
                _m_ay["targets"][0]["worst_case_calls_with_conflict_recheck"] = _bad_w_ay
                # 同步移除 manifest.summary（本夹具未写 summary，无 summary 一致性误报）
                _mp_ay.write_text(json.dumps(_m_ay, ensure_ascii=False), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "worst_case_calls_with_conflict_recheck"):
                    _rb_ay.run_batches(
                        _mp_ay, _rt_ay / "rec-badw", _rt_ay / "work-badw",
                        preflight_path=_pf_ay, repo_root=_rt_ay, max_rounds=1,
                        allow_endpoint_drift=True, call=_forbid_call_ay,
                    )
                # 确认未产生任何轮次归档或调用记录目录写入
                self.assertFalse((_rt_ay / "work-badw").exists())


        # ── 批次 BF：归档写盘失败时已发生的模型调用必须立即计入会话/案例预算，续跑复用已落盘轮次 ──
        from unittest import mock as _mock_bf

        with tempfile.TemporaryDirectory() as _td_bf:
            _t_bf = Path(_td_bf)
            _stg_bf = _t_bf / "stage"
            _mf_bf = expansion.stage_candidates(_stg_bf)
            _mp_bf = _stg_bf / "manifest.json"
            _rvs_bf = [Reviewer(*rv.split("/", 1)) for rv in _mf_bf["reviewers"]]
            _pf_bf = probe_reviewers(
                _rvs_bf,
                call=lambda m, **kw: ChatResult(
                    content="OK", model=kw.get("model"), provider=kw.get("provider"), elapsed_ms=1,
                ),
            )
            self.assertTrue(_pf_bf["ok"])
            _pf_p_bf = _t_bf / "pf.json"
            _pf_p_bf.write_text(json.dumps(_pf_bf, ensure_ascii=False), encoding="utf-8")

            _c1_bf = "i2c-pullup-min"       # 7 个候选 × 5 家 = 35 槽位
            _c2_bf = "mounting-holes-m3"    # 1 个候选 × 5 家 = 5 槽位（两案例共 40 槽位）
            _cnt1_bf = {"n": 0}

            def _fake_call_bf(messages, **kw):
                _cnt1_bf["n"] += 1
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "FAIL", "reason": "数值不满足要求", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=5,
                )

            _orig_w_bf = batch_runner.records_guard._write_json_atomic
            _fail_once_bf = {"done": False}

            def _flaky_w_bf(path, data, *a, **kw):
                # 案例 1 首轮写完 round-0001.json 后，在写 record.json 时模拟一次文件锁冲突
                if Path(path).name == f"{_c1_bf}.record.json" and not _fail_once_bf["done"]:
                    _fail_once_bf["done"] = True
                    raise PermissionError("simulated transient lock on record.json")
                return _orig_w_bf(path, data, *a, **kw)

            _rec_bf = _t_bf / "records"
            _work_bf = _t_bf / "work"
            with _mock_bf.patch.object(
                batch_runner.records_guard, "_write_json_atomic", side_effect=_flaky_w_bf
            ):
                _s1_bf = batch_runner.run_batches(
                    _mp_bf, _rec_bf, _work_bf,
                    preflight_path=_pf_p_bf, repo_root=ROOT, cases=[_c1_bf, _c2_bf],
                    batch_max_calls=4, global_max_calls=6, max_rounds=5, workers=1,
                    verify_digest=True, call=_fake_call_bf, rate_limit_sleep_s=0,
                )
            # 案例 1 已真实发出 4 次请求：即使 record.json 写失败也必须记账并占用全局额度，
            # 剩余 2 次全局额度留给案例 2，总实际请求次数严格等于 global_max_calls=6（绝不超支到 9）
            self.assertEqual(_cnt1_bf["n"], 6)
            self.assertEqual(_s1_bf["session_new_model_calls"], 6)
            _cs1 = next(c for c in _s1_bf["cases"] if c["case"] == _c1_bf)
            _cs2 = next(c for c in _s1_bf["cases"] if c["case"] == _c2_bf)
            self.assertEqual(_cs1["status"], "error")
            self.assertEqual(_cs1["new_model_calls"], 4)
            self.assertEqual(_cs1["slots"]["ok"], 4)
            self.assertEqual(_cs1["slots"]["expected"], 35)
            self.assertIn("record.json", _cs1.get("error", ""))
            self.assertEqual(_cs2["new_model_calls"], 2)
            self.assertEqual(_cs2["status"], "global_budget_paused")
            # 案例 1 虽然 record.json 没写成，但 round-0001.json 已成功落盘（含已付费的 4 个槽位）
            self.assertTrue((_work_bf / f"{_c1_bf}.round-0001.json").is_file())
            self.assertFalse((_work_bf / f"{_c1_bf}.state.json").exists())

            # 续跑：案例 1 无 state.json 也能从磁盘 round-0001.json 兜底恢复，两案例已落盘的 6 槽位零重跑
            _cnt2_bf = {"n": 0}

            def _fake_call2_bf(messages, **kw):
                _cnt2_bf["n"] += 1
                return _fake_call_bf(messages, **kw)

            _s2_bf = batch_runner.run_batches(
                _mp_bf, _rec_bf, _work_bf,
                preflight_path=_pf_p_bf, repo_root=ROOT, cases=[_c1_bf, _c2_bf],
                batch_max_calls=50, global_max_calls=None, max_rounds=10, workers=1,
                verify_digest=True, call=_fake_call2_bf, rate_limit_sleep_s=0,
            )
            self.assertTrue(_s2_bf["ok"], msg=json.dumps(_s2_bf, ensure_ascii=False)[:800])
            self.assertEqual(_cnt2_bf["n"], 40 - 6)
            self.assertEqual(_s2_bf["session_new_model_calls"], 34)
            _vr_bf, _verrs_bf = batch_runner.records_guard.verify_records(
                _mp_bf, _rec_bf, _pf_p_bf, verify_digest=True, repo_root=ROOT,
            )
            _t2rep = {t["case"]: t for t in _vr_bf.get("targets", []) if t.get("case") in {_c1_bf, _c2_bf}}
            self.assertEqual(len(_t2rep), 2)
            self.assertTrue(all(t.get("ok") is True for t in _t2rep.values()), msg=str(_t2rep)[:500])
            # record.json 保留复核理由与置信度证据链，且 reason/confidence 门禁在归档上真实生效
            from assertboard.crosscheck import CONFIDENCES as _CONF_BF
            _c2_rec_path_bf = _rec_bf / f"{_c2_bf}.record.json"
            _c2_rec_bytes_bf = _c2_rec_path_bf.read_bytes()
            _c2_rec_obj_bf = json.loads(_c2_rec_bytes_bf.decode("utf-8"))
            for _call_bf in _c2_rec_obj_bf["calls"]:
                if _call_bf.get("ok") is True:
                    self.assertIsInstance(_call_bf.get("reason"), str)
                    self.assertTrue(_call_bf["reason"].strip())
                    self.assertIn(_call_bf.get("confidence"), _CONF_BF)
            _tampered_bf = json.loads(_c2_rec_bytes_bf.decode("utf-8"))
            _tampered_bf["calls"][0]["confidence"] = "bogus"
            try:
                _c2_rec_path_bf.write_text(json.dumps(_tampered_bf, ensure_ascii=False), encoding="utf-8")
                _vr_tam_bf, _ = batch_runner.records_guard.verify_records(
                    _mp_bf, _rec_bf, _pf_p_bf, verify_digest=False, repo_root=ROOT,
                )
                _t2tam_bf = next(t for t in _vr_tam_bf.get("targets", []) if t.get("case") == _c2_bf)
                self.assertFalse(_t2tam_bf["ok"])
                self.assertTrue(any("confidence" in e for e in _t2tam_bf.get("errors", [])), msg=str(_t2tam_bf)[:400])
            finally:
                _c2_rec_path_bf.write_bytes(_c2_rec_bytes_bf)

        # ── 批次 BF-2：欠矛盾复核轮次 state.json 落后于最新轮文件时，续跑必须选已解除矛盾最多的新轮 ──
        with tempfile.TemporaryDirectory() as _td_bf2:
            _t_bf2 = Path(_td_bf2)
            _stg_bf2 = _t_bf2 / "stage"
            _mf_bf2 = expansion.stage_candidates(_stg_bf2)
            _mp_bf2 = _stg_bf2 / "manifest.json"
            _rvs_bf2 = [Reviewer(*rv.split("/", 1)) for rv in _mf_bf2["reviewers"]]
            _pf_bf2 = probe_reviewers(
                _rvs_bf2,
                call=lambda m, **kw: ChatResult(
                    content="OK", model=kw.get("model"), provider=kw.get("provider"), elapsed_ms=1,
                ),
            )
            self.assertTrue(_pf_bf2["ok"])
            _pf_p_bf2 = _t_bf2 / "pf.json"
            _pf_p_bf2.write_text(json.dumps(_pf_bf2, ensure_ascii=False), encoding="utf-8")

            _case_bf2 = "mounting-holes-m3"   # 1 候选 × 5 家 = 5 槽位
            _rec_bf2, _work_bf2 = _t_bf2 / "records", _t_bf2 / "work"

            def _is_rc_bf2(messages):
                return "请重新逐句核对理由与判定口径" in messages[-1]["content"]

            # 第 1 轮：初始回复矛盾（PASS + 违规理由），矛盾复核全部 500 失败 → 5 槽位全部欠复核
            def _call_r1_bf2(messages, **kw):
                if _is_rc_bf2(messages):
                    raise LLMError("HTTP 500 recheck transient failure")
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "不满足要求，存在违规", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            _s_r1_bf2 = batch_runner.run_batches(
                _mp_bf2, _rec_bf2, _work_bf2, preflight_path=_pf_p_bf2, repo_root=ROOT, cases=[_case_bf2],
                batch_max_calls=50, global_max_calls=None, max_rounds=1, workers=1,
                verify_digest=True, call=_call_r1_bf2, rate_limit_sleep_s=0,
            )
            self.assertEqual(_s_r1_bf2["session_new_model_calls"], 10)  # 5 初始 + 5 失败复核

            # 第 2 轮：前 2 个复核解除矛盾成功，后 3 个仍 500；round-0002.json 落盘后模拟断电强杀
            _rc_n2_bf2 = {"n": 0}

            def _call_r2_bf2(messages, **kw):
                if _is_rc_bf2(messages):
                    _rc_n2_bf2["n"] += 1
                    if _rc_n2_bf2["n"] <= 2:
                        return ChatResult(
                            content=json.dumps(
                                {"verdict": "PASS", "reason": "核对后数值满足要求，符合规范", "confidence": "high"},
                                ensure_ascii=False,
                            ),
                            model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                        )
                    raise LLMError("HTTP 500 recheck still failing")
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "核对后数值满足要求，符合规范", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            _orig_w_bf2 = batch_runner.records_guard._write_json_atomic
            _crash_flag_bf2 = {"done": False}

            def _crash_w_bf2(path, data, *a, **kw):
                res = _orig_w_bf2(path, data, *a, **kw)
                if Path(path).name == f"{_case_bf2}.round-0002.json" and not _crash_flag_bf2["done"]:
                    _crash_flag_bf2["done"] = True
                    raise KeyboardInterrupt("simulated power loss after round-0002 written")
                return res

            with self.assertRaises(KeyboardInterrupt):
                with _mock_bf.patch.object(
                    batch_runner.records_guard, "_write_json_atomic", side_effect=_crash_w_bf2
                ):
                    batch_runner.run_batches(
                        _mp_bf2, _rec_bf2, _work_bf2, preflight_path=_pf_p_bf2, repo_root=ROOT, cases=[_case_bf2],
                        batch_max_calls=50, global_max_calls=None, max_rounds=1, workers=1,
                        verify_digest=True, call=_call_r2_bf2, rate_limit_sleep_s=0,
                    )
            # 前置确认：state.json 仍指向 round-0001（断电未及时更新），而 round-0002 已完整落盘
            _st_bf2 = json.loads((_work_bf2 / f"{_case_bf2}.state.json").read_text(encoding="utf-8"))
            self.assertEqual(_st_bf2["last_round_file"], f"{_case_bf2}.round-0001.json")
            self.assertTrue((_work_bf2 / f"{_case_bf2}.round-0002.json").is_file())

            # 第 3 轮重启：必须选 round-0002，只补剩余 3 次复核，绝不重发初始提示词或已澄清的 2 次复核
            _log3_bf2 = {"init": 0, "recheck": 0}

            def _call_r3_bf2(messages, **kw):
                if _is_rc_bf2(messages):
                    _log3_bf2["recheck"] += 1
                else:
                    _log3_bf2["init"] += 1
                return ChatResult(
                    content=json.dumps(
                        {"verdict": "PASS", "reason": "核对后数值满足要求，符合规范", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    model=kw["model"], provider=kw["provider"], elapsed_ms=3,
                )

            _s_r3_bf2 = batch_runner.run_batches(
                _mp_bf2, _rec_bf2, _work_bf2, preflight_path=_pf_p_bf2, repo_root=ROOT, cases=[_case_bf2],
                batch_max_calls=50, global_max_calls=None, max_rounds=5, workers=1,
                verify_digest=True, call=_call_r3_bf2, rate_limit_sleep_s=0,
            )
            self.assertTrue(_s_r3_bf2["ok"], msg=json.dumps(_s_r3_bf2, ensure_ascii=False)[:800])
            self.assertEqual(_log3_bf2["init"], 0)
            self.assertEqual(_log3_bf2["recheck"], 3)
            self.assertEqual(_s_r3_bf2["session_new_model_calls"], 3)
            _c3_bf2 = _s_r3_bf2["cases"][0]
            self.assertEqual(_c3_bf2.get("resume_recovered", {}).get("source_round"), f"{_case_bf2}.round-0002.json")


            # ===== 批次 BH-1：manifest.candidate_ids 顺序与 staged 文件顺序不同（集合相同）时完整通过 =====
            import run_stage4_batches as _br_bh

            _cce_bh = sys.modules.get("check_crosscheck_expansion")
            if _cce_bh is None:
                import check_crosscheck_expansion as _cce_bh

            _cand_doc_bh = json.loads(_cce_bh.DEFAULT_CANDIDATES.read_text(encoding="utf-8"))
            _tc_bh = next(t for t in _cand_doc_bh["targets"] if len(t["assertions"]) >= 2)
            _case_bh = _tc_bh["case"]
            _c0_bh, _c1_bh = _tc_bh["assertions"][0], _tc_bh["assertions"][1]
            _rev_bh = ["deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra"]
            with tempfile.TemporaryDirectory() as _td_bh:
                _root_bh = Path(_td_bh)
                _stage_bh = _root_bh / "stage"
                _stage_bh.mkdir()
                _recs_bh = _root_bh / "records"
                _work_bh = _root_bh / "work"
                _base_doc_bh = json.loads(
                    (ROOT / "cases" / _case_bh / "assertions.json").read_text(encoding="utf-8")
                )
                _merged_bh = _cce_bh._merged_assertions_doc(
                    ROOT / "cases" / _case_bh, _base_doc_bh, {"assertions": [_c0_bh, _c1_bh]}
                )
                _af_bh = _stage_bh / f"{_case_bh}.assertions.json"
                _raw_af_bh = (json.dumps(_merged_bh, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                _af_bh.write_bytes(_raw_af_bh)
                _manifest_bh = {
                    "schema": 1,
                    "reviewers": list(_rev_bh),
                    "targets": [
                        {
                            "case": _case_bh,
                            "assertions_file": _af_bh.name,
                            "assertions_sha256": hashlib.sha256(_raw_af_bh).hexdigest(),
                            # 逆序：与 staged 文件中候选顺序不同
                            "candidate_ids": [_c1_bh["id"], _c0_bh["id"]],
                            "candidate_count": 2,
                            "worst_case_calls_with_conflict_recheck": len(_rev_bh) * 4,
                        }
                    ],
                }
                _mp_bh = _stage_bh / "manifest.json"
                _mp_bh.write_text(json.dumps(_manifest_bh, ensure_ascii=False), encoding="utf-8")
                _pf_bh = _root_bh / "preflight.json"
                _pf_bh.write_text(
                    json.dumps(
                        {
                            "probe_version": PROBE_PROMPT_VERSION,
                            "ok": True,
                            "failed": 0,
                            "probed": len(_rev_bh),
                            "passed": len(_rev_bh),
                            "results": [{"reviewer": r, "ok": True} for r in _rev_bh],
                        }
                    ),
                    encoding="utf-8",
                )

                def _call_ok_bh(messages, **kw):
                    return ChatResult(
                        content=json.dumps(
                            {"verdict": "PASS", "reason": "已核对工程与规则证据一致", "confidence": "high"},
                            ensure_ascii=False,
                        ),
                        model=kw.get("model", "m"),
                        provider=kw.get("provider", "p"),
                        elapsed_ms=5,
                    )

                # BH-1a: 直接运行两轮批量（第一轮真跑完并 verify_records 通过，第二轮 already_complete 0 新调用）
                _s1_bh = _br_bh.run_batches(
                    _mp_bh, _recs_bh, _work_bh, preflight_path=_pf_bh, repo_root=ROOT,
                    batch_max_calls=0, global_max_calls=0, max_rounds=3, workers=1, timeout=30.0, max_tokens=1024,
                    verify_digest=True, call=_call_ok_bh, rate_limit_sleep_s=0, allow_endpoint_drift=True,
                )
                self.assertTrue(_s1_bh["ok"], msg=str(_s1_bh.get("verify_records_errors_preview"))[:500])
                self.assertEqual(_s1_bh["session_new_model_calls"], 2 * len(_rev_bh))
                _s2_bh = _br_bh.run_batches(
                    _mp_bh, _recs_bh, _work_bh, preflight_path=_pf_bh, repo_root=ROOT,
                    batch_max_calls=0, global_max_calls=0, max_rounds=3, workers=1, timeout=30.0, max_tokens=1024,
                    verify_digest=True, call=_call_ok_bh, rate_limit_sleep_s=0, allow_endpoint_drift=True,
                )
                self.assertTrue(_s2_bh["ok"])
                self.assertEqual(_s2_bh["cases"][0]["status"], "already_complete")
                self.assertEqual(_s2_bh["session_new_model_calls"], 0)

                # BH-2: 输入防覆盖矩阵：manifest / pf / staged assertions / source_candidates
                # 碰撞 batch-summary.json、<case>.state.json、<case>.record.json、<case>.round-0001.json
                # 全部必须在任何模型调用之前抛 ValueError，且原文件字节完全不变、call 调用次数为 0。
                _guard_cases_bh = []
                # (1) manifest 文件名就叫 batch-summary.json 放在 work_dir
                _wd1_bh = _root_bh / "w1"
                _wd1_bh.mkdir()
                _mp_bsum_bh = _wd1_bh / "batch-summary.json"
                _mp_bsum_bh.write_text(json.dumps(_manifest_bh, ensure_ascii=False), encoding="utf-8")
                _guard_cases_bh.append((_mp_bsum_bh, _pf_bh, _af_bh, _wd1_bh, _recs_bh, _mp_bsum_bh))

                import shutil as _sh_bh

                # (2) manifest 命名为 <case>.state.json 放进 work_dir：直接测 state 归档覆盖 manifest 冲突
                _mp_st_bh = _wd1_bh / f"{_case_bh}.state.json"
                _mp_st_bh.write_text(json.dumps(_manifest_bh, ensure_ascii=False), encoding="utf-8")
                _guard_cases_bh.append((_mp_st_bh, _pf_bh, _af_bh, _wd1_bh, _recs_bh, _mp_st_bh))

                # (3) pf 放在 work_dir 且命名为 <case>.round-0003.json（原先未拦截 round 文件覆盖 pf！）
                _wd2_bh = _root_bh / "w2"
                _wd2_bh.mkdir()
                _pf_r3_bh = _wd2_bh / f"{_case_bh}.round-0003.json"
                _sh_bh.copy2(_pf_bh, _pf_r3_bh)
                _guard_cases_bh.append((_mp_bh, _pf_r3_bh, _af_bh, _wd2_bh, _recs_bh, _pf_r3_bh))

                # (4) pf 放在 records_dir 且命名为 <case>.record.json（既有的 protected_archive_paths 已覆盖，复核不退化）
                _recs_bh.mkdir(parents=True, exist_ok=True)
                _pf_rec_bh = _recs_bh / f"{_case_bh}.record.json"
                _sh_bh.copy2(_pf_bh, _pf_rec_bh)
                _guard_cases_bh.append((_mp_bh, _pf_rec_bh, _af_bh, _wd2_bh, _recs_bh, _pf_rec_bh))

                # (5) staged 断言集文件本身叫 <case>.round-0002.json 位于 work_dir（manifest 放上级引用受限时，
                # 直接验证同一目录下 manifest 同名 + round 文件名规则：用 manifest 名叫 <case>.round-0005.json 放 work_dir）
                _mp_r5_bh = _wd2_bh / f"{_case_bh}.round-0005.json"
                _mp_r5_bh.write_text(json.dumps(_manifest_bh, ensure_ascii=False), encoding="utf-8")
                _guard_cases_bh.append((_mp_r5_bh, _pf_bh, _af_bh, _wd2_bh, _recs_bh, _mp_r5_bh))

                # (6) source_candidates 候选档案位于 work_dir 且名为 batch-summary.json（新保护分支）
                _wd3_bh = _root_bh / "w3"
                _wd3_bh.mkdir()
                _src_in_w_bh = _wd3_bh / "batch-summary.json"
                _src_in_w_bh.write_text(
                    json.dumps({"targets": [{"case": _case_bh, "assertions": [_c0_bh, _c1_bh]}]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                _m_src_bh = json.loads(json.dumps(_manifest_bh))
                _m_src_bh["source_candidates"] = str(_src_in_w_bh)
                _mp_src_bh = _stage_bh / "m_src.json"
                _mp_src_bh.write_text(json.dumps(_m_src_bh, ensure_ascii=False), encoding="utf-8")
                _guard_cases_bh.append((_mp_src_bh, _pf_bh, _af_bh, _wd3_bh, _recs_bh, _src_in_w_bh))

                for _mp_c, _pf_c, _af_c, _wd_c, _rc_c, _prot_c in _guard_cases_bh:
                    _before_bytes = _prot_c.read_bytes()
                    _calls_guard_bh = []

                    def _spy_call_bh(messages, _bag=_calls_guard_bh, **kw):
                        _bag.append(1)
                        return _call_ok_bh(messages, **kw)

                    with self.assertRaises(ValueError):
                        _br_bh.run_batches(
                            _mp_c, _rc_c, _wd_c, preflight_path=_pf_c, repo_root=ROOT,
                            batch_max_calls=0, global_max_calls=0, max_rounds=2, workers=1,
                            timeout=30.0, max_tokens=1024, verify_digest=True,
                            call=_spy_call_bh, rate_limit_sleep_s=0, allow_endpoint_drift=True,
                        )
                    self.assertEqual(_calls_guard_bh, [], f"冲突检查前不得发起任何模型调用: {_prot_c}")
                    self.assertEqual(_prot_c.read_bytes(), _before_bytes, f"输入文件被改动: {_prot_c}")

            # ── 批次 BI：manifest reviewers 非规范化大小写/空白 + 子目录 assertions_file 端到端幂等 ──
            from assertboard.crosscheck import canonical_reviewer_name as _crn_bi
            from assertboard.crosscheck import reviewers_from_manifest as _rfm_bi

            _cce_bi = sys.modules.get("check_crosscheck_expansion")
            if _cce_bi is None:
                import check_crosscheck_expansion as _cce_bi
            import run_stage4_batches as _br_bi
            import check_expansion_records as _g_bi

            _cand_doc_bi = json.loads(_cce_bi.DEFAULT_CANDIDATES.read_text(encoding="utf-8"))
            _tc_bi = next(t for t in _cand_doc_bi["targets"] if len(t["assertions"]) >= 2)
            _case_bi = _tc_bi["case"]
            _cands_bi = _tc_bi["assertions"][:2]
            _raw_revs_bi = ["DeepSeek / deepseek-chat", "zeoapi / gpt-6.2-astra"]
            _canon_revs_bi = [_crn_bi(r) for r in _raw_revs_bi]
            with tempfile.TemporaryDirectory() as _td_bi:
                _root_bi = Path(_td_bi)
                _stg_bi = _root_bi / "stage"
                _stg_bi.mkdir()
                _base_doc_bi = json.loads(
                    (ROOT / "cases" / _case_bi / "assertions.json").read_text(encoding="utf-8")
                )
                _merged_bi = _cce_bi._merged_assertions_doc(
                    ROOT / "cases" / _case_bi, _base_doc_bi, {"assertions": _cands_bi}
                )
                _af_bi = _stg_bi / f"{_case_bi}.assertions.json"
                _raw_af_bi = (json.dumps(_merged_bi, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                _af_bi.write_bytes(_raw_af_bi)
                _mp_bi = _root_bi / "manifest.json"
                _mp_bi.write_text(
                    json.dumps(
                        {
                            "schema": 1,
                            "reviewers": list(_raw_revs_bi),
                            "targets": [
                                {
                                    "case": _case_bi,
                                    "assertions_file": f"stage/{_af_bi.name}",
                                    "assertions_sha256": hashlib.sha256(_raw_af_bi).hexdigest(),
                                    "candidate_ids": [a["id"] for a in _cands_bi],
                                    "candidate_count": len(_cands_bi),
                                    "worst_case_calls_with_conflict_recheck": len(_raw_revs_bi) * 4,
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                self.assertEqual(_g_bi.verify_manifest(_mp_bi)[1], [])
                _pf_doc_bi = probe_reviewers(
                    _rfm_bi(str(_mp_bi)),
                    call=lambda m, **kw: ChatResult(
                        content="OK", model=kw.get("model"), provider=kw.get("provider"), elapsed_ms=1,
                    ),
                    timeout=30.0,
                    max_tokens=1024,
                )
                self.assertTrue(_pf_doc_bi["ok"])
                _pf_bi = _root_bi / "preflight.json"
                _pf_bi.write_text(json.dumps(_pf_doc_bi, ensure_ascii=False), encoding="utf-8")

                _calls_bi = []

                def _spy_bi(messages, _bag=_calls_bi, **kw):
                    _bag.append((kw.get("provider"), kw.get("model")))
                    return ChatResult(
                        content=json.dumps(
                            {"verdict": "PASS", "reason": "已核对工程与规则证据一致", "confidence": "high"},
                            ensure_ascii=False,
                        ),
                        model=str(kw.get("model") or "m"),
                        provider=str(kw.get("provider") or "p"),
                        elapsed_ms=5,
                    )

                # 正常用户链路：probe-reviewers --manifest 真实产物（含 base_url 绑定）直接喂 run_batches
                _s1_bi = _br_bi.run_batches(
                    _mp_bi, _root_bi / "records", _root_bi / "work",
                    preflight_path=_pf_bi, repo_root=ROOT,
                    batch_max_calls=0, global_max_calls=0, max_rounds=3, workers=1,
                    timeout=30.0, max_tokens=1024, verify_digest=True,
                    call=_spy_bi, rate_limit_sleep_s=0,
                )
                self.assertTrue(_s1_bi["ok"], msg=str(_s1_bi.get("verify_records_errors_preview"))[:500])
                self.assertEqual(_s1_bi["session_new_model_calls"], 2 * len(_canon_revs_bi))
                self.assertEqual(len(_calls_bi), 2 * len(_canon_revs_bi))
                # 发往 chat 的 provider/model 也必须是规范化后的干净值
                for _prov_bi, _mod_bi in _calls_bi:
                    self.assertEqual(_prov_bi, _prov_bi.strip().lower())
                    self.assertEqual(_mod_bi, _mod_bi.strip())

                _s2_bi = _br_bi.run_batches(
                    _mp_bi, _root_bi / "records", _root_bi / "work",
                    preflight_path=_pf_bi, repo_root=ROOT,
                    batch_max_calls=0, global_max_calls=0, max_rounds=3, workers=1,
                    timeout=30.0, max_tokens=1024, verify_digest=True,
                    call=_spy_bi, rate_limit_sleep_s=0,
                )
                self.assertTrue(_s2_bi["ok"])
                self.assertEqual(_s2_bi["cases"][0]["status"], "already_complete")
                self.assertEqual(_s2_bi["session_new_model_calls"], 0)
                self.assertEqual(len(_calls_bi), 2 * len(_canon_revs_bi))

            # 规范化后重名的 manifest 必须在任何模型调用之前被 verify_manifest / run_batches 拒绝
            with tempfile.TemporaryDirectory() as _td_bid:
                _root_bid = Path(_td_bid)
                _stg_bid = _root_bid / "stage"
                _stg_bid.mkdir()
                _af_bid = _stg_bid / "dup.assertions.json"
                _af_bid.write_text(
                    json.dumps({"assertions": [{"id": "D1", "kind": "net_exists", "params": {"net": "GND"}}]}),
                    encoding="utf-8",
                )
                _mp_bid = _root_bid / "manifest.json"
                _mp_bid.write_text(
                    json.dumps(
                        {
                            "schema": 1,
                            "reviewers": ["deepseek/deepseek-chat", "DeepSeek/ deepseek-chat "],
                            "targets": [
                                {
                                    "case": "dup-case",
                                    "assertions_file": "stage/dup.assertions.json",
                                    "assertions_sha256": hashlib.sha256(_af_bid.read_bytes()).hexdigest(),
                                    "candidate_ids": ["D1"],
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                _, _m_errs_bid = _g_bi.verify_manifest(_mp_bid)
                self.assertIn("规范化后重复", "\n".join(_m_errs_bid))
                _calls_bid = []

                def _forbid_bid(messages, _bag=_calls_bid, **kw):
                    _bag.append(1)
                    raise AssertionError("规范化重名 manifest 不得发起模型调用")

                with self.assertRaisesRegex(ValueError, "manifest 校验未通过"):
                    _br_bi.run_batches(
                        _mp_bid, _root_bid / "records", _root_bid / "work",
                        preflight_path=_mp_bid, repo_root=ROOT, call=_forbid_bid,
                    )
                self.assertEqual(_calls_bid, [])

    def test_batch_state_and_digest_helpers_reject_duplicate_json_keys(self):
        import run_stage4_batches as batch_runner

        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            st = p / "state.json"
            st.write_text('{"last_round_file":"a.json","last_round_file":"b.json"}', encoding="utf-8")
            self.assertEqual(batch_runner._load_state(st), {})

            dup_af = p / "assertions.json"
            dup_af.write_text('{"project":{},"project":{"pcb":"x"}}', encoding="utf-8")
            self.assertEqual(batch_runner._case_digest_chars(ROOT / "cases" / "breath-led", dup_af), 0)


if __name__ == "__main__":
    unittest.main()