"""The server's web pages and their requests. Rules live in Access, SignIn and Projects, never here."""

import json
import re
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from ..mcp import UnknownIssue
from ..tracker import Error, require
from . import operations, sqlite_promises, stamps
from .access import BAD_KEY, Access, Caller, NeedsPasskey, Refused, SignedOut, key_digest
from .activity import WORDS
from .passkeys import Passkeys
from .providers import Providers
from .roles import Action, Role
from .settings import Settings
from .sign_in import SignIn
from .sqlite_projects import Caches, Projects, sent_from
from .sqlite_store import SqliteStore
from .store import StoreError
from .wire import group

SESSION, FLOW = "__Host-dailies", "__Host-dailies-step"
STATIC = Path(__file__).parent.parent / "static"
FILES = {
    "/": ("server.html", "text/html"),
    "/project": ("project.html", "text/html"),
    "/now": ("now.html", "text/html"),
    "/promises": ("promises.html", "text/html"),
    "/promises.js": ("promises.js", "text/javascript"),
    "/promises.css": ("promises.css", "text/css"),
    "/sign-in": ("sign-in.html", "text/html"),
    "/invite": ("sign-in.html", "text/html"),
    "/server.js": ("server.js", "text/javascript"),
    "/server.css": ("server.css", "text/css"),
    "/sign-in.js": ("sign-in.js", "text/javascript"),
    "/start.js": ("start.js", "text/javascript"),
    "/shared.css": ("shared.css", "text/css"),
    "/shared.js": ("shared.js", "text/javascript"),
    "/now.css": ("now.css", "text/css"),
    "/now.js": ("now.js", "text/javascript"),
    "/pictures.css": ("pictures.css", "text/css"),
    "/pictures.js": ("pictures.js", "text/javascript"),
    "/split.css": ("split.css", "text/css"),
    "/split.js": ("split.js", "text/javascript"),
    "/schibsted-grotesk.woff2": ("schibsted-grotesk.woff2", "font/woff2"),
}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


# All that somebody who is view only everywhere may ask for, besides signing in and the pages' files.
VIEWER_ROUTES = frozenset(
    {"/api/session", "/api/sign-in", "/api/sign-out", "/api/promises", "/api/promise"}
)

NO_KEY, NO_ASSISTANTS, UNKNOWN_KEY = "no key", "assistant keys are off", "unknown key"


class BadKey(Refused):
    """This key does not work, or no longer does. The computer keeps its unsent changes."""


REMEMBERED = 10_000  # Addresses to count at once.
NOTES = 60  # Refused requests to record each minute from people nobody recognized.


class Busy(Error):
    """Too many tries from one address."""


class Elsewhere(Error):
    """A change that this server's own pages did not send."""


