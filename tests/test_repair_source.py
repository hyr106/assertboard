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

        import dataclasses

        for bad_by in (123, True, ["alice"], None):
            with self.assertRaises(ConfirmationGateError) as cm_bad_by:
                validate_confirmed_proposals(self._sample_proposals(), ["B1-3"], bad_by)
            self.assertIn("--confirmed-by", str(cm_bad_by.exception))
        for bad_ids in ({"B1-3": 1}, 123, {"B1-3"}, True):
            with self.assertRaises(ConfirmationGateError):
                validate_confirmed_proposals(self._sample_proposals(), bad_ids, "alice")
        selected_t = validate_confirmed_proposals(
            self._sample_proposals(), ("B1-3", "B1-3"), "alice"
        )
        self.assertEqual([p.assertion_id for p in selected_t], ["B1-3"])

        base_p = self._sample_proposals()[0]
        bad_variants = [
            {"to_value": 123},
            {"designator": 123},
            {"field_name": 123},
            {"designator": " R5 "},
            {"designator": "R5\x00"},
            {"field_name": " Value "},
            {"field_name": "Value\n"},
            {"field_name": "__proto__"},
            {"field_name": "prototype"},
            {"field_name": "constructor"},
        ]
        for kw in bad_variants:
            cand = dataclasses.replace(base_p, **kw)
            with self.assertRaises(ConfirmationGateError, msg=f"must reject {kw}"):
                validate_confirmed_proposals([cand], [cand.assertion_id], "alice")

        # 批次 AS：孤立代理目标值/非 Proposal 列表/非 str assertion_id 混合排序均安全拒绝且不抛裸 TypeError
        with self.assertRaises(ConfirmationGateError):
            validate_confirmed_proposals(
                [dataclasses.replace(base_p, to_value="X" + chr(0xD800))], ["B1-3"], "alice"
            )
        with self.assertRaises(ConfirmationGateError):
            validate_confirmed_proposals(None, ["B1-3"], "alice")  # type: ignore[arg-type]
        with self.assertRaises(ConfirmationGateError):
            validate_confirmed_proposals(["not-proposal"], ["B1-3"], "alice")  # type: ignore[list-item]
        _odd_p = dataclasses.replace(base_p, assertion_id=123)  # type: ignore[arg-type]
        with self.assertRaises(ConfirmationGateError) as _cm_odd:
            validate_confirmed_proposals([_odd_p, base_p], ["NO-SUCH"], "alice")
        str(_cm_odd.exception).encode("utf-8")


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

        # 批次 AS：同一断言多器件提案在原理图只命中部分器件时，脚本必须报告 missing 而非误判全部完成。
        # 结构断言 + 若本机有 node 则用 mock eda 真实执行生成的 JS 验证跨语言行为（纯离线，无外呼）。
        import dataclasses as _dc_as
        import shutil as _shutil_as
        import subprocess as _sub_as

        _p1_as = Proposal(
            assertion_id="B1-5", kind="component_value", description="R1", source="intent",
            level=LEVEL_MECHANICAL, designator="R1", field_name="Value", from_value="100Ω", to_value="220Ω",
        )
        _p2_as = Proposal(
            assertion_id="B1-5", kind="component_value", description="R2", source="intent",
            level=LEVEL_MECHANICAL, designator="R2", field_name="Value", from_value="100Ω", to_value="220Ω",
        )
        _script_as = build_source_api_patch_script([_p1_as, _p2_as])
        self.assertIn("doneRefs.has(item)", _script_as)
        self.assertNotIn("!doneIds.has(item.assertion_id)", _script_as)
        _bad_s_as = build_source_api_patch_script([_dc_as.replace(_p1_as, from_value="bad" + chr(0xD800))])
        self.assertNotIn(chr(0xD800), _bad_s_as)
        _bad_s_as.encode("utf-8")

        _node_as = _shutil_as.which("node")
        if _node_as:
            _js_lines_as = [
                "const fs = require('fs');",
                "const scriptText = fs.readFileSync(process.argv[2], 'utf8');",
                "function makeEda(compsList) {",
                "  const comps = compsList.map((c) => {",
                "    let props = { Value: c.value };",
                "    const ref = {",
                "      getState_Designator: () => c.des,",
                "      getState_PrimitiveId: () => c.id,",
                "      getState_OtherProperty: () => Object.assign({}, props),",
                "    };",
                "    return { id: c.id, ref: ref, setProps: (np) => { props = np; } };",
                "  });",
                "  const byId = {};",
                "  comps.forEach((c) => { byId[c.id] = c; });",
                "  return {",
                "    dmt_Project: {",
                "      waitForReady: async () => true,",
                "      getCurrentProjectInfo: async () => ({ uuid: 'proj-1' }),",
                "    },",
                "    sch_SourceDocument: { waitForPersistReady: async () => ({ ok: true }) },",
                "    dmt_Schematic: { getAllSchematicsInfo: async () => [{ page: [{ uuid: 'pg1', name: 'P1' }] }] },",
                "    dmt_EditorControl: {",
                "      openDocument: async () => 'tab1',",
                "      waitForDocumentReady: async () => true,",
                "    },",
                "    sch_Document: {",
                "      waitForAllDocsConsistent: async () => ({ ok: true }),",
                "      save: async () => true,",
                "    },",
                "    sch_PrimitiveComponent: {",
                "      getAll: async () => comps.map((c) => c.ref),",
                "      modify: async (id, opts) => {",
                "        const entry = byId[id];",
                "        if (entry && opts && opts.otherProperty) entry.setProps(opts.otherProperty);",
                "      },",
                "      get: async (id) => byId[id].ref,",
                "    },",
                "    sch_ManufactureData: {",
                "      getNetlistFile: async () => ({ arrayBuffer: async () => new Uint8Array([123, 125]).buffer }),",
                "    },",
                "  };",
                "}",
                "(async () => {",
                "  const fn = new Function('eda', ['return (async () => {', scriptText, '})();'].join(String.fromCharCode(10)));",
                "  const allFound = await fn(makeEda([{ id: 'c1', des: 'R1', value: '100Ω' }, { id: 'c2', des: 'R2', value: '100Ω' }]));",
                "  const partial = await fn(makeEda([{ id: 'c1', des: 'R1', value: '100Ω' }]));",
                "  const summary = {",
                "    allFound: { missing: allFound.missing, errors: allFound.errors, verified: allFound.verified },",
                "    partial: { missing: partial.missing, errors: partial.errors },",
                "  };",
                "  process.stdout.write(JSON.stringify(summary));",
                "})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });",
            ]
            with tempfile.TemporaryDirectory() as _td_as:
                _script_file = Path(_td_as) / "patch.js"
                _runner_file = Path(_td_as) / "run_patch.js"
                _script_file.write_text(_script_as, encoding="utf-8")
                _runner_file.write_text("\n".join(_js_lines_as), encoding="utf-8")
                _proc_as = _sub_as.run(
                    [_node_as, str(_runner_file), str(_script_file)],
                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
            self.assertEqual(_proc_as.returncode, 0, _proc_as.stderr)
            _out_as = json.loads(_proc_as.stdout)
            self.assertEqual(_out_as["allFound"]["missing"], [])
            self.assertEqual(_out_as["allFound"]["errors"], [])
            self.assertEqual(len(_out_as["allFound"]["verified"]), 2)
            self.assertEqual(_out_as["partial"]["missing"], ["B1-5"])
            self.assertEqual(_out_as["partial"]["errors"], [])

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

        real_walk = os.walk

        def reversed_walk(top):
            for root, dirs, files in real_walk(top):
                dirs.reverse()
                files.reverse()
                yield root, dirs, files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "case"
            (root / "sub_b" / "deep").mkdir(parents=True)
            (root / "sub_a").mkdir()
            (root / "sub_b" / "f1.txt").write_text("b1", encoding="utf-8")
            (root / "sub_b" / "deep" / "f2.txt").write_text("d2", encoding="utf-8")
            (root / "sub_a" / "f0.txt").write_text("a0", encoding="utf-8")
            (root / "z.txt").write_text("z", encoding="utf-8")
            (root / "a.txt").write_text("a", encoding="utf-8")
            fp_normal = _case_fingerprint(str(root))
            with mock.patch("assertboard.repair_source.os.walk", side_effect=reversed_walk):
                fp_reversed = _case_fingerprint(str(root))
            self.assertEqual(fp_normal, fp_reversed)
            (root / "sub_b" / "deep" / "f2.txt").write_text("d2-changed", encoding="utf-8")
            self.assertNotEqual(fp_normal, _case_fingerprint(str(root)))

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

            blocked_responses = [
                ({"ok": True, "value": {"connected": False}}, ""),
                ({"ok": True, "value": {"sessionId": "sid-b"}}, ""),
                (
                    {
                        "ok": True,
                        "value": {
                            "ready": True,
                            "verified": [],
                            "missing": ["M-1"],
                            "errors": [],
                            "consistentAfter": {"ok": True},
                            "persistAfter": {"ok": True},
                        },
                    },
                    "",
                ),
                ({"ok": True}, ""),
            ]
            res_b = apply_confirmed_via_source_api(
                str(case),
                str(root / "work-blocked"),
                confirm_ids=["M-1"],
                confirmed_by="reviewer-li",
                execute_live=True,
                runner=lambda cmd, timeout=180: blocked_responses.pop(0),
                format_validator=lambda _p: {"status": "passed", "files": []},
                runtime_refresher=mock.Mock(
                    side_effect=AssertionError("blocked 时不应调用 runtime_refresher")
                ),
            )
            self.assertEqual(res_b["status"], "blocked")
            self.assertEqual(res_b["exit_code"], 2)
            self.assertIn("runtime_refresh", res_b)
            self.assertIsNone(res_b["runtime_refresh"])
            self.assertIs(res_b["source_immutable"], True)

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

        # 网表落盘失败关闭与副本边界
        with tempfile.TemporaryDirectory() as tmp2:
            root2 = Path(tmp2)
            copy2 = root2 / "copy"
            nl_dir = copy2 / "export"
            nl_dir.mkdir(parents=True, exist_ok=True)
            (copy2 / "demo.eprj3").write_text("{}", encoding="utf-8")
            nl_file = nl_dir / "mini-netlist.net"
            nl_file.write_text('{"old": true}', encoding="utf-8")

            base_value = {
                "ready": True,
                "modified": [{"assertion_id": "M-1", "designator": "R1"}],
                "verified": ["M-1"],
                "missing": [],
                "savedPages": [{"page": "P1", "saved": True}],
                "consistentAfter": {"ok": True},
                "persistAfter": {"ok": True},
                "errors": [],
            }
            seq = [0]

            def run_patch_nl(value):
                seq[0] += 1
                resps = [
                    ({"ok": True, "value": {}}, ""),
                    ({"ok": True, "value": {"sessionId": "sid-nl"}}, ""),
                    ({"ok": True, "value": value}, ""),
                    ({"ok": True}, ""),
                ]
                with mock.patch(
                    "assertboard.repair_source.rt.cli_path", return_value="fake-cli"
                ):
                    return _execute_live_source_patch(
                        copy2,
                        root2 / "script.js",
                        root2 / f"steps-nl-{seq[0]}",
                        runner=lambda cmd, timeout=180: resps.pop(0),
                    )

            ok1, reason1, _ = run_patch_nl({**base_value, "netlistText": '{"new": 1}'})
            self.assertTrue(ok1, reason1)
            self.assertEqual(nl_file.read_text(encoding="utf-8"), '{"new": 1}')

            for bad_nt in (None, "", "   "):
                val = dict(base_value)
                if bad_nt is not None:
                    val["netlistText"] = bad_nt
                ok2, reason2, _ = run_patch_nl(val)
                self.assertFalse(ok2)
                self.assertIn("netlistText 为空", reason2)
                self.assertEqual(nl_file.read_text(encoding="utf-8"), '{"new": 1}')

            outside_dir = root2 / "outside"
            outside_dir.mkdir(exist_ok=True)
            outside_nl = outside_dir / "escape-netlist.net"
            outside_nl.write_text("OUTSIDE_SENTINEL", encoding="utf-8")
            with mock.patch(
                "assertboard.repair_source._netlist_path", return_value=str(outside_nl)
            ):
                ok3, reason3, _ = run_patch_nl({**base_value, "netlistText": "HACK"})
            self.assertFalse(ok3)
            self.assertIn("逃逸副本目录", reason3)
            self.assertEqual(outside_nl.read_text(encoding="utf-8"), "OUTSIDE_SENTINEL")
            self.assertEqual(nl_file.read_text(encoding="utf-8"), '{"new": 1}')

            with mock.patch(
                "assertboard.repair_source._write_text_atomic",
                side_effect=OSError("disk full"),
            ):
                ok4, reason4, _ = run_patch_nl({**base_value, "netlistText": '{"new": 2}'})
            self.assertFalse(ok4)
            self.assertIn("修复后网表写入副本失败", reason4)
            self.assertIn("OSError", reason4)
            self.assertEqual(nl_file.read_text(encoding="utf-8"), '{"new": 1}')
            self.assertTrue((root2 / f"steps-nl-{seq[0]}" / "04-session_close.json").exists())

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

        import contextlib
        import io

        case_fp_before = _case_fingerprint(CASE1)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            for argv, needle in (
                (["repair", CASE1, "--json", str(Path(CASE1) / "_no.json")], "不得位于案例目录内"),
                (["repair", CASE1, "--md", str(Path(CASE1) / "_no.md")], "不得位于案例目录内"),
                (
                    [
                        "repair", CASE1, "--apply-confirmed",
                        "--confirm-proposal", "B1-3", "--confirmed-by", "alice",
                        "--json", str(Path(CASE1) / "_no_c.json"),
                    ],
                    "不得位于案例目录内",
                ),
                (
                    [
                        "repair", CASE1, "--json", str(tmp_p / "same.out"),
                        "--md", str(tmp_p / "same.out"),
                    ],
                    "指向同一文件",
                ),
            ):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = main(argv)
                self.assertEqual(rc, 2, argv)
                self.assertIn(needle, err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())
            self.assertFalse((Path(CASE1) / "_no.json").exists())
            self.assertFalse((Path(CASE1) / "_no.md").exists())
            self.assertFalse((Path(CASE1) / "_no_c.json").exists())
            self.assertFalse((tmp_p / "same.out").exists())
            self.assertEqual(_case_fingerprint(CASE1), case_fp_before)

            custom_a = tmp_p / "custom-assertions.json"
            custom_a.write_text("SENTINEL_NOT_JSON", encoding="utf-8")
            err2 = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
                rc_a = main(["repair", CASE1, "--assertions", str(custom_a), "--json", str(custom_a)])
            self.assertEqual(rc_a, 2)
            self.assertIn("不得覆盖输入文件 --assertions", err2.getvalue())
            self.assertEqual(custom_a.read_text(encoding="utf-8"), "SENTINEL_NOT_JSON")

            with mock.patch("assertboard.cli._write_text_atomic", side_effect=OSError("disk full")):
                err3 = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err3):
                    rc_w1 = main(["repair", CASE1, "--quiet", "--json", str(tmp_p / "w1.json")])
            self.assertEqual(rc_w1, 2)
            self.assertIn("修复报告写入失败", err3.getvalue())

            fake_res = {
                "case": "c",
                "status": "passed",
                "exit_code": 0,
                "reason": "ok",
                "execution_mode": "script_and_copy_regression",
                "confirmation": {"confirmed_by": "alice"},
                "applied": [],
            }
            with (
                mock.patch(
                    "assertboard.repair_source.apply_confirmed_via_source_api",
                    return_value=fake_res,
                ),
                mock.patch("assertboard.cli._write_text_atomic", side_effect=OSError("disk full")),
            ):
                err4 = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err4):
                    rc_w2 = main(
                        [
                            "repair", CASE1, "--apply-confirmed",
                            "--confirm-proposal", "B1-3", "--confirmed-by", "alice",
                            "--quiet", "--json", str(tmp_p / "w2.json"),
                        ]
                    )
            self.assertEqual(rc_w2, 2)
            self.assertIn("修复结果 JSON 写入失败", err4.getvalue())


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

    def test_repair_source_and_quality_reject_bytes_pathlike_and_blank(self):
        from assertboard import quality
        from assertboard.repair_source import apply_confirmed_via_source_api

        class _BytesPath:
            def __fspath__(self):
                return b"path"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath(), "   ", b"path"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    apply_confirmed_via_source_api(bad, "work", confirm_ids=["A"], confirmed_by="u")  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    apply_confirmed_via_source_api("case", bad, confirm_ids=["A"], confirmed_by="u")  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    quality._load_assertion_set(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    quality._prepare_assertion_file("a.json", bad, "run")  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    quality.evaluate_set("s", bad, "case", {})  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    quality.run_quality(bad, "work", {"s": "a.json"})  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    quality.run_quality("case", bad, {"s": "a.json"})  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
