"""BOM 封装 vs 网表封装交叉验证测试（bom_footprint_match）。

为什么需要这个求值器
--------------------
规划点名的缺陷类别里有「封装与 BOM 不匹配」。案例 3 的注入实验（E03）实测
**未检出**——引擎当时只有 `bom_netlist_match`（比器件集合），没有封装比对能力。
这是引擎能力缺口，不是断言集盲区，因此补求值器而不是补断言。

为什么不能直接比字符串
----------------------
BOM 用封装库全名（`R0603`、`SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL`），
网表用简称（`0603`、`SOIC-8`）。直接比会让每个器件都误报 FAIL。
因此只比对两套命名体系里语义一致的部分：尺寸码与 IC 封装族+引脚数。

测试立场
--------
- 必须有能触发 FAIL 的用例（只测 PASS 等于没测判定逻辑）
- 无法跨来源比较的器件**不得**被判为一致（默认 UNVERIFIABLE）
- token 提取不得把不同封装误判成相同（0402 vs 0603 必须可区分）
"""

from __future__ import annotations

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, _footprint_tokens, evaluate  # noqa: E402

CASE3 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "i2c-pullup-min")
NETLIST3 = os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net")
EXPORT3 = os.path.join(CASE3, "export")


def make_ctx() -> Context:
    return Context(case_dir=CASE3, netlist_path=NETLIST3, export_dir=EXPORT3)


