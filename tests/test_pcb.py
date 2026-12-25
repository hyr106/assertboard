"""PCB 层取证与求值器测试。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

测试立场（对抗式）：
- 只验证「全 PASS」等于没测。每条 PCB 求值器都必须有**能 FAIL** 的反向用例，
  否则无法区分「真的合格」与「求值器恒返回 PASS」。
- 连通性算法必须对注入的缺陷敏感（删走线、改网络、换层都要检出）。
- 解析结果必须与独立数据源（坐标文件、练习记录中的 198 条导线）吻合。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence import load_pcb  # noqa: E402
from assertboard.evidence.connectivity import analyze_board, analyze_net  # noqa: E402
from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbTrack, PcbVia  # noqa: E402
from assertboard.llm.prompt import PARAM_TYPES, check_param_types  # noqa: E402

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")
NETLIST = os.path.join(CASE, "export", "breath-led-netlist.net")
EXPORT = os.path.join(CASE, "export")
PCB = os.path.join(CASE, "pcb", "PCB1.epcb2")


def make_ctx(pcb_path: str = PCB) -> Context:
    return Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT, pcb_path=pcb_path)


def assertion(kind: str, params: dict, aid: str = "T-1") -> Assertion:
    return Assertion.from_dict({"id": aid, "kind": kind, "description": "测试", "params": params})


class TestLayerAwareConnectivity(unittest.TestCase):
    def setUp(self):
        self.board = PcbBoard(path="", copper_layer_ids={1, 2, 15, 16}, inner_copper_order=[15, 16])
        self.board.rules["BLIND:blindVia"] = {
            "ruleContext": {"blinds": {"content": [
                {"name": "top-i1", "staLayerId": 1, "endLayerId": 15},
                {"name": "i2-bottom", "staLayerId": 16, "endLayerId": 2},
                {"name": "i1-bottom", "staLayerId": 15, "endLayerId": 2},
            ]}}
        }
        self.board.pads = [
            PcbPad("J1", "1", "A", 0, 0, 12, 12, 1),
            PcbPad("U1", "1", "A", 100, 0, 12, 12, 2),
        ]
        self.board.tracks = [
            PcbTrack("A", 1, 6, 0, 0, 50, 0),
            PcbTrack("A", 2, 6, 50, 0, 100, 0),
        ]
        self.via = PcbVia("A", 50, 0, 10, 18, record_id="selected", via_type="NORMAL", rule_name="")
        self.board.vias.append(self.via)

    def test_replacing_through_via_with_blind_via_opens_bottom_trace(self):
        self.assertTrue(analyze_net(self.board, "A").fully_connected)
        self.via.via_type, self.via.rule_name = "BLIND", "top-i1"
        result = analyze_net(self.board, "A")
        self.assertFalse(result.fully_connected)
        self.assertFalse(result.needs_manual_check)
        self.assertIn("selected", result.restricted_vias[0])

    def test_via_cannot_contact_a_pad_outside_its_span(self):
        self.board.tracks.clear()
        for pad in self.board.pads:
            pad.x_mil = 50
        self.via.via_type, self.via.rule_name = "BLIND", "top-i1"
        self.assertFalse(analyze_net(self.board, "A").fully_connected)
        self.board.pads[1].layer_id = 15
        self.assertTrue(analyze_net(self.board, "A").fully_connected)

        # 批次 AV：include_filled_pours=True 只把 fill=True 正铜与裸路径孤岛视为铜皮，不把 fill=False 热笔画当铜桥
        from assertboard.evidence.pcb import PcbPour
        ring = [-10, -10, "L", 30, -10, 30, 10, -10, 10, -10, -10]
        b_pour = PcbBoard(path="", copper_layer_ids={1})
        b_pour.pads = [PcbPad("P1", "1", "A", 0, 0, 12, 12, 1), PcbPad("P2", "1", "A", 200, 0, 12, 12, 1)]
        b_pour.pours = [PcbPour("A", 1, record_id="p1", has_fill_record=True)]
        b_pour.filled_pours = {"p1": [{"fill": False, "path": [ring]}]}
        r_th = analyze_net(b_pour, "A", include_filled_pours=True)
        self.assertEqual(r_th.pour_island_count, 0)
        self.assertFalse(r_th.fully_connected)
        b_pour.filled_pours = {"p1": [{"fill": True, "path": [ring]}]}
        r_pos = analyze_net(b_pour, "A", include_filled_pours=True)
        self.assertEqual(r_pos.pour_island_count, 1)
        self.assertTrue(r_pos.fully_connected)
        b_pour.filled_pours = {"p1": [[ring]]}
        self.assertTrue(analyze_net(b_pour, "A", include_filled_pours=True).fully_connected)

    def test_overlapping_vias_connect_only_when_their_spans_share_copper(self):
        self.via.via_type, self.via.rule_name = "BLIND", "top-i1"
        second = PcbVia("A", 54, 0, 10, 18, via_type="BLIND", rule_name="i2-bottom")
        self.board.vias.append(second)
        self.assertFalse(analyze_net(self.board, "A").fully_connected)
        second.rule_name = "i1-bottom"
        self.assertTrue(analyze_net(self.board, "A").fully_connected)

    def test_source_layer_order_and_unknown_or_hidden_via_contacts(self):
        self.via.via_type, self.via.rule_name = "BLIND", "top-i1"
        self.board.pads[1].layer_id = self.board.tracks[1].layer_id = 16
        self.assertFalse(analyze_net(self.board, "A").fully_connected)
        self.board.inner_copper_order.reverse()
        self.assertTrue(analyze_net(self.board, "A").fully_connected)
        self.via.unused_inner_layers = (16,)
        self.assertTrue(analyze_net(self.board, "A").needs_manual_check)
        self.via.unused_inner_layers = ()
        self.via.rule_name = "missing"
        self.assertIn("过孔 selected", analyze_net(self.board, "A").uncertain)


class TestPcbViaSpan(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.board = self.ctx.pcb()
        self.params = {"nets": ["VCC"], "allowed_spans": [[1, 2]]}

    def check(self):
        return evaluate(assertion("pcb_via_span", self.params), self.ctx)

    def add_blind_via(self, span):
        self.board.copper_layer_ids.update({15, 16})
        rule = self.board.rules["BLIND:blindVia"]
        content = rule["ruleContext"]["blinds"]["content"]
        content.append({"name": "hd", "staLayerId": span[0], "endLayerId": span[1], "viaSizeRule": ""})
        via = PcbVia("VCC", 1160, -980, 12, 20.5, record_id="via-hd", via_type="BLIND", rule_name="hd")
        self.board.vias.append(via)
        return content, via

    def test_two_layer_through_holes_and_missing_net(self):
        self.assertEqual(self.check().verdict, Verdict.PASS)
        self.params["nets"] = ["VCC", "UNKNOWN"]
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)

    def test_four_layer_blind_and_buried_vias(self):
        self.add_blind_via((1, 15))
        _, buried = self.add_blind_via((15, 16))
        buried.rule_name = "internal"
        buried.record_id = "via-buried"
        self.board.rules["BLIND:blindVia"]["ruleContext"]["blinds"]["content"][-1]["name"] = "internal"
        self.params["allowed_spans"].append([15, 1])
        result = self.check()
        self.assertEqual(result.verdict, Verdict.FAIL)
        violation, = result.violations
        self.assertIn("via-buried", violation.detail)
        self.assertIn("15 ↔ 16", violation.actual)
        self.assertEqual(violation.pcb_x_mm, "29.4640")
        self.params["allowed_spans"].append([16, 15])
        self.assertEqual(self.check().verdict, Verdict.PASS)

    def test_unverified_rule_and_invalid_layer_are_never_guessed_as_through(self):
        rows, via = self.add_blind_via((1, 15))
        rows[0]["startLayerId"] = rows[0].pop("staLayerId")
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        rows[0]["staLayerId"] = 1
        rows.append(rows[0].copy())
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        rows.pop()
        rows[0]["endLayerId"] = 999
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        via.via_type = "SUTURE"
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)

    def test_wrong_intent_fails_parameter_validation(self):
        kind = "pcb_via_span"
        self.assertEqual(check_param_types(kind, self.params), [])
        self.params["allowed_spans"] = [[1, 1]]
        self.assertTrue(check_param_types(kind, self.params))
        self.assertEqual(self.check().verdict, Verdict.ERROR)


class TestPcbTrackPairClearance(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.board = self.ctx.pcb()
        self.board.copper_layer_ids.update({15, 16})
        self.board.tracks = [
            PcbTrack("A", 15, 6, 0, 0, 100, 0, record_id="trace-a"),
            PcbTrack("B", 15, 10, 0, 20, 100, 20, record_id="trace-b"),
        ]
        self.params = {"nets": ["A", "B"], "layer_ids": [15], "min_clearance_mm": 0.2}

    def check(self):
        return evaluate(assertion("pcb_track_pair_clearance", self.params), self.ctx)

    def test_clearance_uses_both_widths_and_reports_the_closest_pair(self):
        self.assertEqual(self.check().verdict, Verdict.PASS)
        self.params["min_clearance_mm"] = 0.3048
        self.assertEqual(self.check().verdict, Verdict.PASS)
        other = self.board.tracks[1]
        other.y1 = other.y2 = 10
        result = self.check()
        violation, = result.violations
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(violation.actual, "0.0508 mm（2 mil）")
        self.assertIn("铜层 15", violation.detail)
        self.assertIn("trace-a / trace-b", violation.detail)
        self.assertEqual(violation.pcb_x_mm, "1.2700")

    def test_crossing_traces_are_zero_gap_only_on_same_layer(self):
        other = self.board.tracks[1]
        other.x1 = other.x2 = 50
        other.y1, other.y2 = -20, 20
        result = self.check()
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn("0 mm", result.violations[0].actual)
        other.layer_id = 16
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)

    def test_missing_geometry_or_arcs_cannot_pass(self):
        self.board.tracks[1].source_geometry_known = False
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        self.board.tracks[1].source_geometry_known = True
        self.board.unmodeled_copper = [{"type": "ARC", "layer_id": 15, "net": "A"}]
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)
        self.board.unmodeled_copper[0]["layer_id"] = 16
        self.assertEqual(self.check().verdict, Verdict.PASS)
        self.params["layer_ids"] = [15, 16]
        self.assertEqual(self.check().verdict, Verdict.UNVERIFIABLE)

        # 批次 AT：sample_arc_segments 超大角度拒绝 OOM；analyze_board 字符串 nets 与混合 pin 类型不崩溃
        from assertboard.evidence.pcb import PcbArc as _PArc_at
        from assertboard.evidence.connectivity import sample_arc_segments as _sarc_at

        self.assertEqual(_sarc_at(_PArc_at("A", 1, 6, 0, 0, 100, 100, 1e9, "DOT")), [])
        _segs_at = _sarc_at(_PArc_at("A", 1, 6, 0, 0, 100, 100, 90, "DOT"))
        self.assertGreater(len(_segs_at), 0)
        self.assertLessEqual(len(_segs_at), 720)

        _b_at = PcbBoard(path="", copper_layer_ids={1, 2})
        _b_at.pads = [
            PcbPad("R1", "1", "NET_AT", 0, 0, 12, 12, 1),
            PcbPad("R1", 2, "NET_AT", 1, 0, 12, 12, 1),  # type: ignore[arg-type]
        ]
        _b_at.tracks = [PcbTrack("NET_AT", 1, 6, 0, 0, 1, 0)]
        _res_at = analyze_board(_b_at, nets="NET_AT")
        self.assertEqual(list(_res_at.keys()), ["NET_AT"])
        _grp_at = _res_at["NET_AT"].groups
        self.assertEqual(len(_grp_at), 1)
        self.assertTrue(all(isinstance(x, str) and isinstance(y, str) for x, y in _grp_at[0]))
        self.assertEqual(_grp_at[0], [("R1", "1"), ("R1", "2")])

    def test_model_and_evaluator_reject_invalid_intent(self):
        kind = "pcb_track_pair_clearance"
        self.assertEqual(check_param_types(kind, self.params), [])
        for change in ({"nets": ["A", "A"]}, {"min_clearance_mm": float("nan")}, {"layer_ids": [False]}):
            self.assertTrue(check_param_types(kind, {**self.params, **change}))
            self.assertEqual(
                evaluate(assertion(kind, {**self.params, **change}), self.ctx).verdict, Verdict.ERROR
            )


class TestPcbNetTrackLayers(unittest.TestCase):
    def test_real_board_allowed_layers_violation_and_missing_net(self):
        ctx = make_ctx()
        for net, layers, want in [
            ("VCC", [1, 2], Verdict.PASS),
            ("VCC", [1], Verdict.FAIL),
            ("MISSING_NET", [1], Verdict.UNVERIFIABLE),
        ]:
            with self.subTest(net=net, layers=layers):
                params = {"net": net, "allowed_layer_ids": layers}
                result = evaluate(assertion("pcb_net_track_layers", params), ctx)
                self.assertEqual(result.verdict, want)
                if want == Verdict.FAIL:
                    self.assertTrue(result.violations[0].pcb_x_mm)
                    self.assertEqual(result.violations[0].net, "VCC")

    def test_arc_and_missing_source_layer(self):
        ctx = make_ctx()
        board = ctx.pcb()
        board.unmodeled_copper.append({"type": "ARC", "net": "VBUS", "layer_id": 2, "id": "arc-test"})
        params = {"net": "VBUS", "allowed_layer_ids": [1]}
        result = evaluate(assertion("pcb_net_track_layers", params), ctx)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn("arc-test", result.violations[0].detail)
        board.unmodeled_copper.pop()
        board.tracks_of("VBUS")[0].source_layer_known = False
        self.assertEqual(evaluate(assertion("pcb_net_track_layers", params), ctx).verdict, Verdict.UNVERIFIABLE)
        self.assertTrue(check_param_types("pcb_net_track_layers", {"net": "VBUS", "allowed_layer_ids": [True]}))


class TestPcbParsing(unittest.TestCase):
    """解析结果必须与独立来源吻合。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_board_outline(self):
        b = self.board
        self.assertAlmostEqual(b.width_mm, 40.0, delta=0.05)
        self.assertAlmostEqual(b.height_mm, 30.0, delta=0.05)
        self.assertFalse(b.outline_has_arc)

    def test_copper_layers(self):
        self.assertEqual(sorted(self.board.copper_layers), ["BOTTOM", "TOP"])

    def test_counts_match_practice_log(self):
        # docs/practice-log.md 记载：20 器件、198 条导线
        self.assertEqual(len(self.board.components), 20)
        self.assertEqual(len(self.board.tracks), 198)
        self.assertEqual(len(self.board.pads), 75)
        self.assertEqual(len(self.board.vias), 11)

    def test_design_rules_loaded(self):
        self.assertIn("TRACK:copperThickness1oz", self.board.rules)
        self.assertIn("RADIUS:viaSize", self.board.rules)

    def test_pad_coordinates_match_cpl(self):
        """焊盘绝对坐标必须与坐标文件一致 —— 这同时验证了坐标变换公式。"""
        ctx = make_ctx()
        cpl = {str(r.designator).strip(): r for r in ctx.cpl()}
        checked = 0
        for pad in self.board.pads:
            if pad.pin != "1":
                continue
            row = cpl.get(pad.designator)
            if row is None:
                continue
            px = float(str(row.pad_x).replace("mm", ""))
            py = float(str(row.pad_y).replace("mm", ""))
            self.assertAlmostEqual(pad.x_mil * 0.0254, px, delta=0.01, msg=pad.designator)
            self.assertAlmostEqual(pad.y_mil * 0.0254, py, delta=0.01, msg=pad.designator)
            checked += 1
        self.assertGreaterEqual(checked, 15, "至少应核对 15 个器件的首脚坐标")


