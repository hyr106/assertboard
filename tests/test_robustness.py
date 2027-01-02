"""引擎取证鲁棒性测试：证据缺失时不得崩溃，也不得伪装成通过或板子缺陷。

背景（案例 4 缺陷注入实验暴露的两个缺口）
------------------------------------------
1. **网表文件损坏（非 JSON）时引擎会崩**：`Context` 构造时直接 `load_netlist`，
   抛异常后整个验收跑不起来 —— 这类缺陷因此永远检不出来，只能看到「执行出错」。
2. **网表为空（0 个器件）时 `all_components_lcsc` 真空通过**：
   「核对 0 个器件」等于没核对，却判 PASS。

本模块锁住修复后的口径：
- 网表不可解析 → 不崩溃；依赖网表的断言一律 ERROR（取证失败），
  与网表无关的断言（PCB 层、生产文件）照常求值；
- 零器件核对立创编号 → ERROR，不判 PASS；
- `NETLIST_DEPENDENT_KINDS` 必须覆盖所有会读网表的求值器 ——
  防止新增断言类型时忘记登记，退化成「用空网表把证据缺失误报成板子缺陷」。
"""

from __future__ import annotations

from pathlib import Path

import inspect
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard import evaluators as E  # noqa: E402
from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.engine import run_case  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CASE4 = os.path.join(HERE, "..", "cases", "ldo-3v3-min")
NETLIST_NAME = "ldo-3v3-min-netlist.net"

CORRUPT = 'NETLIST EXPORT FAILED\n{"version":"JLCEDA","components":\n'
EMPTY = '{"version":"JLCEDA","components":{}}'


def _build_case(work: str, netlist_content: str | None, name: str = "case") -> str:
    """造一个只换网表内容的案例 4 副本。

    export 整目录复制（生产文件断言按 export_dir 定位网表），
    pcb / sch 用绝对路径指向真实案例 4（只读，不复制）。
    netlist_content 为 None 时故意不写网表文件，用来测「文件缺失」。
    """
    dst = os.path.join(work, name)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(dst)

    export = os.path.join(dst, "export")
    shutil.copytree(os.path.join(CASE4, "export"), export)

    netlist_path = os.path.join(export, NETLIST_NAME)
    if netlist_content is not None:
        with open(netlist_path, "w", encoding="utf-8") as f:
            f.write(netlist_content)
    elif os.path.exists(netlist_path):
        # 复制 export 时把原网表也带进来了，缺失场景必须真的删掉
        os.remove(netlist_path)

    with open(os.path.join(CASE4, "assertions.json"), encoding="utf-8") as f:
        data = json.load(f)

    proj = data["project"]
    proj["netlist"] = netlist_path
    proj["export_dir"] = export
    proj["pcb"] = os.path.join(CASE4, "pcb", "PCB1.epcb2")
    proj["sch_dir"] = os.path.join(CASE4, "sch", "Schematic1")
    data["project"] = proj

    with open(os.path.join(dst, "assertions.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    return dst


class TestNetlistDependentKinds(unittest.TestCase):
    """依赖网表的断言类型清单必须与实现保持一致。"""

    def test_set_only_contains_registered_kinds(self):
        unknown = set(E.NETLIST_DEPENDENT_KINDS) - set(E.available_kinds())
        self.assertEqual(unknown, set(), f"清单里有不存在的断言类型: {sorted(unknown)}")

    def test_covers_every_evaluator_that_reads_netlist(self):
        """任何直接读 ctx.netlist / ctx.topology() 的求值器都必须登记。

        漏登记的后果：网表损坏时会用空网表继续求值，
        把「证据缺失」误报成「板子缺陷」（例如器件总数 0 ≠ 7）。
        """
        missing = []
        for kind in E.available_kinds():
            src = inspect.getsource(E._EVALUATORS[kind])
            reads_netlist = "ctx.netlist" in src or "ctx.topology(" in src
            if reads_netlist and kind not in E.NETLIST_DEPENDENT_KINDS:
                missing.append(kind)
        self.assertEqual(missing, [], f"以下断言类型读网表但未登记为依赖网表: {missing}")


class TestCorruptNetlist(unittest.TestCase):
    """网表文件损坏（非 JSON）：不得崩溃，只能由生产文件断言检出。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-corrupt-")
        cls.case = _build_case(cls.work, CORRUPT, "corrupt")
        cls.report = run_case(cls.case)  # 修复前这里直接抛异常
        cls.by_id = {r.assertion_id: r for r in cls.report.results}
        with open(os.path.join(cls.case, "assertions.json"), encoding="utf-8") as f:
            cls.assertions = json.load(f)["assertions"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_engine_does_not_crash(self):
        self.assertEqual(len(self.report.results), len(self.assertions))

    def test_no_evaluator_raises(self):
        """不得有求值器因为空网表而抛异常（那说明它绕过了降级清单）。"""
        crashed = [
            r.assertion_id for r in self.report.results if "求值异常" in (r.note or "")
        ]
        self.assertEqual(crashed, [], f"以下断言在网表损坏时抛了异常: {crashed}")

    def test_production_file_assertion_still_fails(self):
        """网表本身坏了是真实缺陷：生产文件断言必须照常 FAIL。"""
        self.assertEqual(self.by_id["D1-10b"].verdict, Verdict.FAIL)

    def test_netlist_dependent_assertions_are_error(self):
        """依赖网表的断言一律 ERROR（取证失败），不得判 FAIL 也不得判 PASS。"""
        wrong = []
        for a in self.assertions:
            if a["kind"] not in E.NETLIST_DEPENDENT_KINDS:
                continue
            r = self.by_id[a["id"]]
            if r.verdict != Verdict.ERROR:
                wrong.append((a["id"], a["kind"], r.verdict.value))
        self.assertEqual(wrong, [], f"以下依赖网表的断言没有降级为 ERROR: {wrong}")

    def test_only_production_file_fails(self):
        """新 FAIL 只能有网表文件这一条 —— 证据缺失不得被误报成板子缺陷。"""
        fails = {r.assertion_id for r in self.report.results if r.verdict == Verdict.FAIL}
        self.assertEqual(fails, {"D1-10b"})

    def test_pcb_assertions_still_evaluated(self):
        """与网表无关的断言照常求值：板框尺寸仍应 PASS。"""
        self.assertEqual(self.by_id["D2-0"].verdict, Verdict.PASS)


class TestEmptyNetlist(unittest.TestCase):
    """网表为空（0 个器件）：合法 JSON，但没有任何器件可核对。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-empty-")
        cls.case = _build_case(cls.work, EMPTY, "empty")
        cls.report = run_case(cls.case)
        cls.by_id = {r.assertion_id: r for r in cls.report.results}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_all_components_lcsc_is_not_vacuous_pass(self):
        """核对 0 个器件不得判 PASS（此前的真空通过盲区）。"""
        self.assertEqual(self.by_id["D1-6h"].verdict, Verdict.ERROR)

    def test_component_count_still_fails(self):
        """空网表是真实缺陷：器件总数 0 ≠ 7 必须照常 FAIL。"""
        self.assertEqual(self.by_id["D1-0"].verdict, Verdict.FAIL)

    def test_production_file_still_fails(self):
        self.assertEqual(self.by_id["D1-10b"].verdict, Verdict.FAIL)


class TestMissingNetlist(unittest.TestCase):
    """边界：断言集指向的网表文件根本不存在，属于案例配置错误，必须大声报错。"""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="assertboard-test-missing-")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_missing_netlist_still_raises(self):
        case = _build_case(self.work, None, "missing")
        with self.assertRaises(FileNotFoundError):
            run_case(case)


class TestPcbNumericRobustness(unittest.TestCase):
    """边界：PCB 数值字段为非法类型/NaN/Inf 时应降级为默认值，不崩溃也不污染几何。"""

    def test_parse_path_and_polygon_extent_skip_non_finite_values(self):
        from assertboard.evidence.pcb import _parse_path, _polygon_pad_extent

        self.assertEqual(_parse_path(["CIRCLE", float("nan"), 0, 1]), ([], True))
        pts, has_arc = _parse_path([0, 0, "L", 5, 5])
        self.assertFalse(has_arc)
        self.assertEqual(pts, [(0.0, 0.0), (5.0, 5.0)])
        bad_pts, bad_arc = _parse_path(["ARC", 90, float("inf"), 5])
        self.assertTrue(bad_arc)
        self.assertEqual(bad_pts, [])
        self.assertEqual(_polygon_pad_extent({"path": [0, 0, float("nan"), 10]}), (0.0, 0.0))
        w, h = _polygon_pad_extent({"path": [0, 0, 10, 2, float("nan"), 99]})
        self.assertEqual((w, h), (10.0, 2.0))

        def rec(head, body):
            return json.dumps(head, ensure_ascii=False) + "||" + json.dumps(body, ensure_ascii=False) + "|"

        lines = [
            rec({"type": "DOCHEAD", "id": "d1"}, {"uuid": "fp1", "docType": "FOOTPRINT"}),
            rec({"type": "META"}, {"title": "R0603"}),
            rec({"type": "PAD", "id": "pad1"}, {
                "centerX": "bad", "centerY": [],
                "defaultPad": "not-a-dict", "hole": "not-a-dict",
            }),
            rec({"type": "DOCHEAD", "id": "d2"}, {"uuid": "board", "docType": "PCB"}),
            rec({"type": "COMPONENT", "id": "c1"}, {
                "x": [], "y": "nan", "angle": {}, "layerId": "oops",
            }),
            rec({"type": "ATTR"}, {"parentId": "c1", "key": "Designator", "value": "R1"}),
            rec({"type": "ATTR"}, {"parentId": "c1", "key": "Footprint", "value": "R0603"}),
            rec({"type": "LINE", "id": "l1"}, {
                "netName": "VCC", "layerId": "bad", "width": "bad",
                "startX": None, "startY": [], "endX": "NaN", "endY": {},
            }),
            rec({"type": "VIA", "id": "v1"}, {
                "netName": "VCC", "centerX": "bad", "centerY": {},
                "holeDiameter": [], "viaDiameter": None, "viaType": 123,
            }),
            rec({"type": "PAD_NET", "id": json.dumps(["PAD_NET", "c1", "1", "pad1"])}, {"padNet": "VCC"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.epcb2"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            from assertboard.evidence.pcb import load_pcb

            board = load_pcb(str(path))
        comp = board.components["R1"]
        self.assertEqual((comp.x_mil, comp.y_mil, comp.angle, comp.layer_id), (0.0, 0.0, 0.0, 1))
        self.assertEqual(len(board.pads), 1)
        self.assertTrue(math.isfinite(board.pads[0].width_mil) and math.isfinite(board.pads[0].height_mil))
        self.assertEqual(len(board.tracks), 1)
        self.assertFalse(board.tracks[0].source_geometry_known)
        self.assertTrue(all(math.isfinite(v) for v in (
            board.tracks[0].x1, board.tracks[0].y1, board.tracks[0].x2, board.tracks[0].y2,
            board.tracks[0].width_mil,
        )))
        self.assertEqual(len(board.vias), 1)
        self.assertFalse(board.vias[0].source_position_known)
        self.assertTrue(math.isfinite(board.vias[0].x_mil) and math.isfinite(board.vias[0].diameter_mil))

    def test_huge_integer_numeric_fields_do_not_overflow(self):
        from assertboard.evidence.pcb import (
            _finite_number,
            _parse_path,
            _polygon_pad_extent,
            _safe_float,
            _safe_int,
        )
        from assertboard.evidence.reference_plane import _number

        huge = 10**400
        self.assertFalse(_finite_number(huge))
        self.assertEqual(_parse_path(["R", huge, 0, 10, 10]), ([], True))
        self.assertEqual(_parse_path(["CIRCLE", huge, 0, 1]), ([], True))
        self.assertEqual(_polygon_pad_extent({"path": [0, 0, huge, 2]}), (0.0, 0.0))
        self.assertEqual(_safe_float(huge, 7.5), 7.5)
        self.assertEqual(_safe_int(float("inf"), 5), 5)
        with self.assertRaises(ValueError):
            _number(huge)


class TestPathologicalJsonInputs(unittest.TestCase):
    """边界：超长整数与病态深层嵌套 JSON 不得让解析器抛出未预期异常。"""

    HUGE_INT = "1" * 5000
    DEEP = "[" * 3000 + "]" * 3000

    def test_generate_extract_json_wraps_pathological_json(self):
        from unittest import mock

        from assertboard.llm.generate import GenerationError, extract_json

        # 无对象的超长整数/嵌套输入在所有解释器上都必须失败
        for text in (self.HUGE_INT, self.DEEP):
            with self.assertRaises(GenerationError):
                extract_json(text)
        # 是否由解释器抛 ValueError（整数位数上限）/ RecursionError（深层嵌套）
        # 随版本而异；用 mock 稳定覆盖两条解析路径与错误包装分支。
        for exc in (ValueError("too many digits"), RecursionError("deep")):
            with mock.patch("json.loads", side_effect=exc):
                with mock.patch.object(
                    json.JSONDecoder, "raw_decode", side_effect=exc
                ):
                    for text in (self.DEEP, '{"a": ' + self.DEEP + "}"):
                        with self.assertRaises(GenerationError):
                            extract_json(text)

    def test_baseline_parse_findings_wraps_pathological_json(self):
        from assertboard.baseline import BaselineParseError, parse_findings

        for text in ('{"findings": ' + self.DEEP + "}", self.HUGE_INT):
            with self.assertRaises(BaselineParseError):
                parse_findings(text)

    def test_review_parser_wraps_pathological_json_and_accepts_tilde_fence(self):
        from assertboard.crosscheck import ReviewParseError, parse_review

        for text in (self.HUGE_INT, self.DEEP, '{"verdict": "PASS", "reason": ' + self.DEEP + "}"):
            with self.assertRaises(ReviewParseError):
                parse_review(text)
        fenced = (
            "复核如下：\n~~~json\n"
            '{"verdict": "PASS", "reason": "证据支持通过", "confidence": "high"}\n'
            "~~~\n以上。"
        )
        self.assertEqual(parse_review(fenced)["verdict"], "PASS")

    def test_provider_parsers_turn_pathological_json_into_llm_error(self):
        from unittest import mock

        from assertboard.llm.provider import LLMError, _parse_chat_json, _parse_sse_stream

        real_loads = json.loads

        def fake_loads(payload, *args, **kwargs):
            if "[[" in payload:
                raise RecursionError("deep")
            return real_loads(payload, *args, **kwargs)

        raw = '{"choices": [{"message": {"content": ' + self.DEEP + "}}]}"
        with mock.patch("assertboard.llm.provider.json.loads", side_effect=fake_loads):
            with self.assertRaises(LLMError):
                _parse_chat_json(raw, "m")
        with self.assertRaises(LLMError):
            _parse_chat_json(self.HUGE_INT, "m")
        huge_response = (
            '{"choices": [{"message": {"content": ' + self.HUGE_INT + "}}]}"
        )
        with mock.patch(
            "assertboard.llm.provider.json.loads",
            side_effect=ValueError("too many digits"),
        ):
            with self.assertRaises(LLMError):
                _parse_chat_json(huge_response, "m")

        bad_frame = 'data: {"choices": [{"delta": {"content": ' + self.DEEP + "}}]}\n"
        good_frame = 'data: {"choices": [{"delta": {"content": "ok"}}]}\n'
        with mock.patch("assertboard.llm.provider.json.loads", side_effect=fake_loads):
            content, _model, _finish, _usage = _parse_sse_stream(
                iter([bad_frame, good_frame, "data: [DONE]\n"])
            )
        self.assertEqual(content, "ok")

    def test_review_outcome_from_dict_rejects_non_finite_and_bad_types(self):
        from assertboard.crosscheck import ReviewOutcome

        base = {"reviewer": "r", "ok": True, "verdict": "PASS", "reason": "ok"}
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "elapsed_ms": float("inf")})
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "elapsed_ms": -1})
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "usage": "oops"})
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "previous_errors": "oops"})
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "attempts": True})
        ok = ReviewOutcome.from_dict({**base, "attempts": 2, "previous_errors": ["x"]})
        self.assertEqual(ok.attempts, 2)
        self.assertEqual(ok.previous_errors, ["x"])
        with self.assertRaises(ValueError):
            ReviewOutcome.from_dict({**base, "attempts": -1})
        skipped = ReviewOutcome.from_dict({"reviewer": "r", "ok": False, "error": "skip", "attempts": 0})
        self.assertEqual(skipped.attempts, 0)
        self.assertEqual(skipped.to_dict()["attempts"], 0)
        null_fields = ReviewOutcome.from_dict({**base, "conflict_hint": None, "conflict_recheck_error": None})
        self.assertEqual(null_fields.conflict_hint, "")
        self.assertEqual(null_fields.conflict_recheck_error, "")

        # 批次 AL：JSON null 不再变成字符串 "None"；字符串字段拒绝非 str 强转并清洗孤立代理
        _al_null = ReviewOutcome.from_dict({**base, "error": None, "skipped_reason": None})
        self.assertEqual(_al_null.error, "")
        self.assertEqual(_al_null.skipped_reason, "")
        for _al_patch in [
            {"reviewer": 123},
            {"verdict": 99},
            {"reason": 123},
            {"confidence": 123},
            {"skipped_reason": 0},
            {"conflict_hint": 123},
            {"conflict_recheck_error": {"x": 1}},
            {"previous_errors": [123]},
            {"conflict_initial": {"verdict": "PASS", "reason": 99}},
            {"usage": {"total_tokens": 10**5000}},
            {"usage": {"total_tokens": "12"}},
            {"usage": {"total_tokens": True}},
            {"attempts": 10**5000},
            {"elapsed_ms": 10**5000},
        ]:
            _al_d = dict(base)
            _al_d.update(_al_patch)
            with self.assertRaises(ValueError):
                ReviewOutcome.from_dict(_al_d)
        with self.assertRaises(ValueError) as _al_ctx_att:
            ReviewOutcome.from_dict({**base, "attempts": 10**5000})
        self.assertIn("attempts", str(_al_ctx_att.exception))
        _al_sur_out = ReviewOutcome.from_dict({
            **base, "reason": "ok\ud800原因", "previous_errors": ["e\ud800"],
            "usage": {"\ud800key": 3},
        })
        _al_sur_dict = _al_sur_out.to_dict()
        self.assertIn("?", _al_sur_dict["reason"])
        _ = json.dumps(_al_sur_dict, ensure_ascii=False, allow_nan=False).encode("utf-8")

        # 批次 AL：redact_secrets / redact_outbound_text / sanitize_usage 对孤立代理、超大 int 与 extra_keys 容错
        from assertboard.llm.provider import redact_secrets, redact_outbound_text, sanitize_usage
        self.assertIsInstance(redact_secrets(10**5000), str)
        _al_rs = redact_secrets("bad \ud800 Authorization: Bearer abcdef1234567890 sk-test-secret-1234567890")
        _ = _al_rs.encode("utf-8")
        self.assertIn("REDACTED", _al_rs)
        self.assertNotIn("sk-test-secret", _al_rs)
        self.assertEqual(redact_secrets("正常提示词内容"), "正常提示词内容")
        self.assertIsInstance(redact_outbound_text("hello", extra_keys=[10**5000, None, "extrakey12345678"]), str)
        _al_su = sanitize_usage({"\ud800tokens": 7, "ok_tokens": 8})
        _ = json.dumps(_al_su, ensure_ascii=False, allow_nan=False).encode("utf-8")

        # 批次 O：布尔字段拒绝字符串/整数强转、ok=true 拒绝残留 error、usage 拒绝非有限数
        for bad_patch in (
            {"ok": "false"},
            {"reason_conflict": "false"},
            {"quota_exhausted": "yes"},
            {"conflict_recheck_pending": 1},
            {"ok": True, "error": "leftover HTTP 500"},
            {"usage": {"total_tokens": float("nan")}},
            {"usage": {1: 5}},
        ):
            with self.assertRaises(ValueError, msg=repr(bad_patch)):
                ReviewOutcome.from_dict({**base, **bad_patch})

        from assertboard.llm.provider import (
            LLMError,
            _parse_chat_json,
            chat,
            sanitize_usage,
        )

        cleaned_u = sanitize_usage({
            "total_tokens": 12,
            "bad_nan": float("nan"),
            "bad_inf": float("inf"),
            "flag": True,
            "text": "x",
            "list": [1],
            "completion_tokens_details": {"reasoning_tokens": 5, "bad": float("-inf")},
        })
        self.assertEqual(
            cleaned_u,
            {"total_tokens": 12, "completion_tokens_details": {"reasoning_tokens": 5}},
        )
        from assertboard.crosscheck import _merge_usage
        self.assertEqual(
            _merge_usage({"total_tokens": float("nan")}, {"total_tokens": 7, "x": float("inf")}),
            {"total_tokens": 7},
        )
        _c, _m, _f, u_json = _parse_chat_json(
            '{"model":"m","choices":[{"message":{"content":"ok"},"finish_reason":"stop"}],'
            '"usage":{"total_tokens":5,"bad":NaN}}',
            "m",
        )
        self.assertEqual(u_json, {"total_tokens": 5})
        # 批次 AC：超大整数在 sanitize_usage 阶段剔除，避免 json.dumps 位数上限报错
        import json as _json_ac
        big_u = sanitize_usage({
            "total_tokens": 10**5000,
            "ok_n": 5,
            "nested": {"huge": 10**6000, "keep": 7},
        })
        self.assertEqual(big_u, {"ok_n": 5, "nested": {"keep": 7}})
        _json_ac.dumps(big_u, allow_nan=False)
        # 批次 AC：响应 BOM 兼容、非文本 raw 统一包装为 LLMError、SSE 首行 BOM 不丢帧
        from assertboard.llm.provider import _parse_sse_stream
        bc, _bm, _bf, _bu = _parse_chat_json(
            "\ufeff" + '{"model":"m","choices":[{"message":{"content":"bom-ok"},"finish_reason":"stop"}]}',
            "m",
        )
        self.assertEqual(bc, "bom-ok")
        bb_c, _bbm, _bbf, _bbu = _parse_chat_json(
            b'{"model":"m","choices":[{"message":{"content":"bytes-ok"},"finish_reason":"stop"}]}',
            "m",
        )
        self.assertEqual(bb_c, "bytes-ok")
        with self.assertRaises(LLMError):
            _parse_chat_json(None, "m")
        sse_c, _sm, _sf, _su = _parse_sse_stream(iter([
            b'\xef\xbb\xbfdata: {"choices":[{"delta":{"content":"Hel"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"lo"}}]}\n',
            b"data: [DONE]\n",
        ]))
        self.assertEqual(sse_c, "Hello")

        # 超时错误 URL 中的 userinfo 密码也必须脱敏
        from unittest import mock
        with mock.patch(
            "urllib.request.urlopen", side_effect=TimeoutError("timed out")
        ):
            with self.assertRaises(LLMError) as ctx_to:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek",
                    model="deepseek-chat",
                    api_key="sk-timeout-test-key-12345678",
                    base_url="https://alice:supersecretpw@example.com/v1",
                    timeout=2,
                    transport_retries=0,
                )
        self.assertNotIn("supersecretpw", str(ctx_to.exception))
        self.assertIn("***REDACTED***", str(ctx_to.exception))

    def test_pathological_json_files_degrade_to_clear_errors(self):
        from unittest import mock

        from assertboard.diff import load_report
        from assertboard.engine import load_assertions
        from assertboard.evidence.netlist import load_netlist

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"a": 1}', encoding="utf-8")
            with mock.patch("json.load", side_effect=RecursionError("deep")):
                with self.assertRaises(ValueError):
                    load_assertions(str(bad))
                with self.assertRaises(ValueError):
                    load_netlist(str(bad))
                with self.assertRaises(ValueError):
                    load_report(str(bad))

            from assertboard.evidence.runtime import _last_json

            real_loads = json.loads

            def fake_loads(payload, *args, **kwargs):
                if "[[" in payload:
                    raise RecursionError("deep")
                if "111111" in payload:
                    raise ValueError("too many digits")
                return real_loads(payload, *args, **kwargs)

            bad_lines = '{"a": ' + self.DEEP + "}\n" + '{"a": ' + self.HUGE_INT + "}"
            with mock.patch(
                "assertboard.evidence.runtime.json.loads", side_effect=fake_loads
            ):
                self.assertEqual(_last_json(bad_lines), None)
                self.assertEqual(_last_json('{"ok": true}'), {"ok": True})

    def test_handoff_baseline_lookup_skips_pathological_gate_json(self):
        from unittest import mock

        from assertboard.handoff import _find_previous_report

        real_loads = json.loads

        def fake_loads(payload, *args, **kwargs):
            if '"assertions_sha256"' in payload:
                raise RecursionError("deep")
            return real_loads(payload, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp)
            out = jobs / "rev-2"
            out.mkdir()
            sibling = jobs / "rev-1"
            sibling.mkdir()
            (sibling / "gate.json").write_text(
                '{"assertions_sha256": "sha", "report_json": "report.json"}',
                encoding="utf-8",
            )
            (sibling / "report.json").write_text('{"results": []}', encoding="utf-8")
            with mock.patch(
                "assertboard.handoff.json.loads", side_effect=fake_loads
            ):
                self.assertIsNone(_find_previous_report(out, "sha"))

    def test_check_param_types_rejects_non_finite_and_huge_numbers(self):
        from assertboard.llm.prompt import check_param_types

        base = {
            "designator": "R1",
            "width_mm": 10.0,
            "height_mm": 20.0,
            "tolerance_mm": 0.1,
        }
        self.assertEqual(check_param_types("pcb_board_size", base), [])
        for bad in (float("nan"), float("inf"), float("-inf"), 10**400):
            params = dict(base, width_mm=bad)
            errs = check_param_types("pcb_board_size", params)
            self.assertTrue(errs, f"应拒绝非有限数值 {bad!r}")

    def test_pcb_and_schematic_skip_pathological_record_lines(self):
        from assertboard.evidence import pcb as pcb_mod
        from assertboard.evidence import schematic as sch_mod

        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / "bad.epcb2"
            pcb.write_text(self.HUGE_INT + "\n" + '{"type":"META"}||{' + self.DEEP + "}|\n", encoding="utf-8")
            recs, stats = pcb_mod._read_records(str(pcb))
            self.assertEqual([dict(r[0]) for r in recs], [{"type": "META"}])
            self.assertEqual((stats.bad_head, stats.bad_body), (1, 1))

            sch = Path(tmp) / "bad.esch2"
            sch.write_text(self.HUGE_INT + "\n", encoding="utf-8")
            recs2, stats2 = sch_mod._read_records(str(sch))
            self.assertEqual(recs2, [])
            self.assertEqual(stats2["bad_head"], 1)


