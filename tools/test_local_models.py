"""本机预设不落虚构密钥，不把回环地址规则扩展到自定义或远程端点。"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.config import Config, DEFAULT_TOPICS
from app.core import llm, paths, providers, rag
from app.core.autoupdate import _llm_configured
from app.server.api import _apply_config, _probe_config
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
            self.select(local_no_key=False)
        with self.assertRaises(HTTPException):
            self.select(base_url="https://other.example")
        self.assertEqual(self.config.get_secret("key_enc", "llm"), "fixture-only")
        self.assertEqual(self.config.get("llm", "preset"), "deepseek")

    def test_switch_to_local_clears_cloud_credentials_only_on_save(self):
        self.config.set_secret("key_enc", "fixture-only", autosave=False)
        self.config.set("llm", "extra_headers", {"X-Token": "original"})
        change = dict(preset="ollama", local_no_key=True, model="sample")
        probe = _probe_config(self.config, "llm", change)
        self.assertTrue(llm.configured(probe))
        self.assertFalse(probe.has_secret("key_enc"))
        self.assertFalse(probe.get("llm", "extra_headers"))
        self.assertTrue(self.config.has_secret("key_enc"))
        for service in ("ollama", "lmstudio", "vllm"):
            self.config.set_secret("key_enc", "fixture-only")
            _apply_config(self.config, {"llm": {**change, "preset": service}})
            reloaded = Config(self.config._path)
            self.assertTrue(llm.configured(reloaded))
            self.assertEqual(reloaded.get("llm", "key_enc"), "")
            self.assertEqual(reloaded.get("llm", "extra_headers"), {})
        self.config.set_secret("key_enc", "fixture-only")
        _apply_config(self.config, {"llm": {"preset": "deepseek", "api_key": ""}})
        self.assertFalse(self.config.has_secret("key_enc"))
        self.assertFalse(llm.configured(self.config))

    def test_atomic_config_and_header_validation(self):
        headers = {name: "sample-value" for name in ("Authorization", "X-Key", "TOKEN", "Proxy-Secret", "Cookie")}
        headers["Accept"] = "application/json"
        _apply_config(self.config, {"llm": {"extra_headers": headers}})
        with patch.object(paths, "data_dir", return_value=self.folder):
            public = self.config.masked_summary()["llm"]["extra_headers"]
        self.assertNotIn("sample-value", public.values())
        self.assertEqual(public["Accept"], headers["Accept"])
        _apply_config(self.config, {"llm": {"extra_headers": public}})
        self.assertEqual(self.config.get("llm", "extra_headers"), headers)
        before, raw = self.config.as_dict(), self.config._path.read_bytes()
        for bad in ({"HOST": "x"}, {"Content-Length": "2"}, {"Transfer-Encoding": "chunked"},
                    {"a b": "x"}, {"a\r\n": "x"}, {"a": "x\n"}, {"a": "x\rY"}, {0: "x"},
                    {"x": 5}, {"x": []}, {"X": "first", "x": "second"}, []):
            with self.subTest(bad=bad), self.assertRaises(HTTPException):
                _apply_config(self.config, {"ui": {"theme": "light"}, "llm": {"extra_headers": bad}})
        for failure in ("app.config._atomic_write", "app.config.secrets.protect"):
            with patch(failure, side_effect=OSError("failure")), self.assertRaises(OSError):
                _apply_config(self.config, {"ui": {"theme": "dark"}, "llm": {"api_key": "replacement"}})
            self.assertEqual(self.config.as_dict(), before)
            self.assertEqual(self.config._path.read_bytes(), raw)

    def test_clear_only_on_local_default_and_atomic_credentials(self):
        self.select(api_key="stored-for-local", local_no_key=False)
        self.assertTrue(self.config.has_secret("key_enc"))
        _apply_config(self.config, {"llm": {"api_key": ""}})
        self.assertFalse(self.config.has_secret("key_enc"))
        self.assertTrue(llm.configured(self.config))
        values, key = self.config.model_credentials("llm")
        _apply_config(self.config, {"llm": {"preset": "deepseek", "api_key": "cloud-test"}})
        self.assertEqual(key, "")
        self.assertEqual(values["preset"], "ollama")
        with llm.build_llm(self.config) as client:
            self.assertEqual(client.api_key, "cloud-test")
            self.assertNotIn("127.0.0.1", client.base_url)

    def test_empty_topics_survive_reload(self):
        _apply_config(self.config, {"auto_update": {"topics": []}})
        self.config.load()
        self.assertEqual(self.config.get("auto_update", "topics"), [])
        for section in ({}, {"topics": False}, {"topics": "invalid"}, {"topics": [{}]}):
            self.config._path.write_text(json.dumps({"auto_update": section}), encoding="utf-8")
            self.config.load()
            self.assertEqual(self.config.get("auto_update", "topics"), list(DEFAULT_TOPICS))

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

    def test_stream_distinguishes_valid_control_events_and_malformed_data(self):
        self.select()
        with llm.build_llm(self.config) as client:
            response = MagicMock(status_code=200)
            response.iter_lines.return_value = [
                ": ping", "event: message", 'data: {"choices":[{"delta":{"role":"assistant"}}]}',
                'data: {"choices":[{"delta":{"content":"正常"}}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                'data: {"choices":[],"usage":{"total_tokens":4}}', "data: [DONE]",
            ]
            with patch.object(client, "client") as http, patch.object(llm.logging, "warning") as warning:
                http.return_value.stream.return_value.__enter__.return_value = response
                self.assertEqual(list(client.stream([])), ["正常"])
                warning.assert_not_called()
                self.assertIsNone(client._parse_stream_line("data: {"))
                self.assertIsNone(client._parse_stream_line('data: {"choices":[false]}'))
                response.iter_lines.return_value = ['data: {"choices":[{"delta":{}}]}', "data:[DONE]"]
                with self.assertRaisesRegex(llm.LLMError, "正文"):
                    list(client.stream([]))
                response.iter_lines.return_value = [
                    'data: {"choices":[{"delta":{"content":"部分"}}]}', 'data: {"error":"internal detail"}']
                stream = client.stream([])
                self.assertEqual(next(stream), "部分")
                with self.assertRaisesRegex(llm.LLMError, "流式响应中断"):
                    next(stream)

    def test_other_stream_formats_ignore_non_text_and_thoughts(self):
        with llm.LLMClient(provider="gemini") as client:
            event = {"candidates": [{"content": {"parts": [
                {"thought": True, "text": "隐藏"}, {"text": "正文"}, {"non_text": {}}
            ]}}]}
            self.assertEqual(client._parse_stream_line("data: " + json.dumps(event)), "正文")
            self.assertIsNone(client._parse_stream_line("[]"))
        with llm.LLMClient(provider="anthropic") as client:
            self.assertEqual(client._parse_stream_line('data: {"type":"message_start"}'), "")
            line = 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"回答"}}'
            self.assertEqual(client._parse_stream_line(line), "回答")
            self.assertIsNone(client._parse_stream_line("data: bad"))

    def test_empty_reply_does_not_pass_a_connection_test(self):
        self.select()
        with llm.build_llm(self.config) as client, patch.object(client, "chat") as chat:
            chat.return_value.text = "  "
            result = client.test_connection()
            self.assertFalse(result["ok"])
            self.assertIn("正文", result["error"])

    def test_local_question_keeps_complete_citable_evidence_within_character_budget(self):
        self.select()
        q = "霜月的初始攻击是多少？"
        facts = [dict(title=f"条目{i}", answer=(f"证据{i}" + "甲乙" * 220 + f"完整结尾{i}"),
                      source_url=f"https://example.org/{i}") for i in range(8)]
        retrieval = dict(question=q, facts=facts, chunks=[])
        history = [dict(role=role, content="历史" * 900) for _ in range(3) for role in ("user", "assistant")]
        client = MagicMock(local=True)
        client.chat.return_value.text = "命中 [1] 和无效编号 [8]"
        client.chat.return_value.model = "example"
        client.stream.return_value = [client.chat.return_value.text]
        with (patch.object(self.engine, "collect_evidence", side_effect=lambda *a, **kw: dict(retrieval)),
              patch.object(self.engine, "llm", return_value=client)):
            captures = []
            answer = self.engine.answer(q, history, allow_web=False, on_evidence=lambda e, c: captures.append((e, c)))
            self.assertTrue(answer.retrieval["context_reduced"])
            evidence, context = captures[0]
            self.assertTrue(0 < len(evidence) < 8)
            self.assertTrue(all(row["text"] in context for row in evidence))
            self.assertNotIn("证据7", context)
            self.assertFalse(answer.degraded)
            self.assertEqual([c["index"] for c in answer.citations], [1])
            messages = client.chat.call_args.args[0]
            self.assertLessEqual(sum(len(m["content"]) + 12 for m in messages), rag._LOCAL_MESSAGE_LIMIT)
            self.assertNotIn("历史历史", str(messages))
            self.assertIn(q, messages[-1]["content"])
            events = list(self.engine.stream_answer(q, history, allow_web=False))
            self.assertEqual(events[-1]["citations"], answer.citations)
            self.assertEqual(len(next(e for e in events if e["type"] == "sources")["citations"]), len(evidence))
            self.assertTrue(events[-1]["retrieval"]["context_reduced"])
            client.local = False
            complete = self.engine.answer(q, history, allow_web=False)
            self.assertFalse(complete.retrieval["context_reduced"])
            self.assertEqual(len(complete.citations), 2)
            self.assertIn("历史历史", str(client.chat.call_args.args[0]))

    def test_context_rejection_and_offline_service_keep_the_local_excerpt(self):
        self.select()
        self.kb.add_fact(title="明灯·初始生命", answer="明灯的初始生命为1199。", source_url="https://example.org/hero")
        q = "明灯的初始生命是多少？"
        for error, hint in (("request exceeds available context size", "上下文不足"),
                            ("connection refused", "测试模型连接")):
            client = MagicMock(local=True)
            client.chat.side_effect = llm.LLMError(error)
            client.stream.side_effect = llm.LLMError(error)
            with patch.object(self.engine, "llm", return_value=client):
                answer = self.engine.answer(q, allow_web=False)
                self.assertTrue(answer.degraded)
                self.assertIn("1199", answer.text)
                self.assertIn(hint, " ".join(answer.warnings))
                events = list(self.engine.stream_answer(q, allow_web=False))
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual(events[-1]["citations"], answer.citations)
                self.assertEqual(events[-1]["warnings"], answer.warnings)
                self.assertEqual(events[-2]["text"], answer.text)
                client.local = False
                with self.assertRaises(llm.LLMError):
                    self.engine.answer(q, allow_web=False)
                self.assertEqual(list(self.engine.stream_answer(q, allow_web=False))[-1]["type"], "error")

    def test_never_join_two_answers_after_partial_generation(self):
        self.select()
        self.kb.add_fact(title="明灯·初始生命", answer="明灯的初始生命为1199。", source_url="https://example.org/hero")
        def broken():
            yield "开头"
            raise llm.LLMError("stream interrupted")

        client = MagicMock(local=True)
        client.stream.return_value = broken()
        with patch.object(self.engine, "llm", return_value=client):
            events = list(self.engine.stream_answer("明灯的初始生命是多少？", allow_web=False))
        self.assertEqual([e["text"] for e in events if e["type"] == "token"], ["开头"])
        self.assertEqual(events[-1]["type"], "error")

    def test_oversize_single_record_falls_back_without_splitting_a_condition(self):
        self.select()
        facts = [dict(title="资格", answer="仅限" + "测" * 2000 + "维护完成后领取。")]
        client = MagicMock(local=True)
        with (patch.object(self.engine, "collect_evidence", return_value=dict(facts=facts, chunks=[])),
              patch.object(self.engine, "llm", return_value=client)):
            answer = self.engine.answer("谁可以领取？", allow_web=False)
        client.chat.assert_not_called()
        self.assertTrue(answer.degraded)
        self.assertTrue(answer.retrieval["context_reduced"])
        self.assertIn("资料摘录", " ".join(answer.warnings))

    def test_render_context_flags_duplicate_source_url(self):
        evidence = [
            dict(index=1, title="兑换比例", text="300 方斯兑换 1000 甲硬币。", source_type="community",
                 url="https://shouyou.3dmgame.com/gl/622504.html"),
            dict(index=2, title="攻略全文", text="其他攻略内容。", source_type="community",
                 url="https://shouyou.3dmgame.com/gl/622504.html/"),
        ]
        rendered = rag.RagEngine.render_context(evidence)
        self.assertIn("与 [1] 同出处（非独立来源）", rendered)
        self.assertEqual(rendered.count("同出处（非独立来源）"), 1)

    def test_dropped_token_detector_and_local_guard(self):
        for bad in ("每层提高 、持续 5 秒", "每层增加 、持续 3 秒", "在 、1.5 版本", "至 2、截止"):
            self.assertTrue(rag._has_dropped_token(bad), bad)
        for good in ("妮夏、伊洛伊", "提高攻击、防御", "生命、攻击和防御", "达到上限，触发效果", "1.5、1.6 版本"):
            self.assertFalse(rag._has_dropped_token(good), good)
        self.select()
        facts = [dict(title="银河暂留（1阶）", answer="每层提高 2% 攻击力，持续 5 秒；另一档提高 6%。",
                      source_url="https://ntestation.com/arcs/1")]
        client = MagicMock(local=True)
        client.chat.return_value.text = "每层提高 、持续 5 秒 [1]。"
        client.chat.return_value.model = "qwen3:4b-instruct"
        client.stream.return_value = ["每层提高 、持续 5 秒 [1]。"]
        with (patch.object(self.engine, "collect_evidence", return_value=dict(facts=facts, chunks=[])),
              patch.object(self.engine, "llm", return_value=client)):
            ans = self.engine.answer("银河暂留 1 阶效果是什么？", allow_web=False)
            self.assertIn(rag._LOCAL_DROPPED_WARNING, ans.warnings)
            self.assertIn("2%", ans.text)
            self.assertIn("6%", ans.text)
            events = list(self.engine.stream_answer("银河暂留 1 阶效果是什么？", allow_web=False))
            full_text = "".join(e["text"] for e in events if e["type"] == "token")
            self.assertIn(rag._LOCAL_DROPPED_WARNING, events[-1]["warnings"])
            self.assertIn("2%", full_text)
            self.assertIn("6%", full_text)
