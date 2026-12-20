"""Tests for modules/planner.py — forecast, safe_to_spend, goal_progress.

Acceptance tests named in tasks/P11.md:
  1. test_forecast_three_months
  2. test_forecast_uses_budget_when_set
  3. test_forecast_falls_back_to_average
  4. test_forecast_states_basis
  5. test_safe_to_spend_subtracts_committed
  6. test_safe_to_spend_can_go_negative
  7. test_goal_progress_from_account_balance
  8. test_goal_months_remaining_rounds_up
  9. test_goal_months_remaining_none_when_no_plan
"""
from __future__ import annotations

import os
import tempfile
import unittest

from core.db import connect, execute, q1, tx
from modules.budget import set_plan
from modules.planner import forecast, goal_progress, safe_to_spend
from modules.recurring import create as recurring_create
from modules.transactions import create
from tools.migrate import migrate, seed_if_empty


def _account_id(conn, code: str) -> int:
    return int(q1(conn, "SELECT id FROM account WHERE code = :c", c=code)["id"])


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conn = connect(os.path.join(self._tmp.name, "t.db"))
        migrate(self.conn)
        seed_if_empty(self.conn)
        self.BANK = _account_id(self.conn, "1000")    # asset, liquid
        self.SAVINGS = _account_id(self.conn, "1010")  # asset, liquid
        self.CARD = _account_id(self.conn, "2000")    # liability, card
        self.SALARY = _account_id(self.conn, "4000")  # income
        self.GROCERY = _account_id(self.conn, "5100")  # expense

    def tearDown(self):
        self.conn.close()

    # ---- helpers --------------------------------------------------------

    def _month_history(self, period: str, income_minor: int = 800000,
                       expense_minor: int = 300000):
        """One income and one expense in *period* through account 1000."""
        y, m = period.split("-")
        create(self.conn, "income", f"{y}-{m}-25", f"Salary {period}",
               income_minor, to_account_id=self.BANK, category_account_id=self.SALARY)
        create(self.conn, "expense", f"{y}-{m}-15", f"Groceries {period}",
               expense_minor, from_account_id=self.BANK, category_account_id=self.GROCERY)

    def _goal(self, account_id: int, target_minor: int,
              monthly_planned_minor: int = 0, status: str = "active"):
        with tx(self.conn):
            execute(self.conn,
                    "INSERT INTO goal (name, account_id, target_minor,"
                    " target_date, monthly_planned_minor, status, created_at)"
                    " VALUES (:n, :a, :t, :d, :m, :s, :c)",
                    n=f"Goal {account_id}", a=account_id, t=target_minor,
                    d="2030-12-31", m=monthly_planned_minor, s=status,
                    c="2026-11-03T00:00:00Z")

    # ---- 1. forecast: three months, opening/closing chain ---------------

    def test_forecast_three_months(self):
        for p in ("2026-07", "2026-08", "2026-09"):
            self._month_history(p)
        rows = forecast(self.conn, 3, "2026-10-15")
        self.assertEqual([r["period"] for r in rows],
                         ["2026-10", "2026-11", "2026-12"])
        # Three months of +500000 each = 1500000 in the bank.
        self.assertEqual(rows[0]["opening_minor"], 1500000)
        for prev, cur in zip(rows, rows[1:]):
            self.assertEqual(cur["opening_minor"], prev["closing_minor"])
        for r in rows:
            self.assertEqual(r["closing_minor"],
                             r["opening_minor"] + r["income_minor"]
                             - r["expense_minor"])

    # ---- 2. forecast uses the budget when one is set --------------------

    def test_forecast_uses_budget_when_set(self):
        for p in ("2026-07", "2026-08", "2026-09"):
            self._month_history(p)
        set_plan(self.conn, "2026-10",
                 [{"account_id": self.GROCERY, "planned_minor": 350000}])
        row = forecast(self.conn, 1, "2026-10-15")[0]
        self.assertEqual(row["expense_basis"], "budget")
        self.assertEqual(row["expense_minor"], 350000)

    # ---- 3. forecast falls back to the average --------------------------

    def test_forecast_falls_back_to_average(self):
        for p in ("2026-07", "2026-08", "2026-09"):
            self._month_history(p)
        row = forecast(self.conn, 1, "2026-10-15")[0]
        self.assertEqual(row["expense_basis"], "average")
        self.assertEqual(row["expense_minor"], 300000)
        self.assertEqual(row["income_basis"], "average")
        self.assertEqual(row["income_minor"], 800000)

    # ---- 4. forecast states its basis ------------------------------------

    def test_forecast_states_basis(self):
        for p in ("2026-07", "2026-08", "2026-09"):
            self._month_history(p)
        # No recurring income: the row reports 'average'.
        self.assertEqual(forecast(self.conn, 1, "2026-10-15")[0]["income_basis"],
                         "average")
        # Same row with an in-effect recurring income: 'recurring'.
        recurring_create(self.conn, description="Monthly pay", kind="income",
                         amount_minor=800000, day_of_month=25,
                         to_account_id=self.BANK, category_account_id=self.SALARY)
        row = forecast(self.conn, 1, "2026-10-15")[0]
        self.assertEqual(row["income_basis"], "recurring")
        self.assertEqual(row["income_minor"], 800000)

    # ---- 5. safe_to_spend subtracts committed ----------------------------

    def test_safe_to_spend_subtracts_committed(self):
        create(self.conn, "opening", "2026-07-01", "Opening", 1000000,
               to_account_id=self.BANK)
        create(self.conn, "expense", "2026-07-05", "Card groceries", 200000,
               from_account_id=self.CARD, category_account_id=self.GROCERY)
        recurring_create(self.conn, description="Sub", kind="expense",
                         amount_minor=50000, day_of_month=28,
                         from_account_id=self.BANK, category_account_id=self.GROCERY)
        self._goal(self.BANK, 1000000, monthly_planned_minor=100000)
        s = safe_to_spend(self.conn, "2026-10-15")
        self.assertEqual(s["liquid_minor"], 1000000)
        self.assertEqual(s["cards_owed_minor"], 200000)
        self.assertEqual(s["committed_remaining_minor"], 50000)
        self.assertEqual(s["planned_savings_minor"], 100000)
        self.assertEqual(s["safe_minor"], 650000)

    # ---- 6. safe_to_spend can go negative --------------------------------

    def test_safe_to_spend_can_go_negative(self):
        create(self.conn, "opening", "2026-07-01", "Opening", 100000,
               to_account_id=self.BANK)
        create(self.conn, "expense", "2026-07-05", "Card groceries", 300000,
               from_account_id=self.CARD, category_account_id=self.GROCERY)
        recurring_create(self.conn, description="Sub", kind="expense",
                         amount_minor=200000, day_of_month=28,
                         from_account_id=self.BANK, category_account_id=self.GROCERY)
        self._goal(self.BANK, 1000000, monthly_planned_minor=100000)
        s = safe_to_spend(self.conn, "2026-10-15")
        self.assertEqual(s["safe_minor"], -500000)
        self.assertLess(s["safe_minor"], 0)

    # ---- 6b. review 2026-12-20 #15: an archived card is still a debt ------

    def test_safe_to_spend_counts_archived_card_debt(self):
        """A debt you still owe is still a debt even if the account is
        archived. Archiving a card with a remaining balance must not silently
        drop it out of ``cards_owed_minor`` and inflate ``safe_minor``."""
        create(self.conn, "opening", "2026-07-01", "Opening", 500000,
               to_account_id=self.BANK)
        create(self.conn, "expense", "2026-07-05", "Card groceries", 200000,
               from_account_id=self.CARD, category_account_id=self.GROCERY)
        # Archive the card — it still carries a 2000.00 balance.
        execute(self.conn, "UPDATE account SET archived = 1 WHERE id = :aid",
                aid=self.CARD)
        s = safe_to_spend(self.conn, "2026-10-15")
        self.assertEqual(s["cards_owed_minor"], 200000,
                         "archived card debt vanished from safe_to_spend")
        self.assertEqual(s["safe_minor"], 300000)

    # ---- 7. goal progress from the account balance -----------------------

    def test_goal_progress_from_account_balance(self):
        create(self.conn, "opening", "2026-07-01", "Opening", 400000,
               to_account_id=self.BANK)
        self._goal(self.BANK, 1000000, monthly_planned_minor=250000)
        g = goal_progress(self.conn, "2026-10-15")[0]
        self.assertEqual(g["balance_minor"], 400000)
        self.assertEqual(g["target_minor"], 1000000)
        self.assertEqual(g["gap_minor"], 600000)
        self.assertEqual(g["pct_bp"], 4000)
        self.assertEqual(g["monthly_planned_minor"], 250000)

    # ---- 8. months_remaining rounds up ------------------------------------

    def test_goal_months_remaining_rounds_up(self):
        create(self.conn, "opening", "2026-07-01", "Opening A", 400000,
               to_account_id=self.BANK)
        create(self.conn, "opening", "2026-07-02", "Opening B", 500000,
               to_account_id=self.SAVINGS)
        self._goal(self.BANK, 1000000, monthly_planned_minor=250000)
        self._goal(self.SAVINGS, 1000000, monthly_planned_minor=250000)
        by_gap = {g["gap_minor"]: g for g in goal_progress(self.conn, "2026-10-15")}
        self.assertEqual(by_gap[600000]["months_remaining"], 3)  # 600000/250000
        self.assertEqual(by_gap[500000]["months_remaining"], 2)  # exactly 2

    # ---- 9. months_remaining is None when there is no plan ---------------

    def test_goal_months_remaining_none_when_no_plan(self):
        create(self.conn, "opening", "2026-07-01", "Opening A", 400000,
               to_account_id=self.BANK)
        create(self.conn, "opening", "2026-07-02", "Opening B", 1000000,
               to_account_id=self.SAVINGS)
        self._goal(self.BANK, 1000000, monthly_planned_minor=0)
        self._goal(self.SAVINGS, 1000000, monthly_planned_minor=0)
        by_gap = {g["gap_minor"]: g for g in goal_progress(self.conn, "2026-10-15")}
        self.assertIsNone(by_gap[600000]["months_remaining"])  # gap, no plan
        self.assertEqual(by_gap[0]["months_remaining"], 0)     # fully funded

    # ---- 10. reviewer regression: the fallback must not decay -----------

    def test_forecast_average_does_not_decay(self):
        """The 3-month fallback is anchored before the forecast window.

        Recomputing it inside the loop walks through months that have no data
        yet, so income fell 800000 -> 533333 -> 266667 and the forecast decayed
        toward zero the further out it looked. That is the worst possible bug
        in a planner: it reads as a real decline.
        """
        for period in ("2026-07", "2026-08", "2026-09"):
            self._month_history(period)
        rows = forecast(self.conn, 3, as_of="2026-10-15")
        self.assertEqual([r["income_minor"] for r in rows], [800000] * 3)
        self.assertEqual([r["expense_minor"] for r in rows], [300000] * 3)
        self.assertEqual([r["closing_minor"] for r in rows],
                         [2000000, 2500000, 3000000])
        self.assertEqual({r["income_basis"] for r in rows}, {"average"})
        self.assertEqual({r["expense_basis"] for r in rows}, {"average"})


if __name__ == "__main__":
    unittest.main()
