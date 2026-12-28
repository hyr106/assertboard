"""丝印线宽/圆弧闭合几何、安装孔非豁免铺铜净空与摘要新事实的单元测试。"""

from __future__ import annotations

import math
import os
import tempfile
import unittest

from assertboard.assertion import Assertion, Verdict
from assertboard.baseline import build_digest
from assertboard.evaluators import Context, evaluate
from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbPour, PcbSilkMark, PcbVia, load_pcb
from assertboard.evidence.reference_plane import (
    point_to_pour_copper_distance_mil,
    pour_copper_bbox_mil,
)
from assertboard.evidence.runtime_digest import render_runtime_facts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _a(kind: str, params: dict) -> Assertion:
    return Assertion(id="T-GEO", kind=kind, description=kind, params=params, source="test")


def _board(**kw) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2}
    b.copper_layers = ["TOP", "BOTTOM"]
    b.outline_points = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _ctx(board: PcbBoard) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock.epcb2")
    ctx._pcb = board
    ctx._pcb_loaded = True
    return ctx


def _square_island(x0: float, y0: float, x1: float, y1: float, hole: tuple | None = None) -> list:
    """以 mil 指定外矩形与可选内孔矩形，返回 POURED path（坐标单位 tens of mil）。"""
    s = 1.0 / 10.0
    outer = [x0 * s, y0 * s, "L", x1 * s, y0 * s, "L", x1 * s, y1 * s, "L", x0 * s, y1 * s]
    rings = [outer]
    if hole is not None:
        hx0, hy0, hx1, hy1 = hole
        rings.append([hx0 * s, hy0 * s, "L", hx1 * s, hy0 * s, "L", hx1 * s, hy1 * s, "L", hx0 * s, hy1 * s])
    return rings


class TestSilkParserAndWidth(unittest.TestCase):
    def _load_synthetic(self, records: list[str]) -> object:
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "test.epcb2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD","id":"d1"}||{"docType":"PCB"}|\n')
                for body in records:
                    f.write(body + "\n")
            return load_pcb(p)

    def test_load_pcb_silk_width_circle_poly_closure(self):
        board = self._load_synthetic([
            '{"type":"POLY","id":"p1"}||{"layerId":3,"width":10,"path":[110,200,"L",110,100,"L",200,100,"L",110,200]}|',
            '{"type":"POLY","id":"po"}||{"layerId":3,"width":10,"path":[0,0,"L",30,0,"L",30,40]}|',
            '{"type":"POLY","id":"p2"}||{"layerId":3,"width":8,"path":["CIRCLE",100,100,20]}|',
            '{"type":"LINE","id":"l1"}||{"layerId":4,"width":12,"startX":0,"startY":0,"endX":50,"endY":0}|',
        ])
        marks = {m.record_id: m for m in board.silk_marks}
        self.assertEqual(marks["p1"].width_mil, 10.0)
        # 首尾点重复的闭合多边形保留 4 点闭合环
        self.assertEqual(len(marks["p1"].points), 4)
        self.assertEqual(marks["p1"].points[0], marks["p1"].points[-1])
        # 开放折线不补闭合弦（避免假连线）
        self.assertEqual(len(marks["po"].points), 3)
        self.assertNotEqual(marks["po"].points[0], marks["po"].points[-1])
        # CIRCLE 展开为 48 段闭合圆环，所有点距圆心约 20 mil
        c_pts = marks["p2"].points
        self.assertEqual(len(c_pts), 49)
        self.assertEqual(c_pts[0], c_pts[-1])
        for px, py in c_pts:
            self.assertAlmostEqual(math.hypot(px - 100.0, py - 100.0), 20.0, places=4)
        self.assertEqual(marks["l1"].width_mil, 12.0)

    def test_load_pcb_silk_arc_sampled_not_chord_only(self):
        board = self._load_synthetic([
            '{"type":"POLY","id":"pa"}||{"layerId":3,"width":6,"path":[0,0,"ARC",90,10,10]}|',
        ])
        self.assertEqual(len(board.silk_marks), 1)
        pts = board.silk_marks[0].points
        self.assertGreater(len(pts), 4)
        # 90° 逆时针弧圆心在 (0,10)，弧中点约 (7.07, 2.93)，不在直线弦 y=x 上
        self.assertAlmostEqual(pts[-1][0], 10.0, places=5)
        self.assertAlmostEqual(pts[-1][1], 10.0, places=5)
        self.assertTrue(any(abs(py - px) > 1.0 for px, py in pts[1:-1]))

    def test_missing_silk_width_marked_nan_and_evaluator_unverifiable(self):
        board = self._load_synthetic([
            '{"type":"POLY","id":"pn"}||{"layerId":3,"path":[300,300,"L",310,300]}|',
        ])
        self.assertTrue(math.isnan(board.silk_marks[0].width_mil))
        pad = PcbPad("U1", "1", "VCC", 100.0, 100.0, 20.0, 20.0, 1)
        b = _board(pads=[pad], silk_marks=board.silk_marks)
        r = evaluate(_a("pcb_silkscreen_over_pad", {"margin_mm": 0.0}), _ctx(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_silkscreen_over_pad_counts_stroke_half_width(self):
        pad = PcbPad("U1", "1", "VCC", 100.0, 100.0, 20.0, 20.0, 1)
        # 中心线在 x=112.5（距焊盘右边 x=110 为 2.5 mil）：不计线宽时不压，10mil 线宽（半径5mil）时压铜
        pts = ((112.5, 80.0), (112.5, 120.0))
        m_center_only = PcbSilkMark(3, "line", 112.5, 100.0, record_id="s1", points=pts)
        m_10mil = PcbSilkMark(3, "line", 112.5, 100.0, record_id="s1", points=pts, width_mil=10.0)
        m_nan = PcbSilkMark(3, "line", 112.5, 100.0, record_id="s1", points=pts, width_mil=float("nan"))
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx(_board(pads=[pad], silk_marks=[m_center_only]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx(_board(pads=[pad], silk_marks=[m_10mil]))).verdict, Verdict.FAIL)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx(_board(pads=[pad], silk_marks=[m_nan]))).verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_over_pad_closing_segment_from_parser(self):
        board = self._load_synthetic([
            '{"type":"POLY","id":"pl"}||{"layerId":3,"width":4,"path":[110,200,"L",110,100,"L",200,100,"L",110,200]}|',
        ])
        # 闭合边 (200,100)→(110,200) 沿 x+y=300 穿过焊盘中心 (140,160)；前两条边均不碰焊盘
        pad = PcbPad("U1", "1", "VCC", 140.0, 160.0, 10.0, 10.0, 1)
        b = _board(pads=[pad], silk_marks=board.silk_marks)
        r = evaluate(_a("pcb_silkscreen_over_pad", {}), _ctx(b))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

    def test_silkscreen_over_via_counts_stroke_half_width(self):
        via = PcbVia(net="VCC", x_mil=100.0, y_mil=100.0, hole_mil=10.0, diameter_mil=20.0,
                     record_id="v1", via_type="NORMAL", rule_name="")
        pts = ((115.0, 80.0), (115.0, 120.0))  # 中心线距过孔中心 15 mil；r=10+5=15 恰好相切
        m0 = PcbSilkMark(3, "line", 115.0, 100.0, record_id="s1", points=pts, width_mil=0.0)
        m20 = PcbSilkMark(3, "line", 115.0, 100.0, record_id="s1", points=pts, width_mil=20.0)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(_board(vias=[via], silk_marks=[m0]))).verdict, Verdict.PASS)
        self.assertEqual(evaluate(_a("pcb_silkscreen_over_via", {}), _ctx(_board(vias=[via], silk_marks=[m20]))).verdict, Verdict.FAIL)


