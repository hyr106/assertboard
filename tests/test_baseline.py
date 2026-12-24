"""基线对照（单模型自查 / 人工核对）测试。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -q

测试立场：
- **基线不得接触引擎的断言与判定**：数据摘要只读 export/ 与 pcb/，
  不读 assertions.json，也不含任何判定结论或期望值（否则基线就不是基线）。
- **签名必须覆盖全部注入缺陷**，且「已知真实违反」必须与引擎在原始案例上的
  FAIL 集合一一对应——签名漏一个缺陷或编一个不存在的违反，实验就没法解读。
- **只把本变体注入的缺陷计入检出**：报了别的缺陷不得算检出。
- **误报只在对照组统计**。
- 盲评包的中性编号里不得出现缺陷编号。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.baseline import (  # noqa: E402
    BaselineError,
    BaselineParseError,
    build_digest,
    control_defect_id,
    load_signatures,
    match_signature,
    parse_findings,
    prepare_manual_pack,
    prompt_fingerprint,
    render_report,
    run_single_model_baseline,
    score_findings,
    score_manual_pack,
    summarize,
)
from assertboard.engine import run_case  # noqa: E402
from assertboard.assertion import Verdict  # noqa: E402
from assertboard.inject import defects_for  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASE1 = os.path.join(ROOT, "cases", "breath-led")
SIG = os.path.join(ROOT, "docs", "baselines", "signatures-breath-led.json")


class DigestTest(unittest.TestCase):
    def test_digest_survives_corrupt_bom_and_cpl(self):
        with (
            patch("assertboard.baseline.load_netlist", side_effect=ValueError("bad json")),
            patch("assertboard.baseline.load_bom", side_effect=ValueError("bad zip")),
            patch("assertboard.baseline.load_cpl", side_effect=ValueError("bad zip")),
        ):
            text = build_digest(CASE1)
        self.assertIn("网表文件无法解析", text)
        self.assertIn("BOM 文件无法解析", text)
        self.assertIn("贴片坐标文件无法解析", text)

    def test_digest_survives_unreadable_gerber(self):
        with patch("assertboard.baseline.inspect_gerber", side_effect=PermissionError("denied")):
            text = build_digest(CASE1)
        self.assertIn("无法读取", text)
        self.assertIn("PermissionError", text)

    def test_digest_survives_corrupt_pcb(self):
        with patch("assertboard.baseline.load_pcb", side_effect=ValueError("bad epcb2")):
            text = build_digest(CASE1)
        self.assertIn("PCB 文件无法解析", text)
        self.assertIn("ValueError", text)
        self.assertIn("## 5. 生产文件", text)
        self.assertIn("未提供的数据", text)

    def test_digest_has_engineering_facts(self):
        d = build_digest(CASE1)
        for token in ("网表", "BOM", "贴片坐标", "PCB", "生产文件", "未提供的数据"):
            self.assertIn(token, d)

    def test_digest_contains_net_members_and_bom(self):
        d = build_digest(CASE1)
        self.assertIn("N2_LED", d)
        self.assertIn("R8", d)
        self.assertIn("C22775", d)  # 立创编号来自真实 BOM/网表

    def test_digest_never_leaks_assertions_or_verdicts(self):
        d = build_digest(CASE1)
        for token in ("B1-", "B3-", "assertions", "PASS", "FAIL", "UNVERIFIABLE"):
            self.assertNotIn(token, d)

    def test_digest_works_without_assertions_file(self):
        """摘要只依赖 export/ 与 pcb/：把断言集删掉也必须能生成。"""
        tmp = tempfile.mkdtemp()
        try:
            dst = os.path.join(tmp, "case")
            os.makedirs(dst)
            for sub in ("export", "pcb"):
                shutil.copytree(os.path.join(CASE1, sub), os.path.join(dst, sub))
            d = build_digest(dst)
            self.assertIn("网表", d)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_digest_json_header_allows_leading_whitespace(self):
        tmp = tempfile.mkdtemp()
        try:
            dst = os.path.join(tmp, "case")
            os.makedirs(dst)
            for sub in ("export", "pcb"):
                shutil.copytree(os.path.join(CASE1, sub), os.path.join(dst, sub))
            from assertboard.baseline import _netlist_path

            nl = _netlist_path(dst)
            with open(nl, "rb") as f:
                data = f.read()
            with open(nl, "wb") as f:
                f.write(b"    \n" + data)
            d = build_digest(dst)
            self.assertIn("JSON 起始正常", d)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_digest_supports_project_subdir_layout(self):
        """工程放在 <case>/project/{pcb,sch} 下的案例（如 upstream-rc-filter）也能生成摘要。"""
        d = build_digest(os.path.join(os.path.dirname(CASE1), "upstream-rc-filter"))
        self.assertIn("PCB（PCB1.epcb2）", d)
        self.assertIn("板框", d)
        self.assertIn("R1", d)


class ParseTest(unittest.TestCase):
    def test_parse_object_form(self):
        out = parse_findings('{"findings": [{"designator": "R8", "issue": "阻值不符", "evidence": "1kΩ"}]}')
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["designator"], "R8")

    def test_parse_bare_array(self):
        out = parse_findings('[{"designator": "R8", "issue": "x"}]')
        self.assertEqual(len(out), 1)

    def test_parse_strips_code_fence(self):
        out = parse_findings('```json\n{"findings": [{"issue": "x"}]}\n```')
        self.assertEqual(len(out), 1)

    def test_parse_strips_single_line_and_inline_closing_fence(self):
        out = parse_findings('```json {"findings": [{"issue": "x"}]}```')
        self.assertEqual(len(out), 1)
        out2 = parse_findings('```json\n{"findings": [{"issue": "y"}]}```')
        self.assertEqual(out2[0]["issue"], "y")

    def test_parse_strips_tilde_and_prose_wrapped_fences(self):
        cases = (
            ('~~~json\n{"findings": [{"issue": "tilde"}]}\n~~~', "tilde"),
            ('这里是结果：\n```json\n{"findings": [{"issue": "prose"}]}\n```\n以上。', "prose"),
            ('~~~json {"findings": [{"issue": "inline"}]}~~~', "inline"),
        )
        for text, issue in cases:
            with self.subTest(issue=issue):
                self.assertEqual(parse_findings(text)[0]["issue"], issue)

    def test_parse_rejects_non_json(self):
        with self.assertRaises(BaselineParseError):
            parse_findings("我认为这块板有问题")

    def test_parse_rejects_missing_issue(self):
        with self.assertRaises(BaselineParseError):
            parse_findings('{"findings": [{"designator": "R8"}]}')

    def test_parse_rejects_empty(self):
        with self.assertRaises(BaselineParseError):
            parse_findings("   ")

    def test_parse_rejects_non_string_fields(self):
        payloads = [
            '{"findings": [{"issue": ["x"]}]}',
            '{"findings": [{"designator": 8, "issue": "x"}]}',
            '{"findings": [{"issue": "x", "evidence": {"a": 1}}]}',
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(BaselineParseError):
                    parse_findings(payload)


class SignatureTest(unittest.TestCase):
    def test_match_requires_designator_and_keyword(self):
        sig = {"designators": ["R8"], "keywords_any": ["阻值", "1k"]}
        self.assertTrue(match_signature("R8 阻值与意图不符", sig))
        self.assertFalse(match_signature("R5 阻值与意图不符", sig))
        self.assertFalse(match_signature("R8 封装与 BOM 不一致", sig))

    def test_designator_match_requires_whole_token(self):
        sig = {"designators": ["R8"], "keywords_any": ["阻值"]}
        self.assertFalse(match_signature("R80 阻值与意图不符", sig))
        self.assertFalse(match_signature("R8A 阻值与意图不符", sig))
        self.assertTrue(match_signature("位号R8的阻值与意图不符", sig))
        self.assertTrue(match_signature("R8. 阻值异常", sig))

    def test_match_without_designator_is_keyword_only(self):
        sig = {"designators": [], "keywords_any": ["gerber", "损坏"]}
        self.assertTrue(match_signature("Gerber 压缩包损坏", sig))
        self.assertFalse(match_signature("BOM 缺行", sig))

    def test_match_is_case_insensitive(self):
        sig = {"designators": ["R8"], "keywords_any": ["Footprint"]}
        self.assertTrue(match_signature("r8 footprint 不一致", sig))

    def test_load_signatures_rejects_malformed_shapes(self):
        payloads = [
            [],
            {},
            {"case": "x", "injected": [], "known_real": {}},
            {"case": "x", "injected": {}, "known_real": None},
            {"case": "x", "injected": {"D01": {"keywords_any": []}}, "known_real": {}},
            {"case": "x", "injected": {"D01": {"keywords_any": ["ok", 123]}}, "known_real": {}},
            {"case": "x", "injected": {"D01": {"keywords_any": [""]}}, "known_real": {}},
            {
                "case": "x",
                "injected": {"D01": {"keywords_any": ["ok"], "designators": "R1"}},
                "known_real": {},
            },
            {
                "case": "x",
                "injected": {"D01": {"keywords_any": ["ok"], "designators": ["R1", 2]}},
                "known_real": {},
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, payload in enumerate(payloads):
                path = os.path.join(tmp, f"bad{idx}.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                with self.assertRaises(BaselineError):
                    load_signatures(path)

    def test_unreadable_signature_or_key_raises_baseline_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_sig = os.path.join(tmp, "bad-sig.json")
            with open(bad_sig, "w", encoding="utf-8") as f:
                f.write("{not json")
            with self.assertRaisesRegex(BaselineError, "签名文件不可读"):
                load_signatures(bad_sig)
            bad_key = os.path.join(tmp, "bad-key.json")
            with open(bad_key, "w", encoding="utf-8") as f:
                f.write("{not json")
            with self.assertRaisesRegex(BaselineError, "盲评 key 不可读"):
                score_manual_pack(tmp, SIG, key_path=bad_key)

    def test_prepare_manual_pack_missing_intent_fails_before_creating_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "case")
            os.makedirs(case)
            out_dir = os.path.join(tmp, "pack")
            with self.assertRaisesRegex(BaselineError, "设计意图文件不可读"):
                prepare_manual_pack(case, SIG, out_dir, work_dir=os.path.join(tmp, "work"))
            self.assertFalse(os.path.exists(out_dir))

    def test_prepare_manual_pack_refuses_non_empty_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "pack")
            vdir = os.path.join(out_dir, "V01")
            os.makedirs(vdir)
            sentinel = os.path.join(vdir, "findings.json")
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write('{"findings": [{"designator": "R8", "issue": "keep"}]}')
            with self.assertRaisesRegex(BaselineError, "已存在且非空"):
                prepare_manual_pack(
                    CASE1, SIG, out_dir, work_dir=os.path.join(tmp, "work")
                )
            with open(sentinel, encoding="utf-8") as f:
                self.assertIn("keep", f.read())
            file_target = os.path.join(tmp, "not-a-dir")
            with open(file_target, "w", encoding="utf-8") as f:
                f.write("x")
            with self.assertRaisesRegex(BaselineError, "不是目录"):
                prepare_manual_pack(
                    CASE1, SIG, file_target, work_dir=os.path.join(tmp, "work2")
                )

    def test_score_manual_pack_rejects_malformed_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            for idx, payload in enumerate((
                [], {}, {"L1": ""}, {"L1": 3},
                {"../outside": "D01"}, {"sub/V01": "D01"}, {"sub\\V01": "D01"}, {"..": "D01"},
            )):
                key_path = os.path.join(tmp, f"key{idx}.json")
                with open(key_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                with self.assertRaises(BaselineError):
                    score_manual_pack(tmp, SIG, key_path=key_path)

    def test_signatures_cover_every_injected_defect(self):
        sig = load_signatures(SIG)
        ids = {d.id for d in defects_for(CASE1) if d.id != "D00"}
        self.assertEqual(set(sig["injected"]), ids)

    def test_known_real_matches_engine_failures(self):
        """已知真实违反必须与引擎在原始案例上的 FAIL 集合一致。"""
        sig = load_signatures(SIG)
        report = run_case(CASE1)
        fails = {r.assertion_id for r in report.results if r.verdict == Verdict.FAIL}
        covered = set()
        for entry in sig["known_real"].values():
            covered |= set(entry.get("assertion_ids") or [])
        self.assertEqual(covered, fails)

    def test_injected_expected_assertions_are_consistent(self):
        sig = load_signatures(SIG)
        by_id = {d.id: d for d in defects_for(CASE1)}
        for did, entry in sig["injected"].items():
            self.assertEqual(
                sorted(entry.get("expected_assertions") or []),
                sorted(by_id[did].expected),
                f"{did} 的 expected_assertions 与注入器不一致",
            )


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.sig = load_signatures(SIG)

    def test_only_target_defect_counts_as_detected(self):
        findings = [
            {"designator": "R5", "issue": "阻值与意图不符", "evidence": "100Ω vs 220Ω"},
        ]
        score = score_findings(findings, self.sig, control=False, defect_id="D01")
        self.assertFalse(score["detected"])
        self.assertIn("K1", score["matched_known"])

    def test_target_defect_detected(self):
        findings = [
            {"designator": "R8", "issue": "阻值与意图不符", "evidence": "实际 1kΩ"},
        ]
        score = score_findings(findings, self.sig, control=False, defect_id="D01")
        self.assertTrue(score["detected"])

    def test_control_counts_unmatched_as_false_positive(self):
        findings = [
            {"designator": "R5", "issue": "阻值与意图不符", "evidence": "100Ω vs 220Ω"},
            {"designator": "D1", "issue": "LED 颜色与描述不符", "evidence": "无依据"},
        ]
        score = score_findings(findings, self.sig, control=True, defect_id="D00")
        self.assertEqual(score["false_positives"], 1)
        self.assertEqual(score["known_real_recall"], 1)

    def test_injected_variant_has_no_false_positive_number(self):
        findings = [{"designator": "D1", "issue": "可疑", "evidence": ""}]
        score = score_findings(findings, self.sig, control=False, defect_id="D01")
        self.assertIsNone(score["false_positives"])

    def test_matching_another_injected_signature_is_not_exempt(self):
        """回归锁：命中别的注入缺陷签名不得从「未覆盖报告」里豁免。

        一个变体只注入一种缺陷；对照组上更不该出现任何注入缺陷。
        早期版本把它排除在外，会把对照组的误报数低估（实测中 zeoapi 在对照组报了
        一条 VCC 供电路径问题，曾被 D03 的签名「豁免」掉）。

        注意：2026-12-05 新增 K5（VCC 无供电来源）后，那条 VCC 报告已能命中已知真实违反，
        不再是误报——所以这里改用一条**只命中 D03、不命中任何已知真实违反**的报告
        （U2 第 8 脚悬空；原始工程上 U2.8 实际接在 VCC 上，故在对照组属误报）。
        """
        findings = [
            {
                "designator": "U2",
                "issue": "U2 的 8 脚未接，处于悬空状态",
                "evidence": "网表 U2.8 无网络",
            }
        ]
        score = score_findings(findings, self.sig, control=True, defect_id="D00")
        self.assertIn("D03", score["matched_other_injected"])
        self.assertEqual(score["false_positives"], 1)
        self.assertEqual(len(score["unmatched"]), 1)

    def test_configured_control_id_drives_summary_and_validation(self):
        sig = {
            "case": "case3",
            "control": "E00",
            "injected": {"E01": {"keywords_any": ["坏"]}},
            "known_real": {},
        }
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "sig.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(sig, f)
            loaded = load_signatures(p)
            self.assertEqual(control_defect_id(loaded), "E00")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({**sig, "control": 123}, f)
            with self.assertRaises(BaselineError):
                load_signatures(p)
        records = [
            {
                "defect_id": "E00",
                "model_results": [
                    {"reviewer": "m", "score": {"false_positives": 2, "known_real_recall": 0}}
                ],
            },
            {
                "defect_id": "E01",
                "model_results": [{"reviewer": "m", "score": {"detected": True}}],
            },
        ]
        summary = summarize(records, loaded)
        slot = summary["per_model"]["m"]
        self.assertEqual(summary["injected_total"], 1)
        self.assertEqual(slot["control_false_positives"], 2)
        self.assertEqual(slot["detected"], ["E01"])
        self.assertEqual(slot["missed"], [])

    def test_manual_pack_uses_configured_control_id(self):
        sig = {
            "case": "case3",
            "control": "E00",
            "injected": {"E01": {"keywords_any": ["坏"]}},
            "known_real": {"K1": {"keywords_any": ["已知"]}},
        }
        with tempfile.TemporaryDirectory() as td:
            sig_path = os.path.join(td, "sig.json")
            with open(sig_path, "w", encoding="utf-8") as f:
                json.dump(sig, f)
            pack = os.path.join(td, "pack")
            vdir = os.path.join(pack, "V01")
            os.makedirs(vdir)
            with open(os.path.join(vdir, "findings.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {"findings": [{"designator": "R1", "issue": "已知问题", "evidence": ""}]},
                    f,
                    ensure_ascii=False,
                )
            key_path = os.path.join(td, "pack-key.json")
            with open(key_path, "w", encoding="utf-8") as f:
                json.dump({"V01": "E00"}, f)
            res = score_manual_pack(pack, sig_path, key_path=key_path)
        self.assertEqual(res["records"][0]["score"]["false_positives"], 0)
        slot = res["summary"]["per_model"]["manual"]
        self.assertEqual(slot["control_false_positives"], 0)
        self.assertEqual(slot["control_known_real_recall"], 1)
        self.assertEqual(slot["missed"], [])

    def test_vcc_supply_finding_is_known_real_not_false_positive(self):
        """K5 生效后，zeoapi 在对照组报的 VCC 供电路径问题应计为命中已知真实违反。"""
        findings = [
            {
                "designator": "VCC",
                "issue": "BAT 没有向 VCC 供电的路径，U1、U2 的 8 脚无法供电",
                "evidence": "网表 VCC 成员…",
            }
        ]
        score = score_findings(findings, self.sig, control=True, defect_id="D00")
        self.assertEqual(score["false_positives"], 0)
        self.assertEqual(len(score["unmatched"]), 0)


class RunBaselineTest(unittest.TestCase):
    """用假模型调用跑通编排：不得发起真实网络请求。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_call(self, messages, **kwargs):
        class R:
            content = '{"findings": [{"designator": "R8", "issue": "阻值与意图不符", "evidence": "1kΩ"}]}'
            elapsed_ms = 1
            usage = {}

        return R()

    def test_run_with_fake_model_and_source_case_untouched(self):
        import hashlib

        def tree_hash(root):
            h = hashlib.sha256()
            for base, _dirs, files in os.walk(root):
                for name in sorted(files):
                    p = os.path.join(base, name)
                    h.update(os.path.relpath(p, root).encode("utf-8"))
                    with open(p, "rb") as f:
                        h.update(f.read())
            return h.hexdigest()

        before = tree_hash(CASE1)
        study = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=self._fake_call,
            work_dir=os.path.join(self.tmp, "work"),
            keep=False,
        )
        after = tree_hash(CASE1)
        self.assertEqual(before, after)

        self.assertEqual(study["mode"], "real")
        self.assertEqual(study["prompt_fingerprint"], prompt_fingerprint())
        ids = {rec["defect_id"] for rec in study["variants"]}
        self.assertIn("D00", ids)
        self.assertIn("D01", ids)
        # 假模型对每个变体都报 R8 阻值问题：只有 D01 变体应判检出
        slot = study["summary"]["per_model"]["fake/fake-model"]
        self.assertEqual(slot["detected"], ["D01"])
        self.assertEqual(len(slot["missed"]), study["summary"]["injected_total"] - 1)

    def test_call_failure_is_recorded_not_fatal(self):
        def boom(messages, **kwargs):
            raise RuntimeError("模拟失败")

        study = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=boom,
            work_dir=os.path.join(self.tmp, "work2"),
        )
        self.assertEqual(study["real_model_calls"], 0)
        slot = study["summary"]["per_model"]["fake/fake-model"]
        self.assertTrue(slot["errors"])

    def test_malformed_response_object_is_recorded_not_fatal(self):
        def returns_none(messages, **kwargs):
            return None

        study = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=returns_none,
            work_dir=os.path.join(self.tmp, "work_malformed_1"),
        )
        slot = study["summary"]["per_model"]["fake/fake-model"]
        self.assertTrue(slot["errors"])
        self.assertEqual(study["real_model_calls"], len(study["variants"]))
        for rec in study["variants"]:
            entry = rec["model_results"][0]
            self.assertEqual(entry["raw_response"], "")
            self.assertEqual(entry["usage"], {})
            self.assertIn("解析失败", entry["error"])

        class Broken:
            @property
            def content(self):
                raise RuntimeError("bad payload")

        study2 = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=lambda messages, **kwargs: Broken(),
            work_dir=os.path.join(self.tmp, "work_malformed_2"),
        )
        slot2 = study2["summary"]["per_model"]["fake/fake-model"]
        self.assertTrue(slot2["errors"])
        self.assertIn("响应结构异常", study2["variants"][0]["model_results"][0]["error"])

    def test_report_declares_rules_and_boundaries(self):
        study = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=self._fake_call,
            work_dir=os.path.join(self.tmp, "work3"),
        )
        text = render_report(study)
        self.assertIn("误报只在对照组统计", text)
        self.assertIn("只跑一次", text)
        self.assertIn(study["prompt_fingerprint"], text)


