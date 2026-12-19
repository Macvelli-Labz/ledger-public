"""Monthly budget — plan, copy, plan-vs-actual.

No actual, variance or projection is stored; all figures are derived on call.
Dependency direction: modules/budget → modules/accounts, modules/reports,
core.db, core.errors, core.money, core.periods.
"""
from __future__ import annotations

import sqlite3

from core import periods
from core.db import execute, q, tx
from core.errors import ValidationError
from core.money import mul_div
from core.periods import days_elapsed, days_in_month, month_range
from modules.accounts import get as _get_account
from modules.reports import spending_by_category


def set_plan(conn: sqlite3.Connection, period: str, rows: list[dict]) -> int:
    """Upsert budget plan rows; ``planned_minor == 0`` deletes the row.

    Returns the number of rows in *rows*. A zero row counts as written: it
    clears the category, leaving no dead row counting towards planned
    totals. The SPA saves one row at a time, so a delete-then-insert
    replacement would wipe the other categories — hence per-row delete.
    """
    days_in_month(period)  # validates period format

    for row in rows:
        account_id = row.get("account_id")
        planned_minor = row.get("planned_minor")
        if (account_id is None
                or not isinstance(account_id, int)
                or isinstance(account_id, bool)
                or not isinstance(planned_minor, int)
                or isinstance(planned_minor, bool)
                or planned_minor < 0):
            raise ValidationError("bad_plan")
        acc = _get_account(conn, account_id)
        if acc["type"] != "expense":
            raise ValidationError("wrong_account_type")

    if rows:
        with tx(conn):
            for row in rows:
                if row["planned_minor"] == 0:
                    execute(
                        conn,
                        "DELETE FROM budget"
                        " WHERE period = :p AND account_id = :a",
                        p=period,
                        a=row["account_id"],
                    )
                    continue
                execute(
                    conn,
                    (
                        "INSERT INTO budget (period, account_id, planned_minor)"
                        " VALUES (:p, :a, :v)"
                        " ON CONFLICT(period, account_id)"
                        " DO UPDATE SET planned_minor = excluded.planned_minor"
                    ),
                    p=period,
                    a=row["account_id"],
                    v=row["planned_minor"],
                )
    return len(rows)


def get_plan(conn: sqlite3.Connection, period: str) -> list[dict]:
    """Return plan rows joined to account, ordered by code."""
    days_in_month(period)  # validates period format

    rows = q(
        conn,
        "SELECT b.account_id, a.code, a.name, a.essential, b.planned_minor"
        " FROM budget b"
        " JOIN account a ON a.id = b.account_id"
        " WHERE b.period = :p"
        " ORDER BY a.code",
        p=period,
    )
    return [
        {
            "account_id": int(r["account_id"]),
            "code": r["code"],
            "name": r["name"],
            "essential": int(r["essential"]),
            "planned_minor": int(r["planned_minor"]),
        }
        for r in rows
    ]


def copy_plan(conn: sqlite3.Connection, from_period: str, to_period: str) -> int:
    """Copy plan rows from *from_period* to *to_period*.  Never overwrites."""
    days_in_month(from_period)
    days_in_month(to_period)

    with tx(conn):
        # Count existing in target before inserting
        existing = q(
            conn,
            "SELECT COUNT(*) AS cnt FROM budget WHERE period = :p",
            p=to_period,
        )
        existing_count = int(existing[0]["cnt"])

        # Insert new rows (ON CONFLICT DO NOTHING)
        execute(
            conn,
            (
                "INSERT INTO budget (period, account_id, planned_minor)"
                " SELECT :tp, account_id, planned_minor"
                " FROM budget WHERE period = :fp"
                " ON CONFLICT(period, account_id) DO NOTHING"
            ),
            tp=to_period,
            fp=from_period,
        )

        # Count after inserting
        after = q(
            conn,
            "SELECT COUNT(*) AS cnt FROM budget WHERE period = :p",
            p=to_period,
        )
        after_count = int(after[0]["cnt"])

        return after_count - existing_count


def plan_vs_actual(
    conn: sqlite3.Connection, period: str, today: str | None = None
) -> dict:
    """Plan-vs-actual for *period* derived from the journal on every call."""
    if today is None:
        today = periods.today_local()

    days_in = days_in_month(period)
    days_el = days_elapsed(period, today)
    date_from, date_to = month_range(period)

    # Plan rows (ordered by code)
    plan_rows = get_plan(conn, period)

    # Per-account signed spend in the period window
    windowed_rows = q(
        conn,
        "SELECT jl.account_id,"
        " COALESCE(SUM(jl.debit_minor), 0) - COALESCE(SUM(jl.credit_minor), 0)"
        " AS signed_minor"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " WHERE je.entry_date >= :df AND je.entry_date <= :dt"
        " GROUP BY jl.account_id",
        df=date_from,
        dt=date_to,
    )
    windowed = {int(r["account_id"]): int(r["signed_minor"]) for r in windowed_rows}

    # Build result rows
    result_rows: list[dict] = []
    for plan_row in plan_rows:
        account_id = plan_row["account_id"]
        planned = plan_row["planned_minor"]
        # expense natural direction = signed (normal side is debit)
        actual = windowed.get(account_id, 0)

        variance = planned - actual
        projected = mul_div(actual, days_in, days_el) if days_el > 0 else 0
        pct = mul_div(actual * 10000, 1, planned) if planned > 0 else 0

        result_rows.append(
            {
                "account_id": account_id,
                "name": plan_row["name"],
                "essential": plan_row["essential"],
                "planned_minor": planned,
                "actual_minor": actual,
                "variance_minor": variance,
                "pct_used_bp": pct,
                "projected_minor": projected,
            }
        )

    # Totals
    totals = {
        "planned_minor": sum(r["planned_minor"] for r in result_rows),
        "actual_minor": sum(r["actual_minor"] for r in result_rows),
        "variance_minor": sum(r["variance_minor"] for r in result_rows),
    }

    # Unbudgeted: spend in expense categories that have no plan row this period
    all_spending = spending_by_category(conn, date_from, date_to)
    planned_ids = {r["account_id"] for r in plan_rows}
    unbudgeted = sum(
        r["spent_minor"] for r in all_spending if r["account_id"] not in planned_ids
    )

    return {
        "period": period,
        "days_elapsed": days_el,
        "days_in_month": days_in,
        "rows": result_rows,
        "totals": totals,
        "unbudgeted_minor": unbudgeted,
    }
