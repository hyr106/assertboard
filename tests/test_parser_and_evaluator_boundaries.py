"""工程解析器与高阶评估器边界测试（zero network / zero real APIs）。"""

from __future__ import annotations

from decimal import Decimal
import json
import os
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
SRC = os.path.join(REPO, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, eval_component_value_range  # noqa: E402
from assertboard.evaluators_snapshots import eval_component_derating, eval_thermal_margin  # noqa: E402
from assertboard.evidence.datasheet import (  # noqa: E402
    DatasheetError,
    extract_pdf_text,
    field_value_as,
    normalize_package_name,
)
from assertboard.evidence.nominal import nominal_si  # noqa: E402
from assertboard.evidence.reference_plane import point_to_pour_copper_distance_mil  # noqa: E402
from assertboard.evidence.schematic import (  # noqa: E402
    SchematicParseError,
    _transform_pin,
    load_schematic,
    parse_schematic,
)


def _line(head: dict, body: dict | None = None) -> str:
    data = "" if body is None else json.dumps(body, separators=(",", ":"))
    return f"{json.dumps(head, separators=(',', ':'))}||{data}|"


class NominalBoundaryTest(unittest.TestCase):
    def test_standard_compact_and_decimal_r_values(self):
        self.assertEqual(nominal_si("4K7", "ohm"), Decimal("4.7E+3"))
        self.assertEqual(nominal_si("4.7R", "ohm"), Decimal("4.7"))
        self.assertEqual(nominal_si("0.1R", "ohm"), Decimal("0.1"))
        self.assertEqual(nominal_si(".25R", "ohm"), Decimal("0.25"))
        self.assertEqual(nominal_si("0R", "ohm"), Decimal("0"))
        self.assertEqual(nominal_si("100nF", "F"), Decimal("100E-9"))
        self.assertEqual(nominal_si("4u7F", "F"), Decimal("4.7E-6"))
        self.assertEqual(nominal_si("2.2µH", "H"), Decimal("2.2E-6"))
        self.assertEqual(nominal_si("100mΩ", "ohm"), Decimal("0.1"))
        self.assertEqual(nominal_si("10MΩ", "ohm"), Decimal("1E+7"))

    def test_dimension_mismatches_and_invalid_inputs(self):
        self.assertIsNone(nominal_si("10kF", "ohm"))
        self.assertIsNone(nominal_si("100", "F"))
        self.assertIsNone(nominal_si("100", "H"))
        self.assertIsNone(nominal_si("4R7", "F"))
        self.assertIsNone(nominal_si("10k", "V"))
        self.assertIsNone(nominal_si("", "ohm"))
        self.assertIsNone(nominal_si("   ", "ohm"))
        self.assertIsNone(nominal_si(None, "ohm"))  # type: ignore[arg-type]


class SchematicBoundaryTest(unittest.TestCase):
    def test_transform_pin_rotation_and_mirror(self):
        self.assertEqual(_transform_pin(100, 200, 10, 0, 0, False), (110.0, 200.0))
        self.assertEqual(_transform_pin(100, 200, 10, 0, 90, False), (100.0, 210.0))
        self.assertEqual(_transform_pin(100, 200, 10, 0, 180, False), (90.0, 200.0))
        self.assertEqual(_transform_pin(100, 200, 10, 0, 270, False), (100.0, 190.0))
        self.assertEqual(_transform_pin(100, 200, 10, 0, 0, True), (90.0, 200.0))

    def test_tombstones_whitespace_title_nonfinite_and_multipage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "P1.esch2")
            p2 = os.path.join(tmp, "P2.esch2")
            sym_lines = [
                _line({"type": "DOCHEAD", "id": "s0"}, {"docType": "SYMBOL", "uuid": "sym1"}),
                _line({"type": "PIN", "id": "p1"}, {"x": -10, "y": 0, "partId": "1"}),
                _line({"type": "ATTR", "id": "pa1"}, {"parentId": "p1", "key": "Pin Number", "value": "1"}),
                _line({"type": "ATTR", "id": "pa2"}, {"parentId": "p1", "key": "Pin Name", "value": "IN"}),
            ]
            page1_lines = [
                _line({"type": "DOCHEAD", "id": "d1"}, {"docType": "SCH_PAGE", "uuid": "pg1"}),
                _line({"type": "META", "id": "m1"}, {"title": "   "}),
                _line({"type": "COMPONENT", "id": "c1"}, {"x": 100, "y": 200, "rotation": 90, "isMirror": False, "partId": "1"}),
                _line({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "R1"}),
                _line({"type": "ATTR", "id": "a2"}, {"parentId": "c1", "key": "Symbol", "value": "sym1"}),
                # 已删除器件（墓碑记录）
                _line({"type": "COMPONENT", "id": "c_del"}, {"x": 10, "y": 10}),
                _line({"type": "ATTR", "id": "ad1"}, {"parentId": "c_del", "key": "Designator", "value": "R_GONE"}),
                _line({"type": "COMPONENT", "id": "c_del"}, None),
                # 属性墓碑
                _line({"type": "COMPONENT", "id": "c_no_des"}, {"x": 20, "y": 20}),
                _line({"type": "ATTR", "id": "ax1"}, {"parentId": "c_no_des", "key": "Designator", "value": "R_DROP"}),
                _line({"type": "ATTR", "id": "ax1"}, None),
                # 非有限坐标器件
                _line({"type": "COMPONENT", "id": "c_nan"}, {"x": "inf", "y": 0}),
                _line({"type": "ATTR", "id": "an1"}, {"parentId": "c_nan", "key": "Designator", "value": "R_INF"}),
            ]
            with open(p1, "w", encoding="utf-8") as f:
                f.write("\n".join(sym_lines + page1_lines) + "\n")
            page2_lines = [
                _line({"type": "DOCHEAD", "id": "d2"}, {"docType": "SCH_PAGE", "uuid": "pg2"}),
                _line({"type": "META", "id": "m2"}, {"title": "Power"}),
                _line({"type": "COMPONENT", "id": "c2"}, {"x": 50, "y": 60}),
                _line({"type": "ATTR", "id": "a3"}, {"parentId": "c2", "key": "Designator", "value": "U1"}),
            ]
            with open(p2, "w", encoding="utf-8") as f:
                f.write("\n".join(page2_lines) + "\n")

            sch = load_schematic(tmp)
            self.assertEqual(sch.page_names, ["P1", "Power"])
            self.assertEqual([c.designator for c in sch.all_components()], ["R1", "U1"])
            self.assertEqual(sch.pin_position("R1", "1"), ("P1", 100.0, 190.0))
            self.assertEqual(sch.by_designator("R1").pin_names, {"1": "IN"})

            bad = os.path.join(tmp, "bad.esch2")
            with open(bad, "w", encoding="utf-8") as f:
                f.write(_line({"type": "META", "id": "m0"}, {"title": "X"}) + "\n")
            with self.assertRaises(SchematicParseError):
                parse_schematic(bad)

            # 含重复 JSON 键的记录必须计入 bad_head/bad_body，不得静默覆盖坐标或位号
            dup = os.path.join(tmp, "dup.esch2")
            with open(dup, "w", encoding="utf-8") as f:
                f.write(
                    _line({"type": "DOCHEAD", "id": "d1"}, {"docType": "SCH_PAGE", "uuid": "pg1"}) + "\n"
                    '{"type":"COMPONENT","id":"c1"}||{"x":10,"x":99,"y":20}|\n'
                    '{"type":"ATTR","type":"META","id":"a1"}||{"parentId":"c1","key":"Designator","value":"R1"}|\n'
                )
            dup_sch = parse_schematic(dup)
            self.assertEqual(dup_sch.stats["bad_body"], 1)
            self.assertEqual(dup_sch.stats["bad_head"], 1)
            self.assertEqual(dup_sch.all_components(), [])


