"""基线对照：单模型自查 / 人工核对。

简述 4(b) 要求把引擎的缺陷检出率与误报率和「人工核对」「单模型自查」两种基线对比。
本模块刻意**不碰引擎的断言与判定**，只做三件事：

1. :func:`build_digest` —— 把工程导出数据整理成评审员（模型或人）可读的摘要。
   只读 ``export/`` 与 ``pcb/``，**不读 ``assertions.json``、不读任何判定结果**。
   评审员拿到的是「设计意图 + 原始工程数据」，与引擎拿到的是同一批事实，
   差别只在于引擎有可机械判定的断言，评审员没有。
2. :func:`parse_findings` —— 把评审员报出的缺陷列表解析成结构化条目。
3. :func:`score_findings` —— 按**事先声明的签名规则**判定命中。

打分规则（写死在本模块，报告里原样输出，便于复核）：

- 一条 finding 的比对文本 = ``designator`` + ``issue`` + ``evidence`` 拼接；
- 命中某签名 ⇔ 文本包含该签名 ``designators`` 中的任一位号
  （签名未给 ``designators`` 时跳过这一条件，例如生产文件损坏类缺陷）
  **且** 包含 ``keywords_any`` 中的任一关键词（大小写不敏感）；
- **只把本变体实际注入的那个缺陷计入检出**：命中其它注入缺陷的签名只作参考记录，
  避免「报了别的缺陷也算检出」的虚高；
- 检出率 = 命中的注入缺陷数 / 注入缺陷总数；
- **误报只在对照组上统计**：对照组上未命中任何「已知真实违反」签名的 finding 计为误报。
  注入变体上的额外报告可能是该缺陷的真实连带影响，不计入误报率。
  命中其它注入缺陷的签名**不构成豁免**（一个变体只注入一种缺陷）。
"""

from __future__ import annotations

import hashlib
import json
import re
import math
import os
import random
import shutil
import time
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .cli import _write_text_atomic
from .evidence.netlist import load_netlist
from .evidence.pcb import load_pcb, mil_to_mm
from .evidence.production import check_file_magic, inspect_gerber, load_bom, load_cpl
from .evidence.track_rules import track_rule_summary
from .inject import Defect, InjectionError, defects_for, is_generated_variant_dir, make_variant
from .llm.provider import (
    chat,
    is_non_retryable_request_error,
    is_quota_error_text,
    is_rate_limit_error_text,
    is_reviewer_fatal_request_error,
    redact_outbound_text,
    redact_secrets,
    sanitize_usage,
    strip_think_blocks,
)

PROMPT_VERSION = "baseline-single-model/1"

SYSTEM_PROMPT = """你是一名硬件评审工程师，正在做投板前的验收。

你会收到两部分材料：
1. 设计意图（自然语言需求）；
2. 由工程导出文件解析得到的原始数据摘要（网表、BOM、贴片坐标、PCB、生产文件）。

你的任务：找出**工程数据与设计意图不符**的地方。

硬性要求：
- 只依据给定材料判断，不要臆测材料里没有的事实；
- 每条问题必须指明对象（器件位号 / 网络名 / 文件名）与引用的具体数据；
- 没有把握的不要报，宁可少报也不要编造；
- 不要输出任何修改建议以外的客套话。

只输出一个 JSON 对象，格式严格如下，不要加任何解释文字或代码围栏：
{"findings": [{"designator": "R8", "issue": "一句话说明问题", "evidence": "引用的具体数据"}]}

designator 填器件位号；问题涉及网络时填网络名；涉及生产文件时填文件名；确实无法归到单一对象时填空字符串。"""


class BaselineError(RuntimeError):
    """基线实验失败。消息面向用户，必须可读且可定位。"""


class BaselineParseError(BaselineError):
    """评审员输出无法解析成 findings 列表。"""


def _safe_str(value: Any) -> str:
    """安全转字符串并剔除孤立 UTF-16 代理字符；超大整数或 __str__ 抛错时回退占位文本。"""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = str(value)
        except Exception:  # noqa: BLE001 - 异常隔离边界内绝不因异常对象自身 __str__ 损坏而外抛
            return "<unprintable>"
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _safe_json(value: Any, *, sort_keys: bool = False) -> str:
    """安全序列化为无孤立代理的 JSON 文本（混合键/超深嵌套/超大整数不抛穿）。"""
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=sort_keys, default=str)
    except (TypeError, ValueError, RecursionError):
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=False, default=str)
        except (TypeError, ValueError, RecursionError):
            return "<unserializable>"
    return _safe_str(text)


def _safe_nonneg_int(value: Any) -> int | None:
    """返回可安全 str()/json.dumps 的非负精确 int，其余（负值/布尔/超大位数）一律回退 None。"""
    if type(value) is not int or value < 0:
        return None
    try:
        str(value)
    except ValueError:
        return None
    return value


# --------------------------------------------------------------------------
# 数据摘要
# --------------------------------------------------------------------------


def _find_one(case_dir: str, sub: str, suffix: str) -> str:
    d = os.path.join(case_dir, sub)
    if not os.path.isdir(d):
        # 案例也允许把 EDA 工程放在 project/ 子目录下（如 upstream-rc-filter）。
        alt = os.path.join(case_dir, "project", sub)
        if os.path.isdir(alt):
            d = alt
        else:
            raise BaselineError(f"案例缺少目录: {d}")
    try:
        hits = sorted(
            f
            for f in os.listdir(d)
            if f.endswith(suffix) and os.path.isfile(os.path.join(d, f))
        )
    except OSError as exc:
        raise BaselineError(f"案例目录不可读: {d}: {exc}") from exc
    if len(hits) != 1:
        raise BaselineError(f"{d} 中匹配 {suffix} 的文件应恰好 1 个，实际 {len(hits)} 个: {hits}")
    return os.path.join(d, hits[0])


def _netlist_path(case_dir: str) -> str:
    return _find_one(case_dir, "export", "-netlist.net")


def _pcb_path(case_dir: str) -> str:
    return _find_one(case_dir, "pcb", ".epcb2")


def _bom_path(case_dir: str) -> str:
    return _find_one(case_dir, "export", "-bom.xlsx")


def _cpl_path(case_dir: str) -> str:
    return _find_one(case_dir, "export", "-cpl.xlsx")


def _gerber_path(case_dir: str) -> str:
    return _find_one(case_dir, "export", "-gerber.zip")


