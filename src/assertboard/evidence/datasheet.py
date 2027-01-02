"""数据手册 PDF 的离线文本抽取与关键参数解析（纯标准库，不联网）。

为什么自己写一个最小 PDF 抽取器
--------------------------------
AssertBoard 的承诺是「零第三方依赖、离线可复核」。数据手册核对（降额、热预算）
需要的只是手册里的额定值与热阻，并不需要渲染排版；因此这里只做两件事：

1. `extract_pdf_text(path)`：解析 PDF 间接对象（含压缩对象流 `/ObjStm`）与内容流，
   仅处理 FlateDecode（未声明 `/Filter` 的裸流按原文处理），并支持：
   - 按字体分别解码 ToUnicode CMap（同一 PDF 混用 1 字节 TrueType 与 2 字节 Type0
     字体时不会串码）；
   - 只在 `BT ... ET` 文本对象内识别文本算子（避免把图像/矢量路径二进制数据里的
     `Tj` 字节误当成文本）；
   - 跟踪 `Tm` / `Td` / `TD` / `T*` / `cm` 位置，把同一表格行的不同单元格按 y 聚类、
     按 x 排序，以制表符分隔重建成一行，供表格字段解析使用；
2. `parse_datasheet_fields(text)`：抽取关键额定/热参数（如 ``VDS(max): 30 V``、
   ``Drain-Source Voltage\\tVDS\\t30\\tV``、``RθJA = 62.5 °C/W``），记录冲突取值
   与绝对最大额定值/热阻相关片段，供 `assertboard datasheet` 导出快照。

边界与诚实
----------
- 加密 PDF、非 PDF、解压后没有任何文本算子 → 抛 `DatasheetError`，由 CLI 以非 0
  退出码报错；不返回空结果冒充成功。
- 非 FlateDecode 滤波器（LZW / DCT 等）、内嵌图像流、字体文件流跳过，不猜。
- 解压与输出都有上限，防止畸形/压缩炸弹 PDF 拖垮进程。
- 字段抽取坚持「宁可漏报、不可错配」：通用 ``Thermal Resistance`` 不会直接当成
  RθJA（可能是结壳/结板热阻），同行多列（Typ/Max）取 Max 列末值并保留原始行文本
  ``line``，是否采信仍由工程师确认后写入快照。
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
import zlib
from datetime import datetime
from decimal import Context as DecimalContext
from decimal import Decimal
from typing import Any

from ._snapshot_json import require_file_path, supported_schema, unique_fields


class DatasheetError(ValueError):
    """PDF 不可读、已加密或无法抽出文本（CLI 报错 / 求值器转 UNVERIFIABLE）。"""


MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_STREAM_BYTES = 8 * 1024 * 1024
MAX_TOTAL_DECOMPRESSED = 64 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000

_STREAM_RE = re.compile(rb"stream(?:\r\n|\n|\r)(.*?)(?:\r\n|\n|\r)?endstream", re.S)
_OBJ_HEAD_RE = re.compile(rb"(?:\r\n|\r|\n|^)\s*(\d+)\s+0\s+obj\b")
_PAGE_TYPE_RE = re.compile(rb"/Type\s*/Page\b")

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

# 自定义单字节编码字体缺 ToUnicode 时常见的乱码特征字符（排除度数/±/µ 等正常符号）
_MOJIBAKE_CHARS = frozenset(
    "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõöøùúûüýþÿ"
    "‚ƒ„†‡ˆ‰Š‹ŒŽš›œžŸ"
)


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


def _clean_piece(s: str) -> str:
    """去掉控制字符与替换符；过滤自定义编码乱码片段，保留正常文本/单位/符号。"""
    cleaned = "".join(ch for ch in s if ord(ch) >= 32 and not (0x7F <= ord(ch) <= 0x9F))
    if not cleaned:
        return ""
    nonspace = [c for c in cleaned if not c.isspace()]
    if not nonspace:
        return cleaned  # 保留纯空格片段：TJ 数组里单词之间的空格常是独立 "( )" 元素
    if sum(1 for c in nonspace if c in _MOJIBAKE_CHARS) >= 2:
        return ""
    return cleaned


def _parse_simple_widths(body: bytes) -> tuple[dict[int, float], float]:
    """解析简单字体 /FirstChar + /Widths 数组（1000 单位字身空间 → 归一化系数）。"""
    widths: dict[int, float] = {}
    fm = re.search(rb"/FirstChar\s+(\d+)", body)
    first = int(fm.group(1)) if fm else 0
    wm = re.search(rb"/Widths\s*\[([^\]]*)\]", body, re.S)
    if wm:
        vals = re.findall(rb"[-+]?(?:\d+\.\d*|\.\d+|\d+)", wm.group(1))
        for i, v in enumerate(vals[:65536]):
            widths[first + i] = float(v) / 1000.0
    return widths, 0.5


def _parse_cid_widths(w_body: bytes, dw: float) -> tuple[dict[int, float], float]:
    """解析 Type0 子字体 /W 数组：支持 start [w...] 与 start end w 两种形式。"""
    widths: dict[int, float] = {}
    i = 0
    s = w_body
    while i < len(s):
        m = re.match(rb"\s*(\d+)\s*", s[i:])
        if not m:
            break
        start = int(m.group(1))
        i += m.end()
        if i >= len(s):
            break
        if s[i:i + 1] == b"[":
            close = s.find(b"]", i)
            if close < 0:
                break
            vals = re.findall(rb"[-+]?(?:\d+\.\d*|\.\d+|\d+)", s[i + 1 : close])
            for k, v in enumerate(vals[:65536]):
                widths[start + k] = float(v) / 1000.0
            i = close + 1
        else:
            m2 = re.match(rb"(\d+)\s+([-+]?(?:\d+\.\d*|\.\d+|\d+))", s[i:])
            if not m2:
                break
            end = int(m2.group(1))
            wval = float(m2.group(2)) / 1000.0
            if start <= end and end - start <= 65536:
                for code in range(start, end + 1):
                    widths[code] = wval
            i += m2.end()
    return widths, dw


# font_info 元组: (cmap, code_bytes, glyph_widths, default_width)
_FontInfo = tuple[dict[int, str], int, dict[int, float], float]


def _mat_mul(m: tuple[float, ...], ctm: tuple[float, ...]) -> tuple[float, ...]:
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = ctm
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _ctm_point(x: float, y: float, ctm: tuple[float, ...]) -> tuple[float, float]:
    a, b, c, d, e, f = ctm
    return x * a + y * c + e, x * b + y * d + f


# --------------------------------------------------------------------------
# PDF 对象 / 字体资源解析
# --------------------------------------------------------------------------


def _parse_indirect_objects(data: bytes) -> dict[int, bytes]:
    objs: dict[int, bytes] = {}
    heads = list(_OBJ_HEAD_RE.finditer(data))
    for m in heads:
        num = int(m.group(1))
        end = data.find(b"endobj", m.end())
        if end < 0:
            continue
        objs[num] = data[m.end() : end]
    return objs


def _extract_raw_stream(body: bytes) -> tuple[bytes, bytes] | None:
    """从对象体拆出 (字典头, 原始流字节)；处理 /Length 与换行边界。"""
    m = re.search(rb"stream(?:\r\n|\n|\r)", body)
    if not m:
        return None
    head = body[: m.start()]
    start = m.end()
    lm = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)\b", head)
    raw: bytes | None = None
    if lm:
        length = int(lm.group(1))
        candidate = body[start : start + length]
        if len(candidate) == length:
            raw = candidate
    if raw is None:
        end = body.find(b"endstream", start)
        if end < 0:
            end = len(body)
        raw = re.sub(rb"(?:\r\n|\n|\r)$", b"", body[start:end])
    return head, raw


_NON_CONTENT_HEAD_RE = re.compile(
    rb"/Subtype\s*/Image|/FontFile2?\b|/Type\s*/ObjStm\b|/Type\s*/XRef\b|/Metadata\b"
)


def _decode_stream_body(body: bytes) -> tuple[bytes, bytes | None]:
    """按滤波器解码流：无 /Filter 返回原文；仅支持 FlateDecode；其余/图像/字体流返回 None。"""
    parsed = _extract_raw_stream(body)
    if parsed is None:
        return b"", None
    head, raw = parsed
    if _NON_CONTENT_HEAD_RE.search(head):
        return head, None
    fm = re.search(rb"/Filter\s*(/\w+|\[[^\]]*\])", head)
    if not fm:
        return head, raw
    filters = re.findall(rb"/(\w+)", fm.group(1))
    if filters not in ([b"FlateDecode"], [b"Fl"]):
        return head, None
    try:
        dec = zlib.decompressobj()
        out = dec.decompress(raw, MAX_STREAM_BYTES + 1)
        if len(out) > MAX_STREAM_BYTES:
            return head, None
        return head, out
    except zlib.error:
        return head, None


def _expand_object_streams(objs: dict[int, bytes]) -> None:
    """就地展开 FlateDecode /ObjStm 压缩对象流，补充页/字体/资源字典对象。"""
    for _num, body in list(objs.items()):
        if b"ObjStm" not in body[:400]:
            continue
        # ObjStm 本身在 _NON_CONTENT_HEAD_RE 中被排除于普通内容流之外，这里单独解码其 Flate 载荷
        raw_parsed = _extract_raw_stream(body)
        if raw_parsed is None:
            continue
        head, raw = raw_parsed
        if b"/Filter" not in head:
            s = raw
        else:
            try:
                dec = zlib.decompressobj()
                s = dec.decompress(raw, MAX_STREAM_BYTES + 1)
            except zlib.error:
                continue
            if len(s) > MAX_STREAM_BYTES:
                continue
        if not s:
            continue
        nm = re.search(rb"/N\s+(\d+)", head)
        fm = re.search(rb"/First\s+(\d+)", head)
        if not nm or not fm:
            continue
        n, first = int(nm.group(1)), int(fm.group(1))
        if n > 100000 or first > len(s):
            continue
        hdr = s[:first].split()
        if len(hdr) < 2 * n:
            continue
        try:
            nums = [int(x) for x in hdr[: 2 * n]]
        except ValueError:
            continue
        for i in range(n):
            onum, off = nums[2 * i], nums[2 * i + 1]
            if i + 1 < n:
                end_off = nums[2 * i + 3]
            else:
                end_off = len(s) - first
            bstart, bend = first + off, first + end_off
            if 0 <= bstart < bend <= len(s):
                objs.setdefault(onum, s[bstart:bend])


def _balanced_dict_or_ref(text: bytes, start: int, objs: dict[int, bytes]) -> bytes:
    rest = text[start:]
    mr = re.match(rb"(\d+)\s+0\s+R", rest)
    if mr:
        return objs.get(int(mr.group(1)), b"")
    if rest.startswith(b"<<"):
        depth = 0
        for i in range(len(rest) - 1):
            two = rest[i : i + 2]
            if two == b"<<":
                depth += 1
            elif two == b">>":
                depth -= 1
                if depth == 0:
                    return rest[: i + 2]
    return b""


def _find_resources_dict(body: bytes, objs: dict[int, bytes], depth: int = 0) -> bytes:
    m = re.search(rb"/Resources\s*", body)
    if m:
        d = _balanced_dict_or_ref(body, m.end(), objs)
        if d:
            return d
    if depth < 3:
        pm = re.search(rb"/Parent\s+(\d+)\s+0\s+R", body)
        if pm:
            return _find_resources_dict(objs.get(int(pm.group(1)), b""), objs, depth + 1)
    return b""


def _font_subdict(res_body: bytes, objs: dict[int, bytes]) -> bytes:
    m = re.search(rb"/Font\s*", res_body)
    if not m:
        return b""
    return _balanced_dict_or_ref(res_body, m.end(), objs)


def _parse_font_refs(font_body: bytes) -> dict[str, int]:
    out: dict[str, int] = {}
    for m in re.finditer(rb"/([A-Za-z0-9_.+\-#]+)\s+(\d+)\s+0\s+R", font_body):
        out[m.group(1).decode("latin-1")] = int(m.group(2))
    return out


class _PdfTextExtractor:
    """按文档页顺序与逐字体 CMap 抽取带坐标的文本片段并重建表格行。"""

    def __init__(self, data: bytes) -> None:
        self.objs = _parse_indirect_objects(data)
        _expand_object_streams(self.objs)
        self.obj_streams: dict[int, bytes] = {}
        total_dec = 0
        for num, body in self.objs.items():
            if b"stream" not in body:
                continue
            _h, s = _decode_stream_body(body)
            if s is None:
                continue
            total_dec += len(s)
            if total_dec > MAX_TOTAL_DECOMPRESSED:
                raise DatasheetError("PDF 解压后内容超过上限，拒绝继续解析（疑似压缩炸弹）")
            self.obj_streams[num] = s

        self.cmaps: dict[int, dict[int, str]] = {}
        for num, s in self.obj_streams.items():
            if b"beginbfchar" in s or b"beginbfrange" in s:
                self.cmaps[num] = _build_cmap(s.decode("latin-1", "replace"))

        self.font_info: dict[int, _FontInfo] = {}
        for num, body in self.objs.items():
            if b"stream" in body:
                continue
            if b"/Font" not in body and b"ToUnicode" not in body:
                continue
            m = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", body)
            cmap = self.cmaps.get(int(m.group(1)), {}) if m else {}
            is_type0 = b"Type0" in body or b"Identity-H" in body or any(k > 0xFF for k in cmap)
            if is_type0:
                dw = 0.5
                widths: dict[int, float] = {}
                dm = re.search(rb"/DW\s+(\d+)", body)
                if dm:
                    dw = int(dm.group(1)) / 1000.0
                dm2 = re.search(rb"/DescendantFonts\s*\[\s*(\d+)\s+0\s+R", body)
                sub_body = self.objs.get(int(dm2.group(1)), body) if dm2 else body
                dws = re.search(rb"/DW\s+(\d+)", sub_body)
                if dws:
                    dw = int(dws.group(1)) / 1000.0
                wm = re.search(rb"/W\s*\[", sub_body)
                if wm:
                    # /W 里含多层 [...] 子数组，需配对括号
                    depth = 1
                    pos = wm.end() - 1
                    while pos < len(sub_body):
                        if sub_body[pos:pos+1] == b"[":
                            depth += 1
                        elif sub_body[pos:pos+1] == b"]":
                            depth -= 1
                            if depth == 0:
                                break
                        pos += 1
                    if depth == 0:
                        widths, dw = _parse_cid_widths(sub_body[wm.end() - 1 : pos + 1][1:-1], dw)
                self.font_info[num] = (cmap, 2, widths, dw)
            else:
                widths, dw = _parse_simple_widths(body)
                self.font_info[num] = (cmap, 1, widths, dw)

        # 全局兜底：所有资源字典中出现的 字体资源名 → 字体信息
        global_fmap: dict[str, _FontInfo] = {}
        for body in self.objs.values():
            if b"stream" in body:
                continue
            for rname, fobj in _parse_font_refs(body).items():
                if fobj in self.font_info:
                    global_fmap[rname] = self.font_info[fobj]
        self.global_fmap = global_fmap

        # 页顺序：优先按 /Pages 的 /Kids 顺序（含一层嵌套 Pages），否则按对象号
        self.pages = [
            num for num, body in self.objs.items()
            if b"stream" not in body and _PAGE_TYPE_RE.search(body)
        ]
        self.pages.sort()
        page_order = self._page_tree_order()
        ordered_pages = page_order if page_order else self.pages

        content_fmaps: dict[int, dict[str, _FontInfo]] = {}
        for pnum in ordered_pages:
            pbody = self.objs.get(pnum, b"")
            cm = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)", pbody, re.S)
            if not cm:
                continue
            res = _find_resources_dict(pbody, self.objs)
            fmap = dict(global_fmap)
            fmap.update({
                k: self.font_info[v]
                for k, v in _parse_font_refs(_font_subdict(res, self.objs)).items()
                if v in self.font_info
            })
            for r in re.finditer(rb"(\d+)\s+0\s+R", cm.group(1)):
                content_fmaps[int(r.group(1))] = fmap

        ordered_stream_nums: list[int] = []
        for pnum in ordered_pages:
            cm = re.search(rb"/Contents\s*(\[[^\]]*\]|\d+\s+0\s+R)", self.objs.get(pnum, b""), re.S)
            if cm:
                for r in re.finditer(rb"(\d+)\s+0\s+R", cm.group(1)):
                    snum = int(r.group(1))
                    if snum in self.obj_streams and snum not in ordered_stream_nums:
                        ordered_stream_nums.append(snum)
        seen = set(ordered_stream_nums)
        for snum, s in self.obj_streams.items():
            if snum not in seen and b"BT" in s and (b"Tj" in s or b"TJ" in s or b"'" in s):
                ordered_stream_nums.append(snum)
                content_fmaps.setdefault(snum, global_fmap)
        self.ordered_streams: list[tuple[bytes, dict[str, _FontInfo]]] = [
            (self.obj_streams[snum], content_fmaps.get(snum, global_fmap))
            for snum in ordered_stream_nums
        ]

    def _page_tree_order(self) -> list[int]:
        out: list[int] = []
        pages_roots = [
            num for num, body in self.objs.items()
            if b"stream" not in body and re.search(rb"/Type\s*/Pages\b", body)
        ]
        # 只从没有被别的 Pages 引用的根节点出发
        referenced = set()
        for r in pages_roots:
            km = re.search(rb"/Kids\s*\[([^\]]*)\]", self.objs.get(r, b""), re.S)
            if km:
                referenced.update(int(m.group(1)) for m in re.finditer(rb"(\d+)\s+0\s+R", km.group(1)))
        roots = [r for r in pages_roots if r not in referenced] or pages_roots

        def walk(node: int, depth: int) -> None:
            if depth > 32:
                return
            body = self.objs.get(node, b"")
            if re.search(rb"/Type\s*/Pages\b", body):
                km = re.search(rb"/Kids\s*\[([^\]]*)\]", body, re.S)
                if km:
                    for m in re.finditer(rb"(\d+)\s+0\s+R", km.group(1)):
                        walk(int(m.group(1)), depth + 1)
            elif _PAGE_TYPE_RE.search(body) and node not in out:
                out.append(node)

        for r in roots:
            walk(r, 0)
        for p in self.pages:
            if p not in out:
                out.append(p)
        return out

    @staticmethod
    def _extract_fragments(
        stream: bytes, fmap: dict[str, _FontInfo]
    ) -> list[tuple[float, float, float, float, str]]:
        """返回片段列表 (user_x, user_y, user_fs, advance_user_x, text)。"""
        if b"BT" not in stream or (b"Tj" not in stream and b"TJ" not in stream and b"'" not in stream):
            return []
        frags: list[tuple[float, float, float, float, str]] = []
        operands: list[tuple] = []
        in_text = False
        ctm: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        ctm_stack: list[tuple[float, ...]] = []
        x, y, line_x, line_y = 0.0, 0.0, 0.0, 0.0
        dir_x, dir_y = 1.0, 0.0
        fs = 12.0
        leading = 0.0
        cs = 0.0
        ws = 0.0
        cur_font: _FontInfo = ({}, 1, {}, 0.5)

        def _decode_with_width(tok_b: bytes) -> tuple[str, float]:
            cmap, cb, widths, dw = cur_font
            if tok_b.startswith(b"("):
                raw = _decode_literal(tok_b)
                if cmap:
                    chars: list[str] = []
                    wsum = 0.0
                    step = 2 if cb == 2 else 1
                    for idx in range(0, len(raw) - (len(raw) % step), step):
                        code = int.from_bytes(raw[idx : idx + step], "big")
                        if code in cmap:
                            ch = cmap[code]
                            chars.append(ch)
                            wsum += (widths.get(code, dw) * fs + cs) * max(1, len(ch))
                        if cb == 1 and code == 32:
                            wsum += ws
                    # 未命中 cmap 的字符不贡献宽度（多为私有区符号）
                    return "".join(chars), wsum
                s_txt = raw.decode("cp1252", "replace")
                wsum = 0.0
                for byte in raw:
                    wsum += widths.get(byte, dw) * fs + cs
                    if byte == 32:
                        wsum += ws
                return s_txt, wsum
            # 十六进制字符串
            hx = re.sub(rb"\s+", b"", tok_b[1:-1])
            if len(hx) % 2:
                hx += b"0"
            try:
                raw = bytes.fromhex(hx.decode("ascii"))
            except ValueError:
                return "", 0.0
            return _decode_hex_with_width(raw, cmap, cb, widths, dw)

        def _decode_hex_with_width(raw: bytes, cmap: dict[int, str], cb: int, widths: dict[int, float], dw: float) -> tuple[str, float]:
            chars: list[str] = []
            wsum = 0.0
            step = 2 if cb == 2 else 1
            for idx in range(0, len(raw) - (len(raw) % step), step):
                code = int.from_bytes(raw[idx : idx + step], "big")
                if cmap:
                    if code in cmap:
                        ch = cmap[code]
                        chars.append(ch)
                        wsum += (widths.get(code, dw) * fs + cs) * max(1, len(ch))
                else:
                    if cb == 2:
                        ch = chr(code) if code >= 32 and not (0xD800 <= code <= 0xDFFF) else ""
                        chars.append(ch)
                        wsum += widths.get(code, dw) * fs + cs
                    else:
                        ch = bytes([code]).decode("cp1252", "replace")
                        chars.append(ch)
                        wsum += widths.get(code, dw) * fs + cs
                if cb == 1 and code == 32:
                    wsum += ws
            return "".join(chars), wsum

        def _emit_text(s_raw: str, w: float) -> None:
            nonlocal x, y
            s = _clean_piece(s_raw)
            if not s:
                # 片段被过滤时仍推进 x，避免后续片段坐标重叠
                x += w * dir_x
                y += w * dir_y
                return
            ux, uy = _ctm_point(x, y, ctm)
            sy_scale = math.hypot(ctm[2], ctm[3]) or 1.0
            ux2, _uy2 = _ctm_point(x + w * dir_x, y + w * dir_y, ctm)
            adv = ux2 - ux
            frags.append((ux, uy, fs * sy_scale, adv, s))
            x += w * dir_x
            y += w * dir_y

        pos = 0
        while True:
            m = _TOKEN_RE.search(stream, pos)
            if m is None:
                break
            pos = m.end()
            kind = m.lastgroup
            tok = m.group(0)
            if kind == "op" and tok == b"BI":
                # 跳过内嵌图像 BI ... ID <data> EI，防止压缩像素数据被误解析为文本算子
                im = re.compile(rb"(?:^|[\s])ID[\r\n\s]").search(stream, pos)
                if im:
                    dstart = im.end()
                    head_bi = stream[max(0, m.start() - 64) : im.start()]
                    skipped = False
                    if b"Fl" in head_bi or b"Flate" in head_bi:
                        try:
                            dec = zlib.decompressobj()
                            out_img = dec.decompress(stream[dstart:], MAX_STREAM_BYTES + 1)
                            if dec.eof and len(out_img) <= MAX_STREAM_BYTES:
                                used = len(stream) - dstart - len(dec.unused_data)
                                tail_pos = dstart + used
                                eim = re.compile(rb"[\s]EI(?=[\s])").search(stream, tail_pos, tail_pos + 64)
                                if eim:
                                    pos = eim.end()
                                    skipped = True
                        except zlib.error:
                            skipped = False
                    if not skipped:
                        eim = re.compile(rb"[\s\r\n]EI[\s\r\n]").search(stream, dstart)
                        if eim:
                            pos = eim.end()
                    operands.clear()
                    continue
            if kind in ("lit", "hex"):
                if in_text:
                    s_dec, w_dec = _decode_with_width(tok)
                    operands.append(("str", s_dec, w_dec))
            elif kind == "arr":
                if in_text:
                    inner: list[tuple] = []
                    for im in _TOKEN_RE.finditer(tok[1:-1]):
                        if im.lastgroup in ("lit", "hex"):
                            s_dec, w_dec = _decode_with_width(im.group(0))
                            inner.append(("s", s_dec, w_dec))
                        elif im.lastgroup == "num":
                            try:
                                inner.append(("k", float(im.group(0))))
                            except ValueError:
                                pass
                    operands.append(("arr", inner))
            elif kind == "num":
                try:
                    operands.append(("num", float(tok)))
                except ValueError:
                    pass
            elif kind == "name":
                operands.append(("name", tok[1:].decode("latin-1", "replace")))
            elif kind == "op":
                op = tok.decode("latin-1")
                nums = [o[1] for o in operands if o[0] == "num"]
                names = [o[1] for o in operands if o[0] == "name"]
                if op == "q":
                    ctm_stack.append(ctm)
                elif op == "Q":
                    ctm = ctm_stack.pop() if ctm_stack else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
                elif op == "cm" and len(nums) >= 6:
                    ctm = _mat_mul(tuple(nums[-6:]), ctm)
                elif op == "BT":
                    in_text = True
                    x = y = line_x = line_y = 0.0
                    dir_x, dir_y = 1.0, 0.0
                    operands.clear()
                    continue
                elif op == "ET":
                    in_text = False
                    operands.clear()
                    continue

                if in_text:
                    if op == "Tf":
                        if names:
                            cur_font = fmap.get(names[-1], ({}, 1, {}, 0.5))
                        if nums:
                            fs = max(1.0, min(500.0, abs(nums[-1])))
                    elif op == "Tc" and nums:
                        cs = nums[-1]
                    elif op == "Tw" and nums:
                        ws = nums[-1]
                    elif op == "TL" and nums:
                        leading = nums[-1]
                    elif op == "Tm" and len(nums) >= 6:
                        a, b, c, d, e, f = nums[-6:]
                        line_x, line_y = e, f
                        x, y = line_x, line_y
                        # 文本前进方向在 CTM 下的单位向量
                        ux1, uy1 = _ctm_point(a, b, ctm)
                        ux0, uy0 = _ctm_point(0.0, 0.0, ctm)
                        vx, vy = ux1 - ux0, uy1 - uy0
                        norm = math.hypot(vx, vy)
                        if norm > 1e-9:
                            dir_x, dir_y = vx / norm, vy / norm
                    elif op in ("Td", "TD") and len(nums) >= 2:
                        line_x += nums[-2]
                        line_y += nums[-1]
                        x, y = line_x, line_y
                        if op == "TD":
                            leading = -nums[-1]
                    elif op == "T*":
                        line_y -= leading or (fs * 1.2)
                        x, y = line_x, line_y
                    elif op in ("Tj", "'", '"'):
                        strs = [(o[1], o[2]) for o in operands if o[0] == "str"]
                        if strs:
                            if op in ("'", '"'):
                                line_y -= leading or (fs * 1.2)
                                x, y = line_x, line_y
                            _emit_text(strs[-1][0], strs[-1][1])
                    elif op == "TJ":
                        arrs = [o[1] for o in operands if o[0] == "arr"]
                        if arrs:
                            buf: list[str] = []
                            total_w = 0.0
                            for item in arrs[-1]:
                                if item[0] == "s":
                                    s_clean = _clean_piece(item[1])
                                    if s_clean:
                                        buf.append(s_clean)
                                    total_w += item[2]
                                elif item[0] == "k":
                                    kval = item[1]
                                    shift = -kval / 1000.0 * fs
                                    if kval <= -150 and (not buf or not buf[-1].endswith(" ")):
                                        buf.append(" ")
                                    total_w += shift
                            s_clean = _clean_piece("".join(buf))
                            if s_clean:
                                ux, uy = _ctm_point(x, y, ctm)
                                sy_scale = math.hypot(ctm[2], ctm[3]) or 1.0
                                ux2, _uy2 = _ctm_point(x + total_w * dir_x, y + total_w * dir_y, ctm)
                                frags.append((ux, uy, fs * sy_scale, ux2 - ux, s_clean))
                            x += total_w * dir_x
                            y += total_w * dir_y
                operands.clear()
                if len(operands) > 32:
                    operands = operands[-16:]
        return frags

    @staticmethod
    def _lines_from_fragments(frags: list[tuple[float, float, float, float, str]]) -> list[str]:
        """把片段按 y 聚成表格行、按 x 排序，以 Tab（大间距）或空格连接。"""
        if not frags:
            return []
        items = sorted(frags, key=lambda t: (-t[1], t[0]))
        clusters: list[list] = []  # [mean_y, min_fs, [items...]]
        for it in items:
            _x, y, fs, _adv, _txt = it
            placed = False
            for cl in clusters:
                tol = max(1.8, 0.32 * min(cl[1], fs))
                if abs(cl[0] - y) <= tol:
                    cl[2].append(it)
                    cl[0] = sum(t[1] for t in cl[2]) / len(cl[2])
                    cl[1] = min(cl[1], fs)
                    placed = True
                    break
            if not placed:
                clusters.append([y, fs, [it]])
        clusters.sort(key=lambda c: -c[0])
        out_lines: list[str] = []
        for _mean_y, _min_fs, row_items in clusters:
            row_items.sort(key=lambda t: t[0])
            buf: list[str] = []
            prev_end: float | None = None
            prev_fs = 12.0
            for x, _y, fs, adv, txt in row_items:
                end_x = x + max(0.0, adv)
                if prev_end is not None:
                    gap = x - prev_end
                    if gap > max(8.0, 1.2 * min(fs, prev_fs)):
                        if buf and not buf[-1].endswith(("\t", " ")):
                            buf.append("\t")
                    elif gap > 0.25 * min(fs, prev_fs) and not (
                        buf and buf[-1].endswith((" ", "\t"))
                    ) and not txt.startswith(" "):
                        buf.append(" ")
                buf.append(txt)
                prev_end = max(prev_end, end_x) if prev_end is not None else end_x
                prev_fs = fs
            line = "".join(buf).strip()
            if line:
                out_lines.append(line)
        return out_lines

    def extract_text(self) -> tuple[str, int, int]:
        """返回 (重建后的全文, 抽取到文本的流数, 候选内容流数)。"""
        lines: list[str] = []
        text_streams = 0
        candidates = 0
        for s, fmap in self.ordered_streams:
            if b"BT" not in s or (b"Tj" not in s and b"TJ" not in s and b"'" not in s):
                continue
            candidates += 1
            page_lines = self._lines_from_fragments(self._extract_fragments(s, fmap))
            if page_lines:
                text_streams += 1
                lines.extend(page_lines)
        text = "\n".join(lines)
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS]
        return text, text_streams, candidates


def extract_pdf_text(path: str) -> dict:
    """读取 PDF 并抽取纯文本与统计信息。

    返回 ``{"pages_estimate": int, "streams": int, "text_streams": int,
    "chars": int, "text": str}``；失败抛 ``DatasheetError``。
    """
    path_str = require_file_path(path, DatasheetError, "PDF 文件")
    try:
        with open(path_str, "rb") as f:
            data = f.read(MAX_PDF_BYTES + 1)
    except FileNotFoundError:
        raise DatasheetError(f"PDF 文件不存在: {path_str}") from None
    except OSError as exc:
        raise DatasheetError(f"PDF 文件不可读: {path_str}: {exc}") from None
    if len(data) > MAX_PDF_BYTES:
        raise DatasheetError(f"PDF 文件过大（超过 {MAX_PDF_BYTES // (1024 * 1024)} MB 上限）: {path_str}")
    if b"%PDF-" not in data[:1024]:
        raise DatasheetError(f"不是 PDF 文件（缺少 %PDF- 文件头）: {path_str}")
    if b"/Encrypt" in data:
        raise DatasheetError(f"PDF 已加密，无法提取文本: {path_str}")

    try:
        doc = _PdfTextExtractor(data)
    except DatasheetError:
        raise
    except Exception as exc:  # 防御：解析畸形对象结构时给出可读错误而非栈崩溃
        raise DatasheetError(f"PDF 结构解析失败: {path}: {type(exc).__name__}: {exc}") from None
    text, text_streams, candidates = doc.extract_text()
    if not text:
        raise DatasheetError(
            f"PDF 中没有抽取到文本（可能是扫描件/纯图片，或使用了未支持的压缩滤波器）: {path}"
        )
    pages = len(doc.pages) or len(_PAGE_TYPE_RE.findall(data))
    return {
        "pages_estimate": pages,
        "streams": len(doc.obj_streams) or candidates,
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
    "pd_max": (
        ("pdmax", "pd", "powerdissipation", "powerrating", "ratedpower", "powerwatts", "最大功耗", "额定功率"),
        "W",
    ),
    "tj_max": (
        ("tjmax", "tj", "junctiontemperaturemax", "maxjunctiontemperature", "最高结温", "最高工作结温"),
        "°C",
    ),
    "ta_max": (("tamax", "maxambienttemperature", "最大环境温度"), "°C"),
    "r_theta_ja": (
        (
            "rthetaja", "rthja", "thermalresistancejunctiontoambient",
            "junctiontoambient", "maximumjunctiontoambient", "结到环境热阻",
        ),
        "°C/W",
    ),
    "r_theta_jc": (
        ("rthetajc", "rthjc", "thermalresistancejunctiontocase", "junctiontocase", "结到外壳热阻"),
        "°C/W",
    ),
    # 只收明确带 max/上限语义的别名：裸 "VIN"/"Input Voltage" 在手册里常是测试条件或工作范围，
    # 把 VIN=4.75V 当成最大耐压属于危险错配（宁可漏报、不可错配）。
    "vin_max": (("vinmax", "inputvoltagemax", "maximuminputvoltage", "maxinputvoltage", "最大输入电压", "输入电压上限"), "V"),
    "vout": (("voutnom", "nominaloutputvoltage", "标称输出电压"), "V"),
    "iout_max": (("ioutmax", "outputcurrentmax", "maximumoutputcurrent", "maxoutputcurrent", "最大输出电流"), "A"),
    "esd_hbm_v": (("esdhbm", "esdhbmv"), "V"),
    # 无源器件/通用额定值（供 component_derating 的 rated_key 使用）
    "voltage_rating": (
        (
            "voltagerating", "ratedvoltage", "maxworkingvoltage", "maximumworkingvoltage",
            "workingvoltage", "rateddcvoltage", "耐压", "额定电压", "最大工作电压",
        ),
        "V",
    ),
    "rated_current": (("ratedcurrent", "maxratedcurrent", "额定电流"), "A"),
    "overload_voltage_max": (("overloadvoltagemax", "maxoverloadvoltage"), "V"),
}

# 描述性标签的前缀短语（压缩后匹配；限长避免吞掉正文整句）
_LABEL_PHRASES: tuple[tuple[str, str], ...] = (
    ("maximumjunctiontoambient", "r_theta_ja"),
    ("junctiontoambient", "r_theta_ja"),
    ("thermalresistancejunctiontoambient", "r_theta_ja"),
    ("junctionandstoragetemperaturerange", "tj_max"),
    ("maximumjunctiontemperature", "tj_max"),
    ("operatingjunctiontemperature", "tj_max"),
    ("drainsourcevoltage", "vds_max"),
    ("gatesourcevoltage", "vgs_max"),
    ("powerdissipation", "pd_max"),
    ("powerrating", "pd_max"),
    ("ratedpower", "pd_max"),
    ("maximuminputvoltage", "vin_max"),
    ("inputvoltagemax", "vin_max"),
    ("maximumoutputcurrent", "iout_max"),
    ("outputcurrentmax", "iout_max"),
    ("voltagerating", "voltage_rating"),
    ("ratedvoltage", "voltage_rating"),
    ("maximumworkingvoltage", "voltage_rating"),
    ("maxworkingvoltage", "voltage_rating"),
    ("ratedcurrent", "rated_current"),
    ("maxoverloadvoltage", "overload_voltage_max"),
    ("overloadvoltagemax", "overload_voltage_max"),
    ("operatingtemperature", "ta_max"),  # 仅在工作温度短语前缀且同行含上限时取最大值
)

# 仅在 Absolute Maximum Ratings（绝对最大额定值）章节内才允许映射为上限的裸标签；
# 在 Electrical Characteristics 等章节里 Input Voltage 常是测试条件（如 VIN=4.75V），绝不能全局当 vin_max。
_AMR_ONLY_LABELS: tuple[tuple[str, str], ...] = (
    ("inputvoltage", "vin_max"),
    ("supplyvoltage", "vin_max"),
    ("outputcurrent", "iout_max"),
    ("junctiontemperature", "tj_max"),
)

_AMR_END_PHRASES = (
    "electricalcharacteristics",
    "recommendedoperating",
    "operatingconditions",
    "typicalcharacteristics",
    "typicalapplication",
    "pinconfiguration",
    "packaginginformation",
    "packageinformation",
    "orderinginformation",
    "thermalcharacteristics",
)

_ALIAS_INDEX: dict[str, tuple[str, str]] = {}
for _canon, (_aliases, _unit) in _FIELD_ALIASES.items():
    for _a in _aliases:
        _ALIAS_INDEX[re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", _a)] = (_canon, _unit)


def _compact_key(key: str) -> str:
    text = key.strip().lower()
    text = text.replace("θ", "theta").replace("℃", "°c")
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", text)


def known_field_key(key: str) -> str:
    """Identify a canonical quantity or exact alias without guessing custom fields."""
    key = key.strip().lower()
    if key in _FIELD_ALIASES:
        return key
    hit = _ALIAS_INDEX.get(_compact_key(key))
    return hit[0] if hit else ""


def _default_unit(canon: str) -> str:
    return _FIELD_ALIASES[canon][1] if canon in _FIELD_ALIASES else ""


def _norm_unit(unit: str | None, default: str) -> str:
    if not unit:
        return default
    u = re.sub(r"\s+", "", unit.strip().replace("℃", "°C").replace("μ", "u").replace("µ", "u"))
    u = u.rstrip(".")
    return u or default


_KV_RE = re.compile(
    r"^[ \t]*([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fffθΘ()/·._\- ]{0,40}?)"
    r"[ \t]*[:=][ \t]*([-+]?\d+(?:\.\d+)?)[ \t]*([A-Za-zµμΩ°%/·\-]+)?[ \t]*$"
)
_TABLE_RE = re.compile(
    r"^[ \t]*([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fffθΘ()/·._\- ]{0,32}?)"
    r"[ \t]{2,}([-+]?\d+(?:\.\d+)?)[ \t]*([A-Za-zµμΩ°%/·\-]+)?[ \t]*$"
)

# 严格的整 token 数值（可带 ± 前缀，不含字母尾缀，故 10s / 10M 不会被误当数值）
_NUM_TOKEN_RE = re.compile(r"^[±+\-]?\d+(?:\.\d+)?$")
_NUM_WITH_UNIT_RE = re.compile(r"^[±+\-]?(\d+(?:\.\d+)?)\s*([A-Za-zµμΩ°%/·\-]{1,8})\.?$")
_FRAC_WATT_RE = re.compile(r"^(\d+)\s*/\s*(\d+)\s*(W|mW|WATT|WATTS)?\.?$", re.I)
_UNIT_TOKEN_RE = re.compile(r"^[A-Za-zµμΩ°%/·\-]{1,10}$")

# 规范单位换算表（注意 mW 与 MW 大小写敏感：mW=毫瓦，统一先规范化 μ/µ 与 ℃）
_UNIT_FACTORS: dict[str, dict[str, float]] = {
    "V": {"V": 1.0, "v": 1.0, "mV": 1e-3, "mv": 1e-3, "uV": 1e-6, "kV": 1e3, "kv": 1e3},
    "A": {"A": 1.0, "a": 1.0, "mA": 1e-3, "ma": 1e-3, "uA": 1e-6},
    "W": {"W": 1.0, "w": 1.0, "mW": 1e-3, "mw": 1e-3, "uW": 1e-6, "kW": 1e3, "kw": 1e3},
    "°C": {"°C": 1.0, "°c": 1.0, "C": 1.0, "c": 1.0},
    "°C/W": {"°C/W": 1.0, "°c/w": 1.0, "C/W": 1.0, "c/w": 1.0, "K/W": 1.0, "k/w": 1.0},
}
# 已知的量纲单位 token（出现这些 token 但与目标字段单位不兼容时，拒绝抽取而非回退默认单位）
_KNOWN_UNIT_TOKENS = frozenset(
    u for table in _UNIT_FACTORS.values() for u in table
) | {
    "°", "K", "ohm", "Ω", "Ω", "mΩ", "kΩ", "%", "pF", "nF", "uF", "Hz", "kHz", "MHz", "WATT", "WATTS",
}
_AMR_BARE_ALIASES = frozenset({"inputvoltage", "supplyvoltage", "outputcurrent", "junctiontemperature"})


def unit_factor(unit: str | None, expected_unit: str) -> float | None:
    """返回把 ``unit`` 换算到规范单位 ``expected_unit`` 的倍率；量纲不兼容返回 ``None``。

    空单位字符串视为调用方已按规范单位给出数值（倍率 1.0）；``expected_unit`` 为空表示未限定单位。
    """
    exp = re.sub(r"\s+", "", (expected_unit or "").strip().replace("℃", "°C").replace("μ", "u").replace("µ", "u"))
    if not exp:
        return 1.0
    u = re.sub(r"\s+", "", (unit or "").strip().replace("℃", "°C").replace("μ", "u").replace("µ", "u")).rstrip(".")
    if not u:
        return 1.0
    table = _UNIT_FACTORS.get(exp)
    if table is None:
        return 1.0 if u == exp else None
    return table.get(u)


def default_unit_for_key(key: str) -> str:
    """规范字段及已知别名使用同一单位；未收录的自定义字段返回空串。"""
    return _default_unit(known_field_key(str(key or "")))


def _clean_raw_unit(u: str) -> str:
    return re.sub(r"\s+", "", u.strip().replace("℃", "°C").replace("μ", "u").replace("µ", "u")).rstrip(".")


def _match_label_token(tok: str, in_amr: bool = False) -> tuple[str, str] | None:
    """把候选标签片段匹配到规范字段；返回 (字段名, 默认单位)。``in_amr`` 时额外放行 AMR 专属标签。"""
    ck = _compact_key(tok)
    if not ck:
        return None
    hit = _ALIAS_INDEX.get(ck)
    if hit:
        return hit
    for phrase, canon in _LABEL_PHRASES:
        if ck.startswith(phrase) and len(ck) - len(phrase) <= 26:
            return canon, _default_unit(canon)
    if in_amr:
        for alias, canon in _AMR_ONLY_LABELS:
            if ck == alias or (ck.startswith(alias) and len(ck) - len(alias) <= 16):
                return canon, _default_unit(canon)
    return None


_BARE_SYMBOL_ALIASES = frozenset({
    "vdsmax", "vds", "vdss", "vgsmax", "vgs", "vgss", "pdmax", "pd", "tjmax", "tj",
    "vinmax", "voutnom", "ioutmax",
})


def _parse_numeric_token(
    tok: str, allow_fraction: bool, expected_unit: str = ""
) -> tuple[float, str | None] | None:
    """解析严格数值 token；带单位时按 ``expected_unit`` 换算并校验量纲（不兼容返回 None）。"""
    t = tok.rstrip(",;")
    if not t or t.startswith("=") or "," in t:
        return None
    if t.endswith(".") and not t.endswith(("W.", "w.")):
        t = t[:-1]
    if _NUM_TOKEN_RE.match(t):
        val = float(t.lstrip("±"))
        return (val, None) if math.isfinite(val) else None
    mwu = _NUM_WITH_UNIT_RE.match(t)
    if mwu and "," not in t:
        val = float(mwu.group(1))
        u = _clean_raw_unit(mwu.group(2))
        factor = unit_factor(u, expected_unit) if expected_unit else None
        if expected_unit and factor is not None:
            out = val * factor
            return (out, expected_unit) if math.isfinite(out) else None
        if not expected_unit:
            all_units = {x for table in _UNIT_FACTORS.values() for x in table}
            if u in all_units:
                return (val, u) if math.isfinite(val) else None
    if allow_fraction:
        mf = _FRAC_WATT_RE.match(t)
        if mf and int(mf.group(2)) != 0:
            u = _clean_raw_unit(mf.group(3) or "W")
            factor = unit_factor(u, "W")
            if factor is None:
                return None
            val = int(mf.group(1)) / int(mf.group(2)) * factor
            if expected_unit and expected_unit != "W":
                return None
            return (val, "W") if math.isfinite(val) else None
    return None


def _numbers_after_label(rest: str, canon: str) -> tuple[float, str | None] | None:
    """从标签之后的剩余文本里提取数值并统一换算到规范单位（量纲不符或遇异量纲单位 token 拒绝）。"""
    toks = [t for t in re.split(r"[\s\t]+", rest.strip()) if t]
    expected = _default_unit(canon)
    if not toks:
        return None
    allow_frac = canon == "pd_max"
    # 最高结温范围（-55 to 150 °C）：取范围内最大值
    if canon in ("tj_max", "ta_max"):
        range_m = re.search(
            r"([-+]?\d+(?:\.\d+)?)\s*(?:to|~|～|-)\s*([-+]?\d+(?:\.\d+)?)\s*(°?\s*C)",
            rest,
            re.I,
        )
        if range_m:
            hi = max(float(range_m.group(1)), float(range_m.group(2)))
            return hi, "°C"
    nums: list[float] = []
    started = False
    tail_factor = 1.0
    for i, tok in enumerate(toks):
        pu = _parse_numeric_token(tok, allow_frac, expected)
        if pu is None:
            clean_tok = tok.rstrip(",;")
            if clean_tok != tok and clean_tok:
                pu = _parse_numeric_token(clean_tok, allow_frac, expected)
        if pu is not None:
            nums.append(pu[0])
            started = True
            continue
        if started:
            # 数值序列结束：检查紧随其后的独立单位 token（如 ° 与 C 分开、或空格分隔的 mW）
            unit_str = ""
            if tok == "°" and i + 1 < len(toks) and toks[i + 1].rstrip(".,") in ("C", "C/W"):
                unit_str = "°" + toks[i + 1].rstrip(".,")
            else:
                clean_tok = tok.rstrip(",;")
                if clean_tok in _KNOWN_UNIT_TOKENS or _clean_raw_unit(clean_tok) in _KNOWN_UNIT_TOKENS:
                    unit_str = _clean_raw_unit(clean_tok)
            if unit_str:
                factor = unit_factor(unit_str, expected)
                if factor is None:
                    return None  # 例如功率字段后面跟的是 mA/V 等异量纲单位，不能当 W 用
                tail_factor = factor
            break
    if not nums:
        return None
    nums = [n * tail_factor for n in nums]
    val = max(nums) if canon in ("tj_max", "ta_max") else (sorted(nums)[len(nums) // 2] if canon == "vout" else nums[-1])
    if not math.isfinite(val):
        return None
    return val, expected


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


_PACKAGE_ALIASES = {"8LEADSOIC": "SO8", "SOIC8": "SO8"}
_PKG_RTH_RE = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9\-]*)\s+package\b[^=\n]{0,30}=\s*(\d+(?:\.\d+)?)\s*(°?\s*C\s*/\s*W|K/W)", re.I
)
_PKG_PWR_FOR_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(mW|W|kW)\s+for\s+([A-Za-z0-9][A-Za-z0-9\-]*(?:\s+[A-Za-z0-9\-]+){0,2}?)(?=\s*(?:,|\.|;|and\b))"
)
_CHIP_SIZE_RE = re.compile(r"^\d{4,5}$")
_VOLTAGE_WITH_UNIT_RE = re.compile(r"^[-+]?\d+(?:\.\d+)?\s*([kKmMuUµμ]?V)$")


def normalize_package_name(package: str) -> str:
    """封装名归一化（去非字母数字并大写；少量明确等价写法收敛，如 8-Lead SOIC → SO8）。"""
    if not isinstance(package, str):
        raise DatasheetError("package 必须是字符串")
    norm = re.sub(r"[^A-Z0-9]", "", package.upper())
    return _PACKAGE_ALIASES.get(norm, norm)


def _parse_voltage_with_unit_token(tok: str) -> float | None:
    m = _VOLTAGE_WITH_UNIT_RE.match(tok.strip().rstrip(","))
    if not m:
        return None
    factor = unit_factor(m.group(1), "V")
    if factor is None:
        return None
    val = float(m.group(0)[: -len(m.group(1))].strip()) * factor
    return val if math.isfinite(val) else None


def parse_datasheet_fields(text: str, package: str | None = None) -> dict:
    """从数据手册纯文本里抽取关键参数与相关片段。

    识别格式：
    - ``键: 值 单位`` / ``键 = 值 单位``；带单位时换算到规范单位（如 ``100 mW`` → ``0.1 W``），
      量纲不兼容（如电压字段配 ``mA``）直接拒绝；
    - 坐标重建表格行 / 描述性标签行；``input voltage`` 等裸标签**只在** Absolute Maximum
      Ratings 章节内映射为 ``vin_max`` 等上限字段，离开该章节不映射；
    - 可选 ``package``：指定封装后额外抽取封装专属参数——封装行 ``<PKG> package ... = x °C/W``、
      注记 ``1.2 W for SOT-223``，以及 ``Type / Power Rating``、``Type / Working / Overload``
      家族矩阵中首列严格等于该封装的行。封装专属行优先于通用行（被替换的通用值记入 ``superseded``），
      未给 ``package`` 时不猜矩阵行，只把检测到的 ``available_packages`` 报给调用方。

    同名同优先级参数出现多次时**保留首次出现的值**并在 ``conflicts`` 里记录其余取值。
    """
    fields: dict[str, dict] = {}
    conflicts: dict[str, list[float]] = {}
    superseded: dict[str, list[float]] = {}
    pkg_fields: set[str] = set()
    available: set[str] = set()

    def _record(name: str, value: float, unit: str | None, line: str) -> None:
        u = _norm_unit(unit, _default_unit(name))
        if not math.isfinite(value):
            return
        if name in fields:
            if u == fields[name]["unit"] and value != fields[name]["value"]:
                if value not in conflicts.setdefault(name, []):
                    conflicts[name].append(value)
            return
        fields[name] = {"value": value, "unit": u, "line": line[:300]}

    def _record_pkg(name: str, value: float, unit: str | None, line: str) -> None:
        """封装专属参数：优先于通用抽取结果；同一封装来源内部重复且不同仍记冲突。"""
        u = _norm_unit(unit, _default_unit(name))
        if not math.isfinite(value):
            return
        if name in pkg_fields:
            _record(name, value, u, line)
            return
        if name in fields and fields[name]["value"] != value:
            superseded.setdefault(name, []).append(fields[name]["value"])
        fields[name] = {"value": value, "unit": u, "line": line[:300]}
        pkg_fields.add(name)

    if package is not None and not isinstance(package, str):
        raise DatasheetError("package 必须是字符串或 None")
    pkg_label = (package or "").strip()
    target_pkg = normalize_package_name(pkg_label) if pkg_label else ""
    if pkg_label and (len(target_pkg) > 24 or not target_pkg):
        raise DatasheetError(f"package 无效: {package!r}")

    def _empty_result() -> dict:
        return {
            "fields": fields,
            "conflicts": conflicts,
            "snippets": [],
            "package": pkg_label,
            "available_packages": [],
            "superseded": superseded,
        }

    if not isinstance(text, str):
        return _empty_result()
    norm_text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm_text.split("\n")
    handled_idx: set[int] = set()

    amr_flags: list[bool] = []
    in_amr = False
    for raw_line in lines:
        ck_line = _compact_key(raw_line)
        if ck_line.startswith("absolutemaximumrating") and len(raw_line.strip()) <= 100:
            in_amr = True
            amr_flags.append(True)
            continue
        if in_amr and any(p in ck_line for p in _AMR_END_PHRASES):
            in_amr = False
        amr_flags.append(in_amr)

    # 1) 经典 KV / 多空格表格行（同步做单位量纲校验与换算）
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or len(line) > 240:
            continue
        m = _KV_RE.match(line) or _TABLE_RE.match(line)
        if not m:
            continue
        key, value_text, unit = m.group(1), m.group(2), m.group(3)
        canon_info = _ALIAS_INDEX.get(_compact_key(key))
        if not canon_info:
            continue
        name = canon_info[0]
        expected = _default_unit(name)
        factor = unit_factor(unit, expected)
        if factor is None:
            continue
        try:
            value = float(value_text) * factor
        except (ValueError, OverflowError):
            continue
        _record(name, value, expected or unit, line)
        handled_idx.add(idx)

    # 2) 标签在前的描述性/坐标重建表格行（词前缀最短匹配 + 严格数值 token + AMR 章节作用域）
    for idx, raw_line in enumerate(lines):
        if idx in handled_idx:
            continue
        line = raw_line.strip()
        if not line or len(line) > 200:
            continue
        words = line.split()
        if len(words) < 2:
            continue
        row_amr = amr_flags[idx]
        max_n = min(len(words) - 1, 8)
        best: tuple[int, str, re.Match] | None = None
        for n in range(1, max_n + 1):
            label_str = " ".join(words[:n])
            info = _match_label_token(label_str, in_amr=row_amr)
            if info is None:
                continue
            ck_label = _compact_key(label_str)
            pat = re.compile(r"^\s*" + r"\s+".join(re.escape(w) for w in words[:n]))
            m = pat.match(raw_line.strip())
            if not m:
                continue
            rest_cand = raw_line.strip()[m.end():].lstrip()
            if info[0] == "vout" and "=" in rest_cand:
                continue
            if ck_label in _BARE_SYMBOL_ALIASES or (row_amr and ck_label in _AMR_BARE_ALIASES):
                # 裸标签后带 = / : 的多半是测试条件（如 VIN=4.75V），不当额定值
                if "=" in rest_cand or ":" in rest_cand:
                    continue
                first_tok = re.split(r"\s+", rest_cand.strip(), maxsplit=1)[0] if rest_cand.strip() else ""
                if not first_tok or _parse_numeric_token(first_tok, False) is None:
                    continue
            best = (n, info[0], m)
            break
        if best is None:
            continue
        _n_best, name, m_obj = best
        stripped_line = raw_line.strip()
        rest = stripped_line[m_obj.end() :]
        parsed_nv = _numbers_after_label(rest, name)
        if parsed_nv is None:
            continue
        value, unit = parsed_nv
        _record(name, value, unit, stripped_line)

    # 3) 封装相关模式扫描：收集可选封装提示；指定 package 时抽取封装专属行
    for raw_line in lines:
        line = raw_line.strip()
        for m in _PKG_RTH_RE.finditer(line):
            pkg_tok, num_s, unit_s = m.group(1), m.group(2), m.group(3)
            norm_p = normalize_package_name(pkg_tok)
            available.add(pkg_tok)
            factor = unit_factor(_clean_raw_unit(unit_s), "°C/W")
            if target_pkg and norm_p == target_pkg and factor is not None:
                _record_pkg("r_theta_ja", float(num_s) * factor, "°C/W", line)

    # 注记中的封装专属功耗（跨行拼接窗口搜索，匹配子句原文入 line）
    for idx in range(len(lines)):
        window = lines[idx] + (" " + lines[idx + 1] if idx + 1 < len(lines) else "")
        for m in _PKG_PWR_FOR_RE.finditer(window):
            val_s, unit_s, pkg_tok = m.group(1), m.group(2), m.group(3).strip()
            norm_p = normalize_package_name(pkg_tok)
            available.add(pkg_tok)
            if not target_pkg or norm_p != target_pkg:
                continue
            factor = unit_factor(unit_s, "W")
            if factor is None:
                continue
            _record_pkg("pd_max", float(val_s) * factor, "W", m.group(0))

    # 家族矩阵表（首列为封装型号 Type/Package）
    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        if len(line) > 220:
            continue
        ck1 = _compact_key(line)
        ck2 = _compact_key(lines[i + 1].strip()) if i + 1 < len(lines) and len(lines[i + 1].strip()) < 140 else ""
        is_power_hdr = ("powerrating" in ck1 or "ratedpower" in ck1) and (
            "type" in ck1 or "package" in ck1 or "size" in ck1
        )
        wrapped_v = ck2.startswith("voltage")
        is_ratings_hdr = (
            ("working" in ck1 and "overload" in ck1 and (wrapped_v or "voltage" in ck1))
            or ("workingvoltage" in ck1 and "type" in ck1)
        )
        if not is_power_hdr and not is_ratings_hdr:
            continue
        start = i + 2 if (is_ratings_hdr and wrapped_v) else i + 1
        for j in range(start, min(len(lines), start + 30)):
            row = lines[j].strip()
            if re.match(r"^\d+\.\s+[A-Za-z\u4e00-\u9fff]", row):
                break
            toks = row.split()
            if not toks or len(toks) < 2:
                continue
            first_norm = normalize_package_name(toks[0])
            if _CHIP_SIZE_RE.match(toks[0]):
                available.add(toks[0])
            if not target_pkg or first_norm != target_pkg:
                continue
            if is_power_hdr:
                pn = _parse_numeric_token(toks[1], True, "W")
                if pn is not None:
                    _record_pkg("pd_max", pn[0], "W", row)
            else:
                if len(toks) < 3:
                    continue
                v_work = _parse_voltage_with_unit_token(toks[1])
                v_over = _parse_voltage_with_unit_token(toks[2])
                if v_work is not None and v_over is not None:
                    _record_pkg("voltage_rating", v_work, "V", row)
                    _record_pkg("overload_voltage_max", v_over, "V", row)

    snippets: list[str] = []
    for raw_line in lines:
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
    return {
        "fields": fields,
        "conflicts": conflicts,
        "snippets": snippets,
        "package": pkg_label,
        "available_packages": sorted(available),
        "superseded": superseded,
    }


# --------------------------------------------------------------------------
# 数据手册快照（离线归档，供降额 / 热预算断言使用）
# --------------------------------------------------------------------------

def parse_datasheet_float(token: str) -> float:
    """下溢与溢出一样交由逐料有限性校验处理，避免非零额定值或热阻被静默写成零。"""
    value = float(token)
    if value == 0 and any("1" <= c <= "9" for c in token.lower().partition("e")[0]):
        return math.nan
    return value


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # JSON 整数可能超出后续单位换算所能表示的浮点范围。
        return False


class _PdfSourceError(DatasheetError):
    """区分来源错误，盲审仅展示类别，不回显输入内容。"""


def _normalize_datasheet_part(lcsc: str, entry: Any) -> dict:
    if not isinstance(entry, dict):
        raise DatasheetError(f"parts[{lcsc}] 必须是对象")
    fields = entry.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise DatasheetError(f"parts[{lcsc}].fields 必须是非空对象（字段名 → 数值或 {{value, unit}}）")
    norm_fields: dict[str, dict] = {}
    for fname, fval in fields.items():
        if not isinstance(fname, str) or not fname.strip():
            raise DatasheetError(f"parts[{lcsc}].fields 的字段名必须是非空字符串")
        field_key = fname.strip().lower()
        if field_key in norm_fields:
            raise DatasheetError(f"parts[{lcsc}].fields 存在归一后重复的字段: {fname!r}")
        if _finite(fval):
            norm_fields[field_key] = {"value": float(fval), "unit": ""}
        elif isinstance(fval, dict) and _finite(fval.get("value")):
            unit = fval.get("unit", "")
            if not isinstance(unit, str):
                raise DatasheetError(f"parts[{lcsc}].fields[{fname}].unit 必须是字符串")
            line_txt = fval.get("line", "")
            if line_txt is not None and not isinstance(line_txt, str):
                raise DatasheetError(f"parts[{lcsc}].fields[{fname}].line 必须是字符串")
            norm_fields[field_key] = {
                "value": float(fval["value"]),
                "unit": unit,
                "line": (line_txt or "")[:300],
            }
        else:
            raise DatasheetError(
                f"parts[{lcsc}].fields[{fname}] 必须是有限数值或含有限 value 的对象"
            )
    pkg_val = entry.get("package", "")
    if pkg_val is not None and not isinstance(pkg_val, str):
        raise DatasheetError(f"parts[{lcsc}].package 必须是字符串")
    mpn = entry.get("mpn")
    if mpn is not None and not isinstance(mpn, str):
        raise DatasheetError(f"parts[{lcsc}].mpn 必须是字符串")
    pdf = entry.get("pdf")
    digest = entry.get("pdf_sha256")
    if pdf is not None and not isinstance(pdf, str):
        raise _PdfSourceError(f"parts[{lcsc}].pdf 必须是字符串")
    elif digest is not None and (
        not isinstance(digest, str) or (digest and not re.fullmatch(r"[0-9A-Fa-f]{64}", digest.strip()))
    ):
        raise _PdfSourceError(f"parts[{lcsc}].pdf_sha256 必须是 64 位十六进制字符串或空串")
    return {
        "mpn": (mpn or "").strip(),
        "pdf": pdf or "",
        "pdf_sha256": (digest or "").strip().lower(),
        "package": pkg_val or "",
        "fields": norm_fields,
    }


def validate_datasheet_snapshot(data: Any, *, isolate_bad_sources: bool = False) -> dict:
    """校验 datasheet-snapshot.json：按立创编号归档手册字段值。"""
    if not isinstance(data, dict):
        raise DatasheetError(f"快照顶层必须是 JSON 对象，实际为 {type(data).__name__}")
    if not supported_schema(data.get("schema")):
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
        try:
            normalized[upper] = _normalize_datasheet_part(lcsc, entry)
        except DatasheetError as exc:
            if not isolate_bad_sources:
                raise
            # 仅隔离单个编号内的错误。编号冲突和文档结构错误仍拒绝整份快照。
            normalized[upper] = {
                "source_error": str(exc),
                "invalid_pdf": isinstance(exc, _PdfSourceError),
                "fields": {},
            }
    return {
        "schema": 1,
        "captured_at": str(data.get("captured_at") or ""),
        "source": str(data.get("source") or ""),
        "parts": normalized,
    }


def load_datasheet_snapshot(path: str, *, isolate_bad_sources: bool = False) -> dict:
    """读取并校验 datasheet-snapshot.json。"""
    import json

    path_str = require_file_path(path, DatasheetError, "快照文件")
    try:
        with open(path_str, encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError:
        raise DatasheetError(f"快照文件不存在: {path_str}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DatasheetError(f"快照文件不可读: {path_str}: {exc}") from None
    try:
        data = json.loads(text, object_pairs_hook=unique_fields, parse_float=parse_datasheet_float)
    except (ValueError, RecursionError) as exc:
        raise DatasheetError(f"快照不是合法 JSON: {path_str}: {exc}") from None
    return validate_datasheet_snapshot(data, isolate_bad_sources=isolate_bad_sources)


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


def field_value_as(field: dict | None, expected_unit: str) -> tuple[float | None, str]:
    """按目标单位读取快照字段：自动换算兼容单位（如 mW→W），量纲不符返回可读原因。

    返回 ``(value, error)``；成功时 ``error == ""``，失败时 ``value is None``。
    """
    if not isinstance(field, dict) or not _finite(field.get("value")):
        return None, "字段缺失或 value 非有限数值"
    unit = field.get("unit", "")
    factor = unit_factor(unit, expected_unit)
    if factor is None:
        return None, f"字段单位 {unit or '(空)'} 与期望单位 {expected_unit} 量纲不兼容"
    # 以十进制移动单位前缀，避免微安等换算在降额边界引入额外舍入。
    # 合并与盲审也会单独调用这里，不继承调用方的金额显示精度。
    raw_val = field["value"]
    val = float(DecimalContext(prec=40).multiply(Decimal(str(raw_val)), Decimal(str(factor))))
    if not math.isfinite(val) or (raw_val != 0 and val == 0.0):
        return None, "换算后数值非有限值或下溢为零"
    return val, ""


def _sha256_file(path: str) -> str:
    path_str = require_file_path(path, DatasheetError, "PDF 文件")
    h = hashlib.sha256()
    try:
        with open(path_str, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError as exc:
        raise DatasheetError(f"无法读取 PDF 计算 sha256: {path_str}: {exc}") from None
    return h.hexdigest()


def build_datasheet_part_entry(
    pdf_path: str,
    parsed: dict,
    *,
    lcsc: str,
    mpn: str = "",
    package: str | None = None,
    include_conflicted: bool = False,
) -> tuple[dict, list[str]]:
    """把 `parse_datasheet_fields` 的结果组装为快照 parts 条目。

    默认**排除**出现在 `conflicts` 中的字段（多值冲突时不替工程师拍板，留作 UNVERIFIABLE 更安全）；
    返回 ``(entry, skipped_conflicted_keys)``。若过滤后没有任何字段可写入则抛 `DatasheetError`。
    """
    if not isinstance(lcsc, str) or not lcsc.strip() or any(ch.isspace() for ch in lcsc.strip()):
        raise DatasheetError(f"生成手册快照需要有效的立创编号（不含空白），实际 {lcsc!r}")
    code = lcsc.strip().upper()
    raw_fields = parsed.get("fields") if isinstance(parsed, dict) else None
    raw_conflicts = parsed.get("conflicts") if isinstance(parsed, dict) else {}
    if not isinstance(raw_fields, dict) or not isinstance(raw_conflicts, dict):
        raise DatasheetError("parsed 缺少有效的 fields / conflicts 字典")
    conflict_keys = {k for k, vals in raw_conflicts.items() if vals}
    skipped = sorted(k for k in raw_fields if k in conflict_keys) if not include_conflicted else []
    fields: dict[str, dict] = {}
    for k, fobj in raw_fields.items():
        if k in skipped or not isinstance(fobj, dict) or not _finite(fobj.get("value")):
            continue
        unit = fobj.get("unit", "")
        line_txt = fobj.get("line", "")
        fields[str(k).strip().lower()] = {
            "value": float(fobj["value"]),
            "unit": unit if isinstance(unit, str) else "",
            "line": (line_txt if isinstance(line_txt, str) else "")[:300],
        }
    if not fields:
        extra = f"（冲突已排除字段: {', '.join(skipped)}；如确认取首次值可显式加 --include-conflicted）" if skipped else ""
        raise DatasheetError(f"PDF 未抽取出可写入快照的额定/热参数字段{extra}，拒绝生成空快照")
    if package is not None:
        if not isinstance(package, str):
            raise DatasheetError(f"生成手册快照时 package 必须是字符串，实际 {type(package).__name__}")
        pkg_label = package
    else:
        parsed_pkg = parsed.get("package")
        if parsed_pkg is not None and not isinstance(parsed_pkg, str):
            raise DatasheetError(f"parsed.package 必须是字符串，实际 {type(parsed_pkg).__name__}")
        pkg_label = parsed_pkg or ""
    path_str = require_file_path(pdf_path, DatasheetError, "PDF 文件")
    entry = {
        "mpn": mpn,
        "pdf": path_str,
        "pdf_sha256": _sha256_file(path_str),
        "package": pkg_label,
        "fields": fields,
    }
    norm_entry = validate_datasheet_snapshot({"parts": {code: entry}})["parts"][code]
    return norm_entry, skipped


def merge_datasheet_snapshot(
    base_snapshot: dict | None,
    lcsc: str,
    entry: dict,
    *,
    overwrite_fields: bool = False,
    captured_at: str | None = None,
    source: str = "pdf-extract",
) -> dict:
    """把单个型号的手册条目合并进 `datasheet-snapshot.json`（纯内存操作，调用方原子落盘）。

    - 合并前对 `base_snapshot` 与 `entry` 做完整校验；失败抛 `DatasheetError`，调用方原文件不受影响；
    - 同编号已存在且非空型号或封装不一致 → 拒绝；
    - 同名字段换算后数值不同或自定义字段单位不同：默认拒绝并提示 `--overwrite-fields`。
    """
    if not isinstance(lcsc, str) or not lcsc.strip() or any(ch.isspace() for ch in lcsc.strip()):
        raise DatasheetError(f"合并手册快照需要有效的立创编号（不含空白），实际 {lcsc!r}")
    if source is not None and not isinstance(source, str):
        raise DatasheetError(f"合并手册快照时 source 必须是字符串，实际 {type(source).__name__}")
    code = lcsc.strip().upper()
    new_entry = validate_datasheet_snapshot({"parts": {code: entry}})["parts"][code]
    now_iso = captured_at or datetime.now().astimezone().isoformat(timespec="seconds")

    if base_snapshot is None:
        result = {
            "schema": 1,
            "captured_at": now_iso,
            "source": source or "",
            "parts": {code: new_entry},
        }
        return validate_datasheet_snapshot(result)

    base = validate_datasheet_snapshot(base_snapshot)
    result = copy.deepcopy(base)
    result["captured_at"] = now_iso
    old_src = result.get("source") or ""
    result["source"] = old_src if (not source or source in old_src) else (f"{old_src}; {source}" if old_src else source)
    parts = result["parts"]
    if code not in parts:
        parts[code] = new_entry
        return validate_datasheet_snapshot(result)

    old_entry = parts[code]
    old_mpn, new_mpn = old_entry["mpn"], new_entry["mpn"]
    if old_mpn and new_mpn and old_mpn != new_mpn:
        raise DatasheetError(
            f"{code} 在既有快照中的型号 {old_mpn} 与本次型号 {new_mpn} 不一致，拒绝合并，请核对立创编号和 MPN"
        )
    old_pkg = str(old_entry.get("package") or "").strip()
    new_pkg = str(new_entry.get("package") or "").strip()
    if old_pkg and new_pkg and normalize_package_name(old_pkg) != normalize_package_name(new_pkg):
        raise DatasheetError(
            f"{code} 在既有快照中的封装为 {old_pkg}，与本次抽取封装 {new_pkg} 不一致，拒绝混入同一料号"
        )
    old_fields = old_entry["fields"]
    retained = set(old_fields)
    for k, fv in new_entry["fields"].items():
        if k not in old_fields:
            old_fields[k] = fv
            continue
        ov = old_fields[k]
        exp_u = default_unit_for_key(k)
        # 自定义字段的施加值按快照原单位解释，不能只比较数字，也不能猜测换算方向。
        comparable = bool(exp_u) or ov["unit"].strip() == fv["unit"].strip()
        ov_val, ov_err = field_value_as(ov, exp_u)
        nv_val, nv_err = field_value_as(fv, exp_u)
        same = (
            comparable and ov_err == "" and nv_err == "" and ov_val is not None and nv_val is not None
            # 单位前缀已按十进制换算。合并复核记录不能用测量容差忽略限值修订。
            and ov_val == nv_val
        )
        if same:
            continue  # 数值一致时保留原已审阅字段（含原出处说明）
        if not overwrite_fields:
            raise DatasheetError(
                f"{code}.{k} 已有值 {ov.get('value')} {ov.get('unit', '')}，本次为 "
                f"{fv.get('value')} {fv.get('unit', '')}；为避免静默覆盖已复核值已拒绝合并，"
                f"确认更新请显式加 --overwrite-fields"
            )
        old_fields[k] = fv
        retained.remove(k)

    # 每个料号只有一组 PDF 出处。未改值的字段还保留原文行，不能改挂到另一版手册。
    if not retained:
        for key in ("pdf", "pdf_sha256"):
            old_entry[key] = new_entry[key]
    elif len(retained) < len(old_fields):
        old_hash = old_entry["pdf_sha256"]
        new_hash = new_entry["pdf_sha256"]
        if old_hash != new_hash or (not old_hash and old_entry["pdf"] != new_entry["pdf"]):
            raise DatasheetError(
                f"{code} 合并后将混用不同或无法核实的 PDF 来源，旧字段仍有 {', '.join(sorted(retained))}。"
                "请用同一份手册补录，或将新版另存为独立快照后复核"
            )
    if new_pkg:
        old_entry["package"] = new_pkg
    if new_mpn:
        old_entry["mpn"] = new_mpn
    return validate_datasheet_snapshot(result)
