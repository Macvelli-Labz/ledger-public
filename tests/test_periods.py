"""Tests for core/periods.py — the calendar helpers and the one clock."""
from __future__ import annotations

import datetime
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from core import periods
from core.db import connect, q1
from core.errors import ValidationError
from core.periods import add_months, days_elapsed, days_in_month, month_range, period_of
from modules import budget, goals, planner, recurring, reports, snapshots
from modules.transactions import create as txn_create


class TestPeriods(unittest.TestCase):
    """Tests for core/periods.py."""

    def test_period_of(self):
        self.assertEqual(period_of("2026-11-02"), "2026-11")
        with self.assertRaises(ValidationError) as ctx:
            period_of("x")
        # Should raise 'bad_date' since 'x' fails date validation
        self.assertEqual(ctx.exception.code, "bad_date")

    def test_month_range(self):
        self.assertEqual(month_range("2026-11"), ("2026-11-01", "2026-11-30"))
        self.assertEqual(month_range("2024-02"), ("2024-02-01", "2024-02-29"))

    def test_days_in_month_leap_year(self):
        self.assertEqual(days_in_month("2024-02"), 29)
        self.assertEqual(days_in_month("2026-02"), 28)
        self.assertEqual(days_in_month("2026-11"), 30)
        self.assertEqual(days_in_month("2026-12"), 31)

    def test_add_months_crosses_year(self):
        self.assertEqual(add_months("2026-12", 1), "2027-01")
        self.assertEqual(add_months("2026-01", -1), "2025-12")
        self.assertEqual(add_months("2026-11", 0), "2026-11")
        self.assertEqual(add_months("2026-01", 13), "2027-02")

    def test_rejects_impossible_calendar_date(self):
        for bad in ["2026-02-30", "2026-02-29", "2026-04-31", "2026-00-10"]:
            with self.assertRaises(ValidationError) as ctx:
                period_of(bad)
            self.assertEqual(ctx.exception.code, "bad_date")
        # 2024 is a leap year, so 29 February is valid there
        self.assertEqual(period_of("2024-02-29"), "2024-02")

    def test_today_local_is_a_plain_calendar_date(self):
        """today_local() is a plain local calendar date, 'YYYY-MM-DD'."""
        today = periods.today_local()
        self.assertIsInstance(today, str)
        self.assertRegex(today, r"^\d{4}-\d{2}-\d{2}$")
        # A real calendar date, and the machine's local one — not a timestamp.
        self.assertEqual(today, datetime.date.fromisoformat(today).isoformat())
        self.assertEqual(today, datetime.date.today().isoformat())


