"""A project written by an earlier version of the team server opens, reads the same and still checks.

The files in tests/fixtures were written by those versions' own code, from made-up data: group 1 has the
history chain, and group 2 also the journal's entries, a corrected run and a run still going.
"""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path

from dailies.tracker import Error

try:
    from dailies.server import sqlite_chain, sqlite_earlier, sqlite_upgrades
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

FIXTURES = Path(__file__).parent / "fixtures"


class Earlier(Home):
    def put(self, group: int) -> dict:
        """Make Portal the project an earlier version wrote, with the ID its hashes cover."""
        found = json.loads((FIXTURES / f"earlier_group{group}.json").read_text())
        self.server.time = found["now"]
        access = self.settings.folder / "access.db"
        projects = self.settings.folder / "projects"
        with closing(sqlite3.connect(access)) as db, db:
            mine = db.execute("SELECT id FROM projects WHERE name='Portal'").fetchone()[0]
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for table in tables:
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                column = "id" if table == "projects" else "project"
                if column in columns:
                    statement = f"UPDATE {table} SET {column}=? WHERE {column}=?"
                    db.execute(statement, (found["project"], mine))
        (projects / f"{mine}.db").unlink()
        self.file = projects / f"{found['project']}.db"
        self.file.touch(mode=0o600)
        with closing(sqlite3.connect(self.file)) as db:
            db.executescript("\n".join(found["sql"]))
            db.execute(f"PRAGMA user_version={int(found['pragmas']['user_version'])}")
        return found

    def sql(self, statement: str, path: Path | None = None) -> list:
        with closing(sqlite3.connect(path or self.file)) as db, db:
            return db.execute(statement).fetchall()

    def tables(self, path: Path | None = None) -> set[str]:
        return {row[0] for row in self.sql("SELECT name FROM sqlite_master WHERE type='table'", path)}

    def upgrade(self) -> list[str]:
        with redirect_stdout(io.StringIO()):
            return sqlite_upgrades.upgrade(self.settings.folder)

    def check(self, seen: str | None = None) -> str:
        return self.work.check_history(self.olive, "Portal", seen)[0]

    def entries(self) -> list[dict]:
        return self.work.journal(self.olive, "Portal", limit=200)["entries"]

    def test_a_saved_mark_still_matches_after_the_upgrade(self):
        for group in (1, 2):
            with self.subTest(group=group):
                self.setUp()
                found = self.put(group)
                self.assertEqual(
                    sqlite_chain.check(self.file, found["project"], found["mark"]), found["mark"]
                )
                self.assertIn("chain", self.tables(), "Checking changed the file.")
                with self.assertRaisesRegex(Error, "Start the server once"):
                    self.entries()
                self.assertEqual(self.upgrade(), ["Portal"])
                self.assertNotIn("chain", self.tables())
                self.assertEqual(self.check(found["mark"]), found["mark"])
                self.assertEqual(self.upgrade(), [])

    def test_entries_read_as_they_did(self):
        found = self.put(2)
        self.upgrade()
        read = self.entries()
        # Every entry now names a "for", empty where nobody stood behind it, as the server's own did.
        before = [row | {"for": row["for"] or dict(id=None, email=None)} for row in found["entries"]]
        self.assertEqual(
            [{name: row[name] for name in old} for row, old in zip(read, before, strict=False)], before
        )
        self.assertEqual(len(read), len(before))

    def test_new_work_follows_the_old_and_the_old_mark_holds(self):
        found = self.put(2)
        self.upgrade()
        self.work.call(self.olive, "Portal", "add_tasks", dict(issue="A-1", tasks=["After"]))
        (run,) = self.work.operate(self.olive, "Portal", "runs", {})["runs"]
        self.assertEqual((run["run"], run["what"]), ("r3", "live tests"))
        on = self.work.operate(self.olive, "Portal", "runs", dict(branch="feature/z"))["runs"]
        self.assertEqual([row["run"] for row in on], ["r3"])
        self.assertNotEqual(self.check(), found["mark"])
        number = int(found["mark"].partition(":")[0])
        self.assertGreater(int(self.check().partition(":")[0]), number)

    def test_the_file_from_before_is_kept_for_the_way_back(self):
        found = self.put(2)
        self.upgrade()
        copies = self.settings.folder / "before-upgrade" / "earlier-layout"
        kept = copies / "projects" / self.file.name
        self.assertIn("chain", self.tables(kept))
        self.assertEqual(sqlite_chain.check(kept, found["project"], found["mark"]), found["mark"])
        self.assertTrue((copies / "access.db").exists())

    def test_a_change_to_an_old_row_still_shows(self):
        for change in (
            "UPDATE journal SET body=replace(body,'unit tests','unit toasts') WHERE kind='test.started'",
            "UPDATE journal SET late=late-2 WHERE number=1",
            "UPDATE journal SET late=late-2 WHERE kind='ci.finished'",
            "UPDATE journal SET source='person' WHERE kind='ci.finished'",
        ):
            with self.subTest(change=change):
                self.setUp()
                found = self.put(2)
                self.upgrade()
                self.sql(change)
                self.assertIsNone(sqlite_chain.check(self.file, found["project"]))

    def test_a_file_whose_chain_and_entries_differ_is_left_as_it_was(self):
        for change in (
            "DELETE FROM journal WHERE kind='ci.finished'",
            "DELETE FROM chain WHERE number=(SELECT max(number) FROM chain)",
        ):
            with self.subTest(change=change):
                self.setUp()
                self.put(2)
                self.sql(change)
                before = self.sql("SELECT * FROM chain")
                with self.assertRaisesRegex(Error, "Portal could not be upgraded"):
                    self.upgrade()
                self.assertEqual(self.sql("SELECT * FROM chain"), before)
                self.assertNotIn("earlier_journal", self.tables())

    def test_a_damaged_file_is_not_taken_for_an_earlier_one(self):
        self.put(1)
        self.file.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.Error):
            sqlite_earlier.found(self.file)
        self.assertFalse(sqlite_upgrades._laid_out_earlier(self.file))
