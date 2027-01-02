"""把案例根目录默认离线快照渲染为盲审摘要可用的纯工程事实。

约束（由 ``tests/test_digest_all_cases.py`` 与盲审纪律共同决定）：
- 只读取事实字段，绝不读取或调用引擎求值，不出现判定词或断言元数据字样；
- 不输出本机绝对路径（不输出 ``pdf`` 本地路径与 ``source`` 路径，只输出 sha256 / URL / 型号）；
- 案例根目录没有任何默认快照文件时返回空串，保证既有案例盲审摘要逐字节不变。
"""

from __future__ import annotations

import os
import re

DEFAULT_SUPPLY_FILENAME = "supply-snapshot.json"
DEFAULT_DATASHEET_FILENAME = "datasheet-snapshot.json"
DEFAULT_SPICE_FILENAME = "spice-operating-point.json"

_FORBIDDEN_SUBSTRINGS = ("PASS", "FAIL", "UNVERIFIABLE", "assertions")
_VERDICT_WORD = re.compile(r"\b(?:pass|fail|unverifiable|assertions)\b", re.I)
_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/])|(?:/Users/)|(?:/home/)", re.I)


def _clean_fact_text(value: object, limit: int = 200) -> str:
    s = str(value or "").strip().replace("\r", " ").replace("\n", " ")
    if any(tok in s for tok in _FORBIDDEN_SUBSTRINGS) or _VERDICT_WORD.search(s) or _ABS_PATH_RE.search(s):
        return ""
    return s[:limit].replace("|", r"\|")


def _fact_rows(mapping: dict, notes: list[str], label: str):
    """名称无法可靠展示时整行省略，避免数值失去对应关系。"""
    omitted = 0
    for key in sorted(mapping):
        name = _clean_fact_text(key)
        if not name or len(key) > 200 or len(key.splitlines()) != 1:
            omitted += 1
            continue
        yield name, mapping[key]
    if omitted:
        notes.append(f"- {label}有 {omitted} 条记录名称无法展示，已省略对应数值，请核对原始快照。")


