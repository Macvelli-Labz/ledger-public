"""Tests for modules/reports.py — natural-direction report totals.

Every figure is in the account's NATURAL direction: an asset held is positive,
a liability owed is positive, income earned is positive, expense spent is
positive.

Shared fixture (built in setUp, all through modules.transactions.create):
    opening 5,000.00 into 1000 (asset, liquid)       2026-10-01
    opening 1,200.00 owed on 2000 (card)             2026-10-01
    expense   124.50 from 1000, category 5100        2026-10-05
    expense    50.00 from 2000 (card), category 5110 2026-10-06
    income  8,000.00 into 1000, category 4000        2026-10-10
    transfer  500.00 from 1000 to 1010               2026-10-12
    expense    60.00 from 1000, category 5100        2026-11-03

At 2026-10-31: assets 1,287,550 / liabilities 125,000 / net 1,162,550.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.db import connect, execute, q1
from modules.reports import (
    account_balances,
    cashflow,
    income_vs_expense,
    net_worth,
    net_worth_trend,
    spending_by_category,
    trial_balance,
)
from modules.snapshots import record
from modules.transactions import create
from tools.migrate import migrate, seed_if_empty


class TestReports(unittest.TestCase):
    def _id(self, code: str) -> int:
        row = q1(self.conn, "SELECT id FROM account WHERE code = :c", c=code)
        assert row is not None, f"seed account {code} missing"
        return int(row["id"])

    def _archive_direct(self, code: str) -> None:
        """Flip a seed account's archived flag with raw SQL.

        archive() is deliberately not used — its liquid guard is not what
        these tests are about. post() refuses archived accounts, so any
        posting under test must exist before the flag flips.
        """
        cur = execute(self.conn,
                      "UPDATE account SET archived = 1 WHERE code = :c",
                      c=code)
        assert cur.rowcount == 1, f"seed account {code} not found"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = connect(str(Path(self._tmp.name) / "t.db"))
        migrate(self.conn)
        seed_if_empty(self.conn)

        self.a1000 = self._id("1000")
        self.a1010 = self._id("1010")
        self.a2000 = self._id("2000")
        self.a5100 = self._id("5100")
        self.a5110 = self._id("5110")
        self.a4000 = self._id("4000")

        create(self.conn, "opening", "2026-10-01", "Opening bank", 500000,
               to_account_id=self.a1000)
        create(self.conn, "opening", "2026-10-01", "Opening card owed", 120000,
               to_account_id=self.a2000)
        create(self.conn, "expense", "2026-10-05", "Groceries", 12450,
               from_account_id=self.a1000, category_account_id=self.a5100)
        create(self.conn, "expense", "2026-10-06", "Dining out", 5000,
               from_account_id=self.a2000, category_account_id=self.a5110)
        create(self.conn, "income", "2026-10-10", "Salary", 800000,
               to_account_id=self.a1000, category_account_id=self.a4000)
        create(self.conn, "transfer", "2026-10-12", "To savings", 50000,
               from_account_id=self.a1000, to_account_id=self.a1010)
        create(self.conn, "expense", "2026-11-03", "November groceries", 6000,
               from_account_id=self.a1000, category_account_id=self.a5100)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    # -- net worth ---------------------------------------------------------

    def test_net_worth_assets_minus_liabilities(self):
        nw = net_worth(self.conn, "2026-10-31")
        self.assertEqual(nw["as_of"], "2026-10-31")
        self.assertEqual(nw["assets_minor"], 1287550)
        self.assertEqual(nw["liabilities_minor"], 125000)
        self.assertGreater(nw["liabilities_minor"], 0)  # owed reads positive
        self.assertEqual(nw["net_minor"], 1162550)
        self.assertEqual(nw["net_minor"], nw["assets_minor"] - nw["liabilities_minor"])

    def test_net_worth_equals_equity_plus_pl(self):
        nw = net_worth(self.conn, "2026-10-31")
        by_type = nw["by_type"]
        self.assertEqual(set(by_type), {"asset", "liability", "equity",
                                        "income", "expense"})
        self.assertEqual(by_type["equity"], 380000)
        self.assertEqual(by_type["income"], 800000)
        self.assertEqual(by_type["expense"], 17450)
        # The identity from Architecture §5, both sides derived independently.
        self.assertEqual(
            nw["net_minor"],
            by_type["equity"] + by_type["income"] - by_type["expense"],
        )

    # -- spending ----------------------------------------------------------

    def test_spending_by_category_excludes_transfers(self):
        rows = spending_by_category(self.conn, "2026-10-01", "2026-10-31")
        codes = {r["code"] for r in rows}
        self.assertEqual(codes, {"5100", "5110"})
        # the 500.00 transfer between 1000 and 1010 appears nowhere
        self.assertNotIn("1000", codes)
        self.assertNotIn("1010", codes)
        self.assertEqual(sum(r["spent_minor"] for r in rows), 17450)
        self.assertEqual(rows[0]["code"], "5100")
        self.assertEqual(rows[0]["spent_minor"], 12450)
        self.assertEqual(rows[1]["spent_minor"], 5000)
        self.assertEqual(rows[0]["essential"], 1)
        self.assertEqual(rows[1]["essential"], 0)

    def test_spending_share_bp_sums_to_10000(self):
        rows = spending_by_category(self.conn, "2026-10-01", "2026-10-31")
        self.assertGreater(len(rows), 0)
        self.assertEqual(sum(r["share_bp"] for r in rows), 10000)

    # -- income vs expense -------------------------------------------------

    def test_income_vs_expense_for_period(self):
        r = income_vs_expense(self.conn, "2026-10-01", "2026-10-31")
        self.assertEqual(r["date_from"], "2026-10-01")
        self.assertEqual(r["date_to"], "2026-10-31")
        self.assertEqual(r["income_minor"], 800000)
        self.assertEqual(r["expense_minor"], 17450)
        self.assertEqual(r["net_minor"], 800000 - 17450)

    # -- cashflow ----------------------------------------------------------

    def test_cashflow_closing_eq_opening_plus_net(self):
        rows = cashflow(self.conn, "2026-10-02", "2026-10-31")
        by_id = {r["account_id"]: r for r in rows}
        for r in rows:  # every row, without exception
            self.assertEqual(
                r["closing_minor"], r["opening_minor"] + r["net_minor"],
                f"row for account {r['account_id']} does not balance",
            )
        # the 5,000.00 opening landed on 2026-10-01, before the window
        bank = by_id[self.a1000]
        self.assertEqual(bank["opening_minor"], 500000)
        self.assertEqual(bank["in_minor"], 800000)
        self.assertEqual(bank["out_minor"], 12450 + 50000)
        self.assertEqual(bank["net_minor"], 737550)
        self.assertEqual(bank["closing_minor"], 1237550)
        # the card: a charge is a credit, so it lands in in_minor
        card = by_id[self.a2000]
        self.assertEqual(card["opening_minor"], 120000)
        self.assertEqual(card["in_minor"], 5000)
        self.assertEqual(card["out_minor"], 0)
        self.assertEqual(card["closing_minor"], 125000)
        # a liquid account with no window activity still gets a row
        self.assertIn(self.a1010, by_id)

    # -- trial balance -----------------------------------------------------

    def test_trial_balance_dr_equals_cr(self):
        rows = trial_balance(self.conn, "2026-10-31")
        self.assertGreater(len(rows), 0)
        total_dr = sum(r["dr_minor"] for r in rows)
        total_cr = sum(r["cr_minor"] for r in rows)
        self.assertGreater(total_dr, 0)
        self.assertEqual(total_dr, total_cr)
        for r in rows:
            if r["normal_side"] == "debit":
                self.assertEqual(r["balance_minor"], r["dr_minor"] - r["cr_minor"])
            else:
                self.assertEqual(r["balance_minor"], r["cr_minor"] - r["dr_minor"])

    # -- account balances --------------------------------------------------

    def test_account_balances_includes_snapshot(self):
        record(self.conn, self.a1000, "2026-10-15", 1200000, note="statement")
        rows = account_balances(self.conn, "2026-10-15")
        by_id = {r["account_id"]: r for r in rows}

        bank = by_id[self.a1000]
        self.assertEqual(bank["balance_minor"], 1237550)
        self.assertEqual(bank["actual_minor"], 1200000)
        self.assertEqual(bank["difference_minor"], 1200000 - 1237550)
        # an account with no snapshot reports None for both
        other = by_id[self.a1010]
        self.assertIsNone(other["actual_minor"])
        self.assertIsNone(other["difference_minor"])

    def test_account_balances_rows_carry_resolve_key(self):
        """Review 2026-11-09 §7: the dashboard matches the unreconciled
        account by resolve_key, never by a hardcoded code — every row must
        carry it, and an ordinary account carries None."""
        rows = account_balances(self.conn, "2026-10-31")
        self.assertTrue(rows)
        for r in rows:
            self.assertIn("resolve_key", r,
                          f"row for account {r['account_id']} lacks resolve_key")
        unrecon = [r for r in rows if r["resolve_key"] == "unreconciled"]
        self.assertEqual(len(unrecon), 1,
                         "exactly one account must resolve to 'unreconciled'")
        self.assertEqual(unrecon[0]["resolve_key"], "unreconciled")
        bank = [r for r in rows if r["account_id"] == self.a1000][0]
        self.assertIsNone(bank["resolve_key"])

    def test_account_balances_carry_archived_flag(self):
        """Review 2026-12-20 #15: every row carries an ``archived`` boolean
        so the UI can dim or filter archived accounts without the module
        deciding what to hide. Archived accounts are still reported."""
        self._archive_direct("1300")  # Vehicle — no postings, but archived
        rows = account_balances(self.conn, "2026-10-31")
        by_code = {r["code"]: r for r in rows}
        self.assertIn("1300", by_code,
                      "archived account vanished from account_balances")
        self.assertIs(by_code["1300"]["archived"], True)
        self.assertIs(by_code["1000"]["archived"], False)
        for r in rows:
            self.assertIsInstance(r["archived"], bool)

    # -- trend -------------------------------------------------------------

    def test_net_worth_trend_month_ends(self):
        points = net_worth_trend(self.conn, "2026-10-01", "2026-11-03")
        self.assertEqual([p["as_of"] for p in points], ["2026-10-31", "2026-11-30"])
        self.assertEqual([p["as_of"] for p in points],
                         sorted(p["as_of"] for p in points))
        self.assertEqual(points[0]["net_minor"], 1162550)
        self.assertEqual(points[-1]["net_minor"],
                         net_worth(self.conn, "2026-11-03")["net_minor"])

    def test_account_balances_reports_staleness(self):
        """The dashboard needs the snapshot age, not a second round trip."""
        record(self.conn, self.a1000, "2026-10-01", 600000)
        rows = account_balances(self.conn, "2026-11-03")
        by_id = {r["account_id"]: r for r in rows}

        bank = by_id[self.a1000]
        self.assertEqual(bank["snapshot_date"], "2026-10-01")
        self.assertEqual(bank["days_since"], 33)     # Oct 1 -> Nov 3
        self.assertIs(bank["stale"], True)           # older than 31 days

        fresh = account_balances(self.conn, "2026-10-02")
        by_id2 = {r["account_id"]: r for r in fresh}
        self.assertEqual(by_id2[self.a1000]["days_since"], 1)
        self.assertIs(by_id2[self.a1000]["stale"], False)

        never = by_id[self.a1010]
        self.assertIsNone(never["actual_minor"])
        self.assertIsNone(never["snapshot_date"])
        self.assertIsNone(never["days_since"])
        self.assertIs(never["stale"], True)          # never recorded is stale

    # -- the rule the whole module exists to protect -----------------------

    def test_natural_balance_used_not_signed(self):
        rows = account_balances(self.conn, "2026-10-31")
        by_id = {r["account_id"]: r for r in rows}

        card = by_id[self.a2000]
        self.assertEqual(card["normal_side"], "credit")
        self.assertEqual(card["balance_minor"], 125000)   # owed, not -125000
        self.assertGreater(card["balance_minor"], 0)

        bank = by_id[self.a1000]
        self.assertEqual(bank["normal_side"], "debit")
        self.assertEqual(bank["balance_minor"], 1237550)

    # -- archived accounts must still be reported (review 2026-11-09 §1) ----

    def test_trial_balance_foots_with_archived_accounts(self):
        """Archiving an account with postings must not erase its money:
        the trial balance still foots and the vehicle's row survives."""
        self.a1300 = self._id("1300")  # Vehicle, non-liquid
        create(self.conn, "opening", "2026-10-01", "Opening vehicle", 8000000,
               to_account_id=self.a1300)
        create(self.conn, "opening", "2026-10-01", "Opening bank top-up",
               1000000, to_account_id=self.a1000)
        self._archive_direct("1300")  # Vehicle — carries postings
        self._archive_direct("1200")  # Property — carries none

        rows = trial_balance(self.conn, "2026-10-31")
        by_code = {r["code"]: r for r in rows}
        total_dr = sum(r["dr_minor"] for r in rows)
        total_cr = sum(r["cr_minor"] for r in rows)
        self.assertGreater(total_dr, 0)
        self.assertEqual(total_dr, total_cr)  # still foots
        self.assertIn("1300", by_code,
                      "archived vehicle vanished from the trial balance")
        vehicle = by_code["1300"]
        self.assertEqual(vehicle["dr_minor"], 8000000)
        self.assertEqual(vehicle["balance_minor"], 8000000)
        # An archived account with no postings contributes nothing.
        self.assertNotIn("1200", by_code)

    def test_net_worth_ignores_archived_flag(self):
        """Same setup; flipping the archived flag must not move net worth."""
        self.a1300 = self._id("1300")
        create(self.conn, "opening", "2026-10-01", "Opening vehicle", 8000000,
               to_account_id=self.a1300)
        create(self.conn, "opening", "2026-10-01", "Opening bank top-up",
               1000000, to_account_id=self.a1000)

        before = net_worth(self.conn, "2026-10-31")
        self._archive_direct("1300")
        after = net_worth(self.conn, "2026-10-31")

        self.assertEqual(before, after)
        # And the figure is the right one: the shared fixture's 1,287,550 /
        # 1,162,550 plus the vehicle 80,000.00 and the extra bank 10,000.00.
        self.assertEqual(after["assets_minor"], 1287550 + 8000000 + 1000000)
        self.assertEqual(after["net_minor"], 1162550 + 8000000 + 1000000)

    def test_spending_by_category_includes_archived_category(self):
        """A category you stop using is still a category you spent in."""
        create(self.conn, "expense", "2026-10-20", "Market week", 20000,
               from_account_id=self.a1000, category_account_id=self.a5100)
        self._archive_direct("5100")

        rows = spending_by_category(self.conn, "2026-10-01", "2026-10-31")
        by_code = {r["code"]: r for r in rows}
        self.assertIn("5100", by_code)
        # The fixture's 124.50 plus the 200.00 posted here, both in October.
        self.assertEqual(by_code["5100"]["spent_minor"], 12450 + 20000)
        self.assertEqual(sum(r["share_bp"] for r in rows), 10000)


if __name__ == "__main__":
    unittest.main()
