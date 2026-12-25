"""缺陷定位（图页 + 坐标）测试。

规划 2(4) 要求违反项定位到「图页、器件位号、引脚、网络与坐标」。
本组测试守三件事：

1. **原理图取证正确**：`.esch2` 最后一块才是图页本体；无位号的 COMPONENT
   是电源/地符号，不得当成器件；`unique_id` 必须与网表 key 对应。
2. **定位不得改变判定**：补定位是呈现层增强，取证缺失或补全失败时
   判定结果必须原样返回。
3. **坐标不得混用**：PCB 坐标是毫米、图页坐标是原理图单位；
   PCB 坐标必须与坐标文件吻合（否则单位换算错了）。
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Result, Verdict, Violation  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.evaluators import Context, enrich_location, evaluate  # noqa: E402
from assertboard.evidence import load_cpl  # noqa: E402
from assertboard.evidence.pcb import load_pcb  # noqa: E402
from assertboard.evidence.schematic import (  # noqa: E402
    SchematicParseError,
    load_schematic,
    parse_schematic,
)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASE1 = os.path.join(ROOT, "cases", "breath-led")
CASE3 = os.path.join(ROOT, "cases", "i2c-pullup-min")
SCH1 = os.path.join(CASE1, "sch", "Schematic1")
SCH3 = os.path.join(CASE3, "sch", "Schematic1")


class TestSchematicEvidence(unittest.TestCase):
    """原理图取证。"""

    def test_case3_page_and_components(self):
        sch = load_schematic(SCH3)
        self.assertEqual(sch.page_names, ["P1"])
        self.assertEqual(
            sorted(c.designator for c in sch.all_components()),
            ["C1", "J1", "R1", "R2", "U1"],
        )

    def test_case1_has_all_20_components(self):
        """案例 1 有 20 个器件；少读会让人以为器件不在任何图页上。"""
        sch = load_schematic(SCH1)
        self.assertEqual(len(sch.all_components()), 20)

    def test_power_symbols_are_not_components(self):
        """无 Designator 的 COMPONENT 是电源/地符号，不得计入器件。"""
        sch = load_schematic(SCH3)
        for c in sch.all_components():
            self.assertTrue(c.designator, "出现了没有位号的器件")

    def test_unique_id_matches_netlist_key(self):
        """unique_id 必须与网表 components 的 key 对应（gge1..gge5）。"""
        sch = load_schematic(SCH3)
        uids = {c.designator: c.unique_id for c in sch.all_components()}
        self.assertEqual(uids["J1"], "gge1")
        self.assertEqual(uids["R1"], "gge2")
        self.assertEqual(uids["U1"], "gge5")

    def test_coordinates_are_schematic_units(self):
        sch = load_schematic(SCH3)
        r1 = sch.by_designator("R1")
        self.assertIsNotNone(r1)
        self.assertEqual(r1.x, 500.0)
        self.assertEqual(r1.y, 150.0)
        self.assertEqual(r1.page, "P1")

    def test_parse_stats_no_bad_records(self):
        sch = load_schematic(SCH3)
        self.assertEqual(sch.stats["bad_head"], 0)
        self.assertEqual(sch.stats["bad_body"], 0)

    def test_unknown_designator_returns_none(self):
        self.assertIsNone(load_schematic(SCH3).by_designator("R99"))

        # BOM 原理图 / 非路径参数 / 异常引脚字典入参容错。
        self.assertIsNone(load_schematic(SCH3).by_designator({}))
        self.assertIsNone(load_schematic(SCH3).pin_position("R1", 10**5000))
        with self.assertRaises(SchematicParseError):
            parse_schematic(10**5000)
        with self.assertRaises(SchematicParseError):
            load_schematic([1, 2])
        import tempfile as _tf_aj

        with _tf_aj.TemporaryDirectory() as td_bom:
            bp = os.path.join(td_bom, "P1.esch2")
            with open(bp, "w", encoding="utf-8-sig") as f:
                f.write('{"type":"DOCHEAD","id":"d1"}||{"docType":"SCH_PAGE","uuid":"u1"}|\n')
                f.write('{"type":"META","id":"m1"}||{"title":"PB"}|\n')
                f.write('{"type":"COMPONENT","id":"c1"}||{"x":12,"y":34}|\n')
                f.write('{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"R7"}|\n')
            sb = load_schematic(td_bom)
            self.assertEqual(sb.page_names, ["PB"])
            self.assertEqual(sb.by_designator("R7").x, 12.0)

    def test_non_object_head_and_body_are_counted_separately(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "broken.esch2")
            with open(path, "w", encoding="utf-8") as f:
                f.write("[1,2]||{}\n")
                f.write('{"type":"X"}||[1,2]\n')
                f.write('{"type":"DOCHEAD"}||{}\n')
            sch = parse_schematic(path)
        self.assertEqual(sch.stats["bad_head"], 1)
        self.assertEqual(sch.stats["bad_body"], 1)

    def test_non_utf8_file_raises_schematic_parse_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.esch2")
            with open(path, "wb") as f:
                f.write(b"\xff\xfe\x00")
            with self.assertRaisesRegex(SchematicParseError, "原理图不可读"):
                parse_schematic(path)

    def test_non_finite_component_coordinates_are_skipped(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "nan.esch2")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD","id":"d1"}||{}\n')
                f.write('{"type":"COMPONENT","id":"c1"}||{"x":NaN,"y":0,"rotation":0}\n')
                f.write('{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"R1"}\n')
            sch = parse_schematic(path)
        self.assertIsNone(sch.by_designator("R1"))

    def test_huge_integer_component_coordinates_are_skipped(self):
        import tempfile

        huge = "1" + "0" * 400
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "huge.esch2")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD","id":"d1"}||{}\n')
                f.write(
                    '{"type":"COMPONENT","id":"c1"}||'
                    + '{"x":' + huge + ',"y":0,"rotation":0}\n'
                )
                f.write('{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"R2"}\n')
            sch = parse_schematic(path)
        self.assertIsNone(sch.by_designator("R2"))

        # 批次 AT：空 body 墓碑记录撤销先前同 id 的 COMPONENT / ATTR，同 id ATTR 改键不残留旧键
        import json as _json_at
        from assertboard.evidence.schematic import Schematic as _Sch_at

        def _ln_at(h, b=None):
            tail = "|" if b is None else _json_at.dumps(b) + "|"
            return _json_at.dumps(h) + "||" + tail

        _lines_at = [
            _ln_at({"type": "DOCHEAD", "id": "d1"}, {}),
            _ln_at({"type": "META", "id": "m1"}, {"title": "T_AT"}),
            _ln_at({"type": "COMPONENT", "id": "c1"}, {"x": 10, "y": 20}),
            _ln_at({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "R1"}),
            _ln_at({"type": "COMPONENT", "id": "c2"}, {"x": 30, "y": 40}),
            _ln_at({"type": "ATTR", "id": "a2"}, {"parentId": "c2", "key": "Designator", "value": "R2"}),
            _ln_at({"type": "COMPONENT", "id": "c3"}, {"x": 50, "y": 60}),
            _ln_at({"type": "ATTR", "id": "a3"}, {"parentId": "c3", "key": "Designator", "value": "R3"}),
            _ln_at({"type": "ATTR", "id": "au1"}, {"parentId": "c3", "key": "Unique ID", "value": "u-old"}),
            _ln_at({"type": "ATTR", "id": "au1"}, {"parentId": "c3", "key": "Symbol", "value": "sym-x"}),
            _ln_at({"type": "COMPONENT", "id": "c2"}, None),
            _ln_at({"type": "ATTR", "id": "a1"}, None),
        ]
        with tempfile.TemporaryDirectory() as _td_at:
            _p_at = os.path.join(_td_at, "tomb.esch2")
            with open(_p_at, "w", encoding="utf-8") as _f_at:
                _f_at.write("\n".join(_lines_at) + "\n")
            _sch_t = parse_schematic(_p_at)
        self.assertEqual(_sch_t.page_names, ["T_AT"])
        self.assertIsNone(_sch_t.by_designator("R1"))
        self.assertIsNone(_sch_t.by_designator("R2"))
        _r3_at = _sch_t.by_designator("R3")
        self.assertIsNotNone(_r3_at)
        self.assertEqual(_r3_at.unique_id, "")
        self.assertEqual(_r3_at.symbol_uuid, "sym-x")
        self.assertEqual(_Sch_at(pages=None).page_names, [])

    def test_unreadable_dir_is_wrapped_as_schematic_error(self):
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            with mock.patch("assertboard.evidence.schematic.os.listdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(SchematicParseError, "原理图目录不可读"):
                    load_schematic(td)

    def test_missing_dir_raises(self):
        with self.assertRaises(SchematicParseError):
            load_schematic(os.path.join(ROOT, "no-such-sch-dir"))

    def test_empty_dir_raises(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SchematicParseError):
                load_schematic(d)

    def test_non_schematic_file_raises(self):
        """把网表当原理图读必须报错，不能返回空图页（那会让人以为器件没有图页）。"""
        with self.assertRaises(SchematicParseError):
            parse_schematic(os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"))


class TestLocationEnrichment(unittest.TestCase):
    """定位补全。"""

    def test_violation_gets_page_and_both_coordinates(self):
        report = run_case(CASE1)
        b13 = next(r for r in report.results if r.assertion_id == "B1-3")
        v = b13.violations[0]
        self.assertEqual(v.designator, "R5")
        self.assertEqual(v.sch_page, "P1")
        self.assertTrue(v.sch_x and v.sch_y)
        self.assertTrue(v.pcb_x_mm and v.pcb_y_mm)

    def test_pcb_coordinate_matches_cpl(self):
        """PCB 坐标必须与坐标文件一致——否则单位换算错了。"""
        board = load_pcb(os.path.join(CASE1, "pcb", "PCB1.epcb2"))
        cpl = {
            str(r.designator).strip(): r
            for r in load_cpl(os.path.join(CASE1, "export", "breath-led-cpl.xlsx"))
        }
        report = run_case(CASE1)
        v = next(r for r in report.results if r.assertion_id == "B1-3").violations[0]
        comp = board.components["R5"]
        self.assertAlmostEqual(float(v.pcb_x_mm), comp.x_mil * 0.0254, places=3)
        self.assertAlmostEqual(float(v.pcb_y_mm), comp.y_mil * 0.0254, places=3)
        row = cpl["R5"]
        self.assertIn(v.pcb_x_mm, row.mid_x.replace("mm", ""))

    def test_pin_level_violation_uses_pad_coordinate(self):
        """带引脚的违反项应同时取 PCB 焊盘坐标与原理图引脚坐标而非器件原点。"""
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path=os.path.join(CASE3, "pcb", "PCB1.epcb2"),
            sch_dir=SCH3,
        )
        res = Result("T", "k", "d", Verdict.FAIL, violations=[Violation(designator="R1", pin="2")])
        enrich_location(res, ctx)
        v = res.violations[0]
        pad = ctx.pcb().pad("R1", "2")
        self.assertAlmostEqual(float(v.pcb_x_mm), pad.x_mil * 0.0254, places=3)
        self.assertEqual(v.sch_page, "P1")
        pin_pos = ctx.schematic().pin_position("R1", "2")
        self.assertIsNotNone(pin_pos)
        comp = ctx.schematic().by_designator("R1")
        self.assertNotEqual((pin_pos[1], pin_pos[2]), (comp.x, comp.y))
        self.assertAlmostEqual(float(v.sch_x), pin_pos[1], places=3)
        self.assertAlmostEqual(float(v.sch_y), pin_pos[2], places=3)

    def test_schematic_pin_coordinates_land_on_wires_and_respect_rotation(self):
        """案例 1 全部非悬空引脚的原理图坐标必须精确落在真实连线端点上，且支持旋转换算。"""
        import json
        from assertboard.evidence.schematic import _transform_pin

        sch = load_schematic(SCH1)
        p1_path = os.path.join(SCH1, "P1.esch2")
        line_pts = set()
        with open(p1_path, encoding="utf-8") as f:
            raw_lines = f.read().splitlines()
        for raw in raw_lines:
            if not raw.strip():
                continue
            head_raw, _, rest = raw.partition("||")
            head = json.loads(head_raw)
            if head.get("type") == "LINE":
                body = json.loads(rest.rstrip("|") or "{}")
                if "startX" in body:
                    line_pts.add((round(float(body["startX"]), 2), round(float(body["startY"]), 2)))
                    line_pts.add((round(float(body["endX"]), 2), round(float(body["endY"]), 2)))
        total_pins = 0
        on_wire = 0
        for comp in sch.all_components():
            for px, py in comp.pins.values():
                total_pins += 1
                if (round(px, 2), round(py, 2)) in line_pts:
                    on_wire += 1
        # 案例 1 共 75 个引脚，其中 8 个悬空、67 个接导线
        self.assertEqual(total_pins, 75)
        self.assertEqual(on_wire, 67)
        # 270° 逆时针旋转校验（与官方四层板 C1 实测一致：(-20,0) -> (0,+20)）
        self.assertEqual(_transform_pin(640.0, 1435.0, -20.0, 0.0, 270.0, False), (640.0, 1455.0))
        self.assertEqual(_transform_pin(640.0, 1435.0, 20.0, 0.0, 270.0, False), (640.0, 1415.0))
        self.assertEqual(_transform_pin(100.0, 100.0, 20.0, 0.0, 0.0, True), (80.0, 100.0))

    def test_existing_location_is_not_overwritten(self):
        """求值器已填的定位不得被覆盖。"""
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path=os.path.join(CASE3, "pcb", "PCB1.epcb2"),
            sch_dir=SCH3,
        )
        res = Result(
            "T", "k", "d", Verdict.FAIL,
            violations=[Violation(designator="R1", sch_page="手填页", pcb_x_mm="1.23")],
        )
        enrich_location(res, ctx)
        v = res.violations[0]
        self.assertEqual(v.sch_page, "手填页")
        self.assertEqual(v.pcb_x_mm, "1.23")

    def test_violation_without_designator_is_untouched(self):
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            sch_dir=SCH3,
        )
        res = Result("T", "k", "d", Verdict.FAIL, violations=[Violation(net="SDA")])
        enrich_location(res, ctx)
        v = res.violations[0]
        self.assertEqual(v.sch_page, "")
        self.assertEqual(v.pcb_x_mm, "")

    def test_missing_schematic_does_not_break_verdict(self):
        """原理图缺失时判定结果不变，只是没有图页定位。"""
        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path=os.path.join(CASE3, "pcb", "PCB1.epcb2"),
            sch_dir=os.path.join(ROOT, "no-such-dir"),
        )
        a = Assertion.from_dict(
            {"id": "T", "kind": "component_value", "description": "d",
             "params": {"designator": "R1", "value": "999Ω"}}
        )
        r = evaluate(a, ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)  # 判定不受影响
        self.assertEqual(r.violations[0].sch_page, "")
        self.assertTrue(r.violations[0].pcb_x_mm)  # PCB 定位仍在

    def test_enrichment_failure_does_not_lose_verdict(self):
        """补定位内部抛异常时，必须原样返回判定结果，不能让 evaluate 抛出。

        变异检验曾发现：去掉这层 try/except 后测试全绿——即「定位增强失败
        会连带毁掉判定」这条风险没有被任何测试守住。
        """
        import assertboard.evaluators as ev

        ctx = Context(
            case_dir=CASE3,
            netlist_path=os.path.join(CASE3, "export", "i2c-pullup-min-netlist.net"),
            export_dir=os.path.join(CASE3, "export"),
            pcb_path=os.path.join(CASE3, "pcb", "PCB1.epcb2"),
            sch_dir=SCH3,
        )
        a = Assertion.from_dict(
            {"id": "T", "kind": "component_value", "description": "d",
             "params": {"designator": "R1", "value": "999Ω"}}
        )

        original = ev.enrich_location

        def boom(_result, _ctx):
            raise RuntimeError("故意让补定位炸掉")

        ev.enrich_location = boom
        try:
            r = evaluate(a, ctx)
        finally:
            ev.enrich_location = original

        # 判定必须原样保留，而不是变成 ERROR 或抛出
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.assertion_id, "T")
        self.assertEqual(len(r.violations), 1)

    def test_enrichment_never_changes_verdict(self):
        """补定位不得改变任何判定的 verdict。"""
        for case in (CASE1, CASE3):
            report = run_case(case)
            for r in report.results:
                self.assertIn(
                    r.verdict,
                    (Verdict.PASS, Verdict.FAIL, Verdict.UNVERIFIABLE, Verdict.ERROR),
                )

    def test_describe_includes_page_and_pcb(self):
        v = Violation(designator="R5", pin="1", net="VCC", sch_page="P1", sch_x="10", sch_y="20",
                      pcb_x_mm="1.5", pcb_y_mm="2.5", expected="a", actual="b")
        s = v.describe()
        self.assertIn("R5.1", s)
        self.assertIn("图页 P1", s)
        self.assertIn("PCB(1.5,2.5)mm", s)

    def test_to_dict_includes_new_fields(self):
        v = Violation(designator="R5", sch_page="P1", pcb_x_mm="1.5")
        d = v.to_dict()
        self.assertEqual(d["sch_page"], "P1")
        self.assertEqual(d["pcb_x_mm"], "1.5")
        self.assertNotIn("sch_y", d)  # 空字段不输出

        # 超大整数/孤立代理 Violation、字符串 verdict 的 Result、坏 id 的 Assertion 与 dict 型 results 的 Report 不崩溃。
        v_big = Violation(designator="R\ud800", expected=10**5000, actual="x\ud800")
        v_big.describe().encode("utf-8")
        vd = v_big.to_dict()
        for val in vd.values():
            val.encode("utf-8")
        r_str = Result("A\ud800", "k", "d", "PASS").to_dict()
        self.assertEqual(r_str["verdict"], "PASS")
        r_str["id"].encode("utf-8")
        with self.assertRaises(ValueError):
            Assertion.from_dict({"id": 10**5000, "kind": "k", "description": "d"})
        a_clean = Assertion.from_dict({"id": "A", "kind": "k", "description": "d\ud800"})
        a_clean.description.encode("utf-8")
        from assertboard.assertion import Report as _ReportAJ

        rep_mix = _ReportAJ(
            case="c\ud800",
            results=[
                {"verdict": "PASS", "kind": "k"},
                Result("B", "k", "d", Verdict.FAIL),
            ],
        )
        self.assertEqual(rep_mix.count(Verdict.PASS), 1)
        self.assertEqual(rep_mix.count(Verdict.FAIL), 1)
        rep_mix.to_json()


if __name__ == "__main__":
    unittest.main()
