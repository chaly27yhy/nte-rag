"""给问答检索限定游戏版本。版本覆盖先于相关性，缺失时不回借另一版的证据。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone

from . import versioning
from .chunk import normalize, summarize, tokenize_query
from .versioning import OTHER_SERVER as _OTHER_SERVER
from .versioning import VERSION_NUMBER, version_sort_key


# 1.1 ≠ 1.10。不要从日期、倍率、百分比和伤害小数中截出版本号。
_NUMBER = re.compile(rf"(?<![\d.]){VERSION_NUMBER}")
_UNIT = re.compile(
    r"^(?:[%‰°×]|倍|秒|米|公里|小时|分钟|点|万|亿|元|级|阶|个(?!性)|天(?!赋|气|梯)"
    r"|日(?!服|常|程|历|语|配)|月(?!卡|票|度)|年|(?:kg|ms|km|m|s|x|w|gb|mb)(?![a-z]))"
)
_METRIC = re.compile(r"(?:倍率|伤害|暴击率|概率|系数|冷却|持续|攻击力|生命值|价格|售价|坐标|日期)(?:是|为|有|达到|增加|提高|[:：])?$")
_PREFIX = re.compile(r"(?:版本号?|(?<![a-z])v(?:er(?:sion)?\.?)?|异环[》」]?|国服|国际服|nte)[:：]?$")
_SUFFIX = re.compile(
    r"^(?:版|前瞻|更新|上线|开服|开启|正式|首期|卡池|棋盘|维护|·|[「『]"
    r"|(?:将|已(?:经)?|计划|预计|定)?(?:于|在)\d+(?:年|月|[-./])|(?:已|将)(?:正式)?(?:上线|更新|开启))"
)
_CURRENT = re.compile(
    r"(?:最新|当前|目前|现在|最近(?:一次)?|下(?:一?个)?|新)(?:的)?(?:游戏)?版本"
    r"|版本(?:号)?(?:现在|目前|最新)|(?:当前|现在|目前|最新).{0,12}(?:版本|哪一?版|几[.点]几)"
    r"|(?:这|本|下一?)版(?:本)?(?:的|卡池|角色|活动|维护|叫|是|有|更新)"
    r"|(?:当前|现在|目前|最新).{0,6}(?:几版|几代版本|卡池|限定棋盘)"
    r"|(?:异环|国服|游戏|当前|现在|目前|最新)(?:已经|都)?更新到(?:几(?:点几)?|多少)(?=了|啦|呢|啊|吗|[?。!]|$)"
    r"|现版本|这个版本|这次版本"
)
_POOL = re.compile(r"卡池|棋盘|角色池|常驻池|限定池|up池|池子|研募|返场|复刻")
_PERIOD_QUERY = re.compile(rf"{_POOL.pattern}|活动|签到|限时|折扣")
_ACTIVE_TIME = re.compile(
    rf"(?:现在|当前|目前|今天|本期|这期|这次|当期|本周|最新|正在开放|正在进行)(?:的|开放的|正在开放的)?(?:限定)?(?:{_PERIOD_QUERY.pattern})"
    rf"|(?:{_PERIOD_QUERY.pattern})(?:现在|当前|今天|目前|正在)"
)
_UPCOMING = re.compile(r"下一?个?的?(?:游戏)?版本|下一版")
_AFTER_VERSION = re.compile(rf"(?<![\d.])({VERSION_NUMBER})(?:版本?)?(?:之|以)?后的?(?={_UPCOMING.pattern})")
_PREVIOUS = re.compile(r"上(?:一?个|一)版本?|前一(?:个)?版本?|\d(?:版本?)?(?:之前|以前)(?:是|的)?(?:哪一?个?)?版本?")
_NAME = re.compile(r"版(?:本)?(?:的)?(?:正式)?(?:名|叫|标题)|叫(?:什么|啥)|名称|名字|名为|版本标题")
_WHEN = re.compile(r"什么时|啥时|何时|几时|哪天|几[月号日点]|哪一?天|时间|日期|多久|何日|何年")
_LAUNCH = re.compile(r"上线|更新|开服|开放|开启|实装|发布|维护|几号出|什么时候出|啥时候出|哪天出|何时出|几号来")
_NOTICE_POSTED = re.compile(r"(?:公告|前瞻|预告|回顾).{0,20}(?:发布|发表|发的|发出)|(?:发布|发表|发出)(?:的|了)?(?:公告|前瞻|预告)")
_PREVIEW = re.compile(r"前瞻|版本预告")
_STATUS = re.compile(
    r"(?:已(?:经)?|到底|实际|是否|有没有|现在|确认).{0,6}(?:上线|开服|开放|实装|更新|开了|能玩)"
    r"|(?:上线|开服|开放|实装|更新|开)(?:了[么吗嘛没?]|没|没有)"
)
_CONFIRMED = re.compile(
    r"(?:版本(?:「[^」]{1,32}」)?|国服|服务器|全平台|开服公告[:：])"
    r"(?:已经?|现已)(?:于[\d年月日:./\-]+)?(?:正式|完成)?(?:上线|开服|实装|开放|开启|更新完毕)"
    r"|(?:更新维护|停服维护|版本更新|维护工作)(?:现)?已(?:经)?(?:完成|结束)"
)
_TOPIC = re.compile(
    rf"{_POOL.pattern}|活动|盲盒|签到|角色|时装|折扣|任务|弧盘|补偿|福利|不停服|修复|礼包|奖励|剧情|副本|保底|截止|结束"
    r"|面板|攻击|生命|伤害|售价|装备|技能|生日|属性|效果|经验|概率|兑换|返场|复刻|预约|角色池|常驻池|限定池"
)
_COMPARE = re.compile(r"对比|比较|相比|区别|差别|差异|不同|变化|哪个新|哪个先|先后|顺序|vs")
_DAY = re.compile(r"(?<!\d)(?:(?:(20\d\d)年)?(\d{1,2})月(\d{1,2})(?!\d)(?:日|号)?|(20\d\d)[-./](\d{1,2})[-./](\d{1,2})(?!\d))")
_RELATIVE_DAYS = {"前天": -2, "昨天": -1, "今天": 0, "明天": 1, "后天": 2}
_WHICH_VERSION = re.compile(r"(?:哪一?个?(?:游戏)?版(?:本)?|什么版本)(?:号)?(?:呢|啊)?[?。,;!、]")
_CLOCK_QUESTION = re.compile(r"几点|几时几分|具体到.*(?:时|分)")
_REAL_OPEN_QUERY = re.compile(r"(?:实际|最终).{0,8}(?:开服|上线)|(?:开服|上线).{0,5}(?:实际|最终)")
_POSTPONED = re.compile(r"(?:延迟|延期|推迟)开服|开服时间(?:相应|将)?(?:延迟|延期|推迟)")
_CLOCK_TIME = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3])(?::[0-5]\d|[点时](?!间|长|装|代))")
_OPEN_CLOCK = re.compile(
    rf"(?:服务器|版本|全平台|国服)(?:已于|已经于|现已于)(?:北京时间)?[\d年月日./-]*{_CLOCK_TIME.pattern}(?:正式)?(?:开服|上线)"
    rf"|(?:^|[。!;,\n])(?:国服|服务器)?实际(?:开服|上线)时间(?:为|是|:)(?:北京时间)?[\d年月日./-]*{_CLOCK_TIME.pattern}"
)
_EVENT_CLOCK = re.compile(
    r"(?:每日|每天|均|分别)?(?:于|从|自)?(?:北京时间|当地时间|服务器时间)?"
    rf"(?:凌晨|清晨|早上|上午|中午|午后|下午|傍晚|晚上|夜间)?{_CLOCK_TIME.pattern}(?:[0-5]?\d分|:[0-5]\d)?"
)
_EVENT_WINDOW = re.compile(rf"{_EVENT_CLOCK.pattern}(?:(?:到|至|~|～|—|–|-){_EVENT_CLOCK.pattern})?")
_EVENT_ACTION = re.compile(
    r"整?(?:起|开始)?(?:将|会)?(?:准时|准点|按时|如期|如约|同步|陆续|限时)?"
    r"(?:正式|暂时|重新)?(?:开放|开启|关闭|结束|截止|开始|恢复)?(?:玩法入口|入口)?"
)
_EVENT_BOUNDARY = re.compile(r"[。；;!?,，]")
_MAINTENANCE_QUERY = re.compile(r"维护.{0,6}(?:时间|时段|时长|多久|多长|几个?小时|几点|几时)")
_MAINTENANCE_RANGE = re.compile(
    rf"{_CLOCK_TIME.pattern}(?:到|至|~|～|—|–|-){_CLOCK_TIME.pattern}|"
    r"(?:预计|持续|历时|耗时|时长(?:约|为)?|约|维护)\d+(?:\.\d+)?(?:个?小时|分钟)"
)
_RELEASE_NAME = re.compile(
    r"(?:版(?:本)?(?:的)?(?:正式)?(?:名(?:称)?(?:为|是|:)?|叫)?|\d\.\d{1,3})[「『“\"《][^」』”\"》\n]{1,40}[」』”\"》]"
    r"|版本(?:名(?:称)?|标题)(?:为|是|:)(?!未知|待定|暂|尚|未|不|什么|[?？])\w{2,}"
)
_RELEASE_ACTION = re.compile(r"上线|版本(?:更新|维护|开启|开放)(?!公告|说明|预告|内容)|开启(?:全新)?\d|开服|正式开放|公测")
_UNKNOWN_SCHEDULE = re.compile(
    r"(?:国服|上线|开服|实装|更新|开放|公测)(?:的|日期|时间|安排|日程|具体|尚|暂|仍|待){0,5}"
    r"(?:未(?:定|确认|确定|公布|公开)|待定|另行通知|未知|不确定)"
)
_OTHER_SCHEDULE = re.compile(
    r"截止|截至|领取|待定|另行通知|未(?:定|公布|确定)|发布(?:了)?(?:前瞻|公告)|结束时间"
    r"|活动|时装|服装|棋盘|卡池|研募|礼包|补偿|道具|盲盒|新角色"
)
_QUOTED = re.compile(r"[「『“\"《]([^」』”\"》]{1,40})[」』”\"》]")
_FIRST_PHASE = r"上半|首期|第一期|第1期|一期卡池"
_SECOND_PHASE = r"下半|第二期|第2期|二期卡池"
_PHASE = re.compile(rf"{_FIRST_PHASE}|{_SECOND_PHASE}|中期")
_FIELD_GROUPS = (
    _POOL.pattern, r"返场|复刻", r"常驻池|常驻棋盘", r"补偿", r"修复", r"保底", r"折扣|售价|价格",
    r"攻击力|面板攻击|初始攻击", r"生命值|血量|初始生命", r"活动|限时", r"弧盘|阶效果",
    r"不停服", r"(?<!不)停服", r"新角色|新增.{0,5}角色|登场角色",
    _FIRST_PHASE, _SECOND_PHASE, r"中期",
    r"技能", r"预约", r"生日|出生日期", r"月卡", r"日常", r"天赋", r"个性服饰",
)
_FIELDS = tuple(re.compile(group) for group in _FIELD_GROUPS)
_IGNORED = set(tokenize_query("异环 国服 版本 游戏 请问 什么时候 是什么 多少 哪些 有什么 这个 怎么 可以 以及 谢谢"))
_LEVEL = re.compile(r"(\d+)阶")
_TAG_LEVEL = re.compile(r"弧盘阶数[:：]\s*(\d+)")
_RELEASE_ONLY = re.compile(r"(?:异环|国服|版本?|v|ver\.?|[?。！!]|《|》|\s)*")
_BARE_SWITCH = re.compile(rf"(?:那(?:么)?[,]?)?(?:国服|{_OTHER_SERVER.pattern})?(?:v|版本)?{VERSION_NUMBER}(?:版本?)?(?:呢|怎么样)?[?。!]?")
_SUBJECT = re.compile(
    rf"{_POOL.pattern}|维护补偿|更新补偿|补偿|福利|新?活动|新?角色|时装|前瞻|更新内容|维护"
)
# 只补全由已知话题、问法和语气词组成的短句。出现新专名（如「薄荷」）即切换话题。
_FOLLOWUP_WORD = re.compile(
    rf"{_SUBJECT.pattern}|{_PHASE.pattern}|什么时候|什么时间|啥时候|几月|几日|几号|几点|几分|"
    r"哪天|何时|几时|多久|日期|时间|上线|开服|更新|实装|开放|开始|开启|结束|截止|"
    r"名单|名字|名称|标题|哪些|多少|什么|谁|啥|叫|能玩|(?:怎么|如何)领取?"
)
_FILLER = re.compile(
    r"那么|这个版本|该版本|本版|这版|这次|这期|同期|版本|请问|具体|大概|到底|已经|现在|可以|限定|"
    r"[那它的是了没会才都能有哪些里人到给送抽开出来玩拿呀吗啊呢嘛么,?。!]"
)


def _numbers(text: str, *, question: bool = False) -> tuple[str, ...]:
    """正文需要版本语境。玩家可省略「版本」，如「那 1.10 呢」。"""
    values = []
    for match in _NUMBER.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        if _UNIT.match(after) or (_METRIC.search(before) and not _SUFFIX.match(after)):
            continue
        explicit = _PREFIX.search(before) or _SUFFIX.match(after)
        # 口语问法如「听说 1.7 快出了」没有固定前后缀。排除数值语境后优先保护版本。
        if not explicit and not question:
            continue
        if match[0] not in values:
            values.append(match[0])
    return tuple(values)


_SPOKEN = re.compile(r"(?<![\d.])([一二三四五六七八九零〇\d]{1,2})(?:点|。|·|(?<=[一二三四五六七八九零〇])\.)([一二三四五六七八九零〇\d]{1,3})(?!\d|分|秒|倍|%|元|万)")
_SPOKEN_QUESTION = re.compile(rf"^(?:是|的|会|预计)?(?:{_WHEN.pattern}|{_POOL.pattern}|叫什么|有哪些活动|更新了什么)")
_DIGITS = str.maketrans("零〇一二三四五六七八九", "00123456789")


def _compact(text: str) -> str:
    text = re.sub(r"(?<=\d)\s+(?=\d)", ",", normalize(text or ""))
    compact = re.sub(r"\s+", "", text)
    compact = re.sub(r"(?<![a-z])(v(?:er(?:sion)?)?)\.(?=\d)", r"\1", compact)

    def spoken(m: re.Match) -> str:
        # 口述数字只在版本语境下转换，不能把「1点7分」「一点七倍」读成版本。
        before, after = compact[:m.start()], compact[m.end():]
        if (_PREFIX.search(before) or _SUFFIX.match(after)
                or (re.fullmatch(r"(?:请问|那么?,?)?", before) and _SPOKEN_QUESTION.match(after))
                or (re.fullmatch(r"那么?,?", before) and re.fullmatch(r"呢[?。!]?", after))):
            return (m[1] + "." + m[2]).translate(_DIGITS)
        return m[0]

    return _SPOKEN.sub(spoken, versioning.normalize_dotted_days(compact))


def page_title(fetched: str, search_result: str) -> str:
    """搜索摘要可能套用了查询版本号。网页无标题时，版本必须由正文自己证明。"""
    if fetched and fetched.strip():
        return fetched
    return "" if _numbers(_compact(search_result), question=True) else search_result


_Day = tuple[int, int, int]


def _today() -> date:
    return datetime.now(timezone(timedelta(hours=8))).date()


def _published(row: dict) -> str:
    return versioning.notice_date(row.get("published_at") or "", row.get("url") or row.get("source_url") or "")


def _consecutive(previous: str, following: str) -> bool:
    before, after = version_sort_key(previous), version_sort_key(following)
    return bool(before and after and before[:-1] == after[:-1] and before[-1] + 1 == after[-1])


def _day(match: re.Match, published: str = "") -> _Day:
    year, month, day = (int(match[1] or match[4] or 0), int(match[2] or match[5]), int(match[3] or match[6]))
    if not year and published:
        inferred = versioning.resolve_month_day(published, f"{month:02d}-{day:02d}")
        year = int(inferred[:4] or 0)
    return year, month, day


def _covers_days(wanted: frozenset[_Day], actual: set[_Day]) -> bool:
    # 只在玩家没指定年份时按月日比对。年份不明的资料不能证明某一年的安排。
    return all(any((not y or y == year) and (m, d) == (month, day)
                   for year, month, day in actual) for y, m, d in wanted)


def _event_days(text: str) -> tuple[_Day, ...]:
    days = [_day(m) for m in _DAY.finditer(text)]
    if len(days) < 2:
        return ()
    # 后续月日省略年份时只处理顺序明确的同年安排，避免跨年倒推。
    wanted = []
    for year, month, day in days:
        if not year and wanted:
            if (month, day) < wanted[-1][1:]:
                return ()
            year = wanted[-1][0]
        if (year, month, day) not in wanted:
            wanted.append((year, month, day))
    return tuple(wanted) if len(wanted) > 1 else ()


def _continues_event(part: str, names: tuple[str, ...]) -> bool:
    """只合并并列日期、单独的时刻或原活动的时间说明，不能仅凭开头是时刻就合并。"""
    while day := _DAY.match(part):
        part = part[day.end():]
        if not part:
            return True
        part = re.sub(r"^(?:和|及|与|以及|、|/)", "", part, count=1)
    window = _EVENT_WINDOW.match(part)
    if not window:
        return False
    # “上午06:00开放其他活动”即使时刻紧随前一个日期，也不说明前一个活动的安排。
    tail = _QUOTED.sub(lambda m: "" if m[1] in names else "#", part[window.end():])
    for name in names:
        tail = tail.replace(name, "")
    return bool(_EVENT_ACTION.fullmatch(tail))


def _event_clauses(text: str, names: tuple[str, ...]) -> Iterator[str]:
    """分开不同活动的安排，保留并列日期和紧随日期的时刻。"""
    date_ends = {day.end() for day in _DAY.finditer(text)}
    start = 0
    for mark in _EVENT_BOUNDARY.finditer(text):
        if mark[0] in ",，" and mark.start() in date_ends:
            # _compact 也会将「2026-12-19 10:00」的空格转成逗号。
            tail = _EVENT_BOUNDARY.split(text[mark.end():], maxsplit=1)[0]
            if _continues_event(tail, names):
                continue
        yield text[start:mark.start()]
        start = mark.end()
    yield text[start:]


def _event_excerpts(names: tuple[str, ...], wanted: tuple[_Day, ...], region: str,
                    chunks: list[dict], precise_time: bool) -> list[dict]:
    """同一活动可分段列出多天安排，每个日期都要和活动名出现在同一句可见原文中。"""
    if not names or not wanted:
        return []
    matched: dict[_Day, dict] = {}
    years = set()
    for row in chunks:
        if row.get("source_type") != "official":
            continue
        preview = _compact(summarize(row["text"], 400))
        labels = row.get("title", "") + preview
        if not versioning.same_region(region, labels):
            continue
        published = _published(row)
        for clause in _event_clauses(preview, names):
            if all(name in clause for name in names) and (not precise_time or _CLOCK_TIME.search(clause)):
                mentions = list(_DAY.finditer(clause))
                # 仅把「18日和19日每日…」这类并列日期视为共享安排。
                # 两个日期之间出现别的活动、动作或时段时，不能共用一个时间。
                if any(clause[a.end():b.start()] not in {"和", "及", "与", "以及", "、", ",", "/"}
                       for a, b in zip(mentions, mentions[1:])):
                    continue
                reference = published
                for mention in mentions:
                    year, month, day = _day(mention, reference)
                    if year:
                        reference = f"{year:04d}-{month:02d}-{day:02d}"
                    key = (year if wanted[0][0] else 0, month, day)
                    if key in wanted:
                        matched.setdefault(key, row)
                        years.add(year)
    if (not wanted[0][0] and len(years) != 1) or not all(day in matched for day in wanted):
        return []
    return list({id(matched[day]): matched[day] for day in wanted}.values())


def dated_event_previews(question: str, chunks: list[dict]) -> list[dict]:
    text = _compact(question)
    names = tuple(name for name in _QUOTED.findall(text) if name != "异环")
    wanted = _event_days(text)
    if not wanted or not wanted[0][0]:
        return []
    region = _OTHER_SERVER.search(text)
    return _event_excerpts(names, wanted, region[0] if region else "", chunks, bool(_CLOCK_QUESTION.search(text)))


def _maintenance_window(body: str, precise: bool) -> bool:
    for clause in re.split(r"[。;；!?,，\n]", body):
        if "维护" not in clause:
            continue
        for window in _MAINTENANCE_RANGE.finditer(clause):
            if precise and not _CLOCK_TIME.match(window[0]):
                continue
            prefix = clause[max(0, window.start() - 42):window.start()]
            suffix = clause[window.end():window.end() + 15]
            # “维护期间无法登录，活动 10:00 至 12:00”不能证明停服时段。
            if (window[0].startswith("维护") or
                    re.search(r"维护(?:时间|时段|时长|安排|计划|预计|定于|北京时间|当天|上午|下午|凌晨|"
                              r"\((?:周|星期|礼拜)[一二三四五六日天]\)|将|在|于|自|从|为|需|约|[:\d年月日./-])*$", prefix) or
                    re.match(r"(?:将)?(?:进行|实施)?(?:版本)?(?:更新|停服)?维护", suffix)):
                return True
    return False


def _launch_days(body: str, published: str) -> set[_Day]:
    """只采纳同一处的日期和上线动作，其他日期、截止日和发布日期不能借用这个动作。"""
    days = set()
    if _UNKNOWN_SCHEDULE.search(body):
        return days
    for clause in re.split(r"[。；;！!？?，,\n]", body):
        matches = list(_DAY.finditer(clause))
        for i, day in enumerate(matches):
            start = matches[i - 1].end() if i else 0
            end = matches[i + 1].start() if i + 1 < len(matches) else len(clause)
            nearby = clause[max(start, day.start() - 18):min(end, day.end() + 32)]
            if not _RELEASE_ACTION.search(nearby) or _OTHER_SCHEDULE.search(nearby):
                continue
            value = _day(day, published)
            try:
                date(value[0] or 2000, *value[1:])
            except ValueError:
                continue
            days.add(value)
    return days


def _period_matches(body: str, published: str, active: bool) -> bool:
    starts, ends = versioning.period_days(body, published)
    if active:
        # 起止日当天还要看具体时刻或维护进度，不凭日历断定已经开放。
        return (len(set(starts)) == len(set(ends)) == 1 and bool(starts[0])
                and starts[0] < _today().isoformat() < ends[0])
    # 只有前瞻发布日期、版本计划日期和活动概述，不足以回答活动时间。
    return bool(ends) or any(
        _DAY.search(clause) and _PERIOD_QUERY.search(clause)
        for clause in re.split(r"[。；;！!？?\n]", body)
    )


def resolve_version_followup(question: str, previous: str) -> str:
    """只沿用上一条玩家问题里的范围或字段。回答中的版本、日期和结论不参与补全。"""
    if not previous:
        return question
    text = _compact(question)
    if len(text) > 60:
        return question
    server = re.fullmatch(rf"(?:那么?,?)?({_OTHER_SERVER.pattern}|国服)呢[?。!]?", text)
    same = re.fullmatch(r"(?:那么?,?)?(?:这个版本|该版本|这版(?:本)?)呢[?。!]?", text)
    relative = re.match(rf"^那么?,?({_UPCOMING.pattern}|{_PREVIOUS.pattern})", text)
    if not (server or same or relative or _BARE_SWITCH.fullmatch(text)) and (
            not _FOLLOWUP_WORD.search(text) or _FILLER.sub("", _FOLLOWUP_WORD.sub("", text))):
        return question
    prior = VersionQuery.parse(previous)
    if not prior.targets and not prior.current:
        return question
    if same:
        return previous
    if relative and len(prior.targets) == 1 and not prior.previous and not _numbers(text, question=True):
        # 「1.7 → 那下一版呢」不能重新从当前日期算起，转而引用 1.6 的前瞻。
        link = "之后的" if _UPCOMING.match(relative[1]) else "的"
        return f"{prior.region}{prior.targets[0]}版本{link}{text[relative.start(1):]}"
    if server:
        return previous.replace(prior.region, server[1]) if prior.region else server[1] + previous
    region = prior.region if not _OTHER_SERVER.search(text) and "国服" not in text else ""
    new = _numbers(text, question=True)
    if new:
        other = _OTHER_SERVER.search(text)
        if len(prior.targets) == 1:
            replaced = _NUMBER.sub(lambda m: new[0] if m[0] == prior.targets[0] else m[0], _compact(previous))
            if other or "国服" in text:
                server_name = other[0] if other else "国服"
                return replaced.replace(prior.region, server_name) if prior.region else server_name + replaced
            return replaced
        fields = {"launch": "什么时候上线", "name": "名称", "both": "名称和上线日期",
                  "preview": "前瞻", "status": "已经上线了吗"}
        return f"{other[0] if other else region or '国服'}{new[0]}版本{fields.get(prior.field, '')}"
    # 「下半卡池 → 几点」仍问下半卡池。「那上半呢」只改期次，「版本维护」则明确换了话题。
    prior_text = _compact(previous)
    old_subject, subject = _SUBJECT.search(prior_text), _SUBJECT.search(text)
    extra = ""
    if old_subject and not re.search(r"版本|开服|更新|前瞻", text):
        prior_pool, pool = _POOL.search(prior_text), _POOL.search(text)
        if prior_pool and (not subject or pool or subject[0] == "角色"):
            phase = _PHASE.search(prior_text)
            if phase and not _PHASE.search(text):
                extra = phase[0]
            if not pool:
                extra += prior_pool[0]
        elif not subject and not _PHASE.search(text):
            extra = old_subject[0]
    versions = "下一版本" if prior.upcoming else "当前版本"
    if prior.after_version:
        versions = f"{prior.after_version}版本之后的下一版本"
    if prior.targets:
        versions = "和".join(prior.targets) + "版本"
    if prior.previous:
        versions = versions + "的上一版本" if prior.targets else "上一版本"
    return f"{region}{versions}{extra} {question}"


@dataclass(frozen=True)
class VersionQuery:
    targets: tuple[str, ...]
    field: str
    terms: frozenset[str]
    current: bool = False
    required: tuple[re.Pattern, ...] = ()
    region: str = ""
    level: str = ""
    dates: frozenset[_Day] = frozenset()
    event_days: tuple[_Day, ...] = ()
    quoted: tuple[str, ...] = ()
    upcoming: bool = False
    after_version: str = ""
    previous: bool = False
    precise_time: bool = False
    active_period: bool = False
    period_date: bool = False
    snapshot_day: date | None = None

    @classmethod
    def parse(cls, question: str) -> VersionQuery:
        text = _compact(question)
        targets = _numbers(text, question=True)
        after = _AFTER_VERSION.search(text) if len(targets) == 1 else None
        if after:
            targets = ()
        upcoming = not targets and bool(_UPCOMING.search(text))
        previous = bool(_PREVIOUS.search(text))
        period = bool(_PERIOD_QUERY.search(text))
        relative = bool(_CURRENT.search(text))
        period_text = _OTHER_SERVER.sub("", text.replace("国服", "")) if period else ""
        active_period = period and (relative or bool(_ACTIVE_TIME.search(period_text)))
        current = not targets and (upcoming or previous or active_period or relative)
        if not targets and not current:
            return cls((), "", frozenset())
        dates = frozenset(_day(m) for m in _DAY.finditer(text))
        # 相对上线日以北京时间为准，不能只凭同版公告或它的发布日期回答。
        if _LAUNCH.search(text) and not _TOPIC.search(text):
            dates |= frozenset((_today() + timedelta(days=delta)).timetuple()[:3]
                               for word, delta in _RELATIVE_DAYS.items() if word in text)
        field = ""
        if _NOTICE_POSTED.search(text) and (dates or _WHEN.search(text)) and not _TOPIC.search(text):
            field = "publication"
        elif _MAINTENANCE_QUERY.search(text) and not _TOPIC.search(text):
            field = "maintenance"
        elif (_REAL_OPEN_QUERY.search(text) and _WHEN.search(text)
              and not (_TOPIC.search(text) or _PREVIEW.search(text))):
            field = "actual_clock"
        elif _STATUS.search(text) and not (_TOPIC.search(text) or _WHEN.search(text)):
            field = "status"
        elif "前瞻" in text and not ("上线" in text or "版本名" in text):
            field = "preview"
        elif not _TOPIC.search(text):
            name = _NAME.search(text)
            when = (dates and _LAUNCH.search(text)) or (_WHEN.search(text) and (
                _LAUNCH.search(text) or re.search(r"\d(?:版本?)?(?:是)?(?:何时|几时|什么时候|啥时候|哪天|几号|时间|日期|几月|几点)", text)
            ))
            if name or when:
                field = "both" if name and when else "name" if name else "launch"
            elif (len(targets) > 1 and (_COMPARE.search(text) or
                  _RELEASE_ONLY.fullmatch(re.sub(r"和|与|、|及|到|/|,|-", "", _NUMBER.sub("", text))))):
                # 「区别」「对比」只表示提问方式，不能要求两篇公告的正文都含有这些词。
                field = "overview"
            elif (current or _BARE_SWITCH.fullmatch(text) or _RELEASE_ONLY.fullmatch(_NUMBER.sub("", text)) or
                  re.search(r"更新了?(?:什么|啥|哪些|吗)|有啥|更新内容|版本介绍|版本公告|官方公告|新内容|[啥何]变化|上线了?吗|开服了?吗|快出了|消息", text)):
                field = "overview"
        # 「某日是哪一版？指定版本何时上线？」前半的日期限定资料范围。
        # 普通的指定上线日、带多组日期或询问卡池的题目仍按原有日期约束核对。
        snapshot_day = None
        if dates and len(targets) == 1 and field == "launch" and (which := _WHICH_VERSION.search(text)):
            plan = text[which.end():]
            if _NUMBER.search(plan) and _WHEN.search(plan) and not _DAY.search(plan):
                snapshot_day = versioning.question_date(text)
                if snapshot_day:
                    dates = frozenset()
        words = re.sub(r"异环|国服|国际服|版本号?|请问|[《》]|ver\.?|v(?=\d)", " ", _NUMBER.sub(" ", text))
        terms = frozenset(t for t in tokenize_query(words) if len(t) > 1 and t not in _IGNORED)
        regions = re.findall(rf"国服|{_OTHER_SERVER.pattern}", text)
        region = "、".join(dict.fromkeys(regions))
        level = _LEVEL.search(text)
        required = tuple(p for p in _FIELDS if p.search(text))
        if field == "publication" and _PREVIEW.search(text):
            required += (_PREVIEW,)
        return cls(targets=targets, field=field, terms=terms, current=current,
                   required=required, region=region, previous=previous, after_version=after[1] if after else "",
                   level=level[1] if level else "", dates=dates,
                   event_days=_event_days(text) if len(dates) > 1 and _QUOTED.search(text) else (),
                   quoted=tuple(name for name in _QUOTED.findall(text) if name != "异环"),
                   upcoming=upcoming, precise_time=bool(_CLOCK_QUESTION.search(text)),
                   active_period=not upcoming and active_period,
                   period_date=period and bool(_WHEN.search(text)), snapshot_day=snapshot_day)

    def match(self, row: dict) -> tuple[str, int]:
        """返回有证据的版本和字段匹配等级。单纯撞到版本号不构成上线或命名证据。"""
        title = _compact(row.get("title"))
        header = set(_numbers(title))
        tag = _compact(row.get("version")).lstrip("v")
        if tag and _NUMBER.fullmatch(tag):
            header.add(tag)
        if len(header) > 1 or (header and self.targets and header.isdisjoint(self.targets)):
            return "", 0
        original = row.get("answer") or row.get("text") or ""
        body = _compact(original)
        versions = set(_numbers(body))
        primary = header or versions
        # 不用时间线中顺带提到的一版，也不让标题掩盖正文写的另一个版本。
        if len(primary) != 1:
            return "", 0
        version = next(iter(primary))
        if self.targets and version not in self.targets:
            return "", 0
        if self.after_version and version_sort_key(version) <= version_sort_key(self.after_version):
            return "", 0
        # 有些人工复核条目会同时列出历史变动和适用版本。只认可明确指向该版的同名复核，
        # 普通网页和自动抽取的事实都不能靠「取最大版本号」把多版时间线变成单版证据。
        reviewed = (row.get("entity_hit") and "公告复核" in title and "公告复核" in row.get("tags", "")
                    and tag == version and version in versions and not self.field)
        if versions and versions != {version} and not reviewed:
            return "", 0
        text = title + "\n" + body
        published = _published(row)
        if (self.active_period or self.period_date) and not _period_matches(original, published, self.active_period):
            return "", 0
        if self.field == "publication":
            # 原文里的上线日、活动日都不能替代这篇文章的发布日期。
            if not published or row.get("source_type") != "official":
                return "", 0
            if not _covers_days(self.dates, {date.fromisoformat(published).timetuple()[:3]}):
                return "", 0
        elif self.dates and not _covers_days(self.dates, {_day(m, published) for m in _DAY.finditer(text)}):
            return "", 0
        if any(name not in text for name in self.quoted):
            return "", 0
        # 未指定区服时按内置资料的国服范围处理。跨服汇总页无法可靠归属同一段中的日期。
        if not versioning.same_region(self.region, text):
            return "", 0
        # 「前瞻里有补偿吗」「下半卡池」必须同时具备所问字段，概览不能绕过过滤。
        if any(not pattern.search(text) for pattern in self.required):
            return "", 0
        if self.field == "actual_clock":
            # 原定维护窗口、活动开启时刻、前瞻都不能证明实际开服。
            # 延迟公告只能说明变动，它的排序必须低于明确给出实际时刻的后续公告。
            if row.get("source_type") != "official" or _PREVIEW.search(text):
                return "", 0
            if _OPEN_CLOCK.search(body):
                return version, 10
            if _POSTPONED.search(text) and "维护" in text and not re.search("未延迟|没有延迟|不会延迟", text):
                return version, 2
            return "", 0
        if self.precise_time and not _CLOCK_TIME.search(body):
            return "", 0
        if self.field:
            if re.search("不停服|补偿|公告复核", title):
                return "", 0
            launch_days = _launch_days(body, published)
            named = bool(_RELEASE_NAME.search(text))
            launch = bool(launch_days) and _covers_days(self.dates, launch_days)
            preview = bool(_PREVIEW.search(text))
            overview = preview or named or launch or "版本更新公告" in title
            # 即使已过预计日期，前瞻、预定时段、公告发布日期也不能证明实际开服。
            confirmed = (not preview and row.get("source_type") == "official" and bool(_CONFIRMED.search(text)))
            # 开服日和活动倒计时都不能充当停服维护时段。
            window = self.field == "maintenance" and _maintenance_window(body, self.precise_time)
            ok = {"launch": launch, "name": named, "both": named and launch,
                  "preview": preview, "overview": overview, "status": confirmed,
                  "maintenance": window and (not self.dates or launch), "publication": preview or "公告" in title}[self.field]
            if not ok:
                return "", 0
            # 同题面优先完整的上线/名称证据。正式公告优先于前瞻，预告题相反。
            score = int(launch) + int(named) + int("版本" in title)
            # 同一公告的活动切片也带有版本标题，正文直接说明版本的段落优先。
            if self.field in ("name", "launch", "both", "overview") and _RELEASE_NAME.search(body):
                score += 1
            if self.field == "overview" and "text" in row:
                score += 2
            if self.field != "preview" and not preview:
                score += 2
            return version, 1 + score
        # 角色、弧盘、活动等具体问题还要有实质词重合，不能只命中「1.5 版本」。
        if self.level and self.level + "阶" not in text:
            return "", 0
        hits = sum(t in text for t in self.terms)
        if self.terms and not hits and not self.required and not row.get("entity_hit"):
            return "", 0
        return version, 1 + hits + 4 * int(bool(row.get("entity_hit")))

    def _snapshot_pair(self, chunks: list[dict], cutoff: date) -> list[dict]:
        """核对截至快照日已发布的两份排期。任一侧缺证或有歧义就留空。"""
        target = self.targets[0]
        prior = replace(self, targets=(), quoted=(), precise_time=False, snapshot_day=None)
        pair = {}
        for row in chunks:
            # 只读版本公告开篇，避免从后续活动或同标题下的其他段落借日期。
            if row.get("source_type") != "official" or row.get("ord") != 0:
                continue
            title = row.get("title") or ""
            if not re.search(r"更新公告|版本前瞻|版本预告", title):
                continue
            published = _published(row)
            if not published or published > cutoff.isoformat():
                continue
            days = _launch_days(_compact(summarize(row["text"], 400)), published)
            if len(days) != 1:
                continue
            year, month, day = days.pop()
            if not year:
                continue
            start = date(year, month, day)
            version, score = prior.match(row)
            if not version or start.isoformat() < published:
                continue
            if version == target:
                version, score = self.match(row)
                if not version:
                    continue
                index = 1
            else:
                # 不能因库里缺一版，就拿更早的更新或前瞻充当当时的版本。
                if ("更新公告" not in title or "前瞻" in title or "预告" in title or
                        not _consecutive(version, target)):
                    continue
                index = 0
            if index in pair:
                if pair[index][0] != start:
                    return []
                if pair[index][1] >= score:
                    continue
            pair[index] = (start, score, row)
        if len(pair) != 2 or not pair[0][0] < cutoff < pair[1][0]:
            return []
        return [dict(pair[i][2], version_order=i) for i in (0, 1)]

    def _relative_plan(self, rows: list[dict], today: date) -> str:
        """用官方上线排期定位相对版本，再查所问字段。不能从缺失的参照版本倒推。"""
        if self.previous and len(self.targets) != 1:
            return ""
        anchor = self.targets[0] if self.previous else self.after_version
        schedule = replace(self, field="launch", targets=(), after_version="", required=(), dates=frozenset(), quoted=(),
                           precise_time=False, period_date=False, upcoming=False)
        plans: dict[date, set[str]] = {}
        for row in rows:
            # 和历史快照一样，只从公告开篇或单独的上线条目确定排期。
            # 后文的卡池和活动会写「下一次版本更新后」，不能充当本版上线日。
            if row.get("ord", 0) != 0:
                continue
            version, _ = schedule.match(row)
            if not version:
                continue
            body = _compact(summarize(row.get("answer") or row.get("text") or "", 400))
            days = _launch_days(body, _published(row))
            if len(days) != 1:
                continue
            day = days.pop()
            if day[0]:
                start = date(*day)
                if anchor or start > today:
                    plans.setdefault(start, set()).add(version)
        if anchor:
            starts = [day for day, versions in plans.items() if anchor in versions]
            if len(starts) != 1 or len(plans[starts[0]]) != 1:
                return ""
            if self.previous:
                adjacent = max((day for day in plans if day < starts[0]), default=None)
            else:
                adjacent = min((day for day in plans if day > starts[0]), default=None)
            nearest = plans[adjacent] if adjacent else set()
        else:
            nearest = plans[min(plans)] if plans else set()
        if len(nearest) != 1:
            return ""
        version = next(iter(nearest))
        if self.previous and not _consecutive(version, self.targets[0]):
            return ""
        if self.after_version and not _consecutive(self.after_version, version):
            return ""
        return version

    def select(self, facts: list[dict], chunks: list[dict], limit: int, newest_known: str = "") -> tuple[list, list, list]:
        """跨两路候选统一限定版本，最后才截断。每个目标版本先留一个位置。"""
        if self.snapshot_day:
            pair = self._snapshot_pair(chunks, self.snapshot_day)
            return [], pair, [] if pair else list(self.targets)
        if self.previous or self.upcoming:
            # 官方排期和所问字段可能在不同段落，先确定版本，再按同一版本选证据。
            today = _today()
            def available(row: dict) -> bool:
                return row.get("source_type") == "official" and _published(row) <= today.isoformat()

            facts = [r for r in facts if available(r)]
            chunks = [r for r in chunks if available(r)]
            relative = self._relative_plan(facts + chunks, today)
            if not relative:
                return [], [], list(self.targets)
            scoped = replace(self, targets=(relative,), previous=False, upcoming=False, current=False)
            selected_facts, selected_chunks, missing = scoped.select(facts, chunks, limit)
            return selected_facts, selected_chunks, missing if self.previous else []
        if len(self.targets) == 1 and self.quoted and len(self.dates) > 1 and not self.field:
            single = replace(self, dates=frozenset())
            candidates = [row for row in chunks if single.match(row)[0]]
            excerpts = _event_excerpts(self.quoted, self.event_days, self.region, candidates, self.precise_time)
            if not excerpts:
                return [], [], list(self.targets)
            return [], [dict(row, version_order=i) for i, row in enumerate(excerpts)], []
        hits = []
        for kind, rows in (("fact", facts), ("chunk", chunks)):
            for row in rows:
                version, score = self.match(row)
                if score:
                    hits.append((version, score, kind, row))
        if self.current:
            hits = [hit for hit in hits if hit[3].get("source_type") == "official"]
            if hits:
                newest = max([newest_known, *(hit[0] for hit in hits)], key=version_sort_key)
                hits = [hit for hit in hits if hit[0] == newest]
        if self.field == "actual_clock":
            known = {v for v, score, _, _ in hits if score == 10}
            hits = [(v, score, kind, dict(row, delayed_only=score == 2))
                    for v, score, kind, row in hits if score == 10 or v not in known]
        if not self.field and any(row.get("entity_hit") for row in facts):
            names = {row["title"].partition("·")[0] for row in facts if row.get("entity_hit")}
            hits = [hit for hit in hits if hit[3].get("entity_hit") or any(
                name in hit[3]["title"] or name in hit[3].get("text", "") for name in names
            )]
        hits.sort(key=lambda x: (x[1], x[3].get("source_type") == "official",
                                 x[3].get("rank_raw", x[3]["relevance"])), reverse=True)
        first, rest, seen = [], [], set()
        for version, score, kind, row in hits:
            (rest if version in seen else first).append((kind, row))
            seen.add(version)
        missing = [v for v in self.targets if v not in seen]
        if missing:
            return [], [], missing
        selected = first + rest
        for index, (_, row) in enumerate(selected):
            row["version_order"] = index
        matched = [row for kind, row in selected if kind == "fact"]
        if not self.field:
            # 仅允许同一实体经该版公告复核的无版本原始数值，不能独自证明版本。
            def subject_level(row):
                level = _TAG_LEVEL.search(row["tags"])
                return (row["title"].partition("·")[0], level[1]) if level else None

            reviewed = {subject_level(r) for r in matched
                        if r["entity_hit"] and "公告复核" in r["title"] and "·" in r["title"]} - {None}
            if reviewed:
                matched.extend(r for r in facts if subject_level(r) in reviewed and "网页复核" in r["tags"]
                               and not r.get("version") and not _numbers(_compact(r["title"] + r["answer"])))
        return (matched[:max(4, limit // 2)],
                [row for kind, row in selected if kind == "chunk"][:max(6, limit)], [])
