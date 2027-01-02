"""验收引擎：加载断言集、逐条求值、产出报告。"""

from __future__ import annotations

import datetime
import json
import os
from typing import TYPE_CHECKING

from .assertion import Assertion, Report, Result, Verdict, Violation
from .evaluators import Context, evaluate
from .reasons import annotation_for, decidability_summary
from .severity import release_summary, resolve_severity

if TYPE_CHECKING:
    from .evidence.runtime import RuntimeEvidence


def _safe_str(value: object) -> str:
    """转为可按 UTF-8 编码的安全字符串（防超大整数 str 溢出与孤立代理字符）。"""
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


def _safe_repr(value: object) -> str:
    """安全 repr（如 10**5000 超出整数转字符串位数上限时退化为类型占位）。"""
    try:
        text = repr(value)
    except Exception:
        return _safe_str(value)
    return _safe_str(text)


def _meta_path_text(value: object) -> str:
    """工程路径元信息只接受字符串；非字符串畸形值或含空字节的值降级为空串。"""
    if not isinstance(value, str):
        return ""
    text = _safe_str(value).strip()
    if "\x00" in text:
        return ""
    return text


def _try_str(value: object) -> str:
    """尽力转 str；超大整数等转换失败时返回空串（用于列表型元信息降级）。"""
    try:
        text = str(value) if value is not None else ""
    except Exception:
        return ""
    return _safe_str(text).strip()


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict:
    """拒绝 JSON 重复键，防止同对象内后者静默覆盖前者。"""
    result = {}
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
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}路径无效（{type(path).__name__}）") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label}路径必须是非空文本路径")
    if "\x00" in raw:
        raise ValueError(f"{label}路径不能包含空字节")
    return raw


