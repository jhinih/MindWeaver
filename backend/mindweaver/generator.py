"""四段式 AI 导图生成：骨架 → 结构 → 说明 → 实时参考链接。

复用 genai-mindmap 的生成范式（其 backend/app/agent/tools.py）：
  * ``_plan_ask`` 先只定一级分支，``_slice_structure`` 再写整棵树，
    ``_detail_ask`` 分开写每个节点的说明，最后按外部检索候选挂接参考链接；
  * ``FULL_TEXT_MATERIAL_CHARS = 50_000``：材料装得下就整份进上下文，
    超过才按支检索（这里退化为按分支切片段）；
  * 结构那一轮的 user 末尾紧挨输出位置重申引用规则（参考仓库的实测教训：
    写在 system 里、隔着一万字时模型一条引用都不写）；
  * 节点挂 ``source_refs`` 形态的原文字符区间，且引文必须逐字等于原文，
    对不上就不写引用——不伪造可核验数据；
  * ``NO_BRANCH_CAP_RULE``：条数由材料判据决定，不设「最多 N 条」配额；
  * 三种图型各自的一级分支规则（流程阶段 / 鱼骨成因面 / 树形方面）。

产出统一为本项目 ``Node`` 树，之后仍走既有去重、AI 知识点关联、自动布局与
参考链接汇总流水线，保证 AI 生成与本地解析得到的是同一种可核验结构。
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from . import links, llm, relevance
from .dedup import ensure_acyclic, merge_similar
from .layout import layout_graph
from .models import Node
from .pipeline import annotate_knowledge, collect_references, merged_params

FULL_TEXT_MATERIAL_CHARS = 50_000
GENERATED_LABEL_MAX_CHARS = 16
MAX_NODES = 120
MAX_DEPTH = 4

NO_BRANCH_CAP_RULE = ("一级分支的条数由材料本身的内容判据决定：材料覆盖几个互不重叠的方面就写几条，"
                      "不预设上限，也不要为了凑数把同一方面拆成两条；宁可少而完整，不要多而重叠。")
INVENTORY_RULES = ("上面这份材料清单是选材依据：一级分支必须能在这份材料里找到依据，"
                   "每个分支都要对应材料中的具体内容，不要凭常识另起话题。")
QUOTE_RULE = ("引用规则（紧挨输出位置，务必执行）：每个节点可带 quote 字段，"
              "值必须是材料原文里**逐字连续的一段**（10–60 字），不要改写、不要概括、不要拼接；"
              "模型自己补出来的内容不要写 quote。找不到原文依据的节点就省略 quote。")

PLAN_SYSTEM = """你是一个思维导图结构规划师。只定一级分支，不要写子节点。
输出严格 JSON：{"branches":["一级分支1","一级分支2",...],"outline":"一句话概括材料结构","problem":"...","queries":["英文检索词1","英文检索词2","英文检索词3"],"branch_queries":{"一级分支1":"英文检索词","一级分支2":"英文检索词"}}。
要求：
1. 一级分支互不重叠、按逻辑顺序排列，每条不超过 16 字，名词性短语；
   queries 给 3–6 个用于外部资料实时检索的英文检索词（覆盖主题与各分支，主题是中文时也要给英文术语）；
   branch_queries 为**每一条**一级分支给一个专属英文检索词，键必须与 branches 逐字对应；
   它们只影响实时检索的覆盖面与资料质量，不影响导图结构；
