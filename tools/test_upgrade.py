"""国服资料版本、来源复核、采集健康和旧库升级回归。均不联网。"""

import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from app import __version__
from app.config import Config
from app.core import consistency, decisions, editions, ingest, library, provenance, search
from app.core.fetch import FetchResult
from app.core.rag import RagEngine
from app.core.store import KnowledgeBase
from tools.release_checks import check_homepage_metadata
from tools.release_seed import write_release_seed

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "seed/seed_kb.json"
DEC = "https://yh.wanmei.com/m/news/gamebroad/20261216/265609.html"
DELAY = "https://yh.wanmei.com/m/news/gamebroad/20261217/265658.html"


class TemporaryLibrary(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = Config(path=self.folder / "config.json")
        self.kb = KnowledgeBase(self.folder / "kb.db")
        self.addCleanup(self.kb.close)
        self.release = write_release_seed(SEED, self.folder / "current.json")
        self.engine = RagEngine(self.config, self.kb)

    def load(self):
        report = ingest.load_seed(self.kb, self.config, self.release)
        self.assertEqual(report["failed"], 0)
        return report


class UpgradeCases(TemporaryLibrary):
    def test_old_install_then_current_delta(self):
        old = write_release_seed(SEED, self.folder / "base.json", base_only=True)
        self.assertNotEqual(ingest.seed_fingerprint(old), ingest.seed_fingerprint(self.release))
        ingest.load_seed(self.kb, self.config, old)
        self.assertEqual(self.kb.latest_notice_date(), "2026-12-09")
        note = self.kb.add_fact(title="自有备注", answer="保留测试", source_type="manual")
        current = self.load()
        self.assertEqual(current["facts"], 4)
        self.assertEqual(self.kb.latest_notice_date(), "2026-12-17")
        self.assertEqual(self.kb.get_fact(note)["answer"], "保留测试")
        self.assertEqual(self.load()["facts"], 0)
        self.assertEqual(self.kb.stats()["facts"], 271)
        self.assertEqual(self.kb.get_meta("data_edition"), "cn-20261222.2")
        self.assertEqual(self.kb._conn.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_archived_and_packaged_views_match(self):
        self.load()
        with closing(KnowledgeBase(self.folder / "source.db")) as live:
            ingest.load_seed(live, self.config, SEED)
            for k, count in [("documents", 42), ("chunks", 109), ("facts", 270)]:
                self.assertEqual(live.stats()[k], count)
                self.assertEqual(live.stats()[k], self.kb.stats()[k])
        self.assertNotIn("wiki.biligame.com/yh/", self.release.read_text(encoding="utf8"))

    def test_homepage_metadata_rejects_stale_or_missing_fields(self):
        self.load()
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        check_homepage_metadata(html, self.kb)
        stats = self.kb.stats()
        for label, value in [
            ("版本", f"v{__version__}"), ("批次", self.kb.get_meta("data_edition")),
            ("公告截止日", self.kb.latest_notice_date()), ("文档数", f"{stats['documents']} 篇资料"),
            ("事实数", f"{stats['facts']} 条事实"),
        ]:
            with self.subTest(field=label), self.assertRaisesRegex(ValueError, label):
                # 其它位置保留正确值也不能掩盖首页展示错误。
                check_homepage_metadata(html.replace(value, "1" + value) + f"<p>{value}</p>", self.kb)
        for page in ("", html + html):
            with self.assertRaisesRegex(ValueError, "hero-freshness"):
                check_homepage_metadata(page, self.kb)
        self.kb.set_meta("data_as_of", "2000-01-01")
        with self.assertRaisesRegex(ValueError, "as_of"):
            check_homepage_metadata(html, self.kb)

    def test_reviewed_edition_clears_queue_and_adds_pity_rule(self):
        self.load()
        self.assertEqual(library.inspect(self.kb)["review"], [])
        self.assertEqual(library.document_queue(self.kb), [])
        hits = self.kb.search_facts("新限定池和返场池的保底和礼遇奖励互通吗")
        self.assertEqual(hits[0]["title"], "限定池与返场池的保底与礼遇计数规则")
        self.kb.upsert_document(DELAY, "国服 1.6 版本维护延长公告", "mutated-hash", source_type="official",
                                meta={"summary_origin": "ai"}, chunks=["来源正文已变更"])
        self.assertEqual([d["url"] for d in library.document_queue(self.kb)], [DELAY])

    def test_adjust_intent_and_test_timeline_rank_top_one(self):
        self.load()
        patch_res = self.engine.collect_evidence("残虹时装「堇色流火」这次更新做了什么调整？", allow_web=False)
        patch_ev = self.engine.build_evidence(patch_res)
        self.assertIn("263926.html", patch_ev[0]["url"])
        lore_res = self.engine.collect_evidence("《异环》在公测前进行过哪些测试？共存测试是什么时候进行的？", allow_web=False)
        lore_ev = self.engine.build_evidence(lore_res)
        self.assertEqual(lore_ev[0]["title"], "异环三次限号删档测试名称与时间")
        self.assertIn("2025 年 12 月 23 日", lore_ev[0]["text"])
        self.assertIn("2026 年 2 月 4 日", lore_ev[0]["text"])

    def test_snapshot_fingerprint_does_not_block_whole_site(self):
        url, bad_hash = decisions.BAD_SNAPSHOT
        doc_id, _ = self.kb.upsert_document(url, "旧首页", bad_hash, chunks=["旧首页快照"])
        note = self.kb.add_fact(title="笔记", answer="保留", source_url=url, source_type="manual")
        auto = self.kb.add_fact(title="普通资料", answer="已核实内容", source_url=url)
        self.assertEqual(self.load()["repairs"]["snapshots"], [doc_id])
        self.assertEqual(self.kb.get_document(doc_id)["status"], "revoked")
        for key in [note, auto]:
            self.assertEqual(self.kb.get_fact(key)["status"], "active")
        self.kb.upsert_document(url, "新首页", "fresh", chunks=["核对后的首页"])
        self.assertFalse(self.load()["repairs"]["snapshots"])
        self.assertEqual(self.kb.get_document(doc_id)["status"], "active")

    def test_date_repair_protects_notes_and_other_versions(self):
        fields = dict(title="同名资料", answer="核对日期", source_url="https://example.org/news")
        records = [self.kb.add_fact(**fields, **opts) for opts in
                   ({"source_type": "manual"}, {"version": "1.3"}, {"extraction": "table"})]
        fact = dict(**fields, version="1.6", date_kind="published", effective_from="2026-12-16")
        report = editions.repair(self.kb, {"facts": [fact]})
        self.assertEqual(report["filled"], records[2:])
        self.assertFalse(self.kb.get_fact(records[0])["version"])
        self.assertEqual(self.kb.get_fact(records[1])["version"], "1.3")
        self.assertEqual(self.kb.get_fact(records[2])["date_kind"], "published")

    def test_no_inferred_opening_from_planned_time(self):
        self.load()
        result = self.engine.answer("国服1.6实际几点开服？", allow_web=False)
        self.assertIn(DELAY, [r["url"] for r in result.citations])
        self.assertRegex(result.text, r"未确认|无法确认|未给出")
        self.assertNotIn("11:00 已开服", result.text)
        self.assertIn("2027-01-07", self.engine.answer("妮夏卡池何时结束？", allow_web=False).text)


class EvidenceCases(TemporaryLibrary):
    def test_same_publisher_and_context(self):
        self.assertEqual(provenance.article_key(DEC), provenance.article_key(DEC.replace("/m/", "/")))
        self.assertEqual(search.classify_source("https://other.wanmei.com/"), "community")
        self.assertEqual(search.classify_source("https://looks-like-wiki.example/"), "community")
        a = dict(id=1, title="样本·生命", answer="1000", source_url="https://m.wywyx.com/test")
        b = dict(a, id=2, source_url="https://www.wywyx.com/wiki")
        self.assertEqual(consistency.vote([a, b])[0]["verdict"], "single")
        c = dict(b, region="日服", source_url="https://independent.example/answer")
        self.assertEqual(consistency.vote([dict(a, region="国服"), c])[0]["verdict"], "versioned")
        self.assertFalse(provenance.comparable(dict(a, version="1.5"), dict(c, version="1.6")))

    def test_traceable_link_loses_credit_on_edit(self):
        source, other = "https://a.example/doc", "https://b.example/doc"
        data = dict(title="角色·初始攻击", answer="75", version="1.3")
        idx = self.kb.add_fact(**data, source_url=source)
        saved = self.kb.get_fact(idx)
        self.assertFalse(ingest._credit_multi_source(self.kb, saved, other, dict(data, version="1.6")))
        self.assertFalse(ingest._credit_multi_source(self.kb, saved, other, dict(data, answer="75%")))
        self.assertTrue(ingest._credit_multi_source(self.kb, saved, other, data))
        self.assertEqual(provenance.links(self.kb, saved), [other])
        self.kb.update_fact(idx, answer="80")
        self.assertFalse(provenance.links(self.kb, self.kb.get_fact(idx)))

    def test_cross_host_copy_cannot_confirm_itself(self):
        for url in ("https://a.example/doc", "https://b.example/doc"):
            self.kb.upsert_document(url, "重发内容", "shared-content", chunks=["重发内容"])
        idx = self.kb.add_fact(title="攻击", answer="75", source_url="https://a.example/doc")
        row = self.kb.get_fact(idx)
        self.assertFalse(ingest._credit_multi_source(self.kb, row, "https://b.example/doc", row))
        self.assertFalse(provenance.links(self.kb, row))

    def test_catalog_detects_empty_and_preserves_last_success(self):
        f = Mock()
        f.cooldown_left.return_value = 0
        f.get_html.return_value = f'<a href="{DEC}">异环版本更新公告</a>'
        f.fetch.return_value = FetchResult(url=DEC, final_url=DEC, title="异环更新公告", ok=True,
            text="《异环》国服 1.6 版本更新公告。" + "".join(f"第{i}项活动将在维护结束后开启。" for i in range(30)))
        ids = ["official_news", "official_broad"]
        ok = ingest.ingest_sources(self.kb, self.config, f, source_ids=ids, per_source_limit=1)
        self.assertEqual(f.fetch.call_count, 1)
        self.assertEqual(ok["health"]["official_broad"]["reused"], 1)
        f.get_html.return_value = "<html>空列表</html>"
        error = ingest.ingest_sources(self.kb, self.config, f, source_ids=ids)
        for key in ids:
            self.assertEqual(error["health"][key]["state"], "no_links")
            self.assertTrue(ok["health"][key]["last_success"])
            self.assertEqual(error["health"][key]["last_success"], ok["health"][key]["last_success"])


if __name__ == "__main__":
    unittest.main()
