"""本机预设不落虚构密钥，不把回环地址规则扩展到自定义或远程端点。"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest.mock import patch

from fastapi import HTTPException

from app.core import llm, providers
from app.core.autoupdate import _llm_configured
from app.server.api import _apply_config
from tools.test_upgrade import TemporaryLibrary


class LocalModelCases(TemporaryLibrary):
    def select(self, **override):
        opts = dict(preset="ollama", provider="openai", model="sample",
                    base_url=providers.default_base_url("ollama"), local_no_key=True)
        _apply_config(self.config, {"llm": {**opts, **override}}, persist=False)

    def test_recognize_only_saved_local_presets(self):
        self.select(local_no_key=False)
        self.assertFalse(llm.configured(self.config))
        for name in ("ollama", "lmstudio", "vllm"):
            self.select(preset=name, base_url=providers.default_base_url(name))
            self.assertTrue(self.engine.llm_ready())
            self.assertTrue(_llm_configured(self.config))
            with llm.build_llm(self.config) as client:
                self.assertTrue(client.local)
                self.assertNotIn("Authorization", client._headers())
        self.select(model="")
        self.assertFalse(self.engine.llm_ready())
        for address in ("https://llm.example/v1", "http://127.0.0.1:11434/v1/path", "http://localhost:11434/v1"):
            self.select(base_url=address)
            self.assertFalse(_llm_configured(self.config))
            with llm.build_llm(self.config) as client:
                self.assertFalse(client.local)
                with self.assertRaises(llm.LLMError):
                    client._ensure_ready()

    def test_change_of_address_cannot_reuse_an_existing_key(self):
        self.config.set_secret("key_enc", "fixture-only", "llm", autosave=False)
        with self.assertRaises(HTTPException):
            self.select()
        self.assertEqual(self.config.get_secret("key_enc", "llm"), "fixture-only")
        self.assertEqual(self.config.get("llm", "preset"), "deepseek")

    def test_list_and_chat_with_an_isolated_service(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def respond(self, payload):
                calls.append((self.path, self.headers.get("Authorization")))
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.respond({"data": [{"id": "sample"}]})

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.respond({"choices": [{"message": {"content": "正常"}}]})

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            address = f"http://127.0.0.1:{server.server_port}/v1"
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict(providers.PROVIDER_BY_ID["ollama"], base_url=address):
                    self.select()
                    with llm.build_llm(self.config) as client:
                        self.assertEqual(client.list_models(), ["sample"])
                        self.assertEqual(client.test_connection()["sample"], "正常")
            finally:
                server.shutdown()
                thread.join(2)
        self.assertEqual(calls, [("/v1/models", None), ("/v1/chat/completions", None)])
        self.assertFalse(self.config.has_secret("key_enc", "llm"))
