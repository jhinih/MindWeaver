"""MindWeaver REST API：导图任务、AI 知识点与参考链接、练习掌握度、五维评测。"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.mindweaver import chat as chat_engine
from backend.mindweaver import external, links, llm
from backend.mindweaver.export import (to_markdown_outline, to_references_markdown,
                                       to_svg)
from backend.mindweaver.generator import (GenerationFailure, blocks_to_materials,
                                         generate_tree)
from backend.mindweaver.importer import (FORMAT_LABELS, ImportFailure,
                                         parse_import)
from backend.mindweaver.knowledge import KB
from backend.mindweaver.models import LayoutNode, LayoutResult, Node
from backend.mindweaver.parsers import _EXT_MAP, parse_file
from backend.mindweaver.pipeline import (annotate_knowledge, collect_references,
                                         relayout, run_pipeline)
from backend.mindweaver.practice import MasteryStore, PracticeEngine, to_practice_markdown
from backend.mindweaver.report import evaluate, radar_svg, to_report_markdown
from backend.mindweaver.store import TaskStore

ROOT = Path(__file__).resolve().parent.parent
BACKEND = Path(__file__).resolve().parent
STATIC = BACKEND / "static"
DB = BACKEND / "data" / "tasks.db"
UPLOADS = BACKEND / "data" / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = 20 * 1024 * 1024

app = FastAPI(title="MindWeaver", version="2.0")
store = TaskStore(str(DB))
mastery = MasteryStore(str(BACKEND / "data" / "mastery.db"))
practice = PracticeEngine()
chat_store = chat_engine.ChatStore()


class ChatSessionRequest(BaseModel):
    task_id: str = ""
    title: str = ""


class ChatMessageRequest(BaseModel):
    content: str
    node_id: str = ""
    task_id: str = ""
    deep: bool = False


class ChatApplyRequest(BaseModel):
    patch: dict
    task_id: str = ""
    node_id: str = ""       # 本轮选中节点：新增分支一律挂到它下面
    query: str = ""         # 可选检索方向，供补丁后网页搜索补料使用


class CreateTask(BaseModel):
    path: str
    params: dict[str, Any] = {}


class EditRequest(BaseModel):
    structure: dict


class AnswerRequest(BaseModel):
    question: str
    top_k: int = 3


class PracticeRequest(BaseModel):
    knowledge_id: str
    count: int = 3


class CheckRequest(BaseModel):
    knowledge_id: str
    qid: str
    answer: Any


class LinkRequest(BaseModel):
    node_id: str
    knowledge_id: str


class RefreshReferencesRequest(BaseModel):
    query: str = ""
    limit: int = 40
    deep: bool = False


class ShapeRequest(BaseModel):
    shape: str


class KnowledgeTaskRequest(BaseModel):
    direction: str | None = None
    shape: str = "mindmap"
    params: dict[str, Any] = {}


class CollectRequest(BaseModel):
    """把「AI 实时检索到的一条资料」选择性收藏进知识库。"""
    hit: dict[str, Any]
    knowledge_id: str = ""
    direction: str = ""
    name: str = ""


class TextRequest(BaseModel):
    text: str
    filename: str = "粘贴资料.md"


class ModelSettingsRequest(BaseModel):
    """页面「模型服务」设置；api_key 留空表示沿用已保存的值。"""
    mode: str = "model"
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    deep_model: str = ""


class AIGenerateRequest(BaseModel):
    """AI 生成入口：prompt/主题必填；text 或 path 二选一提供材料，都不给即纯提示词生成。"""
    prompt: str = ""
    topic: str = ""
    text: str = ""
    path: str = ""
    shape: str = "mindmap"
    deep: bool = False
    detail: bool = True
    params: dict[str, Any] = {}


def _absolute(path: str) -> str:
    p = Path(path)
    return str(p if p.is_absolute() else ROOT / p)


def _layout_from_dict(d: dict) -> LayoutResult:
    return LayoutResult(
        [LayoutNode(**n) for n in d["nodes"]],
        [(e["from"], e["to"]) for e in d["edges"]],
        d.get("metrics", {}),
    )


def _task_view(t: dict) -> dict:
    return {k: t[k] for k in t if k != "created_at" and k != "log"}


# 导出统一为附件下载：kind -> (文件名后缀, 扩展名, MIME)
EXPORT_NAMES = {
    "svg": ("导图", "svg", "image/svg+xml"),
    "markdown": ("大纲", "md", "text/markdown"),
    "references/markdown": ("参考链接", "md", "text/markdown"),
    "report/markdown": ("评测报告", "md", "text/markdown"),
    "json": ("任务数据", "json", "application/json"),
    "radar": ("雷达图", "svg", "image/svg+xml"),
}


def _export_filename(t: dict, kind: str) -> str:
    """用任务主题生成可读文件名，并去掉 Windows/浏览器不允许的字符。"""
    label, ext, _ = EXPORT_NAMES[kind]
    base = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_",
                  str(t.get("source") or t.get("id") or "导图")).strip(" .")
    return f"MindWeaver_{base[:48]}_{label}.{ext}"


def _attachment(content: str | bytes, filename: str, media_type: str) -> Response:
    """带 Content-Disposition 的下载响应：直接访问接口 URL 也不会显示成网页。

    filename 给 ASCII 兜底（老客户端），filename* 按 RFC 5987 给中文原名。
    """
    ascii_name = re.sub(r'[^\x20-\x7e]|[\\"]', "_", filename)
    return Response(content, media_type=media_type, headers={
        "Content-Disposition":
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}",
    })


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "MindWeaver", "version": "2.0",
            "knowledge": KB.stats()["knowledge_count"],
            "reference_links": KB.stats()["reference_link_count"]}


# ---------------- AI 知识点与参考链接 ----------------

@app.get("/api/knowledge/stats")
def knowledge_stats() -> dict:
    return KB.stats()


@app.get("/api/knowledge/directions")
def knowledge_directions() -> list[dict]:
    return KB.directions()


@app.get("/api/knowledge")
def knowledge_list(direction: str | None = None, query: str = "",
                   difficulty: int | None = None) -> list[dict]:
    return KB.list_items(direction, query, difficulty)


@app.post("/api/knowledge/answer")
def knowledge_answer(req: AnswerRequest) -> dict:
    return KB.answer(req.question, req.top_k)


@app.get("/api/references")
def all_references() -> dict:
    return KB.references()


@app.get("/api/references/markdown")
def references_markdown() -> Response:
    r = KB.references()
    return _attachment(to_references_markdown(r["links"], r["projects"]),
                       "MindWeaver_全库参考链接.md", "text/markdown")


@app.get("/api/references/live")
def live_references(query: str = Query(..., min_length=1), limit: int = 40,
                    scope: str = "web") -> dict:
    """网页搜索：国内信源优先，逐源诊断、绝不编造 URL。

    ``scope=cn`` 只走 360 搜索 / 必应中国 / DeepSeek 三个国内网页源；
    默认 ``scope=web`` 再加 Bing 国际版作境外补充（国内站点排序仍优先）；
    ``scope=all`` 才把学术/代码源一起带上。网页搜索结果与本地知识库互不混用，
    看中的一条由 ``POST /api/knowledge/collect`` 单独「转化为知识库」。
    """
    sources = {"cn": list(external.DOMESTIC_SOURCES),
               "all": list(external.SOURCES)}.get(scope, list(external.WEB_SOURCES))
    r = external.search(query, limit=limit, sources=sources)
    return {**r, "channel": "web_search", "scope": scope,
            "web_sources": list(external.WEB_SOURCES),
            "domestic_sources": list(external.DOMESTIC_SOURCES),
            "knowledge_base_separate": True}


@app.get("/api/projects")
def reference_projects() -> list[dict]:
    return KB.projects


@app.get("/api/knowledge/{kid}/related")
def knowledge_related(kid: str) -> list[dict]:
    if not KB.get(kid):
        raise HTTPException(404, f"知识点不存在：{kid}")
    return KB.related(kid)


@app.get("/api/knowledge/{kid}")
def knowledge_get(kid: str) -> dict:
    k = KB.get(kid)
    if not k:
        raise HTTPException(404, f"知识点不存在：{kid}")
    return {**k, "direction_name": KB.dir_by_id[k["direction"]]["name"],
            "related_items": KB.related(kid),
            "reference_projects": [p for p in KB.projects if p["name"] in k.get("projects", [])]}


# ---------------- 巩固练习与掌握度 ----------------

# ---------------- 知识库管理：知识点 / 参考链接 / 方向 的增删改查 ----------------

def _kb_call(fn, *args):
    try:
        return fn(*args)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/knowledge")
def knowledge_add(payload: dict[str, Any]) -> dict:
    return _kb_call(KB.add_item, payload)


@app.post("/api/knowledge/collect")
def knowledge_collect(req: CollectRequest) -> dict:
    """知识库的正确来源：实时检索到的资料 → 用户选择性收藏 → 可增删改查的知识点。"""
    return _kb_call(KB.collect_hit, req.hit, req.knowledge_id, req.direction, req.name)


@app.patch("/api/knowledge/{kid}")
def knowledge_update(kid: str, payload: dict[str, Any]) -> dict:
    return _kb_call(KB.update_item, kid, payload)


@app.delete("/api/knowledge/{kid}")
def knowledge_delete(kid: str) -> dict:
    return _kb_call(KB.delete_item, kid)


@app.post("/api/knowledge/{kid}/references")
def reference_add(kid: str, payload: dict[str, Any]) -> dict:
    return _kb_call(KB.add_reference, kid, payload)


@app.patch("/api/knowledge/{kid}/references")
def reference_update(kid: str, payload: dict[str, Any]) -> dict:
    url = str(payload.get("url") or "").strip()
    ref = {k: v for k, v in payload.items() if k not in ("url", "new_url")}
    ref["url"] = str(payload.get("new_url") or url).strip()
    return _kb_call(KB.update_reference, kid, url, ref)


@app.delete("/api/knowledge/{kid}/references")
def reference_delete(kid: str, url: str = "") -> dict:
    return _kb_call(KB.delete_reference, kid, url)


@app.post("/api/directions")
def direction_add(payload: dict[str, Any]) -> dict:
    return _kb_call(KB.add_direction, payload)


@app.patch("/api/directions/{did}")
def direction_update(did: str, payload: dict[str, Any]) -> dict:
    return _kb_call(KB.update_direction, did, payload)


@app.delete("/api/directions/{did}")
def direction_delete(did: str) -> dict:
    return _kb_call(KB.delete_direction, did)


@app.get("/api/practice/mastery")
def mastery_all() -> dict:
    return {"items": mastery.all(), "stats": mastery.stats()}


@app.post("/api/practice/generate")
def practice_generate(req: PracticeRequest) -> dict:
    try:
        return practice.generate(req.knowledge_id, req.count)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/practice/check")
def practice_check(req: CheckRequest) -> dict:
    try:
        result = practice.check(req.knowledge_id, req.qid, req.answer)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {**result, "mastery": mastery.record(req.knowledge_id, result["correct"])}


@app.get("/api/practice/{kid}/markdown")
def practice_markdown(kid: str) -> Response:
    try:
        return _attachment(to_practice_markdown(practice.generate(kid)),
                           f"MindWeaver_巩固练习_{kid}.md", "text/markdown")
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


# ---------------- 资料输入 ----------------

def _safe_name(name: str, ext: str) -> str:
    base = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", Path(name).stem)[:60] or "资料"
    return f"{uuid.uuid4().hex[:8]}_{base}{ext}"


@app.get("/api/formats")
def supported_formats() -> dict:
    """前端展示可导入的资料类型。"""
    return {"formats": sorted(_EXT_MAP),
            "import_formats": FORMAT_LABELS,
            "max_upload_mb": MAX_UPLOAD // 1024 // 1024,
            "hint": "Markdown / TXT / HTML 按标题层级解析，DOCX / PDF 按样式与字号分档，图片走可选 OCR 适配层；也可直接导入已有导图文件"}


@app.post("/api/upload")
async def upload_document(file: UploadFile = File(...)) -> dict:
    """上传本地资料，落盘后返回可直接传给 /api/tasks 的相对路径。"""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _EXT_MAP:
        raise HTTPException(400, f"不支持的文件格式：{ext or '未知'}；支持 {', '.join(sorted(_EXT_MAP))}")
    data = await file.read()
    if not data:
        raise HTTPException(400, "文件为空")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"文件过大（上限 {MAX_UPLOAD // 1024 // 1024} MB）")
    name = _safe_name(file.filename or "资料", ext)
    target = UPLOADS / name
    target.write_bytes(data)
    return {"path": f"backend/data/uploads/{name}", "filename": file.filename,
            "size": len(data), "format": ext.lstrip(".")}


@app.post("/api/import")
async def import_diagram(file: UploadFile = File(...), title: str = "",
                         shape: str = "mindmap") -> dict:
    """导入外部导图文件：检测格式 → 解析 → 归一化 → 同一条布局/知识关联流水线。

    对齐 genai-mindmap 的 importing 层：只解析、结果标为 dirty（未保存），
    不额外写一份资料文件，失败时不会留下半张图。
    """
    raw = await file.read()
    try:
        res = parse_import(file.filename or "", raw, {"shape": shape, "title": title})
    except ImportFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    tid = TaskStore.new_id()
    structure = res["root"].to_dict()
    layout = res["layout"].to_dict()
    store.save(tid, f"{file.filename}（{res['format_label']}）", res["params"],
               structure, layout, res["layout"].metrics, res["merge_log"],
               res["references"], res["knowledge_hits"])
    return {"id": tid, "source": f"{file.filename}（{res['format_label']}）",
            "params": res["params"], "structure": structure, "layout": layout,
            "metrics": res["layout"].metrics, "merge_log": res["merge_log"],
            "references": res["references"], "knowledge_hits": res["knowledge_hits"],
            "source_format": res["source_format"], "format_label": res["format_label"],
            "warnings": res["warnings"], "dirty": True}


@app.post("/api/text")
def submit_text(req: TextRequest) -> dict:
    """把粘贴的文本保存为 Markdown 资料，再走同一条解析流水线。"""
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "文本内容为空")
    if len(text.encode("utf-8")) > MAX_UPLOAD:
        raise HTTPException(413, "文本过大")
    name = _safe_name(req.filename or "粘贴资料.md", ".md")
    target = UPLOADS / name
    target.write_text(text, encoding="utf-8")
    return {"path": f"backend/data/uploads/{name}", "filename": req.filename,
            "size": len(text.encode("utf-8")), "format": "md"}


# ---------------- AI 多轮对话（复用 genai-mindmap 的选区/大纲上下文范式） ----------------

@app.post("/api/chat/sessions")
def chat_session_create(req: ChatSessionRequest) -> dict:
    if req.task_id and not store.get(req.task_id):
        raise HTTPException(404, f"任务不存在：{req.task_id}")
    return chat_store.create(req.task_id, req.title)


@app.get("/api/chat/sessions")
def chat_session_list() -> list[dict]:
    return chat_store.list()


@app.get("/api/chat/sessions/{sid}")
def chat_session_get(sid: str) -> dict:
    s = chat_store.get(sid)
    if not s:
        raise HTTPException(404, f"会话不存在：{sid}")
    return s


@app.post("/api/chat/sessions/{sid}/message")
def chat_message(sid: str, req: ChatMessageRequest) -> dict:
    try:
        return chat_engine.send(chat_store, store, sid, req.content,
                                req.node_id, req.deep, req.task_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/chat/sessions/{sid}/apply")
def chat_apply(sid: str, req: ChatApplyRequest) -> dict:
    s = chat_store.get(sid)
    if not s:
        raise HTTPException(404, f"会话不存在：{sid}")
    tid = req.task_id or s["task_id"]
    if not tid:
        raise HTTPException(400, "会话未绑定导图任务，无法应用修改")
    try:
        return chat_engine.patch_to_task(store, tid, req.patch,
                                        anchor=req.node_id, query=req.query)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'")) from exc


@app.delete("/api/chat/sessions/{sid}")
def chat_session_delete(sid: str) -> dict:
    if not chat_store.delete(sid):
        raise HTTPException(404, f"会话不存在：{sid}")
    return {"deleted": sid}


# ---------------- 模型服务与三段式 AI 生成 ----------------

@app.get("/api/model/status")
def model_status() -> dict:
    """前端据此决定 AI 入口可用性与「模型服务」面板回显（密钥只回打码值）。"""
    return llm.status()


@app.post("/api/model/settings")
def model_settings(req: ModelSettingsRequest) -> dict:
    """保存页面内模型配置，逐字段回落环境变量，改完立即生效、不必重启服务。"""
    return llm.save_settings(req.model_dump())


@app.post("/api/model/settings/clear")
def model_settings_clear() -> dict:
    return llm.clear_settings()


@app.post("/api/model/test")
def model_test() -> dict:
    """用一次极小的真实调用验证 Base URL / Key / 模型名是否可用。"""
    return llm.test_connection()


def _materials_for(req: AIGenerateRequest) -> list[dict[str, str]]:
    """上传文档 AI 分析的材料入口：直接文本，或本地已落盘资料（含 PDF/DOCX/图片适配层）。"""
    if req.text.strip():
        return [{"name": req.topic.strip() or "粘贴材料", "text": req.text.strip()}]
    if req.path.strip():
        p = Path(_absolute(req.path))
        if not p.is_file():
            raise HTTPException(404, f"找不到资料：{req.path}")
        try:
            blocks, meta = parse_file(str(p))
        except Exception as exc:
            raise HTTPException(400, f"资料解析失败：{exc}") from exc
        return blocks_to_materials(blocks, str(meta.get("source") or p.name))
    return []


def _ai_generate(req: AIGenerateRequest, on_stage=None) -> dict:
    """AI 生成与本地解析共用同一条后续流水线，产物形状与 /api/tasks 一致。"""
    topic = (req.topic or req.prompt or "").strip()
    if not topic:
        raise HTTPException(400, "请填写主题或提示词")
    materials = _materials_for(req)
    params = {**req.params, "shape": req.shape}
    try:
        res = generate_tree(topic, materials, req.shape, params,
                            deep=req.deep, detail=req.detail, on_stage=on_stage)
    except GenerationFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    structure = res["root"].to_dict()
    layout = res["layout"].to_dict()
    source = (f"AI 文档分析：{res['meta']['source']}" if materials
              else f"AI 主题生成：{topic}")
    tid = TaskStore.new_id()
    g = res["generation"]
    store.save(tid, source, res["params"], structure, layout,
               res["layout"].metrics, res["merge_log"],
               res["references"], res["knowledge_hits"], g)
    # 生成导图本身就是一轮对话：把用户提示词与四段式各阶段结果写成会话首轮，
    # 之后用户可在「对话」页基于这张图连续追问（复用 genai-mindmap 的多轮上下文范式）。
    sid = chat_store.create(tid, f"生成对话：{topic[:20]}")["id"]
    conv = g.get("conversation") or []
    if conv:
        chat_store.add_message(sid, "user", str(conv[0].get("content") or topic))
    lines = [f"[{s['stage']}] {s['detail']}" for s in g.get("stages", [])
             if not (s["stage"] == "④ 参考链接" and "本次实时收到" in s["detail"])]
    hits = (g.get("external") or {}).get("hits") or []
    if hits:
        lines.append(f"本次网页搜索并挂到节点的参考链接（{len(hits)} 条，"
                     f"其中国内信源 {sum(1 for h in hits if h.get('domestic'))} 条优先）：")
        lines += [f"- {h['title']} — {h['url']}" for h in hits]
    chat_store.add_message(sid, "assistant", "\n".join(lines))
    return {"id": tid, "source": source, "params": res["params"],
            "structure": structure, "layout": layout,
            "metrics": res["layout"].metrics, "merge_log": res["merge_log"],
            "references": res["references"], "knowledge_hits": res["knowledge_hits"],
            "generation": g, "chat_session_id": sid}


@app.post("/api/generate/prompt")
def generate_from_prompt(req: AIGenerateRequest) -> dict:
    """纯提示词 → 模型直接输出思维导图（无材料，不写伪造引文）。"""
    return _ai_generate(req)


@app.post("/api/generate/analyze")
def analyze_document(req: AIGenerateRequest) -> dict:
    """上传/粘贴文档的 AI 分析：材料解析 → 三段式生成 → 逐字引文核验。"""
    if not req.text.strip() and not req.path.strip():
        raise HTTPException(400, "请提供 text（粘贴材料）或 path（已上传文档路径）")
    return _ai_generate(req)


@app.post("/api/generate/stream")
def generate_stream(req: AIGenerateRequest) -> StreamingResponse:
    """SSE 版四段式生成：先推开始事件，再逐阶段推对话节点，最后一帧给完整任务。

    对齐 genai-mindmap 的 /api/agent/runs/stream：界面不会转圈到生成结束才出图。
    每个 stage 带 index/elapsed，前端可直接按顺序渲染成「生成对话」气泡，
    生成中断时 error 事件带最后阶段名，便于把失败也显示成一条对话节点。
    """
    q: queue.Queue = queue.Queue()
    result: dict = {}
    started = time.time()
    counter = [0]
    last_stage = [""]
    topic = (req.topic or req.prompt or "").strip()

    def on_stage(name: str, text: str) -> None:
        counter[0] += 1
        last_stage[0] = name
        q.put({"event": "stage", "stage": name, "detail": text,
               "index": counter[0], "elapsed": round(time.time() - started, 2)})

    def work() -> None:
        try:
            result["data"] = _ai_generate(req, on_stage)
        except HTTPException as exc:
            result["error"] = str(exc.detail)
        except Exception as exc:  # noqa: BLE001
            result["error"] = str(exc)
        finally:
            q.put(None)

    threading.Thread(target=work, daemon=True).start()

    def events():
        yield ("event: start\ndata: " + json.dumps({
            "event": "start", "topic": topic, "shape": req.shape,
            "deep": req.deep, "detail": req.detail,
            "has_material": bool(req.text.strip() or req.path.strip()),
            "stages": ["① 骨架", "② 结构", "③ 说明", "④ 参考链接"],
        }, ensure_ascii=False) + "\n\n")
        while True:
            item = q.get()
            if item is None:
                break
            yield "event: stage\ndata: " + json.dumps(item, ensure_ascii=False) + "\n\n"
        if result.get("error"):
            yield ("event: error\ndata: " + json.dumps({
                "message": result["error"], "stage": last_stage[0],
                "index": counter[0]}, ensure_ascii=False) + "\n\n")
        else:
            yield ("event: done\ndata: " +
                   json.dumps(result["data"], ensure_ascii=False) + "\n\n")

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


# ---------------- 导图任务 ----------------

@app.post("/api/generate/knowledge")
def generate_from_knowledge(req: KnowledgeTaskRequest) -> dict:
    """直接把 AI 知识点库（含参考链接）作为资料生成导图。"""
    md = KB.to_markdown(req.direction)
    tmp = BACKEND / "data" / "knowledge_export.md"
    tmp.write_text(md, encoding="utf-8")
    params = {**req.params, "shape": req.shape}
    res = run_pipeline(str(tmp), params)
    tid = TaskStore.new_id()
    structure = res["root"].to_dict()
    layout = res["layout"].to_dict()
    store.save(tid, "AI 知识点导览（内置知识库）", res["params"], structure, layout,
               res["layout"].metrics, res["merge_log"],
               res["references"], res["knowledge_hits"])
    return {"id": tid, "source": "AI 知识点导览（内置知识库）", "params": res["params"],
            "structure": structure, "layout": layout,
            "metrics": res["layout"].metrics, "merge_log": res["merge_log"],
            "references": res["references"], "knowledge_hits": res["knowledge_hits"]}


@app.post("/api/tasks")
def create_task(req: CreateTask) -> dict:
    path = _absolute(req.path)
    if not os.path.isfile(path):
        raise HTTPException(404, f"找不到资料：{req.path}")
    try:
        res = run_pipeline(path, req.params)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    tid = TaskStore.new_id()
    structure = res["root"].to_dict()
    layout = res["layout"].to_dict()
    store.save(tid, res["meta"]["source"], res["params"], structure, layout,
               res["layout"].metrics, res["merge_log"],
               res["references"], res["knowledge_hits"])
    return {"id": tid, "source": res["meta"]["source"], "params": res["params"],
            "structure": structure, "layout": layout,
            "metrics": res["layout"].metrics, "merge_log": res["merge_log"],
            "references": res["references"], "knowledge_hits": res["knowledge_hits"]}


@app.get("/api/tasks")
def list_tasks() -> list[dict]:
    return store.list()


@app.get("/api/tasks/{tid}")
def get_task(tid: str) -> dict:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return t


@app.patch("/api/tasks/{tid}/nodes")
def edit_nodes(tid: str, req: EditRequest) -> dict:
    """前端编辑节点树后整体提交，服务端重排布局并持久化。"""
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    try:
        root = Node.from_dict(req.structure)
        layout = relayout(root, t["params"])
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    refs = collect_references(root)
    store.update_structure(tid, root.to_dict(), layout.to_dict(), layout.metrics)
    store.update_extras(tid, refs, t.get("knowledge_hits", []))
    return {"id": tid, "structure": root.to_dict(),
            "layout": layout.to_dict(), "metrics": layout.metrics,
            "references": refs}


@app.patch("/api/tasks/{tid}/shape")
def change_shape(tid: str, req: ShapeRequest) -> dict:
    """图型就地切换：只重算布局，不重新生成导图，节点自带的资料与溯源全部保留。"""
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    if req.shape not in ("mindmap", "flowchart", "fishbone"):
        raise HTTPException(400, f"不支持的图型：{req.shape}")
    params = {**t["params"], "shape": req.shape}
    try:
        layout = relayout(Node.from_dict(t["structure"]), params)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    store.update_shape(tid, params, layout.to_dict(), layout.metrics)
    return {"id": tid, "source": t["source"], "params": params,
            "structure": t["structure"], "layout": layout.to_dict(),
            "metrics": layout.metrics, "references": t["references"],
            "knowledge_hits": t.get("knowledge_hits", []),
            "merge_log": t["merge_log"]}


@app.post("/api/tasks/{tid}/link")
def link_knowledge(tid: str, req: LinkRequest) -> dict:
    """把 AI 知识点关联到指定节点（只关联知识点与说明，不注入知识库静态链接）。

    知识库与导图参考链接是两套逻辑：节点上的链接只来自网页搜索实时挂接。
    """
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    k = KB.get(req.knowledge_id)
    if not k:
        raise HTTPException(404, f"知识点不存在：{req.knowledge_id}")
    root = Node.from_dict(t["structure"])

    def walk(n: Node) -> bool:
        if n.id == req.node_id:
            n.knowledge = [k["id"]]
            n.note = k["summary"]
            return True
        return any(walk(c) for c in n.children)

    if not walk(root):
        raise HTTPException(404, f"节点不存在：{req.node_id}")
    layout = relayout(root, t["params"])
    refs = collect_references(root)
    hits = [{"node": req.node_id, "label": req.node_id, "knowledge": k["id"],
             "name": k["name"], "score": 1.0}]
    store.update_structure(tid, root.to_dict(), layout.to_dict(), layout.metrics)
    store.update_extras(tid, refs, t.get("knowledge_hits", []) + hits)
    return {"id": tid, "structure": root.to_dict(), "layout": layout.to_dict(),
            "metrics": layout.metrics, "references": refs}


@app.get("/api/tasks/{tid}/conversation")
def task_conversation(tid: str) -> dict:
    """「生成导图的对话」：四段式每轮的提示词/结果，以及可继续追问的会话 id。"""
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    g = t.get("generation") or {}
    sid = next((s["id"] for s in chat_store.list() if s["task_id"] == tid), "")
    return {"task_id": tid, "topic": g.get("topic", ""),
            "conversation": g.get("conversation", []),
            "stages": g.get("stages", []), "chat_session_id": sid}


@app.get("/api/tasks/{tid}/report")
def task_report(tid: str) -> dict:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return evaluate(t)


@app.get("/api/tasks/{tid}/radar")
def task_radar(tid: str, download: int = 0) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    svg = radar_svg(evaluate(t))
    if download:
        return _attachment(svg, _export_filename(t, "radar"), "image/svg+xml")
    return Response(svg, media_type="image/svg+xml")  # 页面内 <img> 仍内联展示


@app.get("/api/tasks/{tid}/report/markdown")
def task_report_markdown(tid: str) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return _attachment(to_report_markdown(evaluate(t)),
                       _export_filename(t, "report/markdown"), "text/markdown")


@app.get("/api/tasks/{tid}/references")
def task_references(tid: str) -> dict:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    refs = collect_references(Node.from_dict(t["structure"]))
    return {"total": len(refs), "projects": KB.projects, "references": refs}


@app.post("/api/tasks/{tid}/references/refresh")
def refresh_task_references(tid: str, req: RefreshReferencesRequest) -> dict:
    """对已有导图重新做一次「网页搜索 + 模型按候选编号挂接」，原地补上真实网页参考链接。"""
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    root = Node.from_dict(t["structure"])
    topic = req.query.strip() or str(root.label or t["source"])[:80]
    # 复用上次生成的英文检索方向与分支定向词，刷新不再退化成单方向中文检索
    gen = t.get("generation") or {}
    prev = gen.get("external") or {}
    node_terms = gen.get("node_terms") or {}
    pairs = prev.get("query_pairs") or []
    prev_queries = [str(p.get("query") or "") for p in pairs if str(p.get("query") or "")]
    branch_queries = {str(p["branch"]): str(p["query"]) for p in pairs
                      if str(p.get("branch") or "") and str(p.get("query") or "")}
    model_queries = ([req.query.strip()] if req.query.strip() else []) + prev_queries
    branches = [str(c.label) for c in root.children][:8]
    res = links.attach(root, topic, branches=branches, deep=req.deep,
                       model_queries=model_queries or None,
                       branch_queries=branch_queries, node_terms=node_terms,
                       limit=max(1, min(req.limit, 40)))
    refs = collect_references(root)
    # 重排布局让节点的参考链接角标（ref_count）跟着实时挂接结果更新
    layout = relayout(root, t["params"])
    store.update_structure(tid, root.to_dict(), layout.to_dict(), layout.metrics)
    store.update_extras(tid, refs, t["knowledge_hits"])
    return {"total": len(refs), "attached": res["attached"], "mode": res["mode"],
            "topic": topic, "references": refs, "external": res,
            "structure": root.to_dict(), "layout": layout.to_dict(),
            "metrics": layout.metrics}


@app.get("/api/tasks/{tid}/references/markdown")
def task_references_markdown(tid: str) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    refs = collect_references(Node.from_dict(t["structure"]))
    return _attachment(to_references_markdown(refs, KB.projects),
                       _export_filename(t, "references/markdown"), "text/markdown")


@app.get("/api/tasks/{tid}/svg")
def export_svg(tid: str) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return _attachment(to_svg(_layout_from_dict(t["layout"]), t["source"]),
                       _export_filename(t, "svg"), "image/svg+xml")


@app.get("/api/tasks/{tid}/markdown")
def export_markdown(tid: str) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return _attachment(to_markdown_outline(
        Node.from_dict(t["structure"]), t["source"],
        references=collect_references(Node.from_dict(t["structure"])),
        knowledge_hits=t.get("knowledge_hits", [])),
        _export_filename(t, "markdown"), "text/markdown")


@app.get("/api/tasks/{tid}/json")
def export_json(tid: str) -> Response:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, f"任务不存在：{tid}")
    return _attachment(json.dumps(t, ensure_ascii=False, indent=2),
                       _export_filename(t, "json"), "application/json")


if STATIC.exists() and any(STATIC.iterdir()):
    app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")
else:
    @app.get("/")
    def index() -> HTMLResponse:
        return HTMLResponse(
            "<h3>MindWeaver API 已启动</h3>"
            "<p>前端尚未构建：cd frontend &amp;&amp; npm install &amp;&amp; npm run build</p>"
            "<p>接口文档：<a href='/docs'>/docs</a></p>"
        )
