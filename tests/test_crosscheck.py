"""多模型交叉验证测试。

为什么单独一个文件
------------------
交叉验证最容易被做成"多模型投票背书"：模型一致就当成结论更可信，
模型分歧就悄悄取多数。这个文件守的是三条硬规则：

1. **模型票数不得翻转引擎判定**——`engine_verdict` 永远不变，
   模型结论只影响 outcome 与是否升级为人工复核。
2. **不完整即升级**——任一复核员失败或响应不合法，该项不得算作"一致"。
   把失败当同意，等于用更少的模型冒充更多的模型。
3. **复核员互相不可见**——提示词里不得出现其他复核员的结论。

测试立场：每条规则都要有**能违反它**的用例。只测"全部分歧"等于没测规则。
"""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Report, Result, Verdict, Violation  # noqa: E402
from assertboard.crosscheck import (  # noqa: E402
    BLIND_PROMPT_VERSION,
    OUTCOME_CONSENSUS,
    OUTCOME_DISPUTED,
    OUTCOME_FAILED,
    OUTCOME_INCOMPLETE,
    OUTCOME_SKIPPED,
    CrosscheckError,
    ReviewParseError,
    Reviewer,
    ReviewOutcome,
    build_blind_digest,
    build_blind_messages,
    build_messages,
    parse_review,
    parse_reviewers,
    prompt_fingerprint,
    render_report,
    review_one,
    run_crosscheck,
    select_results,
    summarize_item,
)
from assertboard.llm.provider import ChatResult, LLMError  # noqa: E402

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")

R1 = Reviewer("deepseek", "deepseek-chat")
R2 = Reviewer("zeoapi", "gpt-6.2-astra")


def make_result(
    aid: str = "T-1",
    verdict: Verdict = Verdict.FAIL,
    *,
    kind: str = "component_value",
    desc: str = "R5 阻值应为 220Ω",
    evidence: str = "网表 otherProperty['Value']",
    note: str = "",
) -> Result:
    violations = []
    if verdict == Verdict.FAIL:
        violations.append(
            Violation(designator="R5", expected="220Ω", actual="100Ω")
        )
    return Result(
        assertion_id=aid,
        kind=kind,
        description=desc,
        verdict=verdict,
        violations=violations,
        evidence=evidence,
        note=note,
    )


def ok_outcome(reviewer: str, verdict: str) -> ReviewOutcome:
    return ReviewOutcome(reviewer, True, verdict=verdict, reason="理由", confidence="high")


def bad_outcome(reviewer: str, error: str = "HTTP 429") -> ReviewOutcome:
    return ReviewOutcome(reviewer, False, error=error)


def resp(verdict: str, reason: str = "理由", confidence: str = "high") -> str:
    return json.dumps(
        {"verdict": verdict, "reason": reason, "confidence": confidence},
        ensure_ascii=False,
    )


class TestParseReviewers(unittest.TestCase):
    def test_two_reviewers_ok(self):
        rs = parse_reviewers(["deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra"])
        self.assertEqual([r.name for r in rs], ["deepseek/deepseek-chat", "zeoapi/gpt-6.2-astra"])

    def test_single_reviewer_rejected(self):
        """单模型属自查，不构成交叉验证。"""
        with self.assertRaises(CrosscheckError) as cm:
            parse_reviewers(["deepseek/deepseek-chat"])
        self.assertIn("至少需要 2 个", str(cm.exception))

    def test_no_reviewer_rejected(self):
        with self.assertRaises(CrosscheckError):
            parse_reviewers(None)

    def test_unknown_provider_rejected(self):
        with self.assertRaises(CrosscheckError) as cm:
            parse_reviewers(["nosuchvendor/m", "deepseek/deepseek-chat"])
        self.assertIn("未知厂商", str(cm.exception))

    def test_bad_format_rejected(self):
        with self.assertRaises(CrosscheckError):
            parse_reviewers(["deepseek", "zeoapi/gpt-6.2-astra"])

    def test_empty_model_rejected(self):
        with self.assertRaises(CrosscheckError):
            parse_reviewers(["deepseek/", "zeoapi/gpt-6.2-astra"])

    def test_duplicate_reviewer_rejected(self):
        """同一模型复核两次不构成交叉验证。"""
        with self.assertRaises(CrosscheckError) as cm:
            parse_reviewers(["deepseek/deepseek-chat", "deepseek/deepseek-chat"])
        self.assertIn("重复", str(cm.exception))

    def test_same_provider_different_models_allowed(self):
        rs = parse_reviewers(["deepseek/deepseek-chat", "deepseek/deepseek-reasoner"])
        self.assertEqual(len(rs), 2)


class TestParseReview(unittest.TestCase):
    def test_plain_json(self):
        p = parse_review(resp("FAIL"))
        self.assertEqual(p["verdict"], "FAIL")
        self.assertEqual(p["confidence"], "high")

    def test_code_fence_stripped(self):
        text = "```json\n" + resp("PASS") + "\n```"
        self.assertEqual(parse_review(text)["verdict"], "PASS")

    def test_single_line_code_fence_stripped(self):
        text = "```json " + resp("PASS") + "```"
        self.assertEqual(parse_review(text)["verdict"], "PASS")
        bare = "```" + resp("FAIL") + "```"
        self.assertEqual(parse_review(bare)["verdict"], "FAIL")

    def test_surrounding_prose_tolerated(self):
        text = "我的判断如下：\n" + resp("UNVERIFIABLE") + "\n以上。"
        self.assertEqual(parse_review(text)["verdict"], "UNVERIFIABLE")

    def test_prose_with_stray_braces_before_json(self):
        text = "格式示例 {verdict} 忽略；实际结论：\n" + resp("PASS") + "\n以上。"
        self.assertEqual(parse_review(text)["verdict"], "PASS")

        # 散文里先出现一个可解析但非复核结构的 dict（如 {"example": 1}），不得抢占后面的真实结论
        mixed = (
            '示意片段 {"example": 1} 只是格式例子；\n'
            "最终结论如下：\n" + resp("FAIL") + "\n完毕。"
        )
        parsed = parse_review(mixed)
        self.assertEqual(parsed["verdict"], "FAIL")
        self.assertTrue(parsed["reason"])

        # 前面是非法 verdict 的小对象，后面是合法复核对象 → 选合法复核对象
        mixed2 = (
            '{"verdict": "MAYBE", "reason": "草稿"} 后来重新考虑：'
            + json.dumps({"verdict": "UNVERIFIABLE", "reason": "证据不足以确认"}, ensure_ascii=False)
        )
        self.assertEqual(parse_review(mixed2)["verdict"], "UNVERIFIABLE")

        # 只有非法 verdict 对象时仍抛 ReviewParseError 且保留 verdict 提示（口径不变）
        with self.assertRaises(ReviewParseError) as cm:
            parse_review('结论：{"verdict": "MAYBE", "reason": "x"}')
        self.assertIn("verdict", str(cm.exception))

        # 批次 AN：病态 '{' 洪峰有扫描上限不卡顿；解码成功跳过嵌套内部直接找后面的真实复核 JSON
        import time as _time_an
        _t0_an = _time_an.monotonic()
        with self.assertRaises(ReviewParseError):
            parse_review("{" * 20000)
        self.assertLess(_time_an.monotonic() - _t0_an, 5.0)
        _outer_an = json.dumps({"a": [{"k": i} for i in range(200)]}, ensure_ascii=False)
        _p_mixed_an = parse_review(_outer_an + " 后续正式结论：" + resp("PASS"))
        self.assertEqual(_p_mixed_an["verdict"], "PASS")

    def test_non_string_response_rejected(self):
        for bad in (None, 123, ["x"]):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ReviewParseError, "不是字符串"):
                    parse_review(bad)

    def test_verdict_case_insensitive(self):
        self.assertEqual(parse_review(resp("fail"))["verdict"], "FAIL")

    def test_invalid_verdict_rejected(self):
        with self.assertRaises(ReviewParseError) as cm:
            parse_review(json.dumps({"verdict": "MAYBE", "reason": "x"}))
        self.assertIn("verdict", str(cm.exception))

        # 批次 AN：非 str verdict 拒绝且不依赖危险 repr；confidence 非 str 归 unknown
        for _bad_v_an in (123, ["PASS"], {"v": 1}, True):
            with self.assertRaises(ReviewParseError) as _cm_v_an:
                parse_review(json.dumps({"verdict": _bad_v_an, "reason": "x"}))
            self.assertIn("verdict", str(_cm_v_an.exception))
        _p_c_an = parse_review(json.dumps({"verdict": "PASS", "reason": "x", "confidence": {"a": [1]}}))
        self.assertEqual(_p_c_an["confidence"], "unknown")
        _p_s_an = parse_review(r'{"verdict":"PASS","reason":"正常理由\ud800尾"}')
        _ = _p_s_an["reason"].encode("utf-8")
        from assertboard.crosscheck import detect_reason_conflict as _drc_an
        self.assertEqual(_drc_an("PASS", ["违反"]), "")
        self.assertEqual(_drc_an(123, "违反"), "")

    def test_non_string_or_null_reason_rejected(self):
        for bad in (None, 123, ["x"], {"text": "x"}):
            payload = {"verdict": "PASS", "reason": bad}
            with self.subTest(bad=bad):
                with self.assertRaises(ReviewParseError) as cm:
                    parse_review(json.dumps(payload))
                self.assertIn("reason", str(cm.exception))

    def test_provider_name_is_normalized_to_lowercase(self):
        rs = parse_reviewers([" DeepSeek /deepseek-chat ", "zeoapi/gpt-6.2-astra"])
        self.assertEqual(rs[0].provider, "deepseek")
        self.assertEqual(rs[0].model, "deepseek-chat")
        self.assertEqual(rs[0].name, "deepseek/deepseek-chat")

    def test_missing_reason_rejected(self):
        """没有理由的判定不可审计，必须判为不合法。"""
        with self.assertRaises(ReviewParseError) as cm:
            parse_review(json.dumps({"verdict": "FAIL"}))
        self.assertIn("reason", str(cm.exception))

    def test_empty_response_rejected(self):
        with self.assertRaises(ReviewParseError):
            parse_review("   ")

    def test_non_json_rejected(self):
        with self.assertRaises(ReviewParseError):
            parse_review("我认为这条断言不成立。")

    def test_non_object_rejected(self):
        with self.assertRaises(ReviewParseError):
            parse_review('["FAIL"]')

    def test_unknown_confidence_marked_unknown(self):
        p = parse_review(json.dumps({"verdict": "FAIL", "reason": "x", "confidence": "极高"}))
        self.assertEqual(p["confidence"], "unknown")

        # 批次 X：<think> 思维链剥离（防思维链草稿 JSON 覆盖正文最终 verdict）
        draft_fail_final_pass = (
            '<think>先分析：也许该判 {"verdict": "FAIL", "reason": "思考草稿结论"} 再看看。</think>\n'
            '{"verdict": "PASS", "reason": "正文最终理由", "confidence": "HIGH"}'
        )
        got_x = parse_review(draft_fail_final_pass)
        self.assertEqual(got_x["verdict"], "PASS")
        self.assertEqual(got_x["reason"], "正文最终理由")
        self.assertEqual(got_x["confidence"], "high")

        # thinking 变体、大小写混合、多块、嵌套、思维链内带 markdown 代码围栏干扰
        tricky_x = (
            '<THINK>草稿围栏：```json\n{"verdict": "FAIL", "reason": "围栏内草稿"}\n```</THINK>'
            '<thinking>嵌套外 <think>内层 {"verdict": "ERROR", "reason": "内层"}</think> 尾</thinking>'
            '说明：```json\n{"verdict": "UNVERIFIABLE", "reason": "证据不足", "confidence": "low"}\n```'
        )
        got_tricky = parse_review(tricky_x)
        self.assertEqual(got_tricky["verdict"], "UNVERIFIABLE")
        self.assertEqual(got_tricky["confidence"], "low")

        # 未闭合 <think>（推理截断）绝不采信草稿 verdict；纯 think 无正文判解析失败
        for only_think_x in (
            '<think>未闭合草稿 {"verdict": "PASS", "reason": "幻觉草稿"}',
            '<think>只有思考，没有最终答案</think>',
            '<think>外层 <think>内层</think> 仍在思考中',
        ):
            with self.subTest(only_think_x=only_think_x):
                with self.assertRaisesRegex(ReviewParseError, "响应为空"):
                    parse_review(only_think_x)
        # 孤立闭合标签不影响正文解析
        orphan_x = '</think>\n{"verdict": "FAIL", "reason": "孤立闭合后正文"}'
        self.assertEqual(parse_review(orphan_x)["verdict"], "FAIL")


class TestBuildMessages(unittest.TestCase):
    def test_contains_intent_source_and_evidence(self):
        a = Assertion.from_dict(
            {"id": "T-1", "kind": "component_value", "description": "d", "source": "intent.md 第 2 节"}
        )
        msgs = build_messages(make_result(), a)
        blob = json.dumps(msgs, ensure_ascii=False)
        self.assertIn("intent.md 第 2 节", blob)
        self.assertIn("网表 otherProperty", blob)
        self.assertIn("220Ω", blob)

    def test_reviewer_independence(self):
        """提示词里不得出现其他复核员的名称或结论——独立性靠构造保证。"""
        a = Assertion.from_dict({"id": "T-1", "kind": "component_value", "description": "d"})
        blob = json.dumps(build_messages(make_result(), a), ensure_ascii=False)
        self.assertNotIn(R1.name, blob)
        self.assertNotIn(R2.name, blob)

    def test_missing_assertion_still_builds(self):
        msgs = build_messages(make_result(), None)
        self.assertEqual(len(msgs), 2)
        self.assertIn("T-1", msgs[1]["content"])

    def test_system_prompt_forbids_inventing_facts(self):
        blob = build_messages(make_result(), None)[0]["content"]
        self.assertIn("不得引入证据之外的事实", blob)
        self.assertIn("UNVERIFIABLE", blob)


class TestSummarizeItem(unittest.TestCase):
    def test_all_agree_is_consensus(self):
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(r, [ok_outcome(R1.name, "FAIL"), ok_outcome(R2.name, "FAIL")])
        self.assertEqual(item["outcome"], OUTCOME_CONSENSUS)
        self.assertFalse(item["escalated"])

    def test_one_disagrees_is_disputed_and_escalated(self):
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(r, [ok_outcome(R1.name, "FAIL"), ok_outcome(R2.name, "UNVERIFIABLE")])
        self.assertEqual(item["outcome"], OUTCOME_DISPUTED)
        self.assertTrue(item["escalated"])
        self.assertEqual(item["disagreeing"], [R2.name])

    def test_engine_verdict_never_flipped(self):
        """即使所有复核员都反对，引擎判定也不得改变。"""
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(
            r, [ok_outcome(R1.name, "PASS"), ok_outcome(R2.name, "PASS")]
        )
        self.assertEqual(item["engine_verdict"], "FAIL")
        self.assertEqual(item["outcome"], OUTCOME_DISPUTED)
        self.assertTrue(item["escalated"])

    def test_one_failure_with_one_agree_is_incomplete(self):
        """把失败当同意 = 用更少的模型冒充更多的模型，必须升级。"""
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(r, [ok_outcome(R1.name, "FAIL"), bad_outcome(R2.name)])
        self.assertEqual(item["outcome"], OUTCOME_INCOMPLETE)
        self.assertTrue(item["escalated"])
        self.assertEqual(item["failed_reviewers"], [R2.name])

    def test_all_failed_is_failed(self):
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(r, [bad_outcome(R1.name), bad_outcome(R2.name)])
        self.assertEqual(item["outcome"], OUTCOME_FAILED)
        self.assertTrue(item["escalated"])

    def test_disagreement_wins_over_failure(self):
        """有分歧时必须报分歧，而不是被"有人失败"掩盖。"""
        r = make_result(verdict=Verdict.FAIL)
        item = summarize_item(r, [ok_outcome(R1.name, "PASS"), bad_outcome(R2.name)])
        self.assertEqual(item["outcome"], OUTCOME_DISPUTED)
        self.assertEqual(item["disagreeing"], [R1.name])

    def test_error_verdict_is_skipped(self):
        r = make_result(verdict=Verdict.ERROR)
        item = summarize_item(r, [])
        self.assertEqual(item["outcome"], OUTCOME_SKIPPED)
        self.assertFalse(item["escalated"])

    def test_unverifiable_consensus_not_escalated(self):
        r = make_result(verdict=Verdict.UNVERIFIABLE)
        item = summarize_item(
            r, [ok_outcome(R1.name, "UNVERIFIABLE"), ok_outcome(R2.name, "UNVERIFIABLE")]
        )
        self.assertEqual(item["outcome"], OUTCOME_CONSENSUS)


