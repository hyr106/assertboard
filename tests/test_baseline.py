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
        self.assertEqual(text.count("## 4. PCB（"), 1, "PCB 解析失败时章节标题也必须只出现一次")
        self.assertIn("## 5. 生产文件", text)
        self.assertIn("未提供的数据", text)

    def test_digest_has_engineering_facts(self):
        d = build_digest(CASE1)
        for token in ("网表", "BOM", "贴片坐标", "PCB", "生产文件", "未提供的数据"):
            self.assertIn(token, d)

        # 批次 AO：正常 digest 字节长度保持台账一致、_safe_json 混合键/超大整数不抛穿、digest UTF-8 可编码
        import hashlib as _hash_ao
        from assertboard import baseline as _bl_ao
        from assertboard.evidence.pcb import load_pcb as _real_lp_ao
        self.assertIn("\n## 4. PCB（", d)
        # 批次 CF：PCB 解析成功分支曾多输出一遍章节标题（digest 里出现两个 "## 4. PCB（"）
        self.assertEqual(d.count("## 4. PCB（"), 1, "digest 中 PCB 章节标题必须只出现一次")
        _sj_ao = _bl_ao._safe_json({1: "a", "b": {chr(0xD800), 2}, "big": 10**5000})
        self.assertTrue(_sj_ao)
        _ = _sj_ao.encode("utf-8")
        _bad_ps_ao = type(
            "PS", (), {"lines": 1, "bad_head": 0, "bad_body": 0, "empty_body": {1: "a", "x": 10**5000}}
        )()
        _board_ao = _real_lp_ao(_bl_ao._pcb_path(CASE1))
        _board_ao.parse_stats = _bad_ps_ao
        _board_ao.rules = {"R": {"v": "x" + chr(0xD800)}, "M": 10**5000}
        with patch("assertboard.baseline.load_pcb", return_value=_board_ao):
            _d_ao = build_digest(CASE1)
        _ = _d_ao.encode("utf-8")
        self.assertIn("<unserializable>", _d_ao)
        self.assertEqual(_bl_ao.digest_fingerprint("abc"), _hash_ao.sha256(b"abc").hexdigest())
        self.assertEqual(len(_bl_ao.digest_fingerprint(None)), 64)
        _bmsg_ao = _bl_ao.build_messages(123, None)
        self.assertEqual(len(_bmsg_ao), 2)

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

        # 批次 X：单模型自查基线 parse_findings 同样剥离 <think> 思维链（含思维链内假代码围栏）
        bl_think_x = (
            '<think>推理草稿：{"findings": [{"designator": "R99", "issue": "草稿假缺陷"}]}\n'
            '```json\n{"findings": [{"designator": "R88", "issue": "围栏草稿"}]}\n```</think>\n'
            '```json\n{"findings": [{"designator": "R8", "issue": "真实问题", "evidence": "实测"}]}\n```'
        )
        got_bl_x = parse_findings(bl_think_x)
        self.assertEqual(len(got_bl_x), 1)
        self.assertEqual(got_bl_x[0]["designator"], "R8")
        self.assertEqual(got_bl_x[0]["issue"], "真实问题")
        bare_arr_think_x = '<think>想 {"designator":"X"}</think>\n[{"designator":"C1","issue":"漏贴"}]'
        self.assertEqual(parse_findings(bare_arr_think_x)[0]["designator"], "C1")
        inline_fence_bl_x = parse_findings('结论：```json\n{"findings": [{"issue":"同行围栏"}]}\n```')
        self.assertEqual(inline_fence_bl_x[0]["issue"], "同行围栏")
        for bad_think_bl in (
            '<think>未闭合 {"findings":[{"issue":"草稿"}]}',
            '<think>思考完但没输出数组</think>',
        ):
            with self.subTest(bad_think_bl=bad_think_bl):
                with self.assertRaises(BaselineParseError):
                    parse_findings(bad_think_bl)

        # 批次 AO：parse_findings 返回字段清除孤立代理且可 UTF-8 编码
        _pf_ao = parse_findings(r'[{"designator":"R1\ud800","issue":"短路\ud800","evidence":"1V"}]')
        for _v_ao in _pf_ao[0].values():
            _ = _v_ao.encode("utf-8")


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

        # 批次 U：预算硬上限（max_calls 含重试计入发起次数）+ 断点续跑复用 + 增量检查点回调
        run1_calls = []

        def counting_call(messages, **kw):
            run1_calls.append((kw["provider"], kw["model"]))
            return self._fake_call(messages, **kw)

        s_budget = run_single_model_baseline(
            CASE1,
            SIG,
            [("m1", "a"), ("m2", "b")],
            call=counting_call,
            work_dir=os.path.join(self.tmp, "work_budget"),
            max_calls=5,
        )
        self.assertEqual(len(run1_calls), 5)
        self.assertEqual(s_budget["call_attempts"], 5)
        self.assertEqual(s_budget["call_budget"]["used"], 5)
        total_slots_1 = sum(
            len(r["model_results"]) for r in s_budget["variants"] if not r["error"]
        )
        ok_slots_1 = 0
        skipped_1 = 0
        for r in s_budget["variants"]:
            for mr in r["model_results"]:
                if mr.get("skipped_reason") == "budget_exhausted":
                    self.assertEqual(mr.get("attempts"), 0)
                    self.assertFalse(mr.get("error"))
                    skipped_1 += 1
                elif not mr.get("error"):
                    ok_slots_1 += 1
                    self.assertEqual(mr.get("attempts"), 1)
        self.assertEqual(ok_slots_1, 5)
        self.assertEqual(total_slots_1 - ok_slots_1, skipped_1)
        json.dumps(s_budget, allow_nan=False)
        # 未成功评估项与漏检列表严格区分、互不重叠
        for mslot in s_budget["summary"]["per_model"].values():
            self.assertFalse(set(mslot["missed"]) & set(mslot["not_evaluated"]))
            self.assertFalse(set(mslot["detected"]) & set(mslot["not_evaluated"]))
            self.assertEqual(
                len(mslot["detected"]) + len(mslot["missed"]) + mslot["not_evaluated_count"],
                mslot["accounted_total"],
            )

        run2_calls = []

        def counting_call2(messages, **kw):
            run2_calls.append((kw["provider"], kw["model"]))
            return self._fake_call(messages, **kw)

        s_resumed = run_single_model_baseline(
            CASE1,
            SIG,
            [("m1", "a"), ("m2", "b")],
            call=counting_call2,
            work_dir=os.path.join(self.tmp, "work_resume"),
            resume_from=s_budget,
        )
        self.assertEqual(len(run2_calls), total_slots_1 - ok_slots_1)
        self.assertEqual(s_resumed["real_model_calls"], len(run2_calls))
        reused_n = 0
        for r in s_resumed["variants"]:
            for mr in r["model_results"]:
                if mr.get("reused"):
                    reused_n += 1
                    self.assertEqual(mr.get("attempts"), 0)
                else:
                    self.assertEqual(mr.get("attempts"), 1)
        self.assertEqual(reused_n, ok_slots_1)
        self.assertEqual(s_resumed["resume"]["reused"], ok_slots_1)
        self.assertEqual(s_resumed["summary"]["per_model"]["m1/a"]["detected"], ["D01"])

        # digest 漂移的槽位不得复用，必须重新调用
        tampered = json.loads(json.dumps(s_resumed))
        tampered_target_did = None
        for r in tampered["variants"]:
            if r["model_results"]:
                r["model_results"][0]["digest_sha256"] = "tampered-digest-sha"
                tampered_target_did = r["defect_id"]
                break
        run3_calls = []

        def counting_call3(messages, **kw):
            run3_calls.append((kw["provider"], kw["model"]))
            return self._fake_call(messages, **kw)

        s_r3 = run_single_model_baseline(
            CASE1,
            SIG,
            [("m1", "a"), ("m2", "b")],
            call=counting_call3,
            work_dir=os.path.join(self.tmp, "work_resume_drift"),
            resume_from=tampered,
        )
        self.assertEqual(len(run3_calls), 1)
        for r in s_r3["variants"]:
            for mr in r["model_results"]:
                self.assertEqual(bool(mr.get("reused")), r["defect_id"] != tampered_target_did or mr["reviewer"] != "m1/a")

        # 提示词指纹不一致时拒绝续跑（且在任何模型调用前报错）
        bad_fp = json.loads(json.dumps(s_resumed))
        bad_fp["prompt_fingerprint"] = "0" * 64
        with self.assertRaises(BaselineError):
            run_single_model_baseline(
                CASE1,
                SIG,
                [("m1", "a")],
                call=self._fake_call,
                work_dir=os.path.join(self.tmp, "work_resume_badfp"),
                resume_from=bad_fp,
            )

        # on_update 每完成一个变体回调一次；检查点写盘异常包装为 BaselineError
        progress_counts = []

        def _on_upd(snap):
            progress_counts.append(len(snap["variants"]))

        s_cb = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=self._fake_call,
            work_dir=os.path.join(self.tmp, "work_cb"),
            on_update=_on_upd,
        )
        self.assertEqual(progress_counts, list(range(1, len(s_cb["variants"]) + 1)))

        def _bad_disk(snap):
            raise OSError("模拟磁盘写满")

        with self.assertRaises(BaselineError):
            run_single_model_baseline(
                CASE1,
                SIG,
                [("fake", "fake-model")],
                call=self._fake_call,
                work_dir=os.path.join(self.tmp, "work_cb_err"),
                on_update=_bad_disk,
            )

        # 批次 AE：续跑脏字段清洗（None 不变 "None"、负/超位 elapsed_ms 置 None）且 Path 路径参数可用
        from pathlib import Path as _PathAE

        mut_ae = json.loads(json.dumps(s_resumed))
        target_did_ae = None
        target_rv_ae = None
        for vr in mut_ae["variants"]:
            if vr.get("model_results"):
                mr0 = vr["model_results"][0]
                if not mr0.get("error") and not mr0.get("skipped_reason"):
                    target_did_ae = vr["defect_id"]
                    target_rv_ae = mr0["reviewer"]
                    mr0["findings"] = [{"designator": None, "issue": None, "evidence": None}]
                    mr0["elapsed_ms"] = -7
                    break
        self.assertIsNotNone(target_did_ae)

        def _ae_should_not_call_for_mut(messages, _did=target_did_ae, _rv=target_rv_ae, **kw):
            # 修改后的槽位仍可复用（findings 是列表且无 error/skipped），因此只复用不该再调对应模型
            return self._fake_call(messages, **kw)

        s_hy = run_single_model_baseline(
            _PathAE(CASE1),
            _PathAE(SIG),
            [("m1", "a"), ("m2", "b")],
            call=_ae_should_not_call_for_mut,
            work_dir=_PathAE(self.tmp) / "work_ae_resume_hygiene",
            resume_from=mut_ae,
        )
        hy_entry = next(
            mr
            for vr in s_hy["variants"]
            if vr["defect_id"] == target_did_ae
            for mr in vr["model_results"]
            if mr["reviewer"] == target_rv_ae
        )
        self.assertTrue(hy_entry.get("reused"))
        self.assertEqual(hy_entry["findings"], [{"designator": "", "issue": "", "evidence": ""}])
        self.assertIsNone(hy_entry["elapsed_ms"])
        json.dumps(s_hy, ensure_ascii=False, allow_nan=False)

        # 复用条目携带超 4300 位 elapsed_ms 时清洗为 None，落盘 allow_nan=False 不炸
        mut_huge = json.loads(json.dumps(s_resumed))
        for vr in mut_huge["variants"]:
            for mr in vr["model_results"]:
                mr["elapsed_ms"] = 10 ** 5000
        s_huge_re = run_single_model_baseline(
            CASE1,
            SIG,
            [("m1", "a")],
            call=self._fake_call,
            work_dir=os.path.join(self.tmp, "work_ae_huge_re_ms"),
            resume_from=mut_huge,
        )
        for vr in s_huge_re["variants"]:
            for mr in vr["model_results"]:
                if mr.get("reused"):
                    self.assertIsNone(mr["elapsed_ms"])
        json.dumps(s_huge_re, ensure_ascii=False, allow_nan=False)

        # 新调用响应携带超 4300 位 elapsed_ms 时同样清洗为 None 而非污染归档
        def _huge_ms_call(messages, **kw):
            return type(
                "HugeMsResAE",
                (),
                {
                    "content": json.dumps(
                        {"findings": [{"designator": "R1", "issue": "x", "evidence": "y"}]}
                    ),
                    "elapsed_ms": 10 ** 5000,
                    "usage": {"total_tokens": 1},
                },
            )()

        s_hms = run_single_model_baseline(
            CASE1,
            SIG,
            [("huge", "m")],
            call=_huge_ms_call,
            work_dir=os.path.join(self.tmp, "work_ae_fresh_huge_ms"),
        )
        self.assertTrue(all(
            mr["elapsed_ms"] is None
            for vr in s_hms["variants"]
            for mr in vr["model_results"]
            if not vr.get("error") and not mr.get("skipped_reason")
        ))
        json.dumps(s_hms, ensure_ascii=False, allow_nan=False)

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

        # 批次 U：异常文本密钥脱敏（网关 401 回显 Bearer/sk 不得落盘明文）
        secret_raw = "sk-abcdef1234567890abcdef1234567890"

        def leak_exc(messages, **kwargs):
            raise RuntimeError(f"401 invalid api key: Authorization: Bearer {secret_raw}")

        s_leak = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=leak_exc,
            work_dir=os.path.join(self.tmp, "work_leak"),
        )
        err_text = s_leak["variants"][0]["model_results"][0]["error"]
        self.assertNotIn(secret_raw, err_text)
        self.assertNotIn(secret_raw, json.dumps(s_leak, ensure_ascii=False))
        self.assertIn("***REDACTED***", err_text)

        # 非法 / 重复 models 与非法预算参数在入口拒绝，绝不发起任何 call
        never_calls = []

        def never_call(messages, **kwargs):
            never_calls.append(1)
            return self._fake_call(messages, **kwargs)

        for bad_models in (
            [],
            ["fake/m"],
            [("fake",)],
            [("fake", "m"), ("fake", "m")],
            [("  ", "m")],
            [(123, "m")],
            None,
        ):
            with self.subTest(models=bad_models):
                with self.assertRaises(BaselineError):
                    run_single_model_baseline(
                        CASE1,
                        SIG,
                        bad_models,
                        call=never_call,
                        work_dir=os.path.join(self.tmp, "work_bad_models"),
                    )
        for bad_kw in (
            {"max_calls": -1},
            {"max_calls": True},
            {"retries": -1},
            {"retries": 11},
            {"retries": 1.5},
            {"retry_delay": -0.5},
            {"timeout": 0},
            {"max_tokens": 0},
        ):
            with self.subTest(kw=bad_kw):
                with self.assertRaises(BaselineError):
                    run_single_model_baseline(
                        CASE1,
                        SIG,
                        [("fake", "m")],
                        call=never_call,
                        work_dir=os.path.join(self.tmp, "work_bad_kw"),
                        **bad_kw,
                    )
        for bad_kw2 in (
            {"timeout": float("nan")},
            {"timeout": float("inf")},
            {"timeout": float("-inf")},
            {"timeout": 10 ** 400},
            {"retry_delay": 10 ** 400},
            {"retry_delay": float("inf")},
            {"intent_file": 123},
            {"intent_file": "   "},
        ):
            with self.subTest(bad_kw2_keys=sorted(bad_kw2), types=[type(v).__name__ for v in bad_kw2.values()]):
                with self.assertRaises(BaselineError):
                    run_single_model_baseline(
                        CASE1,
                        SIG,
                        [("fake", "m")],
                        call=never_call,
                        work_dir=os.path.join(self.tmp, "work_bad_kw2"),
                        **bad_kw2,
                    )
        for bad_sc, bad_sig in (
            (0, SIG), (None, SIG), ("   ", SIG), (["x"], SIG),
            (CASE1, 0), (CASE1, None), (CASE1, "  "),
        ):
            with self.subTest(pos=(type(bad_sc).__name__, type(bad_sig).__name__)):
                with self.assertRaises(BaselineError):
                    run_single_model_baseline(
                        bad_sc,
                        bad_sig,
                        [("fake", "m")],
                        call=never_call,
                        work_dir=os.path.join(self.tmp, "work_bad_paths"),
                    )
        for bad_wd in (0, None, "   ", ["x"]):
            with self.assertRaises(BaselineError):
                run_single_model_baseline(
                    CASE1, SIG, [("fake", "m")], call=never_call, work_dir=bad_wd,
                )
        # work_dir 指向已存在普通文件时抛 BaselineError 而非裸 FileExistsError
        wf_file = os.path.join(self.tmp, "ae_regular_file")
        with open(wf_file, "w", encoding="utf-8") as f:
            f.write("occupied")
        with self.assertRaises(BaselineError):
            run_single_model_baseline(
                CASE1, SIG, [("fake", "m")], call=never_call, work_dir=wf_file,
            )
        self.assertEqual(never_calls, [])

        # 批次 AE：异常对象 __str__ 损坏时记录脱敏占位错误且按 retries 记账，不击穿基线整批
        class _BadStrExcBase(Exception):
            def __str__(self):
                raise RuntimeError("bad __str__")

        def _call_bad_str(messages, **kw):
            raise _BadStrExcBase()

        s_bstr = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "m")],
            call=_call_bad_str,
            work_dir=os.path.join(self.tmp, "work_bad_str"),
            retries=1,
            retry_delay=0.0,
        )
        mr_bstr = s_bstr["variants"][0]["model_results"][0]
        self.assertIn("_BadStrExcBase", mr_bstr["error"])
        self.assertIn("<unprintable>", mr_bstr["error"])
        self.assertGreaterEqual(mr_bstr["attempts"], 1)
        json.dumps(s_bstr, ensure_ascii=False, allow_nan=False)

        # 批次 U：401 鉴权熔断与 402 欠费配额熔断按模型隔离，且不可重试错误绝不因 retries 放大
        fatal_calls = {"badkey": 0, "nobal": 0, "good": 0}

        def breaker_fake(messages, **kw):
            prov = kw["provider"]
            fatal_calls[prov] += 1
            if prov == "badkey":
                raise RuntimeError("HTTP 401 invalid_api_key")
            if prov == "nobal":
                raise RuntimeError("HTTP 402 insufficient_balance")
            return self._fake_call(messages, **kw)

        s_brk = run_single_model_baseline(
            CASE1,
            SIG,
            [("badkey", "m"), ("nobal", "m"), ("good", "m")],
            call=breaker_fake,
            work_dir=os.path.join(self.tmp, "work_breaker"),
            retries=3,
            retry_delay=0.0,
        )
        self.assertEqual(fatal_calls, {"badkey": 1, "nobal": 1, "good": len(s_brk["variants"])})
        self.assertTrue(s_brk["request_circuit_breaker"]["triggered"])
        self.assertTrue(s_brk["quota_circuit_breaker"]["triggered"])
        seen_first = {"badkey/m": False, "nobal/m": False}
        for r in s_brk["variants"]:
            by_r = {mr["reviewer"]: mr for mr in r["model_results"]}
            self.assertFalse(by_r["good/m"].get("error"))
            self.assertFalse(by_r["good/m"].get("skipped_reason"))
            for rname, skip_kind in (("badkey/m", "request_fatal"), ("nobal/m", "quota_exhausted")):
                mr = by_r[rname]
                if not seen_first[rname]:
                    seen_first[rname] = True
                    self.assertTrue(mr.get("error"))
                    self.assertEqual(mr.get("attempts"), 1)
                else:
                    self.assertEqual(mr.get("skipped_reason"), skip_kind)
                    self.assertEqual(mr.get("attempts"), 0)
                    self.assertFalse(mr.get("error"))

        # 429 可重试 + Retry-After 解析：第一次 429 后第二次成功，attempts=2 且 real_model_calls 只计成功返回
        flaky_calls = []

        def flaky(messages, **kw):
            flaky_calls.append(1)
            if len(flaky_calls) == 1:
                raise RuntimeError("HTTP 429 Too Many Requests Retry-After: 0")
            return self._fake_call(messages, **kw)

        s_flaky = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "m")],
            call=flaky,
            work_dir=os.path.join(self.tmp, "work_flaky"),
            retries=2,
            retry_delay=0.0,
        )
        self.assertEqual(s_flaky["variants"][0]["model_results"][0]["attempts"], 2)
        self.assertFalse(s_flaky["variants"][0]["model_results"][0].get("error"))
        self.assertEqual(len(flaky_calls), len(s_flaky["variants"]) + 1)
        self.assertEqual(s_flaky["real_model_calls"], len(s_flaky["variants"]))
        self.assertEqual(s_flaky["call_attempts"], len(s_flaky["variants"]) + 1)

        # 预算在重试过程中耗尽也不得超额发起 call
        always503_calls = []

        def always503(messages, **kw):
            always503_calls.append(1)
            raise RuntimeError("HTTP 503 Service Unavailable")

        s_503 = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "m")],
            call=always503,
            work_dir=os.path.join(self.tmp, "work_503"),
            retries=5,
            retry_delay=0.0,
            max_calls=2,
        )
        self.assertEqual(len(always503_calls), 2)
        self.assertEqual(s_503["variants"][0]["model_results"][0]["attempts"], 2)
        self.assertEqual(
            s_503["variants"][1]["model_results"][0].get("skipped_reason"),
            "budget_exhausted",
        )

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

        # 批次 U：usage 中 NaN/Infinity 被清洗，归档可直接 allow_nan=False 序列化
        class WeirdUsage:
            content = '{"findings": []}'
            elapsed_ms = -3
            usage = {"total_tokens": 12, "bad": float("nan"), "inf": float("inf"), "nested": {"ok": 3}}

        s_wu = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=lambda messages, **kw: WeirdUsage(),
            work_dir=os.path.join(self.tmp, "work_wu"),
        )
        self.assertEqual(
            s_wu["variants"][0]["model_results"][0]["usage"],
            {"total_tokens": 12, "nested": {"ok": 3}},
        )
        self.assertIsNone(s_wu["variants"][0]["model_results"][0]["elapsed_ms"])
        json.dumps(s_wu, allow_nan=False)

        # summarize 对重复 model_results 幂等去重，detected 不会翻倍导致检出率 >1
        dup_summary = summarize(
            [
                {
                    "defect_id": "D01",
                    "model_results": [
                        {"reviewer": "m", "score": {"detected": True}},
                        {"reviewer": "m", "score": {"detected": True}},
                    ],
                },
                {
                    "defect_id": "D01",
                    "model_results": [{"reviewer": "m", "score": {"detected": False}}],
                },
            ],
            self.sig if hasattr(self, "sig") else load_signatures(SIG),
        )
        dslot = dup_summary["per_model"]["m"]
        self.assertEqual(dslot["detected"], ["D01"])
        self.assertEqual(dslot["missed"], [])
        self.assertNotIn("D01", dslot["not_evaluated"])
        self.assertLessEqual(dslot["detection_rate"], 1.0)

        # Windows BOM 兼容：带 BOM 的签名文件与 intent.md 均可正常读取
        sig_bom_path = os.path.join(self.tmp, "sig_bom.json")
        with open(sig_bom_path, "w", encoding="utf-8-sig") as f:
            json.dump(load_signatures(SIG), f, ensure_ascii=False)
        self.assertEqual(load_signatures(sig_bom_path)["case"], load_signatures(SIG)["case"])
        intent_bom_path = os.path.join(self.tmp, "intent_bom.md")
        with open(intent_bom_path, "w", encoding="utf-8-sig") as f:
            f.write("# 设计意图\n阻值匹配。\n")
        s_bom = run_single_model_baseline(
            CASE1,
            SIG,
            [("fake", "fake-model")],
            call=self._fake_call,
            work_dir=os.path.join(self.tmp, "work_bom"),
            intent_file=intent_bom_path,
        )
        self.assertIn("D01", s_bom["summary"]["per_model"]["fake/fake-model"]["detected"])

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

        # Markdown 表格注入防护：缺陷名称/位号含竖线与换行不得撑破表格
        ugly = json.loads(json.dumps(study))
        ugly["variants"][0]["name"] = "异常|名称\n第二行"
        text_ugly = render_report(ugly)
        self.assertIn("异常\\|名称 第二行", text_ugly)
        self.assertNotIn("异常|名称\n第二行", text_ugly)

        # CLI（tools/exp_baseline_single_model.py）离线端到端：参数/路径防呆、预算 partial 落盘、--resume 续跑、--rescore
        import contextlib
        import io
        import types as _types

        tools_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import exp_baseline_single_model as exp_cli

        cli_root = os.path.join(self.tmp, "cli_base")
        os.makedirs(cli_root, exist_ok=True)

        def run_cli(argv, chat_fn=None):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                if chat_fn is not None:
                    with patch.object(exp_cli, "chat", side_effect=chat_fn):
                        return exp_cli.main(argv)
                return exp_cli.main(argv)

        # 参数与路径防呆（不发起任何模型调用、不污染源案例）
        self.assertEqual(run_cli(["--model", "badfmt", "--out", os.path.join(cli_root, "o1"), "--work", os.path.join(cli_root, "w1")]), 2)
        self.assertEqual(run_cli(["--model", "fake/m", "--model", "fake/m", "--out", os.path.join(cli_root, "o2"), "--work", os.path.join(cli_root, "w2")]), 2)
        self.assertEqual(run_cli(["--model", "fake/m", "--max-calls", "-1", "--out", os.path.join(cli_root, "o3"), "--work", os.path.join(cli_root, "w3")]), 2)
        bad_work_in_case = os.path.join(CASE1, "tmp-should-never-exist-baseline-work")
        self.assertEqual(run_cli(["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--work", bad_work_in_case, "--out", os.path.join(cli_root, "o4")]), 2)
        self.assertFalse(os.path.exists(bad_work_in_case))
        self.assertEqual(run_cli(["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--resume", "--out", os.path.join(cli_root, "o_empty"), "--work", os.path.join(cli_root, "w5")]), 2)
        self.assertEqual(run_cli(["--rescore", "--case", CASE1, "--signatures", SIG, "--out", os.path.join(cli_root, "o_empty2"), "--work", os.path.join(cli_root, "w6")]), 2)
        self.assertEqual(run_cli([]), 2)

        cli_out = os.path.join(cli_root, "out")
        cli_work = os.path.join(cli_root, "work")
        cli_calls = []

        def cli_fake_chat(messages, **kw):
            cli_calls.append(1)
            return _types.SimpleNamespace(
                content='{"findings": [{"designator": "R8", "issue": "阻值与意图不符", "evidence": "1kΩ"}]}',
                elapsed_ms=7,
                usage={"total_tokens": 5},
            )

        # 第一轮预算=2：返回 1，只写 result.partial.json 与 raw/，不污染正式 result.json/report.md
        rc1 = run_cli(
            ["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--out", cli_out, "--work", cli_work, "--max-calls", "2"],
            cli_fake_chat,
        )
        self.assertEqual(rc1, 1)
        self.assertEqual(len(cli_calls), 2)
        self.assertTrue(os.path.isfile(os.path.join(cli_out, "result.partial.json")))
        self.assertFalse(os.path.exists(os.path.join(cli_out, "result.json")))
        self.assertFalse(os.path.exists(os.path.join(cli_out, "report.md")))
        raw_files = [f for f in os.listdir(os.path.join(cli_out, "raw")) if f.endswith(".json")]
        self.assertEqual(len(raw_files), 2)
        with open(os.path.join(cli_out, "result.partial.json"), encoding="utf-8") as f:
            part_doc = json.loads(f.read())
        self.assertFalse(any("raw_response" in mr for r in part_doc["variants"] for mr in r["model_results"]))

        # 第二轮 --resume：复用前 2 个成功槽位（不再调 chat），补跑剩余槽位，清理 partial，返回 0
        cli_calls.clear()
        rc2 = run_cli(
            ["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--out", cli_out, "--work", cli_work, "--resume"],
            cli_fake_chat,
        )
        self.assertEqual(rc2, 0)
        self.assertFalse(os.path.exists(os.path.join(cli_out, "result.partial.json")))
        self.assertTrue(os.path.isfile(os.path.join(cli_out, "result.json")))
        self.assertTrue(os.path.isfile(os.path.join(cli_out, "report.md")))
        with open(os.path.join(cli_out, "result.json"), encoding="utf-8") as f:
            final_doc = json.loads(f.read())
        n_variants_cli = len(final_doc["variants"])
        self.assertEqual(len(cli_calls), n_variants_cli - 2)
        reused_in_final = sum(
            1 for r in final_doc["variants"] for mr in r["model_results"] if mr.get("reused")
        )
        self.assertEqual(reused_in_final, 2)

        # 第三轮 --rescore：不调用模型、不破坏 raw/ 原始响应文件
        with open(os.path.join(cli_out, "raw", raw_files[0]), encoding="utf-8") as f:
            raw_before = f.read()
        rc3 = run_cli(
            ["--rescore", "--case", CASE1, "--signatures", SIG, "--out", cli_out, "--work", cli_work],
            lambda messages, **kw: (_ for _ in ()).throw(AssertionError("rescore 不得调用模型")),
        )
        self.assertEqual(rc3, 0)
        with open(os.path.join(cli_out, "result.json"), encoding="utf-8") as f:
            rs_doc = json.loads(f.read())
        self.assertTrue(rs_doc.get("rescored"))
        with open(os.path.join(cli_out, "raw", raw_files[0]), encoding="utf-8") as f:
            self.assertEqual(f.read(), raw_before)

        # 批次 AF：_safe_stem 长名截断有界且稳定；净化后同 stem 的 reviewer 不互相覆盖 raw 文件
        af_long_a = "m" * 300
        af_long_b = "m" * 299 + "x"
        self.assertLessEqual(len(exp_cli._safe_stem(af_long_a)), 64)
        self.assertNotEqual(exp_cli._safe_stem(af_long_a), exp_cli._safe_stem(af_long_b))

        af_coll_out = os.path.join(cli_root, "collide_out")
        af_coll_raw = os.path.join(af_coll_out, "raw")
        os.makedirs(af_coll_out, exist_ok=True)
        af_study1 = {"variants": [{"defect_id": "D1", "model_results": [{"reviewer": "a/b_c", "raw_response": "RAW-FROM-A"}]}]}
        af_study2 = {"variants": [{"defect_id": "D1", "model_results": [{"reviewer": "a_b/c", "raw_response": "RAW-FROM-B"}]}]}
        exp_cli._persist_study(af_study1, out_dir=af_coll_out, raw_dir=af_coll_raw, partial=True)
        exp_cli._persist_study(af_study2, out_dir=af_coll_out, raw_dir=af_coll_raw, partial=True)
        af_coll_files = sorted(f for f in os.listdir(af_coll_raw) if f.endswith(".json"))
        self.assertEqual(len(af_coll_files), 2)
        af_raw_texts = []
        for fn in af_coll_files:
            with open(os.path.join(af_coll_raw, fn), encoding="utf-8") as f:
                af_raw_texts.append(json.loads(f.read())["raw_response"])
        self.assertEqual(sorted(af_raw_texts), ["RAW-FROM-A", "RAW-FROM-B"])

        # 批次 AF：损坏的 result.partial.json 在存在正式 result.json 时回退续跑，不直接崩；两者皆坏则清晰报错退出 2
        af_partial_path = os.path.join(cli_out, "result.partial.json")
        with open(af_partial_path, "w", encoding="utf-8") as f:
            f.write("{broken partial")
        af_calls_before = len(cli_calls)
        af_rc_resume = run_cli(
            ["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--out", cli_out, "--work", cli_work, "--resume"],
            cli_fake_chat,
        )
        self.assertEqual(af_rc_resume, 0)
        self.assertEqual(len(cli_calls), af_calls_before)
        self.assertFalse(os.path.exists(af_partial_path))

        af_bad_only = os.path.join(cli_root, "bad_partial_only")
        os.makedirs(af_bad_only, exist_ok=True)
        with open(os.path.join(af_bad_only, "result.partial.json"), "w", encoding="utf-8") as f:
            f.write('["not-a-dict"]')
        af_err_only = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(af_err_only):
            af_rc_bad = exp_cli.main(
                ["--model", "fake/m", "--case", CASE1, "--signatures", SIG, "--out", af_bad_only,
                 "--work", os.path.join(cli_root, "bad_partial_work"), "--resume"]
            )
        self.assertEqual(af_rc_bad, 2)
        self.assertIn("错误", af_err_only.getvalue())
        self.assertNotIn("Traceback", af_err_only.getvalue())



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


class BaselineDuplicateKeyGuardTest(unittest.TestCase):
    def test_parse_findings_and_load_signatures_reject_duplicate_json_keys(self):
        with self.assertRaisesRegex(BaselineParseError, "重复字段"):
            parse_findings('{"findings":[{"issue":"a","issue":"b"}]}')

        with tempfile.TemporaryDirectory() as td:
            sig_path = os.path.join(td, "dup_sig.json")
            with open(sig_path, "w", encoding="utf-8") as f:
                f.write('{"case":"c1","injected":{},"injected":{},"known_real":{}}')
            with self.assertRaisesRegex(BaselineError, "重复字段"):
                load_signatures(sig_path)


if __name__ == "__main__":
    unittest.main()

