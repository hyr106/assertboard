"""Measure gaps where a straight trace projects onto a filled reference pour."""

from __future__ import annotations

import math

from .pcb import PcbTrack

EPS = 1e-7
POURED_TO_MIL = 10.0
Point = tuple[float, float]
Interval = tuple[float, float]


def _number(value: object) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("覆铜轮廓缺少有效数值")
    return float(value)


def _line_crossing(a: Point, b: Point, length: float) -> list[float]:
    x1, y1 = a
    x2, y2 = b
    y1 = 0.0 if abs(y1) <= EPS else y1
    y2 = 0.0 if abs(y2) <= EPS else y2
    if y1 == y2 == 0 and min(length, max(x1, x2)) - max(0, min(x1, x2)) > EPS:
        raise ValueError("走线投影与铜皮边界共线")
    if (y1 > 0) == (y2 > 0):
        return []
    return [x1 + (x2 - x1) * (-y1 / (y2 - y1))]


def _arc_crossings(a: Point, b: Point, angle: float, length: float) -> list[float]:
    if abs(angle) < EPS:
        return _line_crossing(a, b, length)
    if abs(angle) >= 360 or math.dist(a, b) <= EPS:
        raise ValueError("覆铜圆弧的起止点或扫角无效")
    sweep = math.radians(angle)
    offset = 0.5 / math.tan(sweep / 2)
    cx = (a[0] + b[0]) / 2 - (b[1] - a[1]) * offset
    cy = (a[1] + b[1]) / 2 + (b[0] - a[0]) * offset
    radius = math.hypot(a[0] - cx, a[1] - cy)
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
        dx = math.sqrt(max(0.0, (radius - cy) * (radius + cy)))
        crossings.append(cx + math.copysign(dx, math.cos(mid)))
    return crossings


def _ring_intervals(ring: list, project, length: float) -> list[Interval]:
    if not isinstance(ring, list) or len(ring) < 4:
        raise ValueError("覆铜轮廓不完整")
    if ring[0] == "CIRCLE" and len(ring) in (4, 5):
        cx, cy = project(ring[1], ring[2])
        radius = _number(ring[3]) * POURED_TO_MIL
        if radius <= 0:
            raise ValueError("覆铜圆的半径无效")
        if abs(cy) >= radius:
            return []
        dx = math.sqrt((radius - cy) * (radius + cy))
        return [(cx - dx, cx + dx)]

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


def reference_gaps(track: PcbTrack, filled_paths: list[list]) -> list[Interval]:
    """Return uncovered distances along the trace centerline, in mil."""
    dx, dy = track.x2 - track.x1, track.y2 - track.y1
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= EPS:
        raise ValueError("走线中心线无有效长度")
    ux, uy = dx / length, dy / length

    def project(x, y):
        # This POURED representation stores positions in tens of mil, unlike PCB LINE.
        x = _number(x) * POURED_TO_MIL - track.x1
        y = _number(y) * POURED_TO_MIL - track.y1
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
