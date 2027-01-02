"""器件离线快照断言（141–144 类）与数据手册/SPICE 解析的回归测试。

覆盖四类断言与两个证据解析器：
- `lcsc_supply_status`：供应快照（库存 / 价格 / EOL 生命周期）—— 把「贴片库有货」从
  UNVERIFIABLE 变成可判定；快照缺失/未覆盖编号仍必须 UNVERIFIABLE；
- `component_derating`：应力 ≤ 额定值 × 降额系数，额定值可内联或取自手册快照；
- `thermal_margin`：Tj = Ta + P·RθJA ≤ Tj,max × 降额系数；
- `spice_operating_point`：核对离线 SPICE 工作点窗口；
- `evidence.datasheet`：纯标准库 PDF 文本/字段抽取与快照校验；
- `evidence.spice`：ngspice 文本/JSON 工作点解析。

立场：证据缺失一律 UNVERIFIABLE、已能证明的违规一律 FAIL、参数非法一律 ERROR。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "src"))

from assertboard.assertion import Assertion, Verdict  # noqa: E402
from assertboard.cli import main as cli_main  # noqa: E402
from assertboard.evaluators import Context, available_kinds, evaluate  # noqa: E402
from assertboard.evidence import datasheet as ds  # noqa: E402
from assertboard.evidence import spice as sp  # noqa: E402
from assertboard.evidence import supply as sup  # noqa: E402
from assertboard.evidence import supply_fetch as sf  # noqa: E402
from assertboard.evidence.netlist import Component, Netlist  # noqa: E402
from assertboard.intent_params import snapshot_intent_error  # noqa: E402
from assertboard.llm.prompt import KIND_SPECS, PARAM_TYPES, check_param_types  # noqa: E402
from assertboard.reasons import annotation_for  # noqa: E402


def _comp(des: str, lcsc: str = "", *, mpn: str = "") -> Component:
    return Component(
        unique_id=f"u_{des}",
        designator=des,
        value="",
        supplier_part=lcsc,
        supplier_footprint="0603",
        footprint_name="0603",
        device_name=des,
        manufacturer="",
        manufacturer_part=mpn,
        part_class="",
        pins={},
    )


def _ctx(comps: list[Component], case_dir: str = ".") -> Context:
    nl = Netlist(version="5", project_id="p", components={c.unique_id: c for c in comps}, raw={})
    ctx = Context(case_dir=case_dir, netlist_path="", export_dir="")
    ctx.netlist = nl
    ctx.netlist_error = ""
    return ctx


def _txt(result) -> str:
    """结果的可读证据文本（PASS 放 evidence，UNVERIFIABLE/ERROR 放 note）。"""
    return f"{result.evidence or ''} {result.note or ''}"


def _a(kind: str, params: dict, aid: str = "T-SNAP") -> Assertion:
    return Assertion(id=aid, kind=kind, description=kind, params=params, source="test")


def _write_json(path: str, payload: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def _make_pdf(lines: list[str], *, compress: bool = True, encrypt: bool = False) -> bytes:
    """造一个最小 PDF：单页，内容流用 Tj 逐行输出文本。"""
    content = b"BT\n/F1 12 Tf\n72 720 Td\n"
    for line in lines:
        esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content += f"({esc}) Tj\n0 -16 Td\n".encode("latin-1")
    content += b"ET\n"
    if compress:
        stream = zlib.compress(content)
        filter_part = b" /Filter /FlateDecode"
    else:
        stream = content
        filter_part = b""
    out = b"%PDF-1.4\n"
    out += b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    out += b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
    out += b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>\nendobj\n"
    out += b"4 0 obj\n<< /Length " + str(len(stream)).encode() + filter_part + b" >>\n"
    out += b"stream\n" + stream + b"\nendstream\nendobj\n"
    if encrypt:
        out += b"5 0 obj\n<< /Filter /Standard /V 2 >>\nendobj\n"
    out += b"trailer\n<< /Root 1 0 R"
    if encrypt:
        out += b" /Encrypt 5 0 R"
    out += b" >>\n%%EOF\n"
    return out


def _supply_snapshot(parts: dict, **over) -> dict:
    data = {
        "schema": 1,
        "captured_at": "2026-12-26T20:00:00+08:00",
        "source": "unit-test",
        "currency": "CNY",
        "parts": parts,
    }
    data.update(over)
    return data


def _datasheet_snapshot(parts: dict) -> dict:
    return {"schema": 1, "captured_at": "2026-12-26", "source": "unit-test", "parts": parts}


# --------------------------------------------------------------------------
# 1. 供应状态断言（库存 / 价格 / EOL）
# --------------------------------------------------------------------------


class TestSupplySnapshotValidation(unittest.TestCase):
    def test_snapshot_schema_does_not_accept_boolean_or_decimal_versions(self):
        for schema in (True, 1.0):
            with self.assertRaisesRegex(sup.SnapshotError, "schema"):
                sup.validate_supply_snapshot({"schema": schema, "parts": {"C1": {"stock": 5, "lifecycle": "active"}}})
            with self.assertRaisesRegex(ds.DatasheetError, "schema"):
                ds.validate_datasheet_snapshot({"schema": schema, "parts": {"C1": {"fields": {"pd_max": 1}}}})
            with self.assertRaisesRegex(sp.SpiceError, "schema"):
                sp.validate_operating_point({"schema": schema, "nodes": {"vin": 5}})

    def test_valid_snapshot_and_price_tiers(self):
        snap = sup.validate_supply_snapshot(
            _supply_snapshot(
                {
                    "C100": {
                        "stock": 100,
                        "lifecycle": "Active",
                        "price_tiers": [
                            {"qty": 100, "unit_price": 0.8},
                            {"qty": 1, "unit_price": 1.2},
                            {"qty": 10, "unit_price": 1.0},
                        ],
                    },
                    "C200": {"stock": 5, "lifecycle": "nrnd", "unit_price": 2.5, "moq": 1},
                }
            )
        )
        part = sup.part_lookup(snap, "c100")
        assert part is not None
        self.assertEqual(sup.unit_price_at(part, 1), 1.2)
        self.assertEqual(sup.unit_price_at(part, 9), 1.2)
        self.assertEqual(sup.unit_price_at(part, 10), 1.0)
        self.assertEqual(sup.unit_price_at(part, 500), 0.8)
        self.assertIsNone(sup.unit_price_at(sup.part_lookup(snap, "C999") or {}, 1))
        self.assertEqual(sup.unit_price_at({"stock": 1, "lifecycle": "active", "unit_price": 3}, 1), 3.0)

    def test_invalid_snapshots_raise_readable_errors(self):
        bad_cases = [
            ([], "顶层必须是 JSON 对象"),
            ({"parts": {}}, "parts"),
            (_supply_snapshot({"C1": {"stock": -1, "lifecycle": "active"}}), "stock"),
            (_supply_snapshot({"C1": {"stock": "5", "lifecycle": "active"}}), "stock"),
            (_supply_snapshot({"C1": {"stock": 1, "lifecycle": "unknown-status"}}), "lifecycle"),
            (_supply_snapshot({"C1": {"stock": 1, "lifecycle": "active", "unit_price": -2}}), "unit_price"),
            (
                _supply_snapshot(
                    {"C1": {"stock": 1, "lifecycle": "active", "price_tiers": [{"qty": 0, "unit_price": 1}]}}
                ),
                "qty",
            ),
            (
                _supply_snapshot(
                    {
                        "C1": {
                            "stock": 1,
                            "lifecycle": "active",
                            "price_tiers": [
                                {"qty": 1, "unit_price": 1},
                                {"qty": 1, "unit_price": 2},
                            ],
                        }
                    }
                ),
                "重复档位",
            ),
            (_supply_snapshot({"c1": {"stock": 1, "lifecycle": "active"}, "C1": {"stock": 1, "lifecycle": "active"}}), "重复"),
            (_supply_snapshot({"C1": {"stock": 1, "lifecycle": "active", "moq": 0}}), "moq"),
        ]
        for payload, needle in bad_cases:
            with self.subTest(needle=needle):
                with self.assertRaises(sup.SnapshotError) as cm:
                    sup.validate_supply_snapshot(payload)
                self.assertIn(needle, str(cm.exception))


class TestLcscSupplyStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _snapshot(self, parts: dict, name: str = "supply-snapshot.json") -> None:
        _write_json(os.path.join(self.dir, name), _supply_snapshot(parts))

    def test_pass_all_in_stock_active_within_budget(self):
        self._snapshot(
            {
                "C1": {"stock": 100, "lifecycle": "active", "unit_price": 1.0},
                "C2": {"stock": 50, "lifecycle": "active", "unit_price": 2.0},
            }
        )
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C1"), _comp("U1", "C2")], self.dir)
        r = evaluate(
            _a("lcsc_supply_status", {"boards": 10, "max_total_cost": 100}),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.note)
        # 2 个位号 × 10 块 × 1.0 + 1 个位号 × 10 块 × 2.0 = 40 ≤ 100
        self.assertIn("40.00", _txt(r))
        self.assertIn("核对 2 个唯一编号 / 3 个位号", _txt(r))

    def test_fail_when_stock_short_due_to_boards_multiplier(self):
        self._snapshot({"C1": {"stock": 15, "lifecycle": "active", "unit_price": 1.0}})
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {"boards": 10}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        v = r.violations[0]
        self.assertEqual(v.designator, "R1,R2")
        self.assertIn("库存 ≥ 20", v.expected)
        self.assertIn("库存 15", v.actual)
        # MOQ 按编号汇总后取一次下限，不是每个位号各买一份，也不是整包倍数。
        part = {"stock": 99, "lifecycle": "active", "moq": 100,
                "price_tiers": [{"qty": 1, "unit_price": 2}, {"qty": 100, "unit_price": 1}]}
        for boards, stock, budget, expected, cost in (
            (10, 99, None, Verdict.FAIL, None),
            (10, 100, 99, Verdict.FAIL, "100.00"),
            (10, 100, 100, Verdict.PASS, "100.00"),
            (51, 102, 102, Verdict.PASS, "102.00"),
        ):
            with self.subTest(boards=boards, stock=stock, budget=budget):
                self._snapshot({"C1": dict(part, stock=stock)})
                params = {"boards": boards}
                if budget is not None:
                    params["max_total_cost"] = budget
                result = evaluate(_a("lcsc_supply_status", params), ctx)
                self.assertEqual(result.verdict, expected, _txt(result))
                if cost:
                    self.assertIn(f"BOM 成本 {cost}", _txt(result))
                if boards == 10:
                    self.assertIn("MOQ", _txt(result))
                if stock == 99:
                    self.assertIn("库存 ≥ 100", result.violations[0].expected)

    def test_supply_groups_case_variants_before_stock_and_price_tiers(self):
        part = {"stock": 15, "lifecycle": "active", "price_tiers": [
            {"qty": 1, "unit_price": 2}, {"qty": 20, "unit_price": 1},
        ]}
        self._snapshot({"c1": part})
        ctx = _ctx([_comp("R1", " c1 "), _comp("R2", "C1")], self.dir)
        short = evaluate(_a("lcsc_supply_status", {"boards": 10}), ctx)
        self.assertEqual(short.verdict, Verdict.FAIL)
        self.assertEqual(short.violations[0].designator, "R1,R2")
        check = _a("lcsc_supply_status", {"boards": 10, "max_total_cost": 20})
        r = evaluate(check, ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual([v.designator for v in r.violations], ["R1,R2"])
        self.assertIn("库存 ≥ 20", r.violations[0].expected)
        part["stock"] = 20
        self._snapshot({"c1": part})
        r = evaluate(check, ctx)
        self.assertEqual(r.verdict, Verdict.PASS)
        self.assertIn("BOM 成本 20.00", _txt(r))
        # 同编号的第二个位号型号冲突时，不能借用第一颗的供货记录或数量折扣。
        part["mpn"] = " R-A "
        self._snapshot({"c1": part})
        for mpn in ("R-B", "", "R-A"):
            with self.subTest(mpn=mpn):
                board = _ctx([_comp("R1", "c1", mpn="R-A"), _comp("r2", "C1", mpn=mpn)], self.dir)
                result = evaluate(check, board)
                if mpn == "R-A":
                    self.assertEqual(result.verdict, Verdict.PASS, _txt(result))
                else:
                    self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                    self.assertIn("r2", _txt(result))
                    self.assertIn("R-A", _txt(result))
                    code, hint = annotation_for(result.kind, result.note, result.evidence)
                    self.assertEqual(code, "EVIDENCE_MISSING")
                    self.assertIn("Manufacturer Part", hint)
                    self.assertNotIn("BOM 成本 20.00", _txt(result))
        self._snapshot({"C1": dict(part, stock=9)})
        partial = _ctx([_comp("R1", "C1", mpn="R-A"), _comp("R2", "c1", mpn="R-B")], self.dir)
        result = evaluate(check, partial)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual([v.designator for v in result.violations], ["R1"])
        self.assertIn("库存 ≥ 10", result.violations[0].expected)
        self._snapshot({"C1": part, "C2": {"stock": 0, "lifecycle": "active"}})
        mixed = _ctx([_comp("R1", "C1", mpn="R-B"), _comp("R3", "C2")], self.dir)
        result = evaluate(check, mixed)
        self.assertEqual(result.verdict, Verdict.FAIL)
        self.assertEqual([v.designator for v in result.violations], ["R3"])
        self.assertIn("R-B", _txt(result))
        self._snapshot({"C1": dict(part, mpn=123)})
        self.assertEqual(evaluate(check, ctx).verdict, Verdict.UNVERIFIABLE)

    def test_supply_empty_scope_and_unlabelled_parts_cannot_pass(self):
        self._snapshot({"C1": {"stock": 10, "lifecycle": "active"}})
        for designator in ("TP1", " "):
            ctx = _ctx([_comp(designator, "C1")], self.dir)
            r = evaluate(_a("lcsc_supply_status", {"ignore_designators": ["TP1"]}), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        ctx = _ctx([_comp("", "C1"), _comp("R1", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺位号", _txt(r))

    def test_supply_duplicate_json_keys_cannot_replace_shortage(self):
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        for raw in (
            '{"parts":{"C1":{"stock":0,"stock":20,"lifecycle":"active"}}}',
            '{"parts":{"C1":{"stock":0,"lifecycle":"active"},"C1":{"stock":20,"lifecycle":"active"}}}',
        ):
            with open(os.path.join(self.dir, "supply-snapshot.json"), "w", encoding="utf-8") as f:
                f.write(raw)
            r = evaluate(_a("lcsc_supply_status", {}), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("重复", _txt(r))

    def test_underflowing_prices_are_not_free_and_keep_stock_evidence(self):
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        path = Path(self.dir, "supply-snapshot.json")
        budget = _a("lcsc_supply_status", {"max_total_cost": 1})
        for price in ({"unit_price": "TOKEN"}, {"price_tiers": [{"qty": 1, "unit_price": "TOKEN"}]}):
            for token, expected in (("1e-400", Verdict.UNVERIFIABLE), ("-1e-400", Verdict.UNVERIFIABLE),
                                    ("0.0e-400", Verdict.PASS), ("1e-10", Verdict.PASS)):
                with self.subTest(price=price, token=token):
                    part = {"stock": 5, "lifecycle": "active", **price}
                    raw = json.dumps(_supply_snapshot({"C1": part})).replace('"TOKEN"', token)
                    path.write_text(raw, encoding="utf-8")
                    self.assertEqual(evaluate(budget, ctx).verdict, expected)
                    self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.PASS)
                    path.write_text(raw.replace('"stock": 5', '"stock": 0'), encoding="utf-8")
                    self.assertEqual(evaluate(budget, ctx).verdict, Verdict.FAIL)

    def test_supply_partial_budget_is_only_a_lower_bound(self):
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C2")], self.dir)
        parts = {"C1": {"stock": 3, "lifecycle": "active", "unit_price": 6}}
        other = {"stock": 3, "lifecycle": "active"}
        for missing in ({}, {"C2": other}):
            self._snapshot({**parts, **missing})
            r = evaluate(_a("lcsc_supply_status", {"max_total_cost": 6}), ctx)
            self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
            self.assertNotIn("≤ 上限", _txt(r))
            r = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL)
            self.assertIn("至少 6.00", r.violations[0].actual)
            self.assertIn("C2", _txt(r))

        for extra in ({"currency": "USD", "unit_price": 9876},
                      {"price_tiers": [{"qty": 1, "unit_price": 9876, "currency": "EUR"}]},
                      {"currencyType": False, "unit_price": 9876}):
            with self.subTest(extra=extra):
                self._snapshot({**parts, "C2": {**other, **extra}})
                for limit, expected in ((5, Verdict.FAIL), (6, Verdict.UNVERIFIABLE),
                                        (10000, Verdict.UNVERIFIABLE)):
                    r = evaluate(_a("lcsc_supply_status", {"max_total_cost": limit}), ctx)
                    self.assertEqual(r.verdict, expected, _txt(r))
                    self.assertIn("至少 6.00 CNY", _txt(r))
                    self.assertIn("币种与快照不一致或无效: C2", _txt(r))
                    self.assertNotIn("≤ 上限", _txt(r))
                    if expected == Verdict.FAIL:
                        self.assertEqual(r.violations[0].actual, "至少 6.00")

        bank = _ctx([_comp(f"R{i}", f"C{i}") for i in range(100, 112)], self.dir)
        for records, last in ((parts, "C111(R111)"),
                              ({f"C{i}": other for i in range(100, 112)}, "C111"),
                              ({f"C{i}": None for i in range(100, 112)}, "C111(R111)")):
            with self.subTest(last=last):
                self._snapshot(records)
                result = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), bank)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertIn(last, result.to_dict()["note"])

    def test_supply_cost_overflow_preserves_independent_stock_failure(self):
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C1")], self.dir)
        self._snapshot({"C1": {"stock": 0, "lifecycle": "active", "unit_price": 1e308}})
        # The board count is valid, but the aggregate quantity may exceed float range.
        for boards in (2, 10 ** 308):
            r = evaluate(_a("lcsc_supply_status", {"boards": boards, "max_total_cost": 5}), ctx)
            self.assertEqual(r.verdict, Verdict.FAIL)
            self.assertIn("库存不足", r.violations[0].detail)
            self.assertIn("溢出", _txt(r))
        invalid = evaluate(_a("lcsc_supply_status", {"boards": 10 ** 400}), ctx)
        self.assertEqual(invalid.verdict, Verdict.ERROR)

    def test_fail_on_eol_or_nrnd_lifecycle(self):
        self._snapshot(
            {
                "C1": {"stock": 999, "lifecycle": "eol", "unit_price": 1},
                "C2": {"stock": 999, "lifecycle": "nrnd", "unit_price": 1},
            }
        )
        ctx = _ctx([_comp("U1", "C1"), _comp("U2", "C2")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual({v.designator for v in r.violations}, {"U1", "U2"})
        # 显式允许 nrnd 后只剩 EOL 一条违规
        r2 = evaluate(_a("lcsc_supply_status", {"allowed_lifecycle": ["active", "nrnd"]}), ctx)
        self.assertEqual(r2.verdict, Verdict.FAIL)
        self.assertEqual([v.designator for v in r2.violations], ["U1"])

    def test_fail_when_bom_cost_exceeds_budget(self):
        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        self._snapshot({"C1": {"stock": 999, "lifecycle": "active", "unit_price": 3.5}})
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {"boards": 2, "max_total_cost": 10}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("BOM 总成本 ≤ 10", r.violations[0].expected)
        self.assertEqual(r.violations[0].actual, "14.00")
        # 预算足够时通过
        r_ok = evaluate(_a("lcsc_supply_status", {"boards": 2, "max_total_cost": 14}), ctx)
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.note)
        single = _ctx([_comp("R1", "C1")], self.dir)
        for price, boards, limit, cost, verdict in (
            (0.0014, 3, 0.004, "0.0042", Verdict.FAIL),
            (0.0014, 3, 0.0042, "0.0042", Verdict.PASS),
            (32.02, 1_000_000, 32_020_000, "32020000.00", Verdict.PASS),
            (0.123456789, 1, 0.1234567889, "0.123456789", Verdict.FAIL),
        ):
            with self.subTest(price=price, limit=limit):
                self._snapshot({"C1": {"stock": boards, "lifecycle": "active", "unit_price": price}})
                params = {"boards": boards, "max_total_cost": limit}
                result = evaluate(_a("lcsc_supply_status", params), single)
                self.assertEqual(result.verdict, verdict, _txt(result))
                self.assertIn(f"BOM 成本 {cost} CNY", _txt(result))
                if verdict == Verdict.FAIL:
                    self.assertEqual(result.violations[0].actual, cost)
                    self.assertIn(str(limit), result.violations[0].expected)
        for currency, part_currency, tier_currency in (
            (None, "CNY", "CNY"), ("  ", "CNY", "CNY"), ("CNY", "USD", "CNY"),
            ("CNY", "CNY", "USD"), ("CNY", "CNY", 123), (" cny ", "CNY", "cny"),
        ):
            with self.subTest(currency=currency, part=part_currency, tier=tier_currency):
                part = {"stock": 4, "lifecycle": "active", "currency": part_currency,
                        "price_tiers": [{"qty": 1, "unit_price": 3.5, "currency": tier_currency}]}
                data = _supply_snapshot({"C1": part})
                data["currency"] = currency
                _write_json(os.path.join(self.dir, "supply-snapshot.json"), data)
                facts = render_offline_snapshots_facts(self.dir)[0]
                self.assertEqual("币种冲突或无效" in facts, tier_currency != "cny")
                for limit in (10, 14):
                    result = evaluate(_a("lcsc_supply_status", {"boards": 2, "max_total_cost": limit}), ctx)
                    if tier_currency == "cny":
                        self.assertEqual(result.verdict, Verdict.PASS if limit == 14 else Verdict.FAIL)
                    else:
                        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE, _txt(result))
                        self.assertIn("币种", _txt(result))
                        code, hint = annotation_for(result.kind, result.note, result.evidence)
                        self.assertEqual(code, "EVIDENCE_MISSING")
                        self.assertIn("currency", hint)
                self.assertEqual(evaluate(_a("lcsc_supply_status", {"boards": 2}), ctx).verdict, Verdict.PASS)
                short = evaluate(_a("lcsc_supply_status", {"boards": 3, "max_total_cost": 100}), ctx)
                self.assertEqual(short.verdict, Verdict.FAIL)
                self.assertEqual([v.designator for v in short.violations], ["R1,R2"])

        for level, code in (("snapshot", "USD"), ("part", "EUR"), ("tier", None),
                            ("tier", "USD"), ("part", " cny ")):
            with self.subTest(level=level, currency_type=code):
                tier = {"qty": 1, "unit_price": 1, "currency": "CNY"}
                part = {"stock": 2, "lifecycle": "active", "price_tiers": [tier]}
                data = _supply_snapshot({"C1": part})
                data["currency"] = "CNY"
                {"snapshot": data, "part": part, "tier": tier}[level]["currencyType"] = code
                path = os.path.join(self.dir, "supply-snapshot.json")
                _write_json(path, data)
                conflict = code != " cny "
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.PASS)
                result = evaluate(_a("lcsc_supply_status", {"max_total_cost": 3}), ctx)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE if conflict else Verdict.PASS, _txt(result))
                self.assertEqual("币种冲突或无效" in render_offline_snapshots_facts(self.dir)[0], conflict)
                if level == "snapshot":
                    with self.assertRaises(sup.SnapshotError):
                        sf.build_supply_snapshot([], merge_path=path)

    def test_fail_on_missing_lcsc_and_exempt_ignored_designators(self):
        self._snapshot({"C1": {"stock": 10, "lifecycle": "active", "unit_price": 1}})
        ctx = _ctx([_comp("R1", "C1"), _comp("TP1", "")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].designator, "TP1")
        self.assertIn("无立创编号", r.violations[0].detail)
        r2 = evaluate(_a("lcsc_supply_status", {"ignore_designators": ["TP1"]}), ctx)
        self.assertEqual(r2.verdict, Verdict.PASS, r2.note)

    def test_unverifiable_when_snapshot_missing_or_part_not_covered(self):
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺少离线供应快照", _txt(r))

        self._snapshot({"C2": {"stock": 10, "lifecycle": "active", "unit_price": 1}})
        r2 = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("C1(R1)", _txt(r2))
        code, hint = annotation_for(r2.kind, r2.note, r2.evidence)
        self.assertEqual(code, "EVIDENCE_MISSING")
        self.assertIn("立创编号", hint)

    def test_unverifiable_when_price_missing_for_budget_check(self):
        self._snapshot({"C1": {"stock": 10, "lifecycle": "active"}})
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺单价编号: C1", _txt(r))
        code, hint = annotation_for(r.kind, r.note, r.evidence)
        self.assertEqual(code, "EVIDENCE_MISSING")
        self.assertIn("price_tiers", hint)
        # 不设预算上限时，价格缺失不影响库存/生命周期判定
        r2 = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r2.verdict, Verdict.PASS, r2.note)

    def test_unverifiable_on_malformed_snapshot_or_corrupt_netlist(self):
        with open(os.path.join(self.dir, "supply-snapshot.json"), "w", encoding="utf-8") as f:
            f.write("{bad json")
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("格式无效", _txt(r))

        private = Path(self.dir, "private-archive")
        private.mkdir()
        custom = private / "review.json"
        for kind, params in (
            ("lcsc_supply_status", {}),
            ("component_derating", {"checks": [{"designator": "R1", "stress": "P", "applied": 1,
                                               "rated_key": "pd_max"}]}),
            ("thermal_margin", {"designator": "R1", "ambient_c": 25, "power_w": 1}),
            ("spice_operating_point", {"checks": [{"kind": "node", "name": "vin", "min": 1}]}),
        ):
            for filename in ("missing.json", "review.json"):
                with self.subTest(kind=kind, filename=filename):
                    custom.write_text("{bad", encoding="utf-8")
                    result = evaluate(_a(kind, dict(params, snapshot=str(private / filename))), ctx)
                    self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                    self.assertIn(filename, _txt(result))
                    self.assertNotIn("private-archive", _txt(result))
        for kind, data, params in (
            ("lcsc_supply_status", _supply_snapshot({"C1": {"stock": 2, "lifecycle": "active"}},
                                                     source=r"D:\private-archive\source.csv"), {}),
            ("spice_operating_point", {"nodes": {"vin": 5}, "netlist": "/home/private-archive/source.cir"},
             {"checks": [{"kind": "node", "name": "vin", "min": 1}]}),
        ):
            with self.subTest(kind=kind):
                _write_json(str(custom), data)
                result = evaluate(_a(kind, dict(params, snapshot=str(custom))), ctx)
                self.assertEqual(result.verdict, Verdict.PASS)
                self.assertIn("source.", _txt(result))
                self.assertIn("review.json", _txt(result))
                self.assertNotIn("private-archive", _txt(result))

        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        mixed = _ctx([_comp("R1", "C1"), _comp("R2", "C2")], self.dir)
        valid = {"stock": 12345, "lifecycle": "active", "unit_price": 10}
        for bad in (None, dict(valid, stock=True), dict(valid, lifecycle="bad"), dict(valid, moq=False)):
            with self.subTest(bad=bad):
                self._snapshot({" c1 ": bad, "C2": valid})
                with self.assertRaises(sup.SnapshotError):
                    sup.load_supply_snapshot(os.path.join(self.dir, "supply-snapshot.json"))
                result = evaluate(_a("lcsc_supply_status", {}), mixed)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertIn("C1(R1)", _txt(result))
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), _ctx(
                    [_comp("R2", "C2")], self.dir)).verdict, Verdict.PASS)
                budget = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), mixed)
                self.assertEqual(budget.verdict, Verdict.FAIL)
                self.assertIn("至少 10", _txt(budget))
                facts = render_offline_snapshots_facts(self.dir)[0]
                self.assertIn("12345", facts)
                self.assertNotIn("98765", facts)
                self.assertIn("C1 的供应记录格式无效", facts)
                self._snapshot({"C1": bad, "C2": dict(valid, stock=0, lifecycle="eol")})
                short = evaluate(_a("lcsc_supply_status", {}), mixed)
                self.assertEqual(short.verdict, Verdict.FAIL)
                self.assertEqual([v.designator for v in short.violations], ["R2", "R2"])
                self._snapshot({"C1": bad})
                self.assertFalse(render_offline_snapshots_facts(self.dir)[1])

        for bad in (dict(valid, unit_price=False), dict(valid, price_tiers=[{"qty": 0, "unit_price": 98765}]),
                    dict(valid, price_tiers=[{"qty": 1, "unit_price": 98765}] * 2)):
            with self.subTest(price=bad):
                self._snapshot({" c1 ": dict(bad, stock=0, lifecycle="eol")})
                short = evaluate(_a("lcsc_supply_status", {"max_total_cost": 50}), ctx)
                self.assertEqual(short.verdict, Verdict.FAIL, _txt(short))
                self.assertEqual([v.designator for v in short.violations], ["R1", "R1"])
                self._snapshot({" c1 ": bad})
                with self.assertRaises(sup.SnapshotError):
                    sup.load_supply_snapshot(os.path.join(self.dir, "supply-snapshot.json"))
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.PASS)
                budget = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), ctx)
                self.assertEqual(budget.verdict, Verdict.UNVERIFIABLE, _txt(budget))
                self.assertIn("缺单价编号: C1", _txt(budget))
                facts = render_offline_snapshots_facts(self.dir)[0]
                self.assertIn("12345", facts)
                self.assertNotIn("98765", facts)
                self.assertIn("报价格式无效", facts)
                self._snapshot({"C1": dict(bad, moq=False)})
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.UNVERIFIABLE)

        ctx2 = _ctx([_comp("R1", "C1")], self.dir)
        ctx2.netlist_error = "网表不可用（x.net）: ValueError: bad"
        r2 = evaluate(_a("lcsc_supply_status", {}), ctx2)
        self.assertEqual(r2.verdict, Verdict.ERROR)
        self.assertIn("网表不可用", _txt(r2))

    def test_fail_violation_wins_over_missing_snapshot_coverage(self):
        # 已能证明违规（库存 0）时给 FAIL，同时在证据里列出未覆盖编号
        self._snapshot({"C1": {"stock": 0, "lifecycle": "active", "unit_price": 1}})
        ctx = _ctx([_comp("R1", "C1"), _comp("R2", "C2")], self.dir)
        r = evaluate(_a("lcsc_supply_status", {}), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertIn("C2(R2)", _txt(r))

    def test_invalid_params_return_error(self):
        ctx = _ctx([_comp("R1", "C1")], self.dir)
        for params, needle in (
            ({"boards": 0}, "boards"),
            ({"allowed_lifecycle": ["bogus"]}, "allowed_lifecycle"),
            ({"max_total_cost": -1}, "max_total_cost"),
            ({"snapshot": ""}, "snapshot"),
        ):
            with self.subTest(params=params):
                r = evaluate(_a("lcsc_supply_status", params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR)
                self.assertIn(needle, _txt(r))


# --------------------------------------------------------------------------
# 2. 数据手册 PDF 抽取与字段解析
# --------------------------------------------------------------------------


class TestDatasheetExtraction(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _pdf(self, lines: list[str], name: str = "ds.pdf", **kw) -> str:
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(_make_pdf(lines, **kw))
        return path

    def test_extract_flate_stream_text_with_escaped_parentheses(self):
        path = self._pdf(["VDS(max): 30 V", "RthJA = 62.5 C/W", "Tj(max): 150 C"])
        info = ds.extract_pdf_text(path)
        self.assertIn("VDS(max): 30 V", info["text"])
        self.assertIn("RthJA = 62.5 C/W", info["text"])
        self.assertEqual(info["pages_estimate"], 1)
        self.assertGreaterEqual(info["text_streams"], 1)

    def test_extract_uncompressed_stream_and_tj_array(self):
        content = b"BT\n(hello ) Tj\n[(wor) -10 (ld) -300 (!) ] TJ\nET\n"
        out = b"%PDF-1.4\n1 0 obj\n<< /Type /Page >>\nendobj\n4 0 obj\n<< /Length " + str(len(content)).encode()
        out += b" >>\nstream\n" + content + b"\nendstream\nendobj\n%%EOF\n"
        path = os.path.join(self.dir, "raw.pdf")
        with open(path, "wb") as f:
            f.write(out)
        info = ds.extract_pdf_text(path)
        self.assertIn("hello", info["text"])
        self.assertIn("world", info["text"])
        self.assertIn("!", info["text"])

    def test_positional_table_tj_spaces_and_inline_image(self):
        """模拟真实手册：按 x/y 定位的多列单元格 + TJ 内嵌空格 + BI 内嵌图像干扰。"""
        def row(y: float, cols: list[tuple[float, str]]) -> bytes:
            parts = []
            for cx, txt in cols:
                esc = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                parts.append(f"1 0 0 1 {cx} {y} Tm [({esc})] TJ".encode("latin-1"))
            return b"\n".join(parts) + b"\n"

        content = (
            b"BT /F1 10 Tf\n"
            + row(720, [(50, "Absolute Maximum Ratings")])
            + row(700, [(50, "Drain-Source"), (105, "Voltage"), (200, "VDS"), (260, "30"), (285, "V")])
            + row(682, [(50, "Gate-Source Voltage"), (200, "VGS"), (260, "±12"), (285, "V")])
            + b"ET\nBI /W 2 /H 2 /F /FlateDecode ID \x78\x9c(garbage Tj) \x00\x01\xff EI\n"
        )
        stream = zlib.compress(content)
        out = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>\nendobj\n"
            b"4 0 obj\n<< /Length " + str(len(stream)).encode() + b" /Filter /FlateDecode >>\nstream\n"
            + stream + b"\nendstream\nendobj\n"
            b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
        )
        path = os.path.join(self.dir, "table.pdf")
        with open(path, "wb") as f:
            f.write(out)
        info = ds.extract_pdf_text(path)
        self.assertNotIn("garbage", info["text"])
        parsed = ds.parse_datasheet_fields(info["text"])
        fields = parsed["fields"]
        self.assertEqual(fields["vds_max"]["value"], 30.0)
        self.assertEqual(fields["vgs_max"]["value"], 12.0)

    def test_objstm_compressed_page_and_font_dicts(self):
        """现代 PDF 把 Page/Resources/Font 字典压进 /ObjStm 时仍能按页抽取文本。"""
        content = b"BT /F1 12 Tf 72 720 Td (VDS(max): 30 V) Tj ET\n"
        compressed = zlib.compress(content)
        # 两个内嵌对象：编号 3 偏移 0，编号 6 偏移 off1
        first_obj = b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 6 0 R >> >> /Contents 4 0 R >>"
        second_obj = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
        off1 = len(first_obj) + 1
        header = f"3 0 6 {off1} ".encode("ascii")
        objstm_data = zlib.compress(header + first_obj + b" " + second_obj)
        out = (
            b"%PDF-1.5\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
            b"4 0 obj\n<< /Length " + str(len(compressed)).encode() + b" /Filter /FlateDecode >>\nstream\n"
            + compressed + b"\nendstream\nendobj\n"
            b"10 0 obj\n<< /Type /ObjStm /N 2 /First " + str(len(header)).encode()
            + b" /Length " + str(len(objstm_data)).encode() + b" /Filter /FlateDecode >>\nstream\n"
            + objstm_data + b"\nendstream\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
        )
        path = os.path.join(self.dir, "objstm.pdf")
        with open(path, "wb") as f:
            f.write(out)
        info = ds.extract_pdf_text(path)
        self.assertEqual(info["pages_estimate"], 1)
        self.assertEqual(ds.parse_datasheet_fields(info["text"])["fields"]["vds_max"]["value"], 30.0)

    def test_test_conditions_and_marketing_bullets_not_misread_as_max_ratings(self):
        """防真实错配：VIN=4.75V 测试条件 / 营销特性行不得当作 vin_max / iout_max。"""
        text = "\n".join([
            "Output Voltage  AMS1117-1.5 VIN  = 3V 1.478 1.500 1.522 V",
            "VIN  = 4.75V",
            "···· Output Current of  1A ···· 5V to 3.3V Linear Regulator",
            "Maximum junction temperature must not exceed 125 °C.",
            "VDS=30V,VGS=0V 1",
            "BV\tDSS\tDrain-Source Breakdown Voltage\tID=250 mA, V GS =0V\t30 V",
        ])
        fields = ds.parse_datasheet_fields(text)["fields"]
        self.assertNotIn("vin_max", fields)
        self.assertNotIn("iout_max", fields)
        self.assertNotIn("vout", fields)
        self.assertNotIn("vds_max", fields)
        self.assertEqual(fields["tj_max"]["value"], 125.0)

    def test_invalid_pdf_inputs_raise_readable_errors(self):
        not_pdf = os.path.join(self.dir, "x.pdf")
        with open(not_pdf, "wb") as f:
            f.write(b"hello")
        with self.assertRaises(ds.DatasheetError) as cm:
            ds.extract_pdf_text(not_pdf)
        self.assertIn("不是 PDF", str(cm.exception))

        enc = self._pdf(["VDS(max): 30 V"], name="enc.pdf", encrypt=True)
        with self.assertRaises(ds.DatasheetError) as cm2:
            ds.extract_pdf_text(enc)
        self.assertIn("已加密", str(cm2.exception))

        empty = os.path.join(self.dir, "empty.pdf")
        with open(empty, "wb") as f:
            f.write(_make_pdf([]))
        with self.assertRaises(ds.DatasheetError) as cm3:
            ds.extract_pdf_text(empty)
        self.assertIn("没有抽取到文本", str(cm3.exception))

        with self.assertRaises(ds.DatasheetError) as cm4:
            ds.extract_pdf_text(os.path.join(self.dir, "missing.pdf"))
        self.assertIn("不存在", str(cm4.exception))

    def test_parse_fields_formats_conflicts_and_snippets(self):
        text = "\n".join(
            [
                "Absolute Maximum Ratings",
                "VDS(max): 30 V",
                "VGS(max) = 20 V",
                "RthJA    62.5    C/W",
                "Tj(max): 150 °C",
                "Pd(max): 0.5 W",
                "VDS(max): 40 V",  # 同一参数第二次出现 → 记入 conflicts
                "Thermal resistance junction to ambient RthJA 62.5 C/W",
                "结温 最高 150°C 降额说明",
                "random line without rating",
            ]
        )
        parsed = ds.parse_datasheet_fields(text)
        fields = parsed["fields"]
        self.assertEqual(fields["vds_max"]["value"], 30.0)
        self.assertEqual(fields["vgs_max"]["value"], 20.0)
        self.assertEqual(fields["r_theta_ja"]["value"], 62.5)
        self.assertEqual(fields["tj_max"]["value"], 150.0)
        self.assertEqual(fields["pd_max"]["value"], 0.5)
        self.assertEqual(parsed["conflicts"]["vds_max"], [40.0])
        self.assertTrue(any("Absolute Maximum" in s for s in parsed["snippets"]))
        self.assertTrue(any("Thermal" in s for s in parsed["snippets"]))

    def test_cli_datasheet_outputs_json_and_writes_file(self):
        path = self._pdf(["VDS(max): 30 V", "Tj(max): 150 C"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["datasheet", path, "--lcsc", "C1", "--mpn", "X1"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["lcsc"], "C1")
        self.assertEqual(payload["fields"]["vds_max"]["value"], 30.0)
        self.assertNotIn("text", payload)

        out = os.path.join(self.dir, "out.json")
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = cli_main(["datasheet", path, "--text", "--json", out])
        self.assertEqual(rc2, 0)
        saved = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertIn("VDS(max): 30 V", saved["text"])

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc3 = cli_main(["datasheet", os.path.join(self.dir, "missing.pdf")])
        self.assertEqual(rc3, 2)
        self.assertIn("不存在", err.getvalue())

    def test_snapshot_validation_and_lookup(self):
        snap = ds.validate_datasheet_snapshot(
            _datasheet_snapshot(
                {
                    "C1": {
                        "mpn": "X1",
                        "fields": {"VDS_MAX": {"value": 30, "unit": "V"}, "tj_max": 150},
                    }
                }
            )
        )
        self.assertEqual(ds.lookup_field(snap, "c1", "vds_max")["value"], 30.0)
        self.assertEqual(ds.lookup_field(snap, "C1", "TJ_MAX")["unit"], "")
        self.assertIsNone(ds.lookup_field(snap, "C1", "vgs_max"))
        self.assertIsNone(ds.lookup_field(snap, "C9", "vds_max"))

        bad_cases = [
            ([], "顶层"),
            ({"parts": {}}, "parts"),
            (_datasheet_snapshot({"C1": {"fields": {}}}), "fields"),
            (_datasheet_snapshot({"C1": {"fields": {"vds_max": "30"}}}), "有限数值"),
            (_datasheet_snapshot({"C1": {"fields": {"vds_max": 10**400}}}), "有限数值"),
            (_datasheet_snapshot({"C1": {"fields": {"vds_max": {"value": -(10**400)}}}}), "有限数值"),
            (_datasheet_snapshot({"C1": {"fields": {"vds_max": {"value": float("nan")}}}}), "有限数值"),
            (_datasheet_snapshot({"C1": {"fields": {"vds_max": {"value": 30, "unit": 5}}}}), "unit"),
            (_datasheet_snapshot({"c1": {"fields": {"a": 1}}, "C1": {"fields": {"a": 1}}}), "重复"),
        ]
        for payload, needle in bad_cases:
            with self.subTest(needle=needle):
                with self.assertRaises(ds.DatasheetError) as cm:
                    ds.validate_datasheet_snapshot(payload)
                self.assertIn(needle, str(cm.exception))


# --------------------------------------------------------------------------
# 3. 降额断言
# --------------------------------------------------------------------------


class TestSnapshotDesignators(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot({
            "C1": {"fields": {"vds_max": 30, "r_theta_ja": 50, "tj_max": 150}},
            "C2": {"fields": {"vds_max": 5, "r_theta_ja": 300, "tj_max": 100}},
        }))
        _write_json(os.path.join(self.dir, "supply-snapshot.json"), _supply_snapshot({
            "C1": {"stock": 1, "lifecycle": "active", "unit_price": 1},
            "C2": {"stock": 1, "lifecycle": "active", "unit_price": 2},
            "C3": {"stock": 0, "lifecycle": "active", "unit_price": 1},
        }))

    def _checks(self, des):
        thermal = {"designator": des, "power_w": 0.5, "ambient_c": 25}
        rating = {"designator": des, "stress": "VDS", "applied": 10}
        return [
            _a("component_derating", {"checks": [{**rating, "rated": 30}]}),
            _a("thermal_margin", {**thermal, "r_theta_ja": 50, "tj_max": 150}),
            _a("component_derating", {"checks": [{**rating, "rated_key": "vds_max"}]}),
            _a("thermal_margin", thermal),
        ]

    def test_inline_values_still_require_a_real_designator(self):
        ctx = _ctx([_comp("Q1")], self.dir)
        for check in self._checks("Q9"):
            with self.subTest(params=check.params):
                r = evaluate(check, ctx)
                self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
                self.assertIn("没有位号 Q9", _txt(r))
                self.assertEqual(annotation_for(r.kind, r.note)[0], "EVIDENCE_MISSING")
        for check in self._checks("Q1")[:2]:
            self.assertEqual(evaluate(check, ctx).verdict, Verdict.PASS)

    def test_duplicate_designators_do_not_pick_the_first_device(self):
        for second in ("Q1", " q1 "):
            for ids in (("C1", "C2"), ("C2", "C1")):
                ctx = _ctx([_comp("Q1", ids[0])], self.dir)
                ctx.netlist.components["second"] = _comp(second, ids[1])
                for check in self._checks("Q1") + [_a("lcsc_supply_status", {"max_total_cost": 2})]:
                    with self.subTest(second=second, ids=ids, params=check.params):
                        r = evaluate(check, ctx)
                        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
                        self.assertIn("重复", _txt(r))
                        self.assertIn("Q1", _txt(r))
                        code, hint = annotation_for(r.kind, r.note)
                        self.assertEqual(code, "EVIDENCE_MISSING")
                        self.assertIn("重新导出网表", hint)

    def test_unique_designator_keeps_netlist_spelling_and_package_check(self):
        ctx = _ctx([_comp("Q1", "C2")], self.dir)
        for check in self._checks("q1")[2:]:
            result = evaluate(check, ctx)
            self.assertEqual(result.verdict, Verdict.FAIL)
            self.assertEqual(result.violations[0].designator, "Q1")
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot({
            "C2": {"package": "SOT-23", "fields": {"vds_max": 30, "r_theta_ja": 50, "tj_max": 150}},
        }))
        for check in self._checks("q1")[2:]:
            result = evaluate(check, ctx)
            self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
            self.assertIn("封装不一致", _txt(result))

    def _package_results(self, package, supplier, footprint):
        comp = _comp("Q1", "C1")
        comp.supplier_footprint = supplier
        comp.footprint_name = footprint
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot({
            "C1": {"package": package, "fields": {"vds_max": 30, "r_theta_ja": 50, "tj_max": 150}},
        }))
        ctx = _ctx([comp], self.dir)
        return [evaluate(check, ctx) for check in self._checks("Q1")[2:]]

    def test_package_conflict_cannot_be_masked_by_one_matching_field(self):
        for package, supplier, footprint in (
            ("0603", "0603", "R0805"),
            ("0603", "0805", "R0603"),
            ("SOT-23", "SOT-23", "SOT-223-3_L6.5-W3.4"),
            ("SOT-23", "", "SOT-23-5_L2.9-W1.6"),
            ("SOT-23-5", "SOT-23-5", "SOT-23-6_L2.9-W1.6"),
            ("SOP-8", "SOP-8", "ESOP-8_L4.9-W3.9-P1.27"),
            ("0603", "0603 / 0805", ""),
        ):
            for r in self._package_results(package, supplier, footprint):
                with self.subTest(kind=r.kind, package=package, supplier=supplier, footprint=footprint):
                    self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
                    self.assertIn("封装不一致", r.note)
                    self.assertIn("Supplier Footprint", r.note)
                    self.assertIn("FootprintName", r.note)
                    self.assertIn(footprint, r.note)
                    self.assertIn("封装", annotation_for(r.kind, r.note)[1])

    def test_package_requires_recognizable_evidence_only_when_declared(self):
        for supplier, footprint in (("", ""), ("SMD", "library_unknown"), ("", "project1234_0603abc")):
            for r in self._package_results("0603", supplier, footprint):
                with self.subTest(kind=r.kind, supplier=supplier, footprint=footprint):
                    self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
                    self.assertEqual(annotation_for(r.kind, r.note)[0], "EVIDENCE_MISSING")
        for r in self._package_results("", "", ""):
            self.assertEqual(r.verdict, Verdict.PASS)

    def test_package_aliases_and_explicit_pin_suffix_match(self):
        for package, supplier, footprint in (
            ("0603", "", "R0603"),
            ("0603", "0603", "LED0603-R-RD"),
            ("SO-8", "SOIC-8", "SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL"),
            ("SOT-23-5", "SOT23-5", "SOT-23-5_L2.9-W1.6"),
            ("SOT-223", "SOT-223", ""),
            ("TSSOP-20", "TSSOP-20", "TSSOP-20_L6.5-W4.4"),
        ):
            for r in self._package_results(package, supplier, footprint):
                with self.subTest(kind=r.kind, package=package, supplier=supplier, footprint=footprint):
                    self.assertEqual(r.verdict, Verdict.PASS, r.note)

    def test_unannotated_target_does_not_hide_independent_violation(self):
        ctx = _ctx([_comp("Q?", "C1"), _comp("U1", "C3")], self.dir)
        for check in self._checks("Q?"):
            with self.subTest(params=check.params):
                self.assertEqual(evaluate(check, ctx).verdict, Verdict.UNVERIFIABLE)
        for check in (_a("lcsc_supply_status", {}), _a("component_derating", {"checks": [
            {"designator": "Q?", "applied": 10, "rated": 30},
            {"designator": "U1", "applied": 11, "rated": 10},
        ]})):
            result = evaluate(check, ctx)
            self.assertEqual(result.verdict, Verdict.FAIL)
            self.assertEqual([v.designator for v in result.violations], ["U1"])
            self.assertIn("Q?", _txt(result))


class TestComponentDerating(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_ambiguous_datasheet_cannot_replace_low_voltage_rating(self):
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        check = _a("component_derating", {
            "checks": [{"designator": "Q1", "stress": "VDS", "applied": 20, "rated_key": "vds_max"}]
        })
        for fields in (
            '"vds_max":10,"vds_max":30',
            '"vds_max":10," VDS_MAX ":30',
            '"vds_max":{"value":10,"value":30,"unit":"V"}',
        ):
            with self.subTest(fields=fields):
                with open(os.path.join(self.dir, "datasheet-snapshot.json"), "w", encoding="utf-8-sig") as f:
                    f.write('{"parts":{"C1":{"fields":{' + fields + '}}}}')
                result = evaluate(check, ctx)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertIn("重复", _txt(result))

        thermal = _a("thermal_margin", {"designator": "Q1", "power_w": 1, "ambient_c": 25})
        fields = {"vds_max": 30, "r_theta_ja": 50, "tj_max": 150}
        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        for bad in (None, {"fields": {}}, {"fields": {"vds_max": True}},
                    {"fields": fields, "mpn": []}, {"fields": fields, "package": 42},
                    {"fields": {"vds_max": 30, " VDS_MAX ": 1}}):
            with self.subTest(bad=bad):
                data = _datasheet_snapshot({"C1": bad, "C2": {"fields": {
                    "r_theta_ja": 145, "tj_max": 150, "vds_max": 10}}})
                _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), data)
                with self.assertRaises(ds.DatasheetError):
                    ds.validate_datasheet_snapshot(data)
                for assertion in (thermal, check):
                    self.assertEqual(evaluate(assertion, ctx).verdict, Verdict.UNVERIFIABLE)
                    other = evaluate(assertion, _ctx([_comp("Q1", "C2")], self.dir))
                    self.assertEqual(other.verdict, Verdict.FAIL, _txt(other))
                facts = render_offline_snapshots_facts(self.dir)[0]
                self.assertIn("C1 的手册记录格式无效", facts)
                self.assertIn("145.0", facts)

        for key, value in (("pdf_sha256", "a" * 63), ("pdf_sha256", "z" * 64),
                           ("pdf_sha256", False), ("pdf_sha256", 10**63), ("pdf", ["a.pdf"])):
            entry = {key: value, "fields": fields}
            data = _datasheet_snapshot({"C1": entry, "C2": {"fields": {"r_theta_ja": 140, "tj_max": 150}}})
            _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), data)
            independent = evaluate(thermal, _ctx([_comp("Q1", "C2")], self.dir))
            self.assertEqual(independent.verdict, Verdict.FAIL, _txt(independent))
            for assertion in (check, thermal):
                with self.subTest(key=key, value=value, kind=assertion.kind):
                    result = evaluate(assertion, ctx)
                    self.assertEqual(result.verdict, Verdict.UNVERIFIABLE, _txt(result))
                    self.assertIn(key, _txt(result))
            with self.subTest(merge=value), self.assertRaisesRegex(ds.DatasheetError, key):
                ds.merge_datasheet_snapshot(data, "C1", {key: value, "fields": {"pd_max": 1}})

        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"fields": {"vds_max": 10**400}}}),
        )
        for assertion in (check, _a("thermal_margin", {"designator": "Q1", "power_w": 1, "ambient_c": 25})):
            with self.subTest(kind=assertion.kind):
                result = evaluate(assertion, ctx)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertIn("有限数值", _txt(result))

    def test_datasheet_underflow_cannot_become_zero(self):
        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        derating = _a("component_derating", {
            "checks": [{"designator": "Q1", "stress": "VDS", "applied": 20, "rated_key": "vds_max"}]
        })
        thermal = _a("thermal_margin", {"designator": "Q1", "power_w": 1, "ambient_c": 25})
        snap_path = os.path.join(self.dir, "datasheet-snapshot.json")

        for token in ("1e-400", "-1e-400", '{"value": 1e-400, "unit": "V"}'):
            with self.subTest(token=token):
                Path(snap_path).write_text(
                    '{"schema":1,"parts":{"C1":{"fields":{"vds_max":' + token + '}},'
                    '"C2":{"fields":{"r_theta_ja":145,"tj_max":150}}}}',
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ds.DatasheetError, "有限数值"):
                    ds.load_datasheet_snapshot(snap_path)
                self.assertEqual(evaluate(derating, ctx).verdict, Verdict.UNVERIFIABLE)
                other = evaluate(thermal, _ctx([_comp("Q1", "C2")], self.dir))
                self.assertEqual(other.verdict, Verdict.FAIL, _txt(other))
                facts = render_offline_snapshots_facts(self.dir)[0]
                self.assertIn("C1 的手册记录格式无效", facts)
                self.assertIn("145.0", facts)

        for zero_token in ("0", "0.0", "0e-400"):
            with self.subTest(zero_token=zero_token):
                Path(snap_path).write_text(
                    '{"schema":1,"parts":{"C1":{"fields":{"vds_max":' + zero_token + '}}}}',
                    encoding="utf-8",
                )
                loaded = ds.load_datasheet_snapshot(snap_path)
                self.assertEqual(loaded["parts"]["C1"]["fields"]["vds_max"]["value"], 0.0)

        for raw_val, src_unit, dst_unit in (
            (1e-322, "mV", "V"),
            (1e-321, "mV", "V"),
            (1e-318, "uA", "A"),
            (-1e-322, "mW", "W"),
        ):
            with self.subTest(raw_val=raw_val, src_unit=src_unit):
                val, err = ds.field_value_as({"value": raw_val, "unit": src_unit}, dst_unit)
                self.assertIsNone(val)
                self.assertIn("下溢", err)
        self.assertEqual(ds.field_value_as({"value": 0, "unit": "mV"}, "V"), (0.0, ""))
        self.assertEqual(ds.field_value_as({"value": 1e-9, "unit": "A"}, "A"), (1e-9, ""))

        base = {"schema": 1, "parts": {"C1": {"fields": {"vds_max": {"value": 1e-322, "unit": "mV"}}}}}
        incoming = {"fields": {"vds_max": {"value": 2e-322, "unit": "mV"}}}
        with self.assertRaisesRegex(ds.DatasheetError, "已拒绝合并"):
            ds.merge_datasheet_snapshot(base, "C1", incoming)
        updated = ds.merge_datasheet_snapshot(base, "C1", incoming, overwrite_fields=True)
        self.assertEqual(updated["parts"]["C1"]["fields"]["vds_max"]["value"], 2e-322)

    def test_pass_and_fail_inline_ratings(self):
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        # 24 ≤ 30 × 0.8 = 24：边界值必须通过
        r_ok = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 24, "rated": 30}]},
            ),
            ctx,
        )
        self.assertEqual(r_ok.verdict, Verdict.PASS, r_ok.note)

        r_fail = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 25, "rated": 30}]},
            ),
            ctx,
        )
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertIn("VDS ≤ 24", r_fail.violations[0].expected)
        self.assertIn("超过降额限值", r_fail.violations[0].detail)

        names = [f"Q{i}" for i in range(1, 33)]
        bank = _ctx([_comp(name, "C1") for name in names], self.dir)
        checks = [{"designator": name, "stress": "VDS", "applied": 25, "rated": 30} for name in names]
        batch = evaluate(_a("component_derating", {"checks": checks}), bank)
        self.assertIn("违规 32", _txt(batch))
        self.assertEqual([v["designator"] for v in batch.to_dict()["violations"]], names)
        for present, field in (([_comp("R1", "C2")], "note"), ([_comp("Q1", "C1")], "evidence")):
            with self.subTest(field=field):
                result = evaluate(_a("component_derating", {"checks": checks}), _ctx(present, self.dir))
                self.assertIn("Q32", result.to_dict()[field])

        # 超过绝对最大额定值：detail 必须点明
        r_abs = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 31, "rated": 30}]},
            ),
            ctx,
        )
        self.assertEqual(r_abs.verdict, Verdict.FAIL)
        self.assertIn("超过绝对最大额定值", r_abs.violations[0].detail)
        for applied, detail in ((8e-10, ""), (9e-10, "超过降额限值"), (1.1e-9, "超过绝对最大额定值")):
            with self.subTest(applied=applied):
                check = {"designator": "Q1", "stress": "I", "applied": applied, "rated": 1e-9}
                result = evaluate(_a("component_derating", {"checks": [check]}), ctx)
                self.assertEqual(result.verdict, Verdict.FAIL if detail else Verdict.PASS)
                if detail:
                    self.assertIn(detail, result.violations[0].detail)
                    self.assertIn("8e-10", result.violations[0].expected)

    def test_snapshot_rated_key_pass_fail_and_missing_evidence(self):
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"fields": {"vds_max": 30, "pd_max": 0.5}}}),
        )
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        params = {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 20, "rated_key": "vds_max"}]}
        r = evaluate(_a("component_derating", params), ctx)
        self.assertEqual(r.verdict, Verdict.PASS, r.note)

        custom = "revision-b.json"
        _write_json(os.path.join(self.dir, custom), _datasheet_snapshot({"C1": {"fields": {
            "vds_max": 10, "r_theta_ja": 80, "tj_max": 150}}}))
        thermal = {"designator": "Q1", "power_w": 1, "ambient_c": 20}
        for kind, config, verdict in (
            ("component_derating", params, Verdict.FAIL),
            ("component_derating", {"checks": [dict(params["checks"][0], applied=5)]}, Verdict.PASS),
            ("thermal_margin", thermal, Verdict.PASS),
            ("thermal_margin", dict(thermal, power_w=2), Verdict.FAIL),
            ("thermal_margin", dict(thermal, tj_max_key="missing"), Verdict.UNVERIFIABLE),
        ):
            with self.subTest(kind=kind, expected=verdict):
                result = evaluate(_a(kind, dict(config, snapshot=custom)), ctx)
                self.assertEqual(result.verdict, verdict, _txt(result))
                self.assertIn(custom, _txt(result))
        inline = evaluate(_a("thermal_margin", dict(thermal, snapshot=custom, tj_max=90, r_theta_ja=40)), ctx)
        self.assertNotIn(custom, _txt(inline))
        external = evaluate(_a("thermal_margin", dict(thermal, snapshot=os.path.join(self.dir, custom))), ctx)
        self.assertIn(custom, _txt(external))
        self.assertNotIn(self.dir, _txt(external))

        params_fail = {
            "checks": [{"designator": "Q1", "stress": "PD", "applied": 0.45, "rated_key": "pd_max"}]
        }
        r2 = evaluate(_a("component_derating", params_fail), ctx)
        self.assertEqual(r2.verdict, Verdict.FAIL)
        self.assertIn("0.4", r2.violations[0].expected)
        for rated, applied, expected in (
            (0, 0, Verdict.UNVERIFIABLE), (-1, 1, Verdict.UNVERIFIABLE),
            (13, 0.0000104, Verdict.PASS), (13, 0.0000104001, Verdict.FAIL),
        ):
            with self.subTest(rated=rated, applied=applied):
                fields = {"iout_max": {"value": rated, "unit": "uA"}}
                _write_json(os.path.join(self.dir, "datasheet-snapshot.json"),
                            _datasheet_snapshot({"C1": {"fields": fields}}))
                check = {"designator": "Q1", "rated_key": "iout_max", "applied": applied}
                result = evaluate(_a("component_derating", {"checks": [check]}), ctx)
                self.assertEqual(result.verdict, expected, _txt(result))

        # 手册快照里没有该字段 → UNVERIFIABLE
        r3 = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VGS", "applied": 5, "rated_key": "vgs_max"}]},
            ),
            ctx,
        )
        self.assertEqual(r3.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("vgs_max", _txt(r3))

        # 位号不在网表 → UNVERIFIABLE
        r4 = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q9", "stress": "VDS", "applied": 5, "rated_key": "vds_max"}]},
            ),
            ctx,
        )
        self.assertEqual(r4.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有位号 Q9", _txt(r4))

        # 位号无立创编号 → UNVERIFIABLE
        ctx_nolcsc = _ctx([_comp("Q1", "")], self.dir)
        r5 = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 5, "rated_key": "vds_max"}]},
            ),
            ctx_nolcsc,
        )
        self.assertEqual(r5.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有立创编号", _txt(r5))

    def test_missing_or_malformed_snapshot_and_mixed_results(self):
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        r = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 5, "rated_key": "vds_max"}]},
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺少数据手册快照", _txt(r))

        with open(os.path.join(self.dir, "datasheet-snapshot.json"), "w", encoding="utf-8") as f:
            f.write("[]")
        r2 = evaluate(
            _a(
                "component_derating",
                {"checks": [{"designator": "Q1", "stress": "VDS", "applied": 5, "rated_key": "vds_max"}]},
            ),
            ctx,
        )
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("格式无效", _txt(r2))

        # 一项内联违规 + 一项缺快照 → FAIL 且证据里注明无法核对项
        r3 = evaluate(
            _a(
                "component_derating",
                {
                    "checks": [
                        {"designator": "Q1", "stress": "VDS", "applied": 25, "rated": 30},
                        {"designator": "Q1", "stress": "VGS", "applied": 5, "rated_key": "vgs_max"},
                    ]
                },
            ),
            ctx,
        )
        self.assertEqual(r3.verdict, Verdict.FAIL)
        self.assertIn("无法核对", _txt(r3))

    def test_invalid_params_return_error(self):
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        bad = [
            ({}, "checks"),
            ({"checks": []}, "checks"),
            ({"checks": [{"designator": "Q1", "applied": 5}]}, "rated"),
            ({"checks": [{"designator": "Q1", "applied": -1, "rated": 30}]}, "applied"),
            ({"checks": [{"designator": "Q1", "applied": 5, "rated": 0}]}, "rated"),
            ({"checks": [{"designator": "Q1", "applied": 5, "rated": 30, "limit_ratio": 0}]}, "limit_ratio"),
            ({"checks": [{"designator": "Q1", "applied": 5, "rated": 30, "limit_ratio": 1.5}]}, "limit_ratio"),
            ({"checks": [{"designator": "", "applied": 5, "rated": 30}]}, "designator"),
            ({"checks": [{"designator": "Q1", "applied": 5, "rated": 30, "bogus": 1}]}, "不支持的字段"),
            ({"checks": [{"designator": "Q1", "applied": 5, "rated_key": ""}]}, "rated_key"),
        ]
        for params, needle in bad:
            with self.subTest(needle=needle):
                r = evaluate(_a("component_derating", params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR)
                self.assertIn(needle, _txt(r))


# --------------------------------------------------------------------------
# 4. 热余量断言
# --------------------------------------------------------------------------


class TestThermalMargin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_wrong_thermal_quantity_cannot_clear_the_gate(self):
        ctx = _ctx([_comp("U1", "C1")], self.dir)
        fields = {"r_theta_ja": 90, "tj_max": 125, "r_theta_jc": {"value": 3, "unit": "K/W"},
                  "RθJC": 3, "ta_max": {"value": 150, "unit": "°C"}, "pd_max": 2, "shared": 80}
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot({"C1": {"fields": fields}}))
        base = {"designator": "U1", "ambient_c": 25, "power_w": 1}
        self.assertEqual(evaluate(_a("thermal_margin", base), ctx).verdict, Verdict.FAIL)
        for mapping in ({"r_theta_key": "r_theta_jc"}, {"r_theta_key": "RθJC"},
                        {"tj_max_key": "ta_max"}, {"r_theta_key": "pd_max"},
                        {"r_theta_key": "shared", "tj_max_key": " SHARED "}):
            with self.subTest(mapping=mapping):
                params = {**base, **mapping}
                r = evaluate(_a("thermal_margin", params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR, _txt(r))
                self.assertIn(next(iter(mapping)), _txt(r))
                self.assertTrue(check_param_types("thermal_margin", params))

    def test_custom_thermal_keys_and_inline_overrides_remain_valid(self):
        ctx = _ctx([_comp("U1", "C1")], self.dir)
        fields = {"board_ja": {"value": 60, "unit": "K/W"}, "junction_limit": 125}
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot({"C1": {"fields": fields}}))
        params = {"designator": "U1", "ambient_c": 25, "power_w": 1,
                  "r_theta_key": "board_ja", "tj_max_key": "junction_limit"}
        self.assertEqual(evaluate(_a("thermal_margin", params), ctx).verdict, Verdict.PASS)
        params.update(r_theta_ja=90, r_theta_key="r_theta_jc")
        self.assertEqual(evaluate(_a("thermal_margin", params), ctx).verdict, Verdict.FAIL)

    def test_pass_and_fail_inline(self):
        ctx = _ctx([_comp("U1", "C1")], self.dir)
        # Tj = 40 + 0.5 × 62.5 = 71.25 ≤ 150 × 0.8 = 120 → PASS
        r = evaluate(
            _a(
                "thermal_margin",
                {"designator": "U1", "power_w": 0.5, "ambient_c": 40, "r_theta_ja": 62.5, "tj_max": 150},
            ),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.PASS, r.note)
        self.assertIn("Tj=71.25°C", _txt(r))
        self.assertIn("余量 48.75°C", _txt(r))

        # 提高功耗到 1.5W：Tj = 40 + 93.75 = 133.75 > 120 但 < 150 → 超降额限值
        r2 = evaluate(
            _a(
                "thermal_margin",
                {"designator": "U1", "power_w": 1.5, "ambient_c": 40, "r_theta_ja": 62.5, "tj_max": 150},
            ),
            ctx,
        )
        self.assertEqual(r2.verdict, Verdict.FAIL)
        self.assertIn("超过降额后的结温限值", r2.violations[0].detail)
        self.assertEqual(r2.violations[0].actual, "Tj=133.75°C")

        # 提高环境温度到 100°C：Tj = 100 + 31.25 = 131.25（仍 <150）；再提到 130°C → 161.25 > 150 绝对最高
        r3 = evaluate(
            _a(
                "thermal_margin",
                {"designator": "U1", "power_w": 0.5, "ambient_c": 130, "r_theta_ja": 62.5, "tj_max": 150},
            ),
            ctx,
        )
        self.assertEqual(r3.verdict, Verdict.FAIL)
        self.assertIn("超过最高结温", r3.violations[0].detail)
        params = {"designator": "U1", "power_w": 1, "r_theta_ja": 75, "tj_max": 125}
        for ambient, verdict, reading, reason in (
            (25, Verdict.PASS, "100.00", ""),
            (25.001, Verdict.FAIL, "100.001", "超过降额"),
            (25.0000000001, Verdict.FAIL, "100.0000000001", "超过降额"),
            (50.0000000001, Verdict.FAIL, "125.0000000001", "超过最高结温"),
        ):
            with self.subTest(ambient=ambient):
                result = evaluate(_a("thermal_margin", dict(params, ambient_c=ambient)), ctx)
                self.assertEqual(result.verdict, verdict, _txt(result))
                self.assertIn(f"Tj={reading}°C", _txt(result))
                if reason:
                    self.assertEqual(result.violations[0].actual, f"Tj={reading}°C")
                    self.assertIn(reason, result.violations[0].detail)
                    self.assertNotIn("余量 -0.00°C", _txt(result))
        huge = dict(params, ambient_c=25, power_w=1e308)
        result = evaluate(_a("thermal_margin", huge), ctx)
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        self.assertNotIn("inf", _txt(result))

    def test_snapshot_driven_thermal_params_and_missing_evidence(self):
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"fields": {"r_theta_ja": 62.5, "tj_max": 150}}}),
        )
        ctx = _ctx([_comp("U1", "C1")], self.dir)
        params = {"designator": "U1", "power_w": 0.5, "ambient_c": 25}
        r = evaluate(_a("thermal_margin", params), ctx)
        self.assertEqual(r.verdict, Verdict.PASS, r.note)
        self.assertIn("C1.r_theta_ja", _txt(r))

        # 缺最高结温字段 → UNVERIFIABLE
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"fields": {"r_theta_ja": 62.5}}}),
        )
        r2 = evaluate(_a("thermal_margin", params), ctx)
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("tj_max", _txt(r2))

        # 缺快照文件 → UNVERIFIABLE
        os.remove(os.path.join(self.dir, "datasheet-snapshot.json"))
        r3 = evaluate(_a("thermal_margin", params), ctx)
        self.assertEqual(r3.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺少数据手册快照", _txt(r3))

        # 位号不在网表 → UNVERIFIABLE
        r4 = evaluate(_a("thermal_margin", {**params, "designator": "U9"}), ctx)
        self.assertEqual(r4.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("没有位号 U9", _txt(r4))

        # 非法热参数（<=0）→ UNVERIFIABLE
        r5 = evaluate(_a("thermal_margin", {**params, "r_theta_ja": 62.5, "tj_max": 150.0}), ctx)
        self.assertEqual(r5.verdict, Verdict.PASS, r5.note)

    def test_invalid_params_return_error(self):
        ctx = _ctx([_comp("U1", "C1")], self.dir)
        base = {"designator": "U1", "power_w": 0.5, "ambient_c": 25}
        bad = [
            ({**base, "designator": ""}, "designator"),
            ({**base, "power_w": -0.1}, "power_w"),
            ({**base, "ambient_c": -300}, "ambient_c"),
            ({**base, "r_theta_ja": 0}, "r_theta_ja"),
            ({**base, "tj_max": -1}, "tj_max"),
            ({**base, "limit_ratio": 0}, "limit_ratio"),
            ({**base, "extra": 1}, "不支持的字段"),
            ({**base, "snapshot": ""}, "snapshot"),
        ]
        for params, needle in bad:
            with self.subTest(needle=needle):
                r = evaluate(_a("thermal_margin", params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR)
                self.assertIn(needle, _txt(r))


# --------------------------------------------------------------------------
# 5. SPICE 工作点
# --------------------------------------------------------------------------


NGSPICE_TEXT = """
Circuit: rc filter

