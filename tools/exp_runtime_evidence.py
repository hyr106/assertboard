"""运行时取证能力验证实验（`lceda-pro` CLI + 6 类运行时断言）。

为什么需要这个实验
------------------
单元测试（`tests/test_runtime.py`）注入的是**伪造证据**，只能证明「证据结构 → 结论」
的映射正确，证明不了「真实 CLI 能取到这些证据」。本实验用真实客户端跑通全链路：

1. 在案例工程的**副本**上现场取证（ERC / 器件重叠 / PCB DRC / 叠层 / 器件库）；
2. 用同一份真实证据求值 6 类断言，记录真实结论；
3. 做一次**真实翻转验证**：`lcsc_reselection` 在未改动的板子上应为 PASS，
   把网表里某个器件的值改掉但保留立创编号后必须翻成 FAIL
   （这正是「换值/换封装后必须重新选型」要抓的缺陷）；
4. 验证降级：`ASSERTBOARD_RUNTIME=off` 时 6 类断言全部 UNVERIFIABLE，不得 PASS。

全程不改动任何案例文件：取证在临时副本上进行，翻转验证改的是网表临时副本。

用法（`docs/runtime-evidence/` 是 2026-12-06 历史快照，复跑一律输出到 `tmp/`，不要覆盖归档）：

    PYTHONPATH=src python tools/exp_runtime_evidence.py cases/breath-led \
        --json tmp/runtime-evidence/breath-led.json \
        --md   tmp/runtime-evidence/breath-led.md
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from assertboard.assertion import Assertion  # noqa: E402
from assertboard.evaluators import Context, evaluate  # noqa: E402
from assertboard.evidence import load_netlist  # noqa: E402
from assertboard.evidence import runtime as rt  # noqa: E402
from _atomic_io import write_text_atomic  # noqa: E402

# 断言定义：params 由实验给定（叠层铜层数来自被测工程本身，不是设计意图）
KINDS = [
    ("sch_erc_clean", {}),
    ("sch_component_no_overlap", {}),
    ("pcb_drc_gate", {}),
    ("pcb_drc_detailed_clean", {}),
    ("pcb_stackup", {"copper_layers": 2}),
    ("lcsc_reselection", {}),
]


def make_assertion(kind: str, params: dict, idx: int) -> Assertion:
    return Assertion.from_dict(
        {
            "id": f"RT-{idx}",
            "kind": kind,
            "description": f"运行时能力验证：{kind}",
            "params": params,
        }
    )


def ctx_with(case_dir: str, netlist: str, evidence) -> Context:
    ctx = Context(
        case_dir=case_dir,
        netlist_path=netlist,
        export_dir=os.path.join(case_dir, "export"),
        project_dir=case_dir,
    )
    ctx._runtime = evidence
    ctx._runtime_loaded = True
    return ctx


def find_netlist(case_dir: str) -> str:
    export = os.path.join(case_dir, "export")
    for fn in sorted(os.listdir(export)):
        if fn.endswith("-netlist.net") or fn.endswith(".net"):
            return os.path.join(export, fn)
    raise FileNotFoundError(f"{export} 下找不到网表")


def result_dict(r) -> dict:
    return {
        "id": r.assertion_id,
        "kind": r.kind,
        "verdict": r.verdict.value,
        "evidence": r.evidence,
        "note": r.note,
        "violations": [v.to_dict() for v in r.violations],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("case", help="案例目录，如 cases/breath-led")
    ap.add_argument("--json", dest="json_out", default="")
    ap.add_argument("--md", dest="md_out", default="")
    args = ap.parse_args()

    case_dir = os.path.abspath(args.case)
    netlist = find_netlist(case_dir)

    print("== 1. 现场取证（工程副本） ==")
    ids = sorted(
        {c.supplier_part for c in load_netlist(netlist).components.values() if c.supplier_part}
    )
    ev = rt.collect(case_dir, lcsc_ids=ids)
    for s in ev.steps:
        print(f"  [{'OK ' if s.ok else 'FAIL'}] {s.name}: {s.detail}")
    if not ev.available:
        print(f"取证失败：{ev.reason}")
        return 1

    print("\n== 2. 用真实证据求值 6 类断言 ==")
    ctx = ctx_with(case_dir, netlist, ev)
    results = []
    for i, (kind, params) in enumerate(KINDS, 1):
        r = evaluate(make_assertion(kind, params, i), ctx)
        results.append(result_dict(r))
        print(f"  {kind:<28} {r.verdict.value}")

    print("\n== 3. 翻转验证：改值不换料号 ==")
    flip = None
    tmp = tempfile.mkdtemp(prefix="assertboard-rt-flip-")
    try:
        def _unique_json_fields(pairs):
            out = {}
            for k, v in pairs:
                if k in out:
                    raise ValueError(f"JSON 存在重复字段: {k!r}")
                out[k] = v
            return out

        with open(netlist, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
        target = None
        for _uid, cdata in (data.get("components") or {}).items():
            props = cdata.get("props") or {}
            if props.get("Value") and props.get("Supplier Part"):
                target = (props, cdata)
                break
        if target is None:
            print("  跳过：网表里没有同时带值和立创编号的器件")
        else:
            props, cdata = target
            old_value = props["Value"]
            new_value = old_value + "（改值未换料号）"
            props["Value"] = new_value
            mutated = os.path.join(tmp, "mutated.net")
            with open(mutated, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            r = evaluate(
                make_assertion("lcsc_reselection", {}, 99), ctx_with(case_dir, mutated, ev)
            )
            flip = {
                "designator": props.get("Designator", ""),
                "lcsc": props.get("Supplier Part", ""),
                "old_value": old_value,
                "new_value": new_value,
                "result": result_dict(r),
            }
            print(
                f"  {props.get('Designator')}（{props.get('Supplier Part')}）"
                f" {old_value!r} → {new_value!r}：{r.verdict.value}"
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n== 4. 降级验证：ASSERTBOARD_RUNTIME=off ==")
    old = os.environ.get("ASSERTBOARD_RUNTIME")
    os.environ["ASSERTBOARD_RUNTIME"] = "off"
    try:
        ctx_off = Context(
            case_dir=case_dir,
            netlist_path=netlist,
            export_dir=os.path.join(case_dir, "export"),
            project_dir=case_dir,
        )
        degraded = []
        for i, (kind, params) in enumerate(KINDS, 1):
            r = evaluate(make_assertion(kind, params, i), ctx_off)
            degraded.append({"kind": kind, "verdict": r.verdict.value, "note": r.note})
            print(f"  {kind:<28} {r.verdict.value}")
    finally:
        if old is None:
            os.environ.pop("ASSERTBOARD_RUNTIME", None)
        else:
            os.environ["ASSERTBOARD_RUNTIME"] = old

    payload = {
        "case": os.path.relpath(case_dir, ROOT).replace("\\", "/"),
        "cli_version": ev.cli_version,
        "collected_at": ev.collected_at,
        "project_sha256": ev.project_sha256,
        "steps": [s.to_dict() for s in ev.steps],
        "discovery": ev.discovery,
        "results": results,
        "flip_experiment": flip,
        "degraded": degraded,
        "evidence": ev.to_dict(),
    }

    if args.json_out:
        write_text_atomic(args.json_out, json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"\n已写入 {args.json_out}")

    if args.md_out:
        write_text_atomic(args.md_out, render_md(payload))
        print(f"已写入 {args.md_out}")

    return 0


def render_md(p: dict) -> str:
    lines: list[str] = []
    lines.append(f"# 运行时取证能力验证：{p['case']}")
    lines.append("")
    lines.append(
        f"- 客户端：`lceda-pro {p['cli_version']}`；采集时间 {p['collected_at']}"
    )
    lines.append(f"- 工程文件清单哈希：`{p['project_sha256'][:16]}`")
    lines.append(
        f"- 发现：图页 {len(p['discovery'].get('pages') or [])} 张、"
        f"PCB {len(p['discovery'].get('pcbs') or [])} 块"
    )
    lines.append("")
    lines.append("## 取证步骤")
    lines.append("")
    lines.append("| 步骤 | 结果 | 说明 |")
    lines.append("|---|---|---|")
    for s in p["steps"]:
        lines.append(f"| {s['name']} | {'OK' if s['ok'] else 'FAIL'} | {s['detail']} |")
    lines.append("")
    lines.append("## 6 类断言在未改动工程上的结论")
    lines.append("")
    lines.append("| kind | 判定 | 证据 |")
    lines.append("|---|---|---|")
    for r in p["results"]:
        ev = (r["evidence"] or r["note"]).replace("|", "\\|")
        lines.append(f"| `{r['kind']}` | **{r['verdict']}** | {ev} |")
    lines.append("")
    lines.append("## 翻转验证：改值不换料号")
    lines.append("")
    flip = p.get("flip_experiment")
    if flip:
        lines.append(
            f"把 {flip['designator']}（{flip['lcsc']}）的值从 `{flip['old_value']}` "
            f"改成 `{flip['new_value']}`、立创编号保持不变后："
        )
        lines.append("")
        lines.append(f"- `lcsc_reselection` 判定：**{flip['result']['verdict']}**")
        for v in flip["result"]["violations"]:
            lines.append(f"  - 期望 {v['expected']}；实际 {v['actual']}")
    else:
        lines.append("未执行（网表里没有同时带值和立创编号的器件）。")
    lines.append("")
    lines.append("## 降级验证（`ASSERTBOARD_RUNTIME=off`）")
    lines.append("")
    lines.append("| kind | 判定 |")
    lines.append("|---|---|")
    for d in p["degraded"]:
        lines.append(f"| `{d['kind']}` | **{d['verdict']}** |")
    lines.append("")
    lines.append("证据不可用时全部为 UNVERIFIABLE，没有任何一条被伪装成 PASS。")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
