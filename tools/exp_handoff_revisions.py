"""Exercise unattended intake with two official builds and live EDA evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from exp_upstream_handoff import EPRJ3_REV, run, write_json


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
    if not isinstance(data, dict):
        raise ValueError(f"JSON 顶层必须是对象: {path}")
    return data


def experiment(builder: Path, work: Path, fixtures: Path) -> dict:
    if run(["git", "rev-parse", "HEAD"], builder).stdout.strip() != EPRJ3_REV:
        raise ValueError(f"官方构建器必须检出 {EPRJ3_REV}")
    inbox, jobs = work / "incoming", work / "jobs"
    work.mkdir(parents=True)
    inbox.mkdir()
    design = _read_json(fixtures / "design.json")
    scope = {"RC-1", "RC-4", "RC-5", "RC-6", "RC-7"}
    spec = _read_json(fixtures / "acceptance.json")
    spec["assertions"] = [item for item in spec["assertions"] if item["id"] in scope]
    assertions = work / "acceptance.json"
    write_json(assertions, spec)
    command = [sys.executable, "-m", "assertboard", "watch", str(inbox), "--assertions", str(assertions),
               "--out", str(jobs)]
    gates = []
    with (work / "events.jsonl").open("w", encoding="utf-8") as events, (work / "watch.stderr").open("w", encoding="utf-8") as errors:
        proc = subprocess.Popen(command, stdout=events, stderr=errors)
        try:
            for revision, width in (("rev-1", 945), ("rev-2", 984)):
                folder = inbox / revision
                design["board"]["width"] = width
                design_file = work / f"{revision}.design.json"
                write_json(design_file, design)
                result = run(["node", "scripts/build.js", "--design", str(design_file),
                              "--dir", str(folder), "--report", str(work / f"{revision}.build.json")], builder)
                if result.returncode:
                    raise RuntimeError(result.stdout + result.stderr)
                (folder / ".ready").touch(exist_ok=False)
                gate_file = jobs / revision / "gate.json"
                deadline = time.monotonic() + 210
                while not gate_file.is_file() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.25)
                if not gate_file.is_file():
                    raise RuntimeError(f"{revision} 未收到验收结果，见 {work / 'watch.stderr'}")
                gate = _read_json(gate_file)
                report = _read_json(gate_file.parent / "report.json")
                fails = [item["id"] for item in report["results"] if item["verdict"] == "FAIL"]
                gates.append({"revision": revision, "board_width_mil": width, "status": gate["status"],
                              "exit_code": gate["exit_code"], "summary": gate["summary"], "failed": fails,
                              "assertions_sha256": gate["assertions_sha256"], "project_sha256": gate["project_sha256"]})
                if revision == "rev-1" and (gate["status"], fails) != ("rejected", ["RC-4"]):
                    raise RuntimeError(f"首版门禁结果不符合单一板框偏差预期：{gate}")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    repeat = subprocess.run([*command, "--idle-timeout", "0"], capture_output=True, check=True, timeout=30)
    if (gates[1]["status"] != "passed" or repeat.stdout.strip()
            or gates[0]["assertions_sha256"] != gates[1]["assertions_sha256"]
            or gates[0]["project_sha256"] == gates[1]["project_sha256"]):
        raise RuntimeError(f"修正版门禁或重启续跑不符合预期：{gates}")
    return {"builder_revision": EPRJ3_REV, "assertions": sorted(scope), "gates": gates, "restart_new_jobs": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--builder", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    result = experiment(args.builder.resolve(), work, Path(__file__).resolve().parents[1] / "docs" / "upstream-agent")
    write_json(work / "result.json", result)
    print(json.dumps(result, ensure_ascii=True))