def _finite_num(value: Any) -> float | None:
    """把有限数值安全转为 float；坏类型、NaN、Infinity、bool 返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _sort_num(value: Any) -> tuple[int, float]:
    f = _finite_num(value)
    return (0, f) if f is not None else (1, 0.0)


def _append_pcb_geometry_sections(out: list[str], board: Any) -> None:
    """向摘要追加盲审/评审需要的 PCB 原始几何事实（只列数据，不做判定）。

    覆盖 166–185 类新增断言所需事实：板框原始顶点、器件旋转角、焊盘尺寸/孔径、
    走线端点/线宽/长度、圆弧、过孔位置/接触层、丝印图元采样点与铜图元网络清单。
    单节超限时截断并显式标注「展示 N/共 M」，绝不把未展示的事实写成不存在。
    异常几何记录以“未知”展示，不能让摘要生成崩溃。
    """
    from .evidence.via_layers import load_via_layers

    def mm(value: float) -> str:
        f = _finite_num(value)
        return f"{mil_to_mm(f):.3f}" if f is not None else "未知"

    # 4.6 板框原始顶点与范围
    raw_outline: list[tuple[float, float]] = []
    outline_bad = False
    for pt in (board.outline_points or []):
        try:
            x, y = float(pt[0]), float(pt[1])
        except (TypeError, ValueError, OverflowError, IndexError):
            outline_bad = True
            continue
        if math.isfinite(x) and math.isfinite(y):
            raw_outline.append((x, y))
        else:
            outline_bad = True
    out.append("")
    out.append("### 4.6 板框原始顶点与范围（坐标 mm；按文件顺序，首尾闭合点可能重复）")
    out.append("")
    if raw_outline:
        pts_mm = [(mil_to_mm(x), mil_to_mm(y)) for x, y in raw_outline]
        xs = [p[0] for p in pts_mm]
        ys = [p[1] for p in pts_mm]
        bad_note = "；另有无效坐标顶点，已跳过" if outline_bad else ""
        out.append(
            f"- 顶点数 {len(pts_mm)}，含圆弧 {'是' if board.outline_has_arc else '否'}，"
            f"X 范围 {min(xs):.3f}..{max(xs):.3f} mm，Y 范围 {min(ys):.3f}..{max(ys):.3f} mm{bad_note}"
        )
        out.append("- 顶点: " + "; ".join(f"{i}:({x:.3f},{y:.3f})" for i, (x, y) in enumerate(pts_mm)))
    elif outline_bad:
        out.append("- 板框顶点含无效坐标或无法解析")
    else:
        out.append("- 未解析到板框顶点")

    # 4.7 焊盘几何（含尺寸、孔径、所在铜层）
    pads = sorted(
        board.pads,
        key=lambda p: (
            str(p.designator or ""), str(p.pin or ""), _sort_num(p.layer_id),
            _sort_num(p.x_mil), _sort_num(p.y_mil),
        ),
    )
    pad_limit = 120
    shown_pads = pads[:pad_limit]
    out.append("")
    out.append(
        f"### 4.7 焊盘几何（共 {len(pads)} 个，展示 {len(shown_pads)} 个；坐标/焊盘宽高/孔径 mm，空网络记为 `(空)`）"
    )
    out.append("")
    out.append(
        "> 铜层 ID：1=顶层、2=底层、12=多层通孔（贯穿所在全部铜层），其余整数为内层 ID；"
        "焊盘宽×高为外接矩形尺寸；钻孔 0.000 表示非钻孔焊盘。"
    )
    out.append("")
    if shown_pads:
        out.append("| 位号.引脚 | 网络 | 铜层 | X | Y | 焊盘宽×高 | 钻孔 | 孔类型 |")
        out.append("|---|---|---|---|---|---|---|---|")
        for p in shown_pads:
            out.append(
                f"| {p.designator}.{p.pin} | {p.net or '(空)'} | {p.layer_id} | {mm(p.x_mil)} | {mm(p.y_mil)} "
                f"| {mm(p.width_mil)}×{mm(p.height_mil)} | {mm(p.hole_mil)} | {p.hole_type or '-'} |"
            )
        if len(pads) > pad_limit:
            out.append("")
            out.append(f"（焊盘仅展示前 {pad_limit} 个；剩余 {len(pads) - pad_limit} 个未展示，不代表不存在）")
    else:
        out.append("- 未解析到焊盘")

    # 4.8 走线/圆弧几何
    tracks = sorted(
        board.tracks,
        key=lambda t: (
            str(t.net or ""), _sort_num(t.layer_id), str(t.record_id or ""),
            _sort_num(t.x1), _sort_num(t.y1),
        ),
    )
    track_limit = 120
    shown_tracks = tracks[:track_limit]
    out.append("")
    out.append(
        f"### 4.8 走线几何（共 {len(tracks)} 段，展示 {len(shown_tracks)} 段；坐标/线宽/长度 mm；层为层 ID）"
    )
    out.append("")
    out.append("> 每段 length 为走线中心线长度；线宽已给出，可与 4.7 焊盘外接矩形按同层计算边缘净距。")
    out.append("")
    if shown_tracks:
        for t in shown_tracks:
            net = t.net or "(空)"
            geom_vals = [_finite_num(v) for v in (t.x1, t.y1, t.x2, t.y2)]
            geom_ok = getattr(t, "source_geometry_known", True) and all(v is not None for v in geom_vals)
            if geom_ok:
                gx1, gy1, gx2, gy2 = geom_vals
                length = math.hypot(gx2 - gx1, gy2 - gy1) * 0.0254
                out.append(
                    f"- net={net} layer={t.layer_id} width={mm(t.width_mil)}mm: "
                    f"({mm(t.x1)},{mm(t.y1)})→({mm(t.x2)},{mm(t.y2)}) length={length:.3f}mm"
                )
            else:
                out.append(
                    f"- net={net} layer={t.layer_id} width={mm(t.width_mil)}mm: 坐标几何未知（record={t.record_id or '-'}）"
                )
        if len(tracks) > track_limit:
            out.append(f"（走线仅展示前 {track_limit} 段；剩余 {len(tracks) - track_limit} 段未展示，不代表不存在）")
    else:
        out.append("- 未解析到走线段")
    if getattr(board, "arcs", None):
        out.append("")
        out.append(f"- 圆弧走线（TPcbArc）共 {len(board.arcs)} 段:")
        for arc in board.arcs:
            arc_len = _finite_num(getattr(arc, "length_mil", None))
            len_txt = f"{mil_to_mm(arc_len):.3f}mm" if arc_len is not None else "未知"
            ang = _finite_num(getattr(arc, "angle_deg", None))
            ang_txt = f"{ang:g}°" if ang is not None else "未知"
            out.append(
                f"  - net={arc.net or '(空)'} layer={arc.layer_id} width={mm(arc.width_mil)}mm "
                f"({mm(arc.x1)},{mm(arc.y1)})→({mm(arc.x2)},{mm(arc.y2)}) "
                f"角度={ang_txt} 类型={arc.arc_type} length={len_txt}"
            )

    # 4.9 过孔位置、几何与接触面
    vias = sorted(
        board.vias,
        key=lambda v: (
            str(v.net or ""), str(v.record_id or ""),
            _sort_num(v.x_mil), _sort_num(v.y_mil),
        ),
    )
    via_limit = 80
    shown_vias = vias[:via_limit]
    out.append("")
    out.append(
        f"### 4.9 过孔位置、几何与接触层（共 {len(vias)} 个，展示 {len(shown_vias)} 个；坐标/孔径/外径 mm）"
    )
    out.append("")
    if shown_vias:
        try:
            layout = load_via_layers(board)
        except Exception:  # 层模型异常不影响其它几何事实输出
            layout = None
        out.append("| 记录 | 网络 | X | Y | 孔径/外径 | 规则 | 接触铜层 ID |")
        out.append("|---|---|---|---|---|---|---|")
        for v in shown_vias:
            contacts: tuple[int, ...] | None = None
            if layout is not None:
                try:
                    contacts = layout.contact_layers(v)
                except Exception:
                    contacts = None
            contact_txt = ",".join(str(c) for c in contacts) if contacts else "未知"
            out.append(
                f"| {v.record_id or '-'} | {v.net or '(空)'} | {mm(v.x_mil)} | {mm(v.y_mil)} "
                f"| {mm(v.hole_mil)}/{mm(v.diameter_mil)} | {v.rule_name or 'THROUGH'} | {contact_txt} |"
            )
        out.append("")
        out.append("> 接触铜层 ID：1=顶层、2=底层，其余为内层 ID；未知表示钻孔跨层信息不完整。")
        if len(vias) > via_limit:
            out.append(f"（过孔仅展示前 {via_limit} 个；剩余 {len(vias) - via_limit} 个未展示，不代表不存在）")
    else:
        out.append("- 未解析到过孔")

    # 4.10 丝印图元几何
    marks = sorted(
        list(getattr(board, "silk_marks", []) or []),
        key=lambda m: (
            _sort_num(m.layer_id), str(m.owner_designator or ""),
            str(m.record_id or ""), _sort_num(m.x_mil), _sort_num(m.y_mil),
        ),
    )
    silk_limit = 80
    shown_marks = marks[:silk_limit]
    out.append("")
    out.append(
        f"### 4.10 丝印图元几何（共 {len(marks)} 条，展示 {len(shown_marks)} 条；坐标 mm；"
        "丝印层 ID 3=顶层、4=底层）"
    )
    out.append("")
    unknown_w = sum(1 for m in marks if (w := _finite_num(getattr(m, "width_mil", None))) is None or w < 0)
    des_count = sum(1 for m in marks if getattr(m, "is_designator", False))
    silk_note = (
        "> 丝印图元给出中心线折线点列与实际油墨线宽 width（mm）；核对丝印压覆须计入油墨半径（width/2），"
        "闭合轮廓（首尾点重复或 R/CIRCLE）含闭合边，开放折线仅按实际相邻点连线；ARC/CIRCLE 已离散为弦段。"
        f" 本表已包含源文件中 `valueVisible=true` 的器件位号 Designator 文字（标记 `[位号]`，共 {des_count} 条，"
        "其 `text` 即实际绘出的位号字符串，不等同于位号缺失）。"
        "字符串丝印（含位号）列出的点为文字锚点坐标（附 origin/angle 供判读对齐与朝向），非完整字形外接框。"
    )
    if unknown_w:
        silk_note += f" 其中 {unknown_w} 条图元线宽未解析到（标 `未知`），此类图元油墨外沿无法精确核对。"
    out.append(silk_note)
    out.append("")
    if shown_marks:
        for mk in shown_marks:
            raw_pts = list(mk.points) if mk.points else [(mk.x_mil, mk.y_mil)]
            pt_txt = []
            for pt in raw_pts[:8]:
                if isinstance(pt, (tuple, list)) and len(pt) == 2:
                    pt_txt.append(f"({mm(pt[0])},{mm(pt[1])})")
                else:
                    pt_txt.append("(无效点)")
            pts_txt = "→".join(pt_txt)
            if len(raw_pts) > 8:
                pts_txt += f"…（另 {len(raw_pts) - 8} 点）"
            wv = _finite_num(getattr(mk, "width_mil", None))
            w_txt = f"{mm(wv)}mm" if wv is not None and wv >= 0 else "未知"
            kind_label = f"{mk.kind}[位号]" if getattr(mk, "is_designator", False) else mk.kind
            extra_txt = ""
            if getattr(mk, "is_designator", False):
                fs = _finite_num(getattr(mk, "font_size_mil", None))
                fs_txt = f"{mm(fs)}" if fs is not None else "未知"
                extra_txt = f" fontSize={fs_txt}mm origin={mk.origin or '-'} angle={mk.angle_deg:g}°"
            out.append(
                f"- L{mk.layer_id} {mk.record_id or '-'} {kind_label} "
                f"width={w_txt} owner={mk.owner_designator or '-'} text={mk.text or '-'}:{extra_txt} {pts_txt}"
            )
        if len(marks) > silk_limit:
            out.append(f"（丝印仅展示前 {silk_limit} 条；剩余 {len(marks) - silk_limit} 条未展示，不代表不存在）")
    else:
        out.append("- 未解析到丝印图元")

    # 4.11 铜图元网络清单（与网表网络对照）
    def _nets(items: Iterable[Any]) -> str:
        names = sorted({str(getattr(x, "net", "") or "").strip() for x in items} - {""})
        return ", ".join(names) if names else "(无)"

    out.append("")
    out.append("### 4.11 铜图元网络清单（供与 1.2 网表网络对照）")
    out.append("")
    out.append(f"- 走线网络: {_nets(board.tracks)}")
    out.append(f"- 圆弧网络: {_nets(getattr(board, 'arcs', []) or [])}")
    out.append(f"- 过孔网络: {_nets(board.vias)}")
    out.append(f"- 铺铜网络: {_nets(board.pours)}")

    # 4.12 同层异网走线/圆弧-焊盘最小净距实测（含旋转焊盘）
    from .evidence.connectivity import segment_to_segment
    from .evidence.geometry import arc_rect_distance, segment_rect_distance

    pad_items = [
        p for p in board.pads
        if _finite_num(p.x_mil) is not None and _finite_num(p.y_mil) is not None
        and (_finite_num(p.width_mil) or 0.0) > 0 and (_finite_num(p.height_mil) or 0.0) > 0
    ]
    copper_pairs: list[tuple[float, str, str, str, str]] = []
    for t in board.tracks:
        t_vals = [_finite_num(v) for v in (t.x1, t.y1, t.x2, t.y2, t.width_mil)]
        if not getattr(t, "source_geometry_known", True) or any(v is None for v in t_vals):
            continue
        tx1, ty1, tx2, ty2, twidth = t_vals
        half_w = max(twidth, 0.0) / 2.0
        for p in pad_items:
            if p.layer_id != 12 and p.layer_id != t.layer_id:
                continue
            p_net, t_net = (p.net or "").strip(), (t.net or "").strip()
            if p_net and t_net and p_net == t_net:
                continue
            try:
                dist = segment_rect_distance(
                    tx1, ty1, tx2, ty2, p.x_mil, p.y_mil,
                    p.width_mil, p.height_mil, _finite_num(getattr(p, "angle_deg", 0.0)) or 0.0,
                )
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(dist):
                gap = max(0.0, dist - half_w)
                copper_pairs.append((
                    mil_to_mm(gap),
                    f"直线 {t.net or '(空)'} record={t.record_id or '-'} L{t.layer_id} → "
                    f"焊盘 {p.designator}.{p.pin}({p.net or '空'})",
                    t_net, p_net, "走线/圆弧-焊盘",
                ))
    for arc in getattr(board, "arcs", []) or []:
        a_vals = [_finite_num(v) for v in (arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil, arc.angle_deg)]
        if not getattr(arc, "source_geometry_known", True) or any(v is None for v in a_vals):
            continue
        ax1, ay1, ax2, ay2, awidth, aangle = a_vals
        half_w = max(awidth, 0.0) / 2.0
        for p in pad_items:
            if p.layer_id != 12 and p.layer_id != arc.layer_id:
                continue
            p_net, a_net = (p.net or "").strip(), (arc.net or "").strip()
            if p_net and a_net and p_net == a_net:
                continue
            try:
                dist = arc_rect_distance(
                    ax1, ay1, ax2, ay2, aangle,
                    getattr(arc, "arc_type", "DOT"), p.x_mil, p.y_mil,
                    p.width_mil, p.height_mil, _finite_num(getattr(p, "angle_deg", 0.0)) or 0.0,
                )
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(dist):
                gap = max(0.0, dist - half_w)
                copper_pairs.append((
                    mil_to_mm(gap),
                    f"圆弧 {arc.net or '(空)'} record={arc.record_id or '-'} L{arc.layer_id} → "
                    f"焊盘 {p.designator}.{p.pin}({p.net or '空'})",
                    a_net, p_net, "走线/圆弧-焊盘",
                ))
    copper_pairs.sort(key=lambda item: (item[0], item[1]))
    out.append("")
    out.append("### 4.12 同层异网走线/圆弧-焊盘最小净距实测（mm；焊盘按旋转后矩形精确计算）")
    out.append("")
    if copper_pairs:
        out.append("> 净距 = 走线中心线到焊盘边缘距离 − 线宽/2；只统计同层异网对（含通孔焊盘跨层）。")
        out.append("")
        out.append("| 排名 | 最小净距(mm) | 走线/圆弧 → 焊盘 |")
        out.append("|---|---|---|")
        for rank, (gap, label, *_rest) in enumerate(copper_pairs[:8], 1):
            out.append(f"| {rank} | {gap:.4f} | {label} |")
        out.append(f"- 共计算 {len(copper_pairs)} 对；全板最小净距 {copper_pairs[0][0]:.4f} mm（仅覆盖走线/圆弧与焊盘，不含覆铜实际铜皮）。")
    else:
        out.append("- 未找到可计算的同层异网走线-焊盘对")

    # 4.13 同层异网走线交叉与最小线间距（直线段精确计算）
    line_pairs: list[tuple[float, str, str, str, str]] = []
    crossing: list[str] = []
    tracks_geom = [
        t for t in board.tracks
        if getattr(t, "source_geometry_known", True)
        and all(_finite_num(v) is not None for v in (t.x1, t.y1, t.x2, t.y2, t.width_mil))
    ]
    for i, a in enumerate(tracks_geom):
        for b in tracks_geom[i + 1 :]:
            if a.layer_id != b.layer_id or not a.net or not b.net or a.net.strip() == b.net.strip():
                continue
            try:
                d = segment_to_segment(a.x1, a.y1, a.x2, a.y2, b.x1, b.y1, b.x2, b.y2)
                gap = max(0.0, d - (a.width_mil / 2.0 + b.width_mil / 2.0))
            except (TypeError, ValueError, OverflowError):
                continue
            label = (
                f"{a.net}({a.record_id or '-'}) ↔ {b.net}({b.record_id or '-'}) L{a.layer_id}"
            )
            if d <= 1e-6:
                crossing.append(label)
            line_pairs.append((mil_to_mm(gap), label, str(a.net), str(b.net), "走线-走线"))
    line_pairs.sort(key=lambda item: (item[0], item[1]))
    out.append("")
    out.append("### 4.13 同层异网走线交叉与最小线间距（mm；直线段精确计算）")
    out.append("")
    out.append(f"- 同层异网直线走线交叉/接触对: {len(crossing)} 处" + (
        f"（{'; '.join(crossing[:5])}）" if crossing else "（无）"
    ))
    if line_pairs:
        out.append("| 排名 | 线边缘最小间距(mm) | 走线对 |")
        out.append("|---|---|---|")
        for rank, (gap, label, *_rest) in enumerate(line_pairs[:5], 1):
            out.append(f"| {rank} | {gap:.4f} | {label} |")

    # 4.14 同层/跨层可接触异网焊盘两两铜边净距（旋转矩形精确计算）
    from .evidence.geometry import rect_rect_distance

    pp_pairs: list[tuple[float, str, str, str, str]] = []
    for i in range(len(pad_items)):
        for j in range(i + 1, len(pad_items)):
            p1, p2 = pad_items[i], pad_items[j]
            try:
                h1 = float(p1.hole_mil or 0.0)
                h2 = float(p2.hole_mil or 0.0)
            except (TypeError, ValueError):
                continue
            span1 = p1.layer_id == 12 or h1 > 0
            span2 = p2.layer_id == 12 or h2 > 0
            if not span1 and not span2 and p1.layer_id != p2.layer_id:
                continue
            p1_net, p2_net = str(p1.net or "").strip(), str(p2.net or "").strip()
            if p1_net and p1_net == p2_net:
                continue
            a1 = _finite_num(getattr(p1, "angle_deg", 0.0)) or 0.0
            a2 = _finite_num(getattr(p2, "angle_deg", 0.0)) or 0.0
            try:
                dist_mm = mil_to_mm(rect_rect_distance(
                    p1.x_mil, p1.y_mil, p1.width_mil, p1.height_mil, a1,
                    p2.x_mil, p2.y_mil, p2.width_mil, p2.height_mil, a2,
                ))
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(dist_mm):
                continue
            layer_txt = f"L{p1.layer_id}" if p1.layer_id == p2.layer_id else f"跨层L{p1.layer_id}/L{p2.layer_id}"
            label = (
                f"焊盘 {p1.designator}.{p1.pin}({p1_net or '空'}) ↔ "
                f"{p2.designator}.{p2.pin}({p2_net or '空'}) {layer_txt}"
            )
            pp_pairs.append((dist_mm, label, p1_net, p2_net, "焊盘-焊盘"))
    pp_pairs.sort(key=lambda item: (item[0], item[1]))
    out.append("")
    out.append("### 4.14 异网焊盘-焊盘最小铜边净距（mm；旋转矩形精确边缘距离，不含铺铜）")
    out.append("")
    if pp_pairs:
        out.append("> 统计同层异网（含跨层通孔焊盘可接触组合）焊盘对铜边距离，排除同网络且非空网络焊盘对；不引用任何判定阈值。")
        out.append("")
        out.append("| 排名 | 铜边最小净距(mm) | 焊盘对 |")
        out.append("|---|---|---|")
        for rank, (gap, label, *_rest) in enumerate(pp_pairs[:6], 1):
            out.append(f"| {rank} | {gap:.4f} | {label} |")
        out.append(f"- 共计算 {len(pp_pairs)} 对焊盘组合；最小焊盘对净距 {pp_pairs[0][0]:.4f} mm。")
    else:
        out.append("- 未找到可计算的异网焊盘组合")

    # 4.15 按网络对汇总最小铜净距（避免全板 Top-N 掩盖特定高压/异网对的净距）
    netpair_best: dict[tuple[str, str], tuple[float, str, str]] = {}
    for gap, label, n1, n2, kind in list(copper_pairs) + list(line_pairs) + list(pp_pairs):
        if not n1 or not n2 or n1 == n2:
            continue
        key = (n1, n2) if n1 <= n2 else (n2, n1)
        cur = netpair_best.get(key)
        if cur is None or (gap, label) < (cur[0], cur[1]):
            netpair_best[key] = (gap, label, kind)
    np_rows = sorted(
        [(g, f"{k[0]} ↔ {k[1]}", kind, label) for k, (g, label, kind) in netpair_best.items()],
        key=lambda r: (r[0], r[1]),
    )
    out.append("")
    out.append("### 4.15 异网铜净距按网络对最小值汇总（mm；走线/圆弧-焊盘、走线-走线、焊盘-焊盘，不含铺铜实际铜皮）")
    out.append("")
    if np_rows:
        out.append(f"- 共统计 {len(np_rows)} 个有明确网络名的异网网络对，下表展示前 {min(len(np_rows), 50)} 个（按最小净距升序）：")
        out.append("")
        out.append("| 网络对 | 最小铜边净距(mm) | 取得最小值的图元对 | 类型 |")
        out.append("|---|---|---|---|")
        for gap, pair_name, kind, label in np_rows[:50]:
            out.append(f"| {pair_name} | {gap:.4f} | {label} | {kind} |")
        if len(np_rows) > 50:
            out.append(f"（另有 {len(np_rows) - 50} 个净距更大的网络对未逐行列出）")
    else:
        out.append("- 无可按网络对汇总的异网铜对")

    _append_blind_geometry_facts(out, board)


def _digest_cell(value: Any) -> str:
    return _safe_str(value).replace("|", "/").replace("\n", " ").strip()


def _bbox_gap(ax0: float, ay0: float, ax1: float, ay1: float, bx0: float, by0: float, bx1: float, by1: float) -> float:
    return math.hypot(max(0.0, bx0 - ax1, ax0 - bx1), max(0.0, by0 - ay1, ay0 - by1))


def _append_symbol_pin_names_section(out: list[str], case_dir: str, nl: Any) -> None:
    """1.4 符号引脚号与 Pin Name 对照（纯 .esch2 符号定义 + 网表网络事实）。"""
    sch_root = os.path.join(case_dir, "sch")
    files: list[str] = []
    if os.path.isdir(sch_root):
        for root, dirs, names in os.walk(sch_root):
            dirs.sort()
            for name in sorted(names):
                if name.endswith(".esch2"):
                    files.append(os.path.join(root, name))
    files.sort()
    if not files:
        return
    from .evidence.schematic import parse_schematic

    by_des: dict[str, dict[str, str]] = {}
    for path in files[:16]:
        try:
            sch = parse_schematic(path)
        except Exception:
            continue
        for comp in sch.all_components():
            pn = getattr(comp, "pin_names", None)
            if isinstance(pn, dict) and pn and comp.designator not in by_des:
                by_des[comp.designator] = dict(pn)
    if not by_des:
        return
    nl_by_des = {str(c.designator): c for c in nl.components.values()}

    def _pin_sort_key(pin: str) -> tuple[int, int, str]:
        s = str(pin)
        return (0, int(s), s) if s.isdigit() else (1, 0, s)

    rows: list[str] = []
    for des in sorted(by_des):
        comp_nl = nl_by_des.get(des)
        for pin in sorted(by_des[des], key=_pin_sort_key):
            pname = _digest_cell(by_des[des][pin]) or "(空)"
            net = ""
            if comp_nl is not None and isinstance(getattr(comp_nl, "pins", None), dict):
                pobj = comp_nl.pins.get(str(pin))
                net = _digest_cell(getattr(pobj, "net", "") or "")
            rows.append(f"| {_digest_cell(des)} | {pin and _digest_cell(pin)} | {pname} | {_digest_cell(net) or '(空/未在网表)'} |")
    out.append("")
    out.append("### 1.4 符号引脚号与符号引脚名对照（来自 .esch2 符号库 Pin Number / Pin Name 与网表网络）")
    out.append("")
    out.append("> Pin Name 为原理图符号库定义的引脚名称原始字符串（如 `+`、`-`、`GND`、`VOUT`），仅作符号引脚标识事实，不附带极性或功能判定结论。")
    out.append("")
    out.append("| 位号 | 引脚号 | 符号引脚名 Pin Name | 所属网络 |")
    out.append("|---|---|---|---|")
    out.extend(rows[:180])
    if len(rows) > 180:
        out.append(f"（符号引脚共 {len(rows)} 行，仅展示前 180 行，其余未逐行列出）")


def _append_blind_geometry_facts(out: list[str], board: Any) -> None:
    """4.16–4.19 纯几何实测表：不读断言参数、不引用阈值、不输出判定结论。"""
    from .evidence.geometry import point_rect_distance, rect_rect_distance, segment_rect_distance
    from .evidence.reference_plane import (
        extract_pour_copper_paths,
        point_to_pour_paths_distance_mil,
        pour_copper_bbox_mil,
        rotated_rect_to_pour_paths_distance_mil,
        segment_to_pour_paths_distance_mil,
    )

    # ---------------- 4.16 同面器件焊盘外包络 AABB 与包络净距 ----------------
    pad_env_groups: dict[str, list[tuple[float, float, float, float]]] = {}
    comp_side: dict[str, str] = {}
    for des, comp in sorted(getattr(board, "components", {}).items()):
        comp_side[str(des)] = str(getattr(comp, "side", "") or "")
    for p in getattr(board, "pads", []) or []:
        vals = [_finite_num(v) for v in (p.x_mil, p.y_mil, p.width_mil, p.height_mil)]
        if vals[0] is None or vals[1] is None or not vals[2] or not vals[3] or vals[2] <= 0 or vals[3] <= 0:
            continue
        ang = math.radians(_finite_num(getattr(p, "angle_deg", 0.0)) or 0.0)
        ca, sa = abs(math.cos(ang)), abs(math.sin(ang))
        hx = (p.width_mil * ca + p.height_mil * sa) / 2.0
        hy = (p.width_mil * sa + p.height_mil * ca) / 2.0
        des = str(p.designator or "")
        if not des:
            continue
        pad_env_groups.setdefault(des, []).append((p.x_mil - hx, p.y_mil - hy, p.x_mil + hx, p.y_mil + hy))
    env_boxes: list[tuple[str, str, float, float, float, float]] = []
    for des, rects in sorted(pad_env_groups.items()):
        box = (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))
        env_boxes.append((des, comp_side.get(des, ""), *box))
    out.append("")
    out.append("### 4.16 器件焊盘外包络 AABB 与同面两两包络净距（mm；未加任何外扩余量）")
    out.append("")
    if env_boxes:
        out.append("> 每个器件的外包络为其全部有效焊盘（旋转后外接矩形）的轴对齐包围盒 AABB，未加 margin；净距为两 AABB 边界最小距离，重叠记 0.0000。")
        out.append("")
        out.append("| 位号 | 面 | X 范围(mm) | Y 范围(mm) |")
        out.append("|---|---|---|---|")
        for des, side, x0, y0, x1, y1 in env_boxes[:40]:
            out.append(f"| {_digest_cell(des)} | {_digest_cell(side)} | {mil_to_mm(x0):.3f}..{mil_to_mm(x1):.3f} | {mil_to_mm(y0):.3f}..{mil_to_mm(y1):.3f} |")
        pair_gaps: list[tuple[float, str]] = []
        for i in range(len(env_boxes)):
            d1, s1, ax0, ay0, ax1, ay1 = env_boxes[i]
            for j in range(i + 1, len(env_boxes)):
                d2, s2, bx0, by0, bx1, by1 = env_boxes[j]
                if s1 != s2:
                    continue
                g_mm = mil_to_mm(max(0.0, rect_rect_distance(
                    (ax0 + ax1) / 2.0, (ay0 + ay1) / 2.0, ax1 - ax0, ay1 - ay0, 0.0,
                    (bx0 + bx1) / 2.0, (by0 + by1) / 2.0, bx1 - bx0, by1 - by0, 0.0,
                )))
                pair_gaps.append((g_mm, f"{d1}({s1}) ↔ {d2}({s2})"))
        pair_gaps.sort(key=lambda x: (x[0], x[1]))
        if pair_gaps:
            out.append(f"- 同面包络组合共 {len(pair_gaps)} 对，最小包络净距 {pair_gaps[0][0]:.4f} mm；按净距升序前 {min(30, len(pair_gaps))} 对：")
            out.append("")
            out.append("| 器件对（面） | 包络最小净距(mm) |")
            out.append("|---|---|")
            for g_mm, label in pair_gaps[:30]:
                out.append(f"| {_digest_cell(label)} | {g_mm:.4f} |")
    else:
        out.append("- 无可计算外包络的器件焊盘")

    # ---------------- 4.17 同网同层走线端点交汇出射内夹角 ----------------
    groups: dict[tuple[str, int], list[tuple[float, float, float, float, str]]] = {}
    for t in getattr(board, "tracks", []) or []:
        vals = [_finite_num(v) for v in (t.x1, t.y1, t.x2, t.y2)]
        if not getattr(t, "source_geometry_known", True) or any(v is None for v in vals):
            continue
        net = str(t.net or "").strip()
        if not net or type(t.layer_id) is not int:
            continue
        math_hyp = math.hypot(vals[2] - vals[0], vals[3] - vals[1])
        if math_hyp <= 1e-4:
            continue
        groups.setdefault((net, t.layer_id), []).append((vals[0], vals[1], vals[2], vals[3], str(t.record_id or "?")))
    junctions: list[tuple[float, str, int, float, float, str]] = []
    tol_mil = 0.1
    for (net, lid), items in sorted(groups.items()):
        buckets: dict[tuple[int, int], list[tuple[float, float]]] = {}
        clusters: dict[tuple[float, float], list[tuple[int, float, float, str]]] = {}
        for t_idx, (x1, y1, x2, y2, rid) in enumerate(items):
            for (px, py), (rx, ry) in (((x1, y1), (x2 - x1, y2 - y1)), ((x2, y2), (x1 - x2, y1 - y2))):
                cx_cell, cy_cell = int(math.floor(px / 1.0)), int(math.floor(py / 1.0))
                found: tuple[float, float] | None = None
                for ox in (-1, 0, 1):
                    for oy in (-1, 0, 1):
                        for qx, qy in buckets.get((cx_cell + ox, cy_cell + oy), []):
                            if math.hypot(px - qx, py - qy) <= tol_mil:
                                found = (qx, qy)
                                break
                        if found is not None:
                            break
                    if found is not None:
                        break
                key = found if found is not None else (px, py)
                if found is None:
                    buckets.setdefault((cx_cell, cy_cell), []).append(key)
                clusters.setdefault(key, []).append((t_idx, rx, ry, rid))
        for (jx, jy), rays in sorted(clusters.items()):
            uniq: dict[int, tuple[float, float, str]] = {}
            for t_idx, rx, ry, rid in rays:
                uniq.setdefault(t_idx, (rx, ry, rid))
            ulist = list(uniq.values())
            for i in range(len(ulist)):
                for j in range(i + 1, len(ulist)):
                    ax, ay, r1 = ulist[i]
                    bx, by, r2 = ulist[j]
                    na, nb = math.hypot(ax, ay), math.hypot(bx, by)
                    if na <= 1e-9 or nb <= 1e-9:
                        continue
                    cos_v = max(-1.0, min(1.0, (ax * bx + ay * by) / (na * nb)))
                    ang = math.degrees(math.acos(cos_v))
                    junctions.append((ang, net, lid, jx, jy, f"{r1} / {r2}"))
    junctions.sort(key=lambda item: (item[0], item[1], item[5]))
    out.append("")
    out.append("### 4.17 同网同层直线走线端点交汇的出射内夹角（°；端点重合容差 0.1 mil）")
    out.append("")
    out.append(
        "> 内夹角定义：从交汇点出发指向两条线段各自另一端点的**两条出射射线**之间的夹角（0°–180°）。"
        "直行贯通为 180°；45° 布线拐角的行进转向角虽是 45°，但内夹角为 135°；垂直折角为 90°；180° 折返发夹为 0°。"
    )
    out.append("")
    if junctions:
        out.append(f"- 共解析出 {len(junctions)} 对端点交汇，出射内夹角最小值为 {junctions[0][0]:.2f}°（纯几何角度事实）；按角度升序展示前 {min(60, len(junctions))} 对：")
        out.append("")
        out.append("| 交汇点 X,Y(mm) | 网络 | 铜层 | 走线记录对 | 出射内夹角(°) |")
        out.append("|---|---|---|---|---|")
        for ang, net, lid, jx, jy, pair_txt in junctions[:60]:
            out.append(f"| {mil_to_mm(jx):.3f},{mil_to_mm(jy):.3f} | {_digest_cell(net)} | L{lid} | {_digest_cell(pair_txt)} | {ang:.2f} |")
    else:
        out.append("- 未找到端点重合的同网同层走线交汇")

    # ---------------- 4.18 丝印油墨边到同面贴片焊盘铜边最小净距 ----------------
    smd_by_side: dict[int, list[tuple]] = {1: [], 2: []}
    for p in getattr(board, "pads", []) or []:
        vals = [_finite_num(v) for v in (p.x_mil, p.y_mil, p.width_mil, p.height_mil)]
        hm = _finite_num(getattr(p, "hole_mil", 0.0))
        if p.layer_id not in (1, 2) or hm is None or hm > 0:
            continue
        if any(v is None for v in vals) or vals[2] <= 0 or vals[3] <= 0:
            continue
        ang = _finite_num(getattr(p, "angle_deg", 0.0)) or 0.0
        hw, hh = p.width_mil / 2.0, p.height_mil / 2.0
        ext = math.hypot(hw, hh)
        smd_by_side[p.layer_id].append((p, ang, (p.x_mil - ext, p.y_mil - ext, p.x_mil + ext, p.y_mil + ext)))
    silk_rows: list[tuple[float | None, str]] = []
    for mk in sorted(getattr(board, "silk_marks", []) or [], key=lambda m: (str(m.layer_id), str(m.record_id or ""))):
        side = {3: 1, 4: 2}.get(mk.layer_id)
        if side is None:
            continue
        wv = _finite_num(getattr(mk, "width_mil", None))
        label_base = f"L{mk.layer_id} {mk.record_id or '-'} {mk.kind} owner={mk.owner_designator or '-'}"
        pts = list(mk.points) if mk.points else [(mk.x_mil, mk.y_mil)]
        if wv is None or wv < 0 or not pts or any(not isinstance(pt, (tuple, list)) or len(pt) != 2 or _finite_num(pt[0]) is None or _finite_num(pt[1]) is None for pt in pts):
            silk_rows.append((None, f"| {label_base} | 线宽未知或几何非法 | - | - | - |"))
            continue
        half_s = wv / 2.0
        mx0 = min(pt[0] for pt in pts) - half_s
        my0 = min(pt[1] for pt in pts) - half_s
        mx1 = max(pt[0] for pt in pts) + half_s
        my1 = max(pt[1] for pt in pts) + half_s
        pads_side = smd_by_side[side]
        # 先按中心距离排序再用包围盒下界剪枝，结果与全量精确最小值完全一致
        cand_sorted = sorted(pads_side, key=lambda item: math.hypot(item[0].x_mil - (mx0 + mx1) / 2.0, item[0].y_mil - (my0 + my1) / 2.0))
        best_mm: float | None = None
        best_pad = "-"
        computed_pairs = 0
        for p, p_ang, pbox in cand_sorted:
            if best_mm is not None and mil_to_mm(_bbox_gap(mx0, my0, mx1, my1, *pbox)) - mil_to_mm(wv) > best_mm + 1e-9:
                continue
            try:
                d_min = min(point_rect_distance(px, py, p.x_mil, p.y_mil, p.width_mil, p.height_mil, p_ang) for px, py in pts)
                for i in range(len(pts) - 1):
                    d_seg = segment_rect_distance(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], p.x_mil, p.y_mil, p.width_mil, p.height_mil, p_ang)
                    if d_seg < d_min:
                        d_min = d_seg
                ink_mm = mil_to_mm(d_min - half_s)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(ink_mm):
                continue
            computed_pairs += 1
            if best_mm is None or ink_mm < best_mm:
                best_mm = ink_mm
                best_pad = f"{p.designator}.{p.pin}({p.net or '空'})"
        best_txt = f"{best_mm:.4f}" if best_mm is not None else "无可比焊盘"
        silk_rows.append((best_mm, f"| {label_base} | {mil_to_mm(wv):.3f} | {_digest_cell(best_pad)} | {best_txt} | {computed_pairs}/{len(pads_side)} |"))
    silk_rows.sort(key=lambda r: (r[0] is None, r[0] if r[0] is not None else 0.0, r[1]))
    out.append("")
    out.append("### 4.18 丝印油墨边到同面贴片焊盘铜边最小净距（mm；默认不含通孔焊盘，不引用任何 margin 阈值）")
    out.append("")
    valid_silk = [g for g, _ in silk_rows if g is not None]
    if silk_rows:
        out.append("> 油墨边净距 = 丝印折线（含闭合边与弧段弦段）中心线到同面旋转贴片焊盘矩形的最短距离 − 实际线宽 width/2。正值为油墨边尚有净距，0 或负值表示接触/侵入焊盘铜面。按包围盒下界剪枝跳过远端不可能取最小值的焊盘，结果与该丝印同面全部候选焊盘全量比较一致；表中「精算焊盘数」为未经剪枝实际逐点计算数。下表按净距升序（无法计算者列后）。")
        out.append("")
        if valid_silk:
            out.append(f"- 可计算丝印图元 {len(valid_silk)} 条，全部同面贴片焊盘比较后最小油墨边净距为 {min(valid_silk):.4f} mm。")
        out.append("")
        out.append("| 丝印图元 | width(mm) | 最近焊盘 | 最小油墨边净距(mm) | 实际精算焊盘数/该面候选总数 |")
        out.append("|---|---|---|---|---|")
        out.extend(r for _, r in silk_rows[:80])
        if len(silk_rows) > 80:
            out.append(f"（丝印共 {len(silk_rows)} 行，仅展示前 80 行）")
    else:
        out.append("- 未解析到 3/4 层丝印图元")

    # ---------------- 4.19 铺铜实际铜皮与同层异网离散铜图元最小净距 ----------------
    all_copper_layers = set(getattr(board, "copper_layer_ids", None) or {1, 2})
    discrete: list[tuple] = []  # ("pt", net, layers, x, y, r, label) / ("seg", net, layers, x1,y1,x2,y2,half_w,label) / ("rect", net, layers, cx,cy,w,h,ang,label)
    for p in getattr(board, "pads", []) or []:
        vals = [_finite_num(v) for v in (p.x_mil, p.y_mil, p.width_mil, p.height_mil)]
        if any(v is None for v in vals) or vals[2] <= 0 or vals[3] <= 0:
            continue
        net = str(p.net or "").strip()
        if not net:
            continue
        hm = _finite_num(p.hole_mil) or 0.0
        layers = all_copper_layers if (p.layer_id == 12 or hm > 0) else {p.layer_id}
        ang = _finite_num(getattr(p, "angle_deg", 0.0)) or 0.0
        label = f"焊盘 {p.designator}.{p.pin}({net})"
        pr = ("rect", net, layers, p.x_mil, p.y_mil, p.width_mil, p.height_mil, ang, label)
        discrete.append(pr)
    for t in getattr(board, "tracks", []) or []:
        vals = [_finite_num(v) for v in (t.x1, t.y1, t.x2, t.y2, t.width_mil)]
        net = str(t.net or "").strip()
        if not net or any(v is None for v in vals) or vals[4] <= 0 or not getattr(t, "source_geometry_known", True):
            continue
        label = f"走线 {t.record_id or '?'}({net} L{t.layer_id})"
        discrete.append(("seg", net, {t.layer_id}, vals[0], vals[1], vals[2], vals[3], vals[4] / 2.0, label))
    for arc in getattr(board, "arcs", []) or []:
        vals = [_finite_num(v) for v in (arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil, arc.angle_deg)]
        net = str(arc.net or "").strip()
        if not net or any(v is None for v in vals) or vals[4] <= 0:
            continue
        from .evidence.connectivity import sample_arc_segments

        segs = list(sample_arc_segments(arc))
        label = f"铜圆弧 {arc.record_id or '?'}({net} L{arc.layer_id})"
        for sx1, sy1, sx2, sy2 in segs:
            discrete.append(("seg", net, {arc.layer_id}, sx1, sy1, sx2, sy2, vals[4] / 2.0, label))

    # 每个离散图元缓存一个外接盒用于精确下界剪枝
    def _prim_bbox(q: tuple) -> tuple[float, float, float, float]:
        if q[0] == "pt":
            x, y, r = q[3], q[4], q[5]
            return (x - r, y - r, x + r, y + r)
        if q[0] == "seg":
            return (
                min(q[3], q[5]) - q[7], min(q[4], q[6]) - q[7],
                max(q[3], q[5]) + q[7], max(q[4], q[6]) + q[7],
            )
        _, _, _, cx, cy, w, h, ang, _ = q
        a = math.radians(ang)
        hx = (abs(w * math.cos(a)) + abs(h * math.sin(a))) / 2.0
        hy = (abs(w * math.sin(a)) + abs(h * math.cos(a))) / 2.0
        return (cx - hx, cy - hy, cx + hx, cy + hy)

    prim_boxes = [_prim_bbox(q) for q in discrete]
    net_layers_txt: dict[str, set[int]] = {}
    for q in discrete:
        for lid in q[2]:
            net_layers_txt.setdefault(q[1], set()).add(lid)
    layer_dist_txt = "；".join(f"{_digest_cell(k)}→{sorted(v)}" for k, v in sorted(net_layers_txt.items())) or "(无离散铜图元)"

    fp_map = getattr(board, "filled_pours", None)
    fp_map = fp_map if isinstance(fp_map, dict) else {}
    pour_rows: list[tuple[float | None, str]] = []
    for pour in getattr(board, "pours", []) or []:
        p_net = str(pour.net or "").strip()
        lid = getattr(pour, "layer_id", None)
        pname = _digest_cell(f"{pour.name or pour.record_id or '?'}({p_net or '空'} L{lid})")
        fills = fp_map.get(pour.record_id) if pour.record_id else None
        paths = extract_pour_copper_paths(fills) if fills else None
        if not paths:
            pour_rows.append((None, f"| {pname} | - | - | 无有效 POURED 填充 | - |"))
            continue
        try:
            bx0, by0, bx1, by1 = pour_copper_bbox_mil(paths)
        except (TypeError, ValueError, OverflowError):
            pour_rows.append((None, f"| {pname} | - | - | 包络解析异常 | - |"))
            continue
        nets_here = sorted({q[1] for idx, q in enumerate(discrete) if q[1] != p_net and lid in q[2]})
        for n in nets_here:
            idxs = [i for i, q in enumerate(discrete) if q[1] == n and lid in q[2]]
            # 排序后下界剪枝，精确保留最小净距
            idxs.sort(key=lambda i: _bbox_gap(bx0, by0, bx1, by1, *prim_boxes[i]))
            best_mm: float | None = None
            best_label = "-"
            full_cnt = len(idxs)
            evaluated = 0
            for i in idxs:
                q = discrete[i]
                qb = prim_boxes[i]
                deduct = q[5] if q[0] == "pt" else (q[7] if q[0] == "seg" else 0.0)
                if best_mm is not None and mil_to_mm(max(0.0, _bbox_gap(bx0, by0, bx1, by1, *qb) - deduct)) > best_mm + 1e-9:
                    continue
                try:
                    if q[0] == "pt":
                        c = point_to_pour_paths_distance_mil(paths, q[3], q[4]) - q[5]
                    elif q[0] == "seg":
                        c = segment_to_pour_paths_distance_mil(paths, q[3], q[4], q[5], q[6]) - q[7]
                    else:
                        c = rotated_rect_to_pour_paths_distance_mil(paths, q[3], q[4], q[5], q[6], q[7])
                    g_mm = max(0.0, mil_to_mm(c))
                except (TypeError, ValueError, OverflowError):
                    continue
                evaluated += 1
                if best_mm is None or g_mm < best_mm:
                    best_mm = g_mm
                    best_label = q[-1]
            g_txt = f"{best_mm:.4f}" if best_mm is not None else "未知"
            pour_rows.append((best_mm, f"| {pname} | {_digest_cell(n)} | {evaluated}（精算最小值；同层该网络总候选 {full_cnt}） | {g_txt} | {_digest_cell(best_label)} |"))
    pour_rows.sort(key=lambda r: (r[0] is None, r[0] if r[0] is not None else 0.0, r[1]))
    out.append("")
    out.append("### 4.19 铺铜 POURED 实际铜皮与同层异网离散铜图元最小净距（mm；按共享铜层配对）")
    out.append("")
    out.append("> 仅统计与铺铜位于同一铜层的离散铜图元（贴片焊盘按所属层；插件/通孔焊盘按全部铜层；走线/铜圆弧按所在层；不计过孔与无网络铜图元）。剪枝基于包围盒距离下界，精算出的最小值即为所列候选集合的真实最小值，未引用任何安规阈值。")
    out.append("")
    out.append(f"- 各网络离散铜图元所在铜层分布（判断同层接触用）：{layer_dist_txt}")
    out.append("")
    if pour_rows:
        out.append("| 铺铜(网络 层) | 同层异网 | 精算图元数（最小值口径） | 最小铜边净距(mm) | 取得最小值的图元 |")
        out.append("|---|---|---|---|---|")
        out.extend(r for _, r in pour_rows[:80])
        if len(pour_rows) > 80:
            out.append(f"（铺铜-网络组合共 {len(pour_rows)} 行，仅展示前 80 行）")
    else:
        out.append("- 无铺铜与同层异网离散铜图元的组合（或铺铜均无有效 POURED 填充）")


def build_digest(case_dir: str, *, include_track_rule_scope: bool = False) -> str:
    """把案例目录整理成评审员可读的数据摘要。

    **不读 ``assertions.json``**，也不调用引擎求值：摘要里只有工程事实。
    摘要末尾显式列出「未提供的数据」，避免评审员以为遗漏项等于不存在。
    """
    out: list[str] = []
    out.append("# 工程数据摘要")
    out.append("")
    out.append("> 本摘要由导出文件与 PCB 文件解析得到，只含工程事实，不含任何判定结论。")

    # ---------------- 网表 ----------------
    nl_path = _netlist_path(case_dir)
    try:
        nl = load_netlist(nl_path)
    except Exception as exc:
        nl = None
        nl_error = f"网表文件无法解析：{type(exc).__name__}: {_safe_str(exc)}"
    else:
        nl_error = ""
    out.append("")
    out.append(f"## 1. 网表（{os.path.basename(nl_path)}）")
    out.append("")
    if nl is None:
        out.append(f"- {nl_error}")
    else:
        out.append(f"器件 {len(nl.components)} 个，网络 {len(nl.net_names())} 个。")
        out.append("")
        out.append("### 1.1 器件属性（来自器件库属性）")
        out.append("")
        for c in sorted(nl.components.values(), key=lambda x: x.designator):
            out.append(
                f"- {c.designator}: Value={c.value or '(空)'}"
                f" | 库封装={c.supplier_footprint or '(空)'}"
                f" | 立创编号={c.supplier_part or '(空)'}"
                f" | 型号={c.device_name or '(空)'}"
            )
        out.append("")
        out.append("### 1.2 网络成员（位号.引脚号）")
        out.append("")
        for net, members in sorted(nl.net_members().items()):
            joined = ", ".join(f"{d}.{p}" for d, p in members)
            out.append(f"- {net}（{len(members)} 个成员）: {joined}")
        out.append("")
        out.append("### 1.3 悬空引脚（net 为空）")
        out.append("")
        floating = nl.floating_pins()
        if floating:
            for d, p, name in floating:
                out.append(f"- {d}.{p}（引脚名 {name or '无'}）")
        else:
            out.append("- 无")
        if include_track_rule_scope:
            _append_symbol_pin_names_section(out, case_dir, nl)

    # ---------------- BOM ----------------
    bom_path: str | None = None
    try:
        bom_path = _bom_path(case_dir)
    except BaselineError:
        bom_path = None
    out.append("")
    if bom_path:
        out.append(f"## 2. BOM（{os.path.basename(bom_path)}）")
        out.append("")
        try:
            bom = load_bom(bom_path)
        except Exception as exc:
            bom = None
            out.append(f"- BOM 文件无法解析：{type(exc).__name__}: {_safe_str(exc)}")
        if bom is not None:
            if include_track_rule_scope:
                from .evaluators_coverage import _is_dnp_row

                out.append("| 位号 | 值 | 封装 | 立创编号 | 型号 | 数量 | DNP 标记 |")
                out.append("|---|---|---|---|---|---|---|")
                for r in bom:
                    out.append(
                        f"| {r.designator} | {r.value} | {r.footprint} | {r.supplier_part}"
                        f" | {r.manufacturer_part} | {r.quantity} | {'是' if _is_dnp_row(r) else '否'} |"
                    )
            else:
                out.append("| 位号 | 值 | 封装 | 立创编号 | 型号 | 数量 |")
                out.append("|---|---|---|---|---|---|")
                for r in bom:
                    out.append(
                        f"| {r.designator} | {r.value} | {r.footprint} | {r.supplier_part}"
                        f" | {r.manufacturer_part} | {r.quantity} |"
                    )
    else:
        out.append("## 2. BOM")
        out.append("")
        out.append("- 本工程未导出 BOM 文件")

    # ---------------- 贴片坐标 ----------------
    cpl_path: str | None = None
    try:
        cpl_path = _cpl_path(case_dir)
    except BaselineError:
        cpl_path = None
    out.append("")
    if cpl_path:
        out.append(f"## 3. 贴片坐标文件（{os.path.basename(cpl_path)}）")
        out.append("")
        try:
            cpl = load_cpl(cpl_path)
        except Exception as exc:
            cpl = None
            out.append(f"- 贴片坐标文件无法解析：{type(exc).__name__}: {_safe_str(exc)}")
        if cpl is not None:
            out.append("| 位号 | 封装 | Mid X | Mid Y | 层 | 旋转 |")
            out.append("|---|---|---|---|---|---|")
            for r in cpl:
                out.append(
                    f"| {r.designator} | {r.footprint} | {r.mid_x} | {r.mid_y} | {r.layer} | {r.rotation} |"
                )
    else:
        out.append("## 3. 贴片坐标文件")
        out.append("")
        out.append("- 本工程未导出贴片坐标文件")

    # ---------------- PCB ----------------
    pcb_path = _pcb_path(case_dir)
    try:
        board = load_pcb(pcb_path)
    except Exception as exc:
        board = None
        pcb_error = f"PCB 文件无法解析：{type(exc).__name__}: {_safe_str(exc)}"
    else:
        pcb_error = ""
    out.append("")
    out.append(f"## 4. PCB（{os.path.basename(pcb_path)}）")
    out.append("")
    if board is None:
        out.append(f"- {pcb_error}")
        out.append("")
        out.append("- PCB 文件无法解析，板上器件、焊盘、铜层与几何事实未提供")
    else:
        out.append(
            f"- 板框: {board.width_mm:.3f} × {board.height_mm:.3f} mm"
            f"（含弧段: {'是' if board.outline_has_arc else '否'}）"
        )
        out.append(f"- 铜层: {', '.join(str(x) for x in (board.copper_layers or [])) or '(未取到)'}")
        out.append(f"- 器件 {len(board.components)} 个，焊盘 {len(board.pads)} 个，"
                   f"走线 {len(board.tracks)} 段，过孔 {len(board.vias)} 个")
        _ps = getattr(board, "parse_stats", None)
        if _ps is not None:
            out.append(
                f"- PCB 解析统计: 总行 {_ps.lines}，坏头 {_ps.bad_head}，坏体 {_ps.bad_body}，"
                f"空体 {_safe_json(_ps.empty_body, sort_keys=True)}"
                "（坏头/坏体才是解析失败记录；空体为空体墓碑记录，不计入解析失败）"
            )
        if include_track_rule_scope:
            out.append(
                f"- PCB 文档数: {getattr(board, 'doc_count', 0)}，"
                f"板框文档记录: {getattr(board, 'board_doc_records', 0)}"
            )
        rules_map = board.rules if isinstance(board.rules, dict) else {}
        if rules_map:
            out.append("- 设计规则（节选自 PCB 文件）:")
            for key in sorted(rules_map, key=str):
                out.append(f"  - {_safe_str(key)}: {_safe_json(rules_map[key])}")
        if include_track_rule_scope:
            out.append(track_rule_summary(board))
            if board.copper_layer_ids:
                layer_ids_txt = ", ".join(str(lid) for lid in sorted(board.copper_layer_ids, key=str))
                out.append(f"- 启用铜层 ID（layer_ids）: [{layer_ids_txt}]")
            if board.vias:
                holes: list[float] = []
                rings: list[float] = []
                for v in board.vias:
                    h = _finite_num(getattr(v, "hole_mil", None))
                    d = _finite_num(getattr(v, "diameter_mil", None))
                    if h is not None and h > 0:
                        holes.append(h)
                        if d is not None and d > 0:
                            rings.append((d - h) / 2.0)
                if holes and rings:
                    out.append(
                        f"- 过孔几何摘要: 最小孔径 {min(holes) * 0.0254:.3f} mm，"
                        f"最小焊环 {min(rings) * 0.0254:.3f} mm（共 {len(board.vias)} 个过孔）"
                    )
            blind_rules = {
                k: v for k, v in rules_map.items()
                if isinstance(k, str) and k.startswith("BLIND:")
            }
            if blind_rules:
                out.append(f"- 盲埋孔规则（BLIND）: {', '.join(sorted(blind_rules))}")
            arc_nets = sorted({
                str(item.get("net") or "")
                for item in getattr(board, "unmodeled_copper", [])
                if isinstance(item, dict) and item.get("type") == "ARC" and item.get("net")
            })
            if arc_nets:
                out.append(f"- 含未建模弧形走线的网络: {', '.join(arc_nets)}")
            if getattr(board, "arcs", None):
                modeled_arc_nets = sorted({str(a.net) for a in board.arcs if a.net}, key=str)
                out.append(
                    f"- 精确圆弧走线（TPcbArc）: {len(board.arcs)} 段"
                    + (f"，涉及网络 {', '.join(modeled_arc_nets)}" if modeled_arc_nets else "")
                )
            if getattr(board, "plane_layer_ids", None):
                pids = ", ".join(str(lid) for lid in sorted(board.plane_layer_ids, key=str))
                out.append(f"- 内电层 ID（PLANE）: [{pids}]")
            if getattr(board, "keepouts", None):
                ko_names = [ko.name or ko.record_id or "PROHIBIT" for ko in board.keepouts]
                out.append(f"- 禁布区（PROHIBIT REGION）: {len(board.keepouts)} 个（{', '.join(ko_names[:8])}）")
            if getattr(board, "silk_marks", None):
                out.append(f"- 丝印标记图元: {len(board.silk_marks)} 条")
        out.append("")
        out.append("### 4.1 板上器件（坐标为 mm；板上封装取自 PCB 实际分配的封装）")
        out.append("")
        out.append("| 位号 | X | Y | 面 | 旋转(°) | 板上封装 |")
        out.append("|---|---|---|---|---|---|")
        for d in sorted(board.components, key=str):
            comp = board.components[d]
            fp = board.footprint_names.get(comp.footprint_uuid, "(未取到)")
            ang = _finite_num(getattr(comp, "angle", 0.0))
            ang_txt = f"{ang:g}" if ang is not None else "未知"
            out.append(
                f"| {d} | {comp.x_mm:.3f} | {comp.y_mm:.3f} | {comp.side} "
                f"| {ang_txt} | {fp} |"
            )
        # 封装 UUID 原始映射（供核对 MPN 与封装 UUID 成对要求，纯文件字段）
        fp_groups: dict[str, list[str]] = {}
        for d in sorted(board.components, key=str):
            comp = board.components[d]
            fp_groups.setdefault(str(comp.footprint_uuid or ""), []).append(str(d))
        if fp_groups:
            out.append("- 封装文档 UUID 对照（`footprint_uuid` → 板上封装文档名；使用位号）：")
            for fuuid in sorted(fp_groups):
                sample_des = fp_groups[fuuid]
                des_txt = ", ".join(sample_des[:16]) + (f" 等共 {len(sample_des)} 个" if len(sample_des) > 16 else "")
                fp_name = board.footprint_names.get(fuuid, "(未取到)")
                out.append(f"  - `{fuuid or '(空)'}` → {fp_name}；位号：{des_txt}")
        out.append("")
        out.append("### 4.2 板上焊盘网络（位号.引脚号=网络）")
        out.append("")
        pad_by_des: dict[str, list[str]] = {}
        for p in board.pads:
            pad_by_des.setdefault(str(p.designator or ""), []).append(f"{p.pin}={p.net or '(空)'}")
        for d in sorted(pad_by_des):
            out.append(f"- {d}: " + ", ".join(sorted(pad_by_des[d])))

        out.append("")
        out.append("### 4.3 各网络铜（走线段数 / 线宽 mil / 过孔数）")
        out.append("")
        widths = board.track_widths()
        nets = sorted(set(widths) | {v.net for v in board.vias if v.net}, key=str)
        if nets:
            for net in nets:
                ws = sorted({
                    f for f in (_finite_num(w) for w in widths.get(net, [])) if f is not None
                })
                wtxt = ", ".join(f"{w:g}" for w in ws) if ws else "(无走线)"
                out.append(f"- {net}: 走线 {len(board.tracks_of(net))} 段，线宽 {wtxt}，"
                           f"过孔 {len(board.vias_of(net))} 个")
        else:
            out.append("- 未取到任何走线或过孔记录")

        if board.pours:
            out.append("")
            out.append("### 4.4 覆铜（边框清单 + POURED 裁剪后实际铜皮摘要）")
            out.append("")
            from .evidence.reference_plane import (
                extract_pour_copper_paths,
                point_to_pour_copper_distance_mil,
                pour_copper_bbox_mil,
            )

            fp_map = board.filled_pours if isinstance(getattr(board, "filled_pours", None), dict) else {}
            pour_valid_paths: dict[str, list] = {}
            pour_order: list[str] = []
            for p in board.pours:
                key = f"{p.record_id or ''}|{p.name or ''}|{p.layer_id}"
                pour_order.append(key)
                out.append(f"- 网络 {p.net or '(空)'}，层 {p.layer_id}，名称 {p.name or '(无)'}")
                fills = fp_map.get(p.record_id) if p.record_id else None
                paths = extract_pour_copper_paths(fills) if fills else None
                if paths is None or not paths:
                    out.append("  - POURED 实际铜皮：未取到有效填充记录（仅知覆铜边框，不能据此推断实际铜皮不存在）")
                    continue
                try:
                    bx0, by0, bx1, by1 = pour_copper_bbox_mil(paths)
                except (TypeError, ValueError, OverflowError):
                    out.append("  - POURED 实际铜皮：填充记录解析受限，包络无法计算")
                    continue
                pour_valid_paths[key] = paths
                out.append(
                    f"  - POURED 实际铜皮（正铜 `fill=true`）：{len(paths)} 个铜皮孤岛，"
                    f"总包络 X {mil_to_mm(bx0):.3f}..{mil_to_mm(bx1):.3f} mm、"
                    f"Y {mil_to_mm(by0):.3f}..{mil_to_mm(by1):.3f} mm（非仅边框）"
                )
                out.append(
                    "  - 包络说明：总包络只是外接矩形范围，内部含避让挖空与孔环时可能出现大片无铜区，"
                    "不能按「包络覆盖某区域」推断该区域被实心铜皮覆盖。"
                )

            # 大钻孔（孔径 >=60 mil≈1.524 mm，覆盖 M2/M2.5/M3 等机械安装孔）孔心到各铺铜实际铜边的解析净距
            big_holes = []
            seen_hole_xy: set[tuple[float, float]] = set()
            for pad in sorted(board.pads, key=lambda x: (str(x.designator or ""), str(x.pin or ""))):
                hm = _finite_num(getattr(pad, "hole_mil", None))
                px, py = _finite_num(pad.x_mil), _finite_num(pad.y_mil)
                if hm is None or hm < 60.0 or px is None or py is None:
                    continue
                if (px, py) in seen_hole_xy:
                    continue
                seen_hole_xy.add((px, py))
                big_holes.append((pad, hm, px, py))
            if big_holes and pour_order:
                out.append("")
                out.append("钻孔孔心到各铺铜 POURED 实际铜皮边界的最近距离（纯几何解析距离，不含判定阈值）：")
                out.append("")
                out.append("> 孔心落在铺铜铜皮上（不含内孔挖空区）记 `0.0000 mm`；半径 R 的净空圆与某铺铜实际铜皮重叠，当且仅当该表距离 `<= R`。"
                           "位于内孔挖空（无铜区）内的孔心，其距离为该点到内孔铜边的正距离。")
                out.append("")
                hdr_keys = pour_order[:6]
                out.append("| 钻孔（位号.引脚） | 孔心 X,Y (mm) | 孔径(mm) | " + " | ".join(
                    f"{k.split('|')[1] or k.split('|')[0]}(L{k.split('|')[2]}) 铜边距离" for k in hdr_keys
                ) + " |")
                out.append("|---|---|---|" + "---|" * len(hdr_keys))
                for pad, hm, px, py in big_holes[:12]:
                    cells = []
                    for k in hdr_keys:
                        paths = pour_valid_paths.get(k)
                        if paths is None:
                            cells.append("未知")
                            continue
                        best_d = None
                        for p_path in paths:
                            try:
                                d_m = point_to_pour_copper_distance_mil(px, py, p_path)
                            except (TypeError, ValueError, OverflowError):
                                best_d = None
                                break
                            if best_d is None or d_m < best_d:
                                best_d = d_m
                        cells.append(f"{mil_to_mm(best_d):.4f}" if best_d is not None else "未知")
                    out.append(
                        f"| {pad.designator}.{pad.pin} | {mil_to_mm(px):.3f},{mil_to_mm(py):.3f} "
                        f"| {mil_to_mm(hm):.3f} | " + " | ".join(cells) + " |"
                    )
            out.append("")
            out.append(
                f"- 铺铜实际铜皮摘要覆盖情况：{len(pour_valid_paths)}/{len(board.pours)} 个铺铜已解析出正铜填充；"
                f"未建模铜图元记录 {len(getattr(board, 'unmodeled_copper', []) or [])} 条。"
            )

        if include_track_rule_scope and board.vias and (
            len(board.copper_layers) > 2
            or any((v.rule_name or "").strip() for v in board.vias)
        ):
            from .evidence.via_layers import load_via_layers

            try:
                layout = load_via_layers(board)
            except Exception:
                layout = None
            # 优先列出盲埋孔与信号过孔，最多展示 60 个，避免超大板摘要膨胀
            vias_sorted = sorted(
                board.vias,
                key=lambda v: (
                    0 if (v.rule_name or "").strip() else 1,
                    0 if (v.net or "").upper() not in ("GND", "VCC", "3V3", "5V", "VDD", "VSS") else 1,
                    str(v.net or ""),
                    str(v.record_id or ""),
                ),
            )
            shown = vias_sorted[:60]
            out.append("")
            out.append(
                f"### 4.5 过孔明细（共 {len(board.vias)} 个，展示 {len(shown)} 个；"
                "可供 pcb_via_stub_max / pcb_return_via_proximity 引用 via_ids）"
            )
            out.append("")
            out.append("| via_id | 网络 | X(mm) | Y(mm) | 孔/外径(mm) | 规则 | 钻孔跨层 |")
            out.append("|---|---|---|---|---|---|---|")

            def _via_mm(value: Any) -> str:
                f = _finite_num(value)
                return f"{mil_to_mm(f):.3f}" if f is not None else "未知"

            for v in shown:
                span: tuple[int, int] | None = None
                if layout is not None:
                    try:
                        span = layout.drill_span(v)
                    except Exception:
                        span = None
                span_txt = f"{span[0]}..{span[1]}" if span else "未知"
                out.append(
                    f"| {v.record_id or '(无ID)'} | {v.net or '(空)'} | {_via_mm(v.x_mil)} "
                    f"| {_via_mm(v.y_mil)} | {_via_mm(v.hole_mil)}/{_via_mm(v.diameter_mil)} "
                    f"| {v.rule_name or 'THROUGH'} | {span_txt} |"
                )

        if include_track_rule_scope:
            _append_pcb_geometry_sections(out, board)

    # ---------------- 生产文件 ----------------
    out.append("")
    out.append("## 5. 生产文件")
    out.append("")
    out.append("| 文件 | 大小（字节） | 文件头校验 |")
    out.append("|---|---|---|")
    prod_items: list[tuple[str, str]] = [(nl_path, "json")]
    if bom_path:
        prod_items.append((bom_path, "zip"))
    if cpl_path:
        prod_items.append((cpl_path, "zip"))
    for path, kind in prod_items:
        try:
            with open(path, "rb") as f:
                head = f.read(64)
            if kind == "json":
                ok = head.lstrip(b" \t\r\n")[:1] == b"{"
                label = "JSON 起始" + ("正常" if ok else "异常（" + head[:4].hex() + "）")
            else:
                ok, magic = check_file_magic(path)
                label = "ZIP 魔数" + ("正常" if ok else "异常（" + magic + "）")
            out.append(f"| {os.path.basename(path)} | {os.path.getsize(path)} | {label} |")
        except OSError as exc:
            out.append(
                f"| {os.path.basename(path)} | - | 无法读取（{type(exc).__name__}: {_safe_str(exc)}） |"
            )
    gerber_path: str | None = None
    try:
        gerber_path = _gerber_path(case_dir)
    except BaselineError:
        gerber_path = None
    if gerber_path:
        try:
            g = inspect_gerber(gerber_path)
        except OSError as exc:
            out.append("")
            out.append(
                f"| {os.path.basename(gerber_path)} | - | "
                f"无法读取（{type(exc).__name__}: {_safe_str(exc)}） |"
            )
        else:
            out.append(f"| {os.path.basename(gerber_path)} | {g.size_bytes} | "
                       f"ZIP 魔数{'正常' if g.magic_ok else '异常'} |")
            out.append("")
            out.append(f"Gerber 压缩包条目（{g.entry_count} 个）: {', '.join(g.entries) if g.entries else '(无法读取)'}")
            if g.entry_sizes:
                out.append("")
                out.append("Gerber 各条目字节数:")
                for name in sorted(g.entry_sizes):
                    out.append(f"- {name}: {g.entry_sizes[name]} 字节")
    else:
        out.append("")
        out.append("Gerber 压缩包: 本工程未导出")

    # ---------------- 离线器件快照（存在时才输出，保证无快照案例摘要逐字节不变） ----------------
    from .evidence.snapshot_digest import render_offline_snapshots_facts

    snap_text, _has_supply, has_datasheet, _has_spice = render_offline_snapshots_facts(case_dir)
    if snap_text:
        out.append("")
        out.append(snap_text.rstrip())

    # ---------------- 运行时归档事实（存在时才输出，保证无运行时证据案例摘要逐字节不变） ----------------
    from .evidence.runtime_digest import render_runtime_facts

    rt_text, has_drc_rt, has_erc_rt, _has_rt_any = render_runtime_facts(case_dir)
    if rt_text:
        out.append("")
        out.append(rt_text.rstrip())

    # ---------------- 未提供的数据 ----------------
    out.append("")
    out.append("## 6. 本摘要未提供的数据（不得据此认为其不存在）")
    out.append("")
    out.append("- 原理图图页与图页坐标")
    if not (has_drc_rt and has_erc_rt):
        out.append("- ERC / DRC 检查报告")
    pour_copper_partial = False
    if board is not None and getattr(board, "pours", None):
        from .evidence.reference_plane import extract_pour_copper_paths, pour_copper_bbox_mil

        fp_map = board.filled_pours if isinstance(getattr(board, "filled_pours", None), dict) else {}
        ok_cnt = 0
        for p in board.pours:
            fills = fp_map.get(p.record_id) if p.record_id else None
            paths = extract_pour_copper_paths(fills) if fills else None
            if paths:
                try:
                    pour_copper_bbox_mil(paths)
                    ok_cnt += 1
                except (TypeError, ValueError, OverflowError):
                    pass
        pour_copper_partial = ok_cnt == len(board.pours)
    if pour_copper_partial:
        out.append("- 覆铜实际铜皮的完整逐顶点坐标与自由铜皮间距全矩阵（4.4 已给出孤岛数、总包络及大钻孔孔心铜边距离；4.19 另给铺铜与同层异网离散铜图元最小净距）")
    else:
        out.append("- 覆铜裁剪后的实际铜皮几何（只给了边框或仅部分铺铜可解析，详见 4.4）")
    if not has_datasheet:
        out.append("- 器件数据手册内容")

    return _safe_str("\n".join(out) + "\n")


def digest_fingerprint(digest: str) -> str:
    return hashlib.sha256(_safe_str(digest).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# 提示词
# --------------------------------------------------------------------------


def build_messages(intent: str, digest: str) -> list[dict[str, str]]:
    user = (
        "## 设计意图\n\n"
        + redact_outbound_text(_safe_str(intent).strip())
        + "\n\n## 工程数据摘要\n\n"
        + redact_outbound_text(_safe_str(digest).strip())
        + "\n\n请按系统提示的 JSON 格式输出你发现的问题列表。"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def prompt_fingerprint() -> str:
    """提示词版本指纹：系统提示 + 输出格式约定。"""
    return hashlib.sha256(
        (PROMPT_VERSION + "\n" + SYSTEM_PROMPT).encode("utf-8")
    ).hexdigest()[:16]


# --------------------------------------------------------------------------
# 解析评审员输出
# --------------------------------------------------------------------------


def _strip_fence(text: str) -> str:
    """剥离 Markdown 代码围栏，兼容反引号/波浪线、说明文字与单行围栏。"""
    t = text.strip()
    if not t:
        return t
    lines = t.splitlines()
    start_idx = None
    marker_char = ""
    marker_len = 0
    open_rest = ""
    for idx, line in enumerate(lines):
        s = line.strip()
        for ch in ("`", "~"):
            # 兼容「说明文字 ```json」同行围栏（排除 rest 为空的纯闭合围栏行被误当开栏）；
            # 行首围栏判定与旧版完全一致，行内仅在围栏后带语言标记时认定为起始围栏。
            pos = s.find(ch * 3)
            while pos != -1:
                j = pos + 3
                while j < len(s) and s[j] == ch:
                    j += 1
                rest = s[j:].strip()
                if pos == 0 or (rest and re.fullmatch(r"[A-Za-z0-9_+-]+", rest)):
                    start_idx = idx
                    marker_char = ch
                    marker_len = j - pos
                    open_rest = rest
                    break
                next_pos = s.find(ch * 3, pos + 3)
                if next_pos == -1:
                    break
                pos = next_pos
            if start_idx is not None:
                break
        if start_idx is not None:
            break
    if start_idx is None:
        return t

    if open_rest and not re.fullmatch(r"[A-Za-z0-9_+-]+", open_rest):
        # 单行围栏或开栏同行内容：```json {...}``` / ~~~json {...}~~~。
        payload = re.sub(r"^[A-Za-z0-9_+-]+\s+", "", open_rest)
        payload = re.sub(
            re.escape(marker_char) + r"{" + str(marker_len) + r",}\s*$", "", payload
        ).strip()
        return payload

    body: list[str] = []
    closing = re.compile(re.escape(marker_char) + r"{" + str(marker_len) + r",}[ \t]*$")
    for line in lines[start_idx + 1 :]:
        stripped = line.rstrip()
        m = closing.search(stripped)
        if m:
            prefix = stripped[: m.start()]
            if prefix.strip():
                body.append(prefix.rstrip())
            break
        body.append(line)
    return "\n".join(body).strip()


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_str(k)!r}")
        out[k] = v
    return out


def parse_findings(text: str) -> list[dict[str, str]]:
    """解析评审员输出。接受 ``{"findings": [...]}`` 或裸数组。"""
    if not isinstance(text, str) or not text.strip():
        raise BaselineParseError("评审员输出为空")

    t_no_think = strip_think_blocks(text)
    raw = _strip_fence(t_no_think)
    if not raw:
        raise BaselineParseError("评审员输出剥离 <think> 思维链后为空（疑似推理预算耗尽截断）")
    try:
        data = json.loads(raw, object_pairs_hook=_unique_json_fields)
    except (ValueError, RecursionError) as exc:
        # ValueError 同时覆盖 JSONDecodeError 与 Python 的整数位数上限；
        # RecursionError 覆盖病态深层嵌套，二者都必须转成可重试的解析失败。
        raise BaselineParseError(f"评审员输出不是合法 JSON：{_safe_str(exc)}") from exc

    if isinstance(data, dict):
        items = data.get("findings")
    else:
        items = data
    if not isinstance(items, list):
        raise BaselineParseError("评审员输出缺少 findings 数组")

    out: list[dict[str, str]] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise BaselineParseError(f"findings[{i}] 不是对象")
        for field_name in ("designator", "issue", "evidence"):
            value = item.get(field_name)
            if value is not None and not isinstance(value, str):
                raise BaselineParseError(f"findings[{i}].{field_name} 必须是字符串")
        designator = (item.get("designator") or "").strip()
        issue = (item.get("issue") or "").strip()
        evidence = (item.get("evidence") or "").strip()
        if not issue:
            raise BaselineParseError(f"findings[{i}] 缺少 issue")
        out.append(
            {
                "designator": _safe_str(designator),
                "issue": _safe_str(issue),
                "evidence": _safe_str(evidence),
            }
        )
    return out


# --------------------------------------------------------------------------
# 签名与打分
# --------------------------------------------------------------------------


def load_signatures(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise BaselineError(f"签名文件不可读: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BaselineError(f"签名文件顶层必须是 JSON 对象: {path}")
    for key in ("case", "injected", "known_real"):
        if key not in data:
            raise BaselineError(f"签名文件缺少字段 {key}: {path}")
    if not isinstance(data.get("case"), str) or not data["case"].strip():
        raise BaselineError(f"签名文件 case 必须是非空字符串: {path}")
    if "control" in data and (
        not isinstance(data["control"], str) or not data["control"].strip()
    ):
        raise BaselineError(f"签名文件 control 必须是非空字符串: {path}")
    for group in ("injected", "known_real"):
        entries = data.get(group)
        if not isinstance(entries, dict):
            raise BaselineError(f"签名 {group} 必须是对象: {path}")
        for sid, sig in entries.items():
            if not isinstance(sig, dict):
                raise BaselineError(f"签名 {group}.{sid} 不是对象")
            kws = sig.get("keywords_any")
            if (
                not isinstance(kws, list)
                or not kws
                or not all(isinstance(k, str) and k.strip() for k in kws)
            ):
                raise BaselineError(f"签名 {group}.{sid} 缺少 keywords_any 或含非字符串/空项")
            designators = sig.get("designators")
            if designators is not None and (
                not isinstance(designators, list)
                or not all(isinstance(d, str) and d.strip() for d in designators)
            ):
                raise BaselineError(f"签名 {group}.{sid} 的 designators 必须是非空字符串列表")
    return data


def control_defect_id(signatures: dict[str, Any]) -> str:
    """对照组的缺陷编号；签名文件未声明时沿用历史默认 D00。"""
    raw = signatures.get("control")
    return raw.strip() if isinstance(raw, str) and raw.strip() else "D00"


def finding_text(finding: dict[str, str]) -> str:
    return " ".join(
        [
            str(finding.get("designator", "")),
            str(finding.get("issue", "")),
            str(finding.get("evidence", "")),
        ]
    )


def match_signature(text: str, sig: dict[str, Any]) -> bool:
    """签名命中规则：位号任一命中（若签名给了位号）且关键词任一命中。"""
    low = text.lower()
    designators = [str(d).strip() for d in (sig.get("designators") or []) if str(d).strip()]
    # 位号必须按完整 token 匹配，避免 R8 命中 R80/R8A 之类的误报。
    if designators and not any(
        re.search(rf"(?<![a-z0-9]){re.escape(d.lower())}(?![a-z0-9])", low)
        for d in designators
    ):
        return False
    keywords = [str(k) for k in (sig.get("keywords_any") or []) if str(k).strip()]
    return any(k.lower() in low for k in keywords)


def score_findings(
    findings: list[dict[str, str]],
    signatures: dict[str, Any],
    *,
    control: bool,
    defect_id: str | None = None,
) -> dict[str, Any]:
    """按签名规则打分。

    只把**本变体实际注入的那个缺陷**计入检出：其它注入缺陷的签名即使被命中，
    也只作为参考信息记录（避免「报了别的缺陷就算检出」的虚高）。

    「未覆盖报告」（unmatched）= 既没命中本变体注入的缺陷、也没命中任何已知真实违反的条目。
    **命中其它注入缺陷的签名不构成豁免**：一个变体只注入一种缺陷，
    报出别的缺陷的样子同样是没有依据的报告（早期版本把它排除在外，
    会让对照组的误报数被低估，已修正并由测试锁住）。
    """
    injected = signatures.get("injected") or {}
    known = signatures.get("known_real") or {}
    target = injected.get(defect_id) if (defect_id and not control) else None

    matched_target: list[int] = []
    matched_known: dict[str, list[int]] = {}
    matched_other: dict[str, list[int]] = {}
    unmatched: list[dict[str, Any]] = []

    for idx, f in enumerate(findings):
        text = finding_text(f)
        hit_target = target is not None and match_signature(text, target)
        if hit_target:
            matched_target.append(idx)
        kn = [sid for sid, sig in known.items() if match_signature(text, sig)]
        for sid in kn:
            matched_known.setdefault(sid, []).append(idx)
        other = [
            sid
            for sid, sig in injected.items()
            if sid != defect_id and match_signature(text, sig)
        ]
        for sid in other:
            matched_other.setdefault(sid, []).append(idx)

        if not hit_target and not kn:
            unmatched.append(
                {
                    "index": idx,
                    "designator": f.get("designator", ""),
                    "issue": f.get("issue", ""),
                }
            )

    return {
        "n_findings": len(findings),
        "target_defect": defect_id if target is not None else None,
        "matched_target": matched_target,
        "matched_known": matched_known,
        "matched_other_injected": matched_other,
        "unmatched": unmatched,
        "detected": bool(matched_target),
        # 误报只在对照组统计：未命中任何已知真实违反签名的条目
        "false_positives": len(unmatched) if control else None,
        "known_real_recall": len(matched_known) if control else None,
    }


# --------------------------------------------------------------------------
# 变体与摘要
# --------------------------------------------------------------------------


@dataclass
class VariantDigest:
    defect_id: str
    name: str
    layer: str
    description: str
    case_dir: str
    digest: str
    digest_sha256: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "defect_id": self.defect_id,
            "name": self.name,
            "layer": self.layer,
            "description": self.description,
            "digest_sha256": self.digest_sha256,
            "digest_chars": len(self.digest),
            "error": self.error,
        }


def build_variant_digests(
    src_case: str,
    work_dir: str,
    *,
    keep: bool = False,
    defects: Iterable[Defect] | None = None,
) -> list[VariantDigest]:
    """为每个注入缺陷生成变体与数据摘要。源案例只读。"""
    os.makedirs(work_dir, exist_ok=True)
    items = list(defects) if defects is not None else defects_for(src_case)
    out: list[VariantDigest] = []

    for d in items:
        dst = os.path.join(work_dir, f"variant-{d.id}")
        try:
            make_variant(src_case, dst, d)
            digest = build_digest(dst)
        except (InjectionError, BaselineError, OSError, ValueError) as exc:
            out.append(
                VariantDigest(
                    defect_id=d.id,
                    name=d.name,
                    layer=d.layer,
                    description=d.description,
                    case_dir=dst,
                    digest="",
                    digest_sha256="",
                    error=f"{type(exc).__name__}: {_safe_str(exc)}",
                )
            )
            # 只清理确实由本工具生成的变体；若 dst 是拒绝覆盖的外部目录，绝不能顺手删掉。
            if not keep and is_generated_variant_dir(dst, d.id):
                shutil.rmtree(dst, ignore_errors=True)
            continue

        out.append(
            VariantDigest(
                defect_id=d.id,
                name=d.name,
                layer=d.layer,
                description=d.description,
                case_dir=dst,
                digest=digest,
                digest_sha256=digest_fingerprint(digest),
            )
        )

        if not keep and os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)

    return out


# --------------------------------------------------------------------------
# 单模型自查基线
# --------------------------------------------------------------------------


def _read_intent_text(src_case: str, intent_file: str | None = None) -> str:
    path = intent_file or os.path.join(src_case, "intent.md")
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise BaselineError(f"设计意图文件不可读: {path}: {exc}") from exc


def _normalize_baseline_models(models: Iterable[Any]) -> list[tuple[str, str]]:
    """校验并规范化 ``(provider, model)`` 列表，拒绝重复项与非二元组脏输入。

    重复模型会让 ``summarize`` 的 ``detected`` 重复累加导致检出率虚高甚至 >1，
    也会让 ``render_report`` 的 ``by_name`` 字典互相覆盖，因此在入口处直接拒绝。
    """
    if models is None or isinstance(models, (str, bytes)):
        raise BaselineError("models 必须是 (provider, model) 二元组列表")
    try:
        items = list(models)
    except TypeError as exc:
        raise BaselineError("models 必须是可迭代的 (provider, model) 序列") from exc
    if not items:
        raise BaselineError("models 不能为空：至少需要一个 (provider, model)")
    norm: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, (str, bytes)) or not isinstance(item, (tuple, list)) or len(item) != 2:
            raise BaselineError(f"每个模型必须是 (provider, model) 二元组，实际 {item!r}")
        p_raw, m_raw = item
        if not isinstance(p_raw, str) or not isinstance(m_raw, str):
            raise BaselineError(f"provider 与 model 必须是字符串，实际 {item!r}")
        p, m = p_raw.strip(), m_raw.strip()
        if not p or not m:
            raise BaselineError(f"provider 与 model 不能为空字符串，实际 {item!r}")
        rname = f"{p}/{m}"
        if rname in seen:
            raise BaselineError(f"models 中存在重复模型 {rname}（重复会导致检出计数虚增）")
        seen.add(rname)
        norm.append((p, m))
    return norm


def run_single_model_baseline(
    src_case: str,
    sig_path: str,
    models: list[tuple[str, str]],
    *,
    call: Callable[..., Any],
    work_dir: str,
    keep: bool = False,
    timeout: float = 180.0,
    max_tokens: int = 4096,
    intent_file: str | None = None,
    max_calls: int = 0,
    retries: int = 0,
    retry_delay: float = 2.0,
    resume_from: dict[str, Any] | None = None,
    on_update: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """跑「单模型自查」基线。

    每个模型独立构成一条基线（单模型自查的定义就是**只有一个模型**在看），
    不做多模型汇总，也不参考引擎判定。

    离线稳健性契约（全部可选参数向后兼容，缺省保持单次跑完语义）：
    - ``max_calls``：本轮累计发起的 ``call`` 调用次数硬上限（含重试；``0`` 表示不限）。
      内置 ``chat`` 通道强制 ``transport_retries=0``，确保每次 ``call`` 至多 1 次 HTTP POST，
      实际外呼次数绝不因环境变量 ``ASSERTBOARD_LLM_RETRIES`` 放大。预算耗尽后未执行槽位
      记 ``skipped_reason="budget_exhausted"`` 且 ``attempts=0``，不再发起 ``call``。
    - ``retries`` / ``retry_delay``：单个槽位遇到瞬态异常（5xx/超时/429）时的额外重试次数
      与退避秒数（429 响应若带 ``Retry-After`` 则取较大值并封顶 60s）。欠费（``quota``）、
      鉴权/模型不存在/上下文超限等不可重试错误立即终止重试；其中欠费与 401/模型级致命错误
      分别触发该模型后续槽位的 ``quota_exhausted`` / ``request_fatal`` 跳过，绝不影响其他模型。
    - ``resume_from``：先前归档的基线结果字典。只有 ``prompt_fingerprint`` 与当前一致、
      且先前槽位 ``ok``（无 ``error``、无 ``skipped_reason``、``findings`` 为列表）且
      ``digest_sha256`` 与本轮变体摘要完全相同的槽位才复用（标 ``reused=True``、``attempts=0``，
      并**按当前签名规则重新打分**，因此签名修订不会复用旧分数）；其余槽位一律重新调用。
    - ``on_update``：每完成一个变体（含变体构建失败记录）回调一次当前 ``study``（其中
      ``summary`` 已同步刷新）。供上层做增量检查点落盘，进程中断时已完成变体不丢失；
      回调自身抛 ``OSError``/``ValueError`` 时包装为 ``BaselineError``，绝不静默丢检查点。
    - 安全与可序列化：所有落盘错误文本经 ``redact_secrets`` 脱敏，``usage`` 经 ``sanitize_usage``
      清洗非有限数值，可直接 ``json.dumps(..., allow_nan=False)``。
    - ``study["real_model_calls"]`` 沿用历史定义：本轮 ``call`` **正常返回（未抛异常）**的次数
      （含响应解析失败但 HTTP 返回的情况）；本轮发起的总 ``call`` 尝试次数另记于 ``call_attempts``。
    """
    norm_models = _normalize_baseline_models(models)
    if not callable(call):
        raise BaselineError("call 必须是可调用的模型调用函数")
    for pname, pval in (("src_case", src_case), ("sig_path", sig_path), ("work_dir", work_dir)):
        if not isinstance(pval, (str, os.PathLike)) or not str(pval).strip():
            raise BaselineError(f"{pname} 必须是非空路径字符串或路径对象，实际类型 {type(pval).__name__}")
    src_case = os.fspath(src_case)
    sig_path = os.fspath(sig_path)
    work_dir = os.fspath(work_dir)
    if intent_file is not None:
        if not isinstance(intent_file, (str, os.PathLike)) or not str(intent_file).strip():
            raise BaselineError(
                f"intent_file 必须是非空路径或 None，实际类型 {type(intent_file).__name__}"
            )
        intent_file = os.fspath(intent_file)
    if type(max_calls) is not int or max_calls < 0:
        raise BaselineError(f"max_calls 必须是非负整数（0 表示不限），实际 {max_calls!r}")
    if type(retries) is not int or not (0 <= retries <= 10):
        raise BaselineError(f"retries 必须是 0~10 的整数，实际 {retries!r}")
    if isinstance(retry_delay, bool) or not isinstance(retry_delay, (int, float)):
        raise BaselineError(f"retry_delay 必须是非负数值，实际 {_safe_str(retry_delay)}")
    try:
        retry_delay_f = float(retry_delay)
    except (OverflowError, ValueError) as exc:
        raise BaselineError(f"retry_delay 必须在 0~300 秒内，实际 {_safe_str(retry_delay)}") from exc
    if not (0.0 <= retry_delay_f <= 300.0 and math.isfinite(retry_delay_f)):
        raise BaselineError(f"retry_delay 必须在 0~300 秒内，实际 {_safe_str(retry_delay)}")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise BaselineError(f"timeout 必须是正数秒，实际 {_safe_str(timeout)}")
    try:
        timeout_f = float(timeout)
    except (OverflowError, ValueError) as exc:
        raise BaselineError(f"timeout 必须是有限正数秒，实际 {_safe_str(timeout)}") from exc
    if not math.isfinite(timeout_f) or timeout_f <= 0:
        raise BaselineError(f"timeout 必须是正数秒，实际 {_safe_str(timeout)}")
    timeout = timeout_f
    if type(max_tokens) is not int or max_tokens <= 0:
        raise BaselineError(f"max_tokens 必须是正整数，实际 {max_tokens!r}")
    if on_update is not None and not callable(on_update):
        raise BaselineError("on_update 必须可调用或为 None")

    current_prompt_fp = prompt_fingerprint()
    prior_map: dict[tuple[str, str], dict[str, Any]] = {}
    prior_real_calls = 0
    if resume_from is not None:
        if not isinstance(resume_from, dict) or not isinstance(resume_from.get("variants"), list):
            raise BaselineError("resume_from 必须是含 variants 列表的基线归档对象")
        if resume_from.get("prompt_fingerprint") != current_prompt_fp:
            raise BaselineError(
                "续跑归档的提示词指纹与当前不一致，拒绝跨提示词版本复用"
                "（请去掉 --resume 全量重跑）"
            )
        prc = resume_from.get("real_model_calls", 0)
        prior_real_calls = prc if type(prc) is int and prc >= 0 else 0
        for rec in resume_from["variants"]:
            if not isinstance(rec, dict) or not isinstance(rec.get("defect_id"), str):
                continue
            did_p = rec["defect_id"]
            mrs = rec.get("model_results")
            if not isinstance(mrs, list):
                continue
            for mr in mrs:
                if isinstance(mr, dict) and isinstance(mr.get("reviewer"), str) and mr["reviewer"]:
                    prior_map[(did_p, mr["reviewer"])] = mr

    signatures = load_signatures(sig_path)
    control_id = control_defect_id(signatures)
    intent = _read_intent_text(src_case, intent_file)

    try:
        variants = build_variant_digests(src_case, work_dir, keep=keep)
    except OSError as exc:
        raise BaselineError(f"变体工作目录不可用: {work_dir}: {_safe_str(exc)}") from exc
    records: list[dict[str, Any]] = []
    real_calls = 0
    budget_used = 0
    reused_count = 0
    quota_reviewers: set[str] = set()
    fatal_reviewers: set[str] = set()

    study: dict[str, Any] = {
        "mode": "real",
        "real_model_calls": real_calls,
        "prompt_version": PROMPT_VERSION,
        "prompt_fingerprint": current_prompt_fp,
        "case": os.path.basename(os.path.normpath(src_case)),
        "control_defect_id": control_id,
        "signature_file": os.path.basename(sig_path),
        "models": [f"{p}/{m}" for p, m in norm_models],
        "scoring_rules": [
            "finding 文本 = designator + issue + evidence",
            "命中签名 ⇔ 含签名任一 designator（签名未给 designator 时跳过）且含 keywords_any 任一关键词（大小写不敏感）",
            "只把本变体实际注入的缺陷计入检出；命中其它注入缺陷的签名只作参考",
            "检出率 = 命中的注入缺陷数 / 注入缺陷总数",
            "误报只在对照组统计：未命中任何已知真实违反签名的 finding 计为误报；命中其它注入缺陷的签名不构成豁免",
        ],
        "variants": records,
        "summary": {},
        "call_attempts": 0,
    }
    if max_calls > 0:
        study["call_budget"] = {"max_calls": max_calls, "used": 0, "mode": "live"}

    def _refresh_and_notify(notify: bool = True) -> None:
        study["real_model_calls"] = real_calls
        study["call_attempts"] = budget_used
        if max_calls > 0:
            study["call_budget"] = {"max_calls": max_calls, "used": budget_used, "mode": "live"}
        study["summary"] = summarize(records, signatures)
        if quota_reviewers:
            study["quota_circuit_breaker"] = {
                "triggered": True,
                "reviewers": sorted(quota_reviewers),
            }
        if fatal_reviewers:
            study["request_circuit_breaker"] = {
                "triggered": True,
                "reviewers": sorted(fatal_reviewers),
            }
        if resume_from is not None:
            study["resume"] = {
                "reused": reused_count,
                "prior_real_model_calls": prior_real_calls,
                "new_model_calls": real_calls,
            }
        if notify and on_update is not None:
            try:
                on_update(study)
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                raise BaselineError(
                    f"基线增量检查点落盘失败: {type(exc).__name__}: {_safe_str(exc)}"
                ) from exc

    def _budget_left() -> bool:
        return max_calls == 0 or budget_used < max_calls

    def _is_reusable(mr: dict[str, Any], digest_sha: str) -> bool:
        if mr.get("error") or mr.get("skipped_reason"):
            return False
        if not isinstance(mr.get("findings"), list):
            return False
        d_sha = mr.get("digest_sha256")
        return bool(digest_sha) and isinstance(d_sha, str) and d_sha == digest_sha

    for v in variants:
        if v.error:
            records.append(
                {
                    "defect_id": v.defect_id,
                    "name": v.name,
                    "layer": v.layer,
                    "description": v.description,
                    "error": redact_secrets(v.error),
                    "model_results": [],
                }
            )
            _refresh_and_notify()
            continue

        messages = build_messages(intent, v.digest)
        model_results: list[dict[str, Any]] = []

        for provider, model in norm_models:
            rname = f"{provider}/{model}"
            prev = prior_map.get((v.defect_id, rname))
            if prev is not None and _is_reusable(prev, v.digest_sha256):
                findings_copy = []
                for f in prev["findings"]:
                    if not isinstance(f, dict):
                        continue
                    clean_f: dict[str, str] = {}
                    for fld in ("designator", "issue", "evidence"):
                        raw_v = f.get(fld)
                        if isinstance(raw_v, str):
                            clean_f[fld] = raw_v
                        elif raw_v is None:
                            clean_f[fld] = ""
                        else:
                            clean_f[fld] = _safe_str(raw_v)
                    findings_copy.append(clean_f)
                reused_entry: dict[str, Any] = {
                    "reviewer": rname,
                    "digest_sha256": v.digest_sha256,
                    "reused": True,
                    "attempts": 0,
                    "elapsed_ms": _safe_nonneg_int(prev.get("elapsed_ms")),
                    "usage": sanitize_usage(prev.get("usage")),
                    "findings": findings_copy,
                    "score": score_findings(
                        findings_copy,
                        signatures,
                        control=(v.defect_id == control_id),
                        defect_id=v.defect_id,
                    ),
                }
                if isinstance(prev.get("raw_response"), str):
                    reused_entry["raw_response"] = prev["raw_response"]
                if isinstance(prev.get("raw_response_file"), str) and prev["raw_response_file"]:
                    reused_entry["raw_response_file"] = prev["raw_response_file"]
                model_results.append(reused_entry)
                reused_count += 1
                continue

            if rname in quota_reviewers:
                model_results.append(
                    {
                        "reviewer": rname,
                        "digest_sha256": v.digest_sha256,
                        "skipped_reason": "quota_exhausted",
                        "quota_exhausted": True,
                        "attempts": 0,
                    }
                )
                continue
            if rname in fatal_reviewers:
                model_results.append(
                    {
                        "reviewer": rname,
                        "digest_sha256": v.digest_sha256,
                        "skipped_reason": "request_fatal",
                        "attempts": 0,
                    }
                )
                continue

            entry: dict[str, Any] = {
                "reviewer": rname,
                "digest_sha256": v.digest_sha256,
                "attempts": 0,
            }
            if not _budget_left():
                entry["skipped_reason"] = "budget_exhausted"
                model_results.append(entry)
                continue

            call_kw: dict[str, Any] = {
                "provider": provider,
                "model": model,
                "temperature": 0.0,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
            if call is chat:
                call_kw["transport_retries"] = 0

            res = None
            got_response = False
            last_err = ""
            prev_errs: list[str] = []
            for attempt_idx in range(retries + 1):
                if not _budget_left():
                    break
                budget_used += 1
                entry["attempts"] += 1
                try:
                    res = call(messages, **call_kw)
                    got_response = True
                    break
                except Exception as exc:  # 单次失败不得中断整批（含其他模型）
                    detail = redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}")
                    last_err = detail
                    if is_reviewer_fatal_request_error(detail):
                        fatal_reviewers.add(rname)
                        break
                    if is_quota_error_text(detail):
                        quota_reviewers.add(rname)
                        break
                    if is_non_retryable_request_error(detail):
                        break
                    if attempt_idx < retries and _budget_left():
                        delay = retry_delay_f
                        if is_rate_limit_error_text(detail) or "Retry-After" in detail:
                            m_ra = re.search(
                                r"Retry-After:\s*([0-9]+(?:\.[0-9]+)?)", detail
                            )
                            if m_ra:
                                delay = max(delay, min(60.0, float(m_ra.group(1))))
                        prev_errs.append(detail)
                        if delay > 0:
                            time.sleep(min(60.0, delay))
                        continue
                    break

            if not got_response:
                if entry["attempts"] == 0:
                    entry["skipped_reason"] = "budget_exhausted"
                else:
                    entry["error"] = last_err
                    if prev_errs:
                        entry["previous_errors"] = prev_errs
                    if is_quota_error_text(last_err):
                        entry["quota_exhausted"] = True
                model_results.append(entry)
                continue

            real_calls += 1
            try:
                raw_elapsed = getattr(res, "elapsed_ms", None)
                entry["elapsed_ms"] = _safe_nonneg_int(raw_elapsed)
                entry["usage"] = sanitize_usage(getattr(res, "usage", None))
                raw_content = getattr(res, "content", None)
                entry["raw_response"] = raw_content if isinstance(raw_content, str) else ""
                findings = parse_findings(raw_content)
            except BaselineParseError as exc:
                entry["error"] = redact_secrets(f"解析失败: {exc}")
                model_results.append(entry)
                continue
            except Exception as exc:
                detail = redact_secrets(f"{type(exc).__name__}: {_safe_str(exc)}")
                entry["error"] = f"响应结构异常: {detail}"
                model_results.append(entry)
                continue

            entry["findings"] = findings
            entry["score"] = score_findings(
                findings,
                signatures,
                control=(v.defect_id == control_id),
                defect_id=v.defect_id,
            )
            model_results.append(entry)

        records.append(
            {
                "defect_id": v.defect_id,
                "name": v.name,
                "layer": v.layer,
                "description": v.description,
                "error": "",
                "model_results": model_results,
            }
        )
        _refresh_and_notify()

    _refresh_and_notify(notify=False)
    return study


def summarize(records: list[dict[str, Any]], signatures: dict[str, Any]) -> dict[str, Any]:
    """汇总单模型基线打分（对重复条目幂等去重，并显式区分「漏检」与「未成功评估」）。

    - ``detected`` / ``missed`` / ``errors`` / ``skipped`` 均按缺陷编号去重（保序），
      防止重复模型结果把 ``detected`` 累加到超过分母导致检出率 >1；
    - ``skipped_reason`` 非空的槽位只进 ``skipped``（预算耗尽 / 熔断跳过），不混入 ``missed`` 或 ``errors``；
    - ``not_evaluated`` 列出所有未成功评分的非对照注入变体（调用失败、解析失败、预算/熔断跳过、
      变体构建失败或该模型缺结果）；``detection_rate`` 采用保守口径（分母恒为签名声明的注入缺陷数，
      未成功评估项计入分母但不混入 ``missed``），保证 ``len(detected)+len(missed)+not_evaluated_count``
      与评估账目闭合可核对。
    """
    if not isinstance(records, list):
        raise BaselineError("records 必须是列表")
    control_id = control_defect_id(signatures)
    injected_ids = [
        did for did in (signatures.get("injected") or {}) if did != control_id
    ]
    ordered_noncontrol_dids: list[str] = []
    seen_noncontrol: set[str] = set()
    for did in injected_ids:
        if did not in seen_noncontrol:
            seen_noncontrol.add(did)
            ordered_noncontrol_dids.append(did)
    for rec in records:
        if isinstance(rec, dict):
            d = rec.get("defect_id")
            if isinstance(d, str) and d and d != control_id and d not in seen_noncontrol:
                seen_noncontrol.add(d)
                ordered_noncontrol_dids.append(d)

    variant_errors: list[dict[str, str]] = []
    seen_var_err: set[str] = set()
    for rec in records:
        if isinstance(rec, dict) and rec.get("error"):
            did_r = str(rec.get("defect_id") or "")
            if did_r and did_r not in seen_var_err:
                seen_var_err.add(did_r)
                variant_errors.append(
                    {
                        "defect_id": did_r,
                        "error": redact_secrets(rec["error"]),
                    }
                )

    per_model: dict[str, dict[str, Any]] = {}
    aux: dict[str, dict[str, Any]] = {}

    for rec in records:
        if not isinstance(rec, dict):
            continue
        mrs = rec.get("model_results")
        if not isinstance(mrs, list):
            continue
        did = rec.get("defect_id")
        did_s = str(did or "")
        for mr in mrs:
            if not isinstance(mr, dict):
                continue
            name = mr.get("reviewer", "?")
            if not isinstance(name, str):
                name = str(name)
            slot = per_model.get(name)
            if slot is None:
                slot = {
                    "detected": [],
                    "missed": [],
                    "errors": [],
                    "skipped": [],
                    "control_false_positives": None,
                    "control_known_real_recall": None,
                    "control_findings": None,
                }
                per_model[name] = slot
                aux[name] = {
                    "detected_set": set(),
                    "missed_set": set(),
                    "err_keys": set(),
                    "skip_dids": set(),
                }
            a = aux[name]
            skip_reason = mr.get("skipped_reason")
            if skip_reason:
                if did_s and did_s not in a["skip_dids"]:
                    a["skip_dids"].add(did_s)
                    slot["skipped"].append(
                        {"defect_id": did_s, "reason": str(skip_reason)}
                    )
                continue
            if mr.get("error"):
                ekey = (did_s, redact_secrets(mr["error"]))
                if ekey not in a["err_keys"]:
                    a["err_keys"].add(ekey)
                    slot["errors"].append({"defect_id": did_s, "error": ekey[1]})
                continue
            score = mr.get("score") if isinstance(mr.get("score"), dict) else {}
            if did == control_id or did_s == control_id:
                slot["control_false_positives"] = score.get("false_positives")
                slot["control_known_real_recall"] = score.get("known_real_recall")
                slot["control_findings"] = score.get("n_findings")
                continue
            if not did_s or did_s in a["detected_set"] or did_s in a["missed_set"]:
                continue
            if score.get("detected"):
                slot["detected"].append(did_s)
                a["detected_set"].add(did_s)
            else:
                slot["missed"].append(did_s)
                a["missed_set"].add(did_s)

    for name, slot in per_model.items():
        total = len(injected_ids)
        slot["detection_rate"] = (
            round(len(slot["detected"]) / total, 4) if total else None
        )
        a = aux[name]
        not_evaluated = [
            d for d in ordered_noncontrol_dids
            if d not in a["detected_set"] and d not in a["missed_set"]
        ]
        slot["not_evaluated"] = not_evaluated
        slot["not_evaluated_count"] = len(not_evaluated)
        slot["accounted_total"] = (
            len(slot["detected"]) + len(slot["missed"]) + len(not_evaluated)
        )
        slot["control_evaluated"] = (
            slot["control_false_positives"] is not None
            and slot["control_findings"] is not None
        )

    return {
        "injected_total": len(injected_ids),
        "per_model": per_model,
        "variant_errors": variant_errors,
        "detection_rate_policy": (
            "保守口径：检出率分母为签名声明的全部注入缺陷数；未成功评估项"
            "（调用/解析失败、预算或熔断跳过、变体构建失败）计入未检出分母，"
            "但不混入 missed 列表，逐一列于各模型 not_evaluated"
        ),
    }


def rescore_study(study: dict[str, Any], signatures: dict[str, Any]) -> dict[str, Any]:
    """用当前签名与打分规则重算已落盘的实验结果（不重新调用模型）。

    用途：打分规则或签名修订后重算历史结果。原始响应必须已在 ``raw/`` 落盘，
    重算不产生新的模型调用。
    """
    if not isinstance(study, dict):
        raise BaselineError(f"基线结果顶层必须是 JSON 对象，实际为 {type(study).__name__}")
    variants = study.get("variants")
    if variants is None:
        variants = []
    if not isinstance(variants, list):
        raise BaselineError("基线结果 variants 必须是列表")
    for idx, rec in enumerate(variants):
        if not isinstance(rec, dict):
            raise BaselineError(f"基线结果 variants[{idx}] 必须是对象")
        model_results = rec.get("model_results")
        if model_results is None:
            model_results = []
        if not isinstance(model_results, list):
            raise BaselineError(f"基线结果 variants[{idx}].model_results 必须是列表")
        did = rec.get("defect_id")
        if not isinstance(did, str) or not did.strip():
            raise BaselineError(f"基线结果 variants[{idx}].defect_id 必须是非空字符串")
        did = did.strip()
        rec["defect_id"] = did
        for j, mr in enumerate(model_results):
            if not isinstance(mr, dict):
                raise BaselineError(f"基线结果 variants[{idx}].model_results[{j}] 必须是对象")
            reviewer = mr.get("reviewer")
            if reviewer is not None and (
                not isinstance(reviewer, str) or not reviewer.strip()
            ):
                raise BaselineError(
                    f"基线结果 variants[{idx}].model_results[{j}].reviewer 必须是非空字符串"
                )
            score = mr.get("score")
            if score is not None and not isinstance(score, dict):
                raise BaselineError(
                    f"基线结果 variants[{idx}].model_results[{j}].score 必须是对象或 null"
                )
            findings = mr.get("findings")
            if findings is None:
                continue
            if not isinstance(findings, list) or any(not isinstance(f, dict) for f in findings):
                raise BaselineError(
                    f"基线结果 variants[{idx}].model_results[{j}].findings 必须是对象列表"
                )
            mr["score"] = score_findings(
                findings, signatures, control=(did == control_defect_id(signatures)),
                defect_id=did,
            )
    study["summary"] = summarize(variants, signatures)
    study["control_defect_id"] = control_defect_id(signatures)
    study["rescored"] = True
    return study


def _md_cell(value: Any) -> str:
    """转义 Markdown 表格单元格中的竖线与换行，防止内容撑破表格或伪造表头行。"""
    return str(value if value is not None else "").replace("|", "\\|").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def render_report(study: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# 单模型自查基线：{study['case']}")
    lines.append("")
    lines.append(
        f"> 提示词版本 `{study['prompt_version']}`（指纹 `{study['prompt_fingerprint']}`）；"
        f"真实模型调用 **{study['real_model_calls']}** 次；签名文件 `{study['signature_file']}`。"
    )
    lines.append("")
    lines.append(
        "> 基线定义：模型只拿到**设计意图 + 工程数据摘要**，不接触本引擎的断言集与任何判定结果。"
    )
    lines.append("")
    lines.append("## 一、打分规则（原样声明）")
    lines.append("")
    for rule in study["scoring_rules"]:
        lines.append(f"- {rule}")
    lines.append("")
    lines.append("## 二、逐缺陷结果")
    lines.append("")
    lines.append("| 缺陷 | 层 | " + " | ".join(study["models"]) + " |")
    lines.append("|---|---|" + "---|" * len(study["models"]))
    control_id = study.get("control_defect_id") or "D00"
    for rec in study["variants"]:
        cells = []
        by_name = {mr.get("reviewer"): mr for mr in rec.get("model_results", [])}
        for name in study["models"]:
            mr = by_name.get(name)
            if mr is None:
                cells.append("—")
            elif mr.get("error"):
                cells.append("调用/解析失败")
            elif rec["defect_id"] == control_id:
                sc = mr.get("score") or {}
                cells.append(
                    f"报 {sc.get('n_findings')} 条 / 误报 {sc.get('false_positives')}"
                )
            else:
                sc = mr.get("score") or {}
                cells.append("检出" if sc.get("detected") else "漏检")
        lines.append(f"| {_md_cell(rec['defect_id'])} {_md_cell(rec.get('name', ''))} | {_md_cell(rec.get('layer', ''))} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 三、汇总")
    lines.append("")
    lines.append("| 模型 | 检出 | 漏检 | 未成功评估 | 跳过 | 检出率（保守口径） | 对照组误报 | 对照组命中已知真实违反 | 失败调用 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for name, slot in study["summary"]["per_model"].items():
        ne_count = slot.get("not_evaluated_count")
        if ne_count is None:
            ne_count = len(slot.get("not_evaluated") or [])
        lines.append(
            f"| {_md_cell(name)} | {len(slot['detected'])} | {len(slot['missed'])}"
            f" | {ne_count} | {len(slot.get('skipped') or [])}"
            f" | {slot['detection_rate']}"
            f" | {slot['control_false_positives']}"
            f" | {slot['control_known_real_recall']}"
            f" | {len(slot['errors'])} |"
        )
    lines.append("")
    policy_text = study["summary"].get("detection_rate_policy")
    if policy_text:
        lines.append(f"> {policy_text}。变体构建失败项：{[v['defect_id'] for v in study['summary'].get('variant_errors', [])] or '无'}。")
        for name, slot in study["summary"]["per_model"].items():
            if slot.get("not_evaluated") or slot.get("skipped"):
                lines.append(
                    f"> - `{name}` 未成功评估清单：`{slot.get('not_evaluated', [])}`；"
                    f"跳过明细：`{slot.get('skipped', [])}`"
                )
        lines.append("")
    lines.append("## 四、未命中任何签名的报告（逐条列出，不得只给数字）")
    lines.append("")
    any_unmatched = False
    for rec in study["variants"]:
        for mr in rec.get("model_results", []):
            sc = mr.get("score") or {}
            for u in sc.get("unmatched") or []:
                any_unmatched = True
                tag = (
                    "对照组（计为误报）"
                    if rec["defect_id"] == control_id
                    else "注入变体（额外报告）"
                )
                lines.append(
                    f"- `{rec['defect_id']}` / {mr.get('reviewer')} / {tag}："
                    f"{_md_cell(u.get('designator') or '(无对象)')} —— {_md_cell(u.get('issue'))}"
                )
    if not any_unmatched:
        lines.append("- 无")
    lines.append("")
    lines.append(
        "> 对照组上的未覆盖报告计为误报；但其中可能存在**本引擎也没有断言覆盖的真实缺陷**"
        "（无意图依据时按纪律不加断言），需设计方确认后补意图依据再补断言。"
    )
    lines.append("")
    lines.append("## 五、必须一并说明的边界")
    lines.append("")
    lines.append("- 每个变体每个模型**只跑一次**（temperature=0），没有重复采样，不给出方差。")
    lines.append("- 摘要由本项目的取证层生成：若取证层本身丢数据，基线与引擎会一起看不到，"
                 "这属于共同盲区，不是基线的独立发现。")
    lines.append("- 命中判定是关键词 + 位号的机械规则，不是语义理解；原始响应已全部落盘，可人工复核。")
    lines.append("- 对照组上模型报出的、不属于已知真实违反的条目计为误报；"
                 "注入变体上的额外报告不计入误报率。")
    lines.append("- 命中其它注入缺陷的签名**不构成豁免**：一个变体只注入一种缺陷，"
                 "报出别的缺陷的样子同样算未覆盖报告（早期版本把它排除在外，会低估对照组误报，已修正）。")
    if study.get("resume"):
        lines.append("- 本报告含**断点续跑复用**项（`reused=true`）：复用槽位未重新调用模型，沿用归档 `findings` 并按当前签名规则重新打分；其余槽位为本轮真实调用结果。")
    lines.append("- 失败、解析异常、预算耗尽或熔断跳过的槽位均不算入 `missed`（漏检列表），而是单列于「未成功评估」与「跳过」列，检出率分母保守包含它们，避免把基础设施/预算问题与模型漏检混为一谈。")
    if study.get("rescored"):
        lines.append("- 本报告为**重算结果**（`rescored=true`）：模型调用未重跑，只用归档的原始响应重新打分。")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# 人工核对基线：盲评包
# --------------------------------------------------------------------------


def default_key_path(pack_dir: str) -> str:
    """盲评包的 key 默认放在**包外**（同级 `<包名>-key.json`），避免连包一起发给评审员。"""
    return os.path.normpath(pack_dir).rstrip(os.sep) + "-key.json"


REVIEWER_GUIDE = """# 人工核对盲评包 · 评审须知

