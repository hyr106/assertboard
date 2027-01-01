"""模型接入模块的校验链路测试。

零依赖，仅用标准库 unittest。运行：

    PYTHONPATH=src python -m unittest discover -s tests -v

重点验证「模型输出不可信」这一设计立场：
幻觉位号、幻觉引脚、未注册 kind、重复 id、缺参数都必须被拦下。
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.evidence import load_netlist  # noqa: E402
from assertboard.llm import (  # noqa: E402
    GenerationError,
    extract_json,
    generate_assertions,
    validate_assertions,
)
from assertboard.llm.prompt import KIND_SPECS  # noqa: E402
from assertboard.llm.provider import ChatResult  # noqa: E402
from assertboard.evaluators import available_kinds  # noqa: E402

CASE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "cases", "breath-led"
)
NETLIST = os.path.join(CASE, "export", "breath-led-netlist.net")

GOOD = json.dumps(
    {
        "case": "t",
        "assertions": [
            {
                "id": "G-1",
                "kind": "component_value",
                "description": "R5 为 220Ω",
                "source": "意图",
                "params": {"designator": "R5", "value": "220Ω"},
            },
            {
                "id": "G-2",
                "kind": "net_connectivity",
                "description": "U1 8 脚接 VCC",
                "source": "意图",
                "params": {
                    "connections": [{"designator": "U1", "pin": "8", "net": "VCC"}]
                },
            },
        ],
    },
    ensure_ascii=False,
)

HALLUCINATED = json.dumps(
    {
        "assertions": [
            {
                "id": "G-1",
                "kind": "component_value",
                "description": "R99 为 1k",
                "params": {"designator": "R99", "value": "1k"},
            },
            {
                "id": "G-2",
                "kind": "magic_kind",
                "description": "x",
                "params": {},
            },
        ]
    },
    ensure_ascii=False,
)


class SpecConsistencyTest(unittest.TestCase):
    """规格表必须与求值器注册表完全对应，否则模型会生成引擎加载不了的断言。"""

    def test_specs_match_registry(self):
        self.assertEqual(set(KIND_SPECS), set(available_kinds()))

    def test_every_spec_has_example(self):
        for kind, spec in KIND_SPECS.items():
            self.assertIn("example", spec, f"{kind} 缺少示例")
            self.assertEqual(spec["example"]["kind"], kind)


class ExtractJsonTest(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(extract_json('{"assertions": []}'), {"assertions": []})

    def test_markdown_fence(self):
        text = '好的：\n```json\n{"assertions": []}\n```\n希望有帮助'
        self.assertEqual(extract_json(text), {"assertions": []})

    def test_fence_without_language(self):
        self.assertEqual(extract_json('```\n{"a": 1}\n```'), {"a": 1})

    def test_tilde_and_uppercase_fences(self):
        self.assertEqual(extract_json('说明\n~~~JSON\n{"a": 2}\n~~~\n结束'), {"a": 2})

    def test_surrounding_prose(self):
        self.assertEqual(extract_json('分析。{"a": 1} 以上。'), {"a": 1})

    def test_nested_objects_preserved(self):
        d = extract_json('{"a": {"b": {"c": 1}}}')
        self.assertEqual(d, {"a": {"b": {"c": 1}}})

    def test_no_json_raises(self):
        with self.assertRaises(GenerationError):
            extract_json("抱歉，我无法完成这个任务。")

    def test_array_is_not_accepted(self):
        with self.assertRaises(GenerationError):
            extract_json("[1, 2, 3]")

    def test_prose_with_stray_braces_before_json(self):
        text = '说明：{不是JSON} 忽略。最终结果：{"assertions": [{"id": "A1"}]} 完毕。'
        self.assertEqual(extract_json(text), {"assertions": [{"id": "A1"}]})

    def test_multiple_objects_returns_first_valid(self):
        self.assertEqual(extract_json('{"a": 1} {"b": 2}'), {"a": 1})

        # 批次 AF：非 JSON 说明围栏或坏 JSON 示例围栏在前时，仍回退解析围栏外的真实 JSON
        bare_target = {"assertions": [{"id": "AF-1"}]}
        text_example_first = "```text\nhello 这里只是示例\n```\n最终答案：\n" + json.dumps(bare_target)
        self.assertEqual(extract_json(text_example_first), bare_target)
        broken_fence_first = '```json\n{broken: ,\n```\n\n最终：{"assertions": [{"id": "AF-2"}]}'
        self.assertEqual(extract_json(broken_fence_first), {"assertions": [{"id": "AF-2"}]})
        # 合法围栏优先于围栏外裸 JSON 的顺序不变
        self.assertEqual(extract_json('```json\n{"a": 1}\n```\n{"b": 2}'), {"a": 1})

    def test_non_string_input_raises_generation_error(self):
        for bad in (None, 123, [{"a": 1}], {"a": 1}):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(GenerationError, "不是字符串"):
                    extract_json(bad)

        # 批次 X：extract_json 剥离 <think> 思维链（防止命中思维链里的 schema 示例 JSON）
        gen_think_x = (
            '<think>示例格式：{"assertions": [{"id": "EXAMPLE", "kind": "net_exists"}]}</think>\n'
            '```json\n{"assertions": [{"id": "REAL-1", "kind": "net_exists"}]}\n```'
        )
        self.assertEqual(
            extract_json(gen_think_x),
            {"assertions": [{"id": "REAL-1", "kind": "net_exists"}]},
        )
        for only_think_g in (
            '<think>只有示例 {"assertions": [1]} 未闭合',
            '<think>思考完但没给结果</think>',
        ):
            with self.subTest(only_think_g=only_think_g):
                with self.assertRaises(GenerationError):
                    extract_json(only_think_g)

        # strip_think_blocks 直接单测（非字符串/嵌套/孤立标签）
        from assertboard.llm.provider import strip_think_blocks as _stb_x
        self.assertEqual(_stb_x(None), "")
        self.assertEqual(_stb_x(123), "")
        self.assertEqual(_stb_x("<think>a<think>b</think>c</think> OK "), "OK")
        self.assertEqual(_stb_x("</thinking>正文</think>"), "正文")


class ValidateAssertionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nl = load_netlist(NETLIST)

    def _v(self, data):
        return validate_assertions(data, self.nl)

    def test_valid_passes(self):
        self.assertEqual(self._v(json.loads(GOOD)), [])

    def test_unknown_designator_rejected(self):
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "component_value",
                        "description": "x",
                        "params": {"designator": "R99", "value": "1k"},
                    }
                ]
            }
        )
        self.assertTrue(errs)
        self.assertIn("R99", errs[0])

    def test_unknown_pin_rejected(self):
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "net_connectivity",
                        "description": "x",
                        "params": {
                            "connections": [
                                {"designator": "U1", "pin": "99", "net": "VCC"}
                            ]
                        },
                    }
                ]
            }
        )
        self.assertTrue(errs)
        self.assertIn("99", errs[0])

    def test_known_pin_accepted(self):
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "net_connectivity",
                        "description": "x",
                        "params": {
                            "connections": [
                                {"designator": "U1", "pin": "8", "net": "VCC"}
                            ]
                        },
                    }
                ]
            }
        )
        self.assertEqual(errs, [])

    def test_unregistered_kind_rejected(self):
        errs = self._v(
            {"assertions": [{"id": "G-1", "kind": "magic", "description": "x", "params": {}}]}
        )
        self.assertTrue(errs)

    def test_duplicate_id_rejected(self):
        item = {
            "id": "G-1",
            "kind": "component_count",
            "description": "x",
            "params": {"count": 20},
        }
        errs = self._v({"assertions": [item, dict(item)]})
        self.assertTrue(any("重复" in e for e in errs))

    def test_missing_required_param_rejected(self):
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "component_value",
                        "description": "x",
                        "params": {"designator": "R5"},
                    }
                ]
            }
        )
        self.assertTrue(any("value" in e for e in errs))

    def test_empty_assertions_rejected(self):
        self.assertTrue(self._v({"assertions": []}))

    def test_missing_assertions_key_rejected(self):
        self.assertTrue(self._v({"foo": 1}))

    def test_non_integer_count_rejected(self):
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "component_count",
                        "description": "x",
                        "params": {"count": "20"},
                    }
                ]
            }
        )
        self.assertTrue(errs)

        # 批次 AF：超大整数 count 与语义校验里的超大整数不得让 validate_assertions 抛异常
        for bad_cnt in (10**5000, True, 1.5):
            got = self._v(
                {"assertions": [{"id": "G-1", "kind": "component_count", "description": "x", "params": {"count": bad_cnt}}]}
            )
            self.assertTrue(got)
        # 嵌套数组/对象里的 NaN/Infinity 与非有限浮点必须拦下（外层 array/object 类型校验抓不到）
        nan_arr = self._v(
            {"assertions": [{"id": "G-1", "kind": "all_components_lcsc", "description": "x", "params": {"exclude": [float("nan")]}}]}
        )
        self.assertTrue(any("非有限数值" in e for e in nan_arr))
        inf_nested = self._v(
            {"assertions": [{"id": "G-1", "kind": "all_components_lcsc", "description": "x", "params": {"extra": {"v": float("inf")}}}]}
        )
        self.assertTrue(any("非有限数值" in e for e in inf_nested))
        # json.loads 可产生的孤立代理字符（\ud800）必须在生成阶段拦下，不能留到写 UTF-8 文件时崩
        sur_doc = json.loads(r'{"assertions": [{"id": "G-1", "kind": "net_exists", "description": "bad\ud800", "params": {"net": "GND"}}]}')
        sur_errs = self._v(sur_doc)
        self.assertTrue(any("UTF-8" in e for e in sur_errs))
        sur_param = json.loads(r'{"assertions": [{"id": "G-1", "kind": "net_exists", "description": "ok", "params": {"net": "GND\ud800"}}]}')
        self.assertTrue(any("UTF-8" in e for e in self._v(sur_param)))
        # pins / exclude 中的 5000 位整数触发 repr/str 时不崩溃（不开 subTest 避免 repr 大整数）
        pins_errs = self._v(
            {"assertions": [{"id": "G-1", "kind": "same_name_pins", "description": "x", "params": {"designator": "U1", "pins": [10**5000]}}]}
        )
        self.assertIsInstance(pins_errs, list)
        exc_errs = self._v(
            {"assertions": [{"id": "G-1", "kind": "all_components_lcsc", "description": "x", "params": {"exclude": [10**5000]}}]}
        )
        self.assertTrue(exc_errs)
        # 循环引用 dict（程序化调用边界）也不会死循环
        cyc: dict = {"net": "GND"}
        cyc["self"] = cyc
        self.assertIsInstance(self._v({"assertions": [{"id": "G-1", "kind": "net_exists", "description": "x", "params": cyc}]}), list)

    def test_absent_net_name_allowed(self):
        """网络名是「期望值」，允许不存在——断言某网络未接入正是有效的缺陷检出。"""
        errs = self._v(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "net_exists",
                        "description": "x",
                        "params": {"net": "NOT_EXIST", "min_members": 2},
                    }
                ]
            }
        )
        self.assertEqual(errs, [])


class GenerateRetryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nl = load_netlist(NETLIST)

    def _run(self, responses):
        queue = list(responses)

        def fake_chat(messages, **kw):
            return ChatResult(
                content=queue.pop(0),
                model="mock-model",
                provider="mock",
                elapsed_ms=10,
                usage={"total_tokens": 100},
            )

        with mock.patch("assertboard.llm.generate.chat", side_effect=fake_chat):
            return generate_assertions("测试意图", self.nl, log=lambda *a: None)

    def test_accepts_first_valid_response(self):
        r = self._run([GOOD])
        self.assertEqual(len(r.attempts), 1)
        self.assertTrue(r.attempts[0].accepted)
        self.assertEqual(len(r.assertions["assertions"]), 2)

        # 批次 BE：模型输出 fields 夹 dict（合法 JSON）时不得抛 TypeError，须回灌错误并在下一轮通过
        bad_fields_round = json.dumps(
            {"assertions": [{
                "id": "BAD-F", "kind": "lcsc_reselection", "description": "改料核对",
                "params": {"designators": ["R1"], "fields": [{"name": "Value"}]},
            }]},
            ensure_ascii=False,
        )
        res_be = self._run([bad_fields_round, GOOD])
        self.assertEqual(len(res_be.attempts), 2)
        self.assertFalse(res_be.attempts[0].accepted)
        self.assertTrue(res_be.attempts[0].errors)
        self.assertTrue(res_be.attempts[1].accepted)

        # 干跑预检内部抛异常同样回灌重试，不直接打穿 generate_assertions
        dry_queue = [GOOD, GOOD]

        def _dry_fake_chat(messages, **kw):
            return ChatResult(
                content=dry_queue.pop(0), model="mock-model", provider="mock",
                elapsed_ms=10, usage={"total_tokens": 100},
            )

        with mock.patch("assertboard.llm.generate.chat", side_effect=_dry_fake_chat), mock.patch(
            "assertboard.llm.generate._dry_run_definition_errors",
            side_effect=[RuntimeError("dry crash"), []],
        ):
            res_dry = generate_assertions(
                "测试意图", self.nl, case_dir="mock_case", log=lambda *a: None
            )
        self.assertEqual(len(res_dry.attempts), 2)
        self.assertFalse(res_dry.attempts[0].accepted)
        self.assertTrue(any("干跑校验执行异常" in e for e in res_dry.attempts[0].errors))
        self.assertTrue(res_dry.attempts[1].accepted)

    def test_retries_after_hallucination(self):
        r = self._run([HALLUCINATED, GOOD])
        self.assertEqual(len(r.attempts), 2)
        self.assertFalse(r.attempts[0].accepted)
        self.assertTrue(r.attempts[0].errors)
        self.assertTrue(r.attempts[1].accepted)

    def test_gives_up_after_max_retries(self):
        with self.assertRaises(GenerationError):
            self._run([HALLUCINATED] * 3)

        # 批次 AF：validate 通过后 Assertion.from_dict 仍抛错时转为干跑/加载错误重试，而非裸 ValueError 崩出
        with mock.patch("assertboard.assertion.Assertion.from_dict", side_effect=ValueError("cannot load")):
            with self.assertRaises(GenerationError) as ctx:
                self._run([GOOD] * 3)
            self.assertIn("断言对象加载失败", str(ctx.exception))

    def test_gives_up_on_non_json(self):
        with self.assertRaises(GenerationError):
            self._run(["无法完成。"] * 3)

        # 批次 AF：chat 返回非字符串 content 时，回灌 messages 的 assistant content 仍必须是字符串
        captured_msgs = []

        def fake_none_chat(messages, **kw):
            captured_msgs.append([dict(m) for m in messages])
            return ChatResult(content=None, model="m", provider="p", elapsed_ms=1, usage={})

        with mock.patch("assertboard.llm.generate.chat", side_effect=fake_none_chat):
            with self.assertRaises(GenerationError):
                generate_assertions("测试意图", self.nl, max_retries=2, log=lambda *a: None)
        self.assertEqual(len(captured_msgs), 2)
        for m in captured_msgs[-1]:
            self.assertIsInstance(m["content"], str)

    def test_rejects_invalid_limits_before_model_call(self):
        cases = [
            ({"max_retries": 0}, "max_retries"),
            ({"max_retries": True}, "max_retries"),
            ({"max_tokens": 0}, "max_tokens"),
            ({"max_tokens": True}, "max_tokens"),
            ({"timeout": float("nan")}, "timeout"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": True}, "timeout"),
            ({"temperature": float("inf")}, "temperature"),
            ({"temperature": -0.1}, "temperature"),
            ({"temperature": True}, "temperature"),
        ]
        for kwargs, needle in cases:
            with self.subTest(kwargs=kwargs):
                with mock.patch("assertboard.llm.generate.chat") as chat:
                    with self.assertRaisesRegex(GenerationError, needle):
                        generate_assertions("测试意图", self.nl, **kwargs)
                    chat.assert_not_called()

        # 批次 AF：10**400 触发 math.isfinite OverflowError、10**5000 触发 repr ValueError，都必须包装为 GenerationError
        for big_val, key, needle in ((10**400, "timeout", "timeout"), (10**5000, "timeout", "timeout"),
                                     (10**400, "temperature", "temperature")):
            with mock.patch("assertboard.llm.generate.chat") as chat:
                with self.assertRaisesRegex(GenerationError, needle):
                    generate_assertions("测试意图", self.nl, **{key: big_val})
                chat.assert_not_called()

        # 前置参数守卫：在发起任何模型调用前拒绝非法 case_name/engineering_evidence/intent/project/critique/log
        bad_kwargs_af = [
            ({"case_name": ""}, "case_name"),
            ({"case_name": 123}, "case_name"),
            ({"case_dir": 123}, "case_dir"),
            ({"engineering_evidence": None}, "engineering_evidence"),
            ({"engineering_evidence": "x\ud800"}, "UTF-8"),
            ({"case_name": "x\ud800"}, "UTF-8"),
            ({"intent": "x\ud800"}, "UTF-8"),
            ({"project": [1, 2]}, "project"),
            ({"project": {"netlist": "x", "v": float("nan")}}, "project"),
            ({"critique": "yes"}, "critique"),
            ({"log": None}, "log"),
            ({"log": "print"}, "log"),
        ]
        for extra, needle in bad_kwargs_af:
            call_args = {"intent": "测试意图", "nl": self.nl}
            call_args.update(extra)
            intent_val = call_args.pop("intent")
            nl_val = call_args.pop("nl")
            with mock.patch("assertboard.llm.generate.chat") as chat:
                with self.assertRaisesRegex(GenerationError, needle):
                    generate_assertions(intent_val, nl_val, **call_args)
                chat.assert_not_called()

        # 批次 BC：max_retries / max_tokens 超大整数与下游 chat/preflight bit_length<=31 口径对齐，且 project 键必须 str
        for extra, needle in (
            ({"max_retries": 10**400}, "max_retries"),
            ({"max_retries": 2**31}, "max_retries"),
            ({"max_tokens": 10**400}, "max_tokens"),
            ({"max_tokens": 2**31}, "max_tokens"),
            ({"project": {1: "a.csv"}}, "project"),
        ):
            with mock.patch("assertboard.llm.generate.chat") as chat:
                with self.assertRaisesRegex(GenerationError, needle):
                    generate_assertions("测试意图", self.nl, **extra, log=lambda *a: None)
                chat.assert_not_called()

    def test_generated_fields_are_trimmed_and_severity_canonicalized(self):
        payload = json.dumps(
            {
                "assertions": [
                    {
                        "id": " A1 ",
                        "kind": " component_count ",
                        "description": "  说明  ",
                        "source": " intent.md ",
                        "severity": " Major ",
                        "params": {"count": 0},
                    }
                ]
            },
            ensure_ascii=False,
        )
        r = self._run([payload])
        self.assertTrue(r.attempts[0].accepted)
        a = r.assertions["assertions"][0]
        self.assertEqual(a["id"], "A1")
        self.assertEqual(a["kind"], "component_count")
        self.assertEqual(a["description"], "说明")
        self.assertEqual(a["source"], "intent.md")
        self.assertEqual(a["severity"], "major")

    def test_run_record_contains_model_info(self):
        r = self._run([GOOD])
        rec = r.to_record()
        self.assertEqual(rec["total_attempts"], 1)
        self.assertEqual(rec["accepted_on_attempt"], 1)
        self.assertEqual(rec["model"]["provider"], "mock")
        self.assertEqual(rec["model"]["model"], "mock-model")
        self.assertEqual(rec["assertion_count"], 2)

    def test_engineering_evidence_reaches_model_and_is_fingerprinted(self):
        from hashlib import sha256

        evidence = "PCB 板上器件：R5 的封装为 R0603"
        response = ChatResult(content=GOOD, model="mock-model", provider="mock", elapsed_ms=10)
        with mock.patch("assertboard.llm.generate.chat", return_value=response) as chat:
            result = generate_assertions("测试意图", self.nl, engineering_evidence=evidence, log=lambda _: None)
        user_message = chat.call_args.args[0][1]["content"]
        self.assertIn(evidence, user_message)
        self.assertIn("不要将观察值直接写成期望值", user_message)
        self.assertEqual(result.to_record()["engineering_evidence_sha256"], sha256(evidence.encode()).hexdigest())


class TestParamTypes(unittest.TestCase):
    """参数类型校验必须拦住会导致引擎运行期崩溃的断言。

    回归背景：net_exists 的提示词规格曾把 members 写成「整数，精确成员数」，
    而求值器把它当字符串数组遍历。模型照规格生成了整数，
    引擎报 TypeError: 'int' object is not iterable。
    根因是规格与实现漂移——仅校验 kind 已注册不足以防止。
    """

    def test_int_where_array_expected(self):
        from assertboard.llm.prompt import check_param_types

        errs = check_param_types("net_exists", {"net": "VBUS", "members": 4})
        self.assertTrue(errs)
        self.assertIn("members", errs[0])

    def test_topology_max_hops_rejects_zero_and_null(self):
        from assertboard.llm.prompt import check_param_types

        for kind in ("topology_path", "topology_isolated", "power_net_supply_source"):
            for value in (0, -1, None, False):
                with self.subTest(kind=kind, value=value):
                    self.assertTrue(check_param_types(kind, {"max_hops": value}))
            self.assertEqual(check_param_types(kind, {"max_hops": 1}), [])

    def test_array_accepted(self):
        from assertboard.llm.prompt import check_param_types

        self.assertEqual(
            check_param_types("net_exists", {"net": "VBUS", "members": ["J1.A4B9"]}),
            [],
        )

    def test_str_where_int_expected(self):
        from assertboard.llm.prompt import check_param_types

        errs = check_param_types("component_count", {"count": "20"})
        self.assertTrue(errs)

    def test_bool_is_not_accepted_as_int(self):
        """Python 中 bool 是 int 子类，必须显式排除，否则 True 会被当 1 通过。"""
        from assertboard.llm.prompt import check_param_types

        errs = check_param_types("component_count", {"count": True})
        self.assertTrue(errs, "count=True 不应被当作合法整数")

    def test_undeclared_key_not_constrained(self):
        from assertboard.llm.prompt import check_param_types

        self.assertEqual(check_param_types("net_exists", {"net": "V", "x": 1}), [])

    def test_none_skipped(self):
        from assertboard.llm.prompt import check_param_types

        self.assertEqual(check_param_types("net_exists", {"net": "V", "members": None}), [])

    def test_all_kinds_have_type_constraints(self):
        """未覆盖的 kind 会静默跳过类型校验，等于校验形同虚设。"""
        from assertboard.evaluators import available_kinds
        from assertboard.llm.prompt import PARAM_TYPES

        self.assertEqual(set(available_kinds()), set(PARAM_TYPES))

    def test_validate_catches_type_error(self):
        """类型错误必须在生成阶段被拦下，而不是留到引擎运行期。"""
        from assertboard.llm import validate_assertions

        nl = load_netlist(NETLIST)
        errs = validate_assertions(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "net_exists",
                        "description": "x",
                        "params": {"net": "VBUS", "members": 4},
                    }
                ]
            },
            nl,
        )
        self.assertTrue(errs)
        self.assertIn("members", errs[0])

        # 批次 AF：check_param_types 自身遇 5000 位整数不得抛 ValueError，且 int/max_hops 超大整数必须拒绝
        from assertboard.llm.prompt import PARAM_TYPES, check_param_types

        num_errs = check_param_types("component_value_range", {"min_si": 10**5000})
        self.assertTrue(num_errs)
        int_errs = check_param_types("net_exists", {"min_members": 10**5000})
        self.assertTrue(int_errs)
        hops_kind = next(k for k, s in PARAM_TYPES.items() if "max_hops" in s)
        self.assertTrue(check_param_types(hops_kind, {"max_hops": 10**5000}))
        self.assertEqual(check_param_types("net_exists", {"min_members": 5}), [])

        # 批次 BE：不可哈希/超位整数字段与非 dict 参数绝不抛异常，统一返回可序列化错误列表
        for bad_fields in ([{}], [[1]], [{"name": "Value"}], [10**5000]):
            for k in ("lcsc_reselection", "runtime_lcsc_reselection"):
                errs_f = check_param_types(k, {"fields": bad_fields})
                self.assertIsInstance(errs_f, list)
                self.assertTrue(errs_f)
                self.assertTrue(all(isinstance(e, str) for e in errs_f))
                json.dumps(errs_f, ensure_ascii=False).encode("utf-8")
        for bad_params in (None, ["net"], 123, True, "abc"):
            errs_p = check_param_types("net_exists", bad_params)
            self.assertTrue(errs_p, "非 dict params 必须返回非空错误列表")
        for bad_kind in (None, [], {}):
            self.assertTrue(check_param_types(bad_kind, {"net": "VCC"}))

        # required_side 与 mode 遇超位整数不得 str() 抛 ValueError
        import copy
        from assertboard.llm.prompt import KIND_SPECS
        pr = copy.deepcopy(KIND_SPECS["pcb_testpoint_coverage"]["example"]["params"])
        pr["required_side"] = 10**5000
        self.assertTrue(check_param_types("pcb_testpoint_coverage", pr))
        ex_pol = copy.deepcopy(KIND_SPECS["polarized_component_orientation"]["example"]["params"])
        ex_pol["components"][0]["mode"] = 10**5000
        self.assertTrue(check_param_types("polarized_component_orientation", ex_pol))

        # validate_assertions 内部校验器异常转成可回灌重试的错误字符串，绝不外抛
        with mock.patch("assertboard.llm.generate.check_param_types", side_effect=RuntimeError("validator bug")):
            errs_v = validate_assertions(
                {"assertions": [{"id": "V-1", "kind": "net_exists", "description": "x", "params": {"net": "VCC"}}]},
                nl,
            )
        self.assertTrue(any("参数校验执行异常" in e for e in errs_v), errs_v)


class TestPathResolution(unittest.TestCase):
    """断言集路径解析必须能从任意深度的目录定位工程文件。

    回归背景：模型生成的断言集归档在 docs/model-runs/ 下，
    早期 _resolve 只支持「断言文件位于 cases/<name>/」一种布局，
    导致 --verify 报「网表文件不存在」。
    """

    def test_resolve_from_repo_root(self):
        from assertboard.engine import _resolve

        base = os.path.abspath(".")
        got = _resolve(base, "cases/breath-led/export/breath-led-netlist.net")
        self.assertTrue(os.path.exists(got), f"未能解析: {got}")

    def test_resolve_from_case_dir(self):
        from assertboard.engine import _resolve

        base = os.path.abspath("cases/breath-led")
        got = _resolve(base, "cases/breath-led/export/breath-led-netlist.net")
        self.assertTrue(os.path.exists(got), f"未能解析: {got}")

    def test_resolve_from_nested_dir(self):
        """docs/model-runs/ 这类非案例目录必须能向上回溯到仓库根。"""
        from assertboard.engine import _resolve

        base = os.path.abspath("docs/model-runs")
        if not os.path.isdir(base):
            self.skipTest("docs/model-runs 不存在")
        got = _resolve(base, "cases/breath-led/export/breath-led-netlist.net")
        self.assertTrue(os.path.exists(got), f"未能从嵌套目录解析: {got}")

    def test_resolve_empty_returns_empty(self):
        from assertboard.engine import _resolve

        self.assertEqual(_resolve(".", ""), "")

    def test_resolve_prefers_innermost_case_name_anchor(self):
        import tempfile
        from pathlib import Path

        from assertboard.engine import _resolve

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "case-a" / "nested" / "case-a"
            wrong = base / "old" / "case-a" / "export" / "x.net"
            right = base / "export" / "x.net"
            wrong.parent.mkdir(parents=True)
            right.parent.mkdir(parents=True)
            wrong.write_text("wrong", encoding="utf-8")
            right.write_text("right", encoding="utf-8")
            got = _resolve(str(base), "case-a/old/case-a/export/x.net")
            self.assertEqual(Path(got).resolve(), right.resolve())


class TestGeneratedSetIsSelfContained(unittest.TestCase):
    """生成器必须注入 project 元信息，否则生成的断言集无法被 run 消费。"""

    def test_project_meta_injected(self):
        from unittest import mock

        from assertboard.llm import generate_assertions
        from assertboard.llm.provider import ChatResult

        nl = load_netlist(NETLIST)
        good = json.dumps(
            {
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "component_count",
                        "description": "20 个器件",
                        "params": {"count": 20},
                    }
                ]
            },
            ensure_ascii=False,
        )
        fake = ChatResult(
            content=good, model="m", provider="p", elapsed_ms=1, usage={}
        )
        meta = {"netlist": "cases/x/export/x-netlist.net", "export_dir": "cases/x/export"}
        with mock.patch("assertboard.llm.generate.chat", return_value=fake):
            r = generate_assertions(
                "意图", nl, project=meta, log=lambda *a: None
            )
        self.assertEqual(r.assertions.get("project"), meta)

    def test_engineering_evidence_digest_exposes_layer_ids_and_via_geometry(self):
        from assertboard.baseline import build_digest

        plain = build_digest(CASE)
        rich = build_digest(CASE, include_track_rule_scope=True)
        self.assertNotIn("启用铜层 ID（layer_ids）", plain)
        self.assertIn("启用铜层 ID（layer_ids）: [1, 2]", rich)
        self.assertIn("过孔几何摘要:", rich)
        self.assertIn("最小焊环", rich)


class TestCoverageBlindspotCritic(unittest.TestCase):
    """防模型盲区静态审计（第 5 层）与 critique 自动补漏闭环测试。"""

    def setUp(self):
        self.nl = load_netlist(NETLIST)

    def test_system_prompt_contains_anti_blindspot_rules(self):
        from assertboard.llm.prompt import build_system_prompt

        sp = build_system_prompt()
        self.assertIn("未短接 ≠ 拓扑正确", sp)
        self.assertIn("同型号多实例必须对称覆盖", sp)
        self.assertIn("绝不照抄网表现状当期望值", sp)

    def test_detects_isolation_without_path_and_sibling_asymmetry_and_orphan_cap(self):
        from assertboard.llm.generate import audit_assertion_coverage

        # 复现截图里的经典模型盲区：对 U1/U2 只查了 topology_isolated（未短接），且只对 U1 查了正向通路
        weak = {
            "assertions": [
                {
                    "id": "G-1",
                    "kind": "topology_isolated",
                    "description": "U2 TH 与 DC 不直接短接",
                    "params": {
                        "from": {"designator": "U2", "pin": "6"},
                        "to": {"designator": "U2", "pin": "7"},
                        "allow_same_net": False,
                    },
                },
                {
                    "id": "G-2",
                    "kind": "topology_path",
                    "description": "U1 TH 经电阻连至 VCC",
                    "params": {
                        "from": {"designator": "U1", "pin": "6"},
                        "to": {"net": "VCC"},
                        "via": ["R*"],
                    },
                },
            ]
        }
        intent = (
            "双 555 振荡器：555 的 TH 与 DC 不可直接短接，须经定时电阻连接。"
            "板内供电网络 VCC 必须有供电来源。BOM 封装须与网表一致，器件不得重叠，换值须重新选型。"
        )
        notes = audit_assertion_coverage(weak, self.nl, intent=intent, engineering_evidence="PCB 摘要")
        joined = "\n".join(notes)
        self.assertIn("未短接≠拓扑正确", joined)
        self.assertIn("同型号对称覆盖", joined)
        self.assertIn("N2_TH", joined)
        self.assertIn("power_net_supply_source", joined)
        self.assertIn("bom_footprint_match", joined)
        self.assertIn("sch_component_no_overlap", joined)
        self.assertIn("lcsc_reselection", joined)

    def test_critique_refines_when_blindspots_found_and_falls_back_safely_on_error(self):
        from assertboard.llm.generate import generate_assertions
        from assertboard.llm.provider import ChatResult

        round1 = json.dumps(
            {
                "case": "breath-led",
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "topology_isolated",
                        "description": "U2 TH 与 DC 不短接",
                        "params": {
                            "from": {"designator": "U2", "pin": "6"},
                            "to": {"designator": "U2", "pin": "7"},
                            "allow_same_net": False,
                        },
                    }
                ],
            },
            ensure_ascii=False,
        )
        round2_good = json.dumps(
            {
                "case": "breath-led",
                "assertions": [
                    {
                        "id": "G-1",
                        "kind": "topology_isolated",
                        "description": "U2 TH 与 DC 不短接",
                        "params": {
                            "from": {"designator": "U2", "pin": "6"},
                            "to": {"designator": "U2", "pin": "7"},
                            "allow_same_net": False,
                        },
                    },
                    {
                        "id": "G-2",
                        "kind": "topology_path",
                        "description": "U2 TH 须经定时电阻通向 VCC",
                        "params": {
                            "from": {"designator": "U2", "pin": "6"},
                            "to": {"net": "VCC"},
                            "via": ["R*"],
                        },
                    },
                ],
            },
            ensure_ascii=False,
        )
        replies = [
            ChatResult(content=round1, model="m", provider="p", elapsed_ms=10, usage={}),
            ChatResult(content=round2_good, model="m", provider="p", elapsed_ms=12, usage={}),
        ]
        with mock.patch("assertboard.llm.generate.chat", side_effect=replies):
            res = generate_assertions(
                "555 定时振荡器：TH 与 DC 不可短接，须经定时电阻连接",
                self.nl,
                critique=True,
                log=lambda *a: None,
            )
        self.assertTrue(res.critique_applied)
        self.assertEqual(len(res.assertions["assertions"]), 2)
        self.assertEqual(res.to_record()["critique_applied"], True)

        # 若第 2 轮修订输出非法，必须安全回退保留第 1 轮已校验通过的结果
        replies_bad = [
            ChatResult(content=round1, model="m", provider="p", elapsed_ms=10, usage={}),
            ChatResult(content="not valid json", model="m", provider="p", elapsed_ms=12, usage={}),
        ]
        with mock.patch("assertboard.llm.generate.chat", side_effect=replies_bad):
            res_fb = generate_assertions(
                "555 定时振荡器：TH 与 DC 不可短接",
                self.nl,
                critique=True,
                log=lambda *a: None,
            )
        self.assertFalse(res_fb.critique_applied)
        self.assertEqual(len(res_fb.assertions["assertions"]), 1)

        # 批次 AF：自审轮非 LLMError/GenerationError 异常（如 RuntimeError/ValueError）也安全回退保留初版
        replies_crash = [
            ChatResult(content=round1, model="m", provider="p", elapsed_ms=10, usage={}),
            RuntimeError("critique unexpected transport crash"),
        ]
        with mock.patch("assertboard.llm.generate.chat", side_effect=replies_crash):
            res_crash = generate_assertions(
                "555 定时振荡器：TH 与 DC 不可短接",
                self.nl,
                critique=True,
                log=lambda *a: None,
            )
        self.assertFalse(res_crash.critique_applied)
        self.assertEqual(len(res_crash.assertions["assertions"]), 1)

    def test_provider_sse_stream_parser(self):
        from assertboard.llm.provider import _parse_sse_stream

        lines = [
            b'data: {"model":"gpt-6.2-sol","choices":[{"delta":{"content":"{\\"assertions\\":"}}]}\n',
            b'data: {"model":"gpt-6.2-sol","choices":[{"delta":{"content":"[]}"},"finish_reason":"stop"}],"usage":{"total_tokens":42}}\n',
            b"data: [DONE]\n",
        ]
        content, model, reason, usage = _parse_sse_stream(lines)
        self.assertEqual(content, '{"assertions":[]}')
        self.assertEqual(model, "gpt-6.2-sol")
        self.assertEqual(reason, "stop")
        self.assertEqual(usage["total_tokens"], 42)

    def test_provider_per_vendor_base_url_override(self):
        import os
        from assertboard.llm.provider import resolve_config

        env = {
            "MINIMAX_API_KEY": "dummy-minimax",
            "GEMINI_API_KEY": "dummy-gemini",
            "DEEPSEEK_API_KEY": "dummy-deepseek",
            "ASSERTBOARD_LLM_BASE_URL_MINIMAX": "https://custom-relay.example/v1/",
            "ASSERTBOARD_LLM_BASE_URL_GEMINI": "https://gemini-relay.example/v1/",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            _, mm_base, mm_model, mm_key = resolve_config(provider="minimax", model="minimax-m4")
            _, gm_base, gm_model, gm_key = resolve_config(provider="gemini", model="gemini-4-neon")
            _, ds_base, ds_model, ds_key = resolve_config(provider="deepseek", model="deepseek-chat")
        self.assertEqual(mm_base, "https://custom-relay.example/v1")
        self.assertEqual(mm_model, "minimax-m4")
        self.assertEqual(mm_key, "dummy-minimax")
        self.assertEqual(gm_base, "https://gemini-relay.example/v1")
        self.assertEqual(gm_model, "gemini-4-neon")
        self.assertEqual(gm_key, "dummy-gemini")
        self.assertEqual(ds_base, "https://api.deepseek.com/v1")
        self.assertEqual(ds_model, "deepseek-chat")
        self.assertEqual(ds_key, "dummy-deepseek")


class TestValidateAssertionsNullFields(unittest.TestCase):
    """模型输出中的 null 不能被 str(None) 伪装成合法字段或已填必填参数。"""

    def test_null_id_kind_description_rejected(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        errs = validate_assertions(
            {"assertions": [{
                "id": None,
                "kind": "component_count",
                "description": None,
                "params": {"count": 0},
            }]},
            nl,
        )
        joined = "\n".join(errs)
        self.assertIn("缺少 id", joined)
        self.assertIn("缺少 description", joined)
        self.assertNotIn("'None'", joined)

        errs_kind = validate_assertions(
            {"assertions": [{"id": "A", "kind": None, "description": "d"}]},
            nl,
        )
        self.assertTrue(any("缺少 kind" in e for e in errs_kind))

    def test_required_param_null_rejected(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        errs = validate_assertions(
            {"assertions": [{
                "id": "A",
                "kind": "net_connectivity",
                "description": "d",
                "params": {"connections": None},
            }]},
            nl,
        )
        self.assertTrue(any("缺少必填参数 'connections'" in e for e in errs))


class TestValidateAssertionsFieldTypes(unittest.TestCase):
    """模型输出字段必须是声明类型，不能经 str()/宽容加载被伪装成合法值。"""

    def test_non_string_id_and_description_rejected(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        errs = validate_assertions(
            {"assertions": [{
                "id": ["A"],
                "kind": "component_count",
                "description": {"text": "x"},
                "params": {"count": 0},
            }]},
            nl,
        )
        joined = "\n".join(errs)
        self.assertIn("id 必须是字符串", joined)
        self.assertIn("description 必须是字符串", joined)
        self.assertNotIn("缺少 id", joined)
        self.assertNotIn("缺少 description", joined)

    def test_non_string_kind_rejected_without_crash(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        errs = validate_assertions(
            {"assertions": [{
                "id": "A",
                "kind": ["component_count"],
                "description": "d",
                "params": {"count": 0},
            }]},
            nl,
        )
        joined = "\n".join(errs)
        self.assertIn("kind 必须是字符串", joined)
        self.assertNotIn("未注册", joined)

    def test_source_and_severity_type_and_value_validation(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        base = {
            "id": "A",
            "kind": "component_count",
            "description": "d",
            "params": {"count": 0},
        }
        errs = validate_assertions(
            {"assertions": [{
                **base,
                "source": {"doc": "x"},
                "severity": ["major"],
            }]},
            nl,
        )
        joined = "\n".join(errs)
        self.assertIn("source 必须是字符串", joined)
        self.assertIn("severity 必须是字符串", joined)

        for bad in ("P0", "high", "  "):
            with self.subTest(severity=bad):
                errs = validate_assertions(
                    {"assertions": [{**base, "severity": bad}]}, nl
                )
                self.assertTrue(any("severity 非法" in e for e in errs))

        for good in ("blocker", "Major", "minor", "info"):
            with self.subTest(severity=good):
                self.assertEqual(
                    validate_assertions(
                        {"assertions": [{**base, "severity": good}]}, nl
                    ),
                    [],
                )
        self.assertEqual(
            validate_assertions(
                {"assertions": [{**base, "source": "intent.md", "severity": None}]},
                nl,
            ),
            [],
        )


class TestValidateAssertionsShape(unittest.TestCase):
    def test_non_object_top_level_returns_error_not_crash(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import validate_assertions

        nl = parse_netlist({})
        for payload in ([], "oops", 123, None):
            with self.subTest(payload=payload):
                errs = validate_assertions(payload, nl)
                self.assertEqual(len(errs), 1)
                self.assertIn("顶层必须是 JSON 对象", errs[0])


class TestAuditCoverageMalformedInput(unittest.TestCase):
    def test_non_list_assertions_and_none_intent_return_empty_warnings(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import audit_assertion_coverage

        nl = parse_netlist({})
        for payload in ({"assertions": 5}, {"assertions": "oops"}, {"assertions": {"id": "A"}}):
            with self.subTest(payload=payload):
                self.assertEqual(audit_assertion_coverage(payload, nl), [])
        self.assertEqual(audit_assertion_coverage({"assertions": []}, nl, intent=None), [])

    def test_non_list_nets_in_untyped_kind_does_not_crash_audit(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import audit_assertion_coverage

        nl = parse_netlist({})
        payload = {
            "assertions": [
                {
                    "id": "D1",
                    "kind": "decoupling_cap_present",
                    "params": {"designator": "U1", "nets": 123},
                }
            ]
        }
        self.assertEqual(audit_assertion_coverage(payload, nl), [])

    def test_non_object_document_returns_empty_warnings(self):
        from assertboard.evidence import parse_netlist
        from assertboard.llm.generate import audit_assertion_coverage

        nl = parse_netlist({})
        for payload in ([], "oops", 123, None):
            with self.subTest(payload=payload):
                self.assertEqual(audit_assertion_coverage(payload, nl), [])

        # 批次 BC：非 str engineering_evidence、非数组 connections、超大整数 kind/designator/pin/id 均不崩溃
        big_int = 10**5000
        malformed_calls = [
            ({"assertions": []}, "", big_int),
            ({"assertions": [{"id": "A", "kind": "net_connectivity", "params": {"connections": 123}}]}, "", ""),
            (
                {"assertions": [{"id": big_int, "kind": "topology_isolated", "params": {
                    "from": {"designator": big_int, "pin": big_int},
                    "to": {"designator": "U1", "pin": "2"},
                }}]},
                "供电来源",
                "PCB 摘要",
            ),
            ({"assertions": [{"id": "A", "kind": big_int, "params": {}}]}, "", ""),
            ({"assertions": [{"id": "A", "kind": "net_connectivity", "params": {
                "connections": [{"designator": big_int, "pin": "1"}],
            }}]}, "", ""),
        ]
        for payload, intent_txt, ev_txt in malformed_calls:
            out = audit_assertion_coverage(payload, nl, intent=intent_txt, engineering_evidence=ev_txt)
            self.assertIsInstance(out, list)

        # 失败轮次错误文本携带孤立代理时，to_record() 可安全 UTF-8 序列化；重试上下文同样安全
        from assertboard.llm.generate import Attempt, GenerationResult, generate_assertions, validate_assertions
        from assertboard.llm.provider import ChatResult

        sur = chr(0xD800)
        sur_errs = validate_assertions(
            {"assertions": [{"id": "A" + sur, "kind": "component_count", "description": "d", "params": {"count": 1}}]},
            nl,
        )
        self.assertTrue(any(sur in e for e in sur_errs))
        rec = GenerationResult(
            assertions={"assertions": []},
            attempts=[Attempt(1, errors=sur_errs, chat={"finish_reason": "stop" + sur})],
            intent="意图" + sur,
            coverage_audit=["告警" + sur],
        ).to_record()
        encoded = json.dumps(rec, ensure_ascii=False, indent=2).encode("utf-8")
        self.assertIn(b"?", encoded)
        self.assertEqual(rec["attempts"][0]["chat"]["finish_reason"], "stop?")

        good_json = json.dumps(
            {"assertions": [{"id": "A", "kind": "component_count", "description": "d", "params": {"count": 1}}]}
        )
        replies = [
            ChatResult(content="non-json output " + sur, model="m", provider="p", elapsed_ms=1, usage={}),
            ChatResult(content=good_json, model="m", provider="p", elapsed_ms=1, usage={}),
        ]
        seen_messages = []

        def _capture_chat(msgs, **kwargs):
            for m in msgs:
                m["content"].encode("utf-8")
            seen_messages.append(msgs)
            return replies[len(seen_messages) - 1]

        with mock.patch("assertboard.llm.generate.chat", side_effect=_capture_chat):
            res_s = generate_assertions("测试意图", nl, max_retries=3, log=lambda *a: None)
        self.assertIsNotNone(res_s.accepted_attempt)
        self.assertEqual(res_s.accepted_attempt.index, 2)
        json.dumps(res_s.to_record(), ensure_ascii=False, indent=2).encode("utf-8")


class TestProviderMalformedResponses(unittest.TestCase):
    """网关/代理返回畸形 JSON 时应抛 LLMError，而不是 AttributeError/UnicodeDecodeError。"""

    class _FakeResp:
        def __init__(self, raw: bytes):
            self._raw = raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._raw

    def _chat_with(self, raw: bytes):
        from assertboard.llm.provider import chat

        with mock.patch(
            "assertboard.llm.provider.urllib.request.urlopen",
            return_value=self._FakeResp(raw),
        ):
            return chat(
                [{"role": "user", "content": "hi"}],
                provider="deepseek",
                model="deepseek-chat",
                api_key="dummy",
                base_url="https://example.invalid/v1",
                transport_retries=0,
            )

    def test_non_stream_malformed_shapes_raise_llm_error(self):
        from assertboard.llm.provider import LLMError

        cases = [
            (b"not json", "不是合法 JSON"),
            (b"\xff\xfe", "不是合法 JSON"),
            (b'["not", "an", "object"]', "顶层不是 JSON 对象"),
            (b'{"choices": "oops"}', "缺少 choices"),
            (b'{"choices": ["oops"]}', "choices[0]"),
            (b'{"choices": [{"message": "oops"}]}', "message"),
        ]
        for raw, needle in cases:
            with self.subTest(raw=raw[:30]):
                with self.assertRaises(LLMError) as cm:
                    self._chat_with(raw)
                self.assertIn(needle, str(cm.exception))

    def test_non_stream_tolerates_non_object_usage_and_model(self):
        body = json.dumps(
            {
                "model": 123,
                "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
                "usage": ["bad"],
            }
        ).encode("utf-8")
        res = self._chat_with(body)
        self.assertEqual(res.content, "OK")
        self.assertEqual(res.model, "deepseek-chat")
        self.assertEqual(res.usage, {})


class TestSseMalformedFrames(unittest.TestCase):
    def test_malformed_frames_are_skipped_without_aborting_stream(self):
        from assertboard.llm.provider import _parse_sse_stream

        lines = [
            b'data: ["not", "dict"]\n',
            b'data: {"choices": "oops"}\n',
            b'data: {"choices": [null]}\n',
            b'data: {"choices": [{"delta": "oops"}]}\n',
            b'data: {"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}], "usage": {"total_tokens": 3}}\n',
            b"data: [DONE]\n",
        ]
        content, model, reason, usage = _parse_sse_stream(lines)
        self.assertEqual(content, "OK")
        self.assertEqual(model, "")
        self.assertEqual(reason, "stop")
        self.assertEqual(usage["total_tokens"], 3)

        # 标准多行 data: 事件（空行分隔）+ SSE 心跳注释行 + 坏半截事件不影响后续事件
        ev1 = json.dumps({"model": "m-1", "choices": [{"delta": {"content": "A"}}]})
        ev2 = json.dumps({
            "choices": [{"delta": {"content": "B"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 9},
        }, indent=2)  # 美化 JSON，拆成多行 data: 发送
        multi_lines = [
            b": ping keep-alive\n",
            f"data: {ev1}\n\n".encode("utf-8"),
            b"data: {\"broken\": \n",
            b"\n",
            *[f"data: {ln}\n".encode("utf-8") for ln in ev2.splitlines()],
            b"\n",
            b"data: [DONE]\n",
        ]
        content_m, model_m, reason_m, usage_m = _parse_sse_stream(multi_lines)
        self.assertEqual(content_m, "AB")
        self.assertEqual(model_m, "m-1")
        self.assertEqual(reason_m, "stop")
        self.assertEqual(usage_m["total_tokens"], 9)

        # 超过 128 行上限的无空行 data: 碎片自动分批 flush，不撑爆缓冲且后续帧正常解析
        flood = [f"data: junk_{i}\n" for i in range(200)]
        flood.append('data: {"choices":[{"delta":{"content":"AFTER"},"finish_reason":"stop"}]}\n')
        flood.append("data: [DONE]\n")
        content_f, _m_f, reason_f, _u_f = _parse_sse_stream(flood)
        self.assertEqual(content_f, "AFTER")
        self.assertEqual(reason_f, "stop")

        # 批次 AP：SSE 文本/model/finish_reason 去除孤立代理，非 str finish_reason 忽略
        _sg_ap = chr(0xD800)
        _lines_ap = [
            f'data: {{"model":"m{_sg_ap}","choices":[{{"delta":{{"content":"O{_sg_ap}K"}},"finish_reason":123}}]}}\n',
            f'data: {{"choices":[{{"delta":{{"content":"END"}},"finish_reason":"stop{_sg_ap}"}}]}}\n',
            "data: [DONE]\n",
        ]
        _c_ap, _m_ap, _f_ap, _u_ap = _parse_sse_stream(_lines_ap)
        for _s_ap in (_c_ap, _m_ap, _f_ap):
            _ = _s_ap.encode("utf-8")
        self.assertEqual(_c_ap, "O?KEND")
        self.assertEqual(_f_ap, "stop?")

        # 非 bytes 非 str 行不抛异常；总量行数超上限提前停止消费后续迭代器
        _consumed_ap = {"n": 0}

        def _endless_ap():
            for _i in range(500):
                _consumed_ap["n"] += 1
                yield ": keep-alive ping\n"

        with mock.patch("assertboard.llm.provider._SSE_MAX_TOTAL_LINES", 10):
            _sse_empty_ap = _parse_sse_stream(_endless_ap())
        self.assertEqual(_sse_empty_ap, ("", "", "", {}))
        self.assertLessEqual(_consumed_ap["n"], 20)


class TestProviderCompatibility(unittest.TestCase):
    """OpenAI 兼容网关的常见响应变体与配置归一化。"""

    def test_content_block_arrays_are_normalized_in_json_and_sse(self):
        from assertboard.llm.provider import _parse_chat_json, _parse_sse_stream

        raw = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": '{"assertions":'},
                                {"type": "image_url", "image_url": {"url": "data:,"}},
                                {"text": "[]}"},
                            ]
                        },
                        "finish_reason": "stop",
                    }
                ]
            }
        )
        content, model, finish, usage = _parse_chat_json(raw, "m")
        self.assertEqual(content, '{"assertions":[]}')
        self.assertEqual(model, "m")
        self.assertEqual(finish, "stop")
        self.assertEqual(usage, {})

        lines = [
            b'data: {"choices":[{"delta":{"content":[{"type":"text","text":"A"},{"type":"image_url","image_url":{}},{"text":"B"}]}}]}\n',
            b'data: {"choices":[{"delta":{"reasoning_content":[{"text":"R"}]},"finish_reason":"stop"}],"usage":{"total_tokens":5}}\n',
            b"data: [DONE]\n",
        ]
        content, _model, finish, usage = _parse_sse_stream(lines)
        self.assertEqual(content, "AB")
        self.assertEqual(finish, "stop")
        self.assertEqual(usage["total_tokens"], 5)

        only_reasoning = [
            b'data: {"choices":[{"delta":{"content":null,"reasoning_content":[{"text":"THINK"}]}}]}\n',
            b"data: [DONE]\n",
        ]
        self.assertEqual(_parse_sse_stream(only_reasoning)[0], "THINK")

    def test_gateway_error_payload_is_reported(self):
        from assertboard.llm.provider import LLMError, _parse_chat_json

        raw = json.dumps({"error": {"message": "quota exhausted", "code": "insufficient_quota"}})
        with self.assertRaises(LLMError) as cm:
            _parse_chat_json(raw, "m")
        self.assertIn("quota exhausted", str(cm.exception))

    def test_resolve_config_normalizes_provider_and_fields(self):
        import os
        from assertboard.llm.provider import resolve_config

        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "env-key"}, clear=False):
            spec, base, model, key = resolve_config(
                provider="  DeepSeek ",
                model="  deepseek-chat ",
                base_url="  https://relay.example/v1/chat/completions/  ",
                api_key="  explicit-key  ",
            )
        self.assertEqual(spec.name, "deepseek")
        self.assertEqual(base, "https://relay.example/v1")
        self.assertEqual(model, "deepseek-chat")
        self.assertEqual(key, "explicit-key")

    def test_sse_falls_back_to_plain_json_and_surfaces_error_frames(self):
        import io

        from assertboard.llm.provider import LLMError, _parse_sse_stream

        plain = json.dumps(
            {
                "model": "m-stream",
                "choices": [
                    {
                        "message": {"content": [{"type": "text", "text": "OK"}]},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"total_tokens": 2},
            }
        ).encode("utf-8")
        content, model, finish, usage = _parse_sse_stream(io.BytesIO(plain))
        self.assertEqual(content, "OK")
        self.assertEqual(model, "m-stream")
        self.assertEqual(finish, "stop")
        self.assertEqual(usage["total_tokens"], 2)

        with self.assertRaises(LLMError) as cm:
            _parse_sse_stream(
                [b'data: {"error":{"message":"rate limit reached"}}\n', b"data: [DONE]\n"]
            )
        self.assertIn("rate limit reached", str(cm.exception))

    def test_nonstream_error_object_always_raises_with_json_details(self):
        from assertboard.llm.provider import LLMError, _parse_chat_json

        raw = json.dumps({
            "error": {"type": "server_error", "code": 500},
            "choices": [{"message": {"content": "should not be used"}, "finish_reason": "stop"}],
        })
        with self.assertRaises(LLMError) as cm:
            _parse_chat_json(raw, "m")
        self.assertIn("server_error", str(cm.exception))
        self.assertIn("500", str(cm.exception))
        self.assertNotIn("should not be used", str(cm.exception))

        with self.assertRaises(LLMError) as cm2:
            _parse_chat_json(json.dumps({"error": "gateway overloaded"}), "m")
        self.assertIn("gateway overloaded", str(cm2.exception))

    def test_truncated_with_non_dict_usage_still_raises_llm_error(self):
        from assertboard.llm.provider import LLMError, chat

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                    "usage": ["not", "a", "dict"],
                }).encode("utf-8")

        with mock.patch("assertboard.llm.provider.urllib.request.urlopen", return_value=_Resp()):
            with self.assertRaises(LLMError) as cm:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek",
                    model="deepseek-chat",
                    api_key="dummy",
                    base_url="https://example.invalid/v1",
                    transport_retries=0,
                )
        self.assertIn("截断", str(cm.exception))
        self.assertIn("未知", str(cm.exception))

        # 批次 R 补充：出站脱敏幂等性、非回环 HTTP 明文拦截与传输层请求体防泄密
        import os as _os_r
        from unittest import mock as _mock_r
        from assertboard.llm.provider import (
            base_url_problem as _bup_r,
            redact_outbound_text as _rot_r,
            redact_outbound_value as _rov_r,
        )

        custom_env_key = "relayCustomKey987654321XYZ"
        sk_lit = "sk-1234567890abcdef1234567890"
        gem_lit = "AIza" + "A1b2C3d4E5f6" * 3
        with _mock_r.patch.dict(_os_r.environ, {"CUSTOM_TEST_API_KEY": custom_env_key}, clear=False):
            clean_txt = "PCB 差分对长度 100mm，型号 sk-short 与 R5=220Ω 不应变化"
            self.assertEqual(_rot_r(clean_txt), clean_txt)
            dirty = (
                f"自定义key={custom_env_key}；裸key={sk_lit}；gem={gem_lit}；"
                f"Authorization: Bearer tok-secret-123；URL https://u:pw123@h/v1?api_key={sk_lit}"
            )
            once = _rot_r(dirty)
            twice = _rot_r(once)
            self.assertEqual(once, twice, "redact_outbound_text 必须幂等")
            for secret_piece in (custom_env_key, sk_lit, gem_lit, "tok-secret-123", "pw123"):
                self.assertNotIn(secret_piece, once)
            self.assertIn("***REDACTED***", once)

            raw_val = {"list": [custom_env_key, 42, True, None], "nested": {"sk": sk_lit}}
            red_val = _rov_r(raw_val)
            self.assertEqual(raw_val["list"][0], custom_env_key, "不得原地修改调用方数据结构")
            self.assertEqual(raw_val["nested"]["sk"], sk_lit)
            self.assertEqual(red_val["list"][1:], [42, True, None])
            self.assertNotIn(custom_env_key, json.dumps(red_val, ensure_ascii=False))

        # 非回环 http:// 端点拒绝；localhost / 127.0.0.1 / [::1] 回环放行；显式豁免可开启局域网 http
        clean_env = {
            k: v for k, v in _os_r.environ.items()
            if k != "ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP"
        }
        with _mock_r.patch.dict(_os_r.environ, clean_env, clear=True):
            for loop_url in (
                "http://localhost:11434/v1", "http://127.0.0.1:8000/v1",
                "http://[::1]:8080/v1", "https://gateway.example.test/v1",
            ):
                self.assertIsNone(_bup_r(loop_url), loop_url)
            prob = _bup_r("http://gateway.example.test/v1?api_key=" + sk_lit)
            self.assertIsNotNone(prob)
            self.assertIn("https://", prob)
            self.assertNotIn(sk_lit, prob, "错误信息不得回显 URL 中的密钥")

            with _mock_r.patch("assertboard.llm.provider.urllib.request.urlopen") as uo_http:
                with self.assertRaisesRegex(LLMError, "http://"):
                    chat(
                        [{"role": "user", "content": "hi"}],
                        provider="deepseek", model="deepseek-chat",
                        api_key="sk-real-key-12345678",
                        base_url="http://gateway.example.test/v1",
                        transport_retries=0,
                    )
                uo_http.assert_not_called()

        with _mock_r.patch.dict(_os_r.environ, {"ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP": "1"}):
            self.assertIsNone(_bup_r("http://192.168.1.50:8000/v1"))
        with _mock_r.patch.dict(_os_r.environ, {"ASSERTBOARD_LLM_ALLOW_INSECURE_HTTP": "0"}):
            self.assertIsNotNone(_bup_r("http://192.168.1.50:8000/v1"))

        # 传输层出站兜底：直连 chat() 调用（不经 crosscheck 预脱敏）也不会把密钥写进 HTTP body
        captured_bodies = []

        class _OkRespR:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "model": "deepseek-chat",
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"total_tokens": 3},
                }).encode("utf-8")

        def fake_urlopen_r(req, timeout=None):
            captured_bodies.append(json.loads(req.data.decode("utf-8")))
            return _OkRespR()

        caller_msgs = [{
            "role": "user",
            "content": (
                f"配置参考 {custom_env_key} 和 {sk_lit} "
                "以及 Authorization: Bearer wireBearerSecret98765"
            ),
        }]
        import copy as _copy_r
        caller_snapshot = _copy_r.deepcopy(caller_msgs)
        with _mock_r.patch.dict(_os_r.environ, {"CUSTOM_TEST_API_KEY": custom_env_key}, clear=False):
            with _mock_r.patch(
                "assertboard.llm.provider.urllib.request.urlopen", side_effect=fake_urlopen_r
            ):
                res_r = chat(
                    caller_msgs, provider="deepseek", model="deepseek-chat",
                    api_key="wireDirectApiKey12345678", base_url="https://api.deepseek.com/v1",
                    transport_retries=0,
                )
        self.assertEqual(res_r.content, "ok")
        self.assertEqual(caller_msgs, caller_snapshot, "chat 不得修改调用方传入的 messages")
        self.assertEqual(len(captured_bodies), 1)
        wire_blob = json.dumps(captured_bodies[0], ensure_ascii=False)
        for leak in (custom_env_key, "wireDirectApiKey12345678", sk_lit, "wireBearerSecret98765"):
            self.assertNotIn(leak, wire_blob)
        self.assertIn("***REDACTED***", wire_blob)

    def test_sse_error_after_partial_content_is_not_treated_as_success(self):
        from assertboard.llm.provider import LLMError, _parse_sse_stream

        lines = [
            b'data: {"choices":[{"delta":{"content":"{\"partial\": "}}]}\n',
            b'data: {"error":{"message":"upstream stream aborted"}}\n',
            b"data: [DONE]\n",
        ]
        with self.assertRaises(LLMError) as cm:
            _parse_sse_stream(lines)
        self.assertIn("upstream stream aborted", str(cm.exception))

        # 错误帧只有 type/code 没有 message 时，也要保留可诊断的 JSON 细节。
        with self.assertRaises(LLMError) as cm2:
            _parse_sse_stream([b'data: {"error":{"type":"server_error","code":500}}\n'])
        self.assertIn("server_error", str(cm2.exception))

    def test_chat_detects_variant_truncation_finish_reasons(self):
        from assertboard.llm.provider import LLMError, chat

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{"message": {"content": "{\"a\": "}, "finish_reason": "MAX_TOKENS"}],
                    "usage": {"completion_tokens": 16},
                }).encode("utf-8")

        with mock.patch("assertboard.llm.provider.urllib.request.urlopen", return_value=_Resp()):
            with self.assertRaises(LLMError) as cm:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek",
                    model="deepseek-chat",
                    api_key="dummy",
                    base_url="https://example.invalid/v1",
                    transport_retries=0,
                )
        self.assertIn("截断", str(cm.exception))
        self.assertIn("MAX_TOKENS", str(cm.exception))

    def test_invalid_url_and_unexpected_transport_errors_become_llm_error(self):
        from assertboard.llm.provider import LLMError, chat, resolve_config

        with self.assertRaises(LLMError) as cm:
            resolve_config(provider="deepseek", api_key="k", base_url="not-a-url")
        self.assertIn("模型端点地址无效", str(cm.exception))

        with mock.patch(
            "assertboard.llm.provider.urllib.request.urlopen",
            side_effect=ValueError("unknown url type"),
        ):
            with self.assertRaises(LLMError) as cm:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek",
                    model="deepseek-chat",
                    api_key="k",
                    base_url="https://example.invalid/v1",
                    transport_retries=0,
                )
        self.assertIn("请求无效", str(cm.exception))

        with mock.patch(
            "assertboard.llm.provider.urllib.request.urlopen",
            side_effect=OSError("cert failed"),
        ):
            with self.assertRaises(LLMError) as cm:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek",
                    model="deepseek-chat",
                    api_key="k",
                    base_url="https://example.invalid/v1",
                    transport_retries=0,
                )
        self.assertIn("模型网络调用失败", str(cm.exception))

    def test_chat_rejects_invalid_sampling_and_timeout_limits_before_network(self):
        from assertboard.llm.provider import LLMError, chat

        cases = [
            ({"temperature": float("nan")}, "temperature"),
            ({"temperature": float("inf")}, "temperature"),
            ({"temperature": -0.1}, "temperature"),
            ({"temperature": True}, "temperature"),
            ({"max_tokens": 0}, "max_tokens"),
            ({"max_tokens": True}, "max_tokens"),
            ({"timeout": float("nan")}, "timeout"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": True}, "timeout"),
        ]
        for kwargs, needle in cases:
            with self.subTest(kwargs=kwargs):
                with mock.patch("assertboard.llm.provider.urllib.request.urlopen") as urlopen:
                    with self.assertRaisesRegex(LLMError, needle):
                        chat(
                            [{"role": "user", "content": "hi"}],
                            provider="deepseek",
                            model="deepseek-chat",
                            api_key="k",
                            base_url="https://example.invalid/v1",
                            **kwargs,
                        )
                    urlopen.assert_not_called()

    def test_extract_json_rejects_duplicate_json_keys(self):
        from assertboard.llm.generate import GenerationError, extract_json

        for bad in (
            '{"assertions":[],"assertions":[]}',
            '说明文字 {"assertions":[{"id":"A1","kind":"net_exists","kind":"manual_confirm"}]} 结束',
            '```json\n{"assertions":[{"id":"A1","params":{"net":"VCC","net":"GND"}}]}\n```',
        ):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(GenerationError, "重复字段"):
                    extract_json(bad)

    def test_provider_and_preflight_reject_duplicate_json_keys(self):
        from assertboard.crosscheck import Reviewer
        from assertboard.llm.preflight import probe_reviewers
        from assertboard.llm.provider import (
            ChatResult,
            LLMError,
            _parse_chat_json,
            _parse_sse_stream,
        )

        with self.assertRaisesRegex(LLMError, "重复字段"):
            _parse_chat_json(
                '{"error":"quota","error":null,"choices":[{"message":{"content":"ok"}}]}',
                "m",
            )

        with self.assertRaisesRegex(LLMError, "重复字段"):
            _parse_sse_stream(
                [b'data: {"error":"quota","error":null}\n', b"\n", b"data: [DONE]\n"]
            )

        rv = Reviewer(provider="deepseek", model="deepseek-chat")
        res = probe_reviewers(
            [rv],
            call=lambda *_a, **_kw: ChatResult(
                content='{"error":"quota","error":null}',
                model="deepseek-chat",
                provider="deepseek",
                elapsed_ms=5,
                usage={},
            ),
        )
        self.assertFalse(res["ok"])
        self.assertIn("重复字段", res["results"][0]["error"])


if __name__ == "__main__":
    unittest.main()
