"""Tests for modules/snapshots.py — 14 tests.

Seeded accounts: 1000 (asset, bank), 2000 (liability, card), 5100 (expense),
3010 = resolve('unreconciled').  The adjustment tests assert the actual
debit/credit sides of the posted lines — that is what catches a sign flip.
"""
from __future__ import annotations

import datetime
import os
import shutil
import tempfile
import unittest

from core.db import connect, q, q1
from core.errors import ConflictError, ValidationError
from core.ledger import entry_lines, natural_balance
from modules.accounts import resolve
from modules.snapshots import latest, record, status
from modules.transactions import create
from tools.migrate import migrate, seed_if_empty

_STATUS_KEYS = {
    "account_id", "code", "name", "subtype", "type", "normal_side",
    "ledger_minor", "actual_minor", "difference_minor", "as_of_date",
    "days_since", "stale",
}


class TestSnapshots(unittest.TestCase):
    """Tests for modules/snapshots.py."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)
        migrate(self.conn)
        seed_if_empty(self.conn)

        self.asset_id = self._id_by_code("1000")       # asset, bank
        self.savings_id = self._id_by_code("1010")     # asset, bank
        self.card_id = self._id_by_code("2000")        # liability, card
        self.groceries_id = self._id_by_code("5100")   # expense
        self.unrecon_id = resolve(self.conn, "unreconciled")  # 3010

    def tearDown(self):
        self.conn.close()
        try:
            shutil.rmtree(self.tmpdir)
        except PermissionError:
            pass

    def _id_by_code(self, code: str) -> int:
        row = q1(
            self.conn,
            "SELECT id FROM account WHERE code = :code",
            code=code,
        )
        assert row is not None
        return int(row["id"])

    def _journal_count(self) -> int:
        row = q1(self.conn, "SELECT COUNT(*) AS cnt FROM journal_entry")
        return int(row["cnt"])

    def _opening_asset(self, amount_minor: int) -> None:
        create(
            self.conn,
            "opening",
            "2026-11-01",
            "Opening",
            amount_minor,
            to_account_id=self.asset_id,
        )

    def _adjustment_lines(self, entry_id: int) -> dict[int, tuple[int, int]]:
        """{account_id: (debit_minor, credit_minor)} for one entry."""
        return {
            int(l["account_id"]): (int(l["debit_minor"]), int(l["credit_minor"]))
            for l in entry_lines(self.conn, entry_id)
        }

    def _status_row(self, as_of: str, account_id: int) -> dict:
        rows = status(self.conn, as_of=as_of)
        match = [r for r in rows if r["account_id"] == account_id]
        assert len(match) == 1
        return match[0]

    # ------------------------------------------------------------------
    # record() — difference, zero difference, the four adjustment cases
    # ------------------------------------------------------------------

    def test_snapshot_records_difference(self):
        """Opening 100000, observed 120000, adjust=False → difference only."""
        self._opening_asset(100000)
        before = self._journal_count()
        rec = record(self.conn, self.asset_id, "2026-11-02", 120000, adjust=False)
        self.assertEqual(rec["difference_minor"], 20000)
        self.assertEqual(rec["ledger_balance_minor"], 100000)
        self.assertEqual(rec["actual_balance_minor"], 120000)
        self.assertIsNone(rec["adjustment_entry_id"])
        self.assertEqual(self._journal_count(), before)

    def test_snapshot_zero_difference_posts_nothing(self):
        """actual == ledger → difference 0, no entry, even with adjust=True."""
        self._opening_asset(100000)
        before = self._journal_count()
        rec = record(self.conn, self.asset_id, "2026-11-02", 100000, adjust=True)
        self.assertEqual(rec["difference_minor"], 0)
        self.assertIsNone(rec["adjustment_entry_id"])
        self.assertEqual(self._journal_count(), before)

    def test_snapshot_adjust_asset_increase(self):
        """Asset: Dr account 20000 / Cr 3010 20000."""
        self._opening_asset(100000)
        rec = record(self.conn, self.asset_id, "2026-11-02", 120000, adjust=True)
        self.assertIsNotNone(rec["adjustment_entry_id"])
        lines = self._adjustment_lines(rec["adjustment_entry_id"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[self.asset_id], (20000, 0))     # Dr account
        self.assertEqual(lines[self.unrecon_id], (0, 20000))    # Cr unrecon
        self.assertEqual(natural_balance(self.conn, self.asset_id), 120000)

    def test_snapshot_adjust_asset_decrease(self):
        """Asset: Dr 3010 15000 / Cr account 15000."""
        self._opening_asset(100000)
        rec = record(self.conn, self.asset_id, "2026-11-02", 85000, adjust=True)
        self.assertIsNotNone(rec["adjustment_entry_id"])
        lines = self._adjustment_lines(rec["adjustment_entry_id"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[self.unrecon_id], (15000, 0))    # Dr unrecon
        self.assertEqual(lines[self.asset_id], (0, 15000))      # Cr account
        self.assertEqual(natural_balance(self.conn, self.asset_id), 85000)

    def test_snapshot_adjust_liability_increase(self):
        """Liability: Dr 3010 320000 / Cr card 320000."""
        rec = record(self.conn, self.card_id, "2026-11-02", 320000, adjust=True)
        self.assertIsNotNone(rec["adjustment_entry_id"])
        lines = self._adjustment_lines(rec["adjustment_entry_id"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[self.unrecon_id], (320000, 0))   # Dr unrecon
        self.assertEqual(lines[self.card_id], (0, 320000))      # Cr card
        self.assertEqual(natural_balance(self.conn, self.card_id), 320000)

    def test_snapshot_adjust_liability_decrease(self):
        """Liability: Dr card 20000 / Cr 3010 20000."""
        create(
            self.conn,
            "opening",
            "2026-11-01",
            "Opening",
            320000,
            to_account_id=self.card_id,
        )
        rec = record(self.conn, self.card_id, "2026-11-02", 300000, adjust=True)
        self.assertIsNotNone(rec["adjustment_entry_id"])
        lines = self._adjustment_lines(rec["adjustment_entry_id"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[self.card_id], (20000, 0))       # Dr card
        self.assertEqual(lines[self.unrecon_id], (0, 20000))     # Cr unrecon
        self.assertEqual(natural_balance(self.conn, self.card_id), 300000)

    def test_snapshot_ledger_matches_actual_after_adjust(self):
        """After every adjust, natural_balance as of the date == actual."""
        # Asset increase, then a later decrease on the same account.
        self._opening_asset(100000)
        record(self.conn, self.asset_id, "2026-11-02", 120000, adjust=True)
        self.assertEqual(
            natural_balance(self.conn, self.asset_id, "2026-11-02"), 120000
        )
        record(self.conn, self.asset_id, "2026-11-05", 85000, adjust=True)
        self.assertEqual(
            natural_balance(self.conn, self.asset_id, "2026-11-05"), 85000
        )
        # Liability increase, then a later decrease.
        record(self.conn, self.card_id, "2026-11-02", 320000, adjust=True)
        self.assertEqual(
            natural_balance(self.conn, self.card_id, "2026-11-02"), 320000
        )
        record(self.conn, self.card_id, "2026-11-05", 300000, adjust=True)
        self.assertEqual(
            natural_balance(self.conn, self.card_id, "2026-11-05"), 300000
        )

    # ------------------------------------------------------------------
    # record() — rejections
    # ------------------------------------------------------------------

    def test_snapshot_rejects_backdated(self):
        """A date before the latest snapshot → ConflictError."""
        record(self.conn, self.asset_id, "2026-11-10", 100000, adjust=False)
        with self.assertRaises(ConflictError) as ctx:
            record(self.conn, self.asset_id, "2026-11-09", 90000)
        self.assertEqual(ctx.exception.code, "backdated_snapshot")

    def test_snapshot_rejects_expense_account(self):
        """A 5100 expense account → ValidationError('wrong_account_type')."""
        with self.assertRaises(ValidationError) as ctx:
            record(self.conn, self.groceries_id, "2026-11-02", 100000)
        self.assertEqual(ctx.exception.code, "wrong_account_type")

    # ------------------------------------------------------------------
    # status()
    # ------------------------------------------------------------------

    def test_status_returns_latest_per_account(self):
        """One row per non-archived asset/liability; the newer snapshot wins."""
        expected = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM account"
            " WHERE type IN ('asset','liability') AND archived = 0",
        )
        rows = status(self.conn, as_of="2026-11-02")
        self.assertEqual(len(rows), int(expected["cnt"]))
        self.assertTrue(all(set(r.keys()) == _STATUS_KEYS for r in rows))
        # Two snapshots on one account → the row carries the newer pair.
        record(self.conn, self.asset_id, "2026-11-01", 100000, adjust=False)
        record(self.conn, self.asset_id, "2026-11-02", 120000, adjust=False)
        row = self._status_row("2026-11-02", self.asset_id)
        self.assertEqual(row["as_of_date"], "2026-11-02")
        self.assertEqual(row["actual_minor"], 120000)

    def test_status_marks_stale(self):
        """Far-past snapshot → stale with the exact day count; today → fresh."""
        record(self.conn, self.asset_id, "2020-01-01", 100000, adjust=False)
        expected_days = (
            datetime.date(2026, 11, 2) - datetime.date(2020, 1, 1)
        ).days
        row = self._status_row("2026-11-02", self.asset_id)
        self.assertTrue(row["stale"])
        self.assertEqual(row["days_since"], expected_days)
        # A snapshot dated `as_of` itself is not stale.
        record(self.conn, self.asset_id, "2026-11-02", 110000, adjust=False)
        row = self._status_row("2026-11-02", self.asset_id)
        self.assertFalse(row["stale"])
        self.assertEqual(row["days_since"], 0)

    def test_status_missing_snapshot_has_none(self):
        """A never-recorded account carries Nones and is stale."""
        row = self._status_row("2026-11-02", self.savings_id)
        self.assertIsNone(row["actual_minor"])
        self.assertIsNone(row["difference_minor"])
        self.assertIsNone(row["as_of_date"])
        self.assertIsNone(row["days_since"])
        self.assertTrue(row["stale"])

    # ------------------------------------------------------------------
    # the difference is derived at read time, never stored (migration 0002)
    # ------------------------------------------------------------------

    def test_difference_is_derived_not_stored(self):
        """The row carries facts only; status() still derives the difference."""
        self._opening_asset(100000)
        rec = record(self.conn, self.asset_id, "2026-11-02", 120000,
                     adjust=True)
        self.assertIsNotNone(rec["adjustment_entry_id"])
        cols = {
            r["name"]
            for r in q(self.conn, "PRAGMA table_info(balance_snapshot)")
        }
        self.assertNotIn("ledger_balance_minor", cols)
        self.assertNotIn("difference_minor", cols)
        # The adjustment closed the gap, so the derived difference is zero.
        row = self._status_row("2026-11-02", self.asset_id)
        self.assertEqual(row["difference_minor"], 0)

    def test_difference_tracks_later_backdated_entry(self):
        """A posting dated on/before the snapshot date moves the derived
        difference — the old stored column could never do that."""
        self._opening_asset(100000)
        record(self.conn, self.asset_id, "2026-11-05", 120000, adjust=False)
        row = self._status_row("2026-11-05", self.asset_id)
        self.assertEqual(row["difference_minor"], 20000)

        # Posted after the snapshot, but dated on/before it.
        create(
            self.conn,
            "expense",
            "2026-11-04",
            "Backdated groceries",
            15000,
            from_account_id=self.asset_id,
            category_account_id=self.groceries_id,
        )

        row = self._status_row("2026-11-05", self.asset_id)
        self.assertEqual(row["difference_minor"], 35000)


if __name__ == "__main__":
    unittest.main()
