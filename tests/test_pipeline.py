import os
import tempfile
import unittest

from backend.mindweaver.export import to_markdown_outline, to_svg
from backend.mindweaver.pipeline import run_pipeline

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "samples", "软件工程导论.md")


class TestPipeline(unittest.TestCase):
    def test_end_to_end(self):
        res = run_pipeline(SAMPLE)
        self.assertEqual(res["meta"]["source"], "软件工程导论.md")
        self.assertGreater(res["meta"]["blocks"], 0)
        self.assertGreater(len(res["root"].children), 0)
        self.assertGreater(len(res["layout"].nodes), 0)
        self.assertIsInstance(res["merge_log"], list)

    def test_exports(self):
        res = run_pipeline(SAMPLE)
        svg = to_svg(res["layout"])
        outline = to_markdown_outline(res["root"])
        self.assertIn("<svg", svg)
        self.assertIn("<rect", svg)
        self.assertIn("- ", outline)

    def test_custom_params(self):
        res = run_pipeline(SAMPLE, {"dedup_threshold": 0.95, "layout_iterations": 20})
        self.assertEqual(res["params"]["dedup_threshold"], 0.95)
        self.assertEqual(res["params"]["layout_iterations"], 20)


if __name__ == "__main__":
    unittest.main()
