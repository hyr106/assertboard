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
- 只解析图页块内的 `COMPONENT` 坐标，不解析引脚在图页上的绝对坐标
  （引脚坐标需叠加符号库内的引脚相对坐标与镜像/旋转，本模块未实现）。
- 图页坐标是原理图单位，不是毫米，也不是 PCB 坐标；两者不可混用。
"""

from __future__ import annotations

import json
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

    def to_dict(self) -> dict:
        return {
            "designator": self.designator,
            "page": self.page,
            "page_file": self.page_file,
            "x": self.x,
            "y": self.y,
            "rotation": self.rotation,
            "mirror": self.mirror,
            "unique_id": self.unique_id,
        }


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
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")

    recs: list[tuple[dict, dict]] = []
    stats = {"lines": 0, "bad_head": 0, "bad_body": 0, "empty_body": 0}
    for line in lines:
        if not line.strip():
            continue
        stats["lines"] += 1
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw)
        except json.JSONDecodeError:
            stats["bad_head"] += 1
            continue
        body_raw = rest.rstrip("|")
        if not body_raw.strip():
            stats["empty_body"] += 1
            body = {}
        else:
            try:
                body = json.loads(body_raw)
            except json.JSONDecodeError:
                stats["bad_body"] += 1
                continue
        if not isinstance(head, dict) or not isinstance(body, dict):
            stats["bad_body"] += 1
            continue
        recs.append((head, body))
    return recs, stats


def parse_schematic(path: str) -> Schematic:
    """解析单个 `.esch2` 图页文件。"""
    recs, stats = _read_records(path)
    if not recs:
        raise SchematicParseError(f"原理图文件无有效记录: {path}")

    # 找到最后一个 DOCHEAD：它之后的内容是图页本体
    last_doc = -1
    for i, (head, body) in enumerate(recs):
        if head.get("type") == "DOCHEAD":
            last_doc = i
    if last_doc < 0:
        raise SchematicParseError(f"原理图文件缺少 DOCHEAD: {path}")

    page_recs = recs[last_doc:]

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
        except (TypeError, ValueError):
            continue
        page.components[des] = SchComponent(
            designator=des,
            page=page_name,
            page_file=os.path.basename(path),
            x=x,
            y=y,
            rotation=rot,
            mirror=bool(body.get("isMirror")),
            unique_id=str(a.get("Unique ID") or ""),
            part_id=str(body.get("partId") or ""),
        )

    return Schematic(pages=[page], stats=stats)


def load_schematic(sch_dir: str) -> Schematic:
    """加载原理图目录下的全部 `.esch2` 图页。

    多图页工程按文件名排序合并；任一图页解析失败都会抛错，
    不静默跳过——少读一页会让「器件在哪个图页」变成错误结论。
    """
    if not os.path.isdir(sch_dir):
        raise SchematicParseError(f"原理图目录不存在: {sch_dir}")

    files = sorted(f for f in os.listdir(sch_dir) if f.endswith(".esch2"))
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
