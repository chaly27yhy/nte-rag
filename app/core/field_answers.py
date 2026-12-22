"""在已有检索证据上回答单字段问题。无模型时不让泛匹配挤掉提问对象。"""
import re
from urllib.parse import urlsplit

from . import consistency, player

_QUESTION = re.compile(
    r"(?:请问|我想知道|帮我|能否|告诉我|查一下|查查|查询?|比较一下|比较|对比一下){0,3}"
    r"(?:《?异环》?)?(?:国服)?(?:角色|弧盘)?"
    r"([\u4e00-\u9fffA-Za-z0-9=#、。]{1,32}?)的?"
    r"(生日|出生日期|初始(?:攻击力?|生命值?|防御力?)|战斗定位|异能|所属(?:组织|阵营)?|弧盘类型|稀有度)"
    r"(?:分别|各自)?(?:是|为|有|在|叫)?"
    r"(?:什么(?:时候)?|哪天|几号|几月几[号日]|哪一天|多少|几|什么名字|哪个组织|"
    r"(?:谁|哪[个位])更?[高低]|相差多少|差多少|对比)?(?:呢|呀|啊)?[?？。!！]?"
)
_ALIAS = {"出生日期": "生日", "初始攻击力": "初始攻击", "初始防御力": "初始防御", "初始生命值": "初始生命",
          "所属阵营": "所属", "所属组织": "所属"}


def parse(question):
    q = re.sub(r"[\s「」『』“”]", "", question)
    q = re.sub(r"(?:几月几[日号]|哪天|什么时候)(?:过)?生日", "生日", q)
    q = re.sub(r"属于(?:哪个|什么)(?:组织|阵营|势力)", "所属", q)
    q = re.sub(r"谁的(初始(?:生命值?|攻击力?|防御力?))更?([高低])", r"的\1谁更\2", q)
    match = _QUESTION.fullmatch(q)
    if not match or re.search(r"版本|当前|现在|满级|谁的|^哪|^什么|^所有|(?:我们|他们|她们|他|她|它)$", match[1]):
        return None
    names = re.split(r"以及|和|与|、|跟", match[1])
    if len(names) > 2 or any(not n or len(n) > 18 for n in names) or len(set(names)) != len(names):
        return None
    return names, _ALIAS.get(match[2], match[2])


def _key(title):
    return player.SYMBOLS.sub("", title).split("（", 1)[0].replace(" ", "")


def select(intent, facts, chunks):
    names, field = intent
    keys = [name + "·" + field for name in names]
    exact = [f for key in keys for f in facts if _key(f.get("title", "")) == key]
    if all(any(_key(r["title"]) == key for r in exact) for key in keys):
        return exact, [], ""

    # 仍允许图鉴之外的直接记载，拒绝同一角色的另一个属性或其他人的同名字段。
    def mentions(row):
        text = (row.get("title") or "") + " " + (row.get("answer") or row.get("text") or "")
        return any(n in text for n in names) and any(k in text for k in fields)

    fields = [field] + [k for k, v in _ALIAS.items() if v == field]
    matches = [r for r in facts if mentions(r)]
    passages = [r for r in chunks if mentions(r)]
    gap = "" if matches or passages else f"现有资料不足，无法确认{'、'.join(names)}的{field}。"
    return matches, passages, gap


def _comparable(a, b):
    if a["version"] != b["version"] or a["effective_from"] != b["effective_from"]:
        return False
    if a["version"]:
        return True
    try:
        site = urlsplit(a["url"]).hostname
        return bool(site and site == urlsplit(b["url"]).hostname and a["extraction"] == b["extraction"])
    except ValueError:
        return False


def _matches_field_prefix(text: str, name: str, field: str) -> bool:
    if not text.startswith(name):
        return False
    rest = text[len(name):].lstrip()
    return rest.startswith(f"的{field}为：") or rest.startswith(f"的{field}为:")


def summary(intent, evidence):
    """只有标题、模板、对象都一致且无冲突，才把字段提到正文开头。"""
    if not intent:
        return ""
    names, field = intent
    if len(names) != len(evidence) or field not in player.ROLE_FIELDS:
        return ""
    values = []
    for name, item in zip(names, evidence):
        text = item["text"]
        value = consistency.value_body(text)
        if (item["kind"] != "fact" or item["status"] != "active" or not item["url"]
                or _key(item["title"]) != name + "·" + field
                or not _matches_field_prefix(text, name, field)
                or not re.fullmatch(r"[\w ·，、/（）—-]{1,60}", value)):
            return ""
        values.append(value)
    if len(names) == 1:
        if field == "所属":
            return f"{names[0]}隶属 **{values[0]}**。"
        return f"{names[0]}的{field}是 **{values[0]}**。"
    line = f"{names[0]}的{field}是 **{values[0]}**，{names[1]}是 **{values[1]}**。"
    if field.startswith("初始") and all(re.fullmatch(r"\d{1,8}", v) for v in values):
        if not _comparable(*evidence):
            return line + "两条记录口径可能不同，仅列原值。"
        difference = int(values[0]) - int(values[1])
        if not difference:
            return line + "两者相同。"
        return line + f"{names[0 if difference > 0 else 1]}高 {abs(difference)} 点。"
    return line
