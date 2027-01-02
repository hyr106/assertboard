"""零依赖单文件交互式 HTML 板级验收报告。

把断言引擎的验收结果、PCB 物理几何（.epcb2 板框/走线/弧线/过孔/焊盘/禁布区/器件位号）、
违反项双坐标系定位（原理图图页坐标 + PCB 毫米坐标）与分级修复提案渲染为一个可离线打开的
单文件交互式 HTML 仪表盘，无需任何外部 CDN 或第三方依赖。

支持：
- 按实际铜层逐层独立开关（Top / Bottom / Inner1..InnerN / 焊盘 / 过孔 / 禁布区 / 位号 / 缺陷钉 + 一键全选/重置）
- 网表搜索与交互式高亮（下拉选择、关键字过滤、点击断言表格网络标签联动高亮 PCB 对应走线/弧线/焊盘/过孔）
- 打印 / 导出 PDF 专用浅色排版（@media print + 顶部一键打印按钮）
"""

from __future__ import annotations

import glob
import html
import json
import ntpath
import os
from typing import Any

from .assertion import Report, Verdict
from .evidence.pcb import PcbBoard, load_pcb, mil_to_mm
from .reasons import REASON_LABELS
from .repair import build_proposals
from .severity import SEVERITY_LABELS

_LAYER_COLORS: dict[int, str] = {
    1: "#ef4444",   # TOP
    2: "#3b82f6",   # BOTTOM
    15: "#f59e0b",  # Inner1
    16: "#10b981",  # Inner2
    17: "#a855f7",  # Inner3
    18: "#ec4899",  # Inner4
    19: "#06b6d4",  # Inner5
    20: "#84cc16",  # Inner6
    21: "#f97316",  # Inner7
    22: "#14b8a6",  # Inner8
}


def _plain(value: object) -> str:
    """安全转普通字符串并剔除孤立代理字符，供属性编码与纯文本拼接使用。"""
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _esc(value: object, quote: bool = True) -> str:
    """安全 HTML 转义：接受非字符串与孤立代理字符输入，不抛 AttributeError/UnicodeEncodeError。"""
    return html.escape(_plain(value), quote=quote)


def _event_attr(handler: str, *args: object) -> str:
    """构造内联 onclick 属性：参数用 JSON 编码后再做 HTML 属性转义，避免引号/换行逃逸。"""
    encoded_args: list[str] = []
    for arg in args:
        value = arg if isinstance(arg, bool) else _plain(arg)
        encoded = json.dumps(value, ensure_ascii=False)
        for ch, repl in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
            encoded = encoded.replace(ch, repl)
        encoded_args.append(encoded)
    code = f"{_plain(handler)}({', '.join(encoded_args)})"
    return f'onclick="{_esc(code, quote=True)}"'


def _find_case_pcb(case_dir: str | None) -> PcbBoard | None:
    if not case_dir or not os.path.isdir(case_dir):
        return None
    pcbs = sorted(
        h for h in glob.glob(os.path.join(case_dir, "pcb", "*.epcb2")) if os.path.isfile(h)
    )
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


def _layer_label(board: PcbBoard, layer_id: int) -> str:
    if layer_id == 1:
        return "L1 Top"
    if layer_id == 2:
        return f"L{max(len(board.copper_layers), 2)} Bottom"
    name = (board.layer_names or {}).get(layer_id, "")
    if name:
        return str(name)
    if layer_id >= 15:
        return f"Inner{layer_id - 14}"
    return f"Layer {layer_id}"


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_plain(k)!r}")
        out[k] = v
    return out


def _load_case_snapshots(case_dir: str | None) -> dict[str, dict[str, Any]]:
    """只读加载案例快照，沿用引擎的校验与异常记录隔离规则。"""
    out: dict[str, dict[str, Any]] = {}
    if not case_dir or not os.path.isdir(case_dir):
        return out
    spice_path = os.path.join(case_dir, "spice-operating-point.json")
    if os.path.isfile(spice_path):
        from .evidence.spice import SpiceError, load_operating_point

        try:
            out["spice"] = load_operating_point(spice_path, include_source=True)
        except SpiceError:
            out["invalid_spice"] = {}
    datasheet_path = os.path.join(case_dir, "datasheet-snapshot.json")
    if os.path.isfile(datasheet_path):
        from .evidence.datasheet import DatasheetError, load_datasheet_snapshot

        try:
            out["datasheet"] = load_datasheet_snapshot(datasheet_path, isolate_bad_sources=True)
        except DatasheetError:
            out["invalid_datasheet"] = {}
    supply_path = os.path.join(case_dir, "supply-snapshot.json")
    if os.path.isfile(supply_path):
        from .evidence.supply import SnapshotError, load_supply_snapshot

        rejected: dict[str, str] = {}
        bad_prices: dict[str, str] = {}
        try:
            out["supply"] = load_supply_snapshot(supply_path, rejected=rejected, bad_prices=bad_prices)
        except SnapshotError:
            out["invalid_supply"] = {}
        else:
            out["rejected_parts"] = rejected
            out["bad_prices"] = bad_prices
            out["tier_details"] = {
                code: "；".join(
                    f"{tier['qty']} 件起 {tier['unit_price']}"
                    for tier in sorted(part["price_tiers"], key=lambda t: t["qty"])
                )
                for code, part in out["supply"]["parts"].items() if part.get("price_tiers")
            }
    return out


def _datasheet_field_html(key: str, field: Any) -> str:
    """展示求值单位，归档单位及原文留给读者展开复核。"""
    from .evidence.datasheet import default_unit_for_key, field_value_as

    if not isinstance(field, dict):
        field = {"value": field}
    raw_unit = _plain(field.get("unit")).strip()
    unit = default_unit_for_key(key) or raw_unit
    value, error = field_value_as(field, unit)
    label = f"{key}：不可换算" if error else f"{key}={value}{unit}"
    notes = []
    if error or raw_unit != unit:
        notes.append(f"归档值：{field.get('value')}{raw_unit or '（未标单位）'}")
    if error:
        notes.append(error)
    if field.get("line"):
        notes.append(f"原文：{field['line']}")
    if not notes:
        return f"<div>{_esc(label)}</div>"
    return (
        f'<details><summary>{_esc(label)}</summary>'
        f'<div class="sub">{_esc("；".join(notes))}</div></details>'
    )


def _render_snapshot_section(snapshots: dict[str, dict[str, Any]]) -> str:
    """渲染离线快照证据摘要卡片（供应 / 数据手册额定 / SPICE 工作点）。"""
    if not snapshots:
        return ""
    blocks: list[str] = []

    supply = snapshots.get("supply")
    if "invalid_supply" in snapshots:
        blocks.append(
            '<div class="snapshot-sub"><h3>LCSC 供应快照不可用</h3>'
            '<p class="sub">请核对 supply-snapshot.json 的文件格式、重复字段和立创编号后重新生成报告。</p></div>'
        )
    elif isinstance(supply, dict):
        from .evidence.supply import has_currency_conflict

        currency = (supply.get("currency") or "").strip().upper()
        parts = supply.get("parts") if isinstance(supply.get("parts"), dict) else {}
        rows = []
        for lcsc, info in sorted(parts.items()):
            if not isinstance(info, dict):
                continue
            stock = info.get("stock")
            stock_txt = f"{stock:,}" if isinstance(stock, int) and not isinstance(stock, bool) else _plain(stock or "—")
            price = info.get("unit_price")
            if _finite_num(price) and price >= 0:
                price_txt = f"{price}"
            else:
                price_txt = _format_price_tiers(info.get("price_tiers"))
            if lcsc.strip().upper() in snapshots.get("bad_prices", {}):
                price_txt = "报价格式无效"
            elif not currency:
                price_txt = "未声明币种"
            elif has_currency_conflict(info, currency, supply):
                price_txt = "币种冲突或无效"
            elif lcsc in snapshots.get("tier_details", {}):
                price_txt = snapshots["tier_details"][lcsc]
            rows.append(
                f"<tr><td><code>{_esc(lcsc)}</code></td>"
                f"<td>{_esc(info.get('mpn') or '—')}</td>"
                f"<td>{_esc(info.get('lifecycle') or '—')}</td>"
                f"<td>{_esc(stock_txt)}</td>"
                f"<td>{_esc(info.get('moq') or '—')}</td>"
                f"<td>{_esc(price_txt)}</td></tr>"
            )
        for lcsc in sorted(snapshots.get("rejected_parts", {})):
            rows.append(f'<tr><td><code>{_esc(lcsc)}</code></td><td colspan="5">供应记录不可用，请复核该编号。</td></tr>')
        meta_bits = [b for b in (_plain(supply.get("currency")), _plain(supply.get("captured_at"))) if b]
        meta_txt = " · ".join(meta_bits)
        table = (
            '<table class="mini-table"><thead><tr><th>立创编号</th><th>MPN</th><th>生命周期</th><th>库存</th><th>MOQ</th><th>单价 / 阶梯价</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
            if rows
            else '<p class="sub">未包含器件明细。</p>'
        )
        blocks.append(
            f'<div class="snapshot-sub"><h3>LCSC 供应快照（{len(rows)} 种）</h3>'
            f'<p class="sub">{_esc(meta_txt or "supply-snapshot.json")}</p>{table}</div>'
        )

    ds = snapshots.get("datasheet")
    if "invalid_datasheet" in snapshots:
        blocks.append(
            '<div class="snapshot-sub"><h3>数据手册额定快照不可用</h3>'
            '<p class="sub">请核对 datasheet-snapshot.json 的文件格式、重复字段和立创编号后重新生成报告。</p></div>'
        )
    elif isinstance(ds, dict):
        parts = ds.get("parts") if isinstance(ds.get("parts"), dict) else {}
        rows = []
        for lcsc, info in sorted(parts.items()):
            if not isinstance(info, dict):
                continue
            if info.get("source_error"):
                reason = "核对 PDF 文件名与 SHA256 摘要" if info.get("invalid_pdf") else "核对型号、封装与字段格式"
                rows.append(
                    f"<tr><td><code>{_esc(lcsc)}</code></td>"
                    f'<td colspan="4">手册记录不可用，请{reason}。</td></tr>'
                )
                continue
            fields = info.get("fields") if isinstance(info.get("fields"), dict) else {}
            values = "".join(_datasheet_field_html(k, v) for k, v in sorted(fields.items()))
            sha = _plain(info.get("pdf_sha256"))
            digest = (
                f'<details><summary><code>{_esc(sha[:12])}…</code></summary>'
                f'<code style="overflow-wrap:anywhere">{_esc(sha)}</code></details>'
                if sha else "—"
            )
            rows.append(
                f"<tr><td><code>{_esc(lcsc)}</code></td>"
                f"<td>{_esc(info.get('mpn') or '—')}</td>"
                f"<td>{_esc(info.get('package') or '—')}</td>"
                f"<td>{values or '—'}</td><td>{digest}</td></tr>"
            )
        table = (
            '<table class="mini-table"><thead><tr><th>立创编号</th><th>MPN</th><th>封装</th><th>额定值与热参数（展开复核）</th><th>PDF SHA256</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
            if rows
            else '<p class="sub">未包含器件明细。</p>'
        )
        blocks.append(
            f'<div class="snapshot-sub"><h3>数据手册额定快照（{len(rows)} 种）</h3>'
            f'<p class="sub">{_esc(_plain(ds.get("captured_at")) or "datasheet-snapshot.json")}</p>{table}</div>'
        )

    spice = snapshots.get("spice")
    if "invalid_spice" in snapshots:
        blocks.append(
            '<div class="snapshot-sub"><h3>SPICE 工作点快照不可用</h3>'
            '<p class="sub">请用 <code>assertboard spice spice-operating-point.json</code> '
            '核对文件格式、重复信号和测量值后重新生成报告。</p></div>'
        )
    elif isinstance(spice, dict):
        from .evidence.spice import signal_display_name

        source = _plain(spice.get("source")).strip()
        if ntpath.isabs(source) or ntpath.splitdrive(source)[0]:
            source = ntpath.basename(source)
        nodes = spice.get("nodes") if isinstance(spice.get("nodes"), dict) else {}
        currents = spice.get("currents") if isinstance(spice.get("currents"), dict) else {}
        node_chips = "".join(
            f'<span class="kv-chip" title="原始节点：{_esc(k)}">'
            f'<code>V({_esc(signal_display_name("node", k))})</code> = {_esc(v)} V</span>'
            for k, v in sorted(nodes.items())
        )
        curr_chips = "".join(
            f'<span class="kv-chip" title="原始支路：{_esc(k)}">'
            f'<code>I({_esc(signal_display_name("current", k))})</code> = {_esc(v)} A</span>'
            for k, v in sorted(currents.items())
        )
        body = (
            (f'<div class="chip-row"><span class="sub">节点电压：</span>{node_chips}</div>' if node_chips else "")
            + (f'<div class="chip-row"><span class="sub">支路电流：</span>{curr_chips}</div>' if curr_chips else "")
        ) or '<p class="sub">无节点或电流记录。</p>'
        blocks.append(
            '<div class="snapshot-sub"><h3>SPICE 工作点快照</h3>'
            f'<p class="sub">来源：{_esc(source or "spice-operating-point.json")}</p>{body}</div>'
        )

    if not blocks:
        return ""
    return (
        '\n  <section class="card snapshot-card">\n'
        '    <div class="card-head"><div><h2>离线快照证据摘要</h2>'
        '<p class="sub">本面板展示生成报告时案例目录中的默认快照。断言可指定其他文件或直接给出参数，复核时请查看各条断言的取值来源。</p></div></div>\n'
        f'    <div class="snapshot-grid">{"".join(blocks)}</div>\n'
        '  </section>\n'
    )


