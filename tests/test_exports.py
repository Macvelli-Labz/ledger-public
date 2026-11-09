"""CSV export — headers, ordering, and money that survives a spreadsheet."""
from __future__ import annotations

import csv
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from core.db import connect
from modules import exports


class TestExports(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self._tmpdir, "t.db")
        os.environ["PF_DB"] = self.db_path
        self.app = create_app()
        self.client: TestClient = TestClient(self.app)
        self.client.__enter__()
        self.conn = connect(self.db_path)

    def tearDown(self):
        self.conn.close()
        self.client.__exit__(None, None, None)
        os.environ.pop("PF_DB", None)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _acct(self, code: str) -> int:
        for a in self.client.get("/api/accounts").json():
            if a["code"] == code:
                return int(a["id"])
        raise AssertionError("no account %s" % code)

    def _post(self, kind: str, amount: int, **kwargs) -> None:
        body = {"kind": kind, "entry_date": "2026-11-03",
                "description": "test entry", "amount_minor": amount}
        body.update(kwargs)
        r = self.client.post("/api/transactions", json=body)
        self.assertEqual(201, r.status_code, r.text)

    def _read(self, table: str) -> list[list[str]]:
        path = os.path.join(self._tmpdir, table + ".csv")
        written = exports.write_csv(self.conn, path, table)
        with open(path, encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        self.assertEqual(len(rows) - 1, written, "row count disagrees with the file")
        return rows

    def test_export_csv_headers(self):
        for table in ("journal", "accounts", "snapshots", "budget"):
            rows = self._read(table)
            self.assertEqual(exports.header_for(table), rows[0],
                             "%s header mismatch" % table)

        # The columns are the documented ones, in order — an export that
        # silently changes shape is not a stable format.
        self.assertEqual(
            ["entry_id", "entry_date", "description", "source_type", "source_key",
             "reverses_entry_id", "line_id", "account_id", "account_code",
             "account_name", "debit", "credit", "memo"],
            exports.header_for("journal"),
        )
        self.assertEqual(
            ["id", "code", "name", "type", "subtype", "resolve_key", "is_liquid",
             "essential", "archived", "sort_order"],
            exports.header_for("accounts"),
        )

        # The accounts export has one row per account, header first.
        accounts_rows = self._read("accounts")
        live_accounts = self.client.get("/api/accounts").json()
        self.assertEqual(1 + len(live_accounts), len(accounts_rows))

    def test_export_csv_money_is_decimal_string(self):
        bank = self._acct("1000")
        self._post("expense", 125050, from_account_id=bank,
                   category_account_id=self._acct("5100"))

        rows = self._read("journal")
        header = rows[0]
        debit_col = header.index("debit")
        credit_col = header.index("credit")

        data = [r for r in rows[1:] if r[debit_col] not in ("0.00", "")]
        self.assertEqual(1, len(data), "expected one debit row")
        self.assertEqual("1250.50", data[0][debit_col])

        credits = [r[credit_col] for r in rows[1:] if r[credit_col] not in ("0.00", "")]
        self.assertEqual(["1250.50"], credits)

        # No formatted money anywhere: a spreadsheet must read a number, not
        # the string "RM 1,250.50".
        flat = ",".join(cell for row in rows for cell in row)
        self.assertNotIn("RM", flat)
        self.assertNotIn("1,250.50", flat)

        # Every money cell is a plain decimal with exactly two places.
        for row in rows[1:]:
            for col in (debit_col, credit_col):
                self.assertRegex(row[col], r"^-?\d+\.\d{2}$")

    def test_export_unknown_table_is_refused(self):
        with self.assertRaises(ValueError):
            exports.write_csv(self.conn, os.path.join(self._tmpdir, "x.csv"), "user")


if __name__ == "__main__":
    unittest.main()
