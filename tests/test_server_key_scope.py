"""What a key is for: the results-only key, and the upgrade that added the place to keep it."""

import io
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import backups, cli, operations, sqlite_store
    from dailies.server.access import Access, Refused
    from dailies.server.roles import Action
    from dailies.server.sqlite_projects import Projects
    from dailies.server.sqlite_store import SqliteStore
    from dailies.server.store import StoreError
    from tests.server_kit import OWNER
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class ResultsOnly(Home):
    def setUp(self):
        super().setUp()
        self.ci, self.token = self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)
        self.caller = self.access.use_key(self.token)

    def post(self, **more):
        arguments = dict(source_id="7:1", result="passed", name="tests") | more
        return self.work.operate(self.caller, "Portal", "ci_result", arguments)

    def test_it_adds_a_result_and_is_told_only_that_it_was_kept(self):
        told = self.post(issue="A-1", commit="abc")
        self.assertEqual(set(told), {"entry", "kind", "result", "run", "source_id"})
        self.assertEqual(self.post(issue="A-1", commit="abc"), told)
        entry = self.work.journal(self.olive, "Portal")["entries"][-1]
        self.assertEqual(
            (entry["source"], entry["basis"], entry["actor"]["type"], entry["issue"]["key"]),
            ("ci", "ci", "ci", "A-1"),
        )
        self.assertEqual(self.post(source_id="8:1", issue="NOPE-1")["kind"], "ci.finished")
        self.assertIsNone(self.work.journal(self.olive, "Portal")["entries"][-1]["issue"])

    def test_it_can_do_nothing_else(self):
        for action in Action:
            with self.subTest(action):
                if action == Action.REPORT:
                    self.access.permit(self.caller, action, "Portal")
                    continue
                with self.assertRaises(Refused):
                    self.access.permit(self.caller, action, "Portal")
        with self.assertRaises(Refused):
            self.post_to_field()
        self.assertEqual([can for _, can in self.access.rights(self.caller)], [{Action.REPORT}])

    def test_other_senders_still_hear_of_an_unknown_issue(self):
        arguments = dict(source_id="9:1", result="passed", issue="NOPE-1")
        with self.assertRaises(Error):
            self.work.operate(self.olive, "Portal", "ci_result", arguments)

    def post_to_field(self):
        arguments = dict(source_id="1:1", result="passed")
        return self.work.operate(self.caller, "Field", "ci_result", arguments)

    def test_it_is_for_one_project_and_one_purpose(self):
        with self.assertRaisesRegex(Error, "one project"):
            self.access.add_key(self.olive, "two", ["Portal", "Field"], results_only=True)
        with self.assertRaisesRegex(Error, "not both"):
            self.access.add_key(self.olive, "both", ["Portal"], read_only=True, results_only=True)

    def test_a_scope_nobody_knows_allows_nothing(self):
        for scope in ("", "admin", "WRITE"):
            with self.subTest(scope):
                self.access.store.db.execute("UPDATE keys SET scope=? WHERE id=?", (scope, self.ci.id))
                for action in Action:
                    with self.assertRaises(Refused):
                        self.access.permit(self.caller, action, "Portal")
                self.assertEqual([can for _, can in self.access.rights(self.caller)], [frozenset()])

    def test_the_commands_make_and_show_it(self):
        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["--data", str(self.settings.folder), *args]) or 0
            return code, out.getvalue() + err.getvalue()

        code, said = run("key", "add", "job", "--project", "Portal", "--results-only")
        self.assertEqual(code, 0, said)
        self.assertIn("adds results only", run("key", "list")[1])
        self.assertIn('"scope": "results"', run("key", "list", "--json")[1])


