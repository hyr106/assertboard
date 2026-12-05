"""断言求值器。

每个求值器只做一件事：依据工程真实数据判定一类断言。
取证来源限定为：网表、器件属性、封装几何、焊盘坐标、DRC、生产文件。

设计约束（来自练习实测）：
- 引脚必须按 pin number 索引，不能按 pin name（同名多引脚会覆盖）
- 不可判定项必须返回 UNVERIFIABLE，不能伪装成 PASS
"""

from __future__ import annotations

import os
from typing import Any, Callable

from .assertion import Assertion, Result, Verdict, Violation
from .evidence import Netlist, check_file_magic, inspect_gerber, load_bom, load_cpl, load_netlist

# 求值器注册表：kind -> 函数
_EVALUATORS: dict[str, Callable[[Assertion, "Context"], Result]] = {}


def evaluator(kind: str):
    """注册求值器的装饰器。"""

    def deco(fn):
        _EVALUATORS[kind] = fn
        return fn

    return deco


def available_kinds() -> list[str]:
    return sorted(_EVALUATORS.keys())


class Context:
    """取证上下文：一次验收中加载的全部工程数据。"""

    def __init__(self, case_dir: str, netlist_path: str, export_dir: str):
        self.case_dir = case_dir
        self.export_dir = export_dir
        self.netlist: Netlist = load_netlist(netlist_path)
        self._bom: list | None = None
        self._cpl: list | None = None

    def _find_export(self, pattern: str) -> str:
        """按文件名模式在导出目录中定位文件。

        不能硬编码具体文件名——每个工程导出的 BOM/坐标文件都带工程名前缀
        （如 breath-led-bom.xlsx）。硬编码会让案例 2/3/4 全部失效。
        """
        import glob

        hits = sorted(glob.glob(os.path.join(self.export_dir, pattern)))
        return hits[0] if hits else ""

    def bom(self):
        if self._bom is None:
            path = self._find_export("*-bom.xlsx")
            self._bom = load_bom(path) if path else []
        return self._bom

    def cpl(self):
        if self._cpl is None:
            path = self._find_export("*-cpl.xlsx")
            self._cpl = load_cpl(path) if path else []
        return self._cpl

    def export_path(self, name: str) -> str:
        return os.path.join(self.export_dir, name)


def _ok(a: Assertion, evidence: str, note: str = "") -> Result:
    return Result(a.id, a.kind, a.description, Verdict.PASS, evidence=evidence, note=note)


def _fail(a: Assertion, violations: list[Violation], evidence: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.FAIL, violations=violations, evidence=evidence)


def _unverifiable(a: Assertion, reason: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.UNVERIFIABLE, note=reason)


def _error(a: Assertion, msg: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.ERROR, note=msg)


# --------------------------------------------------------------------------
# 网表类断言
# --------------------------------------------------------------------------


@evaluator("net_connectivity")
def eval_net_connectivity(a: Assertion, ctx: Context) -> Result:
    """指定引脚必须属于指定网络。

    params:
      connections: [{"designator": "U1", "pin": "4", "net": "VCC"}, ...]
    """
    conns = a.params.get("connections") or []
    if not conns:
        return _error(a, "params.connections 为空")

    violations: list[Violation] = []
    checked = 0
    for c in conns:
        des = str(c.get("designator", ""))
        pin = str(c.get("pin", ""))
        want = str(c.get("net", ""))

        comp = ctx.netlist.by_designator(des)
        if comp is None:
            violations.append(Violation(designator=des, expected=want, actual="(器件不存在)", detail="网表中找不到该位号"))
            continue

        p = comp.pin(pin)
        if p is None:
            avail = ",".join(sorted(comp.pins.keys()))
            violations.append(Violation(designator=des, pin=pin, expected=want, actual="(引脚不存在)", detail=f"可用引脚: {avail}"))
            continue

        checked += 1
        if p.net != want:
            violations.append(Violation(designator=des, pin=pin, net=p.net, expected=want, actual=p.net or "(悬空)"))

    ev = f"sch_Netlist.getNetlist('JLCEDA')，核对 {checked}/{len(conns)} 个引脚"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("pin_floating")
