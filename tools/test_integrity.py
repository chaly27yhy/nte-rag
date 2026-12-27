"""存储、证据、增量包、回滚预览与并发写入的离线回归。"""

import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Config
from app.core import consistency, editions, ingest, library, provenance, snapshots, store, transfer
from app.server.api import AppContext, TOKEN_HEADER, create_app

A, B, C = ("https://" + host + ".example/article" for host in "abc")


class TemporaryStore(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = Config(path=self.folder / "config.json")
        self.kb = store.KnowledgeBase(self.folder / "db.sqlite")
        self.addCleanup(self.kb.close)
        self.lib = library.Library(self.kb, self.config)
        self.addCleanup(self.lib.close)
        self.db = self.kb._conn

    def fact(self, url=A, **kwargs):
        return self.kb.add_fact(**{"title": "星光·初始攻击", "answer": "8424", "source_url": url,
                                  "extraction": "table", "source_type": "wiki", "tags": "测试字段", **kwargs})

    def api(self):
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext(selftest=True)
        self.addCleanup(ctx.library.close)
        client = TestClient(create_app(ctx), base_url="http://localhost")
        self.addCleanup(client.close)
        return client, {TOKEN_HEADER: ctx.token}


class AtomicStore(TemporaryStore):
    def test_fact_and_document_rollbacks_include_fts_and_links(self):
        idx, _ = self.kb.upsert_document(A, "文档", "abc", chunks=["正文内容"])
        active, other = self.fact(), self.fact(B)
        self.assertEqual(consistency.reconcile(self.kb, False)["changes"]["confirmed"], 2)
        before = self.kb.get_fact(active)
        original = self.kb.get_fact(other)
        for trigger, run in [
            ("BEFORE DELETE ON documents", lambda: self.kb.delete_document(idx)),
            ("BEFORE UPDATE OF status ON documents", lambda: self.kb.revoke_source(A)),
            ("BEFORE UPDATE OF supersedes_id ON facts", lambda: self.kb.supersede_fact(active, other)),
            ("BEFORE UPDATE OF simhash ON facts", lambda: self.kb.update_fact(active, answer="新的条目")),
            ("BEFORE DELETE ON facts", lambda: self.kb.delete_fact(active)),
        ]:
            with self.subTest(trigger=trigger):
                self.db.execute(f"CREATE TRIGGER fail {trigger} BEGIN SELECT RAISE(ABORT,'test'); END;")
                with self.assertRaises(sqlite3.IntegrityError):
                    run()
                self.assertFalse(self.db.in_transaction)
                self.db.execute("DROP TRIGGER fail")
                self.kb.set_meta("unrelated", "commit")
                self.assertEqual(self.kb.get_fact(active), before)
                self.assertEqual(self.kb.get_fact(other), original)
                self.assertEqual(self.kb.get_document(idx)["status"], "active")
                self.assertEqual(provenance.links(self.kb, before), [B])
                self.assertEqual(provenance.links(self.kb, original), [A])
                self.assertTrue(self.kb.search_chunks("正文内容"))
                if self.kb.fts_enabled:
                    self.assertEqual(self.db.execute("SELECT COUNT(*) FROM facts_fts").fetchone()[0], 2)
                    self.assertEqual(self.db.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0], 1)

    def test_failed_index_insert_does_not_leave_fact(self):
        if not self.kb.fts_enabled:
            self.skipTest("FTS5 不可用")
        with patch.object(store.chunkmod, "tokens_to_index", side_effect=ValueError("index")):
            with self.assertRaises(ValueError):
                self.fact()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.kb.list_facts(), [])

    def test_like_metacharacters_are_literal_in_all_four_paths(self):
        self.kb.fts_enabled = False
        text = r"值\%_"
        self.fact(answer=text)
        self.fact(B, answer="普通内容")
        self.kb.upsert_document(A, text, "1", chunks=[text])
        self.kb.upsert_document(B, "普通内容", "2", chunks=["普通内容"])
        for literal in ("%", "_", "\\", text):
            with self.subTest(literal=literal):
                self.assertEqual(self.kb.facts_page(keyword=literal)["total"], 1)
                self.assertEqual(self.kb.documents_page(keyword=literal)["total"], 1)
                self.assertEqual([r["id"] for r in self.kb._like_facts([literal], 10)], [1])
                with patch.object(store.chunkmod, "tokenize_query", return_value=[literal]):
                    self.assertEqual([r["url"] for r in self.kb.search_chunks(literal)], [A])

    def test_delete_retires_only_derived_facts(self):
        doc = self.kb.upsert_document(A, "文档", "hash", chunks=["正文"])[0]
        derived = [self.fact(extraction=kind, status="conflict" if kind == "llm" else "active")
                   for kind in ("", "llm", "table")]
        kept = [self.fact(extraction=kind) for kind in ("api", "manual", "local_pack")]
        kept += [self.fact(source_type="manual"), self.fact(B)]
        self.kb.delete_document(doc)
        self.assertTrue(all(self.kb.get_fact(i)["status"] == "superseded" for i in derived))
        self.assertTrue(all(self.kb.get_fact(i)["status"] == "active" for i in kept))
        self.assertFalse(self.kb.list_chunks(doc))
        self.assertFalse(self.kb.get_document(doc))

    def test_repair_refreshes_fts_and_uses_store_time(self):
        idx = self.fact(tags="待复核")
        payload = {"facts": [], "reviewed_facts": [editions.identity(self.kb.get_fact(idx))]}
        with patch.object(store, "_now", return_value="2026-12-27T00:02:00+08:00"):
            editions.repair(self.kb, payload)
        row = self.kb.get_fact(idx)
        self.assertEqual(row["updated_at"], "2026-12-27T00:02:00+08:00")
        self.assertEqual(row["tags"], "本地已核对")
        if self.kb.fts_enabled:
            tokens = self.db.execute("SELECT tokens FROM facts_fts WHERE rowid=?", (idx,)).fetchone()[0]
            self.assertIn("核对", tokens)
            self.assertNotIn("复核", tokens)


