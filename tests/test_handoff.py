from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from assertboard.cli import main
from assertboard.evidence.format_check import FormatValidation
from assertboard.evidence.runtime import RuntimeEvidence, RuntimeStep, project_manifest_sha256
from assertboard.handoff import run_handoff, watch_handoffs


class TestHandoff(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / "input"
        self.project.mkdir()
        self.manifest = self.project / "board.eprj3"
        self.manifest.write_text("{}", encoding="utf-8")
        (self.project / "board.epcb2").write_text("", encoding="utf-8")
        (self.project / "page.esch2").write_text("", encoding="utf-8")
        self.assertions = self.root / "intent.json"
        validator = patch("assertboard.evidence.format_check.validate_file",
                          return_value=FormatValidation(True, 1, 2, doc_types=["PCB", "SCH_PAGE"]))
        self.validator = validator.start()
        self.addCleanup(validator.stop)

    def _write(self, checks):
        self.assertions.write_text(json.dumps({"assertions": checks}), encoding="utf-8")

    def _capture(self, folder, *, detail_prefixes, audit_dir=None):
        self.assertEqual(detail_prefixes, [""])
        if audit_dir:
            step_path = Path(audit_dir)
            step_path.mkdir(parents=True, exist_ok=True)
            (step_path / "01-doctor.json").write_text('{"seq": 1, "step": "doctor", "ok": true}\n', encoding="utf-8")
        return RuntimeEvidence(
            available=True, project_sha256=project_manifest_sha256(folder),
            env={"schematics": [{"name": "Schematic1"}]}, discovery={"pcbs": [{"name": "PCB1"}]},
            production={"sch": {"table": {"J1": {"pins": {"1": "GND"}}}}},
        )

    def test_unexpected_exception_still_writes_blocked_gate(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        output = self.root / "job-unexpected"
        with patch("assertboard.handoff._snapshot_manifest", side_effect=KeyError("boom")):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual((gate["status"], gate["stage"], gate["exit_code"]), ("blocked", "snapshot", 2))
        self.assertIn("boom", gate["reason"])
        saved = json.loads((output / "gate.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, gate)

        # 批次 AF：异常 __str__ 本身抛错时也必须落 gate.json 且返回与磁盘一致
        class _BrokenStrError(Exception):
            def __str__(self):
                raise RuntimeError("str boom")

        out_broken = self.root / "job-broken-str"
        with patch("assertboard.handoff._snapshot_manifest", side_effect=_BrokenStrError("x")):
            gate_broken = run_handoff(self.project, self.assertions, out_broken)
        self.assertEqual(gate_broken["status"], "blocked")
        self.assertTrue(gate_broken["reason"])
        self.assertEqual(json.loads((out_broken / "gate.json").read_text(encoding="utf-8")), gate_broken)

        # 批次 AF：gate 序列化自身失败时回退写最小严格阻断 gate.json，绝不残留无 gate.json 的作业目录
        out_serial = self.root / "job-serial-fail"
        real_write_json = None
        from assertboard import handoff as _ho_af

        real_write_json = _ho_af._write_json

        def flaky_write_json(path, data):
            if Path(path).name == "gate.json":
                raise ValueError("simulated gate serialization failure")
            return real_write_json(path, data)

        with patch("assertboard.handoff._snapshot_manifest", side_effect=KeyError("boom")), \
             patch("assertboard.handoff._write_json", side_effect=flaky_write_json):
            gate_fb = run_handoff(self.project, self.assertions, out_serial)
        self.assertEqual((gate_fb["status"], gate_fb["exit_code"]), ("blocked", 2))
        self.assertEqual(json.loads((out_serial / "gate.json").read_text(encoding="utf-8")), gate_fb)

        # 批次 AF：assertions 传 str 路径或 bytes 可用；传非法类型记入 blocked gate 而非 AttributeError
        out_str_a = self.root / "job-str-assertions"
        with patch("assertboard.handoff.collect", side_effect=self._capture):
            g_str = run_handoff(str(self.project), str(self.assertions), str(out_str_a))
        self.assertIn(g_str["status"], ("passed", "rejected", "needs_review"))
        out_bad_a = self.root / "job-bad-assertions"
        g_bad = run_handoff(self.project, 123, out_bad_a)
        self.assertEqual(g_bad["status"], "blocked")
        self.assertEqual(json.loads((out_bad_a / "gate.json").read_text(encoding="utf-8")), g_bad)

    def test_snapshot_manifest_read_error_has_file_context(self):
        from assertboard.handoff import _snapshot_manifest

        folder = (self.root / "snap").resolve()
        folder.mkdir()
        (folder / "board.eprj3").write_text("{}", encoding="utf-8")
        with patch.object(Path, "open", side_effect=PermissionError("locked")):
            with self.assertRaisesRegex(ValueError, "无法读取工程文件 board.eprj3"):
                _snapshot_manifest(folder)

    def test_snapshot_manifest_unresolvable_path_has_readable_error(self):
        from assertboard.handoff import _snapshot_manifest

        folder = (self.root / "snap-loop").resolve()
        folder.mkdir()
        loop_file = folder / "loop-file"
        loop_file.write_text("x", encoding="utf-8")
        real_resolve = Path.resolve

        def fake_resolve(path, *args, **kwargs):
            if path == loop_file:
                raise RuntimeError("symlink loop")
            return real_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", fake_resolve):
            with self.assertRaisesRegex(ValueError, "无法解析工程路径 loop-file"):
                _snapshot_manifest(folder)

    def test_watch_skips_unresolvable_revision_entry(self):
        inbox = (self.root / "inbox-skip").resolve()
        inbox.mkdir()
        bad = inbox / "bad"
        bad.mkdir()
        (bad / ".ready").write_text("", encoding="utf-8")
        self.assertions.write_text('{"assertions": []}', encoding="utf-8")
        out = self.root / "watcher-skip-out"
        real_resolve = Path.resolve

        def fake_resolve(path, *args, **kwargs):
            if path == bad:
                raise RuntimeError("symlink loop")
            return real_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", fake_resolve):
            gates = list(watch_handoffs(inbox, self.assertions, out, idle_timeout=0))
        self.assertEqual(gates, [])

    def test_watch_rejects_invalid_idle_timeout_before_creating_output(self):
        inbox = (self.root / "inbox-timeout").resolve()
        inbox.mkdir()
        out = self.root / "watcher-timeout-out"
        for bad in (-1, float("nan"), float("inf"), True, "1"):
            with self.subTest(idle_timeout=bad):
                with self.assertRaisesRegex(ValueError, "idle_timeout"):
                    list(watch_handoffs(inbox, self.assertions, out, idle_timeout=bad))
        self.assertFalse(out.exists())

    def test_handoff_resolve_errors_have_readable_path_context(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        real_resolve = Path.resolve

        def fake_project_resolve(path, *args, **kwargs):
            if path == self.project:
                raise RuntimeError("symlink loop")
            return real_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", fake_project_resolve):
            with self.assertRaisesRegex(ValueError, "无法解析工程路径"):
                run_handoff(self.project, self.assertions, self.root / "job-resolve")

        def fake_since_resolve(path, *args, **kwargs):
            if path == self.assertions:
                raise RuntimeError("symlink loop")
            return real_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", fake_since_resolve):
            with self.assertRaisesRegex(ValueError, "无法解析基线报告路径"):
                run_handoff(
                    self.project,
                    self.assertions,
                    self.root / "job-since-resolve",
                    since=self.assertions,
                )

        # 批次 AF：非路径类型与空路径统一抛 ValueError（非裸 AttributeError/TypeError）；str 路径可用
        for bad_p in (0, None, ["x"], "   "):
            with self.assertRaises(ValueError):
                run_handoff(bad_p, self.assertions, self.root / "job-bad-p")
        with self.assertRaisesRegex(ValueError, "基线报告"):
            run_handoff(self.project, self.assertions, self.root / "job-bad-since", since=123)

        inbox_af = self.root / "inbox-str-mode"
        inbox_af.mkdir()
        self.assertions.write_text('{"assertions": []}', encoding="utf-8")
        out_str_w = str(self.root / "watcher-str-out")
        self.assertEqual(list(watch_handoffs(str(inbox_af), str(self.assertions), out_str_w, idle_timeout=0)), [])
        # 字符串 idle_timeout 仍拒绝；超大整数 10**400/10**5000 抛 ValueError 而非 OverflowError/repr 崩溃
        for bad_idle in ("1", True, 10**400):
            with self.assertRaisesRegex(ValueError, "idle_timeout"):
                list(watch_handoffs(inbox_af, self.assertions, self.root / "watcher-bad-idle", idle_timeout=bad_idle))
        with self.assertRaises(ValueError):
            list(watch_handoffs(inbox_af, self.assertions, self.root / "watcher-bad-idle", idle_timeout=10**5000))
        with self.assertRaisesRegex(ValueError, "断言集"):
            list(watch_handoffs(inbox_af, 123, self.root / "watcher-bad-assertions", idle_timeout=0))

    def test_watch_unreadable_inbox_has_readable_error(self):
        inbox = self.root / "inbox"
        inbox.mkdir()
        self.assertions.write_text('{"assertions": []}', encoding="utf-8")
        out = self.root / "watcher-out"
        with patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(ValueError, "交接收件目录不可读"):
                list(watch_handoffs(inbox, self.assertions, out, idle_timeout=0.01))

    def test_report_and_strict_gate_statuses(self):
        for i, (kind, params, status, exit_code) in enumerate([
            ("net_exists", {"net": "GND"}, "passed", 0),
            ("net_exists", {"net": "MISSING"}, "rejected", 1),
            ("unregistered", {}, "blocked", 2),
            ("manual_confirm", {"reason": "inventory"}, "needs_review", 3),
        ]):
            with self.subTest(status=status):
                self._write([{"id": "T1", "kind": kind, "source": "intent", "params": params}])
                output = self.root / f"job-{i}"
                with patch("assertboard.handoff.collect", side_effect=self._capture) as capture:
                    text = io.StringIO()
                    with redirect_stdout(text):
                        code = main(["handoff", str(self.manifest), "--assertions", str(self.assertions),
                                     "--out", str(output)])
                    capture.assert_called_once_with(
                        str((output / "project").resolve()),
                        detail_prefixes=[""],
                        audit_dir=str((output / "runtime" / "steps").resolve()),
                    )
                saved = json.loads((output / "gate.json").read_text(encoding="utf-8"))
                self.assertEqual(code, exit_code)
                self.assertEqual(saved["status"], status)
                self.assertEqual(saved, json.loads(text.getvalue()))
                self.assertTrue((output / saved["report_md"]).is_file())
                self.assertTrue((output / saved["evidence"]).is_file())
                self.assertEqual(saved.get("runtime_steps_dir"), "runtime/steps")
                self.assertTrue((output / saved["runtime_steps_dir"] / "01-doctor.json").is_file())
                self.assertTrue((output / saved["format_validation"]).is_file())

    def test_project_netlist_rejects_malformed_production_shapes(self):
        from assertboard.handoff import _project_netlist

        for payload in (
            [],
            {"sch": []},
            {"sch": {"table": []}},
            {"sch": {}},
            {"errors": ["boom"]},
            {"errors": "boom"},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    _project_netlist(payload)
        netlist = _project_netlist({"sch": {"table": {"R1": {"pins": {"1": "GND"}}}}})
        self.assertEqual(netlist["components"]["R1"]["pinInfoMap"]["1"]["net"], "GND")
        with self.assertRaisesRegex(ValueError, "完整引脚明细"):
            _project_netlist({"sch": {"table": {"R1": "not-an-object"}}})
        # 批次 AF：errors 值为列表等非字符串时，ValueError 消息仍是可读字符串
        try:
            _project_netlist({"sch": {}, "errors": {"schNetlist": ["boom"]}})
            self.fail("expected ValueError")
        except ValueError as exc:
            self.assertIsInstance(exc.args[0], str)
            self.assertIn("boom", str(exc))

    def test_optional_artifact_failures_recorded_in_gate(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "MISSING"}}])
        output = self.root / "job-artifacts"
        with patch("assertboard.handoff.collect", side_effect=self._capture), \
             patch("assertboard.evidence.pcb.load_pcb", return_value=None), \
             patch("assertboard.handoff.build_proposals", side_effect=RuntimeError("proposal boom")), \
             patch("assertboard.handoff.render_html", side_effect=RuntimeError("html boom")):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual(gate["status"], "rejected")
        self.assertIn("proposal boom", gate["repair_proposals_error"])
        self.assertIn("html boom", gate["report_html_error"])
        self.assertNotIn("repair_proposals", gate)
        self.assertNotIn("report_html", gate)

    def test_find_previous_report_skips_malformed_sibling_jobs(self):
        from assertboard.handoff import _find_previous_report

        parent = self.root / "jobs"
        parent.mkdir()
        report = {"case": "demo", "results": [{"id": "A", "kind": "net_exists", "verdict": "PASS"}]}
        gate = {"assertions_sha256": "abc", "report_json": "report.json"}

        good = parent / "job-1"
        good.mkdir()
        (good / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (good / "gate.json").write_text(json.dumps(gate), encoding="utf-8")

        bad_gate = parent / "job-2"
        bad_gate.mkdir()
        (bad_gate / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (bad_gate / "gate.json").write_text("[]", encoding="utf-8")

        bad_report = parent / "job-3"
        bad_report.mkdir()
        (bad_report / "report.json").write_text("[]", encoding="utf-8")
        (bad_report / "gate.json").write_text(json.dumps(gate), encoding="utf-8")

        bad_shape = parent / "job-4"
        bad_shape.mkdir()
        (bad_shape / "report.json").write_text(
            json.dumps({"case": "demo", "results": [{"id": "A", "verdict": "MAYBE"}]}),
            encoding="utf-8",
        )
        (bad_shape / "gate.json").write_text(json.dumps(gate), encoding="utf-8")

        dup_gate = parent / "job-4b"
        dup_gate.mkdir()
        (dup_gate / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (dup_gate / "gate.json").write_text(
            '{"assertions_sha256":"other","assertions_sha256":"abc","report_json":"report.json"}',
            encoding="utf-8",
        )

        current = parent / "job-5"
        current.mkdir()
        chosen = _find_previous_report(current, "abc", case_name="demo")
        self.assertEqual(chosen, good / "report.json")

    def test_format_defects_and_missing_evidence_stop_before_editor(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        malformed = FormatValidation(False, 1, 1, ["PCB"], error_count=1, problems=[
            {"severity": "error", "code": "DATA_NOT_JSON", "fileLine": 9, "id": "track1"}
        ])
        review = FormatValidation(False, 1, 1, ["PCB"], error_count=1, problems=[
            {"severity": "error", "code": "UNKNOWN", "fileLine": 10}
        ])
        for i, (result, expected, code) in enumerate([
            (malformed, "blocked", 2), (None, "blocked", 2), (review, "needs_review", 3),
        ]):
            self.validator.return_value = result
            output = self.root / f"bad-format-{i}"
            with patch("assertboard.handoff.collect") as capture:
                gate = run_handoff(self.project, self.assertions, output)
                capture.assert_not_called()
            self.assertEqual((gate["status"], gate["stage"], gate["exit_code"]), (expected, "format", code))
            saved = json.loads((output / gate["format_validation"]).read_text(encoding="utf-8"))
            self.assertEqual(saved["files"][1]["path"], "board.epcb2")
            if result is not None:
                self.assertEqual(saved["files"][1]["problems"], result.problems)

    def test_known_metadata_preserves_review_and_exposes_electrical_failures(self):
        (self.project / "board.epcb2").write_text(
            '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"board"}|\n', encoding="utf-8"
        )
        display = dict(severity="error", code="SCHEMA_TYPE", docType="PCB", type="PRIMITIVE",
                       field="transparency", expected="number", value=None)
        pcb = FormatValidation(False, 1, 1, ["PCB"], error_count=1, problems=[display])
        page = FormatValidation(True, 1, 1, ["SCH_PAGE"])
        for net, status in [("GND", "needs_review"), ("MISSING", "rejected")]:
            self._write([{"id": "FORMAT-REVIEW", "kind": "net_exists", "source": "intent", "params": {"net": net}}])
            self.validator.side_effect = [pcb, page]
            output = self.root / net
            with patch("assertboard.handoff.collect", side_effect=self._capture):
                gate = run_handoff(self.project, self.assertions, output)
            self.assertEqual((gate["status"], gate["stage"]), (status, "complete"))
            self.assertEqual(gate["format_review_files"], ["board.epcb2"])
            self.assertEqual(gate["format_review_id"], "FORMAT-REVIEW-1")
            self.assertEqual(gate["summary"]["unverifiable"], 1)
            self.assertEqual((output / "assertions.input.json").read_bytes(), self.assertions.read_bytes())
            for report in ("report.json", "report.md", "report.html"):
                self.assertIn("FORMAT-REVIEW-1", (output / report).read_text(encoding="utf-8"))

    def test_incomplete_diagnostics_or_active_rules_still_stop_before_capture(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        display = dict(severity="error", code="SCHEMA_TYPE", docType="PCB", type="PRIMITIVE",
                       field="viewMode", expected="string", value=None)
        rule = dict(display, type="RULE", field="ruleState", value=0, id='["RULE","SAFE","Plane_innerPlane"]')
        for i, errors in enumerate(([display], [display, rule])):
            pcb = FormatValidation(False, 1, 1, ["PCB"], error_count=2, problems=errors)
            self.validator.side_effect = [pcb, FormatValidation(True, 1, 1, ["SCH_PAGE"])]
            with patch("assertboard.handoff.collect") as capture:
                gate = run_handoff(self.project, self.assertions, self.root / f"bad-{i}")
            capture.assert_not_called()
            self.assertEqual((gate["status"], gate["stage"]), ("needs_review", "format"))

    def test_failed_capture_preserves_evidence_without_evaluating(self):
        self._write([{"id": "T1", "kind": "manual_confirm", "source": "intent"}])
        output = self.root / "job"
        with patch("assertboard.handoff.collect", return_value=RuntimeEvidence(False, "CLI unavailable")):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual((gate["status"], gate["stage"], gate["reason"]),
                         ("blocked", "capture", "CLI unavailable"))
        self.assertTrue((output / "runtime" / "evidence.json").is_file())
        self.assertFalse((output / "report.json").exists())

    def test_missing_netlist_preserves_the_specific_synchronization_failure(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        output = self.root / "job"
        reason = "原理图文档未通过一致性屏障，未读取生产数据"

        def capture_without_netlist(folder, *, detail_prefixes, audit_dir=None):
            ev = self._capture(folder, detail_prefixes=detail_prefixes, audit_dir=audit_dir)
            ev.production = {"errors": {"__probe__": reason}}
            return ev

        with patch("assertboard.handoff.collect", side_effect=capture_without_netlist):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual((gate["status"], gate["stage"], gate["reason"]), ("blocked", "capture", reason))
        self.assertFalse((output / "report.json").exists())

    def test_handoff_uses_the_successful_retry_session(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        output = self.root / "job"

        def retried_capture(folder, *, detail_prefixes, audit_dir=None):
            ev = self._capture(folder, detail_prefixes=detail_prefixes, audit_dir=audit_dir)
            ev.steps = [RuntimeStep("session_close", False), RuntimeStep("retry_runtime", True),
                        RuntimeStep("session_close", True)]
            return ev

        with patch("assertboard.handoff.collect", side_effect=retried_capture):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual(gate["status"], "passed")

    def test_empty_and_duplicate_assertions_block_before_opening_eda(self):
        assertion = {"id": "T1", "kind": "manual_confirm", "source": "intent"}
        for i, checks in enumerate([[], [assertion, assertion], [{**assertion, "source": ""}]]):
            self._write(checks)
            with patch("assertboard.handoff.collect") as capture:
                gate = run_handoff(self.project, self.assertions, self.root / f"job-{i}")
            self.assertEqual((gate["status"], gate["stage"]), ("blocked", "input"))
            capture.assert_not_called()

    def test_upstream_changes_cannot_pass_on_old_snapshot(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])

        variant = self.project / "board.evar"
        variant.write_text("{}", encoding="utf-8")

        def capture_and_change(folder, *, detail_prefixes, audit_dir=None):
            ev = self._capture(folder, detail_prefixes=detail_prefixes, audit_dir=audit_dir)
            self.assertEqual((Path(folder) / variant.name).read_text(encoding="utf-8"), "{}")
            variant.write_text('{"updated": true}', encoding="utf-8")
            return ev

        with patch("assertboard.handoff.collect", side_effect=capture_and_change):
            gate = run_handoff(self.project, self.assertions, self.root / "job")
        self.assertEqual((gate["status"], gate["stage"], gate["summary"]["pass"]),
                         ("blocked", "verify_version", 1))

    def test_existing_or_nested_output_is_not_overwritten(self):
        with self.assertRaises(ValueError):
            run_handoff(self.project, self.assertions, self.project / "reports")
        self.assertFalse((self.project / "reports").exists())
        with self.assertRaises(FileExistsError):
            run_handoff(self.project, self.assertions, self.root)

    def test_inbox_waits_for_publication_and_rechecks_new_revisions(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        inbox = self.root / "inbox"
        inbox.mkdir()
        for name in ("rev-1", "rev-2"):
            target = inbox / name
            target.mkdir()
            (target / self.manifest.name).write_text(json.dumps({"name": name}), encoding="utf-8")
            (target / "board.epcb2").write_text("", encoding="utf-8")
            (target / "page.esch2").write_text("", encoding="utf-8")
        output = self.root / "jobs"
        (inbox / "rev-1" / ".ready").touch()
        with patch("assertboard.handoff.collect", side_effect=self._capture) as capture:
            first, = watch_handoffs(inbox, self.assertions, output, idle_timeout=0)
            self.assertFalse((output / "rev-2").exists())
            (inbox / "rev-2" / ".ready").touch()
            second, = watch_handoffs(inbox, self.assertions, output, idle_timeout=0)
            self.assertEqual(list(watch_handoffs(inbox, self.assertions, output, idle_timeout=0)), [])
        self.assertEqual(capture.call_count, 2)
        self.assertEqual((first["revision"], second["revision"]), ("rev-1", "rev-2"))
        self.assertEqual(first["assertions_sha256"], second["assertions_sha256"])
        self.assertNotEqual(first["project_sha256"], second["project_sha256"])

    def _capture_with_manifest_net(self, folder, *, detail_prefixes, audit_dir=None):
        data = json.loads((Path(folder) / "board.eprj3").read_text(encoding="utf-8"))
        net = data.get("j1_pin1", "GND")
        return RuntimeEvidence(
            available=True, project_sha256=project_manifest_sha256(folder),
            env={"schematics": [{"name": "Schematic1"}]}, discovery={"pcbs": [{"name": "PCB1"}]},
            production={"sch": {"table": {"J1": {"pins": {"1": net}}}}},
        )

    def _write_revision(self, folder: Path, net: str) -> None:
        folder.mkdir()
        (folder / self.manifest.name).write_text(
            json.dumps({"name": folder.name, "j1_pin1": net}), encoding="utf-8"
        )
        (folder / "board.epcb2").write_text("", encoding="utf-8")
        (folder / "page.esch2").write_text("", encoding="utf-8")

    def test_handoff_auto_compares_previous_version_and_writes_incremental(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        jobs = self.root / "jobs"
        jobs.mkdir()
        with patch("assertboard.handoff.collect", side_effect=self._capture_with_manifest_net):
            for name, net, expected_status in [("rev-1", "GND", "passed"), ("rev-2", "GND", "passed"),
                                               ("rev-3", "VCC", "rejected")]:
                revision = self.root / name
                self._write_revision(revision, net)
                gate = run_handoff(revision, self.assertions, jobs / name)
                saved = json.loads((jobs / name / "gate.json").read_text(encoding="utf-8"))
                self.assertEqual(gate["status"], expected_status)
                self.assertEqual(saved["incremental"], gate["incremental"])

        first = json.loads((jobs / "rev-1" / "gate.json").read_text(encoding="utf-8"))
        self.assertFalse(first["incremental"]["available"])
        self.assertIn("上一版", first["incremental"]["reason"])

        second = json.loads((jobs / "rev-2" / "gate.json").read_text(encoding="utf-8"))
        inc2 = second["incremental"]
        self.assertTrue(inc2["available"])
        self.assertTrue(inc2["passed"])
        self.assertEqual(inc2["policy"], "new-fail")
        self.assertEqual(inc2["summary"]["new_fail"], 0)
        self.assertEqual(inc2["summary"]["fixed"], 0)
        self.assertEqual(inc2["summary"]["unchanged"], 1)
        self.assertEqual(inc2["new_fail_ids"], [])
        self.assertTrue((jobs / "rev-2" / "diff.json").is_file())
        self.assertTrue((jobs / "rev-2" / "diff.md").is_file())
        self.assertTrue((jobs / "rev-2" / "diff.html").is_file())

        third = json.loads((jobs / "rev-3" / "gate.json").read_text(encoding="utf-8"))
        inc3 = third["incremental"]
        self.assertTrue(inc3["available"])
        self.assertFalse(inc3["passed"])
        self.assertEqual(inc3["new_fail_ids"], ["T1"])
        self.assertEqual(inc3["summary"]["new_fail"], 1)
        diff3 = json.loads((jobs / "rev-3" / "diff.json").read_text(encoding="utf-8"))
        self.assertEqual([it["id"] for it in diff3["buckets"]["new_fail"]], ["T1"])
        self.assertEqual(diff3["old"]["case"], "board")
        self.assertEqual(diff3["new"]["case"], "board")

    def test_incremental_handoff_writes_interactive_diff_html(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        jobs = self.root / "jobs-html"
        jobs.mkdir()
        with patch("assertboard.handoff.collect", side_effect=self._capture_with_manifest_net):
            for name, net in [("rev-1", "GND"), ("rev-2", "VCC")]:
                revision = self.root / f"html-{name}"
                self._write_revision(revision, net)
                gate = run_handoff(revision, self.assertions, jobs / name)
        inc = gate["incremental"]
        self.assertTrue(inc["available"])
        self.assertEqual(inc["diff_html"], "diff.html")
        diff_html = (jobs / "rev-2" / "diff.html").read_text(encoding="utf-8")
        self.assertIn('id="dsev-filter"', diff_html)
        self.assertIn("exportDiffCsv", diff_html)

    def test_handoff_explicit_since_and_invalid_baseline(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        jobs = self.root / "jobs"
        jobs.mkdir()
        with patch("assertboard.handoff.collect", side_effect=self._capture_with_manifest_net):
            for name, net in [("rev-1", "VCC"), ("rev-2", "GND")]:
                revision = self.root / name
                self._write_revision(revision, net)
                run_handoff(revision, self.assertions, jobs / name)
            # rev-3 显式指定 rev-1 为基线（虽然同级 rev-2 更新），且使用 any-fail 策略
            rev3 = self.root / "rev-3"
            self._write_revision(rev3, "GND")
            gate = run_handoff(
                rev3, self.assertions, jobs / "rev-3",
                since=jobs / "rev-1" / "report.json", fail_on="any-fail",
            )
        inc = gate["incremental"]
        self.assertTrue(inc["available"])
        self.assertEqual(inc["policy"], "any-fail")
        self.assertEqual(inc["baseline_generated_at"], json.loads((jobs / "rev-1" / "report.json").read_text(encoding="utf-8"))["generated_at"])
        self.assertEqual(inc["fixed_ids"], ["T1"])
        self.assertTrue(inc["passed"])

        out = jobs / "rev-bad"
        with patch("assertboard.handoff.collect") as capture:
            bad = run_handoff(self.root / "rev-3", self.assertions, out, since=jobs / "missing.json")
            capture.assert_not_called()
        self.assertEqual((bad["status"], bad["stage"], bad["exit_code"]), ("blocked", "input", 2))
        self.assertIn("无法读取基线报告", bad["reason"])
        self.assertFalse((out / "report.json").exists())

    def test_watch_handoff_automatic_incremental_across_revisions(self):
        self._write([{"id": "T1", "kind": "net_exists", "source": "intent", "params": {"net": "GND"}}])
        inbox = self.root / "inbox"
        inbox.mkdir()
        # 用两个不同的源目录构造收件箱
        (inbox / "rev-1").mkdir()
        (inbox / "rev-1" / self.manifest.name).write_text(json.dumps({"name": "rev-1", "j1_pin1": "GND"}), encoding="utf-8")
        (inbox / "rev-1" / "board.epcb2").write_text("", encoding="utf-8")
        (inbox / "rev-1" / "page.esch2").write_text("", encoding="utf-8")
        (inbox / "rev-2").mkdir()
        (inbox / "rev-2" / self.manifest.name).write_text(json.dumps({"name": "rev-2", "j1_pin1": "VCC"}), encoding="utf-8")
        (inbox / "rev-2" / "board.epcb2").write_text("", encoding="utf-8")
        (inbox / "rev-2" / "page.esch2").write_text("", encoding="utf-8")
        for name in ("rev-1", "rev-2"):
            (inbox / name / ".ready").touch()
        output = self.root / "jobs-watch"
        with patch("assertboard.handoff.collect", side_effect=self._capture_with_manifest_net):
            gates = list(watch_handoffs(inbox, self.assertions, output, idle_timeout=0))
        self.assertEqual(len(gates), 2)
        first, second = gates
        self.assertFalse(first["incremental"]["available"])
        self.assertTrue(second["incremental"]["available"])
        self.assertFalse(second["incremental"]["passed"])
        self.assertEqual(second["incremental"]["new_fail_ids"], ["T1"])
        disk_second = json.loads((output / "rev-2" / "gate.json").read_text(encoding="utf-8"))
        self.assertEqual(disk_second["incremental"], second["incremental"])
        self.assertTrue((output / "rev-2" / "diff.json").is_file())
        self.assertTrue((output / "rev-2" / "diff.md").is_file())

    def test_previous_report_lookup_tolerates_unreadable_parent(self):
        from assertboard.handoff import _find_previous_report

        jobs = self.root / "jobs-unreadable"
        jobs.mkdir()
        with patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
            self.assertIsNone(_find_previous_report(jobs / "job-b", "abc"))

    def test_rejects_bytes_pathlike_and_blank_assertions_path(self):
        class _BytesPath:
            def __fspath__(self):
                return b"assertions.json"

        inbox = self.root / "inbox-bad-assertions"
        inbox.mkdir()
        out_watch = self.root / "jobs-bad-assertions"
        for bad in (_BytesPath(), "   "):
            with self.assertRaises(ValueError):
                next(watch_handoffs(inbox, bad, out_watch, idle_timeout=0))  # type: ignore[arg-type]

        for idx, bad in enumerate((_BytesPath(), "   ")):
            gate = run_handoff(self.project, bad, self.root / f"handoff-bad-assertions-{idx}")  # type: ignore[arg-type]
            self.assertEqual(gate["status"], "blocked")
            self.assertEqual(gate["stage"], "input")
