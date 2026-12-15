"""Read-only inspection must never imply migration approval."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dailies import cli, readiness, recovery
from dailies.storage import Store


class StorageCheck(unittest.TestCase):
    def test_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "original.db"
            out = Path(tmp) / "offline.db"
            with redirect_stdout(io.StringIO()) as text:
                readiness.show(path, False)
            self.assertIn("unavailable", text.getvalue())
            self.assertFalse(path.exists())
            s = Store(path)
            with closing(s.db):
                s.write("A", "plan", "Sam", title="Do not log this")
                names = set(Path(tmp).iterdir())
                self.assertIn("-wal", readiness.inspect(path)["sidecars"])
                self.assertEqual(names, set(Path(tmp).iterdir()))
                recovery.snapshot(path, out)
            self.assertIn("WAL", readiness.inspect(path)["blockers"][-1])
            data = out.read_bytes()
            with patch.dict(os.environ, DAILIES_DB=str(out)), redirect_stdout(io.StringIO()) as output:
                cli.main(["storage-check", "--json"])
                result = json.loads(output.getvalue())
                cli.main(["storage-check"])
            self.assertNotIn("Do not log", output.getvalue())
            self.assertFalse(result["ready"])
            self.assertEqual(result["integrity"], "quick-check passed")
            self.assertEqual(out.read_bytes(), data)
            with patch("shutil.disk_usage", return_value=SimpleNamespace(free=0)):
                self.assertIn("space", readiness.inspect(out)["blockers"][-1])
            with patch.object(
                readiness, "inventory", side_effect=[(out.stat(), {}), (out.stat(), {"-wal": 0})]
            ):
                self.assertEqual(readiness.inspect(out)["integrity"], "unchecked")
            with patch.object(readiness, "inventory", side_effect=OSError("Do not log")):
                self.assertNotIn("Do not log", str(readiness.inspect(out)))
            with closing(sqlite3.connect(out)) as db:
                db.execute("PRAGMA user_version=99")
            self.assertIn("schema", readiness.inspect(out)["blockers"][-1])
            out.write_bytes(b"invalid")
            self.assertIn("Unrecognized", readiness.inspect(out)["blockers"][-1])

    def test_unsuccessful_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA user_version=6")
                for table in ("events", "summaries", "metadata"):
                    db.execute(f"CREATE TABLE {table}(id INTEGER)")
                db.execute("PRAGMA writable_schema=ON")
                db.execute("UPDATE sqlite_master SET rootpage=2 WHERE name='metadata'")
                db.commit()
            self.assertEqual(readiness.inspect(path)["integrity"], "failed")
