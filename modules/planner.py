"""Forward-looking planner — forecast, safe-to-spend, goal progress.

No forecast, projection, or goal balance is ever stored: every figure is
derived from the journal, the budget plan, the recurring schedule, and the
goal table on each call.

Dependency direction: ``modules/planner`` -> ``modules/reports``,
``modules/budget``, ``modules/recurring``, ``core/db``, ``core/errors``,
``core/money``, ``core/periods``, ``core/ledger``.
"""
from __future__ import annotations

import sqlite3

from core import periods
from core.db import q
from core.errors import ValidationError
from core.ledger import balances, natural_balance, normal_side
from core.money import mul_div
from core.periods import add_months, month_range, period_of, validate_date
from modules.budget import get_plan
from modules.recurring import committed_remaining, list_recurring
from modules.reports import income_vs_expense, net_worth

# ---------------------------------------------------------------------------
# private helpers
# ---------------------------------------------------------------------------

def _today() -> str:
    """Today's date in the user's local timezone — the shared clock.

    Delegates to :func:`core.periods.today_local` so every user-day default
    in the app resolves through one function a test can pin.
    """
    return periods.today_local()


def _avg_last_three_months(conn: sqlite3.Connection, period: str,
                           key: str) -> int:
    """Average of *key* over the three months before *period*.

    Each month is measured with :func:`modules.reports.income_vs_expense`
    over its :func:`core.periods.month_range` bounds.  The sum of the three
    months is divided by 3 with :func:`core.money.mul_div` (floor on the
    remainder — no float).
    """
    total = 0
    for i in (1, 2, 3):
        prev = add_months(period, -i)
        date_from, date_to = month_range(prev)
        total += int(income_vs_expense(conn, date_from, date_to)[key])
    return mul_div(total, 1, 3)


def _recurring_income(conn: sqlite3.Connection, period: str) -> int:
    """Sum of active recurring ``income`` items in effect for *period*.

    "In effect" uses the same bounds rule as
    :func:`modules.recurring.committed_remaining`: a ``start_period`` later
    than *period* is not yet in effect; an ``end_period`` earlier than
    *period* has ended.  NULL is unbounded on that side.
    """
    total = 0
    for item in list_recurring(conn):
        if item["kind"] != "income":
            continue
        start = item["start_period"]
        end = item["end_period"]
        if start is not None and start > period:
            continue
        if end is not None and end < period:
            continue
        total += item["amount_minor"]
    return total


def _liquid_accounts(conn: sqlite3.Connection) -> list[dict]:
    """All accounts (archived included): id, type, subtype, is_liquid, archived.

    Archived accounts are included because a debt you still owe is still a
    debt even if the account is archived — an archived credit card with a
    remaining balance must not silently drop out of ``cards_owed_minor``.
    The ``archived`` flag lets callers filter if they ever need to.
    """
    return q(conn,
             "SELECT id, type, subtype, is_liquid, archived FROM account")


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def forecast(
    conn: sqlite3.Connection,
    months: int = 3,
    as_of: str | None = None,
) -> list[dict]:
    """One row per month, from the month containing *as_of* forward.

    Each row: ``period``, ``opening_minor``, ``income_minor``,
    ``expense_minor``, ``closing_minor``, ``income_basis``,
    ``expense_basis``.

    * The first month opens at the net worth as of the last day of the
      previous month (:func:`modules.reports.net_worth`); each later month
      opens at the previous row's ``closing_minor``.
    * Income: the sum of active recurring income in effect for that month
      (basis ``'recurring'``), else the average of the last three months of
      actual income (basis ``'average'``).
    * Expenses: the budget plan for that month — the sum of its
      ``planned_minor`` (basis ``'budget'``), else the average of the last
      three months of actual expenses (basis ``'average'``).
    * ``closing_minor = opening_minor + income_minor - expense_minor``.

    Nothing is stored.
    """
    if as_of is None:
        as_of = _today()
    validate_date(as_of)
    if not isinstance(months, int) or isinstance(months, bool) or months < 0:
        raise ValidationError("bad_months")

    start_period = period_of(as_of)
    prev_last_day = month_range(add_months(start_period, -1))[1]
    opening = int(net_worth(conn, prev_last_day)["net_minor"])

    # The fallback is the average of the three complete months BEFORE the forecast
    # window, computed once. Recomputing it per forecast month would drag the
    # average down through months that have no data yet, and the forecast would
    # decay toward zero the further out it looked.
    avg_income = _avg_last_three_months(conn, start_period, "income_minor")
    avg_expense = _avg_last_three_months(conn, start_period, "expense_minor")

    rows: list[dict] = []
    for i in range(months):
        period = add_months(start_period, i)

        income = _recurring_income(conn, period)
        if income > 0:
            income_basis = "recurring"
        else:
            income = avg_income
            income_basis = "average"

        plan = get_plan(conn, period)
        if plan:
            expense = sum(r["planned_minor"] for r in plan)
            expense_basis = "budget"
        else:
            expense = avg_expense
            expense_basis = "average"

        closing = opening + income - expense
        rows.append({
            "period": period,
            "opening_minor": opening,
            "income_minor": income,
            "expense_minor": expense,
            "closing_minor": closing,
            "income_basis": income_basis,
            "expense_basis": expense_basis,
        })
        opening = closing
    return rows


