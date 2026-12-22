"""国服公告的可追溯排期。只从当前有效正文生成，资料包没有列出的版本也能工作。"""

from __future__ import annotations

import re
from datetime import date

from . import versioning

ARTICLE = re.compile(r"https://yh\.wanmei\.com/(?:m/)?news/[a-z]+/(\d{8})/(\d+)\.html")
_DAY = r"(?:(?:20\d\d)[年./-])?\d{1,2}(?:月|[./-])\d{1,2}日?"
_CLOCK = r"(?:[01]?\d|2[0-3])[:：][0-5]\d"
_AFTER = r"(?:版本)?(?:更新维护|更新|维护)(?:完成|结束)?后"
_RANGE = re.compile(
    rf"(?<!\d)(?P<first>{_DAY})(?P<at>{_CLOCK}|{_AFTER})"
    rf"(?:起)?(?:至|到|~|～|—|–|-)(?P<last>{_DAY})?(?P<end>{_CLOCK})(?!\d)"
)
_NAME = r"[「『“]([^「」『』“”\n]{1,20})[」』”]"
_ROLE = re.compile(r"(?:限定|全新|返场|复刻)*(?:s级|五星)角色" + _NAME, re.I)
_BOARD = re.compile(_NAME + r"(?:限定|返场)?(?:棋盘|卡池)")
_EVENT = re.compile(_NAME + r"(?:限时|全新|签到|版本)?(?:活动|说明)")
_DELAY = re.compile(r"延迟开服|延期开服|开服时间(?:相应|将)?(?:延迟|推迟|延期)|维护(?:时间)?(?:将|已)?延长")
_OPEN = re.compile(
    rf"(?:服务器|全平台|国服|版本)(?:现已于|已经于|已于)(?:北京时间)?(?P<day>{_DAY}|今日)?"
    rf"(?P<at>{_CLOCK})(?:正式)?(?:开服|开放|上线|完成维护)"
)
_CREDIT = re.compile(r"(更新维护|停服维护|维护|问题修复|修复)补偿[:为]?(?:环石[*×x]?(\d{1,6})|(\d{1,6})环石)(?!\d)")
_TAG = re.compile(r"前瞻|预告|预下载|预热|预约|抢先看")
_NEWS = re.compile(r"更新公告|维护|上线|开服|版本|开放|活动|开启|棋盘|卡池|延迟|延期|补偿|公测")


def _compact(text):
    return re.sub(r"\s+", "", text).replace("：", ":").replace("，", ",")


def _day(raw, anchor):
    parts = [int(n) for n in re.findall(r"\d+", raw)]
    try:
        if len(parts) == 3:
            return date(*parts).isoformat()
        if len(parts) == 2:
            return versioning.resolve_month_day(anchor, f"{parts[0]:02d}-{parts[1]:02d}")
    except ValueError:
        pass
    return ""


def _period(text, published, *, same_day=False):
    """末尾时间必须写明。只有明确的维护时段才允许省略结束日。"""
    found = list(_RANGE.finditer(text))
    if len(found) != 1:
        return None
    m = found[0]
    first = _day(m["first"], published)
    last = _day(m["last"], first) if m["last"] else (first if same_day else "")
    if not first or not last:
        return None
    # 排除误读成远期排期的月份、跨年误配和长段标题中混进的历史活动。
    delta = (date.fromisoformat(first) - date.fromisoformat(published)).days
    if not -45 <= delta <= 90 or (date.fromisoformat(last) - date.fromisoformat(first)).days > 150:
        return None
    condition = m["at"] if m["at"].endswith("后") else ""
    start = first if condition else first + " " + m["at"].zfill(5)
    end = last + " " + m["end"].zfill(5)
    return (start, end, condition) if start < end else None


