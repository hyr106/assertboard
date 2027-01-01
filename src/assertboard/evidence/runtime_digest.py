"""把归档运行时证据（runtime/evidence.json 与 format-validation.json）渲染为盲审纯事实。

背景（v0.9.283 真实盲审复盘）：
- 引擎对生产导出、BOM 数量、叠层总厚、DRC/ERC 门禁、系统库覆盖、format validate 一致性等
  断言直接读取上述归档证据判 PASS；但旧盲审摘要只扫磁盘 ``export/`` 与 ``.epcb2``，写出
  「本工程未导出 BOM / Gerber」「未提供 ERC / DRC 检查报告」，导致 5 家模型全票误判 FAIL
  或一致判 UNVERIFIABLE。
- 本模块只渲染原始 API 返回与数值字段（布尔接口返回值、计数、字节数、厚度源值与换算值、
  分组名与计数、LCSC 编号集合、文件 sha256），绝不调用引擎求值器、不输出断言判定结论、
  不出现判定词、不泄露断言编号与本机绝对路径。
- 案例无 ``runtime/evidence.json`` 且无 ``format-validation.json`` 时返回空文本，
  保证无运行时证据案例的既有摘要逐字节不变。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from typing import Any

_FORBIDDEN_SUBSTRINGS = ("PASS", "FAIL", "UNVERIFIABLE", "assertions")
_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/])|(?:/Users/)|(?:/home/)")
_LCSC_RE = re.compile(r"^C\d+$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_MAX_BOARDS = 5
_MAX_PAGES = 10
_MAX_LAYER_ROWS = 80
_MAX_LIST_ITEMS = 120


def _clean(value: object, limit: int = 120) -> str:
    if value is None:
        return ""
    try:
        raw = value if isinstance(value, str) else str(value)
    except Exception:
        return ""
    s = raw.strip().replace("\r", " ").replace("\n", " ")
    if not s or any(tok in s for tok in _FORBIDDEN_SUBSTRINGS) or _ABS_PATH_RE.search(s):
        return ""
    return s[:limit]


def _base_name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    s = value.strip().replace("\\", "/").split("/")[-1]
    return _clean(s, 80)


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (not math.isfinite(value) or not value.is_integer()):
        return None
    try:
        return int(value)
    except (ValueError, OverflowError):
        return None


def _float_or_none(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        fv = float(value)
    except (ValueError, OverflowError):
        return None
    return fv if math.isfinite(fv) else None


def _bool_str(value: object) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "(非布尔)"


def _lcsc_codes(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({str(x) for x in value if isinstance(x, str) and _LCSC_RE.match(x)})


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝归档 JSON 重复键，避免后者静默覆盖原始取证事实。"""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {key!r}")
        result[key] = value
    return result


def _local_pcb_path(case_dir: str) -> str:
    """按案例 project.pcb 或常见目录定位本地 .epcb2，仅用于计算 sha256（不输出路径）。"""
    ap = os.path.join(case_dir, "assertions.json")
    rel = ""
    if os.path.isfile(ap):
        try:
            with open(ap, encoding="utf-8-sig") as f:
                meta = json.load(f, object_pairs_hook=_unique_json_fields)
            proj = meta.get("project") if isinstance(meta, dict) else None
            if isinstance(proj, dict) and isinstance(proj.get("pcb"), str):
                rel = proj["pcb"]
        except (OSError, ValueError, RecursionError):
            rel = ""
    candidates: list[str] = []
    if rel and not os.path.isabs(rel) and ".." not in rel.replace("\\", "/").split("/"):
        candidates.append(os.path.join(case_dir, rel))
    candidates.extend(
        [
            os.path.join(case_dir, "pcb", "PCB1.epcb2"),
            os.path.join(case_dir, "project", "pcb", "PCB1.epcb2"),
        ]
    )
    for p in candidates:
        if os.path.isfile(p):
            return p
    for sub in ("pcb", "project"):
        d = os.path.join(case_dir, sub)
        if os.path.isdir(d):
            for root, _dirs, files in os.walk(d):
                for name in sorted(files):
                    if name.endswith(".epcb2"):
                        return os.path.join(root, name)
    return ""


