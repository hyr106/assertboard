"""去耦距离能力验证实验（`pcb_pad_distance`）。

为什么是「能力验证实验」，而不是案例注入实验
--------------------------------------------
三个案例的意图**都没有规定去耦距离阈值**；案例 4 的 `intent.md` 甚至明写
「本板不含去耦距离几何断言（`< 5mm` 属既有缺口，本轮不补）」。
按项目纪律（案例 1 的 `D02`、案例 4 的 `D1-10a` 过度规定），
**没有意图依据就不能把断言加进案例断言集**。
（2026-12-05 注：D02 是在设计方确认交付要求后才补意图依据转为检出的，
与本实验不同——去耦距离阈值至今仍无意图依据，因此仍不进任何案例。）

因此本实验只验证引擎能力，并且全程不改动任何案例文件：

1. 在**未改动的真实板**上测出实际距离——这本身就是工程师想要的信息；
2. 用**真实文件级注入**把去耦电容挪到板框内离目标引脚最远的一角，
   回读校验注入确实生效（脚本跑完不等于注入生效），
   再用同一阈值求值，验证判定会翻转；
3. 全程**只求值 `pcb_pad_distance` 这一条**，不跑案例的完整断言集：
   挪动器件必然让 `pcb_cpl_match` 等断言连带 FAIL，那与本实验要验证的能力无关。

阈值来源：实验设定的经验值（5mm 为常见去耦布局经验，15mm 为「不至于在板子另一头」的宽松界），
**不是任何案例的设计意图**，因此本实验的结论不能直接变成案例断言。

用法：

    PYTHONPATH=src python tools/exp_decoupling_distance.py \
        --json docs/decoupling-distance/result.json \
        --md   docs/decoupling-distance/report.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from assertboard import harden_stdio_encoding  # noqa: E402
from assertboard.assertion import Assertion  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence.pcb import load_pcb  # noqa: E402
from assertboard.inject import InjectionError, _rewrite_pcb  # noqa: E402

MIL = 0.0254

# 阈值由实验设定，**不是任何案例的意图**。
THRESHOLDS = [5.0, 15.0]

PAIRS = [
    {
        "case": "i2c-pullup-min",
        "role": "去耦电容 C1 ↔ U1 电源引脚（VCC，pin8）",
        "from": {"designator": "C1"},
        "to": {"designator": "U1", "pin": "8"},
        "move": "C1",
    },
    {
        "case": "ldo-3v3-min",
        "role": "输入电容 C1 ↔ U1 VIN 引脚（pin3）",
        "from": {"designator": "C1"},
        "to": {"designator": "U1", "pin": "3"},
        "move": "C1",
    },
    {
        "case": "ldo-3v3-min",
        "role": "输出电容 C2 ↔ U1 3V3 引脚（pin2）",
        "from": {"designator": "C2"},
        "to": {"designator": "U1", "pin": "2"},
        "move": "C2",
    },
]


# 报告里要写「拓扑断言看不见距离」，这句话必须现场核对而不是空口断言。
TOPOLOGY_CLAIMS = [
    ("i2c-pullup-min", ["C1-7c"]),
    ("ldo-3v3-min", ["D1-8a", "D1-8b"]),
]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def pcb_path(case: str) -> str:
    return os.path.join(ROOT, "cases", case, "pcb", "PCB1.epcb2")


def make_ctx(case: str, pcb: str) -> Context:
    case_dir = os.path.join(ROOT, "cases", case)
    return Context(
        case_dir=case_dir,
        netlist_path=os.path.join(case_dir, "export", f"{case}-netlist.net"),
        export_dir=os.path.join(case_dir, "export"),
        pcb_path=pcb,
    )


def assertion(pair: dict, max_mm: float) -> Assertion:
    return Assertion.from_dict(
        {
            "id": f"EXP-{pair['case']}-{pair['move']}",
            "kind": "pcb_pad_distance",
            "description": pair["role"],
            "source": "能力验证实验设定的阈值（非案例意图）",
            "params": {"from": pair["from"], "to": pair["to"], "max_mm": max_mm},
        }
    )


def min_dist(board, src: dict, dst: dict) -> float:
    """独立实现一遍最小中心距，用来交叉核对求值器给出的数字。"""
    pa = [p for p in board.pads_of(src["designator"]) if not src.get("pin") or p.pin == str(src["pin"])]
    pb = [p for p in board.pads_of(dst["designator"]) if not dst.get("pin") or p.pin == str(dst["pin"])]
    return min(math.hypot(x.x_mil - y.x_mil, x.y_mil - y.y_mil) * MIL for x in pa for y in pb)


def farthest_corner(board, dst: dict) -> tuple[float, float]:
    """板框内（内缩 2mm）离目标引脚最远的角，返回 mil 坐标。"""
    bbox = board.bbox_mil
    if bbox is None:
        raise InjectionError("PCB 中没有板框，无法确定挪动目标点")
    x0, y0, x1, y1 = bbox
    inset = 2.0 / MIL
    targets = [p for p in board.pads_of(dst["designator"]) if not dst.get("pin") or p.pin == str(dst["pin"])]
    if not targets:
        raise InjectionError(f"目标引脚在板上找不到: {dst}")
    best = None
    for cx in (x0 + inset, x1 - inset):
        for cy in (y0 + inset, y1 - inset):
            d = min(math.hypot(cx - t.x_mil, cy - t.y_mil) for t in targets)
            if best is None or d > best[0]:
                best = (d, cx, cy)
    return best[1], best[2]


def evidence_distance(ev: str) -> float:
    """从求值器证据里取出中心距，用于与独立实现交叉核对。"""
    m = re.search(r"中心距 ([0-9.]+)mm", ev)
    if not m:
        raise InjectionError(f"求值器证据里没有中心距，无法交叉核对: {ev}")
    return float(m.group(1))


def move_component(path: str, designator: str, x_mil: float, y_mil: float) -> None:
    """真实文件级注入：改写 COMPONENT 记录的 x / y（焊盘绝对坐标随之改变）。"""

    def fn(head: dict, body: dict):
        if head.get("type") != "COMPONENT" or head.get("_designator") != designator:
            return None
        new = dict(body)
        new["x"] = x_mil
        new["y"] = y_mil
        return new

    _rewrite_pcb(path, fn)


def run_pair(pair: dict, work: str) -> dict:
    case = pair["case"]
    src_pcb = pcb_path(case)
    before_hash = sha256(src_pcb)

    control_board = load_pcb(src_pcb)
    control_dist = min_dist(control_board, pair["from"], pair["to"])

    # ---- 变体：把电容挪到最远的一角 ----
    variant_pcb = os.path.join(work, f"{case}-{pair['move']}-moved.epcb2")
    shutil.copy(src_pcb, variant_pcb)
    tx, ty = farthest_corner(control_board, pair["to"])
    move_component(variant_pcb, pair["move"], tx, ty)

    # 回读校验：脚本跑完不等于注入生效
    variant_board = load_pcb(variant_pcb)
    comp = variant_board.components.get(pair["move"])
    if comp is None:
        raise InjectionError(f"注入后 PCB 上找不到 {pair['move']}")
    if abs(comp.x_mil - tx) > 1e-6 or abs(comp.y_mil - ty) > 1e-6:
        raise InjectionError(
            f"{pair['move']} 坐标注入未生效：期望 ({tx}, {ty})，实际 ({comp.x_mil}, {comp.y_mil})"
        )
    variant_dist = min_dist(variant_board, pair["from"], pair["to"])
    if variant_dist <= control_dist:
        raise InjectionError(
            f"注入后距离未变大（{control_dist:.3f} → {variant_dist:.3f}），注入无效"
        )

    # ---- 求值：同一阈值下，对照组与变体的判定 ----
    control_ctx = make_ctx(case, src_pcb)
    variant_ctx = make_ctx(case, variant_pcb)
    rows = []
    for max_mm in THRESHOLDS:
        rc = evaluate(assertion(pair, max_mm), control_ctx)
        rv = evaluate(assertion(pair, max_mm), variant_ctx)
        for label, res, expect in (
            ("对照组", rc, control_dist),
            ("变体", rv, variant_dist),
        ):
            if res.verdict.value not in ("PASS", "FAIL"):
                raise InjectionError(f"{label} 判定异常（应为 PASS/FAIL）: {res.verdict.value} / {res.note}")
            got = evidence_distance(res.evidence)
            if abs(got - expect) > 0.001:
                raise InjectionError(
                    f"{label} 求值器与独立实现给出的距离不一致：{got:.3f} vs {expect:.3f}"
                )
        rows.append(
            {
                "max_mm": max_mm,
                "control_verdict": rc.verdict.value,
                "variant_verdict": rv.verdict.value,
                "control_evidence": rc.evidence,
                "variant_evidence": rv.evidence,
            }
        )

    if sha256(src_pcb) != before_hash:
        raise InjectionError("源案例 PCB 文件被修改，实验必须只读源工程")

    return {
        "case": case,
        "role": pair["role"],
        "from": pair["from"],
        "to": pair["to"],
        "moved_designator": pair["move"],
        "moved_to_mm": [round(tx * MIL, 3), round(ty * MIL, 3)],
        "control_distance_mm": round(control_dist, 3),
        "variant_distance_mm": round(variant_dist, 3),
        "verdicts": rows,
        "source_pcb_sha256": before_hash,
        "source_pcb_unmodified": True,
    }


def verify_topology_claims() -> list[dict]:
    """现场跑案例，确认「与去耦相关的拓扑断言都是 PASS」这句话成立。"""
    from assertboard.engine import run_case

    out: list[dict] = []
    for case, ids in TOPOLOGY_CLAIMS:
        report = run_case(os.path.join(ROOT, "cases", case))
        by_id = {r.assertion_id: r for r in report.results}
        for aid in ids:
            r = by_id.get(aid)
            if r is None:
                raise InjectionError(f"{case} 的断言集里找不到 {aid}，报告中的拓扑结论无法核对")
            if r.verdict.value != "PASS":
                raise InjectionError(
                    f"{case} 的 {aid} 判定为 {r.verdict.value}（不是 PASS），报告中的拓扑结论不成立"
                )
            out.append(
                {
                    "case": case,
                    "id": aid,
                    "kind": r.kind,
                    "verdict": r.verdict.value,
                    "description": r.description,
                }
            )
    return out


def render_report(result: dict) -> str:
    lines: list[str] = []
    lines.append("# 去耦距离能力验证实验（`pcb_pad_distance`）")
    lines.append("")
    lines.append("> **本实验验证的是引擎能力，不是任何案例的验收结论。**")
    lines.append("> 三个案例的意图都没有规定去耦距离阈值（案例 4 的 `intent.md` 明写「本板不含去耦距离几何断言」），")
    lines.append("> 按项目纪律，没有意图依据就不能把断言加进案例断言集。")
    lines.append("> 阈值 5mm / 15mm 是**实验设定的经验值**，不是设计意图。")
    lines.append("")
    lines.append("## 实验做法")
    lines.append("")
    lines.append("1. 在**未改动的真实板**上测出焊盘最小中心距（只读，源文件哈希已校验未变）；")
    lines.append("2. **真实文件级注入**：改写 `.epcb2` 中电容的 `COMPONENT` 记录坐标，")
    lines.append("   把它挪到板框内（内缩 2mm）离目标引脚最远的一角；")
    lines.append("3. **回读校验**：重新解析 PCB，确认器件坐标确实变了、距离确实变大，否则实验判为无效；")
    lines.append("4. 只求值 `pcb_pad_distance` 这一条，**不跑案例完整断言集**")
    lines.append("   （挪动器件必然让 `pcb_cpl_match` 等断言连带 FAIL，与本实验要验证的能力无关）；")
    lines.append("5. **距离交叉核对**：脚本内另写一份独立的最小中心距实现，与求值器证据里的数字逐项比对，")
    lines.append("   偏差超过 0.001mm 即判实验无效；")
    lines.append("6. **拓扑结论现场核对**：报告里「拓扑断言都是 PASS」这句话由脚本现场跑案例确认，")
    lines.append("   对应断言不 PASS 即判实验无效。")
    lines.append("")
    lines.append("## 实测结果")
    lines.append("")
    lines.append("| 案例 | 配对 | 原始距离 | 5mm 判定 | 15mm 判定 | 挪远后距离 | 5mm | 15mm |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in result["pairs"]:
        v = {row["max_mm"]: row for row in r["verdicts"]}
        lines.append(
            f"| `{r['case']}` | {r['role']} | {r['control_distance_mm']:.3f}mm "
            f"| {v[5.0]['control_verdict']} | {v[15.0]['control_verdict']} "
            f"| {r['variant_distance_mm']:.3f}mm "
            f"| {v[5.0]['variant_verdict']} | {v[15.0]['variant_verdict']} |"
        )
    lines.append("")
    lines.append("## 这组数字说明什么")
    lines.append("")
    lines.append("**能力可用**：真实板上能测出距离；文件级注入后同一阈值下的判定发生翻转")
    lines.append("（15mm 一列：原始板 PASS、挪远后 FAIL），说明判定确实由几何证据驱动，不是常数。")
    lines.append("")
    lines.append("**一个拓扑断言看不到的真实信息**：按 5mm 经验值——")
    for r in result["pairs"]:
        v5 = {row["max_mm"]: row for row in r["verdicts"]}[5.0]["control_verdict"]
        if v5 == "FAIL":
            lines.append(
                f"- `{r['case']}` 的 {r['role']} 实测 **{r['control_distance_mm']:.3f}mm**，超出 5mm；"
            )
        else:
            lines.append(
                f"- `{r['case']}` 的 {r['role']} 实测 {r['control_distance_mm']:.3f}mm，在 5mm 内；"
            )
    lines.append("")
    lines.append("这些板子上与去耦相关的拓扑断言全部 PASS（脚本现场核对过，见 `topology_context`）：")
    for t in result.get("topology_context", []):
        lines.append(f"- `{t['case']}` `{t['id']}`（{t['kind']}）{t['verdict']}：{t['description']}")
    lines.append("")
    lines.append("但**电容离电源引脚有多远，拓扑断言完全看不见**。这正是本类断言要补的缺口。")
    lines.append("")
    lines.append("## 为什么不能把它直接变成案例断言")
    lines.append("")
    lines.append("- **阈值不是意图**：5mm 是经验值，写进断言集就等于凭空给设计加了一条意图之外的约束")
    lines.append("  （案例 4 的 `D1-10a` 已经犯过一次「断言过度规定」）。")
    lines.append("- **超限不等于缺陷**：案例 3 的 C1 放在底层并旋转 90° 是 `intent.md`「故意为之」的验证安排，")
    case3 = next((r for r in result["pairs"] if r["case"] == "i2c-pullup-min"), None)
    if case3 is not None:
        lines.append(
            f"  {case3['control_distance_mm']:.3f}mm 是该安排的结果；是否接受由工程师判断，引擎只负责把证据摆出来。"
        )
    else:
        lines.append("  实测距离是该安排的结果；是否接受由工程师判断，引擎只负责把证据摆出来。")
    lines.append("- 因此本实验**不修改任何案例的断言集**，`tests/test_pcb_pad_distance.py::test_not_used_by_any_case`")
    lines.append("  把这条纪律锁住。")
    lines.append("")
    lines.append("## 局限（如实说明）")
    lines.append("")
    lines.append("- 距离是**焊盘中心的 2D 距离**，不含焊盘尺寸、层间过孔与回路面积；")
    lines.append("  电容在底层、经 via 回到顶层时，2D 距离会**低估**真实回路长度（证据里会写明两层）。")
    lines.append("- 只在两块 2 层自建板上验证过；4 层板、内电层未覆盖。")
    lines.append("- 阈值需要工程师按实际电源完整性与 EMI 要求确定，本实验不提供推荐值。")
    lines.append("")
    lines.append("## 复现")
    lines.append("")
    lines.append("```bash")
    lines.append("PYTHONPATH=src python tools/exp_decoupling_distance.py \\")
    lines.append("    --json docs/decoupling-distance/result.json \\")
    lines.append("    --md   docs/decoupling-distance/report.md")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    harden_stdio_encoding()
    ap = argparse.ArgumentParser(description="去耦距离能力验证实验")
    ap.add_argument("--json", default=os.path.join(ROOT, "docs", "decoupling-distance", "result.json"))
    ap.add_argument("--md", default=os.path.join(ROOT, "docs", "decoupling-distance", "report.md"))
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix="assertboard-decoupling-")
    try:
        pairs = [run_pair(p, work) for p in PAIRS]
    finally:
        shutil.rmtree(work, ignore_errors=True)

    topology = verify_topology_claims()

    result = {
        "experiment": "decoupling-distance-capability",
        "kind": "pcb_pad_distance",
        "thresholds_mm": THRESHOLDS,
        "threshold_source": "实验设定的经验值（5mm 常见去耦布局经验 / 15mm 宽松界），不是任何案例的设计意图",
        "added_to_any_case_assertions": False,
        "distance_crosscheck": "求值器证据中的中心距与脚本内独立实现（min_dist）逐项比对，误差 ≤ 0.001mm",
        "pairs": pairs,
        "topology_context": topology,
    }

    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(args.md, "w", encoding="utf-8") as f:
        f.write(render_report(result))

    print(f"结果已写入: {args.json}")
    print(f"报告已写入: {args.md}")
    for r in pairs:
        v = {row["max_mm"]: row for row in r["verdicts"]}
        print(
            f"[{r['case']}] {r['role']}: 原始 {r['control_distance_mm']:.3f}mm"
            f"（5mm→{v[5.0]['control_verdict']}，15mm→{v[15.0]['control_verdict']}）"
            f" / 挪远后 {r['variant_distance_mm']:.3f}mm"
            f"（5mm→{v[5.0]['variant_verdict']}，15mm→{v[15.0]['variant_verdict']}）"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
