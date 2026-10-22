"""Shared SQLite database for agents that keep data (memory, reminders, clipboard)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from nova.config import DB_FILE

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_path: Path = DB_FILE

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at REAL NOT NULL,
    repeat TEXT NOT NULL DEFAULT 'none',
    kind TEXT NOT NULL DEFAULT 'reminder',
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS clipboard (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    copied_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS phone_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    posted_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS automations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    trigger TEXT NOT NULL,
    instruction TEXT NOT NULL,
    speak INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run REAL NOT NULL DEFAULT 0,
    last_result TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS app_usage (
    day TEXT NOT NULL,
    app TEXT NOT NULL,
    title TEXT NOT NULL,
    seconds INTEGER NOT NULL DEFAULT 0,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    PRIMARY KEY (day, app, title)
);
CREATE TABLE IF NOT EXISTS demos (
    name TEXT PRIMARY KEY,
    events TEXT NOT NULL,
    duration REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    model TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (day, model)
);
CREATE TABLE IF NOT EXISTS kg_entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    type TEXT NOT NULL DEFAULT 'thing',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kg_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES kg_entities(id) ON DELETE CASCADE,
    relation TEXT NOT NULL,
    object_id INTEGER NOT NULL REFERENCES kg_entities(id) ON DELETE CASCADE,
    detail TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    profile TEXT NOT NULL DEFAULT 'owner',
    source TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_log_at ON chat_log (at);
CREATE TABLE IF NOT EXISTS learned_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    request TEXT NOT NULL,
    words TEXT NOT NULL,
    steps TEXT NOT NULL,
    uses INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""

# Columns added after the first release (ALTER TABLE fails harmlessly when they already exist)
MIGRATIONS = [
    "ALTER TABLE memories ADD COLUMN profile TEXT NOT NULL DEFAULT 'owner'",  # family profiles
    "ALTER TABLE automations ADD COLUMN deliver TEXT NOT NULL DEFAULT 'pc'",  # pc | telegram
    # full-text index over chat_log (past-chat search); without FTS5 history.search falls back to LIKE
    "CREATE VIRTUAL TABLE IF NOT EXISTS chat_fts USING fts5(text, content='chat_log', content_rowid='id')",
]


def get_kv(key: str, default: str = "") -> str:
    rows = query("SELECT v FROM kv WHERE k = ?", (key,))
    return rows[0]["v"] if rows else default


def set_kv(key: str, value: str) -> None:
    execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (key, value))


def set_path(path: Path) -> None:
    """Point storage at another file (used by tests)."""
    global _conn, _path
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn, _path = None, Path(path)


def db() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            _path.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(_path, check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.executescript(SCHEMA)
            for sql in MIGRATIONS:
                try:
                    _conn.execute(sql)
                except sqlite3.OperationalError:
                    pass  # already applied
            _conn.commit()
        return _conn


def execute(sql: str, params: tuple = ()) -> sqlite3.Cursor:
    with _lock:
        cur = db().execute(sql, params)
        db().commit()
        return cur


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        return db().execute(sql, params).fetchall()
