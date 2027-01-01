"""验收报告版本增量对比与 CI 门禁输出。

回答 AI 反复改板时最关键的问题：这一版相比上一版，哪些问题修好了、哪些是
新引入的、哪些一直存在、哪些从可判定退化成了 UNVERIFIABLE。

输出面向 CI：
- JSON：结构化增量与门禁结论
- Markdown：人读摘要
- SARIF 2.1.0：可被 GitHub Code Scanning 等消费
- JUnit XML：可被任何 CI 测试报告器消费
"""

from __future__ import annotations

import json
import os
import tempfile
import urllib.parse
import xml.sax.saxutils as saxutils
from typing import Any

from . import __version__
from .severity import release_summary, resolve_severity

FAIL_VERDICTS = ("FAIL", "ERROR")
VALID_REPORT_VERDICTS = ("PASS", "FAIL", "UNVERIFIABLE", "ERROR")
POLICIES = ("new-fail", "new-fail-or-unverifiable", "any-fail")


def _clean_utf8(text: str) -> str:
    """把孤立代理字符替换为 '?'，确保文本可按 UTF-8 写盘与编码。"""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _safe_str(value: Any) -> str:
    """安全转字符串（超大整数/异常 __str__ 不抛出）并清理孤立代理字符。"""
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    return _clean_utf8(text)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _bucket_items(buckets: dict[str, Any], key: str) -> list[dict[str, Any]]:
    raw = buckets.get(key) or []
    if not isinstance(raw, list):
        return []
    return [it for it in raw if isinstance(it, dict)]


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """在 JSON 解码阶段拒绝重复键，防止 {"verdict":"FAIL","verdict":"PASS"} 静默覆盖失败结果。"""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {_safe_str(key)!r}")
        result[key] = value
    return result


def validate_report(data: Any, *, source: str = "报告") -> dict[str, Any]:
    """校验报告 JSON 的基础结构，避免畸形 results 条目在门禁/增量路径中崩溃。"""
    source_s = _safe_str(source)
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError(f"{source_s}缺少 results 列表")
    seen: set[str] = set()
    for idx, item in enumerate(data["results"]):
        if not isinstance(item, dict):
            raise ValueError(
                f"{source_s} results[{idx}] 必须是对象，实际为 {type(item).__name__}"
            )
        for field in ("id", "verdict"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{source_s} results[{idx}].{field} 必须是非空字符串")
            if _clean_utf8(value) != value:
                raise ValueError(f"{source_s} results[{idx}].{field} 含孤立代理字符")
        if item["verdict"] not in VALID_REPORT_VERDICTS:
            raise ValueError(
                f"{source_s} results[{idx}].verdict 必须是 {'/'.join(VALID_REPORT_VERDICTS)} 之一，实际为 {_safe_str(item['verdict'])!r}"
            )
        norm_id = item["id"].strip()
        if norm_id in seen:
            raise ValueError(f"{source_s} results 存在重复断言 ID: {_safe_str(item['id'])}")
        seen.add(norm_id)
    return data


def _coerce_path(path: Any, label: str) -> str:
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"{label}路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"{label}路径对象无效: {type(path).__name__}: {_safe_str(exc)}") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label}路径必须是非空字符串，实际为 {type(raw).__name__}")
    return raw


def load_report(path: str) -> dict[str, Any]:
    path_s = _coerce_path(path, "报告")
    try:
        with open(path_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"报告不可读或不是合法 JSON: {_safe_str(path_s)}: {_safe_str(exc)}") from exc
    return validate_report(data, source=f"报告 {_safe_str(path_s)} ")


