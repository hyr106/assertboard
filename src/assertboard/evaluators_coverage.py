"""覆盖扩展断言求值器（第 121–140 类）：网表属性/拓扑、PCB 几何/DFM、生产与丝印补盲。

遵循与 evaluators.py 相同的只读与确定性原则：
- 不修改源工程文件，只依据真实网表 / PCB / 生产数据判定；
- 证据不足一律返回 UNVERIFIABLE，不伪装成 PASS；
- 所有直接读取 ctx.netlist 的求值器均已登记在 evaluators.NETLIST_DEPENDENT_KINDS。
"""

from __future__ import annotations

import glob
import math
import os
import re
import zipfile

from .assertion import Assertion, Result, Violation
from .evaluators import (
    Context,
    _error,
    _fail,
    _matches_prefixes,
    _need_pcb,
    _ok,
    _resolve_export_path,
    _two_pin_nets,
    _unverifiable,
    evaluator,
)
from .evidence.connectivity import point_to_segment
from .evidence.geometry import (
    arc_rect_distance,
    point_rect_distance as _geom_point_rect_distance,
    segment_rect_distance as _geom_segment_rect_distance,
)
from .evidence.nominal import nominal_si
from .evidence.pcb import MIL_TO_MM, mil_to_mm
from .evidence.via_layers import load_via_layers
from .intent_params import coverage_intent_error

_PLACEHOLDER_TOKENS = {"?", "??", "TBD", "TODO", "N/A", "NONE", "-"}
_DNP_TOKENS = {"DNP", "DNI", "NC", "NM", "NOT POPULATED", "DO NOT POPULATE", "不贴", "空贴"}
_COVERAGE_NETLIST_KINDS = {
    "component_attribute_present",
    "pins_common_net",
    "component_value_parseable",
    "led_current_limit_resistor",
    "netlist_designators_valid",
    "pcb_copper_net_sync",
}


def _finite(*values: float) -> bool:
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        try:
            if not math.isfinite(v):
                return False
        except OverflowError:
            return False
    return True


def _split_designators(text: object) -> list[str]:
    return [p.strip() for p in str(text or "").replace(";", ",").split(",") if p.strip()]


def _is_dnp_row(row) -> bool:
    val_s = str(row.value or "").strip()
    raw_blob = " ".join(str(v) for v in (row.raw or {}).values()).upper()
    return (
        val_s.upper() in _DNP_TOKENS
        or any(tok in raw_blob.split() for tok in ("DNP", "DNI"))
        or "DO NOT POPULATE" in raw_blob
        or "不贴" in raw_blob
    )


def _is_placeholder(text: object) -> bool:
    s = str(text or "").strip()
    return not s or s.upper() in _PLACEHOLDER_TOKENS


def _segment_rect_distance(
    x1: float, y1: float, x2: float, y2: float,
    cx: float, cy: float, hw: float, hh: float,
    angle_deg: float = 0.0,
) -> float:
    """线段到（可旋转）矩形的最小距离；相交 / 端点在矩形内返回 0。"""
    if hw <= 0 or hh <= 0:
        return point_to_segment(cx, cy, x1, y1, x2, y2)
    return _geom_segment_rect_distance(
        x1, y1, x2, y2, cx, cy, hw * 2.0, hh * 2.0, angle_deg
    )


def _point_rect_distance(
    px: float, py: float, cx: float, cy: float, hw: float, hh: float,
    angle_deg: float = 0.0,
) -> float:
    return _geom_point_rect_distance(px, py, cx, cy, hw * 2.0, hh * 2.0, angle_deg)


# ==========================================================================
# 121–125：网表 / 原理图补齐
# ==========================================================================


@evaluator("component_attribute_present")
def eval_component_attribute_present(a: Assertion, ctx: Context) -> Result:
    """器件关键属性不得为空或占位符（Value / MPN / Footprint / 立创编号）。"""
    err = coverage_intent_error("component_attribute_present", a.params)
    if err:
        return _error(a, err)

    fields = list(dict.fromkeys(a.params.get("fields", ["value_or_mpn"])))
    explicit = a.params.get("designators")
    exclude = {d.strip() for d in a.params.get("exclude", [])}
    nl = ctx.netlist

    comps = []
    violations: list[Violation] = []
    if explicit:
        for des in [d.strip() for d in explicit]:
            comp = nl.by_designator(des)
            if comp is None:
                violations.append(
                    Violation(designator=des, expected="器件存在于网表且具备属性", actual="未找到器件")
                )
            elif des not in exclude:
                comps.append(comp)
    else:
        comps = [c for c in nl.components.values() if c.designator.strip() not in exclude]

    if not comps and not violations:
        return _unverifiable(a, "网表中没有可核对属性的器件")

    for comp in comps:
        des = comp.designator.strip()
        for field in fields:
            if field == "value":
                ok = not _is_placeholder(comp.value)
                actual = comp.value
                expected = "Value 非空且非占位符"
            elif field == "mpn":
                ok = not _is_placeholder(comp.manufacturer_part)
                actual = comp.manufacturer_part
                expected = "Manufacturer Part 非空且非占位符"
            elif field == "footprint":
                actual = comp.supplier_footprint or comp.footprint_name
                ok = not _is_placeholder(actual)
                expected = "封装（Supplier Footprint / Footprint）非空且非占位符"
            elif field == "lcsc":
                ok = not _is_placeholder(comp.supplier_part)
                actual = comp.supplier_part
                expected = "立创编号（Supplier Part）非空且非占位符"
            else:  # value_or_mpn
                actual = comp.value if not _is_placeholder(comp.value) else comp.manufacturer_part
                ok = not _is_placeholder(comp.value) or not _is_placeholder(comp.manufacturer_part)
                expected = "Value 或 Manufacturer Part 至少一项非空且非占位符"
            if not ok:
                violations.append(
                    Violation(
                        designator=des,
                        expected=expected,
                        actual=str(actual or "(空)"),
                        detail=f"器件属性 {field} 缺失或为占位符",
                    )
                )

    checked = len(comps) * len(fields)
    evidence = f"核对 {len(comps)} 个器件的 {len(fields)} 项属性（共 {checked} 项）"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 项缺失")
    return _ok(a, evidence + "，均非空且非占位符")


@evaluator("pins_common_net")
def eval_pins_common_net(a: Assertion, ctx: Context) -> Result:
    """多个指定引脚必须位于同一网络，可选核对网络名。"""
    err = coverage_intent_error("pins_common_net", a.params)
    if err:
        return _error(a, err)

    pins = [p.strip() for p in a.params["pins"]]
    want_net = str(a.params.get("expected_net", "")).strip()
    nl = ctx.netlist

    actual_nets: dict[str, str] = {}
    violations: list[Violation] = []
    for pin_ref in pins:
        des, pin_no = pin_ref.split(".", 1)
        comp = nl.by_designator(des)
        if comp is None:
            violations.append(
                Violation(designator=des, pin=pin_no, expected="器件存在", actual="网表中未找到器件", detail=pin_ref)
            )
            continue
        pin = comp.pins.get(pin_no)
        if pin is None:
            violations.append(
                Violation(designator=des, pin=pin_no, expected="引脚存在", actual="引脚未找到", detail=pin_ref)
            )
            continue
        net = pin.net.strip()
        if not net:
            violations.append(
                Violation(designator=des, pin=pin_no, expected="引脚接入网络", actual="(悬空)", detail=pin_ref)
            )
            continue
        actual_nets[pin_ref] = net

    if violations:
        return _fail(a, violations[:20], f"核对引脚 {', '.join(pins)}，存在缺失或未连接引脚")

    unique_nets = sorted(set(actual_nets.values()))
    detail = "，".join(f"{ref}={net}" for ref, net in actual_nets.items())
    if len(unique_nets) > 1:
        return _fail(
            a,
            [Violation(
                expected="所有指定引脚位于同一网络",
                actual=f"分属 {len(unique_nets)} 个网络: {', '.join(unique_nets)}",
                detail=detail,
            )],
            f"核对引脚 {detail}",
        )
    actual_net = unique_nets[0]
    if want_net and actual_net != want_net:
        return _fail(
            a,
            [Violation(net=actual_net, expected=f"公共网络为 {want_net}", actual=actual_net, detail=detail)],
            f"核对引脚 {detail}",
        )
    suffix = f"，等于期望网络 {want_net}" if want_net else ""
    return _ok(a, f"核对引脚 {detail}，全部同属网络 {actual_net}{suffix}")


