"""Try every way into another project's work, and move a project from a local database."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from dailies import mcp, status_updates, sync
from dailies.server import cli, sqlite_projects
from dailies.server.access import Access, Refused
from dailies.server.roles import Action, Role
from dailies.server.sqlite_projects import TOOLS, Projects
from dailies.server.sqlite_store import SqliteStore
from dailies.server.store import StoreError
from dailies.storage import Store
from dailies.tracker import Error

PLAN = dict(
    version=1,
    project="Portal",
    milestones=[dict(id="m1", name="First", goal="Ship it", tasks={"P-1": [1]})],
)


def view(issue: str) -> dict:
    item = dict(kind="issue", id=issue, title="Sign up", summary="", date=None)
    return dict(title="Your portal", summary="", items=[item])


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), DAILIES_USER="Dana"))
        store = SqliteStore(self.home / "server" / "access.db", create=True)
        self.addCleanup(store.close)
        self.access = Access(store, via="test")
        self.access.start("olive@example.com", "Olive")
        self.olive = self.access.act_as(None)
        self.work = Projects(self.access, self.home / "server")
        for project, key in (("Portal", "P-1"), ("Secret", "S-1")):
            self.work.add(self.olive, project)
            self.work.call(
                self.olive,
                project,
                "create_issue",
                dict(key=key, title=f"{project} work", tasks=["First", "Second"]),
            )
        for name, role in (("mona", Role.MANAGER), ("dana", Role.MEMBER), ("carl", Role.CLIENT)):
            self.access.set_role(self.olive, f"{name}@example.com", "Portal", role)
            setattr(self, name, self.access.act_as(f"{name}@example.com"))

    def file(self, project: str) -> Path:
        return self.work._path(self.access.store.project_named(project))


class Work(Base):
    def requests(self, project: str, key: str) -> dict:
        """Everything the server can do with a project's work, and what each one needs."""
        call = self.work.call

        def result(who):
            return dict(source_id=f"{who.person}:{who.key}", result="passed")

        return {
            "find_issues": (Action.READ, lambda who: call(who, project, "find_issues", {})),
            "show_issue": (Action.READ, lambda who: call(who, project, "show_issue", dict(issue=key))),
            "create_issue": (
                Action.CHANGE,
                lambda who: call(who, project, "create_issue", dict(key=f"{key}-new", title="New")),
            ),
            "add_tasks": (
                Action.CHANGE,
                lambda who: call(who, project, "add_tasks", dict(issue=key, tasks=["Third"])),
            ),
            "change_task": (
                Action.CHANGE,
                lambda who: call(who, project, "change_task", dict(issue=key, task="2", action="done")),
            ),
            "send_update": (
                Action.CHANGE,
                lambda who: call(
                    who,
                    project,
                    "send_update",
                    dict(id=f"u-{who.person}", issue_key=key, data=dict(text="Hi")),
                ),
            ),
            "promised_to": (Action.READ, lambda who: self.work.promised_to(who, project)),
            "note": (
                Action.CHANGE,
                lambda who: self.work.note(who, project, key, "Hello", f"n-{who.person}"),
            ),
            "send": (
                Action.CHANGE,
                lambda who: self.work.send(
                    who, project, "add_tasks", dict(issue=key, tasks=["Sent"]), f"s-{who.person}"
                ),
            ),
            "operate": (
                Action.REPORT,
                lambda who: self.work.operate(who, project, "ci_result", result(who)),
            ),
            "run_start": (
                Action.REPORT,
                lambda who: self.work.run_start(who, project, run=f"s-{who.person}", name="tests"),
            ),
            "run_heartbeat": (
                Action.REPORT,
                lambda who: self.work.run_heartbeat(who, project, run=f"none-{who.person}"),
            ),
            "run_finish": (
                Action.REPORT,
                lambda who: self.work.run_finish(who, project, run=f"f-{who.person}", result="passed"),
            ),
            "runs": (Action.READ, lambda who: self.work.runs(who, project)),
            "times": (Action.READ, lambda who: self.work.times(who, project, key)),
            "steps": (Action.READ, lambda who: self.work.steps(who, project)),
            "set_steps": (
                Action.APPROVE,
                lambda who: self.work.set_steps(
                    who, project, [dict(label=n, meaning="done") for n in ("A", "B")], f"st-{who.person}"
                ),
            ),
            "promise": (
                Action.CHANGE,
                lambda who: self.work.promise(
                    who, project, f"pr-{who.person}", what="Made up", to="a client", issues=[key]
                ),
            ),
            "decide_promise": (
                Action.CHANGE,
                lambda who: self.work.decide_promise(who, project, "confirm", promise="p-none"),
            ),
            "promises": (Action.READ, lambda who: self.work.promises(who, project)),
            "show_promise": (Action.READ, lambda who: self.work.show_promise(who, project, "p-none")),
            "move_issue": (
                Action.CHANGE,
                lambda who: self.work.move_issue(who, project, key, "A", None, f"mv-{who.person}"),
            ),
            "ci_result": (
                Action.REPORT,
                lambda who: self.work.ci_result(who, project, **result(who)),
            ),
            "check_history": (Action.READ, lambda who: self.work.check_history(who, project)),
            "journal": (Action.READ, lambda who: self.work.journal(who, project)),
            "overview": (Action.READ, lambda who: self.work.overview(who, dict(project=project))),
            "page": (Action.READ, lambda who: self.work.page(who, project, {})),
            "answer": (Action.CHANGE, lambda who: self.work.answer(who, project, key, 1, 0.0, "Yes")),
            "asks": (Action.READ, lambda who: self.work.asks(who, project, key)),
            "plan": (Action.READ, lambda who: self.work.plan(who, project)),
            "draft_plan": (Action.CHANGE, lambda who: self.work.draft_plan(who, project, PLAN)),
            "approve_plan": (Action.APPROVE, lambda who: self.work.approve_plan(who, project, "v1")),
            "client_page": (Action.CLIENT_VIEW, lambda who: self.work.client_page(who, project)),
            "client_choices": (Action.APPROVE, lambda who: self.work.client_choices(who, project)),
            "client_preview": (
                Action.APPROVE,
                lambda who: self.work.client_preview(who, project, view(key)),
            ),
            "client_share": (
                Action.APPROVE,
                lambda who: self.work.client_share(who, project, view(key), 0),
            ),
        }

    def test_the_list_of_requests_is_complete(self):
        methods = {
            name for name in vars(Projects) if not name.startswith("_") and name not in ("call", "add")
        }
        self.assertEqual(set(self.requests("Portal", "P-1")), set(TOOLS) | methods - {"bring_in"})

    def test_nothing_reaches_another_project(self):
        _, secret = self.access.add_key(self.olive, "k", ["Portal"])
        before = self.file("Secret").read_bytes()
        for who in (self.mona, self.dana, self.carl, self.access.use_key(secret)):
            for name, (_, run) in self.requests("Secret", "S-1").items():
                with self.subTest(name), self.assertRaisesRegex(Refused, 'No project "Secret"') as caught:
                    run(who)
                self.assertNotIn("S-1", str(caught.exception))
                self.assertEqual(self.access.store.last_entry().outcome, "refused")
        self.assertEqual(self.file("Secret").read_bytes(), before)

    def test_somebody_who_may_only_read_is_asked_nothing(self):
        _, secret = self.access.add_key(self.olive, "reader", ["Secret"], read_only=True)
        self.assertEqual(self.work.asks(self.access.use_key(secret), "Secret", "S-1"), [])

    def test_a_paused_or_delivered_issue_asks_nobody(self):
        self.work.call(self.dana, "Portal", "change_task", dict(issue="P-1", task="1", action="start"))
        wait = dict(issue="P-1", task="1", action="wait", text="Which one?", waiting_on="X")
        self.work.call(self.dana, "Portal", "change_task", wait)

        def write(kind: str, **fields) -> None:
            store = Store(self.file("Portal"))
            with closing(store.db):
                store.write("P-1", kind, "Dana", **fields)

        def asked() -> list[str]:
            return [row["question"] for row in self.work.asks(self.dana, "Portal", "P-1")]

        self.assertEqual(asked(), ["Which one?"])
        write("suspend")
        self.assertEqual(asked(), [])
        write("resume")
        self.assertEqual(asked(), ["Which one?"])
        # Dailies refuses to deliver with a task still open, so only the status is set here.
        delivered = patch("dailies.server.sqlite_projects.overview", return_value=dict(status="delivered"))
        with delivered:
            self.assertEqual(asked(), [])

    def test_another_projects_key_or_name_finds_nothing(self):
        """Ask inside an allowed project for things that exist only in the other one."""
        for tool, fields in (
            ("show_issue", dict(issue="S-1")),
            ("show_issue", dict(issue="Secret work")),
            ("add_tasks", dict(issue="S-1", tasks=["x"])),
            ("change_task", dict(issue="S-1", task="1", action="start")),
            ("send_update", dict(id="u", issue_key="S-1", data=dict(text="x"))),
            ("create_issue", dict(key="N-1", title="x", project="Secret")),
        ):
            with self.subTest(tool), self.assertRaises(Error) as caught:
                self.work.call(self.dana, "Portal", tool, fields)
            self.assertNotIn("Secret work", str(caught.exception))
        found = self.work.call(self.dana, "Portal", "find_issues", dict(project="Secret"))
        self.assertEqual(found, dict(total=0, issues=[]))
        # The same key can exist in both projects. Taking it says nothing about the other one.
        made = self.work.call(self.dana, "Portal", "create_issue", dict(key="S-1", title="Mine"))
        self.assertEqual(made["result"], "created")

    def test_each_role_can_do_exactly_what_it_should(self):
        rights = {
            self.mona: {Action.CLIENT_VIEW, Action.READ, Action.CHANGE, Action.REPORT, Action.APPROVE},
            self.dana: {Action.CLIENT_VIEW, Action.READ, Action.CHANGE, Action.REPORT},
            self.carl: {Action.CLIENT_VIEW},
        }
        for who, may in rights.items():
            for name, (need, run) in self.requests("Portal", "P-1").items():
                with self.subTest(name, may=may):
                    if need in may:
                        try:
                            run(who)
                        except Refused:
                            self.fail("refused")
                        except Error:
                            self.assertIn(
                                name,
                                ("draft_plan", "approve_plan", "answer", "decide_promise", "show_promise"),
                            )
                    else:
                        self.assertRaises(Refused, run, who)

    def test_the_signed_in_person_is_recorded(self):
        _, secret = self.access.add_key(self.dana, "laptop", ["Portal"])
        key = self.access.use_key(secret)
        fields = dict(id="u1", issue_key="P-1", actor="Olive", data=dict(text="From the key"))
        self.work.call(key, "Portal", "send_update", fields)
        self.work.note(self.dana, "Portal", "P-1", "From Dana", "n1")
        self.work.note(self.dana, "Portal", "P-1", "From Dana", "n1")
        self.work.call(key, "Portal", "change_task", dict(issue="P-1", task="1", action="start"))
        with closing(Store(self.file("Portal"), read_only=True).db) as db:
            events = [json.loads(e) for (e,) in db.execute("SELECT event FROM events ORDER BY seq")]
        self.assertEqual(
            [(e["kind"], e["actor"], e["user"]) for e in events[-3:]],
            [
                ("note", "laptop", "dana@example.com"),
                ("note", "dana@example.com", "dana@example.com"),
                ("start", "laptop", "dana@example.com"),
            ],
        )

    def test_nobody_can_speak_for_somebody_else(self):
        _, secret = self.access.add_key(self.dana, "laptop", ["Portal"])
        key = self.access.use_key(secret)
        moment = dict(happened_at="2026-01-05T09:00:00Z")
        sent = dict(repository="github.com/calvin/portal", commit="b" * 40, keys="P-1", **moment)
        self.work.send(key, "Portal", "record_commit", sent, "c1")
        forged = dict(id="c2", kind="commit", source="git", actor="olive@example.com", issue_key="P-1")
        forged |= dict(repository=sent["repository"], data=dict(commit="a" * 40), **moment)
        self.work.send(key, "Portal", "send_update", forged, "c2")
        found = self.work.call(self.dana, "Portal", "show_issue", dict(issue="P-1"))
        whose = [(row["by"], row["user"]) for row in found["recent"][:2]]
        self.assertEqual(whose, [("laptop", "dana@example.com")] * 2)
        self.assertEqual({(c["actor"], c["user"]) for c in found["commits"]}, set(whose))
        with self.assertRaisesRegex(Error, "Leave out email addresses"):
            self.access.add_key(self.dana, "olive@example.com", ["Portal"])

    def test_a_manager_approves_a_members_draft(self):
        self.work.draft_plan(self.dana, "Portal", PLAN)
        self.assertRaises(Refused, self.work.approve_plan, self.dana, "Portal", "v1")
        self.assertTrue(self.work.approve_plan(self.mona, "Portal", "v1")["applied"])
        history = self.work.plan(self.dana, "Portal", "history")["history"]
        self.assertEqual(
            (history[0]["author"], history[0]["approver"]), ("dana@example.com", "mona@example.com")
        )
        with self.assertRaisesRegex(Error, "Unknown milestone view"):
            self.work.plan(self.dana, "Portal", "apply")

    def test_the_now_page_repeats_nothing(self):
        status, tag, report = self.work.overview(self.dana, {})
        self.assertEqual((status, report["projects"]), (200, ["Portal"]))
        self.assertEqual(self.work.overview(self.dana, {}, tag)[0], 304)

    def test_only_listed_tools_run(self):
        self.assertLess(set(TOOLS), set(mcp.TOOLS))
        with self.assertRaisesRegex(Error, "Unknown tool"):
            self.work.call(self.olive, "Portal", "read_settings", {})
        with self.assertRaisesRegex(Error, "Unknown argument"):
            self.work.call(self.olive, "Portal", "find_issues", dict(path="/etc"))

    def test_missing_open_or_damaged_data_is_refused_plainly(self):
        path = self.file("Portal")

        def unread():
            with redirect_stdout(StringIO()) as said:
                report = self.work.overview(self.dana, {})[2]
            self.assertNotIn("Portal", said.getvalue())
            return report["unread"]

        path.chmod(0o644)
        self.assertEqual(unread(), ["Portal"])
        with self.assertRaisesRegex(StoreError, "Only your account"):
            self.work.call(self.dana, "Portal", "find_issues", {})
        path.chmod(0o600)
        path.write_bytes(b"broken" * 2000)
        self.assertEqual(unread(), ["Portal"])
        with self.assertRaisesRegex(StoreError, "busy or damaged"):
            self.work.call(self.dana, "Portal", "find_issues", {})
        path.unlink()
        self.assertEqual(unread(), ["Portal"])
        with self.assertRaisesRegex(Error, "is missing"):
            self.work.call(self.dana, "Portal", "find_issues", {})

    def test_a_project_without_a_file_is_not_added(self):
        with patch("dailies.server.sqlite_projects.registry.ensure_tables", side_effect=sqlite3.Error):
            with self.assertRaises(StoreError):
                self.work.add(self.olive, "Third")
        self.assertIsNone(self.access.store.project_named("Third"))
        self.assertEqual(len(list(self.work.folder.glob("*"))), 2)
        with self.assertRaises(Refused):
            self.work.add(self.dana, "Third")
        self.assertEqual(len(list(self.work.folder.glob("*"))), 2)


