"""设计意图 → 断言覆盖率评测。

输入 `intent.md` 与一份断言集（手写或 `assertboard generate` 生成），输出：

- 意图章节覆盖率：`##` 章节标题是否被至少一条断言的 `source` 引用；
- 来源可追溯率：断言 `source` 非空，且含 `intent` 字样或引用了某个意图章节；
- 类型覆盖：断言使用了多少种 kind、是否有未知 kind；
- 缺口清单：未被任何断言引用的意图章节。

口径是**可复核的字符串匹配**，不做语义猜测：章节标题去掉序号后作为整体短语在
`source` 中出现即算引用。因此它衡量的是「每条意图是否被显式落到断言依据」，
而不是「断言语义是否真的等价于意图」——后者由缺陷注入与多模型盲审检验。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

_SECTION_RE = re.compile(r"^##\s+(.+?)\s*$")
_NUMBER_PREFIX_RE = re.compile(r"^(?:\d+|[一二三四五六七八九十]+)[\.、\)]\s*")


def _safe_str(value: Any) -> str:
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def normalize_heading(title: str) -> str:
    """去掉章节序号、Markdown 粗体与空白，保留可匹配的核心标题。"""
    if not isinstance(title, str):
        return ""
    text = title.strip().lstrip("\ufeff").strip("#").strip()
    text = _NUMBER_PREFIX_RE.sub("", text)
    text = text.replace("**", "").replace("`", "").strip()
    return re.sub(r"\s+", "", text)


def base_heading(normalized: str) -> str:
    """去掉标题末尾的括注说明（如「（dfm-prod-min 专项断言）」），便于匹配简短引用。"""
    if not isinstance(normalized, str):
        return ""
    for sep in ("（", "("):
        if sep in normalized:
            return normalized.split(sep, 1)[0].strip()
    return normalized


def _table_item_label(line: str) -> str:
    """从 Markdown 表格行提取第一列作为细项名；不是数据行时返回空串。"""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return ""
    # 保护 Markdown 表格里转义的 \\|，避免把同一单元格拆成两列。
    token = "\x00"
    while token in stripped:
        token += "\x00"
    body = stripped.strip("|").replace("\\|", token)
    cells = [c.strip().replace(token, "|") for c in body.split("|")]
    if not cells:
        return ""
    label = cells[0].replace("**", "").replace("`", "").strip()
    if not label or label in ("项", "指标", "项目", "序号") or set(label) <= {"-", ":", " "}:
        return ""
    return label


def parse_intent_sections(intent_text: str) -> list[dict[str, Any]]:
    if not isinstance(intent_text, str):
        raise ValueError(f"设计意图内容必须是字符串，实际为 {type(intent_text).__name__}")
    if intent_text.startswith("\ufeff"):
        intent_text = intent_text[1:]
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    fence_char = ""
    fence_len = 0
    for lineno, line in enumerate(intent_text.splitlines(), 1):
        stripped = line.strip()
        if fence_char:
            if (
                stripped
                and stripped[0] == fence_char
                and set(stripped) == {fence_char}
                and len(stripped) >= fence_len
            ):
                fence_char = ""
                fence_len = 0
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[0]
            run = len(stripped) - len(stripped.lstrip(marker))
            if run >= 3:
                fence_char = marker
                fence_len = run
                continue
        m = _SECTION_RE.match(line)
        if m:
            raw_title = m.group(1).strip()
            norm = normalize_heading(raw_title)
            current = {
                "title": raw_title,
                "normalized": norm,
                "base": base_heading(norm),
                "line": lineno,
                "body_lines": [],
                "subitems": [],
            }
            sections.append(current)
        elif current is not None:
            current["body_lines"].append(line)
            label = _table_item_label(line)
            if label and len(normalize_heading(label)) >= 2:
                current["subitems"].append({
                    "label": label,
                    "normalized": normalize_heading(label),
                    "line": lineno,
                })
    for s in sections:
        s["body"] = "\n".join(s.pop("body_lines")).strip()
    return sections


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝 JSON 重复键，防止同对象内后者静默覆盖前者。"""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 存在重复字段: {_safe_str(key)!r}")
        result[key] = value
    return result


def _require_path_str(path: object, label: str) -> str:
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"{label}路径必须是非空字符串或路径对象，实际为 {type(path).__name__}")
    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"{label}路径无效（{type(path).__name__}）") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label}路径必须是非空文本路径")
    return raw


