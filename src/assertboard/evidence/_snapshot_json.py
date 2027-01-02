"""Shared decoding rules for offline evidence snapshots."""

from __future__ import annotations

import os
from typing import Any


def require_file_path(path: object, error_cls: type[Exception], label: str) -> str:
    """Reject NUL bytes, non-str/bytes/int, and broken PathLike before open()."""
    if isinstance(path, (bool, int, bytes)) or not isinstance(path, (str, os.PathLike)):
        raise error_cls(f"{label}路径无效: {type(path).__name__}")
    try:
        raw = os.fspath(path)
    except (TypeError, ValueError) as exc:
        raise error_cls(f"{label}路径无效: {exc}") from None
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise error_cls(f"{label}路径无效（为空或含空字节）")
    return raw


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
