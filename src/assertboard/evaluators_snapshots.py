"""器件离线快照类断言（第 141–144 类）：供应状态、降额、热余量、SPICE 工作点。

为什么单独一个模块
------------------
这四类断言判定的是「工程文件里没有、客户端 API 也取不到」的器件级事实：

- `lcsc_supply_status`  贴片库存 / 价格 / EOL 生命周期（离线快照 `supply-snapshot.json`）
- `component_derating`  电压/电流/功率应力是否满足降额限值（额定值可内联或取自手册快照）
- `thermal_margin`      结温估算 Tj = Ta + P·RθJA 是否在降额后的结温限值内
- `spice_operating_point` 离线 SPICE 工作点结果是否落在设计窗口内

它们只读 `ctx.netlist`（位号 → 立创编号）与随案例归档的离线快照文件，不联网、
不调用仿真器、不修改工程。判定纪律与既有运行时断言一致：

- 证据缺失（快照文件不存在、编号/字段未收录、设计位号不在网表里）一律 UNVERIFIABLE，
  绝不当作通过；
- 已能证明的违规（库存不足、停产、超降额、超温、超窗口）一律 FAIL 并给到定位信息；
- 快照格式错误一律 UNVERIFIABLE 并写明原因，不抛异常给引擎。
"""

from __future__ import annotations

import math
import ntpath
import os
from decimal import Context as DecimalContext
from decimal import Decimal, localcontext
from functools import wraps

from .assertion import Assertion, Result, Violation
from .evaluators import (
    Context,
    _error,
    _fail,
    _ok,
    _unverifiable,
    evaluator,
)
import re

from .evidence.datasheet import (
    DatasheetError,
    default_unit_for_key,
    field_value_as,
    load_datasheet_snapshot,
    lookup_field,
    normalize_package_name,
)
from .evidence.netlist import Component
from .evidence.spice import SpiceError, load_operating_point, lookup_signal
from .evidence.supply import SnapshotError, has_currency_conflict, load_supply_snapshot, part_lookup, unit_price_at
from .intent_params import snapshot_intent_error

DEFAULT_SUPPLY_SNAPSHOT = "supply-snapshot.json"
DEFAULT_DATASHEET_SNAPSHOT = "datasheet-snapshot.json"
DEFAULT_SPICE_SNAPSHOT = "spice-operating-point.json"


