"""PCB copper geometry helpers (exact segment/rect distances, arc sampling).

All coordinates are in the same unit as the inputs (PCB code works in mil;
callers convert to mm for display).  A pad is modelled as an oriented
rectangle: centre (cx, cy), width along local X, height along local Y, rotated
counter-clockwise by ``angle_deg``.
"""

from __future__ import annotations

import math

from .connectivity import segment_to_segment


def _finite(*vals: float) -> bool:
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        try:
            if not math.isfinite(v):
                return False
        except OverflowError:
            return False
    return True


def _clean_poly(poly: object) -> list[tuple[float, float]] | None:
    if not isinstance(poly, (list, tuple)) or len(poly) < 3:
        return None
    pts: list[tuple[float, float]] = []
    for p in poly:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return None
        x, y = p[0], p[1]
        if not _finite(x, y):
            return None
        fx, fy = float(x), float(y)
        if not (math.isfinite(fx) and math.isfinite(fy)):
            return None
        pts.append((fx, fy))
    return pts


def point_rect_distance(
    px: float,
    py: float,
    cx: float,
    cy: float,
    width: float,
    height: float,
    angle_deg: float = 0.0,
) -> float:
    """Shortest distance from a point to an oriented rectangle (0 if inside)."""
    if not _finite(px, py, cx, cy, width, height, angle_deg) or width < 0 or height < 0:
        return math.nan
    dx, dy = px - cx, py - cy
    a = math.radians(angle_deg)
    # inverse rotation: bring point into the rectangle's local frame
    lx = dx * math.cos(a) + dy * math.sin(a)
    ly = -dx * math.sin(a) + dy * math.cos(a)
    if not _finite(dx, dy, lx, ly):
        return math.nan
    hw, hh = width / 2.0, height / 2.0
    ex = max(abs(lx) - hw, 0.0)
    ey = max(abs(ly) - hh, 0.0)
    d = math.hypot(ex, ey)
    return d if math.isfinite(d) else math.nan


def segment_rect_distance(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    cx: float,
    cy: float,
    width: float,
    height: float,
    angle_deg: float = 0.0,
) -> float:
    """Shortest distance between a line segment and an oriented rectangle."""
    if not _finite(x1, y1, x2, y2, cx, cy, width, height, angle_deg) or width < 0 or height < 0:
        return math.nan
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    # Rotate the segment into the rectangle's local coordinate system.
    lx1 = (x1 - cx) * ca + (y1 - cy) * sa
    ly1 = -(x1 - cx) * sa + (y1 - cy) * ca
    lx2 = (x2 - cx) * ca + (y2 - cy) * sa
    ly2 = -(x2 - cx) * sa + (y2 - cy) * ca
    if not _finite(lx1, ly1, lx2, ly2):
        return math.nan
    hw, hh = width / 2.0, height / 2.0
    if (abs(lx1) <= hw and abs(ly1) <= hh) or (abs(lx2) <= hw and abs(ly2) <= hh):
        return 0.0
    corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    best = math.inf
    for e in edges:
        d = segment_to_segment(lx1, ly1, lx2, ly2, e[0][0], e[0][1], e[1][0], e[1][1])
        if not math.isfinite(d):
            return math.nan
        if d < best:
            best = d
    return best if math.isfinite(best) else math.nan


