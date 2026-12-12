"""SQLite database layer for EduTrack.

All access goes through Flask's app context (``g``) so one connection is
reused per request and always closed at the end of the request.
"""

import os
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assignments (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL,
    title            TEXT    NOT NULL,
    subject          TEXT    NOT NULL DEFAULT '',
    description      TEXT    NOT NULL DEFAULT '',
    faculty          TEXT    NOT NULL DEFAULT '',
    assigned_date    TEXT,
    due_date         TEXT    NOT NULL,
    priority         TEXT    NOT NULL DEFAULT 'Medium',
    status           TEXT    NOT NULL DEFAULT 'Pending',
    submission_notes TEXT    NOT NULL DEFAULT '',
    created_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assignments_user ON assignments(user_id);
CREATE INDEX IF NOT EXISTS idx_assignments_due  ON assignments(due_date);
"""


def get_db():
    """Return the request-scoped SQLite connection."""
    if "db" not in g:
        connection = sqlite3.connect(
            current_app.config["DATABASE"], detect_types=sqlite3.PARSE_DECLTYPES
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        g.db = connection
    return g.db


def close_db(error=None):
    """Close the connection at the end of the request."""
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db(app):
    """Create the instance folder and all tables (idempotent)."""
    os.makedirs(app.instance_path, exist_ok=True)
    connection = sqlite3.connect(app.config["DATABASE"])
    try:
        connection.executescript(SCHEMA)
        connection.commit()
    finally:
        connection.close()


def query_one(sql, params=()):
    return get_db().execute(sql, params).fetchone()


def query_all(sql, params=()):
    return get_db().execute(sql, params).fetchall()


def execute(sql, params=()):
    """Run an INSERT/UPDATE/DELETE and commit immediately."""
    db = get_db()
    cursor = db.execute(sql, params)
    db.commit()
    return cursor
