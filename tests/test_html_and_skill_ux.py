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
            self.assertIn("section_coverage_rate", data["intent_coverage"])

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


if __name__ == "__main__":
    unittest.main()
