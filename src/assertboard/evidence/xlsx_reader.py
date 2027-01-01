"""零依赖 xlsx 读取器。

嘉立创EDA 导出的 BOM / 坐标文件是标准 xlsx（zip + XML）。
本模块仅使用 Python 标准库（zipfile + xml.etree），避免评审复现时需要 pip install。

已实测的格式特征（breath-led 案例）：
- 字符串存于 xl/sharedStrings.xml，单元格以 t="s" 引用下标
- 数值单元格无 t 属性，直接存 <v>
- 坐标文件为 18 列（A1:R21），BOM 为 10 列（A1:J14）
"""

from __future__ import annotations

import os
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# 防 zip 炸弹：单个 XML 成员解压后的声明大小上限（正常 BOM/坐标文件远小于此值）
_MAX_XML_BYTES = 64 * 1024 * 1024

# 防稀疏表撑爆内存：每行都会按 max_width 补齐，若少数行把列号拉到 XFD，
# 再配合大量行会让二次物化规模达到 行数×16384。正常 BOM/坐标文件远小于此值。
_MAX_TOTAL_CELLS = 2_000_000

# Excel 列字母 -> 0 基下标
_COL_RE = re.compile(r"^([A-Z]+)(\d+)$")


def _safe_label(value: object) -> str:
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _col_to_index(col: str) -> int:
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _read_xml_member(zf: zipfile.ZipFile, name: str) -> bytes:
    if "\x00" in name:
        raise ValueError(f"xlsx 内部成员名非法: {name!r}")
    infolist = getattr(zf, "infolist", None)
    if callable(infolist):
        matches = [i for i in infolist() if i.filename == name]
        if len(matches) > 1:
            raise ValueError(f"xlsx 内部存在重复成员: {name}")
        info = matches[0] if matches else zf.getinfo(name)
    else:
        info = zf.getinfo(name)
    if getattr(info, "flag_bits", 0) & 0x1:
        raise ValueError(f"xlsx 内部成员被加密，无法读取: {name}")
    if info.file_size < 0:
        raise ValueError(f"xlsx 内部 XML 大小非法（{info.file_size} 字节）: {name}")
    if info.file_size > _MAX_XML_BYTES:
        raise ValueError(
            f"xlsx 内部 XML 过大（{info.file_size} 字节，上限 {_MAX_XML_BYTES}）: {name}"
        )
    # 声明大小可能被伪造；流式读取并累计实际字节数，超限立即中止。
    chunks: list[bytes] = []
    total = 0
    with zf.open(info) as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_XML_BYTES:
                raise ValueError(
                    f"xlsx 内部 XML 实际解压超过上限（>{_MAX_XML_BYTES} 字节）: {name}"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _parse_xml_bytes(raw: bytes, label: str) -> ET.Element:
    folded = raw.replace(b"\x00", b"").lower()
    if b"<!doctype" in folded or b"<!entity" in folded:
        raise ValueError(f"xlsx 内部 XML 不允许包含 DOCTYPE/ENTITY 声明: {label}")
    try:
        return ET.fromstring(raw)
    except RecursionError as exc:
        raise ValueError(f"xlsx 内部 XML 嵌套过深: {label}") from exc


def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    """读取 xl/sharedStrings.xml，返回按索引排列的字符串列表。"""
    try:
        raw = _read_xml_member(zf, "xl/sharedStrings.xml")
    except KeyError:
        return []
    root = _parse_xml_bytes(raw, "xl/sharedStrings.xml")
    out: list[str] = []
    for si in root.findall(f"{_NS}si"):
        # <si> 可能含多个 <r><t>（富文本），需拼接
        parts = [t.text or "" for t in si.iter(f"{_NS}t")]
        out.append("".join(parts))
    return out


def read_xlsx_rows(path: str) -> list[list[str]]:
    """读取 xlsx 第一个工作表，返回二维字符串表格。

    缺失单元格以空字符串填充，保证每行列数一致，便于按表头取列。
    """
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"xlsx 路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"xlsx 路径对象无效: {_safe_label(exc)}") from exc
    if not isinstance(path_s, str) or not path_s.strip():
        raise ValueError(f"xlsx 路径必须是非空文本路径，实际为 {type(path_s).__name__}")
    try:
        with zipfile.ZipFile(path_s) as zf:
            shared = _read_shared_strings(zf)
            sheet_xml = _read_xml_member(zf, "xl/worksheets/sheet1.xml")
    except FileNotFoundError:
        raise
    except (
        OSError,
        TypeError,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        KeyError,
        ET.ParseError,
        RuntimeError,
        NotImplementedError,
        zlib.error,
    ) as exc:
        raise ValueError(f"xlsx 文件不可读或结构不合法: {path_s}: {_safe_label(exc)}") from exc

    try:
        root = _parse_xml_bytes(sheet_xml, path_s)
    except ET.ParseError as exc:
        raise ValueError(f"xlsx 工作表不是合法 XML: {path_s}: {_safe_label(exc)}") from exc
    sheet_data = root.find(f"{_NS}sheetData")
    if sheet_data is None:
        return []

    rows: list[list[str]] = []
    max_width = 0
    parsed: list[list[tuple[int, str]]] = []
    total_cells = 0

    for row in sheet_data.findall(f"{_NS}row"):
        cells: list[tuple[int, str]] = []
        for c in row.findall(f"{_NS}c"):
            total_cells += 1
            if total_cells > _MAX_TOTAL_CELLS:
                raise ValueError(
                    f"xlsx 工作表单元格总数超过上限（>{_MAX_TOTAL_CELLS}）: {path}"
                )
            ref = c.get("r") or ""
            if not ref:
                # OOXML 允许省略单元格引用；按当前行已出现的列顺序顺延一列。
                col_idx = cells[-1][0] + 1 if cells else 0
            else:
                m = _COL_RE.match(ref)
                if not m:
                    continue
                col_letters = m.group(1)
                if len(col_letters) > 3:
                    raise ValueError(f"xlsx 单元格列号超出 Excel 上限: {ref}")
                col_idx = _col_to_index(col_letters)
            if col_idx >= 16384:
                raise ValueError(f"xlsx 单元格列号超出 Excel 上限: {ref or '顺延列'}")
            ctype = c.get("t")

            if ctype == "s":
                v = c.find(f"{_NS}v")
                text = ""
                if v is not None and v.text is not None:
                    try:
                        idx = int(v.text)
                    except (TypeError, ValueError):
                        idx = -1
                    text = shared[idx] if 0 <= idx < len(shared) else ""
            elif ctype == "inlineStr":
                is_el = c.find(f"{_NS}is")
                text = "".join(t.text or "" for t in is_el.iter(f"{_NS}t")) if is_el is not None else ""
            else:
                v = c.find(f"{_NS}v")
                text = v.text if v is not None and v.text is not None else ""

            cells.append((col_idx, text))
            max_width = max(max_width, col_idx + 1)
        parsed.append(cells)

    expanded_cells = len(parsed) * max_width
    if expanded_cells > _MAX_TOTAL_CELLS:
        raise ValueError(
            f"xlsx 工作表补齐后单元格总数超过上限（{expanded_cells} > {_MAX_TOTAL_CELLS}）: {path}"
        )

    for cells in parsed:
        line = [""] * max_width
        for col_idx, text in cells:
            line[col_idx] = text
        rows.append(line)

    return rows


def read_xlsx_dicts(path: str) -> list[dict[str, str]]:
    """读取 xlsx，以首行为表头，返回字典列表。

    空表头列会被跳过；重复表头保留首次出现的列。
    """
    rows = read_xlsx_rows(path)
    if not rows:
        return []
    header = rows[0]
    out: list[dict[str, str]] = []
    for line in rows[1:]:
        rec: dict[str, str] = {}
        for i, name in enumerate(header):
            if not name:
                continue
            if name in rec:
                continue
            rec[name] = line[i] if i < len(line) else ""
        # 全空行跳过
        if any(v.strip() for v in rec.values()):
            out.append(rec)
    return out