@evaluator("component_value_parseable")
def eval_component_value_parseable(a: Assertion, ctx: Context) -> Result:
    """R / C / L 器件的 Value 必须能按 Ω / F / H 解析为有效标称值。"""
    err = coverage_intent_error("component_value_parseable", a.params)
    if err:
        return _error(a, err)

    prefixes = tuple(p.strip().upper() for p in a.params.get("prefixes", ["R", "C", "L"]))
    unit_map = {"R": "ohm", "C": "F", "L": "H"}
    unknown = [p for p in prefixes if p not in unit_map]
    if unknown:
        return _error(a, f"prefixes 仅支持 R/C/L，收到不支持的 {unknown}")
    explicit = a.params.get("designators")
    exclude = {d.strip() for d in a.params.get("exclude", [])}
    nl = ctx.netlist

    violations: list[Violation] = []
    if explicit:
        comps = []
        for des in [d.strip() for d in explicit]:
            if des in exclude:
                continue
            comp = nl.by_designator(des)
            if comp is None:
                violations.append(
                    Violation(
                        designator=des,
                        expected="器件存在于网表且 Value 可解析",
                        actual="未找到器件",
                        detail=f"显式指定的位号 {des} 不存在于网表",
                    )
                )
            else:
                comps.append(comp)
    else:
        comps = [
            c for c in nl.components.values()
            if _matches_prefixes(c.designator.strip(), prefixes)
            and c.designator.strip() not in exclude
        ]

    if not comps and not violations:
        return _unverifiable(a, f"网表中没有匹配前缀 {list(prefixes)} 的可解析器件")
    parsed = 0
    for comp in comps:
        des = comp.designator.strip()
        prefix = next((p for p in re.findall(r"[A-Za-z]+", des.upper())[:1] if p in unit_map), "")
        unit = unit_map.get(prefix)
        if unit is None:
            return _error(a, f"无法从位号 {des} 推断单位（仅支持 R/C/L 前缀）")
        raw = comp.value.strip()
        si = nominal_si(raw, unit) if raw else None
        if si is None:
            violations.append(
                Violation(
                    designator=des,
                    expected=f"Value 可按 {unit} 解析为有效标称值",
                    actual=raw or "(空)",
                    detail=f"原始值 {raw!r} 无法解析为单位 {unit} 的标称值",
                )
            )
        elif si < 0:
            violations.append(
                Violation(designator=des, expected=f"标称值 >= 0 {unit}", actual=f"{si} {unit}")
            )
        else:
            parsed += 1

    evidence = f"核对 {len(comps)} 个 R/C/L 器件 Value，{parsed} 个成功解析，{len(violations)} 个失败"
    if violations:
        return _fail(a, violations[:20], evidence)
    return _ok(a, evidence)


@evaluator("led_current_limit_resistor")
def eval_led_current_limit_resistor(a: Assertion, ctx: Context) -> Result:
    """LED 至少一侧网络须经电阻串联到有其它器件引脚的网络（排除并联与另一端悬空）。"""
    err = coverage_intent_error("led_current_limit_resistor", a.params)
    if err:
        return _error(a, err)

    explicit = a.params.get("designators")
    exclude = {d.strip() for d in a.params.get("exclude", [])} | {
        d.strip() for d in a.params.get("exempt_designators", [])
    }
    res_prefixes = tuple(p.strip().upper() for p in a.params.get("resistor_prefixes", ["R"]))
    nl = ctx.netlist

    leds = []
    violations: list[Violation] = []
    if explicit:
        for des in [d.strip() for d in explicit]:
            if des in exclude:
                continue
            comp = nl.by_designator(des)
            if comp is None:
                violations.append(
                    Violation(designator=des, expected="LED 器件存在于网表", actual="未找到器件")
                )
            else:
                leds.append(comp)
    else:
        for comp in nl.components.values():
            des = comp.designator.strip()
            if des in exclude:
                continue
            blob = " ".join(
                str(v or "") for v in (
                    comp.value, comp.device_name, comp.manufacturer_part,
                    comp.supplier_footprint, comp.footprint_name,
                )
            ).upper()
            if des.upper().startswith("LED") or "LED" in blob:
                leds.append(comp)

    if not leds and not violations:
        return _unverifiable(a, "网表中未识别到 LED 器件（可用 designators 显式指定）")

    resistors = [
        c for c in nl.components.values()
        if _matches_prefixes(c.designator.strip(), res_prefixes)
    ]
    net_members = nl.net_members()
    checked = 0
    unverified: list[str] = []
    ledger: list[str] = []
    for led in leds:
        des = led.designator.strip()
        pins = list(led.pins.values())
        pair = _two_pin_nets(led)
        if len(pins) != 2 or pair is None:
            unverified.append(f"{des}(非两脚或引脚未接入网络)")
            continue
        checked += 1
        net_a, net_b = pair
        found = None
        for r in resistors:
            rpair = _two_pin_nets(r)
            if rpair is None:
                continue
            r1, r2 = rpair
            rdes = r.designator.strip()
            for rnet, onet in ((r1, r2), (r2, r1)):
                if rnet not in (net_a, net_b) or onet in (net_a, net_b):
                    continue
                # 真正的串联限流电阻：另一端必须接到还有其它器件引脚的网络；
                # 若只连到孤立网络（仅本电阻一个引脚），电阻没有形成到电源/驱动的通路，
                # 不能因为「电阻有一端挂在 LED 所在网络」就放行（否则 F27 单改 D1 会漏检）。
                others = [m for m in net_members.get(onet, []) if m[0] != rdes]
                if not others:
                    continue
                found = (rdes, rnet, onet)
                break
            if found:
                break
        if found is None:
            violations.append(
                Violation(
                    designator=des,
                    net=f"{net_a}/{net_b}",
                    expected="LED 至少一侧网络串联限流电阻到第三网络",
                    actual="两侧网络均未找到串联电阻",
                    detail="直接接电源/地或仅并联电阻会导致 LED 过流烧毁",
                )
            )
        else:
            ledger.append(f"{des}->{found[0]}({found[1]}→{found[2]})")

    if checked == 0 and not violations:
        return _unverifiable(a, f"识别到 LED 但均为 {len(pins) if pins else 0} 脚/非两脚器件，无法按两脚 LED 判定: {', '.join(unverified)}")

    evidence = f"核对 {checked} 个两脚 LED 的串联限流电阻"
    if ledger:
        evidence += "：" + "；".join(ledger[:10])
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 个无串联电阻")
    if unverified:
        return _unverifiable(a, evidence + f"；另有 {len(unverified)} 个 LED 无法判定: {', '.join(unverified)}")
    return _ok(a, evidence)


@evaluator("netlist_designators_valid")
def eval_netlist_designators_valid(a: Assertion, ctx: Context) -> Result:
    """网表位号须非空、无 ?、符合前缀+编号格式且大小写不敏感唯一。"""
    err = coverage_intent_error("netlist_designators_valid", a.params)
    if err:
        return _error(a, err)

    require_annotated = bool(a.params.get("require_annotated", True))
    exempt = {d.strip() for d in a.params.get("exempt_designators", [])}
    nl = ctx.netlist
    comps = [c for c in nl.components.values() if c.designator.strip() not in exempt]
    if not comps:
        return _unverifiable(a, "网表中没有可核对位号的器件")

    violations: list[Violation] = []
    seen: dict[str, list[str]] = {}
    pattern = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\d[A-Za-z0-9_]*$")
    for comp in comps:
        raw = comp.designator
        des = raw.strip()
        if not des:
            violations.append(
                Violation(designator="", expected="位号非空", actual="(空)", detail=f"unique_id={comp.unique_id}")
            )
            continue
        if "?" in des:
            violations.append(Violation(designator=des, expected="位号已完成编号（不含 ?）", actual=des))
        elif require_annotated and not pattern.fullmatch(des):
            violations.append(
                Violation(designator=des, expected="位号符合前缀+编号格式（如 R1 / U3 / LED2）", actual=des)
            )
        seen.setdefault(des.upper(), []).append(des)

    for key, names in seen.items():
        if len(names) > 1:
            violations.append(
                Violation(
                    designator=", ".join(names),
                    expected="位号大小写不敏感唯一",
                    actual=f"{key} 重复 {len(names)} 次",
                    detail="重复位号会导致网表/PCB/BOM 映射歧义",
                )
            )

    evidence = f"核对 {len(comps)} 个网表位号（非空、无 ?、格式{'需含编号' if require_annotated else '不限编号'}、大小写不敏感唯一）"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处异常")
    return _ok(a, evidence)


# ==========================================================================
# 126–135：PCB 几何 / DFM 补齐
# ==========================================================================