Node                                   Voltage
----                                   -------
vin                              5.000000e+00
vout                             3.312000e+00

Source                                 Current
------                                 -------
v1                              -6.624000e-04
"""


class TestSpiceOperatingPoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_ambiguous_signals_cannot_hide_an_out_of_window_value(self):
        ctx = _ctx([], self.dir)
        check = _a("spice_operating_point", {"snapshot": "working-point.log", "checks": [
            {"kind": "node", "name": "vout", "min": 3.2, "max": 3.4},
            {"kind": "current", "name": "v1", "max": 0},
        ]})
        for raw in (
            '{"nodes":{"vout":1,"vout":3.3},"currents":{"v1":-1}}',
            '{"nodes":{"vout":3.3},"currents":{"v1":1,"v1":-1}}',
            "Node Voltage\nvout 3.3\nV(vout) 1\nSource Current\nv1 -1",
            "Node Voltage\nvout 3.3\nSource Current\nv1 -1\nv1 1",
            "Node Voltage\nvout 3.3\n\nNode Voltage\nvin 5\nSource Current\nv1 -1",
            "Node Voltage\nvout 3.3\nSource Current\nv1 -1\n\nSource Current\nv2 1",
        ):
            with self.subTest(raw=raw):
                with open(os.path.join(self.dir, "working-point.log"), "w", encoding="utf-8") as f:
                    f.write(raw)
                result = evaluate(check, ctx)
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertIn("重复", _txt(result))

    def test_parse_ngspice_text_and_json_loader(self):
        result = sp.parse_ngspice_text(NGSPICE_TEXT)
        self.assertEqual(result["nodes"]["vout"], 3.312)
        self.assertEqual(result["nodes"]["vin"], 5.0)
        self.assertEqual(result["currents"]["v1"], -0.0006624)
        self.assertIsNone(sp.lookup_signal(result, "node", "missing"))
        self.assertAlmostEqual(sp.lookup_signal(result, "node", "VOUT"), 3.312)

        with self.assertRaises(sp.SpiceError) as cm:
            sp.parse_ngspice_text("no tables here")
        self.assertIn("没有可解析", str(cm.exception))

    def test_current_alias_is_symmetric_and_never_truncates_the_source_name(self):
        result = sp.validate_operating_point({"nodes": {"v1": 3}, "currents": {"V10#branch": -1, "v1": 2}})
        self.assertEqual(sp.lookup_signal(result, "current", "v1"), 2)
        self.assertEqual(sp.lookup_signal(result, "current", " V1#BRANCH "), 2)
        self.assertEqual(sp.lookup_signal(result, "current", "v10"), -1)
        self.assertIsNone(sp.lookup_signal(result, "node", "v1#branch"))
        with self.assertRaises(sp.SpiceError):
            sp.validate_operating_point({"nodes": {"v1": 3}, "currents": {"#branch": 1}})

    def test_similar_current_names_cannot_mask_a_missing_or_failing_source(self):
        ctx = _ctx([], self.dir)
        check = _a("spice_operating_point", {
            "snapshot": "op.log", "checks": [{"kind": "current", "name": "V1", "max": 0}],
        })
        for rows, expected in (
            ("v10#branch -0.1", Verdict.UNVERIFIABLE),
            ("v10#branch -0.1\nv1#branch 0.2", Verdict.FAIL),
            ("v1#branch 0.2\nv10#branch -0.1", Verdict.FAIL),
            ("v10#branch 0.1\nv1#branch -0.2", Verdict.PASS),
        ):
            with self.subTest(rows=rows):
                with open(os.path.join(self.dir, "op.log"), "w", encoding="utf-8") as f:
                    f.write("Node Voltage\nvin 5\nSource Current\n" + rows + "\n")
                result = evaluate(check, ctx)
                self.assertEqual(result.verdict, expected)
                if expected == Verdict.FAIL:
                    self.assertEqual(result.violations[0].actual, "0.2 A")

    def test_spice_picoamp_limits_are_closed_without_hidden_tolerance(self):
        ctx = _ctx([], self.dir)
        for suffix in ("log", "json"):
            for token, expected in (
                ("1e-400", Verdict.UNVERIFIABLE), ("-1E-400", Verdict.UNVERIFIABLE),
                ("0.00e-400", Verdict.PASS), ("-0.0E+12", Verdict.PASS), ("1e-300", Verdict.FAIL),
            ):
                with self.subTest(suffix=suffix, token=token):
                    name = f"zero.{suffix}"
                    payload = ('{"nodes":{"vin":5},"currents":{"v1":' + token + '}}' if suffix == "json"
                               else f"Node Voltage\nvin 5\nSource Current\nv1#branch {token}\n")
                    Path(self.dir, name).write_text(payload, encoding="utf-8")
                    result = evaluate(_a("spice_operating_point", {
                        "snapshot": name, "checks": [{"kind": "current", "name": "v1", "min": 0, "max": 0}],
                    }), ctx)
                    self.assertEqual(result.verdict, expected, _txt(result))
                    if expected == Verdict.UNVERIFIABLE:
                        self.assertIn("下溢", _txt(result))
        for edge, limit, outside in (("max", 1e-12, 1.5e-12), ("min", -1e-12, -1.5e-12),
                                     ("max", 0, 5e-13), ("min", 0, -5e-13)):
            for actual, verdict in ((limit, Verdict.PASS), (outside, Verdict.FAIL)):
                with self.subTest(edge=edge, limit=limit, actual=actual):
                    with open(os.path.join(self.dir, "leak.log"), "w", encoding="utf-8") as f:
                        f.write(f"Node Voltage\nvin 5\nSource Current\nv1#branch {actual}\n")
                    r = evaluate(_a("spice_operating_point", {
                        "snapshot": "leak.log", "checks": [{"kind": "current", "name": "v1", edge: limit}],
                    }), ctx)
                    self.assertEqual(r.verdict, verdict, _txt(r))

    def test_spice_report_distinguishes_close_voltage_and_limit(self):
        ctx = _ctx([], self.dir)
        _write_json(os.path.join(self.dir, "spice-operating-point.json"), {"nodes": {"out": 3.3000002}})
        r = evaluate(_a("spice_operating_point", {
            "checks": [{"kind": "node", "name": "out", "min": 3, "max": 3.3000001}],
        }), ctx)
        self.assertEqual(r.verdict, Verdict.FAIL)
        self.assertEqual(r.violations[0].actual, "3.3000002 V")
        self.assertIn("3.3000001", r.violations[0].expected)

    def test_damaged_measurement_cannot_hide_conflicting_rows(self):
        path = Path(self.dir, "broken.log")
        for header, kind, name, alias in (
            ("Node Voltage", "node", "out", "V(OUT)"),
            ("Source Current", "current", "v1", "V1#branch"),
        ):
            check = _a("spice_operating_point", {
                "snapshot": path.name, "checks": [{"kind": kind, "name": name, "max": 1}],
            })
            for token in ("1.23e+", "-0,25", "*****", "2.0 extra"):
                with self.subTest(header=header, token=token):
                    text = f"{header}\n{name} 0.5\nbad {token}\n{alias} 5\n"
                    path.write_text(text, encoding="utf-8")
                    self.assertEqual(evaluate(check, _ctx([], self.dir)).verdict, Verdict.UNVERIFIABLE)
                    with self.assertRaisesRegex(sp.SpiceError, "bad"):
                        sp.parse_ngspice_text(text)

    def test_empty_table_stops_before_indented_model_parameters(self):
        tail = " Resistor models (Simple linear resistor)\n      model R\n\n        rsh 0\n"
        for header, other, kind in (
            ("Source Current", "Node Voltage\nvin 5\n", "current"),
            ("Node Voltage", "Source Current\nv1#branch -0.1\n", "node"),
        ):
            with self.subTest(header=header):
                empty = header + "\n------ -------\n\n" + tail
                with self.assertRaises(sp.SpiceError):
                    sp.parse_ngspice_text(empty)
                path = Path(self.dir, "empty.log")
                path.write_text(other + empty, encoding="utf-8")
                check = _a("spice_operating_point", {
                    "snapshot": path.name, "checks": [{"kind": kind, "name": "rsh", "max": 0}],
                })
                result = evaluate(check, _ctx([], self.dir))
                self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                self.assertEqual(sp.parse_ngspice_text(empty + other), sp.parse_ngspice_text(other))

    def test_real_ngspice41_log_does_not_leak_model_parameter_tables(self):
        """真实 ngspice-41 -b 输出：Source 表后紧跟 Resistor models / Vsource 参数表。"""
        text = (
            "******\n** ngspice-41 : Circuit level simulation program\n******\n"
            "Circuit: * rc filter\nDoing analysis at TEMP = 27.000000 and TNOM = 27.000000\n"
            "No. of Data Rows : 1\n"
            "\tNode                                  Voltage\n"
            "\t----                                  -------\n"
            "\tvout                             2.500000e+00\n"
            "\tvin                              5.000000e+00\n\n"
            "\tSource\tCurrent\n\t------\t-------\n\n"
            "\tv1#branch                        -2.50000e-03\n\n"
            " Resistor models (Simple linear resistor)\n      model                     R\n\n"
            "        rsh                     0\n     narrow                     0\n"
            "       defw                 1e-05\n\n"
            " Vsource: Independent voltage source\n     device                    v1\n"
            "         dc                     5\n      acmag                     0\n"
            "          i               -0.0025\n          p               -0.0125\n"
        )
        result = sp.parse_ngspice_text(text)
        self.assertEqual(result["simulator"], "ngspice-41")
        self.assertEqual(result["nodes"], {"vout": 2.5, "vin": 5.0})
        self.assertEqual(result["currents"], {"v1#branch": -0.0025})
        self.assertAlmostEqual(sp.lookup_signal(result, "current", "v1"), -0.0025)
        self.assertAlmostEqual(sp.lookup_signal(result, "current", "V1#BRANCH"), -0.0025)
        self.assertIsNone(sp.lookup_signal(result, "current", "rsh"))

        path = os.path.join(self.dir, "op.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(NGSPICE_TEXT)
        self.assertEqual(sp.load_operating_point(path)["nodes"]["vout"], 3.312)

        jpath = os.path.join(self.dir, "op.json")
        _write_json(jpath, {"schema": 1, "simulator": "ngspice-42", "nodes": {"vout": 3.3}})
        loaded = sp.load_operating_point(jpath)
        self.assertEqual(loaded["simulator"], "ngspice-42")
        self.assertEqual(loaded["nodes"], {"vout": 3.3})
        self.assertEqual(loaded["currents"], {})

    def test_invalid_operating_point_snapshots(self):
        bad_cases = [
            ([], "顶层"),
            ({"nodes": []}, "nodes"),
            ({"nodes": {}}, "不能为空"),
            ({"currents": {}}, "不能为空"),
            ({"nodes": None, "currents": {"v1": 1}}, "nodes"),
            ({"nodes": {"vout": "3.3"}}, "有限数值"),
            ({"nodes": {"vout": True}}, "有限数值"),
            ({"nodes": {"vout": float("inf")}}, "有限数值"),
            ({"nodes": {"vout": 3.3}, "currents": {"i1": "x"}}, "currents"),
            ({"schema": 2, "nodes": {"vout": 3.3}}, "schema"),
        ]
        for payload, needle in bad_cases:
            with self.subTest(needle=needle):
                with self.assertRaises(sp.SpiceError) as cm:
                    sp.validate_operating_point(payload)
                self.assertIn(needle, str(cm.exception))

        bad_json = os.path.join(self.dir, "bad.json")
        with open(bad_json, "w", encoding="utf-8") as f:
            f.write("[1, 2")
        with self.assertRaises(sp.SpiceError):
            sp.load_operating_point(bad_json)
        with self.assertRaises(sp.SpiceError) as cm2:
            sp.load_operating_point(os.path.join(self.dir, "missing.json"))
        self.assertIn("不存在", str(cm2.exception))

    def test_pass_and_fail_checks_on_json_and_text(self):
        ctx = _ctx([], self.dir)
        _write_json(
            os.path.join(self.dir, "spice-operating-point.json"),
            {
                "schema": 1,
                "simulator": "ngspice-42",
                "netlist": "rc.cir",
                "nodes": {"vout": 3.312, "vin": 5.0},
                "currents": {"v1": -0.0006624},
            },
        )
        params = {
            "checks": [
                {"kind": "node", "name": "vout", "min": 3.234, "max": 3.366},
                {"kind": "node", "name": "VIN", "min": 4.9},
                {"kind": "current", "name": "v1", "max": 0},
            ]
        }
        r = evaluate(_a("spice_operating_point", params), ctx)
        self.assertEqual(r.verdict, Verdict.PASS, r.note)
        self.assertIn("违规 0，无法核对 0", _txt(r))

        r_fail = evaluate(
            _a(
                "spice_operating_point",
                {"checks": [{"kind": "node", "name": "vout", "min": 3.4, "max": 3.6}]},
            ),
            ctx,
        )
        self.assertEqual(r_fail.verdict, Verdict.FAIL)
        self.assertEqual(r_fail.violations[0].designator, "vout")
        self.assertEqual(r_fail.violations[0].actual, "3.312 V")

        nodes = {f"rail{i}": 5.0 for i in range(32)}
        _write_json(os.path.join(self.dir, "bank.json"), {"nodes": nodes, "currents": {"v_in#branch": -1}})
        checks = [{"kind": "node", "name": name, "max": 3.6} for name in nodes]
        checks.append({"kind": "current", "name": "v_in", "min": -0.25})
        bank = evaluate(_a("spice_operating_point", {"snapshot": "bank.json", "checks": checks}), ctx)
        self.assertIn("违规 33", _txt(bank))
        rows = bank.to_dict()["violations"]
        self.assertEqual(len(rows), 33)
        self.assertEqual([v["net"] for v in rows[:-1]], list(nodes))
        self.assertIn("v_in", rows[-1]["expected"])

        # 文本输出也可直接作为快照（使用 .txt 快照名，扩展名与内容一致）
        with open(os.path.join(self.dir, "op-text.txt"), "w", encoding="utf-8") as f:
            f.write(NGSPICE_TEXT)
        r_txt = evaluate(
            _a(
                "spice_operating_point",
                {
                    "snapshot": "op-text.txt",
                    "checks": [{"kind": "node", "name": "vout", "min": 3.2, "max": 3.4}],
                },
            ),
            ctx,
        )
        self.assertEqual(r_txt.verdict, Verdict.PASS, r_txt.evidence or r_txt.note)

    def test_unverifiable_when_snapshot_or_signal_missing_or_malformed(self):
        ctx = _ctx([], self.dir)
        checks = {"checks": [{"kind": "node", "name": "vout", "min": 3.2, "max": 3.4}]}
        r = evaluate(_a("spice_operating_point", checks), ctx)
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("缺少 SPICE 工作点快照", _txt(r))

        _write_json(
            os.path.join(self.dir, "spice-operating-point.json"),
            {"schema": 1, "nodes": {"vin": 5.0}},
        )
        r2 = evaluate(_a("spice_operating_point", checks), ctx)
        self.assertEqual(r2.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("结果中无此节点", _txt(r2))

        # 一项越界 + 一项缺失 → FAIL（已证明的违规定优先）
        r3 = evaluate(
            _a(
                "spice_operating_point",
                {
                    "checks": [
                        {"kind": "node", "name": "vin", "min": 4.0, "max": 4.5},
                        {"kind": "node", "name": "vout", "min": 3.2},
                    ]
                },
            ),
            ctx,
        )
        self.assertEqual(r3.verdict, Verdict.FAIL)
        self.assertIn("节点 vout", _txt(r3))

        with open(os.path.join(self.dir, "spice-operating-point.json"), "w", encoding="utf-8") as f:
            f.write("not json or ngspice output")
        r4 = evaluate(_a("spice_operating_point", checks), ctx)
        self.assertEqual(r4.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("格式无效", _txt(r4))

        _write_json(os.path.join(self.dir, "spice-operating-point.json"), {"nodes": {"vin": 5}})
        current = {"kind": "current", "name": "V1", "min": -0.1}
        missing = [{"kind": "node", "name": f"rail{i}", "min": 1} for i in range(10)]
        for extra in ([], [{"kind": "node", "name": "vin", "max": 4}]):
            with self.subTest(extra=extra):
                batch = evaluate(_a("spice_operating_point", {"checks": [*missing, current, *extra]}), ctx)
                self.assertEqual(batch.verdict, Verdict.FAIL if extra else Verdict.UNVERIFIABLE)
                self.assertIn("支路 V1", _txt(batch))
                if not extra:
                    self.assertIn("Source Current", annotation_for(batch.kind, batch.note, batch.evidence)[1])
        for expected, result in (
            ([".op", "snapshot"], r),
            (["Node Voltage", "nodes"], r2),
            (["assertboard spice", "JSON"], r4),
            (["Source Current", "currents", "#branch"], evaluate(
                _a("spice_operating_point", {"checks": [current]}), ctx)),
            (["Node Voltage", "Source Current"], evaluate(
                _a("spice_operating_point", {"checks": [*checks["checks"], current]}), ctx)),
        ):
            with self.subTest(expected=expected):
                code, hint = annotation_for(result.kind, result.note, result.evidence)
                self.assertEqual(code, "EVIDENCE_MISSING")
                for marker in expected:
                    self.assertIn(marker, hint)
        self.assertEqual(annotation_for("manual_confirm", "需要 SPICE 实测")[0], "MANUAL_JUDGMENT")

    def test_cli_spice_parses_text_and_json(self):
        txt = os.path.join(self.dir, "op.out")
        with open(txt, "w", encoding="utf-8") as f:
            f.write(NGSPICE_TEXT)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["spice", txt])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["nodes"]["vout"], 3.312)

        out = os.path.join(self.dir, "op.json")
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = cli_main(["spice", txt, "--json", out])
        self.assertEqual(rc2, 0)
        saved = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertEqual(saved["nodes"]["vin"], 5.0)

        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        Path(txt).write_text("Source Current\n------ -------\n\nv1#branch -0.25\n", encoding="utf-8")
        target = os.path.join(self.dir, "spice-operating-point.json")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli_main(["spice", txt, "--json", target]), 0)
        op = sp.load_operating_point(target)
        self.assertEqual(op["nodes"], {})
        self.assertEqual(op["currents"], {"v1#branch": -0.25})
        self.assertIn("v1#branch | -0.25 A", render_offline_snapshots_facts(self.dir)[0])
        _write_json(out, {"currents": op["currents"]})
        branch = {"kind": "current", "name": "V1", "min": -0.25}
        node = {"kind": "node", "name": "vin", "min": 3}
        for snapshot in ("op.out", "op.json", "spice-operating-point.json"):
            for checks, verdict in (([branch], Verdict.PASS), ([branch, node], Verdict.UNVERIFIABLE),
                                    ([dict(branch, min=-0.2), node], Verdict.FAIL)):
                with self.subTest(snapshot=snapshot, checks=checks):
                    result = evaluate(_a("spice_operating_point", {"snapshot": snapshot, "checks": checks}),
                                      _ctx([], self.dir))
                    self.assertEqual(result.verdict, verdict, _txt(result))
                    if node in checks:
                        self.assertIn("vin", _txt(result))

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc3 = cli_main(["spice", os.path.join(self.dir, "nope.out")])
        self.assertEqual(rc3, 2)
        self.assertIn("不存在", err.getvalue())

    def test_invalid_params_return_error(self):
        ctx = _ctx([], self.dir)
        bad = [
            ({}, "checks"),
            ({"checks": []}, "checks"),
            ({"checks": [{"kind": "voltage", "name": "vout", "min": 1}]}, "kind"),
            ({"checks": [{"kind": "node", "name": "", "min": 1}]}, "name"),
            ({"checks": [{"kind": "node", "name": "vout"}]}, "min 或 max"),
            ({"checks": [{"kind": "node", "name": "vout", "min": "3"}]}, "有限数"),
            ({"checks": [{"kind": "node", "name": "vout", "min": 4, "max": 3}]}, "min 不得大于 max"),
            ({"checks": [{"kind": "node", "name": "vout", "min": 1, "extra": 1}]}, "不支持的字段"),
            ({"checks": [{"kind": "node", "name": "vout", "min": 1}], "snapshot": ""}, "snapshot"),
        ]
        for params, needle in bad:
            with self.subTest(needle=needle):
                r = evaluate(_a("spice_operating_point", params), ctx)
                self.assertEqual(r.verdict, Verdict.ERROR)
                self.assertIn(needle, _txt(r))


# --------------------------------------------------------------------------
# 6. 注册表与规格一致性
# --------------------------------------------------------------------------


class TestSnapshotKindsRegistry(unittest.TestCase):
    NEW_KINDS = (
        "lcsc_supply_status",
        "component_derating",
        "thermal_margin",
        "spice_operating_point",
    )

    def test_new_kinds_registered_with_specs_and_valid_examples(self):
        kinds = available_kinds()
        self.assertEqual(len(kinds), 144)
        for k in self.NEW_KINDS:
            self.assertIn(k, kinds)
            self.assertIn(k, KIND_SPECS)
            self.assertIn(k, PARAM_TYPES)
            ex = KIND_SPECS[k]["example"]
            self.assertEqual(ex["kind"], k)
            self.assertEqual(check_param_types(k, ex["params"]), [], k)
            self.assertEqual(snapshot_intent_error(k, ex["params"]), "", k)

    def test_snapshot_intent_error_ignores_other_kinds(self):
        self.assertEqual(snapshot_intent_error("component_value", {"bogus": 1}), "")
        self.assertIn("params 须为对象", snapshot_intent_error("thermal_margin", []))

    def test_snapshot_loaders_reject_bad_paths_and_accept_pathlib(self):
        class RetInt:
            def __fspath__(self):
                return 123

        class RetBytes:
            def __fspath__(self):
                return b"a.json"

        class RaiseType:
            def __fspath__(self):
                raise TypeError("bad fspath")

        class RaiseValue:
            def __fspath__(self):
                raise ValueError("bad fspath value")

        bad_paths = (
            "a\x00b.json",
            "",
            "   ",
            None,
            123,
            True,
            b"a.json",
            RetInt(),
            RetBytes(),
            RaiseType(),
            RaiseValue(),
        )
        loaders = (
            ("supply", sup.load_supply_snapshot, sup.SnapshotError),
            ("datasheet", ds.load_datasheet_snapshot, ds.DatasheetError),
            ("pdf_extract", ds.extract_pdf_text, ds.DatasheetError),
            ("pdf_sha256", ds._sha256_file, ds.DatasheetError),
            ("spice", sp.load_operating_point, sp.SpiceError),
        )
        for label, loader, err_cls in loaders:
            for bad in bad_paths:
                with self.subTest(loader=label, bad=repr(bad)):
                    with self.assertRaises(err_cls) as cm:
                        loader(bad)
                    self.assertNotIn("不是合法 JSON", str(cm.exception))
                    self.assertIn("路径无效", str(cm.exception))

        with tempfile.TemporaryDirectory() as td:
            sup_path = Path(td) / "supply.json"
            sup_path.write_text(json.dumps({
                "schema": 1, "currency": "USD",
                "parts": {"C1": {"stock": 5, "lifecycle": "active"}},
            }), encoding="utf-8")
            self.assertEqual(sup.load_supply_snapshot(sup_path)["parts"]["C1"]["stock"], 5)

            ds_path = Path(td) / "datasheet.json"
            ds_path.write_text(json.dumps({
                "schema": 1,
                "parts": {"C1": {"fields": {"vds_max": 30}}},
            }), encoding="utf-8")
            self.assertEqual(ds.load_datasheet_snapshot(ds_path)["parts"]["C1"]["fields"]["vds_max"]["value"], 30.0)

            sp_json = Path(td) / "op.json"
            sp_json.write_text(json.dumps({"schema": 1, "nodes": {"vout": 3.3}}), encoding="utf-8")
            self.assertEqual(sp.load_operating_point(sp_json)["nodes"]["vout"], 3.3)

            sp_txt = Path(td) / "op.out"
            sp_txt.write_text("Node Voltage\n---- -------\nvout 3.3\n", encoding="utf-8")
            self.assertEqual(sp.load_operating_point(sp_txt)["nodes"]["vout"], 3.3)

            sp_bad_ext = Path(td) / "bad.json"
            sp_bad_ext.write_text("not json", encoding="utf-8")
            with self.assertRaisesRegex(sp.SpiceError, r"\.json"):
                sp.load_operating_point(sp_bad_ext)

    def test_datasheet_builder_and_merger_reject_malformed_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            pdf = Path(td) / "dummy.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            parsed = {"fields": {"vds_max": {"value": 30, "unit": "V"}}, "conflicts": {}}
            for bad_pkg in (123, False, ["0603"], {"name": "0603"}):
                with self.subTest(package=bad_pkg):
                    with self.assertRaisesRegex(ds.DatasheetError, "package"):
                        ds.build_datasheet_part_entry(pdf, parsed, lcsc="C1", package=bad_pkg)
                    with self.assertRaisesRegex(ds.DatasheetError, "package"):
                        ds.build_datasheet_part_entry(pdf, dict(parsed, package=bad_pkg), lcsc="C1")
            valid_entry, skipped = ds.build_datasheet_part_entry(pdf, dict(parsed, package=None), lcsc="C1")
            self.assertEqual(skipped, [])
            self.assertEqual(valid_entry["package"], "")

            base = {"schema": 1, "parts": {"C1": {"fields": {"vds_max": 30}}}}
            incoming = {"fields": {"vds_max": 20}}
            for bad_lcsc in (None, 123, False, ["C2"], "", "   ", "C1 C2"):
                with self.subTest(lcsc=bad_lcsc):
                    with self.assertRaisesRegex(ds.DatasheetError, "立创编号"):
                        ds.merge_datasheet_snapshot(base, bad_lcsc, incoming)
            for bad_src in (123, False, ["pdf"], {}):
                with self.subTest(source=bad_src):
                    with self.assertRaisesRegex(ds.DatasheetError, "source"):
                        ds.merge_datasheet_snapshot(base, "C2", incoming, source=bad_src)
                    with self.assertRaisesRegex(ds.DatasheetError, "source"):
                        ds.merge_datasheet_snapshot(None, "C2", incoming, source=bad_src)
            merged_none_src = ds.merge_datasheet_snapshot(None, " c2 ", incoming, source=None)
            self.assertEqual(merged_none_src["source"], "")
            self.assertIn("C2", merged_none_src["parts"])


class TestSupplySnapshotProducer(unittest.TestCase):
    """供应快照生产器：离线 HTML 解析、保守生命周期映射、显式联网与合并。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _html(part_over: dict | None = None, extra_web: dict | None = None) -> str:
        web = {
            "productCode": "C25804",
            "productModel": "0603WAF1002T5E",
            "stockNumber": 12672300,
            "stockSz": 12670000,
            "productCycle": "normal",
            "currencyType": "USD",
            "currencySymbol": "$",
            "minBuyNumber": 100,
            "productUnit": "Piece",
            "brandNameEn": "UNI-ROYAL",
            "pdfUrl": "https://datasheet.lcsc.com/example.pdf",
            "productPriceList": [
                {"ladder": 1000, "productPrice": "0.0011", "currencyPrice": 0.0011},
                {"ladder": 100, "productPrice": "0.0014", "currencyPrice": 0.0014},
                {"ladder": 100, "productPrice": "0.0014", "currencyPrice": 0.0014},
            ],
        }
        web.update(part_over or {})
        web.update(extra_web or {})
        page = {"props": {"pageProps": {"webData": web}}}
        return (
            "<html><head></head><body>"
            '<script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(page, ensure_ascii=False)
            + "</script></body></html>"
        )

    def _write_html(self, name: str, html: str) -> str:
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(html)
        return p

    def test_lifecycle_conservative_mapping(self):
        self.assertEqual(sf.map_lcsc_lifecycle("normal"), "active")
        self.assertEqual(sf.map_lcsc_lifecycle(" NRND "), "nrnd")
        self.assertEqual(sf.map_lcsc_lifecycle("EOL"), "eol")
        self.assertEqual(sf.map_lcsc_lifecycle("end-of-life"), "eol")
        for unknown in (None, "", "some-new-status", "discontinued??"):
            val = sf.map_lcsc_lifecycle(unknown)
            self.assertIn(val, sup.LIFECYCLE_VALUES)
            self.assertNotEqual(val, "active", unknown)

    def test_html_malformed_model_cannot_replace_a_verified_snapshot(self):
        out = Path(self.dir, "supply.json")
        original = sf.build_supply_snapshot([sf.parse_lcsc_product_html(self._html())])
        saved = json.dumps(original).encode()
        for model in (False, 0, [], {}, 123, ["R1"], {"mpn": "R1"}):
            with self.subTest(model=model):
                out.write_bytes(saved)
                page = self._write_html("bad.html", self._html({"productModel": model}))
                with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                    rc = cli_main(["supply", "--html", page, "--json", str(out)])
                self.assertEqual(rc, 2)
                self.assertIn("C25804", err.getvalue())
                self.assertIn("productModel", err.getvalue())
                self.assertEqual(out.read_bytes(), saved)
        for model, expected in ((None, ""), (" 00123 ", "00123")):
            item = sf.parse_lcsc_product_html(self._html({"productModel": model}))
            self.assertEqual(item["part"]["mpn"], expected)

    def test_html_underflow_cannot_be_exported_as_zero_price_or_zero_stock(self):
        page = self._html({"productPriceList": [
            {"ladder": 100, "currencyPrice": "TOKEN", "productPrice": "0.02"},
            {"ladder": 1000, "currencyPrice": 0.01},
        ]})
        for token in ("1e-400", "-1e-400", json.dumps("0." + "0" * 400 + "1")):
            with self.subTest(token=token):
                item = sf.parse_lcsc_product_html(page.replace('"TOKEN"', token))
                snap = sf.build_supply_snapshot([item])
                json.dumps(snap, allow_nan=False)
                part = snap["parts"]["C25804"]
                self.assertEqual(part["stock"], 12672300)
                self.assertNotIn("price_tiers", part)
                self.assertNotIn("unit_price", part)
        for token in ("0e-400", '"0.000"'):
            item = sf.parse_lcsc_product_html(page.replace('"TOKEN"', token))
            self.assertEqual(item["part"]["unit_price"], 0)
        with self.assertRaisesRegex(sup.SnapshotError, "stockNumber"):
            sf.parse_lcsc_product_html(self._html().replace("12672300", "1e-400"))

    def test_parse_html_to_valid_snapshot_with_tiers_and_moq(self):
        item = sf.parse_lcsc_product_html(self._html(), expected_lcsc="c25804")
        self.assertEqual(item["lcsc"], "C25804")
        self.assertEqual(item["currency"], "USD")
        snap = sf.build_supply_snapshot([item], captured_at="2026-12-27T12:00:00+08:00")
        part = sup.part_lookup(snap, "C25804")
        self.assertIsNotNone(part)
        self.assertEqual(part["stock"], 12672300)
        self.assertEqual(part["lifecycle"], "active")
        self.assertEqual(part["moq"], 100)
        self.assertEqual([t["qty"] for t in part["price_tiers"]], [100, 1000])
        self.assertEqual(sup.unit_price_at(part, 50), 0.0014)
        self.assertEqual(sup.unit_price_at(part, 1500), 0.0011)
        # 不能因重复档位的顺序、坏行位置或缺价，错用另一档单价核准预算。
        good = {"ladder": 100, "currencyPrice": 0.01}
        conflict = {"ladder": "100", "currencyPrice": "0.10"}
        ctx = _ctx([_comp("R1", "C25804", mpn=part["mpn"])], self.dir)
        for code in ("CNY", None, False, " usd "):
            with self.subTest(page_currency=code):
                parsed = sf.parse_lcsc_product_html(self._html({"currency": code}))
                snapshot = sf.build_supply_snapshot([parsed])
                _write_json(os.path.join(self.dir, "supply-snapshot.json"), snapshot)
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.PASS)
                result = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), ctx)
                expected = Verdict.PASS if code == " usd " else Verdict.UNVERIFIABLE
                self.assertEqual(result.verdict, expected, _txt(result))
                self.assertEqual("price_tiers" in parsed["part"], expected == Verdict.PASS)
                self.assertEqual("unit_price" in parsed["part"], expected == Verdict.PASS)
        for rows in (
            [good, conflict], [conflict, good], [good, None],
            [{"ladder": 1}, good], [good, {"ladder": 0, "currencyPrice": 1}],
            [good, {"ladder": 200, "currencyPrice": "0,02"}],
            [good, {"ladder": 200, "currencyPrice": 10**400}],
            [good, {"ladder": 200, "currencyPrice": False, "productPrice": 1}],
            [{**good, "currencyType": "CNY"}],
            [good, {"ladder": 200, "currencyPrice": 0.002, "currency": "EUR"}],
            [{**good, "currencyType": "USD", "currency": "JPY"}],
            [{**good, "currency": None}],
            [{**good, "currencyType": False}],
        ):
            with self.subTest(rows=rows):
                parsed = sf.parse_lcsc_product_html(self._html({"productPriceList": rows}))
                snapshot = sf.build_supply_snapshot([parsed])
                _write_json(os.path.join(self.dir, "supply-snapshot.json"), snapshot)
                self.assertEqual(evaluate(_a("lcsc_supply_status", {}), ctx).verdict, Verdict.PASS)
                budget = evaluate(_a("lcsc_supply_status", {"max_total_cost": 5}), ctx)
                self.assertEqual(budget.verdict, Verdict.UNVERIFIABLE, _txt(budget))
                self.assertNotIn("unit_price", parsed["part"])
                self.assertNotIn("price_tiers", parsed["part"])
        for value, expected in (("1,234.50", 1234.5), (0, 0.0)):
            rows = [{"ladder": 100, "currencyPrice": value, "currencyType": " usd ", "currency": "USD"}]
            parsed = sf.parse_lcsc_product_html(self._html({"productPriceList": rows}))
            self.assertEqual(parsed["part"]["unit_price"], expected)

    def test_refuses_fabricated_stock_mismatch_and_mixed_currency(self):
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html(self._html({"stockNumber": None, "stockSz": None}))
        for key, bad in (
            ("stockNumber", False), ("stockNumber", -1), ("stockNumber", 1.5),
            ("minBuyNumber", True), ("minBuyNumber", "invalid"), ("minBuyNumber", 0),
        ):
            with self.subTest(key=key, bad=bad), self.assertRaisesRegex(sup.SnapshotError, key):
                sf.parse_lcsc_product_html(self._html({key: bad}))
        for stock, expected in ((None, 12), ("0", 0), (0, 0)):
            parsed = sf.parse_lcsc_product_html(self._html({"stockNumber": stock, "stockSz": 12}))
            self.assertEqual(parsed["part"]["stock"], expected)
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html(self._html(), expected_lcsc="C20917")
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html("<html><body>verify captcha</body></html>")
        with self.assertRaises(sup.SnapshotError):
            sf.normalize_lcsc_code("R1")
        usd = sf.parse_lcsc_product_html(self._html())
        for code in ("CNY", None, False):
            with self.subTest(item_currency=code), self.assertRaisesRegex(sup.SnapshotError, "币种"):
                sf.build_supply_snapshot([dict(usd, currencyType=code)])
        self.assertEqual(sf.build_supply_snapshot([dict(usd, currencyType=" usd ")])["currency"], "USD")
        # 推荐商品先出现时，不能把它当成主商品，更不能用它满足错误的请求编号。
        page = json.loads(self._html().split('application/json">')[1].split("</script>")[0])
        main = page["props"]["pageProps"]["webData"]
        other = dict(main, productCode="C999", stockNumber=0)

        def render(data):
            return '<script id="__NEXT_DATA__">' + json.dumps(data) + "</script>"

        mixed = render({"recommended": [other], **page})
        incomplete = dict(main)
        del incomplete["productCode"]
        for broken in (None, {}, [main], incomplete, {"recommended": [main]}):
            payload = {"props": {"pageProps": {"webData": broken}}}
            if not broken or broken is incomplete:
                payload["recommended"] = [main]
            for requested in (None, "C25804"):
                with self.subTest(broken=broken, requested=requested), self.assertRaisesRegex(
                    sup.SnapshotError, "主商品"
                ):
                    sf.parse_lcsc_product_html(render(payload), expected_lcsc=requested)
        self.assertEqual(sf.parse_lcsc_product_html(mixed)["lcsc"], "C25804")
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html(mixed, expected_lcsc="C999")
        fallback = render({"items": [other, main]})
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html(fallback)
        self.assertEqual(sf.parse_lcsc_product_html(fallback, expected_lcsc="C999")["part"]["stock"], 0)
        ambiguous = render({"items": [main] + [None] * 70 + [dict(main, stockNumber=0)]})
        with self.assertRaises(sup.SnapshotError):
            sf.parse_lcsc_product_html(ambiguous, expected_lcsc="C25804")
        for code in (None, " ", "UNKNOWN", 0):
            with self.subTest(code=code), self.assertRaisesRegex(sup.SnapshotError, "币种"):
                sf.parse_lcsc_product_html(self._html({"currencyType": code}))
        for items in ([dict(usd, currency=None)], [usd, dict(usd, currency=" ")]):
            with self.subTest(items=len(items)), self.assertRaisesRegex(sup.SnapshotError, "币种"):
                sf.build_supply_snapshot(items)
        old_path = os.path.join(self.dir, "missing-currency.json")
        _write_json(old_path, {"parts": {"C1": {"stock": 5, "lifecycle": "active"}}})
        with self.assertRaisesRegex(sup.SnapshotError, "币种"):
            sf.build_supply_snapshot([usd], merge_path=old_path)
        tiers = [{"ladder": 1, "usdPrice": 0.12}]
        dollar = sf.parse_lcsc_product_html(self._html({"productPriceList": tiers}))
        self.assertEqual(dollar["part"]["unit_price"], 0.12)
        for rows in (tiers, [*tiers, {"ladder": 100, "currencyPrice": 0.5}]):
            with self.subTest(rows=len(rows)):
                local = sf.parse_lcsc_product_html(self._html({
                    "currencyType": " cny ", "currencySymbol": "¥", "productPriceList": rows,
                }))
                self.assertEqual(local["part"]["stock"], 12672300)
                self.assertIsNone(sup.unit_price_at(local["part"], 1))
        cny = sf.parse_lcsc_product_html(
            self._html({"productCode": "C100", "currencyType": "CNY", "currencySymbol": "¥"})
        )
        with self.assertRaises(sup.SnapshotError):
            sf.build_supply_snapshot([usd, cny])

    def test_cli_offline_html_merge_and_no_implicit_network(self):
        from unittest import mock

        p1 = self._write_html("p1.html", self._html())
        p2 = self._write_html("p2.html", self._html({"productCode": "C20917", "stockNumber": 500, "stockSz": 500}))
        out = os.path.join(self.dir, "supply-snapshot.json")

        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("不应联网")) as u_open:
            # 仅给 --lcsc 未加 --fetch：直接报错退出，绝不隐式联网
            with contextlib.redirect_stderr(io.StringIO()):
                rc0 = cli_main(["supply", "--lcsc", "C25804"])
            self.assertEqual(rc0, 2)
            u_open.assert_not_called()

            # --html 与 --lcsc 同时给且编号未在 HTML 中：报错而非联网补齐
            with contextlib.redirect_stderr(io.StringIO()):
                rc_missing = cli_main(["supply", "--html", p1, "--lcsc", "C20917"])
            self.assertEqual(rc_missing, 2)
            u_open.assert_not_called()

            with contextlib.redirect_stderr(io.StringIO()):
                rc1 = cli_main(["supply", "--html", p1, "--json", out])
            self.assertEqual(rc1, 0)
            # 已有 USD 快照合并 CNY 型号 → 拒绝混算币种
            p_cny = self._write_html(
                "p_cny.html",
                self._html({"productCode": "C999", "currencyType": "CNY", "currencySymbol": "¥"}),
            )
            with contextlib.redirect_stderr(io.StringIO()):
                rc_mix = cli_main(["supply", "--html", p_cny, "--merge", "--json", out])
            self.assertEqual(rc_mix, 2)
            unknown = self._write_html("unknown.html", self._html({"currencyType": None}))
            original = Path(out).read_bytes()
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli_main(["supply", "--html", unknown, "--merge", "--json", out]), 2)
            self.assertIn("币种", err.getvalue())
            self.assertEqual(Path(out).read_bytes(), original)
            page = self._html()
            for name, bad in (
                ("stock", page.replace('"stockNumber":', '"stockNumber": 0, "stockNumber":')),
                ("price", page.replace('"currencyPrice":', '"currencyPrice": 9, "currencyPrice":', 1)),
                ("scripts", page + self._html({"stockNumber": 0})),
                ("attribute", page.replace('id="__NEXT_DATA__"', 'data-id="__NEXT_DATA__"')),
                ("comment", "<!--" + page + "-->"),
                ("duplicate-id", page.replace("<script ", '<script id="other" ')),
                ("unclosed", page.replace("</script>", "")),
            ):
                with self.subTest(name=name), contextlib.redirect_stderr(io.StringIO()) as err:
                    path = self._write_html(name + ".html", bad)
                    self.assertEqual(cli_main(["supply", "--html", path, "--merge", "--json", out]), 2)
                    self.assertIn("__NEXT_DATA__", err.getvalue())
                    self.assertEqual(Path(out).read_bytes(), original)
            decoy = self._html({"stockNumber": 0}).replace('id="__NEXT_DATA__"', 'data-id="__NEXT_DATA__"')
            actual = page.replace('id="__NEXT_DATA__"', "ID = '__NEXT_DATA__'")
            self.assertEqual(sf.parse_lcsc_product_html(decoy + actual)["part"]["stock"], 12672300)
            with mock.patch.object(sf.json, "loads", side_effect=RecursionError):
                with self.assertRaisesRegex(sup.SnapshotError, "__NEXT_DATA__"):
                    sf.parse_lcsc_product_html(page)
            empty = self._write_html("empty-stock.html", self._html({"stockNumber": 0}))
            decoy_data = {"props": {"pageProps": {"webData": None}}, "recommended": [
                {"productCode": "C25804", "productModel": "0603WAF1002T5E", "stockNumber": 0,
                 "currencyType": "USD", "productCycle": "normal"}
            ]}
            decoy_path = self._write_html("decoy-stock.html", '<script id="__NEXT_DATA__">'
                                          + json.dumps(decoy_data) + "</script>")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli_main(["supply", "--html", decoy_path, "--merge", "--json", out]), 2)
                self.assertIn("主商品", err.getvalue())
                self.assertEqual(Path(out).read_bytes(), original)
            changed = self._write_html("other.html", self._html({"productModel": "OTHER"}))
            missing = self._write_html("missing.html", self._html({"productModel": None}))
            for paths in ([empty, p1], [p1, empty], [changed], [missing]):
                with self.subTest(paths=paths), contextlib.redirect_stderr(io.StringIO()) as err:
                    Path(out).write_bytes(original)
                    args = [arg for path in paths for arg in ("--html", path)]
                    self.assertEqual(cli_main(["supply", *args, "--merge", "--json", out]), 2)
                    self.assertIn("C25804", err.getvalue())
                    self.assertEqual(Path(out).read_bytes(), original)
            # 同批完全一致的记录可去重，同一型号可在后续批次刷新库存。
            base = json.loads(original)
            base["parts"][" c25804 "] = base["parts"].pop("C25804")
            _write_json(out, base)
            with contextlib.redirect_stderr(io.StringIO()):
                rc = cli_main(["supply", "--html", empty, "--html", empty, "--merge", "--json", out])
            self.assertEqual(rc, 0)
            refreshed = sup.load_supply_snapshot(out)["parts"]
            self.assertEqual(list(refreshed), ["C25804"])
            self.assertEqual(refreshed["C25804"]["stock"], 0)
            u_open.assert_not_called()

        # 正常合并同币种两份不同型号，并保留原有型号
        with contextlib.redirect_stderr(io.StringIO()):
            rc2b = cli_main(["supply", "--html", p2, "--merge", "--json", out])
        self.assertEqual(rc2b, 0)
        snap = sup.load_supply_snapshot(out)
        self.assertEqual(set(snap["parts"]), {"C25804", "C20917"})
        self.assertEqual(snap["parts"]["C20917"]["stock"], 500)

    def test_cli_explicit_fetch_calls_urlopen(self):
        from unittest import mock

        html_bytes = self._html().encode("utf-8")

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n=-1):
                return html_bytes

        with mock.patch("urllib.request.urlopen", return_value=_Resp()) as u_open:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = cli_main(["supply", "--lcsc", "C25804", "--fetch"])
            self.assertEqual(rc, 0)
            self.assertEqual(u_open.call_count, 1)
            req = u_open.call_args[0][0]
            self.assertIn("https://www.lcsc.com/product-detail/C25804.html", req.full_url)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["parts"]["C25804"]["mpn"], "0603WAF1002T5E")