class DatasheetBoundaryTest(unittest.TestCase):
    def test_extract_pdf_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            not_pdf = os.path.join(tmp, "not.pdf")
            with open(not_pdf, "wb") as f:
                f.write(b"HELLO WORLD")
            with self.assertRaises(DatasheetError):
                extract_pdf_text(not_pdf)

            enc_pdf = os.path.join(tmp, "enc.pdf")
            with open(enc_pdf, "wb") as f:
                f.write(b"%PDF-1.4\n1 0 obj\n<< /Encrypt 2 0 R >>\nendobj\n%%EOF\n")
            with self.assertRaises(DatasheetError):
                extract_pdf_text(enc_pdf)

            bad_flate = os.path.join(tmp, "badflate.pdf")
            with open(bad_flate, "wb") as f:
                f.write(
                    b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n"
                    b"not-a-valid-zlib-stream"
                    b"\nendstream\nendobj\n%%EOF\n"
                )
            with self.assertRaises(DatasheetError):
                extract_pdf_text(bad_flate)

    def test_unit_conversion_and_package_normalization(self):
        self.assertEqual(field_value_as({"value": 500, "unit": "mV"}, "V")[0], 0.5)
        self.assertEqual(field_value_as({"value": 250, "unit": "mA"}, "A")[0], 0.25)
        self.assertEqual(field_value_as({"value": 1000, "unit": "mW"}, "W")[0], 1.0)
        self.assertEqual(field_value_as({"value": 62.5, "unit": "°C/W"}, "°C/W")[0], 62.5)
        self.assertIsNone(field_value_as({"value": 62.5, "unit": "°C/W"}, "K/W")[0])
        self.assertIsNone(field_value_as({"value": 5, "unit": "V"}, "A")[0])
        self.assertEqual(normalize_package_name("sot-23-5"), "SOT235")
        self.assertEqual(normalize_package_name("SOIC-8"), "SO8")


