"""精确几何与间距断言测试（旋转焊盘、圆弧、点/线段-矩形距离）。"""

from __future__ import annotations

import math
import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence.geometry import (  # noqa: E402
    arc_points,
    arc_rect_distance,
    point_rect_distance,
    segment_rect_distance,
)
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbTrack, PcbVia  # noqa: E402


def _ctx(nl: Netlist | None = None, board: PcbBoard | None = None) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock.epcb2" if board else "")
    if nl is not None:
        ctx.netlist = nl
        ctx.netlist_error = ""
    if board is not None:
        ctx._pcb = board
        ctx._pcb_loaded = True
    return ctx


def _a(kind: str, params: dict) -> Assertion:
    return Assertion(id="T-GEO", kind=kind, description=kind, params=params, source="test")


def _board(*, pads=None, tracks=None, arcs=None) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2}
    b.copper_layers = ["TOP", "BOTTOM"]
    b.inner_copper_order = []
    b.outline_points = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
    b.pads = list(pads or [])
    b.tracks = list(tracks or [])
    b.arcs = list(arcs or [])
    return b


def _comp(des: str, pins: dict[str, str]) -> Component:
    return Component(
        unique_id=f"u_{des}",
        designator=des,
        value="",
        supplier_part="C1",
        supplier_footprint="0603",
        footprint_name="0603",
        device_name=des,
        manufacturer="",
        manufacturer_part="MPN1",
        part_class="",
        pins={str(k): Pin(number=str(k), name=str(k), net=v) for k, v in pins.items()},
    )


class GeometryPrimitivesTest(unittest.TestCase):
    def test_point_rect_distance_rotated(self):
        # 20×4 矩形旋转 90° 后长边沿 y，短边沿 x
        self.assertAlmostEqual(point_rect_distance(8, 0, 0, 0, 20, 4, 90), 6.0, places=6)
        self.assertEqual(point_rect_distance(0, 8, 0, 0, 20, 4, 90), 0.0)
        # 不旋转时 (0,8) 在矩形外 6
        self.assertAlmostEqual(point_rect_distance(0, 8, 0, 0, 20, 4, 0), 6.0, places=6)
        # 45° 时对角方向 (6,6) 离矩形最近点是边中点 (2,2)? 局部坐标: u=(6+6)/√2=8.49>10? 不, 8.49<=10, v=0 -> 0
        self.assertEqual(point_rect_distance(6, 6, 0, 0, 20, 4, 45), 0.0)

    def test_segment_rect_distance_uses_orientation(self):
        # 竖直段 x=0, y∈[3,10] 与 20×4 平放矩形最近距离 1
        self.assertAlmostEqual(segment_rect_distance(0, 3, 0, 10, 0, 0, 20, 4, 0), 1.0, places=6)
        # 矩形旋转 90° 后该线段落在矩形内部
        self.assertEqual(segment_rect_distance(0, 3, 0, 10, 0, 0, 20, 4, 90), 0.0)
        # 穿过矩形的斜线距离为 0
        self.assertEqual(segment_rect_distance(-100, -100, 100, 100, 0, 0, 20, 4, 30), 0.0)

    def test_arc_points_dot_quarter_circle(self):
        pts = arc_points(1, 0, 0, 1, 90, "DOT", steps=64)
        self.assertEqual(len(pts), 65)
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x, y), 1.0, places=6)
        self.assertAlmostEqual(pts[0][0], 1.0, places=6)
        self.assertAlmostEqual(pts[-1][1], 1.0, places=6)

    def test_arc_rect_distance_quarter_circle(self):
        # 单位四分之一圆弧到 (3,3) 处 1×1 矩形的最近距离：45° 弧点到矩形左下角 (2.5,2.5)
        d = arc_rect_distance(1, 0, 0, 1, 90, "DOT", 3.0, 3.0, 1.0, 1.0, 0.0)
        expected = math.hypot(2.5 - math.sqrt(0.5), 2.5 - math.sqrt(0.5))
        self.assertAlmostEqual(d, expected, places=4)
        # 矩形盖住弧线中点时为 0
        self.assertEqual(
            arc_rect_distance(1, 0, 0, 1, 90, "DOT", math.sqrt(0.5), math.sqrt(0.5), 0.1, 0.1, 0.0),
            0.0,
        )


