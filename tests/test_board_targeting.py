"""多板 / 多原理图工程的定向判定（`params.pcb_name` / `params.sch_name`）。

背景：赛事官方「六层板 AI 设计示例」工程里同时放了两块板（2 层的 `PCB1` 与 6 层的
`USB Display`）和两张原理图。板级 / 图页级断言此前一律遍历**全部**对象，
`pcb_stackup(copper_layers=6)` 会被 2 层那块板拖成 FAIL，图页级断言也会因另一张
原理图的空图页降级为 UNVERIFIABLE。

这两个参数只做「指明判定对象」，缺省行为与改动前完全一致。
"""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.evaluators import _pcb_records, _sch_pages  # noqa: E402

def _a(kind: str, params: dict) -> Assertion:
    return Assertion(id="T-1", kind=kind, description="测试断言", params=params)

def _ev():
    return SimpleNamespace(
        pcb={"pcbs": [
            {"name": "PCB1", "uuid": "u-1", "ready": True, "copperLayerCount": 2},
            {"name": "USB Display", "uuid": "u-2", "ready": True, "copperLayerCount": 6},
        ]},
        sch={"pages": [
            {"name": "01 USB and CC", "schematic": "USB Display", "ready": True,
             "wait": {"ok": True, "timeout": False}},
            {"name": "P1", "schematic": "Schematic1", "ready": True,
             "wait": {"ok": True, "timeout": False}},
        ]},
    )

class TestPcbTargeting(unittest.TestCase):
    def test_default_keeps_all_boards(self):
        pcbs, res = _pcb_records(_a("pcb_stackup", {}), _ev())
        self.assertIsNone(res)
        self.assertEqual([b["name"] for b in pcbs], ["PCB1", "USB Display"])

    def test_pcb_name_selects_single_board(self):
        pcbs, res = _pcb_records(_a("pcb_stackup", {"pcb_name": "USB Display"}), _ev())
        self.assertIsNone(res)
        self.assertEqual([b["name"] for b in pcbs], ["USB Display"])

    def test_unknown_pcb_name_is_unverifiable_and_lists_candidates(self):
        pcbs, res = _pcb_records(_a("pcb_stackup", {"pcb_name": "不存在"}), _ev())
        self.assertIsNone(pcbs)
        self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("PCB1", res.note)
        self.assertIn("USB Display", res.note)

    def test_blank_pcb_name_is_error(self):
        pcbs, res = _pcb_records(_a("pcb_stackup", {"pcb_name": "   "}), _ev())
        self.assertIsNone(pcbs)
        self.assertEqual(res.verdict, Verdict.ERROR)

class TestSchematicTargeting(unittest.TestCase):
    def test_default_keeps_all_pages(self):
        pages, res = _sch_pages(_a("sch_erc_clean", {}), _ev())
        self.assertIsNone(res)
        self.assertEqual(len(pages), 2)

    def test_sch_name_selects_pages_of_one_schematic(self):
        pages, res = _sch_pages(_a("sch_erc_clean", {"sch_name": "USB Display"}), _ev())
        self.assertIsNone(res)
        self.assertEqual([p["name"] for p in pages], ["01 USB and CC"])

    def test_unknown_sch_name_is_unverifiable(self):
        pages, res = _sch_pages(_a("sch_erc_clean", {"sch_name": "没有这张图"}), _ev())
        self.assertIsNone(pages)
        self.assertEqual(res.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("Schematic1", res.note)

if __name__ == "__main__":
    unittest.main()
