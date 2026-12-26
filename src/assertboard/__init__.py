"""AssertBoard — 断言式板级验收 Agent。

面向「AI 参与绘制原理图与 PCB 之后、投板之前」的独立验收层。
不生成设计，只审计设计结果；不采信生成过程，只采信工程文件。

零依赖：仅使用 Python 标准库。
"""

import sys

__version__ = "0.9.278"

from .assertion import Assertion, Report, Result, Verdict, Violation
from .engine import render_markdown, run_case


def harden_stdio_encoding() -> None:
    """把 stdout/stderr 的编码错误策略放宽为 replace，避免非 UTF-8 控制台/管道下 print 崩溃。

    Windows 未开启 UTF-8 模式（GBK 代码页的 PowerShell、输出重定向与管道）时，print 含
    ``⚠️``、``↔``、``²`` 等本地代码页无法编码的字符会抛 UnicodeEncodeError 中断整个命令。
    这里只放宽已有流的错误处理（不可编码字符写成 ``?``），不改变流原本的编码选择：
    PYTHONUTF8 / PYTHONIOENCODING / 控制台代码页照常生效；无 reconfigure 的流（如测试
    StringIO 替身）或已关闭的流静默跳过。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


__all__ = [
    "Assertion",
    "Report",
    "Result",
    "Verdict",
    "Violation",
    "render_markdown",
    "run_case",
    "harden_stdio_encoding",
    "__version__",
]
