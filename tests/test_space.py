"""Read-only local accounting and a reproducible two-writer SQLITE_FULL rehearsal."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from dailies import cli, space, web, withdrawals
from dailies.storage import Store
from dailies.tracker import Error


class Space(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "local.db"
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), DAILIES_DB=str(self.path)))

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            code = cli.main(["storage", *args])
        return code, out.getvalue()

    def test_on_demand(self):
        self.assertEqual(self.command("--json")[0], 1)
        self.assertEqual(web.view(self.path, "view=storage", None, False)[0], 503)
        self.assertFalse(self.path.exists())
        with self.assertRaises(Error):
            self.command("--reserve-mib", "-1")
        with self.assertRaises(Error):
            web.view(self.path, "view=storage", None, True)
        with (
            closing(Store(self.path).db),
            patch("dailies.space.shutil.disk_usage", return_value=SimpleNamespace(free=1024)),
        ):
            files = {p.name: p.stat().st_size for p in self.root.glob("local.db*")}
            code, text = self.command("--reserve-mib", "1", "--json")
            self.assertEqual(code, 0)
            status, tag, report = web.view(self.path, "view=storage&reserve=1", None, False)
            self.assertEqual((status, tag, report), (200, "", json.loads(text)))
            self.assertNotIn(str(self.root), text)
            self.assertEqual(report["logical"], sum(files.values()))
            self.assertEqual(report["headroom"], 1024 - 1024**2)
            self.assertIn("allocated", self.command()[1])
            self.assertEqual(files, {p.name: p.stat().st_size for p in self.root.glob("local.db*")})

    def test_protected_and_partial(self):
        for suffix, ext in (("vault", ".cipher"), ("backup.vault", ".snapshot")):
            root = self.root / f"work.{suffix}"
            root.mkdir()
            file = root / ("a" * 32 + ext)
            file.write_bytes(b"fixture")
            (root / "other").write_bytes(b"excluded")
            with patch("dailies.vault.backend", side_effect=AssertionError):
                self.assertEqual(space.measure(root)["logical"], 7)
            Path(str(file) + "-wal").hardlink_to(file)
            self.assertIn("error", space.measure(root))
        self.path.symlink_to(file)
        self.assertIn("error", space.measure(self.path))
        with patch("dailies.space.shutil.disk_usage", side_effect=OSError):
            self.assertIn("error", space.measure(root / "other"))
        info = file.stat()
        one = SimpleNamespace(st_mode=info.st_mode, st_dev=0, st_ino=1, st_size=10)
        with patch.object(
            Path, "lstat", side_effect=[one, FileNotFoundError, FileNotFoundError, FileNotFoundError]
        ):
            self.assertIsNone(space.measure(self.path)["allocated"])
        self.assertEqual(space.size(None), "Unknown")

    def test_full_rolls_back_before_second_writer_commits(self):
        first = Store(self.path)
        first.write("T", "plan", "Dev", title="Example")
        held = Event()
        waiting = Event()
        page_count = first.db.execute("PRAGMA page_count").fetchone()[0]
        page_size = first.db.execute("PRAGMA page_size").fetchone()[0]
        first.db.execute(f"PRAGMA max_page_count={page_count}")

        def second():
            other = Store(self.path)
            with closing(other.db):
                other.db.set_trace_callback(lambda sql: waiting.set() if sql == "BEGIN IMMEDIATE" else None)
                held.set()
                self.assertTrue(start.wait(10))
                return other.write("T", "note", "Second", detail="Committed")[0]

        start = Event()

        def read_after_lock(key):
            start.set()
            self.assertTrue(waiting.wait(10))
            return original(key)

        original = first.read
        with closing(first.db), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(second)
            self.assertTrue(held.wait(10))
            with (
                patch.object(first, "read", read_after_lock),
                self.assertRaises(sqlite3.OperationalError) as caught,
            ):
                first.write("T", "note", "First", detail="Test data " * page_size)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
            self.assertFalse(first.db.in_transaction)
            receipt = future.result(timeout=10)
        check = Store(self.path)
        with closing(check.db):
            self.assertEqual(check.db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(check.latest_sequence(), 2)
            (note,) = [e for e in check.read("T").events if e["kind"] == "note"]
            self.assertEqual(note["detail"], "Committed")
            self.assertEqual(
                withdrawals.identity(withdrawals.source(check.db), 2, "T", note), receipt["note"]
            )
            check.write("T", "note", "First", detail="Retry")
            self.assertEqual(check.latest_sequence(), 3)