class TestOneClock(unittest.TestCase):
    """Pin ``core.periods.today_local`` once — every user-day consumer follows.

    Malaysia is UTC+8: between 00:00 and 08:00 local, a UTC 'today' is still
    the previous day. P23 makes the user's local day the single clock for
    every default that means 'the user's day'. Audit timestamps
    (``created_at``) keep UTC and are deliberately not covered here.
    """

    PINNED = "2026-03-15"

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._db = os.path.join(self._tmpdir, "t.db")
        os.environ["PF_DB"] = self._db
        self.app = create_app()
        self.client = TestClient(self.app)
        self.client.__enter__()  # lifespan: migrate + seed the COA
        self.conn = connect(self._db)  # same file, direct handle
        self.BANK = self._account_id("1000")
        self.GROCERY = self._account_id("5100")
        # Facts around the pinned date, every one with an explicit date.
        txn_create(self.conn, "opening", "2026-03-01", "Opening", 500000,
                   to_account_id=self.BANK)
        txn_create(self.conn, "expense", "2026-03-14", "Groceries before",
                   10000, from_account_id=self.BANK,
                   category_account_id=self.GROCERY)
        txn_create(self.conn, "expense", "2026-03-16", "Groceries after",
                   20000, from_account_id=self.BANK,
                   category_account_id=self.GROCERY)
        snapshots.record(self.conn, self.BANK, "2026-03-10", 490000,
                         adjust=False)
        goals.create(self.conn, name="Holiday", account_id=self.BANK,
                     target_minor=3000000, monthly_planned_minor=0,
                     target_date="2026-06-10")
        recurring.create(self.conn, description="Streaming", kind="expense",
                         amount_minor=12000, day_of_month=12,
                         from_account_id=self.BANK,
                         category_account_id=self.GROCERY)

    def tearDown(self):
        self.conn.close()
        self.client.__exit__(None, None, None)
        os.environ.pop("PF_DB", None)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _account_id(self, code: str) -> int:
        row = q1(self.conn, "SELECT id FROM account WHERE code = :c", c=code)
        return int(row["id"])

    def test_every_user_day_default_follows_the_pinned_clock(self):
        real = periods.today_local
        periods.today_local = lambda: self.PINNED
        try:
            # planner: safe_to_spend names the pinned day; forecast starts
            # from its month.
            self.assertEqual(planner.safe_to_spend(self.conn)["as_of"],
                             self.PINNED)
            self.assertEqual(
                planner.forecast(self.conn, months=1)[0]["period"],
                "2026-03")

            # snapshots.status: days_since measured from the pinned date.
            rows = {r["account_id"]: r for r in snapshots.status(self.conn)}
            bank = rows[self.BANK]
            self.assertEqual(bank["as_of_date"], "2026-03-10")
            self.assertEqual(bank["days_since"], 5)
            self.assertFalse(bank["stale"])

            # budget.plan_vs_actual: the default today drives days_elapsed.
            self.assertEqual(
                budget.plan_vs_actual(self.conn, "2026-03")["days_elapsed"],
                15)

            # goals.list_goals: months_remaining from a 2026-03-15 base.
            listed = goals.list_goals(self.conn)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["months_remaining"], 3)

            # reports.account_balances: default reference date.
            balances = {r["account_id"]: r
                        for r in reports.account_balances(self.conn)}
            self.assertEqual(balances[self.BANK]["days_since"], 5)

            # API: the dashboard default is the pinned day, not a UTC day.
            dash = self.client.get("/api/dashboard")
            self.assertEqual(dash.status_code, 200)
            self.assertEqual(dash.json()["as_of"], self.PINNED)

            # API: net-worth default equals the explicit 2026-03-15 view
            # (the 2026-03-16 entry is excluded), not a later real day.
            nw_default = self.client.get("/api/reports/net-worth").json()
            nw_15 = self.client.get("/api/reports/net-worth",
                                    params={"as_of": "2026-03-15"}).json()
            nw_16 = self.client.get("/api/reports/net-worth",
                                    params={"as_of": "2026-03-16"}).json()
            self.assertEqual(nw_default["as_of"], self.PINNED)
            self.assertEqual(nw_default["net_minor"], nw_15["net_minor"])
            self.assertNotEqual(nw_default["net_minor"], nw_16["net_minor"])

            # API: trial-balance default excludes the 2026-03-16 entry.
            tb = self.client.get("/api/reports/trial-balance")
            self.assertEqual(tb.status_code, 200)
            tb_rows = tb.json()
            by_acct = {r["account_id"]: r for r in tb_rows}
            self.assertEqual(by_acct[self.GROCERY]["dr_minor"], 10000)
            self.assertEqual(sum(r["dr_minor"] for r in tb_rows),
                             sum(r["cr_minor"] for r in tb_rows))

            # post-due: today_day defaults to the pinned day (15), so the
            # day-12 item is due and posts on its own day.
            pd = self.client.post("/api/plan/recurring/post-due",
                                  json={"period": "2026-03"})
            self.assertEqual(pd.status_code, 200)
            body = pd.json()
            self.assertEqual(body["already"], 0)
            self.assertEqual(len(body["posted"]), 1)
            entry_date = q1(
                self.conn,
                "SELECT entry_date FROM journal_entry WHERE id = :i",
                i=body["posted"][0]["entry_id"])["entry_date"]
            self.assertEqual(entry_date, "2026-03-12")
        finally:
            periods.today_local = real


if __name__ == "__main__":
    unittest.main()
