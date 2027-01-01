"""MCP server 测试。

为什么单独一个文件
------------------
MCP 是给宿主 Agent 用的入口，风险与 CLI 不同：

1. **不能暴露花钱或写盘的能力**：`crosscheck` / `generate` 会调用外部模型，
   宿主 Agent 不该自行触发；所有工具都不得写案例目录。
2. **stdout 只能有 JSON-RPC**：多打一行日志就会破坏协议帧，宿主直接解析失败。
3. **工具失败要可读**：用 isError 返回文本，而不是让 server 崩掉或回协议级错误。

测试立场：除了"能调通"，必须验证"不该暴露的没暴露""源案例没被改"。
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
MCP_PATH = os.path.join(REPO, "mcp", "assertboard_mcp.py")
CASE1 = os.path.join(REPO, "cases", "breath-led")
CASE3 = os.path.join(REPO, "cases", "i2c-pullup-min")

sys.path.insert(0, os.path.join(REPO, "src"))

_spec = importlib.util.spec_from_file_location("assertboard_mcp", MCP_PATH)
assert _spec and _spec.loader
mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp)


def call_tool(name: str, arguments: dict | None = None) -> dict:
    """走一遍 tools/call，返回 result。"""
    resp = mcp.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    assert resp is not None
    if "error" in resp:
        return {"_protocol_error": resp["error"]}
    return resp["result"]


def tool_text(result: dict) -> str:
    return result["content"][0]["text"]


def dir_digest(root: str) -> str:
    """案例目录全部文件的内容哈希，用于证明工具没有写盘。"""
    h = hashlib.sha256()
    for base, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(base, name)
            h.update(os.path.relpath(path, root).replace("\\", "/").encode())
            with open(path, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


class TestInitialize(unittest.TestCase):
    def test_initialize_returns_server_info(self):
        resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        r = resp["result"]
        self.assertEqual(r["serverInfo"]["name"], "assertboard")
        self.assertIn("tools", r["capabilities"])
        self.assertIn("protocolVersion", r)

    def test_supported_protocol_echoed(self):
        resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        )
        self.assertEqual(resp["result"]["protocolVersion"], "2025-06-18")

    def test_unsupported_protocol_falls_back(self):
        resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "1999-01-01"},
            }
        )
        self.assertEqual(resp["result"]["protocolVersion"], mcp.DEFAULT_PROTOCOL)

    def test_notification_returns_none(self):
        self.assertIsNone(
            mcp.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )

    def test_ping(self):
        resp = mcp.handle_message({"jsonrpc": "2.0", "id": 9, "method": "ping"})
        self.assertEqual(resp["result"], {})


class TestToolsList(unittest.TestCase):
    def setUp(self):
        resp = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.tools = {t["name"]: t for t in resp["result"]["tools"]}

    def test_expected_tools_present(self):
        self.assertEqual(
            set(self.tools),
            {
                "list_assertion_kinds",
                "list_cases",
                "run_acceptance",
                "run_handoff",
                "run_defect_injection",
                "propose_repairs",
                "audit_assertions",
                "inspect_board_summary",
                "diff_reports",
                "gate_report",
                "suggest_assertions",
                "check_intent_coverage",
                "check_environment",
                "inspect_snapshots",
                "check_project_format",
            },
        )

    def test_model_calling_tools_not_exposed(self):
        """crosscheck / generate 会花钱调用外部模型，不得暴露给宿主 Agent。"""
        self.assertNotIn("crosscheck", self.tools)
        self.assertNotIn("generate", self.tools)

    def test_repair_write_back_tools_not_exposed(self):
        """Source API 写回必须经人工确认，绝不暴露给 MCP 宿主 Agent。"""
        for forbidden in ("repair", "apply_repair", "apply_confirmed", "repair_source", "write_back"):
            self.assertNotIn(forbidden, self.tools)

    def test_every_tool_has_schema_and_description(self):
        for name, t in self.tools.items():
            self.assertTrue(t["description"], name)
            self.assertEqual(t["inputSchema"]["type"], "object", name)

    def test_required_args_declared(self):
        self.assertEqual(self.tools["run_acceptance"]["inputSchema"]["required"], ["case_dir"])
        self.assertEqual(
            self.tools["run_defect_injection"]["inputSchema"]["required"], ["case_dir"]
        )
        self.assertEqual(
            self.tools["diff_reports"]["inputSchema"]["required"], ["old_report", "new_report"]
        )
        self.assertEqual(self.tools["gate_report"]["inputSchema"]["required"], ["report"])
        self.assertEqual(self.tools["suggest_assertions"]["inputSchema"]["required"], ["case_dir"])


class TestHandoffTool(unittest.TestCase):
    def test_returns_gate_states_as_completed_tool_calls(self):
        args = {"project": "board.eprj3", "assertions_file": "checks.json", "output_dir": "new-job"}
        gate = {"status": "needs_review", "exit_code": 3, "stage": "complete"}
        with patch.object(mcp, "run_handoff", return_value=gate) as run:
            result = call_tool("run_handoff", args)
        self.assertFalse(result["isError"])
        self.assertEqual(json.loads(tool_text(result))["status"], "needs_review")
        run.assert_called_once_with(Path("board.eprj3"), Path("checks.json"), Path("new-job").resolve())

    def test_missing_output_path_reports_tool_error(self):
        result = call_tool("run_handoff", {"project": "board.eprj3", "assertions_file": "checks.json"})
        self.assertTrue(result["isError"])
        self.assertIn("output_dir", tool_text(result))


class TestListTools(unittest.TestCase):
    def test_kinds_count_is_144(self):
        r = call_tool("list_assertion_kinds")
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        self.assertEqual(data["count"], 144)
        self.assertIn("pcb_parse_integrity", data["kinds"])
        self.assertIn("topology_path", data["kinds"])
        self.assertIn("bom_footprint_match", data["kinds"])
        self.assertIn("pcb_format_crosscheck", data["kinds"])
        self.assertIn("pcb_component_footprint", data["kinds"])
        self.assertIn("power_net_supply_source", data["kinds"])
        self.assertIn("pcb_pad_distance", data["kinds"])

    def test_describe_returns_kind_spec(self):
        r = call_tool("list_assertion_kinds", {"describe": "pin_floating"})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        self.assertEqual(data["kind"], "pin_floating")
        self.assertTrue(data["summary"])
        self.assertIn("expected", data["params"])
        self.assertIn("allow_extra", data["param_types"])
        self.assertEqual(data["example"]["kind"], "pin_floating")

    def test_describe_unknown_kind_is_error(self):
        r = call_tool("list_assertion_kinds", {"describe": "no_such_kind"})
        self.assertTrue(r["isError"])
        self.assertIn("未知的断言类型", tool_text(r))

    def test_list_cases_finds_both_cases(self):
        r = call_tool("list_cases")
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        names = {c["case"] for c in data["cases"]}
        self.assertIn("breath-led", names)
        self.assertIn("i2c-pullup-min", names)

    def test_list_cases_reports_assertion_counts(self):
        r = call_tool("list_cases")
        data = json.loads(tool_text(r))
        by_name = {c["case"]: c for c in data["cases"]}
        self.assertEqual(by_name["breath-led"]["assertion_count"], 59)
        self.assertEqual(by_name["i2c-pullup-min"]["assertion_count"], 42)

    def test_list_cases_bad_root_is_error(self):
        r = call_tool("list_cases", {"cases_root": os.path.join(REPO, "no-such-dir")})
        self.assertTrue(r["isError"])
        self.assertIn("不存在", tool_text(r))

    def test_list_cases_reports_malformed_cases_without_crashing(self):
        payloads = {
            "ok": {"case": "ok", "assertions": [
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}}
            ]},
            "empty": {"case": "empty", "assertions": []},
            "dup": {"case": "dup", "assertions": [
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}},
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}},
            ]},
            "array": [],
            "string_assertions": {"case": "bad", "assertions": "oops"},
            "bad_entry": {"case": "bad2", "assertions": ["not-a-dict"]},
        }
        with tempfile.TemporaryDirectory() as td:
            for name, payload in payloads.items():
                case_dir = Path(td) / name
                case_dir.mkdir()
                (case_dir / "assertions.json").write_text(json.dumps(payload), encoding="utf-8")
            r = call_tool("list_cases", {"cases_root": td})
            self.assertFalse(r["isError"])
            by_name = {c["case"]: c for c in json.loads(tool_text(r))["cases"]}
            self.assertEqual(by_name["ok"]["assertion_count"], 1)
            self.assertEqual(by_name["ok"]["kinds_used"], ["net_connectivity"])
            for bad in ("empty", "dup", "array", "string_assertions", "bad_entry"):
                self.assertIn("error", by_name[bad])


class TestRunAcceptance(unittest.TestCase):
    def test_case1_summary(self):
        r = call_tool("run_acceptance", {"case_dir": CASE1})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        self.assertEqual(data["summary"]["total"], 59)
        self.assertEqual(data["summary"]["pass"], 43)
        self.assertEqual(data["summary"]["fail"], 9)
        self.assertEqual(data["summary"]["unverifiable"], 7)
        self.assertEqual(data["exit_code_would_be"], 1)
        self.assertEqual(data["release"]["decision"], "NO_GO")
        self.assertIn("B1-3", data["release"]["blocking_ids"])
        self.assertEqual(data["release"]["label"], "不可投板")
        self.assertEqual(data["decidability"]["total"], 59)
        self.assertEqual(data["decidability"]["decidable_rate"], 0.8814)
        self.assertIn("MANUAL_JUDGMENT", data["decidability"]["unverifiable_by_reason"])

    def test_case1_failures_have_locator_fields(self):
        r = call_tool("run_acceptance", {"case_dir": CASE1})
        data = json.loads(tool_text(r))
        ids = {f["id"] for f in data["failures"]}
        self.assertIn("B1-3", ids)
        b13 = next(f for f in data["failures"] if f["id"] == "B1-3")
        v = b13["violations"][0]
        self.assertEqual(v["designator"], "R5")
        self.assertEqual(v["expected"], "220Ω")
        self.assertEqual(v["actual"], "100Ω")

    def test_case3_all_pass_no_fail(self):
        r = call_tool("run_acceptance", {"case_dir": CASE3})
        data = json.loads(tool_text(r))
        self.assertEqual(data["summary"]["fail"], 0)
        self.assertEqual(data["summary"]["unverifiable"], 3)
        self.assertEqual(data["exit_code_would_be"], 0)
        self.assertEqual(data["release"]["decision"], "CONDITIONAL")
        self.assertEqual(data["release"]["blocking_ids"], [])
        self.assertEqual(data["release"]["label"], "有条件放行")

    def test_runtime_provenance_passthrough_when_present(self):
        # 官方六层案例带运行时取证来源摘要，MCP 必须原样透传而不是丢弃
        case6 = os.path.join(REPO, "cases", "six-layer-hs")
        r = call_tool("run_acceptance", {"case_dir": case6})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        self.assertIn("runtime_provenance", data)

    def test_markdown_included_on_request(self):
        r = call_tool("run_acceptance", {"case_dir": CASE1, "include_markdown": True})
        data = json.loads(tool_text(r))
        self.assertIn("# 验收报告", data["markdown"])

    def test_markdown_absent_by_default(self):
        r = call_tool("run_acceptance", {"case_dir": CASE1})
        self.assertNotIn("markdown", json.loads(tool_text(r)))

    def test_missing_case_dir_arg_is_error(self):
        r = call_tool("run_acceptance", {})
        self.assertTrue(r["isError"])
        self.assertIn("case_dir", tool_text(r))

    def test_nonexistent_case_dir_is_error(self):
        r = call_tool("run_acceptance", {"case_dir": os.path.join(REPO, "cases", "nope")})
        self.assertTrue(r["isError"])
        self.assertIn("不存在", tool_text(r))

    def test_empty_assertions_file_is_error(self):
        with open(os.path.join(CASE3, "assertions.json"), encoding="utf-8") as f:
            data = json.load(f)
        data["assertions"] = []
        with tempfile.TemporaryDirectory(prefix="ab-mcp-empty-") as work:
            empty = os.path.join(work, "empty.json")
            with open(empty, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            r = call_tool("run_acceptance", {"case_dir": CASE3, "assertions_file": empty})
        self.assertTrue(r["isError"])
        self.assertIn("断言集为空", tool_text(r))

    def test_nonexistent_assertions_file_is_error(self):
        r = call_tool(
            "run_acceptance", {"case_dir": CASE1, "assertions_file": "no/such.json"}
        )
        self.assertTrue(r["isError"])
        self.assertIn("断言集文件不存在", tool_text(r))


class TestRunAcceptanceBaseline(unittest.TestCase):
    def _write(self, path: str, payload: object) -> str:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return path

    def test_identical_baseline_gate_passes(self):
        with tempfile.TemporaryDirectory(prefix="ab-mcp-base-") as work:
            old_path = self._write(
                os.path.join(work, "old.json"), mcp.run_case(CASE1).to_dict()
            )
            r = call_tool("run_acceptance", {"case_dir": CASE1, "since_report": old_path})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        bc = data["baseline_comparison"]
        self.assertTrue(bc["gate"]["passed"])
        self.assertEqual(data["gate_exit_code_would_be"], 0)
        self.assertEqual(bc["summary"]["new_fail"], 0)
        self.assertEqual(bc["summary"]["new_unverifiable"], 0)
        self.assertEqual(bc["summary"]["old_total"], 59)
        self.assertEqual(bc["summary"]["new_total"], 59)

    def test_regression_against_clean_baseline_blocks(self):
        old = mcp.run_case(CASE1).to_dict()
        for result in old["results"]:
            if result.get("id") == "B1-3":
                result["verdict"] = "PASS"
        with tempfile.TemporaryDirectory(prefix="ab-mcp-base-") as work:
            old_path = self._write(os.path.join(work, "old.json"), old)
            r = call_tool("run_acceptance", {"case_dir": CASE1, "since_report": old_path})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        bc = data["baseline_comparison"]
        self.assertFalse(bc["gate"]["passed"])
        self.assertEqual(bc["gate"]["policy"], "new-fail")
        self.assertEqual(data["gate_exit_code_would_be"], 1)
        new_fail_ids = [item["id"] for item in bc["new_fail"]]
        self.assertIn("B1-3", new_fail_ids)
        self.assertEqual(bc["summary"]["new_fail"], len(bc["new_fail"]))

    def test_invalid_baseline_and_policy_are_readable_errors(self):
        with tempfile.TemporaryDirectory(prefix="ab-mcp-base-") as work:
            bad = self._write(os.path.join(work, "bad.json"), {"case": "x"})
            r_bad = call_tool("run_acceptance", {"case_dir": CASE1, "since_report": bad})
            self.assertTrue(r_bad["isError"])
            self.assertIn("格式无效", tool_text(r_bad))

            bad_items = self._write(
                os.path.join(work, "bad-items.json"), {"case": "x", "results": ["not-a-dict"]}
            )
            r_bad_items = call_tool(
                "run_acceptance", {"case_dir": CASE1, "since_report": bad_items}
            )
            self.assertTrue(r_bad_items["isError"])
            self.assertIn("results[0] 必须是对象", tool_text(r_bad_items))

            good = self._write(
                os.path.join(work, "old.json"), mcp.run_case(CASE1).to_dict()
            )
            r_policy = call_tool(
                "run_acceptance",
                {"case_dir": CASE1, "since_report": good, "fail_on": "bogus"},
            )
            self.assertTrue(r_policy["isError"])
            self.assertIn("参数 fail_on 必须是以下值之一", tool_text(r_policy))

            r_missing = call_tool(
                "run_acceptance",
                {"case_dir": CASE1, "since_report": os.path.join(work, "nope.json")},
            )
            self.assertTrue(r_missing["isError"])
            self.assertIn("基线报告不存在", tool_text(r_missing))


class TestRunDefectInjection(unittest.TestCase):
    def test_detection_summary(self):
        r = call_tool("run_defect_injection", {"case_dir": CASE1})
        self.assertFalse(r["isError"])
        data = json.loads(tool_text(r))
        s = data["summary"]
        self.assertEqual(s["injected"], 13)
        self.assertEqual(s["detected"], 13)
        self.assertEqual(s["undetected"], [])
        self.assertEqual(s["false_alarm_in_control"], [])

    def test_source_case_not_modified(self):
        """注入只作用于临时副本，源案例哈希必须不变。"""
        before = dir_digest(CASE1)
        call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D01,D08"})
        self.assertEqual(before, dir_digest(CASE1))

    def test_subset_of_defects(self):
        r = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D01"})
        data = json.loads(tool_text(r))
        self.assertEqual(data["summary"]["injected"], 1)
        self.assertEqual(data["summary"]["detected"], 1)

    def test_unknown_defect_is_error(self):
        r = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D99"})
        self.assertTrue(r["isError"])
        self.assertIn("D99", tool_text(r))

    def test_missing_case_dir_is_error(self):
        r = call_tool("run_defect_injection", {})
        self.assertTrue(r["isError"])

        # 批次 AK：显式传空 defects（如 " , " 或 ""）不得静默放大为全部缺陷，也不调用 run_study
        for blank in (" , ", "", "   "):
            with self.subTest(blank=blank), patch("assertboard.inject.run_study") as rs_mock:
                rb = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": blank})
                self.assertTrue(rb["isError"])
                self.assertIn("不会静默放大", tool_text(rb))
                rs_mock.assert_not_called()
        with patch("assertboard.inject.run_study") as rs_unknown:
            r_unk = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D999"})
            self.assertTrue(r_unk["isError"])
            self.assertIn("D999", tool_text(r_unk))
            rs_unknown.assert_not_called()
        with patch("assertboard.inject.defects_for", side_effect=RuntimeError("池读取失败")):
            r_pool = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D01"})
            self.assertTrue(r_pool["isError"])
            self.assertIn("读取案例缺陷池失败", tool_text(r_pool))

    def test_case_specific_defect_ids_are_validated_against_that_case(self):
        # E01 属于 i2c-pullup-min 的缺陷池，MCP 不能拿案例 1 的 D* 池误判为未知。
        bad = call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "E01"})
        self.assertTrue(bad["isError"])
        self.assertIn("该案例可选", tool_text(bad))
        self.assertIn("D01", tool_text(bad))

        good = call_tool("run_defect_injection", {"case_dir": CASE3, "defects": "E01"})
        self.assertFalse(good["isError"])
        data = json.loads(tool_text(good))
        self.assertEqual(data["summary"]["injected"], 1)

    def test_no_temp_dirs_left_behind(self):
        """临时副本用完即删，不能在系统临时目录里堆垃圾。"""
        import glob
        import tempfile

        tmp = tempfile.gettempdir()
        pattern = os.path.join(tmp, "assertboard-mcp-inject-*")
        before = set(glob.glob(pattern))
        call_tool("run_defect_injection", {"case_dir": CASE1, "defects": "D01"})
        after = set(glob.glob(pattern))
        self.assertEqual(before, after)


class TestProtocolErrors(unittest.TestCase):
    def test_unknown_tool_is_protocol_error(self):
        r = call_tool("crosscheck", {})
        self.assertIn("_protocol_error", r)
        self.assertEqual(r["_protocol_error"]["code"], -32602)
        self.assertIn("crosscheck", r["_protocol_error"]["message"])

    def test_unknown_method(self):
        resp = mcp.handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_non_object_arguments(self):
        resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "run_acceptance", "arguments": "cases/breath-led"},
            }
        )
        self.assertEqual(resp["error"]["code"], -32602)

    def test_non_object_params_returns_protocol_error(self):
        for method in ("initialize", "ping", "tools/list", "tools/call"):
            with self.subTest(method=method):
                resp = mcp.handle_message(
                    {"jsonrpc": "2.0", "id": 5, "method": method, "params": ["bad"]}
                )
                self.assertEqual(resp["error"]["code"], -32602)
                self.assertIn("params", resp["error"]["message"])
        self.assertIsNone(
            mcp.handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": ["bad"]}
            )
        )

    def test_list_cases_unreadable_root_returns_error(self):
        from unittest.mock import patch

        with patch.object(mcp.os, "listdir", side_effect=PermissionError("denied")):
            text, is_error = mcp._tool_list_cases({})
        self.assertTrue(is_error)
        self.assertIn("案例根目录不可读", text)

    def test_tool_exception_becomes_readable_error(self):
        """工具内部异常不得让 server 崩掉，必须变成 isError 文本。"""
        import contextlib
        import io

        original = mcp.TOOLS["list_assertion_kinds"]["handler"]

        def boom(_args):
            raise RuntimeError("故意炸")

        mcp.TOOLS["list_assertion_kinds"]["handler"] = boom
        try:
            # server 会把 traceback 打到 stderr，这里收掉以免污染测试输出
            with contextlib.redirect_stderr(io.StringIO()):
                r = call_tool("list_assertion_kinds")
        finally:
            mcp.TOOLS["list_assertion_kinds"]["handler"] = original
        self.assertTrue(r["isError"])
        self.assertIn("故意炸", tool_text(r))


class TestServeLoop(unittest.TestCase):
    def test_serve_writes_only_responses(self):
        import io

        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            "",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            "这不是 JSON",
            json.dumps(["batch", "not", "supported"]),
        ]
        out = io.StringIO()
        mcp.serve(io.StringIO("\n".join(lines) + "\n"), out)
        emitted = [l for l in out.getvalue().splitlines() if l.strip()]
        # 2 个带 id 的请求 + 1 条解析错误 + 1 条结构错误；
        # 通知与空行不产生输出。
        self.assertEqual(len(emitted), 4)
        for line in emitted:
            json.loads(line)  # 每一行都必须是合法 JSON
        ids = [json.loads(l).get("id") for l in emitted]
        self.assertEqual(ids, [1, 2, None, None])
        codes = [
            json.loads(l).get("error", {}).get("code")
            for l in emitted[2:]
        ]
        self.assertEqual(codes, [-32700, -32600])

    def test_serve_ignores_notification(self):
        import io

        out = io.StringIO()
        mcp.serve(
            io.StringIO(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"),
            out,
        )
        self.assertEqual(out.getvalue().strip(), "")

        # 批次 AK：超大整数字面量（普通 ValueError 而非 JSONDecodeError）、深嵌套 RecursionError、
        # method/name 为超大 int 或含孤立代理时，serve 循环不中断且每帧均为可 UTF-8 编码的合法 JSON
        huge = "9" * 5000
        deep = "[" * 2000 + "]" * 2000
        poison_lines = [
            '{"jsonrpc":"2.0","id":' + huge + ',"method":"ping"}',
            '{"jsonrpc":"2.0","id":99,"method":{"bad":1}}',
            deep,
            '{"jsonrpc":"2.0","id":7,"method":"ping"}',
        ]
        out2 = io.StringIO()
        mcp.serve(io.StringIO("\n".join(poison_lines) + "\n"), out2)
        frames = [json.loads(x) for x in out2.getvalue().splitlines() if x.strip()]
        self.assertEqual(len(frames), 4)
        self.assertEqual(frames[0]["error"]["code"], -32700)
        self.assertEqual(frames[1]["error"]["code"], -32601)
        self.assertIn(frames[2]["error"]["code"], (-32700, -32600))
        self.assertEqual(frames[3]["id"], 7)
        self.assertEqual(frames[3]["result"], {})
        out2.getvalue().encode("utf-8")

        r_bad_m = mcp.handle_message({"jsonrpc": "2.0", "id": 8, "method": 10 ** 5000})
        self.assertEqual(r_bad_m["error"]["code"], -32601)
        r_bad_k = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "run_acceptance", "arguments": {"case_dir": CASE1, 1: "x"}},
            }
        )
        self.assertTrue(r_bad_k["result"]["isError"])
        self.assertIn("未声明参数", tool_text(r_bad_k["result"]))

        out3 = io.StringIO()
        req_sur = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "run_acceptance", "arguments": {"case_dir": "bad\ud800dir"}},
            },
            ensure_ascii=True,
        )
        mcp.serve(io.StringIO(req_sur + "\n"), out3)
        out3.getvalue().encode("utf-8")
        f3 = json.loads(out3.getvalue())
        self.assertTrue(f3["result"]["isError"])


class TestStdioSubprocess(unittest.TestCase):
    """真实子进程冒烟：确认 stdout 只有协议帧，且能完成一次验收。"""

    def test_initialize_and_run_acceptance_over_stdio(self):
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "run_acceptance",
                    "arguments": {"case_dir": CASE3},
                },
            },
        ]
        payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in reqs) + "\n"

        proc = subprocess.run(
            [sys.executable, MCP_PATH],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=REPO,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        lines = [l for l in proc.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 3, proc.stdout)
        msgs = [json.loads(l) for l in lines]
        self.assertEqual([m["id"] for m in msgs], [1, 2, 3])

        self.assertEqual(msgs[0]["result"]["serverInfo"]["name"], "assertboard")
        self.assertEqual(len(msgs[1]["result"]["tools"]), 15)

        result = msgs[2]["result"]
        self.assertFalse(result["isError"])
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["summary"]["total"], 42)
        self.assertEqual(data["summary"]["fail"], 0)


class TestNewReadOnlyTools(unittest.TestCase):
    """新增的 3 个只读 MCP 工具：propose_repairs / audit_assertions / inspect_board_summary。"""

    def test_propose_repairs_read_only_and_tiered(self):
        before = dir_digest(CASE1)
        res = call_tool("propose_repairs", {"case_dir": CASE1})
        after = dir_digest(CASE1)
        self.assertEqual(before, after)
        self.assertFalse(res["isError"])
        data = json.loads(tool_text(res))
        self.assertGreaterEqual(data["proposal_count"], 5)
        self.assertIn("mechanical", data["by_level"])
        self.assertIn("needs_design", data["by_level"])

    def test_audit_assertions_catches_blindspot_and_passes_gold(self):
        before = dir_digest(CASE1)
        res = call_tool("audit_assertions", {"case_dir": CASE1})
        self.assertFalse(res["isError"])
        data = json.loads(tool_text(res))
        self.assertTrue(data["valid"])
        self.assertEqual(data["schema_errors"], [])

        # 用历史漏检 U2 缺 RB 的断言集验证盲区审计能静态抓出警告
        import tempfile

        bad_doc = {
            "case": "breath-led",
            "assertions": [
                {
                    "id": "A-1",
                    "kind": "topology_isolated",
                    "description": "U2 TH 与 DC 不可短接",
                    "params": {
                        "pin_a": {"designator": "U2", "pin": "6"},
                        "pin_b": {"designator": "U2", "pin": "7"},
                        "via": ["R*"],
                        "exclude_nets": ["GND", "VCC"],
                    },
                    "source": "intent",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "bad.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(bad_doc, f, ensure_ascii=False)
            res2 = call_tool("audit_assertions", {"case_dir": CASE1, "assertions_file": p})
        self.assertFalse(res2["isError"])
        d2 = json.loads(tool_text(res2))
        self.assertTrue(d2["valid"])
        self.assertGreaterEqual(len(d2["coverage_warnings"]), 1)
        self.assertEqual(before, dir_digest(CASE1))

    def test_audit_assertions_reports_unreadable_default_intent_cleanly(self):
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "breath-led")
            shutil.copytree(CASE1, case)
            with open(os.path.join(case, "intent.md"), "wb") as f:
                f.write(b"\xff\xfe\x00bad")
            res = call_tool("audit_assertions", {"case_dir": case})
        self.assertTrue(res["isError"])
        text = tool_text(res)
        self.assertIn("设计意图文件不可读", text)
        self.assertNotIn("UnicodeDecodeError", text)

    def test_inspect_board_summary_read_only(self):
        before = dir_digest(CASE1)
        res = call_tool("inspect_board_summary", {"case_dir": CASE1})
        self.assertFalse(res["isError"])
        data = json.loads(tool_text(res))
        self.assertIn("VCC", data["digest"])
        self.assertIn("R6", data["digest"])
        self.assertEqual(before, dir_digest(CASE1))


class TestDiffGateSuggestTools(unittest.TestCase):
    """新增 3 个只读工具：diff_reports / gate_report / suggest_assertions。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="assertboard-mcp-diff-")
        root = cls.tmp.name
        cls.pass_report = mcp.run_case(CASE3).to_dict()
        cls.fail_report = mcp.run_case(CASE1).to_dict()
        cls.pass_path = os.path.join(root, "pass.json")
        cls.fail_path = os.path.join(root, "fail.json")
        cls.regressed_path = os.path.join(root, "regressed.json")
        with open(cls.pass_path, "w", encoding="utf-8") as f:
            json.dump(cls.pass_report, f, ensure_ascii=False)
        with open(cls.fail_path, "w", encoding="utf-8") as f:
            json.dump(cls.fail_report, f, ensure_ascii=False)
        # 以全 PASS 报告为基线，把一条断言改成 FAIL，模拟「新引入 FAIL」
        regressed = json.loads(json.dumps(cls.pass_report))
        regressed["results"][0]["verdict"] = "FAIL"
        with open(cls.regressed_path, "w", encoding="utf-8") as f:
            json.dump(regressed, f, ensure_ascii=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_diff_reports_identical_passes_and_detects_new_fail(self):
        res = call_tool(
            "diff_reports", {"old_report": self.pass_path, "new_report": self.pass_path}
        )
        self.assertFalse(res["isError"], tool_text(res))
        data = json.loads(tool_text(res))
        self.assertTrue(data["gate"]["passed"])
        self.assertEqual(data["gate"]["policy"], "new-fail")
        self.assertEqual(data["gate_exit_code_would_be"], 0)
        self.assertEqual(data["summary"]["new_fail"], 0)
        self.assertEqual(data["summary"]["fixed"], 0)

        res2 = call_tool(
            "diff_reports", {"old_report": self.pass_path, "new_report": self.regressed_path}
        )
        self.assertFalse(res2["isError"], tool_text(res2))
        d2 = json.loads(tool_text(res2))
        self.assertFalse(d2["gate"]["passed"])
        self.assertEqual(d2["gate_exit_code_would_be"], 1)
        self.assertEqual(d2["summary"]["new_fail"], 1)
        self.assertEqual(d2["buckets"]["new_fail"][0]["new_verdict"], "FAIL")

    def test_diff_reports_invalid_inputs_and_policy_are_readable(self):
        res = call_tool(
            "diff_reports",
            {"old_report": os.path.join(self.tmp.name, "nope.json"), "new_report": self.pass_path},
        )
        self.assertTrue(res["isError"])
        self.assertIn("旧版报告不存在", tool_text(res))

        res2 = call_tool(
            "diff_reports",
            {"old_report": self.pass_path, "new_report": self.pass_path, "fail_on": "bogus"},
        )
        self.assertTrue(res2["isError"])
        self.assertIn("必须是以下值之一", tool_text(res2))

    def test_gate_report_single_and_incremental(self):
        res = call_tool("gate_report", {"report": self.pass_path})
        self.assertFalse(res["isError"], tool_text(res))
        d = json.loads(tool_text(res))
        self.assertTrue(d["gate"]["passed"])
        self.assertEqual(d["gate"]["policy"], "any-fail")
        self.assertEqual(d["gate_exit_code_would_be"], 0)
        self.assertEqual(d["fail_ids"], [])

        res_fail = call_tool("gate_report", {"report": self.fail_path})
        self.assertFalse(res_fail["isError"])
        df = json.loads(tool_text(res_fail))
        self.assertFalse(df["gate"]["passed"])
        self.assertEqual(df["gate_exit_code_would_be"], 1)
        self.assertGreaterEqual(len(df["fail_ids"]), 1)

        # 同一失败报告以自身为基线 → 增量放行
        res_inc = call_tool(
            "gate_report", {"report": self.fail_path, "since_report": self.fail_path}
        )
        self.assertFalse(res_inc["isError"])
        di = json.loads(tool_text(res_inc))
        self.assertTrue(di["gate"]["passed"])
        self.assertEqual(di["gate"]["policy"], "new-fail")
        self.assertEqual(di["gate_exit_code_would_be"], 0)

        # 全 PASS 基线 → 新引入 FAIL 阻断
        res_reg = call_tool(
            "gate_report", {"report": self.regressed_path, "since_report": self.pass_path}
        )
        dr = json.loads(tool_text(res_reg))
        self.assertFalse(dr["gate"]["passed"])
        self.assertEqual(dr["gate_exit_code_would_be"], 1)
        self.assertEqual(dr["diff_summary"]["new_fail"], 1)

        bad = call_tool("gate_report", {"report": self.pass_path, "fail_on": "bogus"})
        self.assertTrue(bad["isError"])
        self.assertIn("必须是以下值之一", tool_text(bad))

    def test_gate_report_missing_and_malformed_report_are_readable(self):
        res = call_tool("gate_report", {"report": os.path.join(self.tmp.name, "missing.json")})
        self.assertTrue(res["isError"])
        self.assertIn("待门禁报告不存在", tool_text(res))
        # 空结果报告：不是读取错误，而是被门禁拒绝放行（与 CLI gate 一致）
        empty_path = os.path.join(self.tmp.name, "empty.json")
        with open(empty_path, "w", encoding="utf-8") as f:
            f.write('{"results": []}')
        res_empty = call_tool("gate_report", {"report": empty_path})
        self.assertFalse(res_empty["isError"])
        d_empty = json.loads(tool_text(res_empty))
        self.assertFalse(d_empty["gate"]["passed"])
        self.assertEqual(d_empty["gate_exit_code_would_be"], 1)

        # 畸形结果条目 → 可读的校验错误
        bad_path = os.path.join(self.tmp.name, "bad.json")
        with open(bad_path, "w", encoding="utf-8") as f:
            f.write('{"results": [{"id": "x"}]}')
        res2 = call_tool("gate_report", {"report": bad_path})
        self.assertTrue(res2["isError"])
        self.assertIn("verdict", tool_text(res2))

    def test_suggest_assertions_read_only_and_validates_modules(self):
        before = dir_digest(CASE3)
        res = call_tool("suggest_assertions", {"case_dir": CASE3})
        self.assertFalse(res["isError"], tool_text(res))
        data = json.loads(tool_text(res))
        self.assertGreaterEqual(len(data.get("candidates", [])), 1)
        self.assertIn("note", data)
        self.assertEqual(before, dir_digest(CASE3), "suggest_assertions 不得写入案例目录")

        res_mod = call_tool(
            "suggest_assertions", {"case_dir": CASE3, "modules": ["i2c"], "all": False}
        )
        self.assertFalse(res_mod["isError"], tool_text(res_mod))
        d_mod = json.loads(tool_text(res_mod))
        self.assertTrue(all(c["module"] == "i2c" for c in d_mod.get("candidates", [])))

        res_all = call_tool("suggest_assertions", {"case_dir": CASE3, "all": True})
        self.assertFalse(res_all["isError"], tool_text(res_all))
        self.assertGreaterEqual(len(json.loads(tool_text(res_all)).get("candidates", [])), 1)

    def test_suggest_assertions_invalid_inputs_are_readable(self):
        res = call_tool("suggest_assertions", {"case_dir": os.path.join(self.tmp.name, "nope")})
        self.assertTrue(res["isError"])
        self.assertIn("案例目录不存在", tool_text(res))
        res2 = call_tool("suggest_assertions", {"case_dir": CASE3, "modules": ["bogus"]})
        self.assertTrue(res2["isError"])
        self.assertIn("未知模板包", tool_text(res2))
        res3 = call_tool("suggest_assertions", {"case_dir": CASE3, "modules": "i2c"})
        self.assertTrue(res3["isError"])
        self.assertIn("参数校验失败", tool_text(res3))


class TestCheckIntentCoverageAndEnvironment(unittest.TestCase):
    def test_check_intent_coverage_reads_case_without_modifying(self):
        before = dir_digest(CASE3)
        res = call_tool(
            "check_intent_coverage",
            {"case_dir": CASE3, "include_markdown": True},
        )
        self.assertFalse(res["isError"], tool_text(res))
        data = json.loads(tool_text(res))
        self.assertIn("section_coverage_rate", data["summary"])
        self.assertIsInstance(data["sections"], list)
        self.assertIn("markdown", data)
        self.assertIn("意图→断言覆盖率评测", data["markdown"])
        self.assertEqual(dir_digest(CASE3), before)

    def test_check_intent_coverage_error_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            res_no_intent = call_tool("check_intent_coverage", {"case_dir": tmp})
            self.assertTrue(res_no_intent["isError"])
            self.assertIn("intent.md", tool_text(res_no_intent))
        res_missing = call_tool(
            "check_intent_coverage",
            {"case_dir": os.path.join(REPO, "cases", "does-not-exist")},
        )
        self.assertTrue(res_missing["isError"])
        res_extra = call_tool(
            "check_intent_coverage",
            {"case_dir": CASE3, "unexpected": 1},
        )
        self.assertTrue(res_extra["isError"])
        self.assertIn("未声明参数", tool_text(res_extra))

    def test_check_environment_offline_and_redacts_secrets(self):
        res = call_tool("check_environment", {})
        self.assertFalse(res["isError"], tool_text(res))
        data = json.loads(tool_text(res))
        self.assertFalse(data["lceda_cli"]["checked"])
        self.assertEqual(data["assertion_kinds_count"], 144)
        self.assertGreaterEqual(data["cases"]["count"], 19)

        fake_secret = "sk-" + "fake-unit" + "-secret"
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": fake_secret}):
            res_env = call_tool("check_environment", {})
        self.assertFalse(res_env["isError"], tool_text(res_env))
        raw = tool_text(res_env)
        self.assertNotIn("fake-unit-secret", raw)
        env_data = json.loads(raw)
        self.assertIn("deepseek", env_data["llm"]["configured_vendors"])

        res_bad_root = call_tool(
            "check_environment",
            {"cases_root": os.path.join(REPO, "cases", "no-such-root")},
        )
        self.assertFalse(res_bad_root["isError"], tool_text(res_bad_root))
        bad_data = json.loads(tool_text(res_bad_root))
        self.assertFalse(bad_data["cases"]["root_ok"])


class TestToolArgumentValidation(unittest.TestCase):
    """tools/call 必须按声明的 inputSchema 校验，并且 falsy 非对象参数不能被当作空对象。"""

    def test_falsy_non_object_arguments_are_rejected(self):
        for bad in ([], 0, "", False):
            with self.subTest(arguments=bad):
                resp = mcp.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "run_acceptance", "arguments": bad},
                    }
                )
                self.assertIn("error", resp)
                self.assertEqual(resp["error"]["code"], -32602)

    def test_schema_mismatch_returns_readable_tool_error(self):
        cases = [
            ("run_acceptance", {"bogus": 1}, "缺少必填参数 case_dir"),
            ("run_acceptance", {"case_dir": CASE1, "bogus": 1}, "未声明参数"),
            ("run_acceptance", {"case_dir": True}, "必须是 string"),
            ("run_acceptance", {"case_dir": CASE1, "include_markdown": "yes"}, "必须是 boolean"),
            ("run_acceptance", {"case_dir": CASE1, "fail_on": "bogus"}, "必须是以下值之一"),
        ]
        for name, args, needle in cases:
            with self.subTest(needle=needle):
                result = call_tool(name, args)
                self.assertTrue(result["isError"])
                text = tool_text(result)
                self.assertIn("参数校验失败", text)
                self.assertIn(needle, text)

    def test_valid_arguments_still_execute(self):
        result = call_tool("run_acceptance", {"case_dir": CASE1, "include_markdown": False})
        self.assertFalse(result["isError"])

        # 批次 AK：UTF-8 BOM 断言集文件（audit_assertions）与 BOM 基线报告（run_acceptance）均可读取
        with tempfile.TemporaryDirectory() as tmp:
            af = os.path.join(tmp, "assertions_bom.json")
            raw_doc = Path(os.path.join(CASE3, "assertions.json")).read_bytes()
            with open(af, "wb") as f:
                f.write(b"\xef\xbb\xbf" + raw_doc.lstrip(b"\xef\xbb\xbf"))
            ra = call_tool("audit_assertions", {"case_dir": CASE3, "assertions_file": af, "intent_text": "I2C 上拉"})
            self.assertFalse(ra["isError"], tool_text(ra))
            self.assertTrue(json.loads(tool_text(ra))["valid"])

            old = mcp.run_case(CASE3).to_dict()
            bp = os.path.join(tmp, "baseline_bom.json")
            with open(bp, "wb") as f:
                f.write(b"\xef\xbb\xbf" + json.dumps(old, ensure_ascii=False).encode("utf-8"))
            rb = call_tool("run_acceptance", {"case_dir": CASE3, "since_report": bp})
            self.assertFalse(rb["isError"], tool_text(rb))
            self.assertTrue(json.loads(tool_text(rb))["baseline_comparison"]["gate"]["passed"])