def assertion(params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict(
        {"id": aid, "kind": "bom_footprint_match", "description": "测试", "params": params}
    )


class TestTokenExtraction(unittest.TestCase):
    """token 提取必须只取语义一致的部分。"""

    def test_size_code_from_library_full_name(self):
        self.assertEqual(_footprint_tokens("R0603")[0], {"0603"})
        self.assertEqual(_footprint_tokens("C0402")[0], {"0402"})

    def test_size_code_from_short_name(self):
        self.assertEqual(_footprint_tokens("0603")[0], {"0603"})

    def test_ic_package_with_pin_count(self):
        self.assertEqual(_footprint_tokens("SOIC-8")[1], {"SOIC-8"})
        self.assertEqual(
            _footprint_tokens("SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL")[1], {"SOIC-8"}
        )

    def test_different_sizes_are_distinguishable(self):
        """0402 与 0603 必须可区分——否则 E03 这类缺陷永远检不出。"""
        self.assertNotEqual(_footprint_tokens("R0402")[0], _footprint_tokens("0603")[0])

    def test_ic_pin_count_is_part_of_token(self):
        """SOIC-8 与 SOIC-16 必须可区分。"""
        self.assertNotEqual(_footprint_tokens("SOIC-8")[1], _footprint_tokens("SOIC-16")[1])

    def test_connector_yields_no_comparable_token(self):
        """连接器命名两套体系完全不同，不得硬凑出可比较 token。"""
        sizes, ics = _footprint_tokens("CONN-TH_4P-P2.50-XH2.54-4P")
        self.assertEqual(sizes, set())
        self.assertEqual(ics, set())

    def test_size_code_not_matched_inside_longer_digits(self):
        """`1206` 不应从 `12065` 这类数字串里被误提取。"""
        self.assertEqual(_footprint_tokens("X12065Y")[0], set())

    def test_empty_footprint(self):
        self.assertEqual(_footprint_tokens(""), (set(), set()))


class TestBomFootprintMatch(unittest.TestCase):
    """求值器判定行为。"""

    def test_case3_comparable_parts_pass(self):
        """案例 3 原始数据：R1/R2/C1/U1 封装一致。"""
        r = evaluate(assertion({"designators": ["R1", "R2", "C1", "U1"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)
        self.assertIn("4", r.evidence)
        # BOM 中夹带的空位号行不能被静默跳过；同组有效器件仍全部匹配也应 FAIL
        ctx = make_ctx()
        blank = copy.copy(ctx.bom()[0])
        blank.designator = ""
        ctx._bom = [*ctx.bom(), blank]
        r_blank = evaluate(assertion({"designators": ["R1", "R2", "C1", "U1"]}), ctx)
        self.assertEqual(r_blank.verdict, Verdict.FAIL, r_blank.evidence)
        self.assertTrue(any(v.actual == "位号为空" for v in r_blank.violations))

    def test_uncomparable_part_is_not_silently_passed(self):
        """J1 的封装两套命名无法比较 → 不得判为一致。"""
        r = evaluate(assertion({"designators": ["J1"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("J1", r.note)

    def test_all_parts_default_is_unverifiable(self):
        """缺省检查全部时含 J1，必须 UNVERIFIABLE 而非 PASS。"""
        r = evaluate(assertion({}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("J1", r.note)

    def test_allow_uncomparable_opt_in(self):
        """显式放行后才是 PASS，且证据必须写明放行了几个。"""
        r = evaluate(assertion({"allow_uncomparable": True}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("无法比较", r.evidence)

    def test_mismatched_size_is_fail(self):
        """把网表侧封装改成 0402，与 BOM 的 R0603 不一致 → FAIL。"""
        ctx = make_ctx()
        comp = ctx.netlist.by_designator("R1")
        comp.supplier_footprint = "0402"
        r = evaluate(assertion({"designators": ["R1"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 1)
        v = r.violations[0]
        self.assertEqual(v.designator, "R1")
        self.assertIn("尺寸码", v.detail)
        # 重复 BOM 行封装互相冲突时，不能由最后一行的字典覆盖决定 PASS/FAIL
        ctx = make_ctx()
        rows = ctx.bom()
        conflict = copy.copy(next(row for row in rows if "R1" in row.designator))
        conflict.footprint = "R0402"
        ctx._bom = [*rows, conflict]
        r = evaluate(assertion({"designators": ["R1"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertTrue(
            any(v.designator == "R1" and "封装字段互相冲突" in v.detail for v in r.violations)
        )

    def test_mismatched_ic_package_is_fail(self):
        """IC 封装引脚数不一致 → FAIL。"""
        ctx = make_ctx()
        ctx.netlist.by_designator("U1").supplier_footprint = "SOIC-16"
        r = evaluate(assertion({"designators": ["U1"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("IC 封装", r.violations[0].detail)

    def test_fail_takes_precedence_over_uncomparable(self):
        """同时存在 FAIL 与无法比较的器件时，必须报 FAIL（不能被降级掩盖）。"""
        ctx = make_ctx()
        ctx.netlist.by_designator("R1").supplier_footprint = "0402"
        r = evaluate(assertion({}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_designators_must_be_list(self):
        r = evaluate(assertion({"designators": "R1"}), make_ctx())
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_missing_bom_is_error(self):
        ctx = Context(case_dir=CASE3, netlist_path=NETLIST3, export_dir="/nonexistent-dir")
        r = evaluate(assertion({}), ctx)
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_unknown_designator_requires_confirmation(self):
        r = evaluate(assertion({"designators": ["R99"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("网表未找到指定器件：R99", r.note)

    def test_partly_unknown_scope_requires_confirmation(self):
        r = evaluate(assertion({"designators": ["R1", "R99"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("比对 1 个器件封装一致", r.note)
        self.assertIn("R99", r.note)

    def test_blank_bom_footprint_is_uncomparable_not_silently_skipped(self):
        """BOM 位号存在但封装字段为空时，不得当作「缺位号」静默跳过而误判 PASS。"""
        from assertboard.evidence.production import BomRow

        ctx = make_ctx()
        ctx._bom = [
            BomRow(
                designator="R1", value="", footprint="", supplier_part="",
                manufacturer_part="", quantity="1",
            )
        ]
        r = evaluate(assertion({"designators": ["R1"]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("R1", r.note)
        self.assertIn("BOM 封装字段为空", r.note)
        r_allow = evaluate(assertion({"designators": ["R1"], "allow_uncomparable": True}), ctx)
        self.assertEqual(r_allow.verdict, Verdict.UNVERIFIABLE, r_allow.evidence)

    def test_allow_uncomparable_requires_some_comparison(self):
        r = evaluate(assertion({"designators": ["J1"], "allow_uncomparable": True}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("可比对 0 个", r.note)

        # 批次 AR 核验（对应 bom_footprint_match 真空通过/属性缺失规则）：
        # 1) 范围内位号在 BOM 整行缺失（bom_missing 覆盖全部范围 -> compared=0）时，
        #    即便显式设置 allow_uncomparable=True 也必须 UNVERIFIABLE，绝不真空 PASS。
        ctx = make_ctx()
        ctx._bom = [row for row in ctx.bom() if "R1" not in row.designator]
        r_missing_bom = evaluate(assertion({"designators": ["R1"]}), ctx)
        self.assertEqual(r_missing_bom.verdict, Verdict.UNVERIFIABLE)
        self.assertNotEqual(r_missing_bom.verdict, Verdict.PASS)
        r_missing_allow = evaluate(assertion({"designators": ["R1"], "allow_uncomparable": True}), ctx)
        self.assertEqual(r_missing_allow.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("BOM 缺位号 1 个", r_missing_allow.evidence + r_missing_allow.note)
        # 2) 两侧都提取不出共同可比较 token 时不因 allow_uncomparable 而判 PASS。
        r_uncomp_allow = evaluate(assertion({"designators": ["J1"], "allow_uncomparable": True}), make_ctx())
        self.assertEqual(r_uncomp_allow.verdict, Verdict.UNVERIFIABLE)


class TestEvidenceGranularity(unittest.TestCase):
    """2026-12-06：PASS 证据必须给出两侧取值与逐器件明细。

    起因：PASS 项抽样（`--ids B1-15c`）里两个 deepseek 模型判 `UNVERIFIABLE`，
    理由是「证据仅为一句『比对 18 个器件封装一致』，未给出 BOM 与网表两侧的封装字段
    实际取值，也未列出逐器件的比对明细」。加细后必须能被独立复核。
    """

    def test_pass_evidence_lists_both_sides_per_device(self):
        r = evaluate(assertion({"designators": ["R1", "R2", "C1", "U1"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("逐器件明细：", r.evidence)
        self.assertIn("R1 网表'0603'/BOM'R0603'→尺寸码 0603 一致", r.evidence)
        self.assertIn("C1 网表'0603'/BOM'C0603'→尺寸码 0603 一致", r.evidence)
        self.assertIn(
            "U1 网表'SOIC-8'/BOM'SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL'→IC 封装 SOIC-8 一致",
            r.evidence,
        )

    def test_pass_evidence_states_comparison_basis(self):
        """必须写明只比 token、不比完整字符串——否则复核者会把命名差异当成不一致。"""
        r = evaluate(assertion({"designators": ["R1", "U1"]}), make_ctx())
        self.assertIn("只比两侧命名体系语义一致的部分", r.evidence)
        self.assertIn("不直接比完整字符串", r.evidence)

    def test_pass_evidence_reports_counts(self):
        r = evaluate(assertion({"designators": ["R1", "R2", "C1", "U1"]}), make_ctx())
        self.assertIn("范围 4 个器件，可比对 4 个，一致 4 个，差异 0 项，无法比较 0 个", r.evidence)

    def test_fail_evidence_marks_the_diff_device(self):
        ctx = make_ctx()
        ctx.netlist.by_designator("R1").supplier_footprint = "0402"
        r = evaluate(assertion({"designators": ["R1"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("差异 1 项", r.evidence)
        self.assertIn("R1 网表'0402'/BOM'R0603'→不一致", r.evidence)

    def test_empty_scope_is_visible_in_evidence(self):
        """空范围需要人工确认，并在说明中列明实际比较数量。"""
        r = evaluate(assertion({"designators": []}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("范围 0 个器件", r.note)
        self.assertIn("逐器件明细：（无器件进入比对）", r.note)

    def test_detail_omitted_when_over_threshold(self):
        from assertboard.evaluators import _bom_footprint_evidence_text

        lines = [f"R{i} 网表'0603'/BOM'R0603'→尺寸码 0603 一致" for i in range(31)]
        ev = _bom_footprint_evidence_text(
            head="比对 31 个器件封装一致",
            scope_count=31,
            bom_missing=[],
            compared=31,
            diff_count=0,
            uncomparable_count=0,
            detail_lines=lines,
        )
        self.assertIn("逐器件明细未附（31 个器件 > 阈值 30）", ev)
        self.assertNotIn("逐器件明细：R0", ev)

    def test_bom_missing_is_counted_not_silently_dropped(self):
        from assertboard.evaluators import _bom_footprint_evidence_text

        ev = _bom_footprint_evidence_text(
            head="比对 1 个器件封装一致",
            scope_count=3,
            bom_missing=["J1", "J2"],
            compared=1,
            diff_count=0,
            uncomparable_count=0,
            detail_lines=["R1 网表'0603'/BOM'R0603'→尺寸码 0603 一致"],
        )
        self.assertIn("BOM 缺位号 2 个", ev)
        self.assertIn("J1、J2", ev)
        self.assertIn("属 bom_netlist_match 职责", ev)


if __name__ == "__main__":
    unittest.main()
