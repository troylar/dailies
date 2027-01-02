"""What clients see, and everything that must never reach them."""

import base64
import json
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

try:
    from tests.server_kit import OWNER, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

from dailies.server import client_view, sqlite_clients
from dailies.server.access import Refused
from dailies.server.roles import Role
from dailies.server.sqlite_projects import Caches, Projects
from dailies.server.web import CHANGES, FILES, READS
from dailies.storage import Store
from dailies.tracker import Error

COMMIT = "a1b2c3d4e5" * 4
PROMPT = base64.urlsafe_b64decode("miaA" * 16)
# Every technical or internal word in the project. None may reach a client.
INTERNAL = (
    "Falcon",
    "FAL-1",
    "FAL-2",
    "launch-internal",
    "Internal launch",
    "Cut costs",
    "Second goal",
    "Rewrite the parser",
    "Hidden issue",
    "Write the code",
    "Talk to legal",
    "Private note",
    "acme",
    "falcon-api",
    "fix-parser",
    COMMIT,
    COMMIT[:7],
    "leada",
    "mia",
    "olive",
)


def without_random(reply) -> str:
    """Give a passkey prompt without its random values. Every other part is still searched."""
    body = reply.json()
    if "options" not in body:
        return reply.text
    del body["step"], body["options"]["challenge"]
    body["options"].get("user", {}).pop("id", None)
    return json.dumps(body)


def item(kind: str, id: str, title: str, summary: str = "", date: str | None = None) -> dict:
    return dict(kind=kind, id=id, title=title, summary=summary, date=date)


def view(*items: dict, title: str = "Your new shop", summary: str = "") -> dict:
    return dict(title=title, summary=summary, items=list(items))


GOAL = item("milestone", "launch-internal", "Open the shop", "People can buy things.", "2027-03-31")
WORK = item("issue", "FAL-1", "Faster pages")


class Clients(unittest.TestCase):
    def setUp(self):
        self.server = Server(self, limits__sign_ins="500")
        self.access = self.server.access(self)
        self.olive = self.access.act_as(OWNER)
        self.work = Projects(self.access, self.server.settings.folder)
        for name in ("Falcon", "Other"):
            self.work.add(self.olive, name)
        self.call("create_issue", key="FAL-1", title="Rewrite the parser", tasks=["Write the code"])
        self.call("add_tasks", issue="FAL-1", tasks=["Talk to legal"])
        self.call("create_issue", key="FAL-2", title="Hidden issue", tasks=["Later", "Much later"])
        self.plan({"FAL-1": [1, 2]})
        sent = dict(repository="github.com/acme/falcon-api", branch="fix-parser", commit=COMMIT)
        sent |= dict(subject="FAL-1 Private note", keys="FAL-1", happened_at="2026-01-01T00:00:00Z")
        self.work.send(self.olive, "Falcon", "record_commit", sent, "one")
        self.work.note(self.olive, "Falcon", "FAL-1", "Private note", "n1")
        for name, role in (("leada", Role.MANAGER), ("mia", Role.MEMBER), ("carl", Role.CLIENT)):
            self.access.set_role(self.olive, f"{name}@example.com", "Falcon", role)
            setattr(self, name, self.access.act_as(f"{name}@example.com"))

    def call(self, tool: str, **fields) -> dict:
        return self.work.call(self.olive, "Falcon", tool, fields)

    def plan(self, tasks: dict) -> None:
        goals = [
            dict(id="launch-internal", name="Internal launch", goal="Cut costs", tasks=tasks),
            dict(id="second", name="Second goal", goal="Cut costs", tasks={"FAL-2": [1]}),
        ]
        document = dict(version=1, project="Falcon", milestones=goals)
        self.work.approve_plan(
            self.olive, "Falcon", self.work.draft_plan(self.olive, "Falcon", document)["draft"]
        )

    def share(self, *items: dict, version: int = 0, **options) -> dict:
        return self.work.client_share(self.leada, "Falcon", view(*items, **options), version)

    def page(self) -> dict:
        return self.work.client_page(self.carl, "Falcon")

    def browser(self, name: str, id: int):
        browser = self.server.browser()
        email = f"{name}@example.com"
        browser.sign_in(email, id, invite=self.server.invite(self, email))
        return browser


