"""v0.6 工作流增强测试：风险分级、原因码、版本对比/门禁、模板包、异形焊盘。"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from assertboard import __version__
from assertboard.assertion import Result, Verdict
from assertboard.cli import main
from assertboard.diff import (
    compare_reports,
    diff_to_sarif,
    gate_report,
    load_report,
    junit_for_diff,
    render_diff_markdown,
    report_to_junit,
    report_to_sarif,
    validate_report,
)
from assertboard.engine import build_context, load_assertions, run_case
from assertboard.evaluators import available_kinds
from assertboard.evidence.pcb import _polygon_pad_extent, load_pcb
from assertboard.llm.prompt import check_param_types
from assertboard.reasons import (
    REASON_LABELS,
    annotation_for,
    classify_unverifiable,
    decidability_summary,
    extract_remediation,
)
from assertboard.severity import (
    BLOCKER_KINDS,
    DECISION_LABELS,
    MINOR_KINDS,
    SEVERITIES,
    release_summary,
    resolve_severity,
)
from assertboard.templates import MODULE_ORDER, _usb_diff_nets, detect_modules, suggest_for_context

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _case(name: str) -> str:
    return os.path.join(REPO, "cases", name)


def _report_result(rid: str, verdict: str, kind: str = "component_value", severity: str = "") -> dict:
    d = {"id": rid, "kind": kind, "description": rid, "verdict": verdict}
    if severity:
        d["severity"] = severity
    return d


class TestSeverity(unittest.TestCase):
    def test_severity_sets_are_consistent(self):
        kinds = set(available_kinds())
        self.assertEqual(len(kinds), 144)
        self.assertFalse(BLOCKER_KINDS & MINOR_KINDS, "blocker 与 minor 集合不得重叠")
        for kind in kinds:
            self.assertIn(resolve_severity(kind), SEVERITIES)
        for kind in BLOCKER_KINDS:
            self.assertIn(kind, kinds, f"BLOCKER_KINDS 含未知 kind: {kind}")
        for kind in MINOR_KINDS:
            self.assertIn(kind, kinds, f"MINOR_KINDS 含未知 kind: {kind}")

    def test_override(self):
        self.assertEqual(resolve_severity("net_connectivity"), "blocker")
        self.assertEqual(resolve_severity("net_connectivity", "minor"), "minor")
        self.assertEqual(resolve_severity("net_connectivity", "bogus"), "blocker")
        self.assertEqual(resolve_severity("manual_confirm"), "minor")
        self.assertEqual(resolve_severity("some_unknown_kind"), "major")

    def test_release_summary_decisions(self):
        self.assertEqual(release_summary([])["decision"], "NO_GO")
        pass_all = release_summary([
            Result(assertion_id="A", kind="component_value", description="", verdict=Verdict.PASS),
            Result(assertion_id="B", kind="net_connectivity", description="", verdict=Verdict.PASS),
        ])
        self.assertEqual(pass_all["decision"], "PASS")
        self.assertEqual(pass_all["label"], DECISION_LABELS["PASS"])
        self.assertEqual(pass_all["blocking_ids"], [])

        blocker_fail = release_summary([
            Result(assertion_id="A", kind="net_connectivity", description="", verdict=Verdict.FAIL),
        ])
        self.assertEqual(blocker_fail["decision"], "NO_GO")
        self.assertEqual(blocker_fail["blocking_ids"], ["A"])

        minor_fail = release_summary([
            Result(assertion_id="M", kind="manual_confirm", description="", verdict=Verdict.FAIL),
        ])
        self.assertEqual(minor_fail["decision"], "CONDITIONAL")
        self.assertEqual(minor_fail["conditional_ids"], ["M"])

        any_unv = release_summary([
            Result(assertion_id="U", kind="component_value", description="", verdict=Verdict.UNVERIFIABLE),
        ])
        self.assertEqual(any_unv["decision"], "CONDITIONAL")
        self.assertEqual(any_unv["conditional_ids"], ["U"])
        self.assertEqual(any_unv["severity_counts"]["major"]["UNVERIFIABLE"], 1)

        info_only = release_summary([
            Result(assertion_id="I", kind="component_value", description="", verdict=Verdict.FAIL, severity="info"),
            Result(assertion_id="J", kind="component_value", description="", verdict=Verdict.UNVERIFIABLE, severity="info"),
        ])
        self.assertEqual(info_only["decision"], "PASS")
        self.assertEqual(info_only["blocking_ids"], [])
        self.assertEqual(info_only["conditional_ids"], [])
        self.assertEqual(info_only["severity_counts"]["info"]["FAIL"], 1)
        self.assertEqual(info_only["severity_counts"]["info"]["UNVERIFIABLE"], 1)

    def test_release_summary_accepts_dict_and_reads_id_or_assertion_id(self):
        items = [
            {"id": "X", "kind": "net_connectivity", "verdict": "FAIL"},
            {"assertion_id": "Y", "kind": "manual_confirm", "verdict": "UNVERIFIABLE"},
        ]
        r = release_summary(items)
        self.assertEqual(r["decision"], "NO_GO")
        self.assertEqual(r["blocking_ids"], ["X"])
        self.assertEqual(r["conditional_ids"], ["Y"])

        # 批次 BD：release_summary 与 decidability_summary 一样兼容整份报告 dict
        rep_in = {"case": "r", "results": items}
        self.assertEqual(release_summary(rep_in), release_summary(items))
        self.assertEqual(decidability_summary(rep_in)["unverifiable"], 1)

        # 批次 BD：同一 Report 的 summary / release / decidability 对大小写与首尾空白 verdict 三方一致
        from assertboard.assertion import Report

        mixed_rep = Report(
            case="mix",
            results=[
                {"id": "A", "kind": "component_count", "verdict": "pass"},
                {"id": "B", "kind": "component_count", "verdict": " pass "},
                {"id": "C", "kind": "component_count", "verdict": " FAIL\n"},
            ],
        )
        d_mix = mixed_rep.to_dict()
        self.assertEqual(d_mix["summary"], {"total": 3, "pass": 2, "fail": 1, "unverifiable": 0, "error": 0})
        self.assertEqual(d_mix["decidability"]["pass"], 2)
        self.assertEqual(d_mix["decidability"]["fail"], 1)
        self.assertEqual(d_mix["release"]["decision"], "NO_GO")
        self.assertEqual(d_mix["release"]["invalid_ids"], [])
        self.assertEqual(Result("Q", "component_count", "", "pass").to_dict()["verdict"], "PASS")  # type: ignore[arg-type]
        self.assertEqual(mixed_rep.count(Verdict.PASS), 2)
        self.assertEqual(mixed_rep.count("pass"), 2)

        # 畸形/未知判定值仍保持原有占位文本与 NO_GO 兜底，且 summary/release 不互相矛盾
        unk = Report(case="u", results=[{"id": "Z", "kind": "component_count", "verdict": "MAYBE"}]).to_dict()
        self.assertEqual(unk["results"][0]["verdict"], "MAYBE")
        self.assertEqual(unk["summary"]["pass"], 0)
        self.assertEqual(unk["release"]["decision"], "NO_GO")
        self.assertEqual(unk["release"]["invalid_ids"], ["Z"])

        # reason_code 首尾空白规范化（空白-only 在 UNV 上归 OTHER）
        dec_ws = decidability_summary([
            {"verdict": "UNVERIFIABLE", "reason_code": " MANUAL_JUDGMENT "},
            {"verdict": "UNVERIFIABLE", "reason_code": "   "},
        ])
        self.assertEqual(dec_ws["unverifiable_by_reason"], {"MANUAL_JUDGMENT": 1, "OTHER": 1})

    def test_report_and_cli_release_fields(self):
        report = run_case(_case("ldo-3v3-min"))
        data = report.to_dict()
        self.assertEqual(data["summary"]["total"], 66)
        self.assertEqual(data["release"]["decision"], "CONDITIONAL")
        self.assertEqual(data["release"]["blocking_ids"], [])
        self.assertEqual(len(data["release"]["conditional_ids"]), 5)
        self.assertNotIn("release", data["summary"])
        self.assertEqual(data["decidability"]["total"], 66)
        self.assertEqual(data["decidability"]["unverifiable"], 5)
        # 每条结果都带默认分级
        self.assertTrue(all(r.get("severity") in SEVERITIES for r in data["results"]))
        # 旧版报告（无 severity / reason_code）仍可计算结论
        legacy = {"results": [{"id": "L", "kind": "net_connectivity", "verdict": "FAIL"}]}
        self.assertEqual(release_summary(legacy["results"])["decision"], "NO_GO")


class TestReasons(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify_unverifiable("manual_confirm", "", ""), "MANUAL_JUDGMENT")
        self.assertEqual(classify_unverifiable("pcb_net_routed", "GND 只靠铺铜连通"), "GEOMETRY_INCOMPLETE")
        self.assertEqual(classify_unverifiable("topology_path", "多引脚器件内部导通关系不可判定"), "TOPOLOGY_UNDECIDABLE")
        self.assertEqual(classify_unverifiable("foo", "证据缺失，未归档"), "EVIDENCE_MISSING")
        self.assertEqual(classify_unverifiable("foo", "没有适用的对象"), "RULE_NOT_APPLICABLE")
        self.assertEqual(classify_unverifiable("foo", "模型结论分歧"), "MODEL_DISAGREEMENT")
        self.assertEqual(classify_unverifiable("foo", "完全未知原因"), "OTHER")

    def test_geometry_clues_take_precedence_over_generic_missing_wording(self):
        self.assertEqual(
            classify_unverifiable("pcb_edge_clearance", "铺铜几何数据缺失，间距无法判定"),
            "GEOMETRY_INCOMPLETE",
        )
        self.assertEqual(
            classify_unverifiable("pcb_net_routed", "缺少层信息未知的几何证据"),
            "GEOMETRY_INCOMPLETE",
        )
        self.assertEqual(
            classify_unverifiable(
                "pcb_net_routed",
                "走线 t1 的几何/线宽无效，未纳入连通性判定；焊盘 U1.1 的几何/钻孔/层信息无效，未纳入连通性判定",
            ),
            "GEOMETRY_INCOMPLETE",
        )
        # 纯证据缺失（不含几何线索）仍归 EVIDENCE_MISSING。
        self.assertEqual(classify_unverifiable("foo", "证据缺失，未归档"), "EVIDENCE_MISSING")

    def test_remediation_extract_and_default(self):
        code, rem = annotation_for("manual_confirm", "无客观判据；建议验证方法：实测电流并对照曲线")
        self.assertEqual(code, "MANUAL_JUDGMENT")
        self.assertEqual(rem, "实测电流并对照曲线")
        self.assertIn("示波器", extract_remediation("建议验证方法: 用示波器测波形", "MANUAL_JUDGMENT"))
        self.assertEqual(extract_remediation("", "EVIDENCE_MISSING"), "补齐缺失的导出文件、运行时证据或系统库属性后重新运行断言")
        self.assertEqual(extract_remediation("没有建议", "OTHER"), "人工复核该断言")
        for code in REASON_LABELS:
            self.assertIsInstance(extract_remediation("", code), str)
            self.assertTrue(extract_remediation("", code))

    def test_decidability_summary(self):
        rows = [
            {"verdict": "PASS", "reason_code": ""},
            {"verdict": "FAIL", "reason_code": ""},
            {"verdict": "UNVERIFIABLE", "reason_code": "MANUAL_JUDGMENT"},
            {"verdict": "UNVERIFIABLE", "reason_code": "EVIDENCE_MISSING"},
            {"verdict": "UNVERIFIABLE", "reason_code": ""},
            {"verdict": "ERROR", "reason_code": ""},
        ]
        s = decidability_summary(rows)
        self.assertEqual((s["total"], s["decidable"], s["pass"], s["fail"], s["unverifiable"], s["error"]), (6, 2, 1, 1, 3, 1))
        self.assertEqual(s["decidable_rate"], round(2 / 6, 4))
        self.assertEqual(s["unverifiable_by_reason"], {"EVIDENCE_MISSING": 1, "MANUAL_JUDGMENT": 1, "OTHER": 1})
        self.assertEqual(decidability_summary([])["decidable_rate"], 0.0)

        # 原因码归因对坏 __str__ / 超大整数 / 不可哈希 code 与畸形入参安全降级。
        from assertboard.reasons import classify_unverifiable, extract_remediation

        class _BadStrReason(RuntimeError):
            def __str__(self):
                raise RuntimeError("broken __str__")

        self.assertEqual(classify_unverifiable("k", note=10**5000), "OTHER")
        self.assertEqual(classify_unverifiable("k", note="铺铜缺失\ud800"), "GEOMETRY_INCOMPLETE")
        self.assertIsInstance(extract_remediation(10**5000, []), str)
        self.assertIsInstance(extract_remediation(_BadStrReason(), "OTHER"), str)
        self.assertEqual(decidability_summary(None)["total"], 0)
        self.assertEqual(decidability_summary(10**5000)["total"], 0)
        s_weird = decidability_summary([
            {"verdict": "UNVERIFIABLE", "reason_code": 10**5000},
            {"verdict": "PASS\ud800"},
        ])
        self.assertEqual(s_weird["total"], 2)
        self.assertEqual(sum(s_weird["unverifiable_by_reason"].values()), 1)

    def test_real_case_decidability(self):
        report = run_case(_case("ldo-3v3-min"))
        s = report.decidability
        self.assertEqual((s["total"], s["pass"], s["fail"], s["unverifiable"]), (66, 61, 0, 5))
        self.assertEqual(
            s["unverifiable_by_reason"],
            {"EVIDENCE_MISSING": 1, "MANUAL_JUDGMENT": 3, "TOPOLOGY_UNDECIDABLE": 1},
        )
        unv = [r for r in report.results if r.verdict == Verdict.UNVERIFIABLE]
        self.assertTrue(all(r.reason_code for r in unv))
        self.assertTrue(all(r.remediation for r in unv))


class TestDiffAndGate(unittest.TestCase):
    def _reports(self):
        old = {
            "case": "board-v1", "generated_at": "t1",
            "results": [
                _report_result("A", "PASS"),
                _report_result("B", "FAIL"),
                _report_result("C", "FAIL"),
                _report_result("D", "PASS"),
                _report_result("E", "UNVERIFIABLE"),
                _report_result("F", "PASS"),
                _report_result("H", "FAIL"),
            ],
        }
        new = {
            "case": "board-v2", "generated_at": "t2",
            "results": [
                _report_result("A", "FAIL"),
                _report_result("B", "PASS"),
                _report_result("C", "FAIL"),
                _report_result("D", "UNVERIFIABLE"),
                _report_result("E", "PASS"),
                _report_result("F", "PASS"),
                _report_result("G", "FAIL"),
            ],
        }
        return old, new

    def test_buckets_and_summary(self):
        old, new = self._reports()
        diff = compare_reports(old, new)
        b = diff["buckets"]
        self.assertEqual([x["id"] for x in b["fixed"]], ["B"])
        self.assertEqual([x["id"] for x in b["new_fail"]], ["A", "G"])
        self.assertEqual([x["id"] for x in b["persisting"]], ["C"])
        self.assertEqual([x["id"] for x in b["new_unverifiable"]], ["D"])
        self.assertEqual([x["id"] for x in b["unverifiable_resolved"]], ["E"])
        self.assertEqual([x["id"] for x in b["unchanged"]], ["F"])
        self.assertEqual([x["id"] for x in b["removed"]], ["H"])
        s = diff["summary"]
        self.assertEqual((s["old_total"], s["new_total"], s["fixed"], s["new_fail"], s["persisting"]), (7, 7, 1, 2, 1))
        self.assertEqual((s["new_unverifiable"], s["unverifiable_resolved"], s["unchanged"], s["removed"]), (1, 1, 1, 1))
        self.assertEqual(s["release_old"], "NO_GO")
        self.assertEqual(s["release_new"], "NO_GO")

    def test_fail_to_error_is_a_new_blocking_failure(self):
        """旧 FAIL 变为 ERROR 是新出现的求值错误，必须归入 new_fail 并阻断。"""
        old = {"case": "a", "results": [_report_result("A", "FAIL")]}
        new = {"case": "a", "results": [_report_result("A", "ERROR")]}
        diff = compare_reports(old, new, fail_on="new-fail")
        self.assertEqual([x["id"] for x in diff["buckets"]["new_fail"]], ["A"])
        self.assertEqual(diff["buckets"]["persisting"], [])
        self.assertFalse(diff["gate"]["passed"])
        # 旧 ERROR 仍为 ERROR 属于存量问题，不重复计为新引入。
        old_err = {"case": "a", "results": [_report_result("A", "ERROR")]}
        still_err = compare_reports(old_err, new, fail_on="new-fail")
        self.assertEqual(still_err["buckets"]["new_fail"], [])
        self.assertEqual([x["id"] for x in still_err["buckets"]["persisting"]], ["A"])

    def test_policies(self):
        old, new = self._reports()
        d_new = compare_reports(old, new, fail_on="new-fail")
        self.assertFalse(d_new["gate"]["passed"])
        # 仅新增 UNVERIFIABLE：new-fail 通过，new-fail-or-unverifiable 阻断
        old2 = {"case": "a", "results": [_report_result("A", "PASS")]}
        new2 = {"case": "a", "results": [_report_result("A", "UNVERIFIABLE")]}
        self.assertTrue(compare_reports(old2, new2, fail_on="new-fail")["gate"]["passed"])
        self.assertFalse(compare_reports(old2, new2, fail_on="new-fail-or-unverifiable")["gate"]["passed"])
        # 全量 any-fail：无新增但存量 FAIL 仍阻断；全部 PASS 才通过
        old3 = {"case": "b", "results": [_report_result("X", "FAIL")]}
        new3 = {"case": "b", "results": [_report_result("X", "FAIL")]}
        self.assertTrue(compare_reports(old3, new3, fail_on="new-fail")["gate"]["passed"])
        self.assertFalse(compare_reports(old3, new3, fail_on="any-fail")["gate"]["passed"])
        all_pass = {"case": "c", "results": [_report_result("X", "PASS")]}
        self.assertTrue(compare_reports(all_pass, all_pass, fail_on="any-fail")["gate"]["passed"])
        with self.assertRaises(ValueError):
            compare_reports(old, new, fail_on="bogus")

    def test_diff_markdown_tolerates_missing_release_and_table_chars(self):
        old = {"case": "c", "release": None, "results": [{
            "id": "A|1", "kind": "k|x", "description": "line1\nline2|x", "verdict": "PASS",
        }]}
        new = {"case": "c", "release": "legacy", "results": [{
            "id": "A|1", "kind": "k|x", "description": "line1\nline2|x", "verdict": "FAIL",
        }]}
        md = render_diff_markdown(compare_reports(old, new))
        self.assertIn("A\\|1", md)
        self.assertIn("line1<br>line2\\|x", md)
        self.assertIn("`k\\|x`", md)

    def test_sarif_and_junit(self):
        old, new = self._reports()
        diff = compare_reports(old, new)
        md = render_diff_markdown(diff)
        self.assertIn("版本增量验收报告", md)
        self.assertIn("新引入 FAIL/ERROR", md)

        sarif = diff_to_sarif(diff)
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["tool"]["driver"]["name"], "AssertBoard")
        self.assertEqual(sarif["runs"][0]["tool"]["driver"]["version"], __version__)
        levels = {r["properties"]["assertion_id"]: r["level"] for r in sarif["runs"][0]["results"]}
        self.assertEqual(levels, {"A": "error", "G": "error", "D": "warning"})

        sarif_full = report_to_sarif(new)
        self.assertEqual({r["properties"]["assertion_id"] for r in sarif_full["runs"][0]["results"]}, {"A", "C", "G", "D"})

        junit = junit_for_diff(diff, new)
        root = ET.fromstring(junit)
        suite = root.find("testsuite")
        self.assertIsNotNone(suite)
        self.assertEqual(suite.get("tests"), "7")
        self.assertEqual(suite.get("failures"), "2")  # A, G 新增
        self.assertEqual(suite.get("skipped"), "2")  # C 存量 FAIL + D 新 UNV
        self.assertEqual(len(suite.findall("testcase")), 7)

        # 门禁策略与 JUnit 失败计数必须一致（防 CI 仅凭 JUnit 误判放行）
        old_c = {"case": "x", "results": [_report_result("A", "PASS"), _report_result("B", "PASS")]}
        new_c = {"case": "x", "results": [_report_result("A", "UNVERIFIABLE"), _report_result("B", "FAIL")]}
        d_unv = compare_reports(old_c, new_c, fail_on="new-fail-or-unverifiable")
        self.assertFalse(d_unv["gate"]["passed"])
        su = ET.fromstring(junit_for_diff(d_unv, new_c)).find("testsuite")
        self.assertEqual((su.get("tests"), su.get("failures"), su.get("errors"), su.get("skipped")), ("2", "2", "0", "0"))

        su_any_u = ET.fromstring(report_to_junit(new_c, fail_on="new-fail-or-unverifiable")).find("testsuite")
        self.assertEqual((su_any_u.get("failures"), su_any_u.get("skipped")), ("2", "0"))
        su_any_pass = ET.fromstring(report_to_junit(new_c, fail_on="any-fail")).find("testsuite")
        self.assertEqual((su_any_pass.get("failures"), su_any_pass.get("skipped")), ("1", "1"))
        self.assertEqual(
            ET.fromstring(report_to_junit(new_c)).find("testsuite").get("skipped"), "1"
        )

        old_p = {"case": "x", "results": [_report_result("A", "FAIL"), _report_result("B", "PASS")]}
        new_p = {"case": "x", "results": [_report_result("A", "FAIL"), _report_result("B", "PASS")]}
        for policy in ("new-fail", "new-fail-or-unverifiable", "any-fail"):
            d_p = compare_reports(old_p, new_p, fail_on=policy)
            s_j = ET.fromstring(junit_for_diff(d_p, new_p)).find("testsuite")
            nf, ne = int(s_j.get("failures")), int(s_j.get("errors"))
            if d_p["gate"]["passed"]:
                self.assertEqual((nf, ne), (0, 0), policy)
            else:
                self.assertGreater(nf + ne, 0, policy)

        empty_new = {"case": "x", "results": []}
        d_emp = compare_reports(old_p, empty_new, fail_on="new-fail")
        self.assertFalse(d_emp["gate"]["passed"])
        s_emp = ET.fromstring(junit_for_diff(d_emp, empty_new)).find("testsuite")
        self.assertEqual((s_emp.get("tests"), s_emp.get("failures")), ("1", "1"))
        s_emp_rep = ET.fromstring(report_to_junit(empty_new, fail_on="any-fail")).find("testsuite")
        self.assertEqual((s_emp_rep.get("tests"), s_emp_rep.get("failures")), ("1", "1"))
        with self.assertRaises(ValueError):
            report_to_junit(new_c, fail_on="bogus")
        with self.assertRaises(ValueError):
            junit_for_diff({"gate": {"policy": "bogus"}, "new": {}, "buckets": {}}, new_c)

        md_add_rem = render_diff_markdown(
            compare_reports(
                {"case": "x", "results": [_report_result("A", "PASS"), _report_result("B", "FAIL")]},
                {"case": "x", "results": [_report_result("A", "PASS"), _report_result("C", "PASS")]},
            )
        )
        self.assertIn("新增断言", md_add_rem)
        self.assertIn("移除断言", md_add_rem)
        self.assertNotIn("前后报告未发现判定变化。", md_add_rem)
        md_unchanged = render_diff_markdown(
            compare_reports(
                {"case": "x", "results": [_report_result("A", "PASS")]},
                {"case": "x", "results": [_report_result("A", "PASS")]},
            )
        )
        self.assertIn("前后报告未发现判定变化。", md_unchanged)

        # 批次 AG：含孤立代理字符/超大整数字段时各格式渲染可编码且 JUnit 可解析
        old_s = {"case": "c\ud800", "results": [{"id": "A", "kind": "k", "verdict": "PASS", "description": "d\ud800"}]}
        new_s = {"case": "c\ud800", "results": [
            {"id": "A", "kind": 10**5000, "verdict": "FAIL", "description": "d\ud800", "note": "n\ud800"}
        ]}
        d_s = compare_reports(old_s, new_s)
        render_diff_markdown(d_s).encode("utf-8")
        json.dumps(d_s, ensure_ascii=False).encode("utf-8")
        json.dumps(diff_to_sarif(d_s), ensure_ascii=False).encode("utf-8")
        json.dumps(report_to_sarif(new_s), ensure_ascii=False).encode("utf-8")
        ET.fromstring(junit_for_diff(d_s, new_s))
        ET.fromstring(report_to_junit(new_s))
        with self.assertRaises(ValueError):
            render_diff_markdown(None)
        with self.assertRaises(ValueError):
            diff_to_sarif({"new": {}})
        with self.assertRaises(ValueError):
            junit_for_diff({}, new_s)
        junit_fallback = junit_for_diff(
            {"gate": {"policy": "new-fail"}, "buckets": {"new_fail": [{"id": "GHOST"}]}},
            [1, 2],
        )
        ET.fromstring(junit_fallback)
        with self.assertRaises(ValueError):
            gate_report(new_s, fail_on=10**5000)
        with self.assertRaises(ValueError):
            compare_reports(old_s, new_s, fail_on=10**5000)

        # 批次 AQ：validate_report 拒绝 id/verdict 孤立代理（防 _index 清洗后碰撞）且 source 代理不污染异常编码
        with self.assertRaises(ValueError):
            validate_report({"results": [{"id": "A" + chr(0xD800), "verdict": "PASS"}]})
        with self.assertRaises(ValueError):
            validate_report({"results": [{"id": "A", "verdict": "PASS" + chr(0xD800)}]})
        try:
            validate_report({"results": "bad"}, source="源" + chr(0xD800))
        except ValueError as _ve_aq:
            _ve_aq.args[0].encode("utf-8")
        else:
            self.fail("expected ValueError")

        from assertboard.severity import release_summary as _rs_aq
        self.assertEqual(_rs_aq(None)["decision"], "NO_GO")
        self.assertEqual(_rs_aq(5)["decision"], "NO_GO")

        # 批次 BC：report_to_junit 的 note 为超大整数（10**5000）时不抛 ValueError 且 XML 可解析
        big_note = 10**5000
        for _verdict, _kw in (
            ("ERROR", {}),
            ("UNVERIFIABLE", {}),
            ("UNVERIFIABLE", {"fail_on": "new-fail-or-unverifiable"}),
        ):
            xml_big_note = report_to_junit(
                {"case": "nb", "results": [{"id": "N1", "kind": "k", "verdict": _verdict, "note": big_note}]},
                **_kw,
            )
            ET.fromstring(xml_big_note)

        # 批次 BC：junit_for_diff 未传 new_report 时从 diff 桶合成阻断明细，不误报 gate-nonempty
        old_bc = {"case": "bc", "results": [
            {"id": "A", "kind": "k", "verdict": "PASS", "description": "reg"},
            {"id": "U", "kind": "k", "verdict": "PASS", "description": "unv"},
            {"id": "X", "kind": "k", "verdict": "FAIL", "description": "old"},
        ]}
        new_bc = {"case": "bc", "results": [
            {"id": "A", "kind": "k", "verdict": "FAIL", "description": "reg", "evidence": big_note},
            {"id": "U", "kind": "k", "verdict": "UNVERIFIABLE", "description": "unv"},
            {"id": "X", "kind": "k", "verdict": "FAIL", "description": "old"},
        ]}
        d_bc_n = compare_reports(old_bc, new_bc, fail_on="new-fail")
        su_bc_n = ET.fromstring(junit_for_diff(d_bc_n)).find("testsuite")
        self.assertEqual(su_bc_n.get("failures"), "1")
        self.assertEqual(su_bc_n.get("tests"), "1")
        tc_n = su_bc_n.find("testcase")
        self.assertIn("A", tc_n.get("name"))
        self.assertEqual(tc_n.find("failure").get("type"), "NewRegression")

        d_bc_u = compare_reports(old_bc, new_bc, fail_on="new-fail-or-unverifiable")
        su_bc_u = ET.fromstring(junit_for_diff(d_bc_u)).find("testsuite")
        self.assertEqual(su_bc_u.get("failures"), "2")
        ftypes_u = {tc.find("failure").get("type") for tc in su_bc_u.findall("testcase")}
        self.assertEqual(ftypes_u, {"NewRegression", "NewUnverifiable"})

        d_bc_any = compare_reports(old_bc, new_bc, fail_on="any-fail")
        su_bc_any = ET.fromstring(junit_for_diff(d_bc_any)).find("testsuite")
        self.assertEqual(su_bc_any.get("failures"), "2")
        self.assertIsNotNone(su_bc_any.find(".//failure[@type='GateFailure']"))

        # new_report 提供但 evidence 为超大整数时同样可安全输出
        ET.fromstring(junit_for_diff(d_bc_n, new_bc))
        # 真正空报告仍输出 gate-nonempty
        d_bc_empty = compare_reports(old_bc, {"case": "bc", "results": []}, fail_on="new-fail")
        su_bc_empty = ET.fromstring(junit_for_diff(d_bc_empty)).find("testsuite")
        self.assertEqual((su_bc_empty.get("tests"), su_bc_empty.get("failures")), ("1", "1"))
        self.assertEqual(su_bc_empty.find("testcase").get("name"), "gate-nonempty")

    def test_sarif_uri_is_percent_encoded_and_empty_kind_falls_back(self):
        report = {"case": "板子 1/2", "results": [
            {"id": "A", "kind": "", "verdict": "FAIL", "description": "描述"},
        ]}
        sarif = report_to_sarif(report)
        item = sarif["runs"][0]["results"][0]
        self.assertEqual(
            item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            "assertboard://%E6%9D%BF%E5%AD%90%201%2F2",
        )
        self.assertEqual(item["ruleId"], "unknown")

        old = {"case": "旧板", "results": [{"id": "A", "kind": "", "verdict": "PASS"}]}
        new = {"case": "板子 1/2", "results": [{"id": "A", "kind": "", "verdict": "FAIL"}]}
        ds = diff_to_sarif(compare_reports(old, new))
        self.assertEqual(
            ds["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            "assertboard://%E6%9D%BF%E5%AD%90%201%2F2",
        )

    def test_junit_full_report(self):
        new = {"case": "x", "results": [
            _report_result("A", "PASS"), _report_result("B", "FAIL"),
            _report_result("C", "ERROR"), _report_result("D", "UNVERIFIABLE"),
        ]}
        root = ET.fromstring(report_to_junit(new))
        suite = root.find("testsuite")
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("errors"), suite.get("skipped")), ("4", "1", "1", "1"))

    def test_junit_strips_xml_control_characters(self):
        report = {"case": "bad\x00case", "results": [{
            "id": "A\x07", "kind": "k\x1b", "verdict": "FAIL",
            "description": "desc\x00text", "evidence": "ev\x02idence", "note": "no\x0bte",
        }]}
        junit = report_to_junit(report)
        root = ET.fromstring(junit)
        suite = root.find("testsuite")
        self.assertEqual(suite.get("name"), "assertboard.badcase")
        case = suite.find("testcase")
        self.assertEqual(case.get("name"), "A k")
        self.assertEqual(case.find("failure").get("message"), "desctext")
        for bad in ("\x00", "\x02", "\x07", "\x0b", "\x1b"):
            self.assertNotIn(bad, junit)

        old = {"case": "x", "results": [_report_result("A", "UNVERIFIABLE")]}
        new = {"case": "x", "results": [{
            "id": "A", "kind": "k", "verdict": "FAIL",
            "description": "d\x00", "evidence": "e\x01", "note": "n\x08",
        }]}
        diff_junit = junit_for_diff(compare_reports(old, new), new)
        diff_root = ET.fromstring(diff_junit)
        self.assertEqual(diff_root.find("testsuite").get("failures"), "1")
        for bad in ("\x00", "\x01", "\x08"):
            self.assertNotIn(bad, diff_junit)

    def test_load_report_rejects_malformed_result_entries(self):
        with tempfile.TemporaryDirectory() as td:
            bad = os.path.join(td, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"case": "x", "results": ["not-a-dict"]}, f)
            with self.assertRaises(ValueError) as cm:
                load_report(bad)
            self.assertIn("results[0] 必须是对象", str(cm.exception))
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"case": "x", "results": [{"id": 123, "verdict": "PASS"}]}, f)
            with self.assertRaises(ValueError) as cm:
                load_report(bad)
            self.assertIn("results[0].id 必须是非空字符串", str(cm.exception))
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"case": "x", "results": [{"id": "", "verdict": "PASS"}]}, f)
            with self.assertRaises(ValueError) as cm:
                load_report(bad)
            self.assertIn("results[0].id 必须是非空字符串", str(cm.exception))

    def test_load_report_read_errors_become_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            bad_utf8 = os.path.join(td, "bad-utf8.json")
            with open(bad_utf8, "wb") as f:
                f.write(b"\xff\xfe\x00")
            bad_json = os.path.join(td, "bad-json.json")
            with open(bad_json, "w", encoding="utf-8") as f:
                f.write("{not json")
            for path in (bad_utf8, bad_json):
                with self.subTest(name=os.path.basename(path)):
                    with self.assertRaisesRegex(ValueError, "报告不可读或不是合法 JSON"):
                        load_report(path)
            bom_path = os.path.join(td, "bom.json")
            with open(bom_path, "wb") as f:
                f.write(b"\xef\xbb\xbf" + json.dumps({"case": "bom", "results": [_report_result("A", "PASS")]}).encode("utf-8"))
            self.assertEqual(load_report(bom_path)["case"], "bom")
            u16_path = os.path.join(td, "u16.json")
            with open(u16_path, "wb") as f:
                f.write(b"\xff\xfe" + '{"case": "u16", "results": []}'.encode("utf-16-le"))
            with self.assertRaisesRegex(ValueError, "报告不可读或不是合法 JSON"):
                load_report(u16_path)
            for bad_path in (0, 1, 123, 10**5000, None, "", "   "):
                with self.subTest(kind=type(bad_path).__name__):
                    with self.assertRaisesRegex(ValueError, "路径必须是非空"):
                        load_report(bad_path)
            from assertboard.diff import write_text as _write_text_diff
            with self.assertRaises(ValueError):
                _write_text_diff(0, "x")
            non_str_out = os.path.join(td, "non-str.txt")
            with self.assertRaises(ValueError):
                _write_text_diff(non_str_out, 123)
            self.assertFalse(os.path.exists(non_str_out))

    def test_empty_results_never_pass_gate(self):
        empty = {"case": "x", "results": []}
        g = gate_report(empty, fail_on="any-fail")
        self.assertFalse(g["gate"]["passed"])
        self.assertEqual(g["release"]["decision"], "NO_GO")
        self.assertIn("为空", g["gate"]["rule"])

        good = {"case": "x", "results": [_report_result("A", "PASS")]}
        for old, new in ((empty, empty), (good, empty)):
            d = compare_reports(old, new)
            self.assertFalse(d["gate"]["passed"])
            self.assertIn("为空", d["gate"]["rule"])
        self.assertTrue(compare_reports(empty, good)["gate"]["passed"])

    def test_unknown_verdict_is_rejected_and_never_releases_pass(self):
        for bad_verdict in ("MAYBE", "FIAL", "pass", ""):
            bad = {"case": "x", "results": [{"id": "A", "verdict": bad_verdict}]}
            with self.assertRaises(ValueError):
                validate_report(bad)
            with self.assertRaises(ValueError):
                gate_report(bad)
            with self.assertRaises(ValueError):
                report_to_sarif(bad)
            with self.assertRaises(ValueError):
                report_to_junit(bad)
        with tempfile.TemporaryDirectory() as td:
            bad = os.path.join(td, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"case": "x", "results": [{"id": "A", "verdict": "MAYBE"}]}, f)
            with self.assertRaises(ValueError) as cm:
                load_report(bad)
            self.assertIn("verdict 必须是", str(cm.exception))
        rel = release_summary([{"id": "A", "kind": "net_connectivity", "verdict": "MAYBE"}])
        self.assertEqual(rel["decision"], "NO_GO")
        self.assertEqual(rel["invalid_ids"], ["A"])
        self.assertIn("判定值无效", rel["reason"])

    def test_duplicate_report_result_ids_are_rejected(self):
        dup = {"case": "x", "results": [
            _report_result("A", "PASS"), _report_result("A", "FAIL"),
        ]}
        with self.assertRaises(ValueError) as cm:
            validate_report(dup)
        self.assertIn("重复断言 ID: A", str(cm.exception))
        with self.assertRaises(ValueError):
            gate_report(dup)
        with self.assertRaises(ValueError):
            compare_reports({"case": "x", "results": [_report_result("A", "PASS")]}, dup)
        with self.assertRaises(ValueError):
            report_to_sarif(dup)
        with self.assertRaises(ValueError):
            report_to_junit(dup)
        # 批次 AG：kind 为超大整数时门禁/增量/投板结论不崩
        big_kind = {"case": "x", "results": [{"id": "A", "kind": 10**5000, "verdict": "FAIL"}]}
        validate_report(big_kind)
        self.assertFalse(gate_report(big_kind)["gate"]["passed"])
        compare_reports(big_kind, big_kind)
        json.dumps(report_to_sarif(big_kind), ensure_ascii=False).encode("utf-8")
        ET.fromstring(report_to_junit(big_kind))

    def test_load_assertions_read_errors_become_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            bad_utf8 = os.path.join(td, "bad-utf8.json")
            with open(bad_utf8, "wb") as f:
                f.write(b"\xff\xfe\x00")
            bad_json = os.path.join(td, "bad-json.json")
            with open(bad_json, "w", encoding="utf-8") as f:
                f.write("{not json")
            for path in (bad_utf8, bad_json):
                with self.subTest(name=os.path.basename(path)):
                    with self.assertRaisesRegex(ValueError, "断言集不可读或不是合法 JSON"):
                        load_assertions(path)
            with self.assertRaises(FileNotFoundError):
                load_assertions(os.path.join(td, "missing.json"))
            # 非路径类型（尤其 int 会被 open 当作文件描述符）必须在 open 前拒绝
            for bad_path in (0, 1, 123, None, "", "   ", [], {}):
                with self.subTest(path=bad_path):
                    with self.assertRaisesRegex(ValueError, "路径必须是非空"):
                        load_assertions(bad_path)
            from pathlib import Path as _P
            with self.assertRaisesRegex(ValueError, "不可读或不是合法 JSON"):
                load_assertions(_P(bad_json))
            from unittest import mock
            with self.assertRaisesRegex(ValueError, "路径必须是非空"):
                load_assertions(10**5000)
            valid_json = os.path.join(td, "valid-for-mock.json")
            with open(valid_json, "w", encoding="utf-8") as f:
                f.write("{}")
            with mock.patch("json.load", return_value={"assertions": [{"id": "A", "kind": 10**5000}]}):
                with self.assertRaisesRegex(ValueError, r"assertions\[0\] 字段非法"):
                    load_assertions(valid_json)

    def test_build_context_normalizes_null_project_paths_and_case(self):
        with tempfile.TemporaryDirectory() as td:
            case = os.path.join(td, "case-dir")
            os.makedirs(case)
            with open(os.path.join(case, "assertions.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "case": None,
                    "project": {
                        "runtime_only": True,
                        "netlist": None,
                        "export_dir": None,
                        "pcb": None,
                        "sch_dir": None,
                    },
                    "assertions": [{"id": "A", "kind": "component_count"}],
                }, f)
            meta, _assertions, ctx = build_context(case)
            self.assertIsNone(meta.get("case"))
            self.assertEqual(ctx.netlist_path, "")
            self.assertEqual(ctx.export_dir, "")
            self.assertEqual(ctx.pcb_path, "")
            self.assertEqual(ctx.sch_dir, "")
            report = run_case(case)
            self.assertEqual(report.case, "case-dir")

            from assertboard.engine import render_markdown
            from unittest import mock
            with self.assertRaises(ValueError):
                build_context(123)
            big_meta = {
                "case": 10**5000,
                "project": {
                    "runtime_only": True,
                    "netlist": 10**5000,
                    "production_detail_prefixes": [10**5000, "A"],
                },
                "assertions": [{"id": "A", "kind": "manual_confirm", "params": {"threshold": 10**5000}}],
            }
            with mock.patch("json.load", return_value=big_meta):
                _meta_b, _assertions_b, ctx_big = build_context(case)
                self.assertEqual(ctx_big.netlist_path, "")
                self.assertEqual(ctx_big.runtime_detail_prefixes, ["A"])
                rep_big = run_case(case)
            self.assertIsInstance(rep_big.case, str)
            self.assertEqual(len(rep_big.results), 1)
            self.assertEqual(rep_big.results[0].verdict, Verdict.ERROR)
            render_markdown(rep_big).encode("utf-8")

        # 批次 BD：runtime_only / external_project 仅布尔 True 生效，字符串 "false"/"true" 不被 bool() 误判
        with tempfile.TemporaryDirectory() as td_flag:
            case_f = os.path.join(td_flag, "case-flag")
            os.makedirs(case_f)
            a_file = os.path.join(case_f, "assertions.json")
            doc_flag = {
                "project": {
                    "runtime_only": "false",
                    "external_project": "false",
                    "netlist": "missing.net",
                    "export_dir": "missing_export",
                },
                "assertions": [{"id": "A", "kind": "component_count", "params": {"count": 1}}],
            }
            with open(a_file, "w", encoding="utf-8") as fh:
                json.dump(doc_flag, fh)
            with self.assertRaises(FileNotFoundError):
                build_context(case_f)

            # external_project 为字符串 "true" 不得误标外部工程；布尔 True 正常生效
            doc_flag["project"] = {"runtime_only": True, "external_project": "false"}
            with open(a_file, "w", encoding="utf-8") as fh:
                json.dump(doc_flag, fh)
            _m1, _a1, ctx_f1 = build_context(case_f)
            self.assertIs(ctx_f1.runtime_external, False)
            doc_flag["project"]["external_project"] = "true"
            with open(a_file, "w", encoding="utf-8") as fh:
                json.dump(doc_flag, fh)
            _m2, _a2, ctx_f2 = build_context(case_f)
            self.assertIs(ctx_f2.runtime_external, False)
            doc_flag["project"]["external_project"] = True
            with open(a_file, "w", encoding="utf-8") as fh:
                json.dump(doc_flag, fh)
            _m3, _a3, ctx_f3 = build_context(case_f)
            self.assertIs(ctx_f3.runtime_external, True)

            # 路径首尾空白自动剥离
            os.makedirs(os.path.join(case_f, "export"))
            with open(os.path.join(case_f, "net.net"), "w", encoding="utf-8") as fh:
                fh.write("dummy")
            doc_flag["project"] = {
                "netlist": " net.net ",
                "export_dir": " export/ ",
            }
            with open(a_file, "w", encoding="utf-8") as fh:
                json.dump(doc_flag, fh)
            _m4, _a4, ctx_f4 = build_context(case_f)
            self.assertTrue(ctx_f4.netlist_path.endswith("net.net"))
            self.assertEqual(os.path.basename(os.path.normpath(ctx_f4.export_dir)), "export")

    def test_assertion_file_rejects_empty_duplicate_and_bad_shapes(self):
        bad_cases = [
            ([], "顶层必须是 JSON 对象"),
            ({"case": "x", "project": {}}, "缺少 assertions 列表"),
            ({"case": "x", "assertions": []}, "断言集为空"),
            ({"case": "x", "assertions": ["not-a-dict"]}, "必须是对象"),
            ({"case": "x", "assertions": [{"id": 123, "kind": "k"}]}, "id 必须是字符串"),
            ({"case": "x", "assertions": [{"id": "A", "kind": "k", "params": []}]}, "params 必须是对象"),
            ({"case": "x", "project": "bad", "assertions": [{"id": "A", "kind": "k"}]}, "project 必须是 JSON 对象"),
            ({"case": "x", "assertions": [{"id": "  ", "kind": "k"}]}, "id 不能为空"),
            ({"case": "x", "assertions": [{"id": "A", "kind": "k"}, {"id": "A", "kind": "k"}]}, "重复断言 ID"),
        ]
        with tempfile.TemporaryDirectory() as td:
            for idx, (payload, expected) in enumerate(bad_cases):
                path = os.path.join(td, f"bad{idx}.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False)
                with self.assertRaises(ValueError) as cm:
                    load_assertions(path)
                self.assertIn(expected, str(cm.exception))

    def test_cli_gate_and_diff_write_failure_returns_2_without_traceback(self):
        from unittest import mock

        report = {"case": "x", "generated_at": "t", "results": [_report_result("A", "PASS")]}
        baseline = {"case": "x", "generated_at": "t0", "results": [_report_result("A", "PASS")]}
        with tempfile.TemporaryDirectory() as td:
            new_path = os.path.join(td, "new.json")
            old_path = os.path.join(td, "old.json")
            out_path = os.path.join(td, "out.json")
            with open(new_path, "w", encoding="utf-8") as f:
                json.dump(report, f)
            with open(old_path, "w", encoding="utf-8") as f:
                json.dump(baseline, f)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write("old-output\n")
            with mock.patch("assertboard.diff.os.replace", side_effect=OSError("disk full")):
                for argv in (["gate", new_path, "--json", out_path], ["diff", old_path, new_path, "--json", out_path]):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        code = main(argv)
                    self.assertEqual(code, 2)
                    self.assertIn("无法写入输出文件", err.getvalue())
            with open(out_path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "old-output\n")

    def test_cli_run_empty_assertion_file_exits_2(self):
        case = _case("crystal-guard-min")
        with open(os.path.join(case, "assertions.json"), encoding="utf-8") as f:
            data = json.load(f)
        data["assertions"] = []
        with tempfile.TemporaryDirectory() as td:
            empty = os.path.join(td, "empty.json")
            with open(empty, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["run", case, "--assertions", empty, "--quiet"])
        self.assertEqual(code, 2)
        self.assertIn("断言集为空", err.getvalue())

        # 批次 AG：run 输出不得覆盖输入断言集，也不得多个输出参数指向同一文件
        with tempfile.TemporaryDirectory() as td:
            rcase = os.path.join(td, "rcase")
            os.makedirs(rcase)
            a_path = os.path.join(rcase, "assertions.json")
            original_payload = {
                "case": "x",
                "project": {"runtime_only": True},
                "assertions": [{"id": "A", "kind": "manual_confirm", "params": {}}],
            }
            with open(a_path, "w", encoding="utf-8") as f:
                json.dump(original_payload, f)
            for extra in (["--json", a_path], ["--md", a_path], ["--html", a_path]):
                err_o = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_o):
                    rc_o = main(["run", rcase, *extra])
                self.assertEqual(rc_o, 2, extra)
                self.assertIn("不得覆盖输入断言集", err_o.getvalue())
                with open(a_path, encoding="utf-8") as f:
                    self.assertEqual(json.load(f), original_payload)
            shared = os.path.join(td, "both.out")
            err_s = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_s):
                rc_s = main(["run", rcase, "--json", shared, "--md", shared])
            self.assertEqual(rc_s, 2)
            self.assertIn("会互相覆盖", err_s.getvalue())
            self.assertFalse(os.path.exists(shared))
            j_out = os.path.join(td, "ok.json")
            m_out = os.path.join(td, "ok.md")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc_ok = main(["run", rcase, "--json", j_out, "--md", m_out, "--quiet"])
            self.assertIn(rc_ok, (0, 1))
            with open(j_out, encoding="utf-8") as f:
                self.assertIn("results", json.load(f))
            self.assertTrue(os.path.getsize(m_out) > 0)

    def test_cli_gate_reports_malformed_baseline_without_traceback(self):
        with tempfile.TemporaryDirectory() as td:
            bad = os.path.join(td, "bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                json.dump({"case": "x", "results": ["not-a-dict"]}, f)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = main(["gate", bad])
            self.assertEqual(code, 2)
            self.assertIn("results[0] 必须是对象", err.getvalue())

        # 批次 AG：磁盘合法 JSON 内的 \ud800 与含 NUL 的输出路径不得让 CLI 泄裸异常
        with tempfile.TemporaryDirectory() as td2:
            old_p = os.path.join(td2, "old-surrogate.json")
            new_p = os.path.join(td2, "new-surrogate.json")
            with open(old_p, "w", encoding="utf-8") as f:
                json.dump({"case": "c", "results": [{"id": "A", "kind": "k", "verdict": "PASS", "description": "d\ud800"}]}, f)
            with open(new_p, "w", encoding="utf-8") as f:
                json.dump({"case": "c", "results": [{"id": "A", "kind": "k", "verdict": "FAIL", "description": "d\ud800"}]}, f)
            out_paths = [
                os.path.join(td2, "d.json"),
                os.path.join(td2, "d.md"),
                os.path.join(td2, "d.sarif"),
                os.path.join(td2, "d.xml"),
            ]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc_diff = main([
                    "diff", old_p, new_p,
                    "--json", out_paths[0], "--md", out_paths[1],
                    "--sarif", out_paths[2], "--junit", out_paths[3],
                ])
            self.assertEqual(rc_diff, 1)
            with open(out_paths[0], encoding="utf-8") as f:
                self.assertEqual(json.load(f)["summary"]["new_fail"], 1)
            for p in out_paths[1:]:
                with open(p, encoding="utf-8") as f:
                    f.read().encode("utf-8")
            ET.parse(out_paths[3])
            err_g = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_g):
                rc_gate = main([
                    "gate", new_p, "--since", old_p,
                    "--json", os.path.join(td2, "g.json"),
                    "--sarif", os.path.join(td2, "g.sarif"),
                    "--junit", os.path.join(td2, "g.xml"),
                ])
            self.assertEqual(rc_gate, 1, err_g.getvalue())
            err_n = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_n):
                rc_null = main(["diff", old_p, new_p, "--md", "bad\x00path.md"])
            self.assertEqual(rc_null, 2)
            self.assertNotIn("Traceback", err_n.getvalue())

    def test_gate_report(self):
        r = {"case": "x", "results": [_report_result("A", "PASS"), _report_result("B", "UNVERIFIABLE")]}
        g = gate_report(r, fail_on="any-fail")
        self.assertTrue(g["gate"]["passed"])
        self.assertEqual(g["gate"]["policy"], "any-fail")
        self.assertEqual(g["unverifiable_ids"], ["B"])
        r2 = {"case": "x", "results": [_report_result("A", "FAIL")]}
        g2 = gate_report(r2, fail_on="any-fail")
        self.assertFalse(g2["gate"]["passed"])
        self.assertEqual(g2["fail_ids"], ["A"])
        with self.assertRaises(ValueError):
            gate_report(r, fail_on="bogus")

    def test_cli_diff_and_gate_exit_codes(self):
        tmp = tempfile.mkdtemp(prefix="assertboard-test-diff-")
        self.addCleanup(shutil.rmtree, tmp, True)
        old = {"case": "a", "generated_at": "t1", "results": [_report_result("A", "PASS")]}
        new_pass = {"case": "a", "generated_at": "t2", "results": [_report_result("A", "PASS")]}
        new_fail = {"case": "a", "generated_at": "t3", "results": [_report_result("A", "FAIL")]}
        p_old = os.path.join(tmp, "old.json")
        p_pass = os.path.join(tmp, "pass.json")
        p_fail = os.path.join(tmp, "fail.json")
        for p, d in ((p_old, old), (p_pass, new_pass), (p_fail, new_fail)):
            with open(p, "w", encoding="utf-8") as f:
                json.dump(d, f)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(main(["diff", p_old, p_pass]), 0)
            self.assertEqual(main(["diff", p_old, p_fail]), 1)
            self.assertEqual(main(["gate", p_pass]), 0)
            self.assertEqual(main(["gate", p_fail]), 1)
            self.assertEqual(main(["gate", p_fail, "--since", p_old]), 1)
            self.assertEqual(main(["gate", p_fail, "--since", p_fail]), 0)

        # 输出文件落盘与格式
        out = os.path.join(tmp, "out")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main([
                "diff", p_old, p_fail,
                "--json", os.path.join(out, "d.json"),
                "--md", os.path.join(out, "d.md"),
                "--sarif", os.path.join(out, "d.sarif"),
                "--junit", os.path.join(out, "d.xml"),
            ])
            rc_gate = main([
                "gate", p_fail, "--since", p_old,
                "--json", os.path.join(out, "g.json"),
                "--sarif", os.path.join(out, "g.sarif"),
                "--junit", os.path.join(out, "g.xml"),
                "--quiet",
            ])
        self.assertEqual(rc, 1)
        self.assertEqual(rc_gate, 1)
        for fn in ("d.json", "d.md", "d.sarif", "d.xml", "g.json", "g.sarif", "g.xml"):
            self.assertTrue(os.path.isfile(os.path.join(out, fn)), fn)
        with open(os.path.join(out, "d.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["summary"]["new_fail"], 1)
        with open(os.path.join(out, "g.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["gate"]["policy"], "new-fail")
        with open(os.path.join(out, "d.xml"), encoding="utf-8") as f:
            ET.fromstring(f.read())
        with open(os.path.join(out, "g.xml"), encoding="utf-8") as f:
            ET.fromstring(f.read())

        # 读不到报告 → 退出码 2
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["gate", os.path.join(tmp, "missing.json")]), 2)
            self.assertEqual(main(["diff", os.path.join(tmp, "missing.json"), p_pass]), 2)

        p_unv = os.path.join(tmp, "unv.json")
        with open(p_unv, "w", encoding="utf-8") as f:
            json.dump({"case": "a", "results": [_report_result("A", "UNVERIFIABLE")]}, f)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["gate", p_unv, "--fail-on", "new-fail-or-unverifiable", "--junit", os.path.join(out, "u1.xml"), "--quiet"]), 1)
            self.assertEqual(main(["gate", p_unv, "--junit", os.path.join(out, "u2.xml"), "--quiet"]), 0)
            self.assertEqual(main(["gate", p_unv, "--since", p_pass, "--fail-on", "new-fail-or-unverifiable", "--junit", os.path.join(out, "u3.xml"), "--quiet"]), 1)
            self.assertEqual(main(["gate", p_fail, "--since", p_fail, "--fail-on", "any-fail", "--junit", os.path.join(out, "u4.xml"), "--quiet"]), 1)
        for name, expect_fail in (("u1.xml", True), ("u2.xml", False), ("u3.xml", True), ("u4.xml", True)):
            with open(os.path.join(out, name), encoding="utf-8") as f:
                sx = ET.fromstring(f.read()).find("testsuite")
            nf = int(sx.get("failures")) + int(sx.get("errors"))
            self.assertEqual(nf > 0, expect_fail, name)

        with open(p_old, encoding="utf-8") as f:
            old_before = f.read()
        with open(p_pass, encoding="utf-8") as f:
            pass_before = f.read()
        with open(p_fail, encoding="utf-8") as f:
            fail_before = f.read()
        same_out = os.path.join(tmp, "clash.out")
        for argv in (
            ["diff", p_old, p_pass, "--json", p_pass],
            ["diff", p_old, p_pass, "--md", p_old],
            ["diff", p_old, p_pass, "--json", same_out, "--sarif", same_out],
            ["gate", p_fail, "--json", p_fail],
            ["gate", p_fail, "--since", p_old, "--json", p_old],
            ["gate", p_fail, "--json", same_out, "--junit", same_out],
        ):
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc_bad = main(argv)
            self.assertEqual(rc_bad, 2, argv)
            self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse(os.path.exists(same_out))
        with open(p_old, encoding="utf-8") as f:
            self.assertEqual(f.read(), old_before)
        with open(p_pass, encoding="utf-8") as f:
            self.assertEqual(f.read(), pass_before)
        with open(p_fail, encoding="utf-8") as f:
            self.assertEqual(f.read(), fail_before)


class TestTemplatesAndSuggest(unittest.TestCase):
    CASES = ["i2c-pullup-min", "ldo-3v3-min", "breath-led"]

    def test_detect_modules(self):
        _, _, ctx = build_context(_case("i2c-pullup-min"))
        self.assertIn("i2c", detect_modules(ctx))
        _, _, ctx2 = build_context(_case("ldo-3v3-min"))
        self.assertIn("power", detect_modules(ctx2))
        _, _, ctx3 = build_context(_case("breath-led"))
        self.assertIn("usb_c", detect_modules(ctx3))
        self.assertIn("charger", detect_modules(ctx3))

    def test_all_candidates_params_valid(self):
        from assertboard.templates import TEMPLATE_KINDS
        declared = {k for kinds in TEMPLATE_KINDS.values() for k in kinds}
        for name in self.CASES:
            _, _, ctx = build_context(_case(name))
            res = suggest_for_context(ctx, all_packs=True)
            self.assertEqual(res["selected_modules"], list(MODULE_ORDER))
            self.assertTrue(res["candidates"])
            got = {c["kind"] for c in res["candidates"]}
            self.assertEqual(declared - got, set(), f"{name} 全模板包缺少声明的 kind")
            from assertboard.templates import _all_nets
            net_set = set(_all_nets(ctx))
            for c in res["candidates"]:
                if not c["inferred"]:
                    continue
                for key, val in c["params"].items():
                    if key.endswith("_net") and isinstance(val, str) and val:
                        self.assertIn(val, net_set, f"{name} {c['id']} 已推断但 {key}={val} 不在网表")
            for c in res["candidates"]:
                self.assertFalse(check_param_types(c["kind"], c["params"]), f"{name} {c['id']} 参数不合法")
                self.assertTrue(c["source"].startswith("<待补"))
                self.assertTrue(c["requires_intent"])
                self.assertFalse(res["auto_write"])
                self.assertEqual(c["note"], "候选建议，不自动写入断言集；确认意图依据后再合并")

    def test_auto_selection_and_explicit_unknown(self):
        _, _, ctx = build_context(_case("i2c-pullup-min"))
        res = suggest_for_context(ctx)
        self.assertEqual(res["selected_modules"], ["i2c"])
        self.assertEqual(len(res["candidates"]), 3)
        kinds = [c["kind"] for c in res["candidates"]]
        self.assertEqual(kinds, ["i2c_pullup_bus_integrity", "pull_resistor_present", "i2c_address_unique"])
        explicit = suggest_for_context(ctx, modules=["can_rs485"])
        self.assertEqual(explicit["selected_modules"], ["can_rs485"])
        self.assertEqual(explicit["candidates"][0]["kind"], "can_rs485_termination_present")
        with self.assertRaises(ValueError):
            suggest_for_context(ctx, modules=["bogus"])
        with self.assertRaisesRegex(ValueError, "模块名列表"):
            suggest_for_context(ctx, modules="i2c")
        with self.assertRaisesRegex(ValueError, "字符串模块名"):
            suggest_for_context(ctx, modules=["i2c", 123])
        # 显式空列表表示「不选任何模块」，不得退化成自动检测
        empty = suggest_for_context(ctx, modules=[])
        self.assertEqual(empty["selected_modules"], [])
        self.assertEqual(empty["candidates"], [])
        # 未指定的显式单包不应自动带入其他模块
        _, _, ctx_power = build_context(_case("ldo-3v3-min"))
        p = suggest_for_context(ctx_power, modules=["power"])
        self.assertEqual(len(p["candidates"]), 1)
        self.assertEqual(p["candidates"][0]["kind"], "ldo_buck_in_out_caps")
        self.assertTrue(p["candidates"][0]["inferred"])

    def test_usb_diff_pair_detection_keeps_d_plus_minus_without_false_matches(self):
        from types import SimpleNamespace

        nets = ["D+", "D-", "GND", "VDD", "SDA", "USB_DP", "USB_DM", "CANH"]
        self.assertEqual(_usb_diff_nets(nets), ["D+", "D-", "USB_DP", "USB_DM"])

        class _Netlist:
            components = {}

            def all_pins(self):
                return [(None, SimpleNamespace(net=n)) for n in ("D+", "D-", "GND", "VDD")]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["usb_c"])
        esd = [c for c in res["candidates"] if c["kind"] == "esd_tvs_protection_present"][0]
        self.assertEqual(esd["params"]["nets"], ["D+", "D-"])
        self.assertTrue(esd["inferred"])

    def test_usb_diff_pair_detection_supports_d_p_d_n_and_hyphen_aliases(self):
        nets = [
            "USB_D_P", "USB_D_N", "D_POS", "D_NEG", "USB-D+", "USB-D-",
            "GND", "VDD", "SDA", "SCL", "USB_D_PORT", "D_PWR", "DP83848_INT",
        ]
        self.assertEqual(
            _usb_diff_nets(nets),
            ["USB_D_P", "USB_D_N", "D_POS", "D_NEG", "USB-D+", "USB-D-"],
        )

    def test_i2c_net_matching_prefers_exact_and_ignores_sclk_prefix(self):
        from types import SimpleNamespace

        class _Netlist:
            def __init__(self, nets):
                self._nets = nets

            components = {}

            def all_pins(self):
                return [(None, SimpleNamespace(net=n)) for n in self._nets]

        ctx = SimpleNamespace(
            netlist=_Netlist(["SDA_ADC", "I2C_SDA", "SCLK", "GND"]),
            case_name="fake", case_dir="",
        )
        res = suggest_for_context(ctx, modules=["i2c"])
        cand = res["candidates"][0]
        # 精确的 I2C_SDA 必须优先于 SDA_ADC；SCLK 不能被当作 I2C 的 SCL。
        self.assertEqual(cand["params"]["sda_net"], "I2C_SDA")
        self.assertEqual(cand["params"]["scl_net"], "SCL")
        self.assertFalse(cand["inferred"])

        ctx2 = SimpleNamespace(
            netlist=_Netlist(["SDA1", "SCL1", "3V3", "GND"]),
            case_name="fake", case_dir="",
        )
        cand2 = suggest_for_context(ctx2, modules=["i2c"])["candidates"][0]
        self.assertEqual(cand2["params"]["sda_net"], "SDA1")
        self.assertEqual(cand2["params"]["scl_net"], "SCL1")
        self.assertTrue(cand2["inferred"])

    def test_detect_modules_uses_token_aware_i2c_and_cc_pair_matching(self):
        from types import SimpleNamespace

        class _Netlist:
            def __init__(self, nets):
                self._nets = nets

            components = {}

            def all_pins(self):
                return [(None, SimpleNamespace(net=n)) for n in self._nets]

        def ctx(nets):
            return SimpleNamespace(netlist=_Netlist(nets), case_name="fake", case_dir="")

        self.assertIn("i2c", detect_modules(ctx(["SDA1", "SCL1", "GND"])))
        self.assertNotIn("i2c", detect_modules(ctx(["SCLK", "MOSI", "GND"])))
        self.assertIn("usb_c", detect_modules(ctx(["USB_CC1", "USB_CC2", "GND"])))

    def test_detect_modules_uses_token_aware_can_and_charger_matching(self):
        from types import SimpleNamespace

        class _Netlist:
            def __init__(self, nets):
                self._nets = nets

            components = {}

            def all_pins(self):
                return [(None, SimpleNamespace(net=n)) for n in self._nets]

        def ctx(nets):
            return SimpleNamespace(netlist=_Netlist(nets), case_name="fake", case_dir="")

        self.assertNotIn("can_rs485", detect_modules(ctx(["SCAN_EN", "GND"])))
        self.assertNotIn("charger", detect_modules(ctx(["COMBAT_STAT", "GND"])))
        self.assertIn("can_rs485", detect_modules(ctx(["CAN_H", "CAN_L"])))
        self.assertIn("can_rs485", detect_modules(ctx(["CAN1_TX", "CAN1_RX"])))
        self.assertIn("can_rs485", detect_modules(ctx(["RS485_A", "RS485_B"])))
        self.assertIn("charger", detect_modules(ctx(["VBAT", "GND"])))
        self.assertIn("charger", detect_modules(ctx(["BATTERY", "GND"])))

    def test_detect_modules_matches_atmega_case_insensitively(self):
        from types import SimpleNamespace

        mcu = SimpleNamespace(
            designator="U1",
            value="ATmega328P",
            device_name="ATmega328P-AU",
            supplier_part="",
            supplier_footprint="TQFP-32",
            pins={},
        )
        nl = SimpleNamespace(components={"g1": mcu}, all_pins=lambda: [])
        ctx = SimpleNamespace(netlist=nl, case_name="avr", case_dir="")
        self.assertIn("mcu_min", detect_modules(ctx))
        res = suggest_for_context(ctx, modules=["mcu_min"])
        reset_cand = next(c for c in res["candidates"] if c["kind"] == "reset_rc_and_boot_strap")
        self.assertEqual(reset_cand["params"]["mcu"], "U1")

    def test_can_rs485_candidates_infer_numbered_bus_pairs(self):
        from types import SimpleNamespace

        for pair in (("CAN1_H", "CAN1_L"), ("RS485_1_A", "RS485_1_B")):
            with self.subTest(pair=pair):
                nl = SimpleNamespace(
                    components={},
                    all_pins=lambda p=pair: [(None, SimpleNamespace(net=n)) for n in p],
                )
                ctx = SimpleNamespace(netlist=nl, case_name="bus", case_dir="")
                res = suggest_for_context(ctx)
                cand = next(c for c in res["candidates"] if c["kind"] == "can_rs485_termination_present")
                self.assertTrue(cand["inferred"])
                self.assertEqual(cand["params"]["net_p"], pair[0])
                self.assertEqual(cand["params"]["net_n"], pair[1])

    def test_cli_suggest_rejects_blank_module_list(self):
        import contextlib
        import io
        from assertboard import cli

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(["suggest", str(_case("breath-led")), "--modules", ",", "--quiet"])
        self.assertEqual(rc, 2)
        self.assertIn("--modules 不能为空", err.getvalue())

    def test_usb_c_partial_netlist_is_not_marked_inferred(self):
        from types import SimpleNamespace

        class _Pin:
            def __init__(self, number, net):
                self.number = number
                self.net = net

        class _Conn:
            designator = "J1"
            value = "TYPE-C-16P"
            device_name = ""
            supplier_part = ""
            supplier_footprint = ""
            pins = {"A5": _Pin("A5", "CC1"), "B5": _Pin("B5", "CC2_UNCONNECTED")}

        class _Netlist:
            components = {"J1": _Conn()}

            def all_pins(self):
                return [(self.components["J1"], p) for p in self.components["J1"].pins.values()]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["usb_c"])
        cand = [c for c in res["candidates"] if c["kind"] == "usb_cc_and_vbus_protection"][0]
        # CC1 可推断到 A5；B5 接的是非 CC2 网络，cc2_pin 不能算已推断，必须保留待人工确认。
        self.assertEqual(cand["params"]["cc1_pin"], "A5")
        self.assertFalse(cand["inferred"])
        self.assertTrue(any("cc2_pin" in x for x in cand["needs_input"]))

    def test_power_template_placeholder_rails_are_not_marked_inferred(self):
        from types import SimpleNamespace

        class _Comp:
            designator = "U1"
            value = "AMS1117-3.3"
            device_name = ""
            supplier_part = ""
            supplier_footprint = "SOT-223"
            pins = {}

        class _Netlist:
            components = {"U1": _Comp()}

            def all_pins(self):
                return []

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["power"])
        cand = res["candidates"][0]
        # 网表没有任何 VIN/VOUT/GND 网络，不能因为识别到稳压器就当作已推断。
        self.assertFalse(cand["inferred"])
        joined = " ".join(cand["needs_input"])
        for key in ("vin_net", "vout_net", "gnd_net"):
            self.assertIn(key, joined)
        # 真实案例 ldo-3v3-min 的 VIN/3V3/GND 都能命中，仍应判为已推断。
        _, _, real_ctx = build_context(_case("ldo-3v3-min"))
        real = suggest_for_context(real_ctx, modules=["power"])["candidates"][0]
        self.assertTrue(real["inferred"])

    def test_power_template_uses_ground_family_and_vout_alias(self):
        from types import SimpleNamespace

        class _Comp:
            designator = "U1"
            value = "AMS1117-3.3"
            device_name = ""
            supplier_part = ""
            supplier_footprint = "SOT-223"
            pins = {}

        class _Netlist:
            components = {"U1": _Comp()}

            def all_pins(self):
                return [(None, SimpleNamespace(net=n)) for n in ("VIN", "VCC_3V3", "GNDA")]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        cand = suggest_for_context(ctx, modules=["power"])["candidates"][0]
        # GNDA 属于地网络家族，VCC_3V3 是 3V3 的紧凑命名，均应视为已推断。
        self.assertTrue(cand["inferred"])
        self.assertEqual(cand["params"]["gnd_net"], "GNDA")
        self.assertEqual(cand["params"]["vout_net"], "VCC_3V3")
        self.assertFalse(any(x.startswith(("vin_net", "vout_net", "gnd_net")) for x in cand["needs_input"]))

    def test_charger_template_uses_pin_names_when_nets_are_generic(self):
        from types import SimpleNamespace

        class _Pin:
            def __init__(self, number, name, net):
                self.number = number
                self.name = name
                self.net = net

        class _Charger:
            designator = "U2"
            value = "TP4056"
            device_name = ""
            supplier_part = ""
            supplier_footprint = "SOP-8"
            pins = {
                "1": _Pin("1", "TEMP", "THERM"),
                "2": _Pin("2", "PROG", "ISET"),
                "3": _Pin("3", "GND", "GND"),
                "4": _Pin("4", "VCC", "VBUS"),
                "5": _Pin("5", "BAT", "VBAT"),
            }

        class _Netlist:
            components = {"U2": _Charger()}

            def all_pins(self):
                return [(self.components["U2"], p) for p in self.components["U2"].pins.values()]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        cand = [c for c in suggest_for_context(ctx, modules=["charger"])["candidates"]
                if c["kind"] == "battery_charger_safety_network"][0]
        # 网络名为 ISET/THERM 时不能靠网络名识别，需回退到引脚名 PROG/TEMP。
        self.assertEqual(cand["params"]["prog_pin"], "2")
        self.assertEqual(cand["params"]["temp_pin"], "1")
        self.assertEqual(cand["params"]["gnd_net"], "GND")
        self.assertTrue(cand["inferred"])

    def test_inferred_candidate_with_missing_net_is_downgraded(self):
        from types import SimpleNamespace

        class _Pin:
            def __init__(self, number, name, net):
                self.number = number
                self.name = name
                self.net = net

        class _Mcu:
            designator = "U1"
            value = "STM32F103C8T6"
            device_name = ""
            supplier_part = ""
            supplier_footprint = "LQFP-48"
            pins = {
                "7": _Pin("7", "NRST", "RESET"),
                "8": _Pin("8", "VDD", "MCU_VDD"),
            }

        class _Netlist:
            components = {"U1": _Mcu()}

            def all_pins(self):
                return [(self.components["U1"], p) for p in self.components["U1"].pins.values()]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["mcu_min"])
        reset = [c for c in res["candidates"] if c["kind"] == "reset_rc_and_boot_strap"][0]
        # 复位脚已识别，但 VCC/GND 占位网络不在网表中，不能标为已推断。
        self.assertFalse(reset["inferred"])
        joined = " ".join(reset["needs_input"])
        self.assertIn("vcc_net", joined)
        self.assertIn("gnd_net", joined)

    def test_debug_template_requires_complete_signal_pair_for_inference(self):
        from types import SimpleNamespace

        class _Netlist:
            components = {}

            def all_pins(self):
                return [
                    (None, SimpleNamespace(net="SWDIO")),
                    (None, SimpleNamespace(net="GND")),
                    (None, SimpleNamespace(net="3V3")),
                ]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["mcu_min"])
        dbg = [c for c in res["candidates"] if c["kind"] == "debug_swd_jtag_header_present"][0]
        # 只有 SWDIO 没有 SWCLK，不能因为找到了一个调试网络就当作已推断。
        self.assertFalse(dbg["inferred"])
        self.assertTrue(any("SWCLK" in x for x in dbg["needs_input"]))

        class _NetlistBoth(_Netlist):
            def all_pins(self):
                return [
                    (None, SimpleNamespace(net="SWDIO")),
                    (None, SimpleNamespace(net="SWCLK")),
                    (None, SimpleNamespace(net="GND")),
                ]

        ctx2 = SimpleNamespace(netlist=_NetlistBoth(), case_name="fake", case_dir="")
        dbg2 = [
            c for c in suggest_for_context(ctx2, modules=["mcu_min"])["candidates"]
            if c["kind"] == "debug_swd_jtag_header_present"
        ][0]
        self.assertTrue(dbg2["inferred"])
        self.assertEqual(dbg2["needs_input"], [])

    def test_netlist_grounding_checks_list_params_too(self):
        from assertboard.templates import _enforce_netlist_grounding

        cand = {
            "inferred": True,
            "params": {"nets": ["SWDIO", "SWCLK"], "required_nets": ["TCK", "TMS"], "vcc_net": "3V3"},
            "needs_input": [],
        }
        out = _enforce_netlist_grounding(cand, {"SWDIO", "3V3"})
        self.assertFalse(out["inferred"])
        joined = " ".join(out["needs_input"])
        self.assertIn("nets", joined)
        self.assertIn("required_nets", joined)
        self.assertNotIn("vcc_net", joined)

        ok = {"inferred": True, "params": {"nets": ["SWDIO"], "required_nets": ["SWDIO"]}, "needs_input": []}
        self.assertTrue(_enforce_netlist_grounding(ok, {"SWDIO"})["inferred"])

    def test_netlist_grounding_checks_nested_net_params(self):
        from assertboard.templates import _enforce_netlist_grounding

        cand = {
            "inferred": True,
            "params": {
                "boot_pins": [{"pin": "1", "target_net": "GND"}],
                "net_pairs": [["A", "B"]],
                "data_nets": ["D0"],
            },
            "needs_input": [],
        }
        out = _enforce_netlist_grounding(cand, {"GND", "A", "D0"})
        self.assertFalse(out["inferred"])
        joined = " ".join(out["needs_input"])
        self.assertIn("net_pairs[0][1]", joined)
        self.assertIn("当前占位 B", joined)
        self.assertNotIn("boot_pins", joined)
        self.assertNotIn("data_nets", joined)

    def test_gnd_and_rail_family_nets_are_recognized(self):
        from types import SimpleNamespace

        class _Pin:
            def __init__(self, number, name, net):
                self.number = number
                self.name = name
                self.net = net

        class _Mcu:
            designator = "U1"
            value = "STM32F103C8T6"
            device_name = ""
            supplier_part = ""
            supplier_footprint = "LQFP-48"
            pins = {
                "7": _Pin("7", "NRST", "RESET"),
                "8": _Pin("8", "VDD", "VCC_3V3"),
                "9": _Pin("9", "VSS", "GND1"),
            }

        class _Netlist:
            components = {"U1": _Mcu()}

            def all_pins(self):
                return [(self.components["U1"], p) for p in self.components["U1"].pins.values()]

        ctx = SimpleNamespace(netlist=_Netlist(), case_name="fake", case_dir="")
        res = suggest_for_context(ctx, modules=["mcu_min"])
        reset = [c for c in res["candidates"] if c["kind"] == "reset_rc_and_boot_strap"][0]
        self.assertTrue(reset["inferred"])
        self.assertEqual(reset["params"]["vcc_net"], "VCC_3V3")
        self.assertEqual(reset["params"]["gnd_net"], "GND1")
        self.assertEqual(reset["needs_input"], [])

        class _NetlistSignalOnly(_Netlist):
            def all_pins(self):
                return [
                    (None, SimpleNamespace(net="GND_SENSE")),
                    (None, SimpleNamespace(net="VDD_EN")),
                    (None, SimpleNamespace(net="NRST")),
                ]

        ctx2 = SimpleNamespace(netlist=_NetlistSignalOnly(), case_name="fake", case_dir="")
        reset2 = [
            c for c in suggest_for_context(ctx2, modules=["mcu_min"])["candidates"]
            if c["kind"] == "reset_rc_and_boot_strap"
        ][0]
        # GND_SENSE / VDD_EN 属于信号网络，不能被当成电源地或供电轨。
        self.assertFalse(reset2["inferred"])
        self.assertEqual(reset2["params"]["gnd_net"], "GND")
        self.assertEqual(reset2["params"]["vcc_net"], "3V3")

    def test_render_suggest_markdown_escapes_table_cells(self):
        from assertboard.templates import render_suggest_markdown

        md = render_suggest_markdown({
            "case": "case|demo",
            "detected_modules": ["i2c"],
            "selected_modules": ["i2c"],
            "candidates": [{
                "id": "SUG-I2C-01",
                "module": "i2c",
                "kind": "i2c_pullup_bus_integrity",
                "params": {"sda_net": "A|B"},
                "source": "<待补>",
                "description": "第一行\n第二行",
                "inferred": False,
                "needs_input": ["sda_net|scl_net\n需确认"],
            }],
        })
        self.assertIn("case\\|demo", md)
        self.assertIn("A\\|B", md)
        self.assertIn("sda_net\\|scl_net 需确认", md)
        self.assertIn("第一行 第二行", md)
        from types import SimpleNamespace as _SN_aw

        from assertboard.templates import (
            render_suggest_markdown as _render_aw,
            suggest_for_context as _sg_aw,
        )
        for bad_res in (None, [1, 2], "text"):
            with self.assertRaises(ValueError):
                _render_aw(bad_res)
        # 字符串类型的模块列表不得逐字拆成 "i, 2, c"；非字典候选与非 list 参数不得抛异常
        md_odd = _render_aw({
            "case": "c",
            "detected_modules": "i2c",
            "selected_modules": "i2c",
            "candidates": "bad",
        })
        self.assertNotIn("i, 2, c", md_odd)
        self.assertIn("未检测到匹配的领域模板", md_odd)
        md_mixed = _render_aw({
            "case": "c",
            "detected_modules": [],
            "selected_modules": ["i2c", 123],
            "candidates": [
                None,
                42,
                "str",
                {"module": "i2c"},
                {
                    "module": "i2c",
                    "id": "I|1\nX" + chr(0xD800),
                    "kind": "k",
                    "params": "not-dict",
                    "needs_input": "not-list",
                    "source": "s\n2",
                    "description": None,
                },
            ],
        })
        md_mixed.encode("utf-8")
        self.assertNotIn(chr(0xD800), md_mixed)
        self.assertIn("I\\|1 X?", md_mixed)
        # suggest_for_context 对缺失 netlist 的 ctx 明确拒绝，对含非字符串网络名/None 位号的网表稳健排序
        for bad_ctx in (None, object(), _SN_aw(netlist=None)):
            with self.assertRaises(ValueError):
                _sg_aw(bad_ctx)
        raw_ctx = _SN_aw(
            netlist=_SN_aw(
                all_pins=lambda: [
                    ("C1", _SN_aw(net="GND")),
                    ("C2", _SN_aw(net=123)),
                    ("C3", _SN_aw(net="3V3")),
                    ("C4", "not-a-pin"),
                ],
                components={
                    "C1": _SN_aw(
                        designator=None, value="1k", device_name="R",
                        supplier_part="C1", supplier_footprint="0603",
                    ),
                    "C2": _SN_aw(
                        designator="R1", value="1k", device_name="R",
                        supplier_part="C1", supplier_footprint="0603",
                    ),
                },
            ),
            case_name="syn" + chr(0xD800),
        )
        out_empty = _sg_aw(raw_ctx, modules=[])
        self.assertEqual(out_empty["selected_modules"], [])
        self.assertNotIn(chr(0xD800), out_empty["case"])
        out_auto = _sg_aw(raw_ctx)
        self.assertIsInstance(out_auto["candidates"], list)
        _render_aw(out_auto).encode("utf-8")
        # 正常上下文下渲染输出保持完整可读且可 UTF-8 编码
        _, _, good_ctx = build_context(_case("i2c-pullup-min"))
        _render_aw(_sg_aw(good_ctx, all_packs=True)).encode("utf-8")

    def test_cli_suggest_read_only(self):
        tmp = tempfile.mkdtemp(prefix="assertboard-test-suggest-")
        self.addCleanup(shutil.rmtree, tmp, True)
        case_dir = _case("i2c-pullup-min")
        apath = os.path.join(case_dir, "assertions.json")
        with open(apath, "rb") as f:
            before = hashlib.sha256(f.read()).hexdigest()
        out_json = os.path.join(tmp, "suggest.json")
        out_md = os.path.join(tmp, "suggest.md")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["suggest", case_dir, "--json", out_json, "--md", out_md, "--quiet"])
        self.assertEqual(rc, 0)
        with open(apath, "rb") as f:
            after = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(before, after, "suggest 不得写入案例目录")
        with open(out_json, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["detected_modules"], ["i2c"])
        self.assertEqual(data["selected_modules"], ["i2c"])
        self.assertFalse(data["auto_write"])
        self.assertEqual(len(data["candidates"]), 3)
        with open(out_md, encoding="utf-8") as f:
            md = f.read()
        self.assertIn("SUG-I2C-01", md)
        self.assertIn("不自动写入断言集", md)
        # 未知模块 → 退出码 2；不存在案例 → 退出码 2
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["suggest", case_dir, "--modules", "bogus"]), 2)
            self.assertEqual(main(["suggest", os.path.join(tmp, "nope")]), 2)


class TestPolygonPadExtent(unittest.TestCase):
    def test_polygon_extent(self):
        self.assertEqual(
            _polygon_pad_extent({"padType": "POLYGON", "path": [0, 0, "L", 10, 0, 10, 5, 0, 5, 0, 0]}),
            (10.0, 5.0),
        )
        self.assertEqual(_polygon_pad_extent({"path": [3, 4, "L", 9, 8]}), (6.0, 4.0))
        self.assertEqual(_polygon_pad_extent({"padType": "ELLIPSE", "width": 10, "height": 20}), (0.0, 0.0))
        self.assertEqual(_polygon_pad_extent({}), (0.0, 0.0))

    def test_breath_led_zero_size_pads_resolved(self):
        board = load_pcb(os.path.join(_case("breath-led"), "pcb", "PCB1.epcb2"))
        zero = [p for p in board.pads if p.width_mil <= 0 or p.height_mil <= 0]
        self.assertEqual(zero, [], "breath-led 所有焊盘宽高都应可解析（含 Type-C 异形焊盘）")


class TestDiffAndGateHtmlReports(unittest.TestCase):
    def test_cli_diff_and_gate_html_outputs_and_overlap_guard(self):
        with tempfile.TemporaryDirectory(prefix="ab-diff-html-") as tmp:
            old_p = os.path.join(tmp, "old.json")
            new_p = os.path.join(tmp, "new.json")
            old_doc = {
                "case": "demo-board",
                "generated_at": "2026-12-30T10:00:00+08:00",
                "results": [
                    _report_result("A-1", "FAIL", "net_connectivity"),
                    _report_result("A-2", "PASS", "component_value"),
                ],
            }
            new_doc = {
                "case": "demo-board",
                "generated_at": "2026-12-31T10:00:00+08:00",
                "results": [
                    _report_result("A-1", "PASS", "net_connectivity"),
                    {
                        "id": "A-2",
                        "kind": "component_value",
                        "description": "<script>alert(1)</script> R5=100Ω",
                        "verdict": "FAIL",
                    },
                    _report_result("A-3", "UNVERIFIABLE", "manual_confirm"),
                ],
            }
            with open(old_p, "w", encoding="utf-8") as f:
                json.dump(old_doc, f, ensure_ascii=False)
            with open(new_p, "w", encoding="utf-8") as f:
                json.dump(new_doc, f, ensure_ascii=False)

            diff_html = os.path.join(tmp, "diff.html")
            gate_diff_html = os.path.join(tmp, "gate_diff.html")
            gate_single_html = os.path.join(tmp, "gate_single.html")

            with contextlib.redirect_stdout(io.StringIO()):
                rc_diff = main(["diff", old_p, new_p, "--html", diff_html])
            self.assertEqual(rc_diff, 1)
            with open(diff_html, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("AssertBoard 版本增量对比", text)
            self.assertIn("门禁阻断 · BLOCKED", text)
            self.assertIn("A-1", text)
            self.assertIn("A-2", text)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
            self.assertNotIn("<script>alert(1)</script>", text)
            self.assertNotIn("https://cdn", text)

            with contextlib.redirect_stdout(io.StringIO()):
                rc_gd = main(["gate", new_p, "--since", old_p, "--html", gate_diff_html])
            self.assertEqual(rc_gd, 1)
            with open(gate_diff_html, encoding="utf-8") as f:
                self.assertIn("AssertBoard 版本增量对比", f.read())

            with contextlib.redirect_stdout(io.StringIO()):
                rc_gs = main(["gate", new_p, "--html", gate_single_html])
            self.assertEqual(rc_gs, 1)
            with open(gate_single_html, encoding="utf-8") as f:
                gs_text = f.read()
            self.assertIn("AssertBoard CI 门禁报告", gs_text)
            self.assertIn("门禁阻断 · BLOCKED", gs_text)
            self.assertIn("A-2", gs_text)

            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["diff", old_p, new_p, "--html", new_p]), 2)
                self.assertEqual(main(["gate", new_p, "--html", new_p]), 2)


if __name__ == "__main__":
    unittest.main()