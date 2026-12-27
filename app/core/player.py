"""玩家视图按当前库现场生成。活动只使用仍有效的原公告片段，时区固定为北京时间。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from . import consistency, editions, notice_cards, provenance, versioning

CN = timezone(timedelta(hours=8))
ROLE_FIELDS = ("初始生命", "初始攻击", "初始防御", "异能", "战斗定位", "所属", "生日")
ARC_FIELDS = ("弧盘类型", "稀有度", "80级弧盘面板", "满级攻击力", "变轨效果", "公测签到奖励")
SYMBOLS = re.compile(r"[「」『』]")


def _brief(row, kb, value=None):
    url = row["source_url"]
    links = provenance.links(kb, row)
    how = row["extraction"]
    if how == "api" and provenance.publisher(url) == "wywyx.com":
        how = "html_fields"
    return dict(value=value if value is not None else row["answer"], url=url, title=row["title"],
                basis=provenance.label(dict(row, supporting_urls=links)), links=links, method=how,
                version=row["version"], status=row["status"], date=row["effective_from"])


def _compare(kb, events):
    values = {}
    data = kb._conn.execute(
        """SELECT * FROM usable_facts WHERE status IN ('active','conflict') AND instr(title,'·')>0
           ORDER BY status,confidence DESC,id DESC""")
    for item in data:
        row = dict(item)
        name, field = map(str.strip, row["title"].split("·", 1))
        name = SYMBOLS.sub("", name)
        if not name or len(name) > 30 or len(field) > 45:
            continue
        values.setdefault(name, []).append((field, row))
    roles, arcs = {}, {}
    for name, entries in values.items():
        role = any(field in ROLE_FIELDS[:3] for field, _ in entries)
        arc = any(field == "弧盘类型" or (field in ARC_FIELDS and "弧盘" in row["answer"])
                  for field, row in entries)
        if not (role or arc):
            continue
        result = {}
        for field, row in entries:
            if role:
                key = field.split("（", 1)[0]
                if key not in ROLE_FIELDS:
                    continue
                value = consistency.value_body(row["answer"])
            else:
                short = re.match(r"^(\d+)阶(.+)", field)
                if short:
                    key = short[1] + "阶效果"
                elif field in ARC_FIELDS or "公告复核" in field:
                    key = "版本复核" if "公告复核" in field else field
                else:
                    continue
                value = row["answer"]
            result.setdefault(key, []).append(_brief(row, kb, value[:1800]))
        if result:
            (roles if role else arcs)[name] = result
    for event in events:
        if event["kind"] != "弧盘":
            continue
        for name in event["subjects"][:2]:
            arcs.setdefault(name, {}).setdefault("研募途径", []).append(
                dict(value=event["text"], url=event["url"], title=event["title"], basis="官网公告",
                     links=[], method="summary", version=event["version"], status="active", date=event["published"]))
    return {"roles": roles, "arcs": arcs}


def _period(item, current, revised):
    if revised:
        return "已修订"
    if item["kind"] == "延期":
        return "延迟通知"
    if item["kind"] == "前瞻":
        return "前瞻"
    # 不从原计划推断服务器是否已开放。时间边界只描述公告排期。
    if item["end"] and current >= item["end"]:
        return "已截止"
    if item["start"] and current < item["start"]:
        return "未到开始日"
    if item["end"]:
        return "公告时段内"
    return "公告"


def timeline(kb, instant=None):
    now = (instant or datetime.now(CN)).astimezone(CN).strftime("%Y-%m-%d %H:%M")
    raw = json.loads(kb.get_meta("events", "[]"))
    docs = {}
    for row in kb._conn.execute(
            """SELECT d.url,d.title,d.published_at,d.meta,d.content_hash,c.ord,c.text
               FROM usable_documents d JOIN chunks c ON c.doc_id=d.id
               WHERE d.source_type='official' AND d.status='active' AND c.status='active'
               AND (d.url LIKE 'https://yh.wanmei.com/news/%' OR d.url LIKE 'https://yh.wanmei.com/m/news/%')
               ORDER BY d.id,c.ord"""):
        url = row["url"]
        entry = docs.setdefault(url, {"title": row["title"], "url": url,
            "published": versioning.notice_date(row["published_at"], url), "digest": row["content_hash"],
            "pieces": {}, "meta": json.loads(row["meta"] or "{}")})
        entry["pieces"][row["ord"]] = row["text"]
    for url, doc in docs.items():
        doc["reviewed"] = bool(kb.get_meta(editions.document_decision(url, doc["digest"])))
    events = []
    covered = set()
    for event in raw:
        url = event["source_url"]
        doc = docs.get(url)
        if (not doc or event["content_hash"] != doc["digest"]
                or event["chunk"] not in doc["pieces"]):
            continue
        covered.add(url)
        events.append({**event, "url": url, "published": doc["published"], "original_title": doc["title"],
                       "text": doc["pieces"][event["chunk"]], "aliases": doc["meta"].get("alternate_urls", []),
                       "ai": doc["meta"].get("summary_origin") == "ai", "reviewed": doc["reviewed"]})
    for parent, extra in json.loads(kb.get_meta("notice_supplements", "{}")).items():
        doc = docs.get(parent)
        if (parent not in covered or doc["digest"] != extra["digest"] or extra["url"] in docs
                or extra["url"] not in doc["meta"].get("alternate_urls", [])):
            continue
        events.extend(extra["items"])
    for url, doc in docs.items():
        if url in covered or not doc["published"]:
            continue
        extracted = notice_cards.extract(doc)
        if extracted:
            events.extend(extracted)
            continue
        title = doc["title"]
        piece = next(iter(doc["pieces"].values()), "")
        kind = next((x for x in ("前瞻", "维护", "活动", "预下载", "更新") if x in title), "公告")
        events.append(dict(key=provenance.article_key(url), kind=kind, title=title, original_title=title,
                           version=versioning.extract_version(title, piece) or "", subjects=[], start="", end="",
                           condition="", revises="", published=doc["published"], url=url, text=piece[:650],
                           aliases=doc["meta"].get("alternate_urls", []),
                           ai=doc["meta"].get("summary_origin") == "ai", reviewed=doc["reviewed"]))
    notice_cards.link_revisions(events)
    by_key = {row["key"]: row for row in events}
    changed = {row["revises"]: row for row in events if row["revises"]}
    for event in events:
        event["state"] = _period(event, now, event["key"] in changed)
        other = changed.get(event["key"]) or by_key.get(event["revises"])
        if other:
            event["related"] = {"url": other["url"], "title": other["title"], "published": other["published"]}
    return sorted(events, key=lambda e: (e["published"], e["start"], e["key"]), reverse=True)


def _matches(term, values):
    if not term:
        return False
    return any(term.casefold() in text.casefold() for text in values if text)


def _change(term, events, roles, arcs):
    relevant = [(e["key"], e["text"], e["state"], e["url"], e["title"], e["start"], e["end"])
                for e in events if _matches(term, [e["title"], e["text"], e["version"], *e["subjects"]])]
    fields = [(k, v) for g in (roles, arcs) for k, v in g.items() if _matches(term, [k])]
    payload = json.dumps([relevant, fields], ensure_ascii=False, sort_keys=True).encode()
    return {"name": term, "fingerprint": hashlib.sha256(payload).hexdigest(),
            "count": len(relevant) + len(fields), "event": relevant[0][0] if relevant else "",
            "hint": relevant[0][4] if relevant else ("属性与来源" if fields else "等待资料更新")}


def overview(kb, instant=None):
    from . import freshness  # freshness 使用此模块定义的北京时间。

    with kb._lock:
        current = (instant or datetime.now(CN)).astimezone(CN)
        events = timeline(kb, current)
        data = _compare(kb, events)
        interests = json.loads(kb.get_meta("watchlist") or "[]")
        seen = json.loads(kb.get_meta("watch_seen") or "{}")
        watched = [_change(term, events, **data) for term in interests]
        for item in watched:
            item["changed"] = item["fingerprint"] != seen.get(item["name"])
        return {**data, "events": events, "watch": watched, "edition": kb.get_meta("data_edition"),
                "date": kb.latest_notice_date(), "unread": sum(1 for row in watched if row["changed"]),
                "sync_checked": freshness.read_result(kb).get("checked_at", 0),
                "home": notice_cards.home(events, current.date().isoformat()),
                "now": current.isoformat(timespec="minutes")}


def watch(kb, term, action, expected=""):
    if not isinstance(term, str) or not 1 <= len(term.strip()) <= 48 or any(ord(c) < 32 for c in term):
        raise ValueError("请输入 1 至 48 个字符的角色、弧盘或活动名")
    term = term.strip()
    with kb._lock:
        data = overview(kb)
        terms = [r["name"] for r in data["watch"]]
        seen = json.loads(kb.get_meta("watch_seen") or "{}")
        if action == "remove":
            terms = [entry for entry in terms if entry != term]
            seen.pop(term, None)
        elif action == "add" and term not in terms:
            if len(terms) >= 50:
                raise ValueError("最多收藏 50 项")
            terms.append(term)
            seen[term] = _change(term, data["events"], data["roles"], data["arcs"])["fingerprint"]
        elif action == "seen" and term in terms:
            current = next(r["fingerprint"] for r in data["watch"] if r["name"] == term)
            if current != expected:
                raise ValueError("资料有新变动，请刷新后再确认")
            seen[term] = current
        elif action != "add":
            raise ValueError("收藏记录不存在")
        kb.set_meta("watchlist", json.dumps(terms, ensure_ascii=False))
        kb.set_meta("watch_seen", json.dumps(seen, ensure_ascii=False))
        return overview(kb)
