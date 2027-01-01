"""领域断言模板包：按常见电路模块给出静态候选断言。

设计原则：
- 只做「候选建议」，绝不自动写入 ``assertions.json``；
- 每条候选的 ``source`` 都是待补占位符，必须由工程师补齐意图依据后才可进入断言集；
- 能从网表推断的位号/网络自动填入（``inferred=True``）；其余使用官方规格示例，
  并在 ``needs_input`` 中标出仍需补充的字段；
- 参数结构与 ``assertboard kinds --describe <kind>`` 保持一致。
"""

from __future__ import annotations

import re
from typing import Any

from .assertion import _safe_text
from .llm.prompt import KIND_SPECS

MODULE_NAMES = {
    "mcu_min": "MCU 最小系统",
    "i2c": "I2C 总线",
    "usb_c": "USB Type-C",
    "power": "LDO / Buck 电源",
    "charger": "锂电充电",
    "can_rs485": "CAN / RS-485 总线",
}

MODULE_ORDER = ("mcu_min", "i2c", "usb_c", "power", "charger", "can_rs485")
_MCU_RE = re.compile(r"STM32|CH32|ESP32|ATMEGA|MSP430|GD32|RP2040|NRF5|PIC1|LPC1|SAMD|STM8")


def _norm_net(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _all_nets(ctx: Any) -> list[str]:
    out: list[str] = []
    netlist = getattr(ctx, "netlist", None)
    all_pins = getattr(netlist, "all_pins", None)
    if not callable(all_pins):
        return out
    for item in all_pins():
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            continue
        net = getattr(item[1], "net", None)
        if isinstance(net, str) and net and net not in out:
            out.append(net)
    return sorted(out)


def _find_net(nets: list[str], candidates: tuple[str, ...], *, contains: bool = False) -> str:
    norm_map = {_norm_net(n): n for n in nets}
    # 先做精确名/规范化名匹配，避免包含匹配抢在精确匹配前命中近似网络。
    for cand in candidates:
        if cand in nets:
            return cand
        if _norm_net(cand) in norm_map:
            return norm_map[_norm_net(cand)]
    if not contains:
        return ""
    # 包含匹配按分隔 token 判断（允许 SDA1/SCL1 这类数字后缀），
    # 避免 SCL 误命中 SPI 的 SCLK、SDA 误命中 SDAT 等前缀相同的网络。
    for cand in candidates:
        cnorm = _norm_net(cand)
        pat = re.compile(rf"{re.escape(cnorm)}[0-9]*")
        for n in nets:
            tokens = [t for t in re.split(r"[^A-Z0-9]+", (n or "").upper()) if t]
            if any(t == cnorm or pat.fullmatch(t) for t in tokens):
                return n
    return ""


def _gnd_net(nets: list[str]) -> str:
    exact = _find_net(nets, ("GND", "AGND", "DGND", "PGND", "GNDA", "GNDD", "VSS", "VSSA", "VSSD"))
    if exact:
        return exact
    # 兼容 GND1 / GNDA2 这类带数字后缀的地网络名，仍只接受纯地家族写法，避免误选 GND_SENSE 等信号。
    for n in nets:
        if re.fullmatch(r"(?:[ADP]?GND|VSS[AD]?)[0-9]*", _norm_net(n)):
            return n
    return "GND"


_DEFAULT_RAIL_PREFER = ("3V3", "+3V3", "VCC", "VDD", "5V", "+5V")
_RAIL_FAMILY_ALIASES = (
    "3V3A", "3V3D", "VCCA", "VDDA", "VCC3V3", "VDD3V3", "VCC33", "VDD33", "5VA", "5VD", "VCC5V", "VDD5V",
)


def _rail_net(nets: list[str], prefer: tuple[str, ...] = _DEFAULT_RAIL_PREFER) -> str:
    found = _find_net(nets, prefer)
    if found:
        return found
    if tuple(prefer) == _DEFAULT_RAIL_PREFER:
        found = _find_net(nets, _RAIL_FAMILY_ALIASES)
        if found:
            return found
        for n in nets:
            if re.fullmatch(
                r"(?:\+?(?:3V3|5V)[AD]?|V(?:CC|DD)[AD]?(?:33|3V3))[0-9]*",
                _norm_net(n),
            ):
                return n
    return prefer[0] if prefer else "VCC"


def _components(ctx: Any) -> list[Any]:
    netlist = getattr(ctx, "netlist", None)
    comps = getattr(netlist, "components", None)
    if not isinstance(comps, dict):
        return []
    return sorted(comps.values(), key=lambda c: _safe_text(getattr(c, "designator", "")))


def _component_text(c: Any) -> str:
    return " ".join(
        _safe_text(getattr(c, k, "")) for k in ("designator", "value", "device_name", "supplier_part", "supplier_footprint")
    ).upper()


def _example_params(kind: str) -> dict[str, Any]:
    spec = KIND_SPECS.get(kind) or {}
    example = spec.get("example") or {}
    return dict(example.get("params") or {})


def _candidate(
    module: str,
    index: int,
    kind: str,
    description: str,
    params: dict[str, Any],
    *,
    inferred: bool,
    needs_input: list[str] | None = None,
    note: str = "",
) -> dict[str, Any]:
    spec = KIND_SPECS.get(kind) or {}
    return {
        "id": f"SUG-{module.upper().replace('_', '-')}-{index:02d}",
        "module": module,
        "module_name": MODULE_NAMES.get(module, module),
        "kind": kind,
        "description": description or str(spec.get("summary", "")),
        "params": params,
        "source": "<待补：intent.md 对应条款 / 数据手册依据>",
        "requires_intent": True,
        "inferred": bool(inferred),
        "needs_input": list(needs_input or []),
        "note": note or "候选建议，不自动写入断言集；确认意图依据后再合并",
    }


def detect_modules(ctx: Any) -> list[str]:
    """根据网表器件型号与网络名检测适用的领域模板包。"""
    nets = _all_nets(ctx)
    comps = _components(ctx)
    texts = [_component_text(c) for c in comps]
    found: list[str] = []

    if any(_MCU_RE.search(t) for t in texts):
        found.append("mcu_min")
    if (
        _find_net(nets, ("SDA", "I2C_SDA", "I2C1_SDA"), contains=True)
        or _find_net(nets, ("SCL", "I2C_SCL", "I2C1_SCL"), contains=True)
    ):
        found.append("i2c")
    if (
        (_find_net(nets, ("CC1", "USB_CC1")) and _find_net(nets, ("CC2", "USB_CC2")))
        or any("TYPE-C" in t or "TYPEC" in t or "USB-C" in t for t in texts)
    ):
        found.append("usb_c")
    if any(re.search(r"AMS1117|LM1117|ME6211|XC6206|LM317|TPS7|LDO|LM2596|MP1584|MP2307|TPS54|BUCK", t) for t in texts):
        found.append("power")
    net_tokens = [
        tok
        for n in nets
        for tok in re.split(r"[^A-Z0-9]+", (n or "").upper())
        if tok
    ]
    if any(re.search(r"TP4056|TP5100|IP2312|CN3791|LP4068|BQ2\d+|4056", t) for t in texts) or any(
        re.fullmatch(r"V?BATT?(?:ERY)?[0-9]*", tok) for tok in net_tokens
    ):
        found.append("charger")
    # 按分隔 token 识别 CAN / RS-485 网络，避免 SCAN_EN 之类的普通信号被误判为 CAN 总线。
    if any(
        re.fullmatch(r"CAN[0-9]*[HL]?", tok) or re.fullmatch(r"RS485[0-9]*[AB]?", tok)
        for tok in net_tokens
    ):
        found.append("can_rs485")
    return found


def _mcu_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    comps = _components(ctx)
    mcu = next(
        (c for c in comps if _MCU_RE.search(_component_text(c))),
        None,
    )
    gnd = _gnd_net(nets)
    rail = _rail_net(nets)
    out: list[dict[str, Any]] = []

    # 调试接口：SWD 需 SWDIO+SWCLK 成对，JTAG 需 TCK+TMS 成对；只有半对不能算已推断
    norm_to_net = {}
    for n in nets:
        norm_to_net.setdefault(_norm_net(n), n)
    swdio = [norm_to_net[k] for k in norm_to_net if "SWDIO" in k]
    swclk = [norm_to_net[k] for k in norm_to_net if "SWCLK" in k]
    tck = [norm_to_net[k] for k in norm_to_net if "TCK" in k]
    tms = [norm_to_net[k] for k in norm_to_net if "TMS" in k]
    req_nets = [n for n in nets if any(k in _norm_net(n) for k in ("SWDIO", "SWCLK", "TCK", "TMS"))]
    if not req_nets:
        req_nets = ["SWDIO", "SWCLK", gnd]
    pair_ok = bool((swdio and swclk) or (tck and tms))
    debug_needs: list[str] = []
    if not pair_ok:
        if swdio and not swclk:
            debug_needs.append("SWCLK（已有 SWDIO，缺少时钟线）")
        elif swclk and not swdio:
            debug_needs.append("SWDIO（已有 SWCLK，缺少数据线）")
        if tck and not tms:
            debug_needs.append("TMS（已有 TCK，缺少模式选择线）")
        elif tms and not tck:
            debug_needs.append("TCK（已有 TMS，缺少时钟线）")
        if not debug_needs:
            debug_needs.append("required_nets（未识别到成对的 SWDIO/SWCLK 或 TCK/TMS）")
    params = {"required_nets": req_nets}
    out.append(_candidate(
        "mcu_min", len(out) + 1, "debug_swd_jtag_header_present",
        "MCU 的 SWD/JTAG 调试信号必须引出到调试座或测试点",
        params, inferred=pair_ok,
        needs_input=debug_needs if not pair_ok else [],
    ))

    # 复位与 BOOT
    if mcu is not None:
        rpins = [p for p in mcu.pins.values() if re.search(r"NRST|RESET|RST", p.name or "", re.I)]
        reset_pin = rpins[0].number if rpins else str(_example_params("reset_rc_and_boot_strap").get("reset_pin", "7"))
        boot_pins: list[dict[str, Any]] = []
        for p in mcu.pins.values():
            if re.search(r"BOOT|NBOOT", p.name or "", re.I) and p.net:
                boot_pins.append({"pin": p.number, "target_net": p.net, "via_resistor": False})
        params = {"mcu": mcu.designator, "reset_pin": reset_pin, "vcc_net": rail, "gnd_net": gnd}
        if boot_pins:
            params["boot_pins"] = boot_pins
        inferred = bool(rpins)
        out.append(_candidate(
            "mcu_min", len(out) + 1, "reset_rc_and_boot_strap",
            f"{mcu.designator} 复位脚配置上拉/滤波电容，BOOT 启动脚电平确定",
            params, inferred=inferred,
            needs_input=[] if inferred else ["reset_pin（数据手册复位脚号）", "boot_pins（启动脚配置）"],
        ))
        # 电源去耦：默认取芯片上接入供电网络的第一个引脚号作为待核对占位
        power_pin = next((p.number for p in mcu.pins.values() if p.net == rail), "8")
        out.append(_candidate(
            "mcu_min", len(out) + 1, "decoupling_cap_present",
            f"{mcu.designator} 的电源引脚需配对地去耦电容（100nF 量级）",
            {"designator": mcu.designator, "power_pin": power_pin, "power_net": rail, "gnd_net": gnd},
            inferred=False, needs_input=[f"power_pin（当前占位 {power_pin}，按数据手册电源脚号核对）", "cap_range_f / max_distance_mm"],
        ))
    elif explicit:
        spec = KIND_SPECS["reset_rc_and_boot_strap"]["example"]
        out.append(_candidate(
            "mcu_min", len(out) + 1, "reset_rc_and_boot_strap", spec["description"],
            dict(spec["params"]), inferred=False,
            needs_input=["mcu", "reset_pin", "vcc_net", "gnd_net", "boot_pins"],
        ))
        cap_spec = KIND_SPECS["decoupling_cap_present"]["example"]
        out.append(_candidate(
            "mcu_min", len(out) + 1, "decoupling_cap_present", cap_spec["description"],
            dict(cap_spec["params"]), inferred=False,
            needs_input=["designator", "power_pin", "power_net", "gnd_net", "cap_range_f / max_distance_mm"],
        ))
    return out


def _i2c_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    sda_found = _find_net(nets, ("SDA", "I2C_SDA", "I2C1_SDA"), contains=True)
    scl_found = _find_net(nets, ("SCL", "I2C_SCL", "I2C1_SCL"), contains=True)
    sda = sda_found or "SDA"
    scl = scl_found or "SCL"
    rail = _rail_net(nets)
    inferred = bool(sda_found and scl_found)
    out: list[dict[str, Any]] = [
        _candidate(
            "i2c", 1, "i2c_pullup_bus_integrity",
            f"I2C 总线 {sda} / {scl} 必须经对称上拉电阻接至 {rail}",
            {"sda_net": sda, "scl_net": scl, "vcc_net": rail, "value_range_ohm": [2200, 10000]},
            inferred=inferred,
            needs_input=[] if inferred else ["sda_net", "scl_net", "vcc_net"],
        )
    ]
    if inferred:
        out.append(_candidate(
            "i2c", 2, "pull_resistor_present",
            f"{sda} / {scl} 各经 1k–10kΩ 上拉电阻接至 {rail}",
            {"nets": [sda, scl], "rail_net": rail, "value_range_ohm": [1000, 10000]},
            inferred=True,
        ))
    elif explicit:
        spec = KIND_SPECS["pull_resistor_present"]["example"]
        out.append(_candidate(
            "i2c", 2, "pull_resistor_present", spec["description"], dict(spec["params"]),
            inferred=False, needs_input=["nets", "rail_net"],
        ))
    # 多从机地址唯一性：给出数据结构示例，必须由工程师按数据手册填写
    out.append(_candidate(
        "i2c", len(out) + 1, "i2c_address_unique",
        "同一 I2C 总线上的从机 7 位地址必须唯一（按数据手册填写各地址脚）",
        _example_params("i2c_address_unique"), inferred=False,
        needs_input=["devices（designator / sda_pin / scl_pin / base_address / address_pins）", "low_net", "high_net"],
    ))
    return out


def _usb_diff_nets(nets: list[str]) -> list[str]:
    """识别 USB 差分网络名，避免把 D+ / D- 规范化成单个 D 后误匹配 GND/VDD。"""
    out: list[str] = []
    for n in nets:
        raw = (n or "").strip().upper()
        compact = _norm_net(n)
        tokens = [t for t in re.split(r"[^A-Z0-9]+", raw) if t]
        if (
            raw in ("D+", "D-", "USB+", "USB-")
            or raw.endswith(("_D+", "_D-", "_USB+", "_USB-"))
            or re.search(r"(?:^|[^A-Z0-9])D[+-](?:$|[^A-Z0-9])", raw)
            or re.search(r"(?:^|[^A-Z0-9])D[_-](?:P|N|POS|NEG)(?:$|[^A-Z0-9])", raw)
            or compact.endswith(("USBDP", "USBDM"))
            or any(t in ("DP", "DN", "DM", "DPOS", "DNEG") for t in tokens)
        ):
            out.append(n)
    return out


def _usb_c_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    conn = None
    for c in _components(ctx):
        text = _component_text(c)
        if "TYPE-C" in text or "TYPEC" in text or "USB-C" in text:
            conn = c
            break
    gnd = _gnd_net(nets)
    cc1_found = _find_net(nets, ("CC1", "USB_CC1"))
    cc2_found = _find_net(nets, ("CC2", "USB_CC2"))
    cc1 = cc1_found or "CC1"
    cc2 = cc2_found or "CC2"
    vbus = _find_net(nets, ("VBUS", "USB_VBUS", "5V")) or "VBUS"
    conn_des = conn.designator if conn is not None else "J1"
    cc1_pin = next((p.number for p in (conn.pins.values() if conn else []) if p.net == cc1), "")
    cc2_pin = next((p.number for p in (conn.pins.values() if conn else []) if p.net == cc2), "")
    needs_input: list[str] = []
    if conn is None:
        needs_input.append("connector（未识别到 Type-C 连接器位号）")
    if not cc1_pin:
        cc1_pin = "A5"
        needs_input.append("cc1_pin（按连接器封装/数据手册核对）")
    if not cc2_pin:
        cc2_pin = "B5"
        needs_input.append("cc2_pin（按连接器封装/数据手册核对）")
    inferred = not needs_input
    out = [
        _candidate(
            "usb_c", 1, "usb_cc_and_vbus_protection",
            f"Type-C {conn_des} 的 CC1/CC2 各经独立 5.1kΩ 下拉电阻接地，VBUS 配对地去耦",
            {
                "connector": conn_des, "cc1_pin": cc1_pin, "cc2_pin": cc2_pin,
                "gnd_net": gnd, "vbus_net": vbus, "require_vbus_cap": True,
            },
            inferred=inferred,
            needs_input=needs_input,
        )
    ]
    diff_nets = _usb_diff_nets(nets)
    if diff_nets or explicit:
        out.append(_candidate(
            "usb_c", 2, "esd_tvs_protection_present",
            "USB 差分信号需接至对地 ESD/TVS 保护器件",
            {"nets": diff_nets or ["USB_DP", "USB_DM"], "gnd_net": gnd},
            inferred=bool(diff_nets),
            needs_input=[] if diff_nets else ["nets", "esd_designators"],
        ))
    return out


def _power_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    reg = None
    for c in _components(ctx):
        if re.search(r"AMS1117|LM1117|ME6211|XC6206|LM317|TPS7|LDO|LM2596|MP1584|MP2307|TPS54|BUCK", _component_text(c)):
            reg = c
            break
    gnd = _gnd_net(nets)
    gnd_found = gnd if gnd in nets else None
    vin_found = _find_net(nets, ("VIN", "VBUS", "5V", "+5V", "VIN_5V"))
    vout_found = _find_net(nets, (
        "3V3", "+3V3", "VOUT", "1V8", "5V_OUT",
        "VCC_3V3", "VCC3V3", "VDD33", "3V3A", "3V3D",
    ))
    vin = vin_found or "VBUS"
    vout = vout_found or "3V3"
    if reg is not None:
        needs_input: list[str] = []
        if not vin_found:
            needs_input.append(f"vin_net（未在网表中找到，当前占位 {vin}）")
        if not vout_found:
            needs_input.append(f"vout_net（未在网表中找到，当前占位 {vout}）")
        if not gnd_found:
            needs_input.append(f"gnd_net（未在网表中找到，当前占位 {gnd}）")
        inferred = not needs_input
        needs_input.extend(["vin_cap_range_f / vout_cap_range_f", "en_pin", "max_distance_mm（可选）"])
        params = {"regulator": reg.designator, "vin_net": vin, "vout_net": vout, "gnd_net": gnd}
        return [_candidate(
            "power", 1, "ldo_buck_in_out_caps",
            f"{reg.designator} 的 {vin} 输入与 {vout} 输出均须配对地电容（容值/距离按规格核定）",
            params, inferred=inferred,
            needs_input=needs_input,
        )]
    if not explicit:
        return []
    spec = KIND_SPECS["ldo_buck_in_out_caps"]["example"]
    return [_candidate(
        "power", 1, "ldo_buck_in_out_caps", spec["description"], dict(spec["params"]),
        inferred=False, needs_input=["regulator", "vin_net", "vout_net", "gnd_net"],
    )]


def _charger_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    charger = None
    for c in _components(ctx):
        if re.search(r"TP4056|TP5100|IP2312|CN3791|LP4068|BQ2\d+|4056", _component_text(c)):
            charger = c
            break
    gnd = _gnd_net(nets)
    vin = _find_net(nets, ("VBUS", "VIN", "5V", "+5V")) or "VBUS"
    bat = _find_net(nets, ("BAT", "VBAT", "BATTERY")) or "BAT"
    if charger is not None:
        def _pin_tokens(pin: Any) -> str:
            return _norm_net(getattr(pin, "name", "") or "") + " " + _norm_net(getattr(pin, "net", "") or "")

        prog_pin = next(
            (p.number for p in charger.pins.values() if any(k in _pin_tokens(p) for k in ("PROG", "ISET"))),
            None,
        )
        temp_pin = next(
            (p.number for p in charger.pins.values() if any(k in _pin_tokens(p) for k in ("TEMP", "NTC"))),
            None,
        )
        params: dict[str, Any] = {
            "charger": charger.designator, "vin_net": vin, "bat_net": bat, "gnd_net": gnd,
        }
        needs = ["prog_range_ohm（按目标充电电流核算）"]
        if prog_pin:
            params["prog_pin"] = prog_pin
        else:
            needs.append("prog_pin（数据手册 PROG 引脚号）")
        if temp_pin:
            params["temp_pin"] = temp_pin
        else:
            needs.append("temp_pin（若使用 NTC 则按数据手册填写，否则可省略）")
        return [_candidate(
            "charger", 1, "battery_charger_safety_network",
            f"{charger.designator} 输入/电池去耦、PROG 电阻窗口与 TEMP 防悬空检查",
            params, inferred=bool(prog_pin), needs_input=needs,
        )]
    if not explicit:
        return []
    spec = KIND_SPECS["battery_charger_safety_network"]["example"]
    return [_candidate(
        "charger", 1, "battery_charger_safety_network", spec["description"], dict(spec["params"]),
        inferred=False, needs_input=["charger", "vin_net", "bat_net", "gnd_net"],
    )]


def _can_rs485_candidates(ctx: Any, nets: list[str], explicit: bool) -> list[dict[str, Any]]:
    pairs = (("CANH", "CANL"), ("CAN_H", "CAN_L"), ("RS485A", "RS485B"), ("RS485_A", "RS485_B"))
    norm_map = {_norm_net(n): n for n in nets}
    net_p = net_n = ""
    for p, n in pairs:
        if _norm_net(p) in norm_map and _norm_net(n) in norm_map:
            net_p, net_n = norm_map[_norm_net(p)], norm_map[_norm_net(n)]
            break
    if not net_p:
        for key in sorted(norm_map):
            m_can = re.fullmatch(r"CAN([0-9]+)H", key)
            if m_can and f"CAN{m_can.group(1)}L" in norm_map:
                net_p, net_n = norm_map[key], norm_map[f"CAN{m_can.group(1)}L"]
                break
            m_485 = re.fullmatch(r"RS485([0-9]+)A", key)
            if m_485 and f"RS485{m_485.group(1)}B" in norm_map:
                net_p, net_n = norm_map[key], norm_map[f"RS485{m_485.group(1)}B"]
                break
    if not net_p and not explicit:
        return []
    net_p = net_p or "CAN_H"
    net_n = net_n or "CAN_L"
    inferred = bool(net_p in nets and net_n in nets)
    return [_candidate(
        "can_rs485", 1, "can_rs485_termination_present",
        f"{net_p} 与 {net_n} 之间须跨接 120Ω 终端匹配电阻（或 2×60Ω 分裂终端）",
        {"net_p": net_p, "net_n": net_n, "resistor_range_ohm": [108, 132]},
        inferred=inferred, needs_input=[] if inferred else ["net_p", "net_n"],
    )]


_PACK_BUILDERS = {
    "mcu_min": _mcu_candidates,
    "i2c": _i2c_candidates,
    "usb_c": _usb_c_candidates,
    "power": _power_candidates,
    "charger": _charger_candidates,
    "can_rs485": _can_rs485_candidates,
}

#: 每个模板包会产出的断言类型（供 kinds 元数据反查「哪些模板包含该 kind」）。
TEMPLATE_KINDS: dict[str, tuple[str, ...]] = {
    "mcu_min": (
        "debug_swd_jtag_header_present",
        "reset_rc_and_boot_strap",
        "decoupling_cap_present",
    ),
    "i2c": (
        "i2c_pullup_bus_integrity",
        "pull_resistor_present",
        "i2c_address_unique",
    ),
    "usb_c": (
        "usb_cc_and_vbus_protection",
        "esd_tvs_protection_present",
    ),
    "power": ("ldo_buck_in_out_caps",),
    "charger": ("battery_charger_safety_network",),
    "can_rs485": ("can_rs485_termination_present",),
}


def template_packs_for_kind(kind: str) -> list[dict[str, str]]:
    """返回会产出指定 kind 候选断言的模板包（按 MODULE_ORDER 顺序）。"""
    out: list[dict[str, str]] = []
    for mod in MODULE_ORDER:
        if kind in TEMPLATE_KINDS.get(mod, ()):
            out.append({"module": mod, "name": MODULE_NAMES.get(mod, mod)})
    return out


def _net_refs_in(value: Any, path: str = "") -> list[tuple[str, str]]:
    """递归收集参数中的网络引用路径与取值，覆盖标量 *_net、网络列表与 net_pairs。"""
    refs: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, val in value.items():
            sub = f"{path}.{key}" if path else str(key)
            if isinstance(val, str):
                if val and key.endswith("_net"):
                    refs.append((sub, val))
            elif key == "net_pairs" and isinstance(val, list):
                for i, pair in enumerate(val):
                    if not isinstance(pair, list):
                        continue
                    for j, item in enumerate(pair):
                        if isinstance(item, str) and item:
                            refs.append((f"{sub}[{i}][{j}]", item))
            elif key.endswith("_nets") or key in ("nets", "required_nets"):
                if isinstance(val, list):
                    for i, item in enumerate(val):
                        if isinstance(item, str) and item:
                            refs.append((f"{sub}[{i}]", item))
            elif isinstance(val, (dict, list)):
                refs.extend(_net_refs_in(val, sub))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            if isinstance(item, (dict, list)):
                refs.extend(_net_refs_in(item, f"{path}[{i}]"))
    return refs


def _enforce_netlist_grounding(cand: dict[str, Any], nets: set[str]) -> dict[str, Any]:
    """已推断候选中的所有网络参数必须真实存在于网表，否则降级为待人工确认。"""
    params = cand.get("params") or {}
    missing: dict[str, str] = {}
    for path, val in _net_refs_in(params):
        if val not in nets:
            missing.setdefault(path, val)
    if missing and cand.get("inferred"):
        cand["inferred"] = False
        raw_needs = cand.get("needs_input")
        needs = list(raw_needs) if isinstance(raw_needs, (list, tuple)) else []
        for key, val in missing.items():
            if not any(_safe_text(item).startswith(key) for item in needs):
                needs.append(f"{key}（未在网表中找到，当前占位 {_safe_text(val)}）")
        cand["needs_input"] = needs
    return cand


def suggest_for_context(ctx: Any, modules: list[str] | None = None, *, all_packs: bool = False) -> dict[str, Any]:
    """为已构建的 Context 生成候选断言列表（不写文件、不修改工程）。"""
    if ctx is None or getattr(ctx, "netlist", None) is None:
        raise ValueError("ctx 必须带有可用的 netlist（原理图网表上下文）")
    detected = detect_modules(ctx)
    if all_packs:
        selected = list(MODULE_ORDER)
    elif modules is not None:
        if isinstance(modules, str) or not isinstance(modules, (list, tuple)):
            raise ValueError("modules 必须是模块名列表，例如 ['i2c']")
        if any(not isinstance(m, str) for m in modules):
            raise ValueError("modules 里的每一项都必须是字符串模块名")
        unknown = [m for m in modules if m not in _PACK_BUILDERS]
        if unknown:
            raise ValueError(f"未知模块: {', '.join(unknown)}；可选: {', '.join(MODULE_ORDER)}")
        selected = list(dict.fromkeys(modules))
    else:
        selected = detected
    nets = _all_nets(ctx)
    net_set = set(nets)
    candidates: list[dict[str, Any]] = []
    for mod in selected:
        explicit = all_packs or (modules is not None and mod in modules)
        built = _PACK_BUILDERS[mod](ctx, nets, explicit)
        candidates.extend(_enforce_netlist_grounding(c, net_set) for c in built)
    return {
        "schema": 1,
        "case": _safe_text(getattr(ctx, "case_name", "") or getattr(ctx, "case_dir", "")),
        "detected_modules": detected,
        "selected_modules": selected,
        "auto_write": False,
        "policy": "仅生成候选建议，不自动写入断言集；请补齐意图依据后再纳入 assertions.json",
        "candidates": candidates,
    }


def _md_cell(value: Any) -> str:
    return _safe_text(value).replace("|", "\\|").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def _name_list(value: Any) -> str:
    if not isinstance(value, (list, tuple)):
        return ""
    return ", ".join(_md_cell(v) for v in value if v is not None and _safe_text(v))


def render_suggest_markdown(result: dict[str, Any]) -> str:
    if not isinstance(result, dict):
        raise ValueError("result 必须是 suggest_for_context 返回的字典")
    lines = [
        f"# 领域断言候选建议：{_md_cell(result.get('case', ''))}",
        "",
        f"- 自动检测到的模块：{_name_list(result.get('detected_modules')) or '（无）'}",
        f"- 本次展示模块：{_name_list(result.get('selected_modules')) or '（无）'}",
        "- 说明：仅生成候选建议，**不自动写入断言集**；所有候选的 `source` 均为待补占位，必须补齐设计意图依据后才可合并。",
        "",
    ]
    raw_items = result.get("candidates")
    items = [c for c in raw_items if isinstance(c, dict)] if isinstance(raw_items, list) else []
    if not items:
        lines.append("未检测到匹配的领域模板，可使用 `--modules` 指定模块（如 `--modules i2c`）或 `--all`。")
        return "\n".join(lines)
    raw_mods = result.get("selected_modules")
    mods = [m for m in raw_mods if isinstance(m, str)] if isinstance(raw_mods, (list, tuple)) else []
    for mod in mods:
        mod_items = [c for c in items if c.get("module") == mod]
        if not mod_items:
            continue
        lines.append(f"## {_md_cell(MODULE_NAMES.get(mod, mod))}（{len(mod_items)} 条候选）")
        lines.append("")
        lines.append("| 候选 ID | 断言类型 | 参数摘要 | 推断状态 | 仍需补充 |")
        lines.append("|---|---|---|---|---|")
        for c in mod_items:
            pdict = c.get("params") if isinstance(c.get("params"), dict) else {}
            params_short = ", ".join(f"{_safe_text(k)}={_safe_text(v)}" for k, v in pdict.items())
            if len(params_short) > 100:
                params_short = params_short[:97] + "…"
            params_short = _md_cell(params_short)
            state = "已从网表推断" if c.get("inferred") else "需人工填写"
            raw_needs = c.get("needs_input")
            needs_items = raw_needs if isinstance(raw_needs, (list, tuple)) else []
            needs = _md_cell("；".join(_safe_text(x) for x in needs_items) or "—")
            lines.append(
                f"| {_md_cell(c.get('id', ''))} | `{_md_cell(c.get('kind', ''))}` "
                f"| {params_short} | {state} | {needs} |"
            )
        lines.append("")
        for c in mod_items:
            lines.append(
                f"- **{_md_cell(c.get('id', ''))}** {_md_cell(c.get('description'))}"
                f"（来源：`{_md_cell(c.get('source'))}`）"
            )
        lines.append("")
    return "\n".join(lines)