"""Tests for core/ledger.py — 14 tests."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest

from core.db import connect, execute, q, q1, tx
from core.errors import (
    ConflictError,
    LockedPeriodError,
    NotFoundError,
    ValidationError,
)
from core.ledger import (
    Line,
    Entry,
    PostResult,
    balance,
    balances,
    entry_lines,
    natural_balance,
    normal_side,
    post,
    reverse,
)
from tools.migrate import migrate, seed_if_empty


class TestLedger(unittest.TestCase):
    """Tests for core/ledger.py."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)
        migrate(self.conn)
        seed_if_empty(self.conn)
        # Insert two test accounts (not in seed):
        # 9001 = asset bank, 9002 = expense, 9003 = liability card
        execute(
            self.conn,
            "INSERT INTO account (code, name, type, subtype) VALUES ('9001', 'Test Asset Bank', 'asset', 'bank')",
        )
        execute(
            self.conn,
            "INSERT INTO account (code, name, type, subtype) VALUES ('9002', 'Test Expense', 'expense', 'general')",
        )
        execute(
            self.conn,
            "INSERT INTO account (code, name, type, subtype) VALUES ('9003', 'Test Liability Card', 'liability', 'card')",
        )
        # Commit the test account inserts
        self.conn.commit()
        # Resolve IDs
        self.asset_id = q1(self.conn, "SELECT id FROM account WHERE code = '9001'")["id"]
        self.expense_id = q1(self.conn, "SELECT id FROM account WHERE code = '9002'")["id"]
        self.liability_id = q1(self.conn, "SELECT id FROM account WHERE code = '9003'")["id"]

    def tearDown(self):
        self.conn.close()
        try:
            shutil.rmtree(self.tmpdir)
        except PermissionError:
            pass

    def test_post_balanced(self):
        """A 2-line expense posting returns PostResult(already_posted=False)
        with entry_id > 0; entry_lines gives 2 rows; balance() of the asset
        is -12450 and of the expense +12450."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Groceries — Village Grocer",
            lines=(
                Line(account_id=self.expense_id, debit_minor=12450),
                Line(account_id=self.asset_id, credit_minor=12450),
            ),
            source_type="manual",
            source_key="test-groceries-001",
        )
        with tx(self.conn):
            result = post(self.conn, entry)

        self.assertIsInstance(result, PostResult)
        self.assertFalse(result.already_posted)
        self.assertGreater(result.entry_id, 0)

        lines = entry_lines(self.conn, result.entry_id)
        self.assertEqual(len(lines), 2)

        self.assertEqual(balance(self.conn, self.asset_id), -12450)
        self.assertEqual(balance(self.conn, self.expense_id), 12450)

    def test_post_rejects_unbalanced(self):
        """debit 100 / credit 90 → ValidationError code=='unbalanced';
        SELECT COUNT(*) FROM journal_entry == 0."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Unbalanced",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=90),
            ),
            source_type="manual",
            source_key="test-unbal-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            with tx(self.conn):
                post(self.conn, entry)
        self.assertEqual(ctx.exception.code, "unbalanced")

        cnt = q1(self.conn, "SELECT COUNT(*) AS c FROM journal_entry")["c"]
        self.assertEqual(cnt, 0)

    def test_post_rejects_line_with_both_sides(self):
        """A line with both debit_minor=100, credit_minor=100 →
        ValidationError code=='bad_line', nothing written."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Both sides",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100, credit_minor=100),
                Line(account_id=self.expense_id, credit_minor=200),
            ),
            source_type="manual",
            source_key="test-both-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            with tx(self.conn):
                post(self.conn, entry)
        self.assertEqual(ctx.exception.code, "bad_line")

        cnt = q1(self.conn, "SELECT COUNT(*) AS c FROM journal_entry")["c"]
        self.assertEqual(cnt, 0)

    def test_post_rejects_zero_line(self):
        """A line with both zero → ValidationError code=='bad_line', nothing written."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Zero line",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, debit_minor=0, credit_minor=0),
            ),
            source_type="manual",
            source_key="test-zero-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            with tx(self.conn):
                post(self.conn, entry)
        self.assertEqual(ctx.exception.code, "bad_line")

        cnt = q1(self.conn, "SELECT COUNT(*) AS c FROM journal_entry")["c"]
        self.assertEqual(cnt, 0)

    def test_post_rejects_unknown_account(self):
        """account_id=999999 → ValidationError code=='unknown_account', nothing written."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Unknown account",
            lines=(
                Line(account_id=999999, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-unknown-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            with tx(self.conn):
                post(self.conn, entry)
        self.assertEqual(ctx.exception.code, "unknown_account")

        cnt = q1(self.conn, "SELECT COUNT(*) AS c FROM journal_entry")["c"]
        self.assertEqual(cnt, 0)

    def test_post_rejects_before_lock_date(self):
        """set setting.lock_date='2026-01-31'; entry_date='2026-01-31' (equal)
        and '2026-01-15' (before) both raise LockedPeriodError code=='locked_period';
        '2026-02-01' posts fine."""
        # Set lock date
        execute(self.conn, "UPDATE setting SET value = '2026-01-31' WHERE key = 'lock_date'")
        self.conn.commit()

        # Equal to lock date — rejected
        entry_before = Entry(
            entry_date="2026-01-31",
            description="On lock date",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-lock-equal",
        )
        with self.assertRaises(LockedPeriodError) as ctx:
            with tx(self.conn):
                post(self.conn, entry_before)
        self.assertEqual(ctx.exception.code, "locked_period")

        # Before lock date — rejected
        entry_earlier = Entry(
            entry_date="2026-01-15",
            description="Before lock date",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-lock-early",
        )
        with self.assertRaises(LockedPeriodError) as ctx:
            with tx(self.conn):
                post(self.conn, entry_earlier)
        self.assertEqual(ctx.exception.code, "locked_period")

        # After lock date — posts fine
        entry_ok = Entry(
            entry_date="2026-02-01",
            description="After lock date",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-lock-ok",
        )
        with tx(self.conn):
            result = post(self.conn, entry_ok)
        self.assertFalse(result.already_posted)
        self.assertGreater(result.entry_id, 0)

    def test_post_is_idempotent_by_source_key(self):
        """Post the same Entry (same source_key) twice inside tx():
        second returns already_posted=True and the same entry_id;
        SELECT COUNT(*) FROM journal_entry == 1."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Idempotent test",
            lines=(
                Line(account_id=self.asset_id, debit_minor=1000),
                Line(account_id=self.expense_id, credit_minor=1000),
            ),
            source_type="manual",
            source_key="test-idem-001",
        )
        with tx(self.conn):
            r1 = post(self.conn, entry)
            r2 = post(self.conn, entry)

        self.assertFalse(r1.already_posted)
        self.assertTrue(r2.already_posted)
        self.assertEqual(r1.entry_id, r2.entry_id)

        cnt = q1(self.conn, "SELECT COUNT(*) AS c FROM journal_entry")["c"]
        self.assertEqual(cnt, 1)

    def test_journal_is_append_only(self):
        """UPDATE/DELETE on journal_entry raises sqlite3.IntegrityError;
        UPDATE on journal_line raises sqlite3.IntegrityError.
        IntegrityError, not OperationalError."""
        # First post an entry
        entry = Entry(
            entry_date="2026-11-02",
            description="Append-only test",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-append-001",
        )
        with tx(self.conn):
            post(self.conn, entry)

        # UPDATE journal_entry
        with self.assertRaises(sqlite3.IntegrityError):
            with tx(self.conn):
                execute(self.conn, "UPDATE journal_entry SET description='x' WHERE id = :e", e=1)

        # DELETE journal_entry
        with self.assertRaises(sqlite3.IntegrityError):
            with tx(self.conn):
                execute(self.conn, "DELETE FROM journal_entry WHERE id = :e", e=1)

        # UPDATE journal_line
        with self.assertRaises(sqlite3.IntegrityError):
            with tx(self.conn):
                execute(self.conn, "UPDATE journal_line SET memo='x' WHERE entry_id = :e", e=1)

    def test_reverse_creates_offsetting_entry(self):
        """Post, then reverse(id, 'wrong amount') → returns a new id;
        the reversal has reverses_entry_id == id, source_key == f'reverse_{id}',
        description starts 'Reversal: ', swapped lines;
        balance() of both accounts is 0 afterwards."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Groceries",
            lines=(
                Line(account_id=self.asset_id, debit_minor=12450),
                Line(account_id=self.expense_id, credit_minor=12450),
            ),
            source_type="manual",
            source_key="test-rev-001",
        )
        with tx(self.conn):
            result = post(self.conn, entry)
            rev_id = reverse(self.conn, result.entry_id, "wrong amount")

        self.assertNotEqual(rev_id, result.entry_id)
        self.assertGreater(rev_id, 0)

        rev_entry = q1(self.conn, "SELECT * FROM journal_entry WHERE id = :e", e=rev_id)
        self.assertEqual(rev_entry["reverses_entry_id"], result.entry_id)
        self.assertEqual(rev_entry["source_key"], f"reverse_{result.entry_id}")
        self.assertTrue(rev_entry["description"].startswith("Reversal: "))

        # Swapped lines: reversal has debit on expense, credit on asset
        rev_lines = entry_lines(self.conn, rev_id)
        self.assertEqual(len(rev_lines), 2)
        for row in rev_lines:
            if row["account_id"] == self.asset_id:
                self.assertEqual(int(row["credit_minor"]), 12450)
                self.assertEqual(int(row["debit_minor"]), 0)
            elif row["account_id"] == self.expense_id:
                self.assertEqual(int(row["debit_minor"]), 12450)
                self.assertEqual(int(row["credit_minor"]), 0)

        self.assertEqual(balance(self.conn, self.asset_id), 0)
        self.assertEqual(balance(self.conn, self.expense_id), 0)

    def test_reverse_twice_refused(self):
        """A second reverse(id, ...) → ConflictError code=='already_reversed'."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Reverse twice test",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-r2-001",
        )
        with tx(self.conn):
            result = post(self.conn, entry)
            reverse(self.conn, result.entry_id, "first reversal")

        with self.assertRaises(ConflictError) as ctx:
            reverse(self.conn, result.entry_id, "second reversal")
        self.assertEqual(ctx.exception.code, "already_reversed")

    def test_cannot_reverse_a_reversal(self):
        """reverse(reversal_id, ...) → ConflictError code=='cannot_reverse_reversal'."""
        entry = Entry(
            entry_date="2026-11-02",
            description="Cannot reverse reversal",
            lines=(
                Line(account_id=self.asset_id, debit_minor=100),
                Line(account_id=self.expense_id, credit_minor=100),
            ),
            source_type="manual",
            source_key="test-rr-001",
        )
        with tx(self.conn):
            result = post(self.conn, entry)
            rev_id = reverse(self.conn, result.entry_id, "first reversal")

        with self.assertRaises(ConflictError) as ctx:
            reverse(self.conn, rev_id, "try to reverse reversal")
        self.assertEqual(ctx.exception.code, "cannot_reverse_reversal")

    def test_balance_respects_as_of_date(self):
        """Post entry dated 2026-03-10 (debit asset 5000) and one dated
        2026-04-10 (debit asset 3000);
        balance(asset, as_of='2026-03-31') == 5000,
        balance(asset) == 8000,
        balance(asset, as_of='2026-03-01') == 0."""
        entry1 = Entry(
            entry_date="2026-03-10",
            description="March entry",
            lines=(
                Line(account_id=self.asset_id, debit_minor=5000),
                Line(account_id=self.expense_id, credit_minor=5000),
            ),
            source_type="manual",
            source_key="test-asof-001",
        )
        entry2 = Entry(
            entry_date="2026-04-10",
            description="April entry",
            lines=(
                Line(account_id=self.asset_id, debit_minor=3000),
                Line(account_id=self.expense_id, credit_minor=3000),
            ),
            source_type="manual",
            source_key="test-asof-002",
        )
        with tx(self.conn):
            post(self.conn, entry1)
            post(self.conn, entry2)

        self.assertEqual(balance(self.conn, self.asset_id, as_of="2026-03-31"), 5000)
        self.assertEqual(balance(self.conn, self.asset_id), 8000)
        self.assertEqual(balance(self.conn, self.asset_id, as_of="2026-03-01"), 0)

    def test_natural_balance_credit_normal(self):
        """On the liability account, a credit of 320000 gives
        balance() == -320000 and natural_balance() == 320000;
        on the asset account a debit of 50000 gives both 50000."""
        # A credit to the liability (its normal side) against an expense debit,
        # i.e. a card charge. debit-positive balance() must read -320000.
        entry = Entry(
            entry_date="2026-11-02",
            description="Liability test",
            lines=(
                Line(account_id=self.liability_id, credit_minor=320000),
                Line(account_id=self.expense_id, debit_minor=320000),
            ),
            source_type="manual",
            source_key="test-nb-001",
        )
        with tx(self.conn):
            post(self.conn, entry)

        self.assertEqual(balance(self.conn, self.liability_id), -320000)
        self.assertEqual(natural_balance(self.conn, self.liability_id), 320000)

        # Asset account with a debit
        entry2 = Entry(
            entry_date="2026-11-02",
            description="Asset test",
            lines=(
                Line(account_id=self.asset_id, debit_minor=50000),
                Line(account_id=self.expense_id, credit_minor=50000),
            ),
            source_type="manual",
            source_key="test-nb-002",
        )
        with tx(self.conn):
            post(self.conn, entry2)

        self.assertEqual(balance(self.conn, self.asset_id), 50000)
        self.assertEqual(natural_balance(self.conn, self.asset_id), 50000)

    def test_post_rejects_float_amounts(self):
        """A float amount must never reach the journal (AGENTS §1).

        Without a type guard SQLite stores 12.5 as REAL and the sen invariant
        is silently broken.
        """
        entry = Entry(
            entry_date="2026-11-02",
            description="float probe",
            lines=(
                # Deliberately a float — the guard must reject it at runtime.
                Line(account_id=self.asset_id, debit_minor=12.5),  # type: ignore[arg-type]
                Line(account_id=self.expense_id, credit_minor=12.5),  # type: ignore[arg-type]
            ),
            source_key="test-float-001",
        )
        with self.assertRaises(ValidationError) as ctx:
            with tx(self.conn):
                post(self.conn, entry)
        self.assertEqual(ctx.exception.code, "bad_line")
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM journal_line").fetchone()[0], 0
        )

    def test_natural_balance_unknown_account(self):
        """natural_balance(conn, 999999) → NotFoundError code=='account_not_found'."""
        with self.assertRaises(NotFoundError) as ctx:
            natural_balance(self.conn, 999999)
        self.assertEqual(ctx.exception.code, "account_not_found")


if __name__ == "__main__":
    unittest.main()
