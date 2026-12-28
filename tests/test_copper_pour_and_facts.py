"""v0.9.285 精确铺铜几何、评估器真实铜通道/静默跳过修复、意图摘录与摘要新事实测试。"""

from __future__ import annotations

import math
import os
import tempfile
import unittest

from assertboard.assertion import Assertion, Verdict
from assertboard.baseline import build_digest
from assertboard.crosscheck import build_blind_digest, extract_intent_excerpt
from assertboard.evaluators import Context, evaluate
from assertboard.evidence.pcb import (
    PcbArc,
    PcbBoard,
    PcbComponent,
    PcbPad,
    PcbPour,
    PcbTrack,
)
from assertboard.evidence.reference_plane import (
    point_to_pour_paths_distance_mil,
    pour_paths_pair_distance_mil,
    rotated_rect_to_pour_copper_distance_mil,
    rotated_rect_to_pour_paths_distance_mil,
    segment_to_pour_copper_distance_mil,
    segment_to_pour_paths_distance_mil,
)
from assertboard.evidence.schematic import parse_schematic

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DFM = os.path.join(ROOT, "cases", "dfm-prod-min")
LDO = os.path.join(ROOT, "cases", "ldo-3v3-min")


def _a(kind: str, params: dict) -> Assertion:
    return Assertion(id="T-POUR", kind=kind, description=kind, params=params, source="test")


def _board(**kw) -> PcbBoard:
    b = PcbBoard(path="mock.epcb2")
    b.copper_layer_ids = {1, 2}
    b.copper_layers = ["TOP", "BOTTOM"]
    b.outline_points = [(0.0, 0.0), (2000.0, 0.0), (2000.0, 2000.0), (0.0, 2000.0)]
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _ctx(board: PcbBoard) -> Context:
    ctx = Context(case_dir=".", netlist_path="", export_dir="", pcb_path="mock.epcb2")
    ctx._pcb = board
    ctx._pcb_loaded = True
    return ctx


def _square_island(x0: float, y0: float, x1: float, y1: float, hole: tuple | None = None) -> list:
    """以 mil 指定外矩形与可选内孔矩形，返回单个孤岛 path（POURED 坐标单位为 0.1 mil）。"""
    s = 0.1
    outer = [x0 * s, y0 * s, "L", x1 * s, y0 * s, "L", x1 * s, y1 * s, "L", x0 * s, y1 * s]
    rings = [outer]
    if hole is not None:
        hx0, hy0, hx1, hy1 = hole
        rings.append([hx0 * s, hy0 * s, "L", hx1 * s, hy0 * s, "L", hx1 * s, hy1 * s, "L", hx0 * s, hy1 * s])
    return rings


def _islands(*paths: list) -> list[dict]:
    return [{"fill": True, "path": p} for p in paths]


