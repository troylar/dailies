"""View only: somebody who was promised something, and may open what was promised to them and nothing else."""

import io
import shutil
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import cli, operations, sqlite_store
    from dailies.server.access import Refused
    from dailies.server.roles import VIEWER_MAY, Role
    from dailies.server.sqlite_store import STEPS, SqliteStore
    from dailies.server.store import StoreError
    from tests.test_server_steps import Team
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

VERA = "vera@example.com"
# The access file as version 0.9.0 left it had the first two steps.
RELEASED = 2


class Viewing(Team):
    def setUp(self):
        super().setUp()
        self.view(VERA, "Portal", "Vera")
        self.vera = self.access.act_as(VERA)

    def view(self, email, project, name=""):
        return self.access.set_role(self.olive, email, project, Role.VIEWER, name)

    def rows(self, table):
        with closing(sqlite3.connect(self.settings.folder / "access.db")) as db:
            return db.execute(
                f"SELECT people.email,projects.name FROM {table} JOIN people ON people.id=person"
                " JOIN projects ON projects.id=project ORDER BY 1,2"
            ).fetchall()

    def places(self, email):
        return tuple([p for e, p in self.rows(table) if e == email] for table in ("roles", "viewers"))

    def promised(self, **more):
        given = dict(what="The import fix", to=VERA, issues=["A-1"]) | more
        return self.ask("promise", self.olive, **given)["promise"]


