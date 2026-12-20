"""Terminal entry — the fast path.

Nine commands that call **the same modules as the API**, so both paths obey the
same rules and neither writes the journal directly (Architecture §6.1):

    expense   income   transfer   loan   balance   list   show   reverse   today

Amounts on the command line are decimal strings (``45.00``), parsed with
:func:`core.money.from_decimal_str`. Never sen, never a float.

Accounts are given by **code** (``1000``) or **resolve_key** (``unreconciled``);
a typo fails loudly instead of inventing an account.

``--ref`` makes a command idempotent: ``source_key = 'client_<ref>'``, so a
retry after a timeout — or the same line pasted twice — prints
``already_posted`` and posts nothing. That is the whole reason the flag exists:
a duplicated expense balances perfectly and is invisible on every report.

Exit 0 on success, 1 on a validation error, with the error ``code`` printed and
no traceback for an expected error.
"""
from __future__ import annotations

import argparse
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

# Windows consoles default to cp1252; cmd_today prints em-dashes and
# U+2212 minus signs. Reconfigure stdout so those never raise
# UnicodeEncodeError on a default shell.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from core import periods  # noqa: E402
from core.db import connect, tx, q1  # noqa: E402
from core.errors import AppError, NotFoundError  # noqa: E402
from core.ledger import reverse as ledger_reverse  # noqa: E402
from core.money import fmt, from_decimal_str  # noqa: E402
from core.periods import period_of, validate_date  # noqa: E402
from modules import accounts, budget, planner, snapshots  # noqa: E402
from modules import transactions  # noqa: E402

# Resolve against the repo root, not the CWD: a CWD-relative default would
# open (or create) the wrong database when the tool runs from elsewhere.
DEFAULT_DB = os.path.join(_REPO, "data", "personal.db")


# ------------------------------------------------------------------ helpers


def db_path_from_env() -> str:
    return os.environ.get("PF_DB") or DEFAULT_DB


def _today() -> str:
    """Today, in the user's local timezone.

    The CLI and the server now share one clock: every user-day default in the
    app resolves through :func:`core.periods.today_local`, so a late-evening
    entry cannot land in "tomorrow" on one screen and "today" on the other.
    (Malaysia is UTC+8, so a UTC date differs for eight hours a day.)
    """
    return periods.today_local()


def resolve_account(conn, token: str) -> int:
    """Account id for a code (``1000``) or a resolve_key (``unreconciled``).

    A typo must fail loudly — the CLI never creates an account.
    """
    token = str(token).strip()
    if not token:
        raise NotFoundError("unknown_account")
    row = q1(conn, "SELECT id FROM account WHERE code = :t", t=token)
    if row is not None:
        return int(row["id"])
    return accounts.resolve(conn, token)  # resolve_key; raises unknown_resolve_key


def parse_amount(text: str) -> int:
    """'45.00' -> 4500. Raises ValidationError('bad_amount')."""
    return from_decimal_str(str(text).strip())


def _already_posted(conn, ref: str | None) -> int | None:
    """The entry id that already used this --ref, if any."""
    if not ref:
        return None
    row = q1(
        conn,
        "SELECT id FROM journal_entry WHERE source_key = :key",
        key="client_%s" % ref,
    )
    return int(row["id"]) if row is not None else None


def _print_entry(conn, entry_id: int) -> None:
    """The posted entry and its lines, so a wrong entry is visible now rather
    than at month end."""
    payload = transactions.get_entry(conn, entry_id)
    entry = payload["entry"]
    parts = []
    for line in payload["lines"]:
        if line["debit_minor"]:
            parts.append("Dr %s %s" % (line["name"], fmt(line["debit_minor"])))
        elif line["credit_minor"]:
            parts.append("Cr %s %s" % (line["name"], fmt(line["credit_minor"])))
    print("posted %d  %s  %s" % (entry_id, entry["entry_date"],
                                 entry["description"]))
    print("  " + " / ".join(parts))


def _post(conn, args, kind: str, **same) -> int:
    """Shared path for the four posting commands, with --ref idempotency."""
    existing = _already_posted(conn, args.ref)
    if existing is not None:
        print("already_posted %d  %s" % (existing, args.ref))
        return 0

    amount = parse_amount(args.amount)
    kwargs = dict(same)
    if args.ref:
        kwargs["source_key"] = "client_%s" % args.ref

    entry_id = transactions.create(
        conn, kind, args.date, args.desc, amount, **kwargs
    )
    _print_entry(conn, entry_id)
    return 0


