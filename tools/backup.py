"""Backups — and the only honest test of a backup: open it again.

1. Checkpoint the WAL so the file on disk is whole (``wal_checkpoint(TRUNCATE)``).
2. Copy it to ``backups/personal-YYYYMMDD-HHMM.db``.
3. **Verify the copy**: open it, run ``PRAGMA integrity_check``, and compare the
   entry/line counts against the source. An unverified backup is a rumour.
4. Keep the newest 30, delete older ones.

Usage::

    python tools/backup.py                     # back up data/personal.db
    python tools/backup.py --db path.db
    python tools/backup.py list
    python tools/backup.py restore backups/personal-20261103-2210.db
    python tools/backup.py restore <path> --force    # overwrite an existing DB

Restoring refuses to overwrite an existing database unless ``--force`` is given:
the moment you most want to restore is the moment you are most likely to
overwrite the wrong file.
"""
from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sqlite3
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

# Resolve against the repo root, not the CWD: a CWD-relative default would
# back up (or look for backups in) the wrong place when run from elsewhere.
DEFAULT_DB = os.path.join(_REPO, "data", "personal.db")
DEFAULT_BACKUP_DIR = os.path.join(_REPO, "backups")
PREFIX = "personal-"
KEEP = 30


def _counts(path: str) -> dict:
    """Row counts that must survive a backup, read from a read-only handle."""
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        return {
            "journal_entry": conn.execute(
                "SELECT COUNT(*) FROM journal_entry").fetchone()[0],
            "journal_line": conn.execute(
                "SELECT COUNT(*) FROM journal_line").fetchone()[0],
        }
    finally:
        conn.close()


def verify_backup(path: str, expect: dict | None = None) -> dict:
    """Open *path* and prove it is a usable ledger, not just a file.

    Raises ``RuntimeError`` when the copy does not open, fails SQLite's own
    integrity check, or disagrees with the expected row counts.
    """
    if not os.path.exists(path):
        raise RuntimeError("backup missing: %s" % path)
    if os.path.getsize(path) == 0:
        raise RuntimeError("backup is empty: %s" % path)

    conn = sqlite3.connect(path)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError("backup failed integrity_check: %s" % result)
        got = {
            "journal_entry": conn.execute(
                "SELECT COUNT(*) FROM journal_entry").fetchone()[0],
            "journal_line": conn.execute(
                "SELECT COUNT(*) FROM journal_line").fetchone()[0],
        }
    except sqlite3.DatabaseError as exc:
        raise RuntimeError("backup is not a readable database: %s" % exc)
    finally:
        conn.close()

    if expect is not None and got != expect:
        raise RuntimeError("backup row counts differ: %s != %s" % (got, expect))
    return got


def create_backup(db_path: str | None = None, backup_dir: str | None = None,
                  keep: int = KEEP) -> str:
    """Make, verify and prune a backup. Returns the backup path."""
    db_path = db_path or DEFAULT_DB
    backup_dir = backup_dir or DEFAULT_BACKUP_DIR
    if not os.path.exists(db_path):
        raise RuntimeError("database not found: %s" % db_path)

    os.makedirs(backup_dir, exist_ok=True)

    # 1. Fold the WAL into the main file so a plain copy is complete.
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()

    # 2. Copy. A truncating checkpoint leaves no -wal behind, so one file is all
    #    a restore needs.
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    dest = os.path.join(backup_dir, "%s%s.db" % (PREFIX, stamp))
    # Same-minute backups would otherwise silently overwrite each other.
    counter = 1
    while os.path.exists(dest):
        dest = os.path.join(backup_dir, "%s%s-%d.db" % (PREFIX, stamp, counter))
        counter += 1
    shutil.copy2(db_path, dest)

    # 3. Prove it opens and holds the same rows.
    expected = _counts(db_path)
    got = verify_backup(dest, expect=expected)
    print("backup: %s" % dest)
    print("verified: integrity_check ok, %d entries / %d lines" % (
        got["journal_entry"], got["journal_line"]))

    # 4. Prune, newest last by name (the timestamp sorts).
    prune(backup_dir, keep)
    return dest


