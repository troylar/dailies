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

from dailies import cli, readiness, recovery, vault_import
from dailies.storage import Store
from dailies.tracker import Error


class StorageCheck(unittest.TestCase):
    def test_incompatible_hierarchy_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "work.db"
            archive = root / "offline.db"
            target = root / "copy.backup.vault"
            with closing(Store(source).db):
                recovery.snapshot(source, archive)
            original = archive.read_bytes()
            failure = sqlite3.DatabaseError(readiness.INDEX_ERROR)
            with patch.object(sqlite3, "connect") as connect:
                probe = connect.return_value
                probe.execute.side_effect = [
                    None,
                    None,
                    sqlite3.OperationalError("unsafe use of json_extract()"),
                ]
                connect.side_effect = [failure, probe]
                result = readiness.inspect(archive)
                self.assertEqual(result["integrity"], "unchecked")
                self.assertFalse(result["ready"])
                self.assertEqual(result["blockers"][-1], readiness.INDEX_BLOCKER)
                self.assertNotIn("malformed database", str(result))
                self.assertEqual(connect.call_args.args, (":memory:",))
                self.assertEqual(probe.execute.call_args_list[0].args, ("PRAGMA trusted_schema=OFF",))
                probe.close.assert_called_once()
                connect.side_effect = [failure, probe]
                probe.execute.side_effect = [
                    None,
                    None,
                    sqlite3.OperationalError("unsafe use of json_extract()"),
                ]
                with self.assertRaisesRegex(Error, "hierarchy index"):
                    vault_import.convert(archive, target)
                self.assertFalse(target.exists())
                self.assertEqual(original, archive.read_bytes())

    def test_index_diagnosis_requires_matching_runtime_evidence(self):
        failure = sqlite3.DatabaseError(readiness.INDEX_ERROR)
        with patch.object(sqlite3, "connect") as connect:
            self.assertFalse(readiness._index_incompatible(sqlite3.DatabaseError("private detail")))
            connect.assert_not_called()
            self.assertFalse(readiness._index_incompatible(failure))
            connect.side_effect = sqlite3.OperationalError("out of memory")
            self.assertFalse(readiness._index_incompatible(failure))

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
