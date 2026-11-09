"""Tests for core/money.py — 8 tests."""
from __future__ import annotations

import unittest
from pathlib import Path

from core.errors import ValidationError
from core.money import allocate, fmt, from_decimal_str, mul_div, pct_of, to_decimal_str

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestMoney(unittest.TestCase):
    """Tests for core/money.py."""

    def test_from_decimal_str_roundtrip(self):
        self.assertEqual(from_decimal_str("1500.50"), 150050)
        self.assertEqual(from_decimal_str("1500.5"), 150050)
        self.assertEqual(from_decimal_str("0"), 0)
        self.assertEqual(from_decimal_str("-12.34"), -1234)
        # Round-trip: parse -> format -> parse should round-trip
        for value in [0, 1, 5, 100, 150050, -150050, 100000000]:
            self.assertEqual(from_decimal_str(to_decimal_str(value)), value)

    def test_from_decimal_str_rejects_bad_input(self):
        bad_inputs = ["", "1,000", "1.5.5", "abc", "RM 10", " 10", "10.", "1.234"]
        for bad in bad_inputs:
            with self.assertRaises(ValidationError) as ctx:
                from_decimal_str(bad)
            self.assertEqual(ctx.exception.code, "bad_amount")

    def test_fmt_myr(self):
        self.assertEqual(fmt(150050), "RM 1,500.50")
        self.assertEqual(fmt(5), "RM 0.05")
        self.assertEqual(fmt(100000000), "RM 1,000,000.00")
        self.assertEqual(fmt(0), "RM 0.00")

    def test_fmt_negative(self):
        self.assertEqual(fmt(-150050), "-RM 1,500.50")
        self.assertEqual(fmt(-5), "-RM 0.05")

    def test_pct_of_half_up(self):
        self.assertEqual(pct_of(1000, 5), 1)
        self.assertEqual(pct_of(150000, 250), 3750)
        self.assertEqual(pct_of(0, 250), 0)
        # .5 sen case that rounds up: 1000000 * 1 / 2000000 = 0.5 -> 1
        self.assertEqual(mul_div(1000000, 1, 2000000), 1)

    def test_pct_of_negative(self):
        self.assertEqual(pct_of(-1000, 5), -1)
        self.assertEqual(pct_of(-150000, 250), -3750)

    def test_allocate_residual_to_last(self):
        self.assertEqual(allocate(100, [1, 1, 1]), [33, 33, 34])
        self.assertEqual(allocate(0, [1, 1]), [0, 0])
        self.assertEqual(allocate(150050, [60, 40]), [90030, 60020])
        # Verify sum equals total for several values
        for n in [1, 10, 100, 1000, 150050, 0]:
            self.assertEqual(sum(allocate(n, [60, 40])), n)

    def test_no_float_in_module(self):
        source = Path(__file__).resolve().parent.parent / "core" / "money.py"
        text = source.read_text()
        self.assertNotIn("float(", text)
        self.assertNotIn("round(", text)
        self.assertNotIn("Decimal", text)

    def test_rejects_malformed_arguments_typed(self):
        # Every bad argument must surface as a typed AppError, never a bare
        # TypeError / ZeroDivisionError escaping from core.
        with self.assertRaises(ValidationError) as ctx:
            from_decimal_str(None)
        self.assertEqual(ctx.exception.code, "bad_amount")
        with self.assertRaises(ValidationError) as ctx:
            from_decimal_str(1500)
        self.assertEqual(ctx.exception.code, "bad_amount")
        with self.assertRaises(ValidationError) as ctx:
            mul_div(1, 1, 0)
        self.assertEqual(ctx.exception.code, "bad_scale")
        with self.assertRaises(ValidationError) as ctx:
            allocate(100, [-1, 2])
        self.assertEqual(ctx.exception.code, "bad_weights")


if __name__ == "__main__":
    unittest.main()
