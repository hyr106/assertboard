"""PCB 实际封装断言测试（pcb_component_footprint）。

为什么需要这个求值器
--------------------
真实交叉验证（docs/crosscheck-runs/）里，复核员 `gpt-6.2-sol` 对案例 1 的
`B1-4b`（R7 封装 0402 ≠ 意图 0603）答 UNVERIFIABLE，理由是：证据只显示**器件库**
的封装属性，没有显示 **PCB 实际分配**的封装。该异议技术上成立——
`component_footprint` 读的是网表 `Supplier Footprint`（库声明），
而板上真正用的封装由 PCB 器件的 `footprint_uuid` 决定，两者可能不一致。

本测试同时锁住解析器行为：`load_pcb` 必须把封装文档的 `META.title` 抽成
`footprint_names`，否则该断言会退化成永远 UNVERIFIABLE。

测试立场
--------
- 必须有能触发 FAIL 的用例（只测 PASS 等于没测判定逻辑）
- 无法提取可比 token 时**不得**判为一致（UNVERIFIABLE，不伪装 PASS）
- 板上封装取不到时**不得**用库属性顶替（那正是本断言要修的口径问题）
"""

from __future__ import annotations

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence.pcb import load_pcb  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases")
CASE1 = os.path.join(ROOT, "breath-led")
CASE3 = os.path.join(ROOT, "i2c-pullup-min")


def make_ctx(case: str) -> Context:
    name = os.path.basename(case)
    return Context(
        case_dir=case,
        netlist_path=os.path.join(case, "export", f"{name}-netlist.net"),
        export_dir=os.path.join(case, "export"),
        pcb_path=os.path.join(case, "pcb", "PCB1.epcb2"),
    )


