"""核心工程证据模块加固测试：spice / supply / production / xlsx / topology / netlist / via_layers / track_rules。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
SRC = os.path.join(REPO, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context  # noqa: E402
from assertboard.evaluators_snapshots import eval_lcsc_supply_status, eval_spice_operating_point  # noqa: E402
from assertboard.evidence.netlist import load_netlist, parse_netlist  # noqa: E402
from assertboard.evidence.production import inspect_gerber  # noqa: E402
from assertboard.evidence.spice import SpiceError, parse_ngspice_text, validate_operating_point  # noqa: E402
from assertboard.evidence.supply import SnapshotError, load_supply_snapshot, unit_price_at  # noqa: E402
from assertboard.evidence.topology import build_topology  # noqa: E402
from assertboard.evidence.track_rules import project_track_minima  # noqa: E402
from assertboard.evidence.via_layers import load_via_layers  # noqa: E402
from assertboard.evidence.xlsx_reader import read_xlsx_dicts  # noqa: E402


def _make_xlsx(path: str, *, shared: list[str] | None = None, sheet_body: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        if shared is not None:
            si = "".join(f"<si><t>{s}</t></si>" for s in shared)
            zf.writestr(
                "xl/sharedStrings.xml",
                f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{si}</sst>',
            )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet_body}</sheetData></worksheet>',
        )


class EvidenceHardeningTest(unittest.TestCase):
    def test_spice_rejects_nonfinite_rows_and_normalized_duplicates(self):
        for bad_val in ("nan", "inf", "-inf", "Infinity"):
            text = f"Node Voltage\n---- -------\nvout 3.3\nbad {bad_val}\n"
            with self.assertRaises(SpiceError):
                parse_ngspice_text(text)

        with self.assertRaises(SpiceError):
            validate_operating_point({"schema": 1, "nodes": {"vout": 3.3, "VOUT": 3.3}})
        with self.assertRaises(SpiceError):
            validate_operating_point({"schema": 1, "nodes": {"3v3": 3.3, "V(3v3)": 3.3}})
        with self.assertRaises(SpiceError):
            validate_operating_point({"schema": 1, "nodes": {"vout": 3.3}, "currents": {"v1": -0.1, "v1#branch": -0.1}})

        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "spice-operating-point.json")
            with open(sp, "w", encoding="utf-8") as f:
                json.dump({"schema": 1, "nodes": {"vout": 3.3, "V(vout)": 3.3}}, f)
            nl_path = os.path.join(tmp, "netlist.net")
            with open(nl_path, "w", encoding="utf-8") as f:
                json.dump(
                    {"version": "5", "components": {"g1": {"props": {"Designator": "R1", "Supplier Part": "C1"}, "pinInfoMap": {}}}},
                    f,
                )
            ctx = Context(case_dir=tmp, netlist_path=nl_path, export_dir=tmp)
            a = Assertion(id="S1", kind="spice_operating_point", description="d", params={"checks": [{"kind": "node", "name": "vout", "min": 3.0}]})
            res = eval_spice_operating_point(a, ctx)
            self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

    def test_supply_recursion_qty_and_cost_overflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            deep = os.path.join(tmp, "deep.json")
            with open(deep, "w", encoding="utf-8") as f:
                f.write("[" * 2000 + "]" * 2000)
            with self.assertRaises(SnapshotError):
                load_supply_snapshot(deep)

        part = {"unit_price": 2.0, "price_tiers": [{"qty": True, "unit_price": 99.0}, {"qty": 10, "unit_price": 1.5}]}
        self.assertIsNone(unit_price_at(part, 0))
        self.assertIsNone(unit_price_at(part, -5))
        self.assertIsNone(unit_price_at(part, True))
        self.assertEqual(unit_price_at(part, 10), 1.5)

        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "supply-snapshot.json")
            with open(sp, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "schema": 1,
                        "parts": {
                            "C100": {"stock": 100, "lifecycle": "active", "unit_price": 1e308},
                        },
                    },
                    f,
                )
            nl_path = os.path.join(tmp, "netlist.net")
            with open(nl_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "version": "5",
                        "components": {
                            "g1": {"props": {"Designator": "R1", "Supplier Part": "C100"}, "pinInfoMap": {}},
                            "g2": {"props": {"Designator": "R2", "Supplier Part": "C100"}, "pinInfoMap": {}},
                        },
                    },
                    f,
                )
            ctx = Context(case_dir=tmp, netlist_path=nl_path, export_dir=tmp)
            a = Assertion(id="P1", kind="lcsc_supply_status", description="d", params={"max_total_cost": 100.0})
            res = eval_lcsc_supply_status(a, ctx)
            self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("溢出", res.note)

    def test_gerber_corrupt_zip_and_xlsx_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = os.path.join(tmp, "bad.zip")
            with open(bad_zip, "wb") as f:
                f.write(b"PK\x03\x04truncated-corrupt-header")
            info = inspect_gerber(bad_zip)
            self.assertFalse(info.magic_ok)
            self.assertEqual(info.entry_count, 0)

            xp = os.path.join(tmp, "edge.xlsx")
            body = (
                '<row r="1">'
                '<c t="inlineStr"><is><t>Designator</t></is></c>'
                '<c t="s"><v>0</v></c>'
                '<c t="s"><v>0</v></c>'
                '</row>'
                '<row r="2">'
                '<c t="inlineStr"><is><t>R1</t></is></c>'
                '<c t="s"><v>99</v></c>'
                '<c><v>10</v></c>'
                '</row>'
                '<row r="3"><c t="inlineStr"><is><t> </t></is></c></row>'
            )
            _make_xlsx(xp, shared=["Value"], sheet_body=body)
            rows = read_xlsx_dicts(xp)
            self.assertEqual(rows, [{"Designator": "R1", "Value": ""}])

            xp_col = os.path.join(tmp, "badcol.xlsx")
            _make_xlsx(xp_col, sheet_body='<row r="1"><c r="XFE1"><v>1</v></c></row>')
            with self.assertRaises(ValueError):
                read_xlsx_dicts(xp_col)

    def test_duplicate_zip_members_rejected_in_gerber_and_xlsx(self):
        import zipfile
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        with tempfile.TemporaryDirectory() as tmp:
            dup_gerber = os.path.join(tmp, "dup-gerber.zip")
            with zipfile.ZipFile(dup_gerber, "w") as zf:
                zf.writestr("Gerber_TopLayer.GTL", b"")
                zf.writestr("Gerber_TopLayer.GTL", b"x" * 100)
            info = inspect_gerber(dup_gerber)
            self.assertFalse(info.magic_ok)
            self.assertEqual(info.entries, [])
            self.assertEqual(info.entry_sizes, {})

            dup_xlsx = os.path.join(tmp, "dup.xlsx")
            sheet = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>'
            with zipfile.ZipFile(dup_xlsx, "w") as zf:
                zf.writestr("xl/worksheets/sheet1.xml", sheet)
                zf.writestr("xl/worksheets/sheet1.xml", sheet)
            with self.assertRaisesRegex(ValueError, "重复成员"):
                read_xlsx_rows(dup_xlsx)

    def test_topology_and_netlist_malformed_guards(self):
        nl = parse_netlist(
            {
                "version": "5",
                "components": {
                    "u1": {
                        "props": {"Designator": "U1"},
                        "pinInfoMap": {
                            "1": {"number": "1", "net": "VCC"},
                            "2": {"number": "2", "net": "GND"},
                            "3": {"number": "3", "net": "GND"},
                        },
                    },
                    "r1": {
                        "props": {"Designator": "R1"},
                        "pinInfoMap": {
                            "1": {"number": "1", "net": "SIG"},
                            "2": {"number": "2", "net": "SIG"},
                        },
                    },
                    "r2": {
                        "props": {"Designator": "R2"},
                        "pinInfoMap": {
                            "1": {"number": "1", "net": "SIG"},
                            "2": {"number": "2", "net": ""},
                        },
                    },
                    "r3": {
                        "props": {"Designator": "R3"},
                        "pinInfoMap": {
                            "1": {"number": "1", "net": "SIG"},
                            "2": {"number": "2", "net": "GND"},
                        },
                    },
                },
            }
        )
        topo = build_topology(nl)
        self.assertEqual([e.designator for e in topo.edges], ["R3"])
        self.assertIn("U1", topo.untraversable)
        self.assertEqual(topo.shorted, ["R1"])
        self.assertIn("R2", topo.untraversable)

        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.net")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("{broken")
            with self.assertRaises(ValueError):
                load_netlist(bad)

    def test_via_layers_and_track_rules_ambiguity_guards(self):
        board_ok = SimpleNamespace(
            copper_layer_ids={1, 15, 16, 2},
            inner_copper_order=(15, 16),
            parse_stats=SimpleNamespace(bad_records=0),
            rules={
                "BLIND:B1": {
                    "ruleContext": {
                        "blinds": {"content": [{"name": "L1_L2", "staLayerId": 1, "endLayerId": 15}]}
                    }
                }
            },
        )
        vl = load_via_layers(board_ok)
        via = SimpleNamespace(via_type="BLIND", rule_name="L1_L2", unused_inner_layers=[])
        self.assertEqual(vl.drill_span(via), (1, 15))
        self.assertEqual(vl.contact_layers(via), {1, 15})
        via_masked = SimpleNamespace(via_type="BLIND", rule_name="L1_L2", unused_inner_layers=[15])
        self.assertEqual(vl.contact_layers(via_masked), {1})

        board_bad_rule = SimpleNamespace(
            copper_layer_ids={1, 15, 16, 2},
            inner_copper_order=(15, 16),
            parse_stats=SimpleNamespace(bad_records=0),
            rules={"BLIND:BAD": "not-a-dict"},
        )
        self.assertEqual(load_via_layers(board_bad_rule).blind_rules, {})

        board_track_amb = SimpleNamespace(
            copper_layer_ids={1, 2},
            parse_stats=SimpleNamespace(bad_records=0),
            rule_selectors=[{"ruleKeyValue": {"TRACK": "custom"}}],
            rules={},
            tracks=[],
        )
        _name, minima, reason = project_track_minima(board_track_amb)
        self.assertEqual(minima, {})
        self.assertIn("TRACK", reason)

    def test_track_rules_rejects_dict_parse_stats_with_bad_records(self):
        board = SimpleNamespace(
            copper_layer_ids={1, 2},
            parse_stats={"bad_records": 2},
            rule_selectors=[],
            rules={
                "TRACK:DEFAULT": {
                    "ruleState": "DEFAULT",
                    "ruleContext": {"track": {"isOpen": True, "content": [{"layerId": 1, "stroMin": 6.0}]}},
                }
            },
            tracks=[],
        )
        name, minima, reason = project_track_minima(board)
        self.assertEqual(name, "")
        self.assertEqual(minima, {})
        self.assertIn("无法解析", reason)

    def test_inspect_gerber_rejects_encrypted_and_nul_entries(self):
        import contextlib
        import zipfile
        from unittest import mock

        def _fake_zip(filename: str, flag_bits: int):
            info = SimpleNamespace(filename=filename, file_size=12, flag_bits=flag_bits, is_dir=lambda: False)
            return contextlib.nullcontext(SimpleNamespace(infolist=lambda: [info]))

        with tempfile.TemporaryDirectory() as tmp:
            gp = os.path.join(tmp, "g.zip")
            with zipfile.ZipFile(gp, "w") as zf:
                zf.writestr("Gerber_TopLayer.GTL", b"G04 ok*\n")

            for fname, bits in (("Gerber_TopLayer.GTL", 0x1), ("Gerber_Top\x00.GTL", 0)):
                with self.subTest(fname=fname, bits=bits):
                    with mock.patch("assertboard.evidence.production.zipfile.ZipFile", return_value=_fake_zip(fname, bits)):
                        res = inspect_gerber(gp)
                    self.assertFalse(res.magic_ok)
                    self.assertEqual(res.entries, [])
                    self.assertEqual(res.entry_sizes, {})

    def test_xlsx_reader_rejects_encrypted_negative_and_nul_members(self):
        from assertboard.evidence import xlsx_reader

        with self.assertRaisesRegex(ValueError, "成员名非法"):
            xlsx_reader._read_xml_member(SimpleNamespace(getinfo=lambda _n: None), "xl/a\x00.xml")

        enc_zf = SimpleNamespace(getinfo=lambda _n: SimpleNamespace(file_size=10, flag_bits=0x1))
        with self.assertRaisesRegex(ValueError, "被加密"):
            xlsx_reader._read_xml_member(enc_zf, "xl/worksheets/sheet1.xml")

        neg_zf = SimpleNamespace(getinfo=lambda _n: SimpleNamespace(file_size=-5, flag_bits=0))
        with self.assertRaisesRegex(ValueError, "大小非法"):
            xlsx_reader._read_xml_member(neg_zf, "xl/worksheets/sheet1.xml")

    def test_via_layers_rejects_bool_and_non_sequence_layer_ids(self):
        board_ok = SimpleNamespace(
            copper_layer_ids={1, 15, 2},
            inner_copper_order=(15,),
            parse_stats=SimpleNamespace(bad_records=0),
            rules={},
        )
        vl = load_via_layers(board_ok)
        # bool True equals 1 in Python sets and must not mask TOP_LAYER_ID=1
        for bad_unused in ([True], [1.0], {1: "masked"}, "1", [0]):
            with self.subTest(bad_unused=bad_unused):
                via = SimpleNamespace(via_type="NORMAL", rule_name="", unused_inner_layers=bad_unused)
                self.assertIsNone(vl.contact_layers(via))

        board_bool_active = SimpleNamespace(
            copper_layer_ids={True, 2},
            inner_copper_order=(),
            parse_stats=SimpleNamespace(bad_records=0),
            rules={},
        )
        vl_bad = load_via_layers(board_bool_active)
        self.assertEqual(vl_bad.active, set())
        self.assertIsNone(vl_bad.drill_span(SimpleNamespace(via_type="NORMAL", rule_name="", unused_inner_layers=[])))

        board_bool_order = SimpleNamespace(
            copper_layer_ids={1, 15, 2},
            inner_copper_order=(True,),
            parse_stats=SimpleNamespace(bad_records=0),
            rules={},
        )
        self.assertEqual(load_via_layers(board_bool_order).ordered, ())

    def test_track_rules_rejects_bool_layer_ids_and_falsy_nonlist_selectors(self):
        default_rule = {
            "TRACK:DEFAULT": {
                "ruleState": "DEFAULT",
                "ruleContext": {"track": {"isOpen": True, "content": [{"layerId": 1, "stroMin": 6.0}]}},
            }
        }
        board_bool_layers = SimpleNamespace(
            copper_layer_ids={True, 2},
            parse_stats=SimpleNamespace(bad_records=0),
            rule_selectors=[],
            rules=default_rule,
            tracks=[],
        )
        _name, minima, reason = project_track_minima(board_bool_layers)
        self.assertEqual(minima, {})
        self.assertIn("非法层号", reason)

        for bad_sel in (False, 0, ""):
            with self.subTest(bad_sel=bad_sel):
                board_bad_sel = SimpleNamespace(
                    copper_layer_ids={1, 2},
                    parse_stats=SimpleNamespace(bad_records=0),
                    rule_selectors=bad_sel,
                    rules=default_rule,
                    tracks=[],
                )
                _name, minima, reason = project_track_minima(board_bad_sel)
                self.assertEqual(minima, {})
                self.assertIn("规则选择器", reason)

    def test_connectivity_handles_dict_parse_stats_bad_records(self):
        from assertboard.evidence.connectivity import analyze_net
        from assertboard.evidence.pcb import PcbBoard, PcbPad

        board = PcbBoard(
            path="x.epcb2",
            pads=[
                PcbPad("R1", "1", "SIG", 0.0, 0.0, 10.0, 10.0, 1),
                PcbPad("R2", "1", "SIG", 200.0, 0.0, 10.0, 10.0, 1),
            ],
            parse_stats={"bad_records": 2},
        )
        res = analyze_net(board, "SIG")
        self.assertFalse(res.fully_connected)
        self.assertTrue(res.needs_manual_check)
        self.assertIn("无法解析", res.uncertain)

    def test_load_netlist_rejects_bytes_pathlike_and_blank(self):
        from assertboard.evidence.netlist import load_netlist

        class _BytesPath:
            def __fspath__(self):
                return b"netlist.json"

        for bad in (_BytesPath(), "   ", b"netlist.json"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load_netlist(bad)  # type: ignore[arg-type]

    def test_evidence_loaders_reject_bytes_pathlike_and_blank(self):
        from assertboard.evidence.schematic import SchematicParseError, load_schematic, parse_schematic
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        class _BytesPath:
            def __fspath__(self):
                return b"file.bin"

        for fn, exc_cls in (
            (parse_schematic, SchematicParseError),
            (load_schematic, SchematicParseError),
            (read_xlsx_rows, ValueError),
            (inspect_gerber, ValueError),
        ):
            for bad in (_BytesPath(), "   "):
                with self.subTest(fn=fn.__name__, bad=bad):
                    with self.assertRaises(exc_cls):
                        fn(bad)  # type: ignore[arg-type]

    def test_extract_symbol_pins_and_pin_names_skip_malformed_doc_headers_and_bodies(self):
        from assertboard.evidence.schematic import _extract_symbol_pin_names, _extract_symbol_pins

        valid_doc = [
            ({"type": "DOCHEAD"}, {"docType": "SYMBOL", "uuid": "sym-ok"}),
            ({"type": "PIN", "id": "p1"}, {"x": 10, "y": -20, "partId": "A"}),
            ({"type": "PIN", "id": "p-bad"}, "not-a-dict"),
            ({"type": "ATTR", "id": "a1"}, {"parentId": "p1", "key": "Pin Number", "value": "1"}),
            ({"type": "ATTR", "id": "a2"}, {"parentId": "p1", "key": "Pin Name", "value": "VCC"}),
            ({"type": "ATTR", "id": "a-bad"}, "not-a-dict"),
            "not-a-pair",
            ("bad-head", {}),
        ]
        docs = [
            [({}, "not-a-dict")],
            [("only-one-elem",)],
            [],
            valid_doc,
        ]
        pins = _extract_symbol_pins(docs)  # type: ignore[arg-type]
        names = _extract_symbol_pin_names(docs)  # type: ignore[arg-type]
        self.assertEqual(pins, {"sym-ok": [("1", 10.0, -20.0, "A")]})
        self.assertEqual(names, {"sym-ok": {("A", "1"): "VCC"}})

    def test_format_check_validate_project_rejects_bytes_pathlike_and_blank(self):
        from assertboard.evidence.format_check import validate_project

        class _BytesPath:
            def __fspath__(self):
                return b"proj"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath(), "   ", b"proj"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_project(bad)  # type: ignore[arg-type]

    def test_gerber_members_nonempty_rejects_duplicate_encrypted_nul_and_negative_entries(self):
        import warnings
        import zipfile
        from pathlib import Path
        from unittest import mock

        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate

        with tempfile.TemporaryDirectory() as tmp:
            exp = Path(tmp)
            zpath = exp / "board-gerber.zip"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(zpath, "w") as zf:
                    zf.writestr("Gerber_TopLayer.GTL", b"x" * 64)
                    zf.writestr("Gerber_TopLayer.GTL", b"y" * 64)

            ctx = Context(case_dir=str(exp), netlist_path="", export_dir=str(exp))
            a = Assertion.from_dict({"id": "G-1", "kind": "gerber_members_nonempty", "params": {"file": "board-gerber.zip"}})
            r_dup = evaluate(a, ctx)
            self.assertEqual(r_dup.verdict, Verdict.FAIL)
            self.assertIn("重复条目名", r_dup.violations[0].actual)

            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("Gerber_TopLayer.GTL", b"z" * 64)

            for fname, flag, fsize, expected in (
                ("Gerber_TopLayer.GTL", 0x1, 64, "已加密"),
                ("bad\x00.GTL", 0, 64, "NUL"),
                ("Gerber_TopLayer.GTL", 0, -1, "负值"),
            ):
                info = zipfile.ZipInfo("placeholder.GTL")
                info.filename = fname
                info.flag_bits = flag
                info.file_size = fsize
                with self.subTest(expected=expected), mock.patch.object(zipfile.ZipFile, "infolist", return_value=[info]):
                    res = evaluate(a, ctx)
                self.assertEqual(res.verdict, Verdict.FAIL)
                self.assertIn(expected, res.violations[0].actual)

    def test_load_schematic_skips_esch2_dir_and_pcb_pad_handles_unprintable_pin(self):
        from pathlib import Path

        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad
        from assertboard.evidence.schematic import SchematicParseError, load_schematic

        class _BadStr:
            def __str__(self):
                raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            decoy = root / "decoy.esch2"
            decoy.mkdir()
            with self.assertRaises(SchematicParseError):
                load_schematic(str(root))

            valid = root / "P1.esch2"
            valid.write_text(
                '{"type":"DOCHEAD"}||{"docType":1,"uuid":"p1"}|\n',
                encoding="utf-8",
            )
            sch = load_schematic(str(root))
            self.assertEqual(len(sch.pages), 1)
            self.assertEqual(sch.pages[0].file, "P1.esch2")

        board = PcbBoard(
            path="mem.epcb2",
            pads=[
                PcbPad(
                    designator="U1",
                    pin="1",
                    net="GND",
                    x_mil=0.0,
                    y_mil=0.0,
                    width_mil=20.0,
                    height_mil=20.0,
                    layer_id=1,
                )
            ],
        )
        self.assertIsNone(board.pad("U1", _BadStr()))  # type: ignore[arg-type]
        self.assertIsNotNone(board.pad("U1", "1"))

        arc = PcbArc(
            layer_id=1,
            net="SIG",
            x1=0.0,
            y1=0.0,
            x2=100.0,
            y2=0.0,
            angle_deg=90.0,
            width_mil=6.0,
            arc_type=_BadStr(),  # type: ignore[arg-type]
        )
        self.assertGreater(arc.length_mil, 0.0)

    def test_file_discovery_helpers_skip_matching_directories(self):
        from pathlib import Path
        from unittest import mock

        from assertboard import baseline, crosscheck, inject, repair
        from assertboard.evidence import runtime as rt

        with tempfile.TemporaryDirectory() as tmp:
            case_dir = Path(tmp)
            exp = case_dir / "export"
            exp.mkdir()
            (exp / "decoy-netlist.net").mkdir()
            (exp / "decoy.net").mkdir()

            with self.assertRaises(baseline.BaselineError):
                baseline._find_one(str(case_dir), "export", "-netlist.net")
            with self.assertRaises(inject.InjectionError):
                inject._find_in(str(case_dir), "export", "-netlist.net")
            with self.assertRaises(repair.RepairError):
                repair._netlist_path(str(case_dir))

            real_net = exp / "board-netlist.net"
            real_net.write_text("", encoding="utf-8")
            self.assertEqual(
                Path(baseline._find_one(str(case_dir), "export", "-netlist.net")),
                real_net,
            )
            self.assertEqual(
                Path(inject._find_in(str(case_dir), "export", "-netlist.net")),
                real_net,
            )
            self.assertEqual(Path(repair._netlist_path(str(case_dir))), real_net)

            # crosscheck.build_blind_digest must skip export/decoy.net directory
            real_net.unlink()
            with mock.patch("assertboard.evidence.netlist.load_netlist") as mock_nl:
                with self.assertRaises(crosscheck.CrosscheckError):
                    crosscheck.build_blind_digest(str(case_dir), project_meta={})
            mock_nl.assert_not_called()

            # runtime._collect_once must skip decoy.eprj3 directory
            proj = case_dir / "project"
            proj.mkdir()
            (proj / "decoy.eprj3").mkdir()
            with mock.patch.object(rt, "cli_available", return_value=True):
                ev = rt._collect_once(
                    str(proj),
                    lcsc_ids=None,
                    keep_copy=False,
                    external_project=False,
                    upstream=None,
                    with_production=False,
                    detail_prefixes=None,
                )
            self.assertFalse(ev.available)
            self.assertIn("没有 .eprj3 文件", ev.reason)

            # repair._refresh_runtime_evidence must not treat project/decoy.eprj3 dir as manifest
            seen_dirs = []

            def _fake_collect(project_dir, **_kwargs):
                seen_dirs.append(project_dir)
                return rt.RuntimeEvidence(available=False, reason="stop")

            with mock.patch.object(rt, "cli_available", return_value=True), mock.patch.object(
                rt, "collect", side_effect=_fake_collect
            ):
                repair._refresh_runtime_evidence(str(case_dir))
            self.assertEqual(seen_dirs, [str(case_dir)])

    def test_track_rule_summary_numeric_order_runtime_digest_and_archive_path_guards(self):
        import hashlib
        import json
        from pathlib import Path
        from unittest import mock

        from assertboard.evidence import format_check, runtime_digest
        from assertboard.evidence.pcb import PcbBoard, PcbTrack
        from assertboard.evidence.track_rules import track_rule_summary

        board = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2, 10},
            rules={
                "TRACK:Default": {
                    "ruleState": "DEFAULT",
                    "ruleContext": {
                        "track": {
                            "isOpen": True,
                            "content": [{"layerId": 1, "stroMin": 6}],
                        }
                    },
                }
            },
            tracks=[
                PcbTrack(
                    net="SIG",
                    layer_id=1,
                    width_mil=6.0,
                    x1=0.0,
                    y1=0.0,
                    x2=100.0,
                    y2=0.0,
                )
            ],
        )
        summary = track_rule_summary(board)
        self.assertLess(summary.index("铜层 1 "), summary.index("铜层 2 "))
        self.assertLess(summary.index("铜层 2 "), summary.index("铜层 10 "))

        class _BytesPath:
            def __fspath__(self):
                return b"archive.json"

        class _BrokenPath:
            def __fspath__(self):
                raise TypeError("broken path")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pcb = root / "board.epcb2"
            pcb.write_bytes(b"pcb-data")
            pcb_sha = hashlib.sha256(b"pcb-data").hexdigest()
            arch = root / "format-validation.json"
            arch.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "pcb_sha256": pcb_sha,
                        "lenient": True,
                        "result": {
                            "ok": True,
                            "records": 1,
                            "docs": 1,
                            "pcb_records": 1,
                            "error_count": 0,
                            "warning_count": 0,
                            "doc_types": [123],
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.assertIsNone(format_check.load_validation_archive(_BytesPath(), str(pcb)))  # type: ignore[arg-type]
            self.assertIsNone(format_check.load_validation_archive(_BrokenPath(), str(pcb)))  # type: ignore[arg-type]
            self.assertIsNone(format_check.load_validation_archive("   ", str(pcb)))
            self.assertIsNone(format_check.load_validation_archive(str(root), str(pcb)))
            self.assertIsNone(format_check.load_validation_archive(str(arch), str(root)))
            self.assertIsNone(format_check.load_validation_archive(str(arch), str(pcb)))

            # runtime_digest must tolerate non-string / huge-int source and non-string pcb_sha256
            rt_dir = root / "runtime"
            rt_dir.mkdir()
            (rt_dir / "evidence.json").write_text('{"available": true, "source": ["bad"]}', encoding="utf-8")
            (rt_dir / "format-validation.json").write_text(
                '{"pcb_sha256": ["not-a-str"], "result": {"records": 1, "docs": 1}}',
                encoding="utf-8",
            )
            md, _hd, _he, has_any = runtime_digest.render_runtime_facts(str(root))
            self.assertTrue(has_any)
            self.assertIn("官方 `format validate` 归档结果", md)

            with mock.patch.object(
                runtime_digest.json,
                "load",
                side_effect=[
                    {"available": True, "source": 10**5000},
                    {"pcb_sha256": 10**5000, "result": {"records": 1, "docs": 1}},
                ],
            ):
                md_huge, _hd2, _he2, has_any2 = runtime_digest.render_runtime_facts(str(root))
            self.assertTrue(has_any2)
            self.assertIn("运行时取证元信息", md_huge)

    def test_runtime_from_dict_and_digest_base_name_reject_non_strings(self):
        from unittest import mock

        from assertboard.evidence import runtime as rt
        from assertboard.evidence import runtime_digest

        for key in (
            "reason",
            "note",
            "source",
            "cli",
            "cli_version",
            "session_id",
            "project_dir",
            "project_sha256",
            "collected_at",
        ):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    rt.RuntimeEvidence.from_dict({key: ["bad"]})
                ev_none = rt.RuntimeEvidence.from_dict({key: None})
                self.assertEqual(getattr(ev_none, key), "")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                rt,
                "_run",
                return_value=({"ok": False, "error": {"code": 10**5000, "message": 10**5000}}, ""),
            ):
                val, err = rt._invoke("sess", "void 0", tmp, "huge_err")
        self.assertIsNone(val)
        self.assertIn("ok=false", err)

        self.assertEqual(runtime_digest._base_name(10**5000), "")
        self.assertEqual(runtime_digest._base_name(["PCB1.epcb2"]), "")
        self.assertEqual(runtime_digest._base_name(None), "")
        self.assertEqual(runtime_digest._base_name("sub/PCB1.epcb2"), "PCB1.epcb2")

    def test_format_check_rejects_non_string_doc_type_and_handles_non_string_problem_value(self):
        import json
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock

        from assertboard.evidence import format_check

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pcb = root / "board.epcb2"
            pcb.write_text('{"type":"DOCHEAD"}||{}\n', encoding="utf-8")

            bad_payload = {
                "ok": True,
                "value": {
                    "ok": True,
                    "input": {"records": 1},
                    "docs": [{"docType": ["PCB"], "records": 1}],
                    "summary": {"error": 0, "warning": 0, "info": 0},
                    "problems": [],
                },
            }
            fake_proc = SimpleNamespace(stdout=json.dumps(bad_payload), stderr="", returncode=0)
            with mock.patch.object(format_check, "cli_available", return_value=True), mock.patch.object(
                format_check.subprocess, "run", return_value=fake_proc
            ):
                self.assertIsNone(format_check.validate_file(str(pcb)))

            fv = format_check.FormatValidation(
                ok=False,
                records=1,
                docs=1,
                doc_types=["PCB"],
                pcb_records=1,
                error_count=1,
                warning_count=0,
                problems=[
                    {
                        "code": "REF_DANGLING",
                        "severity": "error",
                        "docType": "SYMBOL",
                        "type": "OBJ",
                        "field": "content",
                        "value": 10**5000,
                    }
                ],
            )
            with mock.patch.object(format_check, "validate_file", return_value=fv):
                entry = format_check._validate_document(pcb, root)
            self.assertEqual(entry["status"], "needs_review")
            self.assertNotIn("advisory", entry)

    def test_xlsx_reader_rejects_doctype_entity_and_load_archived_skips_dir(self):
        from pathlib import Path

        from assertboard.evidence import runtime as rt
        from assertboard.evidence.xlsx_reader import read_xlsx_rows

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_arch = root / "evidence.json"
            fake_arch.mkdir()
            ev = rt.load_archived(str(fake_arch), str(root))
            self.assertFalse(ev.available)
            self.assertIn("没有归档证据", ev.reason)

            for name, shared_xml, sheet_xml in (
                (
                    "doctype_sheet.xlsx",
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
                    '<!DOCTYPE foo [<!ENTITY x "y">]><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>',
                ),
                (
                    "doctype_shared.xlsx",
                    '<!DOCTYPE sst [<!ENTITY a "b">]><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>',
                ),
                (
                    "utf16_doctype.xlsx",
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
                    '<!DOCTYPE worksheet><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>',
                ),
            ):
                xp = root / name
                with zipfile.ZipFile(xp, "w") as zf:
                    zf.writestr("xl/sharedStrings.xml", shared_xml.encode("utf-8"))
                    data = sheet_xml.encode("utf-16") if "utf16" in name else sheet_xml.encode("utf-8")
                    zf.writestr("xl/worksheets/sheet1.xml", data)
                with self.subTest(name=name), self.assertRaises(ValueError) as cm:
                    read_xlsx_rows(str(xp))
                self.assertIn("DOCTYPE/ENTITY", str(cm.exception))

    def test_engine_and_evaluators_reject_directory_spoofs_for_netlist_pcb_and_gerber(self):
        import json
        from pathlib import Path

        from assertboard import engine
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, _need_pcb, evaluate

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exp = root / "export"
            exp.mkdir()
            (exp / "board-gerber.zip").mkdir()
            (exp / "board.net").mkdir()
            (root / "board.epcb2").mkdir()

            ctx = Context(
                case_dir=str(root),
                netlist_path="",
                export_dir=str(exp),
                pcb_path=str(root / "board.epcb2"),
            )
            a_gerber = Assertion.from_dict(
                {"id": "G-DIR", "kind": "gerber_members_nonempty", "params": {"file": "board-gerber.zip"}}
            )
            r_gerber = evaluate(a_gerber, ctx)
            self.assertEqual(r_gerber.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("不是普通文件", r_gerber.note)

            board, r_pcb = _need_pcb(
                Assertion.from_dict({"id": "P-DIR", "kind": "pcb_board_size", "params": {}}),
                ctx,
            )
            self.assertIsNone(board)
            self.assertEqual(r_pcb.verdict, Verdict.UNVERIFIABLE)

            af = root / "assertions.json"
            af.write_text(
                json.dumps(
                    {
                        "case": "dir-spoof",
                        "project": {"netlist": "export/board.net", "export_dir": "export"},
                        "assertions": [{"id": "A1", "kind": "net_exists", "params": {"net": "GND"}}],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(FileNotFoundError):
                engine.build_context(str(root), str(af))

    def test_find_export_and_find_case_pcb_skip_matching_directories(self):
        from pathlib import Path
        from unittest import mock

        from assertboard import html_report
        from assertboard.evaluators import Context

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exp = root / "export"
            exp.mkdir()
            (exp / "a-bom.xlsx").mkdir()
            ctx = Context(case_dir=str(root), netlist_path="", export_dir=str(exp))
            self.assertEqual(ctx._find_export("*-bom.xlsx"), "")

            real_bom = exp / "b-bom.xlsx"
            real_bom.write_bytes(b"")
            self.assertEqual(Path(ctx._find_export("*-bom.xlsx")), real_bom)

            pcb_dir = root / "pcb"
            pcb_dir.mkdir()
            (pcb_dir / "a.epcb2").mkdir()
            with mock.patch.object(html_report, "load_pcb") as mock_pcb:
                self.assertIsNone(html_report._find_case_pcb(str(root)))
            mock_pcb.assert_not_called()

            real_pcb = pcb_dir / "b.epcb2"
            real_pcb.write_text("", encoding="utf-8")
            with mock.patch.object(html_report, "load_pcb", return_value="sentinel") as mock_pcb:
                self.assertEqual(html_report._find_case_pcb(str(root)), "sentinel")
            mock_pcb.assert_called_once_with(str(real_pcb))

    def test_board_outline_valid_rejects_bool_and_checks_finiteness_before_closing_pop(self):
        import math

        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard

        a = Assertion.from_dict({"id": "OL-1", "kind": "pcb_board_outline_valid", "params": {}})
        for label, pts, expected_substr in (
            (
                "bool_vertex",
                [(True, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)],
                "布尔值",
            ),
            (
                "nan_closing_vertex",
                [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0), (math.nan, 0.0)],
                "非有限",
            ),
            (
                "huge_diff_no_overflow",
                [(1e308, 0.0), (-1e308, 0.0), (0.0, 1e308), (-1e308, 0.0)],
                "溢出",
            ),
        ):
            board = PcbBoard(path="mem.epcb2", outline_points=pts)
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            with self.subTest(label=label):
                res = evaluate(a, ctx)
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)
                self.assertIn(expected_substr, res.note)

    def test_copper_edge_and_mounting_hole_clearance_reject_bool_outline_vertices(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbPad

        board = PcbBoard(
            path="mem.epcb2",
            outline_points=[(True, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)],
            copper_layer_ids={1},
            pads=[
                PcbPad(
                    designator="H1",
                    pin="1",
                    net="",
                    x_mil=500.0,
                    y_mil=500.0,
                    width_mil=120.0,
                    height_mil=120.0,
                    layer_id=12,
                    hole_mil=120.0,
                )
            ],
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
        ctx._pcb = board
        ctx._pcb_loaded = True

        r_edge = evaluate(
            Assertion.from_dict(
                {"id": "E-BOOL", "kind": "pcb_copper_edge_clearance", "params": {"min_clearance_mm": 0.3}}
            ),
            ctx,
        )
        self.assertEqual(r_edge.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("板框顶点", r_edge.note)

        r_mh = evaluate(
            Assertion.from_dict(
                {
                    "id": "MH-BOOL",
                    "kind": "pcb_mounting_hole_clearance",
                    "params": {"designators": ["H1"], "keepout_radius_mm": 3.0, "min_board_edge_mm": 2.0},
                }
            ),
            ctx,
        )
        self.assertEqual(r_mh.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("板框坐标", r_mh.note)

    def test_primitive_to_primitive_distance_rejects_huge_center_diff_and_nan_candidate(self):
        import math

        from assertboard.evidence import reference_plane as rp

        c1 = ("C", -1e308, 0.0, 10.0)
        c2 = ("C", 1e308, 0.0, 10.0)
        with self.assertRaises(ValueError):
            rp._primitive_to_primitive_distance_mil(c1, c2)

        # Even if a valid finite candidate exists, a NaN distance candidate must raise instead of being swallowed by min()
        a1 = ("A", 0.0, 0.0, 10.0, 0.0, math.pi)
        a2 = ("A", 100.0, 0.0, 10.0, 0.0, math.pi)
        from unittest import mock

        with mock.patch.object(
            rp,
            "_point_to_primitive_distance",
            side_effect=[50.0, math.nan, 50.0, 50.0],
        ):
            with self.assertRaises(ValueError):
                rp._primitive_to_primitive_distance_mil(a1, a2)

    def test_point_to_primitive_distance_handles_huge_segment_and_circle_overflow(self):
        import math

        from assertboard.evidence import reference_plane as rp

        # Huge segment at 1e200 previously hit l2=inf -> t=0.0 -> wrong 1e200; now exact 10.0
        seg_200 = ("L", -1e200, 0.0, 1e200, 0.0)
        self.assertAlmostEqual(rp._point_to_primitive_distance(0.0, 10.0, seg_200), 10.0, places=6)

        # Overflowing diffs degrade to math.inf rather than NaN
        seg_308 = ("L", -1e308, 0.0, 1e308, 0.0)
        self.assertTrue(math.isinf(rp._point_to_primitive_distance(0.0, 10.0, seg_308)))
        self.assertTrue(math.isinf(rp._point_to_primitive_distance(1e308, 0.0, ("C", -1e308, 0.0, 10.0))))
        self.assertTrue(
            math.isinf(rp._point_to_primitive_distance(1e308, 0.0, ("A", -1e308, 0.0, 10.0, 0.0, math.pi)))
        )

    def test_arc_points_handles_unprintable_arc_type_and_overflow_diffs(self):
        from assertboard.evidence import geometry, reference_plane as rp

        class _BadStr:
            def __str__(self):
                raise RuntimeError("boom")

        pts = geometry.arc_points(0.0, 0.0, 100.0, 0.0, 90.0, arc_type=_BadStr())  # type: ignore[arg-type]
        self.assertGreaterEqual(len(pts), 3)
        self.assertEqual(geometry.arc_points(-1e308, 0.0, 1e308, 0.0, 90.0, arc_type="CENT"), [])

        with self.assertRaises(ValueError):
            rp.point_to_pour_copper_distance_mil(
                0.0,
                0.0,
                [[[-1e308, 0.0, "L", 1e308, 0.0, "L", 1e308, 10.0]]],
            )

    def test_arc_crossings_and_sample_arc_segments_guard_nan_and_overflow(self):
        import math

        from assertboard.evidence import connectivity as conn
        from assertboard.evidence import reference_plane as rp
        from assertboard.evidence.pcb import PcbArc

        with self.assertRaises(ValueError):
            rp._arc_crossings((0.0, 0.0), (10.0, 0.0), math.nan, 10.0)
        with self.assertRaises(ValueError):
            rp._arc_crossings((-1e308, 0.0), (1e308, 0.0), 90.0, 1e308)
        with self.assertRaises(ValueError):
            rp._ring_boundary_primitives([-1e308, 0.0, "L", 1e308, 0.0])
        with self.assertRaises(ValueError):
            rp._ring_boundary_primitives([0.0, 0.0, "ARC", math.nan, 10.0, 0.0])

        # Tiny DOT angle whose h=(chord/2)/tan(theta/2) overflows must return [] instead of NaN
        arc = PcbArc(
            net="SIG",
            layer_id=1,
            width_mil=6.0,
            x1=0.0,
            y1=0.0,
            x2=1e300,
            y2=0.0,
            angle_deg=1e-10,
            arc_type="DOT",
        )
        self.assertEqual(conn.sample_arc_segments(arc), [])

    def test_line_crossing_handles_huge_coordinates_without_nan_or_inf(self):
        import math

        from assertboard.evidence import reference_plane as rp

        # Previously produced NaN via inf * 0.0
        self.assertEqual(rp._line_crossing((-1e308, -1e308), (1e308, 1e308), 10.0), [0.0])
        self.assertEqual(rp._line_crossing((-1e308, 0.0), (1e308, 10.0), 10.0), [-1e308])
        # Previously produced inf via -1e308 + inf * 0.5
        self.assertEqual(rp._line_crossing((-1e308, -10.0), (1e308, 10.0), 10.0), [0.0])
        with self.assertRaises(ValueError):
            rp._line_crossing((0.0, math.nan), (10.0, 10.0), 10.0)

    def test_hv_creepage_and_power_via_array_guard_deduct_and_radius_overflow(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbVia

        board_hv = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            inner_copper_order=[],
            vias=[
                PcbVia(net="HV", x_mil=-1e308, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL", record_id="V1"),
                PcbVia(net="GND", x_mil=1e308, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL", record_id="V2"),
            ],
        )
        ctx_hv = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
        ctx_hv._pcb = board_hv
        ctx_hv._pcb_loaded = True
        r_hv = evaluate(
            Assertion.from_dict(
                {
                    "id": "HV-OVF",
                    "kind": "pcb_creepage_hv_clearance",
                    "params": {"hv_nets": ["HV"], "lv_nets": ["GND"], "min_clearance_mm": 2.0},
                }
            ),
            ctx_hv,
        )
        self.assertEqual(r_hv.verdict, Verdict.UNVERIFIABLE)

        board_va = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            inner_copper_order=[],
            components={"U1": PcbComponent(designator="U1", x_mil=-1e308, y_mil=0.0, angle=0.0, layer_id=1)},
            vias=[PcbVia(net="VCC", x_mil=1e308, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL", record_id="V1")],
        )
        ctx_va = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
        ctx_va._pcb = board_va
        ctx_va._pcb_loaded = True
        r_va = evaluate(
            Assertion.from_dict(
                {
                    "id": "VA-OVF",
                    "kind": "pcb_power_via_array",
                    "params": {
                        "net": "VCC",
                        "required_layer_ids": [1, 2],
                        "min_via_count": 1,
                        "around_designator": "U1",
                        "radius_mm": 5.0,
                    },
                }
            ),
            ctx_va,
        )
        self.assertEqual(r_va.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("溢出", r_va.note)

    def test_track_pad_clearance_rejects_unknown_or_bool_layer_without_filter(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbTrack

        a = Assertion.from_dict(
            {"id": "TP-1", "kind": "pcb_track_pad_clearance", "params": {"min_clearance_mm": 0.2}}
        )
        for label, tracks, arcs, pads in (
            (
                "unknown_track_layer",
                [PcbTrack(net="SIG", layer_id=1, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, source_layer_known=False)],
                [],
                [PcbPad(designator="U1", pin="1", net="GND", x_mil=50.0, y_mil=200.0, width_mil=20.0, height_mil=20.0, layer_id=1)],
            ),
            (
                "bool_arc_layer",
                [],
                [PcbArc(net="SIG", layer_id=True, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)],  # type: ignore[arg-type]
                [PcbPad(designator="U1", pin="1", net="GND", x_mil=50.0, y_mil=200.0, width_mil=20.0, height_mil=20.0, layer_id=1)],
            ),
            (
                "bool_pad_layer",
                [PcbTrack(net="SIG", layer_id=1, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0)],
                [],
                [PcbPad(designator="U1", pin="1", net="GND", x_mil=50.0, y_mil=200.0, width_mil=20.0, height_mil=20.0, layer_id=True)],  # type: ignore[arg-type]
            ),
        ):
            board = PcbBoard(path="mem.epcb2", copper_layer_ids={1}, tracks=tracks, arcs=arcs, pads=pads)
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            with self.subTest(label=label):
                res = evaluate(a, ctx)
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

    def test_via_pad_solder_bridge_and_pad_to_pad_reject_bool_layer_and_hole(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbVia

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        board_vp = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            inner_copper_order=[],
            vias=[PcbVia(net="SIG", x_mil=0.0, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL")],
            pads=[PcbPad(designator="U1", pin="1", net="GND", x_mil=200.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=True)],  # type: ignore[arg-type]
        )
        r_vp = _eval_board(board_vp, {"id": "VP-BOOL", "kind": "pcb_via_pad_clearance", "params": {"min_clearance_mm": 0.2}})
        self.assertEqual(r_vp.verdict, Verdict.UNVERIFIABLE)

        for label, bad_kwargs in (("bool_layer", {"layer_id": True}), ("bool_hole", {"layer_id": 1, "hole_mil": False})):
            pads = [
                PcbPad(designator="U1", pin="1", net="N1", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, **bad_kwargs),  # type: ignore[arg-type]
                PcbPad(designator="U1", pin="2", net="N2", x_mil=100.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
            ]
            board_p = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1)},
                pads=pads,
            )
            with self.subTest(kind="solder_mask", label=label):
                r_sm = _eval_board(
                    board_p,
                    {"id": "SM-BOOL", "kind": "pcb_solder_mask_bridge_check", "params": {"min_pad_gap_mm": 0.1, "min_pin_count": 2}},
                )
                self.assertEqual(r_sm.verdict, Verdict.UNVERIFIABLE)
            with self.subTest(kind="pad_to_pad", label=label):
                r_pp = _eval_board(
                    board_p,
                    {"id": "PP-BOOL", "kind": "pcb_pad_to_pad_clearance", "params": {"min_clearance_mm": 0.15}},
                )
                self.assertEqual(r_pp.verdict, Verdict.UNVERIFIABLE)

    def test_track_width_window_and_copper_balance_reject_unknown_or_bool_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        for label, tracks, arcs in (
            (
                "unknown_track_layer",
                [PcbTrack(net="SIG", layer_id=1, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, source_layer_known=False)],
                [],
            ),
            (
                "bool_arc_layer",
                [],
                [PcbArc(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)],  # type: ignore[arg-type]
            ),
        ):
            board = PcbBoard(path="mem.epcb2", copper_layer_ids={1, 2}, tracks=tracks, arcs=arcs)
            with self.subTest(kind="width_window", label=label):
                res = _eval_board(
                    board,
                    {"id": "TW-BOOL", "kind": "pcb_track_width_window", "params": {"min_width_mm": 0.1, "max_width_mm": 0.5}},
                )
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

        board_bal = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="S1", layer_id=True, width_mil=6.0, x1=0.0, y1=0.0, x2=1000.0, y2=0.0),  # type: ignore[arg-type]
                PcbTrack(net="S2", layer_id=2, width_mil=6.0, x1=0.0, y1=0.0, x2=1000.0, y2=0.0),
            ],
        )
        r_bal = _eval_board(
            board_bal,
            {"id": "CB-BOOL", "kind": "pcb_layer_copper_usage_balance", "params": {"layer_pairs": [[1, 2]], "max_length_ratio": 3.0}},
        )
        self.assertEqual(r_bal.verdict, Verdict.UNVERIFIABLE)

    def test_stub_trace_and_silkscreen_over_pad_reject_bool_or_non_int_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbSilkMark, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_stub_trace_max_length: bool/non-positive track layer_id or pad layer_id
        for label, tr_layer, pad_layer in (
            ("bool_track_layer", True, 1),
            ("zero_track_layer", 0, 1),
            ("bool_pad_layer", 1, True),
        ):
            board_st = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                tracks=[PcbTrack(net="HS", layer_id=tr_layer, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0)],  # type: ignore[arg-type]
                pads=[PcbPad(designator="U1", pin="1", net="HS", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=pad_layer)],  # type: ignore[arg-type]
            )
            with self.subTest(kind="stub_trace", label=label):
                res = _eval_board(
                    board_st,
                    {"id": "ST-BOOL", "kind": "pcb_stub_trace_max_length", "params": {"nets": ["HS"], "max_stub_mm": 0.5}},
                )
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

        # 2) pcb_silkscreen_over_pad: bool/float pad or silkscreen layer_id
        for label, pad_layer, silk_layer in (
            ("bool_pad_layer", True, 3),
            ("float_silk_layer", 1, 3.0),
        ):
            board_sk = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                pads=[
                    PcbPad(designator="U1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=pad_layer),  # type: ignore[arg-type]
                    PcbPad(designator="U1", pin="2", net="GND", x_mil=200.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
                ],
                silk_marks=[PcbSilkMark(kind="TEXT", layer_id=silk_layer, x_mil=200.0, y_mil=200.0, text="U1")],  # type: ignore[arg-type]
            )
            with self.subTest(kind="silkscreen_over_pad", label=label):
                res = _eval_board(
                    board_sk,
                    {"id": "SK-BOOL", "kind": "pcb_silkscreen_over_pad", "params": {"margin_mm": 0.0}},
                )
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

    def test_via_in_pad_mounting_hole_pour_and_acid_trap_reject_invalid_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbPour, PcbTrack, PcbVia

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_via_in_pad: bool/zero pad layer_id -> UNVERIFIABLE
        for bad_lid in (True, 0, 1.0):
            board_vip = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                pads=[
                    PcbPad(designator="U1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=bad_lid),  # type: ignore[arg-type]
                    PcbPad(designator="U1", pin="2", net="GND", x_mil=200.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
                ],
                vias=[PcbVia(net="GND", x_mil=500.0, y_mil=500.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL")],
            )
            with self.subTest(kind="via_in_pad", lid=repr(bad_lid)):
                r = _eval_board(board_vip, {"id": "VIP-L", "kind": "pcb_via_in_pad_check", "params": {}})
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        # 2) pcb_mounting_hole_clearance: bool/zero pour layer_id -> UNVERIFIABLE
        for bad_lid in (True, 0, 2.0):
            board_mh = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                outline_points=[(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)],
                pads=[PcbPad(designator="H1", pin="1", net="", x_mil=200.0, y_mil=200.0, width_mil=160.0, height_mil=160.0, hole_mil=126.0, layer_id=12)],
                pours=[PcbPour(net="VCC", layer_id=bad_lid, record_id="P1", has_fill_record=False)],  # type: ignore[arg-type]
            )
            with self.subTest(kind="mounting_hole_pour", lid=repr(bad_lid)):
                r = _eval_board(
                    board_mh,
                    {"id": "MH-L", "kind": "pcb_mounting_hole_clearance", "params": {"keepout_radius_mm": 3.0, "min_hole_mm": 2.5}},
                )
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        # 3) pcb_acid_trap_acute_angle: non-positive track layer_id -> UNVERIFIABLE
        board_at = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="SIG", layer_id=0, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0),
                PcbTrack(net="SIG", layer_id=0, width_mil=6.0, x1=100.0, y1=0.0, x2=0.0, y2=10.0),
            ],
        )
        r_at = _eval_board(board_at, {"id": "AT-L", "kind": "pcb_acid_trap_acute_angle", "params": {"min_angle_deg": 85.0}})
        self.assertEqual(r_at.verdict, Verdict.UNVERIFIABLE)

    def test_silkscreen_pin1_and_trace_current_reject_invalid_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbSilkMark, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_silkscreen_polarity_and_pin1: invalid comp.layer_id or mark.layer_id -> UNVERIFIABLE
        board_sp1 = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=True, designator_visible=True, designator_layer_id=3)},  # type: ignore[arg-type]
            pads=[PcbPad(designator="U1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1)],
        )
        r_sp1 = _eval_board(
            board_sp1,
            {"id": "SP1-C", "kind": "pcb_silkscreen_pin1_marker", "params": {"designators": ["U1"]}},
        )
        self.assertEqual(r_sp1.verdict, Verdict.UNVERIFIABLE)

        board_sp2 = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1, designator_visible=True, designator_layer_id=3)},
            pads=[PcbPad(designator="U1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1)],
            silk_marks=[PcbSilkMark(kind="TEXT", layer_id=3.0, x_mil=10.0, y_mil=0.0, text="1")],  # type: ignore[arg-type]
        )
        r_sp2 = _eval_board(
            board_sp2,
            {"id": "SP1-M", "kind": "pcb_silkscreen_pin1_marker", "params": {"designators": ["U1"]}},
        )
        self.assertEqual(r_sp2.verdict, Verdict.UNVERIFIABLE)

        # 2) pcb_current_carrying_trace_width: bool/zero track layer_id -> UNVERIFIABLE (no outer-layer half-width spoof)
        for bad_lid in (True, 0):
            board_cc = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2, 15},
                tracks=[PcbTrack(net="PWR", layer_id=bad_lid, width_mil=25.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0)],  # type: ignore[arg-type]
            )
            with self.subTest(kind="current_width", lid=repr(bad_lid)):
                r_cc = _eval_board(
                    board_cc,
                    {"id": "CC-L", "kind": "pcb_trace_current_capacity", "params": {"net": "PWR", "current_a": 1.0}},
                )
                self.assertEqual(r_cc.verdict, Verdict.UNVERIFIABLE)

    def test_creepage_hv_and_tombstone_reject_invalid_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbComponent, PcbPad, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        lv_track = PcbTrack(net="GND", layer_id=1, width_mil=10.0, x1=0.0, y1=500.0, x2=100.0, y2=500.0)
        hv_assertion = {
            "id": "HV-L",
            "kind": "pcb_creepage_hv_clearance",
            "params": {"hv_nets": ["HV"], "lv_nets": ["GND"], "min_clearance_mm": 2.0},
        }
        for label, tracks, arcs, pads in (
            (
                "bool_track",
                [PcbTrack(net="HV", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0), lv_track],  # type: ignore[arg-type]
                [],
                [],
            ),
            (
                "zero_track",
                [PcbTrack(net="HV", layer_id=0, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0), lv_track],
                [],
                [],
            ),
            (
                "bool_arc",
                [lv_track],
                [PcbArc(net="HV", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)],  # type: ignore[arg-type]
                [],
            ),
            (
                "float_pad",
                [lv_track],
                [],
                [PcbPad(designator="J1", pin="1", net="HV", x_mil=50.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1.0)],  # type: ignore[arg-type]
            ),
        ):
            board_hv = PcbBoard(path="mem.epcb2", copper_layer_ids={1, 2}, tracks=tracks, arcs=arcs, pads=pads)
            with self.subTest(kind="creepage_hv", label=label):
                r_hv = _eval_board(board_hv, hv_assertion)
                self.assertEqual(r_hv.verdict, Verdict.UNVERIFIABLE)

        ts_assertion = {"id": "TS-L", "kind": "pcb_tombstone_pad_symmetry", "params": {"designators": ["R1"]}}
        r1_comp = {"R1": PcbComponent(designator="R1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1)}
        good_pads = [
            PcbPad(designator="R1", pin="1", net="N1", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
            PcbPad(designator="R1", pin="2", net="N2", x_mil=60.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
        ]
        for label, pads, tracks in (
            (
                "bool_pad_layer",
                [
                    PcbPad(designator="R1", pin="1", net="N1", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=True),  # type: ignore[arg-type]
                    good_pads[1],
                ],
                [],
            ),
            (
                "float_pad_layer",
                [
                    PcbPad(designator="R1", pin="1", net="N1", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=12.0),  # type: ignore[arg-type]
                    good_pads[1],
                ],
                [],
            ),
            (
                "unknown_track_layer",
                good_pads,
                [
                    PcbTrack(net="N1", layer_id=1, width_mil=8.0, x1=-40.0, y1=0.0, x2=0.0, y2=0.0, source_layer_known=False),
                    PcbTrack(net="N2", layer_id=1, width_mil=8.0, x1=60.0, y1=0.0, x2=100.0, y2=0.0),
                ],
            ),
            (
                "bool_track_layer",
                good_pads,
                [
                    PcbTrack(net="N1", layer_id=True, width_mil=8.0, x1=-40.0, y1=0.0, x2=0.0, y2=0.0),  # type: ignore[arg-type]
                    PcbTrack(net="N2", layer_id=1, width_mil=8.0, x1=60.0, y1=0.0, x2=100.0, y2=0.0),
                ],
            ),
        ):
            board_ts = PcbBoard(path="mem.epcb2", copper_layer_ids={1, 2}, components=r1_comp, pads=pads, tracks=tracks)
            with self.subTest(kind="tombstone", label=label):
                r_ts = _eval_board(board_ts, ts_assertion)
                self.assertEqual(r_ts.verdict, Verdict.UNVERIFIABLE)

    def test_keepout_zone_clear_rejects_invalid_or_bool_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import (
            PcbArc,
            PcbBoard,
            PcbComponent,
            PcbKeepout,
            PcbPour,
            PcbTrack,
        )

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        zone_assertion = {
            "id": "KO-L",
            "kind": "pcb_keepout_zone_clear",
            "params": {
                "zones": [
                    {
                        "name": "Z1",
                        "x_min_mm": 0.0,
                        "y_min_mm": 0.0,
                        "x_max_mm": 10.0,
                        "y_max_mm": 10.0,
                        "layer_ids": [1],
                    }
                ]
            },
        }
        # 1) Invalid keepout zone layer_id (bool / negative)
        for bad_lid in (True, -1):
            b_ko = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                keepouts=[
                    PcbKeepout(
                        record_id="KO1",
                        name="K1",
                        layer_id=bad_lid,  # type: ignore[arg-type]
                        prohibit_types={"TRACK"},
                        polygons=[[(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]],
                    )
                ],
            )
            with self.subTest(kind="keepout", lid=repr(bad_lid)):
                r = _eval_board(b_ko, {"id": "KO-Z", "kind": "pcb_keepout_zone_clear", "params": {}})
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        # 2) Invalid component, track, arc, and pour layer_id inside explicit zone
        for label, kwargs in (
            ("bool_comp", {"components": {"U1": PcbComponent(designator="U1", x_mil=500.0, y_mil=500.0, angle=0.0, layer_id=True)}}),
            ("zero_track", {"tracks": [PcbTrack(net="SIG", layer_id=0, width_mil=6.0, x1=0.0, y1=500.0, x2=100.0, y2=500.0)]}),
            ("bool_arc", {"arcs": [PcbArc(net="SIG", layer_id=True, width_mil=6.0, x1=0.0, y1=500.0, x2=100.0, y2=500.0, angle_deg=90.0)]}),
            ("float_pour", {"pours": [PcbPour(net="GND", layer_id=1.0, record_id="P1", polygons=[[(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]])]}),
        ):
            b = PcbBoard(path="mem.epcb2", copper_layer_ids={1, 2}, **kwargs)  # type: ignore[arg-type]
            with self.subTest(kind="zone_item", label=label):
                r = _eval_board(b, zone_assertion)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_via_stub_max_and_testpoint_coverage_reject_invalid_layer(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbTrack, PcbVia

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_testpoint_coverage: bool/float/zero pad layer_id must not pass as TOP test point
        for bad_lid in (True, 1.0, 0):
            board_tp = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2},
                pads=[
                    PcbPad(
                        designator="TP1",
                        pin="1",
                        net="SIG",
                        x_mil=0.0,
                        y_mil=0.0,
                        width_mil=40.0,
                        height_mil=40.0,
                        layer_id=bad_lid,  # type: ignore[arg-type]
                    )
                ],
            )
            with self.subTest(kind="testpoint", lid=repr(bad_lid)):
                r = _eval_board(
                    board_tp,
                    {
                        "id": "TP-L",
                        "kind": "pcb_testpoint_coverage",
                        "params": {"required_nets": ["SIG"], "required_side": "TOP"},
                    },
                )
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

        # 2) pcb_via_stub_max: bool track/arc/pad layer_id or bool hole_mil -> UNVERIFIABLE
        layers = [
            {"layer_id": 1, "name": "TopLayer", "thickness_mm": 0.035},
            {"layer_id": 15, "name": "Inner1", "thickness_mm": 0.035},
            {"layer_id": 16, "name": "Inner2", "thickness_mm": 0.035},
            {"layer_id": 2, "name": "BottomLayer", "thickness_mm": 0.035},
        ]
        via = PcbVia(net="HS", x_mil=0.0, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL", record_id="V1")
        for label, tracks, arcs, pads in (
            (
                "bool_track_layer",
                [PcbTrack(net="HS", layer_id=True, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0)],  # type: ignore[arg-type]
                [],
                [],
            ),
            (
                "bool_arc_layer",
                [],
                [PcbArc(net="HS", layer_id=True, width_mil=6.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)],  # type: ignore[arg-type]
                [],
            ),
            (
                "bool_pad_layer",
                [],
                [],
                [PcbPad(designator="U1", pin="1", net="HS", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=True)],  # type: ignore[arg-type]
            ),
        ):
            board_vs = PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1, 2, 15, 16},
                copper_layers=layers,
                inner_copper_order=[15, 16],
                vias=[via],
                tracks=tracks,
                arcs=arcs,
                pads=pads,
            )
            with self.subTest(kind="via_stub_max", label=label):
                r = _eval_board(
                    board_vs,
                    {"id": "VS-L", "kind": "pcb_via_stub_max", "params": {"net": "HS", "max_stub_mm": 0.5}},
                )
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_pcb_parse_id_and_handoff_case_and_exp_revisions_guards(self):
        import importlib.util
        import json
        import pathlib
        import sys
        import tempfile
        from assertboard.evidence.pcb import _parse_id
        from assertboard.handoff import _find_previous_report

        # 1) pcb._parse_id rejects embedded objects with duplicate JSON keys
        self.assertEqual(_parse_id('["PAD_NET",{"a":1,"a":2}]'), [])
        self.assertEqual(_parse_id('["PAD_NET","U1","1"]'), ["PAD_NET", "U1", "1"])

        # 2) handoff._find_previous_report ignores non-string case without calling str()
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            job1 = root / "job-1"
            job1.mkdir()
            (job1 / "gate.json").write_text(
                json.dumps({"assertions_sha256": "abc", "report_json": "report.json"}),
                encoding="utf-8",
            )
            (job1 / "report.json").write_text(
                json.dumps({"case": 123, "results": [{"id": "A1", "verdict": "PASS"}]}),
                encoding="utf-8",
            )
            self.assertIsNone(_find_previous_report(root / "job-2", "abc", case_name="123"))

        # 3) tools/exp_handoff_revisions._read_json rejects BOM? No, accepts BOM & rejects duplicate keys
        tools_dir = str(pathlib.Path(__file__).resolve().parents[1] / "tools")
        added = False
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
            added = True
        try:
            spec = importlib.util.spec_from_file_location(
                "exp_handoff_revisions_test",
                pathlib.Path(tools_dir) / "exp_handoff_revisions.py",
            )
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        finally:
            if added:
                sys.path.remove(tools_dir)
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "dup.json"
            p.write_text('\ufeff{"a": 1, "a": 2}', encoding="utf-8")
            with self.assertRaises(ValueError):
                mod._read_json(p)
            p.write_text('\ufeff{"a": 1}', encoding="utf-8")
            self.assertEqual(mod._read_json(p), {"a": 1})

    def test_quality_pct_and_crosscheck_path_resolver_skip_dirs(self):
        import pathlib
        import tempfile
        from assertboard import crosscheck, quality

        # 1) quality.default_sets skips matching directory
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            fake_arch = root / "docs" / "model-runs" / "breath-led.generated.json"
            fake_arch.mkdir(parents=True)
            sets = quality.default_sets(str(root / "case"), str(root))
            self.assertEqual(list(sets.keys()), ["手写断言集"])

        # 2) quality.render_report._pct guards bool / nan / inf
        for bad_rate in (True, float("nan"), float("inf")):
            md = quality.render_report(
                {
                    "injected": ["d1"],
                    "results": [{"name": "s1", "detection_rate": bad_rate}],
                }
            )
            self.assertIn("0.0%", md)
            self.assertNotIn("100.0%", md)
            self.assertNotIn("nan%", md.lower())
            self.assertNotIn("inf%", md.lower())

        # 3) crosscheck._resolve_case_path skips matching directory
        with tempfile.TemporaryDirectory() as td:
            case_dir = pathlib.Path(td) / "case"
            rel_decoy = "docs/model-runs/breath-led.generated.json"
            (case_dir / rel_decoy).mkdir(parents=True)
            self.assertTrue(os.path.isfile(crosscheck._resolve_case_path(str(case_dir), rel_decoy)))

    def test_cpl_num_and_thermal_via_array_guard_overflow_and_bool(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad, PcbVia
        from assertboard.evidence.production import CplRow

        def _eval_board(board, assertion_dict, *, cpl=None):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            if cpl is not None:
                ctx._cpl = cpl
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_thermal_via_array: half_w_mm overflow (large width + huge pad_margin_mm) -> UNVERIFIABLE
        board_tv1 = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1)},
            pads=[
                PcbPad(
                    designator="U1",
                    pin="EP",
                    net="GND",
                    x_mil=0.0,
                    y_mil=0.0,
                    width_mil=1e308,
                    height_mil=100.0,
                    layer_id=1,
                )
            ],
            vias=[PcbVia(net="GND", x_mil=0.0, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL")],
        )
        r1 = _eval_board(
            board_tv1,
            {
                "id": "TV-OVF1",
                "kind": "pcb_thermal_via_array",
                "params": {"designator": "U1", "thermal_net": "GND", "min_via_count": 1, "pad_margin_mm": 1e308},
            },
        )
        self.assertEqual(r1.verdict, Verdict.UNVERIFIABLE)

        # 2) pcb_thermal_via_array: overflowed pad area (1e200 * 1e200 = inf) fails closed -> UNVERIFIABLE
        board_tv2 = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1)},
            pads=[
                PcbPad(
                    designator="U1",
                    pin="BAD",
                    net="GND",
                    x_mil=5000.0,
                    y_mil=5000.0,
                    width_mil=1e200,
                    height_mil=1e200,
                    layer_id=1,
                ),
                PcbPad(
                    designator="U1",
                    pin="EP",
                    net="GND",
                    x_mil=0.0,
                    y_mil=0.0,
                    width_mil=100.0,
                    height_mil=100.0,
                    layer_id=1,
                ),
            ],
            vias=[PcbVia(net="GND", x_mil=0.0, y_mil=0.0, diameter_mil=20.0, hole_mil=10.0, via_type="NORMAL")],
        )
        r2 = _eval_board(
            board_tv2,
            {
                "id": "TV-OVF2",
                "kind": "pcb_thermal_via_array",
                "params": {"designator": "U1", "thermal_net": "GND", "min_via_count": 1},
            },
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("面积溢出", r2.note)

        # 3) pcb_cpl_match: _num(True) and _num(10**5000) must not PASS or crash
        board_cpl = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=1.0 / 0.0254, y_mil=0.0, angle=0.0, layer_id=1)},
        )
        for label, bad_x in (("bool_mid_x", True), ("huge_int_mid_x", 10**5000)):
            with self.subTest(label=label):
                r_cpl = _eval_board(
                    board_cpl,
                    {"id": "CPL-1", "kind": "pcb_cpl_match", "params": {}},
                    cpl=[
                        CplRow(
                            designator="U1",
                            footprint="QFN",
                            mid_x=bad_x,  # type: ignore[arg-type]
                            mid_y="0",
                            pad_x="",
                            pad_y="",
                            layer="Top",
                            rotation="0",
                        )
                    ],
                )
                self.assertIn(r_cpl.verdict, (Verdict.UNVERIFIABLE, Verdict.FAIL))

    def test_courtyard_rotated_aabb_scales_before_add_and_layer_repr_safe(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbComponent, PcbPad

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # 1) pcb_component_courtyard_clearance: 45-deg pad with 1.5e308 dimensions must NOT overflow hx/hy
        board_cy = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={
                "U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=1),
                "U2": PcbComponent(designator="U2", x_mil=1e308, y_mil=0.0, angle=0.0, layer_id=1),
            },
            pads=[
                PcbPad(designator="U1", pin="1", net="N1", x_mil=0.0, y_mil=0.0, width_mil=1.5e308, height_mil=1.5e308, angle_deg=45.0, layer_id=1),
                PcbPad(designator="U2", pin="1", net="N2", x_mil=1e308, y_mil=0.0, width_mil=100.0, height_mil=100.0, angle_deg=0.0, layer_id=1),
            ],
        )
        r_cy = _eval_board(
            board_cy,
            {"id": "CY-OVF", "kind": "pcb_component_courtyard_clearance", "params": {"min_clearance_mm": 1.0}},
        )
        self.assertEqual(r_cy.verdict, Verdict.FAIL)

        # 2) Huge negative int layer_id (-(10**5000)) in silkscreen pin1 / testpoint / via-in-pad -> UNVERIFIABLE, not ERROR
        huge_lid = -(10**5000)
        board_huge = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            components={"U1": PcbComponent(designator="U1", x_mil=0.0, y_mil=0.0, angle=0.0, layer_id=huge_lid)},  # type: ignore[arg-type]
            pads=[PcbPad(designator="TP1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=huge_lid)],  # type: ignore[arg-type]
        )
        for ad in (
            {"id": "SP-HUGE", "kind": "pcb_silkscreen_pin1_marker", "params": {"designators": ["U1"]}},
            {"id": "TP-HUGE", "kind": "pcb_testpoint_coverage", "params": {"required_nets": ["SIG"], "required_side": "TOP"}},
            {"id": "VIP-HUGE", "kind": "pcb_via_in_pad_check", "params": {}},
        ):
            with self.subTest(kind=ad["kind"]):
                res = _eval_board(board_huge, ad)
                self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)

    def test_extract_stackup_profile_guards_layer_id_repr_and_overflow(self):
        from assertboard.evaluators import _extract_stackup_profile
        from assertboard.evidence.runtime import RuntimeEvidence

        def _make_ev(layers, copper_count=None):
            board_rt = {"ready": True, "stackup": {"unit": "mm", "layers": layers}}
            if copper_count is not None:
                board_rt["copperLayerCount"] = copper_count
            return RuntimeEvidence(available=True, pcb={"pcbs": [board_rt]})

        # 1) Zero copper layerId rejected
        prof, err = _extract_stackup_profile(
            _make_ev([{"layerId": 0, "kind": "copper", "zIndex": 0, "thickness": 0.035}])
        )
        self.assertEqual(prof, [])
        self.assertIn("正整数", err)

        # 2) Huge negative int copper layerId rejected without ValueError
        prof_huge_id, err_huge_id = _extract_stackup_profile(
            _make_ev([{"layerId": -(10**5000), "kind": "copper", "zIndex": 0, "thickness": 0.035}])
        )
        self.assertEqual(prof_huge_id, [])
        self.assertIn("正整数", err_huge_id)

        # 3) Huge int copperLayerCount must not raise ValueError
        prof2, err2 = _extract_stackup_profile(
            _make_ev(
                [{"layerId": 1, "kind": "copper", "zIndex": 0, "thickness": 0.035}],
                copper_count=-(10**5000),
            )
        )
        self.assertEqual(prof2, [])
        self.assertIn("copperLayerCount", err2)

        # 4) Cumulative thickness overflow rejected cleanly
        prof3, err3 = _extract_stackup_profile(
            _make_ev(
                [
                    {"layerId": 1, "kind": "copper", "zIndex": 0, "thickness": 1.2e308},
                    {"layerId": 2, "kind": "copper", "zIndex": 1, "thickness": 1.2e308},
                ]
            )
        )
        self.assertEqual(prof3, [])
        self.assertIn("溢出", err3)

    def test_acid_trap_normalizes_large_vectors_and_sanitizes_huge_layer_id(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        ad = {
            "id": "ACID-NORM",
            "kind": "pcb_acid_trap_acute_angle",
            "params": {"min_angle_deg": 85.0},
        }
        # Sub-case A: ~1e200-mil tracks would overflow unscaled n1*n2 and dot
        board_large = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="SIG", layer_id=1, width_mil=10.0, x1=0.0, y1=0.0, x2=1e200, y2=0.0, record_id="T1"),
                PcbTrack(net="SIG", layer_id=1, width_mil=10.0, x1=0.0, y1=0.0, x2=1e200, y2=1e200, record_id="T2"),
            ],
        )
        res_large = _eval_board(board_large, ad)
        self.assertEqual(res_large.verdict, Verdict.FAIL)
        self.assertTrue(res_large.violations)
        self.assertEqual(res_large.violations[0].actual, "45.00°")

        # Sub-case B: huge positive int layer_id must not trigger 4300-digit ValueError
        huge_lid = 10**5000
        board_huge_lid = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={huge_lid},  # type: ignore[arg-type]
            tracks=[
                PcbTrack(net="SIG", layer_id=huge_lid, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="T1"),  # type: ignore[arg-type]
                PcbTrack(net="SIG", layer_id=huge_lid, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=100.0, record_id="T2"),  # type: ignore[arg-type]
            ],
        )
        res_huge_lid = _eval_board(board_huge_lid, ad)
        self.assertEqual(res_huge_lid.verdict, Verdict.FAIL)
        self.assertTrue(res_huge_lid.violations)

    def test_track_width_and_net_layers_reject_bool_layer_id_and_guard_coords(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # Sub-case A: pcb_track_width must NOT treat bool True as copper layer 1
        board_tw_bool = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="SIG", layer_id=True, width_mil=20.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="T1"),  # type: ignore[arg-type]
            ],
        )
        r_tw_bool = _eval_board(
            board_tw_bool,
            {"id": "TW-BOOL", "kind": "pcb_track_width", "params": {"min_width_mm": 0.2, "layer_ids": [1]}},
        )
        self.assertEqual(r_tw_bool.verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: pcb_track_width emits "" instead of "nan"/"inf" on non-finite coordinates
        board_tw_nan = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(
                    net="SIG",
                    layer_id=1,
                    width_mil=4.0,
                    x1=float("nan"),
                    y1=float("inf"),
                    x2=100.0,
                    y2=0.0,
                    record_id="T2",
                ),
            ],
        )
        r_tw_nan = _eval_board(
            board_tw_nan,
            {"id": "TW-NAN", "kind": "pcb_track_width", "params": {"min_width_mm": 0.5}},
        )
        self.assertEqual(r_tw_nan.verdict, Verdict.FAIL)
        self.assertTrue(r_tw_nan.violations)
        self.assertEqual(r_tw_nan.violations[0].pcb_x_mm, "")
        self.assertEqual(r_tw_nan.violations[0].pcb_y_mm, "")

        # Sub-case C: pcb_net_track_layers must reject bool True layer_id on tracks and modeled arcs
        board_nl_bool = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="T3"),  # type: ignore[arg-type]
            ],
            arcs=[
                PcbArc(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=50.0, y2=50.0, angle_deg=90.0, record_id="A1"),  # type: ignore[arg-type]
            ],
        )
        r_nl_bool = _eval_board(
            board_nl_bool,
            {"id": "NL-BOOL", "kind": "pcb_net_track_layers", "params": {"net": "SIG", "allowed_layer_ids": [1]}},
        )
        self.assertEqual(r_nl_bool.verdict, Verdict.UNVERIFIABLE)

    def test_track_pair_clearance_rejects_bool_layer_id_on_tracks_and_arcs(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # Sub-case A: bool True on net A must NOT be treated as copper layer 1
        board_a = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="A", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TA"),  # type: ignore[arg-type]
                PcbTrack(net="B", layer_id=1, width_mil=10.0, x1=0.0, y1=200.0, x2=100.0, y2=200.0, record_id="TB"),
            ],
        )
        res_a = _eval_board(
            board_a,
            {"id": "CLR-BOOL-A", "kind": "pcb_track_pair_clearance", "params": {"nets": ["A", "B"], "min_clearance_mm": 0.2, "layer_ids": [1]}},
        )
        self.assertEqual(res_a.verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: valid passing pair on layer 2 + corrupt bool layer track must NOT be silently dropped
        board_b = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="A", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TA2"),
                PcbTrack(net="B", layer_id=2, width_mil=10.0, x1=0.0, y1=200.0, x2=100.0, y2=200.0, record_id="TB2"),
                PcbTrack(net="A", layer_id=True, width_mil=10.0, x1=0.0, y1=50.0, x2=100.0, y2=50.0, record_id="TABOOL"),  # type: ignore[arg-type]
            ],
        )
        res_b = _eval_board(
            board_b,
            {"id": "CLR-BOOL-B", "kind": "pcb_track_pair_clearance", "params": {"nets": ["A", "B"], "min_clearance_mm": 0.2, "layer_ids": [2]}},
        )
        self.assertEqual(res_b.verdict, Verdict.UNVERIFIABLE)

        # Sub-case C: valid passing pair on layer 2 + corrupt bool layer modeled arc must NOT be silently dropped
        board_c = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="A", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TA2"),
                PcbTrack(net="B", layer_id=2, width_mil=10.0, x1=0.0, y1=200.0, x2=100.0, y2=200.0, record_id="TB2"),
            ],
            arcs=[
                PcbArc(net="A", layer_id=True, width_mil=10.0, x1=0.0, y1=50.0, x2=50.0, y2=100.0, angle_deg=90.0, record_id="AABOOL"),  # type: ignore[arg-type]
            ],
        )
        res_c = _eval_board(
            board_c,
            {"id": "CLR-BOOL-C", "kind": "pcb_track_pair_clearance", "params": {"nets": ["A", "B"], "min_clearance_mm": 0.2, "layer_ids": [2]}},
        )
        self.assertEqual(res_c.verdict, Verdict.UNVERIFIABLE)

    def test_via_track_clearance_and_parallel_3w_reject_bool_layer_id(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbTrack, PcbVia

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        vt_ad = {
            "id": "VT-BOOL",
            "kind": "pcb_via_track_clearance",
            "params": {"via_net": "V1", "track_net": "T1", "min_clearance_mm": 0.2, "layer_ids": [2]},
        }
        # Sub-case A: via + track on layer 2 (passing) + corrupt bool layer track -> UNVERIFIABLE
        board_vt_tr = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            vias=[PcbVia(net="V1", x_mil=0.0, y_mil=200.0, diameter_mil=20.0, hole_mil=10.0, record_id="VIA1")],
            tracks=[
                PcbTrack(net="T1", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TR2"),
                PcbTrack(net="T1", layer_id=True, width_mil=10.0, x1=0.0, y1=50.0, x2=100.0, y2=50.0, record_id="TRB"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_vt_tr, vt_ad).verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: via + track on layer 2 (passing) + corrupt bool layer modeled arc -> UNVERIFIABLE
        board_vt_arc = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            vias=[PcbVia(net="V1", x_mil=0.0, y_mil=200.0, diameter_mil=20.0, hole_mil=10.0, record_id="VIA1")],
            tracks=[
                PcbTrack(net="T1", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TR2"),
            ],
            arcs=[
                PcbArc(net="T1", layer_id=True, width_mil=10.0, x1=0.0, y1=50.0, x2=50.0, y2=100.0, angle_deg=90.0, record_id="ARB"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_vt_arc, vt_ad).verdict, Verdict.UNVERIFIABLE)

        # Sub-case C: parallel 3W passing on layer 2 + corrupt bool layer track / modeled arc -> UNVERIFIABLE
        p3w_ad = {
            "id": "P3W-BOOL",
            "kind": "pcb_parallel_crosstalk_3w",
            "params": {"nets": ["A", "B"], "min_parallel_run_mm": 1.0, "layer_ids": [2]},
        }
        board_p3w_tr = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="A", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="TA"),
                PcbTrack(net="B", layer_id=2, width_mil=10.0, x1=0.0, y1=100.0, x2=200.0, y2=100.0, record_id="TB"),
                PcbTrack(net="A", layer_id=True, width_mil=10.0, x1=0.0, y1=10.0, x2=200.0, y2=10.0, record_id="TAB"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_p3w_tr, p3w_ad).verdict, Verdict.UNVERIFIABLE)

        board_p3w_arc = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            tracks=[
                PcbTrack(net="A", layer_id=2, width_mil=10.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="TA"),
                PcbTrack(net="B", layer_id=2, width_mil=10.0, x1=0.0, y1=100.0, x2=200.0, y2=100.0, record_id="TB"),
            ],
            arcs=[
                PcbArc(net="A", layer_id=True, width_mil=10.0, x1=0.0, y1=10.0, x2=50.0, y2=60.0, angle_deg=90.0, record_id="AAB"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_p3w_arc, p3w_ad).verdict, Verdict.UNVERIFIABLE)

    def test_copper_edge_clearance_and_net_length_reject_bool_and_bad_layer_id(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        outline = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (0.0, 1000.0)]
        edge_ad = {
            "id": "EDGE-BOOL",
            "kind": "pcb_copper_edge_clearance",
            "params": {"min_clearance_mm": 0.2, "layer_ids": [2]},
        }
        good_tr = PcbTrack(net="SIG", layer_id=2, width_mil=10.0, x1=200.0, y1=200.0, x2=800.0, y2=200.0, record_id="TG")

        for label, extra in (
            ("pad", {"pads": [PcbPad(designator="U1", pin="1", net="SIG", x_mil=500.0, y_mil=500.0, width_mil=20.0, height_mil=20.0, layer_id=True)]}),  # type: ignore[arg-type]
            ("track", {"tracks": [good_tr, PcbTrack(net="SIG", layer_id=True, width_mil=10.0, x1=300.0, y1=300.0, x2=700.0, y2=300.0, record_id="TB")]}),  # type: ignore[arg-type]
            ("arc", {"arcs": [PcbArc(net="SIG", layer_id=True, width_mil=10.0, x1=300.0, y1=300.0, x2=400.0, y2=400.0, angle_deg=90.0, record_id="AB")]}),  # type: ignore[arg-type]
        ):
            with self.subTest(edge_item=label):
                kwargs = {"path": "mem.epcb2", "copper_layer_ids": {1, 2}, "outline_points": outline, "tracks": [good_tr]}
                kwargs.update(extra)
                self.assertEqual(_eval_board(PcbBoard(**kwargs), edge_ad).verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: pcb_net_length_window rejects bad string layer_id (no TypeError in sorted) and bool True
        len_ad = {"id": "LEN-BAD", "kind": "pcb_net_length_window", "params": {"net": "SIG", "range_mm": [1.0, 10.0]}}
        board_str = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="SIG", layer_id=1, width_mil=10.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="T1"),
                PcbTrack(net="SIG", layer_id="bad", width_mil=10.0, x1=0.0, y1=50.0, x2=100.0, y2=50.0, record_id="T2"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_str, len_ad).verdict, Verdict.UNVERIFIABLE)

        len_ad_l1 = {"id": "LEN-BOOL", "kind": "pcb_net_length_window", "params": {"net": "SIG", "range_mm": [1.0, 10.0], "layer_ids": [1]}}
        board_bool = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="TB"),  # type: ignore[arg-type]
            ],
        )
        self.assertEqual(_eval_board(board_bool, len_ad_l1).verdict, Verdict.UNVERIFIABLE)

    def test_diff_pair_length_match_rejects_bool_and_bad_layer_id(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # Sub-case A: bool True on DP must NOT match layer_ids=[1]
        board_a = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="DP", layer_id=True, width_mil=5.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="TP"),  # type: ignore[arg-type]
                PcbTrack(net="DN", layer_id=1, width_mil=5.0, x1=0.0, y1=20.0, x2=200.0, y2=20.0, record_id="TN"),
            ],
        )
        res_a = _eval_board(
            board_a,
            {"id": "DP-BOOL-A", "kind": "pcb_diff_pair_length_match", "params": {"positive_net": "DP", "negative_net": "DN", "max_skew_mm": 0.5, "layer_ids": [1]}},
        )
        self.assertEqual(res_a.verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: without layer_ids, passing tracks on layer 1 + modeled arc with bool True -> UNVERIFIABLE
        board_b = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            tracks=[
                PcbTrack(net="DP", layer_id=1, width_mil=5.0, x1=0.0, y1=0.0, x2=200.0, y2=0.0, record_id="TP"),
                PcbTrack(net="DN", layer_id=1, width_mil=5.0, x1=0.0, y1=20.0, x2=200.0, y2=20.0, record_id="TN"),
            ],
            arcs=[
                PcbArc(net="DP", layer_id=True, width_mil=5.0, x1=200.0, y1=0.0, x2=210.0, y2=10.0, angle_deg=90.0, record_id="AP"),  # type: ignore[arg-type]
            ],
        )
        res_b = _eval_board(
            board_b,
            {"id": "DP-BOOL-B", "kind": "pcb_diff_pair_length_match", "params": {"positive_net": "DP", "negative_net": "DN", "max_skew_mm": 0.5}},
        )
        self.assertEqual(res_b.verdict, Verdict.UNVERIFIABLE)

    def test_reference_plane_gap_and_track_pad_clearance_reject_bool_layer_id(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.pcb import PcbBoard, PcbPad, PcbPour, PcbTrack

        def _eval_board(board, assertion_dict):
            ctx = Context(case_dir=".", netlist_path="", export_dir=".", pcb_path="mem.epcb2")
            ctx._pcb = board
            ctx._pcb_loaded = True
            return evaluate(Assertion.from_dict(assertion_dict), ctx)

        # POURED coordinates are in 0.1 mil -> cover (0..200, -50..50) mil
        filled = [{"fill": True, "path": [[0.0, -5.0, "L", 20.0, -5.0, "L", 20.0, 5.0, "L", 0.0, 5.0]]}]

        # Sub-case A1: pcb_reference_plane_gap track with bool True must NOT match signal_layer_id=1
        board_rpg_tr = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            pours=[PcbPour(net="GND", layer_id=2, record_id="P1", has_fill_record=True)],
            filled_pours={"P1": filled},
            tracks=[PcbTrack(net="SIG", layer_id=True, width_mil=5.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TB")],  # type: ignore[arg-type]
        )
        rpg_ad = {
            "id": "RPG-BOOL-TR",
            "kind": "pcb_reference_plane_gap",
            "params": {"signal_net": "SIG", "reference_net": "GND", "signal_layer_id": 1, "reference_layer_id": 2, "max_gap_mm": 1.0},
        }
        self.assertEqual(_eval_board(board_rpg_tr, rpg_ad).verdict, Verdict.UNVERIFIABLE)

        # Sub-case A2: pcb_reference_plane_gap pour with bool True must NOT satisfy reference_layer_id=1
        board_rpg_pour = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1, 2},
            pours=[PcbPour(net="GND", layer_id=True, record_id="P1", has_fill_record=True)],  # type: ignore[arg-type]
            filled_pours={"P1": filled},
            tracks=[PcbTrack(net="SIG", layer_id=2, width_mil=5.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="T2")],
        )
        rpg_ad2 = {
            "id": "RPG-BOOL-POUR",
            "kind": "pcb_reference_plane_gap",
            "params": {"signal_net": "SIG", "reference_net": "GND", "signal_layer_id": 2, "reference_layer_id": 1, "max_gap_mm": 1.0},
        }
        self.assertEqual(_eval_board(board_rpg_pour, rpg_ad2).verdict, Verdict.UNVERIFIABLE)

        # Sub-case B: pcb_track_pad_clearance must NOT treat track layer_id=True as layer 1
        board_tp = PcbBoard(
            path="mem.epcb2",
            copper_layer_ids={1},
            pads=[PcbPad(designator="U1", pin="1", net="A", x_mil=0.0, y_mil=200.0, width_mil=20.0, height_mil=20.0, layer_id=1)],
            tracks=[PcbTrack(net="B", layer_id=True, width_mil=5.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TB")],  # type: ignore[arg-type]
        )
        tp_ad = {
            "id": "TP-BOOL",
            "kind": "pcb_track_pad_clearance",
            "params": {"min_clearance_mm": 0.2, "layer_ids": [1]},
        }
        self.assertEqual(_eval_board(board_tp, tp_ad).verdict, Verdict.UNVERIFIABLE)

    def test_connectivity_rejects_bool_layer_id_on_tracks_arcs_and_pours(self):
        from assertboard.evidence.connectivity import analyze_net
        from assertboard.evidence.pcb import PcbArc, PcbBoard, PcbPad, PcbPour, PcbTrack

        pads = [
            PcbPad(designator="U1", pin="1", net="SIG", x_mil=0.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
            PcbPad(designator="U2", pin="1", net="SIG", x_mil=100.0, y_mil=0.0, width_mil=20.0, height_mil=20.0, layer_id=1),
        ]
        filled = [{"fill": True, "path": [[-2.0, -2.0, "L", 12.0, -2.0, "L", 12.0, 2.0, "L", -2.0, 2.0]]}]
        cases = (
            ("track", PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1},
                pads=pads,
                tracks=[PcbTrack(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, record_id="TB")],  # type: ignore[arg-type]
            )),
            ("arc", PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1},
                pads=pads,
                arcs=[PcbArc(net="SIG", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0, record_id="AB")],  # type: ignore[arg-type]
            )),
            ("pour", PcbBoard(
                path="mem.epcb2",
                copper_layer_ids={1},
                pads=pads,
                pours=[PcbPour(net="SIG", layer_id=True, record_id="PB", has_fill_record=True)],  # type: ignore[arg-type]
                filled_pours={"PB": filled},
            )),
        )
        for label, board in cases:
            with self.subTest(elem=label):
                res = analyze_net(board, "SIG")
                self.assertFalse(res.fully_connected)
                self.assertEqual(len(res.groups), 2)
                self.assertTrue(res.uncertain)
                self.assertTrue(res.needs_manual_check)

    def test_pcb_geometry_properties_and_sample_arc_reject_bool_values(self):
        import math

        from assertboard.evidence.connectivity import sample_arc_segments
        from assertboard.evidence.pcb import PcbArc, PcbComponent, PcbPad, PcbTrack

        comp = PcbComponent(designator="U1", x_mil=True, y_mil=False, angle=0.0, layer_id=1)  # type: ignore[arg-type]
        self.assertTrue(math.isnan(comp.x_mm))
        self.assertTrue(math.isnan(comp.y_mm))

        pad = PcbPad(designator="U1", pin="1", net="N", x_mil=0.0, y_mil=0.0, width_mil=True, height_mil=10.0, layer_id=1)  # type: ignore[arg-type]
        self.assertTrue(math.isnan(pad.radius_mil))

        tr = PcbTrack(net="N", layer_id=1, width_mil=10.0, x1=False, y1=0.0, x2=True, y2=0.0)  # type: ignore[arg-type]
        self.assertTrue(math.isnan(tr.length_mil))

        arc_len = PcbArc(net="N", layer_id=1, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=True)  # type: ignore[arg-type]
        self.assertTrue(math.isnan(arc_len.length_mil))

        arc_mid = PcbArc(net="N", layer_id=1, width_mil=10.0, x1=True, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)  # type: ignore[arg-type]
        self.assertTrue(all(math.isnan(v) for v in arc_mid.midpoint_mil))

        arc_bool_layer = PcbArc(net="N", layer_id=True, width_mil=10.0, x1=0.0, y1=0.0, x2=100.0, y2=0.0, angle_deg=90.0)  # type: ignore[arg-type]
        self.assertEqual(sample_arc_segments(arc_bool_layer), [])

    def test_production_board_size_and_nets_routed_reject_bad_params(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.runtime import RuntimeEvidence

        ev = RuntimeEvidence(
            available=True,
            source="archived",
            cli_version="test",
            production={
                "board": {
                    "pcbInfoText": "板子尺寸: 1000mil x 1000mil\n网络: 总计 10, 未布线 0"
                }
            },
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", runtime_evidence=ev)

        for params in (
            {"width_mm": float("nan"), "height_mm": 25.4},
            {"width_mm": 25.4, "height_mm": 25.4, "tolerance_mm": float("nan")},
            {"width_mm": 25.4, "height_mm": 25.4, "tolerance_mm": float("inf")},
            {"width_mm": True, "height_mm": 25.4},
            {"width_mm": 25.4, "height_mm": 25.4, "tolerance_mm": -0.1},
        ):
            with self.subTest(board_size_params=params):
                res = evaluate(Assertion.from_dict({"id": "BS-BAD", "kind": "runtime_board_size", "params": params}), ctx)
                self.assertEqual(res.verdict, Verdict.ERROR)

        for params in (
            {"max_unrouted": True},
            {"max_unrouted": 1.5},
            {"max_unrouted": -1},
            {"expected_nets": True},
            {"expected_nets": 0},
        ):
            with self.subTest(nets_routed_params=params):
                res = evaluate(Assertion.from_dict({"id": "NR-BAD", "kind": "nets_all_routed", "params": params}), ctx)
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_production_netlist_files_and_bom_reject_bad_int_params(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.runtime import RuntimeEvidence

        ev = RuntimeEvidence(
            available=True,
            source="archived",
            cli_version="test",
            production={
                "diff": {"onlyInSchematic": [], "onlyInPcb": [], "pinDiffs": [], "pinDiffCount": 0},
                "files": {"gerber": {"size": 100}, "pcbBom": {"quantitySum": 10}},
                "pcb": {"summary": {"components": 10}},
            },
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", runtime_evidence=ev)

        for bad in (True, 1.5, -1, "bad"):
            with self.subTest(kind="netlist_source_consistency", max_pin_diffs=bad):
                res = evaluate(
                    Assertion.from_dict({"id": "NL-BAD", "kind": "netlist_source_consistency", "params": {"max_pin_diffs": bad}}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)
            with self.subTest(kind="manufacture_files_nonempty", min_bytes=bad):
                res = evaluate(
                    Assertion.from_dict({"id": "MF-BAD", "kind": "manufacture_files_nonempty", "params": {"required": ["gerber"], "min_bytes": bad}}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)
            with self.subTest(kind="bom_quantity_matches_components", tolerance=bad):
                res = evaluate(
                    Assertion.from_dict({"id": "BM-BAD", "kind": "bom_quantity_matches_components", "params": {"tolerance": bad}}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_led_matrix_connectivity_rejects_bad_params_and_missing_capture_group(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.runtime import RuntimeEvidence

        ev = RuntimeEvidence(
            available=True,
            source="archived",
            cli_version="test",
            production={"sch": {"table": {"LED1": {"pins": {"1": "ROW1", "2": "COL1"}}}}},
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", runtime_evidence=ev)
        base = {
            "prefix": "LED",
            "count": 1,
            "pins_per_led": 2,
            "rows": 1,
            "cols": 1,
            "row_net_regex": r"ROW(\d+)",
            "col_net_regex": r"COL(\d+)",
        }
        bad_overrides = [
            {"prefix": None},
            {"prefix": ""},
            {"count": True},
            {"rows": 0},
            {"cols": 1.5},
            {"pins_per_led": False},
            {"row_net_regex": r"ROW\d+"},
            {"col_net_regex": r"COL\d+"},
        ]
        for ov in bad_overrides:
            params = dict(base)
            params.update(ov)
            with self.subTest(override=ov):
                res = evaluate(
                    Assertion.from_dict({"id": "LED-BAD", "kind": "led_matrix_connectivity", "params": params}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_key_part_present_and_lcsc_coverage_reject_malformed_params(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.runtime import RuntimeEvidence

        ev = RuntimeEvidence(
            available=True,
            source="archived",
            cli_version="test",
            production={
                "sch": {
                    "table": {"U1": {"mpn": "X"}},
                    "summary": {"components": 1, "missingLcsc": [], "uniqueLcsc": ["C1"]},
                }
            },
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", runtime_evidence=ev)

        for bad_parts in ("U1", [{"designator": ""}], ["U1"], []):
            with self.subTest(kind="key_part_present", parts=bad_parts):
                res = evaluate(
                    Assertion.from_dict({"id": "KP-BAD", "kind": "key_part_present", "params": {"parts": bad_parts}}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

        for bad_params in (
            {"side": "other"},
            {"require_all": "false"},
            {"require_in_library": "false"},
            {"ignore_designators": "U6"},
            {"ignore_designators": [123]},
        ):
            with self.subTest(kind="lcsc_coverage", params=bad_params):
                res = evaluate(
                    Assertion.from_dict({"id": "LC-BAD", "kind": "lcsc_coverage", "params": bad_params}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_production_component_count_netlist_files_bom_reject_bad_str_and_list_params(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate
        from assertboard.evidence.runtime import RuntimeEvidence

        ev = RuntimeEvidence(
            available=True,
            source="archived",
            cli_version="test",
            production={
                "sch": {"summary": {"components": 10}},
                "pcb": {"summary": {"components": 10}},
                "diff": {"onlyInSchematic": [], "onlyInPcb": [], "pinDiffs": [], "pinDiffCount": 0},
                "files": {"gerber": {"size": 100}, "pcbBom": {"quantitySum": 10}},
            },
        )
        ctx = Context(case_dir=".", netlist_path="", export_dir=".", runtime_evidence=ev)

        cases = (
            ("runtime_component_count", {"side": "other", "count": 10}),
            ("runtime_component_count", {"side": "pcb", "count": -1}),
            ("runtime_component_count", {"side": "pcb", "count": 10, "tolerance": -1}),
            ("netlist_source_consistency", {"allow_pcb_only": "U6"}),
            ("netlist_source_consistency", {"allow_schematic_only": [123]}),
            ("manufacture_files_nonempty", {"required": "gerber"}),
            ("manufacture_files_nonempty", {"required": [""]}),
            ("manufacture_files_nonempty", {"required": [123]}),
            ("bom_quantity_matches_components", {"bom": "otherBom"}),
            ("bom_quantity_matches_components", {"side": "other"}),
        )
        for kind, params in cases:
            with self.subTest(kind=kind, params=params):
                res = evaluate(
                    Assertion.from_dict({"id": "PR-BAD", "kind": kind, "params": params}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_evaluators_reject_string_false_bool_flags_and_str_nets(self):
        from assertboard.assertion import Assertion, Verdict
        from assertboard.evaluators import Context, evaluate

        ctx = Context(case_dir=".", netlist_path="", export_dir=".")
        cases = (
            ("pin_floating", {"expected": [], "allow_extra": "false"}),
            ("bom_footprint_match", {"allow_uncomparable": "false"}),
            ("pcb_component_footprint", {"designator": "R1", "footprint": "0603", "require_library_match": "false"}),
            ("topology_isolated", {"allow_same_net": "false"}),
            ("pcb_net_routed", {"include_filled_pours": "false"}),
            ("pcb_net_routed", {"nets": "GND"}),
        )
        for kind, params in cases:
            with self.subTest(kind=kind, params=params):
                res = evaluate(
                    Assertion.from_dict({"id": "BOOL-BAD", "kind": kind, "params": params}),
                    ctx,
                )
                self.assertEqual(res.verdict, Verdict.ERROR)

    def test_topology_rejects_huge_budget_and_float_hops(self):
        from assertboard.evidence.topology import Topology, find_path, reachable

        topo = Topology()
        for bad_budget in (10**400, 10**5000):
            with self.subTest(budget="huge_int", bits=bad_budget.bit_length()):
                with self.assertRaises(ValueError):
                    find_path(topo, "A", "B", ["R"], budget=bad_budget)
        for bad_hops in (1.9, 2.0, True, None, b"2"):
            with self.subTest(hops=repr(bad_hops)):
                with self.assertRaises(ValueError):
                    find_path(topo, "A", "B", ["R"], min_hops=bad_hops)
                with self.assertRaises(ValueError):
                    find_path(topo, "A", "B", ["R"], max_hops=bad_hops)
                with self.assertRaises(ValueError):
                    reachable(topo, "A", ["R"], max_hops=bad_hops)
        # 整数与整数字符串跳数仍保持可用。
        self.assertFalse(find_path(topo, "A", "B", ["R"], min_hops="1", max_hops=2).found)
        self.assertEqual(reachable(topo, "A", ["R"], max_hops="2"), {"A"})

    def test_nominal_si_normalizes_uppercase_ohms(self):
        from decimal import Decimal
        from assertboard.evidence.nominal import nominal_si

        for raw, expected in (
            ("10OHMS", "10"),
            ("10kOHMS", "10000"),
            ("10KOHMS", "10000"),
            ("4R7OHMS", "4.7"),
            ("100mOhMS", "0.1"),
            ("10ohms", "10"),
            ("10Ohms", "10"),
            ("10kOHM", "10000"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(nominal_si(raw, "ohm"), Decimal(expected))
        # 量纲不兼容与无效单位仍返回 None。
        self.assertIsNone(nominal_si("10OHMS", "F"))
        self.assertIsNone(nominal_si("10OHMS", "H"))

    def test_runtime_run_rejects_huge_int_timeout(self):
        from assertboard.evidence.runtime import _run

        for bad in (10**400, 10**5000, -10**400, float("nan"), float("inf"), 0, -1, True, "10", None):
            with self.subTest(timeout=type(bad).__name__):
                payload, err = _run(["python", "--version"], timeout=bad)  # type: ignore[arg-type]
                self.assertIsNone(payload)
                self.assertIn("timeout", err)

    def test_gerber_has_layer_and_check_file_magic_boundaries(self):
        from assertboard.evidence.production import GerberInfo, check_file_magic

        info = GerberInfo("a.zip", 10, True, ["Gerber_TopLayer.GTL"], {"Gerber_TopLayer.GTL": 10})
        self.assertTrue(info.has_layer(".gtl"))
        self.assertTrue(info.has_layer("  .GTL  "))
        for bad_ext in ("", "   ", None, 123):
            with self.subTest(ext=repr(bad_ext)):
                self.assertFalse(info.has_layer(bad_ext))  # type: ignore[arg-type]
        for bad_path in ("", "   ", None, 123, b"a.zip"):
            with self.subTest(path=repr(bad_path)):
                with self.assertRaises(ValueError):
                    check_file_magic(bad_path)  # type: ignore[arg-type]

    def test_doctor_probe_cases_handles_broken_pathlike(self):
        from assertboard.doctor import _probe_cases

        class _BadReturn:
            def __fspath__(self):
                return 123

        class _Raising:
            def __fspath__(self):
                raise TypeError("broken")

        for bad in (_BadReturn(), _Raising(), "bad\x00path", "", "   ", None):
            with self.subTest(bad=repr(bad)):
                self.assertEqual(_probe_cases(bad), [])  # type: ignore[arg-type]

    def test_pcb_designator_value_visible_rejects_string_false(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.evidence.pcb import load_pcb

        def _rec(head: dict, body: dict) -> str:
            return f"{json.dumps(head)}||{json.dumps(body)}|"

        lines = [
            _rec({"type": "DOCHEAD"}, {"docType": "PCB", "uuid": "pcb-vis"}),
            _rec({"type": "LAYER", "id": "l1"}, {"id": 1, "name": "TopLayer", "type": "TOP", "isEnable": True}),
            _rec({"type": "LAYER", "id": "l3"}, {"id": 3, "name": "TopSilk", "type": "SILK", "isEnable": True}),
            _rec({"type": "COMPONENT", "id": "c1"}, {"x": 100, "y": 100, "layerId": 1}),
            _rec({"type": "COMPONENT", "id": "c2"}, {"x": 200, "y": 100, "layerId": 1}),
            _rec({"type": "COMPONENT", "id": "c3"}, {"x": 300, "y": 100, "layerId": 1}),
            _rec({"type": "COMPONENT", "id": "c4"}, {"x": 400, "y": 100, "layerId": 1}),
            _rec({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "R1", "layerId": 3, "x": 100, "y": 100, "valueVisible": "false"}),
            _rec({"type": "ATTR", "id": "a2"}, {"parentId": "c2", "key": "Designator", "value": "R2", "layerId": 3, "x": 200, "y": 100, "valueVisible": "0"}),
            _rec({"type": "ATTR", "id": "a3"}, {"parentId": "c3", "key": "Designator", "value": "R3", "layerId": 3, "x": 300, "y": 100, "valueVisible": "true"}),
            _rec({"type": "ATTR", "id": "a4"}, {"parentId": "c4", "key": "Designator", "value": "R4", "layerId": 3, "x": 400, "y": 100}),
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "vis.epcb2"
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            board = load_pcb(str(p))
        self.assertFalse(board.components["R1"].designator_visible)
        self.assertFalse(board.components["R2"].designator_visible)
        self.assertTrue(board.components["R3"].designator_visible)
        self.assertTrue(board.components["R4"].designator_visible)
        silk_texts = {m.text for m in board.silk_marks if m.is_designator}
        self.assertEqual(silk_texts, {"R3", "R4"})

    def test_schematic_is_mirror_rejects_string_false(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.evidence.schematic import parse_schematic

        def _rec(head: dict, body: dict) -> str:
            return f"{json.dumps(head)}||{json.dumps(body)}|"

        lines = [
            _rec({"type": "DOCHEAD"}, {"docType": "SCH_PAGE", "name": "P1"}),
            _rec({"type": "COMPONENT", "id": "c1"}, {"x": 100, "y": 100, "isMirror": "false"}),
            _rec({"type": "COMPONENT", "id": "c2"}, {"x": 200, "y": 100, "isMirror": "0"}),
            _rec({"type": "COMPONENT", "id": "c3"}, {"x": 300, "y": 100, "isMirror": "true"}),
            _rec({"type": "COMPONENT", "id": "c4"}, {"x": 400, "y": 100}),
            _rec({"type": "ATTR", "id": "a1"}, {"parentId": "c1", "key": "Designator", "value": "U1"}),
            _rec({"type": "ATTR", "id": "a2"}, {"parentId": "c2", "key": "Designator", "value": "U2"}),
            _rec({"type": "ATTR", "id": "a3"}, {"parentId": "c3", "key": "Designator", "value": "U3"}),
            _rec({"type": "ATTR", "id": "a4"}, {"parentId": "c4", "key": "Designator", "value": "U4"}),
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "P1.esch2"
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            sch = parse_schematic(str(p))
        self.assertFalse(sch.by_designator("U1").mirror)
        self.assertFalse(sch.by_designator("U2").mirror)
        self.assertTrue(sch.by_designator("U3").mirror)
        self.assertFalse(sch.by_designator("U4").mirror)

    def test_run_doctor_handles_broken_pathlike_and_nul_root(self):
        from assertboard.doctor import run_doctor

        class _BadReturn:
            def __fspath__(self):
                return 123

        class _Raising:
            def __fspath__(self):
                raise TypeError("broken")

        for bad in (_BadReturn(), _Raising(), "bad\x00path"):
            with self.subTest(bad=repr(bad)):
                report = run_doctor(check_eda=False, cases_root=bad)  # type: ignore[arg-type]
                self.assertFalse(report["ok"])
                self.assertFalse(report["cases"]["root_ok"])
                self.assertEqual(report["cases"]["items"], [])

    def test_generate_assertions_rejects_broken_pathlike_and_bytes_case_dir(self):
        from assertboard.evidence.netlist import parse_netlist
        from assertboard.llm.generate import GenerationError, generate_assertions

        class _BadReturn:
            def __fspath__(self):
                return 123

        class _Raising:
            def __fspath__(self):
                raise TypeError("broken")

        class _BytesPath:
            def __fspath__(self):
                return b"cases/demo"

        nl = parse_netlist({"components": {}})
        for bad in (_BadReturn(), _Raising(), _BytesPath(), "", "   ", 123):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(GenerationError):
                    generate_assertions(
                        "demo",
                        nl,
                        case_name="demo",
                        case_dir=bad,  # type: ignore[arg-type]
                    )

    def test_doctor_probe_lceda_cli_parses_string_false_flags(self):
        import json
        from types import SimpleNamespace
        from unittest import mock
        from assertboard.doctor import _probe_lceda_cli

        fake_out = json.dumps({
            "ok": True,
            "value": {
                "connected": "false",
                "versionMatch": "0",
                "halfOfflineMode": "false",
                "isHalfOfflineMode": True,
            },
        })
        with mock.patch("assertboard.doctor.shutil.which", return_value="lceda-pro"):
            with mock.patch(
                "assertboard.doctor.subprocess.run",
                return_value=SimpleNamespace(returncode=0, stdout=fake_out, stderr=""),
            ):
                info = _probe_lceda_cli(check_eda=True, timeout=5.0)
        self.assertFalse(info["connected"])
        self.assertFalse(info["version_match"])
        self.assertTrue(info["half_offline"])

    def test_cli_study_to_record_and_runtime_external_reject_string_false(self):
        from assertboard.cli import _strict_bool_flag, study_to_record

        for falsy in (False, 0, "false", "0", "no", "off", None, []):
            with self.subTest(falsy=repr(falsy)):
                self.assertFalse(_strict_bool_flag(falsy))
        for truthy in (True, 1, "true", "1", "yes", "on"):
            with self.subTest(truthy=repr(truthy)):
                self.assertTrue(_strict_bool_flag(truthy))
        study = {
            "mode": "dry-run",
            "blind": "false",
            "items": [],
            "real_model_calls": 0,
            "reviewers": [],
            "case": "demo",
            "generated_at": "2027-01-02T00:00:00Z",
            "scope": "all",
            "summary": {},
        }
        self.assertFalse(study_to_record(study)["blind"])

    def test_load_schematic_rejects_nul_byte_and_valueerror_pathlike(self):
        from assertboard.evidence.schematic import SchematicParseError, load_schematic

        class _ValueErrorPath:
            def __fspath__(self):
                raise ValueError("bad pathlike")

        for bad in ("bad\x00dir", _ValueErrorPath(), "", "   "):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(SchematicParseError):
                    load_schematic(bad)  # type: ignore[arg-type]

    def test_engine_rejects_nul_byte_paths_and_broken_pathlike(self):
        import json
        import tempfile
        from pathlib import Path
        from assertboard.engine import _resolve, build_context, load_assertions

        class _ValueErrorPath:
            def __fspath__(self):
                raise ValueError("broken pathlike")

        self.assertEqual(_resolve("dir", "a\x00b"), "")
        self.assertEqual(_resolve("a\x00dir", "b"), "")
        for bad in ("bad\x00assertions.json", _ValueErrorPath()):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError):
                    load_assertions(bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    build_context(bad)  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as td:
            ap = Path(td) / "assertions.json"
            ap.write_text(
                json.dumps({
                    "project": {
                        "runtime_only": True,
                        "project_dir": "bad\x00proj",
                        "netlist": "bad\x00net.net",
                        "export_dir": "bad\x00export",
                    },
                    "assertions": [
                        {"id": "A1", "kind": "manual_confirm", "params": {"note": "x"}},
                    ],
                }),
                encoding="utf-8",
            )
            _meta, _assertions, ctx = build_context(td, str(ap))
            self.assertEqual(ctx.netlist_path, "")
            self.assertEqual(ctx.export_dir, "")

    def test_pcb_parse_r_rejects_nonfinite_without_fallthrough(self):
        from assertboard.evidence.pcb import _parse_polygons, _parse_silk_polyline

        for bad in (
            ["R", 1, 2, 3, float("inf")],
            ["R", 1, 2, 10**400, 4],
            ["R", 1, 2, True, 4],
            ["R", 1, 2, float("inf")],
            ["CIRCLE", 1, float("inf")],
        ):
            with self.subTest(bad=repr(bad)):
                pts_poly, has_arc_poly = _parse_polygons([bad])
                self.assertEqual(pts_poly, [[]])
                self.assertTrue(has_arc_poly)
                pts_silk, closed_silk = _parse_silk_polyline(bad)
                self.assertEqual(pts_silk, [])
                self.assertTrue(closed_silk)

    def test_pcb_polyline_bad_command_args_do_not_shift_vertices(self):
        from assertboard.evidence.pcb import _parse_polygons, _parse_silk_polyline

        pts_poly, has_arc = _parse_polygons([["ARC", 90, 10, float("inf"), 20, 30]])
        self.assertTrue(has_arc)
        self.assertEqual(pts_poly, [[(20.0, 30.0)]])

        pts_silk_l, _ = _parse_silk_polyline(["L", 10, float("inf"), "L", 20, 30])
        self.assertEqual(pts_silk_l, [(20.0, 30.0)])

        pts_silk_arc, _ = _parse_silk_polyline([0, 0, "ARC", float("inf"), 10, 10, "L", 20, 30])
        self.assertEqual(pts_silk_arc, [(0.0, 0.0), (20.0, 30.0)])

    def test_production_rejects_nul_byte_paths(self):
        from assertboard.evidence.production import check_file_magic, inspect_gerber

        for fn in (inspect_gerber, check_file_magic):
            with self.subTest(fn=fn.__name__):
                with self.assertRaisesRegex(ValueError, "空字节"):
                    fn("a\x00b.zip")


if __name__ == "__main__":
    unittest.main()
