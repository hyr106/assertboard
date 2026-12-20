"""Replay every case and acquire fresh EasyEDA evidence when the project is supplied."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from assertboard.assertion import Report
from assertboard.cli import _write_text_atomic
from assertboard.engine import build_context, run_case
from assertboard.evaluators import Context, evaluate
from assertboard.evidence.format_check import validate_project
from assertboard.evidence.runtime import collect, project_manifest_sha256, save_archived
from assertboard.handoff import _project_netlist
from assertboard.inject import run_study
from fetch_official_4layer import verify as verify_official_project


ROOT = Path(__file__).resolve().parent.parent
I2C = "i2c-address-shared"
OFFICIAL = "prompt-badge-4layer"
INJECTIONS = ("breath-led", "i2c-pullup-min", "ldo-3v3-min", I2C, "six-layer-hs", "eight-layer-hs")


def write_json(path: Path, data: dict) -> None:
    _write_text_atomic(str(path), json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def verify(work: Path, official: Path | None) -> tuple[dict, bool]:
    work.mkdir(parents=True)
    if official is not None and verify_official_project(str(official)) != 0:
        raise ValueError("官方四层板文件与归档哈希不一致")
    results: dict = {"archive": {}, "format": {}, "fresh": {}, "injection": {}}
    ok = True
    for case in sorted((ROOT / "cases").iterdir()):
        if not (case / "assertions.json").is_file():
            continue
        name = case.name
        archive = run_case(str(case))
        write_json(work / f"{name}.archive.json", archive.to_dict())
        results["archive"][name] = archive.summary
        ok = ok and archive.summary["error"] == 0
        _, checks, ctx = build_context(str(case))
        sources = ({"control": case / "control-project", "conflict": case / "conflict-project"}
                   if name == I2C else {"": official if name == OFFICIAL else Path(ctx.project_dir)})
        for variant, project in sources.items():
            label = f"{name}-{variant}" if variant else name
            if project is None:
                results["fresh"][label] = {"available": False, "reason": "未提供官方四层板源工程"}
                continue
            digest = project_manifest_sha256(str(project))
            format_report = validate_project(project)
            write_json(work / f"{label}.format.json", format_report)
            results["format"][label] = {
                "status": format_report["status"],
                "reason": format_report["reason"],
                "advisory_files": format_report.get("advisory_files", []),
            }
            ok = ok and format_report["status"] == "passed"
            print(f"现场取证 {label}", flush=True)
            capture = collect(str(project), detail_prefixes=ctx.runtime_detail_prefixes or [""])
            save_archived(capture, str(work / f"{label}.runtime.json"))
            row = {"available": capture.available, "cli_version": capture.cli_version,
                   "project_sha256": capture.project_sha256,
                   "source_unchanged": digest == project_manifest_sha256(str(project))}
            results["fresh"][label] = row
            if not capture.available:
                row["reason"] = capture.reason
                ok = False
                continue
            if name == I2C:
                netlist = work / f"{label}.net"
                write_json(netlist, _project_netlist(capture.production))
                context = Context(str(case), str(netlist), str(work), runtime_evidence=capture)
                report = Report(label, [evaluate(check, context) for check in checks])
            else:
                report = run_case(str(case), runtime_evidence=capture)
            write_json(work / f"{label}.fresh.json", report.to_dict())
            row["summary"] = report.summary
            row["failed"] = [result.assertion_id for result in report.results if result.verdict.value == "FAIL"]
            ok = ok and row["source_unchanged"] and report.summary["error"] == 0
    for name in INJECTIONS:
        print(f"缺陷注入 {name}", flush=True)
        study = run_study(str(ROOT / "cases" / name), str(work / f"{name}.variants"))
        write_json(work / f"{name}.injection.json", study)
        summary = study["summary"]
        results["injection"][name] = summary
        ok = ok and summary["detected"] == summary["injected"] and not summary["false_alarm_in_control"]
    return results, ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--official-project", type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    result, ok = verify(work, args.official_project.resolve() if args.official_project else None)
    write_json(work / "summary.json", result)
    print(work / "summary.json")
    raise SystemExit(0 if ok else 1)
