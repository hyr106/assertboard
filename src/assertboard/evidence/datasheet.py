"""数据手册 PDF 的离线文本抽取与关键参数解析（纯标准库，不联网）。

为什么自己写一个最小 PDF 抽取器
--------------------------------
AssertBoard 的承诺是「零第三方依赖、离线可复核」。数据手册核对（降额、热预算）
需要的只是手册里的额定值与热阻，并不需要渲染排版；因此这里只做两件事：

1. `extract_pdf_text(path)`：解析 PDF 内容流（支持 FlateDecode 压缩、ToUnicode
   CMap 与 `Tj` / `TJ` / `'` / `"` 文本算子），抽出纯文本；
2. `parse_datasheet_fields(text)`：从文本里抽取 ``键 = 值 单位`` 形式的关键参数
   （如 ``VDS(max): 30 V``、``RθJA = 62.5 °C/W``、``Tj(max): 150 °C``）以及绝对最大
   额定值/热阻/降额相关片段，供 `assertboard datasheet` 导出快照。

边界与诚实
----------
- 加密 PDF、非 PDF、解压后没有任何文本算子 → 抛 `DatasheetError`，由 CLI 以非 0
  退出码报错；不返回空结果冒充成功。
- 只做 FlateDecode；其它压缩滤波器（LZW / JPEG 等）流跳过，不猜。
- 解压与输出都有上限，防止畸形/压缩炸弹 PDF 拖垮进程。
- 抽取出的字段是「手册原文的机械转录」，是否采信仍由工程师确认后写入快照。
"""

from __future__ import annotations

import math
import re
import zlib
from typing import Any


class DatasheetError(ValueError):
    """PDF 不可读、已加密或无法抽出文本（CLI 报错 / 求值器转 UNVERIFIABLE）。"""


MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_STREAM_BYTES = 8 * 1024 * 1024
MAX_TOTAL_DECOMPRESSED = 64 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000

_STREAM_RE = re.compile(rb"stream(?:\r\n|\n|\r)(.*?)(?:\r\n|\n|\r)?endstream", re.S)

# 内容流 token：字面字符串（允许一层嵌套括号）/ 十六进制字符串 / 数组 / 名字 / 数 / 算子
_TOKEN_RE = re.compile(
    rb"""
    (?P<lit>\((?:[^()\\]|\\.|\((?:[^()\\]|\\.)*\))*\))
  | (?P<hex><[0-9A-Fa-f\s]*>)
  | (?P<arr>\[(?:[^\[\]]|\((?:[^()\\]|\\.)*\))*\])
  | (?P<name>/[^\s/<>\[\]()]+)
  | (?P<num>[-+]?(?:\d+\.\d*|\.\d+|\d+))
  | (?P<op>[A-Za-z'"*]+)
    """,
    re.X,
)
_ESC_RE = re.compile(rb"\\([nrtbf()\\]|[0-7]{1,3}|\r?\n)")


def _decode_literal(raw: bytes) -> bytes:
    """解码 PDF 字面字符串（去掉外层括号、处理反斜杠转义）。"""
    body = raw[1:-1]

    def _sub(m: re.Match) -> bytes:
        seq = m.group(1)
        simple = {
            b"n": b"\n",
            b"r": b"\r",
            b"t": b"\t",
            b"b": b"\b",
            b"f": b"\f",
            b"(": b"(",
            b")": b")",
            b"\\": b"\\",
            b"\n": b"",
            b"\r": b"",
            b"\r\n": b"",
        }
        if seq in simple:
            return simple[seq]
        if all(48 <= c <= 55 for c in seq):
            return bytes([int(seq, 8) & 0xFF])
        return seq

    return _ESC_RE.sub(_sub, body)


def _parse_bf_range(dst_hex: str, count: int) -> list[str]:
    """bfrange 目标：连续的 UTF-16BE 码点。"""
    out: list[str] = []
    raw = bytes.fromhex(dst_hex)
    if len(raw) < 2 or len(raw) % 2:
        return out
    base = int.from_bytes(raw, "big")
    for i in range(count):
        try:
            out.append(chr(base + i))
        except (ValueError, OverflowError):
            out.append("\ufffd")
    return out


