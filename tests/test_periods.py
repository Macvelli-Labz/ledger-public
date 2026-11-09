"""Tests for core/periods.py — 4 tests."""
from __future__ import annotations

import unittest

from core.errors import ValidationError
from core.periods import add_months, days_elapsed, days_in_month, month_range, period_of


class TestPeriods(unittest.TestCase):
    """Tests for core/periods.py."""

    def test_period_of(self):
        self.assertEqual(period_of("2026-11-02"), "2026-11")
        with self.assertRaises(ValidationError) as ctx:
            period_of("x")
        # Should raise 'bad_date' since 'x' fails date validation
        self.assertEqual(ctx.exception.code, "bad_date")

    def test_month_range(self):
        self.assertEqual(month_range("2026-11"), ("2026-11-01", "2026-11-30"))
        self.assertEqual(month_range("2024-02"), ("2024-02-01", "2024-02-29"))

    def test_days_in_month_leap_year(self):
        self.assertEqual(days_in_month("2024-02"), 29)
        self.assertEqual(days_in_month("2026-02"), 28)
        self.assertEqual(days_in_month("2026-11"), 30)
        self.assertEqual(days_in_month("2026-12"), 31)

    def test_add_months_crosses_year(self):
        self.assertEqual(add_months("2026-12", 1), "2027-01")
        self.assertEqual(add_months("2026-01", -1), "2025-12")
        self.assertEqual(add_months("2026-11", 0), "2026-11")
        self.assertEqual(add_months("2026-01", 13), "2027-02")

    def test_rejects_impossible_calendar_date(self):
        for bad in ["2026-02-30", "2026-02-29", "2026-04-31", "2026-00-10"]:
            with self.assertRaises(ValidationError) as ctx:
                period_of(bad)
            self.assertEqual(ctx.exception.code, "bad_date")
        # 2024 is a leap year, so 29 February is valid there
        self.assertEqual(period_of("2024-02-29"), "2024-02")


if __name__ == "__main__":
    unittest.main()
