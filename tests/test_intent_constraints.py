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
        ):
            with self.subTest(kind=kind):
                self.assertTrue(check_param_types(kind, params))
                self.assertEqual(self.check(kind, **params).verdict, Verdict.ERROR)