def _build_cmap(text: str) -> dict[int, str]:
    """从 ToUnicode CMap 文本构建 字符码（整数）→ Unicode 文本 的映射。"""
    cmap: dict[int, str] = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            try:
                cmap[int(src, 16)] = bytes.fromhex(dst).decode("utf-16-be", "replace")
            except ValueError:
                continue
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        # 数组形式：<lo> <hi> [<d1> <d2> ...]
        for lo, hi, arr in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[([^\]]*)\]", block
        ):
            try:
                start, end = int(lo, 16), int(hi, 16)
            except ValueError:
                continue
            if end < start or end - start > 65535:
                continue
            dsts = re.findall(r"<([0-9A-Fa-f]+)>", arr)
            for i, dst in enumerate(dsts):
                if start + i > end:
                    break
                try:
                    cmap[start + i] = bytes.fromhex(dst).decode("utf-16-be", "replace")
                except ValueError:
                    continue
        # 连续区间：<lo> <hi> <dststart>
        for lo, hi, dst in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>(?!\s*\[)", block
        ):
            try:
                start, end = int(lo, 16), int(hi, 16)
            except ValueError:
                continue
            if end < start or end - start > 65535:
                continue
            for code, ch in zip(range(start, end + 1), _parse_bf_range(dst, end - start + 1)):
                cmap.setdefault(code, ch)
    return cmap


def _decode_hex_string(raw: bytes, cmap: dict[int, str], code_bytes: int) -> str:
    """解码 PDF 十六进制字符串；有 ToUnicode 映射时按码宽查表。"""
    hex_text = re.sub(rb"\s+", b"", raw[1:-1])
    if len(hex_text) % 2:
        hex_text += b"0"
    try:
        data = bytes.fromhex(hex_text.decode("ascii"))
    except ValueError:
        return ""
    if not data:
        return ""
    if cmap and code_bytes in (1, 2) and len(data) % code_bytes == 0:
        chars = []
        for i in range(0, len(data), code_bytes):
            code = int.from_bytes(data[i : i + code_bytes], "big")
            if code in cmap:
                chars.append(cmap[code])
            else:
                chars.append("\ufffd")
        return "".join(chars)
    if len(data) % 2 == 0 and (any(b >= 0x80 for b in data) or all(data[i] == 0 for i in range(0, len(data), 2))):
        try:
            return data.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1", "replace")


def _decode_string_token(tok: bytes, cmap: dict[int, str], code_bytes: int) -> str:
    if tok.startswith(b"("):
        return _decode_literal(tok).decode("latin-1", "replace")
    if tok.startswith(b"<"):
        return _decode_hex_string(tok, cmap, code_bytes)
    return ""


def _extract_from_content(stream: bytes, cmap: dict[int, str], code_bytes: int) -> str:
    """从单个 PDF 内容流里按文本算子抽取文本。"""
    if b"BT" not in stream or (b"Tj" not in stream and b"TJ" not in stream and b"'" not in stream):
        return ""
    pieces: list[str] = []
    operands: list[tuple[str, Any]] = []

    for m in _TOKEN_RE.finditer(stream):
        kind = m.lastgroup
        tok = m.group(0)
        if kind in ("lit", "hex"):
            operands.append(("str", _decode_string_token(tok, cmap, code_bytes)))
            if len(operands) > 16:
                operands = operands[-16:]
        elif kind == "arr":
            inner: list[tuple[str, Any]] = []
            for im in _TOKEN_RE.finditer(tok[1:-1]):
                if im.lastgroup in ("lit", "hex"):
                    inner.append(("str", _decode_string_token(im.group(0), cmap, code_bytes)))
                elif im.lastgroup == "num":
                    try:
                        inner.append(("num", float(im.group(0))))
                    except ValueError:
                        pass
            operands.append(("arr", inner))
            if len(operands) > 16:
                operands = operands[-16:]
        elif kind == "num":
            try:
                operands.append(("num", float(tok)))
            except ValueError:
                pass
            if len(operands) > 16:
                operands = operands[-16:]
        elif kind == "name":
            operands.append(("name", tok.decode("latin-1", "replace")))
        elif kind == "op":
            op = tok.decode("latin-1")
            if op == "Tj":
                if operands and operands[-1][0] == "str":
                    pieces.append(operands[-1][1])
            elif op == "TJ":
                if operands and operands[-1][0] == "arr":
                    buf: list[str] = []
                    for k, v in operands[-1][1]:
                        if k == "str":
                            buf.append(v)
                        elif k == "num" and v <= -180:
                            buf.append(" ")
                    pieces.append("".join(buf))
            elif op in ("'", '"'):
                if operands and operands[-1][0] == "str":
                    pieces.append("\n" + operands[-1][1])
            elif op in ("Td", "TD", "T*", "Tm", "ET", "BT"):
                if pieces and not pieces[-1].endswith("\n"):
                    pieces.append("\n")
            operands.clear()
    return "".join(pieces)


