"""运行时归档事实盲审摘要（runtime_digest）单元测试与全案例纪律守护。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from assertboard.baseline import build_digest
from assertboard.crosscheck import build_blind_digest
from assertboard.evidence.runtime_digest import render_runtime_facts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(ROOT, "cases")


class TestRuntimeDigest(unittest.TestCase):
    def test_all_local_cases_clean_bounded_and_id_free(self):
        for name in sorted(os.listdir(CASES)):
            cdir = os.path.join(CASES, name)
            ap = os.path.join(cdir, "assertions.json")
            if not os.path.isfile(ap):
                continue
            with open(ap, encoding="utf-8") as f:
                meta = json.load(f)
            proj = meta.get("project") if isinstance(meta.get("project"), dict) else {}
            if proj.get("external_project") or proj.get("runtime_only"):
                continue
            with self.subTest(case=name):
                text, _hd, _he, _ha = render_runtime_facts(cdir)
                for tok in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
                    self.assertNotIn(tok, text)
                self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", text))
                for a in meta.get("assertions", []):
                    aid = str(a.get("id") or "")
                    if aid:
                        self.assertNotIn(aid, text)
                full = build_blind_digest(cdir, meta.get("project"))
                self.assertLess(len(full), 120000)
                for tok in ("PASS", "FAIL", "UNVERIFIABLE", "assertions"):
                    self.assertNotIn(tok, full)

    def test_no_runtime_dir_returns_empty_and_keeps_section6_line(self):
        tmp = tempfile.mkdtemp()
        try:
            dst = os.path.join(tmp, "case")
            shutil.copytree(os.path.join(CASES, "breath-led", "export"), os.path.join(dst, "export"))
            shutil.copytree(os.path.join(CASES, "breath-led", "pcb"), os.path.join(dst, "pcb"))
            self.assertEqual(render_runtime_facts(dst), ("", False, False, False))
            d = build_digest(dst)
            self.assertIn("- ERC / DRC 检查报告", d)
            # 模拟模块未追加时摘要逐字节不变
            with mock.patch("assertboard.evidence.runtime_digest.render_runtime_facts", return_value=("", False, False, False)):
                self.assertEqual(build_digest(dst), d)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_upstream_runtime_facts_fill_production_stackup_erc_gaps(self):
        text, has_drc, has_erc, has_any = render_runtime_facts(os.path.join(CASES, "upstream-rc-filter"))
        self.assertTrue(has_drc and has_erc and has_any)
        self.assertIn("10096", text)          # gerber 运行时导出字节数
        self.assertIn("62.994 mil", text)      # 叠层总厚源值与单位
        self.assertIn("1.60005 mm", text)      # 换算为 mm
        self.assertIn("ercGate = true", text)  # sch_erc_clean 的原始布尔依据
        # 原始 DRC 事实如实呈现：上游案例 drcGate=false 且有 1 个 Netlist Error，不替引擎或模型粉饰
        self.assertIn("drcGate", text)
        self.assertIn("Netlist Error=1", text)
        d = build_digest(os.path.join(CASES, "upstream-rc-filter"))
        self.assertNotIn("- ERC / DRC 检查报告\n", d)
        self.assertIn("## 6. 本摘要未提供的数据", d)
        # 运行时导出的 BOM 数量 3 与原理图器件 3 的依据可直接读取
        self.assertIn("schBom", d)

    def test_breath_led_library_and_drc_facts(self):
        d = build_digest(os.path.join(CASES, "breath-led"))
        self.assertIn("系统库返回记录中的立创编号清单", d)
        self.assertIn("C19702", d)
        self.assertIn("0819f05c4eef4c71ace90d822a990e87", d)
        self.assertIn("drcGate", d)
        # breath-led 归档 ERC 存在 2 条 warn 明细且 ercGate=false，如实渲染
        self.assertIn("ercGate = false", d)
        self.assertIn("ERC 明细条数 = 2", d)

    def test_format_validation_archive_sha256_consistency_rendered(self):
        d = build_digest(os.path.join(CASES, "dfm-prod-min"))
        self.assertIn("format validate", d)
        self.assertIn("records=703", d)
        self.assertIn("pcb_records=273", d)
        self.assertIn("warning_count=5", d)
        self.assertIn("两份 sha256 是否一致：一致", d)

    def test_malformed_runtime_json_never_raises_and_never_leaks(self):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "runtime"))
            with open(os.path.join(tmp, "runtime", "evidence.json"), "w", encoding="utf-8") as f:
                f.write("{not json")
            self.assertEqual(render_runtime_facts(tmp), ("", False, False, False))

            weird = {
                "available": True,
                "source": "D:\\Users\\secret\\case",
                "cli_version": "4.1.128 PASS",
                "production": {"files": {"gerber": {"name": "D:\\x\\g.zip", "size": 10**100, "quantitySum": "bad"}}, "errors": {"gerber": "C:\\err PASS"}},
                "pcb": {"pcbs": [{"name": "PCB1", "stackup": {"unit": "inch", "totalThickness": float("inf")}, "drcGate": "yes"}]},
            }
            with open(os.path.join(tmp, "runtime", "evidence.json"), "w", encoding="utf-8") as f:
                json.dump(weird, f)
            text, _hd, _he, _ha = render_runtime_facts(tmp)
            self.assertNotIn("PASS", text)
            self.assertNotIn("D:\\", text)
            self.assertNotIn("C:\\", text)
            text.encode("utf-8")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_duplicate_keys_and_non_true_available_ignored(self):
        from assertboard.evidence.netlist import load_netlist

        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "runtime"))
            ev_path = os.path.join(tmp, "runtime", "evidence.json")
            # available 为字符串或重复键均不得当作可用归档
            for raw in (
                '{"available":"true","source":"archived"}',
                '{"available":false,"available":true,"source":"archived"}',
            ):
                with open(ev_path, "w", encoding="utf-8-sig") as f:
                    f.write(raw)
                self.assertEqual(render_runtime_facts(tmp), ("", False, False, False))

            # 网表重复属性键必须拒绝
            nl_path = os.path.join(tmp, "dup.net")
            with open(nl_path, "w", encoding="utf-8-sig") as f:
                f.write('{"components":{"u1":{"props":{"Designator":"R1","Value":"100","Value":"220"},"pinInfoMap":{}}}}')
            with self.assertRaisesRegex(ValueError, "重复字段"):
                load_netlist(nl_path)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_float_or_none_handles_huge_int_overflow_and_inject_rewrite_bom(self):
        from assertboard.evidence.runtime_digest import _float_or_none
        from assertboard.inject import _rewrite_pcb

        self.assertIsNone(_float_or_none(10**400))
        self.assertIsNone(_float_or_none(True))
        self.assertIsNone(_float_or_none(float("nan")))
        self.assertEqual(_float_or_none(3.5), 3.5)

        tmp = tempfile.mkdtemp(prefix="ab-bom-pcb-")
        try:
            pcb_path = os.path.join(tmp, "bom.epcb2")
            with open(pcb_path, "w", encoding="utf-8-sig") as f:
                f.write('{"type":"DOCHEAD","id":"b1"}||{"uuid":"U1","docType":"PCB"}|\n')
            seen: list[str] = []

            def _visitor(head, _body):
                seen.append(str(head.get("type")))
                return None

            _rewrite_pcb(pcb_path, _visitor)
            self.assertEqual(seen, ["DOCHEAD"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_load_archived_rejects_bad_paths_and_ignores_eprj3_dir(self):
        import json
        from assertboard.evidence.runtime import load_archived

        class _BytesPath:
            def __fspath__(self):
                return b"ev.json"

        class _BrokenPath:
            def __fspath__(self):
                return 123

        for bad in (_BytesPath(), _BrokenPath(), "   ", 123):
            with self.subTest(bad=bad):
                res = load_archived(bad, "")  # type: ignore[arg-type]
                self.assertFalse(res.available)

        tmp = tempfile.mkdtemp(prefix="ab-rt-dir-")
        try:
            os.mkdir(os.path.join(tmp, "decoy.eprj3"))
            ev_path = os.path.join(tmp, "ev.json")
            with open(ev_path, "w", encoding="utf-8") as f:
                json.dump({"available": True, "project_sha256": "a" * 64, "external_project": False}, f)
            res = load_archived(ev_path, tmp)
            self.assertFalse(res.available)
            self.assertIn("找不到 .eprj3", res.reason)
            res_bad_proj = load_archived(ev_path, _BytesPath())  # type: ignore[arg-type]
            self.assertFalse(res_bad_proj.available)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
