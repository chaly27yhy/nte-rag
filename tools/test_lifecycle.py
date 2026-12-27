"""离线启动、单实例、断流及后台线程退出。只使用独立临时数据。"""

import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from app import main
from app.config import Config
from app.core import ingest, paths
from app.core.fetch import FetchResult
from app.core.search import SearchResult
from app.server import api


class LifecycleCases(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"NTE_RAG_DATA_DIR": str(self.folder)}))
        self.enterContext(patch.object(paths, "_data_dir_cache", self.folder))
        self.enterContext(patch.object(api, "AUTH_DISABLED", False))
        self.enterContext(patch.object(Config, "apply_dev_env"))

    def test_selftest_with_preexisting_settings_writes_only_report(self):
        files = {"config.json": b"invalid-config", "wallpaper.png": b"keep",
                 "knowledge.db": b"unchanged", "chat_history.json": b"private"}
        for name, data in files.items():
            (self.folder / name).write_bytes(data)
        with (patch.object(main, "_say"), patch.object(main, "probe_webview_supported", return_value=False),
              patch.object(Config, "apply_dev_env", side_effect=AssertionError),
              patch("app.core.rag.build_llm", side_effect=AssertionError),
              patch("app.core.autoupdate.UpdateManager.start", side_effect=AssertionError)):
            self.assertEqual(main.main(["--selftest"]), 0)
        self.assertEqual(paths.data_dir(), self.folder)
        self.assertEqual(os.environ["NTE_RAG_DATA_DIR"], str(self.folder))
        self.assertEqual({p.name for p in self.folder.iterdir()}, set(files) | {"selftest_report.json"})
        for name, data in files.items():
            self.assertEqual((self.folder / name).read_bytes(), data)
        report = json.loads((self.folder / "selftest_report.json").read_bytes())
        self.assertTrue(main.selftest_passed(report))
        self.assertFalse(Path(report["paths"]["data_dir"]).exists())
        self.assertTrue(report["chat_degraded"])

    def test_partial_or_errored_reports_fail_both_entry_and_release_gate(self):
        checks = dict.fromkeys(main.REQUIRED_SELFTEST_CHECKS, True)
        report = dict(checks=checks, failed_checks=[], auth_disabled=False, stream_event_types=["token", "done", "end"])
        self.assertTrue(main.selftest_passed(report))
        for change in (dict(error="failed"), dict(error=""), dict(checks={"health": True}),
                       dict(checks=dict(checks, health=1)), dict(failed_checks=["health"]),
                       dict(checks=dict(checks, health=False)), dict(auth_disabled=True),
                       dict(stream_event_types=["sources"]), dict(stream_event_types=["token", "error", "done", "end"]),
                       dict(stream_event_types=["token", "done", "done", "end"])):
            self.assertFalse(main.selftest_passed({**report, **change}))
        with (patch.object(main, "_say"), patch.object(main, "start_server", side_effect=OSError("unavailable"))):
            self.assertEqual(main.run_selftest(), 1)
        path = self.folder / "selftest_report.json"
        failed = json.loads(path.read_bytes())
        self.assertIn("error", failed)
        self.assertEqual(set(failed["failed_checks"]), main.REQUIRED_SELFTEST_CHECKS)
        command = [sys.executable, str(paths.project_root() / "tools" / "release_checks.py"), "selftest", str(path)]
        self.assertNotEqual(subprocess.run(command, capture_output=True, timeout=20).returncode, 0)

    def test_instance_lock_distinguishes_directories_and_releases_across_processes(self):
        code = """import sys
from pathlib import Path
from app.core.paths import instance_lock, InstanceBusy
try:
    with instance_lock(Path(sys.argv[1])):
        pass
except InstanceBusy:
    sys.exit(6)
"""

        def attempt(folder):
            process = subprocess.run([sys.executable, "-c", code, str(folder)], capture_output=True,
                                     cwd=paths.project_root(), timeout=20)
            return process.returncode

        other = self.folder / "other"
        other.mkdir()
        with paths.instance_lock(self.folder):
            self.assertEqual(attempt(other / ".."), 6)
            self.assertEqual(attempt(other), 0)
        self.assertEqual(attempt(self.folder), 0)

    def test_browser_failure_stops_and_browser_exit_requires_authenticated_post(self):
        ctx = api.AppContext(selftest=True)
        self.addCleanup(ctx.close)
        client = TestClient(api.create_app(ctx), base_url="http://localhost")
        self.addCleanup(client.close)
        token = {api.TOKEN_HEADER: ctx.token}
        self.assertEqual(client.post("/api/shutdown", headers=token).status_code, 409)
        ctx.browser_mode = True
        self.assertEqual(client.post("/api/shutdown").status_code, 403)
        self.assertEqual(client.post("/api/shutdown", headers={**token, "Origin": "http://localhost:9000"}).status_code, 403)
        self.assertFalse(ctx.exit_requested.is_set())
        self.assertEqual(client.post("/api/shutdown", headers=token).status_code, 200)
        self.assertTrue(ctx.exit_requested.is_set())

        args = SimpleNamespace(verbose=False, port=0, headless=False, no_window=False, window_test=False)
        server = Mock()
        thread = Mock()
        thread.is_alive.return_value = False
        with (patch.object(main, "start_server", return_value=(server, thread, ctx)), patch.object(main, "setup_logging"),
              patch.object(main, "wait_ready", return_value=True), patch.object(main, "_say") as say,
              patch.object(main, "open_window", return_value=False), patch.object(main.webbrowser, "open", return_value=False)):
            self.assertEqual(main._run_instance(args), 5)
            self.assertIn("退出", say.call_args.args[0])
            self.assertTrue(server.should_exit)
            self.assertTrue(ctx._closed)

    def test_closed_stream_cancels_pending_page_and_closes_fetcher(self):
        ctx = api.AppContext(selftest=True)
        self.addCleanup(ctx.close)
        started, release = threading.Event(), threading.Event()
        url = "https://news.example/page"
        search = Mock(last_errors=[])
        search.search.return_value = [SearchResult("资料", url), SearchResult("第二页", url + "2")]
        ctx.rag.search = search

        def fetch(_url):
            started.set()
            release.wait(4)
            return FetchResult(url, ok=True, text="异环资料" * 100)

        with (patch("app.core.rag.build_fetcher") as factory, patch.object(ctx.rag, "store_page") as store):
            owned = factory.return_value
            owned.fetch.side_effect = fetch
            stream = ctx.rag.stream_answer("异环测试", allow_web=True)
            self.assertEqual(next(stream)["type"], "status")
            self.assertTrue(started.wait(2))
            stream.close()
            self.assertTrue(factory.call_args.kwargs["cancel_event"].is_set())
            release.set()
            self.assertTrue(ctx.rag.close())
            self.assertEqual(owned.fetch.call_count, 1)
            owned.close.assert_called_once()
            store.assert_not_called()

    def test_real_disconnect_interrupts_fetch_before_next_request_or_db_write(self):
        port = main.find_free_port()
        server, thread, ctx = main.start_server(port, selftest=True)
        self.addCleanup(main.stop_server, server, thread, ctx)
        self.assertTrue(main.wait_ready(port))
        url = "https://info.example/post"
        engine = ctx.offline_rag
        engine.search = Mock(last_errors=[])
        engine.search.search.return_value = [SearchResult("第一篇", url), SearchResult("后续", url + "/2")]
        started, stopped = threading.Event(), threading.Event()
        with (patch.object(engine, "retrieve", return_value={"best_score": 0.0, "facts": [], "chunks": []}),
              patch("app.core.rag.build_fetcher") as factory, patch.object(engine, "store_page") as store,
              httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={api.TOKEN_HEADER: ctx.token},
                           timeout=10, trust_env=False) as client):
            fetcher = factory.return_value

            def fetch(_url):
                started.set()
                if factory.call_args.kwargs["cancel_event"].wait(5):
                    stopped.set()
                return FetchResult(url, ok=True, text="异环资料" * 100)

            fetcher.fetch.side_effect = fetch
            with client.stream("POST", "/api/chat/stream", json={
                "question": "异环中尚未收录的测试问题", "allow_web": True, "allow_model": False,
            }) as response:
                self.assertEqual(response.status_code, 200)
                self.assertTrue(started.wait(2))
                self.assertIn("status", next(response.iter_lines()))
            self.assertTrue(stopped.wait(3))
            self.assertTrue(engine.close())
            self.assertEqual(fetcher.fetch.call_count, 1)
            store.assert_not_called()

    def test_cancelled_while_waiting_for_another_writer_skips_database(self):
        ctx = api.AppContext(selftest=True)
        self.addCleanup(ctx.close)
        url = "https://news.example/locked"
        started, cancelled = threading.Event(), threading.Event()
        result = {}

        def run():
            started.set()
            result.update(ingest.store_page(ctx.kb, ctx.config, url, "标题", "正文", validate=False,
                                            cancel_event=cancelled))

        with ctx.kb.page_lock(url):
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            self.assertTrue(started.wait(2))
            cancelled.set()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
        self.assertIsNone(result["doc_id"])
        self.assertFalse(ctx.kb.list_documents())

    def test_shutdown_waits_for_all_database_users(self):
        ctx = api.AppContext(selftest=True)
        self.addCleanup(ctx.close)
        finished = []

        def use_database(event, name):
            if event.wait(5):
                with ctx.library._lock:
                    ctx.kb.set_meta(name, "finished")
                finished.append(name)

        for owner, attr, event in ((ctx.library, "_sync_thread", ctx.library._sync_cancel),
                                   (ctx.updater, "_thread", ctx.updater._cancel),
                                   (ctx.updater, "_scheduler", ctx.updater._stop)):
            worker = threading.Thread(target=use_database, args=(event, attr), daemon=True)
            setattr(owner, attr, worker)
            worker.start()
        ctx.close()
        self.assertCountEqual(finished, ["_sync_thread", "_thread", "_scheduler"])
        self.assertFalse(ctx.library._sync_thread.is_alive())
        ctx.close()
