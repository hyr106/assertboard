"""生产文件取证：BOM、贴片坐标、Gerber。

已实测的格式特征（breath-led 案例）：
- BOM / 坐标文件是 xlsx，用 xlsx_reader 解析
- Gerber 是 zip，含 15 个条目（GTL/GBL/GTO/GBO/GTS/GBS/GTP/GKO/GDL/GDD + 3 DRL + 飞针 json + 下单必读）
- 网表文件魔数 7b0a2020（JSON），xlsx/zip 魔数 504b0304

注意（练习踩坑）：BOM / 坐标导出为 csv 时是 UTF-16LE，直接用 xlsx 最省事。
"""

from __future__ import annotations

import os
import zipfile
import zlib
from dataclasses import dataclass, field

from .xlsx_reader import read_xlsx_dicts

# 文件魔数，用于校验导出文件确实是预期格式
MAGIC_ZIP = b"PK\x03\x04"
MAGIC_JSON = b"{"


@dataclass
class BomRow:
    """BOM 单行。字段名以嘉立创导出表头为准。"""

    designator: str
    value: str
    footprint: str
    supplier_part: str
    manufacturer_part: str
    quantity: str
    raw: dict[str, str] = field(default_factory=dict)


@dataclass
class CplRow:
    """贴片坐标单行。"""

    designator: str
    footprint: str
    mid_x: str
    mid_y: str
    pad_x: str
    pad_y: str
    layer: str
    rotation: str
    raw: dict[str, str] = field(default_factory=dict)


def _pick(row: dict[str, str], *names: str) -> str:
    """按候选表头名取值，兼容不同版本导出字段命名；非 str/None/代理字符安全归一。"""
    if not isinstance(row, dict):
        return ""
    for n in names:
        if n in row:
            v = row[n]
            if v is None:
                return ""
            if isinstance(v, str):
                try:
                    v.encode("utf-8")
                    return v
                except UnicodeEncodeError:
                    return v.encode("utf-8", errors="replace").decode("utf-8")
            try:
                s = str(v)
            except Exception:
                s = f"<{type(v).__name__}>"
            return s.encode("utf-8", errors="replace").decode("utf-8")
    return ""


def load_bom(path: str) -> list[BomRow]:
    """加载 BOM。"""
    out: list[BomRow] = []
    for row in read_xlsx_dicts(path):
        out.append(
            BomRow(
                designator=_pick(row, "Designator", "位号", "Comment"),
                value=_pick(row, "Value", "值", "Comment"),
                footprint=_pick(row, "Footprint", "封装"),
                supplier_part=_pick(row, "Supplier Part", "LCSC Part", "立创编号"),
                manufacturer_part=_pick(row, "Manufacturer Part", "MPN"),
                quantity=_pick(row, "Quantity", "数量"),
                raw=row,
            )
        )
    return out


def load_cpl(path: str) -> list[CplRow]:
    """加载贴片坐标文件。"""
    out: list[CplRow] = []
    for row in read_xlsx_dicts(path):
        out.append(
            CplRow(
                designator=_pick(row, "Designator", "位号"),
                footprint=_pick(row, "Footprint", "封装"),
                mid_x=_pick(row, "Mid X"),
                mid_y=_pick(row, "Mid Y"),
                pad_x=_pick(row, "Pad X"),
                pad_y=_pick(row, "Pad Y"),
                layer=_pick(row, "Layer", "层"),
                rotation=_pick(row, "Rotation", "旋转"),
                raw=row,
            )
        )
    return out


@dataclass
class GerberInfo:
    """Gerber 压缩包取证结果。"""

    path: str
    size_bytes: int
    magic_ok: bool
    entries: list[str]
    entry_sizes: dict[str, int] = field(default_factory=dict)

    @property
    def entry_count(self) -> int:
        return len(self.entries)

    def has_layer(self, ext: str) -> bool:
        """检查是否含指定后缀的层文件（大小写不敏感）。"""
        if not isinstance(ext, str):
            return False
        ext_norm = ext.strip().lower()
        if not ext_norm:
            return False
        return any(isinstance(e, str) and e.lower().endswith(ext_norm) for e in self.entries)


def _coerce_path(path: str, label: str) -> str:
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"{label}路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}路径对象无效: {exc}") from exc
    if not isinstance(path_s, str) or not path_s.strip():
        raise ValueError(f"{label}路径必须是非空文本路径，实际为 {type(path_s).__name__}")
    if "\x00" in path_s:
        raise ValueError(f"{label}路径不能包含空字节")
    return path_s


def inspect_gerber(path: str) -> GerberInfo:
    """检查 Gerber zip：大小、魔数、条目清单与各条目字节数（不读取内容）。"""
    path_s = _coerce_path(path, "Gerber ")
    size = os.path.getsize(path_s)
    with open(path_s, "rb") as f:
        magic = f.read(4)
    magic_ok = magic == MAGIC_ZIP

    entries: list[str] = []
    entry_sizes: dict[str, int] = {}
    if magic_ok:
        try:
            with zipfile.ZipFile(path_s) as zf:
                infos = sorted(
                    (i for i in zf.infolist() if not i.is_dir()),
                    key=lambda i: i.filename,
                )
                seen_names: set[str] = set()
                dup_or_invalid = False
                for i in infos:
                    if (
                        i.file_size < 0
                        or (i.flag_bits & 0x1)
                        or "\x00" in i.filename
                        or i.filename in seen_names
                    ):
                        dup_or_invalid = True
                        break
                    seen_names.add(i.filename)
                if dup_or_invalid:
                    magic_ok = False
                    entries = []
                    entry_sizes = {}
                else:
                    entries = [i.filename for i in infos]
                    entry_sizes = {i.filename: int(i.file_size) for i in infos}
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            OSError,
            EOFError,
            RuntimeError,
            NotImplementedError,
            zlib.error,
            ValueError,
        ):
            magic_ok = False

    return GerberInfo(
        path=path_s,
        size_bytes=size,
        magic_ok=magic_ok,
        entries=entries,
        entry_sizes=entry_sizes,
    )


def check_file_magic(path: str) -> tuple[bool, str]:
    """校验文件魔数。返回 (是否通过, 实际魔数十六进制)。"""
    path_s = _coerce_path(path, "文件")
    with open(path_s, "rb") as f:
        magic = f.read(4)
    return magic == MAGIC_ZIP, magic.hex()
