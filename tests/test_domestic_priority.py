"""V7：信源采用国内的优先（国内网页源、域名判定、排序/配额/挂接链路）。"""
from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from backend import api
from backend.mindweaver import external, links
from backend.mindweaver.models import Node

CFG = type("C", (), {"configured": True, "model": "deepseek-chat",
                     "deep_model": "", "api_key": "sk-test",
                     "base_url": "https://api.deepseek.com"})()
EMPTY_SEARCH = {"query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
                "after_gate": 0, "returned": 0, "sources": [], "limit": 3}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


SO360_HTML = """<html><ul>
<li class="res-list" data-result-pos="1"><h3 class="res-title">
<a href="https://www.so.com/link?m=encrypted" data-mdurl="https://blog.csdn.net/x/article/details/123"
   target="_blank">MCP 协议工具注册详解-CSDN博客</a></h3>
<p>MCP 协议规定了工具注册与资源接入方式。</p></li>
<li class="res-list"><h3 class="res-title"><a href="https://www.so.com/link?m=encrypted2"
   target="_blank">没有原始地址的跳转结果</a></h3></li>
</ul></html>"""

BING_HTML = """<html><ol id="b_results">
<li class="b_algo"><h2><a href="https://www.zhihu.com/question/591009674">MCP 协议是什么 - 知乎</a></h2>
<div class="b_caption"><p>MCP 协议规范工具注册与上下文接入。</p></div></li>
</ol></html>"""


def hit(url, title, source="so360", snippet="MCP 协议工具注册与上下文接入", domestic=True):
    return {"rank": 0, "title": title, "url": url, "snippet": snippet,
            "source": source, "source_label": external.SOURCE_LABELS[source],
            "type": external.SOURCE_TYPES[source], "kind": "web",
            "search_engine": external.SEARCH_ENGINES[source],
            "domestic": domestic, "region": "domestic" if domestic else "overseas",
            "score": 3.0, "branch": "", "query": "MCP 协议"}


def result(query, hits, sources=None):
    return {"query": query, "hits": hits, "diagnostics": [],
            "candidates_raw": len(hits), "after_gate": len(hits),
            "returned": len(hits), "sources": sources or [], "limit": 10}


