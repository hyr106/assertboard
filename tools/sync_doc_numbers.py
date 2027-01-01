#!/usr/bin/env python3
"""现行基线数字的单一来源：生成 docs/baselines/current.json，并校验文档数字不漂移。

为什么要有它
------------
项目里的「断言类数 / 全量测试数 / 各案例 PASS·FAIL·UNVERIFIABLE 计数」散落在
README、验收表、提交说明、目标对齐与赛事合规等十几处。每次改判定口径，手工同步
总会漏掉几处（2026-12-16 一轮就漏了 4 处「946 项全绿」与官方案例的 12/1/2 口径）。
本脚本把「可机械计算的数字」收拢成一份机器生成的基线文件，文档必须与它一致：

    python tools/sync_doc_numbers.py          # 重算基线，写 current.json 并刷新 README 数字块
    python tools/sync_doc_numbers.py --check  # 只校验（不写文件），文档或基线过期即退出 1

校验范围
--------
1. `docs/baselines/current.json` 与仓库实算一致（断言类数 / PCB 断言类数 / 全量测试数 /
   格式校验·定位·交叉验证·交叉验证守护测试数 / 提交检查静态与全量项数 / 全部案例逐项计数）；
2. README 中 `<!-- ASSERTBOARD:BASELINE:BEGIN -->` 标记块与基线逐字一致，且「全仓回归 N 项全绿」、
   「N 类 PCB 断言」、「定位失败不改变判定（N 项测试）」与「三条硬规则 + N 项测试（A + B）」
   与基线一致；
3. 四份「当前状态」文档（提交说明 / 项目简述 / 目标对齐 / 赛事合规）里的
   `N 项全绿` 必须等于基线测试数；目标对齐中的提交检查项数、项目简述中的
   格式校验测试数也必须与基线一致。

历史记录（`docs/practice-log.md`、README 里带日期的流水条目、`docs/crosscheck-runs/`
归档）不在校验范围——历史条目保留当时的数字，不随现行基线改写。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import tempfile
from pathlib import Path

BASELINE_REL = "docs/baselines/current.json"
BEGIN = "<!-- ASSERTBOARD:BASELINE:BEGIN -->"
END = "<!-- ASSERTBOARD:BASELINE:END -->"
SNAPSHOT_DOCS = [
    "docs/submission-intro.md",
    "docs/project-brief.md",
    "docs/goal-alignment.md",
    "docs/contest-compliance.md",
]


def compute_baseline(root: str) -> dict:
    """实算现行基线：断言类数、全量测试数（含跳过项）、每个案例的逐项计数与退出码。"""
    root = os.path.abspath(root)
    src = os.path.join(root, "src")
    for p in (src, root):
        if p not in sys.path:
            sys.path.insert(0, p)
    from assertboard.engine import run_case
    from assertboard.evaluators import available_kinds

    kinds = available_kinds()
    cases = []
    for path in sorted(glob.glob(os.path.join(root, "cases", "*", "assertions.json"))):
        case_dir = os.path.dirname(path)
        s = run_case(case_dir).summary
        cases.append(
            {
                "name": os.path.basename(case_dir),
                "total": int(s["total"]),
                "pass": int(s["pass"]),
                "fail": int(s["fail"]),
                "unverifiable": int(s["unverifiable"]),
                "error": int(s["error"]),
                "exit_code": 1 if (s["fail"] or s["error"]) else 0,
            }
        )

    import unittest

    cwd = os.getcwd()
    os.chdir(root)
    try:
        suite = unittest.defaultTestLoader.discover(
            os.path.join(root, "tests"), pattern="test_*.py"
        )
        format_suite = unittest.defaultTestLoader.discover(
            os.path.join(root, "tests"), pattern="test_format_crosscheck.py"
        )
        location_suite = unittest.defaultTestLoader.discover(
            os.path.join(root, "tests"), pattern="test_location.py"
        )
        crosscheck_suite = unittest.defaultTestLoader.discover(
            os.path.join(root, "tests"), pattern="test_crosscheck.py"
        )
        crosscheck_guard_suite = unittest.defaultTestLoader.discover(
            os.path.join(root, "tests"), pattern="test_crosscheck_guard.py"
        )
    finally:
        os.chdir(cwd)

    tools_dir = os.path.join(root, "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import check_submission

    submission_static = len(check_submission.collect(root, run_cases=False))
    submission_full = submission_static + len(cases)
    return {
        "schema": 1,
        "kinds": len(kinds),
        "pcb_kinds": sum(1 for k in kinds if k.startswith("pcb_")),
        "tests": int(suite.countTestCases()),
        "format_tests": int(format_suite.countTestCases()),
        "location_tests": int(location_suite.countTestCases()),
        "crosscheck_tests": int(crosscheck_suite.countTestCases()),
        "crosscheck_guard_tests": int(crosscheck_guard_suite.countTestCases()),
        "submission_static": submission_static,
        "submission_full": submission_full,
        "cases": cases,
    }


CASE_TABLE_HEADER = "| 案例 | 条数 | PASS | FAIL | UNVERIFIABLE |\n|---|---|---|---|---|\n"
_CASE_TABLE_RE = re.compile(
    r"\| 案例 \| 条数 \| PASS \| FAIL \| UNVERIFIABLE \|\n\|[^\n]*\|\n(?:\|[^\n]*\|\n)*\|[^\n]*\|"
)


def render_case_table(baseline: dict) -> str:
    rows = [
        f"| {c['name']} | {c['total']} | {c['pass']} | {c['fail']} | {c['unverifiable']} |"
        for c in baseline["cases"]
    ]
    return CASE_TABLE_HEADER + "\n".join(rows)


def update_compliance_table(text: str, baseline: dict) -> str:
    """刷新赛事合规对照里的「案例实跑输出」表；没有这张表时原样返回。"""
    return _CASE_TABLE_RE.sub(lambda _m: render_case_table(baseline), text, count=1)


def render_block(baseline: dict) -> str:
    lines = [
        BEGIN,
        "| 断言类型 | 全量测试 | 可运行案例 |",
        "|---|---:|---:|",
        f"| {baseline['kinds']} 类 | {baseline['tests']} 项 | {len(baseline['cases'])} 个 |",
        "",
        "| 案例 | 断言数 | PASS | FAIL | UNVERIFIABLE | ERROR | 退出码 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for c in baseline["cases"]:
        lines.append(
            f"| `{c['name']}` | {c['total']} | {c['pass']} | {c['fail']} | "
            f"{c['unverifiable']} | {c['error']} | {c['exit_code']} |"
        )
    lines.append(END)
    return "\n".join(lines)


def _write_text_atomic(path: Path, text: str) -> None:
    """原子写入文档/台账文件：失败时保留旧文件并清理临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_name, existing_mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _write_text(path: str, text: str) -> None:
    _write_text_atomic(Path(path), text)


