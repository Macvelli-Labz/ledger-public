"""Integrity checks — the app proving itself wrong.

Architecture §9. **This module reads and reports. It never repairs.**
A checker that fixes what it finds cannot tell you how bad the damage was, and
would happily "correct" a real problem into a tidy-looking wrong ledger.

Usage::

    python tools/integrity.py                 # data/personal.db
    python tools/integrity.py --db path.db
    python tools/integrity.py --json          # machine-readable

Importable::

    from tools.integrity import check_all
    results = check_all(conn)   # list of {name, ok, detail}

Exit code: 0 when every check passes, 1 when any check fails.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from core.db import connect, q, q1  # noqa: E402
from core.errors import AppError  # noqa: E402
from modules import reports  # noqa: E402

# Accounts that normally carry a debit balance. Used to turn a signed
# (debit-positive) sum into the figure a human would call the balance.
_DEBIT_NORMAL = ("asset", "expense")


def _natural_signed(conn: sqlite3.Connection, account_id: int, as_of: str,
                    exclude_entry_id: int | None) -> int:
    """Debit-positive signed balance for one account, optionally excluding one
    entry — the snapshot adjustment it gave rise to."""
    row = q1(
        conn,
        (
            "SELECT COALESCE(SUM(jl.debit_minor), 0) - COALESCE(SUM(jl.credit_minor), 0)"
            " AS signed_minor"
            " FROM journal_line jl"
            " JOIN journal_entry je ON je.id = jl.entry_id"
            " WHERE jl.account_id = :aid"
            "   AND je.entry_date <= :as_of"
            "   AND (:exclude IS NULL OR je.id <> :exclude)"
        ),
        aid=account_id,
        as_of=as_of,
        exclude=exclude_entry_id,
    )
    if row is None:  # an aggregate always returns a row; belt and braces
        raise RuntimeError("balance query returned no row")
    return int(row["signed_minor"])


def _natural(signed: int, account_type: str) -> int:
    """Signed sum -> the figure on the account's natural side."""
    return signed if account_type in _DEBIT_NORMAL else -signed


# ---------------------------------------------------------------- the checks


def check_journal_totals(conn: sqlite3.Connection) -> dict:
    """1. sum(debit) == sum(credit) over the whole journal."""
    row = q1(
        conn,
        "SELECT COALESCE(SUM(debit_minor), 0) AS dr,"
        " COALESCE(SUM(credit_minor), 0) AS cr FROM journal_line",
    )
    if row is None:
        raise RuntimeError("journal totals query returned no row")
    dr, cr = int(row["dr"]), int(row["cr"])
    return {
        "name": "journal_totals",
        "ok": dr == cr,
        "detail": {"total_debit_minor": dr, "total_credit_minor": cr,
                   "difference_minor": dr - cr},
    }


def check_entries_balance(conn: sqlite3.Connection) -> dict:
    """2. Every entry individually balances."""
    rows = q(
        conn,
        "SELECT je.id AS id,"
        " COALESCE(SUM(jl.debit_minor), 0) AS dr,"
        " COALESCE(SUM(jl.credit_minor), 0) AS cr"
        " FROM journal_entry je"
        " LEFT JOIN journal_line jl ON jl.entry_id = je.id"
        " GROUP BY je.id"
        " HAVING dr <> cr"
        " ORDER BY je.id",
    )
    bad = [{"entry_id": int(r["id"]), "debit_minor": int(r["dr"]),
            "credit_minor": int(r["cr"])} for r in rows]
    return {
        "name": "entries_balance",
        "ok": len(bad) == 0,
        "detail": {"unbalanced_count": len(bad), "unbalanced": bad[:20]},
    }


def check_line_sides(conn: sqlite3.Connection) -> dict:
    """3. No line is both sides, neither side, or negative.

    The table CHECK constraints should make this impossible — this proves it.
    """
    rows = q(
        conn,
        "SELECT id, entry_id, debit_minor, credit_minor FROM journal_line"
        " WHERE debit_minor < 0 OR credit_minor < 0"
        "    OR (debit_minor > 0 AND credit_minor > 0)"
        "    OR (debit_minor = 0 AND credit_minor = 0)"
        " ORDER BY id",
    )
    bad = [{"line_id": int(r["id"]), "entry_id": int(r["entry_id"]),
            "debit_minor": int(r["debit_minor"]),
            "credit_minor": int(r["credit_minor"])} for r in rows]
    return {
        "name": "line_sides",
        "ok": len(bad) == 0,
        "detail": {"bad_line_count": len(bad), "bad_lines": bad[:20]},
    }


