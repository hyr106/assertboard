from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from assertboard.cli import main
from assertboard.evidence.runtime import RuntimeEvidence, project_manifest_sha256
from assertboard.handoff import run_handoff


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
        self.assertions = self.root / "intent.json"

    def _write(self, checks):
        self.assertions.write_text(json.dumps({"assertions": checks}), encoding="utf-8")

    def _capture(self, folder, *, detail_prefixes):
        self.assertEqual(detail_prefixes, [""])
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
                    capture.assert_called_once_with(str(output / "project"), detail_prefixes=[""])
                saved = json.loads((output / "gate.json").read_text(encoding="utf-8"))
                self.assertEqual(code, exit_code)
                self.assertEqual(saved["status"], status)
                self.assertEqual(saved, json.loads(text.getvalue()))
                self.assertTrue((output / saved["report_md"]).is_file())
                self.assertTrue((output / saved["evidence"]).is_file())

    def test_failed_capture_preserves_evidence_without_evaluating(self):
        self._write([{"id": "T1", "kind": "manual_confirm", "source": "intent"}])
        output = self.root / "job"
        with patch("assertboard.handoff.collect", return_value=RuntimeEvidence(False, "CLI unavailable")):
            gate = run_handoff(self.project, self.assertions, output)
        self.assertEqual((gate["status"], gate["stage"], gate["reason"]),
                         ("blocked", "capture", "CLI unavailable"))
        self.assertTrue((output / "runtime" / "evidence.json").is_file())
        self.assertFalse((output / "report.json").exists())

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

        def capture_and_change(folder, *, detail_prefixes):
            ev = self._capture(folder, detail_prefixes=detail_prefixes)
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
