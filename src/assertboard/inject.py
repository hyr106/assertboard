"""缺陷注入对照实验（案例 2）。

目的
----
量化断言集对**已知缺陷**的检出能力：检出率、定位精度、误报率，
并暴露断言集自身的盲区。

注入方式（必须如实声明）
------------------------
本模块**不操作 EDA 客户端**，而是复制案例 1 的工程文件后，用脚本精确改写
导出文件与 PCB 文件（网表 JSON / .epcb2 / BOM xlsx / 坐标 xlsx / Gerber zip）。
因此：
- 注入的缺陷是「真实可能发生的缺陷类别」，但**不是**在 EDA 里重新画出来的；
- 改写保持文件格式合法，解析器能正常读取（否则实验无效）；
- 原始案例目录**只读**，绝不被修改。

评估口径
--------
- 基线：原始案例的 FAIL 集合（案例 1 本身含 4 处真实缺陷）。
- 检出：变体报告出现**基线之外的新 FAIL**。
- 命中：新 FAIL 中包含该缺陷的预期断言（expected）。
- 漏检：expected 中的断言未 FAIL —— 断言集盲区。
- 附带检出：新 FAIL 中不在 expected 内。可能是该缺陷的真实连带影响
  （如改网表会让 PCB 同步断言 FAIL），也可能是误报，**需人工判定**，不自动算误报。
- 误报：只由 `D00-clean`（不注入任何缺陷的对照变体）检验——它不应产生任何新 FAIL。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape as _xml_escape

from .assertion import Verdict
from .cli import _write_text_atomic
from .engine import load_assertions, run_case
from .evidence.xlsx_reader import read_xlsx_dicts, read_xlsx_rows


def _safe_text(value: object) -> str:
    """安全转字符串（容忍异常 __str__ 与超大整数）并剔除孤立代理字符。"""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _md_cell(value: object) -> str:
    return _safe_text(value).replace("\n", " ").replace("|", "\\|")


def _col_letters_to_index(col: str) -> int | None:
    if not isinstance(col, str) or not re.fullmatch(r"[A-Za-z]+", col) or len(col) > 3:
        return None
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1

# --------------------------------------------------------------------------
# 文件改写工具
# --------------------------------------------------------------------------


def _edit_netlist(path: str, fn: Callable[[dict], None]) -> None:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    fn(data)
    _write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2))


def _comp(data: dict, designator: str) -> dict:
    for c in (data.get("components") or {}).values():
        if (c.get("props") or {}).get("Designator") == designator:
            return c
    raise KeyError(f"网表中找不到器件 {designator}")


def _rewrite_pcb(path: str, fn: Callable[[dict, dict], object]) -> None:
    """逐行改写 .epcb2。

    fn(head, body) 返回：
      None    保留原行
      "drop"  删除该行
      dict    用新 body 替换
    """
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().split("\n")

    # 先建立 componentId -> 位号 映射（ATTR key=Designator 的 parentId）
    designator_of: dict[str, str] = {}
    for line in lines:
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw)
            body = json.loads(rest.rstrip("|")) if rest.strip() else {}
        except (ValueError, RecursionError):
            continue
        if not isinstance(head, dict) or not isinstance(body, dict):
            continue
        if head.get("type") == "ATTR" and body.get("key") == "Designator":
            designator_of[str(body.get("parentId", ""))] = str(body.get("value", ""))

    out: list[str] = []
    for line in lines:
        if not line.strip():
            out.append(line)
            continue
        head_raw, _, rest = line.partition("||")
        try:
            head = json.loads(head_raw)
        except (ValueError, RecursionError):
            out.append(line)
            continue
        body_raw = rest.rstrip("|")
        try:
            body = json.loads(body_raw) if body_raw.strip() else {}
        except (ValueError, RecursionError):
            out.append(line)
            continue
        if not isinstance(head, dict) or not isinstance(body, dict):
            out.append(line)
            continue

        # 把位号注入 head，便于 fn 使用。
        # 注意：PAD_NET 的 id 是 JSON 数组字符串，位号要取其中的 componentId，
        # 不能直接拿整个 id 去查（否则匹配不到，注入会静默失效）。
        cid = str(head.get("id", ""))
        if head.get("type") == "PAD_NET":
            rid = _parse_id(head.get("id"))
            if len(rid) >= 2:
                cid = rid[1]
        head["_designator"] = designator_of.get(cid, "")
        res = fn(head, body)
        head.pop("_designator", None)

        if res is None:
            out.append(line)
        elif res == "drop":
            continue
        else:
            out.append(
                json.dumps(head, ensure_ascii=False, separators=(",", ":"))
                + "||"
                + json.dumps(res, ensure_ascii=False, separators=(",", ":"))
                + "|"
            )

    _write_text_atomic(path, "\n".join(out))


def _parse_id(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str) and raw.startswith("["):
        try:
            v = json.loads(raw)
            if isinstance(v, list):
                return [str(x) for x in v]
        except (ValueError, RecursionError):
            pass
    return []


def _rewrite_zip_atomic(path: str, rewrite) -> None:
    """原子重写 zip 变体：独立临时文件、落盘前 fsync、保留权限，失败时清理临时文件。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory)
    os.close(fd)
    try:
        with open(tmp, "wb") as raw:
            with zipfile.ZipFile(path) as src, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as dst:
                rewrite(src, dst)
            raw.flush()
            os.fsync(raw.fileno())
        if existing_mode is not None:
            os.chmod(tmp, existing_mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_bytes_atomic(path: str, data: bytes) -> None:
    """原子重写二进制变体：落盘前 fsync、保留权限，失败时保留原文件并清理临时文件。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp, existing_mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _xlsx_rewrite(path: str, sheet_xml: str, shared_xml: str | None = None) -> None:
    """把改写后的 sheet1.xml（及可选的 sharedStrings.xml）写回 xlsx。"""
    def _rewrite(src: zipfile.ZipFile, dst: zipfile.ZipFile) -> None:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = sheet_xml.encode("utf-8")
            elif shared_xml is not None and item.filename == "xl/sharedStrings.xml":
                data = shared_xml.encode("utf-8")
            dst.writestr(item, data)

    _rewrite_zip_atomic(path, _rewrite)


def _xlsx_row_numbers(path: str) -> list[int]:
    """按出现顺序返回 sheet1 中每个 <row> 的 r 属性。"""
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    return [int(m) for m in re.findall(r'<row r="(\d+)"', xml)]


_ROW_SPAN_RE = re.compile(r"<row\b[^>]*?(?:/>|>.*?</row>)", re.DOTALL)
_CELL_SPAN_RE = re.compile(r"<c\b[^>]*?(?:/>|>.*?</c>)", re.DOTALL)


def _xlsx_sheet_region(xml: str) -> tuple[int, int] | None:
    m = re.search(r"<sheetData\b[^>]*>(.*)</sheetData>", xml, flags=re.DOTALL)
    if m is None:
        return None
    return m.start(1), m.end(1)


def _xlsx_row_dict(path: str, line: list[str], header: list[str]) -> dict[str, str]:
    """与 read_xlsx_dicts 完全一致的表头映射规则。"""
    rec: dict[str, str] = {}
    for i, name in enumerate(header):
        if not name or name in rec:
            continue
        rec[name] = line[i] if i < len(line) else ""
    return rec


def _xlsx_target_row_span(
    path: str,
    xml: str,
    predicate: Callable[[dict], bool],
) -> tuple[int, int, int] | None:
    """定位满足 predicate 的首个非空数据行的 (start, end, row_no)。

    与 read_xlsx_rows 行序一一对应后再筛空行，避免空行/无 r 行导致 row_numbers 与 dicts 错位误删/误改。
    """
    rows = read_xlsx_rows(path)
    if not rows:
        return None
    region = _xlsx_sheet_region(xml)
    if region is None:
        return None
    s, e = region
    spans = list(_ROW_SPAN_RE.finditer(xml[s:e]))
    if len(spans) != len(rows):
        return None
    header = rows[0]
    for row_idx in range(1, len(rows)):
        rec = _xlsx_row_dict(path, rows[row_idx], header)
        if not any(v.strip() for v in rec.values()):
            continue
        if predicate(rec):
            m = spans[row_idx]
            row_block = xml[s + m.start() : s + m.end()]
            head_open = row_block[: row_block.index(">") + 1] if ">" in row_block else row_block
            rm = re.search(r'\br="(\d+)"', head_open)
            row_no = int(rm.group(1)) if rm else (row_idx + 1)
            if row_no <= 0:
                row_no = row_idx + 1
            return s + m.start(), s + m.end(), row_no
    return None


def _xlsx_delete_row(path: str, predicate: Callable[[dict], bool]) -> int:
    """删除第一个满足 predicate 的数据行。返回被删行号（0 表示未删除）。"""
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    found = _xlsx_target_row_span(path, xml, predicate)
    if found is None:
        return 0
    start, end, row_no = found
    new_xml = xml[:start] + xml[end:]
    _xlsx_rewrite(path, new_xml)
    return row_no


def _xlsx_set_cell_text(path: str, row_predicate: Callable[[dict], bool], column: str, new_text: str) -> bool:
    """把指定行的某列单元格文本改为 new_text。

    不直接改 sharedStrings 既有条目（可能被其它单元格共享），而是追加一个新条目、
    把目标单元格重写为 t="s" 并指向新索引（兼容原数值/inlineStr/自闭合单元格），
    行列定位均按 XML 区间与 read_xlsx_rows 同源映射，空行不再引起错位。
    """
    if not isinstance(new_text, str) or "\x00" in new_text:
        raise ValueError("new_text 必须是不含 NUL 的字符串")
    try:
        new_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("new_text 不能包含孤立代理字符（非法 XML 字符）") from exc
    target_col = _col_letters_to_index(column)
    if target_col is None:
        return False

    dicts = read_xlsx_dicts(path)
    if not dicts:
        return False
    # 先确认存在匹配行（保持 predicate 按 read_xlsx_dicts 顺序短路求值的语义）
    match_idx = None
    for i, rec in enumerate(dicts):
        if row_predicate(rec):
            match_idx = i
            break
    if match_idx is None:
        return False

    # 用与 _xlsx_target_row_span 相同的非空行序列定位第 match_idx 个匹配行
    rows = read_xlsx_rows(path)
    header = rows[0] if rows else []
    nonempty_row_positions = [
        row_idx
        for row_idx in range(1, len(rows))
        if any(v.strip() for v in _xlsx_row_dict(path, rows[row_idx], header).values())
    ]
    if len(nonempty_row_positions) != len(dicts) or match_idx >= len(nonempty_row_positions):
        return False
    target_row_idx = nonempty_row_positions[match_idx]

    with zipfile.ZipFile(path) as zf:
        sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        shared_xml = zf.read("xl/sharedStrings.xml").decode("utf-8")

    region = _xlsx_sheet_region(sheet_xml)
    if region is None:
        return False
    s, e = region
    spans = list(_ROW_SPAN_RE.finditer(sheet_xml[s:e]))
    if len(spans) != len(rows) or target_row_idx >= len(spans):
        return False
    m = spans[target_row_idx]
    row_start, row_end = s + m.start(), s + m.end()
    row_block = sheet_xml[row_start:row_end]

    # 与 xlsx_reader 相同的列下标规则：有 r 用 r 字母，无 r 顺延前一列（首格为 0）
    cell_spans = list(_CELL_SPAN_RE.finditer(row_block))
    target_cell = None
    prev_col = -1
    for cm in cell_spans:
        cell_block = cm.group(0)
        open_end = cell_block.index(">") + 1
        open_tag = cell_block[:open_end]
        cref_m = re.search(r'\br="([A-Za-z]+)\d+"', open_tag)
        col_idx = (_col_letters_to_index(cref_m.group(1)) if cref_m else None)
        if col_idx is None:
            col_idx = prev_col + 1
        prev_col = col_idx
        if col_idx == target_col:
            target_cell = (cm.start(), cm.end(), open_tag)
            break
    if target_cell is None:
        return False

    new_index = len(re.findall(r"<si(?:\s[^>]*)?(?:/>|>)", shared_xml))
    close_at = shared_xml.rfind("</sst>")
    if close_at < 0:
        return False
    escaped = _xml_escape(new_text)
    new_si = f'<si><t xml:space="preserve">{escaped}</t></si>'
    new_shared_xml = shared_xml[:close_at] + new_si + shared_xml[close_at:]

    _, _, open_tag = target_cell
    attrs = re.sub(r'\s+t="[^"]*"', "", open_tag[2:-1])
    attrs = re.sub(r"\s+t='[^']*'", "", attrs)
    new_cell_xml = f'<c{attrs} t="s"><v>{new_index}</v></c>'
    c0, c1, _ = target_cell
    new_row_block = row_block[:c0] + new_cell_xml + row_block[c1:]
    new_sheet_xml = sheet_xml[:row_start] + new_row_block + sheet_xml[row_end:]
    _xlsx_rewrite(path, new_sheet_xml, new_shared_xml)
    return True

# --------------------------------------------------------------------------
# 缺陷定义
# --------------------------------------------------------------------------


class InjectionError(RuntimeError):
    """注入未生效或注入后文件不可解析。"""


@dataclass
class Defect:
    """一种注入缺陷。"""

    id: str
    name: str
    layer: str  # netlist / pcb / bom / cpl / gerber / control
    description: str
    apply: Callable[[str], None]  # 参数为变体案例目录
    expected: list[str] = field(default_factory=list)
    note: str = ""
    verify: Callable[[str], bool] | None = None  # 注入后回读校验；None 表示无需校验
    case: str = "breath-led"  # 该缺陷适用的案例（位号与网络名是案例专属的）


def _find_in(case: str, sub: str, suffix: str) -> str:
    """在案例的某个子目录里找唯一匹配后缀的文件。

    路径不写死案例名：案例 1 用 breath-led-*.xlsx，案例 3 用 i2c-pullup-min-*.xlsx，
    写死会让注入器只对一块板有效。
    """
    d = os.path.join(case, sub)
    if not os.path.isdir(d):
        raise InjectionError(f"案例缺少目录: {d}")
    hits = sorted(
        f
        for f in os.listdir(d)
        if f.endswith(suffix) and os.path.isfile(os.path.join(d, f))
    )
    if len(hits) != 1:
        raise InjectionError(f"{d} 中匹配 {suffix} 的文件应恰好 1 个，实际 {len(hits)} 个: {hits}")
    return os.path.join(d, hits[0])


def _netlist_path(case: str) -> str:
    return _find_in(case, "export", "-netlist.net")


def _pcb_path(case: str) -> str:
    return _find_in(case, "pcb", ".epcb2")


def _bom_path(case: str) -> str:
    return _find_in(case, "export", "-bom.xlsx")


def _cpl_path(case: str) -> str:
    return _find_in(case, "export", "-cpl.xlsx")


def _gerber_path(case: str) -> str:
    return _find_in(case, "export", "-gerber.zip")


def _d01(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "R8")["props"]["Value"] = "1kΩ"

    _edit_netlist(_netlist_path(case), fn)


def _d02(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "R8")["props"]["Supplier Footprint"] = "0402"

    _edit_netlist(_netlist_path(case), fn)


def _d03(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "U2")["pinInfoMap"]["8"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _d04(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "J1")["pinInfoMap"]["B4A9"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _d05(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "C3")["props"]["Supplier Part"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _d06(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "U1")["pinInfoMap"]["7"]["net"] = "N1_TH"

    _edit_netlist(_netlist_path(case), fn)


def _d07(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") != "PAD_NET":
            return None
        rid = _parse_id(head.get("id"))
        if len(rid) >= 4 and head.get("_designator") == "C1" and rid[2] == "2":
            body["padNet"] = "VCC"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _d08(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and body.get("netName") == "N2_LED":
            return "drop"
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _d09(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "COMPONENT" and head.get("_designator") == "J2":
            body["x"] = 1700  # 板框宽 1575mil，移出板外
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _d10(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and body.get("netName") == "N2_LED":
            body["width"] = 3  # 低于设计规则 stroMin=5mil
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _des_in(rec: dict, designator: str) -> bool:
    """BOM 的 Designator 可能是 "C1,C2" 这类合并写法。"""
    parts = [p.strip() for p in str(rec.get("Designator", "")).replace(";", ",").split(",")]
    return designator in parts


def _d11(case: str) -> None:
    _xlsx_delete_row(_bom_path(case), lambda r: _des_in(r, "C6"))


def _d12(case: str) -> None:
    _xlsx_set_cell_text(_cpl_path(case), lambda r: _des_in(r, "C6"), "A", "C66")


def _d13(case: str) -> None:
    path = _gerber_path(case)
    with open(path, "rb") as f:
        data = bytearray(f.read())
    data[0:4] = b"PK\x05\x06"  # 空 zip 的魔数，破坏 ZIP 结构
    _write_bytes_atomic(path, bytes(data))


# --------------------------------------------------------------------------
# 注入后回读校验（不把「脚本跑完」当作「注入成功」）
# --------------------------------------------------------------------------



def _verify_netlist_pin(case: str, designator: str, pin: str, want_net: str) -> bool:
    from .evidence import load_netlist

    c = load_netlist(_netlist_path(case)).by_designator(designator)
    p = c.pin(pin) if c else None
    return p is not None and p.net == want_net


def _verify_pcb_pad_net(case: str, designator: str, pin: str, want_net: str) -> bool:
    from .evidence import load_pcb

    pad = load_pcb(_pcb_path(case)).pad(designator, pin)
    return pad is not None and pad.net == want_net


def _verify_pcb_no_track(case: str, net: str) -> bool:
    from .evidence import load_pcb

    return len(load_pcb(_pcb_path(case)).tracks_of(net)) == 0


def _verify_pcb_comp_x(case: str, designator: str, want_x: float) -> bool:
    from .evidence import load_pcb

    c = load_pcb(_pcb_path(case)).components.get(designator)
    return c is not None and abs(c.x_mil - want_x) < 1e-6


def _verify_pcb_track_width(case: str, net: str, want_width: float) -> bool:
    from .evidence import load_pcb

    ts = load_pcb(_pcb_path(case)).tracks_of(net)
    return bool(ts) and all(abs(t.width_mil - want_width) < 1e-6 for t in ts)


def _verify_bom_missing(case: str, designator: str) -> bool:
    from .evidence import load_bom

    for row in load_bom(_bom_path(case)):
        parts = [p.strip() for p in str(row.designator).replace(";", ",").split(",")]
        if designator in parts:
            return False
    return True


def _verify_cpl_renamed(case: str, old: str, new: str) -> bool:
    from .evidence import load_cpl

    des = {str(r.designator).strip() for r in load_cpl(_cpl_path(case))}
    return new in des and old not in des


def _verify_gerber_magic_broken(case: str) -> bool:
    from .evidence import check_file_magic

    ok, _ = check_file_magic(_gerber_path(case))
    return not ok


def _verify_bom_footprint(case: str, designator: str, want: str) -> bool:
    for row in read_xlsx_dicts(_bom_path(case)):
        parts = [p.strip() for p in str(row.get("Designator", "")).replace(";", ",").split(",")]
        if designator in parts:
            return str(row.get("Footprint", "")).strip() == want
    return False


# --------------------------------------------------------------------------
# 案例 3（i2c-pullup-min）专用缺陷
#
# 规划点名的四类缺陷里，案例 1 已覆盖「电源引脚漏接」（D03）与「封装与意图不符」（D02），
# 但「I2C 上拉缺失」「地址冲突」「封装与 BOM 不匹配」只在有 I2C 从机的板上才可能发生，
# 因此放在案例 3。
# --------------------------------------------------------------------------

I2C_CASE = "i2c-pullup-min"


def _e01(case: str) -> None:
    """I2C 上拉缺失：R1 的 VCC 端悬空，SDA 失去上拉。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["pinInfoMap"]["2"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _e02(case: str) -> None:
    """地址引脚配置错误：U1 的 A0 由 GND 改为 VCC，从机地址由 0x50 变为 0x51。"""

    def fn(data: dict) -> None:
        _comp(data, "U1")["pinInfoMap"]["1"]["net"] = "VCC"

    _edit_netlist(_netlist_path(case), fn)


def _e03(case: str) -> None:
    """封装与 BOM 不匹配：BOM 中 R1/R2 的封装由 R0603 改为 R0402（网表与 PCB 未变）。"""
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "R1"), "E", "R0402")


