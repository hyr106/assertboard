"""原理图取证：从 `.esch2` 读回器件所在的图页与图页坐标。

为什么需要
----------
规划 2(4) 要求违反项定位到「图页、器件位号、引脚、网络与坐标」。
网表只有位号与引脚网络，PCB 只有板内坐标；**图页归属与原理图坐标**
只能从原理图文件获得。工程师拿到违反项后要能直接翻到那一页、那个位置。

`.esch2` 格式（实测，与 `.epcb2` 同构）
--------------------------------------
多文档拼接文本，每行 `{"type","id"}||{body}|`，以 `DOCHEAD` 分块；
**最后一块才是图页本体**（`docType` 为 `SCH_PAGE`），前面的块是符号库、
封装库与器件库。单位为原理图单位（10 单位 = 1 格，实测 A4 图页）。

器件位号来自 `ATTR(key=Designator, parentId=componentId)`；
没有 `Designator` 的 `COMPONENT` 是电源/地符号（如 GND），不计入器件。

局限（如实声明）
----------------
- 引脚绝对坐标由符号库内 `PIN` 相对坐标经器件平移、旋转（逆时针）与水平镜像换算得到；
  多单元（multi-part）符号若 `partId` 不一致且引脚号重名，则不猜测，退回器件原点坐标。
- 图页坐标是原理图单位，不是毫米，也不是 PCB 坐标；两者不可混用。
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field


class SchematicParseError(RuntimeError):
    """原理图文件不可解析。"""


@dataclass
class SchComponent:
    """图页上的一个器件。"""

    designator: str
    page: str          # 图页名，如 P1
    page_file: str     # 图页文件名，如 P1.esch2
    x: float
    y: float
    rotation: float = 0.0
    mirror: bool = False
    unique_id: str = ""  # 与网表 components 的 key 对应（如 gge1）
    part_id: str = ""
    symbol_uuid: str = ""
    pins: dict[str, tuple[float, float]] = field(default_factory=dict)  # pin_number -> (sheet_x, sheet_y)

    def to_dict(self) -> dict:
        out = {
            "designator": self.designator,
            "page": self.page,
            "page_file": self.page_file,
            "x": self.x,
            "y": self.y,
            "rotation": self.rotation,
            "mirror": self.mirror,
            "unique_id": self.unique_id,
        }
        if self.pins:
            out["pins"] = {pin: [xy[0], xy[1]] for pin, xy in sorted(self.pins.items())}
        return out


@dataclass
class SchematicPage:
    """一张图页。"""

    name: str
    file: str
    components: dict[str, SchComponent] = field(default_factory=dict)


@dataclass
class Schematic:
    """整个原理图（可能多页）。"""

    pages: list[SchematicPage] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    def by_designator(self, designator: str) -> SchComponent | None:
        for p in self.pages:
            c = p.components.get(designator)
            if c is not None:
                return c
        return None

    def pin_position(self, designator: str, pin: str) -> tuple[str, float, float] | None:
        """返回指定器件引脚在图页上的 (page_name, x, y)，未解析出时返回 None。"""
        c = self.by_designator(designator)
        if c is None:
            return None
        xy = c.pins.get(str(pin))
        if xy is None:
            return None
        return c.page, xy[0], xy[1]

    def all_components(self) -> list[SchComponent]:
        out: list[SchComponent] = []
        for p in self.pages:
            out.extend(p.components.values())
        return sorted(out, key=lambda c: c.designator)

    @property
    def page_names(self) -> list[str]:
        return [p.name for p in self.pages]


def _read_records(path: str) -> tuple[list[tuple[dict, dict]], dict[str, int]]:
    """逐行读出 (head, body) 记录，并统计解析情况。

    空 body 不算解析失败（删除图元后残留的墓碑记录），与 PCB 解析口径一致。
    """
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().split("\n")
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError) as exc:
        raise SchematicParseError(f"原理图不可读: {path}: {exc}") from exc

    recs: list[tuple[dict, dict]] = []
    stats = {"lines": 0, "bad_head": 0, "bad_body": 0, "empty_body": 0}
    for line in lines:
        if not line.strip():
            continue
        stats["lines"] += 1
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw)
        except (ValueError, RecursionError):
            stats["bad_head"] += 1
            continue
        if not isinstance(head, dict):
            stats["bad_head"] += 1
            continue
        body_raw = rest.rstrip("|")
        if not body_raw.strip():
            stats["empty_body"] += 1
            body = {}
        else:
            try:
                body = json.loads(body_raw)
            except (ValueError, RecursionError):
                stats["bad_body"] += 1
                continue
            if not isinstance(body, dict):
                stats["bad_body"] += 1
                continue
        recs.append((head, body))
    return recs, stats


def _transform_pin(
    cx: float, cy: float, dx: float, dy: float, rotation_deg: float, mirror: bool
) -> tuple[float, float]:
    """将符号局部引脚坐标换算为图页绝对坐标（y 轴向上，正角度逆时针）。"""
    if mirror:
        dx = -dx
    rad = math.radians(rotation_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    px = cx + dx * cos_a - dy * sin_a
    py = cy + dx * sin_a + dy * cos_a
    return round(px, 4), round(py, 4)


def _extract_symbol_pins(docs: list[list[tuple[dict, dict]]]) -> dict[str, list[tuple[str, float, float, str]]]:
    """从前置 SYMBOL 文档块提取各符号的引脚局部坐标：symbol_uuid -> [(pin_number, x, y, part_id), ...]。"""
    symbols: dict[str, list[tuple[str, float, float, str]]] = {}
    for doc in docs:
        dh = doc[0][1]
        if dh.get("docType") != "SYMBOL":
            continue
        uid = str(dh.get("uuid") or "")
        if not uid:
            continue
        raw_pins: dict[str, dict] = {}
        pin_attrs: dict[str, dict[str, object]] = {}
        for head, body in doc:
            t = head.get("type")
            if t == "PIN":
                pid = str(head.get("id") or "")
                if pid:
                    if body:
                        raw_pins[pid] = body
                    else:
                        raw_pins.pop(pid, None)
            elif t == "ATTR" and body:
                parent = str(body.get("parentId") or "")
                key = body.get("key")
                if parent and key:
                    pin_attrs.setdefault(parent, {})[str(key)] = body.get("value")
        entries: list[tuple[str, float, float, str]] = []
        for pid, body in raw_pins.items():
            pnum = pin_attrs.get(pid, {}).get("Pin Number")
            if pnum is None or str(pnum).strip() == "":
                continue
            try:
                px = float(body["x"])
                py = float(body["y"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not (math.isfinite(px) and math.isfinite(py)):
                continue
            entries.append((str(pnum).strip(), px, py, str(body.get("partId") or "")))
        if entries:
            symbols[uid] = entries
    return symbols


def parse_schematic(path: str) -> Schematic:
    """解析单个 `.esch2` 图页文件。"""
    recs, stats = _read_records(path)
    if not recs:
        raise SchematicParseError(f"原理图文件无有效记录: {path}")

    # 按 DOCHEAD 分块：前置块含 SYMBOL 符号库，最后一块是图页本体
    docs: list[list[tuple[dict, dict]]] = []
    cur: list[tuple[dict, dict]] | None = None
    for head, body in recs:
        if head.get("type") == "DOCHEAD":
            cur = []
            docs.append(cur)
        if cur is not None:
            cur.append((head, body))
    if not docs:
        raise SchematicParseError(f"原理图文件缺少 DOCHEAD: {path}")

    symbol_pins = _extract_symbol_pins(docs[:-1])
    page_recs = docs[-1]

    page_name = ""
    raw_comps: dict[str, dict] = {}
    attrs: dict[str, dict[str, str]] = {}

    for head, body in page_recs:
        t = head.get("type")
        if t == "META" and not page_name:
            page_name = str(body.get("title") or "")
        elif t == "COMPONENT":
            cid = str(head.get("id") or "")
            if cid and body:
                raw_comps[cid] = body
        elif t == "ATTR":
            parent = str(body.get("parentId") or "")
            key = body.get("key")
            if parent and key:
                attrs.setdefault(parent, {})[str(key)] = body.get("value")

    if not page_name:
        page_name = os.path.splitext(os.path.basename(path))[0]

    page = SchematicPage(name=page_name, file=os.path.basename(path))
    for cid, body in raw_comps.items():
        a = attrs.get(cid, {})
        des = str(a.get("Designator") or "").strip()
        if not des:
            continue  # 电源/地符号等无位号对象不是器件
        try:
            x = float(body.get("x", 0) or 0)
            y = float(body.get("y", 0) or 0)
            rot = float(body.get("rotation", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(rot)):
            continue  # NaN/Inf 坐标会让后续版面与距离计算得出假结果
        mirror = bool(body.get("isMirror"))
        part_id = str(body.get("partId") or "")
        sym_uuid = str(a.get("Symbol") or "")
        resolved_pins: dict[str, tuple[float, float]] = {}
        raw_entries = symbol_pins.get(sym_uuid) or []
        if raw_entries:
            matched = [e for e in raw_entries if part_id and e[3] == part_id] or raw_entries
            seen_counts: dict[str, int] = {}
            for pnum, _, _, _ in matched:
                seen_counts[pnum] = seen_counts.get(pnum, 0) + 1
            for pnum, dx, dy, _ in matched:
                if seen_counts[pnum] == 1:
                    resolved_pins[pnum] = _transform_pin(x, y, dx, dy, rot, mirror)
        page.components[des] = SchComponent(
            designator=des,
            page=page_name,
            page_file=os.path.basename(path),
            x=x,
            y=y,
            rotation=rot,
            mirror=mirror,
            unique_id=str(a.get("Unique ID") or ""),
            part_id=part_id,
            symbol_uuid=sym_uuid,
            pins=resolved_pins,
        )

    return Schematic(pages=[page], stats=stats)


def load_schematic(sch_dir: str) -> Schematic:
    """加载原理图目录下的全部 `.esch2` 图页。

    多图页工程按文件名排序合并；任一图页解析失败都会抛错，
    不静默跳过——少读一页会让「器件在哪个图页」变成错误结论。
    """
    if not os.path.isdir(sch_dir):
        raise SchematicParseError(f"原理图目录不存在: {sch_dir}")

    try:
        files = sorted(f for f in os.listdir(sch_dir) if f.endswith(".esch2"))
    except OSError as exc:
        raise SchematicParseError(f"原理图目录不可读: {sch_dir}: {exc}") from exc
    if not files:
        raise SchematicParseError(f"原理图目录下没有 .esch2 文件: {sch_dir}")

    pages: list[SchematicPage] = []
    stats = {"lines": 0, "bad_head": 0, "bad_body": 0, "empty_body": 0}
    for f in files:
        sch = parse_schematic(os.path.join(sch_dir, f))
        pages.extend(sch.pages)
        for k, v in sch.stats.items():
            stats[k] = stats.get(k, 0) + v
    return Schematic(pages=pages, stats=stats)
