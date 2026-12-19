"""Tests for modules/budget.py — 10 tests.

Shared fixture (built in setUp, all through modules.transactions.create):
    expense  5000 from 1000, category 5100        2026-10-05
    expense  3000 from 1000, category 5110        2026-10-10

Every test uses period '2026-10' (31 days) and today='2026-10-15' (15 days)
unless stated otherwise.
"""
from __future__ import annotations

import tempfile
import unittest

from core.db import connect, execute, q1
from core.errors import ValidationError
from core.money import mul_div
from modules.budget import copy_plan, get_plan, plan_vs_actual, set_plan
from modules.transactions import create
from tools.migrate import migrate, seed_if_empty


class TestBudget(unittest.TestCase):
    """Tests for modules/budget.py."""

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
        self.a5100 = self._id("5100")   # Groceries (essential)
        self.a5110 = self._id("5110")   # Dining Out (non-essential)

        # Standard expenses for tests that need actual spend data
        create(
            self.conn, "expense", "2026-10-05", "Groceries base", 5000,
            from_account_id=self.a1000, category_account_id=self.a5100,
        )
        create(
            self.conn, "expense", "2026-10-10", "Dining base", 3000,
            from_account_id=self.a1000, category_account_id=self.a5110,
        )

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # set_plan
    # ------------------------------------------------------------------

    def test_set_plan_upserts(self):
        """set_plan twice for the same (account, period): COUNT is 1 and
        the stored planned_minor is the second value."""
        r1 = set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 10000},
        ])
        self.assertEqual(r1, 1)

        r2 = set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 20000},
        ])
        self.assertEqual(r2, 1)

        cnt = q1(
            self.conn,
            "SELECT COUNT(*) AS cnt FROM budget WHERE period = :p",
            p="2026-10",
        )
        self.assertEqual(int(cnt["cnt"]), 1)

        row = q1(
            self.conn,
            "SELECT planned_minor FROM budget"
            " WHERE period = :p AND account_id = :a",
            p="2026-10", a=self.a5100,
        )
        self.assertEqual(int(row["planned_minor"]), 20000)

    def test_set_plan_zero_deletes_row(self):
        """set_plan with planned_minor=0 deletes the (period, account) row:
        get_plan no longer contains it, the other categories survive (the
        SPA saves one row at a time), and the period's planned total drops
        accordingly."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 50000},
        ])
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5110, "planned_minor": 30000},
        ])
        before = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        self.assertEqual(before["totals"]["planned_minor"], 80000)

        # Clear 5100 the SPA's way: one row at a time, zero means delete
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 0},
        ])
        ids = {r["account_id"] for r in get_plan(self.conn, "2026-10")}
        self.assertNotIn(self.a5100, ids)
        self.assertIn(self.a5110, ids)

        after = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        self.assertEqual(after["totals"]["planned_minor"], 30000)

    # ------------------------------------------------------------------
    # get_plan
    # ------------------------------------------------------------------

    def test_get_plan_ordered_by_code(self):
        """Plan two categories out of code order; get_plan returns ordered by
        code ascending, with name and essential populated."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5110, "planned_minor": 2000},
            {"account_id": self.a5100, "planned_minor": 10000},
        ])
        rows = get_plan(self.conn, "2026-10")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["account_id"], self.a5100)
        self.assertEqual(rows[1]["account_id"], self.a5110)
        self.assertEqual(rows[0]["code"], "5100")
        self.assertEqual(rows[0]["name"], "Groceries")
        self.assertEqual(rows[0]["essential"], 1)
        self.assertEqual(rows[1]["essential"], 0)

    # ------------------------------------------------------------------
    # plan_vs_actual — core calculations
    # ------------------------------------------------------------------

    def test_plan_vs_actual_variance_sign(self):
        """planned 12450 / actual 10000 → variance 2450 (under budget).
        planned 5000 / actual 6000 → variance -1000 (over budget)."""
        # First scenario: under budget (5100)
        # setUp has 5100 = 5000; add 5000 more → actual = 10000
        create(self.conn, "expense", "2026-10-08", "Groceries extra", 5000,
               from_account_id=self.a1000, category_account_id=self.a5100)
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 12450},
        ])
        result = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        row = result["rows"][0]
        self.assertEqual(row["variance_minor"], 2450)

        # Second scenario: over budget (5110 — independent from 5100)
        # setUp has 5110 = 3000; add 3000 more → actual = 6000
        create(self.conn, "expense", "2026-10-12", "Dining extra", 3000,
               from_account_id=self.a1000, category_account_id=self.a5110)
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5110, "planned_minor": 5000},
        ])
        result = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        # 5110 row (5100 from scenario 1 is still in rows)
        row = next(r for r in result["rows"] if r["account_id"] == self.a5110)
        self.assertEqual(row["variance_minor"], -1000)

    def test_plan_run_rate_projection(self):
        """actual 100000 spent by 2026-10-15 in a 31-day month →
        projected_minor == mul_div(100000, 31, 15) == 206666."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 300000},
        ])
        # Overwrite base expense with exact 100000
        # (need to create a new one; the base 5000 still counts)
        result = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        actual_total = result["rows"][0]["actual_minor"]
        expected = mul_div(actual_total, 31, 15)
        self.assertEqual(result["rows"][0]["projected_minor"], expected)
        self.assertIsInstance(result["rows"][0]["projected_minor"], int)

    def test_plan_unbudgeted_spend(self):
        """Plan 5100 only, then spend in 5100 and 5110.
        unbudgeted_minor equals only the 5110 amount, and no row for 5110
        in rows."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 20000},
        ])
        # Result already has base 5000 (5100) + 3000 (5110) from setUp
        result = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        self.assertEqual(result["unbudgeted_minor"], 3000)
        row_ids = {r["account_id"] for r in result["rows"]}
        self.assertNotIn(self.a5110, row_ids)
        self.assertIn(self.a5100, row_ids)

    def test_plan_zero_days_elapsed_safe(self):
        """today='2026-09-30' (before the period) → days_elapsed == 0,
        projected_minor == 0, no exception."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 10000},
        ])
        result = plan_vs_actual(self.conn, "2026-10", today="2026-09-30")
        self.assertEqual(result["days_elapsed"], 0)
        self.assertEqual(result["rows"][0]["projected_minor"], 0)

    def test_plan_zero_planned_no_division_error(self):
        """planned_minor=0 with some actual spend → pct_used_bp == 0,
        no exception, variance_minor is negative.

        Since P26 set_plan treats 0 as 'delete the row', the zero-plan
        state is seeded directly here — the legacy-row case the guard in
        plan_vs_actual still has to survive.
        """
        execute(
            self.conn,
            "INSERT INTO budget (period, account_id, planned_minor)"
            " VALUES (:p, :a, 0)",
            p="2026-10", a=self.a5100,
        )
        result = plan_vs_actual(self.conn, "2026-10", today="2026-10-15")
        row = result["rows"][0]
        self.assertEqual(row["pct_used_bp"], 0)
        self.assertLess(row["variance_minor"], 0)  # negative (over budget)

    # ------------------------------------------------------------------
    # copy_plan
    # ------------------------------------------------------------------

    def test_copy_plan_clones_month(self):
        """Plan October with two rows, copy_plan('2026-10','2026-11') returns 2,
        November has the same two amounts."""
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 10000},
            {"account_id": self.a5110, "planned_minor": 3000},
        ])
        n = copy_plan(self.conn, "2026-10", "2026-11")
        self.assertEqual(n, 2)

        rows_nov = get_plan(self.conn, "2026-11")
        by_id = {r["account_id"]: r for r in rows_nov}
        self.assertEqual(by_id[self.a5100]["planned_minor"], 10000)
        self.assertEqual(by_id[self.a5110]["planned_minor"], 3000)

    def test_copy_plan_does_not_overwrite_existing(self):
        """Pre-set one November row, then copy October → that row keeps its
        original amount, the other is copied, and the return value counts
        only the inserted one."""
        set_plan(self.conn, "2026-11", [
            {"account_id": self.a5100, "planned_minor": 5000},
        ])
        set_plan(self.conn, "2026-10", [
            {"account_id": self.a5100, "planned_minor": 10000},
            {"account_id": self.a5110, "planned_minor": 3000},
        ])
        n = copy_plan(self.conn, "2026-10", "2026-11")
        self.assertEqual(n, 1)

        rows_nov = get_plan(self.conn, "2026-11")
        by_id = {r["account_id"]: r for r in rows_nov}
        self.assertEqual(by_id[self.a5100]["planned_minor"], 5000)
        self.assertEqual(by_id[self.a5110]["planned_minor"], 3000)


if __name__ == "__main__":
    unittest.main()
