"""模块洁净度与取证诊断测试。

锁住两类曾经真实出现过的问题：

1. `llm/prompt.py` 中「意图路由表 + recommend_kinds_for_intent + format_recommended_kinds_hint」
   被整段复制了两遍，后一份定义静默覆盖前一份。两份内容当时一致，但任何一次只改一份的
   修改都会被悄悄丢掉。本测试禁止任何模块出现重名的顶层函数定义。
2. PCB 文件解析失败时，PCB 类断言只报「PCB 文件无法解析: <路径>」，不带失败原因，
   用户无法区分「路径写错」「文件损坏」「版本不兼容」。本测试要求诊断里带原始异常。
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
sys.path.insert(0, SRC)

from assertboard.assertion import Verdict  # noqa: E402
from assertboard.engine import run_case  # noqa: E402

CASE4 = os.path.join(HERE, "..", "cases", "ldo-3v3-min")

class TestNoDuplicateTopLevelDefinitions(unittest.TestCase):
    """同一模块内不得出现重名顶层函数：后一份会静默覆盖前一份。"""

    def test_no_duplicate_function_names(self):
        duplicates = {}
        package = os.path.join(SRC, "assertboard")
        for root, _dirs, files in os.walk(package):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(root, name)
                with open(path, encoding="utf-8") as f:
                    tree = ast.parse(f.read(), filename=path)
                seen: dict[str, int] = {}
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        seen[node.name] = seen.get(node.name, 0) + 1
                    elif isinstance(node, ast.Assign):
                        for target in node.targets:
                            if isinstance(target, ast.Name):
                                seen[target.id] = seen.get(target.id, 0) + 1
                repeated = sorted(k for k, v in seen.items() if v > 1)
                if repeated:
                    duplicates[os.path.relpath(path, SRC)] = repeated
        self.assertEqual(duplicates, {}, f"存在重名顶层函数定义: {duplicates}")

class TestCorruptPcbDiagnostics(unittest.TestCase):
    """PCB 文件损坏：判定降级为 UNVERIFIABLE，但必须写明失败原因。"""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="assertboard-test-corrupt-pcb-")
        case = os.path.join(cls.work, "case")
        os.makedirs(case)
        with open(os.path.join(CASE4, "assertions.json"), encoding="utf-8") as f:
            data = json.load(f)

        broken = os.path.join(case, "PCB1.epcb2")
        with open(broken, "w", encoding="utf-8") as f:
            f.write('{"docType":"PCB","head":')  # 截断的 JSON

        proj = data["project"]
        proj["netlist"] = os.path.join(CASE4, "export", "ldo-3v3-min-netlist.net")
        proj["export_dir"] = os.path.join(CASE4, "export")
        proj["pcb"] = broken
        proj["sch_dir"] = os.path.join(CASE4, "sch", "Schematic1")
        data["project"] = proj

        with open(os.path.join(case, "assertions.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        cls.report = run_case(case)
        cls.by_id = {r.assertion_id: r for r in cls.report.results}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_pcb_assertion_is_unverifiable(self):
        self.assertEqual(self.by_id["D2-0"].verdict, Verdict.UNVERIFIABLE)

    def test_reason_contains_original_error(self):
        note = self.by_id["D2-0"].note or ""
        self.assertIn("PCB 文件无法解析", note)
        # 原始异常类型必须透出，否则用户无法区分「路径错」与「文件坏」
        self.assertRegex(note, r"JSONDecodeError|ValueError|UnicodeDecodeError")

class TestMissingPcbDiagnostics(unittest.TestCase):
    """PCB 路径不存在：与「解析失败」分开说明。"""

    def test_missing_pcb_file_is_reported(self):
        from assertboard.engine import load_assertions
        from assertboard.evaluators import Context, evaluate

        with tempfile.TemporaryDirectory(prefix="assertboard-test-missing-pcb-") as work:
            ctx = Context(
                case_dir=CASE4,
                netlist_path=os.path.join(CASE4, "export", "ldo-3v3-min-netlist.net"),
                export_dir=os.path.join(CASE4, "export"),
                pcb_path=os.path.join(work, "不存在.epcb2"),
            )
            _meta, assertions = load_assertions(os.path.join(CASE4, "assertions.json"))
            target = next(a for a in assertions if a.id == "D2-0")
            result = evaluate(target, ctx)
        self.assertEqual(result.verdict, Verdict.UNVERIFIABLE)
        self.assertIn("文件不存在", result.note or "")

if __name__ == "__main__":
    unittest.main()
