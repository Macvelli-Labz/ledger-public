"""Tests for tools/migrate.py — 7 tests."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from core.db import connect, q, q1
from tools.migrate import available_migrations, migrate, seed_if_empty


class TestMigration(unittest.TestCase):
    """Tests for schema migration and seeding."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)
        # Run migration and seed so every test starts with the same DB.
        migrate(self.conn)
        seed_if_empty(self.conn)

    def tearDown(self):
        self.conn.close()
        try:
            shutil.rmtree(self.tmpdir)
        except PermissionError:
            pass

    def test_migration_creates_all_tables(self):
        """All expected tables and triggers exist in sqlite_master."""
        tables = {
            row[0]
            for row in q(
                self.conn,
                "SELECT name FROM sqlite_master WHERE type='table'",
            )
        }
        expected_tables = {
            "account",
            "journal_entry",
            "journal_line",
            "balance_snapshot",
            "budget",
            "goal",
            "recurring",
            "setting",
            "schema_migration",
        }
        self.assertTrue(expected_tables.issubset(tables))

        triggers = {
            row[0]
            for row in q(
                self.conn,
                "SELECT name FROM sqlite_master WHERE type='trigger'",
            )
        }
        expected_triggers = {
            "trg_entry_no_update",
            "trg_entry_no_delete",
            "trg_line_no_update",
            "trg_line_no_delete",
        }
        self.assertTrue(expected_triggers.issubset(triggers))

    def test_migration_is_rerunnable(self):
        """A second migrate() call returns [] and schema_migration still has
        exactly one row per available migration."""
        result = migrate(self.conn)
        self.assertEqual(result, [])
        row = q1(
            self.conn,
            "SELECT COUNT(*) FROM schema_migration",
        )
        self.assertEqual(row[0], len(available_migrations()))

    def test_seed_has_core_accounts(self):
        """Core accounts and resolve_keys are seeded correctly."""
        codes = [row[0] for row in q(self.conn, "SELECT code FROM account")]
        for code in ("1000", "1030", "2000", "3000", "3010", "4000", "5100", "5990"):
            self.assertIn(code, codes)

        # resolve_key mapping
        row = q1(
            self.conn,
            "SELECT code FROM account WHERE resolve_key = :key",
            key="opening",
        )
        self.assertEqual(row[0], "3000")
        row = q1(
            self.conn,
            "SELECT code FROM account WHERE resolve_key = :key",
            key="unreconciled",
        )
        self.assertEqual(row[0], "3010")
        row = q1(
            self.conn,
            "SELECT code FROM account WHERE resolve_key = :key",
            key="uncategorised",
        )
        self.assertEqual(row[0], "5990")

        # setting rows
        row = q1(
            self.conn,
            "SELECT value FROM setting WHERE key = :k",
            k="currency",
        )
        self.assertEqual(row[0], "MYR")
        row = q1(
            self.conn,
            "SELECT value FROM setting WHERE key = :k",
            k="lock_date",
        )
        self.assertEqual(row[0], "2000-01-01")

    def test_seed_codes_unique(self):
        """All codes are unique and count matches INSERT statement count."""
        row = q1(
            self.conn,
            "SELECT COUNT(*) FROM account",
        )
        total = row[0]

        row = q1(
            self.conn,
            "SELECT COUNT(DISTINCT code) FROM account",
        )
        distinct = row[0]
        self.assertEqual(total, distinct)

        # Count INSERT statements in the seed file.
        repo_root = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )
        coa_path = os.path.join(repo_root, "db", "seed", "coa_my.sql")
        text = open(coa_path, encoding="utf-8").read()
        insert_count = text.count("INSERT INTO account")
        self.assertEqual(total, insert_count)

    def test_seed_resolve_keys_unique(self):
        """No two rows share a non-NULL resolve_key."""
        rows = q(
            self.conn,
            "SELECT resolve_key, COUNT(*) AS cnt FROM account "
            "WHERE resolve_key IS NOT NULL "
            "GROUP BY resolve_key HAVING cnt > 1",
        )
        self.assertEqual(len(rows), 0)

    def test_seed_every_expense_has_essential_flag(self):
        """Every expense has essential IN (0,1); at least one 0 and one 1."""
        rows = q(
            self.conn,
            "SELECT essential FROM account WHERE type = 'expense'",
        )
        self.assertGreater(len(rows), 0)
        essentials = {row[0] for row in rows}
        self.assertTrue(essentials.issubset({0, 1}))
        self.assertIn(1, essentials)
        self.assertIn(0, essentials)

    def test_seed_balance_sheet_accounts_exist(self):
        """At least one row of each type; every liquid account is an asset."""
        for acct_type in ("asset", "liability", "equity", "income", "expense"):
            row = q1(
                self.conn,
                "SELECT COUNT(*) FROM account WHERE type = :t",
                t=acct_type,
            )
            self.assertGreater(row[0], 0)

        row = q1(
            self.conn,
            "SELECT COUNT(*) FROM account WHERE is_liquid = 1 AND type != 'asset'",
        )
        self.assertEqual(row[0], 0)


if __name__ == "__main__":
    unittest.main()
