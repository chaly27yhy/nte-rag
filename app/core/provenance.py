"""证据来源和适用条件。展示给玩家的标签只依赖可追溯的证据。"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit, urlunsplit

from . import curation

# 只折叠明确属于同一发布者的别名。不能按最后两个域名片段合并 .com.cn。
_PUBLISHERS = (
    "wanmei.com", "perfectworld.com", "wywyx.com", "gamersky.com", "3dmgame.com",
    "moegirl.org.cn", "ntestation.com", "bilibili.com", "biligame.com", "ali213.net",
)
_CONTEXT = (
    r"国服|国际服|台服|日服|韩服|港澳台服|美服|欧服|亚服",
    r"初始|满级|满突破|(?<!\d)\d{1,3}\s*级",
    r"(?:第?[一二三四五六七八九十0-9]+|首)期",
    r"(?<![A-Za-z])(?:PC|PS5|iOS|Android)(?![A-Za-z])|安卓|移动端",
)


def publisher(value: str) -> str:
    try:
        host = (urlsplit(value if "://" in value else "//" + value).hostname or "").lower().rstrip(".")
    except (ValueError, UnicodeError):
        return ""
    for main in _PUBLISHERS:
        if host == main or host.endswith("." + main):
            return {"biligame.com": "bilibili.com", "perfectworld.com": "wanmei.com"}.get(main, main)
    return re.sub(r"^(?:www|m|mobile)\.", "", host)


def article_key(url: str) -> str:
    """同稿的移动/桌面入口归为一篇，保留其他站点可能携带文章标识的查询串。"""
    try:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return ""
        if p.hostname == "yh.wanmei.com":
            found = re.fullmatch(r"/(?:m/)?news/[^/]+/\d{8}/(\d+)\.html", p.path)
            if found:
                return "yh.wanmei.com/" + found[1]
        return urlunsplit(("", p.netloc.lower(), p.path.rstrip("/"), p.query, ""))
    except ValueError:
        return ""


def notice_mirror(url: str, title: str, *, opposite: bool = False) -> str:
    """同日同栏目同题的官网手机版和电脑版可能使用不同文章号。"""
    match = re.fullmatch(r"https://yh\.wanmei\.com/(m/)?news/([a-z]+/\d{8})/\d+\.html(?:[?#].*)?", url)
    if not match:
        return ""
    # 官网列表会在标题后拼上简介、日期和分类。只去掉有明确边界的尾巴，不做模糊标题匹配。
    name = re.split(r"\s+(?=20\d\d[-./]\d{1,2}[-./]\d{1,2}|《异环》|服务器|亲爱的鉴定师)", title.strip(), 1)[0]
    name = re.sub(r"[（(](?:AI\s*|复核)摘要[）)]$", "", name)
    name = re.sub(r"^(?:《异环》)?(?:国服)?", "", re.sub(r"\s+", "", name))
    platform = "m" if bool(match[1]) != opposite else "pc"
    return f"mirror:{platform}:{match[2]}:{name}" if len(name) >= 6 else ""


def conditions(row: dict) -> tuple:
    body = " ".join(str(row.get(k) or "") for k in ("title", "answer", "tags", "region", "level", "platform"))
    parts = [tuple(sorted({m.replace(" ", "").lower() for m in re.findall(pattern, body, re.I)}))
             for pattern in _CONTEXT]
    return tuple(parts)


def comparable(before: dict, after: dict, *, strict: bool = False) -> bool:
    left = (*conditions(before), before.get("version") or "", before.get("effective_from") or "")
    right = (*conditions(after), after.get("version") or "", after.get("effective_from") or "")
    return all(a == b or (not strict and (not a or not b)) for a, b in zip(left, right))


def fingerprint(row: dict) -> str:
    text = "\n".join(str(row.get(k) or "") for k in
                     ("title", "answer", "version", "effective_from", "source_url", "date_kind"))
    return hashlib.sha256(text.encode()).hexdigest()


def same_reading(row: dict, candidate: dict) -> bool:
    """撤销反向佐证和创建佐证使用相同的适用条件与数值口径。"""
    from .consistency import typed_value

    if row["title"].strip() != candidate["title"].strip() or not comparable(row, candidate, strict=True):
        return False
    a, b = row["answer"].strip(), candidate["answer"].strip()
    return (len(a) <= 40 and a == b) or bool(typed_value(a) and typed_value(a) == typed_value(b))


def corroboration(kb, row: dict, url: str, candidate: dict | None = None, *, grant: bool = False) -> bool:
    """只有同条件、同答案的独立证据可以加分。相似段落、同稿及仅含域名的标签不加分。"""
    old = row.get("source_url") or ""
    if (not row.get("id") or not article_key(old) or not article_key(url)
            or publisher(old) == publisher(url) or curation.paused_reason(url)
            or curation.revoked_reason(url) or row.get("status", "active") != "active"):
        return False
    from .consistency import no_vote_reason
    if (no_vote_reason(row) or curation.revoked_reason(old) or curation.source_paused(old, row.get("tags", ""))
            or "manual" in (row.get("source_type"), row.get("extraction"))
            or row.get("extraction") == "local_pack" and "本地已核对" not in row.get("tags", "")):
        return False
    if candidate is not None and (no_vote_reason(dict(candidate, source_url=url)) or not same_reading(row, candidate)):
        return False
    with kb._lock, kb._conn as db:
        current = kb.get_fact(row["id"])
        if (not current or current["status"] != "active" or fingerprint(current) != fingerprint(row)
                or conditions(current) != conditions(row)
                or "manual" in (current["source_type"], current["extraction"])):
            return False
        if candidate and candidate.get("id") and candidate["id"] != row["id"]:
            other = kb.get_fact(candidate["id"])
            if (not other or other["status"] != "active" or other["source_url"] != url
                    or not same_reading(current, other)):
                return False
        docs = db.execute("SELECT content_hash,status FROM documents WHERE url IN (?, ?)", (old, url)).fetchall()
        if any(doc[1] != "active" for doc in docs):
            return False
        if len(docs) == 2 and docs[0][0] and docs[0][0] == docs[1][0]:
            return False
        db.execute("""INSERT OR IGNORE INTO fact_links(fact_id,source_url,publisher,reading)
                      VALUES (?,?,?,?)""", (row["id"], url, publisher(url), fingerprint(row)))
        return refresh_credit(kb, row["id"], grant=True) if grant else True


def links(kb, row: dict) -> list[str]:
    if (not row.get("id") or row.get("status", "active") != "active"
            or curation.source_paused(row.get("source_url", ""), row.get("tags", ""))
            or curation.revoked_reason(row.get("source_url", ""))):
        return []
    with kb._lock:
        rows = kb._conn.execute(
            """SELECT l.source_url FROM fact_links l LEFT JOIN documents d ON d.url=l.source_url
               LEFT JOIN documents own ON own.url=?
               WHERE l.fact_id=? AND l.reading=? AND (d.status IS NULL OR d.status='active')
                 AND (own.status IS NULL OR own.status='active')
                 AND (own.content_hash IS NULL OR own.content_hash='' OR d.content_hash IS NULL
                      OR own.content_hash<>d.content_hash)
               ORDER BY l.source_url""", (row.get("source_url", ""), row["id"], fingerprint(row))).fetchall()
    return [r[0] for r in rows if not curation.source_paused(r[0], "") and not curation.revoked_reason(r[0])
            and publisher(r[0]) != publisher(row.get("source_url") or "")]


# 与事实一起保存和恢复。旧版快照没有基础分，无需修改表结构或猜测曾经加了多少分。
_BASE_PREFIX = "multisource_base:"
MULTI_SOURCE_TAG = "多源确认"


def without_credit(tags: str) -> str:
    if MULTI_SOURCE_TAG not in tags:
        return tags
    return " | ".join(p.strip() for p in tags.split("|") if p.strip() and p.strip() != MULTI_SOURCE_TAG)


def refresh_credit(kb, idx: int, *, grant: bool = False, new_base: float | None = None) -> bool:
    """在调用方的事务内重算动态加分。返回本次是否新授予了加分。"""
    from . import consistency, store, trust

    row = kb.get_fact(idx)
    if not row:
        return False
    key = _BASE_PREFIX + str(idx)
    previous = kb.get_meta(key)
    tagged = MULTI_SOURCE_TAG in {t.strip() for t in row["tags"].split("|")}
    if not (previous or tagged or grant):
        return False
    valid = ("manual" not in (row["source_type"], row["extraction"])
             and not consistency.no_vote_reason(row) and bool(links(kb, row)))
    if valid:
        if not previous and (tagged or not grant):
            return False
        base = float(previous) if previous else row["confidence"]
        if new_base is not None:
            base = new_base
        score = round(min(1.0, base + consistency.MULTI_SOURCE_BONUS), 4)
        if tagged and previous and float(previous) == base and row["confidence"] == score:
            return False
        kb._conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, str(base)))
        tags = row["tags"] if tagged else (row["tags"] + " | " + MULTI_SOURCE_TAG).strip(" |")
    else:
        if not (previous or tagged):
            return False
        score = row["confidence"]
        if previous:
            score = float(previous)
            kb._conn.execute("DELETE FROM meta WHERE key=?", (key,))
        elif "manual" not in (row["source_type"], row["extraction"]):
            # 旧链接没有记录当初的分数。用单来源口径限制上限，保留已有的低分折扣。
            score = min(score, trust.compute_trust(
                source_type=row["source_type"], extraction=row["extraction"],
                title=row["title"], answer=row["answer"]))
        tags = without_credit(row["tags"])
    kb._conn.execute("UPDATE facts SET tags=?,confidence=?,updated_at=? WHERE id=?",
                     (tags, score, store._now(), idx))
    kb._refresh_fact_fts(idx)
    return valid and not previous


def confirm(kb, idx: int) -> bool:
    with kb._lock, kb._conn:
        return refresh_credit(kb, idx, grant=True)


def recheck_credits(kb) -> None:
    """扫描已加分的条目，处理旧快照或来源名单更新后失效的链接。"""
    with kb._lock, kb._conn:
        keys = kb._conn.execute("SELECT key FROM meta WHERE key GLOB ?", (_BASE_PREFIX + "*",)).fetchall()
        for key, in keys:
            suffix = key[len(_BASE_PREFIX):]
            if suffix.isdecimal():
                refresh_credit(kb, int(suffix))


def label(item: dict) -> str:
    if item.get("status") == "conflict":
        return "存在争议"
    if item.get("status") in ("superseded", "revoked") or re.search(
            "已结束|截止日已过", item.get("schedule_note") or ""):
        return "历史资料"
    if item.get("source_type") == "manual":
        return "人工记录"
    url = item.get("url") or item.get("source_url") or ""
    if item.get("source_type") == "official" and publisher(url) == "wanmei.com":
        return "官网公告" if "/news/" in url else "官网资料"
    if item.get("supporting_urls"):
        return "已交叉核对"
    return "单一来源" if article_key(url) else "待核实"
