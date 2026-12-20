"""Recurring items — schedule, committed remaining, idempotent post.

Dependency direction: modules/recurring → modules/transactions, modules/accounts,
core.db, core.errors, core.money, core.periods.
"""
from __future__ import annotations

import sqlite3

from core.db import cursor_id, execute, q, q1, tx
from core.errors import ValidationError
from core.periods import days_in_month
from modules.transactions import create_with_result


def list_recurring(conn: sqlite3.Connection, active_only: bool = True) -> list[dict]:
    """Return recurring items ordered by day_of_month, id.

    When *active_only* is True (the default) only active rows are returned.
    """
    if active_only:
        rows = q(
            conn,
            "SELECT * FROM recurring WHERE active = 1 ORDER BY day_of_month, id",
        )
    else:
        rows = q(
            conn,
            "SELECT * FROM recurring ORDER BY day_of_month, id",
        )
    return [
        {
            "id": int(r["id"]),
            "description": r["description"],
            "kind": r["kind"],
            "amount_minor": int(r["amount_minor"]),
            "interest_minor": int(r["interest_minor"]),
            "day_of_month": int(r["day_of_month"]),
            "from_account_id": int(r["from_account_id"])
                if r["from_account_id"] is not None else None,
            "to_account_id": int(r["to_account_id"])
                if r["to_account_id"] is not None else None,
            "category_account_id": int(r["category_account_id"])
                if r["category_account_id"] is not None else None,
            "active": int(r["active"]),
            "start_period": r["start_period"],
            "end_period": r["end_period"],
        }
        for r in rows
    ]


def create(
    conn: sqlite3.Connection,
    *,
    description: str | None = None,
    kind: str | None = None,
    amount_minor: int | None = None,
    day_of_month: int | None = None,
    interest_minor: int = 0,
    from_account_id: int | None = None,
    to_account_id: int | None = None,
    category_account_id: int | None = None,
    active: int = 1,
    start_period: str | None = None,
    end_period: str | None = None,
) -> int:
    """Insert a recurring item and return its id.

    Required fields (raises ``ValidationError`` if absent/invalid):

    * ``description`` — non-empty after strip
    * ``kind`` — one of ``expense|income|transfer|loan_payment``
    * ``amount_minor`` — positive int (not bool)
    * ``day_of_month`` — int in 1..31

    Optional fields validate when present:

    * ``interest_minor`` — int >= 0, and for ``loan_payment`` must be < amount
    * ``start_period`` / ``end_period`` — valid ``'YYYY-MM'`` strings, and
      ``start_period <= end_period`` when both are given
    * account ids — must exist and be valid for the kind

    Everything else is stored as-is (including ``None`` for optional account refs).
    """
    # --- validate kind ---
    if kind not in ("expense", "income", "transfer", "loan_payment"):
        raise ValidationError("bad_kind")

    # --- validate amount_minor ---
    if amount_minor is None or not isinstance(amount_minor, int) \
            or isinstance(amount_minor, bool) or amount_minor <= 0:
        raise ValidationError("bad_amount")

    # --- validate day_of_month ---
    if day_of_month is None or not isinstance(day_of_month, int) \
            or isinstance(day_of_month, bool) or not (1 <= day_of_month <= 31):
        raise ValidationError("bad_day")

    # --- validate interest_minor ---
    if not isinstance(interest_minor, int) or isinstance(interest_minor, bool) \
            or interest_minor < 0:
        raise ValidationError("bad_interest")
    if kind == "loan_payment" and interest_minor >= amount_minor:
        raise ValidationError("bad_interest")

    # --- validate description ---
    if description is None or not description.strip():
        raise ValidationError("bad_description")

    # --- validate periods (when given) ---
    if start_period is not None:
        days_in_month(start_period)
    if end_period is not None:
        days_in_month(end_period)
    if start_period is not None and end_period is not None \
            and start_period > end_period:
        raise ValidationError("bad_period")

    # --- validate accounts against the kind (same rules as a one-off entry) ---
    from modules.transactions import build_lines
    try:
        build_lines(
            conn,
            kind,
            amount_minor,
            from_account_id=from_account_id,
            to_account_id=to_account_id,
            category_account_id=category_account_id,
            interest_minor=interest_minor,
        )
    except ValidationError as exc:
        # Re-raise with the specific code (e.g. wrong_account_type) rather than
        # a generic bad_account, so the API caller gets an actionable message.
        raise ValidationError(exc.code) from None

    with tx(conn):
        cur = execute(
            conn,
            (
                "INSERT INTO recurring"
                "  (description, kind, amount_minor, interest_minor,"
                "   day_of_month, from_account_id, to_account_id,"
                "   category_account_id, active, start_period, end_period)"
                " VALUES (:description, :kind, :amount_minor, :interest_minor,"
                "         :day_of_month, :from_account_id, :to_account_id,"
                "         :category_account_id, :active, :start_period, :end_period)"
            ),
            description=description.strip(),
            kind=kind,
            amount_minor=amount_minor,
            interest_minor=interest_minor,
            day_of_month=day_of_month,
            from_account_id=from_account_id,
            to_account_id=to_account_id,
            category_account_id=category_account_id,
            active=active,
            start_period=start_period,
            end_period=end_period,
        )
        return cursor_id(cur)


