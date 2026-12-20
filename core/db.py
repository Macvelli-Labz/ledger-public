"""Database helpers — thin wrapper around sqlite3.

No ORM, no async, no migrations library. All SQL is explicit.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from core.errors import ValidationError

_PLACEHOLDER_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


def default_db_path() -> str:
    """The database path: ``PF_DB`` when set, else ``data/personal.db``.

    The fallback resolves against the repo root, **not the CWD**, so the
    server and every tool operate on one database no matter where the
    process is launched from. A CWD-relative default would silently open
    a *different* database whenever ``./data/`` happens to exist in the
    working directory.
    """
    env = os.environ.get("PF_DB")
    if env:
        return env
    repo_root = Path(__file__).resolve().parent.parent
    return str(repo_root / "data" / "personal.db")


def connect(path: str) -> sqlite3.Connection:
    """Open a connection, set row factory and pragmas.  Never cached."""
    conn = sqlite3.connect(
        path, check_same_thread=False, isolation_level=None
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def tx(conn: sqlite3.Connection):
    """Run a transaction via BEGIN IMMEDIATE / COMMIT / ROLLBACK."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _translate(sql: str, **params: object) -> tuple[str, tuple]:
    """Translate ``:name`` placeholders to ``?`` and build values tuple."""
    has_colon_params = bool(_PLACEHOLDER_RE.search(sql))
    has_bare_qmark = "?" in sql

    if has_bare_qmark and has_colon_params:
        raise ValidationError("mixed_params")

    if has_colon_params:
        names_in_order = _PLACEHOLDER_RE.findall(sql)
        names_in_sql = set(names_in_order)
        names_in_params = set(params.keys())

        if names_in_sql != names_in_params:
            raise ValidationError("unknown_param")

        values = tuple(params[name] for name in names_in_order)
        translated = _PLACEHOLDER_RE.sub("?", sql)
        return translated, values

    # No :name placeholders
    if params:
        raise ValidationError("unknown_param")
    return sql, ()


def q(
    conn: sqlite3.Connection, sql: str, **params
) -> list[sqlite3.Row]:
    """Execute with named params, return all rows."""
    translated, values = _translate(sql, **params)
    return conn.execute(translated, values).fetchall()


def q1(
    conn: sqlite3.Connection, sql: str, **params
) -> sqlite3.Row | None:
    """Execute with named params, return one row or None."""
    translated, values = _translate(sql, **params)
    return conn.execute(translated, values).fetchone()


def execute(
    conn: sqlite3.Connection, sql: str, **params
) -> sqlite3.Cursor:
    """Execute with named params, return the cursor (no fetch)."""
    translated, values = _translate(sql, **params)
    return conn.execute(translated, values)


def cursor_id(cur: sqlite3.Cursor) -> int:
    """Return the last insert row id."""
    last = cur.lastrowid
    if last is None:
        raise ValidationError("no_lastrowid")
    return int(last)
