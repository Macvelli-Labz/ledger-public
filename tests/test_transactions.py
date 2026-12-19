"""Tests for modules/transactions.py — 20 tests.

The seeded chart of accounts is enough for every fixture.  Account codes are
fine to use inside ``tests/`` (they must never appear in ``modules/``).
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from core.db import connect, q, q1, tx
from core.errors import ConflictError, NotFoundError, ValidationError
from core.ledger import natural_balance, reverse
from modules.accounts import resolve
from modules.transactions import (
    build_lines,
    create,
    get_entry,
    list_entries,
    replace,
)
from tools.migrate import migrate, seed_if_empty


class TestTransactions(unittest.TestCase):
    """Tests for modules/transactions.py."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)
        migrate(self.conn)
        seed_if_empty(self.conn)

        # Seed account ids (codes are fine in tests/)
        self.maybank_id = self._id_by_code("1000")      # asset, bank
        self.savings_id = self._id_by_code("1010")      # asset, bank
        self.card_id = self._id_by_code("2000")         # liability, card
        self.car_loan_id = self._id_by_code("2110")     # liability, loan
        self.salary_id = self._id_by_code("4000")       # income
        self.groceries_id = self._id_by_code("5100")    # expense
        self.loan_interest_id = self._id_by_code("5700")  # expense
        self.opening_id = resolve(self.conn, "opening")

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

    # ------------------------------------------------------------------
    # build_lines — the acceptance fixtures
    # ------------------------------------------------------------------

    def test_build_lines_expense(self):
        """expense 124.50, from Maybank, category Groceries
        → exactly 2 lines: Dr Groceries 12450, Cr Maybank 12450."""
        lines = build_lines(
            self.conn,
            "expense",
            12450,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        self.assertEqual(len(lines), 2)
        # Debit line first
        self.assertEqual(lines[0].account_id, self.groceries_id)
        self.assertEqual(lines[0].debit_minor, 12450)
        self.assertEqual(lines[0].credit_minor, 0)
        # Credit line second
        self.assertEqual(lines[1].account_id, self.maybank_id)
        self.assertEqual(lines[1].credit_minor, 12450)
        self.assertEqual(lines[1].debit_minor, 0)

    def test_build_lines_income(self):
        """income 8000.00, to Maybank, category Salary
        → Dr Maybank 800000, Cr Salary 800000."""
        lines = build_lines(
            self.conn,
            "income",
            800000,
            to_account_id=self.maybank_id,
            category_account_id=self.salary_id,
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].account_id, self.maybank_id)
        self.assertEqual(lines[0].debit_minor, 800000)
        self.assertEqual(lines[0].credit_minor, 0)
        self.assertEqual(lines[1].account_id, self.salary_id)
        self.assertEqual(lines[1].credit_minor, 800000)
        self.assertEqual(lines[1].debit_minor, 0)

    def test_build_lines_transfer(self):
        """transfer 500.00, Maybank → Savings
        → Dr Savings 50000, Cr Maybank 50000, 2 lines, no category needed."""
        lines = build_lines(
            self.conn,
            "transfer",
            50000,
            from_account_id=self.maybank_id,
            to_account_id=self.savings_id,
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].account_id, self.savings_id)
        self.assertEqual(lines[0].debit_minor, 50000)
        self.assertEqual(lines[0].credit_minor, 0)
        self.assertEqual(lines[1].account_id, self.maybank_id)
        self.assertEqual(lines[1].credit_minor, 50000)
        self.assertEqual(lines[1].debit_minor, 0)

    def test_build_lines_loan_payment_split(self):
        """loan_payment 1850.00, interest 420.00, from Maybank, to Car Loan,
        category Loan Interest
        → 3 lines: Dr Car Loan 143000, Dr Loan Interest 42000, Cr Maybank 185000;
        sum(debit) == sum(credit) == 185000."""
        lines = build_lines(
            self.conn,
            "loan_payment",
            185000,
            from_account_id=self.maybank_id,
            to_account_id=self.car_loan_id,
            category_account_id=self.loan_interest_id,
            interest_minor=42000,
        )
        self.assertEqual(len(lines), 3)
        # Liability (principal) debit first
        self.assertEqual(lines[0].account_id, self.car_loan_id)
        self.assertEqual(lines[0].debit_minor, 143000)
        self.assertEqual(lines[0].credit_minor, 0)
        # Interest expense debit second
        self.assertEqual(lines[1].account_id, self.loan_interest_id)
        self.assertEqual(lines[1].debit_minor, 42000)
        self.assertEqual(lines[1].credit_minor, 0)
        # Credit third
        self.assertEqual(lines[2].account_id, self.maybank_id)
        self.assertEqual(lines[2].credit_minor, 185000)
        self.assertEqual(lines[2].debit_minor, 0)
        # It must balance
        self.assertEqual(sum(l.debit_minor for l in lines), 185000)
        self.assertEqual(sum(l.credit_minor for l in lines), 185000)

    def test_build_lines_loan_payment_zero_interest(self):
        """loan_payment 1850.00 with interest 0 → 2 lines, no zero line:
        Dr Car Loan 185000, Cr Maybank 185000. It must post — a zero line is
        rejected by the ledger as 'bad_line'."""
        lines = build_lines(
            self.conn,
            "loan_payment",
            185000,
            from_account_id=self.maybank_id,
            to_account_id=self.car_loan_id,
            category_account_id=self.loan_interest_id,
            interest_minor=0,
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].account_id, self.car_loan_id)
        self.assertEqual(lines[0].debit_minor, 185000)
        self.assertEqual(lines[0].credit_minor, 0)
        self.assertEqual(lines[1].account_id, self.maybank_id)
        self.assertEqual(lines[1].credit_minor, 185000)
        self.assertEqual(lines[1].debit_minor, 0)

        # And it posts (this is where the old zero line died as 'bad_line').
        entry_id = create(
            self.conn,
            "loan_payment",
            "2026-11-02",
            "Card payment, no interest",
            50000,
            from_account_id=self.maybank_id,
            to_account_id=self.card_id,
            interest_minor=0,
        )
        detail = get_entry(self.conn, entry_id)
        self.assertEqual(len(detail["lines"]), 2)

    def test_build_lines_loan_payment_zero_interest_no_category(self):
        """interest 0 needs no category (nothing to charge it to); interest > 0
        with no category → 'missing_account'."""
        lines = build_lines(
            self.conn,
            "loan_payment",
            185000,
            from_account_id=self.maybank_id,
            to_account_id=self.car_loan_id,
            category_account_id=None,
            interest_minor=0,
        )
        self.assertEqual(len(lines), 2)

        with self.assertRaises(ValidationError) as ctx:
            build_lines(
                self.conn,
                "loan_payment",
                185000,
                from_account_id=self.maybank_id,
                to_account_id=self.car_loan_id,
                category_account_id=None,
                interest_minor=1000,
            )
        self.assertEqual(ctx.exception.code, "missing_account")

    def test_build_lines_opening_asset(self):
        """opening 12480.00, to Maybank (asset)
        → Dr Maybank 1248000, Cr accounts.resolve(conn, 'opening') 1248000."""
        lines = build_lines(
            self.conn, "opening", 1248000, to_account_id=self.maybank_id
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].account_id, self.maybank_id)
        self.assertEqual(lines[0].debit_minor, 1248000)
        self.assertEqual(lines[0].credit_minor, 0)
        self.assertEqual(lines[1].account_id, self.opening_id)
        self.assertEqual(lines[1].credit_minor, 1248000)
        self.assertEqual(lines[1].debit_minor, 0)

    def test_build_lines_opening_liability(self):
        """opening 3200.00 owed, to Credit Card (liability)
        → Dr opening 320000, Cr card 320000."""
        lines = build_lines(self.conn, "opening", 320000, to_account_id=self.card_id)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].account_id, self.opening_id)
        self.assertEqual(lines[0].debit_minor, 320000)
        self.assertEqual(lines[0].credit_minor, 0)
        self.assertEqual(lines[1].account_id, self.card_id)
        self.assertEqual(lines[1].credit_minor, 320000)
        self.assertEqual(lines[1].debit_minor, 0)

    # ------------------------------------------------------------------
    # build_lines — rejection cases
    # ------------------------------------------------------------------

    def test_build_lines_rejects_same_account(self):
        """transfer to the same account → ValidationError 'same_account'."""
        with self.assertRaises(ValidationError) as ctx:
            build_lines(
                self.conn,
                "transfer",
                50000,
                from_account_id=self.maybank_id,
                to_account_id=self.maybank_id,
            )
        self.assertEqual(ctx.exception.code, "same_account")

    def test_build_lines_rejects_wrong_type(self):
        """expense whose `from` is an expense account → 'wrong_account_type';
        transfer with a `category_account_id` → 'wrong_account_type'."""
        # expense whose `from` is an expense account (not asset/liability)
        with self.assertRaises(ValidationError) as ctx1:
            build_lines(
                self.conn,
                "expense",
                12450,
                from_account_id=self.groceries_id,  # expense, not asset/liability
                category_account_id=self.groceries_id,
            )
        self.assertEqual(ctx1.exception.code, "wrong_account_type")

        # transfer with a category_account_id (must be None)
        with self.assertRaises(ValidationError) as ctx2:
            build_lines(
                self.conn,
                "transfer",
                50000,
                from_account_id=self.maybank_id,
                to_account_id=self.savings_id,
                category_account_id=self.groceries_id,
            )
        self.assertEqual(ctx2.exception.code, "wrong_account_type")

    def test_build_lines_rejects_bad_interest(self):
        """interest_minor=-1 → 'bad_interest'; interest_minor == amount_minor →
        'bad_interest'."""
        # negative interest
        with self.assertRaises(ValidationError) as ctx1:
            build_lines(
                self.conn,
                "loan_payment",
                185000,
                from_account_id=self.maybank_id,
                to_account_id=self.car_loan_id,
                category_account_id=self.loan_interest_id,
                interest_minor=-1,
            )
        self.assertEqual(ctx1.exception.code, "bad_interest")

        # interest == amount
        with self.assertRaises(ValidationError) as ctx2:
            build_lines(
                self.conn,
                "loan_payment",
                185000,
                from_account_id=self.maybank_id,
                to_account_id=self.car_loan_id,
                category_account_id=self.loan_interest_id,
                interest_minor=185000,
            )
        self.assertEqual(ctx2.exception.code, "bad_interest")

    def test_build_lines_rejects_missing_account(self):
        """expense with from_account_id=None → ValidationError 'missing_account'."""
        with self.assertRaises(ValidationError) as ctx:
            build_lines(
                self.conn,
                "expense",
                12450,
                from_account_id=None,
                category_account_id=self.groceries_id,
            )
        self.assertEqual(ctx.exception.code, "missing_account")

    # ------------------------------------------------------------------
    # create / replace / list_entries
    # ------------------------------------------------------------------

    def test_create_posts_entry(self):
        """create returns an id; the entry exists with a source_key starting
        'manual_'; it has 2 lines; the account balance moved by the right amount."""
        entry_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries — Village Grocer",
            12450,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        self.assertIsInstance(entry_id, int)
        self.assertGreater(entry_id, 0)

        # 2 lines, and source_key starts with 'manual_'
        detail = get_entry(self.conn, entry_id)
        self.assertEqual(len(detail["lines"]), 2)
        row = q1(
            self.conn,
            "SELECT source_key FROM journal_entry WHERE id = :eid",
            eid=entry_id,
        )
        self.assertTrue(row["source_key"].startswith("manual_"))

        # Maybank (asset) dropped by 12450; Groceries (expense) rose by 12450
        self.assertEqual(natural_balance(self.conn, self.maybank_id), -12450)
        self.assertEqual(natural_balance(self.conn, self.groceries_id), 12450)

    def test_create_expense_on_credit_card(self):
        """an expense whose `from` is a seed liability card posts Dr category /
        Cr card, and the card's natural_balance rises."""
        before = natural_balance(self.conn, self.card_id)
        create(
            self.conn,
            "expense",
            "2026-11-02",
            "Card purchase",
            99900,
            from_account_id=self.card_id,
            category_account_id=self.groceries_id,
        )
        after = natural_balance(self.conn, self.card_id)
        self.assertEqual(after - before, 99900)

    def test_replace_reverses_and_reposts(self):
        """create an expense 10000, then replace(id, ...) with 12000:
        3 entries exist, the original is reversed, the new entry's source_key ==
        f'replace_{old_id}', and the category's net natural_balance is 12000."""
        old_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries A",
            10000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        new_id = replace(
            self.conn,
            old_id,
            "expense",
            "2026-11-02",
            "Groceries B",
            12000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        self.assertNotEqual(new_id, old_id)

        # 3 entries exist (original + reversal + replacement)
        cnt = q1(self.conn, "SELECT COUNT(*) AS n FROM journal_entry")["n"]
        self.assertEqual(int(cnt), 3)

        # The original was reversed
        rev = q1(
            self.conn,
            "SELECT id FROM journal_entry WHERE reverses_entry_id = :eid",
            eid=old_id,
        )
        self.assertIsNotNone(rev)

        # The new entry's source_key is 'replace_{old_id}'
        row = q1(
            self.conn,
            "SELECT source_key FROM journal_entry WHERE id = :eid",
            eid=new_id,
        )
        self.assertEqual(row["source_key"], f"replace_{old_id}")

        # Category net natural_balance is 12000
        self.assertEqual(natural_balance(self.conn, self.groceries_id), 12000)

    def test_replace_twice_is_idempotent(self):
        """replace() twice with the same arguments: the second call returns
        the first replacement's id; the journal still holds exactly 3 entries
        (original + one reversal + one replacement) and the original has
        exactly one reversal."""
        old_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries A",
            10000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        first_id = replace(
            self.conn,
            old_id,
            "expense",
            "2026-11-02",
            "Groceries B",
            12000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        # A retry (double-click, timeout, resubmit) is a no-op, not a 409
        second_id = replace(
            self.conn,
            old_id,
            "expense",
            "2026-11-02",
            "Groceries B",
            12000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        self.assertEqual(second_id, first_id)

        # Exactly 3 entries: original + reversal + replacement.  No second
        # reversal, no second repost.
        cnt = q1(self.conn, "SELECT COUNT(*) AS n FROM journal_entry")["n"]
        self.assertEqual(int(cnt), 3)

        # The original has exactly one reversal ...
        revs = q(
            self.conn,
            "SELECT id FROM journal_entry WHERE reverses_entry_id = :eid",
            eid=old_id,
        )
        self.assertEqual(len(revs), 1)

        # ... and exactly one entry carries the replacement key, which is
        # the reposted amount.
        reps = q(
            self.conn,
            "SELECT id FROM journal_entry WHERE source_key = :k",
            k=f"replace_{old_id}",
        )
        self.assertEqual(len(reps), 1)
        self.assertEqual(int(reps[0]["id"]), first_id)
        detail = get_entry(self.conn, first_id)
        self.assertEqual(detail["entry"]["amount_minor"], 12000)

    def test_replace_records_reason(self):
        """replace(..., reason='typo in amount') records the reason on the
        reversal: reverse() stores it in each reversal line's memo, and the
        new entry is the replacement."""
        old_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries A",
            10000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        new_id = replace(
            self.conn,
            old_id,
            "expense",
            "2026-11-02",
            "Groceries B",
            12000,
            reason="typo in amount",
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )

        # The reversal entry exists and every one of its lines carries the
        # reason as memo.
        rev = q1(
            self.conn,
            "SELECT id FROM journal_entry WHERE reverses_entry_id = :eid",
            eid=old_id,
        )
        self.assertIsNotNone(rev)
        rev_lines = q(
            self.conn,
            "SELECT memo FROM journal_line WHERE entry_id = :eid",
            eid=int(rev["id"]),
        )
        self.assertGreater(len(rev_lines), 0)
        for line in rev_lines:
            self.assertEqual(line["memo"], "typo in amount")

        # The new entry is the replacement.
        row = q1(
            self.conn,
            "SELECT source_key, description FROM journal_entry"
            " WHERE id = :eid",
            eid=new_id,
        )
        self.assertEqual(row["source_key"], f"replace_{old_id}")
        self.assertEqual(row["description"], "Groceries B")

    def test_replace_after_manual_reverse_still_conflicts(self):
        """reverse the entry directly, then replace() →
        ConflictError('already_reversed').  The idempotency shortcut matches
        only 'replace_{id}', so it must not mask a real double-operation."""
        old_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries A",
            10000,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        with tx(self.conn):
            reverse(self.conn, old_id, "manual reversal")

        with self.assertRaises(ConflictError) as ctx:
            replace(
                self.conn,
                old_id,
                "expense",
                "2026-11-02",
                "Groceries B",
                12000,
                from_account_id=self.maybank_id,
                category_account_id=self.groceries_id,
            )
        self.assertEqual(ctx.exception.code, "already_reversed")

        # Nothing new was written: still original + reversal only.
        cnt = q1(self.conn, "SELECT COUNT(*) AS n FROM journal_entry")["n"]
        self.assertEqual(int(cnt), 2)

    def test_list_entries_filters_by_account(self):
        """two entries on different accounts; list_entries(account_id=X) returns
        only the matching one; a date_from/date_to window that excludes an entry
        returns fewer rows."""
        # Entry on Maybank (2026-11-01)
        e1 = create(
            self.conn,
            "expense",
            "2026-11-01",
            "E1 Maybank",
            11100,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        # Entry on Savings (2026-11-05)
        e2 = create(
            self.conn,
            "expense",
            "2026-11-05",
            "E2 Savings",
            22200,
            from_account_id=self.savings_id,
            category_account_id=self.groceries_id,
        )

        # Filter by account: only the Maybank entry
        rows = list_entries(self.conn, account_id=self.maybank_id)
        ids = {r["id"] for r in rows}
        self.assertIn(e1, ids)
        self.assertNotIn(e2, ids)

        # Date window [2026-11-01, 2026-11-02] includes e1, excludes e2
        rows_window = list_entries(
            self.conn, date_from="2026-11-01", date_to="2026-11-02"
        )
        ids_window = {r["id"] for r in rows_window}
        self.assertIn(e1, ids_window)
        self.assertNotIn(e2, ids_window)
        self.assertLess(len(rows_window), 2)

    def test_get_entry_returns_names_and_memo(self):
        """get_entry returns {'entry': ..., 'lines': [...]} with joined names."""
        entry_id = create(
            self.conn,
            "expense",
            "2026-11-02",
            "Groceries run",
            12450,
            from_account_id=self.maybank_id,
            category_account_id=self.groceries_id,
        )
        detail = get_entry(self.conn, entry_id)
        self.assertIn("entry", detail)
        self.assertIn("lines", detail)
        self.assertEqual(detail["entry"]["id"], entry_id)
        self.assertEqual(detail["entry"]["amount_minor"], 12450)
        self.assertEqual(len(detail["lines"]), 2)

        names = {line["name"] for line in detail["lines"]}
        self.assertIn("Groceries", names)
        self.assertIn("Bank — Primary Current", names)
        self.assertIn("memo", detail["lines"][0])
        self.assertIn("debit_minor", detail["lines"][0])
        self.assertIn("credit_minor", detail["lines"][0])

        with self.assertRaises(NotFoundError) as ctx:
            get_entry(self.conn, 999999)
        self.assertEqual(ctx.exception.code, "entry_not_found")


if __name__ == "__main__":
    unittest.main()
