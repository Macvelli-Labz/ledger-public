"""Goal CRUD — the only place that writes to the ``goal`` table.

Dependency direction: modules/goals -> core.periods, core.db, core.errors,
core.ledger.
"""
from __future__ import annotations

import datetime
import sqlite3

from core import periods
from core.db import cursor_id, execute, q, tx
from core.errors import NotFoundError, ValidationError
from core.ledger import natural_balance


def list_goals(
    conn: sqlite3.Connection,
    today: str | None = None,
) -> list[dict]:
    """Return all goals with derived fields, ordered by id.

    * ``saved_minor`` — natural balance of the goal account as of *today*.
    * ``months_remaining`` — months from *today* to ``target_date``, floored at
      0 (a past target is 0); ``None`` when ``target_date`` is null.
    * ``today`` defaults to :func:`core.periods.today_local` — the user's
      calendar date, the same clock every user-day default uses.
    """
    if today is None:
        today = periods.today_local()

    rows = q(
        conn,
        "SELECT id, name, account_id, target_minor,"
        " monthly_planned_minor, status, created_at, target_date"
        " FROM goal ORDER BY id",
    )
    out: list[dict] = []
    for r in rows:
        goal_id = int(r["id"])
        account_id = int(r["account_id"])
        saved_minor = int(
            natural_balance(conn, account_id, as_of=today)
        )

        tdate = r["target_date"]
        months_remaining: int | None = None
        if tdate is not None:
            target = datetime.date.fromisoformat(tdate)
            today_dt = datetime.date.fromisoformat(today)
            mr = (target.year * 12 + target.month) - (
                today_dt.year * 12 + today_dt.month
            )
            months_remaining = max(mr, 0)

        out.append({
            "goal_id": goal_id,
            "name": r["name"],
            "account_id": account_id,
            "target_minor": int(r["target_minor"]),
            "monthly_planned_minor": int(r["monthly_planned_minor"]),
            "status": r["status"],
            "created_at": r["created_at"],
            "target_date": tdate,
            "saved_minor": saved_minor,
            "months_remaining": months_remaining,
        })
    return out


def create(
    conn: sqlite3.Connection,
    *,
    name: str,
    account_id: int,
    target_minor: int,
    monthly_planned_minor: int = 0,
    target_date: str | None = None,
    status: str = "active",
) -> int:
    """Insert a goal and return its id."""
    if not isinstance(target_minor, int) or isinstance(target_minor, bool) \
            or target_minor <= 0:
        raise ValidationError("bad_goal")
    if status not in ("active", "done", "paused"):
        raise ValidationError("bad_status")
    if monthly_planned_minor is None or not isinstance(monthly_planned_minor, int) \
            or isinstance(monthly_planned_minor, bool) or monthly_planned_minor < 0:
        raise ValidationError("bad_goal")

    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with tx(conn):
        cur = execute(
            conn,
            (
                "INSERT INTO goal"
                " (name, account_id, target_minor, monthly_planned_minor,"
                "  target_date, status, created_at)"
                " VALUES (:name, :aid, :targ, :mplan, :tdate, :st, :created)"
            ),
            name=name,
            aid=account_id,
            targ=target_minor,
            mplan=monthly_planned_minor,
            tdate=target_date,
            st=status,
            created=now,
        )
        return cursor_id(cur)


def update(conn: sqlite3.Connection, goal_id: int, **fields) -> None:
    """Update a goal's columns.

    An explicit null for a NOT NULL field (``name``, ``account_id``,
    ``target_minor``) is rejected with ``bad_goal`` — the route forwards
    ``exclude_unset`` fields, so ``{"name": null}`` would otherwise become
    ``UPDATE goal SET name = NULL`` and a 500.  ``target_date`` stays
    nullable (clearing a date is legitimate); ``status`` keeps its own
    validation.  An empty update is a no-op (no SQL is built).
    """
    allowed = ("account_id", "name", "target_minor", "monthly_planned_minor",
               "target_date", "status")
    for key in fields:
        if key not in allowed:
            raise ValidationError("bad_goal")

    for key in ("name", "account_id", "target_minor", "monthly_planned_minor"):
        if key in fields and fields[key] is None:
            raise ValidationError("bad_goal")

    if "status" in fields:
        if fields["status"] not in ("active", "done", "paused"):
            raise ValidationError("bad_status")
    if "target_minor" in fields:
        v = fields["target_minor"]
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ValidationError("bad_goal")
    if "monthly_planned_minor" in fields:
        v = fields["monthly_planned_minor"]
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise ValidationError("bad_goal")
    if "target_date" in fields and fields["target_date"] is not None:
        try:
            datetime.date.fromisoformat(fields["target_date"])
        except (ValueError, TypeError):
            raise ValidationError("bad_date") from None
    if "name" in fields:
        n = fields["name"]
        if not isinstance(n, str) or not n.strip():
            raise ValidationError("bad_goal")
    if "account_id" in fields:
        aid = fields["account_id"]
        if not isinstance(aid, int) or isinstance(aid, bool) or aid <= 0:
            raise ValidationError("bad_goal")
        from modules import accounts as accounts_mod
        if accounts_mod.get(conn, aid) is None:
            raise ValidationError("unknown_account")

    if not fields:
        # No fields to update — validate the goal exists, then return.
        with tx(conn):
            existing = q(
                conn,
                "SELECT id FROM goal WHERE id = :gid",
                gid=goal_id,
            )
            if not existing:
                raise NotFoundError("goal_not_found")
        return

    with tx(conn):
        existing = q(
            conn,
            "SELECT id FROM goal WHERE id = :gid",
            gid=goal_id,
        )
        if not existing:
            raise NotFoundError("goal_not_found")

        # Build param dict: gid for WHERE, plus field values as :field
        params = {"gid": goal_id}
        sets = []
        for k, v in fields.items():
            sets.append(f"{k} = :{k}")
            params[k] = v

        sql = f"UPDATE goal SET {', '.join(sets)} WHERE id = :gid"
        execute(conn, sql, **params)
