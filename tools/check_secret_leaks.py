"""GitHub Actions 密钥泄露守卫（纯本地扫描，绝不发起网络调用）。

历史教训：早期 ``ci.yml`` 内联 ``sk-[A-Za-z0-9]{16,}`` 正则对全仓无差别扫描，
而 ``tests/`` 中用于验证日志/报告脱敏逻辑的固定合成假密钥字面量也匹配该正则，
导致 ``main`` 每次 push 的 ``verify(3.10)`` / ``verify(3.12)`` 都在最后一步失败。

约束：
1. 优先扫描 ``git ls-files --cached --others --exclude-standard``（跟踪文件 + 未忽略的新文件），
   无 git 环境退回目录遍历（跳过 ``.git`` / ``__pycache__``）；
2. 仅豁免 ``tests/`` 目录内的固定合成样例 ``ALLOWED_TEST_DUMMIES``；同一字面量若出现在
   ``src/``、``tools/``、``docs/`` 或其他任何位置仍然判为泄露；
3. 命中疑似密钥时日志只输出 ``文件:行号`` 与脱敏预览，绝不把完整密钥写进 CI 日志。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Iterable

# 与 assertboard.llm.provider.redact_secrets 对齐：覆盖经典 sk- 密钥、带 - / _ 的混合密钥
# （如 sk-proj-...）、Gemini AIza... 密钥，以及三段式 JWT 形态凭证。
PATTERN = re.compile(
    r"(?:\bsk-[A-Za-z0-9_-]{16,}|\bAIza[0-9A-Za-z_-]{30,}\b"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)

def _dummy(body: str) -> str:
    # 拆开拼接，避免本文件自身的白名单定义被行级正则当成泄露样例
    return "sk-" + body


def _parts(*chunks: str) -> str:
    # 分段拼接非 sk- 前缀的测试假样例，避免本文件自身被 PATTERN 命中
    return "".join(chunks)


# tests/ 中专门构造的脱敏测试假密钥（均为可辨识的合成序列，非任何真实凭证）
ALLOWED_TEST_DUMMIES: frozenset[str] = frozenset(
    [
        _dummy(b)
        for b in (
            "11112222333344445555",
            "1234567890abcdef1234567890",
            "1234567890abcdefghijkl",
            "99887766554433221100",
            "abcdef1234567890abcdef1234567890",
            "abcdef1234567890ghijkl",
            "jsonsecret1234567890",
            "liveABCDEFGH12345678abcdef",
            "PREFLIGHT-SECRET-9876543210",
            "SHOULD-NEVER-APPEAR-IN-DOCTOR-OUTPUT-1234567890",
            "TOPSECRET-BASE-URL-CHECK-1234567890",
            "TOPSECRET-GENERIC-KEY-1234567890",
            "TOPSECRET-NEVER-LEAK-9876543210",
            "WRAP-LEAK-KEY-123456",
            "cleaned-key-1234567890",
            "generic-shared-key-999",
            "offline-secret-key-111",
            "offline-secret-key-222",
            "real-key-12345678",
            "test-secret-1234567890",
            "timeout-test-key-12345678",
        )
    ]
    + [
        _parts("AIza", "SyABCDEFGHIJKLMNOPQRSTUVWXYZ123456789"),
    ]
)

_SKIP_DIRS = frozenset({
    ".git", "__pycache__", ".venv", "venv", "node_modules",
    ".pytest_cache", ".mypy_cache", ".ruff_cache",
})
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def iter_files(root: str) -> list[str]:
    """返回待扫描文件的绝对路径列表（排序去重）。"""
    root_abs = os.path.abspath(root)
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root_abs,
            capture_output=True,
            timeout=30,
        )
        if proc.returncode == 0 and os.path.isdir(os.path.join(root_abs, ".git")):
            names = proc.stdout.decode("utf-8", errors="replace").split("\x00")
            paths = [
                os.path.join(root_abs, n)
                for n in names
                if n and os.path.isfile(os.path.join(root_abs, n))
            ]
            return sorted(set(paths))
    except (OSError, subprocess.SubprocessError):
        pass

    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root_abs):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for fn in sorted(filenames):
            out.append(os.path.join(dirpath, fn))
    return out


def find_leaks(root: str) -> list[tuple[str, int, str]]:
    """扫描 ``root``，返回 ``[(相对路径, 行号, 脱敏预览), ...]``。"""
    root_abs = os.path.abspath(root)
    leaks: list[tuple[str, int, str]] = []
    for path in iter_files(root_abs):
        try:
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
        in_tests = rel.startswith("tests/")
        for lineno, line in enumerate(text.splitlines(), 1):
            seen_tokens: set[str] = set()
            for m in PATTERN.finditer(line):
                tok = m.group(0)
                if tok in seen_tokens:
                    continue
                seen_tokens.add(tok)
                if in_tests and tok in ALLOWED_TEST_DUMMIES:
                    continue
                preview = f"{tok[:6]}***{tok[-4:]}" if len(tok) >= 10 else "***"
                leaks.append((rel, lineno, preview))
    return leaks


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描仓库中的疑似泄露 API 密钥")
    parser.add_argument("--root", default=REPO_ROOT, help="待扫描的仓库根目录")
    args = parser.parse_args(list(argv) if argv is not None else None)

    leaks = find_leaks(args.root)
    if leaks:
        print("Leaked API keys detected:", file=sys.stderr)
        for rel, lineno, preview in leaks:
            print(f"  {rel}:{lineno}: {preview}", file=sys.stderr)
        return 1
    print("ZERO_SECRET_KEYS_FOUND")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
