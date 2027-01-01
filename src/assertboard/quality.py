"""断言集质量量化：把不同来源的断言集放到同一批注入缺陷上比较检出能力。

为什么需要它
------------
四个模型的断言集**校验通过率都是 100%**，但只有一个检出了 U2 缺定时电阻。
「校验通过」只说明断言能被引擎执行，不说明断言能检出缺陷。
本模块用案例 2 的注入缺陷集作为客观标尺，直接量化：

    一套断言集能检出多少种注入缺陷？在无缺陷工程上误报多少？

比较对象
--------
- 手写断言集（案例 1 的 assertions.json）
- 各模型生成的断言集（docs/model-runs/*.generated*.json）

口径说明（必须如实声明）
------------------------
- 默认模型集为历史归档。用 `--no-default` 和多个 `--set` 指定新版模型集。
- 「基线 FAIL」是断言集在原始案例上的 FAIL。案例 1 本身存在真实问题，
  该计数不能直接用于计算误报。已知位号或网络仅用于初步筛选，仍需人工复核。
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

from .cli import _write_text_atomic
from .assertion import Verdict
from .engine import _md_cell, _md_text, load_assertions, run_case
from .inject import defects_for, make_variant

# 案例 1 已知的真实缺陷特征，用于区分「检出真实缺陷」与「疑似误报」
REAL_DEFECT_DESIGNATORS = {"R5", "R6", "R7"}
REAL_DEFECT_NETS = {"N2_TH"}


def _safe_str(value: object) -> str:
    try:
        text = str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_str(k)!r}")
        out[k] = v
    return out


def _is_real_defect_related(result) -> bool:
    vs = getattr(result, "violations", None)
    for v in (vs if isinstance(vs, (list, tuple)) else []):
        if getattr(v, "designator", None) in REAL_DEFECT_DESIGNATORS:
            return True
        if getattr(v, "net", None) in REAL_DEFECT_NETS:
            return True
    return False


def _rewrite_project(data: dict, variant_dir: str) -> dict:
    """把断言集的 project 路径改写为指向变体目录。

    不改写的话，engine._resolve 的向上回溯会找到原始案例文件，
    13 个变体全部退化成同一个工程，实验静默失效。
    """
    raw_proj = data.get("project")
    proj = dict(raw_proj) if isinstance(raw_proj, dict) else {}

    def _rel_under(raw: str, anchor: str) -> str:
        parts = [p for p in raw.replace("\\", "/").split("/") if p]
        indices = [i for i, part in enumerate(parts) if part == anchor]
        if indices:
            # 使用最内层（最后一个）锚点，避免父目录同名时截断到错误层级。
            tail = parts[indices[-1] + 1 :]
            if tail:
                return os.path.join(anchor, *tail)
            return anchor
        return os.path.join(anchor, os.path.basename(raw.replace("\\", "/")))

    # 非字符串或空白路径值不做 str() 强转（避免把 123/大整数变成畸形文件名），直接按缺失处理。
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
        proj["sch_dir"] = _rel_under(proj["sch_dir"], "sch")
    else:
        proj.pop("sch_dir", None)

    data["project"] = proj
    return data


@dataclass
class SetResult:
    """一套断言集在全部变体上的表现。"""

    name: str
    path: str
    assertion_count: int = 0
    baseline_fail: list[str] = field(default_factory=list)
    baseline_real: list[str] = field(default_factory=list)
    baseline_other: list[str] = field(default_factory=list)
    baseline_errors: dict[str, str] = field(default_factory=dict)
    detected: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    per_defect: dict[str, list[str]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    layers: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        det = list(self.detected) if isinstance(self.detected, list) else []
        mis = list(self.missed) if isinstance(self.missed, list) else []
        layers_map = self.layers if isinstance(self.layers, dict) else {}
        by_layer: dict[str, dict[str, list[str]]] = {}
        if layers_map:
            for did in det:
                by_layer.setdefault(_safe_str(layers_map.get(did, "?")), {"detected": [], "missed": []})["detected"].append(_safe_str(did))
            for did in mis:
                by_layer.setdefault(_safe_str(layers_map.get(did, "?")), {"detected": [], "missed": []})["missed"].append(_safe_str(did))
        total_s = len(det) + len(mis)
        return {
            "name": _safe_str(self.name),
            "path": _safe_str(self.path),
            "assertion_count": self.assertion_count if type(self.assertion_count) is int else 0,
            "baseline_fail": [_safe_str(x) for x in self.baseline_fail] if isinstance(self.baseline_fail, list) else [],
            "baseline_real_defect_related": [_safe_str(x) for x in self.baseline_real] if isinstance(self.baseline_real, list) else [],
            "baseline_other": [_safe_str(x) for x in self.baseline_other] if isinstance(self.baseline_other, list) else [],
            "baseline_errors": {_safe_str(k): _safe_str(v) for k, v in self.baseline_errors.items()} if isinstance(self.baseline_errors, dict) else {},
            "detected": [_safe_str(x) for x in det],
            "missed": [_safe_str(x) for x in mis],
            "detection_rate": round(len(det) / total_s, 4) if total_s else 0.0,
            "by_layer": by_layer if isinstance(by_layer, dict) else {},
            "per_defect": {_safe_str(k): [_safe_str(x) for x in v] for k, v in self.per_defect.items() if isinstance(v, list)} if isinstance(self.per_defect, dict) else {},
            "errors": {_safe_str(k): _safe_str(v) for k, v in self.errors.items()} if isinstance(self.errors, dict) else {},
        }


def _coerce_path(value: object, label: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise ValueError(f"{label}必须是非空路径字符串或路径对象，实际为 {type(value).__name__}")
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise ValueError(f"{label}路径对象无效: {type(value).__name__}: {_safe_str(exc)}") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label}必须是非空字符串，实际为 {type(raw).__name__}")
    return raw


def _load_assertion_set(src_path: str) -> dict:
    """加载并校验断言集，避免畸形输入落到 AttributeError 等模糊异常。"""
    src_s = _coerce_path(src_path, "断言集路径")
    try:
        with open(src_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"断言集不可读或不是合法 JSON: {_safe_str(src_s)}: {_safe_str(exc)}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"断言集顶层必须是 JSON 对象: {_safe_str(src_s)}")
    project = data.get("project")
    if project is not None and not isinstance(project, dict):
        raise ValueError(f"断言集 project 必须是 JSON 对象: {_safe_str(src_s)}")
    load_assertions(src_s)
    return data


def _prepare_assertion_file(src_path: str, variant_dir: str, tag: str) -> str:
    vdir_s = _coerce_path(variant_dir, "variant_dir")
    if (
        not isinstance(tag, str)
        or not tag.strip()
        or tag in (".", "..")
        or "/" in tag
        or "\\" in tag
        or "\x00" in tag
        or os.path.basename(tag) != tag
    ):
        raise ValueError(f"断言文件标签非法（不得包含路径分隔符）: {_safe_str(tag)!r}")
    data = _load_assertion_set(src_path)
    data = _rewrite_project(data, vdir_s)
    out = os.path.join(vdir_s, f"assertions.{tag}.json")
    # ensure_ascii=True 产出纯 ASCII JSON：孤立代理等字符经 \uXXXX 无损转义，json.load 原样还原且不触发编码错误。
    _write_text_atomic(out, json.dumps(data, ensure_ascii=True, indent=2))
    return out


def evaluate_set(
    name: str,
    src_path: str,
    src_case: str,
    variants: dict[str, str],
    layers: dict[str, str] | None = None,
) -> SetResult:
    """评估一套断言集。

    variants: 缺陷编号 -> 变体案例目录（含对照组）
    layers:   缺陷编号 -> 所在层（netlist / pcb / bom / cpl / gerber / control）
    """
    if not isinstance(variants, dict):
        raise ValueError("variants 必须是 缺陷编号 -> 目录 的字典")
    if layers is not None and not isinstance(layers, dict):
        raise ValueError("layers 必须是字典或 None")

    src_s = _coerce_path(src_path, "断言集路径")
    res = SetResult(
        name=name if isinstance(name, str) else _safe_str(name),
        path=src_s,
        layers=dict(layers or {}),
    )

    res.assertion_count = len(_load_assertion_set(src_s)["assertions"])

    # 对照组编号随案例而变（案例 1 是 D00，案例 3 是 E00），按层识别而非写死编号
    control_id = next((d for d, l in res.layers.items() if l == "control"), None)
    if control_id is None:
        raise ValueError("缺陷集缺少对照组（layer=control），无法建立基线")
    if control_id not in variants:
        raise ValueError(f"缺陷集缺少对照组目录（{control_id}），无法建立基线")

    # 基线：原始案例
    base_path = _prepare_assertion_file(src_s, variants[control_id], "base")
    base_report = run_case(variants[control_id], base_path)
    base_fails = [r for r in base_report.results if r.verdict == Verdict.FAIL]
    res.baseline_fail = sorted(_safe_str(r.assertion_id) for r in base_fails)
    res.baseline_real = sorted(_safe_str(r.assertion_id) for r in base_fails if _is_real_defect_related(r))
    res.baseline_other = sorted(_safe_str(r.assertion_id) for r in base_fails if not _is_real_defect_related(r))
    base_rows = base_report.results if isinstance(base_report.results, list) else []
    res.baseline_errors = {
        _safe_str(r.assertion_id): _safe_str(r.note)
        for r in base_rows if getattr(r, "verdict", None) == Verdict.ERROR
    }
    base_ids = set(res.baseline_fail)

    for did, vdir in variants.items():
        dkey = did if isinstance(did, str) else _safe_str(did)
        if did == control_id or dkey == control_id:
            continue
        try:
            af = _prepare_assertion_file(src_s, vdir, "run")
            report = run_case(vdir, af)
        except Exception as exc:
            res.errors[dkey] = f"{type(exc).__name__}: {_safe_str(exc)}"
            res.missed.append(dkey)
            continue
        rep_rows = report.results if isinstance(report.results, list) else []
        new = sorted(
            _safe_str(r.assertion_id)
            for r in rep_rows
            if getattr(r, "verdict", None) == Verdict.FAIL and r.assertion_id not in base_ids
        )
        res.per_defect[dkey] = new
        if new:
            res.detected.append(dkey)
        else:
            res.missed.append(dkey)

    res.detected.sort()
    res.missed.sort()
    return res


def run_quality(
    src_case: str,
    work_dir: str,
    assertion_sets: dict[str, str],
    defect_ids: list[str] | None = None,
) -> dict:
    """生成变体并评估全部断言集。"""
    if not isinstance(assertion_sets, dict) or not assertion_sets:
        raise ValueError("没有可比较的断言集，至少需要 1 个断言集")
    src_s = _coerce_path(src_case, "src_case")
    work_s = _coerce_path(work_dir, "work_dir")
    src_abs = Path(src_s).resolve()
    work_abs = Path(work_s).resolve()
    if (
        work_abs == src_abs
        or work_abs.is_relative_to(src_abs)
        or src_abs.is_relative_to(work_abs)
    ):
        raise ValueError(
            "质量量化工作目录不能与源案例目录重叠（相同、位于源案例内或包含源案例）: "
            f"case={_safe_str(src_s)}, work={_safe_str(work_s)}"
        )
    # 先校验全部断言集，避免畸形输入在生成全部缺陷变体后才失败、留下无效工作目录。
    for name, path in assertion_sets.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"断言集名称必须是非空字符串: {name!r}")
        _load_assertion_set(path)
    pool = defects_for(src_s)
    if defect_ids is not None:
        if isinstance(defect_ids, (str, bytes)) or not isinstance(defect_ids, (list, tuple)):
            raise ValueError(
                f"defect_ids 必须是缺陷编号列表，实际为 {type(defect_ids).__name__}"
            )
        if not defect_ids:
            raise ValueError("defect_ids 为空列表，不会静默放大为全部缺陷；如需全部请传 None")
        if not all(isinstance(i, str) and i.strip() for i in defect_ids):
            raise ValueError("defect_ids 中的缺陷编号必须是非空字符串")
        known = {d.id for d in pool}
        unknown = [i for i in defect_ids if i not in known]
        if unknown:
            raise ValueError(f"未知的缺陷编号 {unknown}；该案例可选: {sorted(known)}")
    defects = [d for d in pool if defect_ids is None or d.id in defect_ids]
    if not any(d.layer == "control" for d in defects):
        raise ValueError("所选缺陷集缺少对照组（layer=control），无法建立基线")
    variants: dict[str, str] = {}
    layers: dict[str, str] = {}
    for d in defects:
        vdir = os.path.join(work_s, d.id)
        make_variant(src_s, vdir, d)
        variants[d.id] = vdir
        layers[d.id] = d.layer

    results = [
        evaluate_set(name, path, src_s, variants, layers)
        for name, path in assertion_sets.items()
    ]
    injected = [d.id for d in defects if d.layer != "control"]
    return {
        "injected": injected,
        "layers": layers,
        "results": [r.to_dict() for r in results],
    }


# 已归档的模型生成断言集（docs/model-runs/），名称对应运行记录里的模型名
ARCHIVED_MODEL_SETS: list[tuple[str, str]] = [
    ("gpt-6.2-astra", "docs/model-runs/breath-led.generated.json"),
    ("gpt-6.2-sol", "docs/model-runs/breath-led.generated.sol.json"),
    ("deepseek-flash", "docs/model-runs/breath-led.generated.deepseek-flash.json"),
    ("deepseek-v4-pro", "docs/model-runs/breath-led.generated.deepseek-v4-pro.json"),
]


def default_sets(case_dir: str, repo_root: str) -> dict[str, str]:
    """默认比较集合：手写断言集 + 已归档的模型生成断言集。"""
    sets: dict[str, str] = {"手写断言集": os.path.join(case_dir, "assertions.json")}
    for name, rel in ARCHIVED_MODEL_SETS:
        path = os.path.join(repo_root, *rel.split("/"))
        if os.path.isfile(path):
            sets[name] = path
    return sets


def render_report(study: dict) -> str:
    if not isinstance(study, dict):
        raise ValueError("质量量化报告数据必须是 dict")

    def _lst(v: object) -> list:
        return v if isinstance(v, list) else []

    def _dct(v: object) -> dict:
        return v if isinstance(v, dict) else {}

    def _pct(v: object) -> str:
        if isinstance(v, bool):
            return "0.0%"
        try:
            num = float(v)  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            return "0.0%"
        if not math.isfinite(num):
            return "0.0%"
        return f"{num * 100:.1f}%"

    injected = _lst(study.get("injected"))
    raw_results = study.get("results")
    results = [r for r in (raw_results if isinstance(raw_results, list) else []) if isinstance(r, dict)]

    lines: list[str] = []
    lines.append("# 断言集质量量化报告")
    lines.append("")
    lines.append(f"> 同一批 {len(injected)} 种注入缺陷，用于比较不同断言集的检出能力。")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 断言集 | 断言数 | 基线 FAIL | 命中已知位号或网络 | 其余基线 FAIL | 注入检出 | 检出率 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in results:
        det = _lst(r.get("detected"))
        mis = _lst(r.get("missed"))
        total = len(det) + len(mis)
        lines.append(
            f"| {_md_cell(r.get('name', ''))} | {_md_cell(r.get('assertion_count', 0))} | {len(_lst(r.get('baseline_fail')))} | "
            f"{len(_lst(r.get('baseline_real_defect_related')))} | {len(_lst(r.get('baseline_other')))} | "
            f"{len(det)} / {total} | {_pct(r.get('detection_rate', 0.0))} |"
        )
    lines.append("")
    lines.append("## 分层检出率（区分「口径差异」与「能力差异」）")
    lines.append("")
    lines.append("| 断言集 | 非 PCB 层（网表/BOM/坐标/Gerber） | PCB 层 |")
    lines.append("|---|---|---|")
    for r in results:
        bl = _dct(r.get("by_layer"))
        pcb_bl = _dct(bl.get("pcb"))
        non_pcb_det = sum(len(_lst(_dct(v).get("detected"))) for k, v in bl.items() if k != "pcb")
        non_pcb_tot = sum(
            len(_lst(_dct(v).get("detected"))) + len(_lst(_dct(v).get("missed")))
            for k, v in bl.items() if k != "pcb"
        )
        pcb_det = len(_lst(pcb_bl.get("detected")))
        pcb_tot = len(_lst(pcb_bl.get("detected"))) + len(_lst(pcb_bl.get("missed")))
        lines.append(
            f"| {_md_cell(r.get('name', ''))} | {non_pcb_det} / {non_pcb_tot} | {pcb_det} / {pcb_tot} |"
        )
    lines.append("")
    lines.append("## 逐缺陷检出情况")
    lines.append("")
    header = "| 缺陷 | " + " | ".join(_md_cell(r.get("name", "")) for r in results) + " |"
    lines.append(header)
    lines.append("|---" * (len(results) + 1) + "|")
    for did in injected:
        cells = []
        for r in results:
            pd = _dct(r.get("per_defect"))
            try:
                hit = pd.get(did) or []
            except TypeError:
                hit = []
            hit_l = _lst(hit)
            cells.append(_md_cell(", ".join(_safe_str(h) for h in hit_l)) if hit_l else "—")
        lines.append(f"| {_md_cell(did)} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 关键发现")
    lines.append("")

    # 全部断言集共同漏检的缺陷 —— 通常是意图盲区，而非某一套断言集的缺陷
    if results:
        common = { _safe_str(x) for x in _lst(results[0].get("missed")) }
        for r in results[1:]:
            common &= {_safe_str(x) for x in _lst(r.get("missed"))}
        if common:
            lines.append(
                f"- **所有断言集共同漏检**：{', '.join(sorted(common))}。"
            )
        else:
            lines.append("- 没有所有断言集共同漏检的缺陷。")

    # 非 PCB 层能力对比
    non_pcb: list[tuple[str, int, int]] = []
    for r in results:
        bl = _dct(r.get("by_layer"))
        det = sum(len(_lst(_dct(v).get("detected"))) for k, v in bl.items() if k != "pcb")
        tot = sum(len(_lst(_dct(v).get("detected"))) + len(_lst(_dct(v).get("missed"))) for k, v in bl.items() if k != "pcb")
        non_pcb.append((r.get("name", ""), det, tot))
    if non_pcb:
        best = max(non_pcb, key=lambda x: x[1])
        worst = min(non_pcb, key=lambda x: x[1])
        if best[1:] == worst[1:]:
            lines.append(f"- 所有断言集的非 PCB 层检出均为 {best[1]}/{best[2]}。")
        else:
            lines.append(
                f"- **非 PCB 层检出能力**：最高 {_md_text(best[0])}（{best[1]}/{best[2]}），"
                f"最低 {_md_text(worst[0])}（{worst[1]}/{worst[2]}）。"
            )

    lines.append("")
    lines.append("## 口径说明")
    lines.append("")
    lines.append("- 基线含原始工程的真实缺陷。R5、R6、R7 和 N2_TH 的命中用于初筛，误报率需另行复核。")
    lines.append("- 检出按基线之外的新 FAIL 计数。逐缺陷表给出断言编号，可据此复核新 FAIL 是否确由注入引起。")
    lines.append("")
    for r in results:
        for assertion_id, reason in _dct(r.get("baseline_errors")).items():
            lines.append(
                f"- {_md_text(r.get('name', ''))} 在对照组的断言 `{_md_text(assertion_id)}` 求值出错：{_md_text(reason)}"
            )
        if r.get("errors"):
            lines.append(f"- ⚠️ {_md_text(r.get('name', ''))} 执行出错：{_md_text(r['errors'])}")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"
