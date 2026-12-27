"""资料更新预演、变更清单和可回滚提交。联网和解析都在主库写锁之外完成。"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from contextlib import closing, nullcontext

from . import curation, decisions, editions, freshness, ingest, official_sync, paths, provenance, snapshots, transfer
from .fetch import build_fetcher
from .llm import build_llm, configured
from .secrets import scrub
from .sources import get_sources
from . import store
from .store import KnowledgeBase

LOGGER = logging.getLogger(__name__)


def counts(kb: KnowledgeBase) -> dict:
    info = kb.stats()
    return {k: info[k] for k in ("documents", "chunks", "facts", "conflicts", "superseded")}


def records(kb: KnowledgeBase) -> dict:
    with kb._lock:
        facts = {("fact", r[0]): tuple(r[1:]) for r in kb._conn.execute(
            """SELECT id,title,status,source_url,answer,version,effective_from,date_kind,confidence,tags
               FROM usable_facts""")}
        docs = {("document", r[0]): tuple(r[1:]) for r in kb._conn.execute(
            """SELECT id,title,status,url,content_hash,'',published_at,'published'
               FROM usable_documents""")}
        extras = json.loads(kb.get_meta("notice_supplements", "{}"))
        periods = {("schedule", (url, e["title"])): (
            e["title"], "active", extra["url"], e["text"], e["version"], e["start"], e["end"])
            for url, extra in extras.items() for e in extra["items"]}
        links = {("fact_link", (r[0], r[1], r[2])): (
            "交叉依据 · " + r[3], "active", r[1], r[4], "", "", "")
            for r in kb._conn.execute("""SELECT l.fact_id,l.source_url,l.reading,f.title,l.publisher
                                        FROM fact_links l JOIN usable_facts f ON f.id=l.fact_id""")}
        return {**facts, **docs, **periods, **links}


def delta(before: dict, after: dict, report: dict) -> list[dict]:
    result = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if a == b:
            continue
        row = b or a
        if not b:
            action = "removed"
        elif b[1] in ("conflict", "superseded", "revoked"):
            action = b[1]
        elif not a:
            action = "added"
        elif a[:4] == b[:4]:
            action = "metadata"
        else:
            action = "replaced"
        def describe(value):
            if not value:
                return ""
            if key[0] == "schedule":
                return f"{value[0]} · {value[5]} 至 {value[6]}"
            if key[0] == "fact":
                text = f"{value[3][:240]} · 参考分 {value[7]:g} · {value[8]}"
            elif key[0] == "fact_link":
                text = value[3]
            else:
                text = value[0]
            return " · ".join(filter(None, (value[4], value[5], text)))
        result.append(dict(kind=key[0], id=key[1], title=row[0], action=action,
                           url=row[2], old_url=a[2] if a else "", before=describe(a), after=describe(b)))
    for item in report.get("skipped", []) if isinstance(report.get("skipped"), list) else []:
        result.append(dict(action="held", title=item["title"], url=item["url"], after=item["reason"]))
    for idx in report.get("repairs", {}).get("held", []):
        row = after.get(("fact", idx))
        if row:
            result.append(dict(kind="fact", id=idx, action="held", title=row[0], url=row[2],
                               after="涉及多个版本或截止日期，暂不自动补字段"))
    return result


def health(kb: KnowledgeBase) -> list[dict]:
    rows = []
    for src in get_sources(include_disabled=True):
        obs = json.loads(kb.get_meta("source_health:" + src["id"], "{}"))
        if src.get("paused_reason") or not src.get("enabled"):
            obs["state"] = "paused"
        rows.append(dict(id=src["id"], name=src["name"], url=src["url"], type=src["source_type"],
                         note=src.get("paused_reason") or src.get("note", ""), **obs))
    return rows


def document_queue(kb: KnowledgeBase) -> list[dict]:
    result = []
    for doc in kb._conn.execute(
            "SELECT id,title,url,content_hash,meta FROM usable_documents WHERE status='active' ORDER BY id DESC"):
        meta = json.loads(doc["meta"] or "{}")
        if meta.get("summary_origin") != "ai" and meta.get("connector") != "local_pack":
            continue
        if kb.get_meta(editions.document_decision(doc["url"], doc["content_hash"])):
            continue
        texts = [c["text"] for c in kb.list_chunks(doc["id"])]
        result.append(dict(id=doc["id"], title=doc["title"], url=doc["url"], digest=doc["content_hash"],
                           reason="AI 摘要" if meta.get("summary_origin") == "ai" else "本地增量",
                           answer="\n\n".join(texts), kind="document"))
    return result


def inspect(kb: KnowledgeBase) -> dict:
    with kb._lock:
        items = []
        for row in kb._conn.execute(
                """SELECT id,title,answer,source_url,status,version,tags,extraction
                   FROM usable_facts WHERE status IN ('active','conflict') ORDER BY status DESC,id DESC"""):
            item = dict(row)
            item["digest"] = editions.identity(item)
            item["url"] = item.pop("source_url")
            if item["digest"] in decisions.HOLD_DATE and "本地已核对" not in item["tags"]:
                item["reason"] = "涉及多版本或截止日，核对后仍保留空的生效日"
            elif item["status"] != "conflict" and "待复核" not in item["tags"]:
                continue
            items.append(item)
            if item["status"] == "conflict":
                item["other"] = [dict(row) for row in kb._conn.execute(
                    """SELECT id,title,answer,source_url AS url,status,version
                       FROM usable_facts WHERE title=? AND id<>? AND status='active' LIMIT 5""",
                    (item["title"], item["id"]))]
        return {"stats": counts(kb), "edition": kb.get_meta("data_edition") or "早期资料库",
                "notice_date": kb.latest_notice_date(), "review": items,
                "document_review": document_queue(kb),
                "health": health(kb), "changes": json.loads(kb.get_meta("library_history", "[]")),
                "paused_seed": bool(kb.get_meta("hold_seed")),
                "packs": [r[0].split(":", 1)[1] for r in kb._conn.execute(
                    "SELECT key FROM meta WHERE key LIKE 'local_pack:%' ORDER BY key DESC")]}


def log_change(kb: KnowledgeBase, state: dict, backup: str = "") -> None:
    history = json.loads(kb.get_meta("library_history", "[]"))
    entry = {k: state.get(k) for k in ("label", "before", "merged", "after", "edition", "network", "model_pages",
                                      "duplicates", "errors", "summary", "restore_changes")}
    items = state.get("items", [])
    by_document = {}
    for item in items:
        if item.get("kind") == "document":
            action = item["action"]
            by_document[action] = by_document.get(action, 0) + 1
    entry.update(at=snapshots.now(), backup=backup, items=items[:500], documents=by_document, total=len(items))
    kb.set_meta("library_history", json.dumps([entry, *history[:11]], ensure_ascii=False))


class Library:
    """每个窗口共享一个可预览的工作副本，确认令牌只对应一次预演。"""

    def __init__(self, kb: KnowledgeBase, config):
        self.kb, self.config = kb, config
        self.backups = snapshots.Snapshots(kb)
        self._lock = threading.RLock()
        self._preparing = threading.Lock()
        self._pending = None
        self._last_probe = 0.0
        self._last_sync = 0.0
        self._syncing = False
        self._sync_cancel = threading.Event()
        self._sync_thread = None
        self._closed = False

    def _discard(self):
        if self._pending is not None:
            self._pending[0].close()
            self._pending = None

    def close(self, wait: float = 5.0) -> bool:
        with self._lock:
            self._closed = True
            self.cancel_official()
            self._discard()
            worker = self._sync_thread
        # 同步线程退出前也要获取 _lock，不能持锁等待它。
        if worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=max(0.0, wait))
        return not worker or not worker.is_alive()

    def cancel(self, token: str):
        with self._lock:
            self._check(token)
            self._discard()

    def _check(self, token: str):
        if not self._pending or token != self._pending[2]["token"]:
            raise ValueError("预览已失效，请重新检查")

    def status(self) -> dict:
        with self._lock:
            pending = self._pending[2] if self._pending else None
            return {**inspect(self.kb), "snapshots": self.backups.catalog(), "pending": pending,
                    "retention": {"count": snapshots.AUTO_KEEP, "bytes": snapshots.AUTO_BYTES},
                    "checking": self._preparing.locked()}

    def delete_snapshot(self, key: str) -> dict:
        with self._lock:
            if self._preparing.locked() or (self._pending and self._pending[2]["snapshot"] == key):
                raise ValueError("这份快照正在预览，请先结束预览")
            return self.backups.delete(key)

    def update_blocked(self) -> bool:
        return self._closed or self._pending is not None or self._preparing.locked()

    def has_proposal(self) -> bool:
        return self._pending is not None

    def before_update(self) -> None:
        with self._lock:
            if self._pending or self._preparing.locked():
                raise ValueError("请完成资料预览后再执行主题更新")
            if self.kb.stats()["documents"] or self.kb.stats()["facts"]:
                self.backups.create("主题更新前", automatic=True)

    def official_status(self) -> dict:
        """分开记录最近一次尝试和最近一次成功，断网不能冒充没有新公告。"""
        result = freshness.read_result(self.kb)
        auto = self.config.section("auto_update")
        return {**result, "enabled": bool(auto.get("official_sync")), "running": self._syncing,
                "hours": auto.get("official_hours", 6), "preview": bool(auto.get("official_watch")),
                "blocked": self.has_proposal()}

    def start_official(self, *, scheduled: bool = False) -> dict:
        """HTTP 请求只负责排队。抓取在后台进行，与资料预演共用一把互斥锁。"""
        with self._lock:
            if self._closed or self._pending:
                raise ValueError("请先在资料维护中确认或取消已有预览")
            status = self.official_status()
            if self._syncing:
                return status
            if status["preview"] and not scheduled:
                raise ValueError("当前为仅预览模式，请到资料维护中检查公告")
            if scheduled:
                if not status["enabled"]:
                    return status
                interval = max(1, float(status["hours"])) * 3600
                if status.get("state") in ("failed", "partial"):
                    interval = min(interval, 1800)
                last = max(float(status.get("checked_at", 0)), self._last_sync)
                if 0 <= time.time() - last < interval:
                    return status
            if not self._preparing.acquire(blocking=False):
                raise ValueError("正在检查其他资料，请稍后再试")
            self._syncing = True
            self._last_sync = time.time()
            self._sync_cancel.clear()
            self._sync_thread = threading.Thread(
                target=self._sync_official, name="nte-official", daemon=True)
            try:
                self._sync_thread.start()
            except Exception:
                self._syncing = False
                self._preparing.release()
                raise
            return {**status, "running": True}

    def cancel_official(self):
        self._sync_cancel.set()
        self._last_sync = 0.0

    def _sync_official(self):
        def cancelled():
            return self._closed or self._sync_cancel.is_set()

        def result(state, message, *, new=0, revised=0, report=None, schedules=0):
            metrics = report or {}
            now = time.time()
            previous = self.official_status()
            return json.dumps(dict(state=state, message=message, checked_at=now, added=new,
                                   revised=revised, pages=metrics.get("pages", 0), schedules=schedules,
                                   requests=metrics.get("requests", 0), rechecked=metrics.get("rechecked", 0),
                                   reused=metrics.get("reused", 0),
                                   success_at=now if state == "ok" else previous.get("success_at", 0)),
                              ensure_ascii=False)

        work = None
        try:
            with self._lock, self.kb._lock:
                if cancelled():
                    return
                known = official_sync.index(self.kb)
            with closing(build_fetcher(self.config, timeout=12, cancel_event=self._sync_cancel)) as fetcher:
                fetched = official_sync.scan(known, self.config, fetcher, cancelled)
            with self._lock, self.kb._lock:
                if cancelled():
                    return
                stamp = snapshots.stamp(self.kb)
                before = counts(self.kb)
                original = records(self.kb)
                work = snapshots.clone(self.kb)
            report = official_sync.merge(work, self.config, fetched)
            items = delta(original, records(work), report)
            changes = self._state(work, "自动跟进国服公告", before, items, report, True)
            docs = [r for r in items if r["kind"] == "document"]
            added = sum(i["action"] == "added" for i in docs)
            revised = len(docs) - added
            schedules = sum(i["kind"] == "schedule" for i in items)
            state = freshness.outcome(report)
            parts = [f"新增 {added} 篇，修订 {revised} 篇"] if docs else []
            if schedules:
                parts.append(f"更新 {schedules} 条活动排期")
            message = "，".join(parts) or "本次检查未发现新公告"
            if state == "partial":
                message = (message + "。部分公告未能读取" if items else "部分公告未能读取，沿用本机资料")
            elif state == "failed":
                message = "未能读取官网，沿用本机资料"
            with self._lock, self.kb._lock:
                if cancelled():
                    return
                if snapshots.stamp(self.kb) != stamp:
                    raise ValueError("检查期间资料库有改动")
                target = work if items else self.kb
                if not items:
                    target.set_meta(official_sync.REVIEW_ROUNDS, work.get_meta(official_sync.REVIEW_ROUNDS, "{}"))
                for key, metrics in report["health"].items():
                    target.set_meta("source_health:" + key, json.dumps(metrics, ensure_ascii=False))
                target.set_meta("official_sync_result",
                                result(state, message, new=added, revised=revised, report=report, schedules=schedules))
                if items:
                    snapshots.validate(work._conn)
                    backup = self.backups.create("跟进国服公告前", automatic=True)["id"]
                    log_change(work, changes, backup)
                    snapshots.replace(self.kb, work)
        except Exception as exc:
            if not cancelled():
                LOGGER.warning("官网同步未完成：%s", scrub(str(exc))[:180])
                with self._lock:
                    if not cancelled():
                        message = "同步未完成，已保留本机资料"
                        if isinstance(exc, ValueError) and str(exc) == "检查期间资料库有改动":
                            message = "其他资料刚刚发生变化，已保留本机资料，请稍后重试"
                        self.kb.set_meta("official_sync_result", result("failed", message))
        finally:
            if work:
                work.close()
            with self._lock:
                self._syncing = False
                self._preparing.release()

    def periodic(self, hours: float) -> None:
        if self._pending or self._closed or self._preparing.locked():
            return
        if self.config.get("auto_update", "official_sync", False):
            self.start_official(scheduled=True)
            return
        if not self.config.get("auto_update", "official_watch", False):
            return
        instant = time.time()
        last = max(self._last_probe, float(self.kb.get_meta("last_official_probe", "0") or 0))
        if instant - last < max(hours, 1) * 3600:
            return
        self._last_probe = instant
        self.prepare("official", scheduled=True)

    def bootstrap(self, seed, loader=ingest.load_seed) -> dict:
        """开机自动补内置资料。失败保留旧库，已恢复的旧快照等待用户主动升级。"""
        with self._lock, self.kb._lock, closing(snapshots.clone(self.kb)) as working:
            before = counts(self.kb)
            original = records(self.kb)
            report = loader(working, self.config, seed)
            if report.get("failed") or report.get("skipped"):
                return report
            changes = delta(original, records(working), report)
            state = self._state(working, "内置资料更新", before, changes, report, False)
            backup = self.backups.create("内置资料升级前", automatic=True)["id"] if original else ""
            # 同一资料在源码树与便携包中的文件指纹不同。空重放不挤掉上次实际合并记录。
            if (not original or any(i["action"] != "held" for i in changes)
                    or working.get_meta("data_edition") != self.kb.get_meta("data_edition")
                    or working.get_meta("events") != self.kb.get_meta("events")):
                log_change(working, state, backup)
            working.set_meta("hold_seed", "")
            snapshots.replace(self.kb, working)
            return report

    @staticmethod
    def _state(working, label, before, items, report, network):
        totals = {}
        for item in items:
            totals[item["action"]] = totals.get(item["action"], 0) + 1
        return dict(token=secrets.token_urlsafe(18), label=label, before=before, after=counts(working),
                    merged=report.get("merged"),
                    edition=report.get("edition") or working.get_meta("data_edition"),
                    items=items, summary=totals, duplicates=report.get("duplicates", 0),
                    errors=report.get("errors", [])[:20], network=network,
                    model_pages=report.get("model_pages", 0), health=report.get("health", {}))

    def _scan(self, work, mode, selected, per_source, use_model):
        if mode == "official":
            with closing(build_fetcher(self.config, timeout=12)) as fetcher:
                fetched = official_sync.scan(official_sync.index(work), self.config, fetcher, lambda: self._closed)
            return official_sync.merge(work, self.config, fetched)
        choices = selected
        sources = {s["id"] for s in get_sources() if not s.get("paused_reason")}
        if (not isinstance(choices, list) or not choices or len(choices) > len(sources)
                or not all(isinstance(x, str) and x in sources for x in choices)):
            raise ValueError("请选择可用的内置来源")
        if type(per_source) is not int or not 1 <= per_source <= 24:
            raise ValueError("单个来源每次检查 1 至 24 页")
        if use_model is True and not configured(self.config):
            raise ValueError("请先配置模型，或关闭本次模型提炼")
        with (
            closing(build_fetcher(self.config)) as fetcher,
            (closing(build_llm(self.config)) if use_model is True else nullcontext()) as llm,
        ):
            return ingest.ingest_sources(work, self.config, fetcher, llm=llm, source_ids=choices,
                                         per_source_limit=per_source)

    def prepare(self, mode: str, *, raw: bytes = b"", snapshot: str = "", selected=None, per_source=4,
                use_model=False, scheduled=False, seed=None) -> dict:
        if not self._preparing.acquire(blocking=False):
            raise ValueError("正在预演另一批资料，请稍后再试")
        work = None
        try:
            labels = {"builtin": "内置资料", "pack": "本地增量", "restore": "恢复快照",
                      "official": "官网公告增量", "sources": "指定来源"}
            if mode not in labels:
                raise ValueError("不支持的操作")
            with self._lock, self.kb._lock:
                if self._closed or self._pending:
                    raise ValueError("请先确认或取消上一次预览")
                before = counts(self.kb)
                original = records(self.kb)
                stamp = snapshots.stamp(self.kb)
                work = self.backups.load(snapshot) if mode == "restore" else snapshots.clone(self.kb)
            report = {}
            if mode == "builtin":
                report = ingest.load_seed(work, self.config, seed or paths.seed_kb_path())
                if report.get("skipped") or report.get("failed"):
                    raise ValueError("内置资料有条目未能完整读取，预演已取消")
                work.set_meta("hold_seed", "")
            elif mode == "restore":
                # 恢复后重启仍能保留旧快照。新的内置版本将再次提示/更新。
                packaged = ingest.seed_fingerprint(seed or paths.seed_kb_path())
                work.set_meta("hold_seed", packaged if packaged != work.get_meta("seed_fingerprint") else "")
                work.set_meta("library_history", self.kb.get_meta("library_history", "[]"))
            elif mode == "pack":
                report = transfer.import_pack(work, raw)
            else:
                report = self._scan(work, mode, selected, per_source, use_model)
            snapshots.validate(work._conn)
            items = delta(original, records(work), report)
            state = self._state(work, labels[mode], before, items, report, mode in ("official", "sources"))
            if mode == "restore":
                state["restore_changes"] = snapshots.restore_changes(self.kb, work)
            if report.get("import_notice"):
                state["import_notice"] = report["import_notice"]
            state["mode"] = mode
            state["scheduled"] = bool(scheduled)
            state["snapshot"] = snapshot
            with self._lock, self.kb._lock:
                if self._closed or snapshots.stamp(self.kb) != stamp:
                    raise ValueError("检查期间资料库发生变化，未覆盖现有资料，请重新检查")
                # 成功或失败的检查时间均保留，取消预览不会修改玩家资料。
                if state["network"]:
                    for name, meta in state["health"].items():
                        for target in (self.kb, work):
                            target.set_meta("source_health:" + name, json.dumps(meta, ensure_ascii=False))
                    if mode == "official":
                        self.kb.set_meta(official_sync.REVIEW_ROUNDS, work.get_meta(official_sync.REVIEW_ROUNDS, "{}"))
                        state.update({key: report.get(key, 0) for key in ("requests", "pages", "rechecked", "reused")})
                        self._last_probe = time.time()
                        freshness.record_preview(self.kb, work, report, bool(items), self._last_probe)
                        for target in (self.kb, work):
                            target.set_meta("last_official_probe", str(self._last_probe))
                if mode == "pack" and not any(i["action"] != "held" for i in items):
                    state["token"] = ""
                    return state
                if not items and mode not in ("restore", "builtin"):
                    state["token"] = ""
                    return state
                unchanged = self.kb.get_meta("seed_fingerprint") == work.get_meta("seed_fingerprint")
                if mode == "builtin" and unchanged and not self.kb.get_meta("hold_seed") and not any(
                        i["action"] != "held" for i in items):
                    state["token"] = ""
                    return state
                self._pending = (work, snapshots.stamp(self.kb), state)
                work = None
                return state
        finally:
            if work:
                work.close()
            self._preparing.release()

    def apply(self, token: str) -> dict:
        with self._lock, self.kb._lock:
            self._check(token)
            work, stamp, state = self._pending
            if snapshots.stamp(self.kb) != stamp:
                self._discard()
                raise ValueError("预览后资料库已有变动，已保留新内容，请重新预演")
            snapshots.validate(work._conn)
            backup = self.backups.create(state["label"] + "前", automatic=True)
            log_change(work, state, backup["id"])
            if state["mode"] == "builtin":
                work.set_meta("seed_report", json.dumps({"edition": state["edition"]}))
            try:
                snapshots.replace(self.kb, work)
            finally:
                self._discard()
            return {"ok": True, "backup": backup, "after": counts(self.kb)}

    def review_doc(self, idx: int, decision: str, expected: str) -> dict:
        with self._lock, self.kb._lock:
            if self._preparing.locked() or self._pending:
                raise ValueError("请先完成资料预览")
            doc = next((d for d in document_queue(self.kb) if d["id"] == idx), None)
            if not doc or decision not in ("keep", "isolate") or doc["digest"] != expected:
                raise ValueError("文档已经变化或无需复核，请刷新后重试")
            backup = self.backups.create("文档复核前", automatic=True)
            if decision == "keep":
                self.kb.set_meta(editions.document_decision(doc["url"], expected), snapshots.now())
            else:
                with self.kb._conn as db:
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                               ("isolated:" + editions.document_decision(doc["url"], expected), "1"))
                    now = store._now()
                    self.kb._retire_document(doc["url"], status="revoked")
                    db.execute("UPDATE documents SET status='revoked',updated_at=? WHERE id=?", (now, idx))
                    db.execute("UPDATE chunks SET status='revoked',updated_at=? WHERE doc_id=?", (now, idx))
            return {"ok": True, "backup": backup}

    def review(self, idx: int, decision: str, expected: str = "") -> dict:
        with self._lock, self.kb._lock:
            if self._preparing.locked() or self._pending:
                raise ValueError("请先完成资料预览")
            row = self.kb.get_fact(idx)
            if (not row or decision not in ("keep", "isolate")
                    or (expected and editions.identity(row) != expected)
                    or row["status"] not in ("active", "conflict")
                    or curation.source_paused(row["source_url"], row["tags"])
                    or curation.revoked_fact(row["source_url"], row["title"])):
                raise ValueError("无法处理这条资料")
            if decision == "keep" and row["status"] == "conflict":
                others = self.kb._conn.execute("""SELECT * FROM usable_facts WHERE id<>? AND title=?
                                                  AND status IN ('active','conflict')""", (idx, row["title"]))
                if any(provenance.comparable(row, dict(r)) and r["answer"] != row["answer"] for r in others):
                    raise ValueError("请先核对并停用同条件下不再采纳的记录")
            if (decision == "keep" and "待复核" not in row["tags"] and row["status"] != "conflict"
                    and (editions.identity(row) not in decisions.HOLD_DATE or "本地已核对" in row["tags"])):
                raise ValueError("此条资料无需复核")
            backup = self.backups.create("人工复核前", automatic=True)
            if decision == "isolate":
                self.kb.update_fact(idx, status="revoked")
                self.kb.set_meta("isolated:" + editions.identity(row), "1")
            else:
                tags = row["tags"].replace("待复核", "本地已核对")
                self.kb.update_fact(idx, tags=tags if "本地已核对" in tags else tags + " | 本地已核对",
                                    status="active")
            return {"ok": True, "backup": backup}