class TestReviewOneFixture(unittest.TestCase):
    def test_fixture_missing_response_is_failure(self):
        outs = review_one(make_result(), None, [R1, R2], fixture={R1.name: resp("FAIL")})
        self.assertTrue(outs[0].ok)
        self.assertFalse(outs[1].ok)
        self.assertIn("缺少", outs[1].error)

    def test_fixture_error_entry_is_failure(self):
        outs = review_one(
            make_result(), None, [R1, R2],
            fixture={R1.name: resp("FAIL"), R2.name: {"error": "HTTP 429"}},
        )
        self.assertFalse(outs[1].ok)
        self.assertIn("429", outs[1].error)

    def test_fixture_invalid_text_is_failure(self):
        outs = review_one(
            make_result(), None, [R1, R2],
            fixture={R1.name: resp("FAIL"), R2.name: "我觉得没问题"},
        )
        self.assertFalse(outs[1].ok)
        # 批次 AE：夹具值为循环引用对象、不可 JSON 序列化对象或超 4300 位大整数时降级为单员失败
        circ: dict = {}
        circ["self"] = circ
        for bad_val in (circ, object(), {"verdict": "PASS", "reason": 10 ** 5000}):
            with self.subTest(bad_type=type(bad_val).__name__):
                o_fix = review_one(
                    make_result(), None, [R1, R2],
                    fixture={R1.name: resp("FAIL"), R2.name: bad_val},
                )
                self.assertTrue(o_fix[0].ok)
                self.assertFalse(o_fix[1].ok)
                self.assertTrue(o_fix[1].error)
                json.dumps([o.to_dict() for o in o_fix], ensure_ascii=False, allow_nan=False)
        # 批次 AE：review_one 直连调用时非法限额参数在发起模型调用前抛 CrosscheckError
        live_calls: list = []

        def _count_live(messages, **kw):
            live_calls.append(1)
            return ChatResult(resp("PASS"), kw["model"], kw["provider"], 1, {})

        for bad_kw in (
            {"workers": -1}, {"workers": "2"}, {"workers": True},
            {"retries": -1}, {"retries": "x"}, {"retries": True},
            {"retry_delay": float("nan")}, {"retry_delay": float("inf")},
            {"retry_delay": -0.1}, {"retry_delay": 10 ** 5000},
            {"timeout": float("nan")}, {"timeout": float("inf")},
            {"timeout": 10 ** 400}, {"timeout": 0},
            {"max_tokens": 0}, {"max_tokens": True},
        ):
            with self.subTest(bad_kw_keys=sorted(bad_kw), types=[type(v).__name__ for v in bad_kw.values()]):
                with self.assertRaises(CrosscheckError):
                    review_one(
                        make_result(), None, [R1, R2], call=_count_live, **bad_kw
                    )
        self.assertEqual(live_calls, [])

    def test_fixture_dict_response_accepted(self):
        outs = review_one(
            make_result(), None, [R1, R2],
            fixture={
                R1.name: {"verdict": "FAIL", "reason": "x"},
                R2.name: {"verdict": "FAIL", "reason": "y"},
            },
        )
        self.assertTrue(all(o.ok for o in outs))


class TestReviewOneLive(unittest.TestCase):
    def _fake_call(self, contents, recorder=None):
        def call(messages, **kw):
            if recorder is not None:
                recorder.append(kw)
            idx = len(recorder) - 1 if recorder is not None else 0
            return ChatResult(
                content=contents[idx % len(contents)],
                model=kw.get("model", ""),
                provider=kw.get("provider", ""),
                elapsed_ms=12,
                usage={"total_tokens": 100},
            )

        return call

    def test_call_receives_temperature_zero_and_model(self):
        rec: list[dict] = []
        call = self._fake_call([resp("FAIL")], rec)
        review_one(make_result(), None, [R1, R2], call=call)
        self.assertEqual(len(rec), 2)
        self.assertEqual(rec[0]["temperature"], 0.0)
        self.assertEqual(rec[0]["provider"], "deepseek")
        self.assertEqual(rec[1]["model"], "gpt-6.2-astra")

    def test_llm_error_recorded_not_raised(self):
        def call(messages, **kw):
            if kw["provider"] == "zeoapi":
                raise LLMError("HTTP 401 API key 无效")
            return ChatResult(resp("FAIL"), "m", "deepseek", 1, {})

        outs = review_one(make_result(), None, [R1, R2], call=call)
        self.assertTrue(outs[0].ok)
        self.assertFalse(outs[1].ok)
        self.assertIn("401", outs[1].error)

    def test_unexpected_exception_recorded_not_raised(self):
        def call(messages, **kw):
            raise ValueError("解析器崩了")

        outs = review_one(make_result(), None, [R1, R2], call=call)
        self.assertTrue(all(not o.ok for o in outs))
        self.assertIn("ValueError", outs[0].error)

        class _BrokenProp:
            @property
            def content(self):
                raise RuntimeError("content boom")

        malformed_returns = [
            None,
            type("BadMeta", (), {"content": 12345, "usage": ["x"], "elapsed_ms": float("inf")})(),
            _BrokenProp(),
        ]
        for bad_obj in malformed_returns:
            bad_call = lambda messages, _o=bad_obj, **kw: _o
            for w in (1, 2):
                study = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-3"], call=bad_call, workers=w, retries=0
                )
                self.assertEqual(study["items"][0]["outcome"], OUTCOME_FAILED)
                self.assertTrue(all(r["ok"] is False for r in study["items"][0]["reviews"]))

        # content 合法但 usage/elapsed_ms 畸形时保留结论、元数据安全回退
        good_content_bad_meta = lambda messages, **kw: type(
            "GoodContentBadMeta", (),
            {"content": resp("FAIL"), "usage": ["bad"], "elapsed_ms": float("nan")},
        )()
        outs_meta = review_one(make_result(), None, [R1], call=good_content_bad_meta)
        self.assertTrue(outs_meta[0].ok)
        self.assertEqual(outs_meta[0].usage, {})
        self.assertEqual(outs_meta[0].elapsed_ms, 0)
        round_trip = ReviewOutcome.from_dict(outs_meta[0].to_dict())
        self.assertTrue(round_trip.ok)

        # 批次 AC：超大整数 elapsed_ms/usage 不抛 OverflowError/不落盘爆炸，保留合法结论
        huge_meta_call = lambda messages, **kw: type(
            "HugeMetaRes", (),
            {
                "content": resp("FAIL"),
                "usage": {"total_tokens": 10**5000, "ok_t": 3},
                "elapsed_ms": 10**400,
            },
        )()
        for w in (1, 2):
            outs_huge = review_one(make_result(), None, [R1, R2], call=huge_meta_call, workers=w, retries=0)
            self.assertTrue(all(o.ok for o in outs_huge))
            self.assertTrue(all(o.elapsed_ms == 0 for o in outs_huge))
            self.assertTrue(all(o.usage == {"ok_t": 3} for o in outs_huge))
            json.dumps([o.to_dict() for o in outs_huge], allow_nan=False)
        study_huge = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3"], call=huge_meta_call, workers=2, retries=0
        )
        self.assertTrue(all(r["ok"] is True for r in study_huge["items"][0]["reviews"]))
        json.dumps(study_huge, ensure_ascii=False, allow_nan=False)
        # 批次 AC：解析器未预期内部异常同样隔离为单员失败，不抛穿并发池
        from unittest import mock
        with mock.patch("assertboard.crosscheck.parse_review", side_effect=RuntimeError("parser internal boom")):
            for w in (1, 2):
                outs_p = review_one(
                    make_result(), None, [R1, R2],
                    call=lambda messages, **kw: type("R", (), {"content": resp("FAIL")})(),
                    workers=w, retries=0,
                )
                self.assertTrue(all(not o.ok and "RuntimeError" in o.error for o in outs_p))

        # 错误文本脱敏（Bearer / api_key 查询参数）
        leaky = lambda messages, **kw: (_ for _ in ()).throw(
            RuntimeError(
                "Authorization: Bearer tok-secret-123456789 failed at ?api_key=tok-secret-123456789"
            )
        )
        outs_leak = review_one(make_result(), None, [R1], call=leaky)
        self.assertNotIn("tok-secret-123456789", outs_leak[0].error)
        self.assertIn("***REDACTED***", outs_leak[0].error)

        # 批次 O：回调 usage 中 NaN/Inf/布尔被清洗，不污染归档
        dirty_usage_call = lambda messages, **kw: type(
            "DirtyUsageRes", (),
            {
                "content": resp("PASS"),
                "usage": {"total_tokens": 9, "nan": float("nan"), "ok": True, "d": {"r": 2, "inf": float("inf")}},
                "elapsed_ms": 4,
            },
        )()
        out_du = review_one(make_result(), None, [R1], call=dirty_usage_call)[0]
        self.assertTrue(out_du.ok)
        self.assertEqual(
            out_du.usage,
            {"total_tokens": 9, "d": {"r": 2}},
        )

        # ReviewParseError 落盘 error 脱敏且截断到 <=300 字符
        leaky_parse = lambda messages, **kw: json.dumps(
            {"verdict": "BAD-sk-1234567890abcdefghijkl" + "x" * 500, "reason": "r"},
            ensure_ascii=False,
        )
        out_vp = review_one(make_result(), None, [R1], call=leaky_parse)[0]
        self.assertFalse(out_vp.ok)
        self.assertLessEqual(len(out_vp.error), 300)
        self.assertNotIn("sk-1234567890abcdefghijkl", out_vp.error)
        leaky_raw = lambda messages, **kw: "not json sk-abcdef1234567890ghijkl" + "z" * 400
        out_raw = review_one(make_result(), None, [R1], call=leaky_raw)[0]
        self.assertFalse(out_raw.ok)
        self.assertLessEqual(len(out_raw.error), 300)
        self.assertNotIn("sk-abcdef1234567890ghijkl", out_raw.error)

        # 断点续跑：pending=True 即使 reason_conflict 被篡改也不再盲目复用；非布尔 reason_conflict 拒绝解析
        import tempfile
        from assertboard.crosscheck import CrosscheckError
        with tempfile.TemporaryDirectory() as tdr:
            base_study = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-3"], retries=0, conflict_recheck=True,
                call=lambda messages, **kw: type("R", (), {"content": resp("PASS"), "usage": {}, "elapsed_ms": 1})(),
            )
            from pathlib import Path as _P
            clean_f = _P(tdr) / "clean.json"
            clean_f.write_text(json.dumps(base_study, ensure_ascii=False), encoding="utf-8")
            calls_clean = {"n": 0}

            def counting_ok(messages, **kw):
                calls_clean["n"] += 1
                return type("R", (), {"content": resp("PASS"), "usage": {}, "elapsed_ms": 1})()

            s_clean = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-3"], retries=0, conflict_recheck=True,
                resume_from=str(clean_f), call=counting_ok,
            )
            self.assertEqual(calls_clean["n"], 0)
            self.assertEqual(s_clean["resume"]["reused"], 2)

            tampered = json.loads(json.dumps(base_study))
            tampered["items"][0]["reviews"][0]["conflict_recheck_pending"] = True
            tam_f = _P(tdr) / "tampered.json"
            tam_f.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
            calls_t = {"n": 0}

            def counting_t(messages, **kw):
                calls_t["n"] += 1
                return type("R", (), {"content": resp("PASS"), "usage": {}, "elapsed_ms": 1})()

            s_t = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-3"], retries=0, conflict_recheck=True,
                resume_from=str(tam_f), call=counting_t,
            )
            self.assertGreaterEqual(calls_t["n"], 1)
            self.assertTrue(all(rv["ok"] is True for rv in s_t["items"][0]["reviews"]))

            bad_bool = json.loads(json.dumps(base_study))
            bad_bool["items"][0]["reviews"][0]["reason_conflict"] = "false"
            bb_f = _P(tdr) / "badbool.json"
            bb_f.write_text(json.dumps(bad_bool, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(CrosscheckError):
                run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-3"], retries=0, conflict_recheck=True,
                    resume_from=str(bb_f), call=counting_ok,
                )

        # 内置 chat 通路关闭隐式传输重试：即使 ASSERTBOARD_LLM_RETRIES=5，503 也只发 1 次 HTTP POST
        import io
        import urllib.error
        from unittest import mock

        http_calls = []

        def fake_urlopen(req, timeout=None):
            http_calls.append(req)
            raise urllib.error.HTTPError(
                req.full_url, 503, "Service Unavailable", hdrs=None,
                fp=io.BytesIO(b'{"error":"backend down key=sk-http-secret"}'),
            )

        env = {
            k: v for k, v in os.environ.items()
            if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")
        }
        env["DEEPSEEK_API_KEY"] = "sk-http-secret"
        env["ASSERTBOARD_LLM_RETRIES"] = "5"
        with mock.patch.dict(os.environ, env, clear=True), mock.patch(
            "assertboard.llm.provider.urllib.request.urlopen", side_effect=fake_urlopen
        ):
            out_http = review_one(make_result(), None, [R1], timeout=3, max_tokens=64)[0]
        self.assertFalse(out_http.ok)
        self.assertEqual(len(http_calls), 1, "内置 chat 不应在 503 时隐式重试放大 HTTP 请求数")
        self.assertNotIn("sk-http-secret", out_http.error)

    def test_usage_and_elapsed_recorded(self):
        call = self._fake_call([resp("FAIL")])
        outs = review_one(make_result(), None, [R1, R2], call=call)
        self.assertEqual(outs[0].elapsed_ms, 12)
        self.assertEqual(outs[0].usage["total_tokens"], 100)

    def test_invalid_response_records_error_with_usage(self):
        call = self._fake_call(["不是 JSON"])
        outs = review_one(make_result(), None, [R1, R2], call=call)
        self.assertFalse(outs[0].ok)
        self.assertEqual(outs[0].usage["total_tokens"], 100)


class TestSelectResults(unittest.TestCase):
    def setUp(self):
        self.report = Report(case="t")
        self.report.add(make_result("A-1", Verdict.PASS))
        self.report.add(make_result("A-2", Verdict.FAIL))
        self.report.add(make_result("A-3", Verdict.UNVERIFIABLE))

    def test_default_scope_is_non_pass(self):
        ids = [r.assertion_id for r in select_results(self.report)]
        self.assertEqual(ids, ["A-2", "A-3"])

    def test_scope_all(self):
        self.assertEqual(len(select_results(self.report, scope="all")), 3)

    def test_explicit_ids(self):
        ids = [r.assertion_id for r in select_results(self.report, ids=["A-1"])]
        self.assertEqual(ids, ["A-1"])

    def test_unknown_id_rejected(self):
        with self.assertRaises(CrosscheckError) as cm:
            select_results(self.report, ids=["A-9"])
        self.assertIn("A-9", str(cm.exception))

    def test_unknown_scope_rejected(self):
        with self.assertRaises(CrosscheckError):
            select_results(self.report, scope="everything")
        # 批次 AE：ids 非序列、裸字符串、不可哈希元素或非字符串项统一抛 CrosscheckError，不抛裸 TypeError
        for bad_ids in (
            "A-1", "", 123, [["A-1"]], [{"id": "A-1"}], [123], [None], ["  "], ["A-1", 5],
        ):
            with self.subTest(bad_ids=repr(bad_ids)[:60]):
                with self.assertRaises(CrosscheckError):
                    select_results(self.report, ids=bad_ids)
        self.assertEqual([r.assertion_id for r in select_results(self.report, ids=("A-2",))], ["A-2"])
        self.assertEqual([r.assertion_id for r in select_results(self.report, ids={"A-3"})], ["A-3"])

        # 批次 AK：空 ids 序列拒绝静默放大为按 scope 全选；scope / manifest / reviewer 非字符串健壮抛 CrosscheckError
        with self.assertRaisesRegex(CrosscheckError, "ids 不能为空序列"):
            select_results(self.report, ids=[])
        with self.assertRaises(CrosscheckError):
            select_results(self.report, scope=10 ** 5000)

        import tempfile as _tf_ak
        from pathlib import Path as _Path_ak
        from assertboard.crosscheck import parse_probe_reviewers, reviewers_from_manifest

        for bad_rev in (10 ** 5000, 123, [123, "deepseek/deepseek-chat"], [None]):
            with self.assertRaises(CrosscheckError):
                parse_probe_reviewers(bad_rev)
        with self.assertRaises(CrosscheckError):
            reviewers_from_manifest(10 ** 5000)
        with _tf_ak.TemporaryDirectory() as td_m:
            mp = _Path_ak(td_m) / "manifest.json"
            mp.write_text(json.dumps({"reviewers": [123]}), encoding="utf-8")
            with self.assertRaisesRegex(CrosscheckError, "必须是非空字符串"):
                reviewers_from_manifest(str(mp))
            mp.write_text('{"reviewers": [' + ("9" * 5000) + "]}'", encoding="utf-8")
            with self.assertRaises(CrosscheckError):
                reviewers_from_manifest(str(mp))


class TestRunCrosscheck(unittest.TestCase):
    def test_malformed_fixture_shapes_raise_crosscheck_error(self):
        with self.assertRaises(CrosscheckError):
            run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=["bad"])
        with self.assertRaises(CrosscheckError):
            run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], fixture={"B1-3": "oops"})
        with self.assertRaises(CrosscheckError):
            run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], fixture={"B1-3": []})

    def test_invalid_run_limits_rejected_before_work(self):
        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        cases = [
            ({"timeout": float("nan")}, "timeout"),
            ({"timeout": float("inf")}, "timeout"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": True}, "timeout"),
            ({"max_tokens": 0}, "max_tokens"),
            ({"max_tokens": True}, "max_tokens"),
            ({"workers": -1}, "workers"),
            ({"retries": -1}, "retries"),
            ({"retry_delay": float("nan")}, "retry_delay"),
            ({"retry_delay": -1}, "retry_delay"),
            ({"max_calls": -1}, "max_calls"),
        ]
        for kwargs, needle in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(CrosscheckError, needle):
                    run_crosscheck(
                        CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture, **kwargs
                    )

    def test_reviewer_list_and_blind_validated_before_work(self):
        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}

        bad_reviewers = [
            ([], "至少需要 2 个复核员"),
            ([R1], "至少需要 2 个复核员"),
            ("not-a-list", "复核员列表"),
            ([R1, R1], "复核员重复"),
            ([R1, object()], "Reviewer 对象"),
            ([Reviewer("", "m"), R2], "不能为空"),
            ([Reviewer("deepseek", "  "), R2], "不能为空"),
        ]
        for reviewers, needle in bad_reviewers:
            with self.subTest(reviewers=reviewers):
                with self.assertRaisesRegex(CrosscheckError, needle):
                    run_crosscheck(
                        CASE, reviewers=reviewers, ids=["B1-3"], fixture=fixture
                    )

        with self.assertRaisesRegex(CrosscheckError, "blind 必须是布尔值"):
            run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3"],
                fixture=fixture,
                blind="yes",
            )

    def test_fixture_mode_marks_no_real_calls(self):
        fixture = {
            "B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")},
        }
        study = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture
        )
        self.assertEqual(study["mode"], "fixture")
        self.assertEqual(study["real_model_calls"], 0)
        self.assertEqual(study["summary"]["consensus"], 1)
        self.assertEqual(study["summary"]["escalated"], 0)

    def test_fixture_dispute_escalates(self):
        fixture = {
            "B1-3": {R1.name: resp("FAIL"), R2.name: resp("PASS", "属性可能来自替代料")},
        }
        study = run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture)
        self.assertEqual(study["summary"]["disputed"], 1)
        self.assertEqual(study["summary"]["escalated"], 1)
        self.assertEqual(study["items"][0]["engine_verdict"], "FAIL")

    def test_live_mode_counts_real_calls(self):
        def call(messages, **kw):
            return ChatResult(resp("FAIL"), kw.get("model", ""), kw.get("provider", ""), 1, {})

        study = run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], call=call)
        self.assertEqual(study["mode"], "live")
        self.assertEqual(study["real_model_calls"], 2)

    def test_error_assertion_skipped_without_calling_model(self):
        """引擎判 ERROR 的项不得调用模型（模型同样拿不到可用证据）。"""
        called = []

        def call(messages, **kw):
            called.append(kw)
            return ChatResult(resp("FAIL"), "m", "p", 1, {})

        report = Report(case="t")
        report.add(make_result("E-1", Verdict.ERROR))
        study = run_crosscheck(
            CASE, reviewers=[R1, R2], report=report, ids=["E-1"], call=call
        )
        self.assertEqual(called, [])
        self.assertEqual(study["summary"]["skipped"], 1)
        self.assertEqual(study["real_model_calls"], 0)

        # 批次 BH：引擎 ERROR 跳过项同样携带 spec_sha256 / messages_sha256 / intent_source 键，
        # 真实断言 ID 的 spec_sha256 非空，与正常 item 结构一致（仍绝不发模型请求）。
        from assertboard.cli import study_to_record as _s2r_bh

        report_bh = Report(case="t")
        report_bh.add(make_result("B1-3", Verdict.ERROR))
        called_bh = []
        study_bh = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            report=report_bh,
            ids=["B1-3"],
            call=lambda messages, **kw: called_bh.append(kw),
        )
        self.assertEqual(called_bh, [])
        self.assertEqual(study_bh["summary"]["skipped"], 1)
        item_bh = study_bh["items"][0]
        self.assertEqual(item_bh["outcome"], OUTCOME_SKIPPED)
        self.assertTrue(item_bh["spec_sha256"])
        self.assertEqual(item_bh["messages_sha256"], "")
        self.assertIn("intent_source", item_bh)
        self.assertEqual(
            _s2r_bh(study_bh)["assertion_specs_sha256"]["B1-3"],
            item_bh["spec_sha256"],
        )

    def test_intent_source_attached(self):
        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        study = run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture)
        self.assertTrue(study["items"][0]["intent_source"])

    def test_default_scope_reviews_case1_non_pass(self):
        """案例 1 的非 PASS 项应全部进入复核范围（9 FAIL + 7 UNVERIFIABLE；B1-27 自 2026-12-16 改判 UNVERIFIABLE）。"""
        def call(messages, **kw):
            return ChatResult(resp("FAIL"), "m", "p", 1, {})

        study = run_crosscheck(CASE, reviewers=[R1, R2], call=call)
        self.assertEqual(study["summary"]["reviewed"], 16)


