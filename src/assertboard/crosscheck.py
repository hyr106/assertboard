"""多模型交叉验证（crosscheck）。

规划中的核心功能之一：同一批判定结果由多个模型**独立**复核，
分歧项自动升级为人工复核项。

三条硬规则（违反任何一条都会让"交叉验证"退化成"多模型投票背书"）：

1. **模型票数不得翻转引擎判定。** 引擎判定来自工程真实数据（网表 / PCB / 生产文件），
   模型只提供第二意见。报告里 `engine_verdict` 永远不变，模型结论只影响
   `outcome` 与是否升级为人工复核。
2. **不完整即升级。** 任一复核员调用失败或响应不合法，该项**不得**算作"一致"。
   把失败当作同意，等于用更少的模型冒充更多的模型。
3. **复核员互相不可见。** 每个模型只看到断言、意图来源与引擎证据，
   看不到其他模型的结论——否则第二个模型只是在附和第一个。

模型复核**不替代取证**：模型不重新读工程文件，只判断「判定是否与给出的证据一致、
证据是否足以支撑该结论」。它能发现的是"判定与证据不一致"或"证据不足"，
发现不了取证层本身的盲区（那需要新的断言类型或新的证据源）。
"""

from __future__ import annotations

import datetime
import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable

from .assertion import Assertion, Report, Result, Verdict
from .engine import load_assertions, run_case
from .llm.provider import LLMError, chat

VALID_VERDICTS = ("PASS", "FAIL", "UNVERIFIABLE", "ERROR")
CONFIDENCES = ("high", "medium", "low")

#: 复核结论的四种状态。escalated 只在 consensus 之外为真。
OUTCOME_CONSENSUS = "consensus"
OUTCOME_DISPUTED = "disputed"
OUTCOME_INCOMPLETE = "incomplete"
OUTCOME_FAILED = "failed"
OUTCOME_SKIPPED = "skipped"

ESCALATED_OUTCOMES = (OUTCOME_DISPUTED, OUTCOME_INCOMPLETE, OUTCOME_FAILED)


class CrosscheckError(RuntimeError):
    """交叉验证无法执行（配置错误、断言 ID 不存在等）。"""


class ReviewParseError(ValueError):
    """单个复核员的响应不合法。"""


@dataclass(frozen=True)
class Reviewer:
    """一个复核员 = 厂商 + 模型。"""

    provider: str
    model: str

    @property
    def name(self) -> str:
        return f"{self.provider}/{self.model}"


def parse_reviewers(items: list[str] | None) -> list[Reviewer]:
    """解析 ``--reviewer 厂商/模型`` 列表。

    至少 2 个：单模型属"自查"，不构成交叉验证，混进来会让报告名不副实。
    """
    from .llm.provider import PROVIDERS

    if not items:
        raise CrosscheckError(
            "必须用 --reviewer 指定复核员，形如 厂商/模型，例如 "
            "--reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra"
        )

    out: list[Reviewer] = []
    seen: set[str] = set()
    for item in items:
        if "/" not in item:
            raise CrosscheckError(f"--reviewer 需形如 厂商/模型，收到 {item!r}")
        provider, model = item.split("/", 1)
        provider, model = provider.strip(), model.strip()
        if provider not in PROVIDERS:
            raise CrosscheckError(
                f"未知厂商 {provider!r}；可选: {', '.join(sorted(PROVIDERS))}"
            )
        if not model:
            raise CrosscheckError(f"模型名为空: {item!r}")
        r = Reviewer(provider, model)
        if r.name in seen:
            raise CrosscheckError(f"复核员重复: {r.name}（同一模型复核两次不构成交叉验证）")
        seen.add(r.name)
        out.append(r)

    if len(out) < 2:
        raise CrosscheckError(
            f"交叉验证至少需要 2 个复核员，当前只有 {len(out)} 个。"
            "单模型属自查，不构成交叉验证。"
        )
    return out


