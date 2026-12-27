"""离线资料包。仅允许数据，用户导入不能指定 SQL、记录编号或自授官方身份。"""

from __future__ import annotations

from datetime import date
import hashlib
import json
import re
from urllib.parse import urlsplit

from . import curation, decisions, editions, provenance, quality
from .store import KnowledgeBase

FORMAT = "nte-rag-data/1"
MAX_BYTES = 8 * 1024 * 1024


def _text(value, size: int, *, required=False) -> str:
    if not isinstance(value, str) or len(value) > size or "\x00" in value:
        raise ValueError("资料字段类型或长度不符合要求")
    if required and not value.strip():
        raise ValueError("资料缺少标题、正文或来源")
    return value.strip()


def _url(value: str) -> str:
    url = _text(value, 2048, required=True)
    if not provenance.article_key(url) or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError("资料来源需要有效的 HTTP 或 HTTPS 文章地址")
    p = urlsplit(url)
    if p.query or p.fragment or p.port is not None or not p.hostname or "." not in p.hostname or "@" in p.netloc:
        raise ValueError("请使用不含凭据、查询参数、片段和自定义端口的公开文章地址")
    if curation.paused_reason(url) or curation.revoked_reason(url) or quality.baseline_block_reason(url):
        raise ValueError("资料含暂停收录或已撤回的来源")
    return url


def _day(text: str) -> str:
    if not text:
        return ""
    return date.fromisoformat(_text(text, 10)).isoformat()


def _skipped_fields(data: dict) -> tuple[dict, str]:
    """只统计被忽略的字段，不解析排期或采信包内的复核结果。"""
    skipped = {}
    details = []
    for key, label in (("events", "排期"), ("reviewed_documents", "文档复核结论"),
                       ("reviewed_facts", "事实复核结论")):
        rows = data.get(key, [])
        if not isinstance(rows, list):
            skipped[key] = None
            details.append(f"{label}（格式无效）")
        elif rows:
            skipped[key] = len(rows)
            details.append(f"{label} {len(rows)} 项")
    # 随包数据还可能在单篇文档或单条事实中携带复核标记。
    flags = 0
    for row in data.get("documents", []) + data.get("facts", []):
        if not isinstance(row, dict):
            continue
        if "review" in row:
            flags += 1
        meta = row.get("meta")
        if isinstance(meta, dict) and "review" in meta:
            flags += 1
    if flags:
        skipped["review"] = flags
        details.append(f"条目复核标记 {flags} 项")
    message = "已跳过" + "、".join(details) + "。" if details else ""
    return skipped, message


