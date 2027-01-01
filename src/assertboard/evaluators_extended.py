"""扩展断言求值器（第 101–120 类）：功率开关、模拟反馈、电源/充电、通信/调试接口、高级 PCB DFM 与网表孤立检测。

遵循与 evaluators.py 相同的只读与确定性原则：
- 不修改源工程文件，只依据真实网表 / PCB / 生产数据判定；
- 证据不足一律返回 UNVERIFIABLE，不伪装成 PASS；
- 所有网表类求值器均已登记在 evaluators.NETLIST_DEPENDENT_KINDS。
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from .assertion import Assertion, Result, Violation
from .evaluators import (
    Context,
    _error,
    _fail,
    _finite_nums,
    _matches_prefixes,
    _need_pcb,
    _ok,
    _pad_angle_deg,
    _two_pin_nets,
    _unverifiable,
    evaluator,
)
from .evidence.connectivity import point_to_segment, sample_arc_segments
from .evidence.geometry import rect_rect_distance
from .evidence.nominal import nominal_si
from .evidence.pcb import MIL_TO_MM, mil_to_mm
from .evidence.via_layers import load_via_layers
from .intent_params import (
    antenna_and_crystal_guard_intent_error,
    audio_rf_ac_coupling_cap_intent_error,
    battery_charger_safety_network_intent_error,
    bga_escape_via_pitch_intent_error,
    buck_boost_inductor_and_diode_intent_error,
    component_height_zone_intent_error,
    component_rotation_alignment_intent_error,
    debug_swd_jtag_header_present_intent_error,
    ethernet_usb_differential_termination_intent_error,
    i2c_pullup_bus_integrity_intent_error,
    layer_copper_usage_balance_intent_error,
    mosfet_gate_drive_network_intent_error,
    net_single_pin_orphan_check_intent_error,
    opamp_feedback_stability_intent_error,
    pad_to_pad_clearance_intent_error,
    power_sequencing_enable_pull_intent_error,
    sd_emmc_bus_pullups_intent_error,
    slot_and_board_cutout_clearance_intent_error,
    solder_mask_bridge_check_intent_error,
    stub_trace_max_length_intent_error,
)


def _find_two_pin(nl, prefixes: tuple[str, ...], net_a: str, net_b: str) -> list[Any]:
    out = []
    for comp in nl.components.values():
        if not _matches_prefixes(comp.designator, prefixes):
            continue
        pair = _two_pin_nets(comp)
        if pair is not None and {pair[0], pair[1]} == {net_a, net_b}:
            out.append(comp)
    return out


def _in_si_range(raw_val: str, unit: str, rng: list[float]) -> bool:
    si = nominal_si(raw_val, unit)
    if si is None:
        return False
    return Decimal(str(rng[0])) <= si <= Decimal(str(rng[1]))


# --------------------------------------------------------------------------
# 101–105: 功率开关 / 模拟 / 电源拓扑防呆
# --------------------------------------------------------------------------


@evaluator("mosfet_gate_drive_network")
def eval_mosfet_gate_drive_network(a: Assertion, ctx: Context) -> Result:
    """检查开关 MOSFET 的栅极限流电阻与栅-源极下拉/上拉泄放电阻。"""
    err = mosfet_gate_drive_network_intent_error(a.params)
    if err:
        return _error(a, err)

    des = a.params["mosfet"].strip()
    g_pin = a.params["gate_pin"].strip()
    s_pin = a.params["source_pin"].strip()
    req_series = bool(a.params.get("require_series_resistor", True))
    req_bleed = bool(a.params.get("require_gs_bleed", True))
    ser_rng = a.params.get("series_range_ohm")
    bleed_rng = a.params.get("bleed_range_ohm")
    nl = ctx.netlist

    mos = nl.by_designator(des)
    if mos is None:
        return _fail(a, [Violation(designator=des, expected="MOSFET 存在于网表", actual="未找到器件")], f"未找到 {des}")

    pg = mos.pins.get(g_pin)
    ps = mos.pins.get(s_pin)
    gnet = pg.net.strip() if pg else ""
    snet = ps.net.strip() if ps else ""
    violations: list[Violation] = []
    notes: list[str] = []

    if not gnet:
        return _fail(
            a,
            [Violation(designator=des, pin=g_pin, expected="栅极接入驱动网络", actual="(悬空)", detail="栅极悬空极易误导通烧管")],
            f"{des}.{g_pin} 栅极悬空",
        )
    if not snet:
        return _fail(
            a,
            [Violation(designator=des, pin=s_pin, expected="源极接入有效参考网络", actual="(悬空)")],
            f"{des}.{s_pin} 源极悬空",
        )

    # 栅-源泄放电阻：跨接 gnet 与 snet
    bleeds = _find_two_pin(nl, ("R",), gnet, snet)
    bleed_set = {c.designator for c in bleeds}
    if req_bleed:
        if not bleeds:
            violations.append(
                Violation(
                    designator=des,
                    pin=g_pin,
                    net=gnet,
                    expected=f"{gnet} 与 {snet} 间存在栅-源极泄放电阻（防上电浮空误导通）",
                    actual="未找到跨接电阻",
                )
            )
        elif bleed_rng is not None:
            ok_b = [c for c in bleeds if _in_si_range(c.value, "ohm", bleed_rng)]
            if not ok_b:
                violations.append(
                    Violation(
                        designator=bleeds[0].designator,
                        net=gnet,
                        expected=f"泄放电阻阻值在 [{bleed_rng[0]:g}, {bleed_rng[1]:g}] Ω 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in bleeds),
                    )
                )
            else:
                notes.append(f"GS泄放:{ok_b[0].designator}={ok_b[0].value}")
        else:
            notes.append(f"GS泄放:{bleeds[0].designator}")

    # 串联栅极限流电阻：连接 gnet 与非 snet 的驱动网络
    series = []
    for comp in nl.components.values():
        if comp.designator in bleed_set or not _matches_prefixes(comp.designator, ("R",)):
            continue
        pair = _two_pin_nets(comp)
        if pair is None:
            continue
        if gnet in pair and snet not in pair:
            series.append(comp)
    if req_series:
        if not series:
            violations.append(
                Violation(
                    designator=des,
                    pin=g_pin,
                    net=gnet,
                    expected=f"{des}.{g_pin} 经串联限流电阻连接驱动信号",
                    actual="未找到串联栅极电阻",
                    detail="缺少栅极限流电阻易引发驱动振铃或过流损坏驱动芯片",
                )
            )
        elif ser_rng is not None:
            ok_s = [c for c in series if _in_si_range(c.value, "ohm", ser_rng)]
            if not ok_s:
                violations.append(
                    Violation(
                        designator=series[0].designator,
                        net=gnet,
                        expected=f"栅极限流阻值在 [{ser_rng[0]:g}, {ser_rng[1]:g}] Ω 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in series),
                    )
                )
            else:
                notes.append(f"栅极限流:{ok_s[0].designator}={ok_s[0].value}")
        else:
            notes.append(f"栅极限流:{series[0].designator}")

    ev = f"MOSFET 栅极驱动检查（{des}: G={gnet}, S={snet}）：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("opamp_feedback_stability")
def eval_opamp_feedback_stability(a: Assertion, ctx: Context) -> Result:
    """检查运放反相输入端到输出端是否存在负反馈通路（防开环饱和）。"""
    err = opamp_feedback_stability_intent_error(a.params)
    if err:
        return _error(a, err)

    des = a.params["opamp"].strip()
    in_m = a.params["in_minus_pin"].strip()
    out_p = a.params["out_pin"].strip()
    allow_direct = bool(a.params.get("allow_direct_follower", True))
    req_cap = bool(a.params.get("require_cap", False))
    nl = ctx.netlist

    op = nl.by_designator(des)
    if op is None:
        return _fail(a, [Violation(designator=des, expected="运放存在于网表", actual="未找到器件")], f"未找到 {des}")

    pm = op.pins.get(in_m)
    po = op.pins.get(out_p)
    nm = pm.net.strip() if pm else ""
    no = po.net.strip() if po else ""
    if not nm or not no:
        return _fail(
            a,
            [Violation(designator=des, pin=f"{in_m}/{out_p}", expected="反相输入与输出均接入有效网络", actual=f"IN-={nm or '(空)'}, OUT={no or '(空)'}")],
            f"运放 {des} 关键引脚悬空",
        )

    if nm == no:
        if allow_direct and not req_cap:
            return _ok(a, f"运放负反馈检查通过（{des}）：IN-({in_m}) 与 OUT({out_p}) 直连于 {nm}（电压跟随器）")
        return _fail(
            a,
            [Violation(designator=des, net=nm, expected="需经无源反馈器件连接而非直连", actual=f"直连于 {nm}")],
            f"运放 {des} 要求非直连反馈",
        )

    r_fb = _find_two_pin(nl, ("R",), nm, no)
    c_fb = _find_two_pin(nl, ("C",), nm, no)
    violations: list[Violation] = []
    if req_cap and not c_fb:
        violations.append(
            Violation(
                designator=des,
                net=f"{nm}↔{no}",
                expected=f"{nm} 与 {no} 间存在反馈补偿电容",
                actual="未找到跨接电容",
            )
        )
    if not r_fb and not c_fb:
        violations.append(
            Violation(
                designator=des,
                pin=f"{in_m}/{out_p}",
                net=f"{nm}↔{no}",
                expected=f"反相端 {nm} 与输出端 {no} 间存在负反馈电阻/电容通路",
                actual="未找到任何负反馈器件",
                detail="缺少负反馈会导致运放开环饱和输出轨电压",
            )
        )
    ev = f"运放负反馈检查（{des}: {nm}↔{no}）：R={[c.designator for c in r_fb]} C={[c.designator for c in c_fb]}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("buck_boost_inductor_and_diode")
def eval_buck_boost_inductor_and_diode(a: Assertion, ctx: Context) -> Result:
    """检查 DC-DC 开关节点 SW 的功率电感、可选自举电容与续流二极管。"""
    err = buck_boost_inductor_and_diode_intent_error(a.params)
    if err:
        return _error(a, err)

    sw_net = a.params["sw_net"].strip()
    out_net = a.params["out_net"].strip()
    l_rng = a.params.get("inductor_range_h")
    bst_net = a.params.get("bst_net", "").strip()
    gnd_net = a.params.get("gnd_net", "GND").strip()
    req_diode = bool(a.params.get("require_freewheel_diode", False))
    nl = ctx.netlist

    violations: list[Violation] = []
    notes: list[str] = []

    inds = _find_two_pin(nl, ("L",), sw_net, out_net)
    if not inds:
        violations.append(
            Violation(
                net=f"{sw_net}↔{out_net}",
                expected=f"开关节点 {sw_net} 经功率电感连接至 {out_net}",
                actual="未找到跨接电感",
                detail="开关电源缺少主功率电感将无法稳压输出",
            )
        )
    elif l_rng is not None:
        ok_l = [c for c in inds if _in_si_range(c.value, "H", l_rng)]
        if not ok_l:
            violations.append(
                Violation(
                    designator=inds[0].designator,
                    net=sw_net,
                    expected=f"功率电感感值在 [{l_rng[0]:g}, {l_rng[1]:g}] H 内",
                    actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in inds),
                )
            )
        else:
            notes.append(f"电感:{ok_l[0].designator}={ok_l[0].value}")
    else:
        notes.append(f"电感:{inds[0].designator}")

    if bst_net:
        bst_caps = _find_two_pin(nl, ("C",), bst_net, sw_net)
        if not bst_caps:
            violations.append(
                Violation(
                    net=f"{bst_net}↔{sw_net}",
                    expected=f"自举网络 {bst_net} 与开关节点 {sw_net} 间存在自举电容",
                    actual="未找到自举电容",
                    detail="缺自举电容将导致高侧 NMOS 无法完全导通",
                )
            )
        else:
            notes.append(f"自举电容:{bst_caps[0].designator}")

    if req_diode:
        diodes = _find_two_pin(nl, ("D",), sw_net, gnd_net)
        if not diodes:
            violations.append(
                Violation(
                    net=f"{sw_net}↔{gnd_net}",
                    expected=f"{sw_net} 与 {gnd_net} 间存在异步续流肖特基二极管",
                    actual="未找到续流二极管",
                )
            )
        else:
            notes.append(f"续流管:{diodes[0].designator}")

    ev = f"DC-DC 开关功率级检查（{sw_net}→{out_net}）：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("battery_charger_safety_network")
def eval_battery_charger_safety_network(a: Assertion, ctx: Context) -> Result:
    """检查锂电充电芯片（如 TP4056/BQ）输入/电池去耦电容、电流设定 PROG 电阻与 TEMP 热敏脚确定连接。"""
    err = battery_charger_safety_network_intent_error(a.params)
    if err:
        return _error(a, err)

    des = a.params["charger"].strip()
    vin = a.params["vin_net"].strip()
    bat = a.params["bat_net"].strip()
    gnd = a.params["gnd_net"].strip()
    prog_pin = a.params.get("prog_pin", "").strip()
    prog_rng = a.params.get("prog_range_ohm")
    temp_pin = a.params.get("temp_pin", "").strip()
    nl = ctx.netlist

    ic = nl.by_designator(des)
    if ic is None:
        return _fail(a, [Violation(designator=des, expected="充电芯片存在于网表", actual="未找到器件")], f"未找到 {des}")

    violations: list[Violation] = []
    notes: list[str] = []
    for label, net_name in (("输入", vin), ("电池", bat)):
        caps = _find_two_pin(nl, ("C",), net_name, gnd)
        if not caps:
            violations.append(
                Violation(
                    designator=des,
                    net=net_name,
                    expected=f"{label}网络 {net_name} 与 {gnd} 间存在去耦电容",
                    actual="未找到跨接电容",
                )
            )
        else:
            notes.append(f"{label}电容:{caps[0].designator}")

    if prog_pin:
        pp = ic.pins.get(prog_pin)
        pnet = pp.net.strip() if pp else ""
        if not pnet:
            violations.append(Violation(designator=des, pin=prog_pin, expected="PROG 电流设定脚接电阻至 GND", actual="(悬空)"))
        else:
            r_prog = _find_two_pin(nl, ("R",), pnet, gnd)
            if not r_prog:
                violations.append(
                    Violation(designator=des, pin=prog_pin, net=pnet, expected=f"PROG({pnet}) 经电阻接地 {gnd}", actual="未找到设定电阻")
                )
            elif prog_rng is not None:
                ok_p = [c for c in r_prog if _in_si_range(c.value, "ohm", prog_rng)]
                if not ok_p:
                    violations.append(
                        Violation(
                            designator=r_prog[0].designator,
                            net=pnet,
                            expected=f"PROG 阻值在 [{prog_rng[0]:g}, {prog_rng[1]:g}] Ω 内",
                            actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in r_prog),
                        )
                    )
                else:
                    notes.append(f"PROG:{ok_p[0].designator}={ok_p[0].value}")
            else:
                notes.append(f"PROG:{r_prog[0].designator}")

    if temp_pin:
        pt = ic.pins.get(temp_pin)
        tnet = pt.net.strip() if pt else ""
        if not tnet:
            violations.append(
                Violation(
                    designator=des,
                    pin=temp_pin,
                    expected="TEMP/NTC 热敏保护脚须接地（禁用）或接入 NTC 分压网络，严禁悬空",
                    actual="(悬空)",
                    detail="TEMP 悬空会触发充电芯片温控锁死导致无法充电",
                )
            )
        else:
            notes.append(f"TEMP={tnet}")

    ev = f"充电管理芯片安全网络检查（{des}）：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("power_sequencing_enable_pull")
def eval_power_sequencing_enable_pull(a: Assertion, ctx: Context) -> Result:
    """检查多电源域使能/控制脚（EN/PG/SHDN）非悬空且按要求接至确定上拉/下拉轨。"""
    err = power_sequencing_enable_pull_intent_error(a.params)
    if err:
        return _error(a, err)

    nl = ctx.netlist
    violations: list[Violation] = []
    notes: list[str] = []
    for item in a.params["enable_pins"]:
        des = item["designator"].strip()
        pin = item["pin"].strip()
        pull_net = item.get("pull_net", "").strip()
        req_r = bool(item.get("require_resistor", False))
        comp = nl.by_designator(des)
        if comp is None:
            violations.append(Violation(designator=des, expected="电源控制器件存在于网表", actual="未找到器件"))
            continue
        p = comp.pins.get(pin)
        net = p.net.strip() if p else ""
        if not net:
            violations.append(
                Violation(
                    designator=des,
                    pin=pin,
                    expected="使能/时序脚须接入确定电平或控制网络",
                    actual="(悬空)",
                    detail="EN/SHDN 悬空会导致上电行为不可控",
                )
            )
            continue
        if pull_net:
            if net == pull_net:
                if req_r:
                    violations.append(
                        Violation(designator=des, pin=pin, net=net, expected=f"经电阻接至 {pull_net}", actual=f"直接短接至 {pull_net}")
                    )
                else:
                    notes.append(f"{des}.{pin}={pull_net}")
            else:
                rs = _find_two_pin(nl, ("R",), net, pull_net)
                if not rs:
                    violations.append(
                        Violation(
                            designator=des,
                            pin=pin,
                            net=net,
                            expected=f"{des}.{pin}({net}) 经电阻连接至 {pull_net}",
                            actual="未找到上下拉电阻",
                        )
                    )
                else:
                    notes.append(f"{des}.{pin}→{rs[0].designator}→{pull_net}")
        else:
            notes.append(f"{des}.{pin}={net}")

    ev = f"电源使能/时序引脚检查（共 {len(a.params['enable_pins'])} 脚）：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


# --------------------------------------------------------------------------
# 106–110: 高速通信 / 存储 / 射频 / 调试接口防呆
# --------------------------------------------------------------------------


@evaluator("sd_emmc_bus_pullups")
def eval_sd_emmc_bus_pullups(a: Assertion, ctx: Context) -> Result:
    """检查 SD/TF/eMMC 总线的 CMD 与 DATA 线上拉电阻，并可选禁止 CLK 误加上拉。"""
    err = sd_emmc_bus_pullups_intent_error(a.params)
    if err:
        return _error(a, err)

    cmd_net = a.params["cmd_net"].strip()
    data_nets = [n.strip() for n in a.params["data_nets"]]
    vcc_net = a.params["vcc_net"].strip()
    clk_net = a.params.get("clk_net", "").strip()
    forbid_clk = bool(a.params.get("forbid_clk_pullup", True))
    rng = a.params.get("pullup_range_ohm", [10000.0, 100000.0])
    nl = ctx.netlist

    violations: list[Violation] = []
    notes: list[str] = []
    for sig in [cmd_net] + data_nets:
        rs = _find_two_pin(nl, ("R",), sig, vcc_net)
        if not rs:
            violations.append(
                Violation(net=sig, expected=f"{sig} 经上拉电阻接至 {vcc_net}", actual="未找到上拉电阻", detail="SD/eMMC CMD/DATA 缺上拉易导致初始化失败")
            )
            continue
        ok_r = [c for c in rs if _in_si_range(c.value, "ohm", rng)]
        if not ok_r:
            violations.append(
                Violation(
                    designator=rs[0].designator,
                    net=sig,
                    expected=f"{sig} 上拉阻值在 [{rng[0]:g}, {rng[1]:g}] Ω 内",
                    actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in rs),
                )
            )
        else:
            notes.append(f"{sig}:{ok_r[0].designator}")

    if clk_net and forbid_clk:
        clk_pu = _find_two_pin(nl, ("R",), clk_net, vcc_net)
        if clk_pu:
            violations.append(
                Violation(
                    designator=clk_pu[0].designator,
                    net=clk_net,
                    expected=f"时钟线 {clk_net} 不得接上拉电阻至 {vcc_net}",
                    actual=f"存在上拉电阻 {[c.designator for c in clk_pu]}",
                    detail="SD/eMMC CLK 误加上拉会劣化高频时钟边沿",
                )
            )

    ev = f"SD/eMMC 总线上拉检查（轨 {vcc_net}）：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("audio_rf_ac_coupling_cap")
def eval_audio_rf_ac_coupling_cap(a: Assertion, ctx: Context) -> Result:
    """检查高速 SerDes/PCIe/USB3/音频信号链必须串联交流耦合（隔直）电容。"""
    err = audio_rf_ac_coupling_cap_intent_error(a.params)
    if err:
        return _error(a, err)

    cap_rng = a.params.get("cap_range_f")
    nl = ctx.netlist
    violations: list[Violation] = []
    notes: list[str] = []

    for src, dst in a.params["net_pairs"]:
        s, d = src.strip(), dst.strip()
        caps = _find_two_pin(nl, ("C",), s, d)
        if not caps:
            violations.append(
                Violation(
                    net=f"{s}↔{d}",
                    expected=f"{s} 与 {d} 之间串联交流耦合/隔直电容",
                    actual="未找到跨接电容",
                    detail="缺少交流耦合电容会导致直流偏置失配或损坏对端收发器",
                )
            )
            continue
        if cap_rng is not None:
            ok_c = [c for c in caps if _in_si_range(c.value, "F", cap_rng)]
            if not ok_c:
                violations.append(
                    Violation(
                        designator=caps[0].designator,
                        net=f"{s}↔{d}",
                        expected=f"耦合电容容值在 [{cap_rng[0]:g}, {cap_rng[1]:g}] F 内",
                        actual=", ".join(f"{c.designator}={c.value or '(空)'}" for c in caps),
                    )
                )
            else:
                notes.append(f"{s}↔{d}:{ok_c[0].designator}={ok_c[0].value}")
        else:
            notes.append(f"{s}↔{d}:{caps[0].designator}")

    ev = f"交流耦合电容检查：{'; '.join(notes) or '无'}"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("debug_swd_jtag_header_present")
def eval_debug_swd_jtag_header_present(a: Assertion, ctx: Context) -> Result:
    """检查 SWD / JTAG / ISP 烧录调试接口引出完整性（防回板变砖无法烧录）。"""
    err = debug_swd_jtag_header_present_intent_error(a.params)
    if err:
        return _error(a, err)

    req_nets = [n.strip() for n in a.params["required_nets"]]
    header_des = a.params.get("header", "").strip()
    allow_tp = bool(a.params.get("allow_testpoints", True))
    h_prefixes = tuple(p.strip().upper() for p in a.params.get("header_prefixes", ["J", "P", "H", "CN"]))
    nl = ctx.netlist

    violations: list[Violation] = []
    if header_des:
        hdr = nl.by_designator(header_des)
        if hdr is None:
            return _fail(
                a,
                [Violation(designator=header_des, expected="调试连接器存在于网表", actual="未找到器件")],
                f"未找到调试座 {header_des}",
            )
        hdr_nets = {p.net.strip() for p in hdr.pins.values() if p.net.strip()}
        missing = [n for n in req_nets if n not in hdr_nets]
        if missing:
            violations.append(
                Violation(
                    designator=header_des,
                    net=",".join(missing),
                    expected=f"调试座 {header_des} 引出全部信号 {req_nets}",
                    actual=f"缺失信号 {missing}",
                )
            )
        ev = f"调试接口检查（{header_des}）：要求 {req_nets}，已引出 {sorted(hdr_nets & set(req_nets))}"
        return _fail(a, violations, ev) if violations else _ok(a, ev)

    # 未指定固定座子时：任一连接器完整引出全部必需信号，或全部信号均接入连接器/测试点
    access_prefixes = h_prefixes + (("TP",) if allow_tp else ())
    covered: dict[str, list[str]] = {n: [] for n in req_nets}
    for comp in nl.components.values():
        if not _matches_prefixes(comp.designator, access_prefixes):
            continue
        cnets = {p.net.strip() for p in comp.pins.values() if p.net.strip()}
        for n in req_nets:
            if n in cnets:
                covered[n].append(comp.designator)

    for n in req_nets:
        if not covered[n]:
            violations.append(
                Violation(
                    net=n,
                    expected=f"调试信号 {n} 引出到连接器" + ("或测试点" if allow_tp else ""),
                    actual="未接入任何调试接口器件",
                    detail="调试/烧录引脚未引出将导致无法下载固件",
                )
            )
    ev = f"调试接口引出检查：{ {k: v[:3] for k, v in covered.items()} }"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("ethernet_usb_differential_termination")
def eval_ethernet_usb_differential_termination(a: Assertion, ctx: Context) -> Result:
    """检查 USB D+/D- 串联匹配电阻或以太网差分端接电阻的成对存在与阻值对称性。"""
    err = ethernet_usb_differential_termination_intent_error(a.params)
    if err:
        return _error(a, err)

    sp, dp = a.params["src_p"].strip(), a.params["dst_p"].strip()
    sn, dn = a.params["src_n"].strip(), a.params["dst_n"].strip()
    rng = a.params.get("resistor_range_ohm")
    req_match = bool(a.params.get("require_matched_values", True))
    nl = ctx.netlist

    rp = _find_two_pin(nl, ("R",), sp, dp)
    rn = _find_two_pin(nl, ("R",), sn, dn)
    violations: list[Violation] = []
    if not rp:
        violations.append(Violation(net=f"{sp}↔{dp}", expected=f"{sp} 与 {dp} 间存在串联/端接电阻", actual="缺失"))
    if not rn:
        violations.append(Violation(net=f"{sn}↔{dn}", expected=f"{sn} 与 {dn} 间存在串联/端接电阻", actual="缺失"))
    if violations:
        return _fail(a, violations, f"差分端接电阻检查失败：正侧={[c.designator for c in rp]} 负侧={[c.designator for c in rn]}")

    vp = nominal_si(rp[0].value, "ohm")
    vn = nominal_si(rn[0].value, "ohm")
    if rng is not None:
        for side, comp in (("正线", rp[0]), ("负线", rn[0])):
            if not _in_si_range(comp.value, "ohm", rng):
                violations.append(
                    Violation(
                        designator=comp.designator,
                        expected=f"{side}匹配阻值在 [{rng[0]:g}, {rng[1]:g}] Ω 内",
                        actual=comp.value or "(空)",
                    )
                )
    if req_match and vp is not None and vn is not None and vp != vn:
        violations.append(
            Violation(
                designator=f"{rp[0].designator}/{rn[0].designator}",
                expected="差分正负两侧匹配电阻阻值对称相等",
                actual=f"{rp[0].designator}={rp[0].value} vs {rn[0].designator}={rn[0].value}",
            )
        )

    ev = f"差分串联/端接匹配检查：{rp[0].designator}({rp[0].value}) / {rn[0].designator}({rn[0].value})"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


@evaluator("i2c_pullup_bus_integrity")
def eval_i2c_pullup_bus_integrity(a: Assertion, ctx: Context) -> Result:
    """检查 I2C 总线 SDA/SCL 双线均上拉至同一目标电源轨且阻值对称。"""
    err = i2c_pullup_bus_integrity_intent_error(a.params)
    if err:
        return _error(a, err)

    sda = a.params["sda_net"].strip()
    scl = a.params["scl_net"].strip()
    vcc = a.params["vcc_net"].strip()
    rng = a.params.get("value_range_ohm")
    req_sym = bool(a.params.get("require_symmetric_value", True))
    nl = ctx.netlist

    r_sda = _find_two_pin(nl, ("R",), sda, vcc)
    r_scl = _find_two_pin(nl, ("R",), scl, vcc)
    violations: list[Violation] = []
    if not r_sda:
        violations.append(Violation(net=sda, expected=f"SDA({sda}) 经上拉电阻接 {vcc}", actual="缺失上拉电阻"))
    if not r_scl:
        violations.append(Violation(net=scl, expected=f"SCL({scl}) 经上拉电阻接 {vcc}", actual="缺失上拉电阻"))
    if violations:
        return _fail(a, violations, f"I2C 上拉完整性失败（轨 {vcc}）")

    if rng is not None:
        for label, comp in (("SDA", r_sda[0]), ("SCL", r_scl[0])):
            if not _in_si_range(comp.value, "ohm", rng):
                violations.append(
                    Violation(
                        designator=comp.designator,
                        net=sda if label == "SDA" else scl,
                        expected=f"{label} 上拉阻值在 [{rng[0]:g}, {rng[1]:g}] Ω 内",
                        actual=comp.value or "(空)",
                    )
                )
    if req_sym:
        vs = nominal_si(r_sda[0].value, "ohm")
        vc = nominal_si(r_scl[0].value, "ohm")
        if vs is not None and vc is not None and vs != vc:
            violations.append(
                Violation(
                    designator=f"{r_sda[0].designator}/{r_scl[0].designator}",
                    expected="SDA 与 SCL 上拉阻值应对称一致",
                    actual=f"SDA={r_sda[0].value} vs SCL={r_scl[0].value}",
                )
            )
    ev = f"I2C 双线上拉检查（轨 {vcc}）：SDA={r_sda[0].designator}({r_sda[0].value}), SCL={r_scl[0].designator}({r_scl[0].value})"
    return _fail(a, violations, ev) if violations else _ok(a, ev)


# --------------------------------------------------------------------------
# 111–120: 高级 PCB DFM / 结构干涉 / SI 残桩 / 网表孤立检测
# --------------------------------------------------------------------------


def _midpoint_mil(c1: float, c2: float) -> float:
    """两点坐标的中点；先折半再相加，避免同号大坐标相加溢出为 inf。"""
    return c1 / 2.0 + c2 / 2.0


def _pad_edge_gap_mm(p1, p2) -> float:
    """两焊盘（按可旋转矩形建模）铜边最小净距，单位 mm。"""
    try:
        a1 = float(getattr(p1, "angle_deg", 0.0) or 0.0)
        a2 = float(getattr(p2, "angle_deg", 0.0) or 0.0)
        vals = (
            p1.x_mil, p1.y_mil, p1.width_mil, p1.height_mil, a1,
            p2.x_mil, p2.y_mil, p2.width_mil, p2.height_mil, a2,
        )
        if not all(math.isfinite(float(v)) for v in vals):
            return math.nan
        if p1.width_mil <= 0 or p1.height_mil <= 0 or p2.width_mil <= 0 or p2.height_mil <= 0:
            return math.nan
        dist = rect_rect_distance(
            p1.x_mil, p1.y_mil, p1.width_mil, p1.height_mil, a1,
            p2.x_mil, p2.y_mil, p2.width_mil, p2.height_mil, a2,
        )
    except (TypeError, ValueError, OverflowError):
        return math.nan
    if not math.isfinite(dist):
        return math.nan
    return mil_to_mm(dist)


@evaluator("pcb_solder_mask_bridge_check")
def eval_pcb_solder_mask_bridge_check(a: Assertion, ctx: Context) -> Result:
    """检查密脚 IC 相邻异网贴片焊盘铜边净距是否满足阻焊桥工艺下限（防无绿油桥连锡）。"""
    err = solder_mask_bridge_check_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_gap = float(a.params["min_pad_gap_mm"])
    des_filter = {d.strip() for d in a.params["designators"]} if "designators" in a.params else None
    min_pins = int(a.params.get("min_pin_count", 6))

    violations: list[Violation] = []
    checked_ics = 0
    unknown = False
    worst_mm = float("inf")
    for des in sorted(board.components):
        if des_filter is not None and des not in des_filter:
            continue
        smd_pads = []
        for p in board.pads_of(des):
            if type(p.layer_id) is not int or p.layer_id <= 0:
                unknown = True
                continue
            if p.layer_id not in (1, 2):
                continue
            if isinstance(p.hole_mil, bool):
                unknown = True
                continue
            try:
                hole = float(p.hole_mil)
            except (TypeError, ValueError, OverflowError):
                unknown = True
                continue
            if not math.isfinite(hole):
                unknown = True
                continue
            if hole < 0:
                unknown = True
                continue
            if hole <= 0:
                smd_pads.append(p)
        if len(smd_pads) < min_pins:
            continue
        checked_ics += 1
        for i in range(len(smd_pads)):
            for j in range(i + 1, len(smd_pads)):
                p1, p2 = smd_pads[i], smd_pads[j]
                if p1.layer_id != p2.layer_id:
                    continue
                if p1.net and p1.net == p2.net:
                    continue
                gap = _pad_edge_gap_mm(p1, p2)
                if not math.isfinite(gap):
                    unknown = True
                    continue
                if gap < worst_mm:
                    worst_mm = gap
                if gap + 1e-6 < min_gap:
                    violations.append(
                        Violation(
                            designator=des,
                            pin=f"{p1.pin}/{p2.pin}",
                            net=f"{p1.net or '?'}/{p2.net or '?'}",
                            expected=f"相邻异网焊盘铜边净距 >= {min_gap:g} mm（确保阻焊桥成型）",
                            actual=f"{gap:.4f} mm",
                            detail="焊盘间隙低于阻焊桥工艺下限，回流焊易连锡桥接",
                            pcb_x_mm=f"{mil_to_mm(_midpoint_mil(p1.x_mil, p2.x_mil)):.4f}",
                            pcb_y_mm=f"{mil_to_mm(_midpoint_mil(p1.y_mil, p2.y_mil)):.4f}",
                        )
                    )
    if checked_ics == 0:
        return _unverifiable(a, f"未找到焊盘数 >= {min_pins} 的贴片多脚器件")
    if not math.isfinite(worst_mm):
        return _unverifiable(
            a, f"核对 {checked_ics} 颗密脚器件，但没有可比较的同层异网焊盘对"
        )
    worst_s = f"{worst_mm:.4f} mm"
    ev = f"阻焊桥检查：核对 {checked_ics} 颗密脚器件，实测最小异网焊盘间隙 {worst_s}，要求 >= {min_gap:g} mm"
    if violations:
        return _fail(a, violations[:20], ev)
    if unknown:
        return _unverifiable(a, ev + "；存在几何数据不完整的焊盘，未能全部核对")
    return _ok(a, ev)


@evaluator("pcb_bga_escape_via_pitch")
def eval_pcb_bga_escape_via_pitch(a: Assertion, ctx: Context) -> Result:
    """检查指定 BGA/QFN 器件区域内扇出过孔的最小中心距、最大孔径与最大外径。"""
    err = bga_escape_via_pitch_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    des = a.params["designator"].strip()
    min_pitch = float(a.params["min_via_pitch_mm"])
    max_hole = float(a.params["max_hole_mm"]) if "max_hole_mm" in a.params else None
    max_dia = float(a.params["max_diameter_mm"]) if "max_diameter_mm" in a.params else None
    margin_mil = float(a.params.get("margin_mm", 2.0)) / MIL_TO_MM
    if not math.isfinite(margin_mil) or margin_mil < 0:
        return _error(a, "margin_mm 换算为 mil 后超出可计算范围")

    pads = board.pads_of(des)
    if not pads:
        return _fail(a, [Violation(designator=des, expected="目标 BGA/QFN 器件存在于 PCB", actual="未找到焊盘")], f"PCB 未找到 {des}")
    try:
        pad_geom_ok = all(
            all(math.isfinite(float(v)) for v in (p.x_mil, p.y_mil, p.width_mil, p.height_mil))
            and p.width_mil > 0 and p.height_mil > 0
            for p in pads
        )
    except (TypeError, ValueError, OverflowError):
        pad_geom_ok = False
    if not pad_geom_ok:
        return _unverifiable(a, f"{des} 焊盘几何数据不完整或无效，无法确定扇出区域")

    x0 = min(p.x_mil - p.width_mil / 2.0 for p in pads) - margin_mil
    x1 = max(p.x_mil + p.width_mil / 2.0 for p in pads) + margin_mil
    y0 = min(p.y_mil - p.height_mil / 2.0 for p in pads) - margin_mil
    y1 = max(p.y_mil + p.height_mil / 2.0 for p in pads) + margin_mil
    if not all(math.isfinite(float(v)) for v in (x0, x1, y0, y1)):
        return _unverifiable(a, f"{des} 扇出区域边界计算溢出，无法核对过孔")

    area_vias = []
    uncertain = False
    for v in board.vias:
        if not v.source_position_known:
            uncertain = True
            continue
        try:
            vx, vy = float(v.x_mil), float(v.y_mil)
        except (TypeError, ValueError, OverflowError):
            uncertain = True
            continue
        if not (math.isfinite(vx) and math.isfinite(vy)):
            uncertain = True
            continue
        if x0 <= vx <= x1 and y0 <= vy <= y1:
            area_vias.append(v)
    if not area_vias:
        suffix = "；存在坐标未知或非有限的过孔，区域归属未知" if uncertain else ""
        return _unverifiable(a, f"{des} 扇出区域内未发现任何过孔" + suffix)

    violations: list[Violation] = []
    for v in area_vias:
        if max_hole is not None:
            try:
                hole_mm = mil_to_mm(float(v.hole_mil))
            except (TypeError, ValueError, OverflowError):
                hole_mm = math.nan
            if not math.isfinite(hole_mm) or hole_mm < 0:
                uncertain = True
            elif hole_mm > max_hole + 1e-6:
                violations.append(
                    Violation(
                        designator=des,
                        net=v.net,
                        expected=f"扇出过孔钻孔 <= {max_hole:g} mm",
                        actual=f"{hole_mm:.4f} mm ({v.record_id or '?'})",
                        pcb_x_mm=f"{mil_to_mm(v.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(v.y_mil):.4f}",
                    )
                )
        if max_dia is not None:
            try:
                dia_mm = mil_to_mm(float(v.diameter_mil))
            except (TypeError, ValueError, OverflowError):
                dia_mm = math.nan
            if not math.isfinite(dia_mm) or dia_mm < 0:
                uncertain = True
            elif dia_mm > max_dia + 1e-6:
                violations.append(
                    Violation(
                        designator=des,
                        net=v.net,
                        expected=f"扇出过孔外径 <= {max_dia:g} mm",
                        actual=f"{dia_mm:.4f} mm ({v.record_id or '?'})",
                        pcb_x_mm=f"{mil_to_mm(v.x_mil):.4f}",
                        pcb_y_mm=f"{mil_to_mm(v.y_mil):.4f}",
                    )
                )

    min_seen = float("inf")
    for i in range(len(area_vias)):
        for j in range(i + 1, len(area_vias)):
            v1, v2 = area_vias[i], area_vias[j]
            try:
                dx, dy = float(v1.x_mil - v2.x_mil), float(v1.y_mil - v2.y_mil)
                raw_d = math.hypot(dx, dy)
                d_mm = mil_to_mm(raw_d) if math.isfinite(raw_d) else math.nan
            except (TypeError, ValueError, OverflowError):
                d_mm = math.nan
            if not math.isfinite(d_mm):
                uncertain = True
                continue
            min_seen = min(min_seen, d_mm)
            if d_mm + 1e-6 < min_pitch:
                violations.append(
                    Violation(
                        designator=des,
                        net=f"{v1.net}/{v2.net}",
                        expected=f"扇出过孔中心距 >= {min_pitch:g} mm",
                        actual=f"{d_mm:.4f} mm",
                        detail=f"过孔 {v1.record_id or '?'} 与 {v2.record_id or '?'} 间距过密",
                        pcb_x_mm=f"{mil_to_mm(_midpoint_mil(v1.x_mil, v2.x_mil)):.4f}",
                        pcb_y_mm=f"{mil_to_mm(_midpoint_mil(v1.y_mil, v2.y_mil)):.4f}",
                    )
                )

    seen_s = f"{min_seen:.4f} mm" if math.isfinite(min_seen) else "单过孔"
    ev = f"BGA/QFN 扇出过孔检查（{des}，区域内 {len(area_vias)} 个过孔）：最小中心距 {seen_s}，要求 >= {min_pitch:g} mm"
    if violations:
        return _fail(a, violations[:20], ev)
    if uncertain:
        return _unverifiable(a, ev + "；存在几何数据不完整或数值溢出的焊盘/过孔，未能全部核对")
    return _ok(a, ev)


def _point_to_rect_mm(x_mm: float, y_mm: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx = max(x0 - x_mm, 0.0, x_mm - x1)
    dy = max(y0 - y_mm, 0.0, y_mm - y1)
    return math.hypot(dx, dy)


@evaluator("pcb_slot_and_board_cutout_clearance")
def eval_pcb_slot_and_board_cutout_clearance(a: Assertion, ctx: Context) -> Result:
    """检查板内开槽/异形铣槽区距周边铜图元（焊盘/过孔/走线/铜圆弧）的最小安全铣槽净距。"""
    err = slot_and_board_cutout_clearance_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_clr = float(a.params["min_clearance_mm"])
    cutouts = a.params["cutouts"]
    violations: list[Violation] = []
    worst_mm = float("inf")
    checked_entities = 0
    unknown = False

    for idx, c in enumerate(cutouts):
        cname = str(c.get("name") or f"cutout-{idx + 1}")
        x0, y0 = float(c["x_min_mm"]), float(c["y_min_mm"])
        x1, y1 = float(c["x_max_mm"]), float(c["y_max_mm"])

        cut_cx_mil = (x0 / 2.0 + x1 / 2.0) / MIL_TO_MM
        cut_cy_mil = (y0 / 2.0 + y1 / 2.0) / MIL_TO_MM
        cut_w_mil = (x1 - x0) / MIL_TO_MM
        cut_h_mil = (y1 - y0) / MIL_TO_MM
        cut_rect_ok = _finite_nums(cut_cx_mil, cut_cy_mil, cut_w_mil, cut_h_mil)
        for pad in board.pads:
            if not cut_rect_ok:
                unknown = True
                continue
            p_ang = _pad_angle_deg(pad)
            if p_ang is None or not (
                _finite_nums(pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, p_ang)
                and pad.width_mil >= 0
                and pad.height_mil >= 0
            ):
                unknown = True
                continue
            px, py = mil_to_mm(pad.x_mil), mil_to_mm(pad.y_mil)
            # 旋转焊盘矩形与开槽矩形的精确铜边距离，避免外接圆近似把细长/斜放焊盘距离低估成假违规
            d_mil = rect_rect_distance(
                pad.x_mil, pad.y_mil, pad.width_mil, pad.height_mil, p_ang,
                cut_cx_mil, cut_cy_mil, cut_w_mil, cut_h_mil, 0.0,
            )
            if not math.isfinite(d_mil):
                unknown = True
                continue
            gap = max(0.0, mil_to_mm(d_mil))
            if not math.isfinite(gap):
                unknown = True
                continue
            checked_entities += 1
            worst_mm = min(worst_mm, gap)
            if gap + 1e-6 < min_clr:
                violations.append(
                    Violation(
                        designator=pad.designator,
                        pin=pad.pin,
                        net=pad.net,
                        expected=f"距板内开槽 {cname} 最小铜边净距 >= {min_clr:g} mm",
                        actual=f"{gap:.4f} mm",
                        pcb_x_mm=f"{px:.4f}",
                        pcb_y_mm=f"{py:.4f}",
                    )
                )
        for via in board.vias:
            if not via.source_position_known:
                unknown = True
                continue
            if not _finite_nums(
                via.x_mil, via.y_mil, via.diameter_mil
            ) or via.diameter_mil < 0:
                unknown = True
                continue
            vx, vy = mil_to_mm(via.x_mil), mil_to_mm(via.y_mil)
            r_mm = mil_to_mm(via.diameter_mil / 2.0)
            raw_gap = _point_to_rect_mm(vx, vy, x0, y0, x1, y1) - r_mm
            if not (math.isfinite(raw_gap) and math.isfinite(r_mm)):
                unknown = True
                continue
            checked_entities += 1
            gap = max(0.0, raw_gap)
            worst_mm = min(worst_mm, gap)
            if gap + 1e-6 < min_clr:
                violations.append(
                    Violation(
                        net=via.net,
                        expected=f"过孔距开槽 {cname} >= {min_clr:g} mm",
                        actual=f"{gap:.4f} mm ({via.record_id or '?'})",
                        pcb_x_mm=f"{vx:.4f}",
                        pcb_y_mm=f"{vy:.4f}",
                    )
                )
        rect_edges = [
            (x0 / MIL_TO_MM, y0 / MIL_TO_MM, x1 / MIL_TO_MM, y0 / MIL_TO_MM),
            (x1 / MIL_TO_MM, y0 / MIL_TO_MM, x1 / MIL_TO_MM, y1 / MIL_TO_MM),
            (x1 / MIL_TO_MM, y1 / MIL_TO_MM, x0 / MIL_TO_MM, y1 / MIL_TO_MM),
            (x0 / MIL_TO_MM, y1 / MIL_TO_MM, x0 / MIL_TO_MM, y0 / MIL_TO_MM),
        ]
        from .evidence.connectivity import segment_to_segment

        rect_edges_ok = all(math.isfinite(v) for e in rect_edges for v in e)
        if not rect_edges_ok:
            unknown = True

        for tr in board.tracks:
            if not tr.source_geometry_known:
                unknown = True
                continue
            if not (
                _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil)
                and tr.width_mil > 0
            ):
                unknown = True
                continue
            inside = (
                x0 <= mil_to_mm(tr.x1) <= x1 and y0 <= mil_to_mm(tr.y1) <= y1
            ) or (
                x0 <= mil_to_mm(tr.x2) <= x1 and y0 <= mil_to_mm(tr.y2) <= y1
            )
            if inside:
                gap = 0.0
            elif not rect_edges_ok:
                unknown = True
                continue
            else:
                edge_dists = [segment_to_segment(tr.x1, tr.y1, tr.x2, tr.y2, *e) for e in rect_edges]
                if not all(math.isfinite(d) for d in edge_dists):
                    unknown = True
                    continue
                d_mil = min(edge_dists)
                raw_gap = mil_to_mm(d_mil - tr.width_mil / 2.0)
                if not math.isfinite(raw_gap):
                    unknown = True
                    continue
                gap = max(0.0, raw_gap)
            checked_entities += 1
            worst_mm = min(worst_mm, gap)
            if gap + 1e-6 < min_clr:
                violations.append(
                    Violation(
                        net=tr.net,
                        expected=f"走线距开槽 {cname} >= {min_clr:g} mm",
                        actual=f"{gap:.4f} mm ({tr.record_id or '?'})",
                        pcb_x_mm=f"{mil_to_mm(tr.x1 / 2.0 + tr.x2 / 2.0):.4f}",
                        pcb_y_mm=f"{mil_to_mm(tr.y1 / 2.0 + tr.y2 / 2.0):.4f}",
                    )
                )

        for arc in getattr(board, "arcs", []) or []:
            if not getattr(arc, "source_geometry_known", True) or not _finite_nums(
                arc.x1, arc.y1, arc.x2, arc.y2, arc.angle_deg, arc.width_mil
            ) or arc.width_mil <= 0:
                unknown = True
                continue
            segs = list(sample_arc_segments(arc))
            if not segs or any(not _finite_nums(sx1, sy1, sx2, sy2) for sx1, sy1, sx2, sy2 in segs):
                unknown = True
                continue
            arc_gap = math.inf
            for sx1, sy1, sx2, sy2 in segs:
                s_inside = (
                    x0 <= mil_to_mm(sx1) <= x1 and y0 <= mil_to_mm(sy1) <= y1
                ) or (
                    x0 <= mil_to_mm(sx2) <= x1 and y0 <= mil_to_mm(sy2) <= y1
                )
                if s_inside:
                    arc_gap = 0.0
                    break
                if not rect_edges_ok:
                    arc_gap = math.nan
                    break
                edge_dists = [segment_to_segment(sx1, sy1, sx2, sy2, *e) for e in rect_edges]
                if not all(math.isfinite(d) for d in edge_dists):
                    arc_gap = math.nan
                    break
                d_seg = min(edge_dists)
                raw_g = mil_to_mm(d_seg - arc.width_mil / 2.0)
                if not math.isfinite(raw_g):
                    arc_gap = math.nan
                    break
                arc_gap = min(arc_gap, max(0.0, raw_g))
            if not math.isfinite(arc_gap):
                unknown = True
                continue
            checked_entities += 1
            worst_mm = min(worst_mm, arc_gap)
            if arc_gap + 1e-6 < min_clr:
                violations.append(
                    Violation(
                        net=arc.net,
                        expected=f"铜圆弧距开槽 {cname} >= {min_clr:g} mm",
                        actual=f"{arc_gap:.4f} mm ({arc.record_id or '?'})",
                        pcb_x_mm=f"{mil_to_mm(arc.x1):.4f}",
                        pcb_y_mm=f"{mil_to_mm(arc.y1):.4f}",
                    )
                )

    worst_s = f"{worst_mm:.4f} mm" if math.isfinite(worst_mm) else "无图元"
    ev = f"板内开槽安全铜距检查（{len(cutouts)} 处开槽）：实测最小净距 {worst_s}，要求 >= {min_clr:g} mm"
    if violations:
        return _fail(a, violations[:20], ev)
    if checked_entities == 0:
        note = ev + "；PCB 中没有可用于核对铜距的焊盘/过孔/走线"
        if unknown:
            note += "；存在几何数据不完整或非法的铜图元，未能核对"
        return _unverifiable(a, note)
    if unknown:
        return _unverifiable(a, ev + "；存在几何数据不完整的铜图元，未能全部核对")
    return _ok(a, ev)


@evaluator("pcb_component_height_zone")
def eval_pcb_component_height_zone(a: Assertion, ctx: Context) -> Result:
    """结合器件高度表检查结构限高区内是否存在超限器件（防外壳/屏幕干涉）。"""
    err = component_height_zone_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    zones = a.params["zones"]
    heights = {k.strip(): float(v) for k, v in a.params["heights_mm"].items()}
    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    checked = 0

    for idx, z in enumerate(zones):
        zname = str(z.get("name") or f"height-zone-{idx + 1}")
        x0, y0 = float(z["x_min_mm"]), float(z["y_min_mm"])
        x1, y1 = float(z["x_max_mm"]), float(z["y_max_mm"])
        max_h = float(z["max_height_mm"])
        side_req = str(z.get("side") or "").strip().upper()
        for des, comp in sorted(board.components.items()):
            if side_req and comp.side != side_req:
                continue
            if not _finite_nums(comp.x_mil, comp.y_mil):
                uncertain_geom.append(f"器件 {des} 坐标非有限或不是数值，无法核对限高区")
                continue
            if not (x0 <= comp.x_mm <= x1 and y0 <= comp.y_mm <= y1):
                continue
            if des not in heights:
                uncertain_geom.append(f"器件 {des} 位于限高区 {zname} 但缺少高度数据")
                continue
            checked += 1
            h = heights[des]
            if h > max_h + 1e-6:
                violations.append(
                    Violation(
                        designator=des,
                        expected=f"限高区 {zname} 器件高度 <= {max_h:g} mm",
                        actual=f"{h:g} mm（面={comp.side}）",
                        detail="器件超限高区，存在与外壳/散热器/屏幕结构干涉风险",
                        pcb_x_mm=f"{comp.x_mm:.4f}",
                        pcb_y_mm=f"{comp.y_mm:.4f}",
                    )
                )

    ev = f"结构限高区检查（{len(zones)} 个区域，核对 {checked} 颗器件）：超限 {len(violations)} 颗"
    if violations:
        return _fail(a, violations, ev)
    if checked == 0:
        note = ev + "；限高区/高度表中没有可核对的器件"
        if uncertain_geom:
            note += "；待复核：" + "；".join(uncertain_geom[:6])
        return _unverifiable(a, note)
    if uncertain_geom:
        return _unverifiable(a, ev + "；待复核：" + "；".join(uncertain_geom[:6]))
    return _ok(a, ev)


@evaluator("pcb_antenna_and_crystal_guard")
def eval_pcb_antenna_and_crystal_guard(a: Assertion, ctx: Context) -> Result:
    """检查晶振/天线/RF 器件正下方（含外扩边距）的目标铜层是否混入非豁免走线。"""
    err = antenna_and_crystal_guard_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    targets = [d.strip() for d in a.params["designators"]]
    margin_mil = float(a.params.get("margin_mm", 0.5)) / MIL_TO_MM
    if not math.isfinite(margin_mil) or margin_mil < 0:
        return _error(a, "margin_mm 换算为 mil 后超出可计算范围")
    layer_filter = set(a.params.get("layer_ids") or [])
    exempt_nets = {n.strip() for n in a.params.get("exempt_nets", ["GND"])}

    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    guarded = 0
    unknown_track_geometry = False
    for des in targets:
        pads = board.pads_of(des)
        if not pads:
            violations.append(Violation(designator=des, expected="目标晶振/天线器件存在于 PCB", actual="未找到焊盘"))
            continue
        if any(
            not _finite_nums(p.x_mil, p.y_mil, p.width_mil, p.height_mil)
            or p.width_mil < 0 or p.height_mil < 0
            for p in pads
        ):
            uncertain_geom.append(f"器件 {des} 焊盘几何非有限或为负，无法确定隔离区")
            continue
        own_nets = {p.net for p in pads if p.net} | exempt_nets
        x0 = min(p.x_mil - p.width_mil / 2.0 for p in pads) - margin_mil
        x1 = max(p.x_mil + p.width_mil / 2.0 for p in pads) + margin_mil
        y0 = min(p.y_mil - p.height_mil / 2.0 for p in pads) - margin_mil
        y1 = max(p.y_mil + p.height_mil / 2.0 for p in pads) + margin_mil
        if not _finite_nums(x0, x1, y0, y1):
            uncertain_geom.append(f"器件 {des} 隔离区边界计算溢出，无法核对下方走线")
            continue
        guarded += 1

        def _seg_hits_box(
            sx1: float, sy1: float, sx2: float, sy2: float,
            x0: float = x0, x1: float = x1, y0: float = y0, y1: float = y1,
        ) -> bool | None:
            if (x0 <= sx1 <= x1 and y0 <= sy1 <= y1) or (x0 <= sx2 <= x1 and y0 <= sy2 <= y1):
                return True
            mx, my = sx1 / 2.0 + sx2 / 2.0, sy1 / 2.0 + sy2 / 2.0
            if x0 <= mx <= x1 and y0 <= my <= y1:
                return True
            from .evidence.connectivity import segment_to_segment

            unknown = False
            for e in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
                d = segment_to_segment(sx1, sy1, sx2, sy2, *e)
                if not math.isfinite(d):
                    unknown = True
                    continue
                if d <= 1e-6:
                    return True
            return None if unknown else False

        for tr in board.tracks:
            if (
                not (tr.source_layer_known and tr.source_geometry_known)
                or type(tr.layer_id) is not int
                or tr.layer_id <= 0
            ):
                unknown_track_geometry = True
                continue
            if not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil) or tr.width_mil < 0:
                unknown_track_geometry = True
                continue
            if layer_filter and tr.layer_id not in layer_filter:
                continue
            if tr.net in own_nets:
                continue
            hit = _seg_hits_box(tr.x1, tr.y1, tr.x2, tr.y2)
            if hit is None:
                unknown_track_geometry = True
                continue
            if hit:
                violations.append(
                    Violation(
                        designator=des,
                        net=tr.net,
                        expected=f"{des} 下方隔离区禁止非豁免网络走线穿越",
                        actual=f"铜层 {tr.layer_id} 走线 {tr.record_id or '?'}（网络 {tr.net}）穿越隔离区",
                        detail="数字/干扰信号线穿越晶振或天线下方易引发停振或 EMI 超标",
                        pcb_x_mm=f"{mil_to_mm(tr.x1 / 2.0 + tr.x2 / 2.0):.4f}",
                        pcb_y_mm=f"{mil_to_mm(tr.y1 / 2.0 + tr.y2 / 2.0):.4f}",
                    )
                )

        for arc in getattr(board, "arcs", []):
            if (
                not (
                    getattr(arc, "source_layer_known", True)
                    and getattr(arc, "source_geometry_known", True)
                )
                or type(arc.layer_id) is not int
                or arc.layer_id <= 0
            ):
                unknown_track_geometry = True
                continue
            if not _finite_nums(
                arc.x1, arc.y1, arc.x2, arc.y2, arc.width_mil, arc.angle_deg
            ) or arc.width_mil < 0:
                unknown_track_geometry = True
                continue
            if layer_filter and arc.layer_id not in layer_filter:
                continue
            if arc.net in own_nets:
                continue
            segs = list(sample_arc_segments(arc))
            if not segs or not _finite_nums(*(v for seg in segs for v in seg)):
                unknown_track_geometry = True
                continue
            arc_hit = False
            arc_unknown = False
            for sx1, sy1, sx2, sy2 in segs:
                hit = _seg_hits_box(sx1, sy1, sx2, sy2)
                if hit is None:
                    arc_unknown = True
                    break
                if hit:
                    arc_hit = True
                    break
            if arc_unknown:
                unknown_track_geometry = True
                continue
            if arc_hit:
                violations.append(
                    Violation(
                        designator=des,
                        net=arc.net,
                        expected=f"{des} 下方隔离区禁止非豁免网络走线穿越",
                        actual=f"铜层 {arc.layer_id} 圆弧走线 {arc.record_id or '?'}（网络 {arc.net}）穿越隔离区",
                        detail="数字/干扰信号弧线穿越晶振或天线下方易引发停振或 EMI 超标",
                        pcb_x_mm=f"{mil_to_mm(arc.x1 / 2.0 + arc.x2 / 2.0):.4f}",
                        pcb_y_mm=f"{mil_to_mm(arc.y1 / 2.0 + arc.y2 / 2.0):.4f}",
                    )
                )

        for rec in getattr(board, "unmodeled_copper", []) or []:
            if not isinstance(rec, dict):
                unknown_track_geometry = True
                continue
            if rec.get("type") != "ARC" or rec.get("modeled_arc"):
                continue
            if rec.get("net") in own_nets:
                continue
            lid = rec.get("layer_id")
            if layer_filter and type(lid) is int and lid > 0 and lid not in layer_filter:
                continue
            unknown_track_geometry = True

    ev = f"晶振/天线下方隔离区检查（{guarded} 颗器件）：发现 {len(violations)} 处无关走线穿越"
    if violations:
        return _fail(a, violations[:20], ev)
    if unknown_track_geometry or uncertain_geom:
        details = []
        if unknown_track_geometry:
            details.append("存在层/几何信息未知或非有限的走线")
        details.extend(uncertain_geom[:6])
        return _unverifiable(a, ev + "；" + "；".join(details) + "，未能全部核对")
    return _ok(a, ev)


@evaluator("pcb_stub_trace_max_length")
def eval_pcb_stub_trace_max_length(a: Assertion, ctx: Context) -> Result:
    """检查高速网络中悬空未端接分叉残桩（T-stub）的最大长度。"""
    err = stub_trace_max_length_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    nets = [n.strip() for n in a.params["nets"]]
    max_stub = float(a.params["max_stub_mm"])
    layer_filter = set(a.params.get("layer_ids") or [])
    snap_mil = 2.0  # 端点归并容差（~0.05mm）

    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    worst_mm = 0.0
    evaluated_nets: list[str] = []
    nets_without_tracks: list[str] = []
    for net in nets:
        raw_trs = board.tracks_of(net)
        net_unknown = False
        trs = []
        for tr in raw_trs:
            if not (tr.source_geometry_known and tr.source_layer_known):
                net_unknown = True
                continue
            if type(tr.layer_id) is not int or tr.layer_id <= 0:
                net_unknown = True
                continue
            if layer_filter and tr.layer_id not in layer_filter:
                continue
            if not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2, tr.width_mil) or tr.width_mil < 0:
                net_unknown = True
                continue
            if not _finite_nums(tr.length_mil):
                net_unknown = True
                continue
            trs.append(tr)
        if net_unknown:
            uncertain_geom.append(f"网络 {net} 含层/几何/长度未知或非有限的走线，无法判定残桩")
            continue
        if not trs:
            nets_without_tracks.append(net)
            continue
        pads = [p for p in board.pads if p.net == net]
        if any(
            type(p.layer_id) is not int
            or p.layer_id <= 0
            or not _finite_nums(p.x_mil, p.y_mil, p.width_mil, p.height_mil, p.hole_mil, p.radius_mil)
            or p.width_mil < 0 or p.height_mil < 0 or p.hole_mil < 0
            for p in pads
        ):
            uncertain_geom.append(f"网络 {net} 存在几何非有限或外接圆溢出的焊盘，无法确认走线端接关系")
            continue
        vias = board.vias_of(net)
        if any(not v.source_position_known for v in vias):
            uncertain_geom.append(f"网络 {net} 存在位置未知的过孔，无法确认走线端接关系")
            continue
        if any(
            not _finite_nums(v.x_mil, v.y_mil, v.diameter_mil)
            or v.diameter_mil < 0
            for v in vias
        ):
            uncertain_geom.append(f"网络 {net} 存在几何非有限的过孔，无法确认走线端接关系")
            continue
        via_layers = load_via_layers(board)
        via_contacts = []
        contact_unknown = False
        for v in vias:
            contacts = via_layers.contact_layers(v)
            if contacts is None:
                contact_unknown = True
                break
            via_contacts.append((v, contacts))
        if contact_unknown:
            uncertain_geom.append(f"网络 {net} 存在无法解析可接触铜层的过孔，无法确认走线端接关系")
            continue
        evaluated_nets.append(net)

        def _is_terminated(
            x: float, y: float, lid: int, *, pads: list = pads, via_contacts: list = via_contacts
        ) -> tuple[bool, bool]:
            overflow = False
            for p in pads:
                if not (p.layer_id == 12 or p.hole_mil > 0 or p.layer_id == lid):
                    continue
                dx = p.x_mil - x
                dy = p.y_mil - y
                lim = p.radius_mil + snap_mil
                if not _finite_nums(dx, dy, lim):
                    overflow = True
                    continue
                d = math.hypot(dx, dy)
                if not _finite_nums(d):
                    overflow = True
                    continue
                if d <= lim:
                    return True, False
            for v, contacts in via_contacts:
                if lid not in contacts:
                    continue
                dx = v.x_mil - x
                dy = v.y_mil - y
                lim = v.diameter_mil / 2.0 + snap_mil
                if not _finite_nums(dx, dy, lim):
                    overflow = True
                    continue
                d = math.hypot(dx, dy)
                if not _finite_nums(d):
                    overflow = True
                    continue
                if d <= lim:
                    return True, False
            return False, overflow

        # 统计每个走线端点的连接度：若一段走线一端悬空（既不接焊盘/过孔，也不连其他走线），即为未端接残桩
        for i, tr in enumerate(trs):
            for ex, ey in ((tr.x1, tr.y1), (tr.x2, tr.y2)):
                is_term, term_overflow = _is_terminated(ex, ey, tr.layer_id)
                if is_term:
                    continue
                connected_other = False
                seg_overflow = False
                for j, o in enumerate(trs):
                    if i == j or o.layer_id != tr.layer_id:
                        continue
                    d = point_to_segment(ex, ey, o.x1, o.y1, o.x2, o.y2)
                    tol = max(tr.width_mil, o.width_mil) / 2.0 + snap_mil
                    if not _finite_nums(d, tol):
                        seg_overflow = True
                        continue
                    if d <= tol:
                        connected_other = True
                        break
                if not connected_other:
                    if term_overflow or seg_overflow:
                        uncertain_geom.append(
                            f"网络 {net} 走线 {tr.record_id or '?'} 端点距离溢出，无法确认是否悬空残桩"
                        )
                        continue
                    stub_mm = mil_to_mm(tr.length_mil)
                    if not math.isfinite(stub_mm):
                        uncertain_geom.append(f"网络 {net} 走线 {tr.record_id or '?'} 残桩长度无法计算")
                        continue
                    worst_mm = max(worst_mm, stub_mm)
                    if stub_mm > max_stub + 1e-6:
                        violations.append(
                            Violation(
                                net=net,
                                expected=f"高速网络 {net} 未端接残桩长度 <= {max_stub:g} mm",
                                actual=f"{stub_mm:.4f} mm（走线 {tr.record_id or '?'}，铜层 {tr.layer_id}）",
                                detail="悬空残桩（Open Stub）会在高频下产生强烈信号反射",
                                pcb_x_mm=f"{mil_to_mm(ex):.4f}",
                                pcb_y_mm=f"{mil_to_mm(ey):.4f}",
                            )
                        )

    ev = f"高速走线残桩检查（网络 {nets}）：实测最长悬空残桩 {worst_mm:.4f} mm，上限 {max_stub:g} mm"
    if violations:
        return _fail(a, violations[:20], ev)
    if not evaluated_nets:
        if uncertain_geom:
            return _unverifiable(a, ev + "；" + "；".join(uncertain_geom[:6]))
        return _unverifiable(a, ev + "；目标网络均无可用走线数据")
    if uncertain_geom:
        return _unverifiable(a, ev + "；" + "；".join(uncertain_geom[:6]))
    if nets_without_tracks:
        return _unverifiable(a, ev + f"；网络 {nets_without_tracks} 缺少走线数据，未能全部核对")
    return _ok(a, ev)


@evaluator("pcb_pad_to_pad_clearance")
def eval_pcb_pad_to_pad_clearance(a: Assertion, ctx: Context) -> Result:
    """检查同面贴片焊盘两两最小铜边净距（通用焊盘防连锡/爬电检查）。"""
    err = pad_to_pad_clearance_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    min_clr = float(a.params["min_clearance_mm"])
    des_filter = {d.strip() for d in a.params["designators"]} if "designators" in a.params else None
    net_filter = {n.strip() for n in a.params["nets"]} if "nets" in a.params else None
    same_exempt = bool(a.params.get("same_net_exempt", True))

    pads = [
        p for p in board.pads
        if (des_filter is None or p.designator in des_filter)
        and (net_filter is None or p.net in net_filter)
    ]
    if len(pads) < 2:
        return _unverifiable(a, f"范围内焊盘仅 {len(pads)} 个，无法两两比对")

    violations: list[Violation] = []
    unknown = False
    worst_mm = float("inf")
    for i in range(len(pads)):
        for j in range(i + 1, len(pads)):
            p1, p2 = pads[i], pads[j]
            if (
                type(p1.layer_id) is not int
                or p1.layer_id <= 0
                or type(p2.layer_id) is not int
                or p2.layer_id <= 0
                or isinstance(p1.hole_mil, bool)
                or isinstance(p2.hole_mil, bool)
            ):
                unknown = True
                continue
            try:
                h1, h2 = float(p1.hole_mil), float(p2.hole_mil)
            except (TypeError, ValueError, OverflowError):
                unknown = True
                continue
            if not (math.isfinite(h1) and math.isfinite(h2)) or h1 < 0 or h2 < 0:
                unknown = True
                continue
            span1 = p1.layer_id == 12 or h1 > 0
            span2 = p2.layer_id == 12 or h2 > 0
            if not span1 and not span2 and p1.layer_id != p2.layer_id:
                continue
            if same_exempt and p1.net and p1.net == p2.net:
                continue
            gap = _pad_edge_gap_mm(p1, p2)
            if not math.isfinite(gap):
                unknown = True
                continue
            worst_mm = min(worst_mm, gap)
            if gap + 1e-6 < min_clr:
                violations.append(
                    Violation(
                        designator=f"{p1.designator}/{p2.designator}",
                        pin=f"{p1.pin}/{p2.pin}",
                        net=f"{p1.net or '?'}/{p2.net or '?'}",
                        expected=f"焊盘铜边最小净距 >= {min_clr:g} mm",
                        actual=f"{gap:.4f} mm",
                        pcb_x_mm=f"{mil_to_mm(_midpoint_mil(p1.x_mil, p2.x_mil)):.4f}",
                        pcb_y_mm=f"{mil_to_mm(_midpoint_mil(p1.y_mil, p2.y_mil)):.4f}",
                    )
                )

    worst_s = f"{worst_mm:.4f} mm" if math.isfinite(worst_mm) else "无"
    ev = f"焊盘间最小净距检查（{len(pads)} 个焊盘）：实测最小净距 {worst_s}，要求 >= {min_clr:g} mm"
    if violations:
        return _fail(a, violations[:20], ev)
    if not math.isfinite(worst_mm):
        return _unverifiable(a, ev + "；没有可比较的同层异网焊盘对")
    if unknown:
        return _unverifiable(a, ev + "；存在几何数据不完整的焊盘，未能全部核对")
    return _ok(a, ev)


@evaluator("pcb_component_rotation_alignment")
def eval_pcb_component_rotation_alignment(a: Assertion, ctx: Context) -> Result:
    """检查贴片器件摆放角度是否符合允许的离散角度集合（如 0°/90°/180°/270° 正交对齐）。"""
    err = component_rotation_alignment_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    allowed = [float(x) % 360.0 for x in a.params.get("allowed_angles_deg", [0, 90, 180, 270])]
    tol = float(a.params.get("tolerance_deg", 0.5))
    des_filter = {d.strip() for d in a.params["designators"]} if "designators" in a.params else None
    prefixes = tuple(p.strip().upper() for p in a.params["prefixes"]) if "prefixes" in a.params else None

    violations: list[Violation] = []
    uncertain_geom: list[str] = []
    checked = 0
    for des, comp in sorted(board.components.items()):
        if des_filter is not None and des not in des_filter:
            continue
        if prefixes is not None and not _matches_prefixes(des, prefixes):
            continue
        if not _finite_nums(comp.x_mil, comp.y_mil):
            uncertain_geom.append(f"器件 {des} 坐标非有限或不是数值，无法核对旋转角")
            continue
        if not _finite_nums(comp.angle):
            uncertain_geom.append(f"器件 {des} 旋转角非有限或不是数值")
            continue
        checked += 1
        ang = float(comp.angle) % 360.0
        ok = any(min(abs(ang - ref), 360.0 - abs(ang - ref)) <= tol + 1e-6 for ref in allowed)
        if not ok:
            violations.append(
                Violation(
                    designator=des,
                    expected=f"器件角度属于 {allowed} ±{tol:g}°",
                    actual=f"{comp.angle:g}°",
                    detail="非标准旋转角度增加 SMT 飞料与人工目检极性失误风险",
                    pcb_x_mm=f"{comp.x_mm:.4f}",
                    pcb_y_mm=f"{comp.y_mm:.4f}",
                )
            )
    if checked == 0:
        if uncertain_geom:
            return _unverifiable(a, "；".join(uncertain_geom[:6]))
        return _unverifiable(a, "未找到符合筛选条件的 PCB 器件")
    ev = f"器件角度对齐检查：核对 {checked} 颗器件，允许角度 {allowed}，违反 {len(violations)} 颗"
    if violations:
        return _fail(a, violations, ev)
    if uncertain_geom:
        return _unverifiable(a, ev + "；" + "；".join(uncertain_geom[:6]))
    return _ok(a, ev)


@evaluator("pcb_layer_copper_usage_balance")
def eval_pcb_layer_copper_usage_balance(a: Assertion, ctx: Context) -> Result:
    """检查多层板对称铜层的走线总长分布对称性（预防层压翘曲变形）。"""
    err = layer_copper_usage_balance_intent_error(a.params)
    if err:
        return _error(a, err)
    board, res = _need_pcb(a, ctx)
    if board is None:
        return res

    max_ratio = float(a.params.get("max_length_ratio", 3.0))
    min_total = float(a.params.get("min_total_length_mm", 5.0))

    tracked_layers = {int(x) for pair in a.params["layer_pairs"] for x in pair}
    len_by_layer: dict[int, float] = {}
    uncertain_geom: list[str] = []
    for tr in board.tracks:
        if not tr.source_layer_known or type(tr.layer_id) is not int or tr.layer_id <= 0:
            uncertain_geom.append(f"走线 {tr.record_id or '?'} 铜层未知或非法，无法统计铜层长度")
            continue
        if tr.layer_id not in tracked_layers:
            continue
        if not tr.source_geometry_known:
            uncertain_geom.append(f"走线 {tr.record_id or '?'} 几何未知，无法统计铜层长度")
            continue
        if not _finite_nums(tr.x1, tr.y1, tr.x2, tr.y2) or not _finite_nums(tr.length_mil):
            uncertain_geom.append(f"走线 {tr.record_id or '?'} 几何非有限，无法统计铜层长度")
            continue
        seg_mm = mil_to_mm(tr.length_mil)
        new_len = len_by_layer.get(tr.layer_id, 0.0) + seg_mm
        if not math.isfinite(seg_mm) or seg_mm < 0 or not math.isfinite(new_len):
            uncertain_geom.append(f"铜层 {tr.layer_id} 走线 {tr.record_id or '?'} 累计长度非有限，无法统计铜层长度")
            continue
        len_by_layer[tr.layer_id] = new_len
    for arc in board.arcs:
        if not arc.source_layer_known or type(arc.layer_id) is not int or arc.layer_id <= 0:
            uncertain_geom.append(f"圆弧 {arc.record_id or '?'} 铜层未知或非法，无法统计铜层长度")
            continue
        if arc.layer_id not in tracked_layers:
            continue
        if not arc.source_geometry_known:
            uncertain_geom.append(f"圆弧 {arc.record_id or '?'} 几何未知，无法统计铜层长度")
            continue
        if not _finite_nums(arc.x1, arc.y1, arc.x2, arc.y2, arc.angle_deg):
            uncertain_geom.append(f"圆弧 {arc.record_id or '?'} 几何非有限，无法统计铜层长度")
            continue
        if not _finite_nums(arc.length_mil):
            uncertain_geom.append(f"圆弧 {arc.record_id or '?'} 长度非有限，无法统计铜层长度")
            continue
        seg_mm = mil_to_mm(arc.length_mil)
        new_len = len_by_layer.get(arc.layer_id, 0.0) + seg_mm
        if not math.isfinite(seg_mm) or seg_mm < 0 or not math.isfinite(new_len):
            uncertain_geom.append(f"铜层 {arc.layer_id} 圆弧 {arc.record_id or '?'} 累计长度非有限，无法统计铜层长度")
            continue
        len_by_layer[arc.layer_id] = new_len

    violations: list[Violation] = []
    notes: list[str] = []
    evaluated_pairs = 0
    for la, lb in a.params["layer_pairs"]:
        la_mm = len_by_layer.get(int(la), 0.0)
        lb_mm = len_by_layer.get(int(lb), 0.0)
        if la_mm + lb_mm < min_total:
            notes.append(f"L{la}/L{lb}: 总长不足 {min_total:g}mm 跳过")
            continue
        evaluated_pairs += 1
        hi = max(la_mm, lb_mm)
        lo = min(la_mm, lb_mm)
        ratio = float("inf") if lo <= 1e-6 else hi / lo
        notes.append(f"L{la}({la_mm:.1f}mm)/L{lb}({lb_mm:.1f}mm)={ratio:.2f}x")
        if ratio > max_ratio + 1e-6:
            violations.append(
                Violation(
                    expected=f"对称铜层 {la} 与 {lb} 走线总长比 <= {max_ratio:g}x",
                    actual=f"层 {la}={la_mm:.2f}mm vs 层 {lb}={lb_mm:.2f}mm（比值 {'∞' if not math.isfinite(ratio) else f'{ratio:.2f}x'}）",
                    detail="对称层铜分布严重失衡会增加压合与回流焊板弯翘曲风险",
                )
            )
    ev = f"对称铜层布线均衡检查：{'; '.join(notes)}"
    if uncertain_geom:
        return _unverifiable(a, ev + "；" + "；".join(uncertain_geom[:6]))
    if violations:
        return _fail(a, violations, ev)
    if evaluated_pairs == 0:
        return _unverifiable(a, ev + "；所有对称层对铜总长均不足阈值，无法比较")
    return _ok(a, ev)


@evaluator("net_single_pin_orphan_check")
def eval_net_single_pin_orphan_check(a: Assertion, ctx: Context) -> Result:
    """检查全网表是否存在仅连接 1 个引脚的孤立命名网络（高概率为网络标号拼写错误导致断连）。"""
    err = net_single_pin_orphan_check_intent_error(a.params)
    if err:
        return _error(a, err)

    exempt_nets = {n.strip() for n in a.params.get("exempt_nets", [])}
    exempt_prefixes = tuple(p.strip().upper() for p in a.params.get("exempt_prefixes", ["NC", "TP", "TEST", "DNP"]))
    nl = ctx.netlist
    members = nl.net_members()
    if not members:
        return _unverifiable(a, "网表中没有可核对的网络")

    violations: list[Violation] = []
    for net, pins in sorted(members.items()):
        if len(pins) != 1:
            continue
        if net in exempt_nets:
            continue
        up = net.upper()
        if any(up.startswith(pf) for pf in exempt_prefixes):
            continue
        des, pin_no = pins[0]
        violations.append(
            Violation(
                designator=des,
                pin=pin_no,
                net=net,
                expected="命名网络至少连接 2 个引脚（或显式豁免单脚测试/未用网络）",
                actual=f"网络 {net} 仅有唯一成员 {des}.{pin_no}",
                detail="单引脚命名网络极常见于网络标签拼写错误（如 SCL/SLC）或漏接对端，ERC 往往不报错",
            )
        )

    ev = f"单引脚孤立命名网络检查：扫描 {len(members)} 个网络，发现 {len(violations)} 个未豁免孤立网络"
    return _fail(a, violations[:30], ev) if violations else _ok(a, ev)