def _e04(case: str) -> None:
    """PCB 未布通：删除 SDA 网络的全部走线。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and body.get("netName") == "SDA":
            return "drop"
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _e05(case: str) -> None:
    """PCB 未与原理图同步：U1.5 焊盘网络由 SDA 改为 VCC。"""

    def fn(head: dict, body: dict):
        if head.get("type") != "PAD_NET":
            return None
        rid = _parse_id(head.get("id"))
        if len(rid) >= 4 and head.get("_designator") == "U1" and rid[2] == "5":
            body["padNet"] = "VCC"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _e06(case: str) -> None:
    """板上封装错误（IC）：U1 所用封装文档标题由 SOIC-8_... 改为 SOIC-16_...。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    old = '"title":"SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL"'
    new = '"title":"SOIC-16_L10.3-W3.9-P1.27-LS10.3-BL"'
    hits = text.count(old)
    if hits != 1:
        raise InjectionError(f"U1 板上封装标题锚点应恰好命中 1 次，实际 {hits} 次")
    _write_text_atomic(path, text.replace(old, new, 1))


I2C_DEFECTS: list[Defect] = [
    Defect("E00", "对照：不注入任何缺陷", "control",
           "复制工程但不改任何文件，用于检验误报", lambda case: None, [],
           case=I2C_CASE),
    Defect("E01", "I2C 上拉缺失", "netlist",
           "R1 的 pin2（VCC 端）改为悬空，SDA 失去上拉", _e01,
           ["C1-7a", "C1-1", "C1-2"],
           note="规划点名的缺陷类别；C1-7a 是拓扑级精确判定，C1-1/C1-2 是网表级归属判定",
           verify=lambda c: _verify_netlist_pin(c, "R1", "2", ""),
           case=I2C_CASE),
    Defect("E02", "I2C 地址引脚配置错误", "netlist",
           "U1 的 pin1（A0）由 GND 改为 VCC，从机地址由 0x50 变为 0x51", _e02,
           ["C1-1", "C1-6"],
           note="本板只有一个 I2C 从机，无法注入真正的「两个从机地址相同」冲突；"
                "此处注入的是地址冲突的成因（地址引脚配置错误），如实标注",
           verify=lambda c: _verify_netlist_pin(c, "U1", "1", "VCC"),
           case=I2C_CASE),
    Defect("E03", "封装与 BOM 不匹配", "bom",
           "BOM 中 R1/R2 的 Footprint 由 R0603 改为 R0402（网表与 PCB 未变）", _e03, ["C1-8c"],
           note="规划点名的缺陷类别。检出它的是 C1-8c（bom_footprint_match），"
                "该断言的意图来源是「交付要求：交叉验证」，与 C1-8a 同源，"
                "不是为这条缺陷补的——补断言前 E03 实测未检出，缺口如实记录在练习记录中",
           verify=lambda c: _verify_bom_footprint(c, "R1", "R0402"),
           case=I2C_CASE),
    Defect("E04", "PCB 网络未布通", "pcb",
           "删除 SDA 网络的全部走线（只剩焊盘，无铜）", _e04, ["C2-3"],
           verify=lambda c: _verify_pcb_no_track(c, "SDA"),
           case=I2C_CASE),
    Defect("E05", "PCB 未与原理图同步", "pcb",
           "PCB 中 U1.5 焊盘网络由 SDA 改为 VCC，原理图未改", _e05, ["C2-2"],
           verify=lambda c: _verify_pcb_pad_net(c, "U1", "5", "VCC"),
           case=I2C_CASE),
    Defect("E06", "板上封装错误（IC）", "pcb",
           "U1 所用封装文档标题由 SOIC-8_... 改为 SOIC-16_...（焊盘几何未改）", _e06,
           ["C2-9"],
           note="案例 3 此前只有库属性级封装断言 C1-4a，板上封装被换错检不出来；"
                "本条与案例 4 的 F24 同类，用于验证 C2-9 的检出能力",
           verify=lambda c: _verify_pcb_footprint_name(c, "U1", "SOIC-16_L10.3-W3.9-P1.27-LS10.3-BL"),
           case=I2C_CASE),
]

# --------------------------------------------------------------------------
# 案例 4（ldo-3v3-min）专用缺陷
#
# 案例 4 由同一 Agent 用 EDA CLI 现场绘制并自验，独立性最弱，
# 因此缺陷集必须覆盖本板特有的三类风险：
#   - 带散热 tab 的 LDO：tab 漏接输出（同名多引脚）
#   - 极性器件：LED 正负极反接
#   - 板上封装名被改错（第 27 类断言 pcb_component_footprint 的检出能力；
#     此前只有案例 1 的 R6/R7 真实数据，「板上封装被换成错误封装」类缺陷一直没做）
# --------------------------------------------------------------------------

LDO_CASE = "ldo-3v3-min"


def _f01(case: str) -> None:
    """输入电容未接：VIN 侧引脚悬空。"""

    def fn(data: dict) -> None:
        _comp(data, "C1")["pinInfoMap"]["1"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _f02(case: str) -> None:
    """散热 tab 未接输出：U1 pin4（与 pin2 同名 VOUT）悬空。"""

    def fn(data: dict) -> None:
        _comp(data, "U1")["pinInfoMap"]["4"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _f03(case: str) -> None:
    """LED 极性反接：D1 的 pin1/pin2 网络互换。"""

    def fn(data: dict) -> None:
        pins = _comp(data, "D1")["pinInfoMap"]
        pins["1"]["net"] = "LED_A"
        pins["2"]["net"] = "GND"

    _edit_netlist(_netlist_path(case), fn)


def _f04(case: str) -> None:
    """封装与 BOM 不匹配：BOM 中 R1 的封装由 R0603 改为 R0402。"""
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "R1"), "E", "R0402")


def _f05(case: str) -> None:
    """PCB 未布通：删除 3V3 网络的全部走线。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and body.get("netName") == "3V3":
            return "drop"
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f06(case: str) -> None:
    """PCB 未与原理图同步：U1.2 焊盘网络由 3V3 改为 GND。"""

    def fn(head: dict, body: dict):
        if head.get("type") != "PAD_NET":
            return None
        rid = _parse_id(head.get("id"))
        if len(rid) >= 4 and head.get("_designator") == "U1" and rid[2] == "2":
            body["padNet"] = "GND"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f07(case: str) -> None:
    """器件摆出板框：D1 的 x 由 982.68mil 改为 1500mil（板框宽 1181.1mil）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "COMPONENT" and head.get("_designator") == "D1":
            body["x"] = 1500
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f08(case: str) -> None:
    """板上封装被换成错误封装：D1 所用封装文档标题由 LED0805-RD 改为 LED0603-RD。

    只改封装文档标题（板上封装名），不改焊盘几何——如实标注为简化注入。
    """
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    old = '"title":"LED0805-RD"'
    new = '"title":"LED0603-RD"'
    hits = text.count(old)
    if hits != 1:
        raise InjectionError(f"板上封装标题锚点应恰好命中 1 次，实际 {hits} 次")
    _write_text_atomic(path, text.replace(old, new, 1))


def _f09(case: str) -> None:
    """线宽低于工艺下限：LED_A 走线宽度由 10mil 改为 3mil。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and body.get("netName") == "LED_A":
            body["width"] = 3
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f10(case: str) -> None:
    """坐标文件位号错误：坐标文件中 D1 的位号改为 D11。"""
    _xlsx_set_cell_text(_cpl_path(case), lambda r: _des_in(r, "D1"), "A", "D11")


def _f11(case: str) -> None:
    """生产文件损坏：Gerber zip 前 4 字节改为空 zip 魔数。"""
    path = _gerber_path(case)
    with open(path, "rb") as f:
        data = bytearray(f.read())
    data[0:4] = b"PK\x05\x06"
    _write_bytes_atomic(path, bytes(data))


def _f12(case: str) -> None:
    """BOM 遗漏器件：删除 BOM 中 D1 所在行。"""
    _xlsx_delete_row(_bom_path(case), lambda r: _des_in(r, "D1"))


def _verify_netlist_prop(case: str, designator: str, key: str, want: str) -> bool:
    with open(_netlist_path(case), encoding="utf-8") as f:
        data = json.load(f)
    for c in (data.get("components") or {}).values():
        if (c.get("props") or {}).get("Designator") == designator:
            return str((c.get("props") or {}).get(key, "")) == want
    return False


def _verify_netlist_missing(case: str, designator: str) -> bool:
    with open(_netlist_path(case), encoding="utf-8") as f:
        data = json.load(f)
    for c in (data.get("components") or {}).values():
        if (c.get("props") or {}).get("Designator") == designator:
            return False
    return True



def _verify_pcb_footprint_name(case: str, designator: str, want: str) -> bool:
    from .evidence import load_pcb

    board = load_pcb(_pcb_path(case))
    comp = board.components.get(designator)
    if comp is None:
        return False
    return board.footprint_names.get(comp.footprint_uuid, "") == want


LDO_DEFECTS: list[Defect] = [
    Defect("F00", "对照：不注入任何缺陷", "control",
           "复制工程但不改任何文件，用于检验误报", lambda case: None, [],
           case=LDO_CASE),
    Defect("F01", "输入电容未接", "netlist",
           "C1 的 pin1（VIN 端）改为悬空，输入端失去旁路电容", _f01,
           ["D1-7a", "D1-8a", "D1-1"],
           note="D1-8a 是拓扑级判定（VIN↔GND 必须经电容）；D1-7a 是成员数代理指标",
           verify=lambda c: _verify_netlist_pin(c, "C1", "1", ""),
           case=LDO_CASE),
    Defect("F02", "散热 tab 未接输出", "netlist",
           "U1 的 pin4（与 pin2 同名 VOUT 的散热 tab）改为悬空", _f02,
           ["D1-3", "D1-7c", "D1-1"],
           note="本板刻意安排的场景：按 pinName 索引会漏掉同名引脚之一",
           verify=lambda c: _verify_netlist_pin(c, "U1", "4", ""),
           case=LDO_CASE),
    Defect("F03", "LED 极性反接", "netlist",
           "D1 的 pin1/pin2 网络互换（阳极接 GND、阴极接 LED_A）", _f03,
           ["D1-1"],
           note="极性反接不改变拓扑（仍是 3V3→R→LED→GND 一条链），"
                "拓扑断言不会命中；成员数代理指标同样无效——"
                "互换后 GND 与 LED_A 的成员数都不变（6→6、2→2），"
                "只有引脚归属断言 D1-1 能检出。"
                "首轮实验曾把 D1-7b 写进预期，实测未命中，属实验预期写错，已更正",
           verify=lambda c: _verify_netlist_pin(c, "D1", "1", "LED_A"),
           case=LDO_CASE),
    Defect("F04", "封装与 BOM 不匹配", "bom",
           "BOM 中 R1 的 Footprint 由 R0603 改为 R0402（网表与 PCB 未变）", _f04,
           ["D1-9c"],
           verify=lambda c: _verify_bom_footprint(c, "R1", "R0402"),
           case=LDO_CASE),
    Defect("F05", "PCB 网络未布通", "pcb",
           "删除 3V3 网络的全部走线（只剩焊盘，无铜）", _f05,
           ["D2-3"],
           note="本板不铺铜，因此删除走线后该网络必然只剩孤立焊盘",
           verify=lambda c: _verify_pcb_no_track(c, "3V3"),
           case=LDO_CASE),
    Defect("F06", "PCB 未与原理图同步", "pcb",
           "PCB 中 U1.2 焊盘网络由 3V3 改为 GND，原理图未改", _f06,
           ["D2-2"],
           verify=lambda c: _verify_pcb_pad_net(c, "U1", "2", "GND"),
           case=LDO_CASE),
    Defect("F07", "器件摆出板框", "pcb",
           "D1 的 x 由 982.68mil 改为 1500mil（板框宽 1181.1mil）", _f07,
           ["D2-4", "D2-5"],
           verify=lambda c: _verify_pcb_comp_x(c, "D1", 1500),
           case=LDO_CASE),
    Defect("F08", "板上封装被换成错误封装", "pcb",
           "D1 所用封装文档的标题由 LED0805-RD 改为 LED0603-RD（焊盘几何未改）", _f08,
           ["D2-9e"],
           note="此前「板上封装被换成错误封装」类缺陷一直没做（E06 候选）；"
                "此处为简化注入：只改板上封装名、不改焊盘几何，如实标注",
           verify=lambda c: _verify_pcb_footprint_name(c, "D1", "LED0603-RD"),
           case=LDO_CASE),
    Defect("F09", "线宽低于工艺下限", "pcb",
           "LED_A 走线宽度由 10mil 改为 3mil（工艺下限 5mil）", _f09,
           ["D2-6"],
           verify=lambda c: _verify_pcb_track_width(c, "LED_A", 3),
           case=LDO_CASE),
    Defect("F10", "坐标文件位号错误", "cpl",
           "坐标文件中 D1 的位号改为 D11", _f10,
           ["D1-9b", "D2-5"],
           verify=lambda c: _verify_cpl_renamed(c, "D1", "D11"),
           case=LDO_CASE),
    Defect("F11", "生产文件损坏", "gerber",
           "Gerber zip 前 4 字节改为空 zip 魔数 PK\\x05\\x06", _f11,
           ["D1-10a"],
           verify=lambda c: _verify_gerber_magic_broken(c),
           case=LDO_CASE),
    Defect("F12", "BOM 遗漏器件", "bom",
           "删除 BOM 中 D1 所在行", _f12,
           ["D1-9a"],
           verify=lambda c: _verify_bom_missing(c, "D1"),
           case=LDO_CASE),
]


# --------------------------------------------------------------------------
# 案例 4 第二批缺陷（F13–F25）
#
# 首轮实验（F01–F12）跑完后做断言覆盖分析，发现 26 类断言里有 9 类从未被触发。
# 第二批专门覆盖这些盲区，让「检出率 100%」不被少数几类断言刷出来。
# --------------------------------------------------------------------------


def _f13(case: str) -> None:
    """器件值错误：R1 的 Value 由 1kΩ 改为 10kΩ。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["props"]["Value"] = "10kΩ"

    _edit_netlist(_netlist_path(case), fn)


def _f14(case: str) -> None:
    """库属性封装错误：R1 的 Supplier Footprint 由 0603 改为 0402。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["props"]["Supplier Footprint"] = "0402"

    _edit_netlist(_netlist_path(case), fn)


def _f15(case: str) -> None:
    """立创编号缺失：C2 的 Supplier Part 清空（无法下单）。"""

    def fn(data: dict) -> None:
        _comp(data, "C2")["props"]["Supplier Part"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _f16(case: str) -> None:
    """器件缺失：网表中删除 C2（PCB 与 BOM 未改）。"""

    def fn(data: dict) -> None:
        for uid, c in list((data.get("components") or {}).items()):
            if (c.get("props") or {}).get("Designator") == "C2":
                del data["components"][uid]
                return
        raise InjectionError("网表中找不到 C2，无法注入 F16")

    _edit_netlist(_netlist_path(case), fn)


def _f17(case: str) -> None:
    """板框尺寸错误：板框宽由 1181.1mil（30mm）改为 1300mil（33.02mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "POLY" and body.get("layerId") == 11:
            body["path"] = [0, 0, "L", 0, 787.4, 1300, 787.4, 1300, 0, 0, 0]
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f18(case: str) -> None:
    """PCB 记录损坏：在板文档末尾追加一条 body 非 JSON 的记录。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.endswith("\n"):
        text += "\n"
    bad = '{"type":"LINE","ticket":9999,"id":"badbadbadbadbad0"}||{"broken": }|\n'
    _write_text_atomic(path, text + bad)


def _f19(case: str) -> None:
    """网表导出被截断：网表文件内容替换为空 JSON（远小于 1024 字节）。"""
    _write_text_atomic(_netlist_path(case), '{"version":"JLCEDA","components":{}}')


def _f20(case: str) -> None:
    """输出电容未接：C2 的 pin1（3V3 端）改为悬空。"""

    def fn(data: dict) -> None:
        _comp(data, "C2")["pinInfoMap"]["1"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _f21(case: str) -> None:
    """指示灯链路断开：R1 的 pin2 改为悬空，LED_A 只剩 D1 一脚。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["pinInfoMap"]["2"]["net"] = ""

    _edit_netlist(_netlist_path(case), fn)


def _f22(case: str) -> None:
    """输入电容错接：C1 的 pin2 由 GND 改为 3V3，VIN 与 3V3 经电容短接。"""

    def fn(data: dict) -> None:
        _comp(data, "C1")["pinInfoMap"]["2"]["net"] = "3V3"

    _edit_netlist(_netlist_path(case), fn)


def _f23(case: str) -> None:
    """违规过孔：追加一个孔径 5mil（0.127mm）、外径 10mil 的过孔，低于工艺下限。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.endswith("\n"):
        text += "\n"
    via = (
        '{"type":"VIA","ticket":9998,"id":"c0ffee00c0ffee01"}||'
        '{"partitionId":"","groupId":0,"netName":"","ruleName":"","centerX":600,"centerY":400,'
        '"holeDiameter":5,"viaDiameter":10,"viaType":"NORMAL","topSolderExpansion":null,'
        '"bottomSolderExpansion":null,"locked":false,"unusedInnerLayers":[],"propagationDelay":0}|\n'
    )
    _write_text_atomic(path, text + via)


def _f24(case: str) -> None:
    """板上封装错误（IC）：U1 所用封装文档标题由 SOT-223-3_... 改为 SOT-89-3_...。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    old = '"title":"SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR"'
    new = '"title":"SOT-89-3_L4.5-W2.5-P1.50-LS4.0"'
    hits = text.count(old)
    if hits != 1:
        raise InjectionError(f"U1 板上封装标题锚点应恰好命中 1 次，实际 {hits} 次")
    _write_text_atomic(path, text.replace(old, new, 1))


