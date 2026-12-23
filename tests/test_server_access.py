"""Server access: every role against every action, keys that must fail, and a log that cannot be edited."""

import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, server_access
from dailies.server_access import APPROVE, CHANGE, CLIENT_VIEW, DAY, PEOPLE, VIEW, Caller, Refused
from dailies.tracker import Error

NOW = 1_800_000_000.0
# Written from the table in docs/server.md, not from the code.
EXPECTED = {
    "owner": {VIEW, CLIENT_VIEW, CHANGE, APPROVE, PEOPLE},
    "manager": {VIEW, CLIENT_VIEW, CHANGE, APPROVE, PEOPLE},
    "member": {VIEW, CLIENT_VIEW, CHANGE},
    "client": {CLIENT_VIEW},
    "nobody": set(),
}


class AccessCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "server" / "work.db-access"
        self.db = server_access.connect(self.path, create=True)
        self.addCleanup(self.db.close)
        self.callers = {}
        for name in EXPECTED:
            uid = server_access.add_person(self.db, name, name == "owner", "test", NOW)
            self.callers[name] = Caller(uid, name)
            if name in server_access.ROLES:
                server_access.set_role(self.db, name, "portal", name, "test", NOW)

    def refused(self, message, call, *args, **values):
        with self.assertRaises(Refused) as caught:
            call(*args, **values)
        self.assertEqual(str(caught.exception), message)

    def fails(self, text, call, *args, **values):
        with self.assertRaisesRegex(Error, text):
            call(*args, **values)

    def key(self, person="member", projects=("portal",), change=True, days=90):
        made = server_access.add_key(self.db, person, "Laptop", list(projects), change, days, "test", NOW)
        return made["key"]

    def last(self):
        return server_access.entries(self.db, limit=1)[0]


class Decisions(AccessCase):
    def test_every_role_and_action(self):
        for name, caller in self.callers.items():
            for action in (*server_access.ACTIONS, "something new"):
                with self.subTest(role=name, action=action):
                    if action in EXPECTED[name]:
                        server_access.decide(self.db, caller, action, "portal", NOW)
                    else:
                        with self.assertRaises(Refused):
                            server_access.decide(self.db, caller, action, "portal", NOW)
                        self.assertEqual(self.last()["event"], "refused")
                        self.assertEqual(self.last()["action"], action)

    def test_other_projects_look_the_same_as_missing_ones(self):
        for name in ("manager", "member", "client", "nobody"):
            for project in ("field-app", "no-such-project", None, ""):
                with self.subTest(role=name, project=project):
                    call = (server_access.decide, self.db, self.callers[name], VIEW, project, NOW)
                    self.refused("Project not found.", *call)
        self.refused(
            server_access.NOT_ALLOWED,
            server_access.decide, self.db, self.callers["member"], APPROVE, "portal", NOW,
        )  # fmt: skip

    def test_an_unknown_role_in_the_file_allows_nothing(self):
        with self.db:
            self.db.execute("UPDATE members SET role='boss' WHERE role='manager'")
        self.assertEqual(
            server_access.allowed(self.db, self.callers["manager"], "portal", NOW), frozenset()
        )

    def test_removal_applies_to_someone_already_signed_in(self):
        key = server_access.open_key(self.db, self.key(), NOW)
        server_access.decide(self.db, key, VIEW, "portal", NOW)
        result = server_access.remove_person(self.db, "member", "test", NOW)
        self.assertEqual(result, dict(person="member", projects=1, keys=1))
        for caller in (self.callers["member"], key):
            self.refused("Project not found.", server_access.decide, self.db, caller, VIEW, "portal", NOW)
        # A new person with the same name starts with nothing.
        uid = server_access.add_person(self.db, "Member", False, "test", NOW)
        self.assertFalse(server_access.allowed(self.db, Caller(uid, "Member"), "portal", NOW))

    def test_a_removed_owner_has_no_rights_left(self):
        server_access.set_owner(self.db, "nobody", True, "test", NOW)
        server_access.remove_person(self.db, "owner", "test", NOW)
        self.assertFalse(server_access.allowed(self.db, self.callers["owner"], "portal", NOW))