def load_assertions(path: str) -> list[dict[str, Any]]:
    """加载并校验断言集；空集、重复/空 ID、非对象条目直接报错。"""
    path = _require_path_str(path, "断言集")
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"断言集不可读或不是合法 JSON: {path}: {exc}") from exc
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        if "assertions" not in data:
            raise ValueError(f"断言集缺少 assertions 列表: {path}")
        items = data["assertions"]
        if not isinstance(items, list):
            raise ValueError(f"断言集 assertions 必须是列表: {path}")
    else:
        raise ValueError(f"断言集顶层必须是 JSON 对象或列表: {path}")
    if not items:
        raise ValueError(f"断言集为空，至少需要 1 条断言: {path}")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"断言集 assertions[{idx}] 必须是对象: {type(item).__name__}")
        aid = item.get("id")
        if not isinstance(aid, str) or not aid.strip():
            raise ValueError(f"断言集 assertions[{idx}].id 不能为空")
        norm_id = aid.strip()
        if norm_id in seen:
            raise ValueError(f"断言集存在重复断言 ID: {aid}")
        seen.add(norm_id)
        out.append(item)
    return out


def evaluate_intent_coverage(case_dir: str, assertions_path: str | None = None) -> dict[str, Any]:
    case_dir = _require_path_str(case_dir, "案例目录")
    if assertions_path is not None:
        assertions_path = _require_path_str(assertions_path, "断言集")
    intent_path = os.path.join(case_dir, "intent.md")
    if not os.path.isfile(intent_path):
        raise FileNotFoundError(f"案例缺少 intent.md: {intent_path}")
    if assertions_path is None:
        assertions_path = os.path.join(case_dir, "assertions.json")
    if not os.path.isfile(assertions_path):
        raise FileNotFoundError(f"断言集不存在: {assertions_path}")

    try:
        with open(intent_path, encoding="utf-8-sig") as f:
            intent_text = f.read()
    except (OSError, ValueError) as exc:
        raise ValueError(f"设计意图文件不可读: {intent_path}: {_safe_str(exc)}") from exc
    sections = parse_intent_sections(intent_text)
    assertions = load_assertions(assertions_path)

    from .evaluators import available_kinds

    try:
        from .llm.prompt import recommend_kinds_for_intent
    except Exception:  # pragma: no cover - 推荐模块不可用时降级为不推荐
        recommend_kinds_for_intent = None  # type: ignore[assignment]

    known = set(available_kinds())
    # 用位置下标而非标题文本作键：重复标题/重复细项名不能把命中互相串用。
    section_hits: dict[int, list[str]] = {si: [] for si in range(len(sections))}
    subitem_hits: dict[tuple[int, int], list[str]] = {
        (si, sub_i): []
        for si, s in enumerate(sections)
        for sub_i, _sub in enumerate(s["subitems"])
    }
    traceable = 0
    unknown_kinds: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    for a in assertions:
        aid = _safe_str(a.get("id", "")).strip()
        kind = _safe_str(a.get("kind", ""))
        source = _safe_str(a.get("source")) if isinstance(a.get("source"), str) else ""
        source_norm = re.sub(r"\s+", "", source)
        kind_counts[kind] = kind_counts.get(kind, 0) + 1
        if kind not in known:
            unknown_kinds[kind] = unknown_kinds.get(kind, 0) + 1
        matched = False
        for si, s in enumerate(sections):
            title = s["normalized"]
            base = s["base"]
            if (title and title in source_norm) or (base and base in source_norm):
                section_hits[si].append(aid)
                matched = True
            for sub_i, sub in enumerate(s["subitems"]):
                label = sub["normalized"]
                if label and label in source_norm:
                    subitem_hits[(si, sub_i)].append(aid)
                    section_hits[si].append(aid)
                    matched = True
        if source.strip() and (matched or "intent" in source.lower()):
            traceable += 1

    section_rows = []
    covered = 0
    sub_total = 0
    sub_covered = 0
    uncovered_subitems: list[dict[str, Any]] = []
    for si, s in enumerate(sections):
        title = s["normalized"]
        hits = sorted(set(section_hits[si]))
        if hits:
            covered += 1
        sub_rows = []
        section_uncovered: list[str] = []
        for sub_i, sub in enumerate(s["subitems"]):
            sub_ids = sorted(set(subitem_hits[(si, sub_i)]))
            sub_total += 1
            if sub_ids:
                sub_covered += 1
            else:
                section_uncovered.append(sub["label"])
                uncovered_subitems.append({
                    "section": s["title"],
                    "label": sub["label"],
                    "line": sub["line"],
                })
            sub_rows.append({
                "label": sub["label"],
                "line": sub["line"],
                "covered": bool(sub_ids),
                "assertion_ids": sub_ids,
            })
        suggested: list[str] = []
        if recommend_kinds_for_intent is not None and not hits:
            try:
                raw_suggested = recommend_kinds_for_intent(f"{s['title']}\n{s['body']}")[:8]
            except Exception:
                # 推荐失败只影响「可参考 kind」提示，不影响覆盖率事实统计
                raw_suggested = []
            if isinstance(raw_suggested, (list, tuple)):
                suggested = [_safe_str(k) for k in raw_suggested if isinstance(k, str)]
        section_rows.append({
            "title": s["title"],
            "normalized": title,
            "line": s["line"],
            "covered": bool(hits),
            "assertion_ids": hits,
            "uncovered_subitems": section_uncovered,
            "suggested_kinds": suggested,
            "subitems": sub_rows,
        })
    uncovered = [r for r in section_rows if not r["covered"]]
    total = len(section_rows)
    return {
        "case": os.path.basename(os.path.normpath(case_dir)),
        "intent_file": "intent.md",
        "assertions_file": os.path.basename(os.path.abspath(assertions_path)),
        "summary": {
            "assertion_count": len(assertions),
            "intent_sections": total,
            "covered_sections": covered,
            "section_coverage_rate": round(covered / total, 4) if total else 0.0,
            "uncovered_sections": [r["title"] for r in uncovered],
            "table_subitems": sub_total,
            "covered_subitems": sub_covered,
            "subitem_coverage_rate": round(sub_covered / sub_total, 4) if sub_total else 0.0,
            "uncovered_subitems": uncovered_subitems,
            "traceable_assertions": traceable,
            "source_trace_rate": round(traceable / len(assertions), 4) if assertions else 0.0,
            "distinct_kinds": len([k for k in kind_counts if k]),
            "unknown_kinds": unknown_kinds,
        },
        "kinds": dict(sorted(kind_counts.items())),
        "sections": section_rows,
    }


