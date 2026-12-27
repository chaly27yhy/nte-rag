"""异环信息站（www.ntestation.com）角色与弧盘图鉴适配器 —— 第二结构化来源。

设计约束：
- 仅解析服务端渲染 HTML 抽取后的正文文本，不启动浏览器；
- 其 `robots.txt` 声明 `Crawl-delay: 10`，已加入 `fetch.SLOW_HOSTS`；
- 与 `wywyx.py` / `wiki_api.py` 同构输出 `[(字段, 值)]`，尤其是 `生日` 归一为
  `<月>月<日>日`，以便落入同一槽位参与跨源核验。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence, Tuple

TITLE_SUFFIX_RE = re.compile(r"\s*[-|｜]\s*异环信息站.*$")
BIRTHDAY_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
ROW_RE = re.compile(r"^\s*\|\s*([^|\n]{1,16}?)\s*\|\s*([^|\n]+?)\s*\|\s*$")
KV_RE = re.compile(r"^\s*([^：:\n]{1,16}?)\s*[：:]\s*(.+?)\s*$")
LEVEL_80_RE = re.compile(r"^\s*\|\s*80\s*\|\s*(\d{1,6})\s*\|\s*([0-9.]+%?)\s*\|\s*$", re.MULTILINE)
# “相关”也常见于效果描述，只在独立的分节标题或表格栏位处结束。
ARC_EFFECT_RE = re.compile(
    r"弧盘效果\s*[|｜\n]\s*(.+?)"
    r"(?=(?:\n|[|｜])[ \t|｜]*(?:突破材料|获取途径|角色介绍|相关(?:角色|弧盘|链接|推荐|条目|信息)?)"
    r"[ \t]*(?:[|｜:：\r\n]|\Z)|\Z)", re.S,
)

CHARACTER_FIELDS: Sequence[Tuple[str, str]] = (
    ("中文配音", "中文配音"),
    ("属性", "属性"),
    ("弧盘适配", "弧盘适配"),
    ("战斗定位", "战斗定位"),
    ("实装版本", "实装版本"),
    ("异能", "异能"),
    ("生日", "生日"),
    ("所属", "所属"),
)

ARC_FIELDS: Sequence[Tuple[str, str]] = (
    ("弧盘类型", "弧盘类型"),
    ("异象", "异象"),
)


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _strip_quotes(value: str) -> str:
    return value.strip().strip("「」『』\"“”")


def entity_name(title: str, text: str = "") -> str:
    """从页面标题或正文首行提取角色/弧盘名称。"""
    cleaned = TITLE_SUFFIX_RE.sub("", _clean(title))
    if cleaned and cleaned not in ("首页", "角色", "弧盘"):
        return cleaned
    for line in str(text or "").splitlines():
        candidate = _clean(line).strip("|").strip()
        if candidate and len(candidate) <= 20 and candidate not in ("首页", "角色", "弧盘"):
            return candidate
    return ""


def _extract_map(text: str) -> Dict[str, str]:
    found: Dict[str, str] = {}
    for line in str(text or "").splitlines():
        m = ROW_RE.match(line) or KV_RE.match(line)
        if not m:
            continue
        key = _clean(m.group(1))
        val = _clean(m.group(2))
        if key and val and key not in found and not set(key) <= {"-", ":"}:
            found[key] = val
    return found


def _normalize_birthday(raw: str) -> str:
    m = BIRTHDAY_RE.search(raw)
    if not m:
        return ""
    return f"{int(m.group(1))}月{int(m.group(2))}日"


def parse_character(text: str, name: str = "") -> List[Tuple[str, str]]:
    """解析角色页正文中的信息框字段。"""
    fields = _extract_map(text)
    pairs: List[Tuple[str, str]] = []
    for raw_key, out_key in CHARACTER_FIELDS:
        val = fields.get(raw_key, "")
        if not val:
            continue
        if out_key == "生日":
            val = _normalize_birthday(val)
        elif out_key == "异能":
            val = _strip_quotes(val)
        elif out_key == "战斗定位":
            val = re.sub(r"^(?:输出|生存|辅助|破韧|增益|治疗)\s*[：:]\s*", "", val).strip()
        if val:
            pairs.append((out_key, val))
    return pairs


def parse_arc(text: str, name: str = "") -> List[Tuple[str, str]]:
    """解析弧盘页正文中的类型、异象、80 级基础属性与效果描述。"""
    body = str(text or "")
    fields = _extract_map(body)
    pairs: List[Tuple[str, str]] = []
    for raw_key, out_key in ARC_FIELDS:
        val = fields.get(raw_key, "")
        if val:
            pairs.append((out_key, val))
    lvl80 = LEVEL_80_RE.search(body)
    if lvl80:
        pairs.append(("80级基础属性", f"攻击力 {lvl80.group(1)}，副属性 {lvl80.group(2)}"))
    effect = ARC_EFFECT_RE.search(body)
    if effect:
        desc = _clean(effect.group(1)).strip("|｜").strip()
        if len(desc) >= 8:
            pairs.append(("弧盘效果", desc[:400]))
    return pairs


def dropped_reason(text: str, name: str, pairs: Sequence[Tuple[str, str]]) -> str:
    """判断页面为何未能产出可用结构化条目。"""
    if not str(text or "").strip():
        return "正文为空"
    if not name:
        return "无法识别条目名称"
    if len(pairs) < 2:
        return f"结构化字段过少（{len(pairs)} 个），已跳过"
    return ""


def summarize(items: Sequence[Dict[str, Any]]) -> str:
    if not items:
        return "异环信息站：未取得有效结构化条目"
    names = "、".join(str(item.get("name") or "") for item in items[:8])
    total_fields = sum(int(item.get("fields") or 0) for item in items)
    return f"异环信息站：共采集 {len(items)} 项（{total_fields} 个字段），含 {names}"
