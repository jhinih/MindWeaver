"""五维评测报告、雷达图、多图型布局与知识点关联的单元测试。"""
import unittest
from pathlib import Path

from backend.mindweaver.export import to_markdown_outline, to_svg
from backend.mindweaver.pipeline import collect_references, run_pipeline
from backend.mindweaver.report import DIMENSIONS, evaluate, radar_svg, to_report_markdown

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = str(ROOT / "samples" / "软件工程导论.md")
KB_SAMPLE = str(ROOT / "samples" / "AI知识点导览.md")


class TestReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run_pipeline(SAMPLE)
        cls.task = {"id": "unit-test", "source": "软件工程导论.md",
                    "metrics": cls.res["layout"].metrics,
                    "structure": cls.res["root"].to_dict(),
                    "layout": cls.res["layout"].to_dict()}

    def test_evaluate_dimensions(self):
        r = evaluate(self.task)
        self.assertEqual(len(r["dimensions"]), 5)
        self.assertEqual([d["name"] for d in r["dimensions"]], DIMENSIONS)
        self.assertTrue(all(0 <= d["score"] <= 1 for d in r["dimensions"]))
        self.assertTrue(all(d["evidence"] and d["action"] for d in r["dimensions"]))
        self.assertAlmostEqual(r["total"],
                               round(sum(d["score"] * d["weight"] for d in r["dimensions"]), 4))
        self.assertIn(r["focus"]["name"], DIMENSIONS)

    def test_radar_and_markdown(self):
        r = evaluate(self.task)
        svg = radar_svg(r)
        self.assertIn("<svg", svg)
        self.assertTrue(all(d in svg for d in DIMENSIONS))
        md = to_report_markdown(r)
        self.assertIn("评测报告", md)
        self.assertIn("能力覆盖", md)

    def test_three_shapes(self):
        for shape in ("mindmap", "flowchart", "fishbone"):
            with self.subTest(shape=shape):
                r = run_pipeline(SAMPLE, {"shape": shape})
                m = r["layout"].metrics
                self.assertEqual(m["shape"], shape)
                self.assertEqual(m["node_count"], 24)
                self.assertEqual(m["overlap_pairs"], 0)
                self.assertEqual(m["crossing_edges"], 0)

    def test_knowledge_annotation_and_references(self):
        r = run_pipeline(KB_SAMPLE)
        m = r["layout"].metrics
        self.assertGreater(m["node_count"], 100)
        self.assertGreater(m["reference_coverage"], 0.9)
        self.assertGreater(len(r["knowledge_hits"]), 50)
        self.assertGreater(len(r["references"]), 60)
        urls = [x["url"] for x in r["references"]]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertEqual(collect_references(r["root"]), r["references"])

    def test_export_with_references(self):
        r = run_pipeline(KB_SAMPLE)
        md = to_markdown_outline(r["root"], references=r["references"],
                                 knowledge_hits=r["knowledge_hits"])
        self.assertIn("## 参考链接", md)
        self.assertIn("## 关联 AI 知识点", md)
        svg = to_svg(r["layout"])
        self.assertIn("参考链接", svg)


if __name__ == "__main__":
    unittest.main()
