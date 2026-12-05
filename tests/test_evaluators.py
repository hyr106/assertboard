"""求值器通用行为测试：重点是「不静默降级」。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

起因：模型生成的 production_file 断言使用 magic="504b0304"（十六进制串），
而求值器当时只认 "zip" / "json"。两个分支都不匹配，魔数与条目校验被静默跳过，
断言退化成「文件存在」检查——损坏的 Gerber 也能 PASS。
这类失败不会报错、不会出现在报告里，只能靠对抗性验证发现。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")
NETLIST = os.path.join(CASE, "export", "breath-led-netlist.net")
EXPORT = os.path.join(CASE, "export")
GERBER = "breath-led-gerber.zip"


def _assertion(kind: str, params: dict) -> Assertion:
    return Assertion.from_dict({"id": "T", "kind": kind, "description": "测试", "params": params})


class TestProductionFileMagic(unittest.TestCase):
    def setUp(self):
        self.ctx = Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT)

    def _run(self, **params):
        return evaluate(_assertion("production_file", {"file": GERBER, **params}), self.ctx)

    def test_keyword_zip(self):
        self.assertEqual(self._run(magic="zip").verdict, Verdict.PASS)

    def test_hex_magic_accepted(self):
        """十六进制魔数串必须真正生效，而不是被静默忽略。"""
        r = self._run(magic="504b0304")
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_hex_magic_detects_corruption(self):
        """用十六进制魔数时，损坏的文件必须 FAIL。"""
        tmp = tempfile.mkdtemp(prefix="assertboard-magic-")
        try:
            for name in os.listdir(EXPORT):
                shutil.copy(os.path.join(EXPORT, name), os.path.join(tmp, name))
            path = os.path.join(tmp, GERBER)
            with open(path, "rb") as f:
                data = bytearray(f.read())
            data[0:4] = b"PK\x05\x06"
            with open(path, "wb") as f:
                f.write(bytes(data))

            ctx = Context(case_dir=CASE, netlist_path=NETLIST, export_dir=tmp)
            r = evaluate(_assertion("production_file", {"file": GERBER, "magic": "504b0304"}), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL, "损坏的 Gerber 必须被十六进制魔数校验拦下")

            r2 = evaluate(_assertion("production_file", {"file": GERBER, "magic": "zip"}), ctx)
            self.assertEqual(r2.verdict, Verdict.FAIL, "关键字写法同样要拦下")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unknown_magic_is_error_not_silent_pass(self):
        """无法识别的 magic 取值必须 ERROR，不能静默跳过校验。"""
        r = self._run(magic="application/zip")
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("magic", r.note)

    def test_no_magic_skips_check(self):
        """不填 magic 时只做存在性与大小检查，不报错。"""
        self.assertEqual(self._run().verdict, Verdict.PASS)

    def test_missing_file_fails(self):
        r = evaluate(_assertion("production_file", {"file": "not-exist.zip", "magic": "zip"}), self.ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_require_layers(self):
        self.assertEqual(self._run(magic="zip", require_layers=["gtl", "gbl"]).verdict, Verdict.PASS)
        self.assertEqual(self._run(magic="zip", require_layers=["nonexistent"]).verdict, Verdict.FAIL)


if __name__ == "__main__":
    unittest.main()
