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

        # Archive the bank account while it still holds postings. The report
        # skips archived accounts, so its assets silently drop to zero while the
        # postings are still on disk — money that vanished from the screen but
        # not from the journal. Reclassifying an account would NOT do: the
        # identity is algebraically invariant to a type change.
        self.conn.execute("UPDATE account SET archived = 1 WHERE code = '1000'")

        identity = self._check("net_worth_identity")
        self.assertFalse(identity["ok"])
        self.assertNotEqual(0, identity["detail"]["report_vs_raw_drift_minor"])
        # The journal itself is intact: this is a reporting drift, not a broken entry.
        self.assertTrue(self._check("entries_balance")["ok"])
        self.assertTrue(self._check("journal_totals")["ok"])
        # And the account check notices the archived account independently.
        self.assertFalse(self._check("line_accounts")["ok"])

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

        # Rewrite the stored difference. The check replays the journal while
        # ignoring the adjustment entry, so the row can no longer reproduce
        # itself — which is the whole point of recording both figures.
        self.conn.execute("UPDATE balance_snapshot SET difference_minor = 12345")

        snap = self._check("snapshot_differences")
        self.assertFalse(snap["ok"])
        self.assertEqual(1, snap["detail"]["mismatch_count"])
        mismatch = snap["detail"]["mismatches"][0]
        self.assertEqual(12345, mismatch["stored_difference_minor"])
        self.assertEqual(100000, mismatch["recomputed_difference_minor"])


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