class People(AccessCase):
    def test_the_only_owner_stays(self):
        for call in (
            lambda: server_access.remove_person(self.db, "owner", "test", NOW),
            lambda: server_access.set_owner(self.db, "owner", False, "test", NOW),
        ):
            self.fails("Add another owner first", call)
        self.assertTrue(server_access.set_owner(self.db, "manager", True, "test", NOW)["changed"])
        self.assertFalse(server_access.set_owner(self.db, "manager", True, "test", NOW)["changed"])
        self.assertTrue(server_access.set_owner(self.db, "owner", False, "test", NOW)["changed"])

    def test_names(self):
        for name in ("", " x", "a\nb", "x" * 61):
            self.fails("Use a name of", server_access.add_person, self.db, name, False, "test", NOW)
            self.fails(
                "Use a key name",
                server_access.add_key, self.db, "member", name, ["portal"], True, 1, "test", NOW,
            )  # fmt: skip
        self.fails("already on", server_access.add_person, self.db, "OWNER", False, "test", NOW)
        self.fails("Nobody named", server_access.remove_person, self.db, "ghost", "test", NOW)

    def test_a_manager_gives_only_smaller_roles(self):
        def give(caller, name, project, role):
            who = self.callers[caller]
            return server_access.set_role(self.db, name, project, role, caller, NOW, caller=who)

        self.assertTrue(give("manager", "nobody", "portal", "member")["changed"])
        self.assertFalse(give("manager", "nobody", "portal", "member")["changed"])
        self.assertTrue(give("manager", "nobody", "portal", "client")["changed"])
        self.assertTrue(give("manager", "nobody", "portal", None)["changed"])
        self.refused(server_access.NOT_ALLOWED, give, "manager", "nobody", "portal", "manager")
        self.assertEqual((self.last()["event"], self.last()["role"]), ("refused", "manager"))
        self.assertTrue(give("owner", "nobody", "portal", "manager")["changed"])
        # Nor can a manager take away another manager's role.
        self.refused(server_access.NOT_ALLOWED, give, "manager", "nobody", "portal", None)
        self.refused("Project not found.", give, "manager", "nobody", "field-app", "member")
        self.refused(server_access.NOT_ALLOWED, give, "member", "nobody", "portal", "member")
        self.fails("Choose manager", give, "owner", "nobody", "portal", "boss")

    def test_rights_are_checked_again_under_the_lock(self):
        with patch.object(server_access, "decide"):  # The caller lost the role right after this check.
            for name in ("member", "nobody"):
                call = (server_access.set_role, self.db, "client", "portal", None, name, NOW)
                self.refused(server_access.NOT_ALLOWED, *call, caller=self.callers[name])

    def test_a_key_made_by_an_owner_cannot_give_access(self):
        caller = server_access.open_key(self.db, self.key("owner"), NOW)
        call = (server_access.set_role, self.db, "nobody", "portal", "member", "owner", NOW)
        self.refused(server_access.NOT_ALLOWED, *call, caller=caller)


