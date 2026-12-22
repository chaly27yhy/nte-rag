"""时效、离线问答和无模型模式共用隔离的资料库与模拟官网。"""
import json
import time
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core import freshness
from app.core.library import Library
from app.server.api import AppContext, TOKEN_HEADER, create_app
from tools.test_official_sync import DETAIL, Feed, LATE, SITE, TODAY, article
from tools.test_upgrade import TemporaryLibrary

NOW = TODAY.timestamp()


class ReviewCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.lib = Library(self.kb, self.config)
        self.addCleanup(self.lib.close)
        self.feed = Feed()
        stub = patch("app.core.library.build_fetcher", return_value=self.feed)
        self.factory = stub.start()
        self.addCleanup(stub.stop)
        clock = patch("app.core.library.time", wraps=time)
        self.clock = clock.start()
        self.clock.time.return_value = NOW
        self.addCleanup(clock.stop)

    def sync(self):
        self.lib.start_official()
        self.lib._sync_thread.join(6)
        self.assertFalse(self.lib.official_status()["running"])

    def status(self, later=0):
        return freshness.status(self.kb, NOW + later)

    def test_empty_seeded_or_only_probed_is_never_checked(self):
        self.assertTrue(self.status()["stale"])
        self.load()
        self.kb.set_meta("last_official_probe", str(NOW))
        info = self.status()
        self.assertEqual(info["notice_date"], "2026-12-17")
        self.assertEqual(info["last_success"], "")
        self.assertIn("可能过期", info["message"])
        self.factory.assert_not_called()

    def test_recent_offline_is_checked_until_boundary(self):
        self.sync()
        self.assertEqual(self.status()["last_success"], "2026-12-22 18:25")
        self.assertEqual(self.status()["notice_date"], "2026-12-20")
        self.feed.offline = True
        self.factory.reset_mock()
        self.assertFalse(self.status(86399)["stale"])
        self.assertIn("24 小时", self.status(86400)["reason"])
        self.factory.assert_not_called()

    def test_failure_and_partial_override_success_but_preserve_stamp(self):
        self.sync()
        before = self.status()["last_success"]
        self.clock.time.return_value += 600
        self.feed.offline = True
        self.sync()
        self.assertIn("未能", self.status(600)["reason"])
        self.assertEqual(self.status(600)["last_success"], before)
        self.feed.offline = False
        self.feed.pages[LATE] = article(LATE, "《异环》国际服维护公告", DETAIL)
        self.sync()
        self.assertIn("部分", self.status(600)["reason"])
        self.assertEqual(self.status(600)["last_success"], before)
        del self.feed.pages[LATE]
        self.sync()
        self.assertFalse(self.status(600)["stale"])
        self.assertNotEqual(self.status(600)["last_success"], before)

    def test_preview_requires_acceptance_or_a_confirmed_no_op(self):
        self.load()
        token = self.lib.prepare("official")["token"]
        self.assertIn("尚未入库", self.status()["message"])
        self.assertFalse(self.status()["last_success"])
        self.lib.cancel(token)
        self.assertTrue(self.status()["stale"])
        self.assertFalse(self.status()["last_success"])
        token = self.lib.prepare("official")["token"]
        self.clock.time.return_value += 3600
        self.lib.apply(token)
        self.assertEqual(self.status(3600)["last_success"], "2026-12-22 18:25")
        self.assertFalse(self.status(3600)["stale"])
        self.assertFalse(self.lib.prepare("official")["token"])
        self.assertEqual(self.status(3600)["last_success"], "2026-12-22 19:25")

    def test_latest_manual_or_background_check_decides(self):
        self.sync()
        self.clock.time.return_value += 300
        self.feed.offline = True
        self.assertFalse(self.lib.prepare("official")["token"])
        self.assertIn("未能", self.status(300)["reason"])
        self.clock.time.return_value += 300
        self.feed.offline = False
        self.sync()
        self.assertFalse(self.status(600)["stale"])

    def test_missing_invalid_or_future_dates_are_not_success(self):
        self.load()
        for raw in ("[]", "{", '{"state":"ok","success_at":"oops"}',
                    '{"state":"ok","success_at":NaN,"checked_at":1}'):
            self.kb.set_meta("official_sync_result", raw)
            self.assertTrue(self.status()["stale"])
            json.dumps(self.lib.official_status(), allow_nan=False)
        self.kb.set_meta("official_sync_result", json.dumps(dict(
            state="ok", success_at=NOW + 7200, checked_at=NOW + 7200)))
        self.assertIn("时间", self.status()["reason"])
        self.assertFalse(self.status()["last_success"])
        self.assertTrue(self.status(-10 * 86400)["stale"])

    def test_recent_check_but_very_old_publication(self):
        self.clock.time.return_value += 40 * 86400
        self.sync()
        self.assertIn("30 天", self.status(40 * 86400)["message"])

    def test_unprocessed_articles_require_another_round_before_success(self):
        for i in range(9):
            url = SITE + f"20261220/{77770 + i}.html"
            self.feed.pages[url] = article(url, f"《异环》活动公告{i}", DETAIL + f"本期活动编号{i}。")
        self.sync()
        self.assertEqual(self.lib.official_status()["state"], "partial")
        self.assertTrue(self.status()["stale"])
        self.assertFalse(self.status()["last_success"])
        self.assertEqual(len(self.feed.details), 8)
        self.clock.time.return_value += 7200
        self.sync()
        self.assertFalse(self.status(7200)["stale"])
        self.assertEqual(self.kb.stats()["documents"], 10)


class LocalCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.config.update_section("answer", {"auto_web": False})
        self.assertFalse(self.engine.llm_ready())

    def clocked(self, q, day=TODAY):
        with patch("app.core.rag.datetime", wraps=datetime) as clock, \
                patch("app.core.version_query._today", return_value=day.date()):
            clock.now.return_value = day
            return self.engine.answer(q, allow_web=False)

    def test_no_model_no_internet_works_and_static_fields_are_quiet(self):
        self.load()
        with patch.object(self.engine, "web_fill") as net, patch.object(self.engine, "llm") as model:
            result = self.engine.answer("薄荷生日")
            self.assertTrue(result.degraded)
            self.assertIn("6月1日", result.text)
            self.assertEqual(len(result.citations), 1)
            self.assertTrue(result.retrieval["direct_answer"])
            self.assertFalse(result.retrieval["notice_freshness"])
            self.assertFalse(result.warnings)
            dynamic = self.clocked("目前有哪些活动？")
            self.assertTrue(dynamic.retrieval["notice_freshness"]["stale"])
            self.assertIn("可能过期", dynamic.warnings[0])
            net.assert_not_called()
            model.assert_not_called()

    def test_scoped_comparison_no_false_missing_field_or_unrelated_fact(self):
        self.load()
        for q in ("薄荷和娜娜莉的初始攻击哪个高？", "薄荷和娜娜莉的初始攻击力谁更高？",
                  "薄荷和娜娜莉谁的初始攻击力更高？"):
            result = self.engine.answer(q)
            self.assertIn("娜娜莉高 5 点", result.text)
            self.assertEqual([c["index"] for c in result.citations], [1, 2])
            self.assertFalse(result.warnings)
        unknown = self.engine.answer("不存在的角色生日")
        self.assertFalse(unknown.citations)
        self.assertIn("无法确认", unknown.text)

    def test_spoken_static_questions_keep_the_entity(self):
        self.load()
        for q in ("薄荷几月几号生日", "我想知道薄荷的生日", "帮我查一下薄荷生日", "薄荷什么时候过生日？"):
            answer = self.engine.answer(q)
            self.assertTrue(answer.retrieval["direct_answer"], q)
            self.assertIn("6月1日", answer.text)
            self.assertFalse(answer.warnings)
        self.assertIn("异象管理局", self.engine.answer("薄荷属于哪个组织？").text)

    def test_citation_preference_and_incomparable_sources(self):
        for name, host in (("样甲", "one.test"), ("样乙", "two.test")):
            self.kb.add_fact(title=name + "·初始生命", answer=name + " 的初始生命为：120",
                             source_url="https://" + host + "/page", source_type="wiki")
        self.config.update_section("answer", {"cite_sources": False})
        result = self.engine.answer("样甲和样乙的初始生命是多少？")
        self.assertIn("仅列原值", result.text)
        self.assertNotIn("[1]", result.text)
        self.assertNotIn("https", result.text)
        self.assertFalse(result.citations)
        self.assertFalse(self.clocked("现在可以抽谁？").citations)

    def test_conflict_does_not_produce_a_single_answer(self):
        for i, state in enumerate(("active", "conflict")):
            self.kb.add_fact(title="样甲·生日", answer=f"样甲 的生日为：8月{i+1}日",
                             source_url=f"https://one.test/{i}", status=state)
        answer = self.engine.answer("样甲生日")
        self.assertFalse(answer.retrieval["direct_answer"])
        self.assertIn("8月1日", answer.text)
        self.assertIn("8月2日", answer.text)

    def test_only_current_windows_and_known_reruns_are_listed(self):
        self.load()
        for q in ("现在可以抽谁？", "现在能抽哪些角色", "本期卡池有哪些角色？", "这期UP有谁", "现在抽谁"):
            result = self.clocked(q)
            self.assertIn("妮夏", result.text)
            self.assertIn("2027-01-07 05:59", result.text)
            self.assertNotIn("2026-07", result.text)
            self.assertTrue(result.citations)
        for q in ("最近有哪些活动？", "目前有什么活动", "哪些活动正在进行？", "现在哪些活动还能参加？"):
            answer = self.clocked(q)
            self.assertIn("活力焕能", answer.text)
            self.assertTrue(answer.retrieval["notice_list"])
        self.assertIn("2027-01-07", self.clocked("伊洛伊复刻什么时候结束？").text)
        self.assertIn("2027-01-07", self.clocked("伊洛伊什么时候复刻？").text)
        self.assertFalse(self.clocked("薄荷复刻什么时候结束？").citations)

    def test_expired_schedule_never_resurfaces_as_current(self):
        self.load()
        for q in ("现在可以抽谁？", "本期卡池有哪些角色？", "最近有哪些活动？", "哪些活动正在进行？", "这期up有谁"):
            result = self.clocked(q, TODAY + timedelta(days=90))
            self.assertFalse(result.citations, q)
            self.assertIn("无法确认", result.text)
            self.assertNotIn("妮夏", result.text)

    def test_stream_matches_non_stream_even_on_empty_library(self):
        for seeded in (False, True):
            if seeded:
                self.load()
            for q in ("当前是什么版本？", "最近有哪些活动？", "薄荷的生日是哪天？"):
                answer = self.engine.answer(q)
                events = list(self.engine.stream_answer(q))
                sources = next(e for e in events if e["type"] == "sources")
                self.assertEqual(sources["notice_freshness"], answer.retrieval["notice_freshness"])
                self.assertEqual(events[-1]["warnings"], answer.warnings)
                self.assertEqual(events[-1]["retrieval"]["direct_answer"], answer.retrieval["direct_answer"])
                self.assertEqual(answer.text, "".join(e["text"] for e in events if e["type"] == "token"))
                self.assertEqual(events[-1]["citations"], answer.citations)

    def test_single_web_search_cannot_mark_library_current(self):
        self.load()
        with patch.object(self.engine, "web_fill", return_value={"pages": 1, "errors": []}) as net:
            self.engine.answer("现在能抽谁？", allow_web=False)
            net.assert_not_called()
            answer = self.engine.answer("现在能抽谁？", allow_web=True)
            net.assert_called_once()
        self.assertTrue(answer.retrieval["web_attempted"])
        self.assertTrue(answer.retrieval["notice_freshness"]["stale"])
        self.assertFalse(freshness.status(self.kb)["last_success"])

    def test_chat_and_stream_can_bypass_configured_model_without_mutating_other_requests(self):
        self.load()
        self.config.update_section("answer", {"auto_web": True})
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with (closing(TestClient(create_app(ctx), base_url="http://localhost")) as client,
              patch("app.core.rag.configured", return_value=True),
              patch("app.core.rag.build_llm") as llm, patch("app.core.rag.RagEngine.web_fill") as network,
              patch("app.server.api._remember_gap") as enqueue):
            client.headers[TOKEN_HEADER] = ctx.token
            state = client.get("/api/state").json()
            self.assertTrue(state["llm_ready"])
            self.assertTrue(state["notice_freshness"]["stale"])
            body = dict(question="薄荷生日", allow_model=False, allow_web=False)
            result = client.post("/api/chat", json=body).json()
            self.assertTrue(result["retrieval"]["direct_answer"])
            text = client.post("/api/chat/stream", json=body).text
            self.assertIn("6月1日", text)
            self.assertEqual(client.post("/api/chat", json={**body, "allow_model": "false"}).status_code, 422)
            llm.assert_not_called()
            network.assert_not_called()
            enqueue.assert_not_called()
            self.assertTrue(ctx.rag.llm_ready())
            ctx.config.update_section("answer", {"auto_web": False})
            llm.return_value.chat.return_value.text = "正常模型回答 [1]"
            llm.return_value.chat.return_value.model = "test-model"
            regular = client.post("/api/chat", json={"question": "薄荷生日"}).json()
            self.assertEqual(regular["model"], "test-model")
            llm.assert_called_once()

    def test_max_stat_query_does_not_overwrite_local_field(self):
        self.load()
        retrieval = self.engine.retrieve("薄荷的满级攻击力是多少？")
        self.assertIsNone(retrieval["local_field"])
        self.assertIn("满级攻击", retrieval["field_gap"])