def extract_pdf_text(path: str) -> dict:
    """读取 PDF 并抽取纯文本与统计信息。

    返回 ``{"pages_estimate": int, "streams": int, "text_streams": int,
    "chars": int, "text": str}``；失败抛 ``DatasheetError``。
    """
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_PDF_BYTES + 1)
    except FileNotFoundError:
        raise DatasheetError(f"PDF 文件不存在: {path}") from None
    except OSError as exc:
        raise DatasheetError(f"PDF 文件不可读: {path}: {exc}") from None
    if len(data) > MAX_PDF_BYTES:
        raise DatasheetError(f"PDF 文件过大（超过 {MAX_PDF_BYTES // (1024 * 1024)} MB 上限）: {path}")
    if b"%PDF-" not in data[:1024]:
        raise DatasheetError(f"不是 PDF 文件（缺少 %PDF- 文件头）: {path}")
    if b"/Encrypt" in data:
        raise DatasheetError(f"PDF 已加密，无法提取文本: {path}")

    streams: list[bytes] = []
    total = 0
    for m in _STREAM_RE.finditer(data):
        raw = m.group(1)
        # 先尝试 FlateDecode（PDF 绝大多数内容流）；失败则按原文使用
        out = None
        try:
            dec = zlib.decompressobj()
            chunk = dec.decompress(raw, MAX_STREAM_BYTES + 1)
            if len(chunk) > MAX_STREAM_BYTES:
                continue
            out = chunk
        except zlib.error:
            out = raw if b"BT" in raw and (b"Tj" in raw or b"TJ" in raw) else None
        if out is None:
            continue
        total += len(out)
        if total > MAX_TOTAL_DECOMPRESSED:
            raise DatasheetError("PDF 解压后内容超过上限，拒绝继续解析（疑似压缩炸弹）")
        streams.append(out)

    # 1) 先收集全部 ToUnicode CMap
    cmap: dict[int, str] = {}
    for s in streams:
        if b"beginbfchar" in s or b"beginbfrange" in s:
            cmap.update(_build_cmap(s.decode("latin-1", "replace")))
    code_bytes = 2 if any(k > 0xFF for k in cmap) else 1

    # 2) 再抽取内容流文本
    chunks: list[str] = []
    text_streams = 0
    for s in streams:
        piece = _extract_from_content(s, cmap, code_bytes)
        if piece:
            text_streams += 1
            chunks.append(piece)
    text = "\n".join(chunks)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = text.strip()
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    if not text:
        raise DatasheetError(
            f"PDF 中没有抽取到文本（可能是扫描件/纯图片，或使用了未支持的压缩滤波器）: {path}"
        )
    pages = len(re.findall(rb"/Type\s*/Page\b", data))
    return {
        "pages_estimate": pages,
        "streams": len(streams),
        "text_streams": text_streams,
        "chars": len(text),
        "text": text,
    }


# --------------------------------------------------------------------------
# 关键参数抽取
# --------------------------------------------------------------------------