def render_offline_snapshots_facts(case_dir: str) -> tuple[str, bool, bool, bool]:
    """渲染默认离线快照事实；返回 ``(markdown, has_supply, has_datasheet, has_spice)``。

    快照文件不存在时对应项为 ``False``；文件存在但格式无效时写入「格式无效不可用」的事实提示
    （不抛异常、不泄露引擎判定），让盲审复核员对该证据如实给出「证据不足」而非猜测数值。
    """
    case_dir = str(case_dir or "")
    if not case_dir or not os.path.isdir(case_dir):
        return "", False, False, False

    lines: list[str] = []
    notes: list[str] = []

    # 1) 供应快照
    has_supply = False
    p_supply = os.path.join(case_dir, DEFAULT_SUPPLY_FILENAME)
    if os.path.isfile(p_supply):
        from .supply import SnapshotError, has_currency_conflict, load_supply_snapshot

        rejected: dict[str, str] = {}
        bad_prices: dict[str, str] = {}
        supply_rows = []
        try:
            snap = load_supply_snapshot(p_supply, rejected=rejected, bad_prices=bad_prices)
        except (SnapshotError, OSError) as exc:
            notes.append(f"- `{DEFAULT_SUPPLY_FILENAME}` 存在但无法解析（{type(exc).__name__}），库存/价格事实不可用。")
        else:
            for lcsc, _ in _fact_rows(bad_prices, notes, "无效报价"):
                notes.append(f"- 立创编号 {lcsc} 的报价格式无效，已省略单价和阶梯价格，库存与生命周期仍可核对。")
            for lcsc, _ in _fact_rows(rejected, notes, "无效供应记录"):
                notes.append(f"- 立创编号 {lcsc} 的供应记录格式无效，已省略该型号的库存与价格。")
            supply_rows = list(_fact_rows(snap["parts"], notes, "供应快照"))
        if supply_rows:
            has_supply = True
            currency = (snap.get("currency") or "").strip().upper()
            lines.append(f"### 供应库存与阶梯价格（来自 `{DEFAULT_SUPPLY_FILENAME}`，币种 {_clean_fact_text(currency) or '(未标注)'}）")
            lines.append("")
            captured = _clean_fact_text(snap.get("captured_at"), 80)
            if captured:
                lines.append(f"- 快照采集时间：{captured}")
            lines.append("- 预算核对需要快照声明币种，型号与价格档位不得混用币种。`stock` 为可采购库存件数，`moq` 为最小起订量。")
            lines.append("")
            lines.append("| 立创编号 | 型号 MPN | 库存 stock | 生命周期 | 当前单价 | MOQ | 阶梯价格（数量:单价） |")
            lines.append("|---|---|---|---|---|---|---|")
            mixed_currency = False
            for lcsc, part in supply_rows:
                tiers = part.get("price_tiers") or []
                tier_s = ", ".join(
                    f"{t.get('qty')}:{t.get('unit_price')}" for t in tiers if isinstance(t, dict)
                ) or "（无阶梯表，用当前单价）"
                if has_currency_conflict(part, currency, snap):
                    tier_s += "（币种冲突或无效，不能合计）"
                    mixed_currency = True
                lines.append(
                    f"| {lcsc} | {_clean_fact_text(part.get('mpn'), 60) or '(未标注)'} | {part.get('stock')} | "
                    f"{part.get('lifecycle')} | {part.get('unit_price', '(无)')} | {part.get('moq', '(无)')} | {tier_s} |"
                )
            if mixed_currency:
                notes.append("- 不对冲突报价换汇。预算币种和各编号采购量明确时，其余有效报价的同币种小计仅为总额下限。")
            lines.append("")
            lines.append(
                "- 阶梯单价取值口径：采购数量为 Q 时，取「档位数量 ≤ Q」中档位数量最大的一档单价；若 Q 小于最小档位，按最小档位单价计。"
            )
            lines.append(
                "- 供应核对口径：某立创编号的总需求件数 = 该编号在网表中的位号数 × 采购板数 boards；"
                "采购数量 Q 取需求件数与该编号 MOQ 的较大值，未声明 MOQ 时按需求件数。"
                "库存须 ≥ Q 且生命周期属于允许列表；BOM 总成本 = Σ（各编号适用单价 × 对应采购数量 Q）。"
            )

    # 2) 数据手册快照
    has_datasheet = False
    p_ds = os.path.join(case_dir, DEFAULT_DATASHEET_FILENAME)
    if os.path.isfile(p_ds):
        from .datasheet import DatasheetError, default_unit_for_key, field_value_as, load_datasheet_snapshot

        datasheet_rows = []
        try:
            snap = load_datasheet_snapshot(p_ds, isolate_bad_sources=True)
        except (DatasheetError, OSError) as exc:
            notes.append(f"- `{DEFAULT_DATASHEET_FILENAME}` 存在但无法解析（{type(exc).__name__}），额定值事实不可用。")
        else:
            for lcsc, entry in _fact_rows(snap["parts"], notes, "手册快照"):
                if entry.get("source_error"):
                    label = " PDF 来源" if entry.get("invalid_pdf") else "手册记录"
                    notes.append(f"- 立创编号 {lcsc} 的{label}格式无效，已省略该型号的额定值与热参数。")
                    continue
                datasheet_rows.append((lcsc, entry))
        if datasheet_rows:
            has_datasheet = True
            lines.append(f"### 数据手册额定/热参数（来自 `{DEFAULT_DATASHEET_FILENAME}`）")
            lines.append("")
            lines.append(
                "已知字段按规范单位列值，自定义字段保留归档单位。不可换算的值不能用于计算。原文供核对测试条件。"
            )
            lines.append("")
            for lcsc, entry in datasheet_rows:
                meta_bits = [f"立创编号 {lcsc}"]
                if entry.get("mpn"):
                    meta_bits.append(f"型号 {_clean_fact_text(entry.get('mpn'), 60)}")
                if entry.get("package"):
                    meta_bits.append(f"封装 {_clean_fact_text(entry.get('package'), 40)}")
                if entry.get("pdf_sha256"):
                    meta_bits.append(f"PDF SHA256 {_clean_fact_text(entry.get('pdf_sha256'), 64)}")
                lines.append("- " + "，".join(meta_bits))
                lines.append("")
                lines.append("  | 字段名 | value | unit | 原文（测试条件见此行） |")
                lines.append("  |---|---|---|---|")
                for fname, fv in _fact_rows(entry["fields"], notes, "手册参数"):
                    line_txt = _clean_fact_text(fv.get("line"), 160)
                    raw_unit = fv["unit"].strip()
                    unit = default_unit_for_key(fname) or raw_unit
                    value, error = field_value_as(fv, unit)
                    if raw_unit != unit:
                        origin = f"归档 {fv['value']} {_clean_fact_text(raw_unit)}" if raw_unit else "归档未标单位"
                        line_txt = "；".join(filter(None, (origin, line_txt)))
                    shown = "不可换算" if error else str(value)
                    lines.append(f"  | {fname} | {shown} | {_clean_fact_text(unit)} | {line_txt} |")
                lines.append("")
            lines.append(
                "- 降额核对口径：若断言参数给出内联 `rated`，直接用该值；否则按位号的立创编号与 `rated_key` "
                "在以上字段表中取值，核对 `applied ≤ rated × limit_ratio`。"
            )
            lines.append(
                "- 热核算口径：Tj = `ambient_c` + `power_w` × RθJA（°C/W）；允许结温上限 = `tj_max` × `limit_ratio`；"
                "未在 params 内联的 RθJA 与 Tj,max 分别取 `r_theta_key`（默认 r_theta_ja）与 `tj_max_key`（默认 tj_max）对应字段。"
            )
            lines.append("")

    # 3) SPICE 工作点快照
    has_spice = False
    p_sp = os.path.join(case_dir, DEFAULT_SPICE_FILENAME)
    if os.path.isfile(p_sp):
        from .spice import SpiceError, load_operating_point

        try:
            op = load_operating_point(p_sp)
        except (SpiceError, OSError) as exc:
            notes.append(f"- `{DEFAULT_SPICE_FILENAME}` 存在但无法解析（{type(exc).__name__}），工作点事实不可用。")
        else:
            has_spice = True
            lines.append(f"### SPICE 直流工作点结果（来自 `{DEFAULT_SPICE_FILENAME}`）")
            lines.append("")
            if op.get("simulator"):
                lines.append(f"- 仿真器：{_clean_fact_text(op.get('simulator'), 60)}")
            lines.append("- 节点电压单位 V；支路电流单位 A（ngspice 源支路电流带符号原始值：流入电压源正极方向为正，故供电输出常为负值）。")
            lines.append("- 支路名称 `v_xxx` 与 `v_xxx#branch` 指向同一电压源支路电流。")
            lines.append("")
            lines.append("| 类型 | 名称 | 数值 |")
            lines.append("|---|---|---|")
            for name, value in _fact_rows(op["nodes"], notes, "SPICE 节点"):
                lines.append(f"| node 电压 | {name} | {value} V |")
            for name, value in _fact_rows(op["currents"], notes, "SPICE 支路"):
                lines.append(f"| current 支路电流 | {name} | {value} A |")

    if not (has_supply or has_datasheet or has_spice) and not notes:
        return "", False, False, False

    section: list[str] = ["## 离线器件快照证据（供应 / 数据手册 / SPICE 工作点）", ""]
    section.append(
        "> 以下内容为随工程归档的离线快照原始数值与出处行，属于工程证据事实；数值对应采集/仿真时刻，请结合断言参数与上述口径自行核算。"
    )
    section.append("")
    section.extend(lines)
    if notes:
        section.append("")
        section.append("快照可读性提示：")
        section.append("")
        section.extend(notes)
    text = re.sub(r"\n+(### )", r"\n\n\1", "\n".join(section)).rstrip() + "\n"
    # 最后一道硬保证：不泄露本机盘符路径
    text = _ABS_PATH_RE.sub("", text)
    return text, has_supply, has_datasheet, has_spice
