"""V13：导出一律以附件下载，点击后选择保存位置，不再在标签页里显示网页。"""
from __future__ import annotations

import unittest
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient

from backend import api
from backend.mindweaver.models import Node

TASK = {
    "id": "t_export_1",
    "source": "交易/资料:分析?（示例）",
    "params": {"shape": "mindmap"},
    "structure": Node("root", "交易资料分析", 0, [
        Node("n1", "交易基本信息", 1, source_ref={"file": "a.md", "position": 3,
                                                "page": None, "snippet": "原文片段"}),
    ]).to_dict(),
    "layout": {"nodes": [], "edges": [], "metrics": {"node_count": 2}},
    "metrics": {"node_count": 2, "edge_count": 1, "reference_coverage": 0.5},
    "merge_log": [], "knowledge_hits": [], "generation": {},
}

EXPORTS = [
    ("svg", "image/svg+xml", ".svg", "导图"),
    ("markdown", "text/markdown", ".md", "大纲"),
    ("references/markdown", "text/markdown", ".md", "参考链接"),
    ("report/markdown", "text/markdown", ".md", "评测报告"),
    ("json", "application/json", ".json", "任务数据"),
]


class TestAttachmentHelper(unittest.TestCase):
    def test_filename_is_safe_and_readable(self):
        name = api._export_filename(TASK, "svg")
        self.assertTrue(name.startswith("MindWeaver_"))
        self.assertTrue(name.endswith("_导图.svg"))
        for bad in '\\/:*?"<>|\r\n\t':
            self.assertNotIn(bad, name)

    def test_attachment_headers(self):
        r = api._attachment("内容", "MindWeaver_中文 大纲.md", "text/markdown")
        d = r.headers["content-disposition"]
        self.assertTrue(d.startswith("attachment;"))
        self.assertIn("filename*=UTF-8''", d)
        self.assertIn('filename="', d)
        self.assertNotIn("中文", d.split("filename*=")[0])  # ASCII 兜底段不含中文
        self.assertTrue(unquote(d.split("filename*=UTF-8''")[1]).endswith("大纲.md"))
        self.assertTrue(r.headers["content-type"].startswith("text/markdown"))
        self.assertEqual(r.body, "内容".encode("utf-8"))


class TestExportRoutes(unittest.TestCase):
    def setUp(self):
        self.p = patch.object(api.store, "get", return_value=TASK)
        self.p.start()
        self.client = TestClient(api.app)

    def tearDown(self):
        self.p.stop()
        self.client.close()

    def test_all_export_routes_are_downloads(self):
        for fmt, mime, ext, label in EXPORTS:
            with self.subTest(fmt=fmt):
                r = self.client.get(f"/api/tasks/t_export_1/{fmt}")
                self.assertEqual(r.status_code, 200)
                d = r.headers.get("content-disposition", "")
                self.assertTrue(d.startswith("attachment;"), f"{fmt} 未标记为附件")
                self.assertIn("filename*=UTF-8''", d)
                self.assertTrue(unquote(d.split("filename*=UTF-8''")[1]).endswith(ext))
                self.assertIn(label, unquote(d))
                self.assertTrue(r.headers["content-type"].startswith(mime))
                self.assertTrue(len(r.content) > 20, f"{fmt} 内容为空")

    def test_radar_inline_by_default_and_download_on_flag(self):
        inline = self.client.get("/api/tasks/t_export_1/radar")
        self.assertEqual(inline.status_code, 200)
        self.assertNotIn("attachment", inline.headers.get("content-disposition", ""))
        self.assertTrue(inline.headers["content-type"].startswith("image/svg+xml"))

        down = self.client.get("/api/tasks/t_export_1/radar?download=1")
        self.assertEqual(down.status_code, 200)
        self.assertTrue(down.headers["content-disposition"].startswith("attachment;"))
        self.assertIn("雷达图", unquote(down.headers["content-disposition"]))
        self.assertEqual(down.content, inline.content)

    def test_global_markdown_exports_are_downloads(self):
        for url in ("/api/references/markdown",):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.headers["content-disposition"].startswith("attachment;"))

    def test_missing_task_still_404(self):
        with patch.object(api.store, "get", return_value=None):
            r = self.client.get("/api/tasks/nope/svg")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