def _is_finite(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _fmt(value: float) -> str:
    """数值的紧凑显示：去掉无意义的尾随 0。"""
    return f"{value:g}"


def _snapshot_path(ctx: Context, params: dict, key: str, default: str) -> str:
    raw = params.get(key, default)
    rel = raw if isinstance(raw, str) and raw.strip() else default
    return rel if os.path.isabs(rel) else os.path.join(ctx.case_dir, rel)


def _snapshot_label(path: str) -> str:
    """仅缩短报告中的本机和共享目录，保持实际读取路径不变。"""
    path = path.strip()
    if path.startswith(("/", "\\")) or ntpath.splitdrive(path)[0]:
        return ntpath.basename(path) or "（外部文件）"
    return path


def _snapshot_error(exc: Exception, path: str) -> str:
    # 加载器会附带实际路径，系统异常还可能包含同一路径的 repr。
    label = _snapshot_label(path)
    return str(exc).replace(repr(path), repr(label)).replace(path, label)


def _custom_datasheet_note(path: str) -> str:
    if path == DEFAULT_DATASHEET_SNAPSHOT:
        return ""
    return f"；指定手册快照：{_snapshot_label(path)}"


def _device_index(ctx: Context) -> dict[str, list[Component]]:
    """Use the same uniqueness rule as netlist_designators_valid, retaining collisions."""
    index: dict[str, list[Component]] = {}
    for comp in ctx.netlist.components.values():
        key = (comp.designator or "").strip().upper()
        index.setdefault(key, []).append(comp)
    return index


def _device_problem(designator: str, matches: list[Component]) -> str:
    if not matches:
        return f"网表里没有位号 {designator}"
    if not designator or "?" in designator:
        return f"位号 {designator} 尚未完成编号"
    if len(matches) > 1:
        return f"网表位号 {designator} 重复 {len(matches)} 次，无法唯一定位器件"
    return ""


_FP_PKG_RE = re.compile(
    r"(?<![A-Z0-9])(?:"
    r"(?P<body>(?:SOT|SOD|TO|SOIC|SO|QFN|DFN|SOP|ESOP|TSOP|TSSOP|MSOP|LQFP|QFP|BGA|LGA)[- ]?\d+[A-Z]*)"
    r"(?:-(?P<pins>\d+))?|"
    r"(?:LED|R|C|L|D|FB)?(?P<size>\d{4,5})"
    r")(?![A-Z0-9]|-\d)",
    re.I,
)


def _package_tokens(text: str) -> set[str]:
    """Keep package families and pin suffixes distinct from library decorations."""
    if normalize_package_name(text) == "SO8":
        return {"SO8"}
    tokens = set()
    for match in _FP_PKG_RE.finditer(text):
        body = normalize_package_name(match["body"] or match["size"])
        # SOT-23-5 must not collapse into either SOT-23 or SOT-235.
        tokens.add(body + ("-" + match["pins"] if match["pins"] else ""))
    return tokens


def _mpn_problem(comp: Component, lcsc: str, entry: dict) -> str:
    """供应与手册快照使用相同的型号匹配规则。"""
    mpn = (entry.get("mpn") or "").strip()
    if mpn:
        actual = (comp.manufacturer_part or "").strip()
        if mpn != actual:
            return (
                f"快照 {lcsc} 的 MPN 为 {mpn}，位号 {comp.designator} 的网表 Manufacturer Part "
                f"为 {actual or '缺失'}，无法确认器件型号，请核对立创编号和快照"
            )
    return ""


def _snapshot_identity_problem(comp: Component, snapshot: dict, lcsc: str) -> str:
    """读取额定值前，逐项核对手册声明的制造商型号和封装。"""
    parts = snapshot.get("parts") if isinstance(snapshot, dict) else {}
    entry = parts.get(str(lcsc or "").strip().upper()) if isinstance(parts, dict) else None
    if entry and entry.get("source_error"):
        return f"数据手册快照记录格式无效：{entry['source_error']}"
    issue = _mpn_problem(comp, lcsc, entry or {})
    if issue:
        return issue
    snap_pkg = str((entry or {}).get("package") or "").strip()
    if not snap_pkg:
        return ""
    sf = str(getattr(comp, "supplier_footprint", "") or "").strip()
    fn = str(getattr(comp, "footprint_name", "") or "").strip()
    target = _package_tokens(snap_pkg)
    found = _package_tokens(sf) | _package_tokens(fn)
    if len(target) == 1 and found == target:
        return ""
    problem = "封装不一致" if target and found else "封装证据缺失或无法识别"
    return (
        f"快照 {lcsc} 参数对应封装 {snap_pkg}，位号 {comp.designator} 的网表封装核对未通过"
        f"（Supplier Footprint={sf or '空'}，FootprintName={fn or '空'}），{problem}，拒绝混用额定值"
    )


def _netlist_ready(a: Assertion, ctx: Context):
    """网表不可用时返回 ERROR 结果，否则返回 None。"""
    err = getattr(ctx, "netlist_error", "")
    if err:
        return _error(a, f"网表不可用，无法核对位号/立创编号：{err}")
    if not ctx.netlist.components:
        return _unverifiable(a, "网表里没有器件，无法核对")
    return None


# --------------------------------------------------------------------------
# 141. 立创供应状态（库存 / 价格 / EOL 生命周期）
# --------------------------------------------------------------------------


def _isolated_decimal(fn):
    """隔离宿主的精度、舍入、异常陷阱及标志位。"""
    @wraps(fn)
    def run(a: Assertion, ctx: Context) -> Result:
        # 覆盖两个有限浮点数相乘后与另一乘积相减的十进制位跨度。
        with localcontext(DecimalContext(prec=1400)):
            return fn(a, ctx)

    return run


@evaluator("lcsc_supply_status")
@_isolated_decimal
def eval_lcsc_supply_status(a: Assertion, ctx: Context) -> Result:
    """基于离线快照判定贴片器件的库存、生命周期与 BOM 成本是否满足要求。

    params:
      snapshot            离线快照路径（相对案例目录），默认 "supply-snapshot.json"
      boards              需求板数（正整数，默认 1），采购量 = max(位号数 × boards, MOQ)
      allowed_lifecycle   允许的生命周期数组（默认 ["active"]），如 ["active", "nrnd"]
      ignore_designators  豁免位号数组（不参与核对）
      max_total_cost      整板 BOM 成本上限（快照货币单位）；需快照给出单价
    """
    problem = snapshot_intent_error(a.kind, a.params)
    if problem:
        return _error(a, problem)
    nl_error = _netlist_ready(a, ctx)
    if nl_error is not None:
        return nl_error

    params = a.params
    snapshot_rel = _snapshot_label(params.get("snapshot", DEFAULT_SUPPLY_SNAPSHOT))
    snapshot_path = _snapshot_path(ctx, params, "snapshot", DEFAULT_SUPPLY_SNAPSHOT)
    if not os.path.isfile(snapshot_path):
        return _unverifiable(
            a,
            f"缺少离线供应快照 {snapshot_rel}（库存/价格/EOL 数据不在客户端 API 里，"
            "必须随案例归档快照）；证据缺失不判为有货",
        )
    rejected: dict[str, str] = {}
    bad_prices: dict[str, str] = {}
    try:
        snapshot = load_supply_snapshot(snapshot_path, rejected=rejected, bad_prices=bad_prices)
    except SnapshotError as exc:
        return _unverifiable(a, f"供应快照 {snapshot_rel} 格式无效：{_snapshot_error(exc, snapshot_path)}")

    boards = params.get("boards", 1)
    ignore = {str(x) for x in (params.get("ignore_designators") or [])}
    allowed = {str(x).strip().lower() for x in params.get("allowed_lifecycle", ["active"])}
    max_total_cost = params.get("max_total_cost")
    currency = (snapshot.get("currency") or "").strip().upper()

    by_lcsc: dict[str, list[str]] = {}
    missing_lcsc: list[str] = []
    index = _device_index(ctx)
    gaps: list[str] = []
    missing_designators = len(index.pop("", []))
    if missing_designators:
        gaps.append(f"缺位号器件 {missing_designators} 个")
    for key, matches in index.items():
        if all(c.designator.strip() in ignore for c in matches):
            continue
        issue = _device_problem(key, matches)
        if issue:
            gaps.append(issue)
            continue
        comp = matches[0]
        des = comp.designator.strip()
        # Match part_lookup's identity rule before counting stock or selecting a price tier.
        lcsc = str(getattr(comp, "supplier_part", "") or "").strip().upper()
        if not lcsc:
            missing_lcsc.append(des)
            continue
        by_lcsc.setdefault(lcsc, []).append(des)
    for des_list in by_lcsc.values():
        des_list.sort()
    missing_lcsc.sort()
    if not by_lcsc and not missing_lcsc and not gaps:
        return _unverifiable(a, "全部位号均已豁免，没有可核对的供应需求")

    violations: list[Violation] = []
    for des in missing_lcsc:
        violations.append(
            Violation(
                designator=des,
                expected="有立创编号（用于核对库存/生命周期/价格）",
                actual="编号为空",
                detail="无立创编号的器件无法核对贴片库存与生命周期",
            )
        )

    missing_in_snapshot: list[str] = []
    invalid_records: list[str] = []
    missing_price: list[str] = []
    currency_conflicts: list[str] = []
    moq_adjustments: list[str] = []
    total_cost = Decimal(0)
    has_known_price = False
    for lcsc in sorted(by_lcsc):
        des_list = by_lcsc[lcsc]
        part = part_lookup(snapshot, lcsc)
        if part is None:
            if lcsc in rejected:
                invalid_records.append(f"{lcsc}({','.join(des_list)}): {rejected[lcsc]}")
                continue
            missing_in_snapshot.append(f"{lcsc}({','.join(des_list)})")
            continue
        confirmed = []
        for des in des_list:
            issue = _mpn_problem(index[des.upper()][0], lcsc, part)
            if issue:
                gaps.append(issue)
            else:
                confirmed.append(des)
        if not confirmed:
            continue
        # 已核实的最低需求仍可证明缺货。型号有缺口时下方不作整板预算判定。
        des_list = confirmed
        label = ",".join(des_list)
        demand = len(des_list) * boards
        need = max(demand, part.get("moq") or 1)
        basis = f"{len(des_list)} 个位号 × {boards} 块板"
        if need > demand:
            basis += f" = {demand}，MOQ {need}"
            moq_adjustments.append(f"{lcsc} 用量 {demand}，按 MOQ 采购 {need}")
        stock = part["stock"]
        if stock < need:
            violations.append(
                Violation(
                    designator=label,
                    expected=f"贴片库存 ≥ {need}（{basis}）",
                    actual=f"库存 {stock}",
                    detail=f"{lcsc} 库存不足，投产会缺料",
                )
            )
        lifecycle = str(part.get("lifecycle", "")).strip().lower()
        if lifecycle not in allowed:
            violations.append(
                Violation(
                    designator=label,
                    expected=f"生命周期 ∈ {sorted(allowed)}",
                    actual=lifecycle or "unknown",
                    detail=f"{lcsc} 生命周期不在允许范围内（EOL/NRND 等需显式确认）",
                )
            )
        if max_total_cost is None:
            continue
        # 手工快照也可能给型号或价格档位另标币种，不能把异币价格直接相加。
        if has_currency_conflict(part, currency, snapshot):
            currency_conflicts.append(lcsc)
            continue
        price = unit_price_at(part, need)
        if price is None:
            missing_price.append(f"{lcsc}（报价格式无效: {bad_prices[lcsc]}）" if lcsc in bad_prices else lcsc)
        else:
            # 阶梯单价常小于一分，按原始十进制精度累加，显示精度不参与预算判定。
            total_cost += Decimal(str(price)) * need
            has_known_price = True

    cost_note = ""
    if max_total_cost is not None:
        if not currency:
            gaps.append("供应快照未声明预算币种 currency")
        if not math.isfinite(total_cost):
            gaps.append("BOM 总成本计算溢出（非有限数），无法核算预算")
        elif gaps or missing_lcsc or (currency_conflicts and not has_known_price):
            # Unknown quantities can change the applicable price tier for a known part.
            cost_note = "；采购证据不完整，无法确定 BOM 成本"
        else:
            # 异币报价未计入小计，不能抵消其他编号已证实的超支。
            partial = bool(missing_price or missing_in_snapshot or invalid_records or currency_conflicts)
            budget = Decimal(str(max_total_cost))
            actual = ("至少 " if partial else "") + _decimal_text(total_cost)
            cost_note = f"；BOM 成本 {actual} {currency}"
            if total_cost > budget:
                cost_note += f" > 上限 {budget:f}"
                violations.append(
                    Violation(
                        expected=f"BOM 总成本 ≤ {budget:f}（{currency}）",
                        actual=actual,
                        detail=f"按快照单价与 {boards} 块板的采购量核算",
                    )
                )
            elif partial:
                cost_note += "，总额待核实"
            else:
                cost_note += f" ≤ 上限 {budget:f}"
        if currency_conflicts:
            gaps.append("型号或阶梯价币种与快照不一致或无效: " + ", ".join(currency_conflicts))

    meta_bits = []
    if snapshot.get("captured_at"):
        meta_bits.append(f"截取 {snapshot['captured_at']}")
    if snapshot.get("source"):
        meta_bits.append(f"来源 {_snapshot_label(snapshot['source'])}")
    meta = ("（" + "，".join(meta_bits) + "）") if meta_bits else ""
    evidence = (
        f"供应快照 {snapshot_rel}{meta}：核对 {len(by_lcsc)} 个唯一编号 / "
        f"{sum(len(v) for v in by_lcsc.values())} 个位号；缺编号 {len(missing_lcsc)}，"
        f"快照未覆盖 {len(missing_in_snapshot)}，违规 {len(violations)}{cost_note}"
    )

    if moq_adjustments:
        evidence += "；" + "；".join(moq_adjustments)
    if missing_lcsc:
        gaps.append("缺编号位号: " + ", ".join(missing_lcsc))
    if missing_in_snapshot:
        gaps.append("快照未覆盖: " + ", ".join(missing_in_snapshot))
    if invalid_records:
        gaps.append("供应记录格式无效: " + "；".join(invalid_records))
    if max_total_cost is not None and missing_price:
        gaps.append("缺单价编号: " + ", ".join(missing_price))
    gap_note = ("；" + "；".join(gaps)) if gaps else ""

    if violations:
        return _fail(a, violations, evidence + gap_note)
    if gaps:
        return _unverifiable(a, evidence + gap_note + " —— 证据不完整，不判为全部有货")
    return _ok(a, evidence)


# --------------------------------------------------------------------------
# 142. 器件降额核对
# --------------------------------------------------------------------------


@evaluator("component_derating")
@_isolated_decimal
def eval_component_derating(a: Assertion, ctx: Context) -> Result:
    """逐项核对器件工作应力 ≤ 额定值 × 降额系数。

    params:
      checks    必填。每项 {designator, stress?, applied, rated? | rated_key?, limit_ratio?}
                - applied：实际工作应力（最坏工况，来自设计分析/计算）
                - rated：绝对最大额定值；缺省时用 rated_key 从数据手册快照取
                - rated_key：如 "vds_max" / "pd_max" / "tj_max"
                - limit_ratio：降额系数，默认 0.8（即应力不得超过额定值的 80%）
      snapshot  数据手册快照路径（相对案例目录），默认 "datasheet-snapshot.json"
    """
    problem = snapshot_intent_error(a.kind, a.params)
    if problem:
        return _error(a, problem)
    nl_error = _netlist_ready(a, ctx)
    if nl_error is not None:
        return nl_error

    params = a.params
    checks = params["checks"]
    snapshot_rel = _snapshot_label(params.get("snapshot", DEFAULT_DATASHEET_SNAPSHOT))
    snapshot_path = _snapshot_path(ctx, params, "snapshot", DEFAULT_DATASHEET_SNAPSHOT)
    needs_snapshot = any("rated" not in c or c.get("rated") is None for c in checks)
    snapshot: dict | None = None
    snapshot_problem = ""
    if needs_snapshot:
        if not os.path.isfile(snapshot_path):
            snapshot_problem = f"缺少数据手册快照 {snapshot_rel}（rated_key 无法取值）"
        else:
            try:
                snapshot = load_datasheet_snapshot(snapshot_path, isolate_bad_sources=True)
            except DatasheetError as exc:
                snapshot_problem = f"数据手册快照 {snapshot_rel} 格式无效：{_snapshot_error(exc, snapshot_path)}"

    violations: list[Violation] = []
    unverified: list[str] = []
    passed = 0
    index = _device_index(ctx)
    for check in checks:
        des = str(check.get("designator", "")).strip()
        stress = str(check.get("stress") or "stress").strip()
        matches = index.get(des.upper(), [])
        issue = _device_problem(des, matches)
        if issue:
            unverified.append(f"{des}.{stress}: {issue}")
            continue
        comp = matches[0]
        des = comp.designator.strip()
        applied = float(check["applied"])
        ratio = float(check.get("limit_ratio", 0.8))
        rated_raw = check.get("rated")
        rated: float | None
        source = "内联额定值"
        if rated_raw is not None:
            rated = float(rated_raw)
        else:
            if snapshot is None:
                unverified.append(f"{des}.{stress}: {snapshot_problem}")
                continue
            lcsc = (comp.supplier_part or "").strip()
            if not lcsc:
                unverified.append(f"{des}.{stress}: 位号 {des} 没有立创编号，无法从手册快照取额定值")
                continue
            identity_problem = _snapshot_identity_problem(comp, snapshot, lcsc)
            if identity_problem:
                unverified.append(f"{des}.{stress}: {identity_problem}")
                continue
            key = str(check.get("rated_key") or "").strip().lower()
            field = lookup_field(snapshot, lcsc, key)
            if field is None:
                unverified.append(f"{des}.{stress}: 数据手册快照里没有 {lcsc} 的字段 {key}")
                continue
            exp_unit = default_unit_for_key(key) or str(field.get("unit") or "")
            rated_val, unit_err = field_value_as(field, exp_unit)
            if unit_err or rated_val is None:
                unverified.append(f"{des}.{stress}: {lcsc}.{key} {unit_err or '数值无效'}")
                continue
            if rated_val <= 0:
                unverified.append(f"{des}.{stress}: {lcsc}.{key} 额定值须为正数，请核对手册")
                continue
            rated = rated_val
            unit_note = (
                f"（原单位 {field.get('unit')} 已换算为 {exp_unit}）"
                if field.get("unit") and exp_unit and field.get("unit") != exp_unit else ""
            )
            source = f"手册快照 {lcsc}.{key}{unit_note}"
        # 不给不同物理量统一添加绝对容差，避免掩盖纳安级超限。
        limit = Decimal(str(rated)) * Decimal(str(ratio))
        if Decimal(str(applied)) > limit:
            over_abs = applied > rated
            limit_text = format(limit.normalize(), "f" if limit >= 1 else "g")
            violations.append(
                Violation(
                    designator=des,
                    expected=f"{stress} ≤ {limit_text}（额定 {rated} × {ratio}）",
                    actual=f"{stress}={applied}",
                    detail=(
                        f"超过绝对最大额定值（{source}）"
                        if over_abs
                        else f"超过降额限值，降额系数 {_fmt(ratio)}（{source}）"
                    ),
                )
            )
        else:
            passed += 1

    evidence = (
        f"降额核对 {len(checks)} 项：合规 {passed}，违规 {len(violations)}，"
        f"无法核对 {len(unverified)}"
    )
    if snapshot is not None:
        evidence += _custom_datasheet_note(params.get("snapshot", DEFAULT_DATASHEET_SNAPSHOT))
    if violations:
        if unverified:
            evidence += "；另有无法核对项：" + "；".join(unverified)
        return _fail(a, violations, evidence)
    if unverified:
        return _unverifiable(a, evidence + "：" + "；".join(unverified))
    return _ok(a, evidence)


# --------------------------------------------------------------------------
# 143. 热余量（结温估算）
# --------------------------------------------------------------------------


def _decimal_text(value: Decimal) -> str:
    """金额和温度至少保留两位小数，避免掩盖临界差异。"""
    if not value:
        return "0.00"
    rounded = format(value, ".2f")
    return rounded if Decimal(rounded) == value else format(value.normalize(), "f")


@evaluator("thermal_margin")
@_isolated_decimal
def eval_thermal_margin(a: Assertion, ctx: Context) -> Result:
    """按 Tj = Ta + P × RθJA 估算结温，核对是否在降额后的结温限值内。

    params:
      designator    必填。器件位号
      power_w       必填。器件耗散功率（W，≥ 0）
      ambient_c     必填。环境温度（°C）
      r_theta_ja    选填。结到环境热阻（°C/W）；缺省用 r_theta_key 从手册快照取
      r_theta_key   选填。手册快照字段名，默认 "r_theta_ja"
      tj_max        选填。最高结温（°C）；缺省用 tj_max_key 从手册快照取
      tj_max_key    选填。手册快照字段名，默认 "tj_max"
      limit_ratio   选填。结温降额系数（0, 1]，默认 0.8
      snapshot      数据手册快照路径（相对案例目录），默认 "datasheet-snapshot.json"
    """
    problem = snapshot_intent_error(a.kind, a.params)
    if problem:
        return _error(a, problem)
    nl_error = _netlist_ready(a, ctx)
    if nl_error is not None:
        return nl_error

    params = a.params
    des = params["designator"].strip()
    matches = _device_index(ctx).get(des.upper(), [])
    issue = _device_problem(des, matches)
    if issue:
        return _unverifiable(a, issue)
    comp = matches[0]
    des = comp.designator.strip()
    power = float(params["power_w"])
    ambient = float(params["ambient_c"])
    ratio = float(params.get("limit_ratio", 0.8))
    snapshot_rel = _snapshot_label(params.get("snapshot", DEFAULT_DATASHEET_SNAPSHOT))

    r_theta = params.get("r_theta_ja")
    tj_max = params.get("tj_max")
    source_bits: list[str] = []
    file_note = ""
    if r_theta is not None and tj_max is not None:
        r_theta = float(r_theta)
        tj_max = float(tj_max)
        source = "内联热参数"
    else:
        lcsc = (comp.supplier_part or "").strip()
        if not lcsc:
            return _unverifiable(a, f"位号 {des} 没有立创编号，无法从数据手册快照取热参数")
        snapshot_path = _snapshot_path(ctx, params, "snapshot", DEFAULT_DATASHEET_SNAPSHOT)
        if not os.path.isfile(snapshot_path):
            return _unverifiable(
                a,
                f"缺少数据手册快照 {snapshot_rel}，无法取得 {des} 的热阻/最高结温；证据缺失不判为通过",
            )
        try:
            snapshot = load_datasheet_snapshot(snapshot_path, isolate_bad_sources=True)
        except DatasheetError as exc:
            return _unverifiable(a, f"数据手册快照 {snapshot_rel} 格式无效：{_snapshot_error(exc, snapshot_path)}")
        file_note = _custom_datasheet_note(params.get("snapshot", DEFAULT_DATASHEET_SNAPSHOT))
        identity_problem = _snapshot_identity_problem(comp, snapshot, lcsc)
        if identity_problem:
            return _unverifiable(a, identity_problem + file_note)
        if r_theta is None:
            key = str(params.get("r_theta_key") or "r_theta_ja").strip().lower()
            field = lookup_field(snapshot, lcsc, key)
            if field is None:
                return _unverifiable(a, f"数据手册快照里没有 {lcsc} 的热阻字段 {key}{file_note}")
            r_val, r_err = field_value_as(field, "°C/W")
            if r_err or r_val is None:
                return _unverifiable(a, f"数据手册快照 {lcsc}.{key} 不可用：{r_err or '数值无效'}{file_note}")
            r_theta = r_val
            conv = f"（由 {field.get('unit')} 换算为 °C/W）" if field.get("unit") and field.get("unit") != "°C/W" else ""
            source_bits.append(f"RθJA 取自 {lcsc}.{key}{conv}")
        else:
            r_theta = float(r_theta)
        if tj_max is None:
            key = str(params.get("tj_max_key") or "tj_max").strip().lower()
            field = lookup_field(snapshot, lcsc, key)
            if field is None:
                return _unverifiable(a, f"数据手册快照里没有 {lcsc} 的最高结温字段 {key}{file_note}")
            t_val, t_err = field_value_as(field, "°C")
            if t_err or t_val is None:
                return _unverifiable(a, f"数据手册快照 {lcsc}.{key} 不可用：{t_err or '数值无效'}{file_note}")
            tj_max = t_val
            source_bits.append(f"Tj,max 取自 {lcsc}.{key}")
        else:
            tj_max = float(tj_max)
        source = "；".join(source_bits) if source_bits else "混合来源（内联 + 手册快照）"
        source += file_note

    if r_theta <= 0 or tj_max <= 0:
        return _unverifiable(
            a, f"热参数无效（RθJA={_fmt(r_theta)}，Tj,max={_fmt(tj_max)}），无法判定{file_note}"
        )
    ta, watts, theta, maximum, factor = (Decimal(str(v)) for v in (ambient, power, r_theta, tj_max, ratio))
    tj = ta + watts * theta
    limit = maximum * factor
    margin = limit - tj
    if not all(math.isfinite(v) for v in (tj, limit, margin)):
        return _unverifiable(a, f"位号 {des} 热核算数值溢出，请核对输入量级与单位（{source}）")
    actual = f"Tj={_decimal_text(tj)}°C"
    threshold = f"{_decimal_text(limit)}°C（{maximum:g}°C × {factor:g}）"
    evidence = (
        f"热核算 {des}：Ta={ta:g}°C + P={watts:g}W × RθJA={theta:g}°C/W "
        f"→ {actual}；限值 {threshold}，余量 {_decimal_text(margin)}°C（{source}）"
    )
    if tj > limit:
        detail = "超过最高结温 Tj,max" if tj > maximum else f"超过降额后的结温限值（降额系数 {factor:g}）"
        return _fail(
            a,
            [
                Violation(
                    designator=des,
                    expected=f"Tj ≤ {threshold}",
                    actual=actual,
                    detail=detail,
                )
            ],
            evidence,
        )
    return _ok(a, evidence)


# --------------------------------------------------------------------------
# 144. SPICE 工作点核对
# --------------------------------------------------------------------------


def _spice_number(value: float) -> str:
    """Keep enough digits to distinguish the measured value from a nearby limit."""
    return str(value).removesuffix(".0")


@evaluator("spice_operating_point")
def eval_spice_operating_point(a: Assertion, ctx: Context) -> Result:
    """核对离线 SPICE 工作点快照中的节点电压 / 支路电流是否落在设计窗口内。

    params:
      snapshot  工作点快照路径（相对案例目录），默认 "spice-operating-point.json"；
                内容可为 JSON 快照，或 ngspice 批处理输出的 Node/Source 表格文本
      checks    必填。每项 {kind: "node"|"current", name, min?, max?}；
                min/max 至少给一个，单位分别为 V / A

    判定：能读到的信号若越界 → FAIL（即使此外有信号缺失）；无越界但有信号缺失或
    全部无法核对 → UNVERIFIABLE；全部在窗口内 → PASS。
    """
    problem = snapshot_intent_error(a.kind, a.params)
    if problem:
        return _error(a, problem)

    params = a.params
    snapshot_rel = _snapshot_label(params.get("snapshot", DEFAULT_SPICE_SNAPSHOT))
    snapshot_path = _snapshot_path(ctx, params, "snapshot", DEFAULT_SPICE_SNAPSHOT)
    if not os.path.isfile(snapshot_path):
        return _unverifiable(
            a,
            f"缺少 SPICE 工作点快照 {snapshot_rel}；引擎不直接运行仿真器，"
            "必须先导出工作点结果并随案例归档，证据缺失不判为通过",
        )
    try:
        result = load_operating_point(snapshot_path)
    except SpiceError as exc:
        return _unverifiable(a, f"SPICE 工作点快照 {snapshot_rel} 格式无效：{_snapshot_error(exc, snapshot_path)}")

    violations: list[Violation] = []
    unverified: list[str] = []
    matched: list[str] = []
    for check in params["checks"]:
        kind = str(check["kind"]).strip().lower()
        name = str(check["name"]).strip()
        low = check.get("min")
        high = check.get("max")
        value = lookup_signal(result, kind, name)
        unit = "V" if kind == "node" else "A"
        label = f"{'节点' if kind == 'node' else '支路'} {name}"
        if value is None:
            unverified.append(f"{label}（结果中无此{'节点' if kind == 'node' else '支路'}）")
            continue
        window_bits = []
        if low is not None:
            window_bits.append(f"≥ {_spice_number(low)}")
        if high is not None:
            window_bits.append(f"≤ {_spice_number(high)}")
        window = " 且 ".join(window_bits) + f" {unit}"
        # Both operands are input values. The design window already defines the tolerance.
        bad_low = low is not None and value < low
        bad_high = high is not None and value > high
        if bad_low or bad_high:
            violations.append(
                Violation(
                    designator=name if kind == "node" else "",
                    net=name if kind == "node" else "",
                    expected=f"{label} ∈ [{_spice_number(low) if low is not None else '-∞'}, "
                             f"{_spice_number(high) if high is not None else '+∞'}] {unit}",
                    actual=f"{_spice_number(value)} {unit}",
                    detail="SPICE 工作点偏离设计窗口",
                )
            )
        else:
            matched.append(f"{name}={_spice_number(value)} {unit}（要求 {window}）")

    meta_bits = []
    if result.get("simulator"):
        meta_bits.append(str(result["simulator"]))
    if result.get("netlist"):
        meta_bits.append(f"netlist={_snapshot_label(result['netlist'])}")
    meta = ("（" + "，".join(meta_bits) + "）") if meta_bits else ""
    evidence = (
        f"SPICE 工作点 {snapshot_rel}{meta}：核对 {len(params['checks'])} 项，"
        f"命中窗口 {len(matched)}，违规 {len(violations)}，无法核对 {len(unverified)}"
    )
    if violations:
        if unverified:
            evidence += "；另有无法核对项：" + "；".join(unverified)
        return _fail(a, violations, evidence)
    if unverified:
        return _unverifiable(a, evidence + "：" + "；".join(unverified))
    return _ok(a, evidence + "；" + "；".join(matched[:8]))


SNAPSHOT_KINDS = (
    "lcsc_supply_status",
    "component_derating",
    "thermal_margin",
    "spice_operating_point",
)

__all__ = ["SNAPSHOT_KINDS"]
