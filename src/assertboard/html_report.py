"""零依赖单文件交互式 HTML 板级验收报告。

把断言引擎的验收结果、PCB 物理几何（.epcb2 板框/走线/弧线/过孔/焊盘/禁布区/器件位号）、
违反项双坐标系定位（原理图图页坐标 + PCB 毫米坐标）与分级修复提案渲染为一个可离线打开的
单文件交互式 HTML 仪表盘，无需任何外部 CDN 或第三方依赖。
"""

from __future__ import annotations

import glob
import html
import json
import math
import os
from typing import Any

from .assertion import Report, Result, Verdict
from .evidence.pcb import MIL_TO_MM, PcbBoard, load_pcb, mil_to_mm
from .repair import build_proposals

_LAYER_COLORS: dict[int, str] = {
    1: "#ef4444",  # TOP
    2: "#3b82f6",  # BOTTOM
    15: "#f59e0b",  # Inner1
    16: "#10b981",  # Inner2
    17: "#a855f7",  # Inner3
    18: "#ec4899",  # Inner4
    19: "#06b6d4",  # Inner5
    20: "#84cc16",  # Inner6
}


def _find_case_pcb(case_dir: str | None) -> PcbBoard | None:
    if not case_dir or not os.path.isdir(case_dir):
        return None
    pcbs = sorted(glob.glob(os.path.join(case_dir, "pcb", "*.epcb2")))
    if not pcbs:
        return None
    try:
        return load_pcb(pcbs[0])
    except Exception:
        return None


def _layer_group(layer_id: int) -> str:
    if layer_id == 1:
        return "top"
    if layer_id == 2:
        return "bottom"
    return "inner"


def _layer_color(layer_id: int) -> str:
    return _LAYER_COLORS.get(layer_id, "#eab308")


