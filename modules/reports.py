"""Natural-direction report totals.

Every figure in this module is expressed in the account's NATURAL direction:
an asset held, a liability owed, income earned, and expense spent are all
positive. Signed (debit-positive) balances are converted here via
``core.ledger.natural_balance`` / ``normal_side``; nothing is stored, all
totals are computed from the journal on every call.

Dependency direction: ``modules/reports`` -> ``modules/accounts``,
``core.ledger``, ``core.periods``, ``core.money``, ``core.db`` (allowed).
"""
from __future__ import annotations

import datetime

from core import periods
from core.db import q
from core.ledger import balances, normal_side
from core.money import allocate
from core.periods import add_months, month_range, period_of, validate_date

# The five account types, in chart-of-accounts presentation order.
_TYPES = ("asset", "liability", "equity", "income", "expense")


def _natural(account_type: str, signed_minor: int) -> int:
    """Convert a debit-positive signed total into the account's natural direction.

    ``core.ledger.natural_balance`` takes a connection and an account id; this
    module only ever has a type and an already-summed figure, so the conversion
    is done here from ``normal_side``.
    """
    if normal_side(account_type) == "credit":
        return -signed_minor
    return signed_minor


def _all_accounts(conn) -> list:
    """Every account, archived included — reporting must never lose a posting."""
    return q(
        conn,
        "SELECT id, code, name, type, subtype, is_liquid, essential, resolve_key, archived"
        " FROM account"
        " ORDER BY type, sort_order, id",
    )


def _windowed_signed(conn, date_from: str, date_to: str) -> dict[int, int]:
    """Per-account signed (debit - credit) total within the date window."""
    rows = q(
        conn,
        "SELECT jl.account_id,"
        " COALESCE(SUM(jl.debit_minor), 0)"
        " - COALESCE(SUM(jl.credit_minor), 0) AS signed_minor"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " WHERE je.entry_date >= :df AND je.entry_date <= :dt"
        " GROUP BY jl.account_id",
        df=date_from,
        dt=date_to,
    )
    return {int(r["account_id"]): int(r["signed_minor"]) for r in rows}


def _windowed_gross(conn, date_from: str, date_to: str) -> dict[int, tuple[int, int]]:
    """Per-account gross (debit, credit) total inside the window."""
    rows = q(
        conn,
        "SELECT jl.account_id AS aid,"
        " COALESCE(SUM(jl.debit_minor), 0) AS dr,"
        " COALESCE(SUM(jl.credit_minor), 0) AS cr"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " WHERE je.entry_date >= :df AND je.entry_date <= :dt"
        " GROUP BY jl.account_id",
        df=date_from,
        dt=date_to,
    )
    return {int(r["aid"]): (int(r["dr"]), int(r["cr"])) for r in rows}


def net_worth(conn, as_of: str) -> dict:
    """Natural-direction totals as of a date (inclusive).

    Returns ``{'as_of', 'assets_minor', 'liabilities_minor', 'net_minor',
    'by_type': {type -> int}}`` where ``by_type`` holds the natural-direction
    total for each of the five types. ``assets_minor``/``liabilities_minor``
    are positive; a liability owed is positive.
    """
    validate_date(as_of)
    accs = _all_accounts(conn)
    bals = balances(conn, as_of)
    by_type = {t: 0 for t in _TYPES}
    for acc in accs:
        signed = bals.get(int(acc["id"]), 0)
        by_type[acc["type"]] += _natural(acc["type"], signed)
    assets = by_type["asset"]
    liabilities = by_type["liability"]
    return {
        "as_of": as_of,
        "assets_minor": assets,
        "liabilities_minor": liabilities,
        "net_minor": assets - liabilities,
        "by_type": by_type,
    }


def net_worth_trend(conn, date_from: str, date_to: str) -> list[dict]:
    """One point per month end, from the month containing ``date_from``
    through the month containing ``date_to`` (inclusive), ascending."""
    validate_date(date_from)
    validate_date(date_to)
    points: list[dict] = []
    cur = period_of(date_from)
    end = period_of(date_to)
    while cur <= end:
        month_end = month_range(cur)[1]
        nw = net_worth(conn, month_end)
        points.append(
            {
                "as_of": month_end,
                "assets_minor": nw["assets_minor"],
                "liabilities_minor": nw["liabilities_minor"],
                "net_minor": nw["net_minor"],
            }
        )
        cur = add_months(cur, 1)
    return points


