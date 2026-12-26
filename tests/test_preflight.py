"""复核员 API 预检测试（全程离线，不发真实网络请求）。"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.crosscheck import (  # noqa: E402
    CrosscheckError,
    Reviewer,
    parse_probe_reviewers,
    parse_reviewers,
)
from assertboard.llm.preflight import (  # noqa: E402
    PROBE_PROMPT_VERSION,
    probe_reviewers,
    render_probe_text,
)
from assertboard.llm.provider import ChatResult, LLMError  # noqa: E402

R1 = Reviewer("deepseek", "deepseek-chat")
R2 = Reviewer("zeoapi", "gpt-6.2-astra")
R3 = Reviewer("minimax", "minimax-m4")


class TestParseProbeReviewers(unittest.TestCase):
    def test_single_reviewer_allowed(self):
        rs = parse_probe_reviewers([R1.name])
        self.assertEqual([r.name for r in rs], [R1.name])

    def test_crosscheck_still_requires_two(self):
        with self.assertRaises(CrosscheckError) as cm:
            parse_reviewers([R1.name])
        self.assertIn("至少需要 2 个", str(cm.exception))

    def test_probe_rejects_duplicate_and_unknown(self):
        with self.assertRaises(CrosscheckError) as cm:
            parse_probe_reviewers([R1.name, R1.name])
        self.assertIn("重复", str(cm.exception))
        with self.assertRaises(CrosscheckError) as cm:
            parse_probe_reviewers(["nosuchvendor/m"])
        self.assertIn("未知厂商", str(cm.exception))

    def test_probe_rejects_empty(self):
        with self.assertRaises(CrosscheckError):
            parse_probe_reviewers(None)


class TestProbeReviewers(unittest.TestCase):
    def test_success_failure_and_quota_are_reported_without_retry(self):
        calls = []

        def fake(messages, **kw):
            calls.append(kw["provider"] + "/" + kw["model"])
            if kw["provider"] == R1.provider:
                return ChatResult(
                    content="OK",
                    model=kw["model"],
                    provider=kw["provider"],
                    elapsed_ms=12,
                    usage={"prompt_tokens": 10, "completion_tokens": 2},
                    raw_finish_reason="stop",
                )
            if kw["provider"] == R2.provider:
                raise LLMError("HTTP 402: insufficient_quota")
            raise LLMError("timeout after 30s")

        report = probe_reviewers([R1, R2, R3], call=fake, timeout=30.0)
        self.assertEqual(report["probe_version"], PROBE_PROMPT_VERSION)
        self.assertFalse(report["ok"])
        self.assertEqual(report["probed"], 3)
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["failed"], 2)
        self.assertEqual(report["quota_exhausted"], [R2.name])
        # 每家恰好 1 次，不重试
        self.assertEqual(calls, [R1.name, R2.name, R3.name])
        by_name = {r["reviewer"]: r for r in report["results"]}
        self.assertTrue(by_name[R1.name]["ok"])
        self.assertEqual(by_name[R1.name]["reply"], "OK")
        self.assertEqual(by_name[R1.name]["usage"]["prompt_tokens"], 10)
        self.assertEqual(by_name[R1.name]["elapsed_ms"], 12)
        self.assertFalse(by_name[R2.name]["ok"])
        self.assertTrue(by_name[R2.name]["quota_exhausted"])
        self.assertIn("402", by_name[R2.name]["error"])
        self.assertFalse(by_name[R3.name]["quota_exhausted"])
        self.assertIn("timeout", by_name[R3.name]["error"])
        text = render_probe_text(report)
        self.assertIn("NOT_READY", text)
        self.assertIn(R2.name, text)
        self.assertIn("余额/配额不足", text)

        # HTTP 429 速率限流（含 Gemini 式 "Quota exceeded ... per minute"）不得误判为欠费
        def rate_limited_fake(messages, **kw):
            if kw["model"] == R1.model:
                raise LLMError(
                    '模型调用失败 HTTP 429：触发限流 响应: {"error":{"message":'
                    '"Quota exceeded for generate_content_requests_per_model_per_minute. '
                    'Please retry in 28s.","status":"RESOURCE_EXHAUSTED"}}'
                )
            if kw["model"] == R2.model:
                # 部分网关/OpenAI 用 429 携带硬欠费码 insufficient_quota → 仍判余额不足
                raise LLMError(
                    'HTTP 429 {"error":{"code":"insufficient_quota","message":"You exceeded your current quota"}}'
                )
            return ChatResult(content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=10)

        rl_rep = probe_reviewers([R1, R2, R3], call=rate_limited_fake, timeout=30.0)
        self.assertFalse(rl_rep["ok"])
        self.assertEqual(rl_rep["quota_exhausted"], [R2.name])
        self.assertEqual(rl_rep["rate_limited"], [R1.name])
        b_rl = {r["reviewer"]: r for r in rl_rep["results"]}
        self.assertFalse(b_rl[R1.name]["quota_exhausted"])
        self.assertTrue(b_rl[R1.name]["rate_limited"])
        self.assertTrue(b_rl[R2.name]["quota_exhausted"])
        self.assertFalse(b_rl[R2.name]["rate_limited"])
        rl_text = render_probe_text(rl_rep)
        self.assertIn("[速率限流，稍后重试]", rl_text)
        self.assertIn("[余额/配额不足]", rl_text)
        line_r1 = next(line for line in rl_text.splitlines() if line.strip().startswith(f"- {R1.name}:"))
        self.assertNotIn("[余额/配额不足]", line_r1)

        # 永久性请求错误（401 密钥无效 / 400 上下文超限）与 HTML 错误页、200 包裹 error 对象识别
        def mixed_non_retryable_call(messages, **kw):
            prov = kw["provider"]
            if prov == R1.provider:
                raise LLMError("模型调用失败 HTTP 401：Incorrect API key provided (invalid_api_key)")
            if prov == R2.provider:
                raise LLMError(
                    "模型调用失败 HTTP 400：This model's maximum context length is 8192 tokens (context_length_exceeded)"
                )
            return ChatResult(content="收到，请继续", model=kw["model"], provider=prov, elapsed_ms=5)

        nr_rep = probe_reviewers([R1, R2, R3], call=mixed_non_retryable_call, timeout=30.0)
        self.assertFalse(nr_rep["ok"])
        self.assertEqual(nr_rep["quota_exhausted"], [])
        self.assertEqual(nr_rep["rate_limited"], [])
        self.assertEqual(set(nr_rep["non_retryable"]), {R1.name, R2.name})
        by_nr = {r["reviewer"]: r for r in nr_rep["results"]}
        self.assertTrue(by_nr[R1.name]["non_retryable"])
        self.assertTrue(by_nr[R2.name]["non_retryable"])
        # 普通非 OK 文本不误判连通性失败，但 reply_matches_probe=False 供诊断参考
        self.assertTrue(by_nr[R3.name]["ok"])
        self.assertFalse(by_nr[R3.name]["reply_matches_probe"])
        self.assertTrue(by_nr[R1.name]["reply_matches_probe"] is False)
        nr_text = render_probe_text(nr_rep)
        self.assertIn("[不可重试请求错误：检查密钥/模型名/上下文]", nr_text)

        def fake_ok_wrapper_gateway(messages, **kw):
            prov = kw["provider"]
            if prov == R1.provider:
                return ChatResult(
                    content="<!DOCTYPE html><html><body>502 Bad Gateway</body></html>",
                    model=kw["model"], provider=prov, elapsed_ms=8,
                )
            if prov == R2.provider:
                # 中转网关吞掉 401 状态码、以 HTTP 200 返回 error JSON；且错误里带密钥须脱敏
                secret_k = "sk-WRAP-LEAK-KEY-123456"
                self_probe_err = (
                    '{"error":{"message":"Invalid API key sk-WRAP-LEAK-KEY-123456","code":"invalid_api_key"}}'
                )
                self_last[0] = secret_k
                return ChatResult(content=self_probe_err, model=kw["model"], provider=prov, elapsed_ms=9)
            return ChatResult(content="OK", model=kw["model"], provider=prov, elapsed_ms=5)

        self_last = [""]
        gw_rep = probe_reviewers([R1, R2, R3], call=fake_ok_wrapper_gateway, timeout=30.0)
        self.assertFalse(gw_rep["ok"])
        self.assertEqual(gw_rep["passed"], 1)
        self.assertEqual(gw_rep["suspect_non_model_reply"], [R1.name, R2.name])
        self.assertEqual(gw_rep["non_retryable"], [R2.name])
        blob_gw = json.dumps(gw_rep, ensure_ascii=False) + render_probe_text(gw_rep)
        self.assertNotIn(self_last[0], blob_gw)
        self.assertIn("[疑似网关错误页/非模型回复]", render_probe_text(gw_rep))

        # 批次 X：预检剥离 <think> 思维链后判 reply_matches_probe（词边界不误中 token/broken）；
        # 纯思维链无正文回复判预检失败；普通非 OK 可见正文仍按契约判连通 ok=True
        def think_probe_call(messages, **kw):
            prov = kw["provider"]
            if prov == R1.provider:
                return ChatResult(
                    content="<think>用户要 OK，检查 token 和 broken 等词</think>\nOK",
                    model=kw["model"], provider=prov, elapsed_ms=4,
                )
            if prov == R2.provider:
                return ChatResult(
                    content="Let me check token limits, it might be broken.",
                    model=kw["model"], provider=prov, elapsed_ms=4,
                )
            return ChatResult(
                content="<think>只有思维链，没有任何正文答案 OK</think>",
                model=kw["model"], provider=prov, elapsed_ms=4,
            )

        tpf_rep = probe_reviewers([R1, R2, R3], call=think_probe_call, timeout=30.0)
        tpf_by = {r["reviewer"]: r for r in tpf_rep["results"]}
        self.assertTrue(tpf_by[R1.name]["ok"])
        self.assertTrue(tpf_by[R1.name]["reply_matches_probe"])
        self.assertTrue(tpf_by[R2.name]["ok"])
        self.assertFalse(tpf_by[R2.name]["reply_matches_probe"])
        self.assertFalse(tpf_by[R3.name]["ok"])
        self.assertIn("思维链", tpf_by[R3.name]["error"])
        self.assertFalse(tpf_rep["ok"])
        render_probe_text(tpf_rep)

    def test_empty_reviewer_list_is_rejected_not_vacuously_ready(self):
        with self.assertRaisesRegex(ValueError, "至少需要 1 个复核员"):
            probe_reviewers([])

    def test_malformed_reviewer_list_rejected_before_any_call(self):
        called = []

        def fake(messages, **kw):
            called.append(1)
            return ChatResult(content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=1)

        bad = [
            ("not-a-list", "复核员列表"),
            ([], "至少需要 1 个复核员"),
            ([object()], "Reviewer 对象"),
            ([Reviewer("", "m")], "不能为空"),
            ([Reviewer("deepseek", "  ")], "不能为空"),
            ([R1, R1], "复核员重复"),
        ]
        for reviewers, needle in bad:
            with self.subTest(reviewers=reviewers):
                with self.assertRaisesRegex(ValueError, needle):
                    probe_reviewers(reviewers, call=fake)
        self.assertEqual(called, [])

    def test_invalid_limits_rejected_before_any_call(self):
        called = []

        def fake(messages, **kw):
            called.append(1)
            return ChatResult(content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=1)

        for kwargs, needle in [
            ({"timeout": float("nan")}, "timeout"),
            ({"timeout": float("inf")}, "timeout"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": True}, "timeout"),
            ({"max_tokens": 0}, "max_tokens"),
            ({"max_tokens": True}, "max_tokens"),
        ]:
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, needle):
                    probe_reviewers([R1], call=fake, **kwargs)
        self.assertEqual(called, [])
        # 批次 AD：非 callable 的 call 必须在发起任何调用前抛 ValueError
        for bad_call in (123, "not-callable", {"x": 1}, []):
            with self.assertRaisesRegex(ValueError, "call"):
                probe_reviewers([R1], call=bad_call)
        self.assertEqual(called, [])

        # 批次 V：预检报告记录探测时的 timeout / max_tokens，供批量阶段核对 token 上限落差
        n_before_v = len(called)
        rep_v = probe_reviewers([R1], call=fake, timeout=12.5, max_tokens=333)
        self.assertEqual(len(called), n_before_v + 1)
        self.assertEqual(rep_v["timeout"], 12.5)
        self.assertEqual(rep_v["max_tokens"], 333)
        txt_v = render_probe_text(rep_v)
        self.assertIn("max_tokens=333", txt_v)
        self.assertIn("timeout=12.5s", txt_v)
        self.assertNotIn("max_tokens", render_probe_text({"results": []}))
        json.dumps(rep_v, allow_nan=False)

        # 批次 AL：超大 int timeout/max_tokens 抛预期 ValueError 而非 OverflowError，错误回显不再崩溃
        _al_called_before = len(called)
        for bad_kw, msg_kw in [
            ({"timeout": 10**5000}, "预检 timeout 必须是有限正数"),
            ({"max_tokens": 10**5000}, "预检 max_tokens 必须是正整数"),
        ]:
            with self.assertRaises(ValueError) as ctx_lim:
                probe_reviewers([R1], call=fake, **bad_kw)
            self.assertIn(msg_kw, str(ctx_lim.exception))
        self.assertEqual(len(called), _al_called_before)  # 未发起任何新调用

        # 模拟服务端元数据/错误信息携带孤立代理字符（正文严格为 OK 满足探针词匹配）
        def surrogate_reply(messages, **kw):
            return ChatResult(
                content="OK", model="model\ud800", provider=kw["provider"],
                elapsed_ms=1, raw_finish_reason="stop\ud800", usage={"\ud800tok": 5},
            )

        rep_sur = probe_reviewers([R1], call=surrogate_reply, timeout=5)
        self.assertTrue(rep_sur["results"][0]["ok"])
        _ = json.dumps(rep_sur, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.assertNotIn("\ud800", json.dumps(rep_sur, ensure_ascii=False))

        from assertboard.llm.provider import LLMError as _LLME_al

        def surrogate_err_call(messages, **kw):
            raise _LLME_al("401 无效\ud800密钥 sk-test-secret-1234567890")

        rep_serr = probe_reviewers([R1], call=surrogate_err_call, timeout=5)
        self.assertFalse(rep_serr["results"][0]["ok"])
        self.assertNotIn("sk-test-secret", json.dumps(rep_serr, ensure_ascii=False))
        _ = json.dumps(rep_serr, ensure_ascii=False, allow_nan=False).encode("utf-8")

        class _BrokenStrErr(Exception):
            def __str__(self) -> str:
                raise RuntimeError("__str__ broken")

        def broken_call(messages, **kw):
            raise _BrokenStrErr("x")

        rep_br = probe_reviewers([R1], call=broken_call, timeout=5)
        self.assertFalse(rep_br["results"][0]["ok"])
        self.assertTrue(rep_br["results"][0]["error"])
        _ = json.dumps(rep_br, ensure_ascii=False, allow_nan=False).encode("utf-8")

        # check_reviewer_configs 对损坏 __str__ 异常也不外抛
        from unittest import mock as _mock_cfg_al
        from assertboard.llm.preflight import check_reviewer_configs
        with _mock_cfg_al.patch("assertboard.llm.preflight.resolve_config", side_effect=_BrokenStrErr()):
            cfg_br = check_reviewer_configs([R1])
        self.assertFalse(cfg_br["results"][0]["config_ok"])
        _ = json.dumps(cfg_br, ensure_ascii=False, allow_nan=False).encode("utf-8")

    def test_empty_reply_is_treated_as_failure(self):
        def fake(messages, **kw):
            return ChatResult(
                content="   ",
                model=kw["model"],
                provider=kw["provider"],
                elapsed_ms=5,
            )

        report = probe_reviewers([R1], call=fake)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failed"], 1)
        self.assertIn("空内容", report["results"][0]["error"])

    def test_malformed_result_object_marks_failed_without_aborting_others(self):
        class Broken:
            @property
            def content(self):
                raise RuntimeError("bad payload")

        def fake(messages, **kw):
            if kw["provider"] == R1.provider:
                return Broken()
            return ChatResult(
                content="OK",
                model=kw["model"],
                provider=kw["provider"],
                elapsed_ms=7,
            )

        report = probe_reviewers([R1, R2], call=fake)
        by_name = {r["reviewer"]: r for r in report["results"]}
        self.assertFalse(by_name[R1.name]["ok"])
        self.assertIn("结构异常", by_name[R1.name]["error"])
        self.assertTrue(by_name[R2.name]["ok"])
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["failed"], 1)

    def test_non_string_fields_and_non_dict_usage_are_normalized(self):
        class Odd:
            content = 123
            model = None
            raw_finish_reason = 456
            elapsed_ms = "oops"
            usage = ["not", "a", "dict"]

        report = probe_reviewers([R1], call=lambda messages, **kw: Odd())
        item = report["results"][0]
        self.assertFalse(item["ok"])
        self.assertIn("空内容", item["error"])
        self.assertEqual(item["model_seen"], "")
        self.assertEqual(item["finish_reason"], "")
        self.assertEqual(item["usage"], {})
        self.assertGreaterEqual(item["elapsed_ms"], 0)
        # 批次 AD：__int__ 抛错/超大整数 elapsed_ms 仅回退实测耗时，不抹杀有效 OK 回复
        class BadIntFloat(float):
            def __int__(self):
                raise RuntimeError("int conversion boom")
        for weird_ms in (BadIntFloat(5.0), 10**400, float("inf")):
            odd_ok = type("OddOk", (), {
                "content": "OK", "model": "m", "raw_finish_reason": "stop",
                "elapsed_ms": weird_ms, "usage": {},
            })()
            rep_ok = probe_reviewers([R1], call=lambda messages, _o=odd_ok, **kw: _o)
            it_ok = rep_ok["results"][0]
            self.assertTrue(it_ok["ok"], repr(it_ok))
            self.assertIs(type(it_ok["elapsed_ms"]), int)
            self.assertGreaterEqual(it_ok["elapsed_ms"], 0)
        from assertboard.llm.preflight import _detect_non_model_reply
        with patch("assertboard.llm.preflight.json.dumps", side_effect=RecursionError("nest boom")):
            gw_msg = _detect_non_model_reply('{"error": "gateway error detail"}')
        self.assertIn("error", gw_msg)

    def test_unexpected_exception_does_not_abort_other_reviewers(self):
        def fake(messages, **kw):
            if kw["provider"] == R1.provider:
                raise RuntimeError("boom")
            return ChatResult(
                content="OK",
                model=kw["model"],
                provider=kw["provider"],
                elapsed_ms=7,
            )

        report = probe_reviewers([R1, R2], call=fake)
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["failed"], 1)
        self.assertFalse(report["ok"])
        self.assertIn("RuntimeError", report["results"][0]["error"])

        # 错误文本中的密钥 / Bearer token / URL 口令必须脱敏后才落盘或打印
        secret = "sk-PREFLIGHT-SECRET-9876543210"

        def leaky(messages, **kw):
            raise LLMError(
                f"HTTP 401 failed Authorization: Bearer {secret} "
                f"https://user:pass@gw.example/v1?api_key={secret}"
            )

        leak_rep = probe_reviewers([R1], call=leaky)
        leaked_blob = json.dumps(leak_rep, ensure_ascii=False) + render_probe_text(leak_rep)
        self.assertNotIn(secret, leaked_blob)
        self.assertNotIn("user:pass@", leaked_blob)
        self.assertIn("***REDACTED***", leak_rep["results"][0]["error"])

        # 默认 chat 通路必须显式关闭隐式传输重试（transport_retries=0），保证每家只发 1 次
        seen_kw = []

        def spy(messages, **kw):
            seen_kw.append(kw)
            return ChatResult(
                content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=1
            )

        with patch("assertboard.llm.preflight.chat", spy):
            ok_rep = probe_reviewers([R1, R2])
        self.assertTrue(ok_rep["ok"])
        self.assertEqual(len(seen_kw), 2)
        self.assertTrue(all(k.get("transport_retries") == 0 for k in seen_kw))

    def test_cli_writes_json_and_returns_zero_when_all_pass(self):
        from assertboard.cli import main

        def fake(messages, **kw):
            return ChatResult(
                content="OK",
                model=kw["model"],
                provider=kw["provider"],
                elapsed_ms=9,
                usage={"total_tokens": 12},
            )

        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "sub", "probe.json")
            with patch("assertboard.llm.preflight.chat", fake):
                code = main(
                    [
                        "probe-reviewers",
                        "--reviewer",
                        R1.name,
                        "--reviewer",
                        R2.name,
                        "--json",
                        out,
                        "--quiet",
                    ]
                )
            self.assertEqual(code, 0)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            self.assertTrue(data["ok"])
            self.assertEqual(data["passed"], 2)
            self.assertEqual([r["reviewer"] for r in data["results"]], [R1.name, R2.name])

    def test_cli_returns_nonzero_on_failure_and_two_on_bad_args(self):
        from assertboard.cli import main

        def fake(messages, **kw):
            raise LLMError("HTTP 402: 余额不足")

        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "probe.json")
            with patch("assertboard.llm.preflight.chat", fake):
                code = main(
                    [
                        "probe-reviewers",
                        "--reviewer",
                        R1.name,
                        "--json",
                        out,
                        "--quiet",
                    ]
                )
            self.assertEqual(code, 1)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            self.assertFalse(data["ok"])
            self.assertEqual(data["quota_exhausted"], [R1.name])

        # 单复核员在预检里合法；无 --reviewer 或未知厂商才算参数错误
        code = main(["probe-reviewers"])
        self.assertEqual(code, 2)

        # --manifest 与 --check-config（全程禁止网络请求与 chat 调用）
        from pathlib import Path
        from assertboard.llm.provider import PROVIDERS

        def forbidden_net(*a, **kw):
            raise AssertionError("network/chat must NOT be called in offline --check-config")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            mpath = tmp_p / "manifest.json"
            mpath.write_text(
                json.dumps({"reviewers": [R1.name, R2.name]}), encoding="utf-8"
            )
            cfg_json = tmp_p / "cfg.json"
            key1 = PROVIDERS[R1.provider].key_env
            key2 = PROVIDERS[R2.provider].key_env
            env_ok = dict(os.environ)
            env_ok[key1] = "sk-offline-secret-key-111"
            env_ok[key2] = "sk-offline-secret-key-222"
            with patch.dict(os.environ, env_ok, clear=True), patch(
                "urllib.request.urlopen", side_effect=forbidden_net
            ), patch("assertboard.llm.preflight.chat", side_effect=forbidden_net):
                rc_ok = main(
                    ["probe-reviewers", "--manifest", str(mpath), "--check-config", "--json", str(cfg_json)]
                )
            self.assertEqual(rc_ok, 0)
            raw_cfg_text = cfg_json.read_text(encoding="utf-8")
            self.assertNotIn("sk-offline-secret-key-111", raw_cfg_text)
            self.assertNotIn("sk-offline-secret-key-222", raw_cfg_text)
            cfg_data = json.loads(raw_cfg_text)
            self.assertTrue(cfg_data["ok"])
            self.assertEqual(cfg_data["mode"], "offline_config_check")
            self.assertEqual(cfg_data["ready"], 2)
            self.assertTrue(all(r["config_ok"] for r in cfg_data["results"]))
            self.assertTrue(all(r["key_env"] for r in cfg_data["results"]))

            # 通用 ASSERTBOARD_LLM_API_KEY / 全局 BASE_URL 覆盖：给出非阻断告警与来源溯源，不泄露 Key 明文
            env_override = dict(env_ok)
            env_override["ASSERTBOARD_LLM_API_KEY"] = "sk-generic-shared-key-999"
            env_override["ASSERTBOARD_LLM_BASE_URL"] = "https://shared-gw.example.com/v1"
            env_override.pop(f"ASSERTBOARD_LLM_BASE_URL_{R1.provider.upper()}", None)
            env_override.pop(f"ASSERTBOARD_LLM_BASE_URL_{R2.provider.upper()}", None)
            with patch.dict(os.environ, env_override, clear=True), patch(
                "urllib.request.urlopen", side_effect=forbidden_net
            ):
                rc_ov = main(
                    ["probe-reviewers", "--manifest", str(mpath), "--check-config", "--json", str(cfg_json), "--quiet"]
                )
            self.assertEqual(rc_ov, 0)
            ov_text = cfg_json.read_text(encoding="utf-8")
            self.assertNotIn("sk-generic-shared-key-999", ov_text)
            self.assertNotIn("sk-offline-secret-key-111", ov_text)
            ov_data = json.loads(ov_text)
            self.assertTrue(ov_data["ok"])
            self.assertTrue(ov_data["warnings"])
            self.assertTrue(any("ASSERTBOARD_LLM_API_KEY" in w for w in ov_data["warnings"]))
            self.assertTrue(any("ASSERTBOARD_LLM_BASE_URL" in w for w in ov_data["warnings"]))
            self.assertTrue(all(r["key_env_used"] == "ASSERTBOARD_LLM_API_KEY" for r in ov_data["results"]))
            self.assertTrue(all(r["base_url_host"] == "shared-gw.example.com" for r in ov_data["results"]))
            self.assertTrue(all(r["base_url_source"] == "ASSERTBOARD_LLM_BASE_URL" for r in ov_data["results"]))
            # 预期 key_env 仍为各家专属变量名，用于提示用户哪个变量被通用变量盖掉
            self.assertEqual(ov_data["results"][0]["key_env"], key1)

            # check_reviewer_configs 入参非法抛 ValueError
            from assertboard.llm.preflight import check_reviewer_configs
            with self.assertRaises(ValueError):
                check_reviewer_configs([])
            with self.assertRaises(ValueError):
                check_reviewer_configs([R1, R1])
            with self.assertRaises(ValueError):
                check_reviewer_configs(["not-a-reviewer"])

            # 批次 S 补充：API Key 复制粘贴污染（零宽字符/成对引号）自动净化 + 引号包裹 URL 端点绑定一致
            # + Bearer 前缀/内嵌换行/非 ASCII 全角字符前置拒绝且零网络外呼
            from assertboard.llm.provider import chat as _chat_s, resolve_config as _rc_s, LLMError as _LE_s
            from assertboard.llm.preflight import current_base_urls_by_reviewer as _cur_urls_s

            good_key1 = "sk-cleaned-key-1234567890"
            env_dirty_ok = dict(env_ok)
            env_dirty_ok[key1] = f'"{good_key1}"\u200b'  # 首尾引号 + 零宽空格，应自动净化且给出非阻断告警
            env_dirty_ok[key2] = f"'{good_key1}-2'"  # 单引号包裹，自动净化
            env_dirty_ok.pop("ASSERTBOARD_LLM_API_KEY", None)
            env_dirty_ok[f"ASSERTBOARD_LLM_BASE_URL_{R1.provider.upper()}"] = (
                '"https://relay-s.example.com/v1"\u200b'
            )
            env_dirty_ok[f"ASSERTBOARD_LLM_BASE_URL_{R2.provider.upper()}"] = "https://relay-z.example.com/v1"
            with patch.dict(os.environ, env_dirty_ok, clear=True), patch(
                "urllib.request.urlopen", side_effect=forbidden_net
            ), patch("assertboard.llm.preflight.chat", side_effect=forbidden_net):
                cc_dirty = check_reviewer_configs([R1, R2])
                self.assertTrue(cc_dirty["ok"], cc_dirty)
                self.assertTrue(all(r["config_ok"] for r in cc_dirty["results"]))
                self.assertTrue(
                    any(key1 in w and "引号或零宽" in w for w in cc_dirty["warnings"]),
                    cc_dirty["warnings"],
                )
                self.assertFalse(any(good_key1 in w for w in cc_dirty["warnings"]))
                # base_url 引号与零宽字符净化后，current_base_urls_by_reviewer 与 resolve_config 一致
                cur_urls = _cur_urls_s([R1, R2])
                self.assertEqual(cur_urls[R1.name], "https://relay-s.example.com/v1")
                self.assertEqual(cur_urls[R2.name], "https://relay-z.example.com/v1")
                _spec1, base1, model1_clean, key_res1 = _rc_s(provider=R1.provider, model=R1.model)
                self.assertEqual(key_res1, good_key1)
                self.assertEqual(base1, cur_urls[R1.name])

                # 通过 chat() 实际发出的 Authorization 头验证净化后的 Key 真正生效（mock urlopen 零外呼）
                seen_auth_s = []

                class _RespS:
                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                    def read(self):
                        return json.dumps({
                            "model": R1.model,
                            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                        }).encode("utf-8")

                def fake_uo_s(req, timeout=None):
                    seen_auth_s.append(req.get_header("Authorization"))
                    return _RespS()

                with patch("urllib.request.urlopen", side_effect=fake_uo_s):
                    _chat_s(
                        [{"role": "user", "content": "hi"}],
                        provider=R1.provider, model=R1.model, transport_retries=0, timeout=2,
                    )
                self.assertEqual(seen_auth_s, [f"Bearer {good_key1}"])

            # 模型名带零宽字符亦被净化
            with patch.dict(os.environ, env_ok, clear=True):
                _sp_m, _b_m, mod_cleaned, _k_m = _rc_s(
                    provider=R1.provider, model=f"  {R1.model}\u200b"
                )
                self.assertEqual(mod_cleaned, R1.model)

            # 不可自动净化的错误格式：Bearer 前缀 / 内嵌换行或空格 / 中文全角标点 → 离线预检拒绝且不发网络请求
            bad_keys = (
                (f"Bearer {good_key1}", "Bearer"),
                (f"{good_key1[:10]}\n{good_key1[10:]}", "空白或换行"),
                (f"{good_key1} extra", "空白或换行"),
                ("“sk-fullwidth-quote”", "非 ASCII"),
            )
            for bad_k, needle in bad_keys:
                env_bad_k = dict(env_ok)
                env_bad_k[key1] = bad_k
                env_bad_k.pop("ASSERTBOARD_LLM_API_KEY", None)
                with self.subTest(bad_key_kind=needle):
                    with patch.dict(os.environ, env_bad_k, clear=True), patch(
                        "urllib.request.urlopen", side_effect=forbidden_net
                    ), patch("assertboard.llm.preflight.chat", side_effect=forbidden_net):
                        with self.assertRaisesRegex(_LE_s, needle):
                            _rc_s(provider=R1.provider)
                        cc_bad = check_reviewer_configs([R1, R2])
                        self.assertFalse(cc_bad["ok"])
                        r1_item = next(r for r in cc_bad["results"] if r["reviewer"] == R1.name)
                        r2_item = next(r for r in cc_bad["results"] if r["reviewer"] == R2.name)
                        self.assertFalse(r1_item["config_ok"])
                        self.assertIn(needle, r1_item["error"])
                        self.assertTrue(r2_item["config_ok"])
                        # 落盘 JSON 不泄露密钥内容（含去换行拼接片段）
                        err_blob = json.dumps(cc_bad, ensure_ascii=False)
                        self.assertNotIn(good_key1[:10] + "\n", err_blob)
                        if "fullwidth" in bad_k:
                            self.assertNotIn("fullwidth", err_blob)

            # resolve_config 显式参数里带 Bearer 前缀也直接报清晰错误
            with patch.dict(os.environ, env_ok, clear=True):
                with self.assertRaisesRegex(_LE_s, "Bearer"):
                    _rc_s(provider=R1.provider, api_key=f"Bearer {good_key1}")

            # 批次 N：probe_reviewers 记录去敏 base_url 并与 current_base_urls_by_reviewer 对齐，绝不泄露 URL 内嵌密码/query token
            from assertboard.llm.preflight import current_base_urls_by_reviewer, probe_reviewers
            from assertboard.llm.provider import ChatResult as _CR

            env_ep = {
                "ASSERTBOARD_LLM_BASE_URL_MINIMAX": "https://user:pw-secret@relay-gw.example.com/v1/chat/completions?token=qwerty",
                "ASSERTBOARD_LLM_BASE_URL": "https://global-gw.example.com/v1",
            }
            with patch.dict(os.environ, env_ep, clear=True), patch(
                "urllib.request.urlopen", side_effect=forbidden_net
            ):
                cur_urls = current_base_urls_by_reviewer([R1, R2, Reviewer("minimax", "MiniMax-M2")])
                self.assertEqual(cur_urls[R1.name], "https://global-gw.example.com/v1")
                mm_key = "minimax/MiniMax-M2"
                self.assertEqual(cur_urls[mm_key], "https://relay-gw.example.com/v1")
                pr_ep = probe_reviewers(
                    [Reviewer("minimax", "MiniMax-M2"), R1],
                    call=lambda m, **kw: _CR(
                        content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=1
                    ),
                )
            self.assertTrue(pr_ep["ok"])
            self.assertEqual(pr_ep["results"][0]["base_url"], "https://relay-gw.example.com/v1")
            self.assertEqual(pr_ep["results"][0]["base_url_host"], "relay-gw.example.com")
            self.assertEqual(pr_ep["results"][1]["base_url"], "https://global-gw.example.com/v1")
            pr_dump = json.dumps(pr_ep, ensure_ascii=False)
            self.assertNotIn("pw-secret", pr_dump)
            self.assertNotIn("token=qwerty", pr_dump)
            # 批次 BG：有效端点在 resolve_config / preflight / chat 三处完全一致；
            # 非法端口/空主机名/含空白路径统一在 resolve_config 阶段报 LLMError；大小写厂商名正确识别专属 Key。
            from assertboard.llm.provider import chat as _chat_bg, resolve_config as _rc_bg
            from assertboard.llm.preflight import check_reviewer_configs as _crc_bg
            from assertboard.llm.provider import LLMError as _LE_bg

            env_bg_clean = {
                k: v for k, v in os.environ.items()
                if not k.startswith("ASSERTBOARD_LLM_") and not k.endswith("_API_KEY")
            }
            for dirty_bu in (
                "https://user:pw@relay-gw.example.com/v1/chat/completions?token=sec",
                "https://relay-gw.example.com/v1?token=sec",
                "https://relay-gw.example.com/v1#frag",
                "https://relay-gw.example.com/v1/chat/completions/?x=1#y",
            ):
                req_urls: list[str] = []

                class _RespBg:
                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False

                    def read(self, n=-1):
                        return b'{"choices":[{"message":{"content":"OK"},"finish_reason":"stop"}],"model":"m","usage":{"total_tokens":5}}'

                def _fake_open_bg(req, timeout=None, _bag=req_urls):
                    _bag.append(req.full_url)
                    return _RespBg()

                env_bg = dict(
                    env_bg_clean,
                    MINIMAX_API_KEY="dummy-bg-key-123456",
                    ASSERTBOARD_LLM_BASE_URL_MINIMAX=dirty_bu,
                )
                rv_mm = Reviewer("minimax", "MiniMax-M2")
                with patch.dict(os.environ, env_bg, clear=True), patch(
                    "urllib.request.urlopen", side_effect=_fake_open_bg
                ):
                    clean_exp = current_base_urls_by_reviewer([rv_mm])[rv_mm.name]
                    _sp_bg, rc_base_bg, _m_bg, _k_bg = _rc_bg(provider=rv_mm.provider, model=rv_mm.model)
                    pf_bg = probe_reviewers([rv_mm])
                    _chat_bg(
                        [{"role": "user", "content": "ping"}],
                        provider=rv_mm.provider, model=rv_mm.model, transport_retries=0,
                    )
                self.assertEqual(rc_base_bg, clean_exp)
                self.assertEqual(pf_bg["results"][0]["base_url"], clean_exp)
                self.assertTrue(pf_bg["ok"])
                self.assertEqual(req_urls[0], clean_exp + "/chat/completions")
                self.assertEqual(req_urls[-1], clean_exp + "/chat/completions")

            for bad_bu in (
                "https://relay.example.com:99999/v1",
                "https://relay.example.com:0/v1",
                "https://relay.example.com:abc/v1",
                "https://:8443/v1",
                "http://:8080/v1",
                "https://relay.example.com/v 1",
            ):
                env_bad_bg = dict(env_bg_clean, DEEPSEEK_API_KEY="dummy-bg-key-123456")
                with patch.dict(os.environ, env_bad_bg, clear=True):
                    with self.assertRaisesRegex(_LE_bg, "模型端点地址无效"):
                        _rc_bg(provider="deepseek", model="deepseek-chat", base_url=bad_bu)
                with patch.dict(
                    os.environ,
                    dict(env_bad_bg, ASSERTBOARD_LLM_BASE_URL_DEEPSEEK=bad_bu),
                    clear=True,
                ):
                    self.assertFalse(_crc_bg([R1])["results"][0]["config_ok"])

            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "dummy-bg-key-123456"}, clear=True):
                crc_case = _crc_bg([Reviewer("DeepSeek", "deepseek-chat")])["results"][0]
                self.assertTrue(crc_case["config_ok"])
                self.assertEqual(crc_case["key_env_used"], "DEEPSEEK_API_KEY")
            with self.assertRaises(ValueError):
                current_base_urls_by_reviewer([])
            with self.assertRaises(ValueError):
                current_base_urls_by_reviewer([R1, R1])

            # 缺任一厂商 API Key 环境变量时退出码 1 且不发送任何请求
            env_missing = dict(os.environ)
            for k in (key1, key2, "ASSERTBOARD_LLM_API_KEY", "ASSERTBOARD_LLM_BASE_URL"):
                env_missing.pop(k, None)
            with patch.dict(os.environ, env_missing, clear=True), patch(
                "urllib.request.urlopen", side_effect=forbidden_net
            ), patch("assertboard.llm.preflight.chat", side_effect=forbidden_net):
                rc_miss = main(
                    [
                        "probe-reviewers", "--reviewer", R1.name, "--check-config",
                        "--json", str(cfg_json), "--quiet",
                    ]
                )
            self.assertEqual(rc_miss, 1)
            self.assertFalse(json.loads(cfg_json.read_text(encoding="utf-8"))["ok"])

        # 批次 AK：--check-config 写盘遇 ValueError（如 UnicodeEncodeError）时返回 2 而非让异常逃逸
        import io as _io_ak
        from contextlib import redirect_stderr as _rse_ak
        with tempfile.TemporaryDirectory() as tmp_w:
            cfg_target = str(Path(tmp_w) / "cfg.json")
            for exc_w in (ValueError("encode failure"), OSError("disk full")):
                err_w = _io_ak.StringIO()
                with patch("assertboard.cli._write_text_atomic", side_effect=exc_w), _rse_ak(err_w):
                    rc_w = main(
                        [
                            "probe-reviewers", "--reviewer", R1.name, "--check-config",
                            "--json", cfg_target,
                        ]
                    )
                self.assertEqual(rc_w, 2)
                self.assertIn("离线配置检查记录写入失败", err_w.getvalue())
                err_w.getvalue().encode("utf-8")

        # --manifest 联网预检走 manifest 复核员；非法组合/坏 manifest 在调用前返回 2
        called_models = []

        def fake_manifest_call(messages, **kw):
            called_models.append(kw["model"])
            return ChatResult(content="OK", model=kw["model"], provider=kw["provider"], elapsed_ms=5)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            mpath = tmp_p / "manifest.json"
            mpath.write_text(
                json.dumps({"reviewers": [R1.name, R2.name]}), encoding="utf-8"
            )
            out_pf = tmp_p / "pf.json"
            with patch("assertboard.llm.preflight.chat", side_effect=fake_manifest_call):
                rc_pf = main(
                    ["probe-reviewers", "--manifest", str(mpath), "--json", str(out_pf), "--quiet"]
                )
                self.assertEqual(rc_pf, 0)
                self.assertEqual(called_models, [R1.model, R2.model])
                # 互斥：--manifest 与 --reviewer 同时给 → 2，不发请求
                self.assertEqual(
                    main(["probe-reviewers", "--manifest", str(mpath), "--reviewer", R1.name]),
                    2,
                )
                self.assertEqual(len(called_models), 2)

            for bad_payload in (
                {"reviewers": "bad"},
                {"reviewers": [123, R1.name]},
                {"reviewers": ["unknownprov/model-x"]},
                {"reviewers": [R1.name, R1.name]},
                [],
            ):
                bad_m = tmp_p / "bad.json"
                bad_m.write_text(json.dumps(bad_payload), encoding="utf-8")
                with self.subTest(bad=bad_payload):
                    self.assertEqual(main(["probe-reviewers", "--manifest", str(bad_m)]), 2)
            self.assertEqual(
                main(["probe-reviewers", "--manifest", str(tmp_p / "nope.json")]), 2
            )
            self.assertEqual(len(called_models), 2)


    def test_cli_rejects_invalid_limits_before_any_call(self):
        from assertboard.cli import main

        def fake(messages, **kw):
            raise AssertionError("model should not be called for invalid limits")

        with patch("assertboard.llm.preflight.chat", fake):
            for extra in (
                ["--timeout", "nan"],
                ["--timeout", "0"],
                ["--max-tokens", "0"],
                ["--max-tokens", "-5"],
            ):
                with self.subTest(extra=extra):
                    code = main(
                        ["probe-reviewers", "--reviewer", R1.name, "--quiet", *extra]
                    )
                    self.assertEqual(code, 2)

    def test_cli_probe_record_write_error_returns_two(self):
        from assertboard.cli import main

        def fake(messages, **kw):
            raise AssertionError("model should not be called for an invalid output path")

        with tempfile.TemporaryDirectory() as tmp:
            with patch("assertboard.llm.preflight.chat", fake):
                code = main(
                    ["probe-reviewers", "--reviewer", R1.name, "--json", tmp, "--quiet"]
                )
            self.assertEqual(code, 2)
            self.assertTrue(os.path.isdir(tmp))

        # 防覆盖输入清单与禁写 cases/ 目录：联网与 --check-config 两种模式都必须在调用前返回 2
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            mp = Path(tmp) / "manifest.json"
            mp.write_text('{"reviewers": ["deepseek/deepseek-chat"], "sentinel": 1}', encoding="utf-8")
            orig_text = mp.read_text(encoding="utf-8")
            alias_same = str(Path(tmp) / "." / "manifest.json")
            cases_out = str(Path(tmp) / "cases" / "demo" / "probe.json")
            for extra in (
                ["--manifest", str(mp), "--json", alias_same, "--quiet"],
                ["--manifest", str(mp), "--json", alias_same, "--check-config", "--quiet"],
                ["--reviewer", R1.name, "--json", cases_out, "--quiet"],
                ["--reviewer", R1.name, "--json", cases_out, "--check-config", "--quiet"],
            ):
                with self.subTest(protect=extra[:3]), patch("assertboard.llm.preflight.chat", fake):
                    self.assertEqual(main(["probe-reviewers", *extra]), 2)
            self.assertEqual(mp.read_text(encoding="utf-8"), orig_text)
            self.assertFalse(os.path.exists(cases_out))


class TestRenderProbeTextMalformed(unittest.TestCase):
    """预检摘要渲染遇到畸形/缺字段报告时不能崩溃。"""

    def test_malformed_results_and_quota_do_not_crash(self):
        text = render_probe_text({
            "probe_version": "v1",
            "ok": False,
            "quota_exhausted": "not-a-list",
            "results": [None, 5, {"reviewer": "a/b", "ok": True, "reply": 123},
                        {"reviewer": "c/d", "ok": False, "error": 500}],
        })
        self.assertIn("NOT_READY", text)
        self.assertIn("a/b", text)
        self.assertIn("回复 '123'", text)
        self.assertIn("c/d", text)
        self.assertIn("500", text)
        self.assertNotIn("not-a-list", text)
        # 批次 AD：畸形报告中的超大整数/非有限 timeout 与 max_tokens 不抛 OverflowError/ValueError
        for bad_to in (10**400, float("nan"), float("inf")):
            t_safe = render_probe_text({
                "ok": True, "timeout": bad_to, "max_tokens": 10**5000,
                "results": [{"reviewer": "r", "ok": True, "elapsed_ms": 1}],
            })
            self.assertIn("READY", t_safe)
            self.assertIn("timeout=?s", t_safe)

    def test_non_dict_report_renders_not_ready(self):
        text = render_probe_text(None)  # type: ignore[arg-type]
        self.assertIn("NOT_READY", text)
        # 批次 AL：render_probe_text 对超大 int reply/error/quota 与孤立代理字符串均可安全渲染
        text_huge = render_probe_text({
            "ok": False,
            "ready": False,
            "quota_exhausted": [10**5000, "b/b"],
            "results": [
                {"reviewer": "a/a\ud800", "ok": True, "reply": 10**5000, "elapsed_ms": 12},
                {"reviewer": "b/b", "ok": False, "error": 10**5000, "skipped_reason": "quota\ud800"},
            ],
        })
        self.assertIsInstance(text_huge, str)
        _ = text_huge.encode("utf-8")


if __name__ == "__main__":
    unittest.main()