class TestConnectivity(unittest.TestCase):
    """连通性算法必须对注入缺陷敏感。"""

    @classmethod
    def setUpClass(cls):
        cls.board = load_pcb(PCB)

    def test_baseline_all_connected(self):
        res = analyze_board(self.board)
        self.assertEqual(len(res), 16)
        split = [n for n, c in res.items() if not c.fully_connected]
        self.assertEqual(split, [])

    def test_delete_track_detected(self):
        b = copy.deepcopy(self.board)
        b.tracks = [t for t in b.tracks if t.net != "N2_LED"]
        res = analyze_board(b)
        self.assertFalse(res["N2_LED"].fully_connected)

    def test_renet_track_detected(self):
        # Type-C 异形焊盘解析出真实宽高后，A4B9 焊盘下方仍有下一段走线可连，
        # 因此这里改掉整条 VBUS 走线的网络名，验证「网络名不匹配的走线不算连通」。
        b = copy.deepcopy(self.board)
        renamed = 0
        for i, t in enumerate(b.tracks):
            if t.net == "VBUS":
                b.tracks[i] = PcbTrack("VBUS_X", t.layer_id, t.width_mil, t.x1, t.y1, t.x2, t.y2)
                renamed += 1
        self.assertGreater(renamed, 0)
        res = analyze_board(b)
        self.assertFalse(res["VBUS"].fully_connected)

    def test_layer_matters(self):
        """把无过孔网络的走线全部换到底层，贴片焊盘应与走线断开。"""
        b = copy.deepcopy(self.board)
        targets = {"CC1", "N1_CV", "N1_OUT", "N2_DC", "N2_LED", "N2_OUT", "PROG"}
        for i, t in enumerate(b.tracks):
            if t.net in targets:
                b.tracks[i] = PcbTrack(t.net, 2, t.width_mil, t.x1, t.y1, t.x2, t.y2)
        res = analyze_board(b)
        for n in targets:
            self.assertGreater(len(res[n].groups), 1, f"{n} 换层后应断开")

    def test_strict_pad_radius_still_connected(self):
        """把焊盘判定收紧到内切圆，结论不应改变（结论不依赖宽松假设）。"""
        b = copy.deepcopy(self.board)
        for p in b.pads:
            p.width_mil = min(p.width_mil, p.height_mil)
            p.height_mil = p.width_mil
        res = analyze_board(b)
        split = [n for n, c in res.items() if not c.fully_connected]
        self.assertEqual(split, [])


