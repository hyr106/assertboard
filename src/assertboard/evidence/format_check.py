"""嘉立创 `lceda-pro format validate` 接入：第三方解析完整性交叉验证。

为什么需要
----------
本项目的 PCB / 原理图解析器是自己写的。「解析失败」几乎从不报错，只会让数据
静默变少（已踩过两次：PAD_NET 的 id 未 json.loads → 焊盘数 0；magic 取值漂移
→ 校验被跳过）。`pcb_parse_integrity` 只能证明「我的解析器没丢记录」，
无法证明「我的解析器读到的记录数是对的」。

官方 `format validate` 是**独立实现**，它报告的 records / docs 数量可以反过来
校验本项目解析器的统计——两个独立实现互相印证，比自证更有说服力。

为什么不能当门禁（实测结论，必须如实记录）
------------------------------------------
严格模式（不带 `--lenient`）对**编辑器自己产出的正常工程**也报 error：
案例 3 的 `PCB1.epcb2` 报 5 条 `SCHEMA_REQUIRED`（缺 `preferenceConfig` / `display`）。
这些是新版格式要求的字段，编辑器 4.1.126 未写入。

因此：
- **不能用严格模式做门禁**，否则会把正常工程判为损坏；
- 交叉验证只比对**记录数与文档数**这类结构性事实，不采纳它的字段级 error。

局限
----
- 依赖 `lceda-pro` 在 PATH 中可用；不可用时返回 None，由调用方降级为
  「未做交叉验证」，不得伪装成「已验证」。
- 只做数量比对，不解释它的 warning/info。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field

CLI_NAME = "lceda-pro"
# format validate 单文件耗时实测约 0.13s；留足余量
TIMEOUT_SEC = 60


@dataclass
class FormatValidation:
    """官方 format validate 的结果（只保留本项目用得到的部分）。"""

    ok: bool
    records: int
    docs: int
    doc_types: list[str] = field(default_factory=list)
    pcb_records: int = 0
    error_count: int = 0
    warning_count: int = 0
    lenient: bool = True
    raw_summary: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "records": self.records,
            "docs": self.docs,
            "doc_types": self.doc_types,
            "pcb_records": self.pcb_records,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "lenient": self.lenient,
        }


def cli_available() -> bool:
    """`lceda-pro` 是否在 PATH 中。"""
    return shutil.which(CLI_NAME) is not None


def validate_file(path: str, lenient: bool = True) -> FormatValidation | None:
    """调用官方 format validate 校验一个 eprj3 源文件。

    返回 None 表示**未能执行**（CLI 不存在、超时、输出不可解析）。
    调用方必须把 None 当作「未做交叉验证」，不得当作「校验通过」。
    """
    if not cli_available():
        return None

    cmd = [CLI_NAME, "format", "validate", "--file", path]
    if lenient:
        cmd += ["--lenient", "true"]

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=TIMEOUT_SEC, encoding="utf-8"
        )
    except (subprocess.TimeoutExpired, OSError):
        return None

    # CLI 会在 stdout 前混入 electron 的告警行，取最后一个完整 JSON 行
    payload = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                payload = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if payload is None:
        return None

    value = payload.get("value", payload)
    if not isinstance(value, dict):
        return None

    inp = value.get("input") or {}
    docs = value.get("docs") or []
    summary = value.get("summary") or {}
    if "records" not in inp:
        return None

    # PCB 文档的记录数：取最后一个 docType == "PCB" 的文档（与本项目「最后一块是板子」一致）
    pcb_records = 0
    for d in docs:
        if str(d.get("docType", "")) == "PCB":
            try:
                pcb_records = int(d.get("records", 0) or 0)
            except (TypeError, ValueError):
                pcb_records = 0

    return FormatValidation(
        ok=bool(value.get("ok")),
        records=int(inp.get("records", 0)),
        docs=len(docs),
        doc_types=[str(d.get("docType", "")) for d in docs],
        pcb_records=pcb_records,
        error_count=int(summary.get("error", 0) or 0),
        warning_count=int(summary.get("warning", 0) or 0),
        lenient=lenient,
        raw_summary=summary,
    )
