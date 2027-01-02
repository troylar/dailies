"""What the team server keeps apart and refuses, on a temporary server with made-up people and work.

Every case says what must not happen. The list of routes comes from the app itself, so a new route
fails until somebody writes down who may use it.
"""

import contextlib
import http.client
import io
import json
import logging
import shutil
import socket
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.parse import quote, urlsplit

try:
    import uvicorn
    from joserfc import jwt

    from tests.server_kit import OWNER, URL, Authenticator, Browser, Server, b64
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

from dailies.server import backups, operations, serve, settings
from dailies.server.access import Refused, checked_email
from dailies.server.roles import Role
from dailies.server.sqlite_projects import TOOLS, Projects
from dailies.server.web import FILES, Site
from dailies.storage import Store
from dailies.tracker import Error

try:
    from playwright.sync_api import Error as PageError
    from playwright.sync_api import sync_playwright
except ModuleNotFoundError:
    sync_playwright = None

MINE, OTHER = "Alpha", "Zebra Vault"
# Words that exist only in one project. Somebody outside it must never receive them.
MARKS = {
    MINE: ("Walnut rollout", "Carve the walnut", "walnut note", "Which walnut"),
    OTHER: ("Zebra Vault", "Quokka merger", "Count the quokkas", "quokka note", "Which quokka"),
}
SESSION, FLOW = "__Host-dailies", "__Host-dailies-step"
VIEW = dict(
    title="Your shop",
    summary="Opening soon",
    items=[dict(kind="issue", id="A-1", title="Faster pages", summary="", date=None)],
)
# "viewer" is view only on the first project, "elsewhere" on the second. "mixed" is both: a member of
# the second and view only on the first.
PEOPLE = ("owner", "manager", "member", "client", "outsider", "viewer", "elsewhere", "mixed")
KEYS = ("read key", "write key", "other key", "results key")
CALLERS = ("nobody", *PEOPLE, *KEYS)


def rows(folder: Path, skip: tuple[str, ...] = ("activity",)) -> dict:
    """Read everything that is saved, apart from the log that refusals are meant to reach."""
    found = {}
    for path in sorted(folder.rglob("*.db")):
        with closing(sqlite3.connect(path)) as db:
            names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for name in names:
                if name not in skip:
                    found[path.name, name] = sorted(map(repr, db.execute(f'SELECT * FROM "{name}"')))
    return found


class Controlled(unittest.TestCase):
    """Two projects with the same issue key, one person in each role, and keys for both."""

    options: dict[str, str] = {}

    def setUp(self):
        self.server = Server(
            self, **{"limits__sign_ins": "1000", "limits__refusals": "1000"} | self.options
        )
        # A key saves its first use of each day, so no step a test takes may carry the clock past midnight.
        self.server.time = self.server.time // 86400 * 86400 + 12 * 3600
        self.folder = self.server.settings.folder
        self.access = self.server.access(self)
        self.terminal = self.access.act_as(OWNER)
        self.work = Projects(self.access, self.folder)
        self.device = Authenticator(self.server.settings.url)
        self.device.host = self.server.settings.host
        for name in (MINE, OTHER):
            self.work.add(self.terminal, name)
            _, title, task, note, question = (None, *MARKS[name]) if name == MINE else MARKS[name]
            self.call(name, "create_issue", key="A-1", title=title, tasks=[task, "Two", "Three"])
            self.work.note(self.terminal, name, "A-1", note, "first-note")
            self.call(name, "change_task", issue="A-1", task="1", action="start")
            self.call(
                name, "change_task", issue="A-1", task="1", action="wait", text=question, waiting_on="X"
            )
            self.drafted(name)
        self.draft = self.drafted(MINE)
        self.people: dict[str, Browser] = {"nobody": self.server.browser("192.0.2.99")}
        self.people["owner"] = self.enter(OWNER, 1)
        self.assertEqual(self.people["owner"].add_passkey(self.device).status_code, 200)
        places = dict(
            manager=[(MINE, Role.MANAGER)],
            member=[(MINE, Role.MEMBER)],
            client=[(MINE, Role.CLIENT)],
            outsider=[(OTHER, Role.MEMBER)],
            viewer=[(MINE, Role.VIEWER)],
            elsewhere=[(OTHER, Role.VIEWER)],
            mixed=[(OTHER, Role.MEMBER), (MINE, Role.VIEWER)],
        )
        for id, (name, held) in enumerate(places.items(), 2):
            for place, role in held:
                self.access.set_role(self.terminal, self.email(name), place, role)
            self.people[name] = self.enter(self.email(name), id)
        self.access.set_role(self.terminal, self.email("nina"), MINE, Role.MEMBER)
        arguments = dict(what="Faster pages", to=self.email("viewer"), issues=["A-1"])
        made = self.work.operate(self.terminal, MINE, "promise", arguments, operations.Sent("promised"))
        self.promise = made["promise"]
        self.secrets: dict[str, str] = {}
        self.ids: dict[str, str] = {}
        for name, maker, place, read in (
            ("read key", "member", MINE, True),
            ("write key", "member", MINE, False),
            ("other key", "outsider", OTHER, False),
            ("results key", "member", MINE, False),
        ):
            caller = self.access.act_as(self.email(maker))
            only = name == "results key"
            key, self.secrets[name] = self.access.add_key(
                caller, name, [place], read_only=read, results_only=only
            )
            self.ids[name] = key.id
            self.access.use_key(self.secrets[name])  # Its first use each day is saved.

    def call(self, project: str, tool: str, **fields) -> dict:
        return self.work.call(self.terminal, project, tool, fields)

    def drafted(self, project: str) -> str:
        goal = dict(id="goal", name=f"{MARKS[project][0]} goal", goal="Done", tasks={"A-1": [1, 2]})
        document = dict(version=1, project=project, milestones=[goal])
        return self.work.draft_plan(self.terminal, project, document)["draft"]

    @staticmethod
    def email(name: str) -> str:
        return OWNER if name == "owner" else f"{name}@example.com"

    def enter(self, email: str, id: int) -> Browser:
        browser = self.server.browser(f"192.0.2.{id}")
        reply = browser.sign_in(email, id, invite=self.server.invite(self, email))
        self.assertEqual(reply.headers["location"], "/sign-in")
        return browser

    def send(self, who: str, method: str, path: str, fields: dict):
        """Send one request as somebody. A key goes where keys belong and carries no cookie."""
        browser = self.people.get(who) or self.server.browser("192.0.2.77")
        extra = {"Authorization": f"Bearer {self.secrets[who]}"} if who in self.secrets else {}
        if method == "GET":
            return browser.request("GET", path, params=fields or None, headers=extra)
        return browser.post(path, fields, **extra)

    def asked(self, project: str = MINE) -> float:
        report = self.work.overview(self.terminal, dict(project=project))[2]
        return report["now"]["needs_you"][0]["at"]

    def clean(self, reply, *projects: str) -> None:
        for project in projects:
            for mark in MARKS[project]:
                self.assertNotIn(mark.casefold(), reply.text.casefold())


def real(method: str, path: str) -> str:
    """Fill in a route's blanks with something that exists."""
    name = "journal" if method == "GET" else "ci_result"
    return path.replace("{provider}", "github").replace("{name}", name).replace("{promise:path}", "x")


def by(owner=200, manager=200, member=200, client=403, outsider=403, nobody=401, keys=401, viewer=403):
    """Write down one answer for each caller. Keys never count on the pages' own routes.

    Being view only on a project adds nothing to these routes, so "mixed" is answered as "outsider" is.
    """
    people = dict(owner=owner, manager=manager, member=member, client=client, outsider=outsider)
    people |= dict(mixed=outsider, viewer=viewer, elsewhere=viewer)
    return dict(people, nobody=nobody) | dict.fromkeys(KEYS, keys)


