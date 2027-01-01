"""网表拓扑取证：把网表还原成「网络—器件」图，支持受限通路搜索。

为什么需要这一层
----------------
`net_exists` 的成员数、`net_connectivity` 的引脚归属，都只能描述「某个网络里有什么」，
无法回答「两个引脚之间是否存在仅经由某类器件的通路」。

典型场景：555 无稳态拓扑要求 pin7(DC) 与 pin6(TH) 之间**必须经定时电阻相连**，
且**不可直接短接**。成员数只是代理指标——多接一个测试点就能凑够数量，
而通路搜索直接判定拓扑是否成立。

建模约定（必须如实声明）
------------------------
- 只有**二端器件**（恰好 2 个非悬空引脚、且分属 2 个不同网络）可作为通路上的边。
  IC / 连接器等多引脚器件**不可穿越**：网表不描述其内部导通关系，
  把它们当边会凭空造出并不存在的通路（例如经 U1 内部把 TH 和 DC 连起来）。
- 两个非悬空引脚同属一个网络的器件记为 `shorted`，不构成边（它没有跨接任何两个网络）。
- 器件类别按位号字母前缀判定（R/C/L/D/U/J…）；`via` 中也可写完整位号做精确匹配。

局限
----
- 器件内部结构未知：本模块只判断「经由哪些二端器件可达」，不判断阻值是否合理。
- 悬空引脚不参与建图；需要悬空信息的断言应使用 `pin_floating`。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .netlist import Netlist


def _safe_text(value: object) -> str:
    """安全转字符串并剔除孤立代理字符；None 归一为空串。"""
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _token_list(value: object) -> list[object]:
    """via / exclude_nets 参数容错：字符串视为单个条目，非可迭代对象安全降级为空列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return []


def _hops(value: object, name: str) -> int:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{name} 必须是整数，实际为 {_safe_text(value)!r}")
    if isinstance(value, int):
        return value
    if not isinstance(value, str):
        raise ValueError(f"{name} 必须是整数，实际为 {_safe_text(value)!r}")
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} 必须是整数，实际为 {_safe_text(value)!r}") from exc

_PREFIX_RE = re.compile(r"^([A-Za-z]+)")

# 通路搜索的探索上限。超过即返回 truncated=True，由调用方给出 UNVERIFIABLE，
# 而不是把「没搜完」当成「不存在通路」。
DEFAULT_BUDGET = 20000


def designator_prefix(designator: str) -> str:
    """取位号的字母前缀作为器件类别，如 R5 -> R，TP1 -> TP；非字符串安全返回空串。"""
    m = _PREFIX_RE.match(_safe_text(designator).strip())
    return m.group(1).upper() if m else ""


@dataclass(frozen=True)
class TopoEdge:
    """一条可穿越的边：一个跨接两个网络的二端器件。"""

    designator: str
    prefix: str
    net_a: str
    net_b: str
    pin_a: str
    pin_b: str

    def other(self, net: str) -> str:
        return self.net_b if net == self.net_a else self.net_a

    def describe(self) -> str:
        return f"{self.designator}({self.net_a}↔{self.net_b})"


@dataclass
class Topology:
    """网表的拓扑视图。"""

    edges: list[TopoEdge] = field(default_factory=list)
    #: 不可穿越的器件 -> 原因（多引脚 / 只接了一个网络）
    untraversable: dict[str, str] = field(default_factory=dict)
    #: 两个引脚同属一个网络的器件（被短接，不构成边）
    shorted: list[str] = field(default_factory=list)
    #: 跨接 >2 个网络的器件 -> 其网络列表（多引脚器件，内部导通关系未知）
    multinet: dict[str, list[str]] = field(default_factory=dict)

    def edges_of(self, net: str) -> list[TopoEdge]:
        target = _safe_text(net)
        return [e for e in self.edges if e.net_a == target or e.net_b == target]

    def components_on(self, net: str, nl: Netlist) -> list[tuple[str, str]]:
        """网络上的器件及其类别，用于诊断「为什么这条路走不通」。"""
        out: list[tuple[str, str]] = []
        try:
            members = nl.net_members().get(_safe_text(net), [])
        except (AttributeError, TypeError, ValueError):
            members = []
        for item in members or []:
            if not isinstance(item, (tuple, list)) or len(item) < 2:
                continue
            des = _safe_text(item[0])
            out.append((des, designator_prefix(des)))
        return sorted(set(out))