class Page(Clients):
    def test_nothing_is_shared_until_a_manager_does_it(self):
        self.assertIsNone(self.page())

    def test_live_progress_and_plain_words_only(self):
        preview = self.work.client_preview(self.leada, "Falcon", view(GOAL, WORK))
        shared = self.share(GOAL, WORK)
        self.assertEqual((shared["version"], shared["page"]["items"]), (1, preview["items"]))
        found = self.page()
        self.assertEqual(found["items"], preview["items"])
        self.assertEqual(found.keys(), {"title", "summary", "at", "items"})
        self.assertEqual(
            found["items"][0],
            dict(
                title="Open the shop",
                summary="People can buy things.",
                date="2027-03-31",
                percent=0,
                state="waiting",
            ),
        )
        self.assertIsNone(found["items"][1]["date"])
        self.call("change_task", issue="FAL-1", task="1", action="done")
        for row in self.page()["items"]:
            self.assertEqual((row["percent"], row["state"]), (50, "started"))
        self.call("change_task", issue="FAL-1", task="2", action="done")
        for row in self.page()["items"]:
            self.assertEqual((row["percent"], row["state"]), (100, "finished"))

    def test_new_work_changes_the_percentage_but_shows_no_name(self):
        self.share(GOAL)
        self.call("change_task", issue="FAL-1", task="1", action="done")
        self.call("add_tasks", issue="FAL-1", tasks=["Secret extra"])
        found = self.page()
        self.assertNotEqual(found["items"][0]["percent"], 50)
        self.assertNotIn("Secret extra", json.dumps(found))
        choices = self.work.client_choices(self.leada, "Falcon")
        self.assertEqual([row["issues"] for row in choices["milestones"]], [["FAL-1"], ["FAL-2"]])
        self.assertEqual((choices["version"], choices["view"]["items"]), (1, [GOAL]))
        self.share(GOAL, WORK, version=1)
        self.assertEqual(self.work.client_choices(self.leada, "Falcon")["milestones"][0]["issues"], [])

    def test_finished_tasks_with_an_open_release_are_not_finished_work(self):
        goal = dict(done=2, total=2, active=0, percent=100, tasks=[dict(issue_delivery="pending")])
        self.assertEqual(client_view.milestone_progress(goal), dict(percent=100, state="checking"))
        row = dict(done=2, total=2, working=[], delivery=dict(total=2, finished=False))
        self.assertEqual(client_view.issue_progress(row)["state"], "checking")
        empty = dict(done=0, total=0, working=[], delivery=dict(total=0, finished=False))
        self.assertEqual(client_view.issue_progress(empty), dict(percent=None, state="waiting"))

    def test_a_change_of_plan_that_nobody_approved_is_not_finished_work(self):
        self.share(GOAL)
        self.call("change_task", issue="FAL-1", task="1", action="done")
        self.call("change_task", issue="FAL-1", task="2", action="drop", text="Too slow")
        shown = self.page()["items"][0]
        self.assertEqual((shown["percent"], shown["state"]), (None, "started"))

    def test_a_page_reads_only_what_it_shows(self):
        self.share(WORK)
        with patch.object(self.work, "_show_plan", side_effect=AssertionError("read the plan")):
            self.assertEqual(self.page()["items"][0]["title"], "Faster pages")

    def test_the_plan_is_read_once_and_then_kept_up_to_date(self):
        self.share(GOAL)
        self.assertEqual(self.page()["items"][0]["percent"], 0)
        read = self.work.caches.of(str(self.file())).scopes["Falcon"].features
        before = dict(read)
        self.call("change_task", issue="FAL-1", task="1", action="done")
        self.assertEqual(self.page()["items"][0]["percent"], 50)
        self.assertIs(read["FAL-2"], before["FAL-2"], "An issue that did not change was read again.")
        self.assertIsNot(read["FAL-1"], before["FAL-1"])
        with closing(Store(self.file()).db) as db, db:  # As after a restore: another copy, an older state.
            db.execute("UPDATE metadata SET value='another' WHERE key='source'")
            db.execute("DELETE FROM milestone_plans")
        self.assertEqual(self.page()["items"], [])

    def test_only_the_projects_used_last_stay_in_memory(self):
        caches = Caches(2)
        first = caches.of("a")
        self.assertIsNot(caches.of("b"), first)
        self.assertIs(caches.of("a"), first)
        caches.of("c")
        self.assertEqual(list(caches.kept), ["a", "c"])

    def test_an_item_that_left_the_plan_disappears(self):
        self.share(GOAL, WORK)
        with closing(Store(self.file()).db) as db, db:
            db.execute("DELETE FROM milestone_plans")
        self.assertEqual([row["title"] for row in self.page()["items"]], ["Faster pages"])
        self.assertEqual(self.work.client_choices(self.leada, "Falcon")["milestones"], [])

    def file(self) -> Path:
        return self.work._path(self.access.store.project_named("Falcon"))

    def test_sharing_stops_at_once_and_is_recorded(self):
        self.share(GOAL)
        entry = self.access.store.last_entry()
        self.assertEqual(
            (entry.action, entry.detail, entry.actor), ("client.share", "1 items", self.leada.person)
        )
        with self.assertRaises(Error):
            self.work.client_share(self.leada, "Falcon", {}, 1)
        self.assertEqual(self.page()["title"], "Your new shop", "An empty view does not stop sharing.")
        self.assertEqual(self.work.client_share(self.leada, "Falcon", None, 1), dict(version=2, page=None))
        self.assertEqual(self.access.store.last_entry().detail, "stopped")
        self.assertIsNone(self.page())

    def test_two_managers_cannot_overwrite_each_other(self):
        self.share(GOAL)
        with self.assertRaisesRegex(Error, "Somebody else changed"):
            self.share(WORK)
        self.assertEqual([e.action for e in self.access.log(self.olive, 50)[0]].count("client.share"), 1)
        with patch.object(self.access, "note_client_view", side_effect=Refused("no", "no")):
            self.assertRaises(Refused, self.share, WORK, version=1)
        self.assertEqual(self.page()["items"][0]["title"], "Open the shop")


