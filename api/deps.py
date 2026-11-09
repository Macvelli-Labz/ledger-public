"""Request dependencies."""
from __future__ import annotations

import os
import sqlite3
from typing import Iterator

from core.db import connect


def get_conn() -> Iterator[sqlite3.Connection]:
    """One connection per request, closed afterwards."""
    path = os.environ.get("PF_DB", "data/personal.db")
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()