@evaluator("pcb_track_pad_clearance")
def eval_pcb_track_pad_clearance(a: Assertion, ctx: Context) -> Result:
    """走线边缘到异网焊盘边缘的最小间距。"""
    err = coverage_intent_error("pcb_track_pad_clearance", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_mil = float(a.params["min_clearance_mm"]) / MIL_TO_MM
    if not math.isfinite(min_mil) or min_mil < 0:
        return _error(a, "min_clearance_mm 换算为 mil 后超出可计算范围")
    nets = {n.strip() for n in a.params.get("nets", [])} or None
    designs = {d.strip() for d in a.params.get("designators", [])} or None
    excl = {d.strip() for d in a.params.get("exclude_designators", [])}
    layer_filter = set(a.params.get("layer_ids", [])) or None
    same_exempt = bool(a.params.get("same_net_exempt", True))

    tracks = [t for t in board.tracks if nets is None or t.net.strip() in nets]
    arcs = [a for a in getattr(board, "arcs", []) if nets is None or a.net.strip() in nets]
    pads = [
        p for p in board.pads
        if (designs is None or p.designator.strip() in designs)
        and p.designator.strip() not in excl
    ]
    if not tracks and not arcs:
        return _unverifiable(a, "PCB 中没有匹配过滤条件的走线")
    if not pads:
        return _unverifiable(a, "PCB 中没有匹配过滤条件的焊盘")
    if layer_filter:
        objects = [*tracks, *arcs]
        known_on_layer = [
            obj for obj in objects
            if (
                getattr(obj, "source_layer_known", True)
                and type(obj.layer_id) is int
                and obj.layer_id > 0
                and obj.layer_id in layer_filter
            )
        ]
        unknown_layer = any(
            not getattr(obj, "source_layer_known", True)
            or type(obj.layer_id) is not int
            or obj.layer_id <= 0
            for obj in objects
        )
        if not known_on_layer and not unknown_layer:
            return _unverifiable(
                a, f"PCB 中没有位于指定层 {sorted(layer_filter)} 的匹配走线/圆弧"
            )

    uncertain = False
    violations: list[Violation] = []
    near_pairs = 0
    comparable_pairs = 0
    min_gap = math.inf

    def _check_pair(
        obj, plabel: str, dist: float, half_w: float, p, layer_id: int,
    ) -> None:
        nonlocal near_pairs, min_gap
        near_pairs += 1
        gap = max(0.0, dist - half_w)
        min_gap = min(min_gap, gap)
        if gap + 1e-6 < min_mil:
            violations.append(
                Violation(
                    designator=p.designator,
                    pin=p.pin,
                    net=obj.net or p.net,
                    expected=f"走线与焊盘间距 >= {a.params['min_clearance_mm']:g} mm",
                    actual=f"{mil_to_mm(gap):.4f} mm",
                    detail=f"{plabel}层 {layer_id}（record={obj.record_id or '?'}）到焊盘 {p.designator}.{p.pin}",
                    pcb_x_mm=f"{mil_to_mm(p.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(p.y_mil):.4f}",
                )
            )

    for t in tracks:
        if (
            not t.source_geometry_known
            or not _finite(t.x1, t.y1, t.x2, t.y2, t.width_mil)
            or t.width_mil < 0
        ):
            uncertain = True
            continue
        if (
            not t.source_layer_known
            or type(t.layer_id) is not int
            or t.layer_id <= 0
        ):
            uncertain = True
            continue
        if layer_filter and t.layer_id not in layer_filter:
            continue
        half_w = max(t.width_mil, 0.0) / 2.0
        txmin, txmax = min(t.x1, t.x2), max(t.x1, t.x2)
        tymin, tymax = min(t.y1, t.y2), max(t.y1, t.y2)
        for p in pads:
            angle_raw = getattr(p, "angle_deg", 0.0)
            if not _finite(p.x_mil, p.y_mil, p.width_mil, p.height_mil, angle_raw, p.hole_mil):
                uncertain = True
                continue
            if p.width_mil <= 0 or p.height_mil <= 0 or p.hole_mil < 0:
                uncertain = True
                continue
            if type(p.layer_id) is not int or p.layer_id <= 0:
                uncertain = True
                continue
            pad_is_multi = p.layer_id == 12 or p.hole_mil > 0
            if not pad_is_multi and p.layer_id != t.layer_id:
                continue
            if layer_filter and not pad_is_multi and p.layer_id not in layer_filter:
                continue
            comparable_pairs += 1
            if same_exempt and p.net.strip() and p.net.strip() == t.net.strip():
                continue
            # 包围盒下界预筛：仅对可能小于阈值的对做精确几何。
            # 焊盘可能带旋转角度，必须用旋转后的轴对齐包围盒（AABB）做下界；
            # 否则 45° 等角度下投影变大时会被按未旋转宽高算出的下界误筛掉。
            # 先除后加并做有限性守卫，防止大尺寸或极端坐标溢出为 inf/nan 后静默跳过该对。
            angle = float(angle_raw or 0.0)
            rad = math.radians(angle)
            cos_a, sin_a = abs(math.cos(rad)), abs(math.sin(rad))
            pad_hx = (p.width_mil / 2.0) * cos_a + (p.height_mil / 2.0) * sin_a
            pad_hy = (p.width_mil / 2.0) * sin_a + (p.height_mil / 2.0) * cos_a
            if not _finite(pad_hx, pad_hy):
                uncertain = True
                continue
            dx = max(p.x_mil - pad_hx - txmax, txmin - (p.x_mil + pad_hx), 0.0)
            dy = max(p.y_mil - pad_hy - tymax, tymin - (p.y_mil + pad_hy), 0.0)
            if not _finite(dx, dy):
                uncertain = True
                continue
            try:
                lb = math.hypot(dx, dy) - half_w
            except OverflowError:
                uncertain = True
                continue
            if not _finite(lb):
                uncertain = True
                continue
            if lb >= min_mil - 1e-9:
                continue
            dist = _segment_rect_distance(
                t.x1, t.y1, t.x2, t.y2, p.x_mil, p.y_mil, p.width_mil / 2, p.height_mil / 2,
                angle,
            )
            if not _finite(dist):
                uncertain = True
                continue
            _check_pair(t, "走线", dist, half_w, p, t.layer_id)

    for arc in arcs:
        if (
            not getattr(arc, "source_geometry_known", True)
            or not _finite(arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil, arc.angle_deg)
            or arc.width_mil < 0
        ):
            uncertain = True
            continue
        if (
            not getattr(arc, "source_layer_known", True)
            or type(arc.layer_id) is not int
            or arc.layer_id <= 0
        ):
            uncertain = True
            continue
        if layer_filter and arc.layer_id not in layer_filter:
            continue
        half_w = max(arc.width_mil, 0.0) / 2.0
        for p in pads:
            angle_raw = getattr(p, "angle_deg", 0.0)
            if not _finite(p.x_mil, p.y_mil, p.width_mil, p.height_mil, angle_raw, p.hole_mil):
                uncertain = True
                continue
            if p.width_mil <= 0 or p.height_mil <= 0 or p.hole_mil < 0:
                uncertain = True
                continue
            if type(p.layer_id) is not int or p.layer_id <= 0:
                uncertain = True
                continue
            pad_is_multi = p.layer_id == 12 or p.hole_mil > 0
            if not pad_is_multi and p.layer_id != arc.layer_id:
                continue
            if layer_filter and not pad_is_multi and p.layer_id not in layer_filter:
                continue
            comparable_pairs += 1
            if same_exempt and p.net.strip() and p.net.strip() == arc.net.strip():
                continue
            dist = arc_rect_distance(
                arc.x1, arc.y1, arc.x2, arc.y2, arc.angle_deg, getattr(arc, "arc_type", "DOT"),
                p.x_mil, p.y_mil, p.width_mil, p.height_mil,
                float(angle_raw or 0.0),
            )
            if not _finite(dist):
                uncertain = True
                continue
            _check_pair(arc, "圆弧走线", dist, half_w, p, arc.layer_id)

    evidence = (
        f"走线-焊盘间距检查：核对直线 {len(tracks)} 段 + 圆弧 {len(arcs)} 段 × 焊盘 {len(pads)} 个，"
        f"近邻精确计算 {near_pairs} 对（焊盘按旋转后矩形）"
    )
    if near_pairs:
        evidence += f"，最小间距 {mil_to_mm(min_gap):.4f} mm"
    if comparable_pairs == 0:
        return _unverifiable(a, evidence + "；没有可比较的同层异网走线/焊盘对，无法核对间距")
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处不足")
    if uncertain:
        return _unverifiable(a, evidence + "；存在几何未知的走线/焊盘，未能全部核对")
    return _ok(a, evidence)


@evaluator("pcb_via_pad_clearance")
def eval_pcb_via_pad_clearance(a: Assertion, ctx: Context) -> Result:
    """过孔铜环边缘到异网焊盘边缘的最小间距。"""
    err = coverage_intent_error("pcb_via_pad_clearance", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_mil = float(a.params["min_clearance_mm"]) / MIL_TO_MM
    if not math.isfinite(min_mil) or min_mil < 0:
        return _error(a, "min_clearance_mm 换算为 mil 后超出可计算范围")
    nets = {n.strip() for n in a.params.get("nets", [])} or None
    designs = {d.strip() for d in a.params.get("designators", [])} or None
    excl = {d.strip() for d in a.params.get("exclude_designators", [])}
    layer_filter = set(a.params.get("layer_ids", [])) or None
    same_exempt = bool(a.params.get("same_net_exempt", True))

    vias = [v for v in board.vias if nets is None or v.net.strip() in nets]
    pads = [
        p for p in board.pads
        if (designs is None or p.designator.strip() in designs)
        and p.designator.strip() not in excl
    ]
    if not vias:
        return _unverifiable(a, "PCB 中没有匹配过滤条件的过孔")
    if not pads:
        return _unverifiable(a, "PCB 中没有匹配过滤条件的焊盘")

    via_layers = load_via_layers(board)
    uncertain = False
    violations: list[Violation] = []
    near_pairs = 0
    comparable_pairs = 0
    min_gap = math.inf
    for v in vias:
        if not _finite(v.x_mil, v.y_mil, v.diameter_mil) or v.diameter_mil <= 0:
            uncertain = True
            continue
        contacts = via_layers.contact_layers(v)
        if contacts is None:
            uncertain = True
            continue
        r_via = v.diameter_mil / 2.0
        for p in pads:
            angle_raw = getattr(p, "angle_deg", 0.0)
            if (
                not _finite(p.x_mil, p.y_mil, p.width_mil, p.height_mil, angle_raw, p.hole_mil)
                or p.width_mil <= 0
                or p.height_mil <= 0
                or p.hole_mil < 0
            ):
                uncertain = True
                continue
            if type(p.layer_id) is not int or p.layer_id <= 0:
                uncertain = True
                continue
            if p.layer_id == 12 or p.hole_mil > 0:
                pad_layers = contacts
            elif p.layer_id in contacts:
                pad_layers = {p.layer_id}
            else:
                continue
            if layer_filter and not (pad_layers & layer_filter):
                continue
            comparable_pairs += 1
            if same_exempt and p.net.strip() and p.net.strip() == v.net.strip():
                continue
            dist = _point_rect_distance(
                v.x_mil, v.y_mil, p.x_mil, p.y_mil, p.width_mil / 2, p.height_mil / 2,
                float(angle_raw or 0.0),
            )
            if not _finite(dist):
                # max(0.0, nan) 在 Python 中会返回 0.0，若直接继续会把几何未知
                # 误报成 0 mm 间距违规；必须显式降级为不确定。
                uncertain = True
                continue
            near_pairs += 1
            gap = max(0.0, dist - r_via)
            min_gap = min(min_gap, gap)
            if gap + 1e-6 < min_mil:
                violations.append(
                    Violation(
                        designator=p.designator,
                        pin=p.pin,
                        net=v.net or p.net,
                        expected=f"过孔与焊盘间距 >= {a.params['min_clearance_mm']:g} mm",
                        actual=f"{mil_to_mm(gap):.4f} mm",
                        detail=f"过孔（{v.net or '无网络'}，record={v.record_id or '?'}）到焊盘 {p.designator}.{p.pin}",
                        pcb_x_mm=f"{mil_to_mm(p.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(p.y_mil):.4f}",
                    )
                )

    evidence = f"过孔-焊盘间距检查：核对 {len(vias)} 个过孔 × {len(pads)} 个焊盘，近邻精确计算 {near_pairs} 对"
    if near_pairs:
        evidence += f"，最小间距 {mil_to_mm(min_gap):.4f} mm"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处不足")
    if uncertain:
        return _unverifiable(a, evidence + "；存在几何/层信息未知的过孔或焊盘，未能全部核对")
    if comparable_pairs == 0:
        return _unverifiable(a, evidence + "；没有可比较的同层过孔-焊盘对，无法核对间距")
    if layer_filter and near_pairs == 0:
        return _unverifiable(a, evidence + f"；层过滤 {sorted(layer_filter)} 后没有可核对的过孔-焊盘对")
    return _ok(a, evidence)


@evaluator("pcb_hole_to_hole_clearance")
def eval_pcb_hole_to_hole_clearance(a: Assertion, ctx: Context) -> Result:
    """钻孔边缘到钻孔边缘的最小孔距（含过孔与通孔焊盘）。"""
    err = coverage_intent_error("pcb_hole_to_hole_clearance", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_mil = float(a.params["min_clearance_mm"]) / MIL_TO_MM
    if not math.isfinite(min_mil) or min_mil < 0:
        return _error(a, "min_clearance_mm 换算为 mil 后超出可计算范围")
    include_vias = bool(a.params.get("include_vias", True))
    include_pads = bool(a.params.get("include_pads", True))
    same_des_exempt = bool(a.params.get("same_designator_exempt", False))
    designs = {d.strip() for d in a.params.get("designators", [])} or None
    excl = {d.strip() for d in a.params.get("exclude_designators", [])}

    holes: list[dict] = []
    uncertain = False
    if include_vias:
        for idx, v in enumerate(board.vias):
            if not _finite(v.x_mil, v.y_mil, v.hole_mil):
                uncertain = True
                continue
            if v.hole_mil <= 0:
                uncertain = True
                continue
            holes.append({
                "kind": "via", "x": v.x_mil, "y": v.y_mil, "d": v.hole_mil,
                "id": f"via#{v.record_id or idx}({v.net or '无网络'})",
                "designator": f"via#{v.record_id or idx}", "pin": "",
            })
    if include_pads:
        for p in board.pads:
            if p.designator.strip() in excl:
                continue
            if designs is not None and p.designator.strip() not in designs:
                continue
            if not _finite(p.x_mil, p.y_mil, p.hole_mil) or p.hole_mil < 0:
                uncertain = True
                continue
            if p.hole_mil == 0:
                continue
            holes.append({
                "kind": "pad", "x": p.x_mil, "y": p.y_mil, "d": p.hole_mil,
                "id": f"{p.designator}.{p.pin}", "designator": p.designator, "pin": p.pin,
            })

    if len(holes) < 2:
        return _unverifiable(a, f"PCB 中仅提取到 {len(holes)} 个有效钻孔，无法核对孔间距")

    violations: list[Violation] = []
    min_gap = math.inf
    checked = 0
    for i in range(len(holes)):
        h1 = holes[i]
        for j in range(i + 1, len(holes)):
            h2 = holes[j]
            if same_des_exempt and h1["kind"] == "pad" and h2["kind"] == "pad" and h1["designator"] == h2["designator"]:
                continue
            checked += 1
            dx = h1["x"] - h2["x"]
            dy = h1["y"] - h2["y"]
            if not _finite(dx, dy):
                uncertain = True
                continue
            center_mil = math.hypot(dx, dy)
            if not _finite(center_mil):
                uncertain = True
                continue
            radius_sum = h1["d"] / 2.0 + h2["d"] / 2.0
            if not _finite(radius_sum):
                uncertain = True
                continue
            gap = center_mil - radius_sum
            if not _finite(gap):
                uncertain = True
                continue
            min_gap = min(min_gap, gap)
            if gap + 1e-6 < min_mil:
                violations.append(
                    Violation(
                        designator=h1["designator"] if h1["kind"] == "pad" else "",
                        pin=h1["pin"],
                        expected=f"孔壁间距 >= {a.params['min_clearance_mm']:g} mm",
                        actual=f"{mil_to_mm(gap):.4f} mm",
                        detail=f"{h1['id']} ↔ {h2['id']}（孔径 {mil_to_mm(h1['d']):.3f} / {mil_to_mm(h2['d']):.3f} mm）",
                        pcb_x_mm=f"{mil_to_mm(h1['x']):.4f}",
                        pcb_y_mm=f"{mil_to_mm(h1['y']):.4f}",
                    )
                )

    min_gap_text = f"{mil_to_mm(min_gap):.4f} mm" if _finite(min_gap) else "无法计算（数值溢出）"
    evidence = f"孔到孔间距检查：共 {len(holes)} 个钻孔，最小孔壁间距 {min_gap_text}"
    if checked == 0:
        return _unverifiable(a, evidence + "；没有可比较的孔对（同器件孔已豁免等），无法核对孔间距")
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处不足")
    if uncertain:
        return _unverifiable(a, evidence + "；存在孔径/坐标未知的钻孔，未能全部核对")
    return _ok(a, evidence)


@evaluator("pcb_pad_annular_ring")
def eval_pcb_pad_annular_ring(a: Assertion, ctx: Context) -> Result:
    """通孔焊盘最小孔环宽度（(min(焊盘宽,高) - 钻孔直径) / 2）。"""
    err = coverage_intent_error("pcb_pad_annular_ring", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_ring_mil = float(a.params["min_ring_mm"]) / MIL_TO_MM
    min_hole_mil = float(a.params.get("min_hole_mm", 0.0)) / MIL_TO_MM
    if not math.isfinite(min_ring_mil) or not math.isfinite(min_hole_mil):
        return _error(a, "min_ring_mm 或 min_hole_mm 换算为 mil 后超出可计算范围")
    designs = {d.strip() for d in a.params.get("designators", [])} or None
    excl = {d.strip() for d in a.params.get("exclude_designators", [])}

    pads = [
        p for p in board.pads
        if (designs is None or p.designator.strip() in designs)
        and p.designator.strip() not in excl
        and (
            not _finite(p.hole_mil)
            or p.hole_mil < 0
            or p.hole_mil >= max(min_hole_mil, 1e-9)
        )
    ]
    if not pads:
        return _unverifiable(a, "PCB 中没有匹配条件的带钻孔焊盘")

    violations: list[Violation] = []
    uncertain = False
    slots = 0
    min_ring = math.inf
    for p in pads:
        if p.hole_type.upper() == "SLOT":
            slots += 1
            continue
        if not _finite(p.width_mil, p.height_mil, p.hole_mil) or p.width_mil <= 0 or p.height_mil <= 0 or p.hole_mil < 0:
            uncertain = True
            continue
        ring = (min(p.width_mil, p.height_mil) - p.hole_mil) / 2.0
        min_ring = min(min_ring, ring)
        if ring + 1e-6 < min_ring_mil:
            violations.append(
                Violation(
                    designator=p.designator,
                    pin=p.pin,
                    expected=f"孔环宽度 >= {a.params['min_ring_mm']:g} mm",
                    actual=f"{mil_to_mm(ring):.4f} mm",
                    detail=f"焊盘 {mil_to_mm(p.width_mil):.3f}×{mil_to_mm(p.height_mil):.3f} mm，钻孔 {mil_to_mm(p.hole_mil):.3f} mm",
                    pcb_x_mm=f"{mil_to_mm(p.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(p.y_mil):.4f}",
                )
            )

    if not math.isfinite(min_ring):
        if slots:
            return _unverifiable(a, f"仅提取到 {slots} 个槽孔焊盘，当前数据只记录槽孔宽度、未区分槽长方向，不适用圆孔孔环公式")
        return _unverifiable(a, "带钻孔焊盘几何数据不完整，无法核对孔环")
    evidence = f"核对 {len(pads) - slots} 个通孔焊盘，最小孔环 {mil_to_mm(min_ring):.4f} mm"
    if slots:
        evidence += f"；另有 {slots} 个槽孔焊盘不适用圆孔孔环公式，未纳入"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处不足")
    if uncertain or slots:
        return _unverifiable(a, evidence + ("；存在几何数据不完整的焊盘，未能全部核对" if uncertain else ""))
    return _ok(a, evidence)


@evaluator("pcb_track_width_window")
def eval_pcb_track_width_window(a: Assertion, ctx: Context) -> Result:
    """指定网络（或全板）走线与圆弧线宽必须落在上下限窗口内。"""
    err = coverage_intent_error("pcb_track_width_window", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    low = a.params.get("min_width_mm")
    high = a.params.get("max_width_mm")
    nets = {n.strip() for n in a.params.get("nets", [])} or None
    excl_nets = {n.strip() for n in a.params.get("exclude_nets", [])}
    layer_filter = set(a.params.get("layer_ids", [])) or None

    objects = [("track", t) for t in board.tracks] + [("arc", r) for r in board.arcs]
    if nets is not None:
        objects = [(k, o) for k, o in objects if o.net.strip() in nets]
    if excl_nets:
        objects = [(k, o) for k, o in objects if o.net.strip() not in excl_nets]
    if not objects:
        return _unverifiable(a, "PCB 中没有匹配过滤条件的走线/圆弧")

    violations: list[Violation] = []
    uncertain = False
    widths: list[float] = []
    checked = 0
    for kind, obj in objects:
        if (
            not obj.source_layer_known
            or type(obj.layer_id) is not int
            or obj.layer_id <= 0
        ):
            uncertain = True
            continue
        if layer_filter and obj.layer_id not in layer_filter:
            continue
        if not _finite(obj.width_mil) or obj.width_mil <= 0:
            uncertain = True
            continue
        checked += 1
        w_mm = mil_to_mm(obj.width_mil)
        widths.append(w_mm)
        bad = (low is not None and w_mm + 1e-6 < float(low)) or (
            high is not None and w_mm - 1e-6 > float(high)
        )
        if bad:
            window = f"[{low:g}, {high:g}] mm" if low is not None and high is not None else (
                f">= {low:g} mm" if low is not None else f"<= {high:g} mm"
            )
            violations.append(
                Violation(
                    net=obj.net,
                    expected=f"线宽 {window}",
                    actual=f"{w_mm:.4f} mm",
                    detail=f"{'走线' if kind == 'track' else '圆弧'}层 {obj.layer_id}（record={obj.record_id or '?'}）",
                )
            )

    if checked == 0:
        return _unverifiable(a, "没有线宽数据完整的走线/圆弧可核对")
    window_s = (
        f"[{low:g}, {high:g}] mm" if low is not None and high is not None
        else (f">= {low:g} mm" if low is not None else f"<= {high:g} mm")
    )
    evidence = (
        f"核对 {checked} 条走线/圆弧线宽，范围 {min(widths):.4f}–{max(widths):.4f} mm，"
        f"要求 {window_s}"
    )
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处越界")
    if uncertain:
        return _unverifiable(a, evidence + "；存在层或线宽未知的图元，未能全部核对")
    return _ok(a, evidence)


@evaluator("pcb_net_group_length_match")
def eval_pcb_net_group_length_match(a: Assertion, ctx: Context) -> Result:
    """一组网络的总布线长度（走线 + 圆弧）最大-最小偏差不得超过 max_skew_mm。"""
    err = coverage_intent_error("pcb_net_group_length_match", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    nets = [n.strip() for n in a.params["nets"]]
    max_skew_mm = float(a.params["max_skew_mm"])

    lengths: dict[str, float] = {}
    unknown: list[str] = []
    overflow_notes: list[str] = []
    violations: list[Violation] = []
    for net in nets:
        tracks = [t for t in board.tracks if t.net.strip() == net]
        arcs = [r for r in board.arcs if r.net.strip() == net]
        if not tracks and not arcs:
            violations.append(
                Violation(net=net, expected="网络存在已布铜的走线或圆弧", actual="未提取到走线/圆弧", detail="无法参与等长比较")
            )
            continue
        total_mil = 0.0
        bad = False
        for t in tracks:
            if not t.source_geometry_known or not _finite(t.x1, t.y1, t.x2, t.y2):
                bad = True
                break
            seg_len = t.length_mil
            if not math.isfinite(seg_len) or seg_len < 0:
                bad = True
                break
            new_total = total_mil + seg_len
            if not math.isfinite(new_total):
                overflow_notes.append(f"网络 {net} 走线累计长度溢出")
                bad = True
                break
            total_mil = new_total
        if bad:
            unknown.append(net)
            continue
        for r in arcs:
            length = r.length_mil
            if not math.isfinite(length) or length < 0:
                bad = True
                break
            new_total = total_mil + length
            if not math.isfinite(new_total):
                overflow_notes.append(f"网络 {net} 圆弧累计长度溢出")
                bad = True
                break
            total_mil = new_total
        if bad:
            unknown.append(net)
            continue
        lengths[net] = mil_to_mm(total_mil)

    detail = "；".join(f"{net}={length:.3f}mm" for net, length in lengths.items())
    if len(lengths) >= 2:
        lo_net, lo_val = min(lengths.items(), key=lambda kv: kv[1])
        hi_net, hi_val = max(lengths.items(), key=lambda kv: kv[1])
        span = hi_val - lo_val
        if span > max_skew_mm + 1e-6:
            violations.append(
                Violation(
                    net=f"{lo_net}/{hi_net}",
                    expected=f"组内长度偏差 <= {max_skew_mm:g} mm",
                    actual=f"{span:.3f} mm（{lo_net}={lo_val:.3f}mm，{hi_net}={hi_val:.3f}mm）",
                    detail=detail,
                )
            )
        evidence = f"核对 {len(lengths)} 个网络总长（{detail}），最大偏差 {span:.3f} mm，限值 {max_skew_mm:g} mm"
    else:
        suffix = ("；" + "；".join(overflow_notes[:4])) if overflow_notes else ""
        evidence = f"仅取得 {len(lengths)} 个网络的有效长度（{detail or '无'}），无法比较" + suffix
        if not violations:
            return _unverifiable(a, evidence + ("；部分网络含未知几何圆弧" if unknown and not overflow_notes else ""))

    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 项异常")
    if unknown:
        suffix = ("；" + "；".join(overflow_notes[:4])) if overflow_notes else ""
        return _unverifiable(a, evidence + f"；网络 {unknown} 含几何未知图元，未能完成比较" + suffix)
    return _ok(a, evidence)


@evaluator("pcb_net_via_count_limit")
def eval_pcb_net_via_count_limit(a: Assertion, ctx: Context) -> Result:
    """指定网络在 PCB 上的过孔总数不得超过上限。"""
    err = coverage_intent_error("pcb_net_via_count_limit", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    nets = [n.strip() for n in a.params["nets"]]
    max_vias = int(a.params["max_vias"])
    counts = {net: 0 for net in nets}
    for v in board.vias:
        net = v.net.strip()
        if net in counts:
            counts[net] += 1

    violations: list[Violation] = []
    for net in nets:
        count = counts[net]
        if count > max_vias:
            violations.append(
                Violation(
                    net=net,
                    expected=f"过孔数 <= {max_vias}",
                    actual=f"{count} 个",
                    detail=f"网络 {net} 过孔过多会增加残桩与阻抗不连续风险",
                )
            )
    summary = "，".join(f"{net}={counts[net]}" for net in nets)
    evidence = f"核对 {len(nets)} 个网络的过孔数（{summary}），上限 {max_vias}"
    if violations:
        return _fail(a, violations[:20], evidence)
    present_nets = {str(p.net).strip() for p in board.pads if str(p.net).strip()}
    present_nets.update(str(v.net).strip() for v in board.vias if str(v.net).strip())
    present_nets.update(str(t.net).strip() for t in board.tracks if str(t.net).strip())
    present_nets.update(str(p.net).strip() for p in board.pours if str(p.net).strip())
    missing = [net for net in nets if net not in present_nets]
    if missing:
        return _unverifiable(
            a,
            f"PCB 上找不到网络 {missing} 的焊盘/走线/过孔/铺铜记录，无法核对过孔数",
        )
    return _ok(a, evidence)


@evaluator("pcb_mounting_holes_present")
def eval_pcb_mounting_holes_present(a: Assertion, ctx: Context) -> Result:
    """PCB 应具备满足数量与孔径范围的安装孔（按位号或位号前缀识别）。"""
    err = coverage_intent_error("pcb_mounting_holes_present", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_count = int(a.params["min_count"])
    min_hole_mil = float(a.params.get("min_hole_mm", 2.0)) / MIL_TO_MM
    if not math.isfinite(min_hole_mil) or min_hole_mil < 0:
        return _error(a, "min_hole_mm 换算为 mil 后超出可计算范围")
    if "max_hole_mm" in a.params:
        max_hole_mil = float(a.params["max_hole_mm"]) / MIL_TO_MM
        if not math.isfinite(max_hole_mil) or max_hole_mil < 0:
            return _error(a, "max_hole_mm 换算为 mil 后超出可计算范围")
    else:
        max_hole_mil = math.inf
    max_hole_txt = f"{mil_to_mm(max_hole_mil):g}" if math.isfinite(max_hole_mil) else "∞"
    explicit = a.params.get("designators")
    prefixes = tuple(p.strip().upper() for p in a.params.get("prefixes", ["H", "MH", "MOUNT"]))
    excl = {d.strip() for d in a.params.get("exclude_designators", [])}

    holes: list[tuple[str, str, float]] = []
    violations: list[Violation] = []
    uncertain: list[str] = []
    if explicit:
        for des in [d.strip() for d in explicit]:
            if des in excl:
                continue
            matching = [p for p in board.pads if p.designator.strip() == des]
            if any(not _finite(p.hole_mil) or p.hole_mil < 0 for p in matching):
                uncertain.append(f"安装孔 {des} 存在非有限或为负的钻孔孔径，无法判定")
                continue
            pads = [p for p in matching if p.hole_mil > 0]
            if not pads:
                violations.append(
                    Violation(designator=des, expected="存在带钻孔的安装孔焊盘", actual="未找到钻孔焊盘")
                )
                continue
            qualified = [
                p for p in pads if min_hole_mil - 1e-6 <= p.hole_mil <= max_hole_mil + 1e-6
            ]
            if not qualified:
                actual = ", ".join(f"{mil_to_mm(p.hole_mil):.3f}mm" for p in pads)
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"钻孔直径在 [{mil_to_mm(min_hole_mil):g}, {max_hole_txt}] mm",
                        actual=actual,
                    )
                )
                continue
            p = qualified[0]
            holes.append((des, p.pin, p.hole_mil))
        if violations:
            return _fail(a, violations[:20], "指定安装孔位号核对失败")
        if uncertain:
            return _unverifiable(a, "；".join(uncertain[:6]))
        if not holes:
            return _unverifiable(a, "指定安装孔位号均被排除，无法核对")
        if len(holes) < min_count:
            return _fail(
                a,
                [Violation(expected=f"安装孔 >= {min_count} 个", actual=f"{len(holes)} 个")],
                f"仅找到 {len(holes)} 个合格安装孔",
            )
        detail = "，".join(f"{d}.{pin}({mil_to_mm(h):.2f}mm)" for d, pin, h in holes)
        return _ok(a, f"核对指定安装孔 {len(holes)} 个：{detail}")

    for p in board.pads:
        des = p.designator.strip()
        if des in excl:
            continue
        if not _matches_prefixes(des, prefixes):
            continue
        if not _finite(p.hole_mil):
            uncertain.append(f"安装孔候选 {des}.{p.pin} 钻孔孔径非数值或非有限，无法判定")
            continue
        if p.hole_mil < 0:
            uncertain.append(f"安装孔候选 {des}.{p.pin} 钻孔孔径为负，无法判定")
            continue
        if p.hole_mil == 0:
            continue
        if not (min_hole_mil - 1e-6 <= p.hole_mil <= max_hole_mil + 1e-6):
            continue
        holes.append((des, p.pin, p.hole_mil))

    detail = "，".join(f"{d}.{pin}({mil_to_mm(h):.2f}mm)" for d, pin, h in holes) or "(无)"
    evidence = f"按位号前缀 {list(prefixes)} 与孔径 [{mil_to_mm(min_hole_mil):g}, {max_hole_txt}] mm 识别到 {len(holes)} 个安装孔：{detail}"
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if len(holes) < min_count and not uncertain:
        return _fail(
            a,
            [Violation(expected=f"安装孔 >= {min_count} 个", actual=f"{len(holes)} 个", detail=evidence)],
            evidence,
        )
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_board_outline_valid")
def eval_pcb_board_outline_valid(a: Assertion, ctx: Context) -> Result:
    """板框必须是闭合合法的简单多边形：顶点数、面积、无重合边、无自交。"""
    err = coverage_intent_error("pcb_board_outline_valid", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    try:
        raw: list[tuple[float, float]] = []
        for x, y in board.outline_points:
            if isinstance(x, bool) or isinstance(y, bool):
                return _unverifiable(a, "板框顶点坐标包含布尔值，无法判定")
            raw.append((float(x), float(y)))
    except (TypeError, ValueError, OverflowError):
        return _unverifiable(a, "板框顶点坐标无法解析为数值，无法判定")
    if not raw:
        return _unverifiable(a, "PCB 中未找到板框（OUTLINE 层无图元）")
    if board.outline_has_arc:
        return _unverifiable(a, "板框含圆弧（OUTLINE 弧线），当前仅能按折线近似，无法可靠判定自交/面积")
    if not all(_finite(x, y) for x, y in raw):
        return _unverifiable(a, "板框顶点包含非有限坐标，无法判定")

    pts = list(raw)
    if len(pts) >= 2:
        dx0 = pts[0][0] - pts[-1][0]
        dy0 = pts[0][1] - pts[-1][1]
        if math.isfinite(dx0) and math.isfinite(dy0) and math.hypot(dx0, dy0) <= 1e-6:
            pts.pop()

    # 面积（鞋带公式）。极端大坐标会让乘积/求和溢出为非有限值，
    # 若继续参与 min/max_area 比较会误判面积违规或让后续 round() 崩溃。
    try:
        area2 = math.fsum(
            pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
            for i in range(len(pts))
        )
    except (OverflowError, ValueError):
        return _unverifiable(a, "板框顶点坐标量级过大，面积计算溢出，无法判定")
    area_mm2 = abs(area2) / 2.0 * MIL_TO_MM * MIL_TO_MM
    if not math.isfinite(area_mm2):
        return _unverifiable(a, "板框顶点坐标量级过大，面积计算溢出，无法判定")

    min_vertices = int(a.params.get("min_vertices", 3))
    violations: list[Violation] = []
    if len(pts) < min_vertices:
        violations.append(
            Violation(expected=f"板框顶点数 >= {min_vertices}", actual=f"{len(pts)} 个")
        )

    # 非相邻重合顶点 / 零长度边
    for i in range(len(pts)):
        p, q = pts[i], pts[(i + 1) % len(pts)]
        dx = p[0] - q[0]
        dy = p[1] - q[1]
        if math.isfinite(dx) and math.isfinite(dy) and math.hypot(dx, dy) <= 1e-6:
            violations.append(
                Violation(expected="板框无零长度边", actual=f"边 {i} 两顶点重合", detail=f"顶点 ({mil_to_mm(p[0]):.3f}, {mil_to_mm(p[1]):.3f}) mm")
            )
    n = len(pts)
    if n >= 4:
        seen_pts: dict[tuple[int | float, int | float], int] = {}
        for i, (x, y) in enumerate(pts):
            # 大坐标（如 1e307 mil）下 x*1000 会溢出为 inf，round(inf) 直接抛 OverflowError；
            # 缩放后可表示时按 0.001 mil 量化，超出可表示范围时退回精确浮点值比较。
            sx, sy = x * 1000.0, y * 1000.0
            key = (
                round(sx) if math.isfinite(sx) else x,
                round(sy) if math.isfinite(sy) else y,
            )
            if key in seen_pts and not (i == n - 1 and seen_pts[key] == 0):
                violations.append(
                    Violation(expected="板框无重复顶点", actual=f"顶点 {seen_pts[key]} 与 {i} 重合", detail=f"({mil_to_mm(x):.3f}, {mil_to_mm(y):.3f}) mm")
                )
            else:
                seen_pts[key] = i

    min_area = a.params.get("min_area_mm2")
    max_area = a.params.get("max_area_mm2")
    if area_mm2 <= 1e-6:
        violations.append(Violation(expected="板框面积 > 0", actual=f"{area_mm2:.4f} mm²"))
    if min_area is not None and area_mm2 + 1e-6 < float(min_area):
        violations.append(Violation(expected=f"板框面积 >= {min_area:g} mm²", actual=f"{area_mm2:.3f} mm²"))
    if max_area is not None and area_mm2 - 1e-6 > float(max_area):
        violations.append(Violation(expected=f"板框面积 <= {max_area:g} mm²", actual=f"{area_mm2:.3f} mm²"))

    # 非相邻边相交（自交）。大坐标直接做叉积会溢出为 inf/NaN，令相交判定
    # 静默为 False（自交板框被误判 PASS）或误报相交；先把四点按最大坐标
    # 归一化到 [-1, 1] 再做方向值比较，接触/共线判定使用相对容差。
    if n >= 4:
        def seg_hit(p1, p2, p3, p4):
            coords = (p1[0], p1[1], p2[0], p2[1], p3[0], p3[1], p4[0], p4[1])
            scale = max(abs(v) for v in coords)
            if scale == 0:
                return True
            ax, ay, bx, by, cx, cy, dx, dy = (v / scale for v in coords)
            eps = 1e-12

            def orient(px, py, qx, qy, rx, ry):
                return (qx - px) * (ry - py) - (qy - py) * (rx - px)

            def on_seg(px, py, qx, qy, rx, ry):
                return (
                    min(px, qx) - eps <= rx <= max(px, qx) + eps
                    and min(py, qy) - eps <= ry <= max(py, qy) + eps
                    and abs(orient(px, py, qx, qy, rx, ry)) <= eps
                )

            o1 = orient(ax, ay, bx, by, cx, cy)
            o2 = orient(ax, ay, bx, by, dx, dy)
            o3 = orient(cx, cy, dx, dy, ax, ay)
            o4 = orient(cx, cy, dx, dy, bx, by)
            if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
                (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
            ):
                return True
            return (
                on_seg(ax, ay, bx, by, cx, cy)
                or on_seg(ax, ay, bx, by, dx, dy)
                or on_seg(cx, cy, dx, dy, ax, ay)
                or on_seg(cx, cy, dx, dy, bx, by)
            )

        crossings: list[tuple[int, int]] = []
        for i in range(n):
            p1, p2 = pts[i], pts[(i + 1) % n]
            for j in range(i + 1, n):
                if j == i or (j + 1) % n == i or j == (i + 1) % n:
                    continue
                p3, p4 = pts[j], pts[(j + 1) % n]
                if seg_hit(p1, p2, p3, p4):
                    crossings.append((i, j))
        for i, j in crossings[:5]:
            violations.append(
                Violation(
                    expected="板框边互不相交（简单多边形）",
                    actual=f"边 {i} 与边 {j} 相交",
                    detail=f"边 {i}: {pts[i]}→{pts[(i + 1) % n]}（mil）",
                )
            )

    evidence = f"板框检查：{n} 个顶点，面积 {area_mm2:.3f} mm²，自交/退化检查{'通过' if not violations else f'发现 {len(violations)} 项异常'}"
    if violations:
        return _fail(a, violations[:20], evidence)
    return _ok(a, evidence)


@evaluator("pcb_copper_net_sync")
def eval_pcb_copper_net_sync(a: Assertion, ctx: Context) -> Result:
    """PCB 铜图元（走线/圆弧/过孔/铺铜）的网络名必须存在于网表中。"""
    err = coverage_intent_error("pcb_copper_net_sync", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    nl = ctx.netlist
    net_names = set(nl.net_members().keys())
    if not net_names:
        return _unverifiable(a, "网表为空，无法核对 PCB 铜图元网络名")

    ignore = {n.strip() for n in a.params.get("ignore_nets", [])}
    entries: list[tuple[str, str, str]] = []
    for t in board.tracks:
        entries.append(("走线", t.net.strip(), t.record_id or f"L{t.layer_id}"))
    for r in board.arcs:
        entries.append(("圆弧", r.net.strip(), r.record_id or f"L{r.layer_id}"))
    for v in board.vias:
        entries.append(("过孔", v.net.strip(), v.record_id or ""))
    for p in board.pours:
        entries.append(("铺铜", str(p.net or "").strip(), p.name or p.record_id or ""))

    copper_nets = {net for _, net, _ in entries if net and net not in ignore}
    if not copper_nets:
        return _unverifiable(a, "PCB 中没有带网络名的铜图元可核对")

    unknown: dict[str, list[str]] = {}
    for kind, net, ident in entries:
        if not net or net in ignore or net in net_names:
            continue
        unknown.setdefault(net, []).append(f"{kind}({ident or '?'})")

    violations = [
        Violation(
            net=net,
            expected="网络名存在于网表",
            actual="网表中不存在该网络",
            detail="、".join(items[:5]) + (f" 等共 {len(items)} 处" if len(items) > 5 else ""),
        )
        for net, items in sorted(unknown.items())
    ]
    counts = {
        "走线": sum(1 for k, n, _ in entries if k == "走线" and n and n not in ignore),
        "圆弧": sum(1 for k, n, _ in entries if k == "圆弧" and n and n not in ignore),
        "过孔": sum(1 for k, n, _ in entries if k == "过孔" and n and n not in ignore),
        "铺铜": sum(1 for k, n, _ in entries if k == "铺铜" and n and n not in ignore),
    }
    evidence = (
        f"核对 PCB 铜图元网络 {len(copper_nets)} 个（走线 {counts['走线']}、圆弧 {counts['圆弧']}、"
        f"过孔 {counts['过孔']}、铺铜 {counts['铺铜']}），忽略 {len(ignore)} 个网络"
    )
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(unknown)} 个网络不在网表中")
    return _ok(a, evidence + "，全部存在于网表")


# ==========================================================================
# 136–140：生产 / 装配 / 丝印补齐
# ==========================================================================


@evaluator("cpl_excludes_dnp")
def eval_cpl_excludes_dnp(a: Assertion, ctx: Context) -> Result:
    """BOM 标记为 DNP / 不贴的位号不得出现在贴片坐标（CPL）中。"""
    err = coverage_intent_error("cpl_excludes_dnp", a.params)
    if err:
        return _error(a, err)

    cpl = ctx.cpl()
    if not cpl:
        return _unverifiable(a, ctx.cpl_error or "导出目录缺少贴片坐标（CPL）文件或 CPL 为空")

    explicit = a.params.get("dnp_designators")
    if explicit is not None:
        dnp_set = {d.strip() for d in explicit}
        source = "断言显式指定 dnp_designators"
    else:
        rows = ctx.bom()
        if not rows:
            return _unverifiable(a, ctx.bom_error or "未指定 dnp_designators 且导出目录缺少 BOM，无法识别 DNP 位号")
        dnp_set = set()
        for row in rows:
            if _is_dnp_row(row):
                dnp_set.update(_split_designators(row.designator))
        source = "BOM DNP 标记"

    cpl_des: list[tuple[str, str]] = []
    violations: list[Violation] = []
    structure_violations: list[Violation] = []
    for idx, row in enumerate(cpl, 1):
        parts = _split_designators(row.designator)
        if not parts:
            structure_violations.append(
                Violation(
                    expected="CPL 每行含有效位号",
                    actual="位号为空",
                    detail=f"CPL 第 {idx} 行",
                )
            )
            continue
        for des in parts:
            cpl_des.append((des, f"CPL 第 {idx} 行"))
    if not cpl_des and not structure_violations:
        return _unverifiable(a, "CPL 文件没有有效位号可核对")

    for des, loc in cpl_des:
        if des in dnp_set:
            violations.append(
                Violation(
                    designator=des,
                    expected="DNP 位号不出现在贴片坐标中",
                    actual=f"{loc} 存在该位号",
                    detail="DNP 位号被贴片会多贴料，需从 CPL 剔除或从 BOM 移除 DNP 标记",
                )
            )

    evidence = f"依据{source}得到 DNP 位号 {len(dnp_set)} 个：{', '.join(sorted(dnp_set)) or '(无)'}；核对 CPL {len(cpl_des)} 个位号"
    if violations or structure_violations:
        problems: list[str] = []
        if violations:
            problems.append(f"{len(violations)} 个 DNP 位号出现在 CPL")
        if structure_violations:
            problems.append(f"{len(structure_violations)} 行位号为空")
        return _fail(
            a,
            [*structure_violations, *violations][:20],
            evidence + "，发现" + "，".join(problems),
        )
    return _ok(a, evidence + "，未出现 DNP 位号")


@evaluator("cpl_designator_unique")
def eval_cpl_designator_unique(a: Assertion, ctx: Context) -> Result:
    """贴片坐标（CPL）的位号必须非空且唯一。"""
    err = coverage_intent_error("cpl_designator_unique", a.params)
    if err:
        return _error(a, err)
    cpl = ctx.cpl()
    if not cpl:
        return _unverifiable(a, ctx.cpl_error or "导出目录缺少贴片坐标（CPL）文件或 CPL 为空")

    counts: dict[str, int] = {}
    rows_with_parts = 0
    violations: list[Violation] = []
    for idx, row in enumerate(cpl, 1):
        parts = _split_designators(row.designator)
        if not parts:
            violations.append(
                Violation(expected="CPL 每行含有效位号", actual="位号为空", detail=f"第 {idx} 行")
            )
            continue
        rows_with_parts += 1
        for des in parts:
            counts[des] = counts.get(des, 0) + 1

    if rows_with_parts == 0 and not violations:
        return _unverifiable(a, "CPL 文件没有有效位号可核对")

    for des, count in counts.items():
        if count > 1:
            violations.append(
                Violation(
                    designator=des,
                    expected="CPL 位号唯一",
                    actual=f"出现 {count} 次",
                    detail="重复贴片坐标会导致同一位置重复贴件或贴片机报错",
                )
            )

    evidence = f"CPL 共 {len(cpl)} 行 / {len(counts)} 个唯一位号，核对空位号与重复位号"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 处异常")
    return _ok(a, evidence + "，均为有效且唯一位号")


@evaluator("gerber_members_nonempty")
def eval_gerber_members_nonempty(a: Assertion, ctx: Context) -> Result:
    """Gerber ZIP 内的生产图层条目必须非空（达到 min_bytes）且包含必需图层扩展名。"""
    err = coverage_intent_error("gerber_members_nonempty", a.params)
    if err:
        return _error(a, err)

    file = a.params.get("file")
    if file:
        path = _resolve_export_path(ctx, file.strip())
        if path is None:
            return _error(a, f"params.file 必须位于导出目录内：{file}")
        if not os.path.isfile(path):
            return _unverifiable(a, f"导出文件不存在或不是普通文件：{file}")
    else:
        hits = sorted(glob.glob(os.path.join(ctx.export_dir, "*-gerber.zip")))
        safe_hits: list[str] = []
        for hit in hits:
            resolved = _resolve_export_path(ctx, os.path.basename(hit))
            if resolved is not None and os.path.isfile(resolved):
                safe_hits.append(resolved)
        if not safe_hits:
            return _unverifiable(
                a,
                "导出目录未找到可读取的 *-gerber.zip 普通文件（同名目录或指向目录外的链接已跳过）",
            )
        path = safe_hits[0]

    min_bytes = int(a.params.get("min_bytes", 32))
    exts = [e.strip().lower() for e in a.params.get("extensions", [
        ".gbr", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gtp", ".gbp",
        ".gko", ".gml", ".gm1", ".drl", ".xln",
    ])]
    required = [e.strip().lower() for e in a.params.get("required_extensions", [])]
    match_exts = exts + [e for e in required if e not in exts]

    try:
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        OSError,
        EOFError,
        RuntimeError,
        NotImplementedError,
        ValueError,
    ) as exc:
        return _fail(
            a,
            [Violation(
                expected="可读取的 Gerber ZIP",
                actual=f"{type(exc).__name__}: {exc}",
                detail=os.path.basename(path),
            )],
            f"Gerber 压缩包 {os.path.basename(path)} 无法读取",
        )

    seen_names: set[str] = set()
    for info in infos:
        reason = ""
        if info.file_size < 0:
            reason = f"条目大小异常（负值）: {info.filename!r} = {info.file_size}"
        elif info.flag_bits & 0x1:
            reason = f"ZIP 条目已加密: {info.filename!r}"
        elif "\x00" in info.filename:
            reason = f"ZIP 条目名含 NUL 字节: {info.filename!r}"
        elif info.filename in seen_names:
            reason = f"ZIP 存在重复条目名: {info.filename!r}"
        if reason:
            return _fail(
                a,
                [Violation(
                    expected="无重复、未加密且条目名合法的 Gerber ZIP",
                    actual=reason,
                    detail=os.path.basename(path),
                )],
                f"Gerber 压缩包 {os.path.basename(path)} 结构异常（{reason}）",
            )
        seen_names.add(info.filename)

    checked = [
        i for i in infos
        if any(i.filename.lower().endswith(ext) for ext in match_exts)
    ]
    if not checked:
        return _unverifiable(
            a,
            f"{os.path.basename(path)} 内没有匹配 {exts} 的 Gerber/钻孔条目（共 {len(infos)} 个文件）",
        )

    violations: list[Violation] = []
    for info in checked:
        if info.file_size < min_bytes:
            violations.append(
                Violation(
                    expected=f"条目大小 >= {min_bytes} 字节",
                    actual=f"{info.filename} = {info.file_size} 字节",
                    detail="空或截断的 Gerber/钻孔条目会导致制板缺层",
                )
            )
    for ext in required:
        if not any(i.filename.lower().endswith(ext) for i in infos):
            violations.append(
                Violation(expected=f"ZIP 包含 {ext} 图层", actual="缺失该扩展名条目")
            )

    min_size = min(i.file_size for i in checked)
    evidence = (
        f"{os.path.basename(path)} 共 {len(infos)} 个文件条目，其中 {len(checked)} 个 Gerber/钻孔条目，"
        f"最小值 {min_size} 字节（阈值 {min_bytes}）"
    )
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 项异常")
    return _ok(a, evidence + "，全部非空")


@evaluator("bom_supplier_part_present")
def eval_bom_supplier_part_present(a: Assertion, ctx: Context) -> Result:
    """非 DNP 的 BOM 物料行必须给出有效的立创编号（Supplier Part）。"""
    err = coverage_intent_error("bom_supplier_part_present", a.params)
    if err:
        return _error(a, err)
    rows = ctx.bom()
    if not rows:
        return _unverifiable(a, ctx.bom_error or "导出目录缺少 BOM 文件或 BOM 为空")

    exclude = {d.strip() for d in a.params.get("exclude", [])}
    checked = 0
    violations: list[Violation] = []
    for idx, row in enumerate(rows, 1):
        parts = _split_designators(row.designator)
        if not parts:
            checked += 1
            violations.append(
                Violation(
                    designator="",
                    expected="BOM 每行含有效位号与立创编号",
                    actual="位号为空",
                    detail=f"BOM 第 {idx} 行位号为空（无论是否标记 DNP），无法核对 Supplier Part",
                )
            )
            continue
        if _is_dnp_row(row):
            continue
        sp = str(row.supplier_part or "").strip()
        for des in parts:
            if des in exclude:
                continue
            checked += 1
            if _is_placeholder(sp):
                violations.append(
                    Violation(
                        designator=des,
                        expected="非 DNP 物料须有立创编号（Supplier Part）",
                        actual=sp or "(空)",
                        detail=f"BOM 第 {idx} 行缺少立创编号，无法直接下单/贴片",
                    )
                )

    if checked == 0:
        return _unverifiable(a, "没有可检查的非 DNP BOM 行（全部被豁免或标记 DNP）")
    evidence = f"核对 {checked} 个非 DNP 位号的 Supplier Part"
    if violations:
        return _fail(a, violations[:20], evidence + f"，发现 {len(violations)} 个缺失")
    return _ok(a, evidence + "，均有有效立创编号")


@evaluator("pcb_silkscreen_over_via")
def eval_pcb_silkscreen_over_via(a: Assertion, ctx: Context) -> Result:
    """同面丝印图元不得压覆外层过孔焊盘/铜环。"""
    err = coverage_intent_error("pcb_silkscreen_over_via", a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    margin_mil = float(a.params.get("margin_mm", 0.0)) / MIL_TO_MM
    if not math.isfinite(margin_mil) or margin_mil < 0:
        return _error(a, "margin_mm 换算为 mil 后超出可计算范围")
    marks = list(getattr(board, "silk_marks", []) or [])
    if not marks:
        return _unverifiable(a, "PCB 文件中未解析到丝印图元（TOP/BOTTOM SILK），无法判定丝印压过孔")
    if not board.vias:
        return _unverifiable(a, "PCB 文件中未解析到过孔，无法判定丝印压过孔")

    via_layers = load_via_layers(board)
    vias_by_side: dict[int, list] = {1: [], 2: []}
    uncertain = False
    for v in board.vias:
        if not _finite(v.x_mil, v.y_mil, v.diameter_mil) or v.diameter_mil <= 0:
            uncertain = True
            continue
        contacts = via_layers.contact_layers(v)
        if contacts is None:
            uncertain = True
            continue
        if 1 in contacts:
            vias_by_side[1].append(v)
        if 2 in contacts:
            vias_by_side[2].append(v)

    if not vias_by_side[1] and not vias_by_side[2]:
        if uncertain:
            return _unverifiable(a, "过孔层信息不完整，无法确定哪些过孔接触外层铜")
        return _ok(a, f"PCB 共 {len(board.vias)} 个过孔，均不接触顶层/底层，无丝印压过孔风险")

    silk_to_copper = {3: 1, 4: 2}
    violations: list[Violation] = []
    seen: set[tuple[str, str]] = set()
    for mk in marks:
        side = silk_to_copper.get(mk.layer_id)
        if side is None:
            continue
        # 计入实际丝印线宽半径（width_mil=None 为手工构造夹具未指定线宽，按中心线兼容；
        # 真实文件解析缺宽记 NaN，走下方非有限分支判 UNVERIFIABLE）。
        raw_sw = getattr(mk, "width_mil", None)
        if raw_sw is None:
            half_silk_mil = 0.0
        elif not _finite(raw_sw) or raw_sw < 0:
            uncertain = True
            continue
        else:
            half_silk_mil = float(raw_sw) / 2.0
        sample_pts = list(mk.points) if mk.points else [(mk.x_mil, mk.y_mil)]
        if not all(
            isinstance(pt, (tuple, list)) and len(pt) == 2 and _finite(pt[0], pt[1])
            for pt in sample_pts
        ):
            uncertain = True
            continue
        for v in vias_by_side[side]:
            r = v.diameter_mil / 2.0 + margin_mil + half_silk_mil
            if not math.isfinite(r):
                uncertain = True
                continue
            hit = False
            distance_overflow = False
            for px, py in sample_pts:
                dx = px - v.x_mil
                dy = py - v.y_mil
                if not (math.isfinite(dx) and math.isfinite(dy)):
                    distance_overflow = True
                    continue
                d = math.hypot(dx, dy)
                if not math.isfinite(d):
                    distance_overflow = True
                    continue
                if d <= r:
                    hit = True
                    break
            if not hit and len(sample_pts) >= 2:
                for i in range(len(sample_pts) - 1):
                    d = point_to_segment(
                        v.x_mil, v.y_mil,
                        sample_pts[i][0], sample_pts[i][1],
                        sample_pts[i + 1][0], sample_pts[i + 1][1],
                    )
                    if not math.isfinite(d):
                        distance_overflow = True
                        continue
                    if d <= r:
                        hit = True
                        break
            if not hit and distance_overflow:
                uncertain = True
                continue
            if hit:
                key = (v.record_id or f"{v.x_mil:.1f},{v.y_mil:.1f}", mk.record_id or mk.text or mk.kind)
                if key in seen:
                    continue
                seen.add(key)
                violations.append(
                    Violation(
                        net=v.net,
                        expected=f"同面丝印（含线宽半径）不得压覆过孔（退让 >= {a.params.get('margin_mm', 0.0):g} mm）",
                        actual=(
                            f"丝印 {mk.text or mk.kind}({mk.record_id or '?'})（线宽 "
                            f"{mil_to_mm(2 * half_silk_mil):.4f} mm）侵入过孔（{v.net or '无网络'}）铜环区"
                        ),
                        detail="丝印油墨上过孔焊盘/入孔易导致焊接不良或阻焊开窗不一致",
                        pcb_x_mm=f"{mil_to_mm(v.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(v.y_mil):.4f}",
                    )
                )

    evidence = (
        f"丝印压过孔检查：核对 {len(marks)} 条丝印图元与顶层 {len(vias_by_side[1])} / "
        f"底层 {len(vias_by_side[2])} 个外层过孔，发现 {len(violations)} 处压覆"
    )
    if violations:
        return _fail(a, violations[:20], evidence)
    if uncertain:
        return _unverifiable(a, evidence + "；存在层/几何信息不完整的过孔或丝印图元，未能全部核对")
    return _ok(a, evidence)