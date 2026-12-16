"""crosscheck 改进②③的测试：提示词版本标识 + 理由与结论矛盾标记。

两项都由**真实交叉验证运行**（docs/crosscheck-runs/）暴露：

② 提示词语义歧义
   案例 3 的 C2-3 上，3/4 模型答 PASS，理由却都在说"引擎判为不可判定是对的"——
   它们回答的是"引擎判得对不对"，我要的是"断言本身是否成立"。
   v1 提示词写"复核一条断言的判定是否成立"，v2 明确 verdict 是自己的结论，
   并加了 PROMPT_VERSION 与指纹写进运行记录。

③ 理由与结论自相矛盾
   案例 1 的 B1-19 上，deepseek-flash 的理由写"支持违反结论"却填 PASS。
   parse_review 只校验 verdict 取值与 reason 非空，发现不了这类矛盾。

测试立场
--------
- 矛盾检测必须同时有"命中"和"不误报"用例：只测命中等于把误报当不存在
- 命中只升级人工复核，**不得**改变引擎判定，也**不得**把复核记为失败
- 否定语境（"未发现违反"）不得误报——否则每个正常 PASS 都会被升级
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Result, Verdict  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    ESCALATED_OUTCOMES,
    OUTCOME_CONSENSUS,
    OUTCOME_DISPUTED,
    OUTCOME_SUSPECT,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    ReviewOutcome,
    Reviewer,
    build_messages,
    detect_reason_conflict,
    parse_review,
    prompt_fingerprint,
    render_report,
    review_one,
    summarize_item,
)

R1 = Reviewer("deepseek", "deepseek-flash")
R2 = Reviewer("zeoapi", "gpt-6.2-astra")


def make_result(verdict: Verdict = Verdict.FAIL) -> Result:
    return Result(
        "T-1",
        "component_value",
        "R5 设计意图为 220Ω",
        verdict,
        evidence="网表 otherProperty['Value'] = '100Ω'",
    )


def resp(verdict: str, reason: str, confidence: str = "high") -> str:
    return json.dumps(
        {"verdict": verdict, "reason": reason, "confidence": confidence},
        ensure_ascii=False,
    )


class TestPromptVersion(unittest.TestCase):
    """提示词版本必须可追溯，且语义歧义必须真的被改掉。"""

    def test_version_is_v2(self):
        self.assertEqual(PROMPT_VERSION, "crosscheck-prompt/2")

    def test_fingerprint_is_stable_and_short(self):
        fp = prompt_fingerprint()
        self.assertEqual(len(fp), 12)
        self.assertEqual(fp, prompt_fingerprint())

    def test_fingerprint_changes_with_prompt(self):
        import assertboard.crosscheck as cc

        original = cc.SYSTEM_PROMPT
        try:
            cc.SYSTEM_PROMPT = original + "\n（临时改动）"
            self.assertNotEqual(prompt_fingerprint(), _fingerprint_of(original))
        finally:
            cc.SYSTEM_PROMPT = original

    def test_prompt_states_verdict_is_own_conclusion(self):
        """v2 必须明确"verdict 是你自己对断言的结论，不是评价引擎"。"""
        self.assertIn("你自己对这条断言的结论", SYSTEM_PROMPT)
        self.assertIn("不是", SYSTEM_PROMPT)

    def test_prompt_keeps_evidence_only_rule(self):
        self.assertIn("不得引入证据之外的事实", SYSTEM_PROMPT)
        self.assertIn("UNVERIFIABLE", SYSTEM_PROMPT)

    def test_prompt_requires_reason_verdict_consistency(self):
        self.assertIn("reason 必须与 verdict 一致", SYSTEM_PROMPT)

    def test_messages_carry_current_prompt(self):
        msgs = build_messages(make_result(), None)
        self.assertEqual(msgs[0]["content"], SYSTEM_PROMPT)


def _fingerprint_of(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


class TestDetectReasonConflict(unittest.TestCase):
    """启发式检测：命中 + 不误报两侧都要有。"""

    # ---- 必须命中 ----

    def test_real_case_b1_19_pass_but_reason_says_violated(self):
        """真实案例：理由支持违反结论，却填 PASS。"""
        hint = detect_reason_conflict("PASS", "证据显示成员数只有 3 个，支持违反结论")
        self.assertEqual(hint, "违反")

    def test_real_case_c2_3_pass_but_reason_says_unverifiable(self):
        """真实案例：理由在评价引擎判为不可判定是否合理，却填 PASS。"""
        hint = detect_reason_conflict(
            "PASS", "引擎判为不可判定是合理的，因为靠铺铜连通"
        )
        self.assertEqual(hint, "不可判定")

    def test_pass_with_insufficient_evidence(self):
        self.assertTrue(detect_reason_conflict("PASS", "现有证据不足，无法下结论"))

    def test_fail_but_reason_says_compliant(self):
        self.assertTrue(detect_reason_conflict("FAIL", "证据显示阻值为 220Ω，符合意图"))

    def test_fail_but_reason_says_assertion_holds(self):
        self.assertTrue(detect_reason_conflict("FAIL", "该断言成立，引擎误判"))

    def test_fail_but_reason_says_verdict_passes(self):
        for text in (
            "该断言通过校验",
            "网表检查通过检查",
            "这条断言通过验证",
            "判定通过",
            "该断言应通过",
            "已通过",
        ):
            self.assertTrue(detect_reason_conflict("FAIL", text), text)

    # ---- 不得误报 ----

    def test_via_meaning_of_tongguo_is_not_conflict(self):
        """v3 实测误报：「通过」作「经由」讲、或出现在「通路」里，都不是矛盾。

        案例 1 的 B1-26 上 4/4 模型都判 FAIL、理由也支持违反，
        却因下面两句被误标为「理由与结论疑似矛盾」。
        """
        self.assertEqual(
            detect_reason_conflict(
                "FAIL",
                "证据显示 VCC 的 7 个成员仅通过 R1/R4 与入口网络以外网络相连，"
                "没有形成经无源器件的通路",
            ),
            "",
        )
        self.assertEqual(
            detect_reason_conflict(
                "FAIL", "VCC 与入口网络仅通过 U3 相连，接在 VCC 上的 U3.8 是 CE 使能脚"
            ),
            "",
        )
        self.assertEqual(
            detect_reason_conflict("FAIL", "也没有经 R、L 到达这两个入口网络的通路"), ""
        )

    def test_consistency_word_is_not_conflict(self):
        """「一致性」不是「一致」。"""
        self.assertEqual(detect_reason_conflict("FAIL", "网表与 BOM 的一致性无法保证"), "")

    def test_agreement_with_violation_is_not_conflict(self):
        """2026-12-06 实测误报（案例 5 的 PB-18）：4/4 模型都判 FAIL、理由也支持违反，
        却因「取证数据与**违反项**一致，足以支撑 FAIL 结论」里的「一致」被误标。
        这类句式的宾语是违反结论，不是断言或意图。
        """
        real = (
            "证据显示 pcb 侧 295 个器件中有 1 个（U6）编号为空，严格口径下不豁免 U6，"
            "因此「每颗料都必须有立创编号」被违反。取证数据与违反项一致，足以支撑 FAIL 结论。"
        )
        self.assertEqual(detect_reason_conflict("FAIL", real), "")
        for text in (
            "证据与违规事实一致",
            "实测结果与 FAIL 结论一致",
            "数据与违反项符合",
            "取证结果与冲突项一致",
        ):
            self.assertEqual(detect_reason_conflict("FAIL", text), "", text)

    def test_agreement_with_intent_is_still_conflict(self):
        """豁免只针对「与违反结论一致」；与意图/断言一致仍必须命中。"""
        for text in (
            "证据显示 R6 的封装与设计意图一致",
            "实际值与意图符合",
            "实测结果满足断言要求",
            "网表与设计要求一致",
        ):
            self.assertTrue(detect_reason_conflict("FAIL", text), text)

    def test_assertion_holds_still_conflict_even_near_violation_word(self):
        """豁免只作用于「一致 / 符合 / 满足」，不扩大到「成立」等词。"""
        self.assertEqual(
            detect_reason_conflict("FAIL", "证据显示不满足要求，却说断言成立"), "成立"
        )

    def test_pass_side_agreement_exemption_not_applied(self):
        """PASS 侧不受影响：「与违反一致」在 PASS 下本来就是矛盾。"""
        self.assertTrue(detect_reason_conflict("PASS", "证据与违反项一致"))

    def test_negated_violation_is_not_conflict(self):
        """'未发现违反' 是支持 PASS 的正常理由。"""
        self.assertEqual(detect_reason_conflict("PASS", "证据显示阻值正确，未发现违反"), "")

    def test_negated_compliance_is_not_conflict(self):
        """'不符合' 是支持 FAIL 的正常理由。"""
        self.assertEqual(detect_reason_conflict("FAIL", "实际 0402，与意图 0603 不符合"), "")

    def test_far_negation_still_counts(self):
        """否定词离关键词较远（'未发现与意图不一致之处'）也不得误报。"""
        self.assertEqual(
            detect_reason_conflict("PASS", "证据充分，未发现与意图不一致之处"), ""
        )

    # ---- 2026-12-06：第三处误报——否定动词短语离关键词超过 6 字窗口 ----

    def test_real_fp_negation_verb_far_from_keyword(self):
        """真实误报句：B1-27 重跑里 deepseek-v4-pro 判 PASS、理由支持 PASS。"""
        real = (
            "证据显示20个器件均经运行时库核对，Value、Supplier Footprint、"
            "Manufacturer Part合计54项比对差异为0，未发现立创编号与实际值、封装不一致，支持断言成立。"
        )
        self.assertEqual(detect_reason_conflict("PASS", real), "")

    def test_negation_verb_does_not_cross_clause_boundary(self):
        """否定动词不得跨分句豁免：「未发现 A，但 B 违反」里的「违反」仍须命中。"""
        self.assertEqual(
            detect_reason_conflict("PASS", "未发现封装不一致，但阻值违反意图"), "违反"
        )

    def test_negation_verb_also_applies_to_fail_side(self):
        """FAIL 侧同理：「未发现…一致」是支持 FAIL 的正常理由。"""
        self.assertEqual(
            detect_reason_conflict("FAIL", "未发现立创编号与实际值、封装一致"), ""
        )

    def test_negation_verb_absent_still_flags(self):
        """没有否定动词时，真实矛盾仍须命中（不得因为新规则整体变松）。"""
        self.assertTrue(detect_reason_conflict("PASS", "立创编号与实际值、封装不一致"))
        self.assertTrue(detect_reason_conflict("PASS", "证据显示成员数只有 3 个，支持违反结论"))

    def test_negation_verb_variants(self):
        for text in ("并未发现任何违反", "未见违反", "未检出冲突", "不存在违反项"):
            self.assertEqual(detect_reason_conflict("PASS", text), "", text)

    # ---- 2026-12-16：第四处误报——5 厂商盲审实测的 6 句真实理由 ----

    def test_real_fp_consistent_adverb(self):
        """「一致」作副词（多处证据一致显示/记录/为）不是「断言与意图一致」。"""
        for text in (
            "网表 1.1 与 BOM 第 2 节一致记录 R5 实际值为 100Ω，而断言要求 220Ω，实际器件值与意图值不符。",
            "摘要中网表库封装、BOM、贴片坐标与 PCB 板上封装四处一致显示 R7 实际封装为 0402/R0402，与断言所称 0603 封装直接矛盾。",
            "三处均一致为 0402 而非 0603，断言「R6 板上实际分配封装为 0603」被数据直接否定。",
        ):
            self.assertEqual(detect_reason_conflict("FAIL", text), "", text)

    def test_consistent_adverb_does_not_hide_assertion_pass(self):
        """副词豁免不得掩盖「证据一致表明断言成立」这类真矛盾（仍由「成立」抓住）。"""
        self.assertEqual(
            detect_reason_conflict("FAIL", "各处证据一致表明该断言成立"), "成立"
        )

    def test_real_fp_purpose_fit(self):
        """「符合 CC2 下拉用途」说的是器件用途，不是断言要求。"""
        real = "R7 封装为 0402，并非 0603；其连接 CC2 与 GND，符合 CC2 下拉用途，但封装规格不符。"
        self.assertEqual(detect_reason_conflict("FAIL", real), "")
        self.assertTrue(detect_reason_conflict("FAIL", "连接方式符合设计要求"))

    def test_real_fp_violation_holds(self):
        """「故断言被违反成立」的主语是「违反成立」，不是断言成立。"""
        real = "任何一颗缺编号即构成违反，故断言被违反成立。"
        self.assertEqual(detect_reason_conflict("FAIL", real), "")
        self.assertTrue(detect_reason_conflict("FAIL", "证据显示断言成立"))

    def test_real_fp_defect_agreement(self):
        """「与断言所述缺陷一致」是在说证据与缺陷吻合。"""
        real = "U2.6 与 U2.7 之间无定时电阻 RB，与断言所述缺陷一致。"
        self.assertEqual(detect_reason_conflict("FAIL", real), "")
        self.assertTrue(detect_reason_conflict("FAIL", "实测结果与断言一致"))

    def test_plain_pass_reason(self):
        self.assertEqual(detect_reason_conflict("PASS", "网表显示阻值为 220Ω"), "")

    def test_plain_fail_reason(self):
        self.assertEqual(detect_reason_conflict("FAIL", "网表显示阻值为 100Ω"), "")

    def test_unverifiable_is_not_checked(self):
        """UNVERIFIABLE 的理由天然同时提到违反与符合，不套规则。"""
        self.assertEqual(detect_reason_conflict("UNVERIFIABLE", "证据不足，无法判断是否违反"), "")
        self.assertEqual(detect_reason_conflict("ERROR", "取证失败"), "")

    def test_empty_reason(self):
        self.assertEqual(detect_reason_conflict("PASS", ""), "")

    def test_case_insensitive_verdict(self):
        self.assertTrue(detect_reason_conflict("pass", "证据显示违反"))


class TestOutcomePlumbing(unittest.TestCase):
    """命中后必须升级人工复核，但不得改变引擎判定、也不得记为失败。"""

    def _outcomes(self, r1: str, r2: str) -> list[ReviewOutcome]:
        return review_one(
            make_result(),
            None,
            [R1, R2],
            fixture={R1.name: resp("FAIL", r1), R2.name: resp("FAIL", r2)},
        )

    def test_conflict_flagged_on_outcome(self):
        """判 FAIL 却在理由里说"符合意图"——自相矛盾。"""
        outs = self._outcomes("证据显示阻值为 220Ω，符合设计意图", "网表显示 100Ω")
        bad = [o for o in outs if o.reviewer == R1.name][0]
        self.assertTrue(bad.reason_conflict)
        self.assertEqual(bad.conflict_hint, "符合")
        self.assertTrue(bad.ok, "命中矛盾不得把复核记为失败")

    def test_conflict_escalates_instead_of_consensus(self):
        outs = self._outcomes("证据显示阻值为 220Ω，符合设计意图", "网表显示 100Ω")
        item = summarize_item(make_result(), outs)
        self.assertEqual(item["outcome"], OUTCOME_SUSPECT)
        self.assertTrue(item["escalated"])
        self.assertIn(R1.name, item["suspect_reviewers"])

    def test_suspect_is_escalated_outcome(self):
        self.assertIn(OUTCOME_SUSPECT, ESCALATED_OUTCOMES)

    def test_engine_verdict_unchanged(self):
        outs = self._outcomes("证据显示阻值为 220Ω，符合设计意图", "网表显示 100Ω")
        item = summarize_item(make_result(), outs)
        self.assertEqual(item["engine_verdict"], "FAIL")

    def test_clean_reviews_still_consensus(self):
        outs = self._outcomes("网表显示 100Ω，与意图不符", "网表显示 100Ω")
        item = summarize_item(make_result(), outs)
        self.assertEqual(item["outcome"], OUTCOME_CONSENSUS)
        self.assertFalse(item["escalated"])
        self.assertEqual(item["suspect_reviewers"], [])

    def test_disagreement_wins_over_suspect(self):
        """既分歧又自相矛盾时按 disputed 报，同时保留 suspect 名单。"""
        outs = review_one(
            make_result(),
            None,
            [R1, R2],
            fixture={
                R1.name: resp("PASS", "证据支持违反结论"),
                R2.name: resp("FAIL", "网表显示 100Ω"),
            },
        )
        item = summarize_item(make_result(), outs)
        self.assertEqual(item["outcome"], OUTCOME_DISPUTED)
        self.assertIn(R1.name, item["suspect_reviewers"])

    def test_review_dict_exposes_conflict(self):
        outs = self._outcomes("证据显示阻值为 220Ω，符合设计意图", "网表显示 100Ω")
        d = [o for o in outs if o.reviewer == R1.name][0].to_dict()
        self.assertTrue(d["reason_conflict"])
        self.assertEqual(d["conflict_hint"], "符合")

    def test_clean_review_dict_has_no_conflict_keys(self):
        outs = self._outcomes("网表显示 100Ω", "网表显示 100Ω")
        for o in outs:
            self.assertNotIn("reason_conflict", o.to_dict())

    def test_fail_quoted_assertion_refuted_after_quote_is_not_flagged(self):
        """2026-12-09 实测（upstream-rc-filter RC-8）：引述“无违反项”并在引号前后否定该断言不算自相矛盾。"""
        for real_reason in (
            "证据显示 PCB DRC 详细结果 state=failed，Netlist Error=1，因此“无违反项”的断言被违反。",
            "证据显示 PCB 详细 DRC 存在 1 项 Netlist Error，totalCount=1，违反“无违反项”的断言。",
            "仅此一项就足以否定“无违反项”的断言。",
        ):
            self.assertEqual(detect_reason_conflict("FAIL", real_reason), "", real_reason)
        # 引述后未否定或写“成立”仍须命中真实矛盾
        self.assertEqual(
            detect_reason_conflict("FAIL", "证据显示“无违反项”的断言成立。"),
            "成立",
        )
        self.assertEqual(
            detect_reason_conflict("FAIL", "证据显示“无违反项”得到确认。"),
            "无违反",
        )
        self.assertEqual(
            detect_reason_conflict("FAIL", "证据显示无违反项，因此判 FAIL。"),
            "无违反",
        )

    def test_parse_review_still_accepts_conflicting_response(self):
        """矛盾响应不是格式错误：必须能解析，矛盾由检测层标记。"""
        p = parse_review(resp("PASS", "证据支持违反结论"))
        self.assertEqual(p["verdict"], "PASS")


class TestSummaryCounting(unittest.TestCase):
    """汇总必须同时给出 outcome 计数与条目级矛盾计数。"""

    def test_suspect_flagged_counts_items_with_conflicting_review(self):
        """矛盾且分歧时 outcome=disputed，但条目级计数仍须为 1。"""
        from assertboard.crosscheck import run_crosscheck

        case = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led"
        )
        fixture = {
            "B1-3": {
                R1.name: resp("PASS", "证据支持违反结论"),
                R2.name: resp("FAIL", "网表显示 100Ω"),
            }
        }
        study = run_crosscheck(case, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture)
        self.assertEqual(study["summary"]["disputed"], 1)
        self.assertEqual(study["summary"]["suspect"], 0)
        self.assertEqual(study["summary"]["suspect_flagged"], 1)
        self.assertIn(R1.name, study["items"][0]["suspect_reviewers"])

    def test_report_shows_item_level_count(self):
        from assertboard.crosscheck import run_crosscheck

        case = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led"
        )
        fixture = {
            "B1-3": {
                R1.name: resp("PASS", "证据支持违反结论"),
                R2.name: resp("FAIL", "网表显示 100Ω"),
            }
        }
        study = run_crosscheck(case, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture)
        md = render_report(study)
        self.assertIn("含疑似自相矛盾复核的条目", md)


class TestReportRendering(unittest.TestCase):
    """报告必须把矛盾与提示词版本显示出来，否则升级了也看不见。"""

    def _study(self) -> dict:
        outs = review_one(
            make_result(),
            None,
            [R1, R2],
            fixture={
                R1.name: resp("PASS", "证据支持违反结论"),
                R2.name: resp("PASS", "证据充分"),
            },
        )
        item = summarize_item(make_result(), outs)
        return {
            "case": "unit-test",
            "generated_at": "2026-12-05T00:00:00",
            "mode": "fixture",
            "prompt_version": PROMPT_VERSION,
            "prompt_sha256": prompt_fingerprint(),
            "real_model_calls": 0,
            "reviewers": [R1.name, R2.name],
            "scope": "ids",
            "engine_summary": {},
            "summary": {
                "reviewed": 1,
                "consensus": 0,
                "disputed": 1,
                "suspect": 1,
                "incomplete": 0,
                "failed": 0,
                "skipped": 0,
                "escalated": 1,
            },
            "items": [item],
        }

    def test_report_shows_prompt_version(self):
        md = render_report(self._study())
        self.assertIn(PROMPT_VERSION, md)
        self.assertIn(prompt_fingerprint(), md)

    def test_report_shows_suspect_row_and_warning(self):
        md = render_report(self._study())
        self.assertIn("疑似自相矛盾", md)
        self.assertIn("理由与结论疑似矛盾", md)
        self.assertIn(R1.name, md)

    def test_report_states_heuristic_limitation(self):
        md = render_report(self._study())
        self.assertIn("启发式", md)


if __name__ == "__main__":
    unittest.main()
