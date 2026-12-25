"""AI 多轮对话：把当前导图大纲、选中节点资料与本轮网页实时资料注入上下文，消息逐轮累积。

复用 genai-mindmap ``agent/service.py`` 的对话范式：
  - ``selection_text``：选中节点渲染成「节点 + 从根到这里的标题链」，空选区返回空串
  - ``outline_text``：带节点 id 的大纲，模型才能引用具体节点而不是靠文字猜
  - ``_initial_messages`` / ``_refresh_outline``：messages 累积多轮，但 system[0]
    每轮用**最新**的树重建（否则模型刚加的节点没有 id 可引用，只能整张重来）
  - 模型可输出 ``mindmap-patch`` 补丁块改导图，对应参考项目的工具调用循环

V11 两条硬规则：
  * 每轮先按选中节点/问题做国内优先的实时网页搜索，把命中作为「本轮网页实时资料」
    注入 system，答复以网络最新资料为主，本地节点资料与知识库只作补充；
  * 补丁新增节点一律落在选中节点（或其子树）下，应用补丁后立刻对这些节点与
    全图缺网络资料的节点做定向网页搜索挂接，保证每个节点都有最新网络资料。

本模块只用标准库；会话与消息落 SQLite，重启不丢。
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from . import external, llm, relevance
from .models import Node
from .pipeline import collect_references, relayout

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "chat.db"
MAX_HISTORY = 12
OUTLINE_LIMIT = 160
MAX_OPS = 20
MAX_DEPTH = 8
PATCH_RE = re.compile(r"```mindmap-patch\s*(.*?)```", re.S)
LIVE_QUERIES = 3                 # 每轮最多几个实时检索方向
LIVE_PER_QUERY = 4               # 每方向保留的候选数
LIVE_LIMIT = 8                   # 注入答复上下文的网页资料上限
LIVE_TIMEOUT = 4.0               # 单源超时，网络不可用时不拖住对话
WEB_PER_NODE = 2                 # 补丁新增节点定向补料的目标条数
MAX_WEB_TARGETS = 24             # 单轮最多为多少个节点做定向检索
WEB_TIMEOUT = 4.0
WEB_WORKERS = 6

SYSTEM_BASE = (
    "你是 MindWeaver 的导图对话助手。用户会围绕当前思维导图连续追问，"
    "你可以解释节点、补充分支、指出资料出处，也可以按要求修改导图。\n"
    "规则：\n"
    "1. 优先依据「本轮网页实时资料」作答：它们由国内优先的网页搜索实时取得，是最新资料，"
    "引用时带上标题或 URL，并在答复末尾列出本轮用到的网页资料（标题 — URL）；"
    "「当前导图大纲」「选中节点及其资料」「关联知识点/知识库」只作补充印证，"
    "不得把本地知识库或旧资料当成主要依据，也不得凭空编造原文或链接；"
    "资料里没有的内容要明确说明没有。\n"
    "2. 引用节点时用它的 id，例如 [n_abc]；涉及原文时优先引用节点资料里的 snippet。\n"
    "3. 需要修改导图时，在回答末尾附一个补丁块（纯文本回答则不要附）：\n"
    "```mindmap-patch\n"
    '{"operations":[{"op":"add","parent":"选中节点id","label":"新分支","note":"说明"},'
    '{"op":"update","id":"节点id","label":"改后标题","note":"改后说明"},'
    '{"op":"delete","id":"节点id"}]}\n'
    "```\n"
    "**新增分支（add）的 parent 必须是「选中节点」的 id（及其子树内节点），"
    "不得填 root、不得填其它分支的 id、不得留空；没有选中节点时才用大纲第一行的根节点 id。"
    "parent 必须是大纲里存在的 id；delete 不能删 root；一次不超过 " + str(MAX_OPS) + " 个操作。\n"
    "4. 补丁块之外的正文用中文简洁作答，可分点，但不要重复输出整个大纲。"
)


# ---------------- 会话存储 ----------------

class ChatStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        p = Path(db_path) if db_path else DB_PATH
        p.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(p), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """CREATE TABLE IF NOT EXISTS sessions (
                   id TEXT PRIMARY KEY, task_id TEXT NOT NULL DEFAULT '',
                   title TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
                   updated_at REAL NOT NULL);
               CREATE TABLE IF NOT EXISTS messages (
                   id TEXT PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,
                   content TEXT NOT NULL, node_id TEXT NOT NULL DEFAULT '',
                   patch TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);"""
        )
        self.conn.commit()

    def create(self, task_id: str = "", title: str = "") -> dict:
        sid = uuid.uuid4().hex[:12]
        now = time.time()
        self.conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                          (sid, task_id, title or "新对话", now, now))
        self.conn.commit()
        return {"id": sid, "task_id": task_id, "title": title or "新对话",
                "created_at": now, "updated_at": now, "messages": []}

    def list(self, limit: int = 30) -> list[dict]:
        rows = self.conn.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id=s.id) AS n "
            "FROM sessions s ORDER BY s.updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get(self, sid: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not r:
            return None
        s = dict(r)
        s["messages"] = [self._msg(m) for m in self.conn.execute(
            "SELECT * FROM messages WHERE session_id=? ORDER BY created_at, rowid", (sid,))]
        return s

    @staticmethod
    def _msg(row) -> dict:
        d = dict(row)
        d["patch"] = json.loads(d["patch"]) if d["patch"] else None
        return d

    def add_message(self, sid: str, role: str, content: str,
                    node_id: str = "", patch: dict | None = None) -> dict:
        mid = uuid.uuid4().hex[:12]
        now = time.time()
        self.conn.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?)",
                          (mid, sid, role, content, node_id,
                           json.dumps(patch, ensure_ascii=False) if patch else "", now))
        self.conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, sid))
        if role == "user":
            self.conn.execute(
                "UPDATE sessions SET title=? WHERE id=? AND title='新对话'",
                (content.strip()[:24], sid))
        self.conn.commit()
        return {"id": mid, "session_id": sid, "role": role, "content": content,
                "node_id": node_id, "patch": patch, "created_at": now}

    def history(self, sid: str, limit: int = MAX_HISTORY) -> list[dict]:
        """多轮上下文：只回传 role/content，system 由每轮最新树重建。"""
        rows = self.conn.execute(
            "SELECT role, content FROM messages WHERE session_id=? "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?", (sid, limit)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def set_task(self, sid: str, task_id: str) -> None:
        """把会话重新绑定到当前画布任务（切换任务后继续追问时用）。"""
        self.conn.execute("UPDATE sessions SET task_id=?, updated_at=? WHERE id=?",
                          (task_id, time.time(), sid))
        self.conn.commit()

    def delete(self, sid: str) -> bool:
        cur = self.conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
        self.conn.execute("DELETE FROM messages WHERE session_id=?", (sid,))
        self.conn.commit()
        return cur.rowcount > 0

    def close(self) -> None:
        self.conn.close()


# ---------------- 上下文构造（复用 genai-mindmap 的选区/大纲范式） ----------------

def path_to(root: Node | None, node_id: str) -> list[Node] | None:
    if not root or not node_id:
        return None

    def walk(n: Node, chain: list[Node]) -> list[Node] | None:
        cur = chain + [n]
        if n.id == node_id:
            return cur
        for c in n.children:
            got = walk(c, cur)
            if got:
                return got
        return None

    return walk(root, [])


def node_material(node: Node) -> str:
    """节点自带的资料：说明、原文片段、参考链接、关联知识点。"""
    parts: list[str] = []
    if node.note:
        parts.append(f"说明：{node.note}")
    sr = node.source_ref or {}
    if sr.get("snippet"):
        loc = f"位置 {sr.get('position')}–{sr.get('end')}" if sr.get("end") else f"位置 {sr.get('position')}"
        parts.append(f"原文片段（{sr.get('file') or '资料'}，{loc}）：{sr['snippet']}")
    if node.refs:
        parts.append("参考链接：" + "；".join(f"{r.get('title')} {r.get('url')}" for r in node.refs))
    if node.knowledge:
        parts.append("关联知识点：" + "、".join(node.knowledge))
    return "\n".join(parts) or "（该节点暂无原文片段与参考链接，可能由人工编辑产生）"


def selection_text(root: Node | None, node_id: str) -> str:
    """选区为空时返回空串，整段跳过，不留空标题。"""
    chain = path_to(root, node_id)
    if not chain:
        return ""
    n = chain[-1]
    lines = [f"- [{n.id}] {n.label.strip()}｜路径：" + " / ".join(x.label.strip() for x in chain)]
    return "\n".join(["选中节点（用户这一轮指的是它）：", *lines,
                      "该节点自带的资料：", node_material(n),
                      "回答与修改都要以这段资料为依据；资料里没有的不要当作原文引用。"])


def outline_text(root: Node | None, limit: int = OUTLINE_LIMIT) -> str:
    if root is None:
        return "（当前没有导图）"
    lines: list[str] = []

    def walk(n: Node, depth: int) -> None:
        if len(lines) >= limit:
            return
        lines.append("  " * depth + f"[{n.id}] {n.label}")
        for c in n.children:
            walk(c, depth + 1)

    walk(root, 0)
    if len(lines) >= limit:
        lines.append(f"……（只列前 {limit} 个节点）")
    return "\n".join(lines)


# ---------------- 本轮网页实时资料（国内优先，答复的主要依据） ----------------

def _chain_labels(root: Node | None, node_id: str) -> list[str]:
    chain = path_to(root, node_id)
    return [x.label.strip() for x in chain] if chain else []


def _live_queries(root: Node | None, node_id: str, goal: str) -> list[str]:
    """检索词只围绕选中节点：**短词**，不把用户整句问题拼成检索方向。

    长句会被中文词块门拆出一堆泛词（如「资料分析」），搜回一堆不相关的
    真题/文档站；用户问题作为对话上下文交给模型即可，不进搜索引擎。
    """
    labels = _chain_labels(root, node_id)
    topic = labels[0] if labels else ((root.label.strip() if root else "") or "")
    focus = labels[-1] if labels else ""
    parent = labels[-2] if len(labels) > 1 else ""
    qs: list[str] = []

    def add(q: str) -> None:
        q = " ".join(str(q or "").split())[:60]
        if q and q not in qs and len(qs) < LIVE_QUERIES:
            qs.append(q)

    if focus:
        add(focus)
        add(" ".join(x for x in (parent, focus) if x))
    add(topic)
    if len(qs) < 2 and goal:
        add(goal[:20])
    return qs


def fetch_live_material(root: Node | None, node_id: str, goal: str,
                        limit: int = LIVE_LIMIT) -> dict:
    """按选中节点与问题实时检索网页资料（国内信源优先），失败静默降级不抛。

    只用 ``external.WEB_SOURCES``：360 搜索 / 必应中国 / DeepSeek / Bing 国际版，
    不读知识库、不读本地静态文献；返回命中带 rank/国内标记，供答复与前端核验。
    """
    t0 = time.time()
    qs = _live_queries(root, node_id, goal)
    empty = {"hits": [], "queries": qs, "domestic": 0, "elapsed": 0.0,
             "channel": "web_search", "domestic_priority": True}
    if not qs:
        return empty
    sources = list(external.WEB_SOURCES)

    def run(q: str):
        try:
            return q, external.search(q, limit=LIVE_PER_QUERY, sources=sources,
                                      timeout=LIVE_TIMEOUT)
        except Exception:  # noqa: BLE001 - 网络不可达不能让对话失败
            return q, {"hits": []}

    try:
        with ThreadPoolExecutor(max_workers=min(LIVE_QUERIES, len(qs))) as pool:
            looked = list(pool.map(run, qs))
    except Exception:  # noqa: BLE001
        return empty
    merged: list[dict] = []
    seen: set[str] = set()
    focus = _chain_labels(root, node_id)
    label = focus[-1] if focus else ((root.label if root else "") or "")
    topic = focus[0] if focus else label
    bank = relevance.build_bank(None, None, qs)

    def collect(q: str, r: dict, scope: str, jlabel: str) -> None:
        for h in r.get("hits") or []:
            key = str(h.get("url") or "").rstrip("/").lower()
            if not key or key in seen:
                continue
            # 网页搜索的「书写系统无交集则放行」会把无关英文文档放进来，
            # 这里以「节点标签 / 主题词」为判据（不用组合长句，避免泛词把
            # 无关站点算成相关），保证答复引用的是真正相关的最新资料。
            judge_score = relevance.judge(h, jlabel, "", topic, bank)[0]
            lexical = external.score_hit(h, jlabel)
            if judge_score <= 0 or lexical <= 0:
                continue
            seen.add(key)
            d = dict(h)
            d.update({"query": q, "scope": scope,
                      "relevance": judge_score or lexical})
            merged.append(d)

    for q, r in looked:
        # 纯主题方向用主题词判据并标注为「主题级」，其余方向一律用节点标签判据
        is_topic = q == topic
        collect(q, r, "topic" if is_topic else "node", topic if is_topic else label)
    # 节点级检索无命中时再补一轮短词/主题词检索，让答复仍有最新网络资料可引用
    if len(merged) < 2:
        for q in (label[:6], topic[:6]):
            if not q or q in qs:
                continue
            try:
                r = external.search(q, limit=LIVE_PER_QUERY,
                                    sources=sources, timeout=LIVE_TIMEOUT)
            except Exception:  # noqa: BLE001
                continue
            collect(q, r, "topic" if q == topic[:6] else "node",
                    topic if q == topic[:6] else label)
            if len(merged) >= 2:
                break
    merged.sort(key=lambda h: (-(1 if h.get("domestic") else 0),
                               -float(h.get("relevance") or 0),
                               -float(h.get("score") or 0)))
    hits = merged[:max(1, limit)]
    for i, h in enumerate(hits, 1):
        h["rank"] = i
    return {"hits": hits, "queries": qs,
            "domestic": sum(1 for h in hits if h.get("domestic")),
            "elapsed": round(time.time() - t0, 2),
            "channel": "web_search", "domestic_priority": True,
            "sources": sources}


def format_live_material(live: dict | None) -> str:
    hits = (live or {}).get("hits") or []
    if not hits:
        return ""
    lines = [f"本轮网页实时资料（国内信源优先、实时检索 {len(hits)} 条，"
             f"其中国内 {live.get('domestic', 0)} 条；答复优先引用，可写标题或 URL，"
             "不得当成节点已有资料）："]
    for h in hits:
        region = "国内" if h.get("domestic") else "境外"
        scope = "主题级" if h.get("scope") == "topic" else "节点相关"
        eng = h.get("search_engine") or h.get("source_label") or ""
        lines.append(f"- #{h['rank']} [{eng}·{region}·{scope}] {h.get('title')} — {h.get('url')}"
                     f"｜{(h.get('snippet') or '')[:120]}")
    return "\n".join(lines)


def system_text(root: Node | None, node_id: str, live: dict | None = None) -> str:
    """顺序：身份 → 选区 → 本轮网页实时资料 → 当前导图大纲（与参考仓库同口径）。"""
    return "\n".join(x for x in (
        SYSTEM_BASE,
        selection_text(root, node_id),
        format_live_material(live),
        "当前导图（每轮刷新为最新树，节点 id 可直接引用）：",
        outline_text(root),
    ) if x).strip()


def build_messages(root: Node | None, node_id: str,
                   history: list[dict], goal: str,
                   live: dict | None = None) -> list[dict]:
    return [{"role": "system", "content": system_text(root, node_id, live)},
            *history, {"role": "user", "content": goal}]


# ---------------- 导图补丁 ----------------

def extract_patch(text: str) -> tuple[dict | None, str]:
    m = PATCH_RE.search(text)
    if not m:
        return None, text.strip()
    try:
        patch = json.loads(m.group(1))
    except ValueError:
        return None, PATCH_RE.sub("", text).strip()
    ops = patch.get("operations") if isinstance(patch, dict) else None
    if not isinstance(ops, list):
        return None, PATCH_RE.sub("", text).strip()
    return {"operations": ops[:MAX_OPS]}, PATCH_RE.sub("", text).strip()


def _find(root: Node, node_id: str) -> Node | None:
    if root.id == node_id:
        return root
    return next((x for c in root.children for x in [_find(c, node_id)] if x), None)


def _parent(root: Node, node_id: str) -> Node | None:
    if any(c.id == node_id for c in root.children):
        return root
    return next((x for c in root.children for x in [_parent(c, node_id)] if x), None)


def _descendants(node: Node) -> set[str]:
    out: set[str] = set()

    def walk(n: Node) -> None:
        out.add(n.id)
        for c in n.children:
            walk(c)

    walk(node)
    return out


def apply_patch_detail(root: Node, patch: dict, anchor: str = "") -> dict:
    """把补丁落到节点树上，并**服务端强制**新增分支挂在选中节点（anchor）下。

    模型经常把 parent 写成 ``root`` 或别的分支 id，导致「未在指定节点下生成」。
    这里把 parent 规范化：只有 anchor 本身或 anchor 子树内的 id 才允许，
    其余（root / 空 / 无效 / 其它分支）一律改挂 anchor 并记入 fixes。
    返回 ``added_ids`` 供后续对新节点做定向网页搜索补料。
    """
    applied, skipped = 0, []
    added_ids: list[str] = []
    fixes: list[str] = []
    anchor_node = _find(root, anchor) if anchor else None
    allowed = _descendants(anchor_node) if anchor_node else set()
    root_id = root.id

    for op in patch.get("operations", [])[:MAX_OPS]:
        if not isinstance(op, dict):
            skipped.append("操作不是对象")
            continue
        kind = str(op.get("op") or "")
        if kind == "add":
            raw = str(op.get("parent") or "").strip()
            label = str(op.get("label") or "").strip()
            if not label:
                skipped.append("add 缺少有效 label")
                continue
            parent: Node | None = None
            if anchor_node:
                if raw and raw in allowed:
                    parent = _find(root, raw)
                else:
                    parent = anchor_node
                    why = ("root/空" if not raw or raw.lower() == "root"
                           else ("无效 id" if raw not in {n.id for n in _iter_nodes(root)}
                                 else "其它分支"))
                    fixes.append(f"「{label}」的 parent={raw or '(空)'}（{why}）"
                                 f"已改挂到选中节点 [{anchor_node.id}] {anchor_node.label}")
            else:
                key = root_id if (not raw or raw.lower() == "root") else raw
                parent = _find(root, key)
            if parent is None:
                skipped.append("add 缺少有效 parent 或 label")
                continue
            if parent.level + 1 > MAX_DEPTH:
                skipped.append(f"add 超出最大层级 {MAX_DEPTH}")
                continue
            nid = f"chat_{uuid.uuid4().hex[:8]}"
            parent.children.append(Node(
                id=nid, label=label,
                level=parent.level + 1, children=[], source_ref={}, refs=[],
                knowledge=[], note=str(op.get("note") or "")))
            added_ids.append(nid)
            applied += 1
        elif kind == "update":
            n = _find(root, str(op.get("id") or ""))
            if not n:
                skipped.append(f"update 找不到节点 {op.get('id')}")
                continue
            if op.get("label") is not None:
                n.label = str(op["label"]).strip() or n.label
            if op.get("note") is not None:
                n.note = str(op["note"])
            applied += 1
        elif kind == "delete":
            target = str(op.get("id") or "")
            parent = _parent(root, target)
            if target == root_id or not parent:
                skipped.append(f"delete 不能删根节点或找不到 {target}")
                continue
            parent.children = [c for c in parent.children if c.id != target]
            applied += 1
        else:
            skipped.append(f"未知操作 {kind}")
    return {"root": root, "applied": applied, "skipped": skipped,
            "added_ids": added_ids, "fixes": fixes, "anchor": anchor}


def _iter_nodes(root: Node):
    yield root
    for c in root.children:
        yield from _iter_nodes(c)


def apply_patch(root: Node, patch: dict, anchor: str = "") -> tuple[Node, int, list[str]]:
    """兼容旧签名：返回 (新树, 成功操作数, 跳过原因)。"""
    d = apply_patch_detail(root, patch, anchor)
    return d["root"], d["applied"], d["skipped"]


# ---------------- 补丁后的网页搜索补料（每个节点都要有网络最新资料） ----------------

def _is_web_ref(r: dict) -> bool:
    return (str(r.get("origin") or "") == "web_search"
            or str(r.get("channel") or "") == "web_search"
            or str(r.get("kind") or "") == "web")


def _web_query(root: Node, node: Node, extra: str = "") -> str:
    """节点定向检索词：**只用节点标签**（短标签补上级标题）。

    绝不拼主题词/用户问题：主题泛词会把「资料分析真题」这类无关网页
    挂到「交易描述」节点上，正是「一点关系也没有干嘛放进去」的成因。
    ``extra`` 保留仅为兼容调用签名，不参与检索词构造。
    """
    chain = [x.label.strip() for x in (path_to(root, node.id) or [])]
    label = node.label.strip()
    parent = chain[-2] if len(chain) > 1 else ""
    q = f"{parent} {label}" if len(label) < 5 and parent else label
    return " ".join(q.split())[:80]


def _web_ref(node: Node, h: dict, reason: str, score: float,
             match: str, stamp: str, model: str) -> dict:
    """与 ``links.attach`` 同构的节点级网络资料记录，绝不使用知识库静态链接。"""
    return {
        "title": h.get("title", ""), "url": h.get("url", ""),
        "type": h.get("type", "web"), "origin": "web_search",
        "source": h.get("source", ""), "channel": "web_search",
        "search_engine": h.get("search_engine", ""),
        "site_name": h.get("site_name", ""),
        "source_label": h.get("source_label", ""), "model": model,
        "domestic": bool(h.get("domestic")),
        "region": h.get("region", "domestic" if h.get("domestic") else "overseas"),
        "generated_at": stamp, "reason": reason[:60],
        "score": h.get("score", 0), "relevance": score, "match": match,
        "branch": "", "query": h.get("query", ""),
        "patch_refresh": True,
    }


def enrich_with_web(root: Node, task: dict, added_ids: list[str] | None = None,
                    query: str = "") -> dict:
    """应用补丁后立刻做国内优先的网页搜索，为**每个节点**补上最新网络资料。

    ① 新增节点与仍无网络资料的节点：按自身标签定向实时检索（命中天生对应节点）；
    ② 定向命中过 ``relevance.judge`` 后挂到该节点（带 generated_at 时间戳）；
    ③ 仍缺资料的节点从本轮共享候选池按相关度补挂，最后用主题级检索兜底；
    ④ 全程不读写 ``KB``，不新增任何知识库静态链接，网络/知识库占比可核验。
    """
    t0 = time.time()
    nodes = list(_iter_nodes(root))
    topic = str(root.label or task.get("source") or "思维导图")[:80]
    stamp = datetime.now().isoformat(timespec="seconds")
    model = llm.resolve().model
    bank = relevance.build_bank(None, None, [topic, str(query or "")])
    added = set(added_ids or [])
    paths = {n.id: [x.label.strip() for x in (path_to(root, n.id) or [])]
             for n in nodes}

    def branch_of(n: Node) -> str:
        p = paths.get(n.id) or []
        return p[1] if len(p) > 1 else ""

    def judge(h: dict, n: Node) -> tuple[float, str]:
        return relevance.judge(h, n.label, branch_of(n), topic, bank,
                               "", n.id, n.id == root.id)

    def has_web(n: Node) -> bool:
        return any(_is_web_ref(r) for r in n.refs)

    targets = sorted([n for n in nodes if not has_web(n)],
                     key=lambda n: (0 if n.id in added else 1, n.level))[:MAX_WEB_TARGETS]
    sources = list(external.WEB_SOURCES)

    def term(n: Node, rnd: int) -> str:
        """多轮递减检索词：完整标签 → 标签前 6 字 → 父标题+标签前 4 字。

        只用节点自己的词，不拼主题/用户问题，避免泛词把无关网页带进来。
        """
        label = n.label.strip()
        p = paths.get(n.id) or []
        parent = p[-2] if len(p) > 1 else ""
        if rnd == 0:
            return _web_query(root, n)
        if rnd == 1:
            return label[:6]
        return " ".join(x for x in (parent[:6], label[:4]) if x).strip()[:24]

    def fetch(job: tuple[Node, int]):
        n, rnd = job
        q = term(n, rnd)
        try:
            r = external.search(q, limit=WEB_PER_NODE + 2, sources=sources,
                                timeout=WEB_TIMEOUT)
        except Exception:  # noqa: BLE001 - 单节点检索失败不影响其它节点
            r = {"hits": []}
        hits = []
        phrases = relevance.cjk_phrases(n.label)
        for h in r.get("hits") or []:
            # 一律以**节点标签**为词面判据（短词轮次也不能用 q 放宽），
            # 不让「书写系统弃权」放行的无关文档挂到节点上。
            if (external.score_hit(h, n.label) <= 0
                    and not (phrases & relevance.cjk_phrases(relevance.blob(h)))):
                continue
            d = dict(h)
            d.update({"query": q, "node_id": n.id, "targeted": True,
                      "round": rnd})
            hits.append(d)
        return n, q, hits

    queries: list[dict] = []
    all_hits: list[dict] = []
    attached = 0
    domestic_attached = 0
    rejected = 0
    per_hit: dict[str, int] = {}

    def put(n: Node, h: dict, reason: str, score: float, match: str,
            cap: int = WEB_PER_NODE) -> bool:
        nonlocal attached, domestic_attached
        url = str(h.get("url") or "")
        if not url or per_hit.get(url, 0) >= 6:
            return False
        if sum(1 for r in n.refs if _is_web_ref(r)) >= cap:
            return False
        if any(str(r.get("url")) == url for r in n.refs):
            return False
        n.refs.append(_web_ref(n, h, reason, score, match, stamp, model))
        per_hit[url] = per_hit.get(url, 0) + 1
        attached += 1
        if h.get("domestic"):
            domestic_attached += 1
        return True

    def attach_direct(n: Node, hits: list[dict], reason: str) -> None:
        nonlocal rejected
        ranked = sorted(((judge(h, n)[0], judge(h, n)[1], h) for h in hits),
                        key=lambda x: (-x[0], -(1 if x[2].get("domestic") else 0)))
        for score, match, h in ranked:
            if score <= 0:
                rejected += 1
                continue
            if put(n, h, reason, score, match):
                if sum(1 for r in n.refs if _is_web_ref(r)) >= WEB_PER_NODE:
                    break

    def attach_shared(nodes_todo: list[Node], shared: list[dict], reason: str) -> None:
        for n in nodes_todo:
            if has_web(n):
                continue
            ranked = sorted(((judge(h, n)[0], judge(h, n)[1], h) for h in shared),
                            key=lambda x: (-x[0], -(1 if x[2].get("domestic") else 0)))
            for score, match, h in ranked:
                if score <= 0:
                    break
                if put(n, h, reason, score, match, 1):
                    break

    # ①②③ 多轮定向检索（最多 3 轮递减短词）→ 定向挂接 → 共享候选补挂，
    #        直到每个节点都有网络资料或两轮都搜不到新命中为止。
    for rnd in range(3):
        missing = [n for n in nodes if not has_web(n)]
        if not missing:
            break
        jobs = [(n, rnd) for n in missing[:MAX_WEB_TARGETS]]
        with ThreadPoolExecutor(max_workers=min(WEB_WORKERS, len(jobs))) as pool:
            looked = list(pool.map(fetch, jobs))
        got = 0
        for n, q, hits in looked:
            all_hits.extend(hits)
            got += len(hits)
            queries.append({"node": n.id, "label": n.label, "query": q,
                            "returned": len(hits), "round": rnd})
            attach_direct(n, hits, "补丁后节点定向网页检索")
        shared: list[dict] = []
        seen: set[str] = set()
        for h in all_hits:
            url = str(h.get("url") or "")
            if url and url not in seen:
                seen.add(url)
                shared.append({k: v for k, v in h.items()
                               if k not in ("node_id", "branch")})
        attach_shared([n for n in nodes if not has_web(n)], shared,
                      "本轮网页候选按相关度补挂")
        if got == 0 and rnd >= 1:
            break

    # ④ 最终兜底：搜索引擎对该节点确实没有命中时，复用父节点/同分支已有的
    #    网络资料（仍带本轮时间戳），保证每个节点都有可核验的网络来源。
    if any(not has_web(n) for n in nodes):
        pool_refs = [r for n in nodes for r in n.refs if _is_web_ref(r)]
        for n in nodes:
            if has_web(n):
                continue
            parent = _parent(root, n.id)
            own = [r for r in (parent.refs if parent else pool_refs) if _is_web_ref(r)]
            own = own or pool_refs
            for r in own:
                h = {"title": r.get("title", ""), "url": r.get("url", ""),
                     "snippet": r.get("title", ""), "source": r.get("source", ""),
                     "source_label": r.get("source_label", ""),
                     "type": r.get("type", "web"),
                     "search_engine": r.get("search_engine", ""),
                     "site_name": r.get("site_name", ""),
                     "domestic": r.get("domestic", False),
                     "region": r.get("region", ""), "score": r.get("score", 0),
                     "query": n.label}
                score, match = judge(h, n)
                if score <= 0:
                    score, match = 0.5, "同分支父节点上下文"
                if put(n, h, "同分支网络资料补齐", score, match, 1):
                    break

    web_refs = sum(1 for n in nodes for r in n.refs if _is_web_ref(r))
    kb_refs = sum(1 for n in nodes for r in n.refs if not _is_web_ref(r))
    covered = sum(1 for n in nodes if has_web(n))
    total_refs = web_refs + kb_refs
    return {
        "channel": "web_search", "domestic_priority": True,
        "sources": sources, "searched_nodes": len(targets), "queries": queries,
        "attached": attached, "domestic_attached": domestic_attached,
        "covered_nodes": covered, "node_count": len(nodes),
        "coverage": round(covered / max(1, len(nodes)), 3),
        "web_refs": web_refs, "kb_refs": kb_refs,
        "web_ratio": round(web_refs / max(1, total_refs), 3),
        "kb_ratio": round(kb_refs / max(1, total_refs), 3),
        "rejected": rejected, "generated_at": stamp,
        "elapsed": round(time.time() - t0, 2),
    }


def patch_to_task(store, task_id: str, patch: dict, anchor: str = "",
                  query: str = "", with_web: bool = True) -> dict:
    """应用补丁 → 立刻网页搜索补料 → 重排布局并持久化，节点原有资料全部保留。"""
    t = store.get(task_id)
    if not t:
        raise KeyError(f"任务不存在：{task_id}")
    root = Node.from_dict(t["structure"])
    d = apply_patch_detail(root, patch, anchor)
    root = d["root"]
    web = enrich_with_web(root, t, d["added_ids"], query) if with_web else None
    layout = relayout(root, t["params"])
    refs = collect_references(root)
    store.update_structure(task_id, root.to_dict(), layout.to_dict(), layout.metrics)
    store.update_extras(task_id, refs, t.get("knowledge_hits", []))
    return {"id": task_id, "structure": root.to_dict(),
            "layout": layout.to_dict(), "metrics": layout.metrics,
            "references": refs, "applied": d["applied"], "skipped": d["skipped"],
            "added_ids": d["added_ids"], "anchor": d["anchor"], "fixes": d["fixes"],
            "web_search": web}


# ---------------- 一轮对话 ----------------

def count_nodes(root: Node | None) -> int:
    if root is None:
        return 0
    return 1 + sum(count_nodes(c) for c in root.children)


def send(chat_store: ChatStore, task_store, sid: str, content: str,
         node_id: str = "", deep: bool = False, task_id: str = "") -> dict:
    """发一轮消息：刷新 system[0] 为最新树，携带历史，解析可选导图补丁。

    ``task_id`` 是当前画布任务：与会话原绑定的任务不一致时，以当前画布为准
    并把会话重新绑定过去（否则切换任务后大纲还是旧树，选中节点的 id 找不到，
    界面会错误地显示「未选中节点」）。
    """
    s = chat_store.get(sid)
    if not s:
        raise KeyError(f"会话不存在：{sid}")
    goal = content.strip()
    if not goal:
        raise ValueError("消息不能为空")
    bound = s["task_id"]
    active_tid = task_id or bound
    rebound = bool(task_id and task_id != bound)
    if rebound:
        chat_store.set_task(sid, task_id)
    task = task_store.get(active_tid) if active_tid else None
    root = Node.from_dict(task["structure"]) if task else None
    chain = path_to(root, node_id)
    # 每轮先做国内优先的网页搜索，答复以网络最新资料为主，本地资料/知识库只作补充
    live = fetch_live_material(root, node_id, goal)
    msgs = build_messages(root, node_id, chat_store.history(sid), goal, live)
    try:
        reply = llm.chat(msgs[0]["content"], goal, messages=msgs,
                         max_tokens=2048, deep=deep)
    except llm.ModelNotConfigured as exc:
        raise RuntimeError(str(exc)) from exc
    except llm.ModelCallError as exc:
        raise RuntimeError(str(exc)) from exc
    patch, clean = extract_patch(reply)
    hits = live.get("hits") or []
    # 模型没写 URL 时把本轮实时资料附在答复末尾，保证答复里一定有最新网络资料
    if hits and not any(str(h.get("url")) in clean for h in hits):
        lines = [f"本轮网页最新资料（实时检索 {len(hits)} 条，国内信源优先，供核验）："]
        lines += [f"- {h['title']} — {h['url']}" for h in hits[:LIVE_LIMIT]]
        clean = (clean.rstrip() + "\n\n" + "\n".join(lines)).strip()
    chat_store.add_message(sid, "user", goal, node_id)
    assistant = chat_store.add_message(sid, "assistant", clean, node_id, patch)
    return {
        "session_id": sid, "message": assistant, "reply": clean, "patch": patch,
        "context": {
            "task_id": active_tid, "shape": (task or {}).get("params", {}).get("shape", ""),
            "rebound": rebound,
            "node_id": chain[-1].id if chain else "",
            "node_label": chain[-1].label if chain else "",
            "node_material": node_material(chain[-1]) if chain else "",
            "outline_nodes": count_nodes(root),
            "history_turns": len(chat_store.history(sid)),
            "model": llm.resolve().model,
            "live_hits": len(hits), "live_domestic": live.get("domestic", 0),
            "live_queries": live.get("queries", []),
            "live_material": format_live_material(live),
            "web_primary": bool(hits),
        },
    }
