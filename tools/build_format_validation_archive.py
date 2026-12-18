#!/usr/bin/env python3
"""用官方 `lceda-pro format validate` 生成 PCB 结构性计数归档。

用途：CI 环境没有 lceda-pro 时，`pcb_format_crosscheck` 断言可回退到
`runtime/format-validation.json`，但必须满足 PCB 文件 sha256 一致。
本脚本是唯一生成入口，归档内容完全来自官方 CLI 的真实输出。

用法：
    python tools/build_format_validation_archive.py \
        --pcb cases/dfm-prod-min/pcb/PCB1.epcb2 \
        --out cases/dfm-prod-min/runtime/format-validation.json
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.evidence.format_check import save_validation_archive  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="归档官方 format validate 结构性计数")
    parser.add_argument("--pcb", required=True, help="待校验的 .epcb2 文件")
    parser.add_argument("--out", required=True, help="输出 JSON 路径")
    args = parser.parse_args(argv)

    payload = save_validation_archive(args.pcb, args.out)
    if payload is None:
        print(
            "错误: 官方 format validate 不可用或输出不可解析；未写入任何归档",
            file=sys.stderr,
        )
        return 1
    res = payload["result"]
    print(
        f"已归档 {args.out}: records={res['records']} docs={res['docs']} "
        f"pcb_records={res['pcb_records']} error={res['error_count']} "
        f"warning={res['warning_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())