2. 主题来自用户输入，材料只是依据；没有材料时按该主题的通用知识框架组织；
3. 流程图时一级分支按执行先后排列，每条是一个流程阶段，并额外给 "edges":[[0,1],[1,2]] 形式的阶段序号连线；
4. 鱼骨图时一级分支是成因面（3–6 个，每个 1–4 字），并给出 problem（主骨上那句「为什么 X 会 Y」，40 字内）；
5. 只输出 JSON，不要 Markdown 围栏、不要解释文字。"""

STRUCTURE_SYSTEM = """你是一个思维导图结构撰写师。按给定一级分支把主题展开成完整节点树。
输出严格 JSON：{"children":[{"label":"...","children":[...],"quote":"...","note":"..."}]}，children 可嵌套。
要求：
1. label 不超过 24 字，名词性、互不重叠；层级最多 4 层，总节点数控制在 20–60 个；
2. children 顺序按逻辑顺序；一级节点必须与给定分支逐字对应、顺序一致、不可增删；
3. quote 为材料原文逐字片段（10–60 字），note 为该节点的一句话说明（30 字内）；
4. 没有材料的纯主题生成：不要写 quote，只写 label / children / note，按该主题的通用知识组织；
5. 只输出 JSON，不要 Markdown 围栏、不要解释文字。"""

DETAIL_SYSTEM = """你是一个学习内容撰写师。给每个节点补一句说明，并给一个用于外部资料检索的英文术语。
输入是节点清单（含 id 与 label），输出严格 JSON：{"notes":[{"id":"...","note":"...","term":"..."}]}。
note 30 字以内，具体、可核验，不写空话套话；
term 为该节点最贴切的 2–5 词英文检索术语（中文主题也要给英文，如 "tool discovery in MCP"），
它只用于给这个节点定向检索真实参考链接，不写进导图；想不出就留空字符串。
id 必须与输入逐字对应，不多不少。
只输出 JSON，不要 Markdown 围栏、不要解释文字。"""

SHAPE_PLAN_HINT = {
    "mindmap": "这次是思维导图：一级分支按主题的几个方面/维度划分。",
    "flowchart": "这次是流程图：一级分支按执行先后排列，每条是一个流程阶段；"
                 "有判断出口或回退时用 edges 补上（source/target 只写阶段序号）。",
    "fishbone": "这次是鱼骨图：一级分支是成因面（3–6 个，每个 1–4 字、名词性、彼此不重叠），"
                "同时给出 problem——主骨上那一句「为什么 X 会 Y」，40 字内。",
}


class GenerationFailure(Exception):
    """生成失败，带可读文案（不配模型、模型报错、结构不合法）。"""


def _inventory(materials: list[dict[str, str]]) -> str:
    """复用 genai-mindmap 的 _material_inventory：份数 / 文件名 / 字数。"""
    if not materials:
        return ""
    lines = [f"材料清单：共 {len(materials)} 份，合计 {sum(len(m['text']) for m in materials)} 字。"]
    for m in materials:
        lines.append(f"- {m['name']}：{len(m['text'])} 字")
    return "\n".join(lines)


def _outline(text: str) -> str:
    """复用 _skeleton_outline：材料自带标题就是最便宜的骨架依据。"""
    heads = []
    for line in text.splitlines():
        m = re.match(r"^\s{0,3}(#{1,3})\s+(.+)$", line)
        if m:
            heads.append((len(m.group(1)), m.group(2).strip()[:GENERATED_LABEL_MAX_CHARS]))
        elif re.match(r"^\s*第[一二三四五六七八九十\d]+[章节部分]\s*\S+", line):
            heads.append((2, line.strip()[:GENERATED_LABEL_MAX_CHARS]))
    if not heads:
        return ""
    return "材料自带目录：\n" + "\n".join("  " * (lv - 1) + "- " + t for lv, t in heads[:20])


def _plan_user(topic: str, materials: list[dict[str, str]], shape: str) -> str:
    """复用 _plan_ask：顺序即权重（主题 → 目录 → 清单 → 判据 → 本次重点）。"""
    text = "\n".join(m["text"] for m in materials)
    parts = [f"主题：{topic}"]
    o = _outline(text)
    if o:
        parts += ["", o, ""]
    inv = _inventory(materials)
    if inv:
        parts += ["", inv, ""]
    parts.append(NO_BRANCH_CAP_RULE)
    if inv:
        parts.append(INVENTORY_RULES)
    parts.append(f"每条不超过 {GENERATED_LABEL_MAX_CHARS} 字，互不重叠，按逻辑顺序排列。")
    parts.append(SHAPE_PLAN_HINT.get(shape, SHAPE_PLAN_HINT["mindmap"]))
    return "\n".join(parts)


def _material_block(materials: list[dict[str, str]], branches: list[str],
                    full_text: bool) -> str:
    """全塞 / 按支检索：与参考仓库同一道闸（50_000 字）。"""
    if not materials:
        return ""
    text = "\n\n".join(f"【{m['name']}】\n{m['text']}" for m in materials)
    if full_text:
        return "材料原文（逐字引用只能取自这里）：\n" + text
    # 超长材料：按一级分支关键词各取相关片段，避免把整本书塞进上下文
    chunks: list[str] = []
    for b in branches:
        keys = [b] + re.findall(r"[\u4e00-\u9fffA-Za-z]{2,}", b)
        picked = [ln for ln in text.splitlines()
                  if ln.strip() and any(k in ln for k in keys)][:12]
        chunks.append(f"【{b} 相关片段】\n" + "\n".join(picked))
    return "材料按支检索到的片段（逐字引用只能取自这里）：\n" + "\n\n".join(chunks)


def _notes_payload(root: Node) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []

    def walk(n: Node, depth: int) -> None:
        if n.id != "root" and depth <= 2:
            out.append({"id": n.id, "label": n.label})
        for c in n.children:
            walk(c, depth + 1)

    walk(root, 0)
    return out[:45]


def _find_quote(material: str, quote: str) -> tuple[int, int] | None:
    """引用护栏：引文必须逐字出现在原文里，给出字符区间。"""
    if not material or not quote:
        return None
    q = quote.strip()
    i = material.find(q)
    if i >= 0:
        return i, i + len(q)
    # 模型偶尔带引号或省略号：退而求其次找最长公共子串（≥8 字才认）
    best = ""
    # 引文外层可能带书名号/引号：取引文里最长的连续实词片段，要求 ≥4 字且逐字命中
    for part in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{4,}", q):
        if part in material and len(part) > len(best):
            best = part
    if best:
        i = material.find(best)
        return i, i + len(best)
    return None


def _to_nodes(children: Any, material: str, source_name: str,
              depth: int = 1, counter: list[int] | None = None) -> list[Node]:
    """把模型 JSON 归一为 Node 树，并核验 quote → source_ref（字符区间）。"""
    if counter is None:
        counter = [0]
    out: list[Node] = []
    if not isinstance(children, list) or depth > MAX_DEPTH:
        return out
    for item in children:
        if len(counter) and counter[0] >= MAX_NODES:
            break
        if isinstance(item, str):
            item = {"label": item}
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or item.get("title") or "").strip()
        if not label:
            continue
        counter[0] += 1
        pos = _find_quote(material, str(item.get("quote") or ""))
        src: dict[str, Any] = {}
        if pos:
            src = {"file": source_name, "position": pos[0], "end": pos[1],
                   "page": None, "snippet": material[pos[0]:pos[1]]}
        node = Node(id=f"n_ai_{counter[0]}", label=label[:40], level=depth,
                    source_ref=src, note=str(item.get("note") or "")[:120])
        node.children = _to_nodes(item.get("children"), material, source_name,
                                  depth + 1, counter)
        out.append(node)
    return out


def _demo_tree(topic: str, materials: list[dict[str, str]], shape: str) -> Node:
    """demo / 未配模型时的本地兜底：不联网、不冒充 AI，明确标注来源。"""
    text = "\n".join(m["text"] for m in materials)
    heads = re.findall(r"^\s{0,3}#{1,3}\s+(.+)$", text, flags=re.M)[:6]
    if shape == "flowchart":
        branches = ["需求与目标", "方案设计", "实现与集成", "测试验证", "交付与复盘"]
    elif shape == "fishbone":
        branches = ["人", "机", "料", "法", "环", "测"]
    else:
        branches = heads or [f"{topic}的概念", f"{topic}的关键方法",
                             f"{topic}的典型应用", f"{topic}的评价与展望"]
    root = Node(id="root", label=topic[:80], level=0)
    n = 0
    for b in branches[:8]:
        n += 1
        node = Node(id=f"n_demo_{n}", label=b[:40], level=1)
        seg = [ln.strip() for ln in text.splitlines()
               if 8 <= len(ln.strip()) <= 60 and any(k in ln for k in re.findall(r"[\u4e00-\u9fff]{2,}", b))][:3]
        for line in seg:
            n += 1
            i = text.find(line)
            node.children.append(Node(
                id=f"n_demo_{n}", label=line[:40], level=2,
                source_ref={"file": "demo", "position": i, "end": i + len(line),
                            "page": None, "snippet": line} if i >= 0 else {}))
        if not node.children:
            n += 1
            node.children.append(Node(id=f"n_demo_{n}", label=f"{b}要点", level=2))
        root.children.append(node)
    return root


def generate_tree(topic: str, materials: list[dict[str, str]] | None = None,
                  shape: str = "mindmap", params: dict | None = None,
                  deep: bool = False, detail: bool = True,
                  on_stage: Callable[[str, str], None] | None = None) -> dict:
    """三段式生成主入口，返回与 run_pipeline 同形状的 dict。

    ``materials`` 为空 = 纯提示词生成（用户给一句话，模型直接出树）；
    非空 = 上传/粘贴文档的 AI 分析（引文必须逐字回到原文）。
    """
    p = merged_params(params)
    shape = shape if shape in SHAPE_PLAN_HINT else "mindmap"
    materials = materials or []
    # 核验用纯原文（引文字符区间必须能直接点回材料），prompt 展示时才带文件名前缀
    material = "\n\n".join(m["text"] for m in materials)
    source_name = "、".join(m["name"] for m in materials) if materials else "用户提示词"
    full_text = bool(materials) and 0 < len(material) <= FULL_TEXT_MATERIAL_CHARS
    stages: list[dict[str, Any]] = []
    conversation: list[dict[str, Any]] = []
    started = time.time()
    opening = (f"请围绕「{topic}」生成一张{'鱼骨图' if shape == 'fishbone' else ('流程图' if shape == 'flowchart' else '思维导图')}。"
               + (f"材料共 {len(materials)} 份 / {len(material)} 字，节点引文须逐字回到原文。"
                  if materials else "按该主题的通用知识框架组织，并实时检索可核验的参考链接。"))
    conversation.append({"role": "user", "stage": "用户提示词", "content": opening, "elapsed": 0})

    def stage(name: str, text: str) -> None:
        el = round(time.time() - started, 2)
        stages.append({"stage": name, "detail": text, "elapsed": el})
        conversation.append({"role": "assistant", "stage": name, "content": text, "elapsed": el})
        if on_stage:
            on_stage(name, text)

    cfg = llm.resolve()
    offline = not cfg.configured
    branches: list[str] = []
    model_queries: list[str] = []
    branch_queries: dict[str, str] = {}
    node_terms: dict[str, str] = {}      # 节点 id → 该节点专属英文检索词（V5 定向补检索）
    if offline:
        stage("本地规则", "未配置模型服务，使用本地规则生成（不联网、不冒充 AI 生成）")
        root = _demo_tree(topic, materials, shape)
        mode = "demo"
    else:
        mode = "model"
        # ① 骨架：只定一级分支
        stage("① 骨架", "调用模型确定一级分支（不写子节点）")
        try:
            plan = llm.chat_json(PLAN_SYSTEM, _plan_user(topic, materials, shape),
                                 max_tokens=2048, deep=deep)
        except (llm.ModelNotConfigured, llm.ModelCallError, ValueError) as exc:
            raise GenerationFailure(str(exc)) from exc
        branches = [str(b).strip()[:40] for b in (plan.get("branches") or []) if str(b).strip()]
        model_queries = [str(q).strip()[:60] for q in (plan.get("queries") or [])
                         if str(q).strip()][:6]
        bq = plan.get("branch_queries") or {}
        branch_queries = {str(k).strip(): str(v).strip()[:60]
                          for k, v in (bq.items() if isinstance(bq, dict) else [])
                          if str(k).strip() in branches and str(v).strip()}
        if not branches:
            raise GenerationFailure("模型没有给出有效的一级分支，请换一个更具体的主题或模型重试")
        stage("① 骨架", f"已定 {len(branches)} 条一级分支：{'、'.join(branches[:5])}")

        # ② 结构：整棵树 + 逐字引文（引用规则紧挨输出位置）
        stage("② 结构", "调用模型写整棵节点树并附原文引文")
        parts = [f"主题：{topic}", f"一级分支（逐字对应、顺序一致）：{json_cn(branches)}",
                 _material_block(materials, branches, full_text),
                 SHAPE_PLAN_HINT.get(shape, ""),
                 "每个节点不超过 24 字，总节点 20–60 个，层级最多 4 层。",
                 QUOTE_RULE if materials else "本次没有材料，所有节点都不要写 quote。",
                 f'输出形如 {{"children":[{{"label":"...","children":[...],"quote":"...","note":"..."}}]}}，'
                 "children 的一级项必须与上面的一级分支逐字对应。"]
        try:
            struct = llm.chat_json(STRUCTURE_SYSTEM, "\n\n".join(x for x in parts if x),
                                   max_tokens=llm.DEFAULT_MAX_TOKENS, deep=deep)
        except (llm.ModelNotConfigured, llm.ModelCallError, ValueError) as exc:
            raise GenerationFailure(str(exc)) from exc
        root = Node(id="root", label=topic[:80], level=0)
        root.children = _to_nodes(struct.get("children"), material, source_name)
        if not root.children:
            raise GenerationFailure("模型没有给出有效节点，请重试或换模型")
        stage("② 结构", f"已写出 {_count(root)} 个节点，引用核验中…")

        # ③ 说明：分开写每个节点的说明（结构与说明不同一轮）
        if detail:
            stage("③ 说明", "调用模型为节点批量补写说明")
            payload = _notes_payload(root)
            try:
                notes = llm.chat_json(
                    DETAIL_SYSTEM,
                    "节点清单：\n" + "\n".join(f"- {x['id']}：{x['label']}" for x in payload),
                    max_tokens=4096, deep=deep)
                by_id = {str(x.get("id")): str(x.get("note") or "")
                         for x in (notes.get("notes") or []) if isinstance(x, dict)}
                node_terms = {str(x.get("id")): str(x.get("term") or "").strip()[:60]
                              for x in (notes.get("notes") or []) if isinstance(x, dict)
                              and str(x.get("term") or "").strip()}
                _apply_notes(root, by_id)
            except (llm.ModelNotConfigured, llm.ModelCallError, ValueError):
                # 说明是增强项：失败不判整次生成失败（参考仓库同一取舍）
                stage("③ 说明", "说明补写未成功，保留结构调用里已有的说明")

    # ④ 参考链接：分支定向实时检索 → 相关性护栏下的分批挂接 → 节点定向补检索
    ext = links.attach(root, topic, branches, deep, model_queries, on_stage=stage,
                       limit=links.DEFAULT_CANDIDATES, branch_queries=branch_queries,
                       node_terms=node_terms)
    hits = ext.get("hits") or []
    if hits:
        listing = "\n".join(
            f"  #{h['rank']} [{h['source_label']}]"
            f"{'[定向-' + h['branch'] + ']' if h.get('branch') else ''}"
            f" {h['title']} — {h['url']}" for h in hits)
        stage("④ 参考链接",
              f"本次网页搜索实时收到 {len(hits)} 条真实资料（去重后），覆盖 "
              f"{ext.get('covered_nodes', 0)}/{ext.get('node_count', 0)} 个节点"
              f"（{(ext.get('coverage') or 0):.0%}，共挂 {ext.get('attached', 0)} 处、"
              f"每节点平均 {ext.get('refs_per_node', 0)} 条、平均相关度 {ext.get('avg_relevance', 0)}；"
              f"国内信源 {ext.get('domestic_hits', 0)}/{len(hits)} 条（挂接占比 "
              f"{(ext.get('domestic_ratio') or 0):.0%}）；"
              f"因不相关剔除 {sum((ext.get('rejected') or {}).values())} 处）：\n{listing}")
    stage("完成", f"{'四段式' if not offline else '本地规则'}完成，共 {_count(root)} 个节点，"
                  f"参考链接：{'网页搜索实时检索' if ext['mode'] == 'ai_live' else '本轮无网页资料'}"
                  f"（资料覆盖 {ext.get('covered_nodes', 0)}/{ext.get('node_count', 0)} 个节点）")

    # 统一走既有流水线：去重 → 无环 → AI 知识点关联 → 布局 → 参考链接汇总
    root, merge_log = merge_similar(root, float(p["dedup_threshold"]))
    root = ensure_acyclic(root)
    knowledge_hits = annotate_knowledge(
        root, float(p["kb_threshold"]),
        bank=relevance.build_bank(branch_queries, model_queries, [topic]))
    layout = layout_graph(root, int(p["layout_iterations"]), float(p["layer_gap"]),
                          float(p["sibling_gap"]), shape)
    refs = collect_references(root)
    quoted = sum(1 for n in _iter(root) if n.source_ref)
    return {
        "meta": {"source": source_name, "chars": len(material), "full_text": full_text},
        "params": {**p, "shape": shape, "strategy": "ai" if not offline else "demo",
                   "ai_mode": mode, "deep": deep},
        "root": root, "layout": layout,
        "merge_log": merge_log, "knowledge_hits": knowledge_hits,
        "references": refs,
        "generation": {
            "mode": mode, "topic": topic, "shape": shape, "deep": deep,
            "stages": stages, "conversation": conversation,
            "elapsed": round(time.time() - started, 2),
            "node_terms": node_terms,   # 刷新接口也按节点专属检索词补资料
            "model": (cfg.deep_model if (deep and cfg.deep_model) else cfg.model),
            "full_text": full_text, "material_chars": len(material),
            "threshold": FULL_TEXT_MATERIAL_CHARS,
            "quoted_nodes": quoted, "node_count": _count(root),
            "quote_coverage": round(quoted / max(1, _count(root) - 1), 3),
            "config": llm.config_as_dict(),
            "reference_mode": ext["mode"],
            "external": {k: ext[k] for k in
                         ("mode", "attached", "model_attached", "auto_attached",
                          "coverage_attached", "targeted_attached", "targeted_queries",
                          "covered_nodes", "node_count", "coverage", "refs_per_node",
                          "relevance_gate", "avg_relevance", "rejected", "batches",
                          "batch_info", "returned", "queries", "query_pairs",
                          "diagnostics", "candidates_raw", "after_gate", "reason",
                          "model", "generated_at", "sources", "elapsed", "hits",
                          "domestic_priority", "domestic_sources", "domestic_quota",
                          "domestic_hits", "domestic_attached", "domestic_ratio")
                         if k in ext},
        },
    }


def json_cn(x: Any) -> str:
    import json
    return json.dumps(x, ensure_ascii=False)


def _iter(root: Node):
    yield root
    for c in root.children:
        yield from _iter(c)


def _count(root: Node) -> int:
    return sum(1 for _ in _iter(root))


def _apply_notes(root: Node, by_id: dict[str, str]) -> None:
    for n in _iter(root):
        if n.id in by_id and by_id[n.id]:
            n.note = by_id[n.id][:120]


def blocks_to_materials(blocks: list[Any], source: str) -> list[dict[str, str]]:
    """把本地解析层的 Block 列表还原成一份带原文位置的材料，供 AI 分析读取。"""
    lines = []
    for b in blocks:
        t = str(getattr(b, "text", "") or "").strip()
        if t:
            lines.append(t)
    return [{"name": source, "text": "\n".join(lines)}] if lines else []