def update_readme_block(readme: str, block: str) -> str | None:
    """把 README 里标记块替换为 block；没有标记返回 None。"""
    pattern = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
    if not pattern.search(readme):
        return None
    return pattern.sub(lambda _m: block, readme, count=1)


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def load_baseline(root: str) -> tuple[dict | None, str]:
    path = os.path.join(root, *BASELINE_REL.split("/"))
    text = _read(path)
    if not text:
        return None, f"缺少或不可读: {BASELINE_REL}"
    try:
        data = json.loads(text, object_pairs_hook=_unique_json_fields)
    except (ValueError, RecursionError) as exc:
        return None, f"JSON 损坏: {exc}"
    if not isinstance(data, dict):
        return None, "JSON 顶层必须是对象"
    return data, BASELINE_REL


def check_docs(root: str, baseline: dict | None = None) -> list[tuple[str, bool, str]]:
    """只读校验：文档里的现行数字必须与基线一致（不重算，供 check_submission 复用）。"""
    root = os.path.abspath(root)
    out: list[tuple[str, bool, str]] = []
    if baseline is None:
        baseline, detail = load_baseline(root)
        if baseline is None:
            return [("文档数字与现行基线一致", False, detail)]

    readme = _read(os.path.join(root, "README.md"))
    block = render_block(baseline)
    m = re.search(re.escape(BEGIN) + r"(.*?)" + re.escape(END), readme, re.S)
    if not m:
        out.append(("README 含自动基线块", False, f"未找到 {BEGIN} … {END}"))
    else:
        current = m.group(0)
        out.append(("README 基线块与 current.json 一致", current.strip() == block.strip(),
                    "一致" if current.strip() == block.strip() else "README 基线块已过期，请运行 tools/sync_doc_numbers.py"))

    needle = f"{baseline['kinds']} 类断言"
    out.append(("README 断言类数与基线一致", needle in readme, needle))

    m = re.search(r"全仓回归\s*\*\*(\d+)\s*项全绿\*\*", readme)
    expect_tests = int(baseline["tests"])
    if not m:
        out.append(("README 全仓回归测试数与基线一致", False, "未找到「全仓回归 **N 项全绿**」"))
    else:
        got = int(m.group(1))
        out.append((
            "README 全仓回归测试数与基线一致",
            got == expect_tests,
            f"{got} vs 基线 {expect_tests}",
        ))

    m = re.search(r"(\d+)\s*类 PCB 断言", readme)
    expect_pcb = int(baseline["pcb_kinds"])
    if not m:
        out.append(("README PCB 断言类数与基线一致", False, "未找到「N 类 PCB 断言」"))
    else:
        got = int(m.group(1))
        out.append((
            "README PCB 断言类数与基线一致",
            got == expect_pcb,
            f"{got} vs 基线 {expect_pcb}",
        ))

    m = re.search(r"定位失败不改变判定（(\d+)\s*项测试）", readme)
    expect_loc = int(baseline["location_tests"])
    if not m:
        out.append(("README 定位测试数与基线一致", False, "未找到「定位失败不改变判定（N 项测试）」"))
    else:
        got = int(m.group(1))
        out.append((
            "README 定位测试数与基线一致",
            got == expect_loc,
            f"{got} vs 基线 {expect_loc}",
        ))

    m = re.search(r"三条硬规则 \+ (\d+)\s*项测试（(\d+)\s*\+\s*(\d+)）", readme)
    expect_cc = int(baseline["crosscheck_tests"])
    expect_guard = int(baseline["crosscheck_guard_tests"])
    if not m:
        out.append(("README 交叉验证测试数与基线一致", False,
                    "未找到「三条硬规则 + N 项测试（A + B）」"))
    else:
        got_total, got_core, got_guard = (int(m.group(i)) for i in (1, 2, 3))
        ok = (
            got_total == expect_cc + expect_guard
            and got_core == expect_cc
            and got_guard == expect_guard
        )
        out.append((
            "README 交叉验证测试数与基线一致",
            ok,
            f"{got_total}（{got_core} + {got_guard}） vs 基线 "
            f"{expect_cc + expect_guard}（{expect_cc} + {expect_guard}）",
        ))

    for rel in SNAPSHOT_DOCS:
        text = _read(os.path.join(root, *rel.split("/")))
        if not text:
            out.append((f"{rel} 测试数与基线一致", False, "文件不存在"))
            continue
        nums = sorted({int(n) for n in re.findall(r"(\d+)\s*项全绿", text)})
        expect = int(baseline["tests"])
        if not nums:
            out.append((f"{rel} 测试数与基线一致", False, "未找到「N 项全绿」"))
        else:
            ok = nums == [expect]
            out.append((f"{rel} 测试数与基线一致", ok,
                        f"{nums} vs 基线 {expect}" if not ok else f"{expect} 项全绿"))

        if rel.endswith("goal-alignment.md"):
            sm = re.search(r"静态\s*\*\*(\d+)/\d+\*\*、全量\s*\*\*(\d+)/\d+\*\*", text)
            if not sm:
                out.append(("目标对齐提交检查项数与基线一致", False,
                            "未找到「静态 **N/N**、全量 **M/M**」"))
            else:
                got_static, got_full = int(sm.group(1)), int(sm.group(2))
                ok = got_static == int(baseline["submission_static"]) and got_full == int(
                    baseline["submission_full"]
                )
                out.append((
                    "目标对齐提交检查项数与基线一致",
                    ok,
                    f"静态 {got_static}/{got_static}、全量 {got_full}/{got_full} vs 基线 "
                    f"静态 {baseline['submission_static']}/{baseline['submission_static']}、全量 "
                    f"{baseline['submission_full']}/{baseline['submission_full']}"
                    if not ok else
                    f"静态 {got_static}/{got_static}、全量 {got_full}/{got_full}",
                ))

        if rel.endswith("project-brief.md"):
            fm = re.search(r"format validate`?（(\d+)/(\d+)\s*测试）", text)
            if not fm:
                out.append(("项目简述格式校验测试数与基线一致", False,
                            "未找到「format validate（N/N 测试）」"))
            else:
                got_num, got_den = int(fm.group(1)), int(fm.group(2))
                expect_fmt = int(baseline["format_tests"])
                ok = got_num == expect_fmt and got_den == expect_fmt
                out.append((
                    "项目简述格式校验测试数与基线一致",
                    ok,
                    f"{got_num}/{got_den} vs 基线 {expect_fmt}/{expect_fmt}" if not ok
                    else f"{expect_fmt}/{expect_fmt}",
                ))

        if rel.endswith("contest-compliance.md"):
            m = _CASE_TABLE_RE.search(text)
            if not m:
                out.append(("赛事合规对照案例表与基线一致", False, "未找到「案例实跑输出」表"))
            else:
                want = render_case_table(baseline).rstrip("\n")
                ok = m.group(0).rstrip("\n") == want
                out.append(("赛事合规对照案例表与基线一致", ok,
                            "一致" if ok else "表格已过期，请运行 tools/sync_doc_numbers.py"))
    return out