def _index(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in report.get("results") or []:
        if isinstance(r, dict):
            rid = _safe_str(r.get("id", "") or "").strip()
            if rid:
                out[rid] = r
    return out


def _entry(rid: str, old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    base = _as_dict(new or old)
    kind = _safe_str(base.get("kind") or "")
    return {
        "id": _safe_str(rid),
        "kind": kind,
        "description": _safe_str(base.get("description") or ""),
        "severity": resolve_severity(kind, base.get("severity", "")),
        "old_verdict": _safe_str(old.get("verdict") or "") if isinstance(old, dict) else None,
        "new_verdict": _safe_str(new.get("verdict") or "") if isinstance(new, dict) else None,
    }


def compare_reports(old: dict[str, Any], new: dict[str, Any], *, fail_on: str = "new-fail") -> dict[str, Any]:
    """对比前后两份报告并给出增量分类与门禁结论。"""
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {_safe_str(fail_on)}")
    validate_report(old, source="旧报告")
    validate_report(new, source="新报告")
    old_map, new_map = _index(old), _index(new)

    buckets: dict[str, list[dict[str, Any]]] = {
        "fixed": [],
        "new_fail": [],
        "persisting": [],
        "new_unverifiable": [],
        "unverifiable_resolved": [],
        "unchanged": [],
        "added": [],
        "removed": [],
    }

    ordered_ids = list(new_map.keys()) + [rid for rid in old_map.keys() if rid not in new_map]
    for rid in ordered_ids:
        o, n = old_map.get(rid), new_map.get(rid)
        ov = str(o.get("verdict", "") or "").upper() if o else None
        nv = str(n.get("verdict", "") or "").upper() if n else None
        rec = _entry(rid, o, n)

        if o is None:
            if nv in FAIL_VERDICTS:
                buckets["new_fail"].append(rec)
            elif nv == "UNVERIFIABLE":
                buckets["new_unverifiable"].append(rec)
            elif nv == "PASS":
                buckets["added"].append(rec)
            else:
                buckets["added"].append(rec)
            continue
        if n is None:
            buckets["removed"].append(rec)
            continue
        if ov in FAIL_VERDICTS and nv == "PASS":
            buckets["fixed"].append(rec)
        elif ov in FAIL_VERDICTS and nv in FAIL_VERDICTS:
            # 旧 FAIL 变为 ERROR 属于新出现的求值错误，必须归入阻断桶，
            # 不能因为两侧都是失败判定就当作存量问题放行。
            if ov != "ERROR" and nv == "ERROR":
                buckets["new_fail"].append(rec)
            else:
                buckets["persisting"].append(rec)
        elif ov in FAIL_VERDICTS and nv == "UNVERIFIABLE":
            buckets["new_unverifiable"].append(rec)
        elif ov == "UNVERIFIABLE" and nv == "PASS":
            buckets["unverifiable_resolved"].append(rec)
        elif ov == "UNVERIFIABLE" and nv in FAIL_VERDICTS:
            buckets["new_fail"].append(rec)
        elif ov == "PASS" and nv in FAIL_VERDICTS:
            buckets["new_fail"].append(rec)
        elif ov == "PASS" and nv == "UNVERIFIABLE":
            buckets["new_unverifiable"].append(rec)
        else:
            buckets["unchanged"].append(rec)

    summary = {
        "old_total": len(old_map),
        "new_total": len(new_map),
        **{k: len(v) for k, v in buckets.items()},
    }
    rel_old = release_summary(old.get("results") or [])
    rel_new = release_summary(new.get("results") or [])
    summary["release_old"] = rel_old["decision"]
    summary["release_new"] = rel_new["decision"]

    if not (new.get("results") or []):
        passed = False
        rule = "新报告断言结果为空，拒绝放行"
    elif fail_on == "new-fail":
        passed = len(buckets["new_fail"]) == 0
        rule = "仅新增 FAIL/ERROR 阻断"
    elif fail_on == "new-fail-or-unverifiable":
        passed = len(buckets["new_fail"]) == 0 and len(buckets["new_unverifiable"]) == 0
        rule = "新增 FAIL/ERROR 或新增 UNVERIFIABLE 阻断"
    else:  # any-fail
        passed = not any(
            str(r.get("verdict", "")).upper() in FAIL_VERDICTS for r in (new.get("results") or [])
        )
        rule = "当前报告任何 FAIL/ERROR 均阻断"

    gate = {"policy": fail_on, "passed": passed, "rule": rule}
    return {
        "schema": 1,
        "old": {
            "case": _safe_str(old.get("case", "")),
            "generated_at": _safe_str(old.get("generated_at", "")),
            "release": rel_old,
        },
        "new": {
            "case": _safe_str(new.get("case", "")),
            "generated_at": _safe_str(new.get("generated_at", "")),
            "release": rel_new,
        },
        "summary": summary,
        "gate": gate,
        "buckets": buckets,
    }


def _release_label(report: dict[str, Any]) -> str:
    rel = _as_dict(report).get("release")
    return _safe_str(rel.get("label") or "") if isinstance(rel, dict) else ""


def _md_cell(value: object) -> str:
    text = _safe_str(value)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    return text.replace("|", "\\|")


def render_diff_markdown(diff: dict[str, Any]) -> str:
    if not isinstance(diff, dict) or not isinstance(diff.get("buckets"), dict):
        raise ValueError("增量报告缺少有效的 buckets 对象")
    buckets = diff["buckets"]
    s = _as_dict(diff.get("summary"))
    gate = _as_dict(diff.get("gate"))
    old = _as_dict(diff.get("old"))
    new = _as_dict(diff.get("new"))
    lines = [
        "# AssertBoard 版本增量验收报告",
        "",
        f"- 旧版本：`{_safe_str(old.get('case', ''))}` · {_safe_str(old.get('generated_at', ''))} · {_release_label(old)}",
        f"- 新版本：`{_safe_str(new.get('case', ''))}` · {_safe_str(new.get('generated_at', ''))} · {_release_label(new)}",
        f"- 门禁策略：`{_safe_str(gate.get('policy', ''))}`（{_safe_str(gate.get('rule', ''))}）→ "
        f"**{'通过' if gate.get('passed') is True else '阻断'}**",
        "",
        "## 增量汇总",
        "",
        "| 已修复 | 新引入 FAIL | 仍存在 | 新变为 UNVERIFIABLE | UNV 已可判定 | 未变 | 新增断言 | 移除断言 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| {_safe_str(s.get('fixed', 0))} | {_safe_str(s.get('new_fail', 0))} | {_safe_str(s.get('persisting', 0))} | "
        f"{_safe_str(s.get('new_unverifiable', 0))} | {_safe_str(s.get('unverifiable_resolved', 0))} | "
        f"{_safe_str(s.get('unchanged', 0))} | {_safe_str(s.get('added', 0))} | {_safe_str(s.get('removed', 0))} |",
        "",
    ]

    sections = [
        ("new_fail", "新引入 FAIL/ERROR（需阻断）"),
        ("persisting", "基线已存在、仍未修复"),
        ("new_unverifiable", "新变为 UNVERIFIABLE"),
        ("fixed", "已修复"),
        ("unverifiable_resolved", "UNVERIFIABLE → 可判定"),
        ("added", "新增断言"),
        ("removed", "移除断言（不在新报告中）"),
    ]
    for key, title in sections:
        items = _bucket_items(buckets, key)
        if not items:
            continue
        lines.append(f"## {title}（{len(items)}）")
        lines.append("")
        lines.append("| ID | 类型 | 严重度 | 旧判定 | 新判定 | 描述 |")
        lines.append("|---|---|---|---|---|---|")
        for it in items:
            kind = _md_cell(it.get("kind", "")).replace("`", "\\`")
            lines.append(
                f"| {_md_cell(it.get('id', ''))} | `{kind}` | {_md_cell(it.get('severity', ''))} | "
                f"{_md_cell(it.get('old_verdict') or '—')} | {_md_cell(it.get('new_verdict') or '—')} | "
                f"{_md_cell(it.get('description', ''))} |"
            )
        lines.append("")
    if not any(buckets.get(k) for k, _ in sections):
        lines.append("前后报告未发现判定变化。")
        lines.append("")
    return "\n".join(lines)


def _sarif_level(verdict: str) -> str:
    return "warning" if verdict == "UNVERIFIABLE" else "error"


def _rules_for(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        from .llm.prompt import describe_kind
    except Exception:
        describe_kind = None  # type: ignore[assignment]
    seen: dict[str, dict[str, Any]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        kind = _safe_str(it.get("kind") or "unknown")
        if kind not in seen:
            spec = None
            if describe_kind is not None:
                try:
                    spec = describe_kind(kind)
                except Exception:
                    spec = None
            summary_txt = _safe_str((spec or {}).get("summary") or kind) if isinstance(spec, dict) else kind
            default_sev = _safe_str(
                (spec or {}).get("severity") if isinstance(spec, dict) else ""
            ) or resolve_severity(kind, "")
            seen[kind] = {
                "id": kind,
                "name": kind,
                "shortDescription": {"text": summary_txt},
                "properties": {
                    "tags": ["assertboard", "hardware-acceptance"],
                    "default_severity": default_sev,
                },
            }
    return list(seen.values())


def report_to_sarif(report: dict[str, Any], *, include_unverifiable: bool = True) -> dict[str, Any]:
    """把单份报告转成 SARIF 2.1.0。"""
    validate_report(report, source="报告")
    case = _safe_str(report.get("case") or "report")
    case_uri = f"assertboard://{urllib.parse.quote(case, safe='')}"
    chosen: list[dict[str, Any]] = []
    for r in report.get("results") or []:
        v = str(r.get("verdict", "")).upper()
        if v in FAIL_VERDICTS or (include_unverifiable and v == "UNVERIFIABLE"):
            chosen.append(r)
    rules = _rules_for(chosen)
    results: list[dict[str, Any]] = []
    for r in chosen:
        v = _safe_str(r.get("verdict", "")).upper()
        rid = _safe_str(r.get("id", ""))
        kind = _safe_str(r.get("kind") or "unknown")
        sev = resolve_severity(kind, r.get("severity", ""))
        ev_or_note = _safe_str(r.get("evidence") or r.get("note", ""))
        msg = f"[{rid}] {_safe_str(r.get('description', ''))} — {ev_or_note}".strip()
        results.append({
            "ruleId": kind,
            "level": _sarif_level(v),
            "message": {"text": msg},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": case_uri},
                    "region": {"startLine": 1},
                }
            }],
            "partialFingerprints": {"assertboard/v1": f"{case}::{rid}::{kind}"},
            "properties": {
                "assertion_id": rid,
                "verdict": v,
                "severity": sev,
                "case": case,
            },
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "AssertBoard", "version": __version__, "rules": rules}},
            "results": results,
        }],
    }


