"""Tests for core/errors.py — 1 test."""
from __future__ import annotations

import unittest

from core.errors import (
    AppError,
    ConflictError,
    LockedPeriodError,
    NotFoundError,
    ValidationError,
)


class TestErrors(unittest.TestCase):
    """Tests for core/errors.py."""

    def test_error_has_code_and_status(self):
        exc = ValidationError("bad_amount")
        self.assertEqual(exc.code, "bad_amount")
        self.assertEqual(exc.http_status, 422)
        self.assertIn("bad_amount", str(exc))

        exc = NotFoundError("not_found")
        self.assertEqual(exc.http_status, 404)
        self.assertIn("not_found", str(exc))

        exc = ConflictError("conflict")
        self.assertEqual(exc.http_status, 409)
        self.assertIn("conflict", str(exc))

        exc = LockedPeriodError("locked_period")
        self.assertEqual(exc.http_status, 409)
        self.assertIn("locked_period", str(exc))

        for cls in (
            ValidationError,
            NotFoundError,
            ConflictError,
            LockedPeriodError,
        ):
            exc = cls("test")
            self.assertIsInstance(exc, AppError)
            self.assertIsInstance(exc, Exception)
