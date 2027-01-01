"""修复提案与回归验证测试。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

测试立场：
- **源案例只读**：提案与回归验证都不得改动源案例任何文件（哈希前后一致）。
- **不得给出没有意图依据的具体值**：机械提案的目标值必须来自断言参数，
  引擎自己猜的值（尤其是跨来源矛盾时改哪一侧）必须降级为「需人工判定」。
- **回归必须能拦住「只改一半」**：属性级补丁单独应用会引入新的跨来源矛盾，
  回归验证必须把它判为未通过——这是本模块存在的理由，不能被测试放宽。
- 提案只覆盖 FAIL；UNVERIFIABLE / ERROR 不得产生提案（那会把「无法判定」
  伪装成「可修复」）。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.assertion import Assertion, Report, Result, Verdict, Violation  # noqa: E402
from assertboard.evaluators import available_kinds  # noqa: E402
from assertboard.repair import (  # noqa: E402
    LEVEL_MECHANICAL,
    LEVEL_NEEDS_DECISION,
    LEVEL_NEEDS_DESIGN,
    MECHANICAL_FIELDS,
    Proposal,
    _proposal_for,
    apply_to_copy,
    build_proposals,
    compare_reports,
    run_repair_study,
)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CASE1 = os.path.join(ROOT, "cases", "breath-led")
CASE3 = os.path.join(ROOT, "cases", "i2c-pullup-min")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _case_digest(case_dir: str) -> dict[str, str]:
    """案例目录下所有文件的内容哈希（用于证明源案例未被改动）。"""
    out: dict[str, str] = {}
    for base, _dirs, files in os.walk(case_dir):
        for name in files:
            p = os.path.join(base, name)
            out[os.path.relpath(p, case_dir)] = _digest(p)
    return out


class _FakeCtx:
    """最小取证上下文：只用于分类逻辑，不需要真实工程。"""

    def __init__(self):
        self.netlist = self  # repair 通过 ctx.netlist.by_designator 取器件

    def by_designator(self, designator: str):
        return None

    def bom(self):
        return []


def _result(aid: str, kind: str, verdict: Verdict, **kw) -> Result:
    return Result(aid, kind, kw.pop("description", aid), verdict, **kw)


class TestProposalLevels(unittest.TestCase):
    """案例 1 的违反项必须被正确分级。"""

    @classmethod
    def setUpClass(cls):
        cls.proposals = build_proposals(CASE1)
        cls.by_id = {p.assertion_id: p for p in cls.proposals}

    def test_every_fail_gets_a_proposal(self):
        # 案例 1 基线：9 条 FAIL，每条至少一条提案
        self.assertEqual(
            sorted(self.by_id),
            [
                "B1-10",
                "B1-19",
                "B1-21",
                "B1-26",
                "B1-3",
                "B1-4a",
                "B1-4b",
                "B1-4c",
                "B1-4d",
            ],
        )

    def test_attribute_level_violations_are_mechanical(self):
        for aid in ("B1-3", "B1-4a", "B1-4b"):
            self.assertEqual(self.by_id[aid].level, LEVEL_MECHANICAL, aid)

    def test_design_level_violations_are_not_mechanical(self):
        for aid in ("B1-4c", "B1-4d", "B1-10", "B1-19", "B1-21", "B1-26"):
            self.assertEqual(self.by_id[aid].level, LEVEL_NEEDS_DESIGN, aid)

    def test_needs_design_proposals_are_merged_per_assertion(self):
        """B1-26 有两条违反项（网络级 + U3.8 引脚级），合并后只能有一条提案。

        合并不得丢定位：U3.8 必须在 location 里。
        """
        b126 = [p for p in self.proposals if p.assertion_id == "B1-26"]
        self.assertEqual(len(b126), 1)
        self.assertIn("U3", b126[0].location)
        self.assertIn("供电", b126[0].reason)
        counts: dict[str, int] = {}
        for p in self.proposals:
            if p.level == LEVEL_NEEDS_DESIGN:
                counts[p.assertion_id] = counts.get(p.assertion_id, 0) + 1
        self.assertTrue(all(n == 1 for n in counts.values()), counts)

    def test_merge_design_proposals_uses_exact_location_and_designator_tokens(self):
        from assertboard.repair import (
            LEVEL_NEEDS_DESIGN,
            Proposal,
            _merge_design_proposals,
        )

        first = Proposal(
            assertion_id="X", kind="k", description="", source="",
            level=LEVEL_NEEDS_DESIGN, designator="U10, U2", location="U10",
        )
        second = Proposal(
            assertion_id="X", kind="k", description="", source="",
            level=LEVEL_NEEDS_DESIGN, designator="U1, U2", location="U1",
        )
        merged = _merge_design_proposals([first, second])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].location, "U10；U1")
        self.assertEqual(merged[0].designator, "U10, U2,U1")

    def test_mechanical_target_comes_from_assertion_params(self):
        # 目标值必须来自断言参数（意图依据），不是引擎推断
        self.assertEqual(self.by_id["B1-3"].to_value, "220Ω")
        self.assertEqual(self.by_id["B1-4a"].to_value, "0603")
        self.assertEqual(self.by_id["B1-3"].field_name, "Value")
        self.assertEqual(self.by_id["B1-4a"].field_name, "Supplier Footprint")

    def test_mechanical_proposals_carry_side_effects(self):
        # 连带影响是本模块的核心：换值/换封装必然牵连 BOM 与板上封装
        r6 = self.by_id["B1-4a"]
        joined = " ".join(r6.side_effects)
        self.assertIn("立创编号", joined)
        self.assertIn("BOM", joined)
        self.assertIn("PCB", joined)
        self.assertTrue(self.by_id["B1-3"].side_effects)

    def test_proposals_carry_intent_source(self):
        for p in self.proposals:
            self.assertTrue(p.source, f"{p.assertion_id} 缺少意图依据")

    def test_no_proposal_for_unverifiable_or_pass(self):
        # 案例 1 有 6 条 UNVERIFIABLE，不得出现在提案里
        ids = set(self.by_id)
        self.assertNotIn("B2-2", ids)
        self.assertNotIn("B2-5", ids)
        for p in self.proposals:
            self.assertNotIn(p.assertion_id, {"B2-2", "B2-3", "B2-5", "B2-6", "B3-8"})


class TestClassificationBoundaries(unittest.TestCase):
    """不得给出没有依据的具体值。"""

    def _classify(self, assertion: Assertion, violation: Violation, all_assertions=None):
        return _proposal_for(
            assertion,
            _result(assertion.id, assertion.kind, Verdict.FAIL, violations=[violation]),
            violation,
            _FakeCtx(),
            {},
            all_assertions or [assertion],
        )

    def test_bom_footprint_mismatch_needs_decision(self):
        a = Assertion(id="X-1", kind="bom_footprint_match", description="BOM 与网表封装一致")
        v = Violation(designator="R8", expected="0402", actual="R0603")
        p = self._classify(a, v)
        self.assertEqual(p.level, LEVEL_NEEDS_DECISION)
        # 不得给出「改哪一侧」的具体值
        self.assertEqual(p.to_value, "")
        self.assertEqual(p.field_name, "")

    def test_bom_mismatch_points_at_intent_when_available(self):
        a = Assertion(id="X-1", kind="bom_footprint_match", description="BOM 与网表封装一致")
        intent = Assertion(
            id="X-2",
            kind="component_footprint",
            description="R8 应为 0603",
            params={"designator": "R8", "footprint": "0603"},
        )
        v = Violation(designator="R8", expected="0402", actual="R0603")
        p = self._classify(a, v, [a, intent])
        self.assertEqual(p.level, LEVEL_NEEDS_DECISION)
        self.assertIn("0603", p.reason)

    def test_lcsc_without_target_value_needs_decision(self):
        a = Assertion(id="X-3", kind="component_lcsc", description="必须有立创编号")
        v = Violation(designator="C3", expected="立创编号非空", actual="空")
        p = self._classify(a, v)
        self.assertEqual(p.level, LEVEL_NEEDS_DECISION)
        self.assertEqual(p.to_value, "")

    def test_every_registered_kind_is_classified(self):
        """所有已注册断言类型都必须有明确分级，不得静默落到「可机械执行」。"""
        unclassified = []
        for kind in available_kinds():
            a = Assertion(id="K-1", kind=kind, description=kind)
            v = Violation(designator="R1", expected="E", actual="A")
            p = self._classify(a, v)
            if p.level == LEVEL_MECHANICAL and kind not in MECHANICAL_FIELDS:
                unclassified.append(kind)
            if p.level not in (LEVEL_MECHANICAL, LEVEL_NEEDS_DECISION, LEVEL_NEEDS_DESIGN):
                unclassified.append(kind)
        self.assertEqual(unclassified, [], f"这些类型被错误地判为可机械执行: {unclassified}")


class TestSourceCaseUntouched(unittest.TestCase):
    """提案与回归验证都不得写回源案例。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-repair-")
        cls.before = _case_digest(CASE1)
        cls.study = run_repair_study(CASE1, cls.work)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_source_case_hashes_unchanged(self):
        after = _case_digest(CASE1)
        self.assertEqual(self.before, after, "源案例文件被改动——修复模块必须只读")

    def test_copy_is_separate_from_source(self):
        self.assertTrue(os.path.isdir(os.path.join(self.work, "repaired")))
        self.assertNotEqual(
            os.path.abspath(os.path.join(self.work, "repaired")), os.path.abspath(CASE1)
        )

    def test_apply_to_copy_only_touches_netlist_props(self):
        # 副本里只有网表被改；BOM / PCB / 原理图必须与源案例一致
        dst = os.path.join(self.work, "repaired")
        for rel in ("export/breath-led-bom.xlsx", "pcb/PCB1.epcb2"):
            self.assertEqual(
                _digest(os.path.join(dst, rel)),
                _digest(os.path.join(CASE1, rel)),
                f"{rel} 不应被修复提案改动",
            )


