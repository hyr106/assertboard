"""经人工确认的 Source API 修复写回门禁与副本回归测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.cli import main  # noqa: E402
from assertboard.repair import LEVEL_MECHANICAL, Proposal  # noqa: E402
from assertboard.repair_source import (  # noqa: E402
    ConfirmationGateError,
    _case_fingerprint,
    _execute_live_source_patch,
    apply_confirmed_via_source_api,
    build_source_api_patch_script,
    validate_confirmed_proposals,
)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE1 = os.path.join(REPO, "cases", "breath-led")


class TestConfirmationGate(unittest.TestCase):
    def _sample_proposals(self) -> list[Proposal]:
        return [
            Proposal(
                assertion_id="B1-3",
                kind="component_value",
                description="R5=220Ω",
                source="intent",
                level=LEVEL_MECHANICAL,
                designator="R5",
                field_name="Value",
                from_value="100Ω",
                to_value="220Ω",
            ),
            Proposal(
                assertion_id="B1-21",
                kind="topology_path",
                description="U2 RB",
                source="intent",
                level="needs_design",
                designator="U2",
            ),
        ]

    def test_missing_approver_rejected(self):
        with self.assertRaises(ConfirmationGateError) as cm:
            validate_confirmed_proposals(self._sample_proposals(), ["B1-3"], "")
        self.assertIn("--confirmed-by", str(cm.exception))

    def test_missing_proposal_id_rejected(self):
        with self.assertRaises(ConfirmationGateError) as cm:
            validate_confirmed_proposals(self._sample_proposals(), [], "alice")
        self.assertIn("--confirm-proposal", str(cm.exception))

    def test_non_mechanical_proposal_rejected(self):
        with self.assertRaises(ConfirmationGateError) as cm:
            validate_confirmed_proposals(self._sample_proposals(), ["B1-21"], "alice")
        self.assertIn("needs_design", str(cm.exception))

    def test_unknown_proposal_id_rejected(self):
        with self.assertRaises(ConfirmationGateError):
            validate_confirmed_proposals(self._sample_proposals(), ["NO-SUCH"], "alice")

    def test_valid_mechanical_proposal_passes_gate(self):
        selected = validate_confirmed_proposals(self._sample_proposals(), ["B1-3"], "alice")
        self.assertEqual([p.assertion_id for p in selected], ["B1-3"])

    def test_string_or_mixed_confirm_ids_are_normalized(self):
        selected = validate_confirmed_proposals(self._sample_proposals(), " B1-3 ", "alice")
        self.assertEqual([p.assertion_id for p in selected], ["B1-3"])
        selected2 = validate_confirmed_proposals(
            self._sample_proposals(), [None, 123, " B1-3 ", ""], "alice"
        )
        self.assertEqual([p.assertion_id for p in selected2], ["B1-3"])


class TestSourceApiScriptAndRegression(unittest.TestCase):
    def test_generated_script_uses_official_source_api_and_wait_barriers(self):
        p = Proposal(
            assertion_id="B1-3",
            kind="component_value",
            description="R5=220Ω",
            source="intent",
            level=LEVEL_MECHANICAL,
            designator="R5",
            field_name="Value",
            from_value="100Ω",
            to_value="220Ω",
        )
        script = build_source_api_patch_script([p])
        self.assertIn("eda.dmt_Project.waitForReady()", script)
        self.assertIn("eda.sch_SourceDocument.waitForPersistReady", script)
        self.assertIn("eda.sch_Document.waitForAllDocsConsistent", script)
        self.assertIn("eda.sch_PrimitiveComponent.modify", script)
        self.assertIn("eda.sch_PrimitiveComponent.get(compId)", script)
        self.assertIn("eda.sch_Document.save()", script)
        self.assertIn('"designator": "R5"', script)
        self.assertIn('"to_value": "220Ω"', script)

    def test_overlapping_work_dir_is_rejected_before_reading_or_writing(self):
        before = _case_fingerprint(CASE1)
        nested = os.path.join(CASE1, "_repair_work_overlap")
        for work in (CASE1, nested):
            with self.assertRaisesRegex(ValueError, "工作目录不能与源案例目录重叠"):
                apply_confirmed_via_source_api(
                    CASE1, work, confirm_ids=["B1-3"], confirmed_by="engineer-zhang"
                )
        self.assertFalse(os.path.exists(nested))
        self.assertEqual(before, _case_fingerprint(CASE1))

    def test_copy_regression_blocks_when_side_effect_causes_new_violation_and_keeps_source_immutable(self):
        """只改 R6 封装（B1-4a）不改 BOM，必触发 B1-15c（bom_footprint_match）新增违反 → 退出码 3 且源目录不变。"""
        before_hash = _case_fingerprint(CASE1)
        with tempfile.TemporaryDirectory() as work:
            res = apply_confirmed_via_source_api(
                CASE1,
                work,
                confirm_ids=["B1-4a"],
                confirmed_by="engineer-zhang",
                execute_live=False,
            )
            self.assertEqual(res["status"], "regression_failed")
            self.assertEqual(res["exit_code"], 3)
            self.assertTrue(res["source_immutable"])
            self.assertIn("B1-4a", res["regression"]["fixed"])
            self.assertIn("B1-15c", res["regression"]["new_violation"])
            self.assertTrue(Path(res["script_path"]).is_file())
            self.assertTrue(Path(res["confirmation_audit_path"]).is_file())
            audit = json.loads(Path(res["confirmation_audit_path"]).read_text(encoding="utf-8"))
            self.assertEqual(audit["confirmed_by"], "engineer-zhang")
        self.assertEqual(_case_fingerprint(CASE1), before_hash)

    def test_changing_value_without_reselection_triggers_lcsc_reselection_regression_block(self):
        """R5 只改值（B1-3）不换立创编号 C22775，必触发 B1-27（lcsc_reselection）新增违反 → 退出码 3。"""
        before_hash = _case_fingerprint(CASE1)
        with tempfile.TemporaryDirectory() as work:
            res = apply_confirmed_via_source_api(
                CASE1,
                work,
                confirm_ids=["B1-3"],
                confirmed_by="engineer-zhang",
                execute_live=False,
            )
            self.assertEqual(res["status"], "regression_failed")
            self.assertEqual(res["exit_code"], 3)
            self.assertIn("B1-3", res["regression"]["fixed"])
            self.assertIn("B1-27", res["regression"]["new_violation"])
        self.assertEqual(_case_fingerprint(CASE1), before_hash)

    def _make_clean_mechanical_case(self, root: Path) -> Path:
        case = root / "mini-case"
        (case / "export").mkdir(parents=True)
        (case / "mini.eprj3").write_text("{}", encoding="utf-8")
        nl = {
            "version": "5",
            "components": {
                "gge1": {
                    "props": {
                        "Designator": "R1",
                        "Value": "100Ω",
                        "Supplier Footprint": "0603",
                        "Supplier Part": "",
                    },
                    "pinInfoMap": {"1": {"number": "1", "net": "VCC"}, "2": {"number": "2", "net": "GND"}},
                }
            },
        }
        (case / "export" / "mini-netlist.net").write_text(json.dumps(nl, ensure_ascii=False), encoding="utf-8")
        assertions = {
            "case": "mini-case",
            "project": {"netlist": "export/mini-netlist.net", "export_dir": "export"},
            "assertions": [
                {
                    "id": "M-1",
                    "kind": "component_value",
                    "description": "R1 阻值应为 220Ω",
                    "source": "intent",
                    "params": {"designator": "R1", "value": "220Ω"},
                }
            ],
        }
        (case / "assertions.json").write_text(json.dumps(assertions, ensure_ascii=False), encoding="utf-8")
        return case

    def test_clean_confirmed_mechanical_fix_passes_copy_regression(self):
        """无连带冲突的机械修复在副本上回归通过（退出码 0）且源目录哈希不变。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = self._make_clean_mechanical_case(root)
            before_hash = _case_fingerprint(str(case))
            res = apply_confirmed_via_source_api(
                str(case),
                str(root / "work"),
                confirm_ids=["M-1"],
                confirmed_by="engineer-zhang",
                execute_live=False,
            )
            self.assertEqual(res["status"], "passed")
            self.assertEqual(res["exit_code"], 0)
            self.assertIn("M-1", res["regression"]["fixed"])
            self.assertEqual(res["regression"]["new_violation"], [])
            self.assertEqual(_case_fingerprint(str(case)), before_hash)

    def test_live_source_api_mode_audits_all_cli_steps_and_validates_format(self):
        """live 模式逐步骤落盘原始 JSON、调用官方格式校验并执行副本回归。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = self._make_clean_mechanical_case(root)
            nl = json.loads((case / "export" / "mini-netlist.net").read_text(encoding="utf-8"))
            nl["components"]["gge1"]["props"]["Value"] = "220Ω"
            repaired_netlist_text = json.dumps(nl, ensure_ascii=False)

            responses = [
                ({"ok": True, "value": {"connected": False}}, ""),
                ({"ok": True, "value": {"sessionId": "sid-repair"}}, ""),
                (
                    {
                        "ok": True,
                        "value": {
                            "ready": True,
                            "modified": [{"assertion_id": "M-1", "designator": "R1"}],
                            "verified": ["M-1"],
                            "missing": [],
                            "savedPages": [{"page": "P1", "saved": True}],
                            "consistentAfter": {"ok": True},
                            "persistAfter": {"ok": True},
                            "netlistText": repaired_netlist_text,
                            "errors": [],
                        },
                    },
                    "",
                ),
                ({"ok": True}, ""),
            ]
            calls: list[list[str]] = []

            def fake_runner(cmd, timeout=180):
                calls.append(cmd)
                return responses.pop(0)

            refreshed_paths: list[str] = []

            def fake_refresher(path: str) -> dict[str, object]:
                refreshed_paths.append(path)
                return {"refreshed": True, "project_sha256": "test-copy-sha"}

            res = apply_confirmed_via_source_api(
                str(case),
                str(root / "work"),
                confirm_ids=["M-1"],
                confirmed_by="reviewer-li",
                execute_live=True,
                runner=fake_runner,
                format_validator=lambda _p: {"status": "passed", "files": []},
                runtime_refresher=fake_refresher,
            )
            self.assertEqual(res["execution_mode"], "live_source_api")
            self.assertEqual(res["status"], "passed")
            self.assertEqual(res["exit_code"], 0)
            self.assertIn("M-1", res["regression"]["fixed"])
            self.assertEqual(res["format_validation"]["status"], "passed")
            self.assertEqual(refreshed_paths, [str(root / "work" / "source-repair-copy")])
            self.assertTrue(res["runtime_refresh"]["refreshed"])
            steps = sorted(p.name for p in Path(res["steps_dir"]).glob("*.json"))
            self.assertEqual(
                steps,
                [
                    "01-doctor.json",
                    "02-open.json",
                    "03-invoke_source_patch.json",
                    "04-session_close.json",
                ],
            )
            self.assertIn("--destroy", calls[-1])

    def test_live_source_post_write_scan_error_returns_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = self._make_clean_mechanical_case(root)
            nl = json.loads((case / "export" / "mini-netlist.net").read_text(encoding="utf-8"))
            nl["components"]["gge1"]["props"]["Value"] = "220Ω"
            repaired = json.dumps(nl, ensure_ascii=False)
            responses = [
                ({"ok": True, "value": {"connected": False}}, ""),
                ({"ok": True, "value": {"sessionId": "sid"}}, ""),
                ({"ok": True, "value": {"ready": True,
                    "modified": [{"assertion_id": "M-1", "designator": "R1"}],
                    "verified": ["M-1"], "missing": [],
                    "savedPages": [{"page": "P1", "saved": True}],
                    "consistentAfter": {"ok": True}, "persistAfter": {"ok": True},
                    "netlistText": repaired, "errors": []}}, ""),
                ({"ok": True}, ""),
            ]
            with mock.patch(
                "assertboard.repair_source._find_eprj",
                side_effect=[root / "work" / "source-repair-copy" / "mini.eprj3",
                              PermissionError("denied")],
            ):
                res = apply_confirmed_via_source_api(
                    str(case), str(root / "work"),
                    confirm_ids=["M-1"], confirmed_by="reviewer-li",
                    execute_live=True,
                    runner=lambda cmd, timeout=180: responses.pop(0),
                    format_validator=lambda _p: {"status": "passed", "files": []},
                )
            self.assertEqual(res["status"], "blocked")
            self.assertEqual(res["exit_code"], 2)
            self.assertIn("写回后无法读取副本工程目录", res["reason"])
            self.assertTrue(res["source_immutable"])

    def test_live_source_patch_tolerates_non_dict_runner_payloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy = root / "copy"
            copy.mkdir()
            (copy / "demo.eprj3").write_text("{}", encoding="utf-8")
            steps = root / "steps"
            steps.mkdir()
            with mock.patch(
                "assertboard.repair_source.rt.cli_path", return_value="fake-cli"
            ):
                ok, reason, detail = _execute_live_source_patch(
                    copy,
                    root / "script.js",
                    steps,
                    runner=lambda cmd, timeout=180: (["not", "a", "dict"], "raw error"),
                )
        self.assertFalse(ok)
        self.assertIn("doctor 失败", reason)
        self.assertEqual(detail, {})

    def test_live_source_patch_normalizes_non_list_errors_and_barriers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy = root / "copy"
            copy.mkdir()
            (copy / "demo.eprj3").write_text("{}", encoding="utf-8")
            steps = root / "steps"
            steps.mkdir()
            responses = [
                ({"ok": True, "value": {}}, ""),
                ({"ok": True, "value": {"sessionId": "sid-x"}}, ""),
                (
                    {
                        "ok": True,
                        "value": {
                            "ready": True,
                            "errors": "",
                            "missing": "M-1",
                            "consistentAfter": "bad",
                            "persistAfter": [],
                        },
                    },
                    "",
                ),
                ({"ok": True}, ""),
            ]
            with mock.patch(
                "assertboard.repair_source.rt.cli_path", return_value="fake-cli"
            ):
                ok, reason, _detail = _execute_live_source_patch(
                    copy,
                    root / "script.js",
                    steps,
                    runner=lambda cmd, timeout=180: responses.pop(0),
                )
        self.assertFalse(ok)
        self.assertIn("部分确认提案未能在原理图中定位并回读确认", reason)
        self.assertIn("M-1", reason)

    def test_live_source_patch_reports_non_dict_invoke_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            copy = root / "copy"
            copy.mkdir()
            (copy / "demo.eprj3").write_text("{}", encoding="utf-8")
            steps = root / "steps"
            steps.mkdir()
            responses = [
                ({"ok": True, "value": {}}, ""),
                ({"ok": True, "value": {"sessionId": "sid-x"}}, ""),
                (["not", "a", "dict"], ""),
                ({"ok": True}, ""),
            ]
            with mock.patch(
                "assertboard.repair_source.rt.cli_path", return_value="fake-cli"
            ):
                ok, reason, detail = _execute_live_source_patch(
                    copy,
                    root / "script.js",
                    steps,
                    runner=lambda cmd, timeout=180: responses.pop(0),
                )
        self.assertFalse(ok)
        self.assertIn("invoke 返回值不是对象", reason)
        self.assertEqual(detail, {})

    def test_cli_apply_confirmed_enforces_gate_and_exit_codes(self):
        # Missing --confirmed-by -> exit 2
        code_no_approver = main(
            ["repair", CASE1, "--apply-confirmed", "--confirm-proposal", "B1-3", "--quiet"]
        )
        self.assertEqual(code_no_approver, 2)
        # Confirmed B1-4a -> regression_failed (B1-15c new violation) -> exit 3
        code_reg_fail = main(
            [
                "repair",
                CASE1,
                "--apply-confirmed",
                "--confirm-proposal",
                "B1-4a",
                "--confirmed-by",
                "alice",
                "--quiet",
            ]
        )
        self.assertEqual(code_reg_fail, 3)
        # Clean mechanical case -> regression passed -> exit 0
        with tempfile.TemporaryDirectory() as tmp:
            case = self._make_clean_mechanical_case(Path(tmp))
            code_ok = main(
                [
                    "repair",
                    str(case),
                    "--apply-confirmed",
                    "--confirm-proposal",
                    "M-1",
                    "--confirmed-by",
                    "alice",
                    "--quiet",
                ]
            )
            self.assertEqual(code_ok, 0)


    def test_live_mode_refuses_to_delete_unmarked_existing_copy_dir(self):
        from assertboard.inject import InjectionError

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = self._make_clean_mechanical_case(root)
            work = root / "work"
            copy = work / "source-repair-copy"
            copy.mkdir(parents=True)
            sentinel = copy / "keep.txt"
            sentinel.write_text("user data", encoding="utf-8")
            with self.assertRaisesRegex(InjectionError, "拒绝覆盖非本工具生成的目录"):
                apply_confirmed_via_source_api(
                    str(case),
                    str(work),
                    confirm_ids=["M-1"],
                    confirmed_by="reviewer-li",
                    execute_live=True,
                )
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "user data")


class TestLiveSourcePatchReadErrors(unittest.TestCase):
    def test_unreadable_copy_dir_returns_blocked_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "copy"
            copy_dir.mkdir()
            with mock.patch(
                "assertboard.repair_source._find_eprj",
                side_effect=PermissionError("denied"),
            ):
                ok, reason, detail = _execute_live_source_patch(
                    copy_dir, copy_dir / "patch.js", copy_dir / "steps",
                    lambda *a, **k: ({}, ""),
                )
        self.assertFalse(ok)
        self.assertIn("副本目录不可读", reason)
        self.assertEqual(detail, {})


class TestRuntimeEvidenceRefresh(unittest.TestCase):
    def test_refresh_resolves_project_subdir_with_eprj3(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from assertboard.repair import _refresh_runtime_evidence

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            project = case / "project"
            project.mkdir(parents=True)
            (project / "demo.eprj3").write_text("{}", encoding="utf-8")
            (case / "runtime").mkdir()
            seen: dict[str, object] = {}

            def fake_collect(project_dir, lcsc_ids=None, **kwargs):
                seen["project_dir"] = project_dir
                seen["ids"] = lcsc_ids
                return SimpleNamespace(
                    available=True,
                    cli_version="4.1.test",
                    collected_at="2026-12-17T00:00:00+08:00",
                    project_sha256="a" * 64,
                    reason="",
                )

            def fake_save(ev, archive):
                seen["archive"] = archive

            with (
                patch("assertboard.evidence.runtime.cli_available", return_value=True),
                patch("assertboard.evidence.runtime.collect", side_effect=fake_collect),
                patch("assertboard.evidence.runtime.save_archived", side_effect=fake_save),
            ):
                res = _refresh_runtime_evidence(str(case))
            self.assertTrue(res["refreshed"])
            self.assertEqual(seen["project_dir"], str(project))
            self.assertEqual(seen["archive"], str(case / "runtime" / "evidence.json"))
            self.assertEqual(res["archive"], "runtime/evidence.json")

    def test_refresh_returns_unavailable_when_archive_write_fails(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from assertboard.repair import _refresh_runtime_evidence

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            case.mkdir()
            ev = SimpleNamespace(available=True, reason="", cli_version="4",
                                  collected_at="2026-12-20T00:00:00+08:00", project_sha256="a" * 64)
            with (
                patch("assertboard.evidence.runtime.cli_available", return_value=True),
                patch("assertboard.evidence.runtime.collect", return_value=ev),
                patch("assertboard.evidence.runtime.save_archived", side_effect=PermissionError("denied")),
            ):
                res = _refresh_runtime_evidence(str(case))
        self.assertFalse(res["refreshed"])
        self.assertIn("运行时证据归档写入失败", res["reason"])

    def test_refresh_returns_unavailable_when_archive_write_raises_value_error(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from assertboard.repair import _refresh_runtime_evidence

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            case.mkdir()
            ev = SimpleNamespace(available=True, reason="", cli_version="4",
                                  collected_at="2026-12-20T00:00:00+08:00", project_sha256="a" * 64)
            with (
                patch("assertboard.evidence.runtime.cli_available", return_value=True),
                patch("assertboard.evidence.runtime.collect", return_value=ev),
                patch("assertboard.evidence.runtime.save_archived", side_effect=ValueError("bad payload")),
            ):
                res = _refresh_runtime_evidence(str(case))
        self.assertFalse(res["refreshed"])
        self.assertIn("运行时证据归档写入失败", res["reason"])
        self.assertIn("ValueError", res["reason"])

    def test_refresh_returns_unavailable_when_project_dir_listing_fails(self):
        from unittest.mock import patch

        from assertboard.repair import _refresh_runtime_evidence

        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            (case / "project").mkdir(parents=True)
            with patch("assertboard.repair.os.listdir", side_effect=PermissionError("denied")):
                res = _refresh_runtime_evidence(str(case))
        self.assertFalse(res["refreshed"])
        self.assertIn("工程目录不可读", res["reason"])


if __name__ == "__main__":
    unittest.main()