ANYONE = dict.fromkeys(CALLERS, 200)
SIGNED_IN = by(client=200, outsider=200)
# Their own session, which a view-only person may also read and end.
SESSIONS = by(client=200, outsider=200, viewer=200)
TEAM, LEADS = by(), by(member=403)
OWNERS = by(manager=403, member=403)
PROJECT = dict(project=MINE)
BOGUS = dict(step="bogus", credential={}, name="x")
FULL = by(
    owner=400, manager=400, member=400, client=400, outsider=400
)  # Signed in, with a step nobody made.
# Every route, what a correct request to it holds, and the answer for each caller.
ROUTES: dict[tuple[str, str], tuple[dict, dict]] = {
    ("GET", "/api/session"): ({}, SESSIONS),
    ("GET", "/api/projects"): ({}, SIGNED_IN),
    ("GET", "/api/issue"): (PROJECT | dict(issue="A-1"), TEAM),
    ("GET", "/api/issues"): (PROJECT, TEAM),
    ("GET", "/api/plan"): (PROJECT, TEAM),
    ("GET", "/api/client"): (PROJECT, TEAM),
    ("GET", "/api/client/edit"): (PROJECT, LEADS),
    ("GET", "/api/people"): ({}, SIGNED_IN),
    ("GET", "/api/keys"): ({}, SIGNED_IN),
    ("GET", "/api/log"): ({}, OWNERS),
    ("GET", "/api/work"): (PROJECT, by(client=200)),
    ("GET", "/api/project"): (PROJECT, TEAM),
    # The list holds only what was promised to whoever asks, so anybody signed in gets one.
    ("GET", "/api/promises"): ({}, by(client=200, outsider=200, viewer=200)),
    # One promise, made on the first project to "viewer". Others on the team may read it; nobody else.
    ("GET", "/api/promise"): (
        dict(promise="p-000000000000"),
        by(client=400, outsider=400, viewer=200) | dict(elsewhere=400, mixed=400),
    ),
    ("GET", "/promises/{promise:path}"): ({}, ANYONE),
    ("GET", "/api/sign-in"): ({}, ANYONE),
    ("GET", "/api/assistant"): ({}, by(401, 401, 401, 401, 401, 401, 200, viewer=401)),
    ("GET", "/sign-in/{provider}"): (dict(state="x", code="x"), dict.fromkeys(CALLERS, 303)),
    ("POST", "/api/projects"): (dict(name="New"), OWNERS),
    ("POST", "/api/task"): (PROJECT | dict(issue="A-1", task="2", action="start"), TEAM),
    ("POST", "/api/note"): (PROJECT | dict(issue="A-1", text="Hello", id="n-2"), TEAM),
    ("POST", "/api/answer"): (PROJECT | dict(key="A-1", task=1, text="Blue"), TEAM),
    ("POST", "/api/plan/approve"): (PROJECT, LEADS),
    ("POST", "/api/client/preview"): (PROJECT | dict(view=VIEW), LEADS),
    ("POST", "/api/client/share"): (PROJECT | dict(view=VIEW, version=0), LEADS),
    ("POST", "/api/people"): (PROJECT | dict(email="new@example.com", role="member"), LEADS),
    ("POST", "/api/people/remove"): (PROJECT | dict(email="nina@example.com"), LEADS),
    ("POST", "/api/people/invite"): (dict(email="nina@example.com"), LEADS),
    ("POST", "/api/people/sign-out"): (dict(email="member@example.com"), by(manager=403)),
    ("POST", "/api/keys"): (dict(name="mine", projects=[MINE]), TEAM),
    ("POST", "/api/keys/remove"): ({}, by(manager=403)),
    ("POST", "/api/passkey/offer"): ({}, OWNERS),
    ("POST", "/api/passkey/add"): (BOGUS, FULL),
    ("POST", "/api/passkey/ask"): ({}, SIGNED_IN),
    ("POST", "/api/passkey/use"): (BOGUS, FULL),
    ("POST", "/api/sign-in"): (dict(provider="github"), ANYONE),
    ("POST", "/api/sign-out"): ({}, SESSIONS),
    ("POST", "/api/assistant"): (
        PROJECT | dict(tool="add_tasks", arguments=dict(issue="A-1", tasks=["Four"]), id="u-1"),
        by(401, 401, 401, 401, 401, 401, viewer=401)
        | {"read key": 403, "write key": 200, "other key": 403, "results key": 403},
    ),
    ("GET", "/api/v1/{name}"): (
        PROJECT,
        TEAM | {"read key": 200, "write key": 200, "other key": 403, "results key": 403},
    ),
    ("POST", "/api/v1/{name}"): (
        PROJECT | dict(arguments=dict(source_id="1:1", result="passed")),
        TEAM | {"read key": 403, "write key": 200, "other key": 403, "results key": 200},
    ),
} | {("GET", path): ({}, ANYONE) for path in FILES}
# These answer with 200 and save nothing.
READ_ONLY = {("POST", "/api/client/preview")}