def spending_by_category(conn, date_from: str, date_to: str) -> list[dict]:
    """Expense categories spent within the window, by account.

    ``spent_minor`` is the account's natural (debit-positive) total in the
    window. Only expense accounts with ``spent_minor > 0`` appear, sorted by
    ``spent_minor`` DESC. ``share_bp`` is each account's share of total spend
    in basis points, allocated with ``core.money.allocate`` so the shares sum
    to exactly 10000. Empty list when there is no spend.
    """
    validate_date(date_from)
    validate_date(date_to)
    windowed = _windowed_signed(conn, date_from, date_to)
    accs = _all_accounts(conn)
    entries: list[tuple[dict, int]] = []
    for acc in accs:
        if acc["type"] != "expense":
            continue
        spent = _natural("expense", windowed.get(int(acc["id"]), 0))
        if spent > 0:
            entries.append((acc, spent))
    if not entries:
        return []
    entries.sort(key=lambda t: t[1], reverse=True)
    shares = allocate(10000, [spent for _, spent in entries])
    return [
        {
            "account_id": int(acc["id"]),
            "code": acc["code"],
            "name": acc["name"],
            "essential": int(acc["essential"]),
            "spent_minor": spent,
            "share_bp": shares[i],
        }
        for i, (acc, spent) in enumerate(entries)
    ]


def income_vs_expense(conn, date_from: str, date_to: str) -> dict:
    """Income vs expense natural totals within the window.

    ``income_minor`` is the natural total of income accounts, ``expense_minor``
    of expense accounts, both in the window; ``net_minor = income - expense``.
    """
    validate_date(date_from)
    validate_date(date_to)
    windowed = _windowed_signed(conn, date_from, date_to)
    income = 0
    expense = 0
    for acc in _all_accounts(conn):
        signed = windowed.get(int(acc["id"]), 0)
        if acc["type"] == "income":
            income += _natural("income", signed)
        elif acc["type"] == "expense":
            expense += _natural("expense", signed)
    return {
        "date_from": date_from,
        "date_to": date_to,
        "income_minor": income,
        "expense_minor": expense,
        "net_minor": income - expense,
    }


def cashflow(conn, date_from: str, date_to: str) -> list[dict]:
    """Per-account cash movement for liquid assets and card liabilities.

    Natural direction throughout. For an asset, ``in_minor`` is money received
    (debits) and ``out_minor`` is money spent (credits). For a card,
    ``in_minor`` is a new charge (a credit — you owe more) and ``out_minor`` is
    a payment (a debit). ``closing == opening + net`` holds for every row, and
    a liquid account with no movement in the window still gets a row.
    """
    validate_date(date_from)
    validate_date(date_to)
    opening = balances(conn, _prev_day(date_from))
    gross = _windowed_gross(conn, date_from, date_to)
    rows: list[dict] = []
    for acc in _all_accounts(conn):
        is_liquid_asset = acc["type"] == "asset" and int(acc["is_liquid"]) == 1
        is_card = acc["type"] == "liability" and acc["subtype"] == "card"
        if not (is_liquid_asset or is_card):
            continue
        aid = int(acc["id"])
        open_bal = _natural(acc["type"], opening.get(aid, 0))
        dr, cr = gross.get(aid, (0, 0))
        money_in, money_out = (cr, dr) if is_card else (dr, cr)
        net = money_in - money_out
        rows.append(
            {
                "account_id": aid,
                "name": acc["name"],
                "opening_minor": open_bal,
                "in_minor": money_in,
                "out_minor": money_out,
                "net_minor": net,
                "closing_minor": open_bal + net,
            }
        )
    return rows


