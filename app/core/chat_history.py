"""本机轻量对话历史。

独立保存在数据目录的 `chat_history.json`，与 SQLite 知识库及快照彻底分离，
不会混入资料导出包（`/api/kb/export` / `nte-rag-data/1`），也不会触发数据库快照冲突。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import paths

HISTORY_FILENAME = "chat_history.json"
MAX_SESSIONS = 30
MAX_MESSAGES = 60
MAX_CONTENT_CHARS = 12000
MAX_FILE_BYTES = 2 * 1024 * 1024
_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,48}$")
_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _file_path() -> Path:
    return paths.data_dir() / HISTORY_FILENAME


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_SESSION_ID_RE.fullmatch(value))


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False
        ) as handle:
            tmp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class HistoryError(RuntimeError):
    """历史文件无法安全读取或写回。不得据此推断用户没有历史。"""


def _load_all() -> List[Dict[str, Any]]:
    path = _file_path()
    try:
        if path.is_symlink():
            raise HistoryError("本机对话历史指向链接，已停止读写。请检查 chat_history.json")
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise HistoryError("无法读取本机对话历史，原文件已保留。请检查 chat_history.json 的访问权限") from error
    if len(raw) > MAX_FILE_BYTES:
        raise HistoryError("本机对话历史超过 2 MB，已停止写入。请先备份并检查 chat_history.json")
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict) or payload.get("version", 1) != 1:
            raise ValueError
        items = payload.get("sessions")
        if not isinstance(items, list) or len(items) > MAX_SESSIONS:
            raise ValueError
        ids = set()
        for row in items:
            if not isinstance(row, dict) or not _valid_id(row.get("id")) or row["id"] in ids:
                raise ValueError
            ids.add(row["id"])
            messages = row.get("messages")
            if not isinstance(messages, list) or not 0 < len(messages) <= MAX_MESSAGES:
                raise ValueError
            for msg in messages:
                if (not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant")
                        or not isinstance(msg.get("content"), str)):
                    raise ValueError
    except (ValueError, RecursionError) as error:
        raise HistoryError("本机对话历史损坏或格式不受支持，原文件已保留。请先备份并检查 chat_history.json") from error
    return sorted(items, key=lambda row: str(row.get("updated_at") or ""), reverse=True)


def _save_all(sessions: List[Dict[str, Any]]) -> None:
    sessions.sort(key=lambda row: str(row.get("updated_at") or ""), reverse=True)
    trimmed = sessions[:MAX_SESSIONS]
    encoded = json.dumps({"version": 1, "sessions": trimmed}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # 若整体体积超出上限，先淘汰最旧会话直至符合限制。
    while len(encoded) > MAX_FILE_BYTES and len(trimmed) > 1:
        trimmed.pop()
        encoded = json.dumps({"version": 1, "sessions": trimmed}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_FILE_BYTES:
        raise ValueError("单条对话内容过长，超出本机历史存储上限")
    try:
        _atomic_write(_file_path(), encoded)
    except OSError as error:
        raise HistoryError("无法保存本机对话历史，请检查数据目录权限与可用空间") from error


def _summary(session: Dict[str, Any]) -> Dict[str, Any]:
    messages = session.get("messages") or []
    return {
        "id": session["id"],
        "title": str(session.get("title") or "未命名对话")[:80],
        "updated_at": str(session.get("updated_at") or ""),
        "count": len(messages),
    }


def _clean_text(value: Any, limit: int = MAX_CONTENT_CHARS) -> str:
    if value is None:
        return ""
    return str(value).replace("\x00", "")[:limit]


def _clean_citation(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    out: Dict[str, Any] = {}
    for key in ("index", "title", "url", "source_type", "basis", "published_at", "version", "summary_origin", "schedule_note", "preview"):
        if key in item:
            if key == "index":
                try:
                    out[key] = int(item[key])
                except (TypeError, ValueError):
                    continue
            else:
                out[key] = _clean_text(item[key], 1000)
    links = item.get("supporting_urls")
    if isinstance(links, list):
        out["supporting_urls"] = [_clean_text(u, 500) for u in links[:12] if isinstance(u, str)]
    return out


def _clean_message(item: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    role = item.get("role")
    if role not in ("user", "assistant"):
        return None
    content = _clean_text(item.get("content"), MAX_CONTENT_CHARS).strip()
    if not content and role == "user":
        return None
    rec: Dict[str, Any] = {"role": role, "content": content}
    if item.get("noModel"):
        rec["noModel"] = True
    if item.get("version_context"):
        rec["version_context"] = _clean_text(item.get("version_context"), 500)
    if role == "assistant":
        if "raw" in item:
            rec["raw"] = _clean_text(item.get("raw"), MAX_CONTENT_CHARS)
        if item.get("web_used"):
            rec["web_used"] = True
        if item.get("degraded"):
            rec["degraded"] = True
        if item.get("stopped"):
            rec["stopped"] = True
        if isinstance(item.get("meta"), list):
            rec["meta"] = [_clean_text(m, 120) for m in item["meta"][:10] if isinstance(m, str)]
        if isinstance(item.get("warnings"), list):
            rec["warnings"] = [_clean_text(w, 500) for w in item["warnings"][:10] if isinstance(w, str)]
        if isinstance(item.get("citations"), list):
            rec["citations"] = [c for raw in item["citations"][:24] if (c := _clean_citation(raw))]
        if isinstance(item.get("candidate_sources"), list):
            rec["candidate_sources"] = [c for raw in item["candidate_sources"][:24] if (c := _clean_citation(raw))]
        if isinstance(item.get("notice_freshness"), dict):
            nf = item["notice_freshness"]
            rec["notice_freshness"] = {
                "stale": bool(nf.get("stale")),
                "reason": _clean_text(nf.get("reason"), 160),
                "label": _clean_text(nf.get("label"), 40),
                "message": _clean_text(nf.get("message"), 400),
            }
        if isinstance(item.get("retrieval"), dict):
            rt = item["retrieval"]
            rec["retrieval"] = {
                "direct_answer": bool(rt.get("direct_answer")),
                "notice_list": bool(rt.get("notice_list")),
                "notice_answer": bool(rt.get("notice_answer")),
                "version_context": _clean_text(rt.get("version_context"), 500),
                "context_reduced": bool(rt.get("context_reduced")),
                "notice_freshness": rec.get("notice_freshness"),
            }
        if "question" in item:
            rec["question"] = _clean_text(item.get("question"), 4000)
    return rec


def list_sessions() -> List[Dict[str, Any]]:
    with _LOCK:
        return [_summary(row) for row in _load_all()]


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    if not _valid_id(session_id):
        return None
    with _LOCK:
        for row in _load_all():
            if row["id"] == session_id:
                return row
    return None


def save_session(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("对话记录格式不正确")
    raw_id = payload.get("id")
    if raw_id is not None and raw_id != "":
        if not _valid_id(raw_id):
            raise ValueError("对话编号格式不正确")
        session_id = str(raw_id)
    else:
        session_id = f"s-{int(time.time())}-{secrets.token_hex(4)}"

    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        raise ValueError("对话内容不能为空")
    messages = [m for item in raw_messages[-MAX_MESSAGES:] if (m := _clean_message(item))]
    if not messages:
        raise ValueError("没有可保存的有效消息")

    title = _clean_text(payload.get("title"), 80).strip()
    if not title:
        first_user = next((m["content"] for m in messages if m["role"] == "user" and m["content"]), "")
        title = (re.sub(r"\s+", " ", first_user)[:32] or "新对话")

    record = {
        "id": session_id,
        "title": title,
        "updated_at": _now_iso(),
        "messages": messages,
    }
    with _LOCK:
        sessions = [row for row in _load_all() if row["id"] != session_id]
        sessions.insert(0, record)
        _save_all(sessions)
    return _summary(record)


def delete_session(session_id: str) -> bool:
    if not _valid_id(session_id):
        return False
    with _LOCK:
        sessions = _load_all()
        remaining = [row for row in sessions if row["id"] != session_id]
        if len(remaining) == len(sessions):
            return False
        _save_all(remaining)
        return True


def clear_sessions() -> None:
    with _LOCK:
        _load_all()  # 损坏的文件不能被一次清空请求覆盖
        _save_all([])
