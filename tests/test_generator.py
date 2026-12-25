"""四段式 AI 生成：骨架/结构/说明调用链、实时链接阶段、引用逐字核验、图型与全塞阈值。"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from backend.mindweaver import generator, llm
from backend.mindweaver.generator import (FULL_TEXT_MATERIAL_CHARS, _demo_tree,
                                         _find_quote, _to_nodes, blocks_to_materials,
                                         generate_tree)
from backend.mindweaver.models import Block, Node

PLAN = {"branches": ["需求获取", "需求建模"], "outline": "两个阶段", "problem": "为什么需求会变"}
STRUCT = {"children": [
    {"label": "需求获取", "quote": "需求获取", "children": [{"label": "访谈与问卷"}]},
    {"label": "需求建模", "quote": "需求建模", "children": [{"label": "用例图"}]},
]}
NOTES = {"notes": [{"id": "n_ai_1", "note": "从干系人处收集诉求"}]}
MATERIAL = "第一章 需求获取\n需求获取是软件工程的第一个阶段。\n第二章 需求建模\n需求建模用用例图表达。"
# 第 ④ 阶段在本文件里固定为「已实时挂接」的诊断，联网与编号护栏另由 test_external_links.py 覆盖
ATTACH = {"mode": "ai_live", "attached": 2, "queries": ["软件需求工程"],
          "diagnostics": [], "candidates_raw": 5, "after_gate": 4, "reason": "",
          "model": "chat-x", "generated_at": "2026-12-22T09:00:00",
          "sources": [], "elapsed": 0.4}


def configured():
    return llm.ModelConfig(mode="model", base_url="http://mock/v1",
                           api_key="sk-test", model="chat-x", source="settings")


class QuoteTest(unittest.TestCase):
    def test_exact_quote(self):
        self.assertEqual(_find_quote(MATERIAL, "需求获取"), (4, 8))

    def test_no_fabrication(self):
        self.assertIsNone(_find_quote(MATERIAL, "模型凭空编造的一句话"))
        self.assertIsNone(_find_quote(MATERIAL, ""))
        self.assertIsNone(_find_quote("", "需求获取"))

    def test_partial_salvage(self):
        pos = _find_quote(MATERIAL, "《需求获取》。")
        self.assertIsNotNone(pos)
        self.assertEqual(MATERIAL[pos[0]:pos[1]], "需求获取")


class NodeNormalizeTest(unittest.TestCase):
    def test_source_refs(self):
        nodes = _to_nodes(STRUCT["children"], MATERIAL, "样例.md")
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0].source_ref["snippet"], "需求获取")
        self.assertEqual(nodes[0].source_ref["position"], 4)
        self.assertEqual(nodes[0].children[0].label, "访谈与问卷")
        self.assertTrue(nodes[0].children[0].id.startswith("n_ai_"))

    def test_depth_and_node_cap(self):
        deep = {"label": "L1", "children": [{"label": "L2", "children": [
            {"label": "L3", "children": [{"label": "L4", "children": [{"label": "L5"}]}]}]}]}
        nodes = _to_nodes([deep] * 30, MATERIAL, "x")
        self.assertLessEqual(len(nodes), 30)
        self.assertLessEqual(_depth(nodes), generator.MAX_DEPTH)
        self.assertLessEqual(_count(nodes), generator.MAX_NODES)

    def test_string_items(self):
        nodes = _to_nodes(["分支一", {"label": "分支二"}], MATERIAL, "x")
        self.assertEqual([n.label for n in nodes], ["分支一", "分支二"])


def _depth(nodes: list[Node]) -> int:
    return max((1 + _depth(n.children) for n in nodes), default=0)


def _count(nodes: list[Node]) -> int:
    return sum(1 + _count(n.children) for n in nodes)


class PromptHelpersTest(unittest.TestCase):
    def test_inventory_and_outline(self):
        m = [{"name": "a.md", "text": "# 需求获取\n## 访谈\n正文"}]
        self.assertIn("共 1 份", generator._inventory(m))
        self.assertIn("材料自带目录", generator._outline(m[0]["text"]))
        self.assertIn("主题：", generator._plan_user("需求工程", m, "mindmap"))
        self.assertIn("执行先后", generator._plan_user("需求工程", m, "flowchart"))
        self.assertIn("成因面", generator._plan_user("需求工程", m, "fishbone"))

    def test_full_text_gate(self):
        small = [{"name": "a", "text": "短材料"}]
        self.assertIn("材料原文", generator._material_block(small, ["需求获取"], True))
        big = [{"name": "a", "text": "需求获取相关段落\n" * 3000}]
        block = generator._material_block(big, ["需求获取"], False)
        self.assertIn("按支检索", block)
        self.assertLess(len(block), len("需求获取相关段落\n" * 3000))
        self.assertEqual(FULL_TEXT_MATERIAL_CHARS, 50_000)

    def test_blocks_to_materials(self):
        blocks = [Block("标题", "heading", 1, 0), Block("正文内容", "paragraph", 0, 1)]
        m = blocks_to_materials(blocks, "样例.md")
        self.assertEqual(m[0]["name"], "样例.md")
        self.assertIn("正文内容", m[0]["text"])


class DemoTest(unittest.TestCase):
    def test_demo_tree(self):
        root = _demo_tree("软件工程", [{"name": "a.md", "text": "# 需求分析\n## 用例建模\n用例图描述交互"}],
                          "mindmap")
        self.assertEqual(root.label, "软件工程")
        self.assertTrue(root.children)
        for n in root.children:
            self.assertTrue(n.children)

    def test_demo_shapes(self):
        self.assertEqual([c.label for c in _demo_tree("X", [], "fishbone").children],
                         ["人", "机", "料", "法", "环", "测"])
        self.assertEqual(len(_demo_tree("X", [], "flowchart").children), 5)


class ThreeStageTest(unittest.TestCase):
    def _run(self, **kwargs):
        calls = []

        def fake_chat(system, user, **kw):
            calls.append((system, user, kw))
            if "结构规划师" in system:
                return json.dumps(PLAN, ensure_ascii=False)
            if "结构撰写师" in system:
                return json.dumps(STRUCT, ensure_ascii=False)
            return json.dumps(NOTES, ensure_ascii=False)

        with patch.object(llm, "resolve", return_value=configured()), \
             patch.object(llm, "chat", side_effect=fake_chat), \
             patch.object(generator.links, "attach", return_value=ATTACH):
            res = generate_tree("软件需求工程", **kwargs)
        return res, calls

    def test_model_chain(self):
        stages = []
        res, calls = self._run(materials=[{"name": "需求.md", "text": MATERIAL}],
                               on_stage=lambda n, d: stages.append(n))
        self.assertEqual(len(calls), 3)                 # 骨架 / 结构 / 说明 三次模型调用
        self.assertEqual(res["generation"]["mode"], "model")
        self.assertEqual(res["generation"]["reference_mode"], "ai_live")
        self.assertEqual(res["generation"]["external"]["attached"], 2)
        self.assertEqual(res["generation"]["model"], "chat-x")
        self.assertEqual(res["generation"]["node_count"], 5)
        self.assertEqual(res["generation"]["quoted_nodes"], 2)
        self.assertEqual(res["generation"]["quote_coverage"], 0.5)
        self.assertTrue(res["generation"]["full_text"])
        self.assertIn("① 骨架", stages)
        self.assertIn("② 结构", stages)
        self.assertIn("③ 说明", stages)
        self.assertGreaterEqual(len(res["generation"]["stages"]), 6)
        # 说明写进节点 note，且引用逐字等于原文
        first = res["root"].children[0]
        self.assertEqual(first.note, "从干系人处收集诉求")
        self.assertEqual(MATERIAL[first.source_ref["position"]:first.source_ref["end"]], "需求获取")
        self.assertEqual(res["layout"].metrics["node_count"], 5)
        self.assertEqual(res["layout"].metrics["overlap_pairs"], 0)

    def test_pure_prompt_no_fabricated_quote(self):
        res, calls = self._run(materials=[])
        self.assertEqual(len(calls), 3)                 # 仍是完整的骨架/结构/说明链
        self.assertEqual(res["generation"]["mode"], "model")
        self.assertEqual(res["generation"]["material_chars"], 0)
        self.assertEqual(res["generation"]["quoted_nodes"], 0)
        self.assertFalse(res["generation"]["full_text"])
        self.assertIn("都不要写 quote", calls[1][1])    # 结构轮明确禁止编造引文

    def test_quote_rule_next_to_output(self):
        _, calls = self._run(materials=[{"name": "需求.md", "text": MATERIAL}])
        user = calls[1][1]
        self.assertIn("引用规则", user)
        self.assertLess(user.find("引用规则"), user.find("输出形如"))
        self.assertLess(user.find("输出形如") - user.find("引用规则"), 400)

    def test_detail_failure_keeps_structure(self):
        calls = []

        def fake_chat(system, user, **kw):
            calls.append(system)
            if "结构规划师" in system:
                return json.dumps(PLAN, ensure_ascii=False)
            if "结构撰写师" in system:
                return json.dumps(STRUCT, ensure_ascii=False)
            raise llm.ModelCallError("说明服务挂了")

        with patch.object(llm, "resolve", return_value=configured()), \
             patch.object(llm, "chat", side_effect=fake_chat), \
             patch.object(generator.links, "attach", return_value=ATTACH):
            res = generate_tree("软件需求工程", [{"name": "需求.md", "text": MATERIAL}])
        self.assertEqual(res["generation"]["mode"], "model")
        self.assertEqual(res["generation"]["node_count"], 5)
        self.assertIn("说明补写未成功", " ".join(s["detail"] for s in res["generation"]["stages"]))

    def test_bad_plan_raises(self):
        with patch.object(llm, "resolve", return_value=configured()), \
             patch.object(llm, "chat", return_value='{"branches": []}'):
            with self.assertRaises(generator.GenerationFailure):
                generate_tree("空主题")

    def test_offline_demo_mode(self):
        with patch.object(llm, "resolve",
                          return_value=llm.ModelConfig(mode="demo", source="env")), \
             patch.object(generator.links, "attach",
                          return_value={**ATTACH, "mode": "unavailable", "attached": 0,
                                        "reason": "未配置模型服务，参考链接回落内置知识点库"}):
            res = generate_tree("软件工程", [{"name": "a", "text": "# 需求分析"}])
        self.assertEqual(res["generation"]["mode"], "demo")
        self.assertEqual(res["params"]["strategy"], "demo")
        self.assertEqual(res["generation"]["stages"][0]["stage"], "本地规则")
        self.assertIn("不冒充", res["generation"]["stages"][0]["detail"])

    def test_config_never_leaks_key(self):
        res, _ = self._run(materials=[])
        self.assertNotIn("sk-test", json.dumps(res["generation"], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
