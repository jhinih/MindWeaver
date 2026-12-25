"""巩固练习与掌握度追踪：由知识点离线生成 3 道同类题并记录掌握状态。

思路借鉴 Bababoi-Learning-Machine 的「一道错题变三道同类题 + 掌握度追踪」，
但完全由规则模板与知识点库生成，不调用在线模型，结果可复现。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .knowledge import KB, KnowledgeBase
from .textutil import clean_obj


class PracticeEngine:
    def __init__(self, kb: KnowledgeBase | None = None) -> None:
        self.kb = kb or KB

    def _distractors(self, kid: str, field: str, n: int = 3) -> list[str]:
        pool: list[str] = []
        for k in self.kb.items:
            if k["id"] == kid:
                continue
            vals = k.get(field, [])
            if isinstance(vals, str):
                vals = [vals]
            for v in vals:
                if v and v not in pool:
                    pool.append(v)
        return pool[:n]

    def generate(self, kid: str, count: int = 3) -> dict:
        k = self.kb.get(kid)
        if not k:
            raise KeyError(f"知识点不存在：{kid}")
        others = self._distractors(kid, "key_tech", 3)
        tech = k["key_tech"][0] if k["key_tech"] else k["name"]
        questions: list[dict] = []

        # ① 概念判断：正确说法取自知识点摘要，干扰项取自其他知识点摘要
        wrong_summaries = self._distractors(kid, "summary", 3)
        options1 = [k["summary"]] + wrong_summaries
        # 固定顺序（按知识点 id 排序取干扰项），保证可复现
        questions.append({
            "qid": f"{kid}-Q1", "type": "single",
            "question": f"下列关于「{k['name']}」的说法，最符合知识点描述的是？",
            "options": options1, "answer_index": 0,
            "evidence": "依据知识点库 summary 字段",
            "explanation": (f"正确项即知识点库里「{k['name']}」的 summary 原句：{k['summary']}"
                            "其余选项取自其他知识点的摘要，是同类概念干扰项。"),
            "references": k["references"],
        })

        # ② 关键技术辨识
        options2 = [tech] + [o for o in others if o != tech][:3]
        questions.append({
            "qid": f"{kid}-Q2", "type": "single",
            "question": f"以下哪项属于「{k['name']}」的关键技术？",
            "options": options2, "answer_index": 0,
            "evidence": "依据知识点库 key_tech 字段",
            "explanation": (f"「{k['name']}」的关键技术为：{'、'.join(k['key_tech'])}。"
                            "干扰项来自其他知识点的 key_tech，归属不同方向。"),
            "references": k["references"],
        })

        # ③ 应用简答：关键词覆盖判定，附参考链接作为查证依据
        keywords = k["key_tech"][:2] + [k["name"]]
        ref_answer = k["summary"] + " 关键技术：" + "、".join(k["key_tech"]) + "。"
        questions.append({
            "qid": f"{kid}-Q3", "type": "short",
            "question": f"结合参考链接，简述「{k['name']}」解决什么问题、用到哪些关键技术。",
            "keywords": keywords,
            "reference_answer": ref_answer,
            "evidence": f"关键词覆盖判定（命中 {max(1, len(keywords) - 1)}/{len(keywords)} 个即合格，无在线模型）",
            "explanation": ("参考作答：" + ref_answer +
                            f"判定看是否覆盖关键词 {'、'.join(keywords)}，"
                            f"命中 {max(1, len(keywords) - 1)} 个及以上即合格；查证链接可核对出处。"),
            "references": k["references"],
        })
        return clean_obj({"knowledge": kid, "name": k["name"], "direction": k["direction"],
                          "offline": True,
                          "questions": questions[:max(1, min(count, 3))]})

    def check(self, kid: str, qid: str, answer, question_bank: dict | None = None) -> dict:
        bank = question_bank or self.generate(kid)
        q = next((x for x in bank["questions"] if x["qid"] == qid), None)
        if not q:
            raise KeyError(f"题目不存在：{qid}")
        keywords_hit: list[str] = []
        if q["type"] == "single":
            try:
                idx = int(answer)
            except (TypeError, ValueError):
                idx = -1
            correct = idx == q["answer_index"]
        else:
            text = str(answer or "")
            keywords_hit = [w for w in q.get("keywords", []) if w in text]
            correct = len(keywords_hit) >= max(1, len(q.get("keywords", [])) - 1)
        return clean_obj({"qid": qid, "type": q["type"], "correct": correct,
                "answer": q["options"][q["answer_index"]] if q["type"] == "single"
                else q.get("reference_answer", ""),
                "explanation": q.get("explanation", ""),
                "evidence": q.get("evidence", ""),
                "keywords": q.get("keywords", []), "keywords_hit": keywords_hit,
                "knowledge": kid, "name": bank.get("name", kid),
                "references": q["references"]})


class MasteryStore:
    """SQLite 记录知识点掌握状态；掌握度 = 正确次数 / 作答次数。"""

    def __init__(self, db_path: str) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS mastery (
                knowledge_id TEXT PRIMARY KEY,
                attempts INTEGER NOT NULL,
                correct INTEGER NOT NULL,
                updated_at REAL NOT NULL
            )"""
        )
        self.conn.commit()

    def record(self, kid: str, correct: bool) -> dict:
        row = self.conn.execute("SELECT * FROM mastery WHERE knowledge_id=?", (kid,)).fetchone()
        attempts = (row["attempts"] if row else 0) + 1
        hits = (row["correct"] if row else 0) + (1 if correct else 0)
        self.conn.execute("INSERT OR REPLACE INTO mastery VALUES (?,?,?,?)",
                          (kid, attempts, hits, time.time()))
        self.conn.commit()
        return {"knowledge_id": kid, "attempts": attempts, "correct": hits,
                "mastery": round(hits / attempts, 4),
                "status": "已掌握" if hits / attempts >= 0.8 and attempts >= 2
                          else "巩固中" if attempts >= 1 else "未学习"}

    def all(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM mastery ORDER BY knowledge_id").fetchall()
        return [{"knowledge_id": r["knowledge_id"], "attempts": r["attempts"],
                 "correct": r["correct"], "mastery": round(r["correct"] / r["attempts"], 4),
                 "status": "已掌握" if r["correct"] / r["attempts"] >= 0.8 and r["attempts"] >= 2
                           else "巩固中"} for r in rows]

    def stats(self, kb: KnowledgeBase | None = None) -> dict:
        base = kb or KB
        rows = self.all()
        by_dir: dict[str, list[float]] = {}
        for r in rows:
            k = base.get(r["knowledge_id"])
            if k:
                by_dir.setdefault(k["direction"], []).append(r["mastery"])
        return {
            "practiced": len(rows),
            "total_knowledge": len(base.items),
            "coverage": round(len(rows) / len(base.items), 4),
            "mastered": sum(1 for r in rows if r["status"] == "已掌握"),
            "average_mastery": round(sum(r["mastery"] for r in rows) / len(rows), 4) if rows else 0.0,
            "per_direction": {d: round(sum(v) / len(v), 4) for d, v in by_dir.items()},
        }

    def close(self) -> None:
        self.conn.close()


def to_practice_markdown(bank: dict) -> str:
    lines = [f"# {bank['name']}（{bank['knowledge']}）巩固练习", ""]
    for i, q in enumerate(bank["questions"], 1):
        lines.append(f"## {i}. {q['question']}")
        if q["type"] == "single":
            for j, o in enumerate(q["options"]):
                lines.append(f"- {'ABCD'[j]}. {o}")
        else:
            lines.append("参考答案：" + q["reference_answer"])
        lines.append("查证链接：" + "、".join(r["url"] for r in q["references"]))
        lines.append("")
    return "\n".join(lines)
