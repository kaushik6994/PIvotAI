"""Small, transactional SQLite store with a persisted FTS5 retrieval index."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid4())


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


DEFAULT_POLICY = {
    "name": "Knowledge quality standard",
    "threshold": 85,
    "revision": 1,
    "rules": [
        {"id": "purpose", "name": "Explain the purpose", "description": "State why this document exists and what it helps the reader do.", "kind": "required_section", "value": "Purpose", "weight": 20, "critical": True, "enabled": True},
        {"id": "scope", "name": "Define the scope", "description": "Make the intended audience and boundaries clear.", "kind": "required_section", "value": "Scope", "weight": 15, "critical": False, "enabled": True},
        {"id": "owner", "name": "Name a document owner", "description": "Include Owner: followed by an accountable person or team.", "kind": "required_text", "value": "Owner:", "weight": 20, "critical": True, "enabled": True},
        {"id": "procedure", "name": "Include an actionable procedure", "description": "Describe concrete steps that a reader can follow.", "kind": "required_section", "value": "Procedure", "weight": 20, "critical": True, "enabled": True},
        {"id": "detail", "name": "Provide enough context", "description": "Use at least 120 words so the knowledge base contains useful context.", "kind": "min_words", "value": "120", "weight": 15, "critical": False, "enabled": True},
        {"id": "no-placeholder", "name": "Resolve unfinished notes", "description": "Remove the placeholder TBD and supply confirmed information where needed.", "kind": "forbidden_text", "value": "TBD", "weight": 10, "critical": True, "enabled": True},
    ],
}


class Database:
    def __init__(self, directory: Path):
        self.directory = directory
        self.path = directory / "pivotai.sqlite3"

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=10000")
        return con

    @contextmanager
    def session(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        con = self.connect()
        try:
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                con.commit()
        except BaseException:
            if write:
                con.rollback()
            raise
        finally:
            con.close()

    def initialize(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS policy_drafts (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL,
                    UNIQUE(document_id, chunk_index)
                );
                CREATE INDEX IF NOT EXISTS chunks_document_id ON chunks(document_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    id UNINDEXED, document_id UNINDEXED, title, text, tokenize='unicode61'
                );
                CREATE TRIGGER IF NOT EXISTS chunks_delete AFTER DELETE ON chunks BEGIN
                    DELETE FROM chunks_fts WHERE id=old.id;
                END;
                CREATE TRIGGER IF NOT EXISTS chunks_insert AFTER INSERT ON chunks BEGIN
                    INSERT INTO chunks_fts(id,document_id,title,text) VALUES(new.id,new.document_id,new.title,new.text);
                END;
                CREATE TABLE IF NOT EXISTS activity (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL
                );
            """)
            default = {**DEFAULT_POLICY, "updated_at": now()}
            con.execute("INSERT OR IGNORE INTO policy(id,data) VALUES(1,?)", (encode(default),))
        self.path.chmod(0o600)


def get_policy(con: sqlite3.Connection) -> dict:
    return json.loads(con.execute("SELECT data FROM policy WHERE id=1").fetchone()["data"])


def get_document(con: sqlite3.Connection, document_id: str) -> dict | None:
    row = con.execute("SELECT data FROM documents WHERE id=?", (document_id,)).fetchone()
    return json.loads(row["data"]) if row else None


def all_documents(con: sqlite3.Connection, status: str | None = None) -> list[dict]:
    if status:
        rows = con.execute("SELECT data FROM documents WHERE status=? ORDER BY updated_at DESC", (status,))
    else:
        rows = con.execute("SELECT data FROM documents ORDER BY updated_at DESC")
    return [json.loads(row["data"]) for row in rows]


def put_document(con: sqlite3.Connection, doc: dict) -> None:
    con.execute(
        "INSERT INTO documents(id,data,status,updated_at) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,status=excluded.status,updated_at=excluded.updated_at",
        (doc["id"], encode(doc), doc["status"], doc["updated_at"]),
    )


def audit(con: sqlite3.Connection, action: str, title: str, detail: str, document_id: str | None = None) -> None:
    event = {"id": new_id(), "action": action, "document_id": document_id, "title": title, "detail": detail, "created_at": now()}
    con.execute("INSERT INTO activity(data) VALUES(?)", (encode(event),))


def invalidate(doc: dict) -> dict:
    return {**doc, "status": "draft", "score": None, "policy_revision": None, "evaluation": None, "ingested_at": None, "updated_at": now()}
