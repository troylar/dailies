"""Logical bytes stay separate from filesystem measurements."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, space, web
from dailies.storage import Store


class Breakdown(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "test.db"
        self.enterContext(
            patch.dict(os.environ, HOME=str(self.root), DAILIES_DB=str(self.path), DAILIES_SESSION="")
        )

    def inspect(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            result = cli.main(["storage", "--breakdown", *args])
        return result, out.getvalue()

    def test_existing_only(self):
        self.assertEqual(self.inspect("--json")[0], 1)
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=2")
            self.assertEqual(self.inspect()[0], 1)
            self.assertIn(space.UNAVAILABLE, self.inspect()[1])
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)

    def test_accounting(self):
        file = self.root / "private.txt"
        file.write_bytes(b"a" * 8000)
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("A", "plan", "Sam", title="Sensitive title")
            for _ in range(2):
                store.write("A", "attach", "Sam", add=str(file))
            with db:
                db.execute("CREATE TABLE profile_images(viewer TEXT PRIMARY KEY,png BLOB NOT NULL)")
                db.execute("INSERT INTO profile_images VALUES('Private',zeroblob(1000))")
                db.execute("CREATE TABLE spare(data BLOB)")
                db.execute("INSERT INTO spare VALUES(zeroblob(200000))")
                db.execute("DROP TABLE spare")
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO profile_images VALUES('Pending',zeroblob(10))")
            with patch.object(space, "breakdown", side_effect=AssertionError):
                self.assertNotIn("breakdown", space.inspect(self.path, 0))
                web.view(self.path, "view=storage", None, False)
            code, text = self.inspect("--json")
            self.assertEqual(code, 0)
            self.assertNotIn("private", text.lower())
            self.assertNotIn("Sensitive", text)
            b = json.loads(text)["breakdown"]
            self.assertEqual(b["attachment_bytes"], 8000)
            self.assertEqual(b["photo_bytes"], 1000)
            self.assertGreater(b["reusable_bytes"], 0)
            self.assertEqual(b["page_bytes"], 9000 + b["other_bytes"] + b["reusable_bytes"])
            self.assertEqual(
                web.view(self.path, "view=storage&breakdown=1", None, False)[2]["breakdown"], b
            )
            self.assertIn("Reusable inside SQLite", self.inspect()[1])
            with patch.object(space, "ROW_LIMIT", 1):
                self.assertIn(space.PARTIAL, self.inspect()[1])
                partial = space.breakdown(self.path)
                self.assertIsNone(partial["attachment_bytes"])
                self.assertIsNone(partial["other_bytes"])
                self.assertEqual(partial["photo_bytes"], 1000)
            db.rollback()
