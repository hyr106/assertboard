"""PCB 铜连通性分析：独立验证"每个网络的焊盘是否真的被铜连起来"。

为什么不用 DRC 结论
------------------
DRC 报告可能来自缓存，也可能只统计飞线数量。
本模块直接用几何关系重建连通性：同一网络内，走线与走线、走线与焊盘、
过孔与走线之间只要**铜皮重叠**就视为导通。

判定规则（保守，宁可判为连通也不轻易报 FAIL）
--------------------------------------------
- 走线-走线：同层，且中心线最小距离 <= (w1 + w2) / 2
- 走线-焊盘：中心线到焊盘中心距离 <= 焊盘外接圆半径 + w / 2，且层兼容
- 走线-过孔、过孔-过孔、过孔-焊盘：实际可接触铜层相交，同时几何范围接触
- 盲埋孔按工程的钻孔起止层限制铜层。隐藏的内层焊盘不用于证明连通
- 层兼容：焊盘为通孔（layer 12 或有孔）时任意层；贴片焊盘要求同层

局限（必须如实声明）
-------------------
- **铺铜不参与连通性判定**。铜层上的 POLY 铜皮只被识别、不被解释：
  成品铜皮由 EDA 按规则裁剪（避让其它网络的焊盘与走线），文件中的 path
  未必等于实际形状，用它证明导通会掩盖真实缺陷。
  处理方式：若某网络被判为分裂、而板上存在可能与它导通的未建模铜几何，
  `NetConnectivity.uncertain` 会被置位，求值器返回 **UNVERIFIABLE 而非 FAIL**，
  把结论交回人工，而不是给出一个可能错误的 FAIL。焊盘/走线/过孔/圆弧几何无效或缺失时，
  `uncertain` 也会记录原因（即使当前只有一个分组），避免单焊盘网络静默 PASS。
- 焊盘用外接圆近似，旋转矩形焊盘会被略微放宽。
- 有效 `TPcbArc` 圆弧走线（DOT / CENT）已按圆弧离散弦段纳入铜连通性图；缺少有效几何的裸 `ARC` 记录仍保守走 uncertain 降级。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .pcb import PcbArc, PcbBoard, PcbPad, PcbTrack, mil_to_mm
from .reference_plane import point_in_pour_island
from .via_layers import OUTER_LAYERS, ViaLayers, load_via_layers

MULTI_LAYER_ID = 12


def _st(value: object) -> str:
    """安全字符串：None 归空串、坏 __str__ 与孤立代理字符安全降级。"""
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


def _finite_nums(*vals) -> bool:
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        try:
            if not math.isfinite(v):
                return False
        except OverflowError:
            return False
    return True


def _pair_dist(x1: float, y1: float, x2: float, y2: float) -> float:
    dx = x1 - x2
    dy = y1 - y2
    if not (math.isfinite(dx) and math.isfinite(dy)):
        return math.nan
    try:
        d = math.hypot(dx, dy)
    except OverflowError:
        return math.nan
    return d if math.isfinite(d) else math.nan


def _contact_check(d: float, thresh: float) -> bool | None:
    """比较几何距离与接触阈值；任一侧非有限时返回 None（拒绝连通并标记证据不足）。"""
    if not (_finite_nums(d) and _finite_nums(thresh)):
        return None
    return d <= thresh


def point_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    """点到线段的距离（大坐标下按比例归一化，避免平方溢出导致投影钳位错误）。"""
    if not _finite_nums(px, py, x1, y1, x2, y2):
        return math.nan
    dx, dy = x2 - x1, y2 - y1
    if not (math.isfinite(dx) and math.isfinite(dy)):
        return math.nan
    if dx == 0 and dy == 0:
        d = math.hypot(px - x1, py - y1)
        return d if math.isfinite(d) else math.nan
    wx, wy = px - x1, py - y1
    if not (math.isfinite(wx) and math.isfinite(wy)):
        return math.nan
    scale = max(abs(dx), abs(dy))
    ux, uy = dx / scale, dy / scale
    u2 = ux * ux + uy * uy
    dot = wx * ux + wy * uy
    if not math.isfinite(dot):
        w_scale = max(abs(wx), abs(wy))
        if not math.isfinite(w_scale) or w_scale == 0.0:
            return math.nan
        sdot = (wx / w_scale) * ux + (wy / w_scale) * uy
        if not math.isfinite(sdot):
            return math.nan
        if sdot == 0.0:
            t_raw = 0.0
        else:
            t_raw = (sdot / u2) * (w_scale / scale)
            if not math.isfinite(t_raw):
                t_raw = 1.0 if sdot > 0 else 0.0
        t = max(0.0, min(1.0, t_raw))
    else:
        t = dot / scale / u2
        t = max(0.0, min(1.0, t))
    d = math.hypot(wx - t * dx, wy - t * dy)
    return d if math.isfinite(d) else math.nan


def _segments_intersect(
    ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float
) -> bool:
    coords = (ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)
    if not all(math.isfinite(c) for c in coords):
        return False
    scale = max(abs(c) for c in coords)
    if scale == 0:
        return False
    ax1, ay1, ax2, ay2, bx1, by1, bx2, by2 = (c / scale for c in coords)

    def orient(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    d1 = orient(bx1, by1, bx2, by2, ax1, ay1)
    d2 = orient(bx1, by1, bx2, by2, ax2, ay2)
    d3 = orient(ax1, ay1, ax2, ay2, bx1, by1)
    d4 = orient(ax1, ay1, ax2, ay2, bx2, by2)
    return (d1 < 0 < d2 or d2 < 0 < d1) and (d3 < 0 < d4 or d4 < 0 < d3)


def segment_to_segment(
    ax1: float, ay1: float, ax2: float, ay2: float, bx1: float, by1: float, bx2: float, by2: float
) -> float:
    """线段-线段最小距离（相交为 0；任一输入或中间距离非有限时返回 NaN）。"""
    if not _finite_nums(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
        return math.nan
    if _segments_intersect(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
        return 0.0
    dists = (
        point_to_segment(ax1, ay1, bx1, by1, bx2, by2),
        point_to_segment(ax2, ay2, bx1, by1, bx2, by2),
        point_to_segment(bx1, by1, ax1, ay1, ax2, ay2),
        point_to_segment(bx2, by2, ax1, ay1, ax2, ay2),
    )
    best = dists[0]
    for d in dists:
        if not math.isfinite(d):
            return math.nan
        if d < best:
            best = d
    return best


class _UnionFind:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, i: int) -> int:
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def sample_arc_segments(arc: PcbArc, *, max_step_deg: float = 10.0) -> list[tuple[float, float, float, float]]:
    """把合法的 TPcbArc 圆弧走线（DOT / CENT）采样为连续弦段 [(x1, y1, x2, y2), ...]。

    几何无效、图层未知或线宽非正时返回空列表（由 unmodeled_copper 保守降级处理）。
    """
    if (
        not (arc.source_geometry_known and arc.source_layer_known)
        or type(getattr(arc, "layer_id", None)) is not int
        or arc.layer_id <= 0
    ):
        return []
    if not _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2, arc.angle_deg, arc.width_mil):
        return []
    if arc.width_mil <= 0:
        return []
    try:
        length = arc.length_mil
    except (TypeError, ValueError, OverflowError):
        return []
    if not _finite_nums(length) or length <= 0:
        return []
    if not _finite_nums(max_step_deg):
        max_step_deg = 10.0
    if abs(arc.angle_deg) > 720.0:
        return []
    theta = math.radians(arc.angle_deg)
    steps = max(4, int(math.ceil(abs(arc.angle_deg) / max(1.0, max_step_deg))))
    if steps > 720:
        return []
    mode = _st(arc.arc_type or "DOT").upper()
    pts: list[tuple[float, float]] = []
    if mode == "CENT":
        cx, cy = arc.x1, arc.y1
        rx, ry = arc.x2 - cx, arc.y2 - cy
        radius = math.hypot(rx, ry)
        if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(radius)) or radius <= 1e-9:
            return []
        a0 = math.atan2(ry, rx)
        for i in range(steps + 1):
            ang = a0 + theta * (i / steps)
            pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    else:
        dx, dy = arc.x2 - arc.x1, arc.y2 - arc.y1
        chord = math.hypot(dx, dy)
        if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(chord)) or chord <= 1e-9:
            return []
        half_tan = math.tan(theta / 2.0)
        if abs(abs(arc.angle_deg) - 360.0) <= 1e-6 or abs(abs(arc.angle_deg) - 720.0) <= 1e-6:
            return []
        if abs(half_tan) <= 1e-12:
            return [(arc.x1, arc.y1, arc.x2, arc.y2)]
        # 用 x1 + (x2-x1)/2 避免 x1+x2 在超大坐标下溢出为 inf/NaN。
        mx, my = arc.x1 + dx / 2.0, arc.y1 + dy / 2.0
        # 单位左法向量 (-dy/chord, dx/chord)：theta > 0 时圆心在左侧，theta < 0 时在右侧
        h = (chord / 2.0) / half_tan
        if not math.isfinite(h):
            return []
        cx = mx + (-dy / chord) * h
        cy = my + (dx / chord) * h
        if not (math.isfinite(cx) and math.isfinite(cy)):
            return []
        rx, ry = arc.x1 - cx, arc.y1 - cy
        if not (math.isfinite(rx) and math.isfinite(ry)):
            return []
        radius = math.hypot(rx, ry)
        if not math.isfinite(radius):
            return []
        a0 = math.atan2(arc.y1 - cy, arc.x1 - cx)
        for i in range(steps + 1):
            if i == 0:
                pts.append((arc.x1, arc.y1))
            elif i == steps:
                pts.append((arc.x2, arc.y2))
            else:
                ang = a0 + theta * (i / steps)
                pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    if any(not (math.isfinite(px) and math.isfinite(py)) for px, py in pts):
        return []
    return [
        (pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
        for i in range(len(pts) - 1)
    ]


@dataclass
class NetConnectivity:
    """单个网络的连通性结果。"""

    net: str
    pads: list[tuple[str, str]] = field(default_factory=list)
    groups: list[list[tuple[str, str]]] = field(default_factory=list)
    track_count: int = 0
    arc_count: int = 0
    via_count: int = 0
    pour_island_count: int = 0
    uncertain: str = ""
    restricted_vias: list[str] = field(default_factory=list)

    @property
    def fully_connected(self) -> bool:
        return len(self.groups) <= 1

    @property
    def needs_manual_check(self) -> bool:
        """分裂但可能由未建模铜皮（铺铜等）造成，需人工确认。"""
        return len(self.groups) > 1 and bool(self.uncertain)


def unmodeled_copper_reason(
    board: PcbBoard,
    net: str,
    *,
    modeled_pour_ids: set[str] | None = None,
) -> str:
    """若该网络可能经未建模的铜几何连通，返回说明；否则返回空串。

    判定依据（保守，宁可降级为「不可判定」也不误报 FAIL）：
    - 存在同网络的覆铜（POUR）且其 POURED 实际铜皮未被建模；
    - 存在未标注网络、但落在铜层的覆铜（无法排除与本网络导通）；
    - 存在本模块未建模的铜几何记录（裸 ARC/REGION/FILL/SOLID 等）。
    """
    hits: list[str] = []
    modeled_ids = modeled_pour_ids or set()
    _plane_ids = getattr(board, "plane_layer_ids", None)
    if _plane_ids:
        hits.append(f"内电层 {sorted(_plane_ids, key=str)} 的负片铜皮未重建")
    pours_raw = getattr(board, "pours", None)
    for p in (pours_raw if isinstance(pours_raw, (list, tuple)) else []):
        _pnet = getattr(p, "net", "")
        label = _st(getattr(p, "name", "") or getattr(p, "pour_type", "") or "?")
        if _pnet == net:
            _prid = _st(getattr(p, "record_id", ""))
            if _prid and _prid in modeled_ids:
                continue
            hits.append(f"同网络覆铜（layer {_st(getattr(p, 'layer_id', ''))}, name={label}）")
        elif not _pnet:
            hits.append(f"未标注网络的铜层覆铜（layer {_st(getattr(p, 'layer_id', ''))}）")
    for u in getattr(board, "unmodeled_copper", []) or []:
        if not isinstance(u, dict):
            hits.append("未建模铜几何记录（格式异常）")
            continue
        if u.get("type") == "ARC" and u.get("modeled_arc") is True:
            continue
        if u.get("net") == net or not u.get("net"):
            hits.append(f"未建模铜几何 {u.get('type')}")
    if not hits:
        return ""
    uniq = sorted(set(hits))
    note = "；".join(uniq)
    if getattr(board, "poured", None) and not modeled_ids:
        note += "；实际铜皮记录 POURED 存在但本引擎未解释其几何"
    return note


def _pad_layers(pad: PcbPad) -> set[int] | None:
    """返回焊盘所在层集合；None 表示通孔（任意层）。"""
    if pad.layer_id == MULTI_LAYER_ID or pad.hole_mil > 0:
        return None
    return {pad.layer_id}


def _layer_ok(track_layer: int, pad: PcbPad) -> bool:
    layers = _pad_layers(pad)
    return layers is None or track_layer in layers


def analyze_net(
    board: PcbBoard,
    net: str,
    *,
    layer_layout: ViaLayers | None = None,
    include_filled_pours: bool = False,
) -> NetConnectivity:
    """分析单个网络的铜连通性（含直走线、合法 TPcbArc 圆弧走线、过孔及可选 POURED 铜皮孤岛）。"""
    _pads_raw = getattr(board, "pads", None)
    pads = [p for p in (_pads_raw if isinstance(_pads_raw, list) else []) if getattr(p, "net", None) == net]
    try:
        raw_tracks = list(board.tracks_of(net))
    except (TypeError, AttributeError):
        raw_tracks = []
    tracks: list[PcbTrack] = []
    unverified: list[str] = []
    invalid_pads: set[int] = set()
    for pi, pad in enumerate(pads):
        fields_ok = _finite_nums(
            pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, pad.hole_mil
        )
        layer_ok = (
            isinstance(pad.layer_id, int)
            and not isinstance(pad.layer_id, bool)
            and pad.layer_id > 0
        )
        if not fields_ok or not layer_ok or pad.width_mil < 0 or pad.height_mil < 0 or pad.hole_mil < 0:
            invalid_pads.add(pi)
            unverified.append(f"焊盘 {_st(pad.designator)}.{_st(pad.pin)} 的几何/钻孔/层信息无效，未纳入连通性判定")
    for track in raw_tracks:
        track_layer = getattr(track, "layer_id", None)
        if (
            not (getattr(track, "source_geometry_known", False) and getattr(track, "source_layer_known", False))
            or type(track_layer) is not int
            or track_layer <= 0
        ):
            unverified.append(f"走线 {_st(getattr(track, 'record_id', '')) or '?'} 的层/几何未知，未纳入连通性判定")
            continue
        geom_ok = _finite_nums(
            track.x1, track.y1, track.x2, track.y2, track.width_mil
        )
        if not geom_ok or track.width_mil < 0:
            unverified.append(f"走线 {_st(getattr(track, 'record_id', '')) or '?'} 的几何/线宽无效，未纳入连通性判定")
            continue
        tracks.append(track)
    arcs = list(board.arcs_of(net)) if hasattr(board, "arcs_of") else []
    vias = board.vias_of(net)

    arc_segments: list[PcbTrack] = []
    modeled_arcs = 0
    for arc in arcs:
        arc_layer = getattr(arc, "layer_id", None)
        if (
            not (getattr(arc, "source_layer_known", True) and getattr(arc, "source_geometry_known", True))
            or type(arc_layer) is not int
            or arc_layer <= 0
            or not _finite_nums(getattr(arc, "width_mil", None))
            or arc.width_mil < 0
        ):
            unverified.append(
                f"圆弧走线 {_st(getattr(arc, 'record_id', '')) or '?'} 的层/几何/线宽无效，未纳入连通性判定"
            )
            continue
        segs = sample_arc_segments(arc)
        if segs:
            modeled_arcs += 1
            for sx1, sy1, sx2, sy2 in segs:
                arc_segments.append(
                    PcbTrack(
                        net=arc.net,
                        layer_id=arc.layer_id,
                        width_mil=arc.width_mil,
                        x1=sx1,
                        y1=sy1,
                        x2=sx2,
                        y2=sy2,
                        record_id=arc.record_id,
                    )
                )
        else:
            unverified.append(
                f"圆弧走线 {_st(getattr(arc, 'record_id', '')) or '?'} 的几何无法离散为有限弦段，未纳入连通性判定"
            )
    pour_islands: list[tuple[int, list]] = []
    modeled_pour_ids: set[str] = set()
    if include_filled_pours:
        for p in (getattr(board, "pours", None) or []):
            _prid = _st(getattr(p, "record_id", ""))
            if getattr(p, "net", None) != net or not getattr(p, "has_fill_record", False) or not _prid:
                continue
            p_lid = getattr(p, "layer_id", None)
            if type(p_lid) is not int or p_lid <= 0:
                unverified.append(f"铺铜 {_prid} 的铜层信息无效，未纳入连通性判定")
                continue
            _fp_src = getattr(board, "filled_pours", None)
            fills = _fp_src.get(_prid) if isinstance(_fp_src, dict) else None
            if isinstance(fills, list) and fills:
                valid_paths: list[list] = []
                for fp in fills:
                    if isinstance(fp, dict) and fp.get("fill") is False:
                        continue
                    if isinstance(fp, dict) and isinstance(fp.get("path"), list) and fp["path"]:
                        valid_paths.append(fp["path"])
                    elif isinstance(fp, list) and fp:
                        valid_paths.append(fp)
                if valid_paths:
                    modeled_pour_ids.add(p.record_id)
                    for fp in valid_paths:
                        pour_islands.append((p_lid, fp))

    result = NetConnectivity(
        net=_st(net),
        pads=[(_st(p.designator), _st(p.pin)) for p in pads],
        track_count=len(raw_tracks),
        arc_count=modeled_arcs,
        via_count=len(vias),
        pour_island_count=len(pour_islands),
    )
    all_tracks = tracks + arc_segments
    if not pads:
        return result
    contacts: list[set[int]] = []
    if vias:
        layout = layer_layout if layer_layout is not None else load_via_layers(board)
        for via in vias:
            identity = _st(via.record_id) or "无图元 ID"
            layers = layout.contact_layers(via)
            if (layers is None or not via.source_position_known
                    or not _finite_nums(via.x_mil, via.y_mil, via.diameter_mil)
                    or via.diameter_mil <= 0):
                contacts.append(set())
                unverified.append(f"过孔 {identity} 的接触层或几何证据不足")
                continue
            contacts.append(layers)
            if set(via.unused_inner_layers) & layout.active:
                unverified.append(f"过孔 {identity} 有隐藏的内层焊盘")
            span = layout.drill_span(via)
            if span != OUTER_LAYERS:
                result.restricted_vias.append(
                    f"{identity}（铜层 {span[0]} ↔ {span[1]}，"
                    f"{mil_to_mm(via.x_mil):.4f}, {mil_to_mm(via.y_mil):.4f} mm）"
                )

    # 节点编号：pads | tracks(含圆弧弦段) | vias | pour_islands
    n_pad, n_track, n_via = len(pads), len(all_tracks), len(vias)
    uf = _UnionFind(n_pad + n_track + n_via + len(pour_islands))

    def pad_i(i: int) -> int:
        return i

    def track_i(i: int) -> int:
        return n_pad + i

    def via_i(i: int) -> int:
        return n_pad + n_track + i

    def island_i(i: int) -> int:
        return n_pad + n_track + n_via + i

    # 走线 - 焊盘
    geom_overflow = False
    for ti, t in enumerate(all_tracks):
        for pi, p in enumerate(pads):
            if pi in invalid_pads:
                continue
            if not _layer_ok(t.layer_id, p):
                continue
            d = point_to_segment(p.x_mil, p.y_mil, t.x1, t.y1, t.x2, t.y2)
            hit = _contact_check(d, p.radius_mil + t.width_mil / 2.0)
            if hit is None:
                geom_overflow = True
            elif hit:
                uf.union(pad_i(pi), track_i(ti))

    # 走线 - 走线（同层）
    for i in range(n_track):
        for j in range(i + 1, n_track):
            a, b = all_tracks[i], all_tracks[j]
            if a.layer_id != b.layer_id:
                continue
            d = segment_to_segment(a.x1, a.y1, a.x2, a.y2, b.x1, b.y1, b.x2, b.y2)
            hit = _contact_check(d, a.width_mil / 2.0 + b.width_mil / 2.0)
            if hit is None:
                geom_overflow = True
            elif hit:
                uf.union(track_i(i), track_i(j))

    # 走线 - 过孔
    for ti, t in enumerate(all_tracks):
        for vi, v in enumerate(vias):
            if t.layer_id not in contacts[vi]:
                continue
            d = point_to_segment(v.x_mil, v.y_mil, t.x1, t.y1, t.x2, t.y2)
            hit = _contact_check(d, v.diameter_mil / 2.0 + t.width_mil / 2.0)
            if hit is None:
                geom_overflow = True
            elif hit:
                uf.union(track_i(ti), via_i(vi))

    # 过孔 - 焊盘
    for vi, v in enumerate(vias):
        for pi, p in enumerate(pads):
            if pi in invalid_pads:
                continue
            layers = _pad_layers(p)
            if not contacts[vi] or (layers is not None and contacts[vi].isdisjoint(layers)):
                continue
            d = _pair_dist(v.x_mil, v.y_mil, p.x_mil, p.y_mil)
            hit = _contact_check(d, p.radius_mil + v.diameter_mil / 2.0)
            if hit is None:
                geom_overflow = True
            elif hit:
                uf.union(pad_i(pi), via_i(vi))

    # 过孔 - 过孔
    for i in range(len(vias)):
        for j in range(i + 1, len(vias)):
            if contacts[i].isdisjoint(contacts[j]):
                continue
            a, b = vias[i], vias[j]
            d = _pair_dist(a.x_mil, a.y_mil, b.x_mil, b.y_mil)
            hit = _contact_check(d, a.diameter_mil / 2.0 + b.diameter_mil / 2.0)
            if hit is None:
                geom_overflow = True
            elif hit:
                uf.union(via_i(i), via_i(j))

    if geom_overflow:
        unverified.append("部分铜图元坐标/尺寸运算溢出，无法确认连通性")

    # POURED 铜皮孤岛 - 焊盘 / 过孔 / 走线端点（显式开启 include_filled_pours 时生效）
    pour_parse_failed = False
    for ii, (p_lid, p_path) in enumerate(pour_islands):
        try:
            for pi, p in enumerate(pads):
                if pi in invalid_pads:
                    continue
                if not _layer_ok(p_lid, p):
                    continue
                if point_in_pour_island(p.x_mil, p.y_mil, p_path):
                    uf.union(pad_i(pi), island_i(ii))
            for vi, v in enumerate(vias):
                if p_lid not in contacts[vi]:
                    continue
                if point_in_pour_island(v.x_mil, v.y_mil, p_path):
                    uf.union(via_i(vi), island_i(ii))
            for ti, t in enumerate(all_tracks):
                if t.layer_id != p_lid:
                    continue
                if (
                    point_in_pour_island(t.x1, t.y1, p_path)
                    or point_in_pour_island(t.x2, t.y2, p_path)
                ):
                    uf.union(track_i(ti), island_i(ii))
        except ValueError as exc:
            pour_parse_failed = True
            unverified.append(f"POURED 铜皮几何解析受限（layer {p_lid}）：{exc}")

    groups: dict[int, list[tuple[str, str]]] = {}
    for pi, p in enumerate(pads):
        groups.setdefault(uf.find(pad_i(pi)), []).append((_st(p.designator), _st(p.pin)))

    result.groups = sorted((sorted(g) for g in groups.values()), key=lambda g: (-len(g), g))
    if len(result.groups) > 1:
        parse_stats = getattr(board, "parse_stats", None)
        bad_records = (
            parse_stats.get("bad_records", 0)
            if isinstance(parse_stats, dict)
            else getattr(parse_stats, "bad_records", 0)
        )
        if bad_records:
            unverified.append("PCB 存在无法解析的源码记录")
        copper = unmodeled_copper_reason(
            board,
            net,
            modeled_pour_ids=(set() if pour_parse_failed else modeled_pour_ids),
        )
        if copper:
            unverified.append(copper)
    # 即使最终只有一个分组，也要保留未验证图元记录：单焊盘网络若焊盘几何无效，
    # 求值器不能因“单组天然连通”而静默 PASS。
    result.uncertain = "；".join(unverified)
    return result


def analyze_board(
    board: PcbBoard,
    nets: list[str] | None = None,
    *,
    include_filled_pours: bool = False,
) -> dict[str, NetConnectivity]:
    """分析多个网络（默认全部有焊盘的网络）。"""
    if nets is None:
        nets = sorted({p.net for p in board.pads if isinstance(p.net, str) and p.net})
    elif isinstance(nets, str):
        nets = [nets]
    elif not isinstance(nets, (list, tuple, set, frozenset)):
        nets = []
    layout = load_via_layers(board)
    out: dict[str, NetConnectivity] = {}
    for raw_n in nets:
        n = _st(raw_n)
        if not n:
            continue
        out[n] = analyze_net(
            board,
            n,
            layer_layout=layout,
            include_filled_pours=include_filled_pours,
        )
    return out
