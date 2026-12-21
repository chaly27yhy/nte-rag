"""完整 SQLite 快照。磁盘路径完全由应用决定，不接受客户端指定的文件路径。"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .store import SCHEMA_VERSION, KnowledgeBase

_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{12}")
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
        if self.root.resolve().parent != self.kb.path.parent.resolve() or self.root.is_symlink():
            raise ValueError("快照目录不是本地资料目录")
        paths = self.root / (key + ".db"), self.root / (key + ".json")
        if any(p.is_symlink() or p.resolve().parent != self.root.resolve() for p in paths):
            raise ValueError("快照路径异常")
        return paths

    def create(self, reason: str = "手动备份") -> dict:
        key = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(6)
        path, info = self._files(key)
        self.root.mkdir(exist_ok=True)
        with self.kb._lock:
            with path.open("xb"):
                pass
            with closing(sqlite3.connect(path)) as out:
                self.kb._conn.backup(out)
                out.execute("PRAGMA journal_mode=DELETE")
                counts = validate(out)
            state = self.kb.stats()
            descriptor = dict(id=key, created=now(), reason=reason[:80], sha256=_hash(path),
                              edition=self.kb.get_meta("data_edition"), bytes=path.stat().st_size,
                              counts=counts, stats={k: state[k] for k in ("facts", "documents", "chunks")})
            with info.open("x", encoding="utf-8") as f:
                json.dump(descriptor, f, ensure_ascii=False, indent=2)
        return descriptor

    def catalog(self) -> list[dict]:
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
                    items.append(data)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(items, key=lambda row: row["created"], reverse=True)

    def load(self, key: str) -> KnowledgeBase:
        db, info = self._files(key)
        data = json.loads(info.read_text(encoding="utf-8"))
        if key != data.get("id") or data.get("sha256") != _hash(db):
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
