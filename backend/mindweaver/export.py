"""结果导出：SVG 导图（含引用角标）、Markdown 大纲、参考链接清单、JSON 结构。"""
from __future__ import annotations

import html
import json

from .models import LayoutResult, Node

PALETTE = [
    ("#e0f2fe", "#0284c7"), ("#dcfce7", "#16a34a"), ("#fef3c7", "#d97706"),
    ("#ede9fe", "#7c3aed"), ("#ffe4e6", "#e11d48"), ("#ccfbf1", "#0d9488"),
]


def to_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def to_svg(layout: LayoutResult, title: str = "MindWeaver") -> str:
    nodes = layout.nodes
    if not nodes:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120"><text x="20" y="60">空导图</text></svg>'
    by_id = {n.id: n for n in nodes}
    minx = min(n.x for n in nodes) - 70
    maxx = max(n.x + n.width for n in nodes) + 70
    miny = min(n.y for n in nodes) - 70
    maxy = max(n.y + n.height for n in nodes) + 70
    w, h = maxx - minx, maxy - miny
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
        f'viewBox="{minx:.0f} {miny:.0f} {w:.0f} {h:.0f}">',
        f'<rect x="{minx:.0f}" y="{miny:.0f}" width="{w:.0f}" height="{h:.0f}" fill="#f8fafc"/>',
        f'<title>{html.escape(title)}</title>',
    ]
    for p, c in layout.edges:
        a, b = by_id.get(p), by_id.get(c)
        if not a or not b:
            continue
        x1, y1 = a.x + a.width, a.y + a.height / 2
        x2, y2 = b.x, b.y + b.height / 2
        mx = (x1 + x2) / 2
        parts.append(
            f'<path d="M {x1:.1f} {y1:.1f} C {mx:.1f} {y1:.1f}, {mx:.1f} {y2:.1f}, '
            f'{x2:.1f} {y2:.1f}" fill="none" stroke="#94a3b8" stroke-width="1.6"/>'
        )
    for n in nodes:
        fill, stroke = PALETTE[min(n.level, len(PALETTE) - 1)]
        short = n.label if len(n.label) <= 13 else n.label[:12] + "…"
        badge = ""
        if getattr(n, "ref_count", 0):
            bx, by_ = n.x + n.width - 4, n.y + 2
            badge += (f'<circle cx="{bx:.1f}" cy="{by_:.1f}" r="9" fill="#0d9488" '
                      f'stroke="#fff" stroke-width="1.5"/>'
                      f'<text x="{bx:.1f}" y="{by_ + 3.2:.1f}" text-anchor="middle" '
                      f'font-size="9" fill="#fff">{n.ref_count}</text>'
                      f'<title>参考链接 {n.ref_count} 条</title>')
        if getattr(n, "knowledge_count", 0):
            kx, ky = n.x + 4, n.y + 2
            badge += (f'<circle cx="{kx:.1f}" cy="{ky:.1f}" r="5" fill="#7c3aed"/>'
                      f'<title>关联 AI 知识点 {n.knowledge_count} 个</title>')
        parts.append(
            f'<g><title>{html.escape(n.label)}</title>'
            f'<rect x="{n.x:.1f}" y="{n.y:.1f}" width="{n.width}" height="{n.height}" '
            f'rx="9" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            f'<text x="{n.x + n.width / 2:.1f}" y="{n.y + n.height / 2 + 4:.1f}" '
            f'text-anchor="middle" font-family="Microsoft YaHei, sans-serif" font-size="12" '
            f'fill="#0f172a">{html.escape(short)}</text>{badge}</g>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def to_markdown_outline(root: Node, title: str = "MindWeaver 导出的大纲",
                        references: list[dict] | None = None,
                        knowledge_hits: list[dict] | None = None) -> str:
    lines: list[str] = []

    def walk(node: Node, depth: int) -> None:
        if node.id != "root":
            line = "  " * max(0, depth - 1) + "- " + node.label
            if node.knowledge:
                line += f"（AI 知识点 {node.knowledge[0]}）"
            lines.append(line)
        for c in node.children:
            walk(c, depth + 1)

    walk(root, 0)
    body = f"# {title}\n\n" + "\n".join(lines) + "\n"
    if knowledge_hits:
        body += "\n## 关联 AI 知识点\n\n"
        for h in knowledge_hits:
            body += (f"- {h.get('label', h.get('knowledge', ''))} → "
                     f"{h['knowledge']} {h['name']}（匹配度 {h.get('score', 1.0)}）\n")
    if references:
        body += "\n## 参考链接\n\n"
        for r in references:
            body += f"- [{r['title']}]({r['url']})\n"
    return body


def to_references_markdown(references: list[dict], projects: list[dict]) -> str:
    lines = ["# AI 知识点参考链接总表", "",
             f"共 {len(references)} 条去重参考链接，{len(projects)} 个课程参考项目。", ""]
    for r in references:
        origin = ("AI 实时检索 · " + str(r.get("source_label") or r.get("source") or "")
                  if r.get("origin") == "ai_live" else "内置知识点库")
        extra = f" 〔{r['type']} · {origin}〕"
        if r.get("generated_at"):
            extra += f" 生成于 {r['generated_at']}"
        if r.get("reason"):
            extra += f"；挂接理由：{r['reason']}"
        lines.append(f"- [{r['title']}]({r['url']})" + extra
                     + (f" 关联节点：{'、'.join(r['nodes'][:3])}" if r.get("nodes") else ""))
    lines += ["", "## 课程参考项目", ""]
    for p in projects:
        lines.append(f"- [{p['name']}]({p['url']})（{p['stack']}）")
        for b in p["borrow"]:
            lines.append(f"  - 可借鉴：{b}")
    return "\n".join(lines) + "\n"