class TestDatasheetUnitAndPackageSafety(unittest.TestCase):
    """单位量纲安全、AMR 章节作用域、封装专属参数与快照直写/合并的回归测试。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _pdf_file(self, lines: list[str], name: str = "ds.pdf") -> str:
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(_make_pdf(lines))
        return path

    def test_unit_conversion_canonical_and_factor(self):
        self.assertEqual(ds.unit_factor("mW", "W"), 1e-3)
        self.assertEqual(ds.unit_factor("mA", "A"), 1e-3)
        self.assertEqual(ds.unit_factor("mV", "V"), 1e-3)
        self.assertEqual(ds.unit_factor("uA", "A"), 1e-6)
        self.assertEqual(ds.unit_factor("kV", "V"), 1e3)
        self.assertEqual(ds.unit_factor("K/W", "°C/W"), 1.0)
        self.assertIsNone(ds.unit_factor("mA", "W"))
        self.assertIsNone(ds.unit_factor("V", "A"))
        self.assertIsNone(ds.unit_factor("MW", "W"))  # 兆瓦不能误当毫瓦

    def test_kv_and_label_mw_mv_converted_and_wrong_dimension_rejected(self):
        text = "\n".join([
            "Pd(max): 500 mW",
            "VDS(max): 30000 mV",
            "Gate Current: 250 uA",  # 未知别名不应抽
            "Vgs(max): 12 mA",       # 量纲不符：拒绝
        ])
        r = ds.parse_datasheet_fields(text)
        f = r["fields"]
        self.assertAlmostEqual(f["pd_max"]["value"], 0.5, places=9)
        self.assertEqual(f["pd_max"]["unit"], "W")
        self.assertAlmostEqual(f["vds_max"]["value"], 30.0, places=9)
        self.assertEqual(f["vds_max"]["unit"], "V")
        self.assertNotIn("vgs_max", f)

        r2 = ds.parse_datasheet_fields("Power Dissipation 780 mW\nDrain-Source Voltage 30000 mV")
        self.assertAlmostEqual(r2["fields"]["pd_max"]["value"], 0.78, places=9)
        self.assertAlmostEqual(r2["fields"]["vds_max"]["value"], 30.0, places=9)

    def test_label_wrong_dimension_after_numbers_rejected(self):
        # 标签行数值后带异量纲独立单位 token：宁可不抽，也不能拿 mA 当 W
        r = ds.parse_datasheet_fields("Power Dissipation 100 mA\nVDS(max) 20 V")
        self.assertNotIn("pd_max", r["fields"])
        self.assertEqual(r["fields"]["vds_max"]["value"], 20.0)

    def test_input_voltage_only_mapped_inside_amr_section(self):
        text = "\n".join([
            "Electrical Characteristics",
            "Input Voltage 4.75V",          # EC 测试条件，不得映射为 vin_max
            "Absolute Maximum Ratings",
            "Input Voltage 15V",            # AMR 内裸标签允许
            "Output Current 1.2A",
            "Recommended Operating Conditions",
            "Input Voltage 12V",            # 离开 AMR 后不再允许裸标签
        ])
        r = ds.parse_datasheet_fields(text)
        self.assertAlmostEqual(r["fields"]["vin_max"]["value"], 15.0, places=9)
        self.assertAlmostEqual(r["fields"]["iout_max"]["value"], 1.2, places=9)
        # AMR 的 15V 与后文不应形成冲突（Recommended 段落的 12V 未被裸标签规则捕获）
        self.assertEqual(r["conflicts"], {})

    def test_family_matrix_requires_package_and_selects_right_row(self):
        text = "\n".join([
            "Type Power Rating",
            "0603 1/10W 75V",
            "0402 1/16W 50V",
        ])
        r_none = ds.parse_datasheet_fields(text)
        self.assertNotIn("pd_max", r_none["fields"])
        self.assertIn("0603", r_none["available_packages"])
        r_0402 = ds.parse_datasheet_fields(text, package="0402")
        self.assertAlmostEqual(r_0402["fields"]["pd_max"]["value"], 0.0625, places=9)
        self.assertEqual(r_0402["conflicts"], {})

    def test_package_specific_rtheta_and_note_power_override_general(self):
        text = "\n".join([
            "RthJA 100 °C/W",
            "SOT-223 package θJA = 90 °C/W",
            "Note: 1.2 W for SOT-223 and 2.2 W for TO-252.",
        ])
        r_gen = ds.parse_datasheet_fields(text)
        self.assertEqual(r_gen["fields"]["r_theta_ja"]["value"], 100.0)
        r_sot = ds.parse_datasheet_fields(text, package="SOT-223")
        self.assertEqual(r_sot["fields"]["r_theta_ja"]["value"], 90.0)
        self.assertAlmostEqual(r_sot["fields"]["pd_max"]["value"], 1.2, places=9)
        self.assertEqual(r_sot["superseded"]["r_theta_ja"], [100.0])
        r_to = ds.parse_datasheet_fields(text, package="TO-252")
        self.assertEqual(r_to["fields"]["r_theta_ja"]["value"], 100.0)
        self.assertAlmostEqual(r_to["fields"]["pd_max"]["value"], 2.2, places=9)

    def test_field_value_as_and_lookup_field_convert_manual_mw(self):
        # 手工编写的快照可能保留原始 mW：求值端同样必须换算
        snap = _datasheet_snapshot({
            "C9": {"fields": {"pd_max": {"value": 500, "unit": "mW"}, "vin_max": {"value": 3, "unit": "mA"}}}
        })
        val, err = ds.field_value_as(ds.lookup_field(snap, "C9", "pd_max"), "W")
        self.assertEqual(err, "")
        self.assertAlmostEqual(val, 0.5, places=9)
        val2, err2 = ds.field_value_as(ds.lookup_field(snap, "C9", "vin_max"), "V")
        self.assertIsNone(val2)
        self.assertIn("量纲不兼容", err2)

    def test_derating_and_thermal_evaluator_convert_manual_units(self):
        from decimal import Inexact, localcontext

        # 嵌入宿主可能为显示金额临时降低精度，不能改变板级判定或污染宿主标志位。
        _write_json(os.path.join(self.dir, "supply-snapshot.json"), _supply_snapshot({
            "C1": {"stock": 1, "lifecycle": "active", "unit_price": 10.04}
        }))
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        checks = [
            _a("lcsc_supply_status", {"max_total_cost": 10}),
            _a("component_derating", {"checks": [
                {"designator": "Q1", "stress": "VDS", "rated": 29.99, "applied": 24}]}),
            _a("thermal_margin", {"designator": "Q1", "power_w": 1, "ambient_c": 40,
                                  "r_theta_ja": 80.04, "tj_max": 150}),
        ]
        with localcontext() as host:
            host.prec = 3
            host.clear_flags()
            for check in checks:
                with self.subTest(kind=check.kind):
                    result = evaluate(check, ctx)
                    self.assertEqual(result.verdict, Verdict.FAIL, _txt(result))
            with self.subTest(conversion="mW"):
                self.assertEqual(ds.field_value_as({"value": 500.4, "unit": "mW"}, "W"), (0.5004, ""))
            self.assertEqual(host.prec, 3)
            self.assertFalse(host.flags[Inexact])

        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({
                "C1": {
                    "fields": {
                        "pd_max": {"value": 500, "unit": "mW"},
                        "r_theta_ja": {"value": 90000, "unit": "°C/W"},
                        "tj_max": {"value": 150, "unit": "°C"},
                    }
                }
            }),
        )
        ctx = _ctx([_comp("Q1", "C1")], self.dir)
        # 0.45 W ≤ 500 mW(=0.5 W) × 0.8(=0.4)? 0.45 > 0.4 → FAIL；若未换算 0.45 ≤ 400 会误判 PASS
        r = evaluate(
            _a("component_derating", {"checks": [{"designator": "Q1", "stress": "PD", "applied": 0.45, "rated_key": "pd_max"}]}),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.FAIL)
        r_pass = evaluate(
            _a("component_derating", {"checks": [{"designator": "Q1", "stress": "PD", "applied": 0.35, "rated_key": "pd_max"}]}),
            ctx,
        )
        self.assertEqual(r_pass.verdict, Verdict.PASS, r_pass.note)
        # 别名只决定规范单位，不改变快照取值键，也不猜测自定义字段。
        for key, unit, applied, expected in (
            ("Rated Power", "mW", 0.45, Verdict.FAIL),
            ("额定功率", "mW", 0.40, Verdict.PASS),
            ("PD", "mA", 0.35, Verdict.UNVERIFIABLE),
            ("V_DSS", "mV", 0.45, Verdict.FAIL),
            ("custom_power", "mW", 350, Verdict.PASS),
            ("pd_max", "mW", 0.45, Verdict.UNVERIFIABLE),
        ):
            with self.subTest(key=key, unit=unit):
                fields = {"PD" if key == "pd_max" else key: {"value": 500, "unit": unit}}
                _write_json(
                    os.path.join(self.dir, "datasheet-snapshot.json"),
                    _datasheet_snapshot({"C1": {"fields": fields}}),
                )
                check = {"designator": "Q1", "applied": applied, "rated_key": key}
                result = evaluate(_a("component_derating", {"checks": [check]}), ctx)
                self.assertEqual(result.verdict, expected, _txt(result))
        # 单位错误的 vin_max 不能当热阻用（℃/W 量纲不符 -> UNVERIFIABLE）
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({
                "C1": {"fields": {"r_theta_ja": {"value": 50, "unit": "V"}, "tj_max": {"value": 150, "unit": "°C"}}}
            }),
        )
        r_th = evaluate(
            _a("thermal_margin", {"designator": "Q1", "power_w": 0.5, "ambient_c": 25}),
            ctx,
        )
        self.assertEqual(r_th.verdict, Verdict.UNVERIFIABLE)

    def test_package_mismatch_between_snapshot_and_netlist_is_unverifiable(self):
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({
                "C1": {
                    "package": "TO-252",
                    "fields": {"pd_max": {"value": 2.2, "unit": "W"}},
                }
            }),
        )
        comp = _comp("Q1", "C1")  # footprint 0603
        ctx = _ctx([comp], self.dir)
        r = evaluate(
            _a("component_derating", {"checks": [{"designator": "Q1", "stress": "PD", "applied": 1.0, "rated_key": "pd_max"}]}),
            ctx,
        )
        self.assertEqual(r.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("封装不一致", _txt(r))
        # 封装一致（0603 vs 0603）时正常判定
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"package": "0603", "fields": {"pd_max": {"value": 0.5, "unit": "W"}}}}),
        )
        r2 = evaluate(
            _a("component_derating", {"checks": [{"designator": "Q1", "stress": "PD", "applied": 0.3, "rated_key": "pd_max"}]}),
            ctx,
        )
        self.assertEqual(r2.verdict, Verdict.PASS, r2.note)

        # 未声明封装时也应核对制造商型号，不能只认立创编号。
        fields = {"pd_max": 2, "r_theta_ja": 50, "tj_max": 150}
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({"C1": {"mpn": "MOS-30", "fields": fields}}),
        )
        checks = [
            _a("component_derating", {"checks": [{"designator": "Q1", "applied": 1, "rated_key": "pd_max"}]}),
            _a("thermal_margin", {"designator": "Q1", "power_w": 0.5, "ambient_c": 25}),
        ]
        for mpn in ("MOS-60", "", " MOS-30 "):
            board = _ctx([_comp("Q1", "C1", mpn=mpn)], self.dir)
            for check in checks:
                with self.subTest(mpn=mpn, kind=check.kind):
                    result = evaluate(check, board)
                    if mpn.strip() == "MOS-30":
                        self.assertEqual(result.verdict, Verdict.PASS, _txt(result))
                    else:
                        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
                        self.assertIn("MOS-30", _txt(result))
                        code, hint = annotation_for(result.kind, result.note, result.evidence)
                        self.assertEqual(code, "EVIDENCE_MISSING")
                        self.assertIn("Manufacturer Part", hint)
                        self.assertIn(mpn or "缺失", _txt(result))

    def test_build_part_entry_excludes_conflicts_and_records_provenance(self):
        pdf = self._pdf_file(["Pd(max): 0.5 W", "Pd(max): 0.6 W", "VDS(max): 30 V"])
        info = ds.extract_pdf_text(pdf)
        parsed = ds.parse_datasheet_fields(info["text"])
        self.assertTrue(parsed["conflicts"]["pd_max"])
        entry, skipped = ds.build_datasheet_part_entry(pdf, parsed, lcsc="c25804", mpn="X", package="SOT-23")
        self.assertEqual(skipped, ["pd_max"])
        self.assertNotIn("pd_max", entry["fields"])
        self.assertIn("vds_max", entry["fields"])
        self.assertEqual(len(entry["pdf_sha256"]), 64)
        self.assertTrue(entry["fields"]["vds_max"]["line"])
        # 全部字段冲突时不产出空快照
        with self.assertRaises(ds.DatasheetError):
            ds.build_datasheet_part_entry(pdf, {"fields": {"pd_max": parsed["fields"]["pd_max"]}, "conflicts": {"pd_max": [0.6]}}, lcsc="C1")

    def test_merge_snapshot_preserves_other_parts_and_protects_reviewed_values(self):
        e1 = {
            "mpn": "A",
            "pdf": "a.pdf",
            "package": "0603",
            "fields": {"pd_max": {"value": 0.1, "unit": "W", "line": "manual review"}},
        }
        base = ds.merge_datasheet_snapshot(None, "C1", e1, captured_at="2026-12-27T00:00:00+08:00")
        e2 = {
            "mpn": "B",
            "pdf": "b.pdf",
            "package": "SOT-223",
            "fields": {"pd_max": {"value": 1200, "unit": "mW"}},  # 与 1.2W 等价 → 不冲突且保留原值来源
        }
        merged = ds.merge_datasheet_snapshot(base, "C2", e2)
        self.assertEqual(set(merged["parts"]), {"C1", "C2"})
        # 给 C1 合并一个等价 mW 值：保留原 line
        e1_equiv = {"fields": {"pd_max": {"value": 100, "unit": "mW"}}}
        merged_eq = ds.merge_datasheet_snapshot(merged, "C1", e1_equiv)
        self.assertEqual(merged_eq["parts"]["C1"]["fields"]["pd_max"]["line"], "manual review")
        for label in ("  A  ", "   ", None):
            compatible = ds.merge_datasheet_snapshot(merged_eq, "C1", dict(e1_equiv, mpn=label))
            self.assertEqual(compatible["parts"]["C1"]["mpn"], "A")
        for invalid in (False, 123, ["A"]):
            with self.assertRaisesRegex(ds.DatasheetError, "mpn"):
                ds.merge_datasheet_snapshot(merged_eq, "C1", dict(e1_equiv, mpn=invalid))
        # 同名不同值默认拒绝；overwrite_fields=True 才覆盖
        e1_diff = {"fields": {"pd_max": {"value": 0.2, "unit": "W"}}}
        with self.assertRaises(ds.DatasheetError):
            ds.merge_datasheet_snapshot(merged_eq, "C1", e1_diff)
        over = ds.merge_datasheet_snapshot(merged_eq, "C1", e1_diff, overwrite_fields=True)
        self.assertEqual(over["parts"]["C1"]["fields"]["pd_max"]["value"], 0.2)
        # 皮安级限值的变化不能被固定绝对容差吞掉，换算等值时仍保留原出处。
        for key, unit, before, after in (
            ("rated_current", "A", 1e-12, 5e-13),
            ("leakage_limit", "A", 5e-13, 0),
            ("rated_current", "A", 1.0, 0.9999999999),
        ):
            with self.subTest(key=key, before=before, after=after):
                reviewed = {"value": before, "unit": unit, "line": "reviewed"}
                original = ds.merge_datasheet_snapshot(None, "C1", {"fields": {key: reviewed}})
                incoming = {"fields": {key: {"value": after, "unit": unit, "line": "revised"}}}
                with self.assertRaisesRegex(ds.DatasheetError, "overwrite-fields"):
                    ds.merge_datasheet_snapshot(original, "C1", incoming)
                updated = ds.merge_datasheet_snapshot(original, "C1", incoming, overwrite_fields=True)
                self.assertEqual(ds.lookup_field(updated, "C1", key), incoming["fields"][key])
                self.assertEqual(ds.lookup_field(original, "C1", key), reviewed)
                if before == 1e-12:
                    equivalent = {"fields": {key: {"value": 1e-6, "unit": "uA"}}}
                    same = ds.merge_datasheet_snapshot(original, "C1", equivalent)
                    self.assertEqual(ds.lookup_field(same, "C1", key), reviewed)
        # 自定义字段没有规范单位，数字相同也不能忽略单位变化。
        reviewed = {"value": 10, "unit": "mA", "line": "manual review"}
        custom = ds.merge_datasheet_snapshot(None, "C1", {"fields": {"load_budget": reviewed}})
        for unit in ("A", "V", "", "MA", "mA", " mA "):
            with self.subTest(unit=unit):
                incoming = {"fields": {"load_budget": {"value": 10, "unit": unit}}}
                if unit in ("mA", " mA "):
                    same = ds.merge_datasheet_snapshot(custom, "C1", incoming)
                    self.assertEqual(same["parts"]["C1"]["fields"]["load_budget"], reviewed)
                    continue
                with self.assertRaisesRegex(ds.DatasheetError, "load_budget.*--overwrite-fields"):
                    ds.merge_datasheet_snapshot(custom, "C1", incoming)
                updated = ds.merge_datasheet_snapshot(custom, "C1", incoming, overwrite_fields=True)
                self.assertEqual(updated["parts"]["C1"]["fields"]["load_budget"]["unit"], unit)
                self.assertEqual(custom["parts"]["C1"]["fields"]["load_budget"], reviewed)
        # 同编号不同封装拒绝混入
        with self.assertRaises(ds.DatasheetError):
            ds.merge_datasheet_snapshot(merged_eq, "C1", {"package": "0805", "fields": {"pd_max": {"value": 0.1, "unit": "W"}}})

    def test_cli_snapshot_and_merge_end_to_end_and_guards(self):
        p1 = self._pdf_file(["Power Dissipation 500 mW", "VDS(max): 30 V"], "mos.pdf")
        p2 = self._pdf_file(["Drain-Source Voltage 60 V"], "mos2.pdf")
        snap_path = os.path.join(self.dir, "out-ds.json")
        rc = cli_main(["datasheet", p1, "--lcsc", "C100", "--snapshot", snap_path,
                       "--package", "SOT-23", "--mpn", "MOS-30"])
        self.assertEqual(rc, 0)
        snap = ds.load_datasheet_snapshot(snap_path)
        self.assertAlmostEqual(snap["parts"]["C100"]["fields"]["pd_max"]["value"], 0.5, places=9)
        # 即使字段相同或允许覆盖数值，也不能将另一型号的额定值混入已有条目。
        original = Path(snap_path).read_bytes()
        # 同一型号的新版 PDF 不能成为旧字段的出处，即使显式允许覆盖冲突值。
        supplement = self._pdf_file(["Rated Current 2 A"], "supplement.pdf")
        for pdf, flags in ((supplement, []), (p2, ["--overwrite-fields"])):
            with self.subTest(revision=pdf), contextlib.redirect_stderr(io.StringIO()) as err:
                Path(snap_path).write_bytes(original)
                rc_mix = cli_main(["datasheet", pdf, "--lcsc", "C100", "--snapshot", snap_path,
                                   "--merge", "--mpn", "MOS-30", *flags])
                self.assertEqual(rc_mix, 2)
                self.assertIn("PDF 来源", err.getvalue())
                self.assertEqual(Path(snap_path).read_bytes(), original)
        Path(snap_path).write_bytes(original)
        entry = snap["parts"]["C100"]
        extra = {"pdf": "copy.pdf", "pdf_sha256": entry["pdf_sha256"].upper(),
                 "fields": {"rated_current": {"value": 2, "unit": "A"}}}
        extended = ds.merge_datasheet_snapshot(snap, "C100", extra)
        self.assertEqual(ds.lookup_field(extended, "C100", "rated_current")["value"], 2)
        self.assertEqual(extended["parts"]["C100"]["pdf"], entry["pdf"])
        with self.assertRaisesRegex(ds.DatasheetError, "PDF 来源"):
            ds.merge_datasheet_snapshot(snap, "C100", dict(extra, pdf_sha256=""))
        revision = {"pdf": "new.pdf", "pdf_sha256": "b" * 64, "fields": entry["fields"]}
        same = ds.merge_datasheet_snapshot(snap, "C100", revision)
        self.assertEqual(same["parts"]["C100"], entry)
        revision["fields"] = {key: dict(field, value=field["value"] * 2)
                              for key, field in entry["fields"].items()}
        replaced = ds.merge_datasheet_snapshot(snap, "C100", revision, overwrite_fields=True)
        self.assertEqual(replaced["parts"]["C100"]["pdf_sha256"], "b" * 64)
        for pdf, flags in ((p1, []), (p2, ["--overwrite-fields"])):
            with self.subTest(pdf=pdf), contextlib.redirect_stderr(io.StringIO()) as err:
                rc_mix = cli_main(["datasheet", pdf, "--lcsc", "c100", "--snapshot", snap_path,
                                   "--merge", "--mpn", "MOS-60", *flags])
                self.assertEqual(rc_mix, 2)
                self.assertIn("MOS-30", err.getvalue())
                self.assertIn("MOS-60", err.getvalue())
                self.assertEqual(Path(snap_path).read_bytes(), original)
        # 目标已存在且未加 --merge：拒绝覆盖
        with contextlib.redirect_stderr(io.StringIO()):
            rc_dup = cli_main(["datasheet", p2, "--lcsc", "C200", "--snapshot", snap_path])
        self.assertEqual(rc_dup, 2)
        # 合并新型号
        rc_m = cli_main(["datasheet", p2, "--lcsc", "C200", "--snapshot", snap_path, "--merge"])
        self.assertEqual(rc_m, 0)
        snap2 = ds.load_datasheet_snapshot(snap_path)
        self.assertEqual(set(snap2["parts"]), {"C100", "C200"})
        # 参数守卫：缺 --lcsc / --merge 无 --snapshot / --overwrite-fields 无 --merge
        for argv in (
            ["datasheet", p1, "--snapshot", snap_path + ".x"],
            ["datasheet", p1, "--lcsc", "C1", "--snapshot", snap_path + ".x", "--merge"],
            ["datasheet", p1, "--lcsc", "C1", "--overwrite-fields"],
            ["datasheet", p1, "--lcsc", "C1", "--package", "!!!"],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                rc_bad = cli_main(argv)
            self.assertEqual(rc_bad, 2, argv)
        self.assertFalse(os.path.exists(snap_path + ".x"))

    def test_doctor_reports_ngspice_probe(self):
        from unittest import mock

        from assertboard import doctor

        with mock.patch("shutil.which", return_value="/usr/bin/ngspice"):
            d = doctor.run_doctor(check_eda=False)
        self.assertTrue(d["simulation"]["ngspice_available"])
        self.assertIn("ngspice 可用", doctor.render_doctor_text(d))
        with mock.patch("shutil.which", return_value=None):
            d2 = doctor.run_doctor(check_eda=False)
        self.assertFalse(d2["simulation"]["ngspice_available"])
        self.assertIn("未检测到 ngspice", doctor.render_doctor_text(d2))


class TestSpiceWrappedNodeAndSnapshotDigest(unittest.TestCase):
    """ngspice V(3v3) 节点写法解析 + 盲审摘要离线快照事实通道回归测试。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _write_case_files(self, with_snapshots: bool = True) -> None:
        os.makedirs(os.path.join(self.dir, "export"), exist_ok=True)
        nl = {
            "version": "5",
            "projectId": "p",
            "components": {
                "c1": {
                    "props": {"Designator": "U1", "Value": "AMS1117", "Supplier Footprint": "SOT-223", "Supplier Part": "C6186", "DeviceName": "AMS1117"},
                    "pinInfoMap": {"1": {"name": "", "number": "1", "net": "GND"}, "2": {"name": "", "number": "2", "net": "3V3"}},
                }
            },
        }
        with open(os.path.join(self.dir, "export", "demo-netlist.net"), "w", encoding="utf-8") as f:
            json.dump(nl, f)
        with open(os.path.join(self.dir, "intent.md"), "w", encoding="utf-8") as f:
            f.write("# 测试\n\n## 热要求\n\nU1 结温不得超限。\n")
        if not with_snapshots:
            return
        _write_json(
            os.path.join(self.dir, "supply-snapshot.json"),
            _supply_snapshot({"C6186": {"stock": 12345, "lifecycle": "active", "unit_price": 0.2, "moq": 5}}),
        )
        _write_json(
            os.path.join(self.dir, "datasheet-snapshot.json"),
            _datasheet_snapshot({
                "C6186": {
                    "mpn": "AMS1117-3.3",
                    "pdf": "C6186.pdf",
                    "pdf_sha256": "a" * 64,
                    "package": "SOT-223",
                    "fields": {"tj_max": {"value": 125, "unit": "°C", "line": "Maximum junction temperature 125 C"}},
                }
            }),
        )
        _write_json(
            os.path.join(self.dir, "spice-operating-point.json"),
            {"schema": 1, "simulator": "ngspice-41", "nodes": {"3v3": 3.3, "vin": 5.0}, "currents": {"v_in#branch": -0.2}},
        )

    def test_v_wrapped_node_parsed_and_not_truncating_table(self):
        text = "\n".join([
            "\tNode\t\t\tVoltage",
            "\t----\t\t\t-------",
            "\tv_sense\t\t\t1.650000e+00",
            "\tV(3v3)\t\t\t3.300000e+00",
            "\tvin\t\t\t5.000000e+00",
            "",
            "\tSource\t\tCurrent",
            "\t------\t\t-------",
            "\tv_in#branch\t\t-2.05e-01",
        ])
        r = sp.parse_ngspice_text(text)
        self.assertEqual(r["nodes"], {"v_sense": 1.65, "3v3": 3.3, "vin": 5.0})
        self.assertEqual(r["currents"]["v_in#branch"], -0.205)
        self.assertEqual(sp.lookup_signal(r, "node", "3v3"), 3.3)
        self.assertEqual(sp.lookup_signal(r, "node", "V(3v3)"), 3.3)
        self.assertEqual(sp.lookup_signal(r, "node", "V(vin)"), 5.0)
        # 非电流支路仍保持 v1 <-> v1#branch 映射，不受节点归一化影响
        self.assertEqual(sp.lookup_signal(r, "current", "v_in"), -0.205)

    def test_blind_digest_unchanged_without_snapshots_and_complete_with_snapshots(self):
        from assertboard.crosscheck import build_blind_digest

        self._write_case_files(with_snapshots=False)
        d_plain = build_blind_digest(self.dir, {})
        self.assertNotIn("离线器件快照证据", d_plain)
        self.assertIn("器件数据手册与立创贴片库库存", d_plain)

        self._write_case_files(with_snapshots=True)
        d_snap = build_blind_digest(self.dir, {})
        self.assertIn("离线器件快照证据", d_snap)
        self.assertIn("12345", d_snap)  # 库存
        self.assertIn("0.2", d_snap)    # 价格
        self.assertIn("125", d_snap)    # Tj,max
        self.assertIn("SOT-223", d_snap)
        self.assertIn("3v3", d_snap)
        self.assertIn("-0.2", d_snap)
        self.assertIn("a" * 64, d_snap)  # pdf_sha256
        # 已提供的数据不再列为「未提供」
        self.assertNotIn("器件数据手册与立创贴片库库存", d_snap)
        self.assertNotIn("- 立创贴片库库存与价格快照", d_snap)
        for bad in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
            self.assertNotIn(bad, d_snap)
        self.assertIsNone(sp_re_abs(d_snap))
        fields = {
            "Rated Power": {"value": 500, "unit": "mW", "line": "original rating"},
            "vin_max": {"value": 12, "unit": "mA"},
            "tj_max": 125,
            "custom_current": {"value": 5, "unit": "mA"},
        }
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"),
                    _datasheet_snapshot({"C6186": {"fields": fields}}))
        digest = build_blind_digest(self.dir, {})
        for row in (
            "rated power | 0.5 | W | 归档 500.0 mW；original rating",
            "vin_max | 不可换算 | V | 归档 12.0 mA",
            "tj_max | 125.0 | °C | 归档未标单位",
            "custom_current | 5.0 | mA |",
        ):
            with self.subTest(row=row):
                self.assertIn(row, digest)
        self.assertNotIn("vin_max | 12.0 | V", digest)
        # 编号、字段名与信号名也来自外部快照，不能绕过盲审事实过滤。
        _write_json(os.path.join(self.dir, "supply-snapshot.json"), {
            "currency": "FAIL", "parts": {
                "C1": {"stock": 12, "mpn": "R|A", "lifecycle": "active"},
                "C2\nPASS": {"stock": 765432, "lifecycle": "active"},
            },
        })
        _write_json(os.path.join(self.dir, "datasheet-snapshot.json"),
                    _datasheet_snapshot({"C6186": {"fields": {"assertions": 987654, "pd_max": 1}}}))
        _write_json(os.path.join(self.dir, "spice-operating-point.json"), {
            "nodes": {"vin": 5, "C:/private-board/vout": 996633},
            "currents": {"V1#branch": -0.01, "UNVERIFIABLE": 882277},
        })
        cleaned = build_blind_digest(self.dir, {})
        for forbidden in ("private-board", "assertions", "PASS", "FAIL", "UNVERIFIABLE",
                          "765432", "987654", "996633", "882277"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, cleaned)
        self.assertIn("vin | 5.0 V", cleaned)
        self.assertIn("V1#branch | -0.01 A", cleaned)
        self.assertIn(r"R\|A", cleaned)
        self.assertIn("已省略", cleaned)

    def test_build_digest_primary_path_includes_snapshot_facts(self):
        from unittest import mock

        from assertboard.baseline import build_digest

        self._write_case_files(with_snapshots=True)
        with mock.patch("assertboard.baseline._pcb_path", return_value=os.path.join(self.dir, "no-pcb.epcb2")):
            d = build_digest(self.dir, include_track_rule_scope=True)
        self.assertIn("离线器件快照证据", d)
        self.assertIn("12345", d)
        self.assertNotIn("- 器件数据手册内容\n", d)
        for bad in ("PASS", "FAIL", "UNVERIFIABLE"):
            self.assertNotIn(bad, d)

    def test_partial_snapshots_only_list_remaining_missing_items(self):
        from assertboard.crosscheck import build_blind_digest
        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        self._write_case_files(with_snapshots=True)
        os.remove(os.path.join(self.dir, "supply-snapshot.json"))
        d = build_blind_digest(self.dir, {})
        self.assertIn("立创贴片库库存与价格快照", d)
        self.assertNotIn("器件数据手册与立创贴片库库存", d)
        # 数据手册仍在，不输出「器件数据手册内容」缺失项
        text, has_supply, has_ds, has_sp = render_offline_snapshots_facts(self.dir)
        self.assertFalse(has_supply)
        self.assertTrue(has_ds and has_sp)
        self.assertTrue(text)

    def test_invalid_snapshot_file_reported_unusable_not_fabricated(self):
        from assertboard.evidence.snapshot_digest import render_offline_snapshots_facts

        self._write_case_files(with_snapshots=True)
        with open(os.path.join(self.dir, "datasheet-snapshot.json"), "w", encoding="utf-8") as f:
            f.write('{"parts": {}}')  # 空 parts 违反校验
        text, has_supply, has_ds, has_sp = render_offline_snapshots_facts(self.dir)
        self.assertFalse(has_ds)
        self.assertTrue(has_supply and has_sp)
        self.assertIn("无法解析", text)
        self.assertIn("不可用", text)  # 不可读提示而非静默忽略后当作正常数据

        from assertboard.crosscheck import build_blind_digest

        broken = {"pdf_sha256": "FAIL-private", "fields": {"vds_max": 987654}}
        valid = {"fields": {"r_theta_ja": 123.75, "tj_max": 150}}
        for keep_good in (True, False):
            parts = {"C901": broken}
            if keep_good:
                parts["C902"] = valid
            _write_json(os.path.join(self.dir, "datasheet-snapshot.json"), _datasheet_snapshot(parts))
            text, has_supply, has_ds, has_sp = render_offline_snapshots_facts(self.dir)
            with self.subTest(keep_good=keep_good):
                self.assertEqual(has_ds, keep_good)
                self.assertTrue(has_supply and has_sp)
                for digest in (text, build_blind_digest(self.dir, {})):
                    self.assertIn("C901 的 PDF 来源格式无效", digest)
                    self.assertNotIn("FAIL-private", digest)
                    self.assertNotIn("987654", digest)
                    self.assertEqual("123.75" in digest, keep_good)
                    self.assertEqual("### 数据手册额定/热参数" in digest, keep_good)


def sp_re_abs(text: str):
    import re

    return re.search(r"[A-Za-z]:[\\/]|/Users/|/home/", text)


if __name__ == "__main__":
    unittest.main()