SYSTEM_PROMPT = """你是一名板级验收复核员。

你的任务：独立复核一条断言的判定是否成立。你**不重新取证**——
你看不到工程文件，只能看到工具从工程文件里读出的证据。

判定口径：
- PASS          证据支持"断言成立"
- FAIL          证据支持"断言被违反"
- UNVERIFIABLE  证据不足以支撑任何确定结论
- ERROR         断言本身定义有误，或取证失败

硬性要求：
1. 只能依据给出的证据判断，不得引入证据之外的事实，不得凭"通常这样设计"推翻证据。
2. 证据不足时必须选 UNVERIFIABLE，不得猜。
3. 不要因为工具的判定与你不同就改口；也不要为了显得一致而附和。
4. 重点检查两件事：判定与证据是否一致；证据是否足以支撑该结论。

只输出一个 JSON 对象，不要输出解释文字，不要用代码块围栏：

{"verdict": "PASS|FAIL|UNVERIFIABLE|ERROR", "reason": "一到三句中文理由", "confidence": "high|medium|low"}
"""


def build_messages(result: Result, assertion: Assertion | None) -> list[dict[str, str]]:
    """构造单个复核员的提示词。

    只包含断言本身、意图来源、引擎判定与证据。**不含其他复核员的结论**——
    独立性靠这里保证，而不是靠提示词里的一句"请独立判断"。
    """
    payload = {
        "assertion": {
            "id": result.assertion_id,
            "kind": result.kind,
            "description": result.description,
            "intent_source": assertion.source if assertion else "",
            "params": assertion.params if assertion else {},
        },
        "engine_verdict": result.verdict.value,
        "evidence": result.evidence,
        "violations": [v.to_dict() for v in result.violations],
        "engine_note": result.note,
    }
    user = (
        "请独立复核下面这条断言的判定：\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n\n只输出一个 JSON 对象。"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def _strip_fence(text: str) -> str:
    """去掉模型习惯性带上的 ```json 围栏。"""
    t = text.strip()
    if not t.startswith("```"):
        return t
    nl = t.find("\n")
    t = t[nl + 1 :] if nl != -1 else ""
    if t.rstrip().endswith("```"):
        t = t.rstrip()[:-3]
    return t.strip()


def parse_review(text: str) -> dict[str, str]:
    """解析并校验复核响应。

    校验不通过就抛 ReviewParseError——不合法响应会被记为该复核员失败，
    从而让该项进入 incomplete，而不是被当成"同意"。
    """
    raw = _strip_fence(text)
    if not raw:
        raise ReviewParseError("响应为空")

    data: Any
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # 少数模型会在 JSON 前后带一句话。取最外层大括号再试一次，
        # 仍失败才算不合法。
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise ReviewParseError(f"响应不是 JSON：{raw[:200]}") from None
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            raise ReviewParseError(f"响应不是 JSON：{raw[:200]}") from None

    if not isinstance(data, dict):
        raise ReviewParseError("响应顶层不是对象")

    verdict = str(data.get("verdict", "")).strip().upper()
    if verdict not in VALID_VERDICTS:
        raise ReviewParseError(f"verdict 取值非法: {data.get('verdict')!r}")

    reason = str(data.get("reason", "")).strip()
    if not reason:
        raise ReviewParseError("缺少 reason（必须给出判定理由）")

    confidence = str(data.get("confidence", "")).strip().lower()
    if confidence not in CONFIDENCES:
        confidence = "unknown"

    return {"verdict": verdict, "reason": reason, "confidence": confidence}


@dataclass
class ReviewOutcome:
    """单个复核员对单条断言的复核结果。"""

    reviewer: str
    ok: bool
    verdict: str = ""
    reason: str = ""
    confidence: str = ""
    error: str = ""
    elapsed_ms: int = 0
    usage: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"reviewer": self.reviewer, "ok": self.ok}
        if self.ok:
            out["verdict"] = self.verdict
            out["reason"] = self.reason
            out["confidence"] = self.confidence
        else:
            out["error"] = self.error
        if self.elapsed_ms:
            out["elapsed_ms"] = self.elapsed_ms
        if self.usage:
            out["usage"] = self.usage
        return out


