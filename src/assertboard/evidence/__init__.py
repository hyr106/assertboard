"""取证层：从工程导出文件中读回真实数据。

AssertBoard 的核心原则是「不信任生成过程，只信任工程文件」。
本包提供对导出文件的零依赖解析（仅用 Python 标准库）。

模块：
- netlist    JLCEDA 网表解析（器件属性 + 引脚网络）
- xlsx_reader 零依赖 xlsx 读取（zip + XML）
- production BOM / 贴片坐标 / Gerber 取证
"""

from .connectivity import NetConnectivity, analyze_board, analyze_net
from .netlist import Component, Netlist, Pin, load_netlist, parse_netlist
from .pcb import PcbBoard, PcbComponent, PcbPad, PcbTrack, PcbVia, load_pcb
from .production import (
    BomRow,
    CplRow,
    GerberInfo,
    check_file_magic,
    inspect_gerber,
    load_bom,
    load_cpl,
)
from .xlsx_reader import read_xlsx_dicts, read_xlsx_rows

__all__ = [
    "Component",
    "Netlist",
    "Pin",
    "load_netlist",
    "parse_netlist",
    "BomRow",
    "CplRow",
    "GerberInfo",
    "check_file_magic",
    "inspect_gerber",
    "load_bom",
    "load_cpl",
    "read_xlsx_dicts",
    "read_xlsx_rows",
    "PcbBoard",
    "PcbComponent",
    "PcbPad",
    "PcbTrack",
    "PcbVia",
    "load_pcb",
    "NetConnectivity",
    "analyze_net",
    "analyze_board",
]