class TestV013McpTools(unittest.TestCase):
    def test_list_assertion_kinds_filters_and_mutual_exclusion(self):
        res_prefix = call_tool("list_assertion_kinds", {"prefix": "pcb_", "severity": "blocker"})
        self.assertFalse(res_prefix["isError"], tool_text(res_prefix))
        payload = json.loads(tool_text(res_prefix))
        self.assertGreater(payload["count"], 0)
        self.assertEqual(payload["total"], 144)
        self.assertTrue(all(item["kind"].startswith("pcb_") for item in payload["kinds"]))
        self.assertTrue(all(item["severity"] == "blocker" for item in payload["kinds"]))

        res_search = call_tool("list_assertion_kinds", {"search": "ngspice"})
        self.assertFalse(res_search["isError"], tool_text(res_search))
        sp = json.loads(tool_text(res_search))
        self.assertTrue(any(item["kind"] == "spice_operating_point" for item in sp["kinds"]))

        res_conflict = call_tool("list_assertion_kinds", {"describe": "pin_floating", "search": "pin"})
        self.assertTrue(res_conflict["isError"])
        self.assertIn("不能与", tool_text(res_conflict))

    def test_inspect_snapshots_valid_missing_corrupt_and_traversal(self):
        power_case = os.path.join(REPO, "cases", "power-snapshot-min")
        before = dir_digest(power_case)
        res = call_tool("inspect_snapshots", {"case_dir": power_case})
        self.assertFalse(res["isError"], tool_text(res))
        data = json.loads(tool_text(res))
        self.assertTrue(data["supply"]["present"] and data["supply"]["valid"])
        self.assertTrue(data["datasheet"]["present"] and data["datasheet"]["valid"])
        self.assertTrue(data["spice"]["present"] and data["spice"]["valid"])
        self.assertNotIn('"pdf"', tool_text(res))
        self.assertEqual(dir_digest(power_case), before)

        res_missing = call_tool("inspect_snapshots", {"case_dir": CASE1})
        self.assertFalse(res_missing["isError"], tool_text(res_missing))
        miss = json.loads(tool_text(res_missing))
        self.assertFalse(miss["supply"]["present"])
        self.assertFalse(miss["datasheet"]["present"])
        self.assertFalse(miss["spice"]["present"])

        with tempfile.TemporaryDirectory() as tmp:
            Path(os.path.join(tmp, "supply-snapshot.json")).write_text("{broken json", encoding="utf-8")
            rc = call_tool("inspect_snapshots", {"case_dir": tmp})
            self.assertFalse(rc["isError"], tool_text(rc))
            bad = json.loads(tool_text(rc))
            self.assertTrue(bad["supply"]["present"])
            self.assertFalse(bad["supply"]["valid"])
            self.assertIn("error", bad["supply"])

        res_trav = call_tool("inspect_snapshots", {"case_dir": power_case, "supply_file": "../breath-led/assertions.json"})
        self.assertTrue(res_trav["isError"])
        self.assertIn("越界", tool_text(res_trav))

    def test_check_project_format_offline_invalid_and_cli_mock(self):
        upstream = os.path.join(REPO, "cases", "upstream-rc-filter")
        before = dir_digest(upstream)
        r_case = call_tool("check_project_format", {"project_path": upstream})
        self.assertFalse(r_case["isError"], tool_text(r_case))
        d_case = json.loads(tool_text(r_case))
        self.assertEqual(d_case["mode"], "offline")
        self.assertEqual(d_case["status"], "passed")
        self.assertGreater(d_case["summary"]["total_docs"], 0)

        r_proj = call_tool("check_project_format", {"project_path": os.path.join(upstream, "project")})
        self.assertFalse(r_proj["isError"], tool_text(r_proj))
        self.assertEqual(json.loads(tool_text(r_proj))["status"], "passed")
        self.assertEqual(dir_digest(upstream), before)

        with tempfile.TemporaryDirectory() as tmp:
            Path(os.path.join(tmp, "demo.eprj3")).write_text("{}", encoding="utf-8")
            Path(os.path.join(tmp, "bad.epcb2")).write_text("not-json-pipe\n", encoding="utf-8")
            r_bad = call_tool("check_project_format", {"project_path": tmp})
            self.assertFalse(r_bad["isError"], tool_text(r_bad))
            d_bad = json.loads(tool_text(r_bad))
            self.assertEqual(d_bad["status"], "invalid")
            self.assertEqual(d_bad["files"][0]["problems"][0]["code"], "BAD_FRAMING")

        fake_cli = {"status": "passed", "reason": "ok", "files": []}
        with patch("assertboard.evidence.format_check.validate_project", return_value=fake_cli) as vp:
            r_cli = call_tool("check_project_format", {"project_path": upstream, "use_cli": True})
        self.assertFalse(r_cli["isError"], tool_text(r_cli))
        self.assertEqual(json.loads(tool_text(r_cli))["mode"], "cli")
        vp.assert_called_once()

    def test_check_project_format_cli_exposes_metadata_review_flag(self):
        upstream = os.path.join(REPO, "cases", "upstream-rc-filter")
        review_cli = {
            "status": "needs_review",
            "reason": "官方校验结果需复核：pcb/PCB1.epcb2",
            "metadata_review_files": ["pcb/PCB1.epcb2"],
            "files": [],
        }
        with patch("assertboard.evidence.format_check.validate_project", return_value=review_cli):
            r_cli = call_tool("check_project_format", {"project_path": upstream, "use_cli": True})
        self.assertFalse(r_cli["isError"], tool_text(r_cli))
        data = json.loads(tool_text(r_cli))
        self.assertEqual(data["mode"], "cli")
        self.assertTrue(data["can_continue_handoff_for_review"])
        self.assertIn("FORMAT-REVIEW", data["note"])

    def test_audit_assertions_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "dup.json")
            Path(bad).write_text(
                '{"assertions":[{"id":"A-1","kind":"net_exists","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            res = call_tool("audit_assertions", {"case_dir": CASE1, "assertions_file": bad})
        self.assertTrue(res["isError"])
        self.assertIn("重复字段", tool_text(res))

    def test_check_project_format_offline_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(os.path.join(tmp, "demo.eprj3")).write_text('{"name":"a","name":"b"}', encoding="utf-8")
            Path(os.path.join(tmp, "ok.epcb2")).write_text('{"type":"DOCHEAD"}||{}|\n', encoding="utf-8")
            res = call_tool("check_project_format", {"project_path": tmp})
            self.assertFalse(res["isError"], tool_text(res))
            data = json.loads(tool_text(res))
            self.assertEqual(data["status"], "invalid")
            self.assertEqual(data["manifest"]["problems"][0]["code"], "MANIFEST_NOT_JSON")
            self.assertIn("重复字段", data["manifest"]["problems"][0]["message"])

        with tempfile.TemporaryDirectory() as tmp:
            Path(os.path.join(tmp, "demo.eprj3")).write_text("{}", encoding="utf-8")
            Path(os.path.join(tmp, "bad_head.epcb2")).write_text(
                '{"type":"DOCHEAD","type":"OTHER"}||{}|\n', encoding="utf-8"
            )
            res = call_tool("check_project_format", {"project_path": tmp})
            self.assertFalse(res["isError"], tool_text(res))
            data = json.loads(tool_text(res))
            self.assertEqual(data["status"], "invalid")
            self.assertEqual(data["files"][0]["problems"][0]["code"], "HEAD_NOT_JSON")
            self.assertIn("重复字段", data["files"][0]["problems"][0]["message"])

        with tempfile.TemporaryDirectory() as tmp:
            Path(os.path.join(tmp, "demo.eprj3")).write_text("{}", encoding="utf-8")
            Path(os.path.join(tmp, "bad_data.epcb2")).write_text(
                '{"type":"DOCHEAD"}||{"id":"1","id":"2"}|\n', encoding="utf-8"
            )
            res = call_tool("check_project_format", {"project_path": tmp})
            self.assertFalse(res["isError"], tool_text(res))
            data = json.loads(tool_text(res))
            self.assertEqual(data["status"], "invalid")
            self.assertEqual(data["files"][0]["problems"][0]["code"], "DATA_NOT_JSON")
            self.assertIn("重复字段", data["files"][0]["problems"][0]["message"])

    def test_run_acceptance_since_report_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = os.path.join(tmp, "dup_report.json")
            Path(old_path).write_text(
                '{"case":"x","summary":{},"items":[],"items":[]}',
                encoding="utf-8",
            )
            res = call_tool("run_acceptance", {"case_dir": CASE1, "since_report": old_path})
        self.assertTrue(res["isError"])
        self.assertIn("重复字段", tool_text(res))

    def test_handler_input_hardening_and_serve_rejects_duplicate_json_keys(self):
        class _BytesPath:
            def __fspath__(self):
                return b"cases/breath-led"

        # run_defect_injection 列表不得静默丢弃非字符串或空白缺陷编号
        for bad_list in (["D01", 123], ["D01", "   "]):
            text, is_err = mcp._tool_run_defect_injection({"case_dir": CASE1, "defects": bad_list})
            self.assertTrue(is_err, text)
            self.assertIn("defects", text)

        # 直调 handler 也必须拒绝非字符串、纯空白与返回 bytes 的 PathLike
        for fn in (
            mcp._tool_propose_repairs,
            mcp._tool_audit_assertions,
            mcp._tool_inspect_board_summary,
            mcp._tool_run_acceptance,
            mcp._tool_run_defect_injection,
        ):
            for bad_case in (123, "   ", _BytesPath()):
                text, is_err = fn({"case_dir": bad_case})
                self.assertTrue(is_err, f"{fn.__name__}({bad_case!r}) -> {text}")

        for fn in (mcp._tool_propose_repairs, mcp._tool_audit_assertions, mcp._tool_run_acceptance):
            text, is_err = fn({"case_dir": CASE1, "assertions_file": "   "})
            self.assertTrue(is_err, f"{fn.__name__} whitespace assertions_file -> {text}")
            text2, is_err2 = fn({"case_dir": CASE1, "assertions_file": _BytesPath()})
            self.assertTrue(is_err2, f"{fn.__name__} bytes assertions_file -> {text2}")

        # _resolve_contained_file 拒绝非字符串路径参数
        with self.assertRaises(ValueError):
            mcp._resolve_contained_file(Path(CASE1), 123, "supply-snapshot.json")  # type: ignore[arg-type]

        # serve() 拒绝 JSON-RPC 帧中的重复字段，避免后键覆盖前键
        inp = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping","method":"tools/list"}\n')
        out = io.StringIO()
        mcp.serve(stdin=inp, stdout=out)
        resp = json.loads(out.getvalue().strip())
        self.assertEqual(resp["error"]["code"], -32700)

    def test_remaining_handlers_use_coerce_path_arg(self):
        class _BytesPath:
            def __fspath__(self):
                return b"cases/breath-led"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath()):
            with self.subTest(bad=bad):
                for fn, key in (
                    (mcp._tool_list_cases, "cases_root"),
                    (mcp._tool_suggest_assertions, "case_dir"),
                    (mcp._tool_check_intent_coverage, "case_dir"),
                    (mcp._tool_check_environment, "cases_root"),
                ):
                    text, is_err = fn({key: bad})
                    self.assertTrue(is_err, f"{fn.__name__}({key}={bad!r}) -> {text}")
                text_af, err_af = mcp._tool_check_intent_coverage({"case_dir": CASE1, "assertions_file": bad})
                self.assertTrue(err_af, text_af)
                rep, err_pair = mcp._load_report_arg({"old_report": bad}, "old_report", "旧报告")
                self.assertIsNone(rep)
                self.assertIsNotNone(err_pair)

        text_ws, err_ws = mcp._tool_list_cases({"cases_root": "   "})
        self.assertTrue(err_ws, text_ws)


if __name__ == "__main__":
    unittest.main()