def build_topology(nl: Netlist) -> Topology:
    """由网表构造拓扑图。

    严格按文档约定只把「恰好 2 个非悬空引脚且分属 2 个不同网络」的器件作为可穿越边；
    多引脚器件即使只跨 2 个网络也不当作二端边（防选出同一网络两引脚造成 A↔A 自环假边，
    同时避免把多引脚器件漏掉导致 topology_isolated 假 PASS）。
    """
    topo = Topology()
    comps = getattr(nl, "components", None)
    if not isinstance(comps, dict):
        raise ValueError("网表证据缺少合法的 components 字典，无法构建拓扑")

    for comp in comps.values():
        des = _safe_text(getattr(comp, "designator", ""))
        raw_pins = getattr(comp, "pins", None)
        pin_vals = list(raw_pins.values()) if isinstance(raw_pins, dict) else []
        connected: list[tuple[str, str]] = []
        for p in pin_vals:
            net = _safe_text(getattr(p, "net", ""))
            if not net.strip():
                continue  # 与 Pin.is_floating 口径一致：net 为空串即悬空
            connected.append((_safe_text(getattr(p, "number", "")), net))
        nets = {net for _, net in connected}

        if len(connected) < 2:
            topo.untraversable[des] = (
                f"只有 {len(connected)} 个引脚接入网络，无法作为通路元件"
            )
            continue
        if len(nets) == 1:
            topo.shorted.append(des)
            continue
        if len(nets) > 2:
            topo.untraversable[des] = (
                f"跨接 {len(nets)} 个网络（{', '.join(sorted(nets))}），"
                "多引脚器件内部导通关系未知，不可穿越"
            )
            topo.multinet[des] = sorted(nets)
            continue
        if len(connected) > 2:
            topo.untraversable[des] = (
                f"有 {len(connected)} 个非悬空引脚跨接 {len(nets)} 个网络，"
                "非二端器件，内部导通关系未知，不可穿越"
            )
            topo.multinet.setdefault(des, sorted(nets))
            continue

        pin_a, pin_b = connected[0], connected[1]
        topo.edges.append(
            TopoEdge(
                designator=des,
                prefix=designator_prefix(des),
                net_a=pin_a[1],
                net_b=pin_b[1],
                pin_a=pin_a[0],
                pin_b=pin_b[0],
            )
        )

    topo.edges.sort(key=lambda e: (e.designator, e.net_a, e.net_b))
    topo.shorted.sort()
    return topo


def matches_via(designator: str, via: list[str]) -> bool:
    """`via` 中的条目可写完整位号（R2）或类别前缀（R）。"""
    d = _safe_text(designator).strip().upper()
    p = designator_prefix(designator)
    for v in _token_list(via):
        token = _safe_text(v).strip().upper()
        if not token:
            continue
        if token == d or token == p:
            return True
    return False


@dataclass
class PathSearch:
    """通路搜索结果。"""

    path: list[TopoEdge] | None = None
    explored: int = 0
    truncated: bool = False

    @property
    def found(self) -> bool:
        return self.path is not None

    def describe(self) -> str:
        if self.path is None:
            return "未找到通路"
        return " → ".join(e.describe() for e in self.path)


def _allowed_edges(topo: Topology, via: list[str]) -> dict[str, list[TopoEdge]]:
    adj: dict[str, list[TopoEdge]] = {}
    tokens = _token_list(via)
    edges = topo.edges if isinstance(getattr(topo, "edges", None), list) else []
    for e in edges:
        if tokens and not matches_via(e.designator, tokens):
            continue
        adj.setdefault(e.net_a, []).append(e)
        adj.setdefault(e.net_b, []).append(e)
    return adj