def eval_pin_floating(a: Assertion, ctx: Context) -> Result:
    """悬空引脚集合必须等于预期集合。

    params:
      expected: [{"designator": "J1", "pin": "A6"}, ...]
      allow_extra: false  是否允许未列出的悬空引脚
    """
    expected = {(str(e.get("designator", "")), str(e.get("pin", ""))) for e in (a.params.get("expected") or [])}
    allow_extra = bool(a.params.get("allow_extra", False))

    actual = {(d, p) for d, p, _ in ctx.netlist.floating_pins()}
    violations: list[Violation] = []

    for d, p in sorted(expected - actual):
        violations.append(Violation(designator=d, pin=p, expected="悬空", actual="已接入网络", detail="预期悬空但实际已连接"))

    if not allow_extra:
        for d, p in sorted(actual - expected):
            comp = ctx.netlist.by_designator(d)
            pname = comp.pin(p).name if comp and comp.pin(p) else ""
            violations.append(Violation(designator=d, pin=p, expected="已接入网络", actual="悬空", detail=f"未在预期清单中（引脚名 {pname!r}）"))

    ev = f"sch_Netlist pinInfoMap[pin].net 为空，实际悬空 {len(actual)} 个"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("same_name_pins")
def eval_same_name_pins(a: Assertion, ctx: Context) -> Result:
    """同名多引脚必须全部接入网络。

    这是 AI 画板的高频缺陷：Type-C 有两个 VBUS 和两个 GND，
    按 pinName 索引会互相覆盖，导致其中一个悬空、板子不工作。

    params:
      designator: "J1"
      pins: ["A4B9", "B4A9"]
      net: "VBUS"
    """
    des = str(a.params.get("designator", ""))
    pins = [str(p) for p in (a.params.get("pins") or [])]
    want_net = str(a.params.get("net", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")
    if not pins:
        return _error(a, "params.pins 为空")

    violations: list[Violation] = []
    for pnum in pins:
        p = comp.pin(pnum)
        if p is None:
            avail = ",".join(sorted(comp.pins.keys()))
            violations.append(Violation(designator=des, pin=pnum, expected=want_net, actual="(引脚不存在)", detail=f"可用引脚: {avail}"))
            continue
        if p.net != want_net:
            violations.append(Violation(designator=des, pin=pnum, net=p.net, expected=want_net, actual=p.net or "(悬空)", detail="同名多引脚漏接"))

    ev = f"按 pinNumber 索引核对 {len(pins)} 个同名引脚"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("net_exists")
def eval_net_exists(a: Assertion, ctx: Context) -> Result:
    """指定网络必须存在，且成员数符合预期。

    params:
      net: "GND"
      min_members: 1  (可选)
      members: ["U1.4", ...]  (可选，精确成员)
    """
    net = str(a.params.get("net", ""))
    members = ctx.netlist.net_members().get(net)

    if members is None:
        return _fail(a, [Violation(net=net, expected="存在", actual="不存在")], "sch_Netlist 网络清单")

    violations: list[Violation] = []
    min_m = a.params.get("min_members")
    if min_m is not None and len(members) < int(min_m):
        violations.append(Violation(net=net, expected=f">={min_m} 个成员", actual=f"{len(members)} 个"))

    want_members = a.params.get("members")
    if want_members:
        actual_set = {f"{d}.{p}" for d, p in members}
        for w in want_members:
            if str(w) not in actual_set:
                violations.append(Violation(net=net, expected=f"{w} ∈ {net}", actual="不在该网络"))

    ev = f"{net} 实际成员 {len(members)} 个"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


# --------------------------------------------------------------------------
# 器件属性类断言
# --------------------------------------------------------------------------


@evaluator("component_value")
def eval_component_value(a: Assertion, ctx: Context) -> Result:
    """器件值必须等于设计意图。

    这是案例 1 的核心实证：R5 意图 220Ω，实际 100Ω。
    ERC/DRC 查不出这类缺陷 —— 编号正确，但值与设计意图不符。

    params:
      designator: "R5"
      value: "220Ω"
    """
    des = str(a.params.get("designator", ""))
    want = str(a.params.get("value", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if comp.value != want:
        v = Violation(
            designator=des,
            expected=want,
            actual=comp.value,
            detail=f"立创编号 {comp.supplier_part} / 型号 {comp.device_name}",
        )
        return _fail(a, [v], f"lib_Device otherProperty['Value'] = {comp.value!r}")

    return _ok(a, f"Value = {comp.value!r}，立创编号 {comp.supplier_part}")


@evaluator("component_footprint")
def eval_component_footprint(a: Assertion, ctx: Context) -> Result:
    """器件封装必须等于设计意图。

    案例 1 实证：R6/R7 意图 0603，实际 0402。
    0402 焊盘跨距 34mil 而非 60mil，直接导致布局尺寸估算出错。

    params:
      designator: "R6"
      footprint: "0603"
    """
    des = str(a.params.get("designator", ""))
    want = str(a.params.get("footprint", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if comp.supplier_footprint != want:
        v = Violation(
            designator=des,
            expected=want,
            actual=comp.supplier_footprint,
            detail=f"立创编号 {comp.supplier_part} / 型号 {comp.device_name}",
        )
        return _fail(a, [v], f"otherProperty['Supplier Footprint'] = {comp.supplier_footprint!r}")

    return _ok(a, f"Supplier Footprint = {comp.supplier_footprint!r}")


@evaluator("component_lcsc")
def eval_component_lcsc(a: Assertion, ctx: Context) -> Result:
    """器件必须有立创编号，且符合预期。

    params:
      designator: "U1"
      lcsc: "C90760"  (可选，不填则只校验编号非空)
    """
    des = str(a.params.get("designator", ""))
    want = a.params.get("lcsc")

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if not comp.supplier_part:
        return _fail(a, [Violation(designator=des, expected="立创编号非空", actual="空")], "otherProperty['Supplier Part']")

    if want and comp.supplier_part != str(want):
        return _fail(
            a,
            [Violation(designator=des, expected=str(want), actual=comp.supplier_part, detail=f"型号 {comp.device_name}")],
            f"Supplier Part = {comp.supplier_part!r}",
        )

    return _ok(a, f"Supplier Part = {comp.supplier_part}，型号 {comp.device_name}")


@evaluator("all_components_lcsc")
def eval_all_components_lcsc(a: Assertion, ctx: Context) -> Result:
    """全部器件必须有立创编号。

    赛事与生产要求：每颗料都要有立创编号，否则无法下单。

    params:
      exclude: ["J1"]  (可选，不参与检查的位号)
    """
    exclude = {str(x) for x in (a.params.get("exclude") or [])}

    violations: list[Violation] = []
    checked = 0
    for comp in ctx.netlist.components.values():
        if comp.designator in exclude:
            continue
        checked += 1
        if not comp.supplier_part.strip():
            violations.append(
                Violation(
                    designator=comp.designator,
                    expected="立创编号非空",
                    actual="空",
                    detail=f"型号 {comp.device_name or '(未知)'}",
                )
            )

    ev = f"核对 {checked} 个器件的 otherProperty['Supplier Part']"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("component_count")
def eval_component_count(a: Assertion, ctx: Context) -> Result:
    """器件总数必须符合预期。

    params:
      count: 20
    """
    want = a.params.get("count")
    if want is None:
        return _error(a, "params.count 缺失")
    actual = len(ctx.netlist.components)
    if actual != int(want):
        return _fail(a, [Violation(expected=str(want), actual=str(actual), detail="器件总数不符")], "sch_Netlist components")
    return _ok(a, f"实际 {actual} 个器件")


# --------------------------------------------------------------------------
# 生产文件类断言
# --------------------------------------------------------------------------


@evaluator("production_file")
def eval_production_file(a: Assertion, ctx: Context) -> Result:
    """生产文件必须存在、非空、魔数正确。

    params:
      file: "breath-led-gerber.zip"
      magic: "zip" | "json"
      min_size: 1024  (可选)
      min_entries: 10  (可选，仅 zip)
      require_layers: ["gtl","gbl"]  (可选，仅 zip)
    """
    name = str(a.params.get("file", ""))
    path = ctx.export_path(name)

    if not os.path.exists(path):
        return _fail(a, [Violation(expected=f"{name} 存在", actual="文件不存在")], f"检查 {path}")

    size = os.path.getsize(path)
    want_magic = str(a.params.get("magic", "")).lower()
    violations: list[Violation] = []

    min_size = a.params.get("min_size")
    if min_size is not None and size < int(min_size):
        violations.append(Violation(expected=f">={min_size} 字节", actual=f"{size} 字节", detail=name))

    if want_magic == "zip":
        ok, magic_hex = check_file_magic(path)
        if not ok:
            violations.append(Violation(expected="504b0304 (ZIP)", actual=magic_hex, detail=name))
        else:
            info = inspect_gerber(path)
            min_entries = a.params.get("min_entries")
            if min_entries is not None and info.entry_count < int(min_entries):
                violations.append(Violation(expected=f">={min_entries} 个条目", actual=f"{info.entry_count} 个", detail=name))
            for layer in a.params.get("require_layers") or []:
                if not info.has_layer(str(layer)):
                    violations.append(Violation(expected=f"含 {layer} 层", actual="缺失", detail=name))
    elif want_magic == "json":
        with open(path, "rb") as f:
            head = f.read(1)
        if head != b"{":
            violations.append(Violation(expected="JSON 格式", actual=head.hex(), detail=name))

    ev = f"{name} 大小 {size} 字节"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("bom_netlist_match")
def eval_bom_netlist_match(a: Assertion, ctx: Context) -> Result:
    """BOM 与网表的器件集合必须一致。

    交叉验证类断言：单一数据源可能自洽但错误，
    两个独立来源比对才能发现导入丢失。

    params: 无
    """
    bom = ctx.bom()
    if not bom:
        return _error(a, "BOM 文件不存在或解析为空")

    # BOM 的 Designator 可能是 "C1,C2" 这类合并写法
    bom_des: set[str] = set()
    for row in bom:
        for part in str(row.designator).replace(";", ",").split(","):
            part = part.strip()
            if part:
                bom_des.add(part)

    net_des = set(ctx.netlist.designators())

    violations: list[Violation] = []
    for d in sorted(net_des - bom_des):
        violations.append(Violation(designator=d, expected="在 BOM 中", actual="缺失", detail="网表有但 BOM 无"))
    for d in sorted(bom_des - net_des):
        violations.append(Violation(designator=d, expected="在网表中", actual="缺失", detail="BOM 有但网表无"))

    ev = f"BOM {len(bom_des)} 个位号 vs 网表 {len(net_des)} 个位号"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("cpl_netlist_match")
def eval_cpl_netlist_match(a: Assertion, ctx: Context) -> Result:
    """贴片坐标文件与网表的器件集合必须一致。"""
    cpl = ctx.cpl()
    if not cpl:
        return _error(a, "坐标文件不存在或解析为空")

    cpl_des = {str(r.designator).strip() for r in cpl if str(r.designator).strip()}
    net_des = set(ctx.netlist.designators())

    violations: list[Violation] = []
    for d in sorted(net_des - cpl_des):
        violations.append(Violation(designator=d, expected="在坐标文件中", actual="缺失", detail="网表有但坐标文件无"))
    for d in sorted(cpl_des - net_des):
        violations.append(Violation(designator=d, expected="在网表中", actual="缺失", detail="坐标文件有但网表无"))

    ev = f"坐标文件 {len(cpl_des)} 个位号 vs 网表 {len(net_des)} 个位号"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


# --------------------------------------------------------------------------
# 不可机械判定的断言（诚实标注）
# --------------------------------------------------------------------------


@evaluator("manual_confirm")
def eval_manual_confirm(a: Assertion, ctx: Context) -> Result:
    """需人工确认的断言。

    用于电路功能正确性、时序参数合理性、模拟性能等
    CLI 无法机械判定的项目。返回 UNVERIFIABLE，不伪装成 PASS。

    params:
      reason: 为何不可机械判定
      method: 建议的验证方法
    """
    reason = str(a.params.get("reason", ""))
    method = str(a.params.get("method", ""))
    note = reason
    if method:
        note += f"；建议验证方法：{method}"
    return _unverifiable(a, note or "需人工确认")


# --------------------------------------------------------------------------
# 调度
# --------------------------------------------------------------------------


def evaluate(assertion: Assertion, ctx: Context) -> Result:
    """对单条断言求值。"""
    fn = _EVALUATORS.get(assertion.kind)
    if fn is None:
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note=f"未知的断言类型 {assertion.kind!r}，可用类型: {', '.join(available_kinds())}",
        )
    try:
        return fn(assertion, ctx)
    except Exception as exc:  # 取证失败不能静默成 PASS
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note=f"求值异常: {type(exc).__name__}: {exc}",
        )
