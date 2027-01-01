"""生产数据与网表类断言（PROBE_PRODUCTION 取证）。

为什么单独一个模块
------------------
这些断言判定的是「文件解析拿不到、只能在编辑器里取」的事实：
板尺寸、网络是否全部布线、内层覆铜接的是哪个网络、导出文件是否非空、
BOM 数量与实际器件数是否一致、原理图与 PCB 网表是否同源、
LED 矩阵每颗灯是否真的接进行列网络。

它们全部只读 `ctx.runtime()` 拿到的**运行时证据**，不读仓库里的网表文件，
因此可以用于「工程不随仓库分发」的外部工程案例。

判定纪律（与既有运行时断言一致）
--------------------------------
- 证据缺失一律 UNVERIFIABLE，**绝不当作通过**；
- 接口报错（如 checkDetailed 抛错、导出返回 undefined）一律 UNVERIFIABLE 并写明原因；
- 违反项必须给到可定位的信息（位号 / 引脚 / 网络 / 图层 / 文件名）。
"""

from __future__ import annotations

import re

from .assertion import Assertion, Result, Verdict, Violation
from .intent_params import production_intent_error
from .evaluators import (
    Context,
    _error,
    _fail,
    _finite_nums,
    _norm_attr,
    _ok,
    _pcb_records,
    _reselection_evidence_text,
    _runtime_or_unverifiable,
    _to_int,
    _uncompared_field_message,
    _unverifiable,
    evaluator,
)

MIL_TO_MM = 0.0254

_BOARD_SIZE_RE = re.compile(
    r"板子尺寸[:：]\s*(\d+(?:\.\d+)?)\s*mil\s*[xX×]\s*(\d+(?:\.\d+)?)\s*mil"
)
_NET_ROUTE_RE = re.compile(r"网络[:：]\s*总计\s*(\d+)\s*[,，]\s*未布线\s*(\d+)")
_COPPER_LAYER_RE = re.compile(r"层[:：]\s*总计\s*(\d+)\s*[,，]\s*铜箔层\s*(\d+)")


def _production(a: Assertion, ctx: Context):
    """取生产数据证据。返回 (运行时证据, 生产数据, 需直接返回的结果)。"""
    error = production_intent_error(a.kind, a.params)
    if error:
        return None, None, _error(a, error)
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return None, None, res
    if not isinstance(ev.production, dict):
        return (
            ev,
            None,
            _unverifiable(a, "运行时证据里的生产数据格式异常（不是对象），无法判定"),
        )
    prod = ev.production
    raw_errs = prod.get("errors")
    if raw_errs is not None and not isinstance(raw_errs, dict):
        return (
            ev,
            None,
            _unverifiable(
                a,
                f"生产数据里的 errors 字段格式异常（{type(raw_errs).__name__}，不是对象），无法判定",
            ),
        )
    errs = raw_errs if isinstance(raw_errs, dict) else {}
    if not prod or "__probe__" in errs:
        why = errs.get("__probe__") or "探针未执行"
        return (
            ev,
            None,
            _unverifiable(
                a,
                f"运行时证据里没有生产数据（PROBE_PRODUCTION：{why}），无法判定。"
                "这类断言必须现场取证，证据缺失时不得当作通过",
            ),
        )
    return ev, prod, None


def _summary(prod: dict, side: str):
    node = prod.get("sch") if side == "schematic" else prod.get("pcb")
    if not isinstance(node, dict):
        return {}
    summary = node.get("summary")
    return summary if isinstance(summary, dict) else {}


def _files(prod: dict) -> dict:
    value = prod.get("files")
    return value if isinstance(value, dict) else {}


def _board(prod: dict) -> dict:
    value = prod.get("board")
    return value if isinstance(value, dict) else {}


def _sch_table(prod: dict) -> dict:
    node = prod.get("sch")
    if not isinstance(node, dict):
        return {}
    table = node.get("table")
    return table if isinstance(table, dict) else {}


def _library(ev) -> dict:
    return ev.library if isinstance(ev.library, dict) else {}


def _norm_layer_name(s: str) -> str:
    return "".join(str(s or "").split()).lower()


def _layer_index(ev, board: dict) -> dict:
    """建立图层索引，供覆铜断言把「图层写法」解析成图层 id。

    权威来源是 **叠层**（`pcb_Layer.getStackup()`）：只有它带 `kind: copper`、
    `layerType`（TOP / SIGNAL / BOTTOM）与 `zIndex`，能区分「顶层 / 内层 / 底层」。

    `pcb_Layer.getAllLayers()` 只作为补充：它列的是**图层清单**（含未使用的
    Inner3..InnerN），并且对内外层一律报 `type: SIGNAL`，不能用来判断内外层 —— 实测
    正是这一点把 In2 错解析成了底层铜层。
    """
    stackup_layers: list[dict] = []
    stackup_error = ""
    if ev.pcb is not None and not isinstance(ev.pcb, dict):
        stackup_error = "运行时证据 pcb 容器格式异常（不是对象），无法读取叠层"
        pcb_ev: dict = {}
    else:
        pcb_ev = ev.pcb if isinstance(ev.pcb, dict) else {}
    pcbs = pcb_ev.get("pcbs")
    if pcbs is not None and not isinstance(pcbs, list):
        stackup_error = "运行时 PCB 证据格式异常，无法读取叠层"
        pcbs = []
    for b in pcbs or []:
        if not isinstance(b, dict):
            stackup_error = "运行时 PCB 记录格式异常，无法读取叠层"
            continue
        if "stackup" not in b or b.get("stackup") is None:
            continue
        st = b.get("stackup")
        if isinstance(st, dict) and "__error" in st:
            stackup_error = f"叠层读取失败：{st['__error']}"
            continue
        if not isinstance(st, dict):
            stackup_error = "叠层结果不是对象，无法判定图层"
            continue
        layers = st.get("layers")
        if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
            stackup_error = "叠层明细格式异常，无法判定图层"
            continue
        declared = b.get("copperLayerCount")
        if declared is not None:
            declared_i = _to_int(declared)
            if declared_i is None or declared_i <= 0:
                stackup_error = f"copperLayerCount 格式异常（{declared!r}），无法确认铜层数"
                continue
            board_copper = sum(1 for layer in layers if layer.get("kind") == "copper")
            if board_copper != declared_i:
                stackup_error = f"叠层铜层数 {board_copper} 与 copperLayerCount={declared_i} 不一致"
                continue
        stackup_layers.extend(layers)

    by_id: dict[str, dict] = {}
    by_name: dict[str, object] = {}
    copper: list[dict] = []
    if not stackup_error:
        all_ids = [layer.get("layerId", layer.get("id")) for layer in stackup_layers]
        if any(type(lid) is not int for lid in all_ids) or len(set(all_ids)) != len(all_ids):
            stackup_error = "叠层图层 layerId 缺失、非整数或重复，无法唯一确定图层"
    if not stackup_error:
        copper_ids = [
            layer.get("layerId", layer.get("id"))
            for layer in stackup_layers
            if layer.get("kind") == "copper"
        ]
        copper_z = [layer.get("zIndex") for layer in stackup_layers if layer.get("kind") == "copper"]
        if copper_ids and (
            any(type(lid) is not int for lid in copper_ids) or len(set(copper_ids)) != len(copper_ids)
        ):
            stackup_error = "叠层铜层 layerId 缺失、非整数或重复，无法唯一确定铜层"
        elif copper_z and (
            any(type(z) is not int for z in copper_z) or len(set(copper_z)) != len(copper_z)
        ):
            stackup_error = "叠层铜层 zIndex 缺失、非整数或重复，无法唯一确定物理顺序"

    for layer in stackup_layers:
        lid = layer.get("layerId", layer.get("id"))
        nm = str(layer.get("layerName") or layer.get("name") or "")
        tp = str(layer.get("layerType") or layer.get("type") or "")
        kind = str(layer.get("kind") or "")
        rec = {"id": lid, "name": nm, "type": tp, "kind": kind, "z": layer.get("zIndex")}
        if lid is not None:
            by_id[str(lid)] = rec
        if nm:
            by_name[_norm_layer_name(nm)] = lid
        if kind == "copper":
            copper.append(rec)
    copper.sort(key=lambda r: r["z"] if type(r.get("z")) is int else 0)

    palette_by_name: dict[str, object] = {}
    palette_by_id: set[str] = set()
    board_layers = board.get("layers")
    for layer in board_layers if isinstance(board_layers, list) else []:
        if not isinstance(layer, dict):
            continue
        lid = layer.get("id", layer.get("layerId"))
        nm = str(layer.get("name") or layer.get("layerName") or "")
        if nm:
            palette_by_name[_norm_layer_name(nm)] = lid
        if lid is not None:
            palette_by_id.add(str(lid))

    return {
        "by_id": by_id,
        "by_name": by_name,
        "copper": copper,
        "has_stackup": bool(stackup_layers),
        "stackup_error": stackup_error,
        "palette_by_name": palette_by_name,
        "palette_by_id": palette_by_id,
    }