def committed_remaining(conn: sqlite3.Connection, period: str, today_day: int) -> int:
    """Sum of ``amount_minor`` over active items still to come this month.

    Excludes ``income`` items (they don't consume spending freedom).
    Includes transfers because moving to savings constrains liquid cash.

    An item whose ``source_key`` ``recurring_{id}_{period}`` is already in
    ``journal_entry`` has been posted this period, so it is no longer a
    future commitment even if its ``day_of_month`` has not arrived yet.
    """
    days_in_month(period)  # validates period format

    rows = q(
        conn,
        (
            "SELECT r.id, r.amount_minor FROM recurring r"
            " WHERE r.active = 1"
            " AND (r.start_period IS NULL OR r.start_period <= :p)"
            " AND (r.end_period IS NULL OR r.end_period >= :p)"
            " AND r.day_of_month >= :td"
            " AND r.kind IN ('expense', 'loan_payment', 'transfer')"
        ),
        p=period,
        td=today_day,
    )
    total = 0
    for r in rows:
        rid = int(r["id"])
        sk = "recurring_%d_%s" % (rid, period)
        posted = q1(conn, "SELECT 1 FROM journal_entry WHERE source_key = :sk", sk=sk)
        if posted is None:
            total += int(r["amount_minor"])
    return total


def post_due(conn: sqlite3.Connection, period: str, today_day: int) -> list[dict]:
    """Post journal entries for every recurring item due on or before *today_day*.

    The entry date is the item's ``day_of_month`` clamped to the last day of the
    month (e.g. day 31 in February posts on the 28th/29th).  Idempotency is
    provided by the ``source_key`` uniqueness in the ledger — re-calling returns
    ``already_posted=True`` for items already posted in this period.

    Returns a list of ``{'recurring_id', 'entry_id', 'already_posted'}`` dicts,
    ordered by the item's ``day_of_month, id``.
    """
    days_in_month(period)  # validates period format

    days = days_in_month(period)

    items = q(
        conn,
        (
            "SELECT * FROM recurring"
            " WHERE active = 1"
            " AND (start_period IS NULL OR start_period <= :p)"
            " AND (end_period IS NULL OR end_period >= :p)"
            " AND day_of_month <= :td"
            " ORDER BY day_of_month, id"
        ),
        p=period,
        td=today_day,
    )

    results: list[dict] = []
    for item in items:
        rid = int(item["id"])
        dm = int(item["day_of_month"])
        eff_dm = min(dm, days)
        entry_date = f"{period}-{eff_dm:02d}"

        source_key = f"recurring_{rid}_{period}"

        # One transaction per item: post() inserts the entry and then its lines,
        # so without a tx a crash between them would leave an entry with no lines.
        with tx(conn):
            post_result = create_with_result(
                conn,
                kind=item["kind"],
                entry_date=entry_date,
                description=item["description"],
                amount_minor=int(item["amount_minor"]),
                source_key=source_key,
                source_type="recurring",
                interest_minor=int(item["interest_minor"]),
                from_account_id=item["from_account_id"],
                to_account_id=item["to_account_id"],
                category_account_id=item["category_account_id"],
            )

        results.append({
            "recurring_id": rid,
            "entry_id": post_result.entry_id,
            "already_posted": post_result.already_posted,
        })

    return results