class TestRegressionCatchesPartialFix(unittest.TestCase):
    """回归验证必须拦住「只改网表属性」的半截修复。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-regress-")
        cls.study = run_repair_study(CASE1, cls.work)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_regression_fails_because_of_new_violation(self):
        reg = self.study["regression"]
        self.assertFalse(reg["passed"], "只改网表属性必然与 BOM 冲突，回归不得判通过")
        self.assertIn("B1-15c", reg["new_violation"])

    def test_regression_catches_missing_reselection(self):
        """机械补丁换了值/封装却没换立创编号 → B1-27 必须作为新增违反被拦住。

        这是「换值/换封装后必须重新选型」这条交付要求在回归验证里的硬证据：
        补丁自己制造了新的违反，回归验证不得放行。
        """
        reg = self.study["regression"]
        self.assertIn("B1-27", reg["new_violation"])
        self.assertEqual(sorted(reg["new_violation"]), ["B1-15c", "B1-27"])

    def test_fixed_and_still_violated_are_reported(self):
        reg = self.study["regression"]
        self.assertEqual(sorted(reg["fixed"]), ["B1-3", "B1-4a", "B1-4b"])
        # B1-26（VCC 无供电来源）与 B1-10（器件重叠）属 needs_design，机械修复不会动它们
        self.assertEqual(
            sorted(reg["still_violated"]),
            ["B1-10", "B1-19", "B1-21", "B1-26", "B1-4c", "B1-4d"],
        )
        # 补丁只改导出网表，工程源文件清单哈希不变 → 归档证据仍有效，
        # 运行时断言不会降级，因此这里不该出现「修复后无法验证」。
        self.assertEqual(reg["unverified_after"], [])

    def test_only_mechanical_proposals_are_applied(self):
        self.assertEqual(sorted(self.study["applied"]), ["B1-3", "B1-4a", "B1-4b"])
        levels = {p["assertion_id"]: p["level"] for p in self.study["proposals"]}
        for aid in self.study["applied"]:
            self.assertEqual(levels[aid], LEVEL_MECHANICAL)

    def test_clean_case_has_no_proposals(self):
        # 案例 3 基线 0 FAIL：不得凭空产生提案
        props = build_proposals(CASE3)
        self.assertEqual(props, [])


class TestCompareSemantics(unittest.TestCase):
    """对比口径：新增违反 / 新增错误必须阻断。"""

    def _reports(self, before_spec, after_spec):
        b = Report(case="t")
        a = Report(case="t")
        for aid, verdict in before_spec:
            b.add(_result(aid, "component_value", verdict))
        for aid, verdict in after_spec:
            a.add(_result(aid, "component_value", verdict))
        return b, a

    def test_new_violation_blocks(self):
        b, a = self._reports(
            [("A-1", Verdict.PASS), ("A-2", Verdict.FAIL)],
            [("A-1", Verdict.FAIL), ("A-2", Verdict.PASS)],
        )
        reg = compare_reports(b, a)
        self.assertFalse(reg["passed"])
        self.assertEqual(reg["new_violation"], ["A-1"])
        self.assertEqual(reg["fixed"], ["A-2"])

    def test_new_error_blocks(self):
        b, a = self._reports(
            [("A-1", Verdict.PASS)],
            [("A-1", Verdict.ERROR)],
        )
        reg = compare_reports(b, a)
        self.assertFalse(reg["passed"])
        self.assertEqual(reg["new_error"], ["A-1"])

    def test_pure_fix_passes(self):
        b, a = self._reports(
            [("A-1", Verdict.FAIL), ("A-2", Verdict.PASS)],
            [("A-1", Verdict.PASS), ("A-2", Verdict.PASS)],
        )
        reg = compare_reports(b, a)
        self.assertTrue(reg["passed"])
        self.assertEqual(reg["fixed"], ["A-1"])
        self.assertEqual(reg["new_violation"], [])

    def test_verdict_change_without_violation_is_reported_but_not_blocking(self):
        b, a = self._reports(
            [("A-1", Verdict.PASS)],
            [("A-1", Verdict.UNVERIFIABLE)],
        )
        reg = compare_reports(b, a)
        self.assertTrue(reg["passed"])
        self.assertEqual(reg["verdict_changed"], [{"id": "A-1", "before": "PASS", "after": "UNVERIFIABLE"}])

        # 批次 AS：Result.verdict 为裸字符串、results 含非 Result 项、results=None 时 compare_reports 不抛 AttributeError
        import json as _json_as
        from assertboard.repair import Proposal as _Prop_as
        _b_s = Report(case="s", results=[Result("X1", "k", "d", "PASS"), "bad-row"])  # type: ignore[arg-type,list-item]
        _a_s = Report(case="s", results=[Result("X1", "k", "d", "FAIL")])
        _reg_s = compare_reports(_b_s, _a_s)
        self.assertFalse(_reg_s["passed"])
        self.assertEqual(_reg_s["new_violation"], ["X1"])
        self.assertEqual(_reg_s["verdict_changed"], [{"id": "X1", "before": "PASS", "after": "FAIL"}])
        self.assertEqual(
            compare_reports(Report("n", results=None), _a_s)["verdict_changed"],
            [{"id": "X1", "before": "(缺失)", "after": "FAIL"}],
        )
        _reg_none = compare_reports(Report("n", results=None), Report("n2", results=[]))
        self.assertTrue(_reg_none["passed"])

        # Proposal.to_dict 对代理/非列表 side_effects 安全清洗；BOM _pick 非 str 值归一
        _pd_as = _Prop_as(
            assertion_id="A" + chr(0xD800), kind="k", description="d" + chr(0xD800), source="s",
            level=LEVEL_MECHANICAL, side_effects="effect" + chr(0xD800),
        ).to_dict()
        _json_as.dumps(_pd_as, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.assertEqual(_pd_as["assertion_id"], "A?")
        self.assertEqual(_pd_as["side_effects"], ["effect?"])

        from assertboard.evidence.production import load_bom as _lb_as
        from unittest import mock as _m_as
        with _m_as.patch("assertboard.evidence.production.read_xlsx_dicts", return_value=[
            {"Designator": None, "Value": 10**5000, "Footprint": "R0603" + chr(0xD800), "Comment": "C1"},
        ]):
            _boms_as = _lb_as("fake.xlsx")
        self.assertEqual(_boms_as[0].designator, "")
        self.assertIsInstance(_boms_as[0].value, str)
        self.assertEqual(_boms_as[0].footprint, "R0603?")
        _json_as.dumps([{"value": _boms_as[0].value, "fp": _boms_as[0].footprint}], ensure_ascii=False).encode("utf-8")

    def test_missing_after_result_blocks_regression(self):
        """修复后某条断言结果消失，不能当作已修复或忽略，必须阻断。"""
        b, a = self._reports(
            [("A-1", Verdict.FAIL), ("A-2", Verdict.PASS)],
            [("A-2", Verdict.PASS)],
        )
        reg = compare_reports(b, a)
        self.assertFalse(reg["passed"])
        self.assertEqual(reg["missing_after"], ["A-1"])
        self.assertEqual(reg["fixed"], [])

    def test_fail_to_unverifiable_is_never_counted_as_fixed(self):
        """FAIL → UNVERIFIABLE 必须记为 unverified_after，且阻断回归通过。

        运行时断言在补丁改动工程文件后会因归档证据失效而降级为 UNVERIFIABLE。
        若把「不再是 FAIL」算作已修复，就会把「验证不了」谎报成「修好了」。
        """
        b, a = self._reports(
            [("A-1", Verdict.FAIL)],
            [("A-1", Verdict.UNVERIFIABLE)],
        )
        reg = compare_reports(b, a)
        self.assertEqual(reg["fixed"], [])
        self.assertEqual(reg["unverified_after"], ["A-1"])
        self.assertFalse(reg["passed"], "修复后无法验证不得判回归通过")

        # render_markdown 容忍超大整数/字符串连带影响；_refresh_runtime_evidence 对异常 __str__ 如实降级不抛出。
        import unittest.mock as _mock_ah

        from assertboard.repair import _refresh_runtime_evidence, render_markdown as _render_repair_md

        class _BadStrError(RuntimeError):
            def __str__(self):
                raise RuntimeError("broken __str__")

        md = _render_repair_md(
            {
                "case": "c",
                "proposals": [
                    {
                        "assertion_id": "A",
                        "description": 10**5000,
                        "kind": "k",
                        "level": "mechanical",
                        "designator": "",
                        "location": "loc",
                        "action": "act",
                        "reason": "why",
                        "source": "",
                        "side_effects": "abc",
                    }
                ],
                "applied": [],
                "regression": None,
            }
        )
        self.assertIn("<int>", md)
        self.assertIn("- abc", md)
        self.assertNotIn("  - a\n", md)

        with _mock_ah.patch("assertboard.evidence.runtime.cli_available", return_value=True), _mock_ah.patch(
            "assertboard.evidence.runtime.collect", side_effect=_BadStrError()
        ):
            refresh = _refresh_runtime_evidence(os.path.join(os.path.dirname(CASE1), "nonexistent_refresh_case"))
        self.assertFalse(refresh["refreshed"])
        self.assertIn("_BadStrError", refresh["reason"])

        with _mock_ah.patch("assertboard.evidence.runtime.cli_available", side_effect=_BadStrError()):
            refresh2 = _refresh_runtime_evidence(os.path.join(os.path.dirname(CASE1), "nonexistent_refresh_case"))
        self.assertFalse(refresh2["refreshed"])
        self.assertIn("_BadStrError", refresh2["reason"])

        with self.assertRaisesRegex(ValueError, "重叠"):
            run_repair_study(CASE1, CASE1)
        with self.assertRaisesRegex(ValueError, "重叠"):
            run_repair_study(os.path.join(os.path.dirname(CASE1), "nonexistent_src_xyz"), os.path.dirname(CASE1))


class TestCliExitCodes(unittest.TestCase):
    """退出码必须能当门禁用。"""

    def test_violations_without_regress_returns_1(self):
        from assertboard.cli import main

        self.assertEqual(main(["repair", CASE1, "--quiet"]), 1)

    def test_regression_failure_returns_3(self):
        from assertboard.cli import main

        self.assertEqual(main(["repair", CASE1, "--regress", "--quiet"]), 3)

    def test_clean_case_returns_0(self):
        from assertboard.cli import main

        self.assertEqual(main(["repair", CASE3, "--quiet"]), 0)

    def test_missing_case_returns_2(self):
        from assertboard.cli import main

        self.assertEqual(main(["repair", os.path.join(ROOT, "cases", "nope"), "--quiet"]), 2)


class TestApplyVerification(unittest.TestCase):
    """应用提案后必须回读校验，改动没生效要报错而不是静默通过。"""

    def test_unknown_designator_raises(self):
        from assertboard.repair import RepairError

        work = tempfile.mkdtemp(prefix="assertboard-test-apply-")
        try:
            bogus = Proposal(
                assertion_id="Z-1",
                kind="component_value",
                description="不存在的位置号",
                source="test",
                level=LEVEL_MECHANICAL,
                designator="R999",
                field_name="Value",
                from_value="1",
                to_value="2",
            )
            with self.assertRaises(RepairError):
                apply_to_copy(CASE1, os.path.join(work, "x"), [bogus])
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_malformed_netlist_shapes_raise_repair_error(self):
        from assertboard.repair import RepairError, _find_comp

        with self.assertRaisesRegex(RepairError, "网表顶层必须是 JSON 对象"):
            _find_comp([], "R1")
        with self.assertRaisesRegex(RepairError, "components 必须是 JSON 对象"):
            _find_comp({"components": []}, "R1")
        with self.assertRaisesRegex(RepairError, "components 条目必须是 JSON 对象"):
            _find_comp({"components": {"R1": []}}, "R1")
        with self.assertRaisesRegex(RepairError, "props 必须是 JSON 对象"):
            _find_comp({"components": {"R1": {"props": []}}}, "R1")

    def test_unreadable_export_dir_raises_repair_error(self):
        from pathlib import Path
        from unittest import mock
        from assertboard.repair import RepairError, _netlist_path

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "export").mkdir()
            with mock.patch(
                "assertboard.repair.os.listdir", side_effect=PermissionError("denied")
            ):
                with self.assertRaisesRegex(RepairError, "导出目录不可读"):
                    _netlist_path(tmp)

    def test_unreadable_netlist_raises_repair_error(self):
        import json as _json
        from pathlib import Path
        from assertboard.repair import RepairError

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "case"
            (src / "export").mkdir(parents=True)
            (src / "export" / "x-netlist.net").write_text("{not json", encoding="utf-8")
            (src / "assertions.json").write_text(
                _json.dumps({"assertions": [{"id": "A", "kind": "component_count"}]}),
                encoding="utf-8",
            )
            proposal = Proposal(
                assertion_id="A",
                kind="component_value",
                description="test",
                source="test",
                level=LEVEL_MECHANICAL,
                designator="R1",
                field_name="Value",
                from_value="1",
                to_value="2",
            )
            with self.assertRaisesRegex(RepairError, "网表不可读"):
                apply_to_copy(str(src), os.path.join(tmp, "dst"), [proposal])

    def test_apply_is_idempotent_on_source(self):
        work = tempfile.mkdtemp(prefix="assertboard-test-apply2-")
        try:
            before = _case_digest(CASE1)
            props = build_proposals(CASE1)
            apply_to_copy(CASE1, os.path.join(work, "a"), props)
            apply_to_copy(CASE1, os.path.join(work, "b"), props)
            self.assertEqual(before, _case_digest(CASE1))
            # 两次副本内容一致：说明应用是确定性的
            self.assertEqual(
                _digest(os.path.join(work, "a", "export", "breath-led-netlist.net")),
                _digest(os.path.join(work, "b", "export", "breath-led-netlist.net")),
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)


class TestRepairWithCustomAssertions(unittest.TestCase):
    def test_run_repair_study_keeps_custom_assertion_file_after_repair(self):
        import json

        with open(os.path.join(CASE1, "assertions.json"), encoding="utf-8") as f:
            source_doc = json.load(f)
        b13 = next(a for a in source_doc["assertions"] if a["id"] == "B1-3")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "breath-led")
            shutil.copytree(CASE1, src)
            custom = os.path.join(src, "custom.json")
            project = {
                "netlist": "export/breath-led-netlist.net",
                "export_dir": "export",
                "pcb": "pcb/PCB1.epcb2",
                "sch_dir": "sch/Schematic1",
            }
            with open(custom, "w", encoding="utf-8") as f:
                json.dump(
                    {"case": "custom", "project": project, "assertions": [b13]},
                    f,
                    ensure_ascii=False,
                )
            work = os.path.join(tmp, "work")
            study = run_repair_study(src, work, custom)
        reg = study["regression"]
        self.assertEqual(reg["before_summary"]["total"], 1)
        self.assertEqual(reg["after_summary"]["total"], 1)
        self.assertEqual(reg["fixed"], ["B1-3"])
        self.assertTrue(reg["passed"])

        # 带 UTF-8 BOM 的自定义断言集：load_assertions 通过后，安装到副本时也必须正常读取而非误报 BOM 不可读。
        from assertboard.repair import _install_study_assertions

        with tempfile.TemporaryDirectory() as tmp2:
            bom_af = os.path.join(tmp2, "custom_bom.json")
            payload = {"project": project, "assertions": [b13]}
            with open(bom_af, "w", encoding="utf-8-sig") as f:
                json.dump(payload, f, ensure_ascii=False)
            dst2 = os.path.join(tmp2, "dst")
            os.makedirs(dst2)
            _install_study_assertions(CASE1, dst2, bom_af)
            with open(os.path.join(dst2, "assertions.json"), encoding="utf-8") as f:
                installed = json.load(f)
            self.assertEqual(len(installed["assertions"]), 1)
            self.assertEqual(installed["assertions"][0]["id"], "B1-3")

    def test_all_registered_kinds_have_explicit_repair_guidance(self):
        from assertboard.evaluators import available_kinds
        from assertboard.repair import MECHANICAL_FIELDS, _DESIGN_REASONS

        handled = set(MECHANICAL_FIELDS) | set(_DESIGN_REASONS) | {"bom_footprint_match"}
        missing = sorted(set(available_kinds()) - handled)
        self.assertEqual(missing, [], f"repair.py 缺少专属修复指导的断言类型: {missing}")
        empty = sorted(k for k, v in _DESIGN_REASONS.items() if not isinstance(v, str) or not v.strip())
        self.assertEqual(empty, [], f"_DESIGN_REASONS 存在空说明: {empty}")

    def test_read_netlist_json_handles_bom_and_rejects_duplicate_keys(self):
        from assertboard.repair import RepairError, _read_netlist_json

        with tempfile.TemporaryDirectory() as tmp:
            bom_nl = os.path.join(tmp, "bom-netlist.net")
            with open(bom_nl, "w", encoding="utf-8-sig") as f:
                f.write('{"components":{}}')
            self.assertEqual(_read_netlist_json(bom_nl), {"components": {}})

            dup_nl = os.path.join(tmp, "dup-netlist.net")
            with open(dup_nl, "w", encoding="utf-8") as f:
                f.write('{"components":{},"components":{"c1":{}}}')
            with self.assertRaises(RepairError) as ctx:
                _read_netlist_json(dup_nl)
            self.assertIn("重复字段", str(ctx.exception))

    def test_mechanical_target_rejects_whitespace_only_values(self):
        from assertboard.assertion import Assertion, Violation
        from assertboard.repair import _mechanical_target

        v = Violation(designator="R1", expected="   ", actual="10k")
        for kind, key in (
            ("component_value", "value"),
            ("component_footprint", "footprint"),
            ("component_lcsc", "lcsc"),
        ):
            with self.subTest(kind=kind):
                a = Assertion(id="M1", kind=kind, description="d", params={key: "   "})
                self.assertIsNone(_mechanical_target(a, v))
        a_ok = Assertion(id="M2", kind="component_value", description="d", params={"value": " 4.7k "})
        self.assertEqual(_mechanical_target(a_ok, v), ("Value", "4.7k"))

    def test_find_comp_rejects_duplicate_designator_and_compare_strips_ids(self):
        from assertboard.assertion import Report, Result, Verdict
        from assertboard.repair import RepairError, _find_comp, compare_reports

        dup = {
            "components": {
                "g1": {"props": {"Designator": "R1", "Value": "10k"}},
                "g2": {"props": {"Designator": "R1", "Value": "4.7k"}},
            }
        }
        with self.assertRaisesRegex(RepairError, "重复位号"):
            _find_comp(dup, "R1")

        before = Report(
            case="c",
            generated_at="t1",
            results=[Result(" A1 ", "component_value", "d", Verdict.FAIL)],
        )
        after = Report(
            case="c",
            generated_at="t2",
            results=[Result("A1", "component_value", "d", Verdict.PASS)],
        )
        reg = compare_reports(before, after)
        self.assertTrue(reg["passed"])
        self.assertEqual(reg["fixed"], ["A1"])
        self.assertEqual(reg["missing_after"], [])


if __name__ == "__main__":
    unittest.main()