class EvidenceIntegrity(TemporaryStore):
    def test_grant_is_atomic_and_unrelated_version_keeps_its_support(self):
        idx = self.fact(version="1.2")
        row = self.kb.get_fact(idx)
        with patch.object(self.kb, "_refresh_fact_fts", side_effect=ValueError("failed to index")):
            with self.assertRaises(ValueError):
                ingest._credit_multi_source(self.kb, row, B)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.kb.get_fact(idx), row)
        self.assertEqual(provenance.links(self.kb, row), [])
        self.assertTrue(ingest._credit_multi_source(self.kb, row, B))
        self.kb.delete_fact(self.fact(B, version="1.1"))
        self.assertEqual(provenance.links(self.kb, row), [B])
        self.kb.update_fact(idx, tags="调整过的标签", confidence=0.977)
        changed = self.kb.get_fact(idx)
        self.assertIn("多源确认", changed["tags"])
        self.assertEqual(changed["confidence"], 1.0)
        self.kb.revoke_source(B)
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 0.977)
        self.assertEqual(self.kb.get_fact(idx)["tags"], "调整过的标签")

    def test_clipped_bonus_survives_one_of_two_removed_links_then_restores_base(self):
        idx = self.fact(confidence=0.985)
        docs = [self.kb.upsert_document(url, "依据", url, chunks=[url])[0] for url in (B, C)]
        row = self.kb.get_fact(idx)
        self.assertTrue(ingest._credit_multi_source(self.kb, row, B, row))
        self.assertFalse(ingest._credit_multi_source(self.kb, row, C, row))
        self.kb.delete_document(docs[0])
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 1.0)
        self.assertEqual(provenance.links(self.kb, row), [C])
        self.kb.upsert_document(C, "替换", "changed", chunks=["修订正文"])
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 0.985)
        self.assertEqual(self.kb.get_fact(idx)["tags"], row["tags"])
        self.assertEqual(provenance.links(self.kb, row), [])
        self.kb.delete_document(docs[1])
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 0.985)

    def test_revoke_isolate_and_changed_reading_invalidate_reciprocal_credit(self):
        for action in ("revoke", "isolate", "edit", "delete"):
            with self.subTest(action=action):
                a, b = A + action, B + action
                self.kb.upsert_document(b, "依据", "h", meta={"connector": "local_pack"}, chunks=["文本"])
                first = self.fact(a, title=action + "·初始攻击", confidence=0.73)
                second = self.fact(b, title=action + "·初始攻击")
                consistency.reconcile(self.kb, False)
                self.assertEqual(self.kb.get_fact(first)["confidence"], 0.81)
                if action == "revoke":
                    self.kb.revoke_source(b)
                elif action == "isolate":
                    doc = self.kb.list_documents(keyword=b)[0]
                    self.lib.review_doc(doc["id"], "isolate", "h")
                    self.assertEqual(self.kb.get_fact(second)["status"], "revoked")
                elif action == "edit":
                    self.kb.update_fact(second, answer="2345")
                else:
                    self.kb.delete_fact(second)
                row = self.kb.get_fact(first)
                self.assertEqual(row["confidence"], 0.73)
                self.assertNotIn("多源确认", row["tags"])
                self.assertFalse(provenance.links(self.kb, row))

    def test_missing_link_reconciles_only_when_writing(self):
        idx = self.fact(confidence=0.963)
        ingest._credit_multi_source(self.kb, self.kb.get_fact(idx), B)
        with self.db:
            self.db.execute("DELETE FROM fact_links")
        consistency.reconcile(self.kb, True)
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 1.0)
        consistency.reconcile(self.kb, False)
        self.assertEqual(self.kb.get_fact(idx)["confidence"], 0.963)
        self.assertNotIn("多源确认", self.kb.get_fact(idx)["tags"])

    def test_link_and_metadata_only_changes_are_visible(self):
        idx = self.fact()
        before = library.records(self.kb)
        self.kb.update_fact(idx, confidence=0.78, tags="新标签")
        after = library.records(self.kb)
        delta = library.delta(before, after, {})
        self.assertEqual(delta[0]["action"], "metadata")
        self.assertIn("新标签", delta[0]["after"])
        self.assertIn("0.78", delta[0]["after"])
        provenance.corroboration(self.kb, self.kb.get_fact(idx), B)
        self.assertEqual(library.delta(after, library.records(self.kb), {})[0]["kind"], "fact_link")

    def test_export_overlap_roundtrip_rejects_forged_digest_and_different_body(self):
        full = "完整原文含有重叠内容与换行"
        doc = self.kb.upsert_document(A, "资料", hashlib.sha1(full.encode()).hexdigest(),
                                      chunks=["完整原文含有重叠", "重叠内容与换行 "])[0]
        row = self.kb.get_document(doc)
        package = transfer.export_pack(self.kb, [dict(kind="document", id=doc, key=transfer.export_key("document", row))])
        raw = json.dumps(package).encode()
        self.assertFalse(self.lib.prepare("pack", raw=raw)["token"])
        self.assertEqual(transfer.import_pack(self.kb, raw)["skipped"], [])
        self.assertEqual(transfer.import_pack(self.kb, raw)["duplicates"], 1)
        self.assertEqual(self.kb.get_document(doc), row)
        package["edition"] = "cn-20260101.123"
        package["documents"][0]["chunks"][0] = "不同正文"
        with self.assertRaisesRegex(ValueError, "正文摘要"):
            transfer.import_pack(self.kb, json.dumps(package).encode())
        package["documents"][0].pop("content_hash")
        report = transfer.import_pack(self.kb, json.dumps(package).encode())
        self.assertIn("同址不同正文", report["skipped"][0]["reason"])


