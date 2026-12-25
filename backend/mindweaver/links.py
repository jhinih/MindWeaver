"""网页搜索参考链接：分支定向检索 → 相关性护栏 → 分批模型挂接 → 节点定向补检索。

与 genai-mindmap 的链路同构（网页搜索命中作为证据交给模型、模型写节点级引用），
但把「模型自己写 URL」这条路封死：候选由 ``external.py`` 的**网页搜索源**
（国内优先：360 搜索 / 必应中国 / DeepSeek Web Search；境外补充：Bing 国际版）
与学术源实时返回，模型输出里只能出现候选的 ``rank`` 编号；任何越界编号、
未知节点 id、重复挂接都在服务端剔除。
因此参考链接是**生成时网页搜索实时产出的真实网页**，不是静态清单，
也不可能是模型凭记忆编出来的地址。

知识库是**另一套独立逻辑**：本模块永不从 ``KB`` 读取参考链接；反过来，
这里搜到的网页资料由用户在「网页搜索」页选择性「转化为知识库」收藏。

V4 覆盖策略（解决「参考资料太少、太多节点没有资料」）：
  * 骨架阶段为每个一级分支给出英文检索词，检索按分支定向并发，候选带 branch 归属；
  * 候选池从 8 扩到 40，模型按「一级分支子树」分批挂接，节点清单不再截断；
  * 覆盖阶段把资料不足的节点补到 2 条，同一条资料最多复用 6 个节点。

V5 相关性护栏（解决「一点关系也没有干嘛放进去」）：
  * 所有挂接统一过 ``relevance.judge``：词面 / 跨语言英文术语 / 分支定向 / 节点定向 /
    模型理由，零证据或低于门槛一律剔除，并把相关度与匹配依据写进引用元数据；
  * 分支定向资料只能落本分支，节点定向补检索的资料只能落该节点；
  * 覆盖兜底不再从全池硬凑：先拿通过门槛的已有候选，不够就**用节点自己的英文
    检索词实时补检索**，让新资料天生对应这个节点；
  * 返回 ``rejected`` / ``avg_relevance`` / ``targeted_*``，界面能解释为什么少挂、为什么相关。

V7 国内信源优先（``信源采用国内的优先``）：
  * 国内网页源（360 / 必应中国 / DeepSeek）每个检索方向都发，境外源轮换降频；
  * 候选打分与配额给国内站点加权、优先占位（``DOMESTIC_QUOTA``），
    节点定向补检索同样优先国内源；
  * 挂接引用带 ``region`` / ``domestic``，返回国内资料数、国内挂接占比。
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Callable

from . import external, llm, relevance
from .models import Node

DEFAULT_CANDIDATES = 40
PER_QUERY = 10                 # 每个检索方向保留的候选数
PER_NODE = 3                   # 单节点最多资料数
TARGET_PER_NODE = 2             # 覆盖目标：每个节点尽量 2 条「相关」资料
MAX_PER_HIT = 6                 # 一条资料最多被多少个节点复用（防一篇摊满整图）
MAX_BATCH_NODES = 36
MAX_BATCH_CANDIDATES = 14
BATCH_WORKERS = 3
QUERY_WORKERS = 3
MAX_QUERIES = 14
PER_BRANCH_CANDIDATES = 5       # 每个一级分支至少保留的定向资料条数
WEB_QUOTA = 28                  # 网页搜索命中优先占位（参考资料来自网页搜索）
DOMESTIC_QUOTA = 24             # 其中先给国内信源的名额（40 条候选里的前 24 席）
MAX_TARGETED_NODES = 40         # 最多为多少个缺资料节点做定向补检索
TARGETED_WORKERS = 6
TARGETED_PER_NODE = 4           # 每个节点定向补检索取回的候选数
MIN_RELEVANCE = 1.0             # 自动补挂 / 覆盖兜底 / 定向补检索的门槛
MIN_MODEL_RELEVANCE = 0.5       # 模型判定挂接的最低证据门槛（语义判断可略宽）

LINK_SYSTEM = """你是一个学习资料挂接助手：把「网页搜索实时检索到的真实网页」挂到本批导图节点上。
输入包含本批节点清单（id / label，root 是中心主题）与候选资料清单（rank / title / source / url / snippet，带 [定向-B] 标记表示它是为分支 B 专门检索的）。
输出严格 JSON：{"links":[{"id":"节点id","rank":候选编号,"reason":"20字内理由"}]}
硬性约束：
1. rank 必须是本批候选清单里出现过的整数编号，id 必须是本批节点清单里出现过的 id；
2. 绝对不要自己写 url、不要新增候选之外的资料、不要改标题；
3. 每条挂接必须与节点主题真正相关，reason 必须能说清「这条资料的标题/摘要里哪个词支持这个节点」；
   带 [定向-B] 的资料只能挂到 B 分支的节点；综述型、总览型资料可以挂到 root；
   **看不出关系的就不要挂，宁缺毋滥**，服务端会复核相关性并剔除无证据的挂接；
