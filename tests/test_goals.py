"""Tests for modules/goals — goal card enrichment.

4 tests: saved_minor, months_remaining edge cases (including the wired
``today`` param), target_date echoing.
"""
from __future__ import annotations

import shutil
import tempfile
import os
import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestGoals(unittest.TestCase):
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

    def _seed_asset(self):
        """Create an asset account and return its ID."""
        r = self.client.post("/api/accounts", json={
            "code": "9901", "name": "Test Asset",
            "type": "asset", "subtype": "bank",
        })
        return r.json()["id"]

    def _create_goal(self, account_id, target_date=None):
        """Create a goal and return its id."""
        resp = self.client.post("/api/plan/goals", json={
            "name": "Test Goal",
            "account_id": account_id,
            "target_minor": 3000000,
            "monthly_planned_minor": 50000,
            "target_date": target_date,
        })
        return resp.json()["id"]

    # ------------------------------------------------------------------
    def test_goal_card_fields(self):
        """Goal on account 1000 with a posted 500.00 debit,
        target_date='2027-06-30', today='2026-11-03' → saved_minor == 50000,
        months_remaining == 7, target_date echoed."""
        account_id = self._seed_asset()
        goal_id = self._create_goal(account_id, target_date="2027-06-30")

        # Post a 500.00 debit to the asset account (opening balance)
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-11-01",
            "description": "Seed",
            "amount_minor": 50000,
            "to_account_id": account_id,
        })

        resp = self.client.get(
            "/api/plan/goals",
            params={"today": "2026-11-03"},
        )
        self.assertEqual(resp.status_code, 200)
        items = resp.json()["items"]
        self.assertEqual(len(items), 1)
        goal = items[0]

        self.assertEqual(goal["goal_id"], goal_id)
        self.assertEqual(goal["target_date"], "2027-06-30")
        self.assertEqual(goal["saved_minor"], 50000)
        self.assertEqual(goal["months_remaining"], 7)

    # ------------------------------------------------------------------
    def test_goal_months_remaining_follows_today_param(self):
        """Same goal (target_date='2027-06-30'), today='2026-05-15'
        → months_remaining == 13. Proves the today param is wired."""
        account_id = self._seed_asset()
        self._create_goal(account_id, target_date="2027-06-30")

        resp = self.client.get(
            "/api/plan/goals",
            params={"today": "2026-05-15"},
        )
        self.assertEqual(resp.status_code, 200)
        goal = resp.json()["items"][0]
        self.assertEqual(goal["months_remaining"], 13)

    # ------------------------------------------------------------------
    def test_months_remaining_zero_when_past(self):
        """target_date='2026-01-31', today='2026-11-03' → months_remaining == 0."""
        account_id = self._seed_asset()
        self._create_goal(account_id, target_date="2026-01-31")

        resp = self.client.get(
            "/api/plan/goals",
            params={"today": "2026-11-03"},
        )
        self.assertEqual(resp.status_code, 200)
        goal = resp.json()["items"][0]
        self.assertEqual(goal["months_remaining"], 0)

    # ------------------------------------------------------------------
    def test_goal_without_target_date(self):
        """target_date=None → months_remaining is None, saved_minor is still an int."""
        account_id = self._seed_asset()
        self._create_goal(account_id, target_date=None)

        resp = self.client.get("/api/plan/goals")
        self.assertEqual(resp.status_code, 200)
        goal = resp.json()["items"][0]
        self.assertIsNone(goal["months_remaining"])
        self.assertIsInstance(goal["saved_minor"], int)
        self.assertEqual(goal["saved_minor"], 0)
