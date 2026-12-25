"""多源资料解析：Markdown / TXT / HTML / DOCX / PDF / 图片 OCR（可选适配层）。"""
from __future__ import annotations

import os
import re
from html.parser import HTMLParser

from .models import Block

MD_HEAD = re.compile(r"^(#{1,6})\s+(.*)$")
MD_LIST = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")
NUM_HEAD = re.compile(
    r"^(?:第[一二三四五六七八九十百]+[章节部篇]|[一二三四五六七八九十]+[、.．]"
    r"|\d+(?:\.\d+){0,3}[、.．\s])"
)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def parse_markdown(text: str, source: str = "") -> list[Block]:
    blocks: list[Block] = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        m = MD_HEAD.match(s)
        if m:
            blocks.append(Block(_clean(m.group(2)), "heading", len(m.group(1)), i, source=source))
            continue
        m = MD_LIST.match(s)
        if m:
            blocks.append(Block(_clean(m.group(2)), "list", 1 + len(m.group(1)) // 2,
                                i, source=source))
            continue
        blocks.append(Block(_clean(s), "paragraph", 0, i, source=source))
    return blocks


def parse_plain_text(text: str, source: str = "") -> list[Block]:
    blocks: list[Block] = []
    pos = 0
    for para in re.split(r"\n\s*\n", text):
        for line in [x.strip() for x in para.splitlines() if x.strip()]:
            pos += 1
            if NUM_HEAD.match(line) and len(line) < 80:
                lvl = 1 + line.count(".") if re.match(r"^\d", line) else 1
                blocks.append(Block(_clean(line), "heading", min(lvl, 6), pos, source=source))
            else:
                blocks.append(Block(_clean(line), "paragraph", 0, pos, source=source))
    return blocks


class _HTMLBlockParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[Block] = []
        self._cur: tuple[str, int] | None = None
        self._buf: list[str] = []
        self._pos = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li"):
            self._cur = (tag, int(tag[1]) if tag.startswith("h") else 0)
            self._buf = []

    def handle_data(self, data):
        if self._cur:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if not self._cur:
            return
        t, lvl = self._cur
        if tag == t or (t == "li" and tag in ("ul", "ol")):
            s = _clean("".join(self._buf))
            if s:
                self._pos += 1
                kind = "heading" if lvl else ("list" if t == "li" else "paragraph")
                self.blocks.append(Block(s, kind, lvl if lvl else (1 if t == "li" else 0),
                                         self._pos))
            self._cur, self._buf = None, []


def parse_html(text: str, source: str = "") -> list[Block]:
    p = _HTMLBlockParser()
    p.feed(text)
    for b in p.blocks:
        b.source = source
    return p.blocks


def parse_docx(path: str, source: str = "") -> list[Block]:
    from docx import Document as DocxDocument

    doc = DocxDocument(path)
    blocks: list[Block] = []
    for i, para in enumerate(doc.paragraphs, 1):
        s = _clean(para.text)
        if not s:
            continue
        name = (para.style.name if para.style else "") or ""
        m = re.search(r"[Hh]eading\s*(\d)", name) or re.search(r"标题\s*(\d)", name)
        if m:
            lvl = int(m.group(1))
        elif "Title" in name or "标题" in name:
            lvl = 1
        else:
            lvl = 0
        blocks.append(Block(s, "heading" if lvl else "paragraph", lvl, i, source=source))
    return blocks


def parse_pdf(path: str, source: str = "") -> list[Block]:
    try:
        import pymupdf
    except ImportError:  # 兼容旧版包名
        import fitz as pymupdf

    doc = pymupdf.open(path)
    blocks: list[Block] = []
    pos = 0
    for pno, page in enumerate(doc, 1):
        for b in page.get_text("dict").get("blocks", []):
            spans = [sp for ln in b.get("lines", []) for sp in ln.get("spans", [])]
            txt = _clean(" ".join(sp.get("text", "") for sp in spans))
            if not txt:
                continue
            sizes = [sp.get("size", 0) for sp in spans]
            pos += 1
            blocks.append(Block(txt, "paragraph", 0, pos, page=pno,
                                font_size=max(sizes) if sizes else None, source=source))
    return blocks


def parse_image(path: str, source: str = "") -> list[Block]:
    """图片 OCR 可选适配层：需 Pillow + pytesseract。"""
    try:
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "图片 OCR 需要可选适配层：pip install pillow pytesseract，并安装 Tesseract 引擎"
        ) from exc
    text = pytesseract.image_to_string(Image.open(path), lang="chi_sim+eng")
    return parse_plain_text(text, source=source)


_EXT_MAP = {
    ".md": "markdown", ".markdown": "markdown", ".txt": "text",
    ".html": "html", ".htm": "html", ".docx": "docx",
    ".pdf": "pdf", ".png": "image", ".jpg": "image",
    ".jpeg": "image", ".bmp": "image",
}


def parse_file(path: str) -> tuple[list[Block], dict]:
    """按扩展名分派解析，返回 (中间表示, 元信息)。"""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    ext = os.path.splitext(path)[1].lower()
    kind = _EXT_MAP.get(ext)
    if kind is None:
        raise ValueError(f"不支持的文件格式：{ext}")
    source = os.path.basename(path)
    if kind in ("markdown", "text", "html"):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if kind == "markdown":
            blocks = parse_markdown(text, source)
        elif kind == "text":
            blocks = parse_plain_text(text, source)
        else:
            blocks = parse_html(text, source)
    elif kind == "docx":
        blocks = parse_docx(path, source)
    elif kind == "pdf":
        blocks = parse_pdf(path, source)
    else:
        blocks = parse_image(path, source)
    return blocks, {"source": source, "ext": ext, "blocks": len(blocks)}