def _resolve_layer(want: str, index: dict) -> tuple[object, str]:
    """把图层写法解析成图层 id。返回 (id, 失败原因)；成功时原因为空串。"""
    raw = str(want or "").strip()
    if not raw:
        return None, "图层写法为空"
    if index.get("stackup_error"):
        return None, index["stackup_error"]

    if index["has_stackup"]:
        if raw in index["by_id"]:
            rec = index["by_id"][raw]
            if rec.get("kind") != "copper":
                return (
                    None,
                    f"图层 {raw!r} 不是铜层（kind={rec.get('kind')!r}），无法按覆铜判定",
                )
            return rec["id"], ""
        norm = _norm_layer_name(raw)
        if norm in index["by_name"]:
            lid = index["by_name"][norm]
            rec = index["by_id"].get(str(lid)) if lid is not None else None
            if rec is None:
                return None, f"图层 {raw!r} 缺少可解析的图层 id，无法判定"
            if rec.get("kind") != "copper":
                return (
                    None,
                    f"图层 {raw!r} 不是铜层（kind={rec.get('kind')!r}），无法按覆铜判定",
                )
            return lid, ""

        # 名称只在图层清单里、不在叠层里：该层未使用，不能按覆铜判 FAIL
        if norm in index["palette_by_name"] or raw in index["palette_by_id"]:
            return (
                None,
                f"图层 {raw!r} 在图层清单里存在，但不在当前叠层里（该层未使用），无法按覆铜判定",
            )

        copper = index["copper"]
        upper = raw.upper()
        if upper == "TOP":
            for r in copper:
                if str(r.get("type", "")).upper() == "TOP":
                    return r["id"], ""
        if upper in {"BOTTOM", "BOT", "LB"}:
            for r in copper:
                if str(r.get("type", "")).upper() == "BOTTOM":
                    return r["id"], ""
        m_layer = re.match(r"^L(\d+)$", upper)
        if m_layer:
            n = int(m_layer.group(1))
            z_vals = [r.get("z") for r in copper]
            if not copper or any(type(z) is not int for z in z_vals) or len(set(z_vals)) != len(copper):
                return None, f"当前叠层的铜层物理顺序无法唯一确定，无法解析 {raw!r}"
            if 1 <= n <= len(copper):
                return copper[n - 1]["id"], ""
            return None, f"当前叠层只有 {len(copper)} 层铜，写法 {raw!r} 指向不存在的铜层"
        m = re.match(r"^(?:in|inner)(\d+)$", norm)
        if m:
            inner = [r for r in copper if str(r.get("type", "")).upper() not in {"TOP", "BOTTOM"}]
            n = int(m.group(1))
            if 1 <= n <= len(inner):
                return inner[n - 1]["id"], ""
            return None, f"当前叠层只有 {len(inner)} 个内层铜层，写法 {raw!r} 指向不存在的内层"
        return None, f"无法把 {raw!r} 解析成叠层里的图层；可用图层：{sorted(index['by_name'])}"

    # 没有叠层数据：只能按 id / 名称在图层清单里解析
    if raw in index["palette_by_id"]:
        return raw, ""
    norm = _norm_layer_name(raw)
    if norm in index["palette_by_name"]:
        return index["palette_by_name"][norm], ""
    return None, "没有叠层数据，且无法在图层清单里解析该写法"


# --------------------------------------------------------------------------
# 1. 板尺寸
# --------------------------------------------------------------------------


