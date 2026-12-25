"""生产数据与网表类断言（`evaluators_production.py`）的测试。

为什么全部注入伪造证据
----------------------
断言判定的正确性取决于「证据结构 → 结论」的映射，与 CLI 是否可用无关。
真实 CLI 的端到端能力由 `cases/prompt-badge-4layer` 的归档证据承担
（该案例用 `assertboard runtime` 现场采集，证据随仓库归档）。

本模块必须守住的三条纪律：
1. **证据缺失一律 UNVERIFIABLE**，绝不当作通过 —— 包括探针失败、字段缺失、
   明细未保留、接口报错、`failedItems>0`；
2. **口径差必须显式表达**：豁免（U6 / Netlist Error）写在断言参数里，
   严格口径与豁免口径两条断言并存；
3. **图层解析以叠层为权威**：`getAllLayers` 对内外层一律报 `SIGNAL`，
   不得用它判断内外层（实测曾把 In2 错解析成底层铜层）。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.engine import build_context, run_case  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evaluators_production import PRODUCTION_KINDS  # noqa: E402
from assertboard.evidence import runtime as rt  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402

BOARD_INFO = (
    "工程标题: \t\tprompt-badge-4layer\n"
    "板子尺寸: \t\t3800mil x 1950mil\n"
    "层: \t\t总计 24, 铜箔层 4\n"
    "元件: \t\t总计 295,顶层 294,底层 1\n"
    "网络: \t\t总计 74, 未布线 0\n"
)


# --------------------------------------------------------------------------
# 构造器
# --------------------------------------------------------------------------


def assertion(kind: str, params: dict | None = None) -> Assertion:
    return Assertion.from_dict(
        {"id": "T-P", "kind": kind, "description": "测试", "params": params or {}}
    )


def stackup_layers() -> list[dict]:
    """四层板叠层：Top / Inner1 / Inner2 / Bottom（zIndex 递增）。"""
    return [
        {"layerId": 3, "layerName": "Top Silkscreen Layer", "layerType": "TOP_SILK", "kind": "other", "zIndex": 1},
        {"layerId": 1, "layerName": "Top Layer", "layerType": "TOP", "kind": "copper", "zIndex": 1000},
        {"layerId": 15, "layerName": "Inner1", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1001},
        {"layerId": 16, "layerName": "Inner2", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1003},
        {"layerId": 2, "layerName": "Bottom Layer", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000},
    ]


def palette_layers() -> list[dict]:
    """`getAllLayers()` 的真实形态：内外层一律 `type: SIGNAL`，且列出未使用的 Inner3+。"""
    return [
        {"id": 1, "name": "Top Layer", "type": "SIGNAL"},
        {"id": 2, "name": "Bottom Layer", "type": "SIGNAL"},
        {"id": 15, "name": "Inner1", "type": "SIGNAL"},
        {"id": 16, "name": "Inner2", "type": "SIGNAL"},
        {"id": 17, "name": "Inner3", "type": "SIGNAL"},
    ]


def pours() -> list[dict]:
    return [
        {"layer": 1, "net": "GND", "pourName": "AUTO_GND_L1", "fill": "solid"},
        {"layer": 2, "net": "GND", "pourName": "AUTO_GND_L2", "fill": "solid"},
        {"layer": 15, "net": "GND", "pourName": "AUTO_GND_L15", "fill": "solid"},
        {"layer": 16, "net": "5V", "pourName": "AUTO_5V_L16", "fill": "solid"},
    ]


def led_table(rows: int, cols: int, prefix: str = "LED") -> dict:
    """造 rows×cols 的 LED 器件表：1 脚接行网络、2 脚接列网络。"""
    table: dict = {}
    n = 1
    for r in range(rows):
        for c in range(cols):
            table[f"{prefix}{n}"] = {
                "device": "NCD0402R1",
                "mpn": "NCD0402R1",
                "lcsc": "C130719",
                "footprint": "0402",
                "value": "",
                "partClass": "Extended Part",
                "pins": {"1": f"LROW{r}", "2": f"COL{c}"},
            }
            n += 1
    return table


def production(**over) -> dict:
    base = {
        "errors": {},
        "files": {
            "schNetlist": {"name": "sch.enet", "size": 985038},
            "pcbNetlist": {"name": "pcb.enet", "size": 741590},
            "schBom": {
                "name": "bom.csv",
                "size": 6510,
                "header": ["No.", "Quantity", "Designator", "Supplier Part"],
                "dataRows": 18,
                "quantitySum": 294,
                "rowsMissingLcsc": [],
            },
            "pcbBom": {
                "name": "pcbom.csv",
                "size": 6586,
                "header": ["No.", "Quantity", "Designator", "Supplier Part"],
                "dataRows": 19,
                "quantitySum": 295,
                "rowsMissingLcsc": ["U6"],
            },
            "pnp": {"name": "pnp.csv", "size": 127988, "header": ["Designator"], "dataRows": 295},
            "gerber": {"name": "gerber", "size": 513024},
            "pcbInfo": {"name": "info", "size": 727},
        },
        "board": {
            "pcbInfoText": BOARD_INFO,
            "pours": pours(),
            "layers": palette_layers(),
            "netNames": ["GND", "5V"],
            "pcbComponentPrimitives": 295,
            "pcbOnlyComponents": {
                "U6": {"layer": 2, "footprint": "JLC-QRCODE-5x5", "pads": 0, "lcsc": ""}
            },
        },
        "sch": {
            "summary": {
                "components": 294,
                "pins": 1000,
                "nets": 74,
                "missingLcsc": [],
                "uniqueLcsc": ["C130719", "C3001172"],
                "emptyNetPins": {},
            },
            "table": {},
            "detailPrefixes": ["LED"],
        },
        "pcb": {
            "summary": {
                "components": 295,
                "pins": 1000,
                "nets": 74,
                "missingLcsc": ["U6"],
                "uniqueLcsc": ["C130719", "C3001172"],
            }
        },
        "diff": {
            "onlyInSchematic": [],
            "onlyInPcb": ["U6"],
            "pinDiffCount": 0,
            "pinDiffs": [],
        },
    }
    base.update(over)
    return base


def evidence(prod: dict | None = None, pcbs=None, library=None, available=True, reason=""):
    return rt.RuntimeEvidence(
        available=available,
        reason=reason,
        source="archived",
        cli="lceda-pro",
        cli_version="4.1.126",
        session_id="s-1",
        project_dir="x",
        project_sha256="hash",
        collected_at="2026-12-06T00:00:00",
        sch={"pages": []},
        pcb={"pcbs": pcbs if pcbs is not None else [{"uuid": "b", "name": "PCB1", "ready": True, "stackup": {"layers": stackup_layers(), "totalThickness": 66.68, "unit": "mil"}, "copperLayerCount": 4, "checkDetailed": {"state": "passed", "totalCount": 0, "failedItems": 0, "groups": [{"name": "Netlist Error", "count": 0}], "violations": []}}]},
        library=library or {"systemLib": "L", "devices": {}, "errors": {}},
        production=prod if prod is not None else production(),
    )


def make_ctx(ev=None) -> Context:
    tmp = tempfile.mkdtemp(prefix="assertboard-prod-")
    ctx = Context(case_dir=tmp, netlist_path="", export_dir=tmp)
    ctx._runtime = ev if ev is not None else evidence()
    ctx._runtime_loaded = True
    return ctx


def note_of(r) -> str:
    return r.note or r.evidence


# --------------------------------------------------------------------------
# 注册与规格
# --------------------------------------------------------------------------


class TestRegistration(unittest.TestCase):
    def test_all_production_kinds_registered(self):
        kinds = set(available_kinds())
        for k in PRODUCTION_KINDS:
            self.assertIn(k, kinds)

    def test_specs_and_param_types_cover(self):
        for k in PRODUCTION_KINDS:
            self.assertIn(k, KIND_SPECS, f"{k} 缺少规格")
            self.assertIn(k, PARAM_TYPES, f"{k} 缺少参数类型约束")

    def test_spec_examples_pass_type_check(self):
        for k in PRODUCTION_KINDS:
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(ex["kind"], k)
            self.assertEqual(check_param_types(k, ex.get("params") or {}), [], k)

    def test_no_production_kind_reads_repo_netlist(self):
        """这些断言必须只读运行时证据：否则外部工程案例会误判。"""
        import inspect

        from assertboard import evaluators as E

        for k in PRODUCTION_KINDS:
            src = inspect.getsource(E._EVALUATORS[k])
            self.assertNotIn("ctx.netlist", src, k)
            self.assertNotIn("ctx.topology(", src, k)


# --------------------------------------------------------------------------
# 证据缺失 → UNVERIFIABLE（绝不能 PASS）
# --------------------------------------------------------------------------


MINIMAL_PARAMS = {
    "runtime_board_size": {"width_mm": 96.5, "height_mm": 49.5},
    "runtime_component_count": {"side": "schematic", "count": 294},
    "netlist_source_consistency": {"allow_pcb_only": ["U6"]},
    "led_matrix_connectivity": {
        "prefix": "LED",
        "count": 4,
        "row_net_regex": r"^(?:L|R)?ROW(\d+)$",
        "col_net_regex": r"^COL(\d+)$",
        "rows": 2,
        "cols": 2,
    },
    "pcb_pour_net": {"expect": [{"layer": "In1", "net": "GND"}]},
    "manufacture_files_nonempty": {"required": ["gerber"]},
    "bom_quantity_matches_components": {"bom": "pcbBom", "side": "pcb"},
    "key_part_present": {"parts": [{"designator": "U1"}]},
    "lcsc_coverage": {"side": "schematic"},
    "nets_all_routed": {"max_unrouted": 0},
    "pcb_drc_groups": {"ignore_groups": []},
    "runtime_lcsc_reselection": {},
}


class TestEvidenceMissing(unittest.TestCase):
    def test_runtime_unavailable_is_unverifiable(self):
        ctx = make_ctx(evidence(available=False, reason="CLI 不在 PATH"))
        for kind, params in MINIMAL_PARAMS.items():
            r = evaluate(assertion(kind, params), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, kind)
            self.assertIn("未取得运行时证据", note_of(r), kind)

    def test_probe_failed_is_unverifiable(self):
        prod = production()
        prod["errors"] = {"__probe__": "invoke 超时"}
        ctx = make_ctx(evidence(prod))
        for kind, params in MINIMAL_PARAMS.items():
            if kind == "pcb_drc_groups":
                # 这一类只读 PCB 探针的 checkDetailed，与生产探针无关：不应被牵连
                continue
            r = evaluate(assertion(kind, params), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, kind)
            self.assertIn("没有生产数据", note_of(r), kind)

    def test_missing_sub_evidence_is_unverifiable(self):
        """字段缺失（探针部分失败）时不得当作通过。"""
        cases = {
            "runtime_board_size": ({"board": {}}, "板子尺寸"),
            "runtime_component_count": ({"sch": None}, "网表摘要"),
            "netlist_source_consistency": ({"diff": None}, "差异"),
            "pcb_pour_net": ({"board": {"pours": None}}, "覆铜"),
            "bom_quantity_matches_components": ({"files": {}}, "导出记录"),
            "key_part_present": ({"sch": {"summary": {}, "table": {}}}, "器件表"),
            "lcsc_coverage": ({"sch": None}, "网表摘要"),
            "nets_all_routed": ({"board": {"pcbInfoText": "没有尺寸行"}}, "未布线"),
        }
        for kind, (over, expect) in cases.items():
            prod = production()
            prod.update(over)
            ctx = make_ctx(evidence(prod))
            r = evaluate(assertion(kind, MINIMAL_PARAMS[kind]), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, kind)
            self.assertIn(expect, note_of(r), kind)

    def test_led_without_pin_detail_is_unverifiable(self):
        prod = production()
        prod["sch"]["table"] = {
            "LED1": {"lcsc": "C130719", "pinCount": 2, "pinDetail": False},
            "LED2": {"lcsc": "C130719", "pinCount": 2, "pinDetail": False},
        }
        ctx = make_ctx(evidence(prod))
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("production_detail_prefixes", note_of(r))


# --------------------------------------------------------------------------
# 逐类判定
# --------------------------------------------------------------------------


class TestBoardSize(unittest.TestCase):
    def test_pass_within_tolerance(self):
        r = evaluate(assertion("runtime_board_size", {"width_mm": 96.5, "height_mm": 49.5, "tolerance_mm": 0.05}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("96.52mm x 49.53mm", r.evidence)
        # 板信息里的尺寸文本被截断/写成 "." 时，不得按数字解析异常报 ERROR
        prod = production()
        prod["board"]["pcbInfoText"] = "板子尺寸: . mil x 1950mil"
        r_bad = evaluate(
            assertion("runtime_board_size", {"width_mm": 96.5, "height_mm": 49.5}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        self.assertIn("板子尺寸", r_bad.note)
        # 总位数过大溢出成 inf 或 0 尺寸的数字，不是有效物理尺寸
        for bad_text in ("板子尺寸: " + "9" * 400 + " mil x 1950mil", "板子尺寸: 0 mil x 1950mil"):
            prod = production()
            prod["board"]["pcbInfoText"] = bad_text
            r_num = evaluate(
                assertion("runtime_board_size", {"width_mm": 96.5, "height_mm": 49.5}),
                make_ctx(evidence(prod)),
            )
            self.assertEqual(r_num.verdict, Verdict.UNVERIFIABLE, r_num.note)
            self.assertIn("数值无效", r_num.note)

    def test_fail_outside_tolerance(self):
        r = evaluate(assertion("runtime_board_size", {"width_mm": 100.0, "height_mm": 49.5}), make_ctx())
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(r.violations)


class TestComponentCount(unittest.TestCase):
    def test_schematic_and_pcb(self):
        ctx = make_ctx()
        self.assertEqual(
            evaluate(assertion("runtime_component_count", {"side": "schematic", "count": 294}), ctx).verdict,
            Verdict.PASS,
        )
        self.assertEqual(
            evaluate(assertion("runtime_component_count", {"side": "pcb", "count": 295}), ctx).verdict,
            Verdict.PASS,
        )
        r = evaluate(assertion("runtime_component_count", {"side": "pcb", "count": 294}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        prod = production()
        prod["sch"]["summary"]["components"] = -1
        r_bad = evaluate(
            assertion("runtime_component_count", {"side": "schematic", "count": 0, "tolerance": 1}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        self.assertIn("负数", r_bad.note)


class TestNetlistSourceConsistency(unittest.TestCase):
    def test_exempt_pcb_only_passes(self):
        r = evaluate(assertion("netlist_source_consistency", {"allow_pcb_only": ["U6"], "max_pin_diffs": 0}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("已豁免 ['U6']", r.evidence)

    def test_unexempt_pcb_only_fails(self):
        r = evaluate(assertion("netlist_source_consistency", {"allow_pcb_only": [], "max_pin_diffs": 0}), make_ctx())
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "U6")

    def test_missing_diff_lists_is_unverifiable_not_pass(self):
        prod = production()
        prod["diff"] = {"onlyInSchematic": [], "onlyInPcb": [], "pinDiffCount": 0}
        r = evaluate(assertion("netlist_source_consistency", {}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("缺失或格式异常", r.note)

    def test_non_string_diff_member_is_unverifiable(self):
        prod = production()
        prod["diff"] = {
            "onlyInSchematic": [],
            "onlyInPcb": [{"designator": "U6"}],
            "pinDiffCount": 0,
            "pinDiffs": [],
        }
        r = evaluate(assertion("netlist_source_consistency", {}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)

    def test_pin_diff_fails_with_locator(self):
        prod = production()
        prod["diff"] = {
            "onlyInSchematic": [],
            "onlyInPcb": [],
            "pinDiffCount": 1,
            "pinDiffs": [{"designator": "R5", "kind": "net", "pin": "1", "sch": "VCC", "pcb": "GND"}],
        }
        r = evaluate(assertion("netlist_source_consistency", {"max_pin_diffs": 0}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertEqual((v.designator, v.pin, v.expected, v.actual), ("R5", "1", "VCC", "GND"))
        # 计数缺失、负数、或小于明细分条数都属于不可判定证据
        prod["diff"] = {"onlyInSchematic": [], "onlyInPcb": [], "pinDiffs": []}
        r = evaluate(assertion("netlist_source_consistency", {"max_pin_diffs": 0}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        prod["diff"] = {"onlyInSchematic": [], "onlyInPcb": [], "pinDiffCount": -1, "pinDiffs": []}
        r = evaluate(assertion("netlist_source_consistency", {"max_pin_diffs": 0}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        prod["diff"] = {
            "onlyInSchematic": [],
            "onlyInPcb": [],
            "pinDiffCount": 0,
            "pinDiffs": [{"designator": "R5", "kind": "net", "pin": "1", "sch": "VCC", "pcb": "GND"}],
        }
        r = evaluate(assertion("netlist_source_consistency", {"max_pin_diffs": 0}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)


class TestLedMatrix(unittest.TestCase):
    def _ctx(self, table: dict):
        prod = production()
        prod["sch"]["table"] = table
        prod["sch"]["summary"]["components"] = len(table)
        return make_ctx(evidence(prod))

    def test_complete_matrix_passes(self):
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), self._ctx(led_table(2, 2)))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("组合 4 个", r.evidence)

    def test_duplicate_cell_fails(self):
        table = led_table(2, 2)
        table["LED4"]["pins"] = {"1": "LROW0", "2": "COL0"}  # 与 LED1 同格
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), self._ctx(table))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any("只对应一颗灯" in v.expected for v in r.violations))
        self.assertTrue(any("同一行列交点" in v.detail for v in r.violations))

    def test_missing_cell_fails(self):
        table = led_table(2, 2)
        del table["LED4"]
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), self._ctx(table))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any("缺" in v.actual or "缺失" in v.detail for v in r.violations))

    def test_floating_pin_fails(self):
        table = led_table(2, 2)
        table["LED1"]["pins"]["2"] = ""
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), self._ctx(table))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.actual == "悬空" for v in r.violations))

    def test_wrong_pin_count_fails(self):
        table = led_table(2, 2)
        table["LED1"]["pins"] = {"1": "LROW0"}
        r = evaluate(assertion("led_matrix_connectivity", MINIMAL_PARAMS["led_matrix_connectivity"]), self._ctx(table))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any("引脚数" in v.detail for v in r.violations))

    def test_huge_rows_cols_does_not_materialize_full_grid(self):
        params = {**MINIMAL_PARAMS["led_matrix_connectivity"], "rows": 10**9, "cols": 10**9}
        r = evaluate(assertion("led_matrix_connectivity", params), self._ctx(led_table(2, 2)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertTrue(any(v.actual == f"缺 {10**18 - 4} 个" for v in r.violations), r.violations)
        self.assertTrue(any("(行0,列2)" in v.detail for v in r.violations), r.violations)


class TestPourNet(unittest.TestCase):
    def test_alias_resolves_via_stackup_not_palette(self):
        """In2 必须解析到 Inner2（id=16），不能被 getAllLayers 的 SIGNAL 误导到底层。"""
        r = evaluate(
            assertion(
                "pcb_pour_net",
                {
                    "expect": [
                        {"layer": "L1", "net": "GND"},
                        {"layer": "In1", "net": "GND"},
                        {"layer": "In2", "net": "5V"},
                        {"layer": "L4", "net": "GND"},
                    ]
                },
            ),
            make_ctx(),
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.evidence)
        self.assertIn("In2(id=16):5V", r.evidence)

    def test_wrong_net_fails(self):
        r = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "In2", "net": "GND"}]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].net, "5V")

    def test_layer_without_pour_fails(self):
        prod = production()
        prod["board"]["pours"] = [p for p in pours() if p["layer"] != 16]
        r = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "In2", "net": "5V"}]}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("没有覆铜", r.violations[0].actual)

    def test_unused_palette_layer_is_unverifiable(self):
        """Inner3 在图层清单里但不在叠层里：不得判 FAIL（不是板子缺陷）。"""
        r = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "Inner3", "net": "GND"}]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("不在当前叠层里", note_of(r))

    def test_unknown_layer_is_unverifiable(self):
        r = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "Nope", "net": "GND"}]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        # 叠层证据损坏时不得静默退回图层清单继续解析
        ev = evidence(pcbs=[{"uuid": "b", "name": "PCB1", "ready": True, "stackup": {"__error": "boom"}}])
        r_bad = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "L1", "net": "GND"}]}), make_ctx(ev))
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        self.assertIn("叠层读取失败", r_bad.note)
        bad_layers = evidence(pcbs=[{"uuid": "b", "name": "PCB1", "ready": True,
                                    "stackup": {"layers": [{"layerId": 1, "kind": "copper", "zIndex": 1000},
                                                           {"layerId": 1, "kind": "copper", "zIndex": 9000}]}}])
        r_dup = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "L1", "net": "GND"}]}), make_ctx(bad_layers))
        self.assertEqual(r_dup.verdict, Verdict.UNVERIFIABLE, r_dup.note)
        self.assertIn("layerId", r_dup.note)
        bad_count = evidence(pcbs=[{"uuid": "b", "name": "PCB1", "ready": True, "copperLayerCount": 4,
                                    "stackup": {"layers": [
                                        {"layerId": 1, "kind": "copper", "zIndex": 1000},
                                        {"layerId": 2, "kind": "copper", "zIndex": 9000},
                                    ]}}])
        r_count = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "L1", "net": "GND"}]}), make_ctx(bad_count))
        self.assertEqual(r_count.verdict, Verdict.UNVERIFIABLE, r_count.note)
        self.assertIn("copperLayerCount", r_count.note)
        # 叠层里明确是非铜层（丝印/介质）时，不能当铜层去判“无覆铜”缺陷
        r_non_copper = evaluate(
            assertion("pcb_pour_net", {"expect": [{"layer": "Top Silkscreen Layer", "net": "GND"}]}),
            make_ctx(),
        )
        self.assertEqual(r_non_copper.verdict, Verdict.UNVERIFIABLE, r_non_copper.note)
        self.assertIn("不是铜层", r_non_copper.note)
        # ev.pcb 容器本身损坏时不得静默退回源码图层清单
        ev_str = evidence()
        ev_str.pcb = "corrupted"
        r_container = evaluate(
            assertion("pcb_pour_net", {"expect": [{"layer": "L1", "net": "GND"}]}),
            make_ctx(ev_str),
        )
        self.assertEqual(r_container.verdict, Verdict.UNVERIFIABLE, r_container.note)
        self.assertIn("pcb 容器格式异常", r_container.note)

    def test_six_layer_aliases_map_by_physical_z_index(self):
        """六层板上 L4 必须映射到第 4 层铜 Inner3（id=17），绝不能误映射到底层（id=2）；L6 映射到 Bottom。"""
        six_stackup = [
            {"layerId": 1, "layerName": "Top Layer", "layerType": "TOP", "kind": "copper", "zIndex": 1000},
            {"layerId": 15, "layerName": "Inner1", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1001},
            {"layerId": 16, "layerName": "Inner2", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1002},
            {"layerId": 17, "layerName": "Inner3", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1003},
            {"layerId": 18, "layerName": "Inner4", "layerType": "SIGNAL", "kind": "copper", "zIndex": 1004},
            {"layerId": 2, "layerName": "Bottom Layer", "layerType": "BOTTOM", "kind": "copper", "zIndex": 9000},
        ]
        prod = production()
        prod["board"]["pours"] = [
            {"layer": 1, "net": "GND", "pourName": "P1", "fill": "solid"},
            {"layer": 15, "net": "GND", "pourName": "P2", "fill": "solid"},
            {"layer": 17, "net": "3V3", "pourName": "P4", "fill": "solid"},
            {"layer": 18, "net": "5V", "pourName": "P5", "fill": "solid"},
            {"layer": 2, "net": "GND", "pourName": "P6", "fill": "solid"},
        ]
        ev = evidence(prod)
        ev.pcb["pcbs"][0]["copperLayerCount"] = 6
        ev.pcb["pcbs"][0]["stackup"]["layers"] = six_stackup
        ctx = make_ctx(ev)

        r_ok = evaluate(
            assertion(
                "pcb_pour_net",
                {
                    "expect": [
                        {"layer": "L1", "net": "GND"},
                        {"layer": "L2", "net": "GND"},
                        {"layer": "In3", "net": "3V3"},
                        {"layer": "L4", "net": "3V3"},
                        {"layer": "L5", "net": "5V"},
                        {"layer": "L6", "net": "GND"},
                    ]
                },
            ),
            ctx,
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS)

        # L4 实际为 3V3（Inner3），要求 GND 必须 FAIL，不能因为 Bottom 是 GND 而误判通过
        r_l4_fail = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "L4", "net": "GND"}]}), ctx)
        self.assertEqual(r_l4_fail.verdict, Verdict.FAIL)

        # 超出 6 层的 L8 必须返回 UNVERIFIABLE，不能落到 Bottom
        r_l8 = evaluate(assertion("pcb_pour_net", {"expect": [{"layer": "L8", "net": "GND"}]}), ctx)
        self.assertEqual(r_l8.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("只有 6 层铜", note_of(r_l8))


class TestManufactureFiles(unittest.TestCase):
    def test_all_present_passes(self):
        r = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber", "pcbBom", "pnp"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_missing_file_fails_with_reason(self):
        prod = production()
        prod["files"].pop("gerber")
        prod["errors"]["gerber"] = "getGerberFile 返回 undefined"
        r = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("getGerberFile", r.violations[0].detail)

    def test_empty_file_fails(self):
        prod = production()
        prod["files"]["gerber"]["size"] = 0
        r = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"], "min_bytes": 1}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        # 负文件大小是畸形证据，不应按“空文件”判 FAIL
        prod = production()
        prod["files"]["gerber"]["size"] = -5
        r_neg = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod)))
        self.assertEqual(r_neg.verdict, Verdict.UNVERIFIABLE, r_neg.note)
        self.assertIn("负数", r_neg.note)
        # 整个 files 字段缺失属于证据缺失，不能误判成“文件未生成”缺陷
        prod = production()
        prod.pop("files")
        r_no_files = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod)))
        self.assertEqual(r_no_files.verdict, Verdict.UNVERIFIABLE, r_no_files.note)
        self.assertIn("文件清单", r_no_files.note)
        # size 缺失、空字符串、或文件记录本身非对象都属于证据异常 → UNVERIFIABLE，不能当成 0 字节 FAIL
        for bad_size in (None, ""):
            prod_s = production()
            prod_s["files"]["gerber"]["size"] = bad_size
            r_s = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod_s)))
            self.assertEqual(r_s.verdict, Verdict.UNVERIFIABLE, r_s.note)
            self.assertIn("size", r_s.note)
        prod_del = production()
        prod_del["files"]["gerber"].pop("size")
        r_del = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod_del)))
        self.assertEqual(r_del.verdict, Verdict.UNVERIFIABLE, r_del.note)
        prod_rec = production()
        prod_rec["files"]["gerber"] = "corrupted"
        r_rec = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod_rec)))
        self.assertEqual(r_rec.verdict, Verdict.UNVERIFIABLE, r_rec.note)
        prod_errs = production()
        prod_errs["errors"] = "corrupted-errors"
        r_errs = evaluate(assertion("manufacture_files_nonempty", {"required": ["gerber"]}), make_ctx(evidence(prod_errs)))
        self.assertEqual(r_errs.verdict, Verdict.UNVERIFIABLE, r_errs.note)
        self.assertIn("errors", r_errs.note)


class TestBomQuantity(unittest.TestCase):
    def test_grouped_bom_matches_component_count(self):
        r = evaluate(assertion("bom_quantity_matches_components", {"bom": "pcbBom", "side": "pcb"}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("19 行（分组）", r.evidence)
        self.assertIn("数量合计 295", r.evidence)

    def test_mismatch_fails(self):
        prod = production()
        prod["files"]["pcbBom"]["quantitySum"] = 294
        r = evaluate(assertion("bom_quantity_matches_components", {"bom": "pcbBom", "side": "pcb"}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)

    def test_zero_quantity_and_zero_components_is_unverifiable(self):
        prod = production()
        prod["files"]["pcbBom"]["quantitySum"] = 0
        prod["pcb"]["summary"]["components"] = 0
        r = evaluate(
            assertion("bom_quantity_matches_components", {"bom": "pcbBom", "side": "pcb"}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("均为 0", r.note)
        # 负数量（损坏证据）不能因与负器件数相等而判 PASS
        prod["files"]["pcbBom"]["quantitySum"] = -5
        prod["pcb"]["summary"]["components"] = -5
        r_neg = evaluate(
            assertion("bom_quantity_matches_components", {"bom": "pcbBom", "side": "pcb"}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r_neg.verdict, Verdict.UNVERIFIABLE, r_neg.note)
        self.assertIn("负数", r_neg.note)

    def test_no_quantity_column_is_unverifiable(self):
        prod = production()
        prod["files"]["pcbBom"].pop("quantitySum")
        r = evaluate(assertion("bom_quantity_matches_components", {"bom": "pcbBom", "side": "pcb"}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestKeyPart(unittest.TestCase):
    def _ctx(self, table: dict):
        prod = production()
        prod["sch"]["table"] = table
        return make_ctx(evidence(prod))

    def test_match_passes(self):
        table = {"U1": {"mpn": "CH32V203C8T6", "lcsc": "C3001172", "footprint": "LQFP-48(7x7)"}}
        r = evaluate(
            assertion("key_part_present", {"parts": [{"designator": "U1", "mpn": "CH32V203C8T6", "lcsc": "C3001172", "footprint": "LQFP-48(7x7)"}]}),
            self._ctx(table),
        )
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_wrong_footprint_fails(self):
        table = {"U1": {"mpn": "CH32V203C8T6", "lcsc": "C3001172", "footprint": "LQFP-64"}}
        r = evaluate(
            assertion("key_part_present", {"parts": [{"designator": "U1", "footprint": "LQFP-48(7x7)"}]}),
            self._ctx(table),
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("footprint", r.violations[0].expected)

    def test_missing_part_fails(self):
        table = {"U1": {"mpn": "CH32V203C8T6", "lcsc": "C3001172"}}
        r = evaluate(assertion("key_part_present", {"parts": [{"designator": "U9"}]}), self._ctx(table))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "U9")

    def test_designator_is_trimmed_before_lookup(self):
        table = {"U1": {"mpn": "CH32V203C8T6"}}
        r = evaluate(
            assertion("key_part_present", {"parts": [{"designator": " U1 ", "mpn": "CH32V203C8T6"}]}),
            self._ctx(table),
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.note)

    def test_empty_table_is_unverifiable(self):
        """器件表整个缺失时不得判「关键器件缺失」——那是证据缺失，不是板子缺陷。"""
        r = evaluate(assertion("key_part_present", {"parts": [{"designator": "U1"}]}), self._ctx({}))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestLcscCoverage(unittest.TestCase):
    def test_schematic_all_covered_passes(self):
        r = evaluate(assertion("lcsc_coverage", {"side": "schematic", "require_all": True}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_pcb_strict_fails_on_u6(self):
        r = evaluate(assertion("lcsc_coverage", {"side": "pcb", "require_all": True}), make_ctx())
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "U6")

    def test_pcb_exempt_passes(self):
        r = evaluate(assertion("lcsc_coverage", {"side": "pcb", "require_all": True, "ignore_designators": ["U6"]}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("已豁免 ['U6']", r.evidence)

    def test_library_hit_and_miss(self):
        lib = {
            "systemLib": "0819f05c",
            "devices": {"C130719": {"otherProperty": {}}, "C3001172": {"otherProperty": {}}},
            "errors": {},
        }
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_in_library": True}),
            make_ctx(evidence(library=lib)),
        )
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("命中 2/2", r.evidence)

        lib["devices"].pop("C3001172")
        lib["errors"]["C3001172"] = "NOT_FOUND"
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_in_library": True}),
            make_ctx(evidence(library=lib)),
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("NOT_FOUND", r.violations[0].detail)
        # 库查询返回非对象值时不能当成“命中”
        bad_lib = {"systemLib": "0819f05c", "devices": {"C130719": "bad", "C3001172": {}}, "errors": {}}
        r_bad = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_in_library": True}),
            make_ctx(evidence(library=bad_lib)),
        )
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        self.assertIn("格式异常", r_bad.note)

    def test_zero_components_is_unverifiable_not_pass(self):
        prod = production()
        prod["sch"]["summary"]["components"] = 0
        prod["sch"]["summary"]["missingLcsc"] = []
        prod["sch"]["summary"]["uniqueLcsc"] = []
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_all": True}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("数量为 0", r.note)
        # 负数器件数同样是无效证据，不能因缺编号清单为空而放行
        prod_neg = production()
        prod_neg["sch"]["summary"]["components"] = -1
        prod_neg["sch"]["summary"]["missingLcsc"] = []
        r_neg = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_all": True}),
            make_ctx(evidence(prod_neg)),
        )
        self.assertEqual(r_neg.verdict, Verdict.UNVERIFIABLE, r_neg.note)
        self.assertIn("负数", r_neg.note)

    def test_missing_lcsc_list_is_unverifiable_not_pass(self):
        prod = production()
        prod["sch"]["summary"].pop("missingLcsc", None)
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_all": True}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("缺编号清单", r.note)
        # 验收语义：require_all 关闭且 require_in_library 关闭（显式或默认省略 False）不得空转 PASS
        prod_miss = production()
        prod_miss["pcb"]["summary"]["components"] = 295
        prod_miss["pcb"]["summary"]["missingLcsc"] = ["U6"]
        for bad_p in (
            {"side": "pcb", "require_all": False, "require_in_library": False},
            {"side": "pcb", "require_all": False},
        ):
            r_vac = evaluate(assertion("lcsc_coverage", bad_p), make_ctx(evidence(prod_miss)))
            self.assertEqual(r_vac.verdict, Verdict.ERROR, r_vac.note)
            self.assertIn("require_all", r_vac.note)
            self.assertIn("不能同时为 False", r_vac.note)
        # 仍保留至少一项有效核对的组合不受影响
        r_only_missing = evaluate(
            assertion("lcsc_coverage", {"side": "pcb", "require_all": True, "require_in_library": False}),
            make_ctx(evidence(prod_miss)),
        )
        self.assertEqual(r_only_missing.verdict, Verdict.FAIL)
        r_lib_only = evaluate(
            assertion("lcsc_coverage", {"side": "pcb", "require_all": False, "require_in_library": True}),
            make_ctx(evidence(prod_miss)),
        )
        self.assertNotEqual(r_lib_only.verdict, Verdict.ERROR)
        # uniqueLcsc 为非 list 时不得按字符数误算或在 len() 上抛 TypeError
        for bad_unique, expected_cnt in (("C14663", 0), (123, 0), (["C130719", "C3001172"], 2)):
            prod_u = production()
            prod_u["sch"]["summary"]["missingLcsc"] = []
            prod_u["sch"]["summary"]["uniqueLcsc"] = bad_unique
            r_u = evaluate(
                assertion("lcsc_coverage", {"side": "schematic", "require_in_library": False}),
                make_ctx(evidence(prod_u)),
            )
            self.assertEqual(r_u.verdict, Verdict.PASS, r_u.note)
            self.assertIn(f"唯一立创编号 {expected_cnt} 个", r_u.evidence)

    def test_unique_lcsc_non_list_is_unverifiable(self):
        prod = production()
        prod["sch"]["summary"]["uniqueLcsc"] = "C14663"
        lib = {"systemLib": "0819f05c", "devices": {"C14663": {"otherProperty": {}}}, "errors": {}}
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_in_library": True}),
            make_ctx(evidence(prod, library=lib)),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("uniqueLcsc", r.note)

    def test_library_absent_is_unverifiable(self):
        r = evaluate(
            assertion("lcsc_coverage", {"side": "schematic", "require_in_library": True}),
            make_ctx(evidence(library={"systemLib": None, "devices": {}, "errors": {}})),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)


class TestNetsRouted(unittest.TestCase):
    def test_all_routed_passes(self):
        r = evaluate(assertion("nets_all_routed", {"max_unrouted": 0, "expected_nets": 74}), make_ctx())
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_zero_net_total_is_unverifiable_not_pass(self):
        prod = production()
        prod["board"]["pcbInfoText"] = BOARD_INFO.replace("总计 74", "总计 0")
        r = evaluate(
            assertion("nets_all_routed", {"max_unrouted": 0}),
            make_ctx(evidence(prod)),
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("没有可核对", r.note)

    def test_unrouted_fails(self):
        prod = production()
        prod["board"]["pcbInfoText"] = BOARD_INFO.replace("未布线 0", "未布线 3")
        r = evaluate(assertion("nets_all_routed", {"max_unrouted": 0}), make_ctx(evidence(prod)))
        self.assertEqual(r.verdict, Verdict.FAIL)
        # 未布线数大于网络总数属于自相矛盾的证据，不能因容差放宽而放行
        prod = production()
        prod["board"]["pcbInfoText"] = BOARD_INFO.replace("未布线 0", "未布线 99")
        r_bad = evaluate(assertion("nets_all_routed", {"max_unrouted": 100}), make_ctx(evidence(prod)))
        self.assertEqual(r_bad.verdict, Verdict.UNVERIFIABLE, r_bad.note)
        self.assertIn("自相矛盾", r_bad.note)

    def test_net_count_mismatch_fails(self):
        r = evaluate(assertion("nets_all_routed", {"expected_nets": 80}), make_ctx())
        self.assertEqual(r.verdict, Verdict.FAIL)


class TestDrcGroups(unittest.TestCase):
    def _pcb(self, **cd):
        base = {
            "state": "failed",
            "totalCount": 1,
            "failedItems": 0,
            "groups": [
                {"name": "Clearance Error", "count": 0},
                {"name": "Netlist Error", "count": 1},
            ],
            "violations": [{"ruleName": "Import Changes", "errorType": "Netlist Error", "explanation": "不一致"}],
        }
        base.update(cd)
        return [{"uuid": "b", "name": "PCB1", "ready": True, "stackup": {"layers": stackup_layers()}, "copperLayerCount": 4, "checkDetailed": base}]

    def test_empty_groups_is_unverifiable_not_pass(self):
        ev = evidence(pcbs=self._pcb(totalCount=0, failedItems=0, groups=[], violations=[]))
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("没有任何分组明细", r.note)

    def test_missing_groups_field_is_unverifiable(self):
        pcb = self._pcb()
        pcb[0]["checkDetailed"].pop("groups")
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.evidence)
        self.assertIn("缺失或格式异常", r.note)
        # 分组缺 count 或顶层缺 failedItems/totalCount 时不能默认按 0 放行
        pcb = self._pcb()
        pcb[0]["checkDetailed"]["groups"] = [{"name": "Clearance Error"}]
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("缺少违规计数", r.note)
        pcb = self._pcb()
        pcb[0]["checkDetailed"].pop("failedItems")
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("failedItems/totalCount", r.note)
        # state 缺失/未知或 failed 但全部分组为 0 时，不能当作通过
        pcb = self._pcb(state="")
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("DRC 状态", r.note)
        pcb = self._pcb(state="failed", totalCount=0, failedItems=0,
                        groups=[{"name": "Clearance Error", "count": 0}], violations=[])
        r = evaluate(assertion("pcb_drc_groups", {}), make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("自相矛盾", r.note)
        pcb = self._pcb(state="passed", totalCount=0, failedItems=0,
                        groups=[{"name": "Clearance Error", "count": 2}], violations=[])
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": ["Clearance Error"]}),
                     make_ctx(evidence(pcbs=pcb)))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE, r.note)
        self.assertIn("自相矛盾", r.note)

    def test_exempt_group_passes_with_note(self):
        ev = evidence(pcbs=self._pcb())
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": ["Netlist Error"]}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("已豁免", r.evidence)
        self.assertIn("需评审方确认", r.note)

    def test_non_exempt_group_fails(self):
        ev = evidence(pcbs=self._pcb(groups=[{"name": "Clearance Error", "count": 2}, {"name": "Netlist Error", "count": 1}]))
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": ["Netlist Error"]}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("Clearance Error", r.violations[0].actual)

    def test_failed_items_is_unverifiable(self):
        ev = evidence(pcbs=self._pcb(failedItems=2))
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": ["Netlist Error"]}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("failedItems", note_of(r))

    def test_api_error_is_unverifiable(self):
        ev = evidence(pcbs=self._pcb(__error="INCOMPLETE_RESULT"))
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": []}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("INCOMPLETE_RESULT", note_of(r))

    def test_no_groups_but_total_is_unverifiable(self):
        ev = evidence(pcbs=self._pcb(groups=[], totalCount=1))
        r = evaluate(assertion("pcb_drc_groups", {"ignore_groups": []}), make_ctx(ev))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        # 非空分组但计数全为 0、state=passed，而 totalCount>0：属于计数自相矛盾，不可判 PASS
        r_zero_groups = evaluate(
            assertion("pcb_drc_groups", {}),
            make_ctx(
                evidence(
                    pcbs=self._pcb(
                        state="passed",
                        totalCount=5,
                        failedItems=0,
                        groups=[{"name": "Clearance Error", "count": 0}],
                        violations=[],
                    )
                )
            ),
        )
        self.assertEqual(r_zero_groups.verdict, Verdict.UNVERIFIABLE, r_zero_groups.evidence)
        self.assertIn("totalCount=5", r_zero_groups.note)
        self.assertIn("矛盾", r_zero_groups.note)
        # 正常 0 违规分组仍判 PASS，豁免分组后的 PASS 口径不变
        r_clean = evaluate(
            assertion("pcb_drc_groups", {}),
            make_ctx(
                evidence(
                    pcbs=self._pcb(
                        state="passed",
                        totalCount=0,
                        failedItems=0,
                        groups=[{"name": "Clearance Error", "count": 0}],
                        violations=[],
                    )
                )
            ),
        )
        self.assertEqual(r_clean.verdict, Verdict.PASS, r_clean.evidence)
        r_exempt = evaluate(
            assertion("pcb_drc_groups", {"ignore_groups": ["Netlist Error"]}),
            make_ctx(evidence(pcbs=self._pcb())),
        )
        self.assertEqual(r_exempt.verdict, Verdict.PASS, r_exempt.evidence)


class TestRuntimeReselection(unittest.TestCase):
    def _ctx(self, table: dict, devices: dict, errors: dict | None = None):
        prod = production()
        prod["sch"]["table"] = table
        lib = {"systemLib": "L", "devices": devices, "errors": errors or {}}
        return make_ctx(evidence(prod, library=lib))

    def test_consistent_passes(self):
        table = {"R1": {"value": "10kΩ", "footprint": "0603", "mpn": "RC0603", "lcsc": "C1"}}
        devices = {"C1": {"otherProperty": {"Value": "10kΩ", "Supplier Footprint": "0603", "Manufacturer Part": "RC0603"}}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.PASS)

    def test_value_changed_without_reselection_fails(self):
        table = {"R1": {"value": "220Ω", "footprint": "0603", "mpn": "RC0603", "lcsc": "C1"}}
        devices = {"C1": {"otherProperty": {"Value": "10kΩ", "Supplier Footprint": "0603", "Manufacturer Part": "RC0603"}}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("未重新选型", r.violations[0].detail)

    def test_library_miss_is_unverifiable(self):
        table = {"R1": {"value": "10kΩ", "footprint": "0603", "mpn": "RC0603", "lcsc": "C1"}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, {}, {"C1": "NOT_FOUND"}))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("NOT_FOUND", note_of(r))

    def test_unknown_designator_is_error(self):
        table = {"R1": {"value": "10kΩ", "lcsc": "C1"}}
        r = evaluate(assertion("runtime_lcsc_reselection", {"designators": ["R9"]}), self._ctx(table, {}))
        self.assertEqual(r.verdict, Verdict.ERROR)

    # ---- 2026-12-06：PASS 项证据加细（与 lcsc_reselection 同一口径）----

    def test_pass_evidence_reports_verifiable_counts(self):
        table = {"R1": {"value": "10kΩ", "footprint": "0603", "mpn": "RC0603", "lcsc": "C1"}}
        devices = {
            "C1": {
                "otherProperty": {
                    "Value": "10kΩ",
                    "Supplier Footprint": "0603",
                    "Manufacturer Part": "RC0603",
                }
            }
        }
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("比对字段合计 3", r.evidence)
        self.assertIn("差异 0 项", r.evidence)
        self.assertIn("逐器件比中字段数：R1=3", r.evidence)
        # 计数事实，不含属性原值
        self.assertNotIn("10kΩ", r.evidence)
        self.assertNotIn("RC0603", r.evidence)

    def test_detail_omitted_when_over_threshold(self):
        table = {}
        devices = {}
        for i in range(31):
            des = f"R{i:02d}"
            lcsc = f"C{i:04d}"
            table[des] = {"value": "1k", "footprint": "0603", "mpn": "M", "lcsc": lcsc}
            devices[lcsc] = {
                "otherProperty": {"Value": "1k", "Supplier Footprint": "0603", "Manufacturer Part": "M"}
            }
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("比对字段合计 93", r.evidence)
        self.assertIn("逐器件明细未附", r.evidence)
        self.assertNotIn("逐器件比中字段数：", r.evidence)

    # ---- 2026-12-16：未能在两侧都比中的字段 → UNVERIFIABLE（与 lcsc_reselection 同一口径）----

    def test_both_sides_missing_value_is_unverifiable(self):
        """两侧均无 Value → 没能全部比对 → UNVERIFIABLE（案例 5 PB-21 的 267 颗 LED 即此情形）。"""
        table = {"D1": {"value": "", "footprint": "LED0603", "mpn": "M", "lcsc": "C1"}}
        devices = {"C1": {"otherProperty": {"Supplier Footprint": "LED0603", "Manufacturer Part": "M"}}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("1 个器件有字段未能比对（两侧均无 1 项）", note_of(r))
        self.assertIn("D1：Value（两侧均无）", note_of(r))
        # 用 params.fields 排除不存在的字段后 → PASS
        r2 = evaluate(
            assertion("runtime_lcsc_reselection", {"fields": ["Supplier Footprint", "Manufacturer Part"]}),
            self._ctx(table, devices),
        )
        self.assertEqual(r2.verdict, Verdict.PASS)

    def test_one_sided_field_is_unverifiable(self):
        table = {"R1": {"value": "10kΩ", "footprint": "0603", "mpn": "RC0603", "lcsc": "C1"}}
        devices = {"C1": {"otherProperty": {"Value": "10kΩ", "Supplier Footprint": "0603"}}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("R1：Manufacturer Part（仅工程侧有）", note_of(r))

    def test_violation_still_takes_precedence_over_uncompared_fields(self):
        """即使同时存在两侧均无的字段，确定的差异仍必须报 FAIL。"""
        table = {"R1": {"value": "220Ω", "footprint": "0603", "mpn": "", "lcsc": "C1"}}
        devices = {"C1": {"otherProperty": {"Value": "10kΩ", "Supplier Footprint": "0603", "Manufacturer Part": ""}}}
        r = evaluate(assertion("runtime_lcsc_reselection", {}), self._ctx(table, devices))
        self.assertEqual(r.verdict, Verdict.FAIL)


# --------------------------------------------------------------------------
# 外部工程与 runtime_only
# --------------------------------------------------------------------------


class TestExternalProject(unittest.TestCase):
    def _project(self) -> str:
        tmp = tempfile.mkdtemp(prefix="assertboard-ext-")
        with open(os.path.join(tmp, "p.eprj3"), "w", encoding="utf-8") as f:
            f.write("{}")
        return tmp

    def test_project_files_sha256_maps_each_file(self):
        p = self._project()
        os.makedirs(os.path.join(p, "sch"), exist_ok=True)
        with open(os.path.join(p, "sch", "a.esch2"), "w", encoding="utf-8") as f:
            f.write("[]")
        files = rt.project_files_sha256(p)
        self.assertEqual(set(files), {"p.eprj3", "sch/a.esch2"})
        self.assertTrue(all(len(v) == 64 for v in files.values()))

    def test_archived_external_evidence_usable_without_local_project(self):
        p = self._project()
        ev = evidence()
        ev.external_project = True
        ev.upstream = {"repo": "R", "commit": "C", "path": "board/x"}
        ev.project_sha256 = "deadbeef" * 8
        path = os.path.join(p, "evidence.json")
        rt.save_archived(ev, path)

        got = rt.load_archived(path, os.path.join(p, "no-such-dir"))
        self.assertTrue(got.available)
        self.assertIn("外部工程", got.note)
        self.assertIn("R@C/board/x", got.note)

    def test_archived_external_evidence_still_verified_when_project_present(self):
        p = self._project()
        ev = evidence()
        ev.external_project = True
        ev.project_sha256 = "deadbeef" * 8
        path = os.path.join(p, "evidence.json")
        rt.save_archived(ev, path)

        got = rt.load_archived(path, p)
        self.assertFalse(got.available)
        self.assertIn("不一致", got.reason)

    def test_runtime_only_case_builds_without_netlist(self):
        tmp = tempfile.mkdtemp(prefix="assertboard-ro-")
        data = {
            "case": "x",
            "project": {"runtime_only": True, "external_project": True},
            "assertions": [
                {"id": "X-1", "kind": "nets_all_routed", "description": "d", "params": {"max_unrouted": 0}}
            ],
        }
        with open(os.path.join(tmp, "assertions.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

        meta, assertions, ctx = build_context(tmp)
        self.assertTrue(ctx.runtime_external)
        report = run_case(tmp)
        # 没有归档证据 → 必须 UNVERIFIABLE，而不是 PASS
        self.assertEqual(report.results[0].verdict, Verdict.UNVERIFIABLE)

    def test_non_runtime_only_case_still_requires_netlist(self):
        tmp = tempfile.mkdtemp(prefix="assertboard-ro2-")
        data = {"case": "x", "project": {}, "assertions": [{"id": "X-1", "kind": "nets_all_routed", "description": "d", "params": {}}]}
        with open(os.path.join(tmp, "assertions.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        with self.assertRaises(FileNotFoundError):
            build_context(tmp)


class TestProductionParamValidation(unittest.TestCase):
    def test_missing_and_malformed_params_return_error(self):
        ctx = make_ctx()
        cases = [
            ("runtime_board_size", {}),
            ("runtime_board_size", {"width_mm": 96.5, "height_mm": 49.5, "tolerance_mm": -0.1}),
            ("runtime_component_count", {"side": "pcb"}),
            ("runtime_component_count", {"side": "bogus", "count": 294}),
            ("runtime_component_count", {"count": True}),
            ("netlist_source_consistency", {"max_pin_diffs": -1}),
            ("netlist_source_consistency", {"allow_pcb_only": ["U6", "U6"]}),
            ("led_matrix_connectivity", {
                "prefix": "LED", "count": 4, "row_net_regex": "ROW", "col_net_regex": "^COL(\\d+)$",
                "rows": 2, "cols": 2,
            }),
            ("led_matrix_connectivity", {**MINIMAL_PARAMS["led_matrix_connectivity"], "row_net_regex": "("}),
            ("led_matrix_connectivity", {k: v for k, v in MINIMAL_PARAMS["led_matrix_connectivity"].items() if k != "rows"}),
            ("pcb_pour_net", {"expect": [{"layer": "In1"}]}),
            ("pcb_pour_net", {"expect": ["not-an-object"]}),
            ("manufacture_files_nonempty", {"required": ["gerber", "unknown"]}),
            ("manufacture_files_nonempty", {"required": ["gerber"], "min_bytes": 0}),
            ("bom_quantity_matches_components", {"side": "top"}),
            ("key_part_present", {"parts": [{"designator": "  "}]}),
            ("key_part_present", {"parts": [{"designator": "U1"}, {"designator": " U1 "}]}),
            ("key_part_present", {"parts": [{"designator": "U1", "mpn": 123}]}),
            ("key_part_present", {"parts": [{"designator": "U1", "lcsc_id": "C1"}]}),
            ("lcsc_coverage", {"side": "foo"}),
            ("lcsc_coverage", {"require_all": "false"}),
            ("lcsc_coverage", {"require_all": False, "require_in_library": False}),
            ("lcsc_coverage", {"require_all": False}),
            ("nets_all_routed", {"max_unrouted": -1}),
            ("nets_all_routed", {"expected_nets": 0}),
            ("pcb_drc_groups", {"max_count": -1}),
            ("pcb_drc_groups", {"ignore_groups": [""]}),
        ]
        for kind, params in cases:
            r = evaluate(assertion(kind, params), ctx)
            self.assertEqual(r.verdict, Verdict.ERROR, (kind, params, r.note))

    def test_zero_tolerance_is_honored_and_exact(self):
        r_ok = evaluate(
            assertion("runtime_board_size", {"width_mm": 96.52, "height_mm": 49.53, "tolerance_mm": 0}),
            make_ctx(),
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.evidence)
        r_bad = evaluate(
            assertion("runtime_board_size", {"width_mm": 96.5, "height_mm": 49.5, "tolerance_mm": 0}),
            make_ctx(),
        )
        self.assertEqual(r_bad.verdict, Verdict.FAIL, r_bad.evidence)


if __name__ == "__main__":
    unittest.main()