class TestPourCopperGeometry(unittest.TestCase):
    def test_point_to_pour_distance_outer_hole_and_bbox(self):
        # 外框 0..200 mil，内孔 50..150 mil（源坐标 tens of mil）
        rings = _square_island(0, 0, 200, 200, hole=(50, 50, 150, 150))
        self.assertAlmostEqual(point_to_pour_copper_distance_mil(300, 100, rings), 100.0, places=5)
        self.assertEqual(point_to_pour_copper_distance_mil(20, 100, rings), 0.0)  # 外框与内孔之间的铜上
        # 孔心在内孔挖空中心 (100,100)：距内孔边 50 mil（正距离，不判为铜皮重叠）
        self.assertAlmostEqual(point_to_pour_copper_distance_mil(100, 100, rings), 50.0, places=5)
        self.assertEqual(pour_copper_bbox_mil([rings]), (0.0, 0.0, 200.0, 200.0))

    def test_pour_bbox_circle_exact(self):
        circle_paths = [[["CIRCLE", 50, 50, 20]]]  # tens of mil -> mil 半径 200，圆心 (500,500)
        self.assertEqual(pour_copper_bbox_mil(circle_paths), (300.0, 300.0, 700.0, 700.0))

    def _mh_eval(self, pour: PcbPour, fills, hx: float, keepout_mm: float, exempt: list[str] | None = None, hy: float = 50.0):
        mh = PcbPad("H1", "1", "GND", hx, hy, 120.0, 120.0, 12, hole_mil=120.0)
        b = _board(pads=[mh], pours=[pour], filled_pours=fills)
        params = {
            "designators": ["H1"],
            "keepout_radius_mm": keepout_mm,
            "exempt_nets": list(exempt or []),
        }
        return evaluate(_a("pcb_mounting_hole_clearance", params), _ctx(b))

    def test_mounting_hole_non_exempt_pour_copper_enforced(self):
        pour = PcbPour(net="VCC", layer_id=1, name="P_VCC", record_id="p1", has_fill_record=True)
        ring = _square_island(0, 0, 100, 100)  # 0..100 mil 方形铜皮
        fills = {"p1": [{"fill": True, "path": ring}]}
        # 孔心 (50,50) 在铜皮内 -> FAIL
        self.assertEqual(self._mh_eval(pour, fills, 50.0, 1.0).verdict, Verdict.FAIL)
        # 孔心 (200,50) 距铜边 100 mil = 2.54 mm -> keepout 2.0mm PASS，3.0mm FAIL
        self.assertEqual(self._mh_eval(pour, fills, 200.0, 2.0).verdict, Verdict.PASS)
        self.assertEqual(self._mh_eval(pour, fills, 200.0, 3.0).verdict, Verdict.FAIL)
        # exempt_nets 豁免 VCC 时恢复 PASS
        self.assertEqual(self._mh_eval(pour, fills, 50.0, 3.0, exempt=["VCC"]).verdict, Verdict.PASS)

    def test_mounting_hole_hole_cutout_and_missing_fill(self):
        # 外框 0..400，内孔挖空 50..350：孔心 (200,200) 在内孔中心，距内孔边 150 mil=3.81 mm
        ring_hole = _square_island(0, 0, 400, 400, hole=(50, 50, 350, 350))
        pour = PcbPour(net="VCC", layer_id=1, name="P_VCC", record_id="p1", has_fill_record=True)
        fills = {"p1": [{"fill": True, "path": ring_hole}]}
        # 若只按外框包络会误判 FAIL；正确按含孔铜皮计算距离 -> keepout 3.0mm PASS
        self.assertEqual(self._mh_eval(pour, fills, 200.0, 3.0, hy=200.0).verdict, Verdict.PASS)
        # 非豁免铺铜缺 POURED 记录 -> UNVERIFIABLE（不伪装 PASS）；豁免 GND 则照常核对 PASS
        p_nofill = PcbPour(net="VCC", layer_id=1, name="P_VCC", record_id="p1", has_fill_record=False)
        self.assertEqual(self._mh_eval(p_nofill, {}, 200.0, 3.0, hy=200.0).verdict, Verdict.UNVERIFIABLE)
        p_gnd = PcbPour(net="GND", layer_id=1, name="GND", record_id="p1", has_fill_record=False)
        self.assertEqual(self._mh_eval(p_gnd, {}, 200.0, 3.0, exempt=["GND"]).verdict, Verdict.PASS)

    def test_mounting_hole_malformed_pour_ring_unverifiable(self):
        pour = PcbPour(net="VCC", layer_id=1, name="P_VCC", record_id="p1", has_fill_record=True)
        bad = {"p1": [{"fill": True, "path": [["ARC", 999]]}]}
        self.assertEqual(self._mh_eval(pour, bad, 200.0, 3.0).verdict, Verdict.UNVERIFIABLE)