def _render_pcb_svg(
    board: PcbBoard | None,
    report: Report,
) -> tuple[str, dict[str, Any]]:
    """根据 .epcb2 真实坐标生成 2D 交互式 SVG 视图与元信息。"""
    if board is None:
        return "", {"available": False}

    # 计算视图包围盒（优先板框，缺失时回退到器件/焊盘/走线范围）
    bbox = board.bbox_mil
    if bbox is None:
        xs: list[float] = []
        ys: list[float] = []
        for c in board.components.values():
            xs.append(c.x_mil)
            ys.append(c.y_mil)
        for p in board.pads:
            xs.append(p.x_mil)
            ys.append(p.y_mil)
        for t in board.tracks:
            xs.extend((t.x1, t.x2))
            ys.extend((t.y1, t.y2))
        if not xs or not ys:
            return "", {"available": False}
        bbox = (min(xs), min(ys), max(xs), max(ys))

    min_x_mm = mil_to_mm(bbox[0])
    min_y_mm = mil_to_mm(bbox[1])
    max_x_mm = mil_to_mm(bbox[2])
    max_y_mm = mil_to_mm(bbox[3])
    w_mm = max(max_x_mm - min_x_mm, 1.0)
    h_mm = max(max_y_mm - min_y_mm, 1.0)
    pad_mm = max(w_mm, h_mm) * 0.08 + 1.5

    # PCB y 轴向上，SVG y 轴向下：sy(y_mm) = max_y_mm - y_mm
    def sx(x_mm: float) -> float:
        return x_mm - min_x_mm + pad_mm

    def sy(y_mm: float) -> float:
        return max_y_mm - y_mm + pad_mm

    vb_w = w_mm + 2 * pad_mm
    vb_h = h_mm + 2 * pad_mm
    stroke_scale = max(w_mm, h_mm) / 140.0

    parts: list[str] = []
    parts.append(
        f'<svg id="pcb-svg" viewBox="0 0 {vb_w:.3f} {vb_h:.3f}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="PCB 2D 视图">'
    )
    parts.append(
        "<defs>"
        '<pattern id="pcb-grid" width="5" height="5" patternUnits="userSpaceOnUse">'
        '<path d="M 5 0 L 0 0 0 5" fill="none" stroke="rgba(148,163,184,0.12)" stroke-width="0.12"/>'
        "</pattern>"
        "</defs>"
    )
    parts.append(f'<rect x="0" y="0" width="{vb_w:.3f}" height="{vb_h:.3f}" fill="url(#pcb-grid)"/>')

    # 板框多边形
    if len(board.outline_points) >= 3:
        pts = " ".join(f"{sx(mil_to_mm(x)):.3f},{sy(mil_to_mm(y)):.3f}" for x, y in board.outline_points)
        parts.append(
            f'<polygon points="{pts}" fill="rgba(15, 23, 42, 0.85)" '
            f'stroke="#38bdf8" stroke-width="{max(0.22, stroke_scale * 0.45):.3f}"/>'
        )
    else:
        parts.append(
            f'<rect x="{sx(min_x_mm):.3f}" y="{sy(max_y_mm):.3f}" width="{w_mm:.3f}" height="{h_mm:.3f}" '
            f'fill="rgba(15, 23, 42, 0.85)" stroke="#38bdf8" stroke-width="{max(0.22, stroke_scale * 0.45):.3f}"/>'
        )

    # 禁布区 Keepout
    if board.keepouts:
        parts.append('<g class="layer-keepout">')
        for ko in board.keepouts:
            for poly in ko.polygons:
                if len(poly) >= 3:
                    pts = " ".join(f"{sx(mil_to_mm(x)):.3f},{sy(mil_to_mm(y)):.3f}" for x, y in poly)
                    parts.append(
                        f'<polygon points="{pts}" fill="rgba(245,158,11,0.14)" '
                        f'stroke="#f59e0b" stroke-dasharray="0.8 0.5" stroke-width="{max(0.16, stroke_scale * 0.3):.3f}">'
                        f"<title>Keepout ({html.escape(ko.name or ko.record_id or 'zone')})</title></polygon>"
                    )
        parts.append("</g>")

    # 走线按层分组（先内层，再底层，再顶层）
    by_grp: dict[str, list[str]] = {"inner": [], "bottom": [], "top": []}
    for t in board.tracks:
        grp = _layer_group(t.layer_id)
        col = _layer_color(t.layer_id)
        w = max(mil_to_mm(t.width_mil), 0.12)
        by_grp[grp].append(
            f'<line x1="{sx(mil_to_mm(t.x1)):.3f}" y1="{sy(mil_to_mm(t.y1)):.3f}" '
            f'x2="{sx(mil_to_mm(t.x2)):.3f}" y2="{sy(mil_to_mm(t.y2)):.3f}" '
            f'stroke="{col}" stroke-width="{w:.3f}" stroke-linecap="round" opacity="0.72"/>'
        )
    for arc in board.arcs:
        grp = _layer_group(arc.layer_id)
        col = _layer_color(arc.layer_id)
        w = max(mil_to_mm(arc.width_mil), 0.12)
        # 近似弦段用于轻量展示（工程判定仍按精确弧长）
        by_grp[grp].append(
            f'<line x1="{sx(mil_to_mm(arc.x1)):.3f}" y1="{sy(mil_to_mm(arc.y1)):.3f}" '
            f'x2="{sx(mil_to_mm(arc.x2)):.3f}" y2="{sy(mil_to_mm(arc.y2)):.3f}" '
            f'stroke="{col}" stroke-width="{w:.3f}" stroke-linecap="round" stroke-dasharray="0.6 0.25" opacity="0.82"/>'
        )

    for grp in ("inner", "bottom", "top"):
        if by_grp[grp]:
            parts.append(f'<g class="layer-{grp}">' + "".join(by_grp[grp]) + "</g>")

    # 焊盘
    parts.append('<g class="layer-pads">')
    for p in board.pads:
        cx = sx(mil_to_mm(p.x_mil))
        cy = sy(mil_to_mm(p.y_mil))
        pw = max(mil_to_mm(p.width_mil), 0.25)
        ph = max(mil_to_mm(p.height_mil), 0.25)
        col = "#94a3b8" if p.layer_id == 12 else _layer_color(p.layer_id)
        parts.append(
            f'<rect x="{cx - pw / 2:.3f}" y="{cy - ph / 2:.3f}" width="{pw:.3f}" height="{ph:.3f}" '
            f'rx="{min(pw, ph) * 0.2:.3f}" fill="{col}" opacity="0.88">'
            f"<title>{html.escape(p.designator)}.{html.escape(p.pin)} ({html.escape(p.net)})</title></rect>"
        )
    parts.append("</g>")

    # 过孔
    if board.vias:
        parts.append('<g class="layer-vias">')
        for v in board.vias:
            cx = sx(mil_to_mm(v.x_mil))
            cy = sy(mil_to_mm(v.y_mil))
            r_out = max(mil_to_mm(v.diameter_mil) / 2.0, 0.2)
            r_in = max(mil_to_mm(v.hole_mil) / 2.0, 0.08)
            parts.append(
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_out:.3f}" fill="#cbd5e1" opacity="0.9"/>'
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_in:.3f}" fill="#0f172a">'
                f"<title>VIA net={html.escape(v.net)} ({mil_to_mm(v.hole_mil):.2f}/{mil_to_mm(v.diameter_mil):.2f}mm)</title></circle>"
            )
        parts.append("</g>")

    # 器件位号
    font_size = max(0.95, min(2.2, max(w_mm, h_mm) / 38.0))
    parts.append('<g class="layer-labels">')
    for des, comp in sorted(board.components.items()):
        cx = sx(comp.x_mm)
        cy = sy(comp.y_mm)
        parts.append(
            f'<text x="{cx:.3f}" y="{cy:.3f}" text-anchor="middle" dominant-baseline="central" '
            f'font-size="{font_size:.2f}" font-family="ui-monospace,Consolas,monospace" '
            f'fill="#e2e8f0" opacity="0.88">{html.escape(des)}</text>'
        )
    parts.append("</g>")

    # 违反项红色定位钉（从 FAIL 断言的 pcb_x_mm/pcb_y_mm 或器件中心推导）
    pins_drawn = 0
    seen_pin_keys: set[tuple[str, str, str]] = set()
    parts.append('<g class="layer-defects">')
    pin_r = max(0.85, stroke_scale * 2.1)
    for r in report.results:
        if r.verdict != Verdict.FAIL:
            continue
        for v in r.violations:
            x_mm: float | None = None
            y_mm: float | None = None
            if v.pcb_x_mm and v.pcb_y_mm:
                try:
                    x_mm = float(v.pcb_x_mm)
                    y_mm = float(v.pcb_y_mm)
                except ValueError:
                    x_mm = y_mm = None
            if x_mm is None and v.designator and v.designator in board.components:
                c = board.components[v.designator]
                x_mm, y_mm = c.x_mm, c.y_mm
            if x_mm is None or y_mm is None:
                continue
            key = (r.assertion_id, f"{x_mm:.2f}", f"{y_mm:.2f}")
            if key in seen_pin_keys:
                continue
            seen_pin_keys.add(key)
            pins_drawn += 1
            cx = sx(x_mm)
            cy = sy(y_mm)
            label = f"{r.assertion_id} {v.designator or v.net or ''}".strip()
            parts.append(
                f'<g class="defect-pin" data-aid="{html.escape(r.assertion_id)}" '
                f'onclick="focusAssertion(\'{html.escape(r.assertion_id)}\')">'
                f'<circle class="pin-pulse" cx="{cx:.3f}" cy="{cy:.3f}" r="{pin_r * 1.9:.3f}" '
                f'fill="rgba(244,63,94,0.22)" stroke="#fb7185" stroke-width="{max(0.16, stroke_scale * 0.35):.3f}"/>'
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{pin_r * 0.72:.3f}" fill="#f43f5e" '
                f'stroke="#fff" stroke-width="{max(0.12, stroke_scale * 0.22):.3f}"/>'
                f"<title>{html.escape(label)}: {html.escape(v.describe())}</title>"
                f"</g>"
            )
    parts.append("</g>")
    parts.append("</svg>")

    meta = {
        "available": True,
        "width_mm": round(board.width_mm or w_mm, 2),
        "height_mm": round(board.height_mm or h_mm, 2),
        "copper_layers": len(board.copper_layers),
        "components": len(board.components),
        "tracks": len(board.tracks),
        "arcs": len(board.arcs),
        "vias": len(board.vias),
        "defect_pins": pins_drawn,
    }
    return "".join(parts), meta