class EveryRoute(Controlled):
    def setUp(self):
        super().setUp()
        self.server.time += 11 * 60  # Past the time in which a new session may add its first passkey.
        self.assertEqual(self.people["owner"].confirm(self.device).status_code, 200)
        for name in PEOPLE:
            self.assertEqual(self.people[name].get("/api/session").status_code, 200)
        self.access.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.when = self.asked()
        self.saved = self.server.home / "saved"
        shutil.copytree(self.folder, self.saved)
        self.before = rows(self.saved)

    def body(self, route: tuple[str, str]) -> dict:
        extra = {
            "/api/answer": dict(asked=self.when),
            "/api/plan/approve": dict(draft=self.draft),
            "/api/keys/remove": dict(id=self.ids["write key"]),
        }
        if route == ("GET", "/api/promise"):
            return dict(promise=self.promise)
        return ROUTES[route][0] | (extra.get(route[1], {}) if route[0] == "POST" else {})

    def fresh(self) -> Path:
        """Start each request from the same data, with nothing kept from the one before."""
        home = Path(tempfile.mkdtemp(dir=self.server.home))
        shutil.copytree(self.saved, home, dirs_exist_ok=True)
        self.server.settings = settings.load(
            self.server.home / "settings.toml",
            self.given(home),
        )
        transport = self.server.outside.transport
        self.server.site = Site(self.server.settings, clock=self.server.clock, transport=transport)
        return home

    @staticmethod
    def given(home: Path) -> dict:
        names = {"storage.folder": str(home), "limits.sign_ins": "1000", "limits.refusals": "1000"}
        return {settings.BY_NAME[name].variable: value for name, value in names.items()}

    def test_the_list_of_routes_is_complete(self):
        found = {
            (method, route.path)
            for route in self.server.site.app.routes
            for method in route.methods
            if method != "HEAD"
        }
        self.assertEqual(found, set(ROUTES))
        for route, (_, expected) in ROUTES.items():
            self.assertEqual(set(expected), set(CALLERS), route)

    def check(self, routes: list[tuple[str, str]]) -> None:
        for route in routes:
            method, path = route
            for who in CALLERS:
                with self.subTest(route=route, who=who):
                    home = self.fresh()
                    cookies = dict(self.people[who].cookies) if who in self.people else None
                    reply = self.send(who, method, real(method, path), self.body(route))
                    if cookies is not None:
                        for name, value in cookies.items():
                            self.people[who].cookies.set(name, value, domain="dailies.test", path="/")
                    self.assertEqual(reply.status_code, ROUTES[route][1][who], reply.text[:200])
                    changed = rows(home) != self.before
                    writes = method == "POST" and reply.status_code == 200 and route not in READ_ONLY
                    self.assertEqual(changed, writes, "saved something" if changed else "saved nothing")
                    if who in ("outsider", "other key", "mixed", "elsewhere"):
                        self.clean(reply, MINE)
                    elif who != "owner":
                        self.clean(reply, OTHER)
                    if who in ("nobody", "client", "results key"):
                        self.clean(reply, MINE)
                    if who == "viewer":
                        self.viewed(route, reply)
                    shutil.rmtree(home)

    def viewed(self, route: tuple[str, str], reply) -> None:
        """A viewer gets the work behind their own promise, and never what was noted or asked on it."""
        if route[1] not in ("/api/promises", "/api/promise"):
            self.clean(reply, MINE)
            return
        for mark in MARKS[MINE][2:]:
            self.assertNotIn(mark.casefold(), reply.text.casefold())

    def test_reading(self):
        self.check([route for route in ROUTES if route[0] == "GET"])

    def test_changing_work(self):
        changes = [route for route in ROUTES if route[0] == "POST"]
        self.check(changes[: len(changes) // 2])

    def test_changing_access(self):
        changes = [route for route in ROUTES if route[0] == "POST"]
        self.check(changes[len(changes) // 2 :])

    def test_every_assistant_tool_keeps_to_its_key(self):
        sent = dict(repository="github.com/acme/app", commit="a1" * 20, happened_at="2026-01-01T00:00:00Z")
        tools = {
            "find_issues": ({}, False),
            "show_issue": (dict(issue="A-1"), False),
            "create_issue": (dict(key="A-9", title="Nine"), True),
            "add_tasks": (dict(issue="A-1", tasks=["Nine"]), True),
            "change_task": (dict(issue="A-1", task="2", action="start"), True),
            "send_update": (dict(id="u", issue_key="A-1", data=dict(text="Hi")), True),
            "record_commit": (sent | dict(keys="A-1"), True),
        }
        self.assertEqual(set(tools), {*TOOLS, "record_commit"})
        for tool, (arguments, writes) in tools.items():
            for who in KEYS:
                with self.subTest(tool=tool, who=who):
                    home = self.fresh()
                    body = dict(project=MINE, tool=tool, arguments=arguments, id="one")
                    reply = self.send(who, "POST", "/api/assistant", body)
                    good = who == "write key" or (who == "read key" and not writes)
                    self.assertEqual(reply.status_code, 200 if good else 403, reply.text[:200])
                    self.assertEqual(rows(home) != self.before, good and writes)
                    if who == "other key":
                        self.clean(reply, MINE)
                    shutil.rmtree(home)

    def test_a_key_or_a_cookie_in_the_wrong_place_is_nobody(self):
        secret = self.secrets["write key"]
        for path in ("/api/session", "/api/projects", "/api/work"):
            browser = self.server.browser()
            browser.cookies.set(SESSION, secret, domain="dailies.test", path="/")
            self.assertEqual(browser.get(path).status_code, 401)
        session = self.people["owner"].cookies.get(SESSION)
        reply = self.server.browser().request(
            "GET", "/api/assistant", headers={"Authorization": f"Bearer {session}"}
        )
        self.assertEqual(reply.status_code, 401)


class Leaks(Controlled):
    def test_a_hidden_project_looks_like_one_that_does_not_exist(self):
        for route, (fields, _) in ROUTES.items():
            if fields.get("project") != MINE or route[1] == "/api/assistant":
                continue
            fields = fields | dict(asked=1.0, draft=self.draft)
            for who in ("client", "outsider", "viewer", "mixed"):
                with self.subTest(route=route, who=who):
                    real = self.send(who, *route, fields)
                    guess = self.send(who, *route, fields | dict(project="Nowhere"))
                    self.assertEqual(
                        (real.status_code, real.text.replace(MINE, "it")),
                        (guess.status_code, guess.text.replace("Nowhere", "it")),
                    )

    def test_odd_project_names_open_nothing_else(self):
        odd = ("", " ", "*", "%", "_", "../access", "a' OR '1'='1", "Alpha\x00", "x" * 5000, "null", "[]")
        for path in ("/api/work", "/api/project", "/api/issues", "/api/plan", "/api/client"):
            for name in odd:
                with self.subTest(path=path, name=name[:12]):
                    reply = self.people["outsider"].get(path, project=name)
                    self.assertLess(reply.status_code, 500)
                    self.clean(reply, MINE)
            twice = self.people["outsider"].request(
                "GET", f"{path}?project={quote(OTHER)}&project={MINE}&project={quote(OTHER)}"
            )
            self.clean(twice, MINE)
            raw = self.people["outsider"].request("GET", f"{path}?project=%ED%A0%80%FF")
            self.assertLess(raw.status_code, 500)

    def test_another_spelling_of_a_project_answers_the_same(self):
        member = self.people["member"]
        for name in ("alpha", "ALPHA"):
            with self.subTest(path="/api/project", name=name):
                self.assertIn(member.get("/api/project", project=name).status_code, (200, 403))
            with self.subTest(path="/api/work", name=name):
                reply = member.get("/api/work", project=name)
                if reply.status_code == 200:  # Saying that nothing waits would be wrong.
                    self.assertEqual(reply.json()["now"]["counts"]["needs_you"], 1)

    def test_another_spelling_gives_the_same_report(self):
        member = self.people["member"]
        for path in ("/api/work", "/api/project"):
            with self.subTest(path):
                exact = member.get(path, project=MINE).json()
                other = member.get(path, project=MINE.upper())
                self.assertEqual(other.status_code, 200, other.text)
                found = other.json()
                for name in ("project", "name", "empty", "projects"):
                    self.assertEqual(found.get(name), exact.get(name), name)

    def test_odd_filters_open_nothing_else(self):
        odd = ("", "needs", "x", "-1", "99999", "1e9", "0", "../", "\u0661", "9" * 400, "2026-13-45", "'")
        for path in ("/api/work", "/api/project"):
            for name in ("since", "who", "lanes", "state", "open", "view", "chosen", "viewer"):
                for value in odd:
                    with self.subTest(path=path, name=name, value=value[:12]):
                        reply = self.people["outsider"].get(path, **{"project": OTHER, name: value})
                        self.assertIn(reply.status_code, (200, 400, 403))
                        self.clean(reply, MINE)

    def test_search_stays_in_the_project(self):
        outsider = self.people["outsider"]
        for words in ("walnut", "Walnut rollout", "%", "_", "*", '"', "A-1", "' OR 1=1 --", "x" * 4000):
            reply = outsider.get("/api/issues", project=OTHER, query=words)
            self.assertEqual(reply.status_code, 200, words[:20])
            self.clean(reply, MINE)
        for words in ("Walnut rollout", "walnut"):
            reply = outsider.get("/api/issue", project=OTHER, issue=words)
            self.assertEqual(reply.status_code, 400)
            self.clean(reply, MINE)
        secret = {"Authorization": f"Bearer {self.secrets['other key']}"}
        body = dict(project=OTHER, tool="find_issues", arguments=dict(project=MINE), id="x")
        reply = self.server.browser().post("/api/assistant", body, **secret)
        self.assertEqual(reply.json(), dict(total=0, issues=[]))

    def test_people_with_different_rights_ask_in_turn(self):
        """The cache behind Now is shared. What it keeps for one person must not reach another."""
        both = self.both()
        for _ in range(3):
            for who, browser in (*self.people.items(), ("both", both)):
                if who in ("nobody", "owner"):
                    continue
                if who in ("viewer", "elsewhere"):
                    self.assertEqual(browser.get("/api/work").status_code, 403)
                    continue
                for query in ({}, dict(who="needs"), dict(since="7d")):
                    reply = browser.get("/api/work", **query)
                    self.assertEqual(reply.status_code, 200)
                    self.seen(who, reply)

    def both(self) -> Browser:
        for place in (MINE, OTHER):
            self.access.set_role(self.terminal, "both@example.com", place, Role.MEMBER)
        return self.enter("both@example.com", 40)

    def seen(self, who: str, reply) -> None:
        report = reply.json()
        expected = dict(
            manager=[MINE], member=[MINE], outsider=[OTHER], mixed=[OTHER], both=[MINE, OTHER], client=[]
        )
        self.assertEqual(report["projects"], expected[who])
        for place in (MINE, OTHER):
            if place not in expected[who]:
                self.clean(reply, place)
        if who != "client":
            self.assertEqual(report["viewer"], self.email(who))
            self.assertEqual(report["now"]["counts"]["needs_you"], len(expected[who]))
            self.assertEqual(report["pictures"]["projects"]["total"], len(expected[who]))

    def test_people_with_different_rights_ask_at_the_same_time(self):
        people = {name: self.people[name] for name in ("member", "outsider", "client")} | {
            "both": self.both()
        }
        failures: list[BaseException] = []
        gate = threading.Barrier(len(people) * 2)

        def run(who: str) -> None:
            browser = self.server.browser(people[who].address)
            browser.cookies = people[who].cookies
            try:
                for turn in range(15):
                    gate.wait(20)
                    query = dict(since="7d") if turn % 3 == 0 else {}
                    self.seen(who, browser.get("/api/work", **query))
            except BaseException as error:
                failures.append(error)
                gate.abort()

        threads = [threading.Thread(target=run, args=(who,)) for who in people for _ in range(2)]
        for thread in threads:
            thread.start()
        for turn in range(5):
            self.work.note(self.terminal, MINE, "A-1", f"walnut note {turn}", f"more-{turn}")
            time.sleep(0.02)
        for thread in threads:
            thread.join(60)
        self.assertEqual(failures, [])

    def test_a_tag_from_somebody_else_confirms_nothing(self):
        for path in ("/api/work", "/api/project"):
            tag = self.people["member"].get(path, project=MINE).headers["etag"]
            for who in ("outsider", "client", "manager"):
                reply = self.people[who].request(
                    "GET", path, params=PROJECT, headers={"If-None-Match": tag}
                )
                if who == "manager":
                    self.assertIn(reply.status_code, (200, 304))
                    continue
                self.assertNotEqual(reply.status_code, 304)
                self.clean(reply, MINE)

    def test_who_answered_stays_in_the_project(self):
        body = dict(project=MINE, key="A-1", task=1, asked=self.asked(), text="Only walnut note oil")
        self.assertEqual(self.people["member"].post("/api/answer", body).status_code, 200)
        again = self.people["manager"].post("/api/answer", body)
        self.assertIn("already answered", again.text)
        for place in (MINE, "Nowhere", OTHER):
            for who in ("outsider", "client"):
                reply = self.people[who].post("/api/answer", body | dict(project=place))
                self.assertGreaterEqual(reply.status_code, 400)
                self.clean(reply, MINE)
                self.assertNotIn(self.email("member"), reply.text)

    def test_a_manager_sees_only_their_own_people_and_keys(self):
        manager = self.people["manager"]
        self.access.set_role(self.terminal, self.email("member"), OTHER, Role.MEMBER)
        people = manager.get("/api/people")
        self.assertNotIn(self.email("outsider"), people.text)
        self.clean(people, OTHER)
        keys = manager.get("/api/keys")
        self.assertEqual(keys.json()["keys"], [])
        self.clean(keys, OTHER)
        reply = manager.post("/api/keys/remove", dict(id=self.ids["other key"]))
        self.assertEqual(reply.status_code, 403)

    def test_names_stop_at_the_projects_a_person_reads(self):
        add = self.access.set_role
        add(self.terminal, "nina.ray@example.com", MINE, Role.MEMBER, "Nina Ray")
        add(self.terminal, "sam.one@example.com", MINE, Role.MEMBER, "Sam Lee")
        add(self.terminal, "sam.two@example.com", MINE, Role.CLIENT, "Sam Lee")
        add(self.terminal, "otto@example.com", OTHER, Role.MEMBER, "Otto Elsewhere")
        add(self.terminal, "cora@example.com", MINE, Role.CLIENT, "Cora Client")
        manager = self.people["manager"].get("/api/work").json()["names"]
        self.assertEqual(manager["nina.ray@example.com"], "Nina Ray")
        self.assertEqual(manager["sam.one@example.com"], "Sam Lee (sam.one@example.com)")
        self.assertNotIn("otto@example.com", manager)
        self.assertNotIn(OWNER, manager)
        self.assertEqual(self.people["client"].get("/api/work").json().get("names", {}), {})
        for path, fields in (
            ("/api/issue", PROJECT | dict(issue="A-1")),
            ("/api/plan", PROJECT),
            ("/api/project", PROJECT),
        ):
            reply = self.people["member"].get(path, **fields)
            self.assertEqual(reply.json()["names"], manager, path)
            self.assertEqual(self.people["client"].get(path, **fields).status_code, 403)

    def test_an_issue_asks_only_whoever_may_answer(self):
        fields = PROJECT | dict(issue="A-1")

        def asks(who: str) -> list[int]:
            return [row["task"] for row in self.people[who].get("/api/issue", **fields).json()["asks"]]

        # Setting up left a wait that names nobody who may answer, so everyone who may is asked.
        self.assertEqual((asks("manager"), asks("member")), ([1], [1]))
        body = fields | dict(task="2", action="start")
        self.assertEqual(self.people["manager"].post("/api/task", body).status_code, 200)
        wait = body | dict(action="wait", text="Well?", waiting_on=self.email("member"))
        self.assertEqual(self.people["manager"].post("/api/task", wait).status_code, 200)
        self.assertEqual((asks("manager"), asks("member")), ([1, 2], [1, 2]))
        # A manager may answer it too, but it is marked as somebody else's.
        rows = self.people["manager"].get("/api/issue", **fields).json()["asks"]
        self.assertEqual([row.get("other", False) for row in rows], [False, True])

    def test_a_missing_issue_is_worded_for_who_asked(self):
        reply = self.people["member"].get("/api/issue", **PROJECT | dict(issue="NOPE-1"))
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(reply.json()["error"], "No issue has that name, or you can't see it.")
        with self.assertRaisesRegex(Error, "Use find_issues"):
            self.call(MINE, "show_issue", issue="NOPE-1")
        hidden = self.people["outsider"].get("/api/issue", **PROJECT | dict(issue="A-1"))
        missing = self.people["outsider"].get("/api/issue", **PROJECT | dict(issue="NOPE-1"))
        self.assertEqual((hidden.status_code, hidden.json()), (missing.status_code, missing.json()))

    def test_a_question_does_not_tell_who_owns_the_server(self):
        """The server hides from managers who is an owner. A wait must not tell them either."""
        told = {}
        for task, email in (("2", OWNER), ("3", "stranger@example.com")):
            for action, more in (("start", {}), ("wait", dict(text="Well?", waiting_on=email))):
                body = dict(project=MINE, issue="A-1", task=task, action=action)
                self.assertEqual(self.people["manager"].post("/api/task", body | more).status_code, 200)
            shown = self.people["manager"].get("/api/work").json()["now"]["needs_you"]
            told[email] = any(row["task"] == int(task) for row in shown)
        self.assertEqual(told[OWNER], told["stranger@example.com"])

    def test_answering_does_not_tell_who_owns_the_server(self):
        body = dict(project=MINE, issue="A-1", task="2", action="start")
        self.assertEqual(self.people["manager"].post("/api/task", body).status_code, 200)
        wait = body | dict(action="wait", text="Well?", waiting_on=OWNER)
        self.assertEqual(self.people["manager"].post("/api/task", wait).status_code, 200)
        theirs = self.people["owner"]
        self.server.time += 11 * 60
        self.assertEqual(theirs.confirm(self.device).status_code, 200)
        shown = theirs.get("/api/work", project=MINE).json()["now"]["needs_you"]
        [mine] = [row for row in shown if row["task"] == 2]
        self.assertFalse(mine.get("team"), "the owner sees it as their own")
        answer = dict(project=MINE, key="A-1", task=2, asked=mine["at"], text="Blue")
        self.assertEqual(self.people["member"].post("/api/answer", answer).status_code, 200)

    def test_an_owner_who_is_on_the_project_is_asked_by_name(self):
        added = dict(project=MINE, email=OWNER, role="member")
        self.assertEqual(self.people["manager"].post("/api/people", added).status_code, 200)
        body = dict(project=MINE, issue="A-1", task="2", action="start")
        self.assertEqual(self.people["manager"].post("/api/task", body).status_code, 200)
        wait = body | dict(action="wait", text="Well?", waiting_on=OWNER)
        self.assertEqual(self.people["manager"].post("/api/task", wait).status_code, 200)
        shown = self.people["manager"].get("/api/work").json()["now"]["needs_you"]
        self.assertNotIn(2, [row["task"] for row in shown])


class ClientView(Controlled):
    def share(self, version: int, title: str | None, text: str = "Faster pages") -> dict:
        body: dict = dict(project=MINE, version=version)
        if title is None:
            body["stop"] = True
        else:
            body["view"] = dict(VIEW, title=title, items=[dict(VIEW["items"][0], title=text)])
        reply = self.people["manager"].post("/api/client/share", body)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def test_a_client_gets_only_the_newest_shared_words(self):
        client = self.people["client"]
        self.assertEqual(client.get("/api/client").json(), dict(pages=[]))
        self.share(0, "First words", "Old promise")
        self.share(1, "Second words", "New promise")
        for query in (PROJECT, PROJECT | dict(version="1")):
            self.assertEqual(client.get("/api/client", **query).status_code, 403)
        for query in ({}, dict(version="1")):
            reply = client.get("/api/client", **query)
            self.assertIn("New promise", reply.text)
            self.assertNotIn("First words", reply.text)
            self.assertNotIn("Old promise", reply.text)
            for page in reply.json()["pages"]:
                self.assertEqual(set(page), {"title", "summary", "at", "items"})
                for item in page["items"]:
                    self.assertEqual(set(item), {"title", "summary", "date", "percent", "state"})
            self.clean(reply, MINE, OTHER)
            self.assertNotIn(MINE, reply.text)
            self.assertNotIn("A-1", reply.text)

    def test_nothing_is_left_after_sharing_stops(self):
        self.share(0, "First words", "Old promise")
        self.share(1, None)
        for query in ({}, dict(version="1")):
            reply = self.people["client"].get("/api/client", **query)
            self.assertNotIn("First words", reply.text)
            self.assertNotIn("Old promise", reply.text)

    def test_a_client_of_one_project_sees_no_other_view(self):
        self.share(0, "First words")
        self.access.set_role(self.terminal, "second@example.com", OTHER, Role.CLIENT)
        second = self.enter("second@example.com", 41)
        self.assertEqual(second.get("/api/client").json(), dict(pages=[]))
        self.assertEqual(second.get("/api/client", project=MINE).status_code, 403)

    def test_a_client_gets_nothing_from_the_other_pages(self):
        self.share(0, "First words")
        for path in ("/api/work", "/api/projects", "/api/people", "/api/keys", "/api/session"):
            reply = self.people["client"].get(path)
            self.clean(reply, MINE, OTHER)
            self.assertNotIn(MINE, reply.text)
            self.assertNotIn(self.email("manager"), reply.text)


class Ending(Controlled):
    """A removal, a smaller role or a restore works on the very next request."""

    def closed(self, browser: Browser) -> None:
        for method, path, fields in (
            ("GET", "/api/issues", PROJECT),
            ("GET", "/api/project", PROJECT),
            ("GET", "/api/plan", PROJECT),
            ("POST", "/api/note", PROJECT | dict(issue="A-1", text="Hi", id="late")),
            ("POST", "/api/keys", dict(name="late", projects=[MINE])),
        ):
            reply = browser.get(path, **fields) if method == "GET" else browser.post(path, fields)
            self.assertIn(reply.status_code, (401, 403), path)
            self.clean(reply, MINE)

    def key(self, name: str = "write key"):
        headers = {"Authorization": f"Bearer {self.secrets[name]}"}
        body = dict(project=MINE, tool="show_issue", arguments=dict(issue="A-1"), id="x")
        return self.server.browser("192.0.2.70").post("/api/assistant", body, **headers)

    def test_removal_stops_everything_at_once(self):
        member = self.people["member"]
        offer = member.post("/api/passkey/offer").json()
        member.add_passkey(mine := Authenticator())
        asked = member.post("/api/passkey/ask").json()
        late = self.server.invite(self, self.email("member"))
        self.assertEqual(self.key().status_code, 200)
        self.access.remove_person(self.terminal, self.email("member"))
        self.assertEqual(member.get("/api/session").status_code, 401)
        self.assertEqual(self.key().status_code, 401)
        cookies = self.people["member"].cookies
        for path, body in (
            ("/api/passkey/use", dict(step=asked["step"], credential=mine.get(asked["options"]))),
            (
                "/api/passkey/add",
                dict(step=offer["step"], name="x", credential=mine.create(offer["options"])),
            ),
        ):
            self.people["member"].cookies = cookies
            self.assertEqual(member.post(path, body).status_code, 401)
        for code in (late, ""):
            reply = self.server.browser().sign_in(self.email("member"), 3, invite=code)
            self.assertIn("refused", reply.headers["location"])
        # Somebody who comes back starts again. Nothing old works for them.
        self.access.set_role(self.terminal, self.email("member"), MINE, Role.MEMBER)
        self.assertEqual(self.key().status_code, 401)
        self.assertIn("refused", self.server.browser().sign_in(self.email("member"), 3).headers["location"])

    def test_a_sign_in_that_began_before_the_removal_fails(self):
        code = self.server.invite(self, self.email("nina"))
        browser = self.server.browser()
        self.server.outside.account = dict(id=50, emails=[(self.email("nina"), True)])
        query = browser.start(invite=code)
        self.access.remove_person(self.terminal, self.email("nina"))
        reply = browser.get("/sign-in/github", state=query["state"][0], code="code")
        self.assertIn("refused", reply.headers["location"])
        self.assertEqual(browser.get("/api/session").status_code, 401)

    def test_leaving_one_project_stops_at_once(self):
        self.access.drop_role(self.terminal, self.email("member"), MINE)
        self.closed(self.people["member"])
        self.assertEqual(self.key().status_code, 403)
        self.access.set_role(self.terminal, self.email("member"), MINE, Role.MEMBER)
        self.assertEqual(self.key().status_code, 403, "a key must not come back with the person")

    def test_an_invite_without_a_project_opens_no_project(self):
        code = self.server.invite(self, self.email("nina"))
        self.access.drop_role(self.terminal, self.email("nina"), MINE)
        browser = self.server.browser()
        browser.sign_in(self.email("nina"), 50, invite=code)
        self.closed(browser)

    def test_a_smaller_role_counts_at_once(self):
        manager = self.people["manager"]
        self.assertEqual(manager.get("/api/client/edit", project=MINE).status_code, 200)
        self.access.set_role(self.terminal, self.email("manager"), MINE, Role.MEMBER)
        for path, body in (
            ("/api/plan/approve", PROJECT | dict(draft=self.draft)),
            ("/api/people", PROJECT | dict(email="new@example.com", role="member")),
            ("/api/client/share", PROJECT | dict(view=VIEW, version=0)),
        ):
            self.assertEqual(manager.post(path, body).status_code, 403, path)
        for name in ("manager", "member"):
            self.access.set_role(self.terminal, self.email(name), MINE, Role.CLIENT)
            self.closed(self.people[name])
        self.assertEqual(self.key().status_code, 403)

    def test_a_removed_owner_keeps_nothing(self):
        self.access.add_owner(self.terminal, "second@example.com")
        second = self.enter("second@example.com", 60)
        self.assertEqual(second.add_passkey(Authenticator()).status_code, 200)
        _, secret = self.access.add_key(self.access.act_as("second@example.com"), "k", [MINE])
        self.access.remove_person(self.terminal, "second@example.com")
        self.assertEqual(second.get("/api/log").status_code, 401)
        with self.assertRaises(Refused):
            self.access.use_key(secret)

    def test_a_removed_project_is_closed_to_its_people_and_keys(self):
        self.access.remove_project(self.terminal, MINE)
        self.closed(self.people["member"])
        self.assertEqual(self.key().status_code, 403)


class Restored(Controlled):
    def setUp(self):
        self.away = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.options = dict(backups__to=str(self.away), backups__key_file="secrets/backup")
        super().setUp()
        backups.new_key(self.server.settings.backup_key)

    def test_sessions_invites_steps_and_keys_end(self):
        code = self.server.invite(self, self.email("nina"))
        member = self.people["member"]
        member.add_passkey(mine := Authenticator())
        asked = member.post("/api/passkey/ask").json()
        flow = self.server.browser()
        self.server.outside.account = dict(id=3, emails=[(self.email("member"), True)])
        query = flow.start()
        backups.Backups(self.server.settings, clock=self.server.clock).make()
        given = {
            "storage.folder": str(self.server.home / "new"),
            "backups.to": str(self.away),
            "backups.key_file": "secrets/backup",
        }
        fresh = settings.load(
            self.server.home / "settings.toml",
            {settings.BY_NAME[name].variable: value for name, value in given.items()},
        )
        backups.Backups(fresh, clock=self.server.clock).restore(None)
        self.server.settings = fresh
        self.server.site = Site(fresh, clock=self.server.clock, transport=self.server.outside.transport)
        cookies = {name: browser.cookies for name, browser in self.people.items()}
        for name in PEOPLE:
            self.assertEqual(self.people[name].get("/api/session").status_code, 401, name)
        member.cookies = cookies["member"]
        body = dict(step=asked["step"], credential=mine.get(asked["options"]))
        self.assertEqual(member.post("/api/passkey/use", body).status_code, 401)
        for name in KEYS:
            self.assertEqual(self.send(name, "GET", "/api/assistant", {}).status_code, 401, name)
        reply = self.server.browser().sign_in(self.email("nina"), 50, invite=code)
        self.assertIn("refused", reply.headers["location"])
        reply = flow.get("/sign-in/github", state=query["state"][0], code="code")
        self.assertIn("again", reply.headers["location"])
        # The owner's passkey is part of the backup and has to be used again before anything opens.
        owner = self.server.browser()
        owner.sign_in(OWNER, 1)
        self.assertEqual(owner.get("/api/log").status_code, 403)
        self.assertEqual(owner.confirm(self.device).status_code, 200)
        self.assertEqual(owner.get("/api/log").status_code, 200)

    def test_a_backup_shows_nothing_without_its_key(self):
        made = backups.Backups(self.server.settings, clock=self.server.clock).make()
        raw = b"".join(path.read_bytes() for path in self.away.rglob("*") if path.is_file())
        names = made.name + "".join(path.name for path in self.away.rglob("*"))
        words = [
            *MARKS[MINE],
            *MARKS[OTHER],
            *self.secrets.values(),
            OWNER,
            "SQLite format",
            "access.db",
            MINE,
        ]
        for word in words:
            self.assertNotIn(word.encode(), raw, word)
            self.assertNotIn(word, names)


class Entering(Controlled):
    def setUp(self):
        super().setUp()
        self.nina = self.email("nina")
        self.code = self.server.invite(self, self.nina)

    def finish(self, browser: Browser, query: dict, provider: str = "github", **more):
        return browser.get(f"/sign-in/{provider}", **dict(state=query["state"][0], code="code") | more)

    def test_an_invite_used_twice_late_or_by_somebody_else(self):
        wrong = self.server.browser().sign_in("other@example.com", 90, invite=self.code)
        self.assertIn("refused", wrong.headers["location"])
        good = self.server.browser().sign_in(self.nina, 50, invite=self.code)
        self.assertEqual(good.headers["location"], "/sign-in")
        for id in (50, 91):
            again = self.server.browser().sign_in(self.nina, id, invite=self.code)
            self.assertIn("refused", again.headers["location"])
        late = self.server.invite(self, self.nina)
        self.server.time += 3 * 86400 + 1
        reply = self.server.browser().sign_in(self.nina, 92, invite=late)
        self.assertIn("refused", reply.headers["location"])

    def test_a_newer_invite_replaces_the_older_one(self):
        newer = self.server.invite(self, self.nina)
        self.assertIn(
            "refused", self.server.browser().sign_in(self.nina, 50, invite=self.code).headers["location"]
        )
        self.assertEqual(
            self.server.browser().sign_in(self.nina, 50, invite=newer).headers["location"], "/sign-in"
        )

    def test_letter_case_does_not_matter_but_other_letters_do(self):
        reply = self.server.browser().sign_in("NINA@Example.COM", 50, invite=self.code)
        self.assertEqual(reply.headers["location"], "/sign-in")
        self.access.set_role(self.terminal, "kim@example.com", MINE, Role.MEMBER)
        code = self.server.invite(self, "kim@example.com")
        # The Kelvin sign is not a plain K, though both have the same lower case.
        reply = self.server.browser().sign_in("\u212aim@example.com", 51, invite=code)
        self.assertIn("refused", reply.headers["location"])

    def test_an_unverified_address_does_not_count(self):
        browser = self.server.browser()
        self.server.outside.account = dict(id=50, emails=[(self.nina, False), ("x@example.com", True)])
        self.assertIn("refused", self.finish(browser, browser.start(invite=self.code)).headers["location"])
        for value in (False, "true", 1, None):
            self.server.outside.claims = dict(email_verified=value)
            reply = self.server.browser().sign_in(self.nina, 50, "google", self.code)
            self.assertIn("refused", reply.headers["location"], repr(value))

    def test_a_step_cannot_be_replayed_or_finished_elsewhere(self):
        browser, other = self.server.browser(), self.server.browser()
        self.server.outside.account = dict(id=50, emails=[(self.nina, True)])
        query = browser.start(invite=self.code)
        cookies = browser.cookies
        self.assertIn("again", self.finish(other, query).headers["location"])
        other.start()
        self.assertIn("again", self.finish(other, query).headers["location"])
        self.assertEqual(other.get("/api/session").status_code, 401)
        self.assertEqual(self.finish(browser, query).headers["location"], "/sign-in")
        copy = self.server.browser()
        copy.cookies = cookies
        self.assertIn("again", self.finish(copy, query).headers["location"])

    def test_bad_answers_from_the_provider(self):
        for name, more in (
            ("state", dict(state="x")),
            ("no state", dict(state="")),
            ("code", dict(code="")),
        ):
            with self.subTest(name):
                browser = self.server.browser()
                self.assertIn("again", self.finish(browser, browser.start(), **more).headers["location"])
        browser = self.server.browser()
        browser.start("google")
        self.server.outside.nonce = "from-another-sign-in"
        query = dict(state=["x"])
        self.assertIn("again", self.finish(browser, query, "google").headers["location"])
        for claims in (dict(nonce="old"), dict(aud="other"), dict(iss="https://x.test"), dict(exp=1)):
            with self.subTest(claims):
                self.server.outside.claims = claims
                reply = self.server.browser().sign_in(self.nina, 50, "google", self.code)
                self.assertIn("again", reply.headers["location"])

    def test_a_token_signed_another_way_is_refused(self):
        outside, real = self.server.outside, jwt.encode
        now = int(self.server.time)

        def unsigned(header: dict, claims: dict, key) -> str:
            parts = (dict(alg="none", kid="one"), claims | dict(exp=now + 600))
            return ".".join(b64(json.dumps(part).encode()) for part in parts) + "."

        with unittest.mock.patch.object(jwt, "encode", unsigned):
            reply = self.server.browser().sign_in(self.nina, 50, "google", self.code)
        self.assertIn("again", reply.headers["location"])
        self.assertIs(jwt.encode, real)
        self.assertTrue(outside.sent)

    def test_people_always_land_on_the_servers_own_page(self):
        for more in (dict(next="https://evil.test"), dict(redirect_uri="//evil.test"), dict(error="x")):
            browser = self.server.browser()
            self.server.outside.account = dict(id=3, emails=[(self.email("member"), True)])
            reply = self.finish(browser, browser.start(), **more)
            self.assertIn(reply.headers["location"], ("/sign-in", "/sign-in?problem=again"))
        for path in ("//evil.test/", "/sign-in/github/", "/now/", "/%2f%2fevil.test/"):
            reply = self.server.browser().request(
                "GET", URL + path, headers={"X-Forwarded-Host": "evil.test", "Forwarded": "host=evil.test"}
            )
            place = urlsplit(reply.headers.get("location", ""))
            self.assertIn(place.netloc, ("", "dailies.test"), path)

    def test_a_cookie_set_before_signing_in_is_not_used(self):
        browser = self.server.browser()
        browser.cookies.set(SESSION, "set-before", domain="dailies.test", path="/")
        reply = browser.sign_in(self.nina, 50, invite=self.code)
        self.assertEqual(reply.headers["location"], "/sign-in")
        cookie = next(row for row in reply.headers.get_list("set-cookie") if row.startswith(SESSION + "="))
        self.assertNotIn("set-before", cookie)
        for word in ("Secure", "HttpOnly", "SameSite=lax", "Path=/"):
            self.assertIn(word.casefold(), cookie.casefold())
        self.assertNotIn("domain", cookie.casefold())


class OtherSites(Controlled):
    def test_changes_from_elsewhere_are_refused(self):
        ours = {"Origin": URL, "X-Dailies": "1", "Content-Type": "application/json"}
        wrong = [
            dict(Origin=None),
            {"X-Dailies": None},
            {"X-Dailies": "0"},
            {"Content-Type": None},
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/x-www-form-urlencoded", "X-Dailies": None},
            {"Content-Type": "multipart/form-data; boundary=x", "X-Dailies": None},
            {"Host": "evil.test"},
            {"Host": "dailies.test.evil.test"},
            {"Host": "dailies.test:444"},
            {"Host": "dailies.test."},
            {"Host": ""},
        ]
        wrong += [
            dict(Origin=value)
            for value in (
                "null",
                "https://evil.test",
                URL + ".evil.test",
                "http://dailies.test",
                URL + ":444",
                URL + "/",
                "",
            )
        ]
        owner = self.people["owner"]
        before = rows(self.folder)
        for (method, path), (fields, _) in ROUTES.items():
            if method != "POST" or path == "/api/assistant":
                continue
            for changes in wrong:
                with self.subTest(path=path, changes=changes):
                    headers = {k: v for k, v in (ours | changes).items() if v is not None}
                    reply = owner.request("POST", path, content=json.dumps(fields), headers=headers)
                    self.assertIn(reply.status_code, (400, 421))
                    self.assertNotIn("set-cookie", reply.headers)
        self.assertEqual(rows(self.folder), before)
        self.assertEqual(owner.get("/api/session").status_code, 200)

    def test_another_site_cannot_borrow_a_session_for_the_assistant_route(self):
        reply = self.people["owner"].post("/api/assistant", ROUTES["POST", "/api/assistant"][0])
        self.assertEqual(reply.status_code, 401)

    def test_no_answer_invites_another_site_to_read_it(self):
        for method, path in ROUTES:
            path = path.replace("{provider}", "github")
            for how in ("OPTIONS", method):
                headers = {"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"}
                reply = self.people["owner"].request(how, path, headers=headers)
                self.assertFalse([name for name in reply.headers if name.startswith("access-control")])
                self.assertEqual(reply.headers["cross-origin-resource-policy"], "same-origin")
                self.assertEqual(reply.headers["x-frame-options"], "DENY")
                if how == "OPTIONS":
                    self.assertEqual(reply.status_code, 404)

    def test_opening_a_link_changes_nothing(self):
        before = rows(self.folder)
        for (method, path), (fields, _) in ROUTES.items():
            if method == "POST" and ("GET", path) not in ROUTES:
                self.assertEqual(self.people["owner"].get(path, **{"project": MINE}).status_code, 404)
                self.assertTrue(fields is not None)
        self.assertEqual(rows(self.folder), before)


class OwnerPasskey(Controlled):
    def setUp(self):
        super().setUp()
        self.owner = self.people["owner"]
        self.changes = [
            (real(method, path), fields | dict(draft=self.draft, id=self.ids["write key"], asked=1.0))
            for (method, path), (fields, _) in ROUTES.items()
            if method == "POST"
            and "passkey" not in path
            and path not in ("/api/sign-in", "/api/sign-out", "/api/assistant")
        ]
        self.changes += [
            ("/api/people", dict(email="boss@example.com", owner=True)),
            ("/api/people/remove", dict(email=self.email("member"), everywhere=True)),
        ]

    def refused(self, browser: Browser) -> None:
        before = rows(self.folder)
        for path, fields in self.changes:
            with self.subTest(path):
                reply = browser.post(path, fields)
                self.assertEqual((reply.status_code, reply.json().get("passkey")), (403, True))
        self.assertEqual(rows(self.folder), before)

    def test_a_confirmation_gets_old(self):
        self.server.time += 301
        self.assertEqual(self.owner.get("/api/log").status_code, 200)
        self.refused(self.owner)
        self.assertEqual(self.owner.post("/api/passkey/offer").status_code, 403)

    def test_skipping_it_opens_nothing(self):
        unconfirmed = self.server.browser("192.0.2.66")
        unconfirmed.sign_in(OWNER, 1)
        self.refused(unconfirmed)
        for (method, path), (fields, _) in ROUTES.items():
            open_to_all = path in ("/api/session", "/api/sign-in", "/api/assistant", "/sign-in/{provider}")
            open_to_all = (
                open_to_all or path == "/promises/{promise:path}"
            )  # The page itself holds nothing.
            if method == "GET" and path not in FILES and not open_to_all:
                reply = unconfirmed.get(real(method, path), **fields)
                self.assertEqual(reply.status_code, 403, path)
                self.clean(reply, MINE, OTHER)

    def test_another_owners_answer_does_not_count(self):
        self.access.add_owner(self.terminal, "second@example.com")
        second = self.enter("second@example.com", 60)
        theirs = Authenticator()
        self.assertEqual(second.add_passkey(theirs).status_code, 200)
        self.server.time += 301
        self.assertEqual(self.owner.confirm(theirs).status_code, 403)
        asked = second.post("/api/passkey/ask").json()
        body = dict(step=asked["step"], credential=theirs.get(asked["options"]))
        self.assertEqual(self.owner.post("/api/passkey/use", body).status_code, 403)
        # Naming one's own passkey does not make another device's answer count.
        asked = self.owner.post("/api/passkey/ask").json()
        mixed = theirs.get(asked["options"]) | dict(id=b64(self.device.id), rawId=b64(self.device.id))
        reply = self.owner.post("/api/passkey/use", dict(step=asked["step"], credential=mixed))
        self.assertEqual(reply.status_code, 403)
        self.refused(self.owner)

    def test_an_old_answer_does_not_count_again(self):
        asked = self.owner.post("/api/passkey/ask").json()
        used = self.device.get(asked["options"])
        body = dict(step=asked["step"], credential=used)
        self.assertEqual(self.owner.post("/api/passkey/use", body).status_code, 200)
        self.server.time += 301
        self.assertEqual(self.owner.post("/api/passkey/use", body).status_code, 400)
        fresh = self.owner.post("/api/passkey/ask").json()
        reply = self.owner.post("/api/passkey/use", dict(step=fresh["step"], credential=used))
        self.assertEqual(reply.status_code, 403)
        late = self.owner.post("/api/passkey/ask").json()
        answer = self.device.get(late["options"])
        self.server.time += 601
        reply = self.owner.post("/api/passkey/use", dict(step=late["step"], credential=answer))
        self.assertEqual(reply.status_code, 400)
        self.refused(self.owner)

    def test_a_device_for_another_address_or_without_a_person(self):
        self.server.time += 301
        for name, value in (("url", "https://evil.test"), ("host", "evil.test"), ("verified", False)):
            with self.subTest(name):
                kept = getattr(self.device, name)
                setattr(self.device, name, value)
                self.assertEqual(self.owner.confirm(self.device).status_code, 403)
                setattr(self.device, name, kept)


class Addresses(unittest.TestCase):
    def test_only_plain_letters_are_an_address(self):
        self.assertEqual(checked_email(" Kim@Example.COM "), "kim@example.com")
        with self.assertRaises(Error):
            checked_email("\u212aim@example.com")


class Odd(Controlled):
    """Wrong shapes and sizes. They get a plain refusal, save nothing and never break the answer."""

    VALUES = (
        None, True, 0, -1, 1.5, 10**30, float("nan"), float("inf"), "", "\x00", "\ud800", "x" * 9000,
        [], [[]], {}, {"a": 1}, ["\ud800"],
    )  # fmt: skip

    def body(self, path: str) -> dict:
        return ROUTES["POST", path][0] | dict(draft=self.draft, id="zz", asked=1.0)

    def one(self, who: str, path: str, body: object) -> None:
        raised = None
        with redirect_stdout(io.StringIO()) as out:
            try:
                reply = self.send(who, "POST", path, body)
            except Exception as error:  # The app itself failed, so the server would write a traceback.
                raised = type(error).__name__
        self.assertIsNone(raised, "the answer itself broke")
        self.assertEqual(out.getvalue(), "")
        self.assertLess(reply.status_code, 500, reply.text)

    def test_wrong_types_everywhere(self):
        for (method, path), (fields, _) in ROUTES.items():
            if method != "POST" or path in ("/api/sign-out", "/api/sign-in"):
                continue
            who = "write key" if path == "/api/assistant" else "owner"
            for name in self.body(path) if path != "/api/assistant" else fields:
                for value in self.VALUES:
                    with self.subTest(path=path, name=name, value=repr(value)[:20]):
                        self.one(who, path, self.body(path) | {name: value})

    def test_wrong_types_inside(self):
        item = VIEW["items"][0]
        for name in ("kind", "id", "title", "summary", "date"):
            for value in self.VALUES:
                with self.subTest(place="client view", name=name, value=repr(value)[:20]):
                    view = dict(VIEW, items=[item | {name: value}])
                    self.one("manager", "/api/client/preview", PROJECT | dict(view=view))
        tools = dict(
            show_issue=dict(issue="A-1"),
            create_issue=dict(key="Q-1", title="Q", description="d", tasks=["a"]),
            add_tasks=dict(issue="A-1", tasks=["b"]),
            change_task=dict(issue="A-1", task="2", action="start", text="t"),
            send_update=dict(id="s", kind="note", issue_key="A-1", data=dict(text="t")),
            record_commit=dict(repository="github.com/a/b", commit="a1" * 20, happened_at="2026-01-01T00:00:00Z",
                               subject="s", branch="b", keys="A-1"),
        )  # fmt: skip
        number = 0
        for tool, good in tools.items():
            for name in good:
                for value in self.VALUES:
                    number += 1
                    with self.subTest(tool=tool, name=name, value=repr(value)[:20]):
                        body = PROJECT | dict(tool=tool, arguments=good | {name: value}, id=f"i{number}")
                        self.server.time += 1
                        self.one("write key", "/api/assistant", body)

    def test_odd_passkey_answers(self):
        owner = self.people["owner"]
        for name in ("id", "rawId", "type", "response"):
            for value in self.VALUES:
                with self.subTest(name=name, value=repr(value)[:20]):
                    asked = owner.post("/api/passkey/ask").json()
                    credential = self.device.get(asked["options"]) | {name: value}
                    self.one("owner", "/api/passkey/use", dict(step=asked["step"], credential=credential))
        for name in ("clientDataJSON", "attestationObject"):
            for value in (*self.VALUES, "AAAA", b64(b"\xa1"), b64(b"{}"), b64(b"\xff" * 300)):
                with self.subTest(name=name, value=repr(value)[:20]):
                    offer = owner.post("/api/passkey/offer").json()
                    credential = self.device.create(offer["options"])
                    credential["response"][name] = value
                    body = dict(step=offer["step"], name="x", credential=credential)
                    self.one("owner", "/api/passkey/add", body)

    def test_a_refusal_can_name_half_of_a_character(self):
        item = VIEW["items"][0] | dict(id="\ud800", title="")
        self.one("manager", "/api/client/preview", PROJECT | dict(view=dict(VIEW, items=[item])))

    def test_nested_and_broken_json(self):
        before = rows(self.folder)
        ours = {"Origin": URL, "X-Dailies": "1", "Content-Type": "application/json"}
        for raw in (
            b"[" * 60_000,
            b'{"a":' * 10_000,
            b'{"view":' + b"[" * 900 + b"]" * 900 + b"}",
            b"9" * 60_000,
            b"\xff\xfe",
            b"",
            b"null",
            b"[]",
            b'"x"',
            b"{" + b" " * 65_536 + b"}",
        ):
            with self.subTest(raw[:12]):
                began = time.monotonic()
                reply = self.people["owner"].request("POST", "/api/projects", content=raw, headers=ours)
                self.assertEqual(reply.status_code, 400)
                self.assertLess(time.monotonic() - began, 2)
        self.assertEqual(rows(self.folder), before)

    def test_awkward_text_does_not_take_long(self):
        for text in (
            "password " * 7000,
            "password" + " " * 60_000,
            "-----BEGIN " + "A " * 30_000,
            "bearer " + "\t" * 60_000,
            "https://" * 8000,
            "a/" * 30_000,
        ):
            with self.subTest(text[:12]):
                began = time.monotonic()
                self.people["member"].post("/api/note", PROJECT | dict(issue="A-1", text=text, id="long"))
                view = dict(VIEW, summary=text[:800])
                self.people["manager"].post("/api/client/preview", PROJECT | dict(view=view))
                self.people["member"].get("/api/issues", project=MINE, query=text[:8000])
                self.assertLess(time.monotonic() - began, 3)


class Counted(Controlled):
    options = dict(
        limits__sign_ins="40",
        limits__assistant_calls="10",
        limits__signs_of_life="10",
        limits__refusals="12",
    )

    def test_many_sign_in_tries(self):
        stranger = self.server.browser("203.0.113.5")
        codes = [stranger.post("/api/sign-in", dict(provider="github")).status_code for _ in range(45)]
        self.assertEqual((codes.count(200), codes[-1]), (40, 429))
        reply = stranger.get("/sign-in/github", state="x", code="x")
        self.assertIn("problem=again", reply.headers["location"])

    def test_many_answers(self):
        body = PROJECT | dict(key="A-1", task=1, asked=1.0, text="Blue")
        codes = [self.people["member"].post("/api/answer", body).status_code for _ in range(12)]
        self.assertEqual(codes[-1], 429)
        self.assertNotIn(429, codes[:9])
        self.assertNotEqual(self.people["manager"].post("/api/answer", body).status_code, 429)

    def test_many_guesses_of_project_names(self):
        outsider = self.people["outsider"]
        codes = [outsider.get("/api/issues", project=f"guess {n}").status_code for n in range(14)]
        self.assertEqual((codes[0], codes[-1]), (403, 429))

    def test_signs_of_life_and_results_never_use_up_each_others_room(self):
        def alive(path):
            arguments = dict(run="r1")
            if path == "/api/assistant":
                body = dict(project=MINE, tool="run_heartbeat", arguments=arguments, id="s")
            else:
                body = dict(project=MINE, arguments=arguments)
            return self.send("write key", "POST", path, body).status_code

        def result():
            body = dict(project=MINE, arguments=dict(source_id="1:1", result="passed"))
            return self.send("write key", "POST", "/api/v1/ci_result", body).status_code

        for path in ("/api/assistant", "/api/v1/run_heartbeat"):
            with self.subTest(path):
                self.server.time += 60
                codes = [alive(path) for _ in range(12)]
                self.assertEqual((codes[0], codes[-1]), (200, 429))
                self.assertEqual(result(), 200)
                codes = [result() for _ in range(12)]
                self.assertEqual(codes[-1], 429)
        self.server.time += 60
        for _ in range(12):
            result()
        self.assertEqual(alive("/api/assistant"), 200)
        for _ in range(12):
            alive("/api/assistant")
        self.assertEqual(alive("/api/assistant"), 429)  # Both are full, so it is not even read.

    def test_a_body_that_says_nothing_is_counted_too(self):
        codes = [self.send("write key", "POST", "/api/assistant", []).status_code for _ in range(12)]
        self.assertEqual((codes[0], codes[-1]), (400, 429))

    def test_many_calls_and_guesses_with_keys(self):
        codes = [self.send("write key", "GET", "/api/assistant", {}).status_code for _ in range(12)]
        self.assertEqual((codes[0], codes[-1]), (200, 429))
        guesser = self.server.browser("203.0.113.6")
        codes = [
            guesser.request(
                "GET", "/api/assistant", headers={"Authorization": f"Bearer dls_{n}"}
            ).status_code
            for n in range(14)
        ]
        self.assertEqual((codes[0], codes[-1]), (401, 429))


@unittest.skipIf(
    sys.version_info < (3, 15) or ssl.OPENSSL_VERSION_INFO < (3, 5),
    "the server needs Python 3.15 or later with OpenSSL 3.5 or later",
)
class Live(Controlled):
    """The same app behind its real TLS listener, on this computer only."""

    options = dict(limits__request_seconds="5", limits__connections_each="12")

    def setUp(self):
        with socket.socket() as chosen:
            chosen.bind(("127.0.0.1", 0))
            self.port = chosen.getsockname()[1]
        self.options = type(self).options | dict(
            address__url=f"https://localhost:{self.port}", address__port=str(self.port)
        )
        super().setUp()
        self.errors = io.StringIO()
        handler = logging.StreamHandler(self.errors)
        config = serve.configure(self.server.settings, self.server.clock)
        config.app = self.server.site
        logging.getLogger("uvicorn").addHandler(handler)
        self.addCleanup(logging.getLogger("uvicorn").removeHandler, handler)
        self.running = uvicorn.Server(config)
        self.running.install_signal_handlers = lambda: None
        thread = threading.Thread(target=self.running.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 20)
        self.addCleanup(setattr, self.running, "should_exit", True)
        until = time.monotonic() + 20
        while not self.running.started and time.monotonic() < until:
            time.sleep(0.02)
        self.assertTrue(self.running.started)
        self.context = ssl.create_default_context(cafile=self.folder / "self-signed.crt")

    def connect(self) -> ssl.SSLSocket:
        plain = socket.create_connection(("127.0.0.1", self.port), timeout=12)
        self.addCleanup(plain.close)
        made = self.context.wrap_socket(plain, server_hostname="localhost")
        self.addCleanup(made.close)
        return made

    def ask(self, method: str, path: str, body: bytes | None = None, **headers: str):
        host = f"localhost:{self.port}"
        cookie = f"{SESSION}={self.people['owner'].cookies.get(SESSION)}"
        ours = {"Host": host, "Origin": f"https://{host}", "X-Dailies": "1", "Cookie": cookie}
        ours |= {"Content-Type": "application/json"} | headers
        link = http.client.HTTPSConnection("localhost", self.port, context=self.context, timeout=12)
        with closing(link):
            link.request(method, path, body, ours)
            reply = link.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read()


class Listening(Live):
    def test_a_body_that_is_too_large(self):
        status, _, text = self.ask("POST", "/api/projects", b'{"name":"' + b"x" * 70_000 + b'"}')
        self.assertEqual((status, b"64 KB" in text), (400, True))
        self.assertEqual(self.ask("GET", "/api/session")[0], 200)

    def test_a_slow_request_is_cut_off(self):
        made, began = self.connect(), time.monotonic()
        made.sendall(b"POST /api/projects HTTP/1.1\r\nHost: localhost\r\nContent-Length: 50\r\n\r\n")
        with contextlib.suppress(OSError):
            for _ in range(20):
                made.sendall(b"a")
                time.sleep(0.5)
        self.assertLess(time.monotonic() - began, 9)

    def test_many_connections_from_one_address(self):
        held, refused = [], 0
        for _ in range(16):
            try:
                made = self.connect()
                made.sendall(f"GET /sign-in HTTP/1.1\r\nHost: localhost:{self.port}\r\n\r\n".encode())
                refused += not made.recv(1000)
                held.append(made)
            except OSError:
                refused += 1
        self.assertEqual(refused, 4)

    def test_requests_that_two_programs_could_read_differently(self):
        host = f"Host: localhost:{self.port}\r\n"
        for name, head in (
            ("two hosts", f"GET /now HTTP/1.1\r\n{host}Host: evil.test\r\n\r\n"),
            ("no host", "GET /now HTTP/1.1\r\n\r\n"),
            (
                "two lengths",
                f"POST /api/note HTTP/1.1\r\n{host}Content-Length: 1\r\nContent-Length: 2\r\n\r\nab",
            ),
            ("another address", "GET https://evil.test/now HTTP/1.1\r\nHost: evil.test\r\n\r\n"),
        ):
            with self.subTest(name):
                made = self.connect()
                made.sendall(head.encode())
                self.assertRegex(made.recv(4000).split(b"\r\n")[0], rb"HTTP/1.1 4\d\d")

    def test_odd_letters_do_not_break_the_answer(self):
        """JSON allows half of a character pair, which cannot be written back as UTF-8."""
        for path, body in (
            ("/api/client/preview", PROJECT | dict(view=dict(VIEW, items=[VIEW["items"][0] | dict(id="\ud800", title="")]))),
            ("/api/projects", dict(name="\ud800")),
            ("/api/issue", None),
        ):  # fmt: skip
            with self.subTest(path):
                status, headers, text = (
                    self.ask("POST", path, json.dumps(body).encode())
                    if body
                    else self.ask("GET", f"{path}?project={MINE}&issue=%ED%A0%80")
                )
                self.assertLess(status, 500, text)
                self.assertIn("content-security-policy", {name.lower() for name in headers})
        self.assertNotIn("Traceback", self.errors.getvalue())


class Crowded(Live):
    options = dict(limits__connections="10")

    def test_more_connections_than_the_server_takes(self):
        for _ in range(10):
            self.connect()
        self.assertEqual(self.ask("GET", "/sign-in")[0], 503)


class Secrets(Live):
    def test_secrets_stay_out_of_every_record(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = self.server.invite(self, self.email("nina"))
            nina = self.server.browser()
            self.server.outside.account = dict(id=50, emails=[(self.email("nina"), True)])
            query = nina.start(invite=code)
            step = nina.cookies.get(FLOW)
            nina.get("/sign-in/github", state=query["state"][0], code="one-time-code-77")
            session = nina.cookies.get(SESSION)
            self.server.outside.fail = True
            failed = self.server.browser()
            query = failed.start()
            failed.get("/sign-in/github", state=query["state"][0], code="one-time-code-78")
            made = (
                self.people["owner"].post("/api/keys", dict(name="mine", projects=[MINE])).json()["secret"]
            )
            asked = self.people["owner"].post("/api/passkey/ask").json()
            self.ask("GET", f"/api/issues?project={made}")
            self.ask("GET", "/api/assistant", Authorization="Bearer dls_wrong-key-79")
            self.ask("GET", f"/sign-in/github?code=one-time-code-80&state={step}")
            self.ask("GET", "/nothing?secret=one-time-code-81")
        hidden = {
            "invite": code, "step": step, "session": session, "key": made, "passkey step": asked["step"],
            "google secret": "google-secret", "github secret": "github-secret", "provider error": "secret-code",
            "code": "one-time-code", "wrong key": "dls_wrong-key",
        }  # fmt: skip
        self.assertTrue(all(hidden.values()))
        exported = "\n".join(repr(entry) for entry in self.access.export_log(self.terminal))
        log = self.people["owner"].get("/api/log").text
        pages = b"".join(self.server.site.pages.values()).decode("utf-8", "replace")
        disk = b"".join(path.read_bytes() for path in self.folder.rglob("*.db*"))
        for name, value in hidden.items():
            with self.subTest(name):
                self.assertNotIn(value, out.getvalue() + self.errors.getvalue())
                self.assertNotIn(value, exported)
                self.assertNotIn(value, log)
                self.assertNotIn(value, pages)
                self.assertNotIn(value.encode(), disk)
        for mark in (*MARKS[MINE], *MARKS[OTHER][1:]):
            self.assertNotIn(mark, exported)

    def test_a_failure_shows_no_details(self):
        for path in self.folder.glob("projects/*.db"):
            path.write_bytes(b"walnut note " * 500)
        out = io.StringIO()
        with redirect_stdout(out):
            for path in ("/api/issues", "/api/project", "/api/plan", "/api/work"):
                reply = self.people["member"].get(path, project=MINE)
                self.assertNotIn(str(self.folder), reply.text)
                self.assertNotIn("sqlite", reply.text.casefold())
                self.clean(reply, MINE)
        self.assertNotIn(str(self.folder), out.getvalue())
        self.assertNotIn("walnut", out.getvalue())


MARKUP = (
    '<img src=x data-marker onerror="window.ran=1">',
    '"><script data-marker>window.ran=1</script>',
    "' data-marker onmouseover='window.ran=1' x='",
    "</title><svg data-marker onload=window.ran=1>",
)
LINKS = (
    "javascript:window.ran=1",
    "JaVaScRiPt:window.ran=1//",
    "data:text/html,<script>ran=1</script>",
    "vbscript:ran",
)


class Drawn(Live):
    """Other people's words in a real browser, with the content policy and again without its help."""

    options = Live.options | dict(limits__connections_each="100")

    def setUp(self):
        if sync_playwright is None:
            self.skipTest("needs Playwright with Chromium")
        super().setUp()
        self.place = MARKUP[0][:60]
        self.access.add_project(self.terminal, "Plain", prepare=lambda project: None)
        self.work.add(self.terminal, self.place)
        for name in ("manager", "member"):
            role = Role(name)
            self.access.set_role(self.terminal, self.email(name), self.place, role, MARKUP[1][:90])
        self.access.set_role(self.terminal, "odd@example.com", self.place, Role.MEMBER, MARKUP[0][:90])
        self.access.set_role(self.terminal, self.email("client"), self.place, Role.CLIENT)
        self.fill()
        self.browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(self.browser.close)

    def fill(self) -> None:
        member = self.access.act_as(self.email("member"))
        place = self.place
        for number, text in enumerate((*MARKUP, *LINKS), 1):
            key = f"{text[:40]}-{number}" if number < 3 else f"H-{number}"
            fields = dict(key=key, title=text, description=text, tasks=[f"{text} {n}" for n in range(3)])
            self.work.call(member, place, "create_issue", fields)
            self.work.note(member, place, key, text, f"note-{number}")
            for task, action, more in (
                ("1", "done", {}),
                ("2", "start", {}),
                ("2", "wait", dict(text=f"{text}?", waiting_on=text)),
                ("3", "start", {}),
            ):
                body = dict(issue=key, task=task, action=action) | more
                self.work.call(member, place, "change_task", body)
            sent = dict(repository="github.com/acme/app", commit=f"{number:x}a" * 20, subject=text)
            sent |= dict(happened_at="2026-01-01T00:00:00Z", keys="H-3 H-4", branch="x")
            self.work.send(member, place, "record_commit", sent, f"c-{number}")
        for name in (*MARKUP, *LINKS):
            self.access.add_key(member, name[:90], [place])
        path = self.work._path(self.access.permit(self.terminal, "read", place))
        store = Store(path)
        self.linked = []
        with closing(store.db):
            for link in LINKS:
                for action, fields in (
                    ("link", dict(refs=[link])),
                    ("link", dict(refs=[link], label="Open me")),
                    ("pr", dict(ref=link, status="merged", title=MARKUP[0])),
                ):
                    with contextlib.suppress(Error, KeyError, TypeError, ValueError):
                        store.write("H-5", action, "someone", **fields)
                        self.linked.append((action, link))
        goal = dict(id="goal", name=MARKUP[0], goal=MARKUP[1], tasks={"H-3": [1, 2]})
        document = dict(version=1, project=place, milestones=[goal])
        draft = self.work.draft_plan(member, place, document)["draft"]
        self.work.approve_plan(self.access.act_as(self.email("manager")), place, draft)
        again = self.work.plan(member, place, "export")
        again["milestones"] = [
            goal | dict(name=MARKUP[3], id="next"),
            goal | dict(name=MARKUP[2], tasks={"H-4": [1]}),
        ]
        self.work.draft_plan(member, place, again)
        item = dict(
            kind="milestone",
            id="goal",
            title="<b data-marker>Shop<b>",
            summary="<i data-marker>",
            date=None,
        )
        view = dict(title="<u data-marker>Shop", summary="<img data-marker src=x>", items=[item])
        self.work.client_share(self.access.act_as(self.email("manager")), place, view, 0)

    def look(self, page) -> dict:
        found = page.evaluate(
            """() => ({ran: window.ran ?? null,
            marks: document.querySelectorAll("[data-marker]").length,
            text: document.body.innerText.length, shown: document.body.innerText.includes("data-marker"),
            links: [...document.querySelectorAll("a[href], area[href]")].map((a) => a.protocol)})"""
        )
        self.assertEqual((found["ran"], found["marks"]), (None, 0))
        self.assertLessEqual(set(found["links"]), {"https:", "http:"})
        self.assertGreater(found["text"], 20)
        return found

    def visit(self, who: str, addresses: list[str], *, policy: bool) -> None:
        root = self.server.settings.url
        context = self.browser.new_context(ignore_https_errors=True, bypass_csp=not policy)
        secret = self.people[who].cookies.get(SESSION)
        context.add_cookies(
            [dict(name=SESSION, value=secret, url=root, secure=True, httpOnly=True, sameSite="Lax")]
        )
        page = context.new_page()
        dialogs: list[str] = []
        page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.dismiss()))
        for address in addresses:
            with self.subTest(who=who, address=address[:60], policy=policy):
                page.goto("about:blank")
                page.goto(root + address)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(150)
                for button in page.locator("button[aria-expanded=false], button[data-words]").all()[:10]:
                    with contextlib.suppress(PageError):
                        button.click(timeout=300)
                found = self.look(page)
                for button in page.locator("button[data-ask]").all()[:3]:
                    with contextlib.suppress(PageError):
                        button.click(timeout=300)
                        self.look(page)
                        page.keyboard.press("Escape")
                self.drawn[address] = self.drawn.get(address, False) or found["shown"]
        self.assertEqual(dialogs, [])
        context.close()

    def test_the_content_policy_is_not_the_only_protection(self):
        self.pages(policy=False)

    def test_nobodys_words_become_part_of_a_page(self):
        self.pages(policy=True)

    def pages(self, *, policy: bool) -> None:
        self.drawn: dict[str, bool] = {}
        place, odd = quote(self.place), quote(MARKUP[0])
        issues = [f"/#view=work&project={place}&issue=H-{number}" for number in (3, 5)]
        issues.append(f"/#view=work&project={place}&issue={quote(MARKUP[0][:40] + '-1')}")
        shared = ["/now", f"/now#project={place}", f"/project#project={place}", "/#view=portfolio"]
        shared += [f"/#view=portfolio&project={place}", f"/#view=work&project={place}", *issues]
        shared += ["/#view=more", "/#view=people", f"/#view=client&project={place}"]
        shared += [f"/#view=work&project={odd}", f"/project#project={odd}", f"/#view={odd}"]
        shared += [f"/sign-in?problem={odd}", f"/#view=share&project={place}"]
        self.visit("manager", shared, policy=policy)
        self.visit(
            "owner", ["/#view=activity", "/#view=activity&refused=1", "/#view=people"], policy=policy
        )
        self.visit("client", ["/#view=client", "/"], policy=policy)
        # The words did reach these pages, so the check looked at something.
        for address in (
            "/now",
            "/#view=more",
            "/#view=people",
            "/#view=client",
            "/#view=activity",
            issues[0],
        ):
            self.assertTrue(self.drawn[address], address)


if __name__ == "__main__":
    unittest.main()