def safe_to_spend(conn: sqlite3.Connection, as_of: str | None = None) -> dict:
    """How much can be spent now without going into the red.

    Returns ``liquid_minor``, ``cards_owed_minor``,
    ``committed_remaining_minor``, ``planned_savings_minor``,
    ``safe_minor`` where

    ``safe_minor = liquid_minor - cards_owed_minor
                   - committed_remaining_minor - planned_savings_minor``

    * ``liquid_minor`` — sum of natural balances of liquid assets
      (``type = 'asset'`` and ``is_liquid = 1``).
    * ``cards_owed_minor`` — sum of natural balances of liability accounts
      with ``subtype = 'card'``.
    * ``committed_remaining_minor`` —
      :func:`modules.recurring.committed_remaining` for the period of
      *as_of* and its day of month.
    * ``planned_savings_minor`` — sum of ``monthly_planned_minor`` over goals
      with ``status = 'active'``.

    The result can be negative; it is never floored.  Nothing is stored.
    """
    if as_of is None:
        as_of = _today()
    validate_date(as_of)

    period = period_of(as_of)
    day_of_month = int(as_of[8:10])

    signed = balances(conn, as_of)
    liquid = 0
    cards_owed = 0
    for row in _liquid_accounts(conn):
        signed_minor = signed.get(row["id"], 0)
        natural = (signed_minor
                   if normal_side(row["type"]) == "debit"
                   else -signed_minor)
        if row["type"] == "asset" and int(row["is_liquid"]) == 1:
            liquid += natural
        if row["type"] == "liability" and row["subtype"] == "card":
            cards_owed += natural

    committed = int(committed_remaining(conn, period, day_of_month))

    planned_savings = 0
    for row in q(conn,
                 "SELECT monthly_planned_minor FROM goal"
                 " WHERE status = 'active'"):
        planned_savings += int(row["monthly_planned_minor"])

    return {
        "as_of": as_of,
        "liquid_minor": liquid,
        "cards_owed_minor": cards_owed,
        "committed_remaining_minor": committed,
        "planned_savings_minor": planned_savings,
        "safe_minor": liquid - cards_owed - committed - planned_savings,
    }


def goal_progress(conn: sqlite3.Connection, as_of: str | None = None) -> list[dict]:
    """One row per goal, derived from its account's current balance.

    Each row: ``goal_id``, ``name``, ``account_id``, ``balance_minor``,
    ``target_minor``, ``gap_minor``, ``pct_bp``, ``monthly_planned_minor``,
    ``months_remaining``.

    * ``balance_minor`` — :func:`core.ledger.natural_balance` of the goal's
      account as of *as_of*.
    * ``gap_minor = max(target_minor - balance_minor, 0)``.
    * ``pct_bp`` — ``mul_div(balance_minor * 10000, 1, target_minor)`` when
      ``target_minor > 0`` (may exceed 10000 when fully funded); 0 when the
      target is 0.
    * ``months_remaining`` — ``None`` when there is a gap but no monthly
      plan; 0 when there is no gap; otherwise the ceiling of
      ``gap / monthly`` computed as ``(gap + monthly - 1) // monthly``.

    Nothing is stored.
    """
    if as_of is None:
        as_of = _today()
    validate_date(as_of)

    rows = q(conn,
             "SELECT id, name, account_id, target_minor,"
             " monthly_planned_minor, status"
             " FROM goal ORDER BY id")
    out: list[dict] = []
    for row in rows:
        balance = int(natural_balance(conn, int(row["account_id"]), as_of))
        target = int(row["target_minor"])
        gap = max(target - balance, 0)
        monthly = int(row["monthly_planned_minor"])

        if target > 0:
            pct_bp = mul_div(balance * 10000, 1, target)
        else:
            pct_bp = 0

        if gap == 0:
            months_remaining: int | None = 0
        elif monthly == 0:
            months_remaining = None
        else:
            months_remaining = (gap + monthly - 1) // monthly

        out.append({
            "goal_id": int(row["id"]),
            "name": row["name"],
            "account_id": int(row["account_id"]),
            "balance_minor": balance,
            "target_minor": target,
            "gap_minor": gap,
            "pct_bp": pct_bp,
            "monthly_planned_minor": monthly,
            "months_remaining": months_remaining,
        })
    return out
