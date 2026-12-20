"""Tests for core/db.py — 6 tests."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest

from core.db import connect, cursor_id, default_db_path, execute, q, q1, tx
from core.errors import ValidationError


class TestDB(unittest.TestCase):
    """Tests for core/db.py."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = connect(self.db_path)

    def tearDown(self):
        self.conn.close()
        try:
            shutil.rmtree(self.tmpdir)
        except PermissionError:
            pass

    def test_wal_enabled(self):
        row = q1(self.conn, "PRAGMA journal_mode")
        self.assertEqual(row[0], "wal")

    def test_foreign_keys_enforced(self):
        row = q1(self.conn, "PRAGMA foreign_keys")
        self.assertEqual(row[0], 1)

        self.conn.execute(
            "CREATE TABLE parents (id INTEGER PRIMARY KEY)"
        )
        self.conn.execute(
            "CREATE TABLE children ("
            "  id INTEGER PRIMARY KEY,"
            "  parent_id INTEGER REFERENCES parents(id)"
            ")"
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO children VALUES (1, 999)"
            )

    def test_tx_rolls_back_on_exception(self):
        self.conn.execute("CREATE TABLE t (id INTEGER)")

        with self.assertRaises(RuntimeError):
            with tx(self.conn):
                self.conn.execute("INSERT INTO t VALUES (1)")
                raise RuntimeError("boom")

        row = q1(self.conn, "SELECT COUNT(*) FROM t")
        self.assertEqual(row[0], 0)

        with tx(self.conn) as got:
            self.assertEqual(got, self.conn)
            self.conn.execute("INSERT INTO t VALUES (2)")

        row = q1(self.conn, "SELECT COUNT(*) FROM t")
        self.assertEqual(row[0], 1)

    def test_execute_and_cursor_id(self):
        self.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        cur = execute(self.conn, "INSERT INTO t (v) VALUES (:v)", v="a")
        new_id = cursor_id(cur)
        self.assertIsInstance(new_id, int)
        self.assertGreater(new_id, 0)
        row = q1(self.conn, "SELECT v FROM t WHERE id = :id", id=new_id)
        self.assertEqual(row["v"], "a")

    def test_named_params(self):
        rows = q(
            self.conn, "SELECT :a AS a, :b AS b", a=1, b="x"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["a"], 1)
        self.assertEqual(rows[0]["b"], "x")

        rows = q(
            self.conn, "SELECT :a AS x, :a AS y", a=7
        )
        self.assertEqual(rows[0]["x"], 7)
        self.assertEqual(rows[0]["y"], 7)

        self.assertIsNone(
            q1(self.conn, "SELECT 1 AS a WHERE 0")
        )

    def test_named_params_reject_unknown(self):
        with self.assertRaises(ValidationError) as ctx:
            q(self.conn, "SELECT :missing AS m", other=1)
        self.assertEqual(ctx.exception.code, "unknown_param")

        with self.assertRaises(ValidationError) as ctx:
            q(self.conn, "SELECT 1", unused=42)
        self.assertEqual(ctx.exception.code, "unknown_param")

    def test_mixed_params_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            q(self.conn, "SELECT ? AS a, :b AS b", b=1)
        self.assertEqual(ctx.exception.code, "mixed_params")

    def test_default_db_path_prefers_env(self):
        old = os.environ.get("PF_DB")
        os.environ["PF_DB"] = self.db_path
        try:
            self.assertEqual(default_db_path(), self.db_path)
        finally:
            if old is None:
                os.environ.pop("PF_DB", None)
            else:
                os.environ["PF_DB"] = old

    def test_default_db_path_is_repo_root_not_cwd(self):
        """Regression: the default must not follow the CWD.

        A CWD-relative default let the server migrate one database (at the
        repo root) while requests opened another (at ./data/personal.db of
        whatever directory the process was launched from) — a silent split
        brain, or a hard failure when no such directory exists.
        """
        old_env = os.environ.pop("PF_DB", None)
        old_cwd = os.getcwd()
        try:
            os.chdir(self.tmpdir)
            repo_root = os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))
            )
            expected = os.path.join(repo_root, "data", "personal.db")
            self.assertEqual(default_db_path(), expected)
        finally:
            os.chdir(old_cwd)
            if old_env is not None:
                os.environ["PF_DB"] = old_env
