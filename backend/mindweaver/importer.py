"""外部导图导入：格式检测 → 解析器表 → 统一归一化 → 走同一条布局/知识关联流水线。

复用课程参考项目 genai-mindmap 的 `app/importing/` 思路（detect → PARSERS →
normalize，且「只解析、不落库，结果标为未保存」），用标准库实现，不引入其
PostgreSQL / pydantic 契约依赖。支持 6 种格式：

    json（MindWeaver 导出） / markdown 大纲 / opml / xmind / freemind / puml

产出与 `pipeline.run_pipeline` 同构的字典，因此 REST 层、画布、导出、五维评测
都能直接复用，不需要为导入单开一条链路。
"""
from __future__ import annotations

import json
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from xml.etree import ElementTree as ET

from .extractor import extract_refs
from .models import Node
from .pipeline import annotate_knowledge, collect_references, merged_params, relayout

MAX_NODES = 500
MAX_IMPORT_BYTES = 10 * 1024 * 1024

FORMAT_LABELS = {
    "json": "JSON（MindWeaver 导出）",
    "markdown": "Markdown 大纲",
    "opml": "OPML",
    "xmind": "XMind",
    "freemind": "FreeMind",
    "puml": "PlantUML 思维导图",
}


@dataclass
class RawNode:
    label: str
    children: list["RawNode"] = field(default_factory=list)
    note: str = ""


class ImportFailure(ValueError):
    """可回 400 给用户看的导入错误（文件的问题，不是服务的问题）。"""


# ---------------- 格式检测：扩展名优先，内容嗅探兜底 ----------------