class TestRenderReport(unittest.TestCase):
    def _study(self, mode="fixture"):
        fixture = {
            "B1-3": {R1.name: resp("FAIL"), R2.name: resp("PASS", "可能是替代料")},
            "B2-5": {R1.name: resp("UNVERIFIABLE"), R2.name: {"error": "HTTP 429"}},
        }
        return run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3", "B2-5"], fixture=fixture
        )

    def test_fixture_warning_present(self):
        md = render_report(self._study())
        self.assertIn("夹具模式", md)
        self.assertIn("不得作为模型运行记录", md)

    def test_escalation_section_present(self):
        md = render_report(self._study())
        self.assertIn("升级为人工复核", md)
        self.assertIn("不因模型结论改变", md)

    def test_failed_reviewer_shown(self):
        md = render_report(self._study())
        self.assertIn("失败复核员", md)
        self.assertIn("429", md)

    def test_limits_section_present(self):
        md = render_report(self._study())
        self.assertIn("不替代取证", md)
        self.assertIn("一致不等于正确", md)


class TestCli(unittest.TestCase):
    def _run(self, argv):
        from assertboard.cli import main

        return main(argv)

    def test_invalid_limits_exit_2_before_any_model_call(self):
        from unittest import mock as _mock_limits

        with _mock_limits.patch("assertboard.crosscheck.chat") as chat_limits_mock:
            for extra in (
                ["--timeout", "nan"],
                ["--timeout", "0"],
                ["--max-tokens", "0"],
                ["--max-tokens", "-5"],
                ["--workers", "-1"],
                ["--retries", "-1"],
                ["--retry-delay", "nan"],
                ["--max-calls", "-1"],
            ):
                with self.subTest(extra=extra):
                    code = self._run(
                        [
                            "crosscheck", CASE,
                            "--reviewer", "deepseek/deepseek-chat",
                            "--reviewer", "zeoapi/gpt-6.2-astra",
                            "--quiet",
                            *extra,
                        ]
                    )
                    self.assertEqual(code, 2)
            chat_limits_mock.assert_not_called()

        # 输出路径互斥：--json/--md/--record 两两撞路径、--resume 撞 --record 都在调用前返回 2 且不覆盖原文件
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            shared = os.path.join(td, "shared.out")
            with open(shared, "w", encoding="utf-8") as f:
                f.write("SENTINEL-DO-NOT-CLOBBER")
            base = [
                "crosscheck", CASE,
                "--reviewer", "deepseek/deepseek-chat",
                "--reviewer", "zeoapi/gpt-6.2-astra",
                "--ids", "B1-1a", "--quiet",
            ]
            collide_sets = [
                ["--json", shared, "--record", shared],
                ["--json", shared, "--md", shared],
                ["--json", shared, "--record", os.path.join(td, ".", "shared.out")],
                ["--md", shared, "--record", shared],
                ["--resume", shared, "--record", shared],
                ["--resume", shared, "--md", shared],
            ]
            with mock.patch("assertboard.crosscheck.chat") as chat_mock:
                for extra in collide_sets:
                    with self.subTest(collide=extra[0]):
                        self.assertEqual(self._run(base + extra), 2)
                chat_mock.assert_not_called()
            with open(shared, encoding="utf-8") as f:
                self.assertEqual(f.read(), "SENTINEL-DO-NOT-CLOBBER")

            # 输入保护：不得覆盖 --assertions / --responses 输入文件，也不得把任何输出写进案例目录内
            custom_af = os.path.join(td, "custom-assertions.json")
            with open(custom_af, "w", encoding="utf-8") as f:
                f.write("SENTINEL-AF-DO-NOT-CLOBBER")
            fixp = os.path.join(td, "fix-responses.json")
            with open(fixp, "w", encoding="utf-8") as f:
                f.write('{"keep": "SENTINEL-FIXTURE"}')
            case_abs = os.path.abspath(CASE)
            input_protect_sets = [
                ["--assertions", custom_af, "--json", custom_af],
                ["--assertions", custom_af, "--record", custom_af],
                ["--responses", fixp, "--json", fixp],
                ["--responses", fixp, "--md", fixp],
                ["--json", os.path.join(case_abs, "new-study.json")],
                ["--md", os.path.join(case_abs, "sub", "report.md")],
                ["--record", os.path.join(case_abs, "assertions.json")],
            ]
            with mock.patch("assertboard.crosscheck.chat") as chat_mock:
                for extra in input_protect_sets:
                    with self.subTest(protect=extra[0]):
                        self.assertEqual(self._run(base + extra), 2)
                chat_mock.assert_not_called()
            with open(custom_af, encoding="utf-8") as f:
                self.assertEqual(f.read(), "SENTINEL-AF-DO-NOT-CLOBBER")
            with open(fixp, encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"keep": "SENTINEL-FIXTURE"}')
            self.assertFalse(os.path.exists(os.path.join(case_abs, "new-study.json")))

            # 白名单：--resume 与 --json 同路径原地续跑 study JSON 是允许的（原子替换）
            inplace = os.path.join(td, "inplace-study.json")

            def ev_call(messages, **kw):
                ev = ev_call.verdict
                return ChatResult(resp(ev, "复核结论与证据一致"), kw["model"], kw["provider"], 5, {})

            ev_call.verdict = "PASS"
            with mock.patch("assertboard.crosscheck.chat", side_effect=ev_call):
                self._run(
                    [
                        "crosscheck", CASE,
                        "--reviewer", "deepseek/deepseek-chat",
                        "--reviewer", "zeoapi/gpt-6.2-astra",
                        "--ids", "B1-1a", "--quiet",
                        "--json", inplace,
                    ]
                )
            with open(inplace, encoding="utf-8") as f:
                st_saved = json.load(f)
            ev_call.verdict = st_saved["items"][0]["engine_verdict"]

            with mock.patch("assertboard.crosscheck.chat", side_effect=ev_call):
                rc_inplace = self._run(
                    [
                        "crosscheck", CASE,
                        "--reviewer", "deepseek/deepseek-chat",
                        "--reviewer", "zeoapi/gpt-6.2-astra",
                        "--ids", "B1-1a", "--quiet",
                        "--resume", inplace, "--json", inplace,
                    ]
                )
            self.assertIn(rc_inplace, (0, 1))
            self.assertNotEqual(rc_inplace, 2)
            with open(inplace, encoding="utf-8") as f:
                st_after = json.load(f)
            self.assertIn("resume", st_after)

            # 批次 AK：--ids " , " 显式空选择拒绝静默放大，不调用 run_crosscheck
            with mock.patch("assertboard.crosscheck.run_crosscheck") as rc_mock:
                for blank_ids in (" , ", "", "   "):
                    self.assertEqual(
                        self._run([
                            "crosscheck", CASE,
                            "--reviewer", "deepseek/deepseek-chat",
                            "--reviewer", "zeoapi/gpt-6.2-astra",
                            "--ids", blank_ids, "--quiet",
                        ]),
                        2,
                    )
                rc_mock.assert_not_called()

    def test_single_reviewer_exits_2(self):
        code = self._run(
            ["crosscheck", CASE, "--reviewer", "deepseek/deepseek-chat", "--quiet"]
        )
        self.assertEqual(code, 2)

    def test_missing_case_dir_exits_2(self):
        code = self._run(
            [
                "crosscheck", "cases/nope",
                "--reviewer", "deepseek/deepseek-chat",
                "--reviewer", "zeoapi/gpt-6.2-astra",
                "--quiet",
            ]
        )
        self.assertEqual(code, 2)

    def test_unknown_id_exits_2(self):
        code = self._run(
            [
                "crosscheck", CASE,
                "--reviewer", "deepseek/deepseek-chat",
                "--reviewer", "zeoapi/gpt-6.2-astra",
                "--ids", "Z-99",
                "--quiet",
            ]
        )
        self.assertEqual(code, 2)

    def test_missing_fixture_file_exits_2(self):
        code = self._run(
            [
                "crosscheck", CASE,
                "--reviewer", "deepseek/deepseek-chat",
                "--reviewer", "zeoapi/gpt-6.2-astra",
                "--responses", "no/such/file.json",
                "--quiet",
            ]
        )
        self.assertEqual(code, 2)

    def test_fixture_path_is_directory_exits_2(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = self._run(
                [
                    "crosscheck", CASE,
                    "--reviewer", "deepseek/deepseek-chat",
                    "--reviewer", "zeoapi/gpt-6.2-astra",
                    "--responses", td,
                    "--quiet",
                ]
            )
        self.assertEqual(code, 2)

    def test_unwritable_output_path_fails_before_model_calls(self):
        import tempfile
        from unittest.mock import patch

        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        with tempfile.TemporaryDirectory() as td:
            with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False, encoding="utf-8"
            ) as f:
                json.dump(fixture, f, ensure_ascii=False)
                path = f.name
            try:
                for flag in ("--json", "--md", "--record"):
                    with self.subTest(flag=flag):
                        with patch(
                            "assertboard.crosscheck.run_crosscheck",
                            side_effect=AssertionError("should not be called"),
                        ):
                            code = self._run(
                                [
                                    "crosscheck", CASE,
                                    "--reviewer", "deepseek/deepseek-chat",
                                    "--reviewer", "zeoapi/gpt-6.2-astra",
                                    "--responses", path,
                                    "--ids", "B1-3",
                                    flag, td,
                                    "--quiet",
                                ]
                            )
                        self.assertEqual(code, 2)
            finally:
                os.unlink(path)

    def test_fixture_all_consensus_exits_0(self):
        import tempfile

        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(fixture, f, ensure_ascii=False)
            path = f.name
        try:
            code = self._run(
                [
                    "crosscheck", CASE,
                    "--reviewer", "deepseek/deepseek-chat",
                    "--reviewer", "zeoapi/gpt-6.2-astra",
                    "--responses", path,
                    "--ids", "B1-3",
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)
        finally:
            os.unlink(path)

    def test_malformed_fixture_entry_exits_2(self):
        import tempfile

        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump({"B1-3": "oops"}, f, ensure_ascii=False)
            path = f.name
        try:
            code = self._run(
                [
                    "crosscheck", CASE,
                    "--reviewer", "deepseek/deepseek-chat",
                    "--reviewer", "zeoapi/gpt-6.2-astra",
                    "--responses", path,
                    "--ids", "B1-3",
                    "--quiet",
                ]
            )
            self.assertEqual(code, 2)
        finally:
            os.unlink(path)

    def test_fixture_escalation_exits_1(self):
        import tempfile

        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("PASS")}}
        with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        ) as f:
            json.dump(fixture, f, ensure_ascii=False)
            path = f.name
        try:
            code = self._run(
                [
                    "crosscheck", CASE,
                    "--reviewer", "deepseek/deepseek-chat",
                    "--reviewer", "zeoapi/gpt-6.2-astra",
                    "--responses", path,
                    "--ids", "B1-3",
                    "--quiet",
                ]
            )
            self.assertEqual(code, 1)
        finally:
            os.unlink(path)


