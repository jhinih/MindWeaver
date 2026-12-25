"""V3：收到的实时链接全部挂到节点、生成对话可回放、检索资料选择性收藏成知识库。"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import api
from backend.mindweaver import external, generator, links, llm
from backend.mindweaver.chat import ChatStore
from backend.mindweaver.knowledge import KB, KnowledgeBase
from backend.mindweaver.models import LayoutResult, Node
from backend.mindweaver.store import TaskStore


def hit(rank, title, url, snippet="", source="arxiv", score=1.0):
    return {"rank": rank, "title": title, "url": url,
            "source": source, "source_label": external.SOURCE_LABELS[source],
            "type": external.SOURCE_TYPES[source], "snippet": snippet, "score": score}


def candidates(hits):
    return {"hits": hits, "queries": ["主题"], "diagnostics": [],
            "candidates_raw": len(hits), "after_gate": len(hits),
            "sources": external.SOURCES, "elapsed": 0.4}


CFG = type("C", (), {"configured": True, "model": "deepseek-chat",
                     "deep_model": "deepseek-reasoner"})()
EMPTY_SEARCH = {"query": "", "hits": [], "diagnostics": [], "candidates_raw": 0,
                "after_gate": 0, "returned": 0, "sources": [], "limit": 3}


class AllLinksAttached(unittest.TestCase):
    def setUp(self):
        self.root = Node("root", "MCP 协议", 0)
        self.root.children = [Node("n1", "MCP 协议架构", 1), Node("n2", "记忆检索", 1)]

    def test_every_received_link_is_attached_even_if_model_is_silent(self):
        hs = [hit(1, "MCP 协议架构综述", "https://e/1", "MCP 协议架构"),
              hit(2, "记忆检索方法", "https://e/2", "记忆检索"),
              hit(3, "MCP 协议总览", "https://e/3", "MCP 协议")]
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=candidates(hs)), \
             patch.object(links.external, "search", return_value=EMPTY_SEARCH), \
             patch.object(links.llm, "chat_json", return_value={"links": []}):
            r = links.attach(self.root, "MCP 协议")
        urls = {x["url"] for n in (self.root, *self.root.children) for x in n.refs}
        self.assertEqual(urls, {h["url"] for h in hs})   # 收到的链接一条不落
        self.assertEqual(r["mode"], "ai_live")
        self.assertEqual(r["auto_attached"], 3)
        self.assertEqual(r["returned"], 3)
        self.assertTrue(all(x["origin"] == "web_search" and x.get("channel") and x["reason"]
                            for n in (self.root, *self.root.children) for x in n.refs))

    def test_root_can_receive_overview_link(self):
        h = hit(1, "MCP 协议总览", "https://e/1", "MCP 协议")
        with patch.object(links.llm, "resolve", return_value=CFG), \
             patch.object(links, "search_candidates", return_value=candidates([h])), \
             patch.object(links.external, "search", return_value=EMPTY_SEARCH), \
             patch.object(links.llm, "chat_json", return_value={
                 "links": [{"id": "root", "rank": 1, "reason": "总览资料"}]}):
            r = links.attach(self.root, "MCP 协议")
        self.assertEqual(r["model_attached"], 1)   # 模型只挂了总览那一条
        self.assertEqual(self.root.refs[0]["url"], "https://e/1")
        # V5 相关性护栏：与「记忆检索」无关的总览资料不再为凑覆盖率硬挂上去
        self.assertEqual(len(self.root.children[1].refs), 0)
        self.assertEqual(r["covered_nodes"], 2)
        self.assertLess(r["coverage"], 1.0)
        self.assertIn("root", links._node_payload(self.root)[0]["id"])


class CollectIntoKnowledgeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name) / "ai_knowledge.json"
        shutil.copyfile(KB.path, p)
        self.kb = KnowledgeBase(p)
        self.h = hit(1, "MCP 工具发现运行时", "https://e/collect", "动态 MCP 工具发现", "openalex", 3.0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_creates_editable_item_with_source_meta(self):
        r = self.kb.collect_hit(self.h, direction="agent", name="MCP 工具发现")
        self.assertEqual(r["mode"], "new")
        item = self.kb.by_id[r["knowledge"]["id"]]
        self.assertEqual(item["origin"], "collected")
        ref = item["references"][0]
        self.assertEqual(ref["origin"], "collected")
        self.assertEqual(ref["source_label"], "OpenAlex 学术库")
        self.assertTrue(ref["collected_at"] and ref["snippet"] == "动态 MCP 工具发现")
        self.assertIn(ref["url"], {x["url"] for x in self.kb.references()["links"]})
        # 收藏进来的知识点走既有 CRUD 通道：可删链接、可删条目、统计复原
        self.kb.delete_reference(item["id"], ref["url"])
        self.kb.delete_item(item["id"])
        self.assertEqual(len(self.kb.items), KB.stats()["knowledge_count"])
        self.assertEqual(self.kb.stats()["reference_link_count"],
                         KB.stats()["reference_link_count"])

    def test_collect_into_existing_item(self):
        r = self.kb.collect_hit(self.h, knowledge_id="K12")
        self.assertEqual(r["mode"], "existing")
        self.assertTrue(any(x["url"] == self.h["url"] and x["origin"] == "collected"
                            for x in self.kb.by_id["K12"]["references"]))
        with self.assertRaises(ValueError):
            self.kb.collect_hit(self.h, knowledge_id="K12")

    def test_fake_url_rejected(self):
        with self.assertRaises(ValueError):
            self.kb.collect_hit({"title": "编的", "url": "not-a-url"})


def configured():
    return llm.ModelConfig(mode="model", base_url="http://mock/v1",
                           api_key="sk-test", model="chat-x", source="settings")


PLAN = {"branches": ["需求获取", "需求建模"]}
STRUCT = {"children": [{"label": "需求获取", "children": [{"label": "访谈"}]},
                       {"label": "需求建模", "children": [{"label": "用例图"}]}]}
NOTES = {"notes": []}
ATTACH_V3 = {"mode": "ai_live", "attached": 2, "model_attached": 2, "auto_attached": 0,
             "returned": 2, "queries": ["需求工程"], "diagnostics": [],
             "candidates_raw": 5, "after_gate": 4, "reason": "", "model": "chat-x",
             "generated_at": "2026-12-22T09:00:00", "sources": [], "elapsed": 0.4,
             "hits": [hit(1, "需求工程综述", "https://e/1"), hit(2, "用例建模", "https://e/2")]}


class GenerationDialogue(unittest.TestCase):
    def _run(self):
        def fake_chat(system, user, **kw):
            if "结构规划师" in system:
                return json.dumps(PLAN, ensure_ascii=False)
            if "结构撰写师" in system:
                return json.dumps(STRUCT, ensure_ascii=False)
            return json.dumps(NOTES, ensure_ascii=False)

        with patch.object(llm, "resolve", return_value=configured()), \
             patch.object(llm, "chat", side_effect=fake_chat), \
             patch.object(generator.links, "attach", return_value=ATTACH_V3):
            return generator.generate_tree("软件需求工程")

    def test_conversation_replays_prompt_stages_and_received_links(self):
        g = self._run()["generation"]
        conv = g["conversation"]
        self.assertEqual(conv[0]["role"], "user")
        self.assertIn("软件需求工程", conv[0]["content"])
        self.assertTrue(any(t["stage"] == "① 骨架" for t in conv[1:]))
        self.assertTrue(any(t["stage"] == "④ 参考链接" and "https://e/1" in t["content"]
                            for t in conv))
        self.assertEqual(len(g["external"]["hits"]), 2)   # 收到的链接随生成结果回给界面
        self.assertEqual(g["external"]["model_attached"], 2)


class ApiGenerationSession(unittest.TestCase):
    """生成接口把首轮对话落进 chat 会话，并持久化 generation 供回放。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = TaskStore(str(Path(self.tmp.name) / "tasks.db"))
        self.chats = ChatStore(Path(self.tmp.name) / "chat.db")

    def tearDown(self):
        self.chats.close()
        self.store.close()
        self.tmp.cleanup()

    def test_generation_creates_session_and_persists_dialogue(self):
        root = Node("root", "软件需求工程", 0)
        res = {"root": root, "layout": LayoutResult([], [], {"node_count": 1}),
               "params": {"shape": "mindmap"}, "merge_log": [], "references": [],
               "knowledge_hits": [], "meta": {"source": "用户提示词"},
               "generation": {"mode": "model", "topic": "软件需求工程", "shape": "mindmap",
                              "deep": False, "elapsed": 0.3, "model": "chat-x",
                              "full_text": False, "material_chars": 0, "threshold": 50000,
                              "quoted_nodes": 0, "node_count": 1, "quote_coverage": 0,
                              "config": {}, "reference_mode": "ai_live",
                              "external": ATTACH_V3,
                              "stages": [{"stage": "① 骨架", "detail": "已定 2 条一级分支",
                                          "elapsed": 0.1}],
                              "conversation": [
                                  {"role": "user", "stage": "用户提示词",
                                   "content": "请围绕「软件需求工程」生成一张思维导图", "elapsed": 0},
                                  {"role": "assistant", "stage": "① 骨架",
                                   "content": "已定 2 条一级分支", "elapsed": 0.1}]}}
        with patch.object(api, "store", self.store), \
             patch.object(api, "chat_store", self.chats), \
             patch.object(api, "generate_tree", return_value=res):
            out = api._ai_generate(api.AIGenerateRequest(prompt="软件需求工程"))
            conv = api.task_conversation(out["id"])
        sid = out["chat_session_id"]
        self.assertTrue(sid)
        s = self.chats.get(sid)
        self.assertEqual([m["role"] for m in s["messages"]], ["user", "assistant"])
        self.assertIn("https://e/1", s["messages"][1]["content"])
        stored = self.store.get(out["id"])
        self.assertEqual(len(stored["generation"]["conversation"]), 2)
        self.assertEqual(conv["chat_session_id"], sid)
        self.assertEqual(conv["topic"], "软件需求工程")


if __name__ == "__main__":
    unittest.main()
