"""Tests for api/schemas, api/routes_accounts, app/main — 6 tests."""
from __future__ import annotations

import json
import shutil
import tempfile
import os
import unittest

import httpx
from fastapi.testclient import TestClient

from app.main import create_app


class TestApiBase(unittest.TestCase):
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

    # ------------------------------------------------------------------
    def test_health_route(self):
        """GET /api/health → 200, body exactly {'status': 'ok', 'db': 'ok'}."""
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok", "db": "ok"})

    # ------------------------------------------------------------------
    def test_no_store_and_nosniff_headers(self):
        """Ledger JSON must not be cached: /api/, / and /static/ all carry
        no-store. Every response also carries nosniff."""
        for path in ("/api/health", "/", "/static/js/api.js"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
            self.assertIn(
                "no-store", resp.headers.get("Cache-Control", ""), path)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"),
                             "nosniff", path)

    # ------------------------------------------------------------------
    def test_get_accounts_returns_list(self):
        """GET /api/accounts?type=expense → 200, non-empty list, all type==expense."""
        resp = self.client.get("/api/accounts?type=expense")
        self.assertEqual(resp.status_code, 200)
        items = resp.json()
        self.assertIsInstance(items, list)
        self.assertGreater(len(items), 0)
        for item in items:
            self.assertEqual(item["type"], "expense")
            # Every required field present
            for key in (
                "id", "code", "name", "subtype", "resolve_key",
                "is_liquid", "essential", "archived", "sort_order",
            ):
                self.assertIn(key, item)
            # is_liquid is a real bool, not an int
            self.assertIsInstance(item["is_liquid"], bool)

    # ------------------------------------------------------------------
    def test_post_account_returns_id(self):
        """POST /api/accounts with valid body → 201, body has int id, follow-up GET shows it."""
        resp = self.client.post(
            "/api/accounts",
            json={
                "code": "9900",
                "name": "Petty Cash",
                "type": "asset",
                "subtype": "cash",
            },
        )
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertIn("id", body)
        self.assertIsInstance(body["id"], int)
        new_id = body["id"]

        # Follow-up GET should include the new account
        resp2 = self.client.get(f"/api/accounts")
        codes = [r["code"] for r in resp2.json()]
        self.assertIn("9900", codes)

    # ------------------------------------------------------------------
    def test_error_envelope_on_validation(self):
        """POST /api/accounts with {} → 422, error.code=='validation_error'."""
        resp = self.client.post("/api/accounts", json={})
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertIn("error", body)
        self.assertEqual(body["error"]["code"], "validation_error")
        self.assertIsInstance(body["error"]["details"]["errors"], list)
        # Not FastAPI's default "detail" shape
        self.assertNotIn("detail", body)

    # ------------------------------------------------------------------
    def test_error_envelope_on_not_found(self):
        """GET /api/does-not-exist → 404 with error.code=='not_found'."""
        resp = self.client.get("/api/does-not-exist")
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertIn("error", body)
        self.assertEqual(body["error"]["code"], "not_found")

        # Also test 409 conflict on duplicate code '1000' (seeded by migration)
        resp2 = self.client.post(
            "/api/accounts",
            json={"code": "1000", "name": "Dup", "type": "asset"},
        )
        self.assertEqual(resp2.status_code, 409)
        body2 = resp2.json()
        self.assertIn("error", body2)
        self.assertEqual(body2["error"]["code"], "duplicate_code")

    # ------------------------------------------------------------------
    def test_no_float_in_json_response(self):
        """GET /api/accounts — walk the JSON and assert no float values."""
        resp = self.client.get("/api/accounts")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        def _walk(obj):
            if isinstance(obj, dict):
                for v in obj.values():
                    _walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v)
            elif isinstance(obj, float):
                self.fail(f"Found float in JSON response: {obj!r}")

        _walk(data)