def _lines(doc):
    # 切片保留了相邻重叠区。先拼回原文，避免同一金额或日期被识别两次。
    parts = []
    previous = ""
    for piece in doc["pieces"].values():
        n = min(500, len(piece), len(previous))
        while n >= 12 and not previous.endswith(piece[:n]):
            n -= 1
        parts.append(piece[n:] if n >= 12 else "\n" + piece)
        previous = piece
    body = "".join(parts)
    return [s.strip() for s in re.split(r"[\n\r]+|(?=[●◆【])", body) if s.strip()]


def _day_label(text):
    return text[5:10].replace("-", ".")


def _lead(kind, label, hint, question, lead, unit, note, points):
    return dict(order={"卡池": 1, "活动": 1, "补偿": 3}.get(kind, 2), label=label, hint=hint,
                question=question, lead=lead, unit=unit, note=note, points=points)


def _period_card(event):
    name = event["subjects"][0] if event["subjects"] else event["title"]
    kind = event["kind"]
    subject = name + "卡池" if kind == "卡池" else name
    start = event["start"]
    opening = f"{int(start[5:7])} 月 {int(start[8:10])} 日" + (event["condition"] or " " + start[11:])
    note = f"公告安排从 {opening} 开始，时间均为北京时间。"
    if kind == "卡池" and len(event["subjects"]) > 1:
        note = f"「{event['subjects'][1]}」限定棋盘于 {opening} 开启。"
    return dict(order=1, label=subject, hint="角色与截止时间" if kind == "卡池" else "活动截止时间",
                question=subject + "何时结束？", note=note)


def _period_events(lines, published):
    """排期只能绑定相邻标题，不能跨角色、活动、时装和折扣小节借用日期。"""
    for i, line in enumerate(lines):
        text = _compact(line)
        if not re.search(r"开放时间|开启时间|活动时间|卡池时间|棋盘时间|活动期间|活动时段", text):
            continue
        if re.search(r"时装|上架|折扣|售价|预下载|维护时间", text):
            continue
        context = line
        if text.endswith(("时间", "时间:", "时间】", "时段:", "期间:")) and i + 1 < len(lines):
            context += "\n" + lines[i + 1]
        interval = _period(_compact(context), published)
        if not interval:
            continue
        head = line if "「" in line else (lines[i-1] if i else "")
        if head != line and (len(head) > 72 or re.search(r"时装|上架|折扣|售价|预下载|开放条件|研募", head)):
            continue
        label = _compact(head)
        role, board, activity = _ROLE.search(label), _BOARD.search(label), _EVENT.search(label)
        excerpt = [head, context] if head != line else [context]
        if role or board or (re.search(r"卡池|限定棋盘", label) and re.search(_NAME, label)):
            if re.search(r"弧盘|折扣|时装|售价|上架", label):
                continue
            # 同段规则说明可补充棋盘名，后续未明示时间的返场角色不共享本期排期。
            if role and not board:
                for extra in lines[i+1:i+5]:
                    if re.match(r"[●◆【]", extra) or "时间:" in _compact(extra):
                        break
                    card = _BOARD.search(_compact(extra))
                    if card and role[1] in extra and "棋盘说明" in extra:
                        board = card
                        excerpt.append(extra.split("。")[0] + "。")
                        break
            name = (role or board or re.search(_NAME, label))[1]
            subjects = [name] + ([board[1]] if board and board[1] != name else [])
            yield "卡池", name + "限定棋盘", subjects, interval, "\n".join(excerpt)
        elif activity:
            yield "活动", activity[1], [activity[1]], interval, "\n".join(excerpt)