class TestExactPourDistances(unittest.TestCase):
    def test_segment_distance_hole_and_crossing(self):
        path = _square_island(0, 0, 400, 400, hole=(100, 100, 300, 300))
        # 两端点都在内孔挖空区内的短线：距内孔左边 x=100 精确 70 mil（右边 x=300 距离为 70）
        self.assertAlmostEqual(segment_to_pour_copper_distance_mil(170, 200, 230, 200, path), 70.0, places=5)
        # 跨越铜环的线段：两端点在铜外但线段穿过铜皮 -> 精确 0
        self.assertEqual(segment_to_pour_copper_distance_mil(-50, 200, 450, 200, path), 0.0)
        # 铜皮外侧平行线段：y=500，上边 y=400 -> 100 mil
        self.assertAlmostEqual(segment_to_pour_copper_distance_mil(50, 500, 350, 500, path), 100.0, places=5)

    def test_segment_crossing_circle_secant_not_tangent(self):
        # 整圆孤岛：圆心 (500,500) mil，半径 200 mil（POURED 坐标 50,50,r=20）
        path = [["CIRCLE", 50, 50, 20]]
        # 割线 y=480 两端点在圆外（(300,480) 距圆心 ~201 mil），但线段横穿圆内部 -> 0
        self.assertEqual(segment_to_pour_copper_distance_mil(300, 480, 700, 480, path), 0.0)
        # 圆外平行弦：y=800 -> 距圆周 100 mil
        self.assertAlmostEqual(segment_to_pour_copper_distance_mil(300, 800, 700, 800, path), 100.0, places=5)

    def test_segment_to_arc_outside_sweep_dense_check(self):
        # 起点 (20,0) ARC 90 -> (0,20)（源坐标 0.1mil 单位 -> mil 半径 200）
        outer = [20.0, 0.0, "ARC", 90, 0.0, 20.0]
        path = [outer]
        # 扇形开口内侧点（圆心附近）不在铜内；线段 (50,50)-(100,10)（mil）不碰扇形外弧但靠近圆心
        d = segment_to_pour_copper_distance_mil(50.0, 50.0, 100.0, 10.0, path)
        self.assertTrue(math.isfinite(d) and d > 0)
        # 横穿第一象限弧线的线段 -> 0
        self.assertEqual(segment_to_pour_copper_distance_mil(0.0, 100.0, 200.0, 100.0, path), 0.0)

    def test_rotated_rect_distance_and_containment(self):
        path = _square_island(0, 0, 200, 200)
        # 未旋转矩形左边 x=230，铺铜右边 x=200 -> 30 mil
        self.assertAlmostEqual(rotated_rect_to_pour_copper_distance_mil(250, 100, 40, 80, 0.0, path), 30.0, places=5)
        # 铺铜孤岛整体被矩形包住（四边均不接触铜边）-> 0
        self.assertEqual(rotated_rect_to_pour_copper_distance_mil(100, 100, 500, 500, 0.0, path), 0.0)
        # 矩形在孔内
        holed = _square_island(0, 0, 400, 400, hole=(100, 100, 300, 300))
        self.assertAlmostEqual(rotated_rect_to_pour_copper_distance_mil(200, 200, 20, 20, 0.0, holed), 90.0, places=5)

    def test_pour_pair_distance_disjoint_overlap_containment(self):
        a = [_square_island(0, 0, 100, 100)]
        b = [_square_island(300, 0, 500, 100)]
        self.assertAlmostEqual(pour_paths_pair_distance_mil(a, b), 200.0, places=5)
        c = [_square_island(50, 50, 150, 150)]
        self.assertEqual(pour_paths_pair_distance_mil(a, c), 0.0)
        # 包含关系：小铜岛在大铜岛内部、边界不相交 -> 0
        outer = [_square_island(0, 0, 400, 400)]
        inner = [_square_island(150, 150, 250, 250)]
        self.assertEqual(pour_paths_pair_distance_mil(outer, inner), 0.0)
        # 圆与圆孤岛：圆心距 500 mil、半径各 100 mil -> 净距 300 mil
        ca = [[["CIRCLE", 0, 0, 10]]]
        cb = [[["CIRCLE", 50, 0, 10]]]
        self.assertAlmostEqual(pour_paths_pair_distance_mil(ca, cb), 300.0, places=5)

    def test_multi_island_wrappers_raise_on_malformed_island(self):
        good = _square_island(0, 0, 100, 100)
        bad_paths = [good, ["ARC", 999]]
        with self.assertRaises(ValueError):
            point_to_pour_paths_distance_mil(bad_paths, 500, 500)
        with self.assertRaises(ValueError):
            segment_to_pour_paths_distance_mil(bad_paths, 500, 500, 600, 500)
        with self.assertRaises(ValueError):
            rotated_rect_to_pour_paths_distance_mil(bad_paths, 500, 500, 20, 20, 0.0)
        with self.assertRaises(ValueError):
            point_to_pour_paths_distance_mil([], 0, 0)
        with self.assertRaises(ValueError):
            pour_paths_pair_distance_mil([good], [])


