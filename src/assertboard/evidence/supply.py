"""离线供应链快照（贴片库存 / 价格 / EOL 生命周期）的读取与校验。

为什么是「离线快照」而不是在线查询
----------------------------------
嘉立创 EDA 客户端 API 的 `LIB_Device.getByLcscIds` 返回的 `otherProperty`
不含库存、价格与生命周期字段，`lceda-pro doc api --search stock` 也无结果 ——
「贴片库有货」在客户端取证链路上没有可判定证据。要让这条要求从
UNVERIFIABLE 变成可判定，只能引入**工程外的数据来源**，并把它固化成随案例
归档、可复核的离线快照：

    supply-snapshot.json
    {
      "schema": 1,
      "captured_at": "2026-12-26T20:00:00+08:00",
      "source": "lcsc-web-export",
      "currency": "CNY",
      "parts": {
        "C3001172": {
          "mpn": "CH32V203C8T6",
          "stock": 15230,
          "lifecycle": "active",
          "unit_price": 4.20,
          "price_tiers": [{"qty": 1, "unit_price": 4.20}, {"qty": 100, "unit_price": 3.80}]
        }
      }
    }

纪律
----
- 快照缺失 / 格式无效 / 某个编号不在快照里 → 求值器一律 UNVERIFIABLE，绝不当作有货；
- 快照里的库存为负数、价格非有限数、生命周期取值未知 → 视为快照无效（UNVERIFIABLE）；
- 本模块只解析与校验，不联网、不判断板子是否合格（判定在求值器里）。
"""

from __future__ import annotations

import json
import math
from typing import Any

from ._snapshot_json import require_file_path, supported_schema, unique_fields

# 生命周期取值（统一小写比较）。eol / obsolete 表示停产或淘汰，nrnd 表示不推荐新设计。
LIFECYCLE_VALUES = ("active", "nrnd", "eol", "obsolete", "discontinued", "unknown")


class SnapshotError(ValueError):
    """快照不可读或格式无效（由求值器转成 UNVERIFIABLE）。"""


def parse_supply_float(token: str) -> float:
    """下溢与溢出一样交给逐料有限性校验，避免整份库存证据失效。"""
    value = float(token)
    if value == 0 and any(c.isdecimal() and int(c) for c in token.lower().partition("e")[0]):
        return math.nan
    return value


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_part(lcsc: str, part: Any) -> dict:
    if not isinstance(part, dict):
        raise SnapshotError(f"parts[{lcsc}] 必须是对象，实际为 {type(part).__name__}")
    if part.get("mpn") is not None and not isinstance(part["mpn"], str):
        raise SnapshotError(f"parts[{lcsc}].mpn 必须是字符串")
    stock = part.get("stock")
    if isinstance(stock, bool) or not isinstance(stock, int) or stock < 0:
        raise SnapshotError(f"parts[{lcsc}].stock 必须是非负整数，实际为 {stock!r}")
    lifecycle = part.get("lifecycle")
    if not isinstance(lifecycle, str) or lifecycle.strip().lower() not in LIFECYCLE_VALUES:
        raise SnapshotError(
            f"parts[{lcsc}].lifecycle 必须是 {list(LIFECYCLE_VALUES)} 之一，实际为 {lifecycle!r}"
        )
    unit_price = part.get("unit_price")
    if unit_price is not None and (not _finite_number(unit_price) or unit_price < 0):
        raise SnapshotError(f"parts[{lcsc}].unit_price 必须是非负有限数，实际为 {unit_price!r}")
    tiers = part.get("price_tiers")
    if tiers is not None:
        if not isinstance(tiers, list) or not tiers:
            raise SnapshotError(f"parts[{lcsc}].price_tiers 必须是非空数组")
        seen_qty: set[int] = set()
        for i, tier in enumerate(tiers):
            if not isinstance(tier, dict):
                raise SnapshotError(f"parts[{lcsc}].price_tiers[{i}] 必须是对象")
            qty = tier.get("qty")
            price = tier.get("unit_price")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                raise SnapshotError(f"parts[{lcsc}].price_tiers[{i}].qty 必须是正整数，实际为 {qty!r}")
            if not _finite_number(price) or price < 0:
                raise SnapshotError(
                    f"parts[{lcsc}].price_tiers[{i}].unit_price 必须是非负有限数，实际为 {price!r}"
                )
            if qty in seen_qty:
                raise SnapshotError(f"parts[{lcsc}].price_tiers 存在重复档位 qty={qty}")
            seen_qty.add(qty)
    if unit_price is None and not tiers:
        # 库存与生命周期仍可判；价格缺失只影响成本核算（由求值器按需降级 UNVERIFIABLE）
        pass
    moq = part.get("moq")
    if moq is not None and (isinstance(moq, bool) or not isinstance(moq, int) or moq < 1):
        raise SnapshotError(f"parts[{lcsc}].moq 必须是正整数，实际为 {moq!r}")
    lead = part.get("lead_time_days")
    if lead is not None and (isinstance(lead, bool) or not isinstance(lead, int) or lead < 0):
        raise SnapshotError(f"parts[{lcsc}].lead_time_days 必须是非负整数，实际为 {lead!r}")
    return part