def _md_cell(value: Any) -> str:
    return _safe_str(value).replace("|", "\\|").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


def render_intent_coverage_markdown(report: dict[str, Any]) -> str:
    if (
        not isinstance(report, dict)
        or not isinstance(report.get("summary"), dict)
        or not isinstance(report.get("sections"), list)
    ):
        raise ValueError("覆盖率报告结构无效（缺少 summary/sections）")
    s = report["summary"]
    lines = [
        f"# 意图→断言覆盖率评测：{_md_cell(report['case'])}",
        "",
        f"- 断言集：`{_md_cell(report['assertions_file'])}`",
        f"- 意图文件：`{_md_cell(report['intent_file'])}`",
        f"- 断言数：{s['assertion_count']}；使用 kind：{s['distinct_kinds']} 种；未知 kind：{s['unknown_kinds'] or '无'}",
        f"- **意图章节覆盖率：{s['covered_sections']}/{s['intent_sections']}（{s['section_coverage_rate'] * 100:.1f}%）**",
        (
            f"- 表格细项命中率（细项名被 source 直接引用）：{s['covered_subitems']}/{s['table_subitems']}"
            f"（{s['subitem_coverage_rate'] * 100:.1f}%）" if s.get("table_subitems") else "- 表格细项：无"
        ),
        f"- 来源可追溯率（source 非空且引用 intent 或章节/细项名）：{s['traceable_assertions']}/{s['assertion_count']}（{s['source_trace_rate'] * 100:.1f}%）",
        "",
        "## 章节明细",
        "",
        "| 意图章节 | 是否覆盖 | 引用它的断言 |",
        "|---|---|---|",
    ]
    for sec in report["sections"]:
        lines.append(
            f"| {_md_cell(sec['title'])} | {'是' if sec['covered'] else '**否**'} | "
            f"{_md_cell(', '.join(sec['assertion_ids'])) or '—'} |"
        )
    if s["uncovered_sections"]:
        lines += ["", "## 未覆盖章节（生成器/作者需补断言或说明为何不适用）", ""]
        for sec in report["sections"]:
            if sec["covered"]:
                continue
            suggested = sec.get("suggested_kinds") or []
            hint = f" — 可参考 kind：{', '.join('`' + k + '`' for k in suggested)}" if suggested else ""
            lines.append(f"- {_md_cell(sec['title'])}{hint}")
    unc_sub = s.get("uncovered_subitems") or []
    if unc_sub:
        lines += [
            "",
            f"## 未覆盖表格细项（{len(unc_sub)} 项：source 未直接引用细项名）",
            "",
            "| 意图章节 | 未覆盖细项 | 行号 |",
            "|---|---|---:|",
        ]
        for item in unc_sub:
            lines.append(f"| {_md_cell(item['section'])} | {_md_cell(item['label'])} | {item['line']} |")
    lines.append("")
    return "\n".join(lines)