"""SQLite is both the durable queue and the evidence store on one Docker host."""

import hashlib
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .config import MIB, Settings
from .models import ErrorCode, Metadata, Report, Session, Stage

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    token_digest TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    stage TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    owner TEXT,
    lease_until REAL,
    metadata TEXT NOT NULL,
    pdf_sha256 TEXT NOT NULL,
    report TEXT,
    verdict TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS originals (
    token_digest TEXT PRIMARY KEY REFERENCES sessions(token_digest) ON DELETE CASCADE,
    pdf BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS queue ON sessions(state, created_at);
CREATE INDEX IF NOT EXISTS expiry ON sessions(expires_at);
CREATE TABLE IF NOT EXISTS workers (
    worker TEXT PRIMARY KEY, heartbeat REAL NOT NULL
);
"""
STATUS_FIELDS = "state,stage,created_at,updated_at,expires_at,attempts,verdict,error"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class QueueFull(Exception):
    pass


class LeaseLost(Exception):
    """A deleted, expired or reclaimed job cannot publish any more changes."""


@dataclass(frozen=True)
class Job:
    key: str
    owner: str
    metadata: Metadata
    pdf: bytes
    sha256: str


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.settings.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        finally:
            db.close()  # Includes rollback on error.

    def initialize(self):
        self.settings.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    def enqueue(self, metadata: Metadata, pdf: bytes) -> Session:
        token = secrets.token_urlsafe(32)
        key = digest(token.encode())
        checksum = digest(pdf)
        now = time.time()
        expiry = now + 3600 * self.settings.retention_hours
        with self.connect(write=True) as db:
            pending = db.execute(
                "SELECT count(*) FROM sessions WHERE state IN ('queued','running') AND expires_at>?",
                (now,),
            ).fetchone()[0]
            size = db.execute("SELECT COALESCE(sum(length(pdf)),0) FROM originals").fetchone()[0]
            if (
                pending >= self.settings.max_pending
                or size + len(pdf) > self.settings.max_stored_mb * MIB
            ):
                raise QueueFull
            db.execute(
                """INSERT INTO sessions(token_digest,state,stage,created_at,updated_at,
                   expires_at,metadata,pdf_sha256) VALUES(?,'queued','queued',?,?,?,?,?)""",
                (key, now, now, expiry, metadata.model_dump_json(), checksum),
            )
            db.execute("INSERT INTO originals VALUES (?,?)", (key, pdf))
        return Session(
            session_id=token,
            state="queued",
            stage="queued",
            created_at=now,
            updated_at=now,
            expires_at=expiry,
            attempts=0,
        )

    def get(self, token: str) -> Session | None:
        with self.connect() as db:
            row = db.execute(
                f"SELECT {STATUS_FIELDS} FROM sessions WHERE token_digest=? AND expires_at>?",
                (digest(token.encode()), time.time()),
            ).fetchone()
        return Session(session_id=token, **row) if row else None

    def report(self, token: str) -> Report | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT report FROM sessions WHERE token_digest=? AND expires_at>?",
                (digest(token.encode()), time.time()),
            ).fetchone()
        return Report.model_validate_json(row[0]) if row and row[0] else None

    def delete(self, token: str) -> bool:
        with self.connect(write=True) as db:
            return bool(
                db.execute(
                    "DELETE FROM sessions WHERE token_digest=? AND expires_at>?",
                    (digest(token.encode()), time.time()),
                ).rowcount
            )

    def heartbeat(self, worker: str):
        with self.connect(write=True) as db:
            now = time.time()
            db.execute("INSERT OR REPLACE INTO workers VALUES(?,?)", (worker, now))
            db.execute(
                "DELETE FROM workers WHERE heartbeat<?", (now - 2 * self.settings.lease_seconds,)
            )

    def ready(self) -> bool:
        with self.connect() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM workers WHERE heartbeat>? LIMIT 1",
                    (time.time() - self.settings.lease_seconds,),
                ).fetchone()
            )

    def claim(self) -> Job | None:
        # All writers serialize the select + update. The lease token changes on each attempt.
        with self.connect(write=True) as db:
            now = time.time()
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            db.execute(
                """UPDATE sessions SET state='failed',stage='failed',error='worker_interrupted',
                   owner=NULL,lease_until=NULL,updated_at=?
                   WHERE state='running' AND lease_until<=? AND attempts>=?""",
                (now, now, self.settings.max_attempts),
            )
            row = db.execute(
                """SELECT token_digest FROM sessions WHERE state='queued'
                   OR (state='running' AND lease_until<=?) ORDER BY created_at LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                return None
            owner = secrets.token_hex(16)
            key = row[0]
            db.execute(
                """UPDATE sessions SET state='running',stage='extracting',owner=?,attempts=attempts+1,
                   updated_at=?,lease_until=? WHERE token_digest=?""",
                (owner, now, now + self.settings.lease_seconds, key),
            )
            payload = db.execute(
                "SELECT metadata,pdf,pdf_sha256 FROM sessions JOIN originals USING(token_digest) WHERE token_digest=?",
                (key,),
            ).fetchone()
        return Job(key, owner, Metadata.model_validate_json(payload[0]), payload[1], payload[2])

    def renew(self, job: Job, stage: Stage | None = None):
        with self.connect(write=True) as db:
            now = time.time()
            changed = db.execute(
                """UPDATE sessions SET lease_until=?,updated_at=?,stage=coalesce(?,stage)
                   WHERE token_digest=? AND owner=? AND state='running' AND lease_until>? AND expires_at>?""",
                (now + self.settings.lease_seconds, now, stage, job.key, job.owner, now, now),
            )
            if not changed.rowcount:
                raise LeaseLost

    def finish(self, job: Job, *, report: Report | None = None, error: ErrorCode | None = None):
        if (report is None) == (error is None):
            raise ValueError("Supply exactly one terminal result")
        result = report.model_dump_json() if report else None
        with self.connect(write=True) as db:
            now = time.time()
            changed = db.execute(
                """UPDATE sessions SET state=?,stage=?,error=?,report=?,verdict=?,
                   owner=NULL,lease_until=NULL,updated_at=?
                   WHERE token_digest=? AND owner=? AND state='running' AND expires_at>? AND lease_until>?""",
                (
                    "completed" if report else "failed",
                    "done" if report else "failed",
                    error,
                    result,
                    report.verdict if report else None,
                    now,
                    job.key,
                    job.owner,
                    now,
                    now,
                ),
            )
            if not changed.rowcount:
                raise LeaseLost
