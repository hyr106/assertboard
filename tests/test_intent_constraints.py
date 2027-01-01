from decimal import Decimal
from pathlib import Path
import unittest

from assertboard.assertion import Assertion, Verdict
from assertboard.engine import build_context
from assertboard.evaluators import evaluate
from assertboard.evidence.nominal import nominal_si
from assertboard.llm.prompt import check_param_types


class TestIntentConstraints(unittest.TestCase):
    def setUp(self):
        case = Path(__file__).resolve().parents[1] / "cases" / "breath-led"
        _, _, self.ctx = build_context(str(case))

    def check(self, kind, **params):
        return evaluate(Assertion("CHECK", kind, "intent", params, "test fixture"), self.ctx)

    def test_nominal_value_formats_and_dimensions(self):
        for value, unit, numeric in [("4K7", "ohm", "4700"), ("0R", "ohm", "0"),
                                     ("100 nF", "F", "1e-7"), ("4µ7H", "H", "4.7e-6"),
                                     ("1MΩ", "ohm", "1000000"), ("1mΩ", "ohm", "0.001")]:
            with self.subTest(value=value):
                self.assertEqual(nominal_si(value, unit), Decimal(numeric))
        for value in ("", "100", "100n", "10uH", "10kΩ", "100nF/50V"):
            self.assertIsNone(nominal_si(value, "F"))
        self.assertIsNone(nominal_si(None, "ohm"))  # type: ignore[arg-type]
        self.assertIsNone(nominal_si(100, "ohm"))  # type: ignore[arg-type]

        # 批次 AV：超大数值超出 Decimal 上下文指数范围时返回 None 而非抛 decimal.Overflow
        self.assertIsNone(nominal_si("9" * 1100000 + "G", "ohm"))
        self.assertEqual(nominal_si("4K7", "ohm"), Decimal("4700"))

        from types import SimpleNamespace
        from assertboard.evidence.track_rules import project_track_minima, track_rule_summary

        valid_rule = {
            "TRACK:T1": {
                "ruleState": "DEFAULT",
                "ruleContext": {"track": {"isOpen": True, "content": [{"layerId": 1, "stroMin": 5.0}]}},
            }
        }
        board_bad_sel = SimpleNamespace(
            parse_stats=SimpleNamespace(bad_records=0), rule_selectors=123,
            rules=valid_rule, copper_layer_ids={1}, tracks=[],
        )
        self.assertEqual(project_track_minima(board_bad_sel)[1], {})
        board_bad_key = SimpleNamespace(
            parse_stats=SimpleNamespace(bad_records=0), rule_selectors=[{"ruleKeyValue": {123: 1}}],
            rules=valid_rule, copper_layer_ids={1}, tracks=[],
        )
        self.assertEqual(project_track_minima(board_bad_key)[1], {})
        board_bad_layers = SimpleNamespace(
            parse_stats=SimpleNamespace(bad_records=0), rule_selectors=[], rules=valid_rule,
            copper_layer_ids=123, tracks=[],
        )
        self.assertEqual(project_track_minima(board_bad_layers)[1], {})
        self.assertIn("需人工确认", track_rule_summary(board_bad_layers))
        board_ok = SimpleNamespace(
            parse_stats=SimpleNamespace(bad_records=0), rule_selectors=[], rules=valid_rule,
            copper_layer_ids={1, 2}, tracks=[object()],
        )
        name, minima, reason = project_track_minima(board_ok)
        self.assertEqual((name, minima, reason), ("T1", {1: 5.0, 2: 5.0}, ""))

    def test_value_range_pass_fail_and_no_evidence(self):
        kind = "component_value_range"
        self.assertEqual(self.check(kind, designator="C1", unit="F", min_si=1e-5, max_si=1e-5).verdict, Verdict.PASS)
        result = self.check(kind, designator="R5", unit="ohm", min_si=200, max_si=240)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(result.violations[0].actual, "100 ohm")
        self.assertEqual(self.check(kind, designator="U1", unit="ohm", min_si=1, max_si=2).verdict,
                         Verdict.UNVERIFIABLE)

    def test_approved_alternates_compare_exact_mpn(self):
        kind = "component_mpn_allowlist"
        self.assertEqual(self.check(kind, designator="U1", allowed_mpn=["Other", "LMC555CMX/NOPB"]).verdict,
                         Verdict.PASS)
        result = self.check(kind, designator="U1", allowed_mpn=["LMC555CMX"])
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual(result.violations[0].actual, "LMC555CMX/NOPB")
        self.ctx.netlist.by_designator("U1").manufacturer_part = ""
        self.assertEqual(self.check(kind, designator="U1", allowed_mpn=["LMC555CMX/NOPB"]).verdict,
                         Verdict.UNVERIFIABLE)

    def test_forbidden_pin_identifies_real_contact_and_requires_evidence(self):
        kind = "net_forbidden_members"
        self.assertEqual(self.check(kind, net="GND", members=["R5.2"]).verdict, Verdict.PASS)
        result = self.check(kind, net="GND", members=["R6.2", "R6.99"])
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual((result.violations[0].designator, result.violations[0].pin), ("R6", "2"))
        self.assertEqual(self.check(kind, net="GND", members=["R6.99"]).verdict, Verdict.UNVERIFIABLE)
        self.assertEqual(self.check(kind, net="NO_NET", members=["R5.2"]).verdict, Verdict.UNVERIFIABLE)

    def test_generation_rejects_invalid_requirements(self):
        for kind, params in (
            ("component_value_range", {"designator": "C1", "unit": "nF", "min_si": 2, "max_si": 1}),
            ("component_mpn_allowlist", {"designator": "U1", "allowed_mpn": [42]}),
            ("net_forbidden_members", {"net": "GND", "members": ["not-a-pin"]}),
            ("pin_voltage_window", {"designator": "U1", "pin": "8", "allowed_v": [0, 3.6],
                                    "rails_v": {"VCC": [5, 4]}}),
            ("component_mpn_pcb_footprint_pair", {"designator": "U1", "allowed_parts": [{"mpn": "X"}]}),
        ):
            with self.subTest(kind=kind):
                self.assertTrue(check_param_types(kind, params))
                self.assertEqual(self.check(kind, **params).verdict, Verdict.ERROR)

    def test_voltage_declared_for_actual_rail_including_worst_case(self):
        config = {"designator": "U1", "pin": "8", "allowed_v": [3.0, 3.6],
                  "rails_v": {"VCC": [3.15, 3.45], "VBUS": [4.75, 5.25], "MARGINAL": [3.3, 3.7]}}
        kind = "pin_voltage_window"
        self.assertEqual(check_param_types(kind, config), [])
        self.assertEqual(self.check(kind, **config).verdict, Verdict.PASS)
        terminal = self.ctx.netlist.by_designator("U1").pin("8")
        for rail, expected in [("VBUS", Verdict.FAIL), ("MARGINAL", Verdict.FAIL), ("UNKNOWN", Verdict.UNVERIFIABLE)]:
            with self.subTest(rail=rail):
                terminal.net = rail
                result = self.check(kind, **config)
                self.assertEqual(result.verdict, expected)
                if expected == Verdict.FAIL:
                    self.assertEqual((result.violations[0].net, result.violations[0].pin), (rail, "8"))

    def test_approved_part_and_footprint_must_come_from_same_entry(self):
        board = self.ctx.pcb()
        actual_uuid = board.components["U1"].footprint_uuid
        alternate_uuid = board.components["R6"].footprint_uuid
        config = {"designator": "U1", "allowed_parts": [
            {"mpn": "LMC555CMX/NOPB", "footprint_uuid": actual_uuid},
            {"mpn": "EXAMPLE-ALT", "footprint_uuid": alternate_uuid}]}
        kind = "component_mpn_pcb_footprint_pair"
        self.assertEqual(check_param_types(kind, config), [])
        self.assertEqual(self.check(kind, **config).verdict, Verdict.PASS)
        board.components["U1"].footprint_uuid = alternate_uuid
        result = self.check(kind, **config)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertIn(alternate_uuid, result.violations[0].actual)
        board.components["U1"].footprint_uuid = "unknown"
        self.assertEqual(self.check(kind, **config).verdict, Verdict.UNVERIFIABLE)

        # 批次 AT：intent_params 分发入口对非 dict params 与混合类型 dict 键不抛 TypeError/AttributeError
        from assertboard.intent_params import coverage_intent_error as _cie_at
        from assertboard.intent_params import production_intent_error as _pie_at

        self.assertTrue(_cie_at("component_attribute_present", None))  # type: ignore[arg-type]
        self.assertEqual(_cie_at("not_a_coverage_kind", None), "")  # type: ignore[arg-type]
        self.assertTrue(_pie_at("led_matrix_connectivity", None))  # type: ignore[arg-type]
        self.assertEqual(_pie_at("not_a_prod_kind", None), "")  # type: ignore[arg-type]
        _err_kp = _pie_at("key_part_present", {"parts": [{"designator": "R1", "zzz": "y", 1: "x"}]})  # type: ignore[dict-item]
        self.assertIn("不支持的字段", _err_kp)

    def test_nominal_si_accepts_lowercase_r_for_ohm_only(self):
        for value, numeric in [
            ("100r", "100"),
            ("4r7", "4.7"),
            ("0.1r", "0.1"),
            ("r22", "0.22"),
            ("4r7Ω", "4.7"),
        ]:
            with self.subTest(value=value):
                self.assertEqual(nominal_si(value, "ohm"), Decimal(numeric))
        self.assertIsNone(nominal_si("100r", "F"))
        self.assertIsNone(nominal_si("100r", "H"))
        # m (毫) 与 M (兆) 仍须严格区分大小写
        self.assertEqual(nominal_si("10m", "ohm"), Decimal("0.01"))
        self.assertEqual(nominal_si("10M", "ohm"), Decimal("10000000"))
