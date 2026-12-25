"""缺陷注入对照实验测试（案例 2）。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

测试立场：
- 注入必须**可验证生效**：每个缺陷注入后回读真实数据确认改变，
  否则实验结论无效（D07 曾因 PAD_NET 取不到位号而静默失效）。
- 注入不得修改源案例：源目录文件内容哈希前后一致。
- 对照组（不注入）不得产生新 FAIL —— 这是唯一的误报判据。
- 盲区必须如实记录：早期 D02（意图未要求 R8 封装）长期检不出来，被记为盲区；
  2026-12-05 设计方确认交付要求包含「BOM 中的封装必须与网表一致」后，
  案例 1 新增 B1-15c，D02 转为检出。**这次补的是意图依据 + 跨来源一致性断言，
  不是凭经验补断言**——B1-15c 在未注入的工程上必须 PASS（零误报）。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.inject import (  # noqa: E402
    DEFECTS,
    InjectionError,
    defect_by_id,
    make_variant,
    run_study,
)

CASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led")


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


class TestInjectionIntegrity(unittest.TestCase):
    """注入的正确性与安全性。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-inject-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_every_defect_has_verification(self):
        """除对照组外，每个缺陷都必须有注入后回读校验。"""
        for d in DEFECTS:
            if d.id == "D00":
                continue
            self.assertIsNotNone(d.verify, f"{d.id} 缺少注入校验")

    def test_injection_takes_effect(self):
        """每个缺陷注入后，回读真实数据确认目标已改变。"""
        for d in DEFECTS:
            dst = os.path.join(self.work, f"verify-{d.id}")
            make_variant(CASE, dst, d)  # 内部已调用 verify，失败会抛 InjectionError
            self.assertTrue(os.path.isdir(dst))

    def test_source_case_not_modified(self):
        """注入只写变体目录，源案例文件哈希不变。"""
        files = [
            os.path.join(CASE, "export", "breath-led-netlist.net"),
            os.path.join(CASE, "pcb", "PCB1.epcb2"),
            os.path.join(CASE, "export", "breath-led-bom.xlsx"),
            os.path.join(CASE, "export", "breath-led-cpl.xlsx"),
            os.path.join(CASE, "export", "breath-led-gerber.zip"),
            os.path.join(CASE, "assertions.json"),
        ]
        before = {f: _digest(f) for f in files}
        make_variant(CASE, os.path.join(self.work, "src-check"), defect_by_id("D07"))
        for f in files:
            self.assertEqual(before[f], _digest(f), f"源文件被修改: {f}")

    def test_make_variant_rejects_overlapping_output_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "case")
            os.makedirs(src)
            sentinel = os.path.join(src, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write("keep")
            for dst in (src, tmp, os.path.join(src, "nested")):
                with self.assertRaisesRegex(InjectionError, "不能与源案例目录重叠"):
                    make_variant(src, dst, defect_by_id("D07"))
            self.assertTrue(os.path.isfile(sentinel))
            with open(sentinel, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")

    def test_make_variant_refuses_existing_non_variant_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "user-dir")
            os.makedirs(dst)
            sentinel = os.path.join(dst, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as f:
                f.write("keep")
            with self.assertRaisesRegex(InjectionError, "拒绝覆盖非本工具生成的目录"):
                make_variant(CASE, dst, defect_by_id("D07"))
            with open(sentinel, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")

    def test_make_variant_overwrites_marked_variant_but_not_other_defect(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "variant")
            make_variant(CASE, dst, defect_by_id("D07"))
            self.assertTrue(os.path.isfile(os.path.join(dst, ".assertboard-variant.json")))
            make_variant(CASE, dst, defect_by_id("D07"))
            with self.assertRaisesRegex(InjectionError, "拒绝覆盖非本工具生成的目录"):
                make_variant(CASE, dst, defect_by_id("D01"))
            self.assertTrue(os.path.isfile(os.path.join(dst, "assertions.json")))

    def test_make_variant_wraps_listing_and_cleanup_oserrors(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "case")
            os.makedirs(os.path.join(src, "export"))
            dst = os.path.join(tmp, "variant")
            os.makedirs(dst)
            with mock.patch("assertboard.inject.os.listdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(InjectionError, "变体输出目录不可读"):
                    make_variant(src, dst, defect_by_id("D07"))
            self.assertTrue(os.path.isdir(dst))
            with mock.patch("assertboard.inject.shutil.rmtree", side_effect=PermissionError("busy")):
                with self.assertRaisesRegex(InjectionError, "无法清理旧变体目录"):
                    make_variant(src, dst, defect_by_id("D07"))
            fresh = os.path.join(tmp, "fresh")
            with mock.patch("assertboard.inject.os.listdir", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(InjectionError, "源案例目录不可读"):
                    make_variant(src, fresh, defect_by_id("D07"))
            self.assertFalse(os.path.exists(fresh))

    def test_make_variant_verify_failure_raises(self):
        """校验不通过的注入必须抛错，不能静默当成「未检出」。"""
        bad = defect_by_id("D01")
        broken = type(bad)(
            id="DX", name="故意失效", layer="netlist", description="",
            apply=lambda case: None,  # 什么都不做
            expected=["B1-3b"],
            verify=bad.verify,  # 但仍要求 R8 变成 1kΩ
        )
        with self.assertRaises(InjectionError):
            make_variant(CASE, os.path.join(self.work, "broken"), broken)


class TestDetection(unittest.TestCase):
    """检出能力与误报。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-study-")
        cls.study = run_study(CASE, cls.work)
        cls.by_id = {r["defect_id"]: r for r in cls.study["results"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_baseline_is_the_real_defects(self):
        """基线 FAIL 必须恰好是真实缺陷。

        B1-19 与 B1-21 指向同一缺陷（U2 缺 RB）的两种判定方式：
        B1-19 是成员数代理指标（可被绕过），B1-21 是拓扑级精确判定。

        B1-4a/B1-4b 判的是器件库封装属性，B1-4c/B1-4d 判的是 PCB 板上实际封装：
        两者结论一致（都是 0402），说明缺陷在库属性与板上封装两侧同时存在。

        B1-26 是 2026-12-05 新增的供电来源断言（VCC 无来源，U3.8 为 CE 非电源输出）。
        B1-10 是 2026-12-05 新增的运行时断言（U3 与 U1 画布包围盒重叠）。
        """
        self.assertEqual(
            sorted(self.study["summary"]["baseline_fail_ids"]),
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

    def test_control_has_no_false_alarm(self):
        """对照组不注入任何缺陷，不得出现基线之外的新 FAIL。"""
        self.assertEqual(self.by_id["D00"]["new_fail_ids"], [])

    def test_detection_rate(self):
        s = self.study["summary"]
        self.assertEqual(s["injected"], 13)
        self.assertEqual(s["detected"], 13)
        self.assertAlmostEqual(s["detection_rate"], 13 / 13, places=4)

    def test_d02_now_detected_by_cross_source_consistency(self):
        """D02 曾是盲区，现由 B1-15c（BOM↔网表封装一致性）检出。

        检出依据是**跨来源矛盾**（网表 0402 vs BOM R0603），不需要知道 R8 的设计封装；
        因此断言集里依然没有「R8 封装必须是 0603」这种无意图依据的断言。

        B1-27（lcsc_reselection）同为预期命中：改了封装却没换立创编号，
        网表属性与系统库 C22975（0603）不自洽。
        """
        r = self.by_id["D02"]
        self.assertEqual(sorted(r["new_fail_ids"]), ["B1-15c", "B1-27"])
        self.assertEqual(sorted(r["hit"]), ["B1-15c", "B1-27"])
        self.assertEqual(r["collateral"], [], "D02 不应连带其它断言")
        self.assertTrue(r["detected"])

    def test_d01_value_change_without_reselection_is_caught(self):
        """D01 只改 Value 不换立创编号，B1-27 必须命中（换值必须重新选型）。"""
        r = self.by_id["D01"]
        self.assertIn("B1-27", r["hit"])
        self.assertEqual(r["collateral"], [])

    def test_runtime_kinds_stay_judgable_on_variants(self):
        """变体必须带上工程源文件与 runtime/ 归档，否则运行时断言会全部降级。

        只改导出文件的变体仍与归档证据一致（运行时断言可判定）；
        改了 .epcb2 / .esch2 的变体清单哈希会变，运行时断言如实降级为 UNVERIFIABLE。
        """
        from assertboard.engine import run_case

        for did in ("D01", "D02"):
            dst = os.path.join(self.work, f"runtime-{did}")
            make_variant(CASE, dst, defect_by_id(did))
            by_id = {r.assertion_id: r for r in run_case(dst).results}
            self.assertEqual(
                by_id["B1-27"].verdict.value,
                "FAIL",
                f"{did} 上 B1-27 应可判定且为 FAIL",
            )

    def test_b1_15c_passes_on_unmodified_project(self):
        """B1-15c 在未注入的工程上必须 PASS。

        限定到 18 个命名体系可比的器件（排除 J1/J2 两个连接器）是为了避免
        「无法跨来源比较」把整条断言降级成 UNVERIFIABLE——那会让这条断言在
        真实工程上失去判定能力。
        """
        from assertboard.engine import run_case

        report = run_case(CASE)
        by_id = {r.assertion_id: r for r in report.results}
        self.assertIn("B1-15c", by_id)
        self.assertEqual(by_id["B1-15c"].verdict.value, "PASS")
        self.assertIn("18 个器件", by_id["B1-15c"].evidence)

    def test_expected_assertions_hit(self):
        """有预期断言的缺陷必须全部命中预期断言。"""
        for did, r in self.by_id.items():
            if did == "D00":
                continue
            self.assertTrue(r["hit"], f"{did} 未命中预期断言 {r['expected']}")

    def test_no_injection_error(self):
        for did, r in self.by_id.items():
            self.assertEqual(r["error"], "", f"{did} 执行出错: {r['error']}")

        # render_report 对含 | 与换行的异常说明/名称做表格转义，代理字符不残留 UTF-8 编码错误。
        from assertboard.inject import render_report as _inject_render_ah

        md = _inject_render_ah(
            {
                "case": "c",
                "summary": {
                    "baseline_fail_ids": [],
                    "injected": 1,
                    "detected": 0,
                    "detection_rate": 0.0,
                    "expected_hit": 0,
                    "missed": ["X1"],
                    "undetected": ["X1"],
                    "false_alarm_in_control": [],
                },
                "results": [
                    {
                        "defect_id": "X1",
                        "name": "n|m",
                        "layer": "netlist",
                        "description": "d",
                        "expected": ["A"],
                        "hit": [],
                        "missed": ["A"],
                        "collateral": [],
                        "detected": False,
                        "note": "",
                        "error": "bad | shape\nnext",
                        "unverifiable_expected": {},
                    }
                ],
            }
        )
        md.encode("utf-8")
        self.assertIn(r"bad \| shape next", md)
        self.assertIn(r"n\|m", md)

    def test_pcb_only_defects_are_caught(self):
        """网表层查不出的三类 PCB 缺陷必须被 PCB 层断言检出。"""
        self.assertIn("B3-2", self.by_id["D07"]["hit"])  # PCB 未同步
        self.assertIn("B3-3", self.by_id["D08"]["hit"])  # 未布通
        self.assertIn("B3-4", self.by_id["D09"]["hit"])  # 越框

    def test_collateral_is_real_consequence(self):
        """附带检出必须是该缺陷的真实连带影响，而非误报。

        改网表（D03/D04/D06）必然导致 PCB 焊盘网络与网表不一致 → B3-2。
        """
        for did in ("D03", "D04", "D06"):
            self.assertIn("B3-2", self.by_id[did]["collateral"], did)


class TestRunStudyValidation(unittest.TestCase):
    """边界：run_study 收到不属于当前案例的缺陷编号时不得静默返回空实验。"""

    def test_unknown_defect_id_raises_instead_of_empty_study(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(InjectionError, "未知的缺陷编号.*D01"):
                run_study(CASE, tmp, ["NO_SUCH_DEFECT"])
            for bad_ids in ([], "D01", b"D01", [123], ["  "], 123):
                with self.subTest(defect_ids=bad_ids):
                    with self.assertRaisesRegex(InjectionError, "defect_ids"):
                        run_study(CASE, tmp, bad_ids)
            overlap_work = os.path.join(os.fspath(CASE), "overlap-work-should-not-exist")
            with self.assertRaisesRegex(InjectionError, "不能与源案例目录重叠"):
                run_study(CASE, overlap_work, None)
            self.assertFalse(os.path.exists(overlap_work))
            self.assertEqual(os.listdir(tmp), [])

        # BOM 断言集派生、坏 __str__ 异常包装/记录、非字符串路径元信息与 CLI --defects 空输入防静默放大。
        import contextlib as _contextlib_ah
        import io as _io_ah
        import json as _json_ah
        from unittest import mock as _mock_ah

        from assertboard import cli as _cli_ah, inject as _inject_ah

        class _BadStrError(RuntimeError):
            def __str__(self):
                raise RuntimeError("broken __str__")

        with tempfile.TemporaryDirectory() as tmp2:
            src_bom = os.path.join(tmp2, "src_bom")
            os.makedirs(src_bom)
            with open(os.path.join(src_bom, "assertions.json"), "w", encoding="utf-8-sig") as f:
                _json_ah.dump({"assertions": [{"id": "A", "kind": "component_count", "params": {}}]}, f)
            noop = _inject_ah.Defect("X", "noop", "netlist", "", lambda c: None, [])
            bom_dst = os.path.join(tmp2, "dst_bom")
            _inject_ah.make_variant(src_bom, bom_dst, noop)
            self.assertTrue(os.path.isfile(os.path.join(bom_dst, "assertions.json")))

            def _raise_bad_str(case_dir):
                raise _BadStrError()

            bad_apply = _inject_ah.Defect("Y", "bad", "netlist", "", _raise_bad_str, [])
            fail_dst = os.path.join(tmp2, "dst_fail")
            with self.assertRaisesRegex(InjectionError, "注入执行失败"):
                _inject_ah.make_variant(src_bom, fail_dst, bad_apply)
            self.assertFalse(os.path.exists(fail_dst))

            with self.assertRaises(InjectionError):
                _inject_ah.make_variant(src_bom, src_bom, noop)
            with self.assertRaises(InjectionError):
                _inject_ah.make_variant([], os.path.join(tmp2, "dst_z"), noop)

        with _mock_ah.patch("assertboard.inject.run_case", side_effect=_BadStrError()):
            vr = _inject_ah.evaluate_variant("x", noop, set())
        self.assertFalse(vr.detected)
        self.assertIn("_BadStrError", vr.error)

        rw = _inject_ah.rewrite_variant_assertions(
            {"case": 10**5000, "project": {"netlist": 10**5000, "pcb": 123}},
            "D01",
        )
        self.assertEqual(rw["case"], "case+D01")
        self.assertNotIn("netlist", rw["project"])
        self.assertNotIn("pcb", rw["project"])

        with _mock_ah.patch("assertboard.inject.run_study") as m_study:
            err_cli = _io_ah.StringIO()
            with _contextlib_ah.redirect_stderr(err_cli):
                rc_cli = _cli_ah.main(["inject", CASE, "--defects", " , ", "--quiet"])
            self.assertEqual(rc_cli, 2)
            self.assertFalse(m_study.called)
        self.assertIn("不会静默放大", err_cli.getvalue())

        # 批次 AU：evaluate_variant base_fails 传 list 可正常差集；VariantResult.to_dict 清洗代理；make_variant 拒绝非 Defect
        from assertboard.assertion import Report as _Rep_au, Result as _Res_au, Verdict as _Verdict_au
        from assertboard.inject import render_report as _inject_render_ah
        _mock_report_au = _Rep_au("t", [
            _Res_au("A", "k", "d", _Verdict_au.FAIL),
            _Res_au("B", "k", "d", _Verdict_au.FAIL),
            _Res_au("C", "k", "d", _Verdict_au.UNVERIFIABLE, note="u" + chr(0xD800)),
        ])
        _d_au = _inject_ah.Defect("Z1", "z", "netlist", "", lambda c: None, ["B", "C"])
        with _mock_ah.patch("assertboard.inject.run_case", return_value=_mock_report_au):
            _vr_au = _inject_ah.evaluate_variant("x", _d_au, ["A"])  # type: ignore[arg-type]
        self.assertEqual(_vr_au.new_fail_ids, ["B"])
        self.assertEqual(_vr_au.hit, ["B"])
        self.assertEqual(_vr_au.missed, ["C"])
        _vr_au.name = "n" + chr(0xD800)
        _json_ah.dumps(_vr_au.to_dict(), ensure_ascii=False, allow_nan=False).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp3:
            with self.assertRaises(InjectionError):
                _inject_ah.make_variant(tmp3, os.path.join(tmp3, "sub_dst"), "not-defect")  # type: ignore[arg-type]

        # 注入报告渲染对缺失/非列表字段不抛 TypeError/KeyError 且 UTF-8 可编码
        for _bad_st_au in (
            {},
            {"summary": "bad", "results": [None, {"layer": "control", "new_fail_ids": "X"}]},
            {"summary": {"injected": "5", "detection_rate": "bad", "missed": [10**5000], "false_alarm_in_control": "FA1"}, "results": "bad"},
        ):
            _md_au = _inject_render_ah(_bad_st_au)
            _md_au.encode("utf-8")
            self.assertIn("缺陷注入对照实验报告", _md_au)
        with self.assertRaises(ValueError):
            _inject_render_ah(None)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
