"""解析完整性与「未建模铜皮」降级测试。

为什么单独一个文件
------------------
这一组测试守的是两条防线，都属于「引擎不能骗人」的范畴：

1. **解析完整性**：解析失败几乎从不报错，只会让数据静默变少。
   （已踩过两次：PAD_NET 的 id 未 json.loads → 焊盘数 0；magic 取值漂移 → 校验被跳过。）
   `pcb_parse_integrity` 必须能在解析失败时 FAIL，且空 body 不得被误算成解析失败。

2. **未建模铜皮降级**：铺铜不参与连通性判定。若某网络被判分裂、但板上存在
   可能与它导通的未建模铜几何，必须返回 UNVERIFIABLE 而不是 FAIL——
   否则会把建模边界误报成设计缺陷。

测试立场：每条新行为都必须有**能触发**的用例。只验证「不降级」等于没测降级逻辑。
"""

from __future__ import annotations

import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence import load_pcb  # noqa: E402
from assertboard.evidence.connectivity import analyze_board  # noqa: E402
from assertboard.evidence.pcb import PcbPour  # noqa: E402

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")
NETLIST = os.path.join(CASE, "export", "breath-led-netlist.net")
EXPORT = os.path.join(CASE, "export")
PCB = os.path.join(CASE, "pcb", "PCB1.epcb2")

# 案例 1 中删除该网络走线即可制造分裂（唯一走线，删后只剩焊盘）
SPLIT_NET = "N2_LED"


def make_ctx() -> Context:
    return Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT, pcb_path=PCB)


