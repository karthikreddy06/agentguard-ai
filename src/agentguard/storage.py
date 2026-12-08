"""SQLite persistence for metadata-only traces and shared Groq admission limits."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import stat
import time
from uuid import UUID

from .config import Settings
from .domain import Trace


class StorageError(Exception):
    """Storage errors only carry a safe, fixed message."""


class SQLiteStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        try:
            db = sqlite3.connect(self.path, timeout=5)
            try:
                with db:
                    yield db
            finally:
                db.close()
        except (sqlite3.Error, OSError):
            raise StorageError("Execution trace storage is unavailable.") from None

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initialize)

    def _initialize(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(descriptor)
            except FileExistsError:
                pass
            mode = self.path.lstat().st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise StorageError("The trace database must be an owner-only regular file.")
        except OSError:
            raise StorageError("Execution trace storage is unavailable.") from None
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS execution_traces (
                    trace_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    model TEXT,
                    provider TEXT,
                    outcome TEXT NOT NULL,
                    metadata TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS traces_started_at ON execution_traces(started_at);
                CREATE TABLE IF NOT EXISTS groq_reservations (
                    trace_id TEXT PRIMARY KEY,
                    reserved_at REAL NOT NULL,
                    tokens INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS reservations_timestamp ON groq_reservations(reserved_at);
                CREATE TABLE IF NOT EXISTS groq_pause (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    until_at REAL NOT NULL
                );
            """)

    async def ready(self) -> bool:
        return await asyncio.to_thread(self._ready)

    def _ready(self) -> bool:
        try:
            with self.connection() as db:
                db.execute("SELECT trace_id FROM execution_traces LIMIT 1").fetchone()
            return True
        except StorageError:
            return False

    async def write_trace(self, trace: Trace) -> None:
        await asyncio.to_thread(self._write_trace, trace)

    def _write_trace(self, trace: Trace) -> None:
        with self.connection() as db:
            db.execute("""
                INSERT INTO execution_traces VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (trace_id) DO UPDATE SET outcome=excluded.outcome, metadata=excluded.metadata
            """, (str(trace.trace_id), trace.started_at.isoformat(), trace.model, trace.provider,
                  trace.outcome, trace.model_dump_json()))

    async def read_trace(self, trace_id: UUID) -> Trace | None:
        return await asyncio.to_thread(self._read_trace, trace_id)

    def _read_trace(self, trace_id: UUID) -> Trace | None:
        with self.connection() as db:
            row = db.execute("SELECT metadata FROM execution_traces WHERE trace_id = ?", (str(trace_id),)).fetchone()
        return Trace.model_validate_json(row[0]) if row else None

    async def reserve_groq(self, trace_id: UUID, tokens: int, settings: Settings) -> str | None:
        return await asyncio.to_thread(self._reserve_groq, trace_id, tokens, settings)

    async def groq_minute_wait(self, tokens: int, settings: Settings) -> float:
        """Advise an evaluation scheduler without replacing atomic admission."""
        return await asyncio.to_thread(self._groq_minute_wait, tokens, settings)

    async def groq_budget_snapshot(self, settings: Settings) -> dict[str, int | bool]:
        return await asyncio.to_thread(self._groq_budget_snapshot, settings)

    def _groq_budget_snapshot(self, settings: Settings) -> dict[str, int | bool]:
        now = time.time()
        with self.connection() as db:
            pause = db.execute("SELECT until_at FROM groq_pause WHERE singleton=1").fetchone()
            minute_requests, minute_tokens, day_requests, day_tokens = db.execute("""
                SELECT count(CASE WHEN reserved_at > ? THEN 1 END),
                    coalesce(sum(CASE WHEN reserved_at > ? THEN tokens END), 0),
                    count(*), coalesce(sum(tokens), 0)
                FROM groq_reservations WHERE reserved_at > ?
            """, (now - 60, now - 60, now - 86_400)).fetchone()
        return {"paused": bool(pause and pause[0] > now),
                "minute_requests": max(0, settings.groq_rpm - minute_requests),
                "minute_tokens": max(0, settings.groq_tpm - minute_tokens),
                "day_requests": max(0, settings.groq_rpd - day_requests),
                "day_tokens": max(0, settings.groq_tpd - day_tokens)}

    def _groq_minute_wait(self, tokens: int, settings: Settings) -> float:
        if tokens > settings.groq_tpm or tokens > settings.groq_tpd:
            return 0.0
        now = time.time()
        with self.connection() as db:
            pause = db.execute("SELECT until_at FROM groq_pause WHERE singleton=1").fetchone()
            if pause and pause[0] > now:
                return 0.0
            rows = db.execute("SELECT reserved_at, tokens FROM groq_reservations WHERE reserved_at > ? ORDER BY reserved_at",
                              (now - 60,)).fetchall()
        count = len(rows)
        reserved = sum(row[1] for row in rows)
        wait = 0.0
        for timestamp, charge in rows:
            if count < settings.groq_rpm and reserved + tokens <= settings.groq_tpm:
                break
            count -= 1
            reserved -= charge
            wait = max(0.0, timestamp + 60.05 - now)
        return wait

    def _reserve_groq(self, trace_id: UUID, tokens: int, settings: Settings) -> str | None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            pause = db.execute("SELECT until_at FROM groq_pause WHERE singleton = 1").fetchone()
            if pause and pause[0] > now:
                return "provider_cooldown"
            db.execute("DELETE FROM groq_reservations WHERE reserved_at <= ?", (now - 86_400,))
            minute_requests, minute_tokens, day_requests, day_tokens = db.execute("""
                SELECT count(CASE WHEN reserved_at > ? THEN 1 END),
                    coalesce(sum(CASE WHEN reserved_at > ? THEN tokens END), 0),
                    count(*), coalesce(sum(tokens), 0)
                FROM groq_reservations
            """, (now - 60, now - 60)).fetchone()
            if minute_requests >= settings.groq_rpm or day_requests >= settings.groq_rpd:
                return "request_budget_exhausted"
            if minute_tokens + tokens > settings.groq_tpm or day_tokens + tokens > settings.groq_tpd:
                return "token_budget_exhausted"
            db.execute("INSERT INTO groq_reservations VALUES (?, ?, ?)", (str(trace_id), now, tokens))
        return None

    async def finalize_groq(self, trace_id: UUID, reported_tokens: int | None, pause_seconds: float) -> None:
        await asyncio.to_thread(self._finalize_groq, trace_id, reported_tokens, pause_seconds)

    def _finalize_groq(self, trace_id: UUID, reported_tokens: int | None, pause_seconds: float) -> None:
        with self.connection() as db:
            if reported_tokens is not None:
                db.execute("UPDATE groq_reservations SET tokens=max(tokens, ?) WHERE trace_id=?",
                           (reported_tokens, str(trace_id)))
            if pause_seconds > 0:
                db.execute("""
                    INSERT INTO groq_pause VALUES (1, ?)
                    ON CONFLICT (singleton) DO UPDATE SET until_at=max(groq_pause.until_at, excluded.until_at)
                """, (time.time() + pause_seconds,))
