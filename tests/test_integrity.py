"""Integrity checks and backups.

The point of these tests is that each check FAILS when the ledger is wrong, so
two of them tamper with the database on purpose. A checker that only ever sees a
clean database has never been tested.
"""
from __future__ import annotations

import glob
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.main import create_app
from core.db import connect
from modules import reports
from tools import backup as backup_tool
from tools import integrity


class LedgerCase(unittest.TestCase):
    """Temp DB, migrated and seeded, plus a direct connection for tampering."""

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

    # -- helpers ---------------------------------------------------------

    def _acct(self, code: str) -> int:
        for a in self.client.get("/api/accounts").json():
            if a["code"] == code:
                return int(a["id"])
        raise AssertionError("no account %s" % code)

    def _post(self, kind: str, amount: int, **kwargs) -> int:
        body = {"kind": kind, "entry_date": "2026-11-03",
                "description": "test entry", "amount_minor": amount}
        body.update(kwargs)
        r = self.client.post("/api/transactions", json=body)
        self.assertEqual(201, r.status_code, r.text)
        return int(r.json()["id"])

    def _seed_books(self):
        """Opening balance, a salary and an expense — a small but real ledger."""
        bank = self._acct("1000")
        self._post("opening", 800000, to_account_id=bank)
        self._post("income", 650000, to_account_id=bank,
                   category_account_id=self._acct("4000"))
        self._post("expense", 24560, from_account_id=bank,
                   category_account_id=self._acct("5100"))

    def _check(self, name: str) -> dict:
        for r in integrity.check_all(self.conn):
            if r["name"] == name:
                return r
        raise AssertionError("no check named %s" % name)


