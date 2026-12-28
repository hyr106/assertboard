"""安装孔断言 `pcb_mounting_holes_present` 的真实样例与负例测试。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from assertboard.engine import run_case

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MH_CASE = os.path.join(REPO, "cases", "mounting-holes-m3")
PCB_REL = Path("pcb") / "PCB1.epcb2"
H1_CID = "a1b2c3d4e5f60001"
H2_CID = "a1b2c3d4e5f60002"
HOLE_3_2_MIL = "125.984"


def _copy_case(tmp: str) -> Path:
    dst = Path(tmp) / "mounting-holes-m3"
    shutil.copytree(MH_CASE, dst)
    return dst


def _filter_pcb_records(case_dir: Path, drop_fragment: str) -> None:
    pcb = case_dir / PCB_REL
    lines = pcb.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if drop_fragment not in line]
    pcb.write_text("\n".join(kept) + "\n", encoding="utf-8")


def _replace_hole_diameter(case_dir: Path, new_mil: str) -> None:
    pcb = case_dir / PCB_REL
    text = pcb.read_text(encoding="utf-8")
    # 只替换 M3 安装孔封装内的 hole 字段（width/height），不动其它封装
    old = f'"hole":{{"holeType":"ROUND","width":{HOLE_3_2_MIL},"height":{HOLE_3_2_MIL}}}'
    new = f'"hole":{{"holeType":"ROUND","width":{new_mil},"height":{new_mil}}}'
    if old not in text:
        raise AssertionError("未找到 M3 安装孔的 hole 字段")
    pcb.write_text(text.replace(old, new), encoding="utf-8")


def _by_id(report):
    return {r.assertion_id: r for r in report.results}


class TestMountingHolesCase(unittest.TestCase):
    def test_positive_case_uses_real_h1_h2_m3_holes(self):
        report = run_case(MH_CASE)
        s = report.summary
        self.assertEqual((s["total"], s["pass"], s["fail"], s["unverifiable"], s["error"]), (3, 3, 0, 0, 0))
        self.assertEqual(report.release["decision"], "PASS")
        by_id = _by_id(report)
        self.assertIn("H1.1(3.20mm)", by_id["MH-1"].evidence)
        self.assertIn("H2.1(3.20mm)", by_id["MH-1"].evidence)
        self.assertIn("H1.1(3.20mm)", by_id["MH-2"].evidence)
        self.assertIn("H2.1(3.20mm)", by_id["MH-2"].evidence)

    def test_negative_missing_holes(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            # 删除 H1/H2 的 COMPONENT/ATTR/PAD_NET 记录（位号前缀 a1b2c3d4e5f6000 同时覆盖 H1/H2）
            pcb = case / PCB_REL
            lines = pcb.read_text(encoding="utf-8").splitlines()
            kept = []
            for line in lines:
                if '"type":"COMPONENT"' in line or '"type":"ATTR"' in line or '"type":"PAD_NET"' in line:
                    if H1_CID in line or H2_CID in line:
                        continue
                kept.append(line)
            pcb.write_text("\n".join(kept) + "\n", encoding="utf-8")
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(report.summary["pass"], 0)
            self.assertEqual(report.summary["fail"], 2)
            self.assertEqual(by_id["MH-1"].verdict.value, "FAIL")
            self.assertEqual(by_id["MH-2"].verdict.value, "FAIL")
            self.assertIn("未找到钻孔焊盘", by_id["MH-1"].note + str(by_id["MH-1"].violations))

    def test_negative_hole_diameter_too_large(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            _replace_hole_diameter(case, "157.48")  # 4.0 mm > 3.4 mm 上界
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(report.summary["fail"], 2)
            self.assertEqual(by_id["MH-1"].verdict.value, "FAIL")
            self.assertIn("4.000mm", str(by_id["MH-1"].violations))
            self.assertEqual(by_id["MH-2"].verdict.value, "FAIL")

    def test_negative_hole_diameter_too_small(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            _replace_hole_diameter(case, "98.425")  # 2.5 mm < 3.0 mm 下界
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(report.summary["fail"], 2)
            self.assertEqual(by_id["MH-1"].verdict.value, "FAIL")
            self.assertIn("2.500mm", str(by_id["MH-1"].violations))

    def test_negative_only_one_hole_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            pcb = case / PCB_REL
            lines = pcb.read_text(encoding="utf-8").splitlines()
            kept = []
            for line in lines:
                if '"type":"COMPONENT"' in line or '"type":"ATTR"' in line or '"type":"PAD_NET"' in line:
                    if H2_CID in line:
                        continue
                kept.append(line)
            pcb.write_text("\n".join(kept) + "\n", encoding="utf-8")
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(report.summary["fail"], 2)
            self.assertEqual(by_id["MH-1"].verdict.value, "FAIL")
            self.assertIn("H2", str(by_id["MH-1"].violations))
            self.assertEqual(by_id["MH-2"].verdict.value, "FAIL")

    def test_negative_count_deficit_even_when_both_holes_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            apath = case / "assertions.json"
            data = json.loads(apath.read_text(encoding="utf-8"))
            data["assertions"][0]["params"]["min_count"] = 3
            apath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(by_id["MH-1"].verdict.value, "FAIL")
            self.assertIn("安装孔 >= 3 个", str(by_id["MH-1"].violations))
            self.assertEqual(by_id["MH-2"].verdict.value, "PASS")

    @staticmethod
    def _move_hole_component(case_dir: Path, cid: str, new_x_mil: float, new_y_mil: float) -> None:
        pcb = case_dir / PCB_REL
        lines = pcb.read_text(encoding="utf-8").splitlines()
        out = []
        moved = 0
        for line in lines:
            head_s, sep, body_s = line.partition("||")
            if sep and f'"id":"{cid}"' in head_s and '"type":"COMPONENT"' in head_s:
                body = json.loads(body_s.rstrip("|").strip())
                body["x"] = new_x_mil
                body["y"] = new_y_mil
                body_s = json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"
                line = head_s + "||" + body_s
                moved += 1
            out.append(line)
        if moved != 1:
            raise AssertionError(f"应恰移动 1 个 {cid} COMPONENT 记录，实际 {moved}")
        pcb.write_text("\n".join(out) + "\n", encoding="utf-8")

    def test_clearance_baseline_reports_clean_positions(self):
        report = run_case(MH_CASE)
        by_id = _by_id(report)
        self.assertEqual(by_id["X-MH-1"].verdict.value, "PASS")
        self.assertEqual(by_id["X-MH-1"].violations, [])

    def test_negative_clearance_hole_far_outside_board_fails(self):
        """回归：旧实现只算孔心到板边线段距离，孔在板外 61mm 反而算出大距离而误判 PASS。"""
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            self._move_hole_component(case, H2_CID, 3600.0, 200.0)  # 91.44mm，远超板宽 30mm
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(by_id["X-MH-1"].verdict.value, "FAIL")
            self.assertIn("板框外", str(by_id["X-MH-1"].violations))
            # 数量与孔径断言不受位置影响
            self.assertEqual(by_id["MH-1"].verdict.value, "PASS")
            self.assertEqual(by_id["MH-2"].verdict.value, "PASS")

    def test_negative_clearance_hole_near_board_edge_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = _copy_case(tmp)
            self._move_hole_component(case, H1_CID, 60.0, 625.0)  # 孔心距左边 1.524mm < 3.0mm
            report = run_case(str(case))
            by_id = _by_id(report)
            self.assertEqual(by_id["X-MH-1"].verdict.value, "FAIL")
            self.assertEqual(by_id["MH-1"].verdict.value, "PASS")


if __name__ == "__main__":
    unittest.main()