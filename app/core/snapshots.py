"""完整 SQLite 快照。磁盘路径完全由应用决定，不接受客户端指定的文件路径。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .store import SCHEMA_VERSION, KnowledgeBase

_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{12}")
# 至少保留最近一份完整回滚点，即使单份已经大于容量预算。
AUTO_KEEP = 10
AUTO_BYTES = 512 * 1024 * 1024
_TABLES = ("facts", "documents", "chunks", "topic_queue", "update_logs", "fact_links")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def stamp(kb: KnowledgeBase) -> tuple[int, int]:
    """同时覆盖同一连接的写入和其他连接的提交。"""
    with kb._lock:
        return kb._conn.total_changes, kb._conn.execute("PRAGMA data_version").fetchone()[0]


def validate(db: sqlite3.Connection) -> dict:
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("快照完整性校验失败，已保留当前库")
    meta = dict(db.execute("SELECT key,value FROM meta WHERE key IN ('schema_version','data_edition')"))
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        raise ValueError("快照结构与当前程序不匹配")
    return {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in _TABLES}


def clone(kb: KnowledgeBase) -> KnowledgeBase:
    working = KnowledgeBase(Path(":memory:"))
    try:
        with kb._lock:
            kb._conn.backup(working._conn)
        return working
    except Exception:
        working.close()
        raise


def replace(kb: KnowledgeBase, candidate: KnowledgeBase):
    """由 SQLite 事务提交整份目标库，保留运行中对象及临时查询视图。"""
    with kb._lock, candidate._lock:
        counts = validate(candidate._conn)
        if kb._conn.in_transaction or candidate._conn.in_transaction:
            raise ValueError("资料库仍有待完成的写入")
        candidate._conn.backup(kb._conn)
        if counts != validate(kb._conn):
            raise ValueError("切换后记录数不一致")


def restore_changes(current: KnowledgeBase, restored: KnowledgeBase) -> dict:
    """同样的行数也可能换掉内容。只返回计数，避免把提问和日志复制进历史。"""
    result = {}
    with current._lock, restored._lock:
        for name in ("topic_queue", "update_logs", "fact_links"):
            def rows(kb):
                return {(r["fact_id"], r["source_url"], r["reading"]) if name == "fact_links" else r["id"]:
                        tuple(r) for r in kb._conn.execute(f"SELECT * FROM {name}")}

            old, new = rows(current), rows(restored)
            result[name] = dict(before=len(old), after=len(new), added=len(new.keys() - old.keys()),
                                removed=len(old.keys() - new.keys()),
                                changed=sum(old[k] != new[k] for k in old.keys() & new.keys()))
    return result


def _hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class Snapshots:
    def __init__(self, kb: KnowledgeBase):
        self.kb = kb
        self.root = kb.path.parent / "snapshots"

    def _files(self, key: str) -> tuple[Path, Path]:
        if not _ID.fullmatch(key):
            raise ValueError("快照编号无效")
        if self.root.is_symlink() or self.root.resolve() != self.kb.path.parent.resolve() / self.root.name:
            raise ValueError("快照目录不是本地资料目录")
        paths = self.root / (key + ".db"), self.root / (key + ".json")
        if any(p.is_symlink() or p.resolve().parent != self.root.resolve() for p in paths):
            raise ValueError("快照路径异常")
        return paths

    def create(self, reason: str = "手动备份", *, automatic: bool = False) -> dict:
        key = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(6)
        with self.kb._lock:
            path, info = self._files(key)
            self.root.mkdir(exist_ok=True)
            with path.open("xb"):
                pass
            created_info = False
            try:
                with closing(sqlite3.connect(path)) as out:
                    self.kb._conn.backup(out)
                    out.execute("PRAGMA journal_mode=DELETE")
                    counts = validate(out)
                state = self.kb.stats()
                descriptor = dict(id=key, created=now(), reason=reason[:80], automatic=automatic,
                                  sha256=_hash(path), edition=self.kb.get_meta("data_edition"),
                                  bytes=path.stat().st_size, counts=counts,
                                  stats={k: state[k] for k in ("facts", "documents", "chunks")})
                with info.open("x", encoding="utf-8") as f:
                    created_info = True
                    json.dump(descriptor, f, ensure_ascii=False, indent=2)
            except BaseException:
                if created_info:
                    info.unlink(missing_ok=True)
                path.unlink(missing_ok=True)
                raise
            if automatic:
                self._prune(descriptor)
            return descriptor

    def _prune(self, latest: dict) -> None:
        retained, size = 1, latest["bytes"]
        for item in self.catalog():
            if item["id"] == latest["id"] or item.get("automatic") is not True:
                continue  # 老清单没有分类，按手动快照保留。
            size += item["bytes"]
            retained += 1
            if retained > AUTO_KEEP or size > AUTO_BYTES:
                try:
                    self.delete(item["id"])
                except (OSError, ValueError):
                    logging.warning("无法清理自动快照 %s", item["id"], exc_info=True)

    def delete(self, key: str) -> dict:
        with self.kb._lock:
            path, info = self._files(key)
            if not path.is_file() or not info.is_file():
                raise ValueError("快照已不存在，请刷新列表")
            data = json.loads(info.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("id") != key:
                raise ValueError("快照编号与清单不一致")
            path.unlink()
            info.unlink()
            return {"ok": True}

    def catalog(self) -> list[dict]:
        with self.kb._lock:
            return self._catalog()

    def _catalog(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        items = []
        for path in sorted(self.root.glob("*.json"), reverse=True):
            try:
                db, info = self._files(path.stem)
                data = json.loads(info.read_text(encoding="utf-8"))
                if (isinstance(data, dict) and data["id"] == path.stem and db.is_file()
                        and isinstance(data.get("created"), str) and isinstance(data.get("stats"), dict)
                        and isinstance(data["stats"].get("facts"), int) and isinstance(data.get("bytes"), int)
                        and isinstance(data.get("sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", data["sha256"])):
                    data["automatic"] = data.get("automatic") is True
                    data["bytes"] = db.stat().st_size
                    items.append(data)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(items, key=lambda row: row["created"], reverse=True)

    def load(self, key: str) -> KnowledgeBase:
        with self.kb._lock:
            return self._load(key)

    def _load(self, key: str) -> KnowledgeBase:
        db, info = self._files(key)
        data = json.loads(info.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or key != data.get("id") or data.get("sha256") != _hash(db):
            raise ValueError("快照与校验清单不一致，恢复已取消")
        restored = KnowledgeBase(Path(":memory:"))
        try:
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as src:
                if validate(src) != data["counts"]:
                    raise ValueError("快照记录数量与清单不一致")
                src.backup(restored._conn)
            if validate(restored._conn) != data["counts"]:
                raise ValueError("恢复预演未通过")
            # 主库保存资料，收藏和最近查看属于用户。恢复时始终沿用当前偏好。
            for name in ("watchlist", "watch_seen"):
                restored.set_meta(name, self.kb.get_meta(name))
            return restored
        except Exception:
            restored.close()
            raise
