"""Commands, hooks and assistants on somebody's own computer, with a server that comes and goes."""

import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from dailies import cli, connected, git_hook, mcp, outbox, server_wire
from dailies.storage import Store
from dailies.tracker import Error

try:
    import asyncio

    import httpx2

    from dailies.server import commits, sqlite_receipts
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from tests.server_kit import OWNER, URL, Server
except ImportError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

DANA = "dana@example.com"
REMOTE = "github.com/example/portal"


class Ring:
    """A key store in memory."""

    def __init__(self):
        self.kept: dict = {}

    def get_password(self, service, name):
        return self.kept.get((service, name))

    def set_password(self, service, name, secret):
        self.kept[service, name] = secret

    def delete_password(self, service, name):
        del self.kept[service, name]


class Computer(unittest.TestCase):
    """One person's computer beside a whole server. Requests skip the network but nothing else."""

    settings: dict = {}
    # Most tests run outside a repository, so they say that none should be linked.
    linking: tuple = ("--no-repository",)

    def setUp(self):
        self.server = Server(self, **self.settings)
        self.access = self.server.access(self)
        self.olive = self.access.act_as(OWNER)
        self.work = Projects(self.access, self.server.settings.folder)
        for project, key in (("Portal", "P-1"), ("Secret", "S-1")):
            self.work.add(self.olive, project)
            self.work.call(
                self.olive,
                project,
                "create_issue",
                dict(key=key, title=f"{project} work", tasks=["One", "Two"]),
            )
        self.access.set_role(self.olive, DANA, "Portal", Role.MEMBER, "Dana")
        self.key, self.secret = self.access.add_key(self.access.act_as(DANA), "laptop", ["Portal"])
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = str(self.home / "work.db")
        self.ring = Ring()
        clear = {
            name: "" for name in ("DAILIES_FEATURE", "DAILIES_SESSION", "DAILIES_AGENT", "DAILIES_ORIGIN")
        }
        self.enterContext(patch.dict(os.environ, clear | {"DAILIES_DB": self.path, "DAILIES_USER": "dana"}))
        for name in ("DAILIES_AGENT", "DAILIES_ORIGIN"):
            del os.environ[name]
        self.enterContext(patch.object(server_wire, "context", lambda certificate="": None))
        self.enterContext(patch.object(server_wire, "key_store", lambda: self.ring))
        self.enterContext(patch.object(server_wire.Line, "_exchange", self.exchange()))
        self.fault, self.seen = None, []
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.home)

    def exchange(self):
        def send(line, method, body):
            if self.fault in ("down", "slow"):
                raise server_wire.Unreachable("The server cannot be reached.")
            headers = {"Authorization": "Bearer " + line.secret, "Content-Type": "application/json"}

            async def go():
                transport = httpx2.ASGITransport(self.server.site, client=("192.0.2.9", 1))
                async with httpx2.AsyncClient(transport=transport, base_url=URL) as client:
                    return await client.request(method, "/api/assistant", content=body, headers=headers)

            reply = asyncio.run(go())
            self.seen.append((method, json.loads(body) if body else None, reply.status_code))
            if self.fault == "lost reply":
                self.fault = None
                raise server_wire.Unreachable("The server cannot be reached.")
            return reply.status_code, reply.content

        return send

    def run_cli(self, *args, code=0, given=""):
        out, err = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(given.encode()), encoding="utf-8")
        with redirect_stdout(out), redirect_stderr(err), patch.object(sys, "stdin", stdin):
            self.assertEqual(cli.main([str(each) for each in args]) or 0, code, out.getvalue())
        return out.getvalue()

    def json(self, *args, **options):
        return json.loads(self.run_cli(*args, "--json", **options))

    def refuses(self, text, *args, **options):
        with self.assertRaisesRegex(Error, text):
            self.run_cli(*args, **options)

    def connect(self, *extra, **options):
        given = options.pop("given", self.secret + "\n")
        fixed = ("--project", "Portal", *self.linking)
        return self.json("server", "connect", URL, *fixed, *extra, given=given, **options)

    def tasks(self, project="Portal", issue="P-1"):
        found = self.work.call(self.olive, project, "show_issue", dict(issue=issue))["task_list"]
        return {task["name"]: task["status"] for task in found}

    def events(self, issue="P-1"):
        found = self.work.call(self.olive, "Portal", "show_issue", dict(issue=issue))
        return found["recent"]

    def status(self):
        return self.json("server", "status")[0]

    def tool(self, name, project=None, **fields):
        server = mcp.Server(self.path, "dana", project)
        reply = server.call(dict(name=name, arguments=fields), dict(name="claude"))
        return json.loads(reply["content"][0]["text"]), reply["isError"]


