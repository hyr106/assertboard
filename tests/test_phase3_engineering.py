"""Phase 3 核心工程模块单元测试：圆弧铜连通性、handoff HTML/提案交付、多层过孔摘要、doctor 环境自检。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
CASE1 = os.path.join(REPO, "cases", "breath-led")
CASE8 = os.path.join(REPO, "cases", "eight-layer-hs")

sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.baseline import build_digest  # noqa: E402
from assertboard.cli import main as cli_main  # noqa: E402
from assertboard.doctor import render_doctor_text, run_doctor  # noqa: E402
from assertboard.evidence.connectivity import analyze_net, sample_arc_segments  # noqa: E402
from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbTrack  # noqa: E402


class TestArcCopperConnectivity(unittest.TestCase):
    def test_dot_arc_connects_pads_through_curved_meander(self):
        pad_a = PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1)
        pad_b = PcbPad("U2", "1", "HS_P", 300.0, 100.0, 20.0, 20.0, 1)
        t1 = PcbTrack("HS_P", 1, 6.0, 100.0, 100.0, 150.0, 100.0)
        arc = PcbArc(
            net="HS_P",
            layer_id=1,
            width_mil=6.0,
            x1=150.0,
            y1=100.0,
            x2=250.0,
            y2=100.0,
            angle_deg=180.0,
            arc_type="DOT",
            record_id="arc_1",
        )
        t2 = PcbTrack("HS_P", 1, 6.0, 250.0, 100.0, 300.0, 100.0)
        board = PcbBoard(
            path="mem.epcb2",
            pads=[pad_a, pad_b],
            tracks=[t1, t2],
            arcs=[arc],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            unmodeled_copper=[
                {"type": "ARC", "net": "HS_P", "layer_id": 1, "id": "arc_1", "modeled_arc": True}
            ],
        )
        segs = sample_arc_segments(arc)
        self.assertGreaterEqual(len(segs), 10)
        nc = analyze_net(board, "HS_P")
        self.assertTrue(nc.fully_connected)
        self.assertEqual(nc.arc_count, 1)
        self.assertEqual(nc.uncertain, "")

    def test_disconnected_modeled_arc_reports_split_without_uncertain_mask(self):
        pad_a = PcbPad("U1", "1", "HS_P", 100.0, 100.0, 20.0, 20.0, 1)
        pad_b = PcbPad("U2", "1", "HS_P", 500.0, 100.0, 20.0, 20.0, 1)
        arc = PcbArc(
            net="HS_P",
            layer_id=1,
            width_mil=6.0,
            x1=100.0,
            y1=100.0,
            x2=200.0,
            y2=100.0,
            angle_deg=90.0,
            arc_type="DOT",
            record_id="arc_short",
        )
        board = PcbBoard(
            path="mem.epcb2",
            pads=[pad_a, pad_b],
            tracks=[],
            arcs=[arc],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            unmodeled_copper=[
                {"type": "ARC", "net": "HS_P", "layer_id": 1, "id": "arc_short", "modeled_arc": True}
            ],
        )
        nc = analyze_net(board, "HS_P")
        self.assertFalse(nc.fully_connected)
        self.assertEqual(nc.uncertain, "")

    def test_cent_arc_connects_pads_on_90_degree_bend(self):
        # 圆心 (100, 100)，起点 (200, 100)，逆时针 90° 到 (100, 200)
        pad_a = PcbPad("U1", "1", "RF", 200.0, 100.0, 20.0, 20.0, 1)
        pad_b = PcbPad("U2", "1", "RF", 100.0, 200.0, 20.0, 20.0, 1)
        arc = PcbArc(
            net="RF",
            layer_id=1,
            width_mil=8.0,
            x1=100.0,
            y1=100.0,
            x2=200.0,
            y2=100.0,
            angle_deg=90.0,
            arc_type="CENT",
            record_id="arc_cent",
        )
        board = PcbBoard(
            path="mem.epcb2",
            pads=[pad_a, pad_b],
            arcs=[arc],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
        )
        nc = analyze_net(board, "RF")
        self.assertTrue(nc.fully_connected)
        self.assertEqual(nc.arc_count, 1)

    def test_unmodeled_raw_arc_still_downgrades_to_uncertain(self):
        pad_a = PcbPad("U1", "1", "SIG", 100.0, 100.0, 20.0, 20.0, 1)
        pad_b = PcbPad("U2", "1", "SIG", 500.0, 100.0, 20.0, 20.0, 1)
        board = PcbBoard(
            path="mem.epcb2",
            pads=[pad_a, pad_b],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
            unmodeled_copper=[{"type": "ARC", "net": "SIG", "layer_id": 1, "id": "raw"}],
        )
        nc = analyze_net(board, "SIG")
        self.assertFalse(nc.fully_connected)
        self.assertTrue(nc.needs_manual_check)

    def test_connectivity_overflow_does_not_false_union_or_silently_fail(self):
        from assertboard.evidence.pcb import PcbVia

        # Case A: 极大坐标 + 超大直径过孔，禁止 inf <= inf 误判为已连通
        p1 = PcbPad("U1", "1", "HV_NET", -1e308, 0.0, 20.0, 20.0, 1)
        p2 = PcbPad("U2", "1", "HV_NET", 1e308, 0.0, 20.0, 20.0, 1)
        v1 = PcbVia("HV_NET", -1e308, 0.0, 10.0, 1.5e308, record_id="v1", via_type="NORMAL", rule_name="")
        v2 = PcbVia("HV_NET", 1e308, 0.0, 10.0, 1.5e308, record_id="v2", via_type="NORMAL", rule_name="")
        board_a = PcbBoard(
            path="hv.epcb2",
            pads=[p1, p2],
            vias=[v1, v2],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
        )
        nc_a = analyze_net(board_a, "HV_NET")
        self.assertFalse(nc_a.fully_connected)
        self.assertIn("溢出", nc_a.uncertain)

        # Case B: NaN/溢出距离不得静默归为普通断路 FAIL，必须置 uncertain
        t_far = PcbTrack("HV_NET", 1, 10.0, 1e308, 0.0, 1e308, 10.0, record_id="t1")
        board_b = PcbBoard(
            path="hv2.epcb2",
            pads=[p1],
            tracks=[t_far],
            copper_layers=["TOP", "BOTTOM"],
            copper_layer_ids={1, 2},
        )
        nc_b = analyze_net(board_b, "HV_NET")
        self.assertIn("溢出", nc_b.uncertain)


class TestMultilayerViaDigest(unittest.TestCase):
    def test_eight_layer_digest_lists_via_ids_and_spans(self):
        d = build_digest(CASE8, include_track_rule_scope=True)
        self.assertIn("### 4.5 过孔明细", d)
        self.assertIn("via_hsp_1", d)
        self.assertIn("L1-L3", d)
        self.assertIn("1..16", d)

    def test_two_layer_breath_led_digest_stays_compact_without_via_table(self):
        d = build_digest(CASE1, include_track_rule_scope=True)
        self.assertNotIn("### 4.5 过孔明细", d)


class TestDoctorCommand(unittest.TestCase):
    def test_doctor_reports_ready_and_never_leaks_api_keys(self):
        sentinel = "sk-TOPSECRET-NEVER-LEAK-9876543210"
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": sentinel}, clear=False):
            diag = run_doctor(check_eda=False)
            text = render_doctor_text(diag)
            raw_json = json.dumps(diag, ensure_ascii=False)
        self.assertTrue(diag["ok"])
        self.assertEqual(diag["assertion_kinds_count"], 144)
        self.assertIn("deepseek", diag["llm"]["configured_vendors"])
        self.assertGreaterEqual(diag["cases"]["count"], 8)
        self.assertNotIn(sentinel, text)
        self.assertNotIn(sentinel, raw_json)

    def test_doctor_flags_unassigned_generic_key_and_honors_provider_env(self):
        sentinel = "sk-TOPSECRET-GENERIC-KEY-1234567890"
        with mock.patch.dict(os.environ, {"ASSERTBOARD_LLM_API_KEY": sentinel}, clear=True):
            diag = run_doctor(check_eda=False)
            text = render_doctor_text(diag)
        self.assertFalse(diag["ok"])
        self.assertTrue(diag["llm"]["generic_key_present"])
        self.assertTrue(diag["llm"]["generic_key_unassigned"])
        self.assertNotIn("deepseek", diag["llm"]["configured_vendors"])
        self.assertIn("ASSERTBOARD_LLM_PROVIDER", text)
        self.assertNotIn(sentinel, text + json.dumps(diag, ensure_ascii=False))

        env = {"ASSERTBOARD_LLM_API_KEY": sentinel, "ASSERTBOARD_LLM_PROVIDER": "DeepSeek"}
        with mock.patch.dict(os.environ, env, clear=True):
            diag2 = run_doctor(check_eda=False)
        self.assertTrue(diag2["ok"])
        self.assertFalse(diag2["llm"]["generic_key_unassigned"])
        self.assertEqual(diag2["llm"]["selected_provider"], "deepseek")
        self.assertIn("deepseek", diag2["llm"]["configured_vendors"])

    def test_doctor_text_marks_invalid_case_json(self):
        payload = {"case": "ok", "project": {}, "assertions": [
            {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}}
        ]}
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good"
            bad = Path(td) / "bad"
            good.mkdir()
            bad.mkdir()
            (good / "assertions.json").write_text(json.dumps(payload), encoding="utf-8")
            (bad / "assertions.json").write_text("{broken", encoding="utf-8")
            diag = run_doctor(check_eda=False, cases_root=td)
            text = render_doctor_text(diag)
        self.assertFalse(diag["ok"])
        self.assertIn("JSON无效", text)

    def test_doctor_flags_empty_duplicate_and_bad_shape_cases(self):
        from assertboard.doctor import _probe_cases

        payloads = {
            "ok": {"case": "ok", "project": {}, "assertions": [
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}}
            ]},
            "empty": {"case": "empty", "project": {}, "assertions": []},
            "dup": {"case": "dup", "project": {}, "assertions": [
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}},
                {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}},
            ]},
            "array": [],
        }
        with tempfile.TemporaryDirectory() as td:
            for name, payload in payloads.items():
                case_dir = Path(td) / name
                case_dir.mkdir()
                (case_dir / "assertions.json").write_text(json.dumps(payload), encoding="utf-8")
            rows = {r["case"]: r for r in _probe_cases(td)}
            self.assertTrue(rows["ok"]["valid_json"])
            self.assertEqual(rows["ok"]["assertions"], 1)
            for bad in ("empty", "dup", "array"):
                self.assertFalse(rows[bad]["valid_json"])
                self.assertEqual(rows[bad]["assertions"], 0)
            diag = run_doctor(check_eda=False, cases_root=td)
            self.assertFalse(diag["ok"])
            self.assertEqual(sorted(diag["cases"]["invalid"]), ["array", "dup", "empty"])

    def test_probe_lceda_cli_tolerates_non_object_client_field(self):
        from assertboard import doctor

        completed = mock.Mock(
            returncode=0,
            stdout=json.dumps(
                {"ok": True, "value": {"cliVersion": "1.2.3", "client": "legacy-client"}}
            ),
            stderr="",
        )
        with (
            mock.patch.object(doctor, "cli_available", return_value=True),
            mock.patch.object(doctor, "cli_path", return_value="/fake/lceda-pro"),
            mock.patch.object(doctor.subprocess, "run", return_value=completed),
        ):
            info = doctor._probe_lceda_cli()
        self.assertTrue(info["doctor_ok"])
        self.assertTrue(info["available"])
        self.assertEqual(info["version"], "1.2.3")

    def test_doctor_rejects_missing_or_non_directory_explicit_cases_root(self):
        with tempfile.TemporaryDirectory() as td:
            missing = os.path.join(td, "missing")
            diag = run_doctor(check_eda=False, cases_root=missing)
            self.assertFalse(diag["ok"])
            self.assertFalse(diag["cases"]["root_ok"])
            self.assertEqual(diag["cases"]["count"], 0)
            self.assertIn("不存在", diag["cases"]["error"])
            text = render_doctor_text(diag)
            self.assertIn("DEGRADED", text)
            self.assertIn("不可用", text)

            a_file = Path(td) / "not-a-dir.txt"
            a_file.write_text("x", encoding="utf-8")
            diag2 = run_doctor(check_eda=False, cases_root=str(a_file))
            self.assertFalse(diag2["ok"])
            self.assertFalse(diag2["cases"]["root_ok"])

            diag3 = run_doctor(check_eda=False, cases_root="")
            self.assertFalse(diag3["ok"])
            self.assertFalse(diag3["cases"]["root_ok"])

        # 批次 AK：非路径类型 cases_root 优雅降级返回字典而非抛 TypeError/ValueError
        for bad_root in (123, 10 ** 5000, []):
            d_bad = run_doctor(check_eda=False, cases_root=bad_root)
            self.assertFalse(d_bad["ok"])
            self.assertFalse(d_bad["cases"]["root_ok"])
            self.assertEqual(d_bad["cases"]["count"], 0)
            txt_bad = render_doctor_text(d_bad)
            self.assertIn("DEGRADED", txt_bad)
            txt_bad.encode("utf-8")

        for bad_timeout in (10 ** 5000, float("nan")):
            with self.assertRaises(ValueError):
                run_doctor(check_eda=False, timeout=bad_timeout)

    def test_doctor_cli_json_exit_zero(self):
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["doctor", "--no-eda", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["assertion_kinds_count"], 144)

    def test_doctor_rejects_invalid_timeout_at_cli_and_library_level(self):
        import io
        from contextlib import redirect_stderr

        for value in ("nan", "0", "-1"):
            with self.subTest(value=value):
                err = io.StringIO()
                with redirect_stderr(err):
                    rc = cli_main(["doctor", "--no-eda", "--timeout", value])
                self.assertEqual(rc, 2)
                self.assertIn("--timeout", err.getvalue())
        for value in (float("nan"), float("inf"), 0, -1, True, "15"):
            with self.subTest(library_value=value):
                with self.assertRaisesRegex(ValueError, "timeout"):
                    run_doctor(check_eda=False, timeout=value)

    def test_doctor_flags_invalid_configured_base_url(self):
        sentinel = "sk-TOPSECRET-BASE-URL-CHECK-1234567890"
        for bad in ("gateway.example.test/v1", "http://[::1"):
            with self.subTest(base_url=bad):
                env = {
                    "DEEPSEEK_API_KEY": sentinel,
                    "ASSERTBOARD_LLM_BASE_URL_DEEPSEEK": bad,
                }
                with mock.patch.dict(os.environ, env, clear=False):
                    diag = run_doctor(check_eda=False)
                    text = render_doctor_text(diag)
                    raw_json = json.dumps(diag, ensure_ascii=False)
                row = next(
                    p for p in diag["llm"]["providers"] if p["provider"] == "deepseek"
                )
                self.assertFalse(row["base_url_valid"])
                self.assertIn("deepseek", diag["llm"]["invalid_base_urls"])
                self.assertFalse(diag["ok"])
                self.assertIn("DEGRADED", text)
                self.assertIn("模型端点配置", text)
                self.assertNotIn(sentinel, text + raw_json)

        # 批次 BB：doctor 的端点展示剥离 userinfo/query/fragment；未知厂商与坏 Key 格式与 resolve_config 一致判 NOT_READY
        good_key = "sk-" + "validkey1234567890abcdef"
        secret_url = "https://alice:s3cr3tpassword99@proxy.example.test/v1?api_key=querysecretkey88888888#fragsecret77"
        env_leak = {
            "DEEPSEEK_API_KEY": good_key,
            "ASSERTBOARD_LLM_BASE_URL_DEEPSEEK": secret_url,
        }
        with mock.patch.dict(os.environ, env_leak, clear=True):
            d_url = run_doctor(check_eda=False)
            blob_url = json.dumps(d_url, ensure_ascii=False)
            t_url = render_doctor_text(d_url)
        for secret_part in ("s3cr3tpassword99", "querysecretkey88888888", "fragsecret77"):
            self.assertNotIn(secret_part, blob_url)
            self.assertNotIn(secret_part, t_url)
        row_ds = next(p for p in d_url["llm"]["providers"] if p["provider"] == "deepseek")
        self.assertEqual(row_ds["effective_base_url"], "https://proxy.example.test/v1")
        self.assertTrue(d_url["ok"])

        with mock.patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": good_key,
            "ASSERTBOARD_LLM_PROVIDER": "typo-vendor",
        }, clear=True):
            d_bad_prov = run_doctor(check_eda=False)
            t_bad_prov = render_doctor_text(d_bad_prov)
        self.assertFalse(d_bad_prov["ok"])
        self.assertTrue(d_bad_prov["llm"]["env_provider_unknown"])
        self.assertIn("未注册的厂商标识", t_bad_prov)
        self.assertIn("DEGRADED", t_bad_prov)

        with mock.patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": "Bearer " + good_key,
        }, clear=True):
            d_bad_key = run_doctor(check_eda=False)
            t_bad_key = render_doctor_text(d_bad_key)
            blob_bad_key = json.dumps(d_bad_key, ensure_ascii=False)
        self.assertFalse(d_bad_key["ok"])
        self.assertIn("deepseek", d_bad_key["llm"]["invalid_api_keys"])
        self.assertIn("模型密钥格式", t_bad_key)
        self.assertNotIn(good_key, blob_bad_key)
        self.assertNotIn(good_key, t_bad_key)

        # 环境变量外层引号与零宽字符按 _clean_copied_text 净化后不再误判 base_url 无效
        with mock.patch.dict(os.environ, {
            "DEEPSEEK_API_KEY": good_key,
            "ASSERTBOARD_LLM_BASE_URL_DEEPSEEK": '"https://api.deepseek.com/v1"',
        }, clear=True):
            d_quoted_url = run_doctor(check_eda=False)
        self.assertTrue(d_quoted_url["ok"])
        self.assertNotIn("deepseek", d_quoted_url["llm"]["invalid_base_urls"])

        # 批次 BI：doctor base_url_valid 与 resolve_config 同一 sanitize_base_url 口径（剥离 userinfo/query 后判定）
        from assertboard.llm.provider import LLMError as _LLMError_bi
        from assertboard.llm.provider import resolve_config as _resolve_cfg_bi

        _accept_bi = [
            "https://alice:s3cr3t pass99@proxy.example.test/v1/chat/completions?token=toksecret123#fragsecret77",
            "https://user:pass@proxy.example.test/v1?api_key=toksecret123",
        ]
        for _u_bi in _accept_bi:
            with mock.patch.dict(
                os.environ,
                {"DEEPSEEK_API_KEY": good_key, "ASSERTBOARD_LLM_BASE_URL_DEEPSEEK": _u_bi},
                clear=True,
            ):
                _d_bi = run_doctor(check_eda=False)
                _row_bi = next(p for p in _d_bi["llm"]["providers"] if p["provider"] == "deepseek")
                _blob_bi = json.dumps(_d_bi, ensure_ascii=False) + render_doctor_text(_d_bi)
                _sp_b, _base_bi, _m_b, _k_b = _resolve_cfg_bi(provider="deepseek")
            self.assertTrue(_row_bi["base_url_valid"], msg=f"doctor 误拒 resolve_config 可用端点: {_u_bi}")
            self.assertEqual(_row_bi["effective_base_url"], _base_bi)
            self.assertTrue(_d_bi["ok"])
            self.assertEqual(_d_bi["llm"]["invalid_base_urls"], [])
            for _sec_bi in ("s3cr3t", "pass99", "toksecret123", "fragsecret77"):
                self.assertNotIn(_sec_bi, _blob_bi)

        _reject_bi = [
            "https://proxy.example.test:99999/v1",
            "http://192.0.2.10:8080/v1",
            "gateway-no-scheme.example.test/v1",
        ]
        for _u_bi in _reject_bi:
            with mock.patch.dict(
                os.environ,
                {"DEEPSEEK_API_KEY": good_key, "ASSERTBOARD_LLM_BASE_URL_DEEPSEEK": _u_bi},
                clear=True,
            ):
                _d_rej_bi = run_doctor(check_eda=False)
                _row_rej_bi = next(p for p in _d_rej_bi["llm"]["providers"] if p["provider"] == "deepseek")
                with self.assertRaises(_LLMError_bi):
                    _resolve_cfg_bi(provider="deepseek")
            self.assertFalse(_row_rej_bi["base_url_valid"], msg=f"doctor 漏拒非法端点: {_u_bi}")
            self.assertFalse(_d_rej_bi["ok"])


class TestHandoffHtmlAndProposals(unittest.TestCase):
    def test_handoff_generates_html_and_repair_proposals_on_failure(self):
        from assertboard.evidence.runtime import RuntimeEvidence
        from assertboard.handoff import run_handoff

        # 复用已有 test_handoff 的最小化真实工程夹具模式
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            (proj / "pcb").mkdir(parents=True)
            (proj / "sch" / "S1").mkdir(parents=True)
            (proj / "demo.eprj3").write_text("{}", encoding="utf-8")
            # 复制 breath-led 的真实 PCB 和原理图只做只读快照测试
            import shutil

            shutil.copyfile(Path(CASE1) / "pcb" / "PCB1.epcb2", proj / "pcb" / "PCB1.epcb2")
            sch_src = next((Path(CASE1) / "sch").rglob("*.esch2"))
            shutil.copyfile(sch_src, proj / "sch" / "S1" / sch_src.name)

            assertions_doc = {
                "case": "demo",
                "assertions": [
                    {
                        "id": "A-1",
                        "kind": "component_value",
                        "description": "R5 阻值应为 220Ω",
                        "params": {"designator": "R5", "value": "220Ω"},
                        "source": "intent",
                    }
                ],
            }
            apath = root / "checks.json"
            apath.write_text(json.dumps(assertions_doc, ensure_ascii=False), encoding="utf-8")

            out_dir = root / "job"

            def fake_validate(p: Path):
                return {
                    "status": "passed",
                    "reason": "ok",
                    "files": [
                        {"path": "pcb/PCB1.epcb2", "ok": True},
                        {"path": f"sch/S1/{sch_src.name}", "ok": True},
                    ],
                }

            def fake_collect(snap_dir: str, **kwargs):
                from assertboard.evidence.runtime import project_manifest_sha256

                return RuntimeEvidence(
                    available=True,
                    project_sha256=project_manifest_sha256(snap_dir),
                    discovery={"pcbs": ["PCB1"], "pages": ["P1"]},
                    env={"schematics": ["S1"]},
                    production={
                        "sch": {
                            "table": {
                                "R5": {
                                    "value": "100Ω",
                                    "device": "R",
                                    "mpn": "0603WAF1000T5E",
                                    "footprint": "0603",
                                    "lcsc": "C22775",
                                    "pins": {"1": "N1", "2": "N2"},
                                }
                            }
                        }
                    },
                )

            with mock.patch("assertboard.handoff.validate_project", side_effect=fake_validate), \
                 mock.patch("assertboard.handoff.collect", side_effect=fake_collect):
                gate = run_handoff(proj, apath, out_dir)

            self.assertEqual(gate["status"], "rejected")
            self.assertEqual(gate["report_html"], "report.html")
            self.assertEqual(gate["repair_proposals"], "repair-proposals.json")
            self.assertTrue((out_dir / "report.html").is_file())
            self.assertTrue((out_dir / "repair-proposals.json").is_file())
            html_txt = (out_dir / "report.html").read_text(encoding="utf-8")
            self.assertIn('id="pcb-svg"', html_txt)
            self.assertIn("A-1", html_txt)
            prop_data = json.loads((out_dir / "repair-proposals.json").read_text(encoding="utf-8"))
            self.assertEqual(prop_data["proposal_count"], 1)
            self.assertEqual(prop_data["proposals"][0]["level"], "mechanical")


class TestDoctorProbeShapes(unittest.TestCase):
    def test_probe_lceda_cli_rejects_non_object_json_without_exception(self):
        from assertboard import doctor

        completed = mock.Mock(returncode=0, stdout='{"ok": true}', stderr="")
        with (
            mock.patch.object(doctor, "cli_available", return_value=True),
            mock.patch.object(doctor, "cli_path", return_value="/fake/lceda-pro"),
            mock.patch.object(doctor.subprocess, "run", return_value=completed),
            mock.patch.object(doctor.json, "loads", return_value=[1, 2, 3]),
        ):
            info = doctor._probe_lceda_cli()
        self.assertTrue(info["available"])
        self.assertFalse(info["doctor_ok"])
        self.assertIn("顶层不是对象", info["doctor_error"])

    def test_doctor_survives_unreadable_cases_directory(self):
        from assertboard.doctor import _probe_cases

        with tempfile.TemporaryDirectory() as td:
            with mock.patch("pathlib.Path.iterdir", side_effect=PermissionError("denied")):
                self.assertEqual(_probe_cases(td), [])
                diag = run_doctor(check_eda=False, cases_root=td)
            self.assertEqual(diag["cases"]["count"], 0)
            self.assertEqual(diag["cases"]["invalid"], [])


class TestDoctorCaseGlobErrors(unittest.TestCase):
    def test_probe_cases_survives_per_case_glob_failure(self):
        from assertboard.doctor import _probe_cases

        payload = {"case": "ok", "project": {}, "assertions": [
            {"id": "A", "kind": "net_connectivity", "description": "d", "params": {}}
        ]}
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "ok"
            case_dir.mkdir()
            (case_dir / "assertions.json").write_text(json.dumps(payload), encoding="utf-8")
            with mock.patch("pathlib.Path.glob", side_effect=PermissionError("denied")):
                rows = _probe_cases(td)
            self.assertEqual(len(rows), 1)
            self.assertFalse(rows[0]["has_eprj3"])
            self.assertFalse(rows[0]["has_archived_runtime"])
            self.assertTrue(rows[0]["valid_json"])


class TestConnectivityOverflowAndFullArc(unittest.TestCase):
    def test_point_to_segment_large_dot_and_full_circle_dot_arc(self):
        from assertboard.evidence.connectivity import point_to_segment, sample_arc_segments
        from assertboard.evidence.pcb import PcbArc

        self.assertEqual(point_to_segment(1e308, 1e308, 0.0, 0.0, 1.6e308, 1.6e308), 0.0)
        self.assertEqual(sample_arc_segments(PcbArc("SIG", 1, 6.0, 0.0, 0.0, 10.0, 0.0, 360.0, "DOT")), [])


if __name__ == "__main__":
    unittest.main()
