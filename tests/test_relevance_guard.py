"""V5：参考资料相关性护栏——不相关的别挂，知识库静态链接也要相关，缺资料就定向补检索。"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.mindweaver import external, generator, links, llm, relevance
from backend.mindweaver.models import Node
from backend.mindweaver import pipeline

CFG = type("C", (), {"configured": True, "model": "deepseek-chat",
                     "deep_model": "deepseek-reasoner"})()
EMPTY = {"query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
         "after_gate": 0, "returned": 0, "sources": [], "limit": 3}


def hit(rank, title, url, snippet="", branch="", query="topic", source="arxiv", **kw):
    h = {"rank": rank, "title": title, "url": url, "source": source,
         "source_label": external.SOURCE_LABELS[source],
         "type": external.SOURCE_TYPES[source], "snippet": snippet,
         "score": 1.0, "branch": branch, "query": query}
    h.update(kw)
    return h


def cand(hits, queries=None, pairs=None):
    return {"hits": hits, "queries": queries or ["MCP 协议"],
            "query_pairs": pairs or [], "diagnostics": [],
            "candidates_raw": len(hits), "after_gate": len(hits),
            "sources": external.SOURCES, "elapsed": 0.3}


def tree():
    root = Node("root", "MCP 协议", 0)
    b1 = Node("b1", "工具与上下文接入", 1)
    b1.children = [Node("n11", "工具注册与发现", 2), Node("n12", "工具调用流程", 2)]
    b2 = Node("b2", "记忆检索", 1)
    b2.children = [Node("n21", "向量检索", 2)]
    root.children = [b1, b2]
    return root


class RelevanceRules(unittest.TestCase):
    def test_branch_directed_never_leaves_its_branch(self):
        h = hit(1, "Dynamic MCP Tool Discovery", "https://e/a", branch="工具与上下文接入")
        s, match = relevance.judge(h, "向量检索", "记忆检索", "MCP 协议",
                                   node_id="n21", is_root=False)
        self.assertEqual((s, match), (0.0, ""))
        bank = relevance.build_bank(model_queries=["tool discovery in MCP"])
        s2, _ = relevance.judge(h, "工具注册与发现", "工具与上下文接入", "MCP 协议",
                                bank, node_id="n11")
        self.assertGreater(s2, 0)
        # 只有分支归属、没有词面/术语证据时不算相关
        self.assertEqual(relevance.judge(h, "工具注册与发现", "工具与上下文接入",
                                         "MCP 协议", node_id="n11")[0], 0.0)

    def test_node_directed_never_leaves_its_node(self):
        h = hit(1, "Vector Retrieval for Agent Memory", "https://e/b",
                node_id="n21", branch="记忆检索")
        self.assertEqual(relevance.judge(h, "工具调用流程", "工具与上下文接入",
                                         node_id="n12")[0], 0.0)
        self.assertGreater(relevance.judge(h, "向量检索", "记忆检索",
                                           node_id="n21")[0], 0)

    def test_cross_language_terms_bridge_chinese_node_and_english_paper(self):
        bank = relevance.build_bank(model_queries=["tool discovery in MCP"])
        h = hit(1, "A Survey of Tool Discovery in Model Context Protocol",
                "https://e/c", snippet="dynamic tool registration")
        s, match = relevance.judge(h, "工具注册与发现", "工具与上下文接入",
                                   "MCP 协议", bank)
        self.assertGreater(s, 0)
        self.assertIn("主题术语", match)

    def test_paper_with_no_evidence_is_rejected(self):
        bank = relevance.build_bank(model_queries=["MCP protocol"], queries=["MCP 协议"])
        h = hit(1, "Taiji Unified Field Theory and Seven-Layer AI Architecture",
                "https://e/x", snippet="a comparative analysis of standard paradigms")
        s, match = relevance.judge(h, "工具调用流程", "工具与上下文接入",
                                   "MCP 协议", bank)
        self.assertEqual((s, match), (0.0, ""))


class AttachGuard(unittest.TestCase):
    def setUp(self):
        self.root = tree()

    def test_model_suggestion_without_evidence_is_dropped(self):
        hs = [hit(1, "Taiji Unified Field Theory and Seven-Layer AI Architecture",
                  "https://e/x", snippet="a comparative analysis of standard paradigms")]
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=cand(hs)), \
             patch.object(links.external, "search", return_value=EMPTY), \
             patch.object(links.llm, "chat_json", return_value={
                 "links": [{"id": "n11", "rank": 1, "reason": "架构依据"}]}):
            r = links.attach(self.root, "MCP 协议", limit=30)
        self.assertEqual(r["model_attached"], 0)
        self.assertGreater(r["rejected"]["无相关证据"], 0)
        self.assertEqual(len(links._node_payload(self.root)), 6)
        self.assertEqual(sum(len(n.refs) for n in links._iter(self.root)), 0)

    def test_related_attachments_carry_relevance_metadata(self):
        hs = [hit(1, "Dynamic MCP Tool Discovery", "https://e/a",
                  branch="工具与上下文接入", query="tool discovery in MCP"),
              hit(2, "Vector Retrieval for Agent Memory", "https://e/b",
                  branch="记忆检索", query="agent memory retrieval")]
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=cand(hs)), \
             patch.object(links.external, "search", return_value=EMPTY), \
             patch.object(links.llm, "chat_json", return_value={"links": []}):
            r = links.attach(self.root, "MCP 协议", limit=30,
                             branch_queries={"工具与上下文接入": "tool discovery in MCP",
                                             "记忆检索": "agent memory retrieval"})
        refs = [x for n in links._iter(self.root) for x in n.refs]
        self.assertTrue(refs)
        self.assertTrue(all(x["relevance"] >= links.MIN_RELEVANCE and x["match"]
                            for x in refs))
        self.assertTrue(all(x["origin"] == "web_search" for x in refs))
        self.assertGreater(r["avg_relevance"], 0)
        # 定向资料只落本分支
        self.assertTrue(all(x.get("branch") != "记忆检索" or n.id in ("b2", "n21")
                            for n in links._iter(self.root) for x in n.refs))

    def test_targeted_lookup_fills_only_its_own_node(self):
        hs = [hit(1, "Dynamic MCP Tool Discovery", "https://e/a",
                  branch="工具与上下文接入", query="tool discovery in MCP")]

        def fake_search(query, limit=8, **kw):
            if "vector" in query.lower():
                return {"query": query, "hits": [hit(1, "Vector Retrieval for Agent Memory",
                                                     "https://e/v", "vector retrieval")],
                        "diagnostics": [], "candidates_raw": 1, "after_gate": 1,
                        "returned": 1, "sources": [], "limit": limit}
            return EMPTY

        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=cand(hs)), \
             patch.object(links.external, "search", side_effect=fake_search), \
             patch.object(links.llm, "chat_json", return_value={"links": []}):
            r = links.attach(self.root, "MCP 协议", limit=30,
                             node_terms={"n21": "vector retrieval agent memory"})
        self.assertGreater(r["targeted_attached"], 0)
        self.assertTrue(any(q["node"] == "n21" for q in r["targeted_queries"]))
        n21 = next(n for n in links._iter(self.root) if n.id == "n21")
        self.assertTrue(any(x["url"] == "https://e/v" for x in n21.refs))
        self.assertFalse(any(x["url"] == "https://e/v"
                             for n in links._iter(self.root) if n.id != "n21"
                             for x in n.refs))
        targeted = next(x for x in n21.refs if x["url"] == "https://e/v")
        self.assertIn("节点定向检索", targeted["match"])


class KnowledgeBaseSeparation(unittest.TestCase):
    """知识库是另一套逻辑：只关联知识点，绝不向导图节点注入静态参考链接。"""

    def test_knowledge_base_never_injects_reference_links(self):
        root = Node("root", "软件需求工程", 0)
        n = Node("n1", "用例图建模", 1)
        root.children = [n]
        k = {"id": "K99", "name": "大语言模型推理与提示工程", "score": 0.9,
             "summary": "推理与提示", "key_tech": ["ReAct", "Chain-of-Thought"],
             "references": [
                 {"title": "ReAct: Synergizing Reasoning and Acting in Language Models",
                  "url": "https://arxiv.org/abs/2210.03629", "type": "paper"},
                 {"title": "小麦锈病防治与田间管理", "url": "https://e/wheat", "type": "doc"},
             ]}
        with patch.object(pipeline.KB, "search", return_value=[k]):
            hits = pipeline.annotate_knowledge(root, 0.5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(n.knowledge, ["K99"])
        self.assertEqual(n.note, "推理与提示")
        self.assertEqual(n.refs, [])
        self.assertEqual(pipeline.collect_references(root), [])


class DetailTermWiring(unittest.TestCase):
    def test_detail_terms_reach_attach(self):
        captured = {}

        def fake_chat(system, user, **kw):
            if "结构规划师" in system:
                return '{"branches":["需求获取"],"queries":["requirements engineering"],"branch_queries":{"需求获取":"requirements elicitation"}}'
            if "结构撰写师" in system:
                return '{"children":[{"label":"需求获取","children":[{"label":"访谈"}]}]}'
            return '{"notes":[{"id":"n_ai_1","note":"访谈法","term":"stakeholder interview"},{"id":"n_ai_2","note":"收集诉求","term":"requirements elicitation interview"}]}'

        def fake_attach(root, topic, *a, **kw):
            captured.update(kw)
            return {"mode": "ai_live", "attached": 0, "hits": [], "queries": [],
                    "diagnostics": [], "candidates_raw": 0, "after_gate": 0}

        cfg = llm.ModelConfig(mode="model", base_url="http://mock/v1",
                              api_key="sk-test", model="chat-x", source="settings")
        with patch.object(llm, "resolve", return_value=cfg), \
             patch.object(llm, "chat", side_effect=fake_chat), \
             patch.object(generator.links, "attach", side_effect=fake_attach), \
             patch.object(generator, "annotate_knowledge", return_value=[]):
            generator.generate_tree("软件需求工程")
        self.assertIn("n_ai_1", captured["node_terms"])
        self.assertEqual(captured["node_terms"]["n_ai_1"], "stakeholder interview")


if __name__ == "__main__":
    unittest.main()
