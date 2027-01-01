"""CLI 原子输出写入测试（纯离线）。"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from assertboard.cli import _write_text_atomic  # noqa: E402


class AtomicOutputTest(unittest.TestCase):
    def test_atomic_write_replaces_and_leaves_no_temp_on_success(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "nested", "out.json")
            _write_text_atomic(path, "first\n")
            _write_text_atomic(path, "second\n")
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "second\n")
            leftovers = [
                p for p in os.listdir(os.path.dirname(path)) if p.endswith(".tmp")
            ]
            self.assertEqual(leftovers, [])

    def test_atomic_write_preserves_existing_mode(self):
        import stat as stat_mod

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "shared.json")
            Path(path).write_text("old\n", encoding="utf-8")
            expected = stat_mod.S_IMODE(os.stat(path).st_mode)
            with mock.patch("assertboard.cli.os.chmod") as chmod:
                _write_text_atomic(path, "new\n")
            chmod.assert_called_once()
            self.assertEqual(chmod.call_args.args[1], expected)
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "new\n")

    def test_atomic_write_fsyncs_before_replace(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "durable.json")
            with mock.patch("assertboard.cli.os.fsync") as fsync:
                _write_text_atomic(path, "durable\n")
            fsync.assert_called_once()
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "durable\n")

    def test_atomic_write_failure_preserves_existing_file_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "out.json")
            Path(path).write_text("old\n", encoding="utf-8")
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    _write_text_atomic(path, "new\n")
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "old\n")
            leftovers = [p for p in os.listdir(td) if p.endswith(".tmp")]
            self.assertEqual(leftovers, [])


    def test_run_json_report_failure_preserves_existing_report(self):
        from types import SimpleNamespace

        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "report.json"
            out.write_text("old-report\n", encoding="utf-8")
            ns = SimpleNamespace(
                case=str(case_dir),
                assertions=None,
                json=str(out),
                md=None,
                html=None,
                quiet=True,
            )
            err = io.StringIO()
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with contextlib.redirect_stderr(err):
                    code = cli._cmd_run(ns)
            self.assertEqual(code, 2)
            self.assertIn("无法写入输出文件", err.getvalue())
            self.assertEqual(out.read_text(encoding="utf-8"), "old-report\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


    def test_diff_write_text_failure_preserves_existing_report(self):
        from assertboard.diff import write_text

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "diff.json"
            path.write_text("old-diff\n", encoding="utf-8")
            with mock.patch("assertboard.diff.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    write_text(str(path), "new-diff\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "old-diff\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


    def test_intent_coverage_json_failure_preserves_existing_report(self):
        from types import SimpleNamespace

        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "coverage.json"
            out.write_text("old-coverage\n", encoding="utf-8")
            ns = SimpleNamespace(
                case=str(case_dir),
                assertions=None,
                json=str(out),
                md=None,
            )
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    cli._cmd_intent_coverage(ns)
            self.assertEqual(out.read_text(encoding="utf-8"), "old-coverage\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


    def test_runtime_archive_and_audit_write_failure_preserves_existing_file(self):
        from types import SimpleNamespace
        from assertboard.evidence import runtime

        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / "evidence.json"
            archive.write_text("old-evidence\n", encoding="utf-8")
            with mock.patch("assertboard.evidence.runtime.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    runtime.save_archived(SimpleNamespace(to_dict=lambda: {"available": True}), str(archive))
            self.assertEqual(archive.read_text(encoding="utf-8"), "old-evidence\n")
            audit = runtime._AuditWriter(td).record("probe", ["lceda-pro", "invoke"], {"ok": True})
            self.assertTrue((Path(td) / audit).exists())
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_format_validation_archive_write_failure_preserves_existing_file(self):
        from assertboard.evidence import format_check as fc

        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / "format-validation.json"
            archive.write_text("old-validation\n", encoding="utf-8")
            pcb = Path(td) / "board.epcb2"
            pcb.write_bytes(b"pcb-content")
            fake = fc.FormatValidation(ok=True, records=1, docs=1, doc_types=["PCB"])
            with mock.patch.object(fc, "validate_file", return_value=fake):
                with mock.patch("assertboard.evidence.runtime.os.replace", side_effect=OSError("disk full")):
                    with self.assertRaises(OSError):
                        fc.save_validation_archive(str(pcb), str(archive))
            self.assertEqual(archive.read_text(encoding="utf-8"), "old-validation\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_skill_preflight_and_repair_preview_outputs_write_atomically(self):
        from assertboard.cli import _write_text_atomic
        import importlib.util

        root = ROOT / "skill" / "assertboard" / "scripts"
        for name in ("preflight.py", "repair_preview.py"):
            spec = importlib.util.spec_from_file_location(name[:-3] + "_atomic_probe", root / name)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertIs(mod._write_text_atomic, _write_text_atomic)

    def test_blind_package_and_repair_use_shared_atomic_writer(self):
        from assertboard import baseline, repair
        from assertboard.cli import _write_text_atomic

        self.assertIs(baseline._write_text_atomic, _write_text_atomic)
        self.assertIs(repair._write_text_atomic, _write_text_atomic)

        # 批次 CG：tools/_atomic_io 共享助手 + 5 个文档化工具脚本统一走原子写出
        import importlib.util as _ilu
        import json as _json

        spec = _ilu.spec_from_file_location("ab_tools_atomic_io", ROOT / "tools" / "_atomic_io.py")
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "nested" / "out.json"
            mod.write_json_atomic(path, {"ok": True})
            self.assertEqual(_json.loads(path.read_text(encoding="utf-8")), {"ok": True})
            path.write_text("old\n", encoding="utf-8")
            with mock.patch.object(mod.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    mod.write_text_atomic(path, "new\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "old\n")
            leftovers = [p.name for p in Path(path).parent.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])
            with mock.patch.object(mod.os, "fsync") as fsync:
                mod.write_text_atomic(path, "durable\n")
            fsync.assert_called_once()
            self.assertEqual(path.read_text(encoding="utf-8"), "durable\n")
        tool_expectations = {
            "tools/manual_baseline_pack.py": "write_text_atomic(args.out",
            "tools/exp_decoupling_distance.py": "write_text_atomic(args.md",
            "tools/exp_runtime_evidence.py": "write_text_atomic(args.json_out",
            "tools/exp_repair_with_bom_sync.py": "write_text_atomic(out_path",
            "tools/gen_case4_coverage.py": "write_text_atomic(out",
        }
        for rel, call in tool_expectations.items():
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("from _atomic_io import write_text_atomic", text, f"{rel} 未使用 tools/_atomic_io 共享原子写出")
            self.assertIn(call, text, f"{rel} 的输出写出未走 write_text_atomic")

    def test_quality_assertion_rewrite_failure_preserves_existing_file(self):
        from assertboard import quality

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "assertions.json"
            src.write_text(
                '{"case": "old", "assertions": [{"id": "A", "kind": "component_count"}]}',
                encoding="utf-8",
            )
            out = Path(td) / "assertions.fixed.json"
            out.write_text("old-quality\n", encoding="utf-8")
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    quality._prepare_assertion_file(str(src), td, "fixed")
            self.assertEqual(out.read_text(encoding="utf-8"), "old-quality\n")

    def test_inject_netlist_rewrite_failure_preserves_existing_file(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "netlist.json"
            original = '{"version": "JLCEDA", "components": {"R1": {"value": "10k"}}}\n'
            path.write_text(original, encoding="utf-8")
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    inject._edit_netlist(str(path), lambda data: data["components"]["R1"].update({"value": "99k"}))
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_diff_write_text_fsyncs_before_replace(self):
        from assertboard import diff

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "report.md")
            with mock.patch("assertboard.diff.os.fsync") as fsync:
                diff.write_text(path, "report\n")
            fsync.assert_called_once()
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "report\n")

    def test_inject_zip_rewrite_failure_preserves_original_and_cleans_temp(self):
        import zipfile
        from assertboard import inject

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.xlsx"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("xl/worksheets/sheet1.xml", "<old/>")
            original = path.read_bytes()
            with mock.patch("assertboard.inject.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    inject._xlsx_rewrite(str(path), "<new/>")
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual([p.name for p in Path(td).iterdir()], [path.name])

    def test_inject_bytes_atomic_failure_preserves_existing_and_cleans_temp(self):
        from assertboard import inject

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.bin"
            path.write_bytes(b"ORIGINAL")
            with mock.patch("assertboard.inject.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    inject._write_bytes_atomic(str(path), b"NEW")
            self.assertEqual(path.read_bytes(), b"ORIGINAL")
            self.assertEqual([p.name for p in Path(td).iterdir()], [path.name])
            inject._write_bytes_atomic(str(path), b"UPDATED")
            self.assertEqual(path.read_bytes(), b"UPDATED")

    def test_cli_main_catches_unhandled_output_oserror(self):
        from assertboard.cli import main

        case_dir = ROOT / "cases" / "crystal-guard-min"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "suggest.json"
            out.write_text("old-suggest\n", encoding="utf-8")
            err = io.StringIO()
            with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                with contextlib.redirect_stderr(err):
                    code = main(["suggest", str(case_dir), "--json", str(out), "--quiet"])
            self.assertEqual(code, 2)
            self.assertIn("文件操作失败", err.getvalue())
            self.assertEqual(out.read_text(encoding="utf-8"), "old-suggest\n")

    def test_cli_main_reports_non_utf8_fixture_and_intent_files(self):
        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.txt"
            bad.write_bytes(b"\xff\xfe\x00bad")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["crosscheck", str(case_dir), "--reviewer", "deepseek/deepseek-chat", "--reviewer", "zeoapi/gpt-6.2-astra", "--responses", str(bad)])
            self.assertEqual(code, 2)
            self.assertIn("不是合法 UTF-8", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["generate", str(case_dir), "--intent-file", str(bad)])
            self.assertEqual(code, 2)
            self.assertIn("文件编码错误", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

    def test_generate_rejects_existing_or_invalid_outputs_before_model_call(self):
        from assertboard import cli
        import contextlib
        import io

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            existing = Path(td) / "assertions.generated.json"
            existing.write_text("{}\n", encoding="utf-8")
            out_dir = Path(td) / "outdir"
            out_dir.mkdir()
            with mock.patch(
                "assertboard.llm.generate_assertions",
                side_effect=AssertionError("model should not be called"),
            ):
                for argv in (
                    ["generate", str(case_dir), "--intent", "x", "--out", str(existing)],
                    ["generate", str(case_dir), "--intent", "x", "--out", str(out_dir), "--force"],
                    ["generate", str(case_dir), "--intent", "x", "--out", str(Path(td) / "a.json"),
                     "--record", str(out_dir)],
                ):
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli.main(argv)
                    self.assertEqual(code, 2)
                    self.assertNotIn("Traceback", err.getvalue())
            self.assertEqual(existing.read_text(encoding="utf-8"), "{}\n")

            # 批次 AF：多输出目标互相覆盖、--intent-file 传目录必须在调模型前拒绝
            af_shared = str(Path(td) / "shared.json")
            af_cov_same = str(Path(td) / "cov.json")
            for af_argv in (
                ["generate", str(case_dir), "--intent", "x", "--out", af_shared, "--record", af_shared],
                ["generate", str(case_dir), "--intent", "x", "--out", af_shared, "--coverage-json", af_shared],
                ["generate", str(case_dir), "--intent", "x", "--coverage-json", af_cov_same, "--coverage-md", af_cov_same],
                ["generate", str(case_dir), "--intent-file", str(out_dir)],
            ):
                af_err = io.StringIO()
                with mock.patch("assertboard.llm.generate_assertions") as af_gen, \
                     contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(af_err):
                    af_code = cli.main(af_argv)
                self.assertEqual(af_code, 2, af_argv)
                self.assertNotIn("Traceback", af_err.getvalue())
                af_gen.assert_not_called()
            self.assertFalse(Path(af_shared).exists())
            self.assertFalse(Path(af_cov_same).exists())

            # 批次 AF：写盘 OSError("disk full") 与 surrogate 导致 UTF-8 编码失败都收口为返回 2 且无 Traceback
            import types as _types_af

            af_fake_result = _types_af.SimpleNamespace(
                assertions={"case": "x", "assertions": [{"id": "T1", "kind": "net_exists", "source": "s", "params": {"net": "GND"}}]},
                to_record=lambda: {"model": "fake"},
            )
            af_out = Path(td) / "diskfull.json"
            af_err2 = io.StringIO()
            with mock.patch("assertboard.llm.generate_assertions", return_value=af_fake_result), \
                 mock.patch("assertboard.cli._write_text_atomic", side_effect=OSError("disk full")), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(af_err2):
                af_code2 = cli.main(["generate", str(case_dir), "--intent", "x", "--out", str(af_out)])
            self.assertEqual(af_code2, 2)
            self.assertIn("写入失败", af_err2.getvalue())
            self.assertNotIn("Traceback", af_err2.getvalue())
            self.assertFalse(af_out.exists())

            af_sur_res = _types_af.SimpleNamespace(
                assertions={"case": "x", "assertions": [{"id": "T1", "kind": "net_exists", "params": {"net": "G\ud800"}}]},
                to_record=lambda: {"model": "fake"},
            )
            af_sur_out = Path(td) / "surrogate.json"
            af_err3 = io.StringIO()
            with mock.patch("assertboard.llm.generate_assertions", return_value=af_sur_res), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(af_err3):
                af_code3 = cli.main(["generate", str(case_dir), "--intent", "x", "--out", str(af_sur_out)])
            self.assertEqual(af_code3, 2)
            self.assertNotIn("Traceback", af_err3.getvalue())
            self.assertFalse(af_sur_out.exists())

    def test_local_study_commands_preflight_outputs_before_running(self):
        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "outdir"
            out_dir.mkdir()
            with (
                mock.patch("assertboard.inject.run_study", side_effect=AssertionError("inject ran")),
                mock.patch("assertboard.quality.run_quality", side_effect=AssertionError("quality ran")),
                mock.patch("assertboard.repair.run_repair_study", side_effect=AssertionError("repair ran")),
            ):
                for argv in (
                    ["inject", str(case_dir), "--json", str(out_dir)],
                    ["quality", str(case_dir), "--json", str(out_dir)],
                    ["repair", str(case_dir), "--regress", "--json", str(out_dir)],
                ):
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli.main(argv)
                    self.assertEqual(code, 2, argv)
                    self.assertIn("路径是目录", err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())

        # 互斥、案例目录防覆盖、--work 重叠/文件冲突与写盘 OSError 均返回 2 且无 Traceback
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dummy_case = root / "case"
            dummy_case.mkdir()
            shared = root / "shared.json"
            inside = dummy_case / "out.json"
            existing_file = root / "not-a-dir"
            existing_file.write_text("x", encoding="utf-8")
            for sub in ("inject", "quality"):
                for argv, expected in (
                    ([sub, str(dummy_case), "--json", str(shared), "--md", str(shared)], "指向同一文件"),
                    ([sub, str(dummy_case), "--json", str(inside)], "不得位于案例目录内"),
                    ([sub, str(dummy_case), "--work", str(dummy_case / "w")], "不能与源案例目录重叠"),
                    ([sub, str(dummy_case), "--work", str(existing_file)], "注入实验失败" if sub == "inject" else "质量量化失败"),
                ):
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli.main(argv)
                    self.assertEqual(code, 2, argv)
                    self.assertIn(expected, err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())
                    self.assertFalse(inside.exists())
                self.assertFalse((dummy_case / "w").exists())

            # 写盘 OSError 不抛裸 Traceback，返回 2
            fake_study = {
                "summary": {
                    "baseline_fail_ids": [], "injected": 0, "detected": 0,
                    "detection_rate": 0.0, "missed": [], "undetected": [],
                    "false_alarm_in_control": None,
                },
                "results": [],
            }
            out_json = root / "result.json"
            err = io.StringIO()
            with (
                mock.patch("assertboard.inject.run_study", return_value=fake_study),
                mock.patch("assertboard.cli._write_text_atomic", side_effect=OSError("disk full")),
                contextlib.redirect_stderr(err),
            ):
                code = cli.main(["inject", str(dummy_case), "--quiet", "--json", str(out_json)])
            self.assertEqual(code, 2)
            self.assertIn("写入失败", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

    def test_report_commands_preflight_outputs_before_running(self):
        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "outdir"
            out_dir.mkdir()
            with (
                mock.patch("assertboard.cli.run_case", side_effect=AssertionError("run_case ran")),
                mock.patch("assertboard.diff.load_report", side_effect=AssertionError("load_report ran")),
                mock.patch("assertboard.engine.build_context", side_effect=AssertionError("build_context ran")),
            ):
                for argv in (
                    ["run", str(case_dir), "--json", str(out_dir)],
                    ["diff", "old.json", "new.json", "--sarif", str(out_dir)],
                    ["gate", "report.json", "--junit", str(out_dir)],
                    ["suggest", str(case_dir), "--md", str(out_dir)],
                ):
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli.main(argv)
                    self.assertEqual(code, 2, argv)
                    self.assertIn("路径是目录", err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())

        # suggest 输出互斥、只读案例目录保护，以及 repair --regress 工作目录重叠前置拦截。
        import shutil as _shutil_ah

        with tempfile.TemporaryDirectory() as td2:
            same_out = str(Path(td2) / "both.out")
            err_s = io.StringIO()
            with contextlib.redirect_stderr(err_s):
                rc_same = cli.main(["suggest", str(case_dir), "--json", same_out, "--md", same_out, "--quiet"])
            self.assertEqual(rc_same, 2)
            self.assertIn("会互相覆盖", err_s.getvalue())
            self.assertFalse(Path(same_out).exists())

            case_copy = Path(td2) / "breath-led"
            _shutil_ah.copytree(case_dir, case_copy)
            inside_json = str(case_copy / "suggest.json")
            err_in = io.StringIO()
            with contextlib.redirect_stderr(err_in):
                rc_in = cli.main(["suggest", str(case_copy), "--json", inside_json, "--quiet"])
            self.assertEqual(rc_in, 2)
            self.assertIn("不得位于案例目录内", err_in.getvalue())
            self.assertFalse(Path(inside_json).exists())

            err_w = io.StringIO()
            with contextlib.redirect_stderr(err_w):
                rc_w = cli.main(["repair", str(case_copy), "--regress", "--work", str(case_copy), "--quiet"])
            self.assertEqual(rc_w, 2)
            self.assertIn("工作目录不能与源案例目录重叠", err_w.getvalue())

    def test_format_check_and_intent_coverage_preflight_outputs_before_work(self):
        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "outdir"
            out_dir.mkdir()
            with (
                mock.patch(
                    "assertboard.evidence.format_check.validate_project",
                    side_effect=AssertionError("validate_project ran"),
                ),
                mock.patch(
                    "assertboard.intent_coverage.evaluate_intent_coverage",
                    side_effect=AssertionError("evaluate_intent_coverage ran"),
                ),
            ):
                for argv in (
                    ["format-check", str(case_dir / "demo.eprj3"), "--json", str(out_dir)],
                    ["intent-coverage", str(case_dir), "--json", str(out_dir)],
                    ["intent-coverage", str(case_dir), "--md", str(out_dir)],
                ):
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli.main(argv)
                    self.assertEqual(code, 2, argv)
                    self.assertIn("路径是目录", err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())

    def test_runtime_preflights_out_and_audit_dir_before_collect(self):
        from types import SimpleNamespace

        from assertboard import cli

        case_dir = ROOT / "cases" / "breath-led"
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "outdir"
            out_dir.mkdir()
            audit_file = Path(td) / "audit-file"
            audit_file.write_text("x", encoding="utf-8")
            base = {
                "case": str(case_dir),
                "project": None,
                "netlist": None,
                "no_step_logs": False,
                "external_project": False,
                "upstream_repo": None,
                "upstream_commit": None,
                "upstream_path": None,
                "detail_prefix": None,
            }
            with mock.patch(
                "assertboard.evidence.runtime.collect",
                side_effect=AssertionError("collect ran"),
            ):
                for extra, needle in (
                    ({"out": str(out_dir), "audit_dir": None}, "路径是目录"),
                    (
                        {"out": str(Path(td) / "ev.json"), "audit_dir": str(audit_file)},
                        "不是目录",
                    ),
                ):
                    ns = SimpleNamespace(**base, **extra)
                    err = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                        code = cli._cmd_runtime(ns)
                    self.assertEqual(code, 2)
                    self.assertIn(needle, err.getvalue())
                    self.assertNotIn("Traceback", err.getvalue())

    def test_runtime_collect_and_save_errors_return_two_without_traceback(self):
        from types import SimpleNamespace

        from assertboard import cli
        from assertboard.evidence.runtime import RuntimeEvidence

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            case_dir = root / "case"
            case_dir.mkdir()
            out = root / "evidence.json"
            ns = SimpleNamespace(
                case=str(case_dir),
                project=None,
                netlist=None,
                no_step_logs=True,
                external_project=False,
                upstream_repo=None,
                upstream_commit=None,
                upstream_path=None,
                detail_prefix=None,
                out=str(out),
                audit_dir=None,
            )
            with mock.patch(
                "assertboard.evidence.runtime.collect",
                side_effect=OSError("copy failed"),
            ):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    code = cli._cmd_runtime(ns)
            self.assertEqual(code, 2)
            self.assertIn("运行时取证异常", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

            ev = RuntimeEvidence(available=True, source="fresh", project_sha256="abc")
            with mock.patch("assertboard.evidence.runtime.collect", return_value=ev), mock.patch(
                "assertboard.evidence.runtime.save_archived", side_effect=OSError("disk full")
            ):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    code = cli._cmd_runtime(ns)
            self.assertEqual(code, 2)
            self.assertIn("无法写入运行时证据", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())

    def test_format_check_json_is_atomic_and_can_overwrite_existing_report(self):
        from argparse import Namespace
        import contextlib
        import io
        import json
        from assertboard import cli

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "format.json"
            out.write_text("old\n", encoding="utf-8")
            fake = {"status": "passed", "files": []}
            args = Namespace(project=Path("demo.eprj3"), json=out)
            with mock.patch("assertboard.evidence.format_check.validate_project", return_value=fake):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = cli._cmd_format_check(args)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), fake)

    def test_format_check_json_write_failure_preserves_old_report(self):
        from argparse import Namespace
        import contextlib
        import io
        from assertboard import cli

        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "format.json"
            out.write_text("old-report\n", encoding="utf-8")
            args = Namespace(project=Path("demo.eprj3"), json=out)
            with mock.patch("assertboard.evidence.format_check.validate_project", return_value={"status": "passed"}):
                with mock.patch("assertboard.cli.os.replace", side_effect=OSError("disk full")):
                    with contextlib.redirect_stderr(io.StringIO()):
                        code = cli._cmd_format_check(args)
            self.assertEqual(code, 2)
            self.assertEqual(out.read_text(encoding="utf-8"), "old-report\n")

    def test_handoff_write_json_failure_preserves_existing_file(self):
        from assertboard.handoff import _write_json

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "gate.json"
            path.write_text("old-gate\n", encoding="utf-8")
            with mock.patch("assertboard.handoff.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    _write_json(path, {"status": "blocked"})
            self.assertEqual(path.read_text(encoding="utf-8"), "old-gate\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


    def test_repair_source_audit_write_failure_preserves_existing_file(self):
        from assertboard.repair_source import _write_text_atomic as repair_write

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "confirmation-audit.json"
            path.write_text("old-audit\n", encoding="utf-8")
            with mock.patch(
                "assertboard.repair_source.os.replace", side_effect=OSError("disk full")
            ):
                with self.assertRaises(OSError):
                    repair_write(path, "new-audit\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "old-audit\n")
            leftovers = [p.name for p in Path(td).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_cli_write_text_atomic_rejects_bytes_pathlike_and_blank(self):
        from assertboard.cli import _write_text_atomic

        class _BytesPath:
            def __fspath__(self):
                return b"out.txt"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath(), "   ", b"out.txt"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    _write_text_atomic(bad, "ok\n")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
