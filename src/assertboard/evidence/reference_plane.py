"""Measure gaps where a straight trace projects onto a filled reference pour."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .pcb import PcbTrack

EPS = 1e-7
JUNCTION_TOL_MIL = 0.1
POURED_TO_MIL = 10.0
Point = tuple[float, float]
Interval = tuple[float, float]


@dataclass(frozen=True)
class GapSegment:
    """One uncovered interval along a single straight trace."""

    track: PcbTrack
    start_mil: float
    end_mil: float
    p_start: Point
    p_end: Point
    at_track_start: bool
    at_track_end: bool

    @property
    def length_mil(self) -> float:
        return self.end_mil - self.start_mil


@dataclass(frozen=True)
class MergedReferenceGap:
    """A contiguous uncovered reference-plane gap, possibly spanning multiple connected trace segments."""

    length_mil: float
    segments: tuple[GapSegment, ...]
    midpoint_mil: Point
    complete: bool = True

    @property
    def is_cross_segment(self) -> bool:
        return len(self.segments) > 1


def _number(value: object) -> float:
    if type(value) not in (int, float):
        raise ValueError("覆铜轮廓缺少有效数值")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError("覆铜轮廓缺少有效数值") from exc
    if not math.isfinite(result):
        raise ValueError("覆铜轮廓缺少有效数值")
    return result


def _line_crossing(a: Point, b: Point, length: float) -> list[float]:
    x1, y1 = a
    x2, y2 = b
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2, length)):
        raise ValueError("覆铜轮廓交点参数非有限")
    y1 = 0.0 if abs(y1) <= EPS else y1
    y2 = 0.0 if abs(y2) <= EPS else y2
    if y1 == y2 == 0 and min(length, max(x1, x2)) - max(0, min(x1, x2)) > EPS:
        raise ValueError("走线投影与铜皮边界共线")
    if (y1 > 0) == (y2 > 0):
        return []
    if y1 == 0.0:
        return [x1]
    if y2 == 0.0:
        return [x2]
    sy = max(abs(y1), abs(y2))
    ay1 = abs(y1) / sy
    ay2 = abs(y2) / sy
    t = ay1 / (ay1 + ay2)
    x = (1.0 - t) * x1 + t * x2
    if not math.isfinite(x):
        raise ValueError("覆铜轮廓交点计算溢出")
    return [x]


def _circle_x_half_chord(radius: float, cy: float) -> float:
    if not (math.isfinite(radius) and math.isfinite(cy) and radius > 0):
        raise ValueError("覆铜圆或圆弧半径无效")
    if abs(cy) >= radius:
        return 0.0
    ratio = cy / radius
    return radius * math.sqrt(max(0.0, (1.0 - ratio) * (1.0 + ratio)))


def _arc_crossings(a: Point, b: Point, angle: float, length: float) -> list[float]:
    if not math.isfinite(angle):
        raise ValueError("覆铜圆弧的起止点或扫角无效")
    if abs(angle) < EPS:
        return _line_crossing(a, b, length)
    adx, ady = b[0] - a[0], b[1] - a[1]
    if not (math.isfinite(adx) and math.isfinite(ady)):
        raise ValueError("覆铜圆弧的起止点或扫角无效")
    chord = math.hypot(adx, ady)
    if abs(angle) >= 360 or not math.isfinite(chord) or chord <= EPS:
        raise ValueError("覆铜圆弧的起止点或扫角无效")
    sweep = math.radians(angle)
    tan_half = math.tan(sweep / 2)
    if tan_half == 0.0 or not math.isfinite(tan_half):
        raise ValueError("覆铜圆弧几何溢出或无效")
    offset = 0.5 / tan_half
    if not math.isfinite(offset):
        raise ValueError("覆铜圆弧几何溢出或无效")
    cx = a[0] / 2 + b[0] / 2 - ady * offset
    cy = a[1] / 2 + b[1] / 2 + adx * offset
    if not (math.isfinite(cx) and math.isfinite(cy)):
        raise ValueError("覆铜圆弧几何溢出或无效")
    rx, ry = a[0] - cx, a[1] - cy
    if not (math.isfinite(rx) and math.isfinite(ry)):
        raise ValueError("覆铜圆弧几何溢出或无效")
    radius = math.hypot(rx, ry)
    if not (math.isfinite(radius) and radius > 0):
        raise ValueError("覆铜圆弧几何溢出或无效")
    initial_angle = math.atan2(a[1] - cy, a[0] - cx)
    direction = math.copysign(1, angle)
    # Split at the y extrema so that the half-open crossing rule works for arcs too.
    turning_points = sorted(
        progress for extremum in (math.pi / 2, 3 * math.pi / 2)
        if EPS < (progress := ((extremum - initial_angle) * direction) % math.tau) < abs(sweep) - EPS
    )
    parts = [(0.0, a)]
    for progress in turning_points:
        phi = initial_angle + direction * progress
        parts.append((progress, (cx + radius * math.cos(phi), cy + radius * math.sin(phi))))
    parts.append((abs(sweep), b))

    crossings = []
    for (start_t, start), (end_t, end) in zip(parts, parts[1:]):
        start_y = 0.0 if abs(start[1]) <= EPS else start[1]
        end_y = 0.0 if abs(end[1]) <= EPS else end[1]
        if (start_y > 0) == (end_y > 0):
            continue
        if start_y == 0 or end_y == 0:
            crossings.append(start[0] if start_y == 0 else end[0])
            continue
        mid = initial_angle + direction * ((start_t + end_t) / 2)
        dx = _circle_x_half_chord(radius, cy)
        x_cross = cx + math.copysign(dx, math.cos(mid))
        if not math.isfinite(x_cross):
            raise ValueError("覆铜圆弧交点计算溢出")
        crossings.append(x_cross)
    return crossings


def _ring_intervals(ring: list, project, length: float) -> list[Interval]:
    if not isinstance(ring, list) or len(ring) < 4:
        raise ValueError("覆铜轮廓不完整")
    if ring[0] == "CIRCLE" and len(ring) in (4, 5):
        cx, cy = project(ring[1], ring[2])
        radius = _number(ring[3]) * POURED_TO_MIL
        if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(radius)) or radius <= 0:
            raise ValueError("覆铜圆的半径无效")
        if abs(cy) >= radius:
            return []
        dx = _circle_x_half_chord(radius, cy)
        lo, hi = cx - dx, cx + dx
        if not (math.isfinite(lo) and math.isfinite(hi)):
            raise ValueError("覆铜圆区间溢出")
        return [(lo, hi)]

    first = point = project(ring[0], ring[1])
    crossings = []
    index = 2
    while index < len(ring):
        angle = None
        if ring[index] == "L":
            index += 1
        elif ring[index] == "ARC" and index + 3 < len(ring):
            angle = _number(ring[index + 1])
            index += 2
        if index + 1 >= len(ring):
            raise ValueError("覆铜轮廓缺少端点")
        next_point = project(ring[index], ring[index + 1])
        if angle is None:
            crossings.extend(_line_crossing(point, next_point, length))
        else:
            crossings.extend(_arc_crossings(point, next_point, angle, length))
        point = next_point
        index += 2
    if math.dist(point, first) > EPS:
        crossings.extend(_line_crossing(point, first, length))
    crossings.sort()
    if len(crossings) % 2:
        raise ValueError("覆铜闭合轮廓的穿越点不成对")
    return list(zip(crossings[::2], crossings[1::2]))


def _uncovered(intervals: list[Interval], low: float, high: float) -> list[Interval]:
    gaps = []
    for start, end in sorted(intervals):
        if end <= low:
            continue
        if start >= high:
            break
        if start > low + EPS:
            gaps.append((low, start))
        low = max(low, min(end, high))
    if high > low + EPS:
        gaps.append((low, high))
    return gaps


def extract_pour_copper_paths(fills: object) -> list[list] | None:
    """从 POURED pourFill 提取正铜覆盖路径列表（每项为 [外环, *孔环]）。

    兼容两种原生条目格式：
      - dict {"fill": True, "path": [...]}：正铜多边形（fill=False 的热焊盘/非铺铜笔画跳过）
      - list [ring, ...]：无包装字典的裸正铜路径（部分原生工程格式）
    遇到结构非法条目返回 None，由调用方按证据不完整判 UNVERIFIABLE。
    """
    if not isinstance(fills, list) or not fills:
        return None
    paths: list[list] = []
    for fp in fills:
        if isinstance(fp, dict):
            flag = fp.get("fill")
            if type(flag) is not bool:
                return None
            if not flag:
                continue
            p = fp.get("path")
            if not isinstance(p, list) or not p:
                return None
            paths.append(p)
        elif isinstance(fp, list) and fp:
            paths.append(fp)
        else:
            return None
    return paths


def reference_gaps(track: PcbTrack, filled_paths: list[list]) -> list[Interval]:
    """Return uncovered distances along the trace centerline, in mil."""
    if not isinstance(track, PcbTrack):
        raise ValueError("走线对象无效")
    if not isinstance(filled_paths, (list, tuple)):
        raise ValueError("覆铜填充列表格式无效")
    try:
        tx1, ty1 = _number(track.x1), _number(track.y1)
        tx2, ty2 = _number(track.x2), _number(track.y2)
    except ValueError as exc:
        raise ValueError("走线中心线坐标无效") from exc
    dx, dy = tx2 - tx1, ty2 - ty1
    if not (math.isfinite(dx) and math.isfinite(dy)):
        raise ValueError("走线中心线坐标超出可计算范围")
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= EPS:
        raise ValueError("走线中心线无有效长度")
    ux, uy = dx / length, dy / length

    def project(x, y):
        # This POURED representation stores positions in tens of mil, unlike PCB LINE.
        x = _number(x) * POURED_TO_MIL - tx1
        y = _number(y) * POURED_TO_MIL - ty1
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("覆铜轮廓坐标超出可计算范围")
        return x * ux + y * uy, y * ux - x * uy

    coverage = []
    for path in filled_paths:
        if not isinstance(path, list) or not path:
            raise ValueError("覆铜填充缺少外轮廓")
        outer, *holes = [_ring_intervals(ring, project, length) for ring in path]
        cutouts = [interval for hole in holes for interval in hole]
        for start, end in outer:
            coverage.extend(_uncovered(cutouts, max(0.0, start), min(length, end)))
    return _uncovered(coverage, 0.0, length)


def point_in_pour_island(x_mil: float, y_mil: float, path: list) -> bool:
    """判断点 (x_mil, y_mil) 是否落在单个 POURED 铜皮孤岛 path=[outer, *holes] 内（含弧段边界）。"""
    if not isinstance(path, list) or not path:
        raise ValueError("覆铜填充缺少外轮廓")
    x_mil = _number(x_mil)
    y_mil = _number(y_mil)

    def _test_at(py: float) -> bool:
        def project(x, y):
            px = _number(x) * POURED_TO_MIL - x_mil
            py_rel = _number(y) * POURED_TO_MIL - py
            if not math.isfinite(px) or not math.isfinite(py_rel):
                raise ValueError("覆铜轮廓坐标超出可计算范围")
            return px, py_rel

        outer, *holes = [_ring_intervals(ring, project, 1.0) for ring in path]
        in_outer = any(start - EPS <= 0.0 <= end + EPS for start, end in outer)
        if not in_outer:
            return False
        for hole in holes:
            if any(start + EPS < 0.0 < end - EPS for start, end in hole):
                return False
        return True

    try:
        return _test_at(y_mil)
    except ValueError as exc:
        if "共线" in str(exc) or "不成对" in str(exc):
            return _test_at(y_mil + 1e-4)
        raise


def _point_along(track: PcbTrack, distance_mil: float, length_mil: float) -> Point:
    frac = max(0.0, min(1.0, distance_mil / length_mil))
    if frac == 0.0:
        return (track.x1, track.y1)
    if frac == 1.0:
        return (track.x2, track.y2)
    return (
        track.x1 * (1.0 - frac) + track.x2 * frac,
        track.y1 * (1.0 - frac) + track.y2 * frac,
    )


def _chain_midpoint(chain: list[tuple[GapSegment, bool]]) -> Point:
    """Midpoint along the cumulative arclength of an ordered chain of (GapSegment, reversed)."""
    total = math.fsum(seg.length_mil for seg, _ in chain)
    half = total / 2.0
    acc = 0.0
    for seg, rev in chain:
        seg_len = seg.length_mil
        if acc + seg_len >= half - EPS:
            offset = half - acc
            frac = max(0.0, min(1.0, offset / seg_len)) if seg_len > EPS else 0.5
            a, b = (seg.p_end, seg.p_start) if rev else (seg.p_start, seg.p_end)
            return (
                a[0] * (1.0 - frac) + b[0] * frac,
                a[1] * (1.0 - frac) + b[1] * frac,
            )
        acc += seg_len
    last_seg, rev = chain[-1]
    return last_seg.p_start if rev else last_seg.p_end


def merge_connected_gaps(track_gaps: list[tuple[PcbTrack, list[Interval]]]) -> list[MergedReferenceGap]:
    """Merge uncovered gaps that meet at shared straight-trace endpoints into continuous chains."""
    pieces: list[GapSegment] = []
    seen: set[tuple] = set()
    incomplete_pieces: set[int] = set()
    if not isinstance(track_gaps, (list, tuple)):
        return []
    for item in track_gaps:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        track, intervals = item
        if not isinstance(track, PcbTrack) or not isinstance(intervals, (list, tuple)):
            continue
        try:
            length = float(track.length_mil)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(length) or length <= EPS:
            continue
        a, b = (track.x1, track.y1), (track.x2, track.y2)
        if not (math.isfinite(a[0]) and math.isfinite(a[1]) and math.isfinite(b[0]) and math.isfinite(b[1])):
            continue
        for interval in intervals:
            if not isinstance(interval, (list, tuple)) or len(interval) != 2:
                continue
            try:
                start, end = float(interval[0]), float(interval[1])
            except (TypeError, ValueError, OverflowError):
                continue
            if not (math.isfinite(start) and math.isfinite(end)):
                continue
            start, end = max(0.0, start), min(length, end)
            if end - start <= EPS:
                continue
            # Duplicate exports (including reversed records) are one physical path.
            # Keep exact trace endpoints separate from the looser junction tolerance.
            lo, hi = (start, end) if a <= b else (length - end, length - start)
            quant_overflow = False
            try:
                lo_scaled = lo / EPS
                hi_scaled = hi / EPS
                if not (math.isfinite(lo_scaled) and math.isfinite(hi_scaled)):
                    raise OverflowError
                span_key: tuple = ("q", round(lo_scaled), round(hi_scaled))
            except (OverflowError, ValueError):
                quant_overflow = True
                span_key = ("raw", lo, hi)
            p_start = _point_along(track, start, length)
            p_end = _point_along(track, end, length)
            if not (
                math.isfinite(p_start[0]) and math.isfinite(p_start[1])
                and math.isfinite(p_end[0]) and math.isfinite(p_end[1])
            ):
                continue
            key = (track.net, track.layer_id, min(a, b), max(a, b), span_key)
            if key in seen:
                continue
            seen.add(key)
            if quant_overflow:
                incomplete_pieces.add(len(pieces))
            pieces.append(GapSegment(
                track=track,
                start_mil=start,
                end_mil=end,
                p_start=p_start,
                p_end=p_end,
                at_track_start=start <= EPS,
                at_track_end=end >= length - EPS,
            ))
    if not pieces:
        return []

    # Adjacency by piece index and end index (0 = start end, 1 = end end):
    # adj[(i, end_i)] -> list of (j, end_j) where piece i's end_i touches piece j's end_j at a track endpoint.
    adj: dict[tuple[int, int], list[tuple[int, int]]] = {(i, e): [] for i in range(len(pieces)) for e in (0, 1)}
    # Index only endpoints that actually reach a junction, including adjacent grid cells.
    cells = {}
    for i, piece in enumerate(pieces):
        track = piece.track
        for end, point, touches in ((0, piece.p_start, piece.at_track_start),
                                    (1, piece.p_end, piece.at_track_end)):
            if not touches:
                continue
            try:
                vx = point[0] / JUNCTION_TOL_MIL
                vy = point[1] / JUNCTION_TOL_MIL
            except (OverflowError, ValueError, ZeroDivisionError):
                incomplete_pieces.add(i)
                continue
            if not (math.isfinite(vx) and math.isfinite(vy)) or abs(vx) > 1e15 or abs(vy) > 1e15:
                incomplete_pieces.add(i)
                continue
            x, y = math.floor(vx), math.floor(vy)
            for xx in range(x - 1, x + 2):
                for yy in range(y - 1, y + 2):
                    for j, other_end, other_point in cells.get((track.net, track.layer_id, xx, yy), ()):
                        if i == j or (track.record_id and track.record_id == pieces[j].track.record_id):
                            continue
                        try:
                            dist = math.dist(point, other_point)
                        except (OverflowError, ValueError):
                            incomplete_pieces.add(i)
                            incomplete_pieces.add(j)
                            continue
                        if not math.isfinite(dist):
                            incomplete_pieces.add(i)
                            incomplete_pieces.add(j)
                            continue
                        if dist <= JUNCTION_TOL_MIL:
                            adj[i, end].append((j, other_end))
                            adj[j, other_end].append((i, end))
            cells.setdefault((track.net, track.layer_id, x, y), []).append((i, end, point))

    visited_comp: set[int] = set()
    merged: list[MergedReferenceGap] = []
    for start_idx in range(len(pieces)):
        if start_idx in visited_comp:
            continue
        # Discover connected component of gap pieces
        comp: list[int] = []
        stack = [start_idx]
        visited_comp.add(start_idx)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for end_idx in (0, 1):
                for nxt, _ in adj[(cur, end_idx)]:
                    if nxt not in visited_comp:
                        visited_comp.add(nxt)
                        stack.append(nxt)
        comp_complete = not any(u in incomplete_pieces for u in comp)
        if len(comp) == 1:
            seg = pieces[comp[0]]
            mid = (seg.p_start[0] / 2.0 + seg.p_end[0] / 2.0, seg.p_start[1] / 2.0 + seg.p_end[1] / 2.0)
            merged.append(MergedReferenceGap(seg.length_mil, (seg,), mid, complete=comp_complete))
            continue

        # An open chain or a ring has one continuation at most at each end.
        # Walk it once, without truncating long traces or using the recursion stack.
        if all(len(adj[u, e]) <= 1 for u in comp for e in (0, 1)):
            u, entry = next(((u, e) for u in comp for e in (0, 1) if not adj[u, e]), (start_idx, 0))
            chain = []
            for _ in comp:
                chain.append((pieces[u], entry == 1))
                links = adj[u, 1 - entry]
                if not links:
                    break
                u, entry = links[0]
            merged.append(MergedReferenceGap(
                math.fsum(seg.length_mil for seg, _ in chain),
                tuple(seg for seg, _ in chain), _chain_midpoint(chain),
                complete=comp_complete,
            ))
            continue

        # On branches, a bounded search can prove a violation but cannot certify a pass.
        # Enter piece u at entry_end (0 or 1), exit at 1 - entry_end.
        best_len = -1.0
        best_chain: list[tuple[GapSegment, bool]] = []
        comp_sorted = sorted(comp)
        max_depth = min(len(comp_sorted), 16)
        remaining = 50000
        complete = comp_complete

        def dfs(
            u: int,
            entry_end: int,
            used: set[int],
            chain: list[tuple[GapSegment, bool]],
            acc_len: float,
            depth_limit: int,
        ) -> None:
            nonlocal best_len, best_chain, remaining, complete
            if not remaining:
                complete = False
                return
            remaining -= 1
            if acc_len > best_len + EPS:
                best_len = acc_len
                best_chain = list(chain)
            if len(used) >= depth_limit:
                if any(v not in used for v, _ in adj[u, 1 - entry_end]):
                    complete = False
                return
            exit_end = 1 - entry_end
            for v, v_entry in adj[(u, exit_end)]:
                if v in used:
                    continue
                used.add(v)
                seg_v = pieces[v]
                chain.append((seg_v, v_entry == 1))
                dfs(v, v_entry, used, chain, acc_len + seg_v.length_mil, depth_limit)
                chain.pop()
                used.remove(v)

        for u in comp_sorted:
            seg_u = pieces[u]
            for entry_end in (0, 1):
                dfs(u, entry_end, {u}, [(seg_u, entry_end == 1)], seg_u.length_mil, max_depth)

        merged.append(MergedReferenceGap(
            length_mil=best_len,
            segments=tuple(seg for seg, _ in best_chain),
            midpoint_mil=_chain_midpoint(best_chain),
            complete=complete,
        ))
    return merged


def _ring_boundary_primitives(ring: list) -> list[tuple]:
    """把单个 POURED 轮廓环解析为**解析边界基元**（坐标单位 mil）。

    返回元素形式：
    - ``("L", x1, y1, x2, y2)`` 直线段；
    - ``("A", cx, cy, r, a0_rad, sweep_rad)`` 圆弧（圆心、半径、起始角与有符号扫角）；
    - ``("C", cx, cy, r)`` 整圆。

    圆弧圆心与角度口径与 `_ring_intervals` / `_arc_crossings` 完全一致，不做多边形弦逼近，
    因此点到边界的距离是解析精确值而非采样近似值。结构非法或含非有限数值时抛 `ValueError`。
    """
    if not isinstance(ring, list) or len(ring) < 4:
        raise ValueError("覆铜轮廓不完整")
    scale = POURED_TO_MIL
    if ring[0] == "CIRCLE":
        if len(ring) not in (4, 5):
            raise ValueError("覆铜圆格式无效")
        cx, cy, radius = _number(ring[1]) * scale, _number(ring[2]) * scale, _number(ring[3]) * scale
        if not all(math.isfinite(v) for v in (cx, cy, radius)) or radius <= 0:
            raise ValueError("覆铜圆的半径或圆心无效")
        return [("C", cx, cy, radius)]

    first = point = (_number(ring[0]) * scale, _number(ring[1]) * scale)
    if not all(math.isfinite(v) for v in point):
        raise ValueError("覆铜轮廓起点坐标无效")
    prims: list[tuple] = []
    index = 2
    n = len(ring)
    while index < n:
        angle = None
        if ring[index] == "L":
            index += 1
        elif ring[index] == "ARC" and index + 3 < n:
            angle = _number(ring[index + 1])
            index += 2
        if index + 1 >= n:
            raise ValueError("覆铜轮廓缺少端点")
        nxt = (_number(ring[index]) * scale, _number(ring[index + 1]) * scale)
        if not all(math.isfinite(v) for v in nxt):
            raise ValueError("覆铜轮廓端点坐标无效")
        cdx_seg, cdy_seg = nxt[0] - point[0], nxt[1] - point[1]
        if not (math.isfinite(cdx_seg) and math.isfinite(cdy_seg)):
            raise ValueError("覆铜轮廓线段差值溢出")
        chord = math.hypot(cdx_seg, cdy_seg)
        if not math.isfinite(chord):
            raise ValueError("覆铜轮廓线段长度溢出")
        if angle is None or abs(angle) < EPS:
            if chord > EPS:
                prims.append(("L", point[0], point[1], nxt[0], nxt[1]))
        else:
            if not math.isfinite(angle) or abs(angle) >= 360.0 or chord <= EPS:
                raise ValueError("覆铜圆弧的起止点或扫角无效")
            sweep = math.radians(angle)
            tan_half = math.tan(sweep / 2.0)
            if tan_half == 0.0 or not math.isfinite(tan_half):
                raise ValueError("覆铜圆弧半径无效")
            offset = 0.5 / tan_half
            if not math.isfinite(offset):
                raise ValueError("覆铜圆弧半径无效")
            cx = point[0] / 2.0 + nxt[0] / 2.0 - cdy_seg * offset
            cy = point[1] / 2.0 + nxt[1] / 2.0 + cdx_seg * offset
            rx, ry = point[0] - cx, point[1] - cy
            if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(rx) and math.isfinite(ry)):
                raise ValueError("覆铜圆弧半径无效")
            radius = math.hypot(rx, ry)
            if not (math.isfinite(radius) and radius > 0):
                raise ValueError("覆铜圆弧半径无效")
            a0 = math.atan2(point[1] - cy, point[0] - cx)
            prims.append(("A", cx, cy, radius, a0, sweep))
        point = nxt
        index += 2
    cdx, cdy = point[0] - first[0], point[1] - first[1]
    if not (math.isfinite(cdx) and math.isfinite(cdy)):
        raise ValueError("覆铜轮廓闭合边差值溢出")
    if math.hypot(cdx, cdy) > EPS:
        prims.append(("L", point[0], point[1], first[0], first[1]))
    return prims


def _point_to_primitive_distance(px: float, py: float, prim: tuple) -> float:
    from .connectivity import point_to_segment

    kind = prim[0]
    if kind == "L":
        _, x1, y1, x2, y2 = prim
        d = point_to_segment(px, py, x1, y1, x2, y2)
        return d if math.isfinite(d) else math.inf
    elif kind == "C":
        _, cx, cy, r = prim
        dx, dy = px - cx, py - cy
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return math.inf
        d = abs(math.hypot(dx, dy) - r)
        return d if math.isfinite(d) else math.inf
    else:
        _, cx, cy, r, a0, sweep = prim
        dx, dy = px - cx, py - cy
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return math.inf
        d_center = math.hypot(dx, dy)
        if not math.isfinite(d_center):
            return math.inf
        if d_center <= 0:
            return r if math.isfinite(r) else math.inf
        ang = math.atan2(dy, dx)
        if sweep >= 0:
            rel = (ang - a0) % math.tau
            on_arc = rel <= sweep + 1e-7
        else:
            rel = (a0 - ang) % math.tau
            on_arc = rel <= (-sweep) + 1e-7
        if on_arc:
            d = abs(d_center - r)
            return d if math.isfinite(d) else math.inf
        p_s = (cx + r * math.cos(a0), cy + r * math.sin(a0))
        p_e = (cx + r * math.cos(a0 + sweep), cy + r * math.sin(a0 + sweep))
        dsx, dsy = px - p_s[0], py - p_s[1]
        dex, dey = px - p_e[0], py - p_e[1]
        if not all(math.isfinite(v) for v in (dsx, dsy, dex, dey)):
            return math.inf
        d = min(math.hypot(dsx, dsy), math.hypot(dex, dey))
        return d if math.isfinite(d) else math.inf


def point_to_pour_copper_distance_mil(x_mil: float, y_mil: float, path: list) -> float:
    """点到单个 POURED 铜皮孤岛 ``path=[外环, *孔环]`` 铜边的最短距离（mil，解析精确）。

    - 点落在铜皮内（在外环内且不在孔环内）返回 ``0.0``（与 `point_in_pour_island` 同口径）；
    - 点落在铜皮外（含落在内孔挖空区）返回点到所有外环/孔环边界的最短距离。
    因此半径为 R 的圆与该铜皮重叠当且仅当「圆心到铜边距离 <= R」（R>=0）。
    结构非法或坐标非有限时抛 `ValueError`。
    """
    px, py = _number(x_mil), _number(y_mil)
    if not (math.isfinite(px) and math.isfinite(py)):
        raise ValueError("参考点坐标无效")
    if not isinstance(path, list) or not path:
        raise ValueError("覆铜填充缺少外轮廓")
    if point_in_pour_island(px, py, path):
        return 0.0
    best = math.inf
    for ring in path:
        for prim in _ring_boundary_primitives(ring):
            d = _point_to_primitive_distance(px, py, prim)
            if d < best:
                best = d
    if not math.isfinite(best):
        raise ValueError("覆铜轮廓无有效边界距离")
    return best


def pour_copper_bbox_mil(paths: list) -> tuple[float, float, float, float]:
    """计算一组 POURED 孤岛 ``path`` 列表的精确总包络 ``(xmin, ymin, xmax, ymax)``（mil）。

    圆弧极值按圆心角所在区间内的象限点精确求得，不做多边形近似；结构非法抛 `ValueError`。
    """
    if not isinstance(paths, list) or not paths:
        raise ValueError("POURED 路径列表为空")
    xs: list[float] = []
    ys: list[float] = []
    for path in paths:
        if not isinstance(path, list) or not path:
            raise ValueError("覆铜填充缺少外轮廓")
        for ring in path:
            for prim in _ring_boundary_primitives(ring):
                kind = prim[0]
                if kind == "L":
                    _, x1, y1, x2, y2 = prim
                    pts = [(x1, y1), (x2, y2)]
                elif kind == "C":
                    _, cx, cy, r = prim
                    pts = [(cx - r, cy - r), (cx + r, cy + r)]
                else:
                    _, cx, cy, r, a0, sweep = prim
                    cands = [a0, a0 + sweep]
                    for k in range(4):
                        qa = k * math.pi / 2.0
                        if sweep >= 0:
                            if (qa - a0) % math.tau <= sweep + 1e-9:
                                cands.append(qa)
                        elif (a0 - qa) % math.tau <= (-sweep) + 1e-9:
                            cands.append(qa)
                    pts = [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in cands]
                for px, py in pts:
                    if not (math.isfinite(px) and math.isfinite(py)):
                        raise ValueError("覆铜包络点坐标非有限")
                    xs.append(px)
                    ys.append(py)
    if not xs or not ys:
        raise ValueError("覆铜包络为空")
    return (min(xs), min(ys), max(xs), max(ys))


def _angle_on_arc(ang: float, a0: float, sweep: float) -> bool:
    if sweep >= 0:
        return (ang - a0) % math.tau <= sweep + 1e-7
    return (a0 - ang) % math.tau <= (-sweep) + 1e-7


def _segment_hits_arc(x1: float, y1: float, x2: float, y2: float, prim: tuple) -> bool:
    """精确判断线段与圆/圆弧是否相交（解二次方程并筛选扫角区间，不靠采样）。"""
    _, cx, cy, r = prim[:4]
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2, cx, cy, r)) or r < 0:
        raise ValueError("线段与覆铜圆弧求交参数非有限")
    dx, dy = x2 - x1, y2 - y1
    fx, fy = x1 - cx, y1 - cy
    if not (math.isfinite(dx) and math.isfinite(dy) and math.isfinite(fx) and math.isfinite(fy)):
        raise ValueError("线段与覆铜圆弧差值溢出")
    if math.hypot(dx, dy) <= 1e-12:
        if abs(math.hypot(fx, fy) - r) <= 1e-7:
            if prim[0] == "C" or _angle_on_arc(math.atan2(fy, fx), prim[4], prim[5]):
                return True
        return False
    qa = dx * dx + dy * dy
    qb = 2.0 * (fx * dx + fy * dy)
    qc = fx * fx + fy * fy - r * r
    disc = qb * qb - 4.0 * qa * qc
    disc_tol = -1e-9
    use_scaled = False
    sdx = sdy = sfx = sfy = 0.0
    if not (math.isfinite(qa) and math.isfinite(qb) and math.isfinite(qc) and math.isfinite(disc)):
        scale = max(abs(dx), abs(dy), abs(fx), abs(fy), r)
        sdx, sdy = dx / scale, dy / scale
        sfx, sfy, sr = fx / scale, fy / scale, r / scale
        qa = sdx * sdx + sdy * sdy
        qb = 2.0 * (sfx * sdx + sfy * sdy)
        qc = sfx * sfx + sfy * sfy - sr * sr
        disc = qb * qb - 4.0 * qa * qc
        s2 = scale * scale
        disc_tol = -1e-9 / s2 if math.isfinite(s2) else -1e-12
        use_scaled = True
    if disc < disc_tol:
        return False
    sq = math.sqrt(max(0.0, disc))
    for t in ((-qb - sq) / (2.0 * qa), (-qb + sq) / (2.0 * qa)):
        if -1e-9 <= t <= 1.0 + 1e-9:
            if prim[0] == "C":
                return True
            qx, qy = (sfx + t * sdx, sfy + t * sdy) if use_scaled else (fx + t * dx, fy + t * dy)
            if _angle_on_arc(math.atan2(qy, qx), prim[4], prim[5]):
                return True
    return False


def _segment_to_primitive_distance_mil(x1: float, y1: float, x2: float, y2: float, prim: tuple) -> float:
    """线段中心线到边界基元（L/A/C）的精确最短距离（mil，解析解非弦离散）。"""
    from .connectivity import point_to_segment, segment_to_segment

    if prim[0] == "L":
        return float(segment_to_segment(x1, y1, x2, y2, prim[1], prim[2], prim[3], prim[4]))
    if _segment_hits_arc(x1, y1, x2, y2, prim):
        return 0.0
    dx, dy = x2 - x1, y2 - y1
    ln = math.hypot(dx, dy)
    if not math.isfinite(ln):
        raise ValueError("线段长度溢出")
    cands = [
        _point_to_primitive_distance(x1, y1, prim),
        _point_to_primitive_distance(x2, y2, prim),
    ]
    _, cx, cy, r = prim[:4]
    if prim[0] == "A":
        a0, sweep = prim[4], prim[5]
        for ang in (a0, a0 + sweep):
            qx, qy = cx + r * math.cos(ang), cy + r * math.sin(ang)
            cands.append(float(point_to_segment(qx, qy, x1, y1, x2, y2)))
    if ln > 1e-12:
        ux, uy = dx / ln, dy / ln
        nx, ny = -uy, ux
        for sign in (1.0, -1.0):
            qx, qy = cx + sign * r * nx, cy + sign * r * ny
            if not (math.isfinite(qx) and math.isfinite(qy)):
                raise ValueError("线段到覆铜边界投影点溢出")
            wx, wy = qx - x1, qy - y1
            if not (math.isfinite(wx) and math.isfinite(wy)):
                raise ValueError("线段到覆铜边界投影差值溢出")
            t = (wx * ux + wy * uy) / ln
            if 0.0 <= t <= 1.0 and (prim[0] == "C" or _angle_on_arc(math.atan2(qy - cy, qx - cx), a0, sweep)):
                cands.append(math.hypot(wx - t * dx, wy - t * dy))
    if any(not math.isfinite(c) for c in cands):
        raise ValueError("线段到覆铜边界距离非有限")
    return min(cands)


def segment_to_pour_copper_distance_mil(x1_mil: float, y1_mil: float, x2_mil: float, y2_mil: float, path: list) -> float:
    """线段中心线到单个 POURED 铜皮孤岛的精确最短距离（mil）。

    线段任一点落在铜皮内（含穿过铜皮或接触边界）返回 ``0.0``；落在内孔挖空区或铜皮外侧时
    返回线段到该孤岛外环/孔环边界的解析最小距离。配合胶囊半径 r（线宽/2），
    线宽为 ``2r`` 的走线铜边与该孤岛重叠当且仅当返回值 ``<= r``。
    """
    vals = [_number(v) for v in (x1_mil, y1_mil, x2_mil, y2_mil)]
    if not all(math.isfinite(v) for v in vals):
        raise ValueError("参考线段坐标无效")
    if point_in_pour_island(vals[0], vals[1], path) or point_in_pour_island(vals[2], vals[3], path):
        return 0.0
    best = math.inf
    for ring in path:
        for prim in _ring_boundary_primitives(ring):
            d = _segment_to_primitive_distance_mil(vals[0], vals[1], vals[2], vals[3], prim)
            if d <= 1e-7:
                return 0.0
            if d < best:
                best = d
    if not math.isfinite(best):
        raise ValueError("覆铜轮廓无有效边界距离")
    return best


def _rotated_rect_corners(cx: float, cy: float, w: float, h: float, angle_deg: float) -> list[tuple[float, float]]:
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    pts: list[tuple[float, float]] = []
    for sx, sy in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
        lx, ly = sx * w / 2.0, sy * h / 2.0
        pts.append((cx + lx * ca - ly * sa, cy + lx * sa + ly * ca))
    return pts


def rotated_rect_to_pour_copper_distance_mil(
    cx_mil: float, cy_mil: float, w_mil: float, h_mil: float, angle_deg: float, path: list
) -> float:
    """旋转矩形（焊盘/铜块）到单个 POURED 铜皮孤岛的最短铜边净距（mil，重叠为 0）。"""
    from .geometry import point_rect_distance

    cx, cy, w, h, ang = [_number(v) for v in (cx_mil, cy_mil, w_mil, h_mil, angle_deg)]
    if w < 0 or h < 0:
        raise ValueError("旋转矩形宽高不能为负")
    corners = _rotated_rect_corners(cx, cy, w, h, ang)
    edges = [(*corners[i], *corners[(i + 1) % 4]) for i in range(4)]
    best = min(segment_to_pour_copper_distance_mil(*e, path) for e in edges)
    if best <= 1e-7 or point_in_pour_island(cx, cy, path):
        return 0.0
    # 若某个铺铜孤岛整体落在矩形内部而矩形四边未接触铜边，外环起点会落在矩形内
    for prim in _ring_boundary_primitives(path[0]):
        if prim[0] == "L":
            px, py = prim[1], prim[2]
        elif prim[0] == "C":
            px, py = prim[1] + prim[3], prim[2]
        else:
            px, py = prim[1] + prim[3] * math.cos(prim[4]), prim[2] + prim[3] * math.sin(prim[4])
        if point_rect_distance(px, py, cx, cy, w, h, ang) <= 1e-6 and point_in_pour_island(px, py, path):
            return 0.0
    return best


def _circle_arc_intersections(cx1: float, cy1: float, r1: float, cx2: float, cy2: float, r2: float) -> list[tuple[float, float]]:
    if not all(math.isfinite(v) for v in (cx1, cy1, r1, cx2, cy2, r2)) or r1 < 0 or r2 < 0:
        raise ValueError("覆铜圆弧求交参数无效")
    dx, dy = cx2 - cx1, cy2 - cy1
    d = math.hypot(dx, dy)
    if not math.isfinite(d):
        if math.isfinite(r1 + r2):
            return []
        raise ValueError("覆铜圆弧求交距离溢出")
    if d <= 1e-12:
        return []
    scale = max(r1, r2, d)
    sr1, sr2, sd = r1 / scale, r2 / scale, d / scale
    eps_s = 1e-7 / scale
    if sd > sr1 + sr2 + eps_s or sd < abs(sr1 - sr2) - eps_s:
        return []
    sa = (sr1 * sr1 - sr2 * sr2 + sd * sd) / (2.0 * sd)
    sh = math.sqrt(max(0.0, sr1 * sr1 - sa * sa))
    a, h = sa * scale, sh * scale
    ux, uy = dx / d, dy / d
    mx, my = cx1 + a * ux, cy1 + a * uy
    ox, oy = -uy * h, ux * h
    pts = [(mx + ox, my + oy), (mx - ox, my - oy)] if h > 1e-12 else [(mx, my)]
    if not all(math.isfinite(px) and math.isfinite(py) for px, py in pts):
        raise ValueError("覆铜圆弧交点坐标溢出")
    return pts


def _primitive_endpoints(prim: tuple) -> list[tuple[float, float]]:
    if prim[0] == "L":
        return [(prim[1], prim[2]), (prim[3], prim[4])]
    if prim[0] == "C":
        return []
    _, cx, cy, r, a0, sweep = prim
    return [
        (cx + r * math.cos(a0), cy + r * math.sin(a0)),
        (cx + r * math.cos(a0 + sweep), cy + r * math.sin(a0 + sweep)),
    ]


def _primitive_to_primitive_distance_mil(p1: tuple, p2: tuple) -> float:
    """两个边界基元（L/A/C）之间的精确最短距离（mil）。"""
    if p1[0] == "L":
        return _segment_to_primitive_distance_mil(p1[1], p1[2], p1[3], p1[4], p2)
    if p2[0] == "L":
        return _segment_to_primitive_distance_mil(p2[1], p2[2], p2[3], p2[4], p1)
    # 两边均为圆或圆弧
    _, cx1, cy1, r1 = p1[:4]
    _, cx2, cy2, r2 = p2[:4]
    for qx, qy in _circle_arc_intersections(cx1, cy1, r1, cx2, cy2, r2):
        if (p1[0] == "C" or _angle_on_arc(math.atan2(qy - cy1, qx - cx1), p1[4], p1[5])) and (
            p2[0] == "C" or _angle_on_arc(math.atan2(qy - cy2, qx - cx2), p2[4], p2[5])
        ):
            return 0.0
    cands = [
        _point_to_primitive_distance(qx, qy, p2) for qx, qy in _primitive_endpoints(p1)
    ] + [
        _point_to_primitive_distance(qx, qy, p1) for qx, qy in _primitive_endpoints(p2)
    ]
    dx = cx2 - cx1
    dy = cy2 - cy1
    if not (math.isfinite(dx) and math.isfinite(dy)):
        raise ValueError("基元间距离非有限")
    d_center = math.hypot(dx, dy)
    if not math.isfinite(d_center):
        raise ValueError("基元间距离非有限")
    if d_center > 1e-12:
        ux, uy = dx / d_center, dy / d_center
        for s1 in (1.0, -1.0):
            for s2 in (1.0, -1.0):
                q1x, q1y = cx1 + s1 * r1 * ux, cy1 + s1 * r1 * uy
                q2x, q2y = cx2 + s2 * r2 * ux, cy2 + s2 * r2 * uy
                if not all(math.isfinite(v) for v in (q1x, q1y, q2x, q2y)):
                    raise ValueError("基元间距离非有限")
                ok1 = p1[0] == "C" or _angle_on_arc(math.atan2(q1y - cy1, q1x - cx1), p1[4], p1[5])
                ok2 = p2[0] == "C" or _angle_on_arc(math.atan2(q2y - cy2, q2x - cx2), p2[4], p2[5])
                if ok1 and ok2:
                    ddx, ddy = q1x - q2x, q1y - q2y
                    if not (math.isfinite(ddx) and math.isfinite(ddy)):
                        raise ValueError("基元间距离非有限")
                    cands.append(math.hypot(ddx, ddy))
    # 同心圆/弧角度区间若相交必有一方端点落在另一方区间内，已由端点到基元距离覆盖
    if not cands or not all(math.isfinite(d) for d in cands):
        raise ValueError("基元间距离非有限")
    return min(cands)


def pour_paths_pair_distance_mil(paths1: list, paths2: list) -> float:
    """两组铺铜实际铜皮之间的精确最小铜边净距（mil，重叠为 0；异常抛 ValueError）。"""
    if not isinstance(paths1, list) or not paths1 or not isinstance(paths2, list) or not paths2:
        raise ValueError("铺铜正铜孤岛列表为空")
    prims1: list[tuple] = []
    for p in paths1:
        if not isinstance(p, list) or not p:
            raise ValueError("覆铜填充缺少外轮廓")
        for ring in p:
            prims1.extend(_ring_boundary_primitives(ring))
    prims2: list[tuple] = []
    for p in paths2:
        if not isinstance(p, list) or not p:
            raise ValueError("覆铜填充缺少外轮廓")
        for ring in p:
            prims2.extend(_ring_boundary_primitives(ring))
    # 包含关系（无边界相交但一个区域整体在另一个内部）检查：外环起点是否落在对方铜皮内
    for path_src, paths_dst in ((paths1, paths2), (paths2, paths1)):
        for path in path_src:
            for prim in _ring_boundary_primitives(path[0]):
                pts = _primitive_endpoints(prim) or [(prim[1] + prim[3], prim[2])]
                for px, py in pts[:1]:
                    if any(point_in_pour_island(px, py, dst) for dst in paths_dst):
                        return 0.0
    best = math.inf
    for p1 in prims1:
        for p2 in prims2:
            d = _primitive_to_primitive_distance_mil(p1, p2)
            if d <= 1e-7:
                return 0.0
            if d < best:
                best = d
    if not math.isfinite(best):
        raise ValueError("铺铜间距离非有限")
    return best


def point_to_pour_paths_distance_mil(paths: list, x_mil: float, y_mil: float) -> float:
    """点到一组铺铜孤岛的实际铜皮最短距离；任一孤岛结构异常即抛 ValueError（不静默跳过）。"""
    if not isinstance(paths, list) or not paths:
        raise ValueError("铺铜正铜孤岛列表为空")
    best = min(point_to_pour_copper_distance_mil(x_mil, y_mil, p) for p in paths)
    if not math.isfinite(best):
        raise ValueError("铺铜距离非有限")
    return best


def segment_to_pour_paths_distance_mil(
    paths: list, x1_mil: float, y1_mil: float, x2_mil: float, y2_mil: float
) -> float:
    """线段中心线到一组铺铜孤岛实际铜皮的最短距离；孤岛异常抛 ValueError。"""
    if not isinstance(paths, list) or not paths:
        raise ValueError("铺铜正铜孤岛列表为空")
    best = min(
        segment_to_pour_copper_distance_mil(x1_mil, y1_mil, x2_mil, y2_mil, p) for p in paths
    )
    if not math.isfinite(best):
        raise ValueError("铺铜距离非有限")
    return best


def rotated_rect_to_pour_paths_distance_mil(
    paths: list, cx_mil: float, cy_mil: float, w_mil: float, h_mil: float, angle_deg: float
) -> float:
    """旋转矩形到一组铺铜孤岛实际铜皮的最短净距；孤岛异常抛 ValueError。"""
    if not isinstance(paths, list) or not paths:
        raise ValueError("铺铜正铜孤岛列表为空")
    best = min(
        rotated_rect_to_pour_copper_distance_mil(cx_mil, cy_mil, w_mil, h_mil, angle_deg, p)
        for p in paths
    )
    if not math.isfinite(best):
        raise ValueError("铺铜距离非有限")
    return best