def check_line_accounts(conn: sqlite3.Connection) -> dict:
    """4. Every line points at a real, non-archived account.

    ``account`` has no ``archived_at``, so "posted after archiving" cannot be
    distinguished from "archived after use". Any posting against an archived
    account is therefore reported: archive an account only if it was never used.
    """
    orphans = q(
        conn,
        "SELECT jl.id AS line_id, jl.account_id AS account_id"
        " FROM journal_line jl"
        " LEFT JOIN account a ON a.id = jl.account_id"
        " WHERE a.id IS NULL ORDER BY jl.id",
    )
    archived = q(
        conn,
        "SELECT a.id AS account_id, a.code AS code, COUNT(*) AS n"
        " FROM journal_line jl JOIN account a ON a.id = jl.account_id"
        " WHERE a.archived = 1 GROUP BY a.id ORDER BY a.id",
    )
    orphan_list = [{"line_id": int(r["line_id"]),
                    "account_id": int(r["account_id"])} for r in orphans]
    archived_list = [{"account_id": int(r["account_id"]), "code": r["code"],
                      "line_count": int(r["n"])} for r in archived]
    ok = not orphan_list and not archived_list
    return {
        "name": "line_accounts",
        "ok": ok,
        "detail": {"orphan_lines": orphan_list[:20],
                   "orphan_count": len(orphan_list),
                   "archived_with_postings": archived_list[:20],
                   "archived_with_postings_count": len(archived_list)},
    }


def check_net_worth_identity(conn: sqlite3.Connection) -> dict:
    """5. net_worth == equity + income - expense, and the report agrees with a
    raw recomputation straight off ``journal_line``.

    The identity alone is algebraically guaranteed whenever the journal foots,
    so on its own it proves nothing. The teeth come from comparing
    ``reports.net_worth`` against an independent SUM over every posting: if the
    report ever filters an account out of one side (an archived account with
    postings is the obvious way), the money silently vanishes from net worth and
    this check says so.
    """
    from datetime import date, timezone

    as_of = date.today().isoformat()

    # Raw: signed totals per type, from the lines themselves, including archived
    # accounts. Nothing here goes through modules/reports.
    rows = q(
        conn,
        "SELECT a.type AS type,"
        " COALESCE(SUM(jl.debit_minor), 0) - COALESCE(SUM(jl.credit_minor), 0)"
        " AS signed_minor"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " JOIN account a ON a.id = jl.account_id"
        " WHERE je.entry_date <= :as_of"
        " GROUP BY a.type",
        as_of=as_of,
    )
    raw_by_type = {"asset": 0, "liability": 0, "equity": 0, "income": 0,
                   "expense": 0}
    for r in rows:
        raw_by_type[r["type"]] = _natural(int(r["signed_minor"]), r["type"])

    raw_net = raw_by_type["asset"] - raw_by_type["liability"]
    identity = (raw_by_type["equity"] + raw_by_type["income"]
                - raw_by_type["expense"])

    reported = reports.net_worth(conn, as_of)
    reported_net = int(reported["net_minor"])

    return {
        "name": "net_worth_identity",
        "ok": raw_net == identity and raw_net == reported_net,
        "detail": {
            "as_of": as_of,
            "raw_net_worth_minor": raw_net,
            "equity_plus_income_minus_expense": identity,
            "reported_net_worth_minor": reported_net,
            "report_vs_raw_drift_minor": reported_net - raw_net,
        },
    }


def check_snapshot_differences(conn: sqlite3.Connection) -> dict:
    """6. A snapshot's difference is reproducible by replaying the journal.

    Recomputes the ledger figure as of the snapshot date while ignoring the
    adjustment entry that snapshot produced — the same arithmetic the recorder
    used before posting it. A tampered row cannot reproduce itself.
    """
    rows = q(
        conn,
        "SELECT s.id, s.account_id, s.as_of_date, s.actual_balance_minor,"
        " s.ledger_balance_minor, s.difference_minor, s.adjustment_entry_id,"
        " a.type AS account_type"
        " FROM balance_snapshot s JOIN account a ON a.id = s.account_id"
        " ORDER BY s.id",
    )
    bad = []
    for r in rows:
        account_id = int(r["account_id"])
        as_of = r["as_of_date"]
        adj = r["adjustment_entry_id"]
        adj_id = int(adj) if adj is not None else None
        recomputed = _natural(
            _natural_signed(conn, account_id, as_of, adj_id), r["account_type"]
        )
        stored_ledger = int(r["ledger_balance_minor"])
        actual = int(r["actual_balance_minor"])
        stored_diff = int(r["difference_minor"])
        if recomputed != stored_ledger or (actual - recomputed) != stored_diff:
            bad.append({
                "snapshot_id": int(r["id"]),
                "account_id": account_id,
                "as_of_date": as_of,
                "stored_ledger_minor": stored_ledger,
                "recomputed_ledger_minor": recomputed,
                "stored_difference_minor": stored_diff,
                "recomputed_difference_minor": actual - recomputed,
            })
    return {
        "name": "snapshot_differences",
        "ok": len(bad) == 0,
        "detail": {"snapshot_count": len(rows), "mismatch_count": len(bad),
                   "mismatches": bad[:20]},
    }