def extract(doc):
    """不信任导入包自报的来源。只为官网正文生成结构，其他内容仍按资料原有方式展示。"""
    url, published, title = doc["url"], doc["published"], doc["title"]
    meta = doc["meta"]
    match = ARTICLE.fullmatch(url)
    if (not match or not published or published != versioning.notice_date("", url)
            or meta.get("summary_origin") or meta.get("seeded")):
        return []
    if meta.get("connector") not in ("list", "official_sync"):
        return []
    lines = _lines(doc)
    if not lines or not versioning.same_region("国服", title + "\n" + "\n".join(lines)):
        return []
    headline = _compact(title)
    opening = _compact("".join(lines[:5]))[:550]
    ver = versioning.extract_version(headline) or versioning.extract_version(opening)
    items = []
    seen = set()

    def add(kind, name, subjects, text, period=("", "", ""), feature=None):
        signature = (kind, name, period)
        if signature in seen or len(items) >= 36:
            return
        seen.add(signature)
        entry = dict(key=f"cn-{match[2]}-{len(items)}", url=url, original_title=title, title=name,
                     published=published, version=ver, kind=kind, start=period[0], end=period[1],
                     condition=period[2], subjects=subjects, text=text[:650], ai=False, reviewed=False,
                     revises="", aliases=[], derived=True, content_hash=doc["digest"])
        if feature:
            entry["feature"] = feature
        if kind in ("卡池", "活动"):
            entry["feature"] = _period_card(entry)
        items.append(entry)

    if _TAG.search(headline):
        # 前瞻、预告和预下载也会复述维护与补偿。不能把它们提升为当前生效的更新公告。
        return []
    opened = _OPEN.search(opening)
    def confirms_delay(text):
        for m in _DELAY.finditer(text):
            if not re.search(r"(?:如若?|若|可能|没有|不会|并未|未|无需|取消|如有|如果)(?:出现|发生|再次)?$",
                             text[max(0, m.start()-8):m.start()]):
                return True
        return False
    delayed = confirms_delay(headline) or confirms_delay(opening)
    if opened and not re.search(r"预计|计划|原定|拟于|预定", opening[max(0, opened.start()-8):opened.start()]):
        day = published if opened["day"] == "今日" else _day(opened["day"] or "", published)
        if day and 0 <= (date.fromisoformat(published) - date.fromisoformat(day)).days <= 3:
            at = opened["at"].zfill(5)
            add("开服", "官网确认开服时间", ["开服", "维护"], "\n".join(lines[:5]),
                (day + " " + at, "", ""),
                _lead("开服", "实际开服", "官网确认时间", "这次实际几点开服？", _day_label(day), at,
                      "公告明确写出了开放时间。当前服务器状态以游戏内显示为准。",
                      [[_day_label(day), "开服日期"], [at, "实际开服"], [_day_label(published), "公告发布"]]))
    elif delayed:
        add("延期", "维护延长 · 实际开服时间待确认", ["维护", "开服", "延期"], "\n".join(lines[:7]),
            feature=_lead("延期", "实际开服", "延迟公告", "这次实际几点开服？", "实际时间", "待确认",
                          "官网已通知延迟开服。这篇公告没有确认实际开服时刻，请留意后续公告。",
                          [[_day_label(published), "延迟公告"], ["待公布", "实际开服"]]))
    else:
        for line in lines:
            unit = _compact(line)
            if not re.search(r"(?:维护|不停服更新)时间[:为]|进行(?:版本更新维护|停服维护|不停服更新)", unit):
                continue
            span = _period(unit, published, same_day=True)
            if not span or span[2]:
                continue
            start, end, _ = span
            label = "不停服更新" if "不停服" in headline + unit else "计划维护"
            add("维护", label + "时段", [label, "维护"], line, span,
                _lead("维护", label, "官网原定时段", "这次计划何时" + ("更新" if label == "不停服更新" else "维护") + "？",
                      _day_label(start), start[11:] + " 起", "结束时间为公告原计划，实际进度以后续公告为准。",
                      [[_day_label(start), "计划日期"], [start[11:], "计划开始"], [end[11:], "计划结束"]]))
            break
        credits = {}
        proof = []
        for raw in lines:
            if any(key in raw for key in ("补偿领取条件", "发放时间")):
                proof.append(raw[:120])
            for m in _CREDIT.finditer(_compact(raw)):
                kind = "修复" if "修复" in m[1] else "维护"
                credits.setdefault(kind, set()).add(m[2] or m[3])
                proof.append(raw[:120])
        if "维护" in credits and all(len(values) == 1 for values in credits.values()):
            amount = next(iter(credits["维护"]))
            fix = next(iter(credits["修复"])) if "修复" in credits else ""
            note = f"维护补偿为 {amount} 环石。" + (f"另列问题修复补偿 {fix} 环石。" if fix else "")
            add("补偿", "维护补偿", ["维护补偿", "环石"], "\n".join(dict.fromkeys(proof)),
                feature=_lead("补偿", "维护补偿", "分项金额与条件", "维护补偿是多少？", amount, "环石",
                              note + "领取条件见公告依据。",
                              [[amount, "维护补偿"], [fix or "未列明", "修复补偿"], [_day_label(published), "公告发布"]]))
        for kind, name, subjects, span, evidence in _period_events(lines, published):
            add(kind, name, subjects, evidence, span)
        assigned = {e["subjects"][0] for e in items if e["kind"] == "卡池"}
        for i, line in enumerate(lines[:-1]):
            role = _ROLE.search(_compact(line))
            if not role or role[1] in assigned or not re.search(r"返场|复刻", line):
                continue
            details = lines[i+1]
            board = _BOARD.search(_compact(details))
            if board and role[1] in details and "棋盘说明" in details:
                add("返场", role[1] + "返场棋盘", [role[1], board[1]], line + "\n" + details.split("。")[0] + "。")
    if not items and _NEWS.search(headline):
        # 模板变动或只有普通消息时，优先呈现公告及其发布日期，不从正文猜日期、奖励和角色。
        short = re.sub(r"^《异环》\s*", "", title).strip()
        excerpt = "\n".join(lines[:8])[:500]
        add("公告", title, [], excerpt, feature=_lead(
            "公告", "近期公告", "查看官网原文", "最近有什么新公告？", _day_label(published), "发布",
            short[:55] + ("…" if len(short) > 55 else "") + "。详情见公告原文。",
            [[_day_label(published), "公告发布"], ["见原文", "具体安排"]]))
    return items