class Upgrade(Home):
    """A server that stored no scope yet, as format 2 did."""

    def setUp(self):
        # Today's code also asks who is view only, so that table is there while the server is filled.
        filling = (*sqlite_store.STEPS[:2], sqlite_store.STEPS[3])
        with patch.multiple(sqlite_store, STEPS=filling, SCHEMA_VERSION=2):
            with patch.object(SqliteStore, "add_key", self.old_add_key):
                super().setUp()
                _, self.reader = self.access.add_key(self.olive, "reader", ["Portal"], read_only=True)
                self.access.store.close()
        self.file = self.settings.folder / "access.db"
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("DROP TABLE viewers")
        self.new = sqlite_store.SCHEMA_VERSION
        self.copy = self.settings.folder / "before-upgrade" / f"format-2-to-{self.new}" / "access.db"

    @staticmethod
    def old_add_key(store, key, digest):
        row = (key.id, digest, key.name, key.person, int(key.read_only), key.created, key.expires)
        store.db.execute(
            "INSERT INTO keys(id,digest,name,person,read_only,created,expires) VALUES (?,?,?,?,?,?,?)", row
        )
        places = [(key.id, project) for project in key.projects]
        store.db.executemany("INSERT INTO key_projects(key_id,project) VALUES (?,?)", places)

    def sql(self, path, query):
        with closing(sqlite3.connect(path)) as db:
            return db.execute(query).fetchall()

    def open(self):
        store = SqliteStore(self.file)
        self.addCleanup(store.close)
        return Access(store, via="test", clock=self.server.clock)

    def test_keys_keep_what_they_could_do(self):
        access = self.open()
        for secret, allowed in (
            (self.secret, {Action.READ, Action.CHANGE}),
            (self.reader, {Action.READ}),
        ):
            caller = access.use_key(secret)
            for action in (Action.READ, Action.CHANGE):
                with self.subTest(action=action, allowed=allowed):
                    if action in allowed:
                        access.permit(caller, action, "Portal")
                    else:
                        with self.assertRaises(Refused):
                            access.permit(caller, action, "Portal")
        self.assertEqual(
            self.sql(self.file, "SELECT scope FROM keys ORDER BY name"), [("write",), ("read",)]
        )

    def test_the_file_is_copied_first_with_nothing_that_lets_anybody_in(self):
        self.open()
        self.assertEqual(self.sql(self.copy, "PRAGMA user_version"), [(2,)])
        self.assertEqual(self.sql(self.copy, "SELECT count(*) FROM keys WHERE removed IS NULL"), [(0,)])
        self.assertEqual(self.sql(self.copy, "SELECT count(*) FROM sessions"), [(0,)])
        self.assertEqual(self.copy.stat().st_mode & 0o077, 0)
        self.open()  # A second start copies nothing again.
        self.assertEqual(self.sql(self.copy, "PRAGMA user_version"), [(2,)])

    def test_an_upgrade_that_stops_half_way_changes_nothing(self):
        broken = (*sqlite_store.STEPS[:2], sqlite_store.STEPS[2].split(";")[0] + ";nonsense")
        with patch.object(sqlite_store, "STEPS", broken):
            with self.assertRaises(StoreError):
                SqliteStore(self.file)
        self.assertEqual(self.sql(self.file, "PRAGMA user_version"), [(2,)])
        self.assertNotIn("scope", [row[1] for row in self.sql(self.file, "PRAGMA table_info(keys)")])
        self.open()
        self.assertEqual(self.sql(self.file, "PRAGMA user_version"), [(self.new,)])

    def test_it_stays_as_it_was_when_the_copy_cannot_be_made(self):
        (self.settings.folder / "before-upgrade").write_text("in the way")
        with self.assertRaisesRegex(StoreError, "could not be copied"):
            SqliteStore(self.file)
        self.assertEqual(self.sql(self.file, "PRAGMA user_version"), [(2,)])

    def test_a_backup_from_before_restores_into_this_version(self):
        with patch.multiple(sqlite_store, STEPS=sqlite_store.STEPS[:2], SCHEMA_VERSION=2):
            made = backups.Backups(self.settings, clock=self.server.clock).make()
        fresh = self.moved()
        backups.Backups(fresh, clock=self.server.clock).restore(made.name, keep_keys=True)
        with closing(SqliteStore(fresh.folder / "access.db")) as store:
            access = Access(store, via="test", clock=self.server.clock)
            work = Projects(access, fresh.folder)
            caller = access.use_key(self.reader)
            arguments = dict(source_id="1:1", result="passed")
            with self.assertRaises(Refused):
                work.operate(caller, "Portal", "ci_result", arguments)
            self.assertTrue(work.operate(caller, "Portal", "journal", {}, operations.Sent())["entries"])
            self.assertTrue(access.act_as(OWNER))


if __name__ == "__main__":
    unittest.main()