def _f25(case: str) -> None:
    """铜层数错误：启用内层铜层 Inner1（layerId=15），双面板变成 3 层。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LAYER" and body.get("layerId") == 15:
            body["use"] = True
            body["show"] = True
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _f26(case: str) -> None:
    """网表文件损坏：内容被写成非 JSON 的半截文本（导出中途被打断）。

    与 F19 的区别：F19 仍是合法 JSON（空对象），F26 连 JSON 都不是。
    首字节不是「{」，因此生产文件断言的 JSON 魔数校验也会失败。
    """
    _write_text_atomic(_netlist_path(case), 'NETLIST EXPORT FAILED\n{"version":"JLCEDA","components":\n')


def _verify_pcb_board_width(case: str, want_mm: float) -> bool:
    from .evidence import load_pcb

    board = load_pcb(_pcb_path(case))
    return board.width_mm is not None and abs(board.width_mm - want_mm) < 0.2


def _verify_pcb_bad_records(case: str, want: int) -> bool:
    from .evidence import load_pcb

    return load_pcb(_pcb_path(case)).parse_stats.bad_records >= want


def _verify_netlist_truncated(case: str) -> bool:
    return os.path.getsize(_netlist_path(case)) < 1024


def _verify_netlist_corrupted(case: str) -> bool:
    """网表必须真的不可解析。

    不能只看文件大小：那样会与 F19（空 JSON）混淆，
    无法证明「非 JSON 损坏」这一类缺陷真的被注入进去了。
    """
    with open(_netlist_path(case), encoding="utf-8") as f:
        text = f.read()
    try:
        json.loads(text)
    except Exception:
        return True
    return False


def _verify_pcb_via_hole(case: str, want_mil: float) -> bool:
    from .evidence import load_pcb

    vias = load_pcb(_pcb_path(case)).vias
    return any(abs(v.hole_mil - want_mil) < 0.01 for v in vias)


def _verify_pcb_copper_layers(case: str, want: int) -> bool:
    from .evidence import load_pcb

    return len(load_pcb(_pcb_path(case)).copper_layers) == want




def _f27(case: str) -> None:
    """LED 无限流电阻：只把 D1 的 pin2 由 LED_A 改接 3V3（LED 直接跨 3V3→GND）。

    R1 仍保持 3V3/LED_A；LED_A 现在只剩 R1 一个引脚（孤立网络），
    led_current_limit_resistor 必须识别出这没有形成串联通路，而不是因为
    「R1 有一端挂在 3V3」就放行。
    """

    def fn(data: dict) -> None:
        _comp(data, "D1")["pinInfoMap"]["2"]["net"] = "3V3"

    _edit_netlist(_netlist_path(case), fn)


def _f28(case: str) -> None:
    """稳压器错料号：U1 的 Manufacturer Part 由 AMS1117-3.3 改为 AMS1117-5.0（封装不变）。"""

    def fn(data: dict) -> None:
        _comp(data, "U1")["props"]["Manufacturer Part"] = "AMS1117-5.0"

    _edit_netlist(_netlist_path(case), fn)


def _f29(case: str) -> None:
    """输入输出电源轨 0Ω 短接：R1 改为 0Ω 且 pin2 由 LED_A 改接 VIN，跨接 3V3 与 VIN。"""

    def fn(data: dict) -> None:
        c = _comp(data, "R1")
        c["props"]["Value"] = "0Ω"
        c["pinInfoMap"]["2"]["net"] = "VIN"

    _edit_netlist(_netlist_path(case), fn)


def _f30(case: str) -> None:
    """输出电容错挂输入轨：C2 的 pin1 由 3V3 改接 VIN，C2.1 混入 VIN 禁止成员。"""

    def fn(data: dict) -> None:
        _comp(data, "C2")["pinInfoMap"]["1"]["net"] = "VIN"

    _edit_netlist(_netlist_path(case), fn)


LDO_DEFECTS_B2: list[Defect] = [
    Defect("F13", "器件值错误", "netlist",
           "R1 的 Value 由 1kΩ 改为 10kΩ（LED 限流电阻偏大 10 倍）", _f13,
           ["D1-4a"],
           verify=lambda c: _verify_netlist_prop(c, "R1", "Value", "10kΩ"),
           case=LDO_CASE),
    Defect("F14", "库属性封装错误", "netlist",
           "R1 的 Supplier Footprint 由 0603 改为 0402（板上封装与 BOM 未变）", _f14,
           ["D1-5b"],
           verify=lambda c: _verify_netlist_prop(c, "R1", "Supplier Footprint", "0402"),
           case=LDO_CASE),
    Defect("F15", "立创编号缺失", "netlist",
           "C2 的 Supplier Part 清空，该料无法下单", _f15,
           ["D1-6d", "D1-6h"],
           verify=lambda c: _verify_netlist_prop(c, "C2", "Supplier Part", ""),
           case=LDO_CASE),
    Defect("F16", "器件缺失", "netlist",
           "网表中删除 C2（PCB 与 BOM 仍保留该器件）", _f16,
           ["D1-0"],
           verify=lambda c: _verify_netlist_missing(c, "C2"),
           case=LDO_CASE),
    Defect("F17", "板框尺寸错误", "pcb",
           "板框宽由 1181.1mil（30mm）改为 1300mil（33.02mm）", _f17,
           ["D2-0"],
           verify=lambda c: _verify_pcb_board_width(c, 33.02),
           case=LDO_CASE),
    Defect("F18", "PCB 记录损坏", "pcb",
           "在板文档末尾追加一条 body 非 JSON 的记录", _f18,
           ["D2-8"],
           note="取证层自检：解析失败的记录会被静默丢弃，必须由 D2-8 守住",
           verify=lambda c: _verify_pcb_bad_records(c, 1),
           case=LDO_CASE),
    Defect("F19", "网表导出被截断", "netlist",
           "网表文件内容替换为空 JSON（约 40 字节，远小于 1024 字节下限）", _f19,
           ["D1-10b"],
           note="网表为空（0 个器件）时 all_components_lcsc 曾因「核对 0 个器件」真空通过；"
                "现已改为 ERROR（证据缺失），由 tests/test_robustness.py 守住",
           verify=lambda c: _verify_netlist_truncated(c),
           case=LDO_CASE),
    Defect("F20", "输出电容未接", "netlist",
           "C2 的 pin1（3V3 端）改为悬空，输出端失去储能电容", _f20,
           ["D1-8b", "D1-7c"],
           verify=lambda c: _verify_netlist_pin(c, "C2", "1", ""),
           case=LDO_CASE),
    Defect("F21", "指示灯链路断开", "netlist",
           "R1 的 pin2 改为悬空，LED_A 只剩 D1 一脚", _f21,
           ["D1-8c", "D1-7d"],
           verify=lambda c: _verify_netlist_pin(c, "R1", "2", ""),
           case=LDO_CASE),
    Defect("F22", "输入电容错接", "netlist",
           "C1 的 pin2 由 GND 改为 3V3，VIN 与 3V3 经电容短接", _f22,
           ["D1-8e", "D1-7b"],
           verify=lambda c: _verify_netlist_pin(c, "C1", "2", "3V3"),
           case=LDO_CASE),
    Defect("F23", "违规过孔", "pcb",
           "追加一个孔径 5mil（0.127mm）、外径 10mil（0.254mm）的过孔，低于工艺下限", _f23,
           ["D2-7"],
           note="本板原本零过孔，D2-7 只能靠「新增违规过孔」触发；过孔不归属任何网络",
           verify=lambda c: _verify_pcb_via_hole(c, 5),
           case=LDO_CASE),
    Defect("F24", "板上封装错误（IC）", "pcb",
           "U1 所用封装文档标题由 SOT-223-3_... 改为 SOT-89-3_...（焊盘几何未改）", _f24,
           ["D2-9a"],
           note="与 F08 同类的简化注入，额外验证 D2-9a 的 require_library_match 分支",
           verify=lambda c: _verify_pcb_footprint_name(c, "U1", "SOT-89-3_L4.5-W2.5-P1.50-LS4.0"),
           case=LDO_CASE),
    Defect("F25", "铜层数错误", "pcb",
           "启用内层铜层 Inner1（layerId=15），双面板变成 3 层", _f25,
           ["D2-1"],
           verify=lambda c: _verify_pcb_copper_layers(c, 3),
           case=LDO_CASE),
    Defect("F26", "网表文件损坏（非 JSON）", "netlist",
           "网表内容被写成非 JSON 的半截文本（导出中途被打断）", _f26,
           ["D1-10b"],
           note="此前该缺陷会让引擎直接崩溃（Context 构造时 load_netlist 抛异常），"
                "只能记为「执行出错」而无法检出；现已容错：依赖网表的断言降级为 ERROR，"
                "由生产文件断言 D1-10b 检出，且不得把证据缺失误报成板子缺陷",
           verify=lambda c: _verify_netlist_corrupted(c),
           case=LDO_CASE),
    Defect("F27", "LED 无限流电阻（直接跨电源）", "netlist",
           "D1 的 pin2 由 LED_A 改接 3V3，LED 跨接 3V3→GND；R1 仍挂在 3V3 但另一端 LED_A 只剩孤立单脚", _f27,
           ["D1-11"],
           note="验证 led_current_limit_resistor（D1-11）能抓出 LED 不经电阻直接跨电源的缺陷；"
                "只改 D1 一侧后 R1 仍有一端挂 3V3，收紧后的判定要求电阻另一端接到非孤立网络，因此仍能命中",
           verify=lambda c: _verify_netlist_pin(c, "D1", "2", "3V3"),
           case=LDO_CASE),
    Defect("F28", "稳压器错料号（封装未变）", "netlist",
           "U1 的 Manufacturer Part 由 AMS1117-3.3 改为 AMS1117-5.0（输出电压版本错料）", _f28,
           ["X-LDO-6", "X-LDO-8"],
           note="封装与 BOM 外观不变时仅靠封装断言抓不到错料；由 MPN 白名单（component_mpn_allowlist）"
                "与 MPN+PCB 封装成对（component_mpn_pcb_footprint_pair）断言联合检出",
           verify=lambda c: _verify_netlist_prop(c, "U1", "Manufacturer Part", "AMS1117-5.0"),
           case=LDO_CASE),
    Defect("F29", "输入输出电源轨 0Ω 短接", "netlist",
           "R1 的 Value 改为 0Ω 且 pin2 由 LED_A 改接 VIN，使 R1 跨接在 VIN 与 3V3 之间", _f29,
           ["X-LDO-10"],
           note="验证 net_no_short_between_rails（X-LDO-10）能识别未授权零欧电阻跨接两路电源域",
           verify=lambda c: (
               _verify_netlist_prop(c, "R1", "Value", "0Ω")
               and _verify_netlist_pin(c, "R1", "2", "VIN")
           ),
           case=LDO_CASE),
    Defect("F30", "输出电容错挂输入轨", "netlist",
           "C2 的 pin1 由 3V3 改接 VIN，输出电容 C2.1 混入 VIN 网络（同时导致 3V3 失去输出电容）", _f30,
           ["X-LDO-11"],
           note="验证 net_forbidden_members（X-LDO-11）对 VIN 禁止混入输出侧引脚 C2.1 的约束",
           verify=lambda c: _verify_netlist_pin(c, "C2", "1", "VIN"),
           case=LDO_CASE),
]




DEFECTS: list[Defect] = [
    Defect("D00", "对照：不注入任何缺陷", "control",
           "复制工程但不改任何文件，用于检验误报", lambda case: None, []),
    Defect("D01", "器件值与意图不符", "netlist",
           "R8 的 Value 由 2kΩ 改为 1kΩ（充电电流由约 580mA 变为约 1.2A）", _d01,
           ["B1-3b", "B1-27"],
           note="B1-27（lcsc_reselection）同时命中：本缺陷只改了 Value 而没换立创编号，"
                "网表属性与系统库中 C22975（2kΩ 0603）自相矛盾——正是「换值必须重新选型」要抓的情形。",
           verify=lambda c: _verify_netlist_prop(c, "R8", "Value", "1kΩ")),
    Defect("D02", "器件库属性封装被改（BOM 与网表互相矛盾）", "netlist",
           "R8 的 Supplier Footprint 由 0603 改为 0402", _d02, ["B1-15c", "B1-27"],
           note="**曾经是有意保留的盲区**：断言集只对 R6/R7 有封装断言，R8 无，"
                "而意图也没有规定 R8 的封装，因此长期检不出来。"
                "2026-12-05 设计方确认交付要求包含「BOM 中的封装必须与网表一致」后，"
                "案例 1 新增 B1-15c（bom_footprint_match，限定 18 个命名可比器件），本缺陷转为检出。"
                "检出依据是**跨来源矛盾**（网表 0402 vs BOM R0603），不需要知道 R8 的设计封装；"
                "pcb_component_footprint 仍不命中：它比对 PCB 板上实际封装，而本缺陷只改器件库属性。"
                "同一天设计方确认「换值/换封装后立创编号必须重新选型」也是交付要求，"
                "因此 B1-27（lcsc_reselection）也是本缺陷的预期命中："
                "网表 Supplier Footprint=0402 与系统库 C22975 的 0603 不自洽。",
           verify=lambda c: _verify_netlist_prop(c, "R8", "Supplier Footprint", "0402")),
    Defect("D03", "电源引脚漏接", "netlist",
           "U2 pin8（VCC）改为悬空", _d03, ["B1-2"],
           verify=lambda c: _verify_netlist_pin(c, "U2", "8", "")),
    Defect("D04", "同名多引脚漏接", "netlist",
           "Type-C 的第二个 VBUS 引脚 B4A9 改为悬空（按 pinName 索引会漏掉的典型缺陷）", _d04, ["B1-7a", "B1-2"],
           verify=lambda c: _verify_netlist_pin(c, "J1", "B4A9", "")),
    Defect("D05", "立创编号缺失", "netlist",
           "C3 的 Supplier Part 清空", _d05, ["B1-5d"],
           verify=lambda c: _verify_netlist_prop(c, "C3", "Supplier Part", "")),
    Defect("D06", "网络归属错误（标签锚点邻近）", "netlist",
           "U1 pin7 由 N1_DC 改为 N1_TH，使 TH 与 DC 短接", _d06, ["B1-1b"],
           verify=lambda c: _verify_netlist_pin(c, "U1", "7", "N1_TH")),
    Defect("D07", "PCB 未与原理图同步", "pcb",
           "PCB 中 C1.2 焊盘网络由 GND 改为 VCC，原理图未改", _d07, ["B3-2"],
           verify=lambda c: _verify_pcb_pad_net(c, "C1", "2", "VCC")),
    Defect("D08", "网络未布通", "pcb",
           "删除 N2_LED 网络的全部走线（只剩焊盘，无铜）", _d08, ["B3-3"],
           verify=lambda c: _verify_pcb_no_track(c, "N2_LED")),
    Defect("D09", "器件摆出板框", "pcb",
           "J2 的 x 由原值改为 1700mil（板框宽 1575mil）", _d09, ["B3-4", "B3-5"],
           verify=lambda c: _verify_pcb_comp_x(c, "J2", 1700)),
    Defect("D10", "线宽低于设计规则下限", "pcb",
           "N2_LED 走线宽度由 10mil 改为 3mil（规则 stroMin=5mil）", _d10, ["B3-6"],
           verify=lambda c: _verify_pcb_track_width(c, "N2_LED", 3)),
    Defect("D11", "BOM 遗漏器件", "bom",
           "删除 BOM 中 C6 所在行", _d11, ["B1-15"],
           verify=lambda c: _verify_bom_missing(c, "C6")),
    Defect("D12", "坐标文件位号错误", "cpl",
           "坐标文件中 C6 的位号改为 C66", _d12, ["B1-15b", "B3-5"],
           verify=lambda c: _verify_cpl_renamed(c, "C6", "C66")),
    Defect("D13", "生产文件损坏", "gerber",
           "Gerber zip 前 4 字节改为空 zip 魔数 PK\\x05\\x06", _d13, ["B1-17a"],
           verify=lambda c: _verify_gerber_magic_broken(c)),
]


def defect_by_id(did: str, case: str | None = None) -> Defect:
    for d in defects_for(case):
        if d.id == did:
            return d
    raise KeyError(f"未知的缺陷编号: {_safe_text(did)}")


def _i01(case: str) -> None:
    def apply(data: dict) -> None:
        address_pin = _comp(data, "U2")["pinInfoMap"]["1"]
        if address_pin["net"] != "VCC":
            raise InjectionError("I01 对照组中 U2 的 A0 必须接 VCC")
        address_pin["net"] = "GND"

    _edit_netlist(_netlist_path(case), apply)


I2C_ADDRESS_DEFECTS = [
    Defect("I00", "对照：两颗从机地址不同", "control", "U1 为 0x50，U2 为 0x51", lambda _: None, []),
    Defect("I01", "同一 I²C 总线地址冲突", "netlist", "U2 的 A0 从 VCC 改到 GND，两颗从机均为 0x50",
           _i01, ["I2C-ADDR"], verify=lambda case: _verify_netlist_pin(case, "U2", "1", "GND")),
]


SIX_LAYER_CASE = "six-layer-hs"


def _s01(case: str) -> None:
    """内层停用：把 Inner3(17) 与 Inner4(18) 设为 use=false，六层板退化为四层板。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LAYER" and body.get("layerId") in (17, 18):
            body["use"] = False
            body["show"] = False
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s02(case: str) -> None:
    """高速差分改用通孔：把 via_hsp_2 由 L3-L4 埋孔改为普通通孔（破坏跨层与差分对称）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") == "via_hsp_2":
            body["viaType"] = "NORMAL"
            body["ruleName"] = ""
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s03(case: str) -> None:
    """差分过孔不对称：把 via_hsn_2 往右拉远至 x=520 mil（配对距 85 mil = 2.159 mm > 1.0 mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") == "via_hsn_2":
            body["centerX"] = 520.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s04(case: str) -> None:
    """差分不等长：在 Inner2 的 HS_P 走线上追加一段 40 mil（1.016 mm）多余直线，超出 0.20 mm 等长窗。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.endswith("\n"):
        text += "\n"
    extra = (
        '{"type":"LINE","ticket":9901,"id":"tr_hsp_skew_extra"}||'
        '{"partitionId":"","groupId":0,"netName":"HS_P","layerId":16,'
        '"startX":435,"startY":450,"endX":395,"endY":450,"width":8,"locked":false,"zIndex":-1}|\n'
    )
    _write_text_atomic(path, text + extra)


def _s05(case: str) -> None:
    """参考平面挖空：在 Inner1 GND 铺铜中挖出覆盖 HS_P(Inner2) 的 1.27 mm 缺口。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "POURED" and head.get("id") == '["POURED","pour_gnd_in1"]':
            fills = body.get("pourFill") or []
            if fills and isinstance(fills[0].get("path"), list):
                # 10-mil units: x=[41..46], y=[40..45] -> 50 mil (1.27 mm) gap along x=435 mil
                fills[0]["path"].append([41, 40, "L", 46, 40, 46, 45, 41, 45, 41, 40])
                return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s06(case: str) -> None:
    """回流过孔失效：将换层点 (435,600) 旁的 GND 回流过孔改为仅接 L1-L2（不桥接 Inner1↔Inner4）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") in ("via_gnd_ret2_l", "via_gnd_ret2_r"):
            body["ruleName"] = "L1-L2"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s07(case: str) -> None:
    """内层过孔逼近走线：将 Inner2/Inner3 可接触的 GND 埋孔 via_gnd_ret2_l 移至 x=418（距 HS_P 铜边 0.0762 mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") == "via_gnd_ret2_l":
            body["centerX"] = 418.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _s08(case: str) -> None:
    """过孔焊环过窄：将 via_hsp_1 外径由 20 mil 缩至 14 mil（焊环 2 mil = 0.0508 mm < 0.10 mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") == "via_hsp_1":
            body["viaDiameter"] = 14.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


SIX_LAYER_DEFECTS: list[Defect] = [
    Defect("S00", "对照：六层高速板未改动", "control", "原始六层高速差分板，应零误报", lambda _: None, [], case=SIX_LAYER_CASE),
    Defect("S01", "内层铜层停用退化为四层板", "pcb", "停用 Inner3(17) 与 Inner4(18)，6 层退化为 4 层", _s01, ["SL-5"], case=SIX_LAYER_CASE),
    Defect("S02", "高速差分改用通孔破坏盲埋孔跨层", "pcb", "via_hsp_2 由 L3-L4 埋孔改为普通通孔", _s02, ["SL-12", "SL-16"], case=SIX_LAYER_CASE),
    Defect("S03", "差分换层过孔不对称拉远", "pcb", "via_hsn_2 拉远至配对中心距 2.159 mm（> 1.0 mm）", _s03, ["SL-16"], case=SIX_LAYER_CASE),
    Defect("S04", "差分正负线长度失配", "pcb", "HS_P 追加 1.016 mm 多余走线（超过 0.20 mm 容差）", _s04, ["SL-15"], case=SIX_LAYER_CASE),
    Defect("S05", "内层 GND 参考平面缺铜", "pcb", "Inner1 GND 铺铜在 HS_P(Inner2) 下方挖出 1.27 mm 缺口", _s05, ["SL-19"], case=SIX_LAYER_CASE),
    Defect("S06", "换层回流过孔未桥接参考层", "pcb", "换层点 GND 过孔改为 L1-L2，不再桥接 Inner1(15)↔Inner4(18)", _s06, ["SL-20"], case=SIX_LAYER_CASE),
    Defect("S07", "内层 GND 过孔逼近 HS_P 走线", "pcb", "GND 埋孔移至距 Inner2/Inner3 HS_P 铜边 0.0762 mm（< 0.25 mm）", _s07, ["SL-18"], case=SIX_LAYER_CASE),
    Defect("S08", "过孔焊环宽度不足", "pcb", "via_hsp_1 外径缩至 14 mil，焊环仅 0.0508 mm（< 0.10 mm）", _s08, ["SL-14", "SL-13"], case=SIX_LAYER_CASE),
]


EIGHT_LAYER_CASE = "eight-layer-hs"


def _el01(case: str) -> None:
    """八层退化为六层：停用 Inner5(19) 与 Inner6(20)。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LAYER" and body.get("layerId") in (19, 20):
            body["use"] = False
            body["show"] = False
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el02(case: str) -> None:
    """圆弧蛇形等长失配：把 HS_P 的 180° 补偿圆弧压扁为 10° 微弧（失去约 0.40 mm 长度补偿）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "ARC" and head.get("id") == "arc_hsp_meander":
            body["angle"] = 10.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el03(case: str) -> None:
    """差分对内耦合间距超限：把 Inner2 的 HS_N 主干由 x=252 拉远至 x=275（铜边距 0.737 mm > 0.25 mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and head.get("id") == "tr_hsn_i2":
            body["startX"] = 275.0
            body["endX"] = 275.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el04(case: str) -> None:
    """差分对跨参考平面分割：在 Inner1 GND 的 POURED 填充中挖出横跨 HS_P/HS_N 的 1.27 mm 分割缝。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "POURED" and head.get("id") == '["POURED","pour_gnd_l2"]':
            fills = body.get("pourFill") or []
            if fills and isinstance(fills[0], list):
                # POURED 为 10-mil 单位：x=[20..30], y=[60..65] 挖空 50 mil (1.27 mm) 覆盖 x=240..252
                fills[0].append([20.0, 60.0, "L", 30.0, 60.0, 30.0, 65.0, 20.0, 65.0, 20.0, 60.0])
                return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el05(case: str) -> None:
    """平行串扰违反 3W：把 Inner5 的 CLK_B 移至 x=1012（与 CLK_A 中心距 12 mil = 2W < 3W）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "LINE" and head.get("id") == "tr_clkb_i5":
            body["startX"] = 1012.0
            body["endX"] = 1012.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el06(case: str) -> None:
    """电源过孔阵列载流不足：将 U1 旁 2 个 VCC_3V3 电源过孔改为未接 Inner3 的无效盲孔（有效数 6 → 4）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") in ("via_pwr_5", "via_pwr_6"):
            body["ruleName"] = "L1-L3"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el07(case: str) -> None:
    """热焊盘散热过孔孔径偏大：将 via_thrm_1 钻孔由 11.8 mil 扩至 18.0 mil（0.457 mm > 0.35 mm 防漏锡上限）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "VIA" and head.get("id") == "via_thrm_1":
            body["holeDiameter"] = 18.0
            body["viaDiameter"] = 28.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el08(case: str) -> None:
    """丝印位号隐藏且 1 脚标识缺失：隐藏 U1 位号丝印并移除 silk_p1_u1。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "ATTR" and head.get("id") == "comp_u1_des":
            body["valueVisible"] = False
            return body
        if head.get("type") == "STRING" and head.get("id") == "silk_p1_u1":
            return {}  # 墓碑清空
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el09(case: str) -> None:
    """关键网络测试点缺失：将 TP5 焊盘网络由 CLK_A 改接 GND，测试点覆盖率跌至 80%（4/5）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "PAD_NET" and "comp_tp5" in str(head.get("id", "")):
            body["padNet"] = "GND"
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _el10(case: str) -> None:
    """禁布区 Keepout 侵入：在 ANT_KEEPOUT（x=[1560,1900], y=[1150,1500]）内违规布入一条 CLK_A 走线。"""
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.endswith("\n"):
        text += "\n"
    intruder = (
        '{"type":"LINE","ticket":9950,"id":"tr_keepout_intruder"}||'
        '{"partitionId":"","groupId":0,"netName":"CLK_A","layerId":1,'
        '"startX":1600,"startY":1250,"endX":1800,"endY":1250,"width":6,"locked":false,"zIndex":-1}|\n'
    )
    _write_text_atomic(path, text + intruder)


EIGHT_LAYER_DEFECTS: list[Defect] = [
    Defect("E00", "对照：八层高速与工程模板未改动", "control", "原始八层板，应零误报", lambda _: None, [], case=EIGHT_LAYER_CASE),
    Defect("E01", "八层板退化为六层板", "pcb", "停用 Inner5(19) 与 Inner6(20)，8 层退化为 6 层", _el01, ["EL-5"], case=EIGHT_LAYER_CASE),
    Defect("E02", "圆弧蛇形等长失配", "pcb", "HS_P 圆弧补偿角由 180° 压扁至 10°，失去约 0.40 mm 补偿长度", _el02, ["EL-10"], case=EIGHT_LAYER_CASE),
    Defect("E03", "差分对内耦合间距超限", "pcb", "Inner2 上 HS_N 拉远至铜边距 0.737 mm（超出 [0.12, 0.25] mm）", _el03, ["EL-11"], case=EIGHT_LAYER_CASE),
    Defect("E04", "差分对跨参考平面分割", "pcb", "Inner1 GND 铺铜在 HS_P/HS_N 下方挖出 1.27 mm 分割缝", _el04, ["EL-11"], case=EIGHT_LAYER_CASE),
    Defect("E05", "内层平行时钟违反 3W 串扰间距", "pcb", "Inner5 上 CLK_B 移至距 CLK_A 仅 2W（< 3W，平行 15.24 mm）", _el05, ["EL-15"], case=EIGHT_LAYER_CASE),
    Defect("E06", "电源过孔阵列数量与载流不足", "pcb", "U1 旁 2 个 VCC_3V3 过孔不再接触 Inner3，有效数 6→4（2.0 A < 3.0 A）", _el06, ["EL-16"], case=EIGHT_LAYER_CASE),
    Defect("E07", "热焊盘散热过孔孔径超防漏锡上限", "pcb", "via_thrm_1 钻孔扩至 0.457 mm（> 0.35 mm）导致合格散热孔不足", _el07, ["EL-17"], case=EIGHT_LAYER_CASE),
    Defect("E08", "器件丝印位号隐藏与 1 脚标识缺失", "pcb", "隐藏 U1 丝印位号并删除 1 脚丝印标识", _el08, ["EL-18"], case=EIGHT_LAYER_CASE),
    Defect("E09", "关键网络测试点覆盖率不足", "pcb", "TP5 改接 GND 导致 CLK_A 无测试点（覆盖率 80% < 100%）", _el09, ["EL-19"], case=EIGHT_LAYER_CASE),
    Defect("E10", "天线禁布区 Keepout 违规走线侵入", "pcb", "在 ANT_KEEPOUT 内布入 CLK_A 走线", _el10, ["EL-20"], case=EIGHT_LAYER_CASE),
]


# --------------------------------------------------------------------------
# 案例 10（dfm-prod-min）DFM / 生产交付专项缺陷
# --------------------------------------------------------------------------

DFM_CASE = "dfm-prod-min"


def _append_pcb_line(case: str, line: str) -> None:
    path = _pcb_path(case)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.endswith("\n"):
        text += "\n"
    _write_text_atomic(path, text + line + "\n")


def _pcb_line_record(rid: str, net: str, layer: int, x1: float, y1: float, x2: float, y2: float, width: float) -> str:
    head = json.dumps({"type": "LINE", "ticket": 9800, "id": rid}, ensure_ascii=False, separators=(",", ":"))
    body = {
        "partitionId": "", "groupId": 0, "netName": net, "layerId": layer,
        "startX": x1, "startY": y1, "endX": x2, "endY": y2,
        "width": width, "locked": False, "zIndex": -1,
    }
    return head + "||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"


def _pcb_via_record(rid: str, net: str, x: float, y: float, hole: float = 12.0, diameter: float = 24.0) -> str:
    head = json.dumps({"type": "VIA", "ticket": 9801, "id": rid}, ensure_ascii=False, separators=(",", ":"))
    body = {
        "partitionId": "", "groupId": 0, "netName": net, "ruleName": "",
        "centerX": x, "centerY": y, "holeDiameter": hole, "viaDiameter": diameter,
        "viaType": "NORMAL", "topSolderExpansion": None, "bottomSolderExpansion": None,
        "locked": False, "unusedInnerLayers": [], "propagationDelay": 0,
    }
    return head + "||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"


def _verify_pcb_record_id(case: str, rid: str) -> bool:
    with open(_pcb_path(case), encoding="utf-8") as f:
        return any(f'"id":"{rid}"' in line for line in f.read().splitlines())


def _verify_pcb_track_width_exists(case: str, net: str, width: float) -> bool:
    from .evidence import load_pcb

    return any(abs(t.width_mil - width) < 1e-6 for t in load_pcb(_pcb_path(case)).tracks_of(net))


def _verify_pcb_via_count(case: str, net: str, want: int) -> bool:
    from .evidence import load_pcb

    return len(load_pcb(_pcb_path(case)).vias_of(net)) == want


def _verify_cpl_duplicate(case: str, designator: str) -> bool:
    from .evidence import load_cpl

    des = [str(r.designator).strip() for r in load_cpl(_cpl_path(case))]
    return des.count(designator) >= 2


def _verify_bom_field(case: str, designator: str, column: str, want: str) -> bool:
    for row in read_xlsx_dicts(_bom_path(case)):
        if _des_in(row, designator):
            return str(row.get(column, "")).strip() == want
    return False


def _verify_pcb_pad_geom(case: str, designator: str, *, field: str, want: float, tol: float = 0.05) -> bool:
    from .evidence import load_pcb

    for pad in load_pcb(_pcb_path(case)).pads:
        if pad.designator == designator and pad.hole_mil > 0:
            val = pad.hole_mil if field == "hole" else min(pad.width_mil, pad.height_mil)
            return abs(val - want) < tol
    return False


def _verify_zip_member_size(case: str, suffix: str, max_size: int) -> bool:
    path = _gerber_path(case)
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.filename.lower().endswith(suffix.lower()):
                return info.file_size <= max_size
    return False


def _verify_pcb_outline_bowtie(case: str) -> bool:
    from .evidence import load_pcb

    pts = load_pcb(_pcb_path(case)).outline_points
    return len(pts) >= 4 and (1181.0, 0.0) in pts and (1181.0, 787.0) in pts


def _dfm01(case: str) -> None:
    """丝印压过孔：在顶层丝印跨过 GND 过孔 (625, 502.4)。"""
    _append_pcb_line(case, _pcb_line_record("dfm_silk_over_via", "", 3, 610, 502.4, 640, 502.4, 6))


def _dfm02(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "C1")["pinInfoMap"]["1"]["net"] = "GND"

    _edit_netlist(_netlist_path(case), fn)


def _dfm03(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "J1")["props"]["Designator"] = "J?"

    _edit_netlist(_netlist_path(case), fn)


def _dfm04(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "PAD" and body.get("layerId") == 12 and isinstance(body.get("hole"), dict):
            pad = body.get("defaultPad") or {}
            pad["width"] = 44.0
            pad["height"] = 44.0
            body["defaultPad"] = pad
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm05(case: str) -> None:
    _xlsx_set_cell_text(_cpl_path(case), lambda r: _des_in(r, "C1"), "A", "R1")


def _dfm06(case: str) -> None:
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "C1"), "I", "TBD")


