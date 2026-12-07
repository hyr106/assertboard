from pathlib import Path
import json
import tempfile
import unittest

from assertboard.assertion import Verdict
from assertboard.engine import run_case
from assertboard.inject import run_study


CASE = Path(__file__).resolve().parents[1] / "cases" / "i2c-address-shared"
NETLIST = Path("export/i2c-address-shared-netlist.net")


class TestAddressCollision(unittest.TestCase):
    def test_control_and_same_bus_collision(self):
        control = run_case(str(CASE)).results[0]
        self.assertEqual(control.verdict, Verdict.PASS)
        self.assertIn("0x51", control.evidence)
        with tempfile.TemporaryDirectory() as scratch:
            study = run_study(str(CASE), scratch)
            collision = run_case(str(Path(scratch) / "I01")).results[0]
        self.assertEqual(study["summary"]["detected"], 1)
        self.assertEqual(collision.verdict, Verdict.FAIL)
        self.assertEqual({v.designator for v in collision.violations}, {"U1", "U2"})
        self.assertTrue(all("0x50" in v.actual for v in collision.violations))

    def test_equal_addresses_on_independent_buses(self):
        result = self._evaluate({"1": "GND", "5": "SDA2", "6": "SCL2"})
        self.assertEqual(result.verdict, Verdict.PASS)

    def test_unknown_address_bit_does_not_pass(self):
        result = self._evaluate({"1": ""})
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)

    def _evaluate(self, changed_nets):
        with tempfile.TemporaryDirectory() as root:
            case = Path(root)
            (case / NETLIST).parent.mkdir()
            (case / "assertions.json").write_bytes((CASE / "assertions.json").read_bytes())
            netlist = json.loads((CASE / NETLIST).read_text(encoding="utf-8"))
            u2 = next(part for part in netlist["components"].values() if part["props"]["Designator"] == "U2")
            for pin, network in changed_nets.items():
                u2["pinInfoMap"][pin]["net"] = network
            (case / NETLIST).write_text(json.dumps(netlist), encoding="utf-8")
            return run_case(str(case)).results[0]
