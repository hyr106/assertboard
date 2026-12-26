#!/usr/bin/env python3
"""断言类型测试覆盖守护：确认 144 类断言在回归测试里每类都真正求值且 PASS/FAIL 双向覆盖。

实现方式
--------
把 `assertboard.evaluators._EVALUATORS` 里每个求值器包一层记录器，然后在本进程跑
完整 `unittest discover`（排除需要真实 `lceda-pro` 的 test_format_crosscheck）。
只看静态文本会漏判：有的 kind 是通过 `cases/*/assertions.json` 夹具被测试间接求值的。
这里以**求值器真实被调用**为准，并且除纯人工判定的 `manual_confirm` 外，
每类断言都必须至少被测试求值出一次 PASS 与一次 FAIL，防止“只会通过/只会失败”的空断言。

用法：
    PYTHONPATH=src python tools/check_kind_test_coverage.py
退出码：0 = 测试全过且 144 类全部被求值并具备 PASS/FAIL 双向覆盖；1 = 有失败或覆盖缺口。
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
    seen_verdicts: dict[str, set[str]] = {}
    for kind, fn in list(ev._EVALUATORS.items()):
        def _wrap(a, ctx, _fn=fn, _kind=kind):
            seen.add(_kind)
            r = _fn(a, ctx)
            verdict = getattr(r.verdict, "value", r.verdict)
            seen_verdicts.setdefault(_kind, set()).add(str(verdict))
            return r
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
    # manual_confirm 的语义就是“无客观判据、只能人工确认”，它不产生 PASS/FAIL，单独豁免
    missing_verdicts = {
        kind: sorted({"PASS", "FAIL"} - seen_verdicts.get(kind, set()))
        for kind in sorted(all_kinds - {"manual_confirm"})
        if {"PASS", "FAIL"} - seen_verdicts.get(kind, set())
    }
    print(f"断言类型总数: {len(all_kinds)}；回归测试中被求值: {len(all_kinds) - len(missing)}")
    if missing:
        print("以下断言类型在回归测试中从未被求值（缺少测试）:")
        for k in missing:
            print(f"  - {k}")
    if missing_verdicts:
        print("以下断言类型在回归测试中缺少 PASS/FAIL 某一方向（可能是空断言）:")
        for k, vs in missing_verdicts.items():
            print(f"  - {k}: 缺少 {', '.join(vs)}")
    ok = result.wasSuccessful() and not missing and not missing_verdicts
    print("KIND_TEST_COVERAGE_GUARD:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())