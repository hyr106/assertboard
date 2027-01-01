"""嘉立创官方源码校验，用于 PCB 计数交叉验证和工程交接预检。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .runtime import _last_json, _write_text_atomic, cli_available, cli_path

# format validate 单文件耗时实测约 0.13s；留足余量
TIMEOUT_SEC = 60
DOCUMENT_TYPES = {".epcb2": "PCB", ".esch2": "SCH_PAGE", ".epan2": "PANEL", ".ecfg": "SCH"}
# 已在编辑器 4.1.126 的源码损坏注入中复现。
STRUCTURAL_ERRORS = {"HEAD_NOT_JSON", "DATA_NOT_JSON", "EMPTY_INPUT", "NO_RECORDS", "DOCHEAD_NOT_FIRST"}


@dataclass
class FormatValidation:
    """官方 format validate 的结果（只保留本项目用得到的部分）。"""

    ok: bool
    records: int
    docs: int
    doc_types: list[str] = field(default_factory=list)
    pcb_records: int = 0
    error_count: int = 0
    warning_count: int = 0
    lenient: bool = True
    raw_summary: dict = field(default_factory=dict)
    problems: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "records": self.records,
            "docs": self.docs,
            "doc_types": self.doc_types,
            "pcb_records": self.pcb_records,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "lenient": self.lenient,
        }


def _coerce_path(value: object) -> str | None:
    if not isinstance(value, (str, os.PathLike)):
        return None
    try:
        raw = os.fspath(value)
    except TypeError:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw


def validate_file(path: str, lenient: bool = True) -> FormatValidation | None:
    """调用官方 format validate 校验一个 eprj3 源文件。

    返回 None 表示**未能执行**（CLI 不存在、超时、输出不可解析）。
    调用方必须把 None 当作「未做交叉验证」，不得当作「校验通过」。
    """
    raw_path = _coerce_path(path)
    if raw_path is None:
        return None
    if not cli_available():
        return None

    cmd = [cli_path(), "format", "validate", "--file", raw_path]
    if lenient:
        cmd += ["--lenient", "true"]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SEC,
            encoding="utf-8",
            errors="replace",
        )
    except (subprocess.TimeoutExpired, OSError, UnicodeError):
        return None

    payload = _last_json(proc.stdout)
    if payload is None or ("value" in payload and payload.get("ok") is not True):
        return None

    value = payload.get("value", payload)
    if not isinstance(value, dict) or not isinstance(value.get("ok"), bool):
        return None

    inp = value.get("input")
    docs = value.get("docs")
    summary = value.get("summary")
    problems = value.get("problems", [])
    if not (
        isinstance(inp, dict) and type(inp.get("records")) is int and inp["records"] >= 0
        and isinstance(docs, list) and all(isinstance(doc, dict) for doc in docs)
        and isinstance(summary, dict)
        and all(type(summary.get(key, 0)) is int and summary.get(key, 0) >= 0
                for key in ("error", "warning", "info"))
        and isinstance(problems, list) and all(isinstance(problem, dict) for problem in problems)
    ):
        return None

    # PCB 文档的记录数：取最后一个 docType == "PCB" 的文档（与本项目「最后一块是板子」一致）
    pcb_records = 0
    doc_types: list[str] = []
    for d in docs:
        raw_dt = d.get("docType")
        if raw_dt is None:
            dt = ""
        elif isinstance(raw_dt, str):
            dt = raw_dt
        else:
            return None
        doc_types.append(dt)
        if dt == "PCB":
            raw_rec = d.get("records")
            if raw_rec is None:
                pcb_records = 0
            elif type(raw_rec) is int and raw_rec >= 0:
                pcb_records = raw_rec
            else:
                return None

    return FormatValidation(
        ok=value["ok"],
        records=inp["records"],
        docs=len(docs),
        doc_types=doc_types,
        pcb_records=pcb_records,
        error_count=summary.get("error", 0),
        warning_count=summary.get("warning", 0),
        lenient=lenient,
        raw_summary=summary,
        problems=problems,
    )


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_validation_archive(pcb_path: str, archive_path: str) -> dict | None:
    """用真实官方 CLI 跑一次 format validate，并把结构性计数归档为 JSON。

    归档只在 CLI 真实可用时生成，绝不由本解析器伪造官方结果。
    返回写入的 payload；CLI 不可用或输出不可解析时返回 None。
    """
    fv = validate_file(pcb_path, lenient=True)
    if fv is None:
        return None
    try:
        pcb_sha256 = _sha256_file(pcb_path)
    except OSError:
        return None
    payload = {
        "schema": 1,
        "tool": "lceda-pro format validate",
        "collected_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pcb_file": os.path.basename(pcb_path),
        "pcb_sha256": pcb_sha256,
        "lenient": True,
        "result": fv.to_dict(),
    }
    _write_text_atomic(archive_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return payload


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝归档校验 JSON 中的重复键，避免 {"ok":false,"ok":true} 覆盖失败结果。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {key!r}")
        result[key] = value
    return result


def load_validation_archive(archive_path: str, pcb_path: str) -> FormatValidation | None:
    """读归档的官方 format validate 结果，并严格核对 PCB 文件 sha256。

    文件缺失、JSON 损坏、sha256 不一致、字段类型不符均返回 None——
    调用方必须降级为 UNVERIFIABLE，不得把过期/不可信的归档当作交叉验证。
    """
    archive_s = _coerce_path(archive_path)
    pcb_s = _coerce_path(pcb_path)
    if archive_s is None or pcb_s is None:
        return None
    if not os.path.isfile(archive_s) or not os.path.isfile(pcb_s):
        return None
    try:
        with open(archive_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if (
        not isinstance(data, dict)
        or type(data.get("schema")) is not int
        or data.get("schema") != 1
    ):
        return None
    if not isinstance(data.get("pcb_sha256"), str):
        return None
    try:
        if data.get("pcb_sha256") != _sha256_file(pcb_s):
            return None
    except OSError:
        return None
    res = data.get("result")
    if not isinstance(res, dict):
        return None
    doc_types_raw = res.get("doc_types", [])
    if not (
        isinstance(res.get("ok"), bool)
        and type(res.get("records")) is int and res["records"] >= 0
        and type(res.get("docs")) is int and res["docs"] >= 0
        and type(res.get("pcb_records", 0)) is int and res.get("pcb_records", 0) >= 0
        and type(res.get("error_count", 0)) is int and res.get("error_count", 0) >= 0
        and type(res.get("warning_count", 0)) is int and res.get("warning_count", 0) >= 0
        and isinstance(doc_types_raw, list)
        and all(isinstance(t, str) for t in doc_types_raw)
        and isinstance(data.get("lenient", True), bool)
    ):
        return None
    return FormatValidation(
        ok=res["ok"],
        records=res["records"],
        docs=res["docs"],
        doc_types=list(doc_types_raw),
        pcb_records=res.get("pcb_records", 0),
        error_count=res.get("error_count", 0),
        warning_count=res.get("warning_count", 0),
        lenient=bool(data.get("lenient", True)),
    )


def _validate_manifest(path: Path) -> dict:
    entry = {"path": path.name, "validator": "json", "status": "passed", "problems": []}
    try:
        if not isinstance(
            json.loads(
                path.read_text(encoding="utf-8-sig"),
                object_pairs_hook=_unique_json_fields,
            ),
            dict,
        ):
            raise ValueError("工程清单必须是 JSON 对象")
    except OSError as exc:
        entry.update(status="unavailable", reason=str(exc))
    except (ValueError, RecursionError) as exc:
        entry["status"] = "invalid"
        problem = {"code": "MANIFEST_NOT_JSON", "severity": "error", "message": str(exc)}
        if isinstance(exc, json.JSONDecodeError):
            problem.update(fileLine=exc.lineno, column=exc.colno)
        entry["problems"].append(problem)
    return entry


def _known_metadata_error(problem: dict) -> bool:
    """Only permit read-only evidence collection for observed editor metadata errors."""
    if "value" not in problem:
        return False
    doc, kind, key = (problem.get(k) for k in ("docType", "type", "field"))
    value = problem["value"]
    if problem.get("code") == "SCHEMA_PATTERN":
        return (doc in ("PCB", "FOOTPRINT") and kind == "LAYER"
                and key == "inactiveColor" and value == "#a.492f")
    if problem.get("code") != "SCHEMA_TYPE":
        return False
    if doc == "FOOTPRINT" and kind == "RULE":
        return (key == "ruleState" and type(value) is int and value == 0
                and problem.get("expected") == "string" and problem.get("id") in (
                    '["RULE","SAFE","Plane_innerPlane"]', '["RULE","SAFE","Copper_copperRegion"]',
                ))
    if value is not None:
        return False
    return (doc, kind, key, problem.get("expected")) in (
        ("PCB", "PRIMITIVE", "viewMode", "string"),
        ("PCB", "PRIMITIVE", "transparency", "number"),
        ("PCB", "PRIMITIVE", "color", "string"),
        ("FOOTPRINT", "PREFERENCE", "preferenceConfig", "string"),
        ("SCH_PAGE", "RECT", "text/groupId", "string"),
        ("SCH_PAGE", "RECT", "text/locked", "boolean"),
    )


def _validate_document(path: Path, folder: Path) -> dict:
    entry = {"path": path.relative_to(folder).as_posix(), "validator": "lceda-pro format validate"}
    result = validate_file(str(path))
    if result is None:
        return {**entry, "status": "unavailable", "reason": "官方 CLI 未返回可用的校验结果"}
    expected = DOCUMENT_TYPES[path.suffix.lower()]
    errors = [problem for problem in result.problems if problem.get("severity") == "error"]
    entry.update(result.to_dict(), problems=result.problems, summary=result.raw_summary)
    if any(problem.get("code") in STRUCTURAL_ERRORS for problem in errors):
        return {**entry, "status": "invalid"}
    # 已见于客户端正常回读的工程：缺的是库符号中的图片，保留源诊断，允许继续电气验收。
    image_errors = [
        problem for problem in errors
        if problem.get("code") == "REF_DANGLING" and problem.get("docType") == "SYMBOL"
        and problem.get("type") == "OBJ" and problem.get("field") == "content"
        and isinstance(problem.get("value"), str)
        and problem["value"].startswith("blob:")
    ]
    only_image_errors = bool(image_errors) and len(image_errors) == len(errors) == result.error_count
    if (expected in result.doc_types and not result.ok and not only_image_errors
            and 0 < len(errors) == result.error_count
            and all(p in image_errors or _known_metadata_error(p) for p in errors)):
        entry["can_collect_for_review"] = True
    if expected not in result.doc_types or (
        (not result.ok or result.error_count or errors) and not only_image_errors
    ):
        return {**entry, "status": "needs_review", "expected_doc_type": expected}
    if only_image_errors:
        entry["advisory"] = "符号引用的图片缺失，保留官方错误并继续电气验收"
    return {**entry, "status": "passed"}


def _safe_resolve(path: Path, label: str) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"无法解析工程路径 {label}: {exc}") from exc


def validate_project(project: Path) -> dict:
    """校验工程清单和现有文档，保留逐文件诊断。"""
    if not isinstance(project, (str, os.PathLike)):
        raise ValueError(f"project 必须是路径字符串或 Path 对象，实际为 {type(project).__name__}")
    try:
        raw = os.fspath(project)
    except TypeError as exc:
        raise ValueError(f"project 路径对象无效: {type(project).__name__}: {exc}") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"project 必须是非空路径字符串，实际为 {type(raw).__name__}")
    project = Path(raw)
    requested = project.suffix.lower() == ".eprj3"
    folder = _safe_resolve(project.parent if requested else project, str(project))
    if not folder.is_dir():
        raise ValueError(f"工程目录不存在或不是目录: {folder}")
    try:
        manifests = sorted(path for path in folder.iterdir() if path.suffix.lower() == ".eprj3" and path.is_file())
    except OSError as exc:
        raise ValueError(f"工程目录不可读: {folder}: {exc}") from exc
    if len(manifests) != 1 or (
        requested
        and _safe_resolve(project, project.name) != _safe_resolve(manifests[0], manifests[0].name)
    ):
        raise ValueError("工程目录须包含唯一一份 .eprj3 工程清单")
    manifest = manifests[0]
    try:
        documents = sorted(
            path
            for path in folder.rglob("*")
            if path.suffix.lower() in DOCUMENT_TYPES and path.is_file()
        )
    except OSError as exc:
        raise ValueError(f"工程目录遍历失败: {folder}: {exc}") from exc
    for path in [manifest, *documents]:
        rel = path.relative_to(folder).as_posix()
        if not _safe_resolve(path, rel).is_relative_to(folder):
            raise ValueError(f"工程内容指向目录之外：{path.relative_to(folder)}")
    entries = [_validate_manifest(manifest)]
    entries.extend(_validate_document(path, folder) for path in documents)
    reasons = {"invalid": "工程源码结构损坏", "unavailable": "工程格式校验缺少证据",
               "needs_review": "官方校验结果需复核"}
    for status, reason in reasons.items():
        problem_file = next((entry["path"] for entry in entries if entry["status"] == status), None)
        if problem_file:
            report = {"status": status, "reason": f"{reason}：{problem_file}", "files": entries}
            if status == "needs_review" and all(
                e["status"] == "passed" or e.get("can_collect_for_review") for e in entries
            ):
                report["metadata_review_files"] = [e["path"] for e in entries if e.get("can_collect_for_review")]
            return report
    if not documents:
        return {"status": "unavailable", "reason": "工程目录未包含可校验的源码", "files": entries}
    return {"status": "passed", "reason": "工程清单与源码通过格式预检", "files": entries,
            "advisory_files": [entry["path"] for entry in entries if "advisory" in entry]}
