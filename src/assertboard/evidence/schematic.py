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


def _safe_text(value: object) -> str:
    """安全转字符串（容忍异常 __str__ 与超大整数）并剔除孤立代理字符。"""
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


def _is_path(value: object) -> bool:
    if not isinstance(value, (str, os.PathLike)):
        return False
    try:
        raw = os.fspath(value)
    except (TypeError, ValueError):
        return False
    return isinstance(raw, str) and bool(raw.strip())


def _is_mirror_flag(value: object) -> bool:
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
    pin_names: dict[str, str] = field(default_factory=dict)  # pin_number -> 符号 Pin Name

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
        if self.pins and isinstance(self.pins, dict):
            out["pins"] = {
                _safe_text(pin): [xy[0], xy[1]]
                for pin, xy in sorted(self.pins.items(), key=lambda kv: _safe_text(kv[0]))
                if isinstance(xy, (tuple, list)) and len(xy) >= 2
            }
        if self.pin_names and isinstance(self.pin_names, dict):
            out["pin_names"] = {
                _safe_text(k): _safe_text(v) for k, v in self.pin_names.items()
            }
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
        if not isinstance(designator, str) or not designator:
            return None
        for p in self.pages:
            comps = getattr(p, "components", None)
            if not isinstance(comps, dict):
                continue
            c = comps.get(designator)
            if c is not None:
                return c
        return None

    def pin_position(self, designator: str, pin: str) -> tuple[str, float, float] | None:
        """返回指定器件引脚在图页上的 (page_name, x, y)，未解析出时返回 None。"""
        c = self.by_designator(designator)
        if c is None or not isinstance(getattr(c, "pins", None), dict):
            return None
        xy = c.pins.get(_safe_text(pin))
        if not isinstance(xy, (tuple, list)) or len(xy) < 2:
            return None
        try:
            if isinstance(xy[0], bool) or isinstance(xy[1], bool):
                return None
            x, y = float(xy[0]), float(xy[1])
        except (TypeError, ValueError, IndexError, KeyError, OverflowError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        return _safe_text(c.page), x, y

    def all_components(self) -> list[SchComponent]:
        out: list[SchComponent] = []
        for p in self.pages:
            comps = getattr(p, "components", None)
            if isinstance(comps, dict):
                out.extend(comps.values())
        return sorted(out, key=lambda c: _safe_text(getattr(c, "designator", "")))

    @property
    def page_names(self) -> list[str]:
        pages = self.pages if isinstance(self.pages, list) else []
        return [_safe_text(p.name) for p in pages if isinstance(p, SchematicPage)]


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝 .esch2 记录 JSON 中的重复键，防止坐标/位号/属性被静默覆盖。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _read_records(path: str) -> tuple[list[tuple[dict, dict]], dict[str, int]]:
    """逐行读出 (head, body) 记录，并统计解析情况。

    空 body 不算解析失败（删除图元后残留的墓碑记录），与 PCB 解析口径一致。
    """
    if not _is_path(path):
        raise SchematicParseError(f"原理图路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    path_s = os.fspath(path)
    try:
        with open(path_s, encoding="utf-8-sig") as f:
            lines = f.read().split("\n")
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SchematicParseError(f"原理图不可读: {_safe_text(path_s)}: {_safe_text(exc)}") from exc

    recs: list[tuple[dict, dict]] = []
    stats = {"lines": 0, "bad_head": 0, "bad_body": 0, "empty_body": 0}
    for line in lines:
        if not line.strip():
            continue
        stats["lines"] += 1
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw, object_pairs_hook=_unique_json_fields)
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
                body = json.loads(body_raw, object_pairs_hook=_unique_json_fields)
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
        if not doc or not isinstance(doc[0], (tuple, list)) or len(doc[0]) < 2 or not isinstance(doc[0][1], dict):
            continue
        dh = doc[0][1]
        if dh.get("docType") != "SYMBOL":
            continue
        uid = _safe_text(dh.get("uuid") or "")
        if not uid:
            continue
        raw_pins: dict[str, dict] = {}
        pin_attrs: dict[str, dict[str, object]] = {}
        pin_attr_locs: dict[str, tuple[str, str]] = {}
        for item in doc:
            if not isinstance(item, (tuple, list)) or len(item) < 2:
                continue
            head, body = item[0], item[1]
            if not isinstance(head, dict) or (body is not None and not isinstance(body, dict)):
                continue
            t = head.get("type")
            hid = _safe_text(head.get("id") or "")
            if t == "PIN":
                if hid:
                    if body:
                        raw_pins[hid] = body
                    else:
                        raw_pins.pop(hid, None)
            elif t == "ATTR":
                if not body:
                    if hid and hid in pin_attr_locs:
                        _par, _k = pin_attr_locs.pop(hid)
                        pin_attrs.get(_par, {}).pop(_k, None)
                else:
                    parent = _safe_text(body.get("parentId") or "")
                    key = body.get("key")
                    if parent and key:
                        k_str = _safe_text(key)
                        if hid and hid in pin_attr_locs:
                            _opar, _ok = pin_attr_locs.pop(hid)
                            pin_attrs.get(_opar, {}).pop(_ok, None)
                        pin_attrs.setdefault(parent, {})[k_str] = body.get("value")
                        if hid:
                            pin_attr_locs[hid] = (parent, k_str)
        entries: list[tuple[str, float, float, str]] = []
        for pid, body in raw_pins.items():
            pnum = pin_attrs.get(pid, {}).get("Pin Number")
            pnum_s = _safe_text(pnum).strip()
            if not pnum_s:
                continue
            try:
                raw_x, raw_y = body["x"], body["y"]
                if isinstance(raw_x, bool) or isinstance(raw_y, bool):
                    continue
                px = float(raw_x)
                py = float(raw_y)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not (math.isfinite(px) and math.isfinite(py)):
                continue
            entries.append((pnum_s, px, py, _safe_text(body.get("partId") or "")))
        if entries:
            symbols[uid] = entries
    return symbols


def _extract_symbol_pin_names(docs: list[list[tuple[dict, dict]]]) -> dict[str, dict[tuple[str, str], str]]:
    """从前置 SYMBOL 文档块提取符号引脚名：symbol_uuid -> {(part_id, pin_number): pin_name}。"""
    result: dict[str, dict[tuple[str, str], str]] = {}
    for doc in docs:
        if not doc or not isinstance(doc[0], (tuple, list)) or len(doc[0]) < 2 or not isinstance(doc[0][1], dict):
            continue
        dh = doc[0][1]
        if dh.get("docType") != "SYMBOL":
            continue
        uid = _safe_text(dh.get("uuid") or "")
        if not uid:
            continue
        raw_pins: dict[str, str] = {}
        pin_attrs: dict[str, dict[str, object]] = {}
        pin_attr_locs: dict[str, tuple[str, str]] = {}
        for item in doc:
            if not isinstance(item, (tuple, list)) or len(item) < 2:
                continue
            head, body = item[0], item[1]
            if not isinstance(head, dict) or (body is not None and not isinstance(body, dict)):
                continue
            t = head.get("type")
            hid = _safe_text(head.get("id") or "")
            if t == "PIN":
                if hid:
                    if body:
                        raw_pins[hid] = _safe_text(body.get("partId") or "")
                    else:
                        raw_pins.pop(hid, None)
            elif t == "ATTR":
                if not body:
                    if hid and hid in pin_attr_locs:
                        _par, _k = pin_attr_locs.pop(hid)
                        pin_attrs.get(_par, {}).pop(_k, None)
                else:
                    parent = _safe_text(body.get("parentId") or "")
                    key = body.get("key")
                    if parent and key:
                        k_str = _safe_text(key)
                        if hid and hid in pin_attr_locs:
                            _opar, _ok = pin_attr_locs.pop(hid)
                            pin_attrs.get(_opar, {}).pop(_ok, None)
                        pin_attrs.setdefault(parent, {})[k_str] = body.get("value")
                        if hid:
                            pin_attr_locs[hid] = (parent, k_str)
        mapping: dict[tuple[str, str], str] = {}
        for pid, part_id in raw_pins.items():
            attrs = pin_attrs.get(pid, {})
            pnum = _safe_text(attrs.get("Pin Number")).strip()
            pname = _safe_text(attrs.get("Pin Name")).strip()
            if pnum and pname:
                mapping[(part_id, pnum)] = pname
        if mapping:
            result.setdefault(uid, {}).update(mapping)
    return result


def parse_schematic(path: str) -> Schematic:
    """解析单个 `.esch2` 图页文件。"""
    recs, stats = _read_records(path)
    path_s = os.fspath(path)
    if not recs:
        raise SchematicParseError(f"原理图文件无有效记录: {_safe_text(path_s)}")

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
        raise SchematicParseError(f"原理图文件缺少 DOCHEAD: {_safe_text(path_s)}")

    symbol_pins = _extract_symbol_pins(docs[:-1])
    symbol_pin_names = _extract_symbol_pin_names(docs[:-1])
    page_recs = docs[-1]

    page_name = ""
    raw_comps: dict[str, dict] = {}
    attrs: dict[str, dict[str, str]] = {}
    attr_locs: dict[str, tuple[str, str]] = {}

    for head, body in page_recs:
        t = head.get("type")
        hid = _safe_text(head.get("id") or "")
        if t == "META" and body and not page_name:
            page_name = _safe_text(body.get("title") or "").strip()
        elif t == "COMPONENT":
            cid = _safe_text(head.get("id") or "")
            if cid:
                if body:
                    raw_comps[cid] = body
                else:
                    # 空 body 为删除墓碑记录：撤销先前同 id 的器件，防已删器件复活。
                    raw_comps.pop(cid, None)
                    attrs.pop(cid, None)
        elif t == "ATTR":
            if not body:
                if hid and hid in attr_locs:
                    _par, _k = attr_locs.pop(hid)
                    attrs.get(_par, {}).pop(_k, None)
            else:
                parent = _safe_text(body.get("parentId") or "")
                key = body.get("key")
                if parent and key:
                    k_str = _safe_text(key)
                    if hid and hid in attr_locs:
                        _opar, _ok = attr_locs.pop(hid)
                        attrs.get(_opar, {}).pop(_ok, None)
                    attrs.setdefault(parent, {})[k_str] = body.get("value")
                    if hid:
                        attr_locs[hid] = (parent, k_str)

    if not page_name:
        page_name = os.path.splitext(os.path.basename(path_s))[0]

    page = SchematicPage(name=page_name, file=os.path.basename(path_s))
    for cid, body in raw_comps.items():
        a = attrs.get(cid, {})
        des = _safe_text(a.get("Designator") or "").strip()
        if not des:
            continue  # 电源/地符号等无位号对象不是器件
        raw_x = body.get("x", 0)
        raw_y = body.get("y", 0)
        raw_rot = body.get("rotation", 0)
        if isinstance(raw_x, bool) or isinstance(raw_y, bool) or isinstance(raw_rot, bool):
            continue
        try:
            x = float(raw_x or 0)
            y = float(raw_y or 0)
            rot = float(raw_rot or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(rot)):
            continue  # NaN/Inf 坐标会让后续版面与距离计算得出假结果
        mirror = _is_mirror_flag(body.get("isMirror"))
        part_id = _safe_text(body.get("partId") or "")
        sym_uuid = _safe_text(a.get("Symbol") or "")
        resolved_pins: dict[str, tuple[float, float]] = {}
        resolved_names: dict[str, str] = {}
        raw_entries = symbol_pins.get(sym_uuid) or []
        if raw_entries:
            matched = [e for e in raw_entries if part_id and e[3] == part_id] or raw_entries
            seen_counts: dict[str, int] = {}
            for pnum, _, _, _ in matched:
                seen_counts[pnum] = seen_counts.get(pnum, 0) + 1
            name_map = symbol_pin_names.get(sym_uuid) or {}
            for pnum, dx, dy, p_part_id in matched:
                pname = name_map.get((p_part_id or part_id, pnum), "").strip()
                if pname and seen_counts[pnum] == 1:
                    resolved_names[pnum] = pname
                if seen_counts[pnum] != 1:
                    continue
                try:
                    px, py = _transform_pin(x, y, dx, dy, rot, mirror)
                except (ValueError, OverflowError, ZeroDivisionError):
                    continue
                if math.isfinite(px) and math.isfinite(py):
                    resolved_pins[pnum] = (px, py)
        page.components[des] = SchComponent(
            designator=des,
            page=page_name,
            page_file=os.path.basename(path_s),
            x=x,
            y=y,
            rotation=rot,
            mirror=mirror,
            unique_id=_safe_text(a.get("Unique ID") or ""),
            part_id=part_id,
            symbol_uuid=sym_uuid,
            pins=resolved_pins,
            pin_names=resolved_names,
        )

    return Schematic(pages=[page], stats=stats)


def load_schematic(sch_dir: str) -> Schematic:
    """加载原理图目录下的全部 `.esch2` 图页。

    多图页工程按文件名排序合并；任一图页解析失败都会抛错，
    不静默跳过——少读一页会让「器件在哪个图页」变成错误结论。
    """
    if not _is_path(sch_dir):
        raise SchematicParseError(f"原理图目录路径必须是非空字符串或路径对象，实际为 {type(sch_dir).__name__}")
    try:
        sch_dir_s = os.fspath(sch_dir)
        exists = os.path.isdir(sch_dir_s)
    except (OSError, TypeError, ValueError) as exc:
        raise SchematicParseError(f"原理图目录路径无效: {_safe_text(sch_dir)}: {_safe_text(exc)}") from exc
    if not exists:
        raise SchematicParseError(f"原理图目录不存在: {_safe_text(sch_dir_s)}")

    try:
        files = sorted(
            f
            for f in os.listdir(sch_dir_s)
            if isinstance(f, str)
            and f.endswith(".esch2")
            and os.path.isfile(os.path.join(sch_dir_s, f))
        )
    except (OSError, TypeError, ValueError) as exc:
        raise SchematicParseError(f"原理图目录不可读: {_safe_text(sch_dir_s)}: {_safe_text(exc)}") from exc
    if not files:
        raise SchematicParseError(f"原理图目录下没有 .esch2 文件: {_safe_text(sch_dir_s)}")

    pages: list[SchematicPage] = []
    stats = {"lines": 0, "bad_head": 0, "bad_body": 0, "empty_body": 0}
    for f in files:
        sch = parse_schematic(os.path.join(sch_dir_s, f))
        pages.extend(sch.pages)
        for k, v in sch.stats.items():
            stats[k] = stats.get(k, 0) + v
    return Schematic(pages=pages, stats=stats)