def rect_rect_distance(
    cx1: float,
    cy1: float,
    width1: float,
    height1: float,
    angle1_deg: float,
    cx2: float,
    cy2: float,
    width2: float,
    height2: float,
    angle2_deg: float,
) -> float:
    """Shortest copper-edge distance between two oriented rectangles (0 if overlapping)."""
    if (
        not _finite(cx1, cy1, width1, height1, angle1_deg)
        or not _finite(cx2, cy2, width2, height2, angle2_deg)
        or width1 < 0
        or height1 < 0
        or width2 < 0
        or height2 < 0
    ):
        return math.nan
    # One rectangle fully contains the other: boundaries do not intersect, check centres.
    d1 = point_rect_distance(cx2, cy2, cx1, cy1, width1, height1, angle1_deg)
    d2 = point_rect_distance(cx1, cy1, cx2, cy2, width2, height2, angle2_deg)
    if not (math.isfinite(d1) and math.isfinite(d2)):
        return math.nan
    if d1 == 0.0 or d2 == 0.0:
        return 0.0
    a = math.radians(angle1_deg)
    ca, sa = math.cos(a), math.sin(a)
    hw, hh = width1 / 2.0, height1 / 2.0
    local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    corners = [
        (cx1 + u * ca - v * sa, cy1 + u * sa + v * ca)
        for u, v in local
    ]
    if any(not _finite(x, y) for x, y in corners):
        return math.nan
    best = math.inf
    for i in range(4):
        d = segment_rect_distance(
            corners[i][0], corners[i][1],
            corners[(i + 1) % 4][0], corners[(i + 1) % 4][1],
            cx2, cy2, width2, height2, angle2_deg,
        )
        if not math.isfinite(d):
            return math.nan
        if d < best:
            best = d
    return best if math.isfinite(best) else math.nan


def point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    """Return True when a point lies inside or on the boundary of a polygon."""
    pts = _clean_poly(poly)
    if not _finite(px, py) or pts is None:
        return False
    poly = pts
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if segment_to_segment(px, py, px, py, x1, y1, x2, y2) <= 1e-6:
            return True
    # 大坐标（如 1e200）下 (py-y1)*(x2-x1) 会溢出为 inf/NaN，使射线交点
    # x_int 变成 ±inf 或 NaN 而把板内点误判为板外；按所有坐标的最大绝对值
    # 归一化后再做射线法，比例不变且各乘法有界。
    scale = max(
        [abs(px), abs(py)]
        + [abs(v) for p in poly for v in (p[0], p[1])]
    )
    if not math.isfinite(scale) or scale == 0.0:
        return False
    npx, npy = px / scale, py / scale
    npoly = [(p[0] / scale, p[1] / scale) for p in poly]
    inside = False
    for i in range(n):
        x1, y1 = npoly[i]
        x2, y2 = npoly[(i + 1) % n]
        if (y1 > npy) != (y2 > npy):
            x_int = x1 + (npy - y1) * (x2 - x1) / (y2 - y1)
            if npx <= x_int:
                inside = not inside
    return inside


def segment_polygon_distance(
    x1: float, y1: float, x2: float, y2: float, poly: list[tuple[float, float]]
) -> float:
    """Shortest distance between a line segment and a filled polygon (0 if intersecting)."""
    pts = _clean_poly(poly)
    if not _finite(x1, y1, x2, y2) or pts is None:
        return math.nan
    poly = pts
    if point_in_polygon(x1, y1, poly) or point_in_polygon(x2, y2, poly):
        return 0.0
    n = len(poly)
    best = math.inf
    for i in range(n):
        px1, py1 = poly[i]
        px2, py2 = poly[(i + 1) % n]
        d = segment_to_segment(x1, y1, x2, y2, px1, py1, px2, py2)
        if not math.isfinite(d):
            return math.nan
        if d <= 1e-9:
            return 0.0
        if d < best:
            best = d
    return best if math.isfinite(best) else math.nan


def rect_polygon_distance(
    cx: float,
    cy: float,
    width: float,
    height: float,
    angle_deg: float,
    poly: list[tuple[float, float]],
) -> float:
    """Shortest distance between an oriented rectangle and a filled polygon (0 if overlapping)."""
    pts = _clean_poly(poly)
    if (
        not _finite(cx, cy, width, height, angle_deg)
        or width < 0
        or height < 0
        or pts is None
    ):
        return math.nan
    poly = pts
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    hw, hh = width / 2.0, height / 2.0
    corners = [
        (cx + u * ca - v * sa, cy + u * sa + v * ca)
        for u, v in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))
    ]
    if any(not _finite(x, y) for x, y in corners):
        return math.nan
    if any(point_in_polygon(x, y, poly) for x, y in corners):
        return 0.0
    n = len(poly)
    best = math.inf
    for i in range(n):
        px1, py1 = poly[i]
        px2, py2 = poly[(i + 1) % n]
        d = segment_rect_distance(px1, py1, px2, py2, cx, cy, width, height, angle_deg)
        if not math.isfinite(d):
            return math.nan
        if d <= 1e-9:
            return 0.0
        if d < best:
            best = d
    return best if math.isfinite(best) else math.nan