class ExactClearanceEvaluatorTest(unittest.TestCase):
    def test_rotated_pad_changes_track_clearance_verdict(self):
        nl = Netlist(version="5", project_id="p", components={"u_U1": _comp("U1", {"1": "GND"})}, raw={})
        # 焊盘 20×4 绕中心 (0,0) 旋转 90°：长边沿 y（±10），厚沿 x（±2）
        # 竖直走线 x=8, y∈[3,10]，宽 2 mil：走线边缘到焊盘 x=2 边界净距 6-1 = 5 mil = 0.127 mm
        rot_pad = PcbPad("U1", "1", "GND", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=90.0)
        track = PcbTrack("SIG", 1, 2.0, 8.0, 3.0, 8.0, 10.0, record_id="t1")
        b_rot = _board(pads=[rot_pad], tracks=[track])

        self.assertEqual(
            evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(nl=nl, board=b_rot)).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.15}), _ctx(nl=nl, board=b_rot)).verdict,
            Verdict.FAIL,
        )

        # 同一焊盘不旋转（宽沿 x ±10，厚沿 y ±2）：走线起点 y=3 在焊盘上方 1 mil，扣走线半宽 1 → 净距 0 → FAIL
        flat_pad = PcbPad("U1", "1", "GND", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=0.0)
        b_flat = _board(pads=[flat_pad], tracks=[track])
        r = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(nl=nl, board=b_flat))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("焊盘按旋转后矩形", r.evidence)

    def test_rotated_pad_prefilter_does_not_skip_real_clearance_violation(self):
        # 20×4 焊盘绕中心旋转 45°：焊盘在 x=±1 区域上边缘到 y≈3.83，
        # 水平走线 y=7（线宽 2 mil，x∈[-1,1]）边缘净距约 1.24 mil（0.032 mm），
        # 小于 0.1 mm 阈值。旧的未旋转包围盒预筛会算出 4 mil 下界并误跳过该对。
        nl = Netlist(version="5", project_id="p", components={"u_U1": _comp("U1", {"1": "GND"})}, raw={})
        pad = PcbPad("U1", "1", "GND", 0.0, 0.0, 20.0, 4.0, 1, angle_deg=45.0)
        track = PcbTrack("SIG", 1, 2.0, -1.0, 7.0, 1.0, 7.0, record_id="t1")
        b = _board(pads=[pad], tracks=[track])
        r = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(nl=nl, board=b))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("近邻精确计算 1 对", r.evidence)

    def test_arc_track_to_pad_clearance_is_evaluated(self):
        # DOT 圆弧 (100,0)→(0,100)，圆心角 90°，圆心在原点，半径 100；焊盘正盖住 45° 弧点
        arc = PcbArc("SIG", 1, 2.0, 100.0, 0.0, 0.0, 100.0, 90.0, "DOT", record_id="a1")
        pad = PcbPad("U1", "1", "GND", 100.0 * math.sqrt(0.5), 100.0 * math.sqrt(0.5), 10.0, 10.0, 1)
        b = _board(pads=[pad], arcs=[arc])
        r = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.01}), _ctx(board=b))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("圆弧 1 段", r.evidence)

        far_pad = PcbPad("U1", "1", "GND", 300.0, 300.0, 10.0, 10.0, 1)
        b_far = _board(pads=[far_pad], arcs=[arc])
        r_far = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.01}), _ctx(board=b_far))
        self.assertEqual(r_far.verdict, Verdict.PASS)
        self.assertIn("圆弧 1 段", r_far.evidence)

    def test_via_to_rotated_pad_uses_exact_rectangle(self):
        # 旋转 90° 的 20×4 焊盘在 (10,0)：x 边界 8..12，局部 y 边界 -10..10
        # 过孔外径 20 mil 圆心在 (0,0)：到焊盘 x 边界距离 8，减去过孔半径 10 → 重叠（负间距）
        pad = PcbPad("U1", "1", "GND", 10.0, 0.0, 20.0, 4.0, 1, angle_deg=90.0)
        via = PcbVia(net="SIG", x_mil=0.0, y_mil=0.0, hole_mil=10.0, diameter_mil=20.0,
                     record_id="v1", via_type="NORMAL", rule_name="")
        b = _board(pads=[pad])
        b.vias = [via]
        r = evaluate(_a("pcb_via_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(board=b))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("近邻精确计算 1 对", r.evidence)

        # 同一焊盘不旋转（宽沿 x 为 2..18，高沿 y 为 -1..1）：到过孔 x 边界 2，仍重叠；换平面外位置可 PASS
        flat_pad = PcbPad("U1", "1", "GND", 10.0, -40.0, 20.0, 4.0, 1, angle_deg=0.0)
        b2 = _board(pads=[flat_pad])
        b2.vias = [via]
        # 旋转后短边沿 x：过孔边缘到焊盘 x=8 的距离 8-10=-2；不旋转时焊盘 y 范围 -42..-38，到过孔 y 边缘 10 的净距 28 mil
        r2 = evaluate(_a("pcb_via_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(board=b2))
        self.assertEqual(r2.verdict, Verdict.PASS)


if __name__ == "__main__":
    unittest.main()