class Keys(AccessCase):
    def test_a_key_is_limited_to_its_projects_and_person(self):
        server_access.set_role(self.db, "member", "field-app", "member", "test", NOW)
        caller = server_access.open_key(self.db, self.key(), NOW)
        self.assertEqual(server_access.allowed(self.db, caller, "portal", NOW), {VIEW, CLIENT_VIEW, CHANGE})
        self.refused("Project not found.", server_access.decide, self.db, caller, CHANGE, "field-app", NOW)
        self.assertEqual(self.last()["key"], "Laptop")
        server_access.set_role(self.db, "member", "portal", "client", "test", NOW)
        self.assertEqual(server_access.allowed(self.db, caller, "portal", NOW), {CLIENT_VIEW})

    def test_read_only(self):
        caller = server_access.open_key(self.db, self.key(change=False), NOW)
        self.assertEqual(server_access.allowed(self.db, caller, "portal", NOW), {VIEW, CLIENT_VIEW})

    def test_a_key_never_exceeds_its_person_when_made(self):
        self.fails("cannot change every", self.key, "client")
        self.fails("cannot view every", self.key, "client", change=False)
        self.fails("cannot change every", self.key, projects=("portal", "field-app"))
        self.fails("at least one", self.key, projects=())
        for days in (0, 366):
            self.fails("Choose 1 to 365", self.key, days=days)

    def test_bad_keys_get_one_answer(self):
        value = self.key(days=1)
        uid = value.split("_")[1]
        count = len(server_access.entries(self.db))
        for wrong in (
            "",
            "x",
            "_",
            "other_" + value.split("_", 1)[1],
            f"dailies_{'0' * 16}_abc",
            "clé_ü_é",
        ):
            self.refused(server_access.BAD_KEY, server_access.open_key, self.db, wrong, NOW)
        self.assertEqual(len(server_access.entries(self.db)), count)
        self.refused(server_access.BAD_KEY, server_access.open_key, self.db, value + "x", NOW)
        self.assertEqual(self.last()["reason"], "wrong secret")
        self.assertEqual(server_access.open_key(self.db, value, NOW + DAY - 1).key, uid)
        self.refused(server_access.BAD_KEY, server_access.open_key, self.db, value, NOW + DAY)
        self.assertEqual(self.last()["reason"], "expired")
        self.assertTrue(server_access.cancel_key(self.db, uid, "test", NOW)["changed"])
        self.assertFalse(server_access.cancel_key(self.db, uid, "test", NOW)["changed"])
        self.refused(server_access.BAD_KEY, server_access.open_key, self.db, value, NOW)
        self.assertEqual(self.last()["reason"], "canceled")
        self.fails("No key has that ID", server_access.cancel_key, self.db, "ghost", "test", NOW)

    def test_an_expired_or_canceled_key_stops_an_open_session(self):
        value = self.key(days=1)
        caller = server_access.open_key(self.db, value, NOW)
        self.assertFalse(server_access.allowed(self.db, caller, "portal", NOW + DAY))
        server_access.cancel_key(self.db, caller.key, "test", NOW)
        self.assertFalse(server_access.allowed(self.db, caller, "portal", NOW))

    def test_the_secret_is_never_stored(self):
        value = self.key()
        secret = value.split("_", 2)[2]
        self.assertGreaterEqual(len(secret), 43)  # 256 random bits.
        self.assertNotIn(secret, "\n".join(self.db.iterdump()))
        self.assertNotIn(secret.encode(), self.path.read_bytes())

    def test_a_busy_key_is_logged_once_an_hour(self):
        value = self.key()
        for seconds in (0, 1, 3599, 3600, 3700):
            server_access.open_key(self.db, value, NOW + seconds)
        used = [row for row in server_access.entries(self.db) if row["event"] == "key used"]
        self.assertEqual([row["at"] for row in used], [NOW + 3600, NOW])


