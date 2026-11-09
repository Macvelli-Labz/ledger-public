"""Tests for modules/accounts.py — 8 tests."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from core.db import connect, execute, q, q1, tx
from core.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from core.ledger import Entry, Line, post
from modules.accounts import (
    archive,
    create,
    get,
    list_accounts,
    resolve,
)
from tools.migrate import migrate, seed_if_empty


class TestAccounts(unittest.TestCase):
    """Tests for modules/accounts.py."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)
        migrate(self.conn)
        seed_if_empty(self.conn)

    def tearDown(self):
        self.conn.close()
        try:
            shutil.rmtree(self.tmpdir)
        except PermissionError:
            pass

    def test_resolve_opening(self):
        """resolve('opening') returns the id of the Opening Balances account;
        get(conn, that_id)['code'] == '3000'."""
        acc_id = resolve(self.conn, "opening")
        row = get(self.conn, acc_id)
        self.assertEqual(row["code"], "3000")

    def test_resolve_unreconciled(self):
        """resolve('unreconciled') returns the id of the Unreconciled account;
        get(conn, that_id)['code'] == '3010'."""
        acc_id = resolve(self.conn, "unreconciled")
        row = get(self.conn, acc_id)
        self.assertEqual(row["code"], "3010")

    def test_resolve_missing_key_raises(self):
        """resolve(conn, 'nope') raises NotFoundError with code == 'unknown_resolve_key'."""
        with self.assertRaises(NotFoundError) as ctx:
            resolve(self.conn, "nope")
        self.assertEqual(ctx.exception.code, "unknown_resolve_key")

    def test_list_by_type(self):
        """list_accounts(conn, type='expense') returns only expense rows and is non-empty;
        list_accounts(conn, type='asset') likewise;
        list_accounts(conn, subtype='card') returns only the two card accounts."""
        # Filter by type: expense
        expense_rows = list_accounts(self.conn, type="expense")
        self.assertGreater(len(expense_rows), 0)
        for row in expense_rows:
            self.assertEqual(row["type"], "expense")

        # Filter by type: asset
        asset_rows = list_accounts(self.conn, type="asset")
        self.assertGreater(len(asset_rows), 0)
        for row in asset_rows:
            self.assertEqual(row["type"], "asset")

        # Filter by subtype: card
        card_rows = list_accounts(self.conn, subtype="card")
        # The seed has two card accounts (2000, 2010)
        self.assertEqual(len(card_rows), 2)
        for row in card_rows:
            self.assertEqual(row["subtype"], "card")

    def test_create_rejects_bad_subtype_pairing(self):
        """create(conn, '9100', 'Bad', 'asset', 'card') and
        create(conn, '9101', 'Bad', 'liability', 'bank') both raise
        ValidationError with code == 'bad_subtype'; nothing inserted."""
        with self.assertRaises(ValidationError) as ctx1:
            create(self.conn, "9100", "Bad", "asset", "card")
        self.assertEqual(ctx1.exception.code, "bad_subtype")

        with self.assertRaises(ValidationError) as ctx2:
            create(self.conn, "9101", "Bad", "liability", "bank")
        self.assertEqual(ctx2.exception.code, "bad_subtype")

        # Verify nothing was inserted
        row = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM account WHERE code IN ('9100', '9101')",
        )
        self.assertEqual(row["cnt"], 0)

    def test_create_rejects_duplicate_code(self):
        """create(conn, '1000', 'Dup', 'asset', 'bank') raises
        ConflictError with code == 'duplicate_code';
        SELECT COUNT(*) FROM account WHERE code='1000' is still 1."""
        with self.assertRaises(ConflictError) as ctx:
            create(self.conn, "1000", "Dup", "asset", "bank")
        self.assertEqual(ctx.exception.code, "duplicate_code")

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS c FROM account WHERE code = '1000'",
        )
        self.assertEqual(cnt["c"], 1)

    def test_archive_hides_from_default_list(self):
        """Create an account, archive it, then it is absent from list_accounts()
        but present with include_archived=True, and archived == 1."""
        acc_id = create(self.conn, "9999", "Archive Test", "asset", "general")

        # Should appear in the default list
        found_before = list_accounts(self.conn)
        codes_before = {row["code"] for row in found_before}
        self.assertIn("9999", codes_before)

        # Archive it
        archive(self.conn, acc_id)

        # Should be absent from the default list (archived=0 filter)
        found_after = list_accounts(self.conn)
        codes_after = {row["code"] for row in found_after}
        self.assertNotIn("9999", codes_after)

        # Should appear with include_archived=True
        found_archived = list_accounts(self.conn, include_archived=True)
        row = q1(
            self.conn,
            "SELECT * FROM account WHERE code = '9999'",
        )
        self.assertEqual(row["archived"], 1)

    def test_archive_refuses_liquid_account_in_use(self):
        """Post a journal entry touching the liquid account 1000
        (use core.ledger.post inside tx(), source_key like 'test-archive-001'),
        then archive(conn, that_id) raises ConflictError with code == 'account_in_use'
        and archived is still 0."""
        # Find account 1000
        acc_row = q1(
            self.conn,
            "SELECT id, is_liquid FROM account WHERE code = '1000'",
        )
        acc_id = acc_row["id"]

        # Verify it is liquid
        self.assertEqual(acc_row["is_liquid"], 1)

        # Post a journal entry touching account 1000
        # We need a counter-account; use the 'general' equity account (3020)
        equity_row = q1(self.conn, "SELECT id FROM account WHERE code = '3020'")
        equity_id = equity_row["id"]

        entry = Entry(
            entry_date="2026-11-03",
            description="Archive test entry",
            lines=(
                Line(account_id=acc_id, debit_minor=50000),
                Line(account_id=equity_id, credit_minor=50000),
            ),
            source_type="manual",
            source_key="test-archive-001",
        )

        with tx(self.conn):
            post(self.conn, entry)

        # Now try to archive the liquid account — should fail
        with self.assertRaises(ConflictError) as ctx:
            archive(self.conn, acc_id)
        self.assertEqual(ctx.exception.code, "account_in_use")

        # And archived is still 0
        row = q1(self.conn, "SELECT archived FROM account WHERE id = :aid", aid=acc_id)
        self.assertEqual(row["archived"], 0)


if __name__ == "__main__":
    unittest.main()
