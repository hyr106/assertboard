"""Capture and audit a single incoming EasyEDA Pro project without interaction."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import time
from collections.abc import Iterator

from .engine import load_assertions, render_markdown, run_case
from .diff import POLICIES, compare_reports, load_report, render_diff_markdown
from .evidence.format_check import validate_project
from .evidence.runtime import collect, project_manifest_sha256, save_archived
from .html_report import render_diff_html, render_html
from .repair import build_proposals


def _safe_str(value: object) -> str:
    try:
        return str(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _safe_repr(value: object) -> str:
    try:
        return repr(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _resolve_path(path: Path | str, label: str) -> Path:
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"无法解析{label}路径：路径类型无效（{type(path).__name__}）")
    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"无法解析{label}路径：路径类型无效（{type(path).__name__}）") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"无法解析{label}路径：路径为空或不是文本路径")
    try:
        return Path(raw).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"无法解析{label}路径 {raw}: {_safe_str(exc)}") from exc


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝门禁 JSON 中的重复键，防止 assertions_sha256 或 report_json 被静默覆盖。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {key!r}")
        result[key] = value
    return result


def _find_previous_report(output: Path, assertions_sha256: str, *, case_name: str = "") -> Path | None:
    """在同级作业目录里找同一案例、同一断言集的上一版报告（优先字典序更早的最近一版）。

    只在 ``output.parent`` 下查找带 ``report.json`` 且 ``gate.json`` 中
    ``assertions_sha256`` 相同的已完成作业，并核对报告 ``case`` 相同，
    避免把不同板子/不同断言集的作业误当基线。
    """
    parent = output.parent
    if not parent.is_dir():
        return None
    try:
        jobs = list(parent.iterdir())
    except OSError:
        return None
    candidates: list[Path] = []
    for job in jobs:
        try:
            if not job.is_dir() or job.resolve() == output.resolve():
                continue
            report_path = job / "report.json"
            gate_path = job / "gate.json"
            if not report_path.is_file() or not gate_path.is_file():
                continue
        except (OSError, RuntimeError):
            continue
        try:
            saved = json.loads(
                gate_path.read_text(encoding="utf-8-sig"),
                object_pairs_hook=_unique_json_fields,
            )
            if not isinstance(saved, dict):
                continue
            if saved.get("assertions_sha256") != assertions_sha256:
                continue
            if not saved.get("report_json"):
                continue
            old = load_report(str(report_path))
            if case_name and str(old.get("case", "") or "") != case_name:
                continue
        except (OSError, ValueError, RecursionError):
            continue
        candidates.append(job)
    if not candidates:
        return None
    earlier = [job for job in candidates if job.name < output.name]
    chosen = max(earlier or candidates, key=lambda job: job.name)
    return chosen / "report.json"


def _write_text_atomic(path: Path, text: str) -> None:
    """原子写入交接交付物：中断或失败时保留旧文件并清理临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_name, existing_mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_json(path: Path, data: dict) -> None:
    _write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _snapshot_manifest(folder: Path) -> dict[str, str]:
    """Hash every delivered file, including variant data outside the runtime archive hash."""
    files = {}
    try:
        paths = sorted(folder.rglob("*"))
    except OSError as exc:
        raise ValueError(f"无法遍历工程目录 {folder}: {exc}") from exc
    for path in paths:
        try:
            resolved = path.resolve()
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"无法解析工程路径 {path.relative_to(folder)}: {exc}") from exc
        if not resolved.is_relative_to(folder):
            raise ValueError(f"工程内容指向目录之外：{path.relative_to(folder)}")
        if path.is_file():
            rel = path.relative_to(folder).as_posix()
            digest = hashlib.sha256()
            try:
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
            except OSError as exc:
                raise ValueError(f"无法读取工程文件 {rel}: {exc}") from exc
            files[rel] = digest.hexdigest()
    return files


def _project_netlist(production: dict) -> dict:
    if not isinstance(production, dict):
        raise ValueError("客户端生产数据不是 JSON 对象")
    sch = production.get("sch")
    table = sch.get("table") if isinstance(sch, dict) else None
    if not isinstance(table, dict) or not table:
        errors = production.get("errors")
        if not isinstance(errors, dict):
            errors = {}
        detail = errors.get("__probe__") or errors.get("schNetlist") or "客户端未返回原理图网表器件明细"
        raise ValueError(detail if isinstance(detail, str) else _safe_str(detail))
    components = {}
    for name, component in table.items():
        pins = component.get("pins") if isinstance(component, dict) else None
        if not isinstance(pins, dict):
            raise ValueError(f"客户端未返回 {name} 的完整引脚明细")
        components[name] = {
            "props": {"Designator": name, "Value": component.get("value", ""),
                      "DeviceName": component.get("device", ""),
                      "Manufacturer Part": component.get("mpn", ""),
                      "Supplier Footprint": component.get("footprint", ""),
                      "Supplier Part": component.get("lcsc", "")},
            "pinInfoMap": {pin: {"number": pin, "net": net} for pin, net in pins.items()},
        }
    return {"version": "5", "components": components}


