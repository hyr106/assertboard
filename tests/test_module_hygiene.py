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
import subprocess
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

        # 批次 BR：pyproject 声明 requires-python >= 3.9，而 CI 只跑 3.10/3.12。未启用
        # `from __future__ import annotations` 的模块若在注解里写 `X | Y`（PEP 604），
        # 3.9 导入即 TypeError（nominal.py 曾漏 future 导入，导入 assertboard 时整包崩溃）。
        # 锁住：全部模块可按 3.9 语法解析，且无 future 导入的模块不得出现运行期联合类型写法。
        compat_issues: list[str] = []
        for root, _dirs, files in os.walk(package):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(root, name)
                rel = os.path.relpath(path, SRC)
                with open(path, encoding="utf-8") as f:
                    source = f.read()
                try:
                    tree = ast.parse(source, filename=path, feature_version=(3, 9))
                except SyntaxError as exc:
                    compat_issues.append(f"{rel}: 不兼容 3.9 语法（第 {exc.lineno} 行）: {exc.msg}")
                    continue
                future_annotations = any(
                    isinstance(node, ast.ImportFrom) and node.module == "__future__"
                    and any(alias.name == "annotations" for alias in node.names)
                    for node in tree.body
                )
                if future_annotations:
                    continue
                annotations: list[ast.expr] = []
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args = node.args
                        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
                            if arg.annotation is not None:
                                annotations.append(arg.annotation)
                        for arg in (args.vararg, args.kwarg):
                            if arg is not None and arg.annotation is not None:
                                annotations.append(arg.annotation)
                        if node.returns is not None:
                            annotations.append(node.returns)
                    elif isinstance(node, ast.AnnAssign):
                        annotations.append(node.annotation)
                for ann in annotations:
                    if any(isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr) for sub in ast.walk(ann)):
                        compat_issues.append(
                            f"{rel}: 无 future annotations 却在注解中使用 `|` 联合类型（{ast.unparse(ann)}）"
                        )
        self.assertEqual(compat_issues, [], f"存在 Python 3.9 兼容性问题: {compat_issues}")

        # 补丁窗口内首次惰性导入模块级 `from ... import ...` 消费者会把补丁 Mock
        # 永久绑进消费者模块命名空间（字母序全量跑因提前导入而掩盖，乱序子集必现）。
        # 在干净子进程中首跑已知边界用例，验证结束后无任何模块属性残留 Mock 或未停止补丁。
        child_code = (
            "import io, json, sys, unittest\n"
            "import unittest.mock as um\n"
            "tname = 'tests.test_robustness.TestNanGeometryGuards.test_blind_digest_fallback_survives_malformed_pcb_fields'\n"
            "pre = 'assertboard.baseline' in sys.modules\n"
            "suite = unittest.defaultTestLoader.loadTestsFromName(tname)\n"
            "res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)\n"
            "leaks = []\n"
            "for mname, mod in list(sys.modules.items()):\n"
            "    if not mname.startswith('assertboard'):\n"
            "        continue\n"
            "    for k, v in list(getattr(mod, '__dict__', {}).items()):\n"
            "        if not k.startswith('__') and isinstance(v, um.NonCallableMock):\n"
            "            leaks.append(f'{mname}.{k}')\n"
            "leaks.extend(f'ACTIVE_PATCH:{p.attribute}' for p in list(getattr(um._patch, '_active_patches', [])))\n"
            "print(json.dumps({'preloaded': pre, 'ok': res.wasSuccessful(), 'run': res.testsRun, 'leaks': leaks}))\n"
        )
        repo_root = os.path.dirname(HERE)
        env = dict(os.environ)
        env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", child_code],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        self.assertEqual(proc.returncode, 0, f"子进程异常退出: {proc.stderr[-500:]}")
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertFalse(payload["preloaded"], "子进程前置断言失败：baseline 应尚未导入")
        self.assertEqual(payload["run"], 1)
        self.assertTrue(payload["ok"], "干净子进程内目标测试失败")
        self.assertEqual(payload["leaks"], [], f"检测到跨测试模块 Mock 泄漏: {payload['leaks']}")

        # 批次 AC：CI Secret leak guard 必须不误杀 tests/ 内固定脱敏假样例，同时对真泄露失败关闭
        import contextlib
        import importlib.util
        import io

        repo_root = os.path.abspath(os.path.join(HERE, ".."))
        script_path = os.path.join(repo_root, "tools", "check_secret_leaks.py")
        spec = importlib.util.spec_from_file_location("check_secret_leaks_mod", script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.find_leaks(repo_root), [])

        with open(os.path.join(repo_root, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            ci_text = f.read()
        self.assertIn("python tools/check_secret_leaks.py", ci_text)
        self.assertNotIn("pat.search(p.read_text", ci_text)

        dummy_ok = "sk-abcdef1234567890abcdef1234567890"
        dummy_real = "sk-" + "Zx9Qw8Er7Ty6Ui5Op4As3Df2Gh1Jk"
        with tempfile.TemporaryDirectory(prefix="ab-secret-guard-") as tmp:
            os.makedirs(os.path.join(tmp, "tests"))
            os.makedirs(os.path.join(tmp, "src"))
            # tests/ 内已知合成假密钥放行
            with open(os.path.join(tmp, "tests", "t_ok.py"), "w", encoding="utf-8") as f:
                f.write(f'K = "{dummy_ok}"\n')
            self.assertEqual(mod.find_leaks(tmp), [])
            buf_out = io.StringIO()
            with contextlib.redirect_stdout(buf_out):
                self.assertEqual(mod.main(["--root", tmp]), 0)
            self.assertIn("ZERO_SECRET_KEYS_FOUND", buf_out.getvalue())

            # 同一假密钥放到 tests/ 之外必须判泄露，且输出日志绝不包含完整密钥
            with open(os.path.join(tmp, "src", "leak.py"), "w", encoding="utf-8") as f:
                f.write(f'K = "{dummy_ok}"\n')
            leaks_outside = mod.find_leaks(tmp)
            self.assertEqual(len(leaks_outside), 1)
            self.assertEqual(leaks_outside[0][0], "src/leak.py")
            self.assertNotIn(dummy_ok, leaks_outside[0][2])
            os.remove(os.path.join(tmp, "src", "leak.py"))

            # 未在固定白名单内的密钥即便位于 tests/ 内也必须判泄露，main 返回非零
            with open(os.path.join(tmp, "tests", "t_real.py"), "w", encoding="utf-8") as f:
                f.write(f'K = "{dummy_real}"\n')
            leaks_in_tests = mod.find_leaks(tmp)
            self.assertEqual(len(leaks_in_tests), 1)
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                self.assertEqual(mod.main(["--root", tmp]), 1)
            self.assertNotIn(dummy_real, err_buf.getvalue())

        # 批次 BA：CI 密钥扫描口径与 redact_secrets 对齐（sk- 连字符/下划线、AIza、JWT），
        # 同时不误伤 tests/ 白名单假样例与 desk- 之类前缀包含 sk- 的普通文本。
        k_proj = "sk-" + "proj-Ab9Cd8Ef7Gh6Ij5Kl4Mn3Op2Qr1St0UvWxYz"
        k_us = "sk-" + "AbC_def1234567890_Ghi"
        k_gem = "AIza" + "Sy0123456789abcdefghijklmnopqrstuvwx"
        k_jwt = ".".join(
            (
                "eyJhbGciOiJIUzI1NiJ9",
                "abcdefghij0123456789abcd",
                "ABCDEFGHIJ0123456789abcd",
            )
        )
        extra_dummy = "sk-" + "offline-secret-key-111"
        self.assertIn(extra_dummy, mod.ALLOWED_TEST_DUMMIES)
        with tempfile.TemporaryDirectory(prefix="ab-secret-ext-") as tmp:
            for sub in ("src", "tests", "docs"):
                os.makedirs(os.path.join(tmp, sub), exist_ok=True)
            # 1) desk-... 前缀含 sk- 但不是独立 token 边界，不应误报
            with open(os.path.join(tmp, "src", "ordinary.py"), "w", encoding="utf-8") as f:
                f.write('S = "desk-1234567890abcdef"\n')
            self.assertEqual(mod.find_leaks(tmp), [])

            # 2) tests/ 内白名单新增假样例放行；放到 docs/ 下必须检出
            with open(os.path.join(tmp, "tests", "t_dummy.py"), "w", encoding="utf-8") as f:
                f.write(f'K = "{extra_dummy}"\n')
            self.assertEqual(mod.find_leaks(tmp), [])
            with open(os.path.join(tmp, "docs", "d_leak.md"), "w", encoding="utf-8") as f:
                f.write(f"example = {extra_dummy}\n")
            leaks_docs = mod.find_leaks(tmp)
            self.assertEqual(len(leaks_docs), 1)
            self.assertEqual(leaks_docs[0][0], "docs/d_leak.md")
            os.remove(os.path.join(tmp, "docs", "d_leak.md"))

            # 3) 五类非白名单现代凭证（含 tests/ 内非白名单）各计一次且日志不落完整 token
            all_tokens = (k_proj, k_us, k_gem, k_jwt, dummy_real)
            with open(os.path.join(tmp, "src", "multi.txt"), "w", encoding="utf-8") as f:
                for t in all_tokens:
                    f.write(f"token={t}\n")
                f.write(f"dup={k_proj} and again {k_proj}\n")
            with open(os.path.join(tmp, "tests", "t_not_white.py"), "w", encoding="utf-8") as f:
                f.write(f"K = {k_gem}\n")
            leaks_multi = mod.find_leaks(tmp)
            self.assertEqual(len(leaks_multi), 7)
            for rel_l, _ln, _prev in leaks_multi:
                self.assertTrue(rel_l.startswith("src/") or rel_l.startswith("tests/"))
            err_ext = io.StringIO()
            with contextlib.redirect_stderr(err_ext):
                self.assertEqual(mod.main(["--root", tmp]), 1)
            err_text = err_ext.getvalue()
            for t in all_tokens:
                self.assertNotIn(t, err_text)
            self.assertNotIn(extra_dummy, err_text)

        self.assertEqual(mod.find_leaks(repo_root), [])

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