def _dfm07(case: str) -> None:
    _append_pcb_line(case, _pcb_line_record("dfm_sda_extra_len", "SDA", 1, 700, 700, 1100, 700, 10))


def _dfm08(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "PAD" and body.get("layerId") == 12 and isinstance(body.get("hole"), dict):
            hole = body["hole"]
            hole["width"] = 20.0
            hole["height"] = 20.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm09(case: str) -> None:
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "C1"), "F", "DNP")


def _dfm10(case: str) -> None:
    path = _gerber_path(case)

    def _rewrite(src: zipfile.ZipFile, dst: zipfile.ZipFile) -> None:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.lower().endswith(".gtl"):
                data = b"x"
            dst.writestr(item.filename, data)

    _rewrite_zip_atomic(path, _rewrite)


def _dfm11(case: str) -> None:
    def fn(data: dict) -> None:
        _comp(data, "R1")["props"]["Value"] = "bad"

    _edit_netlist(_netlist_path(case), fn)


def _dfm12(case: str) -> None:
    _append_pcb_line(case, _pcb_via_record("dfm_via_in_pad", "SCL", 725.0, 502.36))


def _dfm13(case: str) -> None:
    _append_pcb_line(case, _pcb_via_record("dfm_via_close_hole", "SCL", 447.3189, 237.7694))


def _dfm14(case: str) -> None:
    _append_pcb_line(case, _pcb_line_record("dfm_wide_track", "SDA", 1, 800, 700, 810, 700, 15))


def _dfm15(case: str) -> None:
    _append_pcb_line(case, _pcb_line_record("dfm_orphan_track", "GHOST_NET", 1, 900, 700, 950, 700, 10))


def _dfm16(case: str) -> None:
    _append_pcb_line(case, _pcb_line_record("dfm_track_through_pad", "GND", 1, 700, 502.36, 750, 502.36, 10))


def _dfm17(case: str) -> None:
    def fn(data: dict) -> None:
        props = _comp(data, "U1")["props"]
        props["Value"] = "TBD"
        props["Manufacturer Part"] = "TBD"

    _edit_netlist(_netlist_path(case), fn)


def _dfm18(case: str) -> None:
    def fn(head: dict, body: dict):
        if head.get("type") == "POLY" and body.get("layerId") == 11 and "path" in body:
            body["path"] = [0, 0, "L", 0, 787, 1181, 0, 1181, 787, 0, 0]
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm19(case: str) -> None:
    _append_pcb_line(case, _pcb_via_record("dfm_extra_gnd_via", "GND", 900.0, 650.0))


# ---- v0.7.3 扩面缺陷（G20–G37）：同一断言的多形态变体，补足 100+ 缺陷基准 ----


def _verify_pcb_outline_alt(case: str) -> bool:
    with open(_pcb_path(case), encoding="utf-8") as f:
        raw = f.read()
    return '"path":[0,0,"L",1181,0,0,787,1181,787,0,0]' in raw.replace(" ", "")


def _dfm20(case: str) -> None:
    """公共电源节点断链（第二种形态）：R1.2 由 VCC 改为 SDA。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["pinInfoMap"]["2"]["net"] = "SDA"

    _edit_netlist(_netlist_path(case), fn)


def _dfm21(case: str) -> None:
    """网表位号非法（第二种形态）：R1 改为不符合「前缀+编号」格式的 1R。"""

    def fn(data: dict) -> None:
        _comp(data, "R1")["props"]["Designator"] = "1R"

    _edit_netlist(_netlist_path(case), fn)


def _dfm22(case: str) -> None:
    """通孔焊盘孔环过窄（第二种形态）：J1 外径缩至 50mil，孔环约 0.11mm。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "PAD" and body.get("layerId") == 12 and isinstance(body.get("hole"), dict):
            pad = body.get("defaultPad") or {}
            pad["width"] = 50.0
            pad["height"] = 50.0
            body["defaultPad"] = pad
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm23(case: str) -> None:
    """CPL 位号重复（第二种形态）：R1 的位号改为 C1，C1 出现两次。"""
    _xlsx_set_cell_text(_cpl_path(case), lambda r: _des_in(r, "R1"), "A", "C1")


def _dfm24(case: str) -> None:
    """BOM 缺失立创编号（第二种形态）：R1 的 Supplier Part 改为 N/A。"""
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "R1"), "I", "N/A")


def _dfm25(case: str) -> None:
    """I2C 组内长度偏差超限（第二种形态）：SCL 而非 SDA 追加 400mil。"""
    _append_pcb_line(case, _pcb_line_record("dfm_scl_extra_len", "SCL", 1, 450, 650, 850, 650, 10))


