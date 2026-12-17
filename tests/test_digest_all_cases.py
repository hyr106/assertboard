"""全案例盲审摘要完整性守护：可生成、不泄露判定/断言编号、不含本机绝对路径。"""

from __future__ import annotations

import json
import os
import re
import unittest

from assertboard.crosscheck import CrosscheckError, build_blind_digest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASES = os.path.join(ROOT, "cases")


def _case_dirs() -> list[tuple[str, str, dict]]:
    out: list[tuple[str, str, dict]] = []
    for name in sorted(os.listdir(CASES)):
        case_dir = os.path.join(CASES, name)
        ap = os.path.join(case_dir, "assertions.json")
        if not os.path.isfile(ap):
            continue
        with open(ap, encoding="utf-8") as f:
            meta = json.load(f)
        out.append((name, case_dir, meta))
    return out


class TestAllCasesBlindDigest(unittest.TestCase):
    def test_digest_coverage_and_no_leakage_for_all_local_cases(self):
        local_count = 0
        external_count = 0
        for name, case_dir, meta in _case_dirs():
            project = meta.get("project") if isinstance(meta.get("project"), dict) else {}
            is_external = bool(project.get("external_project") or project.get("runtime_only"))
            if is_external:
                external_count += 1
                with self.assertRaises(CrosscheckError) as cm:
                    build_blind_digest(case_dir, meta.get("project"))
                self.assertIn("盲审模式需要本地工程事实", str(cm.exception), name)
                continue
            local_count += 1
            with self.subTest(case=name):
                digest = build_blind_digest(case_dir, meta.get("project"))
                self.assertGreater(len(digest), 500)
                self.assertLess(len(digest), 120000)
                self.assertIn("工程数据摘要", digest)
                # 盲审摘要不得含判定词或断言集元数据
                for token in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
                    self.assertNotIn(token, digest)
                # 不得泄露该案例任何断言编号
                for assertion in meta.get("assertions", []):
                    aid = str(assertion.get("id", ""))
                    if aid:
                        self.assertNotIn(aid, digest)
                # 不得把本机或用户目录绝对路径带进盲审摘要
                self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", digest), name)
                self.assertNotIn("/Users/", digest)
                self.assertNotIn("/home/", digest)
        self.assertGreaterEqual(local_count, 9)
        self.assertGreaterEqual(external_count, 2)

    def test_external_cases_are_explicitly_unsupported_not_silently_empty(self):
        for name, case_dir, meta in _case_dirs():
            project = meta.get("project") if isinstance(meta.get("project"), dict) else {}
            if not (project.get("external_project") or project.get("runtime_only")):
                continue
            with self.subTest(case=name):
                with self.assertRaises(CrosscheckError):
                    build_blind_digest(case_dir, meta.get("project"))


if __name__ == "__main__":
    unittest.main()