def find_path(
    topo: Topology,
    from_net: str,
    to_net: str,
    via: list[str],
    min_hops: int = 1,
    max_hops: int = 8,
    exclude_nets: list[str] | None = None,
    budget: int = DEFAULT_BUDGET,
) -> PathSearch:
    """搜索从 from_net 到 to_net、仅经由 `via` 类别器件的简单通路。

    采用迭代加深：按跳数从小到大搜索，返回**跳数最少且 >= min_hops** 的通路。
    只走简单通路（不重复经过同一网络），避免把环路当成通路。

    exclude_nets 中的网络不可作为中间节点经过（用于排除电源/地这类
    「什么都能连上」的枢纽网络，否则会得到看似连通实则无意义的结论）。
    """
    if isinstance(budget, bool) or not isinstance(budget, (int, float)):
        raise ValueError(f"budget 必须是有限正数，实际为 {_safe_text(budget)!r}")
    try:
        budget_finite = math.isfinite(budget)
    except OverflowError:
        budget_finite = False
    if not budget_finite or budget <= 0:
        raise ValueError(f"budget 必须是有限正数，实际为 {_safe_text(budget)!r}")
    min_hops_i = _hops(min_hops, "min_hops")
    max_hops_i = _hops(max_hops, "max_hops")
    from_net = _safe_text(from_net)
    to_net = _safe_text(to_net)
    adj = _allowed_edges(topo, via)
    excl = {_safe_text(n).strip().upper() for n in _token_list(exclude_nets) if _safe_text(n).strip()}
    result = PathSearch()
    counter = {"n": 0}

    def dfs(net: str, depth_left: int, visited: set[str], path: list[TopoEdge]) -> list[TopoEdge] | None:
        counter["n"] += 1
        if counter["n"] > budget:
            result.truncated = True
            return None
        if depth_left == 0:
            return list(path) if net == to_net else None
        for e in adj.get(net, []):
            nxt = e.other(net)
            if nxt in visited or nxt.upper() in excl:
                continue
            visited.add(nxt)
            path.append(e)
            hit = dfs(nxt, depth_left - 1, visited, path)
            if hit is not None:
                return hit
            path.pop()
            visited.discard(nxt)
            if result.truncated:
                return None
        return None

    start = max(1, min_hops_i)
    for depth in range(start, max_hops_i + 1):
        found = dfs(from_net, depth, {from_net}, [])
        if result.truncated:
            result.explored = counter["n"]
            return result
        if found is not None:
            result.path = found
            result.explored = counter["n"]
            return result

    result.explored = counter["n"]
    return result


def reachable(
    topo: Topology,
    from_net: str,
    via: list[str],
    max_hops: int = 8,
    exclude_nets: list[str] | None = None,
) -> set[str]:
    """从 from_net 出发、仅经由 `via` 类别器件可达的网络集合（诊断用）。"""
    max_hops_i = _hops(max_hops, "max_hops")
    from_net = _safe_text(from_net)
    adj = _allowed_edges(topo, via)
    excl = {_safe_text(n).strip().upper() for n in _token_list(exclude_nets) if _safe_text(n).strip()}
    seen = {from_net}
    frontier = [from_net]
    for _ in range(max(0, max_hops_i)):
        nxt_frontier: list[str] = []
        for net in frontier:
            for e in adj.get(net, []):
                nxt = e.other(net)
                if nxt in seen or nxt.upper() in excl:
                    continue
                seen.add(nxt)
                nxt_frontier.append(nxt)
        if not nxt_frontier:
            break
        frontier = nxt_frontier
    return seen


def via_blocked_by_multinet(topo: Topology, via: list[str]) -> str | None:
    """via 匹配的器件是否**全部**因「跨接多个网络」而不可穿越。

    命中时返回说明文本，调用方应判 UNVERIFIABLE 而不是 FAIL：
    此时「未找到通路」只说明本引擎不把多引脚器件当作可穿越的边，
    **并不说明板上不存在这条通路**——判 FAIL 会把引擎的建模边界误报成板子缺陷。

    两条不得降级的边界：
    - via 中只要还有可穿越的边（哪怕最终走不通），返回 None——否则会掩盖真实缺陷；
    - via 完全匹配不到任何器件时返回 None——板上根本没有这类器件是真实缺陷，必须 FAIL。
    """
    tokens = _token_list(via)
    if not tokens:
        return None
    multinet = getattr(topo, "multinet", None)
    edges = getattr(topo, "edges", None)
    if not isinstance(multinet, dict) or not isinstance(edges, list):
        return None
    blocked = {
        _safe_text(d): nets
        for d, nets in multinet.items()
        if matches_via(_safe_text(d), tokens)
    }
    if not blocked:
        return None
    if any(matches_via(getattr(e, "designator", ""), tokens) for e in edges):
        return None
    parts = []
    for d, nets in sorted(blocked.items()):
        net_list = sorted({_safe_text(x) for x in nets}) if isinstance(nets, (list, tuple, set)) else []
        parts.append(f"{d} 跨接 {len(net_list)} 个网络（{', '.join(net_list)}）")
    return "；".join(parts)
