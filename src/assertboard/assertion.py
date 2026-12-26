"""断言定义与求值结果的数据模型。

断言（Assertion）是 AssertBoard 的核心概念：把「设计意图」转成
可机械判定的条件，再用工程真实数据逐条判定。

三类判定结果：
- PASS          断言成立
- FAIL          断言被违反（附定位信息）
- UNVERIFIABLE  无法机械判定，需人工确认

第三类同样重要：把「无法验证」伪装成「通过」是验收工具最严重的失职。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .reasons import decidability_summary
from .severity import kind_severity, normalize_severity, release_summary


def _safe_text(value: Any) -> str:
    """安全转字符串并剔除孤立代理字符，保证 JSON/UTF-8 可编码。"""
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


def _safe_repr(value: Any) -> str:
    try:
        text = repr(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _result_verdict_value(v: Any) -> str:
    raw = getattr(v, "value", v)
    text = _safe_text(raw).strip()
    upper = text.upper()
    if upper in ("PASS", "FAIL", "UNVERIFIABLE", "ERROR"):
        return upper
    return _safe_text(raw)


def _json_safe(value: Any, _depth: int = 0, _active: set[int] | None = None) -> Any:
    """递归归一为可严格 JSON 序列化且无孤立代理的结构（仅清洗，不改变常规值类型）。

    循环引用按活动路径检测并替换为 ``"<circular>"``，非有限浮点转为字符串，超大整数
    经 ``_safe_text`` 退化为占位文本，其余未知对象安全转字符串。
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _safe_text(value)
    if isinstance(value, int):
        try:
            str(value)
        except Exception:
            return _safe_text(value)
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else _safe_text(value)
    if _depth > 20:
        return _safe_text(value)
    if isinstance(value, (dict, list, tuple)):
        if _active is None:
            _active = set()
        oid = id(value)
        if oid in _active:
            return "<circular>"
        _active.add(oid)
        try:
            if isinstance(value, dict):
                return {_safe_text(k): _json_safe(v, _depth + 1, _active) for k, v in value.items()}
            return [_json_safe(v, _depth + 1, _active) for v in value]
        finally:
            _active.discard(oid)
    return _safe_text(value)


def _violation_items(raw: Any) -> list[Any]:
    if isinstance(raw, (list, tuple)):
        return list(raw)
    if isinstance(raw, (Violation, dict)):
        return [raw]
    return []


def _violation_dict(v: Any) -> dict[str, str]:
    if isinstance(v, Violation):
        return v.to_dict()
    if isinstance(v, dict):
        out: dict[str, str] = {}
        for k, val in v.items():
            s = _safe_text(val)
            if s:
                out[_safe_text(k)] = s
        return out
    return {}


class Verdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIABLE = "UNVERIFIABLE"
    ERROR = "ERROR"  # 断言本身定义有误或取证失败


@dataclass
class Violation:
    """一条违反项的定位信息。

    定位精度是验收工具可用性的关键：必须精确到位号 + 引脚 + 网络，
    否则工程师无法据此修复。

    坐标有两个来源，**不可混用**：
    - pcb_x_mm / pcb_y_mm     板内坐标（毫米），来自 PCB 取证
    - sch_page / sch_x / sch_y 图页名与图页坐标（原理图单位），来自原理图取证
    """

    designator: str = ""
    pin: str = ""
    net: str = ""
    expected: str = ""
    actual: str = ""
    detail: str = ""
    pcb_x_mm: str = ""
    pcb_y_mm: str = ""
    sch_page: str = ""
    sch_x: str = ""
    sch_y: str = ""

    def to_dict(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for k in (
            "designator", "pin", "net", "expected", "actual", "detail",
            "pcb_x_mm", "pcb_y_mm", "sch_page", "sch_x", "sch_y",
        ):
            v = _safe_text(getattr(self, k, ""))
            if v:
                out[k] = v
        return out

    def describe(self) -> str:
        parts = []
        des = _safe_text(self.designator)
        pin = _safe_text(self.pin)
        net = _safe_text(self.net)
        sch_page = _safe_text(self.sch_page)
        sch_x = _safe_text(self.sch_x)
        sch_y = _safe_text(self.sch_y)
        pcb_x = _safe_text(self.pcb_x_mm)
        pcb_y = _safe_text(self.pcb_y_mm)
        detail = _safe_text(self.detail)
        if des:
            loc = des
            if pin:
                loc += f".{pin}"
            parts.append(loc)
        if net:
            parts.append(f"net={net}")
        if sch_page:
            loc = f"图页 {sch_page}"
            if sch_x or sch_y:
                loc += f"({sch_x},{sch_y})"
            parts.append(loc)
        if pcb_x or pcb_y:
            parts.append(f"PCB({pcb_x},{pcb_y})mm")
        if self.expected or self.actual or _safe_text(self.expected) or _safe_text(self.actual):
            parts.append(f"期望 {_safe_repr(self.expected)} / 实际 {_safe_repr(self.actual)}")
        if detail:
            parts.append(detail)
        return " | ".join(parts) if parts else "(无定位信息)"


@dataclass
class Result:
    """单条断言的判定结果。"""

    assertion_id: str
    kind: str
    description: str
    verdict: Verdict
    violations: list[Violation] = field(default_factory=list)
    evidence: str = ""
    note: str = ""
    severity: str = ""
    reason_code: str = ""
    remediation: str = ""

    def __post_init__(self) -> None:
        if not normalize_severity(self.severity):
            self.severity = kind_severity(self.kind)

    @property
    def passed(self) -> bool:
        return self.verdict == Verdict.PASS

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": _safe_text(self.assertion_id),
            "kind": _safe_text(self.kind),
            "description": _safe_text(self.description),
            "verdict": _result_verdict_value(self.verdict),
            "severity": _safe_text(self.severity),
            "violations": [_violation_dict(v) for v in _violation_items(self.violations)],
            "evidence": _safe_text(self.evidence),
            "note": _safe_text(self.note),
        }
        reason_code = _safe_text(self.reason_code)
        remediation = _safe_text(self.remediation)
        if reason_code:
            out["reason_code"] = reason_code
        if remediation:
            out["remediation"] = remediation
        return out


