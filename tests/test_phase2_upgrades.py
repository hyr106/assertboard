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

        # 非字符串 evidence / 数值期望与坐标 / 孤立代理 / 超大整数提案与字符串连带影响不得击穿渲染与 UTF-8 编码。
        from assertboard.html_report import _event_attr

        rich_report = Report(
            case="case\ud800",
            results=[
                Result(
                    assertion_id="A\ud800",
                    kind="component_value",
                    description="含孤立代理\ud800与闭合标签</script>",
                    verdict=Verdict.FAIL,
                    evidence={"pin": 1},
                    violations=[Violation(expected=10.5, pcb_x_mm=12.5, pcb_y_mm=3.5)],
                )
            ],
        )
        rich_doc = render_html(
            rich_report,
            proposals=[{"assertion_id": "A\ud800", "action": 10**5000, "side_effects": "abc"}],
        )
        rich_doc.encode("utf-8")
        self.assertIn("{&#x27;pin&#x27;: 1}", rich_doc)
        self.assertIn("10.5", rich_doc)
        self.assertIn("12.5", rich_doc)
        self.assertIn("&lt;/script&gt;", rich_doc)
        self.assertIn("<li>abc</li>", rich_doc)
        self.assertNotIn("<li>a</li>", rich_doc)
        self.assertIn("focusAssertion(", _event_attr("focusAssertion", 10**5000))

    def test_eight_layer_html_renders_keepout_and_approved_gate(self):
        report = run_case(CASE8)
        doc = render_html(report, case_dir=CASE8)
        self.assertIn('id="pcb-svg"', doc)
        self.assertIn("layer-keepout", doc)
        self.assertIn("ANT_KEEPOUT", doc)
        self.assertIn("全部通过 · APPROVED", doc)

    def test_power_snapshot_html_renders_snapshot_evidence_card(self):
        case_psm = os.path.join(REPO, "cases", "power-snapshot-min")
        report = run_case(case_psm)
        doc = render_html(report, case_dir=case_psm)
        self.assertIn("离线快照证据摘要", doc)
        self.assertNotIn("与引擎判定同源", doc)
        self.assertIn("默认快照", doc)
        self.assertIn("LCSC 供应快照", doc)
        self.assertIn("数据手册额定快照", doc)
        self.assertIn("SPICE 工作点快照", doc)
        self.assertIn("spice/op.out", doc)
        import tempfile
        from pathlib import Path

        from assertboard.html_report import _load_case_snapshots, _render_snapshot_section

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "spice-operating-point.json")
            for source in (r"C:\private-board\op.out", "/home/private-board/op.out",
                           r"\\server\share\private-board\op.out"):
                with self.subTest(source=source):
                    path.write_text(json.dumps({"source": source, "nodes": {"V(3V3)": 3.3},
                                                "currents": {"V_IN#BRANCH": -0.125}}), encoding="utf-8")
                    card = _render_snapshot_section(_load_case_snapshots(tmp))
                    self.assertNotIn("private-board", card)
                    self.assertIn("来源：op.out", card)
                    self.assertIn(">V(3V3)</code> = 3.3 V", card)
                    self.assertIn(">I(V_IN)</code> = -0.125 A", card)
                    self.assertIn("V_IN#BRANCH", card)
                    self.assertNotIn("V(V(", card)
            for raw in ('{"nodes":{"vin":true}}', '{"nodes":{"vin":1e-500}}',
                        '{"nodes":{"vin":5,"VIN":99}}', '{"nodes":{"vin":5,"vin":99}}',
                        '{"nodes":{"vin":NaN}}', '{"currents":{"v1":1,"v1#branch":2}}'):
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8")
                    card = _render_snapshot_section(_load_case_snapshots(tmp))
                    self.assertIn("工作点快照不可用", card)
                    self.assertNotIn("kv-chip", card)
            path.write_text('{"currents":{"v1#branch":-0.25}}', encoding="utf-8")
            card = _render_snapshot_section(_load_case_snapshots(tmp))
            self.assertIn("-0.25 A", card)
            self.assertNotIn("节点电压", card)
            manual = Path(tmp, "datasheet-snapshot.json")
            for bad in ({"pdf_sha256": "bad", "fields": {"vds_max": 98765}},
                        {"fields": {"vds_max": 98765, " VDS_MAX ": 30}},
                        {"mpn": False, "fields": {"vds_max": 98765}}):
                with self.subTest(bad=bad):
                    manual.write_text(json.dumps({"parts": {
                        "C101": bad, "C102": {"fields": {"vds_max": {"value": 42, "unit": "V"}}}
                    }}), encoding="utf-8")
                    card = _render_snapshot_section(_load_case_snapshots(tmp))
                    self.assertNotIn("98765", card)
                    self.assertIn("C101", card)
                    self.assertIn("手册记录不可用", card)
                    self.assertIn("vds_max=42.0V", card)
                    self.assertIn("-0.25 A", card)
            manual.write_text(json.dumps({"parts": {"C103": {
                "pdf_sha256": "b" * 64, "fields": {
                    "pd_max": {"value": 500, "unit": "mW", "line": "P < 1 W & <script>"},
                    "vds_max": {"value": 98765, "unit": "mA"},
                    "tj_max": 150,
                    "load_limit": {"value": 11, "unit": "mA"}
                }}}}), encoding="utf-8")
            card = _render_snapshot_section(_load_case_snapshots(tmp))
            for marker in ("pd_max=0.5W", "500.0mW", "vds_max：不可换算", "tj_max=150.0°C",
                           "load_limit=11.0mA", "P &lt; 1 W &amp; &lt;script&gt;", "b" * 64):
                with self.subTest(marker=marker):
                    self.assertIn(marker, card)
            self.assertNotIn("vds_max=98765", card)
            self.assertNotIn("<script>", card)
            manual.write_text('{"parts":{"C1":{"fields":{"x":3,"x":98765}}}}', encoding="utf-8")
            card = _render_snapshot_section(_load_case_snapshots(tmp))
            self.assertIn("数据手册额定快照不可用", card)
            self.assertNotIn("98765", card)
            manual.write_text(
                '{"parts":{"C201":{"fields":{"vds_max":1e-400}},'
                '"C202":{"fields":{"vds_max":{"value":1e-322,"unit":"mV"},'
                '"tj_max":150}}}}',
                encoding="utf-8",
            )
            card = _render_snapshot_section(_load_case_snapshots(tmp))
            self.assertIn("C201", card)
            self.assertIn("手册记录不可用", card)
            self.assertIn("vds_max：不可换算", card)
            self.assertNotIn("vds_max=0.0V", card)
            self.assertIn("tj_max=150.0°C", card)
            supply = Path(tmp, "supply-snapshot.json")
            good = {"stock": 12000, "lifecycle": "active", "moq": 100,
                    "price_tiers": [{"qty": 100, "unit_price": 0.012}]}
            for bad, message in (
                (dict(good, stock=False, unit_price=98765), "供应记录不可用"),
                (dict(good, unit_price=98765, price_tiers=[]), "报价格式无效"),
                (dict(good, unit_price=98765, currency="EUR"), "币种冲突"),
            ):
                with self.subTest(message=message):
                    supply.write_text(json.dumps({"currency": "USD", "parts": {
                        " c1 ": bad, "C2": good}}), encoding="utf-8")
                    card = _render_snapshot_section(_load_case_snapshots(tmp))
                    self.assertIn(message, card)
                    self.assertNotIn("98765", card)
                    self.assertIn("12,000", card)
                    self.assertIn("100 件起 0.012", card)
                    self.assertIn("MOQ", card)
                    self.assertIn("-0.25 A", card)
            supply.write_text('{"parts":{"C1":{"stock":10,"stock":98765}}}', encoding="utf-8")
            card = _render_snapshot_section(_load_case_snapshots(tmp))
            self.assertIn("LCSC 供应快照不可用", card)
            self.assertNotIn("98765", card)
        self.assertIn("C6186", doc)
        self.assertIn("AMS1117-3.3", doc)
        self.assertIn("3v3", doc)
        self.assertNotIn("https://cdn", doc)
        self.assertNotIn("<script src=", doc)

    def test_html_renders_pours_and_silkscreen_toggles(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPour, PcbSilkMark

        board = PcbBoard(path="mock.epcb2")
        board.copper_layer_ids = {1, 2}
        board.copper_layers = ["TOP", "BOTTOM"]
        board.outline_points = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
        board.components = {"U1": PcbComponent("U1", 500.0, 500.0, 0.0, 1)}
        board.pours = [
            PcbPour(
                net="GND", layer_id=2,
                polygons=[[(50.0, 50.0), (950.0, 50.0), (950.0, 950.0), (50.0, 950.0)]],
                record_id="p1",
            )
        ]
        board.silk_marks = [
            PcbSilkMark(
                layer_id=3, kind="line", x_mil=200.0, y_mil=200.0,
                points=((200.0, 200.0), (300.0, 200.0)), width_mil=6.0, record_id="s1",
            ),
            PcbSilkMark(
                layer_id=3, kind="string", x_mil=250.0, y_mil=260.0,
                text="1", is_designator=False, record_id="s2",
            ),
        ]
        from assertboard.assertion import Report

        rep = Report(case="pour-silk-demo", results=[])
        rep.runtime_provenance = {
            "mode": "archived",
            "cli_version": "4.1.128",
            "project_manifest_sha256": "abcdef0123456789abcdef",
        }
        doc = render_html(rep, pcb=board)
        self.assertIn("layer-pours", doc)
        self.assertIn('data-layer-grp="pours"', doc)
        self.assertIn("layer-silk", doc)
        self.assertIn('data-layer-grp="silk"', doc)
        self.assertIn("运行时取证来源", doc)
        self.assertIn("abcdef012345", doc)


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
