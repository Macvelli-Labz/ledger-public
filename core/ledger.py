"""Double-entry ledger — post, reverse, balance, and journal helpers.

No transaction boundary here: ``post()`` and ``reverse()`` run inside the
caller's ``tx()`` so a document and its journal entry commit atomically.
"""
from __future__ import annotations

import datetime
import sqlite3
from dataclasses import dataclass

from core.db import cursor_id, execute, q, q1
from core.errors import (
    ConflictError,
    LockedPeriodError,
    NotFoundError,
    ValidationError,
)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Line:
    account_id: int
    debit_minor: int = 0
    credit_minor: int = 0
    memo: str | None = None


@dataclass(frozen=True)
class Entry:
    entry_date: str
    description: str
    lines: tuple[Line, ...]
    source_type: str = "manual"
    source_id: int | None = None
    source_key: str | None = None
    reverses_entry_id: int | None = None


@dataclass(frozen=True)
class PostResult:
    entry_id: int
    already_posted: bool


# ---------------------------------------------------------------------------
# Business helpers
# ---------------------------------------------------------------------------

def normal_side(account_type: str) -> str:
    """Return the normal side for an account type.

    ``'debit'`` for *asset* and *expense*.
    ``'credit'`` for *liability*, *equity*, and *income*.
    Raises ``ValidationError`` for anything else.
    """
    if account_type in ("asset", "expense"):
        return "debit"
    if account_type in ("liability", "equity", "income"):
        return "credit"
    raise ValidationError("bad_account_type")


# ---------------------------------------------------------------------------
# post()
# ---------------------------------------------------------------------------

def post(conn: sqlite3.Connection, entry: Entry) -> PostResult:
    """Validate and insert a journal entry.

    Runs inside the caller's ``tx()`` — does **not** commit or begin a
    transaction itself.

    Raises on the first failed check; nothing is written.
    """
    # Check 1 — every line is valid debit XOR credit
    _validate_lines(entry.lines)

    # Check 2 — entry_date is a real calendar date
    _validate_date(entry.entry_date)

    # Check 3 — entry_date must be strictly greater than lock_date
    _check_lock_date(conn, entry.entry_date)

    # Check 4 — all account_ids exist and are not archived
    _validate_accounts(conn, entry.lines)

    # Check 5 — balanced and non-zero
    _validate_balance(entry.lines)

    # Check 6 — source_key present and idempotency
    source_key = entry.source_key
    if source_key is None:
        raise ValidationError("missing_source_key")

    existing = q1(
        conn,
        "SELECT id FROM journal_entry WHERE source_key = :key",
        key=source_key,
    )
    if existing is not None:
        return PostResult(entry_id=int(existing["id"]), already_posted=True)

    # Insert the entry and lines (caller's tx)
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    cur = execute(
        conn,
        (
            "INSERT INTO journal_entry"
            "  (entry_date, description, source_type, source_id,"
            "   source_key, reverses_entry_id, created_at)"
            " VALUES (:date, :desc, :stype, :sid, :skey, :rev, :now)"
        ),
        date=entry.entry_date,
        desc=entry.description,
        stype=entry.source_type,
        sid=entry.source_id,
        skey=source_key,
        rev=entry.reverses_entry_id,
        now=now,
    )
    new_id = cursor_id(cur)

    for line in entry.lines:
        execute(
            conn,
            (
                "INSERT INTO journal_line"
                "  (entry_id, account_id, debit_minor, credit_minor, memo)"
                " VALUES (:eid, :aid, :dr, :cr, :memo)"
            ),
            eid=new_id,
            aid=line.account_id,
            dr=line.debit_minor,
            cr=line.credit_minor,
            memo=line.memo,
        )

    return PostResult(entry_id=new_id, already_posted=False)


# ---------------------------------------------------------------------------
# reverse()
# ---------------------------------------------------------------------------

def reverse(conn: sqlite3.Connection, entry_id: int, reason: str) -> int:
    """Create a reversing entry for *entry_id* and return its id.

    All six post-checks apply to the reversal too (lock date, balanced, …).
    """
    orig = q1(
        conn,
        "SELECT * FROM journal_entry WHERE id = :id",
        id=entry_id,
    )
    if orig is None:
        raise NotFoundError("entry_not_found")

    # Cannot reverse a reversal
    if orig["reverses_entry_id"] is not None:
        raise ConflictError("cannot_reverse_reversal")

    # Already reversed?
    if (
        q1(
            conn,
            "SELECT id FROM journal_entry WHERE source_key = :skey",
            skey=f"reverse_{entry_id}",
        )
        is not None
    ):
        raise ConflictError("already_reversed")

    # Load original lines
    orig_lines = q(
        conn,
        "SELECT * FROM journal_line WHERE entry_id = :eid ORDER BY id",
        eid=entry_id,
    )

    # Build reversed lines (swap debit / credit)
    rev_lines: tuple[Line, ...] = tuple(
        Line(
            account_id=int(row["account_id"]),
            debit_minor=int(row["credit_minor"]) if int(row["credit_minor"]) > 0 else 0,
            credit_minor=int(row["debit_minor"]) if int(row["debit_minor"]) > 0 else 0,
            memo=reason,
        )
        for row in orig_lines
    )

    rev_entry = Entry(
        entry_date=orig["entry_date"],
        description="Reversal: " + orig["description"],
        lines=rev_lines,
        source_type="reversal",
        source_id=entry_id,
        source_key=f"reverse_{entry_id}",
        reverses_entry_id=entry_id,
    )

    result = post(conn, rev_entry)
    return result.entry_id


