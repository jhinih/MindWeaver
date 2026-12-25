"""巩固练习生成、作答判定与掌握度追踪的单元测试。"""
import os
import tempfile
import unittest

from backend.mindweaver.knowledge import KB
from backend.mindweaver.practice import (MasteryStore, PracticeEngine,
                                         to_practice_markdown)


class TestPractice(unittest.TestCase):
    def setUp(self):
        self.engine = PracticeEngine()

    def test_generate_three_questions(self):
        bank = self.engine.generate("K12")
        self.assertEqual(bank["knowledge"], "K12")
        self.assertTrue(bank["offline"])
        self.assertEqual(len(bank["questions"]), 3)
        self.assertTrue(all(q["references"] for q in bank["questions"]))
        self.assertTrue(all(q["evidence"] for q in bank["questions"]))
        self.assertEqual(bank["questions"][1]["type"], "single")
        self.assertEqual(bank["questions"][2]["type"], "short")

    def test_deterministic(self):
        self.assertEqual(self.engine.generate("K20"), self.engine.generate("K20"))

    def test_check_single(self):
        bank = self.engine.generate("K12")
        self.assertTrue(self.engine.check("K12", "K12-Q2", 0, bank)["correct"])
        self.assertFalse(self.engine.check("K12", "K12-Q2", 2, bank)["correct"])

    def test_check_short_keywords(self):
        bank = self.engine.generate("K12")
        q = bank["questions"][2]
        text = " ".join(q["keywords"])
        self.assertTrue(self.engine.check("K12", "K12-Q3", text, bank)["correct"])
        self.assertFalse(self.engine.check("K12", "K12-Q3", "不知道", bank)["correct"])

    def test_unknown(self):
        with self.assertRaises(KeyError):
            self.engine.generate("NOPE")
        with self.assertRaises(KeyError):
            self.engine.check("K12", "NOPE-Q9", 0)

    def test_mastery_store(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            store = MasteryStore(path)
            store.record("K12", True)
            r = store.record("K12", True)
            self.assertEqual(r["mastery"], 1.0)
            self.assertEqual(r["status"], "已掌握")
            self.assertEqual(len(store.all()), 1)
            stats = store.stats()
            self.assertEqual(stats["practiced"], 1)
            total = KB.stats()["knowledge_count"]
            self.assertEqual(stats["total_knowledge"], total)
            self.assertAlmostEqual(stats["coverage"], round(1 / total, 4))
            store.close()
        finally:
            os.remove(path)

    def test_markdown_export(self):
        md = to_practice_markdown(self.engine.generate("K12"))
        self.assertIn("巩固练习", md)
        self.assertIn("查证链接", md)
        self.assertIn("https://", md)


if __name__ == "__main__":
    unittest.main()
