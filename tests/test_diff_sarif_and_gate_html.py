"""diff / SARIF 2.1.0 / JUnit XML / gate HTML / diff HTML / intent_coverage 回归与边界测试。"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = Path(TESTS_DIR).parent
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from assertboard.diff import (  # noqa: E402
    compare_reports,
    diff_to_sarif,
    gate_report,
    junit_for_diff,
    report_to_junit,
    report_to_sarif,
)
from assertboard.engine import run_case  # noqa: E402
from assertboard.html_report import render_diff_html, render_gate_html  # noqa: E402
from assertboard.intent_coverage import parse_intent_sections  # noqa: E402

CASE_BREATH = REPO / "cases" / "breath-led"


class DiffSarifAndGateHtmlTest(unittest.TestCase):
    def test_render_gate_html_shows_blocking_ids_and_interactive_controls(self):
        rep = run_case(str(CASE_BREATH)).to_dict()
        gate = gate_report(rep, fail_on="any-fail")
        html = render_gate_html(gate, report=rep)
        self.assertIn("B1-3", html)
        self.assertNotIn('阻断断言：<span class="sub">无</span>', html)
        for marker in ('id="gsev-filter"', "exportGateCsv()", "\\uFEFF", "GATE_CASE_NAME", "setGateVerdict("):
            self.assertIn(marker, html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("https://cdn", html)

        xss = "<script>alert(1)</script>\ud800"
        evil_rep = {
            "case": xss,
            "generated_at": "2026-12-31T00:00:00",
            "results": [
                {"id": "X-1", "kind": "net_exists", "verdict": "FAIL", "description": xss, "severity": "blocker"}
            ],
        }
        evil_gate = gate_report(evil_rep, fail_on="any-fail")
        evil_html = render_gate_html(evil_gate, report=evil_rep)
        evil_html.encode("utf-8")
        self.assertNotIn("<script>alert(1)</script>", evil_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", evil_html)

    def test_render_gate_html_displays_format_review_files(self):
        payload = {
            "case": "board-41148",
            "generated_at": "2027-01-01T00:00:00",
            "gate": {"passed": False, "policy": "any-fail", "rule": "无阻断失败项"},
            "release": {"decision": "HOLD", "label": "暂缓", "reason": "格式元数据待复核"},
            "format_review_id": "FORMAT-REVIEW-1",
            "format_review_files": ["pcb/PCB1.epcb2", "<img src=x onerror=alert(1)>"],
        }
        html = render_gate_html(payload)
        self.assertIn("FORMAT-REVIEW-1", html)
        self.assertIn("pcb/PCB1.epcb2", html)
        self.assertIn("格式元数据复核", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)

    def test_load_report_rejects_duplicate_json_keys_and_trimmed_id_dups(self):
        import tempfile
        from assertboard.diff import load_report, validate_report

        with tempfile.TemporaryDirectory() as tmp:
            bad_json = Path(tmp) / "dup.json"
            bad_json.write_text(
                '{"case":"demo","results":[{"id":"A-1","verdict":"FAIL","verdict":"PASS"}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "重复字段"):
                load_report(str(bad_json))

        with self.assertRaisesRegex(ValueError, "重复断言 ID"):
            validate_report({
                "case": "demo",
                "results": [
                    {"id": "A-1", "verdict": "FAIL"},
                    {"id": " A-1 ", "verdict": "PASS"},
                ],
            })

    def test_assertion_loaders_reject_duplicate_json_keys_and_trimmed_id_dups(self):
        import tempfile
        from assertboard.engine import load_assertions as eng_load
        from assertboard.intent_coverage import load_assertions as cov_load

        with tempfile.TemporaryDirectory() as tmp:
            dup_key = Path(tmp) / "dup-key.json"
            dup_key.write_text(
                '{"assertions":[{"id":"A-1","kind":"net_exists","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            trim_id = Path(tmp) / "trim-id.json"
            trim_id.write_text(
                '{"assertions":[{"id":"A-1","kind":"manual_confirm"},{"id":" A-1 ","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            for loader in (eng_load, cov_load):
                with self.assertRaisesRegex(ValueError, "重复字段"):
                    loader(str(dup_key))
                with self.assertRaisesRegex(ValueError, "重复断言 ID"):
                    loader(str(trim_id))

    def test_render_diff_html_severity_filter_csv_and_surrogates(self):
        xss = "<script>alert(2)</script>\ud800"
        old = {
            "case": "demo",
            "generated_at": "2026-12-30T00:00:00",
            "results": [{"id": "A-1", "kind": "net_exists", "verdict": "PASS", "description": "ok"}],
        }
        new = {
            "case": xss,
            "generated_at": "2026-12-31T00:00:00",
            "results": [{"id": "A-1", "kind": "net_exists", "verdict": "FAIL", "description": xss}],
        }
        diff = compare_reports(old, new, fail_on="new-fail")
        html = render_diff_html(diff)
        html.encode("utf-8")
        for marker in ('id="dsev-filter"', "exportDiffCsv()", "\\uFEFF", "DIFF_CASE_NAME", 'data-severity='):
            self.assertIn(marker, html)
        self.assertNotIn("<script>alert(2)</script>", html)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", html)

    def test_sarif_rules_enriched_and_partial_fingerprints_stable(self):
        rep = {
            "case": "demo-board",
            "results": [
                {"id": "A-1", "kind": "pin_floating", "verdict": "FAIL", "description": "U1.3 悬空"},
                {"id": "A-2", "kind": "unknown_custom_kind", "verdict": "UNVERIFIABLE", "description": "未知类型"},
            ],
        }
        sarif = report_to_sarif(rep)
        run = sarif["runs"][0]
        rules = {r["id"]: r for r in run["tool"]["driver"]["rules"]}
        self.assertNotEqual(rules["pin_floating"]["shortDescription"]["text"], "pin_floating")
        self.assertIn("default_severity", rules["pin_floating"]["properties"])
        self.assertEqual(rules["unknown_custom_kind"]["shortDescription"]["text"], "unknown_custom_kind")
        fps = [res["partialFingerprints"]["assertboard/v1"] for res in run["results"]]
        self.assertEqual(fps, ["demo-board::A-1::pin_floating", "demo-board::A-2::unknown_custom_kind"])

        old = {"case": "demo-board", "results": [{"id": "A-1", "kind": "pin_floating", "verdict": "PASS", "description": "ok"}]}
        diff = compare_reports(old, {"case": "demo-board", "results": [rep["results"][0]]}, fail_on="new-fail")
        dsarif = diff_to_sarif(diff)
        drun = dsarif["runs"][0]
        self.assertNotEqual(drun["tool"]["driver"]["rules"][0]["shortDescription"]["text"], "pin_floating")
        self.assertEqual(
            drun["results"][0]["partialFingerprints"]["assertboard/v1"],
            "demo-board::A-1::pin_floating",
        )

    def test_junit_xml_valid_with_control_chars_and_policies(self):
        nasty = "bad\x00\x0btext <>&\"'\ud800"
        rep = {
            "case": nasty,
            "results": [
                {"id": "A-1", "kind": "net_exists", "verdict": "FAIL", "description": nasty, "evidence": nasty},
                {"id": "A-2", "kind": "manual_confirm", "verdict": "UNVERIFIABLE", "description": nasty},
            ],
        }
        xml_unv_block = report_to_junit(rep, fail_on="new-fail-or-unverifiable")
        root = ET.fromstring(xml_unv_block)
        self.assertEqual(root.find("testsuite").attrib["failures"], "2")

        xml_empty = report_to_junit({"case": "empty", "results": []}, fail_on="any-fail")
        root_empty = ET.fromstring(xml_empty)
        self.assertEqual(root_empty.find("testsuite").attrib["failures"], "1")

        old = {"case": "demo", "results": [{"id": "A-1", "kind": "net_exists", "verdict": "PASS", "description": "ok"}]}
        new = {
            "case": "demo",
            "results": [
                {"id": "A-1", "kind": "net_exists", "verdict": "FAIL", "description": nasty},
                {"id": "A-2", "kind": "manual_confirm", "verdict": "UNVERIFIABLE", "description": nasty},
            ],
        }
        diff = compare_reports(old, new, fail_on="new-fail-or-unverifiable")
        dxml = junit_for_diff(diff)
        droot = ET.fromstring(dxml)
        self.assertEqual(droot.find("testsuite").attrib["failures"], "2")

    def test_intent_coverage_fenced_code_and_escaped_pipes(self):
        md = (
            "\ufeff## 1. 供电需求\n"
            "```markdown\n"
            "## 伪造标题（不应被解析）\n"
            "```\n"
            "| 项 | 说明 |\n"
            "|---|---|\n"
            "| VCC\\|5V | 主电源轨 |\n"
            "## 2. 接口保护\n"
            "ESD 要求。\n"
        )
        sections = parse_intent_sections(md)
        titles = [s["normalized"] for s in sections]
        self.assertEqual(titles, ["供电需求", "接口保护"])
        self.assertIn("VCC|5V", [item["label"] for item in sections[0]["subitems"]])

    def test_compare_reports_strips_assertion_ids_consistently(self):
        old = {
            "case": "demo",
            "results": [
                {"id": "A1", "kind": "net_exists", "verdict": "FAIL", "description": "missing"},
                {"id": " A2 ", "kind": "net_exists", "verdict": "PASS", "description": "ok"},
            ],
        }
        new = {
            "case": "demo",
            "results": [
                {"id": " A1 ", "kind": "net_exists", "verdict": "FAIL", "description": "missing"},
                {"id": "A2", "kind": "net_exists", "verdict": "PASS", "description": "ok"},
            ],
        }
        diff = compare_reports(old, new, fail_on="new-fail")
        s = diff["summary"]
        self.assertEqual(s["persisting"], 1)
        self.assertEqual(s["unchanged"], 1)
        self.assertEqual(s["new_fail"], 0)
        self.assertEqual(s["removed"], 0)
        self.assertEqual(s["added"], 0)
        self.assertTrue(diff["gate"]["passed"])

    def test_intent_coverage_rejects_bytes_pathlike_and_strips_ids(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.intent_coverage import evaluate_intent_coverage

        class _BytesPath:
            def __fspath__(self):
                return b"intent_dir"

        with self.assertRaises(ValueError):
            evaluate_intent_coverage(_BytesPath())  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            (tdir / "intent.md").write_text("## 1. 供电需求\n需要 3V3。\n", encoding="utf-8")
            (tdir / "assertions.json").write_text(
                json.dumps(
                    {"assertions": [{"id": " A-01 ", "kind": "net_exists", "source": "intent.md 供电需求"}]},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                evaluate_intent_coverage(str(tdir), _BytesPath())  # type: ignore[arg-type]
            rep = evaluate_intent_coverage(str(tdir))
        self.assertEqual(rep["sections"][0]["assertion_ids"], ["A-01"])

    def test_diff_and_gate_html_fail_closed_on_non_bool_passed(self):
        for raw_passed in ("false", "true", 1, None):
            diff_html = render_diff_html({"old": {}, "new": {}, "gate": {"passed": raw_passed}, "summary": {}, "buckets": {}})
            gate_html = render_gate_html({"case": "demo", "gate": {"passed": raw_passed}})
            self.assertIn("门禁阻断 · BLOCKED", diff_html)
            self.assertNotIn("门禁通过 · PASSED", diff_html)
            self.assertIn("门禁阻断 · BLOCKED", gate_html)
            self.assertNotIn("门禁通过 · PASSED", gate_html)

        self.assertIn(
            "门禁通过 · PASSED",
            render_diff_html({"old": {}, "new": {}, "gate": {"passed": True}, "summary": {}, "buckets": {}}),
        )
        self.assertIn(
            "门禁通过 · PASSED",
            render_gate_html({"case": "demo", "gate": {"passed": True}}),
        )

    def test_diff_load_report_and_write_text_reject_bytes_pathlike_and_blank(self):
        from assertboard.diff import load_report, write_text

        class _BytesPath:
            def __fspath__(self):
                return b"report.json"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath(), "   ", b"report.json"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load_report(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    write_text(bad, "{}")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
