"""演示视频素材包：把每个镜头要展示的命令**实跑一遍**并落盘。

用途：
1. 录制前核对——脚本第 5 节「事实核对表」里的每个数字都能在素材里找到出处；
2. 录制与成片——确保视频里展示的每一行输出都来自仓库当前版本的真实执行；
3. 评审复现——素材里的命令与退出码就是 README 写的复现命令。

只跑只读命令：不改案例工程、不写回 EDA、不调用外部模型。

用法（仓库根目录）：

    PYTHONPATH=src python tools/prepare_demo_materials.py
    PYTHONPATH=src python tools/prepare_demo_materials.py --only shot02
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "docs", "demo-video", "materials")

# (编号, 镜头, 标题, argv, 期望退出码)
COMMANDS: list[tuple[str, str, str, list[str], int]] = [
    ("shot02-kinds", "2", "120 类断言", ["-m", "assertboard", "kinds"], 0),
    (
        "shot02-case1",
        "2",
        "案例 1 验收（53 = 37 / 9 / 7，退出码 1）",
        ["-m", "assertboard", "run", "cases/breath-led"],
        1,
    ),
    (
        "shot04-case4",
        "4",
        "案例 4 验收（53 = 49 / 0 / 4，退出码 0）",
        ["-m", "assertboard", "run", "cases/ldo-3v3-min"],
        0,
    ),
    (
        "shot04-case5",
        "4",
        "案例 5 官方教程四层板验收（21 = 17 / 2 / 2，退出码 1）",
        ["-m", "assertboard", "run", "cases/prompt-badge-4layer"],
        1,
    ),
    (
        "shot04-upstream",
        "4",
        "上游画板 Agent 交接案例验收（8 = 5 / 3 / 0，退出码 1）",
        ["-m", "assertboard", "run", "cases/upstream-rc-filter"],
        1,
    ),
    (
        "shot06-inject-case1",
        "6",
        "案例 1 缺陷注入（13/13 检出、对照组零误报）",
        ["-m", "assertboard", "inject", "cases/breath-led"],
        0,
    ),
    (
        "shot08-repair",
        "8",
        "修复提案（3 条 mechanical + 6 条 needs_design；有提案时退出码 1）",
        ["-m", "assertboard", "repair", "cases/breath-led"],
        1,
    ),
    (
        "shot08-repair-regress",
        "8",
        "回归验证（只改网表属性 → 新增 B1-15c 与 B1-27，退出码 3）",
        ["-m", "assertboard", "repair", "cases/breath-led", "--regress"],
        3,
    ),
    (
        "shot08-repair-gate-deny",
        "8",
        "人工确认 Source API 门禁（缺确认人直接拒绝，退出码 2）",
        ["-m", "assertboard", "repair", "cases/breath-led", "--apply-confirmed", "--confirm-proposal", "B1-3"],
        2,
    ),
    (
        "shot08-repair-gate-regress",
        "8",
        "人工确认 B1-3 在副本回归（触发 B1-27 未重新选型，退出码 3）",
        [
            "-m", "assertboard", "repair", "cases/breath-led",
            "--apply-confirmed", "--confirm-proposal", "B1-3", "--confirmed-by", "engineer-demo",
        ],
        3,
    ),
    (
        "verify-tests",
        "9",
        "全量测试（949 项零依赖单元测试与真实 CLI 格式交叉验证）",
        ["-m", "unittest", "discover", "-s", "tests", "-q"],
        0,
    ),
]


def _fmt(argv: list[str]) -> str:
    return "PYTHONPATH=src python " + " ".join(shlex.quote(a) for a in argv)


def run_one(slug: str, shot: str, title: str, argv: list[str], expect: int) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    started = time.time()
    proc = subprocess.run(
        [sys.executable, *argv],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    elapsed = time.time() - started
    out = proc.stdout or ""
    err = proc.stderr or ""
    path = os.path.join(OUT_DIR, f"{slug}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# 镜头 {shot} · {title}\n\n")
        f.write(f"命令：`{_fmt(argv)}`\n\n")
        f.write(f"退出码：{proc.returncode}（脚本期望 {expect}）\n\n")
        f.write(f"耗时：{elapsed:.1f}s\n\n")
        f.write("> 本文件由 `tools/prepare_demo_materials.py` 实跑生成，只读命令，未改动工程。\n\n")
        f.write("## stdout\n\n```\n")
        f.write(out.rstrip() + "\n")
        f.write("```\n\n")
        if err.strip():
            f.write("## stderr\n\n```\n")
            f.write(err.rstrip() + "\n")
            f.write("```\n")
    return {
        "slug": slug,
        "shot": shot,
        "title": title,
        "exit": proc.returncode,
        "expect": expect,
        "ok": proc.returncode == expect,
        "seconds": elapsed,
        "path": path,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="生成演示视频素材包（实跑只读命令）")
    ap.add_argument("--only", help="只跑编号包含该子串的条目")
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    results = []
    for slug, shot, title, argv, expect in COMMANDS:
        if args.only and args.only not in slug:
            continue
        r = run_one(slug, shot, title, argv, expect)
        results.append(r)
        flag = "OK " if r["ok"] else "!! "
        print(f"{flag}{slug}: 退出码 {r['exit']}（期望 {r['expect']}），{r['seconds']:.1f}s")

    bad = [r for r in results if not r["ok"]]
    print(f"\n共 {len(results)} 条，{len(results) - len(bad)} 条与期望退出码一致。")
    if bad:
        print("与期望不一致（录制前必须先查清原因）：")
        for r in bad:
            print(f"  - {r['slug']}: 实际 {r['exit']}，期望 {r['expect']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
