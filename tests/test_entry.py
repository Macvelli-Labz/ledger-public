"""The terminal entry path — tools/entry.py.

Every test drives ``entry.main(argv)`` exactly as the shell would, with PF_DB
pointing at a temp database. The point is that the CLI obeys the same module
rules as the API: no direct journal writes, integer sen, no traceback for an
expected error.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sqlite3
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from core.db import connect, q1
from core.ledger import natural_balance
from modules import transactions
from tools import entry


class EntryCase(unittest.TestCase):
    @staticmethod
    def one(conn, sql: str) -> sqlite3.Row:
        """A row that must exist — a None here is a broken fixture, not a pass."""
        row = q1(conn, sql)
        if row is None:
            raise AssertionError("expected a row from: %s" % sql)
        return row

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self._tmpdir, "t.db")
        os.environ["PF_DB"] = self.db_path
        self.app = create_app()
        self.client: TestClient = TestClient(self.app)
        self.client.__enter__()  # migrates and seeds the chart of accounts

    def tearDown(self):
        self.client.__exit__(None, None, None)
        os.environ.pop("PF_DB", None)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    # -- harness ---------------------------------------------------------

    def run_cli(self, *argv: str):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = entry.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def conn(self):
        return connect(self.db_path)

    def acct(self, code: str) -> int:
        c = self.conn()
        try:
            row = self.one(c, "SELECT id FROM account WHERE code = '%s'" % code)
            return int(row["id"])
        finally:
            c.close()

    def entry_count(self) -> int:
        c = self.conn()
        try:
            return int(self.one(c, "SELECT COUNT(*) AS n FROM journal_entry")["n"])
        finally:
            c.close()

    def expense(self, *extra: str):
        return self.run_cli(
            "expense", "45.00", "--from", "1000", "--cat", "5100",
            "-d", "Groceries", "--date", "2026-11-03", *extra,
        )


class TestEntryCommands(EntryCase):
    def test_cli_expense_posts(self):
        code, out, err = self.expense()
        self.assertEqual(0, code, err)
        self.assertEqual(1, self.entry_count())

        c = self.conn()
        try:
            payload = transactions.get_entry(c, 1)
            lines = payload["lines"]
            self.assertEqual(2, len(lines))
            debits = [(l["account_id"], l["debit_minor"]) for l in lines
                      if l["debit_minor"]]
            credits = [(l["account_id"], l["credit_minor"]) for l in lines
                       if l["credit_minor"]]
            self.assertEqual([(self.acct("5100"), 4500)], debits)
            self.assertEqual([(self.acct("1000"), 4500)], credits)
        finally:
            c.close()

    def test_cli_amount_is_decimal_string(self):
        code, _out, err = self.expense()
        self.assertEqual(0, code, err)
        c = self.conn()
        try:
            total = self.one(c, "SELECT SUM(debit_minor) AS dr FROM journal_line")["dr"]
            self.assertEqual(4500, int(total))  # 45.00 -> 4500 sen, not 45
        finally:
            c.close()

    def test_cli_rejects_bad_amount(self):
        code, _out, err = self.run_cli(
            "expense", "forty-five", "--from", "1000", "--cat", "5100")
        self.assertEqual(1, code)
        self.assertIn("bad_amount", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(0, self.entry_count())

    def test_cli_resolves_account_by_code(self):
        code, out, err = self.expense()
        self.assertEqual(0, code, err)
        # Printed with names resolved from the codes it was given.
        self.assertIn("Groceries", out)
        self.assertIn("Bank — Primary Current", out)

    def test_cli_resolves_by_resolve_key(self):
        c = self.conn()
        try:
            by_code = entry.resolve_account(c, "3010")
            by_key = entry.resolve_account(c, "unreconciled")
            self.assertEqual(by_code, by_key)
        finally:
            c.close()

    def test_cli_unknown_account_exits_1(self):
        code, _out, err = self.run_cli(
            "expense", "45.00", "--from", "9999", "--cat", "5100")
        self.assertEqual(1, code)
        self.assertIn("error:", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(0, self.entry_count())

    def test_cli_ref_is_idempotent(self):
        code, out, err = self.expense("--ref", "groceries-1")
        self.assertEqual(0, code, err)
        self.assertIn("posted", out)

        code, out, err = self.expense("--ref", "groceries-1")
        self.assertEqual(0, code, err)
        self.assertIn("already_posted", out)
        self.assertEqual(1, self.entry_count(), "a retry must not double-post")

        # A different ref is a different entry.
        self.expense("--ref", "groceries-2")
        self.assertEqual(2, self.entry_count())

    def test_cli_balance_records_difference(self):
        code, out, err = self.run_cli(
            "balance", "1000", "12480.00", "--asof", "2026-11-03")
        self.assertEqual(0, code, err)
        self.assertIn("difference", out)

        c = self.conn()
        try:
            row = self.one(c, "SELECT * FROM balance_snapshot")
            self.assertEqual(1248000, int(row["actual_balance_minor"]))
            # Facts only: the ledger figure and the difference are printed
            # from the record() result, but never stored (migration 0002).
            self.assertNotIn("ledger_balance_minor", row.keys())
            self.assertNotIn("difference_minor", row.keys())
        finally:
            c.close()

    def test_cli_balance_adjust_changes_ledger(self):
        bank = self.acct("1000")
        code, _out, err = self.run_cli(
            "balance", "1000", "12480.00", "--asof", "2026-11-03", "--adjust")
        self.assertEqual(0, code, err)

        c = self.conn()
        try:
            # The adjustment booked the gap, so the ledger now agrees.
            self.assertEqual(1248000, natural_balance(c, bank, "2026-11-03"))
            snapshot = self.one(c, "SELECT adjustment_entry_id FROM balance_snapshot")
            self.assertIsNotNone(snapshot["adjustment_entry_id"])
            self.assertEqual(1, self.entry_count())
        finally:
            c.close()

    def test_cli_today_prints_figures(self):
        self.expense()
        code, out, err = self.run_cli("today")
        self.assertEqual(0, code, err)
        for expected in ("Balances", "Safe to spend", "Plan", "Bank — Primary Current"):
            self.assertIn(expected, out)
        self.assertNotIn("Traceback", err)

    def test_cli_validation_error_has_no_traceback(self):
        # Paying an expense out of an expense account is a typed app error.
        code, _out, err = self.run_cli(
            "expense", "45.00", "--from", "5100", "--cat", "5110")
        self.assertEqual(1, code)
        self.assertNotIn("Traceback", err)
        self.assertIn("wrong_account_type", err)

    def test_cli_prints_posted_lines(self):
        code, out, err = self.expense()
        self.assertEqual(0, code, err)
        self.assertIn("Dr Groceries RM 45.00", out)
        self.assertIn("Cr Bank — Primary Current RM 45.00", out)


class TestEntryOtherCommands(EntryCase):
    def test_cli_income_and_transfer_and_loan(self):
        self.assertEqual(0, self.run_cli(
            "income", "8000.00", "--to", "1000", "--cat", "4000",
            "-d", "Salary Nov", "--date", "2026-11-03")[0])
        self.assertEqual(0, self.run_cli(
            "transfer", "500.00", "--from", "1000", "--to", "1010",
            "-d", "Sweep", "--date", "2026-11-03")[0])
        code, out, err = self.run_cli(
            "loan", "1850.00", "--interest", "420.00", "--from", "1000",
            "--loan", "2110", "--cat", "5700", "-d", "Car", "--date", "2026-11-03")
        self.assertEqual(0, code, err)
        # Principal + interest: three lines on the loan payment.
        self.assertIn("Dr", out)
        self.assertEqual(3, self.entry_count())

    def test_cli_list_show_reverse(self):
        self.expense()
        code, out, err = self.run_cli("list")
        self.assertEqual(0, code, err)
        self.assertIn("Groceries", out)

        code, out, err = self.run_cli("show", "1")
        self.assertEqual(0, code, err)
        self.assertIn("Dr Groceries", out)

        code, out, err = self.run_cli("reverse", "1", "-r", "duplicate")
        self.assertEqual(0, code, err)
        self.assertEqual(2, self.entry_count())
        self.assertIn("reversed 1", out)


if __name__ == "__main__":
    unittest.main()
