"""AssertBoard — 断言式板级验收 Agent。

面向「AI 参与绘制原理图与 PCB 之后、投板之前」的独立验收层。
不生成设计，只审计设计结果；不采信生成过程，只采信工程文件。

零依赖：仅使用 Python 标准库。
"""

__version__ = "0.9.188"

from .assertion import Assertion, Report, Result, Verdict, Violation
from .engine import render_markdown, run_case

__all__ = [
    "Assertion",
    "Report",
    "Result",
    "Verdict",
    "Violation",
    "render_markdown",
    "run_case",
    "__version__",
]
