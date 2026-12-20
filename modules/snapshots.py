"""Balance snapshots — record observed balances, adjust differences.

``record`` stores one observation per (account, date) and, when asked, posts
a single adjustment entry that moves the difference between the account and
the ``unreconciled`` offset account.  ``status`` recomputes ledger balances
on every call — nothing derived is ever stored.
"""
from __future__ import annotations

import datetime
import sqlite3

from core import periods
from core.db import cursor_id, execute, q, q1, tx
from core.errors import ConflictError, ValidationError
from core.ledger import Entry, Line, natural_balance, normal_side, post
from core.periods import validate_date
from modules.accounts import resolve as _resolve


# ---------------------------------------------------------------------------
# record()
# ---------------------------------------------------------------------------

def record(
    conn: sqlite3.Connection,
    account_id: int,
    as_of_date: str,
    actual_minor: int,
    adjust: bool = False,
    note: str | None = None,
) -> dict:
    """Record one balance observation for an asset or liability account.

    All writes run inside a single ``tx()`` opened here.  ``post`` shares the
    same connection and opens no transaction of its own.  Returns a dict with
    the stored facts plus the ledger figure and difference computed at record
    time — the derived values are computed, never persisted.  All money ``int``.
    """
    with tx(conn):
        return _record_in_tx(
            conn, account_id, as_of_date, actual_minor, adjust, note
        )


def _record_in_tx(
    conn, account_id, as_of_date, actual_minor, adjust, note
) -> dict:
    # Step 1 — the account must exist and be asset or liability; the amount
    # must be a real int (bool is an int subclass and is rejected).
    acc = q1(
        conn,
        "SELECT id, type, name FROM account WHERE id = :aid",
        aid=account_id,
    )
    if acc is None or acc["type"] not in ("asset", "liability"):
        raise ValidationError("wrong_account_type")
    if type(actual_minor) is not int:
        raise ValidationError("bad_amount")

    # Step 2 — a real date, not before this account's latest snapshot.
    validate_date(as_of_date)
    newest = q1(
        conn,
        (
            "SELECT as_of_date FROM balance_snapshot"
            " WHERE account_id = :aid"
            " ORDER BY as_of_date DESC, id DESC LIMIT 1"
        ),
        aid=account_id,
    )
    if newest is not None and as_of_date < newest["as_of_date"]:
        raise ConflictError("backdated_snapshot")

    # Step 3 — a same-date row: an adjusted one is frozen; an unadjusted
    # observation may be corrected (deleted and re-recorded).
    existing = q1(
        conn,
        (
            "SELECT id, adjustment_entry_id FROM balance_snapshot"
            " WHERE account_id = :aid AND as_of_date = :date"
        ),
        aid=account_id,
        date=as_of_date,
    )
    if existing is not None:
        if existing["adjustment_entry_id"] is not None:
            raise ConflictError("snapshot_already_adjusted")
        execute(
            conn,
            "DELETE FROM balance_snapshot WHERE id = :id",
            id=int(existing["id"]),
        )

    # Step 4 — the ledger figure on the account's natural side, and the gap.
    ledger_before = natural_balance(conn, account_id, as_of_date)
    difference = actual_minor - ledger_before

    # Step 5 — post the adjustment only when asked and there is a difference.
    adjustment_entry_id: int | None = None
    if adjust and difference != 0:
        adjustment_entry_id = _post_adjustment(conn, acc, as_of_date, difference)

    # Step 6 — store the facts; the derived difference is never persisted.
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    cur = execute(
        conn,
        (
            "INSERT INTO balance_snapshot"
            "  (account_id, as_of_date, actual_balance_minor,"
            "   adjustment_entry_id, note, created_at)"
            " VALUES (:aid, :date, :actual, :adj, :note, :now)"
        ),
        aid=account_id,
        date=as_of_date,
        actual=actual_minor,
        adj=adjustment_entry_id,
        note=note,
        now=now,
    )
    return {
        "id": cursor_id(cur),
        "account_id": account_id,
        "as_of_date": as_of_date,
        "actual_balance_minor": int(actual_minor),
        "ledger_balance_minor": int(ledger_before),
        "difference_minor": int(difference),
        "adjustment_entry_id": adjustment_entry_id,
        "note": note,
        "created_at": now,
    }


