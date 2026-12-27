"""应用运行时的国服公告同步。固定官网、有限抓取、正文入库，不触发搜索、模型或第三方源。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import NamedTuple
from urllib.parse import urlsplit

from . import curation, ingest, notice_cards, provenance, quality, secrets, sources, versioning

CHANNELS = ("official_broad", "official_news")
DETAIL_LIMIT = 8
RECHECK_LIMIT = 3
REVIEW_ROUNDS = "official_detail_rounds"
_FOOTER = re.compile(r"(?m)^\s*(?:《异环》项目组\s*$|《异环》是Hotta Studio|已阅读并同意\s*《完美世界)")
_HEADER = re.compile(r"^(?:异环>情报速递>[^\n]*\n)?(?:20\d\d[./-]\d\d[./-]\d\d\s*\n)?")
_REJECTED = re.compile(r"验证以继续|请完成安全验证|访问过于频繁|访问被拒绝|页面不存在|系统繁忙请稍后|captcha", re.I)


class _Reference(NamedTuple):
    url: str
    digest: str
    kind: str
    last_round: int


def _rounds(kb):
    # 一轮可能短于一秒，也可能遇到系统时钟回拨。只需要记录最近核对的先后顺序。
    try:
        data = json.loads(kb.get_meta(REVIEW_ROUNDS, "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if type(v) is int and v > 0}


def index(kb):
    rounds = _rounds(kb)
    # 旧摘要、手动编辑、用户隔离过的页面和独立抓取的完整文档都不由后台改写。
    entries = {}
    for row in kb._conn.execute(
            """SELECT url,meta,status,source_type,title,content_hash
               FROM documents WHERE url LIKE 'https://yh.wanmei.com/%'"""):
        meta = json.loads(row["meta"] or "{}")
        if meta.get("connector") == "local_pack":
            continue
        managed = (row["status"] == "active" and row["source_type"] == "official"
                   and meta.get("connector") == "official_sync")
        key = provenance.article_key(row["url"])
        if managed:
            entries.setdefault(key, _Reference(row["url"], row["content_hash"], "body", rounds.get(key, 0)))
        else:
            entries[key] = ""
        if mirror := provenance.notice_mirror(row["url"], row["title"], opposite=True):
            entries[mirror] = ""
        for alias in meta.get("alternate_urls") or ():
            if isinstance(alias, str) and notice_cards.ARTICLE.fullmatch(alias):
                # 仅对内置更新公告明确给出的同稿入口补排期，绝不替换摘要正文。
                supplement = (meta.get("seeded") and meta.get("summary_origin")
                              and row["source_type"] == "official" and row["status"] == "active"
                              and "更新公告" in row["title"] and not curation.paused_reason(row["url"])
                              and versioning.notice_date("", alias) == versioning.notice_date("", row["url"]))
                key = provenance.article_key(alias)
                ref = _Reference(row["url"], row["content_hash"], "summary", rounds.get(key, 0)) if supplement else ""
                entries.setdefault(key, ref)
    return entries


def _supplement(kb, config, reference, url, published, title, body):
    """以原摘要指纹为锚，只补同一公告中已收录排期之外的活动。"""
    parent, digest = reference.url, reference.digest
    raw = json.loads(kb.get_meta("events", "[]"))
    linked = [e for e in raw if e["source_url"] == parent and e["content_hash"] == digest]
    version = versioning.extract_version(title)
    if not version or not any(e["version"] == version for e in linked):
        return "官网正文与内置摘要的版本不符，已保留本机资料"
    verdict = quality.validate_page(
        title, body, min_chars=int(config.get("quality", "min_page_chars", 150) or 150),
        min_density=float(config.get("quality", "min_info_density", 0.35) or 0.35))
    if not verdict.ok:
        return verdict.reason
    rows = notice_cards.extract(dict(url=url, published=published, title=title, pieces={0: verdict.cleaned_text},
                                     digest=hashlib.sha256(verdict.cleaned_text.encode()).hexdigest(),
                                     meta={"connector": "official_sync"}))
    covered = {s for e in linked if e["kind"] == "活动" for s in e["subjects"]}
    extra = [e for e in rows if e["kind"] == "活动" and e["subjects"][0] not in covered]
    saved = json.loads(kb.get_meta("notice_supplements", "{}"))
    if not extra and parent not in saved:
        return ""
    if parent in saved and not any(e["kind"] == "活动" for e in rows):
        return "未能识别原有活动排期，已保留此前记录"
    # 只缓存有引文的结构化小节。原摘要、人工复核、全文索引以及导出内容均保持原样。
    saved[parent] = {"digest": digest, "url": url, "items": extra}
    kb.set_meta("notice_supplements", json.dumps(saved, ensure_ascii=False))
    return ""


def _save(kb, config, page, url, previous):
    if not notice_cards.ARTICLE.fullmatch(page.url) or provenance.article_key(page.url) != provenance.article_key(url):
        return "官网详情地址与列表不符"
    published = versioning.notice_date("", url)
    body = _HEADER.sub("", _FOOTER.split(page.text, maxsplit=1)[0]).strip()
    title = (page.title or "").strip()[:200]
    if (not published or not title or not body or _REJECTED.search(title + "\n" + body)
            or not versioning.same_region("国服", title + "\n" + body)):
        return "无法核实国服公告正文或发布日期"
    if previous and previous.kind == "summary":
        return _supplement(kb, config, previous, url, published, title, body)
    if previous:
        # 同一地址突然变为很短的提示页时，不把已存的完整公告覆盖掉。
        old_size = kb._conn.execute(
            """SELECT SUM(length(c.text)) FROM documents d JOIN chunks c ON c.doc_id=d.id
               WHERE d.url=? AND c.status='active'""", (previous.url,)).fetchone()[0] or 0
        if old_size > 1000 and len(body)*3 < old_size:
            return "正文长度明显异常，已保留原公告"
    stored = ingest.store_page(
        kb, config, url=previous.url if previous else url, title=title, text=body, source_type="official",
        published=published, meta={"connector": "official_sync", "source_name": page.meta["source_name"],
                                   "region": "国服", "timezone": "UTC+08:00"})
    return stored["rejected"]


def _prioritize(candidates):
    """新稿和近期修订优先，每轮至少给最久未核对的可复查公告一个详情名额。"""
    ordered = sorted(candidates.values(), key=lambda row: -int(row[0]))
    new = [row for row in ordered if not row[4]]
    old = [row for row in ordered if row[4]]
    if not old or not RECHECK_LIMIT or not DETAIL_LIMIT:
        return new + old
    # 最新若干篇仍按发布日期排列。剩余候选按复查轮次、发布日期从旧到新取一篇。
    latest = min(RECHECK_LIMIT - 1, max(0, DETAIL_LIMIT - len(new) - 1))
    if latest < len(old):
        oldest = min(range(latest, len(old)), key=lambda i: (old[i][4].last_round, old[i][0]))
        old.insert(latest, old.pop(oldest))
    limit = DETAIL_LIMIT - 1
    return new[:limit] + old + new[limit:]


def scan(known, config, fetcher, cancelled):
    """网络阶段只读索引，用户在等待官网响应时可以继续提问、收藏和编辑。"""
    blocked = quality.normalize_domains(config.get("auto_update", "blocked_domains", []) or [])
    health = {}
    candidates = {}
    feeds = {}
    articles = {}
    reused = set()
    attempts = set()
    checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for key in CHANNELS:
        if cancelled():
            raise InterruptedError
        source = sources.get_source(key)
        metrics = health[key] = dict(links=0, reused=0, pages=0, rechecked=0, dropped=0, checked_at=checked, message="")
        if not source or not source.get("enabled") or source.get("paused_reason"):
            metrics.update(dropped=1, message="该官网入口已暂停")
            continue
        base = source["url"]
        if (curation.paused_reason(base) or quality.is_blocked(base, blocked) or fetcher.cooldown_left(base) > 0):
            metrics.update(dropped=1, message="官网入口已屏蔽或处于访问冷却期")
            continue
        # 目前每页只有少量链接。检查公告前两页和综合首页，兼顾长时间未启动后的追赶。
        problems = []
        links = sources._enumerate_list({**source, "max_pages": 2 if key == "official_broad" else 1},
                                        fetcher, lambda _: None, problems.append)
        if problems:
            metrics.update(dropped=len(problems), message=problems[0][:160])
        for link in links:
            url = urlsplit(link["url"])._replace(query="", fragment="").geturl()
            match = notice_cards.ARTICLE.fullmatch(url)
            if not match:
                continue
            metrics["links"] += 1
            identity = provenance.article_key(url)
            if known.get(identity) == "" or (identity not in known and provenance.notice_mirror(url, link["title"]) in known):
                metrics["reused"] += 1
                reused.add(identity)
                continue
            feeds.setdefault(identity, set()).add(key)
            candidates.setdefault(identity, (match[1], source, url, link["title"], known.get(identity)))
        if not metrics["links"] and not metrics["message"]:
            metrics.update(dropped=1, message="官网列表未解析出有效公告")
    refreshed = requests = 0
    for _, source, url, title, previous in _prioritize(candidates):
        if cancelled():
            raise InterruptedError
        identity = provenance.article_key(url)
        if requests >= DETAIL_LIMIT or (previous and refreshed >= RECHECK_LIMIT):
            for channel in feeds[identity]:
                metrics = health[channel]
                if previous:
                    reused.add(identity)
                    metrics["reused"] += 1
                else:
                    # 大批新公告按轮次补齐。仍有新稿待取时不能把收录进度标成已核对。
                    metrics["deferred"] = metrics.get("deferred", 0) + 1
                    metrics["message"] = metrics["message"] or "仍有新公告待下次检查"
            continue
        if fetcher.cooldown_left(url) > 0:
            for channel in feeds[identity]:
                health[channel].update(dropped=health[channel]["dropped"]+1, message="官网处于访问冷却期")
            break
        requests += 1
        attempts.add(identity)
        refreshed += int(bool(previous))
        problems = []
        try:
            page = sources._fetch_page(source, url, fetcher, fallback_title=title, on_drop=problems.append)
        except (OSError, ValueError, RuntimeError) as exc:
            problems.append(secrets.scrub(str(exc))[:150])
            page = None
        if page:
            articles[identity] = (source["id"], url, page, previous)
        else:
            for channel in feeds[identity]:
                metrics = health[channel]
                metrics["dropped"] += 1
                metrics["message"] = metrics["message"] or (problems[0][:160] if problems else "公告正文抓取失败")
    return dict(health=health, requests=requests, articles=articles, feeds=feeds,
                attempts=attempts, reused=reused)


def merge(kb, config, fetched):
    """在下载结束后的最新资料库副本中合并，不把摘要、手改或隔离后的正文改回去。"""
    known = index(kb)
    failures = []
    health = fetched["health"]
    reused = fetched["reused"]
    pages = rechecked = 0
    # 单次读取失败也轮到下一篇，避免坏页永久占住轮转名额；失败不算核对成功。
    rounds = {k: ref.last_round for k, ref in known.items() if ref and ref.last_round}
    current = max(rounds.values(), default=0) + 1
    for identity in fetched["attempts"]:
        if known.get(identity):
            rounds[identity] = current
    for identity, (_, url, page, previous) in fetched["articles"].items():
        if known.get(identity) != previous or (not previous and provenance.notice_mirror(url, page.title) in known):
            reused.add(identity)
            for channel in fetched["feeds"][identity]:
                health[channel]["reused"] += 1
            continue
        reason = _save(kb, config, page, url, previous)
        if not reason:
            pages += 1
            rechecked += int(bool(previous))
            rounds[identity] = current
            if mirror := provenance.notice_mirror(url, page.title, opposite=True):
                known[mirror] = ""
        for channel in fetched["feeds"][identity]:
            metrics = health[channel]
            if reason:
                metrics["dropped"] += 1
                metrics["message"] = metrics["message"] or reason[:160]
            else:
                metrics["pages"] += 1
                metrics["rechecked"] += int(bool(previous))
    kb.set_meta(REVIEW_ROUNDS, json.dumps(rounds, sort_keys=True))
    for key, m in health.items():
        old = json.loads(kb.get_meta("source_health:" + key, "{}"))
        ok = m["pages"] + m["reused"]
        incomplete = m["dropped"] or m.get("deferred")
        m["state"] = ("partial" if ok else "failed") if incomplete else ("ok" if ok else "empty")
        m["last_success"] = m["checked_at"] if ok else old.get("last_success", "")
        if m["message"]:
            failures.append(m["message"])
    return dict(health=health, errors=failures, requests=fetched["requests"],
                links=sum(m["links"] for m in health.values()),
                reused=len(reused), pages=pages, rechecked=rechecked)
