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


def validate_report(data: Any, *, source: str = "报告") -> dict[str, Any]:
    """校验报告 JSON 的基础结构，避免畸形 results 条目在门禁/增量路径中崩溃。"""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError(f"{source}缺少 results 列表")
    seen: set[str] = set()
    for idx, item in enumerate(data["results"]):
        if not isinstance(item, dict):
            raise ValueError(
                f"{source} results[{idx}] 必须是对象，实际为 {type(item).__name__}"
            )
        for field in ("id", "verdict"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{source} results[{idx}].{field} 必须是非空字符串")
        if item["verdict"] not in VALID_REPORT_VERDICTS:
            raise ValueError(
                f"{source} results[{idx}].verdict 必须是 {'/'.join(VALID_REPORT_VERDICTS)} 之一，实际为 {item['verdict']!r}"
            )
        if item["id"] in seen:
            raise ValueError(f"{source} results 存在重复断言 ID: {item['id']}")
        seen.add(item["id"])
    return data


def load_report(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"报告不可读或不是合法 JSON: {path}: {exc}") from exc
    return validate_report(data, source=f"报告 {path} ")


def _index(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in report.get("results") or []:
        if isinstance(r, dict):
            rid = str(r.get("id", "") or "")
            if rid:
                out[rid] = r
    return out


def _entry(rid: str, old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    base = new or old or {}
    kind = str(base.get("kind", "") or "")
    return {
        "id": rid,
        "kind": kind,
        "description": str(base.get("description", "") or ""),
        "severity": resolve_severity(kind, base.get("severity", "")),
        "old_verdict": str(old.get("verdict", "") or "") if old else None,
        "new_verdict": str(new.get("verdict", "") or "") if new else None,
    }


def compare_reports(old: dict[str, Any], new: dict[str, Any], *, fail_on: str = "new-fail") -> dict[str, Any]:
    """对比前后两份报告并给出增量分类与门禁结论。"""
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {fail_on}")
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
            "case": old.get("case", ""),
            "generated_at": old.get("generated_at", ""),
            "release": rel_old,
        },
        "new": {
            "case": new.get("case", ""),
            "generated_at": new.get("generated_at", ""),
            "release": rel_new,
        },
        "summary": summary,
        "gate": gate,
        "buckets": buckets,
    }


def _release_label(report: dict[str, Any]) -> str:
    rel = report.get("release")
    return str(rel.get("label", "") or "") if isinstance(rel, dict) else ""


def _md_cell(value: object) -> str:
    text = str(value if value is not None else "")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    return text.replace("|", "\\|")


def render_diff_markdown(diff: dict[str, Any]) -> str:
    s = diff["summary"]
    old, new = diff["old"], diff["new"]
    lines = [
        "# AssertBoard 版本增量验收报告",
        "",
        f"- 旧版本：`{old.get('case', '')}` · {old.get('generated_at', '')} · {_release_label(old)}",
        f"- 新版本：`{new.get('case', '')}` · {new.get('generated_at', '')} · {_release_label(new)}",
        f"- 门禁策略：`{diff['gate']['policy']}`（{diff['gate']['rule']}）→ "
        f"**{'通过' if diff['gate']['passed'] else '阻断'}**",
        "",
        "## 增量汇总",
        "",
        "| 已修复 | 新引入 FAIL | 仍存在 | 新变为 UNVERIFIABLE | UNV 已可判定 | 未变 | 新增断言 | 移除断言 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| {s['fixed']} | {s['new_fail']} | {s['persisting']} | {s['new_unverifiable']} | "
        f"{s['unverifiable_resolved']} | {s['unchanged']} | {s['added']} | {s['removed']} |",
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
        items = diff["buckets"].get(key) or []
        if not items:
            continue
        lines.append(f"## {title}（{len(items)}）")
        lines.append("")
        lines.append("| ID | 类型 | 严重度 | 旧判定 | 新判定 | 描述 |")
        lines.append("|---|---|---|---|---|---|")
        for it in items:
            kind = _md_cell(it["kind"]).replace("`", "\\`")
            lines.append(
                f"| {_md_cell(it['id'])} | `{kind}` | {_md_cell(it['severity'])} | "
                f"{_md_cell(it['old_verdict'] or '—')} | {_md_cell(it['new_verdict'] or '—')} | "
                f"{_md_cell(it['description'])} |"
            )
        lines.append("")
    if not any(diff["buckets"].get(k) for k, _ in sections):
        lines.append("前后报告未发现判定变化。")
        lines.append("")
    return "\n".join(lines)


def _sarif_level(verdict: str) -> str:
    return "warning" if verdict == "UNVERIFIABLE" else "error"


def _rules_for(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for it in items:
        kind = str(it.get("kind") or "unknown")
        if kind not in seen:
            seen[kind] = {
                "id": kind,
                "name": kind,
                "shortDescription": {"text": kind},
                "properties": {"tags": ["assertboard", "hardware-acceptance"]},
            }
    return list(seen.values())


def report_to_sarif(report: dict[str, Any], *, include_unverifiable: bool = True) -> dict[str, Any]:
    """把单份报告转成 SARIF 2.1.0。"""
    validate_report(report, source="报告")
    case = str(report.get("case", "") or "report")
    case_uri = f"assertboard://{urllib.parse.quote(case, safe='')}"
    chosen: list[dict[str, Any]] = []
    for r in report.get("results") or []:
        v = str(r.get("verdict", "")).upper()
        if v in FAIL_VERDICTS or (include_unverifiable and v == "UNVERIFIABLE"):
            chosen.append(r)
    rules = _rules_for(chosen)
    results: list[dict[str, Any]] = []
    for r in chosen:
        v = str(r.get("verdict", "")).upper()
        rid = str(r.get("id", ""))
        kind = str(r.get("kind") or "unknown")
        sev = resolve_severity(kind, r.get("severity", ""))
        msg = f"[{rid}] {r.get('description', '')} — {r.get('evidence', '') or r.get('note', '')}".strip()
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
    case = str(diff.get("new", {}).get("case", "") or "diff")
    case_uri = f"assertboard://{urllib.parse.quote(case, safe='')}"
    chosen = list(diff["buckets"].get("new_fail") or []) + list(diff["buckets"].get("new_unverifiable") or [])
    rules = _rules_for(chosen)
    results: list[dict[str, Any]] = []
    for it in chosen:
        verdict = str(it.get("new_verdict") or "FAIL")
        msg = (
            f"[{it['id']}] {verdict}（旧：{it.get('old_verdict') or '新增'}）：{it.get('description', '')}"
        )
        results.append({
            "ruleId": it.get("kind") or "unknown",
            "level": _sarif_level(verdict),
            "message": {"text": msg},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": case_uri},
                    "region": {"startLine": 1},
                }
            }],
            "properties": {
                "assertion_id": it["id"],
                "old_verdict": it.get("old_verdict"),
                "new_verdict": verdict,
                "severity": it.get("severity"),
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
        ch for ch in str(text)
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
        raise ValueError(f"未知门禁策略: {fail_on}")
    gate_failed = fail_on is not None and not gate_report(report, fail_on=fail_on)["gate"]["passed"]
    block_unv = fail_on == "new-fail-or-unverifiable"
    case = str(report.get("case", "") or "report")
    rows = report.get("results") or []
    failures = errors = skipped = 0
    cases_xml: list[str] = []
    for r in rows:
        rid = str(r.get("id", "?"))
        kind = str(r.get("kind", ""))
        desc = str(r.get("description", ""))
        v = str(r.get("verdict", "")).upper()
        sev = resolve_severity(kind, r.get("severity", ""))
        body = f"severity={sev}; verdict={v}; evidence={r.get('evidence', '')}; note={r.get('note', '')}"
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
                head + f'<error type="AssertionError" message={_xml_attr(str(r.get("note", "") or desc))}>{_xml_text(body)}</error></testcase>'
            )
        elif v == "UNVERIFIABLE" and block_unv:
            failures += 1
            cases_xml.append(
                head + f'<failure type="UnverifiableGate" message={_xml_attr(str(r.get("note", "") or "策略要求阻断 UNVERIFIABLE"))}></failure></testcase>'
            )
        elif v == "UNVERIFIABLE":
            skipped += 1
            cases_xml.append(
                head + f'<skipped message={_xml_attr(str(r.get("note", "") or "需人工确认"))}/></testcase>'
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
    gate_info = diff.get("gate") or {}
    policy = str(gate_info.get("policy") or "new-fail")
    if policy not in POLICIES:
        raise ValueError(f"未知门禁策略: {policy}")
    case = str(diff.get("new", {}).get("case", "") or "diff")
    new_fail_ids = {it["id"] for it in diff["buckets"].get("new_fail") or []}
    new_unv_ids = {it["id"] for it in diff["buckets"].get("new_unverifiable") or []}
    rows = (new_report or {}).get("results") or []
    failures = skipped = errors = 0
    cases_xml: list[str] = []
    for r in rows:
        rid = str(r.get("id", "?"))
        kind = str(r.get("kind", ""))
        desc = str(r.get("description", ""))
        v = str(r.get("verdict", "")).upper()
        sev = resolve_severity(kind, r.get("severity", ""))
        head = (
            f'<testcase classname={_xml_attr("assertboard." + case)} '
            f'name={_xml_attr(rid + " " + kind)} time="0">'
        )
        if rid in new_fail_ids:
            failures += 1
            detail = f"new verdict={v}; severity={sev}; evidence={r.get('evidence', '')}"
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
    if gate_info.get("passed") is False and not rows:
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
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    directory = parent or "."
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def gate_report(report: dict[str, Any], *, fail_on: str = "any-fail") -> dict[str, Any]:
    """单报告门禁（无基线时）：根据现有 verdict 直接判定。"""
    if fail_on not in POLICIES:
        raise ValueError(f"未知门禁策略: {fail_on}")
    validate_report(report, source="报告")
    results = report.get("results") or []
    fails = [str(r.get("id", "")) for r in results if str(r.get("verdict", "")).upper() in FAIL_VERDICTS]
    unvs = [str(r.get("id", "")) for r in results if str(r.get("verdict", "")).upper() == "UNVERIFIABLE"]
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
        "case": report.get("case", ""),
        "generated_at": report.get("generated_at", ""),
        "release": rel,
        "gate": {"policy": fail_on, "passed": passed, "rule": rule},
        "fail_ids": fails,
        "unverifiable_ids": unvs,
    }