"""A change made to a server project's history afterwards shows."""

import argparse
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies.storage import Store
from dailies.tracker import Error

try:
    from dailies.server import backups, cli, sqlite_chain
    from dailies.server.access import Access
    from dailies.server.sqlite_projects import Projects
    from dailies.server.sqlite_store import SqliteStore
    from tests.server_kit import OWNER
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class Chain(Home):
    def setUp(self):
        super().setUp()
        self.portal = next(p for p in self.access.projects(self.olive) if p.name == "Portal")
        self.file = self.settings.folder / "projects" / f"{self.portal.id}.db"

    def change(self, action="start", task="1", **more):
        fields = dict(issue="A-1", task=task, action=action, **more)
        return self.work.call(self.olive, "Portal", "change_task", fields)

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.file)) as db, db:
            return db.execute(statement, values).fetchall()

    def check(self, seen=None):
        return self.work.check_history(self.olive, "Portal", seen)

    def history(self):
        """Give the project a few rows of history."""
        self.change()
        self.change("wait", text="Ship it?", waiting_on=OWNER)
        self.change("done")

    def test_every_change_is_chained_as_it_is_written(self):
        self.history()
        mark, waiting = self.check()
        rows = self.sql("SELECT count(*) FROM events")[0][0]
        self.assertEqual((int(mark.partition(":")[0]), waiting), (rows, 0))
        self.assertEqual(self.sql("SELECT sum(late) FROM journal"), [(0,)])

    def test_a_changed_row_is_caught(self):
        self.history()
        seq, raw = self.sql("SELECT seq,event FROM events ORDER BY seq DESC LIMIT 1")[0]
        edits = {
            "a text": dict(json.loads(raw), user="mallory@example.com"),
            "a number": dict(json.loads(raw), at=1),
            "a new field": dict(json.loads(raw), note="x"),
            "a removed field": {k: v for k, v in json.loads(raw).items() if k != "entry"},
        }
        for what, event in edits.items():
            with self.subTest(what):
                self.sql("UPDATE events SET event=? WHERE seq=?", json.dumps(event), seq)
                with self.assertRaisesRegex(Error, "changed at entry"):
                    self.check()
        self.sql("UPDATE events SET event=? WHERE seq=?", "not json", seq)
        with self.assertRaisesRegex(Error, "changed at entry"):
            self.check()
        self.sql("UPDATE events SET event=?,feature='B-9' WHERE seq=?", raw, seq)
        with self.assertRaisesRegex(Error, "changed at entry"):
            self.check()

    def test_a_deleted_row_is_caught(self):
        self.history()
        self.sql("DELETE FROM events WHERE seq=2")
        with self.assertRaisesRegex(Error, "changed at entry 2"):
            self.check()

    def test_a_row_put_among_the_old_ones_is_caught(self):
        self.history()
        self.sql("DELETE FROM journal WHERE number=(SELECT max(number) FROM journal)")
        self.sql("UPDATE journal SET seq=seq+100 WHERE number=(SELECT max(number) FROM journal)")
        self.sql("UPDATE events SET seq=seq+100 WHERE seq=(SELECT max(seq)-1 FROM events)")
        with self.assertRaises(Error):
            self.check()

    def test_rows_cut_off_the_end_show_against_a_saved_mark(self):
        self.history()
        mark = self.check()[0]
        self.sql("DELETE FROM events WHERE seq=(SELECT max(seq) FROM events)")
        self.sql("DELETE FROM journal WHERE number=(SELECT max(number) FROM journal)")
        self.check()
        with self.assertRaisesRegex(Error, "no longer matches"):
            self.check(mark)
        with self.assertRaisesRegex(Error, "Use the NUMBER:HASH"):
            self.check("nonsense")

    def test_the_same_text_gives_different_hashes_in_different_places(self):
        key = bytes(16)
        hidden = sqlite_chain._hidden({"a": "yes", "b": ["yes"]}, key, ())
        self.assertNotEqual(hidden["a"], hidden["b"]["list"][0])

    def test_an_older_version_still_writes_and_the_gap_is_chained_later(self):
        self.history()
        before = self.check()[0]
        older = Store(self.file, existing=True)  # It knows nothing of the chain.
        with closing(older.db):
            older.write("A-1", "note", "olive", user=OWNER, detail="Written without a chain")
        self.assertEqual(self.check()[1], 1)
        self.work.call(self.olive, "Portal", "add_tasks", dict(issue="A-1", tasks=["Two"]))
        self.assertEqual(self.check(before)[1], 0)
        self.assertEqual(self.sql("SELECT sum(late) FROM journal"), [(1,)])
        self.assertEqual(self.sql("PRAGMA user_version"), [(6,)])

    def test_history_without_a_chain_is_chained_before_the_server_answers(self):
        self.sql("DROP TABLE journal")
        self.assertEqual(self.check(), ("0:", 2))
        self.assertEqual(self.check("0:"), ("0:", 2))  # The mark it printed is accepted.
        other = next(p for p in self.access.projects(self.olive) if p.name == "Field")
        (self.settings.folder / "projects" / f"{other.id}.db").write_bytes(b"damaged")
        with redirect_stdout(io.StringIO()) as said:
            sqlite_chain.seal_all(self.settings.folder)
        self.assertIn("could not chain the history of Field", said.getvalue())
        self.assertEqual(self.check()[1], 0)
        self.assertEqual(self.sql("SELECT sum(late) FROM journal"), [(2,)])

    def test_an_imported_project_is_chained(self):
        with tempfile.TemporaryDirectory() as folder:
            local = Store(Path(folder) / "local.db")
            with closing(local.db):
                local.write("W-1", "plan", "dana", user="dana", title="Made up", project="Web")
                project, _ = self.work.bring_in(self.olive, "Web", local)
        mark, waiting = self.work.check_history(self.olive, project.name)
        self.assertEqual((mark.partition(":")[0], waiting), ("1", 0))

    def test_writers_at_the_same_time_stay_in_order(self):
        tasks = [f"T{number}" for number in range(12)]
        self.work.call(self.olive, "Portal", "add_tasks", dict(issue="A-1", tasks=tasks))
        failed = []

        def work(task):
            # Each request on a running server opens its own connections, so each writer does too.
            try:
                with closing(SqliteStore(self.settings.folder / "access.db")) as store:
                    access = Access(store, via="server", rules=self.settings.rules)
                    projects = Projects(access, self.settings.folder)
                    for action in ("start", "done"):
                        fields = dict(issue="A-1", task=str(task), action=action)
                        projects.call(access.act_as(OWNER), "Portal", "change_task", fields)
            except Exception as error:
                failed.append(error)

        threads = [threading.Thread(target=work, args=(task,)) for task in range(2, 14)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failed, [])
        self.assertEqual(self.check()[1], 0)
        seqs = [seq for (seq,) in self.sql("SELECT seq FROM journal ORDER BY number")]
        self.assertEqual(seqs, sorted(seqs))

    def test_the_same_change_sent_twice_adds_one_row(self):
        arguments = dict(issue="A-1", task="1", action="start")
        for _ in range(2):
            self.work.send(self.olive, "Portal", "change_task", arguments, "once")
        self.assertEqual(self.check()[0].partition(":")[0], "3")

    def test_a_restored_server_has_the_same_chain(self):
        self.history()
        mark = self.check()[0]
        self.backups.make()
        fresh = self.moved()
        backups.Backups(fresh, clock=self.server.clock).restore(None)
        copy = fresh.folder / "projects" / self.file.name
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(sqlite_chain.verify(db, self.portal.id, mark), (mark, 0))

    def backup_command(self):
        with patch.object(cli, "settings", return_value=self.settings):
            with patch.object(backups, "Backups", return_value=self.backups):
                cli.backup_make(argparse.Namespace(json=False))

    def entries(self, action):
        entries, names = self.access.log(self.olive, 100)
        return [(names[e.project], e.outcome, e.detail) for e in entries if e.action == action]

    def test_a_backup_records_each_projects_mark(self):
        self.history()
        made = self.backups.make()
        self.assertEqual((made.incomplete, made.changed), (False, ()))
        found = self.entries("history.mark")
        self.assertEqual([row[:2] for row in found], [("Field", "done"), ("Portal", "done")])
        self.assertEqual(found[1][2], self.check()[0])

    def test_a_history_that_does_not_check_is_reported_and_kept(self):
        self.history()
        self.server.time += 60
        self.backups.make()
        self.sql("DELETE FROM events WHERE seq=2")
        self.server.time += 60
        with redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(Error, "history does not check for Portal"):
                self.backup_command()
        found = self.backups.list()
        self.assertEqual([each.incomplete for each in found], [False, True])
        contents = self.backups.check(found[-1].name)[1]
        self.assertEqual([row["name"] for row in contents.changed], ["Portal"])
        self.assertEqual((len(contents.names), contents.left_out), (3, []))
        outcomes = [row[:2] for row in self.entries("history.mark")][-2:]
        self.assertEqual(outcomes, [("Field", "done"), ("Portal", "refused")])

    def test_a_history_cut_short_since_the_last_backup_is_reported(self):
        self.history()
        self.backups.make()
        self.sql("DELETE FROM events WHERE seq=(SELECT max(seq) FROM events)")
        self.sql("DELETE FROM journal WHERE number=(SELECT max(number) FROM journal)")
        self.check()
        self.server.time += 60
        self.assertEqual(self.backups.make().changed, ("Portal",))
        # The last good mark still counts, so it is not forgotten after one report.
        self.server.time += 60
        self.assertEqual(self.backups.make().changed, ("Portal",))

    def test_a_scheduled_backup_says_which_history_does_not_check(self):
        self.history()
        self.sql("DELETE FROM events WHERE seq=2")
        with redirect_stdout(io.StringIO()) as said:
            backups.make_if_due(self.settings, self.server.clock)
        self.assertIn("incomplete, history does not check for Portal", said.getvalue())

    def test_checking_a_backup_names_the_history_that_does_not_check(self):
        self.sql("DELETE FROM events WHERE seq=1")
        name, contents = self.backups.check(self.backups.make().name)
        self.assertIn("The history does not check for Portal", cli.described(name, contents))

    def test_a_backup_is_still_made_when_the_mark_cannot_be_recorded(self):
        with patch.object(Access, "note_history", side_effect=Error("busy")):
            with redirect_stdout(io.StringIO()) as said:
                made = self.backups.make()
        self.assertEqual([each.name for each in self.backups.list()], [made.name])
        self.assertIn("could not record the history check", said.getvalue())

    def test_a_restore_adds_an_entry_for_each_project(self):
        self.history()
        mark = self.check()[0]
        self.sql("DELETE FROM events WHERE seq=2")
        self.backups.make()
        fresh = self.moved()
        _, contents = backups.Backups(fresh, clock=self.server.clock).restore(None)
        self.assertEqual([row["name"] for row in contents.changed], ["Portal"])
        with closing(SqliteStore(fresh.folder / "access.db")) as store:
            entries = [e for e in store.entries(0, 100) if e.action == "history.restore"]
        self.assertEqual([e.outcome for e in entries], ["done", "refused"])
        self.assertNotIn(mark, [e.detail for e in entries])

    def test_an_import_adds_an_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            local = Store(Path(folder) / "local.db")
            with closing(local.db):
                local.write("W-1", "plan", "dana", user="dana", title="Made up", project="Web")
                project, _ = self.work.bring_in(self.olive, "Web", local)
        mark = self.work.check_history(self.olive, project.name)[0]
        self.assertEqual(self.entries("history.import"), [("Web", "done", mark)])

    def command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            found = cli.main(["--data", str(self.settings.folder), "log", "verify", *args]) or 0
        self.assertEqual(found, 0, err.getvalue())
        return out.getvalue()

    def test_the_check_command_covers_each_project(self):
        self.history()
        mark = self.check()[0]
        self.assertIn(f"Portal {mark}", self.command())
        self.assertEqual(json.loads(self.command("--json"))["projects"]["Portal"]["newest"], mark)
        self.assertNotIn("Field", self.command("--project", "Portal", "--seen", mark))
        older = Store(self.file, existing=True)
        with closing(older.db):
            older.write("A-1", "note", "olive", user=OWNER, detail="Later")
        self.assertIn("1 not chained yet", self.command())
        self.sql("DELETE FROM events WHERE seq=2")
        with self.assertRaisesRegex(Error, "Portal: The history was changed at entry 2"):
            self.command()


if __name__ == "__main__":
    unittest.main()