def _dfm26(case: str) -> None:
    """通孔孔径超出窗口（第二种形态）：J1 钻孔放大到 60mil（1.524mm）。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "PAD" and body.get("layerId") == 12 and isinstance(body.get("hole"), dict):
            hole = body["hole"]
            hole["width"] = 60.0
            hole["height"] = 60.0
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm27(case: str) -> None:
    """DNP 位号仍出现在 CPL（第二种形态）：R1 的 Value 改为 DNP。"""
    _xlsx_set_cell_text(_bom_path(case), lambda r: _des_in(r, "R1"), "F", "DNP")


def _dfm28(case: str) -> None:
    """Gerber 图层条目内容过短（第二种形态）：底层线路层 GBL 清空为 1 字节。"""
    path = _gerber_path(case)

    def _rewrite(src: zipfile.ZipFile, dst: zipfile.ZipFile) -> None:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.lower().endswith(".gbl"):
                data = b"x"
            dst.writestr(item.filename, data)

    _rewrite_zip_atomic(path, _rewrite)


def _dfm29(case: str) -> None:
    """器件 Value 无法解析（第二种形态）：C1 的 Value 改为 nonsense。"""

    def fn(data: dict) -> None:
        _comp(data, "C1")["props"]["Value"] = "nonsense"

    _edit_netlist(_netlist_path(case), fn)


def _dfm30(case: str) -> None:
    """过孔侵入异网焊盘（第二种形态）：在 SCL 焊盘 U1.6 中心放 GND 过孔。"""
    _append_pcb_line(case, _pcb_via_record("dfm_via_in_scl_pad", "GND", 675.0, 502.36, 6.0, 12.0))


def _dfm31(case: str) -> None:
    """孔到孔间距不足（第二种形态）：在现有 SCL 过孔另一侧 20mil 处再放一颗过孔。"""
    _append_pcb_line(case, _pcb_via_record("dfm_via_close_hole_b", "SCL", 407.3189, 237.7694))


def _dfm32(case: str) -> None:
    """走线宽度低于下限（第二种形态）：SDA 新增 5mil 细走线（<0.20mm）。"""
    _append_pcb_line(case, _pcb_line_record("dfm_thin_track", "SDA", 1, 300, 700, 350, 700, 5))


def _dfm33(case: str) -> None:
    """PCB 残留孤儿铜网络（第二种形态）：新增网络名为 GHOST_VIA 的过孔。"""
    _append_pcb_line(case, _pcb_via_record("dfm_orphan_via", "GHOST_VIA", 900.0, 650.0))


def _dfm34(case: str) -> None:
    """走线穿越异网焊盘（第二种形态）：VCC 走线穿过 SCL 焊盘 U1.6 中心。"""
    _append_pcb_line(case, _pcb_line_record("dfm_track_through_scl_pad", "VCC", 1, 650, 502.36, 700, 502.36, 10))


def _dfm35(case: str) -> None:
    """关键属性为占位符（第二种形态）：U1 的 Value 清空、Manufacturer Part 改为 TBD。"""

    def fn(data: dict) -> None:
        props = _comp(data, "U1")["props"]
        props["Value"] = ""
        props["Manufacturer Part"] = "TBD"

    _edit_netlist(_netlist_path(case), fn)


def _dfm36(case: str) -> None:
    """板框自交（第二种形态）：另一组顶点的蝴蝶结自交多边形。"""

    def fn(head: dict, body: dict):
        if head.get("type") == "POLY" and body.get("layerId") == 11 and "path" in body:
            body["path"] = [0, 0, "L", 1181, 0, 0, 787, 1181, 787, 0, 0]
            return body
        return None

    _rewrite_pcb(_pcb_path(case), fn)


def _dfm37(case: str) -> None:
    """GND 过孔数量超上限（第二种形态）：在另一空白处新增第 6 颗 GND 过孔。"""
    _append_pcb_line(case, _pcb_via_record("dfm_extra_gnd_via_b", "GND", 850.0, 650.0))


DFM_DEFECTS: list[Defect] = [
    Defect("G00", "对照：DFM 专项板未改动", "control", "原始 dfm-prod-min 工程，应零误报", lambda _: None, [], case=DFM_CASE),
    Defect("G01", "丝印压覆过孔铜环", "pcb", "在顶层丝印新增一条跨过 GND 过孔 (625,502.4) 的丝印线",
           _dfm01, ["DFM-01"], verify=lambda c: _verify_pcb_record_id(c, "dfm_silk_over_via"), case=DFM_CASE),
    Defect("G02", "公共电源节点断链", "netlist", "C1.1 由 VCC 改为 GND，与 R1/R2/U1/J1 的 VCC 节点不再同网",
           _dfm02, ["DFM-02"], verify=lambda c: _verify_netlist_pin(c, "C1", "1", "GND"), case=DFM_CASE),
    Defect("G03", "网表位号非法", "netlist", "J1 的位号改为含 ? 的未标注位号 J?",
           _dfm03, ["DFM-03"], verify=lambda c: _verify_netlist_prop(c, "J?", "Designator", "J?"), case=DFM_CASE),
    Defect("G04", "通孔焊盘孔环过窄", "pcb", "J1 通孔焊盘外径由 66.929mil 缩至 44mil，孔环约 0.034mm（<0.20mm）",
           _dfm04, ["DFM-04"], verify=lambda c: _verify_pcb_pad_geom(c, "J1", field="pad", want=44.0), case=DFM_CASE),
    Defect("G05", "CPL 位号重复", "cpl", "坐标文件中 C1 的位号改为 R1，R1 在 CPL 中出现两次",
           _dfm05, ["DFM-05"], verify=lambda c: _verify_cpl_duplicate(c, "R1"), case=DFM_CASE),
    Defect("G06", "BOM 缺失立创编号", "bom", "BOM 中 C1 的 Supplier Part 改为占位符 TBD",
           _dfm06, ["DFM-06"], verify=lambda c: _verify_bom_field(c, "C1", "Supplier Part", "TBD"), case=DFM_CASE),
    Defect("G07", "I2C 组内长度偏差超限", "pcb", "SDA 追加 400mil（10.16mm）走线，SDA/SCL 长度差约 6.0mm（>5.0mm）",
           _dfm07, ["DFM-07"], verify=lambda c: _verify_pcb_record_id(c, "dfm_sda_extra_len"), case=DFM_CASE),
    Defect("G08", "通孔孔径超出安装孔窗口", "pcb", "J1 通孔钻孔由 41.338mil（1.05mm）缩至 20mil（0.508mm）",
           _dfm08, ["DFM-08"], verify=lambda c: _verify_pcb_pad_geom(c, "J1", field="hole", want=20.0), case=DFM_CASE),
    Defect("G09", "DNP 位号仍出现在 CPL", "bom", "BOM 中 C1 的 Value 改为 DNP，但 CPL 仍保留 C1",
           _dfm09, ["DFM-09"], verify=lambda c: _verify_bom_field(c, "C1", "Value", "DNP"), case=DFM_CASE),
    Defect("G10", "Gerber 图层条目内容过短", "gerber", "Gerber ZIP 内顶层线路层 GTL 内容清空为 1 字节",
           _dfm10, ["DFM-10"], verify=lambda c: _verify_zip_member_size(c, ".gtl", 1), case=DFM_CASE),
    Defect("G11", "器件 Value 无法解析", "netlist", "R1 的 Value 由 4.7kΩ 改为非法字符串 bad",
           _dfm11, ["DFM-11"], verify=lambda c: _verify_netlist_prop(c, "R1", "Value", "bad"), case=DFM_CASE),
    Defect("G12", "过孔侵入异网焊盘", "pcb", "在 U1.5（SDA 焊盘）中心新增一颗 SCL 过孔，过孔-焊盘间距为负",
           _dfm12, ["DFM-12"], verify=lambda c: _verify_pcb_record_id(c, "dfm_via_in_pad"), case=DFM_CASE),
    Defect("G13", "孔到孔间距不足", "pcb", "在现有 SCL 过孔旁 20mil 处新增一颗 SCL 过孔，孔壁间距约 0.20mm（<0.90mm）",
           _dfm13, ["DFM-13"], verify=lambda c: _verify_pcb_record_id(c, "dfm_via_close_hole"), case=DFM_CASE),
    Defect("G14", "走线宽度超上限", "pcb", "在 SDA 网络新增一段 15mil（0.381mm）走线，超出 0.20–0.30mm 窗口",
           _dfm14, ["DFM-14"], verify=lambda c: _verify_pcb_track_width_exists(c, "SDA", 15), case=DFM_CASE),
    Defect("G15", "PCB 残留孤儿铜网络", "pcb", "新增一段网络名为 GHOST_NET 的走线，网表中不存在该网络",
           _dfm15, ["DFM-15"], verify=lambda c: _verify_pcb_record_id(c, "dfm_orphan_track"), case=DFM_CASE),
    Defect("G16", "走线穿越异网焊盘", "pcb", "GND 走线水平穿过 U1.5（SDA 焊盘）中心，走线-焊盘间距为负",
           _dfm16, ["DFM-16"], verify=lambda c: _verify_pcb_record_id(c, "dfm_track_through_pad"), case=DFM_CASE),
    Defect("G17", "关键属性为占位符", "netlist", "U1 的 Value 与 Manufacturer Part 同时改为 TBD",
           _dfm17, ["DFM-17"],
           verify=lambda c: _verify_netlist_prop(c, "U1", "Value", "TBD") and _verify_netlist_prop(c, "U1", "Manufacturer Part", "TBD"),
           case=DFM_CASE),
    Defect("G18", "板框自交", "pcb", "板框路径改为蝴蝶结自交多边形（顶点顺序 0,0→0,787→1181,0→1181,787→0,0）",
           _dfm18, ["DFM-18"], verify=lambda c: _verify_pcb_outline_bowtie(c), case=DFM_CASE),
    Defect("G19", "GND 过孔数量超上限", "pcb", "在板内空白处新增一颗 GND 过孔，GND 过孔总数由 5 增至 6（>5）",
           _dfm19, ["DFM-19"], verify=lambda c: _verify_pcb_via_count(c, "GND", 6), case=DFM_CASE),
    Defect("G20", "公共电源节点断链（R1.2→SDA）", "netlist", "R1.2 由 VCC 改为 SDA，公共 VCC 节点再少一个成员",
           _dfm20, ["DFM-02"], verify=lambda c: _verify_netlist_pin(c, "R1", "2", "SDA"), case=DFM_CASE),
    Defect("G21", "网表位号格式非法（1R）", "netlist", "R1 的位号改为不符合「前缀+编号」格式的 1R",
           _dfm21, ["DFM-03"], verify=lambda c: _verify_netlist_prop(c, "1R", "Designator", "1R"), case=DFM_CASE),
    Defect("G22", "通孔焊盘孔环过窄（外径 50mil）", "pcb", "J1 通孔焊盘外径由 66.929mil 缩至 50mil，孔环约 0.11mm（<0.20mm）",
           _dfm22, ["DFM-04"], verify=lambda c: _verify_pcb_pad_geom(c, "J1", field="pad", want=50.0), case=DFM_CASE),
    Defect("G23", "CPL 位号重复（C1 出现两次）", "cpl", "CPL 中 R1 的位号改为 C1，C1 出现两次",
           _dfm23, ["DFM-05"], verify=lambda c: _verify_cpl_duplicate(c, "C1"), case=DFM_CASE),
    Defect("G24", "BOM 缺失立创编号（N/A）", "bom", "BOM 中 R1 的 Supplier Part 改为 N/A",
           _dfm24, ["DFM-06"], verify=lambda c: _verify_bom_field(c, "R1", "Supplier Part", "N/A"), case=DFM_CASE),
    Defect("G25", "I2C 组内长度偏差超限（SCL 加长）", "pcb", "SCL 追加 400mil 走线，SDA/SCL 长度差超过 5.0mm",
           _dfm25, ["DFM-07"], verify=lambda c: _verify_pcb_record_id(c, "dfm_scl_extra_len"), case=DFM_CASE),
    Defect("G26", "通孔孔径超上限（60mil）", "pcb", "J1 通孔钻孔由 41.338mil（1.05mm）放大至 60mil（1.524mm）",
           _dfm26, ["DFM-08"], verify=lambda c: _verify_pcb_pad_geom(c, "J1", field="hole", want=60.0), case=DFM_CASE),
    Defect("G27", "DNP 位号仍出现在 CPL（R1）", "bom", "BOM 中 R1 的 Value 改为 DNP，但 CPL 仍保留 R1",
           _dfm27, ["DFM-09"], verify=lambda c: _verify_bom_field(c, "R1", "Value", "DNP"), case=DFM_CASE),
    Defect("G28", "Gerber 底层线路层过短（GBL）", "gerber", "Gerber ZIP 内底层线路层 GBL 内容清空为 1 字节",
           _dfm28, ["DFM-10"], verify=lambda c: _verify_zip_member_size(c, ".gbl", 1), case=DFM_CASE),
    Defect("G29", "电容 Value 无法解析（nonsense）", "netlist", "C1 的 Value 改为非法字符串 nonsense",
           _dfm29, ["DFM-11"], verify=lambda c: _verify_netlist_prop(c, "C1", "Value", "nonsense"), case=DFM_CASE),
    Defect("G30", "过孔侵入异网焊盘（U1.6 SCL）", "pcb", "在 U1.6（SCL 焊盘）中心新增一颗 GND 过孔，过孔-焊盘间距为 0",
           _dfm30, ["DFM-12"], verify=lambda c: _verify_pcb_record_id(c, "dfm_via_in_scl_pad"), case=DFM_CASE),
    Defect("G31", "孔到孔间距不足（过孔另一侧）", "pcb", "在现有 SCL 过孔另一侧 20mil 处新增 SCL 过孔，孔壁间距约 0.20mm（<0.90mm）",
           _dfm31, ["DFM-13"], verify=lambda c: _verify_pcb_record_id(c, "dfm_via_close_hole_b"), case=DFM_CASE),
    Defect("G32", "走线宽度低于下限（5mil）", "pcb", "在 SDA 网络新增一段 5mil（0.127mm）走线，低于 0.20–0.30mm 窗口下限",
           _dfm32, ["DFM-14"], verify=lambda c: _verify_pcb_track_width_exists(c, "SDA", 5), case=DFM_CASE),
    Defect("G33", "PCB 残留孤儿铜网络（过孔）", "pcb", "新增网络名为 GHOST_VIA 的过孔，网表中不存在该网络",
           _dfm33, ["DFM-15"], verify=lambda c: _verify_pcb_record_id(c, "dfm_orphan_via"), case=DFM_CASE),
    Defect("G34", "走线穿越异网焊盘（U1.6 SCL）", "pcb", "VCC 走线水平穿过 U1.6（SCL 焊盘）中心，走线-焊盘间距为 0",
           _dfm34, ["DFM-16"], verify=lambda c: _verify_pcb_record_id(c, "dfm_track_through_scl_pad"), case=DFM_CASE),
    Defect("G35", "关键属性为占位符（Value 空 + MPN TBD）", "netlist", "U1 的 Value 清空、Manufacturer Part 改为 TBD",
           _dfm35, ["DFM-17"],
           verify=lambda c: _verify_netlist_prop(c, "U1", "Value", "") and _verify_netlist_prop(c, "U1", "Manufacturer Part", "TBD"),
           case=DFM_CASE),
    Defect("G36", "板框自交（反向蝴蝶结）", "pcb", "板框路径改为另一组自交多边形（0,0→1181,0→0,787→1181,787→0,0）",
           _dfm36, ["DFM-18"], verify=_verify_pcb_outline_alt, case=DFM_CASE),
    Defect("G37", "GND 过孔数量超上限（第二颗）", "pcb", "在另一空白处新增一颗 GND 过孔，GND 过孔总数由 5 增至 6",
           _dfm37, ["DFM-19"], verify=lambda c: _verify_pcb_via_count(c, "GND", 6), case=DFM_CASE),
]


# --------------------------------------------------------------------------
# 离线快照案例（power-snapshot-min）：供应 / 降额 / 热余量 / SPICE 工作点
# --------------------------------------------------------------------------

POWER_SNAPSHOT_CASE = "power-snapshot-min"


def _edit_json_file(path: str, fn: Callable[[dict], None]) -> None:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise InjectionError(f"快照 JSON 顶层必须是对象: {path}")
    fn(data)
    _write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _verify_json_value(path: str, getter: Callable[[dict], object], expected: object) -> bool:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        return isinstance(data, dict) and getter(data) == expected
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _psm01_low_stock(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        part = d["parts"]["C6186"]
        part["stock"] = 10
        part["stock_sz"] = 10

    _edit_json_file(os.path.join(case_dir, "supply-snapshot.json"), _mut)


def _psm02_eol(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["parts"]["C20917"]["lifecycle"] = "eol"

    _edit_json_file(os.path.join(case_dir, "supply-snapshot.json"), _mut)


def _psm03_over_budget(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        part = d["parts"]["C6186"]
        part["unit_price"] = 0.5
        tiers = part.get("price_tiers")
        if isinstance(tiers, list):
            for t in tiers:
                if isinstance(t, dict):
                    t["unit_price"] = 0.5

    _edit_json_file(os.path.join(case_dir, "supply-snapshot.json"), _mut)


def _psm04_q1_vds_derating(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["parts"]["C20917"]["fields"]["vds_max"]["value"] = 6.0

    _edit_json_file(os.path.join(case_dir, "datasheet-snapshot.json"), _mut)


def _psm05_u1_vin_derating(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["parts"]["C6186"]["fields"]["vin_max"]["value"] = 6.0

    _edit_json_file(os.path.join(case_dir, "datasheet-snapshot.json"), _mut)


def _psm06_u1_thermal(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["parts"]["C6186"]["fields"]["r_theta_ja"]["value"] = 250.0

    _edit_json_file(os.path.join(case_dir, "datasheet-snapshot.json"), _mut)


def _psm07_spice_node(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["nodes"]["3v3"] = 3.05

    _edit_json_file(os.path.join(case_dir, "spice-operating-point.json"), _mut)


def _psm08_spice_current(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["currents"]["v_ldo#branch"] = -0.35

    _edit_json_file(os.path.join(case_dir, "spice-operating-point.json"), _mut)


POWER_SNAPSHOT_DEFECTS: list[Defect] = [
    Defect(
        "P00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷，用于检验零误报",
        lambda c: None, [], case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P01", "LCSC 库存不足（C6186 降至 10 颗）", "snapshot",
        "将 supply-snapshot.json 中 C6186 库存改为 10（100 块投产需 ≥100）",
        _psm01_low_stock, ["PSM-SUP-STOCK", "PSM-SUP-BUDGET"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "supply-snapshot.json"),
            lambda d: d["parts"]["C6186"]["stock"], 10,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P02", "器件生命周期转为 EOL（C20917）", "snapshot",
        "将 supply-snapshot.json 中 C20917 lifecycle 改为 eol（不在 allowed_lifecycle=['active']）",
        _psm02_eol, ["PSM-SUP-STOCK", "PSM-SUP-BUDGET"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "supply-snapshot.json"),
            lambda d: d["parts"]["C20917"]["lifecycle"], "eol",
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P03", "采购总成本超预算（C6186 单价涨至 0.50 USD）", "snapshot",
        "将 supply-snapshot.json 中 C6186 阶梯单价统一改为 0.50 USD，100 块整板成本 > 30 USD",
        _psm03_over_budget, ["PSM-SUP-BUDGET"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "supply-snapshot.json"),
            lambda d: d["parts"]["C6186"]["unit_price"], 0.5,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P04", "Q1 VDS 降额越限（vds_max 降至 6.0V）", "snapshot",
        "将 datasheet-snapshot.json 中 C20917 vds_max 改为 6.0V（5.0/6.0=83.3% > 80%）",
        _psm04_q1_vds_derating, ["PSM-DER-Q1-VDS"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "datasheet-snapshot.json"),
            lambda d: d["parts"]["C20917"]["fields"]["vds_max"]["value"], 6.0,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P05", "U1 VIN 降额越限（vin_max 降至 6.0V）", "snapshot",
        "将 datasheet-snapshot.json 中 C6186 vin_max 改为 6.0V（5.0/6.0=83.3% > 80%）",
        _psm05_u1_vin_derating, ["PSM-DER-U1-VIN"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "datasheet-snapshot.json"),
            lambda d: d["parts"]["C6186"]["fields"]["vin_max"]["value"], 6.0,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P06", "U1 室温结温超限（RθJA 升至 250°C/W）", "snapshot",
        "将 datasheet-snapshot.json 中 C6186 r_theta_ja 改为 250°C/W（25+0.34×250=110°C > 100°C）",
        _psm06_u1_thermal, ["PSM-TH-U1-AMBIENT25"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "datasheet-snapshot.json"),
            lambda d: d["parts"]["C6186"]["fields"]["r_theta_ja"]["value"], 250.0,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P07", "SPICE 节点电压越窗（3v3 跌至 3.05V）", "snapshot",
        "将 spice-operating-point.json 中 nodes['3v3'] 改为 3.05V（窗口 [3.2, 3.4]V）",
        _psm07_spice_node, ["PSM-SP-NODES"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "spice-operating-point.json"),
            lambda d: d["nodes"]["3v3"], 3.05,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
    Defect(
        "P08", "SPICE 支路电流越窗（v_ldo 升至 -0.35A）", "snapshot",
        "将 spice-operating-point.json 中 currents['v_ldo#branch'] 改为 -0.35A（窗口 [-0.21, -0.19]A）",
        _psm08_spice_current, ["PSM-SP-CURRENTS"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "spice-operating-point.json"),
            lambda d: d["currents"]["v_ldo#branch"], -0.35,
        ),
        case=POWER_SNAPSHOT_CASE,
    ),
]


# --------------------------------------------------------------------------
# 多模块原理图夹具（schematic-blocks-min）：17 类原理图域缺陷（S00 对照 + S01-S04, S06-S18）
# 注：X-SCH-5（pin_voltage_window）因已锁定的 assertions.json 仅声明单条电源轨
# VOUT_3V3，改接他轨会诚实返回 UNVERIFIABLE 而非 FAIL，故不计入 FAIL 预期缺陷池。
# --------------------------------------------------------------------------

SCHEMATIC_BLOCKS_CASE = "schematic-blocks-min"


def _sch_nl(case_dir: str) -> str:
    return os.path.join(case_dir, "export", "schematic-blocks-min-netlist.net")


def _sch_set_value(case_dir: str, des: str, new_val: str) -> None:
    def _mut(data: dict) -> None:
        _comp(data, des)["props"]["Value"] = new_val

    _edit_netlist(_sch_nl(case_dir), _mut)


def _sch_verify_value(case_dir: str, des: str, expected: str) -> bool:
    try:
        with open(_sch_nl(case_dir), encoding="utf-8-sig") as f:
            data = json.load(f)
        return _comp(data, des)["props"].get("Value") == expected
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _sch_set_pin_net(case_dir: str, des: str, pin: str, new_net: str) -> None:
    def _mut(data: dict) -> None:
        _comp(data, des)["pinInfoMap"][pin]["net"] = new_net

    _edit_netlist(_sch_nl(case_dir), _mut)


def _sch_verify_pin_net(case_dir: str, des: str, pin: str, expected: str) -> bool:
    try:
        with open(_sch_nl(case_dir), encoding="utf-8-sig") as f:
            data = json.load(f)
        return _comp(data, des)["pinInfoMap"][pin].get("net") == expected
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _sch_swap_pins(case_dir: str, des: str, pin_a: str, pin_b: str) -> None:
    def _mut(data: dict) -> None:
        pm = _comp(data, des)["pinInfoMap"]
        pm[pin_a]["net"], pm[pin_b]["net"] = pm[pin_b]["net"], pm[pin_a]["net"]

    _edit_netlist(_sch_nl(case_dir), _mut)


def _sch_make_val_defect(did: str, name: str, desc: str, des: str, new_val: str, expected: str) -> Defect:
    return Defect(
        did, name, "netlist", desc,
        lambda c, d=des, v=new_val: _sch_set_value(c, d, v),
        [expected],
        verify=lambda c, d=des, v=new_val: _sch_verify_value(c, d, v),
        case=SCHEMATIC_BLOCKS_CASE,
    )


def _sch_make_pin_defect(did: str, name: str, desc: str, des: str, pin: str, new_net: str, expected: str) -> Defect:
    return Defect(
        did, name, "netlist", desc,
        lambda c, d=des, p=pin, n=new_net: _sch_set_pin_net(c, d, p, n),
        [expected],
        verify=lambda c, d=des, p=pin, n=new_net: _sch_verify_pin_net(c, d, p, n),
        case=SCHEMATIC_BLOCKS_CASE,
    )


SCHEMATIC_BLOCKS_DEFECTS: list[Defect] = [
    Defect(
        "S00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷，用于检验零误报",
        lambda c: None, [], case=SCHEMATIC_BLOCKS_CASE,
    ),
    _sch_make_val_defect("S01", "充电 PROG 电阻误配（R1=10kΩ）", "将 U3 充电电流设定电阻 R1 由 2kΩ 改为 10kΩ", "R1", "10kΩ", "X-SCH-1"),
    _sch_make_val_defect("S02", "Buck 功率电感误配（L1=10uH）", "将 L1 由 4.7uH 改为 10uH", "L1", "10uH", "X-SCH-2"),
    _sch_make_pin_defect("S03", "EN 上拉断开（R2.2 改接 OPEN_EN）", "将 R2 pin2 从 VIN_5V 改接 OPEN_EN", "R2", "2", "OPEN_EN", "X-SCH-3"),
    _sch_make_val_defect("S04", "分压比偏移（R4=100kΩ）", "将分压上电阻 R4 由 10kΩ 改为 100kΩ", "R4", "100kΩ", "X-SCH-4"),
    _sch_make_val_defect("S06", "复位上拉阻值越窗（R6=100kΩ）", "将 NRST 上拉电阻 R6 由 10kΩ 改为 100kΩ", "R6", "100kΩ", "X-SCH-6"),
    _sch_make_val_defect("S07", "晶振负载电容失配（C5=47pF）", "将晶振负载电容 C5 由 22pF 改为 47pF", "C5", "47pF", "X-SCH-7"),
    _sch_make_pin_defect("S08", "SWD 时钟脚断线（J1.2 改接 NC_SWCLK）", "将 J1 pin2 从 SWCLK 改接 NC_SWCLK", "J1", "2", "NC_SWCLK", "X-SCH-8"),
    Defect(
        "S09", "UART TX/RX 未交叉（交换 J2.1/J2.2）", "netlist", "交换 J2 pin1 与 pin2 网络导致 TX-TX / RX-RX",
        lambda c: _sch_swap_pins(c, "J2", "1", "2"),
        ["X-SCH-9"],
        verify=lambda c: _sch_verify_pin_net(c, "J2", "1", "UART_RX") and _sch_verify_pin_net(c, "J2", "2", "UART_TX"),
        case=SCHEMATIC_BLOCKS_CASE,
    ),
    _sch_make_pin_defect("S10", "ESD TVS 断线（D2.1 改接 NC_ESD）", "将 D2 pin1 从 UART_TX 改接 NC_ESD", "D2", "1", "NC_ESD", "X-SCH-10"),
    _sch_make_val_defect("S11", "USB 差分串联匹配失配（R8=47Ω）", "将 R8 由 22Ω 改为 47Ω", "R8", "47Ω", "X-SCH-11"),
    _sch_make_val_defect("S12", "CAN 终端电阻错误（R10=10kΩ）", "将 CANH/CANL 终端电阻 R10 由 120Ω 改为 10kΩ", "R10", "10kΩ", "X-SCH-12"),
    _sch_make_val_defect("S13", "音频耦合电容误配（C7=100nF）", "将耦合电容 C7 由 1uF 改为 100nF", "C7", "100nF", "X-SCH-13"),
    _sch_make_val_defect("S14", "检流电阻误配（R11=100mΩ）", "将 R11 由 10mΩ 改为 100mΩ", "R11", "100mΩ", "X-SCH-14"),
    _sch_make_pin_defect("S15", "运放负反馈开路（R12.2 改接 NC_OP）", "将 R12 pin2 从 OP_OUT 改接 NC_OP", "R12", "2", "NC_OP", "X-SCH-15"),
    _sch_make_val_defect("S16", "MOSFET 栅极驱动电阻误配（R13=1kΩ）", "将 R13 由 100Ω 改为 1kΩ", "R13", "1kΩ", "X-SCH-16"),
    _sch_make_pin_defect("S17", "SPI 片选冲突（U11.4 改接 SPI_CS0）", "将 U11 pin4 从 SPI_CS1 改接 SPI_CS0", "U11", "4", "SPI_CS0", "X-SCH-17"),
    _sch_make_val_defect("S18", "SD 上拉阻值越窗（R16=100kΩ）", "将 SD_CMD 上拉电阻 R16 由 10kΩ 改为 100kΩ", "R16", "100kΩ", "X-SCH-18"),
]


# --------------------------------------------------------------------------
# 7 个几何/高速/矩阵最小夹具（各含 1 对照 + 2 手术级缺陷 = +14 缺陷）
# --------------------------------------------------------------------------

CRYSTAL_GUARD_CASE = "crystal-guard-min"
DIFF_PAIR_CASE = "diff-pair-min"
HV_CREEPAGE_CASE = "hv-creepage-min"
LED_MATRIX_CASE = "led-matrix-min"
MOUNTING_HOLES_CASE = "mounting-holes-m3"
QFN_FANOUT_CASE = "qfn-fanout-min"
SMT_FIDUCIAL_CASE = "smt-fiducial-min"
UPSTREAM_RC_CASE = "upstream-rc-filter"


def _append_fixture_pcb_line(path: str, record_id: str, net: str, layer_id: int, x1: float, y1: float, x2: float, y2: float, width: float) -> None:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    head = json.dumps({"type": "LINE", "ticket": 9901, "id": record_id}, separators=(",", ":"))
    body = json.dumps(
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "layerId": layer_id,
            "startX": x1,
            "startY": y1,
            "endX": x2,
            "endY": y2,
            "width": width,
            "locked": False,
            "zIndex": -1,
        },
        separators=(",", ":"),
    )
    sep = "" if text.endswith("\n") else "\n"
    _write_text_atomic(path, f"{text}{sep}{head}||{body}|\n")


def _append_fixture_pcb_via(path: str, record_id: str, net: str, x: float, y: float, hole: float, diameter: float) -> None:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    head = json.dumps({"type": "VIA", "ticket": 9902, "id": record_id}, separators=(",", ":"))
    body = json.dumps(
        {
            "partitionId": "",
            "groupId": 0,
            "netName": net,
            "ruleName": "",
            "centerX": x,
            "centerY": y,
            "holeDiameter": hole,
            "viaDiameter": diameter,
            "viaType": "NORMAL",
            "topSolderExpansion": None,
            "bottomSolderExpansion": None,
            "locked": False,
            "zIndex": -1,
        },
        separators=(",", ":"),
    )
    sep = "" if text.endswith("\n") else "\n"
    _write_text_atomic(path, f"{text}{sep}{head}||{body}|\n")


def _shrink_board_outline_x(path: str, old_min: float = 1000.0, new_x: float = 900.0) -> None:
    def _mut(head: dict, body: dict) -> object:
        if head.get("type") == "POLY" and body.get("layerId") == 11 and isinstance(body.get("path"), list):
            p = list(body["path"])
            changed = False
            i = 0
            while i < len(p):
                if p[i] == "L":
                    i += 1
                    continue
                if isinstance(p[i], (int, float)) and not isinstance(p[i], bool) and p[i] > old_min:
                    p[i] = new_x
                    changed = True
                i += 2
            if changed:
                nb = dict(body)
                nb["path"] = p
                return nb
        return None

    _rewrite_pcb(path, _mut)


def _verify_outline_has_x(path: str, expected_x: float) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if '"POLY"' not in line or '"layerId":11' not in line:
                    continue
                _, _, rest = line.partition("||")
                body = json.loads(rest.rstrip("|\r\n"))
                p = body.get("path") or []
                if expected_x in p:
                    return True
    except (OSError, ValueError, RecursionError):
        return False
    return False


def _mh_shrink_hole(case_dir: str) -> None:
    def _mut(head: dict, body: dict) -> object:
        if head.get("type") == "PAD" and isinstance(body.get("hole"), dict):
            w = body["hole"].get("width")
            if isinstance(w, (int, float)) and w > 120:
                nb = dict(body)
                nh = dict(body["hole"])
                nh["width"] = 40.0
                nh["height"] = 40.0
                nb["hole"] = nh
                return nb
        return None

    _rewrite_pcb(os.path.join(case_dir, "pcb", "PCB1.epcb2"), _mut)


def _verify_mh_shrunk(case_dir: str) -> bool:
    try:
        with open(os.path.join(case_dir, "pcb", "PCB1.epcb2"), encoding="utf-8") as f:
            for line in f:
                if '"PAD"' not in line:
                    continue
                _, _, rest = line.partition("||")
                body = json.loads(rest.rstrip("|\r\n"))
                h = body.get("hole") or {}
                if h.get("width") == 40.0 and h.get("height") == 40.0:
                    return True
    except (OSError, ValueError, RecursionError):
        return False
    return False


def _qfn_enlarge_via_hole(case_dir: str) -> None:
    def _mut(head: dict, body: dict) -> object:
        if head.get("type") == "VIA" and head.get("id") == "a1b2c3d4e5f60301":
            nb = dict(body)
            nb["holeDiameter"] = 24.0
            return nb
        return None

    _rewrite_pcb(os.path.join(case_dir, "pcb", "PCB1.epcb2"), _mut)


def _verify_qfn_via_hole(case_dir: str) -> bool:
    try:
        with open(os.path.join(case_dir, "pcb", "PCB1.epcb2"), encoding="utf-8") as f:
            for line in f:
                if "a1b2c3d4e5f60301" not in line or '"VIA"' not in line:
                    continue
                _, _, rest = line.partition("||")
                body = json.loads(rest.rstrip("|\r\n"))
                return body.get("holeDiameter") == 24.0
    except (OSError, ValueError, RecursionError):
        return False
    return False


def _fid_move_collinear(case_dir: str) -> None:
    def _mut(head: dict, body: dict) -> object:
        if head.get("type") == "COMPONENT" and head.get("id") == "a1b2c3d4e5f60103":
            nb = dict(body)
            nb["y"] = 137.795
            return nb
        return None

    _rewrite_pcb(os.path.join(case_dir, "pcb", "PCB1.epcb2"), _mut)


def _verify_fid_collinear(case_dir: str) -> bool:
    try:
        with open(os.path.join(case_dir, "pcb", "PCB1.epcb2"), encoding="utf-8") as f:
            for line in f:
                if "a1b2c3d4e5f60103" not in line or '"COMPONENT"' not in line:
                    continue
                _, _, rest = line.partition("||")
                body = json.loads(rest.rstrip("|\r\n"))
                return body.get("y") == 137.795
    except (OSError, ValueError, RecursionError):
        return False
    return False


def _fid_drop_third(case_dir: str) -> None:
    def _mut(head: dict, body: dict) -> object:
        if head.get("type") == "COMPONENT" and head.get("id") == "a1b2c3d4e5f60103":
            return "drop"
        return None

    _rewrite_pcb(os.path.join(case_dir, "pcb", "PCB1.epcb2"), _mut)


def _verify_fid_dropped(case_dir: str) -> bool:
    try:
        with open(os.path.join(case_dir, "pcb", "PCB1.epcb2"), encoding="utf-8") as f:
            for line in f:
                if '"COMPONENT"' in line and "a1b2c3d4e5f60103" in line:
                    return False
        return True
    except OSError:
        return False


def _dp_skew_runtime(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        m = d["pcb"]["pcbs"][0]["padPairLengths"]["groups"][0]["measurements"][0]
        m["minWireLength"] = 200.0

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _verify_dp_skew_runtime(case_dir: str) -> bool:
    return _verify_json_value(
        os.path.join(case_dir, "runtime", "evidence.json"),
        lambda d: d["pcb"]["pcbs"][0]["padPairLengths"]["groups"][0]["measurements"][0]["minWireLength"],
        200.0,
    )


def _led_edit_pin(case_dir: str, des: str, pin: str, new_net: str) -> None:
    def _mut(d: dict) -> None:
        d["production"]["sch"]["table"][des]["pins"][pin] = new_net

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _led_verify_pin(case_dir: str, des: str, pin: str, expected: str) -> bool:
    return _verify_json_value(
        os.path.join(case_dir, "runtime", "evidence.json"),
        lambda d: d["production"]["sch"]["table"][des]["pins"][pin],
        expected,
    )


CRYSTAL_GUARD_DEFECTS: list[Defect] = [
    Defect("CG00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=CRYSTAL_GUARD_CASE),
    Defect(
        "CG01", "噪声走线穿越晶振 Y1 禁布区", "pcb", "在顶层新增 SIG_NOISE 走线穿越 Y1 禁布区",
        lambda c: _append_fixture_pcb_line(os.path.join(c, "pcb", "PCB1.epcb2"), "inj_cry_track", "SIG_NOISE", 1, 160.0, 669.0, 230.0, 669.0, 10.0),
        ["X-CRY-1"],
        verify=lambda c: _verify_pcb_record_id(c, "inj_cry_track"),
        case=CRYSTAL_GUARD_CASE,
    ),
    Defect(
        "CG02", "板框宽度收缩（30mm → 22.86mm）", "pcb", "将板框多边形右边界 x=1181 收缩为 900 mil",
        lambda c: _shrink_board_outline_x(os.path.join(c, "pcb", "PCB1.epcb2"), 1000.0, 900.0),
        ["CRY-BASE-1"],
        verify=lambda c: _verify_outline_has_x(os.path.join(c, "pcb", "PCB1.epcb2"), 900.0),
        case=CRYSTAL_GUARD_CASE,
    ),
]

DIFF_PAIR_DEFECTS: list[Defect] = [
    Defect("DP00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=DIFF_PAIR_CASE),
    Defect(
        "DP01", "差分对长度偏斜超限（runtime 测得偏斜 13.7mm > 4mm）", "runtime",
        "将变体 runtime/evidence.json 中 DIFF_SDA_SCL 正端 minWireLength 改为 200mil（偏斜 540.3mil≈13.72mm > 4mm）",
        _dp_skew_runtime,
        ["X-DIFF-1"],
        verify=_verify_dp_skew_runtime,
        case=DIFF_PAIR_CASE,
    ),
    Defect(
        "DP02", "板框宽度收缩（30mm → 22.86mm）", "pcb", "将板框多边形右边界 x=1181 收缩为 900 mil",
        lambda c: _shrink_board_outline_x(os.path.join(c, "pcb", "PCB1.epcb2"), 1000.0, 900.0),
        ["DP-BASE-1"],
        verify=lambda c: _verify_outline_has_x(os.path.join(c, "pcb", "PCB1.epcb2"), 900.0),
        case=DIFF_PAIR_CASE,
    ),
]

HV_CREEPAGE_DEFECTS: list[Defect] = [
    Defect("HV00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=HV_CREEPAGE_CASE),
    Defect(
        "HV01", "GND 走线逼近 HV_DC 焊盘（< 2mm）", "pcb", "在顶层距 HV_DC 焊盘仅约 0.61mm 处新增 GND 走线",
        lambda c: _append_fixture_pcb_line(os.path.join(c, "pcb", "PCB1.epcb2"), "inj_hv_close", "GND", 1, 1033.0, 645.0, 1092.0, 645.0, 10.0),
        ["X-HV-1"],
        verify=lambda c: _verify_pcb_record_id(c, "inj_hv_close"),
        case=HV_CREEPAGE_CASE,
    ),
    Defect(
        "HV02", "板框宽度收缩（30mm → 22.86mm）", "pcb", "将板框多边形右边界 x=1181 收缩为 900 mil",
        lambda c: _shrink_board_outline_x(os.path.join(c, "pcb", "PCB1.epcb2"), 1000.0, 900.0),
        ["HV-BASE-1"],
        verify=lambda c: _verify_outline_has_x(os.path.join(c, "pcb", "PCB1.epcb2"), 900.0),
        case=HV_CREEPAGE_CASE,
    ),
]

LED_MATRIX_DEFECTS: list[Defect] = [
    Defect("LM00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=LED_MATRIX_CASE),
    Defect(
        "LM01", "LED1 行网络断接（runtime 引脚表 ROW0 → ROW_OPEN）", "runtime",
        "将变体 runtime/evidence.json 中 LED1 pin1 由 ROW0 改为 ROW_OPEN",
        lambda c: _led_edit_pin(c, "LED1", "1", "ROW_OPEN"),
        ["X-LED-1"],
        verify=lambda c: _led_verify_pin(c, "LED1", "1", "ROW_OPEN"),
        case=LED_MATRIX_CASE,
    ),
    Defect(
        "LM02", "LED2 列网络重叠（runtime 引脚表 COL1 → COL0）", "runtime",
        "将变体 runtime/evidence.json 中 LED2 pin2 由 COL1 改为 COL0 造成矩阵坐标冲突",
        lambda c: _led_edit_pin(c, "LED2", "2", "COL0"),
        ["X-LED-1"],
        verify=lambda c: _led_verify_pin(c, "LED2", "2", "COL0"),
        case=LED_MATRIX_CASE,
    ),
]

MOUNTING_HOLES_DEFECTS: list[Defect] = [
    Defect("MH00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=MOUNTING_HOLES_CASE),
    Defect(
        "MH01", "非豁免走线侵入 H1 安装孔净空", "pcb", "在顶层穿过 H1 (160, 625) 新增 SIG_INVADE 走线",
        lambda c: _append_fixture_pcb_line(os.path.join(c, "pcb", "PCB1.epcb2"), "inj_mh_track", "SIG_INVADE", 1, 160.0, 560.0, 160.0, 690.0, 10.0),
        ["X-MH-1"],
        verify=lambda c: _verify_pcb_record_id(c, "inj_mh_track"),
        case=MOUNTING_HOLES_CASE,
    ),
    Defect(
        "MH02", "M3 安装孔孔径缩小（125.984 → 40 mil）", "pcb", "将 M3 安装孔钻孔直径由 3.2mm 缩至 1.02mm",
        _mh_shrink_hole,
        ["MH-1", "MH-2"],
        verify=_verify_mh_shrunk,
        case=MOUNTING_HOLES_CASE,
    ),
]

QFN_FANOUT_DEFECTS: list[Defect] = [
    Defect("QF00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=QFN_FANOUT_CASE),
    Defect(
        "QF01", "QFN 扇出过孔间距过近（< 1.0mm）", "pcb", "在距既有扇出过孔 0.41mm 处新增过孔 inj_qfn_close_via",
        lambda c: _append_fixture_pcb_via(os.path.join(c, "pcb", "PCB1.epcb2"), "inj_qfn_close_via", "", 1020.0, 590.551, 12.0, 24.0),
        ["X-QFN-1"],
        verify=lambda c: _verify_pcb_record_id(c, "inj_qfn_close_via"),
        case=QFN_FANOUT_CASE,
    ),
    Defect(
        "QF02", "QFN 扇出过孔钻孔超上限（> 0.4mm）", "pcb", "将扇出过孔 a1b2c3d4e5f60301 钻孔由 12mil 增至 24mil（0.61mm）",
        _qfn_enlarge_via_hole,
        ["X-QFN-1"],
        verify=_verify_qfn_via_hole,
        case=QFN_FANOUT_CASE,
    ),
]

SMT_FIDUCIAL_DEFECTS: list[Defect] = [
    Defect("FD00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=SMT_FIDUCIAL_CASE),
    Defect(
        "FD01", "三颗 Mark 点共线", "pcb", "将 FID3 的 y 坐标移至 137.795mil 与 FID1/FID2 共线",
        _fid_move_collinear,
        ["X-FID-1"],
        verify=_verify_fid_collinear,
        case=SMT_FIDUCIAL_CASE,
    ),
    Defect(
        "FD02", "缺失第 3 颗 Mark 点 FID3", "pcb", "删除 FID3 器件记录使 Mark 点不足 3 颗",
        _fid_drop_third,
        ["X-FID-1"],
        verify=_verify_fid_dropped,
        case=SMT_FIDUCIAL_CASE,
    ),
]


def _ur_break_r1_pin2(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        _comp(d, "R1")["pinInfoMap"]["2"]["net"] = "OPEN_OUT"

    _edit_netlist(os.path.join(case_dir, "export", "schematic-netlist.net"), _mut)


def _ur_replace_pcb_info(case_dir: str, old: str, new: str) -> None:
    def _mut(d: dict) -> None:
        text = d["production"]["board"]["pcbInfoText"]
        if old not in text:
            raise InjectionError(f"pcbInfoText 未找到目标片段: {old}")
        d["production"]["board"]["pcbInfoText"] = text.replace(old, new, 1)

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _ur_verify_pcb_info_contains(case_dir: str, needle: str) -> bool:
    try:
        with open(os.path.join(case_dir, "runtime", "evidence.json"), encoding="utf-8-sig") as f:
            d = json.load(f)
        return needle in d["production"]["board"]["pcbInfoText"]
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return False


def _ur_set_copper_layers(case_dir: str, layers: int) -> None:
    def _mut(d: dict) -> None:
        pcb0 = d["pcb"]["pcbs"][0]
        pcb0["copperLayerCount"] = layers
        if layers == 4:
            st_layers = pcb0["stackup"]["layers"]
            st_layers.extend([
                {
                    "layerId": 15,
                    "layerName": "Inner1",
                    "layerType": "SIGNAL",
                    "kind": "copper",
                    "material": None,
                    "thickness": 1.379,
                    "permittivity": 0,
                    "lossTangent": 0,
                    "isKeepIsland": True,
                    "zIndex": 2000,
                },
                {
                    "layerId": 16,
                    "layerName": "Inner2",
                    "layerType": "SIGNAL",
                    "kind": "copper",
                    "material": None,
                    "thickness": 1.379,
                    "permittivity": 0,
                    "lossTangent": 0,
                    "isKeepIsland": True,
                    "zIndex": 3000,
                },
            ])

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _ur_inject_pin_diff(case_dir: str) -> None:
    def _mut(d: dict) -> None:
        d["production"]["diff"]["pinDiffCount"] = 1
        d["production"]["diff"]["pinDiffs"] = [
            {"designator": "R1", "pin": "2", "schNet": "OUT", "pcbNet": "OPEN"}
        ]

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _ur_set_stackup_thickness(case_dir: str, mil: float) -> None:
    def _mut(d: dict) -> None:
        d["pcb"]["pcbs"][0]["stackup"]["totalThickness"] = mil

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _ur_set_sch_bom_qty(case_dir: str, qty: int) -> None:
    def _mut(d: dict) -> None:
        d["production"]["files"]["schBom"]["quantitySum"] = qty

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


def _ur_set_gerber_size(case_dir: str, size: int) -> None:
    def _mut(d: dict) -> None:
        d["production"]["files"]["gerber"]["size"] = size

    _edit_json_file(os.path.join(case_dir, "runtime", "evidence.json"), _mut)


UPSTREAM_RC_DEFECTS: list[Defect] = [
    Defect("UR00", "对照组（未改动）", "control", "复制工程但未注入任何缺陷", lambda c: None, [], case=UPSTREAM_RC_CASE),
    Defect(
        "UR01", "R1.2 脱离 OUT 网络（断路）", "netlist",
        "将 export/schematic-netlist.net 中 R1 第 2 脚由 OUT 改为 OPEN_OUT",
        _ur_break_r1_pin2,
        ["RC-1"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "export", "schematic-netlist.net"),
            lambda d: _comp(d, "R1")["pinInfoMap"]["2"]["net"],
            "OPEN_OUT",
        ),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR02", "板框尺寸超差（runtime pcbInfo 984×787 → 1500×787 mil）", "runtime",
        "模拟 runtime/evidence.json 中板框宽变为 1500 mil（38.1mm ≠ 25mm）",
        lambda c: _ur_replace_pcb_info(c, "984mil x 787mil", "1500mil x 787mil"),
        ["RC-4"],
        verify=lambda c: _ur_verify_pcb_info_contains(c, "1500mil x 787mil"),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR03", "铜层数不符（runtime 2 层 → 一致的 4 层叠层）", "runtime",
        "将变体 runtime/evidence.json 中 copperLayerCount 改为 4 并同步追加 Inner1/Inner2 两层铜层明细",
        lambda c: _ur_set_copper_layers(c, 4),
        ["RC-5"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "runtime", "evidence.json"),
            lambda d: (
                d["pcb"]["pcbs"][0]["copperLayerCount"],
                sum(1 for lyr in d["pcb"]["pcbs"][0]["stackup"]["layers"] if lyr.get("kind") == "copper"),
            ),
            (4, 4),
        ),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR04", "原理图与 PCB 网表不同源（pinDiffCount=1）", "runtime",
        "在变体 runtime/evidence.json 的 production.diff 中注入 1 条引脚级网表差异",
        _ur_inject_pin_diff,
        ["RC-6"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "runtime", "evidence.json"),
            lambda d: d["production"]["diff"]["pinDiffCount"],
            1,
        ),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR05", "存在未布线网络（runtime 未布线 0 → 1）", "runtime",
        "模拟 runtime/evidence.json 的 pcbInfoText 中出现 1 个未布线网络",
        lambda c: _ur_replace_pcb_info(c, "未布线 0", "未布线 1"),
        ["RC-7"],
        verify=lambda c: _ur_verify_pcb_info_contains(c, "未布线 1"),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR06", "叠层总厚超标（runtime 62.994 → 95.0 mil ≈ 2.41mm）", "runtime",
        "将变体 runtime/evidence.json 中 stackup.totalThickness 改为 95.0 mil（超出 1.5–1.7mm）",
        lambda c: _ur_set_stackup_thickness(c, 95.0),
        ["X-UP-3"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "runtime", "evidence.json"),
            lambda d: d["pcb"]["pcbs"][0]["stackup"]["totalThickness"],
            95.0,
        ),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR07", "原理图 BOM 数量与器件数不一致（3 → 2）", "runtime",
        "将变体 runtime/evidence.json 中 production.files.schBom.quantitySum 改为 2",
        lambda c: _ur_set_sch_bom_qty(c, 2),
        ["X-UP-4"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "runtime", "evidence.json"),
            lambda d: d["production"]["files"]["schBom"]["quantitySum"],
            2,
        ),
        case=UPSTREAM_RC_CASE,
    ),
    Defect(
        "UR08", "Gerber 导出文件为空（size=0）", "runtime",
        "将变体 runtime/evidence.json 中 production.files.gerber.size 改为 0",
        lambda c: _ur_set_gerber_size(c, 0),
        ["X-UP-6"],
        verify=lambda c: _verify_json_value(
            os.path.join(c, "runtime", "evidence.json"),
            lambda d: d["production"]["files"]["gerber"]["size"],
            0,
        ),
        case=UPSTREAM_RC_CASE,
    ),
]


def defects_for(case: str | None) -> list[Defect]:
    """返回适用于该案例的缺陷集。

    位号与网络名是案例专属的，跨案例套用会注入失败或注入到错误对象上，
    因此按案例名分流；未知案例名回落到案例 1 的缺陷集并保持旧行为。
    """
    name = os.path.basename(os.path.normpath(case)) if case else ""
    if name == I2C_CASE:
        return I2C_DEFECTS
    if name == "i2c-address-shared":
        return I2C_ADDRESS_DEFECTS
    if name == LDO_CASE:
        return LDO_DEFECTS + LDO_DEFECTS_B2
    if name == SIX_LAYER_CASE:
        return SIX_LAYER_DEFECTS
    if name == EIGHT_LAYER_CASE:
        return EIGHT_LAYER_DEFECTS
    if name == DFM_CASE:
        return DFM_DEFECTS
    if name == POWER_SNAPSHOT_CASE:
        return POWER_SNAPSHOT_DEFECTS
    if name == SCHEMATIC_BLOCKS_CASE:
        return SCHEMATIC_BLOCKS_DEFECTS
    if name == CRYSTAL_GUARD_CASE:
        return CRYSTAL_GUARD_DEFECTS
    if name == DIFF_PAIR_CASE:
        return DIFF_PAIR_DEFECTS
    if name == HV_CREEPAGE_CASE:
        return HV_CREEPAGE_DEFECTS
    if name == LED_MATRIX_CASE:
        return LED_MATRIX_DEFECTS
    if name == MOUNTING_HOLES_CASE:
        return MOUNTING_HOLES_DEFECTS
    if name == QFN_FANOUT_CASE:
        return QFN_FANOUT_DEFECTS
    if name == SMT_FIDUCIAL_CASE:
        return SMT_FIDUCIAL_DEFECTS
    if name == UPSTREAM_RC_CASE:
        return UPSTREAM_RC_DEFECTS
    return DEFECTS


# --------------------------------------------------------------------------
# 变体生成与评估
# --------------------------------------------------------------------------


_VARIANT_MARKER = ".assertboard-variant.json"


def rewrite_variant_assertions(data: dict, defect_id: str) -> dict:
    """返回把断言集 project 路径改写为变体内部相对路径的新对象（不修改入参）。"""
    if not isinstance(data, dict):
        raise InjectionError("断言集顶层必须是 JSON 对象")
    proj_raw = data.get("project")
    if proj_raw is not None and not isinstance(proj_raw, dict):
        raise InjectionError("断言集 project 必须是 JSON 对象")

    def _rel_under(raw: str, anchor: str) -> str:
        parts = [p for p in raw.replace("\\", "/").split("/") if p]
        indices = [i for i, part in enumerate(parts) if part == anchor]
        if indices:
            # 使用最内层（最后一个）锚点：父目录名恰好也叫 export/pcb/sch 时不能误截断。
            tail = parts[indices[-1] + 1 :]
            if tail:
                return os.path.join(anchor, *tail)
            return anchor
        return os.path.join(anchor, os.path.basename(raw.replace("\\", "/")))

    proj = dict(proj_raw) if isinstance(proj_raw, dict) else {}
    # 非字符串或空白路径值不做 str() 强转（防 123/超大整数变成畸形路径），统一按缺失处理。
    if isinstance(proj.get("netlist"), str) and proj["netlist"].strip():
        proj["netlist"] = _rel_under(proj["netlist"], "export")
    else:
        proj.pop("netlist", None)
    proj["export_dir"] = "export"
    if isinstance(proj.get("pcb"), str) and proj["pcb"].strip():
        proj["pcb"] = _rel_under(proj["pcb"], "pcb")
    else:
        proj.pop("pcb", None)
    if isinstance(proj.get("sch_dir"), str) and proj["sch_dir"].strip():
        # sch_dir 指向 sch/<SheetName>，变体里保持同样的相对层级
        proj["sch_dir"] = _rel_under(proj["sch_dir"], "sch")
    else:
        proj.pop("sch_dir", None)
    raw_case = data.get("case")
    case_name = _safe_text(raw_case).strip() if isinstance(raw_case, str) and raw_case.strip() else "case"
    out = dict(data)
    out["project"] = proj
    out["case"] = f"{case_name}+{_safe_text(defect_id)}"
    return out


def _is_generated_variant_dir(path: str, defect_id: str) -> bool:
    """判断已存在的输出目录是否是本工具生成的变体，避免 rmtree 误删用户目录。"""
    marker = os.path.join(path, _VARIANT_MARKER)
    if os.path.isfile(marker):
        try:
            with open(marker, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError):
            return False
        return isinstance(meta, dict) and meta.get("defect_id") == defect_id
    # 兼容旧版本生成的变体：没有 marker，但 assertions.json 的 case 以 +缺陷号 结尾且有 export/。
    apath = os.path.join(path, "assertions.json")
    if not os.path.isfile(apath) or not os.path.isdir(os.path.join(path, "export")):
        return False
    try:
        with open(apath, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return False
    return isinstance(data, dict) and _safe_text(data.get("case", "")).endswith(f"+{defect_id}")


def is_generated_variant_dir(path: str, defect_id: str) -> bool:
    """公开的只读判定：目录是否为本工具为指定缺陷生成的变体。"""
    return _is_generated_variant_dir(path, defect_id)


def make_variant(src_case: str, dst_case: str, defect: Defect) -> str:
    """从源案例派生一个注入缺陷的变体案例目录。

    复制引擎实际读取的目录（export / pcb / sch）与断言集，
    并复制注入器不会改动的工程源文件（.eprj3 / panel / .ecfg）与 runtime/ 归档证据，
    使运行时断言在变体上仍可判定（清单哈希对不上时如实降级为 UNVERIFIABLE）。
    断言集里的 project 路径改为变体内部相对路径，避免解析器回溯到原始案例。

    sch 必须一并复制：缺了它，变体里的违反项会丢失图页定位，
    让注入实验的定位能力看起来比真实引擎弱。
    """
    if not isinstance(src_case, (str, os.PathLike)) or not isinstance(dst_case, (str, os.PathLike)):
        raise InjectionError("源案例目录与变体输出目录必须是非空字符串或路径对象")
    try:
        src_s = os.fspath(src_case)
        dst_s = os.fspath(dst_case)
    except TypeError as exc:
        raise InjectionError(f"源案例目录或变体输出目录路径对象无效: {_safe_text(exc)}") from exc
    if not isinstance(src_s, str) or not src_s.strip() or not isinstance(dst_s, str) or not dst_s.strip():
        raise InjectionError("源案例目录与变体输出目录必须是非空字符串")
    src_case = src_s
    dst_case = dst_s
    if not isinstance(defect, Defect):
        raise InjectionError(f"defect 必须是 Defect 对象，实际为 {type(defect).__name__}")
    try:
        src_abs = Path(src_case).resolve()
        dst_abs = Path(dst_case).resolve()
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise InjectionError(f"无法解析案例路径: {type(exc).__name__}: {_safe_text(exc)}") from exc
    if (
        dst_abs == src_abs
        or dst_abs.is_relative_to(src_abs)
        or src_abs.is_relative_to(dst_abs)
    ):
        raise InjectionError(
            "变体输出目录不能与源案例目录重叠（相同、位于源案例内或包含源案例）: "
            f"src={_safe_text(src_case)}, dst={_safe_text(dst_case)}"
        )
    if os.path.exists(dst_case):
        if not os.path.isdir(dst_case):
            raise InjectionError(f"变体输出路径已存在但不是目录: {dst_case}")
        try:
            existing_entries = os.listdir(dst_case)
        except OSError as exc:
            raise InjectionError(f"变体输出目录不可读: {dst_case}: {_safe_text(exc)}") from exc
        if existing_entries and not _is_generated_variant_dir(dst_case, defect.id):
            raise InjectionError(
                "变体输出目录已存在且非空，拒绝覆盖非本工具生成的目录: "
                f"{dst_case}（请更换工作目录或手动清理）"
            )
        try:
            shutil.rmtree(dst_case)
        except OSError as exc:
            raise InjectionError(f"无法清理旧变体目录 {dst_case}: {_safe_text(exc)}") from exc
    try:
        os.makedirs(dst_case)
    except OSError as exc:
        raise InjectionError(f"无法创建变体目录 {dst_case}: {_safe_text(exc)}") from exc
    try:
        return _populate_variant(src_case, dst_case, defect)
    except InjectionError:
        # 任何一步失败都不能留下带 marker 的半成品变体目录，避免后续统计/重跑误认。
        shutil.rmtree(dst_case, ignore_errors=True)
        raise
    except (OSError, shutil.Error) as exc:
        shutil.rmtree(dst_case, ignore_errors=True)
        raise InjectionError(
            f"生成变体时文件复制/写入失败: {dst_case}: {type(exc).__name__}: {_safe_text(exc)}"
        ) from exc
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        shutil.rmtree(dst_case, ignore_errors=True)
        raise InjectionError(
            f"生成变体时数据参数或结构错误: {dst_case}: {type(exc).__name__}: {_safe_text(exc)}"
        ) from exc
    except BaseException:
        shutil.rmtree(dst_case, ignore_errors=True)
        raise


def _populate_variant(src_case: str, dst_case: str, defect: Defect) -> str:
    _write_text_atomic(
        os.path.join(dst_case, _VARIANT_MARKER),
        json.dumps({"defect_id": defect.id, "name": defect.name}, ensure_ascii=True),
    )

    for sub in ("export", "pcb", "sch"):
        src_sub = os.path.join(src_case, sub)
        if os.path.isdir(src_sub):
            shutil.copytree(src_sub, os.path.join(dst_case, sub))

    # 运行时取证（默认 archived 模式）要靠「工程源文件清单哈希 + 归档证据」判定。
    # 变体若缺 .eprj3 / panel / runtime/，清单哈希必然对不上，
    # 所有运行时断言都会降级成 UNVERIFIABLE——注入实验就完全测不到它们。
    # 注入器本身**不改**这些文件，因此复制它们不会掩盖任何注入缺陷：
    # 只改导出文件（网表 / BOM / 坐标）的变体仍与归档证据一致；
    # 改了 .epcb2 / .esch2 的变体哈希会变，运行时断言如实降级为 UNVERIFIABLE。
    try:
        src_entries = sorted(os.listdir(src_case))
    except OSError as exc:
        raise InjectionError(f"源案例目录不可读: {src_case}: {_safe_text(exc)}") from exc
    for fn in src_entries:
        if fn.lower().endswith((".eprj3", ".ecfg")) or fn in (
            "supply-snapshot.json",
            "datasheet-snapshot.json",
            "spice-operating-point.json",
        ):
            shutil.copy2(os.path.join(src_case, fn), os.path.join(dst_case, fn))
    for sub in ("project", "panel", "runtime", "spice"):
        src_sub = os.path.join(src_case, sub)
        if os.path.isdir(src_sub):
            shutil.copytree(src_sub, os.path.join(dst_case, sub))

    apath = os.path.join(src_case, "assertions.json")
    try:
        load_assertions(apath)
        with open(apath, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (ValueError, RecursionError) as exc:
        raise InjectionError(f"案例断言集不是合法 JSON: {apath}: {_safe_text(exc)}") from exc
    except OSError as exc:
        raise InjectionError(f"案例断言集无效: {_safe_text(exc)}") from exc
    try:
        rewritten = rewrite_variant_assertions(data, defect.id)
    except InjectionError as exc:
        raise InjectionError(f"案例断言集 {_safe_text(exc)}: {apath}") from exc
    _write_text_atomic(
        os.path.join(dst_case, "assertions.json"),
        json.dumps(rewritten, ensure_ascii=True, indent=2),
    )

    try:
        defect.apply(dst_case)
    except InjectionError:
        raise
    except Exception as exc:
        raise InjectionError(
            f"{defect.id} 注入执行失败：{type(exc).__name__}: {_safe_text(exc)}（{_safe_text(defect.name)}）"
        ) from exc

    # 注入后必须回读校验：脚本跑完不等于注入生效。
    # D07 曾因 PAD_NET 取不到位号而静默失效，靠这条校验才能发现。
    if defect.verify is not None:
        try:
            verified = defect.verify(dst_case)
        except Exception as exc:
            raise InjectionError(
                f"{defect.id} 注入后回读校验失败：{type(exc).__name__}: {_safe_text(exc)}（{_safe_text(defect.name)}）"
            ) from exc
        if not verified:
            raise InjectionError(
                f"{defect.id} 注入后回读校验失败：目标数据未改变或文件不可解析（{defect.name}）"
            )

    return dst_case


@dataclass
class VariantResult:
    """单个变体的评估结果。"""

    defect_id: str
    name: str
    layer: str
    description: str
    expected: list[str]
    fail_ids: list[str]
    new_fail_ids: list[str]
    hit: list[str]
    missed: list[str]
    collateral: list[str]
    detected: bool
    note: str = ""
    error: str = ""
    unverifiable_expected: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        def _l(v: object) -> list:
            return [_safe_text(x) for x in v] if isinstance(v, list) else []

        return {
            "defect_id": _safe_text(self.defect_id),
            "name": _safe_text(self.name),
            "layer": _safe_text(self.layer),
            "description": _safe_text(self.description),
            "expected": _l(self.expected),
            "fail_ids": _l(self.fail_ids),
            "new_fail_ids": _l(self.new_fail_ids),
            "hit": _l(self.hit),
            "missed": _l(self.missed),
            "collateral": _l(self.collateral),
            "detected": bool(self.detected),
            "note": _safe_text(self.note),
            "error": _safe_text(self.error),
            "unverifiable_expected": (
                {_safe_text(k): _safe_text(v) for k, v in self.unverifiable_expected.items()}
                if isinstance(self.unverifiable_expected, dict) else {}
            ),
        }


def baseline_fail_ids(src_case: str) -> set[str]:
    report = run_case(src_case)
    rows = report.results if isinstance(report.results, list) else []
    return {_safe_text(getattr(r, "assertion_id", "")) for r in rows if getattr(r, "verdict", None) == Verdict.FAIL}


def evaluate_variant(case_dir: str, defect: Defect, base_fails: set[str]) -> VariantResult:
    if not isinstance(defect, Defect):
        raise InjectionError(f"defect 必须是 Defect 对象，实际为 {type(defect).__name__}")
    base_set = (
        {_safe_text(x) for x in base_fails}
        if isinstance(base_fails, (set, frozenset, list, tuple)) else set()
    )
    expected = [str(x) for x in defect.expected] if isinstance(defect.expected, (list, tuple)) else []
    try:
        report = run_case(case_dir)
    except Exception as exc:  # 变体本身坏了也要记录，不能静默跳过
        return VariantResult(
            defect_id=defect.id, name=defect.name, layer=defect.layer,
            description=defect.description, expected=list(expected),
            fail_ids=[], new_fail_ids=[], hit=[], missed=list(expected),
            collateral=[], detected=False, note=defect.note,
            error=f"{type(exc).__name__}: {_safe_text(exc)}",
        )

    rows = report.results if isinstance(report.results, (list, tuple)) else []
    fails = sorted(_safe_text(getattr(r, "assertion_id", "")) for r in rows if getattr(r, "verdict", None) == Verdict.FAIL)
    new = sorted(set(fails) - base_set)
    hit = sorted(set(new) & set(expected))
    missed = sorted(set(expected) - set(new))
    collateral = sorted(set(new) - set(expected))
    unv_expected = {
        _safe_text(getattr(r, "assertion_id", "")): _safe_text(getattr(r, "note", "") or getattr(r, "evidence", "") or "未提供原因")
        for r in rows
        if getattr(r, "verdict", None) == Verdict.UNVERIFIABLE and _safe_text(getattr(r, "assertion_id", "")) in set(expected)
    }

    return VariantResult(
        defect_id=defect.id,
        name=defect.name,
        layer=defect.layer,
        description=defect.description,
        expected=expected,
        fail_ids=fails,
        new_fail_ids=new,
        hit=hit,
        missed=missed,
        collateral=collateral,
        detected=bool(new),
        note=defect.note,
        unverifiable_expected=unv_expected,
    )


def run_study(src_case: str, work_dir: str, defect_ids: list[str] | None = None) -> dict:
    """执行完整注入实验，返回结果字典。"""
    if (
        not isinstance(src_case, (str, os.PathLike))
        or not str(src_case).strip()
        or not isinstance(work_dir, (str, os.PathLike))
        or not str(work_dir).strip()
    ):
        raise InjectionError("源案例目录与工作目录必须是非空字符串或路径对象")
    src_case = os.fspath(src_case)
    work_dir = os.fspath(work_dir)
    src_abs = os.path.normcase(os.path.abspath(src_case))
    work_abs = os.path.normcase(os.path.abspath(work_dir))
    try:
        common = os.path.commonpath([src_abs, work_abs])
    except ValueError:
        common = ""
    if common in (src_abs, work_abs):
        raise InjectionError(
            f"注入工作目录不能与源案例目录重叠: case={_safe_text(src_case)}, work={_safe_text(work_dir)}"
        )
    if defect_ids is not None:
        if isinstance(defect_ids, (str, bytes)) or not isinstance(defect_ids, (list, tuple)):
            raise InjectionError(
                f"defect_ids 必须是缺陷编号列表，实际为 {type(defect_ids).__name__}"
            )
        if not defect_ids:
            raise InjectionError(
                "defect_ids 为空列表，不会静默放大为全部缺陷；如需全部缺陷请传 None"
            )
        if not all(isinstance(i, str) and i.strip() for i in defect_ids):
            raise InjectionError("defect_ids 中的缺陷编号必须是非空字符串")
    pool = defects_for(src_case)
    if defect_ids is not None:
        known = {d.id for d in pool}
        unknown = [i for i in defect_ids if i not in known]
        if unknown:
            raise InjectionError(f"未知的缺陷编号 {unknown}；该案例可选: {sorted(known)}")
    base = baseline_fail_ids(src_case)
    defects = [d for d in pool if defect_ids is None or d.id in defect_ids]

    results: list[VariantResult] = []
    for d in defects:
        dst = os.path.join(work_dir, d.id)
        try:
            make_variant(src_case, dst, d)
        except Exception as exc:
            # 注入失败必须记录，不能静默跳过——否则会被算成「未检出」
            results.append(
                VariantResult(
                    defect_id=d.id, name=d.name, layer=d.layer, description=d.description,
                    expected=list(d.expected), fail_ids=[], new_fail_ids=[], hit=[],
                    missed=list(d.expected), collateral=[], detected=False, note=d.note,
                    error=f"注入失败: {type(exc).__name__}: {_safe_text(exc)}",
                )
            )
            continue
        results.append(evaluate_variant(dst, d, base))

    real = [r for r in results if r.layer != "control"]
    control = next((r for r in results if r.layer == "control"), None)

    summary = {
        "baseline_fail_ids": sorted(base),
        "variants": len(results),
        "injected": len(real),
        "detected": sum(1 for r in real if r.detected),
        "detection_rate": round(sum(1 for r in real if r.detected) / len(real), 4) if real else 0.0,
        "expected_hit": sum(1 for r in real if r.hit),
        "missed": [r.defect_id for r in real if r.missed],
        "undetected": [r.defect_id for r in real if not r.detected],
        "false_alarm_in_control": sorted(control.new_fail_ids) if control else None,
    }
    return {
        "summary": summary,
        "case": os.path.basename(os.path.normpath(src_case)),
        "results": [r.to_dict() for r in results],
    }


def render_report(study: dict) -> str:
    if not isinstance(study, dict):
        raise ValueError("注入研究报告数据必须是 dict")
    s_raw = study.get("summary")
    s = s_raw if isinstance(s_raw, dict) else {}
    raw_res = study.get("results")
    results = [r for r in (raw_res if isinstance(raw_res, list) else []) if isinstance(r, dict)]
    control = next((r for r in results if r.get("layer") == "control"), None)
    control_id = _safe_text(control.get("defect_id")) if control else "对照组"

    def _join_ids(v: object, default: str = "无") -> str:
        if not isinstance(v, (list, tuple)):
            return default
        return ", ".join(_safe_text(x) for x in v) or default

    try:
        rate_txt = f"{float(s.get('detection_rate', 0.0)) * 100:.1f}%"  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        rate_txt = "0.0%"

    case = _safe_text(study.get("case") or "未知案例")
    lines: list[str] = []
    lines.append(f"# 缺陷注入对照实验报告（{case}）")
    lines.append("")
    lines.append(f"> 注入方式：复制 {case} 工程文件后，用脚本精确改写导出文件与 PCB 文件，**未操作 EDA 客户端**。")
    lines.append("> 原始案例目录只读，未被修改。")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 基线 FAIL（案例自带的真实缺陷） | {_md_cell(_join_ids(s.get('baseline_fail_ids')))} |")
    lines.append(f"| 注入缺陷数 | {_md_cell(s.get('injected', 0))} |")
    lines.append(f"| 检出数 | {_md_cell(s.get('detected', 0))} |")
    lines.append(f"| 检出率 | {rate_txt} |")
    lines.append(f"| 预期断言命中 | {_md_cell(s.get('expected_hit', 0))} |")
    lines.append(f"| 有预期断言但未命中 | {_md_cell(_join_ids(s.get('missed')))} |")
    lines.append(f"| **完全未检出的缺陷** | {_md_cell(_join_ids(s.get('undetected')))} |")
    fa = s.get("false_alarm_in_control")
    if fa is None:
        lines.append("| 对照组误报 | 未运行对照组 |")
    else:
        lines.append(f"| 对照组（{_md_cell(control_id)}，不注入）新 FAIL | {_md_cell(_join_ids(fa, '无（零误报）'))} |")
    lines.append("")

    # 未检出的缺陷逐条说明原因，不笼统归为「引擎漏检」
    undetected = [r for r in results if r.get("layer") != "control" and not r.get("detected")]
    if undetected:
        lines.append("> **「未检出」不等于「引擎漏检」**，需逐条区分原因：")
        lines.append(">")
        for r in undetected:
            why = r.get("note") or "原因未记录——需人工判定，不得默认归为断言集盲区"
            lines.append(f"> - **{_safe_text(r.get('defect_id'))}**（{_safe_text(r.get('name'))}）：{_safe_text(why)}")
        lines.append(">")
        lines.append("> 如实保留盲区，不补没有意图依据的断言来抬高检出率。")
        lines.append("")

    lines.append("## 逐项结果")
    lines.append("")
    lines.append("| 编号 | 缺陷 | 层 | 预期断言 | 命中 | 漏检 | 附带检出 | 判定 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in results:
        verdict = "—"
        if r.get("layer") == "control":
            verdict = "对照组" + ("零误报" if not r.get("new_fail_ids") else "**有误报**")
        elif r.get("error"):
            verdict = f"**执行失败**: {_safe_text(r.get('error'))}"
        elif not r.get("expected"):
            verdict = "检出（无预期断言）" if r.get("detected") else "**盲区：未检出**"
        elif r.get("hit"):
            verdict = "命中"
        else:
            verdict = "**漏检**"
        lines.append(
            f"| {_md_cell(r.get('defect_id'))} | {_md_cell(r.get('name'))} | {_md_cell(r.get('layer'))} | "
            f"{_md_cell(_join_ids(r.get('expected'), '—'))} | "
            f"{_md_cell(_join_ids(r.get('hit'), '—'))} | "
            f"{_md_cell(_join_ids(r.get('missed'), '—'))} | "
            f"{_md_cell(_join_ids(r.get('collateral'), '—'))} | "
            f"{_md_cell(verdict)} |"
        )
    lines.append("")
    lines.append("## 缺陷说明")
    lines.append("")
    for r in results:
        lines.append(
            f"- **{_safe_text(r.get('defect_id'))}** {_safe_text(r.get('name'))}（{_safe_text(r.get('layer'))}）："
            f"{_safe_text(r.get('description'))}"
        )
        if r.get("note"):
            lines.append(f"  - 备注：{_safe_text(r['note'])}")
        if isinstance(r.get("collateral"), (list, tuple)) and r.get("collateral"):
            lines.append(
                f"  - 附带检出 {_join_ids(r['collateral'])}：不在预期内，"
                "可能是该缺陷的真实连带影响，也可能是误报，需人工判定"
            )
    lines.append("")
    return "\n".join(lines)