## 你拿到了什么

- `intent.md`：设计意图（**所有编号共用同一份**）
- `V01/` … `V14/`：每份一个待审的工程数据摘要 `digest.md` + 一张空白表单 `findings.json`

摘要只含工程事实（网表、器件属性、封装、坐标、铜、生产文件），**不含任何判定结论**。
你不知道每份材料里被改动了什么，也不知道哪一份是原版——这是有意的。

## 你要做什么

逐份判断：**这份工程数据是否满足 `intent.md` 里的设计意图**，把发现的问题写进该编号的 `findings.json`。

```json
{
  "findings": [
    {
      "designator": "R8",
      "issue": "PROG 脚的下拉电阻阻值与意图要求的 2kΩ 不符",
      "evidence": "摘要 1.1 显示 R8 Value=1kΩ"
    }
  ]
}
```

- `issue` 必填，用一句话说清问题；`designator` 填相关位号（没有就留空）；`evidence` 填你依据摘要的哪一条。
- 确实没发现问题，请写 `{"findings": [], "reviewed": true}`（并可附 `reviewer`）——空白模板同样是 `{"findings": []}`，必须用 `"reviewed": true` 或非空 `reviewer` 明确声明「这份我看过了，没问题」；否则打分时会按未填写处理，不会误算成 0 分结果。
- 表单可以额外写 `reviewer`、`minutes`（你花了多少分钟）；这些字段不参与打分，但会原样保留在记录里。

