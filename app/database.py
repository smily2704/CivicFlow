"""SQLite persistence for CIVICFLOW (JSON-in-column storage, stdlib only)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from app import config

_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    session TEXT NOT NULL,
    seq INTEGER NOT NULL,
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dependencies (
    session TEXT NOT NULL,
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graphs (
    session TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
    session TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS replays (
    id TEXT PRIMARY KEY,
    session TEXT,
    data TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS drifts (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:12]


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.db_path()), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _LOCK, _connect() as conn:
        conn.executescript(_SCHEMA)


def _insert(table: str, columns: dict[str, Any]) -> None:
    cols = ", ".join(columns)
    marks = ", ".join("?" for _ in columns)
    with _LOCK, _connect() as conn:
        conn.execute(f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({marks})", list(columns.values()))


def _select(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


# ---------------------------- traces -------------------------------------- #
def save_traces(session: str, traces: list[Any]) -> None:
    with _LOCK, _connect() as conn:
        conn.execute("DELETE FROM traces WHERE session = ?", (session,))
        for t in traces:
            data = t.model_dump() if hasattr(t, "model_dump") else t
            conn.execute(
                "INSERT INTO traces (session, seq, id, data) VALUES (?, ?, ?, ?)",
                (session, int(data.get("seq", 0)), data["id"], json.dumps(data)),
            )


def get_traces(session: str | None = None) -> list[dict[str, Any]]:
    if session:
        rows = _select("SELECT data FROM traces WHERE session = ? ORDER BY seq", (session,))
    else:
        rows = _select("SELECT data FROM traces ORDER BY session, seq")
    return [json.loads(r["data"]) for r in rows]


def latest_session() -> str | None:
    # ``seq`` restarts at 1 for every capture session, so ordering by it would
    # return an arbitrary (often stale) session. rowid reflects insertion order.
    rows = _select("SELECT session FROM traces ORDER BY rowid DESC LIMIT 1")
    if rows:
        return rows[0]["session"]
    rows = _select("SELECT session FROM graphs ORDER BY rowid DESC LIMIT 1")
    return rows[0]["session"] if rows else None


# ------------------------- dependencies ----------------------------------- #
def save_dependencies(session: str, deps: list[Any]) -> None:
    with _LOCK, _connect() as conn:
        conn.execute("DELETE FROM dependencies WHERE session = ?", (session,))
        for d in deps:
            data = d.model_dump() if hasattr(d, "model_dump") else d
            conn.execute(
                "INSERT INTO dependencies (session, id, data) VALUES (?, ?, ?)",
                (session, data["id"], json.dumps(data)),
            )


def get_dependencies(session: str | None = None) -> list[dict[str, Any]]:
    if session:
        rows = _select("SELECT data FROM dependencies WHERE session = ?", (session,))
    else:
        rows = _select("SELECT data FROM dependencies")
    return [json.loads(r["data"]) for r in rows]


# ---------------------------- graphs -------------------------------------- #
def save_graph(graph: Any) -> None:
    data = graph.model_dump() if hasattr(graph, "model_dump") else graph
    _insert("graphs", {"session": data["session"], "data": json.dumps(data)})


def get_graph(session: str | None = None) -> dict[str, Any] | None:
    if not session:
        session = latest_session()
    if not session:
        return None
    rows = _select("SELECT data FROM graphs WHERE session = ?", (session,))
    return json.loads(rows[0]["data"]) if rows else None


# --------------------------- clients -------------------------------------- #
def save_client(session: str, client: Any) -> None:
    data = client.model_dump() if hasattr(client, "model_dump") else client
    _insert("clients", {"session": session, "data": json.dumps(data), "created_at": time.time()})


def get_client(session: str | None = None) -> dict[str, Any] | None:
    if not session:
        session = latest_session()
    if not session:
        return None
    rows = _select("SELECT data FROM clients WHERE session = ? ORDER BY created_at DESC LIMIT 1", (session,))
    return json.loads(rows[0]["data"]) if rows else None


# --------------------------- replays -------------------------------------- #
def save_replay(report: Any, session: str | None = None) -> None:
    data = report.model_dump() if hasattr(report, "model_dump") else report
    _insert("replays", {"id": data["id"], "session": session, "data": json.dumps(data), "created_at": data["created_at"]})


def get_replays(limit: int = 10) -> list[dict[str, Any]]:
    rows = _select("SELECT data FROM replays ORDER BY created_at DESC LIMIT ?", (limit,))
    return [json.loads(r["data"]) for r in rows]


def latest_replay() -> dict[str, Any] | None:
    rows = _select("SELECT data FROM replays ORDER BY created_at DESC LIMIT 1")
    return json.loads(rows[0]["data"]) if rows else None


# ---------------------------- drifts -------------------------------------- #
def save_drift(report: Any) -> None:
    data = report.model_dump() if hasattr(report, "model_dump") else report
    _insert("drifts", {"id": data["id"], "data": json.dumps(data), "created_at": data["created_at"]})


def get_drifts(limit: int = 20) -> list[dict[str, Any]]:
    rows = _select("SELECT data FROM drifts ORDER BY created_at DESC LIMIT ?", (limit,))
    return [json.loads(r["data"]) for r in rows]