class TestCreepagePourChannel(unittest.TestCase):
    def _eval(self, board: PcbBoard, min_mm: float = 2.0):
        params = {"hv_nets": ["HV"], "min_clearance_mm": min_mm}
        return evaluate(_a("pcb_creepage_hv_clearance", params), _ctx(board))

    def test_lv_pour_near_hv_track_same_layer_fails(self):
        hv_tr = PcbTrack("HV", 1, 20.0, 0, 0, 1000, 0)  # y=0，半宽 10 mil
        # GND 铺铜下边缘 y=60 mil，铜边间距 = 60 - 10 = 50 mil = 1.27 mm < 2.0 mm
        ring = [6, 6, "L", 50, 6, "L", 50, 20, "L", 6, 20]
        pour = PcbPour(net="GND", layer_id=1, name="PGND", record_id="p1", has_fill_record=True)
        r = self._eval(_board(tracks=[hv_tr], pours=[pour], filled_pours={"p1": _islands([ring])}))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("铺铜", r.evidence)
        # 若只按旧版离散图元核对，板上无任何低压离散图元（直接 UNV 而非检出铺铜违规）

    def test_same_pour_on_other_layer_passes(self):
        hv_tr = PcbTrack("HV", 1, 20.0, 0, 0, 1000, 0)
        ring = [6, 6, "L", 50, 6, "L", 50, 20, "L", 6, 20]
        pour_l2 = PcbPour(net="GND", layer_id=2, name="PGND2", record_id="p2", has_fill_record=True)
        r = self._eval(_board(tracks=[hv_tr], pours=[pour_l2], filled_pours={"p2": _islands([ring])}))
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)

    def test_hv_pour_near_lv_track_and_pour_pair(self):
        # 高压铺铜 x 6..20（源单位）= 60..200 mil，低压走线 x=210 mil、半宽 10 mil -> 铜边距 0
        lv_tr = PcbTrack("LV", 1, 20.0, 210, 0, 210, 1000)
        pour_hv = PcbPour(net="HV", layer_id=1, name="PHV", record_id="ph", has_fill_record=True)
        r = self._eval(_board(tracks=[lv_tr], pours=[pour_hv], filled_pours={"ph": _islands(_square_island(0, 0, 200, 500))}))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)

        # 高压铺铜 x 0..100 mil，低压铺铜 x 150..250 mil -> 铜边净距 50 mil = 1.27 mm < 2.0
        pour_lv = PcbPour(net="GND", layer_id=1, name="PLV", record_id="pl", has_fill_record=True)
        b_pair = _board(
            pours=[pour_hv, pour_lv],
            filled_pours={"ph": _islands(_square_island(0, 0, 100, 500)), "pl": _islands(_square_island(150, 0, 250, 500))},
        )
        self.assertEqual(self._eval(b_pair).verdict, Verdict.FAIL)
        # 同两块铺铜分处 L1 与 L2 -> 不同层无同层耦合 -> PASS
        pour_lv_l2 = PcbPour(net="GND", layer_id=2, name="PLV2", record_id="pl", has_fill_record=True)
        b_cross = _board(
            pours=[pour_hv, pour_lv_l2],
            filled_pours={"ph": _islands(_square_island(0, 0, 100, 500)), "pl": _islands(_square_island(150, 0, 250, 500))},
        )
        self.assertEqual(self._eval(b_cross).verdict, Verdict.PASS)

    def test_pour_hole_cutout_clearance_and_missing_fill_unv(self):
        # 高压走线在铺铜内孔挖空中心 (200,200)，孔 150..250 mil，铜边距中心线 49 mil，半宽 10 -> 39 mil = 0.99 mm
        hv_tr = PcbTrack("HV", 1, 20.0, 199, 200, 201, 200)
        path = _square_island(0, 0, 400, 400, hole=(150, 150, 250, 250))
        pour = PcbPour(net="GND", layer_id=1, name="PG", record_id="p1", has_fill_record=True)
        b = _board(tracks=[hv_tr], pours=[pour], filled_pours={"p1": _islands(path)})
        self.assertEqual(self._eval(b, 0.8).verdict, Verdict.PASS)
        self.assertEqual(self._eval(b, 1.2).verdict, Verdict.FAIL)

        # 铺铜缺少填充但有离散低压图元可配对时：不得静默略过铺铜报 PASS，应 UNVERIFIABLE
        lv_tr = PcbTrack("LV", 1, 20.0, 900, 900, 1000, 900)
        pour_nofill = PcbPour(net="GND", layer_id=1, name="PG", record_id="p1", has_fill_record=False)
        r = self._eval(_board(tracks=[hv_tr, lv_tr], pours=[pour_nofill], filled_pours={}), 0.5)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)


