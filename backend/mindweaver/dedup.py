"""节点去重与冲突消解：字符 bigram Jaccard + TF-IDF 余弦相似度。"""
from __future__ import annotations

import math
from collections import Counter

from .extractor import tokenize
from .models import Node


def _bigrams(s: str) -> set[str]:
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a: str, b: str) -> float:
    A, B = _bigrams(a), _bigrams(b)
    return len(A & B) / len(A | B) if A | B else 0.0


def cosine(a: str, b: str) -> float:
    ta, tb = Counter(tokenize(a)), Counter(tokenize(b))
    if not ta or not tb:
        return 0.0
    dot = sum(ta[k] * tb[k] for k in set(ta) | set(tb))
    na = math.sqrt(sum(v * v for v in ta.values()))
    nb = math.sqrt(sum(v * v for v in tb.values()))
    return dot / (na * nb) if na and nb else 0.0


def similarity(a: str, b: str) -> float:
    return 0.55 * jaccard(a, b) + 0.45 * cosine(a, b)


def merge_similar(root: Node, threshold: float = 0.85) -> tuple[Node, list[dict]]:
    """同层近似节点合并，被合并节点的子节点上移，记录合并日志。"""
    log: list[dict] = []

    def walk(node: Node) -> None:
        kids = node.children
        i = 0
        while i < len(kids):
            j = i + 1
            while j < len(kids):
                s = similarity(kids[i].label, kids[j].label)
                if s >= threshold:
                    kids[i].children.extend(kids[j].children)
                    log.append({"kept": kids[i].id, "removed": kids[j].id,
                                "label": kids[j].label, "score": round(s, 3)})
                    kids.pop(j)
                else:
                    j += 1
            i += 1
        for k in kids:
            walk(k)

    walk(root)
    return root, log


def ensure_acyclic(root: Node) -> Node:
    """解除重复 id 与回边，输出无环节点树。"""
    def walk(node: Node, path: frozenset[str]) -> Node | None:
        if node.id in path:
            return None
        keep = []
        for child in node.children:
            c = walk(child, path | {node.id})
            if c is not None:
                keep.append(c)
        node.children = keep
        return node

    walk(root, frozenset())
    return root