# 规范字段名 -> (别名（压缩为小写字母数字后匹配）, 单位说明)
_FIELD_ALIASES: dict[str, tuple[tuple[str, ...], str]] = {
    "vds_max": (("vdsmax", "vds", "vdss", "drainsourcevoltage"), "V"),
    "vgs_max": (("vgsmax", "vgs", "vgss", "gatesourcevoltage"), "V"),
    "pd_max": (("pdmax", "pd", "powerdissipation", "最大功耗"), "W"),
    "tj_max": (("tjmax", "tj", "junctiontemperaturemax", "maxjunctiontemperature", "最高结温"), "°C"),
    "ta_max": (("tamax", "maxambienttemperature", "最大环境温度"), "°C"),
    "r_theta_ja": (
        ("rthetaja", "rthja", "thermalresistancejunctiontoambient", "结到环境热阻"),
        "°C/W",
    ),
    "r_theta_jc": (
        ("rthetajc", "rthjc", "thermalresistancejunctiontocase", "结到外壳热阻"),
        "°C/W",
    ),
    "vin_max": (("vinmax", "vin", "inputvoltagemax"), "V"),
    "vout": (("vout", "voutnom", "outputvoltage"), "V"),
    "iout_max": (("ioutmax", "iout", "outputcurrentmax"), "A"),
    "esd_hbm_v": (("esdhbm", "esdhbmv"), "V"),
}

_ALIAS_INDEX: dict[str, tuple[str, str]] = {}
for _canon, (_aliases, _unit) in _FIELD_ALIASES.items():
    for _a in _aliases:
        _ALIAS_INDEX[_a] = (_canon, _unit)


def _compact_key(key: str) -> str:
    text = key.strip().lower()
    text = text.replace("θ", "theta").replace("℃", "°c")
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", text)


def _norm_unit(unit: str | None, default: str) -> str:
    if not unit:
        return default
    u = unit.strip().replace("℃", "°C").replace("μ", "u").replace("µ", "u")
    return u or default


_KV_RE = re.compile(
    r"^[ \t]*([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fffθΘ()/·._\- ]{0,40}?)"
    r"[ \t]*[:=][ \t]*([-+]?\d+(?:\.\d+)?)[ \t]*([A-Za-zµμΩ°%/·\-]+)?[ \t]*$"
)
_TABLE_RE = re.compile(
    r"^[ \t]*([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fffθΘ()/·._\- ]{0,32}?)"
    r"[ \t]{2,}([-+]?\d+(?:\.\d+)?)[ \t]*([A-Za-zµμΩ°%/·\-]+)?[ \t]*$"
)

_SNIPPET_KEYWORDS = (
    "absolute maximum",
    "thermal",
    "junction temperature",
    "rθja",
    "rthja",
    "derating",
    "最大额定",
    "绝对最大",
    "热阻",
    "结温",
    "降额",
)


def parse_datasheet_fields(text: str) -> dict:
    """从数据手册纯文本里抽取关键参数与相关片段。

    识别两种行格式：
    - ``键: 值 单位`` / ``键 = 值 单位``（如 ``VDS(max): 30 V``、``RθJA = 62.5 °C/W``）
    - 表格行：键与值之间至少两个空格或一个制表符（如 ``VDS(max)    30    V``）

    同名参数出现多次时**保留首次出现的值**并在 ``conflicts`` 里记录其余取值，
    让人看到手册里可能存在多个测试条件，而不是静默覆盖。
    """
    fields: dict[str, dict] = {}
    conflicts: dict[str, list[float]] = {}
    if not isinstance(text, str):
        return {"fields": {}, "conflicts": {}, "snippets": []}
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line or len(line) > 240:
            continue
        m = _KV_RE.match(line) or _TABLE_RE.match(line)
        if not m:
            continue
        key, value_text, unit = m.group(1), m.group(2), (m.group(3) if m.lastindex else None)
        canon = _ALIAS_INDEX.get(_compact_key(key))
        if not canon:
            continue
        name, default_unit = canon
        try:
            value = float(value_text)
        except (ValueError, OverflowError):
            continue
        if not math.isfinite(value):
            continue
        if name in fields:
            if _norm_unit(unit, default_unit) == fields[name]["unit"] and value != fields[name]["value"]:
                conflicts.setdefault(name, []).append(value)
            continue
        fields[name] = {
            "value": value,
            "unit": _norm_unit(unit, default_unit),
            "line": line[:200],
        }
    snippets: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if any(k in low for k in _SNIPPET_KEYWORDS):
            if len(line) > 200:
                line = line[:200]
            if line not in snippets:
                snippets.append(line)
            if len(snippets) >= 30:
                break
    return {"fields": fields, "conflicts": conflicts, "snippets": snippets}


