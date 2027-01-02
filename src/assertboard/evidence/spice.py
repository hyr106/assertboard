"""SPICE 工作点离线快照的解析与校验（不运行仿真器）。

为什么只做「离线快照」而不是在引擎里跑 ngspice
----------------------------------------------
AssertBoard 的定位是零依赖、离线、可复核的验收层：同一份证据必须能复现同一判定。
仿真器是否安装、版本与模型库差异都会让判定漂移，因此引擎不直接调用 ngspice，
而是读取**已导出的工作点结果**并核对设计窗口：

1. JSON 快照（推荐，随案例归档）::

       {
         "schema": 1,
         "simulator": "ngspice-42",
         "netlist": "spice/rc-filter.cir",
         "captured_at": "2026-12-26T20:00:00+08:00",
         "nodes": {"vout": 3.312, "vin": 5.0},
         "currents": {"v1": -0.003312}
       }

2. ngspice 批处理输出文本（`ngspice -b ...` 的 `Node  Voltage` /
   `Source  Current` 表格），可由 `assertboard spice <file>` 解析后导出 JSON。

纪律：节点/支路电压电流必须是有限数；缺失、畸形或非有限值一律视为快照无效，
由求值器返回 UNVERIFIABLE，不得当作通过。
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from ._snapshot_json import require_file_path, supported_schema, unique_fields


class SpiceError(ValueError):
    """SPICE 工作点快照不可读或格式无效（由求值器转成 UNVERIFIABLE）。"""


_NODE_HEADER_RE = re.compile(r"^\s*Node\s+Voltage\s*$", re.I)
_SOURCE_HEADER_RE = re.compile(r"^\s*Source\s+Current\s*$", re.I)
_DASH_RE = re.compile(r"^[\s\-]+$")
_SIM_RE = re.compile(r"^\*\*\s*(ngspice-[0-9A-Za-z_.+-]+)", re.I | re.M)
# ngspice 对数字开头的网络名（如 3V3）会输出 V(3v3)，普通网络名输出裸名（如 vin）
_SIGNAL_PREFIX = r"^\s*([Vv]\([^()\s]+\)|[A-Za-z0-9_][\w.:\-\[\]#/$]*)\s+"
_NODE_LINE_RE = re.compile(
    _SIGNAL_PREFIX + r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*$"
)
_NONFINITE_LINE_RE = re.compile(
    _SIGNAL_PREFIX + r"([-+]?(?:nan|inf|infinity))\s*$",
    re.I,
)
_MEASUREMENT_PREFIX_RE = re.compile(_SIGNAL_PREFIX + r"(?:[-+]?(?:\d|\.\d)|\*{3,})")
_V_WRAP_RE = re.compile(r"^[Vv]\(([^()\s]+)\)$")


def _norm_node_name(name: str) -> str:
    """把 ngspice 的 V(3v3) 节点写法归一为裸网络名 3v3。"""
    m = _V_WRAP_RE.match(str(name or "").strip())
    return m.group(1) if m else str(name or "").strip()


def signal_display_name(kind: str, name: str) -> str:
    """去掉一次仿真器的信号标记，保留电源编号和原始大小写。"""
    key = name.strip()
    if kind == "current":
        return key[:-7].rstrip() if key.lower().endswith("#branch") else key
    return _norm_node_name(key)


def _signal_key(kind: str, name: str) -> str:
    """Use the same exact signal identity for duplicate checks and lookup."""
    return signal_display_name(kind, name).lower()


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_map(name: str, value: Any) -> dict:
    if not isinstance(value, dict):
        raise SpiceError(f"{name} 必须是对象（名称 → 数值），实际为 {type(value).__name__}")
    out: dict = {}
    seen_norm: dict[str, str] = {}
    for key, num in value.items():
        if not isinstance(key, str) or not key.strip():
            raise SpiceError(f"{name} 的名称键必须是非空字符串")
        if not _finite_number(num):
            raise SpiceError(f"{name}[{key}] 必须是有限数值（V 或 A），实际为 {num!r}")
        stripped = key.strip()
        norm = _signal_key("node" if name == "nodes" else "current", stripped)
        if not norm:
            raise SpiceError(f"{name} 的信号名称不能为空: {key!r}")
        if norm in seen_norm:
            raise SpiceError(
                f"{name} 存在归一后重复的键: {seen_norm[norm]!r} 与 {stripped!r}"
            )
        seen_norm[norm] = stripped
        out[stripped] = float(num)
    return out


def validate_operating_point(data: Any) -> dict:
    """校验工作点 JSON 快照；合法返回归一化副本，非法抛 SpiceError。"""
    if not isinstance(data, dict):
        raise SpiceError(f"工作点快照顶层必须是 JSON 对象，实际为 {type(data).__name__}")
    if not supported_schema(data.get("schema")):
        raise SpiceError(f"不支持的快照 schema={data.get('schema')!r}（仅支持 1）")
    for key in ("simulator", "netlist", "captured_at", "source"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise SpiceError(f"快照字段 {key} 必须是字符串")
    nodes = _validate_map("nodes", data.get("nodes", {}))
    currents = _validate_map("currents", data.get("currents", {}))
    if not nodes and not currents:
        raise SpiceError("nodes 和 currents 不能同时为空，工作点结果不能为空")
    return {
        "schema": 1,
        "simulator": data.get("simulator") or "",
        "netlist": data.get("netlist") or "",
        "captured_at": data.get("captured_at") or "",
        "nodes": nodes,
        "currents": currents,
    }


def _parse_measurement(token: str) -> float:
    """区分原始零值和转换为浮点数时下溢的非零值。"""
    value = float(token)
    if value == 0 and re.search(r"[1-9]", token.lower().partition("e")[0]):
        raise SpiceError(f"工作点非零数值下溢为零: {token[:80]}")
    return value


def parse_ngspice_text(text: str) -> dict:
    """解析 ngspice 批处理输出的 `Node Voltage` / `Source Current` 表格为快照结构。

    只要文本里找不到任何一张表就抛 SpiceError —— 不把「没解析到」伪装成空结果。
    """
    if not isinstance(text, str):
        raise SpiceError(f"SPICE 输出必须是文本，实际为 {type(text).__name__}")
    nodes: dict[str, float] = {}
    currents: dict[str, float] = {}
    mode = ""
    mode_rows = 0
    tables: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        node_header = _NODE_HEADER_RE.match(line)
        if node_header or _SOURCE_HEADER_RE.match(line):
            mode = "node" if node_header else "current"
            if mode in tables:
                raise SpiceError(f"工作点表重复: {line.strip()}，请分别导出每个工作点")
            tables.add(mode)
            mode_rows = 0
            continue
        if not line.strip():
            # 表头与分隔线之间/之后可能有一个空行，故仅在已读到数据行后遇空行才结束表；
            # 防止把表后的 Resistor models / Vsource 参数表误吞进 currents。
            if mode_rows > 0:
                mode = ""
            continue
        if not mode or _DASH_RE.match(line):
            continue
        if _NONFINITE_LINE_RE.match(line):
            raise SpiceError(f"非有限数值: {line.strip()}")
        m = _NODE_LINE_RE.match(line)
        if not m:
            # 损坏的测量行不能截断表格，否则后面的冲突读数会被静默忽略。
            if _MEASUREMENT_PREFIX_RE.match(line):
                raise SpiceError(f"工作点测量行格式无效: {line.strip()[:160]}")
            # 空表后也可能直接接缩进的模型标题，不能再把后面的参数当成测量值。
            mode = ""
            continue
        name, num_text = m.group(1), m.group(2)
        try:
            value = _parse_measurement(num_text)
        except SpiceError as exc:
            raise SpiceError(f"工作点信号 {name}: {exc}") from None
        except (ValueError, OverflowError):
            raise SpiceError(f"无法解析数值: {line.strip()}") from None
        if not math.isfinite(value):
            raise SpiceError(f"非有限数值: {line.strip()}")
        target = nodes if mode == "node" else currents
        key = _norm_node_name(name) if mode == "node" else name
        if key in target:
            raise SpiceError(f"工作点表 {mode} 中信号重复: {name!r}")
        target[key] = value
        mode_rows += 1
    if not tables or (not nodes and not currents):
        raise SpiceError(
            "文本里没有可解析的 ngspice 工作点表（需要 'Node  Voltage' 或 'Source  Current' 表头）"
        )
    sim_m = _SIM_RE.search(text)
    simulator = sim_m.group(1) if sim_m else ""
    return validate_operating_point(
        {"schema": 1, "source": "ngspice-text", "simulator": simulator, "nodes": nodes, "currents": currents}
    )


def load_operating_point(path: str, *, include_source: bool = False) -> dict:
    """读取 SPICE 工作点快照：按内容自动区分 JSON 与 ngspice 文本输出。"""
    path_str = require_file_path(path, SpiceError, "快照文件")
    try:
        with open(path_str, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise SpiceError(f"快照文件不存在: {path_str}") from None
    except OSError as exc:
        raise SpiceError(f"快照文件不可读: {path_str}: {exc}") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SpiceError(f"快照文件不是 UTF-8 文本: {path_str}: {exc}") from None
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            data = json.loads(text, object_pairs_hook=unique_fields, parse_float=_parse_measurement)
        except SpiceError:
            raise
        except (ValueError, RecursionError) as exc:
            raise SpiceError(f"快照不是合法 JSON: {path_str}: {exc}") from None
        result = validate_operating_point(data)
        if include_source and data.get("source"):
            result["source"] = data["source"]
        return result
    if path_str.lower().endswith(".json"):
        raise SpiceError(f"文件扩展名为 .json 但内容不是 JSON 对象: {path_str}")
    return parse_ngspice_text(text)


def lookup_signal(result: dict, kind: str, name: str) -> float | None:
    """在工作点结果里按名称查节点电压或支路电流（大小写不敏感）。"""
    key = "nodes" if kind == "node" else "currents"
    mapping = result.get(key) if isinstance(result, dict) else None
    if not isinstance(mapping, dict):
        return None
    if kind not in ("node", "current"):
        return None
    want = _signal_key(kind, str(name or ""))
    if not want:
        return None
    for nm, value in mapping.items():
        if not isinstance(nm, str):
            continue
        if _signal_key(kind, nm) == want:
            return float(value) if _finite_number(value) else None
    return None
