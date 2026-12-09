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
