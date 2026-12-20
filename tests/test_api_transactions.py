"""Tests for api/routes_transactions — 8 tests."""
from __future__ import annotations

import shutil
import tempfile
import os
import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestApiTransactions(unittest.TestCase):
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
        """Create accounts we need and return their IDs via the API."""
        # Bank (asset, liquid) — for "from" in expense
        r1 = self.client.post("/api/accounts", json={
            "code": "9901", "name": "Test Bank",
            "type": "asset", "subtype": "bank",
        })
        bank_id = r1.json()["id"]

        # Groceries (expense) — for category in expense
        r2 = self.client.post("/api/accounts", json={
            "code": "9902", "name": "Test Groceries",
            "type": "expense", "subtype": "general",
        })
        grocery_id = r2.json()["id"]

        # Savings (asset, liquid) — for transfer "to"
        r3 = self.client.post("/api/accounts", json={
            "code": "9903", "name": "Test Savings",
            "type": "asset", "subtype": "bank",
        })
        savings_id = r3.json()["id"]

        return bank_id, grocery_id, savings_id

    # ------------------------------------------------------------------
    def test_post_transaction_returns_entry_id(self):
        """POST /api/transactions with a valid expense → 201 and an int id;
        a follow-up GET /api/transactions/{id} returns the entry with 2 lines."""
        bank_id, grocery_id, _ = self._seed_accounts()

        resp = self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-11-03",
            "description": "Groceries",
            "amount_minor": 12450,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn("id", body)
        self.assertIsInstance(body["id"], int)
        entry_id = body["id"]

        resp2 = self.client.get(f"/api/transactions/{entry_id}")
        self.assertEqual(resp2.status_code, 200)
        data = resp2.json()
        self.assertIn("entry", data)
        self.assertIn("lines", data)
        self.assertEqual(len(data["lines"]), 2)

    # ------------------------------------------------------------------
    def test_post_transaction_422_on_bad_kind(self):
        """kind='nonsense' → 422 and body['error']['code'] present."""
        resp = self.client.post("/api/transactions", json={
            "kind": "nonsense",
            "entry_date": "2026-11-03",
            "description": "Bad",
            "amount_minor": 100,
            "from_account_id": 1,
            "category_account_id": 1,
        })
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertIn("error", body)
        self.assertIn("code", body["error"])

    # ------------------------------------------------------------------
    def test_list_transactions_paginates(self):
        """Post 3 entries; GET /api/transactions?limit=2&offset=0 → total==3,
        len(items)==2, limit==2, offset==0; offset=2 returns 1."""
        bank_id, grocery_id, savings_id = self._seed_accounts()

        # Post 3 entries
        for i in range(3):
            self.client.post("/api/transactions", json={
                "kind": "expense",
                "entry_date": f"2026-11-0{i + 1}",
                "description": f"Expense {i}",
                "amount_minor": 1000 * (i + 1),
                "from_account_id": bank_id,
                "category_account_id": grocery_id,
            })

        resp = self.client.get("/api/transactions", params={
            "limit": 2, "offset": 0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["limit"], 2)
        self.assertEqual(data["offset"], 0)

        resp2 = self.client.get("/api/transactions", params={
            "limit": 2, "offset": 2,
        })
        self.assertEqual(len(resp2.json()["items"]), 1)

    def test_list_limit_is_bounded(self):
        """GET /api/transactions?limit=-1 → 422 (bounded Query, not SQLite
        LIMIT -1 = unlimited); limit=500 → 200; offset=-1 → 422."""
        self._seed_accounts()

        resp = self.client.get("/api/transactions", params={"limit": -1})
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"]["code"], "validation_error")

        resp2 = self.client.get("/api/transactions", params={"limit": 500})
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["limit"], 500)

        resp3 = self.client.get("/api/transactions", params={"offset": -1})
        self.assertEqual(resp3.status_code, 422)

    # ------------------------------------------------------------------
    def test_reverse_transaction(self):
        """Post then POST /{id}/reverse with no body → 200/201 with a new id;
        a second reverse → 409 with error.code == 'already_reversed'."""
        bank_id, grocery_id, _ = self._seed_accounts()

        resp = self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-11-03",
            "description": "Reverse me",
            "amount_minor": 5000,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })
        original_id = resp.json()["id"]

        # Reverse with no body
        resp2 = self.client.post(f"/api/transactions/{original_id}/reverse")
        self.assertIn(resp2.status_code, (200, 201))
        new_id = resp2.json()["id"]
        self.assertIsInstance(new_id, int)

        # Second reverse of the ORIGINAL entry is refused by source_key / ux_reversal
        resp3 = self.client.post(f"/api/transactions/{original_id}/reverse")
        self.assertEqual(resp3.status_code, 409)
        self.assertEqual(resp3.json()["error"]["code"], "already_reversed")

        # And a reversal itself can never be reversed
        resp4 = self.client.post(f"/api/transactions/{new_id}/reverse")
        self.assertEqual(resp4.status_code, 409)
        self.assertEqual(resp4.json()["error"]["code"], "cannot_reverse_reversal")

    # ------------------------------------------------------------------
    def test_replace_transaction_keeps_history(self):
        """Post 10000, replace with 12000 → journal_entry count is 3
        (original, reversal, replacement), and the old entry still exists."""
        bank_id, grocery_id, _ = self._seed_accounts()

        resp = self.client.post("/api/transactions", json={
            "kind": "expense",
            "entry_date": "2026-11-03",
            "description": "Replace me",
            "amount_minor": 10000,
            "from_account_id": bank_id,
            "category_account_id": grocery_id,
        })
        old_id = resp.json()["id"]

        resp2 = self.client.post(
            f"/api/transactions/{old_id}/replace",
            json={
                "kind": "expense",
                "entry_date": "2026-11-03",
                "description": "Replaced",
                "amount_minor": 12000,
                "from_account_id": bank_id,
                "category_account_id": grocery_id,
            },
        )
        new_id = resp2.json()["id"]
        self.assertIsInstance(new_id, int)

        # Count journal entries — should be 3
        entries_resp = self.client.get("/api/transactions")
        self.assertEqual(entries_resp.json()["total"], 3)

        # The old entry still exists
        old_resp = self.client.get(f"/api/transactions/{old_id}")
        self.assertEqual(old_resp.status_code, 200)

        # The new entry exists too
        new_resp = self.client.get(f"/api/transactions/{new_id}")
        self.assertEqual(new_resp.status_code, 200)
        self.assertEqual(new_resp.json()["entry"]["amount_minor"], 12000)

    # ------------------------------------------------------------------
    def test_preview_returns_balanced_lines(self):
        """POST /api/transactions/preview for a loan_payment (amount 185000, interest 42000)
        returns 200, 3 lines, sum(debit)==sum(credit)==185000, first line is liability debit;
        and journal_entry count is unchanged (a preview writes nothing)."""
        bank_id, grocery_id, _ = self._seed_accounts()

        # Create a liability account for the loan
        r4 = self.client.post("/api/accounts", json={
            "code": "9904", "name": "Test Loan",
            "type": "liability", "subtype": "loan",
        })
        loan_id = r4.json()["id"]

        # Create an interest expense account
        r5 = self.client.post("/api/accounts", json={
            "code": "9905", "name": "Test Interest Expense",
            "type": "expense", "subtype": "general",
        })
        interest_id = r5.json()["id"]

        # Check journal_entry count before preview
        before = self.client.get("/api/transactions").json()["total"]

        resp = self.client.post("/api/transactions/preview", json={
            "kind": "loan_payment",
            "entry_date": "2026-11-03",
            "description": "Loan payment",
            "amount_minor": 185000,
            "from_account_id": bank_id,
            "to_account_id": loan_id,
            "category_account_id": interest_id,
            "interest_minor": 42000,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("lines", data)
        lines = data["lines"]
        self.assertEqual(len(lines), 3)

        # First line is the liability debit (principal)
        first = lines[0]
        self.assertEqual(first["debit_minor"], 143000)  # 185000 - 42000
        self.assertEqual(first["credit_minor"], 0)

        # Sum of debits equals sum of credits equals 185000
        total_debit = sum(l["debit_minor"] for l in lines)
        total_credit = sum(l["credit_minor"] for l in lines)
        self.assertEqual(total_debit, 185000)
        self.assertEqual(total_credit, 185000)

        # Journal entry count unchanged
        after = self.client.get("/api/transactions").json()["total"]
        self.assertEqual(before, after)

    # ------------------------------------------------------------------
    def test_preview_rejects_bad_kind(self):
        """kind='nonsense' → 422, error.code == 'bad_kind'."""
        resp = self.client.post("/api/transactions/preview", json={
            "kind": "nonsense",
            "entry_date": "2026-11-03",
            "description": "Bad",
            "amount_minor": 100,
            "from_account_id": 1,
            "category_account_id": 1,
        })
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertIn("error", body)
        self.assertEqual(body["error"]["code"], "bad_kind")

    # ------------------------------------------------------------------
    def test_list_transactions_search_and_hide_reversals(self):
        """GET /api/transactions?q=... filters description case-insensitively;
        hide_reversals=true excludes reversal entries."""
        bank_id, grocery_id, _ = self._seed_accounts()
        r1 = self.client.post("/api/transactions", json={
            "kind": "expense", "entry_date": "2026-11-03",
            "description": "Office lunch", "amount_minor": 1500,
            "from_account_id": bank_id, "category_account_id": grocery_id,
        })
        eid = r1.json()["id"]
        self.client.post("/api/transactions", json={
            "kind": "expense", "entry_date": "2026-11-04",
            "description": "Petrol pump", "amount_minor": 6500,
            "from_account_id": bank_id, "category_account_id": grocery_id,
        })
        self.client.post(f"/api/transactions/{eid}/reverse", json={"reason": "dup"})

        # Original + its reversal ("Reversal of Office lunch ...") both match
        res_q = self.client.get("/api/transactions?q=OFFICE").json()
        self.assertEqual(res_q["total"], 2)

        res_q_no_rev = self.client.get("/api/transactions?q=OFFICE&hide_reversals=true").json()
        self.assertEqual(res_q_no_rev["total"], 1)
        self.assertEqual(res_q_no_rev["items"][0]["description"], "Office lunch")

        res_all = self.client.get("/api/transactions").json()
        res_no_rev = self.client.get("/api/transactions?hide_reversals=true").json()
        self.assertEqual(res_all["total"], 3)
        self.assertEqual(res_no_rev["total"], 2)
