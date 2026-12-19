"""Period helpers — dates (YYYY-MM-DD) and periods (YYYY-MM)."""
from __future__ import annotations

import calendar
import datetime
import re

from core.errors import ValidationError

# --- validation helpers ---

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PERIOD_RE = re.compile(r"^\d{4}-\d{2}$")


def _validate_date(s: str) -> None:
    """Raise ValidationError('bad_date') if *s* is not a valid YYYY-MM-DD."""
    if not _DATE_RE.match(s):
        raise ValidationError("bad_date")
    # Also verify the date is real (catches 2026-13-01, 2026-02-30, etc.)
    try:
        datetime.date(int(s[:4]), int(s[5:7]), int(s[8:10]))
    except ValueError:
        raise ValidationError("bad_date") from None


def _validate_period(s: str) -> str:
    """Validate YYYY-MM and return s.  Raises on bad input."""
    if not _PERIOD_RE.match(s):
        raise ValidationError("bad_period")
    year, month = int(s[:4]), int(s[5:7])
    if month < 1 or month > 12:
        raise ValidationError("bad_period")
    return s


# --- public API ---


def period_of(date_str: str) -> str:
    """'2026-11-02' -> '2026-11'."""
    _validate_date(date_str)
    return date_str[:7]


def validate_date(date_str: str) -> str:
    """Validate a 'YYYY-MM-DD' calendar date and return it.

    Public wrapper so other modules never reach into `_validate_date`.
    Raises ValidationError('bad_date') on anything that is not a real date.
    """
    _validate_date(date_str)
    return date_str


def month_range(period: str) -> tuple[str, str]:
    """'2026-11' -> ('2026-11-01', '2026-11-30')."""
    _validate_period(period)
    year, month = int(period[:4]), int(period[5:7])
    last_day = calendar.monthrange(year, month)[1]
    return (f"{period}-01", f"{period}-{last_day:02d}")


def days_in_month(period: str) -> int:
    """Return the number of days in *period*, leap-year correct."""
    _validate_period(period)
    year, month = int(period[:4]), int(period[5:7])
    return calendar.monthrange(year, month)[1]


def add_months(period: str, n: int) -> str:
    """Add *n* months to *period*, crossing year boundaries both ways.

    Examples:
        add_months('2026-12', 1)  == '2027-01'
        add_months('2026-01', -1) == '2025-12'
    """
    _validate_period(period)
    year, month = int(period[:4]), int(period[5:7])
    # Convert to total months, add, convert back
    total = (year * 12) + (month - 1) + n
    new_year = total // 12
    new_month = total % 12 + 1
    return f"{new_year:04d}-{new_month:02d}"


def days_elapsed(period: str, today: str) -> int:
    """Return days elapsed in the period up to *today*.

    * 0 if *today* is before the period's first day.
    * days_in_month(period) if *today* is after the period's last day.
    * otherwise, the day-of-month of *today* (1-based).
    """
    _validate_period(period)
    _validate_date(today)

    first_day = f"{period}-01"
    last_day_str = f"{period}-{days_in_month(period):02d}"

    if today < first_day:
        return 0
    if today > last_day_str:
        return days_in_month(period)
    # today is within the period — day-of-month (1-based)
    return int(today[8:10])


def today_local() -> str:
    """The user's calendar date. Single source of truth for 'today'."""
    import datetime
    return datetime.date.today().isoformat()
