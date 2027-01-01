"""交互式 HTML 报告与 Skill 脚本（preflight / repair_preview）UX 与安全边界测试。"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = Path(TESTS_DIR).parent
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from assertboard.assertion import Report, Result, Verdict  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.html_report import render_html  # noqa: E402

CASE_BREATH = REPO / "cases" / "breath-led"
PREFLIGHT = REPO / "skill" / "assertboard" / "scripts" / "preflight.py"
REPAIR_PREVIEW = REPO / "skill" / "assertboard" / "scripts" / "repair_preview.py"


def _dir_digest(root: Path) -> str:
    h = hashlib.sha256()
    for base, _dirs, files in os.walk(root):
        for name in sorted(files):
            p = Path(base) / name
            h.update(p.relative_to(root).as_posix().encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()


class HtmlAndSkillUxTest(unittest.TestCase):
    def test_html_report_controls_csv_and_xss_safety(self):
        report = run_case(str(CASE_BREATH))
        html = render_html(report, case_dir=str(CASE_BREATH))
        for marker in (
            'id="sev-filter"',
            'option value="blocker"',
            'option value="major"',
            'option value="minor"',
            'option value="info"',
            "zoomPcb(-0.25)",
            "zoomPcb(0.25)",
            "resetPcbZoom()",
            'id="pcb-zoom-val"',
            "exportVisibleCsv()",
            "\\uFEFF",
            "REPORT_CASE_NAME",
        ):
            self.assertIn(marker, html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("https://cdn", html)

        xss = "<script>alert(1)</script>"
        evil_report = Report(
            case=xss,
            generated_at="2026-12-31T00:00:00",
            results=[
                Result(
                    assertion_id="X-1",
                    kind="net_exists",
                    description=xss,
                    verdict=Verdict.FAIL,
                    evidence=xss,
                    severity="blocker",
                )
            ],
        )
        evil_html = render_html(evil_report)
        self.assertNotIn(xss, evil_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", evil_html)

    def test_preflight_intent_coverage_quiet_and_path_guards(self):
        before = _dir_digest(CASE_BREATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "preflight.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PREFLIGHT),
                    str(CASE_BREATH),
                    "--intent-coverage",
                    "--quiet",
                    "--json",
                    str(out_json),
                ],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertIn("intent_coverage", data)
            ic_info = data["intent_coverage"]
            self.assertIsInstance(ic_info["section_coverage_rate"], (int, float))
            self.assertIsInstance(ic_info["source_traceable_rate"], (int, float))
            self.assertGreater(ic_info["section_coverage_rate"], 0.0)
            self.assertGreater(ic_info["source_traceable_rate"], 0.0)
            self.assertIsInstance(ic_info["uncovered_sections"], list)

            # --diff-html 缺 --since 必须拒绝
            p_diff = subprocess.run(
                [sys.executable, str(PREFLIGHT), str(CASE_BREATH), "--diff-html", str(Path(tmp) / "d.html")],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(p_diff.returncode, 2)
            self.assertIn("--since", p_diff.stderr)

            # 输出位于案例目录内必须拒绝
            p_in = subprocess.run(
                [sys.executable, str(PREFLIGHT), str(CASE_BREATH), "--html", str(CASE_BREATH / "bad.html")],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(p_in.returncode, 2)
            self.assertIn("案例目录内", p_in.stderr)

            # 两个输出指向同一文件必须拒绝
            same = Path(tmp) / "same.out"
            p_same = subprocess.run(
                [sys.executable, str(PREFLIGHT), str(CASE_BREATH), "--md", str(same), "--html", str(same)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(p_same.returncode, 2)
            self.assertIn("互相覆盖", p_same.stderr)
        self.assertEqual(_dir_digest(CASE_BREATH), before)

    def test_repair_preview_level_quiet_and_path_guards(self):
        before = _dir_digest(CASE_BREATH)
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "repair.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPAIR_PREVIEW),
                    str(CASE_BREATH),
                    "--level",
                    "mechanical",
                    "--quiet",
                    "--json",
                    str(out_json),
                ],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 3, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["proposal_level_filter"], "mechanical")
            self.assertTrue(all(p["level"] == "mechanical" for p in data["proposals"]))
            self.assertGreater(data["proposal_count"], data["filtered_proposal_count"])
            self.assertIn("unverified_after", data["regression"])
            self.assertIn("missing_after", data["regression"])

            p_in = subprocess.run(
                [sys.executable, str(REPAIR_PREVIEW), str(CASE_BREATH), "--md", str(CASE_BREATH / "bad.md")],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(p_in.returncode, 2)
            self.assertIn("案例目录内", p_in.stderr)

            same = Path(tmp) / "same.out"
            p_same = subprocess.run(
                [sys.executable, str(REPAIR_PREVIEW), str(CASE_BREATH), "--md", str(same), "--json", str(same)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(p_same.returncode, 2)
            self.assertIn("互相覆盖", p_same.stderr)
        self.assertEqual(_dir_digest(CASE_BREATH), before)

    def test_all_python_sources_parse_under_python_3_9(self):
        checked = 0
        for rel in ("src", "mcp", "skill", "tests"):
            root = REPO / rel
            for path in sorted(root.rglob("*.py")):
                src = path.read_text(encoding="utf-8-sig")
                ast.parse(src, filename=str(path.relative_to(REPO)), feature_version=(3, 9))
                checked += 1
        self.assertGreater(checked, 100)

    def test_html_report_handles_nonfinite_pcb_geometry_and_price_tiers(self):
        import math
        from assertboard.assertion import Violation
        from assertboard.evidence.pcb import (
            PcbArc,
            PcbBoard,
            PcbComponent,
            PcbKeepout,
            PcbPad,
            PcbPour,
            PcbTrack,
            PcbVia,
        )
        from assertboard.html_report import _render_snapshot_section

        board = PcbBoard(
            path="demo.epcb2",
            copper_layer_ids={1, 2},
            copper_layers=["Top", "Bottom"],
            outline_points=[(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)],
            components={
                "R1": PcbComponent("R1", 50.0, 50.0, 0.0, 1),
                "BAD": PcbComponent("BAD", math.nan, math.inf, 0.0, 1),
            },
            tracks=[
                PcbTrack("GND", 1, 10.0, 0.0, 0.0, 50.0, 50.0),
                PcbTrack("GND", 1, math.nan, math.nan, 0.0, 10.0, 10.0),
            ],
            arcs=[
                PcbArc("GND", 1, 8.0, math.inf, 0.0, 10.0, 10.0, 90.0),
            ],
            pads=[
                PcbPad("R1", "1", "GND", 50.0, 50.0, 20.0, 20.0, 1),
                PcbPad("BAD", "1", "GND", math.nan, 0.0, math.inf, -5.0, 1),
            ],
            vias=[
                PcbVia("GND", 25.0, 25.0, 12.0, 24.0),
                PcbVia("GND", math.inf, 25.0, math.nan, -1.0),
            ],
            keepouts=[
                PcbKeepout("k1", "bad-ko", 1, polygons=[[(0.0, 0.0), (math.nan, 10.0), (10.0, 10.0)]]),
            ],
            pours=[
                PcbPour("GND", 2, polygons=[[(10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0)]]),
            ],
        )
        rep = Report(
            case="nonfinite-demo",
            generated_at="2027-01-01T00:00:00",
            results=[
                Result(
                    assertion_id="NF-1",
                    kind="net_exists",
                    description="bad coord pin",
                    verdict=Verdict.FAIL,
                    violations=[Violation(designator="R1", net="GND", pcb_x_mm="nan", pcb_y_mm="inf")],
                )
            ],
        )
        html = render_html(rep, pcb=board)
        self.assertIn('id="pcb-svg"', html)
        self.assertIn("polygon.net-geom.net-hi", html)
        for bad in ('"nan"', '"inf"', '"-inf"', 'x1="nan"', 'cx="nan"', 'cx="inf"', 'viewBox="0 0 inf'):
            self.assertNotIn(bad, html.lower())

        # 全非有限坐标工程必须优雅降级，不输出损坏 SVG
        only_bad = PcbBoard(
            path="bad.epcb2",
            tracks=[PcbTrack("GND", 1, 10.0, math.nan, math.inf, 0.0, 0.0)],
        )
        bad_html = render_html(rep, pcb=only_bad)
        self.assertNotIn('id="pcb-svg"', bad_html)

        # 阶梯单价展示与异常格式降级
        snap_html = _render_snapshot_section({
            "supply": {
                "currency": "CNY",
                "parts": {
                    "C1": {
                        "mpn": "RES-10K",
                        "stock": 50,
                        "lifecycle": "active",
                        "price_tiers": [{"qty": 100, "unit_price": 1.2}, {"qty": 1, "unit_price": 2}],
                    },
                    "C2": {
                        "mpn": "BAD-TIER",
                        "stock": 10,
                        "lifecycle": "active",
                        "price_tiers": [{"qty": True, "unit_price": 5}, {"qty": 1, "unit_price": math.nan}],
                    },
                },
            }
        })
        self.assertIn("2（2 档阶梯）", snap_html)
        self.assertIn("<td>—</td>", snap_html)

    def test_csv_exports_guard_formula_injection(self):
        from assertboard.html_report import render_diff_html, render_gate_html

        rep = run_case(str(CASE_BREATH))
        html = render_html(rep, case_dir=str(CASE_BREATH))
        diff_html = render_diff_html({"old": {}, "new": {}, "gate": {"passed": True}, "summary": {}, "buckets": {}})
        gate_html = render_gate_html({"case": "demo", "gate": {"passed": True}, "release": {}})
        for out in (html, diff_html, gate_html):
            self.assertIn("/^[=+\\-@\\t\\r]/.test(s)", out)

    def test_load_case_snapshots_skips_duplicate_json_keys(self):
        from assertboard.html_report import _load_case_snapshots

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "supply-snapshot.json").write_text(
                '{"parts":{"C1":{"stock":10,"stock":99}}}',
                encoding="utf-8",
            )
            Path(tmp, "datasheet-snapshot.json").write_text(
                '{"parts":{"C2":{"mpn":"VALID"}}}',
                encoding="utf-8",
            )
            snaps = _load_case_snapshots(tmp)
        self.assertNotIn("supply", snaps)
        self.assertIn("datasheet", snaps)

    def test_skill_preflight_handles_bom_and_rejects_duplicate_json_keys(self):
        import importlib.util

        script = Path(__file__).resolve().parents[1] / "skill" / "assertboard" / "scripts" / "preflight.py"
        spec = importlib.util.spec_from_file_location("ab_skill_preflight_r17", script)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            bom_af = Path(tmp) / "bom.json"
            bom_af.write_text(
                '{"assertions":[{"id":"A-1","kind":"component_count","params":{"min":1}}]}',
                encoding="utf-8-sig",
            )
            audit_bom = mod._audit_case_assertions(Path(CASE_BREATH), bom_af)
            self.assertEqual(audit_bom["count"], 1)
            self.assertIsInstance(audit_bom["audit_ok"], bool)

            dup_af = Path(tmp) / "dup.json"
            dup_af.write_text(
                '{"assertions":[{"id":"A-1","kind":"net_exists","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            res = mod.run_preflight(Path(CASE_BREATH), assertions_file=dup_af)
            self.assertEqual(res["gate"], "blocked")
            self.assertFalse(res["assertion_audit"]["audit_ok"])
            self.assertIn("重复字段", res["assertion_audit"]["schema_errors"][0])

    def test_repo_guard_tools_reject_duplicate_json_keys(self):
        import contextlib
        import importlib.util
        import io
        from unittest import mock

        root = Path(__file__).resolve().parents[1]
        s_spec = importlib.util.spec_from_file_location("ab_sync_r20", root / "tools" / "sync_doc_numbers.py")
        assert s_spec and s_spec.loader
        sync_mod = importlib.util.module_from_spec(s_spec)
        s_spec.loader.exec_module(sync_mod)

        b_spec = importlib.util.spec_from_file_location("ab_bench_r20", root / "tools" / "check_defect_benchmark.py")
        assert b_spec and b_spec.loader
        bench_mod = importlib.util.module_from_spec(b_spec)
        b_spec.loader.exec_module(bench_mod)

        with tempfile.TemporaryDirectory() as tmp:
            bpath = Path(tmp) / "docs" / "baselines" / "current.json"
            bpath.parent.mkdir(parents=True)
            bpath.write_text('{"tests":1,"tests":2}', encoding="utf-8")
            base, msg = sync_mod.load_baseline(tmp)
            self.assertIsNone(base)
            self.assertIn("重复字段", msg)

            bpath.write_text("[]", encoding="utf-8")
            base2, msg2 = sync_mod.load_baseline(tmp)
            self.assertIsNone(base2)
            self.assertIn("对象", msg2)

            spath = Path(tmp) / "docs" / "defect-injection-unified" / "summary.json"
            spath.parent.mkdir(parents=True)
            spath.write_text('{"summary":{},"summary":{}}', encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(bench_mod, "REPO", tmp), contextlib.redirect_stdout(out):
                rc = bench_mod.main()
            self.assertEqual(rc, 1)
            self.assertIn("重复字段", out.getvalue())

    def test_repair_preview_fails_closed_and_keeps_blocking_lists(self):
        import importlib.util
        from unittest import mock

        script = Path(__file__).resolve().parents[1] / "skill" / "assertboard" / "scripts" / "repair_preview.py"
        spec = importlib.util.spec_from_file_location("ab_repair_preview_r41", script)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        fake_study = {
            "proposals": [],
            "applied": ["A1"],
            "regression": {
                "unverified_after": ["A2"],
                "missing_after": ["A3"],
            },
        }
        with mock.patch.object(mod, "run_repair_study", return_value=fake_study):
            res = mod.preview_repairs(Path(CASE_BREATH))
        self.assertFalse(res["regression_ok"])
        self.assertFalse(res["regression"]["passed"])
        self.assertEqual(res["regression"]["unverified_after"], ["A2"])
        self.assertEqual(res["regression"]["missing_after"], ["A3"])

        with mock.patch.object(mod, "run_repair_study", return_value={"proposals": [], "regression": {"passed": "true"}}):
            res2 = mod.preview_repairs(Path(CASE_BREATH))
        self.assertFalse(res2["regression_ok"])

    def test_render_pcb_svg_filters_invalid_copper_layer_ids(self):
        from assertboard.assertion import Report
        from assertboard.evidence.pcb import PcbBoard, PcbTrack
        from assertboard.html_report import _render_pcb_svg

        board = PcbBoard(
            path="layers.epcb2",
            tracks=[PcbTrack("SIG", 2, 6.0, 0.0, 0.0, 100.0, 0.0, record_id="t1")],
            copper_layer_ids={True, False, 0, -3, 1.5, "15", 2},  # type: ignore[arg-type]
        )
        report = Report(case="layers", generated_at="2027-01-01", results=[])
        svg, meta = _render_pcb_svg(board, report)
        self.assertTrue(svg)
        self.assertTrue(meta["available"])
        layer_ids = [item["id"] for item in meta["layer_entries"]]
        self.assertEqual(layer_ids, [2])

    def test_preflight_doctor_ok_and_baseline_gate_fail_closed(self):
        import importlib.util
        from unittest import mock

        script = Path(__file__).resolve().parents[1] / "skill" / "assertboard" / "scripts" / "preflight.py"
        spec = importlib.util.spec_from_file_location("ab_skill_preflight_r55", script)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            dup_af = Path(tmp) / "dup.json"
            dup_af.write_text(
                '{"assertions":[{"id":"A-1","kind":"net_exists","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            fake_since = Path(tmp) / "since.json"
            fake_since.write_text('{"case":"breath-led","results":[]}', encoding="utf-8")
            with mock.patch.object(mod, "run_doctor", return_value={"ok": "false", "assertion_kinds_count": 144}), \
                 mock.patch.object(mod, "compare_reports", return_value={"summary": {}, "gate": {"passed": "true"}}):
                res = mod.run_preflight(Path(CASE_BREATH), assertions_file=dup_af, since_report=fake_since)
        self.assertFalse(res["doctor_ok"])
        # 审计阻断 (blocked, exit=2) 不得被失败的基线对比降级为 rejected (exit=1)
        self.assertEqual(res["gate"], "blocked")
        self.assertEqual(res["exit_code"], 2)

    def test_renderers_fail_closed_on_non_bool_ok_and_passed_flags(self):
        from assertboard.doctor import render_doctor_text
        from assertboard.llm.preflight import render_probe_text
        from assertboard.repair import render_markdown as render_repair_md

        for raw in ("false", "true", 1, None):
            probe_txt = render_probe_text({"results": [{"reviewer": "p/m", "ok": raw, "elapsed_ms": 10}]})
            self.assertIn("失败", probe_txt)
            self.assertNotIn("OK（", probe_txt)

            rep_md = render_repair_md({"case": "demo", "proposals": [], "regression": {"passed": raw}})
            self.assertIn("**回归未通过**", rep_md)
            self.assertNotIn("**回归通过**", rep_md)

            doc_txt = render_doctor_text({
                "assertboard_version": "0.15.0",
                "python": {"version": "3.12", "ok": raw},
                "lceda_cli": {"checked": True, "available": True, "doctor_ok": raw, "path": "lceda-pro"},
                "simulation": {"ngspice_available": raw, "ngspice_path": "ngspice"},
            })
            self.assertIn("需 >=3.9", doc_txt)
            self.assertIn("doctor=未就绪", doc_txt)
            self.assertIn("未检测到 ngspice", doc_txt)

            doc_skip = render_doctor_text({
                "assertboard_version": "0.15.0",
                "lceda_cli": {"checked": raw, "available": raw},
            })
            self.assertIn("已跳过", doc_skip)

    def test_stage4_and_benchmark_tools_strict_bool_and_duplicate_keys(self):
        import importlib.util

        root = Path(__file__).resolve().parents[1]

        def _load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, root / rel)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        s4 = _load("ab_s4_r63", "tools/run_stage4_batches.py")
        pcompat = _load("ab_pcompat_r63", "tools/plan_stage4_compat.py")
        rbench = _load("ab_rbench_r63", "tools/run_defect_benchmark.py")

        # 1) ok="false" 不得被视作真值而跳过永久性错误计数
        bd = s4._round_attempt_breakdown({
            "items": [{"reviews": [{"ok": "false", "error": "HTTP 401 Unauthorized", "attempts": 1}]}]
        })
        self.assertEqual(bd, {"called": 1, "non_retryable": 1})

        # 2) plan_stage4_compat 与 run_defect_benchmark 拒绝 JSON 重复键，并支持 UTF-8 BOM 及跳过非 dict 项
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            cdir = troot / "cases" / "demo"
            cdir.mkdir(parents=True)
            (cdir / "assertions.json").write_text(
                '{"assertions":[{"id":"A1","kind":"net_exists","kind":"manual_confirm"}]}',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                pcompat._load_case_assertions(troot, "demo")
            with self.assertRaises(ValueError):
                rbench._assertion_kinds(cdir)

            (cdir / "assertions.json").write_text(
                '{"assertions":["bad",{"id":"A1","kind":"net_exists"}]}',
                encoding="utf-8-sig",
            )
            self.assertEqual(rbench._assertion_kinds(cdir), {"A1": "net_exists"})

            cov_p = troot / "docs" / "crosscheck-coverage" / "summary.json"
            cov_p.parent.mkdir(parents=True)
            cov_p.write_text('{"kinds":[],"kinds":[]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                pcompat.build_stage4_compat_plan(troot)

    def test_fetch_official_and_gen_case4_reject_duplicate_keys_and_bad_shapes(self):
        import contextlib
        import importlib.util
        import io
        from unittest import mock

        root = Path(__file__).resolve().parents[1]

        def _load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, root / rel)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        fmod = _load("ab_fetch_r64", "tools/fetch_official_4layer.py")
        gmod = _load("ab_genc4_r64", "tools/gen_case4_coverage.py")

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            # 1) fetch_official_4layer.verify 拒绝 JSON 重复键与非 dict project_files
            arch = troot / "evidence.json"
            arch.write_text('{"project_files":{},"project_files":{"a":"1"}}', encoding="utf-8")
            with mock.patch.object(fmod, "ARCHIVE", str(arch)), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(fmod.verify(str(troot)), 2)

            arch.write_text('{"project_files":["x"]}', encoding="utf-8-sig")
            with mock.patch.object(fmod, "ARCHIVE", str(arch)), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(fmod.verify(str(troot)), 2)

            # 2) gen_case4_coverage.main 拒绝 result.json 重复键与非 list assertions
            cdir = troot / "cases" / "demo"
            sdir = troot / "study"
            cdir.mkdir(parents=True)
            sdir.mkdir(parents=True)
            (cdir / "assertions.json").write_text('{"assertions":[]}', encoding="utf-8-sig")
            (sdir / "result.json").write_text('{"results":[],"results":[]}', encoding="utf-8")
            with mock.patch.object(gmod, "ROOT", str(troot)), mock.patch(
                "sys.argv", ["gen_case4_coverage.py", "--case", "demo", "--study-dir", "study"]
            ):
                with self.assertRaises(ValueError):
                    gmod.main()

            (cdir / "assertions.json").write_text('{"assertions":{}}', encoding="utf-8")
            (sdir / "result.json").write_text('{"results":[]}', encoding="utf-8")
            with mock.patch.object(gmod, "ROOT", str(troot)), mock.patch(
                "sys.argv", ["gen_case4_coverage.py", "--case", "demo", "--study-dir", "study"]
            ):
                with self.assertRaises(ValueError):
                    gmod.main()

    def test_exp_baseline_single_model_rejects_duplicate_keys_and_avoids_overwrite(self):
        import importlib.util

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("ab_ebsm_r65", root / "tools" / "exp_baseline_single_model.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            dup = Path(tmp) / "dup.json"
            dup.write_text('{"a":1,"a":2}', encoding="utf-8")
            with self.assertRaises(mod.BaselineError):
                mod._load_json_dict(str(dup))

            raw_dir = Path(tmp) / "raw"
            raw_dir.mkdir()
            target = raw_dir / "p_m__D01.json"
            target.write_text('{"reviewer":"p/m","reviewer":"other"}', encoding="utf-8-sig")
            chosen = mod._raw_filename_for("p/m", "D01", str(raw_dir), {})
            self.assertNotEqual(chosen, target.name)

    def test_skill_preflight_and_repair_preview_handle_malformed_shapes_and_md_write_error(self):
        import importlib.util
        from unittest import mock

        root = Path(__file__).resolve().parents[1]

        def _load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, root / rel)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        pf = _load("ab_pf_r68", "skill/assertboard/scripts/preflight.py")
        rp = _load("ab_rp_r68", "skill/assertboard/scripts/repair_preview.py")

        with tempfile.TemporaryDirectory() as tmp:
            bad_af = Path(tmp) / "bad_assertions.json"
            bad_af.write_text('{"assertions": 123}', encoding="utf-8")
            audit = pf._audit_case_assertions(Path(CASE_BREATH), bad_af)
            self.assertEqual(audit["count"], 0)
            self.assertFalse(audit["audit_ok"])

            md_target = Path(tmp) / "repair.md"
            fake_study = {"proposals": ["not-a-dict"], "regression": {"passed": True}}
            with mock.patch.object(rp, "run_repair_study", return_value=fake_study), mock.patch.object(
                rp, "_write_text_atomic", side_effect=OSError("disk full")
            ):
                res_err = rp.preview_repairs(Path(CASE_BREATH), md_out=md_target)
            self.assertFalse(res_err["regression_ok"])
            self.assertIn("报告写出失败", res_err["error"])
            self.assertIsNone(res_err["outputs"]["md"])

            with mock.patch.object(rp, "run_repair_study", return_value=fake_study):
                res_ok = rp.preview_repairs(Path(CASE_BREATH))
            self.assertEqual(res_ok["proposal_count"], 0)
            self.assertTrue(res_ok["regression_ok"])

    def test_strict_bool_refresh_available_and_source_session_id_guards(self):
        from unittest import mock

        from assertboard import html_report, repair, repair_source
        from assertboard.assertion import Report, Result, Verdict

        md = repair.render_markdown(
            {
                "case": "demo",
                "applied": ["P1"],
                "runtime_refresh": {"refreshed": "false", "reason": "offline"},
                "before": {"summary": {}},
                "after": {"summary": {}},
                "regression": {
                    "fixed": [],
                    "still_violated": [],
                    "new_violation": [],
                    "new_error": [],
                    "passed": False,
                },
            }
        )
        self.assertIn("**未**重新采集", md)
        self.assertNotIn("已重新采集", md)

        rep = Report(
            case="demo",
            generated_at="2027-01-01T00:00:00",
            results=[
                Result(
                    assertion_id="A-1",
                    kind="net_exists",
                    description="d",
                    verdict=Verdict.PASS,
                    evidence="e",
                    severity="info",
                )
            ],
        )
        with mock.patch.object(html_report, "_render_pcb_svg", return_value=("", {"available": "false"})):
            rendered = html_report.render_html(rep)
        self.assertNotIn('id="pcb-section"', rendered)

        with tempfile.TemporaryDirectory() as tmp:
            copy_dir = Path(tmp) / "copy"
            copy_dir.mkdir()
            (copy_dir / "demo.eprj3").write_text("{}", encoding="utf-8")
            script = Path(tmp) / "patch.js"
            script.write_text("void 0;", encoding="utf-8")
            steps_dir = Path(tmp) / "steps"
            steps_dir.mkdir()

            for bad_sid in (["bad"], "   ", 123):
                def _runner(cmd, timeout=0, _sid=bad_sid):
                    if "doctor" in cmd:
                        return ({"ok": True}, "")
                    if "open" in cmd:
                        return ({"ok": True, "value": {"sessionId": _sid}}, "")
                    return ({"ok": True}, "")

                with self.subTest(bad_sid=bad_sid):
                    ok, reason, _meta = repair_source._execute_live_source_patch(
                        copy_dir, script, steps_dir, _runner
                    )
                    self.assertFalse(ok)
                    self.assertIn("sessionId", reason)

    def test_cli_find_netlist_and_handlers_reject_directory_spoofs(self):
        import argparse
        import io
        from contextlib import redirect_stderr

        from assertboard import cli

        with tempfile.TemporaryDirectory() as tmp:
            case_dir = Path(tmp)
            exp = case_dir / "export"
            exp.mkdir()
            decoy_net = exp / "a-netlist.net"
            decoy_net.mkdir()
            self.assertEqual(cli._find_netlist(str(case_dir)), "")

            real_net = exp / "b-netlist.net"
            real_net.write_text("", encoding="utf-8")
            self.assertEqual(Path(cli._find_netlist(str(case_dir))), real_net)

            buf = io.StringIO()
            with redirect_stderr(buf):
                rc_gen = cli._cmd_generate(
                    argparse.Namespace(
                        case=str(case_dir),
                        netlist=str(decoy_net),
                        intent="",
                        intent_file="",
                    )
                )
            self.assertEqual(rc_gen, 2)
            self.assertIn("找不到网表文件", buf.getvalue())

            buf = io.StringIO()
            with redirect_stderr(buf):
                rc_q = cli._cmd_quality(
                    argparse.Namespace(
                        case=str(case_dir),
                        set=[f"s1={decoy_net}"],
                        work="",
                        json=None,
                        md=None,
                        no_default=True,
                    )
                )
            self.assertEqual(rc_q, 2)
            self.assertIn("断言集文件不存在", buf.getvalue())

            buf = io.StringIO()
            with redirect_stderr(buf):
                rc_cc = cli._cmd_crosscheck(
                    argparse.Namespace(
                        case=str(case_dir),
                        assertions=None,
                        reviewer=["openai/m1", "deepseek/m2"],
                        responses=str(decoy_net),
                    )
                )
            self.assertEqual(rc_cc, 2)
            self.assertIn("夹具文件不存在", buf.getvalue())

    def test_render_pcb_svg_guards_invalid_track_layer_malformed_points_and_pin_coords(self):
        from assertboard.assertion import Report, Result, Verdict, Violation
        from assertboard.evidence.pcb import (
            PcbArc,
            PcbBoard,
            PcbKeepout,
            PcbPour,
            PcbSilkMark,
            PcbTrack,
        )
        from assertboard.html_report import _render_pcb_svg

        board = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            outline_points=[(0.0, 0.0), (1000.0,), (1000.0, 1000.0)],  # type: ignore[list-item]
            keepouts=[
                PcbKeepout(
                    record_id="K1",
                    name="K1",
                    layer_id=1,
                    prohibit_types={"TRACK"},
                    polygons=[[(0.0, 0.0), None, (100.0, 100.0)]],  # type: ignore[list-item]
                )
            ],
            pours=[
                PcbPour(
                    net="GND",
                    layer_id=1,
                    record_id="P1",
                    polygons=[[(0.0, 0.0), (100.0,), (100.0, 100.0)]],  # type: ignore[list-item]
                )
            ],
            silk_marks=[
                PcbSilkMark(
                    kind="poly",
                    layer_id=3,
                    x_mil=0.0,
                    y_mil=0.0,
                    points=[(0.0, 0.0), (50.0,)],  # type: ignore[list-item]
                )
            ],
            tracks=[
                PcbTrack(net="OK", layer_id=1, width_mil=8.0, x1=0.0, y1=0.0, x2=500.0, y2=500.0),
                PcbTrack(net="BAD1", layer_id="bad", width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0),  # type: ignore[arg-type]
                PcbTrack(net="BAD2", layer_id=None, width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0),  # type: ignore[arg-type]
                PcbTrack(net="BAD3", layer_id=True, width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0),  # type: ignore[arg-type]
                PcbTrack(net="BAD4", layer_id=0, width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0),
            ],
            arcs=[
                PcbArc(net="BAD5", layer_id=True, width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0),  # type: ignore[arg-type]
                PcbArc(net="BAD6", layer_id="x", width_mil=8.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0),  # type: ignore[arg-type]
            ],
        )
        rep = Report(
            case="test",
            results=[
                Result(
                    assertion_id="A-1",
                    kind="net_exists",
                    description="test",
                    verdict=Verdict.FAIL,
                    violations=[
                        Violation(designator="U1", pcb_x_mm=True, pcb_y_mm="1.0"),  # type: ignore[arg-type]
                        Violation(designator="U2", pcb_x_mm=object(), pcb_y_mm="1.0"),  # type: ignore[arg-type]
                        Violation(designator="U3", pcb_x_mm="1e309", pcb_y_mm="1e309"),
                    ],
                )
            ],
        )
        svg, meta = _render_pcb_svg(board, rep)
        self.assertTrue(meta["available"])
        self.assertEqual([c["id"] for c in meta["layer_entries"]], [1, 2])
        self.assertEqual(meta["defect_pins"], 0)
        self.assertNotIn("BAD1", svg)
        self.assertNotIn("BAD5", svg)
        self.assertNotIn("inf", svg.lower())
        self.assertNotIn("nan", svg.lower())

    def test_diff_markdown_and_junit_fail_closed_on_non_bool_passed(self):
        from assertboard.diff import junit_for_diff, render_diff_markdown

        for bad_passed in ("false", "true", 1, 0, None):
            diff_obj = {
                "old": {"case": "old"},
                "new": {"case": "new"},
                "summary": {},
                "gate": {"policy": "new-fail", "passed": bad_passed, "rule": "test"},
                "buckets": {"new_fail": []},
            }
            with self.subTest(passed=repr(bad_passed)):
                md = render_diff_markdown(diff_obj)
                self.assertIn("**阻断**", md)
                self.assertNotIn("**通过**", md)
                xml_txt = junit_for_diff(diff_obj)
                self.assertIn('failures="1"', xml_txt)
                self.assertIn("GateBlocked", xml_txt)

        # Non-bool passed with non-empty new_fail bucket synthesizes NewRegression failure
        diff_with_fail = {
            "old": {"case": "old"},
            "new": {"case": "new"},
            "summary": {"new_fail": 1},
            "gate": {"policy": "new-fail", "passed": "false", "rule": "test"},
            "buckets": {
                "new_fail": [
                    {"id": "A-1", "kind": "net_exists", "description": "missing", "new_verdict": "FAIL"}
                ]
            },
        }
        xml_fail = junit_for_diff(diff_with_fail)
        self.assertIn('failures="1"', xml_fail)
        self.assertIn("NewRegression", xml_fail)

    def test_doctor_engine_and_preflight_strict_bool_status(self):
        from assertboard.assertion import Report, Result, Verdict
        from assertboard.doctor import render_doctor_text
        from assertboard.engine import render_markdown
        from assertboard.llm.preflight import render_probe_text

        for bad_bool in ("false", "true", 1, 0, None):
            with self.subTest(bad_bool=repr(bad_bool)):
                doc_txt = render_doctor_text(
                    {
                        "ok": bad_bool,
                        "cases": {"items": [{"case": "c1", "assertions": 1, "valid_json": bad_bool}]},
                    }
                )
                self.assertIn("总体状态: DEGRADED", doc_txt)
                self.assertIn("JSON无效", doc_txt)

                rep = Report(
                    case="c1",
                    results=[
                        Result(assertion_id="A1", kind="net_exists", description="d", verdict=Verdict.PASS)
                    ],
                    runtime_provenance={"available": bad_bool, "source": "archive"},
                )
                md = render_markdown(rep)
                self.assertIn("- 状态：不可用；", md)

                pf_txt = render_probe_text({"ok": bad_bool, "results": []})
                self.assertIn("总体状态: NOT_READY", pf_txt)

    def test_fetch_official_recursion_and_exp_upstream_duplicate_keys(self):
        import contextlib
        import importlib.util
        import io
        import json
        import pathlib
        import tempfile

        tools_dir = pathlib.Path(__file__).resolve().parents[1] / "tools"

        def _load_tool(name: str):
            spec = importlib.util.spec_from_file_location(f"{name}_test", tools_dir / f"{name}.py")
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        fetch_mod = _load_tool("fetch_official_4layer")
        with tempfile.TemporaryDirectory() as td:
            arch = pathlib.Path(td) / "ev.json"
            arch.write_text("[" * 1500 + "]" * 1500, encoding="utf-8")
            old_arch = fetch_mod.ARCHIVE
            fetch_mod.ARCHIVE = str(arch)
            try:
                buf = io.StringIO()
                with contextlib.redirect_stderr(buf):
                    rc = fetch_mod.verify(td)
            finally:
                fetch_mod.ARCHIVE = old_arch
            self.assertEqual(rc, 2)

        upstream_mod = _load_tool("exp_upstream_handoff")
        with self.assertRaises(ValueError):
            json.loads('{"a": 1, "a": 2}', object_pairs_hook=upstream_mod._unique_json_fields)

    def test_dry_run_definition_errors_cleans_tempfile_on_dump_error_and_respects_path_type(self):
        import json
        import pathlib
        import tempfile
        from unittest import mock
        from assertboard import engine
        from assertboard.llm import generate

        created_paths: list[str] = []
        orig_ntf = tempfile.NamedTemporaryFile

        def _tracking_ntf(*args, **kwargs):
            tf = orig_ntf(*args, **kwargs)
            created_paths.append(tf.name)
            return tf

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            case_dir = root / "case"
            case_dir.mkdir()
            # 1) Non-serializable object / NaN must not leak temp file
            for bad_val in (object(), float("nan")):
                with mock.patch("tempfile.NamedTemporaryFile", side_effect=_tracking_ntf):
                    errs = generate._dry_run_definition_errors(
                        {"project": {}, "assertions": [{"id": "A1", "bad": bad_val}]},
                        str(case_dir),
                    )
                self.assertEqual(errs, [])
            self.assertEqual(len(created_paths), 2)
            for p in created_paths:
                self.assertFalse(pathlib.Path(p).exists(), f"temp file leaked: {p}")

            # 2) Relative project.netlist skips decoy directory and resolves real file in parent
            (case_dir / "net.json").mkdir()
            real_net = root / "net.json"
            real_net.write_text("{}", encoding="utf-8")
            seen_netlist: list[str] = []

            def _fake_run_case(_case_dir: str, probe_path: str):
                probe = json.loads(pathlib.Path(probe_path).read_text(encoding="utf-8"))
                seen_netlist.append(probe["project"]["netlist"])
                from assertboard.assertion import Report
                return Report(case="test", results=[])

            with mock.patch.object(engine, "run_case", side_effect=_fake_run_case):
                errs2 = generate._dry_run_definition_errors(
                    {"project": {"netlist": "net.json"}, "assertions": []},
                    str(case_dir),
                )
            self.assertEqual(errs2, [])
            self.assertEqual(len(seen_netlist), 1)
            self.assertEqual(pathlib.Path(seen_netlist[0]).resolve(), real_net.resolve())

    def test_cli_watch_doctor_crosscheck_reject_bool_and_huge_numeric_args(self):
        import argparse
        import contextlib
        import io
        from unittest import mock

        from assertboard import cli, crosscheck

        # 1) _cmd_watch rejects bool, huge int, inf, and negative idle_timeout
        for bad in (True, 10**5000, float("inf"), -1.0):
            with self.subTest(watch_idle_timeout=type(bad).__name__):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli._cmd_watch(
                        argparse.Namespace(
                            inbox=".", assertions="a.json", output="out",
                            idle_timeout=bad, fail_on="new-fail",
                        )
                    )
                self.assertEqual(rc, 2)

        # 2) _cmd_doctor rejects bool, huge int, nan, and 0 timeout
        for bad in (True, 10**5000, float("nan"), 0):
            with self.subTest(doctor_timeout=type(bad).__name__):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = cli._cmd_doctor(
                        argparse.Namespace(
                            no_eda=True, cases_root=None, timeout=bad, json=False,
                        )
                    )
                self.assertEqual(rc, 2)

        # 3) _cmd_crosscheck rejects bool and float workers
        with mock.patch.object(crosscheck, "parse_reviewers", return_value=[object()]):
            for bad in (True, False, 1.5, -1):
                with self.subTest(crosscheck_workers=repr(bad)):
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        rc = cli._cmd_crosscheck(
                            argparse.Namespace(
                                case="cases/breath-led",
                                reviewer=["mock:a"],
                                responses=None,
                                ids=None,
                                workers=bad,
                            )
                        )
                    self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
