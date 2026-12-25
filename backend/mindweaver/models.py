"""MindWeaver 核心数据模型：中间表示、节点树、布局结果。

节点同时携带原文溯源（source_ref）、参考链接（refs）与关联 AI 知识点（knowledge），
是「每个节点点得回原文、看得到参考链接」可核验生成的数据基础。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Block:
    """解析层输出的中间表示单元，带原文位置用于溯源。"""
    text: str
    kind: str = "paragraph"          # heading | paragraph | list
    level: int = 0                   # 标题级别 1..6 或列表缩进
    position: int = 0                # 行号 / 块序号
    page: int | None = None
    font_size: float | None = None
    source: str = ""

    def source_ref(self) -> dict:
        return {
            "file": self.source,
            "position": self.position,
            "page": self.page,
            "snippet": self.text[:80],
        }


@dataclass
class Node:
    id: str
    label: str
    level: int
    children: list["Node"] = field(default_factory=list)
    source_ref: dict = field(default_factory=dict)
    refs: list[dict] = field(default_factory=list)        # 参考链接 [{title,url,type}]
    knowledge: list[str] = field(default_factory=list)    # 关联的 AI 知识点 id
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "level": self.level,
            "children": [c.to_dict() for c in self.children],
            "source_ref": self.source_ref,
            "refs": self.refs,
            "knowledge": self.knowledge,
            "note": self.note,
        }

    @staticmethod
    def from_dict(d: dict) -> "Node":
        return Node(
            d["id"], d["label"], d["level"],
            [Node.from_dict(c) for c in d.get("children", [])],
            dict(d.get("source_ref", {})),
            list(d.get("refs", [])),
            list(d.get("knowledge", [])),
            str(d.get("note", "")),
        )


@dataclass
class LayoutNode:
    id: str
    label: str
    level: int
    x: float
    y: float
    width: float
    height: float
    parent: str | None = None
    ref_count: int = 0               # 引用角标显示依据
    knowledge_count: int = 0         # 关联知识点角标显示依据

    def to_dict(self) -> dict:
        return {
            "id": self.id, "label": self.label, "level": self.level,
            "x": round(self.x, 2), "y": round(self.y, 2),
            "width": self.width, "height": self.height, "parent": self.parent,
            "ref_count": self.ref_count, "knowledge_count": self.knowledge_count,
        }


@dataclass
class LayoutResult:
    nodes: list[LayoutNode] = field(default_factory=list)
    edges: list[tuple[str, str]] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [{"from": a, "to": b} for a, b in self.edges],
            "metrics": self.metrics,
        }
