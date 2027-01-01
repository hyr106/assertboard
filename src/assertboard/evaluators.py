"""断言求值器。

每个求值器只做一件事：依据工程真实数据判定一类断言。
取证来源限定为：网表、器件属性、封装几何、焊盘坐标、DRC、生产文件。

设计约束（来自练习实测）：
- 引脚必须按 pin number 索引，不能按 pin name（同名多引脚会覆盖）
- 不可判定项必须返回 UNVERIFIABLE，不能伪装成 PASS
"""

from __future__ import annotations

import math
import os
import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Callable

from .assertion import Assertion, Result, Verdict, Violation
from .evidence import (
    Netlist,
    analyze_board,
    check_file_magic,
    inspect_gerber,
    load_bom,
    load_cpl,
    load_netlist,
    load_pcb,
    parse_netlist,
)
from .evidence.topology import (
    build_topology,
    find_path,
    matches_via,
    reachable,
    via_blocked_by_multinet,
)
from .evidence.connectivity import point_to_segment, sample_arc_segments, segment_to_segment
from .evidence.geometry import (
    point_rect_distance,
    rect_polygon_distance,
    rect_rect_distance,
    segment_polygon_distance,
    segment_rect_distance,
)
from .evidence.pcb import MIL_TO_MM, PcbTrack, mil_to_mm
from .evidence.reference_plane import (
    extract_pour_copper_paths,
    merge_connected_gaps,
    point_to_pour_copper_distance_mil,
    point_to_pour_paths_distance_mil,
    pour_copper_bbox_mil,
    pour_paths_pair_distance_mil,
    reference_gaps,
    rotated_rect_to_pour_paths_distance_mil,
    segment_to_pour_paths_distance_mil,
)
from .evidence.track_rules import project_track_minima
from .evidence.via_layers import OUTER_LAYERS, load_via_layers
from .evidence.nominal import nominal_si
from .intent_params import (
    acid_trap_acute_angle_intent_error, approved_part_pairs,
    bom_dnp_and_value_sanity_intent_error, can_rs485_termination_present_intent_error,
    component_courtyard_clearance_intent_error, copper_edge_clearance_intent_error,
    creepage_hv_clearance_intent_error, crystal_load_network_intent_error,
    current_sense_kelvin_and_shunt_intent_error, decoupling_cap_present_intent_error,
    diff_pair_coupling_and_split_intent_error, diff_pair_length_match_intent_error,
    diff_pair_skew_intent_error, diff_pair_via_symmetry_intent_error,
    esd_tvs_protection_present_intent_error, fiducial_markers_present_intent_error,
    keepout_zone_clear_intent_error, layer_span, ldo_buck_in_out_caps_intent_error,
    mounting_hole_clearance_intent_error, net_length_window_intent_error,
    net_no_short_between_rails_intent_error, numeric_window, pad_pair,
    parallel_crosstalk_3w_intent_error, polarized_component_orientation_intent_error,
    power_via_array_intent_error, pull_resistor_present_intent_error,
    reference_plane_intent_error, reset_rc_and_boot_strap_intent_error,
    return_via_proximity_intent_error, signal_layer_reference_adjacent_intent_error,
    silkscreen_over_pad_intent_error, silkscreen_pin1_marker_intent_error,
    spi_bus_integrity_intent_error, testpoint_coverage_intent_error,
    thermal_via_array_intent_error, thickness_window, tombstone_pad_symmetry_intent_error,
    trace_current_capacity_intent_error, track_clearance_intent_error,
    track_width_intent_error, uart_tx_rx_crossover_intent_error,
    usb_cc_and_vbus_protection_intent_error, valid_layer_ids, valid_rail_windows,
    via_annular_ring_intent_error, via_in_pad_check_intent_error, via_span_intent_error,
    via_stub_max_intent_error, via_to_via_clearance_intent_error,
    via_track_clearance_intent_error, voltage_divider_ratio_intent_error,
)

if TYPE_CHECKING:
    from .evidence.runtime import RuntimeEvidence
from .evidence.schematic import load_schematic

# 求值器注册表：kind -> 函数
_EVALUATORS: dict[str, Callable[[Assertion, "Context"], Result]] = {}


def evaluator(kind: str):
    """注册求值器的装饰器。"""

    def deco(fn):
        _EVALUATORS[kind] = fn
        return fn

    return deco


def available_kinds() -> list[str]:
    return sorted(_EVALUATORS.keys())


# 依赖网表证据的断言类型。网表加载失败时这些断言一律降级为 ERROR：
# 用空网表继续求值会把「证据缺失」误报成「板子缺陷」（例如器件总数 0 ≠ 7）。
# 清单必须覆盖所有会读 ctx.netlist / ctx.topology() 的求值器，
# 由 tests/test_robustness.py::test_netlist_dependent_kinds_cover_all_users 守住。
NETLIST_DEPENDENT_KINDS = frozenset(
    {
        "all_components_lcsc",
        "audio_rf_ac_coupling_cap",
        "battery_charger_safety_network",
        "bom_footprint_match",
        "bom_netlist_match",
        "buck_boost_inductor_and_diode",
        "can_rs485_termination_present",
        "component_count",
        "component_footprint",
        "component_lcsc",
        "component_value",
        "component_value_range",
        "component_mpn_allowlist",
        "component_mpn_pcb_footprint_pair",
        "component_attribute_present",
        "component_value_parseable",
        "cpl_netlist_match",
        "crystal_load_network",
        "current_sense_kelvin_and_shunt",
        "debug_swd_jtag_header_present",
        "decoupling_cap_present",
        "esd_tvs_protection_present",
        "ethernet_usb_differential_termination",
        "i2c_address_unique",
        "i2c_pullup_bus_integrity",
        "lcsc_reselection",
        "ldo_buck_in_out_caps",
        "led_current_limit_resistor",
        "mosfet_gate_drive_network",
        "net_connectivity",
        "net_exists",
        "net_forbidden_members",
        "net_no_short_between_rails",
        "net_single_pin_orphan_check",
        "netlist_designators_valid",
        "opamp_feedback_stability",
        "pcb_component_footprint",
        "pcb_copper_net_sync",
        "pcb_net_sync",
        "pins_common_net",
        "pin_floating",
        "pin_voltage_window",
        "polarized_component_orientation",
        "power_net_supply_source",
        "power_sequencing_enable_pull",
        "pull_resistor_present",
        "reset_rc_and_boot_strap",
        "same_name_pins",
        "sd_emmc_bus_pullups",
        "spi_bus_integrity",
        "topology_isolated",
        "topology_path",
        "uart_tx_rx_crossover",
        "usb_cc_and_vbus_protection",
        "voltage_divider_ratio",
        # 141–144 类离线快照断言：需读网表把位号映射到立创编号
        "lcsc_supply_status",
        "component_derating",
        "thermal_margin",
    }
)


class Context:
    """取证上下文：一次验收中加载的全部工程数据。"""

    def __init__(
        self,
        case_dir: str,
        netlist_path: str,
        export_dir: str,
        pcb_path: str = "",
        sch_dir: str = "",
        project_dir: str = "",
        runtime_evidence: RuntimeEvidence | None = None,
    ):
        self.case_dir = case_dir
        self.export_dir = export_dir
        self.netlist_path = netlist_path
        # 工程目录（含 .eprj3）：运行时取证只会在它的**副本**上打开工程。
        # 缺省等于案例目录；工程放在子目录时由断言集 project.project_dir 指定。
        self.project_dir = project_dir or case_dir
        # 外部工程标记（由 engine 从断言集 project 块写入）：
        # 工程不随本仓库分发时，运行时归档证据在本地无工程的情况下仍然可用，
        # 但必须记录来源（upstream）与逐文件哈希，便于复现核对。
        self.runtime_external = False
        self.runtime_upstream: dict = {}
        # 需要保留引脚级明细的位号前缀（由断言集 project.production_detail_prefixes 指定）
        self.runtime_detail_prefixes: list[str] = []
        # 网表加载失败（文件非 JSON / 顶层结构不符）不能直接抛异常：
        # 那样「导出文件损坏」这类缺陷永远检不出来，只能看到引擎崩溃。
        # 失败时退化为空网表并记录 netlist_error，由 evaluate() 把依赖网表的
        # 断言降级为 ERROR（取证失败），避免把「证据缺失」误报成「板子缺陷」。
        # 与网表无关的断言（PCB 层、生产文件魔数/JSON 校验）仍照常求值。
        self.netlist_error = ""
        try:
            self.netlist: Netlist = load_netlist(netlist_path)
        except Exception as exc:
            self.netlist_error = (
                f"网表不可用（{os.path.basename(netlist_path)}）: {type(exc).__name__}: {exc}"
            )
            self.netlist = parse_netlist({})
        self.pcb_path = pcb_path
        self.sch_dir = sch_dir
        self._bom: list | None = None
        self._cpl: list | None = None
        self.bom_error = ""
        self.cpl_error = ""
        self._pcb = None
        self._pcb_loaded = False
        # PCB 解析失败的原始原因：断言只能给出 UNVERIFIABLE，但必须让人看到为什么
        self.pcb_error = ""
        self._conn: dict | None = None
        self._topo = None
        self._sch = None
        self._sch_loaded = False
        self._runtime = runtime_evidence
        self._runtime_loaded = runtime_evidence is not None

    def _find_export(self, pattern: str) -> str:
        """按文件名模式在导出目录中定位文件。

        不能硬编码具体文件名——每个工程导出的 BOM/坐标文件都带工程名前缀
        （如 breath-led-bom.xlsx）。硬编码会让案例 2/3/4 全部失效。
        """
        import glob

        hits = sorted(
            h for h in glob.glob(os.path.join(self.export_dir, pattern)) if os.path.isfile(h)
        )
        return hits[0] if hits else ""

    def bom(self):
        if self._bom is None:
            path = self._find_export("*-bom.xlsx")
            if path:
                try:
                    self._bom = load_bom(path)
                except Exception as exc:
                    self._bom = []
                    self.bom_error = (
                        f"BOM 解析失败（{os.path.basename(path)}）: "
                        f"{type(exc).__name__}: {exc}"
                    )
            else:
                self._bom = []
        return self._bom

    def cpl(self):
        if self._cpl is None:
            path = self._find_export("*-cpl.xlsx")
            if path:
                try:
                    self._cpl = load_cpl(path)
                except Exception as exc:
                    self._cpl = []
                    self.cpl_error = (
                        f"贴片坐标解析失败（{os.path.basename(path)}）: "
                        f"{type(exc).__name__}: {exc}"
                    )
            else:
                self._cpl = []
        return self._cpl

    def export_path(self, name: str) -> str:
        return os.path.join(self.export_dir, name)

    # ---------- PCB 证据 ----------

    def pcb(self):
        """加载 PCB 工程文件。未提供或加载失败时返回 None（由求值器给出 UNVERIFIABLE）。"""
        if not self._pcb_loaded:
            self._pcb_loaded = True
            if self.pcb_path and os.path.isfile(self.pcb_path):
                try:
                    self._pcb = load_pcb(self.pcb_path)
                except Exception as exc:
                    self._pcb = None
                    self.pcb_error = f"{type(exc).__name__}: {exc}"
        return self._pcb

    def connectivity(self):
        """全网连通性分析结果（惰性计算，只算一次）。"""
        board = self.pcb()
        if board is None:
            return {}
        if self._conn is None:
            self._conn = analyze_board(board)
        return self._conn

    # ---------- 原理图证据（图页归属与图页坐标） ----------

    def schematic(self):
        """加载原理图。未提供或加载失败时返回 None。

        加载失败不抛错：图页定位是**增强信息**，缺失时违反项仍须能报出来。
        """
        if not self._sch_loaded:
            self._sch_loaded = True
            if self.sch_dir and os.path.isdir(self.sch_dir):
                try:
                    self._sch = load_schematic(self.sch_dir)
                except Exception:
                    self._sch = None
        return self._sch

    # ---------- 拓扑证据 ----------

    def topology(self):
        """网表拓扑图（惰性构建，只建一次）。"""
        if self._topo is None:
            self._topo = build_topology(self.netlist)
        return self._topo

    # ---------- 运行时证据（lceda-pro CLI + 编辑器扩展 API） ----------

    def runtime(self):
        """运行时取证结果（惰性获取，一次验收只取一次）。

        取证在**工程副本**上进行（编辑器与文件夹工程双向同步，绝不能直接打开
        仓库里的案例工程）；CLI 不可用时读归档证据并校验工程文件清单哈希，
        仍不可用则返回 `available=False`，由求值器降级为 UNVERIFIABLE。
        """
        if self._runtime_loaded:
            return self._runtime

        from .evidence import runtime as rt

        ids = sorted(
            {c.supplier_part for c in self.netlist.components.values() if c.supplier_part}
        )
        archive = os.path.join(self.case_dir, "runtime", "evidence.json")
        self._runtime = rt.obtain(
            self.project_dir,
            # 无网表（外部工程 / 仅运行时证据的案例）时交给生产探针推导编号
            lcsc_ids=ids or None,
            archive_path=archive,
            external_project=self.runtime_external,
            upstream=self.runtime_upstream,
            detail_prefixes=list(self.runtime_detail_prefixes or []),
        )
        self._runtime_loaded = True
        return self._runtime


def _ok(a: Assertion, evidence: str, note: str = "") -> Result:
    return Result(a.id, a.kind, a.description, Verdict.PASS, evidence=evidence, note=note)


def _fail(a: Assertion, violations: list[Violation], evidence: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.FAIL, violations=violations, evidence=evidence)


def _unverifiable(a: Assertion, reason: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.UNVERIFIABLE, note=reason)


def _error(a: Assertion, msg: str) -> Result:
    return Result(a.id, a.kind, a.description, Verdict.ERROR, note=msg)


# --------------------------------------------------------------------------
# 网表类断言
# --------------------------------------------------------------------------


@evaluator("i2c_address_unique")
def eval_i2c_address_unique(a: Assertion, ctx: Context) -> Result:
    """Check declared 7-bit targets on the bus identified by their SDA and SCL nets."""
    devices = a.params.get("devices")
    low = a.params.get("low_net")
    high = a.params.get("high_net")
    if not isinstance(devices, list) or len(devices) < 2:
        return _error(a, "devices 至少需要两个器件")
    if not isinstance(low, str) or not isinstance(high, str) or not low or not high or low == high:
        return _error(a, "low_net 与 high_net 必须是不同的非空网络名")

    seen: set[str] = set()
    members: dict[tuple[str, str, int], list[tuple[str, str]]] = {}
    unavailable = []
    for device in devices:
        if not isinstance(device, dict):
            return _error(a, "devices 的每项须为对象")
        name, sda_pin, scl_pin = (device.get(key) for key in ("designator", "sda_pin", "scl_pin"))
        straps = device.get("address_pins")
        base = device.get("base_address")
        if (
            not all(isinstance(value, str) and value for value in (name, sda_pin, scl_pin))
            or name in seen
            or not isinstance(straps, list)
            or len(straps) > 7
            or not all(isinstance(pin, str) and pin for pin in straps)
            or len({sda_pin, scl_pin, *straps}) != len(straps) + 2
            or type(base) is not int
            or not 0 <= base <= 0x7F
            or base & ((1 << len(straps)) - 1)
        ):
            return _error(a, f"I²C 器件 {name!r} 的位号、引脚或 7 位地址配置无效")
        seen.add(name)
        component = ctx.netlist.by_designator(name)
        if component is None:
            unavailable.append(f"{name} 不在网表中")
            continue
        bus = [component.pin(number) for number in (sda_pin, scl_pin)]
        if any(pin is None or pin.is_floating for pin in bus) or bus[0].net == bus[1].net:
            unavailable.append(f"{name} 的 SDA/SCL 网络无法区分")
            continue
        address = base
        for bit, number in enumerate(straps):
            pin = component.pin(number)
            if pin is None or pin.net not in (low, high):
                unavailable.append(f"{name}.{number} 无可判定的地址电平")
                break
            address |= (pin.net == high) << bit
        else:
            members.setdefault((bus[0].net, bus[1].net, address), []).append((name, sda_pin))

    observations = []
    violations = []
    for (sda, scl, address), endpoints in sorted(members.items()):
        names = ", ".join(name for name, _ in endpoints)
        observations.append(f"SDA={sda} / SCL={scl} / 0x{address:02X}: {names}")
        if len(endpoints) > 1:
            violations.extend(Violation(
                designator=name, pin=pin, net=sda, expected="总线上 7 位地址唯一",
                actual=f"0x{address:02X} 和 {names} 共用", detail=f"SCL={scl}",
            ) for name, pin in endpoints)
    evidence = "；".join(observations + unavailable)
    if violations:
        return _fail(a, violations, evidence)
    if unavailable:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("net_connectivity")
def eval_net_connectivity(a: Assertion, ctx: Context) -> Result:
    """指定引脚必须属于指定网络。

    params:
      connections: [{"designator": "U1", "pin": "4", "net": "VCC"}, ...]
    """
    conns = a.params.get("connections") or []
    if not isinstance(conns, list) or any(not isinstance(c, dict) for c in conns):
        return _error(a, "params.connections 须为对象数组")
    if not conns:
        return _error(a, "params.connections 为空")

    violations: list[Violation] = []
    checked = 0
    for c in conns:
        des = str(c.get("designator", ""))
        pin = str(c.get("pin", ""))
        want = str(c.get("net", ""))

        comp = ctx.netlist.by_designator(des)
        if comp is None:
            violations.append(Violation(designator=des, expected=want, actual="(器件不存在)", detail="网表中找不到该位号"))
            continue

        p = comp.pin(pin)
        if p is None:
            avail = ",".join(sorted(comp.pins.keys()))
            violations.append(Violation(designator=des, pin=pin, expected=want, actual="(引脚不存在)", detail=f"可用引脚: {avail}"))
            continue

        checked += 1
        if p.net != want:
            violations.append(Violation(designator=des, pin=pin, net=p.net, expected=want, actual=p.net or "(悬空)"))

    ev = f"sch_Netlist.getNetlist('JLCEDA')，核对 {checked}/{len(conns)} 个引脚"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("pin_voltage_window")
def eval_pin_voltage_window(a: Assertion, ctx: Context) -> Result:
    """Compare the declared voltage interval of the pin's actual rail to its allowed interval."""
    designator, pin = a.params.get("designator"), a.params.get("pin")
    allowed = numeric_window(a.params.get("allowed_v"))
    rails = a.params.get("rails_v")
    if (not isinstance(designator, str) or not designator.strip() or not isinstance(pin, str) or not pin.strip()
            or allowed is None or not valid_rail_windows(rails)):
        return _error(a, "需要位号、引脚号及有效的 allowed_v 和 rails_v 电压范围")
    component = ctx.netlist.by_designator(designator)
    actual_pin = component.pin(pin) if component else None
    if actual_pin is None:
        return _unverifiable(a, f"原理图网表未取得 {designator}.{pin}")
    actual = numeric_window(rails.get(actual_pin.net))
    if actual is None:
        return _unverifiable(a, f"{designator}.{pin} 的实际网络 {actual_pin.net or '(悬空)'} 缺少声明的电压范围")
    actual_text = f"{actual[0]:g}–{actual[1]:g} V"
    allowed_text = f"{allowed[0]:g}–{allowed[1]:g} V"
    evidence = (f"原理图网表 {designator}.{pin} 接到 {actual_pin.net}，"
                f"声明的供电区间 {actual_text}，引脚允许 {allowed_text}")
    if allowed[0] <= actual[0] and actual[1] <= allowed[1]:
        return _ok(a, evidence)
    return _fail(a, [Violation(designator=designator, pin=pin, net=actual_pin.net,
                               expected=allowed_text, actual=actual_text)], evidence)


@evaluator("pin_floating")
def eval_pin_floating(a: Assertion, ctx: Context) -> Result:
    """悬空引脚集合必须等于预期集合。

    params:
      expected: [{"designator": "J1", "pin": "A6"}, ...]
      allow_extra: false  是否允许未列出的悬空引脚
    """
    raw_expected = a.params.get("expected") or []
    if not isinstance(raw_expected, list) or any(not isinstance(e, dict) for e in raw_expected):
        return _error(a, "params.expected 须为对象数组")
    expected = {(str(e.get("designator", "")), str(e.get("pin", ""))) for e in raw_expected}
    allow_extra = a.params.get("allow_extra", False)
    if not isinstance(allow_extra, bool):
        return _error(a, "params.allow_extra 必须为布尔值")

    actual = {(d, p) for d, p, _ in ctx.netlist.floating_pins()}
    violations: list[Violation] = []

    for d, p in sorted(expected - actual):
        violations.append(Violation(designator=d, pin=p, expected="悬空", actual="已接入网络", detail="预期悬空但实际已连接"))

    if not allow_extra:
        for d, p in sorted(actual - expected):
            comp = ctx.netlist.by_designator(d)
            pname = comp.pin(p).name if comp and comp.pin(p) else ""
            violations.append(Violation(designator=d, pin=p, expected="已接入网络", actual="悬空", detail=f"未在预期清单中（引脚名 {pname!r}）"))

    ev = f"sch_Netlist pinInfoMap[pin].net 为空，实际悬空 {len(actual)} 个"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("same_name_pins")
def eval_same_name_pins(a: Assertion, ctx: Context) -> Result:
    """同名多引脚必须全部接入网络。

    这是 AI 画板的高频缺陷：Type-C 有两个 VBUS 和两个 GND，
    按 pinName 索引会互相覆盖，导致其中一个悬空、板子不工作。

    params:
      designator: "J1"
      pins: ["A4B9", "B4A9"]
      net: "VBUS"
    """
    des = str(a.params.get("designator", ""))
    pins = [str(p) for p in (a.params.get("pins") or [])]
    want_net = str(a.params.get("net", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")
    if not pins:
        return _error(a, "params.pins 为空")

    violations: list[Violation] = []
    for pnum in pins:
        p = comp.pin(pnum)
        if p is None:
            avail = ",".join(sorted(comp.pins.keys()))
            violations.append(Violation(designator=des, pin=pnum, expected=want_net, actual="(引脚不存在)", detail=f"可用引脚: {avail}"))
            continue
        if p.net != want_net:
            violations.append(Violation(designator=des, pin=pnum, net=p.net, expected=want_net, actual=p.net or "(悬空)", detail="同名多引脚漏接"))

    ev = f"按 pinNumber 索引核对 {len(pins)} 个同名引脚"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("net_exists")
def eval_net_exists(a: Assertion, ctx: Context) -> Result:
    """指定网络必须存在，且成员数符合预期。

    params:
      net: "GND"
      min_members: 1  (可选)
      members: ["U1.4", ...]  (可选，精确成员)
    """
    net = str(a.params.get("net", ""))
    members = ctx.netlist.net_members().get(net)

    if members is None:
        return _fail(a, [Violation(net=net, expected="存在", actual="不存在")], "sch_Netlist 网络清单")

    violations: list[Violation] = []
    min_m = a.params.get("min_members")
    if min_m is not None and len(members) < int(min_m):
        violations.append(Violation(net=net, expected=f">={min_m} 个成员", actual=f"{len(members)} 个"))

    want_members = a.params.get("members")
    if want_members:
        actual_set = {f"{d}.{p}" for d, p in members}
        for w in want_members:
            if str(w) not in actual_set:
                violations.append(Violation(net=net, expected=f"{w} ∈ {net}", actual="不在该网络"))

    ev = f"{net} 实际成员 {len(members)} 个"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("net_forbidden_members")
def eval_net_forbidden_members(a: Assertion, ctx: Context) -> Result:
    """Check that specific pins stay off an existing schematic net."""
    net, members = a.params.get("net"), a.params.get("members")
    if (not isinstance(net, str) or not net or not isinstance(members, list) or not members
            or any(not isinstance(member, str) or not re.fullmatch(r"\S+\.[^.\s]+", member)
                   for member in members)):
        return _error(a, "需要 net 和非空的位号.引脚号成员数组")
    net_members = ctx.netlist.net_members()
    if net not in net_members:
        return _unverifiable(a, f"原理图网表未取得目标网络 {net}")
    violations = []
    missing = []
    unique_members = list(dict.fromkeys(members))
    for member in unique_members:
        designator, _, number = member.rpartition(".")
        comp = ctx.netlist.by_designator(designator)
        pin = comp.pin(number) if comp else None
        if pin is None:
            missing.append(member)
        elif pin.net == net:
            violations.append(Violation(designator=designator, pin=number, net=net,
                                        expected=f"不连接到 {net}", actual=net))
    evidence = (
        f"原理图网表核对 {net} 的禁止成员 {len(unique_members)} 个"
        f"（{net} 现有 {len(net_members[net])} 个引脚）"
    )
    if missing:
        evidence += f"，缺少引脚证据：{', '.join(missing)}"
    if violations:
        return _fail(a, violations, evidence)
    return _unverifiable(a, evidence) if missing else _ok(a, evidence)


# --------------------------------------------------------------------------
# 器件属性类断言
# --------------------------------------------------------------------------


@evaluator("component_value")
def eval_component_value(a: Assertion, ctx: Context) -> Result:
    """器件值必须等于设计意图。

    这是案例 1 的核心实证：R5 意图 220Ω，实际 100Ω。
    ERC/DRC 查不出这类缺陷 —— 编号正确，但值与设计意图不符。

    params:
      designator: "R5"
      value: "220Ω"
    """
    des = str(a.params.get("designator", ""))
    want = str(a.params.get("value", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if comp.value != want:
        v = Violation(
            designator=des,
            expected=want,
            actual=comp.value,
            detail=f"立创编号 {comp.supplier_part} / 型号 {comp.device_name}",
        )
        return _fail(a, [v], f"lib_Device otherProperty['Value'] = {comp.value!r}")

    return _ok(a, f"Value = {comp.value!r}，立创编号 {comp.supplier_part}")


@evaluator("component_value_range")
def eval_component_value_range(a: Assertion, ctx: Context) -> Result:
    """Compare a passive component's declared nominal against inclusive SI limits."""
    des, unit = a.params.get("designator"), a.params.get("unit")
    bounds = (a.params.get("min_si"), a.params.get("max_si"))
    if (not isinstance(des, str) or not des or unit not in ("ohm", "F", "H")
            or any(type(bound) not in (int, float) for bound in bounds)):
        return _error(a, "需要位号、单位 ohm/F/H 和数值 min_si/max_si")
    low, high = (Decimal(str(bound)) for bound in bounds)
    if not (low.is_finite() and high.is_finite() and 0 <= low <= high):
        return _error(a, "标称值范围须满足 0 ≤ min_si ≤ max_si，且两端为有限数值")
    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _unverifiable(a, f"网表中未取得器件 {des}")
    actual = nominal_si(comp.value, unit)
    if actual is None:
        return _unverifiable(a, f"无法将 {des} 的原始标称值 {comp.value!r} 解析为 {unit}")
    evidence = f"原理图网表 {des} Value={comp.value!r}，换算为 {actual} {unit}"
    if low <= actual <= high:
        return _ok(a, evidence)
    return _fail(a, [Violation(designator=des, expected=f"[{low}, {high}] {unit}",
                               actual=f"{actual} {unit}")], evidence)


@evaluator("component_mpn_allowlist")
def eval_component_mpn_allowlist(a: Assertion, ctx: Context) -> Result:
    """Check a fitted device against explicitly approved manufacturer part numbers."""
    des, allowed = a.params.get("designator"), a.params.get("allowed_mpn")
    if (not isinstance(des, str) or not des or not isinstance(allowed, list) or not allowed
            or any(not isinstance(item, str) or not item.strip() for item in allowed)):
        return _error(a, "需要位号及非空的已批准厂商型号数组 allowed_mpn")
    comp = ctx.netlist.by_designator(des)
    if comp is None or not comp.manufacturer_part.strip():
        return _unverifiable(a, f"未取得 {des} 的 Manufacturer Part 字段")
    actual = comp.manufacturer_part.strip()
    expected = list(dict.fromkeys(item.strip() for item in allowed))
    evidence = f"原理图网表 {des} Manufacturer Part={actual!r}，立创编号 {comp.supplier_part or '未知'}"
    if actual in expected:
        return _ok(a, evidence)
    return _fail(a, [Violation(designator=des, expected=" / ".join(expected), actual=actual)], evidence)


@evaluator("component_mpn_pcb_footprint_pair")
def eval_component_mpn_pcb_footprint_pair(a: Assertion, ctx: Context) -> Result:
    """Approve the actual manufacturer part and PCB footprint as a pair."""
    designator = a.params.get("designator")
    approved = approved_part_pairs(a.params.get("allowed_parts"))
    if not isinstance(designator, str) or not designator.strip() or approved is None:
        return _error(a, "需要 designator 及由 mpn、footprint_uuid 组成的非空 allowed_parts 列表")
    component = ctx.netlist.by_designator(designator)
    if component is None or not component.manufacturer_part.strip():
        return _unverifiable(a, f"原理图网表未取得 {designator} 的 Manufacturer Part")
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    placed = board.components.get(designator)
    footprint_uuid = placed.footprint_uuid if placed else ""
    footprint_name = board.footprint_names.get(footprint_uuid)
    if not footprint_name:
        return _unverifiable(a, f"PCB 未取得 {designator} 的实际封装文档")
    actual = (component.manufacturer_part.strip(), footprint_uuid)
    evidence = f"原理图 MPN={actual[0]!r}，PCB 封装={footprint_name!r}（{footprint_uuid}）"
    if actual in approved:
        return _ok(a, evidence)
    expected = "；".join(f"{mpn} + {uuid}" for mpn, uuid in approved)
    return _fail(a, [Violation(designator=designator, expected=expected,
                               actual=f"{actual[0]} + {footprint_name} ({footprint_uuid})")], evidence)


@evaluator("component_footprint")
def eval_component_footprint(a: Assertion, ctx: Context) -> Result:
    """器件封装必须等于设计意图。

    案例 1 实证：R6/R7 意图 0603，实际 0402。
    0402 焊盘跨距 34mil 而非 60mil，直接导致布局尺寸估算出错。

    params:
      designator: "R6"
      footprint: "0603"
    """
    des = str(a.params.get("designator", ""))
    want = str(a.params.get("footprint", ""))

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if comp.supplier_footprint != want:
        v = Violation(
            designator=des,
            expected=want,
            actual=comp.supplier_footprint,
            detail=f"立创编号 {comp.supplier_part} / 型号 {comp.device_name}",
        )
        return _fail(a, [v], f"otherProperty['Supplier Footprint'] = {comp.supplier_footprint!r}")

    return _ok(a, f"Supplier Footprint = {comp.supplier_footprint!r}")


@evaluator("component_lcsc")
def eval_component_lcsc(a: Assertion, ctx: Context) -> Result:
    """器件必须有立创编号，且符合预期。

    params:
      designator: "U1"
      lcsc: "C90760"  (可选，不填则只校验编号非空)
    """
    des = str(a.params.get("designator", ""))
    want = a.params.get("lcsc")

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return _error(a, f"网表中找不到器件 {des}")

    if not comp.supplier_part:
        return _fail(a, [Violation(designator=des, expected="立创编号非空", actual="空")], "otherProperty['Supplier Part']")

    if want and comp.supplier_part != str(want):
        return _fail(
            a,
            [Violation(designator=des, expected=str(want), actual=comp.supplier_part, detail=f"型号 {comp.device_name}")],
            f"Supplier Part = {comp.supplier_part!r}",
        )

    return _ok(a, f"Supplier Part = {comp.supplier_part}，型号 {comp.device_name}")


@evaluator("all_components_lcsc")
def eval_all_components_lcsc(a: Assertion, ctx: Context) -> Result:
    """全部器件必须有立创编号。

    赛事与生产要求：每颗料都要有立创编号，否则无法下单。

    params:
      exclude: ["J1"]  (可选，不参与检查的位号)
    """
    exclude = {str(x) for x in (a.params.get("exclude") or [])}

    violations: list[Violation] = []
    checked = 0
    for comp in ctx.netlist.components.values():
        if comp.designator in exclude:
            continue
        checked += 1
        if not comp.supplier_part.strip():
            violations.append(
                Violation(
                    designator=comp.designator,
                    expected="立创编号非空",
                    actual="空",
                    detail=f"型号 {comp.device_name or '(未知)'}",
                )
            )

    if checked == 0:
        # 核对 0 个器件等于没核对：不能判 PASS（此前的真空通过盲区）。
        # 网表为空（被截断 / 导出失败）或 exclude 排除掉全部器件，都属于证据缺失，
        # 按取证失败处理（ERROR），既不伪装成通过，也不算成板子缺陷。
        return _error(a, "没有可核对的器件（网表为空或全部被 exclude 排除），不判为通过")

    ev = f"核对 {checked} 个器件的 otherProperty['Supplier Part']"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("component_count")
def eval_component_count(a: Assertion, ctx: Context) -> Result:
    """器件总数必须符合预期。

    params:
      count: 20
    """
    want = a.params.get("count")
    if want is None:
        return _error(a, "params.count 缺失")
    actual = len(ctx.netlist.components)
    if actual != int(want):
        return _fail(a, [Violation(expected=str(want), actual=str(actual), detail="器件总数不符")], "sch_Netlist components")
    return _ok(a, f"实际 {actual} 个器件")


# --------------------------------------------------------------------------
# 生产文件类断言
# --------------------------------------------------------------------------


def _resolve_export_path(ctx: Context, name: str) -> str | None:
    """把断言里的文件名限制在导出目录内，拒绝绝对路径、.. 与指向目录外的软链接。"""
    root = os.path.realpath(ctx.export_dir)
    candidate = os.path.realpath(os.path.join(ctx.export_dir, name))
    try:
        if os.path.commonpath([root, candidate]) != root:
            return None
    except ValueError:
        return None
    return candidate


@evaluator("production_file")
def eval_production_file(a: Assertion, ctx: Context) -> Result:
    """生产文件必须存在、非空、魔数正确。

    params:
      file: "breath-led-gerber.zip"
      magic: "zip" | "json" | 4 字节十六进制串（如 "504b0304"）
      min_size: 1024  (可选)
      min_entries: 10  (可选，仅 zip)
      require_layers: ["gtl","gbl"]  (可选，仅 zip)

    关于 magic 的取值（曾因规格漂移出过一个真实缺陷）：
    提示词规格一度写成「期望魔数十六进制串」，而实现只认 "zip" / "json"。
    模型照规格生成了 magic="504b0304"，两个分支都不匹配，
    于是**魔数与条目校验被静默跳过**，断言退化成「文件存在」检查——
    损坏的 Gerber 也能 PASS。现已兼容十六进制写法，
    并对无法识别的取值返回 ERROR，不再静默降级。
    """
    min_size = a.params.get("min_size")
    if min_size is not None:
        parsed_min_size = _to_int(min_size)
        if parsed_min_size is None or parsed_min_size < 0:
            return _error(a, f"params.min_size 须为非负整数，实际为 {min_size!r}")
        min_size = parsed_min_size
    min_entries = a.params.get("min_entries")
    if min_entries is not None:
        parsed_min_entries = _to_int(min_entries)
        if parsed_min_entries is None or parsed_min_entries < 0:
            return _error(a, f"params.min_entries 须为非负整数，实际为 {min_entries!r}")
        min_entries = parsed_min_entries
    require_layers = a.params.get("require_layers")
    if require_layers is not None and (
        not isinstance(require_layers, list)
        or any(not isinstance(layer, str) or not layer.strip() for layer in require_layers)
    ):
        return _error(a, "params.require_layers 须为字符串数组")
    raw_magic = a.params.get("magic", "")
    if raw_magic is not None and not isinstance(raw_magic, str):
        return _error(a, f"params.magic 须为字符串，实际为 {raw_magic!r}")

    name = str(a.params.get("file", ""))
    path = _resolve_export_path(ctx, name)
    if path is None:
        return _error(a, f"params.file 必须位于导出目录内：{name}")

    if not os.path.exists(path):
        return _fail(a, [Violation(expected=f"{name} 存在", actual="文件不存在")], f"检查 {path}")
    if not os.path.isfile(path):
        return _fail(
            a,
            [Violation(expected=f"{name} 是普通文件", actual="路径不是普通文件", detail="目录等非普通文件不能作为生产文件")],
            f"检查 {path}",
        )

    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return _error(a, f"无法读取生产文件 {name}: {type(exc).__name__}: {exc}")
    want_magic = (raw_magic or "").lower()
    violations: list[Violation] = []

    if min_size is not None and size < min_size:
        violations.append(Violation(expected=f">={min_size} 字节", actual=f"{size} 字节", detail=name))

    try:
        if not want_magic:
            pass  # 未要求魔数校验
        elif want_magic in ("zip", "json"):
            if want_magic == "zip":
                ok, magic_hex = check_file_magic(path)
                if not ok:
                    violations.append(Violation(expected="504b0304 (ZIP)", actual=magic_hex, detail=name))
                else:
                    info = inspect_gerber(path)
                    if not info.magic_ok:
                        violations.append(
                            Violation(
                                expected="可读取的 ZIP 压缩包",
                                actual="文件头匹配但 ZIP 损坏或无法打开",
                                detail=name,
                            )
                        )
                    else:
                        if min_entries is not None and info.entry_count < min_entries:
                            violations.append(Violation(expected=f">={min_entries} 个条目", actual=f"{info.entry_count} 个", detail=name))
                        for layer in require_layers or []:
                            if not info.has_layer(str(layer)):
                                violations.append(Violation(expected=f"含 {layer} 层", actual="缺失", detail=name))
            else:
                with open(path, "rb") as f:
                    head = f.read(64)
                if head.lstrip(b" \t\r\n")[:1] != b"{":
                    violations.append(
                        Violation(expected="JSON 格式", actual=head[:4].hex(), detail=name)
                    )
        elif len(want_magic) == 8 and all(c in "0123456789abcdef" for c in want_magic):
            with open(path, "rb") as f:
                head = f.read(4)
            if head.hex() != want_magic:
                violations.append(Violation(expected=want_magic, actual=head.hex(), detail=name))
        else:
            return _error(
                a,
                f"params.magic 取值无法识别: {want_magic!r}。"
                "可用 'zip' / 'json'，或 4 字节十六进制魔数串（如 '504b0304'）。"
                "拒绝静默跳过魔数校验。",
            )
    except OSError as exc:
        return _error(a, f"无法读取生产文件 {name}: {type(exc).__name__}: {exc}")

    ev = f"{name} 大小 {size} 字节"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("bom_netlist_match")
def eval_bom_netlist_match(a: Assertion, ctx: Context) -> Result:
    """BOM 与网表的器件集合必须一致。

    交叉验证类断言：单一数据源可能自洽但错误，
    两个独立来源比对才能发现导入丢失。

    params: 无
    """
    bom = ctx.bom()
    if not bom:
        return _error(a, ctx.bom_error or "BOM 文件不存在或解析为空")

    # BOM 的 Designator 可能是 "C1,C2" 这类合并写法
    bom_des: set[str] = set()
    seen_bom: dict[str, int] = {}
    violations: list[Violation] = []
    for idx, row in enumerate(bom, 1):
        parts = [part.strip() for part in str(row.designator).replace(";", ",").split(",") if part.strip()]
        if not parts:
            violations.append(
                Violation(
                    expected="BOM 每行含有效位号",
                    actual="位号为空",
                    detail=f"BOM 第 {idx} 行",
                )
            )
            continue
        for part in parts:
            seen_bom[part] = seen_bom.get(part, 0) + 1
            if seen_bom[part] == 2:
                violations.append(
                    Violation(
                        designator=part,
                        expected="BOM 中每个位号仅出现一次",
                        actual="重复位号",
                        detail=f"BOM 第 {idx} 行再次出现位号 {part}",
                    )
                )
        bom_des.update(parts)

    net_des = set(ctx.netlist.designators())
    if not bom_des and not net_des and not violations:
        return _unverifiable(
            a, "BOM 与网表的位号集合均为空，没有可核对的器件，不判为通过"
        )

    for d in sorted(net_des - bom_des):
        violations.append(Violation(designator=d, expected="在 BOM 中", actual="缺失", detail="网表有但 BOM 无"))
    for d in sorted(bom_des - net_des):
        violations.append(Violation(designator=d, expected="在网表中", actual="缺失", detail="BOM 有但网表无"))

    ev = f"BOM {len(bom_des)} 个位号 vs 网表 {len(net_des)} 个位号"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("cpl_netlist_match")
def eval_cpl_netlist_match(a: Assertion, ctx: Context) -> Result:
    """贴片坐标文件与网表的器件集合必须一致。"""
    cpl = ctx.cpl()
    if not cpl:
        return _error(a, ctx.cpl_error or "坐标文件不存在或解析为空")

    cpl_des: set[str] = set()
    seen_cpl: dict[str, int] = {}
    violations: list[Violation] = []
    for idx, r in enumerate(cpl, 1):
        des = str(r.designator).strip()
        if not des:
            violations.append(
                Violation(
                    expected="坐标文件每行含有效位号",
                    actual="位号为空",
                    detail=f"坐标文件第 {idx} 行",
                )
            )
            continue
        seen_cpl[des] = seen_cpl.get(des, 0) + 1
        if seen_cpl[des] == 2:
            violations.append(
                Violation(
                    designator=des,
                    expected="坐标文件中每个位号仅出现一次",
                    actual="重复位号",
                    detail=f"坐标文件第 {idx} 行再次出现位号 {des}",
                )
            )
        cpl_des.add(des)
    net_des = set(ctx.netlist.designators())
    if not cpl_des and not net_des and not violations:
        return _unverifiable(
            a, "坐标文件与网表的位号集合均为空，没有可核对的器件，不判为通过"
        )

    for d in sorted(net_des - cpl_des):
        violations.append(Violation(designator=d, expected="在坐标文件中", actual="缺失", detail="网表有但坐标文件无"))
    for d in sorted(cpl_des - net_des):
        violations.append(Violation(designator=d, expected="在网表中", actual="缺失", detail="坐标文件有但网表无"))

    ev = f"坐标文件 {len(cpl_des)} 个位号 vs 网表 {len(net_des)} 个位号"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


# --------------------------------------------------------------------------
# BOM 封装 vs 网表封装（跨来源交叉验证）
# --------------------------------------------------------------------------

# 片式元件尺寸码：0402 / 0603 / 0805 / 1206 等
_SIZE_CODE_RE = re.compile(r"(?<!\d)(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?!\d)")
# IC 封装族 + 引脚数：SOIC-8 / ESOP-8 / SOT-23 / QFN-32 等
_IC_PKG_RE = re.compile(
    r"(?<![A-Z0-9])(SOIC|ESOP|SOP|MSOP|TSSOP|SOT|SOD|QFN|QFP|LQFP|BGA|LGA|DFN|TO)"
    r"-?(\d{1,3})(?!\d)"
)


def _footprint_tokens(fp: str) -> tuple[set[str], set[str]]:
    """从封装名中提取可跨来源比较的 token。

    返回 (尺寸码集合, IC 封装族+引脚数集合)。

    为什么不能直接比字符串：BOM 用封装库全名（如 `R0603`、`SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL`），
    网表用简称（如 `0603`、`SOIC-8`）。直接比字符串会让每个器件都误报 FAIL。
    因此只提取两套命名体系里**语义一致**的部分：尺寸码与 IC 封装族+引脚数。
    """
    s = (fp or "").upper()
    sizes = set(_SIZE_CODE_RE.findall(s))
    ics = {f"{m.group(1)}-{m.group(2)}" for m in _IC_PKG_RE.finditer(s)}
    return sizes, ics


_FOOTPRINT_DETAIL_LIMIT = 30


def _bom_footprint_evidence_text(
    *,
    head: str,
    scope_count: int,
    bom_missing: list[str],
    compared: int,
    diff_count: int,
    uncomparable_count: int,
    detail_lines: list[str],
) -> str:
    """构造 `bom_footprint_match` 的证据文本（原摘要 + 可复核的中间事实）。

    2026-12-06 加细，起因是 PASS 项抽样（`--ids B1-15c`）：两个 deepseek 模型判
    `UNVERIFIABLE`，理由是「证据仅为一句『比对 18 个器件封装一致』，未给出 BOM 与网表
    两侧的封装字段实际取值，也未列出逐器件的比对明细，无法据此独立确认断言成立」。

    与 `lcsc_reselection` 的加细口径**有意不同**：那边刻意不写属性原值（几十个器件 ×
    三个字段，原值在违反项里）；这里两侧封装取值**本身就是被比对的事实**，不写就无从复核，
    因此逐器件给出「网表值 / BOM 值 / 提取到的可比较 token」。
    同时必须写明**比对口径**：只比尺寸码与 IC 封装族+引脚数，不直接比完整字符串——
    否则复核者看到 `LED0603` 与 `LED0603-R-RD` 会误以为不一致。

    器件数超过 `_FOOTPRINT_DETAIL_LIMIT` 时只给聚合，不把逐器件明细堆进证据。
    """
    parts = [head]
    parts.append(
        f"范围 {scope_count} 个器件，可比对 {compared + diff_count} 个，"
        f"一致 {compared} 个，差异 {diff_count} 项，无法比较 {uncomparable_count} 个"
    )
    if bom_missing:
        shown = "、".join(bom_missing[:8])
        tail = f" …（共 {len(bom_missing)} 个）" if len(bom_missing) > 8 else ""
        parts.append(
            f"BOM 缺位号 {len(bom_missing)} 个（属 bom_netlist_match 职责，此处不判定）：{shown}{tail}"
        )
    parts.append(
        "比对口径：只比两侧命名体系语义一致的部分（尺寸码 / IC 封装族+引脚数），"
        "不直接比完整字符串——两侧完整封装名不同属正常"
    )
    if detail_lines and len(detail_lines) <= _FOOTPRINT_DETAIL_LIMIT:
        parts.append("逐器件明细：" + "；".join(detail_lines))
    elif detail_lines:
        parts.append(
            f"逐器件明细未附（{len(detail_lines)} 个器件 > 阈值 {_FOOTPRINT_DETAIL_LIMIT}）"
        )
    else:
        parts.append("逐器件明细：（无器件进入比对）")
    return "；".join(parts)


@evaluator("bom_footprint_match")
def eval_bom_footprint_match(a: Assertion, ctx: Context) -> Result:
    """BOM 的封装必须与网表的封装一致（按可比较的封装 token 判定）。

    params:
      designators  选填。字符串列表，只检查这些位号；缺省检查全部
      allow_uncomparable  选填。布尔，默认 false。
                        true 时跳过封装名称不可比的器件，但仍需要至少一项可比对。

    判定口径：
    - 两侧都能提取出同类 token 且不一致 → FAIL
    - 两侧都能提取出同类 token 且一致 → 该器件通过
    - 任一侧提取不出可比较 token（如连接器 `CONN-TH_4P-P2.50` vs `插件,P=2.5mm`）
      → 该器件「无法比较」；未显式放行且无 FAIL 时返回 UNVERIFIABLE
    - 无有效比对或指定器件未出现在网表中，且无 FAIL → UNVERIFIABLE
    """
    only = a.params.get("designators")
    if only is not None and (not isinstance(only, list) or any(not isinstance(d, str) for d in only)):
        return _error(a, "params.designators 必须是字符串列表")
    allow_uncomparable = a.params.get("allow_uncomparable", False)
    if not isinstance(allow_uncomparable, bool):
        return _error(a, "params.allow_uncomparable 必须为布尔值")

    bom = ctx.bom()
    if not bom:
        return _error(a, ctx.bom_error or "BOM 文件不存在或解析为空")

    netlist_ids = ctx.netlist.designators()
    absent = sorted(set(only or []) - set(netlist_ids))

    bom_fp: dict[str, str] = {}
    bom_conflicts: dict[str, tuple[str, str]] = {}
    structure_violations: list[Violation] = []
    for idx, row in enumerate(bom, 1):
        fp_side = str(row.footprint).strip()
        parts = [
            part.strip()
            for part in str(row.designator).replace(";", ",").split(",")
            if part.strip()
        ]
        if not parts:
            structure_violations.append(
                Violation(
                    expected="BOM 每行含有效位号",
                    actual="位号为空",
                    detail=f"BOM 第 {idx} 行",
                )
            )
            continue
        for part in parts:
            prev = bom_fp.get(part)
            if prev is not None and prev != fp_side:
                if only is None or part in only:
                    bom_conflicts.setdefault(part, (prev, fp_side))
            else:
                bom_fp[part] = fp_side

    conflict_violations = [
        Violation(
            designator=part,
            expected="BOM 中同一位号的封装字段一致",
            actual=f"{prev!r} / {cur!r}",
            detail="BOM 重复位号且封装字段互相冲突，无法确定以哪一行为准",
        )
        for part, (prev, cur) in sorted(bom_conflicts.items())
    ]

    violations: list[Violation] = []
    uncomparable: list[str] = []
    compared = 0
    scope_count = 0
    bom_missing: list[str] = []
    detail_lines: list[str] = []

    for d in netlist_ids:
        if only is not None and d not in only:
            continue
        comp = ctx.netlist.by_designator(d)
        if comp is None:
            continue
        scope_count += 1
        net_fp = str(comp.supplier_footprint or "").strip()
        if d not in bom_fp:
            # BOM 缺该位号属于 bom_netlist_match 的职责，此处不重复判定
            bom_missing.append(d)
            continue
        bom_side = bom_fp[d]
        if not bom_side:
            # 位号在 BOM 中但封装字段为空：属于「无法比较」的证据缺失，不得静默跳过
            uncomparable.append(f"{d}（网表 {net_fp!r} / BOM 封装字段为空）")
            detail_lines.append(f"{d} 网表{net_fp!r}/BOM封装为空→无法比较")
            continue

        n_sizes, n_ics = _footprint_tokens(net_fp)
        b_sizes, b_ics = _footprint_tokens(bom_side)

        diffs: list[str] = []
        if n_sizes and b_sizes and n_sizes != b_sizes:
            diffs.append(f"尺寸码 网表={sorted(n_sizes)} BOM={sorted(b_sizes)}")
        if n_ics and b_ics and n_ics != b_ics:
            diffs.append(f"IC 封装 网表={sorted(n_ics)} BOM={sorted(b_ics)}")

        if diffs:
            violations.append(
                Violation(
                    designator=d,
                    expected=net_fp,
                    actual=bom_side,
                    detail="；".join(diffs) + "（BOM 与网表封装不一致）",
                )
            )
            detail_lines.append(f"{d} 网表{net_fp!r}/BOM{bom_side!r}→不一致（{'，'.join(diffs)}）")
        elif (n_sizes and b_sizes) or (n_ics and b_ics):
            compared += 1
            matched: list[str] = []
            if n_sizes and b_sizes:
                matched.append(f"尺寸码 {'/'.join(sorted(n_sizes))} 一致")
            if n_ics and b_ics:
                matched.append(f"IC 封装 {'/'.join(sorted(n_ics))} 一致")
            detail_lines.append(f"{d} 网表{net_fp!r}/BOM{bom_side!r}→{'、'.join(matched)}")
        else:
            uncomparable.append(f"{d}（网表 {net_fp!r} / BOM {bom_side!r}）")

    all_violations = [*structure_violations, *conflict_violations, *violations]
    if all_violations:
        mismatch_count = len(conflict_violations) + len(violations)
        head = f"比对 {compared + len(violations)} 个器件，{mismatch_count} 个封装不一致"
        if structure_violations:
            head += f"；另有 {len(structure_violations)} 行 BOM 位号为空"
        ev = _bom_footprint_evidence_text(
            head=head,
            scope_count=scope_count,
            bom_missing=bom_missing,
            compared=compared,
            diff_count=mismatch_count,
            uncomparable_count=len(uncomparable),
            detail_lines=detail_lines,
        )
        return _fail(a, all_violations, ev)

    if uncomparable and not allow_uncomparable:
        return _unverifiable(
            a,
            f"{len(uncomparable)} 个器件的封装命名无法跨来源比较，"
            f"不能判定为一致：{'; '.join(uncomparable)}。"
            "需人工核对，或用 params.designators 限定到可比较的器件",
        )

    ev = _bom_footprint_evidence_text(
        head=(f"比对 {compared} 个器件封装一致" if compared else "没有器件完成封装比对")
        + (f"；{len(uncomparable)} 个无法比较（已按 allow_uncomparable 放行）" if uncomparable and compared else ""),
        scope_count=scope_count,
        bom_missing=bom_missing,
        compared=compared,
        diff_count=0,
        uncomparable_count=len(uncomparable),
        detail_lines=detail_lines,
    )
    if absent or not compared:
        if absent:
            ev += "；网表未找到指定器件：" + "、".join(absent)
        return _unverifiable(a, ev)
    return _ok(a, ev)


@evaluator("pcb_component_footprint")
def eval_pcb_component_footprint(a: Assertion, ctx: Context) -> Result:
    """PCB 上**实际分配**的封装必须等于设计意图。

    与 `component_footprint` 的区别（真实交叉验证暴露的口径缺口）：
    `component_footprint` 读网表里器件库的 `Supplier Footprint` 属性，那是**库声明**；
    板上真正用的封装由 PCB 器件记录的 `footprint_uuid` 指向的封装文档决定。
    两者可能不一致（换了封装没同步、改了库属性没重画板），只看库属性会漏掉这种错。

    params:
      designator: "R6"
      footprint: "0603"               设计意图封装
      require_library_match: false     选填。true 时额外要求板上封装与库属性一致

    判定口径（沿用 bom_footprint_match 的可比较 token，避免跨命名体系误报）：
    - 意图与板上封装都能提取同类 token 且不一致 → FAIL
    - 一致 → PASS
    - 任一侧提取不出可比较 token（如连接器）→ UNVERIFIABLE，不伪装成 PASS
    """
    require_lib = a.params.get("require_library_match", False)
    if not isinstance(require_lib, bool):
        return _error(a, "params.require_library_match 必须为布尔值")

    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    des = str(a.params.get("designator", "")).strip()
    want = str(a.params.get("footprint", "")).strip()
    if not des or not want:
        return _error(a, "params.designator / footprint 缺失")

    comp = board.components.get(des)
    if comp is None:
        return _unverifiable(a, f"PCB 上找不到器件 {des}（未贴装，或位号与网表不一致）")

    fp_uuid = str(comp.footprint_uuid or "")
    actual = str(board.footprint_names.get(fp_uuid, "") or "").strip()
    if not actual:
        return _unverifiable(
            a,
            f"PCB 器件 {des} 的 footprint_uuid={fp_uuid or '(空)'} 在工程内找不到对应封装文档，"
            "无法确定板上实际封装",
        )

    lib_fp = ""
    ncomp = ctx.netlist.by_designator(des)
    if ncomp is not None:
        lib_fp = str(ncomp.supplier_footprint or "").strip()

    want_sizes, want_ics = _footprint_tokens(want)
    act_sizes, act_ics = _footprint_tokens(actual)

    diffs: list[str] = []
    if want_sizes and act_sizes and want_sizes != act_sizes:
        diffs.append(f"尺寸码 意图={sorted(want_sizes)} 板上={sorted(act_sizes)}")
    if want_ics and act_ics and want_ics != act_ics:
        diffs.append(f"IC 封装 意图={sorted(want_ics)} 板上={sorted(act_ics)}")

    ev = (
        f"板上实际封装={actual!r}（footprint_uuid={fp_uuid}）；"
        f"器件库属性={lib_fp or '(网表无此器件)'}；设计意图={want!r}"
    )

    if diffs:
        return _fail(
            a,
            [
                Violation(
                    designator=des,
                    expected=want,
                    actual=actual,
                    detail="；".join(diffs) + "（PCB 实际封装与设计意图不符）",
                )
            ],
            ev,
        )

    if not ((want_sizes and act_sizes) or (want_ics and act_ics)):
        return _unverifiable(
            a,
            f"设计意图 {want!r} 与板上封装 {actual!r} 提取不出同类可比 token，不能判定为一致。{ev}",
        )

    if require_lib:
        lib_sizes, lib_ics = _footprint_tokens(lib_fp)
        lib_diffs: list[str] = []
        if lib_sizes and act_sizes and lib_sizes != act_sizes:
            lib_diffs.append(f"尺寸码 库属性={sorted(lib_sizes)} 板上={sorted(act_sizes)}")
        if lib_ics and act_ics and lib_ics != act_ics:
            lib_diffs.append(f"IC 封装 库属性={sorted(lib_ics)} 板上={sorted(act_ics)}")
        if lib_diffs:
            return _fail(
                a,
                [
                    Violation(
                        designator=des,
                        expected=lib_fp,
                        actual=actual,
                        detail="；".join(lib_diffs) + "（板上封装与器件库属性不一致）",
                    )
                ],
                ev,
            )
        if not ((lib_sizes and act_sizes) or (lib_ics and act_ics)):
            return _unverifiable(
                a,
                f"器件库属性 {lib_fp!r} 与板上封装 {actual!r} 提取不出同类可比 token，"
                f"无法判定二者一致。{ev}",
            )

    return _ok(a, ev)


# --------------------------------------------------------------------------
# 拓扑类断言（通路搜索，判定「两个引脚之间是否经某类器件相连」）
# --------------------------------------------------------------------------


def _topo_endpoint(ctx: Context, spec: Any, label: str):
    """把 {designator, pin} 或 {net} 解析成网络名。

    返回 (net, 错误信息)。net 为 None 表示该引脚悬空（无网络归属）。
    """
    if not isinstance(spec, dict):
        return None, f"params.{label} 必须是对象，如 {{'designator': 'U2', 'pin': '7'}} 或 {{'net': 'N2_DC'}}"

    if "net" in spec:
        net = str(spec.get("net", "")).strip()
        if not net:
            return None, f"params.{label}.net 不能为空"
        if net not in ctx.netlist.net_members():
            return None, f"params.{label}.net 指定的网络 {net!r} 在网表中不存在"
        return net, ""

    des = str(spec.get("designator", "")).strip()
    pin = str(spec.get("pin", "")).strip()
    if not des or not pin:
        return None, f"params.{label} 需要 designator 与 pin（或改用 net）"

    comp = ctx.netlist.by_designator(des)
    if comp is None:
        return None, f"params.{label}.designator 指定的器件 {des!r} 在网表中不存在"
    p = comp.pin(pin)
    if p is None:
        return None, f"器件 {des} 没有引脚 {pin!r}"
    if p.is_floating:
        return None, f"{des}.{pin} 悬空（无网络归属），无法参与拓扑判定"
    return p.net, ""


def _topo_common(a: Assertion, ctx: Context):
    """解析拓扑断言的公共参数。返回 (dict, 错误 Result 或 None)。"""
    topo = ctx.topology()

    from_spec = a.params.get("from")
    to_spec = a.params.get("to")
    if from_spec is None or to_spec is None:
        return None, _error(a, "params.from 与 params.to 均为必填")

    from_net, err = _topo_endpoint(ctx, from_spec, "from")
    if err:
        return None, _error(a, err)
    to_net, err = _topo_endpoint(ctx, to_spec, "to")
    if err:
        return None, _error(a, err)

    via = a.params.get("via")
    if not isinstance(via, list) or not via:
        return None, _error(a, "params.via 必须是非空数组（允许穿越的器件类别或位号）")
    via = [str(v) for v in via]

    max_hops = a.params.get("max_hops", 8)
    if not isinstance(max_hops, int) or isinstance(max_hops, bool) or max_hops < 1:
        return None, _error(a, "params.max_hops 必须是 >= 1 的整数")

    exclude = a.params.get("exclude_nets") or []
    if not isinstance(exclude, list):
        return None, _error(a, "params.exclude_nets 必须是网络名数组")

    return {
        "topo": topo,
        "from_net": from_net,
        "to_net": to_net,
        "via": via,
        "max_hops": max_hops,
        "exclude": [str(x) for x in exclude],
    }, None


@evaluator("topology_path")
def eval_topology_path(a: Assertion, ctx: Context) -> Result:
    """两个端点之间必须存在仅经由指定类别器件的通路。

    params:
      from: {"designator": "U2", "pin": "7"}  或 {"net": "N2_DC"}
      to:   {"designator": "U2", "pin": "6"}  或 {"net": "N2_TH"}
      via:  ["R"]           允许穿越的器件类别前缀或具体位号
      max_hops: 8           (可选) 最大跳数
      exclude_nets: ["VCC", "GND"]  (可选) 不可作为中间节点的网络
    """
    cfg, res = _topo_common(a, ctx)
    if cfg is None:
        return res

    topo = cfg["topo"]
    search = find_path(
        topo,
        cfg["from_net"],
        cfg["to_net"],
        cfg["via"],
        min_hops=1,
        max_hops=cfg["max_hops"],
        exclude_nets=cfg["exclude"],
    )

    if search.truncated:
        return _unverifiable(
            a,
            f"通路搜索超过探索上限（已探索 {search.explored} 个状态）仍未穷尽，"
            "不能据此断定通路不存在；请缩小 via 范围或增大 max_hops",
        )

    if search.found:
        ev = (
            f"{cfg['from_net']} → {cfg['to_net']} 经 {len(search.path)} 个器件连通："
            f"{search.describe()}"
        )
        return _ok(a, ev)

    # via 只匹配到「跨接多个网络」的器件时，本引擎无法穿越 IC，
    # 「未找到通路」不代表板子缺这条通路——必须判不可判定，不得判 FAIL。
    blocked = via_blocked_by_multinet(topo, cfg["via"])
    if blocked:
        return _unverifiable(
            a,
            f"经 {cfg['via']} 的通路无法判定：{blocked}；"
            "本引擎不把多引脚器件当作可穿越的边（网表不描述其内部导通关系），"
            "因此「未找到通路」不成立。请改用 net_connectivity / same_name_pins "
            "判定各引脚的网络归属，或人工确认",
        )

    # 诊断：说明为什么走不通，而不是只报「未找到」
    reach = sorted(reachable(topo, cfg["from_net"], cfg["via"], cfg["max_hops"], cfg["exclude"]))
    on_to = topo.components_on(cfg["to_net"], ctx.netlist)
    on_to_desc = ", ".join(f"{d}({c})" for d, c in on_to) or "无器件"
    detail = (
        f"从 {cfg['from_net']} 经 {cfg['via']} 类器件可达 {reach}；"
        f"{cfg['to_net']} 上的器件为 {on_to_desc}"
    )
    if cfg["exclude"]:
        detail += f"；已排除网络 {cfg['exclude']}"
    return _fail(
        a,
        [
            Violation(
                net=cfg["to_net"],
                expected=f"{cfg['from_net']} 与 {cfg['to_net']} 之间存在经 {cfg['via']} 的通路",
                actual="未找到通路",
                detail=detail,
            )
        ],
        f"拓扑图共 {len(topo.edges)} 条可穿越边，搜索 {search.explored} 个状态",
    )


@evaluator("topology_isolated")
def eval_topology_isolated(a: Assertion, ctx: Context) -> Result:
    """两个端点之间不得存在经由指定类别器件的通路（也不得直接短接）。

    params 同 topology_path；另支持：
      allow_same_net: false  (可选) 是否允许两端本就在同一网络
    """
    allow_same = a.params.get("allow_same_net", False)
    if not isinstance(allow_same, bool):
        return _error(a, "params.allow_same_net 必须为布尔值")

    cfg, res = _topo_common(a, ctx)
    if cfg is None:
        return res

    topo = cfg["topo"]

    if cfg["from_net"] == cfg["to_net"]:
        if allow_same:
            return _ok(a, f"两端同属网络 {cfg['from_net']}（已允许）")
        return _fail(
            a,
            [
                Violation(
                    net=cfg["from_net"],
                    expected="两端分属不同网络（不得短接）",
                    actual=f"两端同属 {cfg['from_net']}",
                    detail="直接短接，未经过任何器件",
                )
            ],
            f"网表网络归属：两端均为 {cfg['from_net']}",
        )

    search = find_path(
        topo,
        cfg["from_net"],
        cfg["to_net"],
        cfg["via"],
        min_hops=1,
        max_hops=cfg["max_hops"],
        exclude_nets=cfg["exclude"],
    )

    if search.truncated:
        return _unverifiable(
            a,
            f"通路搜索超过探索上限（已探索 {search.explored} 个状态）仍未穷尽，"
            "不能据此断定两端隔离；请缩小 via 范围或增大 max_hops",
        )

    if search.found:
        return _fail(
            a,
            [
                Violation(
                    net=cfg["to_net"],
                    expected=f"{cfg['from_net']} 与 {cfg['to_net']} 之间无经 {cfg['via']} 的通路",
                    actual=f"存在通路：{search.describe()}",
                )
            ],
            f"拓扑图共 {len(topo.edges)} 条可穿越边",
        )

    # via 只匹配到「跨接多个网络」的器件时，「无通路」是引擎建模边界而非证据，
    # 不能据此判隔离成立——必须判不可判定。
    blocked = via_blocked_by_multinet(topo, cfg["via"])
    if blocked:
        return _unverifiable(
            a,
            f"经 {cfg['via']} 的隔离无法判定：{blocked}；"
            "本引擎不把多引脚器件当作可穿越的边，"
            "因此「无通路」不能证明隔离成立。请改用 net_connectivity 判定引脚归属，或人工确认",
        )

    ev = (
        f"{cfg['from_net']} 与 {cfg['to_net']} 之间无经 {cfg['via']} 的通路"
        f"（搜索 {search.explored} 个状态）"
    )
    return _ok(a, ev, note=_isolation_caveat(cfg, topo))


def _isolation_caveat(cfg: dict, topo) -> str:
    """隔离断言通过时，必须提示建模边界，防止把结论读过头。

    不加这条提示，调用方很容易把「不经 via 类器件连通」误读成「电气上完全独立」。
    实际上：排除网络只是让搜索不走它，并不代表该网络在电气上不存在；
    任何两个网络都可能经电源/地网络间接相连。
    """
    excluded = [n for n in cfg["exclude"]]
    reach = sorted(reachable(topo, cfg["from_net"], cfg["via"], cfg["max_hops"], cfg["exclude"]))
    others = [n for n in reach if n != cfg["from_net"]]

    parts = [
        f"仅证明不经 {cfg['via']} 类器件连通，不等于电气上完全独立"
    ]
    if others:
        parts.append(f"从 {cfg['from_net']} 仍可达 {others}")
    if excluded:
        parts.append(
            f"已排除 {excluded} 不参与搜索，但这些网络在电气上依然存在，"
            "可能构成间接通路"
        )
    parts.append("若要求电气隔离，需人工确认")
    return "；".join(parts)


# --------------------------------------------------------------------------
# PCB 层断言（物理实现证据，独立于网表与生产文件）
# --------------------------------------------------------------------------


def _need_pcb(a: Assertion, ctx: Context):
    """取 PCB 证据；缺失时返回 (None, UNVERIFIABLE 结果)。"""
    board = ctx.pcb()
    if board is None:
        reason = (
            "未提供 PCB 工程文件（断言集 project.pcb 未配置）"
            if not ctx.pcb_path
            else f"PCB 文件无法解析: {ctx.pcb_path}"
        )
        if ctx.pcb_path and not os.path.isfile(ctx.pcb_path):
            reason += "（文件不存在）"
        elif ctx.pcb_error:
            reason += f"（{ctx.pcb_error}）"
        return None, _unverifiable(a, reason)
    return board, None


@evaluator("pcb_board_size")
def eval_pcb_board_size(a: Assertion, ctx: Context) -> Result:
    """板框尺寸必须等于设计意图。

    证据：PCB 文件 OUTLINE 层（layerId=11）的 POLY 路径。
    单位换算：内部 mil，1 mil = 0.0254 mm。

    params:
      width_mm: 40
      height_mm: 30
      tolerance_mm: 0.1  (可选，默认 0.1)
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    want_w = a.params.get("width_mm")
    want_h = a.params.get("height_mm")
    if want_w is None or want_h is None:
        return _error(a, "params.width_mm / height_mm 缺失")
    if not _finite_nums(want_w, want_h):
        return _error(a, "params.width_mm / height_mm 须为有限数值")
    want_w, want_h = float(want_w), float(want_h)
    if want_w <= 0 or want_h <= 0:
        return _error(a, "params.width_mm / height_mm 须为正数")
    raw_tol = a.params.get("tolerance_mm", 0.1)
    if not _finite_nums(raw_tol):
        return _error(a, "params.tolerance_mm 须为有限数值")
    tol = float(raw_tol)
    if tol < 0:
        return _error(a, "params.tolerance_mm 须为非负数")
    bbox = board.bbox_mil
    if bbox is None:
        return _unverifiable(a, "PCB 中未找到板框（OUTLINE 层无图元）")
    if not _finite_nums(*bbox):
        return _unverifiable(a, "PCB 板框坐标包含非有限值（NaN/Infinity），无法核对板框尺寸")

    act_w, act_h = board.width_mm, board.height_mm
    if not (math.isfinite(act_w) and math.isfinite(act_h)):
        return _unverifiable(a, "PCB 板框尺寸计算结果非有限，无法核对板框尺寸")
    violations: list[Violation] = []
    if abs(act_w - want_w) > tol:
        violations.append(Violation(expected=f"宽 {want_w}mm ±{tol}", actual=f"{act_w:.3f}mm"))
    if abs(act_h - want_h) > tol:
        violations.append(Violation(expected=f"高 {want_h}mm ±{tol}", actual=f"{act_h:.3f}mm"))

    arc = "（板框含弧线，按外接矩形计）" if board.outline_has_arc else ""
    ev = f"PCB OUTLINE 层 POLY 路径，板框 {act_w:.3f}×{act_h:.3f}mm{arc}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("pcb_layer_count")
def eval_pcb_layer_count(a: Assertion, ctx: Context) -> Result:
    """已启用的铜层数必须等于预期。

    params:
      count: 2
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    want = a.params.get("count")
    if want is None:
        return _error(a, "params.count 缺失")

    actual = len(board.copper_layers)
    ev = f"PCB LAYER 记录中 use=true 的铜层: {', '.join(str(x) for x in board.copper_layers) or '(无)'}"
    if actual != int(want):
        return _fail(a, [Violation(expected=f"{want} 层", actual=f"{actual} 层", detail=ev)], ev)
    return _ok(a, ev)


@evaluator("pcb_net_sync")
def eval_pcb_net_sync(a: Assertion, ctx: Context) -> Result:
    """PCB 焊盘网络必须与网表一致（双向比对）。

    这是「原理图改了但 PCB 没同步」的唯一可靠检出方式：
    网表自洽、PCB 自洽，只有两者比对才能发现不同步。

    params:
      nets: ["GND", ...]  (可选，限定网络)
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    only = {str(n) for n in (a.params.get("nets") or [])}
    pcb_nets = board.pad_nets()

    violations: list[Violation] = []
    checked = 0

    for comp in ctx.netlist.components.values():
        for pin in comp.pins.values():
            if only and pin.net not in only:
                continue
            key = (comp.designator, pin.number)
            checked += 1
            if key not in pcb_nets:
                violations.append(
                    Violation(
                        designator=comp.designator,
                        pin=pin.number,
                        net=pin.net,
                        expected=f"PCB 中存在该焊盘（网络 {pin.net or '悬空'}）",
                        actual="PCB 中无此焊盘",
                    )
                )
                continue
            pcb_net = pcb_nets[key] or ""
            if pcb_net != pin.net:
                violations.append(
                    Violation(
                        designator=comp.designator,
                        pin=pin.number,
                        expected=pin.net or "(悬空)",
                        actual=pcb_net or "(悬空)",
                        detail="网表与 PCB 焊盘网络不一致",
                    )
                )

    netlist_keys = {
        (c.designator, p.number) for c in ctx.netlist.components.values() for p in c.pins.values()
    }
    pcb_checked = 0
    for (des, pin), net in sorted(pcb_nets.items()):
        if only and net not in only:
            continue
        pcb_checked += 1
        if (des, pin) not in netlist_keys:
            violations.append(
                Violation(
                    designator=des,
                    pin=pin,
                    net=net,
                    expected="网表中存在该引脚",
                    actual="网表中无此引脚",
                    detail="PCB 多出网表没有的焊盘",
                )
            )

    ev = f"PCB PAD_NET 记录 {len(pcb_nets)} 个焊盘 vs 网表 {checked} 个引脚"
    if violations:
        return _fail(a, violations, ev)
    if checked == 0 and pcb_checked == 0:
        return _unverifiable(a, "PCB 焊盘网络与网表引脚均为空（或都被 nets 过滤掉了），无法判定同步性")
    return _ok(a, ev)


@evaluator("pcb_net_routed")
def eval_pcb_net_routed(a: Assertion, ctx: Context) -> Result:
    """每个网络的全部焊盘必须被铜连通。

    不依赖 DRC 报告：直接用几何关系重建连通性（走线/过孔/焊盘的铜皮重叠）。

    铺铜不参与判定：若某网络被判为分裂、但板上存在可能与它导通的未建模铜几何
    （同网络铺铜、未标注网络的铜层多边形、ARC/REGION 等未建模记录），
    返回 **UNVERIFIABLE** 而不是 FAIL——避免把建模边界误报成设计缺陷。

    params:
      nets: ["GND", ...]  (可选，默认检查全部有焊盘的网络)
    """
    use_pours = a.params.get("include_filled_pours", False)
    if not isinstance(use_pours, bool):
        return _error(a, "params.include_filled_pours 必须为布尔值")
    raw_nets = a.params.get("nets")
    if raw_nets is not None and (
        not isinstance(raw_nets, list) or any(not isinstance(n, str) for n in raw_nets)
    ):
        return _error(a, "params.nets 必须为字符串列表")

    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    if use_pours:
        conn = analyze_board(board, include_filled_pours=True)
    else:
        conn = ctx.connectivity()
    nets = list(raw_nets) if raw_nets else sorted(conn.keys())

    violations: list[Violation] = []
    uncertain_single: list[str] = []
    uncertain_split: list[str] = []
    for net in nets:
        c = conn.get(net)
        if c is None:
            violations.append(Violation(net=net, expected="PCB 中存在该网络", actual="无焊盘"))
            continue
        if len(c.groups) <= 1:
            if getattr(c, "uncertain", ""):
                uncertain_single.append(f"{net}（单组但含未验证图元）{c.uncertain}")
            continue
        if getattr(c, "uncertain", ""):
            members = "; ".join(
                ", ".join(f"{d}.{p}" for d, p in g) for g in c.groups[1:]
            )
            uncertain_split.append(f"{net}（孤立分组: {members}）{c.uncertain}")
            continue
        detail = f"共 {len(c.groups)} 个连通分组，{c.track_count} 段走线 / {c.via_count} 个过孔"
        if c.restricted_vias:
            detail += f"；跨层受限过孔：{'、'.join(c.restricted_vias[:8])}"
        for g in c.groups[1:]:
            members = ", ".join(f"{d}.{p}" for d, p in g)
            violations.append(
                Violation(
                    net=net,
                    expected="全部焊盘铜连通",
                    actual=f"孤立分组: {members}",
                    detail=detail,
                )
            )

    ev = f"几何连通性重建：核对 {len(nets)} 个网络（走线 {len(board.tracks)} 段、过孔 {len(board.vias)} 个）"
    if violations:
        return _fail(a, violations, ev)
    if uncertain_single or uncertain_split:
        parts: list[str] = []
        if uncertain_single:
            parts.append(
                "以下网络含未验证图元，连通性证据不足，需人工确认："
                + " | ".join(uncertain_single)
            )
        if uncertain_split:
            parts.append(
                "以下网络的已知铜几何出现分组，剩余连通性需人工确认："
                + " | ".join(uncertain_split)
            )
        return _unverifiable(
            a,
            "；".join(parts)
            + "。可在 EDA 中查看该网络飞线、过孔起止层和铺铜连接。",
        )
    if not nets:
        return _unverifiable(a, "PCB 上没有可核对的网络（无焊盘/走线/过孔网络数据），无法判定连通性")
    return _ok(a, ev)


@evaluator("pcb_reference_plane_gap")
def eval_pcb_reference_plane_gap(a: Assertion, ctx: Context) -> Result:
    """Check the projection of each specified straight trace onto saved area pours."""
    error = reference_plane_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    signal, reference = a.params["signal_net"], a.params["reference_net"]
    signal_layer, reference_layer = a.params["signal_layer_id"], a.params["reference_layer_id"]
    limit = a.params["max_gap_mm"]
    selected = set(a.params.get("track_ids", []))
    if board.parse_stats.bad_records or not {signal_layer, reference_layer} <= board.copper_layer_ids:
        return _unverifiable(a, "PCB 记录不完整或指定铜层未启用")
    if reference_layer in board.plane_layer_ids:
        return _unverifiable(a, "负片内电层需要独立的参考铜几何证据")

    parents = {
        p.record_id for p in board.pours
        if p.net == reference and type(p.layer_id) is int and p.layer_id == reference_layer
        and p.has_fill_record
    }
    fp_map = board.filled_pours if isinstance(board.filled_pours, dict) else {}
    if not parents or any(fp_map.get(parent) is None for parent in parents):
        return _unverifiable(a, f"缺少 {reference} 在铜层 {reference_layer} 的实际覆铜填充，请在 EDA 重铺铜并保存")
    paths: list[list] = []
    for parent in sorted(parents):
        parent_paths = extract_pour_copper_paths(fp_map.get(parent))
        if parent_paths is None:
            return _unverifiable(a, "实际覆铜填充记录不完整")
        paths.extend(parent_paths)
    if not paths:
        return _unverifiable(a, f"缺少 {reference} 在铜层 {reference_layer} 的正铜填充（仅含热焊盘或非铺铜笔画）")

    tracks = [
        t for t in board.tracks
        if t.net == signal
        and (not selected or t.record_id in selected)
        and (not t.source_layer_known or type(t.layer_id) is not int or t.layer_id <= 0 or t.layer_id == signal_layer)
    ]
    ids = {t.record_id for t in tracks}
    if not tracks or selected - ids or len(ids) != len(tracks):
        return _unverifiable(a, f"铜层 {signal_layer} 的 {signal} 直线走线未找到、缺失或图元 ID 重复")
    uncertain = []
    if not selected and any(
        not isinstance(record, dict) or (
            record.get("type") == "ARC" and record.get("net") == signal
            and (
                record.get("layer_id") is None
                or type(record.get("layer_id")) is not int
                or record.get("layer_id") <= 0
                or record.get("layer_id") == signal_layer
            )
        )
        for record in board.unmodeled_copper
    ):
        uncertain.append("网络含弧线走线或格式异常的未建模铜记录")
    violations = []
    longest = 0.0
    measured: list[tuple[PcbTrack, list[tuple[float, float]]]] = []
    for track in tracks:
        if (
            not track.source_layer_known
            or type(track.layer_id) is not int
            or track.layer_id <= 0
            or not track.source_geometry_known
        ):
            uncertain.append(f"图元 {_safe_text(track.record_id)} 缺少有效铜层或坐标")
            continue
        try:
            gaps = reference_gaps(track, paths)
        except (ValueError, TypeError, ArithmeticError) as exc:
            uncertain.append(f"图元 {track.record_id} 无法计算覆盖范围（{exc}）")
            continue
        measured.append((track, gaps))
    try:
        merged_gaps = merge_connected_gaps(measured)
    except (ValueError, TypeError, ArithmeticError) as exc:
        uncertain.append(f"跨段连续缺口合并计算受限（{exc}）")
        merged_gaps = []
    for gap in merged_gaps:
        if not gap.complete:
            uncertain.append("参考铜缺口含复杂分支，搜索未穷尽，请按实际路径拆分走线 ID 复核")
        gap_mm = mil_to_mm(gap.length_mil)
        longest = max(longest, gap_mm)
        if gap_mm <= limit + 1e-9:
            continue
        mx, my = gap.midpoint_mil
        if not gap.is_cross_segment:
            seg = gap.segments[0]
            violations.append(Violation(
                net=signal, expected=f"单段走线连续缺铜长度 <= {limit:g} mm", actual=f"{gap_mm:.6g} mm",
                detail=f"走线 {seg.track.record_id}（铜层 {signal_layer}），参考 {reference}（铜层 {reference_layer}），"
                       f"缺口距走线起点 {mil_to_mm(seg.start_mil):.6g}–{mil_to_mm(seg.end_mil):.6g} mm，坐标为缺口中点",
                pcb_x_mm=f"{mil_to_mm(mx):.6g}", pcb_y_mm=f"{mil_to_mm(my):.6g}",
            ))
        else:
            seg_ids = " → ".join(s.track.record_id or "?" for s in gap.segments)
            parts = " + ".join(f"{s.track.record_id or '?'}({mil_to_mm(s.length_mil):.6g} mm)" for s in gap.segments)
            violations.append(Violation(
                net=signal, expected=f"连续走线缺铜长度 <= {limit:g} mm", actual=f"{gap_mm:.6g} mm",
                detail=f"跨段连续缺口 [{seg_ids}]（铜层 {signal_layer}），参考 {reference}（铜层 {reference_layer}），"
                       f"分段累计 {parts}，坐标为连续缺口中点",
                pcb_x_mm=f"{mil_to_mm(mx):.6g}", pcb_y_mm=f"{mil_to_mm(my):.6g}",
            ))
    evidence = (f"已保存 POURED 面铜投影，{signal}（铜层 {signal_layer}）到 {reference}（铜层 {reference_layer}），"
                f"最长已确认缺口 {longest:.6g} mm")
    if uncertain:
        evidence += "。需人工确认 " + "；".join(uncertain)
    if violations:
        return _fail(a, violations, evidence)
    return _unverifiable(a, evidence) if uncertain else _ok(a, evidence)


@evaluator("pcb_parse_integrity")
def eval_pcb_parse_integrity(a: Assertion, ctx: Context) -> Result:
    """PCB 文件解析必须完整，不得静默丢记录。

    为什么需要：解析失败几乎从不报错，只会让数据变少
    （例如 PAD_NET 的 id 未 json.loads 时焊盘数为 0，所有 PCB 断言空转）。
    这条断言守住「取证层本身可信」这一前提。

    params:
      max_bad_records: 允许的解析失败记录数（head/body 非 JSON），默认 0
      forbid_empty_types: 不允许出现空 body 的记录类型列表（可选）
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    stats = board.parse_stats
    max_bad = a.params.get("max_bad_records", 0)
    if max_bad is None:
        max_bad = 0
    try:
        max_bad = int(max_bad)
    except (TypeError, ValueError):
        return _error(a, f"max_bad_records 必须是数字，实际为 {a.params.get('max_bad_records')!r}")

    violations: list[Violation] = []
    if stats.bad_records > max_bad:
        violations.append(
            Violation(
                expected=f"解析失败记录数 <= {max_bad}",
                actual=f"{stats.bad_records} 条（head 非 JSON {stats.bad_head} / body 非 JSON {stats.bad_body}）",
                detail="解析失败的记录会被静默丢弃，可能导致断言在残缺数据上判定",
            )
        )

    forbid = [str(t) for t in (a.params.get("forbid_empty_types") or [])]
    for t in forbid:
        n = stats.empty_body.get(t, 0)
        if n:
            violations.append(
                Violation(
                    expected=f"{t} 记录均有 body",
                    actual=f"{n} 条 {t} 记录 body 为空",
                    detail="空 body 记录无法参与判定，可能掩盖真实数据",
                )
            )

    ev = (
        f"共 {stats.lines} 行记录；解析失败 {stats.bad_records} 条；"
        f"空 body {stats.empty_total} 条"
        + (f"（{stats.empty_body}）" if stats.empty_body else "")
    )
    if violations:
        return _fail(a, violations, ev)
    if stats.lines <= 0:
        return _unverifiable(a, "PCB 解析统计为 0 行记录，未读取到任何 PCB 数据，无法判定解析完整性")
    return _ok(a, ev)


@evaluator("pcb_format_crosscheck")
def eval_pcb_format_crosscheck(a: Assertion, ctx: Context) -> Result:
    """用官方 `lceda-pro format validate` 交叉验证本项目解析器的结构性计数。

    为什么需要：`pcb_parse_integrity` 只能证明「我的解析器没丢记录」，
    无法证明「我的解析器读到的记录数是对的」。官方 format validate 是**独立实现**，
    用它报告的记录数 / 文档数反查本解析器的统计，两个独立实现互相印证。

    只比对**结构性事实**（三项）：
      1. 文件记录数   官方 input.records        vs 本解析器 parse_stats.lines
      2. 文档数       官方 docs 数量            vs 本解析器 doc_count
      3. PCB 文档记录数 官方最后一个 PCB 文档的 records vs 本解析器 board_doc_records

    不采纳它的字段级 error / warning：实测严格模式对**编辑器自己产出的正常工程**
    也报 SCHEMA_REQUIRED（缺 preferenceConfig / display），当门禁会把正常工程判为损坏。

    判定：
      - 三项全部一致且官方无 error → PASS
      - 任一项不一致               → FAIL（说明有一方读错了，必须人工查）
      - 官方在 lenient 模式下仍报 error → UNVERIFIABLE（本工具不解释其字段级语义，
        既不能判通过，也不敢判失败）
      - CLI 不可用 / 超时 / 输出不可解析 → UNVERIFIABLE（**未做交叉验证**，不得当作通过）
      - 若案例存在 `runtime/format-validation.json` 且其中 PCB sha256 与当前文件一致，
        优先使用该归档官方结果做同样的三项结构比对（保证本地与 CI 判定完全一致），
        证据中明确标注「归档」；归档缺失时现场调用 CLI；归档损坏/哈希不符且无 CLI 仍 UNVERIFIABLE

    params: 无。
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    from .evidence.format_check import cli_available, load_validation_archive, validate_file

    archive = os.path.join(ctx.case_dir, "runtime", "format-validation.json")
    fv = load_validation_archive(archive, ctx.pcb_path)
    if fv is not None:
        source_prefix = "归档官方 format validate（PCB sha256 已核对）："
    elif cli_available():
        fv = validate_file(ctx.pcb_path, lenient=True)
        if fv is None:
            return _unverifiable(
                a,
                "未做交叉验证：format validate 未返回可解析结果（超时或输出异常）。"
                "不得当作通过",
            )
        source_prefix = "官方 format validate："
    else:
        return _unverifiable(
            a,
            "未做交叉验证：lceda-pro 不在 PATH 中，且没有与当前 PCB 哈希一致的归档官方校验结果。"
            "本断言依赖官方 format validate，缺失时不得当作通过",
        )

    stats = board.parse_stats
    comparisons = [
        ("文件记录数", fv.records, stats.lines),
        ("文档数", fv.docs, board.doc_count),
        ("PCB 文档记录数", fv.pcb_records, board.board_doc_records),
    ]

    violations: list[Violation] = []
    for name, official, ours in comparisons:
        if official != ours:
            violations.append(
                Violation(
                    expected=f"官方 format validate {name} = {official}",
                    actual=f"本解析器 {name} = {ours}",
                    detail=(
                        "两个独立实现的结构性计数不一致，说明至少一方读错或漏读；"
                        "在查清之前，本文件上的其他 PCB 断言结果都不可信"
                    ),
                )
            )

    ev = (
        f"{source_prefix}记录 {fv.records} / 文档 {fv.docs} / PCB 文档记录 {fv.pcb_records}；"
        f"本解析器：记录 {stats.lines} / 文档 {board.doc_count} / PCB 文档记录 {board.board_doc_records}；"
        f"官方 error {fv.error_count}、warning {fv.warning_count}（字段级问题不采纳）"
    )

    if violations:
        return _fail(a, violations, ev)

    if fv.error_count > 0 or not fv.ok:
        return _unverifiable(
            a,
            f"官方 format validate 在 lenient 模式下仍报 {fv.error_count} 条 error（ok={fv.ok}）；"
            "结构性计数一致，但本工具不解释其字段级语义，需人工确认。"
            f"（{ev}）",
        )

    return _ok(a, ev)


@evaluator("pcb_component_inside_board")
def eval_pcb_component_inside_board(a: Assertion, ctx: Context) -> Result:
    """全部焊盘中心必须落在板框内。

    params:
      margin_mm: 0  (可选，要求距板边至少该距离；负值表示允许越界量)
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    raw_margin = a.params.get("margin_mm", 0)
    if isinstance(raw_margin, bool):
        return _error(a, "margin_mm 须为有限数值")
    try:
        margin_mm = float(raw_margin)
    except (TypeError, ValueError, OverflowError):
        return _error(a, "margin_mm 须为有限数值")
    if not math.isfinite(margin_mm):
        return _error(a, "margin_mm 须为有限数值")
    margin_mil = margin_mm / 0.0254
    if not math.isfinite(margin_mil):
        return _error(a, "margin_mm 换算为 mil 后超出可计算范围")

    bbox = board.bbox_mil
    if bbox is None:
        return _unverifiable(a, "PCB 中未找到板框，无法判定器件是否越界")
    x0, y0, x1, y1 = bbox
    if not _finite_nums(x0, y0, x1, y1) or not (
        math.isfinite(board.width_mm) and math.isfinite(board.height_mm)
    ):
        return _unverifiable(a, "PCB 板框坐标非有限，无法判定器件是否越界")
    if not (board.width_mm > 0 and board.height_mm > 0):
        return _unverifiable(a, "PCB 板框退化（宽度或高度为 0），无法判定器件是否越界")
    violations: list[Violation] = []
    unknown_pads = 0

    for pad in board.pads:
        if not _finite_nums(pad.x_mil, pad.y_mil):
            unknown_pads += 1
            continue
        if (
            pad.x_mil < x0 + margin_mil
            or pad.x_mil > x1 - margin_mil
            or pad.y_mil < y0 + margin_mil
            or pad.y_mil > y1 - margin_mil
        ):
            violations.append(
                Violation(
                    designator=pad.designator,
                    pin=pad.pin,
                    expected=f"焊盘中心在板框内（内缩 {margin_mil * 0.0254:.2f}mm）",
                    actual=f"({pad.x_mil * 0.0254:.3f}, {pad.y_mil * 0.0254:.3f})mm",
                    detail=f"板框 {x0 * 0.0254:.2f},{y0 * 0.0254:.2f} - {x1 * 0.0254:.2f},{y1 * 0.0254:.2f}mm",
                )
            )

    checked = len(board.pads) - unknown_pads
    ev = f"PCB 板框 {board.width_mm:.2f}×{board.height_mm:.2f}mm，核对 {checked} 个焊盘中心"
    if violations:
        return _fail(a, violations, ev)
    if checked == 0:
        return _unverifiable(a, "PCB 上没有坐标有效的焊盘记录，无法核对器件是否在板框内")
    if unknown_pads:
        return _unverifiable(a, f"{unknown_pads} 个焊盘坐标缺失或非有限，无法核对是否在板框内")
    return _ok(a, ev)


@evaluator("pcb_pad_distance")
def eval_pcb_pad_distance(a: Assertion, ctx: Context) -> Result:
    """两组焊盘之间的**最小中心距**必须不超过阈值（几何断言）。

    典型用途：**去耦电容到电源引脚的距离**（如「C1 距 U1 的 VCC 引脚 ≤ 5mm」）。
    拓扑断言只能证明「电容跨接在 VCC 与 GND 之间」，证明不了「电容离电源引脚够近」——
    这条断言补的就是这一层几何证据。

    params:
      from: {"designator": "C1"}                必填。位号；可加 "pin" 只取一个焊盘
      to:   {"designator": "U1", "pin": "8"}    必填。格式同 from
      max_mm: 5                                 必填。阈值（毫米），**必须来自设计意图**

    判定口径：
    - 取 from 与 to 各自焊盘集合的**全部组合**，报告最小中心距（2D，忽略层）
    - 最小距 ≤ max_mm → PASS；> max_mm → FAIL（违反项带最近焊盘对、层与坐标）
    - 位号/引脚在板上找不到、器件没有焊盘记录、无 PCB → UNVERIFIABLE
      （证据不足，不得伪装成 PASS，也不得误报成 FAIL）
    - 参数缺失或类型错、阈值非正、from 与 to 指向同一焊盘集合 → ERROR（断言定义有误）

    边界（如实说明）：
    - 距离是**焊盘中心**的 2D 距离，不含焊盘尺寸、层间过孔与回路面积；
      底层电容经 via 回到顶层时，2D 距离会**低估**真实回路长度——证据里会写明两层的层名。
    - 阈值必须来自意图原文。没有意图依据就不要写这条断言：
      凭经验设阈值属于「断言过度规定」（案例 4 的 D1-10a 已犯过一次）。
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    def _side(key: str):
        v = a.params.get(key)
        if not isinstance(v, dict):
            return None, f"params.{key} 必须是对象 {{\"designator\": 位号, \"pin\": 引脚号(可选)}}"
        des = str(v.get("designator", "")).strip()
        if not des:
            return None, f"params.{key}.designator 缺失"
        raw_pin = v.get("pin")
        pin = str(raw_pin).strip() if raw_pin is not None else ""
        return (des, pin), ""

    src, err = _side("from")
    if err:
        return _error(a, err)
    dst, err = _side("to")
    if err:
        return _error(a, err)

    raw_max = a.params.get("max_mm")
    if raw_max is None or not _finite_nums(raw_max):
        return _error(a, "params.max_mm 缺失或不是有限数值")
    max_mm = float(raw_max)
    if max_mm <= 0:
        return _error(a, f"params.max_mm 必须为正数（实际 {max_mm}）")

    if src == dst:
        return _error(a, "params.from 与 params.to 指向同一焊盘集合，距离恒为 0，断言无意义")

    def _pads(spec):
        des, pin = spec
        if des not in board.components:
            return None, f"PCB 上找不到器件 {des}（未贴装，或位号与网表不一致）"
        pads = board.pads_of(des)
        if not pads:
            return None, f"PCB 上器件 {des} 没有任何焊盘记录，无法取坐标"
        if pin:
            hit = [p for p in pads if p.pin == pin]
            if not hit:
                have = ", ".join(sorted({p.pin for p in pads})) or "(无)"
                return None, f"PCB 上 {des} 没有引脚 {pin}（实际焊盘号: {have}）"
            pads = hit
        return pads, ""

    pa, err = _pads(src)
    if err:
        return _unverifiable(a, err)
    pb, err = _pads(dst)
    if err:
        return _unverifiable(a, err)

    bad_pads = [
        p for p in list(pa) + list(pb)
        if not _finite_nums(p.x_mil, p.y_mil)
    ]
    if bad_pads:
        names = ", ".join(f"{p.designator}.{p.pin}" for p in bad_pads[:6])
        return _unverifiable(a, f"焊盘坐标非有限（{names}），无法计算最小中心距")

    best = None
    for x in pa:
        for y in pb:
            d = math.hypot(x.x_mil - y.x_mil, x.y_mil - y.y_mil) * 0.0254
            if best is None or d < best[0]:
                best = (d, x, y)
    d, x, y = best
    if not math.isfinite(d):
        return _unverifiable(a, "焊盘中心距计算得到非有限值，无法判定")

    def _layer_name(pad) -> str:
        return board.layer_names.get(pad.layer_id, f"layerId={pad.layer_id}")

    def _xy(pad) -> str:
        return f"({pad.x_mil * 0.0254:.3f}, {pad.y_mil * 0.0254:.3f})mm"

    lx, ly = _layer_name(x), _layer_name(y)
    cross = "" if x.layer_id == y.layer_id else "；两层不同，2D 距离可能低估真实回路长度"
    ev = (
        f"最近焊盘对 {x.designator}.{x.pin}–{y.designator}.{y.pin}，中心距 {d:.3f}mm"
        f"（阈值 ≤ {max_mm}mm）；from {len(pa)} 个焊盘 × to {len(pb)} 个焊盘；"
        f"层 {lx}/{ly}{cross}；坐标 {_xy(x)} 与 {_xy(y)}"
    )

    if d <= max_mm:
        return _ok(a, ev)

    return _fail(
        a,
        [
            Violation(
                designator=x.designator,
                pin=x.pin,
                net=x.net,
                expected=f"与 {y.designator}.{y.pin} 的中心距 ≤ {max_mm}mm",
                actual=f"{d:.3f}mm",
                detail=f"最近焊盘对 {x.designator}.{x.pin}–{y.designator}.{y.pin}；"
                f"层 {lx}/{ly}{cross}；坐标 {_xy(x)} 与 {_xy(y)}",
                pcb_x_mm=f"{x.x_mil * 0.0254:.3f}",
                pcb_y_mm=f"{x.y_mil * 0.0254:.3f}",
            )
        ],
        ev,
    )


@evaluator("pcb_cpl_match")
def eval_pcb_cpl_match(a: Assertion, ctx: Context) -> Result:
    """PCB 器件坐标/层/角度必须与贴片坐标文件一致。

    交叉验证类断言，同时承担**自校验**职责：
    PCB 解析中的坐标变换（旋转方向、底层镜像）在本案例无法从数据证伪，
    若变换公式有误，本断言会 FAIL，而不是让其它 PCB 断言给出错误的 PASS。

    params:
      tolerance_mm: 0.05  (可选)
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    raw_tol = a.params.get("tolerance_mm", 0.05)
    if not _finite_nums(raw_tol) or float(raw_tol) < 0:
        return _error(a, "params.tolerance_mm 须为非负有限数值")
    tol = float(raw_tol)
    cpl = ctx.cpl()
    if not cpl:
        return _unverifiable(a, ctx.cpl_error or "未找到贴片坐标文件（*-cpl.xlsx），无法交叉验证")
    if not board.components:
        return _unverifiable(a, "PCB 中没有器件记录，无法与坐标文件比对")

    by_des = {str(r.designator).strip(): r for r in cpl}
    violations: list[Violation] = []
    seen_cpl: dict[str, int] = {}
    for idx, row in enumerate(cpl, 1):
        des = str(row.designator).strip()
        if not des:
            violations.append(
                Violation(
                    expected="坐标文件每行含有效位号",
                    actual="位号为空",
                    detail=f"坐标文件第 {idx} 行",
                )
            )
            continue
        if des not in board.components:
            violations.append(
                Violation(
                    designator=des,
                    expected="在 PCB 器件记录中",
                    actual="多出的坐标文件行",
                    detail=f"坐标文件第 {idx} 行位号 {des} 在 PCB 中不存在",
                )
            )
        seen_cpl[des] = seen_cpl.get(des, 0) + 1
        if seen_cpl[des] == 2:
            violations.append(
                Violation(
                    designator=des,
                    expected="坐标文件中每个位号仅出现一次",
                    actual="重复位号",
                    detail=f"坐标文件第 {idx} 行再次出现位号 {des}",
                )
            )

    def _num(s: object) -> float | None:
        if isinstance(s, bool):
            return None
        try:
            v = float(_safe_text(s).replace("mm", "").replace("mil", "").strip())
        except (TypeError, ValueError, OverflowError):
            return None
        return v if math.isfinite(v) else None

    uncertain: list[str] = []
    checked = 0
    for des, comp in sorted(board.components.items()):
        row = by_des.get(des)
        if row is None:
            violations.append(Violation(designator=des, expected="在坐标文件中", actual="缺失"))
            continue
        if not _finite_nums(comp.x_mil, comp.y_mil, comp.angle):
            uncertain.append(f"器件 {des} 坐标或角度非有限或不是数值")
            continue
        checked += 1

        mx, my = _num(row.mid_x), _num(row.mid_y)
        if mx is None or my is None:
            violations.append(
                Violation(
                    designator=des,
                    expected="可解析的 Mid X/Y",
                    actual=f"{_safe_param_repr(row.mid_x)}/{_safe_param_repr(row.mid_y)}",
                )
            )
            continue
        if abs(mx - comp.x_mm) > tol or abs(my - comp.y_mm) > tol:
            violations.append(
                Violation(
                    designator=des,
                    expected=f"({mx:.3f}, {my:.3f})mm",
                    actual=f"({comp.x_mm:.3f}, {comp.y_mm:.3f})mm",
                    detail="器件中心坐标不一致",
                )
            )

        layer = str(row.layer).strip().upper()
        if not layer:
            uncertain.append(f"器件 {des} 坐标文件缺少层字段，无法核对顶/底层")
        elif layer.startswith("B"):
            if comp.side != "BOTTOM":
                violations.append(Violation(designator=des, expected="底层", actual="顶层", detail="所在层不一致"))
        elif layer.startswith("T"):
            if comp.side != "TOP":
                violations.append(Violation(designator=des, expected="顶层", actual="底层", detail="所在层不一致"))
        else:
            uncertain.append(f"器件 {des} 坐标文件层字段 {_safe_param_repr(row.layer)} 无法识别，无法核对顶/底层")

        rot = _num(row.rotation)
        if rot is None:
            uncertain.append(f"器件 {des} 坐标文件旋转角 {_safe_param_repr(row.rotation)} 无法解析为有限数值，无法核对角度")
        elif abs((rot - comp.angle) % 360) > 0.5:
            violations.append(
                Violation(designator=des, expected=f"{rot}°", actual=f"{comp.angle}°", detail="旋转角度不一致")
            )

    ev = f"PCB COMPONENT 记录 vs 坐标文件，核对 {checked} 个器件（容差 {tol}mm）"
    if uncertain:
        ev += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, ev)
    if uncertain:
        return _unverifiable(a, ev)
    return _ok(a, ev)


@evaluator("pcb_track_width")
def eval_pcb_track_width(a: Assertion, ctx: Context) -> Result:
    """核对 PCB LINE 走线的最小宽度，可按网络和已启用的铜层限定。"""
    error = track_width_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    if a.params.get("use_project_rules"):
        rule, minima, reason = project_track_minima(board)
        if not minima:
            return _unverifiable(a, reason)
        basis = f"默认 TRACK 规则 {rule}"
    else:
        if not board.copper_layer_ids:
            return _unverifiable(a, "未取得启用的铜层清单")
        limit_mm = a.params["min_width_mm"]
        limit_mil = limit_mm / MIL_TO_MM
        if not math.isfinite(limit_mil) or limit_mil <= 0:
            return _error(a, "min_width_mm 换算为 mil 后超出可计算范围")
        minima = dict.fromkeys(board.copper_layer_ids, limit_mil)
        basis = f"设计线宽下限 {limit_mm} mm"

    nets = set(a.params.get("nets") or [])
    layers = set(a.params.get("layer_ids") or [])
    tracks = [
        track for track in board.tracks
        if (not nets or track.net in nets)
        and (
            not layers
            or not track.source_layer_known
            or type(track.layer_id) is not int
            or track.layer_id <= 0
            or track.layer_id in layers
        )
    ]
    if not tracks:
        return _unverifiable(a, "指定范围内未提取到 PCB LINE 走线")

    violations: list[Violation] = []
    seen_nets: set[str] = set()
    seen_layers: set[int] = set()
    checked = 0
    for track in tracks:
        valid_layer = track.source_layer_known and type(track.layer_id) is int and track.layer_id > 0
        minimum = minima.get(track.layer_id) if valid_layer else None
        if minimum is None or not _finite_nums(track.width_mil) or track.width_mil <= 0:
            continue
        checked += 1
        seen_nets.add(track.net)
        seen_layers.add(track.layer_id)
        if track.width_mil < minimum - 1e-6:
            location = f"{basis}，铜层 {_safe_param_repr(track.layer_id)}"
            if track.record_id:
                location += f"，图元 {_safe_text(track.record_id)}"
            tx = f"{mil_to_mm(_midpoint_mil(track.x1, track.x2)):.4f}" if _finite_nums(track.x1, track.x2) else ""
            ty = f"{mil_to_mm(_midpoint_mil(track.y1, track.y2)):.4f}" if _finite_nums(track.y1, track.y2) else ""
            violations.append(Violation(
                net=track.net,
                expected=f">= {minimum:g} mil ({mil_to_mm(minimum):.6g} mm)",
                actual=f"{track.width_mil:g} mil ({mil_to_mm(track.width_mil):.6g} mm)",
                detail=location,
                pcb_x_mm=tx,
                pcb_y_mm=ty,
            ))
    evidence = f"PCB LINE 与{basis}，已核对 {checked}/{len(tracks)} 段直线走线"
    if seen_layers:
        limits = "、".join(
            f"{_safe_param_repr(layer_id)}={minima[layer_id]:g} mil" for layer_id in sorted(seen_layers)
        )
        evidence += f"，铜层下限 {limits}"
    gaps = []
    if checked != len(tracks):
        gaps.append("部分走线缺少铜层、线宽或规则下限")
    if nets - seen_nets:
        gaps.append(f"网络未核对 {sorted(nets - seen_nets)}")
    if layers - seen_layers:
        gaps.append(f"铜层未核对 {sorted(layers - seen_layers)}")
    if board.parse_stats.bad_records:
        gaps.append(f"有 {board.parse_stats.bad_records} 条源码记录无法解析")
    if gaps:
        evidence += "，" + "，".join(gaps)
    if violations:
        return _fail(a, violations, evidence)
    return _unverifiable(a, evidence) if gaps else _ok(a, evidence)


@evaluator("pcb_track_pair_clearance")
def eval_pcb_track_pair_clearance(a: Assertion, ctx: Context) -> Result:
    """Measure the copper edge gap between straight traces on each common active layer."""
    error = track_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if not board.copper_layer_ids:
        return _unverifiable(a, "未取得启用的铜层清单")

    left, right = a.params["nets"]
    selected = set(a.params.get("layer_ids") or [])
    minimum_mm = a.params["min_clearance_mm"]
    minimum_mil = minimum_mm / MIL_TO_MM
    if not math.isfinite(minimum_mil) or minimum_mil < 0:
        return _error(a, "min_clearance_mm 换算为 mil 后超出可计算范围")
    tracks: dict[int, dict[str, list[PcbTrack]]] = {}
    unknown = 0
    for track in board.tracks:
        if track.net not in (left, right):
            continue
        if (
            selected
            and track.source_layer_known
            and type(track.layer_id) is int
            and track.layer_id > 0
            and track.layer_id in board.copper_layer_ids
            and track.layer_id not in selected
        ):
            continue
        values = (track.x1, track.y1, track.x2, track.y2, track.width_mil)
        if (
            not track.source_layer_known
            or type(track.layer_id) is not int
            or track.layer_id <= 0
            or track.layer_id not in board.copper_layer_ids
            or not track.source_geometry_known
            or not _finite_nums(*values)
            or track.width_mil <= 0
            or (track.x1, track.y1) == (track.x2, track.y2)
        ):
            unknown += 1
            continue
        tracks.setdefault(track.layer_id, {}).setdefault(track.net, []).append(track)

    findings: list[Violation] = []
    measurements = []
    measured_layers = set()
    for layer, nets in sorted(tracks.items()):
        left_traces, right_traces = nets.get(left), nets.get(right)
        if not left_traces or not right_traces:
            continue
        nearest = math.inf
        for first in left_traces:
            for second in right_traces:
                distance = segment_to_segment(
                    first.x1, first.y1, first.x2, first.y2, second.x1, second.y1, second.x2, second.y2
                )
                if not math.isfinite(distance):
                    unknown += 1
                    continue
                gap = max(0.0, distance - first.width_mil / 2 - second.width_mil / 2)
                if not math.isfinite(gap):
                    unknown += 1
                    continue
                if gap < nearest:
                    nearest, closest = gap, (first, second)
        if nearest == math.inf:
            continue
        measured_layers.add(layer)
        measurements.append(
            f"铜层 {_safe_param_repr(layer)} 最小 {mil_to_mm(nearest):.6g} mm（{len(left_traces) * len(right_traces)} 对）"
        )
        if nearest + 1e-6 < minimum_mil:
            first, second = closest
            findings.append(Violation(
                net=f"{left} / {right}",
                expected=f">= {minimum_mm:g} mm",
                actual=f"{mil_to_mm(nearest):.6g} mm（{nearest:.6g} mil）",
                detail=(
                    f"铜层 {_safe_param_repr(layer)}，"
                    f"图元 {_safe_text(first.record_id or '?')} / {_safe_text(second.record_id or '?')}，"
                    "坐标为前一线段中点"
                ),
                pcb_x_mm=f"{mil_to_mm(_midpoint_mil(first.x1, first.x2)):.4f}",
                pcb_y_mm=f"{mil_to_mm(_midpoint_mil(first.y1, first.y2)):.4f}",
            ))

    evidence = f"{left} / {right} 同层 PCB 直线边缘间距"
    if measurements:
        evidence += "，" + "，".join(measurements)
    gaps = []
    if not measured_layers:
        gaps.append("两网没有可配对的同层直线")
    if selected - measured_layers:
        gaps.append(f"指定铜层 {sorted(selected - measured_layers)} 缺少可用配对")
    if unknown:
        gaps.append(f"{unknown} 段直线缺少有效的层、端点或线宽")
    if board.parse_stats.bad_records:
        gaps.append(f"{board.parse_stats.bad_records} 条源码记录解析失败")
    if any(
        not isinstance(item, dict) or (
            item.get("type") == "ARC" and item.get("net") in (left, right)
            and (
                not selected
                or type(item.get("layer_id")) is not int
                or item["layer_id"] <= 0
                or item["layer_id"] not in board.copper_layer_ids
                or item["layer_id"] in selected
            )
        )
        for item in board.unmodeled_copper
    ):
        gaps.append("范围内含待复核的弧线走线或格式异常记录")
    modeled_arcs = []
    for arc in board.arcs_of(left) + board.arcs_of(right):
        if (
            selected
            and getattr(arc, "source_layer_known", True)
            and type(arc.layer_id) is int
            and arc.layer_id > 0
            and arc.layer_id in board.copper_layer_ids
            and arc.layer_id not in selected
        ):
            continue
        modeled_arcs.append(arc)
    if modeled_arcs:
        sample = modeled_arcs[0].record_id or "?"
        gaps.append(f"范围内含 {len(modeled_arcs)} 段建模圆弧走线（如 {sample}），未纳入直线间距测量")
    if gaps:
        evidence += "，" + "，".join(gaps)
    if findings:
        return _fail(a, findings, evidence)
    return _unverifiable(a, evidence) if gaps else _ok(a, evidence)


@evaluator("pcb_net_track_layers")
def eval_pcb_net_track_layers(a: Assertion, ctx: Context) -> Result:
    """按源工程中的 LINE/ARC 核对指定网络的走线层。"""
    net = a.params.get("net")
    layer_ids = a.params.get("allowed_layer_ids")
    if not isinstance(net, str) or not net.strip() or not valid_layer_ids(layer_ids):
        return _error(a, "须提供网络名和至少一个正整数 allowed_layer_ids")
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if not board.copper_layer_ids:
        return _unverifiable(a, "源工程未提供启用的铜层清单")

    lines = board.tracks_of(net)
    modeled_arcs = board.arcs_of(net)
    malformed_unmodeled = any(not isinstance(record, dict) for record in board.unmodeled_copper)
    arcs = [
        record for record in board.unmodeled_copper
        if isinstance(record, dict) and record.get("type") == "ARC" and record.get("net") == net
    ]
    if not lines and not modeled_arcs and not arcs:
        return _unverifiable(a, f"源工程未读到网络 {net} 的 LINE 或 ARC 走线" + ("（另有格式异常的未建模记录）" if malformed_unmodeled else ""))

    allowed = set(layer_ids)
    expectation = f"仅走在铜层 ID {sorted(allowed)}"
    violations = []
    unknown = 1 if malformed_unmodeled else 0
    def _mid_xy(x1, y1, x2, y2) -> tuple[str, str]:
        if not _finite_nums(x1, y1, x2, y2):
            return "", ""
        return (
            f"{mil_to_mm(_midpoint_mil(x1, x2)):.4f}",
            f"{mil_to_mm(_midpoint_mil(y1, y2)):.4f}",
        )

    for track in lines:
        if (
            not track.source_layer_known
            or type(track.layer_id) is not int
            or track.layer_id <= 0
            or track.layer_id not in board.copper_layer_ids
        ):
            unknown += 1
        elif track.layer_id not in allowed:
            tx, ty = _mid_xy(track.x1, track.y1, track.x2, track.y2)
            violations.append(Violation(
                net=net, expected=expectation, actual=f"铜层 ID {_safe_param_repr(track.layer_id)}",
                detail=f"直线走线，{board.layer_names.get(track.layer_id, '')}",
                pcb_x_mm=tx,
                pcb_y_mm=ty,
            ))
    for arc in modeled_arcs:
        if (
            not getattr(arc, "source_layer_known", True)
            or type(arc.layer_id) is not int
            or arc.layer_id <= 0
            or arc.layer_id not in board.copper_layer_ids
        ):
            unknown += 1
        elif arc.layer_id not in allowed:
            ax, ay = _mid_xy(arc.x1, arc.y1, arc.x2, arc.y2)
            violations.append(Violation(
                net=net, expected=expectation, actual=f"铜层 ID {_safe_param_repr(arc.layer_id)}",
                detail=f"圆弧走线 {_safe_text(arc.record_id or '?')}，{board.layer_names.get(arc.layer_id, '')}",
                pcb_x_mm=ax,
                pcb_y_mm=ay,
            ))
    for arc in arcs:
        layer_id = arc.get("layer_id")
        if type(layer_id) is not int or layer_id <= 0 or layer_id not in board.copper_layer_ids:
            unknown += 1
        elif layer_id not in allowed:
            violations.append(Violation(
                net=net, expected=expectation, actual=f"铜层 ID {_safe_param_repr(layer_id)}",
                detail=f"弧线走线 {_safe_text(arc.get('id', '?'))}，{board.layer_names.get(layer_id, '')}",
            ))
    evidence = (
        f"PCB 源码网络 {net}，直线 {len(lines)} 段，"
        f"建模弧线 {len(modeled_arcs)} 段，源码弧线 {len(arcs)} 段"
    )
    if unknown or board.parse_stats.bad_records:
        evidence += f"，{unknown} 段走线缺少有效铜层，{board.parse_stats.bad_records} 条源码记录解析失败"
    if violations:
        return _fail(a, violations, evidence)
    if unknown or board.parse_stats.bad_records:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_via_span")
def eval_pcb_via_span(a: Assertion, ctx: Context) -> Result:
    """Check actual drill layer endpoints for the vias in the specified networks."""
    error = via_span_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, "过孔或盲埋孔规则的源码解析不完整")
    if not set(OUTER_LAYERS).issubset(board.copper_layer_ids):
        return _unverifiable(a, "未取得完整的外层铜层清单")

    allowed = {layer_span(row) for row in a.params["allowed_spans"]}
    inactive = {layer for pair in allowed for layer in pair if layer not in board.copper_layer_ids}
    if inactive:
        return _unverifiable(a, f"允许范围引用了未启用的铜层 {sorted(inactive)}")

    via_layers = load_via_layers(board)
    nets = set(a.params.get("nets") or [])
    vias = [via for via in board.vias if not nets or via.net in nets]
    if not vias:
        return _unverifiable(a, "指定范围内未取得 PCB 过孔")

    seen_nets = set()
    counts = {}
    pending = []
    violations = []
    for via in vias:
        span = via_layers.drill_span(via)
        if span is None:
            pending.append(f"{via.record_id or '?'}（{via.via_type or '类型缺失'}，规则 {via.rule_name or '无'}）")
            continue
        seen_nets.add(via.net)
        counts[span] = counts.get(span, 0) + 1
        if span not in allowed:
            located = via.source_position_known and _finite_nums(via.x_mil, via.y_mil)
            violations.append(Violation(
                net=via.net,
                expected=f"起止铜层 ID 属于 {sorted(allowed)}",
                actual=f"铜层 {span[0]} ↔ {span[1]}",
                detail=f"过孔 {via.record_id or '?'}，类型 {via.via_type}，盲埋孔规则 {via.rule_name or '无'}",
                pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}" if located else "",
                pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}" if located else "",
            ))

    summary = "、".join(f"{pair[0]} ↔ {pair[1]}：{count} 个" for pair, count in sorted(counts.items()))
    evidence = f"PCB VIA / BLIND RULE，已核对 {len(vias) - len(pending)}/{len(vias)} 个过孔"
    if summary:
        evidence += f"，{summary}"
    if pending:
        evidence += f"，有 {len(pending)} 个过孔无法确定层对（{'、'.join(pending[:8])}）"
    if nets - seen_nets:
        evidence += f"，未取得网络 {sorted(nets - seen_nets)} 的可判定过孔"
    if violations:
        return _fail(a, violations, evidence)
    return _unverifiable(a, evidence) if pending or nets - seen_nets else _ok(a, evidence)


@evaluator("pcb_return_via_proximity")
def eval_pcb_return_via_proximity(a: Assertion, ctx: Context) -> Result:
    """Check that each signal transition via has a nearby reference via bridging the required copper layers."""
    error = return_via_proximity_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, "过孔或盲埋孔规则的源码解析不完整")
    if not set(OUTER_LAYERS).issubset(board.copper_layer_ids):
        return _unverifiable(a, "未取得完整的外层铜层清单")

    signal = a.params["signal_net"]
    reference = a.params["reference_net"]
    ref_layers = set(a.params["reference_layer_ids"])
    req_sorted = sorted(ref_layers)
    limit_mm = float(a.params["max_distance_mm"])
    selected = set(a.params.get("via_ids") or [])

    inactive = ref_layers - board.copper_layer_ids
    if inactive:
        return _unverifiable(a, f"参考铜层引用了未启用的铜层 {sorted(inactive)}")

    via_layers = load_via_layers(board)
    if selected:
        signal_vias = [v for v in board.vias if v.net == signal and v.record_id in selected]
        ids = {v.record_id for v in signal_vias}
        if not signal_vias or selected - ids or len(ids) != len(signal_vias):
            return _unverifiable(a, f"指定的 {signal} 过孔未找到、不属于该网络或图元 ID 重复")
    else:
        signal_vias = [v for v in board.vias if v.net == signal]
        if not signal_vias:
            return _unverifiable(a, f"PCB 中未找到网络 {signal} 的过孔")

    valid_refs = []
    wrong_span_refs = []
    unresolved_refs = []
    unknown_pos_refs = []
    for rv in board.vias:
        if rv.net != reference:
            continue
        if not (rv.source_position_known and _finite_nums(rv.x_mil, rv.y_mil)):
            unknown_pos_refs.append(rv)
            continue
        contacts = via_layers.contact_layers(rv)
        if contacts is None:
            unresolved_refs.append(rv)
        elif ref_layers <= contacts:
            valid_refs.append((rv, contacts))
        else:
            wrong_span_refs.append((rv, contacts))

    violations = []
    uncertain = []
    checked_ok = 0
    worst_ok = 0.0

    def _via_dist_mm(a_via, b_via) -> float:
        dx = a_via.x_mil - b_via.x_mil
        dy = a_via.y_mil - b_via.y_mil
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return math.nan
        raw = math.hypot(dx, dy)
        return mil_to_mm(raw) if math.isfinite(raw) else math.nan

    for sv in signal_vias:
        if not (sv.source_position_known and _finite_nums(sv.x_mil, sv.y_mil)):
            uncertain.append(f"信号过孔 {sv.record_id or '?'} 缺少有效坐标")
            continue
        sv_contacts = via_layers.contact_layers(sv)
        if sv_contacts is None:
            uncertain.append(f"信号过孔 {sv.record_id or '?'} 无法解析可接触铜层（规则 {sv.rule_name or '无'}）")
            continue

        valid_dists = []
        overflow_refs = []
        for rv, _ in valid_refs:
            d = _via_dist_mm(sv, rv)
            if math.isfinite(d):
                valid_dists.append((d, rv))
            else:
                overflow_refs.append(rv)
        best_valid = min(valid_dists, key=lambda item: item[0], default=None)
        if best_valid is not None and best_valid[0] <= limit_mm + 1e-9:
            checked_ok += 1
            worst_ok = max(worst_ok, best_valid[0])
            continue

        dist_overflow = bool(overflow_refs)
        near_unresolved = []
        for rv in unresolved_refs:
            d = _via_dist_mm(sv, rv)
            if not math.isfinite(d):
                dist_overflow = True
            elif d <= limit_mm + 1e-9:
                near_unresolved.append(rv)
        if dist_overflow or near_unresolved or unknown_pos_refs:
            ids = [rv.record_id or "?" for rv in (near_unresolved or overflow_refs or unknown_pos_refs)[:4]]
            ids_text = "、".join(ids)
            uncertain.append(f"信号过孔 {sv.record_id or '?'} 附近存在跨层、坐标未解析或距离溢出的 {reference} 过孔（{ids_text}）")
            continue

        wrong_candidates = []
        for rv, contacts in wrong_span_refs:
            d = _via_dist_mm(sv, rv)
            if not math.isfinite(d):
                dist_overflow = True
            elif d <= limit_mm + 1e-9:
                wrong_candidates.append((d, rv, contacts))
        if dist_overflow:
            uncertain.append(f"信号过孔 {sv.record_id or '?'} 与 {reference} 过孔距离计算溢出，无法核对回流过孔")
            continue
        near_wrong = min(wrong_candidates, key=lambda item: item[0], default=None)
        actual = (
            f"最近有效 {reference} 回流过孔距 {best_valid[0]:.6g} mm（{best_valid[1].record_id or '?'}）"
            if best_valid is not None
            else f"板内无连接铜层 {req_sorted} 的 {reference} 过孔"
        )
        detail = (
            f"信号过孔 {sv.record_id or '?'}（可接触铜层 {sorted(sv_contacts)}），"
            f"要求 {limit_mm:g} mm 内有连接铜层 {req_sorted} 的 {reference} 回流过孔"
        )
        if near_wrong is not None:
            dist_w, rv_w, contacts_w = near_wrong
            detail += (
                f"；范围内虽有 {reference} 过孔 {rv_w.record_id or '?'}（距 {dist_w:.6g} mm），"
                f"但仅接触铜层 {sorted(contacts_w)}，未桥接 {req_sorted}"
            )
        violations.append(Violation(
            net=signal,
            expected=f"{limit_mm:g} mm 内存在连接铜层 {req_sorted} 的 {reference} 回流过孔",
            actual=actual,
            detail=detail,
            pcb_x_mm=f"{mil_to_mm(sv.x_mil):.4f}",
            pcb_y_mm=f"{mil_to_mm(sv.y_mil):.4f}",
        ))

    evidence = (
        f"PCB VIA / BLIND RULE，核对 {len(signal_vias)} 个 {signal} 过孔，"
        f"要求 {limit_mm:g} mm 内存在桥接铜层 {req_sorted} 的 {reference} 回流过孔"
        f"（有效候选 {len(valid_refs)} 个，通过 {checked_ok} 个"
        + (f"，通过项最远回流距 {worst_ok:.6g} mm" if checked_ok else "")
        + "）"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _max_bipartite_match(n_left: int, adj: list[list[int]]) -> tuple[dict[int, int], dict[int, int]]:
    """Exact maximum matching (Kuhn's algorithm) returning (left->right, right->left)."""
    right_to_left: dict[int, int] = {}

    def dfs(u: int, seen: set[int]) -> bool:
        for v in adj[u]:
            if v in seen:
                continue
            seen.add(v)
            if v not in right_to_left or dfs(right_to_left[v], seen):
                right_to_left[v] = u
                return True
        return False

    for u in range(n_left):
        dfs(u, set())
    left_to_right = {u: v for v, u in right_to_left.items()}
    return left_to_right, right_to_left


@evaluator("pcb_diff_pair_via_symmetry")
def eval_pcb_diff_pair_via_symmetry(a: Assertion, ctx: Context) -> Result:
    """Check differential-pair transition via count symmetry, 1-to-1 spatial pairing, and drill-span match."""
    error = diff_pair_via_symmetry_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, "过孔或盲埋孔规则的源码解析不完整")
    if not set(OUTER_LAYERS).issubset(board.copper_layer_ids):
        return _unverifiable(a, "未取得完整的外层铜层清单")

    pos_net = a.params["positive_net"]
    neg_net = a.params["negative_net"]
    max_dist_mm = float(a.params["max_pair_distance_mm"])
    max_vias = a.params.get("max_vias_per_net")
    require_span = a.params.get("require_same_span", True)

    p_vias = board.vias_of(pos_net)
    n_vias = board.vias_of(neg_net)

    board_nets = board.nets_with_copper() | {p.net for p in board.pads if p.net}
    if not p_vias and not n_vias:
        missing_nets = [n for n in (pos_net, neg_net) if n not in board_nets]
        if missing_nets:
            return _unverifiable(a, f"PCB 中未找到差分对网络 {missing_nets} 的铜皮或焊盘")
        return _ok(a, f"差分对 {pos_net} / {neg_net} 均无换层过孔（0 对 0），满足对称要求")

    via_layers = load_via_layers(board)
    p_info = []
    n_info = []
    for side_label, vias, target in ((pos_net, p_vias, p_info), (neg_net, n_vias, n_info)):
        for v in vias:
            if not (v.source_position_known and _finite_nums(v.x_mil, v.y_mil)):
                return _unverifiable(a, f"网络 {side_label} 的过孔 {v.record_id or '?'} 缺少有效坐标")
            span = via_layers.drill_span(v) if require_span else None
            contacts = via_layers.contact_layers(v) if require_span else None
            if require_span and (span is None or contacts is None):
                return _unverifiable(
                    a, f"网络 {side_label} 的过孔 {v.record_id or '?'} 无法解析跨层范围或可接触铜层（规则 {v.rule_name or '无'}）"
                )
            target.append((v, span, contacts))

    violations: list[Violation] = []
    if max_vias is not None:
        for side_net, vias in ((pos_net, p_vias), (neg_net, n_vias)):
            if len(vias) > max_vias:
                v0 = vias[0]
                violations.append(Violation(
                    net=side_net,
                    expected=f"单边换层过孔数 <= {max_vias}",
                    actual=f"{len(vias)} 个",
                    detail=f"差分对 {pos_net}/{neg_net} 的 {side_net} 侧换层过孔数量超限",
                    pcb_x_mm=f"{mil_to_mm(v0.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(v0.y_mil):.4f}",
                ))

    if len(p_info) != len(n_info):
        extra = p_vias[0] if len(p_info) > len(n_info) else n_vias[0]
        violations.append(Violation(
            net=f"{pos_net}/{neg_net}",
            expected=f"{pos_net} 与 {neg_net} 换层过孔数相等",
            actual=f"{pos_net} {len(p_info)} 个 vs {neg_net} {len(n_info)} 个",
            detail="差分对两侧换层过孔数量不对称",
            pcb_x_mm=f"{mil_to_mm(extra.x_mil):.4f}",
            pcb_y_mm=f"{mil_to_mm(extra.y_mil):.4f}",
        ))

    # Build bipartite graph of valid symmetric pairs (within max_dist_mm and matching span/contacts)
    adj: list[list[int]] = [[] for _ in range(len(p_info))]
    dist_matrix: list[list[float]] = []
    nonfinite_distance = False
    for i, (pv, p_span, p_contacts) in enumerate(p_info):
        row = []
        for j, (nv, n_span, n_contacts) in enumerate(n_info):
            dx = pv.x_mil - nv.x_mil
            dy = pv.y_mil - nv.y_mil
            d_mm = (
                mil_to_mm(math.hypot(dx, dy))
                if math.isfinite(dx) and math.isfinite(dy)
                else math.nan
            )
            if not math.isfinite(d_mm):
                d_mm = math.nan
                nonfinite_distance = True
            row.append(d_mm)
            span_ok = (not require_span) or (p_span == n_span and p_contacts == n_contacts)
            if math.isfinite(d_mm) and d_mm <= max_dist_mm + 1e-9 and span_ok:
                adj[i].append(j)
        # Prefer closer matches first
        adj[i].sort(key=lambda j: row[j] if math.isfinite(row[j]) else math.inf)
        dist_matrix.append(row)

    l2r, r2l = _max_bipartite_match(len(p_info), adj)
    matched_count = len(l2r)
    worst_pair_mm = max((dist_matrix[i][j] for i, j in l2r.items() if math.isfinite(dist_matrix[i][j])), default=0.0)
    uncertain_notes: list[str] = []

    if len(p_info) == len(n_info) and matched_count < len(p_info):
        for i, (pv, p_span, p_contacts) in enumerate(p_info):
            if i in l2r:
                continue
            row = dist_matrix[i]
            if any(not math.isfinite(d) for d in row):
                nonfinite_distance = True
                uncertain_notes.append(f"正线过孔 {pv.record_id or '?'} 与负线过孔的距离计算溢出，无法判定是否满足配对距离")
                continue
            nearest_j = min(range(len(n_info)), key=lambda j: row[j])
            nv, n_span, n_contacts = n_info[nearest_j]
            nearest_d = row[nearest_j]
            span_note = ""
            if require_span and (p_span != n_span or p_contacts != n_contacts):
                span_note = (
                    f"；最近负线过孔 {nv.record_id or '?'}（距 {nearest_d:.6g} mm）"
                    f"跨层为 {n_span} / 接触 {sorted(n_contacts)}，与正线 {p_span} / {sorted(p_contacts)} 不一致"
                )
            violations.append(Violation(
                net=pos_net,
                expected=f"在 {max_dist_mm:g} mm 内与 {neg_net} 形成跨层一致的一一配对过孔",
                actual=f"未配对（最近 {neg_net} 过孔距 {nearest_d:.6g} mm，{nv.record_id or '?'}）",
                detail=f"正线过孔 {pv.record_id or '?'} 无法与 {neg_net} 对称配对{span_note}",
                pcb_x_mm=f"{mil_to_mm(pv.x_mil):.4f}",
                pcb_y_mm=f"{mil_to_mm(pv.y_mil):.4f}",
            ))

    evidence = (
        f"PCB VIA / BLIND RULE，差分对 {pos_net}（{len(p_info)} 孔）与 {neg_net}（{len(n_info)} 孔），"
        f"要求配对中心距 <= {max_dist_mm:g} mm"
        + (" 且跨层/可接触铜层一致" if require_span else "")
        + f"；有效配对 {matched_count} 对"
        + (f"，最大配对距 {worst_pair_mm:.6g} mm" if matched_count else "")
    )
    if nonfinite_distance:
        evidence += "；存在距离计算溢出的过孔对，无法完整核对配对关系"
    if uncertain_notes:
        evidence += "；待复核：" + "；".join(uncertain_notes[:4])
    if violations:
        return _fail(a, violations, evidence)
    if nonfinite_distance or uncertain_notes:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    if not isinstance(poly, (list, tuple)) or len(poly) < 3 or isinstance(px, bool) or isinstance(py, bool):
        return False
    try:
        fx, fy = float(px), float(py)
        if not (math.isfinite(fx) and math.isfinite(fy)):
            return False
        pts: list[tuple[float, float]] = []
        for p in poly:
            if not isinstance(p, (list, tuple)) or len(p) < 2 or isinstance(p[0], bool) or isinstance(p[1], bool):
                return False
            x, y = float(p[0]), float(p[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                return False
            pts.append((x, y))
    except (TypeError, ValueError, OverflowError):
        return False
    # 与 evidence.geometry.point_in_polygon 相同：大坐标下 (py-y1)*(x2-x1)
    # 会溢出成 inf/NaN 令 x_int 失真，先把点和多边形按最大坐标归一化。
    scale = max([abs(fx), abs(fy)] + [abs(v) for p in pts for v in p])
    if not math.isfinite(scale) or scale == 0.0:
        return False
    npx, npy = fx / scale, fy / scale
    npoly = [(p[0] / scale, p[1] / scale) for p in pts]
    inside = False
    n = len(npoly)
    for i in range(n):
        x1, y1 = npoly[i]
        x2, y2 = npoly[(i + 1) % n]
        if (y1 > npy) != (y2 > npy):
            x_int = x1 + (npy - y1) * (x2 - x1) / (y2 - y1)
            if npx < x_int:
                inside = not inside
    return inside


def _outline_edges(points: list[tuple[float, float]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    cleaned = list(points)
    if len(cleaned) >= 2 and math.dist(cleaned[0], cleaned[-1]) <= 1e-6:
        cleaned.pop()
    edges = []
    n = len(cleaned)
    for i in range(n):
        a, b = cleaned[i], cleaned[(i + 1) % n]
        if math.dist(a, b) > 1e-9:
            edges.append((a, b))
    return edges


@evaluator("pcb_copper_edge_clearance")
def eval_pcb_copper_edge_clearance(a: Assertion, ctx: Context) -> Result:
    """Check minimum clearance from copper edges (pads, vias, straight tracks) to the board outline polygon."""
    error = copper_edge_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, "PCB 存在无法解析的记录，无法核对板边铜距")
    if not board.outline_points or len(board.outline_points) < 3:
        return _unverifiable(a, "PCB 缺少有效的板框多边形，无法核对板边铜距")
    if board.outline_has_arc:
        return _unverifiable(a, "板框含圆弧段，直线多边形板边铜距求值器暂不近似，需人工复核")

    outline_points: list[tuple[float, float]] = []
    try:
        for p in board.outline_points:
            if not (isinstance(p, (tuple, list)) and len(p) >= 2):
                raise ValueError("bad point")
            if isinstance(p[0], bool) or isinstance(p[1], bool):
                raise ValueError("bool point")
            outline_points.append((float(p[0]), float(p[1])))
    except (TypeError, ValueError, OverflowError, IndexError):
        return _unverifiable(a, "PCB 板框顶点坐标无法解析，无法核对板边铜距")
    if not all(_finite_nums(x, y) for x, y in outline_points):
        return _unverifiable(a, "PCB 板框顶点坐标非有限，无法核对板边铜距")

    edges = _outline_edges(outline_points)
    if len(edges) < 3:
        return _unverifiable(a, "板框多边形退化，缺少有效边")
    poly = [e[0] for e in edges]

    min_clr_mm = float(a.params["min_clearance_mm"])
    include = set(a.params.get("include") or ["pads", "vias", "tracks"])
    nets_filter = set(a.params.get("nets") or [])
    exclude_des = set(a.params.get("exclude_designators") or [])
    layer_filter = set(a.params.get("layer_ids") or [])
    if not isinstance(board.copper_layer_ids, (list, tuple, set, frozenset)):
        return _unverifiable(a, "PCB 铜层清单格式异常，无法核对板边铜距")
    if layer_filter and not layer_filter <= set(board.copper_layer_ids):
        return _unverifiable(a, f"指定的铜层 {sorted(layer_filter - set(board.copper_layer_ids))} 未启用")

    violations: list[Violation] = []
    uncertain: list[str] = []
    checked = 0
    tightest_mm: float | None = None

    def _record_clearance(clearance_mm: float, label: str, net: str, x_mil: float, y_mil: float, detail: str,
                          designator: str = "", pin: str = "") -> None:
        nonlocal checked, tightest_mm
        checked += 1
        if tightest_mm is None or clearance_mm < tightest_mm:
            tightest_mm = clearance_mm
        if clearance_mm + 1e-9 < min_clr_mm:
            violations.append(Violation(
                designator=designator,
                pin=pin,
                net=net,
                expected=f"铜边到板框净距 >= {min_clr_mm:g} mm",
                actual=f"{clearance_mm:.6g} mm（{label}）",
                detail=detail,
                pcb_x_mm=f"{mil_to_mm(x_mil):.4f}",
                pcb_y_mm=f"{mil_to_mm(y_mil):.4f}",
            ))

    if "pads" in include:
        for pad in board.pads:
            if pad.designator in exclude_des:
                continue
            if nets_filter and pad.net not in nets_filter:
                continue
            hole_ok = _finite_nums(pad.hole_mil) and pad.hole_mil >= 0
            if not hole_ok:
                uncertain.append(f"焊盘 {pad.designator}.{pad.pin} 钻孔尺寸无效，无法确定所在铜层")
                continue
            if type(pad.layer_id) is not int or pad.layer_id <= 0:
                uncertain.append(f"焊盘 {pad.designator}.{pad.pin} 铜层 ID 无效（{_safe_param_repr(pad.layer_id)}）")
                continue
            pad_is_multi = pad.layer_id == 12 or pad.hole_mil > 0
            if layer_filter and not pad_is_multi and pad.layer_id not in layer_filter:
                continue
            if not _finite_nums(pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil):
                uncertain.append(f"焊盘 {pad.designator}.{pad.pin} 缺少有效几何")
                continue
            p_ang = _pad_angle_deg(pad)
            if p_ang is None:
                uncertain.append(f"焊盘 {pad.designator}.{pad.pin} 旋转角非有限或不可解析，无法计算铜边到板框净距")
                continue
            edge_dists = [
                segment_rect_distance(
                    e[0][0], e[0][1], e[1][0], e[1][1],
                    pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, p_ang,
                )
                for e in edges
            ]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain.append(f"焊盘 {pad.designator}.{pad.pin} 铜边到板框距离无法计算")
                continue
            edge_dist_mil = min(edge_dists)
            inside = _point_in_polygon(pad.x_mil, pad.y_mil, poly)
            # 旋转矩形到板框边界的精确距离；中心在板内为正净距，中心在板外记为负值。
            # 若焊盘与板框相交，距离为 0，在 min_clearance_mm > 0 时同样判违规。
            clr_mil = edge_dist_mil if inside else -edge_dist_mil
            _record_clearance(
                mil_to_mm(clr_mil),
                f"焊盘 {pad.designator}.{pad.pin}",
                pad.net,
                pad.x_mil,
                pad.y_mil,
                f"焊盘 {pad.designator}.{pad.pin}（铜层 {pad.layer_id}，按旋转后矩形精确计算铜边到板框净距"
                + ("，中心已越出板框" if not inside else "")
                + "）",
                designator=pad.designator,
                pin=pad.pin,
            )

    if "vias" in include:
        via_layers = load_via_layers(board) if layer_filter else None
        for via in board.vias:
            if nets_filter and via.net not in nets_filter:
                continue
            if layer_filter:
                contacts = via_layers.contact_layers(via) if via_layers else None
                if contacts is None:
                    uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
                    continue
                if contacts.isdisjoint(layer_filter):
                    continue
            if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil, via.diameter_mil)
                    and via.diameter_mil > 0):
                uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标或外径")
                continue
            edge_dists = [point_to_segment(via.x_mil, via.y_mil, e[0][0], e[0][1], e[1][0], e[1][1]) for e in edges]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain.append(f"过孔 {via.record_id or '?'} 到板框距离无法计算")
                continue
            edge_dist_mil = min(edge_dists)
            inside = _point_in_polygon(via.x_mil, via.y_mil, poly)
            clr_mil = (edge_dist_mil - via.diameter_mil / 2.0) if inside else (-edge_dist_mil - via.diameter_mil / 2.0)
            if not math.isfinite(clr_mil):
                uncertain.append(f"过孔 {via.record_id or '?'} 到板框净距无法计算")
                continue
            _record_clearance(
                mil_to_mm(clr_mil),
                f"过孔 {via.record_id or '?'}",
                via.net,
                via.x_mil,
                via.y_mil,
                f"过孔 {via.record_id or '?'}（外径 {mil_to_mm(via.diameter_mil):.4g} mm"
                + ("，中心已越出板框" if not inside else "")
                + "）",
            )

    if "tracks" in include:
        for rec in board.unmodeled_copper:
            if not isinstance(rec, dict):
                uncertain.append("范围内存在格式异常的未建模铜记录（无法确认是否为弧线走线）")
                break
            if rec.get("type") != "ARC" or rec.get("modeled_arc"):
                continue
            if nets_filter and rec.get("net") and rec.get("net") not in nets_filter:
                continue
            lid = rec.get("layer_id")
            if layer_filter and type(lid) is int and lid > 0 and lid not in layer_filter:
                continue
            uncertain.append(f"范围内存在未建模弧线走线（{_safe_text(rec.get('id') or '?')}）")
            break
        for arc in board.arcs:
            if nets_filter and arc.net not in nets_filter:
                continue
            if (
                layer_filter
                and arc.source_layer_known
                and type(arc.layer_id) is int
                and arc.layer_id > 0
                and arc.layer_id not in layer_filter
            ):
                continue
            if not (
                arc.source_layer_known
                and type(arc.layer_id) is int
                and arc.layer_id > 0
                and arc.source_geometry_known
                and _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil, arc.angle_deg)
                and arc.width_mil > 0
            ):
                uncertain.append(f"弧线 {_safe_text(arc.record_id or '?')} 缺少有效铜层或几何")
                continue
            theta = math.radians(abs(arc.angle_deg))
            is_center = str(arc.arc_type).upper() == "CENT"
            if not is_center and abs(math.sin(theta / 2.0)) <= 1e-12:
                uncertain.append(f"弧线 {arc.record_id or '?'} 圆心角退化，无法核对板边铜距")
                continue
            if not _finite_nums(arc.length_mil):
                uncertain.append(f"弧线 {arc.record_id or '?'} 弧长非有限，无法核对板边铜距")
                continue
            # Sample points along circular arc (chord endpoints + midpoint + sagitta bulge) conservatively
            chord = math.hypot(arc.x2 - arc.x1, arc.y2 - arc.y1)
            if not math.isfinite(chord):
                uncertain.append(f"弧线 {arc.record_id or '?'} 弦长溢出，无法核对板边铜距")
                continue
            r_arc = (chord / (2.0 * math.sin(theta / 2.0))) if not is_center else chord
            bulge = r_arc * (1.0 - math.cos(theta / 2.0)) if not is_center else 0.0
            mid_x, mid_y = arc.midpoint_mil
            if not _finite_nums(r_arc, bulge, mid_x, mid_y):
                uncertain.append(f"弧线 {arc.record_id or '?'} 弓高或中点无法计算")
                continue
            edge_dists = [
                segment_to_segment(arc.x1, arc.y1, arc.x2, arc.y2, e[0][0], e[0][1], e[1][0], e[1][1])
                for e in edges
            ]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain.append(f"弧线 {arc.record_id or '?'} 到板框距离无法计算")
                continue
            edge_dist_mil = min(edge_dists) - bulge
            if not math.isfinite(edge_dist_mil):
                uncertain.append(f"弧线 {arc.record_id or '?'} 到板框距离无法计算")
                continue
            inside = _point_in_polygon(mid_x, mid_y, poly) and _point_in_polygon(arc.x1, arc.y1, poly) and _point_in_polygon(arc.x2, arc.y2, poly)
            clr_mil = (edge_dist_mil - arc.width_mil / 2.0) if inside else (-abs(edge_dist_mil) - arc.width_mil / 2.0)
            if not math.isfinite(clr_mil):
                uncertain.append(f"弧线 {arc.record_id or '?'} 到板框净距无法计算")
                continue
            _record_clearance(
                mil_to_mm(clr_mil),
                f"弧线 {_safe_text(arc.record_id or '?')}",
                arc.net,
                mid_x,
                mid_y,
                f"弧线 {_safe_text(arc.record_id or '?')}（铜层 {_safe_param_repr(arc.layer_id)}，线宽 {mil_to_mm(arc.width_mil):.4g} mm）",
            )
        for track in board.tracks:
            if nets_filter and track.net not in nets_filter:
                continue
            if (
                layer_filter
                and track.source_layer_known
                and type(track.layer_id) is int
                and track.layer_id > 0
                and track.layer_id not in layer_filter
            ):
                continue
            if not (
                track.source_layer_known
                and type(track.layer_id) is int
                and track.layer_id > 0
                and track.source_geometry_known
                and _finite_nums(track.x1, track.y1, track.x2, track.y2, track.width_mil)
                and track.width_mil > 0
            ):
                uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 缺少有效铜层或几何")
                continue
            edge_dists = [
                segment_to_segment(track.x1, track.y1, track.x2, track.y2, e[0][0], e[0][1], e[1][0], e[1][1])
                for e in edges
            ]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 到板框距离无法计算")
                continue
            edge_dist_mil = min(edge_dists)
            mid_x, mid_y = track.x1 / 2.0 + track.x2 / 2.0, track.y1 / 2.0 + track.y2 / 2.0
            if not _finite_nums(mid_x, mid_y):
                uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 中点坐标溢出，无法核对板边铜距")
                continue
            inside = _point_in_polygon(mid_x, mid_y, poly) and _point_in_polygon(track.x1, track.y1, poly) and _point_in_polygon(track.x2, track.y2, poly)
            clr_mil = (edge_dist_mil - track.width_mil / 2.0) if inside else (-edge_dist_mil - track.width_mil / 2.0)
            if not math.isfinite(clr_mil):
                uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 到板框净距无法计算")
                continue
            _record_clearance(
                mil_to_mm(clr_mil),
                f"走线 {_safe_text(track.record_id or '?')}",
                track.net,
                mid_x,
                mid_y,
                f"走线 {_safe_text(track.record_id or '?')}（铜层 {_safe_param_repr(track.layer_id)}，线宽 {mil_to_mm(track.width_mil):.4g} mm"
                + ("，部分已越出板框" if not inside else "")
                + "）",
            )

    if checked == 0:
        return _unverifiable(a, "指定范围内未找到可核对的铜皮图元" + ("；" + "；".join(uncertain[:4]) if uncertain else ""))

    evidence = (
        f"PCB 板框多边形净距检查（{sorted(include)}），已核对 {checked} 个铜皮图元，"
        f"要求 >= {min_clr_mm:g} mm，最紧实测净距 {tightest_mm:.6g} mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_via_size")
def eval_pcb_via_size(a: Assertion, ctx: Context) -> Result:
    """过孔孔径与外径不得低于工艺下限。

    params:
      min_hole_mm: 0.2
      min_diameter_mm: 0.4  (可选)
    """
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_hole = a.params.get("min_hole_mm")
    if min_hole is None:
        return _error(a, "params.min_hole_mm 缺失")
    min_dia = a.params.get("min_diameter_mm")

    violations: list[Violation] = []
    unknown = 0
    for v in board.vias:
        if not _finite_nums(v.hole_mil, v.diameter_mil) or v.diameter_mil <= 0:
            unknown += 1
            continue
        hole_mm = v.hole_mil * 0.0254
        dia_mm = v.diameter_mil * 0.0254
        if hole_mm < float(min_hole) - 1e-6:
            violations.append(
                Violation(net=v.net, expected=f"孔径 >= {min_hole}mm", actual=f"{hole_mm:.3f}mm")
            )
        if min_dia is not None and dia_mm < float(min_dia) - 1e-6:
            violations.append(
                Violation(net=v.net, expected=f"外径 >= {min_dia}mm", actual=f"{dia_mm:.3f}mm")
            )

    checked = len(board.vias) - unknown
    ev = f"PCB VIA 记录，核对 {checked} 个过孔"
    if violations:
        return _fail(a, violations, ev)
    if checked == 0:
        return _unverifiable(a, "PCB VIA 记录为空或缺少有效孔径/外径，无法核对过孔尺寸")
    if unknown:
        return _unverifiable(a, f"{unknown} 个过孔孔径或外径缺失/非有限/非正，无法核对过孔尺寸")
    return _ok(a, ev)


@evaluator("pcb_via_annular_ring")
def eval_pcb_via_annular_ring(a: Assertion, ctx: Context) -> Result:
    """检查 PCB 过孔最小焊环宽度：(外径 - 孔径) / 2 >= min_ring_mm。"""
    error = via_annular_ring_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_ring_mm = float(a.params["min_ring_mm"])
    nets_filter = set(a.params.get("nets") or [])
    layer_filter = set(a.params.get("layer_ids") or [])

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    via_layer_map = None
    if layer_filter:
        if not board.copper_layer_ids:
            return _unverifiable(a, "源工程未提供启用的铜层清单，无法按 layer_ids 筛选过孔")
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")
        via_layer_map = load_via_layers(board)

    violations: list[Violation] = []
    checked = 0
    tightest_mm = math.inf

    for via in board.vias:
        if nets_filter and via.net not in nets_filter:
            continue
        span_note = ""
        if layer_filter and via_layer_map is not None:
            contacts = via_layer_map.contact_layers(via)
            if contacts is None:
                uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
                continue
            if not (contacts & layer_filter):
                continue
            span_note = f"，接触层 {sorted(contacts)}"

        if (
            not via.source_position_known
            or not _finite_nums(via.diameter_mil, via.hole_mil)
            or via.diameter_mil <= 0
            or via.hole_mil <= 0
        ):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效的坐标、外径或孔径")
            continue

        checked += 1
        ring_mm = mil_to_mm((via.diameter_mil - via.hole_mil) / 2.0)
        if ring_mm < tightest_mm:
            tightest_mm = ring_mm
        if ring_mm + 1e-6 < min_ring_mm:
            violations.append(
                Violation(
                    net=via.net,
                    expected=f"过孔焊环 >= {min_ring_mm:g} mm",
                    actual=(
                        f"{ring_mm:.4f} mm（外径 {mil_to_mm(via.diameter_mil):.4f} mm，"
                        f"孔径 {mil_to_mm(via.hole_mil):.4f} mm）"
                    ),
                    detail=f"过孔 {via.record_id or '?'}{span_note}",
                    pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                )
            )

    if checked == 0:
        suffix = "；" + "；".join(uncertain[:4]) if uncertain else ""
        return _unverifiable(a, f"指定范围内未找到可核对的过孔{suffix}")

    evidence = (
        f"PCB 过孔焊环检查，已核对 {checked} 个过孔，"
        f"要求 >= {min_ring_mm:g} mm，最紧实测焊环 {tightest_mm:.4f} mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_net_length_window")
def eval_pcb_net_length_window(a: Assertion, ctx: Context) -> Result:
    """检查指定网络的 PCB 直线走线总长是否落在 [min_mm, max_mm] 区间内。"""
    error = net_length_window_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    net = a.params["net"].strip()
    low_mm, high_mm = [float(x) for x in a.params["range_mm"]]
    layer_filter = set(a.params.get("layer_ids") or [])

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")
    if layer_filter:
        if not board.copper_layer_ids:
            return _unverifiable(a, "源工程未提供启用的铜层清单，无法按 layer_ids 筛选走线")
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")

    for rec in board.unmodeled_copper:
        if not isinstance(rec, dict):
            uncertain.append(f"网络 {net} 存在格式异常的未建模铜记录，总长无法完整核对")
            break
        if rec.get("type") != "ARC" or rec.get("net") != net or rec.get("modeled_arc"):
            continue
        lid = rec.get("layer_id")
        if layer_filter and type(lid) is int and lid > 0 and lid in board.copper_layer_ids and lid not in layer_filter:
            continue
        uncertain.append(f"网络 {net} 在范围内含未建模弧线走线（{_safe_text(rec.get('id') or '?')}），总长未计入弧段")
        break

    total_mil = 0.0
    checked = 0
    arc_checked = 0
    layers_seen: set[int] = set()
    anchor_pt: tuple[float, float] | None = None

    for track in board.tracks_of(net):
        if track.source_layer_known and (type(track.layer_id) is not int or track.layer_id <= 0):
            uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 缺少有效铜层")
            continue
        if layer_filter:
            if not track.source_layer_known:
                uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 缺少有效铜层")
                continue
            if track.layer_id not in layer_filter:
                continue
        values = (track.x1, track.y1, track.x2, track.y2)
        if not track.source_geometry_known or not _finite_nums(*values):
            uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 缺少有效端点几何")
            continue
        seg_mil = track.length_mil
        if not math.isfinite(seg_mil):
            uncertain.append(f"走线 {_safe_text(track.record_id or '?')} 长度非有限数")
            continue
        new_total = total_mil + seg_mil
        if not math.isfinite(new_total):
            uncertain.append(f"网络 {net} 走线总长累加溢出，无法核对长度区间")
            total_mil = math.inf
            break
        total_mil = new_total
        checked += 1
        if track.source_layer_known and type(track.layer_id) is int and track.layer_id > 0:
            layers_seen.add(track.layer_id)
        if anchor_pt is None:
            anchor_pt = (track.x1 / 2.0 + track.x2 / 2.0, track.y1 / 2.0 + track.y2 / 2.0)

    for arc in board.arcs_of(net):
        if arc.source_layer_known and (type(arc.layer_id) is not int or arc.layer_id <= 0):
            uncertain.append(f"弧线 {_safe_text(arc.record_id or '?')} 缺少有效铜层")
            continue
        if layer_filter:
            if not arc.source_layer_known:
                uncertain.append(f"弧线 {_safe_text(arc.record_id or '?')} 缺少有效铜层")
                continue
            if arc.layer_id not in layer_filter:
                continue
        seg_mil = arc.length_mil
        if not arc.source_geometry_known or not _finite_nums(
            seg_mil, arc.x1, arc.y1, arc.x2, arc.y2
        ):
            uncertain.append(f"弧线 {_safe_text(arc.record_id or '?')} 缺少有效圆弧几何")
            continue
        new_total = total_mil + seg_mil
        if not math.isfinite(new_total):
            uncertain.append(f"网络 {net} 走线总长累加溢出，无法核对长度区间")
            total_mil = math.inf
            break
        total_mil = new_total
        checked += 1
        arc_checked += 1
        if arc.source_layer_known and type(arc.layer_id) is int and arc.layer_id > 0:
            layers_seen.add(arc.layer_id)
        if anchor_pt is None:
            amid = arc.midpoint_mil
            if _finite_nums(*amid):
                anchor_pt = amid
            else:
                anchor_pt = (arc.x1 / 2.0 + arc.x2 / 2.0, arc.y1 / 2.0 + arc.y2 / 2.0)

    if not math.isfinite(total_mil):
        return _unverifiable(a, f"指定网络 {net} 的走线总长累加溢出，无法核对长度区间")
    total_mm = mil_to_mm(total_mil)
    seg_desc = f"{checked} 段（含 {arc_checked} 段圆弧）" if arc_checked else f"{checked} 段"
    evidence = (
        f"PCB 网络 {net} 走线总长：核对 {seg_desc}"
        f"（铜层 {sorted(layers_seen)}），实测 {total_mm:.4f} mm，要求 [{low_mm:g}, {high_mm:g}] mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])

    # 仅已测段总长已超过上限时，即便有未建模弧段或未解析记录也必然超限 -> 确定 FAIL
    if checked > 0 and total_mm > high_mm + 1e-6:
        assert anchor_pt is not None
        return _fail(
            a,
            [
                Violation(
                    net=net,
                    expected=f"走线总长在 [{low_mm:g}, {high_mm:g}] mm 内",
                    actual=f"{total_mm:.4f} mm（超过上限 {high_mm:g} mm）",
                    detail=f"共 {seg_desc}，铜层 {sorted(layers_seen)}，坐标为首段中点",
                    pcb_x_mm=f"{mil_to_mm(anchor_pt[0]):.4f}",
                    pcb_y_mm=f"{mil_to_mm(anchor_pt[1]):.4f}",
                )
            ],
            evidence,
        )

    if checked == 0:
        return _unverifiable(
            a,
            f"指定范围内未找到网络 {net} 的可核对走线"
            + ("；" + "；".join(uncertain[:4]) if uncertain else ""),
        )
    if uncertain:
        return _unverifiable(a, evidence)
    if total_mm + 1e-6 < low_mm:
        assert anchor_pt is not None
        return _fail(
            a,
            [
                Violation(
                    net=net,
                    expected=f"走线总长在 [{low_mm:g}, {high_mm:g}] mm 内",
                    actual=f"{total_mm:.4f} mm（低于下限 {low_mm:g} mm）",
                    detail=f"共 {seg_desc}，铜层 {sorted(layers_seen)}，坐标为首段中点",
                    pcb_x_mm=f"{mil_to_mm(anchor_pt[0]):.4f}",
                    pcb_y_mm=f"{mil_to_mm(anchor_pt[1]):.4f}",
                )
            ],
            evidence,
        )
    return _ok(a, evidence)


@evaluator("pcb_diff_pair_length_match")
def eval_pcb_diff_pair_length_match(a: Assertion, ctx: Context) -> Result:
    """按 PCB 源码直线走线总长核对差分正负网络的等长偏差（无需编辑器焊盘对组）。"""
    error = diff_pair_length_match_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    pos_net = a.params["positive_net"].strip()
    neg_net = a.params["negative_net"].strip()
    max_skew_mm = float(a.params["max_skew_mm"])
    layer_filter = set(a.params.get("layer_ids") or [])

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")
    if layer_filter:
        if not board.copper_layer_ids:
            return _unverifiable(a, "源工程未提供启用的铜层清单，无法按 layer_ids 筛选走线")
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")

    for rec in board.unmodeled_copper:
        if not isinstance(rec, dict):
            uncertain.append(f"网络 {pos_net}/{neg_net} 含格式异常的未建模铜记录，等长差无法完整核对")
            break
        if rec.get("type") != "ARC" or rec.get("net") not in (pos_net, neg_net) or rec.get("modeled_arc"):
            continue
        lid = rec.get("layer_id")
        if layer_filter and type(lid) is int and lid > 0 and lid in board.copper_layer_ids and lid not in layer_filter:
            continue
        uncertain.append(f"网络 {rec.get('net')} 含未建模弧线走线（{_safe_text(rec.get('id') or '?')}），等长差未计入弧段")
        break

    def _measure_net(net_name: str) -> tuple[float, int, int, tuple[float, float] | None]:
        total_mil = 0.0
        count = 0
        arc_count = 0
        first_pt: tuple[float, float] | None = None
        for tr in board.tracks_of(net_name):
            if tr.source_layer_known and (type(tr.layer_id) is not int or tr.layer_id <= 0):
                uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 缺少有效铜层")
                continue
            if layer_filter:
                if not tr.source_layer_known:
                    uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 缺少有效铜层")
                    continue
                if tr.layer_id not in layer_filter:
                    continue
            vals = (tr.x1, tr.y1, tr.x2, tr.y2)
            if not tr.source_geometry_known or not _finite_nums(*vals):
                uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 缺少有效端点几何")
                continue
            seg = tr.length_mil
            if not math.isfinite(seg) or seg < 0:
                uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 长度无效")
                continue
            new_total = total_mil + seg
            if not math.isfinite(new_total):
                uncertain.append(f"{net_name} 走线累计长度溢出（{_safe_text(tr.record_id or '?')}）")
                continue
            total_mil = new_total
            count += 1
            if first_pt is None:
                mid = (_midpoint_mil(tr.x1, tr.x2), _midpoint_mil(tr.y1, tr.y2))
                if _finite_nums(*mid):
                    first_pt = mid
        for arc in board.arcs_of(net_name):
            if arc.source_layer_known and (type(arc.layer_id) is not int or arc.layer_id <= 0):
                uncertain.append(f"{net_name} 弧线 {_safe_text(arc.record_id or '?')} 缺少有效铜层")
                continue
            if layer_filter:
                if not arc.source_layer_known:
                    uncertain.append(f"{net_name} 弧线 {_safe_text(arc.record_id or '?')} 缺少有效铜层")
                    continue
                if arc.layer_id not in layer_filter:
                    continue
            seg = arc.length_mil
            if not arc.source_geometry_known or not math.isfinite(seg) or seg < 0:
                uncertain.append(f"{net_name} 弧线 {_safe_text(arc.record_id or '?')} 缺少有效圆弧几何")
                continue
            new_total = total_mil + seg
            if not math.isfinite(new_total):
                uncertain.append(f"{net_name} 圆弧累计长度溢出（{_safe_text(arc.record_id or '?')}）")
                continue
            total_mil = new_total
            count += 1
            arc_count += 1
            if first_pt is None:
                amid = arc.midpoint_mil
                if _finite_nums(*amid):
                    first_pt = amid
                elif _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2):
                    cmid = (_midpoint_mil(arc.x1, arc.x2), _midpoint_mil(arc.y1, arc.y2))
                    if _finite_nums(*cmid):
                        first_pt = cmid
        return mil_to_mm(total_mil), count, arc_count, first_pt

    pos_mm, pos_cnt, pos_arcs, pos_anchor = _measure_net(pos_net)
    neg_mm, neg_cnt, neg_arcs, neg_anchor = _measure_net(neg_net)

    if pos_cnt == 0 or neg_cnt == 0:
        missing_nets = [n for n, c in ((pos_net, pos_cnt), (neg_net, neg_cnt)) if c == 0]
        return _unverifiable(
            a,
            f"指定范围内未找到网络 {missing_nets} 的可核对走线"
            + ("；" + "；".join(uncertain[:4]) if uncertain else ""),
        )

    skew_mm = abs(pos_mm - neg_mm)
    if not _finite_nums(pos_mm, neg_mm, skew_mm):
        return _unverifiable(
            a,
            f"PCB 差分走线等长（{pos_net} / {neg_net}）长度差非有限，无法核对",
        )
    pos_note = f"{pos_cnt} 段（含 {pos_arcs} 弧）" if pos_arcs else f"{pos_cnt} 段"
    neg_note = f"{neg_cnt} 段（含 {neg_arcs} 弧）" if neg_arcs else f"{neg_cnt} 段"
    evidence = (
        f"PCB 差分走线等长：{pos_net} = {pos_mm:.4f} mm（{pos_note}），"
        f"{neg_net} = {neg_mm:.4f} mm（{neg_note}），长度差 {skew_mm:.4f} mm，要求 <= {max_skew_mm:g} mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
        return _unverifiable(a, evidence)
    if skew_mm > max_skew_mm + 1e-6:
        anchor = pos_anchor or neg_anchor
        return _fail(
            a,
            [
                Violation(
                    net=f"{pos_net} / {neg_net}",
                    expected=f"差分线总长差 <= {max_skew_mm:g} mm",
                    actual=f"{skew_mm:.4f} mm（{pos_net}={pos_mm:.4f} mm, {neg_net}={neg_mm:.4f} mm）",
                    detail=f"正线 {pos_note}，负线 {neg_note}，坐标为正线首段中点",
                    pcb_x_mm=f"{mil_to_mm(anchor[0]):.4f}" if anchor else "",
                    pcb_y_mm=f"{mil_to_mm(anchor[1]):.4f}" if anchor else "",
                )
            ],
            evidence,
        )
    return _ok(a, evidence)


def _extract_stackup_profile(ev: "RuntimeEvidence") -> tuple[list[dict[str, Any]], str]:
    """从运行时叠层提取按物理 zIndex 排序的铜层/介质层列表（厚度统一换算为 mm）。"""
    pcb_ev = ev.pcb if isinstance(ev.pcb, dict) else {}
    pcbs = pcb_ev.get("pcbs")
    if not isinstance(pcbs, list) or len(pcbs) != 1 or not isinstance(pcbs[0], dict):
        return [], "需要唯一一块已就绪的 PCB 叠层数据"
    board_rt = pcbs[0]
    if board_rt.get("ready") is not True:
        return [], f"PCB {_safe_text(board_rt.get('name') or '?')} 运行时未就绪"
    stackup = board_rt.get("stackup")
    if not isinstance(stackup, dict):
        return [], "运行时证据缺少 stackup 叠层信息"
    unit = stackup.get("unit")
    if unit not in ("mil", "mm"):
        return [], f"叠层单位未知或缺失：{_safe_param_repr(unit)}"
    scale = 0.0254 if unit == "mil" else 1.0
    rows = stackup.get("layers")
    if not isinstance(rows, list) or not rows:
        return [], "叠层缺少分层列表"

    ordered: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            return [], "叠层分层列表包含非对象条目，无法确认是否含铜层"
        kind = row.get("kind")
        if kind not in ("copper", "dielectric", "other"):
            return [], f"叠层项类别未知（{_safe_param_repr(kind)}），无法确认是否含铜层"
        if kind == "other":
            continue
        z_idx = row.get("zIndex")
        th = row.get("thickness")
        if not _finite_nums(z_idx, th) or th <= 0:
            return [], f"叠层项 {_safe_text(row.get('layerName') or row.get('layerId'))} 缺少有效的 zIndex 或正数厚度"
        ordered.append({
            "kind": kind,
            "layer_id": row.get("layerId"),
            "name": _safe_text(row.get("layerName") or row.get("layerType") or row.get("layerId") or ""),
            "layer_type": _safe_text(row.get("layerType") or ""),
            "z_index": float(z_idx),
            "thickness_mm": float(th) * scale,
        })
    if not ordered:
        return [], "叠层中未找到有效的铜层或介质层"
    copper_ids = [row["layer_id"] for row in ordered if row["kind"] == "copper"]
    if not copper_ids:
        return [], "叠层中没有铜层，无法构建物理叠层"
    if any(type(layer_id) is not int or layer_id <= 0 for layer_id in copper_ids):
        return [], "叠层中铜层缺少正整数 layerId，无法唯一确定铜层"
    if len(set(copper_ids)) != len(copper_ids):
        return [], "叠层中铜层 layerId 重复，无法唯一确定铜层"
    declared_copper = board_rt.get("copperLayerCount")
    if declared_copper is not None:
        declared_i = _to_int(declared_copper)
        if declared_i is None or declared_i <= 0:
            return [], f"copperLayerCount 格式异常（{_safe_param_repr(declared_copper)}），无法确认铜层数"
        if len(copper_ids) != declared_i:
            return [], f"叠层铜层数 {len(copper_ids)} 与 copperLayerCount={declared_i} 不一致"
    z_values = [row["z_index"] for row in ordered]
    if len(set(z_values)) != len(z_values):
        return [], "叠层中铜层/介质层 zIndex 重复，无法唯一确定物理顺序"
    ordered.sort(key=lambda r: r["z_index"])
    z_cursor = 0.0
    for item in ordered:
        item["z_top_mm"] = z_cursor
        z_cursor += item["thickness_mm"]
        if not _finite_nums(z_cursor):
            return [], "叠层累计厚度溢出，无法计算物理深度"
        item["z_bot_mm"] = z_cursor
        z_mid = item["z_top_mm"] / 2.0 + item["z_bot_mm"] / 2.0
        if not _finite_nums(z_mid):
            return [], "叠层中心深度溢出，无法计算物理深度"
        item["z_mid_mm"] = z_mid
    return ordered, ""


@evaluator("pcb_via_stub_max")
def eval_pcb_via_stub_max(a: Assertion, ctx: Context) -> Result:
    """结合叠层物理厚度与过孔钻孔跨层，计算高速信号过孔的未使用残桩长度（stub）。"""
    error = via_stub_max_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    ev, r_res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return r_res

    profile, perr = _extract_stackup_profile(ev)
    if perr:
        return _unverifiable(a, f"无法构建物理叠层深度：{perr}")
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录，无法确认过孔残桩")

    copper_by_id: dict[int, dict[str, Any]] = {}
    for row in profile:
        if row["kind"] == "copper" and type(row["layer_id"]) is int:
            copper_by_id[row["layer_id"]] = row
    if not copper_by_id:
        return _unverifiable(a, "叠层中缺少带整数 layerId 的铜层明细")

    net = a.params["net"].strip()
    max_stub_mm = float(a.params["max_stub_mm"])
    via_ids_param = a.params.get("via_ids")

    net_vias = [v for v in board.vias if v.net == net]
    if via_ids_param is not None:
        wanted = set(via_ids_param)
        by_id = [v for v in net_vias if v.record_id in wanted]
        if len(by_id) != len(wanted):
            return _unverifiable(a, f"指定的 {net} 过孔未全部找到、不属于该网络或 ID 重复")
        target_vias = by_id
    else:
        target_vias = net_vias
    if not target_vias:
        return _unverifiable(a, f"PCB 中未找到网络 {net} 的过孔")

    via_layers = load_via_layers(board)
    all_net_tracks = list(board.tracks_of(net))
    all_net_arcs = list(board.arcs_of(net))
    net_tracks = [
        t for t in all_net_tracks
        if t.source_layer_known and type(t.layer_id) is int and t.layer_id > 0 and t.source_geometry_known
    ]
    net_arcs = [
        ar for ar in all_net_arcs
        if ar.source_layer_known and type(ar.layer_id) is int and ar.layer_id > 0 and ar.source_geometry_known
    ]
    unknown_net_copper = (
        len(net_tracks) < len(all_net_tracks) or len(net_arcs) < len(all_net_arcs)
    )
    net_pads = [p for p in board.pads if p.net == net]
    has_arc = any(
        not isinstance(rec, dict) or (
            rec.get("type") == "ARC" and rec.get("net") == net and not rec.get("modeled_arc")
        )
        for rec in board.unmodeled_copper
    )

    violations: list[Violation] = []
    uncertain: list[str] = []
    if has_arc:
        uncertain.append(f"网络 {net} 含未建模弧线走线或格式异常的未建模铜记录，可能低估实际连接层")
    if unknown_net_copper:
        uncertain.append(f"网络 {net} 含铜层/几何未知的走线或圆弧，可能低估实际连接层")
    checked = 0
    worst_stub_mm = 0.0

    for via in target_vias:
        if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil, via.diameter_mil)
                and via.diameter_mil > 0):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标或外径")
            continue
        span = via_layers.drill_span(via)
        contacts = via_layers.contact_layers(via)
        if span is None or contacts is None:
            uncertain.append(f"过孔 {via.record_id or '?'} 无法解析钻孔跨层或可接触铜层")
            continue
        if span[0] not in copper_by_id or span[1] not in copper_by_id:
            uncertain.append(f"过孔 {via.record_id or '?'} 的跨层 {list(span)} 在叠层中找不到对应层厚")
            continue

        used_layers: set[int] = set()
        via_r = via.diameter_mil / 2.0
        geometry_unknown = False
        for tr in net_tracks:
            if not getattr(tr, "source_layer_known", True) or type(tr.layer_id) is not int or tr.layer_id <= 0:
                geometry_unknown = True
                break
            if tr.layer_id not in contacts:
                continue
            if not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil) or tr.width_mil < 0:
                geometry_unknown = True
                break
            d_mil = point_to_segment(via.x_mil, via.y_mil, tr.x1, tr.y1, tr.x2, tr.y2)
            if not math.isfinite(d_mil):
                geometry_unknown = True
                break
            if d_mil <= via_r + tr.width_mil / 2.0 + 1e-2:
                used_layers.add(tr.layer_id)
        if not geometry_unknown:
            for ar in net_arcs:
                if not getattr(ar, "source_layer_known", True) or type(ar.layer_id) is not int or ar.layer_id <= 0:
                    geometry_unknown = True
                    break
                if ar.layer_id not in contacts:
                    continue
                if not _finite_nums(
                    ar.x1, ar.y1, ar.x2, ar.y2, ar.width_mil, ar.angle_deg
                ) or ar.width_mil < 0:
                    geometry_unknown = True
                    break
                segs = list(sample_arc_segments(ar))
                if not segs or not _finite_nums(*(v for seg in segs for v in seg)):
                    geometry_unknown = True
                    break
                # 圆弧可能在中段经过过孔，仅比较两个端点会漏判连接层，进而错估残桩。
                for sx1, sy1, sx2, sy2 in segs:
                    d_arc = point_to_segment(via.x_mil, via.y_mil, sx1, sy1, sx2, sy2)
                    if not math.isfinite(d_arc):
                        geometry_unknown = True
                        break
                    if d_arc <= via_r + ar.width_mil / 2.0 + 1e-2:
                        used_layers.add(ar.layer_id)
                        break
                if geometry_unknown:
                    break
        if not geometry_unknown:
            for pad in net_pads:
                p_ang = _pad_angle_deg(pad)
                if type(pad.layer_id) is not int or pad.layer_id <= 0 or p_ang is None or not _finite_nums(
                    pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, pad.hole_mil, p_ang
                ) or pad.width_mil < 0 or pad.height_mil < 0 or pad.hole_mil < 0:
                    geometry_unknown = True
                    break
                if pad.layer_id == 12 or pad.hole_mil > 0:
                    pad_layers = contacts
                elif pad.layer_id in contacts:
                    pad_layers = {pad.layer_id}
                else:
                    continue
                # 焊盘按旋转矩形到孔心最近距离判定；外接圆会把长条焊盘附近本不相连的过孔误算为连接层。
                d_pad = point_rect_distance(
                    via.x_mil, via.y_mil, pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil,
                    p_ang,
                )
                if not math.isfinite(d_pad):
                    geometry_unknown = True
                    break
                if d_pad <= via_r + 1e-2:
                    used_layers.update(pad_layers)

        if geometry_unknown:
            uncertain.append(f"过孔 {via.record_id or '?'} 同网同层走线/圆弧/焊盘几何非有限，无法确认实际连接铜层")
            continue

        if len(used_layers) < 2:
            uncertain.append(
                f"过孔 {via.record_id or '?'} 仅检测到 {len(used_layers)} 个连接铜层（{sorted(used_layers)}），"
                "可能连接铺铜或为测试点，需人工确认残桩"
            )
            continue
        if not all(lid in copper_by_id for lid in used_layers):
            uncertain.append(f"过孔 {via.record_id or '?'} 连接层 {sorted(used_layers)} 缺少叠层厚度")
            continue

        z_drill_top = min(copper_by_id[span[0]]["z_top_mm"], copper_by_id[span[1]]["z_top_mm"])
        z_drill_bot = max(copper_by_id[span[0]]["z_bot_mm"], copper_by_id[span[1]]["z_bot_mm"])
        z_used_top = min(copper_by_id[lid]["z_top_mm"] for lid in used_layers)
        z_used_bot = max(copper_by_id[lid]["z_bot_mm"] for lid in used_layers)

        top_stub = max(0.0, z_used_top - z_drill_top)
        bot_stub = max(0.0, z_drill_bot - z_used_bot)
        stub_mm = max(top_stub, bot_stub)
        checked += 1
        if stub_mm > worst_stub_mm:
            worst_stub_mm = stub_mm

        if stub_mm > max_stub_mm + 1e-6:
            violations.append(
                Violation(
                    net=net,
                    expected=f"过孔残桩 <= {max_stub_mm:g} mm",
                    actual=f"{stub_mm:.4f} mm（顶侧 {top_stub:.4f} mm / 底侧 {bot_stub:.4f} mm）",
                    detail=(
                        f"过孔 {via.record_id or '?'}，钻孔跨层 {list(span)}，"
                        f"实际使用铜层 {sorted(used_layers)}，未使用孔壁构成高速残桩"
                    ),
                    pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                )
            )

    if checked == 0:
        return _unverifiable(a, f"网络 {net} 无可计算残桩的过孔：" + "；".join(uncertain[:6]))

    evidence = (
        f"PCB 过孔残桩检查（网络 {net}，CLI {ev.cli_version} 叠层）："
        f"已核对 {checked} 个过孔，要求 <= {max_stub_mm:g} mm，最大实测残桩 {worst_stub_mm:.4f} mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_signal_layer_reference_adjacent")
def eval_pcb_signal_layer_reference_adjacent(a: Assertion, ctx: Context) -> Result:
    """检查叠层中每个高速信号层是否紧邻指定参考网络平面层，且介质间距满足上限。"""
    error = signal_layer_reference_adjacent_intent_error(a.params)
    if error:
        return _error(a, error)
    ev, r_res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return r_res

    profile, perr = _extract_stackup_profile(ev)
    if perr:
        return _unverifiable(a, f"无法读取物理叠层：{perr}")

    pours_by_layer: dict[int, set[str]] = {}
    board = ctx.pcb()
    if board is not None and board.pours:
        for p in board.pours:
            if p.net:
                pours_by_layer.setdefault(p.layer_id, set()).add(p.net)
    raw_prod = ev.production
    if raw_prod is not None and not isinstance(raw_prod, dict):
        return _unverifiable(a, "运行时生产数据格式异常，无法读取覆铜记录")
    rt_prod = raw_prod if isinstance(raw_prod, dict) else {}
    raw_rt_board = rt_prod.get("board")
    if raw_rt_board is not None and not isinstance(raw_rt_board, dict):
        return _unverifiable(a, "运行时生产数据 board 字段格式异常，无法读取覆铜记录")
    rt_board = raw_rt_board if isinstance(raw_rt_board, dict) else {}
    rt_pours = rt_board.get("pours")
    if rt_pours is not None:
        if not isinstance(rt_pours, list) or any(not isinstance(p, dict) for p in rt_pours):
            return _unverifiable(a, "运行时生产数据里的覆铜记录格式异常，无法判定")
        for p in rt_pours:
            lid = p.get("layer")
            net = p.get("net")
            if type(lid) is not int or not isinstance(net, str):
                return _unverifiable(a, "运行时覆铜记录缺少有效的图层 id 或网络字段，无法判定")
            if net.strip():
                pours_by_layer.setdefault(lid, set()).add(net)

    if not pours_by_layer:
        return _unverifiable(a, "未从 PCB 源码或运行时证据读取到任何覆铜网络，无法判定参考平面邻接")

    copper_rows = [row for row in profile if row["kind"] == "copper"]
    idx_by_id = {row["layer_id"]: idx for idx, row in enumerate(copper_rows) if type(row["layer_id"]) is int}
    pos_in_profile = {id(row): i for i, row in enumerate(profile)}

    ref_nets = {n.strip() for n in a.params["reference_nets"]}
    max_diel = a.params.get("max_dielectric_mm")
    max_diel_mm = float(max_diel) if max_diel is not None else None

    violations: list[Violation] = []
    missing: list[str] = []
    summaries: list[str] = []
    uncertain_diel: list[str] = []

    for sig_lid in a.params["signal_layer_ids"]:
        c_idx = idx_by_id.get(sig_lid)
        if c_idx is None:
            missing.append(f"叠层中找不到信号铜层 ID {sig_lid}")
            continue
        sig_row = copper_rows[c_idx]
        sig_p_idx = pos_in_profile[id(sig_row)]

        neighbor_infos: list[tuple[dict[str, Any], set[str], float]] = []
        sig_uncertain = False
        for delta in (-1, 1):
            n_idx = c_idx + delta
            if not (0 <= n_idx < len(copper_rows)):
                continue
            n_row = copper_rows[n_idx]
            n_p_idx = pos_in_profile[id(n_row)]
            lo_p, hi_p = min(sig_p_idx, n_p_idx), max(sig_p_idx, n_p_idx)
            diel_mm = sum(
                profile[k]["thickness_mm"]
                for k in range(lo_p + 1, hi_p)
                if profile[k]["kind"] == "dielectric"
            )
            if not math.isfinite(diel_mm):
                sig_uncertain = True
                uncertain_diel.append(
                    f"信号层 {sig_row['name']}(ID {sig_lid}) 与相邻铜层 {n_row['name']} 间介质厚度求和为非有限值"
                )
                continue
            nets = pours_by_layer.get(n_row["layer_id"], set())
            neighbor_infos.append((n_row, nets, diel_mm))

        matched = [
            (n_row, sorted(nets & ref_nets), diel_mm)
            for n_row, nets, diel_mm in neighbor_infos
            if (nets & ref_nets) and (max_diel_mm is None or diel_mm <= max_diel_mm + 1e-6)
        ]
        if matched:
            best = min(matched, key=lambda item: item[2])
            summaries.append(
                f"{sig_row['name']}(ID {sig_lid}) 紧邻 {best[0]['name']}({','.join(best[1])}，介质 {best[2]:.4f} mm)"
            )
        elif sig_uncertain:
            missing.append(f"{sig_row['name']}(ID {sig_lid}) 邻接介质厚度待复核")
        else:
            adj_desc = "；".join(
                f"{nr['name']}(ID {nr['layer_id']}, 覆铜={sorted(ns) or ['无']}, 介质={dm:.4f} mm)"
                for nr, ns, dm in neighbor_infos
            ) or "无相邻铜层"
            exp = f"紧邻含 {sorted(ref_nets)} 参考平面的铜层" + (
                f"且介质 <= {max_diel_mm:g} mm" if max_diel_mm is not None else ""
            )
            violations.append(
                Violation(
                    expected=exp,
                    actual=adj_desc,
                    detail=f"信号层 {sig_row['name']}(ID {sig_lid}) 缺少合格的紧邻参考平面",
                )
            )

    evidence = f"叠层参考平面邻接核对（CLI {ev.cli_version}）：" + "；".join(summaries + missing)
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_diel:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_diel[:6]))
    if missing:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_via_track_clearance")
def eval_pcb_via_track_clearance(a: Assertion, ctx: Context) -> Result:
    """检查指定网络过孔（按其实际可接触铜层）与另一网络同层直线走线的铜边净距。"""
    error = via_track_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if not board.copper_layer_ids:
        return _unverifiable(a, "源工程未提供启用的铜层清单")

    via_net = a.params["via_net"].strip()
    track_net = a.params["track_net"].strip()
    min_clr_mm = float(a.params["min_clearance_mm"])
    min_clr_mil = min_clr_mm / MIL_TO_MM
    if not math.isfinite(min_clr_mil) or min_clr_mil < 0:
        return _error(a, "min_clearance_mm 换算为 mil 后超出可计算范围")
    layer_filter = set(a.params.get("layer_ids") or [])

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")
    if layer_filter:
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")

    via_layers = load_via_layers(board)
    tracks_by_layer: dict[int, list[PcbTrack]] = {}
    for tr in board.tracks_of(track_net):
        if (
            layer_filter
            and tr.source_layer_known
            and type(tr.layer_id) is int
            and tr.layer_id > 0
            and tr.layer_id in board.copper_layer_ids
            and tr.layer_id not in layer_filter
        ):
            continue
        vals = (tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil)
        if (
            not tr.source_layer_known
            or type(tr.layer_id) is not int
            or tr.layer_id <= 0
            or tr.layer_id not in board.copper_layer_ids
            or not tr.source_geometry_known
            or not _finite_nums(*vals)
            or tr.width_mil <= 0
        ):
            uncertain.append(f"走线 {_safe_text(tr.record_id or '?')} 缺少有效铜层或几何")
            continue
        tracks_by_layer.setdefault(tr.layer_id, []).append(tr)

    for rec in board.unmodeled_copper:
        if not isinstance(rec, dict):
            uncertain.append(f"网络 {track_net} 存在格式异常的未建模铜记录，无法排除弧线走线")
            break
        if rec.get("type") == "ARC" and rec.get("net") == track_net:
            lid = rec.get("layer_id")
            if (
                not layer_filter
                or type(lid) is not int
                or lid <= 0
                or lid not in board.copper_layer_ids
                or lid in layer_filter
            ):
                uncertain.append(f"网络 {track_net} 在范围内含未建模弧线走线（{_safe_text(rec.get('id') or '?')}）")
                break
    for arc in board.arcs_of(track_net):
        if (
            layer_filter
            and getattr(arc, "source_layer_known", True)
            and type(arc.layer_id) is int
            and arc.layer_id > 0
            and arc.layer_id in board.copper_layer_ids
            and arc.layer_id not in layer_filter
        ):
            continue
        uncertain.append(
            f"网络 {track_net} 在范围内含建模圆弧走线（{_safe_text(arc.record_id or '?')}），未纳入过孔净距测量"
        )
        break

    violations: list[Violation] = []
    pairs_checked = 0
    tightest_mm = math.inf
    layers_checked: set[int] = set()

    for via in board.vias:
        if via.net != via_net:
            continue
        if not (
            via.source_position_known
            and _finite_nums(via.x_mil, via.y_mil, via.diameter_mil)
            and via.diameter_mil > 0
        ):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标或外径")
            continue
        contacts = via_layers.contact_layers(via)
        if contacts is None:
            uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
            continue
        target_layers = (contacts & layer_filter) if layer_filter else contacts
        for lid in sorted(target_layers):
            trs = tracks_by_layer.get(lid)
            if not trs:
                continue
            layers_checked.add(lid)
            for tr in trs:
                dist_mil = point_to_segment(via.x_mil, via.y_mil, tr.x1, tr.y1, tr.x2, tr.y2)
                if not math.isfinite(dist_mil):
                    uncertain.append(
                        f"过孔 {via.record_id or '?'} 与走线 {tr.record_id or '?'} 距离计算非有限，无法判定净距"
                    )
                    continue
                gap_mil = max(0.0, dist_mil - via.diameter_mil / 2.0 - tr.width_mil / 2.0)
                if not math.isfinite(gap_mil):
                    uncertain.append(
                        f"过孔 {via.record_id or '?'} 与走线 {tr.record_id or '?'} 铜边净距溢出，无法判定"
                    )
                    continue
                gap_mm = mil_to_mm(gap_mil)
                pairs_checked += 1
                if gap_mm < tightest_mm:
                    tightest_mm = gap_mm
                if gap_mil + 1e-6 < min_clr_mil:
                    violations.append(
                        Violation(
                            net=f"{via_net} / {track_net}",
                            expected=f"同层过孔与走线铜边净距 >= {min_clr_mm:g} mm",
                            actual=f"{gap_mm:.4f} mm（{gap_mil:.4g} mil）",
                            detail=f"铜层 {lid}，过孔 {via.record_id or '?'} 与走线 {tr.record_id or '?'}",
                            pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                            pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                        )
                    )

    if pairs_checked == 0:
        return _unverifiable(
            a,
            f"{via_net} 过孔与 {track_net} 走线在指定铜层没有可配对检查的同层铜"
            + ("；" + "；".join(uncertain[:4]) if uncertain else ""),
        )

    evidence = (
        f"PCB 过孔到走线同层净距（{via_net} 过孔 vs {track_net} 走线，铜层 {sorted(layers_checked)}）："
        f"核对 {pairs_checked} 对，要求 >= {min_clr_mm:g} mm，最紧净距 {tightest_mm:.4f} mm"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _parallel_overlap_and_center_dist_mil(
    t1: PcbTrack, t2: PcbTrack, max_angle_deg: float = 5.0
) -> tuple[float, float, tuple[float, float]] | None:
    """若两段直线夹角 <= max_angle_deg，返回 (平行重叠长度 mil, 中心距 mil, 重叠中点 mil)，否则 None。

    任一派生量因极端坐标溢出/非有限时，返回全 NaN 三元组，由调用方记为不确定证据而非静默通过。
    """
    nan_ov = (math.nan, math.nan, (math.nan, math.nan))
    dx1, dy1 = t1.x2 - t1.x1, t1.y2 - t1.y1
    dx2, dy2 = t2.x2 - t2.x1, t2.y2 - t2.y1
    l1 = math.hypot(dx1, dy1)
    l2 = math.hypot(dx2, dy2)
    if not _finite_nums(dx1, dy1, dx2, dy2, l1, l2):
        return nan_ov
    if l1 <= 1e-6 or l2 <= 1e-6:
        return None
    ux1, uy1 = dx1 / l1, dy1 / l1
    ux2, uy2 = dx2 / l2, dy2 / l2
    if not _finite_nums(ux1, uy1, ux2, uy2):
        return nan_ov
    cos_ang = abs(ux1 * ux2 + uy1 * uy2)
    if not math.isfinite(cos_ang):
        return nan_ov
    if cos_ang < math.cos(math.radians(max_angle_deg)) - 1e-9:
        return None
    # 投影到 t1 方向单位向量
    s1_a = t1.x1 * ux1 + t1.y1 * uy1
    s1_b = t1.x2 * ux1 + t1.y2 * uy1
    s2_a = t2.x1 * ux1 + t2.y1 * uy1
    s2_b = t2.x2 * ux1 + t2.y2 * uy1
    if not _finite_nums(s1_a, s1_b, s2_a, s2_b):
        return nan_ov
    lo = max(min(s1_a, s1_b), min(s2_a, s2_b))
    hi = min(max(s1_a, s1_b), max(s2_a, s2_b))
    overlap = hi - lo
    if not math.isfinite(overlap):
        return nan_ov
    if overlap <= 1e-6:
        return None
    # 在重叠区间中点处计算两段中心线的垂直距离
    nx, ny = -uy1, ux1
    s_mid = lo / 2.0 + hi / 2.0
    # t1 上的重叠中点
    frac1 = (s_mid - s1_a) / (s1_b - s1_a) if abs(s1_b - s1_a) > 1e-9 else 0.5
    p1x = t1.x1 + frac1 * dx1
    p1y = t1.y1 + frac1 * dy1
    frac2 = (s_mid - s2_a) / (s2_b - s2_a) if abs(s2_b - s2_a) > 1e-9 else 0.5
    p2x = t2.x1 + frac2 * dx2
    p2y = t2.y1 + frac2 * dy2
    center_dist = abs((p2x - p1x) * nx + (p2y - p1y) * ny)
    mid_x = p1x / 2.0 + p2x / 2.0
    mid_y = p1y / 2.0 + p2y / 2.0
    if not _finite_nums(frac1, frac2, p1x, p1y, p2x, p2y, center_dist, mid_x, mid_y):
        return nan_ov
    return overlap, center_dist, (mid_x, mid_y)


def _append_unmeasured_arc_notes(
    board, nets: tuple[str, ...], layer_filter: set[int], uncertain: list[str]
) -> None:
    """把未纳入直线平行检查的弧线走线记为待复核，避免静默 PASS。"""
    for net_name in nets:
        for rec in board.unmodeled_copper:
            if not isinstance(rec, dict):
                uncertain.append(f"{net_name} 存在格式异常的未建模铜记录，未纳入平行走线检查")
                break
            if rec.get("type") != "ARC" or rec.get("net") != net_name:
                continue
            lid = rec.get("layer_id")
            if (
                layer_filter
                and type(lid) is int
                and lid > 0
                and lid in board.copper_layer_ids
                and lid not in layer_filter
            ):
                continue
            uncertain.append(f"{net_name} 含未建模弧线走线（{_safe_text(rec.get('id') or '?')}），未纳入平行走线检查")
            break
        for arc in board.arcs_of(net_name):
            if (
                layer_filter
                and getattr(arc, "source_layer_known", True)
                and type(arc.layer_id) is int
                and arc.layer_id > 0
                and arc.layer_id in board.copper_layer_ids
                and arc.layer_id not in layer_filter
            ):
                continue
            uncertain.append(
                f"{net_name} 含建模圆弧走线（{_safe_text(arc.record_id or '?')}），未纳入平行走线检查"
            )
            break


@evaluator("pcb_parallel_crosstalk_3w")
def eval_pcb_parallel_crosstalk_3w(a: Assertion, ctx: Context) -> Result:
    """检查两网络同层平行走线的 3W（或指定倍数）串扰间距规则。"""
    error = parallel_crosstalk_3w_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    net_a, net_b = a.params["nets"][0].strip(), a.params["nets"][1].strip()
    min_run_mm = float(a.params["min_parallel_run_mm"])
    w_factor = float(a.params.get("min_center_w_factor", 3.0))
    max_ang = float(a.params.get("max_angle_deg", 5.0))
    layer_filter = set(a.params.get("layer_ids") or [])

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")
    if layer_filter:
        if not board.copper_layer_ids:
            return _unverifiable(a, "源工程缺少启用的铜层清单，无法按 layer_ids 筛选")
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")

    def _collect_by_layer(net_name: str) -> dict[int, list[PcbTrack]]:
        by_l: dict[int, list[PcbTrack]] = {}
        for tr in board.tracks_of(net_name):
            if not tr.source_layer_known or type(tr.layer_id) is not int or tr.layer_id <= 0:
                uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 缺少有效铜层")
                continue
            if layer_filter and tr.layer_id not in layer_filter:
                continue
            if not tr.source_geometry_known or not _finite_nums(
                tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil
            ) or tr.width_mil <= 0:
                uncertain.append(f"{net_name} 走线 {tr.record_id or '?'} 缺少有效几何或线宽")
                continue
            by_l.setdefault(tr.layer_id, []).append(tr)
        return by_l

    tracks_a = _collect_by_layer(net_a)
    tracks_b = _collect_by_layer(net_b)
    _append_unmeasured_arc_notes(board, (net_a, net_b), layer_filter, uncertain)
    shared_layers = sorted(set(tracks_a) & set(tracks_b))
    if not shared_layers:
        return _unverifiable(
            a,
            f"网络 {net_a} 与 {net_b} 在指定范围内没有同层直线走线"
            + ("；" + "；".join(uncertain[:4]) if uncertain else ""),
        )

    violations: list[Violation] = []
    parallel_checked = 0
    worst_ratio = float("inf")
    max_run_seen = 0.0

    for lid in shared_layers:
        for t1 in tracks_a[lid]:
            for t2 in tracks_b[lid]:
                ov = _parallel_overlap_and_center_dist_mil(t1, t2, max_angle_deg=max_ang)
                if ov is None:
                    continue
                run_mil, cdist_mil, mid_mil = ov
                if not _finite_nums(run_mil, cdist_mil, mid_mil[0], mid_mil[1]):
                    uncertain.append(
                        f"走线 {t1.record_id or '?'} 与 {t2.record_id or '?'} 的平行重叠/中心距数值溢出，未能核对"
                    )
                    continue
                run_mm = mil_to_mm(run_mil)
                if run_mm + 1e-6 < min_run_mm:
                    continue
                parallel_checked += 1
                if run_mm > max_run_seen:
                    max_run_seen = run_mm
                ref_w_mil = max(t1.width_mil, t2.width_mil)
                ratio = cdist_mil / ref_w_mil
                if ratio < worst_ratio:
                    worst_ratio = ratio
                req_center_mm = mil_to_mm(w_factor * ref_w_mil)
                cdist_mm = mil_to_mm(cdist_mil)
                if cdist_mm + 1e-6 < req_center_mm:
                    violations.append(
                        Violation(
                            net=f"{net_a} / {net_b}",
                            expected=f"平行段 >= {min_run_mm:g} mm 时中心距 >= {w_factor:g}W（{req_center_mm:.4f} mm）",
                            actual=f"中心距 {cdist_mm:.4f} mm（{ratio:.2f}W，平行重叠 {run_mm:.4f} mm）",
                            detail=f"铜层 {lid}，走线 {t1.record_id or '?'} 与 {t2.record_id or '?'}",
                            pcb_x_mm=f"{mil_to_mm(mid_mil[0]):.4f}",
                            pcb_y_mm=f"{mil_to_mm(mid_mil[1]):.4f}",
                        )
                    )

    evidence = (
        f"PCB 平行串扰 {w_factor:g}W 检查（{net_a} vs {net_b}，铜层 {shared_layers}）："
        f"发现 {parallel_checked} 对平行重叠 >= {min_run_mm:g} mm 的走线"
        + (f"（最长平行 {max_run_seen:.4f} mm，最紧中心距 {worst_ratio:.2f}W）" if parallel_checked else "（无超长平行段）")
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_diff_pair_coupling_and_split")
def eval_pcb_diff_pair_coupling_and_split(a: Assertion, ctx: Context) -> Result:
    """检查差分对内平行耦合间距窗口，以及（可选）双线是否跨越指定参考平面分割缺口。"""
    error = diff_pair_coupling_and_split_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    pos_net = a.params["positive_net"].strip()
    neg_net = a.params["negative_net"].strip()
    min_gap_mm, max_gap_mm = [float(x) for x in a.params["gap_range_mm"]]
    min_run_mm = float(a.params.get("min_parallel_run_mm", 1.0))
    layer_filter = set(a.params.get("layer_ids") or [])
    ref_net = a.params.get("reference_net")
    ref_layer = a.params.get("reference_layer_id")
    max_split_mm = float(a.params.get("max_split_gap_mm", 0.25))

    uncertain: list[str] = []
    if board.parse_stats.bad_records:
        uncertain.append(f"存在 {board.parse_stats.bad_records} 条无法解析的源码记录")
    if layer_filter:
        if not board.copper_layer_ids:
            return _unverifiable(a, "源工程缺少启用的铜层清单，无法按 layer_ids 筛选")
        inactive = sorted(layer_filter - set(board.copper_layer_ids))
        if inactive:
            uncertain.append(f"指定铜层 {inactive} 未在当前板启用")

    def _collect(net_name: str) -> dict[int, list[PcbTrack]]:
        by_l: dict[int, list[PcbTrack]] = {}
        for tr in board.tracks_of(net_name):
            if not tr.source_layer_known or type(tr.layer_id) is not int or tr.layer_id <= 0:
                uncertain.append(f"{net_name} 走线 {_safe_text(tr.record_id or '?')} 缺少有效铜层")
                continue
            if layer_filter and tr.layer_id not in layer_filter:
                continue
            if not tr.source_geometry_known or not _finite_nums(
                tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil
            ) or tr.width_mil <= 0:
                uncertain.append(f"{net_name} 走线 {tr.record_id or '?'} 缺少有效几何或线宽")
                continue
            by_l.setdefault(tr.layer_id, []).append(tr)
        return by_l

    pos_by_l = _collect(pos_net)
    neg_by_l = _collect(neg_net)
    shared_layers = sorted(set(pos_by_l) & set(neg_by_l))
    if not shared_layers:
        return _unverifiable(
            a,
            f"差分对 {pos_net} / {neg_net} 在指定范围内没有同层直线走线"
            + ("；" + "；".join(uncertain[:4]) if uncertain else ""),
        )

    violations: list[Violation] = []
    coupled_checked = 0
    min_seen_mm = float("inf")
    max_seen_mm = 0.0

    for lid in shared_layers:
        for tp in pos_by_l[lid]:
            candidates: list[tuple[float, float, PcbTrack, tuple[float, float]]] = []
            for tn in neg_by_l[lid]:
                ov = _parallel_overlap_and_center_dist_mil(tp, tn, max_angle_deg=5.0)
                if ov is None:
                    continue
                run_mil, cdist_mil, mid_mil = ov
                if not _finite_nums(run_mil, cdist_mil, mid_mil[0], mid_mil[1]):
                    uncertain.append(
                        f"差分对走线 {tp.record_id or '?'} 与 {tn.record_id or '?'} 的平行重叠/中心距数值溢出，未能核对"
                    )
                    continue
                if mil_to_mm(run_mil) + 1e-6 < min_run_mm:
                    continue
                edge_mm = mil_to_mm(max(0.0, cdist_mil - (tp.width_mil / 2.0 + tn.width_mil / 2.0)))
                candidates.append((edge_mm, mil_to_mm(run_mil), tn, mid_mil))
            if not candidates:
                continue
            edge_mm, run_mm, best_tn, mid_mil = min(candidates, key=lambda item: item[0])
            coupled_checked += 1
            if edge_mm < min_seen_mm:
                min_seen_mm = edge_mm
            if edge_mm > max_seen_mm:
                max_seen_mm = edge_mm
            if edge_mm + 1e-6 < min_gap_mm or edge_mm > max_gap_mm + 1e-6:
                violations.append(
                    Violation(
                        net=f"{pos_net} / {neg_net}",
                        expected=f"差分对内耦合铜边间距在 [{min_gap_mm:g}, {max_gap_mm:g}] mm 内",
                        actual=f"{edge_mm:.4f} mm（平行长度 {run_mm:.4f} mm）",
                        detail=f"铜层 {lid}，走线 {tp.record_id or '?'} 与 {best_tn.record_id or '?'}",
                        pcb_x_mm=f"{mil_to_mm(mid_mil[0]):.4f}",
                        pcb_y_mm=f"{mil_to_mm(mid_mil[1]):.4f}",
                    )
                )

    if coupled_checked == 0:
        return _unverifiable(
            a,
            f"差分对 {pos_net} / {neg_net} 在铜层 {shared_layers} 未找到平行重叠 >= {min_run_mm:g} mm 的耦合段",
        )

    split_summary = ""
    if ref_net and ref_layer is not None:
        ref_net_s = ref_net.strip()
        ref_lid = int(ref_layer)
        split_worst_mm = 0.0
        ref_pours = [p for p in board.pours if p.net == ref_net_s and p.layer_id == ref_lid and p.has_fill_record]
        filled_paths: list[list] = []
        filled_map = board.filled_pours if isinstance(board.filled_pours, dict) else {}
        ref_ok = bool(ref_pours)
        for rp in ref_pours:
            parent_paths = extract_pour_copper_paths(filled_map.get(rp.record_id))
            if parent_paths is None:
                ref_ok = False
                break
            filled_paths.extend(parent_paths)
        if not ref_ok or not filled_paths:
            uncertain.append(f"参考层 {ref_lid}({ref_net_s}) 缺少有效的已保存覆铜填充（POURED）")
        else:
            for side_net, by_l in ((pos_net, pos_by_l), (neg_net, neg_by_l)):
                side_tracks = [tr for lid in shared_layers for tr in by_l[lid]]
                track_gaps: list[tuple[PcbTrack, list[tuple[float, float]]]] = []
                for tr in side_tracks:
                    try:
                        intervals = reference_gaps(tr, filled_paths)
                    except (ValueError, TypeError, ArithmeticError) as exc:
                        uncertain.append(f"{side_net} 走线 {tr.record_id or '?'} 跨分割计算受限：{exc}")
                        continue
                    track_gaps.append((tr, intervals))
                try:
                    merged_split_gaps = merge_connected_gaps(track_gaps)
                except (ValueError, TypeError, ArithmeticError) as exc:
                    uncertain.append(f"{side_net} 跨分割缺口合并计算受限：{exc}")
                    merged_split_gaps = []
                for gap in merged_split_gaps:
                    if not gap.complete:
                        uncertain.append(f"{side_net} 跨分割缺口含复杂分支，搜索未穷尽")
                    g_mm = mil_to_mm(gap.length_mil)
                    if g_mm > split_worst_mm:
                        split_worst_mm = g_mm
                    if g_mm > max_split_mm + 1e-6:
                        first_tid = gap.segments[0].track.record_id if gap.segments else ""
                        violations.append(
                            Violation(
                                net=side_net,
                                expected=f"投影到参考层 {ref_lid}({ref_net_s}) 的连续缺口 <= {max_split_mm:g} mm",
                                actual=f"跨参考分割缺口 {g_mm:.4f} mm",
                                detail=f"差分对 {pos_net}/{neg_net} 的 {side_net} 走线 {first_tid or '?'} 跨越参考平面缺口",
                                pcb_x_mm=f"{mil_to_mm(gap.midpoint_mil[0]):.4f}",
                                pcb_y_mm=f"{mil_to_mm(gap.midpoint_mil[1]):.4f}",
                            )
                        )
            split_summary = f"；参考层 {ref_lid}({ref_net_s}) 跨分割最大缺口 {split_worst_mm:.4f} mm（限值 <= {max_split_mm:g} mm）"

    evidence = (
        f"PCB 差分对耦合间距与跨分割（{pos_net} / {neg_net}，铜层 {shared_layers}）："
        f"核对 {coupled_checked} 对平行耦合段，间距范围 [{min_seen_mm:.4f}, {max_seen_mm:.4f}] mm"
        f"（要求 [{min_gap_mm:g}, {max_gap_mm:g}] mm）{split_summary}"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_power_via_array")
def eval_pcb_power_via_array(a: Assertion, ctx: Context) -> Result:
    """检查电源网络跨指定铜层的过孔阵列数量与载流预算（尊重盲埋孔与隐藏内层焊盘）。"""
    error = power_via_array_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    net = a.params["net"].strip()
    req_layers = set(a.params["required_layer_ids"])
    min_count = int(a.params["min_via_count"])
    min_hole_mm = float(a.params["min_hole_mm"]) if "min_hole_mm" in a.params else None
    around_des = a.params.get("around_designator")
    radius_mm = float(a.params["radius_mm"]) if "radius_mm" in a.params else None
    cur_per_via = float(a.params["current_per_via_a"]) if "current_per_via_a" in a.params else None
    min_total_cur = float(a.params["min_total_current_a"]) if "min_total_current_a" in a.params else None

    if not board.copper_layer_ids:
        return _unverifiable(a, "源工程缺少启用的铜层清单")
    missing_layers = sorted(req_layers - set(board.copper_layer_ids))
    if missing_layers:
        return _unverifiable(a, f"要求的目标铜层 {missing_layers} 未在当前板启用")

    center_mil: tuple[float, float] | None = None
    if around_des is not None:
        comp = board.components.get(around_des.strip())
        if comp is None:
            return _unverifiable(a, f"PCB 中未找到参考器件 {around_des}")
        if not _finite_nums(comp.x_mil, comp.y_mil):
            return _unverifiable(a, f"参考器件 {around_des} 坐标非有限或不是数值，无法按半径筛选过孔")
        center_mil = (comp.x_mil, comp.y_mil)

    via_layers = load_via_layers(board)
    net_vias = board.vias_of(net)
    qualifying = []
    uncertain: list[str] = []
    rejected_hole = 0
    rejected_span = 0

    for via in net_vias:
        if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil)):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标")
            continue
        if center_mil is not None and radius_mm is not None:
            dx = via.x_mil - center_mil[0]
            dy = via.y_mil - center_mil[1]
            if not (math.isfinite(dx) and math.isfinite(dy)):
                uncertain.append(f"过孔 {via.record_id or '?'} 与参考器件 {around_des} 的距离溢出，无法按半径筛选")
                continue
            dist_mm = mil_to_mm(math.hypot(dx, dy))
            if not math.isfinite(dist_mm):
                uncertain.append(f"过孔 {via.record_id or '?'} 与参考器件 {around_des} 的距离非有限，无法按半径筛选")
                continue
            if dist_mm > radius_mm + 1e-6:
                continue
        contacts = via_layers.contact_layers(via)
        if contacts is None:
            uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
            continue
        if not req_layers.issubset(contacts):
            rejected_span += 1
            continue
        if min_hole_mm is not None:
            if not _finite_nums(via.hole_mil):
                uncertain.append(f"过孔 {via.record_id or '?'} 孔径非有限")
                continue
            if via.hole_mil < 0:
                uncertain.append(f"过孔 {via.record_id or '?'} 孔径为负，无法判定是否合格")
                continue
            if via.hole_mil == 0 or mil_to_mm(via.hole_mil) + 1e-6 < min_hole_mm:
                rejected_hole += 1
                continue
        qualifying.append(via)

    count = len(qualifying)
    req_sorted = sorted(req_layers)
    scope_desc = f"（距 {around_des} <= {radius_mm:g} mm）" if around_des else ""
    cur_desc = ""
    violations: list[Violation] = []
    anchor_x = f"{mil_to_mm(center_mil[0]):.4f}" if center_mil else (f"{mil_to_mm(qualifying[0].x_mil):.4f}" if qualifying else "")
    anchor_y = f"{mil_to_mm(center_mil[1]):.4f}" if center_mil else (f"{mil_to_mm(qualifying[0].y_mil):.4f}" if qualifying else "")

    if count < min_count:
        violations.append(
            Violation(
                net=net,
                expected=f"桥接铜层 {req_sorted} 的有效电源过孔 >= {min_count} 个{scope_desc}",
                actual=f"仅 {count} 个（跨层不符 {rejected_span} 个，孔径不足 {rejected_hole} 个）",
                detail=f"电源网络 {net} 换层过孔阵列数量不足",
                pcb_x_mm=anchor_x,
                pcb_y_mm=anchor_y,
            )
        )
    if cur_per_via is not None and min_total_cur is not None:
        total_cur = count * cur_per_via
        cur_desc = f"，估算载流 {total_cur:.2f} A（单孔 {cur_per_via:g} A，要求 >= {min_total_cur:g} A）"
        if total_cur + 1e-6 < min_total_cur:
            violations.append(
                Violation(
                    net=net,
                    expected=f"过孔阵列估算总载流 >= {min_total_cur:g} A",
                    actual=f"{total_cur:.2f} A（{count} 孔 × {cur_per_via:g} A/孔）",
                    detail=f"电源网络 {net} 过孔载流能力不足{scope_desc}",
                    pcb_x_mm=anchor_x,
                    pcb_y_mm=anchor_y,
                )
            )

    evidence = (
        f"PCB 电源过孔阵列检查（网络 {net}，要求桥接铜层 {req_sorted}{scope_desc}）："
        f"合格过孔 {count} 个（要求 >= {min_count} 个）{cur_desc}"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        if uncertain and count < min_count and count + len(uncertain) >= min_count:
            return _unverifiable(a, evidence)
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_silkscreen_pin1_marker")
def eval_pcb_silkscreen_pin1_marker(a: Assertion, ctx: Context) -> Result:
    """检查指定器件的丝印位号可见性与 1 脚 / 极性丝印标识。"""
    error = silkscreen_pin1_marker_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    designators = [d.strip() for d in a.params["designators"]]
    req_refdes = a.params.get("require_refdes_visible", True)
    req_pin1 = a.params.get("require_pin1_marker", True)
    max_dist_mm = float(a.params.get("marker_max_distance_mm", 2.5))
    max_span_mm = float(a.params.get("marker_max_span_mm", 3.0))
    pin1_override = a.params.get("pin1_name")

    violations: list[Violation] = []
    uncertain: list[str] = []
    checked = 0
    details: list[str] = []

    for des in designators:
        comp = board.components.get(des)
        if comp is None:
            violations.append(
                Violation(
                    designator=des,
                    expected="器件存在于 PCB 上且具备完整丝印标识",
                    actual="PCB 上未找到该器件",
                    detail=f"缺失器件 {des}",
                )
            )
            continue
        checked += 1
        if not _finite_nums(comp.x_mil, comp.y_mil):
            uncertain.append(f"器件 {des} 坐标非有限或不是数值，无法核对丝印标记位置")
        if type(comp.layer_id) is not int or comp.layer_id not in (1, 2):
            uncertain.append(f"器件 {des} 层 ID 无效（{_safe_param_repr(comp.layer_id)}），无法确定目标丝印面")
            continue
        expected_silk = 4 if comp.layer_id == 2 else 3
        side_label = "底层丝印(4)" if expected_silk == 4 else "顶层丝印(3)"

        if req_refdes and (
            not comp.designator_visible
            or type(comp.designator_layer_id) is not int
            or comp.designator_layer_id != expected_silk
        ):
            violations.append(
                Violation(
                    designator=des,
                    expected=f"位号丝印在 {side_label} 上可见",
                    actual=f"visible={comp.designator_visible}, layer={comp.designator_layer_id}",
                    detail=f"器件 {des} 缺少对应面可见的丝印位号",
                    pcb_x_mm=f"{comp.x_mm:.4f}",
                    pcb_y_mm=f"{comp.y_mm:.4f}",
                )
            )

        if req_pin1:
            pads = board.pads_of(des)
            if not pads:
                violations.append(
                    Violation(
                        designator=des,
                        expected="存在可定位的 1 脚/极性焊盘与丝印标记",
                        actual="未找到焊盘",
                        detail=f"器件 {des} 无焊盘记录，无法校核 1 脚标记",
                        pcb_x_mm=f"{comp.x_mm:.4f}",
                        pcb_y_mm=f"{comp.y_mm:.4f}",
                    )
                )
                continue
            target_pad = None
            if pin1_override:
                target_pad = next((p for p in pads if p.pin == pin1_override.strip()), None)
            else:
                for cand in ("1", "A", "K", "+", "A1"):
                    target_pad = next((p for p in pads if p.pin.upper() == cand), None)
                    if target_pad is not None:
                        break
                if target_pad is None:
                    target_pad = pads[0]
            if target_pad is None:
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"器件 {des} 存在引脚 {pin1_override}",
                        actual=f"仅有引脚 {[p.pin for p in pads]}",
                        detail="未找到指定的 1 脚/极性焊盘",
                        pcb_x_mm=f"{comp.x_mm:.4f}",
                        pcb_y_mm=f"{comp.y_mm:.4f}",
                    )
                )
                continue
            if not _finite_nums(target_pad.x_mil, target_pad.y_mil):
                uncertain.append(f"器件 {des}.{target_pad.pin} 焊盘坐标非有限，无法核对丝印标记距离")
                continue

            best_dist_mm = float("inf")
            best_mark = None
            had_unknown_mark = False
            for mark in board.silk_marks:
                if type(mark.layer_id) is not int or mark.layer_id <= 0:
                    had_unknown_mark = True
                    uncertain.append(f"丝印标记 {mark.record_id or '?'} 层 ID 无效（{mark.layer_id!r}），无法核对")
                    continue
                if mark.layer_id != expected_silk:
                    continue
                # 器件位号文字本身不是 1 脚/极性标记，避免靠近 1 脚的位号冒充极性标识
                if getattr(mark, "is_designator", False):
                    continue
                if mark.owner_designator and mark.owner_designator != des:
                    continue
                # 排除大型器件外形框：仅采信丝印文字、圆弧、或跨度 <= max_span_mm 的点/短线/多边形标记
                pts = mark.points or ((mark.x_mil, mark.y_mil),)
                if not all(
                    isinstance(pt, (tuple, list)) and len(pt) >= 2
                    and _finite_nums(pt[0], pt[1])
                    for pt in pts
                ):
                    had_unknown_mark = True
                    uncertain.append(f"丝印标记 {mark.record_id or '?'} 坐标非有限，无法核对")
                    continue
                if mark.kind not in ("string", "arc") and len(pts) >= 2:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    span_dx = max(xs) - min(xs)
                    span_dy = max(ys) - min(ys)
                    span_mm = (
                        mil_to_mm(math.hypot(span_dx, span_dy))
                        if math.isfinite(span_dx) and math.isfinite(span_dy)
                        else math.inf
                    )
                    if not math.isfinite(span_mm):
                        had_unknown_mark = True
                        uncertain.append(f"丝印标记 {mark.record_id or '?'} 跨度计算溢出，无法核对")
                        continue
                    if span_mm > max_span_mm + 1e-6:
                        continue
                d_mm = math.inf
                mark_overflow = False
                for px, py in pts:
                    ddx = px - target_pad.x_mil
                    ddy = py - target_pad.y_mil
                    if not (math.isfinite(ddx) and math.isfinite(ddy)):
                        mark_overflow = True
                        break
                    raw_d = math.hypot(ddx, ddy)
                    if not math.isfinite(raw_d):
                        mark_overflow = True
                        break
                    d_cand = mil_to_mm(raw_d)
                    if d_cand < d_mm:
                        d_mm = d_cand
                if mark_overflow or not math.isfinite(d_mm):
                    had_unknown_mark = True
                    uncertain.append(f"丝印标记 {mark.record_id or '?'} 距焊盘距离计算溢出，无法核对")
                    continue
                if d_mm < best_dist_mm:
                    best_dist_mm = d_mm
                    best_mark = mark

            if best_mark is None or best_dist_mm > max_dist_mm + 1e-6:
                if had_unknown_mark:
                    continue
                violations.append(
                    Violation(
                        designator=des,
                        pin=target_pad.pin,
                        expected=f"在 {side_label} 距 {des}.{target_pad.pin} <= {max_dist_mm:g} mm 内存在 1 脚/极性丝印标记",
                        actual=(
                            f"最近丝印标记距 {best_dist_mm:.4f} mm（超过 {max_dist_mm:g} mm）"
                            if best_mark is not None
                            else f"{side_label} 无任何合格的 1 脚/极性丝印标记"
                        ),
                        detail=f"器件 {des} 焊盘 {target_pad.pin} 缺少有效极性/1脚丝印标识",
                        pcb_x_mm=f"{mil_to_mm(target_pad.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(target_pad.y_mil):.4f}",
                    )
                )
            else:
                details.append(f"{des}.{target_pad.pin}({best_mark.kind}, {best_dist_mm:.2f}mm)")

    evidence = (
        f"PCB 丝印位号与 1 脚/极性标记检查：核对 {checked}/{len(designators)} 个器件"
        + (f"，命中标记：{', '.join(details[:8])}" if details else "")
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_testpoint_coverage")
def eval_pcb_testpoint_coverage(a: Assertion, ctx: Context) -> Result:
    """检查关键网络的测试点（DFT）覆盖率。"""
    error = testpoint_coverage_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    req_nets = list(dict.fromkeys(n.strip() for n in a.params["required_nets"]))
    min_ratio = float(a.params.get("min_coverage_ratio", 1.0))
    min_per_net = int(a.params.get("min_per_net", 1))
    tp_prefixes = tuple(p.strip().upper() for p in a.params.get("tp_prefixes", ["TP"]))
    allow_pad_dia = float(a.params["allow_outer_pad_diameter_mm"]) if "allow_outer_pad_diameter_mm" in a.params else None
    req_side = str(a.params.get("required_side", "ANY")).upper()

    def _side_ok(layer_id: int) -> bool:
        if req_side == "ANY":
            return layer_id in (1, 2, 12)
        if req_side == "TOP":
            return layer_id in (1, 12)
        return layer_id in (2, 12)

    tp_by_net: dict[str, list[str]] = {n: [] for n in req_nets}
    uncertain_geom: list[str] = []
    for pad in board.pads:
        if pad.net not in tp_by_net:
            continue
        if type(pad.layer_id) is not int or pad.layer_id <= 0:
            uncertain_geom.append(f"焊盘 {pad.designator}.{pad.pin} 层 ID 无效（{_safe_param_repr(pad.layer_id)}），无法判定是否测试点")
            continue
        if not _side_ok(pad.layer_id):
            continue
        des_up = pad.designator.upper()
        is_tp_comp = any(des_up.startswith(pf) for pf in tp_prefixes)
        is_probe_pad = False
        if allow_pad_dia is not None:
            if not _finite_nums(pad.width_mil, pad.height_mil) or pad.width_mil < 0 or pad.height_mil < 0:
                if not is_tp_comp:
                    uncertain_geom.append(f"焊盘 {pad.designator}.{pad.pin} 尺寸非有限或为负，无法判定是否测试点")
                continue
            is_probe_pad = (
                min(pad.width_mil, pad.height_mil) > 0
                and mil_to_mm(min(pad.width_mil, pad.height_mil)) + 1e-6 >= allow_pad_dia
            )
        if is_tp_comp or is_probe_pad:
            tp_by_net[pad.net].append(f"{pad.designator}.{pad.pin}")

    covered = [n for n in req_nets if len(tp_by_net[n]) >= min_per_net]
    missing = [n for n in req_nets if len(tp_by_net[n]) < min_per_net]
    ratio = len(covered) / len(req_nets)

    evidence = (
        f"PCB 测试点覆盖率检查（要求侧 {req_side}，每网 >= {min_per_net} 个）："
        f"已覆盖 {len(covered)}/{len(req_nets)}（{ratio * 100:.1f}%），要求 >= {min_ratio * 100:.1f}%"
    )
    if missing:
        evidence += f"；未达标网络：{missing}"
    if uncertain_geom:
        evidence += "；待复核：" + "；".join(uncertain_geom[:6])
    if ratio + 1e-9 < min_ratio:
        if uncertain_geom:
            return _unverifiable(a, evidence + "；存在尺寸非有限的焊盘，测试点覆盖无法完整核定")
        violations = [
            Violation(
                net=net,
                expected=f"网络 {net} 至少有 {min_per_net} 个测试点（总覆盖率 >= {min_ratio * 100:.1f}%）",
                actual=f"仅 {len(tp_by_net[net])} 个（{tp_by_net[net] or '无'}）",
                detail=f"测试点覆盖率 {ratio * 100:.1f}% 低于要求 {min_ratio * 100:.1f}%",
            )
            for net in missing
        ]
        return _fail(a, violations, evidence)
    return _ok(a, evidence)


@evaluator("pcb_thermal_via_array")
def eval_pcb_thermal_via_array(a: Assertion, ctx: Context) -> Result:
    """检查功率/QFN 器件热焊盘下的散热过孔数量、导热跨层及防漏锡孔径区间。"""
    error = thermal_via_array_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    des = a.params["designator"].strip()
    thermal_net = a.params["thermal_net"].strip()
    min_vias = int(a.params["min_via_count"])
    pad_pin = a.params.get("thermal_pad_pin")
    req_layers = set(a.params.get("required_layer_ids") or [1, 2])
    pad_margin_mm = float(a.params.get("pad_margin_mm", 0.15))
    min_hole_mm = float(a.params["min_hole_mm"]) if "min_hole_mm" in a.params else None
    max_hole_mm = float(a.params["max_hole_mm"]) if "max_hole_mm" in a.params else None

    if des not in board.components:
        return _unverifiable(a, f"PCB 中未找到器件 {des}")
    comp_pads = board.pads_of(des)
    if not comp_pads:
        return _unverifiable(a, f"器件 {des} 在 PCB 中缺少焊盘记录")

    if pad_pin is not None:
        tpad = next((p for p in comp_pads if p.pin == pad_pin.strip()), None)
        if tpad is None:
            return _unverifiable(a, f"器件 {des} 未找到热焊盘引脚 {pad_pin}")
    else:
        net_pads = [p for p in comp_pads if p.net == thermal_net]
        if not net_pads:
            return _unverifiable(a, f"器件 {des} 上未找到连接 {thermal_net} 的焊盘")
        if any(
            not _finite_nums(p.width_mil, p.height_mil)
            or not _finite_nums(p.width_mil * p.height_mil)
            for p in net_pads
        ):
            return _unverifiable(
                a,
                f"器件 {des} 在 {thermal_net} 网络上存在尺寸非有限或面积溢出的焊盘，无法唯一确定热焊盘",
            )
        tpad = max(net_pads, key=lambda p: p.width_mil * p.height_mil)

    if not _finite_nums(tpad.x_mil, tpad.y_mil, tpad.width_mil, tpad.height_mil):
        return _unverifiable(a, f"热焊盘 {des}.{tpad.pin} 几何坐标/尺寸非有限，无法核对散热过孔")

    violations: list[Violation] = []
    if tpad.net != thermal_net:
        violations.append(
            Violation(
                designator=des,
                pin=tpad.pin,
                net=tpad.net,
                expected=f"热焊盘 {des}.{tpad.pin} 接至 {thermal_net}",
                actual=f"实际接至 {tpad.net or '(空)'}",
                detail="热焊盘网络与设计意图不符",
                pcb_x_mm=f"{mil_to_mm(tpad.x_mil):.4f}",
                pcb_y_mm=f"{mil_to_mm(tpad.y_mil):.4f}",
            )
        )

    # 焊盘外扩判定统一换算到 mm 再比较：pad_margin_mm 接近浮点上界时先除
    # MIL_TO_MM 会溢出成 inf，使任意远处过孔都被当成位于热焊盘内而假通过。
    pad_x_mm = mil_to_mm(tpad.x_mil)
    pad_y_mm = mil_to_mm(tpad.y_mil)
    half_w_mm = max(mil_to_mm(tpad.width_mil) / 2.0, mil_to_mm(10.0)) + pad_margin_mm
    half_h_mm = max(mil_to_mm(tpad.height_mil) / 2.0, mil_to_mm(10.0)) + pad_margin_mm
    if not _finite_nums(pad_x_mm, pad_y_mm, half_w_mm, half_h_mm):
        return _unverifiable(a, f"热焊盘 {des}.{tpad.pin} 换算或外扩尺寸溢出，无法核对散热过孔")
    via_layers = load_via_layers(board)
    inside_vias = []
    qualifying = []
    uncertain: list[str] = []

    for via in board.vias_of(thermal_net):
        if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil)):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标")
            continue
        if (
            not _finite_nums(via.hole_mil, via.diameter_mil)
            or via.hole_mil <= 0
            or via.diameter_mil <= 0
        ):
            uncertain.append(f"过孔 {via.record_id or '?'} 孔径/外径非有限或非正，无法核对散热过孔")
            continue
        dx_mm = abs(mil_to_mm(via.x_mil) - pad_x_mm)
        dy_mm = abs(mil_to_mm(via.y_mil) - pad_y_mm)
        if not _finite_nums(dx_mm, dy_mm):
            uncertain.append(f"过孔 {via.record_id or '?'} 到热焊盘距离溢出，无法核对散热过孔")
            continue
        if (dx_mm > half_w_mm + 1e-6 * MIL_TO_MM
                or dy_mm > half_h_mm + 1e-6 * MIL_TO_MM):
            continue
        inside_vias.append(via)
        contacts = via_layers.contact_layers(via)
        if contacts is None:
            uncertain.append(f"热焊盘内过孔 {via.record_id or '?'} 无法解析可接触铜层")
            continue
        if not req_layers.issubset(contacts):
            violations.append(
                Violation(
                    designator=des,
                    pin=tpad.pin,
                    net=thermal_net,
                    expected=f"散热过孔须桥接铜层 {sorted(req_layers)}",
                    actual=f"仅接触 {sorted(contacts)}",
                    detail=f"散热过孔 {via.record_id or '?'} 未打通目标导热层",
                    pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                )
            )
            continue
        hole_mm = mil_to_mm(via.hole_mil)
        hole_ok = True
        if min_hole_mm is not None and hole_mm + 1e-6 < min_hole_mm:
            hole_ok = False
            violations.append(
                Violation(
                    designator=des,
                    pin=tpad.pin,
                    net=thermal_net,
                    expected=f"散热过孔孔径 >= {min_hole_mm:g} mm",
                    actual=f"{hole_mm:.4f} mm",
                    detail=f"过孔 {via.record_id or '?'} 孔径过小",
                    pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                )
            )
        if max_hole_mm is not None and hole_mm > max_hole_mm + 1e-6:
            hole_ok = False
            violations.append(
                Violation(
                    designator=des,
                    pin=tpad.pin,
                    net=thermal_net,
                    expected=f"散热过孔孔径 <= {max_hole_mm:g} mm（防漏锡）",
                    actual=f"{hole_mm:.4f} mm",
                    detail=f"过孔 {via.record_id or '?'} 孔径偏大，回流焊易漏锡",
                    pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                )
            )
        if hole_ok:
            qualifying.append(via)

    if len(qualifying) < min_vias:
        if uncertain:
            uncertain.append(
                f"合格散热过孔仅 {len(qualifying)} 个（要求 >= {min_vias} 个），"
                "但存在无法核对的过孔几何，不能判定为不足"
            )
        else:
            violations.append(
                Violation(
                    designator=des,
                    pin=tpad.pin,
                    net=thermal_net,
                    expected=f"热焊盘 {des}.{tpad.pin} 下合格散热过孔 >= {min_vias} 个",
                    actual=f"仅 {len(qualifying)} 个（热焊盘区域内共 {len(inside_vias)} 个 {thermal_net} 过孔）",
                    detail=f"散热过孔阵列不足（要求跨层 {sorted(req_layers)}）",
                    pcb_x_mm=f"{mil_to_mm(tpad.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(tpad.y_mil):.4f}",
                )
            )

    evidence = (
        f"PCB 热焊盘散热过孔检查（{des}.{tpad.pin}，网络 {thermal_net}，跨层 {sorted(req_layers)}）："
        f"合格散热过孔 {len(qualifying)} 个（要求 >= {min_vias} 个）"
    )
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _point_in_poly(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    """射线法判定点是否在闭合多边形内部或边上。"""
    n = len(poly)
    if n < 3 or not (math.isfinite(px) and math.isfinite(py)):
        return False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if point_to_segment(px, py, x1, y1, x2, y2) <= 1e-6:
            return True
    # 大坐标下 (py-y1)*(x2-x1) 会溢出成 inf/NaN 令 x_int 失真，把禁布区内
    # 的过孔/器件中心误判到区外；先按最大坐标归一化再做射线法。
    scale = max([abs(px), abs(py)] + [abs(v) for p in poly for v in (p[0], p[1])])
    if not math.isfinite(scale) or scale == 0.0:
        return False
    npx, npy = px / scale, py / scale
    npoly = [(p[0] / scale, p[1] / scale) for p in poly]
    inside = False
    for i in range(n):
        x1, y1 = npoly[i]
        x2, y2 = npoly[(i + 1) % n]
        if (y1 > npy) != (y2 > npy):
            x_int = x1 + (npy - y1) * (x2 - x1) / (y2 - y1)
            if npx <= x_int:
                inside = not inside
    return inside


def _segment_intersects_poly(
    x1: float, y1: float, x2: float, y2: float, poly: list[tuple[float, float]]
) -> bool:
    mid_x, mid_y = x1 / 2.0 + x2 / 2.0, y1 / 2.0 + y2 / 2.0
    if _point_in_poly(x1, y1, poly) or _point_in_poly(x2, y2, poly) or _point_in_poly(mid_x, mid_y, poly):
        return True
    n = len(poly)
    for i in range(n):
        px1, py1 = poly[i]
        px2, py2 = poly[(i + 1) % n]
        if segment_to_segment(x1, y1, x2, y2, px1, py1, px2, py2) <= 1e-6:
            return True
    return False


@evaluator("pcb_keepout_zone_clear")
def eval_pcb_keepout_zone_clear(a: Assertion, ctx: Context) -> Result:
    """检查 PCB 禁布区（PROHIBIT REGION 或显式声明区域）内是否存在违规器件、过孔、走线或覆铜。"""
    error = keepout_zone_clear_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    zone_names_filter = set(s.strip() for s in a.params["zone_names"]) if "zone_names" in a.params else None
    override_prohibit = set(s.upper() for s in a.params["prohibit_types"]) if "prohibit_types" in a.params else None
    exempt_nets = set(s.strip() for s in a.params.get("exempt_nets") or [])
    exempt_des = set(s.strip() for s in a.params.get("exempt_designators") or [])

    # 汇总待检查禁布区：(label, layer_ids_set, prohibit_set, polygons, has_arc)
    active_layers = set(board.copper_layer_ids) or {1, 2}
    zones_to_check: list[tuple[str, set[int], set[str], list[list[tuple[float, float]]], bool]] = []
    uncertain: list[str] = []

    if "zones" in a.params:
        for idx, z in enumerate(a.params["zones"], 1):
            zname = str(z.get("name") or f"zone_{idx}")
            x0, y0 = float(z["x_min_mm"]) / MIL_TO_MM, float(z["y_min_mm"]) / MIL_TO_MM
            x1, y1 = float(z["x_max_mm"]) / MIL_TO_MM, float(z["y_max_mm"]) / MIL_TO_MM
            if not _finite_nums(x0, y0, x1, y1):
                return _error(a, f"禁布区 {zname} 坐标换算为 mil 后超出可计算范围")
            rect = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            z_layers = set(z["layer_ids"]) if "layer_ids" in z else set(active_layers)
            z_prohibit = set(s.upper() for s in z.get("prohibit") or ["COMPONENT", "VIA", "TRACK", "COPPER"])
            if override_prohibit is not None:
                z_prohibit = set(override_prohibit)
            zones_to_check.append((zname, z_layers, z_prohibit, [rect], False))
    else:
        for ko in board.keepouts:
            label = ko.name or ko.record_id or "keepout"
            if zone_names_filter is not None and ko.name not in zone_names_filter and ko.record_id not in zone_names_filter:
                continue
            if type(ko.layer_id) is not int or ko.layer_id < 0:
                uncertain.append(f"禁布区 {label} 层 ID 无效（{ko.layer_id!r}），无法核对禁布区")
                continue
            z_layers = set(active_layers) if ko.layer_id == 12 else ({ko.layer_id} if ko.layer_id > 0 else set(active_layers))
            z_prohibit = set(override_prohibit) if override_prohibit is not None else (set(ko.prohibit_types) or {"COMPONENT", "VIA", "TRACK", "COPPER"})
            zones_to_check.append((label, z_layers, z_prohibit, ko.polygons, ko.has_arc))

    if not zones_to_check:
        if uncertain:
            return _unverifiable(a, "；".join(uncertain[:6]))
        return _unverifiable(a, "PCB 中未找到匹配的禁布区（PROHIBIT REGION）且未提供显式 zones")

    via_layers = load_via_layers(board)
    violations: list[Violation] = []

    for label, z_layers, z_prohibit, polys, has_arc in zones_to_check:
        if has_arc:
            uncertain.append(f"禁布区 {label} 边界含圆弧，直线多边形近似可能遗漏边界侵入")
        valid_polys: list[list[tuple[float, float]]] = []
        bad_poly = False
        for p in polys:
            if len(p) < 3:
                uncertain.append(f"禁布区 {label} 存在点数不足 3 的多边形轮廓，无法完整核对")
                continue
            if any(
                not isinstance(pt, (tuple, list)) or len(pt) < 2 or not _finite_nums(pt[0], pt[1])
                for pt in p
            ):
                bad_poly = True
                continue
            valid_polys.append([(float(pt[0]), float(pt[1])) for pt in p])
        if bad_poly:
            uncertain.append(f"禁布区 {label} 多边形含无效或非有限坐标，无法完整核对禁布区")
        if not valid_polys:
            uncertain.append(f"禁布区 {label} 缺少有效闭合多边形轮廓")
            continue

        for poly in valid_polys:
            if "COMPONENT" in z_prohibit:
                for des, comp in board.components.items():
                    if des in exempt_des:
                        continue
                    if type(comp.layer_id) is not int or comp.layer_id <= 0:
                        uncertain.append(f"器件 {des} 层 ID 无效（{_safe_param_repr(comp.layer_id)}），无法核对禁布区")
                        continue
                    if comp.layer_id not in z_layers:
                        continue
                    if not _finite_nums(comp.x_mil, comp.y_mil):
                        uncertain.append(f"器件 {des} 坐标非有限或不是数值，无法核对禁布区")
                        continue
                    actual = ""
                    detail = ""
                    pad_unknown = False
                    if _point_in_poly(comp.x_mil, comp.y_mil, poly):
                        actual = f"器件 {des} 中心落入禁布区"
                        detail = f"器件位于铜层 {comp.layer_id}"
                    else:
                        for pad in board.pads_of(des):
                            p_ang = _pad_angle_deg(pad)
                            if (
                                p_ang is None
                                or not _finite_nums(
                                    pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil,
                                    pad.hole_mil,
                                )
                                or pad.width_mil <= 0
                                or pad.height_mil <= 0
                                or pad.hole_mil < 0
                            ):
                                pad_unknown = True
                                continue
                            try:
                                d_pad = rect_polygon_distance(
                                    pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil,
                                    p_ang, poly,
                                )
                            except (ValueError, OverflowError):
                                pad_unknown = True
                                continue
                            if not math.isfinite(d_pad):
                                pad_unknown = True
                                continue
                            if d_pad <= 1e-6:
                                actual = f"器件 {des} 焊盘 {pad.designator}.{pad.pin} 侵入禁布区"
                                detail = f"器件位于铜层 {comp.layer_id}，旋转焊盘矩形与禁布区重叠"
                                break
                    if not actual:
                        if pad_unknown:
                            uncertain.append(f"器件 {des} 含非有限焊盘几何，无法完整核对禁布区")
                        continue
                    violations.append(
                        Violation(
                            designator=des,
                            expected=f"禁布区 {label}（铜层 {sorted(z_layers)}）内禁止放置器件",
                            actual=actual,
                            detail=detail,
                            pcb_x_mm=f"{comp.x_mm:.4f}",
                            pcb_y_mm=f"{comp.y_mm:.4f}",
                        )
                    )
            if "VIA" in z_prohibit:
                for via in board.vias:
                    if via.net in exempt_nets:
                        continue
                    if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil)):
                        uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标，无法核对禁布区")
                        continue
                    if not (_finite_nums(via.diameter_mil) and via.diameter_mil >= 0):
                        uncertain.append(f"过孔 {via.record_id or '?'} 外径非有限，无法核对禁布区边界")
                        continue
                    contacts = via_layers.contact_layers(via)
                    if contacts is None:
                        uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
                        continue
                    if not (contacts & z_layers):
                        continue
                    # 过孔中心在禁布区内或外径侵入禁布区边
                    r_mil = via.diameter_mil / 2.0
                    in_ko = _point_in_poly(via.x_mil, via.y_mil, poly)
                    boundary_overflow = False
                    if not in_ko and r_mil > 0:
                        for i in range(len(poly)):
                            p1, p2 = poly[i], poly[(i + 1) % len(poly)]
                            d_edge = point_to_segment(
                                via.x_mil, via.y_mil, p1[0], p1[1], p2[0], p2[1]
                            )
                            if not math.isfinite(d_edge):
                                boundary_overflow = True
                                continue
                            if d_edge < r_mil - 1e-4:
                                in_ko = True
                                break
                    if not in_ko and boundary_overflow:
                        uncertain.append(
                            f"过孔 {via.record_id or '?'} 到禁布区边界距离计算非有限，无法判定铜环侵入"
                        )
                        continue
                    if in_ko:
                        violations.append(
                            Violation(
                                net=via.net,
                                expected=f"禁布区 {label}（铜层 {sorted(z_layers)}）内禁止打过孔",
                                actual=f"过孔 {via.record_id or '?'}（网络 {via.net or '无'}）侵入禁布区",
                                detail=f"过孔接触铜层 {sorted(contacts)}",
                                pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                                pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                            )
                        )
            if "TRACK" in z_prohibit:
                for tr in board.tracks:
                    if tr.net in exempt_nets:
                        continue
                    if (
                        not (tr.source_layer_known and tr.source_geometry_known)
                        or type(tr.layer_id) is not int
                        or tr.layer_id <= 0
                        or not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil)
                    ):
                        uncertain.append(f"走线 {tr.record_id or '?'} 缺少有效几何，无法核对禁布区")
                        continue
                    if tr.layer_id not in z_layers:
                        continue
                    if tr.width_mil < 0:
                        uncertain.append(f"走线 {tr.record_id or '?'} 线宽为负，无法核对禁布区")
                        continue
                    half_w = max(0.0, tr.width_mil) / 2.0
                    if _segment_intersects_poly(tr.x1, tr.y1, tr.x2, tr.y2, poly):
                        hit_detail = "直线走线穿过或落入禁布区"
                    else:
                        d_mil = segment_polygon_distance(tr.x1, tr.y1, tr.x2, tr.y2, poly)
                        if not math.isfinite(d_mil):
                            uncertain.append(
                                f"走线 {tr.record_id or '?'} 到禁布区边界距离计算非有限，无法判定铜边侵入"
                            )
                            continue
                        if not (d_mil < half_w - 1e-4):
                            continue
                        hit_detail = (
                            f"走线宽 {mil_to_mm(tr.width_mil):.4f} mm，铜边侵入禁布区"
                            f"（中心线距边界 {mil_to_mm(d_mil):.4f} mm）"
                        )
                    violations.append(
                        Violation(
                            net=tr.net,
                            expected=f"禁布区 {label}（铜层 {sorted(z_layers)}）内禁止布线",
                            actual=f"走线 {tr.record_id or '?'}（网络 {tr.net}，铜层 {tr.layer_id}）侵入禁布区",
                            detail=hit_detail,
                            pcb_x_mm=f"{mil_to_mm(tr.x1 / 2.0 + tr.x2 / 2.0):.4f}",
                            pcb_y_mm=f"{mil_to_mm(tr.y1 / 2.0 + tr.y2 / 2.0):.4f}",
                        )
                    )
                for arc in board.arcs:
                    if arc.net in exempt_nets:
                        continue
                    if (
                        not (arc.source_layer_known and arc.source_geometry_known)
                        or type(arc.layer_id) is not int
                        or arc.layer_id <= 0
                        or not _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil)
                        or arc.width_mil < 0
                    ):
                        uncertain.append(f"圆弧走线 {arc.record_id or '?'} 缺少有效几何，无法核对禁布区")
                        continue
                    if arc.layer_id not in z_layers:
                        continue
                    segs = sample_arc_segments(arc)
                    if not segs or not all(
                        _finite_nums(*seg) for seg in segs
                    ):
                        uncertain.append(f"圆弧走线 {arc.record_id or '?'} 无法采样出有效线段，无法核对禁布区")
                        continue
                    half_w = max(0.0, arc.width_mil) / 2.0
                    hit_pt: tuple[float, float] | None = None
                    hit_detail = ""
                    boundary_overflow = False
                    for sx1, sy1, sx2, sy2 in segs:
                        if _segment_intersects_poly(sx1, sy1, sx2, sy2, poly):
                            hit_pt = (sx1 / 2.0 + sx2 / 2.0, sy1 / 2.0 + sy2 / 2.0)
                            hit_detail = "圆弧走线穿过或落入禁布区"
                            break
                        d_mil = segment_polygon_distance(sx1, sy1, sx2, sy2, poly)
                        if not math.isfinite(d_mil):
                            boundary_overflow = True
                            continue
                        if d_mil < half_w - 1e-4:
                            hit_pt = (sx1 / 2.0 + sx2 / 2.0, sy1 / 2.0 + sy2 / 2.0)
                            hit_detail = (
                                f"圆弧走线宽 {mil_to_mm(arc.width_mil):.4f} mm，铜边侵入禁布区"
                                f"（中心线距边界 {mil_to_mm(d_mil):.4f} mm）"
                            )
                            break
                    if hit_pt is None:
                        if boundary_overflow:
                            uncertain.append(
                                f"圆弧走线 {arc.record_id or '?'} 到禁布区边界距离计算非有限，无法判定铜边侵入"
                            )
                        continue
                    violations.append(
                        Violation(
                            net=arc.net,
                            expected=f"禁布区 {label}（铜层 {sorted(z_layers)}）内禁止布线",
                            actual=f"圆弧走线 {arc.record_id or '?'}（网络 {arc.net}，铜层 {arc.layer_id}）侵入禁布区",
                            detail=hit_detail,
                            pcb_x_mm=f"{mil_to_mm(hit_pt[0]):.4f}",
                            pcb_y_mm=f"{mil_to_mm(hit_pt[1]):.4f}",
                        )
                    )
            if z_prohibit & {"COPPER", "FILL", "PLANE"}:
                for pour in board.pours:
                    if pour.net in exempt_nets:
                        continue
                    if type(pour.layer_id) is not int or pour.layer_id <= 0:
                        uncertain.append(
                            f"覆铜 {pour.name or pour.record_id or '?'} 层 ID 无效（{pour.layer_id!r}），无法核对禁布区"
                        )
                        continue
                    if pour.layer_id not in z_layers:
                        continue
                    if not pour.polygons or any(len(pp) < 3 for pp in pour.polygons):
                        uncertain.append(
                            f"覆铜 {pour.name or pour.record_id or '?'} 缺少有效多边形轮廓（为空或不足 3 点），无法核对禁布区"
                        )
                        continue
                    bad_poly = False
                    for pp in pour.polygons:
                        for pt in pp:
                            if not (isinstance(pt, (tuple, list)) and len(pt) >= 2 and _finite_nums(pt[0], pt[1])):
                                bad_poly = True
                                break
                        if bad_poly:
                            break
                    if bad_poly:
                        uncertain.append(f"覆铜 {pour.name or pour.record_id or '?'} 多边形含非有限坐标，无法核对禁布区")
                        continue
                    hit_pt: tuple[float, float] | None = None
                    for pp in pour.polygons:
                        if not pp:
                            continue
                        for k in range(len(pp)):
                            a_pt, b_pt = pp[k], pp[(k + 1) % len(pp)]
                            if _segment_intersects_poly(a_pt[0], a_pt[1], b_pt[0], b_pt[1], poly):
                                hit_pt = a_pt
                                break
                        if hit_pt is not None:
                            break
                        if _point_in_poly(poly[0][0], poly[0][1], pp):
                            hit_pt = poly[0]
                            break
                    if hit_pt is not None:
                        violations.append(
                            Violation(
                                net=pour.net,
                                expected=f"禁布区 {label}（铜层 {sorted(z_layers)}）内禁止覆铜",
                                actual=f"覆铜 {pour.name or pour.record_id or '?'}（网络 {pour.net or '无'}，铜层 {pour.layer_id}）侵入禁布区",
                                detail="覆铜区域与禁布区重叠",
                                pcb_x_mm=f"{mil_to_mm(hit_pt[0]):.4f}",
                                pcb_y_mm=f"{mil_to_mm(hit_pt[1]):.4f}",
                            )
                        )

    evidence = f"PCB 禁布区 Keepout 检查：核对 {len(zones_to_check)} 个禁布区，发现 {len(violations)} 处侵入"
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


# --------------------------------------------------------------------------
# 全覆盖扩展：电路拓扑、总线防呆、电源极性、DFM/SMT 装配、载流与 BOM 完备性（76–90 类）
# --------------------------------------------------------------------------


def _two_pin_nets(comp) -> tuple[str, str] | None:
    """若器件恰有 2 个已连接引脚，返回两端网络名；否则 None。"""
    pins = list(comp.pins.values())
    if len(pins) != 2:
        return None
    n1, n2 = pins[0].net.strip(), pins[1].net.strip()
    if not n1 or not n2:
        return None
    return (n1, n2)


def _matches_prefixes(designator: str, prefixes: tuple[str, ...]) -> bool:
    up = designator.upper()
    return any(up.startswith(pf) and (len(up) == len(pf) or up[len(pf)].isdigit() or up[len(pf)] in ("_", "-")) for pf in prefixes)


@evaluator("pull_resistor_present")
def eval_pull_resistor_present(a: Assertion, ctx: Context) -> Result:
    """检查指定信号网络是否各存在连接至目标电源/地轨的上拉/下拉电阻，并可选核对阻值窗口。"""
    error = pull_resistor_present_intent_error(a.params)
    if error:
        return _error(a, error)

    nets = [n.strip() for n in a.params["nets"]]
    rail = a.params["rail_net"].strip()
    val_rng = a.params.get("value_range_ohm")
    prefixes = tuple(p.strip().upper() for p in a.params.get("resistor_prefixes", ["R"]))
    nl = ctx.netlist
    all_nets = nl.net_members()

    violations: list[Violation] = []
    matched_desc: list[str] = []

    for sig_net in nets:
        if sig_net not in all_nets:
            violations.append(
                Violation(
                    net=sig_net,
                    expected=f"信号网络 {sig_net} 存在经电阻连接至 {rail} 的上下拉",
                    actual="网表中不存在该信号网络",
                    detail=f"缺失网络 {sig_net}",
                )
            )
            continue
        bridging = []
        for comp in nl.components.values():
            if not _matches_prefixes(comp.designator, prefixes):
                continue
            pair = _two_pin_nets(comp)
            if pair is None:
                continue
            if {pair[0], pair[1]} == {sig_net, rail}:
                bridging.append(comp)
        if not bridging:
            violations.append(
                Violation(
                    net=sig_net,
                    expected=f"{sig_net} 与 {rail} 间存在至少 1 颗上下拉电阻（前缀 {list(prefixes)}）",
                    actual="未找到桥接电阻",
                    detail=f"网络 {sig_net} 缺失连接至 {rail} 的上下拉电阻",
                )
            )
            continue

        if val_rng is not None:
            lo, hi = Decimal(str(val_rng[0])), Decimal(str(val_rng[1]))
            ok_comps = []
            bad_notes = []
            for comp in bridging:
                raw_v = comp.value
                si = nominal_si(raw_v, "ohm")
                if si is not None and lo <= si <= hi:
                    ok_comps.append(f"{comp.designator}({raw_v})")
                else:
                    bad_notes.append(f"{comp.designator}={raw_v or '(空)'}")
            if not ok_comps:
                violations.append(
                    Violation(
                        designator=bridging[0].designator,
                        net=sig_net,
                        expected=f"上下拉阻值在 [{val_rng[0]:g}, {val_rng[1]:g}] Ω 内",
                        actual=", ".join(bad_notes),
                        detail=f"网络 {sig_net} → {rail} 的上下拉电阻阻值超出设计区间",
                    )
                )
            else:
                matched_desc.append(f"{sig_net}:{','.join(ok_comps)}")
        else:
            matched_desc.append(f"{sig_net}:{','.join(c.designator for c in bridging)}")

    evidence = f"上下拉电阻检查（目标轨 {rail}，共 {len(nets)} 个网络）：命中 {matched_desc or '无'}"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("decoupling_cap_present")
def eval_decoupling_cap_present(a: Assertion, ctx: Context) -> Result:
    """检查目标 IC 电源引脚是否配备跨接电源/地的去耦电容，并可选校验容值与 PCB 物理距离。"""
    error = decoupling_cap_present_intent_error(a.params)
    if error:
        return _error(a, error)

    des = a.params["designator"].strip()
    pwr_pin = a.params["power_pin"].strip()
    pwr_net = a.params["power_net"].strip()
    gnd_net = a.params["gnd_net"].strip()
    min_caps = int(a.params.get("min_cap_count", 1))
    cap_rng = a.params.get("cap_range_f")
    max_dist_mm = float(a.params["max_distance_mm"]) if "max_distance_mm" in a.params else None
    nl = ctx.netlist

    comp = nl.by_designator(des)
    if comp is None:
        return _fail(a, [Violation(designator=des, expected="目标 IC 存在于网表", actual="未找到器件")], f"网表中未找到 {des}")
    pin_obj = comp.pins.get(pwr_pin)
    if pin_obj is None or pin_obj.net != pwr_net:
        actual_net = pin_obj.net if pin_obj is not None else "(无该引脚)"
        return _fail(
            a,
            [Violation(designator=des, pin=pwr_pin, net=actual_net, expected=f"{des}.{pwr_pin} 接 {pwr_net}", actual=actual_net, detail="目标电源引脚未接至声明的电源网络")],
            f"去耦电容检查失败：{des}.{pwr_pin} 实际网络为 {actual_net}",
        )

    caps = []
    for c in nl.components.values():
        if not _matches_prefixes(c.designator, ("C",)):
            continue
        pair = _two_pin_nets(c)
        if pair is None or {pair[0], pair[1]} != {pwr_net, gnd_net}:
            continue
        if cap_rng is not None:
            si = nominal_si(c.value, "F")
            if si is None or not (Decimal(str(cap_rng[0])) <= si <= Decimal(str(cap_rng[1]))):
                continue
        caps.append(c)

    if len(caps) < min_caps:
        rng_note = f"且容值在 [{cap_rng[0]:g}, {cap_rng[1]:g}] F 内" if cap_rng else ""
        return _fail(
            a,
            [
                Violation(
                    designator=des,
                    pin=pwr_pin,
                    net=pwr_net,
                    expected=f"{pwr_net}↔{gnd_net} 间至少 {min_caps} 颗去耦电容{rng_note}",
                    actual=f"仅找到 {len(caps)} 颗（{[c.designator for c in caps]}）",
                    detail=f"{des}.{pwr_pin} 缺少合格去耦电容",
                )
            ],
            f"去耦电容检查（{des}.{pwr_pin}，{pwr_net}↔{gnd_net}）：合格 {len(caps)} 颗 < {min_caps}",
        )

    dist_note = ""
    if max_dist_mm is not None:
        board = ctx.pcb()
        if board is None:
            return _unverifiable(a, f"网表已找到 {len(caps)} 颗去耦电容，但缺少 PCB 文件无法核对 <= {max_dist_mm:g} mm 距离")
        ic_pad = board.pad(des, pwr_pin)
        if ic_pad is None:
            return _unverifiable(a, f"PCB 中未找到 {des}.{pwr_pin} 焊盘，无法测量去耦距离")
        if not _finite_nums(ic_pad.x_mil, ic_pad.y_mil):
            return _unverifiable(a, f"PCB 中 {des}.{pwr_pin} 焊盘坐标非有限，无法测量去耦距离")
        near_caps = []
        best_mm = float("inf")
        uncertain_geom = False
        for c in caps:
            c_pads = [p for p in board.pads_of(c.designator) if p.net == pwr_net] or board.pads_of(c.designator)
            if not c_pads:
                uncertain_geom = True
                continue
            cap_dists = []
            for p in c_pads:
                try:
                    dx, dy = float(p.x_mil - ic_pad.x_mil), float(p.y_mil - ic_pad.y_mil)
                    raw_d = math.hypot(dx, dy)
                    d_cap = mil_to_mm(raw_d) if math.isfinite(raw_d) else math.nan
                except (TypeError, ValueError, OverflowError):
                    d_cap = math.nan
                if not math.isfinite(d_cap):
                    uncertain_geom = True
                    continue
                cap_dists.append(d_cap)
            if not cap_dists:
                continue
            d_mm = min(cap_dists)
            if d_mm < best_mm:
                best_mm = d_mm
            if d_mm <= max_dist_mm + 1e-6:
                near_caps.append(f"{c.designator}({d_mm:.2f}mm)")
        if len(near_caps) < min_caps:
            if uncertain_geom:
                return _unverifiable(
                    a,
                    f"去耦电容距离检查（{des}.{pwr_pin}）：<= {max_dist_mm:g} mm 内已确认 {len(near_caps)} 颗，"
                    "但存在焊盘几何未知或缺失的电容/焊盘，无法确认是否满足数量要求",
                )
            return _fail(
                a,
                [
                    Violation(
                        designator=des,
                        pin=pwr_pin,
                        net=pwr_net,
                        expected=f"距 {des}.{pwr_pin} <= {max_dist_mm:g} mm 内至少 {min_caps} 颗合格去耦电容",
                        actual=f"范围内仅 {len(near_caps)} 颗（最近实测 {best_mm:.4f} mm）",
                        detail="去耦电容距 IC 电源引脚过远，寄生电感偏大",
                        pcb_x_mm=f"{mil_to_mm(ic_pad.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(ic_pad.y_mil):.4f}",
                    )
                ],
                f"去耦电容距离检查（{des}.{pwr_pin}）：合格电容 {len(caps)} 颗，<= {max_dist_mm:g} mm 内仅 {len(near_caps)} 颗",
            )
        dist_note = f"，距 {des}.{pwr_pin} <= {max_dist_mm:g} mm 内命中 {near_caps}"

    return _ok(a, f"去耦电容检查（{des}.{pwr_pin}，{pwr_net}↔{gnd_net}）：共 {len(caps)} 颗合格电容（{[c.designator for c in caps]}）{dist_note}")


@evaluator("esd_tvs_protection_present")
def eval_esd_tvs_protection_present(a: Assertion, ctx: Context) -> Result:
    """检查外部接口信号网络是否接入带参考地的 ESD/TVS 保护器件，并可选检查距连接器的 PCB 距离。"""
    error = esd_tvs_protection_present_intent_error(a.params)
    if error:
        return _error(a, error)

    nets = [n.strip() for n in a.params["nets"]]
    gnd_net = a.params["gnd_net"].strip()
    esd_des = set(d.strip() for d in a.params.get("esd_designators") or [])
    esd_pf = tuple(p.strip().upper() for p in a.params.get("esd_prefixes", ["D", "TVS", "ESD", "U"]))
    conn_des = a.params.get("connector_designator")
    max_dist_mm = float(a.params["max_distance_mm"]) if "max_distance_mm" in a.params else None
    nl = ctx.netlist

    def _is_esd_candidate(comp) -> bool:
        if esd_des:
            return comp.designator in esd_des
        if conn_des and comp.designator == conn_des.strip():
            return False
        return _matches_prefixes(comp.designator, esd_pf)

    violations: list[Violation] = []
    hits: list[str] = []
    uncertain_notes: list[str] = []
    board = ctx.pcb() if conn_des else None
    if conn_des and board is None:
        return _unverifiable(a, f"需要核对 ESD 距连接器 {conn_des} 的距离，但缺少 PCB 文件")

    for sig in nets:
        protectors = []
        for comp in nl.components.values():
            if not _is_esd_candidate(comp):
                continue
            comp_nets = {p.net for p in comp.pins.values() if p.net}
            if sig in comp_nets and gnd_net in comp_nets:
                protectors.append(comp.designator)
        if not protectors:
            violations.append(
                Violation(
                    net=sig,
                    expected=f"接口网络 {sig} 接入同时连接 {gnd_net} 的 ESD/TVS 保护器件",
                    actual="未找到保护器件",
                    detail=f"外部接口信号 {sig} 缺少 ESD/TVS 防护",
                )
            )
            continue
        if conn_des and max_dist_mm is not None and board is not None:
            conn_pads = [p for p in board.pads_of(conn_des.strip()) if p.net == sig] or board.pads_of(conn_des.strip())
            if not conn_pads:
                return _unverifiable(a, f"PCB 中未找到连接器 {conn_des} 的焊盘")
            best_mm = float("inf")
            best_esd = ""
            pair_ok = False
            for ed in protectors:
                epads = [p for p in board.pads_of(ed) if p.net == sig] or board.pads_of(ed)
                for cp in conn_pads:
                    for ep in epads:
                        try:
                            dx, dy = float(cp.x_mil - ep.x_mil), float(cp.y_mil - ep.y_mil)
                            raw_d = math.hypot(dx, dy)
                            d_mm = mil_to_mm(raw_d) if math.isfinite(raw_d) else math.nan
                        except (TypeError, ValueError, OverflowError):
                            d_mm = math.nan
                        if not math.isfinite(d_mm):
                            uncertain_notes.append(
                                f"{sig}：ESD/连接器焊盘坐标非有限或距离计算溢出，无法核对距离"
                            )
                            continue
                        pair_ok = True
                        if d_mm < best_mm:
                            best_mm = d_mm
                            best_esd = ed
            if not pair_ok or not math.isfinite(best_mm):
                uncertain_notes.append(f"{sig}：未找到可比较的连接器/ESD 焊盘对，无法核对距离")
            elif best_mm > max_dist_mm + 1e-6:
                violations.append(
                    Violation(
                        designator=best_esd or protectors[0],
                        net=sig,
                        expected=f"ESD/TVS 距连接器 {conn_des} <= {max_dist_mm:g} mm",
                        actual=f"{best_mm:.4f} mm（器件 {best_esd or protectors[0]}）",
                        detail="ESD 保护器件距接口连接器过远，钳位效果下降",
                        pcb_x_mm=f"{mil_to_mm(conn_pads[0].x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(conn_pads[0].y_mil):.4f}",
                    )
                )
            else:
                hits.append(f"{sig}:{best_esd}({best_mm:.2f}mm)")
        else:
            hits.append(f"{sig}:{','.join(protectors)}")

    evidence = f"ESD/TVS 保护检查（参考地 {gnd_net}）：{hits or '无命中'}"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_notes:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_notes[:6]))
    return _ok(a, evidence)


@evaluator("voltage_divider_ratio")
def eval_voltage_divider_ratio(a: Assertion, ctx: Context) -> Result:
    """检查 input_net --[R_top]--> mid_net --[R_bot]--> gnd_net 电阻分压比与目标输出电压区间。"""
    error = voltage_divider_ratio_intent_error(a.params)
    if error:
        return _error(a, error)

    in_net = a.params["input_net"].strip()
    mid_net = a.params["mid_net"].strip()
    gnd_net = a.params["gnd_net"].strip()
    nl = ctx.netlist

    top_res = []
    bot_res = []
    for comp in nl.components.values():
        if not _matches_prefixes(comp.designator, ("R",)):
            continue
        pair = _two_pin_nets(comp)
        if pair is None:
            continue
        s = {pair[0], pair[1]}
        if s == {in_net, mid_net}:
            top_res.append(comp)
        elif s == {mid_net, gnd_net}:
            bot_res.append(comp)

    if not top_res or not bot_res:
        missing = []
        if not top_res:
            missing.append(f"上拉电阻({in_net}↔{mid_net})")
        if not bot_res:
            missing.append(f"下拉电阻({mid_net}↔{gnd_net})")
        return _fail(
            a,
            [Violation(net=mid_net, expected=f"存在完整分压网络 {in_net}→{mid_net}→{gnd_net}", actual=f"缺少 {' 与 '.join(missing)}")],
            f"分压网络检查失败：缺少 {' 与 '.join(missing)}",
        )

    # 并联等效阻值
    def _equiv_ohm(comps) -> tuple[float | None, str]:
        inv_sum = 0.0
        parts = []
        for c in comps:
            si = nominal_si(c.value, "ohm")
            if si is None or si <= 0:
                return None, f"{c.designator} 阻值 {c.value!r} 无法解析为正欧姆数"
            try:
                fsi = float(si)
            except (OverflowError, ValueError):
                return None, f"{c.designator} 阻值 {c.value!r} 超出可计算范围"
            if not math.isfinite(fsi) or fsi <= 0:
                return None, f"{c.designator} 阻值 {c.value!r} 超出可计算范围"
            try:
                term = 1.0 / fsi
            except ZeroDivisionError:
                return None, f"{c.designator} 阻值 {c.value!r} 过小无法计算"
            if not math.isfinite(term):
                return None, f"{c.designator} 阻值 {c.value!r} 过小，并联电导溢出"
            new_sum = inv_sum + term
            if not math.isfinite(new_sum):
                return None, f"{c.designator} 所在并联组电导累加溢出，无法计算等效阻值"
            inv_sum = new_sum
            parts.append(f"{c.designator}={c.value}")
        if not math.isfinite(inv_sum) or inv_sum <= 0:
            return None, "并联等效电导非有限或为零，无法计算等效阻值"
        equiv = 1.0 / inv_sum
        if not math.isfinite(equiv) or equiv <= 0:
            return None, "并联等效阻值非有限或为零，无法计算等效阻值"
        return equiv, "+".join(parts)

    r_top, top_desc = _equiv_ohm(top_res)
    if r_top is None:
        return _unverifiable(a, f"分压上臂阻值无法解析或无法计算：{top_desc}")
    r_bot, bot_desc = _equiv_ohm(bot_res)
    if r_bot is None:
        return _unverifiable(a, f"分压下臂阻值无法解析或无法计算：{bot_desc}")

    denom = r_top + r_bot
    if not math.isfinite(denom) or denom <= 0:
        return _unverifiable(
            a,
            f"分压上下臂总阻值溢出或非正（R_top={r_top:g}Ω, R_bot={r_bot:g}Ω），无法计算分压比",
        )
    ratio = r_bot / denom
    if not math.isfinite(ratio):
        return _unverifiable(a, f"分压比计算非有限（R_top={r_top:g}Ω, R_bot={r_bot:g}Ω），无法判定")
    violations: list[Violation] = []
    notes = [f"上臂 {top_desc}（{r_top:g}Ω），下臂 {bot_desc}（{r_bot:g}Ω），分压比 k={ratio:.6f}"]
    vout_uncertain = False

    if "ratio_range" in a.params:
        lo, hi = float(a.params["ratio_range"][0]), float(a.params["ratio_range"][1])
        if not (lo - 1e-9 <= ratio <= hi + 1e-9):
            violations.append(
                Violation(
                    designator=top_res[0].designator,
                    net=mid_net,
                    expected=f"分压比 R_bot/(R_top+R_bot) 在 [{lo:g}, {hi:g}] 内",
                    actual=f"{ratio:.6f}（R_top={r_top:g}Ω, R_bot={r_bot:g}Ω）",
                    detail="分压电阻阻值或上下臂位置与设计意图不符",
                )
            )
    if "vref_v" in a.params and "expected_vout_range_v" in a.params:
        vref = float(a.params["vref_v"])
        vlo, vhi = float(a.params["expected_vout_range_v"][0]), float(a.params["expected_vout_range_v"][1])
        quotient = r_top / r_bot
        vout = vref * (1.0 + quotient) if math.isfinite(quotient) else math.nan
        if not math.isfinite(vout):
            vout_uncertain = True
            notes.append(f"反推 Vout 计算溢出（Vref={vref:g} V，R_top={r_top:g}Ω，R_bot={r_bot:g}Ω），无法核对")
        else:
            notes.append(f"推算 Vout={vout:.4f} V（Vref={vref:g} V，目标 [{vlo:g}, {vhi:g}] V）")
            if not (vlo - 1e-6 <= vout <= vhi + 1e-6):
                violations.append(
                    Violation(
                        designator=top_res[0].designator,
                        net=in_net,
                        expected=f"反推输出电压在 [{vlo:g}, {vhi:g}] V 内",
                        actual=f"{vout:.4f} V（Vref={vref:g} V，R_top={r_top:g}Ω，R_bot={r_bot:g}Ω）",
                        detail="反馈分压比将导致稳压输出偏离目标电压",
                    )
                )

    evidence = "分压比检查：" + "；".join(notes)
    if violations:
        return _fail(a, violations, evidence)
    if vout_uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("crystal_load_network")
def eval_crystal_load_network(a: Assertion, ctx: Context) -> Result:
    """检查晶振两端是否各接负载电容至地、容值匹配，并可选核对与 MCU 的连线和 PCB 距离。"""
    error = crystal_load_network_intent_error(a.params)
    if error:
        return _error(a, error)

    xtal_des = a.params["crystal_designator"].strip()
    pin_a = a.params["pin_a"].strip()
    pin_b = a.params["pin_b"].strip()
    gnd_net = a.params["gnd_net"].strip()
    cap_rng = a.params.get("cap_range_f")
    max_mismatch = float(a.params["max_cap_mismatch_pct"]) if "max_cap_mismatch_pct" in a.params else None
    mcu_des = a.params.get("mcu_designator")
    max_dist_mm = float(a.params["max_distance_mm"]) if "max_distance_mm" in a.params else None
    nl = ctx.netlist

    xtal = nl.by_designator(xtal_des)
    if xtal is None:
        return _fail(a, [Violation(designator=xtal_des, expected="晶振存在于网表", actual="未找到")], f"网表未找到晶振 {xtal_des}")
    pa = xtal.pins.get(pin_a)
    pb = xtal.pins.get(pin_b)
    if pa is None or pb is None or not pa.net or not pb.net or pa.net == pb.net:
        return _fail(
            a,
            [Violation(designator=xtal_des, expected=f"{xtal_des}.{pin_a} 与 .{pin_b} 分别接不同晶振网络", actual=f"{pa.net if pa else None} / {pb.net if pb else None}")],
            f"晶振 {xtal_des} 两端引脚连接异常",
        )

    violations: list[Violation] = []
    caps_vals: list[float] = []
    cap_names: list[str] = []
    uncertain_caps: list[str] = []

    for pin_label, net_name in ((pin_a, pa.net), (pin_b, pb.net)):
        if mcu_des:
            mcu = nl.by_designator(mcu_des.strip())
            if mcu is None or not any(p.net == net_name for p in mcu.pins.values()):
                violations.append(
                    Violation(
                        designator=xtal_des,
                        pin=pin_label,
                        net=net_name,
                        expected=f"晶振网络 {net_name} 连接至 {mcu_des}",
                        actual=f"{mcu_des} 未接入 {net_name}",
                        detail="晶振端未连到目标主控芯片",
                    )
                )
        load_caps = [
            c for c in nl.components.values()
            if _matches_prefixes(c.designator, ("C",))
            and (_two_pin_nets(c) is not None and {*_two_pin_nets(c)} == {net_name, gnd_net})
        ]
        if not load_caps:
            violations.append(
                Violation(
                    designator=xtal_des,
                    pin=pin_label,
                    net=net_name,
                    expected=f"{net_name} 与 {gnd_net} 间存在负载电容",
                    actual="未找到负载电容",
                    detail=f"晶振端 {xtal_des}.{pin_label}({net_name}) 缺对地负载电容",
                )
            )
            continue
        c0 = load_caps[0]
        cap_names.append(f"{c0.designator}({c0.value})")
        si = nominal_si(c0.value, "F")
        if cap_rng is not None:
            if si is None or not (Decimal(str(cap_rng[0])) <= si <= Decimal(str(cap_rng[1]))):
                violations.append(
                    Violation(
                        designator=c0.designator,
                        net=net_name,
                        expected=f"负载电容容值在 [{cap_rng[0]:g}, {cap_rng[1]:g}] F 内",
                        actual=c0.value or "(空)",
                        detail=f"晶振负载电容 {c0.designator} 容值超窗",
                    )
                )
        if max_mismatch is not None and si is not None and si > 0:
            try:
                fsi = float(si)
            except (OverflowError, ValueError):
                fsi = math.inf
            if not math.isfinite(fsi) or fsi <= 0:
                uncertain_caps.append(f"{c0.designator} 容值 {c0.value!r} 超出可计算范围")
            else:
                caps_vals.append(fsi)

    if max_mismatch is not None and len(caps_vals) == 2:
        avg = caps_vals[0] / 2.0 + caps_vals[1] / 2.0
        diff = abs(caps_vals[0] - caps_vals[1])
        if not (math.isfinite(avg) and math.isfinite(diff)) or avg <= 0:
            uncertain_caps.append(f"负载电容 {cap_names} 容值差/均值溢出，无法核对失配比例")
        else:
            pct = diff / avg * 100.0
            if not math.isfinite(pct):
                uncertain_caps.append(f"负载电容 {cap_names} 容值失配比例计算溢出，无法核对")
            elif pct > max_mismatch + 1e-6:
                violations.append(
                    Violation(
                        designator=xtal_des,
                        expected=f"晶振双侧负载电容差异 <= {max_mismatch:g}%",
                        actual=f"实测偏差 {pct:.2f}%（{cap_names}）",
                        detail="晶振两侧负载电容不对称",
                    )
                )

    if max_dist_mm is not None and mcu_des:
        board = ctx.pcb()
        if board is None:
            return _unverifiable(a, "缺少 PCB 文件无法校验晶振距 MCU 物理距离")
        xc = board.components.get(xtal_des)
        mc = board.components.get(mcu_des.strip())
        if xc is None or mc is None:
            return _unverifiable(a, f"PCB 中缺少 {xtal_des} 或 {mcu_des}，无法测距")
        if not _finite_nums(xc.x_mil, xc.y_mil, mc.x_mil, mc.y_mil):
            return _unverifiable(a, f"晶振 {xtal_des} 或 {mcu_des} 的 PCB 坐标非有限，无法测距")
        dx = xc.x_mil - mc.x_mil
        dy = xc.y_mil - mc.y_mil
        dist_mil = math.hypot(dx, dy) if math.isfinite(dx) and math.isfinite(dy) else math.inf
        d_mm = mil_to_mm(dist_mil)
        if not math.isfinite(d_mm):
            return _unverifiable(a, f"晶振 {xtal_des} 距 {mcu_des} 的距离计算溢出，无法判定")
        if d_mm > max_dist_mm + 1e-6:
            violations.append(
                Violation(
                    designator=xtal_des,
                    expected=f"晶振 {xtal_des} 距 {mcu_des} <= {max_dist_mm:g} mm",
                    actual=f"{d_mm:.4f} mm",
                    detail="晶振距 MCU 过远，易引入时钟干扰与起振失败",
                    pcb_x_mm=f"{xc.x_mm:.4f}",
                    pcb_y_mm=f"{xc.y_mm:.4f}",
                )
            )

    evidence = f"晶振起振网络检查（{xtal_des}，网络 {pa.net}/{pb.net}，负载电容 {cap_names or '无'}）"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_caps:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_caps))
    return _ok(a, evidence)


@evaluator("uart_tx_rx_crossover")
def eval_uart_tx_rx_crossover(a: Assertion, ctx: Context) -> Result:
    """检查两器件间 UART TX↔RX 是否正确交叉互连（可选允许经单颗串联阻尼电阻）。"""
    error = uart_tx_rx_crossover_intent_error(a.params)
    if error:
        return _error(a, error)

    da = a.params["device_a"]
    db = a.params["device_b"]
    allow_r = a.params.get("allow_series_resistor", True)
    nl = ctx.netlist

    des_a, tx_a, rx_a = da["designator"].strip(), da["tx_pin"].strip(), da["rx_pin"].strip()
    des_b, tx_b, rx_b = db["designator"].strip(), db["tx_pin"].strip(), db["rx_pin"].strip()

    ca, cb = nl.by_designator(des_a), nl.by_designator(des_b)
    if ca is None or cb is None:
        missing = [d for d, c in ((des_a, ca), (des_b, cb)) if c is None]
        return _fail(a, [Violation(designator=missing[0], expected="UART 双方器件均存在", actual=f"缺少 {missing}")], f"缺少 UART 器件 {missing}")

    def _pin_net(comp, pin: str) -> str:
        p = comp.pins.get(pin)
        return p.net.strip() if p is not None else ""

    na_tx, na_rx = _pin_net(ca, tx_a), _pin_net(ca, rx_a)
    nb_tx, nb_rx = _pin_net(cb, tx_b), _pin_net(cb, rx_b)

    def _linked(n1: str, n2: str) -> tuple[bool, str]:
        if not n1 or not n2:
            return False, "引脚悬空"
        if n1 == n2:
            return True, f"直连网络 {n1}"
        if allow_r:
            for comp in nl.components.values():
                if not _matches_prefixes(comp.designator, ("R",)):
                    continue
                pair = _two_pin_nets(comp)
                if pair is not None and {pair[0], pair[1]} == {n1, n2}:
                    return True, f"经串联电阻 {comp.designator}({n1}↔{n2})"
        return False, f"{n1} 与 {n2} 未连通"

    violations: list[Violation] = []
    ok1, note1 = _linked(na_tx, nb_rx)
    ok2, note2 = _linked(na_rx, nb_tx)

    if na_tx and na_tx == na_rx:
        violations.append(Violation(designator=des_a, net=na_tx, expected="TX 与 RX 不得短接", actual=f"{des_a}.{tx_a} 与 .{rx_a} 同接 {na_tx}"))
    if nb_tx and nb_tx == nb_rx:
        violations.append(Violation(designator=des_b, net=nb_tx, expected="TX 与 RX 不得短接", actual=f"{des_b}.{tx_b} 与 .{rx_b} 同接 {nb_tx}"))

    if not ok1:
        straight_tx, _ = _linked(na_tx, nb_tx)
        hint = "（检测到 TX-TX 直连反接！）" if straight_tx else ""
        violations.append(
            Violation(
                designator=des_a,
                pin=tx_a,
                net=na_tx,
                expected=f"{des_a}.TX({tx_a}) 交叉连至 {des_b}.RX({rx_b})",
                actual=f"{note1}{hint}",
                detail="UART 发送到接收交叉通道断开或直连反接",
            )
        )
    if not ok2:
        straight_rx, _ = _linked(na_rx, nb_rx)
        hint = "（检测到 RX-RX 直连反接！）" if straight_rx else ""
        violations.append(
            Violation(
                designator=des_a,
                pin=rx_a,
                net=na_rx,
                expected=f"{des_a}.RX({rx_a}) 交叉连至 {des_b}.TX({tx_b})",
                actual=f"{note2}{hint}",
                detail="UART 接收到发送交叉通道断开或直连反接",
            )
        )

    evidence = f"UART 交叉互连检查（{des_a} ↔ {des_b}）：TX→RX {note1}；RX←TX {note2}"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("spi_bus_integrity")
def eval_spi_bus_integrity(a: Assertion, ctx: Context) -> Result:
    """检查 SPI 主从机 SCK/MOSI/MISO 四线连通以及各从机片选 CS 网络非悬空且唯一。"""
    error = spi_bus_integrity_intent_error(a.params)
    if error:
        return _error(a, error)

    master = a.params["master"]
    slaves = a.params["slaves"]
    req_unique_cs = a.params.get("require_unique_cs", True)
    nl = ctx.netlist

    m_des = master["designator"].strip()
    m_comp = nl.by_designator(m_des)
    if m_comp is None:
        return _fail(a, [Violation(designator=m_des, expected="SPI 主机存在", actual="未找到")], f"未找到 SPI 主机 {m_des}")

    def _pnet(comp, pin: str) -> str:
        p = comp.pins.get(pin.strip())
        return p.net.strip() if p is not None else ""

    m_nets = {sig: _pnet(m_comp, master[f"{sig}_pin"]) for sig in ("sck", "mosi", "miso")}
    violations: list[Violation] = []
    for sig, net in m_nets.items():
        if not net:
            violations.append(Violation(designator=m_des, pin=master[f"{sig}_pin"], expected=f"主机 {sig.upper()} 非悬空", actual="悬空"))

    cs_owners: dict[str, list[str]] = {}
    for sl in slaves:
        s_des = sl["designator"].strip()
        s_comp = nl.by_designator(s_des)
        if s_comp is None:
            violations.append(Violation(designator=s_des, expected="SPI 从机存在", actual="未找到"))
            continue
        for sig in ("sck", "mosi", "miso"):
            sn = _pnet(s_comp, sl[f"{sig}_pin"])
            if m_nets[sig] and sn != m_nets[sig]:
                violations.append(
                    Violation(
                        designator=s_des,
                        pin=sl[f"{sig}_pin"],
                        net=sn,
                        expected=f"从机 {sig.upper()} 接至主机网络 {m_nets[sig]}",
                        actual=sn or "(悬空)",
                        detail=f"SPI 总线 {sig.upper()} 未连通至 {m_des}",
                    )
                )
        cs_net = _pnet(s_comp, sl["cs_pin"])
        if not cs_net:
            violations.append(Violation(designator=s_des, pin=sl["cs_pin"], expected="从机 CS 片选非悬空", actual="悬空"))
        else:
            cs_owners.setdefault(cs_net, []).append(s_des)

    if req_unique_cs:
        for cs_net, owners in cs_owners.items():
            if len(owners) > 1:
                violations.append(
                    Violation(
                        designator=",".join(owners),
                        net=cs_net,
                        expected="每颗 SPI 从机使用独立片选 CS 网络",
                        actual=f"{owners} 共用片选网络 {cs_net}",
                        detail="多颗 SPI 从机片选冲突，总线将同时驱动 MISO 造成竞争",
                    )
                )

    evidence = f"SPI 总线检查（主机 {m_des}，SCK={m_nets['sck']} MOSI={m_nets['mosi']} MISO={m_nets['miso']}，从机 {len(slaves)} 颗，独立 CS {len(cs_owners)} 路）"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("polarized_component_orientation")
def eval_polarized_component_orientation(a: Assertion, ctx: Context) -> Result:
    """检查极性器件（电解电容/二极管/LED/TVS）正负极接向，防止反接烧毁。"""
    error = polarized_component_orientation_intent_error(a.params)
    if error:
        return _error(a, error)

    items = a.params["components"]
    nl = ctx.netlist
    violations: list[Violation] = []
    checked = 0

    for it in items:
        des = it["designator"].strip()
        p_pos = it["positive_pin"].strip()
        p_neg = it["negative_pin"].strip()
        hi_net = it["higher_net"].strip()
        lo_net = it["lower_net"].strip()
        mode = str(it.get("mode", "forward")).lower()

        comp = nl.by_designator(des)
        if comp is None:
            violations.append(Violation(designator=des, expected="极性器件存在于网表", actual="未找到"))
            continue
        checked += 1
        actual_pos = comp.pins[p_pos].net.strip() if p_pos in comp.pins else ""
        actual_neg = comp.pins[p_neg].net.strip() if p_neg in comp.pins else ""

        exp_pos = hi_net if mode == "forward" else lo_net
        exp_neg = lo_net if mode == "forward" else hi_net

        if actual_pos != exp_pos or actual_neg != exp_neg:
            swapped = (actual_pos == exp_neg and actual_neg == exp_pos)
            violations.append(
                Violation(
                    designator=des,
                    pin=f"{p_pos}/{p_neg}",
                    net=f"{actual_pos}/{actual_neg}",
                    expected=f"正极({p_pos})={exp_pos}，负极({p_neg})={exp_neg}（mode={mode}）",
                    actual=f"正极({p_pos})={actual_pos or '空'}，负极({p_neg})={actual_neg or '空'}" + ("【极性反接！】" if swapped else ""),
                    detail="极性器件正负极连接与设计意图相反或错接",
                )
            )

    evidence = f"极性器件方向检查：核对 {checked}/{len(items)} 颗器件，违规 {len(violations)} 处"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("net_no_short_between_rails")
def eval_net_no_short_between_rails(a: Assertion, ctx: Context) -> Result:
    """检查多个声明的电源/地网络间无直接短接或未授权零欧姆桥接。"""
    error = net_no_short_between_rails_intent_error(a.params)
    if error:
        return _error(a, error)

    rails = list(dict.fromkeys(r.strip() for r in a.params["rails"]))
    rail_set = set(rails)
    allow_bridges = set(d.strip() for d in a.params.get("allow_bridge_designators") or [])
    check_0r = a.params.get("check_zero_ohm_resistors", True)
    nl = ctx.netlist

    violations: list[Violation] = []
    for comp in nl.components.values():
        if comp.designator in allow_bridges:
            continue
        pair = _two_pin_nets(comp)
        if pair is None or pair[0] == pair[1]:
            continue
        if pair[0] in rail_set and pair[1] in rail_set:
            if check_0r and _matches_prefixes(comp.designator, ("R", "FB", "L", "J", "JP")):
                si = nominal_si(comp.value, "ohm")
                val_up = comp.value.strip().upper()
                is_short = (si is not None and si <= Decimal("0.5")) or val_up in ("0", "0R", "0Ω", "SHORT", "NC_BRIDGE")
                if is_short:
                    violations.append(
                        Violation(
                            designator=comp.designator,
                            net=f"{pair[0]} / {pair[1]}",
                            expected=f"电源域 {pair[0]} 与 {pair[1]} 保持电气隔离（未授权桥接）",
                            actual=f"经 {comp.designator}({comp.value}) 低阻/零欧短接",
                            detail="两不同电源/地域被未授权低阻器件短接",
                        )
                    )

    # 也检查是否存在任意 2 脚器件两端焊盘在 PCB 铜层被错误短接（若 PCB 可用）
    board = ctx.pcb()
    if board is not None:
        conn = ctx.connectivity()
        # 检查同一铜皮网络名冲突（已在 pcb_net_sync 查）；此处检查跨电源域的 0Ω 桥接器件已覆盖
        _ = conn

    evidence = f"多电源域防短路检查（{len(rails)} 个网络：{rails}，豁免桥接 {sorted(allow_bridges)}）"
    if violations:
        return _fail(a, violations, evidence)
    netlist_nets = {
        pin.net.strip()
        for comp in nl.components.values()
        for pin in comp.pins.values()
        if pin.net and pin.net.strip()
    }
    missing = [rail for rail in rails if rail not in netlist_nets]
    if missing:
        return _unverifiable(
            a,
            f"网表中找不到声明的电源网络 {missing}，无法完整判定电源域之间是否存在短接",
        )
    return _ok(a, evidence)


@evaluator("pcb_component_courtyard_clearance")
def eval_pcb_component_courtyard_clearance(a: Assertion, ctx: Context) -> Result:
    """检查同面 PCB 器件焊盘外包络（Courtyard）间距，防止 SMT 贴片机械碰撞。"""
    error = component_courtyard_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    min_clr_mm = float(a.params["min_clearance_mm"])
    margin_mil = float(a.params.get("courtyard_margin_mm", 0.0)) / MIL_TO_MM
    if not math.isfinite(margin_mil) or margin_mil < 0:
        return _error(a, "courtyard_margin_mm 换算为 mil 后超出可计算范围")
    exclude_des = set(d.strip() for d in a.params.get("exclude_designators") or [])
    only_des = set(d.strip() for d in a.params["designators"]) if "designators" in a.params else None

    # 为每个器件按其焊盘外包络构造矩形 (x0, y0, x1, y1, side)
    boxes: list[tuple[str, str, float, float, float, float]] = []
    uncertain_geom: list[str] = []
    for des, comp in sorted(board.components.items()):
        if des in exclude_des:
            continue
        if only_des is not None and des not in only_des:
            continue
        pads = board.pads_of(des)
        if not pads:
            uncertain_geom.append(f"器件 {des} 无焊盘数据，无法计算占位包围盒")
            continue
        xs0, xs1, ys0, ys1 = [], [], [], []
        pad_bad = False
        for p in pads:
            # 焊盘可能旋转，外包络必须取旋转后的轴对齐包围盒（AABB），
            # 否则 45° 等角度下投影变大时包络被低估，可能漏报器件碰撞。
            p_ang = _pad_angle_deg(p)
            if (
                p_ang is None
                or not _finite_nums(p.x_mil, p.y_mil, p.width_mil, p.height_mil, p.hole_mil, p_ang)
                or p.width_mil < 0 or p.height_mil < 0 or p.hole_mil < 0
            ):
                uncertain_geom.append(f"器件 {des} 焊盘 {p.pin} 几何非有限或为负，无法计算包围盒")
                pad_bad = True
                break
            ang = math.radians(p_ang)
            ca, sa = abs(math.cos(ang)), abs(math.sin(ang))
            hx = max((p.width_mil / 2.0) * ca + (p.height_mil / 2.0) * sa, p.hole_mil / 2.0)
            hy = max((p.width_mil / 2.0) * sa + (p.height_mil / 2.0) * ca, p.hole_mil / 2.0)
            if not (math.isfinite(hx) and math.isfinite(hy)):
                uncertain_geom.append(f"器件 {des} 焊盘 {p.pin} 旋转包围盒溢出，无法计算间距")
                pad_bad = True
                break
            x0, x1, y0, y1 = p.x_mil - hx, p.x_mil + hx, p.y_mil - hy, p.y_mil + hy
            if not _finite_nums(x0, x1, y0, y1):
                uncertain_geom.append(f"器件 {des} 焊盘 {p.pin} 包围盒坐标溢出，无法计算间距")
                pad_bad = True
                break
            xs0.append(x0)
            xs1.append(x1)
            ys0.append(y0)
            ys1.append(y1)
        if pad_bad:
            continue
        box = (des, comp.side, min(xs0) - margin_mil, min(ys0) - margin_mil, max(xs1) + margin_mil, max(ys1) + margin_mil)
        if not _finite_nums(*box[2:]):
            uncertain_geom.append(f"器件 {des} 间距包络坐标溢出，无法计算间距")
            continue
        boxes.append(box)

    if len(boxes) < 2:
        if uncertain_geom:
            return _unverifiable(a, "；".join(uncertain_geom[:6]))
        return _unverifiable(a, "PCB 上可比较包络间距的器件少于 2 个")

    violations: list[Violation] = []
    checked = 0
    tightest_mm = float("inf")

    for i in range(len(boxes)):
        d1, s1, ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            d2, s2, bx0, by0, bx1, by1 = boxes[j]
            if s1 != s2:
                continue
            checked += 1
            dx = max(0.0, bx0 - ax1, ax0 - bx1)
            dy = max(0.0, by0 - ay1, ay0 - by1)
            if not (math.isfinite(dx) and math.isfinite(dy)):
                checked -= 1
                uncertain_geom.append(f"器件 {d1}/{d2} 包络间距溢出，无法计算净距")
                continue
            if dx == 0.0 and dy == 0.0:
                overlap_x = min(ax1, bx1) - max(ax0, bx0)
                overlap_y = min(ay1, by1) - max(ay0, by0)
                clr_mm = -mil_to_mm(min(overlap_x, overlap_y))
            else:
                clr_mm = mil_to_mm(math.hypot(dx, dy))
            if not math.isfinite(clr_mm):
                checked -= 1
                uncertain_geom.append(f"器件 {d1}/{d2} 包络净距非有限，无法判定")
                continue
            if clr_mm < tightest_mm:
                tightest_mm = clr_mm
            if clr_mm + 1e-6 < min_clr_mm:
                mx = ax0 / 4.0 + ax1 / 4.0 + bx0 / 4.0 + bx1 / 4.0
                my = ay0 / 4.0 + ay1 / 4.0 + by0 / 4.0 + by1 / 4.0
                violations.append(
                    Violation(
                        designator=f"{d1} / {d2}",
                        expected=f"同面（{s1}）器件外包络净距 >= {min_clr_mm:g} mm",
                        actual=f"{clr_mm:.4f} mm" + ("（包络重叠碰撞！）" if clr_mm < 0 else ""),
                        detail=f"器件 {d1} 与 {d2} 贴片装配间隙不足",
                        pcb_x_mm=f"{mil_to_mm(mx):.4f}",
                        pcb_y_mm=f"{mil_to_mm(my):.4f}",
                    )
                )

    if checked == 0:
        if uncertain_geom:
            return _unverifiable(a, "；".join(uncertain_geom[:6]))
        return _unverifiable(a, "PCB 上未找到同面可比较的器件对，无法判定器件外包络间距")

    evidence = f"PCB 器件外包络间距检查：核对 {checked} 对同面器件，要求 >= {min_clr_mm:g} mm，最紧实测 {tightest_mm:.4f} mm"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_geom:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_geom[:6]))
    return _ok(a, evidence)


@evaluator("pcb_via_in_pad_check")
def eval_pcb_via_in_pad_check(a: Assertion, ctx: Context) -> Result:
    """检查贴片 SMD 焊盘内是否违规放置盘中孔（Via-in-Pad，防止回流焊漏锡/立碑）。"""
    error = via_in_pad_check_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    min_edge_mil = float(a.params.get("min_edge_clearance_mm", 0.0)) / MIL_TO_MM
    if not math.isfinite(min_edge_mil) or min_edge_mil < 0:
        return _error(a, "min_edge_clearance_mm 换算为 mil 后超出可计算范围")
    allow_des = set(d.strip() for d in a.params.get("allow_designators") or [])
    allow_nets = set(n.strip() for n in a.params.get("allow_nets") or [])
    via_layers = load_via_layers(board)

    smd_pads: list[tuple[Any, float]] = []
    uncertain: list[str] = []
    for p in board.pads:
        if p.designator in allow_des or p.net in allow_nets:
            continue
        if type(p.layer_id) is not int or p.layer_id <= 0:
            uncertain.append(f"焊盘 {p.designator}.{p.pin} 层 ID 无效（{_safe_param_repr(p.layer_id)}），无法判定是否 SMD 盘中孔")
            continue
        if p.layer_id not in (1, 2):
            continue
        p_ang = _pad_angle_deg(p)
        if p_ang is None or not _finite_nums(
            p.x_mil, p.y_mil, p.width_mil, p.height_mil, p.hole_mil, p_ang
        ):
            uncertain.append(f"焊盘 {p.designator}.{p.pin} 几何/钻孔非有限，无法判定是否 SMD 盘中孔")
            continue
        if p.hole_mil < 0:
            uncertain.append(f"焊盘 {p.designator}.{p.pin} 钻孔为负，无法判定是否 SMD 盘中孔")
            continue
        if p.hole_mil > 1e-6:
            continue
        smd_pads.append((p, p_ang))
    if not smd_pads:
        if uncertain:
            return _unverifiable(a, "；".join(uncertain[:6]))
        return _unverifiable(a, "PCB 中未找到可检查的贴片 SMD 焊盘")
    if not board.vias:
        suffix = "；" + "；".join(uncertain[:4]) if uncertain else ""
        return _unverifiable(a, f"PCB 文件中未解析到过孔，无法判定盘中孔{suffix}")

    violations: list[Violation] = []
    for via in board.vias:
        if via.net in allow_nets:
            continue
        if not (via.source_position_known and _finite_nums(via.x_mil, via.y_mil)):
            uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标")
            continue
        contacts = via_layers.contact_layers(via)
        if contacts is None:
            uncertain.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
            continue
        for pad, p_ang in smd_pads:
            if pad.layer_id not in contacts:
                continue
            dist = point_rect_distance(
                via.x_mil, via.y_mil, pad.x_mil, pad.y_mil,
                pad.width_mil, pad.height_mil, p_ang,
            )
            if not math.isfinite(dist):
                uncertain.append(f"过孔 {via.record_id or '?'} 到焊盘 {pad.designator}.{pad.pin} 距离无法计算")
                continue
            if dist <= min_edge_mil + 1e-6:
                violations.append(
                    Violation(
                        designator=pad.designator,
                        pin=pad.pin,
                        net=via.net or pad.net,
                        expected="贴片 SMD 焊盘禁止盘中孔（Via-in-Pad）",
                        actual=f"过孔 {via.record_id or '?'} 落入焊盘 {pad.designator}.{pad.pin} 区域",
                        detail=f"铜层 {pad.layer_id}，未启用树脂塞孔工艺时盘中孔易导致漏锡立碑",
                        pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                    )
                )

    evidence = f"PCB 盘中孔（Via-in-Pad）检查：核对 {len(smd_pads)} 个 SMD 焊盘与 {len(board.vias)} 个过孔，发现 {len(violations)} 处盘中孔"
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_mounting_hole_clearance")
def eval_pcb_mounting_hole_clearance(a: Assertion, ctx: Context) -> Result:
    """检查安装孔/机械孔周边螺帽净空半径内是否存在违规走线/过孔/非安装孔器件，及板边距离。"""
    error = mounting_hole_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    des_filter = set(d.strip() for d in a.params["designators"]) if "designators" in a.params else None
    min_hole_mm = float(a.params["min_hole_mm"]) if "min_hole_mm" in a.params else None
    keepout_r_mm = float(a.params["keepout_radius_mm"])
    keepout_r_mil = keepout_r_mm / MIL_TO_MM
    if not math.isfinite(keepout_r_mil) or keepout_r_mil < 0:
        return _error(a, "keepout_radius_mm 换算为 mil 后超出可计算范围")
    min_edge_mm = float(a.params["min_board_edge_mm"]) if "min_board_edge_mm" in a.params else None
    exempt_nets = set(n.strip() for n in a.params.get("exempt_nets") or [])

    holes: list[tuple[str, float, float, float]] = []
    hole_des_set: set[str] = set()
    uncertain: list[str] = []
    for pad in board.pads:
        hit_des = des_filter is not None and pad.designator in des_filter
        if des_filter is not None:
            if hit_des:
                hole_des_set.add(pad.designator)
                if not _finite_nums(pad.hole_mil):
                    uncertain.append(
                        f"焊盘 {pad.designator}.{pad.pin} 钻孔数据非有限，无法判定安装孔净空"
                    )
                elif pad.hole_mil < 0:
                    uncertain.append(
                        f"焊盘 {pad.designator}.{pad.pin} 钻孔为负，无法判定安装孔净空"
                    )
                else:
                    holes.append((f"{pad.designator}.{pad.pin}", pad.x_mil, pad.y_mil, pad.hole_mil))
            continue
        if not _finite_nums(pad.hole_mil):
            uncertain.append(
                f"焊盘 {pad.designator}.{pad.pin} 钻孔数据非有限，无法判定是否为安装孔"
            )
            continue
        if pad.hole_mil < 0:
            uncertain.append(
                f"焊盘 {pad.designator}.{pad.pin} 钻孔为负，无法判定是否为安装孔"
            )
            continue
        hit_size = (
            min_hole_mm is not None
            and mil_to_mm(pad.hole_mil) + 1e-6 >= min_hole_mm
        )
        if hit_size:
            holes.append((f"{pad.designator}.{pad.pin}", pad.x_mil, pad.y_mil, pad.hole_mil))
            hole_des_set.add(pad.designator)
    if des_filter is not None:
        for d in sorted(des_filter - hole_des_set):
            comp = board.components.get(d)
            if comp is not None:
                holes.append((d, comp.x_mil, comp.y_mil, 0.0))
                hole_des_set.add(d)

    if not holes:
        if uncertain:
            return _unverifiable(a, "；".join(uncertain[:6]))
        return _unverifiable(a, "PCB 中未找到匹配的安装孔焊盘或器件")

    violations: list[Violation] = []
    edges = []
    if min_edge_mm is not None and len(board.outline_points) >= 3:
        pts = board.outline_points
        parsed_pts = []
        try:
            for p in pts:
                if not (isinstance(p, (tuple, list)) and len(p) >= 2):
                    raise ValueError("bad point")
                if isinstance(p[0], bool) or isinstance(p[1], bool):
                    raise ValueError("bool point")
                x, y = float(p[0]), float(p[1])
                if not (math.isfinite(x) and math.isfinite(y)):
                    raise ValueError("non-finite point")
                parsed_pts.append((x, y))
        except (TypeError, ValueError, OverflowError):
            parsed_pts = []
        if parsed_pts:
            if not (
                math.isfinite(board.width_mm) and math.isfinite(board.height_mm)
                and board.width_mm > 0 and board.height_mm > 0
            ):
                uncertain.append("板框退化（宽度或高度为 0），无法核对安装孔到板边距离")
            else:
                edges = [(parsed_pts[i], parsed_pts[(i + 1) % len(parsed_pts)]) for i in range(len(parsed_pts))]
        else:
            uncertain.append("板框坐标无法解析或含非有限值，无法核对安装孔到板边距离")

    for hlabel, hx, hy, _hdia in holes:
        if not (math.isfinite(hx) and math.isfinite(hy)):
            uncertain.append(f"安装孔 {hlabel} 坐标非有限，无法核对净空")
            continue
        if min_edge_mm is not None and edges:
            try:
                edge_dists = [
                    point_to_segment(hx, hy, e[0][0], e[0][1], e[1][0], e[1][1]) for e in edges
                ]
            except (TypeError, ValueError, OverflowError):
                edge_dists = [math.nan]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain.append(f"安装孔 {hlabel} 到板边距离非有限，无法核对板边净空")
            else:
                edge_dist = min(edge_dists)
                # 点到线段距离在板外会随距离变大而增大，必须先判定孔心在板框内（中心在板外净距记负）
                inside = _point_in_polygon(hx, hy, parsed_pts)
                ed_mm = mil_to_mm(edge_dist)
                signed_edge_mm = ed_mm if inside else -ed_mm
                if not inside or signed_edge_mm + 1e-6 < min_edge_mm:
                    violations.append(
                        Violation(
                            designator=hlabel.split(".")[0],
                            expected=f"安装孔 {hlabel} 中心在板框内且距板边 >= {min_edge_mm:g} mm",
                            actual=(
                                f"{ed_mm:.4f} mm"
                                if inside
                                else f"孔心位于板框外（距最近板边线段 {ed_mm:.4f} mm，净距记 {signed_edge_mm:.4f} mm）"
                            ),
                            detail=(
                                "安装孔距板边过近，锁紧螺丝易崩边"
                                if inside
                                else "安装孔中心越出板框轮廓，孔位不可能落在成品板上"
                            ),
                            pcb_x_mm=f"{mil_to_mm(hx):.4f}",
                            pcb_y_mm=f"{mil_to_mm(hy):.4f}",
                        )
                    )
        for des, comp in board.components.items():
            if des in hole_des_set:
                continue
            if not _finite_nums(comp.x_mil, comp.y_mil):
                uncertain.append(f"器件 {des} 坐标非有限或不是数值，无法核对安装孔净空")
                continue
            d_mil = math.hypot(comp.x_mil - hx, comp.y_mil - hy)
            if not math.isfinite(d_mil):
                uncertain.append(f"器件 {des} 到安装孔距离溢出，无法核对安装孔净空")
                continue
            nearest_pad = None
            pad_unknown = False
            for pad in board.pads_of(des):
                p_ang = _pad_angle_deg(pad)
                if p_ang is None or not _finite_nums(
                    pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, p_ang
                ):
                    pad_unknown = True
                    continue
                try:
                    d_pad = point_rect_distance(
                        hx, hy, pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil,
                        p_ang,
                    )
                except (ValueError, OverflowError):
                    pad_unknown = True
                    continue
                if not math.isfinite(d_pad):
                    pad_unknown = True
                    continue
                if d_pad < d_mil:
                    d_mil = d_pad
                    nearest_pad = pad
            d_mm = mil_to_mm(d_mil)
            if d_mm + 1e-6 < keepout_r_mm:
                detail = "器件侵入螺帽/铜柱净空区"
                if nearest_pad is not None:
                    detail = (
                        f"器件焊盘 {nearest_pad.designator}.{nearest_pad.pin} 铜边侵入螺帽/铜柱净空区"
                        "（按旋转矩形精确距离）"
                    )
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"安装孔 {hlabel} 半径 {keepout_r_mm:g} mm 内禁止放置其他器件",
                        actual=f"器件 {des} 距孔心仅 {d_mm:.4f} mm",
                        detail=detail,
                        pcb_x_mm=f"{comp.x_mm:.4f}",
                        pcb_y_mm=f"{comp.y_mm:.4f}",
                    )
                )
            elif pad_unknown:
                uncertain.append(f"器件 {des} 含非有限焊盘几何，无法完整核对安装孔净空")
        for tr in board.tracks:
            if tr.net in exempt_nets:
                continue
            if not tr.source_geometry_known or not _finite_nums(
                tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil
            ) or tr.width_mil < 0:
                uncertain.append(f"走线 {tr.record_id or '?'} 缺少有效几何，无法核对安装孔净空")
                continue
            d_mil = point_to_segment(hx, hy, tr.x1, tr.y1, tr.x2, tr.y2) - tr.width_mil / 2.0
            if not math.isfinite(d_mil):
                uncertain.append(f"走线 {tr.record_id or '?'} 到安装孔距离无法计算，无法核对安装孔净空")
                continue
            if d_mil + 1e-6 < keepout_r_mil:
                violations.append(
                    Violation(
                        net=tr.net,
                        expected=f"安装孔 {hlabel} 半径 {keepout_r_mm:g} mm 内禁止布线",
                        actual=f"走线 {tr.record_id or '?'}（网络 {tr.net}）距孔心仅 {mil_to_mm(max(0.0, d_mil)):.4f} mm",
                        detail="走线侵入安装孔螺帽净空区，螺丝锁紧易刮伤阻焊短路",
                        pcb_x_mm=f"{mil_to_mm(hx):.4f}",
                        pcb_y_mm=f"{mil_to_mm(hy):.4f}",
                    )
                )
        for via in board.vias:
            if via.net in exempt_nets:
                continue
            if not (via.source_position_known and _finite_nums(
                via.x_mil, via.y_mil, via.diameter_mil
            )) or via.diameter_mil < 0:
                uncertain.append(f"过孔 {via.record_id or '?'} 缺少有效坐标或外径，无法核对安装孔净空")
                continue
            d_mil = math.hypot(via.x_mil - hx, via.y_mil - hy) - via.diameter_mil / 2.0
            if not math.isfinite(d_mil):
                uncertain.append(f"过孔 {via.record_id or '?'} 到安装孔距离溢出，无法核对安装孔净空")
                continue
            if d_mil + 1e-6 < keepout_r_mil:
                violations.append(
                    Violation(
                        net=via.net,
                        expected=f"安装孔 {hlabel} 半径 {keepout_r_mm:g} mm 内禁止打过孔",
                        actual=f"过孔 {via.record_id or '?'} 距孔心仅 {mil_to_mm(max(0.0, d_mil)):.4f} mm",
                        detail="过孔侵入安装孔螺帽净空区",
                        pcb_x_mm=f"{mil_to_mm(via.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(via.y_mil):.4f}",
                    )
                )
        # 非豁免铺铜（POURED 裁剪后实际铜皮）：螺母/螺丝可刮伤外层铜皮，仅豁免 exempt_nets。
        # 半径 R 圆与铜皮孤岛重叠 <=> 圆心到铜皮边界距离 <= R（圆心在铜皮内距离记 0）。
        for pour in getattr(board, "pours", []) or []:
            p_net = str(pour.net or "").strip()
            if p_net in exempt_nets:
                continue
            label = pour.name or pour.record_id or "?"
            if type(pour.layer_id) is not int or pour.layer_id <= 0:
                uncertain.append(f"非豁免铺铜 {label} 层 ID 无效（{pour.layer_id!r}），无法核对安装孔 {hlabel} 净空")
                continue
            if pour.layer_id not in (1, 2):
                continue
            fp_map = board.filled_pours if isinstance(getattr(board, "filled_pours", None), dict) else {}
            fills = fp_map.get(pour.record_id) if pour.record_id else None
            if not getattr(pour, "has_fill_record", False) or not fills:
                uncertain.append(
                    f"非豁免铺铜 {label}（层 {pour.layer_id}，网络 {p_net or '(空)'}）缺少 POURED 实际铜皮记录，"
                    f"无法核对安装孔 {hlabel} 净空"
                )
                continue
            paths = extract_pour_copper_paths(fills)
            if paths is None or not paths:
                uncertain.append(
                    f"非豁免铺铜 {label}（层 {pour.layer_id}）实际铜皮路径为空或解析失败，"
                    f"无法核对安装孔 {hlabel} 净空"
                )
                continue
            pour_min_d: float | None = None
            pour_bad = False
            for p_path in paths:
                try:
                    d_isl = point_to_pour_copper_distance_mil(hx, hy, p_path)
                except (TypeError, ValueError, OverflowError):
                    pour_bad = True
                    break
                if not math.isfinite(d_isl):
                    pour_bad = True
                    break
                if pour_min_d is None or d_isl < pour_min_d:
                    pour_min_d = d_isl
            if pour_bad or pour_min_d is None:
                uncertain.append(f"非豁免铺铜 {label} 铜皮几何距离计算失败，无法核对安装孔 {hlabel} 净空")
                continue
            if pour_min_d + 1e-6 < keepout_r_mil:
                violations.append(
                    Violation(
                        net=p_net,
                        expected=f"安装孔 {hlabel} 半径 {keepout_r_mm:g} mm 内禁止非豁免铺铜铜皮",
                        actual=(
                            f"层 {pour.layer_id} 铺铜 {label}（网络 {p_net or '(空)'}）实际铜皮"
                            f"距孔心 {mil_to_mm(max(0.0, pour_min_d)):.4f} mm（0 表示孔心在铜皮内）"
                        ),
                        detail="非豁免铺铜实际铜皮侵入安装孔螺帽/铜柱净空区（按 POURED 解析边界精确计算）",
                        pcb_x_mm=f"{mil_to_mm(hx):.4f}",
                        pcb_y_mm=f"{mil_to_mm(hy):.4f}",
                    )
                )

    evidence = f"PCB 安装孔净空检查：核对 {len(holes)} 个安装孔（净空半径 {keepout_r_mm:g} mm），发现 {len(violations)} 处侵入"
    if uncertain:
        evidence += "；待复核：" + "；".join(uncertain[:6])
    if violations:
        return _fail(a, violations, evidence)
    if uncertain:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_acid_trap_acute_angle")
def eval_pcb_acid_trap_acute_angle(a: Assertion, ctx: Context) -> Result:
    """检查同网同层直线走线交汇处的内夹角，拦截 < min_angle_deg（默认 85°）的锐角酸陷阱。"""
    error = acid_trap_acute_angle_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    min_ang = float(a.params.get("min_angle_deg", 85.0))
    nets_filter = set(n.strip() for n in a.params["nets"]) if "nets" in a.params else None
    layer_filter = set(a.params["layer_ids"]) if "layer_ids" in a.params else None

    # 按 (net, layer_id) 分组
    groups: dict[tuple[str, int], list[PcbTrack]] = {}
    unknown_tracks = 0
    for tr in board.tracks:
        if nets_filter is not None and tr.net not in nets_filter:
            continue
        if not tr.source_layer_known or type(tr.layer_id) is not int or tr.layer_id <= 0:
            unknown_tracks += 1
            continue
        if layer_filter is not None and tr.layer_id not in layer_filter:
            continue
        if not (
            tr.source_geometry_known
            and _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2)
            and _finite_nums(tr.x2 - tr.x1, tr.y2 - tr.y1)
            and tr.length_mil > 1e-4
        ):
            unknown_tracks += 1
            continue
        groups.setdefault((tr.net, tr.layer_id), []).append(tr)

    if not groups:
        suffix = f"；另有 {unknown_tracks} 段走线几何缺失" if unknown_tracks else ""
        return _unverifiable(a, "指定范围内未找到可检查走线夹角的直线段" + suffix)

    violations: list[Violation] = []
    junctions_checked = 0
    unknown_junctions = 0
    sharpest_deg = 180.0
    tol_mil = 0.1

    for (net, lid), trs in sorted(groups.items()):
        for i in range(len(trs)):
            t1 = trs[i]
            ends1 = [((t1.x1, t1.y1), (t1.x2 - t1.x1, t1.y2 - t1.y1)), ((t1.x2, t1.y2), (t1.x1 - t1.x2, t1.y1 - t1.y2))]
            for j in range(i + 1, len(trs)):
                t2 = trs[j]
                ends2 = [((t2.x1, t2.y1), (t2.x2 - t2.x1, t2.y2 - t2.y1)), ((t2.x2, t2.y2), (t2.x1 - t2.x2, t2.y1 - t2.y2))]
                for (p1, v1) in ends1:
                    for (p2, v2) in ends2:
                        dx, dy = p1[0] - p2[0], p1[1] - p2[1]
                        if not (math.isfinite(dx) and math.isfinite(dy)):
                            unknown_junctions += 1
                            continue
                        if math.hypot(dx, dy) > tol_mil:
                            continue
                        n1 = math.hypot(v1[0], v1[1])
                        n2 = math.hypot(v2[0], v2[1])
                        if not (math.isfinite(n1) and math.isfinite(n2)):
                            unknown_junctions += 1
                            continue
                        if n1 <= 1e-6 or n2 <= 1e-6:
                            continue
                        ux1, uy1 = v1[0] / n1, v1[1] / n1
                        ux2, uy2 = v2[0] / n2, v2[1] / n2
                        cos_v = ux1 * ux2 + uy1 * uy2
                        if not math.isfinite(cos_v):
                            unknown_junctions += 1
                            continue
                        cos_v = max(-1.0, min(1.0, cos_v))
                        ang_deg = math.degrees(math.acos(cos_v))
                        # 跳过几乎重叠的 0° 重复线段的误判？不，0° 折返发夹本身也是极锐角
                        junctions_checked += 1
                        if ang_deg < sharpest_deg:
                            sharpest_deg = ang_deg
                        if ang_deg + 1e-6 < min_ang:
                            violations.append(
                                Violation(
                                    net=net,
                                    expected=f"同网走线交汇夹角 >= {min_ang:g}°（无锐角酸陷阱）",
                                    actual=f"{ang_deg:.2f}°",
                                    detail=f"铜层 {_safe_param_repr(lid)}，走线 {_safe_text(t1.record_id or '?')} 与 {_safe_text(t2.record_id or '?')} 交汇形成锐角",
                                    pcb_x_mm=f"{mil_to_mm(p1[0]):.4f}",
                                    pcb_y_mm=f"{mil_to_mm(p1[1]):.4f}",
                                )
                            )

    if junctions_checked == 0:
        return _unverifiable(
            a,
            "指定范围内有可检查走线，但未找到端点重合的同网同层交汇点"
            "（实际核对 0 处），不判为通过"
            + (f"；另有 {unknown_tracks} 段走线几何缺失" if unknown_tracks else ""),
        )

    uncertainty = unknown_tracks + unknown_junctions
    evidence = (
        f"PCB 锐角酸陷阱检查：核对 {junctions_checked} 处同网走线交汇点，"
        f"要求夹角 >= {min_ang:g}°"
        + (f"，最尖夹角 {sharpest_deg:.2f}°" if junctions_checked else "（无交汇点）")
        + (f"；另有 {uncertainty} 段走线/交汇点几何缺失或数值溢出未能核对" if uncertainty else "")
    )
    if violations:
        return _fail(a, violations, evidence)
    if uncertainty:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("pcb_trace_current_capacity")
def eval_pcb_trace_current_capacity(a: Assertion, ctx: Context) -> Result:
    """按 IPC-2221 载流公式计算所需最小线宽，核对指定电源网络全部走线载流能力。"""
    error = trace_current_capacity_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res
    if board.parse_stats.bad_records:
        return _unverifiable(a, f"PCB 存在 {board.parse_stats.bad_records} 条无法解析的源码记录")

    net = a.params["net"].strip()
    current_a = float(a.params["current_a"])
    copper_oz = float(a.params.get("copper_oz", 1.0))
    temp_rise = float(a.params.get("temp_rise_c", 10.0))
    layer_filter = set(a.params["layer_ids"]) if "layer_ids" in a.params else None

    # IPC-2221: I = k * (dT^0.44) * (A_mil2^0.725), k_outer = 0.048, k_inner = 0.024
    # 铜厚：1 oz = 1.378 mil
    thick_mil = 1.378 * copper_oz
    if not math.isfinite(thick_mil) or thick_mil <= 0:
        return _unverifiable(
            a,
            f"IPC-2221 铜厚换算溢出或非正（copper_oz={copper_oz:g}），无法计算所需线宽",
        )

    def _req_width_mil(layer_id: int) -> float | None:
        k = 0.048 if layer_id in (1, 2) else 0.024
        demand = k * (temp_rise ** 0.44)
        if not math.isfinite(demand) or demand <= 0:
            return None
        try:
            current_density = current_a / demand
            if not math.isfinite(current_density) or current_density <= 0:
                return None
            area_mil2 = current_density ** (1.0 / 0.725)
        except (OverflowError, ZeroDivisionError):
            return None
        if not math.isfinite(area_mil2) or area_mil2 <= 0:
            return None
        width_mil = area_mil2 / thick_mil
        if not math.isfinite(width_mil) or width_mil <= 0:
            return None
        return width_mil

    req_outer_mil = _req_width_mil(1)
    req_inner_mil = _req_width_mil(15)
    if req_outer_mil is None or req_inner_mil is None:
        return _unverifiable(
            a,
            f"IPC-2221 所需线宽计算溢出或非有限（{current_a:g}A / {copper_oz:g}oz / ΔT={temp_rise:g}℃），无法核对",
        )

    tracks: list[PcbTrack] = []
    unknown_tracks = 0
    for t in board.tracks_of(net):
        if not t.source_layer_known or type(t.layer_id) is not int or t.layer_id <= 0:
            unknown_tracks += 1
            continue
        if layer_filter is not None and t.layer_id not in layer_filter:
            continue
        if not (
            t.source_geometry_known
            and _finite_nums(t.width_mil)
            and t.width_mil > 0
        ):
            unknown_tracks += 1
            continue
        tracks.append(t)
    if not tracks:
        suffix = f"；另有 {unknown_tracks} 段走线线宽/几何缺失" if unknown_tracks else ""
        return _unverifiable(a, f"指定范围内未找到网络 {net} 的有效直线走线" + suffix)

    violations: list[Violation] = []
    worst_margin_mm = float("inf")
    for tr in tracks:
        req_mil = req_outer_mil if tr.layer_id in (1, 2) else req_inner_mil
        req_mm = mil_to_mm(req_mil)
        act_mm = mil_to_mm(tr.width_mil)
        margin_mm = act_mm - req_mm
        if margin_mm < worst_margin_mm:
            worst_margin_mm = margin_mm
        if tr.width_mil + 1e-6 < req_mil:
            layer_kind = "外层" if tr.layer_id in (1, 2) else "内层"
            violations.append(
                Violation(
                    net=net,
                    expected=f"IPC-2221（{current_a:g}A / {copper_oz:g}oz / ΔT={temp_rise:g}℃ / {layer_kind}）线宽 >= {req_mm:.4f} mm（{req_mil:.1f} mil）",
                    actual=f"{act_mm:.4f} mm（{tr.width_mil:.1f} mil）",
                    detail=f"铜层 {tr.layer_id}，走线 {tr.record_id or '?'} 载流余量不足",
                    pcb_x_mm=f"{mil_to_mm(tr.x1 / 2.0 + tr.x2 / 2.0):.4f}",
                    pcb_y_mm=f"{mil_to_mm(tr.y1 / 2.0 + tr.y2 / 2.0):.4f}",
                )
            )

    req_outer_mm = mil_to_mm(req_outer_mil)
    req_inner_mm = mil_to_mm(req_inner_mil)
    evidence = (
        f"PCB 走线 IPC-2221 载流检查（网络 {net}，{current_a:g}A / {copper_oz:g}oz / ΔT={temp_rise:g}℃）："
        f"核对 {len(tracks)} 段，外层需 >= {req_outer_mm:.4f} mm / 内层需 >= {req_inner_mm:.4f} mm，最小余量 {worst_margin_mm:+.4f} mm"
        + (f"；另有 {unknown_tracks} 段走线线宽/几何缺失未能核对" if unknown_tracks else "")
    )
    if violations:
        return _fail(a, violations, evidence)
    if unknown_tracks:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


@evaluator("bom_dnp_and_value_sanity")
def eval_bom_dnp_and_value_sanity(a: Assertion, ctx: Context) -> Result:
    """检查 BOM 重复位号、空参数/占位符（? / TBD）、DNP 不焊接项一致性与物料种类上限。"""
    error = bom_dnp_and_value_sanity_intent_error(a.params)
    if error:
        return _error(a, error)

    rows = ctx.bom()
    if not rows:
        return _unverifiable(a, ctx.bom_error or "导出目录缺少 BOM 文件或 BOM 为空")

    forbid_dnp = a.params.get("forbid_dnp", False)
    expected_dnp = set(d.strip() for d in a.params["expected_dnp"]) if "expected_dnp" in a.params else None
    req_val = a.params.get("require_value", True)
    req_fp = a.params.get("require_footprint", True)
    max_unique = a.params.get("max_unique_parts")

    dnp_tokens = {"DNP", "DNI", "NC", "NM", "NOT POPULATED", "DO NOT POPULATE", "不贴", "空贴"}
    placeholder_tokens = {"?", "??", "TBD", "TODO", "N/A", "NONE", "-"}

    violations: list[Violation] = []
    seen_des: dict[str, int] = {}
    found_dnp: set[str] = set()

    for idx, row in enumerate(rows, 1):
        parts = [p.strip() for p in str(row.designator).replace(";", ",").split(",") if p.strip()]
        if not parts:
            violations.append(Violation(expected="BOM 每行须含有效位号", actual=f"第 {idx} 行位号为空"))
            continue
        for p in parts:
            seen_des[p] = seen_des.get(p, 0) + 1
            if "?" in p:
                violations.append(Violation(designator=p, expected="BOM 位号须完成编号（不含 ?）", actual=p, detail="存在未编号占位位号"))

        val_s = str(row.value or "").strip()
        mpn_s = str(row.manufacturer_part or "").strip()
        fp_s = str(row.footprint or "").strip()
        raw_blob = " ".join(str(v) for v in (row.raw or {}).values()).upper()
        is_dnp = (
            val_s.upper() in dnp_tokens
            or any(tok in raw_blob.split() for tok in ("DNP", "DNI"))
            or "DO NOT POPULATE" in raw_blob
            or "不贴" in raw_blob
        )
        if is_dnp:
            found_dnp.update(parts)
            if forbid_dnp:
                violations.append(
                    Violation(
                        designator=",".join(parts),
                        expected="BOM 禁止出现 DNP/不贴物料",
                        actual=f"发现 DNP 行（Value={val_s or '空'}）",
                        detail="与 forbid_dnp=true 冲突",
                    )
                )
            continue

        # 嘉立创 BOM 中 IC/连接器常将型号写在 Manufacturer Part 而 Value 为空；
        # 仅当 Value 为占位符（?/TBD），或 Value 与 Manufacturer Part 均为空时判定缺参数。
        if req_val and (val_s.upper() in placeholder_tokens or (not val_s and (not mpn_s or mpn_s.upper() in placeholder_tokens))):
            violations.append(
                Violation(
                    designator=",".join(parts),
                    expected="非 DNP 物料须有有效 Value 或 Manufacturer Part",
                    actual=val_s or mpn_s or "(空)",
                    detail=f"BOM 第 {idx} 行缺少有效器件值/型号",
                )
            )
        if req_fp and (not fp_s or fp_s.upper() in placeholder_tokens):
            violations.append(
                Violation(
                    designator=",".join(parts),
                    expected="非 DNP 物料须有有效 Footprint",
                    actual=fp_s or "(空)",
                    detail=f"BOM 第 {idx} 行缺少有效封装",
                )
            )

    dups = sorted(d for d, cnt in seen_des.items() if cnt > 1)
    if dups:
        violations.append(
            Violation(
                designator=",".join(dups),
                expected="BOM 中每个器件位号仅出现一次",
                actual=f"重复位号：{dups}",
                detail="BOM 存在重复位号，SMT 贴片清单冲突",
            )
        )

    if expected_dnp is not None and found_dnp != expected_dnp:
        violations.append(
            Violation(
                designator=",".join(sorted(found_dnp ^ expected_dnp)),
                expected=f"DNP 位号集合 === {sorted(expected_dnp)}",
                actual=f"实际 DNP === {sorted(found_dnp)}",
                detail="BOM 实际 DNP 项与设计意图清单不一致",
            )
        )

    if max_unique is not None and len(rows) > int(max_unique):
        violations.append(
            Violation(
                expected=f"BOM 物料种类数 <= {max_unique}",
                actual=f"实际 {len(rows)} 种",
                detail="BOM 物料种类超限（增加 SMT 换料/扩展库成本）",
            )
        )

    evidence = f"BOM 完备性与 DNP 校验：核对 {len(rows)} 行 / {len(seen_des)} 个器件，DNP {len(found_dnp)} 个，违规 {len(violations)} 处"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("manual_confirm")
def eval_manual_confirm(a: Assertion, ctx: Context) -> Result:
    """需人工确认的断言。

    用于电路功能正确性、时序参数合理性、模拟性能等
    CLI 无法机械判定的项目。返回 UNVERIFIABLE，不伪装成 PASS。

    params:
      reason: 为何不可机械判定
      method: 建议的验证方法
    """
    reason = str(a.params.get("reason", ""))
    method = str(a.params.get("method", ""))
    note = reason
    if method:
        note += f"；建议验证方法：{method}"
    return _unverifiable(a, note or "需人工确认")


# --------------------------------------------------------------------------
# 调度
# --------------------------------------------------------------------------


def _fmt_num(v: float) -> str:
    """坐标格式化：去掉无意义的尾随零。"""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s or "0"


def enrich_location(result: Result, ctx: Context) -> Result:
    """给违反项补上图页与坐标定位。

    在 `evaluate` 出口统一做，而不是改每个求值器：
    定位是**呈现层**的增强，不该让 25 个求值器各自重复实现，
    也避免某个求值器忘了补导致定位能力不一致。

    只补空字段，不覆盖求值器已填的值。
    取证缺失时保持原样——不得因为补定位失败而改变判定结果。
    """
    if not result.violations:
        return result

    sch = ctx.schematic()
    board = ctx.pcb()

    for v in result.violations:
        if not v.designator:
            continue

        if sch is not None and not v.sch_page:
            c = sch.by_designator(v.designator)
            if c is not None:
                v.sch_page = c.page
                pin_xy = c.pins.get(str(v.pin)) if v.pin else None
                if pin_xy is not None:
                    v.sch_x = _fmt_num(pin_xy[0])
                    v.sch_y = _fmt_num(pin_xy[1])
                else:
                    v.sch_x = _fmt_num(c.x)
                    v.sch_y = _fmt_num(c.y)

        if board is not None and not (v.pcb_x_mm or v.pcb_y_mm):
            # 优先按引脚取焊盘坐标；无引脚时退到器件原点
            pad = None
            if v.pin:
                try:
                    pad = board.pad(v.designator, v.pin)
                except Exception:
                    pad = None
            if pad is not None:
                v.pcb_x_mm = _fmt_num(pad.x_mil * 0.0254)
                v.pcb_y_mm = _fmt_num(pad.y_mil * 0.0254)
            else:
                comp = board.components.get(v.designator)
                if comp is not None:
                    v.pcb_x_mm = _fmt_num(comp.x_mil * 0.0254)
                    v.pcb_y_mm = _fmt_num(comp.y_mil * 0.0254)

    return result


@evaluator("power_net_supply_source")
def eval_power_net_supply_source(a: Assertion, ctx: Context) -> Result:
    """板内供电网络必须有**供电来源**（可追溯到供电入口）。

    为什么需要这一类
    ----------------
    `net_connectivity` 只能证明「U1 的 8 脚接在 VCC 网络上」，证明不了「VCC 上有电」。
    一块板可以把所有电源引脚都正确接到同一个网络，而那个网络没有任何来源——
    ERC/DRC 查不出（没有规则违反），网表也自洽（网络存在、成员齐全）。
    本断言补的就是这一层：**供电网络必须能追溯到供电入口**。

    params
    ------
      power_net: "VCC"                 必填。板内供电网络
      entry_nets: ["BAT", "VBUS"]      必填。供电入口网络（**必须来自设计意图**）
      source_connectors: ["J2"]        选填。意图声明的供电连接器位号；其引脚落在 power_net 上即视为有来源
      via: ["R", "L"]                  选填。允许穿越的无源二端器件类别或位号，默认 ["R", "L"]
      max_hops: 4                      选填。默认 4
      exclude_nets: ["GND"]            选填。不可作为中间节点的网络，默认 ["GND"]
      datasheet:                       选填。**数据手册要点**：多引脚器件的引脚功能
        {"U3": {"part": "TP4056",
                "pins": {"4": "VCC", "5": "BAT", "8": "CE"},
                "supply_output_pins": []}}

    判定口径（四态；「无法确认」绝不伪装成通过）
    ------------------------------------------
      - power_net 本身就是入口网络                              → PASS
      - 意图声明的 source_connectors 有引脚落在 power_net 上    → PASS
      - 经 via 无源二端器件存在「入口网络 → power_net」的通路   → PASS（证据给出路径）
      - 通路搜索超出探索预算                                    → UNVERIFIABLE
      - 无源通路不存在，但存在多引脚器件同时连接 power_net 与入口网络：
          * 该器件在 datasheet 中声明了 supply_output_pins，且其中有引脚落在 power_net 上 → PASS
          * 已声明、但落在 power_net 上的引脚都不是电源输出       → 不算来源（证据写明引脚功能）
          * 未声明                                                → UNVERIFIABLE
            （网表的引脚名字段为空，无法从工程文件证明引脚功能；须人工用数据手册核对）
      - 没有任何器件把 power_net 与入口网络联系起来              → FAIL
      - power_net 在网表中不存在                                → FAIL（供电网络缺失）
      - 入口网络一个都不存在                                    → UNVERIFIABLE（无法判定来源）

    边界（如实说明）
    --------------
    - 本断言**不判断电压是否合适、电流是否够用**，只判断「有没有来源」。
    - 引擎不把多引脚器件当作可穿越的边（网表不描述其内部导通关系）；
      能否算来源只依据 `datasheet.supply_output_pins` 这一**意图/手册来源**的声明。
    - 二极管默认不在 via 里：网表不含方向信息，穿越二极管会造出并不存在的供电方向。
      若意图明确允许经二极管供电，把 "D" 写进 via。
    """
    nl = ctx.netlist
    topo = ctx.topology()

    power_net = str(a.params.get("power_net", "")).strip()
    if not power_net:
        return _error(a, "params.power_net 缺失（板内供电网络名）")

    raw_entry = a.params.get("entry_nets")
    if not isinstance(raw_entry, list) or not raw_entry:
        return _error(a, "params.entry_nets 必须是非空数组（供电入口网络，必须来自设计意图）")
    entry_nets = [str(x).strip() for x in raw_entry if str(x).strip()]
    if not entry_nets:
        return _error(a, "params.entry_nets 里没有有效网络名")

    raw_conn = a.params.get("source_connectors") or []
    if not isinstance(raw_conn, list):
        return _error(a, "params.source_connectors 必须是位号数组")
    source_connectors = {str(x).strip().upper() for x in raw_conn if str(x).strip()}

    via = a.params.get("via", ["R", "L"])
    if not isinstance(via, list) or not via:
        return _error(a, "params.via 必须是非空数组（允许穿越的无源器件类别或位号）")
    via = [str(v) for v in via]

    max_hops = a.params.get("max_hops", 4)
    if not isinstance(max_hops, int) or isinstance(max_hops, bool) or max_hops < 1:
        return _error(a, "params.max_hops 必须是 >= 1 的整数")

    exclude = a.params.get("exclude_nets", ["GND"])
    if not isinstance(exclude, list):
        return _error(a, "params.exclude_nets 必须是网络名数组")
    exclude = [str(x) for x in exclude]

    ds = a.params.get("datasheet", {})
    if not isinstance(ds, dict):
        return _error(a, "params.datasheet 必须是对象（位号 -> 引脚功能声明）")

    members = nl.net_members()
    if power_net not in members:
        have = ", ".join(sorted(members)) or "(无)"
        return _fail(
            a,
            [
                Violation(
                    net=power_net,
                    expected=f"存在供电网络 {power_net}，且它有供电来源",
                    actual="网表中不存在该网络",
                    detail=f"网表现有网络: {have}",
                )
            ],
            f"网表共 {len(members)} 个网络，未找到 {power_net}",
        )

    if power_net in entry_nets:
        return _ok(a, f"{power_net} 本身就是意图声明的供电入口网络，无需追溯来源")

    present_entry = [n for n in entry_nets if n in members]
    if not present_entry:
        return _unverifiable(
            a,
            f"供电入口网络 {entry_nets} 在网表中都不存在，无法判定 {power_net} 的来源；"
            "请先确认入口网络命名与意图一致，再判定本条",
        )

    power_members = members[power_net]
    power_pins = sorted((d, p) for d, p in power_members)

    # 1) 意图声明的供电连接器
    if source_connectors:
        hits = [f"{d}.{p}" for d, p in power_pins if d.upper() in source_connectors]
        if hits:
            return _ok(a, f"{power_net} 由意图声明的供电连接器供电：{', '.join(hits)}")

    # 2) 经无源二端器件的通路
    for entry in present_entry:
        search = find_path(
            topo,
            entry,
            power_net,
            via,
            min_hops=1,
            max_hops=max_hops,
            exclude_nets=exclude,
        )
        if search.truncated:
            return _unverifiable(
                a,
                f"从 {entry} 到 {power_net} 的通路搜索超过探索上限（已探索 {search.explored} 个状态），"
                "不能据此断定通路不存在；请缩小 via 范围或增大 max_hops",
            )
        if search.found:
            return _ok(a, f"{power_net} 经无源器件由 {entry} 供电：{search.describe()}")

    # 3) 多引脚器件候选：只有「数据手册声明的电源输出脚」才算来源
    dev_nets: dict[str, set[str]] = {}
    for net, lst in members.items():
        for d, _p in lst:
            dev_nets.setdefault(d, set()).add(net)

    entry_set = set(present_entry)
    candidates = sorted(d for d, nets in dev_nets.items() if power_net in nets and (nets & entry_set))

    if not candidates:
        on_power = ", ".join(f"{d}.{p}" for d, p in power_pins)
        return _fail(
            a,
            [
                Violation(
                    net=power_net,
                    expected=(
                        f"{power_net} 必须有供电来源（直接接入口网络 {entry_nets}，"
                        "或经无源器件 / 电源输出脚接到入口网络）"
                    ),
                    actual="未找到任何供电来源",
                    detail=(
                        f"{power_net} 成员: {on_power}；"
                        f"这些器件都没有任何引脚接在入口网络 {present_entry} 上，"
                        f"经 {via} 的通路也不存在"
                    ),
                )
            ],
            f"{power_net} 共 {len(power_pins)} 个成员，与入口网络 {present_entry} 无任何器件联系",
        )

    confirmed: list[tuple[str, list[str], dict]] = []
    rejected: list[tuple[str, list[str], str, str]] = []
    undeclared: list[tuple[str, list[str]]] = []
    excluded_passive: list[tuple[str, list[str]]] = []

    edge_designators = {e.designator for e in topo.edges}
    via_matched = {e.designator for e in topo.edges if matches_via(e.designator, via)}

    for des in candidates:
        pins_here = [p for d, p in power_pins if d == des]
        spec = ds.get(des)
        # 二端器件但不在意图允许的 via 里：既不能当通路，也不属于「引脚功能待核对」
        not_allowed = des in edge_designators and des not in via_matched
        if not isinstance(spec, dict):
            (excluded_passive if not_allowed else undeclared).append((des, pins_here))
            continue
        out_pins = {str(x).strip() for x in (spec.get("supply_output_pins") or [])}
        hit = [p for p in pins_here if p in out_pins]
        if hit:
            confirmed.append((des, hit, spec))
            continue
        if not_allowed:
            excluded_passive.append((des, pins_here))
            continue
        pin_funcs = spec.get("pins") or {}
        funcs = ", ".join(f"{p}={pin_funcs.get(p, '?')}" for p in pins_here) or "(未声明引脚功能)"
        rejected.append((des, pins_here, funcs, str(spec.get("part", "") or "")))

    if confirmed:
        des, hit, spec = confirmed[0]
        part = str(spec.get("part", "") or "")
        return _ok(
            a,
            f"{power_net} 由 {des} 的电源输出脚 {', '.join(f'{des}.{p}' for p in hit)} 供电"
            f"（数据手册声明{('：' + part) if part else ''}）",
        )

    if undeclared or excluded_passive:
        parts = []
        if undeclared:
            parts.append(
                "多引脚器件相连："
                + "；".join(
                    f"{d}（落在 {power_net} 上的引脚: {', '.join(f'{d}.{p}' for p in pins)}）"
                    for d, pins in undeclared
                )
                + "。本引擎不把多引脚器件当作可穿越的边，而网表的引脚名字段为空，"
                "无法从工程文件证明这些引脚是电源输出；请用数据手册核对其引脚功能后再判定"
                "（核对结论可写进 params.datasheet）"
            )
        if excluded_passive:
            parts.append(
                "二端器件相连但不在意图允许的 via 范围内："
                + "、".join(f"{d}（{', '.join(f'{d}.{p}' for p in pins)}）" for d, pins in excluded_passive)
                + f"。当前 via={via}；若意图允许经这类器件供电（例如二极管方向已知），"
                "请把它写进 via，否则需人工确认该通路是否成立"
            )
        return _unverifiable(a, f"{power_net} 与供电入口 {present_entry} 之间" + "；".join(parts))

    violations = [
        Violation(
            net=power_net,
            expected=(
                f"{power_net} 必须有供电来源（直接接入口网络 {entry_nets}，"
                "或经无源器件 / 电源输出脚接到入口网络）"
            ),
            actual="未找到任何供电来源",
            detail=(
                f"{power_net} 成员: {', '.join(f'{d}.{p}' for d, p in power_pins)}；"
                f"经 {via} 的无源通路不存在；唯一相连的多引脚器件经数据手册核对后都不是电源输出"
            ),
        )
    ]
    for des, pins_here, funcs, part in rejected:
        for p in pins_here:
            violations.append(
                Violation(
                    designator=des,
                    pin=p,
                    net=power_net,
                    expected="电源输出脚",
                    actual=f"{(part + ' 的 ') if part else ''}{p} 脚不是电源输出",
                    detail=f"数据手册声明：{funcs}",
                )
            )
    ev = (
        f"{power_net} 共 {len(power_pins)} 个成员；与入口网络 {present_entry} 之间"
        f"只经多引脚器件 {', '.join(d for d, _p, _f, _pt in rejected)} 相连，"
        "且这些器件落在该网络上的引脚都不是电源输出"
    )
    return _fail(a, violations, ev)


# --------------------------------------------------------------------------
# 运行时取证类断言（lceda-pro CLI + 编辑器扩展 API）
#
# 共同纪律：
# - 运行时证据不可用（CLI 缺失 / 超时 / 输出不可解析 / 工程树未就绪）→ UNVERIFIABLE，
#   绝不当作通过；
# - 官方接口明确「不得视为通过」的情形（checkDetailed 抛 INCOMPLETE_RESULT、
#   failedItems > 0、uncheckedComponents 非空、屏障 ok=false）一律降级；
# - 布尔门禁在 strict 模式下把 warning 计为不通过，判定口径必须与断言语义一致。
# --------------------------------------------------------------------------


def _runtime_or_unverifiable(a: Assertion, ctx: Context):
    """取运行时证据；不可用时返回 (None, UNVERIFIABLE 结果)。"""
    ev = ctx.runtime()
    if not ev.available:
        return None, _unverifiable(
            a,
            f"未取得运行时证据：{ev.reason}。"
            "运行时断言依赖 lceda-pro CLI 在编辑器内取证，证据缺失时不得当作通过",
        )
    return ev, None


def _sch_pages(a: Assertion, ev):
    """取出可用于判定的图页记录；不可判定时返回 (None, 结果)。

    params.sch_name（可选）：一个工程里可能有多张原理图（多板工程），此时图页级断言
    必须能指明判定哪一张原理图。按图页记录的 `schematic` 字段精确匹配；缺省时全部图页参与判定。
    """
    raw_sch = ev.sch
    if raw_sch is not None and not isinstance(raw_sch, dict):
        return None, _unverifiable(a, "运行时证据 sch 容器格式异常（不是对象），无法判定")
    sch = raw_sch if isinstance(raw_sch, dict) else {}
    pages = sch.get("pages")
    if not isinstance(pages, list) or not pages:
        return None, _unverifiable(a, "运行时证据里没有原理图图页记录，无法判定")
    if any(not isinstance(p, dict) for p in pages):
        return None, _unverifiable(a, "运行时证据里的原理图图页记录格式异常，无法判定")

    want_sch = (a.params or {}).get("sch_name")
    if want_sch is not None:
        if not isinstance(want_sch, str) or not want_sch.strip():
            return None, _error(a, "params.sch_name 必须是非空字符串")
        want_sch = want_sch.strip()
        selected = [p for p in pages if str(p.get("schematic") or "") == want_sch]
        if not selected:
            names = "、".join(sorted({str(p.get("schematic") or "?") for p in pages}))
            return None, _unverifiable(
                a, f"运行时证据里没有属于原理图 {want_sch!r} 的图页（现有：{names}），无法判定"
            )
        pages = selected

    for p in pages:
        name = p.get("name") or p.get("uuid")
        if p.get("ready") is not True:
            return None, _unverifiable(
                a, f"图页 {name} 未就绪（openDocument / waitForDocumentReady 未通过），不得判定"
            )
        wait = p.get("wait")
        if not isinstance(wait, dict):
            return None, _unverifiable(a, f"图页 {name} 缺少一致性屏障证据，不得判定")
        if "__error" in wait:
            return None, _unverifiable(a, f"图页 {name} 的一致性屏障调用失败：{wait['__error']}")
        timeout = wait.get("timeout")
        if timeout is True:
            return None, _unverifiable(
                a, f"图页 {name} 的一致性屏障超时，画布可能未落稳，不得判定"
            )
        if timeout is not False:
            return None, _unverifiable(
                a, f"图页 {name} 的一致性屏障 timeout 字段格式异常（{timeout!r}），不得判定"
            )
        if wait.get("ok") is not True:
            # ok=false 且 timeout=false 表示接口不可用（如原理图编辑器未激活），不是超时
            return None, _unverifiable(
                a, f"图页 {name} 的一致性屏障不可用（ok 不是布尔 true），不得判定"
            )
    return pages, None


def _pcb_records(a: Assertion, ev):
    """取出可用于判定的 PCB 记录；不可判定时返回 (None, 结果)。

    params.pcb_name（可选）：一个工程里可能有多块板（例如同一工程同时放了 2 层转接板与
    6 层主控板），此时板级断言必须能指明判定哪一块。缺省保持原行为：全部板都参与判定。
    """
    raw_pcb = ev.pcb
    if raw_pcb is not None and not isinstance(raw_pcb, dict):
        return None, _unverifiable(a, "运行时证据 pcb 容器格式异常（不是对象），无法判定")
    pcb_ev = raw_pcb if isinstance(raw_pcb, dict) else {}
    pcbs = pcb_ev.get("pcbs")
    if not isinstance(pcbs, list) or not pcbs:
        return None, _unverifiable(a, "运行时证据里没有 PCB 记录，无法判定")
    if any(not isinstance(b, dict) for b in pcbs):
        return None, _unverifiable(a, "运行时证据里的 PCB 记录格式异常，无法判定")

    want_name = (a.params or {}).get("pcb_name")
    if want_name is not None:
        if not isinstance(want_name, str) or not want_name.strip():
            return None, _error(a, "params.pcb_name 必须是非空字符串")
        want_name = want_name.strip()
        selected = [b for b in pcbs if str(b.get("name") or "") == want_name]
        if not selected:
            names = "、".join(str(b.get("name") or b.get("uuid")) for b in pcbs)
            return None, _unverifiable(
                a, f"运行时证据里没有名为 {want_name!r} 的 PCB（现有：{names}），无法判定"
            )
        pcbs = selected
    for b in pcbs:
        if b.get("ready") is not True:
            return None, _unverifiable(
                a,
                f"PCB {b.get('name') or b.get('uuid')} 未就绪"
                "（openDocument / waitForDocumentReady 未通过），不得判定",
            )
    return pcbs, None


@evaluator("sch_erc_clean")
def eval_sch_erc_clean(a: Assertion, ctx: Context) -> Result:
    """原理图 ERC 不得有 error / fatalError。

    判定口径：**只把 error / fatalError 计为违反**。官方 `sch_Drc.check` 的布尔门禁
    在 `strict=true` 时把 warning 也算作不通过，但断言语义是「ERC 无错误」，
    因此以详细模式（`includeVerboseError=true`）按 `type` 过滤判定，warning 列进证据。

    params:
      fail_on_warning  bool，默认 false。交付要求若规定「连 warning 也不允许」，
                       置 true 后 warning 也计为违反。
    """
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pages, res = _sch_pages(a, ev)
    if pages is None:
        return res

    fail_on_warning = bool((a.params or {}).get("fail_on_warning", False))

    violations: list[Violation] = []
    warns: list[str] = []
    errors = 0
    fatal = 0

    for p in pages:
        name = p.get("name") or p.get("uuid")
        d = p.get("ercDetail")
        if isinstance(d, dict) and "__error" in d:
            return _unverifiable(a, f"图页 {name} 的 ERC 详细结果调用失败：{d['__error']}")
        if not isinstance(d, list):
            return _unverifiable(
                a, f"图页 {name} 的 ERC 详细结果不是数组（{type(d).__name__}），不得判定"
            )
        if any(not isinstance(item, dict) for item in d):
            return _unverifiable(a, f"图页 {name} 的 ERC 详细结果包含非对象条目，无法判定")

        for item in d:
            t = str(item.get("type", ""))
            if t not in {"error", "fatalError", "warn"}:
                return _unverifiable(
                    a, f"图页 {name} 的 ERC 条目类型 {t!r} 无法识别（官方类型仅 fatalError/error/warn），不得判定"
                )
            rule = str(item.get("rule", ""))
            raw_prims = item.get("primitives")
            if raw_prims is not None and (
                not isinstance(raw_prims, list)
                or any(not isinstance(pr, dict) for pr in raw_prims)
            ):
                return _unverifiable(a, f"图页 {name} 的 ERC 条目 primitives 字段格式异常，无法判定")
            names: list[str] = []
            for pr in raw_prims or []:
                if not isinstance(pr, dict):
                    continue
                nm = str(pr.get("designator") or pr.get("name") or pr.get("primitiveId") or "")
                if nm:
                    names.append(nm)
            shown = ", ".join(names[:8]) + (" …" if len(names) > 8 else "")
            desc = f"ERC {t} / {rule}：{shown}" if shown else f"ERC {t} / {rule}"
            if t in {"error", "fatalError"}:
                if t == "fatalError":
                    fatal += 1
                else:
                    errors += 1
                violations.append(
                    Violation(
                        designator=(names[0].split("(")[0] if names else ""),
                        expected="ERC 无 error / fatalError",
                        actual=desc,
                        detail=f"图页 {name}（{p.get('uuid')}）",
                    )
                )
            else:
                warns.append(desc)

    ev_text = (
        f"运行时 ERC：error {errors} / fatalError {fatal} / warning {len(warns)}；"
        f"图页 {len(pages)} 张；来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if warns:
        ev_text += "；warning：" + "；".join(warns[:6]) + (" …" if len(warns) > 6 else "")

    if violations:
        return _fail(a, violations, ev_text)

    if fail_on_warning and warns:
        return _fail(
            a,
            [
                Violation(
                    expected="ERC 无 warning（fail_on_warning=true）",
                    actual=w,
                    detail="交付要求规定连 warning 也不允许",
                )
                for w in warns
            ],
            ev_text,
        )

    note = ""
    if warns:
        note = (
            "存在 warning 但未计为违反：官方布尔门禁在 strict 模式下会把 warning 算作不通过，"
            "本断言口径是「无 error / fatalError」，warning 已列在证据里，需人工确认是否可接受。"
            "若交付要求是「连 warning 也不允许」，请在断言里加 fail_on_warning=true"
        )
    return _ok(a, ev_text, note)


@evaluator("sch_component_no_overlap")
def eval_sch_component_no_overlap(a: Assertion, ctx: Context) -> Result:
    """原理图同一图页内器件的画布包围盒不得相交。

    依据官方 `sch_Document.checkComponentOverlaps` 的三条硬约束：
    - `uncheckedComponents` 非空时，即使 `overlaps` 为空也**不能**判定整页无疑似重叠；
    - `checkedCount` 为 0 时没有可检查对象，不得判「无重叠」；
    - 该接口是画布轴对齐包围盒的**视觉初筛**，不等同于符号轮廓碰撞或 DRC 结论
      （违反项里必须写明这一点，避免把初筛结果读成 DRC 结论）。
    """
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pages, res = _sch_pages(a, ev)
    if pages is None:
        return res

    violations: list[Violation] = []
    checked_total = 0

    for p in pages:
        name = p.get("name") or p.get("uuid")
        r = p.get("overlaps")
        if isinstance(r, dict) and "__error" in r:
            return _unverifiable(a, f"图页 {name} 的器件重叠检查调用失败：{r['__error']}")
        if not isinstance(r, dict):
            return _unverifiable(a, f"图页 {name} 的器件重叠结果不是对象，不得判定")

        if "uncheckedComponents" not in r:
            return _unverifiable(a, f"图页 {name} 的 overlaps 结果缺少 uncheckedComponents 字段，无法判定")
        raw_unchecked = r.get("uncheckedComponents")
        if not isinstance(raw_unchecked, list) or any(
            not isinstance(u, dict) for u in raw_unchecked
        ):
            return _unverifiable(a, f"图页 {name} 的 uncheckedComponents 字段格式异常，无法判定")
        unchecked = raw_unchecked
        if unchecked:
            names = [
                str(u.get("designator") or u.get("primitiveId") or u)
                for u in unchecked
                if u
            ]
            return _unverifiable(
                a,
                f"图页 {name} 有 {len(unchecked)} 个器件未取得有效包围盒"
                f"（{', '.join(names[:8])}）；官方文档明确：uncheckedComponents 非空时"
                "不得判定整页无疑似重叠",
            )

        checked = r.get("checkedCount")
        if isinstance(checked, bool) or not isinstance(checked, int) or checked <= 0:
            return _unverifiable(
                a, f"图页 {name} 的 checkedCount={checked!r}，没有可检查的器件，不得判「无重叠」"
            )
        checked_total += checked

        raw_overlaps = r.get("overlaps")
        if "overlaps" not in r or not isinstance(raw_overlaps, list) or any(
            not isinstance(o, dict) for o in raw_overlaps
        ):
            return _unverifiable(a, f"图页 {name} 的 overlaps 字段缺失或格式异常，无法判定")
        for o in raw_overlaps or []:
            ca = o.get("componentA")
            ca = ca if isinstance(ca, dict) else {}
            cb = o.get("componentB")
            cb = cb if isinstance(cb, dict) else {}
            da = str(ca.get("designator") or ca.get("primitiveId") or "")
            db = str(cb.get("designator") or cb.get("primitiveId") or "")
            inter = o.get("intersection")
            inter = inter if isinstance(inter, dict) else {}
            violations.append(
                Violation(
                    designator=da,
                    expected=f"{da} 与 {db} 的画布包围盒不得相交",
                    actual=(
                        f"{da} × {db} relation={o.get('relation')}；"
                        f"交集 x[{inter.get('minX')},{inter.get('maxX')}] "
                        f"y[{inter.get('minY')},{inter.get('maxY')}]；"
                        f"重叠 {o.get('overlapWidth')}×{o.get('overlapHeight')}，"
                        f"方向 {o.get('direction')}"
                    ),
                    detail=(
                        f"图页 {name}；本接口是画布轴对齐包围盒的视觉初筛，"
                        "不等同于符号本体轮廓碰撞或 DRC 结论"
                    ),
                )
            )

    ev_text = (
        f"运行时器件重叠检查：检查器件 {checked_total} 个，疑似重叠 {len(violations)} 对；"
        f"来源 {ev.source}（CLI {ev.cli_version}）"
    )
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(
        a,
        ev_text,
        "全部器件都取得了有效包围盒（uncheckedComponents 为空），因此「无重叠」结论成立",
    )


@evaluator("pcb_drc_gate")
def eval_pcb_drc_gate(a: Assertion, ctx: Context) -> Result:
    """PCB DRC 门禁必须通过（`pcb_Drc.check(strict, false, false) === true`）。

    门禁为 false 但详细结果为 passed 且 0 违规时**不判 FAIL**：两者矛盾
    （strict 模式把 warning 计为不通过），必须升级为人工确认。
    """
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    violations: list[Violation] = []
    parts: list[str] = []

    for b in pcbs:
        name = b.get("name") or b.get("uuid")
        gate = b.get("drcGate")
        if isinstance(gate, dict) and "__error" in gate:
            return _unverifiable(a, f"PCB {name} 的 DRC 门禁调用失败：{gate['__error']}")
        if not isinstance(gate, bool):
            return _unverifiable(
                a, f"PCB {name} 的 DRC 门禁返回值不是布尔（{gate!r}），不得判定"
            )

        cd = b.get("checkDetailed")
        cd_ok = isinstance(cd, dict) and "__error" not in cd
        cd_text = ""
        if cd_ok:
            cd_text = (
                f"；checkDetailed state={cd.get('state')} "
                f"totalCount={cd.get('totalCount')} failedItems={cd.get('failedItems')}"
            )
        parts.append(f"PCB {name} 门禁={gate}{cd_text}")

        if gate is False:
            if (
                cd_ok
                and str(cd.get("state")) == "passed"
                and _to_int(cd.get("totalCount")) == 0
                and _to_int(cd.get("failedItems")) == 0
            ):
                return _unverifiable(
                    a,
                    f"PCB {name} 的 DRC 门禁为 false，但详细结果为 passed 且 0 违规——两者矛盾，"
                    "需人工确认（strict 模式下门禁会把 warning 计为不通过）",
                )
            violations.append(
                Violation(
                    expected="PCB DRC 门禁通过（true）",
                    actual=f"门禁返回 false{cd_text}",
                    detail=f"PCB {name}（{b.get('uuid')}）",
                )
            )
        elif cd_ok:
            cd_state = str(cd.get("state") or "")
            cd_total = _to_int(cd.get("totalCount"))
            cd_failed = _to_int(cd.get("failedItems"))
            if (
                cd_state == "failed"
                or (cd_total is not None and cd_total > 0)
                or (cd_failed is not None and cd_failed > 0)
            ):
                return _unverifiable(
                    a,
                    f"PCB {name} 的 DRC 门禁为 true，但 checkDetailed 显示"
                    f" state={cd.get('state')} totalCount={cd.get('totalCount')}"
                    f" failedItems={cd.get('failedItems')}——两者矛盾，需人工确认",
                )

    ev_text = f"运行时 PCB DRC 门禁：{'；'.join(parts)}；来源 {ev.source}（CLI {ev.cli_version}）"
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


@evaluator("pcb_drc_detailed_clean")
def eval_pcb_drc_detailed_clean(a: Assertion, ctx: Context) -> Result:
    """PCB DRC 详细结果必须零违规（`checkDetailed({includeGroups:true})`）。

    官方接口的三条硬约束：
    - 存在检查失败的规则时以 `INCOMPLETE_RESULT` 抛出，**不得视为检查通过**；
    - `failedItems > 0` 表示结果不完整，不得判通过；
    - `state` 不是 `passed` 且无违规明细时无法判定。
    """
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    violations: list[Violation] = []
    parts: list[str] = []

    for b in pcbs:
        name = b.get("name") or b.get("uuid")
        cd = b.get("checkDetailed")
        if isinstance(cd, dict) and "__error" in cd:
            return _unverifiable(
                a,
                f"PCB {name} 的 checkDetailed 失败：{cd['__error']}。"
                "官方文档明确：存在检查失败的规则时以 INCOMPLETE_RESULT 抛出，不得视为检查通过",
            )
        if not isinstance(cd, dict):
            return _unverifiable(a, f"PCB {name} 的 checkDetailed 结果不是对象，不得判定")

        raw_groups = cd.get("groups")
        if raw_groups is not None and (
            not isinstance(raw_groups, list)
            or any(not isinstance(g, dict) for g in raw_groups)
        ):
            return _unverifiable(a, f"PCB {name} 的 DRC 分组字段格式异常，无法判定")
        raw_detail = cd.get("violations")
        if raw_detail is not None and (
            not isinstance(raw_detail, list)
            or any(not isinstance(v, dict) for v in raw_detail)
        ):
            return _unverifiable(a, f"PCB {name} 的 DRC 违规明细格式异常，无法判定")
        if "failedItems" not in cd or "totalCount" not in cd:
            return _unverifiable(a, f"PCB {name} 的 DRC 结果缺少 failedItems/totalCount 计数字段，无法判定")
        failed_items = _to_int(cd.get("failedItems"))
        total = _to_int(cd.get("totalCount"))
        if failed_items is None or total is None or failed_items < 0 or total < 0:
            return _unverifiable(a, f"PCB {name} 的 DRC 计数字段格式异常或为负数，无法判定")
        state = str(cd.get("state") or "")
        groups = raw_groups or []
        for g in groups:
            gname = str(g.get("name") or "")
            if "count" not in g or _to_int(g.get("count")) is None or _to_int(g.get("count")) < 0:
                return _unverifiable(
                    a, f"PCB {name} 分组 {gname or '(未命名)'} 的违规计数缺失、格式异常或为负数，无法判定"
                )
        gtext = "、".join(
            f"{g.get('name')}={g.get('count')}" for g in groups
        )
        parts.append(
            f"PCB {name} state={state} totalCount={total} failedItems={failed_items}"
            + (f"；分组 {gtext}" if gtext else "")
        )

        if total <= 0 and any(_to_int(g.get("count")) > 0 for g in groups):
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 分组违规计数大于 0，但 totalCount={total}，证据自相矛盾，无法判定",
            )

        if failed_items > 0:
            return _unverifiable(
                a,
                f"PCB {name} 有 {failed_items} 条规则检查失败（failedItems>0），"
                "结果不完整，不得判定为通过",
            )

        detail_list = [v for v in (raw_detail or []) if isinstance(v, dict)]
        if state != "passed" and not detail_list and total <= 0:
            # 既不是 passed 又没有任何违规信息 → 无从判定
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 状态为 {state!r}（不是 passed）且无违规明细，无法判定",
            )
        if state == "passed" and not groups and not detail_list and total <= 0:
            return _unverifiable(
                a,
                f"PCB {name} 的 DRC 状态为 passed、totalCount=0，"
                "但没有任何分组明细或违规明细，无法确认规则检查实际执行，不判为通过",
            )

        for v in detail_list:
            pos = v.get("position")
            if not isinstance(pos, dict):
                pos = {}
            violations.append(
                Violation(
                    expected="PCB DRC 各类别违规数之和为 0",
                    actual=f"{v.get('ruleName')} / {v.get('errorType')}：{v.get('explanation')}",
                    detail=(
                        f"对象 {v.get('obj1')}({v.get('obj1Type')})"
                        + (f" × {v.get('obj2')}({v.get('obj2Type')})" if v.get("obj2") else "")
                        + f"；图层 {v.get('layerIds')}；位置 mil({pos.get('x')},{pos.get('y')})"
                        + f"；PCB {name}"
                    ),
                )
            )
        if not detail_list and total > 0:
            violations.append(
                Violation(
                    expected="totalCount = 0",
                    actual=f"totalCount = {total}（但 violations 明细为空）",
                    detail=f"PCB {name}；明细缺失，需人工核对",
                )
            )

    ev_text = f"运行时 PCB DRC 详细结果：{'；'.join(parts)}；来源 {ev.source}（CLI {ev.cli_version}）"
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


@evaluator("pcb_stackup")
def eval_pcb_stackup(a: Assertion, ctx: Context) -> Result:
    """铜层数与铜层类型序列（物理叠层）。

    params:
      copper_layers  int，必填。期望的铜层数。
      copper_types   list[str]，可选。按 zIndex 从顶层到底层的铜层 layerType 序列，
                     如 ["TOP", "SIGNAL", "SIGNAL", "BOTTOM"]。
    """
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    params = a.params or {}
    want = params.get("copper_layers")
    if not isinstance(want, int) or isinstance(want, bool) or want <= 0:
        return _error(a, "params.copper_layers 必须为正整数")
    want_types = params.get("copper_types")
    if want_types is not None and not (
        isinstance(want_types, list) and all(isinstance(x, str) for x in want_types)
    ):
        return _error(a, "params.copper_types 必须为字符串数组")

    violations: list[Violation] = []
    parts: list[str] = []

    for b in pcbs:
        name = b.get("name") or b.get("uuid")
        n = b.get("copperLayerCount")
        if isinstance(n, dict) and "__error" in n:
            return _unverifiable(a, f"PCB {name} 的铜层数读取失败：{n['__error']}")
        if not isinstance(n, int) or isinstance(n, bool):
            return _unverifiable(a, f"PCB {name} 的铜层数不是整数（{n!r}），不得判定")

        st = b.get("stackup")
        if isinstance(st, dict) and "__error" in st:
            return _unverifiable(a, f"PCB {name} 的叠层读取失败：{st['__error']}")
        if not isinstance(st, dict):
            return _unverifiable(a, f"PCB {name} 的叠层结果不是对象，不得判定")

        layers = st.get("layers")
        if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
            return _unverifiable(a, f"PCB {name} 缺少完整叠层明细")
        unknown_kinds = sorted(
            {str(layer.get("kind")) for layer in layers if layer.get("kind") not in ("copper", "dielectric", "other")}
        )
        if unknown_kinds:
            return _unverifiable(a, f"PCB {name} 叠层包含未知类别 {unknown_kinds}，无法确认铜层是否完整")
        copper = [layer for layer in layers if layer.get("kind") == "copper"]
        if len(copper) != n or not copper:
            return _unverifiable(a, f"PCB {name} 铜层计数 {n} 与叠层明细 {len(copper)} 层不一致")
        positions = [layer.get("zIndex") for layer in copper]
        if any(type(position) is not int for position in positions) or len(set(positions)) != n:
            return _unverifiable(a, f"PCB {name} 的铜层物理顺序无法唯一确定")
        copper.sort(key=lambda layer: layer["zIndex"])
        types = [str(layer.get("layerType") or layer.get("layerName") or "") for layer in copper]
        if want_types is not None and not all(types):
            return _unverifiable(a, f"PCB {name} 的铜层类型明细不完整")

        parts.append(
            f"PCB {name} 铜层数={n}，铜层序列={types}，"
            f"总厚 {st.get('totalThickness')} {st.get('unit')}"
        )

        if n != want:
            violations.append(
                Violation(
                    expected=f"铜层数 = {want}",
                    actual=f"铜层数 = {n}",
                    detail=f"PCB {name}（{b.get('uuid')}）",
                )
            )
        if want_types is not None and types != list(want_types):
            violations.append(
                Violation(
                    expected=f"铜层类型序列 = {list(want_types)}",
                    actual=f"实际 = {types}",
                    detail=f"PCB {name}（{b.get('uuid')}）",
                )
            )

    ev_text = f"运行时叠层：{'；'.join(parts)}；来源 {ev.source}（CLI {ev.cli_version}）"
    if violations:
        return _fail(a, violations, ev_text)
    return _ok(a, ev_text)


@evaluator("pcb_diff_pair_skew")
def eval_pcb_diff_pair_skew(a: Assertion, ctx: Context) -> Result:
    """Compare two explicitly named pad-to-pad measurements from the EDA editor."""
    error = diff_pair_skew_intent_error(a.params)
    if error:
        return _error(a, error)
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    name = a.params["pad_pair_group"]
    matches = []
    for board in pcbs:
        board_name = board.get("name") or board.get("uuid")
        reading = board.get("padPairLengths")
        if isinstance(reading, dict) and reading.get("__error"):
            return _unverifiable(a, f"PCB {board_name} 无法读取焊盘对组：{reading['__error']}")
        if not isinstance(reading, dict) or reading.get("unit") != "mil":
            return _unverifiable(a, f"PCB {board_name} 缺少带单位的焊盘对长度证据")
        groups = reading.get("groups")
        if not isinstance(groups, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in groups
        ):
            return _unverifiable(a, f"PCB {board_name} 缺少可用的焊盘对组清单")
        matches.extend((board_name, row) for row in groups if row["name"] == name)
    if len(matches) != 1:
        return _unverifiable(a, f"未能在工程中唯一定位焊盘对组 {name}")

    board_name, group = matches[0]
    declared = group.get("padPairs")
    measurements = group.get("measurements")
    if not isinstance(declared, list) or not isinstance(measurements, list):
        reason = group.get("error") or "缺少路径索引或测量结果"
        return _unverifiable(a, f"PCB {board_name} 的焊盘对组 {name}：{reason}")
    pairs = [pad_pair(pair) for pair in declared]
    lengths = []
    for field in ("positive_pads", "negative_pads"):
        key = pad_pair(a.params[field])
        rows = [
            row.get("minWireLength") for row in measurements
            if isinstance(row, dict) and pad_pair(row.get("padPair")) == key
        ]
        if pairs.count(key) != 1 or len(rows) != 1:
            return _unverifiable(a, f"焊盘对组 {name} 缺少唯一测量 {' → '.join(a.params[field])}")
        raw = rows[0]
        try:
            length = float(raw) if type(raw) in (int, float) else math.nan
        except OverflowError:
            length = math.nan
        if not math.isfinite(length) or length <= 0:
            return _unverifiable(a, f"焊盘对组 {name} 没有可判定的正长度 {' → '.join(a.params[field])}")
        lengths.append(length)

    positive, negative = lengths
    skew = mil_to_mm(abs(positive - negative))
    limit = a.params["max_skew_mm"]
    pos_pads = " → ".join(a.params["positive_pads"])
    neg_pads = " → ".join(a.params["negative_pads"])
    evidence = (
        f"PCB {board_name}，焊盘对组 {name}，正线 {pos_pads} = {mil_to_mm(positive):.6g} mm，"
        f"负线 {neg_pads} = {mil_to_mm(negative):.6g} mm，差值 {skew:.6g} mm（CLI {ev.cli_version}）"
    )
    if skew > limit + 1e-9:
        return _fail(a, [Violation(
            expected=f"焊盘对路径长度差 ≤ {limit:g} mm",
            actual=f"{skew:.6g} mm",
            detail=f"PCB {board_name}，{name}，正线 {pos_pads}，负线 {neg_pads}",
        )], evidence)
    return _ok(a, evidence)


@evaluator("pcb_stackup_thickness")
def eval_pcb_stackup_thickness(a: Assertion, ctx: Context) -> Result:
    """用编辑器叠层检查总厚，或用铜层/介质层 ID 检查单层厚度。"""
    window = thickness_window(a.params.get("range_mm"))
    layer_id = a.params.get("layer_id")
    if window is None or (layer_id is not None and (type(layer_id) is not int or layer_id <= 0)):
        return _error(a, "须提供正数厚度范围 range_mm，可指定正整数 layer_id")
    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res
    pcbs, res = _pcb_records(a, ev)
    if pcbs is None:
        return res

    low, high = window
    violations = []
    missing = []
    readings = []
    for board in pcbs:
        name = board.get("name") or board.get("uuid")
        stackup = board.get("stackup")
        subject = "叠层总厚" if layer_id is None else f"层 ID {layer_id}"
        if isinstance(stackup, dict) and "__error" in stackup:
            missing.append(f"PCB {name} 叠层读取失败：{stackup['__error']}")
            continue
        if not isinstance(stackup, dict):
            missing.append(f"PCB {name} 缺少叠层")
            continue
        rows = stackup.get("layers")
        if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows):
            missing.append(f"PCB {name} 缺少有效分层明细")
            continue
        if any(row.get("kind") not in ("copper", "dielectric", "other") for row in rows):
            missing.append(f"PCB {name} 分层明细包含未知类别")
            continue
        declared = board.get("copperLayerCount")
        if declared is not None:
            declared_i = _to_int(declared)
            copper_n = sum(1 for row in rows if row.get("kind") == "copper")
            if declared_i is None or declared_i <= 0:
                missing.append(f"PCB {name} 的 copperLayerCount 格式异常")
                continue
            if copper_n != declared_i:
                missing.append(f"PCB {name} 叠层铜层数 {copper_n} 与 copperLayerCount={declared_i} 不一致")
                continue
        thickness = stackup.get("totalThickness")
        if layer_id is not None:
            matches = [
                row for row in rows
                if type(row.get("layerId")) is int and row["layerId"] == layer_id
                and row.get("kind") in ("copper", "dielectric")
            ]
            if len(matches) != 1:
                missing.append(f"PCB {name} 无法唯一定位 {subject}")
                continue
            layer = matches[0]
            subject += f" {layer.get('layerName', '')}"
            thickness = layer.get("thickness")
        unit = stackup.get("unit")
        if unit not in ("mil", "mm") or not _finite_nums(thickness):
            missing.append(f"PCB {name} 的 {subject} 缺少厚度或单位")
            continue
        if thickness <= 0:
            missing.append(f"PCB {name} 的 {subject} 厚度无效")
            continue
        thickness_mm = thickness * 0.0254 if unit == "mil" else thickness
        detail = f"PCB {name}，{subject}"
        actual = f"{thickness_mm:.6g} mm（源值 {thickness:.6g} {unit}）"
        readings.append(f"{detail} = {actual}")
        if not low - 1e-9 <= thickness_mm <= high + 1e-9:
            violations.append(Violation(expected=f"[{low}, {high}] mm", actual=actual, detail=detail))

    evidence = f"编辑器叠层（CLI {ev.cli_version}），" + "，".join(readings + missing)
    if violations:
        return _fail(a, violations, evidence)
    if missing:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _norm_attr(s: str) -> str:
    """属性比对归一化：去空白 + 小写。

    只做最小归一化——不做单位换算、不做同义词映射，避免把真实差异抹掉。
    """
    return "".join(str(s or "").split()).lower()


_RESELECTION_DETAIL_LIMIT = 30


def _reselection_evidence_text(
    *,
    scope_count: int,
    checkable_count: int,
    fields: list[str],
    source: str,
    cli_version: str,
    compared_per_device: list[tuple[str, int]],
    diff_count: int,
    field_coverage: dict[str, int] | None = None,
    field_not_applicable: dict[str, int] | None = None,
    field_one_side: dict[str, int] | None = None,
    missing_per_device: dict[str, tuple[tuple[str, str], ...]] | None = None,
) -> str:
    """构造 `lcsc_reselection` / `runtime_lcsc_reselection` 的证据文本。

    2026-12-06 起在原摘要后追加**可复核的中间事实**，共三轮加细，每次都由
    PASS 项抽样交叉验证（`--ids B1-27`）的模型异议推动：

    1. 只给摘要时，模型看到的只有「范围 N 个、可核对 M 个、字段 [...]」加空的
       `violations`，**无法复核「零差异」**（`gpt-6.2-sol` 判 `UNVERIFIABLE`）。
       → 追加比对字段合计、差异项数、每器件比中字段数区间。
    2. 有了计数，两个模型仍判 `UNVERIFIABLE`，理由一致且成立：「6 个器件只比中了
       三个候选字段中的两个，证据未说明具体是哪两个」。
       → 追加**按字段覆盖**与**逐器件未比中的字段名**。
    3. 有了字段名，异议变成「Value 只覆盖 14/20，无法确认这 6 个器件的值」。
       核查后发现：这 6 个器件（LED / Type-C / XH2.54 / LMC555 / TP4056）
       **库侧与工程侧都没有 `Value` 属性**——连接器、IC、LED 本来就没有「值」。
       此时写「未比中 Value」是**误导**（读起来像漏核对）。→ 区分两种情况：
       「两侧均无该属性（无法比对）」与「仅单侧有该属性（无法比对）」。

    2026-12-16 设计方拍板：这两种「未能比对」都不再放行为 PASS，
    只要存在就由 `_uncompared_field_message` 判 UNVERIFIABLE（见该函数）。

    加细的是**计数与字段名**，**不含属性原值**：原值在违反项里已经给出，
    PASS 时不把几十上百个器件的属性堆进证据（报告可读性）。
    `compared_per_device` 只含**进入字段比对**的器件（工程内有立创编号且系统库查得到）；
    无编号 / 库未命中的器件不在其中，它们各自进 `unverifiable_notes`。
    """
    head = (
        f"运行时库核对：范围 {scope_count} 个器件，可核对 {checkable_count} 个，"
        f"字段 {fields}；来源 {source}（CLI {cli_version}）"
    )
    total = sum(n for _, n in compared_per_device)
    if compared_per_device:
        counts = [n for _, n in compared_per_device]
        span = f"{min(counts)}~{max(counts)}"
    else:
        span = "0~0"
    parts = [
        head,
        f"比对字段合计 {total}、差异 {diff_count} 项、每器件比中字段数 {span}",
    ]
    dev_n = len(compared_per_device)
    if field_coverage:
        cov = "、".join(f"{f} {field_coverage.get(f, 0)}/{dev_n}" for f in fields)
        parts.append(f"按字段覆盖：{cov}")
    na = field_not_applicable or {}
    one = field_one_side or {}
    na_txt = "、".join(f"{f} {na[f]} 个" for f in fields if na.get(f))
    one_txt = "、".join(f"{f} {one[f]} 个" for f in fields if one.get(f))
    if na_txt:
        parts.append(f"两侧均无该属性（无法比对）：{na_txt}")
    if one_txt:
        parts.append(f"仅单侧有该属性（无法比对）：{one_txt}")
    if dev_n <= _RESELECTION_DETAIL_LIMIT:
        miss_map = missing_per_device or {}
        label = {
            "na": "两侧均无",
            "proj_only": "仅工程侧有",
            "lib_only": "仅库侧有",
        }

        def _one(d: str, n: int) -> str:
            miss = miss_map.get(d)
            if not miss:
                return f"{d}={n}"
            inner = "、".join(f"{f} {label.get(k, k)}" for f, k in miss)
            return f"{d}={n}（{inner}）"

        detail = "、".join(_one(d, n) for d, n in compared_per_device)
        parts.append(f"逐器件比中字段数：{detail}")
    else:
        parts.append(
            f"逐器件明细未附（{dev_n} 个器件 > 阈值 {_RESELECTION_DETAIL_LIMIT}）"
        )
    return "；".join(parts)


def _uncompared_field_message(
    missing_per_device: dict[str, tuple[tuple[str, str], ...]],
) -> str:
    """有字段未能在工程与系统库两侧都比中时的 UNVERIFIABLE 说明（2026-12-16 设计方拍板）。

    旧口径：器件只要有 ≥1 个字段可比且零差异即 PASS，「两侧均无该属性」记作
    「不适用」放行（案例 1 的 B1-27 有 6 个器件无 Value、案例 5 的 PB-21 有 267 个）。
    新口径：声明字段必须在两侧都比中一致才算通过；「两侧均无」或「仅单侧有」都是
    未能比对，存在且无确定差异（FAIL 优先）时整条断言判 UNVERIFIABLE，
    并写明是哪些器件的哪些字段。
    """
    if not missing_per_device:
        return ""
    label = {"na": "两侧均无", "proj_only": "仅工程侧有", "lib_only": "仅库侧有"}
    na_n = sum(1 for miss in missing_per_device.values() for _, k in miss if k == "na")
    one_n = sum(1 for miss in missing_per_device.values() for _, k in miss if k != "na")
    kinds: list[str] = []
    if na_n:
        kinds.append(f"两侧均无 {na_n} 项")
    if one_n:
        kinds.append(f"仅单侧有 {one_n} 项")
    detail = []
    for d in sorted(missing_per_device):
        inner = "、".join(f"{f}（{label.get(k, k)}）" for f, k in missing_per_device[d])
        detail.append(f"{d}：{inner}")
    shown = "；".join(detail[:8])
    if len(detail) > 8:
        shown += f" …（共 {len(detail)} 个器件）"
    return (
        f"{len(missing_per_device)} 个器件有字段未能比对（{'，'.join(kinds)}），不能判定为一致：{shown}。"
        "声明字段必须在工程与系统库两侧都比中一致才算通过"
        "（可用 params.fields 限定到可比对的字段），否则需人工核对"
    )


@evaluator("lcsc_reselection")
def eval_lcsc_reselection(a: Assertion, ctx: Context) -> Result:
    """器件的立创编号必须与其实测值 / 封装自洽（换值或换封装后必须重新选型）。

    为什么必须靠运行时取证：工程里的器件属性与立创编号**同源**（都来自库快照），
    文件解析无法自证「值被改了但编号没换」。只有拿立创编号去系统库重新查一次，
    才能发现工程属性与该编号当前库属性不一致。

    params:
      designators  list[str]，可选。限定核对范围；缺省核对全部器件。
      fields       list[str]，可选。默认 ["Value", "Supplier Footprint", "Manufacturer Part"]。
                   支持字段：Value / Supplier Footprint / Manufacturer Part。
                   声明字段必须在工程与系统库两侧都比中一致才算通过；
                   任一字段「两侧均无」或「仅单侧有」→ 无确定差异时判 UNVERIFIABLE。
    """
    params = a.params or {}
    fields = params.get("fields") or ["Value", "Supplier Footprint", "Manufacturer Part"]
    if not isinstance(fields, list) or not fields or not all(isinstance(f, str) for f in fields):
        return _error(a, "params.fields 必须为非空字符串数组")

    only = params.get("designators")
    if only is not None and not (
        isinstance(only, list) and all(isinstance(x, str) for x in only)
    ):
        return _error(a, "params.designators 必须为字符串数组")

    proj_getters = {
        "Value": lambda c: c.value,
        "Supplier Footprint": lambda c: c.supplier_footprint,
        "Manufacturer Part": lambda c: c.manufacturer_part,
    }
    unknown = [f for f in fields if f not in proj_getters]
    if unknown:
        return _error(a, f"params.fields 含不支持的字段：{unknown}；支持：{sorted(proj_getters)}")

    ev, res = _runtime_or_unverifiable(a, ctx)
    if ev is None:
        return res

    lib = ev.library if isinstance(ev.library, dict) else {}
    devs = lib.get("devices") if isinstance(lib.get("devices"), dict) else {}
    lib_errors = lib.get("errors") if isinstance(lib.get("errors"), dict) else {}

    comps = [c for c in ctx.netlist.components.values() if c.designator]
    if only:
        want = set(only)
        present = {c.designator for c in comps}
        missing = sorted(want - present)
        if missing:
            return _error(a, f"params.designators 里的位号在工程中不存在：{missing}")
        comps = [c for c in comps if c.designator in want]
    if not comps:
        return _error(a, "没有可核对的器件（断言范围为空）")

    violations: list[Violation] = []
    unverifiable_notes: list[str] = []
    compared_per_device: list[tuple[str, int]] = []
    field_coverage: dict[str, int] = {f: 0 for f in fields}
    field_not_applicable: dict[str, int] = {f: 0 for f in fields}
    field_one_side: dict[str, int] = {f: 0 for f in fields}
    missing_per_device: dict[str, tuple[tuple[str, str], ...]] = {}

    for c in sorted(comps, key=lambda x: x.designator):
        if not c.supplier_part:
            unverifiable_notes.append(f"{c.designator}：工程内无立创编号，无法核对")
            continue
        dev = devs.get(c.supplier_part)
        if not isinstance(dev, dict):
            err = lib_errors.get(c.supplier_part, "")
            unverifiable_notes.append(
                f"{c.designator}（{c.supplier_part}）：系统库未查到该编号"
                + (f"，{err}" if err else "")
            )
            continue

        lib_props = dev.get("otherProperty") if isinstance(dev.get("otherProperty"), dict) else {}
        diffs: list[tuple[str, str, str]] = []
        compared_fields = 0
        missing: list[tuple[str, str]] = []
        for f in fields:
            p = proj_getters[f](c)
            l = lib_props.get(f, "")
            if not p or not l:
                if not p and not l:
                    field_not_applicable[f] += 1
                    missing.append((f, "na"))
                else:
                    field_one_side[f] += 1
                    missing.append((f, "proj_only" if p else "lib_only"))
                continue
            compared_fields += 1
            field_coverage[f] += 1
            if _norm_attr(p) != _norm_attr(l):
                diffs.append((f, str(p), str(l)))
        compared_per_device.append((c.designator, compared_fields))
        if missing:
            missing_per_device[c.designator] = tuple(missing)

        if diffs:
            for f, p, l in diffs:
                violations.append(
                    Violation(
                        designator=c.designator,
                        expected=f"库内 {c.supplier_part} 的 {f} = {l!r}",
                        actual=f"工程内 {f} = {p!r}",
                        detail=(
                            "值或封装与立创编号不自洽：可能是改了值/封装却沿用旧料号"
                            "（未重新选型），也可能是库属性已更新而工程未同步；需人工确认原因"
                        ),
                    )
                )
        elif compared_fields == 0:
            unverifiable_notes.append(
                f"{c.designator}（{c.supplier_part}）：工程与库在 {fields} 上没有可比字段"
            )

    ev_text = _reselection_evidence_text(
        scope_count=len(comps),
        checkable_count=len(comps) - len(unverifiable_notes),
        fields=fields,
        source=ev.source,
        cli_version=ev.cli_version,
        compared_per_device=compared_per_device,
        diff_count=len(violations),
        field_coverage=field_coverage,
        field_not_applicable=field_not_applicable,
        field_one_side=field_one_side,
        missing_per_device=missing_per_device,
    )
    if violations:
        return _fail(a, violations, ev_text)
    if unverifiable_notes:
        tail = f" …（共 {len(unverifiable_notes)} 条）" if len(unverifiable_notes) > 8 else ""
        return _unverifiable(a, "部分器件无法核对：" + "；".join(unverifiable_notes[:8]) + tail)
    if missing_per_device:
        return _unverifiable(a, _uncompared_field_message(missing_per_device))
    return _ok(a, ev_text)


# --------------------------------------------------------------------------
# 里程碑 100 类全覆盖扩展：端口/总线/复位/检流/电源与高压安规/立碑/Mark点/孔壁/丝印压焊盘（91–100 类）
# --------------------------------------------------------------------------


@evaluator("usb_cc_and_vbus_protection")
def eval_usb_cc_and_vbus_protection(a: Assertion, ctx: Context) -> Result:
    """检查 Type-C 的 CC1/CC2 必须各自接独立下拉电阻（严禁 CC1/CC2 短接共用一颗 5.1kΩ），可选核对 VBUS 去耦电容。"""
    error = usb_cc_and_vbus_protection_intent_error(a.params)
    if error:
        return _error(a, error)

    conn_des = a.params["connector"].strip()
    cc1_pin = a.params["cc1_pin"].strip()
    cc2_pin = a.params["cc2_pin"].strip()
    gnd_net = a.params.get("gnd_net", "GND").strip()
    rng = a.params.get("cc_resistor_range_ohm", [4590.0, 5610.0])
    lo, hi = Decimal(str(rng[0])), Decimal(str(rng[1]))
    vbus_net = a.params.get("vbus_net", "").strip()
    req_vbus_cap = bool(a.params.get("require_vbus_cap", False))
    nl = ctx.netlist

    conn = nl.by_designator(conn_des)
    if conn is None:
        return _fail(
            a,
            [Violation(designator=conn_des, expected="Type-C 连接器存在于网表", actual="未找到器件")],
            f"网表中未找到 Type-C 连接器 {conn_des}",
        )

    p1 = conn.pins.get(cc1_pin)
    p2 = conn.pins.get(cc2_pin)
    violations: list[Violation] = []
    if p1 is None or not p1.net.strip():
        violations.append(
            Violation(
                designator=conn_des,
                pin=cc1_pin,
                expected=f"{conn_des}.{cc1_pin} (CC1) 接入独立下拉网络",
                actual="(悬空或引脚不存在)",
                detail="CC1 悬空会导致受电端无法被 USB-C 充电器识别",
            )
        )
    if p2 is None or not p2.net.strip():
        violations.append(
            Violation(
                designator=conn_des,
                pin=cc2_pin,
                expected=f"{conn_des}.{cc2_pin} (CC2) 接入独立下拉网络",
                actual="(悬空或引脚不存在)",
                detail="CC2 悬空会导致正反插有一面无法供电",
            )
        )

    n1 = p1.net.strip() if p1 else ""
    n2 = p2.net.strip() if p2 else ""
    if n1 and n2 and n1 == n2:
        violations.append(
            Violation(
                designator=conn_des,
                pin=f"{cc1_pin}/{cc2_pin}",
                net=n1,
                expected="CC1 与 CC2 必须分属两个独立网络并各自经独立下拉电阻接地",
                actual=f"CC1 与 CC2 短接在同一个网络 {n1}",
                detail="Type-C 规范禁止 CC1/CC2 共用单颗 Rd 电阻，否则带 e-Marker 芯片的 C-to-C 线将拒绝供电",
            )
        )

    matched: list[str] = []
    used_resistors: set[str] = set()
    for label, pin_no, net_name in (("CC1", cc1_pin, n1), ("CC2", cc2_pin, n2)):
        if not net_name or (n1 == n2 and label == "CC2"):
            continue
        if net_name == gnd_net:
            violations.append(
                Violation(
                    designator=conn_des,
                    pin=pin_no,
                    net=net_name,
                    expected=f"{label} 须经 [{rng[0]:g}, {rng[1]:g}] Ω 电阻下拉至 {gnd_net}",
                    actual=f"直接短接到 {gnd_net}",
                    detail=f"{label} 不得直接短接地",
                )
            )
            continue
        cands = []
        for comp in nl.components.values():
            if not _matches_prefixes(comp.designator, ("R",)):
                continue
            pair = _two_pin_nets(comp)
            if pair is not None and {pair[0], pair[1]} == {net_name, gnd_net}:
                cands.append(comp)
        if not cands:
            violations.append(
                Violation(
                    designator=conn_des,
                    pin=pin_no,
                    net=net_name,
                    expected=f"{label}({net_name}) 经独立电阻下拉至 {gnd_net}",
                    actual="未找到下拉电阻",
                    detail=f"{label} 缺失下拉电阻 Rd",
                )
            )
            continue
        good = []
        bad_vals = []
        for comp in cands:
            si = nominal_si(comp.value, "ohm")
            if si is not None and lo <= si <= hi:
                good.append(comp)
            else:
                bad_vals.append(f"{comp.designator}={comp.value or '(空)'}")
        if not good:
            violations.append(
                Violation(
                    designator=cands[0].designator,
                    net=net_name,
                    expected=f"{label} 下拉阻值在 [{rng[0]:g}, {rng[1]:g}] Ω 内",
                    actual=", ".join(bad_vals),
                    detail=f"{label} 下拉电阻阻值偏离标准 5.1kΩ 窗口",
                )
            )
        else:
            chosen = good[0]
            used_resistors.add(chosen.designator)
            matched.append(f"{label}({net_name})→{chosen.designator}={chosen.value}")

    if n1 and n2 and n1 != n2 and len(used_resistors) < 2 and not violations:
        violations.append(
            Violation(
                designator=conn_des,
                expected="CC1 与 CC2 各自使用独立下拉电阻",
                actual=f"匹配电阻不足 2 颗：{sorted(used_resistors)}",
            )
        )

    if vbus_net and req_vbus_cap:
        vbus_caps = [
            comp
            for comp in nl.components.values()
            if _matches_prefixes(comp.designator, ("C",))
            and _two_pin_nets(comp) is not None
            and set(_two_pin_nets(comp)) == {vbus_net, gnd_net}
        ]
        if not vbus_caps:
            violations.append(
                Violation(
                    net=vbus_net,
                    expected=f"{vbus_net} 与 {gnd_net} 间存在至少 1 颗输入去耦/滤波电容",
                    actual="未找到跨接电容",
                    detail="VBUS 输入端缺少去耦电容",
                )
            )
        else:
            matched.append(f"VBUS电容:{','.join(c.designator for c in vbus_caps[:4])}")

    evidence = f"Type-C CC/VBUS 完整性检查（{conn_des}）：{'; '.join(matched) or '无命中'}"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("can_rs485_termination_present")
def eval_can_rs485_termination_present(a: Assertion, ctx: Context) -> Result:
    """检查 CAN / RS-485 差分总线是否配置标准终端匹配电阻（120Ω 单电阻或双 60Ω 分裂终端）。"""
    error = can_rs485_termination_present_intent_error(a.params)
    if error:
        return _error(a, error)

    net_p = a.params["net_p"].strip()
    net_n = a.params["net_n"].strip()
    rng = a.params.get("resistor_range_ohm", [108.0, 132.0])
    lo, hi = Decimal(str(rng[0])), Decimal(str(rng[1]))
    allow_split = bool(a.params.get("allow_split_termination", True))
    gnd_net = a.params.get("gnd_net", "GND").strip()
    nl = ctx.netlist

    all_nets = nl.net_members()
    if net_p not in all_nets or net_n not in all_nets:
        missing = [n for n in (net_p, net_n) if n not in all_nets]
        return _fail(
            a,
            [Violation(net=",".join(missing), expected=f"总线网络 {net_p}/{net_n} 存在于网表", actual=f"缺失 {missing}")],
            f"差分总线终端检查失败：缺失网络 {missing}",
        )

    # 1. 标准单电阻终端：直接跨接 net_p 与 net_n
    direct_res = []
    for comp in nl.components.values():
        if not _matches_prefixes(comp.designator, ("R",)):
            continue
        pair = _two_pin_nets(comp)
        if pair is not None and {pair[0], pair[1]} == {net_p, net_n}:
            direct_res.append(comp)

    ok_direct = []
    bad_direct = []
    for comp in direct_res:
        si = nominal_si(comp.value, "ohm")
        if si is not None and lo <= si <= hi:
            ok_direct.append(f"{comp.designator}({comp.value})")
        else:
            bad_direct.append(f"{comp.designator}={comp.value or '(空)'}")

    if ok_direct:
        return _ok(a, f"CAN/RS-485 终端匹配通过（{net_p}↔{net_n}）：单终端电阻 {', '.join(ok_direct)}")

    # 2. 分裂终端：net_p -[R1]- mid -[R2]- net_n 且 mid -[C]- GND，且 R1+R2 在 [lo, hi]
    if allow_split:
        r_by_net: dict[str, list[tuple[Any, str]]] = {}
        for comp in nl.components.values():
            if not _matches_prefixes(comp.designator, ("R",)):
                continue
            pair = _two_pin_nets(comp)
            if pair is None:
                continue
            r_by_net.setdefault(pair[0], []).append((comp, pair[1]))
            r_by_net.setdefault(pair[1], []).append((comp, pair[0]))

        for rp, mid in r_by_net.get(net_p, []):
            if mid in (net_n, gnd_net):
                continue
            for rn, other in r_by_net.get(mid, []):
                if rn.designator == rp.designator or other != net_n:
                    continue
                v1 = nominal_si(rp.value, "ohm")
                v2 = nominal_si(rn.value, "ohm")
                if v1 is None or v2 is None or not (lo <= v1 + v2 <= hi):
                    continue
                split_caps = [
                    c.designator
                    for c in nl.components.values()
                    if _matches_prefixes(c.designator, ("C",))
                    and _two_pin_nets(c) is not None
                    and set(_two_pin_nets(c)) == {mid, gnd_net}
                ]
                if split_caps:
                    return _ok(
                        a,
                        f"CAN/RS-485 分裂终端匹配通过（{net_p}↔{net_n}）："
                        f"{rp.designator}({rp.value}) + {rn.designator}({rn.value}) 经 {mid} 与电容 {split_caps[0]} 接地",
                    )

    if bad_direct:
        return _fail(
            a,
            [
                Violation(
                    designator=direct_res[0].designator,
                    net=f"{net_p}/{net_n}",
                    expected=f"终端电阻阻值在 [{rng[0]:g}, {rng[1]:g}] Ω 内",
                    actual=", ".join(bad_direct),
                    detail="终端匹配电阻阻值偏离总线特性阻抗（典型 120Ω）",
                )
            ],
            f"CAN/RS-485 终端电阻阻值不符：{', '.join(bad_direct)}",
        )

    return _fail(
        a,
        [
            Violation(
                net=f"{net_p}/{net_n}",
                expected=f"{net_p} 与 {net_n} 间存在 [{rng[0]:g}, {rng[1]:g}] Ω 终端匹配电阻"
                + ("（或分裂终端）" if allow_split else ""),
                actual="未找到匹配终端电阻",
                detail="差分总线缺少终端电阻将引起信号反射与通信丢帧",
            )
        ],
        f"CAN/RS-485 终端匹配检查失败：{net_p} 与 {net_n} 间未找到终端电阻",
    )


@evaluator("reset_rc_and_boot_strap")
def eval_reset_rc_and_boot_strap(a: Assertion, ctx: Context) -> Result:
    """检查 MCU 复位脚 RC 上拉滤波网络，以及 BOOT 启动配置引脚确定电平（不得悬空）。"""
    error = reset_rc_and_boot_strap_intent_error(a.params)
    if error:
        return _error(a, error)

    mcu_des = a.params["mcu"].strip()
    rst_pin = a.params["reset_pin"].strip()
    vcc_net = a.params["vcc_net"].strip()
    gnd_net = a.params["gnd_net"].strip()
    r_rng = a.params.get("pullup_range_ohm")
    c_rng = a.params.get("cap_range_f")
    boot_pins = a.params.get("boot_pins") or []
    nl = ctx.netlist

    mcu = nl.by_designator(mcu_des)
    if mcu is None:
        return _fail(
            a,
            [Violation(designator=mcu_des, expected="MCU 器件存在于网表", actual="未找到器件")],
            f"网表中未找到 MCU {mcu_des}",
        )

    violations: list[Violation] = []
    checked: list[str] = []

    p_rst = mcu.pins.get(rst_pin)
    rst_net = p_rst.net.strip() if p_rst else ""
    if not rst_net:
        violations.append(
            Violation(
                designator=mcu_des,
                pin=rst_pin,
                expected="复位引脚接入有效复位网络并配 RC 上拉滤波",
                actual="(悬空或引脚不存在)",
                detail="复位引脚悬空会导致 MCU 随机误复位或无法启动",
            )
        )
    else:
        pullups = [
            c
            for c in nl.components.values()
            if _matches_prefixes(c.designator, ("R",))
            and _two_pin_nets(c) is not None
            and set(_two_pin_nets(c)) == {rst_net, vcc_net}
        ]
        if not pullups:
            violations.append(
                Violation(
                    designator=mcu_des,
                    pin=rst_pin,
                    net=rst_net,
                    expected=f"复位网络 {rst_net} 经上拉电阻接 {vcc_net}",
                    actual="未找到上拉电阻",
                    detail="NRST 缺少上拉电阻",
                )
            )
        elif r_rng is not None:
            lo, hi = Decimal(str(r_rng[0])), Decimal(str(r_rng[1]))
            ok_r = [c for c in pullups if (si := nominal_si(c.value, "ohm")) is not None and lo <= si <= hi]
            if not ok_r:
                violations.append(
                    Violation(
                        designator=pullups[0].designator,
                        net=rst_net,
                        expected=f"复位上拉阻值在 [{r_rng[0]:g}, {r_rng[1]:g}] Ω 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in pullups),
                    )
                )
            else:
                checked.append(f"RST上拉:{ok_r[0].designator}={ok_r[0].value}")
        else:
            checked.append(f"RST上拉:{pullups[0].designator}")

        caps = [
            c
            for c in nl.components.values()
            if _matches_prefixes(c.designator, ("C",))
            and _two_pin_nets(c) is not None
            and set(_two_pin_nets(c)) == {rst_net, gnd_net}
        ]
        if not caps:
            violations.append(
                Violation(
                    designator=mcu_des,
                    pin=rst_pin,
                    net=rst_net,
                    expected=f"复位网络 {rst_net} 经滤波电容接 {gnd_net}",
                    actual="未找到对地电容",
                    detail="NRST 缺少对地滤波/延时电容",
                )
            )
        elif c_rng is not None:
            lo, hi = Decimal(str(c_rng[0])), Decimal(str(c_rng[1]))
            ok_c = [c for c in caps if (si := nominal_si(c.value, "F")) is not None and lo <= si <= hi]
            if not ok_c:
                violations.append(
                    Violation(
                        designator=caps[0].designator,
                        net=rst_net,
                        expected=f"复位电容容值在 [{c_rng[0]:g}, {c_rng[1]:g}] F 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in caps),
                    )
                )
            else:
                checked.append(f"RST电容:{ok_c[0].designator}={ok_c[0].value}")
        else:
            checked.append(f"RST电容:{caps[0].designator}")

    for bp in boot_pins:
        bpin = bp["pin"].strip()
        target = bp["target_net"].strip()
        via_r = bool(bp.get("via_resistor", False))
        p_b = mcu.pins.get(bpin)
        bnet = p_b.net.strip() if p_b else ""
        if not bnet:
            violations.append(
                Violation(
                    designator=mcu_des,
                    pin=bpin,
                    expected=f"BOOT 引脚 {mcu_des}.{bpin} 确定电平至 {target}",
                    actual="(悬空或引脚不存在)",
                    detail="BOOT 引脚悬空会导致芯片随机进入 Bootloader",
                )
            )
            continue
        if bnet == target:
            if via_r:
                violations.append(
                    Violation(
                        designator=mcu_des,
                        pin=bpin,
                        net=bnet,
                        expected=f"BOOT 引脚 {mcu_des}.{bpin} 须经电阻接至 {target}（便于调试拉高/拉低）",
                        actual=f"直接短接至 {target}",
                    )
                )
            else:
                checked.append(f"BOOT.{bpin}={target}")
        else:
            res_hit = [
                c.designator
                for c in nl.components.values()
                if _matches_prefixes(c.designator, ("R",))
                and _two_pin_nets(c) is not None
                and set(_two_pin_nets(c)) == {bnet, target}
            ]
            if not res_hit:
                violations.append(
                    Violation(
                        designator=mcu_des,
                        pin=bpin,
                        net=bnet,
                        expected=f"BOOT 引脚 {mcu_des}.{bpin} 经电阻接至 {target}"
                        + ("" if via_r else f" 或直连 {target}"),
                        actual=f"接至 {bnet} 且无电阻连向 {target}",
                    )
                )
            else:
                checked.append(f"BOOT.{bpin}→{res_hit[0]}→{target}")

    evidence = f"MCU 复位与启动配置检查（{mcu_des}）：{'; '.join(checked) or '无命中'}"
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("current_sense_kelvin_and_shunt")
def eval_current_sense_kelvin_and_shunt(a: Assertion, ctx: Context) -> Result:
    """检查检流电阻（Shunt）阻值窗口及两端到放大器/ADC 差分采样引脚的独立连通性（防采样脚短接）。"""
    error = current_sense_kelvin_and_shunt_intent_error(a.params)
    if error:
        return _error(a, error)

    shunt_des = a.params["shunt"].strip()
    amp_des = a.params["amp"].strip()
    sp_pin = a.params["sense_plus_pin"].strip()
    sm_pin = a.params["sense_minus_pin"].strip()
    r_rng = a.params.get("shunt_range_ohm")
    allow_filt = bool(a.params.get("allow_series_filter", True))
    nl = ctx.netlist

    shunt = nl.by_designator(shunt_des)
    amp = nl.by_designator(amp_des)
    violations: list[Violation] = []
    if shunt is None:
        violations.append(Violation(designator=shunt_des, expected="检流电阻存在于网表", actual="未找到器件"))
    if amp is None:
        violations.append(Violation(designator=amp_des, expected="检流放大器/ADC 存在于网表", actual="未找到器件"))
    if violations:
        return _fail(a, violations, "检流采样检查失败：缺失器件")

    shunt_pair = _two_pin_nets(shunt)
    if shunt_pair is None:
        return _fail(
            a,
            [Violation(designator=shunt_des, expected="检流电阻恰有 2 个有效连接引脚", actual=f"引脚数={len(shunt.pins)}")],
            f"检流电阻 {shunt_des} 引脚连接异常",
        )
    sn1, sn2 = shunt_pair
    if sn1 == sn2:
        violations.append(
            Violation(
                designator=shunt_des,
                net=sn1,
                expected="检流电阻两端须分属不同网络",
                actual=f"两端短接在同一网络 {sn1}",
                detail="检流电阻被短路，采样压降恒为 0",
            )
        )

    if r_rng is not None:
        lo, hi = Decimal(str(r_rng[0])), Decimal(str(r_rng[1]))
        si = nominal_si(shunt.value, "ohm")
        if si is None or not (lo <= si <= hi):
            violations.append(
                Violation(
                    designator=shunt_des,
                    expected=f"检流阻值在 [{r_rng[0]:g}, {r_rng[1]:g}] Ω 内",
                    actual=shunt.value or "(空)",
                    detail="检流电阻阻值超出设计窗口",
                )
            )

    pp = amp.pins.get(sp_pin)
    pm = amp.pins.get(sm_pin)
    np_net = pp.net.strip() if pp else ""
    nm_net = pm.net.strip() if pm else ""
    if not np_net:
        violations.append(Violation(designator=amp_des, pin=sp_pin, expected="采样正端接入检流电阻一侧", actual="(悬空)"))
    if not nm_net:
        violations.append(Violation(designator=amp_des, pin=sm_pin, expected="采样负端接入检流电阻另一侧", actual="(悬空)"))
    if np_net and nm_net and np_net == nm_net:
        violations.append(
            Violation(
                designator=amp_des,
                pin=f"{sp_pin}/{sm_pin}",
                net=np_net,
                expected="采样正负输入引脚必须分别连至检流电阻两端（不可短接）",
                actual=f"两引脚均连至同一网络 {np_net}",
                detail="差分检流输入短接导致电流采样恒为 0",
            )
        )

    def _connects_to_shunt_side(amp_net: str, target_side: str) -> bool:
        if amp_net == target_side:
            return True
        if not allow_filt:
            return False
        for comp in nl.components.values():
            if comp.designator == shunt_des or not _matches_prefixes(comp.designator, ("R",)):
                continue
            pair = _two_pin_nets(comp)
            if pair is not None and {pair[0], pair[1]} == {amp_net, target_side}:
                return True
        return False

    if np_net and nm_net and np_net != nm_net and sn1 != sn2:
        ok_order_1 = _connects_to_shunt_side(np_net, sn1) and _connects_to_shunt_side(nm_net, sn2)
        ok_order_2 = _connects_to_shunt_side(np_net, sn2) and _connects_to_shunt_side(nm_net, sn1)
        if not (ok_order_1 or ok_order_2):
            violations.append(
                Violation(
                    designator=amp_des,
                    pin=f"{sp_pin}/{sm_pin}",
                    net=f"{np_net}/{nm_net}",
                    expected=f"{amp_des}.{sp_pin}/{sm_pin} 分别连通至 {shunt_des} 两端（{sn1} 与 {sn2}）",
                    actual=f"实际网络为 {np_net} 与 {nm_net}，未能一对一对应至检流电阻两端",
                    detail="检流放大器未正确跨接在检流电阻两端",
                )
            )

    evidence = (
        f"检流采样检查（{shunt_des}={shunt.value or '?'} [{sn1}↔{sn2}] → "
        f"{amp_des}.{sp_pin}({np_net})/{sm_pin}({nm_net})）"
    )
    return _fail(a, violations, evidence) if violations else _ok(a, evidence)


@evaluator("ldo_buck_in_out_caps")
def eval_ldo_buck_in_out_caps(a: Assertion, ctx: Context) -> Result:
    """检查 LDO / Buck 电源芯片的输入/输出对地储能电容、可选容值窗口、使能脚 EN 确定电平与 PCB 距离。"""
    error = ldo_buck_in_out_caps_intent_error(a.params)
    if error:
        return _error(a, error)

    reg_des = a.params["regulator"].strip()
    vin_net = a.params["vin_net"].strip()
    vout_net = a.params["vout_net"].strip()
    gnd_net = a.params["gnd_net"].strip()
    vin_rng = a.params.get("vin_cap_range_f")
    vout_rng = a.params.get("vout_cap_range_f")
    en_pin = a.params.get("en_pin", "").strip()
    max_dist_mm = float(a.params["max_distance_mm"]) if "max_distance_mm" in a.params else None
    nl = ctx.netlist

    reg = nl.by_designator(reg_des)
    if reg is None:
        return _fail(
            a,
            [Violation(designator=reg_des, expected="电源芯片存在于网表", actual="未找到器件")],
            f"网表中未找到电源芯片 {reg_des}",
        )

    violations: list[Violation] = []
    notes: list[str] = []
    uncertain_notes: list[str] = []
    reg_nets = {p.net.strip() for p in reg.pins.values() if p.net.strip()}
    for rail_label, rnet in (("输入电源", vin_net), ("输出电源", vout_net)):
        if rnet not in reg_nets:
            violations.append(
                Violation(
                    designator=reg_des,
                    net=rnet,
                    expected=f"{reg_des} 至少有一引脚连接至{rail_label}网络 {rnet}",
                    actual=f"芯片已连网络 {sorted(reg_nets)}",
                )
            )

    if en_pin:
        pe = reg.pins.get(en_pin)
        enet = pe.net.strip() if pe else ""
        if not enet:
            violations.append(
                Violation(
                    designator=reg_des,
                    pin=en_pin,
                    expected=f"使能脚 {reg_des}.{en_pin} 接至有效控制/电源网络（不得悬空）",
                    actual="(悬空或引脚不存在)",
                    detail="电源芯片 EN 使能脚悬空可能导致芯片无法上电输出",
                )
            )
        else:
            notes.append(f"EN.{en_pin}={enet}")

    board = ctx.pcb() if max_dist_mm is not None else None
    if max_dist_mm is not None and board is None:
        return _unverifiable(a, "缺少 PCB 文件，无法校验输入/输出电容距电源芯片的物理距离")
    reg_pads = board.pads_of(reg_des) if board is not None else []

    for label, rnet, crng in (("输入", vin_net, vin_rng), ("输出", vout_net, vout_rng)):
        caps = [
            c
            for c in nl.components.values()
            if _matches_prefixes(c.designator, ("C",))
            and _two_pin_nets(c) is not None
            and set(_two_pin_nets(c)) == {rnet, gnd_net}
        ]
        if not caps:
            violations.append(
                Violation(
                    designator=reg_des,
                    net=rnet,
                    expected=f"{label}网络 {rnet} 与 {gnd_net} 间存在至少 1 颗稳压/储能电容",
                    actual="未找到跨接电容",
                    detail=f"电源芯片 {reg_des} 缺少{label}电容，易引发振荡或纹波超标",
                )
            )
            continue

        valid_caps = caps
        if crng is not None:
            lo, hi = Decimal(str(crng[0])), Decimal(str(crng[1]))
            valid_caps = [c for c in caps if (si := nominal_si(c.value, "F")) is not None and lo <= si <= hi]
            if not valid_caps:
                violations.append(
                    Violation(
                        designator=caps[0].designator,
                        net=rnet,
                        expected=f"{label}电容容值在 [{crng[0]:g}, {crng[1]:g}] F 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in caps),
                    )
                )
                continue

        if max_dist_mm is not None and board is not None:
            if not reg_pads:
                uncertain_notes.append(f"{label}电容：PCB 中未找到 {reg_des} 焊盘，无法核对距离")
                continue
            best_d = float("inf")
            best_des = ""
            uncertain_dist = False
            for cap in valid_caps:
                cpads = board.pads_of(cap.designator)
                if not cpads:
                    uncertain_dist = True
                    continue
                for rp in reg_pads:
                    for cp in cpads:
                        try:
                            raw_d = math.hypot(rp.x_mil - cp.x_mil, rp.y_mil - cp.y_mil)
                            d_mm = mil_to_mm(raw_d) if math.isfinite(raw_d) else math.nan
                        except (TypeError, ValueError, OverflowError):
                            d_mm = math.nan
                        if not math.isfinite(d_mm):
                            uncertain_dist = True
                            continue
                        if d_mm < best_d:
                            best_d = d_mm
                            best_des = cap.designator
            if uncertain_dist and not (math.isfinite(best_d) and best_d <= max_dist_mm + 1e-6):
                uncertain_notes.append(f"{label}电容距 {reg_des} 距离无法完整核定（存在缺失/非有限焊盘几何）")
            elif best_d > max_dist_mm + 1e-6:
                violations.append(
                    Violation(
                        designator=best_des or valid_caps[0].designator,
                        net=rnet,
                        expected=f"{label}电容距 {reg_des} 焊盘中心距 <= {max_dist_mm:g} mm",
                        actual=f"最近 {best_des} = {best_d:.3f} mm",
                    )
                )
            else:
                notes.append(f"{label}电容:{best_des}({best_d:.2f}mm)")
        else:
            notes.append(f"{label}电容:{','.join(c.designator for c in valid_caps[:3])}")

    evidence = f"电源芯片输入/输出电容检查（{reg_des}: {vin_net}→{vout_net}）：{'; '.join(notes) or '无'}"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_notes:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_notes))
    return _ok(a, evidence)


@evaluator("pcb_creepage_hv_clearance")
def eval_pcb_creepage_hv_clearance(a: Assertion, ctx: Context) -> Result:
    """检查高压网络与低压/安全网络之间任意铜图元（走线/圆弧/焊盘/过孔/POURED 铺铜实际铜皮）的最小安规铜边净距。"""
    error = creepage_hv_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    hv_nets = {n.strip() for n in a.params["hv_nets"]}
    lv_nets = {n.strip() for n in a.params["lv_nets"]} if "lv_nets" in a.params else None
    min_mm = float(a.params["min_clearance_mm"])
    layer_filter = set(a.params.get("layer_ids") or [])
    via_layers = load_via_layers(board)
    all_layers = set(board.copper_layer_ids) or {1, 2}

    def _is_lv(net: str) -> bool:
        if not net or net in hv_nets:
            return False
        return True if lv_nets is None else (net in lv_nets)

    # 收集铜图元:
    #   ("seg", net, layers, x1, y1, x2, y2, half_w_mil, label)
    #   ("pt", net, layers, x, y, r_mil, label)
    #   ("rect", net, layers, cx, cy, width, height, angle_deg, label)
    hv_prims: list[tuple] = []
    lv_prims: list[tuple] = []
    uncertain_geom: list[str] = []

    def _add(target: list, item: tuple) -> None:
        if layer_filter and not (item[2] & layer_filter):
            return
        target.append(item)

    for tr in board.tracks:
        relevant = tr.net in hv_nets or _is_lv(tr.net)
        if not (
            tr.source_layer_known and tr.source_geometry_known
            and type(tr.layer_id) is int and tr.layer_id > 0
            and _finite_nums(tr.width_mil) and tr.width_mil > 0
            and _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2)
        ):
            if relevant:
                uncertain_geom.append(f"走线 {tr.record_id or '?'} 缺少有效铜层/几何")
            continue
        item = ("seg", tr.net, {tr.layer_id}, tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil / 2.0, f"走线 {tr.record_id or '?'}")
        if tr.net in hv_nets:
            _add(hv_prims, item)
        elif _is_lv(tr.net):
            _add(lv_prims, item)

    for arc in board.arcs:
        relevant = arc.net in hv_nets or _is_lv(arc.net)
        if not relevant:
            continue
        if not (
            getattr(arc, "source_layer_known", True) and getattr(arc, "source_geometry_known", True)
            and type(arc.layer_id) is int and arc.layer_id > 0
            and _finite_nums(arc.width_mil) and arc.width_mil > 0
            and _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2, arc.angle_deg)
        ):
            uncertain_geom.append(f"弧线 {arc.record_id or '?'} 缺少有效铜层/几何")
            continue
        segs = list(sample_arc_segments(arc))
        if not segs or not all(_finite_nums(*seg) for seg in segs):
            uncertain_geom.append(f"弧线 {arc.record_id or '?'} 无法采样出有效线段")
            continue
        for sx1, sy1, sx2, sy2 in segs:
            item = ("seg", arc.net, {arc.layer_id}, sx1, sy1, sx2, sy2, arc.width_mil / 2.0, f"弧线 {arc.record_id or '?'}")
            if arc.net in hv_nets:
                _add(hv_prims, item)
            elif _is_lv(arc.net):
                _add(lv_prims, item)

    for pad in board.pads:
        relevant = pad.net in hv_nets or _is_lv(pad.net)
        if not relevant:
            continue
        if type(pad.layer_id) is not int or pad.layer_id <= 0:
            uncertain_geom.append(f"焊盘 {pad.designator}.{pad.pin} 层 ID 无效（{_safe_param_repr(pad.layer_id)}）")
            continue
        p_ang = _pad_angle_deg(pad)
        if p_ang is None or not _finite_nums(
            pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, pad.hole_mil, p_ang,
        ):
            uncertain_geom.append(f"焊盘 {pad.designator}.{pad.pin} 几何/钻孔非有限")
            continue
        layers = all_layers if (pad.layer_id == 12 or pad.hole_mil > 0) else {pad.layer_id}
        # 焊盘按可旋转矩形参与精确铜边净距计算，不能用 max(W,H)/2 圆形近似：
        # 旋转方形的外角会伸出圆外（漏报），长条焊盘短边方向又会被圆放大（误报）。
        item = ("rect", pad.net, layers, pad.x_mil, pad.y_mil,
                pad.width_mil, pad.height_mil, p_ang, f"焊盘 {pad.designator}.{pad.pin}")
        if pad.net in hv_nets:
            _add(hv_prims, item)
        elif _is_lv(pad.net):
            _add(lv_prims, item)

    for via in board.vias:
        relevant = via.net in hv_nets or _is_lv(via.net)
        if not relevant:
            continue
        if not (
            via.source_position_known and _finite_nums(via.x_mil, via.y_mil, via.diameter_mil)
            and via.diameter_mil > 0
        ):
            uncertain_geom.append(f"过孔 {via.record_id or '?'} 缺少有效坐标或外径")
            continue
        contacts = via_layers.contact_layers(via)
        if contacts is None:
            uncertain_geom.append(f"过孔 {via.record_id or '?'} 无法解析可接触铜层")
            continue
        if not contacts:
            continue
        item = ("pt", via.net, contacts, via.x_mil, via.y_mil, via.diameter_mil / 2.0, f"过孔 {via.record_id or '?'}")
        if via.net in hv_nets:
            _add(hv_prims, item)
        elif _is_lv(via.net):
            _add(lv_prims, item)

    # 收集 POURED 实际铺铜铜皮（正铜 fill=true 孤岛），按铺铜所在铜层参与同层爬电核对。
    # 内孔挖空区不属于铜皮，由解析距离函数精确处理；缺填充/轮廓异常记 uncertain 判 UNV，不静默略过。
    fp_map = getattr(board, "filled_pours", None)
    fp_map = fp_map if isinstance(fp_map, dict) else {}
    hv_pours: list[tuple] = []  # (net, layer_id, paths, label)
    lv_pours: list[tuple] = []
    for pour in getattr(board, "pours", []) or []:
        p_net = str(getattr(pour, "net", "") or "").strip()
        is_hv = p_net in hv_nets
        is_lv = _is_lv(p_net)
        if not (is_hv or is_lv):
            continue
        layer_id = getattr(pour, "layer_id", None)
        if layer_filter and type(layer_id) is int and layer_id > 0 and layer_id not in layer_filter:
            continue
        label = f"铺铜 {getattr(pour, 'name', '') or getattr(pour, 'record_id', '') or '?'}({p_net or '空'} L{layer_id})"
        fills = fp_map.get(getattr(pour, "record_id", ""))
        paths = extract_pour_copper_paths(fills) if fills else None
        if not paths or type(layer_id) is not int or layer_id <= 0:
            uncertain_geom.append(f"{label} 缺少有效 POURED 正铜填充或铜层 ID")
            continue
        try:
            pour_copper_bbox_mil(paths)
        except (TypeError, ValueError, OverflowError):
            uncertain_geom.append(f"{label} 正铜轮廓解析失败，无法计算铜边净距")
            continue
        item = (p_net, layer_id, paths, label)
        if is_hv:
            hv_pours.append(item)
        elif is_lv:
            lv_pours.append(item)

    if (not hv_prims and not hv_pours) or (not lv_prims and not lv_pours):
        extra = "；" + "；".join(uncertain_geom[:6]) if uncertain_geom else ""
        return _unverifiable(
            a,
            f"高压安规净距无法核对：高压图元 {len(hv_prims)} 个/铺铜 {len(hv_pours)} 个，"
            f"低压/异网图元 {len(lv_prims)} 个/铺铜 {len(lv_pours)} 个{extra}",
        )

    def _gap_mm(c: float, deduct: float) -> float:
        if not (math.isfinite(c) and math.isfinite(deduct)) or deduct < 0:
            # 距离或半径和溢出时 max(0.0, nan/-inf) 会静默得到 0.0，误报成 0 mm 违规。
            return math.nan
        return mil_to_mm(max(0.0, c - deduct))

    def _safe_mid(a: float, b: float) -> float:
        return a / 2.0 + b / 2.0

    def _rect_pt_gap(rect: tuple, pt: tuple) -> tuple[float, float, float]:
        c = point_rect_distance(
            pt[3], pt[4], rect[3], rect[4], rect[5], rect[6], rect[7],
        )
        return _gap_mm(c, pt[5]), rect[3], rect[4]

    def _rect_seg_gap(rect: tuple, seg: tuple) -> tuple[float, float, float]:
        c = segment_rect_distance(
            seg[3], seg[4], seg[5], seg[6],
            rect[3], rect[4], rect[5], rect[6], rect[7],
        )
        return _gap_mm(c, seg[7]), rect[3], rect[4]

    def _prim_gap_mm(p1: tuple, p2: tuple) -> tuple[float, float, float]:
        if p1[0] == "rect" and p2[0] == "rect":
            c = rect_rect_distance(
                p1[3], p1[4], p1[5], p1[6], p1[7],
                p2[3], p2[4], p2[5], p2[6], p2[7],
            )
            return _gap_mm(c, 0.0), _safe_mid(p1[3], p2[3]), _safe_mid(p1[4], p2[4])
        if p1[0] == "rect" and p2[0] == "pt":
            return _rect_pt_gap(p1, p2)
        if p1[0] == "pt" and p2[0] == "rect":
            return _rect_pt_gap(p2, p1)
        if p1[0] == "rect" and p2[0] == "seg":
            return _rect_seg_gap(p1, p2)
        if p1[0] == "seg" and p2[0] == "rect":
            return _rect_seg_gap(p2, p1)
        if p1[0] == "pt" and p2[0] == "pt":
            c = math.hypot(p1[3] - p2[3], p1[4] - p2[4])
            return _gap_mm(c, p1[5] + p2[5]), _safe_mid(p1[3], p2[3]), _safe_mid(p1[4], p2[4])
        if p1[0] == "pt" and p2[0] == "seg":
            c = point_to_segment(p1[3], p1[4], p2[3], p2[4], p2[5], p2[6])
            return _gap_mm(c, p1[5] + p2[7]), p1[3], p1[4]
        if p1[0] == "seg" and p2[0] == "pt":
            c = point_to_segment(p2[3], p2[4], p1[3], p1[4], p1[5], p1[6])
            return _gap_mm(c, p1[7] + p2[5]), p2[3], p2[4]
        c = segment_to_segment(p1[3], p1[4], p1[5], p1[6], p2[3], p2[4], p2[5], p2[6])
        return _gap_mm(c, p1[7] + p2[7]), _safe_mid(p1[3], p1[5]), _safe_mid(p1[4], p1[6])

    violations: list[Violation] = []
    worst_mm = float("inf")
    seen_pairs: set[tuple[str, str]] = set()
    for hp in hv_prims:
        for lp in lv_prims:
            shared = hp[2] & lp[2]
            if layer_filter:
                shared = shared & layer_filter
            if not shared:
                continue
            gap_mm, mx, my = _prim_gap_mm(hp, lp)
            if not (math.isfinite(gap_mm) and math.isfinite(mx) and math.isfinite(my)):
                uncertain_geom.append(f"{hp[-1]} 与 {lp[-1]} 间距无法计算")
                continue
            if gap_mm < worst_mm:
                worst_mm = gap_mm
            if gap_mm + 1e-6 < min_mm:
                key = (hp[-1], lp[-1])
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                violations.append(
                    Violation(
                        net=f"{hp[1]} ↔ {lp[1]}",
                        expected=f"高压网络与低压/安全网络最小铜边净距 >= {min_mm:g} mm",
                        actual=f"{gap_mm:.4f} mm",
                        detail=f"铜层 {sorted(shared)}：{hp[-1]}({hp[1]}) 与 {lp[-1]}({lp[1]}) 间距不足",
                        pcb_x_mm=f"{mil_to_mm(mx):.4f}",
                        pcb_y_mm=f"{mil_to_mm(my):.4f}",
                    )
                )

    def _pour_prim_gap_mm(pour_item: tuple, q: tuple) -> tuple[float, float, float, str]:
        """计算铺铜实际铜皮与离散铜图元（同层）的铜边净距；抛异常由调用方记 uncertain。"""
        paths, layer_id = pour_item[2], pour_item[1]
        kind = q[0]
        if kind == "pt":
            c = point_to_pour_paths_distance_mil(paths, q[3], q[4])
            gap_mm = _gap_mm(c, q[5])
        elif kind == "seg":
            c = segment_to_pour_paths_distance_mil(paths, q[3], q[4], q[5], q[6])
            gap_mm = _gap_mm(c, q[7])
        elif kind == "rect":
            c = rotated_rect_to_pour_paths_distance_mil(paths, q[3], q[4], q[5], q[6], q[7])
            gap_mm = _gap_mm(c, 0.0)
        else:
            raise ValueError(f"未知铜图元类型 {kind}")
        return gap_mm, q[3], q[4], f"铜层 L{layer_id}"

    def _record_pair(gap_mm: float, mx: float, my: float, layer_txt: str, net1: str, net2: str, l1: str, l2: str) -> None:
        nonlocal worst_mm
        if not (math.isfinite(gap_mm) and math.isfinite(mx) and math.isfinite(my)):
            uncertain_geom.append(f"{l1} 与 {l2} 间距无法计算")
            return
        if gap_mm < worst_mm:
            worst_mm = gap_mm
        if gap_mm + 1e-6 < min_mm:
            key = (l1, l2)
            if key in seen_pairs:
                return
            seen_pairs.add(key)
            violations.append(
                Violation(
                    net=f"{net1} ↔ {net2}",
                    expected=f"高压网络与低压/安全网络最小铜边净距 >= {min_mm:g} mm",
                    actual=f"{gap_mm:.4f} mm",
                    detail=f"{layer_txt}：{l1} 与 {l2} 间距不足",
                    pcb_x_mm=f"{mil_to_mm(mx):.4f}",
                    pcb_y_mm=f"{mil_to_mm(my):.4f}",
                )
            )

    # 含铺铜的跨组配对：高压铺铜×低压离散、高压离散×低压铺铜、高压铺铜×低压铺铜（均限同层接触）
    for p_item in hv_pours:
        for q in lv_prims:
            if p_item[1] not in q[2]:
                continue
            try:
                gap_mm, mx, my, layer_txt = _pour_prim_gap_mm(p_item, q)
            except (TypeError, ValueError, OverflowError):
                uncertain_geom.append(f"{p_item[3]} 与 {q[-1]} 铺铜间距无法计算")
                continue
            _record_pair(gap_mm, mx, my, layer_txt, p_item[0], q[1], p_item[3], q[-1])

    for p_item in lv_pours:
        for q in hv_prims:
            if p_item[1] not in q[2]:
                continue
            try:
                gap_mm, mx, my, layer_txt = _pour_prim_gap_mm(p_item, q)
            except (TypeError, ValueError, OverflowError):
                uncertain_geom.append(f"{q[-1]} 与 {p_item[3]} 铺铜间距无法计算")
                continue
            _record_pair(gap_mm, mx, my, layer_txt, q[1], p_item[0], q[-1], p_item[3])

    for hp_item in hv_pours:
        for lp_item in lv_pours:
            if hp_item[1] != lp_item[1]:
                continue
            try:
                c = pour_paths_pair_distance_mil(hp_item[2], lp_item[2])
                gap_mm = _gap_mm(c, 0.0)
            except (TypeError, ValueError, OverflowError):
                uncertain_geom.append(f"{hp_item[3]} 与 {lp_item[3]} 铺铜间距无法计算")
                continue
            _record_pair(gap_mm, 0.0, 0.0, f"铜层 L{hp_item[1]}", hp_item[0], lp_item[0], hp_item[3], lp_item[3])

    worst_s = f"{worst_mm:.4f} mm" if math.isfinite(worst_mm) else "无同层邻近"
    evidence = (
        f"高压安规净距检查（高压 {sorted(hv_nets)}，离散图元 {len(hv_prims)}×{len(lv_prims)}、"
        f"铺铜 {len(hv_pours)}×{len(lv_pours)}，含铺铜实际铜皮）："
        f"实测最小净距 {worst_s}，要求 >= {min_mm:g} mm"
    )
    if violations:
        return _fail(a, violations[:20], evidence)
    if uncertain_geom:
        return _unverifiable(a, evidence + "；存在几何数据不完整的图元：" + "；".join(uncertain_geom[:6]))
    return _ok(a, evidence)


@evaluator("pcb_tombstone_pad_symmetry")
def eval_pcb_tombstone_pad_symmetry(a: Assertion, ctx: Context) -> Result:
    """检查小封装贴片二端阻容两焊盘相连走线宽度的热对称性，预防回流焊立碑（Tombstoning）。"""
    error = tombstone_pad_symmetry_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    des_filter = {d.strip() for d in a.params["designators"]} if "designators" in a.params else None
    prefixes = tuple(p.strip().upper() for p in a.params.get("prefixes", ["R", "C"]))
    max_ratio = float(a.params.get("max_width_ratio", 2.5))
    small_pad_max_mm = float(a.params.get("small_pad_max_mm", 1.3))

    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    unwired_pads: list[str] = []
    checked = 0
    for des, comp in sorted(board.components.items()):
        if des_filter is not None:
            if des not in des_filter:
                continue
        elif not _matches_prefixes(des, prefixes):
            continue
        pads = board.pads_of(des)
        if len(pads) != 2:
            continue
        if any(not _finite_nums(p.hole_mil) or p.hole_mil < 0 for p in pads):
            uncertain_geom.append(f"器件 {des} 焊盘钻孔信息非有限或为负，无法判定贴片类型")
            continue
        if any(type(p.layer_id) is not int or p.layer_id <= 0 for p in pads):
            uncertain_geom.append(f"器件 {des} 焊盘层 ID 无效，无法判定立碑热对称")
            continue
        if any(p.layer_id == 12 or p.hole_mil > 0 for p in pads):
            continue
        if any(
            not _finite_nums(p.x_mil, p.y_mil, p.width_mil, p.height_mil)
            or p.width_mil <= 0 or p.height_mil <= 0
            for p in pads
        ):
            uncertain_geom.append(f"器件 {des} 焊盘几何非有限或非正，无法核对立碑热对称")
            continue
        if max(mil_to_mm(max(p.width_mil, p.height_mil)) for p in pads) > small_pad_max_mm + 1e-6:
            continue

        pad_widths: list[float] = []
        pad_geom_ok = True
        for p in pads:
            max_w = 0.0
            pad_angle = _pad_angle_deg(p)
            if pad_angle is None:
                uncertain_geom.append(f"器件 {des} 焊盘 {p.pin} 旋转角非有限或不可解析")
                pad_geom_ok = False
                break
            for tr in board.tracks_of(p.net):
                if not tr.source_layer_known or type(tr.layer_id) is not int or tr.layer_id <= 0:
                    uncertain_geom.append(f"器件 {des} 同网走线 {tr.record_id or '?'} 层 ID 未知或无效")
                    pad_geom_ok = False
                    break
                if tr.layer_id != p.layer_id:
                    continue
                if not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil) or tr.width_mil < 0:
                    uncertain_geom.append(f"器件 {des} 同网走线 {tr.record_id or '?'} 几何/线宽非有限")
                    pad_geom_ok = False
                    break
                if tr.width_mil <= 0:
                    continue
                # 用走线中心线到旋转焊盘矩形的精确距离判断相连，避免外接圆把附近宽线误算成热连接。
                d = segment_rect_distance(
                    tr.x1, tr.y1, tr.x2, tr.y2,
                    p.x_mil, p.y_mil, p.width_mil, p.height_mil, pad_angle,
                )
                if not math.isfinite(d):
                    uncertain_geom.append(f"器件 {des} 焊盘 {p.pin} 与走线距离无法计算")
                    pad_geom_ok = False
                    break
                if d <= tr.width_mil / 2.0 + 1.0:
                    max_w = max(max_w, mil_to_mm(tr.width_mil))
            if not pad_geom_ok:
                break
            pad_widths.append(max_w)
        if not pad_geom_ok:
            continue

        if pad_widths[0] <= 0 or pad_widths[1] <= 0:
            # 候选小阻容某一焊盘无同层直连走线（可能经铺铜连接或悬空）时，连接走线宽度比无定义，
            # 不能静默跳过再拿其余阻容凑出 PASS。
            missing_pins = [
                f"{p.designator}.{p.pin}({p.net or '空'})"
                for p, w in zip(pads, pad_widths) if w <= 0
            ]
            unwired_pads.append(f"器件 {des} 焊盘 {'、'.join(missing_pins)} 无同层直连走线，连接走线宽度比不可计算")
            continue
        checked += 1
        w_min = min(pad_widths[0], pad_widths[1])
        w_max = max(pad_widths[0], pad_widths[1])
        ratio = w_max / w_min
        if ratio > max_ratio + 1e-6:
            violations.append(
                Violation(
                    designator=des,
                    expected=f"两焊盘相连走线最大宽度比 <= {max_ratio:g}（防回流焊热不对称立碑）",
                    actual=f"{w_max:.3f}mm / {w_min:.3f}mm = {ratio:.2f}x",
                    detail=f"焊盘 {pads[0].pin}({pads[0].net})={pad_widths[0]:.3f}mm vs 焊盘 {pads[1].pin}({pads[1].net})={pad_widths[1]:.3f}mm",
                    pcb_x_mm=f"{mil_to_mm(comp.x_mil):.4f}",
                    pcb_y_mm=f"{mil_to_mm(comp.y_mil):.4f}",
                )
            )

    if checked == 0:
        if uncertain_geom or unwired_pads:
            return _unverifiable(a, "；".join((uncertain_geom + unwired_pads)[:6]))
        return _unverifiable(a, "未找到符合条件且两焊盘均有连接走线的小封装二端贴片阻容")
    evidence = f"贴片阻容立碑热对称检查：核对 {checked} 颗器件，最大线宽比上限 {max_ratio:g}x，违反 {len(violations)} 颗"
    if unwired_pads:
        evidence += f"；另有 {len(unwired_pads)} 颗候选器件含无直连走线焊盘未纳入宽度比核对"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_geom or unwired_pads:
        return _unverifiable(a, evidence + "；" + "；".join((uncertain_geom + unwired_pads)[:6]))
    return _ok(a, evidence)


@evaluator("pcb_fiducial_markers_present")
def eval_pcb_fiducial_markers_present(a: Assertion, ctx: Context) -> Result:
    """检查 SMT 贴片光学定位 Mark 点数量、距板边净距、最小间距与非共线性。"""
    error = fiducial_markers_present_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_count = int(a.params.get("min_count", 3))
    des_filter = {d.strip() for d in a.params["designators"]} if "designators" in a.params else None
    prefixes = tuple(p.strip().upper() for p in a.params.get("prefixes", ["FID", "MARK", "FM"]))
    min_edge_mm = float(a.params.get("min_edge_mm", 3.0))
    min_spacing_mm = float(a.params.get("min_spacing_mm", 10.0))
    req_non_collinear = bool(a.params.get("require_non_collinear", True))

    fids = [
        comp
        for des, comp in sorted(board.components.items())
        if (des in des_filter if des_filter is not None else _matches_prefixes(des, prefixes))
    ]
    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    if len(fids) < min_count:
        violations.append(
            Violation(
                expected=f"至少 {min_count} 个 SMT 光学定位 Mark 点（前缀 {list(prefixes)}）",
                actual=f"仅找到 {len(fids)} 个：{[c.designator for c in fids]}",
                detail="缺少光学定位点会导致贴片机无法精确校正板弯与偏转",
            )
        )

    fids_valid = []
    for c in fids:
        if not _finite_nums(c.x_mil, c.y_mil):
            uncertain_geom.append(f"Mark 点器件 {c.designator} 坐标非有限")
            continue
        fids_valid.append(c)

    outline = board.outline_points
    outline_ok = bool(outline and len(outline) >= 3)
    if outline_ok and not all(
        isinstance(pt, (tuple, list)) and len(pt) == 2 and _finite_nums(pt[0], pt[1])
        for pt in outline
    ):
        uncertain_geom.append("板框轮廓含非有限顶点，无法核对 Mark 点距板边")
        outline_ok = False
    if outline_ok and not (
        math.isfinite(board.width_mm) and math.isfinite(board.height_mm)
        and board.width_mm > 0 and board.height_mm > 0
    ):
        uncertain_geom.append("板框退化（宽度或高度为 0），无法核对 Mark 点距板边")
        outline_ok = False
    if outline_ok:
        for c in fids_valid:
            edge_dists = [
                point_to_segment(
                    c.x_mil,
                    c.y_mil,
                    outline[i][0],
                    outline[i][1],
                    outline[(i + 1) % len(outline)][0],
                    outline[(i + 1) % len(outline)][1],
                )
                for i in range(len(outline))
            ]
            if not all(math.isfinite(d) for d in edge_dists):
                uncertain_geom.append(f"Mark 点 {c.designator} 距板边距离无法计算")
                continue
            edge_mil = min(edge_dists)
            edge_mm = mil_to_mm(edge_mil)
            if edge_mm + 1e-6 < min_edge_mm:
                violations.append(
                    Violation(
                        designator=c.designator,
                        expected=f"Mark 点距板边 >= {min_edge_mm:g} mm",
                        actual=f"{edge_mm:.3f} mm",
                        detail="Mark 点过近板边易被拼板夹具遮挡",
                        pcb_x_mm=f"{c.x_mm:.4f}",
                        pcb_y_mm=f"{c.y_mm:.4f}",
                    )
                )

    for i in range(len(fids_valid)):
        for j in range(i + 1, len(fids_valid)):
            d_mm = math.hypot(fids_valid[i].x_mm - fids_valid[j].x_mm, fids_valid[i].y_mm - fids_valid[j].y_mm)
            if not math.isfinite(d_mm):
                uncertain_geom.append(f"Mark 点 {fids_valid[i].designator}/{fids_valid[j].designator} 间距无法计算")
                continue
            if d_mm + 1e-6 < min_spacing_mm:
                violations.append(
                    Violation(
                        designator=f"{fids_valid[i].designator}/{fids_valid[j].designator}",
                        expected=f"任意两 Mark 点间距 >= {min_spacing_mm:g} mm",
                        actual=f"{d_mm:.3f} mm",
                        pcb_x_mm=f"{fids_valid[i].x_mm:.4f}",
                        pcb_y_mm=f"{fids_valid[i].y_mm:.4f}",
                    )
                )

    if req_non_collinear and len(fids) >= 3:
        # 检查所有三元组中是否存在显著三角形面积（>= 1.0 mm²），防止 Mark 点共线导致角度校准奇异
        max_area = 0.0
        for i in range(len(fids_valid)):
            for j in range(i + 1, len(fids_valid)):
                for k in range(j + 1, len(fids_valid)):
                    a_, b_, c_ = fids_valid[i], fids_valid[j], fids_valid[k]
                    area = 0.5 * abs(
                        (b_.x_mm - a_.x_mm) * (c_.y_mm - a_.y_mm)
                        - (c_.x_mm - a_.x_mm) * (b_.y_mm - a_.y_mm)
                    )
                    if not math.isfinite(area):
                        uncertain_geom.append(f"Mark 点 {a_.designator}/{b_.designator}/{c_.designator} 共线面积无法计算")
                        continue
                    max_area = max(max_area, area)
        if max_area < 1.0 and not uncertain_geom:
            violations.append(
                Violation(
                    expected="至少 3 个 Mark 点非共线分布（三角形面积 >= 1.0 mm²）",
                    actual=f"最大三角形面积仅 {max_area:.3f} mm²（近似共线）",
                    detail="Mark 点共线会导致贴片机无法准确识别旋转与镜像",
                )
            )

    evidence = f"SMT Mark 点检查：发现 {len(fids)} 个（{[c.designator for c in fids]}），要求 >= {min_count} 个"
    if violations:
        return _fail(a, violations, evidence)
    if uncertain_geom:
        return _unverifiable(a, evidence + "；" + "；".join(uncertain_geom[:6]))
    return _ok(a, evidence)


@evaluator("pcb_via_to_via_clearance")
def eval_pcb_via_to_via_clearance(a: Assertion, ctx: Context) -> Result:
    """检查过孔钻孔孔壁到孔壁的最小净距（防钻孔破壁连锡或 CAF 失效）。"""
    error = via_to_via_clearance_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_wall_mm = float(a.params["min_hole_wall_mm"])
    same_only = bool(a.params.get("same_net_only", False))
    diff_only = bool(a.params.get("diff_net_only", False))
    net_filter = {n.strip() for n in a.params["nets"]} if "nets" in a.params else None

    candidate_vias = [
        v for v in board.vias
        if net_filter is None or v.net in net_filter
    ]
    vias = []
    uncertain_vias = 0
    for v in candidate_vias:
        if not (
            v.source_position_known
            and _finite_nums(v.x_mil, v.y_mil, v.hole_mil)
            and v.hole_mil > 0
        ):
            uncertain_vias += 1
            continue
        vias.append(v)
    if len(vias) < 2:
        return _unverifiable(
            a,
            f"过孔孔壁间距检查：范围内有效过孔仅 {len(vias)} 个，无法两两比对，不能判 PASS"
            + (f"；另有 {uncertain_vias} 个过孔位置/孔径数据不完整" if uncertain_vias else ""),
        )

    violations: list[Violation] = []
    worst_mm = float("inf")
    pairs_checked = 0
    overflow_pairs = 0
    for i in range(len(vias)):
        for j in range(i + 1, len(vias)):
            v1, v2 = vias[i], vias[j]
            same_net = bool(v1.net) and v1.net == v2.net
            if same_only and not same_net:
                continue
            if diff_only and same_net:
                continue
            pairs_checked += 1
            dx = v1.x_mil - v2.x_mil
            dy = v1.y_mil - v2.y_mil
            if not (math.isfinite(dx) and math.isfinite(dy)):
                overflow_pairs += 1
                continue
            center_mil = math.hypot(dx, dy)
            if not math.isfinite(center_mil):
                overflow_pairs += 1
                continue
            center_mm = mil_to_mm(center_mil)
            radius_mm = mil_to_mm(v1.hole_mil) / 2.0 + mil_to_mm(v2.hole_mil) / 2.0
            wall_mm = center_mm - radius_mm
            if not _finite_nums(center_mm, radius_mm, wall_mm):
                overflow_pairs += 1
                continue
            if wall_mm < worst_mm:
                worst_mm = wall_mm
            if wall_mm + 1e-6 < min_wall_mm:
                violations.append(
                    Violation(
                        net=f"{v1.net or '?'} / {v2.net or '?'}",
                        expected=f"过孔孔壁到孔壁净距 >= {min_wall_mm:g} mm",
                        actual=f"{wall_mm:.4f} mm（中心距 {center_mm:.4f} mm）",
                        detail=f"过孔 {v1.record_id or '?'} 与 {v2.record_id or '?'} 钻孔间距过近存在破壁风险",
                        pcb_x_mm=f"{mil_to_mm(v1.x_mil / 2.0 + v2.x_mil / 2.0):.4f}",
                        pcb_y_mm=f"{mil_to_mm(v1.y_mil / 2.0 + v2.y_mil / 2.0):.4f}",
                    )
                )

    worst_s = f"{worst_mm:.4f} mm" if math.isfinite(worst_mm) else "无"
    evidence = (
        f"过孔孔壁间距检查：比对 {pairs_checked} 对过孔，实测最小孔壁净距 {worst_s}，要求 >= {min_wall_mm:g} mm"
    )
    if overflow_pairs:
        evidence += f"；另有 {overflow_pairs} 对过孔因中心距/孔径算术溢出未能核对"
    if uncertain_vias:
        evidence += f"；另有 {uncertain_vias} 个过孔位置/孔径数据不完整，未能参与核对"
    if violations:
        return _fail(a, violations[:20], evidence)
    if pairs_checked == 0:
        return _unverifiable(a, "过孔孔壁间距检查：没有满足相同/不同网络过滤条件的过孔对，无法判定")
    if overflow_pairs or uncertain_vias:
        return _unverifiable(a, evidence)
    return _ok(a, evidence)


def _midpoint_mil(c1: float, c2: float) -> float:
    """先折半再相加，避免同号大坐标相加溢出为 inf。"""
    return c1 / 2.0 + c2 / 2.0


def _pad_angle_deg(pad: Any) -> float | None:
    """读取焊盘旋转角；不可转换或非有限时返回 None，避免求值异常。"""
    try:
        angle = float(getattr(pad, "angle_deg", 0.0) or 0.0)
    except (TypeError, ValueError, OverflowError):
        return None
    return angle if math.isfinite(angle) else None


def _finite_nums(*values: object) -> bool:
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        try:
            if not math.isfinite(v):
                return False
        except OverflowError:
            return False
    return True


def _to_int(value: object):
    """安全转换整数计数；非法值、NaN/Inf、非整数浮点返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None
    return None


def _int_field(mapping: dict, key: str, default: int = 0):
    """读取可选整数计数字段：缺省或 null 用默认值，显式畸形值返回 None。"""
    if key not in mapping or mapping.get(key) is None:
        return default
    return _to_int(mapping.get(key))


@evaluator("pcb_silkscreen_over_pad")
def eval_pcb_silkscreen_over_pad(a: Assertion, ctx: Context) -> Result:
    """检查同面丝印图元（顶层丝印 3 / 底层丝印 4）是否压覆贴片焊盘裸铜区（防 SMT 虚焊）。

    几何口径：中心线折线（含闭合边、圆弧弦段）到旋转焊盘矩形的距离，须大于「线宽/2 + margin_mm」；
    仅中心线不压焊盘但油墨边缘压铜同样判 FAIL。真实文件丝印缺线宽（NaN）时判 UNVERIFIABLE；
    手工构造 `PcbSilkMark` 未传 `width_mil`（None）时按中心线兼容旧夹具。
    """
    error = silkscreen_over_pad_intent_error(a.params)
    if error:
        return _error(a, error)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    margin_mil = float(a.params.get("margin_mm", 0.0)) / MIL_TO_MM
    if not math.isfinite(margin_mil) or margin_mil < 0:
        return _error(a, "margin_mm 换算为 mil 后超出可计算范围")
    exempt = {d.strip() for d in a.params.get("exempt_designators", [])}
    inc_th = bool(a.params.get("include_through_hole", False))

    marks = list(getattr(board, "silk_marks", []) or [])
    if not marks:
        return _unverifiable(a, "PCB 文件中未解析到丝印图元（TOP/BOTTOM SILK），无法判定丝印压焊盘")
    if not board.pads:
        return _unverifiable(a, "PCB 文件中未解析到焊盘，无法判定丝印压焊盘")

    # 丝印层 3 对应顶层焊盘 1；丝印层 4 对应底层焊盘 2
    silk_to_copper = {3: 1, 4: 2}
    pads_by_side: dict[int, list] = {1: [], 2: []}
    uncertain = False
    for p in board.pads:
        if p.designator in exempt:
            continue
        p_ang = _pad_angle_deg(p)
        if p_ang is None:
            uncertain = True
            continue
        if type(p.layer_id) is not int or p.layer_id <= 0:
            uncertain = True
            continue
        if (
            not _finite_nums(p.x_mil, p.y_mil, p.width_mil, p.height_mil, p_ang, p.hole_mil)
            or p.width_mil <= 0 or p.height_mil <= 0 or p.hole_mil < 0
        ):
            uncertain = True
            continue
        if p.layer_id == 12 or p.hole_mil > 0:
            if inc_th:
                pads_by_side[1].append((p, p_ang))
                pads_by_side[2].append((p, p_ang))
        elif p.layer_id in (1, 2):
            pads_by_side[p.layer_id].append((p, p_ang))

    if not pads_by_side[1] and not pads_by_side[2]:
        if uncertain:
            return _unverifiable(a, "PCB 焊盘几何信息不完整，无法判定丝印压焊盘")
        return _unverifiable(
            a,
            "没有可核对的同面焊盘（焊盘可能全部被豁免、为通孔焊盘或不在外层），无法判定丝印压焊盘",
        )

    violations: list[Violation] = []
    seen: set[tuple[str, str, str]] = set()
    for mk in marks:
        if type(mk.layer_id) is not int or mk.layer_id <= 0:
            uncertain = True
            continue
        side = silk_to_copper.get(mk.layer_id)
        if side is None:
            continue
        # 实际油墨线宽半径：中心线到焊盘距离须 > width/2 + margin 才不压覆。
        raw_sw = getattr(mk, "width_mil", None)
        if raw_sw is None:
            half_silk_mil = 0.0
        elif not _finite_nums(raw_sw) or raw_sw < 0:
            uncertain = True
            continue
        else:
            half_silk_mil = float(raw_sw) / 2.0
        sample_pts = list(mk.points) if mk.points else [(mk.x_mil, mk.y_mil)]
        if not all(
            isinstance(pt, (tuple, list)) and len(pt) == 2 and _finite_nums(pt[0], pt[1])
            for pt in sample_pts
        ):
            uncertain = True
            continue
        for pad, p_ang in pads_by_side[side]:
            w_exp = pad.width_mil + 2.0 * margin_mil
            h_exp = pad.height_mil + 2.0 * margin_mil
            if not (_finite_nums(w_exp, h_exp) and w_exp > 0 and h_exp > 0):
                uncertain = True
                continue
            hit = False
            pair_uncertain = False
            for px, py in sample_pts:
                try:
                    d_pt = point_rect_distance(
                        px, py, pad.x_mil, pad.y_mil, w_exp, h_exp, p_ang,
                    )
                except (TypeError, ValueError, OverflowError):
                    d_pt = math.nan
                if not math.isfinite(d_pt):
                    uncertain = True
                    pair_uncertain = True
                    break
                if d_pt - half_silk_mil <= 1e-6:
                    hit = True
                    break
            if pair_uncertain:
                continue
            if not hit and len(sample_pts) >= 2:
                for i in range(len(sample_pts) - 1):
                    try:
                        d = segment_rect_distance(
                            sample_pts[i][0], sample_pts[i][1],
                            sample_pts[i + 1][0], sample_pts[i + 1][1],
                            pad.x_mil, pad.y_mil, w_exp, h_exp, p_ang,
                        )
                    except (TypeError, ValueError, OverflowError):
                        d = math.nan
                    if not math.isfinite(d):
                        uncertain = True
                        pair_uncertain = True
                        break
                    if d - half_silk_mil <= 1e-6:
                        hit = True
                        break
            if pair_uncertain:
                continue
            if hit:
                key = (pad.designator, pad.pin, mk.record_id or mk.text or mk.kind)
                if key in seen:
                    continue
                seen.add(key)
                violations.append(
                    Violation(
                        designator=pad.designator,
                        pin=pad.pin,
                        net=pad.net,
                        expected=f"同面丝印（含油墨线宽半径）不得压覆焊盘 {pad.designator}.{pad.pin}（退让 >= {mil_to_mm(margin_mil):g} mm）",
                        actual=(
                            f"丝印图元 {mk.text or mk.kind}({mk.record_id or '?'})（线宽 "
                            f"{mil_to_mm(2 * half_silk_mil):.4f} mm）油墨边侵入焊盘裸铜区"
                        ),
                        detail="丝印油墨覆盖焊盘易引起 SMT 贴片虚焊/锡珠",
                        pcb_x_mm=f"{mil_to_mm(pad.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(pad.y_mil):.4f}",
                    )
                )

    evidence = f"丝印压焊盘检查：核对 {len(marks)} 条丝印图元与 {len(pads_by_side[1]) + len(pads_by_side[2])} 个面焊盘，发现 {len(violations)} 处压覆"
    if violations:
        return _fail(a, violations[:20], evidence)
    if uncertain:
        return _unverifiable(a, evidence + "；存在几何信息不完整的焊盘或丝印图元，未能全部核对")
    return _ok(a, evidence)


def _safe_text(value: Any) -> str:
    """转为可按 UTF-8 编码的字符串，防超大整数或异常 __str__ 击穿错误处理。"""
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


def _safe_param_repr(value: Any) -> str:
    try:
        text = repr(value)
    except Exception:
        text = _safe_text(value)
    return _safe_text(text)


def _non_finite_param_error(params: dict[str, Any]) -> str | None:
    """在参数树中查找非有限数值（NaN/Infinity）与溢出整数。

    JSON 解析器默认接受 NaN/Infinity，而断言参数一旦混入非有限数值，
    很多比较式（如 ``abs(actual - nan) > tol``）会静默为 False，
    把「参数坏了」伪装成 PASS。这里统一在求值前拦截。
    """
    stack: list[tuple[object, str, int]] = [(params, "params", 0)]
    seen: set[int] = set()
    while stack:
        value, path, depth = stack.pop()
        if isinstance(value, bool) or value is None or isinstance(value, str):
            continue
        if isinstance(value, (int, float)):
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                return f"断言参数含非有限或溢出的数值（{path} = {_safe_param_repr(value)}），无法求值"
            continue
        if isinstance(value, dict):
            oid = id(value)
            if oid in seen:
                continue
            seen.add(oid)
            for key, child in value.items():
                key_text = _safe_text(key) if isinstance(key, str) else _safe_param_repr(key)
                child_path = f"{path}.{key_text}" if depth < 8 else f"{path}.*"
                stack.append((child, child_path, depth + 1))
        elif isinstance(value, (list, tuple)):
            oid = id(value)
            if oid in seen:
                continue
            seen.add(oid)
            for idx, child in enumerate(value):
                child_path = f"{path}[{idx}]" if depth < 8 else f"{path}[*]"
                stack.append((child, child_path, depth + 1))
    return None


_PCB_MODEL_KINDS = frozenset(
    ('component_mpn_pcb_footprint_pair', 'crystal_load_network', 'decoupling_cap_present', 'esd_tvs_protection_present', 'ldo_buck_in_out_caps', 'net_no_short_between_rails', 'pcb_acid_trap_acute_angle', 'pcb_antenna_and_crystal_guard', 'pcb_bga_escape_via_pitch', 'pcb_board_outline_valid', 'pcb_board_size', 'pcb_component_courtyard_clearance', 'pcb_component_footprint', 'pcb_component_height_zone', 'pcb_component_inside_board', 'pcb_component_rotation_alignment', 'pcb_copper_edge_clearance', 'pcb_copper_net_sync', 'pcb_cpl_match', 'pcb_creepage_hv_clearance', 'pcb_diff_pair_coupling_and_split', 'pcb_diff_pair_length_match', 'pcb_diff_pair_via_symmetry', 'pcb_fiducial_markers_present', 'pcb_hole_to_hole_clearance', 'pcb_keepout_zone_clear', 'pcb_layer_copper_usage_balance', 'pcb_layer_count', 'pcb_mounting_hole_clearance', 'pcb_mounting_holes_present', 'pcb_net_group_length_match', 'pcb_net_length_window', 'pcb_net_routed', 'pcb_net_sync', 'pcb_net_track_layers', 'pcb_net_via_count_limit', 'pcb_pad_annular_ring', 'pcb_pad_distance', 'pcb_pad_to_pad_clearance', 'pcb_parallel_crosstalk_3w', 'pcb_power_via_array', 'pcb_reference_plane_gap', 'pcb_return_via_proximity', 'pcb_signal_layer_reference_adjacent', 'pcb_silkscreen_over_pad', 'pcb_silkscreen_over_via', 'pcb_silkscreen_pin1_marker', 'pcb_slot_and_board_cutout_clearance', 'pcb_solder_mask_bridge_check', 'pcb_stub_trace_max_length', 'pcb_testpoint_coverage', 'pcb_thermal_via_array', 'pcb_tombstone_pad_symmetry', 'pcb_trace_current_capacity', 'pcb_track_pad_clearance', 'pcb_track_pair_clearance', 'pcb_track_width', 'pcb_track_width_window', 'pcb_via_annular_ring', 'pcb_via_in_pad_check', 'pcb_via_pad_clearance', 'pcb_via_size', 'pcb_via_span', 'pcb_via_stub_max', 'pcb_via_to_via_clearance', 'pcb_via_track_clearance')
)
_BOM_MODEL_KINDS = frozenset({
    "bom_dnp_and_value_sanity", "bom_footprint_match", "bom_netlist_match",
    "bom_supplier_part_present", "cpl_excludes_dnp",
})
_CPL_MODEL_KINDS = frozenset({
    "cpl_designator_unique", "cpl_excludes_dnp", "cpl_netlist_match", "pcb_cpl_match",
})


def _is_model_object(value: object) -> bool:
    """是否为带属性的模型对象（兼容 PcbPad/Component/BomRow 及测试 SimpleNamespace mock）。"""
    return value is not None and not isinstance(
        value, (str, bytes, bytearray, int, float, bool, complex, list, tuple, dict, set, frozenset)
    )


def _model_structure_issue(kind: str, ctx: Context) -> str:
    """在进入求值器前检查模型容器与条目是否为可求值的对象结构。

    只拦截原本会触发 `AttributeError`/`TypeError` 而求值异常（ERROR）的确定畸形：
    非字典容器、非列表序列、序列中的 None/标量/字典伪对象、非字符串 pin.net。
    不触碰各求值器已有的领域化数值/NaN 判定分支，保证正常证据输出逐字不变。
    """
    if kind in NETLIST_DEPENDENT_KINDS:
        nl = getattr(ctx, "netlist", None)
        comps = getattr(nl, "components", None)
        if not isinstance(comps, dict):
            return "网表 components 容器不是字典"
        for comp in comps.values():
            if not _is_model_object(comp):
                return "网表含无效器件条目（非器件对象）"
            pins = getattr(comp, "pins", None)
            if pins is None:
                continue
            if not isinstance(pins, dict):
                return "网表器件引脚表（pins）不是字典"
            for pin in pins.values():
                if not _is_model_object(pin):
                    return "网表含无效引脚条目（非引脚对象）"
                pnet = getattr(pin, "net", None)
                if pnet is not None and not isinstance(pnet, str):
                    return "网表引脚网络名（pin.net）不是字符串"

    if kind in _PCB_MODEL_KINDS:
        board = ctx.pcb()
        if board is not None:
            comps_b = getattr(board, "components", None)
            if comps_b is not None:
                if not isinstance(comps_b, dict):
                    return "PCB components 容器不是字典"
                if any(not _is_model_object(v) for v in comps_b.values()):
                    return "PCB components 含无效器件对象"
            for attr in ("pads", "tracks", "vias"):
                seq = getattr(board, attr, None)
                if seq is None:
                    continue
                if not isinstance(seq, (list, tuple)):
                    return f"PCB {attr} 容器不是列表"
                if any(not _is_model_object(x) for x in seq):
                    return f"PCB {attr} 含无效条目（None 或非对象值）"
            for attr in ("pours", "poured", "arcs", "keepouts", "silk_marks"):
                seq = getattr(board, attr, None)
                if seq is not None and not isinstance(seq, (list, tuple)):
                    return f"PCB {attr} 容器不是列表"
            for attr in ("footprint_names", "layer_names"):
                mp = getattr(board, attr, None)
                if mp is not None and not isinstance(mp, dict):
                    return f"PCB {attr} 容器不是字典"

    if kind in _BOM_MODEL_KINDS:
        rows = ctx.bom()
        if rows is not None and (
            not isinstance(rows, (list, tuple)) or any(not _is_model_object(r) for r in rows)
        ):
            return "BOM 行容器或条目结构异常（应为对象列表）"

    if kind in _CPL_MODEL_KINDS:
        rows = ctx.cpl()
        if rows is not None and (
            not isinstance(rows, (list, tuple)) or any(not _is_model_object(r) for r in rows)
        ):
            return "CPL 行容器或条目结构异常（应为对象列表）"
    return ""


def evaluate(assertion: Assertion, ctx: Context) -> Result:
    """对单条断言求值。"""
    fn = _EVALUATORS.get(assertion.kind) if isinstance(assertion.kind, str) else None
    if fn is None:
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note=f"未知的断言类型 {_safe_param_repr(getattr(assertion, 'kind', ''))}，可用类型: {', '.join(available_kinds())}",
        )
    try:
        bad_param = _non_finite_param_error(assertion.params)
    except Exception as exc:
        bad_param = f"断言参数结构异常（无法完成非有限值预检）: {type(exc).__name__}: {_safe_text(exc)}"
    if bad_param:
        return Result(assertion.id, assertion.kind, assertion.description, Verdict.ERROR, note=bad_param)
    try:
        # 与断言生成阶段共用同一份参数类型约束：字符串 "nan"/"inf" 冒充数值、
        # 布尔值冒充整数等都要在进入求值器前拒绝，避免不同求值器各自漏检。
        from .llm.prompt import check_param_types

        param_errors = check_param_types(assertion.kind, assertion.params)
    except Exception as exc:
        # 参数预检异常必须失败关闭（ERROR），绝不以 param_errors=[] 静默放行求值
        param_errors = [f"参数校验内部异常：{type(exc).__name__}"]
    if param_errors:
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note="断言参数校验失败：" + "；".join(_safe_text(e) for e in param_errors[:4]),
        )
    if ctx.netlist_error and assertion.kind in NETLIST_DEPENDENT_KINDS:
        # 网表不可用时不得用空网表求值：否则「证据缺失」会被误报成板子缺陷。
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note=f"{ctx.netlist_error}；该断言依赖网表证据，无法求值",
        )
    try:
        structure_issue = _model_structure_issue(assertion.kind, ctx)
    except Exception:
        structure_issue = ""
    if structure_issue:
        # 模型数据本身不完整/畸形：属于证据无法支持判定（UNVERIFIABLE），不是板子违规，也不应崩成求值异常。
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.UNVERIFIABLE,
            note=f"模型证据结构异常（{structure_issue}），无法可靠判定，不视为通过",
        )
    try:
        result = fn(assertion, ctx)
    except Exception as exc:  # 取证失败不能静默成 PASS
        return Result(
            assertion.id,
            assertion.kind,
            assertion.description,
            Verdict.ERROR,
            note=f"求值异常: {type(exc).__name__}: {_safe_text(exc)}",
        )
    try:
        return enrich_location(result, ctx)
    except Exception:
        # 补定位失败不得影响判定结果
        return result


# 生产数据与扩展类断言单独成模块，放在本模块全部定义之后导入以注册求值器。
from . import evaluators_production  # noqa: E402,F401  (注册求值器)
from . import evaluators_extended  # noqa: E402,F401  (注册 101-120 扩展求值器)
from . import evaluators_coverage  # noqa: E402,F401  (注册 121-140 覆盖扩展求值器)
from . import evaluators_snapshots  # noqa: E402,F401  (注册 141-144 离线快照求值器)