def load_assertions(path: str) -> tuple[dict, list[Assertion]]:
    """加载断言集文件。返回 (case 元信息, 断言列表)。

    空断言集、非对象顶层、缺失/重复/空 ID 均直接报错，避免空报告或歧义 ID
    流入门禁/增量对比。
    """
    path = _require_path_str(path, "断言集")
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(f"断言集不可读或不是合法 JSON: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"断言集顶层必须是 JSON 对象: {path}")
    if data.get("project") is not None and not isinstance(data.get("project"), dict):
        raise ValueError(f"断言集 project 必须是 JSON 对象: {path}")
    raw_assertions = data.get("assertions")
    if not isinstance(raw_assertions, list):
        raise ValueError(f"断言集缺少 assertions 列表: {path}")
    if not raw_assertions:
        raise ValueError(f"断言集为空，至少需要 1 条断言: {path}")

    meta = {k: v for k, v in data.items() if k != "assertions"}
    assertions: list[Assertion] = []
    seen: set[str] = set()
    for idx, raw in enumerate(raw_assertions):
        if not isinstance(raw, dict):
            raise ValueError(f"断言集 assertions[{idx}] 必须是对象: {type(raw).__name__}")
        if not isinstance(raw.get("id"), str):
            raise ValueError(f"断言集 assertions[{idx}].id 必须是字符串")
        if raw.get("params") is not None and not isinstance(raw.get("params"), dict):
            raise ValueError(f"断言集 assertions[{idx}].params 必须是对象")
        try:
            item = Assertion.from_dict(raw)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
            raise ValueError(f"断言集 assertions[{idx}] 字段非法: {_safe_str(exc)}") from exc
        norm_id = item.id.strip()
        if not norm_id:
            raise ValueError(f"断言集 assertions[{idx}].id 不能为空")
        if norm_id in seen:
            raise ValueError(f"断言集存在重复断言 ID: {item.id}")
        seen.add(norm_id)
        assertions.append(item)
    return meta, assertions


def _resolve(base: str, rel: str) -> str:
    """把断言集里的工程路径解析为实际路径。

    断言集里写的是相对仓库根的路径（如 cases/breath-led/export/x.net），
    而断言文件可能位于任意深度（cases/<name>/、docs/model-runs/ 等）。
    解析策略：
    1. 若相对 base 直接存在，用它
    2. 否则取路径中案例目录名之后的部分，拼到 base 下
    3. 否则从 base 逐级向上找仓库根，拼接 rel
    4. 都失败则原样返回（由调用方报错）
    """
    if not rel or "\x00" in base or "\x00" in rel:
        return ""

    rel_norm = rel.replace("\\", "/")
    direct = os.path.join(base, rel_norm)
    if os.path.exists(direct):
        return direct

    parts = rel_norm.split("/")
    base_name = os.path.basename(base.rstrip("/\\"))
    indices = [i for i, part in enumerate(parts) if part == base_name] if base_name else []
    if indices:
        # 使用最内层（最后一个）案例目录名锚点，父目录同名时不能截断到错误层级。
        idx = indices[-1]
        tail = parts[idx + 1 :]
        if tail:
            candidate = os.path.join(base, *tail)
            if os.path.exists(candidate):
                return candidate

    # 断言文件不在案例目录下时（如 docs/model-runs/），向上回溯找仓库根。
    # 上限 8 层，避免异常路径导致无限回溯。
    cur = os.path.abspath(base)
    for _ in range(8):
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
        candidate = os.path.join(cur, *parts)
        if os.path.exists(candidate):
            return candidate

    return direct


def build_context(
    case_dir: str, assertion_file: str | None = None, *, runtime_evidence: RuntimeEvidence | None = None
) -> tuple[dict, list[Assertion], Context]:
    """加载断言集并构造取证上下文。

    拆出来是为了让「只读提案」类模块（repair）能复用同一套路径解析与取证，
    避免各自实现一份而导致口径漂移。run_case 也走这里，行为不变。
    """
    case_dir = _require_path_str(case_dir, "案例目录")
    if assertion_file is not None:
        assertion_file = _require_path_str(assertion_file, "断言集")
    if assertion_file is None:
        assertion_file = os.path.join(case_dir, "assertions.json")

    meta, assertions = load_assertions(assertion_file)

    project = meta.get("project") or {}
    base = os.path.dirname(os.path.abspath(assertion_file))
    case_root = os.path.abspath(case_dir)
    project_dir = case_root
    project_dir_raw = _meta_path_text(project.get("project_dir"))
    if project_dir_raw:
        project_dir = _resolve(base, project_dir_raw)
        if not os.path.isdir(project_dir):
            project_dir = _resolve(case_root, project_dir_raw)

    # 「仅运行时证据」的案例：工程不随仓库分发（外部工程），仓库里没有网表与导出目录。
    # 这时不得抛 FileNotFoundError —— 该案例的断言全部依赖运行时取证，
    # 由求值器在证据缺失时如实降级为 UNVERIFIABLE。
    runtime_only = project.get("runtime_only") is True

    netlist_path = _resolve(base, _meta_path_text(project.get("netlist")))
    export_dir = _resolve(base, _meta_path_text(project.get("export_dir")))
    pcb_raw = _meta_path_text(project.get("pcb"))
    sch_raw = _meta_path_text(project.get("sch_dir"))
    pcb_path = _resolve(base, pcb_raw) if pcb_raw else ""
    sch_dir = _resolve(base, sch_raw) if sch_raw else ""

    if runtime_only:
        if not netlist_path or not os.path.isfile(netlist_path):
            netlist_path = ""
        if not export_dir or not os.path.isdir(export_dir):
            export_dir = ""
    else:
        if not netlist_path or not os.path.isfile(netlist_path):
            raise FileNotFoundError(
                f"网表文件不存在: {netlist_path!r}（断言集 project.netlist={_safe_repr(project.get('netlist'))}）"
            )
        if not export_dir or not os.path.isdir(export_dir):
            raise FileNotFoundError(
                f"导出目录不存在: {export_dir!r}（断言集 project.export_dir={_safe_repr(project.get('export_dir'))}）"
            )

    ctx = Context(
        case_dir=case_root,
        netlist_path=netlist_path,
        export_dir=export_dir,
        pcb_path=pcb_path,
        sch_dir=sch_dir,
        # 运行时取证要打开工程副本，必须知道 .eprj3 所在目录。
        # 归档的模型断言集可以放在案例之外，工程与其运行时证据仍由 case_dir 指定。
        project_dir=project_dir,
        runtime_evidence=runtime_evidence,
    )
    # 外部工程：本地通常没有工程文件，归档证据仍可用但要写明来源。
    ctx.runtime_external = project.get("external_project") is True
    upstream_raw = project.get("upstream")
    # 畸形元信息只降级为空值，不能在取证上下文构造阶段崩溃。
    ctx.runtime_upstream = dict(upstream_raw) if isinstance(upstream_raw, dict) else {}
    prefixes_raw = project.get("production_detail_prefixes")
    ctx.runtime_detail_prefixes = (
        [s for p in prefixes_raw for s in [_try_str(p)] if s]
        if isinstance(prefixes_raw, list)
        else []
    )
    return meta, assertions, ctx


def run_case(
    case_dir: str, assertion_file: str | None = None, *, runtime_evidence: RuntimeEvidence | None = None
) -> Report:
    """对一个案例执行完整验收。

    case_dir: 案例根目录（含 assertions.json 与 export/）
    """
    meta, assertions, ctx = build_context(case_dir, assertion_file, runtime_evidence=runtime_evidence)
    base = ctx.case_dir

    case_label_raw = meta.get("case")
    case_label = case_label_raw if isinstance(case_label_raw, str) and case_label_raw.strip() else os.path.basename(base)
    report = Report(
        case=_safe_str(case_label),
        generated_at=datetime.datetime.now().isoformat(timespec="seconds"),
    )

    for a in assertions:
        try:
            result = evaluate(a, ctx)
            if not isinstance(result, Result):
                raise TypeError(f"求值器返回值类型非法: {type(result).__name__}")
            raw_verdict = result.verdict
            if isinstance(raw_verdict, Verdict):
                result.verdict = raw_verdict
            elif isinstance(raw_verdict, str) and raw_verdict in ("PASS", "FAIL", "UNVERIFIABLE", "ERROR"):
                result.verdict = Verdict(raw_verdict)
            else:
                _bad_v = getattr(raw_verdict, "value", raw_verdict)
                result.verdict = Verdict.ERROR
                _prev_note = result.note if isinstance(result.note, str) and result.note else ""
                _extra_note = f"求值器返回非法判定值，已按 ERROR 处理: {_safe_repr(_bad_v)}"
                result.note = f"{_prev_note}；{_extra_note}" if _prev_note else _extra_note
            if not isinstance(result.assertion_id, str) or not result.assertion_id.strip():
                result.assertion_id = _safe_str(a.id)
        except Exception as exc:
            result = Result(
                a.id,
                a.kind,
                a.description,
                Verdict.ERROR,
                note=f"求值异常: {type(exc).__name__}: {_safe_str(exc)}",
            )
        result.severity = resolve_severity(a.kind, a.severity)
        if result.verdict == Verdict.UNVERIFIABLE:
            try:
                code, hint = annotation_for(result.kind, result.note, result.evidence)
                result.reason_code = code
                result.remediation = hint
            except Exception:
                # 原因码标注失败不得把 UNVERIFIABLE 结果改成崩溃或 PASS
                pass
        report.add(result)

    ev = ctx._runtime if ctx._runtime_loaded else None
    if ev is not None:
        try:
            report.runtime_provenance = ev.provenance()
        except Exception:
            report.runtime_provenance = None
    return report


def _md_text(value: object) -> str:
    """单行化 Markdown 行内文本，避免模型/证据中的换行破坏标题与列表结构。"""
    return (
        _safe_str(value)
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _md_cell(value: object) -> str:
    """转义 Markdown 表格单元格中的竖线与换行。"""
    return _md_text(value).replace("|", "\\|")


def render_markdown(report: Report) -> str:
    """渲染人可读的 Markdown 报告。"""
    s = report.summary
    lines: list[str] = []
    lines.append(f"# 验收报告：{_md_text(report.case)}")
    lines.append("")
    lines.append(f"生成时间：{_md_text(report.generated_at)}")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 项 | 数量 |")
    lines.append("|---|---|")
    lines.append(f"| 断言总数 | {s['total']} |")
    lines.append(f"| 通过 PASS | {s['pass']} |")
    lines.append(f"| 违反 FAIL | {s['fail']} |")
    lines.append(f"| 需人工确认 UNVERIFIABLE | {s['unverifiable']} |")
    if s["error"]:
        lines.append(f"| 求值错误 ERROR | {s['error']} |")
    lines.append("")

    raw_rows = getattr(report, "results", None)
    rows = list(raw_rows) if isinstance(raw_rows, (list, tuple)) else []
    rrows = [r for r in rows if isinstance(r, Result)]
    rel = release_summary(rows)
    dec = decidability_summary(rows)
    lines.append("## 投板结论")
    lines.append("")
    lines.append(f"**{rel['label']}（{rel['decision']}）** — {rel['reason']}")
    lines.append("")
    if rel["blocking_ids"]:
        lines.append(f"- 阻断项：{', '.join(_md_text(x) for x in rel['blocking_ids'])}")
    if rel["conditional_ids"]:
        lines.append(f"- 待确认/改进项：{', '.join(_md_text(x) for x in rel['conditional_ids'])}")
    lines.append(
        f"- 可判定率：{dec['decidable']}/{dec['total']}（{dec['decidable_rate'] * 100:.1f}%）"
    )
    if dec["unverifiable_by_reason"]:
        detail = "、".join(f"{_md_text(k)}×{v}" for k, v in dec["unverifiable_by_reason"].items())
        lines.append(f"- UNVERIFIABLE 原因分布：{detail}")
    lines.append("")

    prov = report.runtime_provenance
    if isinstance(prov, dict) and prov:
        lines.append("## 运行时取证来源")
        lines.append("")
        lines.append(f"- 状态：{'可用' if prov.get('available') is True else '不可用'}；来源：`{_md_text(prov.get('source', 'none'))}`")
        lines.append(f"- 工程清单哈希（SHA-256）：`{_md_text(prov.get('project_sha256') or '—')}`")
        lines.append(
            f"- 采集时间：{_md_text(prov.get('collected_at') or '—')}；"
            f"CLI 版本：{_md_text(prov.get('cli_version') or '—')}"
        )
        if prov.get("external_project"):
            up = prov.get("upstream") if isinstance(prov.get("upstream"), dict) else {}
            lines.append(
                f"- 外部工程：{_md_text(up.get('repo', '?'))} @ {_md_text(up.get('commit', '?'))[:12]}"
                f"（{_md_text(up.get('path', ''))}）"
            )
        if prov.get("reason"):
            lines.append(f"- 降级原因：{_md_text(prov['reason'])}")
        lines.append("")

    fails = [r for r in rrows if r.verdict == Verdict.FAIL]
    if fails:
        lines.append("## 违反项（需修复）")
        lines.append("")
        for r in fails:
            lines.append(f"### {_md_text(r.assertion_id)} — {_md_text(r.description)}")
            lines.append("")
            lines.append(f"- 断言类型：`{_md_text(r.kind)}`")
            lines.append(f"- 取证来源：{_md_text(r.evidence)}")
            _raw_v = r.violations
            if isinstance(_raw_v, (list, tuple)):
                _v_items = list(_raw_v)
            elif isinstance(_raw_v, (Violation, dict)):
                _v_items = [_raw_v]
            else:
                _v_items = []
            for v in _v_items:
                if isinstance(v, Violation):
                    _vdesc = v.describe()
                elif isinstance(v, dict):
                    _vdesc = " | ".join(f"{_md_text(k)}={_md_text(val)}" for k, val in v.items()) or "(无定位信息)"
                else:
                    _vdesc = _safe_str(v)
                lines.append(f"- **违反**：{_md_text(_vdesc)}")
            lines.append("")

    unver = [r for r in rrows if r.verdict == Verdict.UNVERIFIABLE]
    if unver:
        lines.append("## 需人工确认（无法机械判定）")
        lines.append("")
        for r in unver:
            label = f"{_md_text(r.assertion_id)} [{_md_text(r.severity)}]"
            if r.reason_code:
                label += f" [{_md_text(r.reason_code)}]"
            lines.append(f"- **{label}** {_md_text(r.description)}")
            if r.note:
                lines.append(f"  - {_md_text(r.note)}")
            if r.remediation:
                lines.append(f"  - 补齐建议：{_md_text(r.remediation)}")
        lines.append("")

    errors = [r for r in rrows if r.verdict == Verdict.ERROR]
    if errors:
        lines.append("## 求值错误")
        lines.append("")
        for r in errors:
            lines.append(f"- **{_md_text(r.assertion_id)}** {_md_text(r.description)} — {_md_text(r.note)}")
        lines.append("")

    passes = [r for r in rrows if r.verdict == Verdict.PASS]
    if passes:
        lines.append("## 通过项")
        lines.append("")
        lines.append("| ID | 断言 | 取证 |")
        lines.append("|---|---|---|")
        for r in passes:
            lines.append(
                f"| {_md_cell(r.assertion_id)} | {_md_cell(r.description)} | {_md_cell(r.evidence)} |"
            )
        lines.append("")

    return "\n".join(lines)