class DomesticSources(unittest.TestCase):
    def test_domestic_sources_come_first_and_are_registered(self):
        self.assertEqual(external.DOMESTIC_SOURCES, ("so360", "cn_bing", "deepseek"))
        self.assertEqual(external.OVERSEAS_WEB_SOURCES, ("bing",))
        self.assertEqual(tuple(external.SOURCES[:3]), external.DOMESTIC_SOURCES)
        for s in external.DOMESTIC_SOURCES:
            self.assertIn(s, external._FETCHERS)
            self.assertEqual(external.SOURCE_TYPES[s], "web")
            self.assertIn(s, external.SEARCH_ENGINES)

    def test_is_domestic_by_site_domain(self):
        for u in ["https://blog.csdn.net/a/1", "https://www.zhihu.com/question/1",
                  "https://ai-bot.cn/", "https://developers.google.cn/ai/",
                  "https://cloud.tencent.com/developer/article/1",
                  "https://www.qianwen.com/", "https://mcpcn.com/guide"]:
            self.assertTrue(external.is_domestic(u), u)
        for u in ["https://docs.cloud.google.com/architecture", "https://learn.microsoft.com/zh-cn/",
                  "https://arxiv.org/abs/1", "https://github.com/a/b", "", "not-a-url"]:
            self.assertFalse(external.is_domestic(u), u)

    def test_so360_uses_original_mdurl_and_skips_redirect_only_results(self):
        with patch.object(external.urllib.request, "urlopen",
                          return_value=FakeResponse(SO360_HTML.encode())):
            hits = external._so360("MCP 协议", 8)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["url"], "https://blog.csdn.net/x/article/details/123")
        self.assertEqual(hits[0]["search_engine"], "360 搜索")
        self.assertTrue(hits[0]["domestic"])
        self.assertEqual(hits[0]["kind"], "web")

    def test_cn_bing_uses_domestic_host(self):
        seen = {}

        def fake_page(host, query, timeout):
            seen["host"] = host
            return BING_HTML

        with patch.object(external, "_bing_page", side_effect=fake_page):
            hits = external._cn_bing("MCP 协议", 8)
        self.assertEqual(seen["host"], "cn.bing.com")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["source"], "cn_bing")
        self.assertEqual(hits[0]["search_engine"], "必应中国（cn.bing.com）")
        self.assertTrue(hits[0]["domestic"])

    def test_focus_query_puts_chinese_core_term_first(self):
        self.assertEqual(external._focus_query("AI Agent 框架与 MCP 协议"), "协议 Agent MCP")
        self.assertEqual(external._focus_queries("AI Agent 框架与 MCP 协议"),
                         ["协议 Agent MCP", "MCP 协议"])
        self.assertEqual(external._focus_query("纯中文主题"), "")

    def test_cn_bing_falls_back_to_chinese_focused_lookup(self):
        calls = []

        def fake_page(host, query, timeout):
            calls.append(query)
            if query == "AI Agent 框架与 MCP 协议":
                return '<html><ol id="b_results"><li class="b_algo"><h2>' \
                       '<a href="https://www.ibm.com/think/ai">What is AI - IBM</a></h2>' \
                       '<p>Artificial intelligence overview.</p></li></ol></html>'
            return BING_HTML

        with patch.object(external, "_bing_page", side_effect=fake_page):
            hits = external._cn_bing("AI Agent 框架与 MCP 协议", 8)
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("协议 Agent MCP", calls)
        self.assertIn("MCP 协议", calls)
        self.assertTrue(any(h["url"].startswith("https://www.zhihu.com/") for h in hits))
        self.assertTrue(all(h["source"] == "cn_bing" for h in hits))

    def test_domestic_sources_fetch_double_candidates(self):
        caps = {}

        def fake_fetch(name):
            def fn(query, cap, timeout):
                caps[name] = cap
                return [external._hit("MCP 协议中文资料", "https://www.runoob.com/mcp",
                                      "MCP 协议", name)]
            return fn

        fetchers = {n: fake_fetch(n) for n in external._FETCHERS}
        with patch.object(external, "_FETCHERS", fetchers), \
             patch.object(external.llm, "resolve", return_value=CFG):
            r = external.search("MCP 协议", limit=8,
                                sources=["so360", "cn_bing", "bing"], per_source=5)
        self.assertEqual(caps["so360"], 10)
        self.assertEqual(caps["cn_bing"], 10)
        self.assertEqual(caps["bing"], 5)
        self.assertTrue(r["domestic_priority"])
        self.assertEqual(r["domestic_sources"], list(external.DOMESTIC_SOURCES))
        self.assertGreater(r["domestic_count"], 0)

    def test_search_ranks_domestic_sites_before_overseas(self):
        def domestic(query, cap, timeout):
            return [external._hit("MCP 协议中文详解", "https://juejin.cn/post/1",
                                 "MCP 协议工具注册", "so360")]

        def overseas(query, cap, timeout):
            return [external._hit("MCP 协议工具手册", "https://docs.example.org/mcp",
                                  "MCP 协议工具注册", "bing")]

        with patch.object(external, "_FETCHERS", {"so360": domestic, "bing": overseas}):
            r = external.search("MCP 协议", limit=8, sources=["so360", "bing"])
        self.assertEqual(len(r["hits"]), 2)
        self.assertEqual(r["hits"][0]["url"], "https://juejin.cn/post/1")
        self.assertEqual(r["hits"][0]["region"], "domestic")
        self.assertEqual(r["hits"][1]["region"], "overseas")
        self.assertEqual(r["domestic_count"], 1)
        self.assertEqual(r["domestic_ratio"], 0.5)
        # 加权只影响顺序，词面相关度分数本身不被污染
        self.assertEqual(r["hits"][0]["score"], r["hits"][1]["score"])

    def test_domestic_bonus_is_capped_by_own_relevance(self):
        strong = external._hit("MCP 协议工具注册与 Agent 框架实战",
                               "https://blog.csdn.net/x/1", "MCP 协议 Agent 框架", "so360")
        vague = external._hit("协议（共同协商制定的文件）_百度百科",
                              "https://baike.baidu.com/item/协议", "协议书模板", "cn_bing")
        so = external.domestic_bonus(strong, "MCP 协议 Agent 框架")
        bog = external.domestic_bonus(vague, "MCP 协议 Agent 框架")
        self.assertGreater(so, bog)
        self.assertLessEqual(so, external.DOMESTIC_BONUS)

        def fetchers():
            def a(q, cap, timeout):
                return [strong]
            def b(q, cap, timeout):
                return [dict(vague, kind="academic", domestic=False, region="overseas")]
            return {"so360": a, "cn_bing": b}

        with patch.object(external, "_FETCHERS", fetchers()):
            r = external.search("MCP 协议 Agent 框架", limit=8, sources=["so360", "cn_bing"])
        self.assertEqual(r["hits"][0]["url"], "https://blog.csdn.net/x/1")
        self.assertEqual(r["domestic_count"], 1)

    def test_live_scope_cn_uses_only_domestic_sources(self):
        captured = []

        def fake_search(query, limit=8, sources=None, **kw):
            captured.append(list(sources or []))
            return result(query, [], sources)

        with patch.object(api.external, "search", side_effect=fake_search):
            cn = api.live_references("MCP 协议", scope="cn")
            api.live_references("MCP 协议")
            api.live_references("MCP 协议", scope="all")
        self.assertEqual(cn["domestic_sources"], list(external.DOMESTIC_SOURCES))
        self.assertEqual(cn["scope"], "cn")
        self.assertEqual(captured, [list(external.DOMESTIC_SOURCES),
                                    list(external.WEB_SOURCES), list(external.SOURCES)])

    def test_candidate_quota_prefers_domestic_web_hits(self):
        domestic_hits = [hit("https://blog.csdn.net/a/1", "MCP 协议工具注册详解"),
                         hit("https://www.zhihu.com/question/1", "MCP 协议问答", "cn_bing")]
        overseas_hits = [hit("https://docs.example.org/1", "MCP 协议文档", "bing", domestic=False)
                         for _ in range(5)]
        seen_sources = []

        def fake(q, limit=8, sources=None, **kw):
            seen_sources.append(list(sources or []))
            return result(q, domestic_hits + overseas_hits, sources)

        with patch.object(links.external, "search", side_effect=fake):
            r = links.search_candidates("MCP 协议", ["工具注册"])
        self.assertTrue(r["domestic_priority"])
        self.assertEqual(r["domestic_quota"], links.DOMESTIC_QUOTA)
        self.assertEqual(r["domestic_hits"], 2)
        self.assertEqual(r["domestic_ratio"], round(2 / len(r["hits"]), 3))
        self.assertTrue(r["hits"][0]["domestic"])
        self.assertTrue(r["hits"][1]["domestic"])
        # 每个检索方向都发国内源，境外源才轮换
        self.assertTrue(all(set(external.DOMESTIC_SOURCES).issubset(set(s))
                            for s in seen_sources))

    def test_attach_marks_domestic_metadata_and_stats(self):
        root = Node("root", "MCP 协议", 0)
        root.children = [Node("n1", "MCP 协议架构", 1)]
        h = hit("https://www.runoob.com/mcp", "MCP 协议 | 菜鸟教程")
        h["rank"] = 1
        cand = {"hits": [h], "queries": ["MCP 协议"], "query_pairs": [], "diagnostics": [],
                "candidates_raw": 1, "after_gate": 1, "sources": external.WEB_SOURCES,
                "elapsed": 0.2}
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=cand), \
             patch.object(links.external, "search", return_value=EMPTY_SEARCH), \
             patch.object(links.llm, "chat_json", return_value={
                 "links": [{"id": "n1", "rank": 1, "reason": "标题命中 MCP 协议"}]}):
            r = links.attach(root, "MCP 协议", limit=10)
        refs = [x for n in links._iter(root) for x in n.refs]
        self.assertTrue(refs)
        self.assertTrue(all(x["origin"] == "web_search" and x["domestic"] is True
                            and x["region"] == "domestic" for x in refs))
        self.assertTrue(r["domestic_priority"])
        self.assertEqual(r["domestic_attached"], r["attached"])
        self.assertEqual(r["domestic_ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
