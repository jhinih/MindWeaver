"""图型就地切换（资料不丢）与习题解析注释的单元测试。"""
import tempfile
import unittest
from pathlib import Path

from backend.mindweaver.models import Node
from backend.mindweaver.pipeline import relayout
from backend.mindweaver.practice import PracticeEngine
from backend.mindweaver.store import TaskStore


class TestShapeSwitch(unittest.TestCase):
    def test_update_shape_keeps_structure_and_materials(self):
        tmp = tempfile.mkdtemp()
        store = TaskStore(str(Path(tmp) / "tasks.db"))
        root = Node("root", "中心", 0, [
            Node("n1", "分支", 1, source_ref={"file": "a.md", "snippet": "原文"},
                 refs=[{"title": "L", "url": "https://x", "type": "doc"}],
                 knowledge=["K12"], note="说明"),
        ])
        structure = root.to_dict()
        layout = relayout(root, {"shape": "mindmap"})
        store.save("t1", "测试", {"shape": "mindmap"}, structure,
                   layout.to_dict(), layout.metrics, [])
        for shape in ("flowchart", "fishbone", "mindmap"):
            params = {"shape": shape}
            lay = relayout(Node.from_dict(structure), params)
            store.update_shape("t1", params, lay.to_dict(), lay.metrics)
            t = store.get("t1")
            self.assertEqual(t["params"]["shape"], shape)
            self.assertEqual(t["metrics"]["shape"], shape)
            self.assertEqual(t["structure"], structure)
            self.assertEqual(t["source"], "测试")
        # /api/tasks/{tid}/shape 只动 params/layout/metrics，不动节点树
        self.assertEqual(store.get("t1")["structure"]["children"][0]
                         ["source_ref"]["snippet"], "原文")
        store.close()


class TestPracticeExplanation(unittest.TestCase):
    def setUp(self):
        self.engine = PracticeEngine()

    def test_questions_have_explanations(self):
        bank = self.engine.generate("K12", 3)
        for q in bank["questions"]:
            self.assertTrue(q.get("explanation"), f"{q['qid']} 缺解析注释")
            self.assertTrue(q.get("evidence"))
        self.assertIn("summary", bank["questions"][0]["explanation"])
        self.assertIn("参考作答", bank["questions"][2]["explanation"])

    def test_check_returns_explanation_and_evidence(self):
        r = self.engine.check("K12", "K12-Q1", 0)
        self.assertTrue(r["correct"])
        self.assertTrue(r["explanation"])
        self.assertEqual(r["evidence"], "依据知识点库 summary 字段")
        self.assertEqual(r["knowledge"], "K12")
        self.assertEqual(r["name"], "引用溯源与可核验生成")

    def test_short_answer_keyword_hits(self):
        q = self.engine.generate("K12")["questions"][2]
        good = " ".join(q["keywords"][:2])
        r = self.engine.check("K12", q["qid"], good)
        self.assertTrue(r["correct"])
        self.assertEqual(len(r["keywords_hit"]), 2)
        self.assertTrue(r["explanation"].startswith("参考作答"))
        bad = self.engine.check("K12", q["qid"], "无关内容")
        self.assertFalse(bad["correct"])
        self.assertEqual(bad["keywords_hit"], [])
