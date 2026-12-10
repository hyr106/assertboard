"""提交前自检脚本的回归测试。

锁住两件事：
1. 当前仓库必须通过静态自检（文件齐全、话题标签在、验收表 A1–A4 在）；
2. 缺文件/缺话题时必须**报 FAIL**，不能因为「检查项没实现」而静默通过。
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

def _load_checker():
    path = os.path.join(ROOT, "tools", "check_submission.py")
    spec = importlib.util.spec_from_file_location("check_submission", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

class TestSubmissionChecklist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_checker()

    def test_repository_passes_static_checks(self):
        checks = self.mod.collect(ROOT, run_cases=False)
        failed = [(n, d) for n, ok, d in checks if not ok]
        self.assertEqual(failed, [], f"静态自检未通过: {failed}")

    def test_missing_files_fail_loudly(self):
        with tempfile.TemporaryDirectory(prefix="assertboard-submit-") as work:
            checks = self.mod.collect(work, run_cases=False)
            failed = [n for n, ok, _d in checks if not ok]
        # README/LICENSE/pyproject/验收表/CI 全缺，必须全部报失败
        self.assertGreaterEqual(len(failed), 5)

    def test_missing_hashtag_fails(self):
        with tempfile.TemporaryDirectory(prefix="assertboard-submit-") as work:
            with open(os.path.join(work, "README.md"), "w", encoding="utf-8") as f:
                f.write("# 无话题标签的项目\n")
            checks = self.mod.check_readme(work)
        hashtag = next(c for c in checks if "话题标签" in c[0])
        self.assertFalse(hashtag[1])

if __name__ == "__main__":
    unittest.main()