def diff_to_sarif(diff: dict[str, Any]) -> dict[str, Any]:
    """增量报告转 SARIF：只报告新引入问题（new_fail + new_unverifiable）。"""
    if not isinstance(diff, dict) or not isinstance(diff.get("buckets"), dict):
        raise ValueError("增量报告缺少有效的 buckets 对象")
    buckets = diff["buckets"]
    case = _safe_str(_as_dict(diff.get("new")).get("case") or "diff")
    case_uri = f"assertboard://{urllib.parse.quote(case, safe='')}"
    chosen = _bucket_items(buckets, "new_fail") + _bucket_items(buckets, "new_unverifiable")
    rules = _rules_for(chosen)
    results: list[dict[str, Any]] = []
    for it in chosen:
        verdict = _safe_str(it.get("new_verdict") or "FAIL")
        rid = _safe_str(it.get("id", ""))
        old_v = _safe_str(it.get("old_verdict") or "新增")
        msg = f"[{rid}] {verdict}（旧：{old_v}）：{_safe_str(it.get('description', ''))}"
        rule_id = _safe_str(it.get("kind") or "unknown")
        results.append({
            "ruleId": rule_id,
            "level": _sarif_level(verdict),
            "message": {"text": msg},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": case_uri},
                    "region": {"startLine": 1},
                }
            }],
            "partialFingerprints": {"assertboard/v1": f"{case}::{rid}::{rule_id}"},
            "properties": {
                "assertion_id": rid,
                "old_verdict": _safe_str(it["old_verdict"]) if it.get("old_verdict") is not None else None,
                "new_verdict": verdict,
                "severity": _safe_str(it["severity"]) if it.get("severity") is not None else None,
            },
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "AssertBoard", "version": __version__, "rules": rules}},
            "results": results,
        }],
    }