class TestNewDigestFacts(unittest.TestCase):
    def test_digest_uuid_width_padpair_and_netpair_facts(self):
        d_ldo = build_digest(os.path.join(ROOT, "cases", "ldo-3v3-min"))
        self.assertIn("f76ced004332e4ba", d_ldo)
        self.assertIn("footprint_uuid", d_ldo)

        d_dfm = build_digest(os.path.join(ROOT, "cases", "dfm-prod-min"), include_track_rule_scope=True)
        self.assertIn("### 4.14", d_dfm)
        self.assertIn("### 4.15", d_dfm)
        self.assertNotIn("PCB 文件未提供丝印线宽", d_dfm)
        self.assertIn("width=0.254mm", d_dfm)  # 10 mil 丝印线宽

        d_hv = build_digest(os.path.join(ROOT, "cases", "hv-creepage-min"), include_track_rule_scope=True)
        self.assertIn("HV_DC ↔", d_hv)
        for tok in ("PASS", "FAIL", "UNVERIFIABLE"):
            self.assertNotIn(tok, d_hv)

    def test_digest_pour_summary_and_runtime_footprint_fields(self):
        d_mh = build_digest(os.path.join(ROOT, "cases", "mounting-holes-m3"))
        self.assertIn("POURED 实际铜皮", d_mh)
        self.assertIn("铜边距离", d_mh)
        self.assertNotIn("覆铜裁剪后的实际铜皮几何（只给了边框）", d_mh)

        text, _d, _e, _a_flag = render_runtime_facts(os.path.join(ROOT, "cases", "breath-led"))
        self.assertIn("`production.sch.table`", text)
        self.assertIn("系统库 `otherProperty` 字段明细", text)
        self.assertIn("CL10A106KP8NNNC", text)


if __name__ == "__main__":
    unittest.main()
