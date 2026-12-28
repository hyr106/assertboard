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
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    build_blind_digest,
    parse_reviewers,
    run_crosscheck,
)


class TestCrosscheckExpansion(unittest.TestCase):
    def test_candidates_are_valid_and_target_open_gaps(self):
        errors = expansion.validate_candidates()
        self.assertEqual(errors, [])
        data = expansion._load_json(expansion.DEFAULT_CANDIDATES)
        gaps = expansion._open_gap_kinds()
        covered = expansion._covered_kinds()
        kinds = {
            a["kind"] for t in data["targets"] for a in t["assertions"]
        }
        # 阶段 4 已并入归档态：开放缺口清零，75 条候选对应的全部 kind 均已 covered
        self.assertEqual(gaps, set())
        self.assertEqual(kinds - covered, set())
        self.assertGreaterEqual(len(kinds), 65)
        self.assertEqual(sum(len(t["assertions"]) for t in data["targets"]), 75)

    def test_verification_archive_matches_current_runs(self):
        result = expansion.build_verification()
        self.assertTrue(result["summary"]["all_ok"])
        self.assertEqual(result["coverage_status"], "merged")
        self.assertEqual(result["summary"]["cases"], 14)
        self.assertEqual(result["summary"]["assertions"], 75)
        self.assertEqual(len(result["summary"]["open_gap_kinds"]), 0)
        archived = expansion._load_json(expansion.DEFAULT_OUT)
        self.assertEqual(archived, result)
        unver_all = set()
        for target in result["targets"]:
            self.assertTrue(target["existing_unchanged"])
            if target["all_decidable"]:
                self.assertEqual(target["unverifiable_candidate_ids"], [])
            else:
                # v0.9.285 修复立碑评估器无直连走线焊盘静默跳过假 PASS，X-DFM-6 诚实转 UNVERIFIABLE
                self.assertEqual(target["case"], "dfm-prod-min")
                self.assertEqual(target["unverifiable_candidate_ids"], ["X-DFM-6"])
            unver_all.update(target["unverifiable_candidate_ids"])
            self.assertTrue(target["all_evidence_substantive"])
            self.assertEqual(target["merged_total"] - target["base_total"], 0)

    def test_evidence_substantive_requires_quantified_evidence(self):
        self.assertFalse(expansion.evidence_substantive(""))
        self.assertFalse(expansion.evidence_substantive("原理图网表核对 VIN 的禁止成员"))
        self.assertTrue(expansion.evidence_substantive("核对 3 个禁止成员"))
        self.assertTrue(expansion.evidence_substantive("间距 0.35 mm >= 0.2 mm"))
        for bad_ev in (None, 123, ["3"], {"a": 1}, True):
            self.assertFalse(expansion.evidence_substantive(bad_ev))

    def test_validate_rejects_bad_kind_duplicate_and_missing_source(self):
        bad = copy.deepcopy(expansion._load_json(expansion.DEFAULT_CANDIDATES))
        first = bad["targets"][0]["assertions"][0]
        # 使用未并入的新 ID 验证开放缺口约束仍然严格生效（已并入同 ID 走定义一致性守卫）
        first["id"] = "X-TEST-UNMERGED-1"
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

    def test_merged_candidates_reject_definition_drift_and_uncovered_kind(self):
        from unittest import mock

        bad = copy.deepcopy(expansion._load_json(expansion.DEFAULT_CANDIDATES))
        first = bad["targets"][0]["assertions"][0]
        first["description"] = first["description"] + "（篡改）"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "drift.json"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(bad, f, ensure_ascii=False)
            with mock.patch.object(expansion, "_covered_kinds", return_value=set()):
                errors = expansion.validate_candidates(p)
            clean_p = Path(tmp) / "clean.json"
            clean_p.write_text(
                json.dumps(expansion._load_json(expansion.DEFAULT_CANDIDATES), ensure_ascii=False),
                encoding="utf-8",
            )
            errs_cov = expansion.validate_candidates(clean_p)
        text = "\n".join(errors)
        self.assertIn("已并入断言与候选定义不一致", text)
        self.assertIn("尚未达到 covered 盲审覆盖", text)
        self.assertEqual(errs_cov, [], errs_cov)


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

    def test_staged_assertions_are_blind_capable_and_crosscheckable(self):
        from assertboard.cli import main as cli_main

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            manifest = expansion.stage_candidates(out)
            for target in manifest["targets"]:
                doc = json.loads((out / target["assertions_file"]).read_text(encoding="utf-8"))
                digest = build_blind_digest(
                    str(ROOT / "cases" / target["case"]), doc.get("project")
                )
                self.assertTrue(digest.strip(), target["case"])

            case = "smt-fiducial-min"
            fixture = {
                "X-FID-1": {
                    "deepseek/deepseek-chat": json.dumps(
                        {"verdict": "PASS", "reason": "三颗 Mark 点满足口径", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                    "zeoapi/gpt-6.2-astra": json.dumps(
                        {"verdict": "PASS", "reason": "三颗 Mark 点满足口径", "confidence": "high"},
                        ensure_ascii=False,
                    ),
                }
            }
            fixture_path = out / "fixture.json"
            fixture_path.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
            result_path = out / "crosscheck.json"
            code = cli_main([
                "crosscheck", str(ROOT / "cases" / case),
                "--assertions", str(out / f"{case}.assertions.json"),
                "--ids", "X-FID-1",
                "--reviewer", "deepseek/deepseek-chat",
                "--reviewer", "zeoapi/gpt-6.2-astra",
                "--responses", str(fixture_path),
                "--blind",
                "--json", str(result_path),
                "--quiet",
            ])
            self.assertEqual(code, 0)
            saved = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["mode"], "fixture")
            self.assertTrue(saved["blind"])
            self.assertEqual(saved["prompt_version"], BLIND_PROMPT_VERSION)
            self.assertEqual(saved["summary"]["consensus"], 1)
            self.assertEqual(saved["items"][0]["id"], "X-FID-1")

    def test_all_staged_cases_complete_offline_blind_rehearsal(self):
        """14 个案例 × 75 条候选 × 5 家复核员，用夹具走完整条盲审通路。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            manifest = expansion.stage_candidates(out)
            reviewers = parse_reviewers(manifest["reviewers"])
            total_candidates = 0
            for target in manifest["targets"]:
                case = target["case"]
                ids = target["candidate_ids"]
                total_candidates += len(ids)
                assertion_path = out / target["assertions_file"]
                # 夹具复核结论对齐引擎当前判定：X-DFM-6 在 v0.9.285 修复假 PASS 后为 UNVERIFIABLE，
                # 其余候选仍为 PASS，从而完整检验盲审通路的一致/共识流程。
                from assertboard.engine import run_case as _rc

                _rep = _rc(str(ROOT / "cases" / case), assertion_file=str(assertion_path))
                _engine_verdicts = {r.assertion_id: r.verdict.value for r in _rep.results}
                self.assertEqual(
                    {aid: _engine_verdicts.get(aid) for aid in ids if _engine_verdicts.get(aid) != "PASS"},
                    {"X-DFM-6": "UNVERIFIABLE"} if case == "dfm-prod-min" else {},
                )
                fixture = {
                    aid: {
                        rv.name: json.dumps(
                            {
                                "verdict": _engine_verdicts.get(aid, "PASS"),
                                "reason": "离线演练：证据与结论一致",
                                "confidence": "high",
                            },
                            ensure_ascii=False,
                        )
                        for rv in reviewers
                    }
                    for aid in ids
                }
                study = run_crosscheck(
                    str(ROOT / "cases" / case),
                    assertion_file=str(assertion_path),
                    reviewers=reviewers,
                    ids=ids,
                    fixture=fixture,
                    blind=True,
                    workers=1,
                )
                self.assertEqual(study["mode"], "fixture", case)
                self.assertTrue(study["blind"], case)
                self.assertEqual(study["real_model_calls"], 0, case)
                self.assertEqual(
                    study["assertions_sha256"], target["assertions_sha256"], case
                )
                self.assertEqual(study["assertion_file"], target["assertions_file"], case)
                self.assertEqual(len(study.get("digest_sha256", "")), 16, case)
                self.assertEqual(study["summary"]["reviewed"], len(ids), case)
                self.assertEqual(study["summary"]["consensus"], len(ids), case)
                self.assertEqual(study["summary"]["failed"], 0, case)
                self.assertEqual(study["summary"]["incomplete"], 0, case)
                self.assertEqual(study["summary"]["skipped"], 0, case)
                self.assertEqual(
                    [it["id"] for it in study["items"]], ids, case
                )
                for item in study["items"]:
                    self.assertEqual(len(item["spec_sha256"]), 16, case)
            self.assertEqual(total_candidates, 75)
            self.assertEqual(len(manifest["targets"]), 14)

    def test_stage_candidates_build_failure_leaves_existing_manifest_untouched(self):
        from unittest import mock

        calls = {"n": 0}
        real_merged = expansion._merged_assertions_doc

        def flaky(case_dir, base_doc, target):
            calls["n"] += 1
            if calls["n"] == 2:
                raise ValueError("boom on second case")
            return real_merged(case_dir, base_doc, target)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            old_manifest = out / "manifest.json"
            old_manifest.write_text('{"old": true}\n', encoding="utf-8")
            old_case = out / "alpha.assertions.json"
            old_case.write_text('{"old": true}\n', encoding="utf-8")
            with mock.patch.object(
                expansion, "_merged_assertions_doc", side_effect=flaky
            ):
                with self.assertRaises(ValueError):
                    expansion.stage_candidates(out)
            self.assertEqual(old_manifest.read_text(encoding="utf-8"), '{"old": true}\n')
            self.assertEqual(old_case.read_text(encoding="utf-8"), '{"old": true}\n')
            leftovers = [p.name for p in out.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

        # 批次 Q 补充：整组原子提交中途失败回滚 / 新建清理 / 路径守卫 / BOM 读取兼容
        with tempfile.TemporaryDirectory() as td_q:
            base_tq = Path(td_q)

            # Q1: 已有完整暂存集后重暂存，第 12 次 os.replace 失败 → 整组恢复原字节，旧 manifest 哈希不失配
            out_full = base_tq / "full"
            exp_m1 = expansion.stage_candidates(out_full)
            self.assertEqual(len(exp_m1["targets"]), 14)
            snap_full = {p.name: p.read_bytes() for p in out_full.iterdir() if p.is_file()}
            real_merged_q = expansion._merged_assertions_doc
            real_replace_q = expansion.os.replace
            call_no = {"n": 0}

            def changed_merged(case_dir, base_doc, target):
                doc = real_merged_q(case_dir, base_doc, target)
                doc["_batch_q_probe"] = "different-bytes"
                return doc

            def fail_12th_replace(src, dst):
                call_no["n"] += 1
                if call_no["n"] == 12:
                    raise PermissionError("simulated file lock on 12th replace")
                return real_replace_q(src, dst)

            with mock.patch.object(expansion, "_merged_assertions_doc", side_effect=changed_merged):
                with mock.patch.object(expansion.os, "replace", side_effect=fail_12th_replace):
                    with self.assertRaisesRegex(ValueError, "整组回滚"):
                        expansion.stage_candidates(out_full)
            self.assertEqual({p.name for p in out_full.iterdir()}, set(snap_full))
            for name, raw in snap_full.items():
                self.assertEqual((out_full / name).read_bytes(), raw, name)

            # Q2: 目录原先仅有旧 manifest.json（无 staged 断言集）→ 最后一步替换 manifest 首次失败回滚
            #     既恢复旧 manifest 内容，又删除本次新建的全部 14 个 .assertions.json，不残留 .tmp
            out_partial = base_tq / "partial"
            out_partial.mkdir()
            (out_partial / "manifest.json").write_text('{"old_manifest": true}\n', encoding="utf-8")
            replaced_flag = {"manifest_failed_once": False}

            def fail_manifest_once(src, dst):
                if Path(dst).name == "manifest.json" and not replaced_flag["manifest_failed_once"]:
                    replaced_flag["manifest_failed_once"] = True
                    raise PermissionError("simulated lock on manifest replace")
                return real_replace_q(src, dst)

            with mock.patch.object(expansion.os, "replace", side_effect=fail_manifest_once):
                with self.assertRaisesRegex(ValueError, "整组回滚"):
                    expansion.stage_candidates(out_partial)
            self.assertEqual(replaced_flag["manifest_failed_once"], True)
            self.assertEqual({p.name for p in out_partial.iterdir()}, {"manifest.json"})
            self.assertEqual(
                (out_partial / "manifest.json").read_text(encoding="utf-8"),
                '{"old_manifest": true}\n',
            )

            # Q3: 路径守卫：不得写入 cases/ 内、不得指向普通文件、目标名已被目录占用时写盘前拒绝
            guarded_cases_sub = expansion.ROOT / "cases" / "batch-q-must-not-create"
            self.assertFalse(guarded_cases_sub.exists())
            with self.assertRaisesRegex(ValueError, "cases/"):
                expansion.stage_candidates(guarded_cases_sub)
            self.assertFalse(guarded_cases_sub.exists())

            reg_file = base_tq / "regular-file"
            reg_file.write_text("keep me", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "不是目录"):
                expansion.stage_candidates(reg_file)
            self.assertEqual(reg_file.read_text(encoding="utf-8"), "keep me")

            out_dir_conflict = base_tq / "dir-conflict"
            out_dir_conflict.mkdir()
            (out_dir_conflict / "smt-fiducial-min.assertions.json").mkdir()
            with self.assertRaisesRegex(ValueError, "不是普通文件"):
                expansion.stage_candidates(out_dir_conflict)
            self.assertFalse((out_dir_conflict / "manifest.json").exists())
            self.assertEqual([p for p in out_dir_conflict.iterdir() if p.name.endswith(".tmp")], [])

            # Q4: main 的 --out 防覆盖守卫与 --stage-dir 失败退出码（mock build_verification 秒级返回）
            dummy_v = {
                "schema": 1,
                "candidates": "mock",
                "coverage_status": "staged_not_merged",
                "summary": {
                    "cases": 1, "assertions": 1, "kinds": 1,
                    "open_gap_kinds": [], "all_ok": True,
                },
                "targets": [],
            }
            src_cand_bytes = expansion.DEFAULT_CANDIDATES.read_bytes()
            with mock.patch.object(expansion, "build_verification", return_value=dummy_v):
                with redirect_stdout(io.StringIO()):
                    rc_oc = expansion.main(["--out", str(expansion.DEFAULT_CANDIDATES)])
                    rc_odir = expansion.main(["--out", str(base_tq)])
                    rc_sbad = expansion.main(
                        ["--stage-dir", str(expansion.ROOT / "cases" / "batch-q-main-must-not-create")]
                    )
            self.assertEqual((rc_oc, rc_odir, rc_sbad), (1, 1, 1))
            self.assertEqual(expansion.DEFAULT_CANDIDATES.read_bytes(), src_cand_bytes)
            self.assertFalse(
                (expansion.ROOT / "cases" / "batch-q-main-must-not-create").exists()
            )

            # Q5: _load_json 接受 UTF-8 BOM 但严格拒绝 UTF-16 BOM（不静默按 UTF-16 解码）
            bom_json = base_tq / "bom.json"
            bom_json.write_bytes(b"\xef\xbb\xbf" + json.dumps({"k": "中文值"}, ensure_ascii=False).encode("utf-8"))
            self.assertEqual(expansion._load_json(bom_json), {"k": "中文值"})
            utf16_json = base_tq / "utf16.json"
            utf16_json.write_bytes(b"\xff\xfe" + json.dumps({"k": "值"}).encode("utf-16-le"))
            with self.assertRaises(UnicodeDecodeError):
                expansion._load_json(utf16_json)


    def test_validate_candidates_rejects_malformed_base_assertions_without_crash(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            case_dir = root / "cases" / "badbase"
            case_dir.mkdir(parents=True)
            (case_dir / "assertions.json").write_text(
                json.dumps({"case": "badbase", "assertions": {"bad": 1}}),
                encoding="utf-8",
            )
            candidates = root / "candidates.json"
            candidates.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "targets": [
                            {
                                "case": "badbase",
                                "assertions": [
                                    {
                                        "id": "X-1",
                                        "kind": "pcb_track_width",
                                        "description": "d",
                                        "params": {},
                                        "source": "intent.md",
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(expansion, "ROOT", root), mock.patch.object(
                expansion, "_open_gap_kinds", return_value={"pcb_track_width"}
            ):
                errors = expansion.validate_candidates(candidates)
            self.assertIn("基础断言集缺少 assertions 数组", "\n".join(errors))

        # 批次 AZ：schema=True 不得冒充整数 1；文件缺失/坏 JSON 返回错误列表而非抛异常
        import os as _os_az

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p_schema_true = root / "schema-true.json"
            p_schema_true.write_text(
                json.dumps({"schema": True, "targets": [{"case": "x", "assertions": [{"id": "A"}]}]}),
                encoding="utf-8",
            )
            errs_st = expansion.validate_candidates(p_schema_true)
            self.assertIn("schema=1", "\n".join(errs_st))
            self.assertTrue(expansion.validate_candidates(root / "missing-candidates.json"))
            p_broken = root / "broken.json"
            p_broken.write_text("{broken-json", encoding="utf-8")
            self.assertTrue(expansion.validate_candidates(p_broken))

            # 覆盖矩阵 summary.json 损坏/结构异常时 validate_candidates 也返回错误列表
            # schema=True 在读取 gaps 前已被短路返回；另构造合法 schema=1 的 candidates 触发 gaps 分支
            p_good_schema = root / "good-schema.json"
            p_good_schema.write_text(
                json.dumps({"schema": 1, "targets": [{"case": "cbase", "assertions": [{"id": "C1", "kind": "pcb_track_width", "source": "intent.md", "params": {}}]}]}),
                encoding="utf-8",
            )
            with mock.patch.object(expansion, "_open_gap_kinds", side_effect=OSError("summary missing")):
                errs_gap2 = expansion.validate_candidates(p_good_schema)
            self.assertIn("summary.json", "\n".join(errs_gap2))

            # project 字段非 dict（字符串）时 stage_candidates 不抛 AttributeError，且 source_candidates 落绝对路径
            case_dir = root / "cases" / "cbase"
            case_dir.mkdir(parents=True)
            (case_dir / "assertions.json").write_text(
                json.dumps({"project": "not-a-dict", "assertions": [{"id": "B1", "kind": "net_exists", "params": {"net": "GND"}}]}),
                encoding="utf-8",
            )
            import check_expansion_records as _cer_az

            old_cwd = _os_az.getcwd()
            try:
                _os_az.chdir(str(root))
                rel_cand = Path("good-schema.json")
                with mock.patch.object(expansion, "ROOT", root), mock.patch.object(
                    expansion, "_open_gap_kinds", return_value={"pcb_track_width"}
                ):
                    errs_base = expansion.validate_candidates(rel_cand)
                    self.assertEqual(errs_base, [], errs_base)
                    m_staged = expansion.stage_candidates(Path("staged"), rel_cand)
            finally:
                _os_az.chdir(old_cwd)
            self.assertTrue(Path(m_staged["source_candidates"]).is_absolute())
            self.assertEqual(Path(m_staged["source_candidates"]).resolve(), p_good_schema.resolve())
            _mv_doc, m_verify_errs = _cer_az.verify_manifest(root / "staged" / "manifest.json")
            self.assertEqual(m_verify_errs, [], m_verify_errs)


    def test_stage_dir_rejects_check_mode_combination(self):
        with redirect_stdout(io.StringIO()):
            code = expansion.main(["--check", "--stage-dir", "unused"])
        self.assertEqual(code, 2)

    def test_check_mode_passes_on_committed_archive(self):
        self.assertEqual(expansion.main(["--check"]), 0)
        # 批次 BL：父进程以 utf-8 解码子进程输出，而 Windows 未设 PYTHONUTF8 时子进程默认 GBK 写 stdout，
        # 曾在 subprocess 读线程抛 UnicodeDecodeError（--check 仍返回 0，但 stderr 有 Exception in thread 噪声）。
        # 用剥离 PYTHONUTF8/PYTHONIOENCODING 的环境以子进程方式复现并断言无崩溃噪声。
        import os
        import subprocess

        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_crosscheck_expansion.py"), "--check"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertNotIn(b"UnicodeDecodeError", proc.stderr)
        self.assertNotIn(b"Exception in thread", proc.stderr)


    def test_validate_rejects_duplicate_target_case_and_bad_shapes(self):
        bad = copy.deepcopy(expansion._load_json(expansion.DEFAULT_CANDIDATES))
        bad["targets"].append(copy.deepcopy(bad["targets"][0]))
        bad["targets"].append("not-an-object")
        bad["targets"].append(
            {**copy.deepcopy(bad["targets"][0]), "case": "../escape"}
        )
        bad["targets"][0]["assertions"].append("not-an-assertion")
        bad["targets"][0]["assertions"].append(
            {"id": 123, "kind": "component_count", "source": "intent.md", "params": {}}
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad-shape.json"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(bad, f, ensure_ascii=False)
            errors = expansion.validate_candidates(p)
        text = "\n".join(errors)
        self.assertIn("候选目标重复案例", text)
        self.assertIn("candidates.targets 存在非对象条目", text)
        self.assertIn("case 必须是单级目录名", text)
        self.assertIn("候选断言条目必须是对象", text)
        self.assertIn("候选断言缺少非空字符串 id", text)


    def test_check_mode_reports_corrupt_archive_without_crashing(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "verification.json"
            out.write_bytes(b"\xff\xfe")
            buf = io.StringIO()
            with mock.patch.object(
                expansion,
                "build_verification",
                return_value={"targets": [], "summary": {"all_ok": True}},
            ), redirect_stdout(buf):
                rc = expansion.main(["--check", "--out", str(out)])
            self.assertEqual(rc, 1)
            self.assertIn("归档不可读或不是合法 JSON", buf.getvalue())


    def test_stage_dir_is_not_written_when_verification_has_failures(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            fake = {
                "targets": [
                    {
                        "case": "demo",
                        "candidates": [],
                        "existing_unchanged": True,
                        "all_decidable": False,
                        "all_evidence_substantive": True,
                        "ok": False,
                        "base_total": 1,
                        "merged_total": 1,
                        "kinds": ["component_count"],
                    }
                ],
                "summary": {
                    "all_ok": False,
                    "cases": 1,
                    "assertions": 0,
                    "open_gap_kinds": [],
                },
            }
            buf = io.StringIO()
            with mock.patch.object(
                expansion, "build_verification", return_value=fake
            ), redirect_stdout(buf):
                rc = expansion.main(
                    [
                        "--stage-dir",
                        str(stage),
                        "--candidates",
                        str(expansion.DEFAULT_CANDIDATES),
                    ]
                )
            self.assertEqual(rc, 1)
            self.assertIn("拒绝生成阶段 4 暂存断言集", buf.getvalue())
            self.assertFalse((stage / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