def link_revisions(events):
    """没有版本号的延期公告须匹配唯一同日维护。只关联已有证据，不推算实际开服。"""
    plans = [e for e in events if e["kind"] == "维护" and e["start"] and "不停服" not in e["title"]]
    changes = sorted((e for e in events if e.get("derived") and e["kind"] in ("延期", "开服")),
                     key=lambda e: (e["published"], e["kind"] == "开服", e["key"]))
    latest = {e["revises"]: e for e in events if e["revises"]}
    for row in changes:
        when = (row["start"] or row["published"])[:10]
        candidates = [p for p in plans if p["start"][:10] == when
                      and (not row["version"] or row["version"] == p["version"])]
        if len(candidates) != 1:
            continue
        plan = candidates[0]
        other = latest.get(plan["key"], plan)
        if other["published"] > row["published"] or other["kind"] == "开服":
            continue
        row["version"] = plan["version"]
        row["revises"] = other["key"]
        row["feature"]["related_key"] = other["key"]
        latest[plan["key"]] = row
        if row["kind"] == "延期" and plan["end"]:
            row["feature"]["points"] = [
                [plan["start"][11:], "计划开始"], [plan["end"][11:], "原定结束"], ["待公布", "实际开服"]]
            for gift in events:
                if gift["kind"] == "补偿" and gift["url"] == plan["url"] and gift.get("feature"):
                    gift["feature"]["related_key"] = row["key"]


