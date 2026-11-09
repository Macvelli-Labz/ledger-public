"""Integer money arithmetic — minor units (sen).

Uses only int, str, re — no floating-point or decimal module.
"""
from __future__ import annotations

import re

from core.errors import ValidationError

# Strict pattern: optional minus, digits, optional dot + 1-2 digits.
_NUMERIC_RE = re.compile(r"^-?\d+(\.\d{1,2})?$")


def from_decimal_str(s: str) -> int:
    """Parse '1500.50' -> 150050, '1500.5' -> 150050, '0' -> 0.

    Raises ValidationError('bad_amount') on any non-conforming input.
    """
    if not isinstance(s, str) or not _NUMERIC_RE.match(s):
        raise ValidationError("bad_amount")
    if "." in s:
        integer_part, frac = s.split(".")
        frac = frac.ljust(2, "0")  # '5' -> '50'
        return int(f"{integer_part}{frac}")
    return int(s) * 100


def to_decimal_str(minor: int) -> str:
    """Convert 150050 -> '1500.50', 5 -> '0.05', -150050 -> '-1500.50'."""
    negative = minor < 0
    minor = abs(minor)
    integer_part = minor // 100
    frac_part = minor % 100
    result = f"{integer_part}.{frac_part:02d}"
    return f"-{result}" if negative else result


def fmt(minor: int, symbol: str = "RM") -> str:
    """Format 150050 -> 'RM 1,500.50', -150050 -> '-RM 1,500.50'."""
    negative = minor < 0
    minor = abs(minor)
    integer_part = minor // 100
    frac_part = minor % 100
    # Group thousands with commas
    integer_str = f"{integer_part:,}"
    formatted = f"{symbol} {integer_str}.{frac_part:02d}"
    if negative:
        formatted = f"-{formatted}"
    return formatted


def mul_div(a: int, b: int, scale: int) -> int:
    """(a * b) / scale with half-up rounding on the *absolute* value.

    sign is applied after.  Implements half-up via the doubled-remainder
    comparison trick — integer math only.

    Examples:
        mul_div(1000, 5, 10000) == 1
        mul_div(150000, 250, 10000) == 3750
    """
    sign = 1 if (a * b) >= 0 else -1
    if scale <= 0:
        raise ValidationError("bad_scale")
    abs_a = abs(a)
    abs_b = abs(b)
    numerator = abs_a * abs_b
    quotient = numerator // scale
    remainder = numerator % scale
    # Half-up: if remainder * 2 >= scale, round up
    if remainder * 2 >= scale:
        quotient += 1
    return sign * quotient


def pct_of(amount_minor: int, rate_bp: int) -> int:
    """percentage_of:  mul_div(amount_minor, rate_bp, 10000)."""
    return mul_div(amount_minor, rate_bp, 10000)


def allocate(total_minor: int, weights: list[int]) -> list[int]:
    """Proportional integer split; remainder goes to the last non-zero slot.

    Raises ValidationError('bad_weights') on empty or all-zero weights.
    """
    if not weights or sum(weights) == 0:
        raise ValidationError("bad_weights")
    if any(w < 0 for w in weights):
        raise ValidationError("bad_weights")

    negative = total_minor < 0
    abs_total = abs(total_minor)
    total_w = sum(weights)

    parts: list[int] = []
    for w in weights:
        parts.append(abs_total * w // total_w)

    # Residual goes to last non-zero slot
    current_sum = sum(parts)
    residual = abs_total - current_sum
    if residual > 0:
        # Find the last index with a non-zero weight
        for i in range(len(weights) - 1, -1, -1):
            if weights[i] != 0:
                parts[i] += residual
                break

    # Apply sign to every part
    if negative:
        parts = [-p for p in parts]

    return parts
