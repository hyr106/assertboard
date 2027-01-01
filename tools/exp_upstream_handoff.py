"""Run an upstream model + EasyEDA builder in an isolated directory.

The upstream model creates and revises declarative design JSON. Only pinned
EasyEDA commands run locally. AssertBoard case data and judgments are not inputs
to the upstream loop.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from assertboard.llm.generate import extract_json
from assertboard.llm.provider import chat


EPRJ3_REV = "acb1ed3a8c25cd4365cff95198885e46902b054d"
FORMAT_REV = "fd1cfea3aa6c2bfcb98f13f3ea04a6ee94602704"


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"JSON 存在重复字段: {key!r}")
        out[key] = value
    return out


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(args: list[str], root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=root, capture_output=True, encoding="utf-8", errors="replace", timeout=90)


def upstream(root: Path, workspace: Path, requirements: str, provider: str, model: str, attempts: int,
             *, publish_ready: bool = False) -> int:
    format_root = root.parent / "easyeda-pro-format"
    for folder, revision in ((root, EPRJ3_REV), (format_root, FORMAT_REV)):
        check = run(["git", "rev-parse", "HEAD"], folder)
        if check.returncode or check.stdout.strip() != revision:
            raise ValueError(f"{folder.name} 必须检出 {revision}")

    workspace.mkdir(parents=True, exist_ok=True)
    circuit = {
        "name": "upstream-rc-filter", "board": {"width": 984, "height": 787, "layers": 2},
        "parts": [
            {"id": "J1", "symbol": {"name": "RC_HEADER", "designator": "J", "pitch": 30,
             "pins": ["1:IN", "2:OUT", "3:GND"]}, "footprint": {"name": "RC_HEADER_3P", "designator": "J",
             "pads": [[1, -100, 0, 60, 60], [2, 0, 0, 60, 60], [3, 100, 0, 60, 60]],
             "outline": [-150, -50, 150, 50]}, "value": "IN-OUT-GND", "pins": {"1": "IN", "2": "OUT", "3": "GND"}},
            {"id": "R1", "symbol": "RES", "footprint": "R0603", "value": "10k", "pins": {"1": "IN", "2": "OUT"}},
            {"id": "C1", "symbol": "CAP", "footprint": "C0603", "value": "100nF", "pins": {"1": "OUT", "2": "GND"}},
        ],
    }
    circuit_file = workspace / "circuit.json"
    write_json(circuit_file, circuit)
    layout_probe = run(["node", "scripts/build.js", "--design", str(circuit_file), "--dir",
                        str(workspace / "geometry-only"), "--geometry"], root)
    if layout_probe.returncode:
        raise ValueError(layout_probe.stderr)
    docs = (root / "docs" / "ai-layout.md").read_text(encoding="utf-8").split("## 2. Supply geometry", 1)[1].split("## 3.", 1)[0]
    geometry = json.loads(layout_probe.stdout, object_pairs_hook=_unique_json_fields)
    initial = (
        requirements + "\n\n请直接输出一个完整设计 JSON 对象。工具由调用方执行。"
        "你没有终端工具。请勿输出工具调用、命令、脚本或外部库路径。"
        "顶层只返回 sch 和 pcb 两个字段。器件和引脚配置已经提供，调用方保留该配置。"
        "优先正交走线，必要时用双层/过孔。"
        "原理图可用带 label 的短引脚支线连接同名网，避免几何交叉。工程名称用 upstream-rc-filter。"
        "优选所有布局角度为 0，逐个按给定偏移计算端点。每个电气引脚须落在导线端点。"
        "先放置 J1，按 IN、OUT、GND 的次序由左至右分布 R1 和 C1，使走线少交叉。\n\n"
        + docs + "\n\n本题电路：\n" + json.dumps(circuit)
        + "\n\n官方构建器读取的真实引脚和焊盘坐标：\n" + json.dumps(geometry)
    )
    messages = [
        {"role": "system", "content": "你是 EasyEDA Pro 上游布局布线 Agent。你的输出只能是可解析的设计 JSON 对象。禁止任何工具调用。"},
        {"role": "user", "content": initial},
    ]
    record = {"easyeda_eprj3": EPRJ3_REV, "easyeda_pro_format": FORMAT_REV,
              "prompt_sha256": hashlib.sha256(initial.encode("utf-8")).hexdigest(), "attempts": []}
    for number in range(1, attempts + 1):
        print(f"上游构建尝试 {number}/{attempts}", flush=True)
        response = chat(messages, provider=provider, model=model, max_tokens=17000, timeout=200)
        row = {"number": number, "model": response.to_dict()}
        record["attempts"].append(row)
        try:
            design = extract_json(response.content)
        except RuntimeError as exc:
            row["error"] = str(exc)
            write_json(workspace / "record.json", record)
            messages += [{"role": "assistant", "content": response.content},
                         {"role": "user", "content": "返回完整 JSON 对象。"}]
            continue
        if not all(isinstance(design.get(key), dict) for key in ("sch", "pcb")):
            row["error"] = "需要 sch 和 pcb 两个布局对象"
            write_json(workspace / "record.json", record)
            messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": (
                f"{row['error']}。返回完整 JSON。"
            )}]
            continue
        intent_file = workspace / f"design-{number}.json"
        output = workspace / f"build-{number}"
        build_report = workspace / f"build-{number}.json"
        write_json(intent_file, {**circuit, "sch": design["sch"], "pcb": design["pcb"]})
        process = run(["node", "scripts/build.js", "--design", str(intent_file), "--dir", str(output),
                       "--report", str(build_report)], root)
        row["build_exit"] = process.returncode
        row["design"] = intent_file.name
        row["output"] = output.name
        diagnostics = (process.stdout + process.stderr).replace(str(workspace), "<handoff>").replace(str(root), "<builder>")
        row["build_diagnostics"] = diagnostics
        write_json(workspace / "record.json", record)
        print(f"上游构建退出码 {process.returncode}", flush=True)
        if list(output.glob("*.eprj3")) and build_report.is_file():
            row["project_created"] = True
            write_json(workspace / "record.json", record)
        if process.returncode == 0 and row.get("project_created"):
            if publish_ready:
                (output / ".ready").touch(exist_ok=False)
            return 0
        geometry = run(["node", "scripts/build.js", "--design", str(intent_file), "--dir", str(output), "--geometry"], root)
        feedback = (geometry.stdout + geometry.stderr).replace(str(workspace), "<handoff>").replace(str(root), "<builder>")
        messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": (
            "官方构建器反馈如下。根据实际几何和错误修复设计，重新返回完整 JSON。\n"
            + diagnostics[-9000:] + "\n\n几何：\n" + feedback[-17000:]
        )}]
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--builder", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument("--provider", default="deepseek")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--attempts", type=int, default=4)
    parser.add_argument("--publish-ready", action="store_true", help="构建保存完成后发布工程给 assertboard watch")
    args = parser.parse_args()
    raise SystemExit(upstream(args.builder.resolve(), args.output.resolve(), args.prompt.read_text(encoding="utf-8"),
                              args.provider, args.model, args.attempts, publish_ready=args.publish_ready))