class TestTombstoneUnwiredNoSilentSkip(unittest.TestCase):
    def test_unwired_candidate_yields_unverifiable_not_fake_pass(self):
        r_mil = 0.3 / 0.0254
        pads = [
            PcbPad("R1", "1", "A1", 100, 100, 20, 20, 1),
            PcbPad("R1", "2", "B1", 140, 100, 20, 20, 1),
            PcbPad("R3", "1", "A3", 300, 100, 20, 20, 1),
            PcbPad("R3", "2", "GND", 340, 100, 20, 20, 1),
        ]
        tracks = [
            PcbTrack("A1", 1, r_mil, 80, 100, 110, 100),
            PcbTrack("B1", 1, r_mil, 130, 100, 160, 100),
            PcbTrack("A3", 1, r_mil, 280, 100, 310, 100),  # R3 仅 pin 1 有走线，pin 2 仅靠铺铜
        ]
        b = _board(
            components={"R1": PcbComponent("R1", 120, 100, 0.0, 1), "R3": PcbComponent("R3", 320, 100, 0.0, 1)},
            pads=pads,
            tracks=tracks,
        )
        res = evaluate(_a("pcb_tombstone_pad_symmetry", {"designators": ["R1", "R3"]}), _ctx(b))
        self.assertEqual(res.verdict, Verdict.UNVERIFIABLE, res.evidence)
        self.assertIn("R3.2", (res.evidence or "") + (res.note or ""))

    def test_existing_violation_still_fails_with_unwired_candidate(self):
        r_mil = 0.3 / 0.0254
        comps = {d: PcbComponent(d, 120 + i * 100, 100, 0.0, 1) for i, d in enumerate(("R1", "R2", "R3"))}
        pads = [
            PcbPad("R1", "1", "A1", 100, 100, 20, 20, 1), PcbPad("R1", "2", "B1", 140, 100, 20, 20, 1),
            PcbPad("R2", "1", "A2", 200, 100, 20, 20, 1), PcbPad("R2", "2", "B2", 240, 100, 20, 20, 1),
            PcbPad("R3", "1", "A3", 300, 100, 20, 20, 1), PcbPad("R3", "2", "GND", 340, 100, 20, 20, 1),
        ]
        tracks = [
            PcbTrack("A1", 1, r_mil, 80, 100, 110, 100), PcbTrack("B1", 1, r_mil, 130, 100, 160, 100),
            PcbTrack("A2", 1, 3 * r_mil, 175, 100, 215, 100), PcbTrack("B2", 1, r_mil, 230, 100, 260, 100),
            PcbTrack("A3", 1, r_mil, 280, 100, 310, 100),
        ]
        b = _board(components=comps, pads=pads, tracks=tracks)
        res = evaluate(_a("pcb_tombstone_pad_symmetry", {"designators": ["R1", "R2", "R3"]}), _ctx(b))
        self.assertEqual(res.verdict, Verdict.FAIL, res.evidence)
        self.assertTrue(any(v.designator == "R2" for v in res.violations))


class TestSlotExactRectAndArc(unittest.TestCase):
    PARAMS = {
        "cutouts": [{"name": "slot1", "x_min_mm": 8.0, "y_min_mm": 3.0, "x_max_mm": 10.0, "y_max_mm": 7.0}],
        "min_clearance_mm": 0.5,
    }

    def test_elongated_pad_circumcircle_false_positive_fixed(self):
        # 开槽右边界 x=10mm；焊盘宽 0.6mm 高 2.0mm，中心 x=11mm -> 真实铜边净距 0.7mm >= 0.5mm。
        # 旧外接圆半径 hypot(0.3,1.0)=1.044mm -> 左沿 11-1.044=9.956mm 落入槽内会误报 0mm。
        pad = PcbPad("J1", "1", "VCC", 11.0 / 0.0254, 5.0 / 0.0254, 0.6 / 0.0254, 2.0 / 0.0254, 1)
        r = evaluate(_a("pcb_slot_and_board_cutout_clearance", self.PARAMS), _ctx(_board(pads=[pad])))
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)
        # 焊盘左移 0.3mm 使真实铜边距降为 0.4mm < 0.5mm -> 精确判 FAIL
        pad_near = PcbPad("J1", "1", "VCC", 10.7 / 0.0254, 5.0 / 0.0254, 0.6 / 0.0254, 2.0 / 0.0254, 1)
        self.assertEqual(
            evaluate(_a("pcb_slot_and_board_cutout_clearance", self.PARAMS), _ctx(_board(pads=[pad_near]))).verdict,
            Verdict.FAIL,
        )

    def test_copper_arc_clearance_enforced(self):
        arc_near = PcbArc(net="VCC", layer_id=1, width_mil=10.0,
                          x1=10.6 / 0.0254, y1=5.0 / 0.0254, x2=11.0 / 0.0254, y2=5.4 / 0.0254, angle_deg=90.0)
        r = evaluate(_a("pcb_slot_and_board_cutout_clearance", self.PARAMS), _ctx(_board(arcs=[arc_near])))
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        arc_far = PcbArc(net="VCC", layer_id=1, width_mil=10.0,
                         x1=12.0 / 0.0254, y1=5.0 / 0.0254, x2=12.4 / 0.0254, y2=5.4 / 0.0254, angle_deg=90.0)
        self.assertEqual(
            evaluate(_a("pcb_slot_and_board_cutout_clearance", self.PARAMS), _ctx(_board(arcs=[arc_far]))).verdict,
            Verdict.PASS,
        )


