"""v0.9.286 回归测试：可见位号丝印 ATTR 纳入丝印模型/摘要、不冒充 1 脚标识；冲突检测复合句式去误报。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from assertboard.assertion import Assertion, Verdict
from assertboard.baseline import build_digest
from assertboard.crosscheck import build_blind_digest, detect_reason_conflict
from assertboard.evaluators import Context, evaluate
from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbSilkMark, load_pcb

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASE_8L = os.path.join(ROOT, "cases", "eight-layer-hs")
CASE_DFM = os.path.join(ROOT, "cases", "dfm-prod-min")


def _board(**kw) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2}
    b.copper_layers = ["TOP", "BOTTOM"]
    b.outline_points = [(0.0, 0.0), (2000.0, 0.0), (2000.0, 2000.0), (0.0, 2000.0)]
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _ctx(b: PcbBoard) -> Context:
    c = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock.epcb2")
    c._pcb = b
    c._pcb_loaded = True
    return c


def _eval(kind: str, params: dict, b: PcbBoard):
    return evaluate(Assertion(id="T1", kind=kind, description=kind, params=params, source="t"), _ctx(b))


class TestDesignatorSilkMarks(unittest.TestCase):
    def test_real_8l_designator_attr_in_silk_marks(self):
        b = load_pcb(os.path.join(CASE_8L, "pcb", "PCB1.epcb2"))
        des_marks = [m for m in b.silk_marks if m.is_designator]
        self.assertEqual(len(des_marks), 10)
        by_owner = {m.owner_designator: m for m in des_marks}
        for des in ("J1", "J2", "U1", "U2"):
            self.assertIn(des, by_owner)
            m = by_owner[des]
            self.assertEqual(m.kind, "string")
            self.assertEqual(m.text, des)
            self.assertEqual(m.layer_id, 3)
            self.assertTrue(m.width_mil > 0)
            self.assertAlmostEqual(m.font_size_mil or 0.0, 45.0, places=5)
            self.assertEqual(m.origin, "LEFT_BOTTOM")
        # J1 位号锚点为源文件 board_doc 的绝对坐标 (300, 260) mil，未经封装局部二次旋转
        self.assertAlmostEqual(by_owner["J1"].x_mil, 300.0, places=5)
        self.assertAlmostEqual(by_owner["J1"].y_mil, 260.0, places=5)

    def test_bottom_component_designator_uses_attr_absolute_xy_and_layer4(self):
        b = load_pcb(os.path.join(CASE_DFM, "pcb", "PCB1.epcb2"))
        c1_des = [
            m for m in b.silk_marks if m.is_designator and m.owner_designator == "C1"
        ]
        self.assertEqual(len(c1_des), 1)
        m = c1_des[0]
        # C1 在底层 L2，位号 ATTR 在 L4，坐标 (987.957, 340.279) mil 为板坐标绝对值
        self.assertEqual(m.layer_id, 4)
        self.assertAlmostEqual(m.x_mil, 987.957, places=3)
        self.assertAlmostEqual(m.y_mil, 340.279, places=3)
        self.assertEqual(m.text, "C1")

    def test_synthetic_attr_filtering_and_invalid_geometry_skipped(self):
        lines = [
            '{"type":"DOCHEAD","id":"d1"}||{"docType":"PCB","uuid":"pcb1"}|',
            '{"type":"LAYER","id":"l1"}||{"layerId":1,"layerType":"SIGNAL","use":true,"layerName":"TOP"}|',
            '{"type":"LAYER","id":"l3"}||{"layerId":3,"layerType":"SILK","use":true,"layerName":"SILK_TOP"}|',
            '{"type":"LAYER","id":"l4"}||{"layerId":4,"layerType":"SILK","use":true,"layerName":"SILK_BOTTOM"}|',
            '{"type":"COMPONENT","id":"c1"}||{"layerId":1,"x":100,"y":100,"angle":0}|',
            '{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"R1","layerId":3,"x":120,"y":130,"valueVisible":true,"strokeWidth":6,"fontSize":45,"origin":"CENTER","angle":90}|',
            # valueVisible=False 不可见 → 不进入丝印油墨模型
            '{"type":"ATTR","id":"a2"}||{"parentId":"c2","key":"Designator","value":"R2","layerId":3,"x":500,"y":500,"valueVisible":false,"strokeWidth":6}|',
            '{"type":"COMPONENT","id":"c2"}||{"layerId":1,"x":500,"y":500,"angle":0}|',
            # 非丝印层 1 → 跳过
            '{"type":"ATTR","id":"a3"}||{"parentId":"c1","key":"Designator","value":"R1","layerId":1,"x":10,"y":10,"valueVisible":true}|',
            # 非设计器键值 → 跳过
            '{"type":"ATTR","id":"a4"}||{"parentId":"c1","key":"Note","value":"HELLO","layerId":3,"x":10,"y":10,"valueVisible":true}|',
            # 坐标缺失/非有限 → 跳过
            '{"type":"ATTR","id":"a5"}||{"parentId":"c1","key":"Designator","value":"R1","layerId":3,"x":null,"y":10,"valueVisible":true}|',
            # 父器件不存在 → 跳过
            '{"type":"ATTR","id":"a6"}||{"parentId":"ghost","key":"Designator","value":"R9","layerId":3,"x":10,"y":10,"valueVisible":true}|',
            # 墓碑空 body → 跳过且不报错
            '{"type":"ATTR","id":"a_dead"}|',
        ]
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.epcb2")
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            b = load_pcb(p)
        des_marks = [m for m in b.silk_marks if m.is_designator]
        self.assertEqual(len(des_marks), 1)
        m = des_marks[0]
        self.assertEqual(m.text, "R1")
        self.assertEqual(m.layer_id, 3)
        self.assertEqual((m.x_mil, m.y_mil), (120.0, 130.0))
        self.assertEqual(m.origin, "CENTER")
        self.assertAlmostEqual(m.angle_deg, 90.0)
        self.assertFalse(b.components["R2"].designator_visible)

    def test_designator_silk_does_not_count_as_pin1_marker(self):
        u1 = PcbComponent("U1", 500.0, 500.0, 0.0, 1, designator_visible=True, designator_layer_id=3)
        p1 = PcbPad("U1", "1", "VCC", 450.0, 500.0, 30.0, 30.0, 1)
        des_mark = PcbSilkMark(
            layer_id=3, kind="string", x_mil=460.0, y_mil=495.0, text="U1",
            owner_designator="U1", record_id="des1", points=((460.0, 495.0),),
            width_mil=6.0, is_designator=True,
        )
        b = _board(components={"U1": u1}, pads=[p1], silk_marks=[des_mark])
        r = _eval(
            "pcb_silkscreen_pin1_marker",
            {"designators": ["U1"], "marker_max_distance_mm": 2.0},
            b,
        )
        # 位号本身可见不违规，但不能充当 1 脚标记 → 1 条 pin1 违规
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertEqual(len(r.violations), 1)
        self.assertIn("1 脚", r.violations[0].expected)

        # 补上真实 "1" 文字丝印后通过
        pin1_mark = PcbSilkMark(
            layer_id=3, kind="string", x_mil=432.0, y_mil=485.0, text="1",
            record_id="p1m", points=((432.0, 485.0),), width_mil=5.0,
        )
        b2 = _board(components={"U1": u1}, pads=[p1], silk_marks=[des_mark, pin1_mark])
        r2 = _eval(
            "pcb_silkscreen_pin1_marker",
            {"designators": ["U1"], "marker_max_distance_mm": 2.0},
            b2,
        )
        self.assertEqual(r2.verdict, Verdict.PASS, r2.evidence)

    def test_designator_silk_participates_in_silk_over_pad(self):
        pad = PcbPad("J1", "1", "VCC", 100.0, 100.0, 30.0, 30.0, 1)
        des_mark = PcbSilkMark(
            layer_id=3, kind="string", x_mil=100.0, y_mil=100.0, text="J1",
            owner_designator="J1", record_id="des1", points=((100.0, 100.0),),
            width_mil=6.0, is_designator=True,
        )
        r = _eval("pcb_silkscreen_over_pad", {"margin_mm": 0.0}, _board(pads=[pad], silk_marks=[des_mark]))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

    def test_el18_real_case_still_passes(self):
        b = load_pcb(os.path.join(CASE_8L, "pcb", "PCB1.epcb2"))
        r = _eval(
            "pcb_silkscreen_pin1_marker",
            {
                "designators": ["J1", "J2", "U1", "U2"],
                "require_refdes_visible": True,
                "require_pin1_marker": True,
                "marker_max_distance_mm": 2.0,
            },
            b,
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)


class TestSilkDigestDesignatorFacts(unittest.TestCase):
    def test_digest_lists_designator_strings_and_stays_blind_clean(self):
        d = build_digest(CASE_8L, include_track_rule_scope=True)
        self.assertIn("string[位号]", d)
        self.assertIn("text=J1", d)
        self.assertIn("text=U1", d)
        self.assertIn("origin=LEFT_BOTTOM", d)
        self.assertIn("位号缺失", d)  # 说明里明确不等同于位号缺失

        with open(os.path.join(CASE_8L, "assertions.json"), encoding="utf-8") as f:
            meta = json.load(f)
        bd = build_blind_digest(CASE_8L, meta.get("project"))
        self.assertLess(len(bd), 120000)
        self.assertIn("text=J1", bd)
        for bad in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
            self.assertNotIn(bad, bd)
        for a in meta["assertions"]:
            aid = a.get("id") or ""
            if aid:
                self.assertNotIn(aid, bd)


class TestReasonConflictConcessiveRefinement(unittest.TestCase):
    def test_fail_local_satisfaction_overall_violation_not_flagged(self):
        reasons = [
            "板边条件虽满足（H1 最小边距 4.064 mm，H2 最小边距 4.064 mm），但净空条件已被违反。",
            "孔心距板边 H1 为 4.064 mm、H2 为 4.064 mm 满足 3.0 mm，但净空条件不成立）。",
            "均满足 >=3.0 mm；但 4.4 显示孔心到铺铜边界距离均为 0 mm，净空区内并非无铜。",
            "C1.2 焊盘到 U1.8 约 9.71 mm 虽满足，但断言要求任一焊盘均不超过 10.0 mm，C1.1 已违反。",
            "接口位置符合常规布局，但净距不符合安全要求。",
        ]
        for r in reasons:
            self.assertEqual(detect_reason_conflict("FAIL", r), "", r)

    def test_fail_negated_universal_satisfaction_not_flagged(self):
        self.assertEqual(detect_reason_conflict("FAIL", "中心距约 10.08 mm 超过上限；因此并非 C1 任一焊盘均满足上限。"), "")
        self.assertEqual(detect_reason_conflict("FAIL", "因此并不是所有条件都符合限值。"), "")

    def test_true_conflicts_still_detected(self):
        self.assertEqual(
            detect_reason_conflict("PASS", "走线宽度比约 3.17，超过了 2.5 上限，因此判定该断言被违反。"),
            "违反",
        )
        self.assertEqual(
            detect_reason_conflict("FAIL", "两焊盘中心距分别为 9.85 mm 与 9.72 mm，均未超过 10.0 mm，故断言成立。"),
            "成立",
        )
        # 单纯陈述满足无局部转折/全称否定 → 仍应标记
        self.assertEqual(detect_reason_conflict("FAIL", "该板线宽、间距与环宽均满足要求。"), "满足")
        # 转折后无明确违反词，只是补充建议 → 仍应标记为疑似矛盾交由人工复核
        self.assertEqual(detect_reason_conflict("FAIL", "该设计满足所有要求，但工程师后续可关注散热余量。"), "满足")
        # UNVERIFIABLE 不参与关键词矛盾检测
        self.assertEqual(detect_reason_conflict("UNVERIFIABLE", "局部满足但数据不足以判定"), "")


if __name__ == "__main__":
    unittest.main()
