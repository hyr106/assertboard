#!/usr/bin/env python3
"""断言类型测试覆盖守护：确认 120 类断言在回归测试里每一类都至少被真正求值过一次。

实现方式
--------
把 `assertboard.evaluators._EVALUATORS` 里每个求值器包一层记录器，然后在本进程跑
完整 `unittest discover`（排除需要真实 `lceda-pro` 的 test_format_crosscheck）。
只看静态文本会漏判：有的 kind 是通过 `cases/*/assertions.json` 夹具被测试间接求值的。
这里以**求值器真实被调用**为准。

用法：
    PYTHONPATH=src python tools/check_kind_test_coverage.py
退出码：0 = 测试全过且 120 类全部被求值过；1 = 有测试失败或有 kind 从未被测试求值。
"""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def main() -> int:
    src = os.path.join(ROOT, "src")
    for p in (src, ROOT):
        if p not in sys.path:
            sys.path.insert(0, p)
    import assertboard.evaluators as ev

    seen: set[str] = set()
    for kind, fn in list(ev._EVALUATORS.items()):
        def _wrap(a, ctx, _fn=fn, _kind=kind):
            seen.add(_kind)
            return _fn(a, ctx)
        ev._EVALUATORS[kind] = _wrap

    os.chdir(ROOT)
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), pattern="test_*.py")
    # 与 CI 回归一致：真实 lceda-pro 交叉验证另由本机环境覆盖，不混入离线计数
    filtered = unittest.TestSuite()

    def _add(test):
        if "TestFormatCrosscheck" in type(test).__name__:
            return
        if isinstance(test, unittest.TestSuite):
            for t in test:
                _add(t)
        else:
            filtered.addTest(test)

    _add(suite)
    result = unittest.TextTestRunner(verbosity=0).run(filtered)

    all_kinds = set(ev._EVALUATORS)
    missing = sorted(all_kinds - seen)
    print(f"断言类型总数: {len(all_kinds)}；回归测试中被求值: {len(all_kinds) - len(missing)}")
    if missing:
        print("以下断言类型在回归测试中从未被求值（缺少测试）:")
        for k in missing:
            print(f"  - {k}")
    ok = result.wasSuccessful() and not missing
    print("KIND_TEST_COVERAGE_GUARD:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())