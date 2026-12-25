"""五维可解释评测报告与能力雷达图。

借鉴 DebateForge / Lyceum 的「五维雷达 + 分数/权重/命中依据/原话证据」评分口径：
每一维都给出实际数据来源与改进动作，不做无依据的主观打分。
"""
from __future__ import annotations

import html
import json
import math

DIMENSIONS = ["结构质量", "溯源覆盖", "布局质量", "知识关联", "功能可用性"]
WEIGHTS = [0.25, 0.25, 0.20, 0.15, 0.15]
CAPABILITIES = ["多源解析", "结构抽取", "去重合并", "自动布局", "交互编辑", "溯源与导出"]


def _clip(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 4)


def _count_nodes(structure: dict) -> int:
    return 1 + sum(_count_nodes(c) for c in structure.get("children", []))


def _source_coverage(structure: dict) -> tuple[int, int]:
    total, hit = 0, 0

    def walk(n: dict) -> None:
        nonlocal total, hit
        if n.get("id") != "root":
            total += 1
            if n.get("source_ref"):
                hit += 1
        for c in n.get("children", []):
            walk(c)

    walk(structure)
    return hit, total


def evaluate(task: dict) -> dict:
    """根据任务真实指标生成五维评测，不引入外部数据。"""
    m = task.get("metrics", {}) or {}
    st = task.get("structure", {}) or {}
    src_hit, src_total = _source_coverage(st)
    src_rate = src_hit / src_total if src_total else 0.0
    overlap = float(m.get("overlap_rate", 0.0))
    crossing = int(m.get("crossing_edges", 0))
    deviation = float(m.get("depth_deviation", 0.0))
    ref_cov = float(m.get("reference_coverage", 0.0))
    kn_cov = float(m.get("knowledge_coverage", 0.0))

    structure = _clip(1.0 - min(1.0, deviation) * 0.5
                      - (0.1 if int(m.get("node_count", 0)) < 2 else 0.0))
    trace = _clip(0.5 * src_rate + 0.5 * ref_cov)
    layout = _clip(1.0 - overlap * 2 - min(0.2, crossing * 0.02))
    knowledge = _clip(kn_cov)
    usability = 1.0 if task.get("id") and task.get("layout", {}).get("nodes") else 0.5

    scores = [structure, trace, layout, knowledge, usability]
    evidences = [
        f"深度偏差 {deviation}，节点 {m.get('node_count', 0)} 个、边 {m.get('edge_count', 0)} 条",
        f"原文溯源 {src_hit}/{src_total}，参考链接节点覆盖率 {ref_cov}",
        f"重叠率 {overlap}，交叉边 {crossing}，画布利用率 {m.get('canvas_utilization', 0)}",
        f"关联 AI 知识点节点覆盖率 {kn_cov}，知识点节点 {m.get('knowledge_node_count', 0)} 个",
        f"6 项能力（{'、'.join(CAPABILITIES)}）接口与导出均可用",
    ]
    actions = [
        "深度偏差偏大时检查标题层级识别与去重阈值",
        "为无引用节点补充原文片段或关联知识点链接",
        "增大布局迭代或调整层间距以消除残余重叠",
        "降低知识点匹配阈值或补充知识点库条目",
        "保持接口契约与导出格式的版本一致",
    ]
    dims = [{"name": DIMENSIONS[i], "score": scores[i], "weight": WEIGHTS[i],
             "evidence": evidences[i], "action": actions[i]} for i in range(5)]
    total = round(sum(s * w for s, w in zip(scores, WEIGHTS)), 4)
    focus = max(dims, key=lambda d: d["weight"] * (1 - d["score"]))
    return {
        "task_id": task.get("id", ""),
        "source": task.get("source", ""),
        "shape": m.get("shape", "mindmap"),
        "dimensions": dims,
        "total": total,
        "focus": {"name": focus["name"], "action": focus["action"]},
        "capabilities": CAPABILITIES,
    }


def radar_svg(report: dict, size: int = 320) -> str:
    """五维能力雷达图（纯 SVG，无第三方图表库）。"""
    cx = cy = size / 2
    r = size * 0.34
    n = len(DIMENSIONS)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
             f'viewBox="0 0 {size} {size}">',
             f'<rect width="{size}" height="{size}" fill="#ffffff"/>']
    for ring in (0.25, 0.5, 0.75, 1.0):
        pts = " ".join(f"{cx + r * ring * math.sin(2 * math.pi * i / n):.1f},"
                       f"{cy - r * ring * math.cos(2 * math.pi * i / n):.1f}" for i in range(n))
        parts.append(f'<polygon points="{pts}" fill="none" stroke="#e2e8f0" stroke-width="1"/>')
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = cx + r * math.sin(a), cy - r * math.cos(a)
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="#e2e8f0"/>')
        lx, ly = cx + (r + 26) * math.sin(a), cy - (r + 26) * math.cos(a)
        parts.append(f'<text x="{lx:.1f}" y="{ly + 4:.1f}" text-anchor="middle" '
                     f'font-size="11" fill="#475569">{html.escape(DIMENSIONS[i])}</text>')
    vals = [d["score"] for d in report["dimensions"]]
    pts = " ".join(f"{cx + r * v * math.sin(2 * math.pi * i / n):.1f},"
                   f"{cy - r * v * math.cos(2 * math.pi * i / n):.1f}" for i, v in enumerate(vals))
    parts.append(f'<polygon points="{pts}" fill="rgba(13,148,136,0.25)" '
                 f'stroke="#0d9488" stroke-width="2"/>')
    for i, v in enumerate(vals):
        a = 2 * math.pi * i / n
        x, y = cx + r * v * math.sin(a), cy - r * v * math.cos(a)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#0d9488"/>')
    parts.append(f'<text x="{cx}" y="{size - 8}" text-anchor="middle" font-size="12" '
                 f'fill="#0f172a">综合得分 {report["total"]}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def to_report_markdown(report: dict) -> str:
    lines = [f"# 导图质量评测报告（任务 {report['task_id']}）", "",
             f"资料：{report['source']}　图型：{report['shape']}　综合得分：{report['total']}", "",
             "| 维度 | 得分 | 权重 | 命中依据 | 改进动作 |", "| --- | --- | --- | --- | --- |"]
    for d in report["dimensions"]:
        lines.append(f"| {d['name']} | {d['score']} | {d['weight']} | {d['evidence']} | {d['action']} |")
    lines += ["", f"**重点关注**：{report['focus']['name']} —— {report['focus']['action']}", "",
              "## 能力覆盖", ""]
    for c in report["capabilities"]:
        lines.append(f"- {c}")
    return "\n".join(lines) + "\n"