class Wording(Clients):
    def refuses(self, message: str, *items: dict, **options) -> None:
        for run in (self.work.client_preview, lambda *a: self.work.client_share(*a, 0)):
            with self.subTest(message), self.assertRaisesRegex(Error, message):
                run(self.leada, "Falcon", view(*items, **options))
        self.assertIsNone(self.page())

    def test_technical_words_are_refused_everywhere(self):
        for word in (
            "FAL-1",
            "ACME-77",
            "#12",
            "fix-parser",
            "Fix-Parser",
            "feature/login",
            COMMIT,
            COMMIT[:7],
            "/srv/app",
            "~/code",
            "C:\\work",
            "https://example.com/x",
            "github.com/acme/other",
            "falcon-api",
            "acme/falcon-api",
            "launch-internal",
            "\uff26\uff21\uff2c\uff0d\uff11",
            "0b0e1a5e-2f7b-4f5e-9f07-0d0b6d1a2c3d",
        ):
            text = f"Now with ({word})."
            self.refuses("is a technical detail", item("milestone", "second", text))
            self.refuses("is a technical detail", item("milestone", "second", "Fine", text))
            self.refuses("is a technical detail", GOAL, title=text)
            self.refuses("is a technical detail", GOAL, summary=text)

    def test_everyday_words_are_fine(self):
        for text in (
            "Sign-up and sign-in",
            "Phase 2: up to 50% faster",
            "Top-10 list, 24/7 help",
            "Ready by 2027-03-31",
            "Added and defaced",
            "Checkout and/or cart",
            "Café – “new” menu",
        ):
            with self.subTest(text):
                self.work.client_preview(self.leada, "Falcon", view(item("milestone", "second", text)))

    def test_odd_documents_are_refused(self):
        self.refuses("Choose 1 to 100")
        self.refuses("Choose 1 to 100", *[GOAL] * 101)
        self.refuses("chosen twice", GOAL, GOAL)
        self.refuses("not in this project", item("milestone", "nope", "Fine"))
        self.refuses("not in this project", item("issue", "FAL-9", "Fine"))
        self.refuses("Write a plain title", GOAL | dict(title=" "))
        self.refuses("Use up to 120", GOAL | dict(title="x" * 121))
        self.refuses("Use up to 800", GOAL | dict(summary="x\u202ey"))
        self.refuses("as text", GOAL | dict(summary=5))
        self.refuses("Use a date", GOAL | dict(date="soon"))
        self.refuses("Each item needs", GOAL | dict(extra="x"))
        self.refuses("Each item needs", GOAL | dict(kind="task"))
        self.refuses("Each item needs", GOAL | dict(id=5))
        self.refuses("Each item needs", "text")
        self.refuses("Blocked client view", GOAL | dict(title="password=hunter2hunter2"))
        with self.assertRaisesRegex(Error, "Send title, summary and items"):
            self.work.client_preview(self.leada, "Falcon", dict(title="x"))

    def test_an_issue_of_another_project_cannot_be_shown(self):
        self.work.call(self.olive, "Other", "create_issue", dict(key="OTH-1", title="Other work"))
        self.refuses("OTH-1 is not in this project", item("issue", "OTH-1", "Fine"))