@dataclass
class Limit:
    """Allow a number of tries for each address and minute. Memory stays small however many ask."""

    most: int
    clock: Callable[[], float] = time.time
    minute: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _count(self, address: str) -> int:
        minute = int(self.clock() // 60)
        if minute != self.minute:
            self.minute, self.counts = minute, {}
        return self.counts.get(address, 0)

    def check(self, address: str) -> None:
        with self.lock:
            if self._count(address) >= self.most:
                raise Busy("Too many tries. Wait a minute.")

    def full(self, address: str) -> bool:
        with self.lock:
            return self._count(address) >= self.most

    def add(self, address: str) -> None:
        with self.lock:
            count = self._count(address) + 1
            if count == 1 and len(self.counts) >= REMEMBERED:
                # Forget the oldest. Refusing everyone instead would let one network lock people out.
                del self.counts[next(iter(self.counts))]
            self.counts[address] = count


@dataclass
class Desk:
    """Everything one request needs, over its own database connection."""

    access: Access
    sign_in: SignIn
    projects: Projects
    passkeys: Passkeys
    providers: Providers
    settings: Settings
    caller: Caller | None = None

    def me(self) -> Caller:
        if self.caller is None:
            raise SignedOut("Sign in first.", "not signed in")
        return self.caller


def said(error: Exception) -> str:
    """Return an error's words as text that can be sent. They can quote half of a character pair."""
    return str(error).encode("utf-8", "replace").decode()


def text(body: dict, name: str, default: str | None = None) -> str:
    found = body.get(name, default)
    require(isinstance(found, str), f"Send {name} as text.")
    return found


# Requests. Each takes the desk and the checked JSON body or query.


def session_state(desk: Desk, body: dict) -> dict:
    me = desk.me()
    return dict(desk.passkeys.state(me), view_only=desk.access.view_only(me))


def list_projects(desk: Desk, body: dict) -> dict:
    """List the projects this person can read. A client gets no project names, only that a view exists."""
    rights = desk.access.rights(desk.me())
    rows = [dict(name=project.name, can=sorted(can)) for project, can in rights if Action.READ in can]
    return dict(projects=rows, client=len(rows) < len(rights))


def add_project(desk: Desk, body: dict) -> dict:
    return dict(name=desk.projects.add(desk.me(), text(body, "name")).name)


def show_issue(desk: Desk, body: dict) -> dict:
    offset = text(body, "offset", "0")
    require(offset.isdecimal() and len(offset) < 7, "Use a number for offset.")
    fields = dict(issue=text(body, "issue"), task_offset=int(offset))
    me, project = desk.me(), text(body, "project")
    try:
        found = desk.projects.call(me, project, "show_issue", fields)
    except UnknownIssue:
        raise Error("No issue has that name, or you can't see it.") from None
    asks = desk.projects.asks(me, project, fields["issue"])
    return dict(found, asks=asks, viewer=desk.access.describe(me)[0].email, names=desk.access.names(me))


def find_issues(desk: Desk, body: dict) -> dict:
    offset = text(body, "offset", "0")
    require(offset.isdecimal() and len(offset) < 7, "Use a number for offset.")
    fields: dict = dict(offset=int(offset))
    if words := text(body, "query", "").strip():
        fields["query"] = words
    if status := text(body, "status", ""):
        fields["status"] = status
    return desk.projects.call(desk.me(), text(body, "project"), "find_issues", fields)


def change_task(desk: Desk, body: dict) -> dict:
    fields = {name: text(body, name) for name in ("issue", "task", "action")}
    fields |= {name: text(body, name) for name in ("text", "waiting_on") if body.get(name)}
    return desk.projects.call(desk.me(), text(body, "project"), "change_task", fields)


def add_answer(desk: Desk, body: dict) -> dict:
    """Answer what needs somebody. Only a signed-in person reaches this, never an assistant key."""
    task, asked = body.get("task"), body.get("asked")
    require(
        type(task) is int and task > 0 and type(asked) in (int, float),
        "Send the task and when it was asked.",
    )
    desk.projects.answer(
        desk.me(), text(body, "project"), text(body, "key"), task, asked, text(body, "text")
    )
    return dict(answered=True)


def add_note(desk: Desk, body: dict) -> dict:
    return desk.projects.note(desk.me(), *(text(body, name) for name in ("project", "issue", "text", "id")))


def show_plan(desk: Desk, body: dict) -> dict:
    me, project = desk.me(), text(body, "project")
    history = desk.projects.plan(me, project, "history")["history"]
    result = dict(history=history[:20], current=None, draft=None, names=desk.access.names(me))
    if any(row["approved"] for row in history):
        result["current"] = desk.projects.plan(me, project)
    if history and history[0]["approved"] is None:
        result["draft"] = desk.projects.plan(me, project, "diff")
    return result


def approve_plan(desk: Desk, body: dict) -> dict:
    return desk.projects.approve_plan(desk.me(), text(body, "project"), text(body, "draft"))


def show_client_page(desk: Desk, body: dict) -> dict:
    """Show one project's client view, or a client everything that is shared with them."""
    me = desk.me()
    if "project" in body:
        # Naming a project is for those who may read it. A client's own page needs no name.
        name = text(body, "project")
        desk.access.permit(me, Action.READ, name)
        return dict(pages=[desk.projects.client_page(me, name)])
    names = [project.name for project, can in desk.access.rights(me) if can == {Action.CLIENT_VIEW}]
    return dict(pages=[page for name in names if (page := desk.projects.client_page(me, name))])


def edit_client_view(desk: Desk, body: dict) -> dict:
    return desk.projects.client_choices(desk.me(), text(body, "project"))


def client_document(body: dict) -> dict:
    require(isinstance(body.get("view"), dict), "Send the client view as an object.")
    return body["view"]


def preview_client_view(desk: Desk, body: dict) -> dict:
    return dict(page=desk.projects.client_preview(desk.me(), text(body, "project"), client_document(body)))


def share_client_view(desk: Desk, body: dict) -> dict:
    require(type(body.get("version")) is int, "Send the version you opened.")
    document = None if body.get("stop") is True else client_document(body)
    return desk.projects.client_share(desk.me(), text(body, "project"), document, body["version"])


PROMISES = 6  # On one page. Each is shown with where it stands, which is what keeps the page small.


ADDRESS = re.compile(r"""[^\s@<>()\[\]"',;:]+@[^\s@<>()\[\]"',;:]+\.[\w-]+""")
UNNAMED = "a team member"


def _shown(value: object, names: dict[str, str]) -> object:
    """Put a person's display name wherever an answer holds an address. None goes to these pages."""
    if isinstance(value, dict):
        return {key: _shown(found, names) for key, found in value.items()}
    if isinstance(value, list):
        return [_shown(found, names) for found in value]
    if not isinstance(value, str):
        return value

    def name(found: re.Match) -> str:
        # A name two people share comes with an address in it, which goes too.
        return ADDRESS.sub("", names.get(found[0].casefold(), "")).replace("()", "").strip() or UNNAMED

    return ADDRESS.sub(name, value)


def _promise_reader(desk: Desk) -> tuple[list[str], dict]:
    """Return the projects to look for promises on, and who the promise pages are for."""
    me = desk.me()
    rights = desk.access.rights(me)
    person = desk.access.describe(me)[0]
    about = dict(
        viewer=_shown(person.name, {}),
        # Only a team member has somewhere else to go from these pages.
        team=any(Action.CHANGE in can for _, can in rights),
    )
    readable = [project for project, can in rights if Action.READ in can] + desk.access.viewing(me)
    return list(dict.fromkeys(project.name for project in readable)), about


def _urgency(found: tuple[str, dict]) -> tuple:
    """Put what is late or due next first, then what has no date, then what is over."""
    row = found[1]
    today = time.strftime("%Y-%m-%d", time.gmtime())
    finished = row["date"] is not None and row["date"] < today and not row["late"]
    return row["withdrawn"], finished, row["date"] or "9999"


def list_promises(desk: Desk, body: dict) -> dict:
    """List what was promised to the signed-in person on every project, a page at a time."""
    page = text(body, "page", "0")
    require(page.isdecimal() and len(page) < 5, "Use a number for page.")
    start = int(page) * PROMISES
    projects, about = _promise_reader(desk)
    me, rows = desk.me(), []
    for name in projects:
        after = 0
        while after is not None:
            found = desk.projects.promises(me, name, mine="to me", after=after, limit=200)
            rows += [(name, row) for row in found["promises"]]
            after = found["next"]
    rows.sort(key=_urgency)
    shown = [desk.projects.show_promise(me, name, row["promise"]) for name, row in rows[start:][:PROMISES]]
    shown = _shown(shown, desk.access.names(me))
    return dict(about, promises=shown, next=int(page) + 1 if len(rows) > start + PROMISES else None)


def one_promise(desk: Desk, body: dict) -> dict:
    """Answer where one promise stands. Its address does not name the project, so look through them."""
    uid = text(body, "promise")
    projects, about = _promise_reader(desk)
    for name in projects:
        try:
            found = desk.projects.show_promise(desk.me(), name, uid)
            return dict(_shown(found, desk.access.names(desk.me())), **about)
        except Error as error:
            if str(error) != sqlite_promises.UNKNOWN:
                raise
    raise Error(sqlite_promises.UNKNOWN)


def list_people(desk: Desk, body: dict) -> dict:
    rows = desk.access.people(desk.me())  # Empty for anyone who manages no project.
    return dict(
        people=[
            dict(
                email=row.person.email,
                name=row.person.name,
                owner=row.person.owner,
                project=row.project.name if row.project else None,
                role=row.role,
            )
            for row in rows
        ]
    )


def set_person(desk: Desk, body: dict) -> dict:
    email, name = text(body, "email"), text(body, "name", "")
    if body.get("owner") is True:
        desk.access.add_owner(desk.me(), email, name)
        # An owner needs a passkey, and only an invite lets somebody make their first one.
        return dict(changed=True, link=invite_link(desk.settings, desk.sign_in.invite(desk.me(), email)))
    role = text(body, "role")
    require(role in list(Role), "Choose client, member, manager or viewer.")
    return dict(changed=desk.access.set_role(desk.me(), email, text(body, "project"), Role(role), name))


def remove_person(desk: Desk, body: dict) -> dict:
    if body.get("everywhere") is True:
        desk.access.remove_person(desk.me(), text(body, "email"))
    else:
        desk.access.drop_role(desk.me(), text(body, "email"), text(body, "project"))
    return dict(removed=True)


def invite_person(desk: Desk, body: dict) -> dict:
    code = desk.sign_in.invite(desk.me(), text(body, "email"))
    return dict(link=invite_link(desk.settings, code))


def sign_out_person(desk: Desk, body: dict) -> dict:
    desk.access.sign_out(desk.me(), text(body, "email"))
    return dict(signed_out=text(body, "email"))


def invite_link(settings: Settings, code: str) -> str:
    # The part after # is never sent to a server, so the code stays out of logs along the way.
    return f"{settings.url}/invite#{code}"


def list_keys(desk: Desk, body: dict) -> dict:
    me = desk.me()
    names = {project.id: project.name for project, can in desk.access.rights(me) if Action.READ in can}
    return dict(
        now=desk.access.now(),
        keys=[
            dict(
                id=key.id,
                name=key.name,
                projects=sorted(names[id] for id in key.projects if id in names),
                read_only=key.read_only,
                scope=key.scope,
                expires=key.expires,
                last_used=key.last_used,
                mine=key.person == me.person,
            )
            for key in desk.access.keys(me)
        ],
    )


def add_key(desk: Desk, body: dict) -> dict:
    require(desk.settings["features.assistants"], "Assistant keys are turned off on this server.")
    projects, days = body.get("projects"), body.get("days")
    require(isinstance(projects, list) and all(isinstance(p, str) for p in projects), "Choose projects.")
    require(days is None or type(days) is int, "Send days as a number.")
    key, secret = desk.access.add_key(
        desk.me(), text(body, "name"), projects, days=days, read_only=body.get("read_only") is True
    )
    return dict(id=key.id, secret=secret, expires=key.expires)


def remove_key(desk: Desk, body: dict) -> dict:
    return dict(removed=desk.access.remove_key(desk.me(), text(body, "id")).id)


def show_log(desk: Desk, body: dict) -> dict:
    before = text(body, "before", "0")
    require(before.isdecimal() and len(before) < 16, "Use a number for before.")
    entries, names = desk.access.log(
        desk.me(), 200, refused=body.get("refused") == "1", before=int(before) or None
    )
    return dict(
        entries=[asdict(entry) for entry in entries[::-1]],
        names=names,
        people=desk.access.names(desk.me()),
        words=WORDS,
    )


def offer_passkey(desk: Desk, body: dict) -> dict:
    return desk.passkeys.offer(desk.me())


def save_passkey(desk: Desk, body: dict) -> dict:
    require(isinstance(body.get("credential"), dict), "Send the new passkey.")
    desk.passkeys.add(desk.me(), text(body, "step"), body["credential"], text(body, "name"))
    return dict(saved=True)


def ask_passkey(desk: Desk, body: dict) -> dict:
    return desk.passkeys.ask(desk.me())


def use_passkey(desk: Desk, body: dict) -> dict:
    require(isinstance(body.get("credential"), dict), "Send the passkey's answer.")
    desk.passkeys.confirm(desk.me(), text(body, "step"), body["credential"])
    return dict(confirmed=True)


def assistant_projects(desk: Desk) -> dict:
    rights = desk.access.rights(desk.me())
    return dict(
        projects=[
            dict(id=project.id, name=project.name, can=sorted(can))
            for project, can in rights
            if Action.READ in can
        ]
    )


def assistant_send(desk: Desk, body: dict) -> dict:
    require(isinstance(body.get("arguments"), dict), "Send an object in arguments.")
    tool, project = text(body, "tool"), text(body, "project")
    if tool in operations.BY_NAME:
        return desk.projects.operate(desk.me(), project, tool, body["arguments"], sent(desk, body))
    # The Git hook and dailies link send these. They are not operations a person or assistant asks for.
    return desk.projects.send(
        sent_from(desk.me(), body.get("from")),
        project,
        tool,
        body["arguments"],
        text(body, "id"),
        days=desk.settings["limits.receipt_days"],
        age=body.get("age", stamps.NOT_SAID),
    )


def sent(desk: Desk, body: dict) -> operations.Sent:
    age = body.get("age", stamps.NOT_SAID)
    return operations.Sent(
        text(body, "id", ""), age, desk.settings["limits.receipt_days"], body.get("from")
    )


def operation_named(request: Request) -> operations.Operation:
    found = operations.BY_NAME.get(request.path_params["name"])
    require(found, "Unknown operation.")
    return found


def asked(operation: operations.Operation, query: dict) -> dict:
    """Turn the words of an address into the arguments of a read."""
    arguments = {}
    for name, value in query.items():
        if name == "project":
            continue
        kind = operation.inputs.fields.get(name, {}).get("type")
        if kind == "integer":
            require(value.isdecimal() and len(value) < 16, f"Use a number for {name}.")
            value = int(value)
        elif kind == "boolean":
            require(value in ("true", "false"), f"Use true or false for {name}.")
            value = value == "true"
        arguments[name] = value
    return arguments


READS = {
    "/api/session": session_state,
    "/api/projects": list_projects,
    "/api/promises": list_promises,
    "/api/promise": one_promise,
    "/api/issue": show_issue,
    "/api/issues": find_issues,
    "/api/plan": show_plan,
    "/api/client": show_client_page,
    "/api/client/edit": edit_client_view,
    "/api/people": list_people,
    "/api/keys": list_keys,
    "/api/log": show_log,
}
CHANGES = {
    "/api/projects": add_project,
    "/api/task": change_task,
    "/api/note": add_note,
    "/api/answer": add_answer,
    "/api/plan/approve": approve_plan,
    "/api/client/preview": preview_client_view,
    "/api/client/share": share_client_view,
    "/api/people": set_person,
    "/api/people/remove": remove_person,
    "/api/people/invite": invite_person,
    "/api/people/sign-out": sign_out_person,
    "/api/keys": add_key,
    "/api/keys/remove": remove_key,
    "/api/passkey/offer": offer_passkey,
    "/api/passkey/add": save_passkey,
    "/api/passkey/ask": ask_passkey,
    "/api/passkey/use": use_passkey,
}


def client_address(request: Request) -> str:
    return group(request.client.host if request.client else "")


class Site:
    def __init__(self, settings: Settings, *, clock: Callable[[], float] = time.time, transport=None):
        self.settings, self.clock = settings, clock
        self.providers = Providers(settings.providers, settings.url, transport=transport, clock=clock)
        # Signs of life are counted apart, so that they can never use up the room for results.
        self.sign_ins, self.failures, self.calls, self.signs = (
            Limit(settings[f"limits.{name}"], clock)
            for name in ("sign_ins", "refusals", "assistant_calls", "signs_of_life")
        )
        self.noted, self.notes = Limit(1, clock), Limit(NOTES, clock)
        self.caches = Caches(settings["limits.projects_in_memory"])
        self.authority = settings.url.removeprefix("https://")
        self.pages = {path: self._page(name) for path, (name, _) in FILES.items()}
        routes = [Route(path, self.file, methods=["GET"]) for path in FILES]
        routes += [Route("/promises/{promise:path}", self.promise_page, methods=["GET"])]
        routes += [Route(path, self.read, methods=["GET"]) for path in READS]
        routes += [Route(path, self.change, methods=["POST"]) for path in CHANGES]
        routes += [
            Route("/api/work", self.work, methods=["GET"]),
            Route("/api/project", self.project, methods=["GET"]),
            Route("/api/assistant", self.assistant, methods=["GET", "POST"]),
            Route("/api/v1/{name}", self.operation, methods=["GET", "POST"]),
            Route("/api/sign-in", self.start, methods=["GET", "POST"]),
            Route("/api/sign-out", self.leave, methods=["POST"]),
            Route("/sign-in/{provider}", self.returned, methods=["GET"]),
        ]
        self.app = Starlette(routes=routes, exception_handlers={404: self.missing, 405: self.missing})

    @staticmethod
    def _page(name: str) -> bytes:
        body = (STATIC / name).read_bytes()
        # The shared Now page draws the server's own menu when it finds this mark.
        shared = name in ("now.html", "project.html")
        body = body.replace(b"<html ", b"<html data-server ", 1) if shared else body
        if shared or name == "server.html":
            # Only a shared server has promises, so only its menus name them.
            projects = b'<a href="/#view=portfolio"'
            body = body.replace(projects, b'<a href="/promises">Promises</a>\n          ' + projects, 1)
        return body

    async def __call__(self, scope, receive, send) -> None:
        """Check the host and add the security headers to every answer, including errors."""

        async def headed(message) -> None:
            if message["type"] == "http.response.start":
                extra = dict(HEADERS)
                if self.settings.certificate:
                    extra["Strict-Transport-Security"] = "max-age=31536000"
                message["headers"] = [
                    *message["headers"],
                    *((name.lower().encode(), value.encode()) for name, value in extra.items()),
                ]
            await send(message)

        if scope["type"] != "http":
            return
        if Request(scope).headers.get("host") != self.authority:
            await self._note(Request(scope), "wrong address")
            await JSONResponse(dict(error="Unknown address."), 421)(scope, receive, headed)
            return
        await self.app(scope, receive, headed)

    async def _note(self, request: Request, detail: str, action: str = "request") -> None:
        """Record a refusal from somebody nobody recognized, once for each address and minute."""
        address = client_address(request)
        try:
            self.noted.check(address)
            self.notes.check("all")
        except Busy:
            return
        self.noted.add(address)
        self.notes.add("all")
        await run_in_threadpool(self._save_note, address, action, detail)

    def _save_note(self, address: str, action: str, detail: str) -> None:
        try:
            with closing(SqliteStore(self.settings.folder / "access.db")) as store:
                access = Access(store, via=f"web {address}", clock=self.clock, rules=self.settings.rules)
                access.note_refusal(action, detail)
        except StoreError:
            print("dailies-server: could not record a refused request.", flush=True)

    # Answering

    def _run(self, request: Request, work: Callable[[Desk], object], entering: bool) -> object:
        """Open this request's own connection, find out who asks, and do the work."""
        address = client_address(request)
        with closing(SqliteStore(self.settings.folder / "access.db")) as store:
            access = Access(store, via=f"web {address}", clock=self.clock, rules=self.settings.rules)
            sign_in = SignIn(access, self.settings.lengths)
            desk = Desk(
                access,
                sign_in,
                Projects(access, self.settings.folder, self.caches),
                Passkeys(
                    sign_in,
                    self.settings.host,
                    self.settings.url,
                    quantum_only=self.settings["passkeys.post_quantum"] == "require",
                ),
                self.providers,
                self.settings,
            )
            path = request.scope["path"]
            if path == "/api/assistant" or (
                path.startswith("/api/v1/") and "authorization" in request.headers
            ):
                desk.caller = self._assistant(access, request)
            elif secret := request.cookies.get(SESSION):
                try:
                    desk.caller = sign_in.resume(secret)
                except SignedOut:
                    # An old cookie must not stop somebody from signing in again.
                    if not entering:
                        raise
            # People behind one address must not use up each other's tries, and nor must strangers there.
            request.state.who = (desk.caller.key or desk.caller.person) if desk.caller else address
            self.failures.check(request.state.who)
            if not entering:
                desk.me()
                if path not in VIEWER_ROUTES:
                    access.refuse_view_only(desk.me())
            if request.scope["path"] == "/api/answer":
                # Answers share the allowance that each assistant key has, counted here for each person.
                self.calls.check(desk.me().person)
                self.calls.add(desk.me().person)
            return work(desk)

    def _stranger(self, request: Request, message: str, detail: str) -> BadKey:
        """Count somebody without a real key by address, and only then, so that they block nobody else."""
        request.state.who = client_address(request)
        self.failures.check(request.state.who)
        return BadKey(message, detail)

    def _assistant(self, access: Access, request: Request) -> Caller:
        """Recognize a key. A browser session never counts here, so another site cannot borrow one."""
        if not self.settings["features.assistants"]:
            raise self._stranger(request, "Assistant keys are turned off on this server.", NO_ASSISTANTS)
        kind, _, secret = request.headers.get("authorization", "").partition(" ")
        if kind.lower() != "bearer" or not secret:
            raise self._stranger(request, "Send an assistant key.", NO_KEY)
        known = access.key_id(secret.strip())
        if known is None:
            raise self._stranger(request, BAD_KEY, UNKNOWN_KEY)
        # A key that no longer works must not use up the tries of other people at its address.
        request.state.who = known
        self.failures.check(known)
        try:
            caller = access.use_key(secret.strip())
        except Refused as error:
            raise BadKey(str(error), error.detail) from None
        if getattr(request.state, "later", False):
            # What it sends is not read yet. It is counted once that says what it is.
            if self.calls.full(caller.key) and self.signs.full(caller.key):
                raise Busy("Too many tries. Wait a minute.")
        elif not getattr(request.state, "counted", False):
            sign = request.scope["path"] == "/api/v1/run_heartbeat"
            room = getattr(request.state, "room", self.signs if sign else self.calls)
            room.check(caller.key)
            room.add(caller.key)
            request.state.counted = True
        return caller

    async def _answer(
        self, request: Request, work: Callable[[Desk], object], *, entering: bool = False
    ) -> Response:
        address = client_address(request)
        try:
            if entering:
                self.sign_ins.check(address)
                self.sign_ins.add(address)
            result = await run_in_threadpool(self._run, request, work, entering)
            return result if isinstance(result, Response) else JSONResponse(result)
        except BadKey as error:
            if error.detail in (NO_KEY, NO_ASSISTANTS, UNKNOWN_KEY):  # Access recorded the others.
                await self._note(request, error.detail)
            self.failures.add(request.state.who)
            return JSONResponse(dict(error=said(error), key=False), 401, {"WWW-Authenticate": "Bearer"})
        except SignedOut as error:
            response = JSONResponse(dict(error=said(error), signed_out=True), 401)
            response.delete_cookie(SESSION, path="/", secure=True, httponly=True, samesite="lax")
            return response
        except NeedsPasskey as error:
            return JSONResponse(dict(error=said(error), passkey=True), 403)
        except Refused as error:
            self.failures.add(request.state.who)
            return JSONResponse(dict(error=said(error)), 403)
        except Busy as error:
            await self._note(request, "too many tries")
            return JSONResponse(dict(error=said(error)), 429, {"Retry-After": "60"})
        except StoreError:
            return JSONResponse(dict(error="The server cannot read its data right now."), 503)
        except (Error, ValueError, RecursionError) as error:
            message = said(error) if isinstance(error, Error) else "Unexpected input."
            return JSONResponse(dict(error=message), 400)
        except Exception as error:
            # Never show details. They can quote somebody's work.
            print(f"dailies-server: {type(error).__name__} in {request.scope['route'].path}", flush=True)
            return JSONResponse(dict(error="Something went wrong. Nothing was changed."), 500)

    async def _body(self, request: Request, *, page: bool = True) -> dict | Response:
        """Return the JSON of a change from this server's own pages, or the answer that refuses it."""
        try:
            return await (self._checked_body(request) if page else self._json(request))
        except Elsewhere as error:
            await self._note(request, "not from the server's own pages")
            return JSONResponse(dict(error=said(error)), 400)
        except ClientDisconnect:
            return Response(status_code=400)
        except (Error, ValueError, RecursionError) as error:
            message = said(error) if isinstance(error, Error) else "Send JSON."
            return JSONResponse(dict(error=message), 400)

    async def _checked_body(self, request: Request) -> dict:
        ours = (
            request.headers.get("origin") == self.settings.url and request.headers.get("x-dailies") == "1"
        )
        if not ours:
            raise Elsewhere("Changes must come from this server's own pages.")
        return await self._json(request)

    async def _json(self, request: Request) -> dict:
        require(request.headers.get("content-type") == "application/json", "Send JSON.")
        raw, limit = b"", self.settings["limits.request_kb"]
        async for part in request.stream():
            raw += part
            require(len(raw) <= limit * 1024, f"Send up to {limit} KB.")
        body = json.loads(raw)
        require(isinstance(body, dict), "Send a JSON object.")
        return body

    async def file(self, request: Request) -> Response:
        return Response(self.pages[request.url.path], media_type=FILES[request.url.path][1])

    async def promise_page(self, request: Request) -> Response:
        """Serve the same page for every promise. Its script asks for the one the address names."""
        return Response(self.pages["/promises"], media_type="text/html")

    async def read(self, request: Request) -> Response:
        query = dict(request.query_params)
        return await self._answer(request, lambda desk: READS[request.url.path](desk, query))

    async def change(self, request: Request) -> Response:
        body = await self._body(request)
        if isinstance(body, Response):
            return body
        return await self._answer(request, lambda desk: CHANGES[request.url.path](desk, body))

    async def assistant(self, request: Request) -> Response:
        """Answer somebody's own computer. It proves itself with a key and never with a cookie."""
        if request.method == "GET":
            return await self._answer(request, assistant_projects)
        # Refuse a wrong key before reading what it sent.
        request.state.later = True
        first = await self._answer(request, lambda desk: {})
        if first.status_code != 200:
            return first
        body = await self._body(request, page=False)
        request.state.later = False
        if isinstance(body, Response):
            counted = await self._answer(request, lambda desk: {})
            return body if counted.status_code == 200 else counted
        if body.get("tool") == "run_heartbeat":
            request.state.room = self.signs
        return await self._answer(request, lambda desk: assistant_send(desk, body))

    async def operation(self, request: Request) -> Response:
        """Answer /api/v1. A key is used when one is sent, and then a cookie never counts."""
        key = "authorization" in request.headers

        def read(desk: Desk) -> dict:
            chosen = operation_named(request)
            require(not chosen.writes, "Send this with POST.")
            query = dict(request.query_params)
            return desk.projects.operate(
                desk.me(), text(query, "project"), chosen.name, asked(chosen, query)
            )

        if request.method == "GET":
            return await self._answer(request, read)
        if key:
            # Refuse a wrong key before reading what it sent.
            first = await self._answer(request, lambda desk: {})
            if first.status_code != 200:
                return first
        body = await self._body(request, page=not key)
        if isinstance(body, Response):
            return body

        def change(desk: Desk) -> dict:
            chosen = operation_named(request)
            require(isinstance(body.get("arguments"), dict), "Send an object in arguments.")
            return desk.projects.operate(
                desk.me(), text(body, "project"), chosen.name, body["arguments"], sent(desk, body)
            )

        return await self._answer(request, change)

    async def missing(self, request: Request, error: Exception) -> Response:
        return JSONResponse(dict(error="Nothing here."), 404)

    async def work(self, request: Request) -> Response:
        """Answer the Now page across the person's projects."""

        def report(desk: Desk) -> Response:
            asked = {
                k: v for k, v in request.query_params.items() if k in ("project", "since", "who", "lanes")
            }
            rights = desk.access.rights(desk.me())
            if not any(Action.READ in can for _, can in rights):
                # A client has no work page, whatever they ask of it.
                return JSONResponse(dict(projects=[], client=bool(rights)))
            tag = request.headers.get("if-none-match")
            return self._tagged(*desk.projects.overview(desk.me(), asked, tag))

        return await self._answer(request, report)

    async def project(self, request: Request) -> Response:
        """Answer one project's own page."""

        def report(desk: Desk) -> Response:
            asked = {
                k: v
                for k, v in request.query_params.items()
                if k in ("since", "who", "lanes", "state", "open")
            }
            name = request.query_params.get("project", "")
            tag = request.headers.get("if-none-match")
            return self._tagged(*desk.projects.page(desk.me(), name, asked, tag))

        return await self._answer(request, report)

    @staticmethod
    def _tagged(status: int, tag: str, found: dict | None) -> Response:
        headers = {"ETag": tag} if tag else {}
        if found is None:
            return Response(status_code=304, headers=headers)
        return JSONResponse(found, status, headers)

    # Signing in

    async def start(self, request: Request) -> Response:
        if request.method == "GET":
            return JSONResponse(dict(providers=sorted(self.settings.providers)))
        body = await self._body(request)
        if isinstance(body, Response):
            return body

        def begin(desk: Desk) -> Response:
            address, kept = self.providers.start(text(body, "provider"))
            invite = text(body, "invite", "")
            require(len(invite) <= 100, "This invite does not work. Ask for a new one.")
            step = desk.sign_in.begin("sign-in", **kept, invite=key_digest(invite) if invite else "")
            response = JSONResponse(dict(address=address))
            self._cookie(response, FLOW, step, 600)
            return response

        return await self._answer(request, begin, entering=True)

    async def returned(self, request: Request) -> Response:
        name = request.path_params["provider"]
        query, step = request.query_params, request.cookies.get(FLOW)

        def enter(desk: Desk) -> Response:
            require(step, "Start again from the sign-in page.")
            kept = desk.sign_in.finish("sign-in", step)
            profile = self.providers.finish(name, kept, query.get("state", ""), query.get("code", ""))
            if desk.caller:
                desk.sign_in.leave(desk.caller)
            secret = desk.sign_in.enter(profile, kept["invite"] or None)
            response = RedirectResponse("/sign-in", 303)
            self._cookie(response, SESSION, secret, None)
            return response

        response = await self._answer(request, enter, entering=True)
        if response.status_code == 400:
            await self._note(request, "not confirmed", "session.start")
        if response.status_code >= 400:
            # The browser is on its way back from the provider, so show a page instead of JSON.
            reason = "refused" if response.status_code == 403 else "again"
            response = RedirectResponse(f"/sign-in?problem={reason}", 303)
        response.delete_cookie(FLOW, path="/", secure=True, httponly=True, samesite="lax")
        return response

    async def leave(self, request: Request) -> Response:
        body = await self._body(request)
        if isinstance(body, Response):
            return body

        def end(desk: Desk) -> Response:
            desk.sign_in.leave(desk.me())
            response = JSONResponse(dict(signed_out=True))
            response.delete_cookie(SESSION, path="/", secure=True, httponly=True, samesite="lax")
            return response

        return await self._answer(request, end)

    @staticmethod
    def _cookie(response: Response, name: str, secret: str, seconds: int | None) -> None:
        response.set_cookie(
            name, secret, max_age=seconds, path="/", secure=True, httponly=True, samesite="lax"
        )
