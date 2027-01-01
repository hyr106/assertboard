"""网表取证：解析嘉立创EDA 导出的 JLCEDA 格式网表。

已实测的结构（breath-led 案例，netlist version 5）：
{
  "version": "5",
  "projectId": "<uuid>",
  "components": {
    "gge15": {
      "props": {
        "Designator": "C1",
        "Value": "10uF",
        "Supplier Part": "C19702",
        "Supplier Footprint": "0603",
        "FootprintName": "C0603",
        "DeviceName": "CL10A106KP8NNNC",
        "Unique ID": "gge15",
        ...
      },
      "pinInfoMap": {
        "1": {"name": "", "number": "1", "net": "N1_TH", ...},
        "2": {"name": "", "number": "2", "net": "GND", ...}
      }
    }
  },
  "designRule": {...}, "netClass": {}, ...
}

关键约定（来自练习实测）：
- components 的键是 Source 层 Unique ID（ggeN），不是位号
- 位号在 props["Designator"]
- 引脚必须按 pinInfoMap 的键（即 pin number）索引，
  不能按 pin name —— Type-C 有两个 VBUS / 两个 GND，同名会互相覆盖
- net 为空字符串表示该引脚悬空
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


@dataclass
class Pin:
    """单个引脚的取证结果。"""

    number: str
    name: str
    net: str

    @property
    def is_floating(self) -> bool:
        return self.net.strip() == ""


@dataclass
class Component:
    """单个器件的取证结果。"""

    unique_id: str
    designator: str
    value: str
    supplier_part: str
    supplier_footprint: str
    footprint_name: str
    device_name: str
    manufacturer: str
    manufacturer_part: str
    part_class: str
    pins: dict[str, Pin] = field(default_factory=dict)
    raw_props: dict[str, str] = field(default_factory=dict)

    def pin(self, number: str) -> Pin | None:
        """按引脚编号取引脚。

        必须用 number 而非 name —— 同名多引脚（Type-C 双 VBUS/双 GND）
        按 name 索引会互相覆盖，导致漏检悬空引脚。
        """
        if not isinstance(self.pins, dict):
            return None
        return self.pins.get(_text(number))

    def pins_by_name(self, name: str) -> list[Pin]:
        """按引脚名取全部同名引脚（用于同名多引脚断言）。"""
        vals = self.pins.values() if isinstance(self.pins, dict) else []
        return [p for p in vals if isinstance(p, Pin) and p.name == name]


@dataclass
class Netlist:
    """整份网表的取证结果。"""

    version: str
    project_id: str
    components: dict[str, Component]
    raw: dict

    # ---------- 便捷查询 ----------

    def by_designator(self, designator: str) -> Component | None:
        for c in self.components.values():
            if c.designator == designator:
                return c
        return None

    def designators(self) -> list[str]:
        return sorted(c.designator for c in self.components.values())

    def all_pins(self) -> list[tuple[Component, Pin]]:
        out: list[tuple[Component, Pin]] = []
        for c in self.components.values():
            for p in c.pins.values():
                out.append((c, p))
        return out

    def net_members(self) -> dict[str, list[tuple[str, str]]]:
        """网络 -> [(位号, 引脚号)] 列表。"""
        nets: dict[str, list[tuple[str, str]]] = {}
        for comp, pin in self.all_pins():
            if pin.is_floating:
                continue
            nets.setdefault(pin.net, []).append((comp.designator, pin.number))
        for v in nets.values():
            v.sort()
        return nets

    def net_names(self) -> list[str]:
        return sorted(self.net_members().keys())

    def floating_pins(self) -> list[tuple[str, str, str]]:
        """悬空引脚列表：[(位号, 引脚号, 引脚名)]。"""
        out = []
        for comp, pin in self.all_pins():
            if pin.is_floating:
                out.append((comp.designator, pin.number, pin.name))
        return sorted(out)


def _text(value: object) -> str:
    """JSON null 归一化为空串；超大整数/异常 __str__ 与孤立代理字符安全降级，不抛裸错。"""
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


def _prop(props: dict, key: str) -> str:
    return _text(props.get(key, ""))


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝网表 JSON 重复键，防止同名器件/引脚/属性被后者静默覆盖。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {_text(key)!r}")
        result[key] = value
    return result


def load_netlist(path: str) -> Netlist:
    """从文件加载 JLCEDA 网表；路径非法抛 ValueError，读取/解码/JSON 错误统一抛 ValueError 说明路径。"""
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"网表路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"网表路径对象无效: {_text(exc)}") from exc
    if not isinstance(path_s, str) or not path_s.strip():
        raise ValueError(f"网表路径必须是非空文本路径，实际为 {type(path_s).__name__}")
    try:
        with open(path_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"网表不可读或不是合法 JSON: {path_s}: {_text(exc)}") from exc
    return parse_netlist(data)


def parse_netlist(data: dict) -> Netlist:
    """从已解析的 JSON 构造 Netlist；畸形结构抛带字段路径的 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError(f"网表顶层必须是 JSON 对象，实际为 {type(data).__name__}")
    raw_components = data.get("components")
    if raw_components is None:
        raw_components = {}
    if not isinstance(raw_components, dict):
        raise ValueError(
            f"网表 components 必须是 JSON 对象，实际为 {type(raw_components).__name__}"
        )
    components: dict[str, Component] = {}

    for uid, cdata in raw_components.items():
        if not isinstance(cdata, dict):
            raise ValueError(
                f"网表器件 {_text(uid)!r} 必须是 JSON 对象，实际为 {type(cdata).__name__}"
            )
        props = cdata.get("props")
        if props is None:
            props = {}
        if not isinstance(props, dict):
            raise ValueError(
                f"网表器件 {_text(uid)!r}.props 必须是 JSON 对象，实际为 {type(props).__name__}"
            )
        raw_pins = cdata.get("pinInfoMap")
        if raw_pins is None:
            raw_pins = {}
        if not isinstance(raw_pins, dict):
            raise ValueError(
                f"网表器件 {_text(uid)!r}.pinInfoMap 必须是 JSON 对象，实际为 {type(raw_pins).__name__}"
            )
        pins: dict[str, Pin] = {}

        uid_s = _text(uid)
        for pnum, pinfo in raw_pins.items():
            if not isinstance(pinfo, dict):
                raise ValueError(
                    f"网表器件 {_text(uid)!r} 引脚 {_text(pnum)!r} 必须是 JSON 对象，实际为 {type(pinfo).__name__}"
                )
            pnum_s = _text(pnum)
            raw_number = pinfo.get("number")
            pins[pnum_s] = Pin(
                number=pnum_s if raw_number in (None, "") else _text(raw_number),
                name=_text(pinfo.get("name")),
                net=_text(pinfo.get("net")),
            )

        components[uid_s] = Component(
            unique_id=uid_s,
            designator=_prop(props, "Designator"),
            value=_prop(props, "Value"),
            supplier_part=_prop(props, "Supplier Part"),
            supplier_footprint=_prop(props, "Supplier Footprint"),
            footprint_name=_prop(props, "FootprintName"),
            device_name=_prop(props, "DeviceName"),
            manufacturer=_prop(props, "Manufacturer"),
            manufacturer_part=_prop(props, "Manufacturer Part"),
            part_class=_prop(props, "JLCPCB Part Class"),
            pins=pins,
            raw_props={k: _prop(props, k) for k in props},
        )

    return Netlist(
        version=_text(data.get("version")),
        project_id=_text(data.get("projectId")),
        components=components,
        raw=data,
    )