# --------------------------------------------------------------------------
# 数据手册快照（离线归档，供降额 / 热预算断言使用）
# --------------------------------------------------------------------------

def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def validate_datasheet_snapshot(data: Any) -> dict:
    """校验 datasheet-snapshot.json：按立创编号归档手册字段值。"""
    if not isinstance(data, dict):
        raise DatasheetError(f"快照顶层必须是 JSON 对象，实际为 {type(data).__name__}")
    if data.get("schema") not in (None, 1):
        raise DatasheetError(f"不支持的快照 schema={data.get('schema')!r}（仅支持 1）")
    for key in ("captured_at", "source"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise DatasheetError(f"快照字段 {key} 必须是字符串")
    parts = data.get("parts")
    if not isinstance(parts, dict) or not parts:
        raise DatasheetError("快照缺少非空的 parts 对象（键为立创编号，如 C3001172）")
    seen: dict[str, str] = {}
    normalized: dict[str, dict] = {}
    for lcsc, entry in parts.items():
        if not isinstance(lcsc, str) or not lcsc.strip():
            raise DatasheetError("parts 的编号键必须是非空字符串")
        upper = lcsc.strip().upper()
        if upper in seen:
            raise DatasheetError(f"parts 存在大小写重复的编号: {seen[upper]} / {lcsc}")
        seen[upper] = lcsc
        if not isinstance(entry, dict):
            raise DatasheetError(f"parts[{lcsc}] 必须是对象")
        fields = entry.get("fields")
        if not isinstance(fields, dict) or not fields:
            raise DatasheetError(f"parts[{lcsc}].fields 必须是非空对象（字段名 → 数值或 {{value, unit}}）")
        norm_fields: dict[str, dict] = {}
        for fname, fval in fields.items():
            if not isinstance(fname, str) or not fname.strip():
                raise DatasheetError(f"parts[{lcsc}].fields 的字段名必须是非空字符串")
            if _finite(fval):
                norm_fields[fname.strip().lower()] = {"value": float(fval), "unit": ""}
            elif isinstance(fval, dict) and _finite(fval.get("value")):
                unit = fval.get("unit", "")
                if not isinstance(unit, str):
                    raise DatasheetError(f"parts[{lcsc}].fields[{fname}].unit 必须是字符串")
                norm_fields[fname.strip().lower()] = {"value": float(fval["value"]), "unit": unit}
            else:
                raise DatasheetError(
                    f"parts[{lcsc}].fields[{fname}] 必须是有限数值或含有限 value 的对象"
                )
        normalized[upper] = {
            "mpn": str(entry.get("mpn") or ""),
            "pdf": str(entry.get("pdf") or ""),
            "pdf_sha256": str(entry.get("pdf_sha256") or ""),
            "fields": norm_fields,
        }
    return {
        "schema": 1,
        "captured_at": str(data.get("captured_at") or ""),
        "source": str(data.get("source") or ""),
        "parts": normalized,
    }


def load_datasheet_snapshot(path: str) -> dict:
    """读取并校验 datasheet-snapshot.json。"""
    import json

    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise DatasheetError(f"快照文件不存在: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DatasheetError(f"快照文件不可读: {path}: {exc}") from None
    except ValueError as exc:
        raise DatasheetError(f"快照不是合法 JSON: {path}: {exc}") from None
    return validate_datasheet_snapshot(data)


def lookup_field(snapshot: dict, lcsc: str, key: str) -> dict | None:
    """在数据手册快照里按 立创编号 + 字段名 查值（大小写不敏感）；没有返回 None。"""
    parts = snapshot.get("parts") if isinstance(snapshot, dict) else None
    if not isinstance(parts, dict):
        return None
    entry = parts.get(str(lcsc or "").strip().upper())
    if not isinstance(entry, dict):
        return None
    fields = entry.get("fields")
    if not isinstance(fields, dict):
        return None
    val = fields.get(str(key or "").strip().lower())
    return val if isinstance(val, dict) and _finite(val.get("value")) else None