## 几条纪律

1. **不要打开本包以外的任何文件**（尤其是 `manual-pack-key.json`），那会破坏盲评。
2. 不要修改 `digest.md` 与 `intent.md`，只写 `findings.json`。
3. 每份独立判断，写完就过，不要回头改前面的结论。
4. 摘要第 6 节列出的「未提供的数据」（ERC/DRC 报告、数据手册内容、覆铜实际几何、图页坐标）
   **不得据此认为其不存在**——没给数据不等于没问题，也不等于有问题。
5. 拿不准的可以写进 `issue`，不必勉强下结论；但不要为了凑数编问题。

## 填完之后

把整个目录交回实验方，由实验方运行：

```
PYTHONPATH=src python tools/manual_baseline_pack.py score \\
    --pack docs/baselines/manual-pack \\
    --signatures docs/baselines/signatures-breath-led.json \\
    --out docs/baselines/manual-pack-result.json
```

只要还有空白表单，评分器会**拒绝出分**（空白表单与「没发现问题」在文件里长得一样）。
"""


def prepare_manual_pack(
    src_case: str,
    sig_path: str,
    out_dir: str,
    *,
    work_dir: str,
    seed: int = 20261205,
    key_path: str | None = None,
) -> dict[str, Any]:
    """生成人工核对的**盲评包**：每个变体一个中性编号，评审员不知道注入了什么。

    产出：
    - ``<out_dir>/intent.md``（设计意图，所有变体共用；与单模型基线的输入对齐）
    - ``<out_dir>/README.md``（评审须知）
    - ``<out_dir>/V01/digest.md``、``<out_dir>/V01/findings.json``（空白表单）
    - ``<out_dir>-key.json``（编号 → 缺陷映射，**不得**给评审员；默认放在包外）
    """
    signatures = load_signatures(sig_path)
    src_abs = Path(src_case).resolve()
    out_abs = Path(out_dir).resolve()
    work_abs = Path(work_dir).resolve()
    for label, candidate in (
        ("盲评包输出目录", out_abs),
        ("变体工作目录", work_abs),
    ):
        if candidate == src_abs or candidate.is_relative_to(src_abs) or src_abs.is_relative_to(candidate):
            raise BaselineError(f"{label}不能与源案例目录重叠: {candidate}")
    if out_abs == work_abs or out_abs.is_relative_to(work_abs) or work_abs.is_relative_to(out_abs):
        raise BaselineError(f"盲评包输出目录不能与变体工作目录重叠: {out_abs} / {work_abs}")
    final_key_path = key_path or default_key_path(out_dir)
    key_abs = Path(final_key_path).resolve()
    if key_abs == out_abs or key_abs.is_relative_to(out_abs):
        raise BaselineError(f"盲评 key 必须放在盲评包目录之外: {key_abs}")
    if key_abs.is_relative_to(src_abs):
        raise BaselineError(f"盲评 key 不能写入源案例目录: {key_abs}")
    if os.path.exists(final_key_path):
        raise BaselineError(f"盲评 key 已存在，拒绝覆盖已有评审映射: {final_key_path}")
    if os.path.exists(out_dir):
        if not os.path.isdir(out_dir):
            raise BaselineError(f"盲评包输出路径已存在但不是目录: {out_dir}")
        try:
            non_empty = bool(os.listdir(out_dir))
        except OSError as exc:
            raise BaselineError(f"盲评包输出目录不可读: {out_dir}: {exc}") from exc
        if non_empty:
            raise BaselineError(
                f"盲评包输出目录已存在且非空，拒绝覆盖已有评审材料: {out_dir}"
            )
    # 设计意图：所有变体共用同一份（来自源案例），放在包根目录。
    # 单模型基线拿到的是「意图 + 摘要」，评审员必须拿到同样的输入，否则无法判断「与意图不符」。
    intent_text = _read_intent_text(src_case)
    variants = build_variant_digests(src_case, work_dir, keep=False)
    ok = [v for v in variants if not v.error]
    if not ok:
        raise BaselineError("没有任何变体生成成功，无法生成盲评包")

    rng = random.Random(seed)
    order = list(range(len(ok)))
    rng.shuffle(order)

    os.makedirs(out_dir, exist_ok=True)
    intent_dst = os.path.join(out_dir, "intent.md")
    _write_text_atomic(intent_dst, intent_text)

    guide_dst = os.path.join(out_dir, "README.md")
    _write_text_atomic(guide_dst, REVIEWER_GUIDE)

    key: dict[str, str] = {}
    for i, idx in enumerate(order, start=1):
        label = f"V{i:02d}"
        v = ok[idx]
        key[label] = v.defect_id
        vdir = os.path.join(out_dir, label)
        os.makedirs(vdir, exist_ok=True)
        _write_text_atomic(
            os.path.join(vdir, "digest.md"),
            (
                f"# 盲评材料 {label}\n\n"
                "> 设计意图见**上一级目录**的 `intent.md`（所有编号共用同一份设计意图）。\n"
                "> 你要判断的是：这份工程数据是否满足设计意图。\n"
                "> 本文件只含工程事实，不含任何判定结论。\n\n"
                "---\n\n"
            )
            + v.digest,
        )
        _write_text_atomic(
            os.path.join(vdir, "findings.json"),
            json.dumps({"findings": []}, ensure_ascii=False, indent=2),
        )

    _write_text_atomic(final_key_path, json.dumps(key, ensure_ascii=False, indent=2))

    return {
        "out_dir": out_dir,
        "key_path": final_key_path,
        "intent_path": intent_dst,
        "guide_path": guide_dst,
        "labels": sorted(key),
        "key": key,
        "case": signatures.get("case"),
        "prompt_fingerprint": prompt_fingerprint(),
        "errors": [v.to_dict() for v in variants if v.error],
    }


def score_manual_pack(
    pack_dir: str, sig_path: str, *, key_path: str | None = None
) -> dict[str, Any]:
    """给填好的盲评包打分（与模型基线同一套签名规则）。"""
    signatures = load_signatures(sig_path)
    control_id = control_defect_id(signatures)
    final_key_path = key_path or default_key_path(pack_dir)
    try:
        with open(final_key_path, encoding="utf-8") as f:
            key = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise BaselineError(f"盲评 key 不可读: {final_key_path}: {exc}") from exc
    if not isinstance(key, dict) or not key:
        raise BaselineError(f"盲评 key 必须是非空 JSON 对象: {final_key_path}")
    for label, defect_id in key.items():
        if (
            not isinstance(label, str)
            or not label
            or label in (".", "..")
            or "/" in label
            or "\\" in label
            or "\x00" in label
            or os.path.basename(label) != label
        ):
            raise BaselineError(f"盲评 key 标签必须是单级目录名: {label!r}（{final_key_path}）")
        if not isinstance(defect_id, str) or not defect_id.strip():
            raise BaselineError(f"盲评 key.{label} 的缺陷编号必须是非空字符串: {final_key_path}")

    records: list[dict[str, Any]] = []
    for label in sorted(key):
        defect_id = key[label]
        fpath = os.path.join(pack_dir, label, "findings.json")
        if not os.path.isfile(fpath):
            records.append(
                {
                    "defect_id": defect_id,
                    "label": label,
                    "error": "缺少 findings.json",
                    "filled": False,
                }
            )
            continue
        try:
            with open(fpath, encoding="utf-8") as f:
                data = json.load(f)
            findings = parse_findings(json.dumps(data, ensure_ascii=False))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError, BaselineParseError) as exc:
            records.append(
                {
                    "defect_id": defect_id,
                    "label": label,
                    "error": f"解析失败: {exc}",
                    "filled": False,
                }
            )
            continue
        # 空白模板与「确实没发现问题」都是 findings=[]：只有显式声明
        # reviewed=true 或填写非空 reviewer 才算已审阅，避免提前打分得到假 0 分。
        form = data if isinstance(data, dict) else {}
        reviewer_raw = form.get("reviewer")
        reviewer = reviewer_raw.strip() if isinstance(reviewer_raw, str) else ""
        reviewed_clean = (
            form.get("reviewed") is True or bool(reviewer)
        )
        minutes_raw = form.get("minutes")
        minutes = None
        if (
            isinstance(minutes_raw, (int, float))
            and not isinstance(minutes_raw, bool)
            and (isinstance(minutes_raw, int) or math.isfinite(minutes_raw))
            and minutes_raw >= 0
        ):
            minutes = minutes_raw
        score = score_findings(
            findings,
            signatures,
            control=(defect_id == control_id),
            defect_id=defect_id,
        )
        record: dict[str, Any] = {
            "defect_id": defect_id,
            "label": label,
            "error": "",
            "filled": bool(findings) or reviewed_clean,
            "score": score,
        }
        if reviewer:
            record["reviewer"] = reviewer
        if minutes is not None:
            record["minutes"] = minutes
        records.append(record)

    # 空白表单与「确实没发现问题」必须分开：
    # 否则有人提前跑一次 score，就会得到一份「0/13」的假结果。
    unfilled = [r["label"] for r in records if not r.get("filled")]

    return {
        "mode": "manual",
        "signature_file": os.path.basename(sig_path),
        "forms_total": len(records),
        "forms_filled": len(records) - len(unfilled),
        "unfilled_labels": unfilled,
        "incomplete": bool(unfilled),
        "records": records,
        "summary": summarize(
            [
                {
                    "defect_id": r["defect_id"],
                    "model_results": [
                        {
                            "reviewer": "manual",
                            "error": r.get("error", ""),
                            "score": r.get("score"),
                        }
                    ],
                }
                for r in records
            ],
            signatures,
        ),
    }