def _backup_files(backup_dir: str) -> list[str]:
    if not os.path.isdir(backup_dir):
        return []
    names = [
        os.path.join(backup_dir, n) for n in os.listdir(backup_dir)
        if n.startswith(PREFIX) and n.endswith(".db")
    ]
    return sorted(names)


def prune(backup_dir: str, keep: int = KEEP) -> list[str]:
    """Delete all but the newest *keep* backups. Returns the deleted paths."""
    files = _backup_files(backup_dir)
    doomed = files[:-keep] if keep > 0 else files
    for path in doomed:
        os.remove(path)
    return doomed


def list_backups(backup_dir: str | None = None) -> list[dict]:
    backup_dir = backup_dir or DEFAULT_BACKUP_DIR
    out = []
    for path in reversed(_backup_files(backup_dir)):
        out.append({"path": path, "size_bytes": os.path.getsize(path)})
    return out


def restore(path: str, db_path: str | None = None, force: bool = False) -> str:
    """Replace *db_path* with the backup at *path*.

    Refuses when the target exists and holds data, unless *force*. The backup is
    verified before anything is overwritten — never destroy a live ledger with a
    file you have not opened first.
    """
    db_path = db_path or DEFAULT_DB
    verify_backup(path)  # raises if the source is unusable

    if os.path.exists(db_path) and not force:
        try:
            live = _counts(db_path)
        except sqlite3.DatabaseError:
            live = {"journal_entry": -1, "journal_line": -1}
        if live["journal_entry"] > 0:
            raise RuntimeError(
                "refusing to overwrite %s (%d entries). Re-run with --force if "
                "you are certain." % (db_path, live["journal_entry"])
            )

    # A stale WAL next to the target would be replayed over the restored file.
    # On Windows an open handle (the running app) makes this impossible, so say
    # what to do instead of leaking a WinError.
    for suffix in ("-wal", "-shm"):
        stale = db_path + suffix
        if os.path.exists(stale):
            try:
                os.remove(stale)
            except OSError as exc:
                raise RuntimeError(
                    "cannot remove %s (%s) — close the app and any open handle "
                    "on %s before restoring" % (stale, exc, db_path)
                )

    os.makedirs(os.path.dirname(os.path.abspath(db_path)) or ".", exist_ok=True)
    try:
        shutil.copy2(path, db_path)
    except OSError as exc:
        raise RuntimeError(
            "cannot write %s (%s) — is the app still running?" % (db_path, exc)
        )
    got = verify_backup(db_path)
    print("restored: %s -> %s (%d entries)" % (path, db_path, got["journal_entry"]))
    return db_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up and restore the ledger.")
    parser.add_argument("--db", default=DEFAULT_DB, help="database path")
    parser.add_argument("--dir", default=DEFAULT_BACKUP_DIR, help="backup directory")
    parser.add_argument("--keep", type=int, default=KEEP, help="how many to keep")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("backup", help="make a backup (default)")
    sub.add_parser("list", help="list backups, newest first")
    p_restore = sub.add_parser("restore", help="restore a backup")
    p_restore.add_argument("path", help="backup file to restore")
    p_restore.add_argument("--force", action="store_true",
                           help="overwrite an existing database")

    args = parser.parse_args(argv)
    cmd = args.cmd or "backup"

    try:
        if cmd == "backup":
            create_backup(args.db, args.dir, args.keep)
        elif cmd == "list":
            rows = list_backups(args.dir)
            if not rows:
                print("no backups in %s" % args.dir)
            for r in rows:
                print("%10d  %s" % (r["size_bytes"], r["path"]))
        elif cmd == "restore":
            restore(args.path, args.db, args.force)
    except RuntimeError as exc:
        print("FAIL  %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