def render_html(
    report: Report,
    *,
    case_dir: str | None = None,
    assertion_file: str | None = None,
    pcb: PcbBoard | None = None,
    proposals: list[dict[str, Any]] | None = None,
) -> str:
    """渲染零依赖单文件交互式 HTML 验收报告。"""
    s = report.summary
    board = pcb if pcb is not None else _find_case_pcb(case_dir)
    svg_html, board_meta = _render_pcb_svg(board, report)

    if proposals is None and case_dir and os.path.isdir(case_dir):
        try:
            prop_objs = build_proposals(case_dir, assertion_file, report=report)
            proposals = [p.to_dict() for p in prop_objs]
        except Exception:
            proposals = []
    proposals = proposals or []

    if s["fail"] > 0 or s["error"] > 0:
        gate_label = "门禁拦截 · REJECTED"
        gate_cls = "gate-fail"
    elif s["unverifiable"] > 0:
        gate_label = "需人工复核 · NEEDS REVIEW"
        gate_cls = "gate-warn"
    else:
        gate_label = "全部通过 · APPROVED"
        gate_cls = "gate-pass"

    rows_html: list[str] = []
    for r in report.results:
        v_str = r.verdict.value
        badge_cls = {
            "PASS": "b-pass",
            "FAIL": "b-fail",
            "UNVERIFIABLE": "b-unver",
            "ERROR": "b-err",
        }.get(v_str, "b-unver")

        viol_html = ""
        if r.violations:
            v_items = []
            for v in r.violations:
                coords = []
                if v.sch_page:
                    c_txt = f"图页 {v.sch_page}"
                    if v.sch_x or v.sch_y:
                        c_txt += f"({v.sch_x},{v.sch_y})"
                    coords.append(f'<span class="tag tag-sch">{html.escape(c_txt)}</span>')
                if v.pcb_x_mm or v.pcb_y_mm:
                    coords.append(
                        f'<span class="tag tag-pcb">PCB({html.escape(v.pcb_x_mm)},{html.escape(v.pcb_y_mm)})mm</span>'
                    )
                if v.designator:
                    d_txt = v.designator + (f".{v.pin}" if v.pin else "")
                    coords.append(f'<span class="tag tag-des">{html.escape(d_txt)}</span>')
                if v.net:
                    coords.append(f'<span class="tag tag-net">net={html.escape(v.net)}</span>')
                exp_act = ""
                if v.expected or v.actual:
                    exp_act = (
                        f'<div class="kv">期望 <code>{html.escape(v.expected)}</code> '
                        f'· 实际 <code>{html.escape(v.actual)}</code></div>'
                    )
                det = f'<div class="det">{html.escape(v.detail)}</div>' if v.detail else ""
                v_items.append(f'<div class="viol-item"><div>{"".join(coords)}</div>{exp_act}{det}</div>')
            viol_html = '<div class="viol-list">' + "".join(v_items) + "</div>"

        note_html = f'<div class="note">{html.escape(r.note)}</div>' if r.note else ""
        ev_html = f'<div class="ev">{html.escape(r.evidence)}</div>' if r.evidence else ""
        search_blob = html.escape(
            f"{r.assertion_id} {r.kind} {r.description} {r.evidence} {r.note} "
            + " ".join(v.describe() for v in r.violations)
        ).lower()

        rows_html.append(
            f'<tr id="row-{html.escape(r.assertion_id)}" class="a-row" data-verdict="{v_str}" data-search="{search_blob}">'
            f'<td class="col-id"><strong>{html.escape(r.assertion_id)}</strong><div class="kind">{html.escape(r.kind)}</div></td>'
            f'<td class="col-v"><span class="badge {badge_cls}">{v_str}</span></td>'
            f'<td class="col-desc"><div class="desc">{html.escape(r.description)}</div>{viol_html}{ev_html}{note_html}</td>'
            f"</tr>"
        )

    prop_cards: list[str] = []
    level_zh = {
        "mechanical": ("机械属性修改（写回前须人工确认）", "lvl-mech"),
        "needs_decision": ("需工程决策", "lvl-dec"),
        "needs_design": ("需重新设计 / 布线", "lvl-des"),
    }
    for p in proposals:
        lvl = str(p.get("level") or "needs_design")
        lvl_text, lvl_cls = level_zh.get(lvl, (lvl, "lvl-des"))
        effects = p.get("side_effects") or []
        eff_html = ""
        if effects:
            eff_html = (
                '<ul class="eff-list">'
                + "".join(f"<li>{html.escape(str(e))}</li>" for e in effects)
                + "</ul>"
            )
        aid = html.escape(str(p.get("assertion_id") or ""))
        summary_txt = str(p.get("action") or p.get("summary") or "")
        reason_txt = str(p.get("reason") or "")
        reason_div = f'<div class="det">{html.escape(reason_txt)}</div>' if reason_txt and reason_txt != summary_txt else ""
        prop_cards.append(
            f'<div class="prop-card" onclick="focusAssertion(\'{aid}\')">'
            f'<div class="prop-head"><strong>{aid}</strong>'
            f'<span class="lvl {lvl_cls}">{html.escape(lvl_text)}</span></div>'
            f'<div class="prop-summary">{html.escape(summary_txt or reason_txt)}</div>'
            f"{reason_div}"
            f"{eff_html}"
            f"</div>"
        )

    pcb_section = ""
    if board_meta.get("available"):
        pcb_section = f"""
        <section class="card pcb-card">
          <div class="card-head">
            <div>
              <h2>PCB 2D 几何与缺陷定位视图</h2>
              <p class="sub">{board_meta['width_mm']}×{board_meta['height_mm']} mm · {board_meta['copper_layers']} 铜层 · {board_meta['components']} 器件 · {board_meta['tracks']} 走线 / {board_meta['arcs']} 圆弧 · {board_meta['vias']} 过孔 · <strong class="txt-fail">{board_meta['defect_pins']} 处缺陷坐标钉</strong></p>
            </div>
            <div class="layer-toggles">
              <label><input type="checkbox" checked onchange="toggleLayer('top', this.checked)"> 顶层</label>
              <label><input type="checkbox" checked onchange="toggleLayer('bottom', this.checked)"> 底层</label>
              <label><input type="checkbox" checked onchange="toggleLayer('inner', this.checked)"> 内层</label>
              <label><input type="checkbox" checked onchange="toggleLayer('vias', this.checked)"> 过孔</label>
              <label><input type="checkbox" checked onchange="toggleLayer('keepout', this.checked)"> 禁布区</label>
              <label><input type="checkbox" checked onchange="toggleLayer('labels', this.checked)"> 位号</label>
            </div>
          </div>
          <div class="svg-wrap">{svg_html}</div>
          <p class="hint">点击图上红色脉动圆点可自动定位并高亮下方对应违反项；所有坐标直接取自 .epcb2 工程原文件。</p>
        </section>
        """

    repair_section = ""
    if prop_cards:
        repair_section = f"""
        <section class="card">
          <div class="card-head">
            <div>
              <h2>分级修复提案与连带影响（{len(prop_cards)} 项）</h2>
              <p class="sub">引擎严格只读：所有写回操作必须在人工确认与副本回归通过后执行。</p>
            </div>
          </div>
          <div class="prop-grid">{"".join(prop_cards)}</div>
        </section>
        """

    case_esc = html.escape(report.case)
    gen_esc = html.escape(report.generated_at)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AssertBoard 验收报告 · {case_esc}</title>
