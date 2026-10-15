"""Persistent log of every action Nova performs, with undo support (SRS SF-4)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# Undo handlers are registered by agents: kind -> function(data) -> message
_UNDO_HANDLERS: dict[str, Callable[[dict[str, Any]], str]] = {}


def register_undo(kind: str):
    def deco(fn: Callable[[dict[str, Any]], str]):
        _UNDO_HANDLERS[kind] = fn
        return fn

    return deco


@dataclass
class Action:
    id: int
    ts: float
    tool: str
    input: dict[str, Any]
    result: str
    ok: bool
    undo: dict[str, Any] | None
    undone: bool


class ActionLog:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                tool TEXT NOT NULL,
                input TEXT NOT NULL,
                result TEXT NOT NULL,
                ok INTEGER NOT NULL,
                undo TEXT,
                undone INTEGER NOT NULL DEFAULT 0
            )"""
        )
        self._db.commit()

    def record(
        self,
        tool: str,
        tool_input: dict[str, Any],
        result: str,
        ok: bool,
        undo: dict[str, Any] | None = None,
    ) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO actions (ts, tool, input, result, ok, undo) VALUES (?,?,?,?,?,?)",
                (
                    time.time(),
                    tool,
                    json.dumps(tool_input, ensure_ascii=False),
                    result[:4000],
                    int(ok),
                    json.dumps(undo, ensure_ascii=False) if undo else None,
                ),
            )
            self._db.commit()
            return cur.lastrowid

    def recent(self, limit: int = 50) -> list[Action]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, tool, input, result, ok, undo, undone FROM actions "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            Action(r[0], r[1], r[2], json.loads(r[3]), r[4], bool(r[5]),
                   json.loads(r[6]) if r[6] else None, bool(r[7]))
            for r in rows
        ]

    def undo_last(self) -> str:
        """Undo the most recent undoable action that hasn't been undone yet."""
        with self._lock:
            row = self._db.execute(
                "SELECT id, tool, undo FROM actions WHERE undo IS NOT NULL AND undone = 0 "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not row:
            return "There is nothing I can undo."
        action_id, tool, undo_json = row
        undo = json.loads(undo_json)
        handler = _UNDO_HANDLERS.get(undo.get("kind", ""))
        if handler is None:
            return f"I don't know how to undo '{tool}'."
        message = handler(undo)
        with self._lock:
            self._db.execute("UPDATE actions SET undone = 1 WHERE id = ?", (action_id,))
            self._db.commit()
        return message
