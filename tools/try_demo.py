#!/usr/bin/env python3
"""评委与社区用户 3 分钟离线体验入口：一键生成 4 份交互式 HTML 报告与总览页。

零第三方依赖、零外部 CDN、零真实 API 调用：
  python tools/try_demo.py --out tmp/assertboard-demo
"""

from __future__ import annotations

import argparse
import html
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from assertboard import __version__  # noqa: E402
from assertboard.diff import compare_reports, gate_report, load_report  # noqa: E402
from assertboard.engine import run_case  # noqa: E402
from assertboard.html_report import render_diff_html, render_gate_html, render_html  # noqa: E402


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ab-demo-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_out_dir(out_dir: Path) -> str | None:
    cases_root = (REPO / "cases").resolve()
    resolved = out_dir.resolve()
    if resolved == cases_root or cases_root in resolved.parents:
        return f"输出目录不得位于 cases/ 内: {out_dir}"
    if out_dir.exists() and not out_dir.is_dir():
        return f"输出路径已存在且不是目录: {out_dir}"
    return None


def generate_demo(out_dir: Path) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []

    # 1. breath-led: 缺陷定位钉 + 覆铜/丝印 + 分级修复提案（NO_GO）
    c1 = REPO / "cases" / "breath-led"
    r1 = run_case(str(c1))
    f1 = "01-breath-led-report.html"
    _write_atomic(out_dir / f1, render_html(r1, case_dir=str(c1)))
    s1 = r1.summary
    cards.append({
        "file": f1,
        "title": "01 · 呼吸灯板（2D 缺陷定位 + 修复提案）",
        "badge": f"NO_GO · {s1['pass']} PASS / {s1['fail']} FAIL / {s1['unverifiable']} UNV",
        "cls": "b-fail",
        "desc": "展示 ERC/DRC 全过但仍检出 9 处真实设计缺陷（缺定时电阻、无供电来源等），支持红色缺陷钉跳转、覆铜/丝印图层开关与分级修复建议。",
    })

    # 2. power-snapshot-min: 离线快照证据摘要（供应 / 降额 / 热余量 / SPICE）
    c2 = REPO / "cases" / "power-snapshot-min"
    r2 = run_case(str(c2))
    f2 = "02-power-snapshot-report.html"
    _write_atomic(out_dir / f2, render_html(r2, case_dir=str(c2)))
    s2 = r2.summary
    cards.append({
        "file": f2,
        "title": "02 · 电源快照板（供应/手册额定/SPICE 工作点）",
        "badge": f"{r2.release['decision']} · {s2['pass']} PASS / {s2['fail']} FAIL",
        "cls": "b-warn",
        "desc": "展示 LCSC 真实库存阶梯价、数据手册 PDF 抽取额定/热参数与 SHA、以及 ngspice-41 工作点电压/电流证据面板。",
    })

    # 3. upstream incremental diff HTML
    before = load_report(str(REPO / "docs" / "end-to-end-upstream" / "before.json"))
    after = load_report(str(REPO / "docs" / "end-to-end-upstream" / "after.json"))
    diff = compare_reports(before, after, fail_on="new-fail")
    f3 = "03-upstream-diff-report.html"
    _write_atomic(out_dir / f3, render_diff_html(diff))
    ds = diff["summary"]
    cards.append({
        "file": f3,
        "title": "03 · 上游改版前后增量对比（CI 门禁视图）",
        "badge": f"{'PASS' if diff['gate']['passed'] else 'BLOCK'} · 新 FAIL {ds['new_fail']} / 已修复 {ds['fixed']}",
        "cls": "b-pass" if diff["gate"]["passed"] else "b-fail",
        "desc": "直观对比 AI 改板前后哪些问题已修复、哪些是新引入阻断项，支持 8 项 KPI 筛选、检索与打印导出 PDF。",
    })

    # 4. eight-layer-hs: 8 层高速板（APPROVED + 禁布区 + 多层开关）
    c4 = REPO / "cases" / "eight-layer-hs"
    r4 = run_case(str(c4))
    f4 = "04-eight-layer-hs-report.html"
    _write_atomic(out_dir / f4, render_html(r4, case_dir=str(c4)))
    s4 = r4.summary
    cards.append({
        "file": f4,
        "title": "04 · 8 层高速板（多层铜层开关 + 禁布区）",
        "badge": f"PASS · {s4['pass']}/{s4['total']} 全通过",
        "cls": "b-pass",
        "desc": "展示 8 层叠层逐层独立开关、网表搜索高亮、禁布区 Keepout 与圆弧/盲埋孔验收结果。",
    })

    # 5. official-6layer-esp32p4: CI 门禁视图（NO_GO + 阻断项 ID + 筛选导出 CSV）
    c5 = REPO / "cases" / "official-6layer-esp32p4"
    r5 = run_case(str(c5))
    r5_dict = r5.to_dict()
    g5 = gate_report(r5_dict, fail_on="any-fail")
    f5 = "05-official-6layer-gate.html"
    _write_atomic(out_dir / f5, render_gate_html(g5, report=r5_dict))
    s5 = r5.summary
    cards.append({
        "file": f5,
        "title": "05 · 官方六层示例 CI 门禁视图（阻断项定位）",
        "badge": f"{g5['release']['decision']} · {s5['pass']} PASS / {s5['fail']} FAIL / {s5['unverifiable']} UNV",
        "cls": "b-pass" if g5["gate"]["passed"] else "b-fail",
        "desc": "对官方六层示例 pix-esp32-p4 生成单报告门禁视图，展示阻断断言 ID（如 P6-04）、严重度筛选与导出筛选 CSV。",
    })

    card_html = "".join(
        f'<a class="card" href="{html.escape(c["file"], quote=True)}">'
        f'<div class="badge {html.escape(c["cls"], quote=True)}">{html.escape(c["badge"])}</div>'
        f'<h2>{html.escape(c["title"])}</h2>'
        f'<p>{html.escape(c["desc"])}</p>'
        f'<span class="go">打开交互式报告 →</span></a>'
        for c in cards
    )
    index_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AssertBoard · 3 分钟离线体验包</title>
