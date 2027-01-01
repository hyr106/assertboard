#!/usr/bin/env python3
"""AssertBoard MCP server（stdio，零依赖）。

把断言引擎暴露为 MCP 工具，让任意宿主 Agent 都能在投板前调用验收，
而不必自己拼命令行。

设计约束
--------
1. **只读**：所有工具都不写案例目录。缺陷注入只在临时目录里改写副本，结束后清理。
2. **不触发模型调用**：故意不暴露 `crosscheck` 与 `generate`。
   这两个会花钱调用外部模型，是否调用应由人决定，不该由宿主 Agent 自行触发。
3. **stdout 只写 JSON-RPC**：任何日志都走 stderr，否则会破坏协议帧。
4. **工具执行失败用 isError 返回**，不用协议级错误——宿主需要看到可读的原因。

用法：
    python mcp/assertboard_mcp.py

在宿主 Agent 的 MCP 配置中登记：
    {"command": "python", "args": ["<仓库>/mcp/assertboard_mcp.py"]}
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO_ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from assertboard import __version__  # noqa: E402
from assertboard.diff import compare_reports, gate_report, load_report, validate_report  # noqa: E402
from assertboard.engine import build_context, load_assertions, render_markdown, run_case  # noqa: E402
from assertboard.evaluators import available_kinds  # noqa: E402
from assertboard.handoff import run_handoff  # noqa: E402

SERVER_NAME = "assertboard"
SERVER_VERSION = __version__
SUPPORTED_PROTOCOLS = ("2025-06-18", "2024-11-05")
DEFAULT_PROTOCOL = "2024-11-05"


def _safe_text(value: Any) -> str:
    """安全转字符串（防 10**5000 repr 溢出与坏 __str__）并清除孤立代理。"""
    try:
        s = value if isinstance(value, str) else str(value)
    except Exception:  # noqa: BLE001
        return "<unprintable>"
    return _clean_str(s)


def _clean_str(s: str) -> str:
    """把孤立 UTF-16 代理字符替换为 '?'，确保 UTF-8 编码与 stdio 输出不崩。"""
    if not isinstance(s, str):
        return _clean_str(_safe_text(s))
    return s.encode("utf-8", errors="replace").decode("utf-8")


def _json_safe(value: Any, _depth: int = 0) -> Any:
    """递归清洗为严格 JSON 可编码结构（无 NaN/Infinity、无超大 int、无孤立代理）。"""
    if _depth > 64:
        return "<deep>"
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        return value if value.bit_length() <= 4096 else _safe_text(value)
    if isinstance(value, str):
        return _clean_str(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = _clean_str(k) if isinstance(k, str) else _safe_text(k)
            out[key] = _json_safe(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        seq = value if isinstance(value, (list, tuple)) else sorted(value, key=_safe_text)
        return [_json_safe(x, _depth + 1) for x in seq]
    return _safe_text(value)


def _json_dumps(obj: Any, *, ensure_ascii: bool = False, indent: int | None = 2) -> str:
    cleaned = _json_safe(obj)
    text = json.dumps(cleaned, ensure_ascii=ensure_ascii, indent=indent, allow_nan=False, default=_safe_text)
    return _clean_str(text)


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_text(k)!r}")
        out[k] = v
    return out


def _coerce_path_arg(raw: Any, key: str) -> tuple[str | None, str | None]:
    """校验路径参数类型并排除返回 bytes 的 PathLike；返回 (文本或 None, 错误信息或 None)。"""
    if raw is None:
        return None, None
    if not isinstance(raw, (str, os.PathLike)):
        return None, f"参数 {key} 必须是路径字符串，实际类型 {type(raw).__name__}"
    try:
        path = os.fspath(raw)
    except TypeError:
        return None, f"参数 {key} 必须是有效的路径字符串"
    if not isinstance(path, str):
        return None, f"参数 {key} 必须是文本路径，不能是 {type(path).__name__}"
    return path, None


# --------------------------------------------------------------------------
# 工具实现：每个函数返回 (文本, is_error)
# --------------------------------------------------------------------------


def _tool_list_assertion_kinds(args: dict[str, Any]) -> tuple[str, bool]:
    kinds = available_kinds()
    describe = args.get("describe")
    search = args.get("search")
    severity = args.get("severity")
    prefix = args.get("prefix")
    has_filters = any(x is not None and str(x).strip() != "" for x in (search, severity, prefix))
    if describe and has_filters:
        return "参数 describe 不能与 search / severity / prefix 同时使用", True

    if describe:
        from assertboard.llm.prompt import describe_kind

        payload = describe_kind(_safe_text(describe))
        if payload is None:
            return (
                f"未知的断言类型: {_safe_text(describe)}。不带 describe 调用本工具可查看全部 {len(kinds)} 类。",
                True,
            )
        return _json_dumps(payload, ensure_ascii=False, indent=2), False

    if has_filters:
        from assertboard.llm.prompt import describe_kind

        search_q = _safe_text(search).strip().lower() if search is not None else ""
        prefix_q = _safe_text(prefix).strip().lower() if prefix is not None else ""
        sev_q = _safe_text(severity).strip().lower() if severity is not None else ""
        matched: list[dict[str, Any]] = []
        for k in kinds:
            spec = describe_kind(k)
            if spec is None:
                continue
            if prefix_q and not k.lower().startswith(prefix_q):
                continue
            if sev_q and str(spec.get("severity") or "").lower() != sev_q:
                continue
            if search_q:
                parts = [k, str(spec.get("summary") or "")]
                for pk, pd in (spec.get("params") or {}).items():
                    parts.append(str(pk))
                    parts.append(str(pd))
                if search_q not in " ".join(parts).lower():
                    continue
            matched.append(
                {
                    "kind": k,
                    "severity": spec.get("severity", ""),
                    "summary": spec.get("summary", ""),
                }
            )
        filters = {
            k: v
            for k, v in (
                ("search", _safe_text(search).strip() if search is not None and _safe_text(search).strip() else None),
                ("severity", sev_q or None),
                ("prefix", _safe_text(prefix).strip() if prefix is not None and _safe_text(prefix).strip() else None),
            )
            if v is not None
        }
        return _json_dumps(
            {
                "count": len(matched),
                "total": len(kinds),
                "filters": filters,
                "kinds": matched,
                "note": "筛选仅按类型名、默认严重度、摘要与参数说明匹配；传 describe=<kind> 可查看单类完整参数规格与示例。",
            },
            ensure_ascii=False,
            indent=2,
        ), False

    return _json_dumps(
        {
            "count": len(kinds),
            "kinds": kinds,
            "note": "断言类型由求值器注册表决定；模型生成断言时只能使用这里列出的类型。传 describe=<kind> 可查看该类断言的参数说明与示例。",
        },
        ensure_ascii=False,
        indent=2,
    ), False


def _tool_list_cases(args: dict[str, Any]) -> tuple[str, bool]:
    raw_root, root_err = _coerce_path_arg(args.get("cases_root"), "cases_root")
    if root_err:
        return root_err, True
    if raw_root is not None and raw_root != "" and not raw_root.strip():
        return "参数 cases_root 不能为空白字符串", True
    root = os.path.abspath(raw_root if raw_root else os.path.join(REPO_ROOT, "cases"))
    if not os.path.isdir(root):
        return f"案例根目录不存在: {root}", True

    try:
        entries = sorted(os.listdir(root))
    except OSError as exc:
        return f"案例根目录不可读: {_safe_text(root)}: {_safe_text(exc)}", True
    out = []
    for name in entries:
        apath = os.path.join(root, name, "assertions.json")
        if not os.path.isfile(apath):
            continue
        try:
            meta, assertions = load_assertions(apath)
        except Exception as exc:
            out.append({"case": _clean_str(name), "error": f"{type(exc).__name__}: {_safe_text(exc)}"})
            continue
        out.append(
            {
                "case": _clean_str(meta.get("case", name)) if isinstance(meta, dict) else _clean_str(name),
                "dir": _clean_str(os.path.join(root, name)),
                "assertion_count": len(assertions),
                "kinds_used": sorted({a.kind for a in assertions}),
            }
        )

    if not out:
        return f"在 {_safe_text(root)} 下没有找到含 assertions.json 的案例", True
    return _json_dumps({"cases": out}, ensure_ascii=False, indent=2), False


def _tool_run_acceptance(args: dict[str, Any]) -> tuple[str, bool]:
    case_dir, path_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if path_err:
        return path_err, True
    if not case_dir or not case_dir.strip():
        return "缺少参数 case_dir", True
    case_dir = os.path.abspath(case_dir)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {case_dir}", True

    raw_af, af_err = _coerce_path_arg(args.get("assertions_file"), "assertions_file")
    if af_err:
        return af_err, True
    if raw_af is not None and raw_af != "" and not raw_af.strip():
        return "参数 assertions_file 不能为空白字符串", True
    assertion_file: str | None = None
    if raw_af:
        assertion_file = os.path.abspath(raw_af)
        if not os.path.isfile(assertion_file):
            return f"断言集文件不存在: {_safe_text(assertion_file)}", True

    try:
        report = run_case(case_dir, assertion_file)
    except FileNotFoundError as exc:
        return f"取证失败: {_safe_text(exc)}", True
    except Exception as exc:
        return f"验收执行失败: {type(exc).__name__}: {_safe_text(exc)}", True

    def _verdict_str(v: Any) -> str:
        return v.value if hasattr(v, "value") and isinstance(v.value, str) else _safe_text(v)

    fails = [r for r in report.results if _verdict_str(r.verdict) == "FAIL"]
    unver = [r for r in report.results if _verdict_str(r.verdict) == "UNVERIFIABLE"]
    errors = [r for r in report.results if _verdict_str(r.verdict) == "ERROR"]

    payload: dict[str, Any] = {
        "case": report.case,
        "generated_at": report.generated_at,
        "summary": report.summary,
        "release": report.release,
        "decidability": report.decidability,
        "failures": [
            {
                "id": r.assertion_id,
                "kind": r.kind,
                "description": r.description,
                "evidence": r.evidence,
                "violations": [v.to_dict() for v in r.violations],
            }
            for r in fails
        ],
        "unverifiable": [
            {"id": r.assertion_id, "description": r.description, "note": r.note}
            for r in unver
        ],
        "errors": [{"id": r.assertion_id, "note": r.note} for r in errors],
        "exit_code_would_be": 1 if (fails or errors) else 0,
    }
    if report.runtime_provenance is not None:
        payload["runtime_provenance"] = report.runtime_provenance

    since_report = args.get("since_report")
    if since_report is not None:
        if not isinstance(since_report, str) or not since_report.strip():
            return "参数 since_report 必须是非空的报告 JSON 路径", True
        baseline_path = os.path.abspath(since_report)
        if not os.path.isfile(baseline_path):
            return f"基线报告不存在: {baseline_path}", True
        try:
            with open(baseline_path, encoding="utf-8-sig") as f:
                old_report = json.load(f, object_pairs_hook=_unique_json_fields)
        except Exception as exc:
            return f"基线报告读取失败: {type(exc).__name__}: {_safe_text(exc)}", True
        try:
            validate_report(old_report, source="基线报告")
        except ValueError as exc:
            return f"基线报告格式无效：{_safe_text(exc)}", True
        policy = str(args.get("fail_on") or "new-fail")
        try:
            diff = compare_reports(old_report, report.to_dict(), fail_on=policy)
        except ValueError as exc:
            return f"{_safe_text(exc)}（可选 new-fail / new-fail-or-unverifiable / any-fail）", True
        buckets = diff["buckets"]
        payload["baseline_comparison"] = {
            "old": {
                "case": diff["old"]["case"],
                "generated_at": diff["old"]["generated_at"],
                "release": diff["old"]["release"],
            },
            "new": {
                "case": diff["new"]["case"],
                "generated_at": diff["new"]["generated_at"],
                "release": diff["new"]["release"],
            },
            "summary": diff["summary"],
            "gate": diff["gate"],
            "new_fail": buckets["new_fail"],
            "persisting": buckets["persisting"],
            "new_unverifiable": buckets["new_unverifiable"],
            "fixed": buckets["fixed"],
            "unverifiable_resolved": buckets["unverifiable_resolved"],
        }
        payload["gate_exit_code_would_be"] = 0 if diff["gate"]["passed"] else 1

    if args.get("include_markdown"):
        payload["markdown"] = render_markdown(report)

    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _tool_run_handoff(args: dict[str, Any]) -> tuple[str, bool]:
    keys = ("project", "assertions_file", "output_dir")
    for key in keys:
        if not isinstance(args.get(key), str) or not args[key].strip():
            return f"缺少有效路径参数 {key}", True
    project, assertions, output = (Path(args[key]) for key in keys)
    try:
        output = output.resolve()
        gate = run_handoff(project, assertions, output)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        return f"交接作业未完成: {_safe_text(exc)}", True
    return _json_dumps({**gate, "output_dir": str(output)}, ensure_ascii=False, indent=2), False


def _tool_run_defect_injection(args: dict[str, Any]) -> tuple[str, bool]:
    case_dir, path_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if path_err:
        return path_err, True
    if not case_dir or not case_dir.strip():
        return "缺少参数 case_dir", True
    case_dir = os.path.abspath(case_dir)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {_safe_text(case_dir)}", True

    from assertboard.inject import defects_for, run_study

    raw = args.get("defects")
    if raw is None:
        ids: list[str] | None = None
    elif isinstance(raw, list):
        if not all(isinstance(x, str) and x.strip() for x in raw):
            return (
                "参数 defects 数组只能包含非空字符串缺陷编号（不会静默放大或丢弃无效项）",
                True,
            )
        ids = [x.strip() for x in raw]
    elif isinstance(raw, str):
        ids = [s.strip() for s in raw.split(",") if s.strip()]
    else:
        return "参数 defects 必须是逗号分隔的缺陷编号字符串", True
    if raw is not None and not ids:
        return (
            "参数 defects 未指定任何有效缺陷编号，不会静默放大为全部缺陷；"
            "如需运行全部缺陷请省略 defects 参数",
            True,
        )

    # 缺陷编号与位号/网络名是案例专属的：必须按当前案例的缺陷池校验，
    # 不能拿案例 1 的 DEFECTS 列表拒绝其它案例的合法编号（如 E01）。
    try:
        known = {d.id for d in defects_for(case_dir)}
    except Exception as exc:
        return f"读取案例缺陷池失败: {type(exc).__name__}: {_safe_text(exc)}", True
    unknown = [i for i in ids or [] if i not in known]
    if unknown:
        return f"未知的缺陷编号 {_safe_text(unknown)}；该案例可选: {_safe_text(sorted(known))}", True

    try:
        work = tempfile.mkdtemp(prefix="assertboard-mcp-inject-")
    except OSError as exc:
        return f"无法创建注入临时目录: {_safe_text(exc)}", True
    try:
        study = run_study(case_dir, work, ids if ids else None)
    except Exception as exc:
        return f"注入实验失败: {type(exc).__name__}: {_safe_text(exc)}", True
    finally:
        # 源案例只读；临时副本用完即删，不留垃圾目录。
        shutil.rmtree(work, ignore_errors=True)

    return _json_dumps(
        {
            "summary": study["summary"],
            "results": study["results"],
            "note": "源案例目录未被修改（注入只作用于临时副本）。",
        },
        ensure_ascii=False,
        indent=2,
    ), False


def _tool_propose_repairs(args: dict[str, Any]) -> tuple[str, bool]:
    case_dir, path_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if path_err:
        return path_err, True
    if not case_dir or not case_dir.strip():
        return "缺少参数 case_dir", True
    case_dir = os.path.abspath(case_dir)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {case_dir}", True

    raw_af, af_err = _coerce_path_arg(args.get("assertions_file"), "assertions_file")
    if af_err:
        return af_err, True
    if raw_af is not None and raw_af != "" and not raw_af.strip():
        return "参数 assertions_file 不能为空白字符串", True
    assertion_file: str | None = None
    if raw_af:
        assertion_file = os.path.abspath(raw_af)
        if not os.path.isfile(assertion_file):
            return f"断言集文件不存在: {assertion_file}", True

    from assertboard.repair import build_proposals, run_repair_study

    include_regression = bool(args.get("include_regression", False))
    try:
        report = run_case(case_dir, assertion_file)
        proposals = build_proposals(case_dir, assertion_file, report=report)
        regression_info = None
        if include_regression:
            with tempfile.TemporaryDirectory(prefix="assertboard-mcp-regress-") as tmpdir:
                study = run_repair_study(
                    case_dir, tmpdir, assertion_file=assertion_file, refresh_runtime=False
                )
                regression_info = study.get("regression")
    except Exception as exc:
        return f"生成修复提案失败: {type(exc).__name__}: {_safe_text(exc)}", True

    by_level: dict[str, int] = {}
    for p in proposals:
        by_level[p.level] = by_level.get(p.level, 0) + 1

    payload: dict[str, Any] = {
        "case": report.case,
        "summary": report.summary,
        "proposal_count": len(proposals),
        "by_level": by_level,
        "proposals": [p.to_dict() for p in proposals],
        "note": "严格只读：仅输出分级修复建议与连带影响，不修改任何工程文件；写回工程必须由人工确认。",
    }
    if regression_info is not None:
        payload["copy_regression"] = regression_info

    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _tool_audit_assertions(args: dict[str, Any]) -> tuple[str, bool]:
    case_dir, path_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if path_err:
        return path_err, True
    if not case_dir or not case_dir.strip():
        return "缺少参数 case_dir", True
    case_dir = os.path.abspath(case_dir)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {case_dir}", True

    raw_af, af_err = _coerce_path_arg(args.get("assertions_file"), "assertions_file")
    if af_err:
        return af_err, True
    if raw_af is not None and raw_af != "" and not raw_af.strip():
        return "参数 assertions_file 不能为空白字符串", True
    assertion_file = os.path.abspath(raw_af if raw_af else os.path.join(case_dir, "assertions.json"))
    if not os.path.isfile(assertion_file):
        return f"断言集文件不存在: {assertion_file}", True

    raw_intent = args.get("intent_text")
    if raw_intent is not None and not isinstance(raw_intent, str):
        return "参数 intent_text 必须是字符串", True
    intent_text = raw_intent or ""
    if not intent_text:
        default_intent = os.path.join(case_dir, "intent.md")
        if os.path.isfile(default_intent):
            try:
                with open(default_intent, encoding="utf-8-sig") as f:
                    intent_text = f.read()
            except (OSError, UnicodeDecodeError) as exc:
                return f"设计意图文件不可读: {_safe_text(default_intent)}: {_safe_text(exc)}", True

    from assertboard.cli import _find_netlist
    from assertboard.evidence import load_netlist
    from assertboard.llm.generate import audit_assertion_coverage, validate_assertions

    try:
        with open(assertion_file, encoding="utf-8-sig") as f:
            doc = json.load(f, object_pairs_hook=_unique_json_fields)
        nl_path = _find_netlist(case_dir)
        if not nl_path or not os.path.isfile(nl_path):
            return "该案例缺少可解析网表，无法执行断言静态盲区审计", True
        from assertboard.baseline import build_digest
        nl = load_netlist(nl_path)
        schema_errors = validate_assertions(doc, nl)
        eng_evidence = ""
        try:
            eng_evidence = build_digest(case_dir, include_track_rule_scope=True)
        except Exception:
            eng_evidence = ""
        coverage_warnings = (
            audit_assertion_coverage(doc, nl, intent_text, engineering_evidence=eng_evidence)
            if isinstance(doc, dict) and not schema_errors
            else []
        )
    except Exception as exc:
        return f"断言审计失败: {type(exc).__name__}: {_safe_text(exc)}", True

    return _json_dumps(
        {
            "assertions_file": assertion_file,
            "valid": len(schema_errors) == 0,
            "schema_errors": schema_errors,
            "coverage_warnings": coverage_warnings,
            "note": "零模型调用的 5 层确定性静态校验与盲区覆盖审计（可检出『未短接≠拓扑正确』等常见漏检）。",
        },
        ensure_ascii=False,
        indent=2,
    ), False


def _tool_inspect_board_summary(args: dict[str, Any]) -> tuple[str, bool]:
    case_dir, path_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if path_err:
        return path_err, True
    if not case_dir or not case_dir.strip():
        return "缺少参数 case_dir", True
    case_dir = os.path.abspath(case_dir)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {case_dir}", True

    from assertboard.baseline import build_digest

    try:
        digest = build_digest(case_dir, include_track_rule_scope=True)
    except Exception as exc:
        return f"读取工程事实摘要失败: {type(exc).__name__}: {_safe_text(exc)}", True

    return _json_dumps(
        {
            "case_dir": case_dir,
            "digest": digest,
            "note": "仅读取工程导出与 .epcb2 真实数据，不修改源工程、不触发模型调用。",
        },
        ensure_ascii=False,
        indent=2,
    ), False


def _load_report_arg(args: dict[str, Any], key: str, label: str) -> tuple[dict | None, tuple[str, bool] | None]:
    """读取并校验报告路径参数；失败返回 (None, 错误结果)。"""
    raw, err = _coerce_path_arg(args.get(key), key)
    if err:
        return None, (err, True)
    if not raw or not raw.strip():
        return None, (f"缺少有效路径参数 {key}", True)
    path = os.path.abspath(raw)
    if not os.path.isfile(path):
        return None, (f"{label}不存在: {_safe_text(path)}", True)
    try:
        report = load_report(path)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        return None, (f"{label}读取或校验失败: {_safe_text(exc)}", True)
    return report, None


def _brief_report(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "case": report.get("case", ""),
        "generated_at": report.get("generated_at", ""),
        "release": report.get("release", {}),
    }


def _tool_diff_reports(args: dict[str, Any]) -> tuple[str, bool]:
    old_report, err = _load_report_arg(args, "old_report", "旧版报告")
    if err:
        return err
    new_report, err = _load_report_arg(args, "new_report", "新版报告")
    if err:
        return err
    assert old_report is not None and new_report is not None
    policy = str(args.get("fail_on") or "new-fail")
    try:
        diff = compare_reports(old_report, new_report, fail_on=policy)
    except ValueError as exc:
        return f"{_safe_text(exc)}（可选 new-fail / new-fail-or-unverifiable / any-fail）", True
    payload = {
        "old": _brief_report(old_report),
        "new": _brief_report(new_report),
        "summary": diff["summary"],
        "gate": diff["gate"],
        "buckets": diff["buckets"],
        "gate_exit_code_would_be": 0 if diff["gate"]["passed"] else 1,
        "note": "只读对比两份历史报告，不写任何文件、不调用模型。",
    }
    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _tool_gate_report(args: dict[str, Any]) -> tuple[str, bool]:
    report, err = _load_report_arg(args, "report", "待门禁报告")
    if err:
        return err
    assert report is not None
    since_raw = args.get("since_report")
    policy_arg = args.get("fail_on")
    try:
        if since_raw is not None and str(since_raw).strip():
            old_report, err = _load_report_arg(args, "since_report", "基线报告")
            if err:
                return err
            assert old_report is not None
            policy = str(policy_arg or "new-fail")
            diff = compare_reports(old_report, report, fail_on=policy)
            payload: dict[str, Any] = {
                "schema": 1,
                "case": report.get("case", ""),
                "generated_at": report.get("generated_at", ""),
                "release": diff["new"]["release"],
                "gate": diff["gate"],
                "diff_summary": diff["summary"],
            }
        else:
            policy = str(policy_arg or "any-fail")
            payload = gate_report(report, fail_on=policy)
    except ValueError as exc:
        return f"{_safe_text(exc)}（可选 new-fail / new-fail-or-unverifiable / any-fail）", True
    payload = dict(payload)
    payload["gate_exit_code_would_be"] = 0 if payload["gate"].get("passed") is True else 1
    payload["note"] = "只读门禁结论：不写 SARIF/JUnit/JSON 文件、不调用模型，退出语义与 assertboard gate 一致。"
    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _tool_suggest_assertions(args: dict[str, Any]) -> tuple[str, bool]:
    raw_case, case_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if case_err:
        return case_err, True
    if not raw_case or not raw_case.strip():
        return "缺少有效路径参数 case_dir", True
    case_dir = os.path.abspath(raw_case)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {_safe_text(case_dir)}", True
    modules = args.get("modules")
    if modules is not None:
        if not isinstance(modules, list) or not all(isinstance(m, str) and m.strip() for m in modules):
            return "参数 modules 必须是由非空字符串组成的数组（如 [\"i2c\", \"power\"]）", True
        modules = [m.strip() for m in modules]
    try:
        from assertboard.templates import MODULE_NAMES, suggest_for_context

        if modules:
            bad = sorted(set(modules) - set(MODULE_NAMES))
            if bad:
                return f"未知模板包 {bad}；可选: {sorted(MODULE_NAMES)}", True
        _, _, ctx = build_context(case_dir)
        result = suggest_for_context(ctx, modules=modules, all_packs=bool(args.get("all", False)))
    except ValueError as exc:
        return f"生成候选失败: {_safe_text(exc)}", True
    except Exception as exc:  # noqa: BLE001
        return f"读取案例失败: {type(exc).__name__}: {_safe_text(exc)}", True
    result = dict(result)
    result["note"] = "只读候选建议：不写入断言集、不修改案例目录；确认意图依据后由人工合并。"
    return _json_dumps(result, ensure_ascii=False, indent=2), False


def _tool_check_intent_coverage(args: dict[str, Any]) -> tuple[str, bool]:
    raw_case, case_err = _coerce_path_arg(args.get("case_dir"), "case_dir")
    if case_err:
        return case_err, True
    if not raw_case or not raw_case.strip():
        return "缺少有效路径参数 case_dir", True
    case_dir = os.path.abspath(raw_case)
    if not os.path.isdir(case_dir):
        return f"案例目录不存在: {_safe_text(case_dir)}", True

    raw_af, af_err = _coerce_path_arg(args.get("assertions_file"), "assertions_file")
    if af_err:
        return af_err, True
    assertion_file: str | None = None
    if raw_af is not None and raw_af.strip():
        assertion_file = os.path.abspath(raw_af)
        if not os.path.isfile(assertion_file):
            return f"断言集文件不存在: {_safe_text(assertion_file)}", True

    from assertboard.intent_coverage import (
        evaluate_intent_coverage,
        render_intent_coverage_markdown,
    )

    try:
        payload = evaluate_intent_coverage(case_dir, assertion_file)
        if args.get("include_markdown"):
            payload = dict(payload)
            payload["markdown"] = render_intent_coverage_markdown(payload)
    except (FileNotFoundError, ValueError, OSError, TypeError) as exc:
        return f"意图覆盖率评测失败: {_safe_text(exc)}", True

    payload = dict(payload)
    payload["note"] = "只读意图覆盖率评测：不修改工程、不调用模型；未覆盖章节附确定性 suggested_kinds 参考。"
    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _tool_check_environment(args: dict[str, Any]) -> tuple[str, bool]:
    check_eda = bool(args.get("check_eda", False))
    raw_root, root_err = _coerce_path_arg(args.get("cases_root"), "cases_root")
    if root_err:
        return root_err, True
    cases_root: str | None = None
    if raw_root is not None and raw_root.strip():
        cases_root = os.path.abspath(raw_root)

    from assertboard.doctor import run_doctor

    try:
        payload = run_doctor(check_eda=check_eda, cases_root=cases_root)
    except (OSError, ValueError, TypeError) as exc:
        return f"环境自检失败: {_safe_text(exc)}", True

    payload = dict(payload)
    payload["note"] = "只读环境与就绪度自检：绝不输出任何模型 API 密钥值，默认离线（check_eda=false）。"
    return _json_dumps(payload, ensure_ascii=False, indent=2), False


def _resolve_contained_file(base_dir: Path, raw_file: str | None, default_name: str) -> Path:
    if raw_file is not None and not isinstance(raw_file, str):
        raise ValueError(f"快照路径参数必须是字符串，实际类型 {type(raw_file).__name__}")
    name = default_name if not raw_file or not raw_file.strip() else raw_file.strip()
    candidate = Path(name)
    resolved_base = base_dir.resolve()
    resolved = candidate.resolve() if candidate.is_absolute() else (resolved_base / candidate).resolve()
    if not resolved.is_relative_to(resolved_base):
        raise ValueError(f"快照路径越界（必须位于案例目录内）: {_safe_text(name)}")
    return resolved


def _tool_inspect_snapshots(args: dict[str, Any]) -> tuple[str, bool]:
    raw_dir = args.get("case_dir")
    if not isinstance(raw_dir, str) or not raw_dir.strip():
        return "参数 case_dir 必须是非空字符串", True
    case_dir = Path(os.path.abspath(raw_dir))
    if not case_dir.is_dir():
        return f"案例目录不存在: {_safe_text(raw_dir)}", True

    from assertboard.evidence.datasheet import DatasheetError, load_datasheet_snapshot
    from assertboard.evidence.spice import SpiceError, load_operating_point
    from assertboard.evidence.supply import SnapshotError, load_supply_snapshot

    try:
        supply_path = _resolve_contained_file(case_dir, args.get("supply_file"), "supply-snapshot.json")
        datasheet_path = _resolve_contained_file(case_dir, args.get("datasheet_file"), "datasheet-snapshot.json")
        spice_path = _resolve_contained_file(case_dir, args.get("spice_file"), "spice-operating-point.json")
    except ValueError as exc:
        return _safe_text(exc), True

    # 1) supply
    supply_info: dict[str, Any] = {
        "file": supply_path.relative_to(case_dir.resolve()).as_posix(),
        "present": supply_path.is_file(),
        "valid": False,
    }
    if supply_info["present"]:
        try:
            snap = load_supply_snapshot(str(supply_path))
            parts_out: dict[str, Any] = {}
            for lcsc in sorted(snap["parts"]):
                p = snap["parts"][lcsc]
                tiers = p.get("price_tiers") or []
                parts_out[lcsc] = {
                    "mpn": p.get("mpn", ""),
                    "stock": p.get("stock"),
                    "lifecycle": p.get("lifecycle"),
                    "unit_price": p.get("unit_price"),
                    "moq": p.get("moq"),
                    "price_tiers_count": len(tiers) if isinstance(tiers, list) else 0,
                }
            supply_info.update({
                "valid": True,
                "currency": snap.get("currency", ""),
                "captured_at": snap.get("captured_at", ""),
                "part_count": len(parts_out),
                "parts": parts_out,
            })
        except (SnapshotError, OSError, ValueError, TypeError) as exc:
            supply_info["error"] = _safe_text(exc)

    # 2) datasheet（显式省略本地 pdf 绝对路径，防泄露宿主路径）
    datasheet_info: dict[str, Any] = {
        "file": datasheet_path.relative_to(case_dir.resolve()).as_posix(),
        "present": datasheet_path.is_file(),
        "valid": False,
    }
    if datasheet_info["present"]:
        try:
            snap = load_datasheet_snapshot(str(datasheet_path))
            ds_parts: dict[str, Any] = {}
            for lcsc in sorted(snap["parts"]):
                entry = snap["parts"][lcsc]
                ds_parts[lcsc] = {
                    "mpn": entry.get("mpn", ""),
                    "package": entry.get("package", ""),
                    "pdf_sha256": entry.get("pdf_sha256", ""),
                    "fields": {
                        fname: {"value": fv.get("value"), "unit": fv.get("unit", "")}
                        for fname, fv in sorted((entry.get("fields") or {}).items())
                        if isinstance(fv, dict)
                    },
                }
            datasheet_info.update({
                "valid": True,
                "part_count": len(ds_parts),
                "parts": ds_parts,
            })
        except (DatasheetError, OSError, ValueError, TypeError) as exc:
            datasheet_info["error"] = _safe_text(exc)

    # 3) spice
    spice_info: dict[str, Any] = {
        "file": spice_path.relative_to(case_dir.resolve()).as_posix(),
        "present": spice_path.is_file(),
        "valid": False,
    }
    if spice_info["present"]:
        try:
            op = load_operating_point(str(spice_path))
            spice_info.update({
                "valid": True,
                "simulator": op.get("simulator", ""),
                "captured_at": op.get("captured_at", ""),
                "node_count": len(op.get("nodes") or {}),
                "current_count": len(op.get("currents") or {}),
                "nodes": op.get("nodes") or {},
                "currents": op.get("currents") or {},
            })
        except (SpiceError, OSError, ValueError, TypeError) as exc:
            spice_info["error"] = _safe_text(exc)

    return _json_dumps(
        {
            "case_dir": _safe_text(raw_dir),
            "supply": supply_info,
            "datasheet": datasheet_info,
            "spice": spice_info,
            "note": "只读离线快照摘要：不联网、不调用仿真器、不返回本地 PDF 路径。",
        },
        ensure_ascii=False,
        indent=2,
    ), False


def _offline_validate_jlceda_doc(path: Path, rel: str) -> dict[str, Any]:
    """纯离线结构校验 .epcb2 / .esch2 / .epan2 / .ecfg（HEAD||DATA| 行协议 + 首行 DOCHEAD）。"""
    entry: dict[str, Any] = {"path": rel, "validator": "offline-jsonl-pipe", "records": 0, "status": "passed", "problems": []}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        entry.update(status="invalid", problems=[{"code": "READ_ERROR", "message": _safe_text(exc)}])
        return entry
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        entry.update(status="invalid", problems=[{"code": "EMPTY_INPUT", "message": "文件为空"}])
        return entry

    first_type = ""
    for lineno, line in enumerate(lines, 1):
        if "||" not in line or not line.rstrip().endswith("|"):
            entry["problems"].append({"code": "BAD_FRAMING", "line": lineno, "message": "缺少 HEAD||DATA| 分隔或结尾竖线"})
            break
        head_s, _, rest = line.rstrip().partition("||")
        data_s = rest[:-1]
        try:
            head = json.loads(head_s, object_pairs_hook=_unique_json_fields)
        except (ValueError, RecursionError) as exc:
            entry["problems"].append({"code": "HEAD_NOT_JSON", "line": lineno, "message": f"HEAD 不是合法 JSON（{_safe_text(exc)}）"})
            break
        if not isinstance(head, dict):
            entry["problems"].append({"code": "HEAD_NOT_OBJECT", "line": lineno, "message": "HEAD 必须是 JSON 对象"})
            break
        if data_s == "":
            entry["records"] += 1
            if lineno == 1:
                first_type = str(head.get("type") or "")
            continue
        try:
            data = json.loads(data_s, object_pairs_hook=_unique_json_fields)
        except (ValueError, RecursionError) as exc:
            entry["problems"].append({"code": "DATA_NOT_JSON", "line": lineno, "message": f"DATA 不是合法 JSON（{_safe_text(exc)}）"})
            break
        if not isinstance(data, dict):
            entry["problems"].append({"code": "DATA_NOT_OBJECT", "line": lineno, "message": "DATA 必须是 JSON 对象"})
            break
        if lineno == 1:
            first_type = str(head.get("type") or "")
        entry["records"] += 1

    if not entry["problems"] and path.suffix.lower() != ".ecfg" and first_type != "DOCHEAD":
        entry["problems"].append(
            {"code": "DOCHEAD_NOT_FIRST", "line": 1, "message": f"首行记录类型应为 DOCHEAD，实际为 {first_type!r}"}
        )
    if entry["problems"]:
        entry["status"] = "invalid"
    return entry


def _tool_check_project_format(args: dict[str, Any]) -> tuple[str, bool]:
    raw_path = args.get("project_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return "参数 project_path 必须是非空字符串", True
    use_cli = bool(args.get("use_cli", False))
    target = Path(os.path.abspath(raw_path))
    if not target.exists():
        return f"工程路径不存在: {_safe_text(raw_path)}", True

    from assertboard.evidence.format_check import DOCUMENT_TYPES, load_validation_archive, validate_project

    # 允许传案例目录（自动识别 <case>/project）、工程目录或 .eprj3 文件
    case_hint: Path | None = None
    if target.is_dir():
        direct_manifests = sorted(p for p in target.iterdir() if p.suffix.lower() == ".eprj3" and p.is_file())
        if not direct_manifests and (target / "project").is_dir():
            case_hint = target
            target = target / "project"
    elif target.suffix.lower() != ".eprj3":
        return f"文件必须是 .eprj3 或工程目录: {_safe_text(raw_path)}", True

    if use_cli:
        try:
            res = validate_project(target)
        except (OSError, ValueError, TypeError) as exc:
            return f"官方格式校验失败: {_safe_text(exc)}", True
        res = dict(res)
        res["mode"] = "cli"
        can_review = bool(res.get("metadata_review_files"))
        res["can_continue_handoff_for_review"] = can_review
        res["note"] = (
            "已检测到已记录的编辑器元数据错误；handoff 可继续在副本上执行电气取证与断言评估，"
            "并注入 FORMAT-REVIEW 独立复核项（门禁为 needs_review 或 rejected）。"
            if can_review
            else "官方 lceda-pro format validate 校验结果；仅当 can_continue_handoff_for_review 为 true 时，handoff 会继续只读取证并附加 FORMAT-REVIEW。"
        )
        return _json_dumps(res, ensure_ascii=False, indent=2), False

    folder = (target.parent if target.is_file() else target).resolve()
    if case_hint is None and folder.name == "project":
        case_hint = folder.parent
    manifests = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".eprj3" and p.is_file())
    if len(manifests) != 1:
        return f"工程目录须包含唯一一份 .eprj3 工程清单，实际找到 {len(manifests)} 份", True
    manifest = manifests[0]
    if target.is_file() and target.resolve() != manifest.resolve():
        return "指定的 .eprj3 与工程目录内唯一清单不一致", True

    manifest_info: dict[str, Any] = {"path": manifest.name, "status": "passed", "problems": []}
    try:
        mdata = json.loads(manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_json_fields)
        if not isinstance(mdata, dict):
            raise ValueError("工程清单必须是 JSON 对象")
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        manifest_info.update(status="invalid", problems=[{"code": "MANIFEST_NOT_JSON", "message": _safe_text(exc)}])

    documents = sorted(p for p in folder.rglob("*") if p.suffix.lower() in DOCUMENT_TYPES and p.is_file())
    for p in [manifest, *documents]:
        if not p.resolve().is_relative_to(folder):
            return f"工程内容越界（指向工程目录之外）: {_safe_text(p.name)}", True

    file_results = [_offline_validate_jlceda_doc(p, p.relative_to(folder).as_posix()) for p in documents]
    if manifest_info["status"] == "invalid" or any(r["status"] == "invalid" for r in file_results):
        status = "invalid"
    elif not file_results:
        status = "unavailable"
    else:
        status = "passed"

    archive_info: dict[str, Any] | None = None
    if case_hint is not None:
        arch_path = case_hint / "runtime" / "format-validation.json"
        if arch_path.is_file():
            pcbs = [p for p in documents if p.suffix.lower() == ".epcb2"]
            matched = bool(pcbs and load_validation_archive(str(arch_path), str(pcbs[0])) is not None)
            archive_info = {"present": True, "archive_matched": matched}

    payload: dict[str, Any] = {
        "mode": "offline",
        "status": status,
        "manifest": manifest_info,
        "files": file_results,
        "summary": {
            "total_docs": len(file_results),
            "passed_docs": sum(1 for r in file_results if r["status"] == "passed"),
            "invalid_docs": sum(1 for r in file_results if r["status"] == "invalid"),
            "total_records": sum(int(r.get("records", 0)) for r in file_results),
        },
        "note": "纯离线只读结构预检（不启动 lceda-pro）；需官方 schema 校验时传 use_cli=true。",
    }
    if archive_info is not None:
        payload["validation_archive"] = archive_info
    return _json_dumps(payload, ensure_ascii=False, indent=2), False


TOOLS: dict[str, dict[str, Any]] = {
    "list_assertion_kinds": {
        "handler": _tool_list_assertion_kinds,
        "description": (
            "列出 AssertBoard 当前支持的断言类型；传 describe=<kind> 时返回该类断言的摘要、"
            "参数说明、参数类型与示例；也可按 search / severity / prefix 筛选。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "describe": {
                    "type": "string",
                    "description": "可选。断言类型名；提供时返回该类的规格（参数说明与示例）",
                },
                "search": {
                    "type": "string",
                    "description": "可选。按名称、摘要或参数说明关键词不区分大小写筛选（不可与 describe 同用）",
                },
                "severity": {
                    "type": "string",
                    "enum": ["blocker", "major", "minor", "info"],
                    "description": "可选。按默认严重度筛选（不可与 describe 同用）",
                },
                "prefix": {
                    "type": "string",
                    "description": "可选。按断言类型名前缀筛选，如 pcb_ / runtime_（不可与 describe 同用）",
                },
            },
            "additionalProperties": False,
        },
    },
    "list_cases": {
        "handler": _tool_list_cases,
        "description": "列出仓库中可验收的案例及其断言条数、所用断言类型。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cases_root": {
                    "type": "string",
                    "description": "案例根目录，默认仓库的 cases/",
                }
            },
            "additionalProperties": False,
        },
    },
    "run_acceptance": {
        "handler": _tool_run_acceptance,
        "description": (
            "对一个案例执行断言式验收。只读工程文件，返回 PASS/FAIL/UNVERIFIABLE 汇总、"
            "投板结论（release：PASS/CONDITIONAL/NO_GO、阻断项与分级计数）、可判定率摘要"
            "（decidability，含 UNVERIFIABLE 原因码）、违反项定位（位号/引脚/网络/期望/实际）"
            "与需人工确认项。提供 since_report（旧版报告 JSON）时额外返回增量对比和"
            "门禁结论 baseline_comparison（新引入/仍存在/已修复/新 UNV 与 gate 是否通过）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径，如 cases/breath-led"},
                "assertions_file": {
                    "type": "string",
                    "description": "断言集文件路径，默认 <case_dir>/assertions.json",
                },
                "include_markdown": {
                    "type": "boolean",
                    "description": "是否附带人可读的 Markdown 报告",
                },
                "since_report": {
                    "type": "string",
                    "description": "可选：旧版验收报告 JSON（assertboard run --json 产物）。提供后返回相对该基线的增量对比与门禁结论",
                },
                "fail_on": {
                    "type": "string",
                    "enum": ["new-fail", "new-fail-or-unverifiable", "any-fail"],
                    "description": "增量门禁策略，默认 new-fail（仅新增 FAIL/ERROR 阻断）",
                },
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "run_handoff": {
        "handler": _tool_run_handoff,
        "description": (
            "接收已保存的 .eprj3 与已确认的断言集。通过本机嘉立创 EDA 在副本上取证，"
            "将验收结果与证据写入新目录，并返回门禁状态。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": ".eprj3 文件或唯一工程的目录"},
                "assertions_file": {"type": "string", "description": "已确认的断言集 JSON 路径"},
                "output_dir": {"type": "string", "description": "工程外、尚不存在的作业目录"},
            },
            "required": ["project", "assertions_file", "output_dir"],
            "additionalProperties": False,
        },
    },
    "run_defect_injection": {
        "handler": _tool_run_defect_injection,
        "description": (
            "在案例的临时副本上注入已知缺陷，量化断言集的检出率与误报率。"
            "源案例目录不会被修改。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "源案例目录路径"},
                "defects": {
                    "type": "string",
                    "description": "逗号分隔的缺陷编号（默认全部，含对照组 D00）",
                },
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "propose_repairs": {
        "handler": _tool_propose_repairs,
        "description": (
            "对案例的违反项生成分级修复提案（mechanical / needs_decision / needs_design）"
            "与连带影响清单。严格只读，绝不写回工程文件。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径"},
                "assertions_file": {
                    "type": "string",
                    "description": "断言集文件路径，默认 <case_dir>/assertions.json",
                },
                "include_regression": {
                    "type": "boolean",
                    "description": "可选：是否在临时目录的工程副本上执行只读回归预览（不修改源目录，默认 false）",
                },
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "audit_assertions": {
        "handler": _tool_audit_assertions,
        "description": (
            "对候选断言集执行零模型调用的 5 层确定性静态校验与覆盖盲区审计"
            "（检查类型/参数/位号/网络，并捕获『只查隔离未查通路』等同型漏检盲区）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径"},
                "assertions_file": {
                    "type": "string",
                    "description": "待审计的断言集文件路径，默认 <case_dir>/assertions.json",
                },
                "intent_text": {
                    "type": "string",
                    "description": "可选设计意图文本；缺省自动读取 <case_dir>/intent.md",
                },
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "inspect_board_summary": {
        "handler": _tool_inspect_board_summary,
        "description": (
            "读取案例的真实工程事实摘要（网表、器件属性、PCB 叠层/规则/封装/走线/过孔、BOM 与坐标），"
            "只读不改板、不调用模型。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径"},
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "diff_reports": {
        "handler": _tool_diff_reports,
        "description": (
            "对比新旧两份验收报告（assertboard run --json 产物）：返回已修复 / 新引入 FAIL / "
            "仍存在 / 新 UNVERIFIABLE / 可判定化 / 新增与移除断言，以及按策略判定的增量门禁结论。只读。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_report": {"type": "string", "description": "旧版验收报告 JSON 路径"},
                "new_report": {"type": "string", "description": "新版验收报告 JSON 路径"},
                "fail_on": {
                    "type": "string",
                    "enum": ["new-fail", "new-fail-or-unverifiable", "any-fail"],
                    "description": "增量门禁策略，默认 new-fail（仅新增 FAIL/ERROR 阻断）",
                },
            },
            "required": ["old_report", "new_report"],
            "additionalProperties": False,
        },
    },
    "gate_report": {
        "handler": _tool_gate_report,
        "description": (
            "对单份验收报告给出 CI 门禁结论（不写任何文件）：提供 since_report 时走增量门禁"
            "（默认 new-fail），否则走全量门禁（默认 any-fail）；返回 release / gate / "
            "gate_exit_code_would_be 等字段。只读。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "report": {"type": "string", "description": "待门禁的验收报告 JSON 路径"},
                "since_report": {"type": "string", "description": "可选：基线报告 JSON 路径；提供后只阻断新增问题"},
                "fail_on": {
                    "type": "string",
                    "enum": ["new-fail", "new-fail-or-unverifiable", "any-fail"],
                    "description": "阻断策略（无 since_report 默认 any-fail；有 since_report 默认 new-fail）",
                },
            },
            "required": ["report"],
            "additionalProperties": False,
        },
    },
    "suggest_assertions": {
        "handler": _tool_suggest_assertions,
        "description": (
            "按案例网表推荐领域断言模板候选（MCU 最小系统 / I2C / USB-C / 电源 / 充电 / CAN-RS485），"
            "返回候选断言的 kind、参数与需人工确认项。只读，不写入断言集、不调用模型。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径"},
                "modules": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选：只输出指定模板包（如 [\"i2c\", \"power\"]）；省略时按网表自动检测",
                },
                "all": {"type": "boolean", "description": "可选：输出全部 6 个模板包（默认 false）"},
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "check_intent_coverage": {
        "handler": _tool_check_intent_coverage,
        "description": (
            "评测案例 intent.md 到断言集的章节覆盖率、表格细项命中率与来源可追溯率，"
            "未覆盖章节附确定性 suggested_kinds 参考。只读，不修改工程、不调用模型。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径（须含 intent.md）"},
                "assertions_file": {
                    "type": "string",
                    "description": "可选：待评测的断言集文件路径，默认 <case_dir>/assertions.json",
                },
                "include_markdown": {
                    "type": "boolean",
                    "description": "可选：是否附带 Markdown 格式的覆盖率报告",
                },
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "check_environment": {
        "handler": _tool_check_environment,
        "description": (
            "只读环境与就绪度自检（Python 版本、断言类数、ngspice、模型厂商配置状态与案例健康度）。"
            "绝不输出任何 API 密钥值，默认离线（check_eda=false）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "check_eda": {
                    "type": "boolean",
                    "description": "可选：是否探测本机 lceda-pro CLI（默认 false，保持离线快速返回）",
                },
                "cases_root": {
                    "type": "string",
                    "description": "可选：案例根目录，默认仓库的 cases/",
                },
            },
            "additionalProperties": False,
        },
    },
    "inspect_snapshots": {
        "handler": _tool_inspect_snapshots,
        "description": (
            "只读检查案例的离线器件快照（supply-snapshot.json、datasheet-snapshot.json、"
            "spice-operating-point.json）：返回是否存在、是否合法与核心摘要，不联网、不泄露本地 PDF 路径。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "case_dir": {"type": "string", "description": "案例目录路径"},
                "supply_file": {"type": "string", "description": "可选：相对案例目录的供应快照路径"},
                "datasheet_file": {"type": "string", "description": "可选：相对案例目录的数据手册快照路径"},
                "spice_file": {"type": "string", "description": "可选：相对案例目录的 SPICE 工作点快照路径"},
            },
            "required": ["case_dir"],
            "additionalProperties": False,
        },
    },
    "check_project_format": {
        "handler": _tool_check_project_format,
        "description": (
            "只读预检 .eprj3 工程清单与 .epcb2/.esch2/.epan2/.ecfg 源码格式。"
            "默认离线快速校验 HEAD||DATA| JSON-pipe 结构与首行 DOCHEAD；传 use_cli=true 调用官方 format validate。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {
                    "type": "string",
                    "description": ".eprj3 文件路径、工程目录或含 project/ 子目录的案例目录",
                },
                "use_cli": {
                    "type": "boolean",
                    "description": "可选：是否调用本机 lceda-pro format validate（默认 false，纯离线快速预检）",
                },
            },
            "required": ["project_path"],
            "additionalProperties": False,
        },
    },
}


def _tools_list_payload() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
        }
        for name, spec in TOOLS.items()
    ]


# --------------------------------------------------------------------------
# JSON-RPC 循环
# --------------------------------------------------------------------------


def _result(msg_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


_ARG_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and (
        v.bit_length() <= 1024 if isinstance(v, int) else math.isfinite(v)
    ),
}


def _validate_tool_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> str:
    """按 inputSchema 校验 arguments；通过返回空串，失败返回可读原因。"""
    props = schema.get("properties") or {}
    for key in schema.get("required") or []:
        skey = _safe_text(key)
        if skey not in arguments:
            return f"缺少必填参数 {skey}"
    if schema.get("additionalProperties") is False:
        extra = sorted({_safe_text(k) for k in arguments if k not in props})
        if extra:
            return f"包含未声明参数: {', '.join(extra)}"
    for key, value in arguments.items():
        spec = props.get(key) if isinstance(key, str) else None
        if not isinstance(spec, dict):
            continue
        k_disp = _safe_text(key)
        expected = spec.get("type")
        if isinstance(expected, str) and expected in _ARG_TYPE_CHECKS:
            if not _ARG_TYPE_CHECKS[expected](value):
                return (
                    f"参数 {k_disp} 必须是 {expected} 类型，"
                    f"实际为 {type(value).__name__}"
                )
        options = spec.get("enum")
        if isinstance(options, list) and value not in options:
            return f"参数 {k_disp} 必须是以下值之一: {', '.join(_safe_text(x) for x in options)}"
    return ""


def handle_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """处理一条 JSON-RPC 消息。通知（无 id）返回 None。"""
    if not isinstance(msg, dict):
        return _error(None, -32600, "请求必须是对象")
    method = _safe_text(msg.get("method") or "")
    msg_id = msg.get("id")

    if msg_id is None:
        # 通知（如 notifications/initialized）不需要响应
        return None

    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(msg_id, -32602, "params 必须是对象")

    if method == "initialize":
        wanted = _safe_text(params.get("protocolVersion") or "")
        version = wanted if wanted in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return _result(
            msg_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "AssertBoard 是投板前的独立验收层：只审计工程文件，不生成设计。"
                    "本 server 不提供任何写回工程或触发模型调用的工具。"
                ),
            },
        )

    if method == "ping":
        return _result(msg_id, {})

    if method == "tools/list":
        return _result(msg_id, {"tools": _tools_list_payload()})

    if method == "tools/call":
        raw_name = params.get("name")
        name = _clean_str(raw_name) if isinstance(raw_name, str) else ""
        spec = TOOLS.get(name) if name else None
        if spec is None:
            return _error(msg_id, -32602, f"未知工具: {_safe_text(name)}（可用: {sorted(TOOLS)}）")
        raw_arguments = params.get("arguments")
        arguments = {} if raw_arguments is None else raw_arguments
        if not isinstance(arguments, dict):
            return _error(msg_id, -32602, "arguments 必须是对象")
        problem = _validate_tool_arguments(spec["inputSchema"], arguments)
        if problem:
            return _result(
                msg_id,
                {
                    "content": [{"type": "text", "text": _clean_str(f"参数校验失败：{problem}")}],
                    "isError": True,
                },
            )
        try:
            text, is_error = spec["handler"](arguments)
            text = _clean_str(text if isinstance(text, str) else _safe_text(text))
            is_error = bool(is_error)
        except Exception as exc:
            # 工具内部异常也要变成可读文本，不能让 server 崩掉
            print(traceback.format_exc(), file=sys.stderr)
            text, is_error = f"{type(exc).__name__}: {_safe_text(exc)}", True
        return _result(
            msg_id,
            {"content": [{"type": "text", "text": text}], "isError": is_error},
        )

    return _error(msg_id, -32601, f"未实现的方法: {_safe_text(method)}")


def serve(
    stdin: Any = None,
    stdout: Any = None,
    *,
    on_message: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """运行 stdio 循环：逐行读 JSON-RPC，逐行写响应；单条坏消息绝不中断整个服务。"""
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout

    def _write_frame(resp: dict[str, Any]) -> None:
        frame = _clean_str(json.dumps(_json_safe(resp), ensure_ascii=False, allow_nan=False))
        out.write(frame + "\n")
        out.flush()

    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line, object_pairs_hook=_unique_json_fields)
        except (ValueError, RecursionError):
            _write_frame(_error(None, -32700, "解析失败：不是合法 JSON"))
            continue

        if not isinstance(msg, dict):
            _write_frame(_error(None, -32600, "请求必须是对象"))
            continue

        try:
            resp = handle_message(msg)
        except Exception:  # noqa: BLE001 - 兜底防御，stdio 主循环绝不能因单帧异常退出
            print(traceback.format_exc(), file=sys.stderr)
            resp = _error(None, -32603, "消息处理内部异常")
        if on_message is not None:
            try:
                on_message(msg)
            except Exception:  # noqa: BLE001 - 观测回调异常不影响协议帧输出
                print(traceback.format_exc(), file=sys.stderr)
        if resp is None:
            continue
        _write_frame(resp)


if __name__ == "__main__":
    serve()
