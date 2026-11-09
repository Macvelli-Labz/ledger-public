"""CSV export — the escape hatch.

A ledger you cannot walk away from is a ledger you do not own. These exports are
plain UTF-8 CSV: header row = column names, one row per record, and every amount
as a decimal string (``"1250.50"``), never a float and never a formatted
"RM 1,250.50" that a spreadsheet would read as text.

Money is formatted with :func:`core.money.to_decimal_str` so the file agrees with
the rest of the app to the sen.
"""
from __future__ import annotations

import csv
import os
import sqlite3

from core.db import q
from core.money import to_decimal_str

# Each table is an explicit column list, not SELECT * — an export whose columns
# change silently when a migration adds a field is not a stable format.
# Types: "text" | "int" | "money". Only "money" goes through to_decimal_str.
COLUMNS: dict[str, list[tuple[str, str]]] = {
    "journal": [
        ("entry_id", "int"),
        ("entry_date", "text"),
        ("description", "text"),
        ("source_type", "text"),
        ("source_key", "text"),
        ("reverses_entry_id", "int"),
        ("line_id", "int"),
        ("account_id", "int"),
        ("account_code", "text"),
        ("account_name", "text"),
        ("debit", "money"),
        ("credit", "money"),
        ("memo", "text"),
    ],
    "accounts": [
        ("id", "int"),
        ("code", "text"),
        ("name", "text"),
        ("type", "text"),
        ("subtype", "text"),
        ("resolve_key", "text"),
        ("is_liquid", "int"),
        ("essential", "int"),
        ("archived", "int"),
        ("sort_order", "int"),
    ],
    "snapshots": [
        ("id", "int"),
        ("account_id", "int"),
        ("as_of_date", "text"),
        ("actual_balance", "money"),
        ("ledger_balance", "money"),
        ("difference", "money"),
        ("adjustment_entry_id", "int"),
        ("note", "text"),
        ("created_at", "text"),
    ],
    "budget": [
        ("id", "int"),
        ("period", "text"),
        ("account_id", "int"),
        ("planned", "money"),
    ],
}

_QUERIES = {
    "journal": (
        "SELECT je.id AS entry_id, je.entry_date, je.description,"
        " je.source_type, je.source_key, je.reverses_entry_id,"
        " jl.id AS line_id, jl.account_id, a.code AS account_code,"
        " a.name AS account_name, jl.debit_minor, jl.credit_minor, jl.memo"
        " FROM journal_line jl"
        " JOIN journal_entry je ON je.id = jl.entry_id"
        " LEFT JOIN account a ON a.id = jl.account_id"
        " ORDER BY je.entry_date, je.id, jl.id"
    ),
    "accounts": (
        "SELECT id, code, name, type, subtype, resolve_key, is_liquid,"
        " essential, archived, sort_order"
        " FROM account ORDER BY sort_order, code"
    ),
    "snapshots": (
        "SELECT id, account_id, as_of_date, actual_balance_minor,"
        " ledger_balance_minor, difference_minor, adjustment_entry_id, note,"
        " created_at"
        " FROM balance_snapshot ORDER BY as_of_date, id"
    ),
    "budget": (
        "SELECT id, period, account_id, planned_minor"
        " FROM budget ORDER BY period, account_id"
    ),
}

# Which selected column feeds each exported column.
_SOURCES = {
    "journal": {
        "debit": "debit_minor",
        "credit": "credit_minor",
    },
    "snapshots": {
        "actual_balance": "actual_balance_minor",
        "ledger_balance": "ledger_balance_minor",
        "difference": "difference_minor",
    },
    "budget": {
        "planned": "planned_minor",
    },
}


def table_names() -> list[str]:
    """The tables this module can export."""
    return sorted(COLUMNS)


def _cell(row, table: str, column: str, kind: str):
    source = _SOURCES.get(table, {}).get(column, column)
    value = row[source]
    if value is None:
        return ""
    if kind == "money":
        return to_decimal_str(int(value))
    if kind == "int":
        return int(value)
    return value


def rows_for(conn: sqlite3.Connection, table: str) -> list[list]:
    """The rows that would be written, header excluded."""
    if table not in COLUMNS:
        raise ValueError("unknown table: %s (choose from %s)"
                         % (table, ", ".join(table_names())))
    columns = COLUMNS[table]
    out = []
    for row in q(conn, _QUERIES[table]):
        out.append([_cell(row, table, name, kind) for name, kind in columns])
    return out


def header_for(table: str) -> list[str]:
    if table not in COLUMNS:
        raise ValueError("unknown table: %s" % table)
    return [name for name, _kind in COLUMNS[table]]


def write_csv(conn: sqlite3.Connection, path: str, table: str) -> int:
    """Write *table* to *path* as CSV. Returns the number of data rows written."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)

    rows = rows_for(conn, table)
    # newline="" so the csv module controls the terminator; lineterminator="\n"
    # keeps the file identical on Windows and Linux.
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header_for(table))
        writer.writerows(rows)
    return len(rows)