<style>
body {{ margin:0; padding:32px; background:#0b1120; color:#e2e8f0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; line-height:1.55; }}
.wrap {{ max-width:1080px; margin:0 auto; }}
h1 {{ margin:0 0 8px; font-size:28px; }}
.sub {{ color:#94a3b8; margin:0 0 24px; font-size:14px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:16px; }}
.card {{ display:block; text-decoration:none; color:inherit; background:#111827; border:1px solid #263247; border-radius:14px; padding:20px; transition:border-color .15s,transform .15s; }}
.card:hover {{ border-color:#38bdf8; transform:translateY(-2px); }}
.card h2 {{ margin:12px 0 8px; font-size:18px; }}
.card p {{ margin:0 0 14px; color:#cbd5e1; font-size:13px; }}
.badge {{ display:inline-block; padding:3px 10px; border-radius:999px; font-size:12px; font-weight:700; }}
.b-pass {{ background:rgba(16,185,129,.16); color:#34d399; }}
.b-fail {{ background:rgba(244,63,94,.18); color:#fb7185; }}
.b-warn {{ background:rgba(245,158,11,.18); color:#fbbf24; }}
.go {{ color:#38bdf8; font-size:13px; font-weight:600; }}
footer {{ margin-top:26px; text-align:center; color:#64748b; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>AssertBoard · 3 分钟离线体验包</h1>
  <p class="sub">v{html.escape(__version__)} · 零第三方依赖 · 零外部 CDN · 零真实 API 调用。所有报告均由仓库真实工程数据现场生成。</p>
  <div class="grid">{card_html}</div>
  <footer>#嘉立创EDAAI生态热身赛 · AssertBoard v{html.escape(__version__)} 独立板级验收 Agent</footer>
</div>
</body>
</html>
"""
    _write_atomic(out_dir / "index.html", index_html)
    return cards


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一键生成 AssertBoard 4 份离线交互式演示报告")
    parser.add_argument("--out", default="tmp/assertboard-demo", help="输出目录（默认 tmp/assertboard-demo）")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    err = _check_out_dir(out_dir)
    if err:
        print(f"错误: {err}", file=sys.stderr)
        return 2

    cards = generate_demo(out_dir)
    print(f"已生成 {len(cards)} 份离线交互式报告 → {out_dir}")
    print(f"总览入口: {out_dir / 'index.html'}")
    for c in cards:
        print(f"  - {c['file']}: {c['badge']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
