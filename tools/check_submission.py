#!/usr/bin/env python3
"""提交前自检：把赛事规则里「可机械核对」的条目变成一条命令。

为什么要有它
------------
赛事要求「材料真实、可复现、评审期间可访问」。这类要求最怕的不是没做，而是
**提交时才发现**：README 少了话题标签、案例跑不起来、验收表没跟着改。
本脚本只做确定性检查，不联网、不调用模型、不修改任何文件：

    python tools/check_submission.py            # 全量（含全部可运行案例实跑）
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
    except (OSError, UnicodeDecodeError):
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

WORKFLOW_GLOBS = [".github/workflows/*.yml", ".github/workflows/*.yaml"]

def check_workflows(root: str) -> list[tuple[str, bool, str]]:
    """CI 工作流必须是**合法 YAML**，否则 GitHub 报「No jobs were run」而整条流水线静默失效。

    真实踩过的坑：步骤名写成 `name: Static checks (ruff: undefined names ...)`，
    值里的 `: `（冒号+空格）被 YAML 当成新键值对，整个文件解析失败。
    装有 PyYAML 时直接解析；没有时退回保守扫描：未加引号的 `name:` 值里不允许出现 `: `。
    """
    import glob

    out: list[tuple[str, bool, str]] = []
    files = sorted({p for g in WORKFLOW_GLOBS for p in glob.glob(os.path.join(root, *g.split("/")))})
    if not files:
        return [("存在 GitHub Actions 工作流", False, "未找到 .github/workflows/*.yml")]

    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None

    for path in files:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        text = _read(path)
        if yaml is not None:
            try:
                doc = yaml.safe_load(text)
                if not isinstance(doc, dict):
                    out.append((f"工作流可解析: {rel}", False, "工作流顶层必须是 YAML 映射（mapping）"))
                    continue
                raw_jobs = doc.get("jobs")
                if raw_jobs is not None and not isinstance(raw_jobs, dict):
                    out.append((f"工作流可解析: {rel}", False, "jobs 字段必须是 YAML 映射"))
                    continue
                jobs = list(raw_jobs or {})
                out.append((
                    f"工作流可解析: {rel}",
                    bool(jobs),
                    f"jobs: {', '.join(str(j) for j in jobs)}" if jobs else "jobs 为空（GitHub 会报 No jobs were run）",
                ))
            except Exception as exc:
                out.append((f"工作流可解析: {rel}", False, f"{type(exc).__name__}: {exc}"))
            continue

        bad = []
        if not text.strip():
            bad.append("工作流文件为空或不是合法 UTF-8 文本")
        elif not re.search(r"(?m)^jobs\s*:", text):
            bad.append("未找到顶格 jobs: 字段（无法在无 PyYAML 环境下确认包含任务）")
        for no, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*(?:-\s+)?name:\s*(.+)$", line)
            if not m:
                continue
            value = m.group(1).strip()
            if not value.startswith(("'", '"')) and ": " in value:
                bad.append(f"第 {no} 行 name 值含未加引号的冒号: {value[:60]}")
        out.append((
            f"工作流可解析: {rel}",
            not bad,
            "；".join(bad) if bad else "未装 PyYAML，已用保守扫描（name 值无未加引号的冒号）",
        ))
    return out

def parse_pyproject_text(text: str) -> dict:
    """不依赖 tomllib 的保守解析：只取 [project] 段里本脚本用得到的四个键。

    为什么需要它：`tomllib` 是 Python 3.11 才进标准库的，而 CI 矩阵里有 3.10；
    自检脚本必须零依赖可用，不能因为解释器版本而失效。
    """
    section = ""
    project: dict = {}
    deps: list[str] = []
    collecting_deps = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line.strip("[]").strip()
            collecting_deps = False
            continue
        if section != "project":
            continue
        if collecting_deps:
            deps.extend(re.findall(r'"([^"]+)"', line))
            if "]" in line:
                collecting_deps = False
            continue
        m = re.match(r"^(\w[\w-]*)\s*=\s*(.+)$", line.strip())
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if key == "dependencies":
            deps.extend(re.findall(r'"([^"]+)"', value))
            if "]" not in value:
                collecting_deps = True
        elif key in ("name", "version", "license"):
            project[key] = value.strip().strip('"').strip("'")
        elif key == "license-files":
            project[key] = re.findall(r'"([^"]+)"', value)
    project["dependencies"] = deps
    return {"project": project}

def load_pyproject(root: str) -> tuple[dict, str]:
    """优先用 tomllib（3.11+），否则退回保守解析。返回 (数据, 解析方式)。"""
    path = os.path.join(root, "pyproject.toml")
    try:
        import tomllib  # type: ignore

        with open(path, "rb") as f:
            return tomllib.load(f), "tomllib"
    except ImportError:
        return parse_pyproject_text(_read(path)), "fallback"
    except Exception as exc:
        raise exc

def check_package(root: str) -> list[tuple[str, bool, str]]:
    out = []
    try:
        data, how = load_pyproject(root)
        project = data.get("project") or {}
        out.append(("pyproject 可解析", True, how))
        out.append(("pyproject 含 name/version", bool(project.get("name") and project.get("version")),
                    f"{project.get('name')} {project.get('version')}"))
        out.append(("运行期零第三方依赖", not (project.get("dependencies") or []),
                    str(project.get("dependencies") or [])))
        out.append(("pyproject 声明许可证", bool(project.get("license") or project.get("license-files")),
                    str(project.get("license") or project.get("license-files"))))
    except Exception as exc:  # TOML 损坏等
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

def check_doc_numbers(root: str) -> list[tuple[str, bool, str]]:
    """现行基线数字与文档一致性（委托 tools/sync_doc_numbers.py 的只读校验）。

    不重算案例（--skip-run 也能跑）；基线是否最新由 CI 里的
    `python tools/sync_doc_numbers.py --check` 重算校验。
    """
    path = os.path.join(root, "tools", "sync_doc_numbers.py")
    if not os.path.isfile(path):
        return [("文档数字与现行基线一致", False, f"缺少 {path}")]
    import importlib.util

    spec = importlib.util.spec_from_file_location("assertboard_sync_doc_numbers", path)
    if spec is None or spec.loader is None:
        return [("文档数字与现行基线一致", False, "无法加载 sync_doc_numbers.py")]
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        checks = module.check_docs(root)
    except Exception as exc:  # 基线 JSON 损坏等
        return [("文档数字与现行基线一致", False, f"{type(exc).__name__}: {exc}")]
    failed = [c for c in checks if not c[1]]
    detail = (
        "；".join(f"{name}（{d}）" for name, _ok, d in failed)
        if failed
        else f"{len(checks)} 项文档数字检查全部与 {module.BASELINE_REL} 一致"
    )
    return [("文档数字与现行基线一致", not failed, detail)]


def collect(root: str, *, run_cases: bool = True) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    checks += check_layout(root)
    checks += check_readme(root)
    checks += check_acceptance_table(root)
    checks += check_workflows(root)
    checks += check_package(root)
    checks += check_doc_numbers(root)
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
