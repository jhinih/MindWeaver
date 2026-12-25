"""AI 多轮对话：把当前导图大纲与选中节点自带的资料注入上下文，消息逐轮累积。

复用 genai-mindmap ``agent/service.py`` 的对话范式：
  - ``selection_text``：选中节点渲染成「节点 + 从根到这里的标题链」，空选区返回空串
  - ``outline_text``：带节点 id 的大纲，模型才能引用具体节点而不是靠文字猜
  - ``_initial_messages`` / ``_refresh_outline``：messages 累积多轮，但 system[0]
    每轮用**最新**的树重建（否则模型刚加的节点没有 id 可引用，只能整张重来）
  - 模型可输出 ``mindmap-patch`` 补丁块改导图，对应参考项目的工具调用循环

本模块只用标准库；会话与消息落 SQLite，重启不丢。
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from . import llm
from .models import Node
from .pipeline import collect_references, relayout

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "chat.db"
MAX_HISTORY = 12
OUTLINE_LIMIT = 160
MAX_OPS = 20
MAX_DEPTH = 8
PATCH_RE = re.compile(r"```mindmap-patch\s*(.*?)```", re.S)

SYSTEM_BASE = (
    "你是 MindWeaver 的导图对话助手。用户会围绕当前思维导图连续追问，"
    "你可以解释节点、补充分支、指出资料出处，也可以按要求修改导图。\n"
    "规则：\n"
    "1. 只依据「当前导图大纲」「选中节点及其资料」与对话历史作答，不凭空编造原文或链接；"
    "资料里没有的内容要明确说明没有。\n"
    "2. 引用节点时用它的 id，例如 [n_abc]；涉及原文时优先引用节点资料里的 snippet。\n"
    "3. 需要修改导图时，在回答末尾附一个补丁块（纯文本回答则不要附）：\n"
    "```mindmap-patch\n"
    '{"operations":[{"op":"add","parent":"节点id或root","label":"新分支","note":"说明"},'
    '{"op":"update","id":"节点id","label":"改后标题","note":"改后说明"},'
    '{"op":"delete","id":"节点id"}]}\n'
    "```\n"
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


def system_text(root: Node | None, node_id: str) -> str:
    """顺序：身份 → 选区 → 当前导图大纲（与参考仓库 _system_text 同口径）。"""
    return "\n".join(x for x in (
        SYSTEM_BASE,
        selection_text(root, node_id),
        "当前导图（每轮刷新为最新树，节点 id 可直接引用）：",
        outline_text(root),
    ) if x).strip()


def build_messages(root: Node | None, node_id: str,
                   history: list[dict], goal: str) -> list[dict]:
    return [{"role": "system", "content": system_text(root, node_id)},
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


def apply_patch(root: Node, patch: dict) -> tuple[Node, int, list[str]]:
    """把补丁落到节点树上，返回 (新树, 成功操作数, 跳过原因)。"""
    applied, skipped = 0, []
    for op in patch.get("operations", [])[:MAX_OPS]:
        if not isinstance(op, dict):
            skipped.append("操作不是对象")
            continue
        kind = str(op.get("op") or "")
        if kind == "add":
            parent = _find(root, str(op.get("parent") or "root"))
            label = str(op.get("label") or "").strip()
            if not parent or not label:
                skipped.append("add 缺少有效 parent 或 label")
                continue
            if parent.level + 1 > MAX_DEPTH:
                skipped.append(f"add 超出最大层级 {MAX_DEPTH}")
                continue
            parent.children.append(Node(
                id=f"chat_{uuid.uuid4().hex[:8]}", label=label,
                level=parent.level + 1, children=[], source_ref={}, refs=[],
                knowledge=[], note=str(op.get("note") or "")))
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
            if target == "root" or not parent:
                skipped.append(f"delete 不能删根节点或找不到 {target}")
                continue
            parent.children = [c for c in parent.children if c.id != target]
            applied += 1
        else:
            skipped.append(f"未知操作 {kind}")
    return root, applied, skipped


def patch_to_task(store, task_id: str, patch: dict) -> dict:
    """应用补丁后重排布局并持久化，节点原有资料全部保留。"""
    t = store.get(task_id)
    if not t:
        raise KeyError(f"任务不存在：{task_id}")
    root, applied, skipped = apply_patch(Node.from_dict(t["structure"]), patch)
    layout = relayout(root, t["params"])
    refs = collect_references(root)
    store.update_structure(task_id, root.to_dict(), layout.to_dict(), layout.metrics)
    store.update_extras(task_id, refs, t.get("knowledge_hits", []))
    return {"id": task_id, "structure": root.to_dict(),
            "layout": layout.to_dict(), "metrics": layout.metrics,
            "references": refs, "applied": applied, "skipped": skipped}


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
    msgs = build_messages(root, node_id, chat_store.history(sid), goal)
    try:
        reply = llm.chat(msgs[0]["content"], goal, messages=msgs,
                         max_tokens=2048, deep=deep)
    except llm.ModelNotConfigured as exc:
        raise RuntimeError(str(exc)) from exc
    except llm.ModelCallError as exc:
        raise RuntimeError(str(exc)) from exc
    patch, clean = extract_patch(reply)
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
        },
    }
