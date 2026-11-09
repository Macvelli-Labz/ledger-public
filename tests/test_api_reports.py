"""Tests for api/routes_reports — 3 tests."""
from __future__ import annotations

import shutil
import tempfile
import os
import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestApiReports(unittest.TestCase):
    """Base class: temp DB, create_app, TestClient with lifespan."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        os.environ["PF_DB"] = os.path.join(self._tmpdir, "t.db")
        self.app = create_app()
        self.client: TestClient = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        os.environ.pop("PF_DB", None)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _seed_accounts(self):
        """Create a bank (asset liquid), a card (liability), and an expense."""
        r1 = self.client.post("/api/accounts", json={
            "code": "9901", "name": "Test Bank",
            "type": "asset", "subtype": "bank",
        })
        bank_id = r1.json()["id"]

        r2 = self.client.post("/api/accounts", json={
            "code": "9902", "name": "Test Card",
            "type": "liability", "subtype": "card",
        })
        card_id = r2.json()["id"]

        r3 = self.client.post("/api/accounts", json={
            "code": "9903", "name": "Test Groceries",
            "type": "expense", "subtype": "general",
        })
        grocery_id = r3.json()["id"]

        return bank_id, card_id, grocery_id

    # ------------------------------------------------------------------
    def test_net_worth_route(self):
        """GET /api/reports/net-worth?as_of=2026-10-31 → 200, has
        assets_minor, liabilities_minor, net_minor, by_type; all ints."""
        bank_id, card_id, _ = self._seed_accounts()

        # Seed: opening 50000 in bank, 3200 owed on card
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-10-01",
            "description": "Opening",
            "amount_minor": 50000,
            "to_account_id": bank_id,
        })
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-10-01",
            "description": "Card debt",
            "amount_minor": 3200,
            "to_account_id": card_id,
        })

        resp = self.client.get("/api/reports/net-worth", params={
            "as_of": "2026-10-31",
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("assets_minor", body)
        self.assertIn("liabilities_minor", body)
        self.assertIn("net_minor", body)
        self.assertIn("by_type", body)
        self.assertIsInstance(body["assets_minor"], int)
        self.assertIsInstance(body["liabilities_minor"], int)
        self.assertIsInstance(body["net_minor"], int)
        self.assertIsInstance(body["by_type"], dict)
        # Verify net = assets - liabilities
        self.assertEqual(body["net_minor"], body["assets_minor"] - body["liabilities_minor"])

    # ------------------------------------------------------------------
    def test_spending_route_range(self):
        """Seed two expenses in different months;
        GET /api/reports/spending?from=2026-10-01&to=2026-10-31 returns only
        October spend; a transfer appears in no row."""
        bank_id, _, grocery_id = self._seed_accounts()

        # Expense in October
        self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-10-05",
            "description": "Oct grocery",
            "amount_minor": 10000,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })

        # Expense in November (should not appear)
        self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-11-05",
            "description": "Nov grocery",
            "amount_minor": 20000,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })

        # A transfer (should not appear in spending)
        savings_id_resp = self.client.post("/api/accounts", json={
            "code": "9904", "name": "Test Savings",
            "type": "asset", "subtype": "bank",
        })
        savings_id = savings_id_resp.json()["id"]
        self.client.post("/api/transactions", json={
            "kind": "transfer",
            "entry_date": "2026-10-10",
            "description": "Savings transfer",
            "amount_minor": 5000,
            "from_account_id": bank_id,
            "to_account_id": savings_id,
        })

        resp = self.client.get("/api/reports/spending", params={
            "from": "2026-10-01",
            "to": "2026-10-31",
        })
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        # Only one row — the grocery expense for October
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["spent_minor"], 10000)

    # ------------------------------------------------------------------
    def test_cashflow_route(self):
        """GET /api/reports/cashflow?from=2026-10-01&to=2026-10-31 → list,
        and every row satisfies closing_minor == opening_minor + net_minor."""
        bank_id, card_id, _ = self._seed_accounts()

        # Opening balance for bank
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-10-01",
            "description": "Opening",
            "amount_minor": 100000,
            "to_account_id": bank_id,
        })

        # A payment on the card
        self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-10-05",
            "description": "Card purchase",
            "amount_minor": 5000,
            "from_account_id": card_id,
            "category_account_id": 5100,  # seed grocery expense
        })

        resp = self.client.get("/api/reports/cashflow", params={
            "from": "2026-10-01",
            "to": "2026-10-31",
        })
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        self.assertIsInstance(rows, list)
        for row in rows:
            self.assertIn("account_id", row)
            self.assertIn("opening_minor", row)
            self.assertIn("net_minor", row)
            self.assertIn("closing_minor", row)
            self.assertEqual(
                row["closing_minor"],
                row["opening_minor"] + row["net_minor"],
            )

    # ------------------------------------------------------------------
    def test_income_vs_expense_route(self):
        """POST one income of 800000 and one expense of 300000 in the window
        → 200, income_minor == 800000, expense_minor == 300000, net_minor == 500000."""
        bank_id, card_id, grocery_id = self._seed_accounts()

        # Create an income account
        r4 = self.client.post("/api/accounts", json={
            "code": "9905", "name": "Test Income",
            "type": "income", "subtype": "general",
        })
        income_id = r4.json()["id"]

        # Post income: money comes in to bank (to=bank), category=income
        self.client.post("/api/transactions", json={
            "kind": "income",
            "entry_date": "2026-10-01",
            "description": "Salary",
            "amount_minor": 800000,
            "to_account_id": bank_id,
            "category_account_id": income_id,
        })

        # Post expense: from bank, category=groceries
        self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-10-05",
            "description": "Grocery",
            "amount_minor": 300000,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })

        resp = self.client.get("/api/reports/income-vs-expense", params={
            "from": "2026-10-01",
            "to": "2026-10-31",
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["income_minor"], 800000)
        self.assertEqual(body["expense_minor"], 300000)
        self.assertEqual(body["net_minor"], 500000)
