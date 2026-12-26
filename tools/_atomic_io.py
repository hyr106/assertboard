"""工具脚本共享的原子文本/JSON 写出助手。

与 `assertboard.cli._write_text_atomic` 同口径：同目录临时文件 → flush + fsync →
保留既有文件权限 → `os.replace` 原子替换；失败时保留原文件并清理临时文件。
统一使用 LF 换行（`newline="\\n"`），避免同一归档在 Windows / Linux 上写出不同字节。
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from typing import Any


def write_text_atomic(path: str | os.PathLike[str], text: str, *, newline: str = "\n") -> None:
    """原子写出 UTF-8 文本；父目录不存在时自动创建。"""
    target = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(target)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".ab-", suffix=".tmp", dir=directory)
    try:
        if os.path.exists(target):
            try:
                os.chmod(tmp, stat.S_IMODE(os.stat(target).st_mode))
            except OSError:
                pass
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json_atomic(
    path: str | os.PathLike[str],
    payload: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
) -> None:
    """按项目惯例（ensure_ascii=False, indent=2）原子写出 JSON 文本。"""
    write_text_atomic(path, json.dumps(payload, ensure_ascii=ensure_ascii, indent=indent))