class TestIntegrity(LedgerCase):
    def test_integrity_clean_db_passes(self):
        self._seed_books()
        results = integrity.check_all(self.conn)
        self.assertEqual(7, len(results))
        failed = [r for r in results if not r["ok"]]
        self.assertEqual([], failed, "clean ledger reported failures: %s" % failed)
        names = [r["name"] for r in results]
        self.assertEqual([
            "journal_totals", "entries_balance", "line_sides", "line_accounts",
            "net_worth_identity", "snapshot_differences", "snapshot_adjustments",
        ], names)

    def test_integrity_detects_unbalanced_entry(self):
        self._seed_books()
        bank = self._acct("1000")

        # Bypass ledger.post entirely: one entry, one line, nothing on the other
        # side. This is what a bad import or a hand-edited database looks like.
        cur = self.conn.execute(
            "INSERT INTO journal_entry"
            " (entry_date, description, source_type, source_key, created_at)"
            " VALUES ('2026-11-03', 'tampered', 'manual', 'tamper_1',"
            " '2026-11-03T00:00:00Z')"
        )
        entry_id = cur.lastrowid
        if entry_id is None:
            raise AssertionError("insert returned no rowid")
        entry_id = int(entry_id)
        self.conn.execute(
            "INSERT INTO journal_line (entry_id, account_id, debit_minor,"
            " credit_minor) VALUES (?, ?, ?, ?)",
            (entry_id, bank, 5000, 0),
        )

        entries = self._check("entries_balance")
        self.assertFalse(entries["ok"])
        self.assertEqual(1, entries["detail"]["unbalanced_count"])
        self.assertEqual(entry_id, entries["detail"]["unbalanced"][0]["entry_id"])

        totals = self._check("journal_totals")
        self.assertFalse(totals["ok"])
        self.assertEqual(5000, totals["detail"]["difference_minor"])

    def test_integrity_detects_net_worth_drift(self):
        self._seed_books()
        self.assertTrue(self._check("net_worth_identity")["ok"])

        # Archive the bank account while it still holds postings. Since P22
        # the reports see archived accounts, so the money stays on the screen:
        # report and raw journal agree and the check remains green. (Before
        # P22 this very archive dropped the bank from net worth and the check
        # failed on the drift — the filter was the defect.)
        self.conn.execute("UPDATE account SET archived = 1 WHERE code = '1000'")

        identity = self._check("net_worth_identity")
        self.assertTrue(identity["ok"], identity)
        self.assertEqual(0, identity["detail"]["report_vs_raw_drift_minor"])
        # The account check lists the archived posting for visibility but no
        # longer fails it: archiving hides an account from pickers, it does
        # not erase its history (P22).  The check still fails on orphans —
        # see test_integrity_detects_orphan_lines below.
        acct_check = self._check("line_accounts")
        self.assertTrue(acct_check["ok"], acct_check)
        self.assertEqual(1, acct_check["detail"]["archived_with_postings_count"])

        # The check's teeth remain: re-introduce the pre-P22 regression — a
        # report that filters archived accounts out — and prove the checker
        # still catches the drift such a filter causes. (Reclassifying an
        # account would NOT create drift: the identity is algebraically
        # invariant to a type change.)
        real_accounts = reports._all_accounts
        archived_ids = {int(r[0]) for r in self.conn.execute(
            "SELECT id FROM account WHERE archived = 1")}

        def _filtering(conn) -> list:
            return [a for a in real_accounts(conn)
                    if int(a["id"]) not in archived_ids]

        setattr(reports, "_all_accounts", _filtering)
        try:
            drifted = self._check("net_worth_identity")
        finally:
            setattr(reports, "_all_accounts", real_accounts)
        self.assertFalse(drifted["ok"])
        self.assertNotEqual(0, drifted["detail"]["report_vs_raw_drift_minor"])

        # The journal itself is intact throughout: a reporting question, not
        # a broken entry.
        self.assertTrue(self._check("entries_balance")["ok"])
        self.assertTrue(self._check("journal_totals")["ok"])

    def test_integrity_detects_orphan_lines(self):
        """A line whose account row is gone must fail check 4.

        Foreign keys are ON in normal operation, so an orphan can only arrive
        through a restore or bulk import that ran with enforcement off — the
        case a belt-and-braces check exists for.
        """
        self._seed_books()
        self.assertTrue(self._check("line_accounts")["ok"])
        entry_id = int(self.conn.execute(
            "SELECT id FROM journal_entry ORDER BY id LIMIT 1").fetchone()[0])
        self.conn.execute("PRAGMA foreign_keys=OFF")
        try:
            self.conn.execute(
                "INSERT INTO journal_line (entry_id, account_id,"
                " debit_minor, credit_minor) VALUES (?, 999999, 1, 0)",
                (entry_id,),
            )
            self.conn.commit()
        finally:
            self.conn.execute("PRAGMA foreign_keys=ON")

        check = self._check("line_accounts")
        self.assertFalse(check["ok"])
        self.assertEqual(1, check["detail"]["orphan_count"])
        self.assertEqual(999999,
                         check["detail"]["orphan_lines"][0]["account_id"])

    def test_integrity_detects_tampered_snapshot(self):
        bank = self._acct("1000")
        self._post("opening", 800000, to_account_id=bank)

        # A reconciled snapshot: the bank really holds 9000.00, the ledger says
        # 8000.00, so an adjustment entry books the 1000.00 difference.
        r = self.client.post("/api/snapshots", json={
            "account_id": bank,
            "as_of_date": "2026-11-03",
            "actual_minor": 900000,
            "adjust": True,
        })
        self.assertIn(r.status_code, (200, 201), r.text)

        baseline = integrity.check_all(self.conn)
        self.assertTrue(all(c["ok"] for c in baseline),
                        [c for c in baseline if not c["ok"]])

        # Rewrite the stored fact. The check replays the journal by entry id,
        # so the row can no longer reproduce itself — which is the whole
        # point of checking the stored facts against the journal.
        self.conn.execute(
            "UPDATE balance_snapshot"
            " SET actual_balance_minor = actual_balance_minor + 12345"
        )

        snap = self._check("snapshot_differences")
        self.assertFalse(snap["ok"])
        self.assertEqual(1, snap["detail"]["mismatch_count"])
        mismatch = snap["detail"]["mismatches"][0]
        self.assertEqual(912345, mismatch["actual_balance_minor"])
        self.assertEqual(900000, mismatch["replayed_ledger_minor"])
        # The tamper touches one snapshot only: every other check still passes.
        for c in integrity.check_all(self.conn):
            if c["name"] != "snapshot_differences":
                self.assertTrue(c["ok"], c)

    def test_check_passes_after_adjustment_reversed(self):
        """Reversing the adjustment does not fail check 6: the replay stops at
        the adjustment entry's id, so later postings cannot unmake it."""
        bank = self._acct("1000")
        self._post("opening", 800000, to_account_id=bank)
        r = self.client.post("/api/snapshots", json={
            "account_id": bank,
            "as_of_date": "2026-11-03",
            "actual_minor": 900000,
            "adjust": True,
        })
        self.assertIn(r.status_code, (200, 201), r.text)
        adj_id = r.json()["adjustment_entry_id"]
        self.assertIsNotNone(adj_id)
        self.assertTrue(self._check("snapshot_differences")["ok"])

        # The reversal is a later entry, so the id-bounded replay excludes it
        # and the snapshot still reproduces the state the recorder saw.
        rv = self.client.post(
            "/api/transactions/%d/reverse" % adj_id,
            json={"reason": "snapshot adjusted in error"},
        )
        self.assertEqual(200, rv.status_code, rv.text)
        self.assertTrue(self._check("snapshot_differences")["ok"])

    def test_check_fails_on_tampered_actual(self):
        """actual_balance_minor is a stored fact; bumping it by 100 makes the
        row irreproducible because the journal still says otherwise."""
        bank = self._acct("1000")
        self._post("opening", 800000, to_account_id=bank)
        r = self.client.post("/api/snapshots", json={
            "account_id": bank,
            "as_of_date": "2026-11-03",
            "actual_minor": 900000,
            "adjust": True,
        })
        self.assertIn(r.status_code, (200, 201), r.text)
        self.assertTrue(self._check("snapshot_differences")["ok"])

        self.conn.execute(
            "UPDATE balance_snapshot"
            " SET actual_balance_minor = actual_balance_minor + 100"
        )

        snap = self._check("snapshot_differences")
        self.assertFalse(snap["ok"])
        self.assertEqual(1, snap["detail"]["mismatch_count"])
        mismatch = snap["detail"]["mismatches"][0]
        self.assertEqual(900100, mismatch["actual_balance_minor"])
        self.assertEqual(900000, mismatch["replayed_ledger_minor"])