def _post_adjustment(conn, acc, as_of_date: str, difference: int) -> int:
    """Post the four-case adjustment entry and return its id.

    The difference goes on the account's normal side; the offset always
    lands on ``unreconciled`` on the other side.  A negative difference
    swaps the sides.
    """
    unrecon_id = _resolve(conn, "unreconciled")
    amount = abs(difference)
    if (normal_side(acc["type"]) == "debit") == (difference > 0):
        lines = (
            Line(account_id=int(acc["id"]), debit_minor=amount),
            Line(account_id=unrecon_id, credit_minor=amount),
        )
    else:
        lines = (
            Line(account_id=unrecon_id, debit_minor=amount),
            Line(account_id=int(acc["id"]), credit_minor=amount),
        )
    entry = Entry(
        entry_date=as_of_date,
        description=f"Snapshot adjustment: {acc['name']} {as_of_date}",
        lines=lines,
        source_type="balance_snapshot",
        source_key=f"snapshot_{acc['id']}_{as_of_date}",
    )
    return post(conn, entry).entry_id


# ---------------------------------------------------------------------------
# latest()
# ---------------------------------------------------------------------------

def latest(conn: sqlite3.Connection, account_id: int,
           as_of: str | None = None) -> sqlite3.Row | None:
    """The most recent snapshot row for the account on or before *as_of*.

    ``as_of`` defaults to no filter (the true latest). ``status()`` passes
    the view date so a historical view never sees a future snapshot.
    """
    if as_of is not None:
        return q1(
            conn,
            (
                "SELECT * FROM balance_snapshot"
                " WHERE account_id = :aid AND as_of_date <= :as_of"
                " ORDER BY as_of_date DESC, id DESC LIMIT 1"
            ),
            aid=account_id,
            as_of=as_of,
        )
    return q1(
        conn,
        (
            "SELECT * FROM balance_snapshot WHERE account_id = :aid"
            " ORDER BY as_of_date DESC, id DESC LIMIT 1"
        ),
        aid=account_id,
    )


# ---------------------------------------------------------------------------
# status()
# ---------------------------------------------------------------------------

def status(
    conn: sqlite3.Connection, as_of: str | None = None, stale_days: int = 31
) -> list[dict]:
    """Latest snapshot per non-archived asset/liability account.

    ``ledger_minor`` and ``difference_minor`` are derived on every call —
    never stored.  Ordered by ``type, code``.  ``as_of`` defaults to today
    in the user's local timezone (:func:`core.periods.today_local`).
    """
    if as_of is None:
        as_of = periods.today_local()
    validate_date(as_of)
    ref = datetime.date.fromisoformat(as_of)

    accounts = q(
        conn,
        (
            "SELECT * FROM account"
            " WHERE type IN ('asset', 'liability') AND archived = 0"
            " ORDER BY type, code"
        ),
    )

    out: list[dict] = []
    for acc in accounts:
        acc_id = int(acc["id"])
        snap = latest(conn, acc_id, as_of)
        ledger_minor = natural_balance(conn, acc_id, as_of)
        actual_minor: int | None = None
        difference_minor: int | None = None
        snap_date: str | None = None
        days_since: int | None = None
        if snap is not None:
            actual_minor = int(snap["actual_balance_minor"])
            difference_minor = actual_minor - ledger_minor
            snap_date = snap["as_of_date"]
            days_since = (
                ref - datetime.date.fromisoformat(snap["as_of_date"])
            ).days
        out.append(
            {
                "account_id": acc_id,
                "code": acc["code"],
                "name": acc["name"],
                "subtype": acc["subtype"],
                "type": acc["type"],
                "normal_side": normal_side(acc["type"]),
                "ledger_minor": ledger_minor,
                "actual_minor": actual_minor,
                "difference_minor": difference_minor,
                "as_of_date": snap_date,
                "days_since": days_since,
                "stale": days_since is None or days_since > stale_days,
            }
        )
    return out
