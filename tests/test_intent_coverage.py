"""意图→断言覆盖率评测测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.intent_coverage import (  # noqa: E402
    base_heading,
    evaluate_intent_coverage,
    normalize_heading,
    parse_intent_sections,
    render_intent_coverage_markdown,
)

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


class IntentCoverageTest(unittest.TestCase):
    def _write_case(self, root: str, intent: str, assertions: list[dict]) -> None:
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "intent.md"), "w", encoding="utf-8") as f:
            f.write(intent)
        with open(os.path.join(root, "assertions.json"), "w", encoding="utf-8") as f:
            json.dump({"assertions": assertions}, f, ensure_ascii=False)

    def test_heading_normalization_and_base(self):
        self.assertEqual(normalize_heading("6. DFM 与生产交付意图（dfm-prod-min 专项断言）"), "DFM与生产交付意图（dfm-prod-min专项断言）")
        self.assertEqual(base_heading(normalize_heading("6. DFM 与生产交付意图（dfm-prod-min 专项断言）")), "DFM与生产交付意图")
        self.assertEqual(normalize_heading("**上拉**"), "上拉")
        self.assertEqual(normalize_heading(None), "")
        self.assertEqual(normalize_heading(123), "")
        self.assertEqual(base_heading(None), "")
        bom_secs = parse_intent_sections("\ufeff## 1. 电气意图\n正文\n## 2. 去耦\n")
        self.assertEqual([s["title"] for s in bom_secs], ["1. 电气意图", "2. 去耦"])
        with self.assertRaises(ValueError):
            parse_intent_sections(None)

    def test_parse_sections_and_table_subitems(self):
        intent = "# 标题\n\n## 1. 电气意图\n\n| 项 | 要求 |\n|---|---|\n| **上拉** | 4.7kΩ |\n| 去耦 | 100nF |\n\n## 2. 其他（说明）\n\n正文\n"
        secs = parse_intent_sections(intent)
        self.assertEqual([s["title"] for s in secs], ["1. 电气意图", "2. 其他（说明）"])
        self.assertEqual([sub["label"] for sub in secs[0]["subitems"]], ["上拉", "去耦"])

    def test_coverage_counts_heading_base_and_subitems(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "demo")
            intent = (
                "# demo\n\n## 1. 电气意图\n\n| 项 | 要求 |\n|---|---|\n"
                "| **上拉** | 4.7k |\n| 去耦 | 100n |\n\n"
                "## 6. DFM 交付（专项）\n\n正文\n\n## 3. I2C 上拉与去耦\n\n| 项 | 要求 |\n|---|---|\n| 去耦电容 | 100nF |\n"
            )
            assertions = [
                {"id": "A1", "kind": "component_value", "description": "上拉", "source": "intent.md「上拉」"},
                {"id": "A2", "kind": "component_value", "description": "DFM", "source": "intent.md「DFM 交付」"},
                {"id": "A3", "kind": "not_a_kind", "description": "无依据", "source": "会议纪要"},
            ]
            self._write_case(case, intent, assertions)
            rep = evaluate_intent_coverage(case)
            s = rep["summary"]
            self.assertEqual(s["intent_sections"], 3)
            self.assertEqual(s["covered_sections"], 2)
            self.assertEqual(s["uncovered_sections"], ["3. I2C 上拉与去耦"])
            self.assertEqual(s["table_subitems"], 3)
            self.assertEqual(s["covered_subitems"], 1)
            self.assertEqual(s["traceable_assertions"], 2)
            self.assertEqual(s["unknown_kinds"], {"not_a_kind": 1})
            self.assertEqual(
                [(u["section"], u["label"]) for u in s["uncovered_subitems"]],
                [("1. 电气意图", "去耦"), ("3. I2C 上拉与去耦", "去耦电容")],
            )
            uncovered_sec = next(r for r in rep["sections"] if not r["covered"])
            self.assertTrue(uncovered_sec["uncovered_subitems"])
            self.assertIn("i2c_pullup_bus_integrity", uncovered_sec["suggested_kinds"])
            md = render_intent_coverage_markdown(rep)
            self.assertIn("未覆盖章节", md)
            self.assertIn("3. I2C 上拉与去耦", md)
            self.assertIn("未覆盖表格细项", md)
            self.assertIn("可参考 kind", md)

    def test_duplicate_heading_subitems_do_not_leak_hits(self):
        """重复章节标题下，仅命中其中一节的细项不得把另一节也标成已覆盖。"""
        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "demo")
            intent = (
                "## 1. 电气意图\n\n| 项 | 要求 |\n|---|---|\n| 上拉 | 4.7k |\n\n"
                "## 1. 电气意图\n\n| 项 | 要求 |\n|---|---|\n| 去耦 | 100n |\n"
            )
            assertions = [
                {"id": "A1", "kind": "component_value", "description": "上拉", "source": "intent.md「上拉」"},
            ]
            self._write_case(case, intent, assertions)
            rep = evaluate_intent_coverage(case)
            self.assertEqual(rep["summary"]["intent_sections"], 2)
            self.assertEqual(rep["summary"]["covered_sections"], 1)
            self.assertEqual(rep["sections"][0]["assertion_ids"], ["A1"])
            self.assertEqual(rep["sections"][1]["assertion_ids"], [])
            self.assertEqual(rep["summary"]["table_subitems"], 2)
            self.assertEqual(rep["summary"]["covered_subitems"], 1)

    def test_real_case_and_cli(self):
        from assertboard.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            out_json = os.path.join(tmp, "cov.json")
            out_md = os.path.join(tmp, "cov.md")
            code = main([
                "intent-coverage", os.path.join(REPO, "cases", "dfm-prod-min"),
                "--json", out_json, "--md", out_md,
            ])
            self.assertEqual(code, 0)
            with open(out_json, encoding="utf-8") as f:
                saved = json.load(f)
            self.assertGreaterEqual(saved["summary"]["covered_sections"], 5)
            self.assertIn("DFM 与生产交付意图", " ".join(r["title"] for r in saved["sections"]))
            self.assertTrue(os.path.exists(out_md))

    def test_source_matching_ignores_all_whitespace_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "demo")
            intent = "## 1. I2C 上拉与去耦\n\n正文\n"
            assertions = [
                {
                    "id": "A1",
                    "kind": "i2c_pullup_bus_integrity",
                    "description": "上拉",
                    "source": "intent.md「I2C\t上拉 与\n去耦」",
                },
            ]
            self._write_case(case, intent, assertions)
            rep = evaluate_intent_coverage(case)
            self.assertEqual(rep["summary"]["covered_sections"], 1)
            self.assertEqual(rep["summary"]["traceable_assertions"], 1)

    def test_escaped_pipe_in_table_label_and_markdown_cells(self):
        intent = "## 1. A|B 标题\n\n| 项 | 要求 |\n|---|---|\n| **上拉\\|强** | 4.7k |\n"
        secs = parse_intent_sections(intent)
        self.assertEqual([sub["label"] for sub in secs[0]["subitems"]], ["上拉|强"])
        with tempfile.TemporaryDirectory() as tmp:
            case = os.path.join(tmp, "demo")
            self._write_case(case, intent, [
                {"id": "A1", "kind": "component_value", "description": "x", "source": "intent.md 其他"},
            ])
            md = render_intent_coverage_markdown(evaluate_intent_coverage(case))
        self.assertIn("A\\|B 标题", md)
        self.assertIn("上拉\\|强", md)
        self.assertNotIn("| 1. A|B 标题 |", md)

    def test_tilde_and_long_fences_hide_headings_until_matching_close(self):
        intent = (
            "## 1. 真实章节\n\n"
            "~~~markdown\n## 不是章节\n~~~\n\n"
            "````\n## 也不是章节\n```\n仍在围栏内\n````\n"
            "## 2. 另一章节\n"
        )
        secs = parse_intent_sections(intent)
        self.assertEqual([s["title"] for s in secs], ["1. 真实章节", "2. 另一章节"])

    def test_malformed_or_empty_assertion_sets_are_rejected(self):
        from assertboard.cli import main
        from assertboard.intent_coverage import load_assertions

        payloads = [
            [],
            {},
            {"assertions": []},
            {"assertions": "oops"},
            {"assertions": ["not-a-dict"]},
            {"assertions": [{"id": " ", "kind": "k"}]},
            {"assertions": [{"id": "A", "kind": "k"}, {"id": "A", "kind": "k"}]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, payload in enumerate(payloads):
                path = os.path.join(tmp, f"bad{idx}.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                with self.assertRaises(ValueError):
                    load_assertions(path)

            case = os.path.join(tmp, "case")
            os.makedirs(case)
            with open(os.path.join(case, "intent.md"), "w", encoding="utf-8") as f:
                f.write("## 1. 电气意图\n\n正文\n")
            with open(os.path.join(case, "assertions.json"), "w", encoding="utf-8") as f:
                json.dump({"assertions": []}, f)
            with self.assertRaises(ValueError):
                evaluate_intent_coverage(case)
            self.assertEqual(main(["intent-coverage", case]), 2)

        from unittest import mock

        with self.assertRaises(ValueError):
            load_assertions(0)
        with self.assertRaises(ValueError):
            evaluate_intent_coverage(123)

        # 批次 AG：Windows 记事本带 BOM 的 intent.md / assertions.json 均能正确识别首章节
        with tempfile.TemporaryDirectory() as tmp2:
            ic_dir = os.path.join(tmp2, "bom-case")
            os.makedirs(ic_dir)
            with open(os.path.join(ic_dir, "intent.md"), "wb") as f:
                f.write(b"\xef\xbb\xbf" + "## 1. 电气意图\n\n正文\n\n## 2. 去耦电容\n".encode("utf-8"))
            with open(os.path.join(ic_dir, "assertions.json"), "wb") as f:
                f.write(b"\xef\xbb\xbf" + json.dumps({
                    "assertions": [{"id": "A", "kind": "manual_confirm", "source": "intent.md 1. 电气意图"}]
                }).encode("utf-8"))
            cov_bom = evaluate_intent_coverage(ic_dir)
            self.assertEqual(cov_bom["summary"]["intent_sections"], 2)
            self.assertEqual(cov_bom["summary"]["covered_sections"], 1)
            self.assertEqual(cov_bom["summary"]["traceable_assertions"], 1)

            # 非字符串 source（如 dict）不得 str(dict) 后虚假匹配章节、虚增可追溯率
            with open(os.path.join(ic_dir, "assertions.json"), "w", encoding="utf-8") as f:
                json.dump({"assertions": [{"id": "A", "kind": "manual_confirm", "source": {"ref": "1. 电气意图"}}]}, f)
            cov_dict_src = evaluate_intent_coverage(ic_dir)
            self.assertEqual(cov_dict_src["summary"]["traceable_assertions"], 0)
            self.assertEqual(cov_dict_src["summary"]["source_trace_rate"], 0.0)
            self.assertEqual(cov_dict_src["summary"]["covered_sections"], 0)

            # kind 推荐函数异常时只降级提示，不影响覆盖率统计
            with mock.patch("assertboard.llm.prompt.recommend_kinds_for_intent", side_effect=RuntimeError("boom")):
                cov_rec_fallback = evaluate_intent_coverage(ic_dir)
            self.assertEqual(cov_rec_fallback["summary"]["intent_sections"], 2)
            for sec_row in cov_rec_fallback["sections"]:
                self.assertEqual(sec_row["suggested_kinds"], [])
            render_intent_coverage_markdown(cov_rec_fallback).encode("utf-8")

    def test_non_utf8_intent_and_assertions_report_clear_errors(self):
        from assertboard.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            intent = os.path.join(tmp, "intent.md")
            assertions = os.path.join(tmp, "assertions.json")
            with open(intent, "wb") as f:
                f.write(b"\xff\xfenot-utf8")
            with open(assertions, "w", encoding="utf-8") as f:
                json.dump({"assertions": [{"id": "A", "kind": "component_present"}]}, f)
            with self.assertRaisesRegex(ValueError, "设计意图文件不可读"):
                evaluate_intent_coverage(tmp)
            self.assertEqual(main(["intent-coverage", tmp]), 2)
            with open(intent, "w", encoding="utf-8") as f:
                f.write("## 1. 电气意图\n\n正文\n")
            with open(assertions, "wb") as f:
                f.write(b"\xff\xfenot-utf8")
            with self.assertRaisesRegex(ValueError, "断言集不可读"):
                evaluate_intent_coverage(tmp)
            self.assertEqual(main(["intent-coverage", tmp]), 2)

    def test_missing_files_raise_or_return_2(self):
        from assertboard.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                evaluate_intent_coverage(tmp)
            self.assertEqual(main(["intent-coverage", tmp]), 2)


if __name__ == "__main__":
    unittest.main()