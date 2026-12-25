"""流水线编排：解析 → 结构抽取 → 去重 → 知识点关联 → 自动布局 → 导出。"""
from __future__ import annotations

from .dedup import ensure_acyclic, merge_similar
from .extractor import build_tree
from .knowledge import KB
from .layout import layout_graph
from .models import LayoutResult, Node
from .parsers import parse_file

DEFAULT_PARAMS = {
    "strategy": "rule",
    "dedup_threshold": 0.85,
    "layout_iterations": 60,
    "layer_gap": 150.0,
    "sibling_gap": 46.0,
    "shape": "mindmap",
    "kb_threshold": 0.5,
}


def merged_params(params: dict | None = None) -> dict:
    return {**DEFAULT_PARAMS, **(params or {})}


def relayout(root: Node, params: dict | None = None) -> LayoutResult:
    p = merged_params(params)
    return layout_graph(root, int(p["layout_iterations"]),
                        float(p["layer_gap"]), float(p["sibling_gap"]),
                        str(p["shape"]))


def annotate_knowledge(root: Node, threshold: float = 0.5,
                       bank: dict[str, set[str]] | None = None) -> list[dict]:
    """把节点标签离线匹配到 AI 知识点（只关联知识点与说明，**不注入参考链接**）。

    知识库是**另一套独立逻辑**：节点参考链接只由 ``links.attach`` 的网页搜索
    实时产出（origin=web_search）。反过来，网页搜索到的资料由用户选择性
    「转化为知识库」收藏进 ``KB``；知识库自带的静态文献绝不反向塞给导图节点，
    避免出现「一点关系也没有」的课程方向文献被挂到节点上。
    ``bank`` 仅为兼容既有调用签名保留，不参与处理。
    """
    hits: list[dict] = []

    def walk(n: Node) -> None:
        if n.id != "root":
            found = KB.search(n.label, 1)
            if found and found[0]["score"] >= threshold:
                k = found[0]
                n.knowledge = [k["id"]]
                # AI 生成链已写过节点说明时保留它，本地解析路径仍用知识点摘要兜底
                n.note = n.note or k["summary"]
                hits.append({"node": n.id, "label": n.label,
                             "knowledge": k["id"], "name": k["name"],
                             "score": k["score"]})
        for c in n.children:
            walk(c)

    walk(root)
    return hits


def collect_references(root: Node) -> list[dict]:
    """汇总导图内所有参考链接，导出时生成可点击的「参考链接」清单。"""
    seen: dict[str, dict] = {}

    meta_keys = ("origin", "source", "source_label", "channel", "search_engine",
                 "site_name", "domestic", "region", "model", "generated_at",
                 "reason", "score", "relevance", "match", "branch", "query",
                 "knowledge")

    def walk(n: Node) -> None:
        for r in n.refs:
            key = r.get("url", "")
            if not key:
                continue
            if key not in seen:
                seen[key] = {"title": r.get("title", key), "url": key,
                             "type": r.get("type", "doc"), "nodes": []}
            # 同一链接既有静态库记录、又有 AI 实时挂接时，以后者元数据为准
            if r.get("origin") and r["origin"] != seen[key].get("origin"):
                for k in meta_keys:
                    if r.get(k) is not None:
                        seen[key][k] = r[k]
            seen[key]["nodes"].append(n.label)
        for c in n.children:
            walk(c)

    walk(root)
    return sorted(seen.values(), key=lambda x: x["url"])


def run_pipeline(path: str, params: dict | None = None) -> dict:
    p = merged_params(params)
    blocks, meta = parse_file(path)
    root = build_tree(blocks, p["strategy"])
    # 复用 genai-mindmap 的「写一句主题」：主题直接作为中心主题，不必改材料
    title = str(p.get("title") or "").strip()
    if title:
        root.label = title[:80]
    root, merge_log = merge_similar(root, float(p["dedup_threshold"]))
    root = ensure_acyclic(root)
    knowledge_hits = annotate_knowledge(root, float(p["kb_threshold"]))
    layout = relayout(root, p)
    return {
        "meta": meta,
        "params": p,
        "blocks": blocks,
        "root": root,
        "layout": layout,
        "merge_log": merge_log,
        "knowledge_hits": knowledge_hits,
        "references": collect_references(root),
    }
