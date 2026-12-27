"""跨来源证据、资料操作互斥和用户数据保护。全部使用临时资料库。"""

from contextlib import closing
import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core import consistency, dedupe, ingest, player, provenance
from app.core.autoupdate import UpdateManager
from app.core.library import Library
from app.server.api import AppContext, TOKEN_HEADER, create_app
from tools.test_library import pack
from tools.test_upgrade import TemporaryLibrary


LEFT = "https://a.example/read"
RIGHT = "https://b.example/page"


class EvidenceRules(TemporaryLibrary):
    def field(self, url=LEFT, **extra):
        return self.kb.add_fact(**{"title": "样本·初始生命", "answer": "8424", "source_url": url,
                                  "extraction": "api", "source_type": "community", **extra})

    def test_only_live_links_not_domain_history_count(self):
        idx = self.field(tags="并入:b.example")
        self.assertEqual(consistency.reconcile(self.kb, False)["summary"]["multi"], 0)
        record = self.kb.get_fact(idx)
        dedupe.merge_into(self.kb, record, "8424", RIGHT)
        self.assertEqual(provenance.links(self.kb, self.kb.get_fact(idx)), [RIGHT])
        self.assertEqual(consistency.reconcile(self.kb, False)["changes"]["confirmed"], 1)
        self.kb.update_fact(idx, answer="8350")
        self.assertEqual(consistency.reconcile(self.kb, False)["summary"]["multi"], 0)

    def test_same_document_different_domains_and_paused_source(self):
        for url in (LEFT, RIGHT):
            self.kb.upsert_document(url, "副本", "same", chunks=["相同正文"])
            self.field(url)
        self.assertEqual(consistency.reconcile(self.kb, False)["summary"]["multi"], 0)
        old = self.kb.get_fact(self.field("https://wiki.biligame.com/yh/阿德勒", title="阿德勒·生日", answer="9月25日"))
        self.assertFalse(ingest._credit_multi_source(self.kb, old, RIGHT, old))
        self.assertEqual(provenance.links(self.kb, old), [])

    def test_content_replaced_or_removed_retires_links(self):
        ids = [self.kb.upsert_document(url, "资料", url, chunks=[url])[0] for url in (LEFT, RIGHT)]
        idx = self.field()
        row = self.kb.get_fact(idx)
        self.assertTrue(provenance.corroboration(self.kb, row, RIGHT, row))
        self.kb.upsert_document(RIGHT, "新正文", "updated", chunks=["新正文"])
        self.assertFalse(provenance.links(self.kb, row))
        self.assertTrue(provenance.corroboration(self.kb, row, RIGHT, row))
        self.kb.delete_document(ids[1])
        self.assertFalse(provenance.links(self.kb, row))

    def test_merged_description_is_not_independent_confirmation(self):
        title = "游戏类型"
        first = dict(title=title, answer="动作角色扮演游戏")
        second = dict(title=title, answer="开放世界动作角色扮演游戏")
        ingest.store_api_facts(self.kb, [first], url=LEFT)
        updated = ingest.store_api_facts(self.kb, [second], url=RIGHT)
        self.assertEqual((updated["duplicate"], updated["confirmed"]), (1, 0))
        self.assertFalse(provenance.links(self.kb, self.kb.get_fact(1)))

    def test_compare_scope_and_multi_value_order(self):
        self.field(tags="国服")
        other = dict(title="样本·初始生命", answer="8424", tags="日服")
        self.assertEqual(ingest.store_api_facts(self.kb, [other], url=RIGHT)["added"], 1)
        self.assertEqual(consistency.reconcile(self.kb, False)["summary"]["versioned"], 1)
        test = [dict(id=i, title="某物·区间", answer=a, source_url=u)
                for i, (a, u) in enumerate((("最低10最高20", LEFT), ("最低20最高10", RIGHT)))]
        self.assertEqual(consistency.vote(test)[0]["verdict"], "conflict")

    def test_mutual_links_do_not_vote_twice_or_erase_originals(self):
        self.field()
        self.field(RIGHT, answer="8,424 点")
        self.assertEqual(consistency.reconcile(self.kb, False)["changes"]["confirmed"], 2)
        self.assertEqual(consistency.reconcile(self.kb, False)["changes"]["skipped"], 2)
        for idx, expected in ((1, RIGHT), (2, LEFT)):
            self.assertEqual(provenance.links(self.kb, self.kb.get_fact(idx)), [expected])

    def test_protect_manual_record_when_other_source_disagrees(self):
        idx = self.field(source_type="manual", extraction="manual")
        before = self.kb.get_fact(idx)
        self.field(RIGHT, answer="9999")
        consistency.reconcile(self.kb, False)
        self.assertEqual(self.kb.get_fact(idx), before)


