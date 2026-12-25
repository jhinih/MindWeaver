import unittest

from backend.mindweaver.extractor import build_tree, font_levels, key_phrase
from backend.mindweaver.models import Block


class TestExtractor(unittest.TestCase):
    def test_key_phrase(self):
        phrase = key_phrase("软件工程是把系统化方法用于开发。另一个较短的句子。")
        self.assertTrue(phrase)
        self.assertLessEqual(len(phrase), 26)

    def test_build_tree_levels(self):
        blocks = [Block("导论", "heading", 1, 1),
                  Block("概述", "heading", 2, 2),
                  Block("软件工程的基本概念。", "paragraph", 0, 3)]
        root = build_tree(blocks)
        self.assertEqual(root.children[0].level, 1)
        self.assertEqual(root.children[0].children[0].level, 2)
        self.assertEqual(root.children[0].children[0].children[0].level, 3)

    def test_source_ref(self):
        blocks = [Block("需求", "heading", 1, 7, source="a.md")]
        node = build_tree(blocks).children[0]
        self.assertEqual(node.source_ref["file"], "a.md")
        self.assertEqual(node.source_ref["position"], 7)

    def test_font_levels(self):
        blocks = [Block("大标题", font_size=20), Block("小标题", font_size=14),
                  Block("正文", font_size=10)]
        levels = font_levels(blocks)
        self.assertEqual(levels[20.0], 1)
        self.assertEqual(levels[10.0], 0)


if __name__ == "__main__":
    unittest.main()
