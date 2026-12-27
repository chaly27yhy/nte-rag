"""用独立临时库覆盖版本缺证、公告日期和更新恢复。所有网络与模型请求均用替身。"""

import json
import os
import sys
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import Config
from app.core import autoupdate, ingest, starter, versioning
from app.core.fetch import FetchResult, extract_content
from app.core.llm import LLMError
from app.core.rag import RagEngine
from app.core.search import SearchResult
from app.core.store import KnowledgeBase, topic_retry_key
from app.core.version_query import VersionQuery, dated_event_previews
from tools.release_seed import write_release_seed

SEED = Path(__file__).resolve().parents[1] / "seed/seed_kb.json"
PREVIEW = "https://yh.wanmei.com/m/news/gamebroad/20261209/265464.html"
TITLE = "异环 1.7 版本更新公告"
URL = "https://yh.wanmei.com/news/gamebroad/20270108/example.html"
BODY = "异环资料收录测试。玩家完成主线任务后可以参与活动，兑换奖励须在公告规定时间内领取。"


class Sandbox(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.config = Config(path=self.folder / "config.json")
        self.kb = KnowledgeBase(db_file=self.folder / "test.db")
        self.addCleanup(self.kb.close)
        self.search = Mock(last_errors=[])
        self.search.search.return_value = [SearchResult(TITLE, URL)]
        self.fetch = Mock()
        self.page = FetchResult(url=URL, final_url=URL, title=TITLE, ok=True, text=BODY * 5)
        self.fetch.fetch.return_value = self.page
        self.engine = RagEngine(self.config, self.kb, self.search, self.fetch)


class EvidenceValueCases(Sandbox):
    def test_same_host_never_grants_independent_bonus(self):
        fid = self.kb.add_fact(title="样本·攻击", answer="100", source_type="official",
                               source_url="https://yh.wanmei.com/news/1.html", confidence=0.77)
        fact = self.kb.get_fact(fid)
        for url in ("https://yh.wanmei.com/m/news/1.html", "https://www.yh.wanmei.com./news/2",
                    "https://yh.wanmei.com:443/news/2", "/news/3", "https://[abc"):
            self.assertFalse(ingest._credit_multi_source(self.kb, fact, url))
        self.assertEqual(self.kb.get_fact(fid)["confidence"], 0.77)
        self.assertTrue(ingest._credit_multi_source(self.kb, fact, "https://other.example/a"))
        self.assertFalse(ingest._credit_multi_source(self.kb, fact, "https://third.example/b"))
        self.assertEqual(self.kb.get_fact(fid)["confidence"], 0.85)

    def test_compared_units_and_calendar_order(self):
        from app.core import consistency, dedupe

        for left, right, match in [
            ("11月12日", "12月11日", False), ("06月01日", "01月06日", False),
            ("30%", "30点", False), ("10秒", "10%", False), ("-10", "10", False),
            ("6月11日", "06月11日", True), ("薄荷的生日为：06月01日", "06月01号", True),
            ("30％", "30.0%", True), ("8,424 点", "8424", True)
        ]:
            with self.subTest(left=left, right=right):
                rows = [{"id": i, "title": "样本·数值", "answer": text,
                         "source_url": f"https://source{i}.example/"} for i, text in enumerate((left, right))]
                self.assertEqual(consistency.vote(rows)[0]["verdict"], "multi" if match else "conflict")
                self.assertEqual(dedupe.compare(left, right)["action"], "duplicate" if match else "conflict")
        self.assertFalse(consistency.is_value_like("3 次"))
        self.assertFalse(consistency.is_value_like("6月1日"))
        self.assertEqual(dedupe.compare("6月1日", "1月6日")["action"], "conflict")
        self.assertEqual(dedupe.compare("6月1日", "06月01日")["action"], "duplicate")
        self.assertFalse(consistency.typed_value("2025年2月29日"))
        self.assertFalse(consistency.typed_value("1月2日至3月4日"))


class VersionBoundaries(Sandbox):
    def test_next_release_does_not_skip_an_unrecorded_version(self):
        for version, day in (("1.4", "2026-09-24"), ("1.6", "2026-12-17")):
            self.kb.upsert_document(
                f"https://example.org/20260901/{version}.html", f"国服{version}版本更新公告",
                version, source_type="official", chunks=[f"国服{version}版本「示例」将于{day}上线。"])
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            anchored = self.engine.answer("国服1.4之后的下一版叫什么？", allow_web=False)
            self.assertFalse(anchored.citations)
            self.assertIn("无法确认", anchored.text)
            self.assertIn("1.6", self.engine.answer("国服下一版叫什么？", allow_web=False).text)

    def test_latest_and_starter_use_only_the_requested_region(self):
        self.kb.upsert_document(URL, "国服1.5版本更新公告", "cn", source_type="official",
                                chunks=["国服1.5版本「本地示例」更新。"])
        self.kb.upsert_document(URL + "b", "国际服2.0版本更新公告", "intl", source_type="official",
                                chunks=["2.0版本「海外示例」更新。"])
        self.kb.add_fact(title="国际服3.0版本前瞻", answer="国际服3.0版本将推出新活动。",
                         version="3.0", source_type="official")
        self.assertEqual(self.kb.latest_official_version(), "1.5")
        self.assertEqual(self.kb.latest_official_version("国际服"), "3.0")
        self.assertIn("本地示例", self.engine.answer("国服当前版本叫什么？", allow_web=False).text)
        self.assertFalse(self.engine.answer("国际服当前版本叫什么？", allow_web=False).citations)
        self.assertEqual(starter.latest_version(self.kb.list_documents(source_type="official")), "1.5")
        self.assertFalse(starter.latest_version(["国际服 2.0 版本更新公告"]))

    def test_long_first_answer_cannot_hide_another_version(self):
        q = "对比1.5和1.6的版本名称"
        facts = [dict(title=f"{v}版本「测试」", answer=f"{v}版本名为「测试」。" + "字" * n,
                      version=v, source_type="official", entity_hit=False, relevance=rank)
                 for v, n, rank in (("1.5", 13000, 1.0), ("1.6", 20, 0.9))]
        chosen, chunks, missing = VersionQuery.parse(q).select(facts, [], 8)
        self.assertFalse(missing)
        result = self.engine.build_evidence(dict(facts=chosen, chunks=chunks, question=q))
        self.assertEqual([r["version"] for r in result], ["1.5", "1.6"])
        self.assertLessEqual(sum(len(r["text"]) for r in result), 12000)

    def test_official_confirmation_and_preview_have_different_status_headings(self):
        q = "当前版本实际开服了吗？"
        self.kb.upsert_document(URL, "国服1.6版本开服公告", "open", source_type="official",
                                chunks=["国服服务器已经正式开服。"])
        with patch.object(self.engine, "llm_ready", return_value=True):
            result = self.engine.answer(q, allow_web=False)
            stream = "".join(e["text"] for e in self.engine.stream_answer(q, allow_web=False)
                             if e["type"] == "token")
        self.assertIn("已经正式开服", result.text)
        self.assertNotIn("无法确认", result.text)
        self.assertEqual(stream, result.text)
        self.kb.upsert_document(URL + "b", "国服1.7版本前瞻", "plan", source_type="official",
                                chunks=["国服1.7版本计划于2027年1月10日上线。"])
        self.assertFalse(self.engine.answer(q, allow_web=False).citations)

    def test_versioned_named_event_needs_a_matching_excerpt_for_each_day(self):
        q = "国服1.6版本「示例活动」在2026年12月18日和12月19日分别几点开放？"
        first = dict(title="国服1.6版本更新公告", source_type="official", relevance=0.8,
                     text="12月18日05:30开放「示例活动」。", published_at="2026-12-15")
        second = dict(first, text="12月19日06:00开放「示例活动」。")
        scope = VersionQuery.parse(q)
        _, chosen, missing = scope.select([], [second, first], 1)
        self.assertFalse(missing)
        self.assertEqual(chosen, [dict(first, version_order=0), dict(second, version_order=1)])
        self.assertEqual(VersionQuery.parse(q.replace("2026年", "")).select([], [second, first], 1)[1], chosen)
        repeated = dict(first, text="12月18日10:00开放「示例活动」，12月18日还有其他活动。")
        self.assertEqual(scope.select([], [repeated, second], 1)[1],
                         [dict(repeated, version_order=0), dict(second, version_order=1)])
        for clock in ("上午10:00", "北京时间上午10点", "每天凌晨5点", "下午2:30", "晚上8点"):
            rows = [dict(first, text=f"「示例活动」开放时间为2026年12月{day}日，{clock}。") for day in (18, 19)]
            self.assertFalse(scope.select([], rows, 1)[2], clock)
            for timing in (f"其他活动{clock}开放", f"{clock}开放其他活动", f"{clock}开放「另一个活动」"):
                rows[1]["text"] = f"「示例活动」开放日期为12月19日，{timing}。"
                self.assertEqual(scope.select([], rows, 1), ([], [], ["1.6"]), timing)
        for timing in ("上午06:00开放", "10:00至12:00", "10:00开放「示例活动」", "每天上午10点到下午4点",
                       "上午10:00准时开放", "北京时间上午10点整正式开启", "下午3点将准点开放"):
            row = dict(first, text=f"「示例活动」开放时间为2026年12月18日，{timing}。")
            self.assertFalse(scope.select([], [row, second], 1)[2], timing)
        other = dict(first, text="「示例活动」开放时间为2026年12月18日，上午10:00准时开放其他活动。")
        self.assertEqual(scope.select([], [other, second], 1)[2], ["1.6"])
        shared = dict(first, text="「示例活动」将于2026年12月18日和12月19日每日10:00开放。")
        self.assertEqual(scope.select([], [shared], 1), ([], [dict(shared, version_order=0)], []))
        self.assertFalse(scope.select([], [dict(shared, published_at="")], 1)[2])
        for listed in ("「示例活动」将于12月18日、12月19日每日10:00开放。",
                       "「示例活动」将于12月18日，12月19日每日10:00开放。",
                       "「示例活动」将于2026-12-18 和 2026-12-19 10:00开放。"):
            self.assertFalse(scope.select([], [dict(first, text=listed)], 1)[2], listed)
        for body in ("「示例活动」12月18日10:00开放，12月19日是其他活动。",
                     "「示例活动」将于2026年12月18日和12月19日开放，其他活动每日10:00开放。",
                     "其他活动每日10:00开放，「示例活动」在12月18日和12月19日开放。",
                     "「示例活动」12月18日和12月19日开放，其他活动另行通知。"):
            self.assertEqual(scope.select([], [dict(first, text=body)], 1), ([], [], ["1.6"]))
        for bad in (dict(second, title="国服1.7版本公告"), dict(second, title="国际服1.6版本公告"),
                    dict(second, published_at="2025-12-15"), dict(second, source_type="community"),
                    dict(second, text="12月19日06:00开放其他活动。另有「示例活动」。"),
                    dict(second, text="其他活动" * 110 + second["text"])):
            self.assertEqual(scope.select([], [first, bad], 8), ([], [], ["1.6"]))

    def test_maintenance_cannot_borrow_an_event_window(self):
        scope = VersionQuery.parse("国服1.6版本维护多久？")
        for body in ("版本维护期间无法登录，活动开放时间为10:00至12:00。",
                     "版本维护后活动开放时间为10:00至12:00。"):
            self.assertFalse(scope.match(dict(title="1.6版本更新公告", text=body))[0], body)
        for body in ("更新维护时间：06:00至11:00", "版本更新维护预计5小时。", "06:00至11:00进行版本更新维护。",
                     "维护时间：2026年12月17日（周四）06:00至11:00。", "维护时段：12月17日(星期四)06:00至11:00"):
            self.assertEqual(scope.match(dict(title="1.6版本更新公告", text=body))[0], "1.6")

    def test_kb_plain_decimal_is_a_keyword_but_chat_preserves_version_scope(self):
        from fastapi.testclient import TestClient
        from app.server.api import TOKEN_HEADER, create_app

        self.kb.add_fact(title="测试属性", answer="12.5")
        ctx = SimpleNamespace(config=self.config, kb=self.kb, rag=self.engine, token="test")
        with closing(TestClient(create_app(ctx), base_url="http://localhost",
                                headers={TOKEN_HEADER: ctx.token})) as client:
            for keyword in ("12.5", " 12．5 "):
                self.assertTrue(client.get("/api/kb/search", params={"q": keyword}).json()["facts"])
            for query, version in (("12.5版本", "12.5"), ("1.10.2", "1.10.2")):
                result = client.get("/api/kb/search", params={"q": query}).json()
                self.assertEqual(result["missing_versions"], [version])
                self.assertFalse(result["facts"])
        self.assertEqual(VersionQuery.parse("那 1.10 呢？").targets, ("1.10",))

    def test_multiple_dates_need_the_named_event_in_each_visible_excerpt(self):
        q = "2026年7月23日和8月13日，「示例活动」分别几点开放？"
        first = dict(source_type="official", text="7月23日05:30开放「示例活动」。", published_at="2026-07-22")
        second = dict(source_type="official", text="8月13日6点开放「示例活动」。", published_at="2026-08-12")
        self.assertEqual(dated_event_previews(q, [second, first]), [first, second])
        for invalid in (dict(second, published_at="2025-08-12"), dict(second, title="日服公告"),
                        dict(second, text="8月13日开放。另有「示例活动」。"),
                        dict(second, text="其他活动" * 110 + second["text"])):
            self.assertFalse(dated_event_previews(q, [first, invalid]))

    def test_snapshot_needs_official_schedules_on_both_sides_of_the_date(self):
        question = "截至2027年1月8日，国服是哪一版？2.10计划何时上线？"
        previous = dict(url="https://example.org/previous", title="国服2.9版本「甲」更新公告",
                        text_hash="prev", source_type="official", published_at="2026-12-30",
                        chunks=["国服2.9版本「甲」将于2026年12月31日版本更新后开启。"])
        planned = dict(url="https://example.org/plan", title="国服2.10版本前瞻",
                       text_hash="next", source_type="official", published_at="2027-01-07",
                       chunks=["国服2.10版本「乙」将于2027年1月10日版本更新后开启。"])
        self.kb.upsert_document(**planned)
        self.assertFalse(self.engine.answer(question, allow_web=False).citations)
        self.kb.upsert_document(**previous)
        answer = self.engine.answer(question, allow_web=False)
        self.assertEqual([ref["url"] for ref in answer.citations], [previous["url"], planned["url"]])
        for other in ("截至2027年1月6日，国服是哪一版？2.10计划何时上线？",
                      "截至2027年1月10日，国服是哪一版？2.10计划何时上线？",
                      "截至2026年12月31日，国服是哪一版？2.10计划何时上线？",
                      question.replace("国服", "日服"), question.replace("2.10", "2.11"),
                      "国服2.10版本计划于2027年1月8日上线吗？"):
            with self.subTest(other=other):
                self.assertFalse(self.engine.answer(other, allow_web=False).citations)

    def test_snapshot_does_not_fill_a_missing_release_with_a_more_distant_one(self):
        self.kb.upsert_document("https://example.org/old", "国服2.8版本更新公告", "old",
                                source_type="official", published_at="2026-11-18",
                                chunks=["国服2.8版本于2026年11月20日版本更新后开启。"])
        self.kb.upsert_document(URL, "国服2.10版本前瞻", "future", source_type="official",
                                chunks=["国服2.10版本将于2027年1月10日版本更新后开启。"])
        query = "按2027-01-08的资料，国服当时是哪个版本？2.10哪天上线？"
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            response = self.engine.answer(query, allow_web=False)
            self.assertIn("无法确认", response.text)
            self.assertFalse(response.citations or response.candidate_sources)
            llm.assert_not_called()

    def test_future_versions_do_not_reuse_nearby_numbers(self):
        # 固定一份有 1.5、缺后续版本的测试库。正式库继续收录新公告也不影响这组反例。
        title = "国服 1.5 版本「旧版示例」更新公告"
        body = "国服 1.5 版本「旧版示例」于11月5日更新后上线。维护补偿、首期棋盘、新角色和活动安排以公告为准。"
        self.kb.upsert_document(URL, title, "previous", source_type="official", chunks=[body])
        self.kb.add_fact(title=title, answer=body, source_type="official", version="1.5", source_url=URL)
        history = [{"role": "user", "content": "国服1.5版本什么时候上线？"},
                   {"role": "assistant", "content": "1.5 版本在 11 月 5 日上线。"}]
        versions = ("1.6", "1.7", "1.10", "1.50", "1.5.1", "2.0", "2.12.1", "10.6")
        templates = (
            "那{}呢？", "国服{}前瞻？", "国服版本号：{}几点更新？", "V{}名称", "Ver.{}版本维护时间",
            "{}有几次维护？", "你知道{}吗？", "1.5和{}版本的区别", "国服{}正式开服了吗？", "{}的卡池",
            "{}版本叙事", "{}版本「最后一朵玫瑰」的1阶效果", "{}首期棋盘", "有{}的消息吗", "{}更新公告",
            "{}活动日期", "{}的角色", "国际服{}前瞻", "异环{}补偿", "{}版本停服维护补偿是多少",
        )
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            for fts in (True, False):
                self.kb.fts_enabled = fts
                self.assertTrue(self.engine.retrieve(history[0]["content"])["facts"])
                for version in versions:
                    for template in templates:
                        question = template.format(version)
                        with self.subTest(fts=fts, question=question):
                            result = self.engine.answer(question, history, allow_web=False, top_k=1)
                            self.assertEqual(result.retrieval.get("missing_versions"), [version])
                            self.assertIn("无法确认", result.text)
                            self.assertFalse(result.citations or result.candidate_sources)
            llm.assert_not_called()
        self.search.search.assert_not_called()


class NoticeSelectionCases(Sandbox):
    def test_initial_stats_do_not_prove_maximum(self):
        q = "薄荷的满级攻击力是多少？"
        self.kb.add_fact(title="薄荷·初始攻击", answer="薄荷的初始攻击为75。", source_url=URL)
        self.kb.add_fact(title="别名·满级攻击", answer="别名的满级攻击为777。", source_url=URL + "b")
        answer = self.engine.answer(q, allow_web=False)
        self.assertFalse(answer.citations)
        self.assertIn("无法确认薄荷的满级攻击", answer.text)
        self.assertIn("75", self.engine.answer("薄荷的初始攻击是多少？", allow_web=False).text)
        self.kb.add_fact(title="薄荷·满级攻击", answer="测试样本薄荷满级攻击为555。", source_url=URL + "c")
        result = self.engine.answer(q, allow_web=False)
        self.assertIn("555", result.text)
        self.assertNotIn("777", result.text)

    def test_time_sensitive_warnings_and_offline_scope(self):
        for q, term, text in [
            ("现在可以使用哪些兑换码？", "未实时验证", "开服兑换码示例"),
            ("目前有多少名角色？", "无法据此确认当前角色总数", "开服角色名单")
        ]:
            self.kb.add_fact(title=text, answer=text, source_url=URL)
            result = self.engine.answer(q, allow_web=False)
            self.assertIn(term, result.text)
            self.assertTrue(any(term in w for w in result.warnings))
            streamed = "".join(e["text"] for e in self.engine.stream_answer(q, allow_web=False)
                               if e["type"] == "token")
            self.assertEqual(result.text, streamed)
        self.assertNotIn("未实时验证", self.engine.answer("开服时有哪些兑换码？", allow_web=False).text)
        self.assertIn("未联网补查", self.engine.answer("样例乙的卡池什么时候结束？", allow_web=False).text)

    def test_actual_clock_requires_explicit_official_confirmation(self):
        q = "国服 2.3 版本实际几点开服？"

        def add(key, title, body, kind="official"):
            self.kb.upsert_document(URL + key, title, key, source_type=kind, chunks=[body])

        add("plan", "国服2.3版本更新公告", "2.3版本计划于2027年1月3日更新，原定维护时间为06:00至11:00。")
        add("other", "国际服2.3版本公告", "国际服服务器已于10:00正式开服。")
        add("early", "国服2.3版本前瞻", "服务器已于09:00正式开服。")
        add("rumor", "国服2.3版本公告", "服务器已于10:00正式开服。", "community")
        add("wrong", "国服2.2版本公告", "服务器已于12:00正式开服。")
        add("negated", "国服2.3版本公告", "无法确认实际开服时间为12:00，活动将于12:30上线。")
        self.assertFalse(self.engine.answer(q, allow_web=False).citations)
        add("delay", "国服2.3版本维护公告", "2.3版本将延迟开服，原定维护窗口为06:00至11:00。")
        result = self.engine.answer(q, allow_web=False)
        self.assertIn("未确认实际开服时刻", result.text)
        self.assertEqual(len(result.citations), 1)
        self.assertFalse(self.engine.answer("国服2.3版本实际开服了吗？", allow_web=False).citations)
        add("open", "国服2.3版本公告", "服务器已于12:45正式开服。")
        for use_fts in (True, False):
            self.kb.fts_enabled = use_fts
            answer = self.engine.answer(q, allow_web=False)
            self.assertIn("12:45", answer.text)
            self.assertNotIn("原定维护窗口", answer.text)
            self.assertEqual(len(answer.citations), 1)

    def test_pool_shorthand_respects_subject_and_version_without_making_up_an_hour(self):
        self.kb.upsert_document(
            URL, "国服 2.3 版本更新公告", "source", source_type="official", chunks=[
                "国服 2.3 版本，示例甲时装折扣至2027年2月23日，另有棋盘掷骰奖励。",
                "国服 2.3 示例甲与示例乙的限定棋盘从1月3日版本更新后开放至2027年2月1日05:59。",
                "国服 2.3 示例丙的卡池在2027年3月12日结束。",
            ])
        self.kb.upsert_document(
            URL + "jp", "日服 2.3 版本更新公告", "intl", source_type="official",
            chunks=["日服 2.3 示例甲的卡池将于2027年2月26日结束。"])
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as client:
            for q in ("示例甲的卡池什么时候结束？", "示例甲卡池结束时间", "示例甲卡池几点开？",
                      "国服 2.3 版本「示例甲」的卡池何时截止？", "示例甲和示例乙的棋盘能持续到几号?",
                      "《异环》国服示例甲卡池啥时候结束", "请问示例甲限定棋盘开放时间是什么时候？"):
                with self.subTest(q=q):
                    answer = self.engine.answer(q, allow_web=False)
                    self.assertIn("版本更新后", answer.text)
                    self.assertIn("05:59", answer.text)
                    for forbidden in ("日服", "示例丙", "折扣", "00:00"):
                        self.assertNotIn(forbidden, answer.text)
                    self.assertEqual([x["url"] for x in answer.citations], [URL])
                    events = list(self.engine.stream_answer(q, allow_web=False))
                    self.assertEqual("".join(e["text"] for e in events if e["type"] == "token"), answer.text)
                    self.assertEqual(events[-1]["citations"], answer.citations)
            self.assertFalse(self.engine.answer("国服2.4示例甲卡池何时截止？", allow_web=False).citations)
            self.config.set("answer", "cite_sources", False)
            answer = self.engine.answer("示例甲卡池到哪天？", allow_web=False)
            self.assertFalse(answer.citations)
            self.assertNotIn(URL, answer.text)
            self.assertIn("05:59", answer.text)
            client.assert_not_called()

    def test_actual_open_time_uses_only_the_notice_even_with_a_model(self):
        self.kb.upsert_document(URL, "国服2.3版本维护公告", "notice", source_type="official",
                                chunks=["2.3版本将延迟开服，原定维护窗口为06:00至11:00。"])
        q = "2.3版本实际几点开服？"
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as client:
            answer = self.engine.answer(q, allow_web=False)
            self.assertIn("未确认实际开服时刻", answer.text)
            self.assertEqual(answer.citations[0]["url"], URL)
            events = list(self.engine.stream_answer(q, allow_web=False))
            self.assertEqual("".join(e["text"] for e in events if e["type"] == "token"), answer.text)
            self.kb.upsert_document(URL + "open", "国服2.3版本公告", "final", source_type="official",
                                    chunks=["服务器已于12:45正式开服。"])
            confirmed = self.engine.answer(q, allow_web=False)
            self.assertIn("12:45", confirmed.text)
            self.assertNotIn("11:00", confirmed.text)
            client.assert_not_called()

    def test_named_deadline_and_release_paragraph(self):
        self.kb.add_fact(title="旧角色的卡池时间", answer="旧角色卡池至2026年1月3日结束。",
                         source_type="official", source_url=URL + "old")
        self.kb.upsert_document(URL, "国服2.3版本「测试题名」更新公告", "new", source_type="official",
                                chunks=["国服2.3的活动从2027年1月3日版本更新后持续至2月12日。",
                                        "国服2.3版本「测试题名」计划于2027年1月3日版本更新后开启。",
                                        "国服2.3首期角色卡池，示例甲的棋盘开放至2027年2月1日05:59。"])
        self.kb.upsert_document(URL + "intl", "国际服2.3版本卡池", "intl", source_type="official",
                                chunks=["国际服示例甲的卡池将于2027年3月4日结束。"])
        for use_fts in (True, False):
            self.kb.fts_enabled = use_fts
            result = self.engine.answer("示例甲的卡池什么时候结束？", allow_web=False)
            self.assertIn("05:59", result.text)
            self.assertNotIn("旧角色", result.text)
            self.assertNotIn("国际服", result.text)
            self.assertFalse(self.engine.answer("示例乙的卡池什么时候结束？", allow_web=False).citations)
            rows = self.engine.build_evidence(self.engine.retrieve("国服2.3版本什么时候更新？"))
            self.assertIn("测试题名", rows[0]["text"])


class VersionCases(Sandbox):
    def setUp(self):
        super().setUp()
        # 此组专门验证 11 月维护快照升级至 12 月 9 日前瞻时的行为。
        self.release = write_release_seed(SEED, self.folder / "release.json", base_only=True)
        old = json.loads(self.release.read_text(encoding="utf-8"))
        old["documents"] = [doc for doc in old["documents"] if doc["url"] != PREVIEW]
        previous = self.folder / "old.json"
        previous.write_text(json.dumps(old), encoding="utf-8")
        self.assertFalse(ingest.load_seed(self.kb, self.config, previous)["failed"])

    def test_dated_maintenance_events_are_both_visible_before_unrelated_facts(self):
        q = "2026 年 7 月 23 日和 8 月 13 日两次维护中，「粉爪大劫案」分别从几点关闭？公告说什么时候重新开？"
        answer = self.engine.answer(q, allow_web=False)
        self.assertEqual([ref["url"].split("/")[-1] for ref in answer.citations[:2]], ["263234.html", "263538.html"])
        for expected in ("7月23日05:30", "8月13日5:30", "重新开放"):
            self.assertIn(expected, answer.text)

    def test_reviewed_snapshot_uses_only_announcements_available_on_that_day(self):
        cases = json.loads((SEED.parents[1] / "eval/real_snapshot_cases.json").read_text(encoding="utf-8"))
        item = next(row for row in cases["items"] if row["id"] == "nte-version-cutoff")
        question = item["question"]
        for fts in (True, False):
            with self.subTest(fts=fts):
                self.kb.fts_enabled = fts
                response = self.engine.answer(question, allow_web=False, top_k=1)
                self.assertEqual([ref["url"] for ref in response.citations], item["required_evidence_sources"])
                self.assertIn("8月13日", response.text)
                self.assertIn("9月24日", response.text)
                events = list(self.engine.stream_answer(question, allow_web=False, top_k=1))
                self.assertEqual(response.text, "".join(e["text"] for e in events if e["type"] == "token"))
                self.assertEqual(events[-1]["citations"], response.citations)
                # 同一天作为上线日而非快照日时，原有的精确日期约束仍生效。
                self.assertFalse(self.engine.answer("国服1.4版本于2026年9月22日上线吗？", allow_web=False).citations)
        self.search.search.assert_not_called()

    def test_stale_seed_never_gives_a_different_version_to_model(self):
        self.config.set("answer", "web_trigger_score", 0, autosave=False)
        history = [{"role": "user", "content": "国服1.5版本什么时候上线？"},
                   {"role": "assistant", "content": "11 月 5 日"}]
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            for question, target in (
                ("国服1.6版本什么时候更新？", "1.6"), ("那1.6呢？", "1.6"), ("Ｖ１．６版本名是什么？", "1.6"),
                ("异环1.6前瞻有什么内容？", "1.6"), ("异环1.7什么时候出", "1.7"),
                ("1.10版叫什么？", "1.10"), ("版本 2.0 的九原攻击力？", "2.0"),
                ("1.5和1.6版本分别叫什么？", "1.6"), ("国服 1.50 版本上线日期？", "1.50"),
                ("1.5和1.6版本的区别", "1.6"), ("对比国服1.5和1.7", "1.7"),
                ("听说1.7快出了", "1.7"), ("你知道1.7吗？", "1.7"), ("国服v.1.7更新", "1.7"),
                ("有没有1.7消息？", "1.7"), ("1.7日服什么时候更新", "1.7"), ("想了解1.7公告", "1.7"),
            ):
                with self.subTest(question=question):
                    answer = self.engine.answer(question, history, allow_web=False)
                    events = list(self.engine.stream_answer(question, history, allow_web=False))
                    streamed = "".join(e["text"] for e in events if e["type"] == "token")
                    self.assertEqual(answer.text, streamed)
                    self.assertIn(target, answer.text)
                    self.assertIn("无法确认", answer.text)
                    self.assertFalse(answer.citations or answer.candidate_sources)
                    self.assertEqual(events[-1]["citations"], [])
                    self.assertEqual(events[-1]["candidate_sources"], [])
                    self.assertEqual(events[-1]["retrieval"]["missing_versions"], [target])
                    self.assertFalse(answer.retrieval["web_attempted"])
            llm.assert_not_called()
        self.search.search.assert_not_called()

    def test_online_failure_and_wrong_page_do_not_reopen_old_evidence(self):
        self.config.set("answer", "web_trigger_score", 0, autosave=False)
        q = "1.8版本什么时候上线？"
        self.page.text = "异环1.7版本将于1月9日上线。" + BODY * 5
        self.search.search.side_effect = [TimeoutError("timeout"), [], [SearchResult(TITLE, URL)]]
        for _ in range(3):
            r = self.engine.answer(q, allow_web=True)
            self.assertTrue(r.retrieval["web_attempted"])
            self.assertFalse(r.citations or r.web_used)
            self.assertEqual(r.retrieval["missing_versions"], ["1.8"])
            self.assertIn("联网补查", r.text)
        self.assertEqual(self.search.search.call_count, 3)

    def test_real_matching_page_closes_gap_without_changing_seed(self):
        self.page.text = "异环 1.7 版本「测试标题」将于 2027 年 1 月 9 日版本更新后开启。" + BODY * 5
        q = "异环 1.7 版本什么时候上线？"
        answer = self.engine.answer(q, allow_web=True)
        self.assertTrue(answer.web_used)
        self.assertEqual(answer.citations[0]["url"], URL)
        self.assertIn("1 月 9 日", answer.text)
        self.assertEqual(answer.retrieval["missing_versions"], [])
        self.assertIn("测试标题", self.engine.answer(q, allow_web=False).text)
        self.search.search.assert_called_once()

    def test_web_result_title_cannot_certify_wrong_or_unidentified_content(self):
        q = "国服1.7版本什么时候上线？"
        cases = (
            (TITLE, "1.5于11月5日上线。"),
            (TITLE, "旧版 1.5 已于 11 月 5 日上线。"),
            (TITLE, "1.7版本开服时间未定。新时装将于11月5日上线。"),
            (TITLE, "1.7版本将于11月5日上线，国服时间尚未确认。"),
            ("国际服1.7版本更新公告", "国际服1.7版本将于11月5日上线，国服日期待定。"),
            ("", "异环版本将于11月5日上线。"),
            ("", "1.5将于11月5日上线。"),
        )
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            for i, (title, text) in enumerate(cases):
                self.page.title = title
                self.page.text = text + BODY * 5
                self.page.final_url = URL + "?test=" + str(i)
                result = self.engine.answer(q, allow_web=True)
                self.assertEqual(result.retrieval["web_pages"], 1)
                self.assertEqual(result.retrieval["missing_versions"], ["1.7"], text)
                self.assertFalse(result.citations or result.web_used, text)
                self.assertFalse(self.engine.answer(q, allow_web=False).citations)
            llm.assert_not_called()
        self.page.text = "国服1.7版本将于2027年1月9日上线。" + BODY * 5
        self.page.final_url = URL
        result = self.engine.answer(q, allow_web=True)
        self.assertEqual(len(result.citations), 1)
        self.assertIn("1月9日", result.text)

    def test_automatic_updates_do_not_use_a_version_borrowed_from_search(self):
        self.page.title = ""
        self.page.text = "异环将于2027年1月9日上线。" + BODY * 5
        result = ingest.update_topic(self.kb, self.config, "异环1.7版本", self.search, self.fetch)
        self.assertEqual(result["pages"], 1)
        self.assertNotIn("1.7", self.kb.latest_official_version())
        self.assertFalse(self.engine.answer("1.7什么时候上线？", allow_web=False).citations)

    def test_wrong_field_and_conflicting_title(self):
        self.kb.add_fact(title="1.6·邮件领取条件", answer="须在 2026-12-23 更新维护之前领取。", version="1.6")
        self.kb.add_fact(title="1.6版本上线时间", answer="1.5版本于11月5日上线。", version="1.6")
        self.kb.add_fact(title="1.60版本上线时间", answer="1.60版本于1月1日上线。", version="1.60")
        self.kb.add_fact(title="1.6版本更新公告", answer="2026-12-01 发布。版本名称尚未公布。", version="1.6")
        self.kb.add_fact(title="版本时间线", answer="1.5版本于11月5日上线。1.6版本尚未公布。", version="1.6")
        self.kb.add_fact(title="1.6版本更新公告", answer="活动领取截止2026年12月6日。", version="1.6")
        for q in ("1.6版本名称是什么？", "1.6版本什么时候上线？"):
            self.assertEqual(self.engine.retrieve(q)["missing_versions"], ["1.6"])

    def test_chained_question_uses_only_the_last_players_version(self):
        history = [{"role": "user", "content": "国服1.5版本什么时候上线？"},
                   {"role": "assistant", "content": "11 月 5 日，旧版本答案"},
                   {"role": "user", "content": "那Ｖ１．７呢？"},
                   {"role": "assistant", "content": "没有找到。旧记录只到1.5版本。"}]
        for q in ("那什么时候上线？", "那它叫什么名字？", "几号更新？", "开服日期呢？", "那什么时候开？",
                  "那卡池呢？", "那这个版本卡池都有哪些人？", "新角色呢", "那补偿呢", "国际服呢？"):
            result = self.engine.answer(q, history=history, allow_web=False)
            self.assertEqual(result.retrieval.get("missing_versions"), ["1.7"], q)
            self.assertFalse(result.citations)
        messages = self.engine.build_messages("1.5版本什么时候上线？", [], history)
        self.assertEqual([turn["role"] for turn in messages], ["system", "user"])
        self.assertNotIn("旧版本答案", str(messages))
        self.assertTrue(self.engine.answer("薄荷的生日是哪天？", history=history, allow_web=False).citations)

    def test_latest_has_no_fallback_to_a_previous_banner_or_wrong_date(self):
        ingest.load_seed(self.kb, self.config, self.release)
        self.assertTrue(self.engine.answer("1.5版卡池", allow_web=False).citations)
        for q in ("最新版本卡池", "1.6新角色有哪些？", "1.5版本11月30日不停服更新时间",
                  "1.5版本「并不存在」活动时间", "国际服1.6版本什么时候更新？"):
            result = self.engine.answer(q, allow_web=False)
            self.assertFalse(result.citations, q)
            self.assertIn("无法确认", result.text, q)
        evidence = self.engine.build_evidence(self.engine.retrieve("1.5版本11月13日不停服更新时间"))
        self.assertTrue(evidence)
        self.assertTrue(all("11月13日" in row["title"] for row in evidence))

    def test_short_and_long_followups_keep_original_scope_across_history_truncation(self):
        history = []
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            for q in ("国服1.7版本什么时候上线？", "那卡池呢？", "那新角色呢？", "那补偿呢？",
                      "那活动呢？", "那什么时候更新？", "具体几号？", "那上半卡池是谁？",
                      "那下半呢？", "会复刻谁？", "那角色呢？", "那更新内容呢？",
                      "会有哪些活动？", "什么时候可以玩？", "那它是什么时候更新的？"):
                events = list(self.engine.stream_answer(q, history[-6:], allow_web=False))
                final = events[-1]
                self.assertEqual(final["type"], "done", q)
                self.assertEqual(final.get("retrieval", {}).get("missing_versions"), ["1.7"], q)
                self.assertFalse(final["citations"] or final["candidate_sources"], q)
                user = {"role": "user", "content": q}
                if final["retrieval"].get("version_context"):
                    user["version_context"] = final["retrieval"]["version_context"]
                history.extend([user, {"role": "assistant", "content": "之前回答提到了1.5版本。"}])
            llm.assert_not_called()
        self.assertTrue(self.engine.answer("薄荷的生日是哪天？", history[-6:], allow_web=False).citations)
        history.append({"role": "user", "content": "介绍一下薄荷"})
        self.assertNotIn("1.7", self.engine._resolve_followup("那生日呢？", history[-6:])[0])

    def test_version_followup_switches_region_without_losing_topic(self):
        history = [{"role": "user", "content": "国际服1.6卡池有哪些人？"}]
        for q in ("那国服1.5呢？", "那国服V1.5版本呢？"):
            resolved = self.engine._resolve_followup(q, history)[0]
            self.assertIn("卡池", resolved)
            self.assertEqual(VersionQuery.parse(resolved).region, "国服")
            self.assertEqual(VersionQuery.parse(resolved).targets, ("1.5",))
        self.assertTrue(self.engine.answer("那国服1.5呢？", history, allow_web=False).citations)

    def test_short_time_and_lineup_followups_do_not_switch_to_a_different_subject(self):
        history = [{"role": "user", "content": "国服1.7版本什么时候上线？"}]
        for q in ("那卡池什么时候开？", "那活动时间呢？", "是什么时候开始的？", "那什么时候开始？",
                  "几号结束？", "上半的角色有哪些？", "卡池啥时候开？", "都有哪些角色？",
                  "那常驻池呢？", "那维护到几点？", "那一点七呢？"):
            result = self.engine.answer(q, history, allow_web=False)
            self.assertEqual(result.retrieval.get("missing_versions"), ["1.7"], q)
        history = [{"role": "user", "content": "1.5版本下半卡池是什么？"}]
        for q in ("几点？", "那几号？", "什么时候开始？", "几号结束？", "那它什么时候上线？",
                  "复刻什么角色？", "都有哪些角色？", "那卡池什么时候开？"):
            result = self.engine.answer(q, history, allow_web=False)
            self.assertEqual(result.retrieval.get("missing_versions"), ["1.5"], q)
        for q in ("那上半呢？", "那首期卡池呢？"):
            self.assertIn("电子人之梦", self.engine.answer(q, history, allow_web=False).text, q)
        self.assertIn("06:00", self.engine.answer("那版本维护时间呢？", history, allow_web=False).text)
        self.assertTrue(self.engine.answer("薄荷生日是哪天？", history, allow_web=False).citations)
        ingest.load_seed(self.kb, self.config, self.release)
        self.assertFalse(self.engine.answer("1.6有哪些活动？具体时间是？", allow_web=False).citations)

    def test_banner_phase_preview_fields_and_precise_questions(self):
        ingest.load_seed(self.kb, self.config, self.release)
        for fts in (True, False):
            self.kb.fts_enabled = fts
            for q in ("1.5下半卡池是谁？", "1.5第二期棋盘", "1.6前瞻说了补偿吗？", "1.6版本前瞻说了卡池吗？",
                      "1.6角色技能介绍", "1.6预约开始时间", "1.6几点开服？", "1.6几点更新？",
                      "1.6版本维护几个小时", "1.6版本具体到几点几分上线？"):
                result = self.engine.answer(q, allow_web=False)
                self.assertFalse(result.citations or result.candidate_sources, q)
                self.assertIn("无法确认", result.text)
            for q in ("1.5首期棋盘", "1.5上半卡池是谁？", "1.5版本维护几点开始", "1.6版本什么时候上线？"):
                self.assertTrue(self.engine.answer(q, allow_web=False).citations, q)
        self.kb.add_fact(title="1.5版本第二期限定棋盘", answer="下半卡池开放「测试棋盘」。",
                         source_type="official", version="1.5")
        result = self.engine.answer("1.5下半卡池是谁？", allow_web=False)
        self.assertIn("测试棋盘", result.text)
        self.assertNotIn("首期", result.text)

    def test_absolute_dates_need_year_and_launch_must_not_be_publication(self):
        ingest.load_seed(self.kb, self.config, self.release)
        for q in ("1.5版本2027年11月13日不停服更新安排", "1.5版本2025-11-05上线吗？",
                  "1.6是2025年12月17日更新吗？", "1.6是12月9日上线吗？",
                  "1.6版本2026-12-09开服吗？", "1.6版本在2026年2月31日上线吗？"):
            self.assertFalse(self.engine.answer(q, allow_web=False).citations, q)
        for q in ("1.5版本2026年11月13日不停服更新安排", "1.6是2026年12月17日更新吗？",
                  "1.3是2026年8月13日上线吗？", "1.6前瞻是2026-12-09发布的吗？"):
            self.assertTrue(self.engine.answer(q, allow_web=False).citations, q)

    def test_upcoming_version_needs_a_future_schedule_and_preserves_relative_scope(self):
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for q in ("下一版本的卡池是啥？", "下版本什么时候上线", "下个版本维护补偿", "下一个版本叫什么？"):
                result = self.engine.answer(q, allow_web=False)
                self.assertFalse(result.citations, q)
                self.assertIn("下一版本", result.text)
            history = [{"role": "user", "content": "下一个版本叫什么？"}]
            self.assertFalse(self.engine.answer("那卡池呢？", history, allow_web=False).citations)
            ingest.load_seed(self.kb, self.config, self.release)
            result = self.engine.answer("下一个版本什么时候上线？", allow_web=False)
            self.assertIn("2026-12-17", result.text)
            self.assertIn("计划", result.text)
            self.assertNotIn("1.5", result.text)
        with patch("app.core.version_query._today", return_value=date(2027, 1, 1)):
            self.assertFalse(self.engine.answer("下个版本什么时候上线？", allow_web=False).citations)

    def test_latest_does_not_depend_on_a_number_in_the_official_page_title(self):
        self.kb.upsert_document(URL, "《异环》新版前瞻", "headline", source_type="official",
                                chunks=["国服 1.7 版本前瞻中介绍了全新的玩法。"])
        self.assertEqual(self.kb.latest_official_version(), "1.7")
        self.assertFalse(self.engine.answer("最新版本的卡池", allow_web=False).citations)

    def test_current_banner_needs_an_active_period_even_on_a_stale_install(self):
        self.assertFalse(VersionQuery.parse("「轨外回响」活动无尽挑战这次修复了什么问题？").current)
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for q in ("现在的卡池", "当前卡池是什么", "最新版本的卡池是谁", "现版本卡池",
                      "这个版本卡池", "这次卡池", "今天卡池", "1.5版本当前卡池", "本期限定棋盘"):
                with self.subTest(q=q):
                    self.assertFalse(self.engine.answer(q, allow_web=False).citations)
            self.assertTrue(self.engine.answer("1.5版本首期棋盘", allow_web=False).citations)
        with patch("app.core.version_query._today", return_value=date(2026, 11, 10)):
            self.assertIn("电子人之梦", self.engine.answer("当前卡池", allow_web=False).text)
        with patch("app.core.version_query._today", return_value=date(2026, 10, 10)):
            self.assertFalse(self.engine.answer("当前卡池", allow_web=False).citations)

    def test_spoken_versions_and_decimal_controls(self):
        for q in ("异环1。7什么时候上线？", "异环1点7版本更新了吗？", "国服一点七版本什么时候更新？",
                  "版本号一．七的更新公告", "异环1.7日服卡池有谁？", "V1.7什么时候上线？",
                  "异环1.7月卡有什么", "国服1.7日常任务", "1.7天赋提升", "1.7个性服饰"):
            self.assertEqual(VersionQuery.parse(q).targets, ("1.7",), q)
            self.assertFalse(self.engine.answer(q, allow_web=False).citations, q)
        for q in ("11点7分", "一点七倍", "攻击1点7", "伤害1.7倍", "1.7日签到", "1.7万元", "1点7分开服"):
            self.assertFalse(VersionQuery.parse(q).targets, q)
        self.assertEqual(self.engine.retrieve("1.5.0.1版更新了吗？")["missing_versions"], ["1.5.0.1"])

    def test_spoken_release_dates_and_short_followups_keep_the_missing_version(self):
        for q in ("一点七什么时候上线？", "1点7什么时候更新？", "那一。七叫什么？",
                  "一点七的卡池有谁？", "一·七版本什么时候更新？"):
            with self.subTest(question=q):
                self.assertEqual(VersionQuery.parse(q).targets, ("1.7",))
                self.assertFalse(self.engine.answer(q, allow_web=False).citations)
        for q in ("一点七倍伤害", "1点7分开服", "下午1点7分到期", "暴击率1.7%", "一点七元"):
            self.assertFalse(VersionQuery.parse(q).targets, q)
        history = [{"role": "user", "content": "1.5版本什么时候上线？"},
                   {"role": "user", "content": "那国服1.7呢？"}]
        for q in ("那UP池是谁？", "那池子呢？", "这次补偿怎么领取？", "那这个版本呢？", "已经能玩了没？",
                  "那活动送多少抽？", "同期的池子呢？"):
            with self.subTest(followup=q):
                result = self.engine.answer(q, history, allow_web=False)
                self.assertEqual(result.retrieval.get("missing_versions"), ["1.7"])
                self.assertFalse(result.citations)
        self.assertTrue(self.engine.answer("薄荷生日是哪一天？", history, allow_web=False).citations)
        self.assertIn("电子人之梦", self.engine.answer("1.5上半UP池是谁？", allow_web=False).text)

    def test_current_pool_aliases_do_not_show_expired_banners(self):
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for q in ("本期UP池是谁", "现在池子里有谁", "当前UP池", "本期国服UP池", "1.5正在开放的卡池",
                      "当前版本1.5卡池有哪些", "1.5的卡池现在还开放吗？"):
                with self.subTest(question=q):
                    result = self.engine.answer(q, allow_web=False)
                    self.assertFalse(result.citations)
                    self.assertIn("无法确认", result.text)
            self.assertIn("电子人之梦", self.engine.answer("1.5上半卡池", allow_web=False).text)
        with patch("app.core.version_query._today", return_value=date(2026, 11, 10)):
            self.assertIn("电子人之梦", self.engine.answer("本期UP池是谁", allow_web=False).text)
        for q in ("异环现在更新到几了", "异环目前更新到多少了？"):
            self.assertTrue(VersionQuery.parse(q).current, q)
            self.assertIn("无法确认", self.engine.answer(q, allow_web=False).text, q)
        self.assertFalse(VersionQuery.parse("现在更新到多少级了？").current)

    def test_relative_launch_day_and_foreign_regions_cannot_borrow_cn_preview(self):
        ingest.load_seed(self.kb, self.config, self.release)
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for q in ("1.6今天更新吗？", "1.6是不是明天上线？", "1.6全球服上线时间",
                      "1.6国际版什么时候开服？", "国服和海外版1.6几号上线？"):
                with self.subTest(question=q):
                    self.assertFalse(self.engine.answer(q, allow_web=False).citations)
        with patch("app.core.version_query._today", return_value=date(2026, 12, 16)):
            self.assertIn("2026-12-17", self.engine.answer("1.6明天更新吗？", allow_web=False).text)
        self.assertIn("2026-12-17", self.engine.answer("国服1.6什么时候上线？", allow_web=False).text)

    def test_preview_publication_and_planned_launch_use_separate_dates(self):
        ingest.load_seed(self.kb, self.config, self.release)
        for q in ("1.6前瞻是12月17日发布的吗？", "1.6前瞻在2025年12月9日发布？",
                  "国服1.6版本在12月9日上线吗？"):
            self.assertFalse(self.engine.answer(q, allow_web=False).citations, q)
        for q in ("1.6前瞻是12月9日发布的吗？", "1.6前瞻的发布日期？", "1.6版本在12月17日上线吗？"):
            result = self.engine.answer(q, allow_web=False)
            self.assertTrue(result.citations, q)
            self.assertEqual(result.citations[0]["published_at"], "2026-12-09")

    def test_short_calendar_dates_are_not_extra_versions(self):
        ingest.load_seed(self.kb, self.config, self.release)
        for q in ("国服1.6版本在12.17上线吗？", "国服1.6将于12.17上线吗？"):
            self.assertEqual(VersionQuery.parse(q).targets, ("1.6",))
            self.assertTrue(self.engine.answer(q, allow_web=False).citations)
            self.assertFalse(self.engine.answer(q.replace("12.17", "12.09"), allow_web=False).citations)
        self.assertEqual(versioning.extract_version("国服1.6版本将于12.17上线"), "1.6")
        self.assertEqual(VersionQuery.parse("在1.10版本有哪些活动？").targets, ("1.10",))

    def test_anchored_successor_also_resolves_historical_releases(self):
        ingest.load_seed(self.kb, self.config, self.release)
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            answer = self.engine.answer("国服1.4之后的下一版叫什么？", allow_web=False)
            self.assertIn("致电，空想迷数", answer.text)
            self.assertNotIn("未来计划", answer.text)
            self.assertNotIn("绯愿的终幕曲", answer.text)
            self.assertFalse(self.engine.answer("国服1.0之后的下一版叫什么？", allow_web=False).citations)

    def test_following_version_cannot_fall_back_to_known_earlier_preview(self):
        ingest.load_seed(self.kb, self.config, self.release)
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for old in ("1.6", "1.7", "1.10"):
                history = [{"role": "user", "content": f"国服{old}版本上线时间？"}]
                for q in ("那下个版本呢？", "那下一版什么时候开？", "那么下一个版本叫什么？"):
                    result = self.engine.answer(q, history, allow_web=False)
                    self.assertFalse(result.citations, (old, q))
                    self.assertIn("无法确认", result.text)
                history.append({"role": "user", "content": "那下一版呢？"})
                self.assertFalse(self.engine.answer("那什么时候上线？", history, allow_web=False).citations)
            history = [{"role": "user", "content": "国服1.5版本什么时候上线？"}]
            self.assertIn("2026-12-17", self.engine.answer("那下个版本呢？", history, allow_web=False).text)

    def test_next_plan_uses_nearest_schedule_before_selecting_the_requested_detail(self):
        ingest.load_seed(self.kb, self.config, self.release)
        self.kb.upsert_document(
            "https://yh.wanmei.com/news/gamebroad/20261212/later.html",
            "国服 1.7 版本「远期示例」前瞻", "later", source_type="official",
            chunks=["国服1.7版本「远期示例」将于2027年1月10日正式上线。", "首期棋盘开放测试角色。"])
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            for q in ("下一版本什么时候上线？", "下一个版本叫什么？", "1.5之后的下一版叫什么？"):
                result = self.engine.answer(q, allow_web=False)
                self.assertIn("2026-12-17", result.text, q)
                self.assertNotIn("远期示例", result.text, q)
            self.assertFalse(self.engine.answer("下一版本的首期棋盘", allow_web=False).citations)
            self.assertIn("远期示例", self.engine.answer("1.6之后的下一版叫什么？", allow_web=False).text)
        with patch("app.core.version_query._today", return_value=date(2027, 1, 1)):
            self.assertIn("远期示例", self.engine.answer("下一个版本叫什么？", allow_web=False).text)
            self.assertIn("测试角色", self.engine.answer("下一版本的首期棋盘", allow_web=False).text)
            self.kb.upsert_document(
                "https://yh.wanmei.com/news/gamebroad/20261220/conflicting.html",
                "国服 1.8 版本「冲突示例」前瞻", "conflict", source_type="official",
                chunks=["国服1.8版本「冲突示例」将于2027年1月10日正式上线。"])
            self.assertFalse(self.engine.answer("下一个版本叫什么？", allow_web=False).citations)

    def test_maintenance_duration_needs_a_window_or_an_explicit_duration(self):
        ingest.load_seed(self.kb, self.config, self.release)
        for q in ("1.6版本维护时间", "1.6要维护多长时间", "1.6维护多久", "1.6更新时间和维护时长",
                  "1.5和1.6的维护时长对比"):
            self.assertFalse(self.engine.answer(q, allow_web=False).citations, q)
        for q in ("1.5维护多久？", "1.3版本要维护多长时间", "1.5版本维护几点开始？"):
            result = self.engine.answer(q, allow_web=False)
            self.assertIn("06:00", result.text, q)
            self.assertIn("11:00", result.text, q)
        self.kb.upsert_document(URL, TITLE, "duration", source_type="official",
                                chunks=["1.7版本更新维护预计5小时。"])
        self.assertIn("5小时", self.engine.answer("1.7版本维护多久？", allow_web=False).text)
        self.assertFalse(self.engine.answer("1.7版本维护几点开始？", allow_web=False).citations)

    def test_previous_version_requires_a_known_anchor_and_consecutive_plans(self):
        with patch("app.core.version_query._today", return_value=date(2026, 12, 14)):
            result = self.engine.answer("上一个版本叫什么？", allow_web=True)
            self.assertFalse(result.citations)
            self.assertIn("参照版本", result.text)
            self.search.search.assert_not_called()
            q = "国服1.6的上一个版本叫什么？"
            self.assertFalse(self.engine.answer(q, allow_web=False).citations)
            ingest.load_seed(self.kb, self.config, self.release)
            for question in (q, "1.6之前的版本叫什么？"):
                result = self.engine.answer(question, allow_web=False)
                self.assertIn("致电，空想迷数", result.text, question)
                self.assertNotIn("绯愿的终幕曲", result.text)
            history = [{"role": "user", "content": "国服1.6版本什么时候上线？"}]
            result = self.engine.answer("那上一版叫什么？", history, allow_web=False)
            self.assertIn("致电，空想迷数", result.text)
            self.assertFalse(self.engine.answer("国服1.7的上一版叫什么？", allow_web=False).citations)

    def test_upgrade_does_not_overwrite_a_refreshed_full_page(self):
        released = json.loads(self.release.read_text(encoding="utf-8"))
        doc = next(d for d in released["documents"] if not d.get("meta", {}).get("content_kind"))
        url = doc["url"]
        doc_id, _ = self.kb.upsert_document(url, "重抓的完整公告", "fresh", source_type="official",
                                           chunks=["本地新正文"], meta={"source": "refresh"})
        self.kb.add_fact(title="本地条目", answer="源自新正文", source_url=url, extraction="table")
        payload = {"documents": [doc], "facts": [{"source_url": url, "title": "过期条目", "answer": "旧数值"}]}
        update = self.folder / "snapshot.json"
        update.write_text(json.dumps(payload), encoding="utf-8")
        result = ingest.load_seed(self.kb, self.config, update)
        self.assertFalse(result["failed"])
        self.assertEqual(self.kb.get_document(doc_id)["content_hash"], "fresh")
        self.assertEqual([row["text"] for row in self.kb.list_chunks(doc_id)], ["本地新正文"])
        self.assertEqual(self.kb.search_facts("本地条目")[0]["answer"], "源自新正文")
        self.assertFalse(any(row["title"] == "过期条目" for row in self.kb.search_facts("过期条目")))

    def test_status_requires_explicit_confirmation_even_after_planned_day(self):
        ingest.load_seed(self.kb, self.config, self.release)
        self.kb.add_fact(title="1.6版本维护时间", answer="计划于2026年1月1日上线。", source_type="official", version="1.6")
        self.kb.add_fact(title="1.6版本活动公告", answer="预约活动现已开放。", source_type="official", version="1.6")
        with patch.object(self.engine, "llm_ready", return_value=True), patch.object(self.engine, "llm") as llm:
            for question in ("1.6已经上线了吗？", "国服1.6开服了没？", "1.6是否已实装？", "1.6更新了吗"):
                result = self.engine.answer(question, allow_web=False)
                self.assertFalse(result.citations, question)
                self.assertIn("前瞻和计划时间无法证明已开服", result.text)
            llm.assert_not_called()
        self.kb.add_fact(title="1.6版本上线公告", answer="国服1.6版本现已正式上线。", source_type="official", version="1.6")
        result = self.engine.answer("国服1.6已经上线了吗？", allow_web=False)
        self.assertIn("现已正式上线", result.text)
        self.assertNotIn("前瞻", result.text)

    def test_preview_upgrade_and_idempotency(self):
        self.assertEqual(self.kb.latest_notice_date(), "2026-11-25")
        self.kb.add_fact(title="独立笔记", answer="保存用户记录", source_type="manual")
        before = self.kb.stats()
        for _ in range(2):
            imported = ingest.load_seed(self.kb, self.config, self.release)
            self.assertEqual(imported["failed"], 0)
            after = self.kb.stats()
            self.assertEqual(after["documents"], before["documents"] + 1)
            self.assertEqual(after["facts"], before["facts"])
            self.assertEqual(after["chunks"], before["chunks"] + 1)
            self.assertEqual(self.kb.latest_notice_date(), "2026-12-09")
        self.assertEqual(self.kb.search_facts("独立笔记")[0]["answer"], "保存用户记录")
        result = self.engine.answer("国服1.6什么时候更新？", allow_web=False)
        self.assertEqual(result.citations[0]["url"], PREVIEW)
        self.assertIn("前瞻", result.text)
        self.assertIn("计划", result.text)
        self.assertNotIn("1.5", result.text)
        for question in ("1.6维护补偿是多少？", "1.6卡池有哪些角色？"):
            self.assertEqual(self.engine.retrieve(question)["missing_versions"], ["1.6"])
        for question in ("1.5和1.6版本的区别", "1.5版和1.6版", "对比1.6与1.5", "1.5与1.6相比有哪些变化？"):
            result = self.engine.answer(question, allow_web=False, top_k=1)
            self.assertIn("致电，空想迷数", result.text, question)
            self.assertIn("绯愿的终幕曲", result.text, question)
            self.assertEqual(result.retrieval["missing_versions"], [], question)
        self.assertEqual(self.engine.retrieve("1.5和1.6卡池区别")["missing_versions"], ["1.6"])
        self.assertIn("无法确认", self.engine.answer("当前版本是什么？", allow_web=False).text)

    def test_version_numbers_and_controls(self):
        for text in ("伤害 1.5 倍", "增伤 12.00%", "持续 2.5 秒", "1.5米高的角色", "2026.11.25公告",
                     "角色版本伤害倍率为1.25倍", "2026-09-12", "九原的生日是哪天？", "倍率是1.5？"):
            self.assertFalse(VersionQuery.parse(text).targets, text)
        for text in ("版本号：1.10.2", "Ver.1.10.2", "v1.10.2", "1.10.2版本", "Version 1.10.2"):
            self.assertEqual(VersionQuery.parse(text).targets, ("1.10.2",), text)
            self.assertEqual(versioning.extract_version(text), "1.10.2", text)
        self.assertEqual(versioning.extract_version("2026.11.25更新"), "")
        self.assertEqual(starter.latest_version(["2026.11.25 版本更新公告", "1.9版本公告", "1.10.1版本前瞻"]), "1.10.1")
        self.assertEqual(VersionQuery.parse("1.9和1.10版本名称对比").targets, ("1.9", "1.10"))
        q = "1.5版本名和上线时间"
        for fts in (True, False):
            self.kb.fts_enabled = fts
            result = self.engine.answer(q, allow_web=False)
            self.assertIn("致电，空想迷数", result.text)
            self.assertNotIn("答谢", result.text)


class ListDiscoveryCases(unittest.TestCase):
    def test_failed_and_empty_first_pages_reach_the_report(self):
        from app.core.sources import iter_source_pages

        cfg = dict(kind="list", url="https://a.example/index.html", name="样例列表", max_pages=5)
        for fail in (False, True):
            fetcher = Mock()
            if fail:
                fetcher.get_html.side_effect = RuntimeError("服务不可用")
            else:
                fetcher.get_html.return_value = "<p>没有文章链接</p>"
            skipped = []
            self.assertEqual(list(iter_source_pages(cfg, fetcher, on_drop=skipped.append)), [])
            fetcher.get_html.assert_called_once()
            self.assertEqual(len(skipped), 1)
            self.assertIn("失败" if fail else "首页", skipped[0])

    def test_last_empty_page_can_end_a_valid_list_without_warning(self):
        from app.core.sources import _enumerate_list

        cfg = dict(url="https://a.example/index.html", name="样例列表", max_pages=3,
                   page_pattern="index{p}.html")
        fetcher, skipped = Mock(), []
        fetcher.get_html.side_effect = ['<a href="story.html">游戏最新更新公告</a>', "<p>没有更多</p>"]
        pages = _enumerate_list(cfg, fetcher, lambda _: None, on_drop=skipped.append)
        self.assertEqual([p["url"] for p in pages], ["https://a.example/story.html"])
        self.assertFalse(skipped)
        self.assertEqual(fetcher.get_html.call_count, 2)


class CandidateCases(unittest.TestCase):
    def test_database_candidates_use_a_snapshot_and_back_up_only_the_output(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
            from tools import build_eval_set

        with TemporaryDirectory() as temp, patch.dict(os.environ), \
                patch.object(build_eval_set.paths, "project_root", return_value=Path(temp)), \
                patch.object(Config, "apply_dev_env", lambda cfg, **kw: cfg.set("llm", "model", "test", False)), \
                patch.object(Config, "get_secret", return_value="test"), \
                patch.object(build_eval_set, "build_llm") as build, patch.object(sys, "argv", [
                    "build_eval_set.py", "--count", "2", "--unanswerable", "1",
                    "--from-db", "--out", ".eval_candidates/db-candidates.json"]):
            source = Path(temp) / build_eval_set.DB_INPUT
            source.parent.mkdir()
            with closing(KnowledgeBase(db_file=source)) as kb:
                kb.add_fact(title="测试条目", answer="快照中有这条")
            before = source.read_bytes()
            out = Path(temp) / ".eval_candidates/db-candidates.json"
            out.parent.mkdir()
            out.write_bytes(b"reviewed")
            build.return_value.chat_json.side_effect = [
                [{"question": "测试条目", "expected_points": ["快照中有这条"]}],
                [{"question": "无依据"}], LLMError("测试中断")]
            self.assertEqual(build_eval_set.main(), 0)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(out.with_suffix(".json.bak").read_bytes(), b"reviewed")
            self.assertIn("待核实", out.read_text(encoding="utf-8"))
            out.write_bytes(b"next review")
            build.return_value.chat_json.side_effect = [
                [{"question": "测试条目", "expected_points": ["快照中有这条"]}], []]
            self.assertEqual(build_eval_set.main(), 0)
            self.assertEqual({p.read_bytes() for p in out.parent.glob("*.bak")}, {b"reviewed", b"next review"})
            self.assertFalse(list(Path(temp).glob(".eval_*-*")))

    def test_candidate_verification_preserves_existing_files(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
            from tools import build_eval_set

        with TemporaryDirectory() as temp, patch.dict(os.environ), \
                patch.object(build_eval_set.paths, "project_root", return_value=Path(temp)), \
                patch.object(build_eval_set.paths, "seed_kb_path", return_value=Path(temp) / "none"), \
                patch.object(Config, "apply_dev_env"):
            root = Path(temp) / ".eval_build"
            root.mkdir()
            files = [root / name for name in ("candidates.json", "candidates.json.bak", "db-candidates.json")]
            for path in files:
                path.write_bytes(b"reviewed")
            os.environ["NTE_RAG_DATA_DIR"] = str(root)
            llm = Mock()
            llm.chat_json.return_value = {"answerable": False}
            build_eval_set.verify_unanswerable([{"question": "缺失资料", "review": {}}], llm)
            self.assertEqual([p.read_bytes() for p in files], [b"reviewed"] * 3)
            self.assertEqual(os.environ["NTE_RAG_DATA_DIR"], str(root))


class PreviewOrderingCases(Sandbox):
    def test_rank_topic_above_generic_entry_preserving_citations(self):
        def fact(i, score):
            return dict(title=f"道具·字段{i}", answer=f"条件{i}", source_url=f"https://sample.example/{i}",
                        relevance=score, source_type="community")

        rows = [fact(i, score) for i, score in enumerate((0.20, 0.24, 0.70, 0.50, 0.41, 0.99))]
        sample = dict(question="如何获取这种道具？", facts=rows)
        evidence = self.engine.build_evidence(sample)
        self.assertEqual([r["index"] for r in evidence], list(range(1, 7)))
        self.assertEqual([r["url"].split("/")[-1] for r in evidence], list("201345"))
        self.assertIn("[1]", self.engine.render_context(evidence))
        self.assertFalse(any("index" in r for r in rows))

    def test_date_version_small_difference_and_conflict_keep_original_order(self):
        rows = [dict(title="原始", answer="条目甲", relevance=0.50),
                dict(title="次项", answer="条目乙", relevance=0.62)]
        for sample in (
            dict(question="条件是什么？", facts=rows),
            dict(question="条件是什么？", facts=[rows[0], dict(rows[1], relevance=0.9, status="conflict")]),
            dict(question="12月21日的条件是什么？", facts=[rows[0], dict(rows[1], relevance=0.9)]),
            dict(question="现在可以用吗？", caveat="待核对", facts=[rows[0], dict(rows[1], relevance=0.9)]),
            dict(question="2.1版本有哪些调整？", facts=[dict(rows[0], version_order=0),
                                                   dict(rows[1], version_order=1, relevance=0.9)])
        ):
            self.assertEqual(self.engine.build_evidence(sample)[0]["title"], "原始")


class DateCases(unittest.TestCase):
    def test_event_clock_does_not_become_an_article_timestamp(self):
        html = '<html><body><p>计划于<time datetime="2026-12-17">12月17日</time>上线。</p></body></html>'
        published = extract_content(html, PREVIEW)[2]
        self.assertEqual(versioning.notice_date(published, PREVIEW), "2026-12-09")
        self.assertFalse(versioning.notice_date(published, ""))
        for label in ('<time itemprop="datePublished" datetime="2026-12-10"></time>',
                      '<meta property="article:published_time" content="2026-12-10">'):
            explicit = extract_content(html.replace("</body>", label + "</body>"), PREVIEW)[2]
            self.assertEqual(versioning.notice_date(explicit, PREVIEW), "2026-12-10")

    def test_timeline_is_not_an_event_start(self):
        text = "上线日期为2026年8月13日。活动从2026年9月1日到2026年9月20日。"
        self.assertEqual(versioning.extract_date_info(text), {"date": "", "kind": ""})
        self.assertEqual(versioning.extract_date_info(text, url=PREVIEW)["kind"], "published")
        self.assertEqual(versioning.extract_date_info(text.split("。")[1])["date"], "2026-09-01")

    def test_period_start_and_deadline(self):
        url = "https://yh.wanmei.com/m/news/gamebroad/20261104/264868.html"
        for text in ("本期「集市分福」从 2026 年 11 月 5 日维护后到 2026 年 12 月 17 日 05:59。",
                     "活动时间：2026-11-05 至 2026-12-17", "活动从11月5日开始，持续至12月17日",
                     "2026-11-05 更新维护后至2026-12-17 05:59"):
            self.assertEqual(versioning.extract_date_info(text, url=url),
                             {"date": "2026-11-05", "kind": "effective"}, text)
        for text in ("2026年12月17日05:59截止", "活动开放至2026年12月17日05:59",
                     "截止到12月17日", "活动将于2026-12-17 05:59结束", "2026-12-17 05:59活动结束"):
            self.assertEqual(versioning.extract_date_info(text, url=url),
                             {"date": "2026-11-04", "kind": "published"}, text)
            self.assertEqual(versioning.extract_date_info(text)["kind"], "", text)

    def test_expired_and_preview_labels(self):
        text = "活动从2026-12-09到2026-12-17 05:59"
        self.assertFalse(versioning.schedule_note("活动", text, date(2026, 12, 17)))
        self.assertIn("截止日已过", versioning.schedule_note("活动", text, date(2026, 12, 18)))
        self.assertIn("2027-01-05", versioning.schedule_note(
            "活动", "12月27日至1月5日", date(2027, 1, 6), "2026-12-25"))
        self.assertIn("前瞻", versioning.schedule_note("1.6版本前瞻", text, date(2026, 12, 18)))


class StreamResponseCases(unittest.TestCase):
    def test_decoded_html_and_json_respect_throttle_and_limit(self):
        import gzip
        import threading
        import zlib
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from app.core.fetch import BlockedError, Fetcher

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                _, raw_encoding, kind = self.path.split("/")
                header_encoding = {"plain": None, "gzip": "gzip", "deflate": "deflate"}[raw_encoding]
                content = {"json": '{"ok":"异环"}', "html": "<p>异环</p>"}[kind].encode()
                if header_encoding == "gzip":
                    content = gzip.compress(content)
                elif header_encoding == "deflate":
                    content = zlib.compress(content)
                self.send_response(200)
                mime = "application/json" if kind == "json" else "text/html"
                self.send_header("Content-Type", mime + "; charset=utf-8")
                if header_encoding is not None:
                    self.send_header("Content-Encoding", header_encoding)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with Fetcher(min_interval=0, timeout=5, respect_robots=False, allow_local=True) as fetch:
                    fetch.retries = 0
                    with patch.object(fetch, "_throttle", wraps=fetch._throttle) as calls:
                        for enc in ("plain", "gzip", "deflate"):
                            with self.subTest(encoding=enc):
                                self.assertEqual(fetch.get_html(f"{base}/{enc}/html"), "<p>异环</p>")
                                self.assertEqual(fetch.get_json(f"{base}/{enc}/json"), {"ok": "异环"})
                        self.assertEqual(calls.call_count, 6)
                    fetch.max_bytes = 4
                    with self.assertRaises(BlockedError):
                        fetch.get_html(f"{base}/gzip/html")
            finally:
                server.shutdown()
                thread.join(2)


class UpdateCases(Sandbox):
    def test_web_fill_does_not_store_the_question_in_document_metadata(self):
        result = self.engine.web_fill("仅用于本次搜索的私人问题")
        self.assertEqual(result["pages"], 1)
        raw = self.kb._conn.execute("SELECT meta FROM documents WHERE id=?", (result["doc_ids"][0],)).fetchone()[0]
        self.assertNotIn("query", json.loads(raw))
        self.assertNotIn("私人问题", raw)

    def update(self, llm=None, **kwargs):
        return ingest.update_topic(self.kb, self.config, "异环", self.search, self.fetch, llm=llm, **kwargs)

    def test_body_quality_gates_not_an_unrelated_200_character_limit(self):
        for size, threshold in [(149, 150), (150, 150), (188, 150), (199, 150), (200, 150), (200, 201)]:
            self.page.text = (BODY * 10)[:size]
            self.config.set("quality", "min_page_chars", threshold, autosave=False)
            with self.subTest(size=size, threshold=threshold):
                report = self.update()
                chat = self.engine.web_fill("异环")
                self.assertEqual(report["pages"], int(size >= threshold))
                self.assertEqual(chat["pages"], int(size >= threshold))
                for result in (report, chat):
                    self.assertFalse(result["failed"])
                    self.assertEqual(result.get("filtered", 0), int(size < threshold))

    def test_short_table_is_searchable(self):
        page = "<article><h1>异环活动</h1><p>" + (BODY * 4)[:130] + """</p>
        <table><tr><th>名称</th><th>所需印章</th><th>兑换上限</th></tr>
        <tr><td>蓝灯</td><td>120</td><td>3</td></tr><tr><td>白帆</td><td>230</td><td>5</td></tr></table></article>"""
        self.page.text = extract_content(page, URL)[0]
        self.assertTrue(150 <= len(self.page.text) < 200, len(self.page.text))
        report = self.update()
        self.assertEqual(report["table_facts_added"], 2, report)
        self.assertIn("230", self.kb.search_facts("白帆")[0]["answer"])

    def test_pause_resume_without_another_network_retry(self):
        llm = Mock()
        llm.chat_json.side_effect = [LLMError("模拟失败", status=503), []]
        first = self.update(llm)
        self.assertTrue(first["retry_required"])
        self.assertEqual(first["extraction_failed"], 1)
        paused = self.update(retry_only=True)
        self.assertFalse(paused["retry_required"])
        self.assertEqual(paused["extraction_paused"], 1)
        self.assertEqual(self.search.search.call_count, 1)
        self.assertFalse(self.update()["retry_required"])
        self.assertEqual(self.search.search.call_count, 2)
        resumed = self.update(llm, retry_only=True)
        self.assertEqual(resumed["reextracted"], 1)
        self.assertEqual(self.fetch.fetch.call_count, 2)
        self.assertFalse(self.kb.get_meta(topic_retry_key("异环")))

    def test_scheduler_does_not_keep_backing_off_without_model(self):
        self.config.set("auto_update", "topics", ["异环"], autosave=False)
        llm = Mock()
        llm.chat_json.side_effect = LLMError("模拟失败", status=503)
        manager = autoupdate.UpdateManager(self.config, self.kb)
        with (patch.object(autoupdate, "build_search", return_value=self.search),
              patch.object(autoupdate, "build_fetcher", return_value=self.fetch),
              patch.object(autoupdate, "build_llm", return_value=llm),
              patch.object(autoupdate, "_llm_configured", side_effect=[True, False, False, False]),
              patch.object(autoupdate.time, "time", return_value=2_000_000_000) as now):
            manager._run(["异环"], "manual", 1, 1)
            self.assertEqual(manager.status()["summary"]["retries_scheduled"], 1)
            now.return_value += 4000
            manager._run(None, "retry", 1, 1, retry_only=True)
            self.assertIsNone(self.kb.next_topic_retry())
            self.page.text += "异环更新后的测试正文。"
            manager._run(None, "scheduled", 1, 1)
            self.assertEqual(manager.status()["summary"]["pages"], 1)
            manager._run(["异环"], "manual", 1, 1)
            self.assertEqual(self.fetch.fetch.call_count, 3)
            self.assertFalse(self.kb.get_meta(topic_retry_key("异环")))

    def test_resume_a_queued_topic_outside_the_configured_list(self):
        self.config.set("auto_update", "topics", [], autosave=False)
        self.kb.enqueue_topic("临时主题", origin="manual")
        llm = Mock()
        llm.chat_json.side_effect = [LLMError("暂时不可用", status=503), []]
        manager = autoupdate.UpdateManager(self.config, self.kb)
        with (patch.object(autoupdate, "build_search", return_value=self.search),
              patch.object(autoupdate, "build_fetcher", return_value=self.fetch),
              patch.object(autoupdate, "build_llm", return_value=llm),
              patch.object(autoupdate, "_llm_configured", side_effect=[True, False, False, True]),
              patch.object(autoupdate.time, "time", return_value=2_000_000_000) as now):
            manager._run(None, "scheduled", 1, 1)
            now.return_value += 4000
            manager._run(None, "retry", 1, 1, retry_only=True)
            self.assertTrue(self.kb.list_topics()[0]["extraction_paused"])
            manager._run(None, "scheduled", 1, 1)
            self.assertIsNone(self.kb.next_topic_retry())
            manager._run(None, "scheduled", 1, 1)
        self.assertEqual(self.search.search.call_count, 1)
        self.assertEqual(self.fetch.fetch.call_count, 1)
        self.assertEqual(llm.chat_json.call_count, 2)
        self.assertFalse(self.kb.list_topics()[0]["extraction_paused"])
        self.assertFalse(self.kb.get_meta(topic_retry_key("临时主题")))

    def test_remove_topic_clears_only_its_own_retry(self):
        self.kb.enqueue_topic("异环")
        self.kb.set_meta(topic_retry_key("别的主题"), "other")
        llm = Mock()
        llm.chat_json.side_effect = LLMError("模拟失败", status=503)
        self.assertTrue(self.update(llm)["retry_required"])
        self.kb.remove_topic("异环")
        self.assertFalse(self.kb.get_meta(topic_retry_key("异环")))
        self.assertEqual(self.kb.get_meta(topic_retry_key("别的主题")), "other")

    def test_late_model_failure_does_not_restore_a_removed_or_replaced_topic(self):
        self.config.set("auto_update", "topics", [], autosave=False)
        llm = Mock()
        manager = autoupdate.UpdateManager(self.config, self.kb)
        topic = "处理中移除"
        key = topic_retry_key(topic)

        def cancel(*args, **kwargs):
            self.kb.remove_topic(topic)
            if replace:
                self.kb.enqueue_topic(topic, origin="manual")
                self.kb.set_meta(key, '{"jobs":[],"replacement":true}')
            raise LLMError("请求返回前已移除", status=503)

        llm.chat_json.side_effect = cancel
        with (patch.object(autoupdate, "build_search", return_value=self.search),
              patch.object(autoupdate, "build_fetcher", return_value=self.fetch),
              patch.object(autoupdate, "build_llm", return_value=llm),
              patch.object(autoupdate, "_llm_configured", return_value=True)):
            for replace in (False, True):
                self.kb.enqueue_topic(topic, origin="manual")
                manager._run(None, "manual", 1, 1)
                self.assertEqual(manager.status()["summary"]["retries_scheduled"], 0)
                self.assertEqual(len(self.kb.list_topics()), int(replace))
                self.assertEqual(self.kb.get_meta(key), '{"jobs":[],"replacement":true}' if replace else "")
        self.assertEqual(llm.chat_json.call_count, 2)


if __name__ == "__main__":
    unittest.main()
