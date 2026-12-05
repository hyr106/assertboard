"""第 29 类断言 `power_net_supply_source` 的测试。

为什么这组测试重要
------------------
`net_connectivity` 只能证明「电源引脚接在了某个网络上」，证明不了「那个网络有电」。
案例 1 的实测就是这样：U1/U2 的 8 脚都正确接在 VCC 上，ERC/DRC 全过，
但 VCC 的 7 个成员里没有任何供电来源——唯一相连的 U3 第 8 脚按 TP4056 数据手册是 CE。

两条必须守住的边界：
1. **不得把多引脚器件当作可穿越的边**。否则「BAT 经 U3 到 VCC」会被当成有来源，
   而网表并不描述 U3 内部导通关系。
2. **没有数据手册依据时只能判 UNVERIFIABLE**。网表的引脚名字段为空，
   引擎无法从工程文件证明某个引脚是电源输出；把「无法确认」判成 PASS 或 FAIL 都是失职。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE1 = os.path.join(ROOT, "cases", "breath-led")
NETLIST1 = os.path.join(CASE1, "export", "breath-led-netlist.net")
EXPORT1 = os.path.join(CASE1, "export")

TP4056 = {
    "U3": {
        "part": "TP4056",
        "pins": {"1": "TEMP", "2": "PROG", "3": "GND", "4": "VCC", "5": "BAT", "8": "CE"},
        "supply_output_pins": [],
    }
}


def assertion(params: dict) -> Assertion:
    return Assertion.from_dict(
        {"id": "T-PWR", "kind": "power_net_supply_source", "description": "测试", "params": params}
    )


def _netlist(components: dict[str, dict[str, str]]) -> dict:
    """按 JLCEDA 网表结构造一份最小网表。components: {位号: {引脚号: 网络}}"""
    data: dict = {"version": "5", "projectId": "test", "components": {}}
    for i, (des, pins) in enumerate(components.items()):
        data["components"][f"gge{i}"] = {
            "props": {
                "Designator": des,
                "Value": "",
                "Supplier Part": "C0",
                "Supplier Footprint": "",
                "FootprintName": "",
                "DeviceName": "",
            },
            "pinInfoMap": {
                num: {"name": "", "number": num, "net": net} for num, net in pins.items()
            },
        }
    return data


def ctx_from(components: dict[str, dict[str, str]]) -> Context:
    tmp = tempfile.mkdtemp(prefix="assertboard-pwr-")
    path = os.path.join(tmp, "net.net")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_netlist(components), f, ensure_ascii=False)
    return Context(case_dir=tmp, netlist_path=path, export_dir=tmp)


class TestSpec(unittest.TestCase):
    def test_kind_registered_with_specs(self):
        self.assertIn("power_net_supply_source", available_kinds())
        self.assertIn("power_net_supply_source", KIND_SPECS)
        self.assertIn("power_net_supply_source", PARAM_TYPES)

    def test_spec_example_passes_type_check(self):
        example = KIND_SPECS["power_net_supply_source"]["example"]
        self.assertEqual(check_param_types("power_net_supply_source", example["params"]), [])

    def test_spec_states_datasheet_is_required_for_ic_pins(self):
        text = json.dumps(KIND_SPECS["power_net_supply_source"], ensure_ascii=False)
        self.assertIn("数据手册", text)
        self.assertIn("电源输出", text)


class TestCase1RealNetlist(unittest.TestCase):
    """案例 1 的真实网表：VCC 只能经 U3 与入口网络相连。"""

    def setUp(self):
        self.ctx = Context(case_dir=CASE1, netlist_path=NETLIST1, export_dir=EXPORT1)

    def test_without_datasheet_is_unverifiable(self):
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT", "VBUS"]}), self.ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("U3", r.note)
        self.assertIn("数据手册", r.note)

    def test_with_datasheet_ce_pin_is_fail(self):
        r = evaluate(
            assertion(
                {
                    "power_net": "VCC",
                    "entry_nets": ["BAT", "VBUS"],
                    "datasheet": TP4056,
                }
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.net == "VCC" for v in r.violations))
        pin_hits = [v for v in r.violations if v.designator == "U3" and v.pin == "8"]
        self.assertTrue(pin_hits, "违反项必须定位到 U3.8")
        self.assertIn("不是电源输出", pin_hits[0].actual)
        self.assertIn("CE", pin_hits[0].detail)

    def test_declaring_pin_as_supply_output_flips_to_pass(self):
        """判定只依据声明，不是把结论写死在引擎里。"""
        ds = {"U3": {"part": "TP4056", "pins": {"8": "OUT"}, "supply_output_pins": ["8"]}}
        r = evaluate(
            assertion({"power_net": "VCC", "entry_nets": ["BAT", "VBUS"], "datasheet": ds}),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("U3.8", r.evidence)

    def test_no_other_component_links_vcc_to_entry(self):
        """复核事实：除 U3 外没有任何器件同时连接 VCC 与入口网络。"""
        members = self.ctx.netlist.net_members()
        dev_nets: dict[str, set[str]] = {}
        for net, lst in members.items():
            for d, _p in lst:
                dev_nets.setdefault(d, set()).add(net)
        shared = sorted(
            d for d, nets in dev_nets.items() if "VCC" in nets and (nets & {"BAT", "VBUS"})
        )
        self.assertEqual(shared, ["U3"])


class TestSynthetic(unittest.TestCase):
    def test_power_net_is_entry_net_passes(self):
        ctx = ctx_from({"J1": {"1": "VBUS"}, "U1": {"8": "VBUS", "1": "GND"}})
        r = evaluate(assertion({"power_net": "VBUS", "entry_nets": ["VBUS"]}), ctx)
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_declared_source_connector_passes(self):
        ctx = ctx_from(
            {
                "J3": {"1": "BAT", "2": "GND"},
                "J2": {"1": "VCC", "2": "GND"},
                "U1": {"8": "VCC", "1": "GND"},
            }
        )
        r = evaluate(
            assertion(
                {
                    "power_net": "VCC",
                    "entry_nets": ["BAT"],
                    "source_connectors": ["J2"],
                }
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("J2.1", r.evidence)

    def test_passive_resistor_bridge_passes(self):
        ctx = ctx_from(
            {
                "J2": {"1": "BAT", "2": "GND"},
                "R9": {"1": "BAT", "2": "VCC"},
                "U1": {"8": "VCC", "1": "GND"},
            }
        )
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("R9", r.evidence)

    def test_diode_is_not_traversed_by_default(self):
        """网表不含方向信息，默认不允许穿越二极管：判需人工确认，不判 FAIL。

        判 FAIL 会把「二极管可能方向正确」误报成板子缺陷；
        判 PASS 则会凭方向不明的器件凭空认定有来源。
        """
        ctx = ctx_from(
            {
                "J2": {"1": "BAT", "2": "GND"},
                "D9": {"1": "BAT", "2": "VCC"},
                "U1": {"8": "VCC", "1": "GND"},
            }
        )
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("D9", r.note)
        self.assertIn("via", r.note)
        r2 = evaluate(
            assertion({"power_net": "VCC", "entry_nets": ["BAT"], "via": ["R", "L", "D"]}), ctx
        )
        self.assertEqual(r2.verdict, Verdict.PASS)

    def test_ground_cannot_be_used_as_backdoor(self):
        """默认排除 GND：否则任何网络都能经 GND 假装有来源。"""
        ctx = ctx_from(
            {
                "J2": {"1": "BAT", "2": "GND"},
                "R1": {"1": "BAT", "2": "GND"},
                "R2": {"1": "GND", "2": "VCC"},
                "U1": {"8": "VCC", "1": "GND"},
            }
        )
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_no_link_at_all_fails(self):
        ctx = ctx_from(
            {
                "J2": {"1": "BAT", "2": "GND"},
                "U1": {"8": "VCC", "1": "GND"},
                "R1": {"1": "VCC", "2": "N1"},
            }
        )
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("未找到任何供电来源", r.violations[0].actual)

    def test_missing_power_net_fails(self):
        ctx = ctx_from({"J2": {"1": "BAT", "2": "GND"}})
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("不存在", r.violations[0].actual)

    def test_missing_entry_nets_is_unverifiable(self):
        ctx = ctx_from({"U1": {"8": "VCC", "1": "GND"}})
        r = evaluate(assertion({"power_net": "VCC", "entry_nets": ["BAT"]}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)

    def test_bad_params_are_errors(self):
        ctx = ctx_from({"U1": {"8": "VCC", "1": "GND"}})
        cases = [
            {},
            {"power_net": "VCC"},
            {"power_net": "VCC", "entry_nets": []},
            {"power_net": "VCC", "entry_nets": "BAT"},
            {"power_net": "VCC", "entry_nets": ["BAT"], "via": []},
            {"power_net": "VCC", "entry_nets": ["BAT"], "max_hops": 0},
            {"power_net": "VCC", "entry_nets": ["BAT"], "datasheet": []},
            {"power_net": "VCC", "entry_nets": ["BAT"], "source_connectors": "J2"},
        ]
        for params in cases:
            r = evaluate(assertion(params), ctx)
            self.assertEqual(r.verdict, Verdict.ERROR, f"参数 {params} 应判 ERROR")


class TestCaseUsage(unittest.TestCase):
    """纪律：只有意图规定了供电来源要求的案例才能用这条断言。"""

    def test_only_case1_uses_it(self):
        used = {}
        for case in ("breath-led", "i2c-pullup-min", "ldo-3v3-min"):
            path = os.path.join(ROOT, "cases", case, "assertions.json")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            used[case] = any(
                a.get("kind") == "power_net_supply_source" for a in data.get("assertions", [])
            )
        self.assertTrue(used.get("breath-led"), "案例 1 的意图已规定供电来源要求，必须有这条断言")
        for case, flag in used.items():
            if case != "breath-led":
                self.assertFalse(flag, f"{case} 的意图没有规定供电来源要求，不得使用该断言")


if __name__ == "__main__":
    unittest.main()