def detect_format(filename: str, raw: bytes) -> str | None:
    name = (filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    by_ext = {
        "json": "json", "opml": "opml", "xmind": "xmind",
        "mm": "freemind", "puml": "puml", "plantuml": "puml",
        "md": "markdown", "markdown": "markdown",
    }
    head = raw[:512].lstrip()
    if head.startswith(b"PK"):
        return "xmind"
    if head.startswith(b"{"):
        return "json"
    if b"<opml" in head.lower():
        return "opml"
    if b"<map" in head.lower():
        return "freemind"
    if b"@startmindmap" in head.lower():
        return "puml"
    if ext in by_ext:
        return by_ext[ext]
    if ext == "xml":
        return "opml" if b"<opml" in raw[:4096].lower() else "freemind"
    return None


# ---------------- 各格式解析器 ----------------

def _parse_json(raw: bytes) -> RawNode:
    d = json.loads(raw.decode("utf-8", errors="replace"))
    if isinstance(d, list):
        d = d[0] if d else {}
    src = d.get("structure") or d.get("root") or d.get("content") or d

    def conv(x: dict) -> RawNode:
        label = str(x.get("label") or x.get("text") or x.get("title") or "（无标题）")
        kids = x.get("children") or x.get("topics") or []
        return RawNode(label.strip(), [conv(c) for c in kids if isinstance(c, dict)],
                       str(x.get("note") or x.get("detail") or ""))

    if isinstance(src, dict) and (src.get("children") or src.get("label")):
        return conv(src)
    # 兼容 layout.json：nodes 带 parent 字段，重建树
    nodes = src.get("nodes") if isinstance(src, dict) else None
    if isinstance(nodes, list) and nodes:
        pool = {n["id"]: RawNode(str(n.get("label", "（无标题）"))) for n in nodes}
        roots = []
        for n in nodes:
            p = n.get("parent")
            if p and p in pool:
                pool[p].children.append(pool[n["id"]])
            else:
                roots.append(pool[n["id"]])
        return roots[0] if roots else RawNode("导入的导图")
    raise ImportFailure("JSON 里找不到导图结构（structure / root / nodes）")


def _parse_markdown(raw: bytes) -> RawNode:
    """Markdown 大纲：# 标题与缩进列表都算节点，正文行作为最近节点的说明。"""
    text = raw.decode("utf-8", errors="replace")
    root = RawNode("导入的 Markdown 大纲")
    stack: list[tuple[int, RawNode]] = [(-1, root)]
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            lvl, label = len(m.group(1)) - 1, m.group(2).strip()
        else:
            mi = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$", line)
            if not mi:
                if stack[-1][1] is not root:
                    stack[-1][1].note = (stack[-1][1].note + " " + line.strip()).strip()
                continue
            lvl, label = len(mi.group(1)) // 2, mi.group(2).strip()
        label = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", label).strip()
        if not label:
            continue
        while len(stack) > 1 and stack[-1][0] >= lvl:
            stack.pop()
        node = RawNode(label)
        stack[-1][1].children.append(node)
        stack.append((lvl, node))
    if root.children and len(root.children) == 1:
        return root.children[0]
    return root


def _parse_opml(raw: bytes) -> tuple[RawNode, list[str]]:
    try:
        doc = ET.fromstring(raw.decode("utf-8", errors="replace"))
    except ET.ParseError as e:
        raise ImportFailure(f"OPML 解析失败：{e}") from e
    if doc.tag.split("}")[-1].lower() != "opml":
        raise ImportFailure("这不是 OPML：根元素应为 <opml>")
    bodies = [c for c in doc if c.tag.split("}")[-1].lower() == "body"]
    outlines = [c for c in bodies[0] if c.tag.split("}")[-1].lower() == "outline"] if bodies else []
    if not outlines:
        raise ImportFailure("OPML 里没有大纲")

    def label(el: ET.Element) -> str:
        return (el.get("text") or el.get("title") or "").strip()

    def conv(el: ET.Element) -> RawNode:
        return RawNode(label(el) or "（无标题）",
                       [conv(c) for c in el if c.tag.split("}")[-1].lower() == "outline"],
                       (el.get("_note") or "").strip())

    root = conv(outlines[0])
    warnings = []
    if len(outlines) > 1:
        for extra in outlines[1:]:
            root.children.append(conv(extra))
        warnings.append(f"检测到 {len(outlines)} 个顶层大纲，其余 {len(outlines) - 1} 个已挂到根节点下（本系统只有一个根）")
    return root, warnings


def _parse_freemind(raw: bytes) -> RawNode:
    try:
        doc = ET.fromstring(raw.decode("utf-8", errors="replace"))
    except ET.ParseError as e:
        raise ImportFailure(f"FreeMind 解析失败：{e}") from e
    nodes = [c for c in doc.iter() if c.tag.split("}")[-1].lower() == "node"]
    if not nodes:
        raise ImportFailure("FreeMind 文件里没有 <node>")

    def conv(el: ET.Element) -> RawNode:
        kids = [c for c in el if c.tag.split("}")[-1].lower() == "node"]
        return RawNode((el.get("TEXT") or el.get("text") or "（无标题）").strip(),
                       [conv(c) for c in kids])

    return conv(nodes[0])


def _parse_xmind(raw: bytes) -> RawNode:
    try:
        with zipfile.ZipFile(BytesIO(raw)) as z:
            names = set(z.namelist())
            if "content.json" in names:
                data = json.loads(z.read("content.json").decode("utf-8", errors="replace"))
                sheet = (data[0] if isinstance(data, list) and data else data)
                topic = sheet.get("rootTopic") if isinstance(sheet, dict) else None
                if not topic:
                    raise ImportFailure("XMind 的 content.json 里没有 rootTopic")

                def conv(t: dict) -> RawNode:
                    kids = []
                    attached = (t.get("children") or {}).get("attached") or []
                    for c in attached:
                        if isinstance(c, dict):
                            kids.append(conv(c))
                    return RawNode((t.get("title") or "（无标题）").strip(), kids,
                                   (t.get("notes") or {}).get("plain", {}).get("content", "")
                                   if isinstance(t.get("notes"), dict) else "")
                return conv(topic)
            if "content.xml" in names:
                return _parse_freemind(z.read("content.xml"))
    except (zipfile.BadZipFile, json.JSONDecodeError) as e:
        raise ImportFailure(f"XMind 文件读取失败：{e}") from e
    raise ImportFailure("XMind 压缩包里没有 content.json / content.xml")


def _parse_puml(raw: bytes) -> RawNode:
    text = raw.decode("utf-8", errors="replace")
    root = RawNode("导入的 PlantUML 导图")
    stack: list[tuple[int, RawNode]] = [(-1, root)]
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"^([*+]+)\s+(.+)$", s)
        if not m:
            continue
        stars, label = m.group(1), m.group(2).strip().strip(":")
        lvl = len(stars) - 1 if set(stars) == {"*"} else stars.count("+") - 1
        while len(stack) > 1 and stack[-1][0] >= lvl:
            stack.pop()
        n = RawNode(label)
        stack[-1][1].children.append(n)
        stack.append((lvl, n))
    if len(root.children) == 1:
        return root.children[0]
    return root