def account_balances(conn, as_of: str | None = None) -> list[dict]:
    """One row per account: natural ledger balance plus its latest snapshot.

    Every account appears, archived included — an archived account with
    postings is a legitimate state (P22), and hiding it here would make the
    dashboard's reconciliation count silently wrong. The ``archived`` flag
    lets the UI dim or filter them without the module deciding what to hide.

    ``balance_minor`` is in the account's natural direction. ``actual_minor``
    comes from the account's most recent snapshot on or before ``as_of``
    (``None`` when it has never been recorded); ``difference_minor`` is
    derived here as ``actual_minor - balance_minor`` — never stored.
    ``resolve_key`` is the account's stable resolution key
    (``opening`` / ``unreconciled`` / ``uncategorised``, or ``None``), so the
    UI never has to match a special account by its code. This is the only
    function in the module that reads ``balance_snapshot``.
    """
    if as_of is not None:
        validate_date(as_of)
    ref = datetime.date.fromisoformat(as_of or periods.today_local())
    bals = balances(conn, as_of)
    if as_of is None:
        snap_rows = q(
            conn,
            "SELECT account_id, actual_balance_minor, as_of_date,"
            "       adjustment_entry_id"
            " FROM balance_snapshot bs"
            " WHERE bs.as_of_date = (SELECT MAX(as_of_date) FROM balance_snapshot"
            "                        WHERE account_id = bs.account_id)",
        )
    else:
        snap_rows = q(
            conn,
            "SELECT account_id, actual_balance_minor, as_of_date,"
            "       adjustment_entry_id"
            " FROM balance_snapshot bs"
            " WHERE bs.as_of_date = (SELECT MAX(as_of_date) FROM balance_snapshot"
            "                        WHERE account_id = bs.account_id"
            "                          AND as_of_date <= :d)",
            d=as_of,
        )
    snaps = {
        int(r["account_id"]): (
            int(r["actual_balance_minor"]),
            r["as_of_date"],
            r["adjustment_entry_id"] is not None,
        )
        for r in snap_rows
    }
    rows: list[dict] = []
    for acc in _all_accounts(conn):
        aid = int(acc["id"])
        snap = snaps.get(aid)
        balance_minor = _natural(acc["type"], bals.get(aid, 0))
        days_since = None
        if snap is not None:
            days_since = (ref - datetime.date.fromisoformat(snap[1])).days
        rows.append(
            {
                "account_id": aid,
                "code": acc["code"],
                "name": acc["name"],
                "type": acc["type"],
                "subtype": acc["subtype"],
                "resolve_key": acc["resolve_key"],
                "normal_side": normal_side(acc["type"]),
                "is_liquid": bool(int(acc["is_liquid"])),
                "archived": bool(int(acc["archived"])),
                "balance_minor": balance_minor,
                "actual_minor": snap[0] if snap else None,
                "difference_minor": (snap[0] - balance_minor) if snap else None,
                "snapshot_date": snap[1] if snap else None,
                "adjusted": snap[2] if snap else False,
                "days_since": days_since,
                "stale": days_since is None or days_since > 31,
            }
        )
    return rows


def trial_balance(conn, as_of: str) -> list[dict]:
    """Every account with a line: gross debit/credit plus the natural balance.

    ``sum(dr_minor) == sum(cr_minor)`` — the internal proof that the journal
    balances at this date.
    """
    validate_date(as_of)
    rows = q(
        conn,
        "SELECT jl.account_id AS aid,"
        " COALESCE(SUM(jl.debit_minor), 0) AS dr,"
        " COALESCE(SUM(jl.credit_minor), 0) AS cr"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " WHERE je.entry_date <= :d"
        " GROUP BY jl.account_id",
        d=as_of,
    )
    gross = {int(r["aid"]): (int(r["dr"]), int(r["cr"])) for r in rows}
    accounts = {int(a["id"]): a for a in _all_accounts(conn)}
    out: list[dict] = []
    for aid, (dr, cr) in sorted(gross.items()):
        acc = accounts.get(aid)
        if acc is None:
            continue
        out.append(
            {
                "account_id": aid,
                "code": acc["code"],
                "name": acc["name"],
                "type": acc["type"],
                "normal_side": normal_side(acc["type"]),
                "dr_minor": dr,
                "cr_minor": cr,
                "balance_minor": _natural(acc["type"], dr - cr),
            }
        )
    return out


def _prev_day(date_str: str) -> str:
    """The calendar day before ``date_str`` (ISO date string)."""
    from datetime import date, timedelta

    y, m, d = (int(x) for x in date_str.split("-"))
    prev = date(y, m, d) - timedelta(days=1)
    return prev.isoformat()