@dataclass
class Assertion:
    """一条断言定义。

    字段：
    - id          唯一标识，如 B1-3
    - kind        断言类型，对应 evaluators 中的求值器
    - description 人可读的意图描述
    - params      求值参数，结构由 kind 决定
    - source      断言来源（需求 / 数据手册 / checklist），用于追溯
    """

    id: str
    kind: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    severity: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Assertion:
        if not isinstance(d, dict):
            raise ValueError(f"断言定义必须是 JSON 对象，实际为 {type(d).__name__}")
        raw_params = d.get("params")
        if raw_params is None:
            params: dict[str, Any] = {}
        elif isinstance(raw_params, dict):
            params = dict(raw_params)
        else:
            raise ValueError(
                f"断言 params 必须是 JSON 对象，实际为 {type(raw_params).__name__}"
            )

        def _text(value: Any) -> str:
            return _safe_text(value)

        def _ident_text(value: Any, field_name: str) -> str:
            if value is None:
                return ""
            if not isinstance(value, str):
                raise ValueError(f"断言 {field_name} 必须是字符串，实际为 {type(value).__name__}")
            return _safe_text(value)

        return cls(
            id=_ident_text(d.get("id"), "id"),
            kind=_ident_text(d.get("kind"), "kind"),
            description=_text(d.get("description")),
            params=params,
            source=_text(d.get("source")),
            severity=normalize_severity(d.get("severity")),
        )


@dataclass
class Report:
    """一次验收的完整报告。"""

    case: str
    results: list[Result] = field(default_factory=list)
    generated_at: str = ""
    #: 运行时取证来源摘要（只有实际使用运行时证据时才写入）
    runtime_provenance: dict[str, Any] | None = None

    def _rows(self) -> list[Any]:
        return list(self.results) if isinstance(self.results, (list, tuple)) else []

    def add(self, r: Result) -> None:
        if not isinstance(self.results, list):
            self.results = []
        self.results.append(r)

    def count(self, v: Verdict) -> int:
        target = _result_verdict_value(v)
        n = 0
        for r in self._rows():
            raw = r.get("verdict") if isinstance(r, dict) else getattr(r, "verdict", None)
            if _result_verdict_value(raw) == target:
                n += 1
        return n

    @property
    def summary(self) -> dict[str, int]:
        return {
            "total": len(self._rows()),
            "pass": self.count(Verdict.PASS),
            "fail": self.count(Verdict.FAIL),
            "unverifiable": self.count(Verdict.UNVERIFIABLE),
            "error": self.count(Verdict.ERROR),
        }

    @property
    def release(self) -> dict[str, Any]:
        return release_summary(self._rows())

    @property
    def decidability(self) -> dict[str, Any]:
        return decidability_summary(self._rows())

    def to_dict(self) -> dict[str, Any]:
        results_out: list[Any] = []
        for r in self._rows():
            if isinstance(r, Result):
                results_out.append(r.to_dict())
            elif isinstance(r, dict):
                results_out.append(_json_safe(r))
        out = {
            "case": _safe_text(self.case),
            "generated_at": _safe_text(self.generated_at),
            "summary": self.summary,
            "release": self.release,
            "decidability": self.decidability,
            "results": results_out,
        }
        if self.runtime_provenance is not None:
            out["runtime_provenance"] = _json_safe(self.runtime_provenance)
        return out

    def to_json(self, indent: int = 2) -> str:
        try:
            return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError(f"报告 JSON 序列化失败: {_safe_text(exc)}") from exc
