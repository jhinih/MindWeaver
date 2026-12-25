"""命令行入口：python -m backend.mindweaver.cli run <资料> --out <目录>"""
from __future__ import annotations

import argparse
from pathlib import Path

from .export import (to_json, to_markdown_outline, to_references_markdown,
                     to_svg)
from .knowledge import KB
from .pipeline import run_pipeline


def main() -> None:
    ap = argparse.ArgumentParser(prog="mindweaver", description="MindWeaver 结构化导图生成流水线")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="对一份资料跑完整流水线并导出结果")
    run.add_argument("input", help="输入资料路径（md/txt/html/docx/pdf/图片）")
    run.add_argument("--out", default="output", help="输出目录")
    run.add_argument("--strategy", default="rule", choices=["rule", "model"])
    run.add_argument("--shape", default="mindmap", choices=["mindmap", "flowchart", "fishbone"])
    run.add_argument("--dedup-threshold", type=float, default=0.85)
    run.add_argument("--layout-iterations", type=int, default=60)
    args = ap.parse_args()

    res = run_pipeline(args.input, {
        "strategy": args.strategy,
        "shape": args.shape,
        "dedup_threshold": args.dedup_threshold,
        "layout_iterations": args.layout_iterations,
    })
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "structure.json").write_text(to_json(res["root"].to_dict()), encoding="utf-8")
    (out / "layout.json").write_text(to_json(res["layout"].to_dict()), encoding="utf-8")
    (out / "mindmap.svg").write_text(to_svg(res["layout"]), encoding="utf-8")
    (out / "outline.md").write_text(
        to_markdown_outline(res["root"], references=res["references"],
                            knowledge_hits=res["knowledge_hits"]), encoding="utf-8")
    (out / "references.md").write_text(
        to_references_markdown(res["references"], KB.projects), encoding="utf-8")
    (out / "knowledge_hits.json").write_text(to_json(res["knowledge_hits"]), encoding="utf-8")
    report = {
        "source": res["meta"]["source"],
        "blocks": res["meta"]["blocks"],
        "params": res["params"],
        "metrics": res["layout"].metrics,
        "merge_log": res["merge_log"],
        "reference_count": len(res["references"]),
        "knowledge_hit_count": len(res["knowledge_hits"]),
    }
    (out / "metrics.json").write_text(to_json(report), encoding="utf-8")

    m = res["layout"].metrics
    print("MindWeaver 流水线完成")
    print(f"  输入文件 : {res['meta']['source']}（{res['meta']['blocks']} 个中间块）")
    print(f"  图型     : {m['shape']}")
    print(f"  节点/边  : {m['node_count']} / {m['edge_count']}")
    print(f"  重叠对数 : {m['overlap_pairs']}  交叉边: {m['crossing_edges']}")
    print(f"  重叠率   : {m['overlap_rate']}  画布利用率: {m['canvas_utilization']}")
    print(f"  参考链接 : {len(res['references'])} 条（引用覆盖率 {m['reference_coverage']}）")
    print(f"  知识点   : 关联 {len(res['knowledge_hits'])} 个节点（覆盖率 {m['knowledge_coverage']}）")
    print(f"  合并节点 : {len(res['merge_log'])}")
    print(f"  输出目录 : {out.resolve()}")


if __name__ == "__main__":
    main()
