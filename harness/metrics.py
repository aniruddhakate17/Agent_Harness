"""Performance log: one row per model call, kept apart from the shop data so a reset keeps it."""
import sqlite3
import threading
import time
from pathlib import Path

from harness.model import ModelClient, ModelError, ModelReply

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, model TEXT, ok INTEGER, error TEXT,
    seconds REAL, load_seconds REAL, prompt_seconds REAL, output_seconds REAL,
    prompt_tokens INTEGER, output_tokens INTEGER);
CREATE INDEX IF NOT EXISTS calls_time ON calls (time);
"""
_COLUMNS = ("time", "model", "ok", "error", "seconds", "load_seconds", "prompt_seconds",
            "output_seconds", "prompt_tokens", "output_tokens")


class MetricsStore:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)

    def add(self, **row) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                f"INSERT INTO calls ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})",
                [row.get(c) for c in _COLUMNS])

    def calls(self, since: float = 0, limit: int = 1000) -> list[dict]:
        """The newest calls since a time, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM calls WHERE time >= ? ORDER BY id DESC LIMIT ?", (since, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]


class MeteredModel:
    """Wraps any model client and records how each call performed."""

    def __init__(self, inner: ModelClient, store: MetricsStore):
        self.inner, self.store, self.name = inner, store, inner.name
        self._started: float | None = None

    def busy_seconds(self) -> float | None:
        """How long the current call has been running, or None when idle."""
        started = self._started
        return None if started is None else round(time.perf_counter() - started, 1)

    def status(self) -> dict:
        return self.inner.status()

    def chat(self, messages: list[dict], tools: list[dict]) -> ModelReply:
        started, clock = time.time(), time.perf_counter()
        self._started = clock
        try:
            reply = self.inner.chat(messages, tools)
        except ModelError as exc:
            self.store.add(time=started, model=self.name, ok=0, error=str(exc), seconds=time.perf_counter() - clock)
            raise
        finally:
            self._started = None
        self.store.add(**{**reply.stats, "time": started, "model": self.name, "ok": 1,
                          "seconds": time.perf_counter() - clock})
        return reply