def _xml_clean(text: object) -> str:
    """移除 XML 1.0 不允许的字符（控制字符、孤立代理项等），避免 JUnit 报告无法解析。"""
    return "".join(
        ch for ch in _safe_str(text)
        if ch in "\t\n\r" or 0x20 <= ord(ch) <= 0xD7FF or 0xE000 <= ord(ch) <= 0xFFFD or 0x10000 <= ord(ch) <= 0x10FFFF
    )


def _xml_attr(text: object) -> str:
    return saxutils.quoteattr(_xml_clean(text))


def _xml_text(text: object) -> str:
    return saxutils.escape(_xml_clean(text))


def report_to_junit(report: dict[str, Any], *, fail_on: str | None = None) -> str:
    """把单份报告转成 JUnit XML；FAIL→failure，ERROR→error，UNV→skipped。

    传入 ``fail_on`` 时按门禁策略对齐失败数：``new-fail-or-unverifiable`` 下
    UNVERIFIABLE 也记为 failure，且门禁阻断的空报告生成 1 条失败用例，
    避免下游 CI 仅凭 JUnit ``failures=0`` 误判放行。不传 ``fail_on`` 保持原映射。
    """
    validate_report(report, source="报告")
    if fail_on is not None and fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {_safe_str(fail_on)}")
    gate_failed = fail_on is not None and not gate_report(report, fail_on=fail_on)["gate"]["passed"]
    block_unv = fail_on == "new-fail-or-unverifiable"
    case = _safe_str(report.get("case") or "report")
    rows = report.get("results") or []
    failures = errors = skipped = 0
    cases_xml: list[str] = []
    for r in rows:
        rid = _safe_str(r.get("id", "?"))
        kind = _safe_str(r.get("kind", ""))
        desc = _safe_str(r.get("description", ""))
        v = _safe_str(r.get("verdict", "")).upper()
        sev = resolve_severity(kind, r.get("severity", ""))
        body = f"severity={sev}; verdict={v}; evidence={_safe_str(r.get('evidence', ''))}; note={_safe_str(r.get('note', ''))}"
        head = (
            f'<testcase classname={_xml_attr("assertboard." + case)} '
            f'name={_xml_attr(rid + " " + kind)} time="0">'
        )
        if v == "FAIL":
            failures += 1
            cases_xml.append(
                head + f'<failure type="AssertionFailure" message={_xml_attr(desc)}>{_xml_text(body)}</failure></testcase>'
            )
        elif v == "ERROR":
            errors += 1
            cases_xml.append(
                head + f'<error type="AssertionError" message={_xml_attr(_safe_str(r.get("note", "") or desc))}>{_xml_text(body)}</error></testcase>'
            )
        elif v == "UNVERIFIABLE" and block_unv:
            failures += 1
            cases_xml.append(
                head + f'<failure type="UnverifiableGate" message={_xml_attr(_safe_str(r.get("note", "") or "策略要求阻断 UNVERIFIABLE"))}></failure></testcase>'
            )
        elif v == "UNVERIFIABLE":
            skipped += 1
            cases_xml.append(
                head + f'<skipped message={_xml_attr(_safe_str(r.get("note", "") or "需人工确认"))}/></testcase>'
            )
        else:
            cases_xml.append(head + "</testcase>")
    total_tests = len(rows)
    if gate_failed and not rows:
        total_tests = 1
        failures = 1
        cases_xml.append(
            '<testcase classname="assertboard.gate" name="gate-nonempty" time="0">'
            '<failure type="GateBlocked" message="报告断言结果为空，拒绝放行"></failure></testcase>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<testsuites><testsuite name={_xml_attr("assertboard." + case)} tests="{total_tests}" '
        f'failures="{failures}" errors="{errors}" skipped="{skipped}" time="0">'
        + "".join(cases_xml)
        + "</testsuite></testsuites>\n"
    )


