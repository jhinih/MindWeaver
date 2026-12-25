"""V4：分支定向检索、分批模型挂接、节点资料覆盖率兜底。"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from backend import api
from backend.mindweaver import external, generator, links, llm
from backend.mindweaver.models import Node


def hit(url, title, snippet="", source="arxiv", branch="", query="主题"):
    return {"rank": 0, "title": title, "url": url, "source": source,
            "source_label": external.SOURCE_LABELS[source],
            "type": external.SOURCE_TYPES[source], "snippet": snippet,
            "score": 1.0, "branch": branch, "query": query}


def search_result(query, hits):
    return {"query": query, "hits": hits,
            "diagnostics": [{"source": "arxiv", "label": "arXiv 预印本", "status": "ok",
                             "count": len(hits), "elapsed": 0.2, "error": ""}],
            "candidates_raw": len(hits), "after_gate": len(hits),
            "returned": len(hits), "sources": external.SOURCES, "limit": 10}


CFG = type("C", (), {"configured": True, "model": "deepseek-chat",
                     "deep_model": "deepseek-reasoner"})()
EMPTY_SEARCH = {"query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
                "after_gate": 0, "returned": 0, "sources": [], "limit": 3}


def tree(n_per_branch=6, branches=3):
    root = Node("root", "AI Agent 框架与 MCP 协议", 0)
    for b in range(branches):
        top = Node(f"b{b}", f"分支{b}主题", 1)
        for i in range(n_per_branch):
            top.children.append(Node(f"n{b}_{i}", f"分支{b}节点{i}", 2))
        root.children.append(top)
    return root


class DirectedSearch(unittest.TestCase):
    def test_branch_queries_become_search_directions(self):
        bq = {"需求获取": "requirements elicitation", "需求建模": "requirements modeling"}
        qs = links._build_queries("软件需求工程", list(bq), ["software requirements"], bq)
        self.assertIn("软件需求工程", [q for q, _ in qs])
        self.assertIn(("requirements elicitation", "需求获取"), qs)
        self.assertIn(("requirements modeling", "需求建模"), qs)

    def test_candidates_keep_direction_and_branch_ownership(self):
        def fake(q, limit=8, **kw):
            if q == "agent memory":
                return search_result(q, [hit("https://e/memory", "Agent Memory Survey",
                                            "memory retrieval", "openalex", "记忆检索", q)])
            return search_result(q, [hit("https://e/topic", "Agent Framework Overview",
                                         "agent framework", "arxiv", "", q)])

        with patch.object(links.external, "search", side_effect=fake):
            r = links.search_candidates("AI Agent", ["记忆检索"],
                                        branch_queries={"记忆检索": "agent memory"}, limit=30)
        self.assertIn("agent memory", r["queries"])
        self.assertEqual([h["rank"] for h in r["hits"]], list(range(1, len(r["hits"]) + 1)))
        own = [h for h in r["hits"] if h["branch"] == "记忆检索"]
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]["query"], "agent memory")
        self.assertTrue(all("query" in d and "branch" in d for d in r["diagnostics"]))
        self.assertIn({"query": "agent memory", "branch": "记忆检索"}, r["query_pairs"])


class BatchedAttachAndCoverage(unittest.TestCase):
    def setUp(self):
        self.root = tree(n_per_branch=6, branches=3)
        self.hits = [hit(f"https://e/{i}", f"分支{i % 3}相关资料 {i}",
                         f"分支{i % 3}节点", "openalex",
                         f"分支{i % 3}主题", f"dir{i}") for i in range(30)]
        for i, h in enumerate(self.hits, 1):
            h["rank"] = i
        self.cand = {"hits": self.hits, "queries": ["AI Agent 框架与 MCP 协议"],
                     "query_pairs": [], "diagnostics": [], "candidates_raw": 60,
                     "after_gate": 50, "sources": external.SOURCES, "elapsed": 1.2}

    def test_every_node_gets_at_least_two_real_links(self):
        # 模型故意沉默：仅靠「候选补挂 + 覆盖兜底」也要把资料铺满整张图
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=self.cand), \
             patch.object(links.external, "search", return_value=EMPTY_SEARCH), \
             patch.object(links.llm, "chat_json", return_value={"links": []}):
            r = links.attach(self.root, "AI Agent 框架与 MCP 协议", limit=30)
        nodes = list(links._iter(self.root))
        self.assertEqual(r["batches"], 3)
        self.assertEqual(r["node_count"], len(nodes))
        self.assertGreaterEqual(r["covered_nodes"], len(nodes) - 1)
        self.assertGreaterEqual(r["coverage"], 0.95)
        self.assertTrue(all(len(n.refs) >= links.TARGET_PER_NODE
                            for n in nodes if n.id != "root"))
        # 与中心主题毫无词面/术语证据的分支定向资料，不再为凑覆盖率硬挂到 root
        self.assertEqual(len(self.root.refs), 0)
        self.assertTrue(all(len(n.refs) <= links.PER_NODE for n in nodes))
        urls = {x["url"] for n in nodes for x in n.refs}
        self.assertTrue(urls <= {h["url"] for h in self.hits})   # 绝不编造 URL
        self.assertTrue(all(x["origin"] == "web_search" and x["reason"] for n in nodes for x in n.refs))
        per_hit = {}
        for n in nodes:
            for x in n.refs:
                per_hit[x["url"]] = per_hit.get(x["url"], 0) + 1
        self.assertTrue(all(v <= links.MAX_PER_HIT for v in per_hit.values()))
        self.assertGreaterEqual(r["refs_per_node"], 1.8)

    def test_batch_results_are_validated_against_that_batch(self):
        calls = []

        def fake_chat(system, user, **kw):
            calls.append(user)
            # 每批只给本批第一个节点挂本批候选里的第一个编号，验证 id/rank 必须属于本批
            first = [ln for ln in user.splitlines() if ln.startswith("- ")][0]
            nid = first[2:].split("：")[0]
            import re
            rank = int(re.search(r"- rank (\d+)｜", user).group(1))
            return {"links": [{"id": nid, "rank": rank, "reason": "本批相关"}]}

        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=self.cand), \
             patch.object(links.external, "search", return_value=EMPTY_SEARCH), \
             patch.object(links.llm, "chat_json", side_effect=fake_chat):
            r = links.attach(self.root, "AI Agent 框架与 MCP 协议", limit=30)
        self.assertEqual(len(calls), r["batches"])
        self.assertTrue(all(x["status"] == "ok" for x in r["batch_info"]))
        # 模型给 root 挂的分支定向资料会被相关性护栏剔除（定向资料只落本分支）
        self.assertGreater(r["rejected"]["无相关证据"], 0)
        self.assertGreaterEqual(r["coverage"], 0.95)

    def test_branch_directed_hit_lands_on_its_own_branch(self):
        """分支定向资料优先落到该分支下的节点（质量，而非随机凑数）。"""
        bmap = links._branch_map(self.root)
        node = self.root.children[2].children[0]
        own = hit("https://e/own", "分支2相关资料", "分支2节点", "openalex",
                  "分支2主题", "dir2")
        other = hit("https://e/other", "分支0相关资料", "分支0节点", "openalex",
                    "分支0主题", "dir0")
        self.assertGreater(links._node_score(own, node, bmap, "AI Agent"),
                           links._node_score(other, node, bmap, "AI Agent"))


class GeneratorAndApiWiring(unittest.TestCase):
    def test_plan_branch_queries_reach_attach(self):
        plan = {"branches": ["需求获取", "需求建模"],
                "queries": ["requirements engineering", "requirements elicitation", "UML modeling"],
                "branch_queries": {"需求获取": "requirements elicitation",
                                   "需求建模": "requirements modeling"}}
        struct = {"children": [{"label": "需求获取", "children": [{"label": "访谈"}]},
                               {"label": "需求建模", "children": [{"label": "用例图"}]}]}
        captured = {}

        def fake_chat(system, user, **kw):
            if "结构规划师" in system:
                return json.dumps(plan, ensure_ascii=False)
            if "结构撰写师" in system:
                return json.dumps(struct, ensure_ascii=False)
            return json.dumps({"notes": []}, ensure_ascii=False)

        def fake_attach(root, topic, *a, **kw):
            captured.update(kw)
            captured["args"] = a
            captured["topic"] = topic
            return {"mode": "ai_live", "attached": 0, "hits": [], "queries": [],
                    "diagnostics": [], "candidates_raw": 0, "after_gate": 0}

        cfg = llm.ModelConfig(mode="model", base_url="http://mock/v1",
                              api_key="sk-test", model="chat-x", source="settings")
        with patch.object(llm, "resolve", return_value=cfg), \
             patch.object(llm, "chat", side_effect=fake_chat), \
             patch.object(generator.links, "attach", side_effect=fake_attach):
            generator.generate_tree("软件需求工程")
        self.assertEqual(captured["limit"], links.DEFAULT_CANDIDATES)
        self.assertIn("需求获取", captured["branch_queries"])
        self.assertEqual(len(captured["args"][2]), 3)   # 骨架给的 3 个英文检索方向

    def test_refresh_reuses_previous_directions(self):
        captured = {}

        def fake_attach(root, topic, *a, **kw):
            captured.update(kw)
            return {"mode": "ai_live", "attached": 0, "hits": [], "queries": [],
                    "diagnostics": []}

        task = {"structure": tree().to_dict(), "params": {}, "source": "用户提示词",
                "knowledge_hits": [], "generation": {"external": {
                    "query_pairs": [{"query": "agent memory", "branch": "记忆检索"},
                                    {"query": "MCP protocol", "branch": ""}]}}}
        with patch.object(api, "store") as st, \
             patch.object(api.links, "attach", side_effect=fake_attach), \
             patch.object(api, "relayout") as rel, \
             patch.object(api, "collect_references", return_value=[]):
            st.get.return_value = task
            rel.return_value = type("L", (), {"to_dict": lambda s: {}, "metrics": {}})()
            api.refresh_task_references(
                "t1", api.RefreshReferencesRequest(query="", limit=30))
        self.assertIn("agent memory", captured["model_queries"])
        self.assertEqual(captured["branch_queries"], {"记忆检索": "agent memory"})
        self.assertEqual(captured["limit"], 30)


if __name__ == "__main__":
    unittest.main()
