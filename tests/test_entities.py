"""V12：网页检索结果里的 HTML 实体必须在取数入口被解码，不出现 &#183;/&ensp; 乱码。"""
import json
import tempfile
import unittest
from pathlib import Path

from backend.mindweaver import external, knowledge, practice
from backend.mindweaver.textutil import clean_obj, decode_entities

RAW = "WeChat - 连接10亿人的生活方式 | 聊天&#183;通话&#183;生活服务"
ENTITY_SUMMARY = "2026年5月20日&ensp;&#0183;&ensp;WeChat是一款服务超过10亿用户的社交通讯应用"


class TestDecodeEntities(unittest.TestCase):
    def test_named_numeric_and_leading_zero(self):
        s = decode_entities(ENTITY_SUMMARY)
        self.assertNotIn("&ensp;", s)
        self.assertNotIn("&#0183;", s)
        self.assertIn("·", s)
        self.assertIn("WeChat", s)

    def test_double_encoded(self):
        self.assertEqual(decode_entities("聊天&amp;#183;通话"), "聊天·通话")

    def test_clean_obj_recursive(self):
        d = {"name": RAW, "refs": [{"title": RAW, "snippet": ENTITY_SUMMARY}],
             "score": 3, "ok": True}
        out = clean_obj(d)
        self.assertNotIn("&#183;", json.dumps(out, ensure_ascii=False))
        self.assertEqual(out["score"], 3)
        self.assertEqual(out["ok"], True)


class TestExternalClean(unittest.TestCase):
    def test_hit_title_snippet_site_are_decoded(self):
        h = external._hit(RAW, "https://example.com/a?x=1&amp;y=2",
                          ENTITY_SUMMARY, "so360", "网页&amp;站点")
        blob = json.dumps(h, ensure_ascii=False)
        self.assertNotIn("&#183;", blob)
        self.assertNotIn("&ensp;", blob)
        self.assertNotIn("&amp;", blob)
        self.assertIn("·", h["title"])

    def test_link_entities_decoded(self):
        self.assertEqual(decode_entities("https://a.cn/x?p=1&amp;q=2"),
                         "https://a.cn/x?p=1&q=2")

    def test_parse_bing_decodes_entities(self):
        page = ('<li class="b_algo"><h2><a href="https://a.cn/p?x=1&amp;y=2">'
                '聊天&#183;通话</a></h2><p>2026&ensp;最新&#0183;资料</p></li>')
        hits = external._parse_bing(page, 5, "cn_bing")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["title"], "聊天·通话")
        self.assertNotIn("&ensp;", hits[0]["snippet"])
        self.assertNotIn("&amp;", hits[0]["url"])


class TestKnowledgeAndPractice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name) / "kb.json"
        p.write_text(json.dumps({
            "directions": [{"id": "agent", "name": "智能体", "tech": "", "scene": ""}],
            "reference_projects": [],
            "knowledge": [{
                "id": "K01", "name": RAW, "summary": ENTITY_SUMMARY,
                "direction": "agent", "difficulty": 2,
                "key_tech": ["WeChat&amp;开放接口"], "prerequisites": [], "related": [],
                "references": [{"title": RAW, "url": "https://a.cn/p?x=1&amp;y=2",
                                "type": "doc", "snippet": ENTITY_SUMMARY}],
                "projects": [],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        self.kb = knowledge.KnowledgeBase(p)

    def tearDown(self):
        self.tmp.cleanup()

    def test_kb_load_is_clean(self):
        k = self.kb.get("K01")
        self.assertNotIn("&#183;", k["name"])
        self.assertNotIn("&ensp;", k["summary"])
        self.assertNotIn("&amp;", k["references"][0]["url"])

    def test_kb_write_is_clean(self):
        self.kb.save()
        self.assertNotIn("&#183;", self.kb.path.read_text(encoding="utf-8"))
        self.assertNotIn("&ensp;", self.kb.path.read_text(encoding="utf-8"))

    def test_collect_hit_is_clean(self):
        r = self.kb.collect_hit({"title": RAW, "url": "https://b.cn/p",
                                 "snippet": ENTITY_SUMMARY, "source": "so360",
                                 "source_label": "360 搜索"}, name=RAW)
        blob = json.dumps(r, ensure_ascii=False)
        self.assertNotIn("&#183;", blob)
        self.assertNotIn("&ensp;", blob)

    def test_practice_bank_is_clean(self):
        bank = practice.PracticeEngine(self.kb).generate("K01")
        blob = json.dumps(bank, ensure_ascii=False)
        self.assertNotIn("&#183;", blob)
        self.assertNotIn("&ensp;", blob)
        self.assertNotIn("&amp;", blob)
        result = practice.PracticeEngine(self.kb).check("K01", "K01-Q1", 0, bank)
        self.assertNotIn("&ensp;", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
