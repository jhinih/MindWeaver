"""V6：参考资料来自网页搜索；本地知识库是另一套可「转化收藏」的独立逻辑。"""
from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from backend import api
from backend.mindweaver import external, links, llm, pipeline
from backend.mindweaver.models import Node

CFG = type("C", (), {"configured": True, "model": "deepseek-chat",
                     "deep_model": "", "api_key": "sk-test",
                     "base_url": "https://api.deepseek.com"})()

DEEPSEEK_PAYLOAD = {
    "results": [
        {"title": "MCP 协议中文文档与开发指南",
         "url": "https://mcpcn.com/guide", "summary": "模型上下文协议的工具注册、资源与提示词规范",
         "site_name": "mcpcn.com", "authority": 4, "rerank_score": 2.4},
        {"title": "Use Agent Memory with an MCP Server",
         "url": "https://docs.oracle.com/en/agent-memory/", "summary": "Agent memory and MCP",
         "site_name": "docs.oracle.com", "authority": 5, "rerank_score": 2.1},
    ]
}

BING_HTML = """<html><ol id="b_results">
<li class="b_algo"><h2><a href="https://www.runoob.com/np/mcp-protocol.html">MCP 协议 | 菜鸟教程</a></h2>
<div class="b_caption"><p>MCP 即模型上下文协议，规范了工具调用与上下文接入。</p></div></li>
<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=redirect">应跳过的重定向</a></h2>
<div class="b_caption"><p>这不是外部网页。</p></div></li>
</ol></html>"""


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class WebSearchSources(unittest.TestCase):
    def test_web_sources_are_registered_and_labeled(self):
        self.assertEqual(external.WEB_SOURCES,
                         ("so360", "cn_bing", "deepseek", "bing"))
        self.assertEqual(external.DOMESTIC_SOURCES, ("so360", "cn_bing", "deepseek"))
        self.assertEqual(list(external.SOURCES)[:3], list(external.DOMESTIC_SOURCES))
        self.assertTrue(set(external.WEB_SOURCES).issubset(set(external.SOURCES)))
        self.assertEqual(external.SOURCE_TYPES["deepseek"], "web")
        self.assertEqual(external.SOURCE_TYPES["bing"], "web")
        for s in external.WEB_SOURCES:
            self.assertIn(s, external._FETCHERS)

    def test_deepseek_search_parses_real_web_results(self):
        with patch.object(external.llm, "resolve", return_value=CFG), \
             patch.object(external.urllib.request, "urlopen",
                          return_value=FakeResponse(json.dumps(DEEPSEEK_PAYLOAD).encode())):
            hits = external._deepseek("MCP 协议 工具注册", 5)
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(h["kind"] == "web" and h["search_engine"] == "DeepSeek Web Search"
                            and h["type"] == "web" for h in hits))
        self.assertEqual(hits[0]["site_name"], "mcpcn.com")
        self.assertIn("模型上下文协议", hits[0]["snippet"])

    def test_bing_search_parses_web_results_and_skips_redirects(self):
        with patch.object(external.urllib.request, "urlopen",
                          return_value=FakeResponse(BING_HTML.encode())):
            hits = external._bing("MCP 协议", 5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["url"], "https://www.runoob.com/np/mcp-protocol.html")
        self.assertEqual(hits[0]["kind"], "web")
        self.assertEqual(hits[0]["search_engine"], "Bing")

    def test_live_endpoint_defaults_to_web_search_only(self):
        captured = {}

        def fake_search(query, limit=8, sources=None, **kw):
            captured["sources"] = sources
            return {"query": query, "hits": [], "diagnostics": [],
                    "candidates_raw": 0, "after_gate": 0, "returned": 0,
                    "sources": sources or [], "limit": limit}

        with patch.object(api.external, "search", side_effect=fake_search):
            r = api.live_references("MCP 协议")
        self.assertEqual(captured["sources"], list(external.WEB_SOURCES))
        self.assertEqual(r["channel"], "web_search")
        self.assertTrue(r["knowledge_base_separate"])
        with patch.object(api.external, "search", side_effect=fake_search):
            api.live_references("MCP 协议", scope="all")
        self.assertEqual(captured["sources"], list(external.SOURCES))


