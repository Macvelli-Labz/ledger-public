"""Tests for api/routes_plan — 10 tests."""
from __future__ import annotations

import shutil
import tempfile
import os
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from core.db import connect
from tools.integrity import CHECKS, check_all


class TestApiPlan(unittest.TestCase):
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

    def _seed_expense_accounts(self):
        """Create two expense accounts and return their IDs."""
        r1 = self.client.post("/api/accounts", json={
            "code": "9901", "name": "Test Groceries",
            "type": "expense", "subtype": "general",
        })
        groceries_id = r1.json()["id"]

        r2 = self.client.post("/api/accounts", json={
            "code": "9902", "name": "Test Dining",
            "type": "expense", "subtype": "general",
        })
        dining_id = r2.json()["id"]

        return groceries_id, dining_id

    def _seed_asset(self):
        """Create an asset account and return its ID."""
        r = self.client.post("/api/accounts", json={
            "code": "9910", "name": "Test Bank",
            "type": "asset", "subtype": "bank",
        })
        return r.json()["id"]

    # ------------------------------------------------------------------
    def test_plan_put_then_get(self):
        """PUT /api/plan/2026-10 with one row → {'written': 1};
        GET /api/plan/2026-10 shows that row's planned_minor."""
        groceries_id, _ = self._seed_expense_accounts()

        resp = self.client.put("/api/plan/2026-10", json={
            "rows": [{"account_id": groceries_id, "planned_minor": 12450}],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["written"], 1)

        resp2 = self.client.get("/api/plan/2026-10")
        self.assertEqual(resp2.status_code, 200)
        body = resp2.json()
        self.assertEqual(body["period"], "2026-10")
        self.assertEqual(len(body["rows"]), 1)
        self.assertEqual(body["rows"][0]["account_id"], groceries_id)
        self.assertEqual(body["rows"][0]["planned_minor"], 12450)

    # ------------------------------------------------------------------
    def test_plan_copy_route(self):
        """Set October, POST /api/plan/2026-11/copy {'from_period':'2026-10'}
        → {'copied': 1}; GET /api/plan/2026-11 has it."""
        groceries_id, dining_id = self._seed_expense_accounts()

        # Set October plan with one row
        self.client.put("/api/plan/2026-10", json={
            "rows": [{"account_id": groceries_id, "planned_minor": 10000}],
        })

        # Copy to November
        resp = self.client.post("/api/plan/2026-11/copy", json={
            "from_period": "2026-10",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["copied"], 1)

        # November plan should include the copied row
        resp2 = self.client.get("/api/plan/2026-11")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(len(resp2.json()["rows"]), 1)
        self.assertEqual(resp2.json()["rows"][0]["account_id"], groceries_id)

    # ------------------------------------------------------------------
    def test_safe_to_spend_route(self):
        """GET /api/plan/safe-to-spend → 200 with as_of, liquid_minor,
        cards_owed_minor, committed_remaining_minor, planned_savings_minor,
        safe_minor, all ints."""
        bank_id = self._seed_asset()

        # Seed an opening balance
        self.client.post("/api/transactions", json={
            "kind": "opening",
            "entry_date": "2026-10-01",
            "description": "Opening",
            "amount_minor": 100000,
            "to_account_id": bank_id,
        })

        resp = self.client.get("/api/plan/safe-to-spend", params={
            "as_of": "2026-10-15",
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ("as_of", "liquid_minor", "cards_owed_minor",
                     "committed_remaining_minor", "planned_savings_minor",
                     "safe_minor"):
            self.assertIn(key, body)
        # as_of is a date string; the rest are ints
        self.assertIsInstance(body["as_of"], str)
        for key in ("liquid_minor", "cards_owed_minor",
                     "committed_remaining_minor", "planned_savings_minor",
                     "safe_minor"):
            self.assertIsInstance(body[key], int)

    # ------------------------------------------------------------------
    def test_forecast_route(self):
        """GET /api/plan/forecast?months=2 → 2 rows, each with period,
        opening_minor, income_minor, expense_minor, closing_minor,
        income_basis, expense_basis."""
        resp = self.client.get("/api/plan/forecast", params={"months": 2})
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        self.assertEqual(len(rows), 2)
        for row in rows:
            for key in ("period", "opening_minor", "income_minor",
                        "expense_minor", "closing_minor",
                        "income_basis", "expense_basis"):
                self.assertIn(key, row)
            self.assertIsInstance(row["opening_minor"], int)
            self.assertIsInstance(row["closing_minor"], int)

    # ------------------------------------------------------------------
    def test_goals_crud(self):
        """POST /api/plan/goals → {id}; GET returns it;
        PUT /api/plan/goals/{id} with {'monthly_planned_minor': 50000} → 200;
        GET reflects it."""
        bank_id = self._seed_asset()

        # Create
        resp = self.client.post("/api/plan/goals", json={
            "name": "Emergency Fund",
            "account_id": bank_id,
            "target_minor": 100000,
            "monthly_planned_minor": 10000,
        })
        self.assertEqual(resp.status_code, 201)
        goal_id = resp.json()["id"]
        self.assertIsInstance(goal_id, int)

        # Read back
        resp2 = self.client.get("/api/plan/goals")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(len(resp2.json()["items"]), 1)
        self.assertEqual(resp2.json()["items"][0]["name"], "Emergency Fund")

        # Update monthly_planned_minor
        resp3 = self.client.put(f"/api/plan/goals/{goal_id}", json={
            "monthly_planned_minor": 50000,
        })
        self.assertEqual(resp3.status_code, 200)
        self.assertTrue(resp3.json()["ok"])

        # Verify update persisted
        resp4 = self.client.get("/api/plan/goals")
        self.assertEqual(resp4.json()["items"][0]["monthly_planned_minor"], 50000)

    def test_goal_update_rejects_explicit_nulls(self):
        """PUT /api/plan/goals/{id} with {"name": null} (likewise
        account_id / target_minor) → 422 bad_goal, not 500; a goal with
        target_date: null still clears its date."""
        bank_id = self._seed_asset()
        goal_id = self.client.post("/api/plan/goals", json={
            "name": "Holiday Fund",
            "account_id": bank_id,
            "target_minor": 500000,
            "target_date": "2027-06-30",
        }).json()["id"]

        for bad in ({"name": None}, {"account_id": None},
                    {"target_minor": None}, {"monthly_planned_minor": None}):
            resp = self.client.put(f"/api/plan/goals/{goal_id}", json=bad)
            self.assertEqual(resp.status_code, 422, msg=bad)
            self.assertEqual(resp.json()["error"]["code"], "bad_goal", msg=bad)

        # The rejected updates changed nothing
        items = self.client.get("/api/plan/goals").json()["items"]
        self.assertEqual(items[0]["name"], "Holiday Fund")
        self.assertEqual(items[0]["account_id"], bank_id)
        self.assertEqual(items[0]["target_minor"], 500000)
        self.assertEqual(items[0]["target_date"], "2027-06-30")

        # Clearing the date is legitimate
        resp2 = self.client.put(f"/api/plan/goals/{goal_id}",
                                json={"target_date": None})
        self.assertEqual(resp2.status_code, 200)
        items2 = self.client.get("/api/plan/goals").json()["items"]
        self.assertIsNone(items2[0]["target_date"])

    # ------------------------------------------------------------------
    def test_dashboard_shape(self):
        """GET /api/dashboard?as_of=2026-10-15 → 200 with all of
        as_of, net_worth, this_month, balances, safe_to_spend, plan, forecast;
        net_worth has net_minor; balances is a list."""
        self._seed_asset()

        resp = self.client.get("/api/dashboard", params={
            "as_of": "2026-10-15",
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for key in ("as_of", "net_worth", "this_month", "balances",
                     "safe_to_spend", "plan", "forecast"):
            self.assertIn(key, body)
        self.assertIn("net_minor", body["net_worth"])
        self.assertIsInstance(body["balances"], list)
        self.assertIsInstance(body["forecast"], list)
        # No floats in the response
        def _walk(obj):
            if isinstance(obj, dict):
                for v in obj.values():
                    _walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v)
            elif isinstance(obj, float):
                self.fail(f"Found float in dashboard response: {obj!r}")
        _walk(body)

    # ------------------------------------------------------------------
    def test_integrity_route_ok(self):
        """GET /api/plan/integrity → 200, ok is True, checks is a
        non-empty list of {name, ok, detail}."""
        resp = self.client.get("/api/plan/integrity")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        checks = body["checks"]
        self.assertIsInstance(checks, list)
        self.assertGreater(len(checks), 0)
        check = checks[0]
        self.assertIn("name", check)
        self.assertIn("ok", check)
        self.assertIn("detail", check)

    def test_integrity_route_runs_the_real_checks(self):
        """GET /api/plan/integrity → the same checks tools.integrity
        produces on the same DB — seven of them, all ok on a clean seeded
        DB. Delegation, not a bespoke trial-balance stub."""
        resp = self.client.get("/api/plan/integrity")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"], body["checks"])

        self.assertEqual(len(CHECKS), 7)
        conn = connect(os.environ["PF_DB"])
        try:
            tool_results = check_all(conn)
        finally:
            conn.close()
        self.assertEqual([c["name"] for c in body["checks"]],
                         [r["name"] for r in tool_results])

    # ------------------------------------------------------------------
    def test_dashboard_plan_uses_the_requested_as_of(self):
        """A historical dashboard must report plan progress AS OF that date.

        plan_vs_actual(period) without today= falls back to the real current day,
        so asking for 2026-10-15 on a finished October reported days_elapsed=31
        instead of 15 and projected the month as complete.
        """
        set_resp = self.client.put("/api/plan/2026-10", json={
            "rows": [{"account_id": 26, "planned_minor": 500000}]
        })
        self.assertEqual(set_resp.status_code, 200)

        body = self.client.get("/api/dashboard?as_of=2026-10-15").json()
        self.assertEqual(body["as_of"], "2026-10-15")
        self.assertEqual(body["plan"]["period"], "2026-10")
        self.assertEqual(body["plan"]["days_elapsed"], 15)
        self.assertEqual(body["plan"]["days_in_month"], 31)

    # ------------------------------------------------------------------
    def test_export_csv_route(self):
        """GET /api/plan/export/accounts returns text/csv; bad table → 422."""
        resp = self.client.get("/api/plan/export/accounts")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers["content-type"])
        self.assertTrue(resp.text.startswith("id,code,name,type,"))

        bad = self.client.get("/api/plan/export/nope")
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(bad.json()["error"]["code"], "unknown_export_table")