def assertion(kind: str, params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict({"id": aid, "kind": kind, "description": "测试", "params": params})


def ctx_with_board(board) -> Context:
    ctx = make_ctx()
    ctx._pcb = board
    ctx._pcb_loaded = True
    ctx._conn = None
    return ctx


def split_board():
    """返回删掉 SPLIT_NET 全部走线的板（该网络必然分裂）。"""
    b = copy.deepcopy(load_pcb(PCB))
    b.tracks = [t for t in b.tracks if t.net != SPLIT_NET]
    return b


class TestParseStats(unittest.TestCase):
    """解析统计必须如实反映文件状况。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_real_board_has_no_parse_failures(self):
        s = self.board.parse_stats
        self.assertEqual(s.bad_records, 0, "案例 1 不应有解析失败记录")
        self.assertGreater(s.lines, 1000)

    def test_empty_body_records_are_counted_not_treated_as_failure(self):
        """案例 1 实测存在空 body 的 POLY 记录，必须被统计但不算解析失败。

        若把空 body 算成失败，真实工程会被误判为「解析不完整」。
        """
        s = self.board.parse_stats
        self.assertGreaterEqual(s.empty_body.get("POLY", 0), 2)
        self.assertEqual(s.bad_records, 0)

    def test_only_enabled_copper_layers_count(self):
        """未启用的内层（Inner1..Inner32）不得计入铜层。"""
        self.assertEqual(sorted(self.board.copper_layer_ids), [1, 2])

    def test_real_board_has_no_pour(self):
        """案例 1 无铺铜——这是「铺铜解析无实测数据可验证」这一结论的依据。"""
        self.assertEqual(self.board.pours, [])
        self.assertEqual(self.board.unmodeled_copper, [])

    def test_bad_head_and_bad_body_are_counted(self):
        with open(PCB, encoding="utf-8") as f:
            raw = f.read()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "broken.epcb2")
            with open(p, "w", encoding="utf-8") as f:
                f.write("这不是JSON||{}\n")
                f.write('{"type":"LINE","id":"x"}||{不是JSON}|\n')
                f.write(raw)
            b = load_pcb(p)
        self.assertEqual(b.parse_stats.bad_head, 1)
        self.assertEqual(b.parse_stats.bad_body, 1)
        self.assertEqual(b.parse_stats.bad_records, 2)

    def test_duplicate_json_keys_in_pcb_records_are_counted_as_bad(self):
        with open(PCB, encoding="utf-8") as f:
            raw = f.read()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "dup-keys.epcb2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"LINE","type":"PAD","id":"x"}||{}\n')
                f.write('{"type":"LINE","id":"y"}||{"width":3,"width":10}|\n')
                f.write(raw)
            b = load_pcb(p)
        self.assertEqual(b.parse_stats.bad_head, 1)
        self.assertEqual(b.parse_stats.bad_body, 1)
        self.assertEqual(b.parse_stats.bad_records, 2)

    def test_non_object_head_and_body_json_are_counted_not_crashing(self):
        with open(PCB, encoding="utf-8") as f:
            raw = f.read()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "wrong-types.epcb2")
            with open(p, "w", encoding="utf-8") as f:
                f.write("[1,2,3]||{}\n")
                f.write('{"type":"LINE","id":"x"}||[1,2,3]\n')
                f.write(raw)
            b = load_pcb(p)
        self.assertEqual(b.parse_stats.bad_head, 1)
        self.assertEqual(b.parse_stats.bad_body, 1)
        self.assertEqual(b.parse_stats.bad_records, 2)


class TestParseIntegrityAssertion(unittest.TestCase):
    """pcb_parse_integrity 必须能 FAIL，且不能把空 body 误判为失败。"""

    def test_real_board_passes(self):
        r = evaluate(assertion("pcb_parse_integrity", {"max_bad_records": 0}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("解析失败 0 条", r.evidence)

    def test_forbid_empty_types_can_fail(self):
        """反向用例：禁止空 body 的 POLY，案例 1 必须 FAIL。"""
        r = evaluate(
            assertion("pcb_parse_integrity", {"forbid_empty_types": ["POLY"]}), make_ctx()
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("POLY", r.violations[0].actual)

    def test_forbid_absent_type_passes(self):
        r = evaluate(
            assertion("pcb_parse_integrity", {"forbid_empty_types": ["ARC"]}), make_ctx()
        )
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_bad_records_can_fail(self):
        board = copy.deepcopy(load_pcb(PCB))
        board.parse_stats.bad_head = 3
        r = evaluate(assertion("pcb_parse_integrity", {}), ctx_with_board(board))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("3 条", r.violations[0].actual)

    def test_tolerance_is_honored(self):
        board = copy.deepcopy(load_pcb(PCB))
        board.parse_stats.bad_head = 3
        r = evaluate(assertion("pcb_parse_integrity", {"max_bad_records": 5}), ctx_with_board(board))
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_non_numeric_tolerance_is_error_not_silent_pass(self):
        """参数类型错误必须 ERROR，不能静默按 0 处理或直接通过。"""
        r = evaluate(assertion("pcb_parse_integrity", {"max_bad_records": "abc"}), make_ctx())
        self.assertEqual(r.verdict, Verdict.ERROR)

    def test_missing_pcb_is_unverifiable(self):
        ctx = Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT, pcb_path="")
        r = evaluate(assertion("pcb_parse_integrity", {}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestUnmodeledCopperDowngrade(unittest.TestCase):
    """存在未建模铜皮时，分裂网络必须降级为 UNVERIFIABLE 而非 FAIL。"""

    def test_split_without_pour_still_fails(self):
        """基线：没有铺铜时，分裂必须照常 FAIL（降级不能滥用）。"""
        ctx = ctx_with_board(split_board())
        r = evaluate(assertion("pcb_net_routed", {"nets": [SPLIT_NET]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn(SPLIT_NET, r.violations[0].net)

    def test_same_net_pour_downgrades_to_unverifiable(self):
        b = split_board()
        b.pours.append(PcbPour(net=SPLIT_NET, layer_id=1, polygons=[[(0, 0), (10, 0), (10, 10)]], has_arc=False))
        ctx = ctx_with_board(b)
        r = evaluate(assertion("pcb_net_routed", {"nets": [SPLIT_NET]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, "同网络铺铜必须降级，不能误报 FAIL")
        self.assertIn("铺铜", r.note)
        self.assertIn("人工确认", r.note)

    def test_unlabeled_pour_on_copper_downgrades(self):
        """未标注网络的铜层多边形无法排除与本网络导通，同样降级。"""
        b = split_board()
        b.pours.append(PcbPour(net="", layer_id=1, polygons=[[(0, 0), (10, 0), (10, 10)]], has_arc=False))
        r = evaluate(assertion("pcb_net_routed", {"nets": [SPLIT_NET]}), ctx_with_board(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_unmodeled_copper_record_downgrades(self):
        b = split_board()
        b.unmodeled_copper.append({"type": "ARC", "net": SPLIT_NET, "layer_id": 1, "id": "x"})
        r = evaluate(assertion("pcb_net_routed", {"nets": [SPLIT_NET]}), ctx_with_board(b))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("ARC", r.note)

    def test_pour_of_other_net_does_not_downgrade(self):
        """其它网络的铺铜与本网络无关，不得降级——否则会掩盖真实缺陷。"""
        b = split_board()
        b.pours.append(PcbPour(net="GND", layer_id=1, polygons=[[(0, 0), (10, 0), (10, 10)]], has_arc=False))
        r = evaluate(assertion("pcb_net_routed", {"nets": [SPLIT_NET]}), ctx_with_board(b))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_connected_net_with_pour_still_passes(self):
        """已连通的网络即使有铺铜也不降级（降级只针对分裂网络）。"""
        b = copy.deepcopy(load_pcb(PCB))
        b.pours.append(PcbPour(net="GND", layer_id=1, polygons=[[(0, 0), (10, 0), (10, 10)]], has_arc=False))
        r = evaluate(assertion("pcb_net_routed", {"nets": ["GND"]}), ctx_with_board(b))
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_uncertain_flag_only_on_split_nets(self):
        b = split_board()
        b.pours.append(PcbPour(net=SPLIT_NET, layer_id=1, polygons=[[(0, 0), (10, 0), (10, 10)]], has_arc=False))
        res = analyze_board(b)
        self.assertTrue(res[SPLIT_NET].needs_manual_check)
        self.assertTrue(res[SPLIT_NET].uncertain)
        self.assertFalse(res["GND"].needs_manual_check)

    def test_real_board_unchanged(self):
        """真实案例 1 必须仍为 PASS，且无 uncertain 网络。"""
        ctx = make_ctx()
        r = evaluate(assertion("pcb_net_routed", {}), ctx)
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertFalse(any(c.uncertain for c in ctx.connectivity().values()))


class TestPcbReadErrors(unittest.TestCase):
    def test_non_utf8_pcb_raises_clear_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "bad.epcb2")
            with open(p, "wb") as f:
                f.write(b"\xff\xfe\x00\x01")
            with self.assertRaisesRegex(ValueError, "PCB 文件不可读或不是合法 UTF-8"):
                load_pcb(p)

    def test_pad_radius_track_length_and_arc_points_overflow_guards(self):
        import math
        from assertboard.evidence.geometry import arc_points, arc_rect_distance
        from assertboard.evidence.pcb import PcbPad, PcbTrack

        self.assertTrue(math.isnan(PcbPad("R1", "1", "GND", 0.0, 0.0, -10.0, 10.0, 1).radius_mil))
        self.assertTrue(math.isnan(PcbPad("R1", "1", "GND", 0.0, 0.0, math.inf, 10.0, 1).radius_mil))
        self.assertTrue(math.isnan(PcbTrack("GND", 1, 6.0, -1e308, 0.0, 1e308, 0.0).length_mil))
        self.assertTrue(
            math.isnan(PcbTrack("GND", 1, 6.0, 0.0, 0.0, 10.0, 0.0, source_geometry_known=False).length_mil)
        )
        self.assertEqual(arc_points(0.0, 0.0, 10.0, 0.0, 1e20), [])
        self.assertTrue(math.isnan(arc_rect_distance(0.0, 0.0, 10.0, 0.0, 1e20, "DOT", 5.0, 5.0, 2.0, 2.0)))

    def test_board_bbox_and_dimensions_guard_nonfinite_and_overflow(self):
        import math
        from assertboard.evidence.pcb import PcbBoard

        self.assertIsNone(PcbBoard(path="x", outline_points=[(0.0, 0.0), (math.nan, 10.0)]).bbox_mil)
        self.assertIsNone(PcbBoard(path="x", outline_points=[(True, 0.0), (10.0, 10.0)]).bbox_mil)
        b_ov = PcbBoard(path="x", outline_points=[(-1e308, -1e308), (1e308, 1e308)])
        self.assertTrue(math.isnan(b_ov.width_mm))
        self.assertTrue(math.isnan(b_ov.height_mm))

    def test_parse_path_silk_polyline_and_polygon_pad_extent_guard_overflow(self):
        from assertboard.evidence.pcb import (
            _parse_path,
            _parse_silk_polyline,
            _polygon_pad_extent,
        )

        self.assertEqual(_parse_path(["R", 1e308, 0.0, 1e308, 10.0]), ([], True))
        self.assertEqual(_parse_path(["CIRCLE", 1e308, 0.0, 1e308]), ([], True))
        self.assertEqual(_parse_silk_polyline(["R", 1e308, 0.0, 1e308, 10.0, 45.0]), ([], True))
        self.assertEqual(_parse_silk_polyline(["CIRCLE", 1e308, 0.0, 1e308]), ([], True))
        self.assertEqual(_polygon_pad_extent({"path": [-1e308, 0.0, "L", 1e308, 10.0]}), (0.0, 0.0))

    def test_add_silk_guards_overflow_and_scaled_centroid(self):
        import json
        import math
        import tempfile
        from pathlib import Path
        from assertboard.evidence.pcb import load_pcb

        def _rec(head, body):
            return f"{json.dumps(head)}||{json.dumps(body)}|"

        lines = [
            _rec({"type": "DOCHEAD", "id": "fp1"}, {"uuid": "FP_OV", "docType": "FOOTPRINT"}),
            _rec({"type": "STRING", "id": "s_ov"}, {"layerId": 3, "x": 1e308, "y": 0.0, "text": "OV", "strokeWidth": 6.0}),
            _rec({"type": "DOCHEAD", "id": "b1"}, {"uuid": "BRD", "docType": "PCB"}),
            _rec({"type": "COMPONENT", "id": "c1"}, {"x": 1e308, "y": 0.0, "angle": 0.0, "layerId": 1}),
            _rec({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "R1", "valueVisible": False, "layerId": 3}),
            _rec({"type": "ATTR", "id": "a2"}, {"parentId": "c1", "key": "Footprint", "value": "FP_OV"}),
            _rec({"type": "LINE", "id": "l1"}, {"layerId": 3, "startX": 1e308, "startY": 0.0, "endX": 1e308, "endY": 10.0, "width": 6.0}),
            _rec({"type": "POLY", "id": "p1"}, {"layerId": 3, "path": [1e308, 0.0, "L", 1e308, 10.0], "width": 6.0}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "silk_ov.epcb2"
            fp.write_text("\n".join(lines), encoding="utf-8")
            board = load_pcb(str(fp))
        by_id = {m.record_id: m for m in board.silk_marks}
        self.assertNotIn("s_ov", by_id)
        self.assertIn("l1", by_id)
        self.assertTrue(math.isfinite(by_id["l1"].x_mil))
        self.assertIn("p1", by_id)
        self.assertTrue(math.isfinite(by_id["p1"].x_mil))

    def test_load_pcb_handles_utf8_bom_and_rejects_bytes_pathlike(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.evidence.pcb import load_pcb

        class _BytesPath:
            def __fspath__(self):
                return b"board.epcb2"

        line = f'{json.dumps({"type": "DOCHEAD", "id": "b1"})}||{json.dumps({"uuid": "BRD", "docType": "PCB"})}|'
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "bom.epcb2"
            fp.write_text(line + "\n", encoding="utf-8-sig")
            board = load_pcb(str(fp))
        self.assertEqual(board.parse_stats.bad_records, 0)
        self.assertGreaterEqual(board.parse_stats.lines, 1)

        for bad in (_BytesPath(), "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load_pcb(bad)  # type: ignore[arg-type]

    def test_silk_ignores_non_int_layer_id_and_sanitizes_surrogates(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.evidence.pcb import load_pcb

        recs = [
            ({"type": "DOCHEAD", "id": "b1"}, {"uuid": "BRD", "docType": "PCB"}),
            ({"type": "STRING", "id": "s_float"}, {"layerId": 3.0, "x": 10, "y": 10, "text": "FLOAT"}),
            ({"type": "STRING", "id": "s\ud800bad"}, {"layerId": 3, "x": 20, "y": 20, "text": "U\ud8001"}),
        ]
        content = "\n".join(f"{json.dumps(h)}||{json.dumps(b)}|" for h, b in recs) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "silk.epcb2"
            fp.write_text(content, encoding="utf-8")
            board = load_pcb(str(fp))
        self.assertEqual(len(board.silk_marks), 1)
        m = board.silk_marks[0]
        self.assertEqual(m.layer_id, 3)
        self.assertNotIn("\ud800", m.record_id)
        self.assertNotIn("\ud800", m.text)
        m.record_id.encode("utf-8")
        m.text.encode("utf-8")


if __name__ == "__main__":
    unittest.main()
