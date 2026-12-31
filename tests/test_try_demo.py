"""评委与社区 3 分钟体验包脚本测试（tools/try_demo.py）。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
SCRIPT = os.path.join(REPO, "tools", "try_demo.py")


class TryDemoTest(unittest.TestCase):
    def test_generates_index_and_four_offline_reports(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ab-try-demo-") as td:
            out_dir = Path(td) / "demo"
            proc = subprocess.run(
                [sys.executable, SCRIPT, "--out", str(out_dir)],
                cwd=REPO,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            expected = (
                "index.html",
                "01-breath-led-report.html",
                "02-power-snapshot-report.html",
                "03-upstream-diff-report.html",
                "04-eight-layer-hs-report.html",
                "05-official-6layer-gate.html",
            )
            for name in expected:
                p = out_dir / name
                self.assertTrue(p.is_file() and p.stat().st_size > 200, f"缺失或过小: {name}")
                text = p.read_text(encoding="utf-8")
                self.assertNotIn("https://cdn", text)
                self.assertNotIn("<script src=", text)
            gate_html = (out_dir / "05-official-6layer-gate.html").read_text(encoding="utf-8")
            self.assertIn("P6-04", gate_html)
            self.assertNotIn('阻断断言：<span class="sub">无</span>', gate_html)

    def test_rejects_output_inside_cases(self) -> None:
        proc = subprocess.run(
            [sys.executable, SCRIPT, "--out", os.path.join(REPO, "cases", "bad-demo-dir")],
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(REPO, "cases", "bad-demo-dir")))


if __name__ == "__main__":
    unittest.main()