class RescoreStudyMalformedTest(unittest.TestCase):
    def test_malformed_study_shapes_raise_baseline_error(self):
        from assertboard.baseline import rescore_study

        sig = load_signatures(SIG)
        for payload in ([], "oops", 123):
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(BaselineError, "顶层必须是 JSON 对象"):
                    rescore_study(payload, sig)
        with self.assertRaisesRegex(BaselineError, "variants 必须是列表"):
            rescore_study({"variants": {}}, sig)
        with self.assertRaisesRegex(BaselineError, "model_results 必须是列表"):
            rescore_study({"variants": [{"model_results": "oops"}]}, sig)
        with self.assertRaisesRegex(BaselineError, "findings 必须是对象列表"):
            rescore_study(
                {"variants": [{"defect_id": "D01", "model_results": [{"findings": ["oops"]}]}]},
                sig,
            )
        self.assertEqual(rescore_study({"variants": []}, sig)["rescored"], True)
        with self.assertRaisesRegex(BaselineError, "defect_id"):
            rescore_study({"variants": [{"model_results": []}]}, sig)
        with self.assertRaisesRegex(BaselineError, "defect_id"):
            rescore_study({"variants": [{"defect_id": "  ", "model_results": []}]}, sig)
        with self.assertRaisesRegex(BaselineError, "reviewer"):
            rescore_study(
                {"variants": [{"defect_id": "D00", "model_results": [{"reviewer": {"name": "x"}}]}]},
                sig,
            )
        with self.assertRaisesRegex(BaselineError, "score"):
            rescore_study(
                {"variants": [{"defect_id": "D00", "model_results": [{"score": "oops"}]}]},
                sig,
            )


class ManualPackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pack_labels_do_not_leak_defect_ids(self):
        out = os.path.join(self.tmp, "pack")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work")
        )
        self.assertTrue(info["labels"])
        for label in info["labels"]:
            self.assertRegex(label, r"^V\d\d$")
            vdir = os.path.join(out, label)
            with open(os.path.join(vdir, "digest.md"), encoding="utf-8") as f:
                digest = f.read()
            self.assertNotIn("D0", digest.split("\n")[0])
            with open(os.path.join(vdir, "findings.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"findings": []})
        # key 覆盖全部变体（含对照组），且**不在包内**
        self.assertIn("D00", info["key"].values())
        self.assertEqual(len(info["key"]), len(info["labels"]))
        self.assertFalse(os.path.exists(os.path.join(out, "key.json")))
        self.assertTrue(os.path.isfile(info["key_path"]))
        self.assertFalse(os.path.abspath(info["key_path"]).startswith(os.path.abspath(out) + os.sep))

    def test_score_manual_pack(self):
        out = os.path.join(self.tmp, "pack2")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work2")
        )
        # 找到 D01 对应的编号，填一条命中
        label = [k for k, v in info["key"].items() if v == "D01"][0]
        with open(os.path.join(out, label, "findings.json"), "w", encoding="utf-8") as f:
            json.dump(
                {"findings": [{"designator": "R8", "issue": "阻值不符", "evidence": "1kΩ"}]},
                f,
                ensure_ascii=False,
            )
        result = score_manual_pack(out, SIG)
        slot = result["summary"]["per_model"]["manual"]
        self.assertEqual(slot["detected"], ["D01"])

    def test_malformed_findings_file_is_recorded_not_fatal(self):
        out = os.path.join(self.tmp, "pack-bad-json")
        info = prepare_manual_pack(CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work-bad"))
        label = info["labels"][0]
        with open(os.path.join(out, label, "findings.json"), "w", encoding="utf-8") as f:
            f.write("{not-json")
        result = score_manual_pack(out, SIG)
        record = next(r for r in result["records"] if r["label"] == label)
        self.assertFalse(record["filled"])
        self.assertIn("解析失败", record["error"])
        self.assertIn(label, result["unfilled_labels"])
        self.assertTrue(result["incomplete"])

    def test_pack_ships_design_intent(self):
        """评审员必须拿到设计意图：单模型基线拿到的是「意图 + 摘要」，人工基线不能只给摘要。"""
        out = os.path.join(self.tmp, "pack3")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work3")
        )
        self.assertTrue(os.path.isfile(info["intent_path"]))
        with open(info["intent_path"], encoding="utf-8") as f:
            intent = f.read()
        with open(os.path.join(CASE1, "intent.md"), encoding="utf-8") as f:
            self.assertEqual(intent, f.read())
        # 每份摘要都要指向意图，且不得泄露编号对应的缺陷
        for label in info["labels"]:
            with open(os.path.join(out, label, "digest.md"), encoding="utf-8") as f:
                head = f.read().split("## 1.")[0]
            self.assertIn("intent.md", head)
            self.assertIn(label, head)

    def test_output_or_work_dir_overlapping_source_case_is_rejected(self):
        nested_out = os.path.join(CASE1, "_manual_pack_nested")
        with self.assertRaisesRegex(BaselineError, "不能与源案例目录重叠"):
            prepare_manual_pack(
                CASE1, SIG, nested_out, work_dir=os.path.join(self.tmp, "work6")
            )
        self.assertFalse(os.path.exists(nested_out))

        out = os.path.join(self.tmp, "pack6")
        nested_work = os.path.join(CASE1, "_manual_work_nested")
        with self.assertRaisesRegex(BaselineError, "不能与源案例目录重叠"):
            prepare_manual_pack(CASE1, SIG, out, work_dir=nested_work)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(nested_work))

    def test_pack_key_must_live_outside_pack_and_never_overwrite_existing(self):
        out = os.path.join(self.tmp, "pack7")
        with self.assertRaisesRegex(BaselineError, "盲评 key 必须放在盲评包目录之外"):
            prepare_manual_pack(
                CASE1,
                SIG,
                out,
                work_dir=os.path.join(self.tmp, "work7"),
                key_path=os.path.join(out, "key.json"),
            )
        self.assertFalse(os.path.exists(out))

        existing = os.path.join(self.tmp, "existing-key.json")
        with open(existing, "w", encoding="utf-8") as f:
            f.write("{}\n")
        with self.assertRaisesRegex(BaselineError, "拒绝覆盖"):
            prepare_manual_pack(
                CASE1,
                SIG,
                out,
                work_dir=os.path.join(self.tmp, "work7"),
                key_path=existing,
            )
        self.assertFalse(os.path.exists(out))
        with open(existing, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}\n")

    def test_blank_forms_are_reported_as_incomplete(self):
        """空白表单与「确实没发现问题」在文件里一样，必须标为未填写，防止提前出一个 0/13。"""
        out = os.path.join(self.tmp, "pack4")
        prepare_manual_pack(CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work4"))
        result = score_manual_pack(out, SIG)
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["forms_filled"], 0)
        self.assertEqual(len(result["unfilled_labels"]), result["forms_total"])

    def test_incomplete_flag_clears_when_every_form_is_filled(self):
        out = os.path.join(self.tmp, "pack5")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work5")
        )
        for label in info["labels"]:
            with open(os.path.join(out, label, "findings.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {"findings": [{"designator": "R8", "issue": "占位", "evidence": ""}]},
                    f,
                    ensure_ascii=False,
                )
        result = score_manual_pack(out, SIG)
        self.assertFalse(result["incomplete"])
        self.assertEqual(result["forms_filled"], result["forms_total"])
        self.assertEqual(result["unfilled_labels"], [])

    def test_empty_findings_requires_explicit_review_attestation(self):
        """确实没发现问题时须显式 reviewed=true 或填写 reviewer，空白模板不能算已填。"""
        out = os.path.join(self.tmp, "pack-clean")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work-clean")
        )
        labels = info["labels"]
        self.assertGreater(len(labels), 1)
        with open(os.path.join(out, labels[0], "findings.json"), "w", encoding="utf-8") as f:
            json.dump({"findings": [], "reviewed": True}, f, ensure_ascii=False)
        with open(os.path.join(out, labels[1], "findings.json"), "w", encoding="utf-8") as f:
            json.dump(
                {"findings": [], "reviewer": "张三", "minutes": 12.5}, f, ensure_ascii=False
            )
        result = score_manual_pack(out, SIG)
        recs = {r["label"]: r for r in result["records"]}
        self.assertTrue(recs[labels[0]]["filled"])
        self.assertEqual(recs[labels[0]]["score"]["n_findings"], 0)
        self.assertTrue(recs[labels[1]]["filled"])
        self.assertEqual(recs[labels[1]]["reviewer"], "张三")
        self.assertEqual(recs[labels[1]]["minutes"], 12.5)
        self.assertEqual(result["forms_filled"], 2)
        # 其余仍是空白模板，整体仍判未完成。
        self.assertTrue(result["incomplete"])

    def test_non_boolean_reviewed_or_blank_reviewer_does_not_count_as_filled(self):
        out = os.path.join(self.tmp, "pack-attest")
        info = prepare_manual_pack(
            CASE1, SIG, out, work_dir=os.path.join(self.tmp, "work-attest")
        )
        label = info["labels"][0]
        with open(os.path.join(out, label, "findings.json"), "w", encoding="utf-8") as f:
            json.dump(
                {"findings": [], "reviewed": "yes", "reviewer": "   "}, f, ensure_ascii=False
            )
        result = score_manual_pack(out, SIG)
        record = next(r for r in result["records"] if r["label"] == label)
        self.assertFalse(record["filled"])
        self.assertIn(label, result["unfilled_labels"])


class VariantDirSafetyTest(unittest.TestCase):
    def test_build_variant_digests_keeps_preexisting_external_dir_on_error(self):
        from assertboard.baseline import build_variant_digests

        with tempfile.TemporaryDirectory() as td:
            work = os.path.join(td, "work")
            os.makedirs(work)
            d = defects_for(CASE1)[0]
            dst = os.path.join(work, f"variant-{d.id}")
            os.makedirs(dst)
            sentinel = os.path.join(dst, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write("user data")
            rows = build_variant_digests(CASE1, work, keep=False, defects=[d])
            self.assertEqual(len(rows), 1)
            self.assertIn("拒绝覆盖非本工具生成的目录", rows[0].error)
            self.assertTrue(os.path.isfile(sentinel))


class FindOneReadErrorTest(unittest.TestCase):
    def test_unreadable_case_subdir_raises_baseline_error(self):
        from assertboard.baseline import _find_one

        with tempfile.TemporaryDirectory() as td:
            export_dir = os.path.join(td, "export")
            os.makedirs(export_dir)
            with patch("assertboard.baseline.os.listdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(BaselineError, "案例目录不可读"):
                    _find_one(td, "export", "-netlist.net")


if __name__ == "__main__":
    unittest.main()