def parse(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("请选择不超过 8 MB 的 JSON 资料增量包")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError("无法读取资料包，请使用 UTF-8 JSON 文件") from error
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("region") != "国服":
        raise ValueError("需要 nte-rag-data/1 国服资料包。查阅导出和数据库快照请勿在这里导入")
    edition = _text(data.get("edition"), 32)
    if not re.fullmatch(r"cn-\d{8}\.\d{1,6}", edition):
        raise ValueError("资料批次编号无效")
    date.fromisoformat(edition[3:11])
    docs, facts = data.get("documents", []), data.get("facts", [])
    if not (isinstance(docs, list) and isinstance(facts, list) and len(docs) + len(facts) <= 3000):
        raise ValueError("手动导入每批需包含 1 至 3000 条文档或事实")
    skipped, detail = _skipped_fields(data)
    if not docs and not facts:
        raise ValueError("资料包没有可导入的文档或事实。" + detail)
    notice = None
    if skipped:
        notice = {"skipped": skipped, "message": "手动导入只接收文档和事实，新增资料需在本机复核。" + detail}
    return dict(edition=edition, documents=docs, facts=facts, digest=hashlib.sha256(raw).hexdigest(),
                import_notice=notice)


def _chunk_digest(chunks: list[str]) -> str:
    return hashlib.sha1("\n".join(chunks).encode()).hexdigest()


def _same_document(kb: KnowledgeBase, idx: int, digest: str) -> bool:
    # 抓网时保存的是原文摘要。重叠切片、换行和首尾空白使它与导出摘要不同。
    chunks = [r[0].strip() for r in kb._conn.execute(
        "SELECT text FROM chunks WHERE doc_id=? AND status='active' ORDER BY ord", (idx,))]
    return bool(chunks) and _chunk_digest(chunks) == digest


def import_pack(kb: KnowledgeBase, raw: bytes) -> dict:
    payload = parse(raw)
    edition = payload["edition"]
    # 发行包和本地用户增量的编号独立。相同编号不同内容提示冲突。
    key = "local_pack:" + edition
    old = kb.get_meta(key)
    if old and old != payload["digest"]:
        raise ValueError("已有同名、不同内容的本地批次，请核对来源与版本")
    report = dict(edition=edition, duplicates=0, conflicts=0, documents=0, facts=0, skipped=[],
                  import_notice=payload["import_notice"])
    existing = {}
    for url, idx, digest in kb._conn.execute("SELECT url,id,content_hash FROM documents"):
        existing.setdefault(provenance.article_key(url), []).append((idx, digest))
    for doc in payload["documents"]:
        if not isinstance(doc, dict):
            raise ValueError("公告格式错误")
        url = _url(doc.get("url"))
        title = _text(doc.get("title"), 240, required=True)
        pieces = doc.get("chunks")
        if not isinstance(pieces, list) or not 1 <= len(pieces) <= 120:
            raise ValueError("每篇文档需要 1 至 120 个正文片段")
        chunks = [_text(p, 5000, required=True) for p in pieces]
        digest = _chunk_digest(chunks)
        if doc.get("content_hash") and doc["content_hash"] != digest:
            raise ValueError("正文摘要与资料包不一致，请重新校验文件")
        article = provenance.article_key(url)
        if article in existing:
            report["duplicates"] += 1
            if not any(old_digest == digest or _same_document(kb, idx, digest)
                       for idx, old_digest in existing[article]):
                report["skipped"].append({"title": title, "url": url, "reason": "同址不同正文，保留现有资料"})
            continue
        idx, _ = kb.upsert_document(url, title, digest, site=urlsplit(url).hostname, source_type="community",
                           published_at=_day(doc.get("published_at")),
                           meta={"edition": edition, "review": {"status": "pending"},
                                 "source_name": "本地导入 · 来源待核", "connector": "local_pack"},
                           chunks=chunks)
        existing[article] = [(idx, digest)]
        report["documents"] += 1
    for fact in payload["facts"]:
        if not isinstance(fact, dict):
            raise ValueError("条目格式错误")
        url = _url(fact.get("source_url"))
        title = _text(fact.get("title"), 240, required=True)
        answer = _text(fact.get("answer"), 5000, required=True)
        if curation.revoked_fact(url, title):
            raise ValueError("资料包含已撤回的字段")
        version = _text(fact.get("version", ""), 16)
        if version and not re.fullmatch(r"\d{1,3}\.\d{1,3}(?:\.\d{1,3})?", version):
            raise ValueError("条目版本号格式不正确")
        effective = _day(fact.get("effective_from"))
        date_kind = fact.get("date_kind", "")
        if date_kind not in ("", "published", "effective"):
            raise ValueError("日期类型不符合要求")
        found = kb._conn.execute("SELECT * FROM facts WHERE title=?", (title,)).fetchall()
        if any(r["answer"] == answer and provenance.article_key(r["source_url"]) == provenance.article_key(url)
               and not (r["version"] and version and version != r["version"]) for r in found):
            report["duplicates"] += 1
            continue
        candidate = dict(title=title, answer=answer, version=version, effective_from=effective)
        if editions.identity(dict(candidate, source_url=url)) in (decisions.BAD_DERIVATIVES | decisions.VIDEO_HEADLINES):
            raise ValueError("资料包含已隔离的历史记录")
        conflict = any(r["status"] in ("conflict", "active") and r["answer"] != answer
                       and provenance.comparable(dict(r), candidate) for r in found)
        kb.add_fact(**candidate, topic="本地增量", tags="待复核 | " + edition, source_url=url,
                    source_type="community", confidence=0.45, extraction="local_pack",
                    date_kind=date_kind, status="conflict" if conflict else "active")
        report["facts"] += 1
        report["conflicts"] += int(conflict)
    kb.set_meta(key, payload["digest"])
    return report


def _export_fields(kind: str, row: dict) -> dict:
    """只输出用户选中的正文与出处，不复制搜索主题、内部编号、标签和信任结论。"""
    if row.get("status") != "active":
        raise ValueError("只支持有效资料")
    item = {"title": _text(row["title"], 240, required=True)}
    if kind == "document":
        return dict(item, url=_url(row["url"]), published_at=_day(row.get("published_at")),
                    content_hash=row["content_hash"])
    url = _url(row["source_url"])
    if curation.revoked_fact(url, item["title"]) or editions.identity(row) in (
            decisions.BAD_DERIVATIVES | decisions.VIDEO_HEADLINES):
        raise ValueError("已隔离的条目不能导出")
    version = _text(row.get("version") or "", 16)
    if version and not re.fullmatch(r"\d{1,3}\.\d{1,3}(?:\.\d{1,3})?", version):
        raise ValueError("版本号格式不支持")
    date_kind = row.get("date_kind") or ""
    if date_kind not in ("", "published", "effective"):
        raise ValueError("日期类型不支持")
    return dict(item, answer=_text(row["answer"], 5000, required=True), source_url=url, version=version,
                effective_from=_day(row.get("effective_from")), date_kind=date_kind)


def _encode(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def export_key(kind: str, row: dict) -> str:
    try:
        return hashlib.sha256(_encode(_export_fields(kind, row))).hexdigest()
    except (ValueError, KeyError, TypeError):
        return ""


def export_pack(kb: KnowledgeBase, selected: list) -> dict:
    if not isinstance(selected, list) or not 1 <= len(selected) <= 3000:
        raise ValueError("每次请选择 1 至 3000 条资料")
    wanted = {}
    for spec in selected:
        if not isinstance(spec, dict) or spec.get("kind") not in ("document", "fact"):
            raise ValueError("请选择有效的资料")
        idx = spec.get("id")
        if type(idx) is not int or idx <= 0 or not spec.get("key"):
            raise ValueError("选择已失效，请重新选择")
        wanted[(spec["kind"], idx)] = spec["key"]
    items = {"documents": [], "facts": []}
    size = 0
    with kb._lock:
        for (kind, idx), expected in sorted(wanted.items()):
            table = "usable_documents" if kind == "document" else "usable_facts"
            row = kb._conn.execute("SELECT * FROM " + table + " WHERE id=?", (idx,)).fetchone()
            if row is None or expected != export_key(kind, dict(row)):
                raise ValueError("选中的资料已变更或不符合增量包要求，请刷新并重新选择")
            item = _export_fields(kind, dict(row))
            if kind == "document":
                chunks = [_text(r[0], 5000, required=True) for r in kb._conn.execute(
                    "SELECT text FROM chunks WHERE doc_id=? AND status='active' ORDER BY ord", (idx,))]
                if not 1 <= len(chunks) <= 120:
                    raise ValueError("所选资料缺少有效正文或片段过多")
                item.update(chunks=chunks, content_hash=_chunk_digest(chunks))
            size += len(_encode(item))
            if size > MAX_BYTES:
                raise ValueError("增量包超过 8 MB，请分批导出")
            items[kind + "s"].append(item)
    revision = int(hashlib.sha256(_encode(items)).hexdigest()[:12], 16) % 1000000
    result = dict(format=FORMAT, region="国服", edition=f"cn-{date.today():%Y%m%d}.{revision:06}", **items)
    parse(_encode(result))
    return result
