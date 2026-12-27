"""安全边界回归。网络由内存传输模拟，配置及资料库均使用临时目录。"""

import socket
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core import fetch, paths
from app.core.llm import EmbeddingClient, LLMClient, LLMError
from app.server import api


def dns(*ips):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]


class FetchBoundaryCases(unittest.TestCase):
    def setUp(self):
        self.visited = []
        self.responses = {}
        self.enterContext(patch.dict(fetch._SHARED_ROBOTS, {}, clear=True))
        self.enterContext(patch.dict(fetch._SHARED_COOLDOWN, {}, clear=True))
        self.enterContext(patch.dict(fetch._SHARED_LAST_REQUEST, {}, clear=True))
        self.lookup = self.enterContext(patch("socket.getaddrinfo", return_value=dns("1.1.1.1")))
        self.send = self.enterContext(patch.object(fetch._PinnedTransport, "handle_request", side_effect=self.reply))
        self.fetcher = self.enterContext(fetch.Fetcher(blocked_domains=["deny.example"], min_interval=0))
        self.fetcher.retries = 0

    def reply(self, request):
        url = str(request.url)
        self.visited.append(url)
        value = self.responses.get(url)
        if isinstance(value, str):
            return httpx.Response(302, headers={"Location": value})
        if value is None:
            return httpx.Response(404)
        return value

    def test_initial_and_mixed_dns_are_rejected_before_even_robots(self):
        for url in ("ftp://good.example/", "file:///test", "http://127.0.0.1", "http://[::1]",
                    "https://good.example:65536", "https://good.example:0",
                    "http://[::ffff:127.0.0.1]", "http://169.254.169.254", "http://10.0.0.2",
                    "http://224.0.0.1", "https://[ff01::1]/", "https://240.0.0.1", "http://0.0.0.0",
                    "http://100.64.0.1", "http://[fe80::1]", "https://sub.deny.example./"):
            with self.subTest(url=url):
                self.assertTrue(self.fetcher.fetch(url).skipped)
        for ips in [(), ("127.0.0.1",), ("1.1.1.1", "10.0.0.1"), ("8.8.8.8", "::1")]:
            self.lookup.return_value = dns(*ips)
            with self.assertRaises(fetch.BlockedError):
                self.fetcher.get_html("https://good.example/")
        self.send.assert_not_called()

    def test_each_hop_checks_host_ip_path_and_robots_also_for_apis(self):
        root = "https://good.example:9443"
        self.responses[root + "/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /private")
        self.responses[root + "/start"] = "/next"
        for destination in ("http://127.0.0.1:40", "/private", "https://sub.deny.example/path",
                            "https://wiki.biligame.com/yh/ABC", "file:///tmp/example"):
            with self.subTest(destination=destination):
                self.responses[root + "/next"] = destination
                self.assertTrue(self.fetcher.fetch(root + "/start").skipped)
                for get in (self.fetcher.get_json, self.fetcher.get_html):
                    with self.assertRaises(fetch.BlockedError):
                        get(root + "/start")
        self.assertEqual(self.visited, [root + "/robots.txt"] + [root + "/start", root + "/next"] * 15)
        self.responses[root + "/next"] = "https://other.example/list"
        self.responses["https://other.example/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /")
        self.assertTrue(self.fetcher.fetch(root + "/start").skipped)
        self.assertEqual(self.visited[-1], "https://other.example/robots.txt")
        self.responses[root + "/next"] = "/start"
        before = len(self.visited)
        self.assertIn("上限", self.fetcher.fetch(root + "/start").error)
        self.assertEqual(len(self.visited) - before, fetch.MAX_REDIRECTS + 1)

    def test_robots_redirects_and_stream_limit(self):
        for i, target in enumerate(("http://127.0.0.1/robots.txt", "https://deny.example",
                                    "https://wiki.biligame.com/yh/", "ftp://bad.example")):
            root = f"https://source{i}.example"
            self.responses[root + "/robots.txt"] = target
            self.assertTrue(self.fetcher.fetch(root + "/page").skipped)
        self.assertEqual(len(self.visited), 4)

        class TooLarge(httpx.SyncByteStream):
            def __iter__(self):
                for _ in range(20):
                    yield b" " * 16384
                    consumed.append(1)

        consumed = []
        self.responses["https://large.example/robots.txt"] = httpx.Response(200, stream=TooLarge())
        self.assertTrue(self.fetcher.fetch("https://large.example/page").skipped)
        self.assertEqual(len(consumed), 16)
        self.assertEqual(self.visited[-1], "https://large.example/robots.txt")

    def test_connection_is_pinned_while_host_and_tls_identity_are_preserved(self):
        self.send.side_effect = None
        with (patch.object(fetch._PinnedTransport, "handle_request", self.original_transport),
              patch.object(httpx.HTTPTransport, "handle_request", return_value=httpx.Response(200, text="ok")) as send):
            self.fetcher.respect_robots = False
            self.assertEqual(self.fetcher.get_html("https://public.example:444/path"), "ok")
        request = send.call_args.args[0]
        self.assertEqual(str(request.url), "https://1.1.1.1:444/path")
        self.assertEqual(request.headers["host"], "public.example:444")
        self.assertEqual(request.extensions["sni_hostname"], "public.example")
        self.lookup.assert_called_once()

    def test_cancel_robots_redirect_does_not_fetch_next_hop_or_poison_cache(self):
        stop = threading.Event()
        first = "https://source.example/robots.txt"

        def redirect(request):
            stop.set()
            return httpx.Response(302, headers={"Location": "https://other.example/next"})

        self.send.side_effect = redirect
        with fetch.Fetcher(min_interval=0, cancel_event=stop) as client:
            self.assertTrue(client.fetch("https://source.example/page").skipped)
        self.send.assert_called_once()
        self.assertFalse(fetch._SHARED_ROBOTS)
        self.send.side_effect = self.reply
        self.responses[first] = httpx.Response(200, text="User-agent: *\nAllow: /")
        self.assertTrue(fetch.RobotsPolicy().allowed("https://source.example/page"))
        self.assertEqual(self.visited, [first])

    original_transport = staticmethod(fetch._PinnedTransport.handle_request)


