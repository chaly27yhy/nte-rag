"""本机轻量对话历史接口与隔离性测试。"""

import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Config
from app.core import chat_history, paths, snapshots
from app.core.store import KnowledgeBase, topic_retry_key
from app.server.api import AppContext, TOKEN_HEADER, create_app


class ChatHistoryCases(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.enterContext(patch.object(paths, "_data_dir_cache", self.data_dir))
        env_patch = patch.dict(os.environ, {"NTE_RAG_DATA_DIR": str(self.data_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.kb = KnowledgeBase(self.data_dir / "knowledge.db")
        self.addCleanup(self.kb.close)
        self.config = Config(self.data_dir / "config.json")

    def test_crud_and_limit(self):
        self.assertEqual(chat_history.list_sessions(), [])
        created = chat_history.save_session({
            "messages": [
                {"role": "user", "content": "薄荷的生日是哪天？"},
                {"role": "assistant", "content": "薄荷的生日是 **6月1日**。", "degraded": True},
            ]
        })
        self.assertIn("薄荷的生日", created["title"])
        self.assertEqual(created["count"], 2)

        updated = chat_history.save_session({
            "id": created["id"],
            "messages": [
                {"role": "user", "content": "薄荷的生日是哪天？"},
                {"role": "assistant", "content": "薄荷的生日是 **6月1日**。"},
                {"role": "user", "content": "她的初始攻击呢？"},
                {"role": "assistant", "content": "75。"},
            ]
        })
        self.assertEqual(updated["id"], created["id"])
        self.assertEqual(updated["count"], 4)
        loaded = chat_history.get_session(created["id"])
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded["messages"]), 4)

        for i in range(chat_history.MAX_SESSIONS + 5):
            chat_history.save_session({"messages": [{"role": "user", "content": f"问题 {i}"}]})
        self.assertEqual(len(chat_history.list_sessions()), chat_history.MAX_SESSIONS)

        self.assertTrue(chat_history.delete_session(chat_history.list_sessions()[0]["id"]))
        self.assertFalse(chat_history.delete_session("missing-id"))
        chat_history.clear_sessions()
        self.assertEqual(chat_history.list_sessions(), [])

    def test_corrupt_file_and_invalid_id(self):
        path = self.data_dir / chat_history.HISTORY_FILENAME
        path.write_text("{broken json", encoding="utf-8")
        with self.assertRaises(chat_history.HistoryError):
            chat_history.list_sessions()
        self.assertIsNone(chat_history.get_session("../etc/passwd"))
        with self.assertRaises(ValueError):
            chat_history.save_session({"id": "../bad", "messages": [{"role": "user", "content": "hi"}]})
        with self.assertRaises(ValueError):
            chat_history.save_session({"messages": []})

    def test_broken_unreadable_and_oversized_files_are_preserved_for_every_operation(self):
        path = self.data_dir / chat_history.HISTORY_FILENAME
        with patch.object(Config, "apply_dev_env"):
            ctx = AppContext()
        self.addCleanup(ctx.kb.close)
        self.addCleanup(ctx.library.close)
        client = TestClient(create_app(ctx), base_url="http://localhost", headers={TOKEN_HEADER: ctx.token})
        self.addCleanup(client.close)
        route = "/api/chat/sessions"
        payload = {"messages": [{"role": "user", "content": "new"}]}
        for raw in (b"", b"{", b"[]", b'{"sessions":[{}]}', b'{"sessions":null}',
                    b" " * (chat_history.MAX_FILE_BYTES + 1)):
            with self.subTest(length=len(raw)):
                path.write_bytes(raw)
                for response in (client.get(route), client.get(route + "/abcd"), client.post(route, json=payload),
                                 client.delete(route + "/abcd"), client.delete(route)):
                    self.assertEqual(response.status_code, 409)
                    self.assertIn("chat_history.json", response.json()["detail"])
                self.assertEqual(path.read_bytes(), raw)
        path.write_bytes(b'{"sessions":[]}')
        with patch.object(Path, "open", side_effect=PermissionError), self.assertRaises(chat_history.HistoryError):
            chat_history.save_session(payload)
        self.assertEqual(chat_history.list_sessions(), [])
        self.assertEqual(client.post(route, json=payload).status_code, 200)

    def test_remove_queue_by_id_keeps_manual_topic_and_other_tasks(self):
        with patch.object(Config, "apply_dev_env"):
            ctx = AppContext()
        self.addCleanup(ctx.kb.close)
        self.addCleanup(ctx.library.close)
        client = TestClient(create_app(ctx), base_url="http://localhost")
        self.addCleanup(client.close)
        ctx.config.set("auto_update", "topics", ["共用主题"])
        ctx.kb.enqueue_topic("共用主题", origin="chat")
        ctx.kb.enqueue_topic("其他主题")
        task = ctx.kb.list_topics()[0]
        ctx.kb.save_topic_retry(task["topic"], "pending", queue_id=task["id"])
        route = f"/api/topics/queue/{task['id']}"
        self.assertEqual(client.delete(route).status_code, 403)
        client.headers[TOKEN_HEADER] = ctx.token
        self.assertEqual(client.delete(route).status_code, 200)
        self.assertEqual(client.delete(route).status_code, 404)
        self.assertFalse(ctx.kb.get_meta(topic_retry_key("共用主题")))
        ctx.kb.defer_topic(task["topic"], queue_id=task["id"], now=100)
        data = client.get("/api/topics").json()
        self.assertEqual(data["configured"], ["共用主题"])
        self.assertEqual([row["topic"] for row in data["queue"]], ["其他主题"])

    def test_api_routes_and_export_isolation(self):
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with closing(TestClient(create_app(ctx), base_url="http://localhost")) as client:
            self.assertEqual(client.get("/api/chat/sessions").status_code, 403)
            client.headers[TOKEN_HEADER] = ctx.token
            res = client.post("/api/chat/sessions", json={
                "messages": [
                    {"role": "user", "content": "隐私测试问题_SECRET_CHAT_MARKER"},
                    {"role": "assistant", "content": "回答", "citations": [{"index": 1, "title": "出处", "url": "https://example.org"}]},
                ]
            })
            self.assertEqual(res.status_code, 200)
            sid = res.json()["session"]["id"]

            listing = client.get("/api/chat/sessions").json()["items"]
            self.assertEqual(len(listing), 1)
            self.assertEqual(listing[0]["id"], sid)
            self.assertEqual(client.get(f"/api/chat/sessions/{sid}").status_code, 200)
            self.assertEqual(client.get("/api/chat/sessions/not-found").status_code, 404)

            exported = client.get("/api/kb/export").text
            self.assertNotIn("SECRET_CHAT_MARKER", exported)
            self.assertTrue(snapshots.validate(self.kb._conn))

            self.assertEqual(client.delete(f"/api/chat/sessions/{sid}").status_code, 200)
            self.assertEqual(client.get("/api/chat/sessions").json()["items"], [])


if __name__ == "__main__":
    unittest.main()
