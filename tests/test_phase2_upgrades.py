"""Phase 2 升级单元测试：并发盲审、网络瞬断重试与余额诊断、交互式 HTML 报告、多层工程摘要。"""

from __future__ import annotations

import http.client
import io
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
CASE1 = os.path.join(REPO, "cases", "breath-led")
CASE8 = os.path.join(REPO, "cases", "eight-layer-hs")

sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.baseline import build_digest  # noqa: E402
from assertboard.crosscheck import Reviewer, run_crosscheck  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.html_report import render_html  # noqa: E402
from assertboard.llm.provider import ChatResult, LLMError, chat  # noqa: E402


class _DummyResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestProviderRetryAndQuota(unittest.TestCase):
    def test_transient_connection_reset_retries_and_succeeds(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=120):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionResetError(10054, "远程主机强迫关闭了一个现有的连接")
            if calls["n"] == 2:
                raise http.client.RemoteDisconnected("Remote end closed connection")
            return _DummyResp(
                {
                    "model": "gemini-4-neon",
                    "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
                    "usage": {"total_tokens": 12},
                }
            )

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "dummy"}, clear=False), \
             mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
             mock.patch("time.sleep"):
            res = chat(
                [{"role": "user", "content": "hi"}],
                provider="gemini",
                model="gemini-4-neon",
                transport_retries=2,
            )
        self.assertEqual(calls["n"], 3)
        self.assertEqual(res.content, "OK")
        self.assertEqual(res.provider, "gemini")

    def test_quota_402_raises_clear_balance_alert_without_retry(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=120):
            calls["n"] += 1
            raise urllib.error.HTTPError(
                req.full_url,
                402,
                "Payment Required",
                {},
                io.BytesIO(b'{"error":{"message":"insufficient balance"}}'),
            )

        with mock.patch.dict(os.environ, {"MINIMAX_API_KEY": "dummy"}, clear=False), \
             mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(LLMError) as ctx:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="minimax",
                    model="minimax-m4",
                    transport_retries=2,
                )
        self.assertEqual(calls["n"], 1)
        self.assertIn("余额/额度提醒", str(ctx.exception))
        self.assertIn("MINIMAX_API_KEY", str(ctx.exception))


class TestParallelCrosscheck(unittest.TestCase):
    def test_parallel_workers_preserve_order_and_concurrency(self):
        reviewers = [
            Reviewer("deepseek", "m1"),
            Reviewer("zeoapi", "m2"),
            Reviewer("minimax", "m3"),
            Reviewer("gemini", "m4"),
        ]
        active = {"cur": 0, "max": 0}
        lock = threading.Lock()

        def fake_call(messages, *, provider, model, **kwargs):
            with lock:
                active["cur"] += 1
                active["max"] = max(active["max"], active["cur"])
            # 故意反序延迟，验证最终结果严格按 reviewers 原顺序组装
            delay = {"m1": 0.08, "m2": 0.05, "m3": 0.03, "m4": 0.01}[model]
            time.sleep(delay)
            with lock:
                active["cur"] -= 1
            return ChatResult(
                content=json.dumps(
                    {"verdict": "FAIL", "reason": f"{model} 确认 R5 为 100Ω 违反 220Ω 意图", "confidence": "high"},
                    ensure_ascii=False,
                ),
                model=model,
                provider=provider,
                elapsed_ms=int(delay * 1000),
                usage={"total_tokens": 50},
            )

        study = run_crosscheck(
            CASE1,
            reviewers=reviewers,
            ids=["B1-3", "B1-4c"],
            call=fake_call,
            blind=True,
            workers=4,
        )
        self.assertGreaterEqual(active["max"], 2)
        self.assertEqual(study["real_model_calls"], 8)
        self.assertEqual([it["id"] for it in study["items"]], ["B1-3", "B1-4c"])
        for it in study["items"]:
            self.assertEqual(it["outcome"], "consensus")
            self.assertEqual(
                [rv["reviewer"] for rv in it["reviews"]],
                ["deepseek/m1", "zeoapi/m2", "minimax/m3", "gemini/m4"],
            )


class TestHtmlReport(unittest.TestCase):
    def test_breath_led_html_contains_svg_defects_and_proposals(self):
        report = run_case(CASE1)
        doc = render_html(report, case_dir=CASE1)
        self.assertIn("<!DOCTYPE html>", doc)
        self.assertIn('id="pcb-svg"', doc)
        self.assertIn("defect-pin", doc)
        self.assertIn("分级修复提案与连带影响", doc)
        self.assertIn("门禁拦截 · REJECTED", doc)
        self.assertIn("B1-21", doc)
        # 严格零外部 CDN 依赖
        self.assertNotIn("https://cdn", doc)
        self.assertNotIn("<script src=", doc)

    def test_html_inline_handlers_escape_untrusted_text(self):
        from assertboard.assertion import Report, Result, Verdict, Violation
        evil = "A');alert(1);//\n</script>"
        report = Report(case="x", results=[Result(
            assertion_id=evil, kind="component_present", description="d",
            verdict=Verdict.FAIL, violations=[Violation(net="N');alert(2);//")],
        )])
        proposals = [{"assertion_id": evil, "level": "mechanical", "action": "fix"}]
        doc = render_html(report, proposals=proposals)
        self.assertNotIn("onclick=\"focusAssertion('", doc)
        self.assertNotIn("onclick=\"highlightNet('", doc)
        self.assertIn('onclick="focusAssertion(&quot;A&#x27;);alert(1);//', doc)
        self.assertIn('onclick="highlightNet(&quot;N&#x27;);alert(2);//', doc)
        self.assertNotIn(evil, doc)

    def test_eight_layer_html_renders_keepout_and_approved_gate(self):
        report = run_case(CASE8)
        doc = render_html(report, case_dir=CASE8)
        self.assertIn('id="pcb-svg"', doc)
        self.assertIn("layer-keepout", doc)
        self.assertIn("ANT_KEEPOUT", doc)
        self.assertIn("全部通过 · APPROVED", doc)


class TestEnrichedDigest(unittest.TestCase):
    def test_eight_layer_digest_gracefully_handles_missing_bom_and_exposes_hs_facts(self):
        d = build_digest(CASE8, include_track_rule_scope=True)
        self.assertIn("本工程未导出 BOM 文件", d)
        self.assertIn("TPcbArc", d)
        self.assertIn("ANT_KEEPOUT", d)
        self.assertIn("BLIND:blindVia", d)
        self.assertIn("丝印标记图元", d)

    def test_parse_review_recovers_unescaped_quotes_in_chinese_reason(self):
        from assertboard.crosscheck import parse_review

        broken = (
            '{"verdict": "FAIL", "reason": "摘要第 4.1 节"板上器件"明确标注 R6 为 R0402。", '
            '"confidence": "high"}'
        )
        parsed = parse_review(broken)
        self.assertEqual(parsed["verdict"], "FAIL")
        self.assertIn("板上器件", parsed["reason"])
        self.assertEqual(parsed["confidence"], "high")


if __name__ == "__main__":
    unittest.main()
