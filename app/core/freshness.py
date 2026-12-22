"""国服官网收录进度。只读取本机记录，不用探测网络，也不依赖模型。"""
import json
import re
import time
from datetime import date, datetime

from .player import CN

REVIEW_HOURS = 24
_TIMED = re.compile(
    r"版本|卡池|棋盘|UP池|池子|复刻|返场|维护|补偿|开服|停服|活动|更新公告|兑换码|礼包码|"
    r"预下载|前瞻|限时|截止|开池|现在|目前|今日|今天|最近|近期|最新|当[前期]|本期|"
    r"还能|还可|能抽|可抽|可以抽|还在|仍可|已过期|什么时候结束|什么时候上线", re.I)


def time_sensitive(question: str) -> bool:
    return bool(_TIMED.search(re.sub(r"\s+", "", question)))


def outcome(report: dict) -> str:
    if not (report.get("pages") or report.get("reused")):
        return "failed"
    return "partial" if report.get("errors") else "ok"


def _stamp(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 253402214400:
        return float(value)
    return 0.0


def read_result(kb, name="official_sync_result") -> dict:
    try:
        row = json.loads(kb.get_meta(name, "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(row, dict):
        return {}
    for k in ("checked_at", "success_at"):
        row[k] = _stamp(row.get(k))
    return row


def record_preview(active, work, report, changed, when):
    """变更未确认时仅工作副本能获得新的核对时间。取消时主库继续提示。"""
    state = outcome(report)
    old = read_result(active, "notice_review_result").get("success_at", 0)
    for target, pending in ((active, changed), (work, False)):
        status = "pending" if pending and state == "ok" else state
        target.set_meta("notice_review_result", json.dumps({
            "state": status, "checked_at": when,
            "success_at": when if status == "ok" else old,
        }))


def status(kb, now=None) -> dict:
    """核对的对象仅限国服公告。发布日、检查时间与完整核对时间彼此独立。"""
    now = time.time() if now is None else now
    with kb._lock:
        published = kb.latest_notice_date()
        attempts = [read_result(kb), read_result(kb, "notice_review_result")]
    latest = max(attempts, key=lambda item: item.get("checked_at", 0))
    state = latest.get("state", "")
    checked = latest.get("checked_at", 0)
    success = max(row.get("success_at", 0) for row in attempts)
    future = max(checked, success) > now + 60
    as_of = datetime.fromtimestamp(success, CN).strftime("%Y-%m-%d %H:%M") if success and not future else ""
    today = datetime.fromtimestamp(now, CN).date()
    try:
        days = (today - date.fromisoformat(published)).days
    except (TypeError, ValueError):
        days, published = None, ""
    if future or (days is not None and days < 0):
        reason = "本机时间与记录不符"
    elif state == "failed":
        reason = "上次未能核对官网"
    elif state == "partial":
        reason = "上次只核对了部分公告"
    elif state == "pending":
        reason = "官网有变更尚未入库"
    elif days is None:
        reason = "本机暂无带日期的国服公告"
    elif not success or state != "ok" or not checked or success > checked:
        reason = "本机尚未完整核对官网"
    elif now - success >= REVIEW_HOURS * 3600:
        reason = f"已超过 {REVIEW_HOURS} 小时未核对官网"
    elif days > 30:
        reason = "已核对官网，收录的公告距今已超过 30 天"
    else:
        reason = ""
    prefix = f"国服公告收录至 {published}。" if published else ""
    message = (f"{prefix}{reason}，资料可能过期。" if reason else
               f"{prefix}最近核对于 {as_of}（北京时间）。")
    return dict(notice_date=published, last_success=as_of, stale=bool(reason), reason=reason,
                last_preview=state if latest is attempts[1] and checked else "",
                label="可能过期" if reason else "已核对", message=message, hours=REVIEW_HOURS)