def review_one(
    result: Result,
    assertion: Assertion | None,
    reviewers: list[Reviewer],
    *,
    call: Callable[..., Any] = chat,
    timeout: float = 120.0,
    max_tokens: int = 2048,
    fixture: dict[str, Any] | None = None,
) -> list[ReviewOutcome]:
    """让每个复核员独立复核一条断言。

    fixture 非 None 时不调用模型，直接从夹具取响应：
    ``{reviewer_name: "原始文本" | {"error": "..."} | None}``。
    夹具模式用于离线测试与回归，产出的报告会被标记为 mode=fixture。
    """
    outcomes: list[ReviewOutcome] = []
    messages = build_messages(result, assertion)

    for rv in reviewers:
        if fixture is not None:
            raw = fixture.get(rv.name)
            if raw is None:
                outcomes.append(
                    ReviewOutcome(rv.name, False, error="夹具中缺少该复核员的响应")
                )
                continue
            if isinstance(raw, dict) and raw.get("error"):
                outcomes.append(ReviewOutcome(rv.name, False, error=str(raw["error"])))
                continue
            text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            try:
                parsed = parse_review(text)
            except ReviewParseError as exc:
                outcomes.append(ReviewOutcome(rv.name, False, error=str(exc)))
                continue
            outcomes.append(
                ReviewOutcome(
                    rv.name,
                    True,
                    verdict=parsed["verdict"],
                    reason=parsed["reason"],
                    confidence=parsed["confidence"],
                )
            )
            continue

        try:
            res = call(
                messages,
                provider=rv.provider,
                model=rv.model,
                temperature=0.0,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        except LLMError as exc:
            outcomes.append(ReviewOutcome(rv.name, False, error=str(exc)))
            continue
        except Exception as exc:  # 复核员失败不得中断整批
            outcomes.append(
                ReviewOutcome(rv.name, False, error=f"{type(exc).__name__}: {exc}")
            )
            continue

        try:
            parsed = parse_review(res.content)
        except ReviewParseError as exc:
            outcomes.append(
                ReviewOutcome(
                    rv.name,
                    False,
                    error=str(exc),
                    elapsed_ms=res.elapsed_ms,
                    usage=res.usage,
                )
            )
            continue

        outcomes.append(
            ReviewOutcome(
                rv.name,
                True,
                verdict=parsed["verdict"],
                reason=parsed["reason"],
                confidence=parsed["confidence"],
                elapsed_ms=res.elapsed_ms,
                usage=res.usage,
            )
        )

    return outcomes


def summarize_item(result: Result, outcomes: list[ReviewOutcome]) -> dict[str, Any]:
    """汇总一条断言的复核结果。

    outcome 判定顺序：ERROR 跳过 → 有分歧 disputed → 有人失败 incomplete
    → 全部失败 failed → 全部一致 consensus。
    """
    engine = result.verdict.value
    valid = [o for o in outcomes if o.ok]
    disagree = [o for o in valid if o.verdict != engine]
    failed = [o for o in outcomes if not o.ok]

    if result.verdict == Verdict.ERROR:
        outcome = OUTCOME_SKIPPED
    elif disagree:
        outcome = OUTCOME_DISPUTED
    elif failed and valid:
        outcome = OUTCOME_INCOMPLETE
    elif failed:
        outcome = OUTCOME_FAILED
    else:
        outcome = OUTCOME_CONSENSUS

    return {
        "id": result.assertion_id,
        "kind": result.kind,
        "description": result.description,
        "engine_verdict": engine,
        "outcome": outcome,
        "escalated": outcome in ESCALATED_OUTCOMES,
        "disagreeing": [o.reviewer for o in disagree],
        "failed_reviewers": [o.reviewer for o in failed],
        "reviews": [o.to_dict() for o in outcomes],
    }


def select_results(
    report: Report,
    *,
    scope: str = "non-pass",
    ids: list[str] | None = None,
) -> list[Result]:
    """选出要复核的断言结果。

    默认只复核非 PASS 项：PASS 项的边际价值低（模型看不到工程文件，
    很难仅凭证据发现"漏检"），而调用成本与条数成正比。
    """
    if ids:
        known = {r.assertion_id for r in report.results}
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise CrosscheckError(f"断言 ID 不存在于本次报告: {unknown}")
        wanted = set(ids)
        return [r for r in report.results if r.assertion_id in wanted]

    if scope == "all":
        return list(report.results)
    if scope != "non-pass":
        raise CrosscheckError(f"未知 scope: {scope!r}（可选 non-pass / all）")
    return [r for r in report.results if r.verdict != Verdict.PASS]


def run_crosscheck(
    case_dir: str,
    *,
    assertion_file: str | None = None,
    reviewers: list[Reviewer],
    scope: str = "non-pass",
    ids: list[str] | None = None,
    call: Callable[..., Any] = chat,
    timeout: float = 120.0,
    max_tokens: int = 2048,
    fixture: dict[str, Any] | None = None,
    report: Report | None = None,
) -> dict[str, Any]:
    """执行交叉验证，返回可序列化的结果字典。

    fixture 非 None 时为离线夹具模式：real_model_calls 恒为 0，
    报告与运行记录都会带 mode=fixture，避免被当成真实模型运行记录。
    """
    if assertion_file is None:
        assertion_file = os.path.join(case_dir, "assertions.json")

    if report is None:
        report = run_case(case_dir, assertion_file)

    _, assertions = load_assertions(assertion_file)
    amap = {a.id: a for a in assertions}

    targets = select_results(report, scope=scope, ids=ids)

    items: list[dict[str, Any]] = []
    real_calls = 0
    for r in targets:
        if r.verdict == Verdict.ERROR:
            # 引擎判定为 ERROR 说明取证或断言定义本身失败，
            # 模型复核无意义（它同样拿不到可用证据）。直接跳过，不浪费调用。
            items.append(summarize_item(r, []))
            continue

        if fixture is not None:
            item_fixture = fixture.get(r.assertion_id) or {}
            outcomes = review_one(
                r, amap.get(r.assertion_id), reviewers, fixture=item_fixture
            )
        else:
            outcomes = review_one(
                r,
                amap.get(r.assertion_id),
                reviewers,
                call=call,
                timeout=timeout,
                max_tokens=max_tokens,
            )
            real_calls += len(reviewers)

        item = summarize_item(r, outcomes)
        a = amap.get(r.assertion_id)
        item["intent_source"] = a.source if a else ""
        items.append(item)

    def _n(outcome: str) -> int:
        return sum(1 for i in items if i["outcome"] == outcome)

    return {
        "case": report.case,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "mode": "fixture" if fixture is not None else "live",
        "real_model_calls": real_calls,
        "reviewers": [rv.name for rv in reviewers],
        "scope": "ids" if ids else scope,
        "engine_summary": report.summary,
        "summary": {
            "reviewed": len(items),
            "consensus": _n(OUTCOME_CONSENSUS),
            "disputed": _n(OUTCOME_DISPUTED),
            "incomplete": _n(OUTCOME_INCOMPLETE),
            "failed": _n(OUTCOME_FAILED),
            "skipped": _n(OUTCOME_SKIPPED),
            "escalated": sum(1 for i in items if i["escalated"]),
        },
        "items": items,
    }


def _short(text: str, limit: int = 160) -> str:
    t = " ".join(text.split())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def render_report(study: dict[str, Any]) -> str:
    """渲染人可读的交叉验证报告。"""
    s = study["summary"]
    lines: list[str] = []
    lines.append(f"# 多模型交叉验证报告：{study['case']}")
    lines.append("")
    lines.append(f"生成时间：{study['generated_at']}")
    lines.append(f"复核员：{'、'.join(study['reviewers'])}")
    lines.append(f"复核范围：{study['scope']}")
    lines.append("")

    if study["mode"] == "fixture":
        lines.append(
            "> ⚠️ **夹具模式**：本次未调用任何模型（real_model_calls = 0），"
            "响应来自本地夹具文件。**不得作为模型运行记录使用。**"
        )
        lines.append("")

    lines.append("## 汇总")
    lines.append("")
    lines.append("| 项 | 数量 |")
    lines.append("|---|---|")
    lines.append(f"| 复核条数 | {s['reviewed']} |")
    lines.append(f"| 一致 consensus | {s['consensus']} |")
    lines.append(f"| 分歧 disputed | {s['disputed']} |")
    lines.append(f"| 不完整 incomplete | {s['incomplete']} |")
    lines.append(f"| 全部失败 failed | {s['failed']} |")
    lines.append(f"| 跳过 skipped | {s['skipped']} |")
    lines.append(f"| **升级为人工复核** | **{s['escalated']}** |")
    lines.append("")

    escalated = [i for i in study["items"] if i["escalated"]]
    if escalated:
        lines.append("## 升级为人工复核（分歧或不完整）")
        lines.append("")
        for it in escalated:
            lines.append(f"### {it['id']} — {it['description']}")
            lines.append("")
            lines.append(f"- 引擎判定：`{it['engine_verdict']}`（**不因模型结论改变**）")
            lines.append(f"- 复核状态：`{it['outcome']}`")
            if it["disagreeing"]:
                lines.append(f"- 分歧复核员：{'、'.join(it['disagreeing'])}")
            if it["failed_reviewers"]:
                lines.append(f"- 失败复核员：{'、'.join(it['failed_reviewers'])}")
            for rv in it["reviews"]:
                if rv["ok"]:
                    mark = "≠ 引擎" if rv["verdict"] != it["engine_verdict"] else "= 引擎"
                    lines.append(
                        f"- `{rv['reviewer']}` → `{rv['verdict']}`（{mark}，"
                        f"置信 {rv['confidence']}）：{_short(rv['reason'])}"
                    )
                else:
                    lines.append(f"- `{rv['reviewer']}` → **失败**：{_short(rv['error'])}")
            lines.append("")

    agreed = [i for i in study["items"] if i["outcome"] == OUTCOME_CONSENSUS]
    if agreed:
        lines.append("## 一致项")
        lines.append("")
        lines.append("| ID | 引擎判定 | 复核员 | 理由摘要 |")
        lines.append("|---|---|---|---|")
        for it in agreed:
            reasons = "；".join(
                f"{rv['reviewer']}: {_short(rv['reason'], 60)}"
                for rv in it["reviews"]
                if rv["ok"]
            )
            lines.append(
                f"| {it['id']} | `{it['engine_verdict']}` | "
                f"{len(it['reviews'])} 个 | {reasons} |"
            )
        lines.append("")

    skipped = [i for i in study["items"] if i["outcome"] == OUTCOME_SKIPPED]
    if skipped:
        lines.append("## 跳过项（引擎判定为 ERROR）")
        lines.append("")
        for it in skipped:
            lines.append(
                f"- **{it['id']}** {it['description']} — "
                "取证或断言定义本身失败，模型复核无意义，需人工修正断言或取证"
            )
        lines.append("")

    lines.append("## 这份报告能说明什么、不能说明什么")
    lines.append("")
    lines.append("- 模型复核**不替代取证**：模型看不到工程文件，只判断判定与证据是否一致、证据是否充分。")
    lines.append("- 模型结论**不会翻转引擎判定**；分歧只触发人工复核，不自动改判。")
    lines.append("- 一致不等于正确：多个模型可能共享同一盲区（案例 1 已证明模型断言集存在共同漏检）。")
    lines.append("- 任一复核员失败即不计入一致，避免用更少的模型冒充更多的模型。")
    lines.append("")
    return "\n".join(lines)