def run_handoff(
    project: Path,
    assertions: Path | bytes,
    output: Path,
    *,
    since: Path | str | None = None,
    fail_on: str = "new-fail",
) -> dict:
    """Reserve a job output, capture fresh evidence, and publish a final gate record.

    ``since`` 可显式指定上一版 ``report.json``；不指定时自动在同级作业目录中
    寻找同一断言集的上一版报告。找到基线后在输出目录写入 ``diff.json`` /
    ``diff.md``，并在 ``gate.json`` 的 ``incremental`` 字段记录增量门禁结论。
    """
    project = _resolve_path(project, "工程")
    output = _resolve_path(output, "输出目录")
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {fail_on}")
    explicit_baseline = _resolve_path(since, "基线报告") if since is not None else None
    folder = project.parent if project.suffix.lower() == ".eprj3" else project
    if output.is_relative_to(folder):
        raise ValueError("输出目录必须位于工程目录之外")
    output.mkdir(parents=True, exist_ok=False)
    gate = {"status": "blocked", "exit_code": 2, "stage": "input", "reason": ""}

    try:
        manifests = [path for path in folder.iterdir() if path.suffix.lower() == ".eprj3" and path.is_file()]
        if len(manifests) != 1 or (project != folder and project != manifests[0]):
            raise ValueError("交接目录须包含唯一一份 .eprj3 工程清单")
        submitted = output / "assertions.input.json"
        if isinstance(assertions, bytes):
            contents = assertions
        elif isinstance(assertions, (str, os.PathLike)):
            contents = Path(os.fspath(assertions)).read_bytes()
        else:
            raise ValueError(f"断言集必须是文件路径或 bytes，实际为 {type(assertions).__name__}")
        submitted.write_bytes(contents)
        gate["assertions_sha256"] = hashlib.sha256(contents).hexdigest()
        if explicit_baseline is not None:
            try:
                baseline_report = load_report(str(explicit_baseline))
            except (OSError, ValueError, RecursionError) as exc:
                raise ValueError(f"无法读取基线报告: {_safe_str(exc)}") from exc
        else:
            baseline_report = None
        meta, checks = load_assertions(str(submitted))
        if not checks or any(not check.id or not check.kind or not check.source.strip() for check in checks):
            raise ValueError("交接需要非空断言集，每条断言须包含 ID、类型和意图依据")
        if len({check.id for check in checks}) != len(checks):
            raise ValueError("断言 ID 必须唯一")

        gate["stage"] = "snapshot"
        manifest = _snapshot_manifest(folder)
        if manifests[0].name not in manifest:
            raise ValueError("无法读取 .eprj3 清单")
        snapshot = output / "project"
        for name in manifest:
            source = folder / name
            destination = snapshot / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        if _snapshot_manifest(snapshot) != manifest:
            raise ValueError("复制时工程发生变化，请在上游保存完成后重新交接")
        fingerprint = project_manifest_sha256(str(snapshot))
        gate["project_sha256"] = fingerprint
        _write_json(output / "snapshot-files.json", manifest)
        gate["snapshot_files"] = "snapshot-files.json"

        gate["stage"] = "format"
        validation = validate_project(snapshot)
        _write_json(output / "format-validation.json", validation)
        gate["format_validation"] = "format-validation.json"
        review_files = validation.get("metadata_review_files")
        if validation["status"] == "needs_review" and review_files:
            gate["format_review_files"] = review_files
        elif validation["status"] != "passed":
            if validation["status"] == "needs_review":
                gate.update(status="needs_review", exit_code=3)
            raise ValueError(validation["reason"])
        sources = [snapshot / entry["path"] for entry in validation["files"]]
        pcbs = [path for path in sources if path.suffix.lower() == ".epcb2"]
        schematics = {path.parent for path in sources if path.suffix.lower() == ".esch2"}
        if len(pcbs) != 1 or len(schematics) != 1:
            raise ValueError("交接验收需要唯一一块 PCB 和一份原理图文档的源码")

        gate["stage"] = "capture"
        steps_dir = output / "runtime" / "steps"
        capture = collect(str(snapshot), detail_prefixes=[""], audit_dir=str(steps_dir))
        capture.project_dir = "project"
        evidence = output / "runtime" / "evidence.json"
        save_archived(capture, str(evidence))
        gate["evidence"] = "runtime/evidence.json"
        gate["runtime_provenance"] = capture.provenance()
        if steps_dir.is_dir() and any(steps_dir.glob("*.json")):
            gate["runtime_steps_dir"] = "runtime/steps"
        if not capture.available:
            raise ValueError(capture.reason or "客户端取证失败")
        if capture.project_sha256 != fingerprint:
            raise ValueError("取证版本与交接快照不一致")
        close = next((step for step in reversed(capture.steps) if step.name == "session_close"), None)
        if close is not None and not close.ok:
            raise ValueError("客户端未确认关闭取证会话")
        if len(capture.discovery.get("pcbs", [])) != 1:
            raise ValueError("交接验收需要唯一且可读回的 PCB")
        if len(capture.env.get("schematics", [])) != 1:
            raise ValueError("交接验收需要唯一且可读回的原理图文档")
        netlist = _project_netlist(capture.production)

        gate["stage"] = "evaluate"
        export = output / "export"
        export.mkdir()
        _write_json(export / "schematic-netlist.net", netlist)
        meta["case"] = meta.get("case") or manifests[0].stem
        meta["project"] = {
            "project_dir": "project", "netlist": "export/schematic-netlist.net", "export_dir": "export",
            "pcb": pcbs[0].relative_to(output).as_posix(), "production_detail_prefixes": [""],
        }
        meta["project"]["sch_dir"] = next(iter(schematics)).relative_to(output).as_posix()
        meta["assertions"] = [vars(check) for check in checks]
        if review_files:
            # Keep the format hold visible in every report and in offline replays.
            review_id = "FORMAT-REVIEW"
            existing = {check.id for check in checks}
            while review_id in existing:
                review_id += "-1"
            gate["format_review_id"] = review_id
            meta["assertions"].append({
                "id": review_id, "kind": "manual_confirm",
                "description": "官方校验器报告工程元数据错误，需复核",
                "source": "lceda-pro format validate · format-validation.json",
                "params": {
                    "reason": "官方格式校验未通过，涉及 " + "、".join(review_files),
                    "method": "按 format-validation.json 的文件、行号和字段复核，再重新交接",
                },
            })
        _write_json(output / "assertions.json", meta)
        report = run_case(str(output), runtime_evidence=capture)
        _write_json(output / "report.json", report.to_dict())
        _write_text_atomic(output / "report.md", render_markdown(report))
        summary = report.summary
        gate.update(report_json="report.json", report_md="report.md", summary=summary)

        proposals_dicts: list[dict] = []
        if summary["fail"] > 0:
            try:
                proposals_dicts = [p.to_dict() for p in build_proposals(str(output), report=report)]
                _write_json(
                    output / "repair-proposals.json",
                    {
                        "case": report.case,
                        "proposal_count": len(proposals_dicts),
                        "proposals": proposals_dicts,
                        "note": "严格只读修复提案；写回工程前须经人工确认并在副本执行回归验证。",
                    },
                )
                gate["repair_proposals"] = "repair-proposals.json"
            except Exception as exc:
                proposals_dicts = []
                gate["repair_proposals_error"] = f"{type(exc).__name__}: {_safe_str(exc)}"

        try:
            from .evidence.pcb import load_pcb

            board_obj = load_pcb(str(pcbs[0]))
            _write_text_atomic(
                output / "report.html",
                render_html(report, case_dir=str(output), pcb=board_obj, proposals=proposals_dicts),
            )
            gate["report_html"] = "report.html"
        except Exception as exc:
            gate["report_html_error"] = f"{type(exc).__name__}: {_safe_str(exc)}"

        gate["stage"] = "verify_version"
        if _snapshot_manifest(folder) != manifest:
            raise ValueError("验收过程中上游工程已更新，当前报告对应交接快照")
        if _snapshot_manifest(snapshot) != manifest:
            raise ValueError("验收过程中工程快照发生变化")

        baseline_path = explicit_baseline
        if baseline_path is None and gate.get("assertions_sha256"):
            baseline_path = _find_previous_report(
                output, str(gate["assertions_sha256"]), case_name=report.case
            )
        if baseline_path is not None:
            try:
                old_report = baseline_report if baseline_report is not None else load_report(str(baseline_path))
                diff = compare_reports(old_report, report.to_dict(), fail_on=fail_on)
                _write_json(output / "diff.json", diff)
                _write_text_atomic(output / "diff.md", render_diff_markdown(diff))
                diff_html_meta: dict[str, str] = {}
                try:
                    _write_text_atomic(output / "diff.html", render_diff_html(diff))
                    diff_html_meta["diff_html"] = "diff.html"
                except Exception as exc:
                    diff_html_meta["diff_html_error"] = f"{type(exc).__name__}: {_safe_str(exc)}"
                try:
                    baseline_display = Path(os.path.relpath(baseline_path, output)).as_posix()
                except ValueError:
                    baseline_display = str(baseline_path)
                gate["incremental"] = {
                    "available": True,
                    "baseline_report": baseline_display,
                    "baseline_case": diff["old"]["case"],
                    "baseline_generated_at": diff["old"]["generated_at"],
                    "policy": diff["gate"]["policy"],
                    "rule": diff["gate"]["rule"],
                    "passed": diff["gate"]["passed"],
                    "summary": diff["summary"],
                    "new_fail_ids": [it["id"] for it in diff["buckets"].get("new_fail", [])],
                    "fixed_ids": [it["id"] for it in diff["buckets"].get("fixed", [])],
                    "diff_json": "diff.json",
                    "diff_md": "diff.md",
                    **diff_html_meta,
                }
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
                gate["incremental"] = {"available": False, "error": _safe_str(exc)}
        else:
            gate["incremental"] = {"available": False, "reason": "未找到同断言集的上一版报告"}

        gate["stage"] = "complete"
        if summary["error"]:
            gate.update(reason="存在取证或断言求值错误")
        elif summary["fail"]:
            gate.update(status="rejected", exit_code=1, reason="存在断言违反")
        elif review_files:
            gate.update(status="needs_review", exit_code=3, reason=validation["reason"])
        elif summary["unverifiable"]:
            gate.update(status="needs_review", exit_code=3, reason="存在需人工确认的断言")
        else:
            gate.update(status="passed", exit_code=0, reason="提交的断言全部通过")
    except Exception as exc:
        # 任何未预期异常也必须落 gate.json，否则作业目录残留半成品且 watcher 会永久跳过。
        gate["reason"] = _safe_str(exc)

    try:
        _write_json(output / "gate.json", gate)
    except Exception as exc:
        # gate 混入不可序列化对象时，回退写最小严格门禁记录，确保磁盘有 gate.json 且与返回值一致。
        reason_text = _safe_str(gate.get("reason", ""))[:300]
        fallback = {
            "status": "blocked",
            "exit_code": 2,
            "stage": _safe_str(gate.get("stage") or "unknown"),
            "reason": f"门禁结果序列化失败（{_safe_str(exc)}），已回退写最小阻断记录；原原因：{reason_text}",
        }
        _write_text_atomic(
            output / "gate.json",
            json.dumps(fallback, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        )
        return fallback
    return gate


def watch_handoffs(
    inbox: Path,
    assertions: Path | str,
    output: Path,
    *,
    idle_timeout: float | None = None,
    fail_on: str = "new-fail",
) -> Iterator[dict]:
    """Audit each explicitly published directory once, using the same assertion bytes."""
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {fail_on}")
    if idle_timeout is not None:
        finite_ok = False
        if not isinstance(idle_timeout, bool) and isinstance(idle_timeout, (int, float)):
            try:
                finite_ok = math.isfinite(idle_timeout)
            except OverflowError:
                finite_ok = False
        if not finite_ok or idle_timeout < 0:
            raise ValueError(f"idle_timeout 必须是非负有限秒数，实际 {_safe_repr(idle_timeout)}")
    inbox = _resolve_path(inbox, "收件目录")
    output = _resolve_path(output, "输出根目录")
    if not inbox.is_dir():
        raise ValueError("交接收件目录不存在")
    if output.is_relative_to(inbox):
        raise ValueError("作业输出根目录必须位于收件目录之外")
    if not isinstance(assertions, (str, os.PathLike)) or not os.fspath(assertions).strip():
        raise ValueError("交接断言集路径必须是非空路径字符串或 Path")
    assertions_path = Path(os.fspath(assertions))
    try:
        policy = assertions_path.read_bytes()
    except (OSError, ValueError) as exc:
        raise ValueError(f"交接断言集不可读: {assertions_path}: {_safe_str(exc)}") from exc
    output.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + idle_timeout if idle_timeout is not None else None
    while True:
        try:
            revisions = sorted(inbox.iterdir())
        except OSError as exc:
            raise ValueError(f"交接收件目录不可读: {inbox}: {exc}") from exc
        for revision in revisions:
            try:
                if (not revision.is_dir() or revision.resolve().parent != inbox
                        or not (revision / ".ready").is_file()):
                    continue
            except (OSError, RuntimeError):
                # 损坏符号链接或瞬时不可读条目不应中断整个 watcher。
                continue
            job = output / revision.name
            if job.exists():
                continue
            try:
                gate = run_handoff(revision, policy, job, fail_on=fail_on)
            except FileExistsError:
                # Another worker already reserved this revision's output.
                continue
            yield {**gate, "revision": revision.name, "output_dir": str(job)}
            if idle_timeout is not None:
                deadline = time.monotonic() + idle_timeout
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(1.0, remaining))
        else:
            time.sleep(1.0)
