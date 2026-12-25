"""外部导图导入：格式检测、六种解析器、统一归一化与错误路径。"""
from __future__ import annotations

import io
import json
import unittest
import zipfile

from backend.mindweaver.importer import (FORMAT_LABELS, ImportFailure,
                                         detect_format, parse_import)


def outline_md() -> bytes:
    return "# 计算机网络\n## 物理层\n## 网络层\n### IP 协议\n".encode("utf-8")


def opml() -> bytes:
    return ('<?xml version="1.0"?><opml version="2.0"><head><title>T</title></head>'
            '<body><outline text="系统设计"><outline text="概要设计"/>'
            '<outline text="详细设计"/></outline></body></opml>').encode("utf-8")


def freemind() -> bytes:
    return ('<map version="1.0"><node TEXT="项目管理"><node TEXT="进度"/>'
            '<node TEXT="风险"/></node></map>').encode("utf-8")


def puml() -> bytes:
    return "@startmindmap\n* 软件测试\n** 单元测试\n** 集成测试\n*** 联调\n@endmindmap\n".encode("utf-8")


def mind_json() -> bytes:
    return json.dumps({"structure": {"label": "数据库",
                                     "children": [{"label": "关系模型"}, {"label": "事务"}]}},
                      ensure_ascii=False).encode("utf-8")


def xmind() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("content.json", json.dumps([{"rootTopic": {
            "title": "XMind 根", "children": {"attached": [
                {"title": "分支一"}, {"title": "分支二"}]}}}]).encode("utf-8"))
    return buf.getvalue()


class TestDetect(unittest.TestCase):
    def test_by_extension(self):
        self.assertEqual(detect_format("a.opml", opml()), "opml")
        self.assertEqual(detect_format("a.mm", freemind()), "freemind")
        self.assertEqual(detect_format("a.puml", puml()), "puml")
        self.assertEqual(detect_format("a.md", outline_md()), "markdown")

    def test_by_content_sniffing(self):
        self.assertEqual(detect_format("无后缀", mind_json()), "json")
        self.assertEqual(detect_format("无后缀", xmind()), "xmind")
        self.assertEqual(detect_format("a.dat", opml()), "opml")
        self.assertEqual(detect_format("a.dat", freemind()), "freemind")
        self.assertEqual(detect_format("a.dat", puml()), "puml")

    def test_unknown(self):
        self.assertIsNone(detect_format("a.exe", b"\x00\x01binary"))
        self.assertEqual(len(FORMAT_LABELS), 6)


class TestParsers(unittest.TestCase):
    def test_all_six_formats(self):
        cases = [("大纲.md", outline_md(), "计算机网络", 4),
                 ("导览.opml", opml(), "系统设计", 3),
                 ("项目.mm", freemind(), "项目管理", 3),
                 ("测试.puml", puml(), "软件测试", 4),
                 ("导图.json", mind_json(), "数据库", 3),
                 ("脑图.xmind", xmind(), "XMind 根", 3)]
        for name, raw, root_label, count in cases:
            with self.subTest(name=name):
                r = parse_import(name, raw)
                self.assertEqual(r["root"].label, root_label)
                self.assertEqual(r["layout"].metrics["node_count"], count)
                self.assertEqual(r["layout"].metrics["overlap_pairs"], 0)
                self.assertTrue(r["dirty"])
                self.assertTrue(r["warnings"])

    def test_title_override(self):
        r = parse_import("导览.opml", opml(), {"title": "我的中心主题"})
        self.assertEqual(r["root"].label, "我的中心主题")

    def test_shape_param(self):
        r = parse_import("大纲.md", outline_md(), {"shape": "flowchart"})
        self.assertEqual(r["layout"].metrics["shape"], "flowchart")
        self.assertEqual(r["layout"].metrics["overlap_pairs"], 0)

    def test_source_refs_and_ids(self):
        r = parse_import("导览.opml", opml())
        self.assertEqual(r["root"].id, "root")
        self.assertEqual(r["root"].source_ref["file"], "导览.opml")
        ids = []

        def walk(n):
            ids.append(n.id)
            for c in n.children:
                self.assertEqual(c.level, n.level + 1)
                walk(c)
        walk(r["root"])
        self.assertEqual(len(ids), len(set(ids)))

    def test_reference_links_from_label(self):
        raw = "# 资料\n## 参考 https://example.com/spec\n".encode("utf-8")
        r = parse_import("带链接.md", raw)
        self.assertTrue(any("example.com" in x["url"] for x in r["references"]))

    def test_multiple_opml_roots_warning(self):
        raw = ('<opml version="2.0"><body><outline text="根"/>'
               '<outline text="另一个顶层"/></body></opml>').encode("utf-8")
        r = parse_import("多根.opml", raw)
        self.assertEqual(r["root"].label, "根")
        self.assertTrue(any("顶层大纲" in w for w in r["warnings"]))

    def test_layout_json_compat(self):
        d = {"nodes": [{"id": "root", "label": "A", "parent": None},
                       {"id": "b", "label": "B", "parent": "root"},
                       {"id": "c", "label": "C", "parent": "b"}]}
        r = parse_import("layout.json", json.dumps(d).encode("utf-8"))
        self.assertEqual(r["root"].label, "A")
        self.assertEqual(r["layout"].metrics["node_count"], 3)


class TestFailures(unittest.TestCase):
    def test_empty(self):
        with self.assertRaises(ImportFailure):
            parse_import("a.opml", b"")

    def test_unknown_format(self):
        with self.assertRaises(ImportFailure):
            parse_import("a.bin", b"\x00\x01\x02")

    def test_broken_xml(self):
        with self.assertRaises(ImportFailure):
            parse_import("坏.opml", b"<opml><body>")

    def test_bad_zip(self):
        with self.assertRaises(ImportFailure):
            parse_import("坏.xmind", b"PK\x03\x04broken")

    def test_node_cap(self):
        kids = "".join(f'<outline text="n{i}"/>' for i in range(30))
        raw = f'<opml><body><outline text="根">{kids}</outline></body></opml>'.encode()
        r = parse_import("大.opml", raw, {})
        self.assertEqual(r["layout"].metrics["node_count"], 31)


if __name__ == "__main__":
    unittest.main()
