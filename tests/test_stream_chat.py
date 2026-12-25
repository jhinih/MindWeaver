"""V8：生成初始阶段以「对话节点」流式显示，SSE 先给开始事件再逐阶段推送。"""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import patch

from backend import api


def frames(resp):
    """StreamingResponse 会把同步生成器包成 async generator，用事件循环收集帧。"""
    async def collect():
        return [f async for f in resp.body_iterator]
    return [f.decode() if isinstance(f, bytes) else f for f in asyncio.run(collect())]


def payload(frame: str) -> dict:
    return json.loads(frame.split("data: ", 1)[1].strip())


class TestGenerateStreamDialogue(unittest.TestCase):
    def test_start_then_stage_nodes_then_done(self):
        def fake(req, on_stage=None):
            if on_stage:
                on_stage("① 骨架", "已定 5 条一级分支")
                on_stage("② 结构", "已写出 80 个节点")
            return {"id": "T1", "generation": {"conversation": []}}

        req = api.AIGenerateRequest(prompt="AI Agent 框架与 MCP 协议", shape="mindmap")
        with patch.object(api, "_ai_generate", side_effect=fake):
            fs = frames(api.generate_stream(req))
        events = [f.split("\n", 1)[0].replace("event: ", "") for f in fs]
        self.assertEqual(events, ["start", "stage", "stage", "done"])

        start = payload(fs[0])
        self.assertEqual(start["topic"], "AI Agent 框架与 MCP 协议")
        self.assertEqual(start["shape"], "mindmap")
        self.assertFalse(start["has_material"])
        self.assertEqual(start["stages"], ["① 骨架", "② 结构", "③ 说明", "④ 参考链接"])

        s1, s2 = payload(fs[1]), payload(fs[2])
        self.assertEqual((s1["stage"], s1["index"]), ("① 骨架", 1))
        self.assertEqual((s2["stage"], s2["index"]), ("② 结构", 2))
        self.assertIn("elapsed", s1)
        self.assertGreaterEqual(s2["elapsed"], s1["elapsed"])
        self.assertEqual(payload(fs[-1])["id"], "T1")

    def test_material_flag_and_deep_mode_in_start(self):
        def fake(req, on_stage=None):
            return {"id": "T2"}

        req = api.AIGenerateRequest(topic="资料分析", text="一段材料", deep=True,
                                    shape="fishbone")
        with patch.object(api, "_ai_generate", side_effect=fake):
            fs = frames(api.generate_stream(req))
        start = payload(fs[0])
        self.assertTrue(start["has_material"])
        self.assertTrue(start["deep"])
        self.assertEqual(start["shape"], "fishbone")

    def test_error_frame_keeps_last_stage_as_dialogue_node(self):
        def fake(req, on_stage=None):
            if on_stage:
                on_stage("① 骨架", "调用模型确定一级分支")
            raise RuntimeError("network error")

        req = api.AIGenerateRequest(prompt="主题")
        with patch.object(api, "_ai_generate", side_effect=fake):
            fs = frames(api.generate_stream(req))
        events = [f.split("\n", 1)[0].replace("event: ", "") for f in fs]
        self.assertEqual(events, ["start", "stage", "error"])
        err = payload(fs[-1])
        self.assertEqual(err["stage"], "① 骨架")
        self.assertEqual(err["index"], 1)
        self.assertEqual(err["message"], "network error")
