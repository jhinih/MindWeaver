"""V11：对话修改节点必须挂在指定节点下，并触发网页搜索补齐每个节点的网络资料。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.mindweaver import chat as ce
from backend.mindweaver.models import Node
from backend.mindweaver.pipeline import relayout
from backend.mindweaver.store import TaskStore


def tree() -> Node:
    return Node("root", "原神", 0, [
        Node("n1", "角色体系", 1, [
            Node("n11", "七神席位", 2),
        ]),
        Node("n2", "地图探索", 1),
    ])


def web_hit(title: str, url: str, domestic: bool = True) -> dict:
    return {"title": title, "url": url, "snippet": title,
            "source": "so360", "source_label": "360搜索", "type": "web",
            "kind": "web", "domestic": domestic,
            "region": "domestic" if domestic else "overseas",
            "search_engine": "360搜索", "score": 2.0}


def fake_search(query, limit=8, sources=None, timeout=4.0, **kw):
    """模拟国内优先网页搜索：命中标题一定包含检索词，天生与节点相关。"""
    q = str(query).strip()
    hits = [web_hit(f"{q} 最新资料与解读", f"https://cn.example/{abs(hash(q)) % 99999}/a"),
            web_hit(f"{q} 2026 更新汇总", f"https://www.example.org/{abs(hash(q)) % 99999}/b",
                    domestic=False)]
    return {"query": q, "hits": hits[:max(1, min(limit, 4))],
            "diagnostics": [], "sources": sources or [], "candidates_raw": 2,
            "after_gate": 2, "returned": len(hits[:max(1, min(limit, 4))]),
            "domestic_count": 1, "domestic_ratio": 0.5}


class TestAnchorPatch(unittest.TestCase):
    """修改节点：新增分支一律落在选中节点或其子树下。"""

    def test_root_and_invalid_parent_redirected_to_anchor(self):
        d = ce.apply_patch_detail(tree(), {"operations": [
            {"op": "add", "parent": "root", "label": "神之眼设定"},
            {"op": "add", "parent": "nope", "label": "元素反应"},
            {"op": "add", "parent": "n2", "label": "不该去别的分支"},
            {"op": "add", "label": "留空 parent"},
        ]}, anchor="n1")
        self.assertEqual(d["applied"], 4)
        self.assertEqual(len(d["added_ids"]), 4)
        self.assertEqual(len(d["fixes"]), 4)
        labels = [c.label for c in d["root"].children[0].children]
        self.assertIn("神之眼设定", labels)
        self.assertIn("元素反应", labels)
        self.assertIn("不该去别的分支", labels)
        self.assertIn("留空 parent", labels)
        # 其它分支不得被误挂
        self.assertEqual(d["root"].children[1].children, [])
        self.assertTrue(any("已改挂到选中节点" in x for x in d["fixes"]))

    def test_descendant_parent_is_respected(self):
        d = ce.apply_patch_detail(tree(), {"operations": [
            {"op": "add", "parent": "n11", "label": "七神席位补充"},
        ]}, anchor="n1")
        self.assertEqual(d["fixes"], [])
        self.assertEqual(d["root"].children[0].children[0].children[0].label,
                         "七神席位补充")

    def test_no_anchor_falls_back_to_real_root(self):
        d = ce.apply_patch_detail(tree(), {"operations": [
            {"op": "add", "parent": "root", "label": "新分支"},
        ]})
        self.assertEqual(d["applied"], 1)
        self.assertEqual(len(d["root"].children), 3)
        self.assertEqual(d["fixes"], [])


class TestLiveMaterial(unittest.TestCase):
    """答复上下文以本轮网页实时资料为主，且过滤无关命中。"""

    def test_filters_irrelevant_and_prefers_domestic(self):
        def search(query, limit=8, sources=None, timeout=4.0, **kw):
            return {"hits": [
                web_hit("七神席位 最新解读", "https://cn.example/a"),
                web_hit("Agentic Workflow Engine", "https://docs.example.org/llms.txt",
                        domestic=False),
            ]}
        with patch.object(ce.external, "search", side_effect=search):
            live = ce.fetch_live_material(tree(), "n11", "七神席位有哪些设定")
        self.assertTrue(live["hits"])
        self.assertTrue(all("llms.txt" not in h["url"] for h in live["hits"]))
        self.assertIn("本轮网页实时资料", ce.format_live_material(live))
        self.assertIn("本轮网页实时资料", ce.system_text(tree(), "n11", live))
        self.assertTrue(all(s in ce.external.WEB_SOURCES for s in live["sources"]))

    def test_queries_focus_on_selected_node(self):
        qs = ce._live_queries(tree(), "n11", "七神席位有哪些设定")
        self.assertTrue(qs)
        self.assertTrue(all("七神席位" in q for q in qs[:2]))


class TestWebEnrich(unittest.TestCase):
    """补丁应用后：每个节点都有网络最新资料，知识库占比不升反降。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = TaskStore(str(Path(self.tmp) / "tasks.db"))
        self.patcher = patch.object(ce.external, "search", side_effect=fake_search)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.store.close()

    def test_every_node_gets_web_reference(self):
        root = tree()
        old = web_hit("角色体系 旧网页资料", "https://cn.example/old")
        old["origin"] = "web_search"
        root.children[0].refs.append(old)
        root.children[1].refs.append({"title": "知识库静态文献", "url": "https://kb.example/static",
                                      "type": "doc"})
        kb_before = sum(1 for n in ce._iter_nodes(root) for r in n.refs
                        if not ce._is_web_ref(r))
        task = {"source": "测试", "shape": "mindmap"}
        stat = ce.enrich_with_web(root, task, [], "")
        nodes = list(ce._iter_nodes(root))
        self.assertEqual(stat["coverage"], 1.0)
        self.assertEqual(stat["covered_nodes"], len(nodes))
        self.assertTrue(all(any(r.get("origin") == "web_search" for r in n.refs)
                           for n in nodes))
        self.assertEqual(sum(1 for n in nodes for r in n.refs
                             if not ce._is_web_ref(r)), kb_before)
        self.assertGreater(stat["web_ratio"], stat["kb_ratio"])
        self.assertTrue(all(r.get("generated_at") for n in nodes for r in n.refs
                            if r.get("patch_refresh")))
        self.assertTrue(stat["domestic_priority"])

    def test_patch_to_task_adds_under_anchor_with_web_search(self):
        root = tree()
        layout = relayout(root, {"shape": "mindmap"})
        self.store.save("t1", "测试", {"shape": "mindmap"}, root.to_dict(),
                        layout.to_dict(), layout.metrics, [])
        r = ce.patch_to_task(self.store, "t1", {"operations": [
            {"op": "add", "parent": "root", "label": "神之眼设定"},
            {"op": "add", "parent": "n1", "label": "元素反应"},
        ]}, anchor="n1", query="原神 角色体系")
        self.assertEqual(r["applied"], 2)
        self.assertEqual(r["anchor"], "n1")
        self.assertEqual(len(r["added_ids"]), 2)
        self.assertTrue(r["fixes"])
        saved = Node.from_dict(self.store.get("t1")["structure"])
        labels = [c.label for c in saved.children[0].children]
        self.assertIn("神之眼设定", labels)
        self.assertIn("元素反应", labels)
        new_nodes = [c for c in saved.children[0].children if c.id in r["added_ids"]]
        self.assertTrue(all(any(x.get("origin") == "web_search" for x in n.refs)
                           for n in new_nodes))
        self.assertEqual(r["web_search"]["coverage"], 1.0)
        self.assertGreater(r["web_search"]["web_ratio"], r["web_search"]["kb_ratio"])
        self.assertTrue(all(x.get("patch_refresh") for n in new_nodes for x in n.refs
                            if x.get("origin") == "web_search"))


if __name__ == "__main__":
    unittest.main()
