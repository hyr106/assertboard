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
from typing import Any

from .supply import SnapshotError, load_supply_snapshot, validate_supply_snapshot

LCSC_CODE_RE = re.compile(r"^C\d{1,12}$")
_NEXT_DATA_RE = re.compile(
    r'<script\b[^>]*\bid=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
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


def _extract_next_data(html: str) -> dict:
    if not isinstance(html, str) or not html.strip():
        raise SnapshotError("商品页 HTML 为空")
    m = _NEXT_DATA_RE.search(html)
    if not m:
        raise SnapshotError("HTML 中未找到 __NEXT_DATA__ 脚本（可能是验证页/非 LCSC 商品页）")
    try:
        data = json.loads(m.group(1))
    except ValueError as exc:
        raise SnapshotError(f"__NEXT_DATA__ 不是合法 JSON: {exc}") from None
    if not isinstance(data, dict):
        raise SnapshotError("__NEXT_DATA__ 顶层不是 JSON 对象")
    return data


def _find_product_nodes(obj: Any, depth: int = 0, out: list[dict] | None = None) -> list[dict]:
    """递归定位同时含 productCode 与 productPriceList 的商品字典。"""
    if out is None:
        out = []
    if depth > 12 or len(out) >= 16:
        return out
    if isinstance(obj, dict):
        if "productCode" in obj and ("productPriceList" in obj or "stockNumber" in obj):
            out.append(obj)
            return out
        for v in obj.values():
            _find_product_nodes(v, depth + 1, out)
    elif isinstance(obj, list):
        for item in obj[:64]:
            _find_product_nodes(item, depth + 1, out)
    return out


def _to_nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\s*\d+\s*", value):
        return int(value.strip())
    return None


def _to_nonneg_price(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        if not re.fullmatch(r"\d+(?:\.\d+)?", s):
            return None
        try:
            value = float(s)
        except ValueError:
            return None
    if isinstance(value, (int, float)):
        fv = float(value)
        if math.isfinite(fv) and fv >= 0:
            return fv
    return None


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
    nodes = _find_product_nodes(data)
    if not nodes:
        raise SnapshotError("HTML 的 __NEXT_DATA__ 中未找到商品结构化数据（productCode/productPriceList）")

    expected = normalize_lcsc_code(expected_lcsc) if expected_lcsc else None
    chosen = nodes[0]
    if expected:
        matched = [n for n in nodes if str(n.get("productCode", "")).strip().upper() == expected]
        if not matched:
            got = str(chosen.get("productCode") or "未知")
            raise SnapshotError(f"页面商品编号为 {got}，与要求的 {expected} 不一致（拒绝写入错误快照）")
        chosen = matched[0]

    lcsc = normalize_lcsc_code(str(chosen.get("productCode") or ""))
    stock = _to_nonneg_int(chosen.get("stockNumber"))
    if stock is None:
        stock = _to_nonneg_int(chosen.get("stockSz"))
    if stock is None:
        raise SnapshotError(f"{lcsc}: 页面未给出可用的 stockNumber/stockSz，拒绝伪造库存")

    currency = _require_currency(chosen.get("currencyType"), f"{lcsc} 商品页 currencyType")

    tiers: list[dict] = []
    seen_qty: set[int] = set()
    raw_tiers = chosen.get("productPriceList")
    if isinstance(raw_tiers, list):
        for item in raw_tiers:
            if not isinstance(item, dict):
                continue
            qty = _to_nonneg_int(item.get("ladder"))
            if not qty or qty < 1 or qty in seen_qty:
                continue
            price = None
            for key in ("currencyPrice", "productPrice"):
                price = _to_nonneg_price(item.get(key))
                if price is not None:
                    break
            if price is None and "usdPrice" in item:
                if currency != "USD":
                    # 跳过单档会导致邻档价格误用，保留库存但不输出不完整的价格表。
                    tiers.clear()
                    break
                price = _to_nonneg_price(item["usdPrice"])
            if price is None:
                continue
            seen_qty.add(qty)
            tiers.append({"qty": qty, "unit_price": price})
    tiers.sort(key=lambda t: t["qty"])

    part: dict[str, Any] = {
        "mpn": str(chosen.get("productModel") or "").strip(),
        "stock": stock,
        "lifecycle": map_lcsc_lifecycle(chosen.get("productCycle")),
    }
    if tiers:
        part["price_tiers"] = tiers
        part["unit_price"] = tiers[0]["unit_price"]
    moq = _to_nonneg_int(chosen.get("minBuyNumber"))
    if moq and moq >= 1:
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

    若提供 `merge_path`（已存在的快照文件），在其基础上按立创编号覆盖/新增，
    其余型号保留；合并后货币必须一致。
    """
    if not parsed_items and not merge_path:
        raise SnapshotError("没有任何已解析的商品条目，拒绝生成空快照")

    if merge_path:
        base = load_supply_snapshot(merge_path)
        currency = _require_currency(base.get("currency"), "原供应快照")
        parts = dict(base["parts"])
    else:
        currency = _require_currency(parsed_items[0].get("currency"), "商品页")
        parts = {}

    for it in parsed_items:
        c = _require_currency(it.get("currency"), str(it.get("lcsc") or "商品页"))
        if c != currency:
            raise SnapshotError(
                f"{it.get('lcsc')} 币种 {c} 与快照币种 {currency} 不一致，不能混入同一快照"
            )
        parts[it["lcsc"]] = dict(it["part"])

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