def check_snapshot_adjustments(conn: sqlite3.Connection) -> dict:
    """7. adjustment_entry_id points at the entry that snapshot produced.

    Also flags adjustment entries nothing points back to.
    """
    rows = q(
        conn,
        "SELECT s.id, s.account_id, s.as_of_date, s.adjustment_entry_id,"
        " je.id AS je_id, je.source_type, je.source_key"
        " FROM balance_snapshot s"
        " LEFT JOIN journal_entry je ON je.id = s.adjustment_entry_id"
        " WHERE s.adjustment_entry_id IS NOT NULL"
        " ORDER BY s.id",
    )
    bad = []
    for r in rows:
        expected = "snapshot_%d_%s" % (int(r["account_id"]), r["as_of_date"])
        if r["je_id"] is None:
            bad.append({"snapshot_id": int(r["id"]),
                        "problem": "adjustment_entry_missing",
                        "expected_source_key": expected})
        elif r["source_key"] != expected or r["source_type"] != "balance_snapshot":
            bad.append({"snapshot_id": int(r["id"]),
                        "problem": "source_key_mismatch",
                        "found": r["source_key"], "expected": expected})

    orphan_rows = q(
        conn,
        "SELECT je.id, je.source_key FROM journal_entry je"
        " WHERE je.source_type = 'balance_snapshot'"
        "   AND NOT EXISTS (SELECT 1 FROM balance_snapshot s"
        "                   WHERE s.adjustment_entry_id = je.id)"
        " ORDER BY je.id",
    )
    orphans = [{"entry_id": int(r["id"]), "source_key": r["source_key"]}
               for r in orphan_rows]
    return {
        "name": "snapshot_adjustments",
        "ok": len(bad) == 0 and len(orphans) == 0,
        "detail": {"checked": len(rows), "bad_count": len(bad), "bad": bad[:20],
                   "orphan_adjustment_entries": orphans[:20],
                   "orphan_count": len(orphans)},
    }


CHECKS = (
    check_journal_totals,
    check_entries_balance,
    check_line_sides,
    check_line_accounts,
    check_net_worth_identity,
    check_snapshot_differences,
    check_snapshot_adjustments,
)


def check_all(conn: sqlite3.Connection) -> list[dict]:
    """Run every check. Returns ``[{'name', 'ok', 'detail'}]``; never raises for
    a failed check, only for a database it cannot read at all."""
    results = []
    for fn in CHECKS:
        try:
            results.append(fn(conn))
        except AppError as exc:  # a typed app error is itself a finding
            results.append({"name": fn.__name__.replace("check_", ""),
                            "ok": False,
                            "detail": {"error": exc.code,
                                       "message": str(exc)}})
    return results


def _first_line(detail: dict) -> str:
    """A one-line summary of a check's detail, for the console."""
    if "error" in detail:
        return "error: %s" % detail["error"]
    if "difference_minor" in detail and "total_debit_minor" in detail:
        return "debit %d == credit %d (diff %d)" % (
            detail["total_debit_minor"], detail["total_credit_minor"],
            detail["difference_minor"])
    if "unbalanced_count" in detail:
        return "%d unbalanced entries" % detail["unbalanced_count"]
    if "bad_line_count" in detail:
        return "%d bad lines" % detail["bad_line_count"]
    if "bad_count" in detail:
        return "%d bad adjustments, %d orphans" % (
            detail["bad_count"], detail.get("orphan_count", 0))
    if "archived_with_postings_count" in detail:
        return "%d orphan lines, %d archived accounts with postings" % (
            detail["orphan_count"], detail["archived_with_postings_count"])
    if "report_vs_raw_drift_minor" in detail:
        return "raw net %d, identity %d, report %d (drift %d)" % (
            detail["raw_net_worth_minor"],
            detail["equity_plus_income_minus_expense"],
            detail["reported_net_worth_minor"],
            detail["report_vs_raw_drift_minor"])
    if "mismatch_count" in detail:
        return "%d of %d snapshots unreproducible" % (
            detail["mismatch_count"], detail.get("snapshot_count", 0))
    if "bad_count" in detail:
        return "%d bad adjustments, %d orphans" % (
            detail["bad_count"], detail.get("orphan_count", 0))
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the ledger's integrity.")
    parser.add_argument("--db", default=os.path.join("data", "personal.db"),
                        help="database path (default: data/personal.db)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if not os.path.exists(args.db):
        print("FAIL  database not found: %s" % args.db)
        return 1

    conn = connect(args.db)
    try:
        results = check_all(conn)
    finally:
        conn.close()

    if args.json:
        print(json.dumps({"ok": all(r["ok"] for r in results),
                          "checks": results}, indent=2))
    else:
        for r in results:
            print("%s  %-22s %s" % ("PASS" if r["ok"] else "FAIL",
                                    r["name"], _first_line(r["detail"])))
        failed = [r for r in results if not r["ok"]]
        print("")
        print("%d checks, %d failed" % (len(results), len(failed)))

    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