# ---------------------------------------------------------------------------
# balance helpers
# ---------------------------------------------------------------------------

def balance(
    conn: sqlite3.Connection, account_id: int, as_of: str | None = None
) -> int:
    """Debit-positive signed balance for one account.

    Missing account raises ``NotFoundError('account_not_found')``.
    """
    # Verify account exists
    acc = q1(conn, "SELECT id FROM account WHERE id = :aid", aid=account_id)
    if acc is None:
        raise NotFoundError("account_not_found")

    if as_of:
        where_clause = "jl.account_id = :aid AND je.entry_date <= :as_of"
        row = q1(
            conn,
            (
                "SELECT"
                "  COALESCE(SUM(jl.debit_minor), 0)"
                "  - COALESCE(SUM(jl.credit_minor), 0) AS bal"
                " FROM journal_line jl"
                " JOIN journal_entry je ON je.id = jl.entry_id"
                f" WHERE {where_clause}"
            ),
            aid=account_id,
            as_of=as_of,
        )
    else:
        row = q1(
            conn,
            (
                "SELECT"
                "  COALESCE(SUM(jl.debit_minor), 0)"
                "  - COALESCE(SUM(jl.credit_minor), 0) AS bal"
                " FROM journal_line jl"
                " JOIN journal_entry je ON je.id = jl.entry_id"
                " WHERE jl.account_id = :aid"
            ),
            aid=account_id,
        )
    if row is None:
        raise NotFoundError("account_not_found")
    return int(row["bal"])


def natural_balance(
    conn: sqlite3.Connection, account_id: int, as_of: str | None = None
) -> int:
    """Balance expressed on the account's normal side (always non-negative on that side).

    For credit-normal accounts (liability/equity/income) the signed value is
    flipped so a credit balance reads positive.
    """
    acc = q1(
        conn, "SELECT type FROM account WHERE id = :aid", aid=account_id
    )
    if acc is None:
        raise NotFoundError("account_not_found")

    acct_type = acc["type"]
    signed = balance(conn, account_id, as_of=as_of)
    ns = normal_side(acct_type)
    if ns == "credit":
        return -signed
    return signed


def balances(
    conn: sqlite3.Connection, as_of: str | None = None
) -> dict[int, int]:
    """{account_id: debit_positive_signed} for every account with at least one line."""
    if as_of:
        where_clause = "je.entry_date <= :as_of"
        rows = q(
            conn,
            (
                "SELECT jl.account_id AS aid,"
                "  COALESCE(SUM(jl.debit_minor), 0)"
                "  - COALESCE(SUM(jl.credit_minor), 0) AS bal"
                " FROM journal_line jl"
                " JOIN journal_entry je ON je.id = jl.entry_id"
                f" WHERE {where_clause}"
                " GROUP BY jl.account_id"
            ),
            as_of=as_of,
        )
    else:
        rows = q(
            conn,
            (
                "SELECT jl.account_id AS aid,"
                "  COALESCE(SUM(jl.debit_minor), 0)"
                "  - COALESCE(SUM(jl.credit_minor), 0) AS bal"
                " FROM journal_line jl"
                " JOIN journal_entry je ON je.id = jl.entry_id"
                " GROUP BY jl.account_id"
            ),
        )
    return {int(r["aid"]): int(r["bal"]) for r in rows}


def entry_lines(conn: sqlite3.Connection, entry_id: int) -> list[sqlite3.Row]:
    """The entry's lines, ordered by id."""
    return q(
        conn,
        "SELECT * FROM journal_line WHERE entry_id = :eid ORDER BY id",
        eid=entry_id,
    )


# ---------------------------------------------------------------------------
# Internal validators
# ---------------------------------------------------------------------------

def _validate_lines(lines: tuple[Line, ...]) -> None:
    for line in lines:
        dr, cr = line.debit_minor, line.credit_minor
        # Money is an integer, always. A float here would be stored as REAL by
        # SQLite and silently break the sen invariant (AGENTS §1), so reject a
        # non-int amount before any comparison or insert. `type(x) is int`
        # also excludes bool, which is an int subclass.
        if (
            type(line.account_id) is not int
            or type(dr) is not int
            or type(cr) is not int
        ):
            raise ValidationError("bad_line")
        if dr < 0 or cr < 0:
            raise ValidationError("bad_line")
        if dr == 0 and cr == 0:
            raise ValidationError("bad_line")
        if dr > 0 and cr > 0:
            raise ValidationError("bad_line")


def _validate_date(date_str: str) -> None:
    from core.periods import validate_date
    validate_date(date_str)


def _check_lock_date(conn: sqlite3.Connection, entry_date: str) -> None:
    row = q1(conn, "SELECT value FROM setting WHERE key = 'lock_date'")
    lock_date = row["value"] if row else "0000-00-00"
    if entry_date <= lock_date:
        raise LockedPeriodError("locked_period")


def _validate_accounts(conn: sqlite3.Connection, lines: tuple[Line, ...]) -> None:
    """Check every account_id exists and none is archived."""
    for line in lines:
        acc = q1(
            conn,
            "SELECT id, archived FROM account WHERE id = :aid",
            aid=line.account_id,
        )
        if acc is None:
            raise ValidationError("unknown_account")
        if acc["archived"]:
            raise ConflictError("archived_account")


def _validate_balance(lines: tuple[Line, ...]) -> None:
    total_dr = sum(l.debit_minor for l in lines)
    total_cr = sum(l.credit_minor for l in lines)
    if total_dr != total_cr:
        raise ValidationError("unbalanced")
    if total_dr == 0:
        raise ValidationError("unbalanced")