def junit_for_diff(diff: dict[str, Any], new_report: dict[str, Any] | None = None) -> str:
    """增量门禁的 JUnit：失败项与 ``diff["gate"]`` 的策略口径保持一致。

    ``new-fail``：仅 new_fail 记 failure；``new-fail-or-unverifiable``：new_fail 与
    new_unverifiable 均记 failure；``any-fail``：新报告中所有 FAIL/ERROR 均记 failure。
    """
    if not isinstance(diff, dict) or not isinstance(diff.get("buckets"), dict):
        raise ValueError("增量报告缺少有效的 buckets 对象")
    buckets = diff["buckets"]
    gate_info = _as_dict(diff.get("gate"))
    policy = _safe_str(gate_info.get("policy") or "new-fail")
    if policy not in POLICIES:
        raise ValueError(f"未知门禁策略: {policy}")
    case = _safe_str(_as_dict(diff.get("new")).get("case") or "diff")
    new_fail_ids = {_safe_str(it.get("id")) for it in _bucket_items(buckets, "new_fail")}
    new_unv_ids = {_safe_str(it.get("id")) for it in _bucket_items(buckets, "new_unverifiable")}
    raw_rows = _as_dict(new_report).get("results") or []
    rows = [r for r in raw_rows if isinstance(r, dict)] if isinstance(raw_rows, list) else []
    if not rows and gate_info.get("passed") is not True:
        # 调用方未附 new_report 但门禁阻断时，从 diff 桶合成阻断项明细，
        # 避免把真实的回归失败误报成「报告为空」的单条 GateBlocked。
        bucket_keys = ("new_fail",)
        if policy == "new-fail-or-unverifiable":
            bucket_keys = ("new_fail", "new_unverifiable")
        elif policy == "any-fail":
            bucket_keys = ("new_fail", "persisting")
        fallback_rows: dict[str, dict[str, Any]] = {}
        for bkey in bucket_keys:
            for it in _bucket_items(buckets, bkey):
                rid = _safe_str(it.get("id", ""))
                if rid and rid not in fallback_rows:
                    raw_nv = it.get("new_verdict") or ("UNVERIFIABLE" if bkey == "new_unverifiable" else "FAIL")
                    fallback_rows[rid] = {
                        "id": rid,
                        "kind": it.get("kind", ""),
                        "description": it.get("description", ""),
                        "verdict": _safe_str(raw_nv).upper(),
                        "severity": it.get("severity", ""),
                        "evidence": "",
                    }
        rows = list(fallback_rows.values())
    failures = skipped = errors = 0
    cases_xml: list[str] = []
    for r in rows:
        rid = _safe_str(r.get("id", "?"))
        kind = _safe_str(r.get("kind", ""))
        desc = _safe_str(r.get("description", ""))
        v = _safe_str(r.get("verdict", "")).upper()
        sev = resolve_severity(kind, r.get("severity", ""))
        head = (
            f'<testcase classname={_xml_attr("assertboard." + case)} '
            f'name={_xml_attr(rid + " " + kind)} time="0">'
        )
        if rid in new_fail_ids:
            failures += 1
            detail = f"new verdict={v}; severity={sev}; evidence={_safe_str(r.get('evidence', ''))}"
            cases_xml.append(
                head + f'<failure type="NewRegression" message={_xml_attr("新引入: " + desc)}>'
                + f"{_xml_text(detail)}</failure></testcase>"
            )
        elif policy == "any-fail" and v in FAIL_VERDICTS:
            failures += 1
            cases_xml.append(
                head + f'<failure type="GateFailure" message={_xml_attr("策略 any-fail 阻断: " + desc)}></failure></testcase>'
            )
        elif v == "UNVERIFIABLE" and policy == "new-fail-or-unverifiable" and rid in new_unv_ids:
            failures += 1
            cases_xml.append(
                head + f'<failure type="NewUnverifiable" message={_xml_attr("新变为 UNVERIFIABLE（策略阻断）: " + desc)}></failure></testcase>'
            )
        elif v in FAIL_VERDICTS:
            skipped += 1
            cases_xml.append(head + '<skipped message="基线已存在，非本次新增"/></testcase>')
        elif v == "UNVERIFIABLE":
            skipped += 1
            tag = "新变为 UNVERIFIABLE" if rid in new_unv_ids else "需人工确认"
            cases_xml.append(head + f'<skipped message={_xml_attr(tag)}/></testcase>')
        else:
            cases_xml.append(head + "</testcase>")
    total_tests = len(rows)
    if gate_info.get("passed") is not True and not rows:
        total_tests = 1
        failures = 1
        cases_xml.append(
            '<testcase classname="assertboard.gate" name="gate-nonempty" time="0">'
            '<failure type="GateBlocked" message="新报告断言结果为空，拒绝放行"></failure></testcase>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<testsuites><testsuite name={_xml_attr("assertboard.diff." + case)} tests="{total_tests}" '
        f'failures="{failures}" errors="{errors}" skipped="{skipped}" time="0">'
        + "".join(cases_xml)
        + "</testsuite></testsuites>\n"
    )


