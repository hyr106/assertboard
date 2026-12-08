"""Shared parameter validation for inputs derived from explicit design intent."""

from __future__ import annotations

import math


def numeric_window(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    if any(type(v) not in (int, float) for v in value):
        return None
    low, high = value
    if any(type(v) is float and not math.isfinite(v) for v in value) or low > high:
        return None
    return low, high


def valid_rail_windows(rails: object) -> bool:
    return isinstance(rails, dict) and bool(rails) and all(
        isinstance(net, str) and bool(net.strip()) and numeric_window(window) is not None
        for net, window in rails.items()
    )


def thickness_window(value: object) -> tuple[float, float] | None:
    window = numeric_window(value)
    return window if window and window[0] > 0 else None


def valid_layer_ids(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(type(item) is int and item > 0 for item in value)


def approved_part_pairs(value: object) -> list[tuple[str, str]] | None:
    if not isinstance(value, list) or not value:
        return None
    pairs = []
    for entry in value:
        if not isinstance(entry, dict):
            return None
        mpn, footprint = entry.get("mpn"), entry.get("footprint_uuid")
        if not isinstance(mpn, str) or not mpn.strip() or not isinstance(footprint, str) or not footprint.strip():
            return None
        pairs.append((mpn.strip(), footprint.strip()))
    return list(dict.fromkeys(pairs))