class Import(Base):
    def setUp(self):
        super().setUp()
        self.path = self.home / "work.db"
        self.local = Store(self.path)
        self.addCleanup(self.local.db.close)
        write = self.local.write
        write("W-1", "plan", "Dana", user="Dana", project="Web", title="Improve web")
        write("W-1", "add", "Dana", user="Dana", name="First")
        write("X-1", "plan", "Dana", user="Dana", project="Private", title="Hidden plans")
        write("W-1", "start", "Dana", user="Dana", id=1)

    def test_history_and_permanent_ids_survive(self):
        project, report = self.work.bring_in(self.olive, "Web", self.local)
        self.assertEqual(report, dict(issues=1, left_out=[]))
        with closing(Store(self.file("Web"), read_only=True).db) as db:
            copied = Store.__new__(Store)
            copied.db = db
            self.assertEqual(copied.read("W-1").events, self.local.read("W-1").events)
            ids = [dict(key="W-1", tasks=[dict(id=1)]) for _ in range(2)]
            copied.identify(ids[0])
            self.local.identify(ids[1])
            self.assertEqual(*ids)
            registry = db.execute("SELECT id,name FROM project_registry").fetchall()
        self.assertEqual(registry, [(project.id, "Web")])
        self.assertNotIn(b"Hidden plans", self.file("Web").read_bytes())
        # Work that was active when it moved still belongs to the local name that started it.
        with self.assertRaisesRegex(Error, "active under Dana"):
            self.work.call(self.olive, "Web", "change_task", dict(issue="W-1", task="1", action="done"))

    def test_folder_sync_or_the_server_but_not_both(self):
        shared = self.home / "shared"
        shared.mkdir()
        sync.choose_folder(self.local, str(self.path), str(shared), "Dana")
        sync.switch(self.local, "Web", True, "Dana")
        with self.assertRaisesRegex(Error, "syncs through a folder"):
            self.work.bring_in(self.olive, "Web", self.local)
        self.assertIsNone(self.access.store.project_named("Web"))
        sync.switch(self.local, "Web", False, "Dana")
        self.work.bring_in(self.olive, "Web", self.local)
        with self.assertRaisesRegex(Error, "moved to a shared server"):
            sync.switch(self.local, "Web", True, "Dana")
        sync.switch(self.local, "Private", True, "Dana")

    def test_folder_sync_cannot_start_during_the_copy(self):
        shared = self.home / "shared"
        shared.mkdir()
        sync.choose_folder(self.local, str(self.path), str(shared), "Dana")
        copy, other = sqlite_projects.copy_project, Store(self.path)
        self.addCleanup(other.db.close)

        def meanwhile(*args) -> dict:
            with self.assertRaisesRegex(Error, "moved to a shared server"):
                sync.switch(other, "Web", True, "Dana")
            return copy(*args)

        with patch.object(sqlite_projects, "copy_project", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.work.bring_in(self.olive, "Web", self.local)
        sync.switch(other, "Web", True, "Dana")  # The move failed, so this is allowed again.
        sync.switch(other, "Web", False, "Dana")
        with patch.object(sqlite_projects, "copy_project", side_effect=meanwhile):
            self.work.bring_in(self.olive, "Web", self.local)
        with self.assertRaises(Error):
            self.work.bring_in(self.olive, "Web", self.local)
        with self.assertRaisesRegex(Error, "moved to a shared server"):
            sync.switch(other, "Web", True, "Dana")

    def test_updates_and_delivery_stages_come_along(self):
        update = dict(version=1, kind="note", id="n-1", source="ci", actor="CI", data=dict(text="Green"))
        update |= dict(happened_at="2026-01-01T00:00:00Z", issue_key="W-1")
        hidden = update | dict(id="n-2", issue_key="X-1")
        for each in (update, hidden):
            status_updates.apply(self.local, each, "Dana")
        self.local.stage_defaults("Web", ["Review", "Deploy"])
        self.work.bring_in(self.olive, "Web", self.local)
        copied = Store(self.file("Web"))
        self.addCleanup(copied.db.close)
        before = len(copied.read("W-1").events)
        self.assertEqual(status_updates.apply(copied, update, "Dana")["result"], "already recorded")
        self.assertEqual(len(copied.read("W-1").events), before)
        self.assertEqual(copied.db.execute("SELECT count(*) FROM received_updates").fetchone(), (1,))
        self.work.call(self.olive, "Web", "create_issue", dict(key="W-9", title="Later"))
        stages = [stage["name"] for stage in copied.read("W-9").delivery.stages]
        self.assertEqual(stages, ["Review", "Deploy"])

    def test_text_that_looks_like_a_key_stays_behind(self):
        with patch("dailies.privacy.screen"):
            self.local.write("W-2", "plan", "Dana", user="Dana", project="Web", title="password=hunter2")
        with self.assertRaisesRegex(Error, "W-2 looks like"):
            self.work.bring_in(self.olive, "Web", self.local)
        _, report = self.work.bring_in(self.olive, "Web", self.local, leave_out=True)
        self.assertEqual(report, dict(issues=1, left_out=["W-2"]))

    def test_an_incomplete_copy_adds_nothing(self):
        with patch("dailies.sync_receive.live_board.finished", side_effect=ValueError):
            with self.assertRaisesRegex(Error, "1 issues could not be copied"):
                self.work.bring_in(self.olive, "Web", self.local)
        self.assertIsNone(self.access.store.project_named("Web"))
        self.work.bring_in(self.olive, "Web", self.local)

    def test_a_project_arrives_once(self):
        with self.assertRaisesRegex(Error, "Unknown project"):
            self.work.bring_in(self.olive, "Nope", self.local)
        project, _ = self.work.bring_in(self.olive, "Web", self.local)
        self.access.remove_project(self.olive, "Web")
        with self.assertRaisesRegex(Error, "already on the server, or was removed"):
            self.work.bring_in(self.olive, "Web", self.local)
        with self.access.store.transaction():
            self.access.store.db.execute("DELETE FROM projects WHERE id=?", (project.id,))
        with self.assertRaisesRegex(Error, "file already exists"):
            self.work.bring_in(self.olive, "Web", self.local)

    def test_commands(self):
        def run(*args: str) -> str:
            with redirect_stdout(StringIO()) as output:
                cli.main(["--data", str(self.home / "server"), *args])
            return output.getvalue()

        with patch("dailies.privacy.screen"):
            self.local.write("W-2", "plan", "Dana", user="Dana", project="Web", title="password=hunter2")
        source = ("--from", str(self.path))
        self.assertIn("Left out: W-2", run("project", "import", "Web", *source, "--leave-out"))
        self.assertIn("with 1 issues", run("project", "import", "Private", *source))
        found = json.loads(run("call", "find_issues", "--project", "Web", "--with", '{"query": "web"}'))
        self.assertEqual(found["total"], 1)
        for wrong in ("[]", "{"):
            with self.assertRaisesRegex(Error, "JSON object"):
                run("call", "find_issues", "--project", "Web", "--with", wrong)