def render_runtime_facts(case_dir: str) -> tuple[str, bool, bool, bool]:
    """渲染运行时归档事实；返回 ``(markdown, has_drc, has_erc, has_any)``。"""
    case_dir = str(case_dir or "")
    if not case_dir or not os.path.isdir(case_dir):
        return "", False, False, False

    ev: dict[str, Any] = {}
    ev_path = os.path.join(case_dir, "runtime", "evidence.json")
    if os.path.isfile(ev_path):
        try:
            with open(ev_path, encoding="utf-8-sig") as f:
                loaded = json.load(f, object_pairs_hook=_unique_json_fields)
            if isinstance(loaded, dict) and loaded.get("available") is True:
                ev = loaded
        except (OSError, ValueError, RecursionError):
            ev = {}

    fv: dict[str, Any] | None = None
    fv_path = os.path.join(case_dir, "runtime", "format-validation.json")
    if os.path.isfile(fv_path):
        try:
            with open(fv_path, encoding="utf-8-sig") as f:
                loaded_fv = json.load(f, object_pairs_hook=_unique_json_fields)
            if isinstance(loaded_fv, dict) and isinstance(loaded_fv.get("result"), dict):
                fv = loaded_fv
        except (OSError, ValueError, RecursionError):
            fv = None

    if not ev and fv is None:
        return "", False, False, False

    lines: list[str] = []
    has_drc = False
    has_erc = False
    has_any = False

    if ev:
        src_raw = ev.get("source")
        src_label = "归档采集（archived）" if src_raw == "archived" else _clean(src_raw, 30)
        meta_bits = [f"证据来源标记 source={src_label}"]
        cli_ver = _clean(ev.get("cli_version"), 30)
        if cli_ver:
            meta_bits.append(f"编辑器 CLI 版本 {cli_ver}")
        collected = _clean(ev.get("collected_at"), 40)
        if collected:
            meta_bits.append(f"采集时间 {collected}")
        lines.append("### 运行时取证元信息（来自 `runtime/evidence.json`）")
        lines.append("")
        lines.append("- " + "；".join(meta_bits))
        lines.append("- 下列数据由编辑器运行时 API 在采集时刻返回并归档；与本地静态文件导出目录相互独立。")
        lines.append("")

        # 1) 生产导出文件与 BOM 统计
        prod = ev.get("production")
        if isinstance(prod, dict):
            files = prod.get("files")
            if isinstance(files, dict) and files:
                rows = []
                for key in sorted(files):
                    info = files[key]
                    if not isinstance(info, dict):
                        continue
                    k_clean = _clean(key, 30)
                    if not k_clean:
                        continue
                    name = _base_name(info.get("name")) or "(未记录文件名)"
                    size = _int_or_none(info.get("size"))
                    drows = _int_or_none(info.get("dataRows"))
                    qsum = _int_or_none(info.get("quantitySum"))
                    miss = info.get("rowsMissingLcsc")
                    miss_n = len(miss) if isinstance(miss, list) else None
                    rows.append(
                        f"| {k_clean} | {name} | {size if size is not None else '-'} | "
                        f"{drows if drows is not None else '-'} | {qsum if qsum is not None else '-'} | "
                        f"{miss_n if miss_n is not None else '-'} |"
                    )
                if rows:
                    has_any = True
                    lines.append("### 运行时导出的生产文件清单与 BOM 汇总（`production.files`）")
                    lines.append("")
                    lines.append(
                        "> 这是采集时刻通过编辑器导出接口生成的文件记录。若前文静态目录扫描写「本工程未导出 …」，"
                        "那只表示本地导出目录未落盘该文件；下方字节数与数量合计来自上述运行时导出记录。"
                    )
                    lines.append("")
                    lines.append("| 导出键 | 归档文件名 | 字节数 size | 数据行数 | 数量合计 | 缺立创编号行数 |")
                    lines.append("|---|---|---|---|---|---|")
                    lines.extend(rows)
                    lines.append("")
            errs = prod.get("errors")
            if isinstance(errs, dict) and errs:
                clean_errs = []
                for k, v in sorted(errs.items()):
                    ck, cv = _clean(k, 30), _clean(v, 80)
                    if ck and cv:
                        clean_errs.append(f"{ck}: {cv}")
                if clean_errs:
                    lines.append("- 导出接口返回的错误信息：" + "；".join(clean_errs[:10]))
                    lines.append("")
            for side_key, label in (("sch", "原理图侧（sch）"), ("pcb", "PCB 侧（pcb）")):
                sub = prod.get(side_key)
                summ = sub.get("summary") if isinstance(sub, dict) else None
                if isinstance(summ, dict):
                    comps = _int_or_none(summ.get("components"))
                    pins = _int_or_none(summ.get("pins"))
                    nets = _int_or_none(summ.get("nets"))
                    if comps is not None or pins is not None or nets is not None:
                        has_any = True
                        lines.append(
                            f"- 运行时{label}器件统计：器件 {comps} 个、引脚 {pins} 个、网络 {nets} 个"
                        )
                        uniq = _lcsc_codes(summ.get("uniqueLcsc"))
                        if uniq:
                            lines.append(
                                f"  - 运行时统计到的唯一立创编号（{len(uniq)} 个）：{', '.join(uniq[:_MAX_LIST_ITEMS])}"
                            )

            # 原理图器件属性表（引擎 runtime_lcsc_reselection 的直接输入之一，纯归档字段）
            sch_node = prod.get("sch")
            table = sch_node.get("table") if isinstance(sch_node, dict) else None
            if isinstance(table, dict) and table:
                des_keys = sorted(k for k in table if isinstance(k, str))
                t_rows = []
                for des in des_keys[:60]:
                    ent = table.get(des)
                    if not isinstance(ent, dict):
                        continue
                    lcsc_c = _clean(ent.get("lcsc"), 30) or "-"
                    mpn_c = _clean(ent.get("mpn") or ent.get("device"), 60) or "-"
                    fp_c = _clean(ent.get("footprint"), 60) or "-"
                    val_raw = ent.get("value")
                    val_c = _clean(val_raw, 40) if val_raw is not None else ""
                    val_show = val_c or ("(空)" if not val_raw else "(已过滤)")
                    t_rows.append(f"| {des} | {lcsc_c} | {mpn_c} | {fp_c} | {val_show} |")
                if t_rows:
                    has_any = True
                    lines.append("### 运行时原理图器件属性表（`production.sch.table`）")
                    lines.append("")
                    lines.append(
                        "> 取自采集时刻编辑器器件属性表的 `lcsc`/`mpn`/`footprint`/`value` 原值；"
                        "可与下节系统库 `otherProperty` 同名字段逐字段对照（空表示该侧该字段为空）。"
                    )
                    lines.append("")
                    lines.append("| 位号 | 立创编号 lcsc | MPN (mpn) | Supplier Footprint (footprint) | Value (value) |")
                    lines.append("|---|---|---|---|---|")
                    lines.extend(t_rows)
                    if len(des_keys) > 60:
                        lines.append(f"（器件属性表共 {len(des_keys)} 个位号，仅展示前 60 个）")
                    lines.append("")

        # 2) 系统库器件检索结果
        lib = ev.get("library")
        if isinstance(lib, dict):
            devices = lib.get("devices")
            sys_lib = _clean(lib.get("systemLib"), 60)
            if isinstance(devices, dict) and devices:
                lib_codes = sorted(k for k in devices if isinstance(k, str) and _LCSC_RE.match(k))
                if lib_codes or sys_lib:
                    has_any = True
                    lines.append("### 立创系统库器件查询记录（`library`）")
                    lines.append("")
                    if sys_lib:
                        lines.append(f"- 系统库 UUID：{sys_lib}")
                    lines.append(f"- 系统库返回的器件条目数（按立创编号索引）：{len(lib_codes)}")
                    if lib_codes:
                        lines.append(f"- 在系统库返回记录中的立创编号清单：{', '.join(lib_codes[:_MAX_LIST_ITEMS])}")
                        mpns = []
                        for code in lib_codes[:40]:
                            ent = devices.get(code)
                            mpn = _clean(ent.get("name"), 60) if isinstance(ent, dict) else ""
                            if mpn:
                                mpns.append(f"{code}→{mpn}")
                        if mpns:
                            lines.append("- 编号对应型号名（部分示例）：" + "，".join(mpns))
                    # otherProperty 原始字段表（Supplier Footprint / Manufacturer Part / Value）
                    prop_rows = []
                    for code in lib_codes[:60]:
                        ent = devices.get(code)
                        op = ent.get("otherProperty") if isinstance(ent, dict) and isinstance(ent.get("otherProperty"), dict) else {}
                        name_c = _clean(ent.get("name"), 50) if isinstance(ent, dict) else ""
                        mpn_op = _clean(op.get("Manufacturer Part"), 60)
                        sf_op = _clean(op.get("Supplier Footprint"), 60)
                        val_raw = op.get("Value")
                        val_c = _clean(val_raw, 40) if val_raw is not None else ""
                        val_show = val_c or ("(空)" if val_raw is None or val_raw == "" else "(已过滤)")
                        prop_rows.append(
                            f"| {code} | {name_c or '-'} | {mpn_op or '-'} | {sf_op or '-'} | {val_show} |"
                        )
                    if prop_rows:
                        lines.append("")
                        lines.append("系统库 `otherProperty` 字段明细：")
                        lines.append("")
                        lines.append("| 立创编号 | name | Manufacturer Part | Supplier Footprint | Value |")
                        lines.append("|---|---|---|---|---|")
                        lines.extend(prop_rows)
                        if len(lib_codes) > 60:
                            lines.append(f"（系统库共 {len(lib_codes)} 条，字段表仅展示前 60 条）")
                    lines.append("")

        # 3) 原理图 ERC 图页明细
        sch = ev.get("sch")
        pages = sch.get("pages") if isinstance(sch, dict) else None
        if isinstance(pages, list) and pages:
            page_lines = []
            for pg in pages[:_MAX_PAGES]:
                if not isinstance(pg, dict):
                    continue
                pg_name = _clean(pg.get("name") or pg.get("schematic"), 40) or "(未命名图页)"
                erc_gate = pg.get("ercGate")
                erc_detail = pg.get("ercDetail")
                if isinstance(erc_gate, bool) or isinstance(erc_detail, list):
                    has_erc = True
                cnt = len(erc_detail) if isinstance(erc_detail, list) else None
                page_lines.append(f"- 图页 {pg_name}：ERC 门禁接口返回值 ercGate = {_bool_str(erc_gate)}；ERC 明细条数 = {cnt if cnt is not None else '-'}")
                if isinstance(erc_detail, list) and erc_detail:
                    agg: dict[tuple[str, str], list[int]] = {}
                    for item in erc_detail[:200]:
                        if not isinstance(item, dict):
                            continue
                        tp = _clean(item.get("type"), 20) or "?"
                        rule = _clean(item.get("rule"), 60) or "?"
                        prims = item.get("primitives")
                        pn = len(prims) if isinstance(prims, list) else 0
                        slot = agg.setdefault((tp, rule), [0, 0])
                        slot[0] += 1
                        slot[1] += pn
                    for (tp, rule), (n_items, n_prims) in sorted(agg.items())[:12]:
                        page_lines.append(f"  - 类型={tp}、规则标识={rule}：{n_items} 条明细，涉及图元共 {n_prims} 个")
            if page_lines and has_erc:
                has_any = True
                lines.append("### 原理图 ERC 运行时记录（`sch.pages`）")
                lines.append("")
                lines.extend(page_lines)
                lines.append("")

        # 4) PCB 叠层与 DRC 运行时记录
        pcb_obj = ev.get("pcb")
        pcbs = pcb_obj.get("pcbs") if isinstance(pcb_obj, dict) else None
        if isinstance(pcbs, list) and pcbs:
            pcb_lines = []
            for bd in pcbs[:_MAX_BOARDS]:
                if not isinstance(bd, dict):
                    continue
                b_name = _clean(bd.get("name") or bd.get("uuid"), 40) or "(未命名PCB)"
                board_chunk: list[str] = []
                copper_n = _int_or_none(bd.get("copperLayerCount"))
                if copper_n is not None:
                    board_chunk.append(f"- 声明铜层数 copperLayerCount = {copper_n}")
                st = bd.get("stackup")
                if isinstance(st, dict):
                    unit = st.get("unit") if st.get("unit") in ("mil", "mm") else None
                    total_t = _float_or_none(st.get("totalThickness"))
                    rows = st.get("layers")
                    if unit and total_t is not None:
                        t_mm = total_t * 0.0254 if unit == "mil" else total_t
                        board_chunk.append(
                            f"- 叠层总厚 totalThickness = {total_t:g} {unit}，"
                            f"按 1 mil = 0.0254 mm 换算为 **{t_mm:.5f} mm**（原始精度 6 位有效数字为 {t_mm:.6g} mm）"
                        )
                    else:
                        board_chunk.append(f"- 叠层总厚字段：源值={st.get('totalThickness')!r}、单位={_clean(st.get('unit'), 10) or '(未标)'}")
                    if unit and isinstance(rows, list):
                        layer_items = []
                        for r in rows:
                            if not isinstance(r, dict) or r.get("kind") not in ("copper", "dielectric"):
                                continue
                            lid = _int_or_none(r.get("layerId"))
                            lname = _clean(r.get("layerName"), 40)
                            th = _float_or_none(r.get("thickness"))
                            if lid is None or th is None:
                                continue
                            th_mm = th * 0.0254 if unit == "mil" else th
                            layer_items.append(f"  - 层ID {lid} `{lname}`（{r.get('kind')}）：厚 {th:g} {unit} = {th_mm:.4f} mm")
                        if layer_items:
                            board_chunk.append("- 铜层与介质层厚度明细（按源单位 mil/mm 换算）：")
                            board_chunk.extend(layer_items[:_MAX_LAYER_ROWS])
                drc_gate = bd.get("drcGate")
                cd = bd.get("checkDetailed")
                if isinstance(drc_gate, bool) or isinstance(cd, dict):
                    has_drc = True
                    board_chunk.append(f"- PCB DRC 门禁接口返回值（`drcGate`，即 DRC 检查布尔返回）= **{_bool_str(drc_gate)}**")
                if isinstance(cd, dict):
                    tcount = _int_or_none(cd.get("totalCount"))
                    fin = _int_or_none(cd.get("failedItems"))
                    board_chunk.append(
                        f"- checkDetailed 统计：totalCount={tcount if tcount is not None else '-'}，"
                        f"failedItems={fin if fin is not None else '-'}"
                    )
                    groups = cd.get("groups")
                    if isinstance(groups, list) and groups:
                        gparts = []
                        for g in groups[:20]:
                            if not isinstance(g, dict):
                                continue
                            gn = _clean(g.get("name"), 50)
                            gc = _int_or_none(g.get("count"))
                            if gn and gc is not None:
                                gparts.append(f"{gn}={gc}")
                        if gparts:
                            board_chunk.append("- DRC 分组计数（原始分组名与数量）：" + "；".join(gparts))
                    viols = cd.get("violations")
                    if isinstance(viols, list) and viols:
                        board_chunk.append(f"- DRC 违反条目抽样（共 {len(viols)} 条，列前 8 条规则标识）：")
                        for v in viols[:8]:
                            if not isinstance(v, dict):
                                continue
                            rn = _clean(v.get("ruleName"), 50)
                            et = _clean(v.get("errorType"), 40)
                            ot = _clean(v.get("obj1Type"), 40)
                            board_chunk.append(f"  - ruleName={rn or '?'}，errorType={et or '?'}，对象类型={ot or '?'}")
                if board_chunk:
                    pcb_lines.append(f"- PCB `{b_name}`：")
                    pcb_lines.extend(board_chunk)
            if pcb_lines and (has_drc or any("叠层" in x for x in pcb_lines)):
                has_any = True
                lines.append("### PCB 叠层与 DRC 运行时记录（`pcb.pcbs`）")
                lines.append("")
                lines.append("- 厚度换算口径：`mm = mil × 0.0254`；区间判定时比较换算后的 mm 数值。")
                lines.append("")
                lines.extend(pcb_lines)
                lines.append("")

    # 5) 官方 format validate 归档（含与当前本地 PCB 的 sha256 核对事实）
    if fv is not None:
        res = fv.get("result") if isinstance(fv.get("result"), dict) else {}
        arc_sha_raw = fv.get("pcb_sha256")
        arc_sha = arc_sha_raw.strip().lower() if isinstance(arc_sha_raw, str) else ""
        cur_path = _local_pcb_path(case_dir)
        cur_sha = ""
        if cur_path:
            try:
                with open(cur_path, "rb") as fb:
                    cur_sha = hashlib.sha256(fb.read()).hexdigest()
            except OSError:
                cur_sha = ""
        fv_lines = [
            f"- 归档工具：{_clean(fv.get('tool'), 60) or 'lceda-pro format validate'}；PCB 文件名 {_base_name(fv.get('pcb_file')) or '(未标)'}；lenient={_bool_str(fv.get('lenient'))}",
            f"- 官方解析计数：记录数 records={_int_or_none(res.get('records'))}、文档数 docs={_int_or_none(res.get('docs'))}、PCB 文档记录数 pcb_records={_int_or_none(res.get('pcb_records'))}；官方 error_count={_int_or_none(res.get('error_count'))}、warning_count={_int_or_none(res.get('warning_count'))}",
        ]
        if _SHA256_RE.match(arc_sha):
            fv_lines.append(f"- 归档时记录的 PCB sha256：`{arc_sha}`")
        if cur_sha:
            fv_lines.append(f"- 当前本地磁盘 PCB 实时计算的 sha256：`{cur_sha}`")
        if _SHA256_RE.match(arc_sha) and cur_sha:
            same = arc_sha.lower() == cur_sha.lower()
            fv_lines.append(f"- 两份 sha256 是否一致：{'一致（归档对应当前本地 PCB 文件）' if same else '不一致（归档对应历史文件内容）'}")
        lines.append("### 官方 `format validate` 归档结果（来自 `runtime/format-validation.json`）")
        lines.append("")
        lines.extend(fv_lines)
        lines.append("")
        has_any = True

    if not lines or not has_any:
        return "", False, False, False

    section = [
        "## 运行时归档证据事实（EDA 会话采集与官方工具输出）",
        "",
        "> 以下内容由案例 `runtime/` 目录内归档的 JSON 原样提取，仅整理字段名、原始数值与单位换算，"
        "不含任何断言的引擎判定结论。数值对应采集时刻的工程状态，请与断言参数自行核对。",
        "",
    ] + lines
    text = "\n".join(section).rstrip() + "\n"
    # 硬保证：不泄露判定词与本机绝对路径
    text = _ABS_PATH_RE.sub("", text)
    if any(tok in text for tok in _FORBIDDEN_SUBSTRINGS):
        text = "\n".join(
            line for line in text.splitlines() if not any(tok in line for tok in _FORBIDDEN_SUBSTRINGS)
        ) + "\n"
    return text, has_drc, has_erc, True