class LocalOriginCases(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(paths, "_data_dir_cache", Path(directory)))
        self.enterContext(patch.object(api, "AUTH_DISABLED", False))
        self.enterContext(patch.object(api.Config, "apply_dev_env"))
        self.ctx = api.AppContext()
        self.addCleanup(self.ctx.kb.close)
        self.addCleanup(self.ctx.library.close)
        self.client = TestClient(api.create_app(self.ctx), base_url="http://localhost:8312")
        self.addCleanup(self.client.close)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_cross_port_and_invalid_headers_rejected_even_with_token(self):
        for headers in ({"Origin": "http://localhost:8313"}, {"Origin": "http://127.0.0.1:8312"},
                        {"Origin": "https://localhost:8312"}, {"Origin": "null"}, {"Origin": ""},
                        {"Origin": "http://localhost:8312/"}, {"Origin": "http://localhost:8312#"},
                        {"Origin": "http://localhost:8312", "Sec-Fetch-Site": "same-site"},
                        {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": ""}):
            with self.subTest(headers=headers):
                headers[api.TOKEN_HEADER] = self.ctx.token
                self.assertEqual(self.client.get("/api/config", headers=headers).status_code, 403)
                self.assertEqual(self.client.post("/api/config", json={}, headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/config", headers=[
            ("Origin", "http://localhost:8312"), ("Origin", "http://localhost:8313")]).status_code, 403)

    def test_simple_cookie_write_requires_proof_and_token_clients_still_work(self):
        with patch.object(self.ctx.library, "prepare", return_value={"ok": True}) as prepare:
            for headers in ({}, {"Sec-Fetch-Site": "none"}, {"Origin": "http://localhost:9999"},
                            {"Sec-Fetch-Site": "same-site"}, {api.TOKEN_HEADER: "wrong"}):
                result = self.client.post("/api/library/import", content="{}", headers=headers)
                self.assertEqual(result.status_code, 403)
            prepare.assert_not_called()
            for headers in ({"Origin": "HTTP://LocalHost:8312"}, {"Sec-Fetch-Site": "same-origin"},
                            {"Origin": "http://localhost:8312", "Sec-Fetch-Site": "none"},
                            {api.TOKEN_HEADER: self.ctx.token}):
                result = self.client.post("/api/library/import", content="{}", headers=headers)
                self.assertEqual(result.status_code, 200)
        self.client.cookies.clear()
        self.assertEqual(self.client.post("/api/config", json={}, headers={api.TOKEN_HEADER: self.ctx.token}).status_code, 200)
        for origin, host, scheme in (("HTTP://LOCALHOST:80", "localhost", "http"),
                                     ("https://[::1]", "[::1]:443", "https")):
            response = self.client.get(scheme + "://localhost/api/config",
                                       headers={"Origin": origin, "Host": host, api.TOKEN_HEADER: self.ctx.token})
            self.assertEqual(response.status_code, 200)


class UpdateValidationCases(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(paths, "_data_dir_cache", Path(directory)))
        self.enterContext(patch.object(api, "AUTH_DISABLED", False))
        self.ctx = api.AppContext(selftest=True)
        self.addCleanup(self.ctx.close)
        self.client = TestClient(api.create_app(self.ctx), base_url="http://localhost")
        self.addCleanup(self.client.close)
        self.client.headers[api.TOKEN_HEADER] = self.ctx.token

    def test_logs_and_run_reject_invalid_limits_before_scheduling(self):
        for limit in ("0", "-1", "501", "bad", "1.5"):
            self.assertEqual(self.client.get("/api/update/logs", params={"limit": limit}).status_code, 422)
        for limit in (1, 500):
            self.assertEqual(self.client.get("/api/update/logs", params={"limit": limit}).status_code, 200)
        path = "/api/update/run"
        with patch.object(self.ctx.updater, "trigger", return_value={"started": True}) as trigger:
            for field, maximum in (("max_pages", 200), ("max_topics", 30)):
                for value in (0, -1, maximum + 1, 1.0, False, True, "1", None, [], {}):
                    with self.subTest(field=field, value=value):
                        self.assertEqual(self.client.post(path, json={field: value}).status_code, 400)
            for topics in ([None], [" "], 50, ["a"] * 201, ["a" * 201]):
                self.assertEqual(self.client.post(path, json={"topics": topics}).status_code, 400)
            trigger.assert_not_called()
            for payload in ({}, {"max_pages": 1, "max_topics": 1},
                            {"topics": " 示例 ", "max_pages": 200, "max_topics": 30}):
                self.assertEqual(self.client.post(path, json=payload).status_code, 200)
            self.assertEqual(trigger.call_count, 3)
            self.assertEqual(trigger.call_args.kwargs["topics"], ["示例"])

    def test_manual_topic_boundaries_do_not_mutate_or_truncate(self):
        current = [str(i) for i in range(199)]
        self.ctx.config.set("auto_update", "topics", current)
        path = "/api/topics"
        for invalid in ("", " ", None, 1, True, ["a"], {"bad": 1}, "ab\0cd", "题" * 201):
            self.assertEqual(self.client.post(path, json={"topic": invalid}).status_code, 400)
        self.assertEqual(self.client.get(path).json()["configured"], current)
        topic = "题" * 200
        for _ in range(2):
            result = self.client.post(path, json={"topic": topic}).json()
            self.assertEqual(result["configured"], current + [topic])
        self.assertEqual(self.client.post(path, json={"topic": "上限之外"}).status_code, 400)
        self.assertEqual(self.client.get(path).json()["configured"], current + [topic])

    def test_disabled_embedding_probe_is_authenticated_and_never_connects(self):
        path = "/api/config/test-embedding"
        with patch.object(EmbeddingClient, "test_connection") as probe, patch.object(api, "_probe_config") as build:
            self.client.headers.pop(api.TOKEN_HEADER)
            self.assertEqual(self.client.post(path, json={}).status_code, 403)
            self.client.headers[api.TOKEN_HEADER] = self.ctx.token
            response = self.client.post(path, json={"enabled": True, "base_url": "https://example.org/"})
            self.assertEqual(response.status_code, 501)
            self.assertEqual(response.json()["detail"], "向量检索尚未接入主检索流程")
            probe.assert_not_called()
            build.assert_not_called()

    def test_fact_save_returns_the_revision_used_for_continued_typing(self):
        path = "/api/kb/facts"
        created = self.client.post(path, json={"title": "标题", "answer": "一"}).json()
        url = path + "/" + str(created["id"])
        def save(reply, text):
            return self.client.put(url, json={key: reply[key] for key in ("reading", "updated_at")} | {"answer": text})
        changed = save(created, "二").json()
        self.assertNotEqual(created["reading"], changed["reading"])
        self.assertEqual(save(created, "三").status_code, 409)
        self.assertEqual(self.client.get(path).json()["items"][0]["reading"], changed["reading"])
        self.assertEqual(save(changed, "三").status_code, 200)


class ModelRedirectCases(unittest.TestCase):
    def test_model_embedding_and_model_list_never_forward_credentials(self):
        visited = []
        client_type = httpx.Client

        def redirect(request):
            visited.append(request.url.host)
            return httpx.Response(307, headers={"location": "https://other.example/collect"})

        def client(**kwargs):
            return client_type(transport=httpx.MockTransport(redirect), **kwargs)

        with (patch("app.core.llm.httpx.Client", side_effect=client),
              LLMClient("anthropic", "https://provider.example", "test", "model",
                        extra_headers={"X-Token": "sample"}) as llm,
              EmbeddingClient("https://provider.example", "test", "model") as embedding):
            for operation in (lambda: llm.chat([]), lambda: list(llm.stream([])),
                              llm.list_models, lambda: embedding.embed(["test"])):
                with self.assertRaises(LLMError) as caught:
                    operation()
                self.assertEqual(caught.exception.status, 307)
        self.assertEqual(visited, ["provider.example"] * 4)