4. 每个节点尽量给 2-3 条资料、最多 3 条；同一条资料可以挂到多个真正相关的节点；
5. 只输出 JSON，不要 Markdown 围栏、不要解释文字。"""


def _iter(root: Node):
    yield root
    for c in root.children:
        yield from _iter(c)


def _node_payload(root: Node) -> list[dict]:
    """含中心主题 root：综述/总览型资料也应能挂到导图入口节点上。"""
    return [{"id": n.id, "label": n.label} for n in _iter(root)]


def _branch_map(root: Node) -> dict[str, str]:
    """每个节点归属的一级分支（root 为空），用于定向资料优先落到本分支。"""
    out: dict[str, str] = {}

    def walk(n: Node, branch: str) -> None:
        out[n.id] = branch
        for c in n.children:
            walk(c, branch or c.label)

    walk(root, "")
    return out


def _build_queries(topic: str, branches: list[str] | None,
                   model_queries: list[str] | None,
                   branch_queries: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """主查询 + 每个一级分支的专属英文检索词 + 通用英文方向。"""
    pairs: list[tuple[str, str]] = []

    def add(q: str, b: str = "") -> None:
        q = str(q or "").strip()[:80]
        if q and q not in [x[0] for x in pairs]:
            pairs.append((q, b))

    add(topic)
    # 分支定向词优先占位：通用方向再多也不能把某个分支的专属资料挤出候选池
    for b in branches or []:
        q = (branch_queries or {}).get(b) or ""
        if q:
            add(q, b)
    for q in model_queries or []:
        add(q)
    if len(pairs) < 3:
        for b in branches or []:
            add(b, b)      # 没有英文词时用中文分支名兜底（OpenAlex/Crossref 偶尔可命中）
    return pairs[:MAX_QUERIES]


def search_candidates(topic: str, branches: list[str] | None = None,
                      model_queries: list[str] | None = None,
                      limit: int = DEFAULT_CANDIDATES,
                      on_stage: Callable[[str, str], None] | None = None,
                      branch_queries: dict[str, str] | None = None) -> dict:
    """多方向并发实时检索，合并去重后重新编号（rank 即模型唯一可引用的编号）。

    候选额外带 ``query`` / ``branch``：标记它是哪个检索方向、为哪个分支定向检索的，
    挂接时据此把分支专属资料优先落到对应子树（质量），也不再把候选砍到 8 条（数量）。
    """
    pairs = _build_queries(topic, branches, model_queries, branch_queries)
    if on_stage:
        on_stage("④ 参考链接",
                 f"按 {len(pairs)} 个方向（含分支定向）× {len(external.SOURCES)} 个源"
                 f"（含 {len(external.WEB_SOURCES)} 个网页搜索，其中国内源 "
                 f"{len(external.DOMESTIC_SOURCES)} 个优先）并发实时检索…")
    per = max(4, min(PER_QUERY, limit))
    t0 = time.time()

    def run_one(idx: int):
        p = pairs[idx]
        # 国内网页搜索源每次都发（信源国内优先）；境外 Bing / GitHub / arXiv
        # 轮换降频，只作补充，避免限流拖慢整轮，也不让境外站点挤满候选池。
        names = [s for s in external.SOURCES
                 if s in external.DOMESTIC_SOURCES
                 or not (s in ("github", "arxiv", "bing") and idx % 2 == 1)]
        return p, external.search(p[0], limit=per, sources=names)

    with ThreadPoolExecutor(max_workers=min(QUERY_WORKERS, len(pairs) or 1)) as pool:
        results = list(pool.map(run_one, range(len(pairs))))
    merged: list[dict] = []
    seen: set[str] = set()
    diagnostics: list[dict] = []
    for pair, r in results:
        for h in r["hits"]:
            key = h["url"].rstrip("/").lower()
            if key not in seen:
                seen.add(key)
                d = dict(h)
                d["query"] = pair[0]
                d["branch"] = pair[1]
                merged.append(d)
        diagnostics.extend({**d, "query": pair[0], "branch": pair[1]}
                           for d in r["diagnostics"])
    # 统一重打分：主题词面相关度 + 分支定向 / 网页搜索轻微加权 + 国内信源加权
    for h in merged:
        h["score"] = round(external.score_hit(h, topic)
                           + (0.6 if h["branch"] else 0.0)
                           + (0.4 if h.get("kind") == "web" else 0.0)
                           + external.domestic_bonus(h, topic), 3)
    merged.sort(key=lambda h: -float(h.get("score") or 0))
    branch_order: list[str] = []
    for _, b in pairs:
        if b and b not in branch_order:
            branch_order.append(b)
    picked: list[dict] = []
    seen_pick: set[str] = set()

    def take(candidates: list[dict], cap: int) -> int:
        n = 0
        for h in candidates:
            if n >= cap or len(picked) >= limit:
                break
            if h["url"] not in seen_pick:
                picked.append(h)
                seen_pick.add(h["url"])
                n += 1
        return n

    # ① 国内信源优先占位：网页搜索本来就是参考资料的来源，国内站点再优先一档；
    #    带分支定向的国内网页结果排最前，保证每个方向都有可挂的国内真实网页。
    web = [h for h in merged if h.get("kind") == "web"]
    domestic = [h for h in web if h.get("domestic")]
    take([h for h in domestic if h.get("branch")], DOMESTIC_QUOTA)
    take(domestic, DOMESTIC_QUOTA - sum(1 for h in picked if h.get("domestic")))
    # ② 其余网页结果补到网页总配额（境外网页只作补充）
    take([h for h in web if h.get("branch")],
         WEB_QUOTA - sum(1 for h in picked if h.get("kind") == "web"))
    take(web, WEB_QUOTA - sum(1 for h in picked if h.get("kind") == "web"))
    # ③ 分支配额：每个一级分支至少留 5 条定向资料（国内网页 > 其他网页 > 学术），
    #    避免某几个通用方向的论文把名额占满、多数分支没有自己的资料。
    for b in branch_order:
        own = [h for h in merged if h["branch"] == b and h.get("domestic")
               and h.get("kind") == "web"]
        web_rest = [h for h in merged if h["branch"] == b
                    and h.get("kind") == "web" and not h.get("domestic")]
        rest = [h for h in merged if h["branch"] == b and h.get("kind") != "web"]
        take(own + web_rest + rest, PER_BRANCH_CANDIDATES)
    # ④ 剩余名额给全局高分
    take(merged, limit)
    hits = picked[:limit]
    for i, h in enumerate(hits, 1):
        h["rank"] = i
    return {"hits": hits, "queries": [p[0] for p in pairs],
            "query_pairs": [{"query": p[0], "branch": p[1]} for p in pairs],
            "diagnostics": diagnostics,
            "candidates_raw": sum(r["candidates_raw"] for _, r in results),
            "after_gate": sum(r["after_gate"] for _, r in results),
            "sources": external.SOURCES,
            "domestic_priority": True, "domestic_sources": list(external.DOMESTIC_SOURCES),
            "domestic_quota": DOMESTIC_QUOTA,
            "domestic_hits": sum(1 for h in hits if h.get("domestic")),
            "domestic_ratio": round(sum(1 for h in hits if h.get("domestic")) / len(hits), 3)
                              if hits else 0.0,
            "elapsed": round(time.time() - t0, 2)}


def _candidate_block(hits: list[dict]) -> str:
    return "\n".join(
        f"- rank {h['rank']}｜{h['source_label']}｜"
        f"{'[定向-' + h['branch'] + ']' if h.get('branch') else '[主题总览]'}"
        f"{h['title']}｜{h['url']}｜{(h.get('snippet') or '')[:160]}" for h in hits)


def _batches(root: Node, cap: int = MAX_BATCH_NODES) -> list[tuple[str, list[Node]]]:
    """按一级分支子树分批：模型一次只看 30 来个节点 + 对应的定向候选。"""
    groups: list[tuple[str, list[Node]]] = []
    for c in root.children:
        nodes = list(_iter(c))
        for i in range(0, len(nodes), cap):
            groups.append((c.label, nodes[i:i + cap]))
    if not groups:
        groups = [("", list(_iter(root)))]
    # 中心主题跟第一批一起给模型，综述/总览资料才有明确归属
    first_nodes = groups[0][1]
    if root not in first_nodes:
        groups[0] = (groups[0][0], [root, *first_nodes])
    return groups


def _batch_hits(hits: list[dict], branch: str) -> list[dict]:
    """本分支定向候选优先，其次主题总览候选，再补本分支其余定向候选。

    其它分支的定向候选不进本批：模型即使给了编号，服务端也会按相关性护栏剔除，
    干脆不污染模型输入。
    """
    own = [h for h in hits if h.get("branch") == branch][:8]
    used = {h["url"] for h in own}
    glob = [h for h in hits if not h.get("branch") and h["url"] not in used][:4]
    used |= {h["url"] for h in glob}
    rest = [h for h in hits if h["url"] not in used
            and (not h.get("branch") or h["branch"] == branch)]
    return (own + glob + rest)[:MAX_BATCH_CANDIDATES]


def _batch_user(topic: str, branch: str, nodes: list[Node], hits: list[dict]) -> str:
    return ("主题：" + topic +
            (f"\n本批节点所属一级分支：{branch}（带 [定向-{branch}] 的资料是专为它检索的）"
             if branch else "\n本批为总览批次") +
            "\n\n节点清单：\n" +
            "\n".join(f"- {n.id}：{n.label}" for n in nodes) +
            "\n\n候选资料（rank 是唯一可引用的编号，不要自己写 url）：\n" +
            _candidate_block(hits))


def _node_score(h: dict, n: Node, bmap: dict[str, str], topic: str) -> float:
    """保留的兼容接口：节点标签 + 所属分支 + 主题一起打分，分支定向资料额外加权。"""
    s, _ = relevance.judge(h, n.label, bmap.get(n.id, ""), topic,
                           node_id=n.id, is_root=n.id == "root")
    return s


def attach(root: Node, topic: str, branches: list[str] | None = None,
           deep: bool = False, model_queries: list[str] | None = None,
           on_stage: Callable[[str, str], None] | None = None,
           limit: int = DEFAULT_CANDIDATES,
           branch_queries: dict[str, str] | None = None,
           node_terms: dict[str, str] | None = None) -> dict:
    """实时检索 → 相关性护栏下的分批模型挂接 → 节点定向补检索；失败明确降级。"""
    cfg = llm.resolve()
    if not cfg.configured:
        return {"mode": "unavailable", "reason": "未配置模型服务，本轮不做网页搜索；知识库是另一套逻辑，不会用来凑参考链接",
                "attached": 0, "hits": [], "queries": [], "diagnostics": []}
    cand = search_candidates(topic, branches, model_queries, limit, on_stage, branch_queries)
    hits = list(cand["hits"])
    if not hits:
        return {"mode": "unavailable", "reason": "本轮网页搜索没有可用命中，本图暂无参考链接（可换个检索词重试）",
                "attached": 0, **cand}
    nodes = list(_iter(root))
    bmap = _branch_map(root)
    by_id = {n.id: n for n in nodes}
    by_rank = {int(h["rank"]): h for h in hits}
    node_terms = node_terms or {}
    bank = relevance.build_bank(branch_queries, model_queries, cand.get("queries"),
                                extra={b: q for b, q in node_terms.items()})
    # 挂接总容量按节点数放开：以前固定 200 会在百节点图上截断覆盖兜底
    max_attach = min(400, max(60, len(nodes) * PER_NODE))
    if on_stage:
        on_stage("④ 参考链接", f"实时收到 {len(hits)} 条真实资料，按 {len(root.children) or 1} 个分支分批交给模型挂接…")
    groups = _batches(root)
    model = (cfg.deep_model if (deep and cfg.deep_model) else cfg.model)

    def judge(h: dict, n: Node) -> tuple[float, str]:
        return relevance.judge(h, n.label, bmap.get(n.id, ""), topic, bank,
                               node_terms.get(n.id, ""), n.id, n.id == "root")

    def ask(group: tuple[str, list[Node]]):
        branch, batch_nodes = group
        batch_hits = _batch_hits(hits, branch)
        try:
            out = llm.chat_json(LINK_SYSTEM, _batch_user(topic, branch, batch_nodes, batch_hits),
                                max_tokens=3072, deep=deep)
            links_out = (out.get("links") or []) if isinstance(out, dict) else []
        except (llm.ModelNotConfigured, llm.ModelCallError, ValueError):
            return branch, [], "error"
        allowed = {n.id for n in batch_nodes}
        ranks = {int(h["rank"]) for h in batch_hits}
        clean = [x for x in links_out if isinstance(x, dict)
                 and str(x.get("id") or "") in allowed
                 and isinstance(x.get("rank"), (int, str))
                 and str(x.get("rank")).lstrip("-").isdigit()
                 and int(x["rank"]) in ranks]
        return branch, clean, "ok"

    with ThreadPoolExecutor(max_workers=min(BATCH_WORKERS, len(groups))) as pool:
        asked = list(pool.map(ask, groups))
    batch_info = [{"branch": b, "status": st, "suggested": len(items)}
                  for b, items, st in asked]

    added: set[tuple[str, str]] = set()
    per_node: dict[str, int] = {}
    per_hit: dict[str, int] = {}
    attached = 0
    domestic_attached = 0
    relevance_sum = 0.0
    rejected: dict[str, int] = {"无相关证据": 0, "相关度不足": 0}
    stamp = datetime.now().isoformat(timespec="seconds")

    def put(node: Node, h: dict, reason: str, gate: float = MIN_RELEVANCE) -> bool:
        nonlocal attached, domestic_attached, relevance_sum
        if (attached >= max_attach or per_node.get(node.id, 0) >= PER_NODE
                or per_hit.get(h["url"], 0) >= MAX_PER_HIT):
            return False
        key = (node.id, h["url"])
        if key in added or h["url"] in {r.get("url") for r in node.refs}:
            return False
        score, match = judge(h, node)
        if score <= 0:
            rejected["无相关证据"] += 1
            return False
        if score < gate:
            rejected["相关度不足"] += 1
            return False
        added.add(key)
        per_node[node.id] = per_node.get(node.id, 0) + 1
        per_hit[h["url"]] = per_hit.get(h["url"], 0) + 1
        node.refs.append({
            "title": h["title"], "url": h["url"], "type": h["type"],
            "origin": "web_search", "source": h["source"],
            "channel": "web_search" if h.get("kind") == "web" else "academic_search",
            "search_engine": h.get("search_engine", ""),
            "site_name": h.get("site_name", ""),
            "source_label": h["source_label"], "model": model,
            "domestic": bool(h.get("domestic")),
            "region": h.get("region", "domestic" if h.get("domestic") else "overseas"),
            "generated_at": stamp, "reason": reason[:60],
            "score": h.get("score", 0), "relevance": score, "match": match,
            "branch": h.get("branch", ""), "query": h.get("query", ""),
        })
        attached += 1
        if h.get("domestic"):
            domestic_attached += 1
        relevance_sum += score
        return True

    # ① 模型判定挂接：语义判断可略宽，但仍需至少一条可解释的相关性证据
    for _branch, items, _status in asked:
        for item in items:
            if attached >= max_attach:
                break
            node, h = by_id.get(str(item.get("id"))), by_rank.get(int(item["rank"]))
            if node and h:
                put(node, h, str(item.get("reason") or "模型判定相关"),
                    MIN_MODEL_RELEVANCE)
    model_attached = attached

    # ② 模型没覆盖到的候选：只挂到「确实相关」的最佳节点，不再一条不落硬挂
    auto_attached = 0
    used = {r.get("url") for n in nodes for r in n.refs}
    for h in hits:
        if h["url"] in used or attached >= max_attach:
            continue
        pool_nodes = [n for n in nodes if per_node.get(n.id, 0) < PER_NODE]
        if not pool_nodes:
            break
        scored = [(judge(h, n)[0], n) for n in pool_nodes]
        scored = [x for x in scored if x[0] >= MIN_RELEVANCE]
        if not scored:
            rejected["无相关证据"] += 1
            continue
        best = max(scored, key=lambda x: (x[0], -x[1].level))[1]
        if put(best, h, "按相关度自动挂接（模型未覆盖）"):
            auto_attached += 1
            used.add(h["url"])

    # ③ 覆盖兜底：以「节点」为中心，只从通过相关性护栏的候选里补足，绝不硬凑
    coverage_attached = 0
    for n in nodes:
        while len(n.refs) < TARGET_PER_NODE and attached < max_attach:
            taken = {r.get("url") for r in n.refs}
            pool_hits = [h for h in hits if h["url"] not in taken
                         and per_hit.get(h["url"], 0) < MAX_PER_HIT]
            scored = [(judge(h, n)[0], -per_hit.get(h["url"], 0), h) for h in pool_hits]
            scored = [x for x in scored if x[0] >= MIN_RELEVANCE]
            if not scored:
                break
            best = max(scored, key=lambda x: (x[0], x[1]))[2]
            if not put(n, best, "按相关度补足节点资料"):
                break
            coverage_attached += 1

    # ④ 节点定向补检索：仍缺资料的节点，用它自己的英文检索词去实时检索，
    #    新资料天生对应这个节点，而不是从别人的候选池里乱拿一条凑数。
    targeted_queries: list[dict] = []
    targeted_attached = 0
    missing = [n for n in nodes if len(n.refs) < TARGET_PER_NODE][:MAX_TARGETED_NODES]
    jobs: list[tuple[Node, str]] = []
    for n in missing:
        q = str(node_terms.get(n.id) or "").strip()
        if not q:
            b = bmap.get(n.id, "")
            q = " ".join(x for x in ((branch_queries or {}).get(b, ""), n.label) if x).strip()
        if q:
            jobs.append((n, q[:80]))
    if jobs and attached < max_attach:
        if on_stage:
            on_stage("④ 参考链接", f"{len(missing)} 个节点仍缺相关资料，按节点专属检索词实时补检索…")

        def fetch(job: tuple[int, Node, str]):
            idx, n, q = job
            # 国内网页源每次都跑（信源国内优先）；境外源隔两个节点才发一次，
            # 既避免限流拖慢补检索，也不让境外站点盖过国内资料。
            names = [s for s in external.SOURCES
                     if s in external.DOMESTIC_SOURCES or idx % 3 == 0]
            return n, q, external.search(q, limit=TARGETED_PER_NODE, sources=names)

        with ThreadPoolExecutor(max_workers=min(TARGETED_WORKERS, len(jobs))) as pool:
            looked = list(pool.map(fetch, [(i, n, q) for i, (n, q) in enumerate(jobs)]))
        next_rank = max(int(h["rank"]) for h in hits) + 1
        new_hits: list[dict] = []
        for n, q, res in looked:
            targeted_queries.append({"node": n.id, "label": n.label, "query": q,
                                     "returned": len(res["hits"])})
            # 同一分支的相关节点可复用这条定向资料（仍要过相关性护栏），
            # 但绝不流到别的分支，也不会凭「定向」二字硬挂。
            same_branch = [x for x in nodes if x.id != n.id
                           and bmap.get(x.id, "") == bmap.get(n.id, "")
                           and len(x.refs) < PER_NODE]
            for h in res["hits"]:
                d = dict(h)
                d.update({"rank": next_rank, "query": q, "branch": bmap.get(n.id, ""),
                          "node_id": n.id, "targeted": True})
                next_rank += 1
                new_hits.append(d)
                for target in [n, *same_branch]:
                    if attached >= max_attach:
                        break
                    if put(target, d, "节点定向检索到的资料"):
                        targeted_attached += 1
        hits.extend(new_hits)
        cand["hits"] = hits
        cand["candidates_raw"] = cand.get("candidates_raw", 0) + sum(
            int(x[2].get("candidates_raw") or 0) for x in looked)
        cand["diagnostics"] = list(cand.get("diagnostics") or []) + [
            {**d, "query": q, "branch": bmap.get(n.id, ""), "targeted": True}
            for n, q, res in looked for d in res["diagnostics"]]

    covered = sum(1 for n in nodes if n.refs)
    total = attached
    coverage = round(covered / max(1, len(nodes)), 3)
    if on_stage:
        on_stage("④ 参考链接",
                 f"网页搜索实时收到 {len(hits)} 条真实资料，挂到 {covered}/{len(nodes)} 个节点"
                 f"（覆盖率 {coverage:.0%}，每节点平均 {total / max(1, len(nodes)):.1f} 条）："
                 f"模型 {model_attached} 处、候选补挂 {auto_attached} 处、覆盖补足 {coverage_attached} 处、"
                 f"节点定向补检索 {targeted_attached} 处；国内信源 "
                 f"{sum(1 for h in hits if h.get('domestic'))}/{len(hits)} 条、挂接占比 "
                 f"{domestic_attached / max(1, total):.0%}；因不相关剔除 "
                 f"{rejected['无相关证据'] + rejected['相关度不足']} 处")
    return {"mode": "ai_live" if total else "unavailable",
            "reason": "" if total else "本轮网页搜索与自动补挂均未成功，本图暂无参考链接（稍后可重新检索）",
            "attached": total, "model_attached": model_attached,
            "auto_attached": auto_attached, "coverage_attached": coverage_attached,
            "targeted_attached": targeted_attached, "targeted_queries": targeted_queries,
            "covered_nodes": covered, "node_count": len(nodes),
            "coverage": coverage, "refs_per_node": round(total / max(1, len(nodes)), 2),
            "relevance_gate": MIN_RELEVANCE,
            "avg_relevance": round(relevance_sum / max(1, total), 3),
            "rejected": rejected,
            "batches": len(groups), "batch_info": batch_info,
            "returned": len(hits), "model": model, "generated_at": stamp,
            **cand,
            # 放在 **cand 之后：cand 里的 domestic_hits / domestic_ratio 是候选池口径，
            # 这里要的是「本次真实挂接」口径，不能被候选统计覆盖。
            "domestic_priority": True, "domestic_sources": list(external.DOMESTIC_SOURCES),
            "domestic_hits": sum(1 for h in hits if h.get("domestic")),
            "domestic_attached": domestic_attached,
            "domestic_ratio": round(domestic_attached / max(1, total), 3)}