@evaluator("runtime_board_size")
def eval_runtime_board_size(a: Assertion, ctx: Context) -> Result:
    """板子外形尺寸必须等于设计意图（取自 PCB 板信息文件）。

    params:
      width_mm      期望宽（mm）
      height_mm     期望高（mm）
      tolerance_mm  容差，默认 0.05
    """
    raw_w = a.params.get("width_mm")
    raw_h = a.params.get("height_mm")
    raw_tol = a.params.get("tolerance_mm", 0.05)
    if (
        not _finite_nums(raw_w, raw_h, raw_tol)
        or raw_w < 0
        or raw_h < 0
        or raw_tol < 0
    ):
        return _error(a, "params.width_mm / height_mm / tolerance_mm 必须为非负有限数值")
    want_w, want_h, tol = float(raw_w), float(raw_h), float(raw_tol)

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    text = str(_board(prod).get("pcbInfoText") or "")
    m = _BOARD_SIZE_RE.search(text)
    if not m:
        return _unverifiable(a, "板信息文件里没有「板子尺寸」行，无法判定")

    w_mil, h_mil = float(m.group(1)), float(m.group(2))
    if not _finite_nums(w_mil, h_mil) or w_mil <= 0 or h_mil <= 0:
        return _unverifiable(
            a,
            f"板信息文件里的板子尺寸数值无效（{m.group(1)}mil x {m.group(2)}mil），无法判定",
        )
    w_mm, h_mm = round(w_mil * MIL_TO_MM, 3), round(h_mil * MIL_TO_MM, 3)

    ev_text = (
        f"板信息文件：{w_mil:g}mil x {h_mil:g}mil = {w_mm}mm x {h_mm}mm；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )

    bad = []
    if want_w and abs(w_mm - want_w) > tol:
        bad.append(("宽", f"{want_w}mm", f"{w_mm}mm"))
    if want_h and abs(h_mm - want_h) > tol:
        bad.append(("高", f"{want_h}mm", f"{h_mm}mm"))
    if not bad:
        return _ok(a, ev_text)

    violations = [
        Violation(
            expected=f"{want_w}mm x {want_h}mm（容差 ±{tol}mm）",
            actual=f"{w_mm}mm x {h_mm}mm",
            detail=f"{name}不符；板信息原文「板子尺寸: {w_mil:g}mil x {h_mil:g}mil」",
        )
        for name, _want, _got in bad
    ]
    return _fail(a, violations, ev_text)


# --------------------------------------------------------------------------
# 2. 器件数量（原理图 / PCB 网表）
# --------------------------------------------------------------------------


@evaluator("runtime_component_count")
def eval_runtime_component_count(a: Assertion, ctx: Context) -> Result:
    """网表里的器件数量必须等于设计意图。

    params:
      side       "schematic"（默认）或 "pcb"
      count      期望数量
      tolerance  容差，默认 0
    """
    side = a.params.get("side", "schematic")
    if not isinstance(side, str) or side not in ("schematic", "pcb"):
        return _error(a, "params.side 必须为 'schematic' 或 'pcb'")
    want = _to_int(a.params.get("count"))
    tol = _to_int(a.params.get("tolerance", 0))
    if want is None or want < 0 or tol is None or tol < 0:
        return _error(a, "params.count / tolerance 必须为非负整数")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    summary = _summary(prod, side)
    if not summary:
        return _unverifiable(a, f"生产数据里没有 {side} 侧网表摘要，无法判定")

    actual = summary.get("components")

    where = "原理图网表" if side == "schematic" else "PCB 网表"
    ev_text = (
        f"{where}：器件 {actual} 个 / 引脚 {summary.get('pins')} 个 / 网络 {summary.get('nets')} 个；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if actual is None:
        return _unverifiable(a, f"{where}摘要里没有器件数量，无法判定")
    actual_value = _to_int(actual)
    if actual_value is None:
        return _unverifiable(a, f"{where}摘要里的器件数量格式异常（{actual!r}），无法判定")
    if actual_value < 0:
        return _unverifiable(a, f"{where}摘要里的器件数量为负数（{actual!r}），证据无效，无法判定")
    if abs(actual_value - want) <= tol:
        return _ok(a, ev_text)
    return _fail(
        a,
        [
            Violation(
                expected=f"{want} 个（容差 ±{tol}）",
                actual=f"{actual} 个",
                detail=f"{where}与设计意图不符",
            )
        ],
        ev_text,
    )


# --------------------------------------------------------------------------
# 3. 原理图 ↔ PCB 网表同源
# --------------------------------------------------------------------------


@evaluator("netlist_source_consistency")
def eval_netlist_source_consistency(a: Assertion, ctx: Context) -> Result:
    """原理图网表与 PCB 网表必须同源（除显式豁免的「只放在 PCB 上」的器件）。

    这是官方清单里「人工核对网表」那一项的机械化版本：
    AI 生成的原理图与 PCB 可能各自成一套网表，DRC 只能报「不一致」，
    但说不清差在哪一个器件的哪一个引脚。

    params:
      allow_pcb_only         允许只出现在 PCB 上的位号（如 ["U6"]）
      allow_schematic_only   允许只出现在原理图上的位号
      max_pin_diffs          允许的引脚级网络差异条数，默认 0
    """
    max_pin = _to_int(a.params.get("max_pin_diffs", 0))
    if max_pin is None or max_pin < 0:
        return _error(a, "params.max_pin_diffs 必须为非负整数")
    raw_allow_pcb = a.params.get("allow_pcb_only")
    raw_allow_sch = a.params.get("allow_schematic_only")
    if raw_allow_pcb is not None and (
        not isinstance(raw_allow_pcb, list) or any(not isinstance(x, str) for x in raw_allow_pcb)
    ):
        return _error(a, "params.allow_pcb_only 必须为字符串列表")
    if raw_allow_sch is not None and (
        not isinstance(raw_allow_sch, list) or any(not isinstance(x, str) for x in raw_allow_sch)
    ):
        return _error(a, "params.allow_schematic_only 必须为字符串列表")
    allow_pcb = set(raw_allow_pcb or [])
    allow_sch = set(raw_allow_sch or [])

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    diff = prod.get("diff")
    if not isinstance(diff, dict) or not diff:
        return _unverifiable(a, "生产数据里没有原理图↔PCB 网表差异（两侧网表至少一侧未取到），无法判定")
    raw_only_sch = diff.get("onlyInSchematic")
    raw_only_pcb = diff.get("onlyInPcb")
    raw_pin_diffs = diff.get("pinDiffs")
    if (
        not isinstance(raw_only_sch, list)
        or not isinstance(raw_only_pcb, list)
        or not isinstance(raw_pin_diffs, list)
        or any(not isinstance(x, str) for x in raw_only_sch)
        or any(not isinstance(x, str) for x in raw_only_pcb)
        or any(not isinstance(item, dict) for item in raw_pin_diffs)
    ):
        return _unverifiable(a, "生产数据里的网表差异字段缺失或格式异常，无法判定")

    if "pinDiffCount" not in diff or diff.get("pinDiffCount") is None:
        return _unverifiable(a, "生产数据里的网表差异缺少 pinDiffCount 字段，无法判定")
    pin_diff_count = _to_int(diff.get("pinDiffCount"))
    if pin_diff_count is None or pin_diff_count < 0:
        return _unverifiable(a, "生产数据里的网表差异计数字段格式异常或为负数，无法判定")
    if pin_diff_count < len(raw_pin_diffs):
        return _unverifiable(
            a,
            f"生产数据里的网表差异计数（{pin_diff_count}）小于明细条数（{len(raw_pin_diffs)}），证据自相矛盾，无法判定",
        )

    only_sch = list(raw_only_sch)
    only_pcb = list(raw_only_pcb)

    violations: list[Violation] = []
    for d in only_sch:
        if d in allow_sch:
            continue
        violations.append(
            Violation(
                designator=d,
                expected="原理图与 PCB 都有该器件",
                actual="只在原理图网表里",
                detail="PCB 上没有对应器件，贴片坐标与 BOM 都不会包含它",
            )
        )
    for d in only_pcb:
        if d in allow_pcb:
            continue
        violations.append(
            Violation(
                designator=d,
                expected="原理图与 PCB 都有该器件",
                actual="只在 PCB 网表里",
                detail="原理图源文件里没有该器件，DRC 会报网表不一致",
            )
        )
    if pin_diff_count > max_pin:
        for item in raw_pin_diffs[:20]:
            kind = item.get("kind")
            if kind == "pin_set":
                violations.append(
                    Violation(
                        designator=str(item.get("designator", "")),
                        expected=f"引脚集合一致（原理图 {item.get('sch')}）",
                        actual=f"PCB 引脚集合 {item.get('pcb')}",
                        detail="两侧引脚编号集合不同",
                    )
                )
            else:
                violations.append(
                    Violation(
                        designator=str(item.get("designator", "")),
                        pin=str(item.get("pin", "")),
                        expected=str(item.get("sch", "")),
                        actual=str(item.get("pcb", "")),
                        detail="同一引脚在两侧网表里属于不同网络",
                    )
                )
        if not violations:
            violations.append(
                Violation(
                    expected=f"引脚级差异 ≤ {max_pin} 条",
                    actual=f"{pin_diff_count} 条",
                    detail="差异明细未随证据保留，需人工核对网表",
                )
            )

    exempt = sorted((set(only_pcb) & allow_pcb) | (set(only_sch) & allow_sch))
    ev_text = (
        f"原理图↔PCB 网表差异：仅原理图 {len(only_sch)} 个、仅 PCB {len(only_pcb)} 个、"
        f"引脚级差异 {pin_diff_count} 条"
        + (f"；已豁免 {exempt}" if exempt else "")
        + f"；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 4. LED 矩阵连通性
# --------------------------------------------------------------------------


@evaluator("led_matrix_connectivity")
def eval_led_matrix_connectivity(a: Assertion, ctx: Context) -> Result:
    """LED 矩阵每颗灯必须两脚都接进行列网络，且 (行,列) 组合无缺无重。

    官方清单要求「256 颗 LED 网表连通」。只看「每颗灯都接了网络」是不够的：
    两颗灯接到同一格、某一行或某一列整条漏接，板子照样能过 DRC。

    params:
      prefix         位号前缀，如 "LED"
      count          期望颗数
      pins_per_led   每颗引脚数，默认 2
      row_net_regex  行网络正则（第一个捕获组为行号）
      col_net_regex  列网络正则（第一个捕获组为列号）
      rows / cols    期望的行数 / 列数
    """
    prefix = a.params.get("prefix")
    if not isinstance(prefix, str) or not prefix.strip():
        return _error(a, "params.prefix 必须为非空字符串")
    want_count = _to_int(a.params.get("count"))
    pins_per = _to_int(a.params.get("pins_per_led", 2))
    rows_n = _to_int(a.params.get("rows"))
    cols_n = _to_int(a.params.get("cols"))
    if (
        want_count is None or want_count <= 0
        or pins_per is None or pins_per <= 0
        or rows_n is None or rows_n <= 0
        or cols_n is None or cols_n <= 0
    ):
        return _error(a, "params.count / pins_per_led / rows / cols 必须为正整数")

    raw_row_re = a.params.get("row_net_regex")
    raw_col_re = a.params.get("col_net_regex")
    if (
        not isinstance(raw_row_re, str) or not raw_row_re
        or not isinstance(raw_col_re, str) or not raw_col_re
    ):
        return _error(a, "row_net_regex / col_net_regex 必须为非空字符串")
    try:
        row_re = re.compile(raw_row_re)
        col_re = re.compile(raw_col_re)
    except re.error as exc:
        return _error(a, f"行/列网络正则不合法：{exc}")
    if row_re.groups < 1 or col_re.groups < 1:
        return _error(a, "row_net_regex / col_net_regex 必须各包含至少 1 个捕获组")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    table = _sch_table(prod)

    leds = {d: t for d, t in table.items() if d.startswith(prefix)}
    if not leds:
        return _unverifiable(
            a,
            f"原理图器件表里没有以 {prefix!r} 开头的器件，无法判定"
            "（若网表摘要里有而表里没有，说明引脚明细未保留："
            "需在断言集 project.production_detail_prefixes 里声明该前缀）",
        )
    missing_detail = [
        d for d, t in leds.items()
        if not isinstance(t, dict) or not isinstance(t.get("pins"), dict)
    ]
    if missing_detail:
        return _unverifiable(
            a,
            f"{len(missing_detail)} 颗 {prefix} 没有保留引脚明细（如 {missing_detail[:5]}），"
            "无法判定连通性；请在 project.production_detail_prefixes 里声明该前缀后重新取证",
        )

    violations: list[Violation] = []
    combos: dict[tuple[int, int], list[str]] = {}
    rows_seen: set[int] = set()
    cols_seen: set[int] = set()

    for des in sorted(leds):
        pins = leds[des].get("pins") or {}
        if len(pins) != pins_per:
            violations.append(
                Violation(
                    designator=des,
                    expected=f"{pins_per} 个引脚",
                    actual=f"{len(pins)} 个引脚",
                    detail="引脚数与矩阵灯不符",
                )
            )
            continue
        empty = sorted(p for p, n in pins.items() if not n)
        if empty:
            violations.append(
                Violation(
                    designator=des,
                    pin=",".join(empty),
                    expected="两脚都接入网络",
                    actual="悬空",
                    detail="LED 有一脚没有接网络，点不亮",
                )
            )
            continue
        nets = [str(n) for n in pins.values()]
        row_hits = [(n, row_re.match(n)) for n in nets]
        col_hits = [(n, col_re.match(n)) for n in nets]
        rows = [(n, m.group(1)) for n, m in row_hits if m]
        cols = [(n, m.group(1)) for n, m in col_hits if m]
        if len(rows) != 1 or len(cols) != 1:
            violations.append(
                Violation(
                    designator=des,
                    expected="一脚接行网络、一脚接列网络",
                    actual=" / ".join(nets),
                    detail=f"行网络命中 {len(rows)} 个、列网络命中 {len(cols)} 个",
                )
            )
            continue
        r_idx, c_idx = _to_int(rows[0][1]), _to_int(cols[0][1])
        if r_idx is None or c_idx is None:
            return _unverifiable(
                a,
                f"LED {des} 的行/列网络编号无法解析为整数（{rows[0][0]} / {cols[0][0]}），无法判定",
            )
        rows_seen.add(r_idx)
        cols_seen.add(c_idx)
        combos.setdefault((r_idx, c_idx), []).append(des)

    for (r_idx, c_idx), des_list in sorted(combos.items()):
        if len(des_list) > 1:
            violations.append(
                Violation(
                    designator=",".join(des_list[:6]),
                    expected=f"(行{r_idx},列{c_idx}) 只对应一颗灯",
                    actual=f"{len(des_list)} 颗灯共用同一格",
                    detail="多颗灯接在同一行列交点，显示会串",
                )
            )

    if rows_n and cols_n:
        # 不要按 rows×cols 物化全集：畸形断言的 rows/cols 可以大到 10**9，
        # 集合推导会直接耗尽内存。这里只用实际出现的格点计数，并按行优先
        # 最多扫描到前 10 个缺口；扫描步数被实际格点数 + 10 严格限制。
        total_cells = rows_n * cols_n
        present = {
            (r_idx, c_idx)
            for r_idx, c_idx in combos
            if 0 <= r_idx < rows_n and 0 <= c_idx < cols_n
        }
        missing_count = total_cells - len(present)
        if missing_count > 0:
            shown_parts: list[str] = []
            for r_idx in range(rows_n):
                for c_idx in range(cols_n):
                    if (r_idx, c_idx) in present:
                        continue
                    shown_parts.append(f"(行{r_idx},列{c_idx})")
                    if len(shown_parts) >= 10:
                        break
                if len(shown_parts) >= 10:
                    break
            shown = "、".join(shown_parts)
            violations.append(
                Violation(
                    expected=f"{rows_n}×{cols_n} = {total_cells} 个行列交点全都有灯",
                    actual=f"缺 {missing_count} 个",
                    detail=f"缺失交点：{shown}" + (" …" if missing_count > 10 else ""),
                )
            )

    if want_count and len(leds) != want_count:
        violations.append(
            Violation(
                expected=f"{want_count} 颗 {prefix}",
                actual=f"{len(leds)} 颗",
                detail="LED 颗数与设计意图不符",
            )
        )

    ev_text = (
        f"{len(leds)} 颗 {prefix}（每颗 {pins_per} 脚）；"
        f"行号 {len(rows_seen)} 种 / 列号 {len(cols_seen)} 种；"
        f"(行,列) 组合 {len(combos)} 个"
        + (f"，重复 {sum(1 for v in combos.values() if len(v) > 1)} 组" if combos else "")
        + f"；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 5. 覆铜网络
# --------------------------------------------------------------------------


@evaluator("pcb_pour_net")
def eval_pcb_pour_net(a: Assertion, ctx: Context) -> Result:
    """指定图层上的覆铜必须接在指定网络上。

    「内层是 GND / 5V 平面」是四层板的核心意图：叠层对但覆铜接错网络，
    板子会直接短路或掉电，而 DRC 只看间距与连通，不会报这个。

    图层写法支持三种（按顺序解析）：
    - 图层 id（如 "15"）
    - 图层名（如 "Inner1" / "Top Layer"）
    - 叠层物理序号与习惯别名：L1..L<N> 按 zIndex 对应第 1..N 层铜，TOP/BOTTOM 对应外层，In1..In<N-2> 对应第 n 个内层铜

    params:
      expect: [{"layer": "In1", "net": "GND"}, ...]
    """
    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    board = _board(prod)
    pours = board.get("pours")
    if pours is None:
        return _unverifiable(a, "生产数据里没有覆铜记录（pcb_PrimitivePour.getAll 未成功），无法判定")
    if not isinstance(pours, list) or any(not isinstance(p, dict) for p in pours):
        return _unverifiable(a, "生产数据里的覆铜记录格式异常，无法判定")

    expect = a.params.get("expect") or []
    if not expect:
        return _error(a, "params.expect 为空")

    index = _layer_index(ev, board)
    violations: list[Violation] = []
    parts: list[str] = []

    for item in expect:
        want_layer = str(item.get("layer", ""))
        want_net = str(item.get("net", ""))
        layer_id, why = _resolve_layer(want_layer, index)
        if layer_id is None:
            return _unverifiable(
                a,
                f"无法判定图层 {want_layer!r} 的覆铜：{why}。"
                "请改用叠层里的图层名或图层 id",
            )
        hits = [p for p in pours if str(p.get("layer")) == str(layer_id)]
        if not hits:
            violations.append(
                Violation(
                    expected=f"{want_layer} 层有覆铜且接 {want_net}",
                    actual=f"{want_layer} 层没有覆铜",
                    detail=f"图层 {want_layer}（id={layer_id}）上未取到任何覆铜",
                )
            )
            parts.append(f"{want_layer}(id={layer_id}):无覆铜")
            continue
        nets = sorted({str(p.get("net") or "") for p in hits})
        parts.append(f"{want_layer}(id={layer_id}):{'/'.join(nets) or '(空)'}")
        for p in hits:
            got = str(p.get("net") or "")
            if got != want_net:
                violations.append(
                    Violation(
                        net=got,
                        expected=f"{want_layer} 层覆铜接 {want_net}",
                        actual=f"接 {got or '(未指定网络)'}",
                        detail=f"覆铜 {p.get('pourName') or '(未命名)'}，图层 id={layer_id}",
                    )
                )

    ev_text = (
        f"覆铜 {len(pours)} 块；{'；'.join(parts)}；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 6. 导出文件非空
# --------------------------------------------------------------------------


@evaluator("manufacture_files_nonempty")
def eval_manufacture_files_nonempty(a: Assertion, ctx: Context) -> Result:
    """生产导出文件必须存在且非空。

    params:
      required   必须存在的文件键，可选：
                 gerber / pnp / pcbBom / schBom / schNetlist / pcbNetlist / pcbInfo
      min_bytes  最小字节数，默认 1
    """
    raw_req = a.params.get("required")
    if (
        not isinstance(raw_req, list)
        or not raw_req
        or any(not isinstance(x, str) or not x.strip() for x in raw_req)
    ):
        return _error(a, "params.required 必须为非空字符串列表")
    required = [x.strip() for x in raw_req]
    min_bytes = _to_int(a.params.get("min_bytes", 1))
    if min_bytes is None or min_bytes < 0:
        return _error(a, "params.min_bytes 必须为非负整数")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    raw_files = prod.get("files")
    if raw_files is None:
        return _unverifiable(a, "生产数据里缺少导出文件清单（files），无法判定文件是否生成")
    if not isinstance(raw_files, dict):
        return _unverifiable(a, "生产数据里的导出文件清单格式异常，无法判定")
    files = _files(prod)
    errs = prod.get("errors") if isinstance(prod.get("errors"), dict) else {}
    violations: list[Violation] = []
    parts: list[str] = []

    for key in required:
        info = files.get(key)
        if info is not None and not isinstance(info, dict):
            return _unverifiable(
                a, f"{key} 的文件记录格式异常（{type(info).__name__}，不是对象），无法判定"
            )
        if not isinstance(info, dict):
            why = errs.get(key) or "导出接口未返回文件"
            violations.append(
                Violation(
                    expected=f"{key} 存在且 ≥ {min_bytes} 字节",
                    actual="缺失",
                    detail=f"导出失败：{why}",
                )
            )
            parts.append(f"{key}:缺失")
            continue
        raw_size = info.get("size")
        if raw_size is None or raw_size == "":
            return _unverifiable(a, f"{key} 的文件记录缺少有效的 size 字段，无法判定文件是否非空")
        size = _to_int(raw_size)
        if size is None:
            return _unverifiable(a, f"{key} 的文件大小字段格式异常（{raw_size!r}），无法判定")
        if size < 0:
            return _unverifiable(a, f"{key} 的文件大小为负数（{raw_size!r}），证据无效，无法判定")
        parts.append(f"{key}:{info.get('name')}({size}B)")
        if size < min_bytes:
            violations.append(
                Violation(
                    expected=f"{key} ≥ {min_bytes} 字节",
                    actual=f"{size} 字节",
                    detail=f"文件 {info.get('name')} 为空或过小",
                )
            )

    ev_text = f"导出文件：{'；'.join(parts)}；来源 {ev.source}（CLI {ev.cli_version}）"
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 7. BOM 数量与实际器件数一致
# --------------------------------------------------------------------------


@evaluator("bom_quantity_matches_components")
def eval_bom_quantity_matches_components(a: Assertion, ctx: Context) -> Result:
    """BOM 的数量合计必须等于网表里的器件数。

    官方清单写「参考工程 294 个器件；BOM 导出 295 行」，但 CLI 导出的 BOM 是
    **按物料分组**的（19 行、数量合计 295），因此这里比的是「数量合计」而不是行数，
    并在证据里同时给出两者，避免把口径差当成缺陷。

    params:
      bom        "pcbBom"（默认）或 "schBom"
      side       "pcb"（默认）或 "schematic"
      tolerance  容差，默认 0
    """
    bom_key = a.params.get("bom", "pcbBom")
    if not isinstance(bom_key, str) or bom_key not in ("pcbBom", "schBom"):
        return _error(a, "params.bom 必须为 'pcbBom' 或 'schBom'")
    side = a.params.get("side", "pcb")
    if not isinstance(side, str) or side not in ("pcb", "schematic"):
        return _error(a, "params.side 必须为 'pcb' 或 'schematic'")
    tol = _to_int(a.params.get("tolerance", 0))
    if tol is None or tol < 0:
        return _error(a, "params.tolerance 必须为非负整数")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    info = _files(prod).get(bom_key)
    if not isinstance(info, dict):
        return _unverifiable(a, f"生产数据里没有 {bom_key} 导出记录，无法判定")
    qty = info.get("quantitySum")
    if qty is None:
        return _unverifiable(a, f"{bom_key} 里没有可求和的 Quantity 列，无法判定")

    summary = _summary(prod, side)
    comps = summary.get("components")
    if comps is None:
        return _unverifiable(a, f"生产数据里没有 {side} 侧器件数量，无法判定")

    qty_value = _to_int(qty)
    comps_value = _to_int(comps)
    if qty_value is None or comps_value is None:
        return _unverifiable(a, f"{bom_key} 或 {side} 侧器件数量不是有效整数，无法判定")
    if qty_value < 0 or comps_value < 0:
        return _unverifiable(
            a,
            f"{bom_key} 数量合计（{qty!r}）或 {side} 侧器件数量（{comps!r}）为负数，证据无效，无法判定",
        )
    if qty_value == 0 and comps_value == 0:
        return _unverifiable(
            a,
            f"{bom_key} 数量合计与 {side} 侧器件数量均为 0，没有可核对的器件，不判为通过",
        )
    ev_text = (
        f"{bom_key}：{info.get('dataRows')} 行（分组）、数量合计 {qty}；"
        f"{side} 侧网表器件 {comps} 个；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if abs(qty_value - comps_value) <= tol:
        return _ok(a, ev_text)
    return _fail(
        a,
        [
            Violation(
                expected=f"数量合计 = {comps}（容差 ±{tol}）",
                actual=f"数量合计 {qty}",
                detail=f"{bom_key} 与 {side} 侧网表器件数不一致，投产会多料或少料",
            )
        ],
        ev_text,
    )


# --------------------------------------------------------------------------
# 8. 关键器件在位
# --------------------------------------------------------------------------


@evaluator("key_part_present")
def eval_key_part_present(a: Assertion, ctx: Context) -> Result:
    """关键器件必须在网表里，且型号 / 立创编号 / 封装符合设计意图。

    params:
      parts: [{"designator": "U1", "mpn": "CH32V203C8T6",
               "lcsc": "C3001172", "footprint": "LQFP-48"}, ...]
    """
    parts = a.params.get("parts")
    if not isinstance(parts, list) or not parts:
        return _error(a, "params.parts 必须为非空列表")
    if any(
        not isinstance(item, dict)
        or not isinstance(item.get("designator"), str)
        or not item["designator"].strip()
        for item in parts
    ):
        return _error(a, "params.parts 每项必须为含非空字符串 designator 的对象")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    table = _sch_table(prod)
    if not table:
        return _unverifiable(a, "生产数据里没有原理图器件表，无法判定")

    field_map = {
        "mpn": "mpn",
        "lcsc": "lcsc",
        "footprint": "footprint",
        "value": "value",
        "device": "device",
    }
    violations: list[Violation] = []
    checked = 0
    for item in parts:
        des = str(item.get("designator", "")).strip()
        got = table.get(des)
        if got is None:
            violations.append(
                Violation(
                    designator=des,
                    expected="器件存在于原理图网表",
                    actual="不存在",
                    detail="关键器件缺失",
                )
            )
            continue
        if not isinstance(got, dict):
            return _unverifiable(a, f"生产数据里 {des} 的器件表条目格式异常，无法判定")
        checked += 1
        for key, col in field_map.items():
            want = item.get(key)
            if want in (None, ""):
                continue
            have = str(got.get(col) or "")
            if have != str(want):
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"{key}={want}",
                        actual=f"{key}={have or '(空)'}",
                        detail="关键器件属性与设计意图不符",
                    )
                )

    ev_text = (
        f"核对关键器件 {len(parts)} 个（命中 {checked} 个）；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 9. 立创编号覆盖
# --------------------------------------------------------------------------


@evaluator("lcsc_coverage")
def eval_lcsc_coverage(a: Assertion, ctx: Context) -> Result:
    """每颗料都必须有立创编号（可按位号豁免），并可要求编号命中系统库。

    「嘉立创贴片库有货」在客户端 API 里**没有可取证的字段**（`otherProperty`
    不含任何库存信息），因此本断言只验「编号非空 + 编号能在系统库查到属性」，
    库存必须由人工确认 —— 不得把「查不到库存」伪装成「有货」。

    params:
      side                "schematic"（默认）或 "pcb"
      require_all         是否要求全部器件都有编号，默认 true
      ignore_designators  豁免位号（如 ["U6"] 只放在 PCB 上的二维码）
      require_in_library  是否要求编号命中系统库，默认 false
    """
    side = a.params.get("side", "schematic")
    if not isinstance(side, str) or side not in ("schematic", "pcb"):
        return _error(a, "params.side 必须为 'schematic' 或 'pcb'")
    require_all = a.params.get("require_all", True)
    require_lib = a.params.get("require_in_library", False)
    if not isinstance(require_all, bool) or not isinstance(require_lib, bool):
        return _error(a, "params.require_all / require_in_library 必须为布尔值")
    raw_ignore = a.params.get("ignore_designators")
    if raw_ignore is not None and (
        not isinstance(raw_ignore, list) or any(not isinstance(x, str) for x in raw_ignore)
    ):
        return _error(a, "params.ignore_designators 必须为字符串列表")
    ignore = set(raw_ignore or [])

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    summary = _summary(prod, side)
    if not summary:
        return _unverifiable(a, f"生产数据里没有 {side} 侧网表摘要，无法判定")
    comp_count = _to_int(summary.get("components"))
    if comp_count is None:
        return _unverifiable(a, f"{side} 侧网表摘要缺少有效器件数量，无法判定")
    if comp_count == 0:
        return _unverifiable(a, f"{side} 侧网表器件数量为 0，没有可核对的器件，不判为通过")
    if comp_count < 0:
        return _unverifiable(a, f"{side} 侧网表器件数量为负数（{summary.get('components')!r}），证据无效，无法判定")

    raw_missing = summary.get("missingLcsc")
    if not isinstance(raw_missing, list) or any(not isinstance(d, str) for d in raw_missing):
        return _unverifiable(
            a,
            f"{side} 侧网表摘要缺少有效的缺编号清单（missingLcsc），无法判定",
        )
    missing = [d for d in raw_missing if d not in ignore]
    violations: list[Violation] = []
    if require_all:
        for d in missing:
            violations.append(
                Violation(
                    designator=d,
                    expected="有立创编号",
                    actual="编号为空",
                    detail="无编号的器件无法在贴片时选料，投产会缺料",
                )
            )

    lib_note = ""
    if require_lib:
        lib = _library(ev)
        devices = lib.get("devices") if isinstance(lib.get("devices"), dict) else {}
        lib_errs = lib.get("errors") if isinstance(lib.get("errors"), dict) else {}
        raw_ids = summary.get("uniqueLcsc")
        if not isinstance(raw_ids, list) or any(not isinstance(x, str) for x in raw_ids):
            return _unverifiable(a, "网表摘要里的立创编号清单（uniqueLcsc）格式异常，无法判定")
        ids = list(raw_ids)
        if not ids:
            return _unverifiable(a, "网表摘要里没有立创编号，无法核对系统库")
        if not devices:
            return _unverifiable(
                a,
                "运行时证据里没有器件库查询结果（lib_Device.getByLcscIds 未成功），"
                "无法判定编号是否命中系统库",
            )
        miss_lib = []
        for i in ids:
            dev = devices.get(i)
            if dev is None:
                miss_lib.append(i)
            elif not isinstance(dev, dict):
                return _unverifiable(
                    a, f"系统库返回的 {i} 器件属性格式异常（{type(dev).__name__}），无法判定"
                )
        for i in miss_lib:
            violations.append(
                Violation(
                    expected=f"{i} 能在系统库查到属性",
                    actual="未命中",
                    detail=f"库查询错误：{lib_errs.get(i, '无记录')}",
                )
            )
        lib_note = (
            f"；系统库 {lib.get('systemLib')} 命中 {len(ids) - len(miss_lib)}/{len(ids)} 个编号"
        )

    raw_unique = summary.get("uniqueLcsc")
    unique_count = len(raw_unique) if isinstance(raw_unique, list) else 0
    ev_text = (
        f"{side} 侧：器件 {comp_count} 个、唯一立创编号 "
        f"{unique_count} 个、缺编号 {len(missing)} 个"
        + (f"（已豁免 {sorted(ignore)}）" if ignore else "")
        + lib_note
        + f"；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 10. 网络全部布线
# --------------------------------------------------------------------------


@evaluator("nets_all_routed")
def eval_nets_all_routed(a: Assertion, ctx: Context) -> Result:
    """PCB 上的网络必须全部完成布线（取自板信息文件）。

    params:
      max_unrouted   允许的未布线网络数，默认 0
      expected_nets  期望网络总数（可选）
    """
    max_unrouted = _to_int(a.params.get("max_unrouted", 0))
    if max_unrouted is None or max_unrouted < 0:
        return _error(a, "params.max_unrouted 必须为非负整数")
    raw_want = a.params.get("expected_nets")
    want_nets = None
    if raw_want is not None:
        want_nets = _to_int(raw_want)
        if want_nets is None or want_nets <= 0:
            return _error(a, "params.expected_nets 必须为正整数")

    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    text = str(_board(prod).get("pcbInfoText") or "")
    m = _NET_ROUTE_RE.search(text)
    if not m:
        return _unverifiable(a, "板信息文件里没有「网络 / 未布线」行，无法判定")

    total, unrouted = int(m.group(1)), int(m.group(2))
    if total <= 0:
        return _unverifiable(
            a, f"板信息文件网络总数为 {total}，没有可核对的网络，不判为通过"
        )
    if unrouted < 0:
        return _unverifiable(
            a, f"板信息文件未布线网络数为负数（{unrouted}），证据无效，无法判定"
        )
    if unrouted > total:
        return _unverifiable(
            a, f"板信息文件未布线网络数 {unrouted} 大于网络总数 {total}，证据自相矛盾，无法判定"
        )

    ev_text = (
        f"板信息文件：网络总计 {total}，未布线 {unrouted}；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )
    violations: list[Violation] = []
    if unrouted > max_unrouted:
        violations.append(
            Violation(
                expected=f"未布线网络 ≤ {max_unrouted}",
                actual=f"未布线 {unrouted} 个",
                detail="有网络没有走通，板子功能不完整",
            )
        )
    if want_nets is not None and want_nets != total:
        violations.append(
            Violation(
                expected=f"网络总数 {want_nets}",
                actual=f"网络总数 {total}",
                detail="网络数与设计意图不符（可能漏接或多了悬空网络）",
            )
        )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 11. PCB DRC 分组口径
# --------------------------------------------------------------------------


@evaluator("pcb_drc_groups")
def eval_pcb_drc_groups(a: Assertion, ctx: Context) -> Result:
    """PCB DRC 除显式豁免的分组外必须为 0。

    为什么需要它：官方清单写「DRC 报告应为 0 个错误」，但参考工程实测有 1 条
    `Netlist Error`（根因是只放在 PCB 上的二维码 U6）。这条断言把「豁免哪一组」
    写成显式参数，让口径差暴露在断言集里，而不是靠人工口头说明。

    params:
      ignore_groups  豁免的 DRC 分组名（如 ["Netlist Error"]）
      max_count      每个非豁免分组允许的违规数，默认 0
    """
    error = production_intent_error("pcb_drc_groups", a.params)
    if error:
        return _error(a, error)
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    ignore = {str(x) for x in (a.params.get("ignore_groups") or [])}
    max_count = int(a.params.get("max_count", 0))

    violations: list[Violation] = []
    parts: list[str] = []
    exempted: list[str] = []

    for b in pcbs:
        name = b.get("name") or b.get("uuid")
        cd = b.get("checkDetailed")
        if isinstance(cd, dict) and "__error" in cd:
            return _unverifiable(
                a,
                f"PCB {name} 的 checkDetailed 失败：{cd['__error']}。"
                "官方文档明确：存在检查失败的规则时以 INCOMPLETE_RESULT 抛出，不得视为检查通过",
            )
        if not isinstance(cd, dict):
            return _unverifiable(a, f"PCB {name} 的 checkDetailed 结果不是对象，不得判定")

        raw_groups = cd.get("groups")
        if not isinstance(raw_groups, list) or any(
            not isinstance(g, dict) for g in raw_groups
        ):
            return _unverifiable(a, f"PCB {name} 的 DRC 分组字段缺失或格式异常，无法判定")
        groups = list(raw_groups)
        if not groups:
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 结果没有任何分组明细，无法确认规则检查是否完整",
            )
        if "failedItems" not in cd or "totalCount" not in cd:
            return _unverifiable(a, f"PCB {name} 的 DRC 结果缺少 failedItems/totalCount 计数字段，无法判定")
        failed_items = _to_int(cd.get("failedItems"))
        total = _to_int(cd.get("totalCount"))
        if failed_items is None or total is None or failed_items < 0 or total < 0:
            return _unverifiable(a, f"PCB {name} 的 DRC 计数字段格式异常或为负数，无法判定")
        if failed_items > 0:
            return _unverifiable(
                a,
                f"PCB {name} 有 {failed_items} 条规则检查失败（failedItems>0），结果不完整，不得判定",
            )


        state = cd.get("state")
        if not isinstance(state, str) or state not in {"passed", "failed"}:
            return _unverifiable(
                a, f"PCB {name} 的 DRC 状态缺失或无法识别（{state!r}），无法判定"
            )

        gtext = []
        nonzero_groups = 0
        for g in groups:
            gname = str(g.get("name") or "")
            if "count" not in g:
                return _unverifiable(a, f"PCB {name} 分组 {gname or '(未命名)'} 缺少违规计数，无法判定")
            cnt = _to_int(g.get("count"))
            if cnt is None or cnt < 0:
                return _unverifiable(a, f"PCB {name} 分组 {gname} 的违规计数格式异常或为负数，无法判定")
            if cnt > 0:
                nonzero_groups += 1
            gtext.append(f"{gname}={cnt}")
            if gname in ignore:
                if cnt:
                    exempted.append(f"{gname}={cnt}")
                continue
            if cnt > max_count:
                violations.append(
                    Violation(
                        expected=f"{gname} ≤ {max_count}",
                        actual=f"{gname} = {cnt}",
                        detail=f"PCB {name}；DRC 分组 {gname} 有 {cnt} 条违规",
                    )
                )
        if total <= 0 and nonzero_groups > 0:
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 分组违规计数大于 0，但 totalCount={total}，证据自相矛盾，无法判定",
            )
        if total > 0 and nonzero_groups == 0:
            return _unverifiable(
                a,
                f"PCB {name} 的 totalCount={total} 大于 0，但所有 DRC 分组违规计数均为 0，证据自相矛盾，无法判定",
            )
        if state == "failed" and nonzero_groups == 0:
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 状态为 failed，但所有分组违规计数均为 0，证据自相矛盾，无法判定",
            )
        parts.append(
            f"PCB {name} state={state} totalCount={total}；分组 {'、'.join(gtext) or '(无)'}"
        )

    ev_text = (
        f"运行时 PCB DRC 分组：{'；'.join(parts)}"
        + (f"；已豁免 {exempted}" if exempted else "")
        + f"；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    note = ""
    if exempted:
        note = (
            "注意：本次判定豁免了 "
            + "、".join(exempted)
            + "；豁免口径写在断言参数 ignore_groups 里，需评审方确认"
        )
    return _ok(a, ev_text, note=note)


# --------------------------------------------------------------------------
# 12. 换值 / 换封装后必须重新选型（运行时版）
# --------------------------------------------------------------------------


@evaluator("runtime_lcsc_reselection")
def eval_runtime_lcsc_reselection(a: Assertion, ctx: Context) -> Result:
    """器件的立创编号必须与它在工程里的值 / 封装 / 型号自洽。

    与既有 `lcsc_reselection` 判据完全相同，区别只在证据来源：
    这里读运行时探针取回的器件属性表，因此可以用于「工程不随仓库分发、
    仓库里没有网表文件」的外部工程案例。

    params:
      designators  选填。字符串数组，只核对这些位号；缺省核对全部
      fields       选填。默认 ["Value", "Supplier Footprint", "Manufacturer Part"]。
                   声明字段必须在工程与系统库两侧都比中一致才算通过；
                   任一字段「两侧均无」或「仅单侧有」→ 无确定差异时判 UNVERIFIABLE。
    """
    ev, prod, res = _production(a, ctx)
    if prod is None:
        return res

    fields = a.params.get("fields") or ["Value", "Supplier Footprint", "Manufacturer Part"]
    if not isinstance(fields, list) or not fields or not all(isinstance(f, str) for f in fields):
        return _error(a, "params.fields 必须为非空字符串数组")

    table = _sch_table(prod)
    if not table:
        return _unverifiable(a, "生产数据里没有原理图器件表，无法判定")
    if any(not isinstance(v, dict) for v in table.values()):
        return _unverifiable(a, "生产数据里的原理图器件表条目格式异常，无法判定")

    col_of = {
        "Value": "value",
        "Supplier Footprint": "footprint",
        "Manufacturer Part": "mpn",
    }
    unknown = [f for f in fields if f not in col_of]
    if unknown:
        return _error(a, f"params.fields 含不支持的字段：{unknown}；支持：{sorted(col_of)}")

    only = a.params.get("designators")
    if only is not None:
        if not isinstance(only, list) or not all(isinstance(x, str) for x in only):
            return _error(a, "params.designators 必须为字符串数组")
        missing = sorted(set(only) - set(table))
        if missing:
            return _error(a, f"params.designators 里的位号在工程中不存在：{missing}")
        names = [d for d in table if d in set(only)]
    else:
        names = list(table)

    if not names:
        return _error(a, "没有可核对的器件（断言范围为空）")

    lib = _library(ev)
    devs = lib.get("devices") if isinstance(lib.get("devices"), dict) else {}
    lib_errors = lib.get("errors") if isinstance(lib.get("errors"), dict) else {}

    violations: list[Violation] = []
    notes: list[str] = []
    compared_per_device: list[tuple[str, int]] = []
    field_coverage: dict[str, int] = {f: 0 for f in fields}
    field_not_applicable: dict[str, int] = {f: 0 for f in fields}
    field_one_side: dict[str, int] = {f: 0 for f in fields}
    missing_per_device: dict[str, tuple[tuple[str, str], ...]] = {}

    for des in sorted(names):
        comp = table[des]
        lcsc = str(comp.get("lcsc") or "")
        if not lcsc:
            notes.append(f"{des}：工程内无立创编号，无法核对")
            continue
        dev = devs.get(lcsc)
        if not isinstance(dev, dict):
            err = lib_errors.get(lcsc, "")
            notes.append(f"{des}（{lcsc}）：系统库未查到该编号" + (f"，{err}" if err else ""))
            continue

        lib_props = dev.get("otherProperty") if isinstance(dev.get("otherProperty"), dict) else {}
        diffs: list[tuple[str, str, str]] = []
        compared = 0
        missing: list[tuple[str, str]] = []
        for f in fields:
            p = str(comp.get(col_of[f]) or "")
            l = str(lib_props.get(f, "") or "")
            if not p or not l:
                if not p and not l:
                    field_not_applicable[f] += 1
                    missing.append((f, "na"))
                else:
                    field_one_side[f] += 1
                    missing.append((f, "proj_only" if p else "lib_only"))
                continue
            compared += 1
            field_coverage[f] += 1
            if _norm_attr(p) != _norm_attr(l):
                diffs.append((f, p, l))
        compared_per_device.append((des, compared))
        if missing:
            missing_per_device[des] = tuple(missing)

        if diffs:
            for f, p, l in diffs:
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"库内 {lcsc} 的 {f} = {l!r}",
                        actual=f"工程内 {f} = {p!r}",
                        detail=(
                            "值或封装与立创编号不自洽：可能是改了值/封装却沿用旧料号"
                            "（未重新选型），也可能是库属性已更新而工程未同步；需人工确认原因"
                        ),
                    )
                )
        elif compared == 0:
            notes.append(f"{des}（{lcsc}）：工程与库在 {fields} 上没有可比字段")

    ev_text = _reselection_evidence_text(
        scope_count=len(names),
        checkable_count=len(names) - len(notes),
        fields=fields,
        source=ev.source,
        cli_version=ev.cli_version,
        compared_per_device=compared_per_device,
        diff_count=len(violations),
        field_coverage=field_coverage,
        field_not_applicable=field_not_applicable,
        field_one_side=field_one_side,
        missing_per_device=missing_per_device,
    )
    if violations:
        return _fail(a, violations, ev_text)
    if notes:
        tail = f" …（共 {len(notes)} 条）" if len(notes) > 8 else ""
        return _unverifiable(a, "部分器件无法核对：" + "；".join(notes[:8]) + tail)
    if missing_per_device:
        return _unverifiable(a, _uncompared_field_message(missing_per_device))
    return _ok(a, ev_text)


# 供测试与文档引用：这些 kind 全部只读运行时证据，不依赖仓库里的网表文件。
PRODUCTION_KINDS = (
    "runtime_board_size",
    "runtime_component_count",
    "netlist_source_consistency",
    "led_matrix_connectivity",
    "pcb_pour_net",
    "manufacture_files_nonempty",
    "bom_quantity_matches_components",
    "key_part_present",
    "lcsc_coverage",
    "nets_all_routed",
    "pcb_drc_groups",
    "runtime_lcsc_reselection",
)

__all__ = ["PRODUCTION_KINDS", "Verdict"]
