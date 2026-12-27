"""异环信息站（ntestation.com）连接器与跨源交叉核对离线测试。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from app.core import fetch, ingest, ntestation, provenance, sources
from app.core.fetch import FetchResult
from app.core.store import KnowledgeBase

CHAR_TEXT = """娜娜莉
| 姓名 | 娜娜莉（中） ナナリ（日） |
| 性别 | 女 |
| 中文配音 | 宋媛媛 |
| 属性 | 灵 |
| 弧盘适配 | 等离子 |
| 战斗定位 | 输出：主力输出、追加攻击 |
| 实装版本 | 1.0上半版本 |
| 异能 | 「天才一代目——倒转地球」 |
| 生日 | 8月20日 |
| 所属 | 伊波恩古董店 |
娜娜莉是游戏中的S级可操作角色之一。
"""

ARC_TEXT = """银河暂留
| 名称 | 「银河暂留」 |
| 弧盘类型 | 等离子 |
| 异象 | 水星图 |
基础属性
| 等级 | 攻击力 | 攻击力百分比 |
| 20 | 116 | 11.00% |
| 80 | 512 | 27.50% |
弧盘效果
装备者造成的魂属性异能伤害增加（12%/14.5%/17%/19.5%/21%）。造成魂属性异能伤害时自身暴击伤害提高。
突破材料
"""


class NteStationCases(unittest.TestCase):
    def test_slow_host_registered_and_sources_present(self):
        self.assertIn("ntestation.com", fetch.SLOW_HOSTS)
        by_id = {s["id"]: s for s in sources.get_sources(include_disabled=True)}
        self.assertIn("ntestation_characters", by_id)
        self.assertIn("ntestation_arcs", by_id)
        self.assertTrue(by_id["ntestation_characters"]["enabled"])
        self.assertTrue(by_id["ntestation_arcs"]["enabled"])
        self.assertIn("反爬", by_id["3dm_guides"]["note"])

    def test_parse_character_and_arc(self):
        name = ntestation.entity_name("娜娜莉 - 异环信息站", CHAR_TEXT)
        self.assertEqual(name, "娜娜莉")
        pairs = dict(ntestation.parse_character(CHAR_TEXT, name))
        self.assertEqual(pairs["生日"], "8月20日")
        self.assertEqual(pairs["中文配音"], "宋媛媛")
        self.assertEqual(pairs["属性"], "灵")
        self.assertEqual(pairs["弧盘适配"], "等离子")
        self.assertEqual(pairs["战斗定位"], "主力输出、追加攻击")
        self.assertEqual(pairs["异能"], "天才一代目——倒转地球")
        self.assertEqual(pairs["所属"], "伊波恩古董店")
        self.assertEqual(ntestation.dropped_reason(CHAR_TEXT, name, list(pairs.items())), "")

        arc_name = ntestation.entity_name("银河暂留 - 异环信息站", ARC_TEXT)
        arc_pairs = dict(ntestation.parse_arc(ARC_TEXT, arc_name))
        self.assertEqual(arc_pairs["弧盘类型"], "等离子")
        self.assertEqual(arc_pairs["异象"], "水星图")
        self.assertEqual(arc_pairs["80级基础属性"], "攻击力 512，副属性 27.50%")
        self.assertIn("12%/14.5%/17%/19.5%/21%", arc_pairs["弧盘效果"])
        self.assertIn("结构化字段过少", ntestation.dropped_reason("仅一行", "空", []))

    def test_related_in_effect_is_text_until_a_real_section_heading(self):
        text = "攻击产生与战斗相关的强化效果。\n相关角色在场时暴击提高。"
        for end in ("突破材料", "获取途径", "角色介绍", "相关", "相关角色", "| 相关弧盘 | 示例 |"):
            body = f"弧盘效果\n{text}\n{end}\n下个章节"
            self.assertEqual(dict(ntestation.parse_arc(body))["弧盘效果"], text.replace("\n", " "))
        body = "| 弧盘效果 | 获得与异能相关的加成，持续十秒。 |"
        self.assertEqual(dict(ntestation.parse_arc(body))["弧盘效果"], "获得与异能相关的加成，持续十秒。")

    def test_connector_and_cross_source_corroboration(self):
        url = "https://www.ntestation.com/%E5%A8%9C%E5%A8%9C%E8%8E%89"
        fetcher = Mock()
        fetcher.fetch.return_value = FetchResult(
            url=url, final_url=url, title="娜娜莉 - 异环信息站", ok=True, text=CHAR_TEXT
        )
        src = dict(sources.SOURCE_BY_ID["ntestation_characters"], seed_urls=[url])
        pages = list(sources.iter_source_pages(src, fetcher, limit=1))
        self.assertEqual(len(pages), 1)
        api_facts = pages[0].meta["api_facts"]
        self.assertTrue(any(f["title"] == "娜娜莉·生日" and "8月20日" in f["answer"] for f in api_facts))

        with TemporaryDirectory() as tmp:
            kb = KnowledgeBase(Path(tmp) / "kb.db")
            try:
                wy_url = "https://m.wywyx.com/wiki/578637.html"
                kb.upsert_document(wy_url, "娜娜莉", "wy-hash", chunks=["娜娜莉 生日 8月20日"])
                kb.upsert_document(url, "娜娜莉", "nt-hash", chunks=["娜娜莉 生日 8月20日"])
                fid = kb.add_fact(
                    title="娜娜莉·生日",
                    answer="娜娜莉 的生日为：8月20日",
                    source_url=wy_url,
                    source_type="wiki",
                    extraction="api",
                )
                row = kb.get_fact(fid)
                nt_fact = next(f for f in api_facts if f["title"] == "娜娜莉·生日")
                self.assertTrue(ingest._credit_multi_source(kb, row, url, nt_fact))
                updated = kb.get_fact(fid)
                self.assertIn(ingest.MULTI_SOURCE_TAG, updated["tags"])
                self.assertEqual(provenance.links(kb, updated), [url])
            finally:
                kb.close()


if __name__ == "__main__":
    unittest.main()
