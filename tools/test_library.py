"""2.0 资料预演、恢复、播放器视图的离线行为及接口测试。"""

from contextlib import closing
from datetime import datetime
import json
import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core import player, transfer
from app.core.library import Library
from app.server.api import AppContext, TOKEN_HEADER, create_app
from tools.test_upgrade import TemporaryLibrary, SEED
from tools.release_seed import write_release_seed


def pack(name="cn-20261222.1", title="样本·初始攻击", answer="85", extra=None):
    fact = {"title": title, "answer": answer, "source_url": "https://news.example/source",
            "source_type": "official", "confidence": 1, **(extra or {})}
    return json.dumps({"format": transfer.FORMAT, "region": "国服", "edition": name, "facts": [fact]},
                      ensure_ascii=False).encode()


class PreviewCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.lib = Library(self.kb, self.config)
        self.addCleanup(self.lib.close)

    def test_import_cancel_commit_and_replay(self):
        state = self.lib.prepare("pack", raw=pack())
        self.assertEqual(state["summary"], {"added": 1})
        self.assertFalse(self.kb.get_fact(1))
        self.lib.cancel(state["token"])
        self.assertFalse(self.kb.get_fact(1))
        with self.assertRaises(ValueError):
            self.lib.apply(state["token"])
        state = self.lib.prepare("pack", raw=pack())
        with self.assertRaises(ValueError):
            self.lib.apply("wrong")
        self.lib.apply(state["token"])
        self.assertEqual(self.kb.get_fact(1)["source_type"], "community")
        self.assertTrue(self.lib.status()["review"])
        self.assertEqual(len(self.lib.backups.catalog()), 1)
        self.assertFalse(self.lib.prepare("pack", raw=pack())["token"])
        self.assertFalse(self.lib.status()["pending"])
        with self.assertRaises(ValueError):
            self.lib.prepare("pack", raw=pack(answer="90"))
        self.lib.review(1, "keep")
        self.assertFalse(self.lib.status()["review"])

    def test_manual_import_of_bundled_json_skips_schedules_and_reviews(self):
        updates = SEED.parent / "updates"
        for edition, added, skipped in [
            ("cn-20261221.1", 6, {"events": 15, "review": 6}),
            ("cn-20261222.1", 1, {"reviewed_documents": 6, "reviewed_facts": 4, "review": 1}),
        ]:
            raw = (updates / (edition + ".json")).read_bytes()
            state = self.lib.prepare("pack", raw=raw)
            notice = state["import_notice"]
            self.assertEqual(notice["skipped"], skipped)
            self.assertIn("只接收文档和事实", notice["message"])
            self.assertIn("排期 15 项" if "events" in skipped else "文档复核结论 6 项、事实复核结论 4 项",
                          notice["message"])
            self.assertEqual(self.lib.status()["pending"]["import_notice"], notice)
            self.assertEqual(state["summary"], {"added": added})
            self.assertFalse(state["errors"])
            self.lib.apply(state["token"])
            replay = self.lib.prepare("pack", raw=raw)
            self.assertFalse(replay["token"])
            self.assertEqual(replay["import_notice"], notice)
            self.assertEqual(replay["duplicates"], added)
        self.assertFalse(self.kb.get_meta("events"))
        self.assertFalse(self.kb.get_meta("data_edition"))
        self.assertFalse(player.timeline(self.kb))
        self.assertFalse(self.kb.latest_notice_date())
        self.assertEqual(len(self.lib.status()["document_review"]), 4)
        self.assertEqual(len(self.lib.status()["review"]), 3)

    def test_skipped_metadata_is_never_echoed_or_used_as_input(self):
        data = dict(json.loads(pack()), events={"title": "untrusted"}, reviewed_documents=[], reviewed_facts=[])
        state = self.lib.prepare("pack", raw=json.dumps(data).encode())
        self.assertEqual(state["import_notice"]["skipped"], {"events": None})
        self.assertIn("格式无效", state["import_notice"]["message"])
        self.assertNotIn("untrusted", json.dumps(state))
        self.lib.cancel(state["token"])
        data.update(events=[{}], reviewed_facts=["abc", "def"], facts=[])
        with self.assertRaisesRegex(ValueError, "没有可导入的文档或事实。已跳过排期 1 项、事实复核结论 2 项"):
            self.lib.prepare("pack", raw=json.dumps(data).encode())
        self.assertFalse(self.lib.status()["pending"])

    def test_conflict_and_isolation(self):
        self.kb.add_fact(title="样本·初始攻击", answer="75", source_type="manual")
        preview = self.lib.prepare("pack", raw=pack())
        self.assertEqual(preview["summary"]["conflict"], 1)
        self.lib.apply(preview["token"])
        self.assertEqual(self.kb.get_fact(1)["answer"], "75")
        with self.assertRaises(ValueError):
            self.lib.review(2, "keep")
        self.lib.review(2, "isolate")
        self.assertEqual(self.kb.get_fact(2)["status"], "revoked")
        self.assertEqual(self.kb.get_fact(1)["status"], "active")

    def test_bad_batch_stops_before_any_changes(self):
        invalid = json.loads(pack())
        invalid["facts"].append(dict(invalid["facts"][0], source_url="javascript:bad"))
        for bad in [b"[]", b"bad", b"{}", json.dumps(invalid).encode(), pack(extra={"source_url": "https://u:p@a.example/x"}),
                    pack(extra={"source_url": "https://wiki.biligame.com/yh/old"}), pack(extra={"version": "anything"})]:
            with self.assertRaises(ValueError):
                self.lib.prepare("pack", raw=bad)
            self.assertFalse(self.kb.get_fact(1))
            self.assertFalse(self.lib.status()["pending"])

    def test_reject_stale_after_write(self):
        for external in (False, True):
            state = self.lib.prepare("pack", raw=pack())
            if external:
                with closing(sqlite3.connect(self.kb.path)) as writer:
                    writer.execute("INSERT INTO meta(key,value) VALUES ('external','true')")
                    writer.commit()
            else:
                self.kb.add_fact(title="并发手写", answer="保留")
            with self.assertRaisesRegex(ValueError, "变动"):
                self.lib.apply(state["token"])
            self.assertEqual(self.kb.get_fact(1)["title"], "并发手写")
            self.assertFalse(self.lib.status()["pending"])

    def test_corrupt_snapshot_and_path_rejected(self):
        created = self.lib.backups.create()
        (self.lib.backups.root / (created["id"] + ".db")).write_bytes(b"bad")
        for key in ("../knowledge", created["id"]):
            with self.assertRaises(ValueError):
                self.lib.prepare("restore", snapshot=key)
        self.assertFalse(self.lib.status()["pending"])
        self.assertEqual(self.kb._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_backup_failure_refuses_apply(self):
        preview = self.lib.prepare("pack", raw=pack())
        with patch.object(self.lib.backups, "create", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.lib.apply(preview["token"])
        self.assertFalse(self.kb.get_fact(1))
        self.assertTrue(self.lib.status()["pending"])

    def test_restore_and_undo_preserve_fts_and_watch(self):
        self.kb.add_fact(title="旧资料", answer="往日角色资料")
        snap = self.lib.backups.create()
        self.kb.add_fact(title="独立笔记", answer="笔记内容")
        player.watch(self.kb, "妮夏", "add")
        preview = self.lib.prepare("restore", snapshot=snap["id"])
        self.assertEqual(preview["summary"], {"removed": 1})
        self.assertTrue(self.kb.search_facts("独立笔记"))
        result = self.lib.apply(preview["token"])
        self.assertFalse(self.kb.search_facts("独立笔记"))
        self.assertEqual(player.overview(self.kb)["watch"][0]["name"], "妮夏")
        undo = self.lib.prepare("restore", snapshot=result["backup"]["id"])
        self.lib.apply(undo["token"])
        self.assertEqual(self.kb.get_fact(2)["title"], "独立笔记")
        self.assertTrue(self.kb.search_facts("独立笔记"))

    def test_restore_survives_restart_without_silent_reupgrade(self):
        old = write_release_seed(SEED, self.folder / "old.json", base_only=True)
        self.lib.bootstrap(old)
        self.lib.bootstrap(SEED)
        state = self.lib.prepare("restore", snapshot=self.lib.backups.catalog()[0]["id"])
        self.lib.apply(state["token"])
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
            self.addCleanup(ctx.library.close)
            self.assertEqual(ctx.ensure_seed()["status"], "restored")
            self.assertEqual(self.kb.latest_notice_date(), "2026-12-09")
            redo = ctx.library.prepare("builtin")
            ctx.library.apply(redo["token"])
            self.assertEqual(self.kb.latest_notice_date(), "2026-12-17")

    def test_half_failed_upgrade_leaves_old_rows(self):
        self.kb.add_fact(title="用户内容", answer="测试")
        def fail(work, *args):
            work.add_fact(title="未完成", answer="需丢弃")
            return {"failed": 1}
        report = self.lib.bootstrap(self.release, loader=fail)
        self.assertEqual(report["failed"], 1)
        self.assertFalse(self.kb.get_fact(2))
        self.assertFalse(self.lib.backups.catalog())

    def test_explicit_revocation_survives_builtin_reload(self):
        self.load()
        idx = self.kb._conn.execute(
            "SELECT id FROM usable_facts WHERE status='active' AND title='残虹卡池时间与同期返场角色'"
        ).fetchone()[0]
        self.lib.review(idx, "isolate")
        self.load()
        self.assertEqual(self.kb.get_fact(idx)["status"], "revoked")
        self.assertEqual(self.kb.stats()["facts"], 269)

    def test_duplicate_official_article_has_alternate_link(self):
        self.load()
        item = next(e for e in player.timeline(self.kb) if e["kind"] == "延期")
        self.assertIn("265659", item["aliases"][0])
        self.assertIn("265658", item["url"])
        self.assertIn("265609", item["related"]["url"])


class TransferCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.kb.add_fact("资料·初始攻击", "88", topic="私人搜索", tags="私人标签",
                         source_url="https://news.example/01", source_type="official", version="1.6")
        self.kb.upsert_document("https://news.example/02", "更新", "origin", source_type="official",
                                published_at="2026-12-17", meta={"note": "私人批注"}, chunks=["片段一", "片段二"])
        self.target = type(self.kb)(self.folder / "second.db")
        self.addCleanup(self.target.close)
        self.receiver = Library(self.target, self.config)
        self.addCleanup(self.receiver.close)

    def selection(self):
        return [dict(kind=k, id=1, key=transfer.export_key(k, dict(row))) for k, row in
                (("fact", self.kb.get_fact(1)), ("document", self.kb.get_document(1)))]

    def test_explicit_selection_round_trip(self):
        selected = self.selection()
        pack = transfer.export_pack(self.kb, selected)
        self.assertEqual(pack, transfer.export_pack(self.kb, selected[::-1] + selected))
        raw = json.dumps(pack, ensure_ascii=False).encode()
        self.assertNotIn("私人".encode(), raw)
        self.assertNotIn("source_type", pack["facts"][0])
        preview = self.receiver.prepare("pack", raw=raw)
        self.assertNotIn("import_notice", preview)
        self.assertEqual(preview["summary"], {"added": 2})
        self.assertEqual(self.target.stats()["facts"], 0)
        self.receiver.apply(preview["token"])
        self.assertEqual(self.target.get_fact(1)["source_type"], "community")
        self.assertEqual(self.target.get_document(1)["source_type"], "community")
        self.assertEqual(self.target.stats()["chunks"], 2)
        self.assertEqual(len(self.receiver.status()["review"]), 1)
        self.assertEqual(len(self.receiver.status()["document_review"]), 1)
        self.assertFalse(self.receiver.prepare("pack", raw=raw)["token"])

    def test_stale_or_unexportable_selection_is_rejected(self):
        selected = self.selection()
        self.kb.update_fact(1, answer="90")
        for items in (selected, [], [{"kind": "fact", "id": True, "key": "x"}], selected * 1501):
            with self.assertRaises(ValueError):
                transfer.export_pack(self.kb, items)
        row = dict(self.kb.get_fact(1))
        for patch_data in (dict(status="revoked"), dict(status="conflict"), dict(source_url="file:///notes"),
                           dict(source_url="https://news.example/01?q=private"), dict(source_url="")):
            self.assertFalse(transfer.export_key("fact", {**row, **patch_data}))

    def test_package_cannot_mask_official_update(self):
        item = transfer.export_pack(self.kb, self.selection()[1:])
        raw = json.dumps(item).encode()
        self.receiver.apply(self.receiver.prepare("pack", raw=raw)["token"])
        self.target.upsert_document("https://news.example/02", "正式公告", "fresh", source_type="official",
                                    meta={"seeded": True}, chunks=["已更新"])
        doc = self.target.get_document(1)
        self.assertEqual((doc["title"], doc["source_type"]), ("正式公告", "official"))
        held = self.receiver.prepare("pack", raw=raw)
        self.assertFalse(held["token"])
        self.assertEqual(held["summary"], {"held": 1})

    def test_authenticated_selection_and_archive_minimization(self):
        self.kb.add_fact("记录二", "注解", topic="私人搜索", source_url="https://news.example/01?q=私人#token")
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with closing(TestClient(create_app(ctx), base_url="http://localhost")) as client:
            route = "/api/library/export"
            self.assertEqual(client.post(route, json={}).status_code, 403)
            client.headers[TOKEN_HEADER] = ctx.token
            facts = client.get("/api/kb/facts").json()["items"]
            one = next(r for r in facts if r["id"] == 1)
            valid = [{"kind": "fact", "id": 1, "key": one["export_key"]}]
            data = client.post(route, json={"selected": valid}).json()
            self.assertEqual(len(data["facts"]), 1)
            self.assertFalse(data["documents"])
            self.assertEqual(client.post(route, json={"selected": []}).status_code, 409)
            archive = client.get("/api/kb/export").json()
            self.assertNotIn("私人", json.dumps(archive, ensure_ascii=False))
            self.assertNotIn("#token", json.dumps(archive))

    def test_switch_build_format_preserves_actual_history(self):
        lib = Library(self.target, self.config)
        self.addCleanup(lib.close)
        lib.bootstrap(SEED)
        old = lib.status()["changes"]
        lib.bootstrap(self.release)
        self.assertEqual(lib.status()["changes"], old)
        self.assertEqual(self.target.stats()["facts"], 270)


class PlayerCases(TemporaryLibrary):
    def setUp(self):
        super().setUp()
        self.load()

    def test_real_fields_with_sources(self):
        data = player.overview(self.kb)
        self.assertEqual(len(data["roles"]), 19)
        self.assertEqual(data["roles"]["薄荷"]["初始攻击"][0]["value"], "75")
        self.assertEqual(data["roles"]["薄荷"]["初始攻击"][0]["method"], "html_fields")
        self.assertEqual(data["arcs"]["e8=Q#"].keys(), {"研募途径"})
        self.assertIn("1阶效果", data["arcs"]["不屈之绵"])
        self.assertNotIn("1阶效果", data["arcs"]["错误的门"])

    def test_expiry_boundary_is_beijing_time(self):
        def state(day, hour, minute):
            t = datetime(2027, 1, day, hour, minute, tzinfo=player.CN)
            return next(e for e in player.timeline(self.kb, t) if "妮夏" in e["subjects"])["state"]
        self.assertEqual(state(7, 5, 58), "公告时段内")
        self.assertEqual(state(7, 5, 59), "已截止")
        self.assertEqual(state(8, 0, 0), "已截止")
        self.assertTrue(any(e["state"] == "已修订" for e in player.timeline(self.kb)))

    def test_bookmark_new_fact_seen_and_remove(self):
        old = player.watch(self.kb, "薄荷", "add")
        self.assertEqual(old["unread"], 0)
        self.kb.add_fact(title="薄荷·所属", answer="本地测试资料", source_type="manual")
        result = player.overview(self.kb)
        self.assertEqual(result["unread"], 1)
        with self.assertRaises(ValueError):
            player.watch(self.kb, "薄荷", "seen", old["watch"][0]["fingerprint"])
        self.assertEqual(player.watch(self.kb, "薄荷", "seen", result["watch"][0]["fingerprint"])["unread"], 0)
        self.assertFalse(player.watch(self.kb, "薄荷", "remove")["watch"])

    def test_stale_event_disappears_with_source_change(self):
        row = next(r for r in player.timeline(self.kb) if "妮夏" in r["subjects"])
        self.kb.upsert_document(row["url"], "更新公告", "new-content", source_type="official",
                                chunks=["已经替换为新正文"])
        self.assertFalse(any(e["key"] == row["key"] for e in player.timeline(self.kb)))

    def test_authed_routes_and_scoped_export(self):
        with patch("app.server.api.KnowledgeBase", return_value=self.kb), patch(
                "app.server.api.Config", return_value=self.config):
            ctx = AppContext()
        self.addCleanup(ctx.library.close)
        with closing(TestClient(create_app(ctx), base_url="http://localhost")) as client:
            for path in ["/api/player", "/api/library"]:
                self.assertEqual(client.get(path).status_code, 403)
            self.assertEqual(client.post("/api/library/import", content=pack()).status_code, 403)
            client.headers[TOKEN_HEADER] = ctx.token
            self.assertEqual(len(client.get("/api/player").json()["roles"]), 19)
            preview = client.post("/api/library/import", content=pack()).json()
            self.assertEqual(client.post("/api/library/commit", json={"token": preview["token"]}).status_code, 200)
            self.assertEqual(client.post("/api/library/commit", json={"token": preview["token"]}).status_code, 409)
            result = client.get("/api/kb/export").json()
            self.assertEqual(len(result["facts"]), 271)
            self.assertIn("chunks", result["documents"][0])
            self.assertNotIn("db_path", result["stats"])
            self.assertNotIn("config", result)
            self.assertEqual(client.post("/api/library/import", content=b"X" * (transfer.MAX_BYTES + 1)).status_code, 413)
            self.assertEqual(client.post("/api/library/preview", json={"mode": "sources", "source_ids": []}).status_code, 409)