class Limits(Clients):
    def test_only_managers_and_owners_share(self):
        _, secret = self.access.add_key(self.leada, "k", ["Falcon"])
        for who in (self.mia, self.carl, self.access.use_key(secret)):
            for run in (
                lambda who=who: self.work.client_choices(who, "Falcon"),
                lambda who=who: self.work.client_preview(who, "Falcon", view(GOAL)),
                lambda who=who: self.work.client_share(who, "Falcon", view(GOAL), 0),
                lambda who=who: self.work.client_share(who, "Falcon", None, 0),
            ):
                with self.assertRaises(Refused):
                    run()
        self.assertIsNone(self.page())

    def test_a_client_gets_nothing_else_from_any_address(self):
        """Ask for everything the server has, as a client, and search each answer."""
        self.share(GOAL, WORK, summary="We are on time.")
        self.call("change_task", issue="FAL-1", task="1", action="start")
        carl = self.browser("carl", 5)
        everything = dict(
            project="Falcon", issue="FAL-1", query="", id="x", draft="v1", task="1", action="done"
        )
        everything |= dict(text="x", email="mia@example.com", role="client", name="x", projects=["Falcon"])
        everything |= dict(view=view(GOAL), version=1, step="x", credential={})
        # A challenge is random, so it can spell a word searched for below. Make every one spell "mia".
        for name in (
            "registration.generate_registration_options",
            "authentication.generate_authentication_options",
        ):
            forced = patch.object(sys.modules[f"webauthn.{name}"], "generate_challenge", lambda: PROMPT)
            forced.start()
            self.addCleanup(forced.stop)
        before = {path: path.read_bytes() for path in self.work.folder.glob("*.db")}
        for path in READS:
            for query in (
                {},
                dict(project="Falcon", issue="FAL-1"),
                dict(project="Other"),
                dict(refused="1"),
            ):
                reply = carl.get(path, **query)
                with self.subTest(path, query=query):
                    said = reply.text.replace("carl@example.com", "")
                    allowed = "Falcon" if query.get("project") == "Falcon" else None  # They typed it.
                    for word in INTERNAL:
                        if word != allowed:
                            self.assertNotIn(word, said)
                    if path == "/api/people":
                        self.assertEqual(reply.json(), dict(people=[]))
                    elif path == "/api/promises":
                        self.assertEqual(reply.json()["promises"], [])
                    elif path not in ("/api/client", "/api/projects", "/api/session", "/api/keys"):
                        self.assertGreaterEqual(reply.status_code, 400)
        for path in CHANGES:
            with self.subTest(path):
                reply = carl.post(path, everything)
                prompt = path in ("/api/passkey/offer", "/api/passkey/ask")  # These only start a prompt.
                if not prompt:
                    self.assertGreaterEqual(reply.status_code, 400)
                said = without_random(reply) if prompt else reply.text
                for word in INTERNAL[1:]:
                    self.assertNotIn(word, said.replace("mia@example.com", ""))
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        for path in FILES:
            self.assertNotIn(b"Falcon", carl.get(path).content)
        self.assertEqual(carl.get("/api/work", project="Falcon").json(), dict(projects=[], client=True))

    def test_pages_for_each_role(self):
        self.share(GOAL)
        carl, mia = self.browser("carl", 5), self.browser("mia", 6)
        self.assertEqual(len(carl.get("/api/client").json()["pages"]), 1)
        self.assertEqual(mia.get("/api/client").json(), dict(pages=[]))
        self.assertEqual(
            mia.get("/api/client", project="Falcon").json()["pages"][0]["title"], "Your new shop"
        )
        self.access.set_role(self.olive, "carl@example.com", "Other", Role.CLIENT)
        self.assertEqual(len(carl.get("/api/client").json()["pages"]), 1)
        self.access.drop_role(self.olive, "carl@example.com", "Falcon")
        self.assertEqual(carl.get("/api/client").json(), dict(pages=[]))
        self.assertEqual(carl.get("/api/client", project="Falcon").status_code, 403)

    def test_a_guessed_project_name_is_not_confirmed(self):
        carl = self.browser("carl", 5)
        for path in ("/api/issues", "/api/plan", "/api/client/edit"):
            said = [carl.get(path, project=name) for name in ("Falcon", "Nope")]
            self.assertEqual({reply.status_code for reply in said}, {403})
            self.assertEqual(said[0].json()["error"].replace("Falcon", "Nope"), said[1].json()["error"])

    def test_a_manager_shares_from_the_page(self):
        lead = self.browser("leada", 8)
        self.assertEqual(lead.get("/api/client/edit", project="Falcon").json()["version"], 0)
        body = dict(project="Falcon", view=view(GOAL), version=0)
        self.assertEqual(
            lead.post("/api/client/preview", body).json()["page"]["items"][0]["title"], "Open the shop"
        )
        self.assertEqual(lead.post("/api/client/share", body).json()["version"], 1)
        for wrong in (dict(view="x"), dict(version="1")):
            self.assertEqual(lead.post("/api/client/share", body | wrong).status_code, 400)
        stop = dict(project="Falcon", stop=True, version=1)
        self.assertEqual(lead.post("/api/client/share", stop).json(), dict(version=2, page=None))

    def test_the_owner_can_turn_it_off(self):
        self.share(GOAL)
        self.server = Server(self, features__clients="false")
        access = self.server.access(self)
        olive = access.act_as(OWNER)
        Projects(access, self.server.settings.folder).add(olive, "Falcon")
        access.set_role(olive, "carl@example.com", "Falcon", Role.CLIENT)
        with self.assertRaisesRegex(Error, "is off on this server"):
            Projects(access, self.server.settings.folder).client_share(olive, "Falcon", view(GOAL), 0)
        carl = self.browser("carl", 5)
        self.assertEqual(carl.get("/api/client").json(), dict(pages=[]))
        reply = carl.get("/api/client", project="Falcon")
        self.assertEqual(
            (reply.status_code, reply.json()["error"]), (403, 'No project "Falcon" that you can open.')
        )
        access.set_role(olive, "mia@example.com", "Falcon", Role.MEMBER)
        reply = self.browser("mia", 6).get("/api/client", project="Falcon")
        self.assertEqual(
            (reply.status_code, reply.json()["error"]), (403, "The client view is off on this server.")
        )

    def test_words_are_looked_up_only_when_needed(self):
        self.assertEqual(sqlite_clients.named(None, set()), set())


if __name__ == "__main__":
    unittest.main()