def validate_supply_snapshot(data: Any, *, rejected: dict[str, str] | None = None,
                             bad_prices: dict[str, str] | None = None) -> dict:
    """默认严格校验。求值与摘要传入空字典，分别收集整条记录和仅报价无效的错误。"""
    if not isinstance(data, dict):
        raise SnapshotError(f"快照顶层必须是 JSON 对象，实际为 {type(data).__name__}")
    if not supported_schema(data.get("schema")):
        raise SnapshotError(f"不支持的快照 schema={data.get('schema')!r}（仅支持 1）")
    for key in ("captured_at", "source", "currency"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise SnapshotError(f"快照字段 {key} 必须是字符串")
    parts = data.get("parts")
    if not isinstance(parts, dict) or not parts:
        raise SnapshotError("快照缺少非空的 parts 对象（键为立创编号，如 C3001172）")
    seen: dict[str, str] = {}
    usable = {}
    for key, part in parts.items():
        if not isinstance(key, str) or not key.strip():
            raise SnapshotError("parts 的编号键必须是非空字符串")
        upper = key.strip().upper()
        if upper in seen:
            raise SnapshotError(f"parts 存在大小写重复的编号: {seen[upper]} / {key}")
        seen[upper] = key
        try:
            usable[key] = _validate_part(key, part)
        except SnapshotError as exc:
            if rejected is None:
                raise
            if bad_prices is not None and isinstance(part, dict) and ("price_tiers" in part or "unit_price" in part):
                # 不允许损坏的阶梯表退回单价。去掉全部报价后重验库存、型号和 MOQ。
                without_prices = {k: v for k, v in part.items() if k not in ("unit_price", "price_tiers")}
                try:
                    usable[key] = _validate_part(key, without_prices)
                except SnapshotError as remaining:
                    rejected[upper] = str(remaining)
                else:
                    bad_prices[upper] = str(exc)
                continue
            rejected[upper] = str(exc)
    if rejected or bad_prices:
        return {**data, "parts": usable}
    return data


def load_supply_snapshot(path: str, *, rejected: dict[str, str] | None = None,
                         bad_prices: dict[str, str] | None = None) -> dict:
    """读取并校验 supply-snapshot.json。"""
    path_str = require_file_path(path, SnapshotError, "快照文件")
    try:
        with open(path_str, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        raise SnapshotError(f"快照文件不存在: {path_str}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SnapshotError(f"快照文件不可读: {path_str}: {exc}") from None
    try:
        data = json.loads(text, object_pairs_hook=unique_fields, parse_float=parse_supply_float)
    except (ValueError, RecursionError) as exc:
        raise SnapshotError(f"快照不是合法 JSON: {path_str}: {exc}") from None
    return validate_supply_snapshot(data, rejected=rejected, bad_prices=bad_prices)


def part_lookup(snapshot: dict, lcsc: str) -> dict | None:
    """按立创编号查快照条目（大小写不敏感）；未收录返回 None。"""
    parts = snapshot.get("parts") if isinstance(snapshot, dict) else None
    if not isinstance(parts, dict):
        return None
    want = str(lcsc or "").strip().upper()
    for key, part in parts.items():
        if isinstance(key, str) and key.strip().upper() == want:
            return part if isinstance(part, dict) else None
    return None


def currency_row_conflicts(row: dict, currency: str) -> bool:
    """商品页和离线记录的显式币种必须全部与计价币种一致。"""
    return any(
        key in row and (not isinstance(row[key], str) or row[key].strip().upper() != currency)
        for key in ("currency", "currencyType")
    )


def has_currency_conflict(part: dict, currency: str, snapshot: dict | None = None) -> bool:
    """核对快照、型号及价格档位，保留独立的库存和生命周期证据。"""
    return any(
        currency_row_conflicts(row, currency)
        for row in (snapshot or {}, part, *(part.get("price_tiers") or []))
    )


def unit_price_at(part: dict, qty: int) -> float | None:
    """取指定采购数量下的单价；无可用价格返回 None。

    规则：有 price_tiers 时取「档位数量 ≤ qty」中档位数量最大的一档；若 qty 小于
    最小档位则按最小档位（起订量）计价。否则退回 unit_price。
    """
    if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
        return None
    tiers = part.get("price_tiers")
    if isinstance(tiers, list) and tiers:
        usable = [
            t
            for t in tiers
            if isinstance(t, dict)
            and not isinstance(t.get("qty"), bool)
            and isinstance(t.get("qty"), int)
            and t["qty"] >= 1
        ]
        if usable:
            usable.sort(key=lambda t: t["qty"])
            chosen = usable[0]
            for tier in usable:
                if tier["qty"] <= qty:
                    chosen = tier
                else:
                    break
            price = chosen.get("unit_price")
            return float(price) if _finite_number(price) else None
    price = part.get("unit_price")
    return float(price) if _finite_number(price) else None