def home(events, day):
    """把有依据且仍有用的版本问题排在前面。已截止的条目仅留时间线。"""
    available = []
    for event in events:
        if event["state"] in ("已截止", "已修订") or not event["published"] or event["published"] > day:
            continue
        if not event["end"] and (date.fromisoformat(day)-date.fromisoformat(event["published"])).days > 45:
            continue
        if (not event.get("feature") and event["kind"] in ("活动", "卡池")
                and event["start"] and event["end"] and event["subjects"]):
            event["feature"] = _period_card(event)
        if event.get("feature"):
            available.append(event)
    if not available:
        return []
    # 版本号按数字比较。前瞻不覆盖正式排期，新版原文没有明确时段时显示公告卡。
    newest = max((e["version"] for e in available if e["version"]), default="", key=versioning.version_sort_key)
    latest = max((e["published"] for e in available if e["version"] == newest), default="")
    current = [e for e in available if e["version"] == newest or (not e["version"] and e["published"] >= latest)]
    selected = []
    # 同一版可能多次维护。较早的延期通知不能挤掉新近的维护公告。
    maintenance = next((x for x in current if x["kind"] in ("开服", "延期", "维护")), None)
    for kind in ("卡池", "开服", "延期", "维护", "补偿", "活动", "公告"):
        rows = [r for r in current if r["kind"] == kind]
        if not rows:
            continue
        if kind in ("开服", "延期", "维护") and maintenance and kind != maintenance["kind"]:
            continue
        rows.sort(key=lambda e: (e["state"] == "未到开始日", e["end"] or "9999", e["key"])
                  if e["kind"] in ("活动", "卡池") else (False, "", ""))
        selected.append(rows[0])
    if not selected:
        return []
    if selected[0]["kind"] != "卡池":
        last_day = max(x["published"] for x in current)
        selected.sort(key=lambda e: (e["kind"] != "活动", e["published"] != last_day))
    # 不把标题不同的三个卡片挤成四个按钮。没有排期时显示最新有依据的一篇。
    return [e["key"] for e in selected[:3]]


_WHEN = r"(?:现在|目前|当前|这期|当期|今天|今日|本期|本次|最近|近期|这次|最新|现阶段|这会儿|本周|这周)"
_LIST = r"(?:还?都?有(?:哪些|什么|啥|谁|哪几个|哪些人)|是(?:谁|什么|哪些|哪几个)|有没有|都有谁|都有啥)"
_RERUN = re.compile(r"([\u4e00-\u9fffA-Za-z0-9=#]{1,12}?)的?(?:复刻|返场)(?:卡池|棋盘)?(?:的)?"
                     r"(?:(?:什么时候|何时|哪天|几号|几点)(?:结束|开始|截止|开启)|(?:结束|开始|截止)时间|到(?:几号|哪天|什么时候))")


def live_intent(question, scope):
    """只接受明确询问国服当期排期的单问，缺少时段时也不能回退到历史全文命中。"""
    if (scope.targets or scope.upcoming or scope.previous or scope.snapshot_day or scope.dates or scope.event_days
            or scope.region not in ("", "国服") or len(question) > 100):
        return ""
    q = _compact(question).rstrip("呢啊吗呀?!？。！")
    q = re.sub(r"^(?:请问|帮我看下|《?异环》?|国服){1,4}", "", q)
    q = re.sub(rf"^{_WHEN}(?:的|版本的?)?", "", q)
    if re.fullmatch(rf"(?:(?:{_LIST}|哪些)?(?:正在进行的?|进行中的?|能参加的?|限时|活跃)?活动"
                    rf"(?:{_LIST}|正在进行中?|还在进行中?|还能参加|列表|一览)?)", q):
        return "活动"
    if re.fullmatch(rf"(?:(?:都|还)?(?:能|可|可以)?抽(?:谁|到谁|到?哪些角色|什么角色|哪几位)|"
                    rf"(?:{_LIST})?(?:限定)?(?:角色)?(?:卡池|棋盘|池子|up池|up角色|up)(?:里|中|的)?"
                    rf"(?:{_LIST}(?:角色|人)?|(?:可以|能)?抽(?:谁|啥)|什么时候结束|何时结束|几号结束|到哪天|结束时间)?)", q, re.I):
        return "卡池"
    if match := _RERUN.fullmatch(q):
        return "返场/" + match[1]
    if match := re.fullmatch(r"([\u4e00-\u9fffA-Za-z0-9=#]{1,12}?)(?:什么时候|何时|哪天|几号)(?:复刻|返场)", q):
        return "返场/" + match[1]
    return ""