def arc_points(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    angle_deg: float,
    arc_type: str = "DOT",
    steps: int = 64,
) -> list[tuple[float, float]]:
    """Sample a PCB arc (TPcbArc) as a polyline.

    DOT:  endpoints (x1,y1)->(x2,y2) with signed central angle ``angle_deg``
          (counter-clockwise positive).
    CENT: (x1,y1) is the centre; (x2,y2) is a point on the arc; radius is
          their distance and the arc sweeps ``angle_deg`` counter-clockwise.
    """
    if not _finite(x1, y1, x2, y2, angle_deg):
        return []
    if abs(angle_deg) > 720.0:
        return []
    phi = math.radians(angle_deg)
    if abs(phi) <= 1e-12:
        return [(x1, y1), (x2, y2)]
    if isinstance(steps, bool):
        n_raw = 64
    else:
        try:
            n_raw = int(steps)
        except (TypeError, ValueError, OverflowError):
            n_raw = 64
    n = max(2, min(n_raw, 4096))
    points: list[tuple[float, float]] = []
    mode = arc_type.upper() if isinstance(arc_type, str) else ""
    if mode == "CENT":
        cx, cy = x1, y1
        rx, ry = x2 - cx, y2 - cy
        if not _finite(rx, ry):
            return []
        radius = math.hypot(rx, ry)
        if radius <= 1e-12 or not _finite(radius):
            return []
        a0 = math.atan2(y2 - cy, x2 - cx)
        for i in range(n + 1):
            ang = a0 + phi * i / n
            px, py = cx + radius * math.cos(ang), cy + radius * math.sin(ang)
            if not _finite(px, py):
                return []
            points.append((px, py))
        return points

    # DOT: two chord endpoints + signed central angle
    dx, dy = x2 - x1, y2 - y1
    chord = math.hypot(dx, dy)
    if not _finite(dx, dy, chord) or chord <= 1e-12:
        return []
    # 用 x1 + (x2-x1)/2 避免 x1+x2 在超大坐标下溢出为 inf/NaN。
    mx, my = x1 + dx / 2.0, y1 + dy / 2.0
    half = phi / 2.0
    tan_half = math.tan(half)
    if (
        abs(abs(angle_deg) - 360.0) <= 1e-6
        or abs(abs(angle_deg) - 720.0) <= 1e-6
        or abs(tan_half) <= 1e-12
    ):
        return []
    # centre on perpendicular bisector; left normal for a CCW sweep
    nx, ny = -dy / chord, dx / chord
    offset = (chord / 2.0) / tan_half
    cx, cy = mx + nx * offset, my + ny * offset
    if not _finite(cx, cy):
        return []
    rx, ry = x1 - cx, y1 - cy
    if not _finite(rx, ry):
        return []
    radius = math.hypot(rx, ry)
    if not _finite(radius):
        return []
    a0 = math.atan2(y1 - cy, x1 - cx)
    for i in range(n + 1):
        if i == 0:
            points.append((x1, y1))
        elif i == n:
            points.append((x2, y2))
        else:
            ang = a0 + phi * i / n
            px, py = cx + radius * math.cos(ang), cy + radius * math.sin(ang)
            if not _finite(px, py):
                return []
            points.append((px, py))
    return points


def arc_rect_distance(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    angle_deg: float,
    arc_type: str,
    cx: float,
    cy: float,
    width: float,
    height: float,
    pad_angle_deg: float = 0.0,
    steps: int = 64,
) -> float:
    """Minimum distance between an arc (sampled polyline) and a rectangle."""
    pts = arc_points(x1, y1, x2, y2, angle_deg, arc_type=arc_type, steps=steps)
    if len(pts) < 2:
        return math.nan
    best = math.inf
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        d = segment_rect_distance(ax, ay, bx, by, cx, cy, width, height, pad_angle_deg)
        if not math.isfinite(d):
            return math.nan
        if d < best:
            best = d
    return best if math.isfinite(best) else math.nan
