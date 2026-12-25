import os
import tempfile
import unittest

from backend.mindweaver.pipeline import relayout, run_pipeline


SAMPLE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "samples", "软件工程导论.md")


class TestLayout(unittest.TestCase):
    def test_no_overlap_and_no_crossing(self):
        res = run_pipeline(SAMPLE)
        m = res["layout"].metrics
        self.assertEqual(m["overlap_pairs"], 0)
        self.assertEqual(m["crossing_edges"], 0)
        self.assertEqual(m["edge_count"], m["node_count"] - 1)

    def test_deterministic(self):
        a = run_pipeline(SAMPLE)["layout"].to_dict()
        b = run_pipeline(SAMPLE)["layout"].to_dict()
        self.assertEqual(a, b)

    def test_relayout_after_edit(self):
        res = run_pipeline(SAMPLE)
        root = res["root"]
        root.children[0].children.append(
            type(root)("n_custom_1", "新增节点", 2, [], {}))
        layout = relayout(root)
        self.assertEqual(layout.metrics["node_count"],
                         res["layout"].metrics["node_count"] + 1)


if __name__ == "__main__":
    unittest.main()
