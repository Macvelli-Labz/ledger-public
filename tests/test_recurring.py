"""Tests for modules/recurring.py — 8 tests.

Shared fixture (built in setUp, all through modules.recurring.create for items):
    recurring item 5000, expense, day 5  (from 1000, category 5100)
    recurring item 3000, expense, day 20 (from 1000, category 5110)
    income 800000, day 25
    transfer 50000, day 25

Every test uses period '2026-10' (31 days).
"""
from __future__ import annotations

import tempfile
import unittest

from core.db import connect, q1, tx
from core.errors import ValidationError
from modules.recurring import committed_remaining, create, list_recurring, post_due
from modules.transactions import create as txn_create
from tools.migrate import migrate, seed_if_empty


class TestRecurring(unittest.TestCase):
    """Tests for modules/recurring.py."""

    def _id(self, code: str) -> int:
        row = q1(self.conn, "SELECT id FROM account WHERE code = :c", c=code)
        assert row is not None, f"seed account {code} missing"
        return int(row["id"])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect(self._tmp.name + "/t.db")
        migrate(self.conn)
        seed_if_empty(self.conn)

        self.a1000 = self._id("1000")   # asset, liquid
        self.a2000 = self._id("2000")   # liability (credit card)
        self.a5100 = self._id("5100")   # Groceries (expense)
        self.a5110 = self._id("5110")   # Dining Out (expense)
        self.a4000 = self._id("4000")   # Salary (income)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # test_create_recurring_validates_kind
    # ------------------------------------------------------------------

    def test_create_recurring_validates_kind(self):
        """kind='salary' → ValidationError('bad_kind'); and day_of_month=0 → bad_day."""
        with self.assertRaises(ValidationError) as ctx:
            create(
                self.conn,
                description="Rent",
                kind="salary",
                amount_minor=150000,
                day_of_month=1,
            )
        self.assertEqual(ctx.exception.code, "bad_kind")

        # Also verify nothing was inserted
        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM recurring",
        )
        self.assertEqual(int(cnt["cnt"]), 0)

        day_of_month = 0
        with self.assertRaises(ValidationError) as ctx:
            create(
                self.conn,
                description="Rent",
                kind="expense",
                amount_minor=150000,
                day_of_month=day_of_month,
            )
        self.assertEqual(ctx.exception.code, "bad_day")

    # ------------------------------------------------------------------
    # test_committed_remaining_from_today
    # ------------------------------------------------------------------

    def test_committed_remaining_from_today(self):
        """two expenses on days 5 and 20, today_day=10 → returns only the day-20 amount."""
        create(self.conn, description="Rent base", kind="expense",
               amount_minor=5000, day_of_month=5,
               from_account_id=self.a1000, category_account_id=self.a5100)
        create(self.conn, description="Dining base", kind="expense",
               amount_minor=3000, day_of_month=20,
               from_account_id=self.a1000, category_account_id=self.a5110)

        result = committed_remaining(self.conn, "2026-10", 10)
        self.assertEqual(result, 3000)

    # ------------------------------------------------------------------
    # test_committed_remaining_excludes_income
    # ------------------------------------------------------------------

    def test_committed_remaining_excludes_income(self):
        """an active income of 800000 on day 25 plus a transfer of 50000 on day 25,
        today_day=1 → returns 50000, not 850000."""
        create(self.conn, description="Salary", kind="income",
               amount_minor=800000, day_of_month=25,
               to_account_id=self.a1000, category_account_id=self.a4000)
        create(self.conn, description="Transfer to savings", kind="transfer",
               amount_minor=50000, day_of_month=25,
               from_account_id=self.a1000, to_account_id=self.a2000)

        result = committed_remaining(self.conn, "2026-10", 1)
        self.assertEqual(result, 50000)

    # ------------------------------------------------------------------
    # test_committed_remaining_respects_end_period
    # ------------------------------------------------------------------

    def test_committed_remaining_respects_end_period(self):
        """an expense with end_period='2026-09' → not counted for '2026-10'."""
        create(self.conn, description="Old item", kind="expense",
               amount_minor=7000, day_of_month=10,
               from_account_id=self.a1000, category_account_id=self.a5100,
               end_period="2026-09")

        result = committed_remaining(self.conn, "2026-10", 1)
        self.assertEqual(result, 0)

    # ------------------------------------------------------------------
    # test_post_due_posts_due_items
    # ------------------------------------------------------------------

    def test_post_due_posts_due_items(self):
        """an expense due on day 5, today_day=10 → one entry posted,
        journal_entry count 1, already_posted False, entry_date == '2026-10-05'."""
        create(self.conn, description="Rent", kind="expense",
               amount_minor=1500, day_of_month=5,
               from_account_id=self.a1000, category_account_id=self.a5100)

        results = post_due(self.conn, "2026-10", 10)
        self.assertEqual(len(results), 1)

        r = results[0]
        self.assertFalse(r["already_posted"])
        self.assertEqual(r["recurring_id"], 1)

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM journal_entry",
        )
        self.assertEqual(int(cnt["cnt"]), 1)

        entry = q1(
            self.conn,
            "SELECT entry_date FROM journal_entry WHERE id = :eid",
            eid=r["entry_id"],
        )
        self.assertEqual(entry["entry_date"], "2026-10-05")

    # ------------------------------------------------------------------
    # test_post_due_is_idempotent
    # ------------------------------------------------------------------

    def test_post_due_is_idempotent(self):
        """run post_due twice: the second returns already_posted=True for the
        same item, entry_id unchanged, and SELECT COUNT(*) FROM journal_entry
        is still 1."""
        create(self.conn, description="Rent", kind="expense",
               amount_minor=1500, day_of_month=5,
               from_account_id=self.a1000, category_account_id=self.a5100)

        results1 = post_due(self.conn, "2026-10", 10)
        first_entry_id = results1[0]["entry_id"]
        self.assertFalse(results1[0]["already_posted"])

        results2 = post_due(self.conn, "2026-10", 10)
        self.assertTrue(results2[0]["already_posted"])
        self.assertEqual(results2[0]["entry_id"], first_entry_id)

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM journal_entry",
        )
        self.assertEqual(int(cnt["cnt"]), 1)

    # ------------------------------------------------------------------
    # test_post_due_skips_inactive
    # ------------------------------------------------------------------

    def test_post_due_skips_inactive(self):
        """an item with active=0 due on day 5 → post_due posts nothing for it
        and returns no row for it."""
        create(self.conn, description="Inactive rent", kind="expense",
               amount_minor=1500, day_of_month=5,
               from_account_id=self.a1000, category_account_id=self.a5100,
               active=0)

        results = post_due(self.conn, "2026-10", 10)
        self.assertEqual(len(results), 0)

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM journal_entry",
        )
        self.assertEqual(int(cnt["cnt"]), 0)

    # ------------------------------------------------------------------
    # test_post_due_skips_future_day
    # ------------------------------------------------------------------

    def test_post_due_skips_future_day(self):
        """an item due on day 28, today_day=10 → not posted."""
        create(self.conn, description="Late rent", kind="expense",
               amount_minor=1500, day_of_month=28,
               from_account_id=self.a1000, category_account_id=self.a5100)

        results = post_due(self.conn, "2026-10", 10)
        self.assertEqual(len(results), 0)

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM journal_entry",
        )
        self.assertEqual(int(cnt["cnt"]), 0)


if __name__ == "__main__":
    unittest.main()