class Connecting(Computer):
    def test_the_key_goes_to_the_key_store_and_nowhere_else(self):
        found = self.connect()
        self.assertEqual(
            found,
            dict(project="Portal", server=URL, can=["change", "read", "see_client_view"], repositories=[])
            | dict(can=found["can"], linked_here=False),
        )
        self.assertEqual(list(self.ring.kept.values()), [self.secret])
        file = outbox.place(self.path)
        self.assertNotIn(self.secret.encode(), file.read_bytes())
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertIn(
            "Connected Portal",
            self.run_cli("server", "connect", URL, "--project", "portal", given=self.secret),
        )

    def test_a_connection_that_cannot_open_keeps_its_changes(self):
        self.connect()
        for trouble in (server_wire.Unreachable("No answer."), server_wire.BadKey("No key.")):
            with self.subTest(str(trouble)), patch.object(server_wire, "open_line", side_effect=trouble):
                self.assertEqual(self.json("note", "P-1", "Kept")["result"], "saved here")
                self.assertEqual(self.status()["trouble"], str(trouble))

    def test_a_private_key_file(self):
        file = self.home / "key"
        file.write_text(self.secret)
        file.chmod(0o644)
        options = ("server", "connect", URL, "--project", "Portal", "--no-repository", "--key-file", file)
        self.refuses("chmod 600", *options)
        file.chmod(0o600)
        self.run_cli(*options)
        self.assertEqual(self.ring.kept, {})
        self.assertEqual(self.json("show", "P-1")["title"], "Portal work")
        file.unlink()
        self.assertEqual(self.json("note", "P-1", "Kept")["result"], "saved here")
        self.assertIn("Cannot read the key", self.status()["trouble"])
        self.assertEqual(self.json("server", "disconnect", "Portal", "--drop-unsent")["dropped"], 1)

    def test_what_cannot_connect(self):
        for project in ("Secret", "Nothing"):
            self.refuses("cannot open", "server", "connect", URL, "--project", project, given=self.secret)
        self.refuses("not work", "server", "connect", URL, "--project", "Portal", given="wrong")
        self.refuses("not valid", "server", "connect", URL, "--project", "Portal", given="a b")
        self.refuses("Paste the key", "server", "connect", URL, "--project", "Portal")
        for address in ("http://dailies.test", "https://", "https://a/b", "https://u:p@a", "https://a:x"):
            self.refuses("server's address", "server", "connect", address, "--project", "Portal")
        self.refuses("1 to 60", "server", "connect", URL, "--project", "Portal", "--timeout", 0)
        self.refuses("--most", "server", "connect", URL, "--project", "Portal", "--most", 0)
        self.assertFalse(outbox.exists(self.path))
        self.assertIn("not connected", self.run_cli("server", "status"))
        self.refuses("not connected", "server", "send")
        with patch.dict(os.environ, DAILIES_DB=str(self.home / "x.vault")):
            self.refuses("protected workspace", "server", "connect", URL, "--project", "Portal")

    def test_an_older_local_database_without_a_project_list(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Portal")
        with closing(Store(self.path).db) as db, db:
            db.execute("DROP TABLE project_repositories")
            db.execute("DROP TABLE project_registry")
        with patch.object(connected.projects, "available", return_value=False):
            self.refuses(
                "its own project",
                "server",
                "connect",
                URL,
                "--project",
                "Portal",
                "--no-repository",
                given=self.secret,
            )

    def test_other_local_projects_do_not_matter(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Mine")
        self.assertEqual(self.connect()["project"], "Portal")

    def test_a_project_kept_here_is_not_mixed_with_the_servers(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Portal")
        self.refuses(
            "its own project named Portal",
            "server",
            "connect",
            URL,
            "--project",
            "Portal",
            "--no-repository",
            given=self.secret,
        )

    def test_a_project_that_moved_connects_and_cannot_sync_through_a_folder(self):
        self.run_cli("plan", "M-1", "Moved", "--project", "Moved")
        with closing(Store(self.path).db) as db:
            db.execute(
                "INSERT INTO project_repositories VALUES (?,?,1,'d','CLI',NULL)", (REMOTE, self.uid(db))
            )
            db.commit()
        source = Store(self.path)
        self.addCleanup(source.db.close)
        source.origin = "test"
        self.work.bring_in(self.olive, "Moved", source)
        self.access.set_role(self.olive, DANA, "Moved", Role.MEMBER)
        _, secret = self.access.add_key(self.access.act_as(DANA), "moved", ["Moved"])
        options = ("server", "connect", URL, "--project", "Moved", "--no-repository")
        with source.db as db:
            db.execute("CREATE TABLE IF NOT EXISTS sync_projects(project TEXT,since REAL,actor TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS sync_state(key TEXT,value TEXT)")
            db.execute("INSERT INTO sync_projects VALUES (?,1,'d')", (self.uid(db),))
        with patch.object(connected.sync_publish, "available", return_value=True):
            self.refuses("syncs through a folder", *options, given=secret)
        with source.db as db:
            db.execute("DELETE FROM sync_projects")
        self.assertEqual(self.json(*options, given=secret)["repositories"], [REMOTE])
        self.assertEqual(self.json("note", "M-1", "On the server")["server"]["sent"], True)
        local = Store(self.path, read_only=True)
        self.addCleanup(local.db.close)
        self.assertFalse([e for e in local.read("M-1").events if e["kind"] == "note"])

    @staticmethod
    def uid(db):
        return db.execute("SELECT id FROM project_registry WHERE name='Moved'").fetchone()[0]

    def test_moving_to_another_server_keeps_unsent_changes(self):
        self.connect()
        self.fault = "down"
        self.run_cli("note", "P-1", "Waiting")
        self.fault = None
        self.refuses(
            "still has unsent",
            "server",
            "connect",
            "https://other.test",
            "--project",
            "Portal",
            "--no-repository",
            given=self.secret,
        )
        self.connect()
        self.assertEqual(self.status()["waiting"], 1)

    def test_a_refused_change_never_goes_to_another_server(self):
        self.connect()
        self.fault = "down"
        self.run_cli("done", "P-1", 9)
        self.fault = None
        self.run_cli("server", "send", code=1)
        number = self.status()["refused"][0]["number"]
        elsewhere = ("server", "connect", "https://other.test", "--project", "Portal", "--no-repository")
        self.refuses("unsent or refused", *elsewhere, given=self.secret)
        self.run_cli("server", "drop", number)
        self.json("show", "P-1")
        self.json(*elsewhere, given=self.secret)
        with closing(outbox.Outbox(self.path)) as box:
            for table in ("copies", "issues"):
                self.assertEqual(box.db.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,), table)

    def test_disconnect(self):
        self.connect()
        self.fault = "down"
        self.run_cli("note", "P-1", "Waiting")
        self.refuses("were not sent", "server", "disconnect", "Portal")
        self.refuses("not connected", "server", "disconnect", "Other")
        self.assertIn("Disconnected", self.run_cli("server", "disconnect", "Portal", "--drop-unsent"))
        self.assertEqual(self.ring.kept, {})
        self.assertEqual(self.json("server", "status"), [])
        self.refuses("Unknown", "note", "P-1", "Local again")


class Commands(Computer):
    def setUp(self):
        super().setUp()
        self.connect()

    def offline(self, days):
        """Start a task while the server is away, then let that change grow older."""
        self.fault = "down"
        self.run_cli("start", "P-1", 1)
        self.fault = None
        with closing(outbox.Outbox(self.path)) as box:
            box.db.execute("UPDATE changes SET at=at-?", (days * 86400,))
        self.seen.clear()

    def test_a_change_that_waited_says_how_long(self):
        self.offline(1)
        self.assertNotIn("time", self.json("start", "P-1", 2)["server"])
        ages = [body["age"] for _, body, _ in self.seen if body and "age" in body]
        self.assertAlmostEqual(ages[0], 86400, delta=60)
        self.assertLess(ages[1], 60)

    def test_the_sender_is_told_when_a_time_was_not_kept(self):
        self.offline(8)
        said = self.json("start", "P-1", 2)["server"]["time"]
        self.assertIn("1 change(s) without their time: sent late, time unknown", said)
        self.assertEqual(self.tasks()["One"], "active")

    def test_send_says_when_a_time_was_not_kept(self):
        self.offline(8)
        said = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(said):
            self.assertEqual(cli.main(["server", "send"]) or 0, 0)
        self.assertIn("sent late, time unknown", said.getvalue())

    def test_the_command_shows_that_a_time_was_not_kept(self):
        self.offline(8)
        self.assertIn("sent late, time unknown", self.run_cli("start", "P-1", 2))

    def test_each_command_reaches_the_server(self):
        self.assertEqual(self.json("start", "P-1", 1)["task"]["status"], "active")
        self.json("wait", "P-1", 1, "Blocked on a build")
        self.assertEqual(self.tasks()["One"], "waiting")
        for args, status in (
            (("start", "P-1", 1), "active"),
            (("pause", "P-1", 1), "todo"),
            (("done", "P-1", 1, "Early"), "done"),
            (("reopen", "P-1", 1), "todo"),
            (("done", "P-1", 1, "Shipped"), "done"),
        ):
            with self.subTest(args[0]):
                self.json(*args)
                self.assertEqual(self.tasks()["One"], status)
        self.json("drop", "P-1", 2, "Not needed")
        self.json("add", "P-1", "Check", "--test")
        self.json("result", "P-1", 3, "pass")
        self.assertEqual(self.tasks(), {"One": "done", "Check": "done"} | self.tasks())
        self.assertIn("Recorded · P-1", self.run_cli("note", "P-1", "A note"))
        self.assertIn(
            "P-9", self.run_cli("plan", "P-9", "Next", "--project", "Portal", "--description", "Why")
        )
        shown = self.run_cli("show", "P-9")
        self.assertIn("P-9 · Next", shown)
        self.assertIn("P-9 · Next", self.run_cli("list", "--project", "Portal"))
        self.assertIn("Already so · P-1 · 1. One · done", self.run_cli("done", "P-1", 1, "Shipped"))
        self.assertIn("Added · P-9 · 1. First", self.run_cli("add", "P-9", "First"))
        self.assertIn("1. First", self.run_cli("show", "P-9"))
        self.assertFalse(Path(self.path).exists(), "Nothing was created on this computer.")
        who = {event["by"] for event in self.events()}
        self.assertLessEqual(who, {OWNER, "laptop", f"laptop · {DANA}"})

    def test_a_command_cannot_end_a_question_with_a_key(self):
        self.json("start", "P-1", 1)
        self.json("wait", "P-1", 1, "Need an answer", "--on", "me")
        self.refuses(
            "A key cannot close it: dana@example.com answers it on the server's page",
            "done",
            "P-1",
            1,
            "Early",
        )
        self.assertEqual(self.tasks()["One"], "waiting")
        # The refused change is not kept to be sent again, and later ones still arrive.
        self.json("start", "P-1", 2)
        self.assertEqual(self.tasks()["Two"], "active")

    def test_show_prints_the_answer_a_person_gave(self):
        self.connect()
        for action, more in (("start", {}), ("wait", dict(text="Which one?", waiting_on=OWNER))):
            self.work.call(
                self.olive, "Portal", "change_task", dict(issue="P-1", task="1", action=action, **more)
            )
        self.work.call(self.olive, "Portal", "change_task", dict(issue="P-1", task="1", action="start"))
        waited = dict(issue="P-1", task="1", action="wait", text="Blue?", waiting_on=OWNER)
        self.work.call(self.olive, "Portal", "change_task", waited)
        asked = self.work.page(self.olive, "Portal", {})[2]["pictures"]["needs_you"][0]["at"]
        self.work.answer(self.olive, "Portal", "P-1", 1, asked, "Blue")
        self.assertIn(f"{OWNER} answered: Blue", self.run_cli("show", "P-1"))

    def test_tasks_under_a_group(self):
        self.json("add", "P-1", "Part")
        self.json("add", "P-1", "Inside", "--parent", 3)
        self.assertIn("Inside", self.tasks())

    def test_what_the_server_does_not_offer_changes_nothing(self):
        before = self.tasks()
        self.refuses(
            "not available yet", "correct", "P-1", "--title", "x", "--reason", "y", "--revision", 1
        )
        self.refuses("--current-branch", "start", "P-1", 1, "--current-branch")
        self.refuses("--check-in", "note", "P-1", "x", "--check-in")
        self.refuses("Name the task", "pause", "P-1")
        self.assertEqual(self.tasks(), before)
        self.assertEqual(self.status()["waiting"], 0)

    def test_a_launched_assistant_stays_on_its_issue(self):
        with patch.dict(os.environ, DAILIES_FEATURE="L-1", DAILIES_SESSION="s"):
            self.refuses("works on L-1 only", "done", "P-1", 1)

    def test_two_server_projects_with_the_same_key(self):
        with closing(outbox.Outbox(self.path)) as box:
            row = box.connections()[0]
            box.connect(replace(row, project="Twin", uid="t"))
            box.learn("Portal", {"P-1": "Portal work"})
            box.learn("Twin", {"P-1": "Another"})
            box.link(REMOTE, "Portal")
        self.refuses("exists in Portal, Twin", "show", "P-1")
        with patch.object(connected, "current_remote", return_value=REMOTE):
            self.assertEqual(self.json("show", "P-1")["title"], "Portal work")

    def test_long_lists_say_so(self):
        self.json("list", "--project", "Portal")
        for number in range(26):
            self.work.call(
                self.olive, "Portal", "create_issue", dict(key=f"N-{number}", title=f"New {number}")
            )
        for start in (0, 25):
            tasks = [f"Task {start + number}" for number in range(25)]
            self.work.call(self.olive, "Portal", "add_tasks", dict(issue="N-0", tasks=tasks))
        self.assertIn("Showing 25 of 27.", self.run_cli("list", "--project", "Portal"))
        self.assertIn("More tasks are on the server.", self.run_cli("show", "N-0"))
        with patch.object(
            connected.Desk, "read", return_value=dict(issues=[], server=dict(project="Portal"))
        ):
            self.assertIn("Portal has no issues.", self.run_cli("list", "--project", "Portal"))

    def test_list_filters_are_kept_or_refused(self):
        self.work.call(self.olive, "Portal", "create_issue", dict(key="P-2", title="Untouched"))
        self.run_cli("start", "P-1", 1)
        portal = ("list", "--project", "Portal")
        found = self.json(*portal, "--status", "in-progress")
        self.assertEqual([issue["key"] for issue in found["issues"]], ["P-1"])
        self.refuses("Use one --status", *portal, "--status", "blocked", "--status", "paused")
        for option in (["--active"], ["--user", "dana"], ["--delivery", "pending"], ["--sort", "priority"]):
            with self.subTest(option=option):
                self.refuses("is not available for a project on a server", *portal, *option)
        self.refuses("Portal is on a server. List it alone", *portal, "--project", "Mine")

    def test_a_moved_project_never_changes_the_old_copy(self):
        self.run_cli("server", "disconnect", "Portal")
        self.run_cli("plan", "P-1", "Old copy", "--project", "Portal")
        self.run_cli("add", "P-1", "One")
        with closing(sqlite3.connect(self.path)) as db, db:
            uid = self.access.permit(self.olive, "read", "Portal").id
            db.execute("UPDATE project_registry SET id=?", (uid,))
        self.connect()
        self.access.set_role(self.olive, DANA, "Portal", Role.CLIENT)
        with closing(sqlite3.connect(self.path)) as db:
            before = db.execute("SELECT count(*) FROM events").fetchone()
            self.refuses("that you can open", "done", "P-1", 1)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone(), before)
        self.refuses("that you can open", "note", "P-77", "Never seen here")

    def test_a_computer_without_local_work(self):
        self.assertIsNone(connected.projects_here(self.path, "."))
        self.refuses("Send one|Expected|Unknown", "show", "NOPE-1")
        self.assertEqual(self.json("post", given="[1]", code=1)["updates"][0]["result"], "refused")

    def test_local_work_stays_local(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Mine")
        self.seen.clear()
        self.run_cli("add", "L-1", "Here")
        self.run_cli("done", "L-1", 1)
        self.run_cli("show", "L-1")
        self.run_cli("list")
        self.assertEqual(self.seen, [])
        self.refuses("Unknown|No issue|not found", "done", "NOPE-1", 1)

    def test_the_same_key_in_two_places_is_never_guessed(self):
        self.run_cli("plan", "P-1", "Local twin", "--project", "Mine")
        self.assertEqual(self.json("show", "P-1")["title"], "Local twin")
        self.json("list", "--project", "Portal")
        self.refuses("exists in Mine on this computer and in Portal", "note", "P-1", "Which?")
        with patch.object(connected, "current_remote", return_value=REMOTE):
            with closing(outbox.Outbox(self.path)) as box:
                box.link(REMOTE, "Portal")
            self.assertEqual(self.json("show", "P-1")["title"], "Portal work")
        with patch.object(connected, "projects_here", return_value="Mine"):
            self.assertEqual(self.json("show", "P-1")["title"], "Local twin")

    def test_posted_updates_go_to_the_right_place(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Mine")
        update = dict(
            version=1, kind="note", source="person", actor="dana", happened_at="2026-01-05T09:00:00Z"
        )
        updates = [
            dict(update, id="a", issue_key="P-1", data=dict(text="To the server")),
            dict(update, id="b", issue_key="L-1", data=dict(text="Kept here")),
        ]
        given = json.dumps(updates)
        found = self.json("post", given=given)["updates"]
        self.assertEqual(
            [(row["result"], row["issue"]) for row in found], [("recorded", "P-1"), ("recorded", "L-1")]
        )
        nameless = {name: value for name, value in updates[0].items() if name != "id"}
        both = self.json("post", given=json.dumps([nameless, updates[1]]), code=1)["updates"]
        self.assertEqual([row["result"] for row in both], ["refused", "already recorded"])
        again = self.json("post", given=json.dumps(updates[0]))["updates"][0]
        self.assertEqual((again["result"], again["project"]), ("already recorded", "Portal"))
        self.assertEqual([e["text"] for e in self.events()].count("To the server"), 1)


class Links(Computer):
    """A server issue carries the pull request, Jira and GitHub addresses of its work."""

    jira = "https://jira.example.com/browse/WEB-7"
    pull = "https://github.com/example/portal/pull/7"

    def setUp(self):
        super().setUp()
        self.connect()

    def shown(self, issue="P-9"):
        return self.work.call(self.olive, "Portal", "show_issue", dict(issue=issue))

    def test_a_piece_of_work_from_start_to_finish(self):
        self.json("plan", "P-9", "Invite a person", "--project", "Portal", "--ref", self.jira)
        self.assertIn("Linked · P-9 · Portal on the server", self.run_cli("link", "P-9", self.pull))
        self.json("add", "P-9", "Write it")
        self.json("start", "P-9", 1)
        update = dict(version=1, kind="status", issue_key="P-9", actor="priya")
        updates = [
            dict(update, id=f"s{n}", source=source, happened_at=f"2026-01-05T0{n}:00:00Z", data=data)
            for n, (source, data) in enumerate(
                [
                    ("jira", dict(link=self.jira, status="In review")),
                    ("github", dict(link=self.pull, status="Merged")),
                ],
                1,
            )
        ]
        posted = self.json("post", given=json.dumps(updates))["updates"]
        self.assertEqual([row["result"] for row in posted], ["recorded", "recorded"])
        self.json("note", "P-9", "Ready for review")
        self.json("done", "P-9", 1, "Merged")
        found = self.shown()
        self.assertEqual(found["links"], [self.jira, self.pull])
        self.assertEqual([item["status"] for item in found["jira_and_github"]], ["In review", "Merged"])
        self.assertEqual((found["tasks"]["done"], found["tasks"]["total"]), (1, 1))

    def test_each_kind_of_address(self):
        accepted = (
            self.jira,
            self.pull,
            "https://github.com/example/portal/issues/8",
            "example/portal#9",
            "https://github.example.com/team/app/pull/3",
            "https://bitbucket.org/team/app/pull-requests/4",
            "https://git.example.com/projects/P/repos/app/pull-requests/5/overview",
        )
        self.json("link", "P-1", *accepted, accepted[0])
        self.assertEqual(self.shown("P-1")["links"], list(accepted))

    def test_anything_else_changes_nothing(self):
        for wrong in (
            "WEB-7",
            "https://example.com/page",
            "ftp://github.com/example/portal/pull/7",
            "https://user:pass@github.com/example/portal/pull/7",
            "https://github.com/example/portal/pull/7 x",
        ):
            with self.subTest(wrong):
                self.refuses("pull request, a Jira item", "link", "P-1", wrong)
                self.refuses(
                    "pull request, a Jira item", "plan", "P-8", "x", "--project", "Portal", "--ref", wrong
                )
        self.refuses("1 to 20", "link", "P-1", *[f"example/portal#{n}" for n in range(1, 22)])
        self.refuses("Supply the address", "link", "P-1")
        for option in (("--current-branch",), ("--kind", "pr"), ("--label", "x"), ("--task", "1")):
            with self.subTest(option[0]):
                self.refuses("not available", "link", "P-1", self.pull, *option)
        self.assertEqual(self.shown("P-1")["links"], [])
        self.assertEqual(self.status()["waiting"], 0)
        self.assertNotIn("P-8", self.run_cli("list", "--project", "Portal"))

    def test_the_server_checks_for_itself(self):
        dana = self.access.act_as(DANA)
        for wrong in (
            dict(issue="P-1"),
            dict(issue="P-1", refs=self.pull),
            dict(issue="P-1", refs=[]),
            dict(issue="P-1", refs=[7]),
            dict(issue="P-1", refs=["https://example.com/"]),
            dict(issue=1, refs=[self.pull]),
            dict(issue="P-1", refs=[self.pull], label="x"),
            dict(issue="S-1", refs=[self.pull]),
        ):
            with self.subTest(wrong), self.assertRaises(Error):
                self.work.send(dana, "Portal", "link_issue", wrong, "one")
        with self.assertRaisesRegex(Error, "pull request"):
            self.work.send(dana, "Portal", "create_issue", dict(key="P-8", title="x", refs=["nope"]), "two")
        with self.assertRaises(Error):
            self.work.call(self.olive, "Portal", "show_issue", dict(issue="P-8"))
        answer, failed = self.tool("create_issue", "Portal", key="P-8", title="x", refs=[self.pull])
        self.assertTrue(failed, answer)

    def test_who_may_not_change_the_issue_cannot_link(self):
        fields = dict(issue="P-1", refs=[self.pull])
        self.access.set_role(self.olive, DANA, "Portal", Role.CLIENT)
        for project, issue in (("Portal", "P-1"), ("Secret", "S-1")):
            with self.subTest(project), self.assertRaises(Error):
                self.work.send(
                    self.access.act_as(DANA), project, "link_issue", fields | dict(issue=issue), "one"
                )
        self.refuses("", "link", "P-1", self.pull)
        self.assertEqual(self.shown("P-1")["links"], [])

    def test_sending_again_adds_nothing(self):
        dana, fields = self.access.act_as(DANA), dict(issue="P-1", refs=[self.pull])
        first = self.work.send(dana, "Portal", "link_issue", fields, "one")
        self.assertEqual(self.work.send(dana, "Portal", "link_issue", fields, "one"), first)
        self.assertEqual(self.json("link", "P-1", self.pull)["result"], "already linked")
        self.assertEqual([event["kind"] for event in self.shown("P-1")["recent"]].count("link"), 1)
        planned = ("plan", "P-8", "x", "--project", "Portal")
        self.json(*planned)
        self.assertEqual(self.json(*planned, "--ref", self.jira)["result"], "already created")
        self.json(*planned, "--ref", self.jira)
        self.assertEqual(self.shown("P-8")["links"], [self.jira])

    def test_a_link_waits_for_the_server(self):
        self.json("show", "P-1")
        self.fault = "down"
        self.assertEqual(self.json("link", "P-1", self.pull)["result"], "saved here")
        self.fault = None
        self.run_cli("server", "send")
        self.assertEqual(self.shown("P-1")["links"], [self.pull])

    def test_a_refused_link_says_which_address(self):
        self.json("show", "P-1")
        self.fault = "down"
        self.json("link", "P-1", self.pull)
        self.fault = None
        self.access.set_role(self.olive, DANA, "Portal", Role.CLIENT)
        self.run_cli("server", "send", code=1)
        self.assertIn(self.pull, json.dumps(self.status()))


class ConnectingFromAFolder(Computer):
    """Connect says it worked only where later commands will use the server."""

    options = ("server", "connect", URL, "--project", "Portal")

    def folder(self, name, *remote):
        path = self.home / name
        path.mkdir(parents=True)
        self.git(path, "init", "-q", "-b", "main")
        if remote:
            self.git(path, "remote", "add", *remote)
        return path

    def git(self, path, *args):
        identity = ("-c", "user.name=Dana", "-c", f"user.email={DANA}", "-c", "core.hooksPath=/dev/null")
        subprocess.run(["git", "-C", path, *identity, *args], check=True, capture_output=True)

    def test_a_folder_that_would_not_use_the_server_is_not_connected(self):
        cases = {
            "not a repository": self.home,
            "no remote": self.folder("none"),
            "another remote name": self.folder("up", "upstream", "https://github.com/example/portal.git"),
            "a local path": self.folder("path", "origin", str(self.home)),
        }
        for name, folder in cases.items():
            with self.subTest(name):
                os.chdir(folder)
                reason = "Unsupported origin" if name == "a local path" else "No origin remote"
                self.refuses(f"{reason}.*nothing was connected", *self.options, given=self.secret)
                self.assertFalse(outbox.exists(self.path))
                self.assertFalse(Path(self.path).exists())
                self.assertEqual(self.ring.kept, {})

    def test_connecting_without_a_repository_says_the_folder_is_not_linked(self):
        text = self.run_cli(*self.options, "--no-repository", given=self.secret)
        self.assertIn("This folder is not linked", text)
        self.assertIn('dailies plan KEY "Title" --project Portal', text)
        self.assertNotIn("now use the server", text)

    def test_renewing_a_key_works_from_any_folder(self):
        checkout = self.folder("portal", "origin", "https://github.com/example/portal.git")
        os.chdir(checkout)
        self.assertIn("now use the server", self.run_cli(*self.options, given=self.secret))
        os.chdir(self.home)
        found = self.json(*self.options, given=self.secret)
        self.assertEqual((found["linked_here"], found["repositories"]), (False, [REMOTE]))

    def test_a_new_issue_uses_the_server_from_every_copy_of_the_repository(self):
        url = "https://github.com/example/portal.git"
        first = self.folder("first", "origin", url)
        self.git(first, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(first, "worktree", "add", "-q", self.home / "tree", "-b", "tree")
        (first / "sub").mkdir()
        second = self.folder("second", "origin", "git@github.com:example/portal.git")
        os.chdir(first / "sub")
        self.assertTrue(self.json(*self.options, given=self.secret)["linked_here"])
        for number, folder in enumerate((first, first / "sub", self.home / "tree", second), start=2):
            with self.subTest(folder.name):
                os.chdir(folder)
                found = self.json("plan", f"P-{number}", f"From {folder.name}")
                self.assertEqual(found["server"]["project"], "Portal")


class Assistants(Computer):
    def setUp(self):
        super().setUp()
        self.connect()

    def test_the_tools_reach_the_server(self):
        self.run_cli("plan", "L-1", "Local", "--project", "Mine")
        found, failed = self.tool("find_issues")
        self.assertEqual(([row["key"] for row in found["issues"]], failed), (["L-1"], False))
        self.assertEqual(found["more_projects_on_a_server"], ["Portal"])
        found, _ = self.tool("find_issues", project="Portal")
        self.assertEqual([row["key"] for row in found["issues"]], ["P-1"])
        found, _ = self.tool("change_task", issue="Portal work", task="One", action="start")
        self.assertEqual((found["task"]["status"], found["server"]["sent"]), ("active", True))
        found, _ = self.tool("send_update", id="n1", issue_key="P-1", data=dict(text="Hi"))
        with patch.object(connected.time, "time", return_value=time.time() - 60):
            again, _ = self.tool("send_update", id="n1", issue_key="P-1", data=dict(text="Hi"))
        self.assertEqual((found["result"], again["result"]), ("recorded", "already recorded"))
        commit = dict(kind="commit", source="git", actor="x", happened_at="2026-01-05T09:00:00Z")
        found, failed = self.tool(
            "send_update", id="c1", issue_key="P-1", repository=REMOTE, data=dict(commit="a" * 40), **commit
        )
        self.assertTrue(failed, "The repository is not linked on the server.")
        self.assertEqual([event["text"] for event in self.events()].count("Hi"), 1)
        self.assertFalse(self.tool("read_settings")[1])
        self.assertEqual(self.tool("show_issue", issue="L-1")[0]["title"], "Local")

    def test_a_limited_connection(self):
        self.assertEqual(self.tool("show_issue", "Portal", issue="P-1")[0]["key"], "P-1")
        self.run_cli("plan", "L-1", "Local", "--project", "Mine")
        self.assertTrue(self.tool("show_issue", "Mine", issue="P-1")[1])
        self.assertTrue(self.tool("show_issue", "Portal", issue="L-1")[1])
        fields = dict(key="P-9", title="Astray")
        limited = mcp.Server(self.path, "dana", "Portal")
        for project, refused in (("Secret", True), ("Portal", False)):
            arguments = dict(fields, project=project)
            reply = limited.call(dict(name="create_issue", arguments=arguments), dict(name="claude"))
            self.assertEqual(reply["isError"], refused)
            self.assertEqual("limited to Portal" in reply["content"][0]["text"], refused)

    def test_a_new_issue_follows_the_repository(self):
        with closing(outbox.Outbox(self.path)) as box:
            box.link(REMOTE, "Portal")
        with patch.object(connected, "current_remote", return_value=REMOTE):
            self.assertEqual(self.tool("create_issue", key="P-2", title="Second")[0]["project"], "Portal")
            self.assertEqual(self.json("plan", "P-3", "Third")["project"], "Portal")

    def test_a_removed_role_or_key_works_on_the_next_request(self):
        self.tool("show_issue", issue="P-1")
        self.access.set_role(self.olive, DANA, "Portal", Role.CLIENT)
        found, failed = self.tool("change_task", issue="P-1", task="1", action="done")
        self.assertTrue(failed)
        self.assertIn("No project", found["error"])
        self.assertTrue(self.tool("show_issue", issue="P-1")[1])
        self.fault = "down"
        self.assertTrue(self.tool("show_issue", issue="P-1")[1], "Saved copies are gone too.")
        self.assertEqual(self.tasks()["One"], "todo")


class Offline(Computer):
    def setUp(self):
        super().setUp()
        self.connect()
        self.json("show", "P-1")

    def test_changes_wait_in_order_and_arrive_once(self):
        self.fault = "down"
        first = self.json("start", "P-1", 1)
        self.assertEqual((first["result"], first["server"]["waiting"]), ("saved here", 1))
        self.assertIn("Saved here for Portal", self.run_cli("done", "P-1", 1, "Finished"))
        self.json("plan", "P-5", "Made offline", "--project", "Portal")
        self.assertEqual(self.tasks()["One"], "todo")
        shown = self.json("show", "P-1")
        self.assertEqual((shown["title"], shown["server"]["waiting"]), ("Portal work", 3))
        self.assertIn("Saved copy from", self.run_cli("show", "P-1"))
        self.assertEqual(self.run_cli("server", "send", code=1).split(" · ")[2], "3 waiting")
        self.fault = None
        self.assertIn("0 waiting", self.run_cli("server", "send"))
        self.assertEqual(self.tasks()["One"], "done")
        self.assertEqual(self.tasks(issue="P-5"), {})

    def test_an_issue_this_computer_has_not_seen(self):
        self.work.call(self.olive, "Portal", "create_issue", dict(key="P-8", title="New", tasks=["A"]))
        self.fault = "down"
        self.assertEqual(self.json("done", "P-8", 1)["result"], "saved here")
        self.fault = None
        with closing(outbox.Outbox(self.path)) as box:
            box.connect(replace(box.connections()[0], project="Other", uid="o"))
        before = len(self.seen)
        self.refuses("Run this inside its repository", "done", "P-7", 1)
        self.refuses("Unknown feature|No issue|not found", "show", "Fix the payroll")
        self.assertEqual(len(self.seen), before, "Nothing that somebody typed was sent.")
        with (
            patch.object(connected, "current_remote", return_value=REMOTE),
            closing(outbox.Outbox(self.path)) as box,
        ):
            box.link(REMOTE, "Portal")
            self.refuses("Unknown feature", "done", "P-7", 1)
        self.assertEqual([body["project"] for _, body, _ in self.seen[before:]], ["Portal"])
        with closing(outbox.Outbox(self.path)) as box:
            box.disconnect("Other")
        self.run_cli("server", "send")
        self.assertEqual(self.tasks(issue="P-8"), {"A": "done"})

    def test_nothing_to_show_without_a_copy(self):
        self.fault = "down"
        self.refuses("no saved copy", "list", "--project", "Portal")

    def test_no_copies_when_turned_off(self):
        self.connect("--no-copies")
        with closing(outbox.Outbox(self.path)) as box:
            self.assertEqual(box.db.execute("SELECT count(*) FROM copies").fetchone(), (0,))
        self.json("show", "P-1")
        self.fault = "down"
        self.refuses("no saved copy", "show", "P-1")

    def test_a_lost_reply_does_not_repeat_the_change(self):
        for args in (("add", "P-1", "Third"), ("note", "P-1", "Only once"), ("done", "P-1", 2)):
            with self.subTest(args[0]):
                before = len(self.log())
                self.fault = "lost reply"
                self.assertEqual(self.json(*args)["result"], "saved here")
                self.assertGreater(len(self.log()), before, "The server did apply it.")
                after = self.log()
                self.run_cli("server", "send")
                self.assertEqual(self.log(), after)
        self.assertEqual(self.status()["waiting"], 0)

    def test_a_late_repeat_does_not_undo_newer_work(self):
        self.fault = "lost reply"
        self.json("done", "P-1", 1)
        self.work.call(self.olive, "Portal", "change_task", dict(issue="P-1", task="1", action="reopen"))
        self.run_cli("server", "send")
        self.assertEqual(self.tasks()["One"], "todo")

    def log(self):
        path = next(
            p for p in (self.server.settings.folder / "projects").glob("*.db") if self.holds(p, "P-1")
        )
        with closing(Store(str(path), read_only=True).db) as db:
            return db.execute("SELECT seq,event FROM events ORDER BY seq").fetchall()

    @staticmethod
    def holds(path, key):
        with closing(Store(str(path), read_only=True).db) as db:
            return bool(db.execute("SELECT 1 FROM summaries WHERE feature=?", (key,)).fetchone())

    def test_a_refused_change_stays_visible_and_the_next_one_goes_on(self):
        self.fault = "down"
        self.run_cli("done", "P-1", 9)
        self.run_cli("done", "P-1", 1)
        self.fault = None
        self.assertIn("P-1 · done · 9", self.run_cli("server", "send", code=1))
        self.assertEqual(self.tasks()["One"], "done")
        refused = self.status()["refused"][0]
        self.assertIn("Name exactly one task", refused["reason"])
        self.refuses("Name exactly one task", "done", "P-1", 8)
        self.run_cli("server", "retry", refused["number"])
        self.assertEqual(len(self.status()["refused"]), 1)
        self.run_cli("server", "drop", refused["number"])
        self.assertEqual(self.status()["refused"], [])
        self.refuses("no refused change", "server", "drop", 999)

    def test_a_canceled_key_removes_saved_copies(self):
        self.access.remove_key(self.olive, self.key.id)
        self.refuses("does not work", "show", "P-1")
        self.fault = "down"
        self.refuses("no saved copy", "show", "P-1")

    def test_a_canceled_key_loses_nothing(self):
        self.fault = "down"
        self.run_cli("note", "P-1", "Before")
        self.run_cli("note", "P-1", "After")
        self.fault = None
        self.access.remove_key(self.olive, self.key.id)
        self.run_cli("server", "send", code=1)
        self.assertEqual(self.status()["waiting"], 2)
        self.assertIn("key", self.status()["trouble"])
        self.assertFalse([e for e in self.events() if e["text"] in ("Before", "After")])
        self.assertEqual(self.access.store.last_entry().outcome, "refused")
        _, self.secret = self.access.add_key(self.access.act_as(DANA), "new", ["Portal"])
        self.connect()
        self.run_cli("server", "send")
        self.assertEqual([e["text"] for e in self.events()][:2], ["After", "Before"])

    def test_a_change_that_breaks_the_server_does_not_block_the_others(self):
        with (
            patch.object(Projects, "send", side_effect=RuntimeError("private")),
            redirect_stdout(io.StringIO()),
        ):
            self.run_cli("note", "P-1", "Breaks")
            for _ in range(connected.GIVE_UP - 1):
                self.run_cli("server", "send", code=1)
        self.assertIn("failed 5 times", self.status()["refused"][0]["reason"])
        self.assertTrue(self.json("note", "P-1", "Works")["server"]["sent"])

    def test_limits(self):
        self.connect("--most", 1)
        self.fault = "down"
        self.run_cli("note", "P-1", "One")
        self.refuses("still wait to be sent. Nothing was saved", "note", "P-1", "Two")
        with patch.object(connected, "BUDGET", -1):
            self.fault = None
            self.run_cli("server", "send", code=0)
        with patch.object(self.server.site.calls, "most", 0):
            found = self.json("note", "P-1", "Busy")
        self.assertIn("Too many tries", found["server"]["reason"])

    def test_older_changes_can_use_up_the_time(self):
        self.fault = "down"
        self.run_cli("note", "P-1", "One")
        self.run_cli("note", "P-1", "Two")
        self.fault = None
        with patch.object(connected, "BUDGET", -1):
            found = self.json("note", "P-1", "Three")
        self.assertEqual((found["result"], found["server"]["waiting"]), ("saved here", 2))

    def test_two_senders_at_once(self):
        self.fault = "down"
        for number in range(12):
            self.run_cli("add", "P-1", f"Task {number}")
        self.fault = None
        failures = []

        def send():
            try:
                with closing(outbox.Outbox(self.path)) as box:
                    for _ in range(20):
                        if connected.send(box, self.path):
                            return
                    failures.append("not sent")
            except Exception as error:
                failures.append(error)

        threads = [threading.Thread(target=send) for _ in range(4)]
        for each in threads:
            each.start()
        for each in threads:
            each.join()
        self.assertEqual(failures, [])
        self.assertEqual((self.status()["waiting"], self.status()["refused"]), (0, []))
        names = [name for name in self.tasks() if name.startswith("Task")]
        self.assertEqual(len(names), 12)
        adds = [event for _, event in self.log() if json.loads(event)["kind"] == "add"]
        self.assertEqual(len(adds), 14)

    def test_another_command_sent_it_first(self):
        real = connected.Desk.flush

        def flush(desk, row, until=""):
            real(desk, row)
            return None

        with patch.object(connected.Desk, "flush", flush):
            self.assertEqual(self.json("add", "P-1", "Third")["result"], "added")
        self.assertEqual(list(self.tasks()).count("Third"), 1)


class Commits(Computer):
    linking = ()

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:example/portal.git")
        self.assertEqual(self.connect()["repositories"], [REMOTE])

    def git(self, *args):
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        done = subprocess.run(
            [
                "git",
                # Hooks this computer runs for every repository would record these commits themselves.
                "-c",
                f"core.hooksPath={os.devnull}",
                "-c",
                "user.name=Dana",
                "-c",
                "user.email=d@example.com",
                *args,
            ],
            cwd=self.home,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    def commit(self, message, *extra):
        self.git("commit", "-q", "--allow-empty", "-m", message, *extra)
        return self.git("rev-parse", "HEAD")

    def commits(self, issue="P-1"):
        return [
            row["commit"]
            for row in self.work.call(self.olive, "Portal", "show_issue", dict(issue=issue))["commits"]
        ]

    def test_a_commit_reaches_its_issue_without_its_message(self):
        commit = self.commit("Fix the total P-1\n\nPrivate words about X-9")
        found = self.json("git-hook", "--commit", commit, "--branch", "refs/heads/main")[0]
        self.assertEqual((found["result"], found["issue"]), ("recorded", "P-1"))
        self.assertEqual(self.commits(), [commit])
        sent = json.dumps(self.seen)
        self.assertIn("X-9", sent)
        for private in ("Private words", "Fix the total", "main"):
            self.assertNotIn(private, sent)
        self.assertNotIn(str(self.home), sent)
        again = self.run_cli("git-hook", "--commit", commit)
        self.assertIn("lready recorded · Portal · P-1", again)
        self.assertEqual(self.commits(), [commit])

    def test_titles_are_sent_when_chosen(self):
        self.connect("--commit-titles")
        self.git("checkout", "-q", "-b", "totals")
        self.json("git-hook", "--commit", self.commit("Fix the total P-1\n\nPrivate words"))
        sent = self.seen[-1][1]["arguments"]
        self.assertEqual((sent["subject"], sent["branch"]), ("Fix the total P-1", "totals"))
        self.assertNotIn("Private words", json.dumps(self.seen))

    def test_a_commit_refused_in_the_background_stays_visible(self):
        self.access.set_role(self.olive, DANA, "Portal", Role.CLIENT)
        found = self.json("git-hook", "--commit", self.commit("Fix P-1"))[0]
        self.assertEqual((found["result"], found["issue"]), ("refused", None))
        self.assertEqual(self.status()["refused"][0]["change"], "record_commit")

    def test_an_unmatched_commit_is_kept_for_the_project(self):
        found = self.json("git-hook", "--commit", self.commit("No key"))[0]
        self.assertEqual((found["result"], found["issue"]), ("unmatched", None))

    def test_a_rewritten_commit_counts_once_in_any_order(self):
        old = self.commit("First P-1")
        new = self.commit("Better P-1", "--amend")
        rewritten = lambda: self.json("git-hook", "--rewritten", given=f"{old} {new}\nnoise\n")  # noqa: E731
        rewritten()
        self.json("git-hook", "--commit", old)
        self.assertEqual(self.commits(), [new])
        rewritten()
        self.assertEqual(self.commits(), [new])

    def test_an_old_commit_that_nobody_tracked(self):
        old, new = self.commit("Old P-1"), None
        new = self.commit("New P-1", "--amend")
        with patch.object(git_hook, "is_recent", return_value=False):
            found = self.json("git-hook", "--rewritten", given=f"{old} {new}\n")[0]
        self.assertEqual(found["result"], "not tracked")

    def test_the_hook_waits_offline(self):
        self.fault = "down"
        commit = self.commit("Fix P-1")
        self.assertIn("Saved here · Portal", self.run_cli("git-hook", "--commit", commit))
        self.fault = None
        self.run_cli("server", "send")
        self.assertEqual(self.commits(), [commit])

    def test_installing_the_hook_needs_no_local_project(self):
        self.assertEqual(self.json("git-hook")["project"], "Portal")
        self.assertIn("installed", self.run_cli("git-hook", "--install"))

    def test_what_the_server_refuses(self):
        good = dict(repository=REMOTE, commit="a" * 40, happened_at="2026-01-05T09:00:00Z")
        dana = self.access.act_as(DANA)
        for wrong in (
            dict(extra="x"),
            dict(commit="abc"),
            dict(replaces="abc"),
            dict(repository="https://github.com/example/portal"),
            dict(keys="The whole message"),
            dict(keys="A-1 " * 2000),
            dict(branch=1),
            dict(recent="yes"),
        ):
            with self.subTest(wrong), self.assertRaises(Error):
                self.work.send(dana, "Portal", "record_commit", good | wrong, "one")

    def test_only_a_connected_repository_uses_the_server(self):
        self.assertIsNone(connected.commits(self.path, "github.com/other/one", []))
        self.assertIsNone(connected.repository_project(self.path, "github.com/other/one"))


class Address(Computer):
    """The server's side of the same requests."""

    def ask(self, method="POST", body=None, **headers):
        browser = self.server.browser()
        sent = {"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
        return browser.request(method, "/api/assistant", content=json.dumps(body or {}), headers=sent)

    def test_only_a_key_opens_it(self):
        for given in (
            {},
            dict(Authorization="Basic x"),
            dict(Authorization="Bearer "),
            dict(Authorization="Bearer no"),
        ):
            self.assertEqual(self.ask(**given).status_code, 401)
        browser = self.server.browser()
        browser.sign_in(DANA, 9, invite=self.server.invite(self, DANA))
        self.assertEqual(browser.get("/api/projects").status_code, 200)
        self.assertEqual(browser.get("/api/assistant").status_code, 401)

    def test_guessed_and_canceled_keys_are_bounded(self):
        def log():
            return [entry.detail for entry in self.access.log(self.olive, 200, refused=True)[0]]

        before, bearer = len(log()), "Bearer " + self.secret
        codes = [self.ask("GET", Authorization=f"Bearer no{n}").status_code for n in range(40)]
        self.assertEqual((codes[0], codes[-1]), (401, 429))
        self.assertEqual(log()[before:], ["unknown key"])
        self.assertEqual(self.ask("GET", Authorization=bearer).status_code, 200)
        self.access.remove_key(self.olive, self.key.id)
        codes = [self.ask("GET", Authorization=bearer).status_code for _ in range(40)]
        self.assertEqual((codes[0], codes[-1]), (401, 429))
        self.assertEqual(log()[before + 1 :], ["key removed"] * codes.count(401))

    def test_a_key_opens_nothing_else(self):
        bearer = {"Authorization": "Bearer " + self.secret}
        for path in ("/api/session", "/api/projects", "/api/people", "/api/keys", "/api/log", "/api/work"):
            reply = self.server.browser().request("GET", path, headers=bearer)
            self.assertEqual(reply.status_code, 401, path)

    def test_a_key_reaches_only_its_projects(self):
        bearer = "Bearer " + self.secret
        offered = self.ask("GET", Authorization=bearer).json()["projects"]
        self.assertEqual([row["name"] for row in offered], ["Portal"])
        for tool in (*connected.TOOLS, "record_commit"):
            body = dict(id="x", project="Secret", tool=tool, arguments=dict(issue="S-1"))
            reply = self.ask(body=body, Authorization=bearer)
            self.assertEqual((reply.status_code, "Secret work" in reply.text), (403, False))

    def test_wrong_requests(self):
        bearer = "Bearer " + self.secret
        good = dict(id="x", project="Portal", tool="add_tasks", arguments=dict(issue="P-1", tasks=["New"]))
        self.assertEqual(self.ask(body=good, Authorization=bearer).status_code, 200)
        for wrong in (
            dict(arguments=[]),
            dict(tool="approve_plan"),
            dict(id=""),
            dict(id=1),
            dict(arguments=dict(issue="P-1", tasks=["Other"])),
        ):
            with self.subTest(wrong):
                self.assertEqual(self.ask(body=good | wrong, Authorization=bearer).status_code, 400)
        self.assertEqual(
            self.ask(body=good, Authorization=bearer, Content_Type="text/plain").status_code, 400
        )
        self.assertNotIn("Other", self.tasks())

    def test_another_person_cannot_read_a_receipt(self):
        dana, fields = self.access.act_as(DANA), dict(issue="P-1", tasks=["New"])
        self.work.send(dana, "Portal", "add_tasks", fields, "one")
        found = self.work.send(self.olive, "Portal", "add_tasks", dict(issue="P-1", tasks=["Else"]), "one")
        self.assertEqual([task["name"] for task in found["tasks"]], ["Else"])

    def test_a_replaced_commit_is_kept(self):
        with closing(Store(self.path).db) as db:
            sqlite_receipts.keep_commit(db, "a" * 40, dict(keys="P-1"), 1000, 7)
            self.assertEqual(sqlite_receipts.kept_commit(db, "a" * 40), dict(keys="P-1"))

    def test_a_commit_nobody_kept(self):
        with closing(Store(self.path).db) as db:
            self.assertIsNone(sqlite_receipts.kept_commit(db, "a" * 40))
        good = dict(repository=REMOTE, commit="a" * 40, happened_at="2026-01-05T09:00:00Z")
        dana = self.access.act_as(DANA)
        self.work.send(dana, "Portal", "record_commit", good | dict(keys="P-1", commit="b" * 40), "one")
        with patch.object(sqlite_receipts, "kept_commit", return_value=None):
            with self.assertRaisesRegex(Error, "was not reported"):
                recorder = commits.Reported(
                    types.SimpleNamespace(db=None), self.entry(), commits.checked(good), 7
                )
                recorder.read("c" * 40)

    @staticmethod
    def entry():
        return mcp.Caller("", "u", "a", "Portal")

    def test_receipts_do_not_grow_forever(self):
        dana = self.access.act_as(DANA)
        self.work.send(dana, "Portal", "add_tasks", dict(issue="P-1", tasks=["New"]), "one", days=7)
        path = self.server.settings.folder / "projects" / f"{self.access.projects(self.olive)[0].id}.db"
        with closing(Store(str(path)).db) as db, db:
            db.execute("UPDATE server_receipts SET at=at-8*86400")
        self.work.send(dana, "Portal", "add_tasks", dict(issue="P-1", tasks=["More"]), "two", days=7)
        with closing(Store(str(path), read_only=True).db) as db:
            self.assertEqual(db.execute("SELECT id FROM server_receipts").fetchall(), [("two",)])


class TurnedOff(Computer):
    settings = dict(features__assistants="false")

    def test_keys_stop_working_and_changes_wait(self):
        self.refuses("turned off", "server", "connect", URL, "--project", "Portal", given=self.secret)


class Wire(unittest.TestCase):
    """What the client does with answers, without a server."""

    def line(self, status=200, raw=b"{}", error=None):
        reply = types.SimpleNamespace(status=status, read=lambda most: raw)
        http = types.SimpleNamespace(
            request=lambda *a: None if error is None else (_ for _ in ()).throw(error),
            getresponse=lambda: reply,
            close=lambda: None,
        )
        with (
            patch.object(server_wire, "context", return_value=None),
            patch.object(server_wire.http.client, "HTTPSConnection", return_value=http),
        ):
            return server_wire.Line(URL, "key")

    def test_answers(self):
        self.assertEqual(self.line(raw=b'{"a":1}').ask("GET"), dict(a=1))
        self.assertEqual(self.line(raw=b'{"a":1}').ask("POST", {}), dict(a=1))
        with self.assertRaisesRegex(server_wire.Declined, "No line"):
            self.line(400, b'{"error":"No\\nline"}').ask("GET")
        for status, raw in (
            (200, b"<html>"),
            (200, b"[]"),
            (200, b"[" * 200_000),
            (302, b"{}"),
            (404, b"{}"),
            (503, b"{}"),
        ):
            with self.subTest(status), self.assertRaises(server_wire.Unreachable):
                self.line(status, raw).ask("GET")
        with self.assertRaisesRegex(server_wire.Unreachable, "certificate"):
            self.line(error=server_wire.ssl.SSLCertVerificationError()).ask("GET")
        with self.assertRaisesRegex(server_wire.Unreachable, "reached"):
            self.line(error=ConnectionRefusedError()).ask("GET")

    def test_the_connection_is_always_tls_1_3(self):
        with patch.object(server_wire.ssl, "OPENSSL_VERSION_INFO", (3, 0, 0)):
            with self.assertRaisesRegex(Error, "OpenSSL 3.5"):
                server_wire.context()
        made = types.SimpleNamespace(set_groups=lambda groups: setattr(made, "groups", groups))
        with (
            patch.object(server_wire.ssl, "OPENSSL_VERSION_INFO", (3, 5, 0)),
            patch.object(server_wire.ssl, "create_default_context", return_value=made),
        ):
            server_wire.context()
            self.assertEqual(
                (made.minimum_version, made.groups),
                (server_wire.ssl.TLSVersion.TLSv1_3, server_wire.GROUPS),
            )
            del made.set_groups
            server_wire.context()
        with patch.object(server_wire.ssl, "OPENSSL_VERSION_INFO", (3, 5, 0)):
            with self.assertRaisesRegex(Error, "Cannot read the certificate"):
                server_wire.context("/nowhere.pem")

    def test_key_stores(self):
        row = outbox.Connection("P", "u", URL, "", "", 5, True, 9, False, 0.0)
        ring = Ring()
        with patch.object(server_wire.vault, "backend", return_value=ring):
            with self.assertRaisesRegex(server_wire.BadKey, "no key for P"):
                server_wire.key(row)
            server_wire.save_key(URL, "u", "secret")
            self.assertEqual(server_wire.key(row), "secret")
            server_wire.forget_key(URL, "u")
            server_wire.forget_key(URL, "u")
        broken = types.SimpleNamespace(get_password=lambda *a: 1 / 0)
        with patch.object(server_wire.vault, "backend", return_value=broken):
            with self.assertRaisesRegex(server_wire.BadKey, "locked"):
                server_wire.key(row)
        with patch.object(server_wire.vault, "backend", side_effect=ImportError):
            with self.assertRaisesRegex(Error, "connect"):
                server_wire.key(row)

    def test_a_hidden_prompt(self):
        with (
            patch.object(connected.sys, "stdin", types.SimpleNamespace(isatty=lambda: True)),
            patch.object(connected.getpass, "getpass", return_value=" k "),
        ):
            self.assertEqual(connected.ask_key(), "k")


if __name__ == "__main__":
    unittest.main()
