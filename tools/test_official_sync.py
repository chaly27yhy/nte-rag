"""无外网回归。用未内置的虚构公告验证同步、变更保护和从正文到问答的全过程。"""

import json
import threading
from contextlib import closing
from datetime import datetime
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.core import notice_cards, official_sync, player
from app.core.autoupdate import UpdateManager
from app.core.fetch import FetchResult
from app.core.library import Library
from app.server.api import AppContext, TOKEN_HEADER, create_app
from tools.test_upgrade import TemporaryLibrary


SITE = "https://yh.wanmei.com/news/gamebroad/"
UPDATE = SITE + "20261220/88880.html"
LATE = SITE + "20261221/88882.html"
OPEN = SITE + "20261221/88884.html"
TITLE = "《异环》1.10版本「冬日测试」更新公告"
BODY = """亲爱的鉴定师：
《异环》计划将于12月21日06:00 – 11:00进行版本更新维护。本次更新后将开启全新1.10版本「冬日测试」。
● 更新维护补偿：环石×360
● 问题修复补偿：120环石
● 补偿领取条件：在维护前已创建角色的鉴定师可在游戏内查收邮件，过期前请及时领取。
● 全新限定S级角色「白露」
开放时间：12月21日版本更新后至1月8日05:59
棋盘说明：可通过「寒星」限定棋盘获得角色「白露」。
● 限定S级角色「霜叶」返场
棋盘说明：可通过「寒霜」限定棋盘获得角色「霜叶」。
● 「白露」时装
折扣时间：12月21日版本更新后至12月31日05:59
● 「雪国来信」限时活动
活动时间：12月22日12:00 至 1月20日23:59
活动期间可参与每日任务，具体任务说明和奖励请参照活动页面。"""
DETAIL = (
    "亲爱的鉴定师，感谢您一直以来对《异环》的支持。服务器维护期间将无法进入游戏，"
    "请提前妥善安排游戏时间。游戏内的活动说明、角色介绍和相关规则可前往活动中心查看。"
    "若遇到无法登录的问题，请核对所在区服以及当前设备版本，完成资源下载后再次尝试。"
    "若问题仍然存在，可通过游戏内反馈入口提交具体情况。感谢各位鉴定师的理解与耐心等待。"
)
TODAY = datetime(2026, 12, 22, 18, 25, tzinfo=player.CN)


def article(url=UPDATE, title=TITLE, body=BODY, **extra):
    return FetchResult(url=url, final_url=url, ok=True, status=200, text=body, title=title, **extra)


class Feed:
    """两个栏目会列出同一篇稿件，列表上还会混有站外链接。"""

    def __init__(self, *pages):
        self.pages = {p.url: p for p in (pages or [article()])}
        self.lists = []
        self.details = []
        self.offline = False
        self.cooling = False

    def get_html(self, url):
        self.lists.append(url)
        if self.offline:
            raise OSError("网络断开")
        return ('<a href="https://example.org/news/gamebroad/20261221/88889.html">站外</a>' +
                "".join(f'<a href="{p.url}?ref=site">{p.title} 2026-12-20 公告</a>' for p in self.pages.values()))

    def fetch(self, url, container_selectors=()):
        self.details.append(url)
        return self.pages[url]

    def cooldown_left(self, url):
        return 60 if self.cooling else 0

    def close(self):
        pass


class SyncCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.lib = Library(self.kb, self.config)
        self.addCleanup(self.lib.close)
        self.feed = Feed()
        self.config.update_section("auto_update", {"enabled": False, "official_watch": False, "on_startup": False})
        self.fetch = patch("app.core.library.build_fetcher", return_value=self.feed)
        self.factory = self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def finish(self, lib=None):
        lib = lib or self.lib
        lib._sync_thread.join(6)
        self.assertFalse(lib.official_status()["running"])
        return lib.official_status()

    def sync(self):
        self.assertTrue(self.lib.start_official()["running"])
        return self.finish()

    def test_disabled_by_default_one_shot_is_private_and_deduplicated(self):
        self.assertFalse(self.lib.start_official(scheduled=True)["running"])
        self.lib.periodic(1)
        self.factory.assert_not_called()
        with patch("app.core.library.build_llm", side_effect=AssertionError("无需模型")):
            first = self.sync()
            self.assertEqual((first["state"], first["added"], first["revised"]), ("ok", 1, 0))
            self.assertEqual(self.feed.details, [UPDATE])
            self.assertFalse(first["enabled"])
            again = self.sync()
        self.assertEqual((again["state"], again["added"], again["revised"]), ("ok", 0, 0))
        self.assertEqual(len(self.lib.backups.catalog()), 1)
        self.assertEqual(self.kb.stats()["documents"], 1)
        self.assertEqual(self.kb.stats()["facts"], 0)
        self.assertTrue(all(url.startswith("https://yh.wanmei.com/news/") for url in self.feed.lists))

    def seed_rotation(self):
        urls = [SITE + f"202612{day:02d}/88{day:03d}.html" for day in range(1, 7)]
        self.feed.pages = {url: article(url, f"《异环》第{i}次国服检查公告", DETAIL + f"第{i}次核实。")
                           for i, url in enumerate(urls)}
        first = self.sync()
        self.assertEqual((first["pages"], first["rechecked"], first["reused"]), (6, 0, 0))
        self.feed.details.clear()
        return urls

    def test_no_change_rotation_persists_across_scans_preview_and_restart(self):
        urls = self.seed_rotation()
        for n in range(5):
            if n == 2:
                self.lib.close()
                self.lib = Library(self.kb, self.config)
                self.addCleanup(self.lib.close)
            if n % 2:
                result = self.lib.prepare("official")
                self.assertFalse(result["token"])
            else:
                result = self.sync()
            self.assertEqual(self.feed.details, [urls[5], urls[4], urls[n % 4]])
            self.feed.details.clear()
            self.assertEqual((result["requests"], result["pages"], result["rechecked"], result["reused"]),
                             (3, 3, 3, 3))
        self.assertEqual(len(self.lib.backups.catalog()), 1)

    def test_failed_and_cancelled_preview_attempts_do_not_starve_rotation(self):
        urls = self.seed_rotation()
        self.feed.pages[urls[0]].text = "请完成安全验证"
        partial = self.sync()
        self.assertEqual((partial["state"], partial["requests"], partial["rechecked"]), ("partial", 3, 2))
        self.feed.pages[urls[1]].text += "更新第二天的内容。"
        preview = self.lib.prepare("official")
        self.assertIn(urls[1], self.feed.details[-3:])
        self.assertTrue(preview["token"])
        self.lib.cancel(preview["token"])
        self.feed.pages[urls[2]].text += "更新第三天的内容。"
        self.assertEqual(self.sync()["revised"], 1)
        self.assertIn(urls[2], self.feed.details[-3:])
        self.assertEqual(len(self.lib.backups.catalog()), 2)

    def test_new_batch_reserves_rotating_slot_without_exceeding_detail_limit(self):
        urls = self.seed_rotation()
        for day in range(10, 18):
            link = SITE + f"202612{day}/99{day:03d}.html"
            self.feed.pages[link] = article(link, f"《异环》第{day}次国服检查公告", DETAIL + f"第{day}次核实。")
        report = self.sync()
        self.assertEqual(len(self.feed.details), official_sync.DETAIL_LIMIT)
        self.assertEqual((report["state"], report["rechecked"], report["added"]), ("partial", 1, 7))
        self.assertIn(urls[0], self.feed.details)
        self.assertEqual(self.sync()["added"], 1)

    def test_player_sync_time_uses_tolerant_result_reader(self):
        for value in ("{", "[]", "null", '{"checked_at":NaN}', '{"checked_at":"yesterday"}'):
            self.kb.set_meta("official_sync_result", value)
            self.assertEqual(player.overview(self.kb, TODAY)["sync_checked"], 0)
        self.kb.set_meta("official_sync_result", '{"checked_at":123}')
        self.assertEqual(player.overview(self.kb, TODAY)["sync_checked"], 123)

    def test_overlapping_old_summary_and_mobile_mirror_are_protected(self):
        mobile = UPDATE.replace("/news/", "/m/news/").replace("88880", "88881")
        self.kb.upsert_document(mobile, TITLE + "（复核摘要）", "old", source_type="official",
                                chunks=["保留摘要"], meta={"seeded": True})
        self.assertEqual(self.sync()["state"], "ok")
        self.assertFalse(self.feed.details)
        self.assertEqual(self.kb.stats()["documents"], 1)
        self.assertFalse(self.lib.backups.catalog())
        self.feed.pages[UPDATE].title = "《异环》1.10版本追加维护公告"
        self.assertEqual(self.sync()["added"], 1)
        self.assertEqual(self.feed.details, [UPDATE])

    def test_active_manual_edit_and_quarantine_are_not_overwritten(self):
        self.kb.upsert_document(UPDATE, "人工核对", "user", source_type="manual", chunks=["人工内容"])
        self.assertEqual(self.sync()["added"], 0)
        self.assertFalse(self.feed.details)
        self.assertEqual(self.kb.get_document(1)["title"], "人工核对")
        with self.kb._lock, self.kb._conn:
            self.kb._conn.execute("UPDATE documents SET status='revoked' WHERE url=?", (UPDATE,))
        self.sync()
        self.assertFalse(self.feed.details)

    def test_update_after_revision_replaces_old_dates_and_rollback_restores_them(self):
        self.sync()
        self.feed.pages[UPDATE].text = BODY.replace("1月8日05:59", "1月9日03:00")
        second = self.sync()
        self.assertEqual((second["added"], second["revised"]), (0, 1))
        self.assertEqual(len(self.lib.backups.catalog()), 2)
        def ends():
            return [e["end"] for e in player.timeline(self.kb, TODAY) if e["kind"] == "卡池"]
        self.assertEqual(ends(), ["2027-01-09 03:00"])
        snapshot = json.loads(self.kb.get_meta("library_history"))[0]["backup"]
        self.lib.apply(self.lib.prepare("restore", snapshot=snapshot)["token"])
        self.assertEqual(ends(), ["2027-01-08 05:59"])

    def test_interrupted_fetch_does_not_replace_working_copy(self):
        first = self.sync()
        self.feed.pages[UPDATE] = article(body=BODY + "文件末尾已变化", truncated=True)
        for reason in ("截断", "验证页", "断网", "冷却"):
            with self.subTest(reason=reason):
                if reason == "验证页":
                    self.feed.pages[UPDATE] = article(body="请完成安全验证" + DETAIL)
                if reason == "断网":
                    self.feed.offline = True
                if reason == "冷却":
                    self.feed.offline = False
                    self.feed.cooling = True
                report = self.sync()
                self.assertEqual(report["state"], "failed")
                self.assertEqual(report["success_at"], first["success_at"])
                self.assertEqual(len(self.lib.backups.catalog()), 1)
                self.assertTrue(any("白露" in e["subjects"] for e in player.timeline(self.kb, TODAY)))

    def test_partial_and_foreign_pages_are_not_treated_as_fully_synced(self):
        self.feed.pages[LATE] = article(LATE, "《异环》国际服维护公告", DETAIL)
        result = self.sync()
        self.assertEqual((result["state"], result["added"], result["success_at"]), ("partial", 1, 0))
        self.assertEqual(self.kb.stats()["documents"], 1)

    def test_blacklist_and_pending_preview(self):
        self.config.update_section("auto_update", {"blocked_domains": ["yh.wanmei.com"]})
        self.assertEqual(self.sync()["state"], "failed")
        self.assertFalse(self.feed.lists)
        proposal = self.lib.prepare("builtin", seed=self.release)
        self.assertTrue(self.lib.official_status()["blocked"])
        with self.assertRaises(ValueError):
            self.lib.start_official()
        self.lib.cancel(proposal["token"])
        self.assertFalse(self.lib.official_status()["blocked"])

    def test_enabled_on_startup_and_not_again_before_due(self):
        self.config.update_section("auto_update", {"official_sync": True})
        updater = UpdateManager(self.config, self.kb)
        updater.official_probe = self.lib.periodic
        updater._stop = Mock()
        updater._stop.is_set.return_value = False
        updater._stop.wait.return_value = True
        updater._scheduler_loop()
        self.assertEqual(self.finish()["added"], 1)
        with closing(Library(self.kb, self.config)) as other:
            other.periodic(1)
            self.assertFalse(other.official_status()["running"])
        self.assertEqual(self.feed.details, [UPDATE])

    def test_cancel_or_write_during_download_preserves_local_work(self):
        self.config.update_section("auto_update", {"official_sync": True})
        original = self.feed.fetch
        def writing(*args, **kwargs):
            self.kb.add_fact("自己的资料", "客户端在下载期间仍可写入", source_type="manual")
            return original(*args, **kwargs)
        with patch.object(self.feed, "fetch", side_effect=writing):
            self.assertEqual(self.sync()["added"], 1)
        self.assertEqual(self.kb.stats()["facts"], 1)
        self.feed.pages[UPDATE].text = BODY.replace("1月8日", "1月9日")
        def cancel(*args, **kwargs):
            self.lib.cancel_official()
            return original(*args, **kwargs)
        with patch.object(self.feed, "fetch", side_effect=cancel):
            self.sync()
        self.assertEqual(len(self.lib.backups.catalog()), 1)
        self.assertEqual(self.sync()["revised"], 1)

    def test_conflict_during_final_merge_does_not_overwrite_or_silently_succeed(self):
        merge = official_sync.merge
        def simultaneous(*args):
            self.kb.add_fact("同一时刻写入", "人工记录", source_type="manual")
            return merge(*args)
        with patch.object(official_sync, "merge", side_effect=simultaneous):
            self.assertEqual(self.sync()["state"], "failed")
        self.assertEqual((self.kb.stats()["documents"], self.kb.stats()["facts"]), (0, 1))
        self.assertFalse(self.lib.backups.catalog())

    def test_failed_snapshot_keeps_original_library(self):
        with patch.object(self.lib.backups, "create", side_effect=OSError("没有足够的存储空间")):
            self.assertEqual(self.sync()["state"], "failed")
        self.assertEqual(self.kb.stats()["documents"], 0)

    def test_api_authentication_and_modes(self):
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with closing(TestClient(create_app(ctx), base_url="http://localhost")) as client:
            def save(**kwargs):
                return client.post("/api/config", json={"auto_update": kwargs})
            self.assertEqual(client.post("/api/library/official-sync").status_code, 403)
            client.headers[TOKEN_HEADER] = ctx.token
            self.assertEqual(save(official_sync=True, official_watch=True).status_code, 400)
            for invalid in (0, 169, 1.5, False, "6"):
                self.assertEqual(save(official_hours=invalid).status_code, 400)
            self.factory.assert_not_called()
            self.assertEqual(save(official_sync=True, official_hours=12).status_code, 200)
            self.assertEqual(self.finish(ctx.library)["added"], 1)
            self.assertEqual(client.get("/api/state").json()["official_sync"]["hours"], 12)
            self.assertEqual(save(official_watch=True).status_code, 200)
            self.assertFalse(ctx.library.official_status()["enabled"])
            self.assertTrue(ctx.library.official_status()["preview"])
            self.assertEqual(client.post("/api/library/official-sync").status_code, 409)
            self.assertEqual(save(official_watch=False).status_code, 200)
            self.assertTrue(client.post("/api/library/official-sync").json()["running"])
            self.assertEqual(self.finish(ctx.library)["added"], 0)

    def test_preview_scans_without_applying_then_reuses_the_same_parser(self):
        proposal = self.lib.prepare("official")
        self.assertTrue(proposal["token"])
        self.assertEqual(self.kb.stats()["documents"], 0)
        self.lib.cancel(proposal["token"])
        self.assertFalse(self.lib.backups.catalog())
        self.lib.apply(self.lib.prepare("official")["token"])
        self.assertTrue(any("白露" in e["subjects"] for e in player.timeline(self.kb, TODAY)))
        self.assertFalse(self.lib.prepare("official")["token"])

    def test_supplement_anchors_new_events_to_existing_summary_and_original_source(self):
        self.load()
        alias = SITE + "20261216/265608.html"
        parent = alias.replace("/news/", "/m/news/").replace("265608", "265609")
        count = self.kb.stats()["documents"]
        def stored():
            return tuple(self.kb._conn.execute("SELECT content_hash,meta FROM documents WHERE url=?", (parent,)).fetchone())
        original = stored()
        self.feed.pages = {alias: article(alias, "《异环》1.6版本「绯愿的终幕曲」更新公告",
                                           BODY.replace("1.10", "1.6") + "\n● 「活力焕能」限时活动\n"
                                           "活动时间：12月22日12:00 至 1月20日23:59")}
        first = self.sync()
        self.assertEqual((first["schedules"], first["revised"], first["added"]), (1, 0, 0))
        self.assertEqual(self.kb.stats()["documents"], count)
        self.assertEqual(stored(), original)
        self.assertEqual(self.sync()["schedules"], 0)
        self.assertEqual(len(self.lib.backups.catalog()), 1)
        events = player.timeline(self.kb, TODAY)
        self.assertEqual([e["url"] for e in events if e["title"] == "雪国来信"], [alias])
        self.assertEqual([e["url"] for e in events if e["title"] == "活力焕能"], [parent])
        self.assertNotIn("白露", [s for e in events for s in e["subjects"]])
        self.kb.upsert_document(parent, TITLE, "manual", chunks=["新原文"], source_type="manual")
        self.assertNotIn("雪国来信", [e["title"] for e in player.timeline(self.kb, TODAY)])

    def test_worker_does_not_hold_up_queries_or_start_twice(self):
        busy, release = threading.Event(), threading.Event()
        original = self.feed.fetch
        def wait(*args, **kwargs):
            busy.set()
            release.wait(4)
            return original(*args, **kwargs)
        with patch.object(self.feed, "fetch", side_effect=wait):
            try:
                self.lib.start_official()
                self.assertTrue(busy.wait(2))
                self.assertTrue(self.lib.start_official()["running"])
                self.assertEqual(player.overview(self.kb)["events"], [])
                self.assertEqual(self.factory.call_count, 1)
                self.lib.cancel_official()
            finally:
                release.set()
            self.assertNotIn("state", self.finish())
            self.assertFalse(self.lib.backups.catalog())

    def test_future_announcement_to_home_and_answers(self):
        self.feed.pages[LATE] = article(LATE, "《异环》延迟开服公告",
                                         "原计划开服时间将推迟，每延迟1小时追加环石*80。\n" + DETAIL)
        self.sync()
        view = player.overview(self.kb, TODAY)
        active = {e["key"]: e for e in view["events"]}
        self.assertEqual([active[k]["kind"] for k in view["home"]], ["卡池", "延期", "补偿"])
        self.assertEqual(active[view["home"][1]]["version"], "1.10")
        self.assertEqual(active[view["home"][2]]["feature"]["related_key"], view["home"][1])
        def answer(q):
            with patch("app.core.rag.datetime", wraps=datetime) as clock:
                clock.now.return_value = TODAY
                return self.engine.answer(q, allow_web=False)
        for q, matches in [
                ("白露卡池什么时候结束？", ["2027-01-08 05:59", "版本更新后"]),
                ("1.10 版本实际几点开服？", ["未确认实际开服", "追加环石"]),
                ("霜叶的卡池到几号？", ["未单独写明"]),
                ("本期卡池有哪些角色？", ["白露", "霜叶"]),
                ("雪国来信什么时候结束？", ["2027-01-20 23:59"]),
                ("现在是什么版本？", ["1.10", "无法确认"]),
                ("这次维护能领多少环石？", ["360", "120", "80"])
        ]:
            with self.subTest(q=q):
                result = answer(q)
                with patch("app.core.rag.datetime", wraps=datetime) as clock:
                    clock.now.return_value = TODAY
                    self.assertTrue(self.engine.retrieve(q)["notice_answer"], result.text[:80])
                self.assertNotIn("折扣时间", result.text)
                self.assertTrue(result.citations)
                for expected in matches:
                    self.assertIn(expected, result.text)
        for q in ("日服1.10白露的卡池什么时候结束？", "1.11卡池什么时候结束？", "白露时装什么时候结束？",
                  "海风的卡池什么时候结束？", "1.9和1.10维护补偿对比", "下一版本的维护补偿是多少？"):
            self.assertFalse(self.engine.retrieve(q)["notice_answer"], q)
        self.feed.pages[OPEN] = article(OPEN, "《异环》开服通知", "服务器已于今日11:42正式开放。\n" + DETAIL)
        self.assertEqual(self.sync()["added"], 1)
        revised = answer("1.10 版本实际几点开服？")
        self.assertIn("2026-12-21 11:42", revised.text)
        self.assertEqual(revised.citations[0]["url"], OPEN)
        self.assertNotIn("未确认", revised.text)
        self.assertEqual([e["state"] for e in player.timeline(self.kb, TODAY)
                          if e["kind"] in ("维护", "延期")], ["已修订", "已修订"])

    def test_only_valid_articles_can_produce_calendar_fields(self):
        def rows(text, title=TITLE, connector="list", url=UPDATE):
            return notice_cards.extract(dict(url=url, published="2026-12-20", title=title, digest="x",
                                             meta={"connector": connector}, pieces={0:text}))
        self.assertFalse(rows(BODY, "《异环》1.10版本预下载通知"))
        self.assertFalse(rows(BODY, "《异环》1.10版本前瞻"))
        self.assertFalse(rows(BODY, "国际服1.10公告"))
        self.assertFalse(rows(BODY, connector="local_pack"))
        self.assertFalse(rows(BODY, url="https://example.org/news/gamebroad/20261220/88880.html"))
        self.assertFalse(rows(BODY, url=SITE+"20260231/00000.html"))
        for invalid in ("12月32日", "2月30日", "12月7日", "5月25日"):
            body = BODY.replace("1月8日", invalid)
            self.assertFalse(any(e["kind"] == "卡池" for e in rows(body)))
        self.assertFalse(any(e["kind"] == "补偿" for e in rows(BODY + "\n维护补偿：环石×300")))
        self.assertFalse(any(e["kind"] == "延期" for e in rows("不会延迟开服。\n" + BODY)))
        generic = rows("详情见文中图片，稍后发布。")
        self.assertEqual([e["kind"] for e in generic], ["公告"])
        self.assertFalse(generic[0]["start"] or generic[0]["end"])

    def test_ordering_rollover_expiration_and_old_articles(self):
        self.feed.pages[SITE+"20261219/88877.html"] = article(
            SITE+"20261219/88877.html", TITLE.replace("1.10", "1.9"), BODY.replace("1.10", "1.9").replace("白露", "白雪"))
        self.sync()
        def visible(at):
            data = player.overview(self.kb, datetime.fromisoformat(at).replace(tzinfo=player.CN))
            return [e for e in data["events"] if e["key"] in data["home"]]
        self.assertTrue(all(e["version"] == "1.10" for e in visible("2026-12-22 10:10")))
        self.assertTrue(any(e["kind"] == "卡池" for e in visible("2027-01-08 05:58")))
        self.assertFalse(any(e["kind"] == "卡池" for e in visible("2027-01-08 05:59")))
        self.assertFalse(visible("2027-02-23 12:00"))

    def test_calendar_dates_and_multi_part_questions_keep_historical_evidence(self):
        self.load()
        for q in ("国服11月26日维护补偿多少环石？", "8月20日的不停服更新是几点到几点？",
                  "7月23日停服维护结束后怎么办？会延长吗？", "「淘方斯记」何时结束？都市闲趣能覆盖多少活力？"):
            self.assertFalse(self.engine.retrieve(q)["notice_answer"], q)
        for q, expected in (("国服 1.6 版本维护原定几点开始？", "265609"),
                            ("国服 1.6 版本延期补偿有多少？", "265658")):
            self.assertIn(expected, self.engine.answer(q, allow_web=False).citations[0]["url"])
