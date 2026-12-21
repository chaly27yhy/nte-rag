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


def corroboration(kb, row: dict, url: str, candidate: dict | None = None) -> bool:
    """只有同条件、同答案的独立证据可以加分。相似段落、同稿及仅含域名的标签不加分。"""
    old = row.get("source_url") or ""
    if (not row.get("id") or not article_key(old) or not article_key(url)
            or publisher(old) == publisher(url) or curation.paused_reason(url)
            or curation.revoked_reason(url) or row.get("status", "active") != "active"):
        return False
    if candidate is not None:
        from .consistency import typed_value
        if row["title"].strip() != candidate["title"].strip() or not comparable(row, candidate, strict=True):
            return False
        a, b = row["answer"].strip(), candidate["answer"].strip()
        if a != b and not (typed_value(a) and typed_value(a) == typed_value(b)):
            return False
    with kb._lock, kb._conn as db:
        hashes = db.execute("SELECT content_hash FROM documents WHERE url IN (?, ?) AND content_hash <> ''",
                            (old, url)).fetchall()
        if len(hashes) == 2 and hashes[0][0] == hashes[1][0]:
            return False
        db.execute("""INSERT OR IGNORE INTO fact_links(fact_id,source_url,publisher,reading)
                      VALUES (?,?,?,?)""", (row["id"], url, publisher(url), fingerprint(row)))
    return True


def links(kb, row: dict) -> list[str]:
    if not row.get("id"):
        return []
    with kb._lock:
        rows = kb._conn.execute(
            """SELECT l.source_url FROM fact_links l LEFT JOIN documents d ON d.url=l.source_url
               WHERE l.fact_id=? AND l.reading=? AND (d.status IS NULL OR d.status='active')
               ORDER BY l.source_url""", (row["id"], fingerprint(row))).fetchall()
    return [r[0] for r in rows if not curation.source_paused(r[0], "") and not curation.revoked_reason(r[0])]


def label(item: dict) -> str:
    if item.get("status") == "conflict":
        return "存在争议"
    if item.get("status") in ("superseded", "revoked") or "已结束" in str(item.get("schedule_note") or ""):
        return "历史资料"
    if item.get("source_type") == "manual":
        return "人工记录"
    url = item.get("url") or item.get("source_url") or ""
    if item.get("source_type") == "official" and publisher(url) == "wanmei.com":
        return "官网公告" if "/news/" in url else "官网资料"
    if item.get("supporting_urls"):
        return "已交叉核对"
    return "单一来源" if article_key(url) else "待核实"