# ----------------------------------------------------------------- commands


def cmd_expense(conn, args) -> int:
    return _post(
        conn, args, "expense",
        from_account_id=resolve_account(conn, args.source),
        category_account_id=resolve_account(conn, args.cat),
    )


def cmd_income(conn, args) -> int:
    return _post(
        conn, args, "income",
        to_account_id=resolve_account(conn, args.dest),
        category_account_id=resolve_account(conn, args.cat),
    )


def cmd_transfer(conn, args) -> int:
    return _post(
        conn, args, "transfer",
        from_account_id=resolve_account(conn, args.source),
        to_account_id=resolve_account(conn, args.dest),
    )


def cmd_loan(conn, args) -> int:
    return _post(
        conn, args, "loan_payment",
        from_account_id=resolve_account(conn, args.source),
        to_account_id=resolve_account(conn, args.loan),
        category_account_id=resolve_account(conn, args.cat),
        interest_minor=parse_amount(args.interest),
    )


def cmd_balance(conn, args) -> int:
    """Record what the bank actually says. --adjust books the difference."""
    account_id = resolve_account(conn, args.account)
    as_of = args.asof or _today()
    validate_date(as_of)
    actual = parse_amount(args.amount)

    row = snapshots.record(conn, account_id, as_of, actual,
                           adjust=bool(args.adjust), note=args.desc)
    acc = accounts.get(conn, account_id)
    print("snapshot %d  %s  %s  as of %s" % (
        int(row["id"]), acc["code"], acc["name"], as_of))
    print("  actual %s / ledger %s / difference %s" % (
        fmt(int(row["actual_balance_minor"])),
        fmt(int(row["ledger_balance_minor"])),
        fmt(int(row["difference_minor"])),
    ))
    adjustment = row.get("adjustment_entry_id")
    if adjustment:
        print("  adjusted with entry %d" % int(adjustment))
    return 0


def cmd_list(conn, args) -> int:
    entries = transactions.list_entries(
        conn,
        date_from=args.date_from,
        date_to=args.date_to,
        account_id=resolve_account(conn, args.account) if args.account else None,
        limit=args.limit,
    )
    if not entries:
        print("no entries")
        return 0
    for e in entries:
        print("%4d  %s  %-40s %s" % (int(e["id"]), e["entry_date"],
                                     e["description"][:40],
                                     fmt(int(e["amount_minor"]))))
    return 0


def cmd_show(conn, args) -> int:
    _print_entry(conn, int(args.entry_id))
    for line in transactions.get_entry(conn, int(args.entry_id))["lines"]:
        if line.get("memo"):
            print("  memo: %s" % line["memo"])
    return 0


def cmd_reverse(conn, args) -> int:
    with tx(conn):
        reversal_id = ledger_reverse(conn, int(args.entry_id), args.reason)
    print("reversed %d with %d" % (int(args.entry_id), reversal_id))
    _print_entry(conn, reversal_id)
    return 0


def cmd_today(conn, args) -> int:
    """One screen: balances, safe to spend, plan pace."""
    as_of = _today()
    print("Personal Finance — %s" % as_of)

    print("\nBalances")
    rows = snapshots.status(conn, as_of)
    if not rows:
        print("  (no asset or liability accounts)")
    for r in rows:
        if r["actual_minor"] is None:
            actual = "never recorded  "
            diff = ""
        else:
            actual = "actual %s" % fmt(int(r["actual_minor"]))
            diff = "diff %s" % fmt(int(r["difference_minor"]))
            if r["days_since"] is not None:
                diff += " (%d days ago)" % int(r["days_since"])
        print("  %-26s %-28s ledger %-14s %s" % (
            r["name"][:26], actual, fmt(int(r["ledger_minor"])), diff))

    safe = planner.safe_to_spend(conn, as_of)
    print("\nSafe to spend: %s" % fmt(int(safe["safe_minor"])))
    print("  liquid %s − cards %s − committed %s − savings %s" % (
        fmt(int(safe["liquid_minor"])),
        fmt(int(safe["cards_owed_minor"])),
        fmt(int(safe["committed_remaining_minor"])),
        fmt(int(safe["planned_savings_minor"])),
    ))

    period = period_of(as_of)
    plan = budget.plan_vs_actual(conn, period, as_of)
    totals = plan["totals"]
    projected = sum(int(r["projected_minor"]) for r in plan["rows"])
    print("\nPlan %s (day %d of %d)" % (
        period, int(plan["days_elapsed"]), int(plan["days_in_month"])))
    print("  planned %s / actual %s / variance %s" % (
        fmt(int(totals["planned_minor"])),
        fmt(int(totals["actual_minor"])),
        fmt(int(totals["variance_minor"])),
    ))
    print("  at this pace %s by month end (planned categories)" % fmt(projected))
    print("  unbudgeted spending %s" % fmt(int(plan["unbudgeted_minor"])))
    return 0


