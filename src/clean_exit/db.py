"""One SQLite file holds the simulated apps and the exit cases."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

APPS = ("directory", "mail", "chat", "code", "helpdesk", "cloud")

SCHEMA = """
CREATE TABLE people (
    person_id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    handle TEXT NOT NULL UNIQUE, team TEXT NOT NULL, title TEXT NOT NULL,
    manager_id TEXT, kind TEXT NOT NULL
);
CREATE TABLE aliases (email TEXT PRIMARY KEY, person_id TEXT NOT NULL);

-- The six simulated apps. Only apps.py writes to these four tables after seeding.
CREATE TABLE accounts (
    app TEXT NOT NULL, account_id TEXT NOT NULL, login TEXT NOT NULL,
    display_name TEXT NOT NULL, email TEXT, secondary_email TEXT, hr_id TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('human', 'service')),
    owner_ref TEXT, status TEXT NOT NULL CHECK (status IN ('active', 'suspended')),
    PRIMARY KEY (app, account_id)
);
CREATE TABLE tokens (
    app TEXT NOT NULL, token_id TEXT NOT NULL, account_id TEXT NOT NULL, label TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
    PRIMARY KEY (app, token_id)
);
CREATE TABLE resources (
    app TEXT NOT NULL, resource_id TEXT NOT NULL, name TEXT NOT NULL,
    PRIMARY KEY (app, resource_id)
);
CREATE TABLE resource_owners (
    app TEXT NOT NULL, resource_id TEXT NOT NULL, account_id TEXT NOT NULL,
    PRIMARY KEY (app, resource_id, account_id)
);
-- Written by the apps themselves, so it can contradict the case log.
CREATE TABLE app_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, app TEXT NOT NULL,
    action TEXT NOT NULL, target TEXT NOT NULL, step_digest TEXT NOT NULL,
    before TEXT NOT NULL, after TEXT NOT NULL
);

CREATE TABLE cases (
    case_id TEXT PRIMARY KEY, person_id TEXT NOT NULL, opened_by TEXT NOT NULL,
    opened_at TEXT NOT NULL, planner TEXT NOT NULL, summary TEXT NOT NULL,
    usage TEXT NOT NULL, unattributed TEXT NOT NULL
);
CREATE TABLE steps (
    case_id TEXT NOT NULL, step_id TEXT NOT NULL, position INTEGER NOT NULL,
    action TEXT NOT NULL, app TEXT NOT NULL, target TEXT NOT NULL, params TEXT NOT NULL,
    label TEXT NOT NULL, confidence TEXT NOT NULL, evidence TEXT NOT NULL,
    reason TEXT NOT NULL, reversible INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed', result TEXT, before TEXT,
    PRIMARY KEY (case_id, step_id)
);
CREATE TABLE decisions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL, step_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    digest TEXT NOT NULL, decided_by TEXT NOT NULL, note TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL, at TEXT NOT NULL,
    actor TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL,
    prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def create(path: str | Path) -> sqlite3.Connection:
    conn = connect(path)
    conn.executescript(SCHEMA)
    return conn


class transaction:
    """All or nothing: an app change and its log entry are saved together."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, *_):
        self.conn.execute("COMMIT" if exc_type is None else "ROLLBACK")
        return False
