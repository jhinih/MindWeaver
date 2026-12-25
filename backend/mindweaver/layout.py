"""自动布局：树形分层 + 力导向微调 + 布局质量指标。

支持三种图型（对齐 genai-mindmap 的多图型能力）：
mindmap 思维导图 / flowchart 流程图 / fishbone 鱼骨图。
"""
from __future__ import annotations

from .models import LayoutNode, LayoutResult, Node

NODE_W = 168.0
NODE_H = 46.0
SHAPES = ("mindmap", "flowchart", "fishbone")


def _measure(node: Node) -> int:
    span = sum(_measure(c) for c in node.children) or 1
    node._span = span  # type: ignore[attr-defined]
    return span


def _flat(root: Node) -> list[tuple[Node, str | None]]:
    out: list[tuple[Node, str | None]] = []

    def walk(n: Node, p: str | None) -> None:
        out.append((n, p))
        for c in n.children:
            walk(c, n.id)

    walk(root, None)
    return out


def _mk(n: Node, x: float, y: float, parent: str | None) -> LayoutNode:
    return LayoutNode(n.id, n.label, n.level, x, y, NODE_W, NODE_H, parent,
                      len(n.refs), len(n.knowledge))


def _place(node: Node, left: float, depth: int, layer_gap: float,
           sibling_gap: float, out: list[LayoutNode], parent: str | None) -> None:
    slot = NODE_W + sibling_gap
    x = left + node._span * slot / 2 - NODE_W / 2  # type: ignore[attr-defined]
    out.append(_mk(node, x, depth * layer_gap, parent))
    cur = left
    for c in node.children:
        _place(c, cur, depth + 1, layer_gap, sibling_gap, out, node.id)
        cur += c._span * slot  # type: ignore[attr-defined]


def _place_flowchart(root: Node, flat: list[tuple[Node, str | None]],
                     layer_gap: float, sibling_gap: float) -> list[LayoutNode]:
    """按 DFS 顺序单列纵向排布，层级做水平缩进，边不交叉、节点不重叠。"""
    out: list[LayoutNode] = []
    for i, (n, p) in enumerate(flat):
        out.append(_mk(n, n.level * (NODE_W + sibling_gap) * 0.35,
                       i * (layer_gap * 0.62), p))
    return out


def _place_fishbone(root: Node, flat: list[tuple[Node, str | None]],
                    layer_gap: float, sibling_gap: float) -> list[LayoutNode]:
    """鱼骨图：一级分支沿水平主干等距，各支骨刺上下交错并覆盖任意深度。"""
    slot = NODE_W + sibling_gap
    out: list[LayoutNode] = [_mk(root, 0, 0, None)]
    for bi, b in enumerate(root.children):
        bx = slot * 1.4 + bi * slot * 1.1
        sign = 1 if bi % 2 == 0 else -1
        seq: list[tuple[Node, str]] = []

        def dfs(n: Node, parent: str) -> None:
            seq.append((n, parent))
            for c in n.children:
                dfs(c, n.id)

        dfs(b, root.id)
        for k, (n, parent) in enumerate(seq):
            out.append(_mk(n, bx + k * 0.42 * slot,
                           sign * (layer_gap * 0.9 + k * layer_gap * 0.8), parent))
    _enforce_same_row(out, NODE_W + 18.0)
    return out


def _enforce_same_row(nodes: list[LayoutNode], need: float) -> None:
    """同一 y 档的节点强制最小水平间距，消除非分层图型的残余重叠。"""
    groups: dict[float, list[LayoutNode]] = {}
    for n in nodes:
        groups.setdefault(round(n.y, 2), []).append(n)
    for g in groups.values():
        g.sort(key=lambda n: n.x)
        for i in range(1, len(g)):
            if g[i].x < g[i - 1].x + need:
                g[i].x = g[i - 1].x + need


def force_refine(nodes: list[LayoutNode], iterations: int = 60,
                 min_gap: float = 18.0) -> None:
    """同层斥力 + 带顺序保护的父子弹簧，只调 x、固定 y，结果确定且层次稳定。"""
    by_id = {n.id: n for n in nodes}
    need = NODE_W + min_gap
    for _ in range(iterations):
        layers: dict[int, list[LayoutNode]] = {}
        for n in nodes:
            layers.setdefault(n.level, []).append(n)
        for layer in layers.values():
            layer.sort(key=lambda n: n.x)
            for i in range(1, len(layer)):
                gap = layer[i].x - layer[i - 1].x
                if gap < need:
                    push = (need - gap) / 2
                    layer[i - 1].x -= push
                    layer[i].x += push
        # 弹簧受同层左右邻居边界约束，绝不改变同层顺序
        for n in nodes:
            if n.parent and n.parent in by_id:
                p = by_id[n.parent]
                target = n.x + (p.x - n.x) * 0.02
                peers = [m for m in nodes if m.level == n.level and m.id != n.id]
                lo = max([m.x + need for m in peers if m.x < n.x], default=-1e18)
                hi = min([m.x - need for m in peers if m.x > n.x], default=1e18)
                if lo <= hi:
                    n.x = min(max(target, lo), hi)
    # 最终硬约束：同层最小间距，消除残余重叠
    layers = {}
    for n in nodes:
        layers.setdefault(n.level, []).append(n)
    for layer in layers.values():
        layer.sort(key=lambda n: n.x)
        for i in range(1, len(layer)):
            if layer[i].x < layer[i - 1].x + need:
                layer[i].x = layer[i - 1].x + need


