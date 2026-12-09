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
