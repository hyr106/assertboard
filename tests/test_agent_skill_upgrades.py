"""验证 Agent 升级（意图驱动 kind 路由、B6-B10 盲区自审、零定义 ERROR dry-run 闭环）与模块化 Skill 包完整性。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from assertboard.evidence import load_netlist  # noqa: E402
from assertboard.llm.generate import (  # noqa: E402
    _dry_run_definition_errors,
    audit_assertion_coverage,
)
from assertboard.llm.prompt import (  # noqa: E402
    KIND_SPECS,
    format_recommended_kinds_hint,
    recommend_kinds_for_intent,
)


class TestIntentKindRouter(unittest.TestCase):
    def test_recommends_exact_registered_kinds_for_multilayer_hs(self) -> None:
        intent = "8层高速PCIe差分对等长耦合、跨分割、背钻过孔残桩与回流地孔、3W串扰间距"
        evidence = "### 4.5 过孔明细\n- V1 (net=HS_TX_P, layers=1->8)"
        rec = recommend_kinds_for_intent(intent, evidence)
        self.assertIn("pcb_diff_pair_length_match", rec)
        self.assertIn("pcb_via_stub_max", rec)
        self.assertIn("pcb_return_via_proximity", rec)
        self.assertIn("pcb_parallel_crosstalk_3w", rec)
        for k in rec:
            self.assertIn(k, KIND_SPECS)

    def test_recommends_typec_i2c_uart_power_kinds(self) -> None:
        intent = "Type-C CC1/CC2 5.1k下拉，I2C上拉与地址冲突检查，UART TX/RX 交叉，LDO 3.3V 输入输出电容"
        rec = recommend_kinds_for_intent(intent)
        self.assertIn("usb_cc_and_vbus_protection", rec)
        self.assertIn("i2c_pullup_bus_integrity", rec)
        self.assertIn("uart_tx_rx_crossover", rec)
        self.assertIn("ldo_buck_in_out_caps", rec)
        hint = format_recommended_kinds_hint(intent)
        self.assertIn("usb_cc_and_vbus_protection", hint)
        self.assertIn("i2c_pullup_bus_integrity", hint)


class TestBlindspotCriticB6ToB10(unittest.TestCase):
    def _load_eight_layer_nl(self):
        return load_netlist(str(REPO_ROOT / "cases" / "eight-layer-hs" / "export" / "eight-layer-hs-netlist.net"))

    def test_b6_typec_cc_warning(self) -> None:
        nl = self._load_eight_layer_nl()
        data = {"assertions": []}
        warns = audit_assertion_coverage(data, nl, intent="Type-C 接口 CC1 和 CC2 各接 5.1kΩ 下拉到 GND")
        self.assertTrue(any("CC1/CC2" in w or "Type-C" in w for w in warns), warns)

        covered = {
            "assertions": [
                {"id": "A1", "kind": "usb_cc_and_vbus_protection", "params": {"connector": "J1"}}
            ]
        }
        warns2 = audit_assertion_coverage(covered, nl, intent="Type-C 接口 CC1 和 CC2 各接 5.1kΩ 下拉到 GND")
        self.assertFalse(any("Type-C" in w for w in warns2), warns2)

    def test_b7_multilayer_via_ids_warning(self) -> None:
        nl = self._load_eight_layer_nl()
        data = {"assertions": []}
        eng = "### 4.5 过孔明细（共 4 颗）\n- V1 (HS_TX_P)"
        warns = audit_assertion_coverage(
            data, nl, intent="8层板高速换层过孔残桩不超过0.35mm且就近回流地孔", engineering_evidence=eng
        )
        self.assertTrue(any("via_id" in w or "4.5" in w for w in warns), warns)

        covered = {
            "assertions": [
                {"id": "V1", "kind": "pcb_via_stub_max", "params": {"via_ids": ["V1"], "max_stub_mm": 0.35}},
                {"id": "V2", "kind": "pcb_return_via_proximity", "params": {"via_ids": ["V1"], "max_distance_mm": 1.5}},
            ]
        }
        warns2 = audit_assertion_coverage(
            covered, nl, intent="8层板高速换层过孔残桩不超过0.35mm且就近回流地孔", engineering_evidence=eng
        )
        self.assertFalse(any("过孔残桩" in w for w in warns2), warns2)

    def test_b8_b9_b10_warnings(self) -> None:
        nl = self._load_eight_layer_nl()
        data = {"assertions": []}
        warns = audit_assertion_coverage(
            data,
            nl,
            intent="主电源走线线宽不小于0.5mm，且需满足3W串扰间距和高压爬电距离要求，禁止未连接孤立网络",
            engineering_evidence="## PCB 物理摘要\n8层板",
        )
        joined = "\n".join(warns)
        self.assertIn("net_single_pin_orphan_check", joined)
        self.assertIn("pcb_track_width", joined)
        self.assertIn("pcb_parallel_crosstalk_3w", joined)


class TestDryRunDefinitionErrorGuard(unittest.TestCase):
    def test_catches_definition_error_without_leaking_pass_or_fail(self) -> None:
        case_dir = str(REPO_ROOT / "cases" / "eight-layer-hs")
        base_doc = json.loads((REPO_ROOT / "cases" / "eight-layer-hs" / "assertions.json").read_text(encoding="utf-8"))
        # 构造一条一定会 FAIL 的断言（期望 10 层板，实际 8 层） + 一条定义级 ERROR 断言（缺少必填 max_stub_mm）
        data = {
            "case": "eight-layer-hs",
            "project": base_doc["project"],
            "assertions": [
                {
                    "id": "T-FAIL",
                    "kind": "pcb_layer_count",
                    "description": "刻意期望 10 层以触发 FAIL",
                    "source": "测试",
                    "params": {"count": 10},
                },
                {
                    "id": "T-ERR",
                    "kind": "pcb_via_stub_max",
                    "description": "刻意省略 max_stub_mm 以触发参数定义级 ERROR",
                    "source": "测试",
                    "params": {"via_ids": ["v1"]},
                },
            ],
        }
        errs = _dry_run_definition_errors(data, case_dir)
        joined = "\n".join(errs)
        # 绝不能泄露 T-FAIL 的 FAIL 判定
        self.assertNotIn("T-FAIL", joined)
        # 必须拦截 T-ERR 的定义/参数级 ERROR
        self.assertIn("T-ERR", joined)

    def test_exempts_missing_optional_export_files(self) -> None:
        case_dir = str(REPO_ROOT / "cases" / "eight-layer-hs")
        # eight-layer-hs 没有 BOM/CPL 导出文件，此类缺文件提示不应被当成模型写错参数
        data = {
            "case": "eight-layer-hs",
            "assertions": [
                {
                    "id": "T-BOM",
                    "kind": "bom_netlist_match",
                    "description": "测试缺 BOM 豁免",
                    "source": "测试",
                    "params": {},
                }
            ],
        }
        errs = _dry_run_definition_errors(data, case_dir)
        self.assertEqual(errs, [])


class TestModularSkillPackage(unittest.TestCase):
    def test_skill_files_and_144_kind_catalog_parity(self) -> None:
        skill_dir = REPO_ROOT / "skill" / "assertboard"
        skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        for rel in (
            "references/assertion-catalog-144.md",
            "references/workflows.md",
            "references/intent-templates.md",
            "scripts/preflight.py",
            "scripts/repair_preview.py",
        ):
            self.assertIn(rel, skill_md, f"SKILL.md 缺少对 {rel} 的引用")
            self.assertTrue((skill_dir / rel).is_file(), f"缺少文件: {rel}")

        catalog_text = (skill_dir / "references" / "assertion-catalog-144.md").read_text(encoding="utf-8")
        missing = [k for k in KIND_SPECS if f"`{k}`" not in catalog_text]
        self.assertEqual(missing, [], f"144 类断言速查目录缺失 kind: {missing}")

    def test_repair_preview_script_and_mcp_regression_flag(self) -> None:
        script = str(REPO_ROOT / "skill" / "assertboard" / "scripts" / "repair_preview.py")
        res = subprocess.run(
            [sys.executable, script, str(REPO_ROOT / "cases" / "breath-led")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        # breath-led 机械替换值/封装后因未同步 BOM/立创编号会触发新违反 B1-15c/B1-27，退出码必须为 3
        self.assertEqual(res.returncode, 3, res.stderr)
        payload = json.loads(res.stdout)
        self.assertTrue(payload["read_only"])
        self.assertFalse(payload["regression_ok"])
        self.assertIn("B1-3", payload["regression"]["fixed"])
        self.assertGreaterEqual(len(payload["human_confirmation_templates"]), 3)

        # 验证 MCP propose_repairs 可选 include_regression=True
        sys.path.insert(0, str(REPO_ROOT / "mcp"))
        import assertboard_mcp  # noqa: E402

        txt, is_err = assertboard_mcp._tool_propose_repairs(
            {"case_dir": str(REPO_ROOT / "cases" / "breath-led"), "include_regression": True}
        )
        self.assertFalse(is_err, txt)
        mcp_out = json.loads(txt)
        self.assertIn("copy_regression", mcp_out)
        self.assertFalse(mcp_out["copy_regression"]["passed"])

    def test_repair_preview_missing_assertions_reports_structured_error(self) -> None:
        script = str(REPO_ROOT / "skill" / "assertboard" / "scripts" / "repair_preview.py")
        with tempfile.TemporaryDirectory() as td:
            res = subprocess.run(
                [sys.executable, script, td],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stderr)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["read_only"])
            self.assertFalse(payload["regression_ok"])
            self.assertIn("error", payload)
            self.assertIn("修复提案预览失败", payload["error"])

    def test_upgraded_html_report_layers_net_highlight_and_print_css(self) -> None:
        from assertboard.engine import run_case  # noqa: E402
        from assertboard.html_report import render_html  # noqa: E402

        case_dir = str(REPO_ROOT / "cases" / "eight-layer-hs")
        rep = run_case(case_dir)
        html_doc = render_html(rep, case_dir=case_dir)
        # 逐铜层独立开关（Top=1, Bottom=2, Inner1..6=15..20）
        for lid in (1, 2, 15, 16, 17, 18, 19, 20):
            self.assertIn(f'data-layer-id="{lid}"', html_doc)
        self.assertIn("toggleCopperLayer", html_doc)
        # 网表搜索与高亮交互
        self.assertIn('id="net-search"', html_doc)
        self.assertIn('id="net-select"', html_doc)
        self.assertIn('data-net="HS_P"', html_doc)
        self.assertIn("highlightNet(", html_doc)
        # 打印 / 导出 PDF 优化
        self.assertIn("@media print", html_doc)
        self.assertIn("window.print()", html_doc)

    def test_preflight_script_smoke(self) -> None:
        script = str(REPO_ROOT / "skill" / "assertboard" / "scripts" / "preflight.py")
        # 1. eight-layer-hs 应通过 (exit_code == 0)
        res_pass = subprocess.run(
            [sys.executable, script, str(REPO_ROOT / "cases" / "eight-layer-hs")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(res_pass.returncode, 0, res_pass.stderr)
        payload = json.loads(res_pass.stdout)
        self.assertEqual(payload["gate"], "passed")
        self.assertTrue(payload["doctor_ok"])
        self.assertEqual(payload["assertion_kinds_count"], len(KIND_SPECS))

        # 2. breath-led 含真实缺陷应阻断 (exit_code == 1, gate == rejected)
        res_fail = subprocess.run(
            [sys.executable, script, str(REPO_ROOT / "cases" / "breath-led")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(res_fail.returncode, 1, res_fail.stderr)
        payload2 = json.loads(res_fail.stdout)
        self.assertEqual(payload2["gate"], "rejected")
        self.assertGreater(len(payload2["failed_ids"]), 0)

    def test_preflight_missing_or_invalid_assertions_reports_structured_error(self) -> None:
        script = str(REPO_ROOT / "skill" / "assertboard" / "scripts" / "preflight.py")
        with tempfile.TemporaryDirectory() as td:
            case_dir = Path(td) / "empty-case"
            case_dir.mkdir()
            res = subprocess.run(
                [sys.executable, script, str(case_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["gate"], "blocked")
            self.assertIn("error", payload)
            self.assertIn("找不到断言文件", payload["assertion_audit"]["schema_errors"][0])

            (case_dir / "assertions.json").write_text("{bad json", encoding="utf-8")
            res2 = subprocess.run(
                [sys.executable, script, str(case_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(res2.returncode, 2, res2.stderr)
            payload2 = json.loads(res2.stdout)
            self.assertEqual(payload2["gate"], "blocked")
            self.assertIn("格式无效", payload2["assertion_audit"]["schema_errors"][0])

    def test_preflight_since_and_diff_html(self) -> None:
        script = str(REPO_ROOT / "skill" / "assertboard" / "scripts" / "preflight.py")
        case_dir = str(REPO_ROOT / "cases" / "i2c-pullup-min")
        with tempfile.TemporaryDirectory() as td:
            base_json = Path(td) / "base.json"
            html_out = Path(td) / "report.html"
            diff_html = Path(td) / "diff.html"
            res1 = subprocess.run(
                [sys.executable, script, case_dir, "--report-json", str(base_json)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(res1.returncode, 3, res1.stderr)
            self.assertTrue(base_json.is_file())

            res2 = subprocess.run(
                [
                    sys.executable,
                    script,
                    case_dir,
                    "--since",
                    str(base_json),
                    "--html",
                    str(html_out),
                    "--diff-html",
                    str(diff_html),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            p2 = json.loads(res2.stdout)
            self.assertTrue(p2["baseline_comparison"]["gate"]["passed"])
            self.assertIn("pcb-svg", html_out.read_text(encoding="utf-8"))
            self.assertIn("AssertBoard 版本增量对比", diff_html.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