_POOL_PREFIX_WORDS = (
    "《异环》", "《异环", "异环》", "能抽谁", "有哪些", "请问", "异环", "国服", "版本",
    "目前", "最新", "当前", "当期", "本期", "这个", "本次", "这次", "这期", "现在", "今天",
    "限定", "角色", "有谁", "什么", "版", "的",
)
_POOL_SUFFIX_WORDS = (
    "什么时候", "哪几位", "哪些", "什么", "角色", "哪位", "何时", "几号", "几点", "哪天",
    "结束", "截止", "开始", "开启", "时间", "的", "是", "到", "有", "都", "能", "谁",
    "抽", "里", "呢", "?", "？", "。",
)
def _match_version_head(q: str, pos: int) -> int:
    n = len(q)
    i = pos + 1 if pos < n and q[pos] in ("v", "V") else pos
    d1 = i
    while i < n and "0" <= q[i] <= "9":
        i += 1
    if i == d1 or i >= n or q[i] != ".":
        return -1
    i += 1
    d2 = i
    while i < n and "0" <= q[i] <= "9":
        i += 1
    return i if i > d2 else -1


def _is_generic_pool_query(q: str) -> bool:
    pos, n = 0, len(q)
    while pos < n:
        if q.startswith("卡池", pos) or q.startswith("棋盘", pos):
            rest = pos + 2
            while rest < n:
                matched = False
                for w in _POOL_SUFFIX_WORDS:
                    if q.startswith(w, rest):
                        rest += len(w)
                        matched = True
                        break
                if not matched:
                    break
            if rest == n:
                return True
        ver_end = _match_version_head(q, pos)
        if ver_end >= 0:
            pos = ver_end
            continue
        matched = False
        for w in _POOL_PREFIX_WORDS:
            if q.startswith(w, pos):
                pos += len(w)
                matched = True
                break
        if not matched:
            return False
    return False


def _has_server_open_phrase(q: str) -> bool:
    idx = q.find("服务器")
    return idx >= 0 and "开放" in q[idx + 3:]