def _finite_num(x: object) -> bool:
    import math as _math

    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return False
    try:
        return _math.isfinite(x)
    except OverflowError:
        return False


def _finite_xy(x: object, y: object) -> bool:
    return _finite_num(x) and _finite_num(y)


def _format_price_tiers(raw_tiers: object) -> str:
    """在缺基础单价时安全提取最低 qty 阶梯价摘要（纯标准库，不依赖 supply 模块）。"""
    if not isinstance(raw_tiers, list) or not raw_tiers:
        return "—"
    valid: list[tuple[int, float | int]] = []
    for t in raw_tiers:
        if not isinstance(t, dict):
            continue
        qty = t.get("qty")
        uprice = t.get("unit_price")
        if (
            not isinstance(qty, bool)
            and isinstance(qty, int)
            and qty >= 1
            and _finite_num(uprice)
            and uprice >= 0
        ):
            valid.append((qty, uprice))
    if not valid:
        return "—"
    valid.sort(key=lambda item: item[0])
    return f"{valid[0][1]}（{len(valid)} 档阶梯）"


def _render_pcb_svg(
    board: PcbBoard | None,
    report: Report,
) -> tuple[str, dict[str, Any]]:
    """根据 .epcb2 真实坐标生成 2D 交互式 SVG 视图与元信息（含逐铜层分组与网表高亮索引）。"""
    if board is None:
        return "", {"available": False}

    raw_bbox = board.bbox_mil
    bbox: tuple[float, float, float, float] | None = None
    if (
        raw_bbox is not None
        and len(raw_bbox) == 4
        and all(_finite_num(v) for v in raw_bbox)
        and raw_bbox[2] >= raw_bbox[0]
        and raw_bbox[3] >= raw_bbox[1]
    ):
        bbox = raw_bbox
    if bbox is None:
        xs: list[float] = []
        ys: list[float] = []
        for c in board.components.values():
            if _finite_xy(c.x_mil, c.y_mil):
                xs.append(c.x_mil)
                ys.append(c.y_mil)
        for p in board.pads:
            if _finite_xy(p.x_mil, p.y_mil):
                xs.append(p.x_mil)
                ys.append(p.y_mil)
        for t in board.tracks:
            if _finite_xy(t.x1, t.y1) and _finite_xy(t.x2, t.y2):
                xs.extend((t.x1, t.x2))
                ys.extend((t.y1, t.y2))
        if not xs or not ys:
            return "", {"available": False}
        bbox = (min(xs), min(ys), max(xs), max(ys))

    min_x_mm = mil_to_mm(bbox[0])
    min_y_mm = mil_to_mm(bbox[1])
    max_x_mm = mil_to_mm(bbox[2])
    max_y_mm = mil_to_mm(bbox[3])
    if not (
        _finite_num(min_x_mm)
        and _finite_num(min_y_mm)
        and _finite_num(max_x_mm)
        and _finite_num(max_y_mm)
    ):
        return "", {"available": False}
    try:
        w_mm = max(max_x_mm - min_x_mm, 1.0)
        h_mm = max(max_y_mm - min_y_mm, 1.0)
        pad_mm = max(w_mm, h_mm) * 0.08 + 1.5
        vb_w = w_mm + 2 * pad_mm
        vb_h = h_mm + 2 * pad_mm
    except OverflowError:
        return "", {"available": False}
    if not (_finite_num(w_mm) and _finite_num(h_mm) and _finite_num(pad_mm) and _finite_num(vb_w) and _finite_num(vb_h)):
        return "", {"available": False}
    if vb_w <= 0 or vb_h <= 0:
        return "", {"available": False}

    def sx(x_mm: float) -> float:
        return x_mm - min_x_mm + pad_mm

    def sy(y_mm: float) -> float:
        return max_y_mm - y_mm + pad_mm

    def _svg_pts(seq: Any, min_len: int = 2) -> list[tuple[float, float]] | None:
        if not isinstance(seq, (tuple, list)) or len(seq) < min_len:
            return None
        out: list[tuple[float, float]] = []
        for pt in seq:
            if not isinstance(pt, (tuple, list)) or len(pt) < 2 or not _finite_xy(pt[0], pt[1]):
                return None
            try:
                px = sx(mil_to_mm(pt[0]))
                py = sy(mil_to_mm(pt[1]))
            except (TypeError, ValueError, OverflowError):
                return None
            if not _finite_xy(px, py):
                return None
            out.append((px, py))
        return out

    stroke_scale = max(w_mm, h_mm) / 140.0

    # 统计实际存在的铜层与网络集合
    nets_set: set[str] = set()
    by_layer: dict[int, list[str]] = {}
    for t in board.tracks:
        if type(t.layer_id) is not int or t.layer_id <= 0:
            continue
        if not (_finite_xy(t.x1, t.y1) and _finite_xy(t.x2, t.y2)):
            continue
        x1_s, y1_s = sx(mil_to_mm(t.x1)), sy(mil_to_mm(t.y1))
        x2_s, y2_s = sx(mil_to_mm(t.x2)), sy(mil_to_mm(t.y2))
        if not (_finite_xy(x1_s, y1_s) and _finite_xy(x2_s, y2_s)):
            continue
        col = _layer_color(t.layer_id)
        raw_w = mil_to_mm(t.width_mil) if (_finite_num(t.width_mil) and t.width_mil > 0) else 0.12
        w = max(raw_w, 0.12) if _finite_num(raw_w) else 0.12
        net_name = (t.net or "").strip()
        if net_name:
            nets_set.add(net_name)
        net_attr = f' data-net="{_esc(net_name)}"' if net_name else ""
        title = f"<title>Track net={_esc(net_name or '(无网络)')} L={t.layer_id} W={w:.2f}mm</title>"
        by_layer.setdefault(t.layer_id, []).append(
            f'<line class="net-geom"{net_attr} x1="{x1_s:.3f}" y1="{y1_s:.3f}" '
            f'x2="{x2_s:.3f}" y2="{y2_s:.3f}" '
            f'stroke="{col}" stroke-width="{w:.3f}" stroke-linecap="round" opacity="0.76">{title}</line>'
        )
    for arc in board.arcs:
        if type(arc.layer_id) is not int or arc.layer_id <= 0:
            continue
        if not (_finite_xy(arc.x1, arc.y1) and _finite_xy(arc.x2, arc.y2)):
            continue
        x1_s, y1_s = sx(mil_to_mm(arc.x1)), sy(mil_to_mm(arc.y1))
        x2_s, y2_s = sx(mil_to_mm(arc.x2)), sy(mil_to_mm(arc.y2))
        if not (_finite_xy(x1_s, y1_s) and _finite_xy(x2_s, y2_s)):
            continue
        col = _layer_color(arc.layer_id)
        raw_w = mil_to_mm(arc.width_mil) if (_finite_num(arc.width_mil) and arc.width_mil > 0) else 0.12
        w = max(raw_w, 0.12) if _finite_num(raw_w) else 0.12
        net_name = (arc.net or "").strip()
        if net_name:
            nets_set.add(net_name)
        net_attr = f' data-net="{_esc(net_name)}"' if net_name else ""
        title = f"<title>Arc net={_esc(net_name or '(无网络)')} L={arc.layer_id} W={w:.2f}mm</title>"
        by_layer.setdefault(arc.layer_id, []).append(
            f'<line class="net-geom"{net_attr} x1="{x1_s:.3f}" y1="{y1_s:.3f}" '
            f'x2="{x2_s:.3f}" y2="{y2_s:.3f}" '
            f'stroke="{col}" stroke-width="{w:.3f}" stroke-linecap="round" stroke-dasharray="0.6 0.25" opacity="0.86">{title}</line>'
        )

    # 收集铜层清单（按物理叠层顺序：Top=1 -> Inner15.. -> Bottom=2；严格排除 bool/非正/非整数）
    copper_layer_ids: list[int] = sorted(
        {
            lid
            for lid in (board.copper_layer_ids or set())
            if isinstance(lid, int) and not isinstance(lid, bool) and lid > 0
        }
        | set(by_layer.keys())
    )

    def _layer_sort_key(lid: int) -> tuple[int, int]:
        if lid == 1:
            return (0, 0)
        if lid == 2:
            return (2, 0)
        return (1, lid)

    copper_layer_ids.sort(key=_layer_sort_key)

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
    parts.append(f'<rect class="pcb-canvas-bg" x="0" y="0" width="{vb_w:.3f}" height="{vb_h:.3f}" fill="url(#pcb-grid)"/>')

    # 板框多边形
    outline_svg = _svg_pts(board.outline_points, min_len=3)
    if outline_svg is not None:
        pts = " ".join(f"{px:.3f},{py:.3f}" for px, py in outline_svg)
        parts.append(
            f'<polygon class="pcb-outline" points="{pts}" fill="rgba(15, 23, 42, 0.85)" '
            f'stroke="#38bdf8" stroke-width="{max(0.22, stroke_scale * 0.45):.3f}"/>'
        )
    else:
        parts.append(
            f'<rect class="pcb-outline" x="{sx(min_x_mm):.3f}" y="{sy(max_y_mm):.3f}" width="{w_mm:.3f}" height="{h_mm:.3f}" '
            f'fill="rgba(15, 23, 42, 0.85)" stroke="#38bdf8" stroke-width="{max(0.22, stroke_scale * 0.45):.3f}"/>'
        )

    # 禁布区 Keepout
    if board.keepouts:
        parts.append('<g class="layer-keepout">')
        for ko in board.keepouts:
            for poly in ko.polygons:
                poly_svg = _svg_pts(poly, min_len=3)
                if poly_svg is not None:
                    pts = " ".join(f"{px:.3f},{py:.3f}" for px, py in poly_svg)
                    parts.append(
                        f'<polygon points="{pts}" fill="rgba(245,158,11,0.14)" '
                        f'stroke="#f59e0b" stroke-dasharray="0.8 0.5" stroke-width="{max(0.16, stroke_scale * 0.3):.3f}">'
                        f"<title>Keepout ({_esc(ko.name or ko.record_id or 'zone')})</title></polygon>"
                    )
        parts.append("</g>")

    # 覆铜轮廓 Pour（半透明叠加，支持网表高亮）
    pours_drawn = 0
    if board.pours:
        pour_items: list[str] = []
        for pour in board.pours:
            col = _layer_color(pour.layer_id)
            net_name = (pour.net or "").strip()
            if net_name:
                nets_set.add(net_name)
            net_attr = f' data-net="{_esc(net_name)}"' if net_name else ""
            for poly in pour.polygons:
                poly_svg = _svg_pts(poly, min_len=3)
                if poly_svg is None:
                    continue
                pts = " ".join(f"{px:.3f},{py:.3f}" for px, py in poly_svg)
                pour_items.append(
                    f'<polygon class="net-geom"{net_attr} points="{pts}" fill="{col}" fill-opacity="0.16" '
                    f'stroke="{col}" stroke-opacity="0.55" stroke-width="{max(0.12, stroke_scale * 0.22):.3f}">'
                    f"<title>Pour net={_esc(net_name or '(无网络)')} L={pour.layer_id}</title></polygon>"
                )
                pours_drawn += 1
        if pour_items:
            parts.append('<g class="layer-pours">' + "".join(pour_items) + "</g>")

    # 走线按具体铜层分组渲染（先内层，再底层，最后顶层），同时保留兼容分组类 layer-inner/layer-bottom/layer-top
    draw_order = [lid for lid in copper_layer_ids if lid not in (1, 2)] + [lid for lid in (2, 1) if lid in copper_layer_ids]
    for lid in draw_order:
        items = by_layer.get(lid)
        if not items:
            continue
        grp = _layer_group(lid)
        parts.append(f'<g class="layer-{grp} layer-id-{lid}" data-layer-id="{lid}">' + "".join(items) + "</g>")

    # 焊盘
    parts.append('<g class="layer-pads">')
    for p in board.pads:
        if not _finite_xy(p.x_mil, p.y_mil):
            continue
        cx = sx(mil_to_mm(p.x_mil))
        cy = sy(mil_to_mm(p.y_mil))
        raw_pw = mil_to_mm(p.width_mil) if (_finite_num(p.width_mil) and p.width_mil > 0) else 0.25
        raw_ph = mil_to_mm(p.height_mil) if (_finite_num(p.height_mil) and p.height_mil > 0) else 0.25
        pw = max(raw_pw, 0.25) if _finite_num(raw_pw) else 0.25
        ph = max(raw_ph, 0.25) if _finite_num(raw_ph) else 0.25
        col = "#94a3b8" if p.layer_id == 12 else _layer_color(p.layer_id)
        net_name = (p.net or "").strip()
        if net_name:
            nets_set.add(net_name)
        net_attr = f' data-net="{_esc(net_name)}"' if net_name else ""
        parts.append(
            f'<rect class="net-geom"{net_attr} x="{cx - pw / 2:.3f}" y="{cy - ph / 2:.3f}" width="{pw:.3f}" height="{ph:.3f}" '
            f'rx="{min(pw, ph) * 0.2:.3f}" fill="{col}" opacity="0.88">'
            f"<title>{_esc(p.designator)}.{_esc(p.pin)} ({_esc(net_name)})</title></rect>"
        )
    parts.append("</g>")

    # 过孔
    if board.vias:
        parts.append('<g class="layer-vias">')
        for v in board.vias:
            if not _finite_xy(v.x_mil, v.y_mil):
                continue
            cx = sx(mil_to_mm(v.x_mil))
            cy = sy(mil_to_mm(v.y_mil))
            diam_mm = mil_to_mm(v.diameter_mil) if (_finite_num(v.diameter_mil) and v.diameter_mil > 0) else 0.4
            hole_mm = mil_to_mm(v.hole_mil) if (_finite_num(v.hole_mil) and v.hole_mil > 0) else 0.16
            r_out = max(diam_mm / 2.0, 0.2) if _finite_num(diam_mm) else 0.2
            r_in = max(hole_mm / 2.0, 0.08) if _finite_num(hole_mm) else 0.08
            net_name = (v.net or "").strip()
            if net_name:
                nets_set.add(net_name)
            net_attr = f' data-net="{_esc(net_name)}"' if net_name else ""
            parts.append(
                f'<g class="via-item net-geom"{net_attr}>'
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_out:.3f}" fill="#cbd5e1" opacity="0.9"/>'
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_in:.3f}" fill="#0f172a">'
                f"<title>VIA net={_esc(net_name)} ({hole_mm:.2f}/{diam_mm:.2f}mm)</title></circle>"
                f"</g>"
            )
        parts.append("</g>")

    # 丝印图元（非位号文字与线/多段线，默认半透明叠加）
    silk_drawn = 0
    if board.silk_marks:
        silk_items: list[str] = []
        silk_fs = max(0.75, min(1.6, max(w_mm, h_mm) / 52.0))
        for sm in board.silk_marks:
            if sm.is_designator:
                continue
            pts_seq = sm.points or ()
            if sm.kind in ("poly", "line", "arc") and len(pts_seq) >= 2:
                pts_svg = _svg_pts(pts_seq, min_len=2)
                if pts_svg is not None:
                    pts_s = " ".join(f"{px:.3f},{py:.3f}" for px, py in pts_svg)
                    sw = max(0.10, mil_to_mm(sm.width_mil) if (sm.width_mil and _finite_xy(sm.width_mil, 0.0) and sm.width_mil > 0) else 0.14)
                    silk_items.append(
                        f'<polyline points="{pts_s}" fill="none" stroke="#e2e8f0" '
                        f'stroke-width="{sw:.3f}" opacity="0.52">'
                        f"<title>Silk {_esc(sm.kind)} L={sm.layer_id}</title></polyline>"
                    )
                    silk_drawn += 1
            elif sm.kind == "string" and sm.text and _finite_xy(sm.x_mil, sm.y_mil):
                cx = sx(mil_to_mm(sm.x_mil))
                cy = sy(mil_to_mm(sm.y_mil))
                silk_items.append(
                    f'<text x="{cx:.3f}" y="{cy:.3f}" text-anchor="middle" dominant-baseline="central" '
                    f'font-size="{silk_fs:.2f}" font-family="ui-monospace,Consolas,monospace" '
                    f'fill="#fde68a" opacity="0.72">{_esc(sm.text)}'
                    f"<title>Silk text={_esc(sm.text)} L={sm.layer_id}</title></text>"
                )
                silk_drawn += 1
        if silk_items:
            parts.append('<g class="layer-silk">' + "".join(silk_items) + "</g>")

    # 器件位号
    font_size = max(0.95, min(2.2, max(w_mm, h_mm) / 38.0))
    parts.append('<g class="layer-labels">')
    for des, comp in sorted(board.components.items()):
        if not _finite_xy(comp.x_mm, comp.y_mm):
            continue
        cx = sx(comp.x_mm)
        cy = sy(comp.y_mm)
        parts.append(
            f'<text x="{cx:.3f}" y="{cy:.3f}" text-anchor="middle" dominant-baseline="central" '
            f'font-size="{font_size:.2f}" font-family="ui-monospace,Consolas,monospace" '
            f'fill="#e2e8f0" opacity="0.88">{_esc(des)}</text>'
        )
    parts.append("</g>")

    # 违反项红色定位钉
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
                if isinstance(v.pcb_x_mm, bool) or isinstance(v.pcb_y_mm, bool):
                    x_mm = y_mm = None
                else:
                    try:
                        x_mm = float(v.pcb_x_mm)
                        y_mm = float(v.pcb_y_mm)
                    except (TypeError, ValueError, OverflowError):
                        x_mm = y_mm = None
            if x_mm is None and v.designator and v.designator in board.components:
                c = board.components[v.designator]
                x_mm, y_mm = c.x_mm, c.y_mm
            if x_mm is None or y_mm is None or not _finite_xy(x_mm, y_mm):
                continue
            cx = sx(x_mm)
            cy = sy(y_mm)
            if not _finite_xy(cx, cy):
                continue
            key = (r.assertion_id, f"{x_mm:.2f}", f"{y_mm:.2f}")
            if key in seen_pin_keys:
                continue
            seen_pin_keys.add(key)
            pins_drawn += 1
            label = f"{r.assertion_id} {v.designator or v.net or ''}".strip()
            parts.append(
                f'<g class="defect-pin" data-aid="{_esc(r.assertion_id)}" '
                f'{_event_attr("focusAssertion", r.assertion_id)}>'
                f'<circle class="pin-pulse" cx="{cx:.3f}" cy="{cy:.3f}" r="{pin_r * 1.9:.3f}" '
                f'fill="rgba(244,63,94,0.22)" stroke="#fb7185" stroke-width="{max(0.16, stroke_scale * 0.35):.3f}"/>'
                f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{pin_r * 0.72:.3f}" fill="#f43f5e" '
                f'stroke="#fff" stroke-width="{max(0.12, stroke_scale * 0.22):.3f}"/>'
                f"<title>{_esc(label)}: {_esc(v.describe())}</title>"
                f"</g>"
            )
    parts.append("</g>")
    parts.append("</svg>")

    layer_entries = [
        {
            "id": lid,
            "label": _layer_label(board, lid),
            "color": _layer_color(lid),
            "has_geom": bool(by_layer.get(lid)),
        }
        for lid in copper_layer_ids
    ]

    meta = {
        "available": True,
        "width_mm": round(board.width_mm or w_mm, 2),
        "height_mm": round(board.height_mm or h_mm, 2),
        "copper_layers": len(board.copper_layers),
        "components": len(board.components),
        "tracks": len(board.tracks),
        "arcs": len(board.arcs),
        "vias": len(board.vias),
        "pours": pours_drawn,
        "silk_marks": silk_drawn,
        "defect_pins": pins_drawn,
        "layer_entries": layer_entries,
        "nets": sorted(nets_set),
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
    rel = report.release
    dec = report.decidability
    board = pcb if pcb is not None else _find_case_pcb(case_dir)
    svg_html, board_meta = _render_pcb_svg(board, report)
    snapshot_section = _render_snapshot_section(_load_case_snapshots(case_dir))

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
                    coords.append(f'<span class="tag tag-sch">{_esc(c_txt)}</span>')
                if v.pcb_x_mm or v.pcb_y_mm:
                    coords.append(
                        f'<span class="tag tag-pcb">PCB({_esc(v.pcb_x_mm)},{_esc(v.pcb_y_mm)})mm</span>'
                    )
                if v.designator:
                    d_txt = v.designator + (f".{v.pin}" if v.pin else "")
                    coords.append(f'<span class="tag tag-des">{_esc(d_txt)}</span>')
                if v.net:
                    net_esc = _esc(v.net)
                    coords.append(
                        f'<span class="tag tag-net clickable-net" title="点击在 PCB 视图中高亮该网络" '
                        f'{_event_attr("highlightNet", v.net, True)}>net={net_esc}</span>'
                    )
                exp_act = ""
                if v.expected or v.actual:
                    exp_act = (
                        f'<div class="kv">期望 <code>{_esc(v.expected)}</code> '
                        f'· 实际 <code>{_esc(v.actual)}</code></div>'
                    )
                det = f'<div class="det">{_esc(v.detail)}</div>' if v.detail else ""
                v_items.append(f'<div class="viol-item"><div>{"".join(coords)}</div>{exp_act}{det}</div>')
            viol_html = '<div class="viol-list">' + "".join(v_items) + "</div>"

        note_html = f'<div class="note">{_esc(r.note)}</div>' if r.note else ""
        reason_html = ""
        if r.reason_code:
            reason_html += (
                f'<div class="reason-tag"><span class="code">{_esc(r.reason_code)}</span>'
                f'{_esc(REASON_LABELS.get(r.reason_code, r.reason_code))}</div>'
            )
        if r.remediation:
            reason_html += f'<div class="remediation">补齐建议：{_esc(r.remediation)}</div>'
        ev_html = f'<div class="ev">{_esc(r.evidence)}</div>' if r.evidence else ""
        sev_label = SEVERITY_LABELS.get(r.severity, r.severity)
        search_blob = _esc(
            f"{r.assertion_id} {r.kind} {r.description} {r.evidence} {r.note} {r.severity} "
            f"{r.reason_code} {r.remediation} "
            + " ".join(v.describe() for v in r.violations)
        ).lower()

        rows_html.append(
            f'<tr id="row-{_esc(r.assertion_id)}" class="a-row" data-id="{_esc(r.assertion_id)}" data-kind="{_esc(r.kind)}" data-desc="{_esc(r.description)}" data-verdict="{v_str}" data-severity="{_esc(r.severity)}" data-reason="{_esc(r.reason_code)}" data-search="{search_blob}">'
            f'<td class="col-id"><strong>{_esc(r.assertion_id)}</strong><div class="kind">{_esc(r.kind)}</div></td>'
            f'<td class="col-v"><span class="badge {badge_cls}">{v_str}</span>'
            f'<span class="sev sev-{_esc(r.severity)}">{_esc(sev_label)}</span></td>'
            f'<td class="col-desc"><div class="desc">{_esc(r.description)}</div>{viol_html}{ev_html}{note_html}{reason_html}</td>'
            f"</tr>"
        )

    prop_cards: list[str] = []
    level_zh = {
        "mechanical": ("机械属性修改（写回前须人工确认）", "lvl-mech"),
        "needs_decision": ("需工程决策", "lvl-dec"),
        "needs_design": ("需重新设计 / 布线", "lvl-des"),
    }
    for p in proposals:
        if not isinstance(p, dict):
            continue
        lvl = _plain(p.get("level") or "needs_design")
        lvl_text, lvl_cls = level_zh.get(lvl, (lvl, "lvl-des"))
        effects = p.get("side_effects") or []
        if isinstance(effects, str):
            effects = [effects]
        elif not isinstance(effects, (list, tuple)):
            effects = []
        eff_html = ""
        if effects:
            eff_html = (
                '<ul class="eff-list">'
                + "".join(f"<li>{_esc(e)}</li>" for e in effects)
                + "</ul>"
            )
        aid = _esc(p.get("assertion_id") or "")
        summary_txt = _plain(p.get("action") or p.get("summary") or "")
        reason_txt = _plain(p.get("reason") or "")
        reason_div = f'<div class="det">{_esc(reason_txt)}</div>' if reason_txt and reason_txt != summary_txt else ""
        prop_cards.append(
            f'<div class="prop-card" {_event_attr("focusAssertion", p.get("assertion_id") or "")}>'
            f'<div class="prop-head"><strong>{aid}</strong>'
            f'<span class="lvl {lvl_cls}">{_esc(lvl_text)}</span></div>'
            f'<div class="prop-summary">{_esc(summary_txt or reason_txt)}</div>'
            f"{reason_div}"
            f"{eff_html}"
            f"</div>"
        )

    pcb_section = ""
    if board_meta.get("available") is True:
        layer_checks: list[str] = []
        for le in board_meta.get("layer_entries") or []:
            if not isinstance(le, dict):
                continue
            lid = _esc(le.get("id"))
            lbl = _esc(le.get("label"))
            col = _esc(le.get("color"))
            layer_checks.append(
                f'<label class="layer-chip">'
                f'<input type="checkbox" class="layer-cb" data-layer-id="{lid}" checked '
                f'onchange="toggleCopperLayer({lid}, this.checked)">'
                f'<span class="swatch" style="background:{col}"></span>{lbl}</label>'
            )
        layer_checks.extend(
            [
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="pads" checked onchange="toggleLayer(\'pads\', this.checked)">焊盘</label>',
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="vias" checked onchange="toggleLayer(\'vias\', this.checked)">过孔</label>',
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="keepout" checked onchange="toggleLayer(\'keepout\', this.checked)">禁布区</label>',
            ]
        )
        if board_meta.get("pours"):
            layer_checks.append(
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="pours" checked onchange="toggleLayer(\'pours\', this.checked)">覆铜</label>'
            )
        if board_meta.get("silk_marks"):
            layer_checks.append(
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="silk" checked onchange="toggleLayer(\'silk\', this.checked)">丝印</label>'
            )
        layer_checks.extend(
            [
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="labels" checked onchange="toggleLayer(\'labels\', this.checked)">位号</label>',
                '<label class="layer-chip"><input type="checkbox" class="layer-cb" data-layer-grp="defects" checked onchange="toggleLayer(\'defects\', this.checked)">缺陷钉</label>',
            ]
        )
        net_options = "".join(
            f'<option value="{_esc(n)}">{_esc(n)}</option>'
            for n in (board_meta.get("nets") or [])
        )
        pcb_section = f"""
        <section class="card pcb-card" id="pcb-section">
          <div class="card-head">
            <div>
              <h2>PCB 2D 几何与缺陷定位视图</h2>
              <p class="sub">{board_meta['width_mm']}×{board_meta['height_mm']} mm · {board_meta['copper_layers']} 铜层 · {board_meta['components']} 器件 · {board_meta['tracks']} 走线 / {board_meta['arcs']} 圆弧 · {board_meta['vias']} 过孔 · {len(board_meta.get('nets') or [])} 网络 · <strong class="txt-fail">{board_meta['defect_pins']} 处缺陷坐标钉</strong></p>
            </div>
            <div class="layer-actions no-print">
              <button class="btn-sm" type="button" onclick="zoomPcb(-0.25)" title="缩小">−</button>
              <span id="pcb-zoom-val" class="sub">100%</span>
              <button class="btn-sm" type="button" onclick="zoomPcb(0.25)" title="放大">+</button>
              <button class="btn-sm" type="button" onclick="resetPcbZoom()">重置缩放</button>
              <button class="btn-sm" type="button" onclick="setAllLayers(true)">全部显示</button>
              <button class="btn-sm" type="button" onclick="resetPcbView()">重置视图</button>
            </div>
          </div>
          <div class="pcb-controls no-print">
            <div class="layer-toggles">
              {"".join(layer_checks)}
            </div>
            <div class="net-bar">
              <label for="net-select" class="net-label">网表高亮：</label>
              <input id="net-search" class="net-input" type="search" placeholder="输入网络名快速检索…" oninput="filterNetOptions()">
              <select id="net-select" class="net-select" onchange="highlightNet(this.value, false)">
                <option value="">-- 选择网络高亮 ({len(board_meta.get('nets') or [])}) --</option>
                {net_options}
              </select>
              <button class="btn-sm" type="button" onclick="highlightNet('', false)">清除高亮</button>
              <span id="net-status" class="sub"></span>
            </div>
          </div>
          <div class="svg-wrap">{svg_html}</div>
          <p class="hint no-print">点击图上红色脉动圆点可定位对应违反项；点击下方表格中任意紫色网络标签，或使用上方网表搜索栏，可高亮该网络全部走线/弧线/焊盘/过孔。</p>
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

    case_esc = _esc(report.case)
    case_js = json.dumps(_plain(report.case), ensure_ascii=False).replace("</", "<\\/")
    gen_esc = _esc(report.generated_at)

    verdict_cls = {"NO_GO": "verdict-nogo", "CONDITIONAL": "verdict-cond", "PASS": "verdict-pass"}.get(
        rel["decision"], "verdict-cond"
    )
    ids_bits: list[str] = []
    if rel["blocking_ids"]:
        links = " ".join(
            f'<a class="tag tag-des" href="javascript:void(0)" {_event_attr("focusAssertion", aid)}>{_esc(aid)}</a>'
            for aid in rel["blocking_ids"][:12]
        )
        more = f" …等 {len(rel['blocking_ids'])} 项" if len(rel["blocking_ids"]) > 12 else ""
        ids_bits.append(f'<div class="verdict-ids">阻断项：{links}{more}</div>')
    if rel["conditional_ids"]:
        ids_bits.append(
            f'<div class="verdict-ids">待确认/改进项：{_esc(", ".join(rel["conditional_ids"][:12]))}'
            + (f" …共 {len(rel['conditional_ids'])} 项" if len(rel["conditional_ids"]) > 12 else "")
            + "</div>"
        )
    prov_html = ""
    if isinstance(report.runtime_provenance, dict) and report.runtime_provenance:
        rp = report.runtime_provenance
        rp_bits = []
        if rp.get("mode"):
            rp_bits.append(f"模式={_plain(rp.get('mode'))}")
        if rp.get("cli_version"):
            rp_bits.append(f"CLI={_plain(rp.get('cli_version'))}")
        if rp.get("collected_at"):
            rp_bits.append(f"采集={_plain(rp.get('collected_at'))}")
        msha = _plain(rp.get("project_manifest_sha256") or rp.get("manifest_sha256") or "")
        if msha:
            rp_bits.append(f"工程SHA={msha[:12]}")
        if rp_bits:
            prov_html = f'<div class="verdict-meta">运行时取证来源：{_esc(" · ".join(rp_bits))}</div>'
    reason_breakdown = "、".join(f"{k}×{v}" for k, v in dec["unverifiable_by_reason"].items())
    verdict_section = f"""
  <section class="card verdict-card {verdict_cls}">
    <div class="card-head">
      <div>
        <span class="verdict-badge">投板结论：{_esc(rel['label'])}（{_esc(rel['decision'])}）</span>
        <span class="sub">{_esc(rel['reason'])}</span>
      </div>
      <span class="sub">可判定率 {dec['decidable']}/{dec['total']}（{dec['decidable_rate'] * 100:.1f}%）</span>
    </div>
    {''.join(ids_bits)}
    <div class="verdict-meta">风险分级：阻断 FAIL/ERROR {rel['severity_counts']['blocker']['FAIL'] + rel['severity_counts']['blocker']['ERROR']} ·
      重大 FAIL/ERROR {rel['severity_counts']['major']['FAIL'] + rel['severity_counts']['major']['ERROR']} ·
      一般 FAIL/ERROR {rel['severity_counts']['minor']['FAIL'] + rel['severity_counts']['minor']['ERROR']} ·
      UNVERIFIABLE {dec['unverifiable']}{('（' + _esc(reason_breakdown) + '）') if reason_breakdown else ''}</div>
    {prov_html}
  </section>
"""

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
.header-right {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
h1 {{ margin: 0; font-size: 24px; letter-spacing: 0.2px; }}
.sub {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
.gate {{
  padding: 8px 16px; border-radius: 999px; font-weight: 700; font-size: 14px;
}}
.gate-pass {{ background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }}
.gate-fail {{ background: rgba(244,63,94,0.16); color: #fb7185; border: 1px solid rgba(244,63,94,0.45); }}
.gate-warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; border: 1px solid rgba(245,158,11,0.45); }}
.btn-print {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 999px; padding: 8px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
}}
.btn-print:hover {{ border-color: var(--accent); color: var(--accent); }}
.btn-sm {{
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 7px; padding: 4px 10px; font-size: 12px; cursor: pointer;
}}
.btn-sm:hover {{ border-color: var(--accent); color: var(--accent); }}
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
.verdict-card {{ border-left: 4px solid var(--accent); }}
.verdict-nogo {{ border-left-color: var(--fail); }}
.verdict-cond {{ border-left-color: var(--warn); }}
.verdict-pass {{ border-left-color: var(--pass); }}
.verdict-badge {{ display: inline-block; padding: 5px 14px; border-radius: 999px; font-weight: 800; font-size: 16px; margin-right: 10px; }}
.verdict-nogo .verdict-badge {{ background: rgba(244,63,94,0.16); color: #fb7185; }}
.verdict-cond .verdict-badge {{ background: rgba(245,158,11,0.16); color: #fbbf24; }}
.verdict-pass .verdict-badge {{ background: rgba(16,185,129,0.16); color: #34d399; }}
.verdict-meta {{ color: var(--muted); font-size: 13px; margin-top: 8px; }}
.verdict-ids {{ margin-top: 8px; font-size: 12px; color: var(--text); }}
.sev {{ display: inline-block; margin-left: 6px; padding: 1px 7px; border-radius: 6px; font-size: 11px; border: 1px solid var(--border); color: var(--muted); }}
.sev-blocker {{ color: #fb7185; border-color: rgba(244,63,94,0.45); }}
.sev-major {{ color: #fbbf24; border-color: rgba(245,158,11,0.45); }}
.sev-minor {{ color: #93c5fd; }}
.reason-tag {{ margin-top: 6px; font-size: 12px; color: #fbbf24; }}
.reason-tag .code {{ display: inline-block; margin-right: 6px; padding: 1px 6px; border-radius: 5px; background: rgba(245,158,11,0.14); font-family: ui-monospace, monospace; }}
.remediation {{ margin-top: 4px; font-size: 12px; color: var(--muted); }}
.card {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 18px 20px; margin-bottom: 20px;
}}
.card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; }}
.card h2 {{ margin: 0; font-size: 17px; }}
.pcb-controls {{ display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; }}
.layer-toggles {{ display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; color: var(--text); }}
.layer-chip {{
  cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
  background: var(--card2); border: 1px solid var(--border); border-radius: 999px;
  padding: 3px 10px; user-select: none;
}}
.layer-chip:hover {{ border-color: var(--accent); }}
.swatch {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; }}
.net-bar {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
.net-label {{ font-size: 12px; color: var(--muted); font-weight: 600; }}
.net-input, .net-select {{
  background: #0f172a; color: var(--text); border: 1px solid var(--border);
  border-radius: 7px; padding: 5px 10px; font-size: 12px;
}}
.net-input {{ width: 190px; }}
.net-select {{ min-width: 185px; max-width: 260px; }}
.svg-wrap {{
  background: #060b16; border: 1px solid var(--border); border-radius: 10px;
  padding: 10px; overflow: auto; max-height: 540px; text-align: center;
}}
#pcb-svg {{ width: 100%; max-height: 500px; height: auto; }}
#pcb-svg.net-filter-active .net-geom {{ opacity: 0.12 !important; transition: opacity .15s; }}
#pcb-svg.net-filter-active .net-geom.net-hi {{
  opacity: 1 !important;
  filter: drop-shadow(0 0 0.45px #38bdf8) drop-shadow(0 0 0.85px #fde047);
}}
#pcb-svg.net-filter-active line.net-geom.net-hi {{ stroke: #fde047 !important; }}
#pcb-svg.net-filter-active rect.net-geom.net-hi {{ stroke: #fde047; stroke-width: 0.25; }}
#pcb-svg.net-filter-active g.via-item.net-hi circle:first-child {{ fill: #fde047 !important; }}
#pcb-svg.net-filter-active polygon.net-geom.net-hi {{ stroke: #fde047 !important; stroke-opacity: 1 !important; fill-opacity: 0.34 !important; }}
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
.clickable-net {{ cursor: pointer; text-decoration: underline dotted; }}
.clickable-net:hover {{ background: rgba(253,224,71,0.22); color: #fde047; }}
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
.snapshot-grid {{ display: grid; grid-template-columns: 1fr; gap: 14px; }}
.snapshot-sub {{ background: var(--card2); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; overflow-x: auto; }}
.snapshot-sub h3 {{ margin: 0 0 4px; font-size: 14px; }}
.mini-table {{ margin-top: 8px; font-size: 12px; }}
.mini-table th, .mini-table td {{ padding: 6px 8px; }}
.chip-row {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 8px; }}
.kv-chip {{ display: inline-block; padding: 3px 9px; border-radius: 999px; background: #0f172a; border: 1px solid var(--border); font-size: 12px; font-family: ui-monospace, Consolas, monospace; }}
footer {{ text-align: center; color: var(--muted); font-size: 12px; margin-top: 12px; }}

@media print {{
  @page {{ size: A4 portrait; margin: 12mm; }}
  * {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
  body {{ background: #ffffff !important; color: #0f172a !important; padding: 0 !important; font-size: 11px; }}
  .no-print, .toolbar, .btn-print {{ display: none !important; }}
  .card, .kpi, .prop-card, .snapshot-sub {{
    background: #ffffff !important; border-color: #cbd5e1 !important; color: #0f172a !important;
    box-shadow: none !important; break-inside: avoid;
  }}
  .kv-chip {{ background: #f1f5f9 !important; border-color: #cbd5e1 !important; color: #0f172a !important; }}
  .sub, .kind, .ev, .eff-list, footer, th {{ color: #475569 !important; }}
  .det, .prop-summary {{ color: #1e293b !important; }}
  .kv code {{ background: #f1f5f9 !important; color: #0f172a !important; border: 1px solid #cbd5e1; }}
  .svg-wrap {{ background: #f8fafc !important; border-color: #cbd5e1 !important; max-height: none !important; overflow: visible !important; }}
  .pcb-outline {{ fill: #f1f5f9 !important; stroke: #0284c7 !important; }}
  .layer-labels text {{ fill: #0f172a !important; }}
  .pin-pulse {{ animation: none !important; }}
  tr.a-row {{ display: table-row !important; break-inside: avoid; }}
  td {{ border-bottom-color: #e2e8f0 !important; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>AssertBoard 板级验收报告 · {case_esc}</h1>
      <p class="sub">生成时间：{gen_esc} · 只信任工程文件真实数据，不采信生成过程自述</p>
    </div>
    <div class="header-right">
      <button class="btn-print no-print" type="button" onclick="window.print()">打印 / 导出 PDF</button>
      <div class="gate {gate_cls}">{gate_label}</div>
    </div>
  </header>

  <section class="kpis">
    <div class="kpi" onclick="setFilter('ALL')"><div class="label">断言总数</div><div class="val">{s['total']}</div></div>
    <div class="kpi" onclick="setFilter('PASS')"><div class="label">通过 PASS</div><div class="val txt-pass">{s['pass']}</div></div>
    <div class="kpi" onclick="setFilter('FAIL')"><div class="label">违反 FAIL</div><div class="val txt-fail">{s['fail']}</div></div>
    <div class="kpi" onclick="setFilter('UNVERIFIABLE')"><div class="label">需人工确认</div><div class="val txt-warn">{s['unverifiable']}</div></div>
    <div class="kpi" onclick="setFilter('ERROR')"><div class="label">求值错误 ERROR</div><div class="val txt-err">{s['error']}</div></div>
  </section>

  {verdict_section}

  {snapshot_section}

  {pcb_section}
  {repair_section}

  <section class="card">
    <div class="card-head">
      <h2>断言逐条判定明细</h2>
      <span id="visible-count" class="sub">显示 {s['total']} / {s['total']} 条</span>
    </div>
    <div class="toolbar no-print">
      <button class="tab active" data-f="ALL" onclick="setFilter('ALL')">全部 ({s['total']})</button>
      <button class="tab" data-f="FAIL" onclick="setFilter('FAIL')">违反 ({s['fail']})</button>
      <button class="tab" data-f="UNVERIFIABLE" onclick="setFilter('UNVERIFIABLE')">需人工确认 ({s['unverifiable']})</button>
      <button class="tab" data-f="PASS" onclick="setFilter('PASS')">通过 ({s['pass']})</button>
      <button class="tab" data-f="ERROR" onclick="setFilter('ERROR')">错误 ({s['error']})</button>
      <select id="sev-filter" class="net-select" style="min-width:130px" onchange="applyFilters()" aria-label="按严重度筛选">
        <option value="">全部严重度</option>
        <option value="blocker">阻断 blocker</option>
        <option value="major">重大 major</option>
        <option value="minor">一般 minor</option>
        <option value="info">提示 info</option>
      </select>
      <input id="q" class="search" type="search" placeholder="搜索位号、网络、断言 ID 或关键词…" oninput="applyFilters()">
      <button class="btn-sm" type="button" onclick="exportVisibleCsv()">导出筛选 CSV</button>
    </div>
    <table>
      <thead><tr><th>ID / 类别</th><th>判定</th><th>意图描述 · 双坐标定位 · 取证依据</th></tr></thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
  </section>

  <footer>AssertBoard · 投板前独立断言验收 Agent · 离线单文件报告（支持直接打印为 PDF）</footer>
</div>
<script>
let currentFilter = 'ALL';
let pcbZoom = 1;
const REPORT_CASE_NAME = {case_js};
const allNetOptions = [];
(function initNetOptions() {{
  const sel = document.getElementById('net-select');
  if (!sel) return;
  for (let i = 1; i < sel.options.length; i++) {{
    allNetOptions.push({{ value: sel.options[i].value, text: sel.options[i].textContent }});
  }}
}})();

function setFilter(f) {{
  currentFilter = f;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.f === f));
  applyFilters();
}}
function applyFilters() {{
  const q = (document.getElementById('q').value || '').trim().toLowerCase();
  const sevEl = document.getElementById('sev-filter');
  const sev = sevEl ? (sevEl.value || '').trim() : '';
  let shown = 0, total = 0;
  document.querySelectorAll('tr.a-row').forEach(tr => {{
    total++;
    const vOk = currentFilter === 'ALL' || tr.dataset.verdict === currentFilter;
    const sOk = !sev || (tr.dataset.severity || '') === sev;
    const qOk = !q || (tr.dataset.search || '').includes(q);
    const vis = vOk && sOk && qOk;
    tr.style.display = vis ? '' : 'none';
    if (vis) shown++;
  }});
  document.getElementById('visible-count').textContent = '显示 ' + shown + ' / ' + total + ' 条';
}}
function focusAssertion(aid) {{
  setFilter('ALL');
  document.getElementById('q').value = '';
  const sevEl = document.getElementById('sev-filter');
  if (sevEl) sevEl.value = '';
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
function toggleCopperLayer(layerId, on) {{
  document.querySelectorAll('.layer-id-' + layerId).forEach(el => {{
    el.style.display = on ? '' : 'none';
  }});
}}
function setAllLayers(on) {{
  document.querySelectorAll('.layer-cb').forEach(cb => {{
    cb.checked = on;
    if (cb.dataset.layerId) {{
      toggleCopperLayer(cb.dataset.layerId, on);
    }} else if (cb.dataset.layerGrp) {{
      toggleLayer(cb.dataset.layerGrp, on);
    }}
  }});
}}
function filterNetOptions() {{
  const inp = document.getElementById('net-search');
  const sel = document.getElementById('net-select');
  if (!inp || !sel) return;
  const kw = inp.value.trim().toLowerCase();
  const cur = sel.value;
  sel.innerHTML = '';
  const def = document.createElement('option');
  def.value = '';
  const matched = allNetOptions.filter(o => !kw || o.value.toLowerCase().includes(kw));
  def.textContent = '-- 选择网络高亮 (' + matched.length + ') --';
  sel.appendChild(def);
  matched.forEach(o => {{
    const opt = document.createElement('option');
    opt.value = o.value;
    opt.textContent = o.text;
    sel.appendChild(opt);
  }});
  if (matched.length === 1 && kw) {{
    sel.value = matched[0].value;
    highlightNet(matched[0].value, false);
  }} else if (cur && matched.some(o => o.value === cur)) {{
    sel.value = cur;
  }} else if (!kw) {{
    highlightNet('', false);
  }}
}}
function highlightNet(netName, scrollToPcb) {{
  const svg = document.getElementById('pcb-svg');
  const sel = document.getElementById('net-select');
  const status = document.getElementById('net-status');
  if (!svg) return;
  const target = (netName || '').trim();
  if (sel) {{
    if (target && !Array.from(sel.options).some(o => o.value === target)) {{
      const inp = document.getElementById('net-search');
      if (inp) inp.value = '';
      filterNetOptions();
    }}
    sel.value = target;
  }}
  svg.querySelectorAll('.net-geom.net-hi').forEach(el => el.classList.remove('net-hi'));
  if (!target) {{
    svg.classList.remove('net-filter-active');
    if (status) status.textContent = '';
    return;
  }}
  svg.classList.add('net-filter-active');
  let count = 0;
  svg.querySelectorAll('.net-geom').forEach(el => {{
    if ((el.dataset.net || '') === target) {{
      el.classList.add('net-hi');
      count++;
    }}
  }});
  if (status) {{
    status.textContent = count > 0
      ? ('已高亮网络 ' + target + '（命中 ' + count + ' 个图元）')
      : ('网络 ' + target + ' 在 PCB 视图中未找到可绘制图元');
  }}
  if (scrollToPcb) {{
    const sec = document.getElementById('pcb-section');
    if (sec) sec.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
  }}
}}
function zoomPcb(delta) {{
  const svg = document.getElementById('pcb-svg');
  const badge = document.getElementById('pcb-zoom-val');
  if (!svg) return;
  pcbZoom = Math.min(4, Math.max(0.5, Math.round((pcbZoom + delta) * 100) / 100));
  const pct = Math.round(pcbZoom * 100);
  svg.style.width = pct + '%';
  svg.style.maxHeight = pcbZoom > 1 ? 'none' : '500px';
  if (badge) badge.textContent = pct + '%';
}}
function resetPcbZoom() {{
  const svg = document.getElementById('pcb-svg');
  const badge = document.getElementById('pcb-zoom-val');
  pcbZoom = 1;
  if (svg) {{
    svg.style.width = '100%';
    svg.style.maxHeight = '500px';
  }}
  if (badge) badge.textContent = '100%';
}}
function csvCell(val) {{
  let s = String(val == null ? '' : val);
  if (/^[=+\\-@\\t\\r]/.test(s)) s = "'" + s;
  return '"' + s.replace(/"/g, '""') + '"';
}}
function exportVisibleCsv() {{
  const lines = ['id,kind,verdict,severity,reason_code,description'];
  document.querySelectorAll('tr.a-row').forEach(tr => {{
    if (tr.style.display === 'none') return;
    lines.push([
      csvCell(tr.dataset.id || ''),
      csvCell(tr.dataset.kind || ''),
      csvCell(tr.dataset.verdict || ''),
      csvCell(tr.dataset.severity || ''),
      csvCell(tr.dataset.reason || ''),
      csvCell(tr.dataset.desc || '')
    ].join(','));
  }});
  const blob = new Blob(['\\uFEFF' + lines.join('\\r\\n') + '\\r\\n'], {{ type: 'text/csv;charset=utf-8;' }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const slug = String(REPORT_CASE_NAME || 'report').replace(/[^A-Za-z0-9._-]+/g, '_');
  a.href = url;
  a.download = 'assertboard-' + slug + '.csv';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}}
function resetPcbView() {{
  resetPcbZoom();
  setAllLayers(true);
  const inp = document.getElementById('net-search');
  if (inp) inp.value = '';
  filterNetOptions();
  highlightNet('', false);
}}
</script>
</body>
</html>
"""


_DIFF_BUCKET_META: tuple[tuple[str, str, str], ...] = (
    ("new_fail", "新引入 FAIL/ERROR", "b-fail"),
    ("persisting", "仍存在", "b-unver"),
    ("new_unverifiable", "新变为 UNVERIFIABLE", "b-unver"),
    ("fixed", "已修复", "b-pass"),
    ("unverifiable_resolved", "UNV 已可判定", "b-pass"),
    ("added", "新增断言", "lvl-mech"),
    ("removed", "移除断言", "b-err"),
)

_SHARED_DIFF_CSS = """
:root {
  --bg: #0b1120; --card: #111827; --card2: #1e293b; --border: #263247;
  --text: #e2e8f0; --muted: #94a3b8; --pass: #10b981; --fail: #f43f5e;
  --warn: #f59e0b; --err: #c084fc; --accent: #38bdf8;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 24px; background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.5;
}
.wrap { max-width: 1280px; margin: 0 auto; }
header {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
  gap: 16px; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid var(--border);
}
.header-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
h1 { margin: 0; font-size: 24px; }
h2 { margin: 0 0 10px; font-size: 17px; }
.sub { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.gate { padding: 8px 16px; border-radius: 999px; font-weight: 700; font-size: 14px; }
.gate-pass { background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.4); }
.gate-fail { background: rgba(244,63,94,0.16); color: #fb7185; border: 1px solid rgba(244,63,94,0.45); }
.btn-print {
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 999px; padding: 8px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
}
.btn-print:hover { border-color: var(--accent); color: var(--accent); }
.compare-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-bottom: 18px; }
.card {
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 18px 20px; margin-bottom: 18px;
}
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(138px, 1fr)); gap: 10px; margin-bottom: 18px; }
.kpi {
  background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
  cursor: pointer; transition: border-color .15s;
}
.kpi:hover { border-color: var(--accent); }
.kpi .label { font-size: 12px; color: var(--muted); }
.kpi .val { font-size: 26px; font-weight: 800; margin-top: 2px; }
.txt-pass { color: var(--pass); } .txt-fail { color: var(--fail); }
.txt-warn { color: var(--warn); } .txt-err { color: var(--err); } .txt-accent { color: var(--accent); }
.toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
.tab {
  background: var(--card2); color: var(--text); border: 1px solid var(--border);
  border-radius: 8px; padding: 6px 12px; font-size: 13px; cursor: pointer;
}
.tab.active { background: var(--accent); color: #0b1120; border-color: var(--accent); font-weight: 700; }
.search {
  flex: 1; min-width: 220px; background: #0f172a; color: var(--text);
  border: 1px solid var(--border); border-radius: 8px; padding: 7px 12px; font-size: 13px;
}
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; color: var(--muted); font-weight: 600; padding: 9px 8px; border-bottom: 1px solid var(--border); }
td { padding: 9px 8px; border-bottom: 1px solid rgba(38,50,71,0.65); vertical-align: top; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-weight: 700; font-size: 11px; }
.b-pass { background: rgba(16,185,129,0.16); color: #34d399; }
.b-fail { background: rgba(244,63,94,0.18); color: #fb7185; }
.b-unver { background: rgba(245,158,11,0.18); color: #fbbf24; }
.b-err { background: rgba(192,132,252,0.18); color: #d8b4fe; }
.lvl-mech { background: rgba(56,189,248,0.18); color: #7dd3fc; }
.sev { display: inline-block; padding: 1px 7px; border-radius: 6px; font-size: 11px; border: 1px solid var(--border); color: var(--muted); }
.sev-blocker { color: #fb7185; border-color: rgba(244,63,94,0.45); }
.sev-major { color: #fbbf24; border-color: rgba(245,158,11,0.45); }
.sev-minor { color: #93c5fd; }
code { background: #0f172a; padding: 1px 5px; border-radius: 4px; color: #f8fafc; font-size: 12px; }
footer { text-align: center; color: var(--muted); font-size: 12px; margin-top: 12px; }
@media print {
  @page { size: A4 portrait; margin: 12mm; }
  * { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
  body { background: #ffffff !important; color: #0f172a !important; padding: 0 !important; font-size: 11px; }
  .no-print, .toolbar, .btn-print { display: none !important; }
  .card, .kpi { background: #ffffff !important; border-color: #cbd5e1 !important; color: #0f172a !important; box-shadow: none !important; break-inside: avoid; }
  .sub, th, footer { color: #475569 !important; }
  code { background: #f1f5f9 !important; color: #0f172a !important; border: 1px solid #cbd5e1; }
  tr.d-row { display: table-row !important; break-inside: avoid; }
  td { border-bottom-color: #e2e8f0 !important; }
}
"""


def _verdict_badge_html(verdict: object) -> str:
    v = _plain(verdict).upper()
    if not v:
        return '<span class="sub">—</span>'
    cls = {"PASS": "b-pass", "FAIL": "b-fail", "UNVERIFIABLE": "b-unver", "ERROR": "b-err"}.get(v, "b-unver")
    return f'<span class="badge {cls}">{_esc(v)}</span>'


def _release_txt(doc: dict[str, Any]) -> str:
    rel = doc.get("release")
    if isinstance(rel, dict) and rel.get("decision"):
        lbl = _plain(rel.get("label") or "")
        dec = _plain(rel.get("decision") or "")
        return f"{lbl}（{dec}）" if lbl else dec
    return "—"


def render_diff_html(diff: dict[str, Any]) -> str:
    """将 compare_reports 产物渲染为零依赖单文件交互式增量对比 HTML 报告。"""
    if not isinstance(diff, dict):
        raise ValueError("diff 必须是字典对象")
    old = diff.get("old") if isinstance(diff.get("old"), dict) else {}
    new = diff.get("new") if isinstance(diff.get("new"), dict) else {}
    gate = diff.get("gate") if isinstance(diff.get("gate"), dict) else {}
    s = diff.get("summary") if isinstance(diff.get("summary"), dict) else {}
    buckets = diff.get("buckets") if isinstance(diff.get("buckets"), dict) else {}

    passed = gate.get("passed") is True
    gate_cls = "gate-pass" if passed else "gate-fail"
    gate_label = "门禁通过 · PASSED" if passed else "门禁阻断 · BLOCKED"

    kpis = [
        ("new_fail", "新引入 FAIL", s.get("new_fail", 0), "txt-fail"),
        ("fixed", "已修复", s.get("fixed", 0), "txt-pass"),
        ("persisting", "仍存在", s.get("persisting", 0), "txt-warn"),
        ("new_unverifiable", "新 UNVERIFIABLE", s.get("new_unverifiable", 0), "txt-warn"),
        ("unverifiable_resolved", "UNV 已可判定", s.get("unverifiable_resolved", 0), "txt-pass"),
        ("added", "新增断言", s.get("added", 0), "txt-accent"),
        ("removed", "移除断言", s.get("removed", 0), "txt-err"),
        ("ALL", "未变", s.get("unchanged", 0), ""),
    ]
    kpi_html = "".join(
        f'<div class="kpi" {_event_attr("setBucket", bk)}>'
        f'<div class="label">{_esc(lbl)}</div>'
        f'<div class="val {cls}">{_esc(val)}</div></div>'
        for bk, lbl, val, cls in kpis
    )

    rows: list[str] = []
    tab_counts: dict[str, int] = {}
    for bk, bk_label, bk_cls in _DIFF_BUCKET_META:
        raw_items = buckets.get(bk)
        items = [it for it in raw_items if isinstance(it, dict)] if isinstance(raw_items, list) else []
        tab_counts[bk] = len(items)
        for it in items:
            rid = _plain(it.get("id"))
            kind = _plain(it.get("kind"))
            sev = _plain(it.get("severity") or "major")
            sev_label = SEVERITY_LABELS.get(sev, sev)
            desc = _plain(it.get("description"))
            old_v = it.get("old_verdict")
            new_v = it.get("new_verdict")
            search_blob = _esc(f"{rid} {kind} {bk_label} {sev} {sev_label} {desc} {old_v or ''} {new_v or ''}").lower()
            rows.append(
                f'<tr class="d-row" data-bucket="{_esc(bk)}" data-id="{_esc(rid)}" data-kind="{_esc(kind)}" '
                f'data-severity="{_esc(sev)}" data-old="{_esc(old_v or "")}" data-new="{_esc(new_v or "")}" '
                f'data-desc="{_esc(desc)}" data-search="{search_blob}">'
                f'<td><span class="badge {bk_cls}">{_esc(bk_label)}</span></td>'
                f'<td><strong>{_esc(rid)}</strong><div class="sub"><code>{_esc(kind)}</code></div></td>'
                f'<td><span class="sev sev-{_esc(sev)}">{_esc(sev_label)}</span></td>'
                f'<td>{_verdict_badge_html(old_v)} → {_verdict_badge_html(new_v)}</td>'
                f'<td>{_esc(desc)}</td>'
                f'</tr>'
            )

    total_changed = len(rows)
    tabs_html = [f'<button class="tab active" data-b="ALL" onclick="setBucket(\'ALL\')">全部变化 ({total_changed})</button>']
    for bk, bk_label, _ in _DIFF_BUCKET_META:
        if tab_counts.get(bk, 0) > 0:
            tabs_html.append(
                f'<button class="tab" data-b="{_esc(bk)}" {_event_attr("setBucket", bk)}>'
                f'{_esc(bk_label)} ({tab_counts[bk]})</button>'
            )

    tbody = "".join(rows) if rows else '<tr><td colspan="5" class="sub">前后报告未发现判定变化。</td></tr>'
    diff_case_raw = _plain(new.get("case") or old.get("case") or "diff")
    title_case = _esc(diff_case_raw)
    diff_case_js = json.dumps(diff_case_raw, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AssertBoard 增量对比报告 · {title_case}</title>
<style>{_SHARED_DIFF_CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>AssertBoard 版本增量对比 · {title_case}</h1>
      <p class="sub">门禁策略：<code>{_esc(gate.get('policy') or '')}</code> · {_esc(gate.get('rule') or '')}</p>
    </div>
    <div class="header-right">
      <button class="btn-print no-print" type="button" onclick="window.print()">打印 / 导出 PDF</button>
      <div class="gate {gate_cls}">{gate_label}</div>
    </div>
  </header>

  <section class="compare-grid">
    <div class="card">
      <h2>基线（旧版本）</h2>
      <p class="sub">案例：<code>{_esc(old.get('case') or '—')}</code></p>
      <p class="sub">时间：{_esc(old.get('generated_at') or '—')}</p>
      <p class="sub">投板结论：<strong>{_esc(_release_txt(old))}</strong></p>
    </div>
    <div class="card">
      <h2>当前（新版本）</h2>
      <p class="sub">案例：<code>{_esc(new.get('case') or '—')}</code></p>
      <p class="sub">时间：{_esc(new.get('generated_at') or '—')}</p>
      <p class="sub">投板结论：<strong>{_esc(_release_txt(new))}</strong></p>
    </div>
  </section>

  <section class="kpis">{kpi_html}</section>

  <section class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
      <h2>变化与阻断明细</h2>
      <span id="diff-count" class="sub">显示 {total_changed} / {total_changed} 条</span>
    </div>
    <div class="toolbar no-print">
      {"".join(tabs_html)}
      <select id="dsev-filter" class="search" style="flex:0 0 135px;min-width:125px" onchange="applyDiffFilters()" aria-label="按严重度筛选">
        <option value="">全部严重度</option>
        <option value="blocker">阻断 blocker</option>
        <option value="major">重大 major</option>
        <option value="minor">一般 minor</option>
        <option value="info">提示 info</option>
      </select>
      <input id="dq" class="search" type="search" placeholder="搜索断言 ID、类型、描述或判定…" oninput="applyDiffFilters()">
      <button class="btn-print" type="button" onclick="exportDiffCsv()">导出筛选 CSV</button>
    </div>
    <table>
      <thead><tr><th>分类</th><th>ID / 类型</th><th>严重度</th><th>判定变化</th><th>描述</th></tr></thead>
      <tbody>{tbody}</tbody>
    </table>
  </section>
  <footer>AssertBoard · 投板前独立断言验收 Agent · 离线单文件增量对比报告</footer>
</div>
<script>
let curBucket = 'ALL';
const DIFF_CASE_NAME = {diff_case_js};
function setBucket(b) {{
  curBucket = b;
  document.querySelectorAll('.tab').forEach(btn => btn.classList.toggle('active', btn.dataset.b === b));
  applyDiffFilters();
}}
function applyDiffFilters() {{
  const q = (document.getElementById('dq').value || '').trim().toLowerCase();
  const sevEl = document.getElementById('dsev-filter');
  const sev = sevEl ? (sevEl.value || '').trim() : '';
  let shown = 0, total = 0;
  document.querySelectorAll('tr.d-row').forEach(tr => {{
    total++;
    const bOk = curBucket === 'ALL' || tr.dataset.bucket === curBucket;
    const sOk = !sev || (tr.dataset.severity || '') === sev;
    const qOk = !q || (tr.dataset.search || '').includes(q);
    const vis = bOk && sOk && qOk;
    tr.style.display = vis ? '' : 'none';
    if (vis) shown++;
  }});
  const el = document.getElementById('diff-count');
  if (el) el.textContent = '显示 ' + shown + ' / ' + total + ' 条';
}}
function diffCsvCell(val) {{
  let s = String(val == null ? '' : val);
  if (/^[=+\\-@\\t\\r]/.test(s)) s = "'" + s;
  return '"' + s.replace(/"/g, '""') + '"';
}}
function exportDiffCsv() {{
  const lines = ['bucket,id,kind,severity,old_verdict,new_verdict,description'];
  document.querySelectorAll('tr.d-row').forEach(tr => {{
    if (tr.style.display === 'none') return;
    lines.push([
      diffCsvCell(tr.dataset.bucket || ''),
      diffCsvCell(tr.dataset.id || ''),
      diffCsvCell(tr.dataset.kind || ''),
      diffCsvCell(tr.dataset.severity || ''),
      diffCsvCell(tr.dataset.old || ''),
      diffCsvCell(tr.dataset.new || ''),
      diffCsvCell(tr.dataset.desc || '')
    ].join(','));
  }});
  const blob = new Blob(['\\uFEFF' + lines.join('\\r\\n') + '\\r\\n'], {{ type: 'text/csv;charset=utf-8;' }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const slug = String(DIFF_CASE_NAME || 'diff').replace(/[^A-Za-z0-9._-]+/g, '_');
  a.href = url;
  a.download = 'assertboard-diff-' + slug + '.csv';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}}
</script>
</body>
</html>
"""


def render_gate_html(
    payload: dict[str, Any],
    *,
    report: dict[str, Any] | None = None,
    diff: dict[str, Any] | None = None,
) -> str:
    """渲染 CI 门禁 HTML 报告；提供 diff 时复用交互式增量对比视图。"""
    if diff is not None:
        return render_diff_html(diff)
    if not isinstance(payload, dict):
        raise ValueError("gate payload 必须是字典对象")
    gate = payload.get("gate") if isinstance(payload.get("gate"), dict) else {}
    rel = payload.get("release") if isinstance(payload.get("release"), dict) else {}
    passed = gate.get("passed") is True
    gate_cls = "gate-pass" if passed else "gate-fail"
    gate_label = "门禁通过 · PASSED" if passed else "门禁阻断 · BLOCKED"
    gate_case_raw = _plain(payload.get("case") or "report")
    case_esc = _esc(gate_case_raw)
    gate_case_js = json.dumps(gate_case_raw, ensure_ascii=False).replace("</", "<\\/")
    raw_blocking = gate.get("blocking_ids")
    if not (isinstance(raw_blocking, list) and raw_blocking):
        raw_blocking = rel.get("blocking_ids")
    if not (isinstance(raw_blocking, list) and raw_blocking):
        raw_blocking = payload.get("fail_ids")
    blocking = [str(bid) for bid in raw_blocking] if isinstance(raw_blocking, list) else []
    block_html = (
        " ".join(f'<code>{_esc(bid)}</code>' for bid in blocking)
        if blocking
        else '<span class="sub">无</span>'
    )
    raw_review_files = payload.get("format_review_files")
    review_files = (
        [_plain(p) for p in raw_review_files if _plain(p)]
        if isinstance(raw_review_files, list)
        else []
    )
    if review_files:
        review_id_esc = _esc(payload.get("format_review_id") or "FORMAT-REVIEW")
        review_files_html = " ".join(f"<code>{_esc(fp)}</code>" for fp in review_files)
        format_review_html = f'<p class="sub">格式元数据复核（<code>{review_id_esc}</code>）：{review_files_html}</p>'
    else:
        format_review_html = ""
    rows_html: list[str] = []
    v_counts: dict[str, int] = {"FAIL": 0, "UNVERIFIABLE": 0, "ERROR": 0}
    if isinstance(report, dict) and isinstance(report.get("results"), list):
        from .severity import resolve_severity

        for r in report["results"]:
            if not isinstance(r, dict):
                continue
            v = _plain(r.get("verdict")).upper()
            if v == "PASS":
                continue
            if v in v_counts:
                v_counts[v] += 1
            rid = _plain(r.get("id"))
            kind = _plain(r.get("kind"))
            sev = resolve_severity(kind, r.get("severity", ""))
            sev_label = SEVERITY_LABELS.get(sev, sev)
            desc = _plain(r.get("description"))
            detail = _plain(r.get("note") or r.get("evidence") or "")
            search_blob = _esc(f"{rid} {kind} {v} {sev} {sev_label} {desc} {detail}").lower()
            rows_html.append(
                f'<tr class="d-row" data-id="{_esc(rid)}" data-kind="{_esc(kind)}" '
                f'data-verdict="{_esc(v)}" data-severity="{_esc(sev)}" data-desc="{_esc(desc)}" '
                f'data-search="{search_blob}">'
                f'<td><strong>{_esc(rid)}</strong><div class="sub"><code>{_esc(kind)}</code></div></td>'
                f'<td>{_verdict_badge_html(v)}</td>'
                f'<td><span class="sev sev-{_esc(sev)}">{_esc(sev_label)}</span></td>'
                f'<td>{_esc(desc)}<div class="sub">{_esc(detail[:240])}</div></td></tr>'
            )
    total_rows = len(rows_html)
    tbody = "".join(rows_html) if rows_html else '<tr><td colspan="4" class="sub">无 FAIL / ERROR / UNVERIFIABLE 条目。</td></tr>'
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AssertBoard CI 门禁报告 · {case_esc}</title>
<style>{_SHARED_DIFF_CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>AssertBoard CI 门禁报告 · {case_esc}</h1>
      <p class="sub">生成时间：{_esc(payload.get('generated_at') or '—')} · 策略：<code>{_esc(gate.get('policy') or '')}</code>（{_esc(gate.get('rule') or '')}）</p>
    </div>
    <div class="header-right">
      <button class="btn-print no-print" type="button" onclick="window.print()">打印 / 导出 PDF</button>
      <div class="gate {gate_cls}">{gate_label}</div>
    </div>
  </header>
  <section class="card">
    <h2>投板结论与阻断项</h2>
    <p class="sub">结论：<strong>{_esc(_plain(rel.get('label') or '') + ('（' + _plain(rel.get('decision') or '') + '）' if rel.get('decision') else ''))}</strong> — {_esc(rel.get('reason') or '')}</p>
    <p class="sub">阻断断言：{block_html}</p>
    {format_review_html}
  </section>
  <section class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
      <h2>需关注条目（FAIL / ERROR / UNVERIFIABLE）</h2>
      <span id="gate-count" class="sub">显示 {total_rows} / {total_rows} 条</span>
    </div>
    <div class="toolbar no-print">
      <button class="tab active" data-v="ALL" onclick="setGateVerdict('ALL')">全部 ({total_rows})</button>
      <button class="tab" data-v="FAIL" onclick="setGateVerdict('FAIL')">FAIL ({v_counts['FAIL']})</button>
      <button class="tab" data-v="UNVERIFIABLE" onclick="setGateVerdict('UNVERIFIABLE')">UNVERIFIABLE ({v_counts['UNVERIFIABLE']})</button>
      <button class="tab" data-v="ERROR" onclick="setGateVerdict('ERROR')">ERROR ({v_counts['ERROR']})</button>
      <select id="gsev-filter" class="search" style="flex:0 0 135px;min-width:125px" onchange="applyGateFilters()" aria-label="按严重度筛选">
        <option value="">全部严重度</option>
        <option value="blocker">阻断 blocker</option>
        <option value="major">重大 major</option>
        <option value="minor">一般 minor</option>
        <option value="info">提示 info</option>
      </select>
      <input id="gq" class="search" type="search" placeholder="搜索断言 ID、类型、描述…" oninput="applyGateFilters()">
      <button class="btn-print" type="button" onclick="exportGateCsv()">导出筛选 CSV</button>
    </div>
    <table>
      <thead><tr><th>ID / 类型</th><th>判定</th><th>严重度</th><th>描述与摘要</th></tr></thead>
      <tbody>{tbody}</tbody>
    </table>
  </section>
  <footer>AssertBoard · 投板前独立断言验收 Agent · 离线单文件门禁报告</footer>
</div>
<script>
let curGateVerdict = 'ALL';
const GATE_CASE_NAME = {gate_case_js};
function setGateVerdict(v) {{
  curGateVerdict = v;
  document.querySelectorAll('.tab').forEach(btn => btn.classList.toggle('active', btn.dataset.v === v));
  applyGateFilters();
}}
function applyGateFilters() {{
  const q = (document.getElementById('gq').value || '').trim().toLowerCase();
  const sevEl = document.getElementById('gsev-filter');
  const sev = sevEl ? (sevEl.value || '').trim() : '';
  let shown = 0, total = 0;
  document.querySelectorAll('tr.d-row').forEach(tr => {{
    total++;
    const vOk = curGateVerdict === 'ALL' || tr.dataset.verdict === curGateVerdict;
    const sOk = !sev || (tr.dataset.severity || '') === sev;
    const qOk = !q || (tr.dataset.search || '').includes(q);
    const vis = vOk && sOk && qOk;
    tr.style.display = vis ? '' : 'none';
    if (vis) shown++;
  }});
  const el = document.getElementById('gate-count');
  if (el) el.textContent = '显示 ' + shown + ' / ' + total + ' 条';
}}
function gateCsvCell(val) {{
  let s = String(val == null ? '' : val);
  if (/^[=+\\-@\\t\\r]/.test(s)) s = "'" + s;
  return '"' + s.replace(/"/g, '""') + '"';
}}
function exportGateCsv() {{
  const lines = ['id,kind,verdict,severity,description'];
  document.querySelectorAll('tr.d-row').forEach(tr => {{
    if (tr.style.display === 'none') return;
    lines.push([
      gateCsvCell(tr.dataset.id || ''),
      gateCsvCell(tr.dataset.kind || ''),
      gateCsvCell(tr.dataset.verdict || ''),
      gateCsvCell(tr.dataset.severity || ''),
      gateCsvCell(tr.dataset.desc || '')
    ].join(','));
  }});
  const blob = new Blob(['\\uFEFF' + lines.join('\\r\\n') + '\\r\\n'], {{ type: 'text/csv;charset=utf-8;' }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const slug = String(GATE_CASE_NAME || 'gate').replace(/[^A-Za-z0-9._-]+/g, '_');
  a.href = url;
  a.download = 'assertboard-gate-' + slug + '.csv';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}}
</script>
</body>
</html>
"""
