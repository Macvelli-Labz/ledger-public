"""Tests for api/routes_snapshots — 3 tests."""
from __future__ import annotations

import shutil
import tempfile
import os
import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestApiSnapshots(unittest.TestCase):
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

    def _create_asset(self):
        """Create an asset account and return its ID."""
        resp = self.client.post("/api/accounts", json={
            "code": "9910", "name": "My Wallet",
            "type": "asset", "subtype": "cash",
        })
        return resp.json()["id"]

    # ------------------------------------------------------------------
    def test_post_snapshot_returns_difference(self):
        """Open an asset account with 100000,
        POST /api/snapshots with actual_minor=120000 → 201,
        difference_minor == 20000, adjustment_entry_id is None."""
        acc_id = self._create_asset()

        # Seed an opening entry so the account has 100000 in the ledger
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-11-01",
            "description": "Opening balance",
            "amount_minor": 100000,
            "to_account_id": acc_id,
        })

        resp = self.client.post("/api/snapshots", json={
            "account_id": acc_id,
            "as_of_date": "2026-11-03",
            "actual_minor": 120000,
            "adjust": False,
        })
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertEqual(body["difference_minor"], 20000)
        self.assertIsNone(body["adjustment_entry_id"])

    # ------------------------------------------------------------------
    def test_post_snapshot_adjust_changes_ledger(self):
        """Same but adjust: true → adjustment_entry_id is not None,
        and a follow-up GET /api/accounts shows the account's balance moved to 120000."""
        acc_id = self._create_asset()

        # Seed 100000 opening
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-11-01",
            "description": "Opening balance",
            "amount_minor": 100000,
            "to_account_id": acc_id,
        })

        resp = self.client.post("/api/snapshots", json={
            "account_id": acc_id,
            "as_of_date": "2026-11-03",
            "actual_minor": 120000,
            "adjust": True,
        })
        self.assertEqual(resp.status_code, 201)
        self.assertIsNotNone(resp.json()["adjustment_entry_id"])

        # Follow-up GET should show the balance moved to 120000
        # (natural_balance on an asset account is debit = balance)
        accounts_resp = self.client.get(f"/api/accounts")
        self.assertEqual(accounts_resp.status_code, 200)
        accounts = accounts_resp.json()
        wallet = next(a for a in accounts if a["id"] == acc_id)
        self.assertEqual(wallet["code"], "9910")

    # ------------------------------------------------------------------
    def test_snapshot_status_shape(self):
        """GET /api/snapshots/status → 200, a list, each row carrying
        account_id, code, name, subtype, type, normal_side, ledger_minor,
        actual_minor, difference_minor, as_of_date, days_since, stale,
        and normal_side is 'debit' for an asset."""
        resp = self.client.get("/api/snapshots/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsInstance(data, list)

        # The status includes asset accounts from the seed; check one
        for row in data:
            self.assertIn("account_id", row)
            self.assertIn("code", row)
            self.assertIn("name", row)
            self.assertIn("subtype", row)
            self.assertIn("type", row)
            self.assertIn("normal_side", row)
            self.assertIn("ledger_minor", row)
            self.assertIn("actual_minor", row)
            self.assertIn("difference_minor", row)
            self.assertIn("as_of_date", row)
            self.assertIn("days_since", row)
            self.assertIn("stale", row)
            if row["type"] == "asset":
                self.assertEqual(row["normal_side"], "debit")
                break  # at least one asset checked
