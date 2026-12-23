"""Every role against every action, and what a refusal shows and records."""

import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from dailies import privacy
from dailies.server import access, activity, cli
from dailies.server.access import DAY, Access, Caller, Refused
from dailies.server.roles import Action, Role, allowed
from dailies.server.sqlite_store import SqliteStore
from dailies.tracker import Error

NOON = 1_800_000_000
# Written out by hand, so a change to the rules has to be made twice.
EXPECTED = {
    "olive": {"client-view", "read", "change", "approve", "people"},
    "mona": {"client-view", "read", "change", "approve", "people"},
    "dana": {"client-view", "read", "change"},
    "carl": {"client-view"},
    "otto": set(),
}


class Server(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "data" / "access.db"
        self.store = SqliteStore(self.path, create=True)
        self.addCleanup(self.store.close)
        self.time = NOON
        self.access = Access(self.store, via="test", clock=lambda: self.time)
        self.access.start("olive@example.com", "Olive")
        self.olive = self.who("olive")
        for project in ("Portal", "Field"):
            self.access.add_project(self.olive, project)
        for name, role in (("mona", Role.MANAGER), ("dana", Role.MEMBER), ("carl", Role.CLIENT)):
            self.access.set_role(self.olive, f"{name}@example.com", "Portal", role)
            setattr(self, name, self.who(name))
        self.access.set_role(self.olive, "otto@example.com", "Field", Role.MANAGER)
        self.otto = self.who("otto")

    def who(self, name: str) -> Caller:
        return self.access.act_as(f"{name}@example.com")

    def last(self):
        return self.store.last_entry()

    def refused(self, detail: str, call, *args, **options) -> str:
        """Check that the call is refused and recorded, and return what the caller was told."""
        before = self.last().number
        with self.assertRaises(Refused) as caught:
            call(*args, **options)
        entry = self.last()
        self.assertEqual((entry.number, entry.outcome, entry.detail), (before + 1, "refused", detail))
        return str(caught.exception)

    def key(self, caller: Caller, *projects: str, **options) -> Caller:
        return self.access.use_key(
            self.access.add_key(caller, "laptop", projects or ["Portal"], **options)[1]
        )

    def can(self, caller: Caller, action: Action, project: str = "Portal") -> bool:
        try:
            return bool(self.access.permit(caller, action, project))
        except Refused:
            return False


class People(Server):
    def test_every_role_against_every_action(self):
        for name, expected in EXPECTED.items():
            with self.subTest(name):
                found = {str(action) for action in Action if self.can(self.who(name), action)}
                self.assertEqual(found, expected)
        self.assertEqual(allowed(False, None), frozenset())

    def test_a_hidden_project_looks_like_none(self):
        hidden = self.refused("not on the project", self.access.permit, self.dana, Action.READ, "Field")
        missing = self.refused("unknown project", self.access.permit, self.dana, Action.READ, "Nope")
        self.assertEqual(hidden.replace("Field", "X"), missing.replace("Nope", "X"))
        self.assertEqual([p.name for p in self.access.projects(self.dana)], ["Portal"])
        self.assertEqual([p.name for p in self.access.projects(self.olive)], ["Field", "Portal"])

    def test_managers_add_members_and_clients_only(self):
        self.assertTrue(self.access.set_role(self.mona, "new@example.com", "Portal", Role.MEMBER, "New"))
        self.assertTrue(self.access.set_role(self.mona, "new@example.com", "Portal", Role.CLIENT))
        self.assertEqual(self.last().detail, "member to client")
        self.assertFalse(self.access.set_role(self.mona, "new@example.com", "Portal", Role.CLIENT))
        rule = "manager cannot change managers"
        self.refused(rule, self.access.set_role, self.mona, "new@example.com", "Portal", Role.MANAGER)
        self.access.set_role(self.olive, "max@example.com", "Portal", Role.MANAGER)
        self.refused(rule, self.access.set_role, self.mona, "max@example.com", "Portal", Role.CLIENT)
        self.refused(rule, self.access.drop_role, self.mona, "max@example.com", "Portal")
        self.refused("not on the project", self.access.set_role, self.mona, "a@b.co", "Field", Role.CLIENT)
        self.assertIsNone(self.store.person_by_email("a@b.co"))
        self.refused(
            "member cannot people", self.access.set_role, self.dana, "a@b.co", "Portal", Role.CLIENT
        )
        self.assertEqual({m.project.name for m in self.access.people(self.mona)}, {"Portal"})
        self.assertEqual(self.access.people(self.dana), [])
        self.assertEqual(len(self.access.people(self.olive)), 7)

    def test_only_owners_manage_the_server(self):
        for call, *args in (
            (self.access.add_project, "New"),
            (self.access.remove_project, "Portal"),
            (self.access.add_owner, "mona@example.com"),
            (self.access.remove_person, "dana@example.com"),
            (self.access.log, 5),
            (self.access.verify_log,),
            (self.access.keep_log, 90),
            (self.access.prune_log,),
        ):
            with self.subTest(call.__name__):
                self.refused("not an owner", call, self.mona, *args)
        self.refused("not an owner", lambda: list(self.access.export_log(self.mona)))

    def test_removal_works_on_the_next_request(self):
        self.access.drop_role(self.mona, "dana@example.com", "Portal")
        self.assertFalse(self.can(self.dana, Action.READ))
        self.access.remove_person(self.olive, "carl@example.com")
        self.refused("person removed", self.access.permit, self.carl, Action.CLIENT_VIEW, "Portal")
        self.refused("person removed", self.access.permit, Caller("made-up"), Action.READ, "Portal")
        self.assertEqual(self.refused("unknown person", self.who, "carl"), access.NO_ACCESS)
        self.access.set_role(self.olive, "carl@example.com", "Portal", Role.CLIENT)
        self.assertFalse(self.can(self.carl, Action.CLIENT_VIEW))
        self.assertTrue(self.can(self.who("carl"), Action.CLIENT_VIEW))

    def test_there_is_always_an_owner(self):
        message = self.refused("last owner", self.access.remove_person, self.olive, "olive@example.com")
        self.assertIn("Add another owner first", message)
        key = self.key(self.mona)
        self.access.add_owner(self.olive, "mona@example.com")
        self.assertTrue(self.can(key, Action.CHANGE), "keys keep working when their maker becomes an owner")
        self.assertFalse(self.can(key, Action.READ, "Field"), "and reach nothing new")
        self.assertIsNone(self.store.role(self.mona.person, self.store.project_named("Portal").id))
        with self.assertRaisesRegex(Error, "several owners"):
            self.access.act_as(None)
        with self.assertRaisesRegex(Error, "already an owner"):
            self.access.add_owner(self.olive, "mona@example.com")
        with self.assertRaisesRegex(Error, "every project"):
            self.access.set_role(self.olive, "mona@example.com", "Portal", Role.CLIENT)
        self.access.remove_person(self.mona, "olive@example.com")
        self.assertEqual(self.access.act_as(None), self.mona)
        with self.assertRaisesRegex(Error, "already has an owner"):
            self.access.start("late@example.com", "")

    def test_mistakes_change_nothing(self):
        before = self.last()
        for message, call, *args in (
            ("already has that name", self.access.add_project, "PORTAL"),
            ("1 to 100", self.access.add_project, " "),
            ("1 to 100", self.access.add_project, "x" * 101),
            ("full email", self.access.add_owner, "dana"),
            ("full email", self.access.add_owner, "dаna@example.com"),  # A Cyrillic letter.
            ("no role", self.access.drop_role, "nobody@example.com", "Portal"),
            ("no role", self.access.drop_role, "otto@example.com", "Portal"),
            ("not on this server", self.access.remove_person, "nobody@example.com"),
            ("at least one", self.access.add_key, "k", []),
            ("No key", self.access.remove_key, "nope"),
            ("30 to 3650", self.access.keep_log, 5),
        ):
            with self.subTest(message), self.assertRaisesRegex(Error, message):
                call(self.olive, *args)
        self.assertEqual(self.last(), before)
        self.refused("unknown project", self.access.remove_project, self.olive, "Nope")

    def test_a_removed_project_is_gone_for_everyone(self):
        key = self.key(self.dana)
        self.access.remove_project(self.olive, "Portal")
        self.access.add_project(self.olive, "Portal")
        for caller in (self.dana, self.mona, key):
            self.assertFalse(self.can(caller, Action.READ))


class Keys(Server):
    def test_a_key_never_exceeds_its_maker_or_a_member(self):
        for name in ("olive", "mona", "dana"):
            found = {str(a) for a in Action if self.can(self.key(self.who(name)), a)}
            self.assertEqual(found, {"client-view", "read", "change"})
        reader = self.key(self.dana, read_only=True)
        self.assertEqual({str(a) for a in Action if self.can(reader, a)}, {"client-view", "read"})
        self.refused("client cannot change", self.access.add_key, self.carl, "k", ["Portal"])
        self.refused("not on the project", self.access.add_key, self.dana, "k", ["Portal", "Field"])

    def test_a_key_follows_its_makers_role(self):
        key = self.key(self.dana)
        self.access.set_role(self.olive, "dana@example.com", "Portal", Role.CLIENT)
        self.refused("client cannot change", self.access.permit, key, Action.CHANGE, "Portal")
        self.access.drop_role(self.olive, "dana@example.com", "Portal")
        self.access.set_role(self.olive, "dana@example.com", "Portal", Role.MEMBER)
        self.assertTrue(self.can(self.dana, Action.CHANGE))
        self.refused("key does not cover the project", self.access.permit, key, Action.READ, "Portal")

    def test_a_key_stays_on_its_projects(self):
        key = self.key(self.olive)
        self.refused("key does not cover the project", self.access.permit, key, Action.READ, "Field")

    def test_a_key_cannot_manage_access(self):
        key = self.key(self.olive)
        rule = "key cannot manage access"
        for call, *args in (
            (self.access.add_project, "New"),
            (self.access.set_role, "a@b.co", "Portal", Role.CLIENT),
            (self.access.drop_role, "dana@example.com", "Portal"),
            (self.access.add_key, "k", ["Portal"]),
            (self.access.remove_key, key.key),
            (self.access.keys,),
            (self.access.people,),
            (self.access.projects,),
            (self.access.log, 5),
        ):
            with self.subTest(call.__name__):
                self.refused(rule, call, key, *args)

    def test_expired_removed_and_unknown_keys_look_the_same(self):
        _, old = self.access.add_key(self.dana, "old", ["Portal"], days=1)
        key, gone = self.access.add_key(self.dana, "gone", ["Portal"])
        _, left = self.access.add_key(self.mona, "left", ["Portal"])
        caller = self.access.use_key(gone)
        self.access.remove_key(self.dana, key.id)
        self.refused("key removed", self.access.permit, caller, Action.READ, "Portal")
        self.time += DAY
        self.access.remove_person(self.olive, "mona@example.com")
        messages = {
            self.refused("key expired", self.access.use_key, old),
            self.refused("key removed", self.access.use_key, gone),
            self.refused("key removed", self.access.use_key, left),
            self.refused("unknown key", self.access.use_key, "dls_guess"),
        }
        self.assertEqual(messages, {access.BAD_KEY})
        with self.assertRaisesRegex(Error, "No key"):
            self.access.remove_key(self.dana, key.id)

    def test_a_key_fails_even_if_only_its_maker_was_removed(self):
        _, secret = self.access.add_key(self.dana, "k", ["Portal"])
        with self.store.transaction():
            self.store.remove_person(self.dana.person, self.time)
        self.refused("key maker removed", self.access.use_key, secret)

    def test_only_the_maker_or_an_owner_removes_a_key(self):
        key, _ = self.access.add_key(self.dana, "k", ["Portal"])
        self.refused("someone else's key", self.access.remove_key, self.mona, key.id)
        self.assertEqual((self.access.keys(self.mona), self.access.keys(self.dana)), ([], [key]))
        self.assertEqual(self.access.keys(self.olive), [key])
        self.access.remove_key(self.olive, key.id)
        self.assertEqual(self.access.keys(self.olive), [])

    def test_the_secret_is_never_stored(self):
        key, secret = self.access.add_key(self.dana, "k", ["Portal"])
        self.assertGreaterEqual(len(secret), 47)
        self.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        saved = b"".join(path.read_bytes() for path in self.path.parent.iterdir())
        self.assertNotIn(secret.encode(), saved)
        self.assertIn(access.key_digest(secret).encode(), saved)
        self.assertEqual(len(access.key_digest(secret)), 96)
        with self.assertRaisesRegex(Error, "possible access token"):
            privacy.screen(f"use {secret}", "note")

    def test_first_use_each_day_is_recorded(self):
        _, secret = self.access.add_key(self.dana, "k", ["Portal"])
        for seconds in (0, 60, DAY):
            self.time += seconds
            self.access.use_key(secret)
        used = [e for e in self.store.recent(50) if e.action == "key.use"]
        self.assertEqual([e.at for e in used], [NOON + 60 + DAY, NOON])


class Log(Server):
    def test_edits_removals_and_rewrites_are_found(self):
        mark = self.access.verify_log(self.olive)
        self.assertEqual(self.access.verify_log(self.olive, mark), mark)
        self.access.add_project(self.olive, "Third")
        self.assertNotEqual(self.access.verify_log(self.olive, mark), mark)
        number = self.last().number
        for change in (
            "UPDATE activity SET detail='x' WHERE number=3",
            "DELETE FROM activity WHERE number=3",
            "DELETE FROM activity WHERE number=1",
        ):
            with self.subTest(change):
                self.store.db.execute("SAVEPOINT s")
                self.store.db.execute(change)
                with self.assertRaisesRegex(Error, "was changed at entry"):
                    activity.verify(self.store)
                self.store.db.execute("ROLLBACK TO s")
                self.store.db.execute("RELEASE s")
        self.store.db.execute("DELETE FROM activity WHERE number>2")
        activity.verify(self.store)
        with self.assertRaisesRegex(Error, "no longer matches"):
            self.access.verify_log(self.olive, mark)
        self.assertGreater(number, 2)
        with self.assertRaisesRegex(Error, "NUMBER:HASH"):
            self.access.verify_log(self.olive, "3:short")

    def test_old_entries_are_dropped_and_the_rest_still_verifies(self):
        first = self.access.verify_log(self.olive)
        self.assertEqual(self.access.prune_log(self.olive), 0)
        self.time += 40 * DAY
        self.access.add_project(self.olive, "Later")
        kept = self.last().number
        self.assertEqual(self.access.keep_log(self.olive, 30), kept - 1)
        self.assertEqual(self.access.log_days(), 30)
        self.assertEqual(self.store.entries(0, 1)[0].number, kept)
        mark = self.access.verify_log(self.olive, first)
        self.time += 40 * DAY
        self.assertGreater(self.access.prune_log(self.olive), 0)
        self.access.verify_log(self.olive, mark)
        with self.assertRaisesRegex(Error, "older than the log keeps"):
            self.access.verify_log(self.olive, first)

    def test_long_logs_are_read_in_pages(self):
        with patch.object(activity, "PAGE", 3):
            exported = list(self.access.export_log(self.olive))
            self.access.verify_log(self.olive)
        self.assertEqual([e.number for e in exported], list(range(1, len(exported) + 1)))
        self.assertEqual(exported[-1].action, "log.export")

    def test_a_change_and_its_entry_save_together(self):
        with patch.object(self.store, "add_entry", side_effect=Error("full")), self.assertRaises(Error):
            self.access.add_project(self.olive, "Third")
        self.assertIsNone(self.store.project_named("Third"))

    def test_names_that_look_like_secrets_are_refused(self):
        with self.assertRaisesRegex(Error, "possible credential"):
            self.access.add_project(self.olive, "password=hunter2")


class Commands(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), DAILIES_SERVER_DATA=""))
        self.run_command("init", "--email", "olive@example.com", "--name", "Olive")

    def run_command(self, *args: str, text: str = "") -> str:
        with redirect_stdout(StringIO()) as output, patch("sys.stdin", StringIO(text)):
            cli.main(list(args))
        return output.getvalue()

    def data(self, *args: str, **options):
        return json.loads(self.run_command(*args, "--json", **options))

    def fails(self, message: str, *args: str) -> None:
        with self.assertRaisesRegex(Error, message):
            self.run_command(*args)

    def test_a_working_day(self):
        run = self.run_command
        self.assertIn("No projects yet", run("project", "list"))
        self.assertIn("No keys yet", run("key", "list"))
        self.assertIn("Nothing was refused", run("log", "show", "--refused"))
        self.assertIn("Only owners", run("project", "add", "Portal"))
        self.assertEqual(run("project", "list"), "Portal\n")
        add = ("person", "add", "dana@example.com", "--project", "Portal", "--role", "member")
        self.assertIn("is now a member on Portal", run(*add, "--name", "Dana"))
        self.assertFalse(self.data(*add)["changed"])
        self.assertIn("is now an owner", run("person", "add", "omar@example.com", "--owner"))
        olive, dana = ("--as", "olive@example.com"), ("--as", "dana@example.com")
        run(*olive, "project", "add", "Field")
        run(*olive, "person", "add", "pat@example.com", "--project", "Field", "--role", "client")
        self.assertIn(
            "can no longer", run(*olive, "person", "remove", "pat@example.com", "--project", "Field")
        )
        listed = run(*olive, "person", "list")
        for line in (
            "dana@example.com  Dana  member on Portal",
            "pat@example.com  pat@example.com  no projects",
            "olive@example.com  Olive  owner",
        ):
            self.assertIn(line, listed)
        self.assertIn("No people you can manage", run(*dana, "person", "list"))
        file = self.home / "key"
        self.assertNotIn(
            "dls_", run(*dana, "key", "add", "laptop", "--project", "Portal", "--to", str(file))
        )
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertIn("never used", run(*dana, "key", "list"))
        check = ("check", "change", "--project", "Portal")
        self.assertIn("This key can change", run(*check, "--key-file", str(file)))
        self.assertIn("This key can", run(*check, "--key-file", "-", text=file.read_text()))
        self.assertIn("This person can", run(*dana, *check))
        self.assertIn("last used", run(*dana, "key", "list"))
        self.fails("No project", "check", "read", "--project", "Field", "--key-file", str(file))
        shown = run(*olive, "log", "show", "--refused")
        self.assertIn("refused  dana@example.com with key laptop  read issues and tasks  Field", shown)
        self.assertIn("set a role", run(*olive, "log", "show"))
        key = self.data(*dana, "key", "add", "reader", "--project", "Portal", "--read-only")
        self.assertTrue(key["secret"].startswith("dls_"))
        self.assertIn("read only", run(*dana, "key", "list"))
        self.assertIn("no longer works", run(*dana, "key", "remove", key["id"]))
        self.assertIn("dls_", run(*dana, "key", "add", "shown", "--project", "Portal"))
        mark = self.data(*olive, "log", "verify")["newest"]
        self.assertIn(mark, run(*olive, "log", "verify", "--seen", mark))
        exported = [json.loads(line) for line in run(*olive, "log", "export").splitlines()]
        self.assertEqual(exported[0]["action"], "server.start")
        self.assertIn("kept for 90 days", run(*olive, "log", "keep", "90"))
        self.assertIn("Dropped 0", run(*olive, "log", "prune"))
        self.assertIn("was removed", run(*olive, "person", "remove", "dana@example.com", "--everywhere"))
        self.fails("does not work", "check", "read", "--project", "Portal", "--key-file", str(file))
        self.assertIn("Nobody can open it", run(*olive, "project", "remove", "Portal"))

    def test_an_expired_key_says_so(self):
        self.run_command("project", "add", "Portal")
        self.run_command("key", "add", "k", "--project", "Portal", "--days", "1")
        with patch("dailies.server.access.Access.now", return_value=9 * 10**9):
            self.assertIn("expired", self.run_command("key", "list"))

    def test_an_account_without_a_name_is_logged_by_its_number(self):
        unnamed = dict.fromkeys(("LOGNAME", "USER", "LNAME", "USERNAME"), "")
        with patch.dict(os.environ, unnamed), patch("pwd.getpwuid", side_effect=KeyError("no name")):
            self.run_command("project", "add", "Portal")
        entry = json.loads(self.run_command("log", "export").splitlines()[-2])  # The export is last.
        self.assertEqual(entry["via"], f"command line (user {os.getuid()})")

    def test_mistakes(self):
        self.fails("--owner alone", "person", "add", "a@b.co", "--project", "Portal")
        self.fails("--owner alone", "person", "add", "a@b.co", "--role", "client")
        self.fails("--owner alone", "person", "add", "a@b.co")
        self.fails(
            "--owner alone", "person", "add", "a@b.co", "--owner", "--project", "P", "--role", "client"
        )
        self.fails("already set up", "init", "--email", "a@b.co")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.run_command("log", "keep", "soon")

    def test_a_failed_setup_can_be_retried(self):
        data = ("--data", str(self.home / "other"))
        self.fails("full email", *data, "init", "--email", "olive")
        self.run_command(*data, "init", "--email", "olive@example.com")
        shared = self.home / "shared"
        shared.mkdir()
        shared.chmod(0o770)
        data = ("--data", str(shared))
        self.fails("chmod 700", *data, "init", "--email", "olive@example.com")
        self.assertEqual(list(shared.iterdir()), [])
        shared.chmod(0o700)
        self.run_command(*data, "init", "--email", "olive@example.com")

    def test_no_key_is_made_without_a_place_for_it(self):
        file = self.home / "key"
        self.fails("No project", "key", "add", "k", "--project", "Portal", "--to", str(file))
        self.assertFalse(file.exists())
        self.run_command("project", "add", "Portal")
        file.touch()
        with self.assertRaises(FileExistsError):
            self.run_command("key", "add", "k", "--project", "Portal", "--to", str(file))
        self.assertEqual(self.data("key", "list"), [])
        file.unlink()
        with patch("os.fsync", side_effect=OSError(28, "No space left")), self.assertRaises(OSError):
            self.run_command("key", "add", "k", "--project", "Portal", "--to", str(file))
        self.assertFalse(file.exists())
        self.assertEqual(self.data("key", "list"), [], "a key whose secret was not saved is canceled")

    def test_every_logged_action_has_words(self):
        source = Path(access.__file__).read_text()
        used = set(re.findall(r'"((?:server|person|owner|role|project|key|log)\.[a-z]+)"', source))
        self.assertLessEqual(used - {activity.ANCHOR, access.LOG_SETTING}, set(cli.WORDS))

    def test_the_command_reports_errors_plainly(self):
        for error, expected in ((Error("No."), "dailies-server: No."), (KeyboardInterrupt(), 130)):
            with patch.object(cli, "main", side_effect=error), self.assertRaises(SystemExit) as caught:
                cli.entrypoint()
            self.assertEqual(caught.exception.code, expected)
        with patch("sys.argv", ["dailies-server", "project", "list"]), redirect_stdout(StringIO()):
            cli.entrypoint()
