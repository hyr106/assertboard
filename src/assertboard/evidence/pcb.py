"""PCB 取证：解析嘉立创EDA 的 .epcb2 工程文件。

为什么需要 PCB 层证据
--------------------
网表只描述"电气连接意图"，生产文件只描述"导出结果"。
PCB 文件是唯一的**物理实现**证据：板框、走线、过孔、焊盘网络、器件实际坐标。
只查网表无法发现：
- 原理图改过但 PCB 未同步（焊盘网络与网表不一致）
- 网络只有焊盘没有铜（未布通，而 DRC 报告可能是旧缓存）
- 器件摆出板框、线宽低于设计规则下限

文件格式（breath-led 实测）
---------------------------
.epcb2 是"多文档拼接"文本：每行 `{"type":..,"id":..}||{body}|`，
以 DOCHEAD 记录分块。**最后一个块才是 PCB 本体**，前面的块是封装库与符号库。
因此解析必须分块，不能把整个文件当一个文档。

单位与坐标（breath-led 实测，已用 CPL 交叉核对 20/20）
------------------------------------------------------
- 内部长度单位是 mil（1 mil = 0.0254 mm）
- y 轴向上（CANVAS.yAxisDirection = "up"）
- 焊盘绝对坐标 = 器件坐标 + R(器件角度) · 焊盘相对坐标
  验证：C1 器件 x=1263 mil，pad1 相对 -27.56 mil → 1235.44 mil = 31.38 mm，
  与 CPL 的 Pad X = 31.38mm 完全一致。

未实测的假设（必须由断言交叉校验，不可当作事实）
----------------------------------------------
案例 1 全部器件都在顶层且角度为 0，因此以下两点**无法从数据中证伪**：
1. 角度旋转方向（逆时针 / 顺时针）
2. 底层器件是否需要 x 镜像
本模块按"逆时针 + 底层不镜像"实现，并由 `pcb_cpl_match` 断言用 CPL 坐标
反向校验：一旦公式错误，该断言会 FAIL 而不是静默给出错误的 PASS。
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field

MIL_TO_MM = 0.0254

# 铜层类型（LAYER.layerType）
COPPER_LAYER_TYPES = {"TOP", "BOTTOM", "SIGNAL", "PLANE"}

# 层 ID 常量（EPCB_LayerId）
TOP_LAYER_ID = 1
BOTTOM_LAYER_ID = 2
MULTI_LAYER_ID = 12

# 可能携带铜几何、但本模块未建模的记录类型。
# 出现这些记录（且带网络名或落在铜层）时，连通性结论可能不完整，
# 必须由 connectivity 降级为「不可判定」而不是直接报 FAIL。
# 注：POUR / POURED 已单独识别（见 load_pcb），不在此列。
UNMODELED_COPPER_TYPES = {"ARC", "REGION", "FILL", "SOLID", "POLYGON", "COPPER"}


def _s(value: object) -> str:
    """安全字符串转换：None 归空串、超大整数/坏 __str__ 不抛裸错、剥离孤立代理。"""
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


def mil_to_mm(v: float) -> float:
    return v * MIL_TO_MM


def _finite_real(*vals: object) -> bool:
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        try:
            if not math.isfinite(v):
                return False
        except OverflowError:
            return False
    return True


def _attr_visible(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, float):
        return math.isfinite(value) and value != 0.0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off", "null", "none")
    return False


@dataclass
class PcbComponent:
    """PCB 上的器件实例（物理实现）。"""

    designator: str
    x_mil: float
    y_mil: float
    angle: float
    layer_id: int
    footprint_uuid: str = ""
    device_uuid: str = ""
    designator_visible: bool = True
    designator_layer_id: int = 3

    @property
    def x_mm(self) -> float:
        if not _finite_real(self.x_mil):
            return math.nan
        try:
            return mil_to_mm(self.x_mil)
        except (TypeError, ValueError, OverflowError):
            return math.nan

    @property
    def y_mm(self) -> float:
        if not _finite_real(self.y_mil):
            return math.nan
        try:
            return mil_to_mm(self.y_mil)
        except (TypeError, ValueError, OverflowError):
            return math.nan

    @property
    def side(self) -> str:
        return "BOTTOM" if self.layer_id == 2 else "TOP"


@dataclass
class PcbPad:
    """PCB 上的焊盘（已换算为绝对坐标）。"""

    designator: str
    pin: str
    net: str
    x_mil: float
    y_mil: float
    width_mil: float
    height_mil: float
    layer_id: int
    hole_mil: float = 0.0
    hole_type: str = ""
    #: 焊盘矩形相对板坐标的旋转角（度，逆时针）；封装内旋转 + 器件旋转
    angle_deg: float = 0.0

    @property
    def radius_mil(self) -> float:
        """外接圆半径，用于"点是否落在焊盘上"的宽松判定。"""
        try:
            if (
                not _finite_real(self.width_mil, self.height_mil)
                or self.width_mil < 0
                or self.height_mil < 0
            ):
                return math.nan
            res = math.hypot(self.width_mil / 2.0, self.height_mil / 2.0)
            return res if math.isfinite(res) else math.nan
        except (TypeError, ValueError, OverflowError):
            return math.nan


@dataclass
class PcbTrack:
    """一段走线。"""

    net: str
    layer_id: int
    width_mil: float
    x1: float
    y1: float
    x2: float
    y2: float
    source_layer_known: bool = True
    record_id: str = ""
    source_geometry_known: bool = True

    @property
    def length_mil(self) -> float:
        try:
            if not self.source_geometry_known or not _finite_real(self.x1, self.y1, self.x2, self.y2):
                return math.nan
            res = math.hypot(self.x2 - self.x1, self.y2 - self.y1)
            return res if math.isfinite(res) else math.nan
        except (TypeError, ValueError, OverflowError):
            return math.nan


@dataclass
class PcbArc:
    """PCB 铜层圆弧走线（TPcbArc，支持 DOT / CENT 精确弧长）。"""

    net: str
    layer_id: int
    width_mil: float
    x1: float
    y1: float
    x2: float
    y2: float
    angle_deg: float
    arc_type: str = "DOT"
    source_layer_known: bool = True
    record_id: str = ""
    source_geometry_known: bool = True

    @property
    def length_mil(self) -> float:
        vals = (self.x1, self.y1, self.x2, self.y2, self.angle_deg)
        try:
            if not self.source_geometry_known or not _finite_real(*vals):
                return math.nan
            ang = abs(self.angle_deg)
            if ang <= 1e-9 or ang >= 360.0 - 1e-9:
                return math.nan
            theta = math.radians(ang)
            chord = math.hypot(self.x2 - self.x1, self.y2 - self.y1)
            if not math.isfinite(chord) or chord <= 1e-9:
                return math.nan
            if _s(self.arc_type).upper() == "CENT":
                # CENT: (x1, y1) 为圆心，(x2, y2) 为弧上起点，半径 = chord
                res = chord * theta
            else:
                # DOT（默认）: 两点 + 圆心角，半径 R = chord / (2 * sin(theta / 2))
                half_sin = math.sin(theta / 2.0)
                if half_sin <= 1e-12:
                    return math.nan
                res = (chord / (2.0 * half_sin)) * theta
            return res if math.isfinite(res) else math.nan
        except (TypeError, ValueError, OverflowError):
            return math.nan

    @property
    def midpoint_mil(self) -> tuple[float, float]:
        try:
            if not _finite_real(self.x1, self.y1, self.x2, self.y2):
                return (math.nan, math.nan)
            mx = self.x1 / 2.0 + self.x2 / 2.0
            my = self.y1 / 2.0 + self.y2 / 2.0
            if not (math.isfinite(mx) and math.isfinite(my)):
                return (math.nan, math.nan)
            return (mx, my)
        except (TypeError, ValueError, OverflowError):
            return (math.nan, math.nan)


@dataclass
class PcbKeepout:
    """PCB 禁止区域（REGION, regionType='PROHIBIT'）。"""

    record_id: str
    name: str
    layer_id: int
    prohibit_types: tuple[str, ...] = ()
    polygons: list[list[tuple[float, float]]] = field(default_factory=list)
    has_arc: bool = False
    region_type: str = "PROHIBIT"


@dataclass
class PcbSilkMark:
    """PCB 或封装丝印图元（顶层丝印 3 / 底层丝印 4）。"""

    layer_id: int
    kind: str  # "string" | "poly" | "line" | "arc"
    x_mil: float
    y_mil: float
    text: str = ""
    owner_designator: str = ""
    record_id: str = ""
    points: tuple[tuple[float, float], ...] = ()
    # 实际油墨线宽（mil，来自 POLY/LINE/ARC 的 width 或 STRING 的 strokeWidth）。
    # 真实文件解析时宽度字段缺失/非法记为 NaN（求值端按证据不足降级 UNVERIFIABLE）；
    # 手工构造的测试夹具若未传该字段（None），求值端按历史中心线口径处理。
    width_mil: float | None = None
    # 是否为器件位号 Designator 的可见 ATTR 文字（layerId 为 3/4 的真实丝印文字）。
    # 位号文字参与丝印图元清单与丝印油墨检查，但不作为 1 脚/极性标记候选。
    is_designator: bool = False
    font_size_mil: float | None = None
    origin: str = ""
    angle_deg: float = 0.0


@dataclass
class PcbVia:
    """一个过孔。"""

    net: str
    x_mil: float
    y_mil: float
    hole_mil: float
    diameter_mil: float
    record_id: str = ""
    via_type: str = ""
    rule_name: str | None = None
    source_position_known: bool = True
    unused_inner_layers: tuple[int, ...] | None = ()


@dataclass
class PcbPour:
    """铜层上的覆铜（POUR 记录）。

    实测（案例 3）：JLCEDA 的覆铜由**两条**记录组成——
    - `POUR`：覆铜**边框**（`path` 为多边形列表），带 `netName` / `layerId` / `name`；
    - `POURED`：按规则裁剪后的**实际铜皮**（`pourFill`），含 ARC 段。

    `PcbPour` 记录边框，实际填充另存于 `PcbBoard.filled_pours`。
    连通性求值仍将覆铜视为潜在导通，参考铜覆盖可以单独利用实际填充证据。
    """

    net: str
    layer_id: int
    polygons: list[list[tuple[float, float]]] = field(default_factory=list)
    has_arc: bool = False
    name: str = ""
    pour_type: str = ""
    record_id: str = ""
    has_fill_record: bool = False

    @property
    def points(self) -> list[tuple[float, float]]:
        """首个多边形的点序列（便于粗略查看）。"""
        return self.polygons[0] if self.polygons else []


@dataclass
class ParseStats:
    """解析完整性统计。

    为什么要统计：解析失败几乎从不报错，只会让数据静默变少
    （例如 PAD_NET 的 id 未 json.loads 时焊盘数变 0、断言全部空转）。
    把失败计数暴露出来，才能用断言守住这条防线。
    """

    lines: int = 0
    bad_head: int = 0
    bad_body: int = 0
    empty_body: dict[str, int] = field(default_factory=dict)

    @property
    def bad_records(self) -> int:
        """真正解析失败的记录数（空 body 不算失败，但会被单独统计）。"""
        return self.bad_head + self.bad_body

    @property
    def empty_total(self) -> int:
        return sum(self.empty_body.values())


@dataclass
class PcbBoard:
    """整块 PCB 的取证结果。"""

    path: str
    outline_points: list[tuple[float, float]] = field(default_factory=list)
    outline_has_arc: bool = False
    components: dict[str, PcbComponent] = field(default_factory=dict)
    pads: list[PcbPad] = field(default_factory=list)
    tracks: list[PcbTrack] = field(default_factory=list)
    vias: list[PcbVia] = field(default_factory=list)
    copper_layers: list[str] = field(default_factory=list)
    copper_layer_ids: set[int] = field(default_factory=set)
    rules: dict[str, dict] = field(default_factory=dict)
    rule_selectors: list[dict] = field(default_factory=list)
    layer_names: dict[int, str] = field(default_factory=dict)
    pours: list[PcbPour] = field(default_factory=list)
    poured: list[dict] = field(default_factory=list)
    unmodeled_copper: list[dict] = field(default_factory=list)
    parse_stats: ParseStats = field(default_factory=ParseStats)
    # 结构性计数：供官方 `format validate` 交叉验证（见 evidence/format_check.py）。
    # 解析失败几乎从不报错，只会让数据静默变少；用官方独立实现的数量反查本解析器，
    # 比「我的解析器没丢记录」这种自证更有说服力。
    doc_count: int = 0
    board_doc_records: int = 0

    # 封装库文档 uuid -> 封装名（FOOTPRINT 文档的 META.title，回退到 ATTR Footprint/Name）。
    # 「PCB 上实际分配的封装」只能从这里取：器件的 COMPONENT 记录只给 footprint_uuid，
    # 网表/BOM 里的封装是器件库属性，不等于板上真正用的封装。
    footprint_names: dict[str, str] = field(default_factory=dict)
    inner_copper_order: list[int] = field(default_factory=list)
    plane_layer_ids: set[int] = field(default_factory=set)
    filled_pours: dict[str, list | None] = field(default_factory=dict)
    arcs: list[PcbArc] = field(default_factory=list)
    keepouts: list[PcbKeepout] = field(default_factory=list)
    silk_marks: list[PcbSilkMark] = field(default_factory=list)

    # ---------- 板框 ----------

    @property
    def bbox_mil(self) -> tuple[float, float, float, float] | None:
        if not self.outline_points:
            return None
        try:
            xs: list[float] = []
            ys: list[float] = []
            for p in self.outline_points:
                if isinstance(p[0], bool) or isinstance(p[1], bool):
                    return None
                vx, vy = float(p[0]), float(p[1])
                if not (math.isfinite(vx) and math.isfinite(vy)):
                    return None
                xs.append(vx)
                ys.append(vy)
            return (min(xs), min(ys), max(xs), max(ys))
        except (TypeError, ValueError, OverflowError, IndexError):
            return None

    @property
    def width_mm(self) -> float:
        b = self.bbox_mil
        if not b:
            return 0.0
        try:
            res = mil_to_mm(b[2] - b[0])
            return res if math.isfinite(res) else math.nan
        except (TypeError, ValueError, OverflowError):
            return math.nan

    @property
    def height_mm(self) -> float:
        b = self.bbox_mil
        if not b:
            return 0.0
        try:
            res = mil_to_mm(b[3] - b[1])
            return res if math.isfinite(res) else math.nan
        except (TypeError, ValueError, OverflowError):
            return math.nan

    # ---------- 查询 ----------

    def pads_of(self, designator: str) -> list[PcbPad]:
        return [p for p in self.pads if p.designator == designator]

    def pad(self, designator: str, pin: str) -> PcbPad | None:
        for p in self.pads:
            if p.designator == designator and p.pin == _s(pin):
                return p
        return None

    def pad_nets(self) -> dict[tuple[str, str], str]:
        """(位号, 引脚号) -> 网络名。"""
        return {(p.designator, p.pin): p.net for p in self.pads}

    def tracks_of(self, net: str) -> list[PcbTrack]:
        return [t for t in self.tracks if t.net == net]

    def arcs_of(self, net: str) -> list[PcbArc]:
        return [a for a in self.arcs if a.net == net]

    def vias_of(self, net: str) -> list[PcbVia]:
        return [v for v in self.vias if v.net == net]

    def nets_with_copper(self) -> set[str]:
        out = {t.net for t in self.tracks if t.net}
        out |= {v.net for v in self.vias if v.net}
        return out

    def track_widths(self) -> dict[str, list[float]]:
        """网络 -> 该网络出现的线宽列表（mil）。"""
        out: dict[str, list[float]] = {}
        for t in self.tracks:
            out.setdefault(t.net, []).append(t.width_mil)
        return out


# --------------------------------------------------------------------------
# 解析
# --------------------------------------------------------------------------


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝 .epcb2 记录 JSON 中的重复键，防止坐标/网络/层号/线宽被后者静默覆盖。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _read_records(path: str) -> tuple[list[tuple[dict, dict]], ParseStats]:
    """读取全部记录：(head, body) 与解析完整性统计。

    坏行不抛异常但**必须计数**：静默丢弃会让后续断言在空数据上"通过"。
    """
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"PCB 路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"PCB 路径对象无效: {_s(exc)}") from exc
    if not isinstance(path_s, str) or not path_s.strip():
        raise ValueError(f"PCB 路径必须是非空文本路径，实际为 {type(path_s).__name__}")
    recs: list[tuple[dict, dict]] = []
    stats = ParseStats()
    try:
        with open(path_s, encoding="utf-8-sig") as f:
            raw_lines = f.read().splitlines()
    except FileNotFoundError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"PCB 文件不可读或不是合法 UTF-8: {_s(path_s)}: {_s(exc)}") from exc
    for raw_line in raw_lines:
        line = raw_line.strip()
        if not line:
            continue
        stats.lines += 1
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw, object_pairs_hook=_unique_json_fields)
        except (ValueError, RecursionError):
            stats.bad_head += 1
            continue
        if not isinstance(head, dict):
            stats.bad_head += 1
            continue
        body_raw = rest.rstrip("|").strip()
        body: dict = {}
        if body_raw:
            try:
                body = json.loads(body_raw, object_pairs_hook=_unique_json_fields)
            except (ValueError, RecursionError):
                stats.bad_body += 1
                body = {}
            else:
                if not isinstance(body, dict):
                    stats.bad_body += 1
                    body = {}
        else:
            t = _s(head.get("type", "?"))
            stats.empty_body[t] = stats.empty_body.get(t, 0) + 1
        recs.append((head, body))
    return recs, stats


def _split_docs(recs: list[tuple[dict, dict]]) -> list[list[tuple[dict, dict]]]:
    docs: list[list[tuple[dict, dict]]] = []
    cur: list[tuple[dict, dict]] | None = None
    for h, b in recs:
        if h.get("type") == "DOCHEAD":
            cur = []
            docs.append(cur)
        if cur is not None:
            cur.append((h, b))
    return docs


def _parse_id(raw) -> list[str]:
    """记录的 id 可能是 JSON 数组字符串（如 '["PAD_NET","cid","1","e14"]'）。"""
    if isinstance(raw, list):
        return [_s(x) for x in raw]
    if isinstance(raw, str) and raw.startswith("["):
        try:
            v = json.loads(raw, object_pairs_hook=_unique_json_fields)
            if isinstance(v, list):
                return [_s(x) for x in v]
        except (ValueError, RecursionError):
            pass
    return []


def _on_plane_layer(layer_id, plane_layer_ids: set[int]) -> bool:
    """安全判断图层是否属于内电层，拒绝 dict/list 等不可哈希畸形值。"""
    return type(layer_id) is int and layer_id in plane_layer_ids


def _finite_number(value) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _safe_float(value, default: float = 0.0) -> float:
    """把 JSON 数值安全转为有限 float；非法/非有限值回退默认值。"""
    if isinstance(value, bool):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if math.isfinite(result) else default


def _safe_int(value, default: int = 1) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _parse_path(path: list) -> tuple[list[tuple[float, float]], bool]:
    """解析 POLY.path 为点序列，返回 (点集, 是否含圆弧/曲线)。

    依据官方 `TPcbSinglePolygon` 规格：
    - `["R", x, y, width, height, rot, cornerRadius]`：矩形（x/y 为左上角，y 轴向上）；
      `cornerRadius > 0` 或非零旋转标记 `has_arc=True` 以避免几何近似误判。
    - `["CIRCLE", cx, cy, r]`：整圆，标记 `has_arc=True`。
    - 扁平指令序列：`x y L x y ...`、`ARC angle endX endY`、`CARC angle endX endY`、`C ...`。
    """
    pts: list[tuple[float, float]] = []
    has_arc = False
    if not isinstance(path, list) or not path:
        return pts, has_arc

    first = path[0]
    if isinstance(first, str):
        tag = first.upper()
        if tag == "R" and len(path) >= 5:
            if not all(_finite_number(v) for v in path[1:5]):
                return [], True
            x, y, w, h = (float(v) for v in path[1:5])
            rot = float(path[5]) if len(path) >= 6 and _finite_number(path[5]) else 0.0
            radius = float(path[6]) if len(path) >= 7 and _finite_number(path[6]) else 0.0
            pts = [(x, y), (x + w, y), (x + w, y - h), (x, y - h), (x, y)]
            if not all(math.isfinite(px) and math.isfinite(py) for px, py in pts):
                return [], True
            has_arc = (radius != 0.0) or (rot != 0.0)
            return pts, has_arc
        if tag == "CIRCLE" and len(path) >= 4:
            if not all(_finite_number(v) for v in path[1:4]):
                return [], True
            cx, cy, r = float(path[1]), float(path[2]), abs(float(path[3]))
            pts = [(cx - r, cy - r), (cx + r, cy + r)]
            if not all(math.isfinite(px) and math.isfinite(py) for px, py in pts):
                return [], True
            return pts, True

    i = 0
    n = len(path)
    while i < n:
        item = path[i]
        if isinstance(item, str):
            cmd = item.upper()
            if cmd in {"ARC", "CARC", "A"}:
                has_arc = True
                if cmd in {"ARC", "CARC"} and i + 3 < n and all(_finite_number(path[k]) for k in (i + 1, i + 2, i + 3)):
                    pts.append((float(path[i + 2]), float(path[i + 3])))
                    i += 4
                    continue
            elif cmd == "C":
                has_arc = True
            i += 1
            continue
        if _finite_number(item) and i + 1 < n and _finite_number(path[i + 1]):
            pts.append((float(item), float(path[i + 1])))
            i += 2
            continue
        i += 1
    return pts, has_arc


def _parse_silk_polyline(path: object) -> tuple[list[tuple[float, float]], bool]:
    """解析丝印 `POLY.path` 为连续中心线折线，返回 ``(点集, 是否闭合图形)``。

    与通用 `_parse_path` 的区别：
    - `ARC angle endX endY` 按有符号圆心角离散成弦段（步长 ≤5°，与 TPcbArc DOT 同角度口径），
      不再只丢一个终点导致弧线中段漏检；
    - `CIRCLE cx cy r` 离散为闭合圆环（48 等分），不再只取外接正方形两个对角点；
    - 闭合轮廓（`path` 首尾点重复或 `R`/`CIRCLE` 图元）返回 `closed=True`；开放折线/单段 ARC 返回 `False`。
    """
    from .geometry import arc_points

    if not isinstance(path, list) or not path:
        return [], False
    first = path[0]
    if isinstance(first, str):
        tag = first.upper()
        if tag == "R" and len(path) >= 5:
            if not all(_finite_number(v) for v in path[1:5]):
                return [], True
            x, y, w, h = (float(v) for v in path[1:5])
            rot = float(path[5]) if len(path) >= 6 and _finite_number(path[5]) else 0.0
            pts = [(x, y), (x + w, y), (x + w, y - h), (x, y - h)]
            if rot != 0.0:
                cx, cy = x + w / 2.0, y - h / 2.0
                pts = [(cx + (px - cx) * math.cos(math.radians(rot)) - (py - cy) * math.sin(math.radians(rot)),
                        cy + (px - cx) * math.sin(math.radians(rot)) + (py - cy) * math.cos(math.radians(rot)))
                       for px, py in pts]
            if not all(math.isfinite(px) and math.isfinite(py) for px, py in pts):
                return [], True
            return pts, True
        if tag == "CIRCLE" and len(path) >= 4:
            if not all(_finite_number(v) for v in path[1:4]):
                return [], True
            cx, cy, r = float(path[1]), float(path[2]), abs(float(path[3]))
            if r <= 0:
                return [], True
            pts = [(cx + r * math.cos(2.0 * math.pi * k / 48),
                    cy + r * math.sin(2.0 * math.pi * k / 48)) for k in range(49)]
            if not all(math.isfinite(px) and math.isfinite(py) for px, py in pts):
                return [], True
            return pts, True

    pts: list[tuple[float, float]] = []
    i = 0
    n = len(path)
    while i < n:
        item = path[i]
        if isinstance(item, str):
            cmd = item.upper()
            if cmd == "L":
                if i + 2 < n and _finite_number(path[i + 1]) and _finite_number(path[i + 2]):
                    pts.append((float(path[i + 1]), float(path[i + 2])))
                    i += 3
                    continue
                i += 1
                continue
            if cmd in {"ARC", "CARC", "A"}:
                if i + 3 < n and all(_finite_number(path[k]) for k in (i + 1, i + 2, i + 3)):
                    ang, ex, ey = float(path[i + 1]), float(path[i + 2]), float(path[i + 3])
                    if not pts:
                        pts.append((ex, ey))
                    else:
                        steps = max(4, min(96, int(math.ceil(abs(ang) / 5.0))))
                        seg = arc_points(pts[-1][0], pts[-1][1], ex, ey, ang, "DOT", steps=steps)
                        pts.extend(seg[1:] if len(seg) > 1 else [(ex, ey)])
                    i += 4
                    continue
                i += 1
                continue
            i += 1
            continue
        if _finite_number(item) and i + 1 < n and _finite_number(path[i + 1]):
            pts.append((float(item), float(path[i + 1])))
            i += 2
            continue
        i += 1
    # 实测 .epcb2 约定：闭合轮廓 path 首尾点显式重复；开放折线/单段 ARC 拐角首尾点不同，不补假闭合弦。
    closed = len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-6
    return pts, closed


def _parse_polygons(path) -> tuple[list[list[tuple[float, float]]], bool]:
    """解析可能嵌套的多边形路径。

    `POUR.path` 实测为 `[[x, y, "L", x, y, ...]]`（多边形列表），
    而板框 `POLY.path` 是扁平的 `[x, y, "L", ...]`。两种都要支持。
    """
    if not isinstance(path, list) or not path:
        return [], False
    if isinstance(path[0], list):
        out: list[list[tuple[float, float]]] = []
        arc = False
        for sub in path:
            pts, a = _parse_path(sub)
            out.append(pts)
            arc = arc or a
        return out, arc
    pts, arc = _parse_path(path)
    return ([pts] if pts else []), arc


def _rotate(dx: float, dy: float, angle_deg: float) -> tuple[float, float]:
    """绕原点逆时针旋转（y 轴向上）。

    注意：旋转方向与底层镜像均未经实测验证，见模块文档。
    """
    a = math.radians(angle_deg)
    return (dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a))


def _polygon_pad_extent(default_pad: dict) -> tuple[float, float]:
    """异形焊盘（defaultPad.padType=POLYGON）的外接矩形宽高。

    嘉立创 Type-C 等封装的异形焊盘没有 width/height，只在 path 里给多边形顶点
    （格式 ``[x, y, "L", x, y, ...]``）。不解析它们会得到 0×0 焊盘，使间距、
    孔环等几何断言把本可判定的对象误降级为 UNVERIFIABLE。
    """
    path = default_pad.get("path")
    if not isinstance(path, list):
        return 0.0, 0.0
    pts: list[tuple[float, float]] = []
    i = 0
    while i + 1 < len(path):
        a, b = path[i], path[i + 1]
        if _finite_number(a) and _finite_number(b):
            pts.append((float(a), float(b)))
            i += 2
        else:
            i += 1
    if len(pts) < 2:
        return 0.0, 0.0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    if not (math.isfinite(w) and math.isfinite(h)):
        return 0.0, 0.0
    return w, h


def load_pcb(path: str) -> PcbBoard:
    """解析 .epcb2 文件，返回 PCB 取证结果。"""
    recs, stats = _read_records(path)
    docs = _split_docs(recs)
    if not docs:
        raise ValueError(f"未找到任何文档块: {_s(path)}")

    board_doc = docs[-1]

    # 封装库：uuid -> 该封装文档内的 PAD 记录
    fp_docs: dict[str, list[tuple[dict, dict]]] = {}
    footprint_names: dict[str, str] = {}
    for d in docs[:-1]:
        uuid = ""
        doc_type = ""
        for h, b in d:
            if h.get("type") == "DOCHEAD" and b.get("uuid"):
                uuid = _s(b.get("uuid"))
                doc_type = _s(b.get("docType"))
                break
        if not uuid:
            continue
        fp_docs[uuid] = d
        if doc_type != "FOOTPRINT":
            continue
        # 封装名：优先 META.title（实测为 `R0603` / `SOIC-8_L4.9-...` 这类封装库名），
        # 回退到文档内 ATTR 的 Footprint / Name 键（部分封装只写了其中一个）。
        name = ""
        for h, b in d:
            t = h.get("type")
            if not b or name:
                continue
            if t == "META":
                name = _s(b.get("title")).strip()
            elif t == "ATTR" and _s(b.get("key")) in ("Footprint", "Name"):
                name = _s(b.get("value")).strip()
        if name:
            footprint_names[uuid] = name

    board = PcbBoard(path=path, parse_stats=stats)
    board.doc_count = len(docs)
    board.board_doc_records = len(board_doc)
    board.footprint_names = footprint_names

    # 层信息、规则、板框
    for h, b in board_doc:
        t = h.get("type")
        if not b:
            continue  # 墓碑记录（删除图元后残留的空 body），不参与解析
        if t == "LAYER":
            lid = b.get("layerId")
            if type(lid) is not int:
                parsed_lid = _parse_id(h.get("id"))
                if len(parsed_lid) >= 2:
                    try:
                        lid = int(parsed_lid[1])
                    except (TypeError, ValueError):
                        lid = None
            ltype = _s(b.get("layerType"))
            if type(lid) is int:
                board.layer_names[lid] = _s(b.get("layerName", ltype))
                # 只统计**已启用**的铜层：未启用的内层（Inner1..Inner32）上即使
                # 残留多边形也不构成成品铜皮，计入会导致误判。
                if ltype in COPPER_LAYER_TYPES and b.get("use"):
                    board.copper_layer_ids.add(lid)
                    board.copper_layers.append(ltype)
                    if ltype in ("SIGNAL", "PLANE"):
                        board.inner_copper_order.append(lid)
                    if ltype == "PLANE":
                        board.plane_layer_ids.add(lid)
        elif t == "RULE":
            rid = _parse_id(h.get("id"))
            if len(rid) >= 3:
                board.rules[f"{rid[1]}:{rid[2]}"] = b
        elif t == "RULE_SELECTOR":
            board.rule_selectors.append(b)
        elif t == "POLY" and b.get("layerId") == 11:
            pts, has_arc = _parse_path(b.get("path") or [])
            board.outline_points = pts
            board.outline_has_arc = has_arc

    # 覆铜（POUR / POURED）与未建模的铜几何
    fill_versions: dict[str, int] = {}
    invalid_fill_ids: set[str] = set()
    for h, b in board_doc:
        t = _s(h.get("type", ""))
        if t == "POURED":
            rid = _parse_id(h.get("id"))
            if len(rid) == 2 and rid[0] == "POURED" and rid[1]:
                parent = rid[1]
                version = h.get("ticket")
                if type(version) is not int:
                    invalid_fill_ids.add(parent)
                    continue
                latest = fill_versions.get(parent)
                fills = b.get("pourFill")
                if latest is None or version > latest:
                    fill_versions[parent] = version
                    board.filled_pours[parent] = fills if isinstance(fills, list) else None
                elif version == latest and board.filled_pours[parent] != fills:
                    board.filled_pours[parent] = None
        if not b:
            continue  # 墓碑记录
        lid = b.get("layerId")
        on_copper = type(lid) is int and lid in board.copper_layer_ids
        net = _s(b.get("netName"))
        if t == "POUR":
            polys, has_arc = _parse_polygons(b.get("path"))
            pt = b.get("pourType")
            pour_type = ""
            if isinstance(pt, dict):
                pour_type = _s(pt.get("pourType"))
            elif pt is not None:
                pour_type = _s(pt)
            if polys or net or on_copper:
                board.pours.append(
                    PcbPour(
                        net=net,
                        layer_id=int(lid) if type(lid) is int else -1,
                        polygons=polys,
                        has_arc=has_arc,
                        name=_s(b.get("name")),
                        pour_type=pour_type,
                        record_id=_s(h.get("id")),
                        has_fill_record=True,
                    )
                )
            else:
                board.unmodeled_copper.append(
                    {"type": t, "net": net, "layer_id": lid, "id": _s(h.get("id"))}
                )
        elif t == "POURED":
            # 保留原有的取证计数，几何断言使用按父图元归并后的 filled_pours。
            rid = _parse_id(h.get("id"))
            fills = b.get("pourFill") or []
            board.poured.append(
                {
                    "pour_id": rid[1] if len(rid) >= 2 else "",
                    "fill_count": len(fills) if isinstance(fills, list) else 0,
                }
            )
        elif t == "POLY" and on_copper:
            polys, has_arc = _parse_polygons(b.get("path"))
            board.pours.append(
                PcbPour(
                    net=net,
                    layer_id=int(lid),
                    polygons=polys,
                    has_arc=has_arc,
                    pour_type=_s(b.get("polyType")),
                    record_id=_s(h.get("id")),
                )
            )
        elif t == "REGION" and b.get("regionType") == "PROHIBIT":
            polys, has_arc = _parse_polygons(b.get("path"))
            ptypes = b.get("prohibitType")
            prohibit_tuple = tuple(_s(x).upper() for x in ptypes if isinstance(x, str)) if isinstance(ptypes, list) else ()
            board.keepouts.append(
                PcbKeepout(
                    record_id=_s(h.get("id")),
                    name=_s(b.get("name")),
                    layer_id=int(lid) if type(lid) is int else -1,
                    prohibit_types=prohibit_tuple,
                    polygons=polys,
                    has_arc=has_arc,
                    region_type="PROHIBIT",
                )
            )
            continue  # A keepout constrains copper; it cannot connect two pads.
        elif t == "ARC" and (on_copper or net) and not _on_plane_layer(b.get("layerId"), board.plane_layer_ids):
            req_nums = ("startX", "startY", "endX", "endY", "angle", "width")
            geom_ok = all(_finite_number(b.get(k)) for k in req_nums)
            angle_val = float(b.get("angle", 0) or 0) if geom_ok else 0.0
            valid_arc = geom_ok and 1e-9 < abs(angle_val) < 360.0 - 1e-9
            layer_known = type(lid) is int and lid > 0
            arc_rec = PcbArc(
                net=net,
                layer_id=int(lid) if layer_known else 1,
                width_mil=float(b.get("width", 0) or 0) if geom_ok else 0.0,
                x1=float(b.get("startX", 0) or 0) if geom_ok else 0.0,
                y1=float(b.get("startY", 0) or 0) if geom_ok else 0.0,
                x2=float(b.get("endX", 0) or 0) if geom_ok else 0.0,
                y2=float(b.get("endY", 0) or 0) if geom_ok else 0.0,
                angle_deg=angle_val,
                arc_type=_s(b.get("arcType")) or "DOT",
                source_layer_known=layer_known,
                record_id=_s(h.get("id")),
                source_geometry_known=valid_arc,
            )
            board.arcs.append(arc_rec)
            # 保留 unmodeled_copper 记录供尚未建模圆弧连通性的求值器保守降级；
            # 标记 modeled_arc 供走线总长/差分等长求值器直接使用精确弧长。
            board.unmodeled_copper.append(
                {
                    "type": t,
                    "net": net,
                    "layer_id": lid,
                    "id": _s(h.get("id")),
                    "modeled_arc": bool(valid_arc and math.isfinite(arc_rec.length_mil)),
                }
            )
        elif t in UNMODELED_COPPER_TYPES and (on_copper or net):
            board.unmodeled_copper.append(
                {"type": t, "net": net, "layer_id": lid, "id": _s(h.get("id"))}
            )

    for parent in invalid_fill_ids:
        board.filled_pours[parent] = None

    # 器件实例与属性
    comp_raw: dict[str, dict] = {}
    designator_of: dict[str, str] = {}
    designator_vis_of: dict[str, bool] = {}
    designator_layer_of: dict[str, int] = {}
    footprint_of: dict[str, str] = {}
    device_of: dict[str, str] = {}
    for h, b in board_doc:
        t = h.get("type")
        if not b:
            continue  # 墓碑记录
        if t == "COMPONENT":
            comp_raw[_s(h.get("id"))] = b
        elif t == "ATTR":
            parent = _s(b.get("parentId"))
            key = _s(b.get("key"))
            val = b.get("value")
            if key == "Designator":
                designator_of[parent] = _s(val)
                designator_vis_of[parent] = _attr_visible(b.get("valueVisible", True))
                dlid = b.get("layerId")
                designator_layer_of[parent] = int(dlid) if type(dlid) is int else 3
            elif key == "Footprint":
                footprint_of[parent] = _s(val)
            elif key == "Device":
                device_of[parent] = _s(val)

    comp_by_cid: dict[str, PcbComponent] = {}
    for cid, c in comp_raw.items():
        des = designator_of.get(cid, "")
        if not des:
            # 没有位号的实例（机械件/安装孔等）不参与电气断言
            continue
        comp_layer_id = _safe_int(c.get("layerId", 1) or 1, 1)
        _comp_obj = PcbComponent(
            designator=des,
            x_mil=_safe_float(c.get("x")),
            y_mil=_safe_float(c.get("y")),
            angle=_safe_float(c.get("angle")),
            layer_id=comp_layer_id,
            footprint_uuid=footprint_of.get(cid, ""),
            device_uuid=device_of.get(cid, ""),
            designator_visible=designator_vis_of.get(cid, True),
            designator_layer_id=designator_layer_of.get(cid, 4 if comp_layer_id == BOTTOM_LAYER_ID else 3),
        )
        board.components[des] = _comp_obj
        comp_by_cid[cid] = _comp_obj

    # 焊盘网络：id = ["PAD_NET", componentId, pinNumber, padId]
    pad_net_records: list[tuple[str, str, str, str]] = []
    for h, b in board_doc:
        if h.get("type") != "PAD_NET":
            continue
        if not b:
            continue  # 墓碑记录：否则会凭空造出「空网络」焊盘
        rid = _parse_id(h.get("id"))
        if len(rid) < 4:
            continue
        _, cid, pin, pad_id = rid[0], rid[1], rid[2], rid[3]
        pad_net_records.append((cid, pin, pad_id, _s(b.get("padNet"))))

    # 封装库内的焊盘几何：uuid -> {padId: body}
    fp_pads: dict[str, dict[str, dict]] = {}
    for uuid, d in fp_docs.items():
        m: dict[str, dict] = {}
        for h, b in d:
            if h.get("type") == "PAD":
                m[_s(h.get("id"))] = b
        fp_pads[uuid] = m

    seen: set[tuple[str, str]] = set()
    for cid, pin, pad_id, net in pad_net_records:
        des = designator_of.get(cid, "")
        comp = comp_by_cid.get(cid)
        if not des or comp is None:
            continue
        key = (des, pin)
        if key in seen:
            continue
        seen.add(key)

        geo = fp_pads.get(comp.footprint_uuid, {}).get(pad_id, {})
        if not isinstance(geo, dict):
            geo = {}
        dx = _safe_float(geo.get("centerX"))
        dy = _safe_float(geo.get("centerY"))
        rx, ry = _rotate(dx, dy, comp.angle)
        default_pad = geo.get("defaultPad")
        if not isinstance(default_pad, dict):
            default_pad = {}
        hole = geo.get("hole")
        if not isinstance(hole, dict):
            hole = {}
        hole_w = _safe_float(hole.get("width"))
        pad_w = _safe_float(default_pad.get("width"))
        pad_h = _safe_float(default_pad.get("height"))
        if pad_w <= 0 or pad_h <= 0:
            poly_w, poly_h = _polygon_pad_extent(default_pad)
            if pad_w <= 0:
                pad_w = poly_w
            if pad_h <= 0:
                pad_h = poly_h

        # 焊盘实际所在层：
        # - 通孔焊盘（有孔或 layerId=12）跨所有层，保持库定义；
        # - 贴片焊盘的实际层由**器件所在面**决定。封装库里的 PAD 记录按顶层定义，
        #   器件翻到底层后焊盘也在底层——直接沿用库里的 layerId 会把底层焊盘
        #   误判为顶层，导致底层走线被判不导通（案例 3 实测暴露）。
        geo_layer = geo.get("layerId")
        # 嘉立创部分封装库的贴片 SMD 焊盘会携带极小占位孔径（如 0.03937 mil = 0.001 mm），
        # 物理 PCB 钻孔不可能小于 1 mil（0.0254 mm）；非 Multi-Layer 且孔径 < 1 mil 视为无孔贴片焊盘，
        # 防止底层贴片焊盘被误判为顶层通孔焊盘。
        if geo_layer != MULTI_LAYER_ID and hole_w < 1.0:
            hole_w = 0.0
        if hole_w > 0 or geo_layer == MULTI_LAYER_ID:
            pad_layer = _safe_int(geo_layer or MULTI_LAYER_ID, MULTI_LAYER_ID)
        elif comp.layer_id == BOTTOM_LAYER_ID:
            pad_layer = BOTTOM_LAYER_ID
        else:
            pad_layer = _safe_int(geo_layer or comp.layer_id, comp.layer_id)

        raw_angle = default_pad.get("rotation", default_pad.get("angle", 0))
        local_pad_angle = _safe_float(raw_angle)
        board.pads.append(
            PcbPad(
                designator=des,
                pin=pin,
                net=net,
                x_mil=comp.x_mil + rx,
                y_mil=comp.y_mil + ry,
                width_mil=pad_w,
                height_mil=pad_h,
                layer_id=pad_layer,
                hole_mil=hole_w,
                hole_type=_s(hole.get("holeType")) if isinstance(hole, dict) else "",
                angle_deg=comp.angle + local_pad_angle,
            )
        )

    # 走线与过孔
    for h, b in board_doc:
        t = h.get("type")
        if not b:
            continue  # 墓碑记录：空 body 的 VIA 会变成 (0,0)、孔径 0 的幽灵过孔
        if t == "LINE" and b.get("netName") and not _on_plane_layer(b.get("layerId"), board.plane_layer_ids):
            board.tracks.append(
                PcbTrack(
                    net=_s(b.get("netName")),
                    layer_id=_safe_int(b.get("layerId", 1) or 1, 1),
                    width_mil=_safe_float(b.get("width")),
                    x1=_safe_float(b.get("startX")),
                    y1=_safe_float(b.get("startY")),
                    x2=_safe_float(b.get("endX")),
                    y2=_safe_float(b.get("endY")),
                    source_layer_known=type(b.get("layerId")) is int and b["layerId"] > 0,
                    record_id=_s(h.get("id")),
                    source_geometry_known=all(
                        _finite_number(b.get(key))
                        for key in ("startX", "startY", "endX", "endY", "width")
                    ),
                )
            )
        elif t == "VIA":
            hidden_layers = b.get("unusedInnerLayers", [])
            board.vias.append(
                PcbVia(
                    net=_s(b.get("netName")),
                    x_mil=_safe_float(b.get("centerX")),
                    y_mil=_safe_float(b.get("centerY")),
                    hole_mil=_safe_float(b.get("holeDiameter")),
                    diameter_mil=_safe_float(b.get("viaDiameter")),
                    record_id=_s(h.get("id")),
                    via_type=b["viaType"] if isinstance(b.get("viaType"), str) else "",
                    rule_name=b["ruleName"] if isinstance(b.get("ruleName"), str) else None,
                    source_position_known=all(_finite_number(b.get(key)) for key in ("centerX", "centerY")),
                    unused_inner_layers=(
                        tuple(hidden_layers) if isinstance(hidden_layers, list)
                        and all(type(layer) is int and layer > 0 for layer in hidden_layers) else None
                    ),
                )
            )

    # 丝印图元提取（PCB 顶/底层丝印 + 封装库内丝印变换到板坐标）
    def _add_silk(rec_h: dict, rec_b: dict, comp: PcbComponent | None = None) -> None:
        if not rec_b:
            return
        lid = rec_b.get("layerId")
        if type(lid) is not int or lid not in (3, 4):
            return
        eff_layer = lid
        if comp is not None and comp.layer_id == BOTTOM_LAYER_ID:
            eff_layer = 4 if lid == 3 else 3
        owner = comp.designator if comp is not None else ""
        rid = _s(rec_h.get("id"))
        rt = _s(rec_h.get("type"))

        def _xform(px: float, py: float) -> tuple[float, float]:
            if comp is None:
                return (px, py)
            rx, ry = _rotate(px, py, comp.angle)
            return (comp.x_mil + rx, comp.y_mil + ry)

        raw_w = rec_b.get("strokeWidth") if rt == "STRING" else rec_b.get("width")
        w_mil = float(raw_w) if _finite_number(raw_w) and float(raw_w) >= 0 else float("nan")

        if rt == "STRING":
            xv, yv = rec_b.get("x"), rec_b.get("y")
            if _finite_number(xv) and _finite_number(yv):
                bx, by = _xform(float(xv), float(yv))
                if not (math.isfinite(bx) and math.isfinite(by)):
                    return
                board.silk_marks.append(
                    PcbSilkMark(
                        layer_id=eff_layer,
                        kind="string",
                        x_mil=bx,
                        y_mil=by,
                        text=_s(rec_b.get("text")),
                        owner_designator=owner,
                        record_id=rid,
                        points=((bx, by),),
                        width_mil=w_mil,
                    )
                )
        elif rt in ("LINE", "ARC"):
            if all(_finite_number(rec_b.get(k)) for k in ("startX", "startY", "endX", "endY")):
                sx, sy = float(rec_b["startX"]), float(rec_b["startY"])
                ex, ey = float(rec_b["endX"]), float(rec_b["endY"])
                local_pts = [(sx, sy), (ex, ey)]
                if rt == "ARC" and _finite_number(rec_b.get("angle")) and float(rec_b["angle"]) != 0.0:
                    from .geometry import arc_points

                    ang = float(rec_b["angle"])
                    steps = max(4, min(96, int(math.ceil(abs(ang) / 5.0))))
                    sampled = arc_points(sx, sy, ex, ey, ang, "DOT", steps=steps)
                    if sampled:
                        local_pts = sampled
                xpts_arc = tuple(_xform(px, py) for px, py in local_pts)
                if not all(math.isfinite(px) and math.isfinite(py) for px, py in xpts_arc):
                    return
                mx = xpts_arc[0][0] / 2.0 + xpts_arc[-1][0] / 2.0
                my = xpts_arc[0][1] / 2.0 + xpts_arc[-1][1] / 2.0
                if not (math.isfinite(mx) and math.isfinite(my)):
                    return
                board.silk_marks.append(
                    PcbSilkMark(
                        layer_id=eff_layer,
                        kind=rt.lower(),
                        x_mil=mx,
                        y_mil=my,
                        owner_designator=owner,
                        record_id=rid,
                        points=xpts_arc,
                        width_mil=w_mil,
                    )
                )
        elif rt == "POLY":
            pts, closed = _parse_silk_polyline(rec_b.get("path") or [])
            if pts:
                xpts = [_xform(px, py) for px, py in pts]
                if not all(math.isfinite(px) and math.isfinite(py) for px, py in xpts):
                    return
                if closed and len(xpts) >= 2 and xpts[-1] != xpts[0]:
                    xpts.append(xpts[0])
                n_pts = len(xpts)
                cx = sum(p[0] / n_pts for p in xpts)
                cy = sum(p[1] / n_pts for p in xpts)
                if not (math.isfinite(cx) and math.isfinite(cy)):
                    return
                board.silk_marks.append(
                    PcbSilkMark(
                        layer_id=eff_layer,
                        kind="poly",
                        x_mil=cx,
                        y_mil=cy,
                        owner_designator=owner,
                        record_id=rid,
                        points=tuple(xpts),
                        width_mil=w_mil,
                    )
                )

    for h, b in board_doc:
        if h.get("type") in ("STRING", "LINE", "ARC", "POLY"):
            _add_silk(h, b, None)
    for comp in board.components.values():
        fp_d = fp_docs.get(comp.footprint_uuid)
        if not fp_d:
            continue
        for h, b in fp_d:
            if h.get("type") in ("STRING", "LINE", "ARC", "POLY"):
                _add_silk(h, b, comp)

    # 器件位号 Designator 的可见 ATTR 文字也是绘制在丝印层上的真实文字油墨。
    # 与封装内 STRING 不同，board_doc 的 Designator ATTR 的 x/y 已是板坐标绝对值，
    # layerId 已是最终丝印层（顶器件=3、底器件=4），不能再走 _xform 二次旋转/换层。
    for h, b in board_doc:
        if h.get("type") != "ATTR" or not b:
            continue
        if _s(b.get("key")) != "Designator" or not _attr_visible(b.get("valueVisible", True)):
            continue
        lid = b.get("layerId")
        if type(lid) is not int or lid not in (3, 4):
            continue
        comp = comp_by_cid.get(_s(b.get("parentId")))
        if comp is None or comp.designator not in board.components:
            continue
        xv, yv = b.get("x"), b.get("y")
        if not (_finite_number(xv) and _finite_number(yv)):
            continue
        text_val = _s(b.get("value"))
        if not text_val:
            continue
        bx, by = float(xv), float(yv)
        raw_sw = b.get("strokeWidth")
        w_mil = float(raw_sw) if _finite_number(raw_sw) and float(raw_sw) >= 0 else float("nan")
        raw_fs = b.get("fontSize")
        fs_mil = float(raw_fs) if _finite_number(raw_fs) and float(raw_fs) > 0 else None
        raw_ang = b.get("angle")
        ang = float(raw_ang) if _finite_number(raw_ang) else 0.0
        board.silk_marks.append(
            PcbSilkMark(
                layer_id=lid,
                kind="string",
                x_mil=bx,
                y_mil=by,
                text=text_val,
                owner_designator=comp.designator,
                record_id=_s(h.get("id")),
                points=((bx, by),),
                width_mil=w_mil,
                is_designator=True,
                font_size_mil=fs_mil,
                origin=_s(b.get("origin")),
                angle_deg=ang,
            )
        )

    return board