PARSERS = {
    "json": _parse_json,
    "markdown": _parse_markdown,
    "opml": _parse_opml,
    "xmind": _parse_xmind,
    "freemind": _parse_freemind,
    "puml": _parse_puml,
}


# ---------------- 统一归一化：限额、id 重生成、溯源、参考链接 ----------------

def _normalize(raw_root: RawNode, fmt: str, filename: str) -> tuple[Node, list[str]]:
    warnings: list[str] = []
    count = 0
    over = False

    def conv(r: RawNode, depth: int, is_root: bool) -> Node:
        nonlocal count, over
        if count >= MAX_NODES:
            over = True
            return None  # type: ignore[return-value]
        count += 1
        label = r.label.strip() or "（无标题）"
        children = []
        for c in r.children:
            child = conv(c, depth + 1, False)
            if child is not None:
                children.append(child)
        return Node(
            "root" if is_root else f"imp_{uuid.uuid4().hex[:8]}",
            label[:80], depth, children,
            {"file": filename, "position": count, "page": None,
             "snippet": (r.note or label)[:80]},
            extract_refs(label + " " + r.note), [], r.note[:200],
        )

    root = conv(raw_root, 0, True)
    if root is None:
        raise ImportFailure("导入结果为空")
    if over:
        warnings.append(f"节点数超过 {MAX_NODES} 上限，超出部分已截断")
    warnings.append(f"来源格式：{FORMAT_LABELS.get(fmt, fmt)}；导入结果标为未保存，可继续编辑后重新布局")
    return root, warnings


def parse_import(filename: str, raw: bytes, params: dict | None = None) -> dict:
    """`(文件名, 原始字节)` → 与 run_pipeline 同构的结果字典。"""
    if not raw:
        raise ImportFailure("文件内容为空")
    if len(raw) > MAX_IMPORT_BYTES:
        raise ImportFailure(f"文件过大（上限 {MAX_IMPORT_BYTES // 1024 // 1024} MB）")
    fmt = detect_format(filename, raw)
    if fmt is None:
        raise ImportFailure("认不出这个文件的格式；支持 " + "、".join(FORMAT_LABELS.values()))
    try:
        parsed = PARSERS[fmt](raw)
    except ImportFailure:
        raise
    except (RecursionError, ET.ParseError, json.JSONDecodeError, KeyError, TypeError) as e:
        raise ImportFailure(f"{FORMAT_LABELS[fmt]} 解析失败：{e}") from e

    warnings: list[str] = []
    raw_root = parsed
    if isinstance(parsed, tuple):       # OPML 会额外返回告警
        raw_root, warnings = parsed
    p = merged_params(params)
    root, norm_warn = _normalize(raw_root, fmt, filename or "导入的导图")
    title = str(p.get("title") or "").strip()
    if title:
        root.label = title[:80]
    warnings.extend(norm_warn)
    hits = annotate_knowledge(root, float(p["kb_threshold"]))
    layout = relayout(root, p)
    return {
        "meta": {"source": filename or "导入的导图", "format": fmt},
        "params": p, "blocks": [], "root": root, "layout": layout,
        "merge_log": [], "knowledge_hits": hits,
        "references": collect_references(root),
        "source_format": fmt, "format_label": FORMAT_LABELS[fmt],
        "warnings": warnings, "dirty": True,
    }
