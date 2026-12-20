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
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .reasons import decidability_summary
from .severity import kind_severity, normalize_severity, release_summary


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
            v = getattr(self, k)
            if v:
                out[k] = v
        return out

    def describe(self) -> str:
        parts = []
        if self.designator:
            loc = self.designator
            if self.pin:
                loc += f".{self.pin}"
            parts.append(loc)
        if self.net:
            parts.append(f"net={self.net}")
        if self.sch_page:
            loc = f"图页 {self.sch_page}"
            if self.sch_x or self.sch_y:
                loc += f"({self.sch_x},{self.sch_y})"
            parts.append(loc)
        if self.pcb_x_mm or self.pcb_y_mm:
            parts.append(f"PCB({self.pcb_x_mm},{self.pcb_y_mm})mm")
        if self.expected or self.actual:
            parts.append(f"期望 {self.expected!r} / 实际 {self.actual!r}")
        if self.detail:
            parts.append(self.detail)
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
            "id": self.assertion_id,
            "kind": self.kind,
            "description": self.description,
            "verdict": self.verdict.value,
            "severity": self.severity,
            "violations": [v.to_dict() for v in self.violations],
            "evidence": self.evidence,
            "note": self.note,
        }
        if self.reason_code:
            out["reason_code"] = self.reason_code
        if self.remediation:
            out["remediation"] = self.remediation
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
            return "" if value is None else str(value)

        return cls(
            id=_text(d.get("id")),
            kind=_text(d.get("kind")),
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

    def add(self, r: Result) -> None:
        self.results.append(r)

    def count(self, v: Verdict) -> int:
        return sum(1 for r in self.results if r.verdict == v)

    @property
    def summary(self) -> dict[str, int]:
        return {
            "total": len(self.results),
            "pass": self.count(Verdict.PASS),
            "fail": self.count(Verdict.FAIL),
            "unverifiable": self.count(Verdict.UNVERIFIABLE),
            "error": self.count(Verdict.ERROR),
        }

    @property
    def release(self) -> dict[str, Any]:
        return release_summary(self.results)

    @property
    def decidability(self) -> dict[str, Any]:
        return decidability_summary(self.results)

    def to_dict(self) -> dict[str, Any]:
        out = {
            "case": self.case,
            "generated_at": self.generated_at,
            "summary": self.summary,
            "release": self.release,
            "decidability": self.decidability,
            "results": [r.to_dict() for r in self.results],
        }
        if self.runtime_provenance is not None:
            out["runtime_provenance"] = self.runtime_provenance
        return out

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)
