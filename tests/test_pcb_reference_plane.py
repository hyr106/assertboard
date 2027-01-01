import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from assertboard.assertion import Assertion, Verdict
from assertboard.evaluators import Context, evaluate
from assertboard.evidence.pcb import PcbBoard, PcbPour, PcbTrack, load_pcb
from assertboard.evidence.reference_plane import reference_gaps
from assertboard.llm.prompt import KIND_SPECS, check_param_types


KIND = "pcb_reference_plane_gap"
OUTER = [-1, -3, "L", 11, -3, 11, 3, -1, 3, -1, -3]
CUTOUT = [4, -1, "L", 6, -1, 6, 1, 4, 1, 4, -1]


class TestPcbReferencePlane(unittest.TestCase):
    def setUp(self):
        self.trace = PcbTrack("USB_DP", 1, 6, 0, 0, 100, 0, record_id="trace")
        self.board = PcbBoard(
            path="board.epcb2", copper_layer_ids={1, 2, 15}, tracks=[self.trace],
            pours=[PcbPour("GND", 15, record_id="pour", has_fill_record=True)],
            filled_pours={"pour": [{"fill": True, "path": [OUTER]}]},
        )
        self.params = {**KIND_SPECS[KIND]["example"]["params"], "track_ids": ["trace"]}

    def result(self):
        ctx = Context(case_dir="", netlist_path="", export_dir="")
        ctx._pcb, ctx._pcb_loaded = self.board, True
        return evaluate(Assertion.from_dict({"id": "RP", "kind": KIND, "params": self.params}), ctx)

    def test_long_chain_preserves_full_length_and_midpoint(self):
        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        self.board.tracks = []
        for i in range(40):
            a, b = 40 + i / 2, 40 + (i + 1) / 2
            if i % 2:
                a, b = b, a
            self.board.tracks.append(PcbTrack("USB_DP", 1, 6, a, 0, b, 0, record_id=str(i)))
        self.board.tracks.reverse()
        self.params.pop("track_ids")
        result = self.result()
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(result.violations[0].actual, "0.508 mm")
        self.assertEqual(result.violations[0].pcb_x_mm, "1.27")
        self.params["max_gap_mm"] = 0.508
        self.assertEqual(self.result().verdict, Verdict.PASS)

    def test_bounded_branch_search_cannot_clear_an_unresolved_gap(self):
        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        self.board.tracks = [PcbTrack("USB_DP", 1, 6, i, 0, i + 1, 0, record_id=str(i))
                             for i in range(40, 60)]
        self.board.tracks.append(PcbTrack("USB_DP", 1, 6, 50, 0, 50, 1, record_id="spur"))
        self.params.pop("track_ids")
        self.params["max_gap_mm"] = 0.5
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)
        self.params["max_gap_mm"] = 0.2
        self.assertEqual(self.result().verdict, Verdict.FAIL)

    def test_duplicate_traces_cannot_double_the_physical_gap(self):
        from assertboard.evidence.reference_plane import merge_connected_gaps

        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        self.board.tracks = [
            PcbTrack("USB_DP", 1, 6, a, 0, b, 0, record_id=str(i))
            for i, (a, b) in enumerate([(40, 50), (50, 40), (40, 50), (50, 60)])
        ]
        self.params.pop("track_ids")
        self.params["max_gap_mm"] = 0.508
        self.assertEqual(self.result().verdict, Verdict.PASS)
        self.params["max_gap_mm"] = 0.507
        self.assertEqual(self.result().violations[0].actual, "0.508 mm")
        # A reversed partial interval duplicates only its corresponding physical gap.
        t, reverse = self.board.tracks[:2]
        gaps = merge_connected_gaps([(t, [(0, 3), (6, 10)]), (reverse, [(7, 10)])])
        self.assertEqual(sorted(g.length_mil for g in gaps), [3, 4])

    def test_junctions_do_not_join_different_layers_or_nets(self):
        from assertboard.evidence.reference_plane import merge_connected_gaps

        tracks = [self.trace, PcbTrack("USB_DP", 2, 6, 100, 0, 120, 0, record_id="back"),
                  PcbTrack("USB_DM", 1, 6, 100, 0, 130, 0, record_id="other")]
        gaps = merge_connected_gaps([(t, [(0, t.length_mil)]) for t in tracks])
        self.assertEqual(sorted(g.length_mil for g in gaps), [20, 30, 100])

    def test_extreme_coordinates_do_not_overflow_grid_or_dedup(self):
        import math
        from assertboard.evidence.reference_plane import merge_connected_gaps

        far_ok = PcbTrack("USB_DP", 1, 6, 1e16, 0.0, 1e16, 10.0, record_id="far_ok")
        huge = PcbTrack("USB_DP", 1, 6, 1e308, 0.0, 1e308, 20.0, record_id="huge")
        nonfinite = PcbTrack("USB_DP", 1, 6, math.inf, 0.0, math.inf, 10.0, record_id="inf")
        gaps = merge_connected_gaps([
            (far_ok, [(0.0, 10.0)]),
            (huge, [(0.0, 20.0)]),
            (nonfinite, [(0.0, 10.0)]),
            (self.trace, [(0.0, 1e308)]),
        ])
        self.assertTrue(gaps)
        self.assertTrue(all(math.isfinite(g.length_mil) for g in gaps))
        lengths = [g.length_mil for g in gaps]
        self.assertIn(10.0, lengths)
        self.assertIn(20.0, lengths)
        self.assertIn(100.0, lengths)
        for g in gaps:
            self.assertTrue(math.isfinite(g.midpoint_mil[0]) and math.isfinite(g.midpoint_mil[1]))
            if g.length_mil in (10.0, 20.0):
                self.assertFalse(g.complete)
            if g.length_mil == 100.0:
                self.assertTrue(g.complete)

        # Codex 交叉验证回归：极大坐标同网同层首尾相接不得静默判为 complete=True
        t1 = PcbTrack("USB_DP", 1, 6, 1e16, 0.0, 1e16, 10.0, record_id="far1")
        t2 = PcbTrack("USB_DP", 1, 6, 1e16, 10.0, 1e16, 20.0, record_id="far2")
        pair_gaps = merge_connected_gaps([(t1, [(0.0, 10.0)]), (t2, [(0.0, 10.0)])])
        self.assertTrue(pair_gaps)
        if len(pair_gaps) > 1:
            self.assertTrue(all(not g.complete for g in pair_gaps))
        else:
            self.assertEqual(pair_gaps[0].length_mil, 20.0)

        # _chain_midpoint 跨越 ±1e308 时不得因 b-a 溢出产生 nan/inf
        from assertboard.evidence.reference_plane import GapSegment, _chain_midpoint

        wide = GapSegment(
            track=self.trace,
            start_mil=0.0,
            end_mil=10.0,
            p_start=(-1e308, 0.0),
            p_end=(1e308, 0.0),
            at_track_start=True,
            at_track_end=True,
        )
        mx, my = _chain_midpoint([(wide, False)])
        self.assertTrue(math.isfinite(mx) and math.isfinite(my))
        self.assertEqual(mx, 0.0)

    def test_filled_outline_passes_then_hole_fails_with_location(self):
        self.assertEqual(self.result().verdict, Verdict.PASS)
        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        result = self.result()
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(result.violations[0].actual, "0.508 mm")
        self.assertEqual(result.violations[0].pcb_x_mm, "1.27")
        self.assertEqual(result.violations[0].pcb_y_mm, "0")
        self.params["max_gap_mm"] = 0.508
        self.assertEqual(self.result().verdict, Verdict.PASS)

    def test_fill_unions_same_net_only_and_excludes_thermal_strokes(self):
        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        self.board.filled_pours["pour"].append({"fill": False, "path": [CUTOUT]})
        other = PcbPour("5V", 15, record_id="other", has_fill_record=True)
        self.board.pours.append(other)
        self.board.filled_pours["other"] = [{"fill": True, "path": [CUTOUT]}]
        self.assertEqual(self.result().verdict, Verdict.FAIL)
        other.net = "GND"
        self.assertEqual(self.result().verdict, Verdict.PASS)

    def test_two_arcs_measure_an_off_center_circular_hole(self):
        ring = [3, -1, "ARC", 180, 7, -1, "ARC", 180, 3, -1]
        [(start, end)] = reference_gaps(self.trace, [[OUTER, ring]])
        self.assertAlmostEqual(start, 50 - 300 ** 0.5)
        self.assertAlmostEqual(end, 50 + 300 ** 0.5)

    def test_missing_and_unsupported_evidence_are_not_treated_as_coverage(self):
        self.board.filled_pours.clear()
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)
        self.board.filled_pours["pour"] = [{"fill": True, "path": [[0, 0, "UNKNOWN", 1, 1]]}]
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)
        self.board.filled_pours["pour"] = [{"fill": True, "path": [OUTER]}]
        self.board.plane_layer_ids.add(15)
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)

    def test_arc_tracks_require_review_when_no_explicit_line_ids(self):
        self.board.unmodeled_copper = [{"type": "ARC", "net": "USB_DP", "layer_id": 1, "id": "arc"}]
        self.assertEqual(self.result().verdict, Verdict.PASS)
        del self.params["track_ids"]
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)

    def test_model_and_evaluator_validate_the_same_intent(self):
        self.assertEqual(check_param_types(KIND, self.params), [])
        for invalid in ({"reference_layer_id": 1}, {"max_gap_mm": True}, {"max_gap_mm": -0.1},
                        {"track_ids": []}, {"track_ids": ["trace", "trace"]}):
            with self.subTest(invalid=invalid):
                self.params.update(invalid)
                self.assertTrue(check_param_types(KIND, self.params))
                self.assertEqual(self.result().verdict, Verdict.ERROR)
                self.params = {**KIND_SPECS[KIND]["example"]["params"], "track_ids": ["trace"]}

    def test_newer_fill_tombstone_cannot_reuse_old_copper(self):
        def record(head, body):
            return f"{json.dumps(head)}||{json.dumps(body)}|\n"

        fill_id = json.dumps(["POURED", "pour"])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.epcb2"
            path.write_text(
                record({"type": "DOCHEAD"}, {"docType": "PCB", "uuid": "board"})
                + record({"type": "POURED", "id": fill_id, "ticket": 4}, {})
                + record({"type": "POURED", "id": fill_id, "ticket": 3}, {"pourFill": [{"fill": True}]}),
                encoding="utf-8",
            )
            board = load_pcb(str(path))
        self.assertEqual(board.filled_pours, {"pour": None})

    def test_cross_segment_gap_merges_across_shared_vertex(self):
        """走线在缺口中间被折弯或分段打断时，跨段连续缺口必须合并判定，不能因为单段未超限而漏检。"""
        # Cutout covers x=[40..60] mil, y=[-10..10] mil (in 10-mil units: 4..6, -1..1).
        # Split trace into two connected straight segments meeting at (50, 0) mil inside the cutout:
        # seg1: (0,0)->(50,0) has 10 mil (0.254 mm) uncovered at its end;
        # seg2: (50,0)->(100,0) has 10 mil (0.254 mm) uncovered at its start;
        # Combined continuous gap = 20 mil = 0.508 mm > 0.3 mm!
        seg1 = PcbTrack("USB_DP", 1, 6, 0, 0, 50, 0, record_id="seg1")
        seg2 = PcbTrack("USB_DP", 1, 6, 50, 0, 100, 0, record_id="seg2")
        self.board.tracks = [seg1, seg2]
        self.board.filled_pours["pour"][0]["path"].append(CUTOUT)
        self.params["track_ids"] = ["seg1", "seg2"]
        self.params["max_gap_mm"] = 0.3
        res = self.result()
        self.assertEqual(res.verdict, Verdict.FAIL)
        self.assertEqual(len(res.violations), 1)
        self.assertEqual(res.violations[0].actual, "0.508 mm")
        self.assertIn("跨段连续缺口", res.violations[0].detail)
        self.assertIn("seg1", res.violations[0].detail)
        self.assertIn("seg2", res.violations[0].detail)
        self.assertEqual(res.violations[0].pcb_x_mm, "1.27")
        self.assertEqual(res.violations[0].pcb_y_mm, "0")

        # 45-degree bend inside the same cutout also merges continuously
        # seg2b goes from (50,0) to (60,10) (length 14.142 mil, all inside x[40..60], y[-10..10])
        seg2b = PcbTrack("USB_DP", 1, 6, 50, 0, 60, 10, record_id="seg2b")
        self.board.tracks = [seg1, seg2b]
        self.params["track_ids"] = ["seg1", "seg2b"]
        res_bend = self.result()
        self.assertEqual(res_bend.verdict, Verdict.FAIL)
        self.assertGreater(float(res_bend.violations[0].actual.split()[0]), 0.61)

        # Disconnected segments (gap does not reach shared vertex) must NOT be falsely merged
        seg_a = PcbTrack("USB_DP", 1, 6, 0, 0, 45, 0, record_id="seg_a")   # 5 mil uncovered
        seg_b = PcbTrack("USB_DP", 1, 6, 55, 0, 100, 0, record_id="seg_b") # 5 mil uncovered, 10 mil away
        self.board.tracks = [seg_a, seg_b]
        self.params["track_ids"] = ["seg_a", "seg_b"]
        self.assertEqual(self.result().verdict, Verdict.PASS)

        # 批次 AV：merge_connected_gaps / point_in_pour_island / reference_gaps 畸形输入不抛裸异常
        from unittest import mock
        from assertboard.evidence.reference_plane import merge_connected_gaps, point_in_pour_island

        self.assertEqual(merge_connected_gaps(None), [])
        self.assertEqual(merge_connected_gaps(123), [])
        self.assertEqual(merge_connected_gaps([None, (None, None), "bad"]), [])
        ok_piece = merge_connected_gaps([
            (self.trace, [("bad", 1), (0, 10**5000), (float("nan"), 5), (5, 4), (-50, 10), (80, 500)]),
        ])
        self.assertEqual(len(ok_piece), 2)
        self.assertAlmostEqual(ok_piece[0].segments[0].start_mil, 0.0)
        self.assertAlmostEqual(ok_piece[0].length_mil, 10.0)
        with self.assertRaises(ValueError):
            point_in_pour_island("bad", 0.0, [OUTER])
        with self.assertRaises(ValueError):
            point_in_pour_island(float("nan"), 0.0, [OUTER])
        with self.assertRaises(ValueError):
            reference_gaps(self.trace, None)
        with self.assertRaises(ValueError):
            reference_gaps(None, [[OUTER]])

        # 求值器层：reference_gaps / merge_connected_gaps 内部异常一律归入 UNVERIFIABLE 而非抛错或误报
        self.board.tracks = [self.trace]
        self.board.filled_pours["pour"] = [{"fill": True, "path": [OUTER]}]
        self.params = {**KIND_SPECS[KIND]["example"]["params"], "track_ids": ["trace"], "max_gap_mm": 0.3}
        with mock.patch("assertboard.evaluators.reference_gaps", side_effect=TypeError("bad geom")):
            self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)
        with mock.patch("assertboard.evaluators.merge_connected_gaps", side_effect=ValueError("merge boom")):
            self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)

        # 差分对耦合与跨分割求值器同样受 merge_connected_gaps / reference_gaps 异常保护
        b_dp = PcbBoard(path="dp.epcb2", copper_layer_ids={1, 15})
        b_dp.tracks = [
            PcbTrack("USB_DP", 1, 4.0, 0.0, 0.0, 100.0, 0.0, record_id="p1"),
            PcbTrack("USB_DN", 1, 4.0, 0.0, 10.0, 100.0, 10.0, record_id="n1"),
        ]
        b_dp.pours = [PcbPour("GND", 15, record_id="rp", has_fill_record=True)]
        b_dp.filled_pours = {"rp": [{"fill": True, "path": [OUTER]}]}
        dp_a = Assertion.from_dict({
            "id": "DP1", "kind": "pcb_diff_pair_coupling_and_split",
            "params": {
                "positive_net": "USB_DP", "negative_net": "USB_DN",
                "gap_range_mm": [0.05, 0.5], "reference_net": "GND",
                "reference_layer_id": 15, "max_split_gap_mm": 0.25,
            },
        })
        dp_ctx = Context(case_dir="", netlist_path="", export_dir="")
        dp_ctx._pcb, dp_ctx._pcb_loaded = b_dp, True
        self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.PASS)
        # 注入参考层分割缺口（10-mil 单位 CUTOUT 覆盖 x=[40..60] mil）：跨分割检查必须真实检出而非永远 UNVERIFIABLE
        b_dp.filled_pours = {"rp": [{"fill": True, "path": [OUTER, CUTOUT]}]}
        split_res = evaluate(dp_a, dp_ctx)
        self.assertEqual(split_res.verdict, Verdict.FAIL, split_res.note or split_res.evidence)
        self.assertTrue(any("跨参考分割缺口" in v.actual for v in split_res.violations))
        self.assertEqual(split_res.violations[0].actual, "跨参考分割缺口 0.5080 mm")
        # 仅含 fill=False（热焊盘/非铺铜笔画）记录时不得当作正铜填充计算，仍判 UNVERIFIABLE
        b_dp.filled_pours = {"rp": [{"fill": False, "path": [OUTER]}]}
        self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.UNVERIFIABLE)
        # 裸 list 路径格式（原生简单 pourFill）视为正铜覆盖路径
        b_dp.filled_pours = {"rp": [[OUTER]]}
        self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.PASS)
        b_dp.filled_pours = {"rp": [[OUTER, CUTOUT]]}
        self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.FAIL)
        b_dp.filled_pours = {"rp": [{"fill": True, "path": [OUTER]}]}
        # pcb_reference_plane_gap 仅含 fill=False 热笔画且无正铜时判 UNVERIFIABLE，不把整条走线误判为缺口
        self.board.tracks = [self.trace]
        self.board.filled_pours["pour"] = [{"fill": False, "path": [OUTER]}]
        self.assertEqual(self.result().verdict, Verdict.UNVERIFIABLE)
        self.board.filled_pours["pour"] = [[OUTER]]
        self.assertEqual(self.result().verdict, Verdict.PASS)
        b_dp.filled_pours = {"rp": [{"fill": True, "path": [OUTER]}]}
        with mock.patch("assertboard.evaluators.reference_gaps", side_effect=TypeError("geom boom")):
            self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.UNVERIFIABLE)
        with mock.patch("assertboard.evaluators.merge_connected_gaps", side_effect=TypeError("merge boom")):
            self.assertEqual(evaluate(dp_a, dp_ctx).verdict, Verdict.UNVERIFIABLE)

    def test_large_radius_circle_and_arc_half_chord_do_not_overflow(self):
        import math
        from assertboard.evidence.reference_plane import _arc_crossings, _ring_intervals

        proj = lambda x, y: (x * 10.0, y * 10.0)
        iv = _ring_intervals(["CIRCLE", 0.0, 0.0, 1e199], proj, 100.0)
        self.assertEqual(len(iv), 1)
        self.assertTrue(math.isfinite(iv[0][0]) and math.isfinite(iv[0][1]))
        self.assertTrue(math.isclose(iv[0][0], -1e200))
        self.assertTrue(math.isclose(iv[0][1], 1e200))

        iv2 = _ring_intervals(["CIRCLE", 0.0, 6e198, 1e199], proj, 100.0)
        self.assertEqual(len(iv2), 1)
        self.assertTrue(math.isclose(iv2[0][0], -8e199))
        self.assertTrue(math.isclose(iv2[0][1], 8e199))

        with self.assertRaises(ValueError):
            _ring_intervals(["CIRCLE", 0.0, 0.0, 1e308], proj, 100.0)

        xs = _arc_crossings((0.0, -1e200), (0.0, 1e200), 180.0, 100.0)
        self.assertEqual(len(xs), 1)
        self.assertTrue(math.isfinite(xs[0]))
        self.assertTrue(math.isclose(xs[0], 1e200))

    def test_large_coord_circle_intersections_and_segment_arc_hit_do_not_overflow(self):
        import math
        from assertboard.evidence.reference_plane import _circle_arc_intersections, _segment_hits_arc

        pts = _circle_arc_intersections(0.0, 0.0, 1e200, 1e200, 0.0, 1e200)
        self.assertEqual(len(pts), 2)
        expected_y = math.sqrt(3.0) / 2.0 * 1e200
        for px, py in pts:
            self.assertTrue(math.isfinite(px) and math.isfinite(py))
            self.assertTrue(math.isclose(px, 5e199))
            self.assertTrue(math.isclose(abs(py), expected_y))

        self.assertEqual(_circle_arc_intersections(-1e308, 0.0, 1e200, 1e308, 0.0, 1e200), [])
        self.assertTrue(_segment_hits_arc(-2e200, 0.0, 2e200, 0.0, ("C", 0.0, 0.0, 1e200)))
        self.assertFalse(_segment_hits_arc(-2e200, 2e200, 2e200, 2e200, ("C", 0.0, 0.0, 1e200)))
        self.assertTrue(_segment_hits_arc(0.0, 0.0, 2e200, 0.0, ("A", 0.0, 0.0, 1e200, -0.5, 1.0)))

    def test_segment_to_circle_distance_avoids_length_squared_overflow(self):
        import math
        from assertboard.evidence.reference_plane import _segment_to_primitive_distance_mil

        d = _segment_to_primitive_distance_mil(-2e200, 1.5e200, 2e200, 1.5e200, ("C", 0.0, 0.0, 1e200))
        self.assertTrue(math.isfinite(d))
        self.assertTrue(math.isclose(d, 5e199))

    def test_merge_connected_gaps_preserves_huge_length_gap_and_point_along_no_overflow(self):
        import math
        from assertboard.evidence.reference_plane import _point_along, merge_connected_gaps

        wide = PcbTrack("SIG", 1, 6, -1e308, 0.0, 1e308, 0.0, record_id="wide")
        self.assertEqual(_point_along(wide, 0.0, 1e308), (-1e308, 0.0))
        self.assertEqual(_point_along(wide, 5e307, 1e308), (0.0, 0.0))

        t1 = PcbTrack("SIG", 1, 6, 0.0, 0.0, 1e305, 0.0, record_id="t1")
        t2 = PcbTrack("SIG", 1, 6, 1e305, 0.0, 0.0, 0.0, record_id="t2")
        gaps = merge_connected_gaps([(t1, [(0.0, 1e305)]), (t2, [(0.0, 1e305)])])
        self.assertEqual(len(gaps), 1)
        gap = gaps[0]
        self.assertTrue(math.isclose(gap.length_mil, 1e305))
        self.assertIs(gap.complete, False)
        self.assertTrue(math.isfinite(gap.midpoint_mil[0]) and math.isfinite(gap.midpoint_mil[1]))
        self.assertTrue(math.isclose(gap.midpoint_mil[0], 5e304))
