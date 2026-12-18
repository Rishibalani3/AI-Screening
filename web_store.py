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
# Added in P2-S2. A P2-S1 database is upgraded in place, and its sessions expire 7 days after creation.
ADDED_COLUMNS = {
    "meta": "TEXT NOT NULL DEFAULT '{}'",  # Server-side notes that never go into the transcript.
    "status": "TEXT",  # Copy of data.status, so sessions can be found by it.
    "application_no": "TEXT",
    "expires_at": "REAL",
    "finish_due": "REAL",  # When the review and sync should next be tried; NULL when nothing is due.
}
COLUMNS = "data, meta, lease_id, lease_until, application_no, expires_at, finish_due"


def hash_token(token):
    """The key of a session. Every other method takes this key, never the token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Record:
    """One stored session. The lease marks the single request that may do slow work for it."""

    def __init__(self, data, meta, lease_id, lease_until, application_no, expires_at, finish_due):
        self.data, self.meta = json.loads(data), json.loads(meta)
        self.lease_id, self.lease_until = lease_id, lease_until
        self.application_no, self.expires_at, self.finish_due = application_no, expires_at, finish_due

    @property
    def leased(self):
        return self.lease_id is not None and self.lease_until > time.time()

    @property
    def expired(self):
        """The candidate ran out of time: the link is past its expiry and the interview was not finished."""
        return self.data["status"] in {"not_started", "in_progress"} and time.time() >= self.expires_at

    def release(self):
        self.lease_id, self.lease_until = None, 0


class SessionStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as connection:
            connection.execute(SCHEMA_SQL)
            present = {row[1] for row in connection.execute("PRAGMA table_info(sessions)")}
            for name, definition in ADDED_COLUMNS.items():
                if name not in present:
                    connection.execute(f"ALTER TABLE sessions ADD COLUMN {name} {definition}")
            connection.execute("UPDATE sessions SET expires_at = created_at + 604800, "
                               "status = json_extract(data, '$.status') WHERE expires_at IS NULL")

    @contextmanager
    def _connect(self):
        # One short-lived connection per operation: safe with threads and after a restart.
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self):
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def create(self, key, data, expires_at, application_no=None, meta=None, may_replace=lambda record: True):
        """Add a session and cancel earlier ones for the same application, in one transaction.

        Returns False, changing nothing, when may_replace refuses one of the earlier sessions."""
        now = time.time()
        with self._transaction() as connection:
            earlier = [] if application_no is None else connection.execute(
                f"SELECT token_hash, {COLUMNS} FROM sessions WHERE application_no = ? AND status <> 'cancelled'",
                (application_no,)).fetchall()
            records = [(row[0], Record(*row[1:])) for row in earlier]
            if not all(may_replace(record) for _, record in records):
                return False
            for old_key, record in records:
                record.data["status"], record.finish_due = "cancelled", None
                record.release()
                self._write(connection, old_key, record)
            connection.execute(
                "INSERT INTO sessions (token_hash, data, meta, status, application_no, expires_at, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (key, json.dumps(data, ensure_ascii=False), json.dumps(meta or {}), data["status"],
                 application_no, expires_at, now, now))
            return True

    def load(self, key):
        """Return the Record for this key, or None."""
        with self._connect() as connection:
            return self._read(connection, key)

    @contextmanager
    def edit(self, key):
        """Read, change and save one session in a single write transaction (yields None if unknown).

        Nothing is saved if the block raises. Keep network calls outside: this blocks other writers."""
        with self._transaction() as connection:
            record = self._read(connection, key)
            yield record
            if record is not None:
                self._write(connection, key, record)

    def abandoned(self):
        """Keys of started interviews whose link has expired."""
        return self._keys("status = 'in_progress' AND expires_at <= ?")

    def due(self):
        """Keys of finished interviews whose review or sync should be tried now, oldest first."""
        return self._keys("finish_due <= ?")

    def _keys(self, condition):
        with self._connect() as connection:
            return [row[0] for row in connection.execute(
                f"SELECT token_hash FROM sessions WHERE {condition} ORDER BY finish_due, expires_at",
                (time.time(),))]

    @staticmethod
    def _read(connection, key):
        row = connection.execute(f"SELECT {COLUMNS} FROM sessions WHERE token_hash = ?", (key,)).fetchone()
        return Record(*row) if row else None

    @staticmethod
    def _write(connection, key, record):
        connection.execute(
            "UPDATE sessions SET data = ?, meta = ?, status = ?, lease_id = ?, lease_until = ?, expires_at = ?, "
            "finish_due = ?, updated_at = ? WHERE token_hash = ?",
            (json.dumps(record.data, ensure_ascii=False), json.dumps(record.meta, ensure_ascii=False),
             record.data["status"], record.lease_id, record.lease_until, record.expires_at, record.finish_due,
             time.time(), key))