class HighOrderEvaluatorBoundaryTest(unittest.TestCase):
    def _make_ctx(self, tmp: str, components: dict, ds_snapshot: dict | None = None) -> Context:
        nl_path = os.path.join(tmp, "netlist.net")
        with open(nl_path, "w", encoding="utf-8") as f:
            json.dump({"version": "5", "components": components}, f)
        if ds_snapshot is not None:
            with open(os.path.join(tmp, "datasheet-snapshot.json"), "w", encoding="utf-8") as f:
                json.dump(ds_snapshot, f)
        return Context(case_dir=tmp, netlist_path=nl_path, export_dir=tmp)

    def test_derating_and_thermal_boundaries_and_package_mismatch(self):
        comps = {
            "g1": {
                "props": {"Designator": "Q1", "Supplier Part": "C20917", "Supplier Footprint": "SOT-23",
                          "Manufacturer Part": "AO3400A"},
                "pinInfoMap": {},
            }
        }
        ds_mismatch = {
            "schema": 1,
            "parts": {
                "C20917": {
                    "mpn": "AO3400A",
                    "package": "DFN-8",
                    "fields": {
                        "vds_max": {"value": 30.0, "unit": "V"},
                        "r_theta_ja": {"value": 100.0, "unit": "°C/W"},
                        "tj_max": {"value": 150.0, "unit": "°C"},
                    },
                }
            },
        }
        ds_ok = {
            "schema": 1,
            "parts": {
                "C20917": {
                    "mpn": "AO3400A",
                    "package": "SOT-23",
                    "fields": {
                        "vds_max": {"value": 30.0, "unit": "V"},
                        "r_theta_ja": {"value": 100.0, "unit": "°C/W"},
                        "tj_max": {"value": 150.0, "unit": "°C"},
                    },
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            ctx_bad = self._make_ctx(tmp1, comps, ds_mismatch)
            a_der = Assertion(
                id="D1",
                kind="component_derating",
                description="d",
                params={"checks": [{"designator": "Q1", "stress": "VDS", "applied": 24.0, "rated_key": "vds_max", "limit_ratio": 0.8}]},
            )
            a_th = Assertion(
                id="T1",
                kind="thermal_margin",
                description="t",
                params={"designator": "Q1", "power_w": 0.5, "ambient_c": 70.0, "limit_ratio": 0.8},
            )
            self.assertEqual(eval_component_derating(a_der, ctx_bad).verdict, Verdict.UNVERIFIABLE)
            self.assertEqual(eval_thermal_margin(a_th, ctx_bad).verdict, Verdict.UNVERIFIABLE)

            ctx_ok = self._make_ctx(tmp2, comps, ds_ok)
            # 恰好等于边界：24.0 == 30.0 * 0.8 → PASS；Tj = 70 + 0.5*100 = 120 == 150 * 0.8 → PASS
            self.assertEqual(eval_component_derating(a_der, ctx_ok).verdict, Verdict.PASS)
            self.assertEqual(eval_thermal_margin(a_th, ctx_ok).verdict, Verdict.PASS)

            a_der_over = Assertion(
                id="D2",
                kind="component_derating",
                description="d",
                params={"checks": [{"designator": "Q1", "stress": "VDS", "applied": 24.01, "rated_key": "vds_max", "limit_ratio": 0.8}]},
            )
            a_th_over = Assertion(
                id="T2",
                kind="thermal_margin",
                description="t",
                params={"designator": "Q1", "power_w": 0.51, "ambient_c": 70.0, "limit_ratio": 0.8},
            )
            self.assertEqual(eval_component_derating(a_der_over, ctx_ok).verdict, Verdict.FAIL)
            self.assertEqual(eval_thermal_margin(a_th_over, ctx_ok).verdict, Verdict.FAIL)

    def test_component_value_range_decimal_r_shunt(self):
        comps = {
            "g1": {"props": {"Designator": "R1", "Value": "0.1R"}, "pinInfoMap": {}},
            "g2": {"props": {"Designator": "R2", "Value": "4.7R"}, "pinInfoMap": {}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._make_ctx(tmp, comps)
            a_pass = Assertion(
                id="VR1",
                kind="component_value_range",
                description="r",
                params={"designator": "R1", "min_si": 0.05, "max_si": 0.2, "unit": "ohm"},
            )
            a_fail = Assertion(
                id="VR2",
                kind="component_value_range",
                description="r",
                params={"designator": "R2", "min_si": 0.05, "max_si": 2.0, "unit": "ohm"},
            )
            self.assertEqual(eval_component_value_range(a_pass, ctx).verdict, Verdict.PASS)
            self.assertEqual(eval_component_value_range(a_fail, ctx).verdict, Verdict.FAIL)

    def test_pour_copper_solid_vs_void_cutout(self):
        # 100×100 mil 实心外框 + 30..70 mil 内孔挖空（POURED 坐标单位：1 单位 = 10 mil）
        outer = [0, 0, "L", 10, 0, 10, 10, 0, 10, 0, 0]
        hole = [3, 3, "L", 7, 3, 7, 7, 3, 7, 3, 3]
        paths = [outer, hole]
        self.assertLessEqual(point_to_pour_copper_distance_mil(10.0, 10.0, paths), 0.0)
        void_dist = point_to_pour_copper_distance_mil(50.0, 50.0, paths)
        self.assertGreater(void_dist, 19.0)
        self.assertLess(void_dist, 21.0)

    def test_schematic_rejects_boolean_component_and_pin_coordinates(self):
        from assertboard.evidence.schematic import load_schematic

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sheet.esch2")
            lines = [
                '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}|',
                '{"type":"COMPONENT","id":"c_ok"}||{"x":10,"y":20,"rotation":0}|',
                '{"type":"ATTR","id":"a_ok"}||{"parentId":"c_ok","key":"Designator","value":"R1"}|',
                '{"type":"COMPONENT","id":"c_bad_x"}||{"x":true,"y":20,"rotation":0}|',
                '{"type":"ATTR","id":"a_bad_x"}||{"parentId":"c_bad_x","key":"Designator","value":"R_BAD"}|',
                '{"type":"COMPONENT","id":"c_bad_rot"}||{"x":10,"y":20,"rotation":false}|',
                '{"type":"ATTR","id":"a_bad_rot"}||{"parentId":"c_bad_rot","key":"Designator","value":"R_ROT_BAD"}|',
            ]
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            sch = load_schematic(tmp)
        names = {c.designator for c in sch.all_components()}
        self.assertEqual(names, {"R1"})

    def test_schematic_pin_position_and_empty_symbol_doc_guards(self):
        from assertboard.evidence.schematic import (
            SchComponent,
            Schematic,
            SchematicPage,
            _extract_symbol_pins,
        )

        self.assertEqual(_extract_symbol_pins([[]]), {})
        comp = SchComponent(
            designator="U1",
            page="P1",
            page_file="P1.esch2",
            x=0.0,
            y=0.0,
            pins={
                "1": (10.0, 20.0),
                "2": "12",  # type: ignore[dict-item]
                "3": {0: 1.0, 1: 2.0},  # type: ignore[dict-item]
                "4": (10.0,),  # type: ignore[dict-item]
            },
        )
        sch = Schematic(pages=[SchematicPage(name="P1", file="P1.esch2", components={"U1": comp})])
        self.assertEqual(sch.pin_position("U1", "1"), ("P1", 10.0, 20.0))
        self.assertIsNone(sch.pin_position("U1", "2"))
        self.assertIsNone(sch.pin_position("U1", "3"))
        self.assertIsNone(sch.pin_position("U1", "4"))


if __name__ == "__main__":
    unittest.main()
