"""Session persistence: one JSON blob per session in SQLite.

Sessions being run live in memory too (`LIVE`), so the SSE endpoint can tail
events while the agent thread mutates the same object. Writes go to SQLite at
the end of each run and after every user action.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone

from . import config
from .models import SessionState

_lock = threading.Lock()
LIVE: dict[str, SessionState] = {}


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(config.DB_PATH)
    c.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, json TEXT NOT NULL, updated TEXT NOT NULL)")
    return c


def save(state: SessionState) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)",
                  (state.id, state.model_dump_json(), datetime.now(timezone.utc).isoformat()))


def load(session_id: str) -> SessionState | None:
    if session_id in LIVE:
        return LIVE[session_id]
    with _lock, _conn() as c:
        row = c.execute("SELECT json FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return None
    st = SessionState.model_validate_json(row[0])
    st.running = False  # a crashed process can't still be running it
    return st


def recent(limit: int = 10) -> list[dict]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT id, updated FROM sessions ORDER BY updated DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r[0], "updated": r[1]} for r in rows]