def write_text(path: str, text: str) -> None:
    """原子写出 diff/gate 报告：失败时保留旧报告并清理临时文件。"""
    path_s = _coerce_path(path, "输出")
    if not isinstance(text, str):
        raise ValueError(f"写出内容必须是字符串，实际为 {type(text).__name__}")
    text = _clean_utf8(text)
    parent = os.path.dirname(os.path.abspath(path_s))
    if parent:
        os.makedirs(parent, exist_ok=True)
    directory = parent or "."
    existing_mode = None
    try:
        existing_mode = os.stat(path_s).st_mode & 0o7777
    except (OSError, ValueError):
        pass
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path_s)}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path_s)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def gate_report(report: dict[str, Any], *, fail_on: str = "any-fail") -> dict[str, Any]:
    """单报告门禁（无基线时）：根据现有 verdict 直接判定。"""
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {_safe_str(fail_on)}")
    validate_report(report, source="报告")
    results = report.get("results") or []
    fails = [_safe_str(r.get("id", "")) for r in results if str(r.get("verdict", "")).upper() in FAIL_VERDICTS]
    unvs = [_safe_str(r.get("id", "")) for r in results if str(r.get("verdict", "")).upper() == "UNVERIFIABLE"]
    if not results:
        passed = False
        rule = "报告断言结果为空，拒绝放行"
    elif fail_on == "any-fail":
        passed = len(fails) == 0
        rule = "任何 FAIL/ERROR 均阻断"
    elif fail_on == "new-fail-or-unverifiable":
        passed = len(fails) == 0 and len(unvs) == 0
        rule = "FAIL/ERROR 或 UNVERIFIABLE 均阻断"
    else:  # new-fail 无基线时等价于 any-fail
        passed = len(fails) == 0
        rule = "无基线：按任何 FAIL/ERROR 阻断"
    rel = release_summary(results)
    return {
        "schema": 1,
        "case": _safe_str(report.get("case", "")),
        "generated_at": _safe_str(report.get("generated_at", "")),
        "release": rel,
        "gate": {"policy": fail_on, "passed": passed, "rule": rule},
        "fail_ids": fails,
        "unverifiable_ids": unvs,
    }