class TestIntentExcerptAndPinFacts(unittest.TestCase):
    def test_section_ref_and_chinese_sec_ref(self):
        ex7 = extract_intent_excerpt(DFM, "intent.md §7 通用 DFM")
        self.assertIn("## 7. 通用 DFM 工艺验收基线", ex7)
        self.assertIn("立碑", ex7)
        ex1 = extract_intent_excerpt(DFM, "intent.md 第 1 节")
        self.assertIn("板子做什么", ex1)

    def test_selection_md_and_multi_file_and_verdict_filter(self):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "selection.md"), "w", encoding="utf-8") as f:
                f.write("# 选型\n\n## 2 引脚事实\nD1 pin2 阳极 PASS 不得保留\n\n### 2.1 子节\n阳极编号说明\n\n## 3 其它\n无关段落\n")
            with open(os.path.join(td, "intent.md"), "w", encoding="utf-8") as f:
                f.write("# 意图\n\n## 5 电源\n电源正文\n")
            ex = extract_intent_excerpt(td, "selection.md §2")
            self.assertIn("阳极编号说明", ex)  # 自动包含下级子章节 2.1
            self.assertNotIn("无关段落", ex)  # 不含同级 §3
            self.assertNotIn("PASS", ex)  # 含判定词行被剔除
            multi = extract_intent_excerpt(td, "intent.md §5 与 selection.md §2")
            self.assertIn("电源正文", multi)
            self.assertIn("阳极编号说明", multi)

    def test_path_traversal_and_non_utf8_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            outside = os.path.join(os.path.dirname(td), "outside_secret.md")
            with open(outside, "w", encoding="utf-8") as f:
                f.write("## 1 秘密\nTOP_SECRET_CONTENT\n")
            try:
                ex = extract_intent_excerpt(td, f"{outside} §1")
                self.assertNotIn("TOP_SECRET_CONTENT", ex)
            finally:
                os.remove(outside)
            with open(os.path.join(td, "bad.md"), "wb") as f:
                f.write(b"## 1 \xff\xfe\ninvalid utf8")
            self.assertEqual(extract_intent_excerpt(td, "bad.md §1"), "")
            # 文件名含 assertion 的一律拒绝读取
            self.assertEqual(extract_intent_excerpt(td, "my-assertions.md §1"), "")

    def test_symbol_pin_names_and_blind_digest_sections(self):
        sch = parse_schematic(os.path.join(LDO, "sch", "Schematic1", "P1.esch2"))
        d1 = [c for c in sch.all_components() if c.designator == "D1"][0]
        self.assertEqual(d1.pin_names, {"1": "-", "2": "+"})
        self.assertEqual(d1.to_dict().get("pin_names"), {"1": "-", "2": "+"})

        rich = build_digest(LDO, include_track_rule_scope=True)
        plain = build_digest(LDO)
        self.assertIn("### 1.4 符号引脚号", rich)
        self.assertIn("| D1 | 2 | + | LED_A |", rich)
        self.assertIn("| D1 | 1 | - | GND |", rich)
        self.assertNotIn("### 1.4 符号引脚号", plain)
        self.assertNotIn("### 4.16", plain)

        meta_path = os.path.join(LDO, "assertions.json")
        import json
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        blind = build_blind_digest(LDO, meta.get("project"))
        for heading in ("### 1.4", "### 4.16", "### 4.17", "### 4.18", "### 4.19"):
            self.assertIn(heading, blind)
        for bad in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
            self.assertNotIn(bad, blind)
        for item in meta.get("assertions", []):
            aid = item.get("id", "")
            if aid:
                self.assertNotIn(aid, blind)


if __name__ == "__main__":
    unittest.main()
