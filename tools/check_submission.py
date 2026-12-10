#!/usr/bin/env python3
"""提交前自检：把赛事规则里「可机械核对」的条目变成一条命令。

为什么要有它
------------
赛事要求「材料真实、可复现、评审期间可访问」。这类要求最怕的不是没做，而是
**提交时才发现**：README 少了话题标签、案例跑不起来、验收表没跟着改。
本脚本只做确定性检查，不联网、不调用模型、不修改任何文件：

    python tools/check_submission.py            # 全量（含 8 个案例实跑）
    python tools/check_submission.py --skip-run # 只做静态检查（CI 用）

退出码：0 = 全部通过；1 = 存在未通过项。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import traceback

HASHTAGS = ["#嘉立创EDA AI生态热身赛"]
REQUIRED_DOCS = [
    "README.md",
    "LICENSE",
    "pyproject.toml",
    "docs/acceptance-table.md",
    ".github/workflows/ci.yml",
]
VIDEO_HINTS = ["bilibili", "b23.tv", "douyin", "kuaishou", "xhslink", "xiaohongshu"]

def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""

def check_layout(root: str) -> list[tuple[str, bool, str]]:
    out = []
    for rel in REQUIRED_DOCS:
        path = os.path.join(root, *rel.split("/"))
        out.append((f"文件存在: {rel}", os.path.isfile(path), path))
    return out

def check_readme(root: str) -> list[tuple[str, bool, str]]:
    readme = _read(os.path.join(root, "README.md"))
    out = []
    missing = [tag for tag in HASHTAGS if tag not in readme]
    out.append(("README 含赛事话题标签", not missing, "缺失: " + ", ".join(missing) if missing else "、".join(HASHTAGS)))

    for label, needles in (
        ("README 含安装步骤", ["安装步骤", "pip install"]),
        ("README 含运行命令", ["运行命令", "assertboard run"]),
        ("README 含各案例预期结果", ["预期结果"]),
    ):
        hit = any(n in readme for n in needles)
        out.append((label, hit, "命中关键字之一: " + " / ".join(needles)))

    video = [h for h in VIDEO_HINTS if h in readme]
    out.append(("README 含演示视频入口", bool(video), "、".join(sorted(set(video))) or "未找到视频链接"))
    return out

def check_acceptance_table(root: str) -> list[tuple[str, bool, str]]:
    path = os.path.join(root, "docs", "acceptance-table.md")
    text = _read(path)
    if not text:
        return [("目标验收表可读", False, path)]
    out = [("目标验收表可读", True, f"{len(text.splitlines())} 行")]
    for item in ("A1", "A2", "A3", "A4"):
        out.append((f"验收表含 {item}", bool(re.search(rf"\|\s*{item}\s*\|", text)), item))
    return out

def check_package(root: str) -> list[tuple[str, bool, str]]:
    out = []
    try:
        import tomllib

        with open(os.path.join(root, "pyproject.toml"), "rb") as f:
            data = tomllib.load(f)
        project = data.get("project") or {}
        out.append(("pyproject 含 name/version", bool(project.get("name") and project.get("version")),
                    f"{project.get('name')} {project.get('version')}"))
        out.append(("运行期零第三方依赖", not (project.get("dependencies") or []),
                    str(project.get("dependencies") or [])))
        out.append(("pyproject 声明许可证", bool(project.get("license") or project.get("license-files")),
                    str(project.get("license") or project.get("license-files"))))
    except Exception as exc:  # tomllib 缺失或 TOML 损坏
        out.append(("pyproject 可解析", False, f"{type(exc).__name__}: {exc}"))
    return out

def check_cases(root: str, run: bool) -> list[tuple[str, bool, str]]:
    cases = sorted(
        os.path.dirname(p)
        for p in glob.glob(os.path.join(root, "cases", "*", "assertions.json"))
    )
    out = [("可运行案例 >= 3", len(cases) >= 3, f"{len(cases)} 个")]
    if not run:
        return out

    src = os.path.join(root, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from assertboard.engine import run_case  # 延迟导入：--skip-run 时不需要引擎

    for case in cases:
        name = os.path.basename(case)
        try:
            report = run_case(case)
            s = report.summary
            out.append((
                f"案例可跑通: {name}",
                True,
                f"{s['total']} 条 = {s['pass']} PASS / {s['fail']} FAIL / "
                f"{s['unverifiable']} UNVERIFIABLE" + (f" / {s['error']} ERROR" if s["error"] else ""),
            ))
        except Exception as exc:
            out.append((f"案例可跑通: {name}", False, f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()
    return out

def collect(root: str, *, run_cases: bool = True) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    checks += check_layout(root)
    checks += check_readme(root)
    checks += check_acceptance_table(root)
    checks += check_package(root)
    checks += check_cases(root, run_cases)
    return checks

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AssertBoard 赛事提交前自检（只读）")
    parser.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    parser.add_argument("--skip-run", action="store_true", help="跳过案例实跑，只做静态检查")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    checks = collect(root, run_cases=not args.skip_run)
    failed = [c for c in checks if not c[1]]

    if args.json:
        print(json.dumps(
            {"root": root, "passed": len(checks) - len(failed), "failed": len(failed),
             "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks]},
            ensure_ascii=False, indent=2,
        ))
    else:
        for name, ok, detail in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        print()
        print(f"合计 {len(checks)} 项：通过 {len(checks) - len(failed)}，未通过 {len(failed)}")
    return 0 if not failed else 1

if __name__ == "__main__":
    raise SystemExit(main())
