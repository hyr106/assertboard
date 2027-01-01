"""官方 `format validate` 交叉验证测试。

本组测试守四件事：

1. **真实 CLI 可用时必须真的跑一遍**：两个案例的三项结构性计数（文件记录数 / 文档数 /
   PCB 文档记录数）必须与官方一致。不一致说明有一方读错，此时不能靠"看起来通过"。
2. **CLI 不可用时绝不能当作通过**：必须降级为 UNVERIFIABLE 并写明「未做交叉验证」。
3. **只比对结构性事实**：官方在 lenient 模式下对正常工程仍会报 warning
   （SCHEMA_REQUIRED，缺 preferenceConfig / display），采纳它们会把正常工程判为损坏。
4. **计数不一致必须 FAIL**，且官方报 error 时不得判 PASS（本工具不解释其字段级语义）。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence import format_check  # noqa: E402
from assertboard.evidence.format_check import FormatValidation  # noqa: E402
from assertboard.evidence.pcb import load_pcb  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASE1 = os.path.join(ROOT, "cases", "breath-led")
CASE3 = os.path.join(ROOT, "cases", "i2c-pullup-min")
CASE6 = os.path.join(ROOT, "cases", "six-layer-hs")
CASE8 = os.path.join(ROOT, "cases", "eight-layer-hs")

# 实测真值（官方 format validate 与本解析器一致）
EXPECTED = {
    CASE1: {"records": 1580, "docs": 33, "pcb_records": 536},
    CASE3: {"records": 703, "docs": 13, "pcb_records": 273},
    CASE6: {"records": 403, "docs": 10, "pcb_records": 214},
    CASE8: {"records": 465, "docs": 10, "pcb_records": 276},
}


def _ctx(case: str) -> Context:
    name = os.path.basename(case)
    return Context(
        case_dir=case,
        netlist_path=os.path.join(case, "export", f"{name}-netlist.net"),
        export_dir=os.path.join(case, "export"),
        pcb_path=os.path.join(case, "pcb", "PCB1.epcb2"),
    )


def _assertion() -> Assertion:
    return Assertion.from_dict(
        {
            "id": "T-FMT",
            "kind": "pcb_format_crosscheck",
            "description": "解析器结构性计数与官方一致",
            "params": {},
        }
    )


class TestRegistration(unittest.TestCase):
    def test_kind_registered(self):
        self.assertIn("pcb_format_crosscheck", available_kinds())

    def test_spec_tables_cover_kind(self):
        from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES

        self.assertIn("pcb_format_crosscheck", KIND_SPECS)
        self.assertIn("pcb_format_crosscheck", PARAM_TYPES)
        self.assertEqual(PARAM_TYPES["pcb_format_crosscheck"], {})


class TestPcbStructuralCounts(unittest.TestCase):
    """本解析器暴露的结构性计数（供交叉验证使用）。"""

    def test_counts_match_measured_truth(self):
        for case, exp in EXPECTED.items():
            board = load_pcb(os.path.join(case, "pcb", "PCB1.epcb2"))
            self.assertEqual(board.parse_stats.lines, exp["records"], case)
            self.assertEqual(board.doc_count, exp["docs"], case)
            self.assertEqual(board.board_doc_records, exp["pcb_records"], case)

    def test_board_doc_is_last_doc(self):
        """最后一块才是板子：board_doc_records 必须等于最后一个文档的记录数。"""
        board = load_pcb(os.path.join(CASE3, "pcb", "PCB1.epcb2"))
        self.assertGreater(board.doc_count, 1)
        self.assertLess(board.board_doc_records, board.parse_stats.lines)


class TestRealCli(unittest.TestCase):
    """真实调用官方 CLI。CLI 不在 PATH 时整组跳过——不得伪造结果。"""

    @classmethod
    def setUpClass(cls):
        cls.available = format_check.cli_available()

    def _skip_if_unavailable(self):
        if not self.available:
            self.skipTest("lceda-pro 不在 PATH 中，无法做真实交叉验证")

    def test_both_cases_pass(self):
        self._skip_if_unavailable()
        for case in EXPECTED:
            fv = format_check.validate_file(os.path.join(case, "pcb", "PCB1.epcb2"))
            self.assertIsNotNone(fv, case)
            r = evaluate(_assertion(), _ctx(case))
            self.assertEqual(r.violations, [], f"{case}: {r.note} {r.evidence}")
            if fv.ok and fv.error_count == 0:
                self.assertEqual(r.verdict, Verdict.PASS, f"{case}: {r.note} {r.evidence}")
            else:
                # 实测 JLCEDA Pro CLI 4.1.128 在 lenient 模式下仍对编辑器原生工程
                # 报字段级 error（如 transparency: null），此时诚实返回 UNVERIFIABLE。
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, f"{case}: {r.note} {r.evidence}")
                self.assertIn("结构性计数一致", r.note, case)
                self.assertIn("不解释其字段级语义", r.note, case)

    def test_evidence_carries_both_sides(self):
        self._skip_if_unavailable()
        r = evaluate(_assertion(), _ctx(CASE3))
        text = r.evidence or r.note
        self.assertIn("官方 format validate", text)
        self.assertIn("本解析器", text)
        self.assertIn("703", text)
        self.assertIn("273", text)

    def test_official_numbers_are_what_we_expect(self):
        self._skip_if_unavailable()
        for case, exp in EXPECTED.items():
            fv = format_check.validate_file(os.path.join(case, "pcb", "PCB1.epcb2"))
            self.assertIsNotNone(fv, case)
            self.assertEqual(fv.records, exp["records"], case)
            self.assertEqual(fv.docs, exp["docs"], case)
            self.assertEqual(fv.pcb_records, exp["pcb_records"], case)


class TestDegradation(unittest.TestCase):
    """CLI 不可用 / 结果不可解析时必须降级为 UNVERIFIABLE。"""

    def test_cli_missing_is_unverifiable(self):
        orig = format_check.cli_available
        format_check.cli_available = lambda: False
        try:
            r = evaluate(_assertion(), _ctx(CASE3))
        finally:
            format_check.cli_available = orig
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未做交叉验证", r.note)

    def test_validate_returns_none_is_unverifiable(self):
        orig_v, orig_a = format_check.validate_file, format_check.cli_available
        format_check.cli_available = lambda: True
        format_check.validate_file = lambda path, lenient=True: None
        try:
            r = evaluate(_assertion(), _ctx(CASE3))
        finally:
            format_check.validate_file, format_check.cli_available = orig_v, orig_a
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未做交叉验证", r.note)

    def test_missing_pcb_is_unverifiable(self):
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path="",
        )
        r = evaluate(_assertion(), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestJudgement(unittest.TestCase):
    """判定口径：计数不一致 FAIL；官方 error 不判 PASS；warning 不得导致 FAIL。"""

    def _run_with(self, fv: FormatValidation | None):
        orig_v, orig_a = format_check.validate_file, format_check.cli_available
        format_check.cli_available = lambda: True
        format_check.validate_file = lambda path, lenient=True: fv
        try:
            return evaluate(_assertion(), _ctx(CASE3))
        finally:
            format_check.validate_file, format_check.cli_available = orig_v, orig_a

    def _matching(self, **over) -> FormatValidation:
        base = dict(
            ok=True,
            records=703,
            docs=13,
            doc_types=["PCB"],
            pcb_records=273,
            error_count=0,
            warning_count=5,
            lenient=True,
        )
        base.update(over)
        return FormatValidation(**base)

    def test_matching_counts_pass_even_with_warnings(self):
        """官方对正常工程报 warning（SCHEMA_REQUIRED）不得导致 FAIL。"""
        r = self._run_with(self._matching(warning_count=5))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("warning 5", r.evidence)

    def test_records_mismatch_fails(self):
        r = self._run_with(self._matching(records=700))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 1)
        self.assertIn("文件记录数", r.violations[0].expected)
        self.assertIn("700", r.violations[0].expected)
        self.assertIn("703", r.violations[0].actual)

    def test_docs_mismatch_fails(self):
        r = self._run_with(self._matching(docs=12))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("文档数", r.violations[0].expected)

    def test_pcb_records_mismatch_fails(self):
        r = self._run_with(self._matching(pcb_records=270))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("PCB 文档记录数", r.violations[0].expected)

    def test_all_three_mismatch_reports_three_violations(self):
        r = self._run_with(self._matching(records=1, docs=2, pcb_records=3))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 3)

    def test_mismatch_wins_over_official_errors(self):
        """计数不一致是硬事实，优先于「不解释字段级 error」。"""
        r = self._run_with(self._matching(records=700, error_count=3, ok=False))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_official_errors_are_unverifiable_not_pass(self):
        r = self._run_with(self._matching(error_count=2))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("不解释其字段级语义", r.note)

    def test_official_not_ok_is_unverifiable(self):
        r = self._run_with(self._matching(ok=False))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestArchiveFallback(unittest.TestCase):
    """PCB sha256 一致的归档官方结果优先使用，且无归档时才现场调用 CLI。"""

    def _make_case(self, root: Path) -> Path:
        pcb = root / "pcb" / "PCB1.epcb2"
        pcb.parent.mkdir(parents=True)
        pcb.write_bytes((Path(CASE3) / "pcb" / "PCB1.epcb2").read_bytes())
        return pcb

    def _write_archive(self, root: Path, pcb: Path, sha: str | None = None) -> None:
        runtime = root / "runtime"
        runtime.mkdir(exist_ok=True)
        payload = {
            "schema": 1,
            "tool": "lceda-pro format validate",
            "pcb_file": "PCB1.epcb2",
            "pcb_sha256": sha or hashlib.sha256(pcb.read_bytes()).hexdigest(),
            "lenient": True,
            "result": {
                "ok": True,
                "records": 703,
                "docs": 13,
                "doc_types": ["SYMBOL", "PCB"],
                "pcb_records": 273,
                "error_count": 0,
                "warning_count": 5,
                "lenient": True,
            },
        }
        (runtime / "format-validation.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def _ctx(self, root: Path, pcb: Path) -> Context:
        return Context(
            case_dir=str(root),
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path=str(pcb),
        )

    def test_cli_missing_uses_verified_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            self._write_archive(root, pcb)
            with patch.object(format_check, "cli_available", return_value=False):
                r = evaluate(_assertion(), self._ctx(root, pcb))
            self.assertEqual(r.verdict, Verdict.PASS, r.note)
            self.assertIn("归档官方 format validate", r.evidence)
            self.assertIn("703", r.evidence)

    def test_verified_archive_wins_over_live_cli_for_identical_evidence(self):
        """有哈希一致的归档时，无论 CLI 是否在 PATH 中都必须给出同一份证据文本（CI 确定性）。"""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            self._write_archive(root, pcb)
            ctx = self._ctx(root, pcb)
            with patch.object(format_check, "cli_available", return_value=False):
                offline = evaluate(_assertion(), ctx)
            with patch.object(format_check, "cli_available", return_value=True), patch.object(
                format_check, "validate_file", side_effect=AssertionError("归档有效时不应调用现场 CLI")
            ):
                online = evaluate(_assertion(), ctx)
            self.assertEqual(offline.verdict, Verdict.PASS)
            self.assertEqual(online.verdict, offline.verdict)
            self.assertEqual(online.evidence, offline.evidence)
            self.assertIn("归档官方 format validate", online.evidence)

    def test_cli_missing_rejects_stale_archive_hash(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            self._write_archive(root, pcb, sha="0" * 64)
            with patch.object(format_check, "cli_available", return_value=False):
                r = evaluate(_assertion(), self._ctx(root, pcb))
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("未做交叉验证", r.note)

    def test_cli_missing_rejects_non_utf8_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "format-validation.json").write_bytes(b"\xff\xfe\x00not-utf8")
            self.assertIsNone(
                format_check.load_validation_archive(str(runtime / "format-validation.json"), str(pcb))
            )
            with patch.object(format_check, "cli_available", return_value=False):
                r = evaluate(_assertion(), self._ctx(root, pcb))
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("未做交叉验证", r.note)

    def test_cli_missing_rejects_malformed_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "format-validation.json").write_text("{bad", encoding="utf-8")
            with patch.object(format_check, "cli_available", return_value=False):
                r = evaluate(_assertion(), self._ctx(root, pcb))
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_save_validation_archive_roundtrip(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = self._make_case(root)
            archive = root / "runtime" / "format-validation.json"
            fv_in = FormatValidation(
                ok=True, records=703, docs=13, doc_types=["PCB"], pcb_records=273,
                error_count=0, warning_count=5, lenient=True,
            )
            with patch.object(format_check, "validate_file", return_value=fv_in):
                payload = format_check.save_validation_archive(str(pcb), str(archive))
            self.assertIsNotNone(payload)
            fv = format_check.load_validation_archive(str(archive), str(pcb))
            self.assertIsNotNone(fv)
            self.assertEqual((fv.records, fv.docs, fv.pcb_records), (703, 13, 273))
            self.assertEqual(fv.warning_count, 5)


class TestValidateFileParsing(unittest.TestCase):
    """format validate 输出的解析必须健壮：噪声行、缺字段、超时都要有确定行为。"""

    def setUp(self):
        self._orig_run = format_check.subprocess.run
        self._orig_avail = format_check.cli_available
        format_check.cli_available = lambda: True

    def tearDown(self):
        format_check.subprocess.run = self._orig_run
        format_check.cli_available = self._orig_avail

    def _fake(self, stdout: str):
        class P:
            pass

        p = P()
        p.stdout = stdout
        p.returncode = 0
        return lambda *a, **k: p

    def test_electron_noise_before_json_is_tolerated(self):
        payload = (
            '{"ok":true,"value":{"ok":true,"input":{"records":703},'
            '"docs":[{"docType":"SYMBOL","records":30},{"docType":"PCB","records":273}],'
            '"summary":{"error":0,"warning":5}}}'
        )
        format_check.subprocess.run = self._fake(
            "[1205/161046.872:ERROR:crashpad] TransactNamedPipe\n" + payload + "\n"
        )
        fv = format_check.validate_file("x.epcb2")
        self.assertIsNotNone(fv)
        self.assertEqual(fv.records, 703)
        self.assertEqual(fv.docs, 2)
        self.assertEqual(fv.pcb_records, 273)
        self.assertEqual(fv.warning_count, 5)

    def test_pcb_records_takes_last_pcb_doc(self):
        payload = (
            '{"ok":true,"value":{"ok":true,"input":{"records":10},'
            '"docs":[{"docType":"PCB","records":4},{"docType":"PCB","records":6}],'
            '"summary":{"error":0,"warning":0}}}'
        )
        format_check.subprocess.run = self._fake(payload)
        fv = format_check.validate_file("x.epcb2")
        self.assertEqual(fv.pcb_records, 6)

    def test_no_pcb_doc_gives_zero(self):
        payload = (
            '{"ok":true,"value":{"ok":true,"input":{"records":10},'
            '"docs":[{"docType":"SYMBOL","records":10}],"summary":{}}}'
        )
        format_check.subprocess.run = self._fake(payload)
        fv = format_check.validate_file("x.epcb2")
        self.assertEqual(fv.pcb_records, 0)

    def test_no_json_returns_none(self):
        format_check.subprocess.run = self._fake("全部是噪声，没有 JSON\n")
        self.assertIsNone(format_check.validate_file("x.epcb2"))

    def test_missing_records_field_returns_none(self):
        payload = '{"ok":true,"value":{"ok":true,"input":{"bytes":1},"docs":[],"summary":{}}}'
        format_check.subprocess.run = self._fake(payload)
        self.assertIsNone(format_check.validate_file("x.epcb2"))

    def test_timeout_returns_none(self):
        def boom(*a, **k):
            raise format_check.subprocess.TimeoutExpired(cmd="lceda-pro", timeout=1)

        format_check.subprocess.run = boom
        self.assertIsNone(format_check.validate_file("x.epcb2"))

    def test_oserror_returns_none(self):
        def boom(*a, **k):
            raise OSError("拒绝访问")

        format_check.subprocess.run = boom
        self.assertIsNone(format_check.validate_file("x.epcb2"))

    def test_invalid_path_rejected_before_subprocess(self):
        called = []
        format_check.subprocess.run = lambda *a, **k: called.append(1)
        for bad in ("", "   ", None, 123):
            with self.subTest(path=bad):
                self.assertIsNone(format_check.validate_file(bad))
        self.assertEqual(called, [])

    def test_archive_rejects_non_boolean_lenient_flag(self):
        import hashlib

        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = root / "PCB1.epcb2"
            pcb.write_bytes(b"pcb-content")
            archive = root / "archive.json"
            for bad in ("false", 1, None):
                with self.subTest(lenient=bad):
                    archive.write_text(
                        json.dumps(
                            {
                                "schema": 1,
                                "pcb_sha256": hashlib.sha256(b"pcb-content").hexdigest(),
                                "lenient": bad,
                                "result": {"ok": True, "records": 1, "docs": 1},
                            }
                        ),
                        encoding="utf-8",
                    )
                    self.assertIsNone(
                        format_check.load_validation_archive(str(archive), str(pcb))
                    )
            base = {
                "schema": 1,
                "pcb_sha256": hashlib.sha256(b"pcb-content").hexdigest(),
                "lenient": True,
                "result": {"ok": True, "records": 1, "docs": 1},
            }
            # schema=True 不能靠 Python True == 1 混过类型检查
            for bad_schema in (True, False, "1", 1.0, None):
                bad_doc = dict(base, schema=bad_schema)
                archive.write_text(json.dumps(bad_doc), encoding="utf-8")
                self.assertIsNone(
                    format_check.load_validation_archive(str(archive), str(pcb)),
                    repr(bad_schema),
                )
            # UTF-8 BOM 归档可读；UTF-16 仍拒绝
            archive.write_bytes(
                b"\xef\xbb\xbf" + json.dumps(base).encode("utf-8")
            )
            self.assertIsNotNone(
                format_check.load_validation_archive(str(archive), str(pcb))
            )
            archive.write_bytes(json.dumps(base).encode("utf-16"))
            self.assertIsNone(
                format_check.load_validation_archive(str(archive), str(pcb))
            )

    def test_save_archive_hash_failure_returns_none_without_writing(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pcb = root / "PCB1.epcb2"
            pcb.write_bytes(b"pcb-content")
            archive = root / "archive.json"
            fv = FormatValidation(ok=True, records=1, docs=1, doc_types=["PCB"])
            with (
                patch.object(format_check, "validate_file", return_value=fv),
                patch.object(format_check, "_sha256_file", side_effect=OSError("gone")),
            ):
                self.assertIsNone(
                    format_check.save_validation_archive(str(pcb), str(archive))
                )
            self.assertFalse(archive.exists())

    def test_to_dict_exposes_pcb_records(self):
        fv = FormatValidation(ok=True, records=1, docs=1, pcb_records=7)
        self.assertEqual(fv.to_dict()["pcb_records"], 7)


class TestProjectFormat(unittest.TestCase):
    def test_malformed_manifest_reports_its_line_without_using_log_validator(self):
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "board.eprj3"
            manifest.write_text("{\n bad", encoding="utf-8")
            with patch.object(format_check, "validate_file") as validator:
                report = format_check.validate_project(manifest)
            validator.assert_not_called()
            self.assertEqual(report["status"], "invalid")
            self.assertEqual(report["files"][0]["problems"][0]["fileLine"], 2)

    def test_missing_or_unreadable_project_dir_raises_value_error(self):
        with TemporaryDirectory() as folder:
            missing = Path(folder) / "no-such-project"
            with self.assertRaisesRegex(ValueError, "工程目录不存在或不是目录"):
                format_check.validate_project(missing)
            existing = Path(folder) / "existing"
            existing.mkdir()
            with patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(ValueError, "工程目录不可读"):
                    format_check.validate_project(existing)

    def test_project_tree_scan_oserror_raises_value_error(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "board.eprj3").write_text("{}", encoding="utf-8")
            with patch.object(Path, "rglob", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(ValueError, "工程目录遍历失败"):
                    format_check.validate_project(root)
        # validate_project 兼容 str 路径输入，结果与 Path 输入一致；非法类型抛 ValueError 而非 AttributeError
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "board.eprj3").write_text("{}", encoding="utf-8")
            (root / "p.epcb2").write_text("[]\n", encoding="utf-8")
            with patch.object(format_check, "validate_file", return_value=None):
                rep_path = format_check.validate_project(root)
                rep_str = format_check.validate_project(str(root))
            self.assertEqual(rep_path, rep_str)
        for bad_project in (None, 123, ["board.eprj3"]):
            with self.assertRaises(ValueError):
                format_check.validate_project(bad_project)

    def test_unresolvable_project_path_has_readable_error(self):
        with TemporaryDirectory() as folder:
            root = (Path(folder) / "proj").resolve()
            root.mkdir()
            manifest = root / "board.eprj3"
            manifest.write_text("{}", encoding="utf-8")
            real_resolve = Path.resolve

            def fake_resolve(path, *args, **kwargs):
                if path == manifest:
                    raise RuntimeError("symlink loop")
                return real_resolve(path, *args, **kwargs)

            with patch.object(Path, "resolve", fake_resolve):
                with self.assertRaisesRegex(ValueError, "无法解析工程路径"):
                    format_check.validate_project(root)

    def test_only_known_symbol_image_error_is_advisory(self):
        problem = {"severity": "error", "code": "REF_DANGLING", "docType": "SYMBOL",
                   "type": "OBJ", "field": "content", "value": "blob:abc", "fileLine": 19}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "board.eprj3").write_text("{}", encoding="utf-8")
            (root / "source.esch2").touch()
            for diagnostic, count, status in [
                (problem, 1, "passed"),
                ({**problem, "field": "schematic"}, 1, "needs_review"),
                (problem, 2, "needs_review"),
            ]:
                with self.subTest(diagnostic=diagnostic, count=count):
                    fv = FormatValidation(False, 3, 2, ["SYMBOL", "SCH_PAGE"], error_count=count,
                                          problems=[diagnostic])
                    with patch.object(format_check, "validate_file", return_value=fv):
                        report = format_check.validate_project(root)
                    self.assertEqual(report["status"], status)
                    self.assertEqual(report["files"][1]["problems"], [diagnostic])
                    if status == "passed":
                        self.assertEqual(report["advisory_files"], ["source.esch2"])

    def test_load_validation_archive_rejects_duplicate_json_keys(self):
        pcb_path = os.path.join(CASE3, "pcb", "PCB1.epcb2")
        sha = hashlib.sha256(Path(pcb_path).read_bytes()).hexdigest()
        with TemporaryDirectory() as folder:
            arch = Path(folder) / "format-validation.json"
            arch.write_text(
                f'{{"schema":1,"pcb_sha256":"{sha}","result":{{"ok":false,"ok":true,"records":703,"docs":13}}}}',
                encoding="utf-8",
            )
            self.assertIsNone(format_check.load_validation_archive(str(arch), pcb_path))

    def test_validate_project_rejects_duplicate_json_keys_in_manifest(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "board.eprj3").write_text('{"name":"ok","name":"evil"}', encoding="utf-8")
            (root / "source.esch2").touch()
            report = format_check.validate_project(root)
            self.assertEqual(report["status"], "invalid")
            self.assertEqual(report["files"][0]["path"], "board.eprj3")
            self.assertEqual(report["files"][0]["problems"][0]["code"], "MANIFEST_NOT_JSON")

    def test_validate_file_rejects_bytes_pathlike_and_malformed_pcb_records(self):
        class _BytesPath:
            def __fspath__(self):
                return b"PCB1.epcb2"

        self.assertIsNone(format_check.validate_file(_BytesPath()))  # type: ignore[arg-type]

        for bad_records in (True, 12.5, -1, "12"):
            with self.subTest(bad_records=bad_records):
                payload = {
                    "ok": True,
                    "value": {
                        "ok": True,
                        "input": {"records": 10},
                        "docs": [{"docType": "PCB", "records": bad_records}],
                        "summary": {"error": 0, "warning": 0, "info": 0},
                        "problems": [],
                    },
                }
                proc = type("_P", (), {"stdout": json.dumps(payload), "returncode": 0})()
                with patch.object(format_check, "cli_available", return_value=True), patch.object(
                    format_check, "cli_path", return_value="lceda-pro"
                ), patch.object(format_check.subprocess, "run", return_value=proc):
                    self.assertIsNone(format_check.validate_file("PCB1.epcb2"))


if __name__ == "__main__":
    unittest.main()
