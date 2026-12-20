"""Tool default paths must be repo-root-relative, never CWD-relative.

Regression class: a CWD-relative default made a tool open — or silently
create — a different database when run from any directory other than the
repo root (the same split-brain family as the api/deps.py fix). These
tests run the tools from a foreign CWD and assert their defaults still
point at the repo root, and that a real post lands in the right database.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_DB = os.path.join(_REPO, "data", "personal.db")
EXPECTED_BACKUPS = os.path.join(_REPO, "backups")


class TestToolPaths(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.old_cwd = os.getcwd()
        os.chdir(self.tmpdir)

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_entry_default_db_is_repo_root(self):
        from tools import entry
        self.assertEqual(entry.DEFAULT_DB, EXPECTED_DB)

    def test_integrity_default_db_is_repo_root(self):
        from tools import integrity
        self.assertEqual(integrity.DEFAULT_DB, EXPECTED_DB)

    def test_backup_defaults_are_repo_root(self):
        from tools import backup
        self.assertEqual(backup.DEFAULT_DB, EXPECTED_DB)
        self.assertEqual(backup.DEFAULT_BACKUP_DIR, EXPECTED_BACKUPS)

    def test_post_from_foreign_cwd_lands_in_pf_db(self):
        """End-to-end: posting from a foreign CWD writes the PF_DB database,
        never a CWD-relative data/ directory next to the launch point."""
        from core.db import connect
        from tools import entry as entry_mod
        from tools import migrate as migrate_mod

        scratch = os.path.join(self.tmpdir, "scratch.db")
        os.environ["PF_DB"] = scratch
        try:
            with connect(scratch) as conn:
                migrate_mod.migrate(conn)
                conn.execute(
                    "INSERT INTO account (code, name, type, subtype) "
                    "VALUES ('9001', 'T Cash', 'asset', 'cash')")
                conn.execute(
                    "INSERT INTO account (code, name, type, subtype) "
                    "VALUES ('9002', 'T Income', 'income', 'general')")
                conn.commit()

            rc = entry_mod.main([
                "income", "10.00", "--to", "9001", "--cat", "9002",
                "--date", "2026-12-20", "--desc", "cwd probe",
            ])
            self.assertEqual(rc, 0)

            with connect(scratch) as conn:
                lines = conn.execute(
                    "SELECT COUNT(*) FROM journal_line").fetchone()[0]
            self.assertEqual(lines, 2)  # debit cash, credit income
            # The CWD-relative regression would have created data/ here.
            self.assertFalse(os.path.exists(os.path.join(self.tmpdir, "data")))
        finally:
            os.environ.pop("PF_DB", None)


if __name__ == "__main__":
    unittest.main()