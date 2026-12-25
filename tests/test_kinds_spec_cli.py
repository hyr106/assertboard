"""`assertboard kinds --json / --describe` 规格可发现性 + 3 类断言补测。

背景（2026-12-16 优化轮）：
- `kinds` 原先只打印 120 个名字，宿主 Agent / 人想写一条断言得去翻 prompt.py 源码；
  现支持 `--json`（全量规格）与 `--describe KIND`（单类：摘要/参数说明/参数类型/示例）。
- 同时补齐 3 类此前没有直接单测的断言（pin_floating / cpl_netlist_match /
  i2c_address_unique）与「120 类规格表一致性」守护测试。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.cli import main  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist, Pin  # noqa: E402
from assertboard.evidence.production import BomRow, CplRow  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, build_system_prompt, describe_kind  # noqa: E402


def _a(kind: str, params: dict, aid: str = "T-SPEC") -> Assertion:
    return Assertion(id=aid, kind=kind, description=kind, params=params, source="test")


def _comp(des: str, pins: dict[str, tuple[str, str]]) -> Component:
    """pins: 引脚号 -> (引脚名, 网络名)；网络为空串表示悬空。"""
    return Component(
        unique_id=f"u_{des}",
        designator=des,
        value="",
        supplier_part="C1",
        supplier_footprint="0603",
        footprint_name="0603",
        device_name=des,
        manufacturer="",
        manufacturer_part="",
        part_class="",
        pins={str(num): Pin(number=str(num), name=name, net=net) for num, (name, net) in pins.items()},
    )


def _ctx(comps: list[Component], cpl: list[CplRow] | None = None) -> Context:
    nl = Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})
    ctx = Context(case_dir=".", netlist_path="", export_dir="")
    ctx.netlist = nl
    ctx.netlist_error = ""
    if cpl is not None:
        ctx._cpl = cpl
    return ctx


class TestKindsSpecCli(unittest.TestCase):
    def _run(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_kinds_plain_lists_all_names(self):
        code, out, _ = self._run(["kinds"])
        self.assertEqual(code, 0)
        names = [line.strip() for line in out.splitlines()[1:] if line.strip()]
        self.assertEqual(names, available_kinds())

    def test_kinds_json_contains_full_specs_for_all_kinds(self):
        code, out, _ = self._run(["kinds", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        kinds = available_kinds()
        self.assertEqual(data["count"], len(kinds))
        self.assertEqual(sorted(data["kinds"]), kinds)
        for kind, payload in data["kinds"].items():
            self.assertEqual(payload["kind"], kind)
            self.assertTrue(payload["summary"], kind)
            self.assertIsInstance(payload["params"], dict, kind)
            self.assertEqual(payload["example"].get("kind"), kind)
            self.assertIn(payload["severity"], ("info", "minor", "major", "blocker"), kind)
            self.assertTrue(payload["severity_label"], kind)
            self.assertTrue(payload["unverifiable_reason_codes"], kind)
            self.assertIsInstance(payload["suggest_templates"], list, kind)

    def test_describe_single_kind_text(self):
        code, out, _ = self._run(["kinds", "--describe", "pin_floating"])
        self.assertEqual(code, 0)
        self.assertIn("pin_floating", out)
        self.assertIn(KIND_SPECS["pin_floating"]["summary"], out)
        self.assertIn("expected", out)
        self.assertIn("allow_extra", out)
        self.assertIn("默认严重度", out)
        self.assertIn("UNVERIFIABLE 原因码与补齐建议", out)

    def test_describe_json_includes_severity_reasons_and_templates(self):
        code, out, _ = self._run(["kinds", "--describe", "i2c_pullup_bus_integrity", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["severity"], "blocker")
        codes = {item["code"] for item in payload["unverifiable_reason_codes"]}
        self.assertIn("EVIDENCE_MISSING", codes)
        self.assertIn("GEOMETRY_INCOMPLETE", codes)
        self.assertTrue(all(item["hint"] for item in payload["unverifiable_reason_codes"]))
        self.assertIn({"module": "i2c", "name": "I2C 总线"}, payload["suggest_templates"])

    def test_describe_json_matches_payload(self):
        code, out, _ = self._run(["kinds", "--describe", "pcb_track_width", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), describe_kind("pcb_track_width"))

    def test_describe_unknown_kind_exits_2(self):
        code, out, err = self._run(["kinds", "--describe", "no_such_kind"])
        self.assertEqual(code, 2)
        self.assertIn("未知的断言类型", err)
        self.assertEqual(out, "")


class TestKindSpecConsistency(unittest.TestCase):
    def test_every_kind_has_summary_params_example_and_types(self):
        kinds = available_kinds()
        self.assertEqual(sorted(KIND_SPECS), kinds)
        self.assertEqual(sorted(PARAM_TYPES), kinds)
        for kind in kinds:
            payload = describe_kind(kind)
            self.assertTrue(payload["summary"], kind)
            self.assertIsInstance(payload["params"], dict, kind)
            self.assertEqual(payload["example"].get("kind"), kind)
            # 声明了参数类型的每个键都必须在参数说明里出现，避免「有约束无文档」
            self.assertTrue(set(payload["param_types"]) <= set(payload["params"]), kind)

    def test_describe_kind_unknown_returns_none(self):
        self.assertIsNone(describe_kind("definitely_not_a_kind"))

    def test_template_pack_kinds_are_registered(self):
        from assertboard.templates import MODULE_NAMES, TEMPLATE_KINDS

        self.assertEqual(set(TEMPLATE_KINDS), set(MODULE_NAMES))
        registered = set(available_kinds())
        for module, kinds in TEMPLATE_KINDS.items():
            self.assertTrue(kinds, module)
            self.assertTrue(set(kinds) <= registered, module)

    def test_system_prompt_uses_dynamic_kind_count(self):
        prompt = build_system_prompt()
        self.assertIn(f"共 {len(available_kinds())} 类", prompt)
        self.assertNotIn("共 90 类", prompt)


class TestPinFloatingUnit(unittest.TestCase):
    def test_matching_floating_set_passes(self):
        ctx = _ctx([_comp("J1", {"A6": ("DP", ""), "A7": ("D+", "D_PLUS")})])
        r = evaluate(_a("pin_floating", {"expected": [{"designator": "J1", "pin": "A6"}]}), ctx)
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("悬空 1 个", r.evidence)

    def test_unlisted_floating_pin_fails_unless_allowed(self):
        ctx = _ctx([_comp("J1", {"A6": ("DP", ""), "A8": ("DN", "")})])
        params = {"expected": [{"designator": "J1", "pin": "A6"}]}
        strict = evaluate(_a("pin_floating", params), ctx)
        self.assertEqual(strict.verdict, Verdict.FAIL)
        self.assertEqual({(v.designator, v.pin) for v in strict.violations}, {("J1", "A8")})
        relaxed = evaluate(_a("pin_floating", {**params, "allow_extra": True}), ctx)
        self.assertEqual(relaxed.verdict, Verdict.PASS)

    def test_expected_floating_but_connected_fails(self):
        ctx = _ctx([_comp("J1", {"A6": ("DP", "D_PLUS")})])
        r = evaluate(_a("pin_floating", {"expected": [{"designator": "J1", "pin": "A6"}]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].actual, "已接入网络")


class TestCplNetlistMatchUnit(unittest.TestCase):
    @staticmethod
    def _row(des: str) -> CplRow:
        return CplRow(des, "0603", "0", "0", "0", "0", "TOP", "0")

    def test_missing_cpl_is_error(self):
        ctx = _ctx([_comp("R1", {"1": ("1", "A"), "2": ("2", "B")})], cpl=[])
        r = evaluate(_a("cpl_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("坐标文件", r.note)

    def test_both_directions_reported(self):
        ctx = _ctx(
            [_comp("R1", {"1": ("1", "A"), "2": ("2", "B")}), _comp("C2", {"1": ("1", "A")})],
            cpl=[self._row("R1"), self._row("R2")],
        )
        r = evaluate(_a("cpl_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual({v.designator for v in r.violations}, {"C2", "R2"})
        self.assertIn("坐标文件 2 个位号 vs 网表 2 个位号", r.evidence)

    def test_equal_sets_pass(self):
        ctx = _ctx(
            [_comp("R1", {"1": ("1", "A")}), _comp("R2", {"1": ("1", "A")})],
            cpl=[self._row("R1"), self._row("R2")],
        )
        self.assertEqual(evaluate(_a("cpl_netlist_match", {}), ctx).verdict, Verdict.PASS)

    def test_blank_cpl_designator_is_fail_not_pass(self):
        ctx = _ctx([], cpl=[self._row("")])
        r = evaluate(_a("cpl_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("位号为空", r.violations[0].actual)
        # 重复位号在集合比对中会被吞掉，交叉验证本身也必须报错
        ctx = _ctx([_comp("R1", {"1": ("1", "A")})], cpl=[self._row("R1"), self._row("R1")])
        r = evaluate(_a("cpl_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertTrue(any(v.designator == "R1" and v.actual == "重复位号" for v in r.violations))

    def test_blank_bom_designator_is_fail_not_pass(self):
        ctx = _ctx([])
        ctx._bom = [BomRow("", "", "", "", "", 1)]
        r = evaluate(_a("bom_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertIn("位号为空", r.violations[0].actual)
        # 重复位号不能被 set 比对掩盖
        ctx = _ctx([_comp("R1", {"1": ("1", "A")})])
        ctx._bom = [
            BomRow("R1", "10k", "0603", "C25804", "", 1),
            BomRow("R1", "10k", "0603", "C25804", "", 1),
        ]
        r = evaluate(_a("bom_netlist_match", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL, r.evidence)
        self.assertTrue(any(v.designator == "R1" and v.actual == "重复位号" for v in r.violations))


class TestI2cAddressUniqueUnit(unittest.TestCase):
    DEVICES = [
        {"designator": "U1", "sda_pin": "5", "scl_pin": "6", "base_address": 0x50, "address_pins": ["1", "2", "3"]},
        {"designator": "U2", "sda_pin": "5", "scl_pin": "6", "base_address": 0x50, "address_pins": ["1", "2", "3"]},
    ]

    def _params(self, devices=None):
        return {"devices": devices or self.DEVICES, "low_net": "GND", "high_net": "VCC"}

    @staticmethod
    def _eeprom(des: str, a0: str) -> Component:
        return _comp(
            des,
            {"1": ("A0", a0), "2": ("A1", "GND"), "3": ("A2", "GND"), "5": ("SDA", "SDA"), "6": ("SCL", "SCL")},
        )

    def test_duplicate_address_on_same_bus_fails(self):
        ctx = _ctx([self._eeprom("U1", "GND"), self._eeprom("U2", "GND")])
        r = evaluate(_a("i2c_address_unique", self._params()), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual({v.designator for v in r.violations}, {"U1", "U2"})
        self.assertTrue(all("0x50" in v.actual for v in r.violations))

    def test_distinct_address_passes(self):
        ctx = _ctx([self._eeprom("U1", "GND"), self._eeprom("U2", "VCC")])
        r = evaluate(_a("i2c_address_unique", self._params()), ctx)
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("0x50", r.evidence)
        self.assertIn("0x51", r.evidence)

    def test_unknown_address_level_is_unverifiable(self):
        ctx = _ctx([self._eeprom("U1", "GND"), self._eeprom("U2", "")])
        r = evaluate(_a("i2c_address_unique", self._params()), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("U2.1", r.note)

    def test_invalid_device_config_is_error(self):
        ctx = _ctx([self._eeprom("U1", "GND"), self._eeprom("U2", "GND")])
        self.assertEqual(
            evaluate(_a("i2c_address_unique", self._params(self.DEVICES[:1])), ctx).verdict,
            Verdict.ERROR,
        )
        bad = [dict(self.DEVICES[0], base_address=0x51), self.DEVICES[1]]
        self.assertEqual(evaluate(_a("i2c_address_unique", self._params(bad)), ctx).verdict, Verdict.ERROR)


if __name__ == "__main__":
    unittest.main()