class TestBackup(LedgerCase):
    def test_backup_creates_file(self):
        self._seed_books()
        backups = os.path.join(self._tmpdir, "backups")
        path = backup_tool.create_backup(self.db_path, backups)

        self.assertTrue(os.path.exists(path))
        self.assertTrue(os.path.basename(path).startswith("personal-"))
        self.assertTrue(path.endswith(".db"))

        # A backup is only a backup if it opens and holds the same rows.
        got = backup_tool.verify_backup(path)
        self.assertEqual(3, got["journal_entry"])
        self.assertEqual(6, got["journal_line"])

        # No WAL left behind: one file is the whole restore.
        self.assertEqual([], glob.glob(path + "-wal"))

    def test_backup_keeps_thirty(self):
        backups = os.path.join(self._tmpdir, "backups")
        os.makedirs(backups)
        for i in range(35):
            name = "personal-20260101-%04d.db" % i
            with open(os.path.join(backups, name), "w", encoding="utf-8") as fh:
                fh.write("x")

        deleted = backup_tool.prune(backups, 30)
        remaining = sorted(os.listdir(backups))

        self.assertEqual(30, len(remaining))
        self.assertEqual(5, len(deleted))
        # The five oldest go; the newest survive.
        self.assertNotIn("personal-20260101-0000.db", remaining)
        self.assertIn("personal-20260101-0034.db", remaining)

    def test_restore_refuses_to_overwrite_without_force(self):
        self._seed_books()
        backups = os.path.join(self._tmpdir, "backups")
        path = backup_tool.create_backup(self.db_path, backups)

        with self.assertRaises(RuntimeError):
            backup_tool.restore(path, self.db_path, force=False)

        # With force it replaces the live file — but the app must not be holding
        # it open, which on Windows means closing our own handle first.
        self.conn.close()
        backup_tool.restore(path, self.db_path, force=True)
        self.assertEqual(3, backup_tool.verify_backup(self.db_path)["journal_entry"])


if __name__ == "__main__":
    unittest.main()
