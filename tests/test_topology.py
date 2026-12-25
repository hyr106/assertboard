"""拓扑断言测试：通路搜索的正确性与建模边界。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

为什么这组测试重要
------------------
拓扑断言是 `net_exists` 成员数代理指标的精确化替代。U2 缺 RB 这一真实缺陷
原先只能靠「N2_TH 成员数 >= 4」间接推断，多接一个测试点就能骗过。
通路搜索直接判定「pin7 与 pin6 之间是否存在经电阻的通路」。

两个必须守住的边界：
1. **禁止穿越多引脚器件**。若允许穿越 IC 内部，U2 会被误判为连通
   （U2 自身就同时跨接 N2_DC 与 N2_TH），缺陷被完全掩盖。
2. **隔离断言经电源/地网络绕路**。不排除 GND 时，几乎任意两个网络都经 GND
   间接相连，`topology_isolated` 会退化成永远 FAIL 的假断言。
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence import load_netlist  # noqa: E402
from assertboard.evidence.topology import (  # noqa: E402
    TopoEdge,
    build_topology,
    designator_prefix,
    find_path,
    matches_via,
    reachable,
    via_blocked_by_multinet,
)

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")
NETLIST = os.path.join(CASE, "export", "breath-led-netlist.net")
EXPORT = os.path.join(CASE, "export")


def make_ctx() -> Context:
    return Context(case_dir=CASE, netlist_path=NETLIST, export_dir=EXPORT)


def assertion(kind: str, params: dict) -> Assertion:
    return Assertion.from_dict({"id": "T", "kind": kind, "description": "测试", "params": params})


class TestTopologyGraph(unittest.TestCase):
    """拓扑图构建：哪些器件可作为通路上的边。"""

    @classmethod
    def setUpClass(cls):
        cls.nl = load_netlist(NETLIST)
        cls.topo = build_topology(cls.nl)

    def test_prefix(self):
        self.assertEqual(designator_prefix("R5"), "R")
        self.assertEqual(designator_prefix("TP1"), "TP")
        self.assertEqual(designator_prefix("12"), "")

    def test_two_terminal_components_become_edges(self):
        edges = {e.designator for e in self.topo.edges}
        for des in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "C1", "C5", "D1"):
            self.assertIn(des, edges, f"{des} 是二端器件，应成为可穿越边")

    def test_multi_pin_components_are_not_traversable(self):
        """IC 与连接器不可穿越——网表不描述其内部导通关系。"""
        for des in ("U1", "U2", "U3", "J1"):
            self.assertNotIn(des, {e.designator for e in self.topo.edges})
            self.assertIn(des, self.topo.untraversable)

    def test_via_matches_prefix_or_full_designator(self):
        self.assertTrue(matches_via("R2", ["R"]))
        self.assertTrue(matches_via("R2", ["R2"]))
        self.assertFalse(matches_via("R2", ["C"]))
        self.assertFalse(matches_via("R2", ["R4"]))

        # 非字符串/超大整数 via、排除网络误传单个字符串、非法预算与多引脚 2 网络器件建模。
        self.assertEqual(designator_prefix(None), "")
        self.assertFalse(matches_via("R2", 10**5000))
        self.assertIsNone(via_blocked_by_multinet(self.topo, 10**5000))
        self.assertEqual(
            find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=8, exclude_nets="GND").found,
            find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=8, exclude_nets=["GND"]).found,
        )
        for bad_budget in (0, -1, float("nan"), float("inf"), "10", True, None):
            with self.subTest(kind_name="budget"):
                with self.assertRaises(ValueError):
                    find_path(self.topo, "VBUS", "VCC", ["R"], budget=bad_budget)
        with self.assertRaises(ValueError):
            find_path(self.topo, "VBUS", "VCC", ["R"], min_hops="abc")
        with self.assertRaises(ValueError):
            reachable(self.topo, "VBUS", ["R"], max_hops="abc")
        with self.assertRaises(ValueError):
            build_topology("not a netlist")

        from assertboard.evidence import parse_netlist as _parse_nl_aj

        nl3 = _parse_nl_aj({
            "components": {
                "j9": {
                    "props": {"Designator": "J9"},
                    "pinInfoMap": {
                        "1": {"number": "1", "net": "NET_A"},
                        "2": {"number": "2", "net": "NET_A"},
                        "3": {"number": "3", "net": "NET_A"},
                        "4": {"number": "4", "net": "NET_B"},
                    },
                }
            }
        })
        topo3 = build_topology(nl3)
        self.assertNotIn("J9", {e.designator for e in topo3.edges})
        self.assertTrue(all(e.net_a != e.net_b for e in topo3.edges))
        self.assertIn("J9", topo3.untraversable)
        self.assertIsNotNone(via_blocked_by_multinet(topo3, ["J"]))
        self.assertFalse(find_path(topo3, "NET_A", "NET_B", ["J"]).found)
        self.assertIsNone(nl3.by_designator("J9").pin(10**5000))

    def test_u1_has_resistive_path_u2_does_not(self):
        """真实缺陷：U1 有 RB，U2 缺 RB。这是本模块存在的理由。"""
        u1 = find_path(self.topo, "N1_DC", "N1_TH", ["R"], max_hops=8)
        self.assertTrue(u1.found)
        self.assertEqual([e.designator for e in u1.path], ["R2"])

        u2 = find_path(self.topo, "N2_DC", "N2_TH", ["R"], max_hops=8)
        self.assertFalse(u2.found)

    def test_allowing_ic_traversal_would_mask_the_defect(self):
        """对抗验证：若错误地允许穿越 IC 内部，U2 会被误判为连通。"""
        topo = build_topology(self.nl)
        u2 = self.nl.by_designator("U2")
        for p in u2.pins.values():
            if p.is_floating:
                continue
            for q in u2.pins.values():
                if q.is_floating or q.net == p.net:
                    continue
                topo.edges.append(TopoEdge("U2", "U", p.net, q.net, p.number, q.number))

        bad = find_path(topo, "N2_DC", "N2_TH", ["R", "U"], max_hops=8)
        self.assertTrue(bad.found, "该用例用于证明错误建模会掩盖缺陷")

    def test_exclude_nets_blocks_detour(self):
        """排除 GND 后，经地网络绕路的通路不再成立。"""
        with_gnd = find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=8)
        self.assertTrue(with_gnd.found, "未排除时确实存在经 GND 的绕路")

        without = find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=8, exclude_nets=["GND"])
        self.assertFalse(without.found)

    def test_max_hops_limits_search(self):
        """跳数上限必须真正生效。"""
        deep = find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=8)
        self.assertTrue(deep.found)
        shallow = find_path(self.topo, "VBUS", "VCC", ["R", "C"], max_hops=1)
        self.assertFalse(shallow.found)

    def test_min_hops_prefers_longer_path(self):
        """min_hops 大于最短路径时，应返回更长的通路而非最短那条。"""
        r = find_path(self.topo, "VBUS", "VCC", ["R", "C"], min_hops=3, max_hops=8)
        self.assertTrue(r.found)
        self.assertGreaterEqual(len(r.path), 3)

    def test_reachable_is_diagnostic_only(self):
        reach = reachable(self.topo, "N2_DC", ["R"], 8)
        self.assertIn("VCC", reach)
        self.assertNotIn("N2_TH", reach, "U2 缺 RB，N2_TH 不应经电阻可达")

    def test_member_count_proxy_can_be_gamed_topology_cannot(self):
        """代理指标可被绕过，拓扑断言不能——这是新增拓扑断言的直接理由。

        把两个悬空引脚改接到 N2_TH，成员数从 3 升到 5，
        `net_exists min_members>=4` 随即 PASS，但 U2 依然缺 RB。
        """
        import copy
        import json

        with open(NETLIST, encoding="utf-8") as f:
            data = json.load(f)
        data = copy.deepcopy(data)

        borrowed = 0
        for comp in data["components"].values():
            for pinfo in comp["pinInfoMap"].values():
                if not pinfo.get("net") and borrowed < 2:
                    pinfo["net"] = "N2_TH"
                    borrowed += 1
        self.assertEqual(borrowed, 2)

        from assertboard.evidence import parse_netlist

        nl = parse_netlist(data)
        self.assertGreaterEqual(len(nl.net_members()["N2_TH"]), 4, "成员数代理指标应被绕过")

        topo = build_topology(nl)
        r = find_path(topo, "N2_DC", "N2_TH", ["R"], max_hops=8, exclude_nets=["VCC", "GND"])
        self.assertFalse(r.found, "拓扑断言必须仍能检出缺失的 RB")


class TestTopologyPathEvaluator(unittest.TestCase):
    """topology_path 求值器：必须能 PASS 也能 FAIL。"""

    def setUp(self):
        self.ctx = make_ctx()

    def test_u1_passes(self):
        r = evaluate(
            assertion(
                "topology_path",
                {
                    "from": {"designator": "U1", "pin": "7"},
                    "to": {"designator": "U1", "pin": "6"},
                    "via": ["R"],
                    "exclude_nets": ["VCC", "GND"],
                },
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("R2", r.evidence)

    def test_u2_missing_rb_fails_with_diagnosis(self):
        """真实缺陷：必须 FAIL，且证据要说明为什么走不通。"""
        r = evaluate(
            assertion(
                "topology_path",
                {
                    "from": {"designator": "U2", "pin": "7"},
                    "to": {"designator": "U2", "pin": "6"},
                    "via": ["R"],
                    "exclude_nets": ["VCC", "GND"],
                },
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(len(r.violations), 1)
        detail = r.violations[0].detail
        self.assertIn("N2_TH", detail)
        self.assertIn("C5", detail, "应指出 N2_TH 上只有电容，没有电阻")

    def test_specific_designator_via(self):
        r = evaluate(
            assertion(
                "topology_path",
                {"from": {"net": "N1_DC"}, "to": {"net": "N1_TH"}, "via": ["R2"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_wrong_designator_via_fails(self):
        r = evaluate(
            assertion(
                "topology_path",
                {"from": {"net": "N1_DC"}, "to": {"net": "N1_TH"}, "via": ["R4"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_same_net_is_direct_short_not_a_path(self):
        """两端同网时 min_hops=1 找不到通路——直接短接不算「经器件相连」。"""
        r = evaluate(
            assertion(
                "topology_path",
                {"from": {"net": "N1_TH"}, "to": {"net": "N1_TH"}, "via": ["R"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_missing_params_is_error(self):
        for params in (
            {"to": {"net": "N1_TH"}, "via": ["R"]},
            {"from": {"net": "N1_DC"}, "via": ["R"]},
            {"from": {"net": "N1_DC"}, "to": {"net": "N1_TH"}},
            {"from": {"net": "N1_DC"}, "to": {"net": "N1_TH"}, "via": []},
        ):
            r = evaluate(assertion("topology_path", params), self.ctx)
            self.assertEqual(r.verdict, Verdict.ERROR, f"应报错而非静默通过: {params}")

    def test_unknown_endpoint_is_error(self):
        for params in (
            {"from": {"designator": "U9", "pin": "1"}, "to": {"net": "N1_TH"}, "via": ["R"]},
            {"from": {"designator": "U1", "pin": "99"}, "to": {"net": "N1_TH"}, "via": ["R"]},
            {"from": {"net": "NOPE"}, "to": {"net": "N1_TH"}, "via": ["R"]},
            {"from": "N1_DC", "to": {"net": "N1_TH"}, "via": ["R"]},
        ):
            r = evaluate(assertion("topology_path", params), self.ctx)
            self.assertEqual(r.verdict, Verdict.ERROR, f"应报错: {params}")

    def test_floating_pin_is_error(self):
        """悬空引脚无法参与拓扑判定，必须 ERROR 而不是判 FAIL。"""
        floating = self.ctx.netlist.floating_pins()
        self.assertTrue(floating, "案例应存在悬空引脚")
        des, pin, _ = floating[0]
        r = evaluate(
            assertion(
                "topology_path",
                {"from": {"designator": des, "pin": pin}, "to": {"net": "N1_TH"}, "via": ["R"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.ERROR)
        self.assertIn("悬空", r.note)

    def test_bad_max_hops_is_error(self):
        for bad in (0, -1, "8", True):
            r = evaluate(
                assertion(
                    "topology_path",
                    {"from": {"net": "N1_DC"}, "to": {"net": "N1_TH"}, "via": ["R"], "max_hops": bad},
                ),
                self.ctx,
            )
            self.assertEqual(r.verdict, Verdict.ERROR, f"max_hops={bad!r} 应报错")


class TestTopologyIsolatedEvaluator(unittest.TestCase):
    """topology_isolated 求值器：重点是绕路陷阱。"""

    def setUp(self):
        self.ctx = make_ctx()

    def test_direct_short_detected(self):
        """两端同网即直接短接，必须 FAIL。"""
        r = evaluate(
            assertion(
                "topology_isolated",
                {"from": {"net": "N1_TH"}, "to": {"net": "N1_TH"}, "via": ["R"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("短接", r.violations[0].actual + r.violations[0].detail)

    def test_allow_same_net(self):
        r = evaluate(
            assertion(
                "topology_isolated",
                {
                    "from": {"net": "N1_TH"},
                    "to": {"net": "N1_TH"},
                    "via": ["R"],
                    "allow_same_net": True,
                },
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_existing_path_fails(self):
        r = evaluate(
            assertion(
                "topology_isolated",
                {"from": {"net": "N1_TH"}, "to": {"net": "N1_DC"}, "via": ["R"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("R2", r.violations[0].actual)

    def test_ground_detour_is_reported_not_hidden(self):
        """不排除 GND 时 VBUS/VCC 经地网络连通——这是建模边界，不是设计缺陷。

        断言必须 FAIL（确实存在通路），同时证据要让人看得出是绕路。
        """
        r = evaluate(
            assertion(
                "topology_isolated",
                {"from": {"net": "VBUS"}, "to": {"net": "VCC"}, "via": ["R", "C"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("GND", r.violations[0].actual)

    def test_excluding_ground_passes_with_caveat(self):
        """排除 GND 后通过，但必须提示仍可达其它网络，防止过度解读。"""
        r = evaluate(
            assertion(
                "topology_isolated",
                {
                    "from": {"net": "VBUS"},
                    "to": {"net": "VCC"},
                    "via": ["R", "C"],
                    "exclude_nets": ["GND"],
                },
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertTrue(r.note, "通过时必须给出建模边界提示")

    def test_caveat_always_present_on_pass(self):
        """通过时必须无条件给出建模边界提示——排除网络不等于电气隔离。

        CC1/CC2 排除 GND 后确实无任何可达网络，但「电气上完全独立」仍需人工确认，
        因此提示不能因为搜索结果为空而省略。
        """
        r = evaluate(
            assertion(
                "topology_isolated",
                {"from": {"net": "CC1"}, "to": {"net": "CC2"}, "via": ["R"], "exclude_nets": ["GND"]},
            ),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("电气", r.note)
        self.assertIn("GND", r.note, "应点明被排除的网络在电气上依然存在")


CASE4 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "ldo-3v3-min")
NETLIST4 = os.path.join(CASE4, "export", "ldo-3v3-min-netlist.net")
EXPORT4 = os.path.join(CASE4, "export")


class TestViaThroughMultinetDevice(unittest.TestCase):
    """via 只匹配到「跨接多个网络」的器件时，必须判 UNVERIFIABLE，不得判 FAIL。

    案例 4（ldo-3v3-min）的真实数据：U1（AMS1117-3.3）跨接 GND / 3V3 / VIN 三个网络。
    断言「VIN 必须经 U1 连到 3V3」在旧行为下会被判 FAIL——把「引擎无法穿越 IC」
    误报成「板子没有这条通路」。本组测试锁死降级行为，同时守住两条边界：

    - via 里只要还有可穿越的边，就不得降级（否则会掩盖真实缺陷）；
    - via 完全匹配不到任何器件时，仍必须 FAIL（板上根本没有这类器件）。
    """

    @classmethod
    def setUpClass(cls):
        cls.ctx = Context(case_dir=CASE4, netlist_path=NETLIST4, export_dir=EXPORT4)
        cls.nl = load_netlist(NETLIST4)
        cls.topo = build_topology(cls.nl)

    def test_u1_is_recorded_as_multinet_and_not_an_edge(self):
        self.assertIn("U1", self.topo.multinet)
        self.assertEqual(self.topo.multinet["U1"], ["3V3", "GND", "VIN"])
        self.assertNotIn("U1", {e.designator for e in self.topo.edges})
        self.assertIn("U1", self.topo.untraversable)

    def test_blocked_reason_only_for_multinet_via(self):
        self.assertIsNotNone(via_blocked_by_multinet(self.topo, ["U1"]))
        self.assertIsNone(via_blocked_by_multinet(self.topo, ["R"]))
        self.assertIsNone(via_blocked_by_multinet(self.topo, ["C", "L", "D"]))

    def test_path_via_ic_is_unverifiable(self):
        r = evaluate(
            assertion("topology_path", {"from": {"net": "VIN"}, "to": {"net": "3V3"}, "via": ["U1"]}),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("多引脚", r.note)
        self.assertIn("U1", r.note)

    def test_isolated_via_ic_is_unverifiable(self):
        r = evaluate(
            assertion("topology_isolated", {"from": {"net": "VIN"}, "to": {"net": "3V3"}, "via": ["U1"]}),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("多引脚", r.note)

    def test_mixed_via_with_traversable_edges_still_fails(self):
        """via 同时含可穿越器件时不得降级：R 边存在但走不通，必须 FAIL。"""
        r = evaluate(
            assertion("topology_path", {"from": {"net": "VIN"}, "to": {"net": "3V3"}, "via": ["R", "U1"]}),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_via_absent_device_still_fails(self):
        """板上根本没有该类器件时必须 FAIL（不是无法判定）。"""
        r = evaluate(
            assertion("topology_path", {"from": {"net": "VIN"}, "to": {"net": "3V3"}, "via": ["L"]}),
            self.ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)

        # 批次 AT：via 为 dict 等非列表容器时按 _token_list 归一口径处理，不得在 _allowed_edges 中过滤掉全部边
        from types import SimpleNamespace as _NS_at

        def _mkc_at(des, pairs):
            pins = {str(i): _NS_at(net=n, number=str(i)) for i, n in enumerate(pairs, 1)}
            return _NS_at(designator=des, pins=pins)

        _nl_at = _NS_at(components={
            "r1": _mkc_at("R1", ["NA", "NB"]),
            "r2": _mkc_at("R2", ["NB", "NC"]),
            "u1": _mkc_at("U1", ["NA", "NB", "NC"]),
        })
        _topo_at = build_topology(_nl_at)
        _p_empty = find_path(_topo_at, "NA", "NC", via=[])
        _p_dict = find_path(_topo_at, "NA", "NC", via={"R": 1})  # type: ignore[arg-type]
        self.assertTrue(_p_empty.found)
        self.assertEqual(_p_dict.found, _p_empty.found)
        self.assertEqual(len(_p_dict.path or []), len(_p_empty.path or []))
        self.assertEqual(reachable(_topo_at, "NA", via=[]), reachable(_topo_at, "NA", via={"R": 1}))  # type: ignore[arg-type]
        self.assertIsNone(via_blocked_by_multinet(_topo_at, via={"U": 1}))  # type: ignore[arg-type]
        self.assertTrue(matches_via("R1", "R"))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