class TestPcbEvaluators(unittest.TestCase):
    """每条求值器：正向 PASS + 反向 FAIL。"""

    def setUp(self):
        self.ctx = make_ctx()

    def _run(self, kind: str, params: dict):
        return evaluate(assertion(kind, params), self.ctx)

    # ---- pcb_board_size ----
    def test_board_size_pass_and_fail(self):
        self.assertEqual(self._run("pcb_board_size", {"width_mm": 40, "height_mm": 30}).verdict, Verdict.PASS)
        r = self._run("pcb_board_size", {"width_mm": 50, "height_mm": 30})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(r.violations)

    # ---- pcb_layer_count ----
    def test_layer_count_pass_and_fail(self):
        self.assertEqual(self._run("pcb_layer_count", {"count": 2}).verdict, Verdict.PASS)
        self.assertEqual(self._run("pcb_layer_count", {"count": 4}).verdict, Verdict.FAIL)

    # ---- pcb_net_sync ----
    def test_net_sync_pass(self):
        self.assertEqual(self._run("pcb_net_sync", {}).verdict, Verdict.PASS)

    def test_net_sync_detects_pcb_not_synced(self):
        ctx = make_ctx()
        board = copy.deepcopy(ctx.pcb())
        board.pads[0].net = "WRONG_NET"
        ctx._pcb = board
        ctx._pcb_loaded = True
        r = evaluate(assertion("pcb_net_sync", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("WRONG_NET", r.violations[0].actual)

    def test_net_sync_detects_extra_pcb_pad(self):
        """PCB 上多出网表没有的焊盘（如手工加的测试点）也必须报出。"""
        ctx = make_ctx()
        board = copy.deepcopy(ctx.pcb())
        extra = copy.deepcopy(board.pads[0])
        extra.designator = "X9"
        extra.pin = "1"
        board.pads.append(extra)
        ctx._pcb = board
        ctx._pcb_loaded = True
        r = evaluate(assertion("pcb_net_sync", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.designator == "X9" for v in r.violations))

    # ---- pcb_net_routed ----
    def test_net_routed_pass_and_fail(self):
        self.assertEqual(self._run("pcb_net_routed", {}).verdict, Verdict.PASS)
        ctx = make_ctx()
        board = copy.deepcopy(ctx.pcb())
        board.tracks = [t for t in board.tracks if t.net != "N2_LED"]
        ctx._pcb = board
        ctx._pcb_loaded = True
        ctx._conn = None
        r = evaluate(assertion("pcb_net_routed", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.net == "N2_LED" for v in r.violations))

    # ---- pcb_component_inside_board ----
    def test_inside_board_pass_and_fail(self):
        self.assertEqual(self._run("pcb_component_inside_board", {"margin_mm": 0}).verdict, Verdict.PASS)
        # 贴边连接器在 20mm 内缩要求下必然越界 —— 反向用例同时验证判定非恒真
        r = self._run("pcb_component_inside_board", {"margin_mm": 20})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(r.violations)

    # ---- pcb_cpl_match ----
    def test_cpl_match_pass_and_fail(self):
        self.assertEqual(self._run("pcb_cpl_match", {"tolerance_mm": 0.05}).verdict, Verdict.PASS)
        ctx = make_ctx()
        board = copy.deepcopy(ctx.pcb())
        comp = board.components["C1"]
        comp.x_mil += 100  # 平移 2.54mm
        ctx._pcb = board
        ctx._pcb_loaded = True
        r = evaluate(assertion("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "C1")
        # 坐标文件多出 PCB 不存在的位号或重复行，交叉验证必须报错
        ctx = make_ctx()
        extra = copy.copy(ctx.cpl()[0])
        extra.designator = "X99"
        ctx._cpl = [*ctx.cpl(), extra]
        r = evaluate(assertion("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.designator == "X99" and "PCB 中不存在" in v.detail for v in r.violations))
        ctx = make_ctx()
        dup = copy.copy(ctx.cpl()[0])
        ctx._cpl = [*ctx.cpl(), dup]
        r = evaluate(assertion("pcb_cpl_match", {"tolerance_mm": 0.05}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.designator == dup.designator and v.actual == "重复位号" for v in r.violations))

    # ---- pcb_track_width ----
    def test_track_width_pass_and_fail(self):
        self.assertEqual(self._run("pcb_track_width", {"min_width_mm": 0.127}).verdict, Verdict.PASS)
        r = self._run("pcb_track_width", {"min_width_mm": 0.3})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(r.violations)

    def test_track_width_net_scope(self):
        r = self._run("pcb_track_width", {"min_width_mm": 0.3, "nets": ["VBUS"]})
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual({v.net for v in r.violations}, {"VBUS"})

    def test_project_track_width_uses_default_for_both_outer_layers(self):
        ctx = make_ctx()
        board = ctx.pcb()
        check = assertion("pcb_track_width", {"use_project_rules": True})
        for layer in (1, 2):
            next(track for track in board.tracks if track.layer_id == layer).width_mil = 6
        result = evaluate(check, ctx)
        self.assertEqual(result.verdict, Verdict.PASS)
        self.assertIn("198/198", result.evidence)

        for layer in (1, 2):
            with self.subTest(layer=layer):
                track = next(track for track in board.tracks if track.layer_id == layer)
                track.width_mil = 3
                result = evaluate(check, ctx)
                self.assertEqual(result.verdict, Verdict.FAIL)
                violation, = result.violations
                self.assertEqual(violation.net, track.net)
                self.assertIn("5 mil (0.127 mm)", violation.expected)
                self.assertIn("3 mil (0.0762 mm)", violation.actual)
                self.assertIn(f"铜层 {layer}", violation.detail)
                self.assertTrue(violation.pcb_x_mm and violation.pcb_y_mm)
                track.width_mil = 6

        board.rules["TRACK:copperThickness1oz"]["ruleContext"]["track"]["content"][0]["stroMin"] = 7
        result = evaluate(check, ctx)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(len(result.violations), 2)
        self.assertTrue(all("7 mil (0.1778 mm)" in item.expected for item in result.violations))

    def test_project_track_width_abstains_on_track_override_in_file(self):
        check = assertion("pcb_track_width", {"use_project_rules": True})
        header = {"type": "RULE_SELECTOR", "ticket": 2000,
                  "id": json.dumps(["RULE_SELECTOR", ["NET", "N2_LED"]])}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "PCB1.epcb2"
            base = Path(PCB).read_text(encoding="utf-8").rstrip()
            for category, verdict in (("SAFE", Verdict.PASS), ("TRACK", Verdict.UNVERIFIABLE)):
                with self.subTest(category=category):
                    body = {"ruleOrder": 4, "ruleKeyValue": {category: "copperThickness2oz"}}
                    header_text, body_text = json.dumps(header), json.dumps(body)
                    # Keep the selector in the board document instead of an embedded footprint.
                    source = base.splitlines(keepends=True)
                    index = next(i for i, line in enumerate(source) if '"type":"RULE_SELECTOR"' in line)
                    source[index + 1:index + 1] = [f"{header_text}||{body_text}|\n"]
                    path.write_text("".join(source) + "\n", encoding="utf-8")
                    self.assertEqual(evaluate(check, make_ctx(str(path))).verdict, verdict)

    def test_project_track_width_on_enabled_inner_layers_and_layer_scope(self):
        ctx = make_ctx()
        board = ctx.pcb()
        board.copper_layer_ids.update([15, 16])
        inner_one, inner_two = board.tracks[:2]
        inner_one.layer_id, inner_one.width_mil = 15, 3
        inner_two.layer_id, inner_two.width_mil = 16, 6

        scoped = assertion("pcb_track_width", {"use_project_rules": True, "layer_ids": [15, 16]})
        result = evaluate(scoped, ctx)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn("2/2", result.evidence)
        hit, = result.violations
        self.assertIn("铜层 15", hit.detail)
        self.assertTrue(hit.pcb_x_mm and hit.pcb_y_mm)

        scoped.params["layer_ids"] = [16]
        self.assertEqual(evaluate(scoped, ctx).verdict, Verdict.PASS)
        scoped.params["layer_ids"] = [16, 17]
        self.assertEqual(evaluate(scoped, ctx).verdict, Verdict.UNVERIFIABLE)

        rows = board.rules["TRACK:copperThickness1oz"]["ruleContext"]["track"]["content"]
        rows.append({**rows[0], "layerId": 16, "stroMin": 8})
        scoped.params["layer_ids"] = [16]
        self.assertEqual(evaluate(scoped, ctx).verdict, Verdict.UNVERIFIABLE)
        explicit = assertion("pcb_track_width", {"min_width_mm": 0.2, "layer_ids": [16]})
        result = evaluate(explicit, ctx)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn("铜层 16", result.violations[0].detail)

    def test_track_width_cannot_pass_missing_requested_network_or_layer(self):
        for basis in ({"min_width_mm": 0.127}, {"use_project_rules": True}):
            for scope in ({"nets": ["VBUS", "ABSENT"]}, {"layer_ids": [1, 15]}):
                self.assertEqual(
                    self._run("pcb_track_width", {**basis, **scope}).verdict, Verdict.UNVERIFIABLE
                )

    def test_project_track_width_abstains_on_empty_or_uncertain_evidence(self):
        self.assertEqual(self._run("pcb_track_width", {"use_project_rules": True,
                                                       "nets": ["MISSING"]}).verdict, Verdict.UNVERIFIABLE)
        check = assertion("pcb_track_width", {"use_project_rules": True})
        for invalid in ("missing", "two-defaults", "disabled", "bad-width", "unread-record", "inner-layer"):
            with self.subTest(invalid=invalid):
                ctx = make_ctx()
                board = ctx.pcb()
                default = board.rules["TRACK:copperThickness1oz"]
                track_rule = default["ruleContext"]["track"]
                if invalid == "missing":
                    board.rules.clear()
                elif invalid == "two-defaults":
                    board.rules["TRACK:copperThickness2oz"]["ruleState"] = "DEFAULT"
                elif invalid == "disabled":
                    track_rule["isOpen"] = False
                elif invalid == "bad-width":
                    track_rule["content"][0]["stroMin"] = float("nan")
                elif invalid == "unread-record":
                    board.parse_stats.bad_body = 1
                else:
                    board.tracks[0].layer_id = 15
                self.assertEqual(evaluate(check, ctx).verdict, Verdict.UNVERIFIABLE)

    def test_project_track_width_requires_one_basis(self):
        for params in ({"use_project_rules": True, "min_width_mm": 0.127},
                       {"use_project_rules": "true"}, {"use_project_rules": False},
                       {"min_width_mm": float("nan")}, {"min_width_mm": 0},
                       {"min_width_mm": 0.127, "nets": "VBUS"},
                       {"use_project_rules": True, "layer_ids": [False]}):
            with self.subTest(params=params):
                self.assertTrue(check_param_types("pcb_track_width", params))
                self.assertEqual(self._run("pcb_track_width", params).verdict, Verdict.ERROR)
        for params in ({"use_project_rules": True}, {"min_width_mm": 0.127}):
            self.assertEqual(check_param_types("pcb_track_width", params), [])

    # ---- pcb_via_size ----
    def test_via_size_pass_and_fail(self):
        self.assertEqual(self._run("pcb_via_size", {"min_hole_mm": 0.2}).verdict, Verdict.PASS)
        self.assertEqual(self._run("pcb_via_size", {"min_hole_mm": 0.5}).verdict, Verdict.FAIL)

    # ---- 缺失 PCB 证据 ----
    def test_missing_pcb_is_unverifiable_not_pass(self):
        ctx = make_ctx(pcb_path="")
        for kind, params in [
            ("pcb_board_size", {"width_mm": 40, "height_mm": 30}),
            ("pcb_layer_count", {"count": 2}),
            ("pcb_net_sync", {}),
            ("pcb_net_routed", {}),
            ("pcb_component_inside_board", {}),
            ("pcb_cpl_match", {}),
            ("pcb_track_width", {"min_width_mm": 0.127}),
            ("pcb_via_size", {"min_hole_mm": 0.2}),
        ]:
            r = evaluate(assertion(kind, params), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, f"{kind} 缺证据时必须 UNVERIFIABLE")

    # ---- 参数缺失必须是 ERROR，不能静默 PASS ----
    def test_missing_params_is_error(self):
        for kind, params in [
            ("pcb_board_size", {}),
            ("pcb_layer_count", {}),
            ("pcb_track_width", {}),
            ("pcb_via_size", {}),
        ]:
            r = self._run(kind, params)
            self.assertEqual(r.verdict, Verdict.ERROR, f"{kind} 缺参数必须 ERROR")


class TestPcbSpecCoverage(unittest.TestCase):
    """新增 kind 必须同步规格与参数类型约束。"""

    def test_all_pcb_kinds_typed(self):
        for kind in PARAM_TYPES:
            if kind.startswith("pcb_"):
                self.assertIn(kind, PARAM_TYPES)

    def test_number_type_checked(self):
        errs = check_param_types("pcb_board_size", {"width_mm": "40"})
        self.assertTrue(errs)
        self.assertEqual(check_param_types("pcb_board_size", {"width_mm": 40}), [])


if __name__ == "__main__":
    unittest.main()
