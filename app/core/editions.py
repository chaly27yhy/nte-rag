"""资料批次与精准纠错。基础档案只读，补充包按批次装入。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import decisions, versioning

BASE_EDITION = "cn-20261209.1"


def parts(path: Path) -> list[Path]:
    """开发版读取本地补充包，发行版为已过滤、合并的单文件。"""
    if path.name != "seed_kb.json":
        return [path]
    return [path, *sorted(path.with_name("updates").glob("cn-*.json"))]


def digest(path: Path) -> str:
    files = parts(path)
    if len(files) == 1:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    # 按文件分别计算，再固定顺序组合，避免边界歧义。
    h = hashlib.sha256()
    for file in files:
        h.update(hashlib.sha256(file.read_bytes()).digest())
    return h.hexdigest()


def read(path: Path, *, base_only: bool = False) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if base_only:
        return data
    seen = {d.get("url") for d in data.get("documents", [])}
    for file in parts(path)[1:]:
        update = json.loads(file.read_text(encoding="utf-8"))
        if (update.get("format") != "nte-rag-data/1" or file.stem != update.get("edition")
                or update["edition"] <= data.get("edition", BASE_EDITION)):
            raise ValueError("资料批次格式或顺序错误")
        for doc in update["documents"]:
            if doc["url"] in seen or not doc["chunks"]:
                raise ValueError("补充公告重复或正文为空")
            if hashlib.sha1("\n".join(doc["chunks"]).encode()).hexdigest() != doc["content_hash"]:
                raise ValueError("公告正文与快照不符")
            seen.add(doc["url"])
        data["documents"].extend(update["documents"])
        data["facts"].extend(update["facts"])
        data.setdefault("events", []).extend(update.get("events", []))
        data.setdefault("reviewed_facts", []).extend(update.get("reviewed_facts", []))
        data.setdefault("reviewed_documents", []).extend(update.get("reviewed_documents", []))
        data.update(edition=update["edition"], as_of=update["as_of"])
    return data


def identity(row: dict) -> str:
    body = hashlib.sha256(row["answer"].encode()).hexdigest()
    return hashlib.sha256("\n".join((row["source_url"], row["title"], body)).encode()).hexdigest()


def protected(row: dict) -> bool:
    return "manual" in (row.get("source_type"), row.get("extraction"))


def document_decision(url: str, digest: str) -> str:
    # 审阅结论仅对应一份正文，来源更新后自动回到待复核。
    return "document_review:" + hashlib.sha256((url + "\n" + digest).encode()).hexdigest()


def metadata(fact: dict) -> dict[str, str]:
    if identity(fact) in decisions.HOLD_DATE:
        # 多版本时间线、活动截止时间均不能自动标记为单一生效日。
        return {"version": "", "effective_from": "", "date_kind": ""}
    inferred = versioning.fact_meta(fact["title"], fact["answer"], url=fact["source_url"])
    return {key: str(fact.get(key) or inferred[key])[:size]
            for key, size in (("version", 16), ("effective_from", 10), ("date_kind", 24))}


def repair(kb: Any, payload: dict) -> dict:
    """按已核实的完整三元组补空字段和停用旧记录，保留原文与手工修改。"""
    from . import store

    report: dict[str, list] = {
        "filled": [], "held": [], "isolated": [], "folded": [], "snapshots": [],
        "reviewed_facts": [], "reviewed_docs": [],
    }
    with kb._lock, kb._conn as db:
        db.execute("BEGIN IMMEDIATE")
        now = store._now()
        active = {}
        for row in db.execute("SELECT * FROM usable_facts WHERE status='active'"):
            item = dict(row)
            if not protected(item):
                active[identity(item)] = item
        for key in payload.get("reviewed_facts") or []:
            row = active.get(key)
            if row and ("待复核" in row["tags"] or (key in decisions.HOLD_DATE and "本地已核对" not in row["tags"])):
                new_tags = row["tags"].replace("待复核", "本地已核对")
                if "本地已核对" not in new_tags:
                    new_tags = (new_tags + " | 本地已核对").strip(" |")
                db.execute("UPDATE facts SET tags=?,updated_at=? WHERE id=?", (new_tags, now, row["id"]))
                kb._refresh_fact_fts(row["id"])
                row["tags"] = new_tags
                report["reviewed_facts"].append(row["id"])
        for item in payload.get("reviewed_documents") or []:
            url = str(item.get("url") or "")
            doc_hash = str(item.get("content_hash") or "")
            if url and doc_hash and db.execute(
                "SELECT 1 FROM documents WHERE url=? AND content_hash=? AND status='active'", (url, doc_hash)
            ).fetchone():
                meta_key = document_decision(url, doc_hash)
                if not db.execute("SELECT 1 FROM meta WHERE key=?", (meta_key,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)",
                               (meta_key, "edition:" + str(payload.get("edition") or "")))
                    report["reviewed_docs"].append(url)
        for fact in payload["facts"]:
            if protected(fact) or not all(fact.get(k) for k in ("title", "answer", "source_url")):
                continue
            key = identity(fact)
            row = active.get(key)
            if not row:
                continue
            if key in decisions.HOLD_DATE:
                if "本地已核对" not in row["tags"]:
                    report["held"].append(row["id"])
                continue
            values = metadata(fact)
            # 不拼接两个不同的版本或日期，不覆盖用户的任何非空值。
            if any(row[k] and v and row[k] != v for k, v in values.items()):
                continue
            if any(not row[k] and v for k, v in values.items()):
                kb._unlink_fact(row)
                fields = (row[k] or values[k] for k in ("version", "effective_from", "date_kind"))
                db.execute("""UPDATE facts SET version=?,effective_from=?,date_kind=?,updated_at=?
                              WHERE id=?""", (*fields, now, row["id"]))
                report["filled"].append(row["id"])
        for key in sorted(decisions.BAD_DERIVATIVES | decisions.VIDEO_HEADLINES):
            if key in active:
                idx = active[key]["id"]
                kb._unlink_fact(active[key])
                db.execute("UPDATE facts SET status='revoked',updated_at=? WHERE id=?", (now, idx))
                report["isolated"].append(idx)
        for previous, replacement in decisions.SUPERSEDED.items():
            if previous not in active or replacement not in active:
                continue
            old, new = active[previous], active[replacement]
            if new["supersedes_id"] not in (None, old["id"]):
                continue
            kb._unlink_fact(old)
            db.execute("UPDATE facts SET status='superseded',updated_at=? WHERE id=?", (now, old["id"]))
            db.execute("UPDATE facts SET supersedes_id=?,updated_at=? WHERE id=?", (old["id"], now, new["id"]))
            report["folded"].append([old["id"], new["id"]])
        stale = db.execute("""SELECT id FROM documents WHERE url=? AND content_hash=?
                             AND status='active' AND source_type<>'manual'""", decisions.BAD_SNAPSHOT).fetchone()
        if stale:
            idx = stale["id"]
            # 裁定只针对这份首页快照。独立条目的撤回以上面的完整三元组为准。
            kb._unlink_document(decisions.BAD_SNAPSHOT[0])
            db.execute("UPDATE documents SET status='revoked',updated_at=? WHERE id=?", (now, idx,))
            db.execute("UPDATE chunks SET status='revoked',updated_at=? WHERE doc_id=?", (now, idx,))
            report["snapshots"].append(idx)
    return report