class SeparateKnowledgeBase(unittest.TestCase):
    def test_annotate_knowledge_only_links_knowledge(self):
        root = Node("root", "MCP 协议", 0)
        n = Node("n1", "工具注册与发现", 1)
        root.children = [n]
        k = {"id": "K01", "name": "MCP 协议", "score": 0.93,
             "summary": "工具接入规范", "key_tech": ["MCP"],
             "references": [{"title": "课程方向静态文献", "url": "https://e/static", "type": "doc"}]}
        with patch.object(pipeline.KB, "search", return_value=[k]):
            hits = pipeline.annotate_knowledge(root, 0.5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(n.knowledge, ["K01"])
        self.assertEqual(n.refs, [])

    def test_link_endpoint_does_not_pull_kb_references(self):
        root = Node("root", "MCP 协议", 0)
        root.children = [Node("n1", "工具注册", 1)]
        task = {"structure": root.to_dict(), "params": {}, "knowledge_hits": [],
                "references": [], "layout": {"nodes": [], "edges": [], "metrics": {}},
                "metrics": {}, "merge_log": []}
        k = {"id": "K01", "name": "MCP 协议", "summary": "工具接入规范",
             "references": [{"title": "静态文献", "url": "https://e/static", "type": "doc"}]}
        req = api.LinkRequest(node_id="n1", knowledge_id="K01")
        with patch.object(api.store, "get", return_value=task), \
             patch.object(api.KB, "get", return_value=k), \
             patch.object(api, "relayout", return_value=type("L", (), {
                 "to_dict": lambda self: {"nodes": [], "edges": [], "metrics": {}},
                 "metrics": {}})()), \
             patch.object(api.store, "update_structure"), \
             patch.object(api.store, "update_extras") as extras:
            r = api.link_knowledge("T1", req)
        self.assertEqual(r["references"], [])
        self.assertEqual(extras.call_args[0][1], [])
        node = r["structure"]["children"][0]
        self.assertEqual(node["knowledge"], ["K01"])
        self.assertEqual(node["refs"], [])

    def test_web_hit_attached_as_web_search_reference(self):
        root = Node("root", "MCP 协议", 0)
        root.children = [Node("n1", "MCP 协议架构", 1)]
        h = {"rank": 1, "title": "MCP 协议 | 菜鸟教程", "url": "https://www.runoob.com/np/mcp-protocol.html",
             "source": "bing", "source_label": "Bing 网页搜索", "type": "web",
             "kind": "web", "search_engine": "Bing", "site_name": "www.runoob.com",
             "snippet": "MCP 即模型上下文协议，规范了工具调用与上下文接入", "score": 3.0,
             "branch": "", "query": "MCP 协议"}
        cand = {"hits": [h], "queries": ["MCP 协议"], "query_pairs": [], "diagnostics": [],
                "candidates_raw": 1, "after_gate": 1, "sources": external.WEB_SOURCES,
                "elapsed": 0.2}
        empty = {"query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
                 "after_gate": 0, "returned": 0, "sources": [], "limit": 4}
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=cand), \
             patch.object(links.external, "search", return_value=empty), \
             patch.object(links.llm, "chat_json", return_value={
                 "links": [{"id": "n1", "rank": 1, "reason": "标题命中 MCP 协议"}]}):
            r = links.attach(root, "MCP 协议", limit=10)
        self.assertEqual(r["mode"], "ai_live")
        refs = [x for n in links._iter(root) for x in n.refs]
        self.assertTrue(refs)
        self.assertTrue(all(x["origin"] == "web_search" and x["channel"] == "web_search"
                            and x["search_engine"] == "Bing" for x in refs))
        self.assertNotIn("knowledge_base", [x["origin"] for x in refs])


if __name__ == "__main__":
    unittest.main()
