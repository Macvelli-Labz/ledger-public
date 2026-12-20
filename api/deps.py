"""Request dependencies."""
from __future__ import annotations

import sqlite3
from typing import Iterator

from core.db import connect, default_db_path


def get_conn() -> Iterator[sqlite3.Connection]:
    """One connection per request, closed afterwards."""
    # Same resolution as the lifespan (core.db.default_db_path): PF_DB wins,
    # else the repo-root data/personal.db — never the CWD.
    path = default_db_path()
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()
