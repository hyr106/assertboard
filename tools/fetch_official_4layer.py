#!/usr/bin/env python3
"""按固定 commit 拉取官方四层板参考工程，并逐文件核对哈希。

为什么需要这个脚本
------------------
`cases/prompt-badge-4layer` 的工程文件**不随本仓库分发**（上游仓库无 LICENSE），
仓库里只归档了验收报告、派生事实与逐文件 SHA-256。评审方要复现取证，
需要一份「拉哪、怎么拉、怎么确认拉对了」的确定性脚本 —— 就是本文件。

用法：

    # 拉取到指定目录并核对哈希
    python tools/fetch_official_4layer.py --dest D:/assertboard-runtime/case4layer

    # 只核对（已经拉过）
    python tools/fetch_official_4layer.py --dest D:/assertboard-runtime/case4layer --verify-only

    # 拉取后打印采集命令
    python tools/fetch_official_4layer.py --dest D:/assertboard-runtime/case4layer --print-collect

纪律：
- 固定 commit，不拉默认分支（默认分支会变，证据就不可复现）；
- 只读：本脚本不修改上游仓库，也不修改本仓库；
- 哈希不一致即失败退出（不得「差不多就继续」）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

REPO = "https://github.com/easyeda/using-easyeda-cli-to-design-pcb-with-ai"
COMMIT = "84560a02a06ae3804fc7fb548f816f890463e947"
UPSTREAM_PATH = "board/rev3-4layer"
PROJECT_NAME = "prompt-badge-4layer"

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
ARCHIVE = os.path.join(REPO_ROOT, "cases", PROJECT_NAME, "runtime", "evidence.json")

# 参与核对的工程源文件后缀（与 assertboard.evidence.runtime 保持一致）
PROJECT_SUFFIXES = (".eprj3", ".esch2", ".epcb2", ".epan2", ".ecfg")


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _run(cmd: list[str], cwd: str | None = None) -> str:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if proc.returncode != 0:
        raise SystemExit(
            f"命令失败（{proc.returncode}）：{' '.join(cmd)}\n{proc.stdout}\n{proc.stderr}"
        )
    return proc.stdout


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def project_files_sha256(project_dir: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for root, _dirs, files in os.walk(project_dir):
        for fn in files:
            if not fn.lower().endswith(PROJECT_SUFFIXES):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, project_dir).replace("\\", "/")
            out[rel] = _sha256(full)
    return dict(sorted(out.items()))


def fetch(dest: str) -> str:
    """把上游工程拉到 `<dest>/prompt-badge-4layer`，返回工程目录。"""
    upstream = os.path.join(dest, "upstream")
    project_dir = os.path.join(dest, PROJECT_NAME)

    if not os.path.isdir(upstream):
        os.makedirs(upstream, exist_ok=True)
        _run(["git", "init", "-q"], cwd=upstream)
        _run(["git", "remote", "add", "origin", REPO], cwd=upstream)
    _run(["git", "fetch", "--depth", "1", "origin", COMMIT], cwd=upstream)
    _run(["git", "checkout", "FETCH_HEAD", "--", UPSTREAM_PATH], cwd=upstream)

    src = os.path.join(upstream, *UPSTREAM_PATH.split("/"))
    if not os.path.isdir(src):
        raise SystemExit(f"上游路径不存在：{src}")

    if os.path.isdir(project_dir):
        shutil.rmtree(project_dir)
    shutil.copytree(src, project_dir)

    # 上游无 LICENSE：这里只做提示，不做判断（是否可用由使用者自行确认）
    lic = [
        fn
        for fn in os.listdir(upstream)
        if fn.upper().startswith("LICENSE") or fn.upper().startswith("COPYING")
    ]
    print(f"上游仓库根目录许可文件：{lic or '（无）'}")
    return project_dir


def verify(project_dir: str) -> int:
    """逐文件核对归档证据里的 SHA-256。返回进程退出码。"""
    if not os.path.isfile(ARCHIVE):
        print(f"找不到归档证据：{ARCHIVE}", file=sys.stderr)
        return 2
    try:
        with open(ARCHIVE, encoding="utf-8-sig") as f:
            ev = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        print(f"归档证据不可读或 JSON 异常：{ARCHIVE} ({exc})", file=sys.stderr)
        return 2

    if not isinstance(ev, dict):
        print("归档证据顶层必须是 JSON 对象", file=sys.stderr)
        return 2
    want = ev.get("project_files")
    if not isinstance(want, dict) or not want:
        print("归档证据里没有有效的 project_files 对象，无法核对", file=sys.stderr)
        return 2

    got = project_files_sha256(project_dir)
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    diff = sorted(k for k in set(want) & set(got) if want[k] != got[k])

    print(f"归档记录 {len(want)} 个文件，本地 {len(got)} 个文件")
    for k in sorted(set(want) & set(got)):
        mark = "OK  " if want[k] == got[k] else "DIFF"
        print(f"  [{mark}] {k}  {got[k][:16]}")
    for k in missing:
        print(f"  [MISS] {k}（归档里有、本地没有）")
    for k in extra:
        print(f"  [EXTRA] {k}（本地有、归档里没有）")

    if diff or missing or extra:
        print(
            "核对失败：本地工程与取证时的工程不是同一份，"
            "归档证据不得用于判定；请按固定 commit 重新拉取",
            file=sys.stderr,
        )
        return 1

    up = ev.get("upstream") or {}
    print(
        "核对通过：本地工程与归档证据取证时的工程逐文件一致"
        f"（上游 {up.get('repo')}@{up.get('commit')}）"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", required=True, help="工作目录（会在其下建 upstream/ 与 prompt-badge-4layer/）")
    ap.add_argument("--verify-only", action="store_true", help="只核对哈希，不拉取")
    ap.add_argument("--print-collect", action="store_true", help="拉取后打印取证命令")
    args = ap.parse_args(argv)

    dest = os.path.abspath(args.dest)
    project_dir = os.path.join(dest, PROJECT_NAME)

    if not args.verify_only:
        project_dir = fetch(dest)
        print(f"已拉取工程到：{project_dir}")

    if not os.path.isdir(project_dir):
        print(f"工程目录不存在：{project_dir}", file=sys.stderr)
        return 2

    code = verify(project_dir)
    if code == 0 and args.print_collect:
        rel = os.path.relpath(REPO_ROOT, os.getcwd()).replace("\\", "/") or "."
        print()
        print("采集运行时证据（在仓库根目录执行）：")
        print(f"  cd {rel}")
        print(
            "  python -m assertboard runtime cases/prompt-badge-4layer "
            f"--project {project_dir.replace(os.sep, '/')}"
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