class OneOrTheOther(Viewing):
    def test_a_role_takes_the_place_of_view_only(self):
        self.assertEqual(self.places(VERA), ([], ["Portal"]))
        self.assertTrue(self.access.set_role(self.olive, VERA, "Portal", Role.MEMBER))
        self.assertEqual(self.places(VERA), (["Portal"], []))
        self.assertFalse(self.access.set_role(self.olive, VERA, "Portal", Role.MEMBER))

    def test_view_only_takes_the_place_of_a_role_and_of_its_keys(self):
        self.access.add_owner(self.olive, "second@example.com")
        key = self.access.add_key(self.dana, "laptop", ["Portal"])[1]
        self.assertTrue(self.view("dana@example.com", "Portal"))
        self.assertEqual(self.places("dana@example.com"), ([], ["Portal"]))
        with self.assertRaises(Refused):
            self.access.use_key(key)
        self.assertFalse(self.view("dana@example.com", "Portal"))

    def test_a_member_elsewhere_keeps_the_key_for_that_project(self):
        self.access.set_role(self.olive, "dana@example.com", "Field", Role.MEMBER)
        key = self.access.add_key(self.dana, "laptop", ["Portal", "Field"])[1]
        self.view("dana@example.com", "Portal")
        rights = self.access.rights(self.access.use_key(key))
        self.assertEqual([project.name for project, _ in rights], ["Field"])

    def test_the_same_holds_when_the_store_is_asked_directly(self):
        person = self.access.store.person_by_email(VERA).id
        store = self.access.store
        with store.transaction():
            store.set_role(person, self.portal.id, Role.CLIENT)
        self.assertEqual(self.places(VERA), (["Portal"], []))
        with store.transaction():
            store.set_viewer(person, self.portal.id)
        self.assertEqual(self.places(VERA), ([], ["Portal"]))

    def test_a_change_that_fails_leaves_what_was_there(self):
        with patch.object(self.access, "_record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.access.set_role(self.olive, VERA, "Portal", Role.MEMBER)
        self.assertEqual(self.places(VERA), ([], ["Portal"]))

    def test_an_owner_has_neither(self):
        self.access.set_role(self.olive, VERA, "Portal", Role.MEMBER)
        self.view(VERA, "Portal")
        self.access.add_owner(self.olive, VERA)
        self.assertEqual(self.places(VERA), ([], []))
        with self.assertRaisesRegex(Error, "already open every project"):
            self.view(VERA, "Portal")


class Managing(Viewing):
    def test_a_manager_adds_changes_and_removes_and_each_is_recorded(self):
        self.assertTrue(self.access.set_role(self.max, "zoe@example.com", "Portal", Role.VIEWER, "Zoe"))
        self.access.set_role(self.max, "zoe@example.com", "Portal", Role.CLIENT)
        self.view("zoe@example.com", "Portal")
        self.access.drop_role(self.max, "zoe@example.com", "Portal")
        self.assertEqual(self.places("zoe@example.com"), ([], []))
        zoe = self.access.store.person_by_email("zoe@example.com").id
        entries = [e for e in self.access.log(self.olive, 100)[0] if e.subject == zoe]
        self.assertEqual(
            [(e.action, e.detail) for e in entries],
            [
                ("person.add", ""),
                ("role.set", "view only"),
                ("role.set", "view only to client"),
                ("role.set", "client to view only"),
                ("role.remove", "view only"),
            ],
        )

    def test_managers_see_them_in_the_list_of_people(self):
        for caller in (self.olive, self.max):
            found = {row.person.email: (row.role, row.project) for row in self.access.people(caller)}
            self.assertEqual((found[VERA][0], found[VERA][1].name), (Role.VIEWER, "Portal"))
        self.assertEqual(self.access.people(self.dana), [])
        self.assertEqual(self.access.people(self.vera), [])

    def test_the_command_names_them_view_only(self):
        def run(*words):
            args = cli.parser().parse_args(["person", *words])
            args.settings = None
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                args.run(self.access, args, self.olive)
            return out.getvalue()

        self.assertIn(f"{VERA}  Vera  view only on Portal", run("list"))
        words = run("add", "zoe@example.com", "--project", "Portal", "--role", "viewer")
        self.assertIn("zoe@example.com is now view only on Portal.", words)

    def test_only_a_signed_in_manager_may_not_a_key_or_a_member(self):
        self.access.set_role(self.olive, "max@example.com", "Field", Role.CLIENT)
        for caller, project in (
            (self.key, "Portal"),
            (self.dana, "Portal"),
            (self.vera, "Portal"),
            (self.max, "Field"),
        ):
            with self.subTest(caller=caller.person, project=project), self.assertRaises(Refused):
                self.access.set_role(caller, "zoe@example.com", project, Role.VIEWER)
        with self.assertRaises(Refused):
            self.access.drop_role(self.key, VERA, "Portal")
        self.assertEqual(self.places(VERA), ([], ["Portal"]))

    def test_only_an_owner_makes_a_manager_view_only(self):
        self.access.set_role(self.olive, "mona@example.com", "Portal", Role.MANAGER)
        with self.assertRaisesRegex(Refused, "Only an owner"):
            self.access.set_role(self.max, "mona@example.com", "Portal", Role.VIEWER)

    def test_a_manager_can_invite_one_who_never_signed_in(self):
        from dailies.server.sign_in import SignIn

        self.assertTrue(SignIn(self.access, self.settings.lengths).invite(self.max, VERA))

    def test_one_holds_no_key(self):
        with self.assertRaises(Refused):
            self.access.add_key(self.vera, "bot", ["Portal"])


class WhatOneMayOpen(Viewing):
    def test_of_every_operation_only_the_two_promise_reads(self):
        uid = self.promised()
        self.assertEqual(VIEWER_MAY, {"promises", "show_promise"})
        inputs = dict(promises={}, show_promise=dict(promise=uid))
        for name in operations.BY_NAME:
            with self.subTest(name):
                if name in VIEWER_MAY:
                    self.assertTrue(self.ask(name, self.vera, **inputs[name]))
                else:
                    with self.assertRaises(Error) as refused:
                        self.work.operate(
                            self.vera, "Portal", name, self.filled(name), operations.Sent("u")
                        )
                    self.assertNotIsInstance(refused.exception, StoreError)
                    self.assertIn('No project "Portal"', str(refused.exception))

    def filled(self, name):
        """Give every required input, so that what refuses is the check of who asks."""
        inputs = operations.BY_NAME[name].inputs
        samples = dict(string="x", integer=1, boolean=True, array=["x"], object={})
        real = dict(result="passed", steps=[dict(label="Build", meaning="active")])
        return {
            field: real.get(field, samples[inputs.fields[field].get("type", "string")])
            for field in inputs.required
        }

    def test_only_what_was_promised_to_them_and_confirmed(self):
        mine = self.promised()
        self.promised(to="dana@example.com")
        unsure = self.ask("promise", self.key, what="y", to=VERA, issues=["A-1"])["promise"]
        found = self.ask("promises", self.vera)["promises"]
        self.assertEqual([row["promise"] for row in found], [mine])
        self.assertEqual((found[0]["by"], found[0]["to"]), ("Olive", "Vera"))
        self.assertEqual(self.ask("show_promise", self.vera, promise=mine)["promise"]["to"], "Vera")
        with self.assertRaisesRegex(Error, "no promise with that ID"):
            self.ask("show_promise", self.vera, promise=unsure)

    def test_a_viewer_of_another_project_sees_nothing_here(self):
        self.view("zoe@example.com", "Field")
        zoe = self.access.act_as("zoe@example.com")
        uid = self.promised(to="zoe@example.com")
        for name, inputs in (("promises", {}), ("show_promise", dict(promise=uid))):
            with self.subTest(name), self.assertRaisesRegex(Error, 'No project "Portal"'):
                self.ask(name, zoe, **inputs)

    def test_what_they_may_open_ends_at_once(self):
        uid = self.promised()
        ends = dict(
            from_the_project=lambda: self.access.drop_role(self.olive, VERA, "Portal"),
            from_the_server=lambda: self.access.remove_person(self.olive, VERA),
            with_the_project=lambda: self.access.remove_project(self.olive, "Portal"),
        )
        for name, end in ends.items():
            with self.subTest(name):
                saved = self.settings.folder / "saved.db"
                self.access.store.db.execute("VACUUM INTO ?", (str(saved),))
                self.assertTrue(self.ask("show_promise", self.vera, promise=uid))
                end()
                with self.assertRaises(Error):
                    self.ask("show_promise", self.vera, promise=uid)
                self.assertEqual(self.places(VERA), ([], []))
                with closing(sqlite3.connect(saved)) as old:
                    old.backup(self.access.store.db)
                saved.unlink()

    def test_who_is_only_a_viewer(self):
        self.assertTrue(self.access.view_only(self.vera))
        self.assertEqual([p.name for p in self.access.viewing(self.vera)], ["Portal"])
        self.assertEqual(self.access.rights(self.vera), [])
        self.access.set_role(self.olive, VERA, "Field", Role.MEMBER)
        self.assertFalse(self.access.view_only(self.vera))
        self.assertEqual([p.name for p in self.access.viewing(self.vera)], ["Portal"])
        for caller in (self.olive, self.dana, self.key):
            self.assertFalse(self.access.view_only(caller))
            self.assertEqual(self.access.viewing(caller), [])


class Upgrading(unittest.TestCase):
    """The access file as 0.9.0 left it, with people, keys, invitations and passkeys in it."""

    ROWS = (
        (
            "people",
            "('p1','olive@example.com','Olive',1,1,NULL),('p2','dana@example.com','Dana',0,2,NULL),"
            "('p3','gone@example.com','Gone',0,3,4)",
        ),
        ("projects", "('j1','Portal','portal',1,NULL),('j2','Old','old',1,9)"),
        ("roles", "('p2','j1','member')"),
        (
            "keys",
            "('k1','d1','laptop','p2',0,5,9999999999,NULL,6),('k2','d2','reader','p2',1,5,9999999999,7,NULL)",
        ),
        ("key_projects", "('k1','j1')"),
        ("activity", "(1,1,'p1','','cli','server.start','done','','p1','','h')"),
        ("settings", "('name','value')"),
        ("invites", "('i1','p2',9999999999)"),
        ("accounts", "('github','77','p1')"),
        ("sessions", "('s1','p1',1,1,9999999999,1,0)"),
        ("passkeys", "('c1','p1',X'0102',3,'Phone',1)"),
        ("flows", "('f1','sign-in','{}',9999999999)"),
    )

    def setUp(self):
        import tempfile

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "access.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            for step in STEPS[:RELEASED]:
                db.executescript(step)
            for table, values in self.ROWS:
                db.execute(f"INSERT INTO {table} VALUES {values}")
            db.execute(f"PRAGMA application_id={sqlite_store.APPLICATION_ID}")
            db.execute(f"PRAGMA user_version={RELEASED}")
        self.path.chmod(0o600)
        self.released = self.read(self.path)

    def read(self, path, columns=None):
        with closing(sqlite3.connect(path)) as db:
            found = {}
            for table, _ in self.ROWS:
                names = (columns or {}).get(table) or [
                    r[1] for r in db.execute(f"PRAGMA table_info({table})")
                ]
                found[table] = (
                    names,
                    sorted(map(repr, db.execute(f"SELECT {','.join(names)} FROM {table}"))),
                )
            return found

    def version(self, path):
        with closing(sqlite3.connect(path)) as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    def copy(self):
        return self.path.parent / "before-upgrade" / f"format-{RELEASED}-to-{len(STEPS)}" / "access.db"

    def test_every_released_table_is_the_same_row_for_row(self):
        SqliteStore(self.path).close()
        columns = {table: names for table, (names, _) in self.released.items()}
        self.assertEqual(self.read(self.path, columns), self.released)
        self.assertEqual(self.version(self.path), len(STEPS))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM viewers").fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_the_new_step_alone_changes_no_released_table(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            for step in STEPS[RELEASED:-1]:
                db.executescript(step)
        before = self.read(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(STEPS[-1])
        self.assertEqual(self.read(self.path), before)

    def test_a_copy_is_saved_first_and_putting_it_back_works(self):
        SqliteStore(self.path).close()
        copy = self.copy()
        self.assertEqual(self.version(copy), RELEASED)
        self.assertEqual(copy.stat().st_mode & 0o077, 0)
        self.assertEqual(self.read(copy)["people"], self.released["people"])
        for extra in ("-wal", "-shm"):
            Path(f"{self.path}{extra}").unlink(missing_ok=True)
        shutil.copyfile(copy, self.path)
        # The older release opens it: its steps are the first two.
        with patch.object(sqlite_store, "STEPS", STEPS[:RELEASED]):
            with patch.object(sqlite_store, "SCHEMA_VERSION", RELEASED):
                SqliteStore(self.path).close()
        self.assertEqual(self.version(self.path), RELEASED)

    def test_an_older_release_refuses_the_new_file_and_says_why(self):
        SqliteStore(self.path).close()
        with patch.object(sqlite_store, "SCHEMA_VERSION", RELEASED):
            with self.assertRaisesRegex(StoreError, "A newer version of Dailies made this server data"):
                SqliteStore(self.path)
        self.assertEqual(self.version(self.path), len(STEPS))


if __name__ == "__main__":
    unittest.main()
