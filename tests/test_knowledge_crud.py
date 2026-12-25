"""知识库增删改查（知识点 / 参考链接 / 方向）与索引重建的单元测试。"""
import shutil
import tempfile
import unittest
from pathlib import Path

from backend.mindweaver.knowledge import DEFAULT_DATA, KnowledgeBase


class TestKnowledgeCrud(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = Path(self.tmp) / "ai_knowledge.json"
        shutil.copy(DEFAULT_DATA, self.path)
        self.kb = KnowledgeBase(self.path)
        self.base_items = len(self.kb.items)
        self.base_links = self.kb.stats()["reference_link_count"]

    def test_item_add_update_delete_and_reload(self):
        item = self.kb.add_item({
            "name": "测试知识点", "summary": "用于验证增删改查",
            "direction": "agent", "key_tech": ["T1", "T2"],
            "references": [{"title": "测试链接", "url": "https://example.com/x", "type": "doc"}],
        })
        self.assertTrue(item["id"].startswith("K"))
        self.assertEqual(len(self.kb.items), self.base_items + 1)
        self.assertEqual(self.kb.stats()["reference_link_count"], self.base_links + 1)
        # 新建后检索索引必须重建
        self.assertTrue(self.kb.search("测试知识点"))

        self.kb.update_item(item["id"], {"name": "测试知识点改", "difficulty": 3})
        self.assertEqual(self.kb.get(item["id"])["name"], "测试知识点改")
        self.assertEqual(self.kb.get(item["id"])["difficulty"], 3)

        self.kb.delete_item(item["id"])
        self.assertEqual(len(self.kb.items), self.base_items)
        self.assertEqual(self.kb.stats()["reference_link_count"], self.base_links)
        fresh = KnowledgeBase(self.path)
        self.assertEqual(len(fresh.items), self.base_items)
        self.assertIsNone(fresh.get(item["id"]))

    def test_delete_item_cleans_relations(self):
        new = self.kb.add_item({"name": "待删", "summary": "关系清理", "direction": "agent",
                               "related": ["K12"]})
        self.kb.update_item("K12", {"related": [new["id"], "K01"]})
        self.kb.delete_item(new["id"])
        self.assertNotIn(new["id"], self.kb.get("K12")["related"])

    def test_reference_crud(self):
        self.kb.add_reference("K12", {"title": "新链接", "url": "https://example.com/r", "type": "paper"})
        self.assertEqual(len(self.kb.get("K12")["references"]), 3)
        self.kb.update_reference("K12", "https://example.com/r",
                                 {"title": "新链接改", "url": "https://example.com/r2", "type": "repo"})
        urls = [r["url"] for r in self.kb.get("K12")["references"]]
        self.assertIn("https://example.com/r2", urls)
        self.assertNotIn("https://example.com/r", urls)
        self.kb.delete_reference("K12", "https://example.com/r2")
        self.assertEqual(len(self.kb.get("K12")["references"]), 2)
        self.assertEqual(self.kb.stats()["reference_link_count"], self.base_links)

    def test_direction_crud(self):
        self.kb.add_direction({"id": "test_dir", "name": "测试方向", "tech": "T", "scene": "S"})
        self.assertEqual(len(self.kb.directions()), 8)
        self.kb.update_direction("test_dir", {"name": "测试方向改"})
        self.assertEqual(self.kb.dir_by_id["test_dir"]["name"], "测试方向改")
        self.kb.delete_direction("test_dir")
        self.assertEqual(len(self.kb.directions()), 7)

    def test_validation_errors(self):
        with self.assertRaises(ValueError):
            self.kb.add_item({"name": "缺方向", "summary": "x", "direction": "nope"})
        with self.assertRaises(ValueError):
            self.kb.add_item({"name": "", "summary": "x", "direction": "agent"})
        with self.assertRaises(ValueError):
            self.kb.add_item({"name": "重复", "summary": "x", "direction": "agent", "id": "K12"})
        with self.assertRaises(ValueError):
            self.kb.add_reference("K12", {"title": "重复", "url": self.kb.get("K12")["references"][0]["url"]})
        with self.assertRaises(KeyError):
            self.kb.delete_item("NOPE")
        self.kb.add_item({"name": "占位", "summary": "x", "direction": "agent"})
        self.kb.add_direction({"id": "busy_dir", "name": "占用方向"})
        self.kb.update_item("K43", {"direction": "busy_dir"})
        with self.assertRaises(ValueError):
            self.kb.delete_direction("busy_dir")
