import os
import tempfile
import unittest

from backend.mindweaver.parsers import (parse_file, parse_html, parse_markdown,
                                        parse_plain_text)


class TestParsers(unittest.TestCase):
    def test_markdown_headings_and_list(self):
        blocks = parse_markdown("# 标题\n## 小节\n- 要点\n正文段落", "a.md")
        self.assertEqual([b.kind for b in blocks],
                         ["heading", "heading", "list", "paragraph"])
        self.assertEqual(blocks[0].level, 1)
        self.assertEqual(blocks[1].level, 2)
        self.assertEqual(blocks[0].position, 1)
        self.assertEqual(blocks[0].source, "a.md")

    def test_plain_numbered_heading(self):
        blocks = parse_plain_text("1 概述\n正文内容\n\n2 设计\n2.1 模块\n细节")
        self.assertEqual(blocks[0].kind, "heading")
        self.assertEqual(blocks[3].level, 2)

    def test_html_blocks(self):
        blocks = parse_html("<h1>标题</h1><h2>小节</h2><p>段落</p><ul><li>要点</li></ul>")
        self.assertEqual([b.kind for b in blocks],
                         ["heading", "heading", "paragraph", "list"])
        self.assertEqual(blocks[0].level, 1)

    def test_parse_file_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "demo.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("# 需求\n\n需求分析说明。\n")
            blocks, meta = parse_file(p)
            self.assertEqual(meta["ext"], ".md")
            self.assertEqual(len(blocks), 2)
            self.assertEqual(blocks[0].source, "demo.md")

    def test_docx_and_pdf(self):
        from docx import Document as DocxDocument
        import pymupdf

        with tempfile.TemporaryDirectory() as d:
            dp = os.path.join(d, "demo.docx")
            doc = DocxDocument()
            doc.add_heading("第一章 概述", level=1)
            doc.add_paragraph("软件工程的基本概念。")
            doc.save(dp)
            blocks, _ = parse_file(dp)
            self.assertTrue(any(b.kind == "heading" and b.level == 1 for b in blocks))

            pp = os.path.join(d, "demo.pdf")
            pdf = pymupdf.open()
            page = pdf.new_page()
            page.insert_text((72, 72), "Chapter One", fontsize=18)
            page.insert_text((72, 110), "Basic concepts of software engineering.", fontsize=11)
            pdf.save(pp)
            pdf.close()
            blocks, _ = parse_file(pp)
            self.assertTrue(any(b.font_size and b.font_size >= 18 for b in blocks))


if __name__ == "__main__":
    unittest.main()
