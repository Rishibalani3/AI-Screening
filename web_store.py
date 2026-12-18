"""SQLite session store for the candidate web interview (Phase 2, local development and tests).

Purpose: keep each session, looked up only by the SHA-256 hash of its link token, and make every change one
transaction. The raw token is never stored. A hosted Postgres store can replace this class later.
"""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import time


SCHEMA_SQL = """CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    lease_id TEXT,
    lease_until REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
)"""


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Record:
    """One stored session. The lease marks the single request that may call the model for it."""

    def __init__(self, data, lease_id, lease_until):
        self.data, self.lease_id, self.lease_until = data, lease_id, lease_until

    @property
    def leased(self):
        return self.lease_id is not None and self.lease_until > time.time()


class SessionStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(SCHEMA_SQL)

    @contextmanager
    def _connect(self):
        # One short-lived connection per operation: safe with threads and after a restart.
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            yield connection
        finally:
            connection.close()

    def create(self, token, data):
        now = time.time()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO sessions (token_hash, data, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (hash_token(token), json.dumps(data, ensure_ascii=False), now, now))

    def load(self, token):
        """Return the Record for this token, or None."""
        with self._connect() as connection:
            return self._read(connection, token)

    @staticmethod
    def _read(connection, token):
        row = connection.execute("SELECT data, lease_id, lease_until FROM sessions WHERE token_hash = ?",
                                 (hash_token(token),)).fetchone()
        return Record(json.loads(row[0]), row[1], row[2]) if row else None

    @contextmanager
    def edit(self, token):
        """Read, change and save one session in a single write transaction (yields None if unknown).

        Nothing is saved if the block raises. Keep model calls outside: this blocks other writers."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                record = self._read(connection, token)
                yield record
                if record is not None:
                    connection.execute(
                        "UPDATE sessions SET data = ?, lease_id = ?, lease_until = ?, updated_at = ? "
                        "WHERE token_hash = ?",
                        (json.dumps(record.data, ensure_ascii=False), record.lease_id, record.lease_until,
                         time.time(), hash_token(token)))
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