class TestBlindCrosscheck(unittest.TestCase):
    def test_blind_messages_never_leak_engine_verdict_violations_or_evidence(self):
        a = Assertion.from_dict(
            {
                "id": "T-BLIND",
                "kind": "component_value",
                "description": "R5 阻值应为 220Ω",
                "source": "intent.md 第 2 节",
                "params": {"designator": "R5", "expected": "220Ω"},
            }
        )
        r = make_result(
            aid="T-BLIND",
            verdict=Verdict.FAIL,
            evidence="SECRET_ENGINE_EVIDENCE_MARKER",
            note="SECRET_ENGINE_NOTE_MARKER",
        )
        r.violations.append(
            Violation(designator="R5", expected="220Ω", actual="SECRET_VIOLATION_ACTUAL")
        )
        msgs = build_blind_messages(r, a, "# 工程数据摘要\n- R5: Value=100Ω")
        blob = json.dumps(msgs, ensure_ascii=False)
        self.assertIn("T-BLIND", blob)
        self.assertIn("intent.md 第 2 节", blob)
        self.assertIn("Value=100Ω", blob)
        self.assertNotIn("engine_verdict", blob)
        self.assertNotIn("SECRET_ENGINE_EVIDENCE_MARKER", blob)
        self.assertNotIn("SECRET_ENGINE_NOTE_MARKER", blob)
        self.assertNotIn("SECRET_VIOLATION_ACTUAL", blob)

        # 批次 R 补充：含密钥的摘要/意图/参数在构造提示词时脱敏，messages_sha256 与线上实收一致
        import hashlib as _hl_r
        from unittest import mock as _mock_cr
        from assertboard.baseline import build_messages as _baseline_msgs_r
        from assertboard.crosscheck import build_messages as _plain_msgs_r, _make_outcome as _mk_out_r
        from assertboard.crosscheck import BLIND_SYSTEM_PROMPT as _blind_sys_r

        env_secret = "relayPromptSecret777888999"
        with _mock_cr.patch.dict(os.environ, {"ZEOAPI_API_KEY": env_secret}, clear=False):
            a_leak = Assertion.from_dict({
                "id": "T-LEAK",
                "kind": "component_value",
                "description": f"备注里误贴了 key={env_secret}",
                "source": "intent.md 第 3 节 api_key=abcdef1234567890",
                "params": {"note": f"token {env_secret}", "value": 100},
            })
            r_leak = make_result(
                aid="T-LEAK", verdict=Verdict.PASS,
                evidence=f"evidence {env_secret}", note="sk-99887766554433221100",
            )
            clean_digest = "# 工程数据摘要\n- R5: 220Ω"
            bmsgs = build_blind_messages(
                r_leak, a_leak, clean_digest + f"\n注释 {env_secret}", "意图含 Bearer tok9876543210abcd"
            )
            bmsgs_again = build_blind_messages(
                r_leak, a_leak, clean_digest + f"\n注释 {env_secret}", "意图含 Bearer tok9876543210abcd"
            )
            self.assertEqual(bmsgs, bmsgs_again)
            b_blob = json.dumps(bmsgs, ensure_ascii=False)
            for leaked in (env_secret, "abcdef1234567890", "tok9876543210abcd", "sk-99887766554433221100"):
                self.assertNotIn(leaked, b_blob)
            self.assertIn("220Ω", b_blob)
            self.assertEqual(bmsgs[0]["content"], _blind_sys_r)

            # 不含密钥的提示词输出保持稳定且不带脱敏哨兵
            clean_r = make_result(aid="T-CLEAN", verdict=Verdict.PASS, evidence="R5=220Ω", note="")
            clean_a = Assertion.from_dict({
                "id": "T-CLEAN", "kind": "component_value", "description": "R5 阻值",
                "source": "intent.md 第 1 节", "params": {"designator": "R5"},
            })
            cm1 = build_blind_messages(clean_r, clean_a, clean_digest)
            cm2 = build_blind_messages(clean_r, clean_a, clean_digest)
            self.assertEqual(cm1, cm2)
            self.assertNotIn("REDACTED", json.dumps(cm1, ensure_ascii=False))

            # 非盲提示词 evidence / violations / note 亦脱敏
            pmsgs = _plain_msgs_r(r_leak, a_leak)
            self.assertNotIn(env_secret, json.dumps(pmsgs, ensure_ascii=False))

            # baseline 单模型提示词亦脱敏且干净文本零漂移
            b_base = _baseline_msgs_r(f"设计意图含 {env_secret}", clean_digest)
            self.assertNotIn(env_secret, json.dumps(b_base, ensure_ascii=False))
            self.assertIn(clean_digest, b_base[1]["content"])

            # 模型理由回显密钥时，落盘 reason/conflict_hint 在归档前脱敏
            oc_leak = _mk_out_r("p/m", {
                "verdict": "FAIL",
                "reason": f"结论不成立，见配置 {env_secret} 与 sk-11112222333344445555",
                "confidence": "high",
            })
            self.assertNotIn(env_secret, oc_leak.reason)
            self.assertNotIn("sk-11112222333344445555", oc_leak.reason)
            self.assertIn("***REDACTED***", oc_leak.reason)

        # 端到端：构造带密钥的 intent_excerpt 跑 run_crosscheck，验证 study 落盘无密钥且 messages_sha256==实收消息哈希
        wire_hash_by_aid = {}
        received_blob_all = []

        def capture_call_r(messages, *, provider, model, **kwargs):
            payload_part = (
                messages[1]["content"]
                .split("## 待独立判定的断言\n\n", 1)[1]
                .split("\n\n## 原始工程数据摘要", 1)[0]
            )
            aid = json.loads(payload_part)["assertion"]["id"]
            canon = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            wire_hash_by_aid.setdefault(aid, set()).add(_hl_r.sha256(canon.encode("utf-8")).hexdigest())
            received_blob_all.append(json.dumps(messages, ensure_ascii=False))
            return ChatResult(
                content=resp("PASS", "参数核对一致结论成立"),
                model=model, provider=provider, elapsed_ms=3,
            )

        with _mock_cr.patch(
            "assertboard.crosscheck.extract_intent_excerpt",
            return_value="设计约束要求 Authorization: Bearer intentSecretBearer777777 与 api_key=intentKey123456789",
        ), _mock_cr.patch.dict(os.environ, {"CUSTOM_R_API_KEY": env_secret}):
            for wcount in (1, 4):
                wire_hash_by_aid.clear()
                received_blob_all.clear()
                st_r = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-3"],
                    call=capture_call_r, blind=True, workers=wcount, retries=0,
                    conflict_recheck=False, max_calls=20,
                )
                self.assertTrue(wire_hash_by_aid)
                self.assertTrue(received_blob_all)
                for blob_r in received_blob_all:
                    self.assertNotIn("intentSecretBearer777777", blob_r)
                    self.assertNotIn("intentKey123456789", blob_r)
                for it_r in st_r["items"]:
                    if it_r["id"] in wire_hash_by_aid:
                        self.assertIn(it_r["messages_sha256"], wire_hash_by_aid[it_r["id"]])

    def test_blind_run_sends_only_digest_and_never_flips_engine_verdict(self):
        seen_prompts: list[str] = []

        def fake_call(messages, *, provider, model, **kwargs):
            seen_prompts.append(json.dumps(messages, ensure_ascii=False))
            return ChatResult(
                content=resp("PASS", "摘要显示满足要求"),
                model=model,
                provider=provider,
                elapsed_ms=5,
            )

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=fake_call,
            blind=True,
        )
        self.assertTrue(study["blind"])
        self.assertEqual(study["prompt_version"], BLIND_PROMPT_VERSION)
        self.assertEqual(study["prompt_sha256"], prompt_fingerprint(blind=True))
        self.assertTrue(study.get("digest_sha256"))
        self.assertEqual(len(seen_prompts), 2)
        for blob in seen_prompts:
            self.assertNotIn("engine_verdict", blob)
            self.assertNotIn("violations", blob)
            self.assertIn("# 工程数据摘要", blob)
        # B1-3 is FAIL in breath-led; blind reviewers saying PASS must escalate without flipping engine verdict
        item = study["items"][0]
        self.assertEqual(item["engine_verdict"], "FAIL")
        self.assertEqual(item["outcome"], OUTCOME_DISPUTED)
        self.assertTrue(item["escalated"])
        md = render_report(study)
        self.assertIn("盲审模式：是", md)

    def test_blind_digest_supports_partial_case_layout(self):
        partial_case = os.path.join(os.path.dirname(CASE), "upstream-rc-filter")
        with open(os.path.join(partial_case, "assertions.json"), encoding="utf-8") as f:
            meta = json.load(f)
        digest = build_blind_digest(partial_case, meta.get("project"))
        self.assertIn("网表", digest)
        self.assertIn("PCB", digest)
        self.assertIn("未提供的数据", digest)

    def test_cli_blind_flag_works_with_fixture(self):
        import tempfile
        from assertboard.cli import main

        fixture = {"B1-3": {R1.name: resp("FAIL", "阻值不符"), R2.name: resp("FAIL", "阻值不符")}}
        with tempfile.TemporaryDirectory() as tmp:
            fx = os.path.join(tmp, "fx.json")
            out_json = os.path.join(tmp, "out.json")
            with open(fx, "w", encoding="utf-8") as f:
                json.dump(fixture, f, ensure_ascii=False)
            code = main(
                [
                    "crosscheck", CASE,
                    "--reviewer", R1.name,
                    "--reviewer", R2.name,
                    "--responses", fx,
                    "--ids", "B1-3",
                    "--blind",
                    "--json", out_json,
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)
            with open(out_json, encoding="utf-8") as f:
                saved = json.load(f)
            self.assertTrue(saved["blind"])
            self.assertEqual(saved["prompt_version"], BLIND_PROMPT_VERSION)

            # GBK 管道/重定向场景（未开 PYTHONUTF8 的 Windows）：⚠️ 等 GBK 无法编码的字符
            # 必须被替换输出，而不是抛 UnicodeEncodeError 把整条 crosscheck CLI 命令打断。
            import io
            from unittest import mock

            buf = io.BytesIO()
            gbk_out = io.TextIOWrapper(buf, encoding="gbk", errors="strict")
            try:
                with mock.patch("sys.stdout", gbk_out), mock.patch("sys.stderr", gbk_out):
                    code_gbk = main(
                        [
                            "crosscheck", CASE,
                            "--reviewer", R1.name,
                            "--reviewer", R2.name,
                            "--responses", fx,
                            "--ids", "B1-3",
                            "--blind",
                        ]
                    )
            finally:
                gbk_out.flush()
            self.assertEqual(code_gbk, 0)
            gbk_text = buf.getvalue().decode("gbk")
            self.assertIn("夹具模式", gbk_text)
            self.assertNotIn("\u26a0", gbk_text)

            # 批次 BK：实验脚本 tools/exp_decoupling_distance.py 的 main() 在 GBK 管道下
            # 同样不得因 r['role'] 含「↔」(U+2194) 抛 UnicodeEncodeError（harden_stdio_encoding 兜底）。
            import importlib.util as _ilu_bk
            from pathlib import Path as _PathBk

            _exp_path_bk = _PathBk(__file__).resolve().parents[1] / "tools" / "exp_decoupling_distance.py"
            _spec_bk = _ilu_bk.spec_from_file_location("_exp_decoupling_distance_bk", _exp_path_bk)
            _exp_mod_bk = _ilu_bk.module_from_spec(_spec_bk)
            _spec_bk.loader.exec_module(_exp_mod_bk)
            import tempfile as _tempfile_bk

            with _tempfile_bk.TemporaryDirectory() as _td_bk:
                _buf_bk = io.BytesIO()
                _gbk_bk = io.TextIOWrapper(_buf_bk, encoding="gbk", errors="strict")
                try:
                    with mock.patch("sys.stdout", _gbk_bk), mock.patch("sys.stderr", _gbk_bk), \
                            mock.patch.object(
                                sys,
                                "argv",
                                [
                                    "exp_decoupling_distance.py",
                                    "--json",
                                    os.path.join(_td_bk, "result.json"),
                                    "--md",
                                    os.path.join(_td_bk, "report.md"),
                                ],
                            ):
                        _rc_bk = _exp_mod_bk.main()
                finally:
                    _gbk_bk.flush()
                _txt_bk = _buf_bk.getvalue().decode("gbk")
            self.assertEqual(_rc_bk, 0)
            self.assertIn("结果已写入", _txt_bk)
            self.assertNotIn("\u2194", _txt_bk)


class TestReviewerRetries(unittest.TestCase):
    def test_review_one_retries_failed_reviewer_then_succeeds(self):
        calls: dict[str, int] = {R1.name: 0, R2.name: 0}

        def call(messages, **kw):
            name = f"{kw['provider']}/{kw['model']}"
            calls[name] += 1
            if name == R1.name and calls[name] == 1:
                return ChatResult(
                    content="不是 JSON",
                    model=kw["model"],
                    provider=kw["provider"],
                    elapsed_ms=5,
                    usage={"prompt_tokens": 3, "completion_tokens": 0, "total_tokens": 3},
                )
            return ChatResult(
                content=resp("FAIL"),
                model=kw["model"],
                provider=kw["provider"],
                elapsed_ms=12,
                usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            )

        outs = review_one(
            make_result(), None, [R1, R2], call=call, retries=1, retry_delay=0.0
        )
        self.assertTrue(all(o.ok for o in outs))
        self.assertEqual(calls[R1.name], 2)
        self.assertEqual(calls[R2.name], 1)
        self.assertEqual(outs[0].attempts, 2)
        self.assertEqual(len(outs[0].previous_errors), 1)
        self.assertIn("JSON", outs[0].previous_errors[0])
        self.assertEqual(outs[0].elapsed_ms, 17)
        self.assertEqual(outs[0].usage["total_tokens"], 18)
        d = outs[0].to_dict()
        self.assertEqual(d["attempts"], 2)
        self.assertIn("JSON", d["previous_errors"][0])
        self.assertNotIn("attempts", outs[1].to_dict())
        self.assertNotIn("previous_errors", outs[1].to_dict())

    def test_retry_exhausted_keeps_final_error_and_retries_preserved(self):
        n = {"calls": 0}

        def call(messages, **kw):
            n["calls"] += 1
            raise LLMError(f"HTTP 429 第 {n['calls']} 次")

        outs = review_one(
            make_result(), None, [R1], call=call, retries=2, retry_delay=0.0
        )
        self.assertEqual(n["calls"], 3)
        self.assertFalse(outs[0].ok)
        self.assertEqual(outs[0].attempts, 3)
        self.assertEqual(len(outs[0].previous_errors), 2)
        self.assertIn("第 1 次", outs[0].previous_errors[0])
        self.assertIn("第 3 次", outs[0].error)

    def test_invalid_response_is_also_retried(self):
        n = {"calls": 0}

        def call(messages, **kw):
            n["calls"] += 1
            if n["calls"] == 1:
                return ChatResult("不是 JSON", "m", "p", 5, {"total_tokens": 7})
            return ChatResult(resp("FAIL"), "m", "p", 5, {"total_tokens": 7})

        outs = review_one(
            make_result(), None, [R1], call=call, retries=1, retry_delay=0.0
        )
        self.assertTrue(outs[0].ok)
        self.assertEqual(outs[0].attempts, 2)
        self.assertEqual(outs[0].usage["total_tokens"], 14)

    def test_run_crosscheck_counts_real_attempts_sequential_and_parallel(self):
        import threading

        for workers in (1, 2):
            calls: dict[str, int] = {R1.name: 0, R2.name: 0}
            lock = threading.Lock()

            def call(messages, _calls=calls, _lock=lock, **kw):
                name = f"{kw['provider']}/{kw['model']}"
                with _lock:
                    _calls[name] += 1
                    n = _calls[name]
                if name == R1.name and n == 1:
                    raise LLMError("HTTP 502 临时错误")
                return ChatResult(resp("FAIL"), kw["model"], kw["provider"], 10, {"total_tokens": 9})

            study = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3"],
                call=call,
                workers=workers,
                retries=1,
                retry_delay=0.0,
            )
            self.assertEqual(study["real_model_calls"], 3)
            self.assertEqual(study["summary"]["consensus"], 1)
            self.assertEqual(study["retry_policy"]["retries"], 1)
            self.assertEqual(study["retry_policy"]["mode"], "live")
            r1 = [r for r in study["items"][0]["reviews"] if r["reviewer"] == R1.name][0]
            self.assertEqual(r1["attempts"], 2)
            self.assertTrue(r1["previous_errors"])
            md = render_report(study)
            self.assertIn("重试策略", md)
            self.assertIn("真实模型调用次数 | 3", md)
            self.assertIn("（尝试 2 次）", md)

    def test_cli_passes_retry_flags_and_records_attempt_fields(self):
        import tempfile
        from assertboard.cli import main

        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        with tempfile.TemporaryDirectory() as tmp:
            fx = os.path.join(tmp, "fx.json")
            out_json = os.path.join(tmp, "out.json")
            rec_json = os.path.join(tmp, "rec.json")
            with open(fx, "w", encoding="utf-8") as f:
                json.dump(fixture, f, ensure_ascii=False)
            code = main(
                [
                    "crosscheck", CASE,
                    "--reviewer", R1.name,
                    "--reviewer", R2.name,
                    "--responses", fx,
                    "--ids", "B1-3",
                    "--retries", "2",
                    "--retry-delay", "0",
                    "--json", out_json,
                    "--record", rec_json,
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)
            with open(out_json, encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(saved["retry_policy"]["mode"], "fixture_ignored")
            self.assertEqual(saved["retry_policy"]["retries"], 2)
            with open(rec_json, encoding="utf-8") as f:
                rec = json.load(f)
            self.assertEqual(rec["retry_policy"]["retries"], 2)
            self.assertEqual(rec["calls"][0]["attempts"], 1)
            self.assertEqual(rec["calls"][0]["previous_errors"], [])

    def test_fixture_mode_ignores_retries(self):
        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        study = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3"], fixture=fixture, retries=3, retry_delay=0.0
        )
        self.assertEqual(study["real_model_calls"], 0)
        self.assertEqual(study["retry_policy"]["mode"], "fixture_ignored")
        self.assertIn("夹具模式忽略重试设置", render_report(study))


class TestIntentExcerptAndConflictRecheck(unittest.TestCase):
    def test_intent_excerpt_is_section_scoped_and_filters_verdict_words(self):
        from assertboard.crosscheck import extract_intent_excerpt

        dfm = os.path.join(os.path.dirname(CASE), "dfm-prod-min")
        excerpt = extract_intent_excerpt(dfm, "intent.md「电气意图」；24C02 数据手册引脚定义")
        self.assertIn("电气意图", excerpt)
        self.assertIn("U1 pin8 接 VCC", excerpt)
        self.assertNotIn("UNVERIFIABLE", excerpt)
        self.assertNotIn("PASS", excerpt)
        self.assertNotIn("FAIL", excerpt)
        self.assertEqual(extract_intent_excerpt(dfm, "无章节引用"), "")
        self.assertEqual(extract_intent_excerpt(dfm, ""), "")

    def test_intent_excerpt_returns_empty_when_intent_file_is_not_utf8(self):
        from assertboard.crosscheck import extract_intent_excerpt

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "intent.md"), "wb") as f:
                f.write(b"\xff\xfe\x00bad")
            self.assertEqual(extract_intent_excerpt(td, "intent.md「电气意图」"), "")

    def test_blind_messages_include_intent_excerpt_without_engine_verdict(self):
        r = make_result(verdict=Verdict.PASS)
        a = Assertion(id="T-1", kind="net_connectivity", description="全部引脚与意图一致",
                      source="intent.md「电气意图」", params={})
        msgs = build_blind_messages(r, a, "# 工程数据摘要\n事实", "## 电气意图\nU1 pin8 接 VCC")
        user = msgs[1]["content"]
        payload_text = user.split("## 待独立判定的断言\n\n", 1)[1].split("\n\n## 原始工程数据摘要", 1)[0]
        payload = json.loads(payload_text)
        self.assertEqual(payload["intent_excerpt"], "## 电气意图\nU1 pin8 接 VCC")
        self.assertNotIn("engine_verdict", payload)
        self.assertNotIn("violations", payload)

        # 批次 AO：非 str 摘要/意图输入清洗不抛 AttributeError，无判定泄漏
        _m_ao = build_blind_messages(r, None, engineering_digest=123, intent_excerpt=["意图行"])
        self.assertEqual(len(_m_ao), 2)
        self.assertIn("123", _m_ao[1]["content"])
        self.assertNotIn("engine_verdict", _m_ao[1]["content"])

        # 批次 AO：build_messages 兼容字符串型 verdict（无 .value 属性）与 Verdict 枚举一致
        import copy as _copy_ao
        from assertboard.crosscheck import build_messages as _bm_ao
        _r_str_ao = _copy_ao.copy(r)
        _r_str_ao.verdict = "PASS"
        _msg_str_ao = _bm_ao(_r_str_ao, a)
        self.assertIn('"engine_verdict": "PASS"', _msg_str_ao[1]["content"])
        self.assertEqual(_bm_ao(r, a), _bm_ao(r, a))

        # 批次 AO：盲审摘要回退路径在非 dict meta、超大整数路径参数与孤立代理下稳定可编码
        import os as _os_ao
        import shutil as _sh_ao
        import tempfile as _tf_ao
        from unittest import mock as _mock_ao
        from assertboard.baseline import BaselineError as _BE_ao
        from assertboard.crosscheck import build_blind_digest as _bbd_ao, extract_intent_excerpt as _eie_ao
        with _tf_ao.TemporaryDirectory() as _tmp_ao:
            _exp_ao = _os_ao.path.join(_tmp_ao, "export")
            _os_ao.makedirs(_exp_ao)
            _src_nl_ao = _os_ao.path.join(CASE, "export", "i2c-pullup-min-netlist.net")
            if not _os_ao.path.isfile(_src_nl_ao):
                _nl_dir_ao = _os_ao.path.join(CASE, "export")
                _src_nl_ao = _os_ao.path.join(
                    _nl_dir_ao, sorted(f for f in _os_ao.listdir(_nl_dir_ao) if f.endswith(".net"))[0]
                )
            _sh_ao.copy(_src_nl_ao, _os_ao.path.join(_exp_ao, "demo-netlist.net"))
            with _mock_ao.patch("assertboard.baseline.build_digest", side_effect=_BE_ao("no full")):
                _d1_ao = _bbd_ao(_tmp_ao, project_meta=["not", "dict"])
                _d2_ao = _bbd_ao(_tmp_ao, project_meta={"netlist": 10**5000, "pcb": 10**5000})
            self.assertIn("网表", _d1_ao)
            self.assertIn("未提供的数据", _d1_ao)
            self.assertEqual(_d1_ao, _d2_ao)
            _ = _d1_ao.encode("utf-8")

            # intent.md 只抽取「」章节且剔除 PASS/FAIL 判定词行；畸形参数干净返回
            with open(_os_ao.path.join(_tmp_ao, "intent.md"), "w", encoding="utf-8") as _f_ao:
                _f_ao.write("# 电气意图\n- U1 供电 3.3V\n- 结论 PASS 不进入盲审\n## 其他\n- 无关\n")
            _ex_ao = _eie_ao(_tmp_ao, "intent.md「电气意图」")
            self.assertIn("U1 供电 3.3V", _ex_ao)
            self.assertNotIn("不进入盲审", _ex_ao)
            self.assertEqual(_eie_ao(_tmp_ao, 123), "")
            self.assertEqual(_eie_ao(123, "「电气意图」"), "")
            self.assertIn("U1 供电 3.3V", _eie_ao(_tmp_ao, "「电气意图」", limit="bad"))

    def test_conflict_recheck_corrects_self_contradictory_review(self):
        n = {"calls": 0}

        def call(messages, **kw):
            n["calls"] += 1
            if n["calls"] == 1:
                return ChatResult(
                    resp("PASS", "违反要求，间距不足，不满足断言"), kw["model"], kw["provider"], 10,
                    {"total_tokens": 5},
                )
            self.assertEqual(messages[-1]["role"], "user")
            self.assertIn("疑似矛盾", messages[-1]["content"])
            return ChatResult(
                resp("PASS", "按 4.12 表最小净距 0.0361mm ≥ 0.01mm，断言成立"), kw["model"], kw["provider"], 20,
                {"total_tokens": 7},
            )

        out = review_one(
            make_result(verdict=Verdict.PASS), None, [R1], call=call, conflict_recheck=True
        )[0]
        self.assertEqual(n["calls"], 2)
        self.assertTrue(out.ok)
        self.assertEqual(out.attempts, 2)
        self.assertFalse(out.reason_conflict)
        self.assertEqual(out.elapsed_ms, 30)
        self.assertEqual(out.usage["total_tokens"], 12)
        self.assertEqual(out.conflict_initial["verdict"], "PASS")
        self.assertIn("违反要求", out.conflict_initial["reason"])
        d = out.to_dict()
        self.assertEqual(d["conflict_initial"]["verdict"], "PASS")

    def test_conflict_recheck_still_conflict_stays_flagged(self):
        def call(messages, **kw):
            return ChatResult(
                resp("PASS", "违反要求，不满足断言"), kw["model"], kw["provider"], 5,
                {"total_tokens": 2},
            )

        out = review_one(
            make_result(verdict=Verdict.PASS), None, [R1], call=call, conflict_recheck=True
        )[0]
        self.assertEqual(out.attempts, 2)
        self.assertTrue(out.reason_conflict)
        self.assertTrue(out.conflict_initial)
        item = summarize_item(make_result(verdict=Verdict.PASS), [out])
        self.assertTrue(item["suspect_reviewers"])

        # 矛盾复核阶段触发 402 配额不足也必须计入熔断，且该类结果被续跑视为不可复用
        def quota_on_recheck(messages, **kw):
            if any("矛盾" in m.get("content", "") for m in messages if m.get("role") == "user"):
                raise LLMError("HTTP 402: insufficient_quota")
            return ChatResult(
                resp("PASS", "违反要求，不满足"), kw["model"], kw["provider"], 5, {}
            )

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B1-21"],
            call=quota_on_recheck,
            conflict_recheck=True,
            retries=0,
            workers=1,
            max_calls=20,
        )
        self.assertTrue(study["quota_circuit_breaker"]["triggered"])
        self.assertEqual(study["real_model_calls"], 4)
        self.assertEqual(study["call_budget"]["used"], 4)
        second_reviews = study["items"][1]["reviews"]
        self.assertTrue(all(r.get("skipped_reason") == "quota_exhausted" for r in second_reviews))
        self.assertTrue(all(r.get("attempts") == 0 for r in second_reviews))
        first_reviews = study["items"][0]["reviews"]
        self.assertTrue(all(r.get("quota_exhausted") is True for r in first_reviews))

        import tempfile
        with tempfile.TemporaryDirectory() as td:
            prior_path = os.path.join(td, "prior.json")
            with open(prior_path, "w", encoding="utf-8") as f:
                json.dump(study, f, ensure_ascii=False)
            resumed = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3", "B1-21"],
                call=lambda m, **kw: ChatResult(resp("FAIL"), kw["model"], kw["provider"], 5, {}),
                resume_from=prior_path,
                conflict_recheck=False,
            )
        self.assertEqual(resumed["resume"]["reused"], 0)

    def test_run_crosscheck_conflict_recheck_counts_and_reports(self):
        n = {"calls": 0}

        def call(messages, **kw):
            n["calls"] += 1
            if n["calls"] == 1:
                return ChatResult(resp("PASS", "违反要求，不满足"), kw["model"], kw["provider"], 5, {})
            return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-1a"],
            call=call,
            conflict_recheck=True,
        )
        # R1 initial PASS with conflicting reason -> 1 recheck; R2 PASS clean
        self.assertEqual(n["calls"], 3)
        self.assertEqual(study["real_model_calls"], 3)
        self.assertEqual(study["conflict_recheck"]["mode"], "live")
        self.assertEqual(study["summary"]["consensus"], 1)
        self.assertIn("矛盾复核策略", render_report(study))

        import tempfile

        # 场景 1：初始成功、矛盾复核请求 500 失败（含旧版无 conflict_recheck_pending 字段兼容），
        # 下一轮 --resume 只补做 1 次 recheck，不重发初始提示词；全部澄清后再续跑则 0 新调用。
        for w in (1, 3):
            with self.subTest(workers=w), tempfile.TemporaryDirectory() as td:
                def call_a(messages, **kw):
                    if kw["model"] == R1.model:
                        if "请重新逐句核对理由与判定口径" in messages[-1]["content"]:
                            raise LLMError("HTTP 500 recheck backend error")
                        return ChatResult(resp("PASS", "违反要求，不满足"), kw["model"], kw["provider"], 5, {})
                    return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

                pA = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_a,
                    conflict_recheck=True, workers=w,
                )
                self.assertEqual(pA["real_model_calls"], 3)
                rva = next(r for r in pA["items"][0]["reviews"] if r["reviewer"] == R1.name)
                self.assertTrue(rva["ok"])
                self.assertTrue(rva.get("reason_conflict"))
                self.assertTrue(rva.get("conflict_recheck_pending"))

                legacy = json.loads(json.dumps(pA))
                legacy["items"][0]["reviews"][0].pop("conflict_recheck_pending", None)
                legacy_path = os.path.join(td, "legacy.json")
                with open(legacy_path, "w", encoding="utf-8") as f:
                    json.dump(legacy, f, ensure_ascii=False)

                calls_b: list[tuple[str, str]] = []

                def call_b(messages, _sink=calls_b, **kw):
                    _sink.append((kw["model"], messages[-1]["content"]))
                    return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

                pB = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_b,
                    conflict_recheck=True, resume_from=legacy_path, workers=w,
                )
                self.assertEqual(len(calls_b), 1)
                self.assertEqual(calls_b[0][0], R1.model)
                self.assertIn("请重新逐句核对理由与判定口径", calls_b[0][1])
                self.assertEqual(pB["real_model_calls"], 1)
                self.assertEqual(pB["resume"]["recheck_only"], 1)
                self.assertEqual(pB["resume"]["reused"], 1)
                rvb1 = next(r for r in pB["items"][0]["reviews"] if r["reviewer"] == R1.name)
                self.assertFalse(rvb1.get("reason_conflict", False))
                self.assertFalse(rvb1.get("conflict_recheck_pending", False))
                self.assertFalse(rvb1.get("reused", False))
                self.assertEqual(rvb1.get("attempts", 1), 1)
                self.assertEqual(rvb1["conflict_initial"]["reason"], "违反要求，不满足")

                passB_path = os.path.join(td, "passB.json")
                with open(passB_path, "w", encoding="utf-8") as f:
                    json.dump(pB, f, ensure_ascii=False)
                calls_c: list[str] = []

                def call_c(messages, _sink=calls_c, **kw):
                    _sink.append(kw["model"])
                    return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

                pC = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_c,
                    conflict_recheck=True, resume_from=passB_path, workers=w,
                )
                self.assertEqual(calls_c, [])
                self.assertEqual(pC["real_model_calls"], 0)
                self.assertEqual(pC["resume"]["reused"], 2)
                self.assertEqual(pC["resume"]["recheck_only"], 0)

        # 场景 2：--max-calls=1 只够初始调用时，预算截断的矛盾复核标记 pending，
        # 下一轮 --resume 对欠账员只补 recheck、对被预算跳过的复核员补初始调用，预算与 real_model_calls 闭合。
        with tempfile.TemporaryDirectory() as td:
            def call_d(messages, **kw):
                if kw["model"] == R1.model:
                    return ChatResult(resp("PASS", "违反要求，不满足"), kw["model"], kw["provider"], 5, {})
                return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

            pass1 = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_d,
                conflict_recheck=True, max_calls=1, workers=1,
            )
            self.assertEqual(pass1["real_model_calls"], 1)
            rv_d1 = next(r for r in pass1["items"][0]["reviews"] if r["reviewer"] == R1.name)
            self.assertTrue(rv_d1.get("conflict_recheck_pending"))
            self.assertIn("未发起矛盾复核", rv_d1.get("conflict_recheck_error", ""))

            p1_path = os.path.join(td, "p1.json")
            with open(p1_path, "w", encoding="utf-8") as f:
                json.dump(pass1, f, ensure_ascii=False)

            calls_e: list[tuple[str, str]] = []

            def call_e(messages, _sink=calls_e, **kw):
                _sink.append((kw["model"], messages[-1]["content"]))
                return ChatResult(resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {})

            pass2 = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_e,
                conflict_recheck=True, resume_from=p1_path, max_calls=5, workers=1,
            )
            self.assertEqual(pass2["real_model_calls"], 2)
            self.assertEqual(pass2["call_budget"]["used"], 2)
            self.assertEqual(pass2["resume"]["recheck_only"], 1)
            by_model = {}
            for m, txt in calls_e:
                by_model.setdefault(m, []).append(txt)
            self.assertEqual(len(by_model.get(R1.model, [])), 1)
            self.assertIn("请重新逐句核对理由与判定口径", by_model[R1.model][0])
            self.assertEqual(len(by_model.get(R2.model, [])), 1)
            self.assertNotIn("请重新逐句核对理由与判定口径", by_model[R2.model][0])

        # 场景 3：此前未开 --conflict-recheck 产生未澄清矛盾（conflict_initial 为空），
        # 补开 --conflict-recheck --resume 时只对该槽位补 recheck，其余正常槽位幂等复用；
        # 而已澄清过仍矛盾（conflict_initial 非空）的槽位续跑时 0 新调用，绝不反复重澄清。
        for w in (1, 3):
            with self.subTest(scenario3_workers=w), tempfile.TemporaryDirectory() as td:
                def call_uncl(messages, **kw):
                    if kw["model"] == R1.model:
                        return ChatResult(
                            resp("PASS", "违反要求，不满足"), kw["model"], kw["provider"], 5, {}
                        )
                    return ChatResult(
                        resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {}
                    )

                raw1 = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_uncl,
                    conflict_recheck=False, workers=w,
                )
                self.assertIsNone(
                    next(
                        r for r in raw1["items"][0]["reviews"] if r["reviewer"] == R1.name
                    ).get("conflict_initial")
                )
                u_path = os.path.join(td, "unclarified.json")
                with open(u_path, "w", encoding="utf-8") as f:
                    json.dump(raw1, f, ensure_ascii=False)

                calls_u: list[tuple[str, str]] = []

                def call_u_fix(messages, _sink=calls_u, **kw):
                    _sink.append((kw["model"], messages[-1]["content"]))
                    return ChatResult(
                        resp("PASS", "满足要求，断言成立"), kw["model"], kw["provider"], 5, {}
                    )

                fixed = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"], call=call_u_fix,
                    conflict_recheck=True, resume_from=u_path, max_calls=5, workers=w,
                )
                self.assertEqual(len(calls_u), 1)
                self.assertEqual(calls_u[0][0], R1.model)
                self.assertIn("请重新逐句核对理由与判定口径", calls_u[0][1])
                self.assertEqual(fixed["real_model_calls"], 1)
                self.assertEqual(fixed["call_budget"]["used"], 1)
                self.assertEqual(fixed["resume"]["recheck_only"], 1)
                self.assertEqual(fixed["resume"]["reused"], 1)

                still_conflict = json.loads(json.dumps(fixed))
                rv_r1 = next(
                    r for r in still_conflict["items"][0]["reviews"]
                    if r["reviewer"] == R1.name
                )
                rv_r1["reason_conflict"] = True
                rv_r1["conflict_initial"] = {
                    "verdict": "PASS",
                    "reason": "违反要求，不满足",
                    "conflict_hint": "违反",
                }
                sc_path = os.path.join(td, "still_conflict.json")
                with open(sc_path, "w", encoding="utf-8") as f:
                    json.dump(still_conflict, f, ensure_ascii=False)
                calls_sc: list[str] = []

                def call_sc(messages, _sink=calls_sc, **kw):
                    _sink.append(kw["model"])
                    return ChatResult(resp("PASS", "ok"), kw["model"], kw["provider"], 5, {})

                sc_again = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-1a"],
                    call=call_sc,
                    conflict_recheck=True, resume_from=sc_path, workers=w,
                )
                self.assertEqual(calls_sc, [])
                self.assertEqual(sc_again["real_model_calls"], 0)
                self.assertEqual(sc_again["resume"]["recheck_only"], 0)
                self.assertEqual(sc_again["resume"]["reused"], 2)


