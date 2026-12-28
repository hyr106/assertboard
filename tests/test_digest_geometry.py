"""工程摘要几何/生产事实增强测试（盲审摘要补齐 PCB 几何、丝印与 Gerber 明细）。"""

from __future__ import annotations

import json
import os
import unittest

from assertboard.baseline import build_digest
from assertboard.crosscheck import build_blind_digest
from assertboard.evidence.production import inspect_gerber

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DFM = os.path.join(ROOT, "cases", "dfm-prod-min")
BREATH = os.path.join(ROOT, "cases", "breath-led")


class DigestGeometryTest(unittest.TestCase):
    def _blind(self) -> str:
        with open(os.path.join(DFM, "assertions.json"), encoding="utf-8") as f:
            meta = json.load(f)
        return build_blind_digest(DFM, meta.get("project"))

    def test_blind_digest_includes_pcb_geometry_sections(self):
        d = self._blind()
        for heading in ("4.6 板框", "4.7 焊盘几何", "4.8 走线几何", "4.9 过孔", "4.10 丝印", "4.11 铜图元", "4.12 同层异网走线/圆弧-焊盘最小净距实测", "4.13 同层异网走线交叉与最小线间距", "4.14 异网焊盘-焊盘", "4.15 异网铜净距按网络对", "4.16 器件焊盘外包络", "4.17 同网同层直线走线端点交汇", "4.18 丝印油墨边", "4.19 铺铜 POURED 实际铜皮"):
            self.assertIn(heading, d)
        self.assertIn("焊盘按旋转后矩形精确计算", d)
        self.assertIn("不含覆铜实际铜皮", d)
        self.assertIn("全板最小净距", d)
        self.assertIn("旋转(°)", d)
        self.assertIn("PCB 解析统计", d)
        self.assertIn("J1.1", d)
        self.assertIn("1.050", d)  # J1 通孔孔径 mm
        self.assertIn("owner=C1", d)
        self.assertIn("DNP 标记", d)
        self.assertIn("Gerber 各条目字节数", d)
        self.assertIn("Gerber_TopLayer.GTL", d)
        # 盲审摘要仍不得泄露引擎判定或断言编号
        for token in ("PASS", "FAIL", "UNVERIFIABLE", "assertions", "B1-", "C2-"):
            self.assertNotIn(token, d)

    def test_digest_geometry_gated_by_scope_flag(self):
        plain = build_digest(DFM)
        rich = build_digest(DFM, include_track_rule_scope=True)
        self.assertNotIn("### 4.7 焊盘几何", plain)
        self.assertIn("### 4.7 焊盘几何", rich)
        self.assertNotIn("### 1.4 符号引脚号", plain)
        self.assertIn("### 1.4 符号引脚号", rich)
        self.assertIn("### 4.19 铺铜 POURED 实际铜皮", rich)
        self.assertIn("DNP 标记", rich)
        self.assertIn("旋转(°)", rich)

    def test_digest_semantics_notes_for_ambiguous_fields(self):
        d = self._blind()
        self.assertIn("12=多层通孔", d)
        self.assertIn("焊盘宽×高为外接矩形尺寸", d)
        self.assertIn("钻孔 0.000 表示非钻孔焊盘", d)
        self.assertIn("每段 length 为走线中心线长度", d)
        self.assertNotIn("PCB 文件未提供丝印线宽", d)
        self.assertIn("实际油墨线宽 width（mm）", d)
        self.assertIn("width=", d)
        self.assertIn("计入油墨半径（width/2）", d)
        self.assertIn("空体为空体墓碑记录，不计入解析失败", d)

    def test_large_board_geometry_is_bounded_with_explicit_note(self):
        d = build_digest(BREATH, include_track_rule_scope=True)
        self.assertIn("走线仅展示前 120 段", d)
        self.assertIn("丝印仅展示前 80 条", d)
        # 仍应保留未展示计数提示，不能把截断写成不存在
        self.assertIn("不代表不存在", d)

    def test_gerber_entry_sizes_match_zip(self):
        g = inspect_gerber(os.path.join(DFM, "export", "dfm-prod-min-gerber.zip"))
        self.assertGreater(len(g.entry_sizes), 0)
        self.assertIn("Gerber_TopLayer.GTL", g.entry_sizes)
        self.assertGreater(g.entry_sizes["Gerber_TopLayer.GTL"], 0)
        d = self._blind()
        self.assertIn(f"Gerber_TopLayer.GTL: {g.entry_sizes['Gerber_TopLayer.GTL']} 字节", d)


if __name__ == "__main__":
    unittest.main()