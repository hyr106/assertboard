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
from dataclasses import dataclass, field

MIL_TO_MM = 0.0254

# 铜层类型（LAYER.layerType）
COPPER_LAYER_TYPES = {"TOP", "BOTTOM", "SIGNAL"}


def mil_to_mm(v: float) -> float:
    return v * MIL_TO_MM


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

    @property
    def x_mm(self) -> float:
        return mil_to_mm(self.x_mil)

    @property
    def y_mm(self) -> float:
        return mil_to_mm(self.y_mil)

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

    @property
    def radius_mil(self) -> float:
        """外接圆半径，用于"点是否落在焊盘上"的宽松判定。"""
        return 0.5 * math.hypot(self.width_mil, self.height_mil)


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

    @property
    def length_mil(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass
class PcbVia:
    """一个过孔。"""

    net: str
    x_mil: float
    y_mil: float
    hole_mil: float
    diameter_mil: float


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
    rules: dict[str, dict] = field(default_factory=dict)
    layer_names: dict[int, str] = field(default_factory=dict)

    # ---------- 板框 ----------

    @property
    def bbox_mil(self) -> tuple[float, float, float, float] | None:
        if not self.outline_points:
            return None
        xs = [p[0] for p in self.outline_points]
        ys = [p[1] for p in self.outline_points]
        return (min(xs), min(ys), max(xs), max(ys))

    @property
    def width_mm(self) -> float:
        b = self.bbox_mil
        return mil_to_mm(b[2] - b[0]) if b else 0.0

    @property
    def height_mm(self) -> float:
        b = self.bbox_mil
        return mil_to_mm(b[3] - b[1]) if b else 0.0

    # ---------- 查询 ----------

    def pads_of(self, designator: str) -> list[PcbPad]:
        return [p for p in self.pads if p.designator == designator]

    def pad(self, designator: str, pin: str) -> PcbPad | None:
        for p in self.pads:
            if p.designator == designator and p.pin == str(pin):
                return p
        return None

    def pad_nets(self) -> dict[tuple[str, str], str]:
        """(位号, 引脚号) -> 网络名。"""
        return {(p.designator, p.pin): p.net for p in self.pads}

    def tracks_of(self, net: str) -> list[PcbTrack]:
        return [t for t in self.tracks if t.net == net]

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


def _read_records(path: str) -> list[tuple[dict, dict]]:
    """读取全部记录：(head, body)。坏行跳过但计数由调用方关注。"""
    recs: list[tuple[dict, dict]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            head_raw, _, rest = line.partition("||")
            try:
                head = json.loads(head_raw)
            except json.JSONDecodeError:
                continue
            body_raw = rest.rstrip("|").strip()
            body: dict = {}
            if body_raw:
                try:
                    body = json.loads(body_raw)
                except json.JSONDecodeError:
                    body = {}
            recs.append((head, body))
    return recs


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
        return [str(x) for x in raw]
    if isinstance(raw, str) and raw.startswith("["):
        try:
            v = json.loads(raw)
            if isinstance(v, list):
                return [str(x) for x in v]
        except json.JSONDecodeError:
            pass
    return []


def _parse_path(path: list) -> tuple[list[tuple[float, float]], bool]:
    """解析 POLY.path 为点序列。

    path 形如 [x, y, "L", x, y, x, y, ...]；遇到 "A"（弧）时无法精确还原，
    只提取数字并标记 has_arc，由上层降级为外接矩形处理。
    """
    pts: list[tuple[float, float]] = []
    has_arc = False
    nums: list[float] = []
    for item in path:
        if isinstance(item, str):
            if item.upper() == "A":
                has_arc = True
            continue
        if isinstance(item, (int, float)):
            nums.append(float(item))
    for i in range(0, len(nums) - 1, 2):
        pts.append((nums[i], nums[i + 1]))
    return pts, has_arc


def _rotate(dx: float, dy: float, angle_deg: float) -> tuple[float, float]:
    """绕原点逆时针旋转（y 轴向上）。

    注意：旋转方向与底层镜像均未经实测验证，见模块文档。
    """
    a = math.radians(angle_deg)
    return (dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a))


def load_pcb(path: str) -> PcbBoard:
    """解析 .epcb2 文件，返回 PCB 取证结果。"""
    recs = _read_records(path)
    docs = _split_docs(recs)
    if not docs:
        raise ValueError(f"未找到任何文档块: {path}")

    board_doc = docs[-1]

    # 封装库：uuid -> 该封装文档内的 PAD 记录
    fp_docs: dict[str, list[tuple[dict, dict]]] = {}
    for d in docs[:-1]:
        for h, b in d:
            if h.get("type") == "DOCHEAD" and b.get("uuid"):
                fp_docs[str(b["uuid"])] = d
                break

    board = PcbBoard(path=path)

    # 层信息、规则、板框
    for h, b in board_doc:
        t = h.get("type")
        if t == "LAYER":
            lid = b.get("layerId")
            ltype = str(b.get("layerType", ""))
            if isinstance(lid, int):
                board.layer_names[lid] = str(b.get("layerName", ltype))
                if ltype in COPPER_LAYER_TYPES and b.get("use"):
                    board.copper_layers.append(ltype)
        elif t == "RULE":
            rid = _parse_id(h.get("id"))
            if len(rid) >= 3:
                board.rules[f"{rid[1]}:{rid[2]}"] = b
        elif t == "POLY" and b.get("layerId") == 11:
            pts, has_arc = _parse_path(b.get("path") or [])
            board.outline_points = pts
            board.outline_has_arc = has_arc

    # 器件实例与属性
    comp_raw: dict[str, dict] = {}
    designator_of: dict[str, str] = {}
    footprint_of: dict[str, str] = {}
    device_of: dict[str, str] = {}
    for h, b in board_doc:
        t = h.get("type")
        if t == "COMPONENT":
            comp_raw[str(h.get("id"))] = b
        elif t == "ATTR":
            parent = str(b.get("parentId", ""))
            key = str(b.get("key", ""))
            val = b.get("value")
            if key == "Designator":
                designator_of[parent] = str(val)
            elif key == "Footprint":
                footprint_of[parent] = str(val)
            elif key == "Device":
                device_of[parent] = str(val)

    for cid, c in comp_raw.items():
        des = designator_of.get(cid, "")
        if not des:
            # 没有位号的实例（机械件/安装孔等）不参与电气断言
            continue
        board.components[des] = PcbComponent(
            designator=des,
            x_mil=float(c.get("x", 0) or 0),
            y_mil=float(c.get("y", 0) or 0),
            angle=float(c.get("angle", 0) or 0),
            layer_id=int(c.get("layerId", 1) or 1),
            footprint_uuid=footprint_of.get(cid, ""),
            device_uuid=device_of.get(cid, ""),
        )

    # 焊盘网络：id = ["PAD_NET", componentId, pinNumber, padId]
    pad_net_records: list[tuple[str, str, str, str]] = []
    for h, b in board_doc:
        if h.get("type") != "PAD_NET":
            continue
        rid = _parse_id(h.get("id"))
        if len(rid) < 4:
            continue
        _, cid, pin, pad_id = rid[0], rid[1], rid[2], rid[3]
        pad_net_records.append((cid, pin, pad_id, str(b.get("padNet", "") or "")))

    # 封装库内的焊盘几何：uuid -> {padId: body}
    fp_pads: dict[str, dict[str, dict]] = {}
    for uuid, d in fp_docs.items():
        m: dict[str, dict] = {}
        for h, b in d:
            if h.get("type") == "PAD":
                m[str(h.get("id"))] = b
        fp_pads[uuid] = m

    seen: set[tuple[str, str]] = set()
    for cid, pin, pad_id, net in pad_net_records:
        des = designator_of.get(cid, "")
        comp = board.components.get(des)
        if not des or comp is None:
            continue
        key = (des, pin)
        if key in seen:
            continue
        seen.add(key)

        geo = fp_pads.get(comp.footprint_uuid, {}).get(pad_id, {})
        dx = float(geo.get("centerX", 0) or 0)
        dy = float(geo.get("centerY", 0) or 0)
        rx, ry = _rotate(dx, dy, comp.angle)
        default_pad = geo.get("defaultPad") or {}
        hole = geo.get("hole") or {}
        hole_w = float(hole.get("width", 0) or 0) if isinstance(hole, dict) else 0.0

        board.pads.append(
            PcbPad(
                designator=des,
                pin=pin,
                net=net,
                x_mil=comp.x_mil + rx,
                y_mil=comp.y_mil + ry,
                width_mil=float(default_pad.get("width", 0) or 0),
                height_mil=float(default_pad.get("height", 0) or 0),
                layer_id=int(geo.get("layerId", comp.layer_id) or comp.layer_id),
                hole_mil=hole_w,
            )
        )

    # 走线与过孔
    for h, b in board_doc:
        t = h.get("type")
        if t == "LINE" and b.get("netName"):
            board.tracks.append(
                PcbTrack(
                    net=str(b.get("netName")),
                    layer_id=int(b.get("layerId", 1) or 1),
                    width_mil=float(b.get("width", 0) or 0),
                    x1=float(b.get("startX", 0) or 0),
                    y1=float(b.get("startY", 0) or 0),
                    x2=float(b.get("endX", 0) or 0),
                    y2=float(b.get("endY", 0) or 0),
                )
            )
        elif t == "VIA":
            board.vias.append(
                PcbVia(
                    net=str(b.get("netName", "") or ""),
                    x_mil=float(b.get("centerX", 0) or 0),
                    y_mil=float(b.get("centerY", 0) or 0),
                    hole_mil=float(b.get("holeDiameter", 0) or 0),
                    diameter_mil=float(b.get("viaDiameter", 0) or 0),
                )
            )

    return board