class LibraryControls(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.lib = Library(self.kb, self.config)
        self.addCleanup(self.lib.close)

    def test_pending_proposal_blocks_scheduler_and_can_still_commit(self):
        manager = UpdateManager(self.config, self.kb)
        manager.before_update = self.lib.before_update
        manager.update_blocked = self.lib.update_blocked
        preview = self.lib.prepare("pack", raw=pack())
        self.assertFalse(manager.trigger(["example"])["started"])
        manager._run(None, "startup", 1, 1)
        self.assertFalse(self.kb.get_meta("last_update_finished"))
        self.lib.apply(preview["token"])
        self.assertEqual(self.kb.stats()["facts"], 1)

    def test_no_empty_topic_backup_or_implicit_official_network_request(self):
        manager = UpdateManager(self.config, self.kb)
        manager.before_update = self.lib.before_update
        calls = []
        manager.official_probe = calls.append
        self.kb.add_fact(title="手动条目", answer="测试")
        self.config.set("auto_update", "topics", [], autosave=False)
        manager._run(None, "manual", 1, 1)
        self.assertFalse(self.lib.backups.catalog())
        manager._probe_official(self.config.section("auto_update"))
        self.assertEqual(calls, [])
        manager._probe_official(dict(official_watch=True, interval_hours=8))
        self.assertEqual(calls, [8])

    def test_document_review_and_isolation_survive_repeated_seed(self):
        self.load()
        # cn-20261222.1 已写入既有 6 篇官网摘要的人工复核记录。
        self.assertEqual(self.lib.status()["document_review"], [])
        self.assertTrue(next(e for e in player.timeline(self.kb) if "妮夏" in e["subjects"])["reviewed"])
        # 新增待复核 AI 摘要时，keep / isolate 结论与防篡改校验均须在重复加载种子后保留。
        first_url = "https://yh.wanmei.com/m/news/gamebroad/20261228/999001.html"
        second_url = "https://yh.wanmei.com/m/news/gamebroad/20261228/999002.html"
        self.kb.upsert_document(first_url, "待核对公告甲", "hash-a", source_type="official",
                                meta={"summary_origin": "ai"}, chunks=["待核对正文甲"])
        self.kb.upsert_document(second_url, "待核对公告乙", "hash-b", source_type="official",
                                meta={"summary_origin": "ai"}, chunks=["待核对正文乙"])
        pending = self.lib.status()["document_review"]
        self.assertEqual(len(pending), 2)
        item = next(d for d in pending if d["url"] == first_url)
        with self.assertRaises(ValueError):
            self.lib.review_doc(item["id"], "keep", "stale")
        self.lib.review_doc(item["id"], "keep", item["digest"])
        self.load()
        self.assertNotIn(item["url"], [d["url"] for d in self.lib.status()["document_review"]])
        later = next(d for d in pending if d["url"] == second_url)
        self.lib.review_doc(later["id"], "isolate", later["digest"])
        self.load()
        self.assertEqual(self.kb.get_document(later["id"])["status"], "revoked")
        self.assertNotIn(later["url"], [d["url"] for d in self.lib.status()["document_review"]])

    def test_corrupt_description_cannot_break_list(self):
        record = self.lib.backups.create()
        (self.lib.backups.root / "20261201-000000-111111111111.db").touch()
        (self.lib.backups.root / "20261201-000000-111111111111.json").write_text(
            '{"id":"20261201-000000-111111111111"}', encoding="utf8")
        self.assertEqual(self.lib.backups.catalog(), [record])

    def test_manual_edit_bounds_and_export(self):
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with closing(TestClient(create_app(ctx), base_url="http://localhost")) as client:
            client.headers[TOKEN_HEADER] = ctx.token
            endpoint = "/api/kb/facts"
            r = client.post(endpoint, json={"title": "检查条目", "answer": "旧值"})
            individual = endpoint + "/" + str(r.json()["id"])
            old = client.get(endpoint).json()["items"][0]["reading"]
            for changes in [{"status": "revoked"}, {"source_type": "official"}, {"answer": ""},
                            {"source_url": "file:///notes"}, {"confidence": 1}]:
                self.assertEqual(client.put(individual, json=changes).status_code, 400)
            self.assertFalse(ctx.library.backups.catalog())
            self.assertEqual(client.put(individual, json={"reading": old, "answer": "新值"}).status_code, 200)
            self.assertEqual(client.put(individual, json={"reading": old, "answer": "迟到"}).status_code, 409)
            self.assertEqual(self.kb.get_fact(1)["source_type"], "manual")
            self.assertEqual(len(ctx.library.backups.catalog()), 1)
            self.kb.set_meta("watchlist", '["私人收藏"]')
            self.kb.enqueue_topic("私人搜索记录", "chat")
            archive = client.get("/api/kb/export").json()
            text = json.dumps(archive, ensure_ascii=False)
            self.assertIn("新值", text)
            self.assertNotIn("私人", text)
            self.assertNotIn("db_path", text)
            self.assertEqual(client.delete(individual).status_code, 409)
            self.assertEqual(client.delete(individual, params={"reading": old}).status_code, 409)
            fresh = client.get(endpoint).json()["items"][0]["reading"]
            self.assertEqual(client.delete(individual, params={"reading": fresh}).status_code, 200)
            self.assertEqual(len(ctx.library.backups.catalog()), 2)

    def test_logical_size_includes_uncheckpointed_pages(self):
        self.kb.add_fact(title="体积", answer="本地条目" * 1000)
        self.assertGreater(self.kb.stats()["db_size_kb"], 4)
