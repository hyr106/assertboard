"""Shared decoding rules for offline evidence snapshots."""

from __future__ import annotations

from typing import Any


def unique_fields(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate keys at every depth before the decoder drops evidence."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"快照 JSON 字段重复: {key!r}")
        result[key] = value
    return result


def supported_schema(version: object) -> bool:
    # Legacy snapshots may omit the version. True and 1.0 compare equal to 1.
    return version is None or (type(version) is int and version == 1)