class TestQuotaCircuitBreakerAndBudget(unittest.TestCase):
    def test_quota_error_not_retried_and_breaks_circuit(self):
        from assertboard.crosscheck import ReviewerHealth, _call_single_reviewer

        n = {"calls": 0}

        def call(messages, **kw):
            n["calls"] += 1
            raise LLMError("模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足")

        out = _call_single_reviewer(
            R1,
            [{"role": "user", "content": "x"}],
            call=call,
            timeout=5,
            max_tokens=100,
            retries=3,
            retry_delay=0.0,
        )
        self.assertFalse(out.ok)
        self.assertTrue(out.quota_exhausted)
        self.assertEqual(out.attempts, 1)  # 402 不重试：不会白烧 1+retries 次
        self.assertEqual(n["calls"], 1)

        health = ReviewerHealth()
        health.mark_quota(R1.name, out.error)
        self.assertIn("余额不足", health.quota_error(R1.name))
        self.assertEqual(health.summary()["triggered"], True)

        # 429 速率限流与 402/硬欠费的边界：Gemini "Quota exceeded ... per minute" 不触发欠费熔断
        from assertboard.llm.provider import is_quota_error_text, is_rate_limit_error_text

        cases_q = [
            ("模型调用失败 HTTP 402：账户余额不足", True, False),
            ('HTTP 429 响应: {"error":{"code":"insufficient_quota","message":"You exceeded your current quota"}}', True, False),
            ("HTTP 429 rate limit: 余额不足", True, False),
            ('HTTP 429 响应: {"error":{"message":"Quota exceeded for generate_content_requests_per_model_per_minute. Please retry in 28s.","status":"RESOURCE_EXHAUSTED"}}', False, True),
            ("HTTP 429: rate_limit_exceeded RPM exceeded, retry after 5s", False, True),
            ("status 429 quota exceeded for requests per minute", False, True),
            ("Error code: 429 - 请求过于频繁/限流，请稍后重试", False, True),
            ("quota exceeded", True, False),
        ]
        from assertboard.llm.provider import is_non_retryable_request_error

        for text_q, exp_q, exp_rl in cases_q:
            with self.subTest(err=text_q[:40]):
                self.assertEqual(is_quota_error_text(text_q), exp_q)
                if exp_rl:
                    self.assertTrue(is_rate_limit_error_text(text_q))

        # 永久性请求错误（上下文超限 / 401 密钥无效 / 模型不存在）与瞬态、欠费、限流严格区分
        nr_true = [
            "模型调用失败 HTTP 400：This model's maximum context length is 32768 tokens. context_length_exceeded",
            'HTTP 400 response: {"error":{"message":"Please reduce the length of the messages","type":"context_length_exceeded"}}',
            "HTTP 400: max_tokens exceeds the remaining context budget for this model",
            "HTTP 400 输入过长，超出上下文长度上限",
            "模型调用失败 HTTP 401：Incorrect API key provided",
            "HTTP 401 unauthorized: invalid_api_key",
            'HTTP 400: {"error":{"code":"model_not_found","message":"The model `foo-bar` does not exist"}}',
        ]
        nr_false = [
            "HTTP 402 insufficient_quota 余额不足",
            "HTTP 429 Quota exceeded for generate_content_requests_per_minute",
            "HTTP 429 rate limit, please retry in 10s",
            "HTTP 500 internal server error",
            "HTTP 503 Service Unavailable",
            "网络超时 TimeoutError: timed out",
            "HTTP 400 invalid temperature value",
            "模型回复为空（finish_reason=length，max_tokens 截断）",
        ]
        for t_ok in nr_true:
            with self.subTest(nr_ok=t_ok[:40]):
                self.assertTrue(is_non_retryable_request_error(t_ok))
        for t_no in nr_false:
            with self.subTest(nr_no=t_no[:40]):
                self.assertFalse(is_non_retryable_request_error(t_no))

        # 集成：Gemini 429 quota exceeded 只让该槽位失败，不触发整批 quota_circuit_breaker，resume 可补齐
        q_state = {"429_left": 2}

        def flaky_429_call(messages, **kw):
            if kw["model"] == R1.model and q_state["429_left"] > 0:
                q_state["429_left"] -= 1
                raise LLMError(
                    '模型调用失败 HTTP 429：触发限流 响应: {"error":{"message":"Quota exceeded for requests per minute"}}'
                )
            return ChatResult(resp("PASS", "满足要求，数值 3.3 正常"), kw["model"], kw["provider"], 5, {})

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            st1 = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-1a", "B1-3"],
                call=flaky_429_call, workers=1,
            )
            self.assertFalse(st1.get("quota_circuit_breaker", {}).get("triggered", False))
            st1_r1 = [
                rv for it in st1["items"] for rv in it["reviews"]
                if rv["reviewer"] == R1.name
            ]
            self.assertFalse(any(rv.get("quota_exhausted") for rv in st1_r1))
            p_st1 = os.path.join(td, "st1.json")
            with open(p_st1, "w", encoding="utf-8") as f:
                json.dump(st1, f, ensure_ascii=False)
            st2 = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-1a", "B1-3"],
                call=flaky_429_call, workers=1, resume_from=p_st1,
            )
            self.assertTrue(st2["resume"]["reused"] >= 1)
            for it in st2["items"]:
                for rv in it["reviews"]:
                    self.assertTrue(rv["ok"], rv.get("error"))

    def test_run_crosscheck_skips_exhausted_reviewer_across_assertions(self):
        import threading

        for workers in (1, 2):
            calls: dict[str, int] = {R1.name: 0, R2.name: 0}
            lock = threading.Lock()

            def call(messages, _calls=calls, _lock=lock, **kw):
                name = f"{kw['provider']}/{kw['model']}"
                with _lock:
                    _calls[name] += 1
                if name == R1.name:
                    raise LLMError("模型调用失败 HTTP 402（deepseek / deepseek-chat）：账户余额不足")
                return ChatResult(resp("FAIL"), kw["model"], kw["provider"], 10, {})

            study = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3", "B1-21"],
                call=call,
                workers=workers,
                retries=2,
                retry_delay=0.0,
            )
            self.assertEqual(calls[R1.name], 1, f"workers={workers} 时 402 后应熔断")
            self.assertEqual(calls[R2.name], 2)
            self.assertEqual(study["real_model_calls"], 3)
            self.assertTrue(study["quota_circuit_breaker"]["triggered"])
            self.assertEqual(study["quota_circuit_breaker"]["skipped_calls"], 1)
            skipped = [
                rv for it in study["items"] for rv in it["reviews"]
                if rv["reviewer"] == R1.name and rv.get("skipped_reason") == "quota_exhausted"
            ]
            self.assertEqual(len(skipped), 1)
            self.assertIn("配额熔断", render_report(study))

        # ── 批次 N：不可重试错误分层（复核员级致命熔断 vs 提示词级超限不重试不熔断）──
        from assertboard.llm.provider import (
            is_non_retryable_request_error,
            is_reviewer_fatal_request_error,
            sanitize_base_url,
        )

        for txt_f in (
            "HTTP 401: invalid_api_key",
            "模型调用失败 HTTP 401：Incorrect API key provided",
            'HTTP 404: {"error":{"code":"model_not_found","message":"model foo-bar does not exist"}}',
            "HTTP 403 permission_error: do not have access to model gpt-xyz",
        ):
            self.assertTrue(is_reviewer_fatal_request_error(txt_f), txt_f)
            self.assertTrue(is_non_retryable_request_error(txt_f), txt_f)
        for txt_ctx in (
            "HTTP 400 context_length_exceeded: maximum context length is 32768",
            "HTTP 400: max_tokens exceeds model limit",
            "HTTP 400 提示词过长，超出上下文",
        ):
            self.assertFalse(is_reviewer_fatal_request_error(txt_ctx), txt_ctx)
            self.assertTrue(is_non_retryable_request_error(txt_ctx), txt_ctx)
        for txt_ok in (
            "HTTP 402 余额不足",
            "HTTP 429 rate limit",
            "HTTP 401 invalid_api_key note: 429 rate limit also present",
            "HTTP 500 internal error",
            "网络超时 TimeoutError: timed out",
            "HTTP 400 invalid temperature",
        ):
            self.assertFalse(is_reviewer_fatal_request_error(txt_ok), txt_ok)
            self.assertFalse(is_non_retryable_request_error(txt_ok), txt_ok)

        self.assertEqual(
            sanitize_base_url("https://user:pass@Relay.Example.com/v1/chat/completions?api_key=sk-secret#frag"),
            "https://relay.example.com/v1",
        )
        self.assertEqual(
            sanitize_base_url("http://[::1]:8080/v1/chat/completions"),
            "http://[::1]:8080/v1",
        )
        self.assertEqual(sanitize_base_url(""), "")

        import tempfile as _tf
        from assertboard.cli import study_to_record

        # A) 401 密钥无效：retries=2 也不重试（attempts=1），熔断后续同复核员槽位（attempts=0、skipped_reason=request_fatal）
        st_a = {"r1": 0, "r2": 0}

        def call_a(messages, **kw):
            if kw["provider"] == R1.provider:
                st_a["r1"] += 1
                raise LLMError("HTTP 401 invalid_api_key: Incorrect API key provided")
            st_a["r2"] += 1
            return ChatResult(resp("PASS", "证据满足要求，数值正常"), kw["model"], kw["provider"], 5, {})

        study_a = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3", "B1-21"], call=call_a,
            workers=1, retries=2, retry_delay=0.0, conflict_recheck=True,
        )
        self.assertEqual(st_a["r1"], 1)
        self.assertEqual(st_a["r2"], 2)
        self.assertEqual(study_a["real_model_calls"], 3)
        self.assertNotIn("quota_circuit_breaker", study_a)
        rcb_a = study_a["request_circuit_breaker"]
        self.assertTrue(rcb_a["triggered"])
        self.assertIn(R1.name, rcb_a["reviewers"])
        self.assertEqual(rcb_a["skipped_calls"], 1)
        r1_rvs_a = [it["reviews"][0] for it in study_a["items"]]
        self.assertFalse(r1_rvs_a[0]["ok"])
        self.assertEqual(r1_rvs_a[0].get("attempts", 1), 1)
        self.assertEqual(r1_rvs_a[1].get("skipped_reason"), "request_fatal")
        self.assertEqual(r1_rvs_a[1].get("attempts"), 0)
        self.assertTrue(all(it["reviews"][1]["ok"] for it in study_a["items"]))
        self.assertIn("致命请求错误熔断", render_report(study_a))
        self.assertTrue(study_to_record(study_a)["request_circuit_breaker"]["triggered"])

        # 修好消息钥后续跑：健康复核员 R2 全复用零调用，R1 的失败+熔断槽位全部重跑且熔断解除
        with _tf.TemporaryDirectory() as td_f:
            fpath = os.path.join(td_f, "prior.json")
            with open(fpath, "w", encoding="utf-8") as fh:
                json.dump(study_a, fh, ensure_ascii=False)
            fixed_calls = {"r1": 0, "r2": 0}

            def call_fixed(messages, **kw):
                if kw["provider"] == R1.provider:
                    fixed_calls["r1"] += 1
                    return ChatResult(resp("PASS", "证据满足要求"), kw["model"], kw["provider"], 5, {})
                fixed_calls["r2"] += 1
                raise AssertionError("健康复核员 R2 的既有成功结论应被 resume 复用，不应重发")

            study_a2 = run_crosscheck(
                CASE, reviewers=[R1, R2], ids=["B1-3", "B1-21"], call=call_fixed,
                workers=1, retries=0, resume_from=fpath,
            )
            self.assertEqual(fixed_calls, {"r1": 2, "r2": 0})
            self.assertNotIn("request_circuit_breaker", study_a2)
            self.assertTrue(all(rv.get("reused") for it in study_a2["items"] for rv in it["reviews"][1:]))

        # B) 上下文超长是提示词级错误：retries=2 不重试第一条，但不熔断该复核员后续较短断言
        ctx_calls = {"n": 0}

        def call_ctx_once(messages, **kw):
            if kw["provider"] == R1.provider:
                ctx_calls["n"] += 1
                if ctx_calls["n"] == 1:
                    raise LLMError("HTTP 400 context_length_exceeded: maximum context length")
            return ChatResult(resp("PASS", "证据满足要求"), kw["model"], kw["provider"], 5, {})

        study_b = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3", "B1-21"], call=call_ctx_once,
            workers=1, retries=2, retry_delay=0.0,
        )
        self.assertEqual(ctx_calls["n"], 2)
        self.assertNotIn("request_circuit_breaker", study_b)
        r1_rvs_b = [it["reviews"][0] for it in study_b["items"]]
        self.assertFalse(r1_rvs_b[0]["ok"])
        self.assertEqual(r1_rvs_b[0].get("attempts", 1), 1)
        self.assertTrue(r1_rvs_b[1]["ok"])

        # C) 并发 workers=4 下模型不存在：熔断同样生效，R1 真实发出次数被限制在极小并发窗口内
        lock_c = threading.Lock()
        cnt_c = {"r1": 0, "r2": 0}

        def call_c(messages, **kw):
            with lock_c:
                if kw["provider"] == R1.provider:
                    cnt_c["r1"] += 1
                    is_r1 = True
                else:
                    cnt_c["r2"] += 1
                    is_r1 = False
            if is_r1:
                raise LLMError('HTTP 404: {"error":{"code":"model_not_found","message":"model not found"}}')
            return ChatResult(resp("PASS", "证据满足要求"), kw["model"], kw["provider"], 5, {})

        study_c = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3", "B1-21"], call=call_c,
            workers=4, retries=1,
        )
        self.assertLessEqual(cnt_c["r1"], 4)
        self.assertEqual(cnt_c["r2"], 2)
        self.assertEqual(study_c["real_model_calls"], cnt_c["r1"] + cnt_c["r2"])
        self.assertTrue(study_c["request_circuit_breaker"]["triggered"])
        for it in study_c["items"]:
            rv0 = it["reviews"][0]
            if rv0.get("skipped_reason"):
                self.assertEqual(rv0["skipped_reason"], "request_fatal")
                self.assertEqual(rv0["attempts"], 0)

    def test_call_budget_is_hard_limit_across_parallel_slots(self):
        calls = {"n": 0}

        def call(messages, **kw):
            calls["n"] += 1
            return ChatResult(resp("FAIL"), kw["model"], kw["provider"], 10, {})

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B1-21"],
            call=call,
            workers=1,
            max_calls=1,
        )
        self.assertEqual(calls["n"], 1)
        self.assertEqual(study["real_model_calls"], 1)
        self.assertEqual(study["call_budget"]["limit"], 1)
        self.assertEqual(study["call_budget"]["used"], 1)
        self.assertEqual(study["call_budget"]["blocked"], 3)
        self.assertTrue(study["call_budget"]["exhausted"])
        skipped = [
            rv for it in study["items"] for rv in it["reviews"]
            if rv.get("skipped_reason") == "call_budget"
        ]
        self.assertEqual(len(skipped), 3)
        self.assertTrue(all(s["ok"] is False for s in skipped))
        self.assertTrue(all(s.get("attempts") == 0 for s in skipped))
        self.assertEqual(
            sum(rv.get("attempts", 1) for it in study["items"] for rv in it["reviews"] if not rv.get("reused")),
            study["real_model_calls"],
        )
        for s in skipped:
            d = ReviewOutcome.from_dict(s).to_dict()
            self.assertEqual(d["attempts"], 0)
        md = render_report(study)
        self.assertIn("模型调用预算", md)
        self.assertIn("上限 1 次", md)

        # 批次 AE：CallBudget 拒绝负数/布尔/浮点/字符串，绝不把负预算静默变成「不限」
        from assertboard.crosscheck import CallBudget, _merge_usage

        for bad_limit in (-1, -100, True, False, 1.5, "2", float("nan"), None):
            with self.subTest(bad_limit=repr(bad_limit)):
                with self.assertRaises(ValueError):
                    CallBudget(bad_limit)
        cb0 = CallBudget(0)
        self.assertTrue(cb0.reserve())
        cb1 = CallBudget(1)
        self.assertTrue(cb1.reserve())
        self.assertFalse(cb1.reserve())
        self.assertEqual(cb1.summary(), {"limit": 1, "used": 1, "blocked": 1, "exhausted": True})

        # 批次 AE：usage 多次累加 float 溢出 inf 或 int 超出 4300 位数字时保留有限可落盘前值
        u_acc1 = _merge_usage({"total_tokens": 1e308}, {"total_tokens": 1e308})
        self.assertEqual(u_acc1, {"total_tokens": 1e308})
        json.dumps(u_acc1, allow_nan=False)
        big_prev = 6 * 10 ** 4299
        self.assertEqual(len(str(big_prev)), 4300)
        u_acc2 = _merge_usage({"t": big_prev}, {"t": big_prev})
        self.assertEqual(u_acc2, {"t": big_prev})
        json.dumps(u_acc2, allow_nan=False)

        # 批次 AE：异常对象 __str__ 自身损坏时仍隔离为单员失败，串行/并发均不抛穿
        class _BrokenStrExcAE(Exception):
            def __str__(self):
                raise RuntimeError("broken exception __str__")

        def _raise_broken_str(messages, **kw):
            raise _BrokenStrExcAE()

        for w in (1, 3):
            outs_bs = review_one(
                make_result(), None, [R1, R2], call=_raise_broken_str, workers=w, retries=0
            )
            self.assertTrue(all(not o.ok for o in outs_bs))
            self.assertTrue(all("BadStrExc" in o.error or "_BrokenStrExcAE" in o.error for o in outs_bs))
            self.assertTrue(all("<unprintable>" in o.error for o in outs_bs))
            json.dumps([o.to_dict() for o in outs_bs], ensure_ascii=False, allow_nan=False)
        s_bs = run_crosscheck(
            CASE, reviewers=[R1, R2], ids=["B1-3"], call=_raise_broken_str, workers=2, retries=0
        )
        self.assertTrue(all(r["ok"] is False for it in s_bs["items"] for r in it["reviews"]))
        json.dumps(s_bs, ensure_ascii=False, allow_nan=False)

        # 批次 AN：CallBudget 拒绝超大 limit；多线程重试共享预算绝不超发
        with self.assertRaises(ValueError):
            CallBudget(10**5000)
        import threading as _th_an
        from unittest import mock as _mock_an
        _calls_mt = {"n": 0}
        _lk_mt = _th_an.Lock()
        _rvs_mt = [Reviewer("deepseek", f"m{i}") for i in range(6)]

        def _always_500(messages, **kw):
            with _lk_mt:
                _calls_mt["n"] += 1
            raise LLMError("HTTP 500 internal server error")

        cb_mt = CallBudget(17)
        outs_mt = review_one(
            make_result(), None, _rvs_mt, call=_always_500,
            workers=6, retries=10, budget=cb_mt, retry_delay=0,
        )
        self.assertEqual(_calls_mt["n"], 17)
        self.assertEqual(cb_mt.summary()["used"], 17)
        self.assertEqual(sum(o.attempts for o in outs_mt), 17)
        self.assertTrue(all(not o.ok for o in outs_mt))

        # 批次 AN：review_one / run_crosscheck 拒绝超大 workers/retries/max_tokens 在发起调用前
        _used_call_an = {"n": 0}

        def _count_call_an(messages, **kw):
            _used_call_an["n"] += 1
            return ChatResult(resp("PASS"), kw["model"], kw["provider"], 1, {})

        for _kw_ro_an in ({"workers": 10**100}, {"retries": 10**100}, {"max_tokens": 10**100}):
            with self.assertRaises(CrosscheckError):
                review_one(make_result(), None, [R1, R2], call=_count_call_an, **_kw_ro_an)
        self.assertEqual(_used_call_an["n"], 0)
        with _mock_an.patch("assertboard.crosscheck.run_case", side_effect=AssertionError("不应加载案例")):
            for _kw_cc_an in ({"workers": 10**100}, {"retries": 10**100}):
                with self.assertRaises(CrosscheckError):
                    run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], **_kw_cc_an)

        # 批次 AN：fixture 模式异常 error 值（超大 int）不逃逸，非 dict fixture 抛 CrosscheckError
        _fx_err_an = review_one(
            make_result(), None, [R1], fixture={R1.name: {"error": 10**5000}}
        )
        self.assertFalse(_fx_err_an[0].ok)
        self.assertTrue(_fx_err_an[0].error)
        with self.assertRaises(CrosscheckError):
            review_one(make_result(), None, [R1], fixture=[1, 2])

        # 批次 AP：ReviewerHealth 熔断表键与错误串去孤立代理且按同一规则查找，摘要可 UTF-8 编码
        from assertboard.crosscheck import ReviewerHealth as _RH_ap
        _rh_ap = _RH_ap()
        _rk_ap = "deepseek/m" + chr(0xD800)
        _rh_ap.mark_quota(_rk_ap, "402 余额不足" + chr(0xD800))
        self.assertTrue(_rh_ap.quota_error(_rk_ap))
        _rh_ap.mark_fatal(_rk_ap, "401 invalid key")
        for _hs_ap in (_rh_ap.summary(), _rh_ap.fatal_summary()):
            self.assertTrue(_hs_ap["triggered"])
            _ = __import__("json").dumps(_hs_ap, ensure_ascii=False).encode("utf-8")

    def test_cli_passes_max_calls_and_records_budget(self):
        import tempfile
        from assertboard.cli import main

        fixture = {"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}}
        with tempfile.TemporaryDirectory() as tmp:
            fx = os.path.join(tmp, "fx.json")
            rec_json = os.path.join(tmp, "rec.json")
            with open(fx, "w", encoding="utf-8") as f:
                json.dump(fixture, f, ensure_ascii=False)
            code = main(
                [
                    "crosscheck", CASE,
                    "--reviewer", R1.name,
                    "--reviewer", R2.name,
                    "--responses", fx,
                    "--ids", "B1-3",
                    "--max-calls", "10",
                    "--record", rec_json,
                    "--quiet",
                ]
            )
            self.assertEqual(code, 0)
            with open(rec_json, encoding="utf-8") as f:
                rec = json.load(f)
            self.assertEqual(rec["call_budget"]["limit"], 10)
            self.assertEqual(rec["call_budget"]["mode"], "fixture_ignored")
            self.assertEqual(rec["call_budget"]["used"], 0)


class TestResumeFromCheckpoint(unittest.TestCase):
    def _ok(self, kw, verdict="FAIL"):
        return ChatResult(
            resp(verdict), kw["model"], kw["provider"], 2, {"total_tokens": 1}
        )

    def test_resume_reuses_successful_reviews_and_retries_only_missing(self):
        import tempfile

        first_counts: dict[str, int] = {R1.name: 0, R2.name: 0}

        def first_call(messages, **kw):
            name = f"{kw['provider']}/{kw['model']}"
            first_counts[name] += 1
            if name == R2.name and first_counts[name] == 2:
                raise LLMError("临时网络错误")
            return self._ok(kw)

        study1 = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B2-5"],
            call=first_call,
            workers=1,
        )
        self.assertEqual(study1["real_model_calls"], 4)
        self.assertGreaterEqual(study1["summary"]["escalated"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study1, f, ensure_ascii=False)

            for workers in (1, 2):
                with self.subTest(workers=workers):
                    second_calls: list[str] = []

                    def second_call(messages, _calls=second_calls, **kw):
                        _calls.append(f"{kw['provider']}/{kw['model']}")
                        return self._ok(kw)

                    study2 = run_crosscheck(
                        CASE,
                        reviewers=[R1, R2],
                        ids=["B1-3", "B2-5"],
                        call=second_call,
                        workers=workers,
                        resume_from=prior,
                    )
                    self.assertEqual(second_calls, [R2.name])
                    self.assertEqual(study2["real_model_calls"], 1)
                    resume = study2["resume"]
                    self.assertEqual(resume["source"], "prior.json")
                    self.assertEqual(resume["reused"], 3)
                    self.assertEqual(resume["new_model_calls"], 1)
                    self.assertEqual(resume["prior_real_model_calls"], 4)
                    reused_n = sum(
                        1 for it in study2["items"] for rv in it["reviews"]
                        if rv.get("reused")
                    )
                    self.assertEqual(reused_n, 3)
                    self.assertEqual(study2["summary"]["incomplete"], 0)
                    self.assertEqual(study2["summary"]["failed"], 0)
                    self.assertEqual(study2["summary"]["escalated"], 1)
                    md = render_report(study2)
                    self.assertIn("断点续跑：复用前次成功复核 3 条", md)

            # 批次 AE：续跑条目 from_dict 抛 OverflowError/RecursionError 统一包装为 CrosscheckError 且不外呼
            from unittest import mock as _mock_cc_ae

            for _exc_cls in (OverflowError, RecursionError):
                ae_prior_calls: list = []

                def _ae_no_call(messages, _c=ae_prior_calls, **kw):
                    _c.append(1)
                    return self._ok(kw)

                with _mock_cc_ae.patch.object(
                    ReviewOutcome, "from_dict", side_effect=_exc_cls("bad prior meta")
                ):
                    with self.assertRaises(CrosscheckError):
                        run_crosscheck(
                            CASE,
                            reviewers=[R1, R2],
                            ids=["B1-3", "B2-5"],
                            call=_ae_no_call,
                            workers=1,
                            resume_from=prior,
                        )
                self.assertEqual(ae_prior_calls, [])

    def test_resume_does_not_reuse_when_item_prompt_context_changes(self):
        import tempfile
        from assertboard.engine import run_case

        study1 = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B2-5"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        report = run_case(CASE)
        changed = next(r for r in report.results if r.assertion_id == "B1-3")
        changed.evidence = changed.evidence + "（引擎证据更新）"
        calls: list[str] = []

        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study1, f, ensure_ascii=False)

            def second_call(messages, **kw):
                calls.append(f"{kw['provider']}/{kw['model']}")
                return self._ok(kw)

            study2 = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3", "B2-5"],
                report=report,
                call=second_call,
                workers=1,
                resume_from=prior,
            )
        self.assertEqual(sorted(calls), sorted([R1.name, R2.name]))
        self.assertEqual(study2["real_model_calls"], 2)
        self.assertEqual(study2["resume"]["reused"], 2)
        self.assertEqual(study2["resume"]["stale_context_skipped"], 2)
        by_id = {it["id"]: it for it in study2["items"]}
        self.assertTrue(all(not rv.get("reused") for rv in by_id["B1-3"]["reviews"]))
        self.assertTrue(all(rv.get("reused") for rv in by_id["B2-5"]["reviews"]))

    def test_resume_legacy_study_without_messages_hash_is_not_reused(self):
        import tempfile

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        for it in study["items"]:
            it.pop("messages_sha256", None)
        calls: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study, f, ensure_ascii=False)

            def second_call(messages, **kw):
                calls.append(f"{kw['provider']}/{kw['model']}")
                return self._ok(kw)

            study2 = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3"],
                call=second_call,
                workers=1,
                resume_from=prior,
            )
        self.assertEqual(len(calls), 2)
        self.assertEqual(study2["resume"]["reused"], 0)
        self.assertEqual(study2["resume"]["stale_context_skipped"], 2)

    def test_resume_malformed_prior_study_is_rejected_cleanly(self):
        import tempfile

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")

            def assert_rejected(mutator, expected):
                bad = json.loads(json.dumps(study))
                mutator(bad)
                with open(prior, "w", encoding="utf-8") as f:
                    json.dump(bad, f, ensure_ascii=False)
                with self.assertRaises(CrosscheckError) as ctx:
                    run_crosscheck(
                        CASE,
                        reviewers=[R1, R2],
                        ids=["B1-3"],
                        call=lambda messages, **kw: self._ok(kw),
                        resume_from=prior,
                    )
                self.assertIn(expected, str(ctx.exception))

            assert_rejected(lambda d: d.__setitem__("blind", 0), "blind 口径")
            assert_rejected(lambda d: d.__setitem__("real_model_calls", "bad"), "real_model_calls")
            assert_rejected(lambda d: d.__setitem__("real_model_calls", False), "real_model_calls")
            assert_rejected(lambda d: d.__setitem__("real_model_calls", None), "real_model_calls")
            assert_rejected(lambda d: d.__setitem__("real_model_calls", ""), "real_model_calls")
            assert_rejected(lambda d: d.__setitem__("real_model_calls", -1), "real_model_calls")
            assert_rejected(lambda d: d.__setitem__("items", {}), "items 必须是数组")
            assert_rejected(lambda d: d.__setitem__("items", ["bad-item"]), "items 存在非对象条目")
            assert_rejected(
                lambda d: d["items"][0].__setitem__("reviews", "bad-reviews"),
                "reviews 必须是数组",
            )
            assert_rejected(
                lambda d: d["items"][0]["reviews"].append("bad-review"),
                "reviews 存在非对象条目",
            )
            assert_rejected(
                lambda d: d["items"][0]["reviews"][0].__setitem__("elapsed_ms", "bad"),
                "续跑文件条目无法解析",
            )
            assert_rejected(
                lambda d: d["items"][0]["reviews"][0].__setitem__("reviewer", ""),
                "缺少 reviewer",
            )
            assert_rejected(
                lambda d: d["items"][0]["reviews"][0].__setitem__("verdict", "MAYBE"),
                "续跑文件复核结论非法",
            )
            with open(prior, "wb") as f:
                f.write(b"\xff\xfe")
            with self.assertRaises(CrosscheckError) as ctx:
                run_crosscheck(
                    CASE,
                    reviewers=[R1, R2],
                    ids=["B1-3"],
                    call=lambda messages, **kw: self._ok(kw),
                    resume_from=prior,
                )
            self.assertIn("不可读或不是合法 JSON", str(ctx.exception))
            # 批次 AC：resume_from / manifest_path 拒绝整数 fd/布尔/空白/容器，且不触发 run_case
            from unittest import mock
            from assertboard.crosscheck import (
                evaluate_resume_candidate,
                reviewers_from_manifest,
            )
            for bad_rf in (0, 1, False, True, 123, ["x"], {"p": 1}, "   ", ""):
                with mock.patch("assertboard.crosscheck.run_case", side_effect=AssertionError("run_case must not be called")):
                    with self.assertRaises(CrosscheckError, msg=repr(bad_rf)):
                        run_crosscheck(
                            CASE, reviewers=[R1, R2], ids=["B1-3"],
                            call=lambda messages, **kw: self._ok(kw), resume_from=bad_rf,
                        )
            for bad_mp in (0, 1, False, ["x"], "  "):
                with self.assertRaises(CrosscheckError, msg=repr(bad_mp)):
                    reviewers_from_manifest(bad_mp)
            # 批次 AC：evaluate_resume_candidate 对坏参数返回 None 而非抛异常
            self.assertIsNone(
                evaluate_resume_candidate(0, case_name="breath-led", spec_hashes={})
            )
            self.assertIsNone(
                evaluate_resume_candidate(prior, case_name="breath-led", spec_hashes=None)
            )
            self.assertIsNone(
                evaluate_resume_candidate(
                    prior, case_name="breath-led", spec_hashes={}, candidate_ids="not-a-list"
                )
            )
            # 批次 AE：不可哈希或非字符串元素直接返回 None，不抛裸 TypeError 也不误匹配
            for bad_seq_c in ([[1]], [{"x": 1}], [None], [123]):
                self.assertIsNone(
                    evaluate_resume_candidate(
                        prior, case_name="breath-led", spec_hashes={}, candidate_ids=bad_seq_c
                    )
                )
            for bad_seq_r in ([{}], [["r"]], [None]):
                self.assertIsNone(
                    evaluate_resume_candidate(
                        prior, case_name="breath-led", spec_hashes={}, reviewer_names=bad_seq_r
                    )
                )
            for bad_cd in (0, False, "   "):
                with self.assertRaises(CrosscheckError, msg=repr(bad_cd)):
                    run_crosscheck(
                        bad_cd, reviewers=[R1, R2], ids=["B1-3"],
                        call=lambda messages, **kw: self._ok(kw),
                    )

            # 批次 AL：超大 int 参数抛 CrosscheckError 而非 OverflowError/裸 ValueError，且不触发 run_case
            from unittest import mock as _mock_al
            from types import SimpleNamespace as _SN_al
            with _mock_al.patch("assertboard.crosscheck.run_case", side_effect=AssertionError("run_case must not be called")):
                for _al_kw in [
                    {"timeout": 10**5000}, {"retry_delay": 10**5000},
                    {"max_tokens": 10**5000}, {"max_calls": 10**5000},
                    {"blind": 10**5000}, {"resume_from": 10**5000},
                    {"assertion_file": 10**5000},
                ]:
                    with self.assertRaises(CrosscheckError):
                        run_crosscheck(CASE, reviewers=[R1, R2], ids=["B1-3"], **_al_kw)
                with self.assertRaises(CrosscheckError):
                    run_crosscheck(10**5000, reviewers=[R1, R2], ids=["B1-3"])

            # 批次 AL：断点续跑兼容 "error": null 与孤立代理 reason，序列化安全；非 str reason 拒用并报 CrosscheckError
            _al_prior = json.loads(json.dumps(study, ensure_ascii=True))
            _al_items = _al_prior["items"]
            for _rv in _al_items[0]["reviews"]:
                _rv["error"] = None
            _al_items[0]["reviews"][0]["reason"] = "合理\ud800复核意见"
            _al_prior_path = os.path.join(tmp, "prior_al_null_sur.json")
            with open(_al_prior_path, "w", encoding="utf-8") as _f_al:
                _f_al.write(json.dumps(_al_prior, ensure_ascii=True))
            with _mock_al.patch("assertboard.crosscheck._call_with_guards", side_effect=AssertionError("不应产生新模型复核调用")):
                _al_resumed = run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-3"],
                    call=lambda messages, **kw: self._ok(kw),
                    resume_from=_al_prior_path,
                )
            _al_first_rv = _al_resumed["items"][0]["reviews"][0]
            self.assertEqual(_al_first_rv.get("error", ""), "")
            self.assertIn("合理", _al_first_rv["reason"])
            self.assertNotIn("\ud800", json.dumps(_al_resumed, ensure_ascii=False))
            _ = json.dumps(_al_resumed, ensure_ascii=False, allow_nan=False).encode("utf-8")

            _al_bad_reason = json.loads(json.dumps(_al_prior, ensure_ascii=True))
            _al_bad_reason["items"][0]["reviews"][0]["reason"] = 123
            _al_bad_path = os.path.join(tmp, "prior_al_bad_reason.json")
            with open(_al_bad_path, "w", encoding="utf-8") as _f_al2:
                _f_al2.write(json.dumps(_al_bad_reason, ensure_ascii=True))
            with self.assertRaises(CrosscheckError) as _ctx_bad_r:
                run_crosscheck(
                    CASE, reviewers=[R1, R2], ids=["B1-3"],
                    call=lambda messages, **kw: self._ok(kw),
                    resume_from=_al_bad_path,
                )
            self.assertIn("续跑文件条目无法解析", str(_ctx_bad_r.exception))

            # 批次 AL：summarize_item 兼容字符串 verdict（如 "PASS"）与 _short 清洗
            _al_sum = summarize_item(
                _SN_al(verdict="PASS", assertion_id="X1", kind="k_test", description="desc\ud800"),
                [ReviewOutcome("r1", True, verdict="PASS", reason="ok")],
            )
            self.assertEqual(_al_sum["engine_verdict"], "PASS")
            self.assertEqual(_al_sum["outcome"], OUTCOME_CONSENSUS)
            _ = json.dumps(_al_sum, ensure_ascii=False, allow_nan=False).encode("utf-8")

    def test_resume_rejects_incompatible_study(self):
        import tempfile

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study, f, ensure_ascii=False)
            with self.assertRaises(CrosscheckError) as ctx:
                run_crosscheck(
                    CASE,
                    reviewers=[R1, R2],
                    ids=["B1-3"],
                    blind=True,
                    call=lambda messages, **kw: self._ok(kw),
                    resume_from=prior,
                )
            self.assertIn("blind", str(ctx.exception))
            with self.assertRaises(CrosscheckError):
                run_crosscheck(
                    CASE,
                    reviewers=[R1, R2],
                    ids=["B1-3"],
                    fixture={"B1-3": {R1.name: resp("FAIL"), R2.name: resp("FAIL")}},
                    resume_from=prior,
                )

    def test_resume_rejects_duplicate_review_slots_and_flags(self):
        import tempfile

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            dup = json.loads(json.dumps(study))
            dup["items"][0]["reviews"].append(dict(dup["items"][0]["reviews"][0]))
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(dup, f, ensure_ascii=False)
            with self.assertRaises(CrosscheckError) as ctx:
                run_crosscheck(
                    CASE,
                    reviewers=[R1, R2],
                    ids=["B1-3"],
                    call=lambda messages, **kw: self._ok(kw),
                    workers=1,
                    resume_from=prior,
                )
            self.assertIn("重复复核记录", str(ctx.exception))

            flagged = json.loads(json.dumps(study))
            flagged["items"][0]["reviews"][0]["skipped_reason"] = "budget"
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(flagged, f, ensure_ascii=False)
            calls: list[str] = []

            def second_call(messages, **kw):
                calls.append(f"{kw['provider']}/{kw['model']}")
                return self._ok(kw)

            resumed = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3"],
                call=second_call,
                workers=1,
                resume_from=prior,
            )
            self.assertEqual(resumed["resume"]["reused"], 1)
            self.assertEqual(calls, [flagged["items"][0]["reviews"][0]["reviewer"]])

    def test_cli_resume_all_reused_makes_no_model_call(self):
        import tempfile
        from assertboard.cli import main

        baseline = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B2-5"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            rec_json = os.path.join(tmp, "rec.json")
            out_json = os.path.join(tmp, "out.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(baseline, f, ensure_ascii=False)
            main([
                "crosscheck", CASE,
                "--reviewer", R1.name,
                "--reviewer", R2.name,
                "--ids", "B1-3,B2-5",
                "--resume", prior,
                "--json", out_json,
                "--record", rec_json,
                "--quiet",
            ])
            with open(rec_json, encoding="utf-8") as f:
                rec = json.load(f)
            self.assertEqual(rec["real_model_calls"], 0)
            self.assertEqual(rec["resume"]["reused"], 4)
            self.assertEqual(rec["resume"]["new_model_calls"], 0)
            self.assertTrue(all(c["reused"] for c in rec["calls"]))
            self.assertTrue(os.path.exists(out_json))

    def test_resume_does_not_reuse_stale_assertion_spec(self):
        """同 ID 的断言描述/参数变了，旧复核结论不得复用；未变的断言仍复用。"""
        import tempfile

        study1 = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3", "B2-5"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        self.assertTrue(all(it.get("spec_sha256") for it in study1["items"]))
        self.assertTrue(study1.get("assertions_sha256"))

        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study1, f, ensure_ascii=False)

            apath = os.path.join(CASE, "assertions.json")
            with open(apath, encoding="utf-8") as f:
                doc = json.load(f)
            changed = False
            for a in doc["assertions"]:
                if a.get("id") == "B1-3":
                    # 只改描述也会改变盲审提示词与判定说明，必须重新复核
                    a["description"] = str(a.get("description", "")) + "（规格已修订）"
                    changed = True
            self.assertTrue(changed)
            # 断言集里的工程相对路径按断言集所在目录解析，临时文件需放在案例目录内
            modified = os.path.join(CASE, ".tmp-assertions-modified.json")
            try:
                with open(modified, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)

                calls: list[str] = []

                def call(messages, **kw):
                    calls.append(f"{kw['provider']}/{kw['model']}")
                    return self._ok(kw)

                study2 = run_crosscheck(
                    CASE,
                    assertion_file=modified,
                    reviewers=[R1, R2],
                    ids=["B1-3", "B2-5"],
                    call=call,
                    workers=1,
                    resume_from=prior,
                )
            finally:
                if os.path.exists(modified):
                    os.remove(modified)
            # B1-3 规格变化 → 2 家重新调用；B2-5 规格未变 → 2 家复用
            self.assertEqual(len(calls), 2)
            self.assertEqual(study2["real_model_calls"], 2)
            self.assertEqual(study2["resume"]["reused"], 2)
            self.assertEqual(study2["resume"]["stale_spec_skipped"], 2)
            self.assertNotEqual(study2["assertions_sha256"], study1["assertions_sha256"])
            by_id = {it["id"]: it for it in study2["items"]}
            self.assertNotEqual(by_id["B1-3"]["spec_sha256"], next(
                it for it in study1["items"] if it["id"] == "B1-3"
            )["spec_sha256"])
            self.assertTrue(all(not rv.get("reused", False) for rv in by_id["B1-3"]["reviews"]))
            self.assertTrue(all(rv.get("reused") is True for rv in by_id["B2-5"]["reviews"]))

    def test_resume_legacy_study_without_spec_hash_is_not_reused(self):
        """旧版续跑文件没有规格指纹时按“不可复用”处理，而不是默认相容。"""
        import tempfile

        study = run_crosscheck(
            CASE,
            reviewers=[R1, R2],
            ids=["B1-3"],
            call=lambda messages, **kw: self._ok(kw),
            workers=1,
        )
        for it in study["items"]:
            it.pop("spec_sha256", None)
        with tempfile.TemporaryDirectory() as tmp:
            prior = os.path.join(tmp, "legacy.json")
            with open(prior, "w", encoding="utf-8") as f:
                json.dump(study, f, ensure_ascii=False)
            calls: list[str] = []
            study2 = run_crosscheck(
                CASE,
                reviewers=[R1, R2],
                ids=["B1-3"],
                call=lambda messages, _calls=calls, **kw: (_calls.append(kw["model"]), self._ok(kw))[1],
                workers=1,
                resume_from=prior,
            )
            self.assertEqual(len(calls), 2)
            self.assertEqual(study2["resume"]["reused"], 0)
            self.assertEqual(study2["resume"]["stale_spec_skipped"], 2)

    def test_cli_record_carries_assertion_and_spec_fingerprints(self):
        """运行记录必须能绑定断言集哈希、盲审摘要指纹与逐条规格指纹。"""
        import tempfile
        from assertboard.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            rec_json = os.path.join(tmp, "rec.json")
            out_json = os.path.join(tmp, "out.json")
            fixture = os.path.join(tmp, "fixture.json")
            with open(fixture, "w", encoding="utf-8") as f:
                json.dump({"B1-3": {R1.name: resp("PASS"), R2.name: resp("PASS")}}, f)
            main([
                "crosscheck", CASE,
                "--reviewer", R1.name,
                "--reviewer", R2.name,
                "--ids", "B1-3",
                "--blind",
                "--responses", fixture,
                "--json", out_json,
                "--record", rec_json,
                "--quiet",
            ])
            with open(rec_json, encoding="utf-8") as f:
                rec = json.load(f)
            self.assertTrue(rec["blind"])
            self.assertEqual(rec["reviewed_ids"], ["B1-3"])
            self.assertEqual(len(rec["digest_sha256"]), 16)
            self.assertEqual(len(rec["assertions_sha256"]), 64)
            self.assertEqual(len(rec["assertion_specs_sha256"]["B1-3"]), 16)
            self.assertEqual(rec["assertion_file"], "assertions.json")

    def test_parse_review_rejects_duplicate_json_keys(self):
        for bad in (
            '{"verdict":"FAIL","verdict":"PASS","reason":"ok"}',
            '说明：{"verdict":"FAIL","verdict":"PASS","reason":"ok"}。',
            '参考 {"x":1} 结论 {"verdict":"FAIL","verdict":"PASS","reason":"ok"}',
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ReviewParseError) as ctx:
                    parse_review(bad)
                self.assertIn("重复字段", str(ctx.exception))

        parsed = parse_review('参考 {"x":1} 结论 {"verdict":"PASS","reason":"证据充分"}')
        self.assertEqual(parsed["verdict"], "PASS")
        self.assertEqual(parsed["reason"], "证据充分")

    def test_manifest_and_resume_reject_duplicate_json_keys(self):
        import tempfile
        from assertboard.crosscheck import _read_validated_prior_study, reviewers_from_manifest

        with tempfile.TemporaryDirectory() as tmp:
            mf = os.path.join(tmp, "manifest.json")
            with open(mf, "w", encoding="utf-8") as f:
                f.write('{"reviewers":["deepseek/deepseek-chat"],"reviewers":["zeoapi/gpt-6.2-astra"]}')
            with self.assertRaises(CrosscheckError) as ctx:
                reviewers_from_manifest(mf)
            self.assertIn("重复字段", str(ctx.exception))

            prior = os.path.join(tmp, "prior.json")
            with open(prior, "w", encoding="utf-8") as f:
                f.write('{"mode":"live","mode":"dry_run","case":"breath-led"}')
            with self.assertRaises(CrosscheckError) as ctx2:
                _read_validated_prior_study(
                    prior,
                    case_name="breath-led",
                    blind=True,
                    prompt_version="v2",
                    prompt_sha="abc",
                    digest_sha256="def",
                )
            self.assertIn("重复字段", str(ctx2.exception))


if __name__ == "__main__":
    unittest.main()
