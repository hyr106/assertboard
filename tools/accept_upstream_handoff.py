"""Read the upstream `.eprj3`, capture real editor evidence and run validation."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil

from assertboard.assertion import Verdict
from assertboard.engine import render_markdown, run_case
from assertboard.evidence.runtime import collect, save_archived


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def netlist_from_capture(production: dict) -> dict:
    table = production.get("sch", {}).get("table", {})
    if not table or any("pins" not in component for component in table.values()):
        raise RuntimeError("工程原理图网表未返回完整器件/引脚明细")
    components = {}
    for name, component in table.items():
        components[name] = {
            "props": {"Designator": name, "Value": component["value"], "DeviceName": component["device"],
                      "Supplier Footprint": component["footprint"], "Supplier Part": component["lcsc"]},
            "pinInfoMap": {pin: {"number": pin, "net": net} for pin, net in component["pins"].items()},
        }
    return {"version": "5", "components": components}


def collect_and_run(project: Path, output: Path, assertions: Path) -> int:
    if not project.is_dir() or len(list(project.glob("*.eprj3"))) != 1:
        raise ValueError("上游输入须为含一份 .eprj3 清单的工程文件夹")
    if output == project or output.is_relative_to(project) or output.exists():
        raise ValueError("请指定独立且尚不存在的输出目录")
    intent = json.loads(assertions.read_text(encoding="utf-8"))
    prefixes = intent["project"]["production_detail_prefixes"]
    netlist_path = Path(intent["project"]["netlist"])
    if netlist_path.parent != Path("export"):
        raise ValueError("网表输出必须位于案例的 export 目录")
    capture = collect(str(project), detail_prefixes=prefixes)
    if not capture.available:
        raise RuntimeError(capture.reason)
    netlist = netlist_from_capture(capture.production)

    output.mkdir(parents=True)
    shutil.copytree(project, output / "project")
    capture.project_dir = "project"
    for step in capture.steps:
        if step.name == "copy" and step.ok:
            step.detail = "已在临时工程副本中取证"
    save_archived(capture, str(output / "runtime" / "evidence.json"))
    (output / "export").mkdir()
    write_json(output / netlist_path, netlist)
    shutil.copyfile(assertions, output / "assertions.json")
    # The same capture is used for scoring even if the caller's environment prefers fresh evidence.
    os.environ["ASSERTBOARD_RUNTIME"] = "archived"
    report = run_case(str(output))
    write_json(output / "report.json", report.to_dict())
    (output / "report.md").write_text(render_markdown(report), encoding="utf-8")
    print(report.to_dict()["summary"])
    return int(any(item.verdict in (Verdict.FAIL, Verdict.ERROR) for item in report.results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--assertions", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(collect_and_run(args.project.resolve(), args.output.resolve(), args.assertions.resolve()))
