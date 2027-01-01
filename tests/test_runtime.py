"""运行时取证（`lceda-pro` CLI）与 6 类运行时断言的测试。

为什么不依赖真实 CLI
--------------------
断言判定的正确性取决于「证据结构 → 结论」的映射，与 CLI 是否可用无关。
因此这里全部注入伪造证据，覆盖每一条**必须降级**的边界：

- 证据不可用（CLI 缺失 / 工程树未就绪）→ UNVERIFIABLE，绝不能 PASS；
- 官方接口明确「不得视为通过」的情形（`INCOMPLETE_RESULT`、`failedItems>0`、
  `uncheckedComponents` 非空、屏障 `ok=false`）→ UNVERIFIABLE；
- 门禁与详细结果矛盾 → UNVERIFIABLE（不是 FAIL）；
- 归档证据与当前工程哈希不一致 → 不可用（不得用过期证据判定）。

真实 CLI 的端到端能力由 `tools/verify_runtime_capability.py` 验证，不进单元测试。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence import runtime as rt  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402

RUNTIME_KINDS = [
    "sch_erc_clean",
    "sch_component_no_overlap",
    "pcb_drc_gate",
    "pcb_drc_detailed_clean",
    "pcb_stackup",
    "lcsc_reselection",
]


class TestCollectionBarriers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        (self.project / "Test.eprj3").write_text("{}", encoding="utf-8")
        cli = mock.patch.object(rt, "cli_available", return_value=True)
        cli.start()
        self.addCleanup(cli.stop)
        self.doctor = {"ok": True, "value": {"connected": False, "versionMatch": None}}
        self.opened = {"ok": True, "value": {"sessionId": "test-session"}}
        self.closed = {"ok": True}
        self.env = {"ready": True, "env": {"version": "4.1.126"}, "persist": {"ok": True},
                    "schematics": [{"page": [{"uuid": "P1"}, {"uuid": "P2"}]}],
                    "pcbs": [{"uuid": "B1"}]}

    def test_failed_doctor_does_not_attempt_to_open_an_editor(self):
        with mock.patch.object(rt, "_run", return_value=({"ok": False, "error": {"code": "INIT"}}, "")) as runner:
            evidence = rt.collect(str(self.project))
        self.assertFalse(evidence.available)
        self.assertIn("INIT", evidence.reason)
        self.assertEqual([step.name for step in evidence.steps], ["doctor"])
        runner.assert_called_once_with([rt.cli_path(), "doctor"], timeout=45)

    def test_copy_failure_returns_unavailable_and_cleans_temp(self):
        with mock.patch.object(rt, "_run", return_value=(self.doctor, "")), mock.patch.object(
            rt.shutil, "copytree", side_effect=OSError("disk full")
        ):
            evidence = rt.collect(str(self.project), with_production=False)
        self.assertFalse(evidence.available)
        self.assertIn("复制工程副本失败", evidence.reason)
        self.assertIn("disk full", evidence.reason)
        self.assertFalse(next(step for step in evidence.steps if step.name == "copy").ok)

    def test_persist_failure_blocks_capture_and_closes_session(self):
        self.env["persist"] = {"ok": False, "error": {"code": "PERSIST_TIMEOUT"}}
        commands = [(self.doctor, ""), (self.opened, ""), (self.closed, "")]
        with mock.patch.object(rt, "_run", side_effect=commands) as runner, \
             mock.patch.object(rt, "_invoke", return_value=(self.env, "")) as invoke:
            evidence = rt.collect(str(self.project))
        self.assertFalse(evidence.available)
        self.assertIn("PERSIST_TIMEOUT", evidence.reason)
        self.assertFalse(next(step for step in evidence.steps if step.name == "wait_persist").ok)
        self.assertTrue(next(step for step in evidence.steps if step.name == "session_close").ok)
        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(invoke.call_args.args[-1], "env")
        self.assertIn("--destroy", runner.call_args.args[0])

    def test_failed_page_sync_blocks_drc_and_netlist_even_if_another_page_passed(self):
        sch = {"pages": [{"uuid": "P1", "ready": True, "wait": {"ok": True}},
                         {"uuid": "P2", "ready": True, "wait": {"ok": False, "timeout": True}}]}
        pcb = {"pcbs": [{"uuid": "B1", "ready": True}]}
        commands = [(self.doctor, ""), (self.opened, ""), (self.closed, "")]
        with mock.patch.object(rt, "_run", side_effect=commands), \
             mock.patch.object(rt, "_invoke", side_effect=[(self.env, ""), (sch, ""), (pcb, "")]) as invoke:
            evidence = rt.collect(str(self.project))
        self.assertTrue(evidence.available)
        self.assertEqual([c.args[-1] for c in invoke.call_args_list], ["env", "sch", "pcb"])
        self.assertIn("const schematicSynced = false;", invoke.call_args.args[1])
        self.assertIn("一致性屏障", evidence.production["errors"]["__probe__"])
        self.assertFalse(next(step for step in evidence.steps if step.name == "wait_schematic").ok)
        # _schematics_synced 必须与运行时断言同一严格布尔口径，且拒绝非列表容器
        self.assertFalse(rt._schematics_synced(
            [{"uuid": "P1"}], {"pages": [{"uuid": "P1", "ready": True, "wait": {"ok": True}}]}
        ))
        self.assertFalse(rt._schematics_synced(
            [{"uuid": "P1"}],
            {"pages": [{"uuid": "P1", "ready": True, "wait": {"ok": True, "timeout": "false"}}]},
        ))
        self.assertFalse(rt._schematics_synced([{"uuid": "P1"}], {"pages": "oops"}))
        # probe_env 的 schematics / pcbs 含非对象条目或非数组时必须整体不可用，不得静默跳过
        for bad_field in ({"schematics": "oops"}, {"pcbs": "oops"}, {"schematics": ["bad"]}, {"pcbs": [123]}):
            bad_env = json.loads(json.dumps(self.env))
            bad_env.update(bad_field)
            with mock.patch.object(rt, "_run", side_effect=[(self.doctor, ""), (self.opened, ""), (self.closed, "")]), \
                 mock.patch.object(rt, "_invoke", side_effect=[(bad_env, "")]):
                ev_bad = rt.collect(str(self.project))
            self.assertFalse(ev_bad.available, bad_field)
            self.assertIn("列表", ev_bad.reason)
        # 生产探针 errors 非对象、uniqueLcsc 字符串、detail_prefixes 字符串都不得崩溃或拆成单字符
        clean_sch = {"pages": [{"uuid": "P1", "ready": True, "wait": {"ok": True, "timeout": False}}]}
        env_one = json.loads(json.dumps(self.env))
        env_one["schematics"] = [{"name": "S1", "page": [{"uuid": "P1"}]}]
        bad_prod = {"errors": "boom"}
        with mock.patch.object(rt, "_run", side_effect=[(self.doctor, ""), (self.opened, ""), (self.closed, "")]), \
             mock.patch.object(rt, "_invoke", side_effect=[(env_one, ""), (clean_sch, ""), ({"pcbs": []}, ""), (bad_prod, "")]):
            ev_bad_err = rt.collect(str(self.project), detail_prefixes="LED")
        self.assertTrue(ev_bad_err.available)
        self.assertIn("__probe__", ev_bad_err.production["errors"])
        self.assertFalse(next(s for s in ev_bad_err.steps if s.name == "probe_production").ok)

        str_lcsc_prod = {
            "errors": {},
            "sch": {"summary": {"components": 2, "uniqueLcsc": "C123"}},
            "pcb": {"summary": {"components": 2}},
            "diff": {}, "files": {},
        }
        inv_seen: list = []

        def _fake_invoke(session_id, code, workdir, name, **kw):
            inv_seen.append((name, code))
            mapping = {
                "env": env_one,
                "sch": clean_sch,
                "pcb": {"pcbs": []},
                "production": str_lcsc_prod,
            }
            return mapping[name], ""

        with mock.patch.object(rt, "_run", side_effect=[(self.doctor, ""), (self.opened, ""), (self.closed, "")]), \
             mock.patch.object(rt, "_invoke", side_effect=_fake_invoke):
            ev_str_lcsc = rt.collect(str(self.project), detail_prefixes="LED")
        self.assertTrue(ev_str_lcsc.available)
        called_names = [n for n, _ in inv_seen]
        self.assertNotIn("library", called_names, "uniqueLcsc 为字符串时不得按单字符查询库")
        prod_codes = [c for n, c in inv_seen if n == "production"]
        self.assertEqual(len(prod_codes), 1)
        self.assertIn('const detailPrefixes = ["LED"];', prod_codes[0])

    def test_failed_session_close_cannot_yield_available_evidence(self):
        self.env["schematics"] = []
        commands = [(self.doctor, ""), (self.opened, ""), (None, "关闭超时")]
        outputs = [(self.env, ""), ({"pages": []}, ""), ({"pcbs": []}, "")]
        with mock.patch.object(rt, "_run", side_effect=commands), mock.patch.object(rt, "_invoke", side_effect=outputs):
            evidence = rt.collect(str(self.project), with_production=False)
        self.assertFalse(evidence.available)
        self.assertEqual(evidence.reason, "关闭超时")

    def test_bridge_shutdown_retries_once_and_keeps_both_audit_trails(self):
        first = rt.unavailable("invoke 返回 SERVER_SHUTTING_DOWN", [rt.RuntimeStep("probe_pcb", False)])
        second = rt.RuntimeEvidence(available=True, steps=[rt.RuntimeStep("session_close", True)])
        with mock.patch.object(rt, "_collect_once", side_effect=[first, second]) as capture:
            evidence = rt.collect(str(self.project))
        self.assertEqual(capture.call_count, 2)
        self.assertTrue(evidence.available)
        self.assertEqual([step.name for step in evidence.steps], ["probe_pcb", "retry_runtime", "session_close"])
        # to_dict / unavailable 对非 list steps 与混入的非 RuntimeStep 项稳健容错
        ev_mix = rt.RuntimeEvidence(
            available=True,
            steps=[rt.RuntimeStep("s1", True, "ok"), "bad", None, {"name": "dict"}],  # type: ignore[list-item]
        )
        d_mix = ev_mix.to_dict()
        self.assertEqual(len(d_mix["steps"]), 1)
        self.assertEqual(d_mix["steps"][0]["name"], "s1")
        json.dumps(d_mix, ensure_ascii=False).encode("utf-8")
        ev_mix.steps = "not-a-list"  # type: ignore[assignment]
        self.assertEqual(ev_mix.to_dict()["steps"], [])
        self.assertEqual(ev_mix.provenance()["steps_total"], 0)
        ev_u = rt.unavailable("不可用原因", steps="bad-steps")  # type: ignore[arg-type]
        self.assertFalse(ev_u.available)
        self.assertEqual(ev_u.steps, [])
        ev_u2 = rt.unavailable("不可用", steps=[rt.RuntimeStep("a", False), None])  # type: ignore[list-item]
        self.assertEqual(len(ev_u2.steps), 1)
        # RuntimeStep 代理字符清洗（正常 str 不变）
        step_s = rt.RuntimeStep("s" + chr(0xD800), True, "d" + chr(0xD800), audit_file="a" + chr(0xD800))
        d_s = step_s.to_dict()
        json.dumps(d_s, ensure_ascii=False).encode("utf-8")
        self.assertNotIn(chr(0xD800), d_s["name"])
        self.assertNotIn(chr(0xD800), d_s["detail"])
        self.assertEqual(d_s["audit_file"], "a?")

    def test_audit_dir_persists_per_step_raw_json_and_round_trips(self):
        audit_dir = self.project.parent / "step-logs"
        sch = {"pages": [{"uuid": "P1", "ready": True, "wait": {"ok": True, "timeout": False}},
                         {"uuid": "P2", "ready": True, "wait": {"ok": True, "timeout": False}}]}
        pcb_out = {"pcbs": [{"uuid": "B1", "ready": True}]}
        prod_out = {"sch": {"summary": {"components": 1, "uniqueLcsc": ["C22775"]}},
                    "pcb": {"summary": {"components": 1}}, "diff": {"onlyInPcb": [], "pinDiffCount": 0}, "files": {}}
        lib_out = {"systemLib": "SYS", "devices": {"C22775": {}}, "errors": {}}
        raw_calls = [
            (self.doctor, ""),
            (self.opened, ""),
            ({"ok": True, "value": self.env}, ""),
            ({"ok": True, "value": sch}, ""),
            ({"ok": True, "value": pcb_out}, ""),
            ({"ok": True, "value": prod_out}, ""),
            ({"ok": True, "value": lib_out}, ""),
            (self.closed, ""),
        ]
        with mock.patch.object(rt, "_run", side_effect=raw_calls):
            evidence = rt.collect(str(self.project), audit_dir=str(audit_dir))
        self.assertTrue(evidence.available)
        files = sorted(p.name for p in audit_dir.glob("*.json"))
        self.assertEqual(
            files,
            [
                "01-doctor.json",
                "02-open.json",
                "03-probe_env.json",
                "04-probe_sch.json",
                "05-probe_pcb.json",
                "06-probe_production.json",
                "07-probe_library.json",
                "08-session_close.json",
            ],
        )
        env_log = json.loads((audit_dir / "03-probe_env.json").read_text(encoding="utf-8"))
        self.assertTrue(env_log["ok"])
        self.assertEqual(env_log["step"], "probe_env")
        self.assertEqual(env_log["payload"]["value"]["env"]["version"], "4.1.126")
        restored = rt.RuntimeEvidence.from_dict(evidence.to_dict())
        self.assertEqual(next(s for s in restored.steps if s.name == "doctor").audit_file, "01-doctor.json")
        self.assertEqual(next(s for s in restored.steps if s.name == "session_close").audit_file, "08-session_close.json")

    def test_audit_dir_persists_failure_and_retry_without_overwriting(self):
        audit_dir = self.project.parent / "retry-logs"
        shutdown = {"ok": False, "error": {"code": "SERVER_SHUTTING_DOWN", "message": "bye"}}
        self.env["schematics"] = []
        raw_calls = [
            # attempt 1: open succeeds, probe_env hits SERVER_SHUTTING_DOWN, session_close runs
            (self.doctor, ""),
            (self.opened, ""),
            (shutdown, ""),
            (self.closed, ""),
            # attempt 2: succeeds cleanly
            (self.doctor, ""),
            (self.opened, ""),
            ({"ok": True, "value": self.env}, ""),
            ({"ok": True, "value": {"pages": []}}, ""),
            ({"ok": True, "value": {"pcbs": []}}, ""),
            (self.closed, ""),
        ]
        with mock.patch.object(rt, "_run", side_effect=raw_calls):
            evidence = rt.collect(str(self.project), with_production=False, audit_dir=str(audit_dir))
        self.assertTrue(evidence.available)
        files = sorted(p.name for p in audit_dir.glob("*.json"))
        self.assertIn("03-probe_env.json", files)
        self.assertIn("attempt2-03-probe_env.json", files)
        first_fail = json.loads((audit_dir / "03-probe_env.json").read_text(encoding="utf-8"))
        self.assertFalse(first_fail["ok"])
        self.assertEqual(first_fail["payload"]["error"]["code"], "SERVER_SHUTTING_DOWN")
        second_ok = json.loads((audit_dir / "attempt2-03-probe_env.json").read_text(encoding="utf-8"))
        self.assertTrue(second_ok["ok"])


class TestExternalAssertionFile(unittest.TestCase):
    def test_runtime_archive_is_resolved_from_the_case(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        case = os.path.join(root, "cases", "breath-led")
        with open(os.path.join(case, "assertions.json"), encoding="utf-8") as source:
            data = json.load(source)
        data["assertions"] = [item for item in data["assertions"] if item["id"] in {"B1-10", "B1-27"}]
        for key in ("netlist", "export_dir", "pcb", "sch_dir"):
            # Absolute evidence paths isolate the runtime archive lookup from file resolution.
            data["project"][key] = os.path.join(root, data["project"][key])
        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, {"ASSERTBOARD_RUNTIME": "archived"}):
            path = os.path.join(temp, "assertions.json")
            with open(path, "w", encoding="utf-8") as output:
                json.dump(data, output)
            results = {item.assertion_id: item.verdict for item in run_case(case, path).results}
        # B1-27 自 2026-12-16 起：6 个器件两侧均无 Value → 未能全部比对 → UNVERIFIABLE
        self.assertEqual(results, {"B1-10": Verdict.FAIL, "B1-27": Verdict.UNVERIFIABLE})


# --------------------------------------------------------------------------
# 构造器
# --------------------------------------------------------------------------


def assertion(kind: str, params: dict | None = None) -> Assertion:
    return Assertion.from_dict(
        {"id": "T-RT", "kind": kind, "description": "测试", "params": params or {}}
    )


def reason_of(r) -> str:
    """UNVERIFIABLE / ERROR 的原因按引擎约定写在 note 里。"""
    return r.note or r.evidence


def netlist_data(components: list[dict]) -> dict:
    """按 JLCEDA 网表结构造最小网表。"""
    data: dict = {"version": "5", "projectId": "test", "components": {}}
    for i, c in enumerate(components):
        props = {
            "Designator": c["designator"],
            "Value": c.get("value", ""),
            "Supplier Part": c.get("lcsc", ""),
            "Supplier Footprint": c.get("footprint", ""),
            "Manufacturer Part": c.get("mpn", ""),
        }
        data["components"][f"gge{i}"] = {"props": props, "pinInfoMap": {}}
    return data


def make_ctx(components: list[dict] | None = None, evidence=None) -> Context:
    tmp = tempfile.mkdtemp(prefix="assertboard-rt-")
    path = os.path.join(tmp, "net.net")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(netlist_data(components or []), f, ensure_ascii=False)
    ctx = Context(case_dir=tmp, netlist_path=path, export_dir=tmp)
    if evidence is not None:
        ctx._runtime = evidence
        ctx._runtime_loaded = True
    return ctx


def evidence(sch_pages=None, pcbs=None, library=None, available=True, reason="") -> rt.RuntimeEvidence:
    return rt.RuntimeEvidence(
        available=available,
        reason=reason,
        source="fresh",
        cli="lceda-pro",
        cli_version="4.1.126",
        session_id="s-1",
        project_dir="x",
        project_sha256="hash",
        collected_at="2026-12-05T00:00:00",
        sch={"pages": sch_pages or []},
        pcb={"pcbs": pcbs or []},
        library=library or {"systemLib": "L", "devices": {}, "errors": {}},
    )


def page(
    name="P1",
    ready=True,
    wait=None,
    erc_gate=False,
    erc_detail=None,
    overlaps=None,
) -> dict:
    return {
        "uuid": f"u-{name}",
        "name": name,
        "schematic": "Schematic1",
        "ready": ready,
        "wait": {"ok": True, "timeout": False} if wait is None else wait,
        "ercGate": erc_gate,
        "ercDetail": [] if erc_detail is None else erc_detail,
        "overlaps": (
            {"checkedCount": 3, "overlaps": [], "uncheckedComponents": []}
            if overlaps is None
            else overlaps
        ),
    }


def pcb(
    name="PCB1",
    ready=True,
    gate=True,
    tree=None,
    detailed=None,
    copper=2,
    stackup=None,
    dfm=None,
) -> dict:
    return {
        "uuid": f"u-{name}",
        "name": name,
        "ready": ready,
        "drcGate": gate,
        "drcTree": [] if tree is None else tree,
        "checkDetailed": (
            {
                "state": "passed",
                "totalCount": 0,
                "failedItems": 0,
                "violations": [],
                "checkedAt": 1,
                "groups": [{"name": "Clearance Error", "count": 0}],
            }
            if detailed is None
            else detailed
        ),
        "copperLayerCount": copper,
        "stackup": (
            {
                # zIndex 自顶向下递增（实测：TOP=1000 / SUBSTRATE=1001 / BOTTOM=9000）
                "layers": [
                    {"layerType": "TOP", "kind": "copper", "zIndex": 1000},
                    {"layerType": "SUBSTRATE", "kind": "dielectric", "zIndex": 1001},
                    {"layerType": "BOTTOM", "kind": "copper", "zIndex": 9000},
                ],
                "totalThickness": 62.994,
                "unit": "mil",
            }
            if stackup is None
            else stackup
        ),
        "dfm": {"available": False, "reason": "NOT_PRIVATE"} if dfm is None else dfm,
    }


def lib_device(value="", footprint="", mpn="") -> dict:
    return {
        "otherProperty": {
            "Value": value,
            "Supplier Footprint": footprint,
            "Manufacturer Part": mpn,
        }
    }


# --------------------------------------------------------------------------
# 注册与规格
# --------------------------------------------------------------------------


class TestRegistration(unittest.TestCase):
    def test_six_kinds_registered(self):
        kinds = set(available_kinds())
        for k in RUNTIME_KINDS:
            self.assertIn(k, kinds)

    def test_specs_and_param_types_cover(self):
        for k in RUNTIME_KINDS:
            self.assertIn(k, KIND_SPECS, f"{k} 缺少规格")
            self.assertIn(k, PARAM_TYPES, f"{k} 缺少参数类型约束")

    def test_spec_examples_pass_type_check(self):
        for k in RUNTIME_KINDS:
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(check_param_types(k, ex.get("params") or {}), [], k)

    def test_param_type_check_catches_wrong_types(self):
        errs = check_param_types("pcb_stackup", {"copper_layers": "4"})
        self.assertTrue(errs)
        errs = check_param_types("sch_erc_clean", {"fail_on_warning": "yes"})
        self.assertTrue(errs)


# --------------------------------------------------------------------------
# 证据不可用
# --------------------------------------------------------------------------


class TestEvidenceUnavailable(unittest.TestCase):
    def test_unavailable_evidence_never_passes(self):
        ev = evidence(available=False, reason="lceda-pro 不在 PATH 中")
        for kind in RUNTIME_KINDS:
            params = {"copper_layers": 2} if kind == "pcb_stackup" else {}
            r = evaluate(assertion(kind, params), make_ctx(evidence=ev))
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, kind)
            self.assertIn("未取得运行时证据", reason_of(r), kind)

    def test_off_mode_returns_unverifiable_without_touching_cli(self):
        old = os.environ.get("ASSERTBOARD_RUNTIME")
        os.environ["ASSERTBOARD_RUNTIME"] = "off"
        try:
            ctx = make_ctx([{"designator": "R1", "lcsc": "C1", "value": "1k"}])
            r = evaluate(assertion("sch_erc_clean"), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("ASSERTBOARD_RUNTIME=off", reason_of(r))
        finally:
            if old is None:
                os.environ.pop("ASSERTBOARD_RUNTIME", None)
            else:
                os.environ["ASSERTBOARD_RUNTIME"] = old


# --------------------------------------------------------------------------
# sch_erc_clean
# --------------------------------------------------------------------------


class TestSchErcClean(unittest.TestCase):
    def test_pass_with_warnings_listed(self):
        ev = evidence(
            sch_pages=[
                page(
                    erc_detail=[
                        {
                            "type": "warn",
                            "rule": "ATTRMATCHCODE",
                            "primitives": [{"name": "C4($1I19)"}],
                        }
                    ]
                )
            ]
        )
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("warning 1", r.evidence)
        self.assertIn("ATTRMATCHCODE", r.evidence)
        # warning 不计违反，但必须留下口径说明
        self.assertIn("fail_on_warning", r.note)

    def test_fail_on_error(self):
        ev = evidence(
            sch_pages=[
                page(
                    erc_detail=[
                        {
                            "type": "error",
                            "rule": "NETUNCONNECTED",
                            "primitives": [{"designator": "U1", "name": "3"}],
                        }
                    ]
                )
            ]
        )
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "U1")
        self.assertIn("NETUNCONNECTED", r.violations[0].actual)

    def test_fail_on_fatal_error(self):
        ev = evidence(
            sch_pages=[page(erc_detail=[{"type": "fatalError", "rule": "X", "primitives": []}])]
        )
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_fail_on_warning_when_requested(self):
        ev = evidence(
            sch_pages=[page(erc_detail=[{"type": "warn", "rule": "CHECKFLOATPIN", "primitives": []}])]
        )
        r = evaluate(assertion("sch_erc_clean", {"fail_on_warning": True}), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_unverifiable_when_barrier_unavailable(self):
        ev = evidence(sch_pages=[page(wait={"ok": False, "timeout": False})])
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("屏障不可用", reason_of(r))
        # 连 wait 字段都缺失时，不能当作屏障已通过
        pg = page()
        pg.pop("wait")
        r_missing = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=evidence(sch_pages=[pg])))
        self.assertEqual(r_missing.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺少一致性屏障", reason_of(r_missing))
        # 字符串等真值不能冒充 ok=true / timeout=false
        r_str_ok = evaluate(
            assertion("sch_erc_clean"),
            make_ctx(evidence=evidence(sch_pages=[page(wait={"ok": "true", "timeout": False})])),
        )
        self.assertEqual(r_str_ok.verdict, Verdict.UNVERIFIABLE)
        r_str_timeout = evaluate(
            assertion("sch_erc_clean"),
            make_ctx(evidence=evidence(sch_pages=[page(wait={"ok": True, "timeout": "false"})])),
        )
        self.assertEqual(r_str_timeout.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("timeout", reason_of(r_str_timeout))

    def test_unverifiable_when_barrier_timeout(self):
        ev = evidence(sch_pages=[page(wait={"ok": False, "timeout": True})])
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("超时", reason_of(r))

    def test_unverifiable_when_page_not_ready(self):
        ev = evidence(sch_pages=[page(ready=False)])
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未就绪", reason_of(r))
        # ready 必须是布尔 true；字符串等真值不能冒充就绪
        ev_truthy = evidence(sch_pages=[page(ready="yes")])
        r_truthy = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev_truthy))
        self.assertEqual(r_truthy.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未就绪", reason_of(r_truthy))

    def test_unverifiable_when_no_pages(self):
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=evidence(sch_pages=[])))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_unverifiable_when_erc_call_failed(self):
        ev = evidence(sch_pages=[page(erc_detail={"__error": "boom"})])
        r = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("boom", reason_of(r))
        # ERC 明细里的非对象条目不能被静默跳过（可能藏有无法解析的 error）
        ev_bad = evidence(sch_pages=[page(erc_detail=["bad"])])
        r_bad = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev_bad))
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        # 条目的 primitives 不是对象数组时同样不能静默跳过
        ev_pr = evidence(sch_pages=[page(erc_detail=[{"type": "error", "rule": "X", "primitives": ["bad"]}])])
        r_pr = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev_pr))
        self.assertEqual(r_pr.verdict, Verdict.UNVERIFIABLE, r_pr.note)
        # 未知或缺失的 ERC 类型不得被当作 warning 静默放行
        ev_type = evidence(sch_pages=[page(erc_detail=[{"rule": "X", "primitives": []}])])
        r_type = evaluate(assertion("sch_erc_clean"), make_ctx(evidence=ev_type))
        self.assertEqual(r_type.verdict, Verdict.UNVERIFIABLE, r_type.note)


# --------------------------------------------------------------------------
# sch_component_no_overlap
# --------------------------------------------------------------------------


class TestSchComponentNoOverlap(unittest.TestCase):
    def test_pass(self):
        ev = evidence(sch_pages=[page(overlaps={"checkedCount": 20, "overlaps": [], "uncheckedComponents": []})])
        r = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("检查器件 20 个", r.evidence)
        # checkedCount>0 但证据缺 uncheckedComponents/overlaps 字段时不得默认当作空
        for partial in (
            {"checkedCount": 20, "overlaps": []},
            {"checkedCount": 20, "uncheckedComponents": []},
        ):
            ev_missing = evidence(sch_pages=[page(overlaps=partial)])
            r_missing = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev_missing))
            self.assertEqual(r_missing.verdict, Verdict.UNVERIFIABLE, r_missing.note)

    def test_fail_pair(self):
        ev = evidence(
            sch_pages=[
                page(
                    overlaps={
                        "checkedCount": 20,
                        "uncheckedComponents": [],
                        "overlaps": [
                            {
                                "componentA": {"designator": "U3"},
                                "componentB": {"designator": "U1"},
                                "relation": "partial",
                                "intersection": {
                                    "minX": 359.5,
                                    "minY": 272.5,
                                    "maxX": 390.5,
                                    "maxY": 327.5,
                                },
                                "overlapWidth": 31,
                                "overlapHeight": 55,
                                "direction": "right",
                            }
                        ],
                    }
                )
            ]
        )
        r = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertEqual(v.designator, "U3")
        self.assertIn("U1", v.actual)
        # 必须写明这是包围盒初筛，不是 DRC 结论
        self.assertIn("视觉初筛", v.detail)

    def test_unverifiable_when_unchecked_components(self):
        ev = evidence(
            sch_pages=[
                page(
                    overlaps={
                        "checkedCount": 18,
                        "overlaps": [],
                        "uncheckedComponents": [{"designator": "U2"}],
                    }
                )
            ]
        )
        r = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未取得有效包围盒", reason_of(r))

    def test_unverifiable_when_checked_count_zero(self):
        ev = evidence(
            sch_pages=[page(overlaps={"checkedCount": 0, "overlaps": [], "uncheckedComponents": []})]
        )
        r = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有可检查的器件", reason_of(r))

    def test_unverifiable_when_call_failed(self):
        ev = evidence(sch_pages=[page(overlaps={"__error": "canvas not ready"})])
        r = evaluate(assertion("sch_component_no_overlap"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


# --------------------------------------------------------------------------
# pcb_drc_gate / pcb_drc_detailed_clean
# --------------------------------------------------------------------------


class TestPcbDrc(unittest.TestCase):
    def test_gate_pass(self):
        r = evaluate(assertion("pcb_drc_gate"), make_ctx(evidence=evidence(pcbs=[pcb()])))
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_gate_fail(self):
        ev = evidence(
            pcbs=[
                pcb(
                    gate=False,
                    detailed={
                        "state": "failed",
                        "totalCount": 2,
                        "failedItems": 0,
                        "violations": [],
                        "groups": [],
                    },
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_gate"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_gate_contradiction_is_unverifiable(self):
        # 门禁 false 但详细结果 passed 且 0 违规 → 矛盾，不得判 FAIL
        ev = evidence(pcbs=[pcb(gate=False)])
        r = evaluate(assertion("pcb_drc_gate"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("矛盾", reason_of(r))
        # 反向矛盾：门禁 true 但详细结果明确 failed / 有违规计数
        ev_rev = evidence(pcbs=[pcb(gate=True, detailed={
            "state": "failed", "totalCount": 1, "failedItems": 0, "violations": [], "groups": [],
        })])
        r_rev = evaluate(assertion("pcb_drc_gate"), make_ctx(evidence=ev_rev))
        self.assertEqual(r_rev.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("矛盾", reason_of(r_rev))

    def test_gate_non_bool_is_unverifiable(self):
        ev = evidence(pcbs=[pcb(gate="yes")])
        r = evaluate(assertion("pcb_drc_gate"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_detailed_pass_reports_groups(self):
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=evidence(pcbs=[pcb()])))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("Clearance Error=0", r.evidence)

    def test_detailed_fail_with_violation(self):
        ev = evidence(
            pcbs=[
                pcb(
                    detailed={
                        "state": "failed",
                        "totalCount": 1,
                        "failedItems": 0,
                        "violations": [
                            {
                                "ruleName": "Clearance",
                                "errorType": "Clearance Error",
                                "layerIds": [1],
                                "position": {"x": 100, "y": 200},
                                "obj1": "Track1",
                                "obj1Type": "Track",
                                "obj2": "Pad2",
                                "obj2Type": "Pad",
                                "explanation": "间距不足",
                                "globalIndex": "g1",
                            }
                        ],
                        "groups": [{"name": "Clearance Error", "count": 1}],
                    }
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("间距不足", r.violations[0].actual)
        self.assertIn("mil(100,200)", r.violations[0].detail)

    def test_detailed_incomplete_result_is_unverifiable(self):
        ev = evidence(pcbs=[pcb(detailed={"__error": "INCOMPLETE_RESULT"})])
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("INCOMPLETE_RESULT", reason_of(r))
        self.assertIn("不得视为检查通过", reason_of(r))

    def test_detailed_passed_without_any_groups_is_unverifiable(self):
        ev = evidence(
            pcbs=[
                pcb(
                    detailed={
                        "state": "passed",
                        "totalCount": 0,
                        "failedItems": 0,
                        "violations": [],
                        "groups": [],
                    }
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("不判为通过", reason_of(r))
        # 计数字段缺失/负数、分组缺 count 时必须降级，不能默认按 0 判通过
        ev_missing = evidence(pcbs=[pcb(detailed={
            "state": "passed", "failedItems": 0, "violations": [], "groups": [{"name": "G", "count": 0}],
        })])
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev_missing))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        ev_neg = evidence(pcbs=[pcb(detailed={
            "state": "passed", "totalCount": -1, "failedItems": 0, "violations": [], "groups": [{"name": "G", "count": 0}],
        })])
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev_neg))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        ev_nocount = evidence(pcbs=[pcb(detailed={
            "state": "passed", "totalCount": 0, "failedItems": 0, "violations": [], "groups": [{"name": "G"}],
        })])
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev_nocount))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        # totalCount=0 但分组计数大于 0，自相矛盾时不能判通过
        ev_contra = evidence(pcbs=[pcb(detailed={
            "state": "passed", "totalCount": 0, "failedItems": 0, "violations": [],
            "groups": [{"name": "Clearance Error", "count": 2}],
        })])
        r_contra = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev_contra))
        self.assertEqual(r_contra.verdict, Verdict.UNVERIFIABLE, r_contra.note)
        self.assertIn("自相矛盾", r_contra.note)

    def test_detailed_failed_items_is_unverifiable(self):
        ev = evidence(
            pcbs=[
                pcb(
                    detailed={
                        "state": "passed",
                        "totalCount": 0,
                        "failedItems": 3,
                        "violations": [],
                        "groups": [],
                    }
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("结果不完整", reason_of(r))

    def test_detailed_state_not_passed_without_detail_is_unverifiable(self):
        ev = evidence(
            pcbs=[
                pcb(
                    detailed={
                        "state": "notChecked",
                        "totalCount": 0,
                        "failedItems": 0,
                        "violations": [],
                        "groups": [],
                    }
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_detailed_total_without_violations_fails_for_human_check(self):
        ev = evidence(
            pcbs=[
                pcb(
                    detailed={
                        "state": "failed",
                        "totalCount": 4,
                        "failedItems": 0,
                        "violations": [],
                        "groups": [],
                    }
                )
            ]
        )
        r = evaluate(assertion("pcb_drc_detailed_clean"), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("明细缺失", r.violations[0].detail)


# --------------------------------------------------------------------------
# pcb_stackup
# --------------------------------------------------------------------------


class TestPcbStackup(unittest.TestCase):
    def test_pass(self):
        r = evaluate(
            assertion("pcb_stackup", {"copper_layers": 2, "copper_types": ["TOP", "BOTTOM"]}),
            make_ctx(evidence=evidence(pcbs=[pcb()])),
        )
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_fail_copper_count(self):
        r = evaluate(
            assertion("pcb_stackup", {"copper_layers": 4}),
            make_ctx(evidence=evidence(pcbs=[pcb(copper=2)])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("铜层数 = 2", r.violations[0].actual)

    def test_fail_copper_types(self):
        r = evaluate(
            assertion("pcb_stackup", {"copper_layers": 2, "copper_types": ["TOP", "INNER1", "BOTTOM"]}),
            make_ctx(evidence=evidence(pcbs=[pcb()])),
        )
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_error_on_bad_params(self):
        r = evaluate(assertion("pcb_stackup", {}), make_ctx(evidence=evidence(pcbs=[pcb()])))
        self.assertEqual(r.verdict, Verdict.ERROR)
        r = evaluate(
            assertion("pcb_stackup", {"copper_layers": 2, "copper_types": "TOP"}),
            make_ctx(evidence=evidence(pcbs=[pcb()])),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_unverifiable_when_copper_read_failed(self):
        ev = evidence(pcbs=[pcb(copper={"__error": "not supported"})])
        r = evaluate(
            assertion("pcb_stackup", {"copper_layers": 2}), make_ctx(evidence=ev)
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_unverifiable_when_pcb_not_ready(self):
        ev = evidence(pcbs=[pcb(ready=False)])
        r = evaluate(assertion("pcb_stackup", {"copper_layers": 2}), make_ctx(evidence=ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_no_pass_when_reported_count_and_stackup_disagree(self):
        ev = evidence(pcbs=[pcb(copper=4)])
        result = evaluate(assertion("pcb_stackup", {"copper_layers": 4}), make_ctx(evidence=ev))
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        # 叠层出现未知 kind 时不能静默跳过（可能藏着未计入的铜层）
        bad = pcb()
        bad["stackup"]["layers"].append({"kind": "mystery", "layerType": "?", "zIndex": 5000})
        result = evaluate(
            assertion("pcb_stackup", {"copper_layers": 2}), make_ctx(evidence=evidence(pcbs=[bad]))
        )
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("未知类别", result.note)

    def test_total_and_single_layer_thickness(self):
        b = pcb()
        b["stackup"]["layers"][1].update(layerId=361, thickness=59.449, layerName="Dielectric1")
        ctx = make_ctx(evidence=evidence(pcbs=[b]))
        for params, want in [
            ({"range_mm": [1.59, 1.61]}, Verdict.PASS),
            ({"range_mm": [1.50, 1.52], "layer_id": 361}, Verdict.PASS),
            ({"range_mm": [1.40, 1.50], "layer_id": 361}, Verdict.FAIL),
            ({"range_mm": [1, 2], "layer_id": 362}, Verdict.UNVERIFIABLE),
        ]:
            with self.subTest(params=params):
                result = evaluate(assertion("pcb_stackup_thickness", params), ctx)
                self.assertEqual(result.verdict, want)
                if want == Verdict.FAIL:
                    self.assertIn("Dielectric1", result.violations[0].detail)
        # 单层厚度检查遇到畸形/未知类别的分层明细时，不得忽略它们继续判定
        bad_rows = pcb()
        bad_rows["stackup"]["layers"].append("bad")
        r_bad = evaluate(
            assertion("pcb_stackup_thickness", {"range_mm": [1.5, 1.52], "layer_id": 361}),
            make_ctx(evidence=evidence(pcbs=[bad_rows])),
        )
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE)
        bad_kind = pcb()
        bad_kind["stackup"]["layers"].append({"layerId": 999, "kind": "mystery", "thickness": 0.1})
        r_kind = evaluate(
            assertion("pcb_stackup_thickness", {"range_mm": [1.5, 1.52], "layer_id": 361}),
            make_ctx(evidence=evidence(pcbs=[bad_kind])),
        )
        self.assertEqual(r_kind.verdict, Verdict.UNVERIFIABLE)
        # 总厚检查同样不能被畸形分层明细放行
        r_total_bad = evaluate(
            assertion("pcb_stackup_thickness", {"range_mm": [1.59, 1.61]}),
            make_ctx(evidence=evidence(pcbs=[bad_rows])),
        )
        self.assertEqual(r_total_bad.verdict, Verdict.UNVERIFIABLE)
        bad_err = pcb()
        bad_err["stackup"] = {"__error": "getStackup failed"}
        r_err = evaluate(
            assertion("pcb_stackup_thickness", {"range_mm": [1.59, 1.61]}),
            make_ctx(evidence=evidence(pcbs=[bad_err])),
        )
        self.assertEqual(r_err.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("getStackup failed", r_err.note)
        # 叠层铜层数与 copperLayerCount 矛盾时，总厚/单层厚度都不能继续判定
        count_bad = pcb(copper=4)
        for params in ({"range_mm": [1.59, 1.61]}, {"range_mm": [1.5, 1.52], "layer_id": 361}):
            r_count = evaluate(
                assertion("pcb_stackup_thickness", params),
                make_ctx(evidence=evidence(pcbs=[count_bad])),
            )
            self.assertEqual(r_count.verdict, Verdict.UNVERIFIABLE, r_count.note)
            self.assertIn("copperLayerCount", r_count.note)
        for bad_sch in ("oops", [1, 2], 123):
            ev_sch = evidence([page()])
            ev_sch.sch = bad_sch
            for kind in ("sch_erc_clean", "sch_component_no_overlap"):
                r_sch = evaluate(assertion(kind, {}), make_ctx(evidence=ev_sch))
                self.assertEqual(r_sch.verdict, Verdict.UNVERIFIABLE, (bad_sch, kind, r_sch.note))
                self.assertIn("sch 容器格式异常", r_sch.note)
        for bad_pcb in ("oops", [1, 2], 123):
            ev_pcb = evidence(pcbs=[pcb()])
            ev_pcb.pcb = bad_pcb
            r_pcb = evaluate(assertion("pcb_drc_gate", {}), make_ctx(evidence=ev_pcb))
            self.assertEqual(r_pcb.verdict, Verdict.UNVERIFIABLE, (bad_pcb, r_pcb.note))
            self.assertIn("pcb 容器格式异常", r_pcb.note)

    def test_bad_thickness_intent_and_unknown_unit_never_pass(self):
        bad = {"range_mm": [1, float("inf")]}
        self.assertTrue(check_param_types("pcb_stackup_thickness", bad))
        b = pcb()
        b["stackup"]["unit"] = "unknown"
        ctx = make_ctx(evidence=evidence(pcbs=[b]))
        self.assertEqual(evaluate(assertion("pcb_stackup_thickness", bad), ctx).verdict, Verdict.ERROR)
        valid = {"range_mm": [1, 2]}
        self.assertEqual(evaluate(assertion("pcb_stackup_thickness", valid), ctx).verdict, Verdict.UNVERIFIABLE)

# --------------------------------------------------------------------------
# pcb_diff_pair_skew
# --------------------------------------------------------------------------


class TestPcbDiffPairSkew(unittest.TestCase):
    def setUp(self):
        self.board = pcb()
        self.params = {"pad_pair_group": "USB", "positive_pads": ["J1:A6", "U1:33"],
                       "negative_pads": ["J1:A7", "U1:32"], "max_skew_mm": 0.1}
        self.group = {
            "name": "USB",
            "padPairs": [["J1:A6", "U1:33"], ["J1:A7", "U1:32"], ["J1:B6", "U1:33"]],
            "measurements": [
                {"padPair": ["U1:33", "J1:A6"], "minWireLength": 400},
                {"padPair": ["J1:B6", "U1:33"], "minWireLength": 499},
                {"padPair": ["J1:A7", "U1:32"], "minWireLength": 402},
            ],
        }
        self.board["padPairLengths"] = {"unit": "mil", "groups": [self.group]}

    def check(self, pcbs=None):
        ev = evidence(pcbs=[self.board] if pcbs is None else pcbs)
        return evaluate(assertion("pcb_diff_pair_skew", self.params), make_ctx(evidence=ev))

    def test_matches_explicit_pads_even_when_order_differs_and_a_branch_is_present(self):
        result = self.check()
        self.assertEqual(result.verdict, Verdict.PASS)
        self.assertIn("差值 0.0508 mm", result.evidence)
        self.params["positive_pads"] = ["J1:B6", "U1:33"]
        result = self.check()
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn("J1:B6", result.violations[0].detail)
        self.assertEqual(result.violations[0].actual, "2.4638 mm")

    def test_missing_zero_malformed_or_ambiguous_measurements_are_unverifiable(self):
        row = self.group["measurements"][0]
        for length in (0, -1, None, True, "400", float("nan")):
            with self.subTest(length=length):
                row["minWireLength"] = length
                self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        row["minWireLength"] = 400
        self.group["measurements"].append(row.copy())
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        self.group["measurements"].pop()
        self.assertEqual(self.check([self.board, self.board]).verdict, Verdict.UNVERIFIABLE)
        self.group["padPairs"].pop(0)
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        del self.board["padPairLengths"]
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)

    def test_generation_and_runtime_validate_design_parameters(self):
        self.assertEqual(check_param_types("pcb_diff_pair_skew", self.params), [])
        valid = self.params.copy()
        for change in ({"max_skew_mm": -1}, {"pad_pair_group": ""}, {"negative_pads": ["J1:A6", "U1:32"]}):
            with self.subTest(change=change):
                self.params = {**valid, **change}
                self.assertTrue(check_param_types("pcb_diff_pair_skew", self.params))
                self.assertEqual(self.check().verdict, Verdict.ERROR)


# --------------------------------------------------------------------------
# lcsc_reselection
# --------------------------------------------------------------------------


class TestLcscReselection(unittest.TestCase):
    COMPS = [
        {"designator": "R1", "lcsc": "C22775", "value": "100Ω", "footprint": "0603", "mpn": "M1"},
        {"designator": "C1", "lcsc": "C14663", "value": "100nF", "footprint": "0603", "mpn": "M2"},
    ]

    def _library(self, r1_value="100Ω"):
        return {
            "systemLib": "L",
            "devices": {
                "C22775": lib_device(value=r1_value, footprint="0603", mpn="M1"),
                "C14663": lib_device(value="100nF", footprint="0603", mpn="M2"),
            },
            "errors": {},
        }

    def test_pass_when_self_consistent(self):
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("范围 2 个器件", r.evidence)

    def test_fail_when_value_changed_without_reselection(self):
        # 修复补丁把 R1 改成 220Ω 但沿用 C22775（库内是 100Ω）→ 必须 FAIL
        comps = [dict(self.COMPS[0], value="220Ω"), self.COMPS[1]]
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertEqual(v.designator, "R1")
        self.assertIn("220Ω", v.actual)
        self.assertIn("100Ω", v.expected)
        self.assertIn("未重新选型", v.detail)

    def test_fail_when_footprint_changed_without_reselection(self):
        comps = [dict(self.COMPS[0], footprint="0402"), self.COMPS[1]]
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("Supplier Footprint", r.violations[0].expected)

    def test_unverifiable_when_library_miss(self):
        lib = self._library()
        del lib["devices"]["C22775"]
        lib["errors"]["C22775"] = "not found"
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("系统库未查到", reason_of(r))

    def test_unverifiable_when_no_supplier_part(self):
        comps = [{"designator": "R9", "lcsc": "", "value": "1k"}]
        r = evaluate(
            assertion("lcsc_reselection"), make_ctx(comps, evidence(library=self._library()))
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("无立创编号", reason_of(r))

    def test_unverifiable_when_no_comparable_field(self):
        comps = [{"designator": "J1", "lcsc": "C165948", "value": "", "footprint": "", "mpn": ""}]
        lib = {"systemLib": "L", "devices": {"C165948": lib_device()}, "errors": {}}
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有可比字段", reason_of(r))

    def test_designators_scope(self):
        ev = evidence(library=self._library())
        r = evaluate(
            assertion("lcsc_reselection", {"designators": ["C1"]}),
            make_ctx(self.COMPS, ev),
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("范围 1 个器件", r.evidence)

    def test_error_on_unknown_designator(self):
        ev = evidence(library=self._library())
        r = evaluate(
            assertion("lcsc_reselection", {"designators": ["R99"]}),
            make_ctx(self.COMPS, ev),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_error_on_unknown_field(self):
        ev = evidence(library=self._library())
        r = evaluate(
            assertion("lcsc_reselection", {"fields": ["Resistance"]}),
            make_ctx(self.COMPS, ev),
        )
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_normalization_ignores_whitespace_and_case(self):
        comps = [dict(self.COMPS[0], value=" 100Ω "), self.COMPS[1]]
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, ev))
        self.assertEqual(r.verdict, Verdict.PASS)

    # ---- 2026-12-06：PASS 项证据加细（可复核的中间事实）----
    # 起因：`--ids B1-27` 的 PASS 项抽样交叉验证暴露——只给一句摘要时，
    # 模型看到的只有「范围 N 个 / 可核对 M 个 / 字段 [...]」加空的 violations，
    # 无法复核「零差异」，只能相信引擎摘要或判不可判定。

    def test_pass_evidence_reports_verifiable_counts(self):
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("比对字段合计 6", r.evidence)
        self.assertIn("差异 0 项", r.evidence)
        self.assertIn("每器件比中字段数 3~3", r.evidence)
        # 逐器件明细按位号排序
        self.assertIn("逐器件比中字段数：C1=3、R1=3", r.evidence)

    def test_pass_evidence_reports_field_coverage(self):
        """按字段覆盖：模型要能看出「值 / 封装 / 型号」各自比中了多少器件。"""
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, ev))
        self.assertIn(
            "按字段覆盖：Value 2/2、Supplier Footprint 2/2、Manufacturer Part 2/2",
            r.evidence,
        )

    def test_one_sided_field_is_unverifiable(self):
        """仅单侧有该属性 → 无法比对 → UNVERIFIABLE（2026-12-16 起不再放行为 PASS）。

        2026-12-06 加细后证据已写明「仅单侧有该属性（无法比对）：Manufacturer Part 1 个」，
        但当时仍判 PASS；设计方于 2026-12-16 拍板：声明字段必须在两侧都比中一致才算通过。
        """
        lib = self._library()
        lib["devices"]["C22775"] = lib_device(value="100Ω", footprint="0603", mpn="")
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        # 原因里必须点明是哪个器件的哪个字段、哪一侧缺
        self.assertIn("1 个器件有字段未能比对（仅单侧有 1 项）", r.note)
        self.assertIn("R1：Manufacturer Part（仅工程侧有）", r.note)
        self.assertIn("params.fields", r.note)

    def test_both_sides_missing_field_is_unverifiable(self):
        """两侧均无该属性 → 无法比对 → UNVERIFIABLE（2026-12-16 设计方拍板，不再记作「不适用」放行）。

        真实起因：案例 1 的 D1/J1/J2/U1/U2/U3（LED / Type-C / XH2.54 / LMC555 / TP4056）
        以及案例 5 的 267 个器件，库侧与工程侧都没有 Value 属性。
        """
        comps = [{"designator": "J1", "lcsc": "C165948", "value": "", "footprint": "SMD", "mpn": "TYPE-C-31-M-12"}]
        lib = {"systemLib": "L", "devices": {"C165948": lib_device(value="", footprint="SMD", mpn="TYPE-C-31-M-12")}, "errors": {}}
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("1 个器件有字段未能比对（两侧均无 1 项）", r.note)
        self.assertIn("J1：Value（两侧均无）", r.note)
        # 显式用 params.fields 排除不存在的字段后，其余声明字段都比中 → PASS
        r2 = evaluate(
            assertion("lcsc_reselection", {"fields": ["Supplier Footprint", "Manufacturer Part"]}),
            make_ctx(comps, evidence(library=lib)),
        )
        self.assertEqual(r2.verdict, Verdict.PASS)

    def test_pass_evidence_keeps_no_raw_attribute_values(self):
        """加细的是计数事实，不得把属性原值堆进 PASS 证据（原值在违反项里）。"""
        ev = evidence(library=self._library())
        r = evaluate(assertion("lcsc_reselection"), make_ctx(self.COMPS, ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        for raw in ("100Ω", "100nF", "0603", "M1", "M2", "C22775", "C14663"):
            self.assertNotIn(raw, r.evidence)

    def test_counts_only_count_fields_comparable_on_both_sides(self):
        """库侧缺字段时该字段不计入「比中字段数」——否则计数会虚高。

        2026-12-16 起该场景整体判 UNVERIFIABLE（见 test_one_sided_field_is_unverifiable）；
        计数口径与证据措辞由 `_reselection_evidence_text` 直接锁定。
        """
        from assertboard.evaluators import _reselection_evidence_text

        ev_text = _reselection_evidence_text(
            scope_count=2,
            checkable_count=2,
            fields=["Value", "Supplier Footprint", "Manufacturer Part"],
            source="test",
            cli_version="0",
            compared_per_device=[("C1", 3), ("R1", 2)],
            diff_count=0,
            field_coverage={"Value": 2, "Supplier Footprint": 2, "Manufacturer Part": 1},
            field_not_applicable={"Value": 0, "Supplier Footprint": 0, "Manufacturer Part": 0},
            field_one_side={"Value": 0, "Supplier Footprint": 0, "Manufacturer Part": 1},
            missing_per_device={"R1": (("Manufacturer Part", "proj_only"),)},
        )
        self.assertIn("比对字段合计 5", ev_text)
        self.assertIn("每器件比中字段数 2~3", ev_text)
        self.assertIn("仅单侧有该属性（无法比对）：Manufacturer Part 1 个", ev_text)
        self.assertIn("R1=2（Manufacturer Part 仅工程侧有）", ev_text)
        self.assertIn("C1=3", ev_text)
        self.assertNotIn("C1=3（", ev_text)

        ev_na = _reselection_evidence_text(
            scope_count=1,
            checkable_count=1,
            fields=["Value", "Supplier Footprint", "Manufacturer Part"],
            source="test",
            cli_version="0",
            compared_per_device=[("J1", 2)],
            diff_count=0,
            field_coverage={"Value": 0, "Supplier Footprint": 1, "Manufacturer Part": 1},
            field_not_applicable={"Value": 1, "Supplier Footprint": 0, "Manufacturer Part": 0},
            field_one_side={"Value": 0, "Supplier Footprint": 0, "Manufacturer Part": 0},
            missing_per_device={"J1": (("Value", "na"),)},
        )
        self.assertIn("两侧均无该属性（无法比对）：Value 1 个", ev_na)
        self.assertIn("J1=2（Value 两侧均无）", ev_na)
        self.assertNotIn("不适用", ev_na)

    def test_detail_omitted_when_over_threshold(self):
        """器件数超过阈值时只给聚合，不把逐器件明细堆进证据。"""
        comps = []
        devices = {}
        for i in range(31):
            des = f"R{i:02d}"
            lcsc = f"C{i:04d}"
            comps.append(
                {"designator": des, "lcsc": lcsc, "value": "1k", "footprint": "0603", "mpn": "M"}
            )
            devices[lcsc] = lib_device(value="1k", footprint="0603", mpn="M")
        lib = {"systemLib": "L", "devices": devices, "errors": {}}
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("比对字段合计 93", r.evidence)
        self.assertIn("逐器件明细未附", r.evidence)
        self.assertNotIn("逐器件比中字段数：", r.evidence)
        self.assertIn("按字段覆盖：Value 31/31", r.evidence)

    def test_over_threshold_reports_shortfall_per_field(self):
        """超阈值时同样判 UNVERIFIABLE，且原因里要给出涉及哪些器件的哪个字段。"""
        comps = []
        devices = {}
        for i in range(31):
            des = f"R{i:02d}"
            lcsc = f"C{i:04d}"
            comps.append(
                {"designator": des, "lcsc": lcsc, "value": "1k", "footprint": "0603", "mpn": "M"}
            )
            # 前 5 个器件的库侧没有 Manufacturer Part
            devices[lcsc] = lib_device(value="1k", footprint="0603", mpn="" if i < 5 else "M")
        lib = {"systemLib": "L", "devices": devices, "errors": {}}
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("5 个器件有字段未能比对（仅单侧有 5 项）", r.note)
        self.assertIn("R00：Manufacturer Part（仅工程侧有）", r.note)
        self.assertIn("R04：Manufacturer Part（仅工程侧有）", r.note)

    def test_over_threshold_reports_not_applicable_count(self):
        """超阈值时「两侧均无该属性」同样判 UNVERIFIABLE；原因里只列前 8 个器件并给总数。"""
        comps = []
        devices = {}
        for i in range(31):
            des = f"D{i:02d}"
            lcsc = f"C{i:04d}"
            comps.append({"designator": des, "lcsc": lcsc, "value": "", "footprint": "LED0603", "mpn": "M"})
            devices[lcsc] = lib_device(value="", footprint="LED0603", mpn="M")
        lib = {"systemLib": "L", "devices": devices, "errors": {}}
        r = evaluate(assertion("lcsc_reselection"), make_ctx(comps, evidence(library=lib)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("31 个器件有字段未能比对（两侧均无 31 项）", r.note)
        self.assertIn("D00：Value（两侧均无）", r.note)
        self.assertIn("…（共 31 个器件）", r.note)

    def test_fail_evidence_reports_diff_count(self):
        comps = [dict(self.COMPS[0], value="220Ω"), self.COMPS[1]]
        r = evaluate(
            assertion("lcsc_reselection"), make_ctx(comps, evidence(library=self._library()))
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("差异 1 项", r.evidence)


# --------------------------------------------------------------------------
# 归档与新鲜度
# --------------------------------------------------------------------------


class TestArchive(unittest.TestCase):
    def _project(self) -> str:
        tmp = tempfile.mkdtemp(prefix="assertboard-proj-")
        with open(os.path.join(tmp, "p.eprj3"), "w", encoding="utf-8") as f:
            f.write("{}")
        os.makedirs(os.path.join(tmp, "sch"), exist_ok=True)
        with open(os.path.join(tmp, "sch", "a.esch2"), "w", encoding="utf-8") as f:
            f.write("[]")
        return tmp

    def test_manifest_hash_stable_and_sensitive(self):
        p = self._project()
        h1 = rt.project_manifest_sha256(p)
        self.assertEqual(h1, rt.project_manifest_sha256(p))
        # 缺失目录与不可读源文件必须抛 OSError，不得静默跳过文件伪造空清单哈希
        with self.assertRaises(FileNotFoundError):
            rt.project_manifest_sha256(os.path.join(p, "no-such-dir"))
        with self.assertRaises(OSError):
            rt.project_files_sha256(os.path.join(p, "no-such-dir"))
        real_open = open

        def _deny_sch(file, *args, **kwargs):
            if str(file).lower().endswith(".esch2"):
                raise PermissionError("locked")
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=_deny_sch):
            with self.assertRaises(OSError):
                rt.project_manifest_sha256(p)
            with self.assertRaises(OSError):
                rt.project_files_sha256(p)
        with open(os.path.join(p, "sch", "a.esch2"), "w", encoding="utf-8") as f:
            f.write('[{"x":1}]')
        self.assertNotEqual(h1, rt.project_manifest_sha256(p))

    def test_manifest_ignores_export_files(self):
        p = self._project()
        h1 = rt.project_manifest_sha256(p)
        os.makedirs(os.path.join(p, "export"), exist_ok=True)
        with open(os.path.join(p, "export", "bom.xlsx"), "w", encoding="utf-8") as f:
            f.write("x")
        self.assertEqual(h1, rt.project_manifest_sha256(p))

    def test_archived_evidence_usable_when_hash_matches(self):
        p = self._project()
        ev = evidence()
        ev.project_sha256 = rt.project_manifest_sha256(p)
        path = os.path.join(p, "runtime", "evidence.json")
        rt.save_archived(ev, path)
        got = rt.load_archived(path, p)
        self.assertTrue(got.available)
        self.assertEqual(got.source, "archived")
        # 归档哈希大小写/首尾空白归一化后与当前工程一致即可用（不得因大写 hex 误报不一致）
        ev.project_sha256 = "  " + ev.project_sha256.upper() + "  "
        rt.save_archived(ev, path)
        got_upper = rt.load_archived(path, p)
        self.assertTrue(got_upper.available, got_upper.reason)
        # UTF-8 BOM 归档可读；真正改变哈希仍拒绝
        raw_bom = b"\xef\xbb\xbf" + json.dumps(ev.to_dict(), ensure_ascii=False).encode("utf-8")
        with open(path, "wb") as f:
            f.write(raw_bom)
        self.assertTrue(rt.load_archived(path, p).available)
        ev.project_sha256 = ("0" if ev.project_sha256.strip()[0] != "0" else "1") + ev.project_sha256.strip()[1:]
        rt.save_archived(ev, path)
        self.assertFalse(rt.load_archived(path, p).available)

    def test_archived_evidence_rejected_when_project_changed(self):
        p = self._project()
        ev = evidence()
        ev.project_sha256 = rt.project_manifest_sha256(p)
        path = os.path.join(p, "runtime", "evidence.json")
        rt.save_archived(ev, path)
        with open(os.path.join(p, "sch", "a.esch2"), "w", encoding="utf-8") as f:
            f.write('[{"changed":true}]')
        got = rt.load_archived(path, p)
        self.assertFalse(got.available)
        self.assertIn("不一致", got.reason)

    def test_non_utf8_archive_is_unavailable(self):
        p = self._project()
        path = os.path.join(p, "runtime", "evidence.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"\xff\xfenot-utf8")
        got = rt.load_archived(path, p)
        self.assertFalse(got.available)
        self.assertIn("归档证据不可读", got.reason)

    def test_structurally_malformed_archive_is_unavailable(self):
        p = self._project()
        path = os.path.join(p, "runtime", "evidence.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for raw in (
            "[]",
            '{"project_files": ["x"]}',
            '{"steps": [{"bogus": 1}]}',
            '{"steps": "oops"}',
            '{"steps": [{"name": "a"}]}',
            '{"steps": [{"name": "a", "ok": "false"}]}',
            '{"sch": ["x"]}',
            '{"production": "bad"}',
            '{"project_files": {"a": 123}}',
        ):
            with open(path, "w", encoding="utf-8") as f:
                f.write(raw)
            got = rt.load_archived(path, p)
            self.assertFalse(got.available, raw)
            self.assertIn("归档证据不可读", got.reason)
        # 非外部工程归档在本地无 .eprj3 目录时不得靠空清单哈希放行；非法 project_sha256 也拒绝
        for ext, sha, proj_dir in (
            (False, hashlib.sha256(b"").hexdigest(), os.path.join(p, "empty-dir")),
            (False, "", p),
            (True, "not-a-hash", os.path.join(p, "no-dir")),
        ):
            os.makedirs(os.path.join(p, "empty-dir"), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"available": True, "external_project": ext, "project_sha256": sha}, f)
            got = rt.load_archived(path, proj_dir)
            self.assertFalse(got.available, (ext, sha))

    def test_unreadable_project_dir_is_unavailable(self):
        p = self._project()
        path = os.path.join(p, "runtime", "evidence.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"available": True, "project_sha256": "x"}, f)
        with mock.patch.object(rt.os, "listdir", side_effect=PermissionError("denied")):
            got = rt.load_archived(path, p)
        self.assertFalse(got.available)
        self.assertIn("无法读取工程目录", got.reason)

    def test_missing_archive_is_unavailable(self):
        p = self._project()
        got = rt.load_archived(os.path.join(p, "nope.json"), p)
        self.assertFalse(got.available)

    def test_duplicate_json_keys_rejected_in_archive(self):
        p = self._project()
        path = os.path.join(p, "runtime", "evidence.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        sha = rt.project_manifest_sha256(p)
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                f'{{"available":false,"available":true,"project_sha256":"{sha}"}}'
            )
        got = rt.load_archived(path, p)
        self.assertFalse(got.available)
        self.assertIn("重复字段", got.reason)

    def test_roundtrip(self):
        ev = evidence(sch_pages=[page()], pcbs=[pcb()])
        back = rt.RuntimeEvidence.from_dict(json.loads(json.dumps(ev.to_dict())))
        self.assertEqual(back.cli_version, ev.cli_version)
        self.assertEqual(len(back.sch["pages"]), 1)
        self.assertEqual(len(back.steps), len(ev.steps))
        # 字符串 "false" / "true" 不得被 bool() 当作 True；provenance 对畸形容器也不崩溃
        b2 = rt.RuntimeEvidence.from_dict({"available": "false", "external_project": "false"})
        self.assertIs(b2.available, False)
        self.assertIs(b2.external_project, False)
        b2.upstream = "bad"
        b2.project_files = ["bad"]
        b2.steps = ["bad"]
        prov = b2.provenance()
        self.assertEqual(prov["upstream"], {})
        self.assertEqual(prov["project_files_sha256"], {})
        self.assertEqual(prov["steps_failed"], [""])

    def test_obtain_off_mode(self):
        old = os.environ.get("ASSERTBOARD_RUNTIME")
        os.environ["ASSERTBOARD_RUNTIME"] = "off"
        try:
            got = rt.obtain(self._project())
            self.assertFalse(got.available)
        finally:
            if old is None:
                os.environ.pop("ASSERTBOARD_RUNTIME", None)
            else:
                os.environ["ASSERTBOARD_RUNTIME"] = old

    def test_default_mode_requires_archive(self):
        """默认模式不临时拉起编辑器：没有归档就如实不可用。"""
        old = os.environ.pop("ASSERTBOARD_RUNTIME", None)
        try:
            got = rt.obtain(self._project())
            self.assertFalse(got.available)
            self.assertIn("assertboard runtime", got.reason)
        finally:
            if old is not None:
                os.environ["ASSERTBOARD_RUNTIME"] = old

    def test_default_mode_uses_archive_when_hash_matches(self):
        p = self._project()
        ev = evidence()
        ev.project_sha256 = rt.project_manifest_sha256(p)
        path = os.path.join(p, "runtime", "evidence.json")
        rt.save_archived(ev, path)
        old = os.environ.pop("ASSERTBOARD_RUNTIME", None)
        try:
            got = rt.obtain(p, archive_path=path)
            self.assertTrue(got.available)
            self.assertEqual(got.source, "archived")
        finally:
            if old is not None:
                os.environ["ASSERTBOARD_RUNTIME"] = old

    def test_obtain_fresh_without_cli(self):
        old_mode = os.environ.get("ASSERTBOARD_RUNTIME")
        old_cli = os.environ.get("ASSERTBOARD_LCEDA_CLI")
        os.environ["ASSERTBOARD_RUNTIME"] = "fresh"
        os.environ["ASSERTBOARD_LCEDA_CLI"] = "definitely-not-a-real-cli-xyz"
        try:
            got = rt.obtain(self._project())
            self.assertFalse(got.available)
            self.assertIn("不在 PATH 中", got.reason)
        finally:
            for k, v in (("ASSERTBOARD_RUNTIME", old_mode), ("ASSERTBOARD_LCEDA_CLI", old_cli)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class TestRuntimeProvenance(unittest.TestCase):
    def test_provenance_captures_source_hash_and_failed_steps(self):
        ev = rt.RuntimeEvidence(
            available=True,
            source="archived",
            cli="lceda-pro",
            cli_version="9.9.9",
            session_id="s1",
            project_dir="project",
            project_sha256="a" * 64,
            collected_at="2026-12-17T12:00:00",
            project_files={"A.epcb2": "b" * 64},
            steps=[rt.RuntimeStep("doctor", True), rt.RuntimeStep("session_close", False, "busy")],
            upstream={"repo": "x/y", "commit": "c" * 40, "path": "p"},
            external_project=True,
        )
        prov = ev.provenance()
        self.assertTrue(prov["available"])
        self.assertEqual(prov["source"], "archived")
        self.assertEqual(prov["project_sha256"], "a" * 64)
        self.assertEqual(prov["project_files_sha256"], {"A.epcb2": "b" * 64})
        self.assertEqual(prov["steps_total"], 2)
        self.assertEqual(prov["steps_failed"], ["session_close"])
        self.assertEqual(prov["upstream"]["repo"], "x/y")

    def test_report_carries_runtime_provenance_only_when_used(self):
        from assertboard.assertion import Report, Result
        from assertboard.engine import render_markdown

        r = Report(case="c", results=[Result("A-1", "k", "d", Verdict.PASS, evidence="e")])
        self.assertNotIn("runtime_provenance", r.to_dict())
        self.assertNotIn("运行时取证来源", render_markdown(r))
        r.runtime_provenance = {"available": True, "source": "fresh", "project_sha256": "f" * 64,
                                "cli_version": "1.2.3", "collected_at": "2026-12-17T12:00:00"}
        self.assertEqual(r.to_dict()["runtime_provenance"]["source"], "fresh")
        md = render_markdown(r)
        self.assertIn("## 运行时取证来源", md)
        self.assertIn("fresh", md)
        self.assertIn("f" * 64, md)

    def test_render_markdown_escapes_pipes_and_newlines(self):
        from assertboard.assertion import Report, Result
        from assertboard.engine import render_markdown

        r = Report(
            case="case|demo",
            results=[
                Result(
                    "A-1",
                    "k",
                    "PASS 描述含 | 与\n换行",
                    Verdict.PASS,
                    evidence="证据 | 值\n第二行",
                ),
                Result("B-2", "k", "FAIL 描述", Verdict.FAIL, evidence="e", note="", violations=[]),
            ],
        )
        md = render_markdown(r)
        self.assertIn("# 验收报告：case|demo", md)
        row = next(line for line in md.splitlines() if line.startswith("| A-1 |"))
        self.assertIn("PASS 描述含 \\| 与 换行", row)
        self.assertIn("证据 \\| 值 第二行", row)
        self.assertNotIn("PASS 描述含 |", row)
        self.assertEqual(len(row.splitlines()), 1)


class TestRuntimeCliParsingRobustness(unittest.TestCase):
    def test_run_wraps_unicode_decode_error(self):
        err = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        with mock.patch.object(rt.subprocess, "run", side_effect=err):
            payload, message = rt._run(["lceda-pro", "doctor"])
        self.assertIsNone(payload)
        self.assertIn("UnicodeDecodeError", message)

        # Electron 噪声里混入非 UTF-8 字节时靠 errors="replace" 保住 JSON 解析
        def fake_ok(cmd, **kwargs):
            self.assertEqual(kwargs.get("errors"), "replace")
            return rt.subprocess.CompletedProcess(cmd, 0, "noise \ufffd\n" + '{"ok": true}\n', "")

        with mock.patch.object(rt.subprocess, "run", side_effect=fake_ok):
            payload_ok, msg_ok = rt._run(["lceda-pro", "doctor"])
        self.assertEqual(payload_ok, {"ok": True})
        self.assertEqual(msg_ok, "")

        # 非法 timeout 不启动子进程、不抛未捕获 TypeError
        for bad_timeout in (0, -1, True, False, float("nan"), float("inf"), "10", None):
            with self.subTest(timeout=bad_timeout):
                with mock.patch.object(rt.subprocess, "run") as m_run:
                    p_bad, m_bad = rt._run(["lceda-pro", "doctor"], timeout=bad_timeout)
                self.assertIsNone(p_bad)
                self.assertIn("timeout", m_bad)
                m_run.assert_not_called()

        # TimeoutExpired 附带超时前部分输出尾部，便于定位卡死环节
        def fake_timeout(cmd, **kwargs):
            raise rt.subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs["timeout"], output=b"progress step 17 ...\n")

        with mock.patch.object(rt.subprocess, "run", side_effect=fake_timeout):
            p_to, m_to = rt._run(["lceda-pro", "doctor"], timeout=5)
        self.assertIsNone(p_to)
        self.assertIn("超时", m_to)
        self.assertIn("progress step 17", m_to)

        # _last_json 兼容 BOM、bytes 与非字符串输入
        self.assertEqual(rt._last_json("\ufeff" + '{"a": 1}\n'), {"a": 1})
        self.assertEqual(rt._last_json(b'noise\n{"b": 2}'), {"b": 2})
        self.assertIsNone(rt._last_json(123))
        self.assertIsNone(rt._last_json(None))

    def test_invoke_normalizes_non_dict_error_payload(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(
                rt, "_run", return_value=({"ok": False, "error": "gateway down"}, "")
            ):
                value, message = rt._invoke("sid", "1+1", td, "probe")
            self.assertIsNone(value)
            self.assertEqual(message, "invoke 返回 ok=false: gateway down")

    def test_invoke_formats_dict_error_payload(self):
        with tempfile.TemporaryDirectory() as td:
            payload = {"ok": False, "error": {"code": "E_BUSY", "message": "try later"}}
            with mock.patch.object(rt, "_run", return_value=(payload, "")):
                value, message = rt._invoke("sid", "1+1", td, "probe")
            self.assertIsNone(value)
            self.assertEqual(message, "invoke 返回 ok=false: E_BUSY try later")

    def test_collect_returns_unavailable_when_project_listing_fails(self):
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.object(rt, "cli_available", return_value=True),
                mock.patch.object(rt.os, "listdir", side_effect=PermissionError("denied")),
            ):
                ev = rt.collect(td)
        self.assertFalse(ev.available)
        self.assertIn("工程目录不可读", ev.reason)

    def test_last_json_rejects_duplicate_keys_and_invoke_requires_strict_bool_ok(self):
        self.assertIsNone(rt._last_json('{"ok":true,"ok":false}\n'))
        self.assertIsNone(rt._last_json('{"ok":true}\n{"ok":true,"ok":false}\n'))
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(
                rt, "_run", return_value=({"ok": "false", "value": {"x": 1}}, "")
            ):
                value, message = rt._invoke("sid", "1+1", td, "probe")
            self.assertIsNone(value)
            self.assertIn("ok=false", message)


if __name__ == "__main__":
    unittest.main()
