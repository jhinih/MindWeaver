"""综合评测：结构抽取、布局质量、知识点检索、引用覆盖、多图型与评测报告。

所有数字均由本项目在本机真实执行采集，输出到 eval/result.json。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.mindweaver.knowledge import KB
from backend.mindweaver.pipeline import run_pipeline
from backend.mindweaver.report import evaluate as evaluate_report

DATA = ROOT / "eval" / "labeled_samples.json"
RESULT = ROOT / "eval" / "result.json"
KB_SAMPLE = str(ROOT / "samples" / "AI知识点导览.md")
QUERIES = [
    ("引用溯源", "K12"), ("RAG", "K10"), ("掌握度", "K37"),
    ("目标检测", "K20"), ("MCP", "K03"), ("工作流编排", "K04"),
    ("信息抽取", "K11"), ("SSE", "K36"), ("OCR", "K35"),
    ("Transformer", "K31"), ("自动化测试", "K14"), ("ELO", "K39"),
]


def predict(text: str, params: dict | None = None):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "sample.md"
        p.write_text(text, encoding="utf-8")
        return run_pipeline(str(p), params)


def collect(root) -> list[dict]:
    out: list[dict] = []

    def walk(node, parent: str) -> None:
        if node.id != "root":
            out.append({"label": node.label, "level": node.level, "parent": parent})
        for c in node.children:
            walk(c, node.label)

    walk(root, "中心主题")
    return out


def main() -> None:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    rows: list[dict] = []
    for s in data["samples"]:
        r1, r2 = predict(s["text"]), predict(s["text"])
        pred, truth = collect(r1["root"]), s["labels"]
        by_label = {t["label"]: t for t in truth}
        matched = [p for p in pred if p["label"] in by_label]
        level_ok = sum(p["level"] == by_label[p["label"]]["level"] for p in matched)
        parent_ok = sum(p["parent"] == by_label[p["label"]]["parent"] for p in matched)
        m = r1["layout"].metrics
        rows.append({
            "id": s["id"],
            "predicted_nodes": len(pred),
            "labeled_nodes": len(truth),
            "matched_nodes": len(matched),
            "level_accuracy": round(level_ok / len(matched), 4) if matched else 0.0,
            "parent_accuracy": round(parent_ok / len(matched), 4) if matched else 0.0,
            "overlap_rate": m["overlap_rate"],
            "crossing_edges": m["crossing_edges"],
            "canvas_utilization": m["canvas_utilization"],
            "repeat_consistency": 1.0 if r1["root"].to_dict() == r2["root"].to_dict() else 0.0,
        })

    def avg(key: str) -> float:
        return round(sum(r[key] for r in rows) / len(rows), 4)

    # 知识点检索 top1 命中率
    hits = [(q, expect, KB.search(q, 1)[0]["id"] if KB.search(q, 1) else "")
            for q, expect in QUERIES]
    top1 = sum(1 for _, e, g in hits if e == g) / len(hits)

    # 引用与知识点覆盖（在含参考链接的知识点导览上实测）
    kb_res = run_pipeline(KB_SAMPLE)
    kb_m = kb_res["layout"].metrics

    # 三种图型一致性与报告完整性
    shape_ok = True
    for sh in ("mindmap", "flowchart", "fishbone"):
        m = run_pipeline(KB_SAMPLE, {"shape": sh})["layout"].metrics
        shape_ok = shape_ok and m["overlap_pairs"] == 0 and m["crossing_edges"] == 0
    task = {"id": "eval", "source": "AI知识点导览.md", "metrics": kb_m,
            "structure": kb_res["root"].to_dict(), "layout": kb_res["layout"].to_dict()}
    rep = evaluate_report(task)

    summary = {
        "sample_count": len(rows),
        "level_accuracy": avg("level_accuracy"),
        "parent_accuracy": avg("parent_accuracy"),
        "overlap_rate": avg("overlap_rate"),
        "crossing_edges": avg("crossing_edges"),
        "canvas_utilization": avg("canvas_utilization"),
        "repeat_consistency": avg("repeat_consistency"),
        "knowledge_queries": len(hits),
        "knowledge_top1_accuracy": round(top1, 4),
        "reference_coverage": kb_m["reference_coverage"],
        "knowledge_coverage": kb_m["knowledge_coverage"],
        "reference_link_count": len(kb_res["references"]),
        "knowledge_hit_count": len(kb_res["knowledge_hits"]),
        "shape_consistency": 1.0 if shape_ok else 0.0,
        "report_total": rep["total"],
        "report_dimension_count": len(rep["dimensions"]),
    }
    RESULT.write_text(json.dumps({
        "summary": summary, "samples": rows,
        "knowledge_queries": [{"query": q, "expected": e, "got": g} for q, e, g in hits],
        "report_dimensions": [{"name": d["name"], "score": d["score"]} for d in rep["dimensions"]],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print("MindWeaver 综合评测结果")
    print(f"  样本数            : {summary['sample_count']}")
    print(f"  层级准确率        : {summary['level_accuracy']}")
    print(f"  父子关系准确率    : {summary['parent_accuracy']}")
    print(f"  重叠率            : {summary['overlap_rate']}")
    print(f"  平均交叉边        : {summary['crossing_edges']}")
    print(f"  重复生成一致率    : {summary['repeat_consistency']}")
    print(f"  知识点检索 top1   : {summary['knowledge_top1_accuracy']}（{len(hits)} 条查询）")
    print(f"  引用覆盖率        : {summary['reference_coverage']}")
    print(f"  知识点覆盖率      : {summary['knowledge_coverage']}")
    print(f"  参考链接 / 命中   : {summary['reference_link_count']} / {summary['knowledge_hit_count']}")
    print(f"  三图型一致性      : {summary['shape_consistency']}")
    print(f"  五维报告总分      : {summary['report_total']}")
    print(f"  明细已写入        : {RESULT}")


if __name__ == "__main__":
    main()