def assertion(params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict(
        {
            "id": aid,
            "kind": "pcb_component_footprint",
            "description": "测试",
            "params": params,
        }
    )


def run(ctx: Context, params: dict):
    return evaluate(assertion(params), ctx)


class TestFootprintNameExtraction(unittest.TestCase):
    """解析器必须把板上实际封装名抽出来（断言的数据前提）。"""

    def test_case1_footprint_names(self):
        board = load_pcb(os.path.join(CASE1, "pcb", "PCB1.epcb2"))
        self.assertEqual(len(board.footprint_names), 8)
        self.assertIn("R0603", board.footprint_names.values())
        self.assertIn("R0402", board.footprint_names.values())

    def test_case1_r6_actually_uses_0402(self):
        """案例 1 的真实缺陷：R6/R7 板上用的是 0402，而意图是 0603。"""
        board = load_pcb(os.path.join(CASE1, "pcb", "PCB1.epcb2"))
        for des in ("R6", "R7"):
            comp = board.components[des]
            self.assertEqual(board.footprint_names[comp.footprint_uuid], "R0402")

    def test_case3_footprint_names(self):
        board = load_pcb(os.path.join(CASE3, "pcb", "PCB1.epcb2"))
        self.assertEqual(len(board.footprint_names), 4)
        self.assertEqual(
            board.footprint_names[board.components["R1"].footprint_uuid], "R0603"
        )

    def test_non_footprint_docs_are_not_named(self):
        """SYMBOL / DEVICE 文档不得被当成封装名来源。"""
        board = load_pcb(os.path.join(CASE1, "pcb", "PCB1.epcb2"))
        for name in board.footprint_names.values():
            self.assertNotIn("WF2501", name)
            self.assertFalse(name.startswith("0603WAF"))


class TestPcbComponentFootprint(unittest.TestCase):
    """判定行为。"""

    def test_intent_matches_board_pass(self):
        r = run(make_ctx(CASE1), {"designator": "R1", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("R0603", r.evidence)

    def test_board_footprint_differs_from_intent_fail(self):
        """案例 1 R6：意图 0603，板上实际 R0402 → 必须 FAIL。"""
        r = run(make_ctx(CASE1), {"designator": "R6", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertEqual(v.designator, "R6")
        self.assertEqual(v.expected, "0603")
        self.assertEqual(v.actual, "R0402")
        self.assertIn("footprint_uuid", r.evidence)

    def test_ic_package_intent_pass(self):
        r = run(make_ctx(CASE1), {"designator": "U1", "footprint": "SOIC-8"})
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_ic_package_pin_count_mismatch_fail(self):
        r = run(make_ctx(CASE1), {"designator": "U1", "footprint": "SOIC-16"})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("SOIC-8", r.violations[0].actual)

    def test_uncomparable_names_are_unverifiable(self):
        """连接器命名两套体系不同，不得判为一致。"""
        r = run(make_ctx(CASE1), {"designator": "J1", "footprint": "SMD"})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_case3_pass_and_unverifiable(self):
        self.assertEqual(
            run(make_ctx(CASE3), {"designator": "R1", "footprint": "0603"}).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            run(make_ctx(CASE3), {"designator": "J1", "footprint": "插件,P=2.5mm"}).verdict,
            Verdict.UNVERIFIABLE,
        )

    def test_designator_not_on_board_is_unverifiable(self):
        r = run(make_ctx(CASE3), {"designator": "R9", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("R9", r.note or r.evidence or "")

    def test_missing_footprint_doc_is_unverifiable(self):
        """footprint_uuid 指向工程外的封装文档时不得用库属性顶替。"""
        ctx = make_ctx(CASE3)
        board = copy.deepcopy(ctx.pcb())
        board.components["R1"].footprint_uuid = "deadbeefdeadbeef"
        ctx._pcb = board
        ctx._pcb_loaded = True
        r = run(ctx, {"designator": "R1", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertNotIn("0603", (r.note or "").split("无法确定")[0])

    def test_missing_params_is_error(self):
        r = run(make_ctx(CASE3), {"designator": "R1"})
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_no_pcb_is_unverifiable(self):
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
        )
        r = run(ctx, {"designator": "R1", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_violation_carries_pcb_location(self):
        """违反项必须带 PCB 坐标（由统一出口 enrich_location 补齐）。"""
        r = run(make_ctx(CASE1), {"designator": "R6", "footprint": "0603"})
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertTrue(v.pcb_x_mm or v.pcb_y_mm)


class TestLibraryMatchOption(unittest.TestCase):
    """require_library_match：板上封装是否与器件库声明一致。"""

    def _repoint_to_0402(self) -> Context:
        """把案例 1 的 R1（库属性 0603）改成板上用 0402 封装。"""
        ctx = make_ctx(CASE1)
        board = copy.deepcopy(ctx.pcb())
        uuid_0402 = board.components["R6"].footprint_uuid
        board.components["R1"].footprint_uuid = uuid_0402
        ctx._pcb = board
        ctx._pcb_loaded = True
        return ctx

    def test_default_only_compares_intent(self):
        """默认只比意图：板上 0402、意图 0402 → PASS（不因库属性 0603 误报）。"""
        r = run(self._repoint_to_0402(), {"designator": "R1", "footprint": "0402"})
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_library_mismatch_detected_when_required(self):
        r = run(
            self._repoint_to_0402(),
            {"designator": "R1", "footprint": "0402", "require_library_match": True},
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("器件库属性", r.violations[0].detail)

    def test_library_uncomparable_is_unverifiable(self):
        ctx = make_ctx(CASE3)
        ctx.netlist.by_designator("R1").supplier_footprint = "插件,P=2.5mm"
        r = run(
            ctx,
            {"designator": "R1", "footprint": "0603", "require_library_match": True},
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_library_match_pass(self):
        r = run(
            make_ctx(CASE1),
            {"designator": "R1", "footprint": "0603", "require_library_match": True},
        )
        self.assertEqual(r.verdict, Verdict.PASS)


class TestKindRegistration(unittest.TestCase):
    """新类型必须登记到 LLM 提示词规格，否则模型写不出这种断言。"""

    def test_registered_in_kind_specs(self):
        self.assertIn("pcb_component_footprint", KIND_SPECS)
        self.assertIn("pcb_component_footprint", PARAM_TYPES)


if __name__ == "__main__":
    unittest.main()
