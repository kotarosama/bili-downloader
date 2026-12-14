from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from .engine import Result
from .models import Request


@dataclass
class Job:
    id: str
    request: Request
    state: str
    message: str = ""


class Store:
    def __init__(self, path: Path):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS queue (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS history (
                id TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL,
                completed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
        """)

    def settings(self, fallback: dict) -> dict:
        return {**fallback, **{row["key"]: json.loads(row["value"])
                              for row in self.connection.execute("SELECT key, value FROM settings")}}

    def set(self, key: str, value) -> None:
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))

    def load_queue(self) -> list[Job]:
        with self.connection:
            self.connection.execute(
                "UPDATE queue SET state='cancelled', message=? WHERE state IN ('running', 'waiting')",
                ("前回の処理は中断されました。再試行で途中ファイルを使用します。",),
            )
        return [Job(row["id"], Request(**json.loads(row["request"])), row["state"], row["message"])
                for row in self.connection.execute("SELECT * FROM queue ORDER BY rowid")]

    def save_job(self, job: Job) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO queue VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET request=excluded.request, state=excluded.state, message=excluded.message
                """, (job.id, json.dumps(asdict(job.request)), job.state, job.message))

    def remove(self, job_id: str) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM queue WHERE id=?", (job_id,))

    def complete(self, job: Job, result: Result) -> None:
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO history (id, request, result) VALUES (?, ?, ?)",
                                    (job.id, json.dumps(asdict(job.request)), json.dumps(asdict(result))))
            self.connection.execute("DELETE FROM queue WHERE id=?", (job.id,))

    def history(self):
        rows = self.connection.execute("SELECT * FROM history ORDER BY completed DESC, rowid DESC")
        return [(row["id"], Request(**json.loads(row["request"])), Result(**json.loads(row["result"])), row["completed"])
                for row in rows]

    def delete_history(self, job_id: str):
        with self.connection:
            self.connection.execute("DELETE FROM history WHERE id=?", (job_id,))

    def close(self):
        self.connection.close()