class Log(AccessCase):
    def test_entries_cannot_be_changed(self):
        for statement in ("UPDATE log SET entry='{}'", "DELETE FROM log"):
            with self.assertRaisesRegex(sqlite3.Error, "cannot be changed"), self.db:
                self.db.execute(statement)

    def test_changes_made_around_dailies_are_found(self):
        good = server_access.check_log(self.db)
        self.assertTrue(good["ok"])
        self.assertEqual(good["entries"], 8)
        self.db.execute("DROP TRIGGER log_is_final")
        self.db.execute("DROP TRIGGER log_is_kept")
        original = self.db.execute("SELECT entry FROM log WHERE seq=3").fetchone()[0]
        self.db.execute("UPDATE log SET entry='{}' WHERE seq=3")
        self.assertEqual(server_access.check_log(self.db)["problem"], 3)
        self.db.execute("UPDATE log SET entry=? WHERE seq=3", (original,))
        self.assertEqual(server_access.check_log(self.db), good)
        self.db.execute("DELETE FROM log WHERE seq=8")
        # Only the saved code shows that the newest entry is gone.
        self.assertNotEqual(server_access.check_log(self.db)["code"], good["code"])
        self.db.execute("DELETE FROM log WHERE seq=5")
        self.assertEqual(server_access.check_log(self.db)["problem"], 5)

    def test_many_writers_keep_one_chain(self):
        def refuse(number):
            with closing(server_access.connect(self.path)) as db, self.assertRaises(Refused):
                server_access.decide(db, self.callers["nobody"], VIEW, f"project-{number}", NOW)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(refuse, range(40)))
        self.assertEqual(server_access.check_log(self.db)["entries"], 48)

    def test_two_first_owners_create_the_records_once(self):
        path = self.path.with_name("new-access")

        def start(name):
            with closing(server_access.connect(path, create=True)) as db:
                server_access.add_person(db, name, True, "test", NOW)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(start, [f"Owner {number}" for number in range(8)]))
        with closing(server_access.connect(path)) as db:
            self.assertEqual(server_access.check_log(db)["entries"], 8)

    def test_newer_records_are_left_alone(self):
        self.db.execute("PRAGMA user_version=2")
        self.fails("newer version", server_access.connect, self.path)

    def test_another_command_created_the_tables_while_this_one_waited(self):
        path = self.path.with_name("raced-access")
        server_access.connect(path, create=True).close()
        real = server_access.writing

        def race(db):
            path_db = sqlite3.connect(path)
            path_db.execute("PRAGMA user_version=1")
            path_db.close()
            return real(db)

        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA user_version=0")
        with patch.object(server_access, "writing", race):
            server_access.connect(path).close()

    def test_the_file_is_private(self):
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_ten_times_todays_size(self):
        """500 people on 20 projects each and 100,000 log entries. Decisions stay quick."""
        with self.db:
            self.db.executemany(
                "INSERT INTO people VALUES (?,?,0,?,NULL)",
                [(f"p{n}", f"Person {n}", NOW) for n in range(500)],
            )
            self.db.executemany(
                "INSERT INTO members VALUES (?,?,'member',?)",
                [(f"p{n}", f"project-{(n * 7 + m) % 1000}", NOW) for n in range(500) for m in range(20)],
            )
            self.db.execute(
                """WITH RECURSIVE n(i) AS (SELECT 9 UNION ALL SELECT i+1 FROM n WHERE i<100000)
                   INSERT INTO log SELECT i,'{"at":1,"event":"key used","who":"x"}',zeroblob(48) FROM n"""
            )
        started = time.perf_counter()
        for n in range(500):
            caller = Caller(f"p{n}", f"Person {n}")
            server_access.decide(self.db, caller, CHANGE, f"project-{n * 7 % 1000}", NOW)
            self.assertFalse(server_access.allowed(self.db, caller, f"project-{(n * 7 + 500) % 1000}", NOW))
        self.assertEqual(len(server_access.entries(self.db, before=50_000)), server_access.PAGE)
        self.assertEqual(len(server_access.people(self.db)), 505)
        self.assertLess(time.perf_counter() - started, 5)