def answer(question, scope, subject, events, now):
    """仅接管能与官网小节一一对上的单问。交叉版本、比较和区服查询保留原有检索。"""
    q = _compact(question)
    if (len(q) > 100 or len(scope.targets) > 1 or scope.upcoming or scope.previous or scope.snapshot_day or scope.dates
            or scope.event_days or scope.region not in ("", "国服") or not versioning.same_region("国服", q)
            or re.search(r"\d{1,2}月\d{1,2}|\d{1,2}[/-]\d{1,2}|\d{1,2}\.\d{1,2}日|20\d\d年|[?？!！。；;].+", q)
            or re.search(r"对比|分别|时装|折扣|上架|武器|弧盘|上半|下半|第.期|上期|下期|前瞻|预告|多久|几天|几小时|之前|上次|去年", q)):
        return None
    candidates = [e for e in events if e["state"] != "已修订" and e["published"] and e["published"] <= now[:10]
                  and (e.get("derived") or e.get("source_url"))
                  and (not scope.targets or e["version"] in scope.targets)]
    def reply(heading, *rows):
        return heading, [dict(source_type="official", text=r["text"], title=r["original_title"], url=r["url"],
                               published_at=r["published"], version=r["version"], version_order=i,
                               relevance=1.0, extraction="summary" if r["ai"] else "official_section", status="active")
                         for i, r in enumerate(rows)]

    intent = live_intent(question, scope)
    if intent in ("活动", "卡池"):
        periods = [r for r in candidates if r["kind"] == intent and r["start"] and r["start"] <= now < r["end"]]
        if not periods:
            return f"本机没有覆盖当前时间的国服{intent}排期，无法确认现在有哪些{intent}。可到「联网更新」核对官网，或在游戏内查看。", []
        periods.sort(key=lambda r: r["end"])
        # 未单列时间的返场只能作补充，不能共享其他角色的排期。
        others = [r for r in candidates if intent == "卡池" and r["kind"] == "返场"
                  and any(r["url"] == p["url"] for p in periods[:5])][:max(0, 5 - len(periods))]
        heading = f"截至 {now}，以下{intent}仍在公告时段内（北京时间）。"
        if len(periods) > 5:
            heading = f"按本机收录的国服公告，以下是最早截止的 5 个{intent}（北京时间）。"
        lines = [f"- {r['title']}，至 {r['end']}" for r in periods[:5]]
        if any(r["condition"] and r["start"][:10] == now[:10] for r in periods[:5]):
            lines.append("标注为更新后开放的内容，还需等维护完成。")
        if others:
            lines.append("另有返场公告未单列时段，是否开放请以游戏内为准。")
        return reply(heading + "\n\n" + "\n".join(lines), *periods[:5], *others)
    if intent.startswith("返场/"):
        name = intent.split("/", 1)[1]
        found = next((r for r in candidates if r["kind"] in ("卡池", "返场")
                      and name in r["subjects"] and any(name in part and re.search(r"复刻|返场", part)
                          for part in re.split(r"[。；\n，,]", r["text"]))), None)
        if not found:
            return f"本机公告没有明确列出{name}的返场排期，无法确认起止时间。", []
        if not found["start"] or not found["end"]:
            return reply("公告提到了该角色的返场，但未单独写明这张棋盘的起止时间。", found)
        candidates = [found]
        subject = name
        q = "卡池结束时间"
    if not candidates:
        return None

    latest = max((e["version"] for e in candidates if e["kind"] not in ("前瞻", "预下载") and e["version"]),
                 key=versioning.version_sort_key, default="")
    recent = [e for e in candidates if e["version"] == latest and e["kind"] not in ("前瞻", "预下载")]
    if not scope.targets:
        recent = [e for e in recent if e["end"] and e["end"] > now or
                  (date.fromisoformat(now[:10]) - date.fromisoformat(e["published"])).days <= 45]
    latest_label = f"国服 {latest} 版" if latest else "国服"
    if not scope.targets and re.search(r"维护|补偿|修复|延期|开服|停服|服务器", q):
        # 版本中途的单次维护经常不写版本号，按最近同组公告回答，避免套用上次大版本的补偿。
        maintenance = [e for e in candidates if e["kind"] in ("开服", "延期", "维护", "补偿")
                       and (date.fromisoformat(now[:10]) - date.fromisoformat(e["published"])).days <= 45
                       and "不停服" not in e["title"]]
        if maintenance:
            first = maintenance[0]
            latest_label = f"国服 {first['version']} 版" if first["version"] else "国服"
            sources = {first["url"]}
            if first.get("related"):
                sources.add(first["related"]["url"])
            recent = [e for e in maintenance if e["url"] in sources or e.get("related", {}).get("url") in sources]
    if scope.current and scope.field == "overview" and re.fullmatch(
            r"(?:请问|《?异环》?|国服|目前|现在|当前|最新|现行|的|是|什么|版本?|几|哪个|名称?|叫|多少|更新|到|了|新|内容|有|哪些|[呢吗呀?？。])+", q):
        releases = [r for r in recent if latest and "更新公告" in r["original_title"] and
                    "不停服" not in r["original_title"]]
        if not releases:
            return None
        order = {"卡池": 0, "活动": 1, "维护": 2, "公告": 3}
        highlights = sorted(releases, key=lambda r: (order.get(r["kind"], 4), r["state"] == "已截止"))
        return reply(f"本机最近收录的国服版本更新公告是 {latest}，发布于 {releases[0]['published']}。"
                     "仅凭公告无法确认服务器此刻运行的版本。", *highlights[:3])
    if re.search(r"卡池|棋盘|UP池|池子", q, re.I):
        q = re.sub(r"UP池|池子", "卡池", q, flags=re.I)
        if not scope.active_period and not re.search(
                r"截止|开始|开启|时间|几号|结束|什么时候|到哪天|何时|有哪些|有谁|是谁|什么角色|哪几|抽谁|哪位", q):
            return None
        if subject:
            names = re.split(r"以及|和|与|、", subject.casefold())
            rows = [e for e in candidates if e["kind"] in ("卡池", "返场")
                    and all(n in {s.casefold() for s in e["subjects"]} for n in names)]
        else:
            # 没有对应角色时，不能把本期任意卡池的结束时间答给另一位角色。
            if not _is_generic_pool_query(q):
                return None
            rows = [e for e in recent if e["kind"] == "卡池" and (
                (scope.targets and not scope.active_period) or e["start"] <= now < e["end"])]
        if not rows:
            return None
        event = rows[0]
        if event["kind"] == "返场":
            return reply("公告提到了该角色的返场，但未单独写明这张棋盘的起止时间。", event)
        if re.search(r"有哪些|有谁|是谁|什么角色|哪几|抽谁|哪位|卡池是什么|(?:卡池|棋盘)[?？。]?$", q):
            other = [r for r in recent if r["kind"] == "返场" and r["url"] == event["url"]]
            caution = "返场棋盘若未单列时段，请以游戏内为准。" if other else ""
            return reply("以下为公告中列出的限定角色。" + caution, *rows[:3], *other[:2])
        if len({(r["start"], r["end"]) for r in rows}) > 1:
            return reply("公告列出的棋盘时段不同，请按角色核对具体时间。", *rows[:4])
    elif re.search(r"补偿|环石", q) and re.search(r"维护|更新|修复|延迟|延期", q):
        gifts = [r for r in recent if r["kind"] == "补偿"]
        delays = [r for r in recent if r["kind"] == "延期" and re.search(r"追加|补偿", r["text"])]
        if not gifts and not delays:
            return None
        if re.search(r"延迟|延期|延长|追加", q):
            if not delays:
                return None
            return reply("延期追加以延迟通知为准，不能从原计划推算最终金额。", *delays[:1], *gifts[:1])
        note = "延期追加需满足对应条件，不能从原计划推算最终金额。" if delays else ""
        return reply("公告按项目说明了补偿。" + note,
                     *(gifts[:1] + delays[:1]))
    elif (re.search(r"开服|维护|停服", q) or _has_server_open_phrase(q)) and re.search(r"实际|几时|几点|何时|什么时候|延迟|延期|时间|开了吗|开服了|结束", q):
        if re.search(r"原定|计划|预定|原本", q):
            original = next((r for r in events if r["kind"] == "维护" and "不停服" not in r["title"]
                             and any(r["url"] == x["url"] or r["key"] == x["revises"] for x in recent)), None)
            if not original:
                return None
            later = [x for x in recent if x["revises"] == original["key"]]
            return reply("以下是公告原定的维护时段，实际开服时间需另行确认。", original, *later[:1])
        plan = next((r for r in recent if r["kind"] in ("开服", "延期", "维护") and "不停服" not in r["title"]), None)
        if not plan:
            return None
        if plan["kind"] == "开服":
            return reply(f"{latest_label}公告确认的开放时间为 {plan['start']}（北京时间）。", plan)
        if plan["kind"] == "延期":
            original = [e for e in events if e["key"] == plan["revises"] and e["kind"] == "维护"]
            return reply(f"{latest_label}的延迟通知未确认实际开服时刻。原计划不能证明服务器何时开放。",
                         plan, *original[:1])
        return reply(f"{latest_label}仅有维护安排，未确认实际开服时刻。", plan)
    elif re.search(r"何时|时间|结束|截止|几号|几点|开启|什么时候|到哪天", q):
        event = next((r for r in candidates if r["kind"] == "活动" and r["end"] and r["subjects"]
                      and r["subjects"][0] in q), None)
        if not event:
            return None
    else:
        return None
    start = event["start"] + (" " + event["condition"] if event["condition"] else "")
    state = {"已截止": "该排期已截止。", "未到开始日": "尚未到公告开始时间。"}.get(event["state"], "")
    return reply(f"{event['title']}的公告时段为 {start} 至 {event['end']}（北京时间）。{state}", event)