def check_all(root: str) -> tuple[dict, list[tuple[str, bool, str]]]:
    """重算基线并校验：基线文件是否最新 + 文档一致性。"""
    root = os.path.abspath(root)
    computed = compute_baseline(root)
    stored, detail = load_baseline(root)
    out: list[tuple[str, bool, str]] = []
    if stored is None:
        out.append((f"{BASELINE_REL} 存在且可读", False, detail))
    else:
        # 不比较整份 JSON 的键序，只比较实算字段
        same = (
            stored.get("kinds") == computed["kinds"]
            and stored.get("pcb_kinds") == computed["pcb_kinds"]
            and stored.get("tests") == computed["tests"]
            and stored.get("format_tests") == computed["format_tests"]
            and stored.get("location_tests") == computed["location_tests"]
            and stored.get("crosscheck_tests") == computed["crosscheck_tests"]
            and stored.get("crosscheck_guard_tests") == computed["crosscheck_guard_tests"]
            and stored.get("submission_static") == computed["submission_static"]
            and stored.get("submission_full") == computed["submission_full"]
            and stored.get("cases") == computed["cases"]
        )
        out.append((f"{BASELINE_REL} 与仓库实算一致", same,
                    "一致" if same else f"过期：实算 kinds={computed['kinds']} tests={computed['tests']}；"
                                         f"文件 kinds={stored.get('kinds')} tests={stored.get('tests')}"))
    out += check_docs(root, computed)
    return computed, out


