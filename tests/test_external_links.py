"""AI 实时参考链接：外部检索判据、候选编号护栏、挂接元数据与降级路径。"""
import unittest
from unittest.mock import patch

from backend.mindweaver import external, links
from backend.mindweaver.models import Node
from backend.mindweaver.pipeline import collect_references


def hit(rank, title, url, source="arxiv", snippet=""):
    return {"rank": rank, "title": title, "url": url, "source": source,
            "source_label": external.SOURCE_LABELS[source], "type": external.SOURCE_TYPES[source],
            "snippet": snippet, "score": 1.0}


CANDIDATES = {
    "hits": [hit(1, "Model Context Protocol for Agent Memory", "https://example.org/a"),
             hit(2, "Agent Memory Retrieval Survey", "https://example.org/b", "openalex")],
    "queries": ["MCP 协议与 Agent 记忆"],
    "diagnostics": [{"source": "arxiv", "label": "arXiv 预印本", "status": "ok",
                     "count": 5, "elapsed": 0.4, "error": ""}],
    "candidates_raw": 5, "after_gate": 4, "sources": external.SOURCES, "elapsed": 0.4,
}


class ExternalRules(unittest.TestCase):
    def test_phrase_and_word_terms(self):
        self.assertEqual(external._phrase_terms("碳中和技术路径 与 RAG"), ["碳中和"])
        self.assertIn("rag", external._word_terms("RAG retrieval MCP"))

    def test_relevant_hits_chinese_and_cross_language(self):
        hits = [hit(1, "碳中和技术路径研究", "https://e/1", snippet=""),
                hit(2, "Attention Is All You Need", "https://e/2", snippet="transformer"),
                hit(3, "小麦锈病防治", "https://e/3", snippet="农业")]
        kept = external.relevant_hits("碳中和", hits)
        urls = {h["url"] for h in kept}
        self.assertIn("https://e/1", urls)
        self.assertIn("https://e/2", urls)   # 跨语言放行
        self.assertNotIn("https://e/3", urls)

    def test_no_comparable_terms_keeps_all(self):
        hits = [hit(1, "C++", "https://e/1")]
        self.assertEqual(len(external.relevant_hits("C++", hits)), 1)

    def test_source_available_skips_chinese_github(self):
        self.assertFalse(external._source_available("github", "碳中和技术路径"))
        self.assertTrue(external._source_available("github", "model context protocol"))
        self.assertTrue(external._source_available("crossref", "碳中和技术路径"))

    def test_score_prefers_title(self):
        h1 = hit(1, "RAG 检索增强生成", "https://e/1", snippet="")
        h2 = hit(2, "无关标题", "https://e/2", snippet="正文提到 RAG 检索增强生成")
        self.assertGreater(external.score_hit(h1, "RAG 检索增强生成"),
                           external.score_hit(h2, "RAG 检索增强生成"))

    def test_dedup_url_and_similar_title(self):
        hs = [hit(1, "Agent Memory", "https://e/1/"),
              hit(2, "Agent Memory", "https://e/1"),
              hit(3, "Agent Memory", "https://e/3")]
        self.assertEqual(len(external._dedup(hs)), 1)

    def test_search_diagnostics_and_rank_without_network(self):
        fake = {
            "arxiv": lambda q, n, t: [hit(1, "MCP 协议研究", "https://e/a", "arxiv", "MCP 协议"),
                                     hit(2, "无关条目", "https://e/x", "arxiv", "音乐理论")],
            "openalex": lambda q, n, t: [hit(1, "MCP Survey", "https://e/b", "openalex", "protocol")],
            "crossref": lambda q, n, t: [],
            "github": lambda q, n, t: [],
            "stackexchange": lambda q, n, t: [],
        }
        with patch.object(external, "_FETCHERS", fake):
            r = external.search("MCP 协议", limit=3)
        self.assertEqual([h["rank"] for h in r["hits"]], list(range(1, len(r["hits"]) + 1)))
        self.assertEqual(len(r["diagnostics"]), 5)
        self.assertEqual(r["diagnostics"][0]["status"], "ok")
        self.assertTrue(all(h["url"].startswith("https://") for h in r["hits"]))