class Commands(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.database = self.root / "work.db"
        values = dict(HOME=temp.name, DAILIES_FEATURE="", DAILIES_SESSION="", DAILIES_PROJECT="")
        values.update(DAILIES_DB=str(self.database), DAILIES_USER="dana")
        self.enterContext(patch.dict(os.environ, values))

    def run_cli(self, *args, code=0):
        self.errors = io.StringIO()
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(self.errors):
            self.assertEqual(cli.main(args) or 0, code)
        return output.getvalue()

    def server(self, *args, code=0):
        return self.run_cli("server", *args, code=code)

    def data(self, *args, code=0):
        return json.loads(self.server(*args, "--json", code=code))

    def fails(self, text, *args):
        with self.assertRaisesRegex(Error, text):
            self.server(*args)

    def start(self):
        self.run_cli("plan", "WEB-1", "Invite a user", "--project", "Portal")
        self.run_cli("plan", "APP-1", "Scan a badge", "--project", "Field app")
        self.server("add-person", "Dana", "--owner")
        self.server("add-person", "Sam")

    def test_first_use(self):
        self.fails("Add yourself first", "people")
        self.fails("Add yourself first", "add-person", "Sam")
        self.assertFalse(server_access.location(str(self.database)).exists())
        self.assertIn("may manage the whole server", self.server("add-person", "Dana", "--owner"))
        self.fails("Create a project first", "role", "Dana", "Portal", "member")
        self.assertEqual(self.server("people"), "Dana · owner, all projects\n")
        self.assertEqual(self.server("keys"), "No keys yet.\n")

    def test_an_interrupted_first_step_can_be_repeated(self):
        self.fails("Use a name", "add-person", "x" * 61, "--owner")
        self.assertIn("Add yourself first", self.server("people"))
        self.fails("Add yourself first", "add-person", "Sam")

    def test_a_person_from_start_to_finish(self):
        self.start()
        self.assertIn("Sam · no projects yet", self.server("people"))
        self.assertEqual(self.server("role", "sam", "Portal", "member"), "Sam · member on Portal\n")
        self.assertIn("already set", self.server("role", "Sam", "Portal", "member"))
        self.server("role", "Sam", "Field app", "client")
        self.assertIn("Sam · Field app: client · Portal: member", self.server("people"))
        self.fails("Unknown project", "role", "Sam", "Nowhere", "member")
        self.assertIn("no access to Field app", self.server("role", "Sam", "Field app", "none"))
        made = self.data("add-key", "Laptop", "--for", "Sam", "--project", "Portal")
        self.assertIn("read and change · expires", self.server("keys"))
        self.assertEqual([row["keys"] for row in self.data("people")], [0, 1])
        with closing(server_access.connect(server_access.location(str(self.database)))) as db:
            caller = server_access.open_key(db, made["key"], time.time())
            self.assertEqual(caller.name, "Sam")
        self.assertIn("last used", self.server("keys"))
        self.assertIn("projects: 1, keys canceled: 1", self.server("remove-person", "Sam"))
        self.assertIn("already canceled", self.server("cancel-key", made["id"]))
        self.assertEqual(self.data("keys"), [])
        log = self.server("log")
        self.assertIn("dana (on the server) · person removed · Sam", log)
        self.assertIn("key added · Sam · Portal · Laptop", log)
        self.assertNotIn(made["key"].split("_", 2)[2], log)

    def test_keys(self):
        self.start()
        self.server("role", "Sam", "Portal", "member")
        text = self.server("add-key", "Laptop", "--for", "Sam", "--project", "Portal", "--read-only")
        self.assertIn("cannot be shown again", text)
        uid = text.splitlines()[1].split("_")[1]
        self.assertIn("read only", self.server("keys"))
        with patch("dailies.server_admin.time.time", return_value=time.time() + 91 * DAY):
            self.assertIn("expired", self.server("keys"))
        self.assertIn("Laptop · for Sam · canceled", self.server("cancel-key", uid))

    def test_owner(self):
        self.start()
        self.assertEqual(self.server("owner", "Sam", "on"), "Sam · owner\n")
        self.assertIn("already set", self.server("owner", "Sam", "on"))
        self.assertEqual(self.server("owner", "Sam", "off"), "Sam · not an owner\n")
        self.fails("only owner", "owner", "Dana", "off")

    def test_log_pages_and_check(self):
        self.start()
        self.assertIn("Older entries: dailies server log --before 2", self.server("log", "--limit", "1"))
        self.assertNotIn("Older entries", self.server("log", "--before", "2", "--limit", "1"))
        self.fails("1 to 1,000", "log", "--limit", "0")
        self.assertIn("No entry was changed · 2 checked", self.server("log", "--check"))
        with closing(sqlite3.connect(server_access.location(str(self.database)))) as db, db:
            db.execute("DROP TRIGGER log_is_final")
            db.execute("UPDATE log SET entry='{}' WHERE seq=1")
        self.assertIn("Entry 1 was changed", self.server("log", "--check", code=1))

    def test_a_missing_or_older_database_still_lists_people(self):
        self.server("add-person", "Dana", "--owner")
        self.run_cli("plan", "WEB-1", "Invite a user", "--project", "Portal")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DROP TABLE project_registry")
        self.assertIn("Dana", self.server("people"))

    def test_where_it_cannot_run(self):
        with patch.dict(os.environ, DAILIES_SESSION="run-1"):
            self.fails("outside a launched assistant", "people")
        with patch.dict(os.environ, DAILIES_DB=":memory:"):
            self.fails("saved database", "people")
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "team.vault")):
            self.fails("protected workspaces", "people")


if __name__ == "__main__":
    unittest.main()
