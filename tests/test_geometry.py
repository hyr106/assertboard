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
from assertboard.evidence.connectivity import (  # noqa: E402
    point_to_segment,
    sample_arc_segments,
    segment_to_segment,
)
from assertboard.evidence.geometry import (  # noqa: E402
    arc_points,
    arc_rect_distance,
    point_in_polygon,
    point_rect_distance,
    rect_polygon_distance,
    rect_rect_distance,
    segment_polygon_distance,
    segment_rect_distance,
)
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.pcb import (  # noqa: E402
    PcbArc,
    PcbBoard,
    PcbComponent,
    PcbKeepout,
    PcbPad,
    PcbTrack,
    PcbVia,
)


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


def _board(*, pads=None, tracks=None, arcs=None, components=None, keepouts=None) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2}
    b.copper_layers = ["TOP", "BOTTOM"]
    b.inner_copper_order = []
    b.outline_points = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
    b.pads = list(pads or [])
    b.tracks = list(tracks or [])
    b.arcs = list(arcs or [])
    b.components = dict(components or {})
    b.keepouts = list(keepouts or [])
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

    def test_polygon_distance_helpers_handle_rotated_rectangles(self):
        poly = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(point_in_polygon(5.0, 5.0, poly))
        self.assertTrue(point_in_polygon(0.0, 5.0, poly))
        self.assertFalse(point_in_polygon(15.0, 5.0, poly))
        self.assertEqual(segment_polygon_distance(-5.0, 5.0, 5.0, 5.0, poly), 0.0)
        self.assertAlmostEqual(segment_polygon_distance(-5.0, 5.0, -5.0, -5.0, poly), 5.0, places=6)
        # 2×8 焊盘绕中心旋转 90° 后长边沿 x：中心 (12,5) 左边界到 x=8，与方形禁布区重叠
        self.assertEqual(rect_polygon_distance(12.0, 5.0, 2.0, 8.0, 90.0, poly), 0.0)
        # 不旋转时左边界在 x=11，距禁布区边界 1
        self.assertAlmostEqual(rect_polygon_distance(12.0, 5.0, 2.0, 8.0, 0.0, poly), 1.0, places=6)
        self.assertAlmostEqual(rect_polygon_distance(15.0, 5.0, 2.0, 2.0, 0.0, poly), 4.0, places=6)

    def test_arc_points_dot_quarter_circle(self):
        pts = arc_points(1, 0, 0, 1, 90, "DOT", steps=64)
        self.assertEqual(len(pts), 65)
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x, y), 1.0, places=6)
        self.assertAlmostEqual(pts[0][0], 1.0, places=6)
        self.assertAlmostEqual(pts[-1][1], 1.0, places=6)

        # 批次 AV：畸形多边形顶点与 steps 参数不抛 TypeError/ValueError/OverflowError
        self.assertFalse(point_in_polygon(0, 0, [(0, 0), (10, 0), 5]))
        self.assertFalse(point_in_polygon(0, 0, [(0, 0), (10, 0), {}]))
        self.assertFalse(point_in_polygon(0, 0, [(0, 0), (10, 0), (10, float("nan"))]))
        self.assertFalse(point_in_polygon(0, 0, [(0, 0), (10, 0), (10**500, 0)]))
        self.assertFalse(point_in_polygon(0, 0, {"a": 1}))
        # 带额外第 3 分量的坐标点取前两维而不抛解包 ValueError
        self.assertTrue(point_in_polygon(5, 5, [(0, 0, 9), (10, 0, 9), (10, 10, 9), (0, 10, 9)]))
        for bad_poly in ([(0, 0), (10, 0), 5], [(0, 0, 1), "bad"]):
            self.assertTrue(math.isnan(segment_polygon_distance(-5, 5, 5, 5, bad_poly)))
            self.assertTrue(math.isnan(rect_polygon_distance(0, 0, 2, 2, 0, bad_poly)))
        for bad_steps in (None, "abc", float("nan"), True):
            self.assertEqual(len(arc_points(1, 0, 0, 1, 90, steps=bad_steps)), 65)
        self.assertEqual(len(arc_points(1, 0, 0, 1, 90, steps=0)), 3)
        self.assertEqual(len(arc_points(1, 0, 0, 1, 90, steps=10**8)), 4097)

        from assertboard.evaluators import _point_in_polygon as _ev_pip
        sq = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(_ev_pip(5.0, 5.0, sq))
        self.assertFalse(_ev_pip(10**5000, 5.0, sq))
        self.assertFalse(_ev_pip(5.0, 5.0, [(0, 0), 5, (10, 10)]))
        self.assertFalse(_ev_pip(True, 5.0, sq))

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

    def test_overflow_and_nan_do_not_swallow_or_return_inf(self):
        big = 1e308
        nan = float("nan")
        inf = float("inf")
        # point_to_segment / segment_to_segment: NaN, inf, and overflow return NaN
        for bad in (nan, inf, -inf):
            self.assertTrue(math.isnan(point_to_segment(bad, 0.0, 0.0, 0.0, 1.0, 0.0)))
            self.assertTrue(math.isnan(segment_to_segment(bad, 0.0, 1.0, 0.0, 0.0, 2.0, 1.0, 2.0)))
        self.assertTrue(math.isnan(point_to_segment(big, 0.0, -big, 0.0, big, 0.0)))
        self.assertTrue(math.isnan(point_to_segment(big, 0.0, -big, 0.0, -big, 0.0)))
        self.assertTrue(math.isnan(segment_to_segment(-big, 0.0, big, 0.0, 0.0, 10.0, 1.0, 10.0)))
        # geometry helpers under ±1e308 extreme coordinates return NaN cleanly
        self.assertTrue(math.isnan(point_rect_distance(big, 0.0, -big, 0.0, 10.0, 10.0, 0.0)))
        self.assertTrue(math.isnan(segment_rect_distance(-big, 0.0, big, 0.0, 0.0, 0.0, 10.0, 10.0, 0.0)))
        self.assertTrue(math.isnan(rect_rect_distance(-big, 0.0, 10.0, 10.0, 0.0, big, 0.0, 10.0, 10.0, 0.0)))
        poly = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertTrue(math.isnan(segment_polygon_distance(-big, 5.0, big, 5.0, poly)))
        self.assertTrue(math.isnan(rect_polygon_distance(-big, 5.0, 10.0, 10.0, 0.0, [(big, 0.0), (big, 10.0), (big * 0.9, 10.0)])))
        self.assertTrue(math.isnan(arc_rect_distance(0.0, 0.0, 1.5e308, 1.5e308, 90.0, "CENT", 0.0, 0.0, 1.0, 1.0, 0.0)))
        # sample_arc_segments: NaN max_step_deg and overflow coordinates return []
        bad_arc = PcbArc("SIG", 1, 2.0, 0.0, 0.0, 1.5e308, 1.5e308, 90.0, "CENT", record_id="a_big")
        self.assertEqual(sample_arc_segments(bad_arc), [])
        ok_arc = PcbArc("SIG", 1, 2.0, 10.0, 0.0, 0.0, 10.0, 90.0, "DOT", record_id="a_ok")
        self.assertGreater(len(sample_arc_segments(ok_arc, max_step_deg=nan)), 0)
        # PcbArc.length_mil overflow -> NaN; PcbArc.midpoint_mil avoids x1+x2 overflow
        self.assertTrue(math.isnan(bad_arc.length_mil))
        same_big = PcbArc("SIG", 1, 2.0, big, big, big, big, 90.0, "DOT", record_id="a_mid")
        mx, my = same_big.midpoint_mil
        self.assertTrue(math.isfinite(mx) and math.isfinite(my))
        self.assertEqual((mx, my), (big, big))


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

    def test_keepout_zone_checks_pad_rectangle_track_width_and_arcs(self):
        poly = [(1000.0, 1000.0), (1400.0, 1000.0), (1400.0, 1400.0), (1000.0, 1400.0)]
        ko = PcbKeepout(
            record_id="ko1", name="KO", layer_id=12,
            prohibit_types=("COMPONENT", "TRACK"), polygons=[poly],
        )
        # 器件中心在禁布区外 (x=960)，但 100×20 旋转 0° 焊盘右边界到 x=1010，与禁布区重叠
        comp = PcbComponent("C1", 960.0, 1200.0, 0.0, 1)
        pad = PcbPad("C1", "1", "SIG", 960.0, 1200.0, 100.0, 20.0, 1, angle_deg=0.0)
        b_comp = _board(pads=[pad], components={"C1": comp}, keepouts=[ko])
        r_comp = evaluate(_a("pcb_keepout_zone_clear", {}), _ctx(board=b_comp))
        self.assertEqual(r_comp.verdict, Verdict.FAIL, r_comp.evidence)
        self.assertTrue(any("焊盘 C1.1 侵入禁布区" in v.actual for v in r_comp.violations))

        # 走线中心线最右只到 x=990（禁布区外），但线宽 40 mil 使铜边到 x=1010，侵入 x>=1000
        track = PcbTrack("SIG", 1, 40.0, 960.0, 1200.0, 990.0, 1200.0, record_id="t_edge")
        b_tr = _board(tracks=[track], keepouts=[ko])
        r_tr = evaluate(_a("pcb_keepout_zone_clear", {"prohibit_types": ["TRACK"]}), _ctx(board=b_tr))
        self.assertEqual(r_tr.verdict, Verdict.FAIL, r_tr.evidence)
        self.assertTrue(any("铜边侵入禁布区" in v.detail for v in r_tr.violations))

        # 圆弧中心线最右约 998.87（禁布区外），线宽 10 mil 铜边越过 x=1000
        arc = PcbArc("SIG", 1, 10.0, 998.0, 1100.0, 998.0, 1300.0, 2.0, "DOT", record_id="arc_edge")
        b_arc = _board(arcs=[arc], keepouts=[ko])
        r_arc = evaluate(_a("pcb_keepout_zone_clear", {"prohibit_types": ["TRACK"]}), _ctx(board=b_arc))
        self.assertEqual(r_arc.verdict, Verdict.FAIL, r_arc.evidence)
        self.assertTrue(any("圆弧走线 arc_edge" in v.actual for v in r_arc.violations))

    def test_mounting_hole_clearance_uses_exact_pad_rectangle_edge(self):
        mh = PcbPad("H1", "1", "GND", 300.0, 300.0, 160.0, 160.0, 12, hole_mil=126.0)
        comp = PcbComponent("C1", 450.0, 300.0, 0.0, 1)
        params = {"designators": ["H1"], "keepout_radius_mm": 3.2, "min_board_edge_mm": 3.0}
        # 器件中心距孔心 150 mil=3.81 mm > 3.2 mm；但 100×40 焊盘左边界 x=400，距孔心仅 100 mil=2.54 mm
        pad_flat = PcbPad("C1", "1", "SIG", 450.0, 300.0, 100.0, 40.0, 1, angle_deg=0.0)
        b_flat = _board(pads=[mh, pad_flat], components={"C1": comp})
        r_flat = evaluate(_a("pcb_mounting_hole_clearance", params), _ctx(board=b_flat))
        self.assertEqual(r_flat.verdict, Verdict.FAIL, r_flat.evidence)
        self.assertTrue(any("焊盘 C1.1 铜边侵入" in v.detail for v in r_flat.violations))
        # 同一 100×40 焊盘旋转 90° 后长边沿 y、短边沿 x：左边界 x=430，距孔心 130 mil=3.302 mm，恢复 PASS
        pad_rot = PcbPad("C1", "1", "SIG", 450.0, 300.0, 100.0, 40.0, 1, angle_deg=90.0)
        b_rot = _board(pads=[mh, pad_rot], components={"C1": comp})
        r_rot = evaluate(_a("pcb_mounting_hole_clearance", params), _ctx(board=b_rot))
        self.assertEqual(r_rot.verdict, Verdict.PASS, r_rot.evidence)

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

    def test_arc_points_dot_pins_endpoints_and_rejects_near_full_turn(self):
        pts = arc_points(0.0, 0.0, 10.0, 0.0, 180.0, "DOT", steps=4)
        self.assertEqual(pts[0], (0.0, 0.0))
        self.assertEqual(pts[-1], (10.0, 0.0))
        for deg in (360.0, -360.0, 360.0 + 5e-7, -360.0 - 5e-7, 720.0, -720.0):
            with self.subTest(deg=deg):
                self.assertEqual(arc_points(0.0, 0.0, 10.0, 0.0, deg, "DOT"), [])

    def test_track_to_pad_aabb_overflow_returns_unverifiable(self):
        # 1) 极端焊盘尺寸在未先除后加时易溢出为 inf；缩放后若 dx/dy 仍溢出必须降级 UNVERIFIABLE
        pad_far = PcbPad("U1", "1", "GND", 1e308, 0.0, 10.0, 10.0, 1, angle_deg=0.0)
        track_far = PcbTrack("SIG", 1, 2.0, -1e308, 0.0, -1e308, 10.0, record_id="t_far")
        b_far = _board(pads=[pad_far], tracks=[track_far])
        r_far = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(board=b_far))
        self.assertEqual(r_far.verdict, Verdict.UNVERIFIABLE, r_far.evidence)

        # 2) 超大旋转焊盘在旧的先加后除中溢出为 inf；缩放后若与走线重叠或相减溢出，不得静默误放行
        pad_huge = PcbPad("U1", "1", "GND", 0.0, 0.0, 1.6e308, 1.6e308, 1, angle_deg=45.0)
        track_near = PcbTrack("SIG", 1, 2.0, -1e308, 0.0, -1e308, 10.0, record_id="t_huge")
        b_huge = _board(pads=[pad_huge], tracks=[track_near])
        r_huge = evaluate(_a("pcb_track_pad_clearance", {"min_clearance_mm": 0.1}), _ctx(board=b_huge))
        self.assertIn(r_huge.verdict, (Verdict.FAIL, Verdict.UNVERIFIABLE), r_huge.evidence)


if __name__ == "__main__":
    unittest.main()