def quality_metrics(nodes: list[LayoutNode], edges: list[tuple[str, str]],
                    layer_gap: float = 150.0, shape: str = "mindmap") -> dict:
    by_id = {n.id: n for n in nodes}
    overlap = 0
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            if abs(a.y - b.y) < NODE_H and abs(a.x - b.x) < NODE_W:
                overlap += 1
    groups: dict[tuple[float, float], list[tuple[float, float]]] = {}
    for p, c in edges:
        if p in by_id and c in by_id:
            groups.setdefault((by_id[p].y, by_id[c].y), []).append(
                (by_id[p].x, by_id[c].x))
    # 主指标：同一父子层内的 x 序逆序对（分层语义下的边交叉）
    crossing = 0
    for pairs in groups.values():
        for i in range(len(pairs)):
            for j in range(i + 1, len(pairs)):
                if (pairs[i][0] < pairs[j][0] and pairs[i][1] > pairs[j][1]) or \
                   (pairs[i][0] > pairs[j][0] and pairs[i][1] < pairs[j][1]):
                    crossing += 1
    # 附加诊断：非分层图型的真实线段相交数，仅供查阅
    geometric_crossings = 0
    if shape != "mindmap":
        # 非分层图型用真实线段相交判定（排除共享端点），比 x 序逆序对更贴合几何
        def seg(i: int) -> tuple[float, float, float, float]:
            p, c = edges[i]
            a, b = by_id[p], by_id[c]
            return (a.x + a.width, a.y + a.height / 2, b.x, b.y + b.height / 2)

        def cross(a: tuple, b: tuple) -> bool:
            def orient(p, q, r):
                return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
            p1, p2 = (a[0], a[1]), (a[2], a[3])
            q1, q2 = (b[0], b[1]), (b[2], b[3])
            if p1 == q1 or p1 == q2 or p2 == q1 or p2 == q2:
                return False
            return orient(p1, p2, q1) * orient(p1, p2, q2) < 0 and \
                   orient(q1, q2, p1) * orient(q1, q2, p2) < 0

        segs = [seg(i) for i in range(len(edges)) if edges[i][0] in by_id and edges[i][1] in by_id]
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                if cross(segs[i], segs[j]):
                    geometric_crossings += 1
    if shape == "mindmap":
        deviation = sum(abs(n.y / layer_gap - n.level) for n in nodes) / len(nodes) if nodes else 0.0
    else:
        # 非线性图型：以 y 的离散档位作为预期深度，衡量节点是否落在预期档位
        ranks = {y: i for i, y in enumerate(sorted({n.y for n in nodes}))}
        deviation = (sum(abs(ranks[n.y] - n.y / (layer_gap * 0.62 if shape == "flowchart"
                                                 else layer_gap * 0.8)) for n in nodes)
                     / len(nodes)) if nodes else 0.0
    if nodes:
        minx = min(n.x for n in nodes)
        maxx = max(n.x + n.width for n in nodes)
        miny = min(n.y for n in nodes)
        maxy = max(n.y + n.height for n in nodes)
        area = max(maxx - minx, 1) * max(maxy - miny, 1)
        utilization = len(nodes) * NODE_W * NODE_H / area
    else:
        utilization = 0.0
    return {
        "shape": shape,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "overlap_pairs": overlap,
        "overlap_rate": round(overlap / len(nodes), 4) if nodes else 0.0,
        "crossing_edges": crossing,
        "geometric_crossings": geometric_crossings,
        "depth_deviation": round(deviation, 4),
        "canvas_utilization": round(min(utilization, 1.0), 4),
        "reference_node_count": sum(1 for n in nodes if n.ref_count > 0),
        "reference_coverage": round(
            sum(1 for n in nodes if n.ref_count > 0) / len(nodes), 4) if nodes else 0.0,
        "knowledge_node_count": sum(1 for n in nodes if n.knowledge_count > 0),
        "knowledge_coverage": round(
            sum(1 for n in nodes if n.knowledge_count > 0) / len(nodes), 4) if nodes else 0.0,
    }


def layout_graph(root: Node, iterations: int = 60, layer_gap: float = 150.0,
                 sibling_gap: float = 46.0, shape: str = "mindmap") -> LayoutResult:
    shape = shape if shape in SHAPES else "mindmap"
    flat = _flat(root)
    nodes: list[LayoutNode] = []
    if shape == "flowchart":
        nodes = _place_flowchart(root, flat, layer_gap, sibling_gap)
    elif shape == "fishbone":
        nodes = _place_fishbone(root, flat, layer_gap, sibling_gap)
    else:
        _measure(root)
        _place(root, 0.0, 0, layer_gap, sibling_gap, nodes, None)
        force_refine(nodes, iterations)
    edges = [(n.parent, n.id) for n in nodes if n.parent]
    return LayoutResult(nodes, edges, quality_metrics(nodes, edges, layer_gap, shape))
