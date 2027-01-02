"""立创商城商品页 HTML → `supply-snapshot.json` 供应快照生产器。

边界与纪律（与 supply.py 一致）
------------------------------
- 默认**完全不联网**：输入是本地保存的商品页 HTML（`--html`）；
  只有调用方显式传 `fetch=True` / CLI 显式传 `--fetch` 时才访问
  `https://www.lcsc.com/product-detail/<C编号>.html`。
- 只读商品页内嵌的 `<script id="__NEXT_DATA__">` JSON（Next.js SSR 数据），
  不执行页面 JS、不猜页面脚本文本；解析不到结构化数据时明确报错，不伪造库存。
- 生命周期保守映射：只有明确识别为量产/正常的 `productCycle` 才映射为 `active`；
  未识别或缺失一律为 `unknown`（在默认 `allowed_lifecycle=["active"]` 下不被放行）。
- 货币不混算：一个快照只有单一 `currency`；混入不同币种（如 USD 与 CNY）直接报错。
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

from ._snapshot_json import unique_fields
from .supply import (
    SnapshotError,
    currency_row_conflicts,
    load_supply_snapshot,
    parse_supply_float,
    validate_supply_snapshot,
)

LCSC_CODE_RE = re.compile(r"^C\d{1,12}$")
MAX_HTML_BYTES = 16 * 1024 * 1024
DEFAULT_PRODUCT_URL = "https://www.lcsc.com/product-detail/{code}.html"

# productCycle 常见取值 → 快照生命周期（只把明确的 normal/active 视为可新设计使用）
_LIFECYCLE_EXACT = {
    "normal": "active",
    "active": "active",
    "mass_production": "active",
    "in_production": "active",
    "production": "active",
    "nrnd": "nrnd",
    "not_recommended": "nrnd",
    "not_recommended_for_new_design": "nrnd",
    "eol": "eol",
    "end_of_life": "eol",
    "last_time_buy": "eol",
    "obsolete": "obsolete",
    "discontinued": "discontinued",
    "off_shelf": "discontinued",
    "delisted": "discontinued",
    "stop_production": "discontinued",
}


def normalize_lcsc_code(code: str) -> str:
    c = str(code or "").strip().upper()
    if not LCSC_CODE_RE.match(c):
        raise SnapshotError(f"立创编号格式无效: {code!r}（应为形如 C25804 的 C+数字）")
    return c


def map_lcsc_lifecycle(raw: Any) -> str:
    """把 LCSC productCycle 保守映射到 supply.LIFECYCLE_VALUES。"""
    key = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _LIFECYCLE_EXACT.get(key, "unknown")


class _NextDataParser(HTMLParser):
    """只接受一个带明确 id 的数据脚本，忽略注释、其他脚本和 data-id。"""

    def __init__(self):
        super().__init__()
        self.collecting = False
        self.payload: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        ids = [v for k, v in attrs if k == "id"]
        if "__NEXT_DATA__" in ids:
            if self.payload is not None or len(ids) != 1:
                raise SnapshotError("商品页 __NEXT_DATA__ 脚本或 id 重复，无法确定来源")
            self.collecting = True
            self.payload = []

    def handle_data(self, data):
        if self.collecting and self.payload is not None:
            self.payload.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.collecting = False


def _extract_next_data(html: str) -> dict:
    if not isinstance(html, str) or not html.strip():
        raise SnapshotError("商品页 HTML 为空")
    parser = _NextDataParser()
    try:
        parser.feed(html)
        parser.close()
    except SnapshotError:
        raise
    except (AssertionError, ValueError) as exc:
        raise SnapshotError(f"商品页 __NEXT_DATA__ HTML 解析失败: {exc}") from None
    if parser.collecting or not parser.payload:
        raise SnapshotError("HTML 中未找到完整的 __NEXT_DATA__ 脚本（可能是验证页/非 LCSC 商品页）")
    try:
        data = json.loads("".join(parser.payload), object_pairs_hook=unique_fields, parse_float=parse_supply_float)
    except (ValueError, RecursionError) as exc:
        raise SnapshotError(f"__NEXT_DATA__ 不是合法 JSON: {exc}") from None
    if not isinstance(data, dict):
        raise SnapshotError("__NEXT_DATA__ 顶层不是 JSON 对象")
    return data


def _select_product(data: dict, expected: str | None) -> dict:
    """优先核对主商品。兼容其他页面布局时必须能唯一定位所需编号。"""
    props = data.get("props")
    page = props.get("pageProps") if isinstance(props, dict) else None
    if isinstance(page, dict) and "webData" in page:
        main = page["webData"]
        if not isinstance(main, dict) or "productCode" not in main:
            raise SnapshotError("页面主商品 webData 无效或缺少 productCode，无法核实库存与价格来源")
        code = normalize_lcsc_code(main["productCode"])
        if expected and code != expected:
            raise SnapshotError(f"页面主商品编号为 {code}，与要求的 {expected} 不一致")
        return main

    pending = [data]
    chosen = None
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            if "productCode" in node and ("productPriceList" in node or "stockNumber" in node):
                if not expected or str(node["productCode"]).strip().upper() == expected:
                    if chosen is not None:
                        raise SnapshotError("页面存在多个候选商品，无法唯一确定库存与价格来源")
                    chosen = node
            pending.extend(node.values())
    if chosen is None:
        raise SnapshotError(f"页面 __NEXT_DATA__ 未找到匹配的商品结构化数据（{expected or '未指定编号'}）")
    return chosen


def _to_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\s*\d+\s*", value):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _to_nonneg_price(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        s = value.strip()
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", s):
            return None
        try:
            value = parse_supply_float(s.replace(",", ""))
        except ValueError:
            return None
    if isinstance(value, (int, float)):
        try:
            fv = float(value)
        except OverflowError:
            return None
        if math.isfinite(fv) and fv >= 0:
            return fv
    return None


def _price_tiers(rows: Any, currency: str) -> list[dict]:
    """仅输出完整、无冲突的阶梯表，避免缺档后错误套用邻档价格。"""
    if not isinstance(rows, list):
        return []
    prices: dict[int, float] = {}
    keys = ("currencyPrice", "productPrice", "usdPrice") if currency == "USD" else ("currencyPrice", "productPrice")
    for row in rows:
        if not isinstance(row, dict):
            return []
        # 未标注的档位继承页面币种，显式声明不能在导出时被页面币种覆盖。
        if currency_row_conflicts(row, currency):
            return []
        qty = _to_nonneg_int(row.get("ladder"))
        if not qty:
            return []
        raw = next((row[k] for k in keys if row.get(k) is not None), None)
        price = _to_nonneg_price(raw)
        if price is None or (qty in prices and prices[qty] != price):
            return []
        prices[qty] = price
    return [{"qty": qty, "unit_price": prices[qty]} for qty in sorted(prices)]


def _require_currency(value: Any, source: str) -> str:
    code = value.strip().upper() if isinstance(value, str) else ""
    if code not in ("USD", "CNY", "HKD", "EUR", "JPY", "GBP"):
        raise SnapshotError(f"{source} 币种缺失或不支持，无法确认单价币种")
    return code


def parse_lcsc_product_html(
    html: str, expected_lcsc: str | None = None, source_url: str | None = None
) -> dict:
    """解析单页商品 HTML，返回 ``{"lcsc", "currency", "part", "source_url"}``。

    库存字段缺失时不伪造 0（避免制造假缺货），直接抛 ``SnapshotError``；
    页面 `productCode` 与 `expected_lcsc` 不一致时同样拒绝（防张冠李戴）。
    """
    data = _extract_next_data(html)
    expected = normalize_lcsc_code(expected_lcsc) if expected_lcsc else None
    chosen = _select_product(data, expected)

    lcsc = normalize_lcsc_code(str(chosen.get("productCode") or ""))
    model = chosen.get("productModel")
    if model is not None and not isinstance(model, str):
        raise SnapshotError(f"{lcsc}: productModel 必须是字符串，无法确认器件型号")
    # 只有主库存缺失时才使用分仓记录。非法主库存不能被另一字段掩盖。
    stock_key = "stockNumber" if chosen.get("stockNumber") is not None else "stockSz"
    stock = _to_nonneg_int(chosen.get(stock_key))
    if stock is None:
        raise SnapshotError(f"{lcsc}: {stock_key} 缺失或不是非负整数，无法确认库存")

    currency = _require_currency(chosen.get("currencyType"), f"{lcsc} 商品页 currencyType")

    # 主商品自身的币种声明冲突时，各档价格都无法可靠归属，库存仍可独立取证。
    tiers = [] if currency_row_conflicts(chosen, currency) else _price_tiers(
        chosen.get("productPriceList"), currency
    )

    part: dict[str, Any] = {
        "mpn": (model or "").strip(),
        "stock": stock,
        "lifecycle": map_lcsc_lifecycle(chosen.get("productCycle")),
    }
    if tiers:
        part["price_tiers"] = tiers
        part["unit_price"] = tiers[0]["unit_price"]
    if chosen.get("minBuyNumber") is not None:
        moq = _to_nonneg_int(chosen["minBuyNumber"])
        if not moq:
            raise SnapshotError(f"{lcsc}: minBuyNumber 必须是正整数，无法确认最小起订量")
        part["moq"] = moq
    stock_sz = _to_nonneg_int(chosen.get("stockSz"))
    if stock_sz is not None:
        part["stock_sz"] = stock_sz
    for src_key, dst_key in (
        ("brandNameEn", "brand"),
        ("productUnit", "product_unit"),
        ("minPacketUnit", "min_packet_unit"),
        ("pdfUrl", "pdf_url"),
    ):
        val = chosen.get(src_key)
        if isinstance(val, str) and val.strip():
            part[dst_key] = val.strip()
    if chosen.get("productCycle") is not None:
        part["lifecycle_raw"] = str(chosen.get("productCycle"))
    if chosen.get("hasThirdPartyStock") is True:
        part["has_third_party_stock"] = True

    # 写入前先校验单个 part 字段是否满足 supply.py 的严格约束
    validate_supply_snapshot({
        "schema": 1,
        "captured_at": "preview",
        "source": "preview",
        "currency": currency,
        "parts": {lcsc: part},
    })
    return {
        "lcsc": lcsc,
        "currency": currency,
        "part": part,
        "source_url": source_url or DEFAULT_PRODUCT_URL.format(code=lcsc),
    }


def fetch_lcsc_html(lcsc: str, timeout: float = 20.0) -> str:
    """联网抓取 LCSC 商品页 HTML（仅在调用方显式请求时执行）。"""
    code = normalize_lcsc_code(lcsc)
    if timeout <= 0:
        raise SnapshotError(f"timeout 必须为正数，实际为 {timeout}")
    url = DEFAULT_PRODUCT_URL.format(code=code)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AssertBoard-SupplySnapshot/1.0",
            "Accept-Language": "en-US,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_HTML_BYTES + 1)
    except (urllib.error.URLError, OSError) as exc:
        raise SnapshotError(f"抓取 {code} 商品页失败（{url}）: {exc}") from None
    if len(raw) > MAX_HTML_BYTES:
        raise SnapshotError(f"{code} 商品页 HTML 超过 {MAX_HTML_BYTES // (1024 * 1024)}MB 上限")
    return raw.decode("utf-8", "replace")


def build_supply_snapshot(
    parsed_items: list[dict],
    *,
    merge_path: str | None = None,
    captured_at: str | None = None,
) -> dict:
    """把若干 `parse_lcsc_product_html` 结果合并为一份经过严格校验的快照。

    同一批次仅合并内容一致的重复条目。提供 `merge_path` 时允许按编号刷新同型号数据，
    其余型号保留，合并后货币必须一致。
    """
    if not parsed_items and not merge_path:
        raise SnapshotError("没有任何已解析的商品条目，拒绝生成空快照")

    if merge_path:
        base = load_supply_snapshot(merge_path)
        currency = _require_currency(base.get("currency"), "原供应快照")
        if currency_row_conflicts(base, currency):
            raise SnapshotError("原供应快照 currencyType 与 currency 冲突或无效，拒绝合并")
        parts = dict(base["parts"])
    else:
        currency = _require_currency(parsed_items[0].get("currency"), "商品页")
        parts = {}

    existing = {key.strip().upper(): key for key in parts}
    updates: dict[str, dict] = {}
    for it in parsed_items:
        c = _require_currency(it.get("currency"), str(it.get("lcsc") or "商品页"))
        if currency_row_conflicts(it, c):
            raise SnapshotError(f"{it.get('lcsc')} 条目币种 currencyType 与 currency 冲突或无效")
        if c != currency:
            raise SnapshotError(
                f"{it.get('lcsc')} 币种 {c} 与快照币种 {currency} 不一致，不能混入同一快照"
            )
        code = normalize_lcsc_code(it.get("lcsc"))
        incoming = it.get("part")
        validate_supply_snapshot({"parts": {code: incoming}})
        if code in updates and updates[code] != incoming:
            raise SnapshotError(f"{code} 同批商品页数据冲突，请核对库存、型号与价格后只保留一份")
        updates[code] = dict(incoming)

    for code, incoming in updates.items():
        if code in existing:
            previous = parts.pop(existing[code])
            old_mpn = (previous.get("mpn") or "").strip()
            new_mpn = (incoming.get("mpn") or "").strip()
            if old_mpn and old_mpn != new_mpn:
                raise SnapshotError(
                    f"{code} 原快照型号 {old_mpn}，商品页型号 {new_mpn or '缺失'}，无法确认同一器件，拒绝合并"
                )
        parts[code] = incoming

    ts = captured_at or datetime.now().astimezone().isoformat(timespec="seconds")
    sources = sorted({str(it.get("source_url") or "") for it in parsed_items if it.get("source_url")})
    snapshot = {
        "schema": 1,
        "captured_at": ts,
        "source": "lcsc-product-page" if not sources else ("lcsc-product-page: " + sources[0] if len(sources) == 1 else "lcsc-product-page (multiple)"),
        "currency": currency,
        "parts": parts,
    }
    return validate_supply_snapshot(snapshot)
