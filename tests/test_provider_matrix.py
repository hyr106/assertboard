"""验证 16 家主流大模型厂商（含本地零成本 Ollama）统一 OpenAI 兼容接入矩阵。"""

from __future__ import annotations

import http.client
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from assertboard.doctor import run_doctor  # noqa: E402
from assertboard.llm.provider import LLMError, PROVIDERS, chat, resolve_config  # noqa: E402


class _FakeHttpResponse(io.BytesIO):
    def __init__(self, payload: dict) -> None:
        super().__init__(json.dumps(payload).encode("utf-8"))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False


class TestProviderMatrix16Vendors(unittest.TestCase):
    def test_at_least_16_mainstream_vendors_registered(self) -> None:
        self.assertGreaterEqual(len(PROVIDERS), 16)
        expected = {
            "deepseek",
            "dashscope",
            "zhipu",
            "moonshot",
            "openai",
            "anthropic",
            "minimax",
            "gemini",
            "volcengine",
            "hunyuan",
            "stepfun",
            "siliconflow",
            "openrouter",
            "xai",
            "ollama",
            "zeoapi",
        }
        self.assertTrue(expected.issubset(set(PROVIDERS.keys())))

    def test_every_vendor_resolves_and_supports_per_vendor_base_url(self) -> None:
        clean_env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        for name, spec in PROVIDERS.items():
            custom_url = f"https://gateway.example.test/{name}/v1"
            env = dict(clean_env)
            env[spec.key_env] = f"dummy-token-{name}"
            env[f"ASSERTBOARD_LLM_BASE_URL_{name.upper()}"] = custom_url
            with mock.patch.dict(os.environ, env, clear=True):
                got_spec, got_base, got_model, got_key = resolve_config(provider=name)
                self.assertEqual(got_spec.name, name)
                self.assertEqual(got_base, custom_url)
                self.assertEqual(got_model, spec.default_model)
                self.assertEqual(got_key, f"dummy-token-{name}")

    def test_ollama_works_without_api_key_and_does_not_hijack_auto_infer(self) -> None:
        clean_env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        with mock.patch.dict(os.environ, clean_env, clear=True):
            # 显式指定 ollama 免 key
            spec, base, model, key = resolve_config(provider="ollama")
            self.assertEqual(spec.name, "ollama")
            self.assertEqual(base, "http://localhost:11434/v1")
            self.assertEqual(model, "qwen2.5:14b")
            self.assertTrue(bool(key))
            # 未指定任何厂商且无 key 时仍须报错，不能静默回落到 ollama
            with self.assertRaises(LLMError):
                resolve_config()

    def test_generic_or_explicit_key_without_provider_reports_missing_provider(self) -> None:
        clean_env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env = dict(clean_env)
        env["ASSERTBOARD_LLM_API_KEY"] = "dummy-generic-key"
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(LLMError, "未指定厂商"):
                resolve_config()
        with mock.patch.dict(os.environ, clean_env, clear=True):
            with self.assertRaisesRegex(LLMError, "未指定厂商"):
                resolve_config(api_key="dummy-explicit-key")

    def test_chat_dispatches_uniformly_across_all_16_vendors(self) -> None:
        clean_env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        for name, spec in PROVIDERS.items():
            captured_urls: list[str] = []

            def _fake_urlopen(
                req, timeout=120.0, *, captured_urls=captured_urls, spec=spec
            ):
                captured_urls.append(req.full_url)
                return _FakeHttpResponse(
                    {
                        "model": spec.default_model,
                        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                        "usage": {"total_tokens": 12},
                    }
                )

            env = dict(clean_env)
            if spec.requires_api_key:
                env[spec.key_env] = f"dummy-token-{name}"
            with mock.patch.dict(os.environ, env, clear=True):
                with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                    res = chat(
                        [{"role": "user", "content": "ping"}],
                        provider=name,
                        timeout=5.0,
                    )
            self.assertEqual(res.provider, name)
            self.assertEqual(res.content, "ok")
            self.assertEqual(captured_urls, [f"{spec.base_url.rstrip('/')}/chat/completions"])

    def test_full_chat_completions_base_url_is_normalized(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env["ZEOAPI_API_KEY"] = "dummy-token"
        payload = {
            "model": "gpt-6.2-astra",
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 1},
        }
        captured = []

        def fake_urlopen(req, timeout=120.0):
            captured.append(req.full_url)
            return _FakeHttpResponse(payload)

        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                chat(
                    [{"role": "user", "content": "ping"}],
                    provider="zeoapi",
                    base_url="https://gateway.example.test/v1/chat/completions/",
                )
        self.assertEqual(captured, ["https://gateway.example.test/v1/chat/completions"])

    def test_invalid_transport_retries_falls_back_and_url_timeout_is_reported(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env["DEEPSEEK_API_KEY"] = "dummy-token"
        payload = {
            "model": "deepseek-chat",
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 1},
        }
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(payload)):
                res = chat([{"role": "user", "content": "ping"}],
                           provider="deepseek", transport_retries="not-a-number")
            self.assertEqual(res.content, "ok")
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=urllib.error.URLError(TimeoutError("timed out")),
            ):
                with self.assertRaisesRegex(LLMError, "模型调用超时"):
                    chat([{"role": "user", "content": "ping"}],
                         provider="deepseek", transport_retries=0, timeout=0.01)

            # 批次 AM：transport_retries=inf 回退默认重试而非 OverflowError；chat 参数超大 int 统一 LLMError
            with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(payload)):
                res_inf = chat([{"role": "user", "content": "ping"}],
                               provider="deepseek", transport_retries=float("inf"))
            self.assertEqual(res_inf.content, "ok")
            for _bad_kw_pm, _kw_name_pm in [
                ({"timeout": 10**5000}, "timeout"),
                ({"temperature": 10**5000}, "temperature"),
                ({"max_tokens": 10**5000}, "max_tokens"),
            ]:
                with mock.patch("urllib.request.urlopen") as _m_open_pm:
                    with self.assertRaises(LLMError) as _ctx_pm:
                        chat([{"role": "user", "content": "ping"}],
                             provider="deepseek", transport_retries=0, **_bad_kw_pm)
                    self.assertIn(_kw_name_pm, str(_ctx_pm.exception))
                    self.assertNotIn("Exceeds the limit", str(_ctx_pm.exception))
                    _m_open_pm.assert_not_called()
            # model 含孤立代理经 _clean_copied_text 清洗后可正常 UTF-8 编码请求体，不抛 UnicodeEncodeError
            with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(payload)):
                res_sur_m = chat([{"role": "user", "content": "ping"}],
                                 provider="deepseek", model="model" + chr(0xD800), transport_retries=0)
            self.assertEqual(res_sur_m.content, "ok")

        # 批次 AM：_parse_chat_json 对 JSON 转义孤立代理输出清洗；配额/限流识别函数拒绝非 str 输入
        from assertboard.llm.provider import (
            _parse_chat_json as _pcj_am,
            is_quota_error_text as _iqt_am,
            is_rate_limit_error_text as _irt_am,
        )
        _c_am, _m_am, _f_am, _u_am = _pcj_am(
            r'{"model":"m\ud800","choices":[{"message":{"content":"ok"},"finish_reason":"st\ud800"}],"usage":{"\ud800k":3}}',
            "m",
        )
        for _s_am in (_c_am, _m_am, _f_am, json.dumps(_u_am, ensure_ascii=False)):
            _ = _s_am.encode("utf-8")
        with self.assertRaises(LLMError) as _ctx_e_am:
            _pcj_am(r'{"error":{"message":"bad\ud800 gateway"}}', "m")
        _ = str(_ctx_e_am.exception).encode("utf-8")
        self.assertFalse(_iqt_am(123))
        self.assertFalse(_iqt_am(None))
        self.assertFalse(_irt_am([1]))
        self.assertFalse(_irt_am(10**5000))

    def test_chat_validates_messages_and_wraps_protocol_errors(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env["DEEPSEEK_API_KEY"] = "dummy-token"
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(LLMError, "messages 必须是非空数组"):
                chat([], provider="deepseek")
            with self.assertRaisesRegex(LLMError, r"messages\[0\] 必须是 JSON 对象"):
                chat(["oops"], provider="deepseek")
            with self.assertRaisesRegex(LLMError, "请求无效"):
                chat([{"role": "user", "content": object()}], provider="deepseek")
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=http.client.BadStatusLine("not http"),
            ):
                with self.assertRaisesRegex(LLMError, "模型网关响应异常"):
                    chat(
                        [{"role": "user", "content": "ping"}],
                        provider="deepseek",
                        transport_retries=0,
                    )
            # 批次 AC：循环引用 messages 在本地转 LLMError（不外泄 RecursionError）
            cyc: list = []
            cyc.append(cyc)
            with mock.patch("urllib.request.urlopen") as m_open_cyc:
                with self.assertRaisesRegex(LLMError, "请求无效"):
                    chat(
                        [{"role": "user", "content": cyc}],
                        provider="deepseek",
                        transport_retries=0,
                    )
            m_open_cyc.assert_not_called()
            # 批次 AC：消息含 NaN/Inf 在本地序列化前拦截（allow_nan=False），不发畸形 HTTP
            with mock.patch("urllib.request.urlopen") as m_open_nan:
                with self.assertRaisesRegex(LLMError, "请求无效"):
                    chat(
                        [{"role": "user", "content": "x", "extra": float("nan")}],
                        provider="deepseek",
                        transport_retries=0,
                    )
            m_open_nan.assert_not_called()
            # 批次 AC：非流式响应带 UTF-8 BOM 也能正常解析
            class _BomResp:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False
                def read(self):
                    return (
                        b'\xef\xbb\xbf{"model":"m","choices":[{"message":{"content":"bom-net-ok"},'
                        b'"finish_reason":"stop"}]}'
                    )
            with mock.patch("urllib.request.urlopen", return_value=_BomResp()):
                r_bom = chat(
                    [{"role": "user", "content": "ping"}],
                    provider="deepseek",
                    transport_retries=0,
                )
            self.assertEqual(r_bom.content, "bom-net-ok")

    def test_malformed_base_url_including_ipv6_reports_llm_error(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env["DEEPSEEK_API_KEY"] = "dummy-token"
        with mock.patch.dict(os.environ, env, clear=True):
            for bad in ("gateway.example.test/v1", "http://[::1"):
                with self.subTest(base_url=bad):
                    with self.assertRaisesRegex(LLMError, "端点地址无效"):
                        resolve_config(provider="deepseek", base_url=bad)

    def test_doctor_reports_16_vendors_and_never_leaks_keys(self) -> None:
        sentinel = "sk-SHOULD-NEVER-APPEAR-IN-DOCTOR-OUTPUT-1234567890"
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": sentinel}, clear=False):
            info = run_doctor(check_eda=False)
            self.assertEqual(info["llm"]["registered_count"], len(PROVIDERS))
            self.assertIn("deepseek", info["llm"]["configured_vendors"])
            self.assertIn("ollama", info["llm"]["configured_vendors"])
            self.assertNotIn(sentinel, json.dumps(info, ensure_ascii=False))

        from assertboard.llm.provider import redact_secrets

        cleaned = redact_secrets(
            f"Authorization: Bearer {sentinel} https://u:p@h/v1?key={sentinel}&api_key={sentinel}",
            sentinel,
        )
        self.assertNotIn(sentinel, cleaned)
        self.assertNotIn("u:p@", cleaned)
        self.assertIn("***REDACTED***", cleaned)
        bare = redact_secrets(
            'Invalid API key: sk-liveABCDEFGH12345678abcdef and {"api_key": "sk-jsonsecret1234567890"} '
            "x-api-key: bareheaderkey99 Gemini=AIzaSyABCDEFGHIJKLMNOPQRSTUVWXYZ123456789"
        )
        for leaked in ("sk-liveABCDEFGH12345678abcdef", "sk-jsonsecret1234567890", "bareheaderkey99", "AIzaSyABCDEFGHIJKLMNOPQRSTUVWXYZ123456789"):
            self.assertNotIn(leaked, bare)
        # 普通文本与短占位串不被误脱敏
        self.assertIn("sk-short", redact_secrets("model sk-short ok"))

        # HTTP 429 Gemini 式 quota exceeded：不做隐式传输重试、不报充值提醒、带 Retry-After 提示
        import io
        import urllib.error
        from assertboard.llm.provider import chat, is_quota_error_text, is_rate_limit_error_text

        rl_calls = []

        def raise_429(req, timeout=None):
            rl_calls.append(req)
            raise urllib.error.HTTPError(
                req.full_url, 429, "Too Many Requests",
                hdrs={"Retry-After": "17"},
                fp=io.BytesIO(
                    b'{"error":{"message":"Quota exceeded for requests per minute. Please retry in 17s."}}'
                ),
            )

        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "dummy-rl-key"}, clear=False), \
             mock.patch("assertboard.llm.provider.urllib.request.urlopen", side_effect=raise_429):
            with self.assertRaises(LLMError) as ctx_rl:
                chat(
                    [{"role": "user", "content": "hi"}],
                    provider="deepseek", model="deepseek-chat",
                    transport_retries=3, timeout=5,
                )
        msg_rl = str(ctx_rl.exception)
        self.assertEqual(len(rl_calls), 1)
        self.assertNotIn("余额/额度提醒", msg_rl)
        self.assertIn("速率限流提示", msg_rl)
        self.assertIn("Retry-After: 17", msg_rl)
        self.assertFalse(is_quota_error_text(msg_rl))
        self.assertTrue(is_rate_limit_error_text(msg_rl))

    def test_stream_fallback_still_runs_after_transport_retries_exhausted(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        env["DEEPSEEK_API_KEY"] = "dummy-token"
        flags: list[bool] = []

        class _SSE(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()
                return False

        sse = _SSE((
            'data: {"choices": [{"delta": {"content": "stream-ok"}, "finish_reason": "stop"}]}\n'
            'data: {"usage": {"total_tokens": 3}}\n'
            "data: [DONE]\n"
        ).encode("utf-8"))

        def fake_urlopen(req, timeout=120.0):
            flags.append(json.loads(req.data.decode("utf-8"))["stream"])
            if len(flags) == 1:
                raise urllib.error.HTTPError(req.full_url, 502, "err", {}, io.BytesIO(b""))
            if len(flags) == 2:
                raise urllib.error.HTTPError(req.full_url, 503, "err", {}, io.BytesIO(b""))
            if len(flags) == 3:
                raise urllib.error.HTTPError(req.full_url, 504, "timeout", {}, io.BytesIO(b""))
            return sse

        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with mock.patch("assertboard.llm.provider.time.sleep", return_value=None):
                    res = chat(
                        [{"role": "user", "content": "ping"}],
                        provider="deepseek",
                        transport_retries=2,
                    )
        self.assertEqual(res.content, "stream-ok")
        # 前 2 次非流式瞬时失败 + 1 次非流式 504，之后必须真的发出一次 SSE 请求。
        self.assertEqual(flags, [False, False, False, True])

        # 批次 AP：兼容无参 read() 响应对象；响应体字节上限生效；异常 __str__ 损坏仍抛 LLMError
        _env_ap = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("ASSERTBOARD_LLM_")}
        _env_ap["DEEPSEEK_API_KEY"] = "dummy-token"
        _body_ap = json.dumps(
            {"model": "m", "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]}
        ).encode("utf-8")

        class _NoArgReadResp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return _body_ap

        with mock.patch.dict(os.environ, _env_ap, clear=True):
            with mock.patch("urllib.request.urlopen", return_value=_NoArgReadResp()):
                _r_noarg = chat([{"role": "user", "content": "hi"}], provider="deepseek", model="m")
            self.assertEqual(_r_noarg.content, '{"ok":true}')

            with mock.patch("assertboard.llm.provider._MAX_NONSTREAM_BODY_BYTES", 16):
                with mock.patch("urllib.request.urlopen", return_value=_NoArgReadResp()):
                    with self.assertRaises(LLMError) as _cm_cap_ap:
                        chat([{"role": "user", "content": "hi"}], provider="deepseek", model="m")
            self.assertIn("响应体超过大小上限", str(_cm_cap_ap.exception))

        class _BadStrVE(ValueError):
            def __str__(self):
                raise RuntimeError("broken __str__")

        with mock.patch.dict(os.environ, _env_ap, clear=True):
            with mock.patch("urllib.request.urlopen", side_effect=_BadStrVE("x")):
                with self.assertRaises(LLMError) as _cm_bve:
                    chat([{"role": "user", "content": "hi"}], provider="deepseek", model="m")
        self.assertIn("请求无效", str(_cm_bve.exception))
        _ = str(_cm_bve.exception).encode("utf-8")

    def test_probe_reviewers_treats_bad_elapsed_as_fallback_not_failure(self) -> None:
        from assertboard.crosscheck import Reviewer
        from assertboard.llm.preflight import probe_reviewers
        from assertboard.llm.provider import ChatResult

        values = [float("inf"), 10**400, float("nan")]

        def fake_call(*_args, **_kwargs):
            elapsed = values.pop(0)
            return ChatResult(
                content="OK",
                model="m",
                provider="deepseek",
                elapsed_ms=elapsed,
                usage={"total_tokens": 1},
                raw_finish_reason="stop",
            )

        reviewers = [
            Reviewer("deepseek", "m1"),
            Reviewer("deepseek", "m2"),
            Reviewer("deepseek", "m3"),
        ]
        report = probe_reviewers(reviewers, call=fake_call)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["passed"], 3)
        for item in report["results"]:
            self.assertIsInstance(item["elapsed_ms"], int)
            self.assertGreaterEqual(item["elapsed_ms"], 0)


if __name__ == "__main__":
    unittest.main()
