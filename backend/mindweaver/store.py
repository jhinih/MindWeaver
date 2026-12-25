"""任务持久化：SQLite 保存输入、参数、结构、布局与运行日志。"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path


class TaskStore:
    def __init__(self, db_path: str) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                params TEXT NOT NULL,
                structure TEXT NOT NULL,
                layout TEXT NOT NULL,
                metrics TEXT NOT NULL,
                merge_log TEXT NOT NULL,
                created_at REAL NOT NULL,
                log TEXT NOT NULL
            )"""
        )
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(tasks)")}
        for col in ("refs_data", "kb_hits", "generation_data"):
            if col not in cols:
                self.conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} TEXT NOT NULL DEFAULT '[]'")
        self.conn.commit()

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:12]

    def save(self, task_id: str, source: str, params: dict, structure: dict,
             layout: dict, metrics: dict, merge_log: list,
             references: list | None = None, knowledge_hits: list | None = None,
             generation: dict | None = None) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO tasks
               (id,source,params,structure,layout,metrics,merge_log,created_at,log,refs_data,kb_hits,generation_data)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, source, json.dumps(params, ensure_ascii=False),
             json.dumps(structure, ensure_ascii=False),
             json.dumps(layout, ensure_ascii=False),
             json.dumps(metrics, ensure_ascii=False),
             json.dumps(merge_log, ensure_ascii=False), time.time(), "pipeline ok",
             json.dumps(references or [], ensure_ascii=False),
             json.dumps(knowledge_hits or [], ensure_ascii=False),
             json.dumps(generation or {}, ensure_ascii=False)),
        )
        self.conn.commit()

    def _row(self, row) -> dict:
        return {
            "id": row["id"], "source": row["source"],
            "params": json.loads(row["params"]),
            "structure": json.loads(row["structure"]),
            "layout": json.loads(row["layout"]),
            "metrics": json.loads(row["metrics"]),
            "merge_log": json.loads(row["merge_log"]),
            "references": json.loads(row["refs_data"]),
            "knowledge_hits": json.loads(row["kb_hits"]),
            "generation": json.loads(row["generation_data"]) or None,
            "created_at": row["created_at"], "log": row["log"],
        }

    def get(self, task_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def list(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, source, created_at, metrics FROM tasks ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [{"id": r["id"], "source": r["source"],
                 "created_at": r["created_at"], "metrics": json.loads(r["metrics"])}
                for r in rows]

    def update_structure(self, task_id: str, structure: dict,
                         layout: dict, metrics: dict) -> None:
        self.conn.execute(
            "UPDATE tasks SET structure=?, layout=?, metrics=?, log=? WHERE id=?",
            (json.dumps(structure, ensure_ascii=False),
             json.dumps(layout, ensure_ascii=False),
             json.dumps(metrics, ensure_ascii=False), "edited + relayout ok", task_id),
        )
        self.conn.commit()

    def update_shape(self, task_id: str, params: dict, layout: dict,
                     metrics: dict) -> None:
        """只换图型与布局参数，不重建节点树：source_ref / refs / knowledge / note 全部保留。"""
        self.conn.execute(
            "UPDATE tasks SET params=?, layout=?, metrics=?, log=? WHERE id=?",
            (json.dumps(params, ensure_ascii=False),
             json.dumps(layout, ensure_ascii=False),
             json.dumps(metrics, ensure_ascii=False), "shape switched + relayout ok", task_id),
        )
        self.conn.commit()

    def update_extras(self, task_id: str, references: list, knowledge_hits: list) -> None:
        self.conn.execute("UPDATE tasks SET refs_data=?, kb_hits=? WHERE id=?",
                          (json.dumps(references, ensure_ascii=False),
                           json.dumps(knowledge_hits, ensure_ascii=False), task_id))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
