"""AI 知识点库：七方向知识点、真实参考链接、离线检索与出处问答。

数据来源：backend/data/ai_knowledge.json（按课程选题简介七大方向整理）。
检索完全用标准库实现（字符 bigram + TF-IDF 余弦），不调用任何在线模型。
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from .textutil import clean_obj, decode_entities

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data" / "ai_knowledge.json"


def _grams(text: str) -> Counter:
    """中文按字符 bigram、英文/数字按词元切分，得到可比较的词袋。"""
    s = (text or "").lower()
    tokens = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", s)
    c: Counter = Counter()
    for t in tokens:
        if re.match(r"[a-z0-9]+", t):
            c["w:" + t] += 1
        else:
            c["c:" + t] += 1
    chars = [t for t in tokens if re.match(r"[\u4e00-\u9fff]", t)]
    for a, b in zip(chars, chars[1:]):
        c["b:" + a + b] += 1
    return c


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


class KnowledgeBase:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_DATA
        # 历史收藏可能带网页源的 HTML 实体，载入即清洗，练习/问答/导出不再出现乱码
        self.data = clean_obj(json.loads(self.path.read_text(encoding="utf-8")))
        self._reindex()

    def _reindex(self) -> None:
        """增删改后重建内存索引：检索、问答、练习、评测共用同一份实例。"""
        self.items: list[dict] = self.data["knowledge"]
        self.by_id = {k["id"]: k for k in self.items}
        self.dir_by_id = {d["id"]: d for d in self.data["directions"]}
        self.projects: list[dict] = self.data["reference_projects"]
        self._vecs = {k["id"]: _grams(self._text(k)) for k in self.items}
        # 文档频率用于 IDF 加权，稀疏但确定
        df: Counter = Counter()
        for v in self._vecs.values():
            for term in v:
                df[term] += 1
        n = len(self.items)
        self._idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}

    @staticmethod
    def _text(k: dict) -> str:
        return " ".join([
            k["name"], k.get("summary", ""), " ".join(k.get("key_tech", [])),
            k.get("direction", ""), " ".join(k.get("related", [])),
        ])

    def _weighted(self, v: Counter) -> dict:
        return {t: c * self._idf.get(t, 1.0) for t, c in v.items()}

    def directions(self) -> list[dict]:
        counts = Counter(k["direction"] for k in self.items)
        return [{**d, "count": counts[d["id"]]} for d in self.data["directions"]]

    def get(self, kid: str) -> dict | None:
        return self.by_id.get(kid)

    def related(self, kid: str) -> list[dict]:
        k = self.by_id.get(kid)
        if not k:
            return []
        ids = set(k.get("related", [])) | set(k.get("prerequisites", []))
        ids |= {o["id"] for o in self.items if kid in o.get("related", [])}
        return [self.by_id[i] for i in sorted(ids) if i in self.by_id and i != kid]

    def list_items(self, direction: str | None = None, query: str = "",
                   difficulty: int | None = None) -> list[dict]:
        out = self.items
        if direction:
            out = [k for k in out if k["direction"] == direction]
        if difficulty is not None:
            out = [k for k in out if k["difficulty"] == difficulty]
        if query.strip():
            q = query.strip().lower()
            out = [k for k in out if q in self._text(k).lower() or q in k["id"].lower()]
        return out

    def _score(self, query: str, k: dict) -> float:
        qv = self._weighted(_grams(query))
        dv = self._weighted(self._vecs[k["id"]])
        base = _cosine(qv, Counter(dv))
        bonus = 0.0
        ql = query.lower()
        if ql and ql in k["name"].lower():
            bonus += 0.45
        for t in k.get("key_tech", []):
            if ql and ql in t.lower():
                bonus += 0.15
        return min(1.0, base + bonus)

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        scored = [{"score": round(self._score(query, k), 4), **k} for k in self.items]
        scored.sort(key=lambda x: (-x["score"], x["id"]))
        return [s for s in scored[:top_k] if s["score"] > 0]

    def answer(self, query: str, top_k: int = 3) -> dict:
        """离线检索式问答：返回命中知识点、证据片段与真实参考链接。"""
        hits = self.search(query, top_k)
        return {
            "question": query,
            "offline": True,
            "strategy": "字符 bigram + TF-IDF 余弦稀疏检索（无在线模型）",
            "hits": [
                {
                    "id": h["id"], "name": h["name"], "score": h["score"],
                    "direction": h["direction"],
                    "direction_name": self.dir_by_id[h["direction"]]["name"],
                    "evidence": h["summary"],
                    "key_tech": h["key_tech"],
                    "references": h["references"],
                    "projects": h["projects"],
                }
                for h in hits
            ],
        }

    def references(self) -> dict:
        """全部参考链接总表：知识点文献 + 5 个课程参考项目。"""
        seen: dict[str, dict] = {}
        for k in self.items:
            for r in k["references"]:
                key = r["url"]
                if key not in seen:
                    seen[key] = {**r, "knowledge": [], "directions": set()}
                seen[key]["knowledge"].append(k["id"] + " " + k["name"])
                seen[key]["directions"].add(k["direction"])
        links = []
        for r in seen.values():
            item = {
                "title": r["title"], "url": r["url"], "type": r["type"],
                "knowledge": r["knowledge"],
                "directions": sorted(r["directions"]),
            }
            for k in self.META_KEYS:
                if r.get(k) not in (None, ""):
                    item[k] = r[k]
            links.append(item)
        links.sort(key=lambda x: x["url"])
        return {
            "total_links": len(links),
            "total_knowledge": len(self.items),
            "total_projects": len(self.projects),
            "directions": self.directions(),
            "projects": self.projects,
            "links": links,
        }

    def stats(self) -> dict:
        refs = self.references()
        by_dir = Counter(k["direction"] for k in self.items)
        types = Counter(r["type"] for r in refs["links"])
        return {
            "knowledge_count": len(self.items),
            "direction_count": len(self.data["directions"]),
            "reference_link_count": refs["total_links"],
            "reference_project_count": len(self.projects),
            "reference_types": dict(types),
            "per_direction": {d["id"]: by_dir[d["id"]] for d in self.data["directions"]},
            "avg_references_per_item": round(
                sum(len(k["references"]) for k in self.items) / len(self.items), 3),
        }

    def to_markdown(self, direction: str | None = None) -> str:
        """把知识点库导出为可作为导图输入的 Markdown（含参考链接）。"""
        items = [k for k in self.items if not direction or k["direction"] == direction]
        lines = ["# AI 知识点导览（含参考链接）", ""]
        for d in self.data["directions"]:
            group = [k for k in items if k["direction"] == d["id"]]
            if not group:
                continue
            lines.append(f"## {d['name']}")
            lines.append(f"涉及技术：{d['tech']}。参考场景：{d['scene']}。")
            for k in group:
                lines.append(f"### {k['name']}（{k['id']}，难度 {k['difficulty']}）")
                lines.append(k["summary"])
                lines.append("关键技术：" + "、".join(k["key_tech"]) + "。")
                if k.get("prerequisites"):
                    lines.append("前置知识点：" + "、".join(k["prerequisites"]) + "。")
                if k.get("related"):
                    lines.append("关联知识点：" + "、".join(k["related"]) + "。")
                for r in k["references"]:
                    lines.append(f"- 参考链接：{r['title']} {r['url']}")
                lines.append("")
        lines.append("## 课程参考项目")
        for p in self.projects:
            lines.append(f"- {p['name']}：{p['url']}（{p['stack']}）")
            for b in p["borrow"]:
                lines.append(f"  - 可借鉴：{b}")
        return "\n".join(lines) + "\n"

    # ---------------- 知识库增删改查（页面管理用） ----------------

    ITEM_FIELDS = ("name", "summary", "direction", "difficulty", "key_tech",
                   "prerequisites", "related", "references", "projects")
    # 收藏自实时检索的链接保留出处元数据，界面据此标「⭐ 已收藏」，导出/练习查证也可用
    META_KEYS = ("origin", "source", "source_label", "collected_at",
                 "reason", "score", "snippet")

    def save(self) -> None:
        """原地持久化并重建索引；写失败不改动内存状态。"""
        text = json.dumps(self.data, ensure_ascii=False, indent=2) + "\n"
        self.path.write_text(text, encoding="utf-8")
        self._reindex()

    @staticmethod
    def _as_list(v: Any) -> list[str]:
        if v is None or v == "":
            return []
        if isinstance(v, str):
            return [x.strip() for x in re.split(r"[,，、;；\n]", v) if x.strip()]
        return [str(x).strip() for x in v if str(x).strip()]

    def _normalize_item(self, payload: dict, base: dict | None = None) -> dict:
        out = dict(base) if base else {"id": "", "name": "", "summary": "",
                                      "direction": "", "difficulty": 2,
                                      "key_tech": [], "prerequisites": [],
                                      "related": [], "references": [], "projects": []}
        for f in self.ITEM_FIELDS:
            if f not in payload or payload[f] is None:
                continue
            v = payload[f]
            if f in ("name", "summary", "direction"):
                out[f] = decode_entities(v).strip()
            elif f == "difficulty":
                try:
                    out[f] = max(1, min(3, int(v)))
                except (TypeError, ValueError) as exc:
                    raise ValueError("难度必须是 1–3 的整数") from exc
            elif f == "references":
                refs = []
                for r in (v if isinstance(v, list) else [v]):
                    if isinstance(r, str):
                        r = {"title": r, "url": r}
                    refs.append(self._ref(r))
                out[f] = refs
            else:
                out[f] = [decode_entities(x) for x in self._as_list(v)]
        if not out["name"]:
            raise ValueError("知识点名称不能为空")
        if not out["summary"]:
            raise ValueError("知识点摘要不能为空")
        if out["direction"] not in self.dir_by_id:
            raise ValueError(f"方向不存在：{out['direction']}")
        return out

    def next_id(self) -> str:
        nums = [int(k["id"][1:]) for k in self.items
                if re.fullmatch(r"K\d+", k["id"])]
        return f"K{(max(nums) + 1) if nums else 1:02d}"

    def add_item(self, payload: dict) -> dict:
        item = self._normalize_item(payload)
        kid = str(payload.get("id") or "").strip() or self.next_id()
        if not re.fullmatch(r"K\d+", kid):
            raise ValueError("知识点 ID 形如 K43")
        if kid in self.by_id:
            raise ValueError(f"知识点 ID 已存在：{kid}")
        item["id"] = kid
        self.items.append(item)
        try:
            self.save()
        except Exception:
            self.items.remove(item)
            self._reindex()
            raise
        return dict(item)

    def update_item(self, kid: str, payload: dict) -> dict:
        item = self.by_id.get(kid)
        if not item:
            raise KeyError(f"知识点不存在：{kid}")
        updated = self._normalize_item(payload, item)
        if "id" in payload and str(payload["id"]).strip() != kid:
            raise ValueError("知识点 ID 不可修改")
        self.by_id[kid] = updated
        idx = next(i for i, k in enumerate(self.items) if k["id"] == kid)
        self.items[idx] = updated
        self.save()
        return dict(updated)

    def delete_item(self, kid: str) -> dict:
        item = self.by_id.get(kid)
        if not item:
            raise KeyError(f"知识点不存在：{kid}")
        self.data["knowledge"] = [k for k in self.items if k["id"] != kid]
        for k in self.data["knowledge"]:
            for f in ("related", "prerequisites"):
                if f in k:
                    k[f] = [x for x in k[f] if x != kid]
        self.save()
        return {"deleted": kid, "name": item["name"]}

    @classmethod
    def _ref(cls, ref: dict) -> dict:
        if not isinstance(ref, dict) or not str(ref.get("url", "")).strip():
            raise ValueError("参考链接必须带 url")
        out = {"title": decode_entities(ref.get("title") or ref["url"]).strip(),
               "url": decode_entities(ref["url"]).strip(),
               "type": decode_entities(ref.get("type") or "doc").strip()}
        for k in cls.META_KEYS:
            if ref.get(k) not in (None, ""):
                out[k] = decode_entities(ref[k]) if isinstance(ref[k], str) else ref[k]
        return out

    def add_reference(self, kid: str, ref: dict) -> dict:
        item = self.by_id.get(kid)
        if not item:
            raise KeyError(f"知识点不存在：{kid}")
        r = self._ref(ref)
        if any(x["url"] == r["url"] for x in item["references"]):
            raise ValueError(f"参考链接已存在：{r['url']}")
        item["references"].append(r)
        self.save()
        return r

    def update_reference(self, kid: str, url: str, ref: dict) -> dict:
        item = self.by_id.get(kid)
        if not item:
            raise KeyError(f"知识点不存在：{kid}")
        r = self._ref(ref)
        idx = next((i for i, x in enumerate(item["references"]) if x["url"] == url), None)
        if idx is None:
            raise KeyError(f"参考链接不存在：{url}")
        if r["url"] != url and any(x["url"] == r["url"] for x in item["references"]):
            raise ValueError(f"参考链接已存在：{r['url']}")
        item["references"][idx] = r
        self.save()
        return r

    def delete_reference(self, kid: str, url: str) -> dict:
        item = self.by_id.get(kid)
        if not item:
            raise KeyError(f"知识点不存在：{kid}")
        before = len(item["references"])
        item["references"] = [x for x in item["references"] if x["url"] != url]
        if len(item["references"]) == before:
            raise KeyError(f"参考链接不存在：{url}")
        self.save()
        return {"deleted": url, "knowledge": kid}

    def add_direction(self, payload: dict) -> dict:
        did = str(payload.get("id") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", did):
            raise ValueError("方向 ID 只能用小写字母、数字与下划线，且以字母开头")
        if did in self.dir_by_id:
            raise ValueError(f"方向已存在：{did}")
        d = {"id": did, "name": str(payload.get("name") or did).strip(),
             "tech": str(payload.get("tech") or "").strip(),
             "scene": str(payload.get("scene") or "").strip()}
        self.data["directions"].append(d)
        self.save()
        return d

    def update_direction(self, did: str, payload: dict) -> dict:
        d = self.dir_by_id.get(did)
        if not d:
            raise KeyError(f"方向不存在：{did}")
        for f in ("name", "tech", "scene"):
            if f in payload and payload[f] is not None:
                d[f] = str(payload[f]).strip()
        self.save()
        return dict(d)

    def delete_direction(self, did: str) -> dict:
        d = self.dir_by_id.get(did)
        if not d:
            raise KeyError(f"方向不存在：{did}")
        used = [k["id"] for k in self.items if k["direction"] == did]
        if used:
            raise ValueError(f"该方向仍有 {len(used)} 个知识点（{', '.join(used[:5])}），不能删除")
        self.data["directions"] = [x for x in self.data["directions"] if x["id"] != did]
        self.save()
        return {"deleted": did, "name": d["name"]}

    # ---------------- 从实时检索结果「选择性收藏」成知识库 ----------------

    def collect_hit(self, hit: dict, knowledge_id: str = "",
                    direction: str = "", name: str = "") -> dict:
        """知识库的增量来源：只接受 external.search 返回的真实候选，用户点收藏才入库。

        knowledge_id 为空 → 用命中标题/摘要新建一个知识点（打 origin=collected），
        否则把这条链接追加到已有知识点下；两者都走既有 save/索引与 CRUD 通道。
        """
        url = str(hit.get("url") or "").strip()
        if not url.startswith("http"):
            raise ValueError("只能收藏实时检索返回的真实链接")
        title = decode_entities(hit.get("title") or url).strip()[:160]
        snippet = decode_entities(hit.get("snippet") or "").strip()
        source = str(hit.get("source") or "").strip()
        source_label = decode_entities(hit.get("source_label") or source or "外部检索").strip()
        ref = self._ref({
            "title": title, "url": url, "type": str(hit.get("type") or "doc"),
            "origin": "collected", "source": source, "source_label": source_label,
            "collected_at": datetime.now().isoformat(timespec="seconds"),
            "reason": str(hit.get("reason") or f"收藏自 {source_label} 实时检索"),
            "score": hit.get("score", 0), "snippet": snippet[:300],
        })
        if knowledge_id:
            item = self.by_id.get(knowledge_id)
            if not item:
                raise KeyError(f"知识点不存在：{knowledge_id}")
            if any(x["url"] == url for x in item["references"]):
                raise ValueError(f"该资料已在知识点 {knowledge_id} 中：{url}")
            item["references"].append(ref)
            try:
                self.save()
            except Exception:
                item["references"].remove(ref)
                self._reindex()
                raise
            return {"mode": "existing", "knowledge": dict(item), "reference": ref}

        did = direction.strip() if isinstance(direction, str) else ""
        if not did:
            did = self.data["directions"][0]["id"] if self.data["directions"] else ""
        if did not in self.dir_by_id:
            raise ValueError(f"方向不存在：{did}")
        kid = self.next_id()
        item = self._normalize_item({
            "id": kid, "name": (decode_entities(name).strip() if isinstance(name, str) else "") or title[:40],
            "summary": (snippet or f"收藏自 {source_label} 的实时检索资料：{title}")[:200],
            "direction": did, "difficulty": 2, "key_tech": [], "prerequisites": [],
            "related": [], "references": [ref], "projects": [],
        })
        item["id"] = kid
        item["origin"] = "collected"
        item["collected_at"] = ref["collected_at"]
        self.items.append(item)
        try:
            self.save()
        except Exception:
            self.items.remove(item)
            self._reindex()
            raise
        return {"mode": "new", "knowledge": dict(item), "reference": ref}


KB = KnowledgeBase()