<style>
:root {{
  --bg: #0b1120; --card: #111827; --card2: #1e293b; --border: #263247;
  --text: #e2e8f0; --muted: #94a3b8; --pass: #10b981; --fail: #f43f5e;
  --warn: #f59e0b; --err: #c084fc; --accent: #38bdf8;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 24px; background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.5;
}}
.wrap {{ max-width: 1320px; margin: 0 auto; }}
header {{
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
  gap: 16px; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid var(--border);
}}
h1 {{ margin: 0; font-size: 24px; letter-spacing: 0.2px; }}
.sub {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
.gate {{
  padding: 8px 16px; border-radius: 999px; font-weight: 700; font-size: 14px;
}}
.gate-pass {{ background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }}
.gate-fail {{ background: rgba(244,63,94,0.16); color: #fb7185; border: 1px solid rgba(244,63,94,0.45); }}
.gate-warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; border: 1px solid rgba(245,158,11,0.45); }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 20px; }}
.kpi {{
  background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
  cursor: pointer; transition: border-color .15s, transform .15s;
}}
.kpi:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
.kpi .label {{ font-size: 12px; color: var(--muted); text-transform: uppercase; }}
.kpi .val {{ font-size: 28px; font-weight: 800; margin-top: 4px; }}
.txt-pass {{ color: var(--pass); }} .txt-fail {{ color: var(--fail); }}
.txt-warn {{ color: var(--warn); }} .txt-err {{ color: var(--err); }}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 18px 20px; margin-bottom: 20px;
}}
.card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; }}
.card h2 {{ margin: 0; font-size: 17px; }}
.layer-toggles {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--muted); }}
.layer-toggles label {{ cursor: pointer; display: inline-flex; align-items: center; gap: 4px; }}
.svg-wrap {{
  background: #060b16; border: 1px solid var(--border); border-radius: 10px;
  padding: 10px; overflow: auto; max-height: 540px; text-align: center;
}}
#pcb-svg {{ width: 100%; max-height: 500px; height: auto; }}
.defect-pin {{ cursor: pointer; }}
.pin-pulse {{ animation: pulse 1.8s infinite; transform-box: fill-box; transform-origin: center; }}
@keyframes pulse {{ 0% {{ opacity: .85; }} 50% {{ opacity: .25; }} 100% {{ opacity: .85; }} }}
.hint {{ margin: 8px 0 0; font-size: 12px; color: var(--muted); }}
.toolbar {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }}
.tab {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 6px 12px; font-size: 13px; cursor: pointer;
}}
.tab.active {{ background: var(--accent); color: #0b1120; border-color: var(--accent); font-weight: 700; }}
.search {{
  flex: 1; min-width: 220px; background: #0f172a; color: var(--text);
  border: 1px solid var(--border); border-radius: 8px; padding: 7px 12px; font-size: 13px;
}}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th {{ text-align: left; color: var(--muted); font-weight: 600; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
td {{ padding: 11px 8px; border-bottom: 1px solid rgba(38,50,71,0.65); vertical-align: top; }}
tr.highlight {{ background: rgba(244,63,94,0.16); transition: background .4s; }}
.col-id {{ width: 165px; }}
.col-v {{ width: 125px; }}
.kind {{ font-size: 11px; color: var(--muted); font-family: ui-monospace, Consolas, monospace; margin-top: 2px; word-break: break-all; }}
.badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
.b-pass {{ background: rgba(16,185,129,0.16); color: #34d399; }}
.b-fail {{ background: rgba(244,63,94,0.18); color: #fb7185; }}
.b-unver {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
.b-err {{ background: rgba(192,132,252,0.18); color: #d8b4fe; }}
.desc {{ font-weight: 600; }}
.ev {{ margin-top: 5px; font-size: 12px; color: var(--muted); white-space: pre-wrap; }}
.note {{ margin-top: 5px; font-size: 12px; color: #fbbf24; }}
.viol-list {{ margin-top: 6px; display: flex; flex-direction: column; gap: 6px; }}
.viol-item {{ background: rgba(244,63,94,0.08); border-left: 3px solid var(--fail); padding: 6px 10px; border-radius: 6px; }}
.tag {{ display: inline-block; padding: 1px 6px; margin-right: 5px; border-radius: 4px; font-size: 11px; font-family: ui-monospace, Consolas, monospace; }}
.tag-des {{ background: rgba(56,189,248,0.18); color: #7dd3fc; }}
.tag-net {{ background: rgba(168,85,247,0.18); color: #d8b4fe; }}
.tag-pcb {{ background: rgba(244,63,94,0.18); color: #fda4af; }}
.tag-sch {{ background: rgba(16,185,129,0.18); color: #6ee7b7; }}
.kv {{ margin-top: 3px; font-size: 12px; }}
.kv code {{ background: #0f172a; padding: 1px 5px; border-radius: 4px; color: #f8fafc; }}
.det {{ margin-top: 2px; font-size: 12px; color: #cbd5e1; }}
.prop-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 12px; }}
.prop-card {{
  background: var(--card2); border: 1px solid var(--border); border-radius: 10px;
  padding: 12px 14px; cursor: pointer;
}}
.prop-card:hover {{ border-color: var(--accent); }}
.prop-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }}
.lvl {{ font-size: 11px; padding: 2px 7px; border-radius: 6px; font-weight: 700; }}
.lvl-mech {{ background: rgba(56,189,248,0.18); color: #7dd3fc; }}
.lvl-dec {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
.lvl-des {{ background: rgba(244,63,94,0.18); color: #fb7185; }}
.prop-summary {{ font-size: 13px; color: #e2e8f0; }}
.eff-list {{ margin: 8px 0 0; padding-left: 18px; font-size: 12px; color: var(--muted); }}
footer {{ text-align: center; color: var(--muted); font-size: 12px; margin-top: 12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>AssertBoard 板级验收报告 · {case_esc}</h1>
      <p class="sub">生成时间：{gen_esc} · 只信任工程文件真实数据，不采信生成过程自述</p>
    </div>
    <div class="gate {gate_cls}">{gate_label}</div>
  </header>

  <section class="kpis">
    <div class="kpi" onclick="setFilter('ALL')"><div class="label">断言总数</div><div class="val">{s['total']}</div></div>
    <div class="kpi" onclick="setFilter('PASS')"><div class="label">通过 PASS</div><div class="val txt-pass">{s['pass']}</div></div>
    <div class="kpi" onclick="setFilter('FAIL')"><div class="label">违反 FAIL</div><div class="val txt-fail">{s['fail']}</div></div>
    <div class="kpi" onclick="setFilter('UNVERIFIABLE')"><div class="label">需人工确认</div><div class="val txt-warn">{s['unverifiable']}</div></div>
    <div class="kpi" onclick="setFilter('ERROR')"><div class="label">求值错误 ERROR</div><div class="val txt-err">{s['error']}</div></div>
  </section>

  {pcb_section}
  {repair_section}

  <section class="card">
    <div class="card-head">
      <h2>断言逐条判定明细</h2>
      <span id="visible-count" class="sub">显示 {s['total']} / {s['total']} 条</span>
    </div>
    <div class="toolbar">
      <button class="tab active" data-f="ALL" onclick="setFilter('ALL')">全部 ({s['total']})</button>
      <button class="tab" data-f="FAIL" onclick="setFilter('FAIL')">违反 ({s['fail']})</button>
      <button class="tab" data-f="UNVERIFIABLE" onclick="setFilter('UNVERIFIABLE')">需人工确认 ({s['unverifiable']})</button>
      <button class="tab" data-f="PASS" onclick="setFilter('PASS')">通过 ({s['pass']})</button>
      <button class="tab" data-f="ERROR" onclick="setFilter('ERROR')">错误 ({s['error']})</button>
      <input id="q" class="search" type="search" placeholder="搜索位号、网络、断言 ID 或关键词…" oninput="applyFilters()">
    </div>
    <table>
      <thead><tr><th>ID / 类别</th><th>判定</th><th>意图描述 · 双坐标定位 · 取证依据</th></tr></thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
  </section>

  <footer>AssertBoard · 投板前独立断言验收 Agent · 离线单文件报告</footer>
</div>
<script>
let currentFilter = 'ALL';
function setFilter(f) {{
  currentFilter = f;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.f === f));
  applyFilters();
}}
function applyFilters() {{
  const q = (document.getElementById('q').value || '').trim().toLowerCase();
  let shown = 0, total = 0;
  document.querySelectorAll('tr.a-row').forEach(tr => {{
    total++;
    const vOk = currentFilter === 'ALL' || tr.dataset.verdict === currentFilter;
    const qOk = !q || (tr.dataset.search || '').includes(q);
    const vis = vOk && qOk;
    tr.style.display = vis ? '' : 'none';
    if (vis) shown++;
  }});
  document.getElementById('visible-count').textContent = '显示 ' + shown + ' / ' + total + ' 条';
}}
function focusAssertion(aid) {{
  setFilter('ALL');
  document.getElementById('q').value = '';
  applyFilters();
  const row = document.getElementById('row-' + aid);
  if (!row) return;
  row.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
  row.classList.add('highlight');
  setTimeout(() => row.classList.remove('highlight'), 2200);
}}
function toggleLayer(name, on) {{
  document.querySelectorAll('.layer-' + name).forEach(el => {{
    el.style.display = on ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""
