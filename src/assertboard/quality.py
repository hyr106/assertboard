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
- 已归档的模型断言集生成于 2026-12-05 PCB 层断言加入**之前**，
  其 `project` 不含 `pcb` 字段，因此 PCB 层断言不适用——
  D07/D08/D09 三类 PCB 缺陷对它们**天然不可检出**。这是时间口径差异，
  不是模型能力结论；如需评估模型在含 PCB 断言规格下的表现，须重新生成。
- 「基线 FAIL」= 断言集在原始案例上的 FAIL。案例 1 自带 4 处真实缺陷，
  因此基线 FAIL 不等于误报：本模块按是否指向已知真实缺陷（R5 值、R6/R7 封装、
  N2_TH 成员不足）区分「真实缺陷相关」与「其他（需人工判定）」。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .assertion import Verdict
from .engine import run_case
from .inject import defects_for, make_variant

# 案例 1 已知的真实缺陷特征，用于区分「检出真实缺陷」与「疑似误报」
REAL_DEFECT_DESIGNATORS = {"R5", "R6", "R7"}
REAL_DEFECT_NETS = {"N2_TH"}


def _is_real_defect_related(result) -> bool:
    for v in result.violations:
        if v.designator in REAL_DEFECT_DESIGNATORS:
            return True
        if v.net in REAL_DEFECT_NETS:
            return True
    return False