class LinkAttach(unittest.TestCase):
    def setUp(self):
        self.root = Node("root", "MCP 协议", 0)
        self.root.children = [Node("n1", "MCP 协议架构", 1), Node("n2", "记忆检索", 1)]

    def test_only_candidate_ranks_can_be_attached(self):
        cfg = type("C", (), {"configured": True, "model": "deepseek-chat",
                             "deep_model": ""})()
        with patch.object(links.llm, "resolve", return_value=cfg), \
             patch.object(links, "search_candidates", return_value=CANDIDATES), \
             patch.object(links.external, "search", return_value={
                 "query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
                 "after_gate": 0, "returned": 0, "sources": [], "limit": 3}), \
             patch.object(links.llm, "chat_json", return_value={"links": [
                 {"id": "n1", "rank": 1, "reason": "架构依据"},
                 {"id": "n1", "rank": 99, "reason": "越界编号"},
                 {"id": "ghost", "rank": 2, "reason": "未知节点"},
                 {"id": "n2", "rank": 2, "reason": "检索依据"},
                 {"id": "n2", "rank": 2, "reason": "重复"},
             ]}):
            r = links.attach(self.root, "MCP 协议")
        self.assertEqual(r["mode"], "ai_live")
        # 模型阶段只认本批候选编号：越界 99、未知节点 ghost、重复挂接全被剔除
        self.assertEqual(r["model_attached"], 2)
        all_refs = [x for n in (self.root, *self.root.children) for x in n.refs]
        # 覆盖兜底会复用这两条真实资料补足其余节点，但绝不引入候选之外的 URL
        self.assertEqual({x["url"] for x in all_refs},
                         {"https://example.org/a", "https://example.org/b"})
        self.assertEqual(r["covered_nodes"], 3)
        self.assertGreaterEqual(r["coverage"], 1.0)
        self.assertTrue(all(x["origin"] == "web_search" and x.get("channel") for x in all_refs))
        self.assertTrue(all(x["model"] == "deepseek-chat" and x["generated_at"] for x in all_refs))
        self.assertTrue(all(x["source_label"] and x["reason"] for x in all_refs))

    def test_offline_falls_back_without_network(self):
        cfg = type("C", (), {"configured": False, "model": "", "deep_model": ""})()
        with patch.object(links.llm, "resolve", return_value=cfg), \
             patch.object(links, "search_candidates", side_effect=AssertionError("不应联网")):
            r = links.attach(self.root, "MCP 协议")
        self.assertEqual(r["mode"], "unavailable")
        self.assertIn("未配置模型服务", r["reason"])

    def test_no_candidates_falls_back(self):
        cfg = type("C", (), {"configured": True, "model": "m", "deep_model": ""})()
        with patch.object(links.llm, "resolve", return_value=cfg), \
             patch.object(links, "search_candidates", return_value={**CANDIDATES, "hits": []}):
            r = links.attach(self.root, "MCP 协议")
        self.assertEqual(r["mode"], "unavailable")
        self.assertIn("没有可用命中", r["reason"])

    def test_collect_references_keeps_live_metadata(self):
        self.root.children[0].refs = [{
            "title": "MCP Survey", "url": "https://example.org/b", "type": "paper",
            "origin": "web_search", "channel": "academic_search", "source": "openalex", "source_label": "OpenAlex 学术库",
            "model": "deepseek-chat", "generated_at": "2026-12-22T09:00:00",
            "reason": "综述依据", "score": 1.5,
        }]
        refs = collect_references(self.root)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["origin"], "web_search")
        self.assertEqual(refs[0]["source_label"], "OpenAlex 学术库")
        self.assertEqual(refs[0]["nodes"], ["MCP 协议架构"])


if __name__ == "__main__":
    unittest.main()