# ------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="entry.py", description="Post and inspect entries from the terminal.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def posting(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("amount", help="decimal string, e.g. 45.00")
        p.add_argument("-d", "--desc", default=None, help="description")
        p.add_argument("--date", default=_today(), help="entry date (default today)")
        p.add_argument("--ref", default=None, help="idempotency key")
        return p

    p = posting("expense", "spend from an account into an expense category")
    p.add_argument("--from", dest="source", required=True, metavar="ACCT")
    p.add_argument("--cat", required=True, metavar="ACCT")

    p = posting("income", "money in")
    p.add_argument("--to", dest="dest", required=True, metavar="ACCT")
    p.add_argument("--cat", required=True, metavar="ACCT")

    p = posting("transfer", "move money between your own accounts")
    p.add_argument("--from", dest="source", required=True, metavar="ACCT")
    p.add_argument("--to", dest="dest", required=True, metavar="ACCT")

    p = posting("loan", "loan instalment: principal + interest")
    p.add_argument("--interest", required=True, help="interest portion, e.g. 420.00")
    p.add_argument("--from", dest="source", required=True, metavar="ACCT")
    p.add_argument("--loan", required=True, metavar="ACCT")
    p.add_argument("--cat", required=True, metavar="ACCT")

    p = sub.add_parser("balance", help="record what the bank actually says")
    p.add_argument("account", metavar="ACCT")
    p.add_argument("amount", help="actual balance, decimal string")
    p.add_argument("--asof", default=None, help="date (default today)")
    p.add_argument("--adjust", action="store_true", help="post the difference")
    p.add_argument("-d", "--desc", default=None, help="note")

    p = sub.add_parser("list", help="recent entries")
    p.add_argument("--from", dest="date_from", default=None, metavar="DATE")
    p.add_argument("--to", dest="date_to", default=None, metavar="DATE")
    p.add_argument("--account", default=None, metavar="ACCT")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("show", help="one entry with its lines")
    p.add_argument("entry_id", metavar="ID")

    p = sub.add_parser("reverse", help="reverse an entry, keeping both")
    p.add_argument("entry_id", metavar="ID")
    p.add_argument("-r", "--reason", default="reversed")

    sub.add_parser("today", help="balances, safe to spend, plan pace")
    return parser


HANDLERS = {
    "expense": cmd_expense,
    "income": cmd_income,
    "transfer": cmd_transfer,
    "loan": cmd_loan,
    "balance": cmd_balance,
    "list": cmd_list,
    "show": cmd_show,
    "reverse": cmd_reverse,
    "today": cmd_today,
}


def _default_desc(args) -> None:
    """A description is required by the journal; make a sensible one."""
    if args.cmd in ("expense", "income", "transfer", "loan") and not args.desc:
        args.desc = {
            "expense": "Expense", "income": "Income",
            "transfer": "Transfer", "loan": "Loan payment",
        }[args.cmd]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _default_desc(args)

    path = db_path_from_env()
    if not os.path.exists(path):
        print("error: database not found: %s" % path, file=sys.stderr)
        return 1

    conn = connect(path)
    try:
        return HANDLERS[args.cmd](conn, args)
    except AppError as exc:
        # Expected failures print a code, never a traceback.
        print("error: %s" % exc.code, file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