class SnapshotIntegrity(TemporaryStore):
    def test_prune_by_count_or_size_always_keeps_manual_legacy_and_latest(self):
        backup = self.lib.backups
        manual = backup.create()
        legacy = backup.create("历史备份", automatic=True)
        legacy.pop("automatic")
        info = backup.root / (legacy["id"] + ".json")
        info.write_text(json.dumps(legacy), encoding="utf-8")
        with patch.object(snapshots, "AUTO_KEEP", 2):
            items = [backup.create("更新前", automatic=True) for _ in range(3)]
        self.assertEqual({s["id"] for s in backup.catalog()},
                         {s["id"] for s in [manual, legacy, *items[1:]]})
        self.assertFalse((backup.root / (items[0]["id"] + ".db")).exists())
        with patch.object(snapshots, "AUTO_BYTES", 1):
            last = backup.create("编辑前", automatic=True)
        self.assertEqual({s["id"] for s in backup.catalog()}, {manual["id"], legacy["id"], last["id"]})
        self.assertEqual(len(list(backup.root.glob("*.db"))), 3)
        self.assertEqual(len(list(backup.root.glob("*.json"))), 3)
        with self.assertRaises(ValueError):
            backup.delete("../db")
        with patch.object(snapshots, "validate", side_effect=ValueError("校验失败")):
            with self.assertRaises(ValueError):
                backup.create(automatic=True)
        self.assertEqual(len(list(backup.root.glob("*.db"))), 3)

    def test_restore_preview_shows_queue_log_and_link_changes_without_storing_topics(self):
        idx = self.fact()
        self.kb.enqueue_topic("只在补查队列", origin="chat")
        log = self.kb.start_update_log("test", "日志中的私人提问")
        provenance.corroboration(self.kb, self.kb.get_fact(idx), B)
        snap = self.lib.backups.create()
        self.kb.mark_topic_run("只在补查队列")
        self.kb.finish_update_log(log, "ok")
        self.kb.revoke_source(B)
        result = self.lib.prepare("restore", snapshot=snap["id"])
        changes = result["restore_changes"]
        self.assertEqual(changes["topic_queue"]["changed"], 1)
        self.assertEqual(changes["update_logs"]["changed"], 1)
        self.assertEqual(changes["fact_links"]["added"], 1)
        self.assertFalse(any(s in json.dumps(result, ensure_ascii=False) for s in ("只在补查队列", "私人提问")))
        with self.assertRaises(ValueError):
            self.lib.delete_snapshot(snap["id"])
        self.lib.apply(result["token"])
        self.assertEqual(provenance.links(self.kb, self.kb.get_fact(idx)), [B])
        self.assertTrue(self.kb.dequeue_topics())
        self.assertNotIn("只在补查队列", self.kb.get_meta("library_history"))
        self.assertNotIn("私人提问", self.kb.get_meta("library_history"))

    def test_only_authenticated_request_can_delete_snapshot(self):
        client, headers = self.api()
        route = "/api/library/snapshots"
        snap = client.post(route, headers=headers).json()
        self.assertFalse(snap["automatic"])
        path = route + "/" + snap["id"]
        self.assertEqual(client.delete(path).status_code, 403)
        self.assertEqual(len(self.lib.backups.catalog()), 1)
        self.assertEqual(client.delete(path, headers=headers).status_code, 200)
        self.assertEqual(client.delete(path, headers=headers).status_code, 409)
        self.assertEqual(list(self.lib.backups.root.iterdir()), [])

    def test_confirmation_keeps_new_official_health(self):
        self.kb.set_meta("source_health:official", '{"state":"failed"}')

        def scan(work, *args):
            work.upsert_document(A, "新公告", "hash", chunks=["公告正文"])
            return {"health": {"official": {"state": "ok", "pages": 1}}, "pages": 1}

        with patch.object(self.lib, "_scan", side_effect=scan):
            preview = self.lib.prepare("official")
        expected = self.kb.get_meta("source_health:official")
        self.assertEqual(json.loads(expected)["state"], "ok")
        self.lib.apply(preview["token"])
        self.assertEqual(self.kb.get_meta("source_health:official"), expected)

    def test_concurrent_document_and_fact_delete_guard_even_in_same_second(self):
        client, headers = self.api()
        with patch.object(store, "_now", return_value="2026-12-22T00:02:00+08:00"):
            self.kb.upsert_document(A, "标题", "h1", chunks=["一"])
            self.fact()
            for table in ("facts", "documents"):
                route = "/api/kb/" + table
                row = client.get(route, headers=headers).json()["items"][0]
                path = route + "/" + str(row["id"])
                if table == "facts":
                    self.kb.update_fact(row["id"], tags="其他窗口已改标签")
                else:
                    self.kb.upsert_document(A, "标题", "h2", chunks=["二"])
                count = len(self.lib.backups.catalog())
                for params in ({}, {"reading": row["reading"]}):
                    self.assertEqual(client.delete(path, params=params, headers=headers).status_code, 409)
                self.assertEqual(len(self.lib.backups.catalog()), count)
                current = client.get(route, headers=headers).json()["items"][0]
                self.assertEqual(current["updated_at"], row["updated_at"])
                self.assertNotEqual(current["reading"], row["reading"])
                response = client.delete(path, params={"reading": current["reading"]}, headers=headers)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()["backup"]["automatic"])
                self.assertFalse(client.get(route, headers=headers).json()["items"])
