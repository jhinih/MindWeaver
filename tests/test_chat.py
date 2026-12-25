"""AI 多轮对话：会话历史、选区/大纲上下文、导图补丁与持久化。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.mindweaver import chat as ce
from backend.mindweaver.models import Node
from backend.mindweaver.pipeline import relayout
from backend.mindweaver.store import TaskStore


def tree() -> Node:
    return Node("root", "中心主题", 0, [
        Node("n1", "分支一", 1, source_ref={"file": "a.md", "position": 3,
                                            "snippet": "原文片段"},
             refs=[{"title": "链接", "url": "https://x.example", "type": "doc"}],
             knowledge=["K12"], note="节点说明"),
    ])


class TestChatStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cs = ce.ChatStore(str(Path(self.tmp) / "chat.db"))

    def tearDown(self):
        self.cs.close()

    def test_session_and_history(self):
        s = self.cs.create("task1", "")
        self.assertEqual(s["task_id"], "task1")
        self.cs.add_message(s["id"], "user", "第一问", "n1")
        self.cs.add_message(s["id"], "assistant", "第一答", "n1")
        self.cs.add_message(s["id"], "user", "第二问", "")
        h = self.cs.history(s["id"])
        self.assertEqual([x["role"] for x in h],
                         ["user", "assistant", "user"])
        self.assertEqual(self.cs.get(s["id"])["title"], "第一问")
        self.assertEqual(len(self.cs.list()), 1)
        self.assertTrue(self.cs.delete(s["id"]))
        self.assertIsNone(self.cs.get(s["id"]))


class TestContext(unittest.TestCase):
    def test_outline_with_ids(self):
        text = ce.outline_text(tree())
        self.assertIn("[root] 中心主题", text)
        self.assertIn("  [n1] 分支一", text)

    def test_selection_carries_node_material(self):
        text = ce.selection_text(tree(), "n1")
        self.assertIn("选中节点", text)
        self.assertIn("路径：中心主题 / 分支一", text)
        self.assertIn("原文片段", text)
        self.assertIn("https://x.example", text)
        self.assertIn("K12", text)
        self.assertEqual(ce.selection_text(tree(), ""), "")
        self.assertEqual(ce.selection_text(tree(), "missing"), "")

    def test_build_messages_refreshes_system(self):
        hist = [{"role": "user", "content": "上一问"},
                {"role": "assistant", "content": "上一答"}]
        msgs = ce.build_messages(tree(), "n1", hist, "这一问")
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("[n1] 分支一", msgs[0]["content"])
        self.assertIn("原文片段", msgs[0]["content"])
        self.assertEqual([m["content"] for m in msgs[1:]],
                         ["上一问", "上一答", "这一问"])


class TestPatch(unittest.TestCase):
    def test_extract_patch(self):
        text = "回答正文\n```mindmap-patch\n" + \
               '{"operations":[{"op":"add","parent":"n1","label":"新分支"}]}\n```'
        p, clean = ce.extract_patch(text)
        self.assertEqual(clean, "回答正文")
        self.assertEqual(p["operations"][0]["label"], "新分支")
        self.assertIsNone(ce.extract_patch("纯文本回答")[0])
        self.assertEqual(ce.extract_patch("正文 ```mindmap-patch\n坏JSON\n```")[0], None)

    def test_apply_patch(self):
        root = tree()
        patch = {"operations": [
            {"op": "add", "parent": "n1", "label": "子分支", "note": "补的说明"},
            {"op": "update", "id": "n1", "label": "分支一（改）"},
            {"op": "delete", "id": "root"},
            {"op": "delete", "id": "nope"},
            {"op": "unknown"},
        ]}
        root, n, skipped = ce.apply_patch(root, patch)
        self.assertEqual(n, 2)
        self.assertEqual(len(skipped), 3)
        self.assertEqual(root.children[0].label, "分支一（改）")
        self.assertEqual(root.children[0].children[0].label, "子分支")
        # 原有资料不丢
        self.assertEqual(root.children[0].source_ref["snippet"], "原文片段")
        self.assertEqual(len(root.children[0].refs), 1)

    def test_patch_to_task_persists(self):
        tmp = tempfile.mkdtemp()
        store = TaskStore(str(Path(tmp) / "tasks.db"))
        root = tree()
        layout = relayout(root, {"shape": "mindmap"})
        store.save("t1", "测试", {"shape": "mindmap"}, root.to_dict(),
                   layout.to_dict(), layout.metrics, [])
        r = ce.patch_to_task(store, "t1", {"operations": [
            {"op": "add", "parent": "n1", "label": "对话新增"}]})
        self.assertEqual(r["applied"], 1)
        self.assertEqual(r["metrics"]["node_count"], 3)
        self.assertEqual(store.get("t1")["structure"]["children"][0]
                         ["source_ref"]["snippet"], "原文片段")
        store.close()


class TestSend(unittest.TestCase):
    def test_multi_turn_context_and_patch(self):
        tmp = tempfile.mkdtemp()
        cs = ce.ChatStore(str(Path(tmp) / "chat.db"))
        store = TaskStore(str(Path(tmp) / "tasks.db"))
        root = tree()
        layout = relayout(root, {"shape": "mindmap"})
        store.save("t1", "测试", {"shape": "mindmap"}, root.to_dict(),
                   layout.to_dict(), layout.metrics, [])
        s = cs.create("t1")
        calls = []

        def fake_chat(system, user, **kw):
            calls.append(kw.get("messages"))
            return "第一轮回答\n```mindmap-patch\n" + \
                   '{"operations":[{"op":"add","parent":"n1","label":"新支"}]}\n```'

        live = {"hits": [{"rank": 1, "title": "分支一最新资料",
                          "url": "https://news.example/a", "snippet": "分支一相关",
                          "domestic": True, "source_label": "360搜索",
                          "search_engine": "360搜索", "score": 2.0}],
                "queries": ["分支一"], "domestic": 1,
                "channel": "web_search", "domestic_priority": True}
        with patch.object(ce, "fetch_live_material", return_value=live), \
             patch.object(ce.llm, "chat", side_effect=fake_chat):
            r1 = ce.send(cs, store, s["id"], "解释这个节点", "n1")
            r2 = ce.send(cs, store, s["id"], "上一轮我问了什么")
        self.assertIn("[n1] 分支一", calls[0][0]["content"])
        self.assertIn("原文片段", calls[0][0]["content"])
        self.assertIn("本轮网页实时资料", calls[0][0]["content"])
        self.assertIn("https://news.example/a", r1["reply"])
        self.assertEqual(r1["context"]["live_hits"], 1)
        self.assertIn("解释这个节点", [m["content"] for m in calls[0]])
        # 第二轮 system 仍是最新树，且历史累积（答复里带本轮网页资料清单）
        self.assertTrue(any("第一轮回答" in m["content"] for m in calls[1]))
        self.assertEqual(len(calls[1]), 4)  # system + 2 条历史 + 本轮 user
        self.assertEqual(r1["context"]["node_label"], "分支一")
        self.assertEqual(r1["context"]["history_turns"], 2)
        self.assertIsNotNone(r1["patch"])
        self.assertTrue(r2["reply"].startswith("第一轮回答"))
        self.assertEqual(len(cs.get(s["id"])["messages"]), 4)
        cs.close()
        store.close()


class TestTaskRebind(unittest.TestCase):
    """切换画布任务后继续追问：上下文以当前任务为准，并自动改绑会话。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cs = ce.ChatStore(str(Path(self.tmp) / "chat.db"))
        self.store = TaskStore(str(Path(self.tmp) / "tasks.db"))
        a = tree()
        la = relayout(a, {"shape": "mindmap"})
        self.store.save("t1", "旧任务", {"shape": "mindmap"}, a.to_dict(),
                        la.to_dict(), la.metrics, [])
        b = Node("root", "新任务", 0, [
            Node("b1", "分支乙", 1),
            Node("chat_a0b1e3cb", "补丁新增节点", 2),
        ])
        lb = relayout(b, {"shape": "fishbone"})
        self.store.save("t2", "新任务", {"shape": "fishbone"}, b.to_dict(),
                        lb.to_dict(), lb.metrics, [])
        self._no_live()

    def tearDown(self):
        self.live_patcher.stop()
        self.cs.close()
        self.store.close()

    def _no_live(self):
        self.live_patcher = patch.object(ce, "fetch_live_material", return_value={
            "hits": [], "queries": [], "domestic": 0,
            "channel": "web_search", "domestic_priority": True})
        self.live_patcher.start()

    def test_send_rebinds_to_current_task(self):
        s = self.cs.create("t1")
        systems = []

        def fake_chat(system, user, **kw):
            systems.append(system)
            return "已找到该节点"

        with patch.object(ce.llm, "chat", side_effect=fake_chat):
            r = ce.send(self.cs, self.store, s["id"], "解释 chat_a0b1e3cb",
                        "chat_a0b1e3cb", False, "t2")
        self.assertTrue(r["context"]["rebound"])
        self.assertEqual(r["context"]["task_id"], "t2")
        self.assertEqual(r["context"]["node_label"], "补丁新增节点")
        self.assertEqual(r["context"]["outline_nodes"], 3)
        self.assertIn("[chat_a0b1e3cb] 补丁新增节点", systems[0])
        self.assertIn("补丁新增节点", systems[0].split("选中节点")[-1])
        # 会话已改绑到新任务，下一轮不必再传 task_id
        self.assertEqual(self.cs.get(s["id"])["task_id"], "t2")
        with patch.object(ce.llm, "chat", side_effect=fake_chat):
            r2 = ce.send(self.cs, self.store, s["id"], "再解释一次", "b1")
        self.assertFalse(r2["context"]["rebound"])
        self.assertEqual(r2["context"]["node_label"], "分支乙")
        self.assertEqual(r2["context"]["task_id"], "t2")

    def test_same_task_not_rebound(self):
        s = self.cs.create("t1")
        with patch.object(ce.llm, "chat", return_value="好"):
            r = ce.send(self.cs, self.store, s["id"], "看 n1", "n1", False, "t1")
        self.assertFalse(r["context"]["rebound"])
        self.assertEqual(r["context"]["node_label"], "分支一")