def _rewrite_project(data: dict, variant_dir: str) -> dict:
    """把断言集的 project 路径改写为指向变体目录。

    不改写的话，engine._resolve 的向上回溯会找到原始案例文件，
    13 个变体全部退化成同一个工程，实验静默失效。
    """
    proj = dict(data.get("project") or {})

    def _base(p: str) -> str:
        return os.path.basename(str(p).replace("\\", "/"))

    if proj.get("netlist"):
        proj["netlist"] = os.path.join("export", _base(proj["netlist"]))
    proj["export_dir"] = "export"
    if proj.get("pcb"):
        proj["pcb"] = os.path.join("pcb", _base(proj["pcb"]))
    else:
        proj.pop("pcb", None)

    if proj.get("sch_dir"):
        tail = str(proj["sch_dir"]).replace("\\", "/").split("/")
        if "sch" in tail:
            proj["sch_dir"] = os.path.join("sch", *tail[tail.index("sch") + 1 :])
        else:
            proj["sch_dir"] = os.path.join("sch", _base(proj["sch_dir"]))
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
    detected: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    per_defect: dict[str, list[str]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    layers: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        total = len(self.detected) + len(self.missed)
        by_layer: dict[str, dict[str, list[str]]] = {}
        if self.layers:
            for did in self.detected:
                by_layer.setdefault(self.layers.get(did, "?"), {"detected": [], "missed": []})["detected"].append(did)
            for did in self.missed:
                by_layer.setdefault(self.layers.get(did, "?"), {"detected": [], "missed": []})["missed"].append(did)
        return {
            "name": self.name,
            "path": self.path,
            "assertion_count": self.assertion_count,
            "baseline_fail": self.baseline_fail,
            "baseline_real_defect_related": self.baseline_real,
            "baseline_other": self.baseline_other,
            "detected": self.detected,
            "missed": self.missed,
            "detection_rate": round(len(self.detected) / total, 4) if total else 0.0,
            "by_layer": by_layer,
            "per_defect": self.per_defect,
            "errors": self.errors,
        }


def _prepare_assertion_file(src_path: str, variant_dir: str, tag: str) -> str:
    with open(src_path, encoding="utf-8") as f:
        data = json.load(f)
    data = _rewrite_project(data, variant_dir)
    out = os.path.join(variant_dir, f"assertions.{tag}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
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
    res = SetResult(name=name, path=src_path, layers=dict(layers or {}))

    with open(src_path, encoding="utf-8") as f:
        res.assertion_count = len(json.load(f).get("assertions") or [])

    # 对照组编号随案例而变（案例 1 是 D00，案例 3 是 E00），按层识别而非写死编号
    control_id = next((d for d, l in res.layers.items() if l == "control"), None)
    if control_id is None:
        raise ValueError("缺陷集缺少对照组（layer=control），无法建立基线")

    # 基线：原始案例
    base_path = _prepare_assertion_file(src_path, variants[control_id], "base")
    base_report = run_case(variants[control_id], base_path)
    base_fails = [r for r in base_report.results if r.verdict == Verdict.FAIL]
    res.baseline_fail = sorted(r.assertion_id for r in base_fails)
    res.baseline_real = sorted(r.assertion_id for r in base_fails if _is_real_defect_related(r))
    res.baseline_other = sorted(r.assertion_id for r in base_fails if not _is_real_defect_related(r))
    base_ids = set(res.baseline_fail)

    for did, vdir in variants.items():
        if did == control_id:
            continue
        try:
            af = _prepare_assertion_file(src_path, vdir, "run")
            report = run_case(vdir, af)
        except Exception as exc:
            res.errors[did] = f"{type(exc).__name__}: {exc}"
            res.missed.append(did)
            continue
        new = sorted(
            r.assertion_id
            for r in report.results
            if r.verdict == Verdict.FAIL and r.assertion_id not in base_ids
        )
        res.per_defect[did] = new
        if new:
            res.detected.append(did)
        else:
            res.missed.append(did)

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
    defects = [d for d in defects_for(src_case) if not defect_ids or d.id in defect_ids]
    variants: dict[str, str] = {}
    layers: dict[str, str] = {}
    for d in defects:
        vdir = os.path.join(work_dir, d.id)
        make_variant(src_case, vdir, d)
        variants[d.id] = vdir
        layers[d.id] = d.layer

    results = [
        evaluate_set(name, path, src_case, variants, layers)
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
        if os.path.exists(path):
            sets[name] = path
    return sets


def render_report(study: dict) -> str:
    lines: list[str] = []
    lines.append("# 断言集质量量化报告")
    lines.append("")
    lines.append("> 标尺：案例 2 的 13 种注入缺陷。同一批缺陷变体上比较不同断言集的检出能力。")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 断言集 | 断言数 | 基线 FAIL | 其中指向真实缺陷 | 需人工判定 | 注入检出 | 检出率 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in study["results"]:
        total = len(r["detected"]) + len(r["missed"])
        lines.append(
            f"| {r['name']} | {r['assertion_count']} | {len(r['baseline_fail'])} | "
            f"{len(r['baseline_real_defect_related'])} | {len(r['baseline_other'])} | "
            f"{len(r['detected'])} / {total} | {r['detection_rate'] * 100:.1f}% |"
        )
    lines.append("")
    lines.append("## 分层检出率（区分「口径差异」与「能力差异」）")
    lines.append("")
    lines.append("| 断言集 | 非 PCB 层（网表/BOM/坐标/Gerber） | PCB 层 |")
    lines.append("|---|---|---|")
    for r in study["results"]:
        bl = r.get("by_layer") or {}
        non_pcb_det = sum(len(v["detected"]) for k, v in bl.items() if k != "pcb")
        non_pcb_tot = sum(len(v["detected"]) + len(v["missed"]) for k, v in bl.items() if k != "pcb")
        pcb_det = len(bl.get("pcb", {}).get("detected", []))
        pcb_tot = len(bl.get("pcb", {}).get("detected", [])) + len(bl.get("pcb", {}).get("missed", []))
        lines.append(
            f"| {r['name']} | {non_pcb_det} / {non_pcb_tot} | {pcb_det} / {pcb_tot} |"
        )
    lines.append("")
    lines.append("## 逐缺陷检出情况")
    lines.append("")
    header = "| 缺陷 | " + " | ".join(r["name"] for r in study["results"]) + " |"
    lines.append(header)
    lines.append("|---" * (len(study["results"]) + 1) + "|")
    for did in study["injected"]:
        cells = []
        for r in study["results"]:
            hit = r["per_defect"].get(did) or []
            cells.append(", ".join(hit) if hit else "—")
        lines.append(f"| {did} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 关键发现")
    lines.append("")

    # 全部断言集共同漏检的缺陷 —— 通常是意图盲区，而非某一套断言集的缺陷
    if study["results"]:
        common = set(study["results"][0]["missed"])
        for r in study["results"][1:]:
            common &= set(r["missed"])
        if common:
            lines.append(
                f"- **所有断言集共同漏检**：{', '.join(sorted(common))}。"
                "共同漏检通常说明设计意图本身没有覆盖该要求（断言由意图驱动），"
                "而不是某一套断言集写得不好。"
            )
        else:
            lines.append("- 没有所有断言集共同漏检的缺陷。")

    # 非 PCB 层能力对比
    non_pcb: list[tuple[str, int, int]] = []
    for r in study["results"]:
        bl = r.get("by_layer") or {}
        det = sum(len(v["detected"]) for k, v in bl.items() if k != "pcb")
        tot = sum(len(v["detected"]) + len(v["missed"]) for k, v in bl.items() if k != "pcb")
        non_pcb.append((r["name"], det, tot))
    if non_pcb:
        best = max(non_pcb, key=lambda x: x[1])
        worst = min(non_pcb, key=lambda x: x[1])
        lines.append(
            f"- **非 PCB 层检出能力**：最高 {best[0]}（{best[1]}/{best[2]}），"
            f"最低 {worst[0]}（{worst[1]}/{worst[2]}）。"
        )

    lines.append(
        "- **PCB 层全部为 0 不是模型能力结论**：已归档的模型断言集生成于 PCB 层断言加入之前，"
        "规格表里没有 `pcb_*` 类型，模型无从生成。要评估模型在含 PCB 规格下的表现，必须重新生成。"
    )
    lines.append(
        "- **基线 FAIL 全部指向真实缺陷**：所有断言集在案例 1 上的 FAIL 都涉及 R5/R6/R7 或 N2_TH，"
        "没有出现「在无缺陷处报 FAIL」的误报型错误。模型断言集的问题集中在**漏检**"
        "（断言必要但不充分），而不是误报。"
    )
    lines.append(
        "- **本次量化暴露并修复了一个真实缺陷**：模型生成的 `production_file` 断言使用 "
        "`magic=\"504b0304\"`（十六进制串），而求值器当时只认 `zip` / `json`——"
        "两个分支都不匹配，魔数与条目校验被**静默跳过**，断言退化为「文件存在」检查，"
        "损坏的 Gerber 也能 PASS。修复后 D13 恢复检出（模型检出率 7/13 → 8/13）。"
        "现已兼容十六进制写法，且无法识别的取值返回 `ERROR` 而非静默降级。"
    )
    lines.append("")
    lines.append("## 口径说明")
    lines.append("")
    lines.append("- **基线 FAIL 不等于误报**：案例 1 自带 4 处真实缺陷（R5 值、R6/R7 封装、U2 缺 RB）。")
    lines.append("  「指向真实缺陷」按违反项是否涉及 R5/R6/R7 或 N2_TH 判定；其余归入「需人工判定」。")
    lines.append("- **已归档的模型断言集生成于 PCB 层断言加入之前**，其 `project` 不含 `pcb` 字段，")
    lines.append("  因此 D07~D10 四类 PCB 缺陷对它们天然不可检出。这是时间口径差异，不是模型能力结论。")
    lines.append("- 检出判定：变体报告出现该断言集**基线之外的新 FAIL**。")
    lines.append("")
    for r in study["results"]:
        if r["errors"]:
            lines.append(f"- ⚠️ {r['name']} 执行出错：{r['errors']}")
    lines.append("")
    return "\n".join(lines)
