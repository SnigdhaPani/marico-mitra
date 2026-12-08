"""Durable storage for confirmed orders, call events and call replays.

- DATABASE_URL set (Render Postgres)  -> PostgreSQL: survives restarts, spin-downs and redeploys.
- not set (local laptop)              -> SQLite file output/marico.db.

One small table, records(kind, id, data JSON, updated_at), with (kind, id) as the primary key. That key is also the
duplicate guard: orders are stored with id = call_id, so a call can never produce two order rows, even if the
place-order step runs twice after an interrupted or repeated request.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

DEFAULT_SQLITE = (Path("/tmp/marico.db") if os.environ.get("VERCEL")      # read-only filesystem there
                  else Path(__file__).resolve().parent.parent / "output" / "marico.db")

_SCHEMA = ("CREATE TABLE IF NOT EXISTS records (kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, "
           "updated_at TEXT NOT NULL, PRIMARY KEY (kind, id))")


class Store:
    def __init__(self, url: str | None = None, sqlite_path: Path | None = None):
        self.url = url
        self.pg = bool(url and url.startswith(("postgres://", "postgresql://")))
        self.sqlite_path = Path(sqlite_path or DEFAULT_SQLITE)
        self._lock = threading.Lock()
        self._sq = None
        self._pgc = None
        with self._conn() as c:
            self._exec(c, _SCHEMA)

    # ---------------- connection helpers ----------------
    def _conn(self):
        if self.pg:
            # One long-lived connection per server process (a new TLS connection per query would add ~0.2 s each).
            import psycopg
            if self._pgc is None or self._pgc.closed or self._pgc.broken:
                self._pgc = psycopg.connect(self.url, autocommit=True, connect_timeout=10)
            return _NoClose(self._pgc)
        if self._sq is None:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self._sq = sqlite3.connect(self.sqlite_path, check_same_thread=False, isolation_level=None)
        return _NoClose(self._sq)

    def _exec(self, c, sql: str, args: tuple = ()):
        if self.pg:
            sql = sql.replace("?", "%s")
        with self._lock:
            try:
                cur = c.execute(sql, args)
            except Exception:
                if not self.pg:
                    raise
                # stale connection (database idled it out): reconnect once and retry
                import psycopg
                self._pgc = psycopg.connect(self.url, autocommit=True, connect_timeout=10)
                cur = self._pgc.execute(sql, args)
            return cur.fetchall() if cur.description else None

    # ---------------- API ----------------
    def put(self, kind: str, id: str, data: dict) -> None:
        """Insert or replace (used for replays, which grow turn by turn)."""
        with self._conn() as c:
            self._exec(c, "INSERT INTO records (kind, id, data, updated_at) VALUES (?, ?, ?, ?) "
                          "ON CONFLICT (kind, id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
                       (kind, id, json.dumps(data, ensure_ascii=False, default=str), _now()))

    def insert_once(self, kind: str, id: str, data: dict) -> dict:
        """Insert only if (kind, id) is new; otherwise return the record that is already there (idempotent)."""
        with self._conn() as c:
            self._exec(c, "INSERT INTO records (kind, id, data, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT (kind, id) DO NOTHING",
                       (kind, id, json.dumps(data, ensure_ascii=False, default=str), _now()))
        return self.get(kind, id)

    def get(self, kind: str, id: str) -> dict | None:
        with self._conn() as c:
            rows = self._exec(c, "SELECT data FROM records WHERE kind = ? AND id = ?", (kind, id))
        return json.loads(rows[0][0]) if rows else None

    def list(self, kind: str, limit: int | None = None) -> list[dict]:
        sql = "SELECT data FROM records WHERE kind = ? ORDER BY updated_at DESC, id DESC"
        args: tuple = (kind,)
        if limit:
            sql += " LIMIT ?"
            args = (kind, limit)
        with self._conn() as c:
            rows = self._exec(c, sql, args)
        return [json.loads(r[0]) for r in rows or []]

    def backend(self) -> str:
        return "postgres" if self.pg else "sqlite"


class _NoClose:
    """Lets the long-lived SQLite connection be used in a `with` block without being closed."""
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c

    def __exit__(self, *a):
        return False


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


_store: Store | None = None


def get() -> Store:
    global _store
    if _store is None:
        _store = Store(os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL"))
    return _store


def use(store: Store) -> None:
    """Tests: point the app at a specific store."""
    global _store
    _store = store