def sync(root: str) -> dict:
    root = os.path.abspath(root)
    baseline = compute_baseline(root)
    payload = json.dumps(baseline, ensure_ascii=False, indent=2) + "\n"
    _write_text(os.path.join(root, *BASELINE_REL.split("/")), payload)

    readme_path = os.path.join(root, "README.md")
    readme = _read(readme_path)
    block = render_block(baseline)
    updated = update_readme_block(readme, block)
    if updated is not None:
        updated = re.sub(
            r"(全仓回归\s*\*\*)\d+(\s*项全绿\*\*)",
            lambda m: f"{m.group(1)}{baseline['tests']}{m.group(2)}",
            updated,
        )
        updated = re.sub(
            r"\d+(\s*类 PCB 断言)",
            lambda m: f"{baseline['pcb_kinds']}{m.group(1)}",
            updated,
        )
        updated = re.sub(
            r"(定位失败不改变判定（)\d+(\s*项测试）)",
            lambda m: f"{m.group(1)}{baseline['location_tests']}{m.group(2)}",
            updated,
        )
        updated = re.sub(
            r"(三条硬规则 \+ )\d+(\s*项测试（)\d+(\s*\+\s*)\d+(）)",
            lambda m: (
                f"{m.group(1)}{baseline['crosscheck_tests'] + baseline['crosscheck_guard_tests']}"
                f"{m.group(2)}{baseline['crosscheck_tests']}{m.group(3)}"
                f"{baseline['crosscheck_guard_tests']}{m.group(4)}"
            ),
            updated,
        )
    if updated is not None and updated != readme:
        _write_text(readme_path, updated)

    # 四份「当前状态」文档里的 N 项全绿 自动对齐（README 中的历史条目不动）
    for rel in SNAPSHOT_DOCS:
        path = os.path.join(root, *rel.split("/"))
        text = _read(path)
        if not text:
            continue
        fixed = re.sub(r"\d+(\s*项全绿)", lambda m: f"{baseline['tests']}{m.group(1)}", text)
        if rel.endswith("goal-alignment.md"):
            if re.search(r"静态\s*\*\*\d+/\d+\*\*、全量\s*\*\*\d+/\d+\*\*", fixed):
                fixed = re.sub(
                    r"静态\s*\*\*\d+/\d+\*\*、全量\s*\*\*\d+/\d+\*\*",
                    f"静态 **{baseline['submission_static']}/{baseline['submission_static']}**、"
                    f"全量 **{baseline['submission_full']}/{baseline['submission_full']}**",
                    fixed,
                )
        if rel.endswith("project-brief.md"):
            if re.search(r"format validate`?（\d+/\d+\s*测试）", fixed):
                fmt = baseline["format_tests"]
                fixed = re.sub(
                    r"format validate(`?)（\d+/\d+\s*测试）",
                    lambda m, _fmt=fmt: f"format validate{m.group(1)}（{_fmt}/{_fmt} 测试）",
                    fixed,
                )
        if rel.endswith("contest-compliance.md"):
            fixed = update_compliance_table(fixed, baseline)
        if fixed != text:
            _write_text(path, fixed)
    return baseline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AssertBoard 现行基线数字生成与文档校验")
    parser.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    parser.add_argument("--check", action="store_true", help="只校验不写文件；不一致退出码 1")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)

    if args.check:
        _computed, checks = check_all(root)
        failed = [c for c in checks if not c[1]]
        for name, ok, detail in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        print()
        print(f"合计 {len(checks)} 项：通过 {len(checks) - len(failed)}，未通过 {len(failed)}")
        return 0 if not failed else 1

    baseline = sync(root)
    print(f"已写入 {BASELINE_REL}：kinds={baseline['kinds']}, tests={baseline['tests']}, "
          f"cases={len(baseline['cases'])}")
    for c in baseline["cases"]:
        print(f"  {c['name']}: {c['total']} = {c['pass']} PASS / {c['fail']} FAIL / "
              f"{c['unverifiable']} UNVERIFIABLE" + (f" / {c['error']} ERROR" if c["error"] else "") +
              f", exit={c['exit_code']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())