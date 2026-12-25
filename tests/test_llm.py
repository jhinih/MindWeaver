"""模型适配层：配置回落、密钥打码、Chat Completions 协议与错误分类。"""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from backend.mindweaver import llm


class FakeResponse(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def ok_response(content: str) -> FakeResponse:
    body = json.dumps({"choices": [{"message": {"content": content},
                                    "finish_reason": "stop"}]}).encode("utf-8")
    return FakeResponse(body)


class ParseJsonTest(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(llm.parse_model_json('{"a":1}'), {"a": 1})

    def test_fenced(self):
        self.assertEqual(llm.parse_model_json('```json\n{"a": 2}\n```'), {"a": 2})

    def test_surrounded_text(self):
        self.assertEqual(llm.parse_model_json('好的，结果如下：\n{"b":[1,2]}\n以上'), {"b": [1, 2]})

    def test_trailing_comma(self):
        self.assertEqual(llm.parse_model_json('{"children":[{"label":"x",},]}'),
                         {"children": [{"label": "x"}]})

    def test_invalid(self):
        with self.assertRaises(ValueError):
            llm.parse_model_json("没有 JSON")


class ConfigTest(unittest.TestCase):
    def test_env_fallback(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-abcdefghijklmnop", llm.MODEL_ENV: "chat-x"}
        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False):
            c = llm.resolve()
        self.assertTrue(c.configured)
        self.assertEqual(c.base_url, "https://example.test/v1")
        self.assertEqual(c.source, "env")

    def test_masked_status(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-abcdefghijklmnop", llm.MODEL_ENV: "chat-x"}
        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False):
            s = llm.status()
        self.assertTrue(s["configured"])
        self.assertNotIn("abcdefghijklmnop", json.dumps(s, ensure_ascii=False))
        self.assertTrue(s["api_key_masked"].endswith("mnop"))

    def test_settings_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "model_settings.json"
            with patch.object(llm, "SETTINGS_FILE", path), \
                 patch.object(llm, "DATA_DIR", Path(d)), \
                 patch.dict(os.environ, {}, clear=True):
                s = llm.save_settings({"mode": "model", "base_url": "http://127.0.0.1:1/v1",
                                       "api_key": "sk-unit-test-9999", "model": "m1"})
                self.assertTrue(s["configured"])
                self.assertEqual(s["api_key_masked"], "sk-uni****9999")
                # 留空 api_key 沿用旧值
                s2 = llm.save_settings({"model": "m2"})
                self.assertTrue(s2["configured"])
                self.assertEqual(s2["model"], "m2")
                s3 = llm.clear_settings()
                self.assertEqual(s3["source"], "env")
                self.assertFalse(path.exists())


class ChatTest(unittest.TestCase):
    def test_request_shape(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-abcdefghijklmnop", llm.MODEL_ENV: "chat-x",
               llm.DEEP_ENV: "chat-deep"}
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen["url"] = req.full_url
            seen["headers"] = dict(req.headers)
            seen["body"] = json.loads(req.data)
            seen["timeout"] = timeout
            return ok_response('{"ok":true}')

        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False), \
             patch.object(llm.urllib.request, "urlopen", fake_urlopen):
            out = llm.chat("S", "U", max_tokens=1234, deep=True)
        self.assertEqual(out, '{"ok":true}')
        self.assertEqual(seen["url"], "https://example.test/v1/chat/completions")
        self.assertEqual(seen["body"]["model"], "chat-deep")
        self.assertEqual(seen["body"]["max_tokens"], 1234)
        self.assertEqual(seen["body"]["messages"],
                         [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}])
        self.assertEqual(seen["headers"]["Authorization"], "Bearer sk-abcdefghijklmnop")

    def test_not_configured(self):
        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(llm.ModelNotConfigured):
                llm.chat("S", "U")

    def test_http_error_friendly(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-bad", llm.MODEL_ENV: "m"}

        def raise_401(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {},
                                         io.BytesIO(b'{"error":{"message":"invalid key"}}'))

        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False), \
             patch.object(llm.urllib.request, "urlopen", raise_401):
            with self.assertRaises(llm.ModelCallError) as ctx:
                llm.chat("S", "U")
        self.assertIn("鉴权失败", str(ctx.exception))

    def test_connection_reset_is_friendly(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-bad", llm.MODEL_ENV: "m"}
        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False), \
             patch.object(llm.urllib.request, "urlopen",
                          side_effect=ConnectionResetError(10054, "reset")):
            with self.assertRaises(llm.ModelCallError) as ctx:
                llm.chat("S", "U")
        self.assertIn("连不上模型服务", str(ctx.exception))

    def test_bad_response(self):
        env = {llm.MODE_ENV: "model", llm.BASE_ENV: "https://example.test/v1",
               llm.KEY_ENV: "sk-ok", llm.MODEL_ENV: "m"}
        with patch.object(llm, "_read_settings", return_value={}), \
             patch.dict(os.environ, env, clear=False), \
             patch.object(llm.urllib.request, "urlopen",
                          lambda req, timeout=None: FakeResponse(b'{"unexpected":1}')):
            with self.assertRaises(llm.ModelCallError):
                llm.chat("S", "U")


if __name__ == "__main__":
    unittest.main()
