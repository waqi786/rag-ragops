"""Ingestion manifest in SQLite. It is the source of truth for what has been
indexed, which prevents duplicate indexing when a file is re-uploaded or when
several ingestion workers scan the same folder.

Claims are atomic: a worker inserts a row with status 'processing' and only
proceeds if its insert succeeded (or it took over a stale claim with a
compare-and-swap update)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    collection   TEXT NOT NULL,
    doc_hash     TEXT NOT NULL,
    source_path  TEXT NOT NULL,
    status       TEXT NOT NULL,      -- processing | indexed | superseded | failed
    chunks       INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    claimed_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    PRIMARY KEY (collection, doc_hash)
);
CREATE INDEX IF NOT EXISTS idx_source ON documents (collection, source_path);
"""


class Manifest:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=30000")
        self._db.executescript(SCHEMA)

    def claim(
        self,
        collection: str,
        doc_hash: str,
        source_path: str,
        retry_failed: bool,
        stale_after_s: float,
    ) -> str:
        """Returns 'claimed', 'duplicate' (already indexed or in progress),
        or 'failed' (previously failed and retry is off)."""
        now = time.time()
        try:
            self._db.execute(
                "INSERT INTO documents (collection, doc_hash, source_path, status, claimed_at, updated_at)"
                " VALUES (?, ?, ?, 'processing', ?, ?)",
                (collection, doc_hash, source_path, now, now),
            )
            return "claimed"
        except sqlite3.IntegrityError:
            pass

        row = self._db.execute(
            "SELECT status, claimed_at FROM documents WHERE collection=? AND doc_hash=?",
            (collection, doc_hash),
        ).fetchone()
        status, claimed_at = row
        if status in ("indexed", "superseded"):
            return "duplicate"
        if status == "processing" and now - claimed_at < stale_after_s:
            return "duplicate"
        if status == "failed" and not retry_failed:
            return "failed"
        # Compare-and-swap: only one worker wins the takeover.
        cursor = self._db.execute(
            "UPDATE documents SET status='processing', claimed_at=?, updated_at=?, error=NULL"
            " WHERE collection=? AND doc_hash=? AND status=? AND claimed_at=?",
            (now, now, collection, doc_hash, status, claimed_at),
        )
        return "claimed" if cursor.rowcount == 1 else "duplicate"

    def finish(self, collection: str, doc_hash: str, status: str, chunks: int = 0, error: str | None = None) -> None:
        self._db.execute(
            "UPDATE documents SET status=?, chunks=?, error=?, updated_at=?"
            " WHERE collection=? AND doc_hash=?",
            (status, chunks, error, time.time(), collection, doc_hash),
        )

    def release(self, collection: str, doc_hash: str) -> None:
        """Drop an in-progress claim so the document is retried on the next scan."""
        self._db.execute(
            "DELETE FROM documents WHERE collection=? AND doc_hash=? AND status='processing'",
            (collection, doc_hash),
        )

    def indexed_hashes_for_path(self, collection: str, source_path: str, current_hash: str) -> list[str]:
        rows = self._db.execute(
            "SELECT doc_hash FROM documents WHERE collection=? AND source_path=?"
            " AND status='indexed' AND doc_hash<>?",
            (collection, source_path, current_hash),
        ).fetchall()
        return [r[0] for r in rows]

    def mark_superseded(self, collection: str, doc_hash: str) -> None:
        self._db.execute(
            "UPDATE documents SET status='superseded', updated_at=? WHERE collection=? AND doc_hash=?",
            (time.time(), collection, doc_hash),
        )

    def close(self) -> None:
        self._db.close()