class TestQualityMalformedSet(unittest.TestCase):
    """边界：质量量化收到畸形断言集时应给出明确错误，而不是模糊属性异常。"""

    def test_top_level_list_rejected(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "断言集顶层必须是 JSON 对象"):
                quality.evaluate_set("bad", str(p), "case", {}, {})

    def test_non_object_project_rejected(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text(
                json.dumps({"assertions": [{"id": "A", "kind": "component_count"}], "project": []}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "断言集 project 必须是 JSON 对象"):
                quality.evaluate_set("bad", str(p), "case", {}, {})

    def test_bad_json_or_non_utf8_set_raises_clear_value_error(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            bad_json = Path(tmp) / "bad-json.json"
            bad_json.write_text("{not json", encoding="utf-8")
            bad_utf8 = Path(tmp) / "bad-utf8.json"
            bad_utf8.write_bytes(b"\xff\xfe\x00")
            for path in (bad_json, bad_utf8):
                with self.subTest(name=path.name):
                    with self.assertRaisesRegex(ValueError, "断言集不可读或不是合法 JSON"):
                        quality.evaluate_set("bad", str(path), "case", {}, {})

    def test_duplicate_json_keys_in_assertion_set_rejected(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dup.json"
            p.write_text('{"assertions":[],"assertions":[]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重复字段"):
                quality._load_assertion_set(str(p))

    def test_control_layer_without_variant_dir_rejected(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "set.json"
            p.write_text(
                json.dumps({"assertions": [{"id": "A", "kind": "component_count", "params": {"count": 0}}]}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "缺陷集缺少对照组目录"):
                quality.evaluate_set("bad", str(p), "case", {}, {"D00": "control"})

            # 批次 AU：variants/layers 非 dict、src_case 非路径对象均抛明确 ValueError 而非裸 TypeError/AttributeError
            with self.assertRaises(ValueError):
                quality.evaluate_set("bad", str(p), "case", None, {})  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                quality.evaluate_set("bad", str(p), "case", {}, ["D00"])  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                quality.run_quality(None, str(Path(tmp) / "w_none"), {"A": str(p)})  # type: ignore[arg-type]

            # SetResult.to_dict 与 render_report 对代理/畸形结构安全输出 UTF-8 文本
            _sr_au = quality.SetResult(name="n" + chr(0xD800), path="p", detected=["D1"], missed=["D2"], layers={"D1": "netlist"})
            _sr_d = _sr_au.to_dict()
            json.dumps(_sr_d, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.assertEqual(_sr_d["name"], "n?")
            _md_au = quality.render_report({
                "injected": 123,
                "results": [
                    "not-a-dict",
                    {"name": "S" + chr(0xD800), "detected": None, "missed": "D1", "by_layer": {"pcb": None}},
                ],
            })
            _md_au.encode("utf-8")
            self.assertIn("断言集质量量化报告", _md_au)

    def test_run_quality_validates_sets_before_building_variants(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("[]", encoding="utf-8")
            work = Path(tmp) / "work"
            work.mkdir()
            case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
            with self.assertRaisesRegex(ValueError, "断言集顶层必须是 JSON 对象"):
                quality.run_quality(str(case), str(work), {"bad": str(bad)})
            self.assertEqual(list(work.iterdir()), [])

    def test_run_quality_rejects_empty_assertion_sets(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
            with self.assertRaisesRegex(ValueError, "至少需要 1 个断言集"):
                quality.run_quality(str(case), str(work), {})
            self.assertEqual(list(work.iterdir()), [])

    def test_run_quality_rejects_missing_control_before_variants(self):
        from assertboard import quality
        from assertboard.inject import defects_for

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
            non_control = next(d.id for d in defects_for(str(case)) if d.layer != "control")
            with self.assertRaisesRegex(ValueError, "缺少对照组"):
                quality.run_quality(
                    str(case),
                    str(work),
                    {"手写": str(case / "assertions.json")},
                    [non_control],
                )
            self.assertEqual(list(work.iterdir()), [])

    def test_run_quality_rejects_work_dir_overlapping_source_case(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            case.mkdir()
            nested = case / "quality-work"
            bad = Path(tmp) / "bad.json"
            bad.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "工作目录不能与源案例目录重叠"):
                quality.run_quality(str(case), str(nested), {"bad": str(bad)})
            self.assertFalse(nested.exists())

    def test_run_quality_rejects_unknown_defect_ids_before_variants(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
            with self.assertRaisesRegex(ValueError, "未知的缺陷编号.*D01"):
                quality.run_quality(
                    str(case),
                    str(work),
                    {"手写": str(case / "assertions.json")},
                    ["NO_SUCH_DEFECT"],
                )
            self.assertEqual(list(work.iterdir()), [])


    def test_quality_cli_rejects_blank_set_name_before_running(self):
        import contextlib
        import io
        from unittest import mock

        from assertboard import cli

        case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
        assertion = case / "assertions.json"
        err = io.StringIO()
        with mock.patch("assertboard.quality.run_quality", side_effect=AssertionError("must not run")):
            with contextlib.redirect_stderr(err):
                rc = cli.main(["quality", str(case), "--no-default", "--set", f"={assertion}"])
        self.assertEqual(rc, 2)
        self.assertIn("名称不能为空", err.getvalue())

        from assertboard import quality

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            work.mkdir()
            # defect_ids=[] 不得静默放大为全部缺陷；非列表/非字符串元素一律拒绝
            for bad_ids in ([], "D01", [123], ["  "], 123):
                with self.subTest(defect_ids=bad_ids):
                    with self.assertRaisesRegex(ValueError, "defect_ids"):
                        quality.run_quality(str(case), str(work), {"手写": str(assertion)}, bad_ids)
            self.assertEqual(list(work.iterdir()), [])
            with self.assertRaisesRegex(ValueError, "至少需要 1 个断言集"):
                quality.run_quality(str(case), str(work), ["not-a-dict"])
            with self.assertRaisesRegex(ValueError, "断言集名称必须是非空字符串"):
                quality.run_quality(str(case), str(work), {"  ": str(assertion)})
            self.assertEqual(list(work.iterdir()), [])
            # _load_assertion_set 拒绝 int fd 路径，并兼容 UTF-8 BOM 断言集
            with self.assertRaisesRegex(ValueError, "路径必须是非空"):
                quality._load_assertion_set(0)
            bom_set = Path(tmp) / "bom-set.json"
            bom_set.write_bytes(
                b"\xef\xbb\xbf"
                + json.dumps({"assertions": [{"id": "A", "kind": "component_count"}]}).encode("utf-8")
            )
            self.assertEqual(len(quality._load_assertion_set(bom_set)["assertions"]), 1)

            # render_report 转义名称与断言编号中的竖线和换行，不破坏表格结构
            study = {
                "injected": ["D01"],
                "results": [
                    {
                        "name": "A|B\n## 注入标题",
                        "assertion_count": 1,
                        "baseline_fail": [],
                        "baseline_real_defect_related": [],
                        "baseline_other": [],
                        "detected": [],
                        "missed": ["D01"],
                        "detection_rate": 0.0,
                        "per_defect": {"D01": ["X|1"]},
                        "errors": {"D01": "err\nline"},
                        "baseline_errors": {},
                        "by_layer": {},
                    }
                ],
            }
            md = quality.render_report(study)
            self.assertIn("A\\|B ## 注入标题", md)
            self.assertIn("X\\|1", md)
            self.assertFalse(any(line.startswith("## 注入标题") for line in md.splitlines()))

        # CLI quality 输出互斥与案例目录防覆盖，且不调用 run_quality
        for extra, expected in (
            (["--json", str(Path(tempfile.gettempdir()) / "q-out.json"),
              "--md", str(Path(tempfile.gettempdir()) / "q-out.json")], "指向同一文件"),
            (["--json", str(case / "out.json")], "不得位于案例目录内"),
        ):
            err2 = io.StringIO()
            with mock.patch("assertboard.quality.run_quality", side_effect=AssertionError("must not run")):
                with contextlib.redirect_stderr(err2):
                    rc2 = cli.main(["quality", str(case), "--no-default", "--set", f"A={assertion}"] + extra)
            self.assertEqual(rc2, 2)
            self.assertIn(expected, err2.getvalue())

    def test_quality_cli_rejects_duplicate_and_blank_set_paths_before_running(self):
        import contextlib
        import io
        from unittest import mock

        from assertboard import cli

        case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
        assertion = case / "assertions.json"
        for argv, expected in (
            (
                ["quality", str(case), "--no-default", "--set", f"A={assertion}", "--set", f"A={assertion}"],
                "名称重复",
            ),
            (
                ["quality", str(case), "--no-default", "--set", "A=   "],
                "路径不能为空",
            ),
        ):
            err = io.StringIO()
            with mock.patch("assertboard.quality.run_quality", side_effect=AssertionError("must not run")):
                with contextlib.redirect_stderr(err):
                    rc = cli.main(argv)
            self.assertEqual(rc, 2)
            self.assertIn(expected, err.getvalue())


class TestWatchHandoffInputErrors(unittest.TestCase):
    def test_unreadable_assertion_file_is_reported_as_value_error(self):
        from assertboard.handoff import watch_handoffs

        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "inbox"
            inbox.mkdir()
            out = Path(tmp) / "out"
            missing = Path(tmp) / "missing-assertions.json"
            with self.assertRaisesRegex(ValueError, "交接断言集不可读"):
                next(watch_handoffs(inbox, missing, out, idle_timeout=0))


class TestPreflightOutputFailure(unittest.TestCase):
    def test_skill_preflight_reports_output_write_failure_as_blocked_json(self):
        import importlib.util

        repo = Path(__file__).resolve().parents[1]
        script = repo / "skill" / "assertboard" / "scripts" / "preflight.py"
        spec = importlib.util.spec_from_file_location("ab_skill_preflight", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "not_a_dir"
            blocker.write_text("x", encoding="utf-8")
            payload = mod.run_preflight(
                repo / "cases" / "breath-led",
                html_out=blocker / "report.html",
            )
        self.assertEqual(payload["gate"], "blocked")
        self.assertEqual(payload["exit_code"], 2)
        self.assertIn("报告写出失败", payload["error"])
        self.assertEqual(payload["summary"], {})


class TestRewritePcbMalformedJson(unittest.TestCase):
    """边界：PCB 行是合法 JSON 但不是对象时，注入改写不得崩溃，原行原样保留。"""

    def test_non_object_head_or_body_lines_are_preserved(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "board.epcb2"
            content = (
                '[1,2]||{}|\n'
                '{"type":"ATTR"}||[1]|\n'
                '{"type":"COMPONENT","id":"c1"}||{"x":1}|\n'
            )
            p.write_text(content, encoding="utf-8")
            seen = []
            inject._rewrite_pcb(str(p), lambda head, body: seen.append(head) or None)
            self.assertEqual(len(seen), 1)
            self.assertEqual(p.read_text(encoding="utf-8"), content)


class TestRuntimeProjectMeta(unittest.TestCase):
    """边界：runtime 读取断言集 project 元信息时，畸形形状只告警并忽略。"""

    def test_non_object_top_level_is_ignored(self):
        import io
        from contextlib import redirect_stderr
        from assertboard import cli

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "assertions.json").write_text("[]", encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                meta = cli._runtime_project_meta(tmp)
            self.assertEqual(meta, {})
            self.assertIn("断言集顶层必须是 JSON 对象", err.getvalue())

    def test_non_object_project_is_ignored(self):
        import io
        from contextlib import redirect_stderr
        from assertboard import cli

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "assertions.json").write_text(
                json.dumps({"project": []}), encoding="utf-8"
            )
            err = io.StringIO()
            with redirect_stderr(err):
                meta = cli._runtime_project_meta(tmp)
            self.assertEqual(meta, {})
            self.assertIn("断言集 project 必须是 JSON 对象", err.getvalue())


class TestAssertionFromDict(unittest.TestCase):
    """边界：直接调用 Assertion.from_dict 时也应校验形状并归一化 null。"""

    def test_null_text_fields_and_params_normalized(self):
        from assertboard.assertion import Assertion

        a = Assertion.from_dict({
            "id": "A-1",
            "kind": None,
            "description": None,
            "source": None,
            "params": None,
            "severity": None,
        })
        self.assertEqual(a.id, "A-1")
        self.assertEqual(a.kind, "")
        self.assertEqual(a.description, "")
        self.assertEqual(a.source, "")
        self.assertEqual(a.params, {})
        self.assertEqual(a.severity, "")

        # 批次 AQ：Report/Result 在畸形字段、results=None、非列表 violations、循环引用与非有限浮点下安全归一
        from assertboard.assertion import Report as _Rep_aq, Result as _Res_aq, Verdict as _V_aq
        from assertboard.engine import render_markdown as _rmd_aq

        _r_none_aq = _Rep_aq("x", results=None)
        self.assertEqual(_r_none_aq.summary["total"], 0)
        self.assertEqual(_r_none_aq.release["decision"], "NO_GO")
        self.assertIn("断言集为空", _r_none_aq.release["reason"])
        self.assertIsInstance(_rmd_aq(_r_none_aq), str)

        _cyc_aq = {}
        _cyc_aq["self"] = _cyc_aq
        _r_mix_aq = _Rep_aq(
            "c" + chr(0xD800),
            results=[
                {"id": "D1", "kind": "k", "verdict": "PASS", "evidence": "E" + chr(0xD800), "extra": [_cyc_aq, float("nan"), object()]},
                "not-a-result-dict",
            ],
            generated_at="now",
        )
        _r_mix_aq.runtime_provenance = {"p": "dir" + chr(0xD800), "f": float("inf")}
        _dict_aq = _r_mix_aq.to_dict()
        self.assertEqual(_dict_aq["results"][0]["evidence"], "E?")
        _js_aq = json.dumps(_dict_aq, ensure_ascii=False, allow_nan=False)
        _js_aq.encode("utf-8")
        self.assertIn("<circular>", _js_aq)
        self.assertIsInstance(_r_mix_aq.to_json(), str)

        _r_v_aq = _Res_aq("V1", "k", "d", _V_aq.FAIL, violations=123, reason_code="RC\nX" + chr(0xD800))  # type: ignore[arg-type]
        self.assertEqual(_r_v_aq.to_dict()["violations"], [])
        _r_v_aq.violations = {"designator": "R1", "detail": "短" + chr(0xD800)}  # type: ignore[assignment]
        self.assertEqual(len(_r_v_aq.to_dict()["violations"]), 1)
        _r_v2_aq = _Res_aq("V2", "k", "d", _V_aq.FAIL, violations=[{"designator": "C1"}, None, 7])
        _r_v2_aq.reason_code = "RC\nX" + chr(0xD800)
        _r_md_src = _Rep_aq("m", results=[_r_v2_aq, _r_v_aq, {"id": "raw", "verdict": "FAIL"}])
        _md_out_aq = _rmd_aq(_r_md_src)
        _md_out_aq.encode("utf-8")
        self.assertNotIn(chr(0xD800), _md_out_aq)
        for _ln_aq in _md_out_aq.splitlines():
            if "C1" in _ln_aq and "违反" in _ln_aq:
                self.assertIn("designator=C1", _ln_aq)

    def test_non_mapping_or_non_object_params_rejected(self):
        from assertboard.assertion import Assertion

        with self.assertRaisesRegex(ValueError, "断言定义必须是 JSON 对象"):
            Assertion.from_dict(["not-a-dict"])  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "params 必须是 JSON 对象"):
            Assertion.from_dict({"id": "A", "kind": "k", "params": []})


class TestMakeVariantMalformedCase(unittest.TestCase):
    """边界：派生变体前需校验案例断言集，畸形输入统一报 InjectionError。"""

    def _run(self, payload):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "assertions.json").write_text(json.dumps(payload), encoding="utf-8")
            defect = inject.Defect("X", "noop", "netlist", "", lambda c: None, [])
            inject.make_variant(str(src), str(Path(tmp) / "dst"), defect)

    def test_top_level_list_rejected(self):
        from assertboard import inject

        with self.assertRaisesRegex(inject.InjectionError, "断言集顶层必须是 JSON 对象"):
            self._run([])

    def test_non_object_project_rejected(self):
        from assertboard import inject

        with self.assertRaisesRegex(inject.InjectionError, "project 必须是 JSON 对象"):
            self._run(
                {"assertions": [{"id": "A", "kind": "component_count"}], "project": []}
            )

    def test_failed_variant_leaves_no_partial_directory(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "assertions.json").write_text(json.dumps([]), encoding="utf-8")
            dst = Path(tmp) / "dst"
            defect = inject.Defect("X", "noop", "netlist", "", lambda c: None, [])
            with self.assertRaises(inject.InjectionError):
                inject.make_variant(str(src), str(dst), defect)
            self.assertFalse(dst.exists())


class TestVariantVerifyErrors(unittest.TestCase):
    """边界：回读校验函数自身抛异常时，统一包装成 InjectionError。"""

    def test_verify_exception_is_wrapped(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "assertions.json").write_text(
                json.dumps({"assertions": [{"id": "A", "kind": "component_count"}]}),
                encoding="utf-8",
            )

            def broken_verify(case):
                raise ValueError("bad shape")

            defect = inject.Defect(
                "X", "noop", "netlist", "", lambda c: None, [], verify=broken_verify
            )
            with self.assertRaisesRegex(inject.InjectionError, "回读校验失败.*ValueError"):
                inject.make_variant(str(src), str(Path(tmp) / "dst"), defect)


class TestVariantApplyErrors(unittest.TestCase):
    """边界：缺陷注入函数自身抛异常时，统一包装成 InjectionError。"""

    def test_apply_exception_is_wrapped(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "assertions.json").write_text(
                json.dumps({"assertions": [{"id": "A", "kind": "component_count"}]}),
                encoding="utf-8",
            )

            def broken_apply(case):
                raise KeyError("R1")

            defect = inject.Defect("X", "noop", "netlist", "", broken_apply, [])
            with self.assertRaisesRegex(inject.InjectionError, "注入执行失败.*KeyError"):
                inject.make_variant(str(src), str(Path(tmp) / "dst"), defect)


class TestGenerateMalformedNetlist(unittest.TestCase):
    """边界：generate 遇到畸形网表应报错退出，不打印 Python 堆栈。"""

    def test_generate_reports_unreadable_netlist(self):
        import contextlib
        import io
        from assertboard import cli

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            (case / "export").mkdir(parents=True)
            (case / "export" / "bad-netlist.net").write_text("{not json", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["generate", str(case), "--intent", "test"])
            self.assertEqual(code, 2)
            self.assertIn("网表不可读", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())


class TestBuildContextMalformedRuntimeMeta(unittest.TestCase):
    """project.upstream / production_detail_prefixes 形状错误时应安全降级。"""

    def test_malformed_upstream_and_prefixes_degrade_to_empty(self):
        from assertboard.engine import build_context

        repo = Path(__file__).resolve().parents[1]
        export_dir = repo / "cases" / "breath-led" / "export"
        netlist = sorted(export_dir.glob("*-netlist.net"))[0]
        with tempfile.TemporaryDirectory() as tmp:
            ap = Path(tmp) / "assertions.json"
            ap.write_text(
                json.dumps({
                    "case": "tmp",
                    "project": {
                        "netlist": str(netlist),
                        "export_dir": str(export_dir),
                        "upstream": 123,
                        "production_detail_prefixes": 456,
                    },
                    "assertions": [{"id": "A-1", "kind": "component_count", "params": {"min": 1}}],
                }),
                encoding="utf-8",
            )
            _, _, ctx = build_context(repo / "cases" / "breath-led", str(ap))
        self.assertEqual(ctx.runtime_upstream, {})
        self.assertEqual(ctx.runtime_detail_prefixes, [])

        # 批次 AQ：run_case 对求值器返回的非法/裸字符串 verdict 与空 ID 做契约归一，报告始终通过 validate_report
        from unittest import mock as _mock_aq
        from assertboard.assertion import Result as _Res_aq2, Verdict as _V_aq2
        from assertboard.diff import report_to_junit as _rj_aq, validate_report as _val_aq
        from assertboard.engine import run_case as _rc_aq

        with tempfile.TemporaryDirectory() as _tmp_aq:
            _root_aq = Path(_tmp_aq)
            (_root_aq / "export").mkdir()
            (_root_aq / "n.net").write_text("(export)", encoding="utf-8")
            (_root_aq / "assertions.json").write_text(
                json.dumps({
                    "project": {"netlist": "n.net", "export_dir": "export"},
                    "assertions": [
                        {"id": "T1", "kind": "k1", "description": "d1", "params": {}},
                        {"id": "T2", "kind": "k2", "description": "d2", "params": {}},
                        {"id": "T3", "kind": "k3", "description": "d3", "params": {}},
                    ],
                }),
                encoding="utf-8",
            )
            _r_bad_v = _Res_aq2("T1", "k1", "d1", _V_aq2.PASS)
            _r_bad_v.verdict = "BOGUS"  # type: ignore[assignment]
            _r_str_pass = _Res_aq2("T2", "k2", "d2", _V_aq2.PASS)
            _r_str_pass.verdict = "PASS"  # type: ignore[assignment]
            _r_empty_id = _Res_aq2("", "k3", "d3", _V_aq2.PASS, violations=99)  # type: ignore[arg-type]
            with _mock_aq.patch("assertboard.engine.evaluate", side_effect=[_r_bad_v, _r_str_pass, _r_empty_id]):
                _rep_aq = _rc_aq(str(_root_aq))
            _rep_d = _val_aq(_rep_aq.to_dict())
            self.assertEqual(_rep_d["summary"]["total"], 3)
            self.assertEqual(_rep_d["summary"]["pass"], 2)
            self.assertEqual(_rep_d["summary"]["error"], 1)
            self.assertEqual(_rep_aq.results[0].verdict, _V_aq2.ERROR)
            self.assertIn("非法判定值", _rep_aq.results[0].note)
            self.assertIs(_rep_aq.results[1].verdict, _V_aq2.PASS)
            self.assertEqual(_rep_aq.results[2].assertion_id, "T3")
            self.assertEqual(_rep_aq.results[2].violations, 99)
            _val_aq(json.loads(_rep_aq.to_json()))
            from xml.etree import ElementTree as _ET_aq
            _ET_aq.fromstring(_rj_aq(_rep_aq.to_dict()))


class TestXlsxReaderMalformed(unittest.TestCase):
    """BOM/坐标 xlsx 结构损坏时给出明确 ValueError，坏索引不崩溃。"""

    NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

    def _make(self, tmp, shared_xml, sheet_xml, *, include_sheet=True):
        import zipfile

        path = os.path.join(tmp, "book.xlsx")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("xl/sharedStrings.xml", shared_xml)
            if include_sheet:
                zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        return path

    def test_bad_shared_string_index_becomes_empty_cell(self):
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        shared = f'<sst xmlns="{self.NS}"><si><t>Designator</t></si></sst>'
        sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>oops</v></c><c r="B1"><v>ok</v></c></row>'
            "</sheetData></worksheet>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rows = read_xlsx_rows(self._make(tmp, shared, sheet))
        self.assertEqual(rows, [["", "ok"]])

    def test_cell_without_reference_follows_previous_column(self):
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        shared = f'<sst xmlns="{self.NS}"/>'
        sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row><c><v>A</v></c><c r="C1"><v>C</v></c><c><v>D</v></c></row>'
            "</sheetData></worksheet>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rows = read_xlsx_rows(self._make(tmp, shared, sheet))
        self.assertEqual(rows, [["A", "", "C", "D"]])

        # 批次 AQ：无 r 引用单元格顺移到 XFD 之后（第 16385 列）同样拒绝
        over_sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="XFD1"><v>last</v></c><c><v>overflow</v></c></row>'
            '</sheetData></worksheet>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            over_path = self._make(tmp, shared, over_sheet)
            with self.assertRaisesRegex(ValueError, "列号超出 Excel 上限"):
                read_xlsx_rows(over_path)

    def test_absurd_column_reference_raises_value_error(self):
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        shared = f'<sst xmlns="{self.NS}"/>'
        sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="XFE1"><v>1</v></c></row>'
            '</sheetData></worksheet>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make(tmp, shared, sheet)
            with self.assertRaisesRegex(ValueError, "列号超出 Excel 上限"):
                read_xlsx_rows(path)
            long_sheet = sheet.replace("XFE1", "A" * 5000 + "1")
            path = self._make(tmp, shared, long_sheet)
            with self.assertRaisesRegex(ValueError, "列号超出 Excel 上限"):
                read_xlsx_rows(path)

    def test_oversized_xml_member_rejected_before_reading(self):
        from unittest import mock

        from assertboard.evidence import xlsx_reader

        shared = f'<sst xmlns="{self.NS}"><si><t>Designator</t></si></sst>'
        sheet = f'<worksheet xmlns="{self.NS}"><sheetData/></worksheet>'
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make(tmp, shared, sheet)
            with mock.patch.object(xlsx_reader, "_MAX_XML_BYTES", 8):
                with self.assertRaisesRegex(ValueError, "内部 XML 过大"):
                    xlsx_reader.read_xlsx_rows(path)

    def test_forged_small_declared_size_cannot_bypass_actual_xml_cap(self):
        """zip 头声明的 file_size 很小但实际解压更大时，流式读取仍必须拦截。"""
        import contextlib
        import io
        from unittest import mock

        from assertboard.evidence import xlsx_reader

        class _Info:
            file_size = 4

        class _FakeZip:
            def getinfo(self, name):
                return _Info()

            def open(self, info):
                return contextlib.nullcontext(io.BytesIO(b"x" * 64))

        with mock.patch.object(xlsx_reader, "_MAX_XML_BYTES", 8):
            with self.assertRaisesRegex(ValueError, "实际解压超过上限"):
                xlsx_reader._read_xml_member(_FakeZip(), "xl/worksheets/sheet1.xml")

    def test_encrypted_or_unsupported_zip_errors_become_value_error(self):
        from unittest import mock

        from assertboard.evidence import xlsx_reader

        shared = f'<sst xmlns="{self.NS}"/>'
        sheet = f'<worksheet xmlns="{self.NS}"><sheetData/></worksheet>'
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make(tmp, shared, sheet)
            for exc in (RuntimeError("File is encrypted"), NotImplementedError("compression method")):
                with self.subTest(exc=type(exc).__name__):
                    with mock.patch.object(xlsx_reader.zipfile, "ZipFile", side_effect=exc):
                        with self.assertRaisesRegex(ValueError, "xlsx 文件不可读或结构不合法"):
                            xlsx_reader.read_xlsx_rows(path)

    def test_non_zip_missing_sheet_and_bad_xml_raise_value_error(self):
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        shared = f'<sst xmlns="{self.NS}"/>'
        with tempfile.TemporaryDirectory() as tmp:
            not_zip = os.path.join(tmp, "not-zip.xlsx")
            with open(not_zip, "wb") as f:
                f.write(b"this is not a zip")
            with self.assertRaisesRegex(ValueError, "xlsx 文件不可读或结构不合法"):
                read_xlsx_rows(not_zip)

            missing_sheet = self._make(tmp, shared, "", include_sheet=False)
            with self.assertRaisesRegex(ValueError, "xlsx 文件不可读或结构不合法"):
                read_xlsx_rows(missing_sheet)

            bad_xml = self._make(tmp, shared, "<worksheet>")
            with self.assertRaisesRegex(ValueError, "工作表不是合法 XML"):
                read_xlsx_rows(bad_xml)

    def test_sparse_wide_sheet_total_cells_capped(self):
        """少量行把列号拉到 XFD 时，不能按 行数×16384 无上限物化补齐。"""
        from unittest import mock

        from assertboard.evidence import xlsx_reader

        shared = f'<sst xmlns="{self.NS}"/>'
        wide_sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="XFD1"><v>1</v></c></row>'
            "</sheetData></worksheet>"
        )
        three_cells = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="A1"><v>1</v></c><c r="B1"><v>2</v></c>'
            '<c r="C1"><v>3</v></c></row>'
            "</sheetData></worksheet>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            wide = self._make(tmp, shared, wide_sheet)
            with mock.patch.object(xlsx_reader, "_MAX_TOTAL_CELLS", 1000):
                with self.assertRaisesRegex(ValueError, "补齐后单元格总数超过上限"):
                    xlsx_reader.read_xlsx_rows(wide)
            import zipfile

            dense = os.path.join(tmp, "dense.xlsx")
            with zipfile.ZipFile(dense, "w") as zf:
                zf.writestr("xl/sharedStrings.xml", shared)
                zf.writestr("xl/worksheets/sheet1.xml", three_cells)
            with mock.patch.object(xlsx_reader, "_MAX_TOTAL_CELLS", 2):
                with self.assertRaisesRegex(ValueError, "单元格总数超过上限"):
                    xlsx_reader.read_xlsx_rows(dense)

    def test_corrupt_deflate_member_becomes_value_error(self):
        """zip 成员压缩流损坏时统一转成 ValueError，而不是泄漏 zlib.error。"""
        import zipfile

        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        shared = f'<sst xmlns="{self.NS}"/>'
        sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="A1"><v>1</v></c></row>'
            '<row r="2"><c r="A2"><v>2</v></c></row>'
            '<row r="3"><c r="A3"><v>3</v></c></row>'
            "</sheetData></worksheet>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "corrupt.xlsx")
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("xl/sharedStrings.xml", shared)
                zf.writestr("xl/worksheets/sheet1.xml", sheet)
            with open(path, "rb") as f:
                raw = bytearray(f.read())
            name = b"xl/worksheets/sheet1.xml"
            pos = raw.find(name) + len(name)
            for i in range(pos, min(pos + 40, len(raw))):
                raw[i] ^= 0x5A
            with open(path, "wb") as f:
                f.write(raw)
            with self.assertRaisesRegex(ValueError, "xlsx 文件不可读或结构不合法"):
                read_xlsx_rows(path)


class TestInjectXlsxSetCell(unittest.TestCase):
    """缺陷注入改写 BOM/坐标单元格时，共享字符串索引与 XML 转义必须正确。"""

    NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

    def test_shared_string_index_counts_self_closing_and_text_is_escaped(self):
        import zipfile

        from assertboard.evidence.xlsx_reader import read_xlsx_dicts
        from assertboard.inject import _xlsx_set_cell_text

        shared = (
            f'<sst xmlns="{self.NS}">'
            "<si><t>Designator</t></si><si><t>Value</t></si>"
            "<si><t>R1</t></si><si><t>10k</t></si><si/>"
            "</sst>"
        )
        sheet = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c>'
            '<c r="B2" t="s"><v>3</v></c></row>'
            "</sheetData></worksheet>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bom.xlsx")
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("xl/sharedStrings.xml", shared)
                zf.writestr("xl/worksheets/sheet1.xml", sheet)
            ok = _xlsx_set_cell_text(
                path, lambda r: r.get("Designator") == "R1", "B", "4k7&<x>"
            )
            self.assertTrue(ok)
            rows = read_xlsx_dicts(path)
        self.assertEqual(rows, [{"Designator": "R1", "Value": "4k7&<x>"}])

        # 含空白行/数值型单元格时：按行 XML 区间对齐，删 R2 不误删 R1、改 R2 不误改 R1，数值格也正确转 t="s"。
        shared2 = (
            f'<sst xmlns="{self.NS}">'
            "<si><t>Designator</t></si><si><t>Value</t></si>"
            "<si><t>R1</t></si><si><t>1k</t></si><si><t>R2</t></si><si><t>2k</t></si>"
            "</sst>"
        )
        sheet2 = (
            f'<worksheet xmlns="{self.NS}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2"/></row>'
            '<row r="3"><c r="A3" t="s"><v>2</v></c><c r="B3"><v>123</v></c></row>'
            '<row r="4"><c r="A4" t="s"><v>4</v></c><c r="B4" t="s"><v>5</v></c></row>'
            "</sheetData></worksheet>"
        )

        def _write_gap(path_):
            with zipfile.ZipFile(path_, "w") as zf:
                zf.writestr("xl/sharedStrings.xml", shared2)
                zf.writestr("xl/worksheets/sheet1.xml", sheet2)
            return path_

        from assertboard.inject import _xlsx_delete_row

        with tempfile.TemporaryDirectory() as tmp2:
            p_del = _write_gap(os.path.join(tmp2, "del.xlsx"))
            rn = _xlsx_delete_row(p_del, lambda r: r.get("Designator") == "R2")
            self.assertTrue(rn)
            self.assertEqual([r["Designator"] for r in read_xlsx_dicts(p_del)], ["R1"])

            p_set = _write_gap(os.path.join(tmp2, "set.xlsx"))
            self.assertTrue(_xlsx_set_cell_text(p_set, lambda r: r.get("Designator") == "R2", "B", "9k9"))
            self.assertEqual(
                [(r["Designator"], r["Value"]) for r in read_xlsx_dicts(p_set)],
                [("R1", "123"), ("R2", "9k9")],
            )
            self.assertTrue(_xlsx_set_cell_text(p_set, lambda r: r.get("Designator") == "R1", "B", "5k1"))
            self.assertEqual(
                [(r["Designator"], r["Value"]) for r in read_xlsx_dicts(p_set)],
                [("R1", "5k1"), ("R2", "9k9")],
            )

        # 非路径参数统一抛 ValueError 而不是 AttributeError/TypeError。
        from assertboard.evidence.xlsx_reader import read_xlsx_rows as _read_xlsx_rows_ah

        with self.assertRaisesRegex(ValueError, "xlsx 路径"):
            _read_xlsx_rows_ah(10**5000)


class TestNetlistStructureValidation(unittest.TestCase):
    """网表顶层/字段结构畸形时应给出明确 ValueError，而不是 AttributeError。"""

    def test_malformed_shapes_raise_value_error_with_field_context(self):
        from assertboard.evidence import parse_netlist

        cases = [
            ([], "顶层"),
            ({"components": []}, "components"),
            ({"components": {"U1": "oops"}}, "器件"),
            ({"components": {"U1": {"props": []}}}, "props"),
            ({"components": {"U1": {"pinInfoMap": []}}}, "pinInfoMap"),
            ({"components": {"U1": {"pinInfoMap": {"1": "oops"}}}}, "引脚"),
        ]
        for payload, needle in cases:
            with self.subTest(needle=needle):
                with self.assertRaises(ValueError) as cm:
                    parse_netlist(payload)
                self.assertIn(needle, str(cm.exception))

    def test_null_fields_normalize_to_empty_not_literal_none(self):
        from assertboard.evidence import parse_netlist

        nl = parse_netlist({
            "version": None,
            "projectId": None,
            "components": {
                "u1": {
                    "props": {"Designator": "R1", "Value": None, "FootprintName": None},
                    "pinInfoMap": {
                        "1": {"number": None, "name": None, "net": None},
                        "2": {"number": "", "name": 5, "net": 3},
                    },
                }
            },
        })
        self.assertEqual(nl.version, "")
        self.assertEqual(nl.project_id, "")
        self.assertEqual(nl.components["u1"].value, "")
        self.assertEqual(nl.components["u1"].footprint_name, "")
        self.assertEqual(nl.components["u1"].pins["1"].number, "1")
        self.assertEqual(nl.components["u1"].pins["1"].name, "")
        self.assertEqual(nl.components["u1"].pins["1"].net, "")
        self.assertEqual(nl.components["u1"].pins["2"].number, "2")
        self.assertEqual(nl.components["u1"].pins["2"].name, "5")
        self.assertEqual(nl.components["u1"].pins["2"].net, "3")
        self.assertNotIn("None", nl.components["u1"].raw_props.values())

        # 非路径参数与 BOM 网表：路径类型报 ValueError，BOM 兼容 utf-8-sig；超大整数属性值不抛裸 ValueError。
        from assertboard.evidence import load_netlist as _load_nl_ah

        with self.assertRaisesRegex(ValueError, "路径"):
            _load_nl_ah([])
        with tempfile.TemporaryDirectory() as tmp:
            bp = os.path.join(tmp, "bom-netlist.net")
            with open(bp, "w", encoding="utf-8-sig") as f:
                json.dump(
                    {"components": {"u1": {"props": {"Designator": "R1"}, "pinInfoMap": {}}}},
                    f,
                )
            self.assertEqual(_load_nl_ah(bp).designators(), ["R1"])
        big_nl = parse_netlist({"components": {"u1": {"props": {"Value": 10**5000}}}})
        self.assertIsInstance(big_nl.components["u1"].value, str)
        big_nl2 = parse_netlist({"components": {"u1": {"props": {"Value": "a\ud800b"}}}})
        big_nl2.components["u1"].value.encode("utf-8")

        # 批次 AR：非 str 键（超大整数 pnum 键）与含代理键名走 _text 安全转换；pins_by_name 防非 dict pins
        nl_keys = parse_netlist({
            "components": {
                "u" + chr(0xD800): {
                    "props": {"Designator": "U1"},
                    "pinInfoMap": {10**5000: {"number": None, "net": "GND"}},
                },
            },
        })
        for _uk in nl_keys.components:
            _uk.encode("utf-8")
        for _c in nl_keys.components.values():
            for _pk in _c.pins:
                _pk.encode("utf-8")
            _c.pins = "not-a-dict"  # type: ignore[assignment]
            self.assertEqual(_c.pins_by_name("GND"), [])

    def test_load_netlist_non_utf8_and_bad_json_raise_value_error(self):
        from assertboard.evidence import load_netlist

        with tempfile.TemporaryDirectory() as tmp:
            bad_utf8 = os.path.join(tmp, "bad-utf8.net")
            with open(bad_utf8, "wb") as f:
                f.write(b"\xff\xfe\x00")
            bad_json = os.path.join(tmp, "bad-json.net")
            with open(bad_json, "w", encoding="utf-8") as f:
                f.write("{not json")
            for path in (bad_utf8, bad_json):
                with self.subTest(name=os.path.basename(path)):
                    with self.assertRaises(ValueError) as cm:
                        load_netlist(path)
                    self.assertIn("网表不可读或不是合法 JSON", str(cm.exception))


class TestGerberInspectRobustness(unittest.TestCase):
    """损坏或不可读的 Gerber 压缩包应降级为 magic_ok=False，而不是让验收崩溃。"""

    def test_truncated_zip_and_os_error_degrade_gracefully(self):
        from assertboard.evidence.production import inspect_gerber
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "broken-gerber.zip")
            with open(fake, "wb") as f:
                f.write(b"PK\x03\x04garbage")
            info = inspect_gerber(fake)
            self.assertFalse(info.magic_ok)
            self.assertEqual(info.entries, [])
            self.assertEqual(info.entry_sizes, {})

            with open(fake, "wb") as f:
                f.write(b"PK\x03\x04" + b"\x00" * 16)
            for exc in (
                OSError("disk read error"),
                RuntimeError("File is encrypted"),
                NotImplementedError("compression method"),
            ):
                with self.subTest(exc=type(exc).__name__):
                    with mock.patch(
                        "assertboard.evidence.production.zipfile.ZipFile",
                        side_effect=exc,
                    ):
                        info = inspect_gerber(fake)
                    self.assertFalse(info.magic_ok)
                    self.assertEqual(info.entries, [])


class TestVariantErrorWrapping(unittest.TestCase):
    """变体生成的文件系统异常应包装为 InjectionError 并清理半成品目录。"""

    def test_make_variant_wraps_copy_oserror_and_cleans_target(self):
        from unittest import mock

        from assertboard.inject import Defect, InjectionError, make_variant

        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "variant")
            defect = Defect(
                id="T",
                name="copy failure",
                layer="netlist",
                description="d",
                apply=lambda case: None,
            )
            with mock.patch(
                "assertboard.inject.shutil.copytree", side_effect=OSError("disk full")
            ):
                with self.assertRaises(InjectionError) as cm:
                    make_variant(str(Path(HERE).parent / "cases" / "breath-led"), dst, defect)
            self.assertIn("disk full", str(cm.exception))
            self.assertFalse(os.path.exists(dst))

    def test_make_variant_wraps_resolve_runtime_error(self):
        from unittest import mock

        from assertboard.inject import Defect, InjectionError, make_variant

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(HERE).parent / "cases" / "breath-led"
            dst = os.path.join(tmp, "variant")
            defect = Defect(
                id="T",
                name="resolve failure",
                layer="netlist",
                description="d",
                apply=lambda case: None,
            )
            real_resolve = Path.resolve

            def fake_resolve(path, *args, **kwargs):
                if path == src:
                    raise RuntimeError("symlink loop")
                return real_resolve(path, *args, **kwargs)

            with mock.patch.object(Path, "resolve", fake_resolve):
                with self.assertRaisesRegex(InjectionError, "无法解析案例路径"):
                    make_variant(str(src), dst, defect)
            self.assertFalse(os.path.exists(dst))

    def test_rewrite_variant_assertions_normalizes_missing_case(self):
        from assertboard.inject import rewrite_variant_assertions

        out = rewrite_variant_assertions(
            {"case": None, "project": {"netlist": "export/a.net"}}, "D01"
        )
        self.assertEqual(out["case"], "case+D01")
        self.assertEqual(out["project"]["netlist"], os.path.join("export", "a.net"))

    def test_variant_assertion_rewrite_preserves_nested_export_paths(self):
        from assertboard.inject import rewrite_variant_assertions
        from assertboard.quality import _rewrite_project

        project = {
            "netlist": "cases/c/export/sub/a.net",
            "pcb": "D:/work/cases/c/pcb/gerber/b.epcb2",
            "sch_dir": "cases/c/sch/Main/Sub",
        }
        out = rewrite_variant_assertions({"case": "c", "project": dict(project)}, "D01")
        self.assertEqual(out["project"]["netlist"], os.path.join("export", "sub", "a.net"))
        self.assertEqual(out["project"]["pcb"], os.path.join("pcb", "gerber", "b.epcb2"))
        self.assertEqual(out["project"]["sch_dir"], os.path.join("sch", "Main", "Sub"))

        rewritten = _rewrite_project({"case": "c", "project": dict(project)}, "variant")
        self.assertEqual(rewritten["project"]["netlist"], out["project"]["netlist"])
        self.assertEqual(rewritten["project"]["pcb"], out["project"]["pcb"])
        self.assertEqual(rewritten["project"]["sch_dir"], out["project"]["sch_dir"])

    def test_variant_assertion_rewrite_uses_innermost_anchor_and_keeps_absent_netlist(self):
        from assertboard.inject import rewrite_variant_assertions
        from assertboard.quality import _rewrite_project

        project = {
            "netlist": "D:/export/cases/c/export/sub/a.net",
            "pcb": "/tmp/pcb/project/pcb/b.epcb2",
            "sch_dir": "cases/c/sch",
        }
        out = rewrite_variant_assertions({"case": "c", "project": dict(project)}, "D01")
        self.assertEqual(out["project"]["netlist"], os.path.join("export", "sub", "a.net"))
        self.assertEqual(out["project"]["pcb"], os.path.join("pcb", "b.epcb2"))
        self.assertEqual(out["project"]["sch_dir"], "sch")

        rewritten = _rewrite_project({"case": "c", "project": dict(project)}, "variant")
        self.assertEqual(rewritten["project"]["netlist"], out["project"]["netlist"])
        self.assertEqual(rewritten["project"]["pcb"], out["project"]["pcb"])
        self.assertEqual(rewritten["project"]["sch_dir"], out["project"]["sch_dir"])

        missing = rewrite_variant_assertions(
            {"case": "c", "project": {"export_dir": "cases/c/export"}}, "D01"
        )
        self.assertNotIn("netlist", missing["project"])
        self.assertEqual(missing["project"]["export_dir"], "export")

        # 非字符串路径元信息不做 str() 强转；非法 tag 防目录穿越；孤立代理描述经 ASCII JSON 无损往返。
        from assertboard.quality import _load_assertion_set, _prepare_assertion_file

        weird = _rewrite_project(
            {"case": "c", "project": {"netlist": 10**5000, "pcb": 123, "sch_dir": "cases/c/sch"}},
            "variant",
        )
        self.assertNotIn("netlist", weird["project"])
        self.assertNotIn("pcb", weird["project"])
        self.assertEqual(weird["project"]["sch_dir"], "sch")
        with self.assertRaisesRegex(ValueError, "路径必须是非空"):
            _load_assertion_set(10**5000)

        with tempfile.TemporaryDirectory() as td:
            src_json = Path(td) / "set.json"
            src_json.write_text(
                json.dumps(
                    {
                        "project": {"netlist": "export/a.net"},
                        "assertions": [
                            {"id": "A", "kind": "component_value", "description": "d\ud800", "params": {}}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            vdir = Path(td) / "variant"
            vdir.mkdir()
            with self.assertRaises(ValueError):
                _prepare_assertion_file(str(src_json), str(vdir), "../../escaped")
            self.assertEqual(list(Path(td).glob("*.json")), [src_json])
            prep = _prepare_assertion_file(str(src_json), str(vdir), "base")
            with open(prep, encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertEqual(loaded["assertions"][0]["description"], "d\ud800")


class TestPathologicalCliAndManifestJson(unittest.TestCase):
    """病态 JSON（超深嵌套、超长整数）在 CLI 夹具与工程清单校验中必须优雅降级。"""

    def test_crosscheck_fixture_pathological_json_errors_exit_2_without_traceback(self):
        import contextlib
        import io
        from unittest import mock

        from assertboard import cli

        case_dir = Path(HERE).parent / "cases" / "breath-led"
        argv = [
            "crosscheck", str(case_dir),
            "--reviewer", "deepseek/deepseek-chat",
            "--reviewer", "zeoapi/gpt-6.2-astra",
            "--responses", "fixture.json",
        ]
        for exc in (
            RecursionError("maximum recursion depth exceeded while decoding a JSON array"),
            ValueError("Exceeds the limit (4300 digits) for integer string conversion"),
        ):
            with self.subTest(exc=type(exc).__name__):
                err = io.StringIO()
                with mock.patch("json.load", side_effect=exc):
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        # 夹具文件不存在会先被拦截，这里改为临时存在的路径并 mock json.load
                        with tempfile.TemporaryDirectory() as td:
                            fp = Path(td) / "fixture.json"
                            fp.write_text("{}", encoding="utf-8")
                            argv[-1] = str(fp)
                            code = cli.main(argv)
                self.assertEqual(code, 2)
                self.assertIn("夹具文件不是合法 JSON（数值或嵌套过深）", err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())

    def test_crosscheck_fixture_real_deep_json_exits_2_without_traceback(self):
        import contextlib
        import io

        from assertboard import cli

        case_dir = Path(HERE).parent / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "deep.json"
            fp.write_text("[" * 3000 + "]" * 3000, encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = cli.main([
                    "crosscheck", str(case_dir),
                    "--reviewer", "deepseek/deepseek-chat",
                    "--reviewer", "zeoapi/gpt-6.2-astra",
                    "--responses", str(fp),
                ])
            self.assertEqual(code, 2)
            # 不同 Python 版本对 3000 层嵌套的处理不同：可能触发 RecursionError，
            # 也可能解析成功后在顶层类型校验处拒绝。两者都必须给出可读错误且无 traceback。
            self.assertTrue(
                "错误: 夹具文件" in err.getvalue() or "错误: 夹具顶层" in err.getvalue(),
                err.getvalue(),
            )
            self.assertNotIn("Traceback", err.getvalue())

    def test_validate_manifest_pathological_json_marks_invalid(self):
        from unittest import mock

        from assertboard.evidence import format_check

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "project.eprj3"
            path.write_text("{}", encoding="utf-8")
            for exc in (
                RecursionError("maximum recursion depth exceeded"),
                ValueError("Exceeds the limit (4300 digits) for integer string conversion"),
            ):
                with self.subTest(exc=type(exc).__name__):
                    with mock.patch.object(format_check.json, "loads", side_effect=exc):
                        entry = format_check._validate_manifest(path)
                    self.assertEqual(entry["status"], "invalid")
                    self.assertEqual(entry["problems"][0]["code"], "MANIFEST_NOT_JSON")

            path.write_text("[" * 3000 + "]" * 3000, encoding="utf-8")
            entry = format_check._validate_manifest(path)
            self.assertEqual(entry["status"], "invalid")
            self.assertEqual(entry["problems"][0]["code"], "MANIFEST_NOT_JSON")


class TestVacuousPassGuards(unittest.TestCase):
    """证据为零或几何未知时不得真空 PASS，也不得把非有限几何误报为板子缺陷。"""

    @staticmethod
    def _a(kind: str, params: dict) -> Assertion:
        return Assertion(id="T-GUARD", kind=kind, description=kind, params=params, source="test")

    @staticmethod
    def _ctx_board(board):
        ctx = E.Context(
            case_dir=".",
            netlist_path=os.path.join(HERE, "no-such-netlist.net"),
            export_dir=".",
            pcb_path="synthetic.epcb2",
        )
        ctx._pcb = board
        ctx._pcb_loaded = True
        return ctx

    def test_via_pad_clearance_non_finite_pad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbVia

        pad = PcbPad("U1", "1", "GND", 40.0, 0.0, 20.0, 20.0, 1, angle_deg=float("nan"))
        via = PcbVia(net="SIG", x_mil=0.0, y_mil=0.0, hole_mil=10.0, diameter_mil=20.0, record_id="v1")
        board = PcbBoard("x.epcb2", pads=[pad], vias=[via])
        result = E.evaluate(self._a("pcb_via_pad_clearance", {"min_clearance_mm": 0.3}), self._ctx_board(board))
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(result.violations, [])

    def test_track_pad_clearance_non_finite_angle_and_empty_layer_filter(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack

        track = PcbTrack("SIG", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")
        bad_pad = PcbPad("U1", "1", "GND", 100.0, 30.0, 20.0, 20.0, 1, angle_deg=float("nan"))
        r_nan = E.evaluate(
            self._a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2}),
            self._ctx_board(PcbBoard("x.epcb2", tracks=[track], pads=[bad_pad])),
        )
        self.assertEqual(r_nan.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r_nan.violations, [])

        pad = PcbPad("U1", "1", "GND", 100.0, 30.0, 20.0, 20.0, 1)
        r_layer = E.evaluate(
            self._a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2, "layer_ids": [2]}),
            self._ctx_board(PcbBoard("x.epcb2", tracks=[track], pads=[pad])),
        )
        self.assertEqual(r_layer.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("指定层", r_layer.note)

    def test_solder_mask_bridge_all_same_net_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad

        comp = PcbComponent("U1", 0.0, 0.0, 0.0, 1)
        pads = [PcbPad("U1", str(i), "GND", i * 30.0, 0.0, 20.0, 20.0, 1) for i in range(6)]
        board = PcbBoard("x.epcb2", components={"U1": comp}, pads=pads)
        result = E.evaluate(
            self._a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.2}),
            self._ctx_board(board),
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(result.violations, [])

    def test_slot_cutout_clearance_without_copper_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard

        cutouts = [{"name": "SLOT1", "x_min_mm": 10.0, "y_min_mm": 10.0, "x_max_mm": 20.0, "y_max_mm": 12.0}]
        result = E.evaluate(
            self._a("pcb_slot_and_board_cutout_clearance", {"cutouts": cutouts, "min_clearance_mm": 0.5}),
            self._ctx_board(PcbBoard("x.epcb2")),
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)

    def test_height_zone_without_mapped_component_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent

        board = PcbBoard("x.epcb2", components={"C1": PcbComponent("C1", 10.0, 10.0, 0.0, 1)})
        zones = [{"name": "LOW", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 20, "y_max_mm": 20, "max_height_mm": 2.0}]
        result = E.evaluate(
            self._a("pcb_component_height_zone", {"zones": zones, "heights_mm": {"C9": 1.0}}),
            self._ctx_board(board),
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)

    def test_antenna_guard_unknown_track_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack

        pads = [
            PcbPad("Y1", "1", "XTAL_I", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("Y1", "2", "XTAL_O", 200.0, 100.0, 20.0, 20.0, 1),
        ]
        track = PcbTrack("SPI_CLK", 2, 6.0, 0.0, 300.0, 300.0, 300.0, source_geometry_known=False)
        board = PcbBoard("x.epcb2", pads=pads, tracks=[track])
        result = E.evaluate(
            self._a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"]}),
            self._ctx_board(board),
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)

    def test_stub_trace_without_tracks_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack

        empty = E.evaluate(
            self._a("pcb_stub_trace_max_length", {"nets": ["HS_P"], "max_stub_mm": 0.5}),
            self._ctx_board(PcbBoard("x.epcb2", pads=[PcbPad("U1", "1", "HS_P", 0.0, 0.0, 20.0, 20.0, 1)])),
        )
        self.assertEqual(empty.verdict, Verdict.UNVERIFIABLE)

        pads = [
            PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1),
        ]
        track = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 300.0, 100.0, record_id="main")
        partial = E.evaluate(
            self._a("pcb_stub_trace_max_length", {"nets": ["HS_P", "MISSING"], "max_stub_mm": 0.5}),
            self._ctx_board(PcbBoard("x.epcb2", pads=pads, tracks=[track])),
        )
        self.assertEqual(partial.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("MISSING", partial.note)

    def test_pad_to_pad_clearance_without_comparable_pairs_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad

        same_net = [
            PcbPad("U1", "1", "GND", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U1", "2", "GND", 160.0, 100.0, 20.0, 20.0, 1),
        ]
        r_same = E.evaluate(
            self._a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.5}),
            self._ctx_board(PcbBoard("x.epcb2", pads=same_net)),
        )
        self.assertEqual(r_same.verdict, Verdict.UNVERIFIABLE)

        nan_pads = [
            PcbPad("U1", "1", "N1", 100.0, 100.0, 20.0, 20.0, 1, angle_deg=float("nan")),
            PcbPad("U1", "2", "N2", 160.0, 100.0, 20.0, 20.0, 1),
        ]
        r_nan = E.evaluate(
            self._a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.5}),
            self._ctx_board(PcbBoard("x.epcb2", pads=nan_pads)),
        )
        self.assertEqual(r_nan.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r_nan.violations, [])

    def test_layer_copper_balance_below_min_total_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbTrack

        board = PcbBoard(
            "x.epcb2",
            tracks=[
                PcbTrack("A", 1, 6.0, 0.0, 0.0, 10.0, 0.0),
                PcbTrack("B", 2, 6.0, 0.0, 0.0, 10.0, 0.0),
            ],
        )
        result = E.evaluate(
            self._a("pcb_layer_copper_usage_balance", {"layer_pairs": [[1, 2]], "min_total_length_mm": 5.0}),
            self._ctx_board(board),
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)

    def test_net_single_pin_orphan_empty_netlist_is_unverifiable(self):
        with tempfile.TemporaryDirectory() as td:
            netlist = os.path.join(td, "empty.net")
            with open(netlist, "w", encoding="utf-8") as f:
                f.write('{"version": "5", "components": {}}')
            ctx = E.Context(
                case_dir=td,
                netlist_path=netlist,
                export_dir=td,
                pcb_path="synthetic.epcb2",
            )
            ctx._pcb = None
            ctx._pcb_loaded = True
            result = E.evaluate(self._a("net_single_pin_orphan_check", {}), ctx)
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)


class TestParamSanityGuards(unittest.TestCase):
    """非有限/溢出/错误类型参数不得让比较式静默通过；深层与循环参数不得崩溃。"""

    @staticmethod
    def _a(kind: str, params: dict) -> Assertion:
        return Assertion(id="T-PARAM", kind=kind, description=kind, params=params, source="test")

    @staticmethod
    def _ctx_board(board):
        ctx = E.Context(
            case_dir=".",
            netlist_path=os.path.join(HERE, "no-such-netlist.net"),
            export_dir=".",
            pcb_path="synthetic.epcb2",
        )
        ctx._pcb = board
        ctx._pcb_loaded = True
        return ctx

    def test_nan_tolerance_and_thresholds_are_error_not_pass(self):
        from assertboard.evidence.pcb import PcbBoard, PcbVia

        via = PcbVia(net="VCC", x_mil=0.0, y_mil=0.0, hole_mil=10.0, diameter_mil=20.0)
        ctx = self._ctx_board(PcbBoard("x.epcb2", vias=[via]))
        base = {"min_hole_mm": 0.2, "min_diameter_mm": 0.4}
        self.assertEqual(
            E.evaluate(self._a("pcb_via_size", base), ctx).verdict,
            Verdict.PASS,
        )
        for field in ("min_hole_mm", "min_diameter_mm"):
            with self.subTest(field=field):
                params = {**base, field: float("nan")}
                result = E.evaluate(self._a("pcb_via_size", params), ctx)
                self.assertEqual(result.verdict, Verdict.ERROR)
                self.assertIn("非有限", result.note)
        for field in ("min_hole_mm", "min_diameter_mm"):
            with self.subTest(field=field, value="string-nan"):
                params = {**base, field: "nan"}
                result = E.evaluate(self._a("pcb_via_size", params), ctx)
                self.assertEqual(result.verdict, Verdict.ERROR)
                self.assertIn("参数校验失败", result.note)

    def test_nested_non_finite_and_huge_int_params_are_error(self):
        ctx = self._ctx_board(None)
        for bad in (float("nan"), float("inf"), float("-inf"), 10**400):
            with self.subTest(bad=repr(bad)):
                result = E.evaluate(
                    self._a("pcb_stackup_thickness", {"range_mm": [1.0, bad]}),
                    ctx,
                )
                self.assertEqual(result.verdict, Verdict.ERROR)
                self.assertIn("range_mm", result.note)

        # 批次 AG：超过 4300 位整数转换上限的参数值/键名不得在预检 repr/str 时抛 ValueError
        from unittest import mock

        from assertboard.evaluators import _non_finite_param_error

        r_huge_val = E.evaluate(
            self._a("pcb_stackup_thickness", {"range_mm": [1.0, 10**5000]}),
            ctx,
        )
        self.assertEqual(r_huge_val.verdict, Verdict.ERROR)
        self.assertIn("非有限", r_huge_val.note)
        self.assertIsNone(_non_finite_param_error({10**5000: "ok"}))
        self.assertIsNotNone(_non_finite_param_error({10**5000: float("nan")}))

        class _BadStrError(RuntimeError):
            def __str__(self):
                raise ValueError("broken __str__")

        def _raise_bad_str(assertion, context):
            raise _BadStrError()

        with mock.patch.dict(E._EVALUATORS, {"pcb_stackup_thickness": _raise_bad_str}):
            r_bad_exc = E.evaluate(
                self._a("pcb_stackup_thickness", {"range_mm": [1.0, 2.0]}),
                ctx,
            )
        self.assertEqual(r_bad_exc.verdict, Verdict.ERROR)
        self.assertIn("求值异常", r_bad_exc.note)

    def test_deep_and_cyclic_params_do_not_crash_or_pass(self):
        ctx = self._ctx_board(None)
        deep: object = 1.0
        for _ in range(3000):
            deep = [deep]
        r_deep = E.evaluate(
            self._a("pcb_stackup_thickness", {"range_mm": [1, 2], "extra": deep}),
            ctx,
        )
        self.assertEqual(r_deep.verdict, Verdict.UNVERIFIABLE)

        cyclic: dict = {"range_mm": [1, 2]}
        cyclic["self"] = cyclic
        r_cycle = E.evaluate(self._a("pcb_stackup_thickness", cyclic), ctx)
        self.assertEqual(r_cycle.verdict, Verdict.UNVERIFIABLE)


class TestBlankEvidenceGuards(unittest.TestCase):
    """空 PCB / 空网表 / 全过滤场景不得以“核对 0 个对象”真空 PASS。"""

    @staticmethod
    def _blank_board():
        from assertboard.evidence.pcb import PcbBoard

        return PcbBoard(
            "blank.epcb2",
            outline_points=[(0.0, 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
        )

    def _ctx(self, board, netlist_json: dict | None = None):
        from assertboard.evidence.netlist import parse_netlist

        td = tempfile.mkdtemp(prefix="ab-blank-")
        nl_path = os.path.join(td, "test.net")
        with open(nl_path, "w", encoding="utf-8") as fh:
            json.dump(netlist_json or {"version": "5", "components": {}}, fh)
        ctx = E.Context(case_dir=td, netlist_path=nl_path, export_dir=td, pcb_path="synthetic.epcb2")
        ctx.netlist = parse_netlist(netlist_json or {"version": "5", "components": {}})
        ctx.netlist_error = ""
        ctx._pcb = board
        ctx._pcb_loaded = True
        return ctx

    def test_blank_board_and_empty_netlist_are_unverifiable(self):
        from assertboard.llm.prompt import KIND_SPECS

        kinds = [
            "pcb_net_sync",
            "pcb_net_routed",
            "pcb_parse_integrity",
            "pcb_component_inside_board",
            "pcb_via_size",
            "pcb_via_to_via_clearance",
            "net_no_short_between_rails",
            "pcb_net_via_count_limit",
        ]
        ctx = self._ctx(self._blank_board())
        for kind in kinds:
            with self.subTest(kind=kind):
                params = KIND_SPECS[kind]["example"]["params"]
                r = E.evaluate(Assertion(id="T-BLANK", kind=kind, description=kind, params=params, source="test"), ctx)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, f"{kind}: note={r.note} ev={r.evidence}")

    def test_via_clearance_zero_pairs_and_nan_geometry(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbVia

        vias = [
            PcbVia("N1", 100.0, 100.0, 12.0, 24.0, record_id="v1"),
            PcbVia("N1", 200.0, 100.0, 12.0, 24.0, record_id="v2"),
        ]
        b_same = PcbBoard("same.epcb2", vias=vias)
        r_same = E.evaluate(
            Assertion(
                id="T-V2V",
                kind="pcb_via_to_via_clearance",
                description="diff_net_only with all same-net vias",
                params={"min_hole_wall_mm": 0.25, "diff_net_only": True},
                source="test",
            ),
            self._ctx(b_same),
        )
        self.assertEqual(r_same.verdict, Verdict.UNVERIFIABLE)

        b_nan_via = PcbBoard("nan-via.epcb2", vias=[PcbVia("N1", 0.0, 0.0, float("nan"), 20.0)])
        r_nan_via = E.evaluate(
            Assertion(
                id="T-VSIZE",
                kind="pcb_via_size",
                description="NaN via hole",
                params={"min_hole_mm": 0.2, "min_diameter_mm": 0.4},
                source="test",
            ),
            self._ctx(b_nan_via),
        )
        self.assertEqual(r_nan_via.verdict, Verdict.UNVERIFIABLE)

        b_nan_pad = self._blank_board()
        b_nan_pad.pads.append(PcbPad("U1", "1", "VCC", float("nan"), 0.0, 20.0, 20.0, 1))
        r_nan_pad = E.evaluate(
            Assertion(
                id="T-CIB",
                kind="pcb_component_inside_board",
                description="NaN pad coordinate",
                params={},
                source="test",
            ),
            self._ctx(b_nan_pad),
        )
        self.assertEqual(r_nan_pad.verdict, Verdict.UNVERIFIABLE)

    def test_rails_partially_missing_is_unverifiable(self):
        from assertboard.evidence.netlist import Component, Netlist, Pin

        comp = Component(
            unique_id="u1",
            designator="U1",
            value="",
            supplier_part="",
            supplier_footprint="",
            footprint_name="",
            device_name="U1",
            manufacturer="",
            manufacturer_part="",
            part_class="",
            pins={"1": Pin("1", "1", "3V3"), "2": Pin("2", "2", "GND")},
        )
        nl = {"version": "5", "components": {}}  # placeholder for _ctx; override below
        ctx = self._ctx(self._blank_board(), nl)
        ctx.netlist = Netlist(version="5", project_id="p", components={"u1": comp}, raw={})
        r = E.evaluate(
            Assertion(
                id="T-RAIL",
                kind="net_no_short_between_rails",
                description="missing 1V8 rail",
                params={"rails": ["3V3", "GND", "1V8"]},
                source="test",
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("1V8", r.note)


class TestNanGeometryGuards(unittest.TestCase):
    """几何字段为 NaN/Infinity 时不得静默 PASS，也不得误报为普通 FAIL。"""

    @staticmethod
    def _a(kind: str, params: dict) -> Assertion:
        return Assertion(id="T-NAN", kind=kind, description=kind, params=params, source="test")

    @staticmethod
    def _ctx(board, netlist_json=None):
        ctx = E.Context(
            case_dir=".",
            netlist_path=os.path.join(HERE, "no-such-netlist.net"),
            export_dir=".",
            pcb_path="synthetic.epcb2",
        )
        ctx._pcb = board
        ctx._pcb_loaded = True
        if netlist_json is not None:
            from assertboard.evidence.netlist import parse_netlist

            td = tempfile.mkdtemp(prefix="ab-nan-nl-")
            nl_path = os.path.join(td, "test.net")
            with open(nl_path, "w", encoding="utf-8") as fh:
                json.dump(netlist_json, fh)
            ctx.netlist_path = nl_path
            ctx.netlist = parse_netlist(netlist_json)
            ctx.netlist_error = ""
        return ctx

    @staticmethod
    def _blank_board(**kwargs):
        from assertboard.evidence.pcb import PcbBoard

        return PcbBoard(
            "nan-geom.epcb2",
            outline_points=[(0.0, 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            **kwargs,
        )

    def test_board_size_nan_outline_is_unverifiable(self):
        b = self._blank_board()
        b.outline_points = [(float("nan"), 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0)]
        r = E.evaluate(
            self._a("pcb_board_size", {"width_mm": 40.0, "height_mm": 30.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_component_inside_board_degenerate_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[PcbPad("U1", "1", "", 500.0, 500.0, 20.0, 20.0, 1)],
        )
        b.outline_points = [(500.0, 500.0), (500.0, 500.0), (500.0, 500.0)]
        r = E.evaluate(self._a("pcb_component_inside_board", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("退化", r.note)

    def test_cpl_match_nan_pcb_or_cpl_values_never_pass(self):
        from assertboard.evidence.pcb import PcbComponent
        from assertboard.evidence.production import CplRow

        row = CplRow(
            designator="U1", footprint="", mid_x="1.0", mid_y="1.0",
            pad_x="", pad_y="", layer="Top", rotation="0",
        )
        b_nan_pcb = self._blank_board(components={"U1": PcbComponent("U1", float("nan"), float("nan"), 0.0, 1)})
        ctx = self._ctx(b_nan_pcb)
        ctx._cpl = [row]
        r_pcb = E.evaluate(self._a("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
        self.assertEqual(r_pcb.verdict, Verdict.UNVERIFIABLE)

        b_finite = self._blank_board(components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)})
        ctx2 = self._ctx(b_finite)
        ctx2._cpl = [
            CplRow(
                designator="U1", footprint="", mid_x="nan", mid_y="nan",
                pad_x="", pad_y="", layer="Top", rotation="0",
            )
        ]
        r_cpl = E.evaluate(self._a("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx2)
        self.assertEqual(r_cpl.verdict, Verdict.FAIL)

    def test_cpl_match_unparseable_layer_or_rotation_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent
        from assertboard.evidence.production import CplRow

        b = self._blank_board(components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)})
        for layer, rotation in (("T", "abc"), ("L1", "0"), ("", "0")):
            with self.subTest(layer=layer, rotation=rotation):
                ctx = self._ctx(b)
                ctx._cpl = [
                    CplRow(
                        designator="U1", footprint="", mid_x="2.54", mid_y="2.54",
                        pad_x="", pad_y="", layer=layer, rotation=rotation,
                    )
                ]
                r = E.evaluate(self._a("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
                self.assertNotIn("求值异常", r.note or "")

    def test_crosstalk_and_diff_pair_nan_tracks_are_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        nan = float("nan")
        b = self._blank_board(
            tracks=[
                PcbTrack("CLK", 16, 8.0, nan, nan, nan, nan, record_id="t1"),
                PcbTrack("DATA", 16, 8.0, nan, nan, nan, nan, record_id="t2"),
            ]
        )
        r = E.evaluate(
            self._a(
                "pcb_parallel_crosstalk_3w",
                {"nets": ["CLK", "DATA"], "min_parallel_run_mm": 2.0, "min_center_w_factor": 3.0, "layer_ids": [16]},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        b2 = self._blank_board(
            tracks=[
                PcbTrack("HS_P", 16, 8.0, nan, nan, nan, nan, record_id="t1"),
                PcbTrack("HS_N", 16, 8.0, nan, nan, nan, nan, record_id="t2"),
            ]
        )
        r2 = E.evaluate(
            self._a(
                "pcb_diff_pair_coupling_and_split",
                {
                    "positive_net": "HS_P", "negative_net": "HS_N",
                    "gap_range_mm": [0.12, 0.25], "layer_ids": [16],
                    "reference_net": "GND", "reference_layer_id": 15, "max_split_gap_mm": 0.2,
                },
            ),
            self._ctx(b2),
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)

    def test_keepout_nan_geometry_accumulates_uncertain(self):
        from assertboard.evidence.pcb import (
            PcbArc, PcbComponent, PcbKeepout, PcbPad, PcbPour, PcbTrack, PcbVia,
        )

        nan = float("nan")
        b = self._blank_board(
            components={"U1": PcbComponent("U1", nan, nan, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", nan, nan, nan, nan, 1)],
            vias=[PcbVia("VCC", nan, nan, 10.0, 20.0, record_id="v1")],
            tracks=[PcbTrack("VCC", 1, nan, nan, nan, nan, nan, record_id="t1")],
            arcs=[PcbArc("VCC", 1, nan, nan, nan, nan, nan, 90.0, record_id="a1")],
            pours=[PcbPour("GND", 1, polygons=[[(nan, nan), (0.0, 0.0), (100.0, 0.0)]], record_id="p1")],
            keepouts=[
                PcbKeepout(
                    record_id="k1", name="KO1", layer_id=1,
                    prohibit_types=("COMPONENT", "VIA", "TRACK", "COPPER"),
                    polygons=[[(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]],
                )
            ],
        )
        r = E.evaluate(self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("待复核", r.note)

    def test_via_track_clearance_distance_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[PcbTrack("HV", 1, 10.0, -1.5e308, 0.0, 1.5e308, 0.0, record_id="t1")],
            vias=[PcbVia("LV", 0.0, 0.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r = E.evaluate(
            self._a("pcb_via_track_clearance", {"via_net": "LV", "track_net": "HV", "min_clearance_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("距离计算非有限", r.note)

    def test_creepage_hv_clearance_nan_distance_is_unverifiable_not_zero_violation(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        b = self._blank_board(
            pads=[PcbPad("U1", "1", "HV", 1e307, 1.7e308, 1.5e308, 1.7e308, 1)],
            vias=[PcbVia("LV", -1.7e308, -1e308, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r = E.evaluate(
            self._a(
                "pcb_creepage_hv_clearance",
                {"hv_nets": ["HV"], "lv_nets": ["LV"], "min_clearance_mm": 0.5},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("无法计算", r.note)

    def test_keepout_zone_via_boundary_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbKeepout, PcbVia

        b = self._blank_board(
            vias=[PcbVia("GND", -1.5e308, 0.5, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            keepouts=[
                PcbKeepout(
                    record_id="k1", name="KO1", layer_id=1,
                    prohibit_types=("VIA",),
                    polygons=[[
                        (1.5e308, 0.0), (1.7e308, 0.0),
                        (1.7e308, 1.0), (1.5e308, 1.0),
                    ]],
                )
            ],
        )
        r = E.evaluate(self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("非有限", r.note)

    def test_keepout_invalid_polygon_coordinates_is_unverifiable_not_error(self):
        from assertboard.evidence.pcb import PcbKeepout

        nan = float("nan")
        b = self._blank_board(
            keepouts=[
                PcbKeepout(
                    record_id="k1", name="KO1", layer_id=1,
                    prohibit_types=("COMPONENT", "VIA", "TRACK", "COPPER"),
                    polygons=[[(nan, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]],
                )
            ]
        )
        r = E.evaluate(self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("非有限坐标", r.note)

    def test_mounting_hole_clearance_nan_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbTrack, PcbVia

        nan = float("nan")
        b = self._blank_board(
            pads=[PcbPad("H1", "1", "GND", 2000.0, 2000.0, 120.0, 120.0, 12, hole_mil=120.0)],
            components={"U1": PcbComponent("U1", nan, nan, 0.0, 1)},
            tracks=[PcbTrack("VCC", 1, 10.0, nan, nan, nan, nan, record_id="t1")],
            vias=[PcbVia("VCC", nan, nan, 10.0, 20.0, record_id="v1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_mounting_hole_clearance",
                {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_mounting_hole_clearance_malformed_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad

        b = PcbBoard(
            "bad-hole.epcb2",
            outline_points=[(0.0, 0.0), ("oops", 0.0), (4000.0, 4000.0), (0.0, 4000.0)],
            pads=[PcbPad("H1", "1", "GND", 2000.0, 2000.0, 120.0, 120.0, 12, hole_mil=120.0)],
        )
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_acid_trap_extreme_coordinates_are_unverifiable_not_false_pass(self):
        from assertboard.evidence.pcb import PcbTrack

        params = {"min_angle_deg": 85}
        b_overflow = self._blank_board(
            tracks=[PcbTrack("SIG", 1, 10.0, -1e308, 0.0, 1e308, 0.0, record_id="t1")]
        )
        self.assertEqual(
            E.evaluate(self._a("pcb_acid_trap_acute_angle", params), self._ctx(b_overflow)).verdict,
            Verdict.UNVERIFIABLE,
        )
        b_big = self._blank_board(
            tracks=[
                PcbTrack("SIG", 1, 10.0, -5e306, 0.0, 5e306, 0.0, record_id="t1"),
                PcbTrack("SIG", 1, 10.0, 5e306, 0.0, 5e306, 5e306, record_id="t2"),
            ]
        )
        # 方向向量先归一化后再点积，5e306 直角可精确算得 90°（不再因平方溢出判 UNVERIFIABLE）。
        self.assertEqual(
            E.evaluate(self._a("pcb_acid_trap_acute_angle", params), self._ctx(b_big)).verdict,
            Verdict.PASS,
        )
        b_vec_overflow = self._blank_board(
            tracks=[
                PcbTrack("SIG", 1, 10.0, -1e308, 0.0, 1e308, 0.0, record_id="t1"),
                PcbTrack("SIG", 1, 10.0, 1e308, 0.0, 1e308, 1e308, record_id="t2"),
            ]
        )
        self.assertEqual(
            E.evaluate(self._a("pcb_acid_trap_acute_angle", params), self._ctx(b_vec_overflow)).verdict,
            Verdict.UNVERIFIABLE,
        )

    def test_pad_to_pad_and_solder_mask_nan_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        pads = [
            PcbPad("U1", str(k), "VCC" if k % 2 else "GND", 1000.0 + 100.0 * k, 1000.0,
                   20.0, 20.0, 1, angle_deg=float("nan") if k == 3 else 0.0)
            for k in range(1, 7)
        ]
        b = self._blank_board(pads=pads)
        r1 = E.evaluate(self._a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.15}), self._ctx(b))
        self.assertEqual(r1.verdict, Verdict.UNVERIFIABLE)
        r2 = E.evaluate(self._a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.15}), self._ctx(b))
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)

        pads_hole = [
            PcbPad("U1", str(k), "VCC" if k % 2 else "GND", 1000.0 + 100.0 * k, 1000.0,
                   20.0, 20.0, 1, hole_mil=float("nan") if k == 6 else 0.0)
            for k in range(1, 7)
        ]
        b_hole = self._blank_board(pads=pads_hole)
        r3 = E.evaluate(
            self._a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.15, "min_pin_count": 5}),
            self._ctx(b_hole),
        )
        self.assertEqual(r3.verdict, Verdict.UNVERIFIABLE)

    def test_decoupling_cap_distance_nan_pad_is_unverifiable_not_false_fail(self):
        from assertboard.evidence.netlist import Component, Netlist, Pin
        from assertboard.evidence.pcb import PcbPad

        def _comp(uid, des, value, pin_map):
            return Component(
                unique_id=uid, designator=des, value=value, supplier_part="C1",
                supplier_footprint="0603", footprint_name="0603", device_name=des,
                manufacturer="", manufacturer_part="", part_class="",
                pins={k: Pin(number=k, name=k, net=v) for k, v in pin_map.items()},
            )

        nl = Netlist(
            version="5", project_id="p", raw={},
            components={
                "g1": _comp("g1", "U1", "MCU", {"8": "3V3", "4": "GND"}),
                "g2": _comp("g2", "C1", "100nF", {"1": "3V3", "2": "GND"}),
            },
        )
        b = self._blank_board(pads=[
            PcbPad("U1", "8", "3V3", 500.0, 500.0, 20.0, 20.0, 1),
            PcbPad("C1", "1", "3V3", float("nan"), 500.0, 20.0, 20.0, 1),
        ])
        ctx = self._ctx(b)
        ctx.netlist = nl
        ctx.netlist_error = ""
        r = E.evaluate(
            self._a("decoupling_cap_present", {
                "designator": "U1", "power_pin": "8", "power_net": "3V3", "gnd_net": "GND",
                "cap_range_f": [8e-8, 1.2e-7], "max_distance_mm": 3.0,
            }),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_ldo_buck_in_out_caps_nan_pad_is_unverifiable_not_false_fail(self):
        from assertboard.evidence.netlist import Component, Netlist, Pin
        from assertboard.evidence.pcb import PcbPad

        def _comp(uid, des, value, pin_map):
            return Component(
                unique_id=uid, designator=des, value=value, supplier_part="C1",
                supplier_footprint="0603", footprint_name="0603", device_name=des,
                manufacturer="", manufacturer_part="", part_class="",
                pins={k: Pin(number=k, name=k, net=v) for k, v in pin_map.items()},
            )

        nl = Netlist(
            version="5", project_id="p", raw={},
            components={
                "g1": _comp("g1", "U1", "LDO", {"1": "VIN", "2": "GND", "5": "VOUT"}),
                "g2": _comp("g2", "C1", "10uF", {"1": "VIN", "2": "GND"}),
                "g3": _comp("g3", "C2", "10uF", {"1": "VOUT", "2": "GND"}),
            },
        )
        b = self._blank_board(pads=[
            PcbPad("U1", "1", "VIN", 500.0, 500.0, 20.0, 20.0, 1),
            PcbPad("C1", "1", "VIN", float("nan"), 500.0, 20.0, 20.0, 1),
            PcbPad("U1", "5", "VOUT", 600.0, 500.0, 20.0, 20.0, 1),
            PcbPad("C2", "1", "VOUT", 650.0, 500.0, 20.0, 20.0, 1),
        ])
        ctx = self._ctx(b)
        ctx.netlist = nl
        ctx.netlist_error = ""
        r = E.evaluate(
            self._a("ldo_buck_in_out_caps", {
                "regulator": "U1", "vin_net": "VIN", "vout_net": "VOUT", "gnd_net": "GND",
                "cap_range_f": [1e-6, 1e-4], "max_distance_mm": 3.0,
            }),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_esd_tvs_distance_nan_pad_is_unverifiable_not_false_fail(self):
        from assertboard.evidence.netlist import Component, Netlist, Pin
        from assertboard.evidence.pcb import PcbPad

        def _comp(uid, des, pin_map):
            return Component(
                unique_id=uid, designator=des, value=des, supplier_part="C1",
                supplier_footprint="0603", footprint_name="0603", device_name=des,
                manufacturer="", manufacturer_part="", part_class="",
                pins={k: Pin(number=k, name=k, net=v) for k, v in pin_map.items()},
            )

        nl = Netlist(
            version="5", project_id="p", raw={},
            components={
                "g1": _comp("g1", "J1", {"1": "USB_DP", "2": "GND"}),
                "g2": _comp("g2", "D1", {"1": "USB_DP", "2": "GND"}),
            },
        )
        b = self._blank_board(pads=[
            PcbPad("J1", "1", "USB_DP", float("nan"), 200.0, 20.0, 20.0, 1),
            PcbPad("J1", "2", "GND", 220.0, 200.0, 20.0, 20.0, 1),
            PcbPad("D1", "1", "USB_DP", 300.0, 200.0, 20.0, 20.0, 1),
            PcbPad("D1", "2", "GND", 320.0, 200.0, 20.0, 20.0, 1),
        ])
        ctx = self._ctx(b)
        ctx.netlist = nl
        ctx.netlist_error = ""
        r = E.evaluate(
            self._a("esd_tvs_protection_present", {
                "nets": ["USB_DP"], "gnd_net": "GND",
                "esd_designators": ["D1"], "connector_designator": "J1", "max_distance_mm": 5.0,
            }),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_connectivity_analysis_handles_bad_geometry_types(self):
        from assertboard.evidence.connectivity import analyze_net
        from assertboard.evidence.pcb import PcbPad, PcbTrack, PcbVia

        b = self._blank_board(
            pads=[
                PcbPad("U1", "1", "A", "bad", 0.0, 10.0, 10.0, 1),
                PcbPad("U2", "1", "A", 500.0, 500.0, 10.0, 10.0, 1),
            ],
            tracks=[PcbTrack("A", 1, 10.0, "bad", 0.0, 100.0, 0.0, record_id="t1")],
            vias=[PcbVia("A", "bad", 0.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        net = analyze_net(b, "A")
        self.assertEqual(net.pads, [("U1", "1"), ("U2", "1")])
        self.assertTrue(net.uncertain)
        b2 = self._blank_board(
            pads=[PcbPad("U1", "1", "A", 10**400, 0.0, 10.0, 10.0, 1)],
        )
        net2 = analyze_net(b2, "A")
        self.assertEqual(net2.pads, [("U1", "1")])

    def test_bad_type_geometry_properties_return_nan_or_none(self):
        import math as _math

        from assertboard.evidence.pcb import PcbComponent, PcbPad

        pad = PcbPad("U1", "1", "", 0.0, 0.0, "bad", 20.0, 1)
        self.assertTrue(_math.isnan(pad.radius_mil))
        comp = PcbComponent("U1", "bad", "bad", 0.0, 1)
        self.assertTrue(_math.isnan(comp.x_mm))
        self.assertTrue(_math.isnan(comp.y_mm))
        b = self._blank_board()
        b.outline_points = [("bad", 0.0), (100.0, 100.0)]
        self.assertIsNone(b.bbox_mil)
        self.assertEqual(b.width_mm, 0.0)
        self.assertEqual(b.height_mm, 0.0)

    def test_bad_geometry_track_and_arc_lengths_return_nan_and_empty_segments(self):
        import math as _math

        from assertboard.evidence.connectivity import sample_arc_segments
        from assertboard.evidence.pcb import PcbArc, PcbTrack

        bad_track = PcbTrack("A", 1, "bad", "bad", 0.0, 100.0, 0.0)
        self.assertTrue(_math.isnan(bad_track.length_mil))
        bad_arc = PcbArc("A", 1, 10.0, "bad", 0.0, 100.0, 0.0, 90.0)
        self.assertTrue(_math.isnan(bad_arc.length_mil))
        self.assertEqual(sample_arc_segments(bad_arc), [])
        bad_arc_len = PcbArc("A", 1, 10.0, 0.0, 0.0, 100.0, 0.0, 10**400)
        self.assertTrue(_math.isnan(bad_arc_len.length_mil))
        self.assertEqual(sample_arc_segments(bad_arc_len), [])
        self.assertTrue(all(_math.isnan(v) for v in bad_arc.midpoint_mil))

    def test_bad_string_via_coordinates_report_unverifiable_or_no_crash(self):
        from assertboard.evidence.pcb import PcbVia

        bad_via = PcbVia("NET_A", "bad", 0.0, 12.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        b = self._blank_board(vias=[bad_via])
        b.copper_layer_ids = {1, 2, 3}
        params = {
            "positive_net": "NET_A", "negative_net": "NET_B",
            "max_pair_distance_mm": 1.0, "require_same_span": True,
        }
        r = E.evaluate(self._a("pcb_diff_pair_via_symmetry", params), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        r_span = E.evaluate(
            self._a("pcb_via_span", {"nets": ["NET_A"], "allowed_spans": [[2, 3]]}),
            self._ctx(b),
        )
        self.assertEqual(r_span.verdict, Verdict.FAIL, r_span.note)
        self.assertTrue(all(not v.pcb_x_mm for v in r_span.violations))

    def test_bad_string_track_geometry_in_stub_and_layer_balance_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        b = self._blank_board(
            tracks=[PcbTrack("HS", 1, 10.0, "bad", 0.0, 100.0, 0.0, record_id="t1")]
        )
        r_stub = E.evaluate(
            self._a("pcb_stub_trace_max_length", {"nets": ["HS"], "max_stub_mm": 2.0}),
            self._ctx(b),
        )
        self.assertEqual(r_stub.verdict, Verdict.UNVERIFIABLE, r_stub.note)
        r_bal = E.evaluate(
            self._a("pcb_layer_copper_usage_balance", {"layer_pairs": [[1, 2]]}),
            self._ctx(b),
        )
        self.assertEqual(r_bal.verdict, Verdict.UNVERIFIABLE, r_bal.note)

    def test_bad_string_width_and_via_dimensions_are_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[PcbTrack("A", 1, "bad", 0.0, 0.0, 100.0, 0.0, record_id="t1")],
            vias=[PcbVia("A", 100.0, 100.0, 10.0, "bad", record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r_w = E.evaluate(self._a("pcb_track_width", {"min_width_mm": 0.1}), self._ctx(b))
        self.assertEqual(r_w.verdict, Verdict.UNVERIFIABLE, r_w.note)
        r_size = E.evaluate(self._a("pcb_via_size", {"min_hole_mm": 0.2}), self._ctx(b))
        self.assertEqual(r_size.verdict, Verdict.UNVERIFIABLE, r_size.note)
        r_ring = E.evaluate(self._a("pcb_via_annular_ring", {"min_ring_mm": 0.1}), self._ctx(b))
        self.assertEqual(r_ring.verdict, Verdict.UNVERIFIABLE, r_ring.note)

    def test_bad_string_geometry_in_inside_board_cpl_match_and_pin1_marker_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad
        from assertboard.evidence.production import CplRow

        pad_bad = PcbPad("U1", "1", "", "bad", 100.0, 20.0, 20.0, 1)
        b_ib = self._blank_board(pads=[pad_bad])
        r_ib = E.evaluate(self._a("pcb_component_inside_board", {}), self._ctx(b_ib))
        self.assertEqual(r_ib.verdict, Verdict.UNVERIFIABLE, r_ib.note)

        row = CplRow(
            designator="U1", footprint="", mid_x="1.0", mid_y="1.0",
            pad_x="", pad_y="", layer="Top", rotation="0",
        )
        b_cpl = self._blank_board(components={"U1": PcbComponent("U1", "bad", 100.0, 0.0, 1)})
        ctx = self._ctx(b_cpl)
        ctx._cpl = [row]
        r_cpl = E.evaluate(self._a("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
        self.assertEqual(r_cpl.verdict, Verdict.UNVERIFIABLE, r_cpl.note)

        b_pin = self._blank_board(
            components={"U1": PcbComponent("U1", "bad", 100.0, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)],
        )
        r_pin = E.evaluate(
            self._a(
                "pcb_silkscreen_pin1_marker",
                {
                    "designators": ["U1"], "require_refdes_visible": False,
                    "require_pin1_marker": False,
                },
            ),
            self._ctx(b_pin),
        )
        self.assertEqual(r_pin.verdict, Verdict.UNVERIFIABLE, r_pin.note)

    def test_keepout_zone_clear_bad_geometry_values_are_unverifiable(self):
        from assertboard.evidence.pcb import PcbArc, PcbComponent, PcbPour, PcbTrack, PcbVia

        b = self._blank_board(
            components={"C1": PcbComponent("C1", "bad", 100.0, 0.0, 1)},
            vias=[PcbVia("A", "bad", 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            tracks=[PcbTrack("A", 1, 10.0, "bad", 100.0, 100.0, 100.0, record_id="t1")],
            arcs=[PcbArc("A", 1, 10.0, "bad", 100.0, 100.0, 100.0, 90.0, record_id="a1")],
            pours=[PcbPour("A", 1, polygons=[[("bad", 0.0), (100.0, 0.0), (100.0, 100.0)]], record_id="p1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_keepout_zone_clear",
                {"zones": [{"x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 20, "y_max_mm": 20}]},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_component_height_zone_and_rotation_bad_component_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent

        zones = [{"name": "LOW", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 200, "y_max_mm": 200, "max_height_mm": 2.0}]
        b_bad = self._blank_board(components={"C1": PcbComponent("C1", "bad", 100.0, 0.0, 1)})
        r_h = E.evaluate(
            self._a("pcb_component_height_zone", {"zones": zones, "heights_mm": {"C1": 1.0}}),
            self._ctx(b_bad),
        )
        self.assertEqual(r_h.verdict, Verdict.UNVERIFIABLE, r_h.note)
        b_ang = self._blank_board(components={"R1": PcbComponent("R1", 100.0, 100.0, "bad", 1)})
        r_r = E.evaluate(self._a("pcb_component_rotation_alignment", {}), self._ctx(b_ang))
        self.assertEqual(r_r.verdict, Verdict.UNVERIFIABLE, r_r.note)
        b_xy = self._blank_board(components={"R1": PcbComponent("R1", "bad", 100.0, 0.0, 1)})
        r_xy = E.evaluate(self._a("pcb_component_rotation_alignment", {}), self._ctx(b_xy))
        self.assertEqual(r_xy.verdict, Verdict.UNVERIFIABLE, r_xy.note)

    def test_overflowing_mm_to_mil_params_in_layout_checks_are_errors(self):
        from assertboard.evidence.pcb import PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[
                PcbTrack("A", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="ta"),
                PcbTrack("B", 1, 10.0, 0.0, 500.0, 100.0, 500.0, record_id="tb"),
            ],
            vias=[PcbVia("A", 500.0, 500.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        cases = (
            ("pcb_track_width", {"min_width_mm": 1e308}, b),
            ("pcb_track_pair_clearance", {"nets": ["A", "B"], "min_clearance_mm": 1e308}, b),
            ("pcb_via_track_clearance", {"via_net": "A", "track_net": "B", "min_clearance_mm": 1e308}, b),
            (
                "pcb_keepout_zone_clear",
                {"zones": [{"x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 1e308, "y_max_mm": 10}]},
                b,
            ),
            (
                "pcb_component_courtyard_clearance",
                {"min_clearance_mm": 0.2, "courtyard_margin_mm": 1e308},
                b,
            ),
            ("pcb_mounting_hole_clearance", {"designators": ["H1"], "keepout_radius_mm": 1e308}, b),
        )
        for kind, params, board in cases:
            with self.subTest(kind=kind):
                r = E.evaluate(self._a(kind, params), self._ctx(board))
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)

    def test_silkscreen_over_pad_overflow_margin_is_error_and_bad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbSilkMark

        mk = PcbSilkMark(3, "poly", 1000.0, 1000.0, points=((1000.0, 1000.0), (1010.0, 1000.0)))
        pad = PcbPad("U1", "1", "VCC", 1000.0, 1000.0, 20.0, 20.0, 1)
        b_margin = self._blank_board(pads=[pad], silk_marks=[mk])
        self.assertEqual(
            E.evaluate(self._a("pcb_silkscreen_over_pad", {"margin_mm": 1e308}), self._ctx(b_margin)).verdict,
            Verdict.ERROR,
        )
        bad_pad = PcbPad("U1", "1", "VCC", 1000.0, 1000.0, 20.0, 20.0, 1, angle_deg="oops")
        b_ang = self._blank_board(pads=[bad_pad], silk_marks=[mk])
        self.assertEqual(
            E.evaluate(self._a("pcb_silkscreen_over_pad", {"margin_mm": 0.1}), self._ctx(b_ang)).verdict,
            Verdict.UNVERIFIABLE,
        )

    def test_bga_escape_via_pitch_nan_hole_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        b = self._blank_board(
            pads=[
                PcbPad("Q1", "A1", "VCC", 1000.0, 1000.0, 20.0, 20.0, 1),
                PcbPad("Q1", "A2", "GND", 1100.0, 1000.0, 20.0, 20.0, 1),
            ],
            vias=[PcbVia("VCC", 1050.0, 1000.0, float("nan"), 20.0, record_id="v1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_bga_escape_via_pitch",
                {"designator": "Q1", "min_via_pitch_mm": 0.3, "max_hole_mm": 0.3},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_bga_and_antenna_guard_overflowing_margin_mm_are_errors(self):
        from assertboard.evidence.pcb import PcbPad

        pads = [PcbPad("Y1", "1", "XTAL_I", 100.0, 100.0, 20.0, 20.0, 1)]
        b = self._blank_board(pads=pads)
        r = E.evaluate(
            self._a(
                "pcb_bga_escape_via_pitch",
                {"designator": "Y1", "min_via_pitch_mm": 0.5, "margin_mm": 1e308},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)
        r = E.evaluate(
            self._a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"], "margin_mm": 1e308}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_slot_clearance_nan_track_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        nan = float("nan")
        b = self._blank_board(
            pads=[PcbPad("U1", "1", "", 2000.0, 2000.0, 20.0, 20.0, 1)],
            tracks=[PcbTrack("VCC", 1, 10.0, nan, nan, nan, nan, record_id="t1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_slot_and_board_cutout_clearance",
                {
                    "cutouts": [{"name": "HV_SLOT", "x_min_mm": 10, "y_min_mm": 10, "x_max_mm": 20, "y_max_mm": 12}],
                    "min_clearance_mm": 0.5,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_slot_clearance_cutout_coordinate_overflow_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        b = self._blank_board(
            pads=[PcbPad("U1", "1", "", 2000.0, 2000.0, 20.0, 20.0, 1)],
            tracks=[PcbTrack("VCC", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_slot_and_board_cutout_clearance",
                {
                    "cutouts": [{
                        "name": "FAR_CUT", "x_min_mm": 1e308, "y_min_mm": 0.0,
                        "x_max_mm": 1.7e308, "y_max_mm": 1.0,
                    }],
                    "min_clearance_mm": 0.5,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertFalse(r.violations)
        self.assertIn("几何数据不完整", r.note)

    def test_stub_trace_huge_diagonal_segment_connection_not_false_stub(self):
        from assertboard.evidence.pcb import PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[
                PcbTrack("HS", 1, 8.0, 0.0, 0.0, 50.0, 50.0, record_id="stub"),
                PcbTrack("HS", 1, 8.0, -5e307, -5e307, 5e307, 5e307, record_id="long"),
            ],
            vias=[
                PcbVia("HS", -5e307, -5e307, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name=""),
                PcbVia("HS", 5e307, 5e307, 10.0, 20.0, record_id="v2", via_type="NORMAL", rule_name=""),
            ],
        )
        r = E.evaluate(
            self._a("pcb_stub_trace_max_length", {"nets": ["HS"], "max_stub_mm": 0.1}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertFalse(r.violations)

    def test_antenna_guard_huge_track_crossing_is_detected(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        b = self._blank_board(
            pads=[PcbPad("Y1", "1", "XTAL", 0.0, 0.0, 20.0, 20.0, 1)],
            tracks=[PcbTrack("SIG", 1, 8.0, -1e308, 0.0, 1.7e308, 0.0, record_id="t1")],
        )
        r = E.evaluate(
            self._a(
                "pcb_antenna_and_crystal_guard",
                {"designators": ["Y1"], "margin_mm": 0.5, "layer_ids": [1]},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(r.violations)
        self.assertIn("t1", r.violations[0].actual)

    def test_acid_trap_nan_track_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        nan = float("nan")
        b = self._blank_board(
            tracks=[
                PcbTrack("N1", 1, 8.0, 0.0, 0.0, 100.0, 0.0, record_id="ok"),
                PcbTrack("N1", 1, 8.0, nan, nan, nan, nan, record_id="bad"),
            ]
        )
        r = E.evaluate(self._a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_acid_trap_non_int_track_layer_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack
        from assertboard.assertion import Verdict as V

        b = self._blank_board(
            tracks=[
                PcbTrack("N1", 1, 8.0, 0.0, 0.0, 100.0, 0.0, record_id="ok"),
                PcbTrack("N1", "bad", 8.0, 0.0, 0.0, 100.0, 0.0, record_id="bad", source_layer_known=True),
            ]
        )
        r = E.evaluate(self._a("pcb_acid_trap_acute_angle", {"min_angle_deg": 85.0}), self._ctx(b))
        self.assertEqual(r.verdict, V.UNVERIFIABLE)
        self.assertNotEqual(r.verdict, V.ERROR)

    def test_layer_count_survives_non_str_copper_layer_name(self):
        from assertboard.assertion import Verdict as V

        b = self._blank_board()
        b.copper_layers = ["Top", 123, None]
        r = E.evaluate(self._a("pcb_layer_count", {"count": 3}), self._ctx(b))
        self.assertEqual(r.verdict, V.PASS)
        self.assertIn("123", r.evidence)

    def test_slot_cutout_clearance_huge_int_via_diameter_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbVia

        b = self._blank_board(
            vias=[PcbVia("N1", 100.0, 100.0, 10.0, 10**400, record_id="bad-via")]
        )
        r = E.evaluate(
            self._a(
                "pcb_slot_and_board_cutout_clearance",
                {
                    "cutouts": [
                        {"name": "slot1", "x_min_mm": 0.0, "y_min_mm": 0.0, "x_max_mm": 5.0, "y_max_mm": 1.0}
                    ],
                    "min_clearance_mm": 0.5,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertNotEqual(r.verdict, Verdict.ERROR)

    def test_malformed_runtime_evidence_sections_are_unverifiable_without_eval_error(self):
        from assertboard.evidence.runtime import RuntimeEvidence
        from assertboard.llm.prompt import KIND_SPECS

        def run_kinds(rt, kinds):
            b = self._blank_board()
            ctx = self._ctx(b)
            ctx._runtime = rt
            ctx._runtime_loaded = True
            for kind in kinds:
                params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
                with self.subTest(kind=kind):
                    r = E.evaluate(self._a(kind, params), ctx)
                    self.assertNotEqual(r.verdict, Verdict.ERROR, r.note)
                    self.assertNotIn("求值异常", r.note or "")
                    self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

        prod_kinds = [
            "bom_quantity_matches_components",
            "key_part_present",
            "lcsc_coverage",
            "led_matrix_connectivity",
            "manufacture_files_nonempty",
            "netlist_source_consistency",
            "nets_all_routed",
            "pcb_drc_gate",
            "pcb_drc_groups",
            "pcb_drc_detailed_clean",
            "pcb_pour_net",
            "pcb_stackup",
            "pcb_stackup_thickness",
            "runtime_board_size",
            "runtime_component_count",
            "runtime_lcsc_reselection",
            "sch_component_no_overlap",
            "sch_erc_clean",
        ]
        run_kinds(
            RuntimeEvidence(
                available=True,
                production={
                    "sch": "junk",
                    "pcb": ["junk"],
                    "board": "junk",
                    "files": "junk",
                    "diff": "junk",
                    "errors": "junk",
                },
                library={"devices": ["junk"], "errors": "junk"},
            ),
            prod_kinds,
        )

        runtime_kinds = [
            "sch_erc_clean",
            "sch_component_no_overlap",
            "pcb_stackup",
            "pcb_stackup_thickness",
            "pcb_drc_gate",
            "pcb_drc_groups",
            "pcb_drc_detailed_clean",
            "pcb_diff_pair_skew",
        ]
        run_kinds(
            RuntimeEvidence(
                available=True,
                production={"board": {"pours": "junk"}, "sch": {"table": "junk"}},
                sch={"pages": ["junk"]},
                pcb="junk",
                library={"devices": "junk", "errors": "junk"},
            ),
            runtime_kinds + ["pcb_via_stub_max", "pcb_signal_layer_reference_adjacent"],
        )
        run_kinds(
            RuntimeEvidence(available=True, production="junk"),
            prod_kinds,
        )

        from assertboard.evidence.netlist import Component, Netlist

        comp = Component(
            unique_id="c1",
            designator="R1",
            value="10k",
            supplier_part="C1",
            supplier_footprint="0603",
            footprint_name="R0603",
            device_name="",
            manufacturer="",
            manufacturer_part="10k",
            part_class="",
        )
        ctx = self._ctx(self._blank_board())
        ctx.netlist = Netlist(version="5", project_id="p", components={"c1": comp}, raw={})
        ctx.netlist_error = ""
        rt = RuntimeEvidence(
            available=True,
            library={"devices": {"C1": "junk"}, "errors": "junk"},
        )
        ctx._runtime = rt
        ctx._runtime_loaded = True
        r = E.evaluate(self._a("lcsc_reselection", {"fields": ["Value"]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertNotIn("求值异常", r.note or "")

        # 批次 BE：参数预检函数内部异常必须失败关闭（ERROR），不得静默放行判 PASS
        from unittest import mock
        with mock.patch("assertboard.llm.prompt.check_param_types", side_effect=RuntimeError("validator crash")):
            r_fail_closed = E.evaluate(self._a("lcsc_reselection", {"fields": ["Value"]}), ctx)
        self.assertEqual(r_fail_closed.verdict, Verdict.ERROR, r_fail_closed.note)
        self.assertIn("断言参数校验失败", r_fail_closed.note)

        # lcsc_reselection fields 夹 dict / 嵌套 list / 超位整数时中央参数校验直接判 ERROR
        for bad_fields in ([{}], [[1]], [10**5000]):
            r_bad_fields = E.evaluate(self._a("lcsc_reselection", {"fields": bad_fields}), ctx)
            kind_of_first = type(bad_fields[0]).__name__
            self.assertEqual(r_bad_fields.verdict, Verdict.ERROR, f"{kind_of_first}: {r_bad_fields.note}")
            self.assertIn("断言参数", r_bad_fields.note)
            self.assertNotIn("求值异常", r_bad_fields.note or "")

    def test_stackup_thickness_huge_int_is_unverifiable(self):
        from assertboard.evidence.runtime import RuntimeEvidence

        rt = RuntimeEvidence(
            available=True,
            pcb={
                "pcbs": [
                    {
                        "name": "PCB",
                        "uuid": "pcb",
                        "ready": True,
                        "copperLayerCount": 2,
                        "stackup": {"unit": "mm", "totalThickness": 10**400, "layers": []},
                    }
                ]
            },
        )
        ctx = self._ctx(self._blank_board())
        ctx._runtime = rt
        ctx._runtime_loaded = True
        r = E.evaluate(self._a("pcb_stackup_thickness", {"range_mm": [0.1, 10.0]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertNotIn("求值异常", r.note or "")

    def test_malformed_runtime_numeric_counters_are_unverifiable(self):
        from assertboard.evidence.runtime import RuntimeEvidence
        from assertboard.llm.prompt import KIND_SPECS

        def run(kind, rt):
            b = self._blank_board()
            ctx = self._ctx(b)
            ctx._runtime = rt
            ctx._runtime_loaded = True
            params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
            with self.subTest(kind=kind):
                r = E.evaluate(self._a(kind, params), ctx)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
                self.assertNotIn("求值异常", r.note or "")

        run(
            "manufacture_files_nonempty",
            RuntimeEvidence(
                available=True,
                production={"files": {"gerber": {"name": "g", "size": "bad"}}},
            ),
        )
        run(
            "bom_quantity_matches_components",
            RuntimeEvidence(
                available=True,
                production={
                    "files": {"pcbBom": {"quantitySum": "bad", "dataRows": 1}},
                    "pcb": {"summary": {"components": 1}},
                },
            ),
        )
        run(
            "bom_quantity_matches_components",
            RuntimeEvidence(
                available=True,
                production={
                    "files": {"pcbBom": {"quantitySum": 1, "dataRows": 1}},
                    "pcb": {"summary": {"components": "bad"}},
                },
            ),
        )
        bad_drc = RuntimeEvidence(
            available=True,
            pcb={
                "pcbs": [
                    {
                        "name": "PCB",
                        "uuid": "pcb",
                        "checkDetailed": {
                            "state": "passed",
                            "totalCount": "bad",
                            "failedItems": 0,
                            "groups": [],
                            "violations": [],
                        },
                    }
                ]
            },
        )
        run("pcb_drc_detailed_clean", bad_drc)
        run("pcb_drc_groups", bad_drc)
        bad_groups = RuntimeEvidence(
            available=True,
            pcb={
                "pcbs": [
                    {
                        "name": "PCB",
                        "uuid": "pcb",
                        "checkDetailed": {
                            "state": "passed",
                            "totalCount": 0,
                            "failedItems": 0,
                            "groups": [{"name": "G", "count": "bad"}],
                            "violations": [],
                        },
                    }
                ]
            },
        )
        run("pcb_drc_groups", bad_groups)
        bad_empty = RuntimeEvidence(
            available=True,
            pcb={
                "pcbs": [
                    {
                        "name": "PCB",
                        "uuid": "pcb",
                        "checkDetailed": {
                            "state": "passed",
                            "totalCount": {},
                            "failedItems": [],
                            "groups": [],
                            "violations": [],
                        },
                    }
                ]
            },
        )
        run("pcb_drc_detailed_clean", bad_empty)
        run("pcb_drc_groups", bad_empty)
        for diff in (
            {"pinDiffCount": {}, "pinDiffs": []},
            {"pinDiffCount": False, "pinDiffs": []},
            {"pinDiffCount": 0, "pinDiffs": {}},
        ):
            with self.subTest(diff=diff):
                ctx = self._ctx(self._blank_board())
                ctx._runtime = RuntimeEvidence(
                    available=True, production={"diff": diff}
                )
                ctx._runtime_loaded = True
                r = E.evaluate(self._a("netlist_source_consistency", {}), ctx)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
                self.assertNotIn("求值异常", r.note or "")

    def test_malformed_runtime_nested_containers_do_not_raise_eval_error(self):
        from assertboard.evidence.runtime import RuntimeEvidence
        from assertboard.llm.prompt import KIND_SPECS

        def run(kind, rt, expected):
            b = self._blank_board()
            ctx = self._ctx(b)
            ctx._runtime = rt
            ctx._runtime_loaded = True
            params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
            with self.subTest(kind=kind):
                r = E.evaluate(self._a(kind, params), ctx)
                self.assertEqual(r.verdict, expected, r.note)
                self.assertNotIn("求值异常", r.note or "")

        run(
            "pcb_drc_gate",
            RuntimeEvidence(
                available=True,
                pcb={
                    "pcbs": [
                        {
                            "name": "PCB",
                            "uuid": "pcb",
                            "ready": True,
                            "drcGate": False,
                            "checkDetailed": "bad",
                        }
                    ]
                },
            ),
            Verdict.FAIL,
        )
        run(
            "pcb_drc_detailed_clean",
            RuntimeEvidence(
                available=True,
                pcb={
                    "pcbs": [
                        {
                            "name": "PCB",
                            "uuid": "pcb",
                            "ready": True,
                            "checkDetailed": {
                                "state": "failed",
                                "totalCount": 1,
                                "failedItems": 0,
                                "violations": [{"ruleName": "R", "position": "bad"}],
                            },
                        }
                    ]
                },
            ),
            Verdict.FAIL,
        )
        run(
            "pcb_pour_net",
            RuntimeEvidence(
                available=True,
                production={"board": {"pours": "bad"}},
            ),
            Verdict.UNVERIFIABLE,
        )

    def test_malformed_nested_connection_params_are_param_errors(self):
        from assertboard.evidence.netlist import Netlist

        ctx = self._ctx(self._blank_board())
        ctx.netlist = Netlist(version="5", project_id="p", components={}, raw={})
        ctx.netlist_error = ""
        cases = [
            ("net_connectivity", {"connections": [None]}, "对象数组"),
            ("pin_floating", {"expected": [123]}, "对象数组"),
            ("net_connectivity", {"connections": "bad"}, ""),
            ("pin_floating", {"expected": "bad"}, ""),
        ]
        for kind, params, mention in cases:
            with self.subTest(kind=kind, params=params):
                r = E.evaluate(self._a(kind, params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)
                self.assertNotIn("求值异常", r.note or "")
                if mention:
                    self.assertIn(mention, r.note or "")

    def test_runtime_component_count_and_led_matrix_reject_malformed_indexes(self):
        from assertboard.evidence.runtime import RuntimeEvidence

        b = self._blank_board()
        ctx = self._ctx(b)
        ctx._runtime = RuntimeEvidence(
            available=True,
            production={"pcb": {"summary": {"components": "bad", "pins": 1, "nets": 1}}},
        )
        ctx._runtime_loaded = True
        r = E.evaluate(
            self._a(
                "runtime_component_count",
                {"side": "pcb", "count": 1, "tolerance": 0},
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertNotIn("求值异常", r.note or "")

        ctx2 = self._ctx(self._blank_board())
        ctx2._runtime = RuntimeEvidence(
            available=True,
            production={
                "sch": {
                    "table": {
                        "LED1": {"pins": {"1": "ROW_A", "2": "COL_1"}},
                    }
                }
            },
        )
        ctx2._runtime_loaded = True
        r2 = E.evaluate(
            self._a(
                "led_matrix_connectivity",
                {
                    "prefix": "LED",
                    "count": 1,
                    "pins_per_led": 2,
                    "rows": 1,
                    "cols": 1,
                    "row_net_regex": r"ROW_(\w+)",
                    "col_net_regex": r"COL_(\d+)",
                },
            ),
            ctx2,
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE, r2.note)
        self.assertNotIn("求值异常", r2.note or "")

    def test_malformed_sch_table_and_overlap_containers_are_safe(self):
        from assertboard.evidence.runtime import RuntimeEvidence

        ctx = self._ctx(self._blank_board())
        ctx._runtime = RuntimeEvidence(
            available=True,
            production={"sch": {"table": {"U1": "bad"}}},
        )
        ctx._runtime_loaded = True
        r = E.evaluate(self._a("runtime_lcsc_reselection", {}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertNotIn("求值异常", r.note or "")

        ctx2 = self._ctx(self._blank_board())
        ctx2._runtime = RuntimeEvidence(
            available=True,
            sch={
                "pages": [
                    {
                        "name": "P1",
                        "ready": True,
                        "wait": {"ok": True, "timeout": False},
                        "overlaps": {
                            "checkedCount": 1,
                            "uncheckedComponents": "bad",
                            "overlaps": [],
                        },
                    }
                ]
            },
        )
        ctx2._runtime_loaded = True
        r2 = E.evaluate(self._a("sch_component_no_overlap", {}), ctx2)
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE, r2.note)
        self.assertNotIn("求值异常", r2.note or "")

        ctx3 = self._ctx(self._blank_board())
        ctx3._runtime = RuntimeEvidence(
            available=True,
            sch={
                "pages": [
                    {
                        "name": "P1",
                        "ready": True,
                        "wait": {"ok": True, "timeout": False},
                        "overlaps": {
                            "checkedCount": 2,
                            "uncheckedComponents": [],
                            "overlaps": [
                                {
                                    "componentA": "bad",
                                    "componentB": {},
                                    "intersection": "bad",
                                }
                            ],
                        },
                    }
                ]
            },
        )
        ctx3._runtime_loaded = True
        r3 = E.evaluate(self._a("sch_component_no_overlap", {}), ctx3)
        self.assertEqual(r3.verdict, Verdict.FAIL, r3.note)
        self.assertNotIn("求值异常", r3.note or "")

        ctx4 = self._ctx(self._blank_board())
        ctx4._runtime = RuntimeEvidence(
            available=True,
            sch={
                "pages": [
                    {
                        "name": "P1",
                        "ready": True,
                        "wait": {"ok": True, "timeout": False},
                        "overlaps": {
                            "checkedCount": True,
                            "uncheckedComponents": [],
                            "overlaps": [],
                        },
                    }
                ]
            },
        )
        ctx4._runtime_loaded = True
        r4 = E.evaluate(self._a("sch_component_no_overlap", {}), ctx4)
        self.assertEqual(r4.verdict, Verdict.UNVERIFIABLE, r4.note)
        self.assertNotIn("求值异常", r4.note or "")

        ctx5 = self._ctx(self._blank_board())
        ctx5._runtime = RuntimeEvidence(
            available=True,
            sch={
                "pages": [
                    {
                        "name": "P1",
                        "ready": True,
                        "wait": {"ok": True, "timeout": False},
                        "overlaps": {
                            "checkedCount": 1,
                            "uncheckedComponents": {},
                            "overlaps": [],
                        },
                    }
                ]
            },
        )
        ctx5._runtime_loaded = True
        r5 = E.evaluate(self._a("sch_component_no_overlap", {}), ctx5)
        self.assertEqual(r5.verdict, Verdict.UNVERIFIABLE, r5.note)
        self.assertNotIn("求值异常", r5.note or "")

    def test_trace_current_capacity_nan_width_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        nan = float("nan")
        b = self._blank_board(
            tracks=[
                PcbTrack("VBUS_5V", 1, 100.0, 0.0, 0.0, 100.0, 0.0, record_id="ok"),
                PcbTrack("VBUS_5V", 1, nan, 0.0, 0.0, 100.0, 0.0, record_id="bad"),
            ]
        )
        r = E.evaluate(
            self._a(
                "pcb_trace_current_capacity",
                {"net": "VBUS_5V", "current_a": 1.0, "copper_oz": 1.0, "temp_rise_c": 10.0},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_mounting_holes_present_nan_hole_diameter_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[PcbPad("H1", "1", "", 100.0, 100.0, 120.0, 120.0, 12, hole_mil=float("nan"))]
        )
        r_exp = E.evaluate(
            self._a("pcb_mounting_holes_present", {"min_count": 1, "designators": ["H1"]}),
            self._ctx(b),
        )
        self.assertEqual(r_exp.verdict, Verdict.UNVERIFIABLE)
        r_prefix = E.evaluate(
            self._a(
                "pcb_mounting_holes_present",
                {"min_count": 1, "min_hole_mm": 2.0, "max_hole_mm": 4.0, "prefixes": ["H"]},
            ),
            self._ctx(b),
        )
        self.assertEqual(r_prefix.verdict, Verdict.UNVERIFIABLE)

    def test_thermal_via_array_nan_pad_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        nan = float("nan")
        b = self._blank_board(
            components={"U1": PcbComponent("U1", 1000.0, 1000.0, 0.0, 1)},
            pads=[PcbPad("U1", "3", "GND", nan, nan, nan, nan, 1)],
        )
        r = E.evaluate(
            self._a(
                "pcb_thermal_via_array",
                {
                    "designator": "U1", "thermal_net": "GND", "thermal_pad_pin": "3",
                    "min_via_count": 4, "required_layer_ids": [1, 2],
                    "pad_margin_mm": 0.5, "max_hole_mm": 0.35,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_pin1_marker_non_numeric_mark_point_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbSilkMark

        b = self._blank_board(
            components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)],
            silk_marks=[
                PcbSilkMark(3, "poly", 100.0, 100.0, points=(("bad", 100.0),)),
            ],
        )
        r = E.evaluate(
            self._a(
                "pcb_silkscreen_pin1_marker",
                {
                    "designators": ["U1"], "require_refdes_visible": False,
                    "require_pin1_marker": True, "marker_max_distance_mm": 2.0,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_pin1_marker_nan_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        nan = float("nan")
        b = self._blank_board(
            components={"U1": PcbComponent("U1", nan, nan, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", nan, nan, 20.0, 20.0, 1)],
        )
        r = E.evaluate(
            self._a(
                "pcb_silkscreen_pin1_marker",
                {
                    "designators": ["U1"], "require_refdes_visible": True,
                    "require_pin1_marker": True, "marker_max_distance_mm": 2.0,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_numeric_param_validation_in_board_size_cpl_and_pad_distance(self):
        b = self._blank_board()
        bad_cases = (
            ("pcb_board_size", {"width_mm": "40", "height_mm": 30}),
            ("pcb_board_size", {"width_mm": 10**400, "height_mm": 30}),
            ("pcb_board_size", {"width_mm": float("nan"), "height_mm": 30}),
            ("pcb_board_size", {"width_mm": 40, "height_mm": 30, "tolerance_mm": -0.1}),
            ("pcb_cpl_match", {"tolerance_mm": float("inf")}),
            ("pcb_cpl_match", {"tolerance_mm": 10**400}),
            ("pcb_cpl_match", {"tolerance_mm": -0.1}),
            ("pcb_pad_distance", {"from": {"designator": "U1"}, "to": {"designator": "C1"}, "max_mm": 10**400}),
            ("pcb_pad_distance", {"from": {"designator": "U1"}, "to": {"designator": "C1"}, "max_mm": float("nan")}),
            ("pcb_pad_distance", {"from": {"designator": "U1"}, "to": {"designator": "C1"}, "max_mm": True}),
        )
        for kind, params in bad_cases:
            with self.subTest(kind=kind, params=params):
                r = E.evaluate(self._a(kind, params), self._ctx(b))
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)

    def test_component_inside_board_invalid_or_overflowing_margin_is_error(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)])
        for margin in (1e308, 10**400, "bad", True, float("nan")):
            with self.subTest(margin=margin):
                r = E.evaluate(
                    self._a("pcb_component_inside_board", {"margin_mm": margin}),
                    self._ctx(b),
                )
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)

    def test_component_inside_board_missing_outline_invalid_margin_still_error(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)])
        b.outline_points = []
        for margin in ("bad", 1e308):
            with self.subTest(margin=margin):
                r = E.evaluate(
                    self._a("pcb_component_inside_board", {"margin_mm": margin}),
                    self._ctx(b),
                )
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)
        ok = E.evaluate(self._a("pcb_component_inside_board", {}), self._ctx(b))
        self.assertEqual(ok.verdict, Verdict.UNVERIFIABLE, ok.note)

    def test_component_inside_board_nan_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        nan = float("nan")
        b = self._blank_board(pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)])
        b.outline_points = [(nan, 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0)]
        r = E.evaluate(self._a("pcb_component_inside_board", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_power_via_array_nan_reference_or_hole_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbVia

        nan = float("nan")
        b_ref = self._blank_board(
            components={"U1": PcbComponent("U1", nan, nan, 0.0, 1)},
            vias=[PcbVia("VCC", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r_ref = E.evaluate(
            self._a(
                "pcb_power_via_array",
                {
                    "net": "VCC", "required_layer_ids": [1, 2], "min_via_count": 1,
                    "around_designator": "U1", "radius_mm": 5.0,
                },
            ),
            self._ctx(b_ref),
        )
        self.assertEqual(r_ref.verdict, Verdict.UNVERIFIABLE)

        b_hole = self._blank_board(
            vias=[PcbVia("VCC", 100.0, 100.0, nan, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r_hole = E.evaluate(
            self._a(
                "pcb_power_via_array",
                {"net": "VCC", "required_layer_ids": [1, 2], "min_via_count": 1, "min_hole_mm": 0.2},
            ),
            self._ctx(b_hole),
        )
        self.assertEqual(r_hole.verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_over_via_nan_mark_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbSilkMark, PcbVia

        nan = float("nan")
        b = self._blank_board(
            vias=[PcbVia("GND", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            silk_marks=[PcbSilkMark(
                3, "poly", nan, nan, record_id="m1",
                points=((nan, nan), (150.0, 150.0)),
            )],
        )
        r = E.evaluate(self._a("pcb_silkscreen_over_via", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        b_ok = self._blank_board(
            vias=[PcbVia("GND", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            silk_marks=[PcbSilkMark(3, "line", 10.0, 10.0, record_id="m1", points=((10.0, 10.0), (20.0, 10.0)))],
        )
        r_ok = E.evaluate(self._a("pcb_silkscreen_over_via", {}), self._ctx(b_ok))
        self.assertEqual(r_ok.verdict, Verdict.PASS)

    def test_silkscreen_over_via_distance_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbSilkMark, PcbVia

        b = self._blank_board(
            vias=[PcbVia("GND", -1.5e308, 0.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            silk_marks=[PcbSilkMark(
                3, "line", 1.5e308, 0.0, record_id="m1",
                points=((1.5e308, 0.0), (1.5e308, 100.0)),
            )],
        )
        r = E.evaluate(self._a("pcb_silkscreen_over_via", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_over_pad_nan_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbSilkMark

        nan = float("nan")
        b_mark = self._blank_board(
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)],
            silk_marks=[PcbSilkMark(
                3, "poly", nan, nan, record_id="m1",
                points=((nan, 100.0), (110.0, 100.0)),
            )],
        )
        r_mark = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b_mark))
        self.assertEqual(r_mark.verdict, Verdict.UNVERIFIABLE)

        b_pad = self._blank_board(
            pads=[PcbPad("U1", "1", "", nan, 100.0, 20.0, 20.0, 1)],
            silk_marks=[PcbSilkMark(
                3, "line", 10.0, 10.0, record_id="m1",
                points=((10.0, 10.0), (20.0, 10.0)),
            )],
        )
        r_pad = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b_pad))
        self.assertEqual(r_pad.verdict, Verdict.UNVERIFIABLE)

        b_ok = self._blank_board(
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)],
            silk_marks=[PcbSilkMark(3, "line", 10.0, 10.0, record_id="m1", points=((10.0, 10.0), (20.0, 10.0)))],
        )
        r_ok = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b_ok))
        self.assertEqual(r_ok.verdict, Verdict.PASS)

    def test_reference_plane_gap_nan_filled_pour_path_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPour, PcbTrack

        nan = float("nan")
        b = self._blank_board(
            pours=[PcbPour("GND", 1, record_id="pour1", has_fill_record=True)],
            filled_pours={
                "pour1": [{
                    "fill": True,
                    "path": [[0.0, 0.0, "L", nan, 0.0, 100.0, 100.0, 0.0, 100.0, 0.0, 0.0]],
                }]
            },
            tracks=[PcbTrack("SIG", 16, 8.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
        )
        b.copper_layer_ids = {1, 16}
        b.layer_names = {1: "Top Layer", 16: "Signal Layer"}
        r = E.evaluate(
            self._a(
                "pcb_reference_plane_gap",
                {
                    "signal_net": "SIG", "reference_net": "GND",
                    "signal_layer_id": 16, "reference_layer_id": 1, "max_gap_mm": 0.5,
                },
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_copper_edge_clearance_nan_pad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[PcbPad("U1", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1, angle_deg=float("nan"))],
        )
        r = E.evaluate(self._a("pcb_copper_edge_clearance", {"min_clearance_mm": 0.2}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_keepout_zone_clear_nan_pad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbKeepout, PcbPad

        b = self._blank_board(
            components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1, angle_deg=float("nan"))],
            keepouts=[PcbKeepout(
                record_id="k1", name="KO1", layer_id=1, prohibit_types=("COMPONENT",),
                polygons=[[(1000.0, 1000.0), (2000.0, 1000.0), (2000.0, 2000.0), (1000.0, 2000.0)]],
            )],
        )
        r = E.evaluate(self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_keepout_zone_clear_malformed_or_degenerate_pad_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbKeepout, PcbPad

        cases = [
            ("non_numeric_angle", {"angle_deg": "bad"}),
            ("zero_width", {"width_mil": 0.0}),
            ("negative_hole", {"hole_mil": -1.0}),
        ]
        for label, overrides in cases:
            with self.subTest(label=label):
                kw = {"width_mil": 20.0, "height_mil": 20.0, "angle_deg": 0.0, "hole_mil": 0.0}
                kw.update(overrides)
                pad = PcbPad(
                    "U1", "1", "", 100.0, 100.0, kw["width_mil"], kw["height_mil"], 1,
                    angle_deg=kw["angle_deg"], hole_mil=kw["hole_mil"],
                )
                b = self._blank_board(
                    components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)},
                    pads=[pad],
                    keepouts=[PcbKeepout(
                        record_id="k1", name="KO1", layer_id=1, prohibit_types=("COMPONENT",),
                        polygons=[[(1000.0, 1000.0), (2000.0, 1000.0), (2000.0, 2000.0), (1000.0, 2000.0)]],
                    )],
                )
                r = E.evaluate(self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}), self._ctx(b))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

    def test_non_numeric_pad_angle_is_unverifiable_across_pcb_evaluators(self):
        from assertboard.evidence.pcb import (
            PcbComponent, PcbPad, PcbSilkMark, PcbTrack, PcbVia,
        )

        cases = []
        cases.append((
            "pcb_copper_edge_clearance", {"min_clearance_mm": 0.2},
            self._blank_board(pads=[
                PcbPad("U1", "1", "SIG", 100.0, 100.0, 20.0, 20.0, 1, angle_deg="oops"),
            ]),
        ))
        cases.append((
            "pcb_via_in_pad_check", {},
            self._blank_board(
                pads=[
                    PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1, angle_deg="oops"),
                    PcbPad("U2", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1),
                ],
                vias=[PcbVia("GND", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            ),
        ))
        cases.append((
            "pcb_mounting_hole_clearance",
            {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0},
            self._blank_board(
                pads=[
                    PcbPad("H1", "1", "GND", 2000.0, 2000.0, 120.0, 120.0, 12, hole_mil=120.0),
                    PcbPad("U1", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1, angle_deg="oops"),
                ],
                components={"U1": PcbComponent("U1", 1000.0, 1000.0, 0.0, 1)},
            ),
        ))
        cases.append((
            "pcb_creepage_hv_clearance", {"hv_nets": ["HV"], "lv_nets": ["LV"], "min_clearance_mm": 1.0},
            self._blank_board(pads=[
                PcbPad("H1", "1", "HV", 100.0, 100.0, 20.0, 20.0, 1, angle_deg="oops"),
                PcbPad("L1", "1", "LV", 100.0, 1000.0, 20.0, 20.0, 1),
            ]),
        ))
        cases.append((
            "pcb_tombstone_pad_symmetry", {},
            self._blank_board(
                components={"R1": PcbComponent("R1", 110.0, 100.0, 0.0, 1)},
                pads=[
                    PcbPad("R1", "1", "A", 100.0, 100.0, 10.0, 10.0, 1, angle_deg="oops"),
                    PcbPad("R1", "2", "B", 120.0, 100.0, 10.0, 10.0, 1),
                ],
                tracks=[
                    PcbTrack("A", 1, 10.0, 100.0, 100.0, 80.0, 100.0, record_id="ta"),
                    PcbTrack("B", 1, 15.0, 120.0, 100.0, 160.0, 100.0, record_id="tb"),
                ],
            ),
        ))
        cases.append((
            "pcb_component_courtyard_clearance", {"min_clearance_mm": 0.5},
            self._blank_board(
                components={
                    "R1": PcbComponent("R1", 200.0, 200.0, 0.0, 1),
                    "R2": PcbComponent("R2", 350.0, 200.0, 0.0, 1),
                },
                pads=[
                    PcbPad("R1", "1", "A", 180.0, 200.0, 30.0, 30.0, 1, angle_deg="oops"),
                    PcbPad("R1", "2", "B", 220.0, 200.0, 30.0, 30.0, 1),
                    PcbPad("R2", "1", "B", 330.0, 200.0, 30.0, 30.0, 1),
                    PcbPad("R2", "2", "C", 370.0, 200.0, 30.0, 30.0, 1),
                ],
            ),
        ))
        cases.append((
            "pcb_silkscreen_over_pad", {},
            self._blank_board(
                pads=[PcbPad("U1", "1", "VCC", 1000.0, 1000.0, 20.0, 20.0, 1, angle_deg="oops")],
                silk_marks=[PcbSilkMark(3, "poly", 1000.0, 1000.0, points=((1000.0, 1000.0), (1010.0, 1000.0)))],
            ),
        ))
        for kind, params, board in cases:
            with self.subTest(kind=kind):
                r = E.evaluate(self._a(kind, params), self._ctx(board))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

    def test_silkscreen_over_pad_without_in_scope_pads_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbSilkMark

        mk = PcbSilkMark(3, "line", 100.0, 100.0, points=((100.0, 100.0), (120.0, 100.0)))
        tht = PcbPad("H1", "1", "", 100.0, 100.0, 50.0, 50.0, 12, hole_mil=40.0)
        b_tht = self._blank_board(pads=[tht], silk_marks=[mk])
        r_tht = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b_tht))
        self.assertEqual(r_tht.verdict, Verdict.UNVERIFIABLE, r_tht.evidence)
        smd = PcbPad("U1", "1", "VCC", 100.0, 100.0, 20.0, 20.0, 1)
        b_ex = self._blank_board(pads=[smd], silk_marks=[mk])
        r_ex = E.evaluate(
            self._a("pcb_silkscreen_over_pad", {"exempt_designators": ["U1"]}),
            self._ctx(b_ex),
        )
        self.assertEqual(r_ex.verdict, Verdict.UNVERIFIABLE, r_ex.evidence)

    def test_silkscreen_over_pad_without_parsed_pads_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbSilkMark

        b = self._blank_board(silk_marks=[
            PcbSilkMark(3, "line", 10.0, 10.0, record_id="m1", points=((10.0, 10.0), (20.0, 10.0))),
        ])
        r = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

    def test_courtyard_clearance_with_no_same_side_pair_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        b = self._blank_board(
            components={
                "R1": PcbComponent("R1", 200.0, 200.0, 0.0, 1),
                "R2": PcbComponent("R2", 350.0, 200.0, 0.0, 2),
            },
            pads=[
                PcbPad("R1", "1", "A", 180.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R1", "2", "B", 220.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R2", "1", "B", 330.0, 200.0, 30.0, 30.0, 2),
                PcbPad("R2", "2", "C", 370.0, 200.0, 30.0, 30.0, 2),
            ],
        )
        r = E.evaluate(
            self._a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.5}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

    def test_via_in_pad_without_vias_is_unverifiable_and_overflow_clearance_is_error(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        pads = [PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)]
        b_no_via = self._blank_board(pads=pads)
        r_no_via = E.evaluate(self._a("pcb_via_in_pad_check", {}), self._ctx(b_no_via))
        self.assertEqual(r_no_via.verdict, Verdict.UNVERIFIABLE, r_no_via.note)

        b_overflow = self._blank_board(
            pads=pads,
            vias=[PcbVia("GND", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r_overflow = E.evaluate(
            self._a("pcb_via_in_pad_check", {"min_edge_clearance_mm": 1e308}),
            self._ctx(b_overflow),
        )
        self.assertEqual(r_overflow.verdict, Verdict.ERROR, r_overflow.note)

    def test_hole_to_hole_exempt_all_pairs_is_unverifiable_and_overflow_is_error(self):
        from assertboard.evidence.pcb import PcbPad

        b_same = self._blank_board(pads=[
            PcbPad("J1", "1", "A", 100.0, 100.0, 40.0, 40.0, 12, hole_mil=30.0),
            PcbPad("J1", "2", "B", 300.0, 100.0, 40.0, 40.0, 12, hole_mil=30.0),
        ])
        r_same = E.evaluate(
            self._a("pcb_hole_to_hole_clearance", {
                "min_clearance_mm": 0.5, "include_vias": False, "same_designator_exempt": True,
            }),
            self._ctx(b_same),
        )
        self.assertEqual(r_same.verdict, Verdict.UNVERIFIABLE, r_same.note)

        b_two = self._blank_board(pads=[
            PcbPad("J1", "1", "A", 100.0, 100.0, 40.0, 40.0, 12, hole_mil=30.0),
            PcbPad("J2", "1", "B", 300.0, 100.0, 40.0, 40.0, 12, hole_mil=30.0),
        ])
        r_over = E.evaluate(
            self._a("pcb_hole_to_hole_clearance", {
                "min_clearance_mm": 1e308, "include_vias": False,
            }),
            self._ctx(b_two),
        )
        self.assertEqual(r_over.verdict, Verdict.ERROR, r_over.note)

    def test_track_pad_clearance_no_comparable_pairs_is_unverifiable_and_overflow_is_error(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        b_opposite = self._blank_board(
            tracks=[PcbTrack("A", 1, 10.0, 100.0, 100.0, 200.0, 100.0, record_id="t1")],
            pads=[PcbPad("U1", "1", "B", 100.0, 100.0, 20.0, 20.0, 2)],
        )
        r_opposite = E.evaluate(
            self._a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b_opposite),
        )
        self.assertEqual(r_opposite.verdict, Verdict.UNVERIFIABLE, r_opposite.note)

        b_same = self._blank_board(
            tracks=[PcbTrack("A", 1, 10.0, 100.0, 100.0, 200.0, 100.0, record_id="t1")],
            pads=[PcbPad("U1", "1", "B", 100.0, 500.0, 20.0, 20.0, 1)],
        )
        r_overflow = E.evaluate(
            self._a("pcb_track_pad_clearance", {"min_clearance_mm": 1e308}),
            self._ctx(b_same),
        )
        self.assertEqual(r_overflow.verdict, Verdict.ERROR, r_overflow.note)

    def test_via_pad_clearance_no_comparable_pairs_is_unverifiable_and_overflow_is_error(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        via = PcbVia("SIG", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        b_other_layer = self._blank_board(
            vias=[via],
            pads=[PcbPad("U1", "1", "GND", 300.0, 300.0, 20.0, 20.0, 3)],
        )
        r_other = E.evaluate(
            self._a("pcb_via_pad_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b_other_layer),
        )
        self.assertEqual(r_other.verdict, Verdict.UNVERIFIABLE, r_other.note)

        b_same = self._blank_board(
            vias=[via],
            pads=[PcbPad("U1", "1", "GND", 300.0, 300.0, 20.0, 20.0, 1)],
        )
        r_overflow = E.evaluate(
            self._a("pcb_via_pad_clearance", {"min_clearance_mm": 1e308}),
            self._ctx(b_same),
        )
        self.assertEqual(r_overflow.verdict, Verdict.ERROR, r_overflow.note)

    def test_pad_annular_ring_overflowing_mm_params_are_errors(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[
            PcbPad("J1", "1", "GND", 100.0, 100.0, 60.0, 60.0, 12, hole_mil=30.0),
        ])
        for params in (
            {"min_ring_mm": 1e308},
            {"min_ring_mm": 0.1, "min_hole_mm": 1e308},
        ):
            with self.subTest(params=list(params)):
                r = E.evaluate(self._a("pcb_pad_annular_ring", params), self._ctx(b))
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)

    def test_mounting_holes_present_overflowing_mm_params_are_errors(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[
            PcbPad("H1", "1", "GND", 100.0, 100.0, 80.0, 80.0, 12, hole_mil=40.0),
        ])
        for params in (
            {"min_count": 1, "designators": ["H1"], "min_hole_mm": 1e308},
            {"min_count": 1, "designators": ["H1"], "min_hole_mm": 0.1, "max_hole_mm": 1e308},
        ):
            with self.subTest(params=list(params)):
                r = E.evaluate(self._a("pcb_mounting_holes_present", params), self._ctx(b))
                self.assertEqual(r.verdict, Verdict.ERROR, r.note)

    def test_via_stub_max_nan_track_or_pad_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack, PcbVia
        from assertboard.evidence.runtime import RuntimeEvidence

        nan = float("nan")
        stackup = {
            "unit": "mm", "totalThickness": 0.47,
            "layers": [
                {"layerId": 1, "layerName": "Top", "layerType": "TOP", "kind": "copper", "zIndex": 1000, "thickness": 0.035},
                {"layerId": 101, "layerName": "Core", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1001, "thickness": 0.4},
                {"layerId": 2, "layerName": "Bottom", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000, "thickness": 0.035},
            ],
        }
        rt = RuntimeEvidence(
            available=True, source="fresh", cli_version="test",
            pcb={"pcbs": [{"name": "PCB", "uuid": "pcb", "ready": True, "copperLayerCount": 2, "stackup": stackup}]},
            production={"board": {"pours": []}},
        )
        via = PcbVia("SIG", 300.0, 300.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        t_top = PcbTrack("SIG", 1, 6.0, 100.0, 300.0, 300.0, 300.0, record_id="t1")
        t_bot = PcbTrack("SIG", 2, 6.0, 300.0, 300.0, 500.0, 300.0, record_id="t2")
        params = {"net": "SIG", "max_stub_mm": 0.3}
        ctx_ok = self._ctx(self._blank_board(tracks=[t_top, t_bot], vias=[via]))
        ctx_ok._runtime = rt
        ctx_ok._runtime_loaded = True
        r_ok = E.evaluate(self._a("pcb_via_stub_max", params), ctx_ok)
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.note)

        t_bad = PcbTrack("SIG", 2, 6.0, nan, nan, nan, nan, record_id="t3")
        ctx_track = self._ctx(self._blank_board(tracks=[t_top, t_bot, t_bad], vias=[via]))
        ctx_track._runtime = rt
        ctx_track._runtime_loaded = True
        r_track = E.evaluate(self._a("pcb_via_stub_max", params), ctx_track)
        self.assertEqual(r_track.verdict, Verdict.UNVERIFIABLE)

        pad_bad = PcbPad("U1", "1", "SIG", 350.0, 300.0, 20.0, 20.0, 2, angle_deg=nan)
        ctx_pad = self._ctx(self._blank_board(pads=[pad_bad], tracks=[t_top, t_bot], vias=[via]))
        ctx_pad._runtime = rt
        ctx_pad._runtime_loaded = True
        r_pad = E.evaluate(self._a("pcb_via_stub_max", params), ctx_pad)
        self.assertEqual(r_pad.verdict, Verdict.UNVERIFIABLE)

        bad_layers = [dict(row) for row in stackup["layers"]]
        bad_layers[1]["thickness"] = 10**400
        bad_rt = RuntimeEvidence(
            available=True, source="fresh", cli_version="test",
            pcb={"pcbs": [{"name": "PCB", "uuid": "pcb", "ready": True, "copperLayerCount": 2, "stackup": {**stackup, "layers": bad_layers}}]},
            production={"board": {"pours": []}},
        )
        ctx_bad_stackup = self._ctx(self._blank_board(tracks=[t_top, t_bot], vias=[via]))
        ctx_bad_stackup._runtime = bad_rt
        ctx_bad_stackup._runtime_loaded = True
        r_stack = E.evaluate(self._a("pcb_via_stub_max", params), ctx_bad_stackup)
        self.assertEqual(r_stack.verdict, Verdict.UNVERIFIABLE, r_stack.note)
        self.assertNotIn("求值异常", r_stack.note or "")

    def test_via_in_pad_nan_pad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        nan = float("nan")
        b = self._blank_board(
            pads=[
                PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1, angle_deg=nan),
                PcbPad("U2", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1),
            ],
            vias=[PcbVia("GND", 100.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
        )
        r = E.evaluate(self._a("pcb_via_in_pad_check", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_mounting_hole_clearance_nan_pad_angle_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        b = self._blank_board(
            pads=[
                PcbPad("H1", "1", "GND", 2000.0, 2000.0, 120.0, 120.0, 12, hole_mil=120.0),
                PcbPad("U1", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1, angle_deg=float("nan")),
            ],
            components={"U1": PcbComponent("U1", 1000.0, 1000.0, 0.0, 1)},
        )
        r = E.evaluate(
            self._a(
                "pcb_mounting_hole_clearance",
                {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_creepage_nan_pad_angle_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[
                PcbPad("H1", "1", "HV", 100.0, 100.0, 20.0, 20.0, 1, angle_deg=float("nan")),
                PcbPad("L1", "1", "LV", 100.0, 1000.0, 20.0, 20.0, 1),
            ],
        )
        r = E.evaluate(
            self._a("pcb_creepage_hv_clearance", {"hv_nets": ["HV"], "lv_nets": ["LV"], "min_clearance_mm": 1.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_tombstone_nan_track_width_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbTrack

        nan = float("nan")
        b = self._blank_board(
            components={"R1": PcbComponent("R1", 110.0, 100.0, 0.0, 1)},
            pads=[
                PcbPad("R1", "1", "A", 100.0, 100.0, 10.0, 10.0, 1),
                PcbPad("R1", "2", "B", 120.0, 100.0, 10.0, 10.0, 1),
            ],
            tracks=[
                PcbTrack("A", 1, 10.0, 100.0, 100.0, 80.0, 100.0, record_id="ta"),
                PcbTrack("B", 1, nan, 120.0, 100.0, 160.0, 100.0, record_id="tb_bad"),
                PcbTrack("B", 1, 15.0, 120.0, 100.0, 160.0, 100.0, record_id="tb_ok"),
            ],
        )
        r = E.evaluate(self._a("pcb_tombstone_pad_symmetry", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_height_zone_nan_component_coord_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbComponent

        zones = [{"name": "LOW", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 50, "y_max_mm": 50, "max_height_mm": 2.0}]
        params = {"zones": zones, "heights_mm": {"C1": 1.0}}
        b_ok = self._blank_board(components={"C1": PcbComponent("C1", 100.0, 100.0, 0.0, 1)})
        self.assertEqual(E.evaluate(self._a("pcb_component_height_zone", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(components={"C1": PcbComponent("C1", float("nan"), 100.0, 0.0, 1)})
        self.assertEqual(E.evaluate(self._a("pcb_component_height_zone", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_antenna_guard_nan_pad_or_track_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        nan = float("nan")
        pads = [
            PcbPad("Y1", "1", "XTAL_I", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("Y1", "2", "XTAL_O", 200.0, 100.0, 20.0, 20.0, 1),
        ]
        params = {"designators": ["Y1"]}
        b_ok = self._blank_board(
            pads=pads,
            tracks=[PcbTrack("SPI_CLK", 2, 6.0, 0.0, 300.0, 300.0, 300.0)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_antenna_and_crystal_guard", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_pad = self._blank_board(
            pads=[PcbPad("Y1", "1", "XTAL_I", 100.0, 100.0, nan, 20.0, 1), pads[1]],
            tracks=[PcbTrack("SPI_CLK", 2, 6.0, 0.0, 300.0, 300.0, 300.0)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_antenna_and_crystal_guard", params), self._ctx(b_pad)).verdict, Verdict.UNVERIFIABLE)
        b_track = self._blank_board(
            pads=pads,
            tracks=[PcbTrack("SPI_CLK", 2, 6.0, nan, 300.0, 300.0, 300.0)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_antenna_and_crystal_guard", params), self._ctx(b_track)).verdict, Verdict.UNVERIFIABLE)

    def test_stub_trace_max_length_nan_track_or_pad_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        nan = float("nan")
        pads = [
            PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1),
        ]
        main_tr = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 300.0, 100.0, record_id="main")
        params = {"nets": ["HS_P"], "max_stub_mm": 0.5}
        b_ok = self._blank_board(pads=pads, tracks=[main_tr])
        self.assertEqual(E.evaluate(self._a("pcb_stub_trace_max_length", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        bad_tr = PcbTrack("HS_P", 1, 6.0, nan, 100.0, 200.0, 200.0, record_id="bad")
        b_track = self._blank_board(pads=pads, tracks=[main_tr, bad_tr])
        self.assertEqual(E.evaluate(self._a("pcb_stub_trace_max_length", params), self._ctx(b_track)).verdict, Verdict.UNVERIFIABLE)
        b_pad = self._blank_board(pads=pads + [PcbPad("U3", "1", "HS_P", nan, 100.0, 20.0, 20.0, 1)], tracks=[main_tr])
        self.assertEqual(E.evaluate(self._a("pcb_stub_trace_max_length", params), self._ctx(b_pad)).verdict, Verdict.UNVERIFIABLE)

    def test_stub_trace_max_length_unknown_layer_or_via_position_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack, PcbVia

        pads = [
            PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1),
        ]
        main_tr = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 300.0, 100.0, record_id="main")
        stub_bad_layer = PcbTrack(
            "HS_P", 0, 6.0, 150.0, 100.0, 150.0, 900.0,
            source_layer_known=False, record_id="badlayer",
        )
        params = {"nets": ["HS_P"], "max_stub_mm": 0.5, "layer_ids": [1]}
        b_layer = self._blank_board(pads=pads, tracks=[main_tr, stub_bad_layer])
        r_layer = E.evaluate(self._a("pcb_stub_trace_max_length", params), self._ctx(b_layer))
        self.assertEqual(r_layer.verdict, Verdict.UNVERIFIABLE, r_layer.note)
        self.assertIn("层/几何/长度未知", r_layer.note)

        long_tr = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 500.0, 100.0, record_id="tr1")
        via_known = PcbVia("HS_P", 500.0, 100.0, 10.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        via_unknown = PcbVia(
            "HS_P", 500.0, 100.0, 10.0, 20.0, source_position_known=False, record_id="v2",
        )
        params_no_filter = {"nets": ["HS_P"], "max_stub_mm": 0.5}
        b_known = self._blank_board(pads=pads[:1], tracks=[long_tr], vias=[via_known])
        self.assertEqual(
            E.evaluate(self._a("pcb_stub_trace_max_length", params_no_filter), self._ctx(b_known)).verdict,
            Verdict.PASS,
        )
        b_unknown = self._blank_board(pads=pads[:1], tracks=[long_tr], vias=[via_unknown])
        r_unknown = E.evaluate(self._a("pcb_stub_trace_max_length", params_no_filter), self._ctx(b_unknown))
        self.assertEqual(r_unknown.verdict, Verdict.UNVERIFIABLE, r_unknown.note)
        self.assertIn("位置未知的过孔", r_unknown.note)

    def test_component_rotation_alignment_nan_angle_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbComponent

        b_ok = self._blank_board(components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)})
        self.assertEqual(E.evaluate(self._a("pcb_component_rotation_alignment", {}), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(components={"U1": PcbComponent("U1", 100.0, 100.0, float("nan"), 1)})
        self.assertEqual(E.evaluate(self._a("pcb_component_rotation_alignment", {}), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_layer_copper_balance_nan_track_coords_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        params = {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0, "min_total_length_mm": 5.0}
        b_ok = self._blank_board(tracks=[
            PcbTrack("A", 1, 6.0, 0.0, 0.0, 1000.0, 0.0),
            PcbTrack("B", 2, 6.0, 0.0, 0.0, 800.0, 0.0),
        ])
        self.assertEqual(E.evaluate(self._a("pcb_layer_copper_usage_balance", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(tracks=[
            PcbTrack("A", 1, 6.0, 0.0, 0.0, 1000.0, 0.0),
            PcbTrack("B", 2, 6.0, 0.0, 0.0, 800.0, 0.0),
            PcbTrack("C", 1, 6.0, float("nan"), 0.0, 10.0, 0.0),
        ])
        self.assertEqual(E.evaluate(self._a("pcb_layer_copper_usage_balance", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_pad_distance_nan_coord_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        components = {"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1), "C1": PcbComponent("C1", 300.0, 100.0, 0.0, 1)}
        params = {"from": {"designator": "C1"}, "to": {"designator": "U1", "pin": "1"}, "max_mm": 10.0}
        b_ok = self._blank_board(
            components=components,
            pads=[PcbPad("U1", "1", "VCC", 100.0, 100.0, 20.0, 20.0, 1), PcbPad("C1", "1", "VCC", 300.0, 100.0, 20.0, 20.0, 1)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_pad_distance", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(
            components=components,
            pads=[PcbPad("U1", "1", "VCC", float("nan"), 100.0, 20.0, 20.0, 1), PcbPad("C1", "1", "VCC", 300.0, 100.0, 20.0, 20.0, 1)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_pad_distance", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_courtyard_clearance_nan_pad_geometry_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        components = {"R1": PcbComponent("R1", 200.0, 200.0, 0.0, 1), "R2": PcbComponent("R2", 350.0, 200.0, 0.0, 1)}
        params = {"min_clearance_mm": 0.5}
        b_ok = self._blank_board(
            components=components,
            pads=[
                PcbPad("R1", "1", "A", 180.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R1", "2", "B", 220.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R2", "1", "B", 330.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R2", "2", "C", 370.0, 200.0, 30.0, 30.0, 1),
            ],
        )
        self.assertEqual(E.evaluate(self._a("pcb_component_courtyard_clearance", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(
            components=components,
            pads=[
                PcbPad("R1", "1", "A", 180.0, 200.0, float("nan"), 30.0, 1),
                PcbPad("R1", "2", "B", 220.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R2", "1", "B", 330.0, 200.0, 30.0, 30.0, 1),
                PcbPad("R2", "2", "C", 370.0, 200.0, 30.0, 30.0, 1),
            ],
        )
        self.assertEqual(E.evaluate(self._a("pcb_component_courtyard_clearance", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_fiducial_markers_nan_coord_or_outline_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent

        params = {"min_count": 3}
        comps = {
            "FID1": PcbComponent("FID1", 300.0, 300.0, 0.0, 1),
            "FID2": PcbComponent("FID2", 3000.0, 300.0, 0.0, 1),
            "FID3": PcbComponent("FID3", 300.0, 3000.0, 0.0, 1),
        }
        b_ok = self._blank_board(components=comps)
        self.assertEqual(E.evaluate(self._a("pcb_fiducial_markers_present", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        bad_comps = dict(comps)
        bad_comps["FID2"] = PcbComponent("FID2", float("nan"), 300.0, 0.0, 1)
        b_nan = self._blank_board(components=bad_comps)
        self.assertEqual(E.evaluate(self._a("pcb_fiducial_markers_present", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)
        b_outline = PcbBoard(
            "nan-fid.epcb2",
            outline_points=[(0.0, 0.0), (float("nan"), 0.0), (4000.0, 4000.0), (0.0, 4000.0)],
            components=comps,
        )
        self.assertEqual(E.evaluate(self._a("pcb_fiducial_markers_present", params), self._ctx(b_outline)).verdict, Verdict.UNVERIFIABLE)

    def test_signal_layer_reference_nan_zindex_or_inf_dielectric_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPour
        from assertboard.evidence.runtime import RuntimeEvidence

        nan = float("nan")
        board = self._blank_board(pours=[PcbPour("GND", 2, name="P_GND")])
        params = {"signal_layer_ids": [1], "reference_nets": ["GND"], "max_dielectric_mm": 1.0}

        def _rt(layers):
            return RuntimeEvidence(
                available=True, source="fresh", cli_version="test",
                pcb={"pcbs": [{"name": "PCB", "uuid": "pcb", "ready": True, "copperLayerCount": 2,
                               "stackup": {"unit": "mm", "totalThickness": 0.47, "layers": layers}}]},
                production={"board": {"pours": []}},
            )

        def _eval(rt):
            ctx = self._ctx(board)
            ctx._runtime = rt
            ctx._runtime_loaded = True
            return E.evaluate(self._a("pcb_signal_layer_reference_adjacent", params), ctx)

        layers_ok = [
            {"layerId": 1, "layerName": "Top", "layerType": "TOP", "kind": "copper", "zIndex": 1000, "thickness": 0.035},
            {"layerId": 101, "layerName": "Core", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1001, "thickness": 0.4},
            {"layerId": 2, "layerName": "Bottom", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000, "thickness": 0.035},
        ]
        self.assertEqual(_eval(_rt(layers_ok)).verdict, Verdict.PASS)
        layers_nan_z = [dict(row) for row in layers_ok]
        layers_nan_z[0]["zIndex"] = nan
        self.assertEqual(_eval(_rt(layers_nan_z)).verdict, Verdict.UNVERIFIABLE)
        layers_huge = [
            {"layerId": 1, "layerName": "Top", "layerType": "TOP", "kind": "copper", "zIndex": 1000, "thickness": 0.035},
            {"layerId": 101, "layerName": "D1", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1001, "thickness": 1e308},
            {"layerId": 102, "layerName": "D2", "layerType": "DIELECTRIC", "kind": "dielectric", "zIndex": 1002, "thickness": 1e308},
            {"layerId": 2, "layerName": "Bottom", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000, "thickness": 0.035},
        ]
        self.assertEqual(_eval(_rt(layers_huge)).verdict, Verdict.UNVERIFIABLE)
        # 叠层条目不是对象或类别未知时，不能静默跳过（可能藏着未计入的铜层）
        self.assertEqual(_eval(_rt([*layers_ok, "bad"])).verdict, Verdict.UNVERIFIABLE)
        layers_unknown_kind = [
            {"layerId": 1, "layerName": "Top", "layerType": "TOP", "kind": "mystery", "zIndex": 1000, "thickness": 0.035},
        ]
        self.assertEqual(_eval(_rt(layers_unknown_kind)).verdict, Verdict.UNVERIFIABLE)
        # 运行时覆铜记录格式异常时不能静默忽略（可能漏掉参考平面或错误网络）
        rt_bad_pours = _rt(layers_ok)
        rt_bad_pours.production["board"]["pours"] = ["bad"]
        self.assertEqual(_eval(rt_bad_pours).verdict, Verdict.UNVERIFIABLE)
        rt_null_net = _rt(layers_ok)
        rt_null_net.production["board"]["pours"] = [{"layer": 2, "net": None}]
        self.assertEqual(_eval(rt_null_net).verdict, Verdict.UNVERIFIABLE)
        # 运行时生产数据 board 本身格式异常时，不能静默忽略运行时覆铜退回源码覆铜
        rt_bad_board = _rt(layers_ok)
        rt_bad_board.production["board"] = "bad"
        self.assertEqual(_eval(rt_bad_board).verdict, Verdict.UNVERIFIABLE)
        # 铜层 layerId 重复或不是整数时，无法唯一确定物理叠层
        layers_dup = [dict(row) for row in layers_ok]
        layers_dup[2]["layerId"] = layers_dup[0]["layerId"]
        self.assertEqual(_eval(_rt(layers_dup)).verdict, Verdict.UNVERIFIABLE)
        layers_bad_id = [dict(row) for row in layers_ok]
        layers_bad_id[0]["layerId"] = "1"
        self.assertEqual(_eval(_rt(layers_bad_id)).verdict, Verdict.UNVERIFIABLE)
        # 铜层/介质层 zIndex 重复时物理顺序不唯一，不得按排序结果继续判定
        layers_dup_z = [dict(row) for row in layers_ok]
        layers_dup_z[2]["zIndex"] = layers_dup_z[0]["zIndex"]
        self.assertEqual(_eval(_rt(layers_dup_z)).verdict, Verdict.UNVERIFIABLE)
        # 叠层铜层数与 copperLayerCount 不一致时不能继续按其中一方判定
        rt_count_bad = _rt(layers_ok)
        rt_count_bad.pcb["pcbs"][0]["copperLayerCount"] = 4
        self.assertEqual(_eval(rt_count_bad).verdict, Verdict.UNVERIFIABLE)

    def test_testpoint_coverage_nan_pad_dims_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbPad

        params = {"required_nets": ["VCC"], "allow_outer_pad_diameter_mm": 1.0}
        b_ok = self._blank_board(pads=[PcbPad("C1", "1", "VCC", 100.0, 100.0, 100.0, 100.0, 1)])
        self.assertEqual(E.evaluate(self._a("pcb_testpoint_coverage", params), self._ctx(b_ok)).verdict, Verdict.PASS)
        b_nan = self._blank_board(pads=[PcbPad("C1", "1", "VCC", 100.0, 100.0, float("nan"), 100.0, 1)])
        self.assertEqual(E.evaluate(self._a("pcb_testpoint_coverage", params), self._ctx(b_nan)).verdict, Verdict.UNVERIFIABLE)

    def test_copper_edge_clearance_malformed_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[PcbPad("U1", "1", "VCC", 1000.0, 1000.0, 20.0, 20.0, 1)])
        b.outline_points = [(0.0, 0.0), ("oops", 0.0), (4000.0, 4000.0), (0.0, 4000.0)]
        r = E.evaluate(self._a("pcb_copper_edge_clearance", {"min_clearance_mm": 0.3}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_board_outline_malformed_or_overflow_coords_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbBoard

        params = {}
        b_bad = PcbBoard("bad.epcb2", outline_points=[(0.0, 0.0), ("oops", 0.0), (100.0, 100.0)])
        self.assertEqual(E.evaluate(self._a("pcb_board_outline_valid", params), self._ctx(b_bad)).verdict, Verdict.UNVERIFIABLE)
        huge = 1e308
        b_huge = PcbBoard(
            "huge.epcb2",
            outline_points=[(0.0, 0.0), (huge, 0.0), (huge, huge), (0.0, huge)],
        )
        self.assertEqual(E.evaluate(self._a("pcb_board_outline_valid", params), self._ctx(b_huge)).verdict, Verdict.UNVERIFIABLE)


    def test_fiducial_degenerate_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent

        b = self._blank_board(components={
            "FID1": PcbComponent("FID1", 500.0, 500.0, 0.0, 1),
            "FID2": PcbComponent("FID2", 3000.0, 500.0, 0.0, 1),
            "FID3": PcbComponent("FID3", 2000.0, 3000.0, 0.0, 1),
        })
        b.outline_points = [(500.0, 500.0), (500.0, 500.0), (500.0, 500.0)]
        r = E.evaluate(
            self._a("pcb_fiducial_markers_present", {
                "min_count": 3, "min_edge_mm": 3.0, "min_spacing_mm": 10.0,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("板框退化", r.note)

    def test_copper_edge_clearance_huge_track_and_via_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[PcbTrack("SIG", 1, 6.0, 1.5e308, 1.5e308, 1.5e308, 1.5e308, record_id="t1")],
            vias=[PcbVia(net="SIG", x_mil=1.5e308, y_mil=1.5e308, hole_mil=10.0, diameter_mil=20.0, record_id="v1")],
        )
        r = E.evaluate(
            self._a("pcb_copper_edge_clearance", {
                "include": ["tracks", "vias"], "min_clearance_mm": 0.2,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("无法计算", r.note)

    def test_copper_edge_clearance_zero_angle_arc_is_unverifiable_not_error(self):
        from assertboard.evidence.pcb import PcbArc

        b = self._blank_board(
            arcs=[PcbArc("SIG", 1, 6.0, 100.0, 100.0, 200.0, 100.0, 0.0, record_id="a0")],
        )
        r = E.evaluate(
            self._a("pcb_copper_edge_clearance", {
                "include": ["tracks"], "min_clearance_mm": 0.2,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("圆心角退化", r.note)

    def test_mounting_hole_distance_overflow_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbTrack, PcbVia

        b = self._blank_board(
            pads=[PcbPad("H1", "1", "GND", 0.0, 0.0, 120.0, 120.0, 12, hole_mil=120.0)],
            components={"U1": PcbComponent("U1", 1.5e308, 1.5e308, 0.0, 1)},
            tracks=[PcbTrack("SIG", 1, 10.0, -1e308, 0.0, 1e308, 0.0, record_id="t1")],
            vias=[PcbVia(net="SIG", x_mil=1.5e308, y_mil=1.5e308, hole_mil=10.0, diameter_mil=20.0, record_id="v1")],
        )
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {
                "designators": ["H1"], "keepout_radius_mm": 3.2,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("无法核对", r.note)

    def test_mounting_hole_degenerate_outline_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[PcbPad("H1", "1", "GND", 500.0, 500.0, 120.0, 120.0, 12, hole_mil=120.0)],
        )
        b.outline_points = [(500.0, 500.0), (500.0, 500.0), (500.0, 500.0)]
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {
                "designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("板框退化", r.note)

    def test_crystal_load_mismatch_overflow_is_not_silent_pass(self):
        def _nl(c1v, c2v):
            return {"version": "5", "components": {
                "y1": {"props": {"Designator": "Y1", "Value": "8MHz"},
                       "pinInfoMap": {"1": {"net": "XI"}, "2": {"net": "XO"}}},
                "c1": {"props": {"Designator": "C1", "Value": c1v},
                       "pinInfoMap": {"1": {"net": "XI"}, "2": {"net": "GND"}}},
                "c2": {"props": {"Designator": "C2", "Value": c2v},
                       "pinInfoMap": {"1": {"net": "XO"}, "2": {"net": "GND"}}},
            }}

        params = {
            "crystal_designator": "Y1", "pin_a": "1", "pin_b": "2",
            "gnd_net": "GND", "max_cap_mismatch_pct": 5.0,
        }
        big1 = "16" + "0" * 307 + "F"
        big2 = "15" + "0" * 307 + "F"
        r = E.evaluate(self._a("crystal_load_network", params), self._ctx(self._blank_board(), netlist_json=_nl(big1, big2)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("偏差", r.violations[0].actual)

        r2 = E.evaluate(
            self._a("crystal_load_network", params),
            self._ctx(self._blank_board(), netlist_json=_nl("9" * 400 + "F", "10p")),
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("超出可计算范围", r2.note)

    def test_via_to_via_clearance_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbVia

        b = self._blank_board(
            vias=[
                PcbVia("A", -1e308, 0.0, 10.0, 20.0, record_id="v1"),
                PcbVia("B", 1e308, 0.0, 10.0, 20.0, record_id="v2"),
            ]
        )
        r = E.evaluate(
            self._a("pcb_via_to_via_clearance", {"min_hole_wall_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("溢出", r.note)

    def test_hole_to_hole_overflow_is_unverifiable_not_pass_or_fail(self):
        from assertboard.evidence.pcb import PcbVia

        b_far = self._blank_board(
            vias=[
                PcbVia("A", -1e308, 0.0, 10.0, 20.0, record_id="v1"),
                PcbVia("B", 1e308, 0.0, 10.0, 20.0, record_id="v2"),
            ]
        )
        r_far = E.evaluate(
            self._a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b_far),
        )
        self.assertEqual(r_far.verdict, Verdict.UNVERIFIABLE)
        b_big = self._blank_board(
            vias=[
                PcbVia("A", 0.0, 0.0, 1.6e308, 1.7e308, record_id="v1"),
                PcbVia("B", 100.0, 0.0, 1.6e308, 1.7e308, record_id="v2"),
            ]
        )
        r_big = E.evaluate(
            self._a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b_big),
        )
        self.assertEqual(r_big.verdict, Verdict.FAIL)
        self.assertNotIn("inf", r_big.violations[0].actual)

    def test_hole_to_hole_negative_pad_drill_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[
                PcbPad("J1", "1", "A", 0.0, 0.0, 40.0, 40.0, 1, hole_mil=20.0),
                PcbPad("J1", "2", "B", 500.0, 0.0, 40.0, 40.0, 1, hole_mil=20.0),
                PcbPad("J2", "1", "C", 0.0, 0.0, 40.0, 40.0, 1, hole_mil=-20.0),
            ]
        )
        r = E.evaluate(
            self._a("pcb_hole_to_hole_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_arc_sampling_large_coordinates_finite_and_connects(self):
        from assertboard.evidence.connectivity import analyze_net, sample_arc_segments
        from assertboard.evidence.geometry import arc_points
        from assertboard.evidence.pcb import PcbArc, PcbPad

        x1 = 1e308
        x2 = x1 - 2e292
        arc = PcbArc("SIG", 1, 10.0, x1, 0.0, x2, 0.0, 30.0, "DOT", record_id="a1")
        segs = sample_arc_segments(arc)
        self.assertTrue(segs)
        for sx1, sy1, sx2, sy2 in segs:
            self.assertTrue(all(math.isfinite(v) for v in (sx1, sy1, sx2, sy2)))
        pts = arc_points(x1, 0.0, x2, 0.0, 30.0)
        self.assertTrue(pts)
        self.assertTrue(all(math.isfinite(px) and math.isfinite(py) for px, py in pts))
        b = self._blank_board(
            pads=[
                PcbPad("J1", "1", "SIG", x1, 0.0, 100.0, 100.0, 1),
                PcbPad("J1", "2", "SIG", x2, 0.0, 100.0, 100.0, 1),
            ],
            arcs=[arc],
        )
        net = analyze_net(b, "SIG")
        self.assertEqual(len(net.groups), 1, net.uncertain)

    def test_via_in_pad_negative_drill_pad_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        b = self._blank_board(
            pads=[PcbPad("U1", "1", "GND", 100.0, 100.0, 20.0, 20.0, 1, hole_mil=-10.0)],
            vias=[PcbVia("GND", 500.0, 500.0, 8.0, 16.0, record_id="v1")],
        )
        r = E.evaluate(self._a("pcb_via_in_pad_check", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_mounting_hole_clearance_negative_drill_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[
                PcbPad("H1", "1", "", 0.0, 0.0, 200.0, 200.0, 12, hole_mil=120.0),
                PcbPad("U1", "1", "GND", 1000.0, 1000.0, 20.0, 20.0, 1, hole_mil=-10.0),
            ]
        )
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {"min_hole_mm": 2.0, "keepout_radius_mm": 3.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_mounting_hole_clearance_designator_negative_drill_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        b = self._blank_board(
            components={"H1": PcbComponent("H1", 1000.0, 1000.0, 0.0, 1)},
            pads=[PcbPad("H1", "1", "GND", 1000.0, 1000.0, 160.0, 160.0, 12, hole_mil=-126.0)],
        )
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {"designators": ["H1"], "keepout_radius_mm": 3.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_bga_escape_negative_via_drill_or_diameter_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        for hole, dia in ((-8.0, 16.0), (8.0, -16.0)):
            b = self._blank_board(
                pads=[PcbPad("U1", "1", "N", 500.0, 500.0, 40.0, 40.0, 1)],
                vias=[PcbVia("N", 500.0, 500.0, hole, dia, record_id="v1")],
            )
            r = E.evaluate(
                self._a(
                    "pcb_bga_escape_via_pitch",
                    {"designator": "U1", "min_via_pitch_mm": 0.1, "max_hole_mm": 0.25, "max_diameter_mm": 0.5},
                ),
                self._ctx(b),
            )
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, f"hole={hole} dia={dia}: {r.evidence}")

    def test_silkscreen_over_pad_negative_drill_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbSilkMark

        b = self._blank_board(
            pads=[PcbPad("R1", "1", "SIG", 100.0, 100.0, 30.0, 30.0, 1, hole_mil=-10.0)],
            silk_marks=[PcbSilkMark(layer_id=3, kind="string", x_mil=200.0, y_mil=200.0, text="R1", record_id="s1")],
        )
        r = E.evaluate(self._a("pcb_silkscreen_over_pad", {}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_pad_to_pad_clearance_through_hole_pad_spans_layers(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[
                PcbPad("J1", "1", "N1", 100.0, 100.0, 60.0, 60.0, 1, hole_mil=40.0),
                PcbPad("U1", "1", "N2", 110.0, 100.0, 60.0, 60.0, 2),
                PcbPad("U2", "1", "N3", 500.0, 100.0, 60.0, 60.0, 1),
            ]
        )
        r = E.evaluate(self._a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.1}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

    def test_courtyard_clearance_component_without_pads_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        b = self._blank_board(
            components={
                "U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1),
                "U2": PcbComponent("U2", 500.0, 500.0, 0.0, 1),
                "U3": PcbComponent("U3", 1000.0, 1000.0, 0.0, 1),
            },
            pads=[
                PcbPad("U1", "1", "N1", 100.0, 100.0, 40.0, 40.0, 1),
                PcbPad("U3", "1", "N3", 1000.0, 1000.0, 40.0, 40.0, 1),
            ],
        )
        r = E.evaluate(self._a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.2}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_violation_coordinate_midpoint_avoids_overflow(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbVia

        big = 1e308
        comp = PcbComponent("U1", big, big, 0.0, 1)

        pads2 = [
            PcbPad("U1", "1", "N1", big, big, 20.0, 20.0, 1),
            PcbPad("U1", "2", "N2", big, big, 20.0, 20.0, 1),
        ]
        r_pad = E.evaluate(
            self._a("pcb_pad_to_pad_clearance", {"min_clearance_mm": 0.5}),
            self._ctx(self._blank_board(pads=pads2)),
        )
        self.assertEqual(r_pad.verdict, Verdict.FAIL, r_pad.note)
        self.assertNotIn("inf", r_pad.violations[0].pcb_x_mm.lower())

        pads6 = [
            PcbPad("U1", str(i), "N1" if i % 2 == 0 else "N2", big, big, 20.0, 20.0, 1)
            for i in range(6)
        ]
        r_silk = E.evaluate(
            self._a("pcb_solder_mask_bridge_check", {"min_pad_gap_mm": 0.2}),
            self._ctx(self._blank_board(components={"U1": comp}, pads=pads6)),
        )
        self.assertEqual(r_silk.verdict, Verdict.FAIL, r_silk.note)
        self.assertNotIn("inf", r_silk.violations[0].pcb_x_mm.lower())

        vias = [
            PcbVia("N1", big, big, 10.0, 20.0, record_id="v1"),
            PcbVia("N2", big, big, 10.0, 20.0, record_id="v2"),
        ]
        r_bga = E.evaluate(
            self._a("pcb_bga_escape_via_pitch", {"designator": "U1", "min_via_pitch_mm": 0.5}),
            self._ctx(self._blank_board(components={"U1": comp}, pads=pads2, vias=vias)),
        )
        self.assertEqual(r_bga.verdict, Verdict.FAIL, r_bga.note)
        self.assertNotIn("inf", r_bga.violations[0].pcb_x_mm.lower())

    def test_track_pad_clearance_negative_track_or_arc_width_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbArc, PcbPad, PcbTrack

        pad = PcbPad("U1", "1", "GND", 5000.0, 0.0, 20.0, 20.0, 1)
        a = self._a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2})

        b_track = self._blank_board(
            pads=[pad],
            tracks=[PcbTrack("SIG", 1, -10.0, 0.0, 0.0, 100.0, 0.0, record_id="neg-w")],
        )
        r_track = E.evaluate(a, self._ctx(b_track))
        self.assertEqual(r_track.verdict, Verdict.UNVERIFIABLE, r_track.note)

        b_arc = self._blank_board(
            pads=[pad],
            arcs=[PcbArc(
                net="SIG", layer_id=1, width_mil=-10.0,
                x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0,
                record_id="neg-arc",
            )],
        )
        r_arc = E.evaluate(a, self._ctx(b_arc))
        self.assertEqual(r_arc.verdict, Verdict.UNVERIFIABLE, r_arc.note)

    def test_thermal_via_array_rejects_negative_drill_or_diameter_as_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbVia

        comp = PcbComponent("U1", 1000.0, 1000.0, 0.0, 1)
        ep = PcbPad("U1", "EP", "GND", 1000.0, 1000.0, 120.0, 120.0, 1)
        params = {"designator": "U1", "thermal_net": "GND", "min_via_count": 1}
        cases = [
            ("negative-hole", PcbVia("GND", 1000.0, 1000.0, -11.8, 22.0, "v1", "NORMAL", "")),
            ("negative-diameter", PcbVia("GND", 1000.0, 1000.0, 11.8, -22.0, "v2", "NORMAL", "")),
        ]
        for label, via in cases:
            with self.subTest(label=label):
                b = self._blank_board(components={"U1": comp}, pads=[ep], vias=[via])
                r = E.evaluate(self._a("pcb_thermal_via_array", params), self._ctx(b))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)

    def test_via_size_negative_diameter_without_min_diameter_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbVia

        b = self._blank_board(vias=[PcbVia("N1", 100.0, 100.0, 12.0, -24.0, record_id="v1")])
        r = E.evaluate(
            self._a("pcb_via_size", {"min_hole_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_antenna_guard_detects_arc_trace_crossing_guard_region(self):
        from assertboard.evidence.pcb import PcbArc, PcbPad

        b = self._blank_board(
            pads=[PcbPad("Y1", "1", "XTAL_I", 1000.0, 1000.0, 40.0, 40.0, 1)],
            arcs=[PcbArc(
                net="SPI_CLK", layer_id=1, width_mil=10.0,
                x1=980.0, y1=1000.0, x2=1020.0, y2=1000.0, angle_deg=90.0,
                record_id="arc1",
            )],
        )
        r = E.evaluate(
            self._a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"]}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

    def test_net_track_layers_detects_modeled_arc_on_disallowed_layer(self):
        from assertboard.evidence.pcb import PcbArc, PcbTrack

        b = self._blank_board(
            tracks=[PcbTrack("SIG", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
            arcs=[PcbArc(
                net="SIG", layer_id=2, width_mil=10.0,
                x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0,
                record_id="arc1",
            )],
        )
        r = E.evaluate(
            self._a("pcb_net_track_layers", {"net": "SIG", "allowed_layer_ids": [1]}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("arc1", r.violations[0].detail)

    def test_track_pair_clearance_marks_modeled_arcs_as_unmeasured(self):
        from assertboard.evidence.pcb import PcbArc, PcbTrack

        b = self._blank_board(
            tracks=[
                PcbTrack("A", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="ta"),
                PcbTrack("B", 1, 10.0, 0.0, 500.0, 100.0, 500.0, record_id="tb"),
            ],
            arcs=[PcbArc(
                net="A", layer_id=1, width_mil=10.0,
                x1=0.0, y1=10.0, x2=100.0, y2=10.0, angle_deg=90.0,
                record_id="arc1",
            )],
        )
        r = E.evaluate(
            self._a("pcb_track_pair_clearance", {
                "nets": ["A", "B"], "layer_ids": [1], "min_clearance_mm": 0.2,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("建模圆弧", r.note)

    def test_via_track_clearance_marks_modeled_arcs_as_unmeasured(self):
        from assertboard.evidence.pcb import PcbArc, PcbTrack, PcbVia

        b = self._blank_board(
            tracks=[PcbTrack("SIG", 1, 10.0, 0.0, 500.0, 100.0, 500.0, record_id="ts")],
            vias=[PcbVia("V1", 0.0, 0.0, 12.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")],
            arcs=[PcbArc(
                net="SIG", layer_id=1, width_mil=10.0,
                x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0,
                record_id="arc1",
            )],
        )
        r = E.evaluate(
            self._a("pcb_via_track_clearance", {
                "via_net": "V1", "track_net": "SIG", "min_clearance_mm": 0.2,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("建模圆弧", r.note)

    def test_crosstalk_flags_modeled_arcs_as_unmeasured(self):
        from assertboard.evidence.pcb import PcbArc, PcbTrack

        arc_a = PcbArc(
            net="A", layer_id=1, width_mil=10.0,
            x1=0.0, y1=10.0, x2=100.0, y2=10.0, angle_deg=90.0, record_id="arcA",
        )
        b_xt = self._blank_board(
            tracks=[
                PcbTrack("A", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="ta"),
                PcbTrack("B", 1, 10.0, 0.0, 500.0, 100.0, 500.0, record_id="tb"),
            ],
            arcs=[arc_a],
        )
        r_xt = E.evaluate(
            self._a("pcb_parallel_crosstalk_3w", {"nets": ["A", "B"], "min_parallel_run_mm": 1.0}),
            self._ctx(b_xt),
        )
        self.assertEqual(r_xt.verdict, Verdict.UNVERIFIABLE, r_xt.note)
        self.assertIn("建模圆弧", r_xt.note)

    def test_violation_anchor_midpoint_avoids_overflow_in_track_checks(self):
        from assertboard.evidence.pcb import PcbTrack

        big = 1e308
        tr_big = PcbTrack("SIG", 1, 1.0, big, big, big, big, record_id="w1")
        r_width = E.evaluate(
            self._a("pcb_track_width", {"min_width_mm": 10.0}),
            self._ctx(self._blank_board(tracks=[tr_big])),
        )
        self.assertEqual(r_width.verdict, Verdict.FAIL, r_width.note)
        self.assertNotIn("inf", r_width.violations[0].pcb_x_mm.lower())

        b_pair = self._blank_board(tracks=[
            PcbTrack("A", 1, big, big, big, 9e307, 9e307, record_id="ta"),
            PcbTrack("B", 1, big, big, big, 9e307, 9e307, record_id="tb"),
        ])
        r_pair = E.evaluate(
            self._a("pcb_track_pair_clearance", {
                "nets": ["A", "B"], "layer_ids": [1], "min_clearance_mm": 0.5,
            }),
            self._ctx(b_pair),
        )
        self.assertEqual(r_pair.verdict, Verdict.FAIL, r_pair.note)
        self.assertNotIn("inf", r_pair.violations[0].pcb_x_mm.lower())

        tr_l2 = PcbTrack("SIG", 2, 10.0, big, big, big, big, record_id="l2")
        r_layers = E.evaluate(
            self._a("pcb_net_track_layers", {"net": "SIG", "allowed_layer_ids": [1]}),
            self._ctx(self._blank_board(tracks=[tr_l2])),
        )
        self.assertEqual(r_layers.verdict, Verdict.FAIL, r_layers.note)
        self.assertNotIn("inf", r_layers.violations[0].pcb_x_mm.lower())

        b_len = self._blank_board(tracks=[
            PcbTrack("P", 1, 10.0, big, big, big, big, record_id="tp"),
            PcbTrack("N", 1, 10.0, 0.0, 0.0, 1000.0, 0.0, record_id="tn"),
        ])
        r_len = E.evaluate(
            self._a("pcb_diff_pair_length_match", {
                "positive_net": "P", "negative_net": "N", "max_skew_mm": 0.5,
            }),
            self._ctx(b_len),
        )
        self.assertEqual(r_len.verdict, Verdict.FAIL, r_len.note)
        self.assertNotIn("inf", r_len.violations[0].pcb_x_mm.lower())

    def test_tombstone_symmetry_negative_drill_pad_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbTrack

        b = self._blank_board(
            components={"R1": PcbComponent("R1", 100.0, 100.0, 0.0, 1)},
            pads=[
                PcbPad("R1", "1", "N1", 80.0, 100.0, 30.0, 30.0, 1, hole_mil=-10.0),
                PcbPad("R1", "2", "N2", 120.0, 100.0, 30.0, 30.0, 1, hole_mil=-10.0),
            ],
            tracks=[
                PcbTrack("N1", 1, 6.0, 50.0, 100.0, 80.0, 100.0, record_id="t1"),
                PcbTrack("N2", 1, 6.0, 120.0, 100.0, 150.0, 100.0, record_id="t2"),
            ],
        )
        r = E.evaluate(self._a("pcb_tombstone_pad_symmetry", {"max_width_ratio": 2.5}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_trace_current_capacity_overflow_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbTrack

        b = self._blank_board(
            tracks=[PcbTrack("VIN", 1, 10.0, 0.0, 0.0, 1000.0, 0.0, record_id="t1")]
        )
        r_cu = E.evaluate(
            self._a("pcb_trace_current_capacity", {"net": "VIN", "current_a": 1.0, "copper_oz": 1.7e308}),
            self._ctx(b),
        )
        self.assertEqual(r_cu.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("铜厚换算溢出", r_cu.note)
        r_cur = E.evaluate(
            self._a("pcb_trace_current_capacity", {"net": "VIN", "current_a": 1e308}),
            self._ctx(b),
        )
        self.assertEqual(r_cur.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("所需线宽计算溢出", r_cur.note)

    def test_parallel_overlap_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbTrack

        b = self._blank_board(
            tracks=[
                PcbTrack("A", 1, 10.0, -1e308, 0.0, 1e308, 0.0, record_id="t1"),
                PcbTrack("B", 1, 10.0, -1e308, 20.0, 1e308, 20.0, record_id="t2"),
            ]
        )
        r1 = E.evaluate(
            self._a("pcb_parallel_crosstalk_3w", {"nets": ["A", "B"], "min_parallel_run_mm": 1.0}),
            self._ctx(b),
        )
        self.assertEqual(r1.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("溢出", r1.note)
        r2 = E.evaluate(
            self._a("pcb_diff_pair_coupling_and_split", {
                "positive_net": "A", "negative_net": "B", "gap_range_mm": [0.1, 0.5],
            }),
            self._ctx(b),
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)

    def test_voltage_divider_huge_resistance_is_unverifiable_not_error(self):
        huge = "9" * 400 + "R"
        nl = {"version": "5", "components": {
            "r1": {"props": {"Designator": "R1", "Value": huge},
                   "pinInfoMap": {"1": {"net": "VIN"}, "2": {"net": "FB"}}},
            "r2": {"props": {"Designator": "R2", "Value": "10k"},
                   "pinInfoMap": {"1": {"net": "FB"}, "2": {"net": "GND"}}},
        }}
        r = E.evaluate(
            self._a("voltage_divider_ratio", {
                "input_net": "VIN", "mid_net": "FB", "gnd_net": "GND", "ratio_range": [0.4, 0.6],
            }),
            self._ctx(self._blank_board(), netlist_json=nl),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("无法计算", r.note)

    def test_voltage_divider_denominator_overflow_is_unverifiable_not_fail(self):
        huge = "9" * 308 + "R"
        nl = {"version": "5", "components": {
            "r1": {"props": {"Designator": "R1", "Value": huge},
                   "pinInfoMap": {"1": {"net": "VIN"}, "2": {"net": "FB"}}},
            "r2": {"props": {"Designator": "R2", "Value": huge},
                   "pinInfoMap": {"1": {"net": "FB"}, "2": {"net": "GND"}}},
        }}
        r = E.evaluate(
            self._a("voltage_divider_ratio", {
                "input_net": "VIN", "mid_net": "FB", "gnd_net": "GND", "ratio_range": [0.4, 0.6],
            }),
            self._ctx(self._blank_board(), netlist_json=nl),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("总阻值溢出", r.note)

    def test_courtyard_clearance_pad_box_overflow_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad

        b = self._blank_board(
            components={
                "U1": PcbComponent("U1", 0.0, 0.0, 0.0, 1),
                "U2": PcbComponent("U2", 0.0, 0.0, 0.0, 1),
            },
            pads=[
                PcbPad("U1", "1", "", 1.5e308, 0.0, 1.7e308, 1.7e308, 1, angle_deg=45.0),
                PcbPad("U2", "1", "", 0.0, 0.0, 20.0, 20.0, 1),
            ],
        )
        r = E.evaluate(
            self._a("pcb_component_courtyard_clearance", {"min_clearance_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("溢出", r.note)

    def test_net_length_window_sum_overflow_is_unverifiable_not_fail(self):
        from assertboard.evidence.pcb import PcbTrack

        b = self._blank_board(tracks=[
            PcbTrack("SIG", 1, 6.0, 0.0, 0.0, 1e308, 0.0, record_id="t1"),
            PcbTrack("SIG", 1, 6.0, 0.0, 100.0, 1e308, 100.0, record_id="t2"),
        ])
        r = E.evaluate(
            self._a("pcb_net_length_window", {"net": "SIG", "range_mm": [0.0, 10.0]}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("累加溢出", r.note)

    def test_net_group_length_sum_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbTrack

        huge = 1e308
        tracks = [
            PcbTrack("A", 1, 10.0, 0.0, 0.0, huge, 0.0),
            PcbTrack("A", 1, 10.0, 0.0, 10.0, huge, 10.0),
            PcbTrack("B", 1, 10.0, 0.0, 20.0, huge, 20.0),
            PcbTrack("B", 1, 10.0, 0.0, 30.0, huge, 30.0),
        ]
        b = self._blank_board(tracks=tracks)
        r = E.evaluate(
            self._a("pcb_net_group_length_match", {"nets": ["A", "B"], "max_skew_mm": 5.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("累计长度溢出", r.note)

    def test_diff_pair_length_sum_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbTrack

        huge = 1e308
        tracks = [
            PcbTrack("A", 1, 10.0, 0.0, 0.0, huge, 0.0),
            PcbTrack("A", 1, 10.0, 0.0, 10.0, huge, 10.0),
            PcbTrack("B", 1, 10.0, 0.0, 20.0, huge, 20.0),
            PcbTrack("B", 1, 10.0, 0.0, 30.0, huge, 30.0),
        ]
        b = self._blank_board(tracks=tracks)
        r = E.evaluate(
            self._a(
                "pcb_diff_pair_length_match",
                {"positive_net": "A", "negative_net": "B", "max_skew_mm": 0.5},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("累计长度溢出", r.note)

    def test_layer_copper_balance_sum_overflow_is_unverifiable_not_pass(self):
        from assertboard.evidence.pcb import PcbTrack

        huge = 1e308
        tracks = [
            PcbTrack(f"A{i}", 1, 10.0, 0.0, float(i), huge, float(i))
            for i in range(80)
        ] + [
            PcbTrack(f"B{i}", 2, 10.0, 0.0, float(i + 100), huge, float(i + 100))
            for i in range(80)
        ]
        b = self._blank_board(tracks=tracks)
        r = E.evaluate(
            self._a(
                "pcb_layer_copper_usage_balance",
                {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0, "min_total_length_mm": 5.0},
            ),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("累计长度非有限", r.note)

    def test_board_outline_large_coords_do_not_error_and_crossing_is_detected(self):
        from assertboard.evidence.pcb import PcbBoard

        params = {}
        # 1e307 mil 下面积仍有限，但 x*1000 溢出后 round(inf) 曾抛 OverflowError -> ERROR。
        b_huge = PcbBoard(
            "huge-round.epcb2",
            outline_points=[(1e307, 0.0), (0.0, 0.0), (1e307, 1.0), (0.0, 1.0)],
        )
        r_huge = E.evaluate(self._a("pcb_board_outline_valid", params), self._ctx(b_huge))
        self.assertEqual(r_huge.verdict, Verdict.FAIL)
        self.assertNotIn("求值异常", r_huge.note)

        # 非相邻边在顶点 P1 接触（P1 落在边 P2-P3 上）。大坐标叉积曾溢出为 inf/NaN
        # 导致自交漏检而误判 PASS；归一化后必须报出相交。
        S = 10.0 ** 153.8
        b_touch = PcbBoard(
            "huge-touch.epcb2",
            outline_points=[(0.0, 0.0), (S, 0.0), (-S, 2.0 * S), (2.0 * S, -S)],
        )
        r_touch = E.evaluate(self._a("pcb_board_outline_valid", params), self._ctx(b_touch))
        self.assertEqual(r_touch.verdict, Verdict.FAIL)
        self.assertTrue(any("相交" in v.actual for v in r_touch.violations), r_touch.violations)

    def test_silkscreen_pin1_marker_distance_or_span_overflow_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent, PcbPad, PcbSilkMark

        params = {"designators": ["U1"], "marker_max_distance_mm": 2.5}
        b_dist = self._blank_board(
            components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", 1e308, 0.0, 20.0, 20.0, 1)],
            silk_marks=[PcbSilkMark(
                3, "line", -1e308, 0.0, record_id="m1",
                points=((-1e308, 0.0), (-1e308, 10.0)),
            )],
        )
        r_dist = E.evaluate(self._a("pcb_silkscreen_pin1_marker", params), self._ctx(b_dist))
        self.assertEqual(r_dist.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r_dist.violations, [])
        self.assertIn("溢出", r_dist.note)

        b_span = self._blank_board(
            components={"U1": PcbComponent("U1", 100.0, 100.0, 0.0, 1)},
            pads=[PcbPad("U1", "1", "", 100.0, 100.0, 20.0, 20.0, 1)],
            silk_marks=[PcbSilkMark(
                3, "line", -1e308, 0.0, record_id="m2",
                points=((-1e308, 0.0), (1e308, 0.0)),
            )],
        )
        r_span = E.evaluate(self._a("pcb_silkscreen_pin1_marker", params), self._ctx(b_span))
        self.assertEqual(r_span.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r_span.violations, [])
        self.assertIn("溢出", r_span.note)

    def test_copper_edge_clearance_huge_polygon_point_in_polygon_overflow(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad

        big = 1e200
        outline = [(big, 0.0), (0.0, big), (-big, 0.0), (0.0, -big)]
        pad = PcbPad("U1", "1", "VCC", 0.0, 1e190, 20.0, 20.0, 1)
        board = PcbBoard(
            "huge-diamond.epcb2",
            outline_points=outline,
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            pads=[pad],
        )
        params = {"min_clearance_mm": 0.2, "include": ["pads"]}
        r = E.evaluate(self._a("pcb_copper_edge_clearance", params), self._ctx(board))
        # 焊盘在超大菱形板框内部且铜边距极大，曾被 _point_in_polygon 溢出误判为板外 FAIL。
        self.assertEqual(r.verdict, Verdict.PASS, r.note)

    def test_geometry_point_in_polygon_huge_diamond_no_overflow(self):
        from assertboard.evidence.geometry import point_in_polygon

        big = 1e200
        diamond = [(big, 0.0), (0.0, big), (-big, 0.0), (0.0, -big)]
        self.assertTrue(point_in_polygon(0.0, 1e190, diamond))
        self.assertTrue(point_in_polygon(0.0, 3e190, diamond))
        self.assertFalse(point_in_polygon(0.0, 3e200, diamond))

    def _via_overflow_board(self):
        from assertboard.evidence.pcb import PcbBoard, PcbVia

        def _via(net, x, rid):
            return PcbVia(net, x, 0.0, 12.0, 20.0, record_id=rid, via_type="NORMAL", rule_name="")

        return PcbBoard(
            "via-overflow.epcb2",
            outline_points=[(0.0, 0.0), (1000.0, 0.0), (1000.0, 800.0), (0.0, 800.0)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            vias=[_via("NET_A", 1e308, "V1"), _via("NET_B", -1e308, "V2")],
        )

    def test_diff_pair_via_symmetry_distance_overflow_is_unverifiable(self):
        params = {
            "positive_net": "NET_A",
            "negative_net": "NET_B",
            "max_pair_distance_mm": 1.0,
            "require_same_span": True,
        }
        r = E.evaluate(self._a("pcb_diff_pair_via_symmetry", params), self._ctx(self._via_overflow_board()))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r.violations, [])
        self.assertIn("距离计算溢出", r.note)

    def test_return_via_proximity_distance_overflow_is_unverifiable(self):
        params = {
            "signal_net": "NET_A",
            "reference_net": "NET_B",
            "reference_layer_ids": [1, 2],
            "max_distance_mm": 1.5,
        }
        r = E.evaluate(self._a("pcb_return_via_proximity", params), self._ctx(self._via_overflow_board()))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(r.violations, [])
        self.assertIn("距离溢出", r.note)

    def test_keepout_huge_polygon_via_and_component_inside_is_detected(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbKeepout, PcbVia

        big = 1e200
        diamond = [(big, 0.0), (0.0, big), (-big, 0.0), (0.0, -big)]
        ko = PcbKeepout(
            record_id="ko1", name="KO", layer_id=12,
            prohibit_types=("VIA", "COMPONENT"), polygons=[diamond],
        )
        via = PcbVia("GND", 0.0, 1e190, 12.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        comp = PcbComponent("C1", 0.0, 1e190, 0.0, 1)
        b = PcbBoard(
            "huge-keepout.epcb2",
            outline_points=[(-big, -big), (big, -big), (big, big), (-big, big)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            keepouts=[ko],
            vias=[via],
            components={"C1": comp},
        )
        r = E.evaluate(
            self._a("pcb_keepout_zone_clear", {"prohibit_types": ["VIA", "COMPONENT"]}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("过孔 v1" in v.actual and "侵入禁布区" in v.actual for v in r.violations))
        self.assertTrue(any("器件 C1" in v.actual and "中心落入禁布区" in v.actual for v in r.violations))

    @staticmethod
    def _huge_square_board(**kwargs):
        from assertboard.evidence.pcb import PcbBoard

        big = 1.7e308
        return PcbBoard(
            "huge-connectivity.epcb2",
            outline_points=[(-big, -big), (big, -big), (big, big), (-big, big)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            **kwargs,
        )

    def test_net_routed_huge_track_width_sum_does_not_false_connect(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        w = 1e308
        pad1 = PcbPad("P1", "1", "N", 0.0, 0.0, 20.0, 20.0, 1)
        pad2 = PcbPad("P2", "1", "N", 1.4e308, 0.0, 20.0, 20.0, 1)
        t1 = PcbTrack("N", 1, w, 0.0, 0.0, 0.0, 0.0, record_id="t1")
        t2 = PcbTrack("N", 1, w, 1.5e308, 0.0, 1.5e308, 0.0, record_id="t2")
        r = E.evaluate(
            self._a("pcb_net_routed", {"nets": ["N"]}),
            self._ctx(self._huge_square_board(pads=[pad1, pad2], tracks=[t1, t2])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("P2.1" in v.actual for v in r.violations))

    def test_net_routed_huge_via_diameter_sum_does_not_false_connect(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        w = 1e308
        pad1 = PcbPad("P1", "1", "N", 0.0, 0.0, 20.0, 20.0, 1)
        pad2 = PcbPad("P2", "1", "N", 1.4e308, 0.0, 20.0, 20.0, 1)
        v1 = PcbVia("N", 0.0, 0.0, 12.0, w, record_id="v1", via_type="NORMAL", rule_name="")
        v2 = PcbVia("N", 1.5e308, 0.0, 12.0, w, record_id="v2", via_type="NORMAL", rule_name="")
        r = E.evaluate(
            self._a("pcb_net_routed", {"nets": ["N"]}),
            self._ctx(self._huge_square_board(pads=[pad1, pad2], vias=[v1, v2])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("P2.1" in v.actual for v in r.violations))

    def test_net_routed_huge_pad_radius_does_not_false_connect(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        big_pad = PcbPad("P1", "1", "N", 0.0, 0.0, 1.7e308, 1.7e308, 1)
        pad2 = PcbPad("P2", "1", "N", 1.5e308, 0.0, 20.0, 20.0, 1)
        tr = PcbTrack("N", 1, 10.0, 1.5e308, 0.0, 1.5e308, 0.0, record_id="far")
        r = E.evaluate(
            self._a("pcb_net_routed", {"nets": ["N"]}),
            self._ctx(self._huge_square_board(pads=[big_pad, pad2], tracks=[tr])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("孤立分组" in v.actual for v in r.violations))

    def test_net_routed_track_with_unknown_or_invalid_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        pads = [
            PcbPad("P1", "1", "N", 0.0, 0.0, 20.0, 20.0, 1),
            PcbPad("P2", "1", "N", 100.0, 0.0, 20.0, 20.0, 1),
        ]
        a = self._a("pcb_net_routed", {"nets": ["N"]})
        good = PcbTrack("N", 1, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="good")
        self.assertEqual(
            E.evaluate(a, self._ctx(self._blank_board(pads=pads, tracks=[good]))).verdict,
            Verdict.PASS,
        )
        bad_tracks = [
            PcbTrack("N", 1, 10.0, 0.0, 0.0, 100.0, 0.0, source_layer_known=False, record_id="unknown-layer"),
            PcbTrack("N", 1, 10.0, 0.0, 0.0, 100.0, 0.0, source_geometry_known=False, record_id="unknown-geom"),
            PcbTrack("N", 1, 10.0, float("nan"), 0.0, 100.0, 0.0, record_id="nan-coord"),
            PcbTrack("N", 1, -10.0, 0.0, 0.0, 100.0, 0.0, record_id="negative-width"),
        ]
        for tr in bad_tracks:
            with self.subTest(record_id=tr.record_id):
                r = E.evaluate(a, self._ctx(self._blank_board(pads=pads, tracks=[tr])))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
                self.assertTrue(any("未纳入连通性判定" in v.actual for v in r.violations) or "未纳入连通性判定" in r.note)

    def test_net_routed_invalid_pad_geometry_is_unverifiable_not_false_connected(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        a = self._a("pcb_net_routed", {"nets": ["N"]})
        cases = [
            ("inf-width", PcbPad("P1", "1", "N", 0.0, 0.0, float("inf"), float("inf"), 1), (100.0, 0.0, 200.0, 0.0)),
            ("negative-size", PcbPad("P1", "1", "N", 0.0, 0.0, -1000.0, -1000.0, 1), (500.0, 0.0, 600.0, 0.0)),
        ]
        for label, bad_pad, track_coords in cases:
            with self.subTest(label=label):
                p2 = PcbPad("P2", "1", "N", track_coords[0], 0.0, 20.0, 20.0, 1)
                tr = PcbTrack("N", 1, 10.0, *track_coords, record_id="t1")
                r = E.evaluate(a, self._ctx(self._blank_board(pads=[bad_pad, p2], tracks=[tr])))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
                self.assertIn("几何/钻孔/层信息无效", r.note)

    def test_track_and_via_pad_clearance_through_hole_pad_spans_layers(self):
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack, PcbVia

        b_track = self._blank_board(
            pads=[PcbPad("U1", "1", "GND", 50.0, 0.0, 40.0, 40.0, 1, hole_mil=20.0)],
            tracks=[PcbTrack("SIG", 2, 10.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
        )
        r_track = E.evaluate(
            self._a("pcb_track_pad_clearance", {"min_clearance_mm": 0.2}), self._ctx(b_track)
        )
        self.assertEqual(r_track.verdict, Verdict.FAIL, r_track.note)

        # 4 层板上的 L2-L3 盲孔不包含第 1 层；带钻孔的焊盘即使 layer_id=1 也跨所有层，必须参与间距核对。
        b_via = PcbBoard(
            "nan-geom.epcb2",
            outline_points=[(0.0, 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0)],
            copper_layer_ids={1, 2, 15, 16},
            copper_layers=["Top Layer", "Inner1", "Inner2", "Bottom Layer"],
            layer_names={1: "Top Layer", 15: "Inner1", 16: "Inner2", 2: "Bottom Layer"},
            pads=[PcbPad("U1", "1", "GND", 50.0, 0.0, 40.0, 40.0, 1, hole_mil=20.0)],
            vias=[PcbVia(
                net="SIG", x_mil=50.0, y_mil=0.0, hole_mil=10.0, diameter_mil=20.0,
                record_id="v1", via_type="BLIND", rule_name="L2-L3",
            )],
        )
        b_via.inner_copper_order = [15, 16]
        b_via.rules = {
            "BLIND:DEFAULT": {
                "ruleState": "DEFAULT",
                "ruleContext": {"blinds": {"content": [
                    {"name": "L2-L3", "staLayerId": 2, "endLayerId": 15},
                ]}},
            }
        }
        r_via = E.evaluate(
            self._a("pcb_via_pad_clearance", {"min_clearance_mm": 0.2}), self._ctx(b_via)
        )
        self.assertEqual(r_via.verdict, Verdict.FAIL, r_via.note)

    def test_copper_edge_clearance_through_hole_pad_respects_layer_filter(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        params = {"min_clearance_mm": 0.5, "layer_ids": [2]}
        far_track = PcbTrack("SIG", 2, 10.0, 2000.0, 2000.0, 2100.0, 2000.0, record_id="t1")
        tht_pad = PcbPad("J1", "1", "GND", 20.0, 2000.0, 20.0, 20.0, 1, hole_mil=20.0)
        b = self._blank_board(pads=[tht_pad], tracks=[far_track])
        r = E.evaluate(self._a("pcb_copper_edge_clearance", params), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("J1" in (v.designator or "") for v in r.violations))

        nan_hole_pad = PcbPad("J2", "1", "GND", 2000.0, 2000.0, 20.0, 20.0, 1, hole_mil=float("nan"))
        b_nan = self._blank_board(pads=[nan_hole_pad], tracks=[far_track])
        r_nan = E.evaluate(self._a("pcb_copper_edge_clearance", params), self._ctx(b_nan))
        self.assertEqual(r_nan.verdict, Verdict.UNVERIFIABLE, r_nan.note)
        self.assertIn("钻孔尺寸无效", r_nan.note)

    def test_diff_pair_edge_gap_huge_width_sum_overflow_keeps_real_gap(self):
        from assertboard.evidence.pcb import PcbTrack

        w = 1e308
        tp = PcbTrack("POS", 1, w, -1e300, 0.0, 1e300, 0.0, record_id="tp")
        tn = PcbTrack("NEG", 1, w, -1e300, 1.0001e308, 1e300, 1.0001e308, record_id="tn")
        params = {
            "positive_net": "POS",
            "negative_net": "NEG",
            "gap_range_mm": [1e300, 1e303],
            "min_parallel_run_mm": 1.0,
        }
        r = E.evaluate(
            self._a("pcb_diff_pair_coupling_and_split", params),
            self._ctx(self._huge_square_board(tracks=[tp, tn])),
        )
        # 线宽各 1e308 mil，中心距 1.0001e308 mil，真实铜边间距 1e304 mil ≈ 2.54e302 mm；
        # 旧代码先做 (w1+w2) 溢出为 inf 再把净距吞成 0 mm 误报 FAIL。
        self.assertEqual(r.verdict, Verdict.PASS, r.note)

    def test_thermal_via_array_margin_overflow_does_not_include_far_via(self):
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbVia

        big = 1.7e308
        pad = PcbPad("U1", "1", "GND", big, 0.0, 10.0, 10.0, 1)
        via = PcbVia("GND", -big, 0.0, 12.0, 20.0, record_id="v1", via_type="NORMAL", rule_name="")
        b = PcbBoard(
            "thermal-overflow.epcb2",
            outline_points=[(-big, -big), (big, -big), (big, big), (-big, big)],
            copper_layer_ids={1, 2},
            copper_layers=["Top Layer", "Bottom Layer"],
            layer_names={1: "Top Layer", 2: "Bottom Layer"},
            components={"U1": PcbComponent("U1", big, 0.0, 0.0, 1)},
            pads=[pad],
            vias=[via],
        )
        params = {
            "designator": "U1",
            "thermal_net": "GND",
            "min_via_count": 1,
            "pad_margin_mm": 5e306,
        }
        r = E.evaluate(self._a("pcb_thermal_via_array", params), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.FAIL, r.note)
        self.assertTrue(any("仅 0 个" in v.actual for v in r.violations))

    def test_keepout_empty_pour_polygon_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbKeepout, PcbPour

        ko = PcbKeepout(
            record_id="k1", name="KO1", layer_id=1, prohibit_types=("COPPER",),
            polygons=[[(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]],
        )
        for polygons in ([], [[(0.0, 0.0), (10.0, 0.0)]]):
            pour = PcbPour("GND", 1, polygons=polygons, name="P1", record_id="p1", has_fill_record=True)
            b = self._huge_square_board(keepouts=[ko], pours=[pour])
            r = E.evaluate(
                self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}),
                self._ctx(b),
            )
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
            self.assertEqual(r.violations, [])
            self.assertIn("缺少有效多边形轮廓", r.note)

    def test_pad_annular_ring_nan_hole_not_silently_skipped(self):
        from assertboard.evidence.pcb import PcbPad

        good = PcbPad("J1", "1", "", 100.0, 100.0, 60.0, 40.0, 12, hole_mil=20.0)
        bad = PcbPad("J2", "1", "", 300.0, 100.0, 60.0, 40.0, 12, hole_mil=float("nan"))
        b = self._blank_board(pads=[good, bad])
        r = E.evaluate(
            self._a("pcb_pad_annular_ring", {"min_ring_mm": 0.2}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("几何数据不完整", r.note)

    def test_via_to_via_clearance_invalid_via_not_silently_skipped(self):
        from assertboard.evidence.pcb import PcbBoard, PcbVia

        good = [
            PcbVia("A", 100.0, 100.0, 12.0, 24.0, record_id="v1"),
            PcbVia("B", 200.0, 100.0, 12.0, 24.0, record_id="v2"),
        ]
        bad_vias = [
            PcbVia("C", 300.0, 100.0, float("nan"), 24.0, record_id="v3"),
            PcbVia("C", float("nan"), 100.0, 12.0, 24.0, record_id="v3"),
            PcbVia(
                "C", 300.0, 100.0, 12.0, 24.0, record_id="v3", source_position_known=False
            ),
        ]
        for bad in bad_vias:
            b = PcbBoard("bad-via.epcb2", vias=good + [bad])
            r = E.evaluate(
                self._a("pcb_via_to_via_clearance", {"min_hole_wall_mm": 0.2}),
                self._ctx(b),
            )
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
            self.assertIn("数据不完整", r.note)

    def test_mounting_hole_clearance_nan_hole_not_silently_ignored(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(pads=[
            PcbPad("H1", "1", "", 500.0, 500.0, 500.0, 500.0, 12, hole_mil=126.0),
            PcbPad("H2", "1", "", 3500.0, 3500.0, 500.0, 500.0, 12, hole_mil=float("nan")),
        ])
        r = E.evaluate(
            self._a("pcb_mounting_hole_clearance", {"min_hole_mm": 2.0, "keepout_radius_mm": 3.0}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("无法判定是否为安装孔", r.note)

    def test_mounting_hole_clearance_negative_track_width_or_via_diameter_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack, PcbVia

        hole = PcbPad("H1", "1", "", 500.0, 500.0, 500.0, 500.0, 12, hole_mil=126.0)
        params = {"min_hole_mm": 2.0, "keepout_radius_mm": 3.0}
        a = self._a("pcb_mounting_hole_clearance", params)
        bad_track = PcbTrack("SIG", 1, -1000.0, 500.0, 500.0, 600.0, 500.0, record_id="t1")
        r_track = E.evaluate(a, self._ctx(self._blank_board(pads=[hole], tracks=[bad_track])))
        self.assertEqual(r_track.verdict, Verdict.UNVERIFIABLE, r_track.note)
        self.assertIn("缺少有效几何", r_track.note)

        bad_via = PcbVia("SIG", 500.0, 500.0, 12.0, -1000.0, record_id="v1")
        r_via = E.evaluate(a, self._ctx(self._blank_board(pads=[hole], vias=[bad_via])))
        self.assertEqual(r_via.verdict, Verdict.UNVERIFIABLE, r_via.note)
        self.assertIn("缺少有效坐标或外径", r_via.note)

    def test_bga_escape_via_pitch_unknown_position_via_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        b = self._blank_board(
            pads=[
                PcbPad("U1", "1", "", 1000.0, 1000.0, 20.0, 20.0, 1),
                PcbPad("U1", "2", "", 1300.0, 1000.0, 20.0, 20.0, 1),
            ],
            vias=[
                PcbVia("N1", 1000.0, 1000.0, 8.0, 16.0, record_id="v1"),
                PcbVia(
                    "N2", 1000.0, 1000.0, 8.0, 16.0, record_id="v2",
                    source_position_known=False,
                ),
            ],
        )
        r = E.evaluate(
            self._a("pcb_bga_escape_via_pitch", {
                "designator": "U1",
                "min_via_pitch_mm": 0.5,
                "max_hole_mm": 0.3,
                "max_diameter_mm": 0.6,
            }),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("几何数据不完整", r.note)

    def test_height_zone_unmapped_component_inside_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbComponent

        zones = [{"name": "LOW", "x_min_mm": 0, "y_min_mm": 0, "x_max_mm": 50, "y_max_mm": 50, "max_height_mm": 2.0}]
        b = self._blank_board(components={
            "C1": PcbComponent("C1", 100.0, 100.0, 0.0, 1),
            "C2": PcbComponent("C2", 200.0, 200.0, 0.0, 1),
        })
        r = E.evaluate(
            self._a("pcb_component_height_zone", {"zones": zones, "heights_mm": {"C1": 1.0}}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("缺少高度数据", r.note)

    def test_layer_copper_balance_unknown_arc_or_track_geometry_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbArc, PcbTrack

        params = {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0, "min_total_length_mm": 5.0}
        base = [
            PcbTrack("A", 1, 6.0, 0.0, 0.0, 1000.0, 0.0),
            PcbTrack("B", 2, 6.0, 0.0, 0.0, 800.0, 0.0),
        ]
        variants = [
            ([], [PcbArc("C", 1, 6.0, 0.0, 0.0, 100.0, 0.0, 0.0)]),
            ([], [PcbArc("C", 1, 6.0, 0.0, 0.0, 100.0, 0.0, 90.0, source_geometry_known=False)]),
            ([PcbTrack("C", 1, 6.0, 0.0, 0.0, 100.0, 0.0, source_geometry_known=False)], []),
            ([PcbTrack("C", 1, 6.0, 0.0, 0.0, 100.0, 0.0, source_layer_known=False)], []),
        ]
        for extra_tracks, arcs in variants:
            b = self._blank_board(tracks=base + extra_tracks, arcs=arcs)
            r = E.evaluate(self._a("pcb_layer_copper_usage_balance", params), self._ctx(b))
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
            self.assertIn("无法统计铜层长度", r.note)

    def test_layer_filtered_checks_do_not_skip_unknown_layer_tracks(self):
        from assertboard.evidence.pcb import PcbTrack

        board = self._blank_board(tracks=[
            PcbTrack("A", 1, 10.0, 0.0, 0.0, 1000.0, 0.0),
            PcbTrack("A", 2, 10.0, 0.0, 0.0, 500.0, 1.0, source_layer_known=False),
        ])
        r = E.evaluate(
            self._a("pcb_acid_trap_acute_angle", {"layer_ids": [1], "min_angle_deg": 85.0}),
            self._ctx(board),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("几何缺失", r.note)

        board2 = self._blank_board(tracks=[
            PcbTrack("VCC", 1, 100.0, 0.0, 0.0, 1000.0, 0.0),
            PcbTrack("VCC", 2, 1.0, 0.0, 5.0, 1000.0, 5.0, source_layer_known=False),
        ])
        r2 = E.evaluate(
            self._a("pcb_trace_current_capacity", {"net": "VCC", "current_a": 1.0, "layer_ids": [1]}),
            self._ctx(board2),
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE, r2.note)
        self.assertIn("未能核对", r2.note)

    def test_keepout_short_polygon_contour_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbKeepout

        ko = PcbKeepout("k1", "KO1", 12, ["COMPONENT", "VIA", "TRACK", "COPPER"], [
            [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)],
            [(500.0, 500.0), (600.0, 600.0)],
        ], has_arc=False)
        b = self._blank_board(keepouts=[ko])
        r = E.evaluate(
            self._a("pcb_keepout_zone_clear", {"zone_names": ["KO1"]}),
            self._ctx(b),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("点数不足 3", r.note)

    def test_cutout_clearance_negative_pad_or_via_size_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad, PcbVia

        cut = [{"name": "SLOT1", "x_min_mm": 10.0, "y_min_mm": 10.0, "x_max_mm": 20.0, "y_max_mm": 12.0}]
        params = {"cutouts": cut, "min_clearance_mm": 0.5}
        b_pad = self._blank_board(pads=[
            PcbPad("R1", "1", "N1", 15.0 / 0.0254, 12.2 / 0.0254, -100.0, -100.0, 1),
        ])
        r_pad = E.evaluate(self._a("pcb_slot_and_board_cutout_clearance", params), self._ctx(b_pad))
        self.assertEqual(r_pad.verdict, Verdict.UNVERIFIABLE, r_pad.note)
        self.assertIn("几何数据不完整", r_pad.note)

        b_via = self._blank_board(vias=[
            PcbVia("N1", 15.0 / 0.0254, 12.2 / 0.0254, 10.0, -100.0, record_id="v1"),
        ])
        r_via = E.evaluate(self._a("pcb_slot_and_board_cutout_clearance", params), self._ctx(b_via))
        self.assertEqual(r_via.verdict, Verdict.UNVERIFIABLE, r_via.note)
        self.assertIn("几何数据不完整", r_via.note)

    def test_antenna_and_crystal_guard_handles_bad_geometry_types(self):
        from assertboard.evidence.pcb import PcbArc, PcbPad, PcbTrack

        pad = PcbPad("Y1", "1", "XI", 1000.0, 1000.0, 20.0, 20.0, 1)
        bad_pad = PcbPad("Y2", "1", "XI", 2000.0, 1000.0, "bad", 20.0, 1)
        params = {"designators": ["Y1", "Y2"]}
        b_track = self._blank_board(
            pads=[pad, bad_pad],
            tracks=[PcbTrack("SIG", 1, "bad", 1000.0, 1000.0, 1000.0, 1000.0, record_id="t1")],
        )
        r_track = E.evaluate(self._a("pcb_antenna_and_crystal_guard", params), self._ctx(b_track))
        self.assertEqual(r_track.verdict, Verdict.UNVERIFIABLE, r_track.note)

        b_arc = self._blank_board(
            pads=[pad],
            arcs=[PcbArc("SIG", 1, "bad", 1000.0, 1000.0, 1100.0, 1000.0, 90.0, record_id="a1")],
        )
        r_arc = E.evaluate(self._a("pcb_antenna_and_crystal_guard", {"designators": ["Y1"]}), self._ctx(b_arc))
        self.assertEqual(r_arc.verdict, Verdict.UNVERIFIABLE, r_arc.note)

    def test_cutout_clearance_and_stub_length_handle_bad_string_geometry(self):
        from assertboard.evidence.pcb import PcbPad, PcbTrack, PcbVia

        cut = [{"name": "SLOT1", "x_min_mm": 10.0, "y_min_mm": 10.0, "x_max_mm": 20.0, "y_max_mm": 12.0}]
        b_slot = self._blank_board(
            tracks=[PcbTrack("N1", 1, "bad", 15.0 / 0.0254, 12.2 / 0.0254, 16.0 / 0.0254, 12.2 / 0.0254, record_id="t1")],
        )
        r_slot = E.evaluate(
            self._a("pcb_slot_and_board_cutout_clearance", {"cutouts": cut, "min_clearance_mm": 0.5}),
            self._ctx(b_slot),
        )
        self.assertEqual(r_slot.verdict, Verdict.UNVERIFIABLE, r_slot.note)

        pads = [
            PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1),
            PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1),
        ]
        main_tr = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 300.0, 100.0, record_id="main")
        bad_via = PcbVia("HS_P", 300.0, 100.0, 10.0, "bad", record_id="v1", via_type="NORMAL", rule_name="")
        b_stub = self._blank_board(pads=pads, tracks=[main_tr], vias=[bad_via])
        r_stub = E.evaluate(
            self._a("pcb_stub_trace_max_length", {"nets": ["HS_P"], "max_stub_mm": 0.5}),
            self._ctx(b_stub),
        )
        self.assertEqual(r_stub.verdict, Verdict.UNVERIFIABLE, r_stub.note)

    def test_mounting_holes_present_handles_bad_hole_mil_types(self):
        from assertboard.evidence.pcb import PcbPad

        b = self._blank_board(
            pads=[PcbPad("H1", "1", "", 500.0, 500.0, 120.0, 120.0, 12, hole_mil="bad")],
        )
        r_explicit = E.evaluate(
            self._a("pcb_mounting_holes_present", {
                "designators": ["H1"], "min_count": 1,
                "min_hole_mm": 2.0, "max_hole_mm": 4.0,
            }),
            self._ctx(b),
        )
        self.assertEqual(r_explicit.verdict, Verdict.UNVERIFIABLE, r_explicit.note)
        r_prefix = E.evaluate(
            self._a("pcb_mounting_holes_present", {"min_count": 1}),
            self._ctx(b),
        )
        self.assertEqual(r_prefix.verdict, Verdict.UNVERIFIABLE, r_prefix.note)

    def test_length_pair_and_clearance_evaluators_handle_bad_string_geometry(self):
        from assertboard.evidence.pcb import PcbTrack

        bad_width = PcbTrack("A", 1, "bad", 0.0, 0.0, 100.0, 0.0, record_id="t1")
        bad_x = PcbTrack("A", 1, 10.0, "bad", 0.0, 100.0, 0.0, record_id="tx")
        good_b = PcbTrack("B", 1, 10.0, 0.0, 500.0, 100.0, 500.0, record_id="t2")
        cases = [
            (
                "pcb_copper_edge_clearance",
                {"include": ["tracks"], "min_clearance_mm": 0.2},
                self._blank_board(tracks=[bad_width]),
            ),
            (
                "pcb_track_pair_clearance",
                {"nets": ["A", "B"], "layer_ids": [1], "min_clearance_mm": 0.2},
                self._blank_board(tracks=[bad_width, good_b]),
            ),
            (
                "pcb_net_length_window",
                {"net": "A", "range_mm": [0.0, 10.0]},
                self._blank_board(tracks=[bad_x]),
            ),
            (
                "pcb_diff_pair_length_match",
                {"positive_net": "A", "negative_net": "B", "max_skew_mm": 0.5},
                self._blank_board(tracks=[bad_x, good_b]),
            ),
        ]
        for kind, params, board in cases:
            with self.subTest(kind=kind):
                r = E.evaluate(self._a(kind, params), self._ctx(board))
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)


    def test_net_routed_single_malformed_pad_net_is_unverifiable(self):
        from assertboard.evidence.connectivity import analyze_net
        from assertboard.evidence.pcb import PcbPad

        bad = PcbPad("P1", "1", "N", "bad", 0.0, 20.0, 20.0, 1)
        b = self._blank_board(pads=[bad])
        net = analyze_net(b, "N")
        self.assertEqual(len(net.groups), 1)
        self.assertIn("几何", net.uncertain)
        r = E.evaluate(self._a("pcb_net_routed", {"nets": ["N"]}), self._ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("连通性证据不足", r.note)
        self.assertNotIn("出现分组", r.note)

        good = PcbPad("P2", "1", "M", 100.0, 100.0, 20.0, 20.0, 1)
        b2 = self._blank_board(pads=[good])
        r2 = E.evaluate(self._a("pcb_net_routed", {"nets": ["M"]}), self._ctx(b2))
        self.assertEqual(r2.verdict, Verdict.PASS, r2.note)


    def test_all_pcb_evaluators_survive_malformed_geometry_board(self):
        from assertboard.evidence.netlist import Netlist
        from assertboard.evidence.pcb import (
            PcbArc,
            PcbComponent,
            PcbKeepout,
            PcbPad,
            PcbPour,
            PcbSilkMark,
            PcbTrack,
            PcbVia,
        )
        from assertboard.llm.prompt import KIND_SPECS

        board = self._blank_board(
            components={
                "U1": PcbComponent("U1", "bad", "bad", "bad", 1),
                "Y1": PcbComponent("Y1", 1000.0, 1000.0, "bad", 1),
            },
            pads=[
                PcbPad("H1", "1", "GND", "bad", "bad", "bad", "bad", 12, hole_mil="bad"),
                PcbPad("U1", "1", "SIG", 500.0, 500.0, 20.0, 20.0, 1),
                PcbPad("Y1", "1", "XI", 1000.0, 1000.0, 20.0, 20.0, 1),
            ],
            tracks=[PcbTrack("SIG", 1, "bad", "bad", "bad", "bad", "bad", record_id="tbad")],
            arcs=[PcbArc("SIG", 1, "bad", "bad", "bad", "bad", "bad", "bad", record_id="abad")],
            vias=[PcbVia("SIG", "bad", "bad", 10.0, "bad", record_id="vbad")],
            pours=[PcbPour(
                "SIG", 1, [[("bad", "bad"), ("bad", "bad"), ("bad", "bad")]],
                has_fill_record=True, record_id="pbad", name="P1",
            )],
            filled_pours={"pbad": [{"fill": True, "path": [[("bad", "bad"), ("bad", "bad"), ("bad", "bad")]]}]},
            unmodeled_copper=[{"type": "ARC", "net": "SIG"}, "junk"],
            keepouts=[PcbKeepout(
                "k1", "KO1", 12, ["COMPONENT"],
                [[("bad", "bad"), ("bad", "bad"), ("bad", "bad")]],
            )],
            silk_marks=[PcbSilkMark(
                3, "poly", "bad", "bad", record_id="sbad",
                points=(("bad", "bad"), ("bad", "bad")),
            )],
        )
        ctx = self._ctx(board)
        ctx.netlist = Netlist(version="5", project_id="p", components={}, raw={})
        ctx.netlist_error = ""
        pcb_kinds = sorted(kind for kind in KIND_SPECS if kind.startswith("pcb_"))
        self.assertGreaterEqual(len(pcb_kinds), 60)
        for kind in pcb_kinds:
            params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
            with self.subTest(kind=kind):
                result = E.evaluate(self._a(kind, params), ctx)
                self.assertIsNotNone(result.verdict)
                self.assertNotEqual(result.verdict, Verdict.ERROR, result.note)

    def test_net_routed_split_with_malformed_unmodeled_record_is_unverifiable(self):
        from assertboard.evidence.pcb import PcbPad

        pads = [
            PcbPad("P1", "1", "N", 0.0, 0.0, 20.0, 20.0, 1),
            PcbPad("P2", "1", "N", 100.0, 0.0, 20.0, 20.0, 1),
        ]
        board = self._blank_board(pads=pads, unmodeled_copper=["junk"])
        r = E.evaluate(self._a("pcb_net_routed", {"nets": ["N"]}), self._ctx(board))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("格式异常", r.note)
        self.assertIn("几何", r.note)

    def test_pcb_digest_geometry_sections_survive_malformed_fields(self):
        from assertboard.baseline import _append_pcb_geometry_sections
        from assertboard.evidence.pcb import (
            PcbArc,
            PcbPad,
            PcbSilkMark,
            PcbTrack,
            PcbVia,
        )

        board = self._blank_board(
            pads=[
                PcbPad("H1", "1", "GND", "bad", "bad", "bad", "bad", 12, hole_mil="bad"),
                PcbPad("H1", "2", "GND", 500.0, 500.0, 20.0, 20.0, 1, angle_deg="bad"),
            ],
            tracks=[
                PcbTrack("SIG", 1, "bad", "bad", "bad", "bad", "bad", record_id="tbad"),
                PcbTrack("SIG", 1, 8.0, 0.0, 0.0, 100.0, 0.0, record_id="tok"),
            ],
            arcs=[PcbArc("SIG", 1, "bad", "bad", "bad", "bad", "bad", "bad", record_id="abad")],
            vias=[PcbVia("SIG", "bad", "bad", 10.0, "bad", record_id="vbad")],
            silk_marks=[
                PcbSilkMark(
                    3, "poly", "bad", "bad", record_id="sbad",
                    points=(("bad", "bad"), ("bad",)),
                )
            ],
        )
        board.outline_points = [
            ("bad", "bad"), (0.0, 0.0), (4000.0, 0.0), (4000.0, 4000.0), (0.0, 4000.0),
        ]
        out: list[str] = []
        _append_pcb_geometry_sections(out, board)
        text = "\n".join(out)
        self.assertIn("无效坐标顶点", text)
        self.assertIn("未知", text)
        self.assertIn("走线几何", text)
        self.assertIn("tok", text)

    def test_build_digest_survives_malformed_component_and_via_geometry(self):
        from unittest import mock

        from assertboard import baseline as bl
        from assertboard.evidence.netlist import Netlist
        from assertboard.evidence.pcb import PcbComponent, PcbVia

        board = self._blank_board(
            components={"U1": PcbComponent("U1", "bad", "bad", "bad", 1)},
            vias=[
                PcbVia("SIG", "bad", "bad", "bad", "bad", record_id="vbad"),
                PcbVia("SIG", 100.0, 100.0, 12.0, 24.0, record_id="vok"),
            ],
        )
        board.rules = {"TRACK:Default": "bad-rule-non-dict", 123: {"x": object()}}
        board.copper_layers = ["Top Layer", None, 3]
        netlist = Netlist(version="5", project_id="p", components={}, raw={})
        with tempfile.TemporaryDirectory() as tmp:
            fake_net = os.path.join(tmp, "fake.net")
            with open(fake_net, "w", encoding="utf-8") as fh:
                fh.write("{}")
            with (
                mock.patch.object(bl, "_netlist_path", return_value=fake_net),
                mock.patch.object(bl, "load_netlist", return_value=netlist),
                mock.patch.object(bl, "_bom_path", side_effect=bl.BaselineError("no bom")),
                mock.patch.object(bl, "_cpl_path", side_effect=bl.BaselineError("no cpl")),
                mock.patch.object(bl, "_pcb_path", return_value="fake.epcb2"),
                mock.patch.object(bl, "load_pcb", return_value=board),
                mock.patch.object(bl, "_gerber_path", side_effect=bl.BaselineError("no gerber")),
            ):
                digest = bl.build_digest("fake-case", include_track_rule_scope=True)
        self.assertIn("### 4.1 板上器件", digest)
        self.assertIn("| U1 | nan | nan |", digest)
        self.assertIn("| 未知 |", digest)
        self.assertIn("过孔几何摘要", digest)
        self.assertIn("TRACK 规则需人工确认", digest)

    def test_via_layer_resolution_survives_malformed_rules_and_unused_layers(self):
        from assertboard.evidence.pcb import PcbVia
        from assertboard.evidence.via_layers import load_via_layers
        from assertboard.llm.prompt import KIND_SPECS

        bad_via = PcbVia(
            "SIG", 100.0, 100.0, 12.0, 24.0, record_id="v1",
            via_type="BLIND", rule_name="BLIND_X",
        )
        bad_unused = PcbVia(
            "SIG", 100.0, 100.0, 12.0, 24.0, record_id="v2",
            via_type="NORMAL", rule_name="", unused_inner_layers=(['bad'],),
        )
        board = self._blank_board(vias=[bad_via, bad_unused])
        board.rules = {
            "BLIND:X": "bad-rule",
            "BLIND:Y": {"ruleContext": {"blinds": {"content": [None, {"name": "ONLY_NAME"}]}}},
        }
        layout = load_via_layers(board)
        self.assertEqual(layout.blind_rules, {})
        self.assertIsNone(layout.drill_span(bad_via))
        self.assertIsNone(layout.contact_layers(bad_unused))
        params = (KIND_SPECS["pcb_via_span"].get("example") or {}).get("params") or {}
        r = E.evaluate(self._a("pcb_via_span", params), self._ctx(board))
        self.assertNotEqual(r.verdict, Verdict.ERROR, r.note)
        # 非 via 对象安全返回 None，不抛 AttributeError
        for bad_v in (None, "bad", 123, {}):
            self.assertIsNone(layout.drill_span(bad_v))
            self.assertIsNone(layout.contact_layers(bad_v))
        # parse_stats 支持 dict 形态的 bad_records 计数（>=1 时盲埋孔规则视为不完整）
        board_parse = self._blank_board()
        orig_ps = board_parse.parse_stats
        board_parse.rules = {
            "BLIND:BR": {"ruleContext": {"blinds": {"content": [{"name": "BR", "staLayerId": 1, "endLayerId": 2}]}}},
        }
        board_parse.parse_stats = {"bad_records": 0}
        rules_zero = load_via_layers(board_parse).blind_rules
        board_parse.parse_stats = orig_ps
        rules_obj = load_via_layers(board_parse).blind_rules
        self.assertEqual(rules_zero, rules_obj)
        board_parse.parse_stats = {"bad_records": 2}
        self.assertEqual(load_via_layers(board_parse).blind_rules, {})

        # 模型容器/条目畸形统一判 UNVERIFIABLE，绝不出现「求值异常」或 PASS
        b_clean = self._blank_board()
        for attr, bad_val, kind in (
            ("tracks", "not-a-list", "pcb_track_width"),
            ("tracks", [None, "bad", 123], "pcb_track_width"),
            ("pads", "not-a-list", "pcb_pad_to_pad_clearance"),
            ("pads", [None, {}], "pcb_pad_to_pad_clearance"),
            ("vias", {"a": 1}, "pcb_via_size"),
            ("vias", [None], "pcb_via_size"),
            ("components", "not-a-dict", "pcb_component_height_zone"),
            ("components", {"U1": None}, "pcb_component_rotation_alignment"),
            ("pours", "not-a-list", "pcb_reference_plane_gap"),
            ("pads", "not-a-list", "net_no_short_between_rails"),
        ):
            orig = getattr(b_clean, attr)
            setattr(b_clean, attr, bad_val)
            try:
                ctx_b = self._ctx(b_clean)
                ctx_b.netlist_error = ""
                p_k = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
                r_b = E.evaluate(self._a(kind, p_k), ctx_b)
            finally:
                setattr(b_clean, attr, orig)
            self.assertEqual(r_b.verdict, Verdict.UNVERIFIABLE, (attr, kind, r_b.verdict, r_b.note))
            self.assertIn("模型证据结构异常", r_b.note)
            self.assertNotIn("求值异常", r_b.note or "")

        # 元检查 pcb_parse_integrity / pcb_format_crosscheck 不受预检拦截，仍走自身解析统计逻辑
        b_meta = self._blank_board()
        b_meta.pads = "not-a-list"
        for meta_kind in ("pcb_parse_integrity", "pcb_format_crosscheck"):
            mp = (KIND_SPECS[meta_kind].get("example") or {}).get("params") or {}
            r_meta = E.evaluate(self._a(meta_kind, mp), self._ctx(b_meta))
            self.assertNotIn("模型证据结构异常", r_meta.note or "")
            self.assertNotIn("求值异常", r_meta.note or "")

        # 网表容器/引脚畸形对网表依赖断言判 UNVERIFIABLE
        ctx_nl = self._ctx(self._blank_board())
        ctx_nl.netlist_error = ""
        orig_ncomp = ctx_nl.netlist.components
        try:
            for bad_comp in ("not-a-dict", {"R1": None}):
                ctx_nl.netlist.components = bad_comp
                r_nl = E.evaluate(
                    self._a("all_components_lcsc", (KIND_SPECS["all_components_lcsc"].get("example") or {}).get("params") or {}),
                    ctx_nl,
                )
                self.assertEqual(r_nl.verdict, Verdict.UNVERIFIABLE, r_nl.note)
                self.assertIn("模型证据结构异常", r_nl.note)
        finally:
            ctx_nl.netlist.components = orig_ncomp

        # BOM / CPL 行容器或行对象畸形判 UNVERIFIABLE
        ctx_bc = self._ctx(self._blank_board())
        ctx_bc.netlist_error = ""
        ctx_bc._bom = [None, "bad-row"]
        r_bom = E.evaluate(
            self._a("bom_dnp_and_value_sanity", (KIND_SPECS["bom_dnp_and_value_sanity"].get("example") or {}).get("params") or {}),
            ctx_bc,
        )
        self.assertEqual(r_bom.verdict, Verdict.UNVERIFIABLE, r_bom.note)
        self.assertIn("模型证据结构异常", r_bom.note)
        ctx_bc._bom = "not-a-list"
        r_bf = E.evaluate(
            self._a("bom_footprint_match", (KIND_SPECS["bom_footprint_match"].get("example") or {}).get("params") or {}),
            ctx_bc,
        )
        self.assertEqual(r_bf.verdict, Verdict.UNVERIFIABLE, r_bf.note)
        ctx_bc._cpl = [None]
        r_cpl = E.evaluate(
            self._a("cpl_designator_unique", (KIND_SPECS["cpl_designator_unique"].get("example") or {}).get("params") or {}),
            ctx_bc,
        )
        self.assertEqual(r_cpl.verdict, Verdict.UNVERIFIABLE, r_cpl.note)
        self.assertIn("模型证据结构异常", r_cpl.note)

    def test_reference_plane_and_connectivity_survive_malformed_geometry(self):
        from assertboard.evidence.connectivity import analyze_board, analyze_net
        from assertboard.evidence.pcb import PcbPad, PcbPour, PcbTrack

        board = self._blank_board(
            tracks=[PcbTrack("SIG", 1, 8.0, "bad", "bad", "bad", "bad", record_id="tbad")],
            pours=[PcbPour(
                "GND", 15, [[(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]],
                has_fill_record=True, record_id="p1",
            )],
            filled_pours={"p1": [
                {"fill": True, "path": [[0, 0, "L", 100, 0, "L", 100, 100, "L", 0, 100]]},
            ]},
        )
        board.copper_layer_ids = {1, 2, 15}
        r = E.evaluate(
            self._a("pcb_reference_plane_gap", {
                "signal_net": "SIG", "signal_layer_id": 1,
                "reference_net": "GND", "reference_layer_id": 15, "max_gap_mm": 0.3,
            }),
            self._ctx(board),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("无法计算覆盖范围", r.note)

        conn_board = self._blank_board(pads=[
            PcbPad("P1", "1", "N", 0.0, 0.0, 20.0, 20.0, 1),
            PcbPad("P2", "1", "N", 100.0, 0.0, 20.0, 20.0, 1),
            PcbPad("P3", "1", 3, 200.0, 0.0, 20.0, 20.0, 1),
        ])
        conn_board.parse_stats = None
        conn_board.plane_layer_ids = {1, "bad-layer"}
        result = analyze_net(conn_board, "N")
        self.assertEqual(len(result.groups), 2)
        self.assertIn("内电层", result.uncertain)
        self.assertEqual(list(analyze_board(conn_board)), ["N"])

    def test_blind_digest_fallback_survives_malformed_pcb_fields(self):
        from unittest import mock

        import assertboard.evidence as _ab_ev_pkg
        import assertboard.evidence.pcb as _ab_ev_pcb
        import assertboard.html_report as _ab_html_report
        from assertboard import baseline as _ab_baseline
        from assertboard.crosscheck import build_blind_digest
        from assertboard.evidence.pcb import PcbBoard, PcbComponent

        # 预导入在模块级 `from .evidence.pcb import load_pcb` 绑定该符号的消费者：
        # 否则 build_blind_digest 内部 `from .baseline import ...` 会在补丁窗口内首次
        # 导入 baseline，使其模块级 load_pcb 永久捕获补丁 MagicMock（跨测试污染）。
        _real_load_pcb = _ab_ev_pcb.load_pcb
        with tempfile.TemporaryDirectory() as tmp:
            pcb_path = os.path.join(tmp, "bad.epcb2")
            with open(pcb_path, "w", encoding="utf-8") as fh:
                fh.write("x")
            board = PcbBoard(path=pcb_path)
            board.copper_layers = ["Top Layer", None, 3]
            board.rules = {"TRACK:X": "bad-rule", 123: {"x": object()}}
            board.components = {
                "U1": PcbComponent("U1", "bad", "bad", "bad", 1),
                "U2": PcbComponent("U2", 100.0, 100.0, 0.0, 1, footprint_uuid=["bad"]),
            }
            with mock.patch("assertboard.evidence.pcb.load_pcb", return_value=board):
                digest = build_blind_digest(tmp, {"pcb": pcb_path})
        self.assertIn("## 2. PCB（bad.epcb2）", digest)
        self.assertIn("TRACK 规则需人工确认", digest)
        self.assertIn("- U1: (nan, nan) mm", digest)
        self.assertIn("封装=(未取到)", digest)
        for _mod in (_ab_ev_pcb, _ab_ev_pkg, _ab_baseline, _ab_html_report):
            self.assertIs(_mod.load_pcb, _real_load_pcb)

    def test_all_pcb_evaluators_survive_fully_malformed_records(self):
        from assertboard.evidence.netlist import Netlist
        from assertboard.evidence.pcb import (
            PcbArc, PcbComponent, PcbPad, PcbSilkMark, PcbTrack, PcbVia,
        )
        from assertboard.llm.prompt import KIND_SPECS

        nets = ("SIG", "GND", "USB_DP", "CLK", "DATA", "HS_P", "HS_N")
        pads = [
            PcbPad("U1", "1", net, "bad", "bad", "bad", "bad", 1, hole_mil="bad")
            for net in nets
        ]
        tracks = [
            PcbTrack(net, layer, "bad", "bad", "bad", "bad", "bad", record_id=f"t-{net}-{layer}")
            for net in nets
            for layer in (1, 16)
        ]
        vias = [
            PcbVia(net, "bad", "bad", "bad", "bad", record_id=f"v-{net}")
            for net in nets
        ]
        board = self._blank_board(
            components={"U1": PcbComponent("U1", "bad", "bad", "bad", 1)},
            pads=pads,
            tracks=tracks,
            arcs=[PcbArc("SIG", 1, "bad", "bad", "bad", "bad", "bad", "bad", record_id="abad")],
            vias=vias,
            silk_marks=[PcbSilkMark(
                3, "poly", "bad", "bad", record_id="sbad",
                points=(("bad", "bad"), ("bad", "bad")),
            )],
        )
        board.copper_layer_ids = {1, 2, 15, 16}
        ctx = self._ctx(board)
        ctx.netlist = Netlist(version="5", project_id="p", components={}, raw={})
        ctx.netlist_error = ""
        for kind in sorted(k for k in KIND_SPECS if k.startswith("pcb_")):
            params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
            with self.subTest(kind=kind):
                result = E.evaluate(self._a(kind, params), ctx)
                self.assertNotEqual(result.verdict, Verdict.ERROR, result.note)
        for kind in (
            "pcb_silkscreen_pin1_marker", "pcb_return_via_proximity",
            "pcb_parallel_crosstalk_3w", "pcb_diff_pair_coupling_and_split",
        ):
            params = dict((KIND_SPECS[kind].get("example") or {}).get("params") or {})
            if kind == "pcb_silkscreen_pin1_marker":
                params["designators"] = ["U1"]
            result = E.evaluate(self._a(kind, params), ctx)
            self.assertEqual(result.verdict, Verdict.UNVERIFIABLE, result.note)

    def test_raw_epcb_unhashable_layer_id_does_not_crash_parser(self):
        from assertboard.evidence.pcb import load_pcb

        lines = [
            '{"type":"DOCHEAD","id":"d1"}||{"docType":"PCB"}|',
            '{"type":"LINE","id":"l1"}||{"layerId":{},"netName":"N1",'
            '"width":1,"startX":0,"startY":0,"endX":10,"endY":0}|',
            '{"type":"ARC","id":"a1"}||{"layerId":[],"netName":"N1",'
            '"width":1,"startX":0,"startY":0,"endX":10,"endY":0,"angle":90}|',
        ]
        fd, path = tempfile.mkstemp(suffix=".epcb2")
        os.close(fd)
        try:
            Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
            board = load_pcb(path)
            self.assertEqual(len(board.tracks), 1)
            self.assertEqual(len(board.arcs), 1)
            self.assertFalse(board.tracks[0].source_layer_known)
            self.assertFalse(board.arcs[0].source_layer_known)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

        # 批次 AR：非法路径类型报 ValueError；layerId=True 不当顶层 1；null Designator 不造 "None" 器件；
        # 重复位号下每个焊盘按自身 cid 的坐标/角度计算，不借用被覆盖器件的坐标。
        from assertboard.evidence.pcb import load_pcb as _lp_ar
        for _bad_path_ar in (None, 123, "", "   "):
            with self.subTest(bad_path=_bad_path_ar):
                with self.assertRaises(ValueError):
                    _lp_ar(_bad_path_ar)  # type: ignore[arg-type]

        def _rec_ar(h, b=None):
            return json.dumps(h) + "||" + (json.dumps(b) if b is not None else "") + "|"

        _lines_ar = [
            _rec_ar({"type": "DOCHEAD", "id": "d0"}, {"uuid": "fp1", "docType": "FOOTPRINT"}),
            _rec_ar({"type": "PAD", "id": "p1"}, {"centerX": 10, "centerY": 20, "layerId": 1, "defaultPad": {"width": 40, "height": 40, "rotation": 0}}),
            _rec_ar({"type": "DOCHEAD", "id": "d1"}, {"uuid": "b1", "docType": "PCB"}),
            _rec_ar({"type": "LAYER"}, {"layerId": 1, "layerType": "TOP", "use": True, "layerName": "Top Layer"}),
            _rec_ar({"type": "LAYER"}, {"layerId": True, "layerType": "TOP", "use": True, "layerName": "Bool Layer"}),
            _rec_ar({"type": "COMPONENT", "id": "c1"}, {"x": 0, "y": 0, "angle": 0, "layerId": 1}),
            _rec_ar({"type": "COMPONENT", "id": "c2"}, {"x": 2000, "y": 3000, "angle": 90, "layerId": 1}),
            _rec_ar({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "R1"}),
            _rec_ar({"type": "ATTR", "id": "a2"}, {"parentId": "c1", "key": "Footprint", "value": "fp1"}),
            _rec_ar({"type": "ATTR", "id": "a3"}, {"parentId": "c2", "key": "Designator", "value": "R1"}),
            _rec_ar({"type": "ATTR", "id": "a4"}, {"parentId": "c2", "key": "Footprint", "value": "fp1"}),
            _rec_ar({"type": "PAD_NET", "id": ["PAD_NET", "c1", "1", "p1"]}, {"padNet": "NET_A"}),
            _rec_ar({"type": "PAD_NET", "id": ["PAD_NET", "c2", "2", "p1"]}, {"padNet": "NET_B"}),
            _rec_ar({"type": "COMPONENT", "id": "c3"}, {"x": 500, "y": 500, "angle": 0, "layerId": 1}),
            _rec_ar({"type": "ATTR", "id": "a5"}, {"parentId": "c3", "key": "Designator", "value": None}),
            _rec_ar({"type": "POUR", "id": "pour1"}, {"layerId": True, "netName": "GND", "path": [0, 0, "L", 100, 0, "L", 100, 100]}),
        ]
        _fd_ar, _path_ar = tempfile.mkstemp(suffix=".epcb2")
        os.close(_fd_ar)
        try:
            Path(_path_ar).write_text("\n".join(_lines_ar) + "\n", encoding="utf-8")
            _b_ar = _lp_ar(_path_ar)
        finally:
            try:
                os.unlink(_path_ar)
            except OSError:
                pass
        self.assertEqual(_b_ar.layer_names.get(1), "Top Layer")
        self.assertNotIn("None", _b_ar.components)
        self.assertEqual(set(_b_ar.components), {"R1"})
        _by_pin_ar = {(p.designator, p.pin): p for p in _b_ar.pads}
        self.assertAlmostEqual(_by_pin_ar[("R1", "1")].x_mil, 10.0, places=4)
        self.assertAlmostEqual(_by_pin_ar[("R1", "1")].y_mil, 20.0, places=4)
        # c2 位于 (2000,3000) 旋转 90 度，局部 (10,20) -> (-20,10)
        self.assertAlmostEqual(_by_pin_ar[("R1", "2")].x_mil, 1980.0, places=4)
        self.assertAlmostEqual(_by_pin_ar[("R1", "2")].y_mil, 3010.0, places=4)
        for _pour_ar in _b_ar.pours:
            self.assertEqual(_pour_ar.layer_id, -1)

    def test_corrupt_bom_and_cpl_xlsx_degrade_without_eval_error(self):
        from assertboard.llm.prompt import KIND_SPECS

        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            for name in ("x-bom.xlsx", "x-cpl.xlsx"):
                Path(export, name).write_bytes(b"PK\x03\x04not-a-real-xlsx")
            ctx = E.Context(td, net, export)
            ctx.bom()
            ctx.cpl()
            self.assertIn("BOM 解析失败", ctx.bom_error)
            self.assertIn("贴片坐标解析失败", ctx.cpl_error)
            kinds = (
                "bom_netlist_match",
                "cpl_netlist_match",
                "bom_footprint_match",
                "bom_dnp_and_value_sanity",
                "bom_supplier_part_present",
                "cpl_excludes_dnp",
                "cpl_designator_unique",
            )
            for kind in kinds:
                params = (KIND_SPECS[kind].get("example") or {}).get("params") or {}
                with self.subTest(kind=kind):
                    r = E.evaluate(self._a(kind, dict(params)), ctx)
                    self.assertNotIn("求值异常", r.note or "")
                    self.assertIn("解析失败", r.note or "")

    def test_production_file_rejects_malformed_param_types(self):
        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            ctx = E.Context(td, net, export)
            cases = [
                ({"file": "x-gerber.zip", "min_size": "bad"}, "min_size"),
                ({"file": "x-gerber.zip", "min_size": -1}, "min_size"),
                ({"file": "x-gerber.zip", "magic": "zip", "min_entries": 1.5}, "min_entries"),
                ({"file": "x-gerber.zip", "magic": "zip", "require_layers": "gtl"}, "require_layers"),
                ({"file": "x-gerber.zip", "magic": 123}, "magic"),
            ]
            for params, token in cases:
                with self.subTest(params=params):
                    r = E.evaluate(self._a("production_file", params), ctx)
                    self.assertEqual(r.verdict, Verdict.ERROR, r.note)
                    self.assertIn(token, r.note or "")
                    self.assertNotIn("求值异常", r.note or "")

    def test_gerber_members_nonempty_zip_runtime_error_is_controlled(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            Path(export, "x-gerber.zip").write_bytes(b"PK\x03\x04xxxx")
            ctx = E.Context(td, net, export)
            with patch(
                "assertboard.evaluators_coverage.zipfile.ZipFile",
                side_effect=RuntimeError("encrypted zip not supported"),
            ):
                r = E.evaluate(self._a("gerber_members_nonempty", {"file": "x-gerber.zip"}), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL, r.note)
            self.assertNotIn("求值异常", r.note or "")

    def test_production_file_min_entries_ignores_zip_directories(self):
        import zipfile

        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            with zipfile.ZipFile(os.path.join(export, "x-gerber.zip"), "w") as zf:
                zf.writestr("empty/", "")
                zf.writestr("x.gtl", "X" * 100)
            ctx = E.Context(td, net, export)
            r = E.evaluate(
                self._a("production_file", {"file": "x-gerber.zip", "magic": "zip", "min_entries": 2}),
                ctx,
            )
            self.assertEqual(r.verdict, Verdict.FAIL, r.note)
            self.assertTrue(any("1 个" in v.actual for v in r.violations), r.violations)

    def test_production_file_json_allows_leading_whitespace(self):
        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            Path(export, "good.json").write_bytes(b' \n\t{"a": 1}')
            Path(export, "bad.json").write_bytes(b"   nope")
            ctx = E.Context(td, net, export)
            r_ok = E.evaluate(self._a("production_file", {"file": "good.json", "magic": "json"}), ctx)
            self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.note)
            r_bad = E.evaluate(self._a("production_file", {"file": "bad.json", "magic": "json"}), ctx)
            self.assertEqual(r_bad.verdict, Verdict.FAIL, r_bad.note)
            self.assertTrue(r_bad.violations)

    def test_gerber_members_auto_discovery_skips_directories(self):
        import zipfile

        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(os.path.join(export, "a-gerber.zip"))
            with zipfile.ZipFile(os.path.join(export, "b-gerber.zip"), "w") as zf:
                zf.writestr("x.gtl", "X" * 100)
            ctx = E.Context(td, net, export)
            r = E.evaluate(self._a("gerber_members_nonempty", {}), ctx)
            self.assertEqual(r.verdict, Verdict.PASS, r.note)

    def test_production_file_directory_is_not_treated_as_valid_file(self):
        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(os.path.join(export, "fake-gerber.zip"))
            ctx = E.Context(td, net, export)
            r = E.evaluate(self._a("production_file", {"file": "fake-gerber.zip"}), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL, r.note)
            self.assertIn("不是普通文件", (r.violations[0].actual if r.violations else "") + (r.note or ""))

    def test_export_file_params_reject_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            Path(td, "secret.net").write_text("{}", encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            ctx = E.Context(td, net, export)
            for kind in ("production_file", "gerber_members_nonempty"):
                with self.subTest(kind=kind):
                    r = E.evaluate(self._a(kind, {"file": "../secret.net"}), ctx)
                    self.assertEqual(r.verdict, Verdict.ERROR, r.note)
                    self.assertIn("导出目录内", r.note or "")

    def test_production_file_magic_read_oserror_is_controlled(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            Path(export, "x-gerber.zip").write_bytes(b"PK\x03\x04xxxx")
            ctx = E.Context(td, net, export)
            with patch(
                "assertboard.evaluators.check_file_magic",
                side_effect=PermissionError("denied"),
            ):
                r = E.evaluate(
                    self._a("production_file", {"file": "x-gerber.zip", "magic": "zip"}),
                    ctx,
                )
            self.assertEqual(r.verdict, Verdict.ERROR, r.note)
            self.assertIn("无法读取生产文件", r.note or "")
            self.assertNotIn("求值异常", r.note or "")

    def test_production_file_corrupt_zip_with_valid_magic_fails(self):
        with tempfile.TemporaryDirectory() as td:
            net = os.path.join(td, "case.net")
            Path(net).write_text('{"version":"5","components":{}}', encoding="utf-8")
            export = os.path.join(td, "export")
            os.makedirs(export)
            Path(export, "x-gerber.zip").write_bytes(b"PK\x03\x04garbage")
            ctx = E.Context(td, net, export)
            r = E.evaluate(
                self._a("production_file", {"file": "x-gerber.zip", "magic": "zip"}),
                ctx,
            )
            self.assertEqual(r.verdict, Verdict.FAIL, r.note)
            self.assertTrue(any("ZIP 损坏" in v.actual for v in r.violations), r.violations)

    def test_engine_rejects_bytes_and_non_str_pathlike_inputs(self):
        from assertboard.engine import build_context, load_assertions

        class _BytesPath:
            def __fspath__(self):
                return b"assertions.json"

        class _BadPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BadPath(), "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load_assertions(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    build_context(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    build_context(".", bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
