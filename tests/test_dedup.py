import unittest

from backend.mindweaver.dedup import cosine, ensure_acyclic, merge_similar, similarity
from backend.mindweaver.models import Node


class TestDedup(unittest.TestCase):
    def test_similarity(self):
        self.assertAlmostEqual(similarity("软件工程概述", "软件工程概述"), 1.0, places=3)
        self.assertLess(similarity("软件工程概述", "数据库索引设计"), 0.5)
        self.assertGreaterEqual(cosine("需求分析", "需求分析"), 0.99)

    def test_merge_similar(self):
        root = Node("root", "中心", 0, [
            Node("n1", "需求分析", 1),
            Node("n2", "需求分析", 1, [Node("n3", "产出说明书", 2)]),
            Node("n4", "系统设计", 1),
        ])
        root, log = merge_similar(root, 0.85)
        self.assertEqual(len(root.children), 2)
        self.assertEqual(len(log), 1)
        self.assertEqual(root.children[0].children[0].label, "产出说明书")

    def test_ensure_acyclic(self):
        a = Node("a", "A", 1)
        b = Node("b", "B", 2)
        a.children = [b]
        b.children = [a]  # 人为构造回边
        root = Node("root", "中心", 0, [a])
        result = ensure_acyclic(root)
        depth = 0
        cur = result
        while cur.children:
            depth += 1
            cur = cur.children[0]
            if depth > 10:
                break
        self.assertLessEqual(depth, 2)


if __name__ == "__main__":
    unittest.main()
