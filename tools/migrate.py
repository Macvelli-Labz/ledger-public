"""Schema migration runner.

Reads forward-only ``db/migrations/*.sql`` files, applies new ones,
and seeds the chart-of-accounts on a fresh database.
"""
from __future__ import annotations

import glob
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Ensure repo root is importable when run as ``python tools/migrate.py``.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path[0:1]:
    sys.path.insert(0, str(_REPO_ROOT))

from core.db import connect, execute, q, q1, tx


# ---------- public API ----------

_RE_PATTERN = r"^\d{4}_.*\.sql$"


def available_migrations(db_dir: str = "db") -> list[tuple[int, str, str]]:
    """Return ``(version, name, path)`` for every migration, sorted by version."""
    import re

    pattern = str(_REPO_ROOT / db_dir / "migrations" / "*.sql")
    matches: list[tuple[int, str, str]] = []
    for path_str in glob.glob(pattern):
        name = os.path.basename(path_str)
        if re.match(_RE_PATTERN, name):
            version = int(name[:4])
            matches.append((version, name, path_str))
    matches.sort(key=lambda t: t[0])
    return matches


def applied_versions(conn) -> set[int]:
    """Return the set of migration versions already applied.

    Returns an empty set when the *schema_migration* table does not exist yet
    (detected via ``sqlite_master``, not by catching exceptions).
    """
    from core.db import q1

    row = q1(
        conn,
        "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migration'",
    )
    if row is None:
        return set()
    rows_list = q(conn, "SELECT version FROM schema_migration")
    return {int(r[0]) for r in rows_list}


def migrate(
    conn, db_dir: str = "db"
) -> list[int]:
    """Apply any pending migration files.

    Returns the list of versions that were applied in this call.
    """
    available = available_migrations(db_dir)
    applied = applied_versions(conn)

    applied_versions_list: list[int] = []

    for version, name, path_str in available:
        if version in applied:
            continue

        # Read and apply the migration file.
        path_obj = Path(path_str)
        text = path_obj.read_text(encoding="utf-8")

        # executescript() implicitly commits before running the script, so
        # the schema_migration insert below cannot share an explicit tx()
        # with it. Safe because every DDL here is IF NOT EXISTS: if the
        # process dies between the script and the insert, a rerun
        # re-applies the DDL harmlessly.
        conn.executescript(text)

        # Record in schema_migration (outside tx, per spec).
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        execute(
            conn,
            "INSERT INTO schema_migration (version, applied_at)"
            " VALUES (:version, :applied_at)",
            version=version,
            applied_at=now,
        )
        applied_versions_list.append(version)

    return applied_versions_list


def seed_if_empty(conn) -> bool:
    """Seed the COA and default settings if the account table is empty.

    Returns ``True`` if seeding happened, ``False`` if accounts already existed.
    """
    count = q1(conn, "SELECT COUNT(*) AS n FROM account")["n"]
    if count > 0:
        return False

    repo_root = _REPO_ROOT
    coa_path = repo_root / "db" / "seed" / "coa_my.sql"
    text = coa_path.read_text(encoding="utf-8")

    with tx(conn):
        chunks = text.split(";")
        for chunk in chunks:
            stripped = chunk.strip()
            if not stripped:
                continue
            conn.execute(stripped)

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        settings = [
            ("currency", "MYR"),
            ("lock_date", "2000-01-01"),
            ("opened_at", today),
        ]
        for key, value in settings:
            execute(
                conn,
                "INSERT OR IGNORE INTO setting (key, value)"
                " VALUES (:key, :value)",
                key=key,
                value=value,
            )

    return True


# ---------- CLI entrypoint ----------

if __name__ == "__main__":
    data_dir = _REPO_ROOT / "data"
    data_dir.mkdir(exist_ok=True)
    db_path = str(data_dir / "personal.db")

    conn = connect(db_path)
    versions = migrate(conn)
    if versions:
        print(f"applied: {versions}")
    else:
        print("nothing to apply")
    seeded = seed_if_empty(conn)
    if seeded:
        print("seeded chart of accounts")
    conn.close()
