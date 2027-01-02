"""The only way server code reaches a project's work, kept in SQLite.

Each project has its own database file, named by its permanent ID. Every method first asks Access
whether this caller may do this on this project right now, and only then learns which file to open.
A missed filter therefore cannot show another project's work: it is not in the file.
"""

import json
import sqlite3
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path

from .. import (
    day,
    issue_report,
    live_board,
    mcp,
    milestones,
    pages,
    server_link,
    status_updates,
    sync_publish,
    sync_receive,
)
from .. import projects as registry
from ..reports import choose, overview
from ..storage import Store
from ..sync_format import permanent_id, sha256
from ..tracker import Error, require
from . import (
    client_view,
    commits,
    everywhere,
    operations,
    origins,
    sqlite_answer,
    sqlite_backups,
    sqlite_chain,
    sqlite_clients,
    sqlite_earlier,
    sqlite_journal,
    sqlite_origins,
    sqlite_people,
    sqlite_promises,
    sqlite_receipts,
    sqlite_rows,
    sqlite_runs,
    sqlite_state,
    sqlite_steps,
    sqlite_times,
    sqlite_visibility,
    stamps,
)
from .access import Access, Caller, checked_name
from .roles import VIEWER_MAY, Action
from .sqlite_store import check_private
from .store import Person, Project, StoreError

ORIGIN = "Server"
# What each assistant tool needs. A tool that is not in the table cannot be used through the server.
TOOLS = {name: operation.role for name, operation in operations.BY_NAME.items() if name in mcp.TOOLS}
COMMIT = "record_commit"  # Sent by the Git hook on somebody's own computer.
LINK = "link_issue"  # Sent by dailies link.
RECEIPT_DAYS = 90
REPORTS = 400  # Project reports kept at most. Each is one project seen with one filter.


@contextmanager
def plain_errors() -> Iterator[None]:
    """Hide what SQLite says. It can name files and tables."""
    try:
        yield
    except sqlite3.Error as exc:
        raise StoreError("This project's data is busy or damaged. Nothing was changed.") from exc


def _stamp(path: Path, now: float) -> tuple:
    """Change whenever a project's report could: its file, its log of recent writes, or the time."""
    found = path.stat()
    try:
        log = Path(f"{path}-wal").stat()
    except FileNotFoundError:
        log = None
    written = (log.st_mtime_ns, log.st_size) if log and log.st_size else None
    return int(now // 30), found.st_ino, found.st_mtime_ns, found.st_size, written


class Caches:
    """Keeps what was read of the projects used last, so that a request reads only what changed."""

    def __init__(self, most: int = 20):
        self.most, self.lock = most, threading.Lock()
        self.kept: OrderedDict[str, live_board.BoardCache] = OrderedDict()
        # One report for each project and question asked of it, shared by everyone it reads the same for.
        self.reports: OrderedDict[tuple, everywhere.Part] = OrderedDict()
        # The reports being built now, each with its lock and how many requests want it.
        self.building: dict[tuple, tuple[threading.Lock, int]] = {}

    @contextmanager
    def turn(self, key: tuple) -> Iterator[None]:
        """Let one request build a report while others that want the same one wait for it."""
        with self.lock:
            lock, waiting = self.building.get(key) or (threading.Lock(), 0)
            self.building[key] = lock, waiting + 1
        try:
            with lock:
                yield
        finally:
            with self.lock:
                lock, waiting = self.building.pop(key)
                if waiting > 1:
                    self.building[key] = lock, waiting - 1

    def held(self, key: tuple) -> "everywhere.Part | None":
        with self.lock:
            if found := self.reports.pop(key, None):
                self.reports[key] = found
            return found

    def keep(self, key: tuple, part: "everywhere.Part") -> None:
        with self.lock:
            self.reports.pop(key, None)
            self.reports[key] = part
            while len(self.reports) > REPORTS:
                self.reports.popitem(last=False)

    def of(self, path: str) -> live_board.BoardCache:
        """Each project's file has its own cache, so nothing can cross from one to another."""
        with self.lock:
            cache = self.kept[path] = self.kept.pop(path, None) or live_board.BoardCache()
            while len(self.kept) > self.most:
                self.kept.popitem(last=False)
            return cache


def sent_from(caller: Caller, origin: object) -> Caller:
    """Return the caller with what this request says about where it came from. It adds no rights."""
    return replace(caller, sent_from=sqlite_origins.split(origins.checked(origin)))


class Projects:
    def __init__(self, access: Access, folder: Path, caches: Caches | None = None):
        self.access, self.folder = access, folder / "projects"
        self.caches = caches or Caches()

    def _path(self, project: Project) -> Path:
        return self.folder / f"{project.id}.db"

    def _enter(self, caller: Caller, action: Action, name: str, operation: str = "") -> mcp.Caller:
        """Check access, then return the one file this request may use and who it acts for.

        Only a read that names an operation in VIEWER_MAY is also open to a viewer of the project.
        """
        if operation in VIEWER_MAY:
            project = self.access.permit_viewing(caller, name)
        else:
            project = self.access.permit(caller, action, name)
        person, key = self.access.describe(caller)
        path = self._path(project)
        require(path.exists(), f"The data for {project.name} is missing. Restore a backup.")
        check_private(path)

        def closing_question(on: str, subject: str) -> None:
            self._may_close(caller, project, on, subject)

        sent = caller.sent_from
        stamp = stamps.Stamp(person.id, person.email, caller.key, self.access.person_id, sent_from=sent)
        return mcp.Caller(
            str(path),
            person.email,
            key or person.email,
            project.name,
            shared=True,
            stamp=stamp,
            closing_question=closing_question,
            chain=lambda db, first: sqlite_chain.add(db, project.id, first, sent),
            project_id=project.id,
        )

    def _may_close(self, caller: Caller, project: Project, on: str, subject: str) -> None:
        """Only the person asked, or a manager, ends an open question. A key is neither.

        A question that names nobody who may answer is for whoever comes first, as answering it is.
        """
        if not caller.key:
            rights = next(can for row, can in self.access.rights(caller) if row.id == project.id)
            if Action.APPROVE in rights:  # A manager or an owner.
                return
            may = self.access.answerers(caller).get(project.id, frozenset())
            if live_board.is_for(on, live_board.Viewer(self.access.describe(caller)[0].email, may)):
                return
        self.access.refuse_closing(caller, project, on, subject)

    @contextmanager
    def _open(self, entry: mcp.Caller, *, write: bool = False) -> Iterator[Store]:
        with plain_errors():
            store = Store(entry.path, read_only=not write, existing=True, existing_timeout=8)
            store.origin, store.stamp, store.chain = ORIGIN, entry.stamp, entry.chain
            with closing(store.db):
                require(
                    not sqlite_earlier.needed(store.db),
                    "This project was last written by an earlier version. Start the server once to upgrade it.",
                )
                yield store

    # Adding projects

    def _create(self, project: Project, fill: Callable[[Store], None]) -> None:
        self.folder.mkdir(mode=0o700, exist_ok=True)
        path = self._path(project)
        require(not path.exists(), "This project's file already exists. Restore it from a backup instead.")
        try:
            store = Store(path)
            store.origin = ORIGIN
            with closing(store.db):
                fill(store)
        except BaseException:
            for suffix in ("", "-wal", "-shm"):
                Path(str(path) + suffix).unlink(missing_ok=True)
            raise

    def add(self, caller: Caller, name: str) -> Project:
        """Add an empty project."""

        def fill(store: Store) -> None:
            with store.db as db:
                registry.ensure_tables(db)
                db.execute(
                    "INSERT INTO project_registry VALUES (?,?,?,?,?)",
                    (created.id, created.name, created.created, None, ORIGIN),
                )

        def prepare(project: Project) -> None:
            nonlocal created
            created = project
            self._create(project, fill)

        created = Project("", "", 0)
        return self.access.add_project(caller, name, prepare=prepare)

    def bring_in(
        self, caller: Caller, name: str, source: Store, *, leave_out: bool = False
    ) -> tuple[Project, dict]:
        """Copy one project from a local database, with its history and permanent IDs.

        The local database then refuses to sync the project through a folder.
        """
        name = checked_name(name)
        with source.db as db:
            db.execute("BEGIN IMMEDIATE")
            registry.find(db, name)
            uid = registry.register(db, name, source.clock(), source.origin, source.origin)
            require(permanent_id(uid), "This project has no usable permanent ID.")
            syncing = sync_publish.available(db) and db.execute(
                "SELECT 1 FROM sync_projects WHERE project=?", (uid,)
            )
            require(
                not (syncing and syncing.fetchone()),
                f"{name} syncs through a folder. Run dailies sync off first, then sync once more.",
            )
            # From here folder sync is refused, so nobody can turn it on during the copy.
            marked = server_link.mark(db, uid, source.clock(), source.origin)
        report: dict = {}

        def brought(project: Project, store: Store) -> None:
            report.update(copy_project(source, store, uid, name, leave_out))
            # Imported rows are chained here, which shows no change to them since now, not before.
            sqlite_chain.seal(self._path(project), project.id)

        try:
            project = self.access.add_project(
                caller,
                name,
                id=uid,
                prepare=lambda project: self._create(project, lambda store: brought(project, store)),
            )
        except BaseException:
            if marked:
                with source.db as db:
                    server_link.unmark(db, uid)
            raise
        mark = sqlite_chain.check(self._path(project), project.id)
        self.access.note_history("history.import", [(project.id, mark)], caller)
        return project, report

    def check_history(self, caller: Caller, name: str, seen: str | None = None) -> tuple[str, int]:
        """Recalculate one project's chain. Return its newest mark and how many rows have none yet."""
        entry = self._enter(caller, Action.READ, name)
        project = self.access.permit(caller, Action.READ, name)
        with self._open(entry) as store:
            store.db.execute("BEGIN")
            found = sqlite_chain.verify(store.db, project.id, seen)
            tables = sqlite_rows.has(store.db, "journal") and sqlite_state.current(store.db)
            wrong = sqlite_state.compare(store.db) if tables else None
        # The history checks. What was made from it is put right apart from that, and never counts against it.
        if wrong or not tables:
            with self._open(entry, write=True) as store, store.db as db:
                db.execute("BEGIN IMMEDIATE")
                if sqlite_rows.has(db, "journal"):
                    sqlite_state.ensure(db)
                    if wrong:
                        sqlite_state.repair(db, wrong)
            if wrong:
                self.access.note_repair(caller, project.id)
        return found

    def journal(
        self,
        caller: Caller,
        name: str,
        after: int = 0,
        limit: int = sqlite_journal.PAGE,
        *,
        issue: str | None = None,
        newest: bool = False,
        before: int | None = None,
        person: str | None = None,
        branch: str | None = None,
    ) -> dict:
        """Return a page of the project's journal, or of one issue's, person's or branch's part of it."""
        entry = self._enter(caller, Action.READ, name)
        viewer = self._viewer(caller, entry)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            if issue is not None:
                issue = mcp.one_issue(store.db, issue, entry.project)
            found = sqlite_journal.read(
                store,
                after,
                limit,
                viewer=viewer,
                issue=issue,
                person=self._person(person),
                branch=branch,
                newest=newest,
                before=before,
            )
        return self._named(found)

    # Work

    def operate(
        self,
        caller: Caller,
        name: str,
        operation: str,
        arguments: dict,
        sent: operations.Sent | None = None,
    ) -> dict:
        """Run one operation from the table. Every way in goes through here."""
        require(operation in operations.BY_NAME, "Unknown operation.")
        chosen = operations.BY_NAME[operation]
        require(not sqlite_people.marked(arguments), "Send text without control characters.")
        require(not (chosen.person_only and caller.key), "Only a person can do this. Nothing changed.")
        if operation not in mcp.TOOLS:  # The tools check their own, after access.
            mcp.check_arguments(chosen.inputs, arguments)
        sent = sent or operations.Sent()
        return chosen.handler(self, sent_from(caller, sent.origin), name, arguments, sent)

    def _person(self, email: str | None) -> str | None:
        """Return the ID to narrow by. An address nobody has matches nothing."""
        return None if email is None else self.access.person_id(email) or ""

    def steps(self, caller: Caller, name: str, issue: str | None = None) -> dict:
        """Return the project's steps, and the step one issue is on."""
        entry = self._enter(caller, Action.READ, name)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            return sqlite_steps.listing(store.db, entry.project, self.access.clock(), issue)

    def set_steps(self, caller: Caller, name: str, steps: list[dict], uid: str) -> dict:
        """Set the project's ordered steps. A manager does this, signed in."""
        entry = self._enter(caller, Action.APPROVE, name)
        with plain_errors(), self._open(entry, write=True) as store:
            return sqlite_steps.set_steps(
                store, entry, caller, steps=steps, uid=uid, now=self.access.clock()
            )

    def move_issue(
        self,
        caller: Caller,
        name: str,
        issue: str,
        to: str,
        before: str | None,
        uid: str,
        age: object = stamps.NOT_SAID,
    ) -> dict:
        """Move an issue to a step, naming the one it was on."""
        entry = self._enter(caller, Action.CHANGE, name)
        with plain_errors(), self._open(entry, write=True) as store:
            now = self.access.clock()
            return sqlite_steps.move(
                store, entry, caller, issue=issue, to=to, before=before, uid=uid, age=age, now=now
            )

    def _viewer(self, caller: Caller, entry: mcp.Caller) -> sqlite_visibility.Viewer:
        """Say who is reading, for what only some may see. Without a role there, they are outside."""
        can = next((can for row, can in self.access.rights(caller) if row.id == entry.project_id), None)
        person = self.access.describe(caller)[0].id
        manager, key = Action.APPROVE in (can or ()), bool(caller.key)
        return sqlite_visibility.Viewer(entry.user, manager, key, person, outside=can is None)

    def _address(self, uid: str) -> str:
        person = self.access.store.person(uid)
        if person is None:
            return "somebody no longer on this server"
        return person.email if person.removed is None else f"{person.email} (removed)"

    def _named(self, value: dict) -> dict:
        """Put addresses back where entries hold a person's ID."""
        return sqlite_people.decode(value, self._address)

    def promise(self, caller: Caller, name: str, uid: str, /, **given) -> dict:
        """Propose a promise, or make one that counts."""
        entry = self._enter(caller, Action.CHANGE, name)
        viewer = self._viewer(caller, entry)
        people = self.access.answerers(caller).get(entry.project_id, frozenset())
        with plain_errors(), self._open(entry, write=True) as store:
            now = self.access.clock()
            return sqlite_promises.promise(
                store, entry, caller, viewer=viewer, people=people, uid=uid, now=now, **given
            )

    def decide_promise(
        self, caller: Caller, name: str, action: str, uid: str = "", /, *, days: int = RECEIPT_DAYS, **given
    ) -> dict:
        """Confirm, change or withdraw a promise, signed in. The same uid changes it only once."""
        require(not uid or status_updates.short(uid, 100), "Send a unique id of up to 100 characters.")
        entry = self._enter(caller, Action.CHANGE, name)
        viewer = self._viewer(caller, entry)
        project = self.access.permit(caller, Action.CHANGE, name)

        def refuse(message: str, subject: str) -> None:
            self.access.refuse_promise(
                caller, project, sqlite_people.decode(message, self._address), subject
            )

        with plain_errors(), self._open(entry, write=True) as store:
            now = self.access.clock()
            return sqlite_promises.decide(
                store,
                entry,
                caller,
                viewer=viewer,
                refuse=refuse,
                action=action,
                uid=uid,
                days=days,
                now=now,
                **given,
            )

    def promises(self, caller: Caller, name: str, **given) -> dict:
        """Return a page of the promises this reader may see."""
        entry = self._enter(caller, Action.READ, name, "promises")
        viewer = self._viewer(caller, entry)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            now = self.access.clock()
            found = sqlite_promises.listing(store.db, entry.project, viewer, now=now, **given)
        if not viewer.outside:
            return self._named(found)
        name, named = self._names(viewer)
        return sqlite_answer.listed(found, viewer, name=name, named=named)

    def promised_to(self, caller: Caller, name: str) -> list[dict]:
        """Return what ordering needs about each promise made to the caller here. It names nobody."""
        entry = self._enter(caller, Action.READ, name, "promises")
        viewer = self._viewer(caller, entry)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            return sqlite_promises.received(store.db, viewer, now=self.access.clock())

    def show_promise(self, caller: Caller, name: str, promise: str) -> dict:
        """Return one promise and where it stands."""
        entry = self._enter(caller, Action.READ, name, "show_promise")
        viewer = self._viewer(caller, entry)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            found = sqlite_promises.show(store, viewer, promise, self.access.clock())
        name, named = self._names(viewer)
        return sqlite_answer.told(found, viewer, name=name, named=named)

    def _names(self, viewer: sqlite_visibility.Viewer) -> tuple[Callable[[str], str], ...]:
        """Return how to name somebody by their ID and by an address that was typed."""
        people = self.access.store
        return (
            lambda uid: self._called(people.person(uid), viewer),
            lambda email: self._called(people.person_by_email(email.casefold()), viewer),
        )

    def _called(self, person: Person | None, viewer: sqlite_visibility.Viewer) -> str:
        """Return what to call somebody. An outsider is never given an address."""
        if person is None:
            return "somebody"
        name = person.name or ("somebody" if viewer.outside else person.email)
        return name if person.removed is None else f"{name} (removed)"

    def run_start(self, caller: Caller, project: str, /, **given) -> dict:
        entry = self._enter(caller, Action.REPORT, project)
        given["ci"] = self.access.scope(caller) == "results"
        with plain_errors(), self._open(entry, write=True) as store:
            found = sqlite_runs.start(store, entry, caller, now=self.access.clock(), **given)
        return self._named(found)

    def run_heartbeat(self, caller: Caller, project: str, /, **given) -> dict:
        entry = self._enter(caller, Action.REPORT, project)
        with plain_errors(), self._open(entry, write=True) as store:
            found = sqlite_runs.heartbeat(store, caller, now=self.access.clock(), **given)
        return self._named(found)

    def run_finish(self, caller: Caller, project: str, /, **given) -> dict:
        entry = self._enter(caller, Action.REPORT, project)
        given["ci"] = self.access.scope(caller) == "results"
        with plain_errors(), self._open(entry, write=True) as store:
            found = sqlite_runs.finish(store, entry, caller, now=self.access.clock(), **given)
        return self._named(found)

    def times(self, caller: Caller, name: str, issue: str) -> dict:
        """Return how long one issue and its tasks have taken."""
        entry = self._enter(caller, Action.READ, name)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            key = mcp.one_issue(store.db, issue, entry.project)
            return sqlite_times.issue(store, key, self.access.clock())

    def runs(
        self,
        caller: Caller,
        name: str,
        issue: str | None = None,
        person: str | None = None,
        branch: str | None = None,
    ) -> dict:
        """Return what is running in a project and when each was last heard."""
        entry = self._enter(caller, Action.READ, name)
        with plain_errors(), self._open(entry) as store:
            store.db.execute("BEGIN")
            if issue is not None:
                issue = mcp.one_issue(store.db, issue, entry.project)
            found = sqlite_runs.listing(
                store.db, self.access.clock(), issue, person=self._person(person), branch=branch
            )
        return self._named(found)

    def ci_result(
        self,
        caller: Caller,
        project: str,
        /,
        *,
        source_id: str,
        result: str,
        age: object = stamps.NOT_SAID,
        **given,
    ) -> dict:
        """Add a CI result. The same run sent again adds nothing."""
        entry = self._enter(caller, Action.REPORT, project)
        ci = self.access.scope(caller) == "results"
        with plain_errors(), self._open(entry, write=True) as store:
            given |= dict(source_id=source_id, result=result, age=age)
            found = sqlite_runs.ci_result(store, entry, caller, ci=ci, now=self.access.clock(), **given)
        return self._named(found)

    def call(self, caller: Caller, name: str, tool: str, arguments: dict) -> dict:
        """Run one assistant tool on one project, with the same rules as local Dailies."""
        require(tool in TOOLS, "Unknown tool. Use " + ", ".join(TOOLS) + ".")
        entry = self._enter(caller, TOOLS[tool], name)
        chosen = mcp.TOOLS[tool]
        mcp.check_arguments(chosen, arguments)
        with plain_errors():
            return chosen.run(entry, **arguments)

    def send(
        self,
        caller: Caller,
        name: str,
        tool: str,
        arguments: dict,
        uid: str,
        *,
        days: int = RECEIPT_DAYS,
        age: object = stamps.NOT_SAID,
    ) -> dict:
        """Run one change for a computer that may have to ask twice. The same uid changes work only once."""
        require(tool in TOOLS or tool in (COMMIT, LINK), "Unknown tool. Update Dailies on the server.")
        require(not sqlite_people.marked(arguments), "Send text without control characters.")
        require(status_updates.short(uid, 100), "Send a unique id of up to 100 characters.")
        entry = self._enter(caller, Action.CHANGE, name)
        same = sqlite_receipts.digest(tool, arguments)
        with self._open(entry, write=True) as store:
            if known := sqlite_receipts.find(store.db, caller.person, uid, same):
                return known

            # Updates and commits carry their own time, so how long they waited says nothing more.
            if tool not in (COMMIT, "send_update"):
                entry.stamp.age = age

            def keep(db: sqlite3.Connection, answer: dict) -> None:
                if entry.stamp.untimed:
                    answer["time"] = stamps.UNKNOWN
                sqlite_receipts.add(db, caller.person, uid, same, answer, store.clock(), days)

            if tool == COMMIT:
                answer = commits.record(store, entry, arguments, days)
            elif tool == LINK:
                answer = _link(store, entry, arguments, keep)
            else:
                chosen, extra = mcp.TOOLS[tool], {}
                if tool == "create_issue" and "refs" in arguments:
                    # Not part of the assistant tool, so it is checked here.
                    extra = dict(refs=status_updates.addresses(arguments["refs"]))
                    arguments = {name: value for name, value in arguments.items() if name != "refs"}
                mcp.check_arguments(chosen, arguments)
                if tool == "send_update" and arguments.get("kind", "note") == "note":
                    # An assistant that tries again a moment later still means the same note.
                    first = mcp.first_time(store.db, arguments["id"])
                    arguments = arguments | (dict(happened_at=first) if first else {})
                answer = chosen.run(replace(entry, saved=keep), **arguments, **extra)
            if tool in (COMMIT, "send_update"):
                # These recognize a repeated update by its own ID, so the receipt can follow.
                with store.db as db:
                    keep(db, answer)
            return answer

    def note(self, caller: Caller, name: str, issue: str, text: str, uid: str) -> dict:
        """Add a person's own note. Sending the same uid again adds nothing."""
        entry = self._enter(caller, Action.CHANGE, name)
        with self._open(entry, write=True) as store:
            moment = mcp.first_time(store.db, uid) or status_updates.utc(store.clock())
            document = dict(
                version=status_updates.VERSION,
                kind="note",
                id=uid,
                source="person",
                actor=entry.actor,
                happened_at=moment,
                issue_key=mcp.one_issue(store.db, issue, entry.project),
                data=dict(text=text),
            )
            return status_updates.apply(store, document, entry.user)

    def overview(self, caller: Caller, params: dict, etag: str | None = None) -> tuple:
        """Answer Now across every project the caller can read, or the one they chose.

        Access is checked here on every request, before anything is read, counted or tagged.
        """
        only = params.get("project", "")
        rights = self.access.rights(caller)
        readable = [(project, can) for project, can in rights if Action.READ in can]
        # A project goes by its ID from here, because its name can be typed in more than one way.
        chosen = self.access.permit(caller, Action.READ, only) if only else None
        only = chosen.name if chosen else ""
        if not readable:
            return 200, "", dict(projects=[], client=bool(rights))
        asked = {name: params[name] for name in ("since", "who", "lanes") if params.get(name)}
        # Refuse a bad filter once, so it is never mistaken for a project that cannot be read.
        live_board.period(asked.get("since", "overnight"), self.access.clock())
        day.limits(asked)
        email = self.access.describe(caller)[0].email
        people = self.access.answerers(caller)
        parts: list[everywhere.Part] = []
        unread: list[str] = []
        for project, can in readable:
            if chosen and project.id != chosen.id:
                continue
            may = people.get(project.id, frozenset()) if Action.CHANGE in can else None
            try:
                if part := self._part(project, email, may, asked):
                    parts.append(part)
            except Exception as error:  # A damaged project must not take the others with it.
                print(f"dailies-server: {type(error).__name__} while reading a project", flush=True)
                unread.append(project.name)
        names = [project.name for project, _ in readable]
        answering = [project.name for project, can in readable if Action.CHANGE in can]
        known = self.access.names(caller)
        state = [email, only, asked, names, answering, unread, known, [part.tag for part in parts]]
        tag = '"' + sha256(json.dumps(state, sort_keys=True).encode()) + '"'
        if tag == etag:
            return 304, tag, None
        report = everywhere.merge(parts, int(asked.get("lanes", day.LANES)), self.access.clock())
        report.update(
            projects=names,
            project=only or None,
            viewer=email,
            canAnswer=bool(answering),
            answering=answering,
            unread=unread,
            names=known,
        )
        return 200, tag, report

    def _part(
        self, project: Project, email: str, may: frozenset[str] | None, asked: dict
    ) -> "everywhere.Part | None":
        """Return one project's report as this person sees it. None while the project is empty."""
        found = self._built(project, "" if may is not None else email, may, asked)
        # Only somebody a wait names sees it differently from everyone else.
        if found and may is not None and email.casefold() in found.named:
            return self._built(project, email, may, asked)
        return found

    def _built(
        self, project: Project, email: str, may: frozenset[str] | None, asked: dict
    ) -> "everywhere.Part | None":
        path = self._path(project)
        require(path.exists(), f"The data for {project.name} is missing. Restore a backup.")
        check_private(path)
        key = (project.id, email, may, *(asked.get(name) for name in ("since", "who", "lanes")))
        # Taken before reading, so that a change made while this reads is seen next time.
        stamp = _stamp(path, self.access.clock())
        if (held := self.caches.held(key)) and held.stamp == stamp:
            return held  # Nothing was written and no time step passed, so the file stays closed.
        entry = mcp.Caller(str(path), email, email, project.name, shared=True)
        with self.caches.turn(key), self._open(entry) as store:
            store.db.execute("BEGIN")
            if not store.db.execute("SELECT 1 FROM summaries LIMIT 1").fetchone():
                return None
            held = self.caches.held(key)
            viewer = email if may is None else live_board.Viewer(email, may)
            status, tag, report = live_board.page(
                store,
                asked | dict(project=project.name, view="now"),
                viewer,
                store.clock(),
                held.tag if held else None,
                None,
                self.caches.of(str(path)),
                sorted(may) if may is not None else None,
            )
            if status == 304:
                part = replace(held, stamp=stamp)
                self.caches.keep(key, part)
                return part
            require(status == 200, report.get("error", "This project cannot be read."))
            part = everywhere.Part(
                project.name,
                tag,
                report,
                frozenset(getattr(viewer, "named", ())),
                frozenset(getattr(viewer, "keys", ())),
                stamp,
            )
            self.caches.keep(key, part)
            return part

    def page(self, caller: Caller, name: str, params: dict, etag: str | None = None) -> tuple:
        """Answer one project's own page: a status, a tag and its data."""
        entry = self._enter(caller, Action.READ, name)
        project = self.access.permit(caller, Action.READ, name)
        name = project.name
        _, can = next(row for row in self.access.rights(caller) if row[0].id == project.id)
        may = self.access.answerers(caller).get(project.id, frozenset()) if Action.CHANGE in can else None
        viewer = entry.user if may is None else live_board.Viewer(entry.user, may)
        with self._open(entry) as store:
            store.db.execute("BEGIN")
            if not store.db.execute("SELECT 1 FROM summaries LIMIT 1").fetchone():
                return 200, "", dict(empty=True, name=name, canAnswer=may is not None, viewer=entry.user)
            status, tag, data = pages.page(
                store,
                params | dict(view="project", project=name),
                viewer,
                store.clock(),
                etag,
                None,
                self.caches.of(entry.path),
                priorities={},
                root=None,
                chosen=sorted(may) if may is not None else None,
            )
            if status == 200:
                data["canAnswer"] = may is not None
                data["names"] = self.access.names(caller)
            return status, tag, data

    def answer(self, caller: Caller, name: str, issue: str, task: int, asked: float, words: str) -> None:
        """End a wait with a person's answer, saved under their email address.

        The first answer stands. The activity log says who answered, never what.
        """
        entry = self._enter(caller, Action.CHANGE, name)
        project = self.access.permit(caller, Action.CHANGE, name)
        may = self.access.answerers(caller).get(project.id, frozenset())
        # A manager may answer for anybody, so for them no name counts as somebody else's.
        others = frozenset() if self._manages(caller, project) else may
        with self._open(entry, write=True) as store:
            # The text box takes several lines. An answer is one paragraph, like the question.
            store.write(
                issue,
                "answer",
                entry.user,
                user=entry.user,
                id=task,
                asked=asked,
                detail=" ".join(words.split()),
                others=others,
            )
        self.access.note_answer(caller, name, f"{issue} #{task}")

    def asks(self, caller: Caller, name: str, issue: str) -> list[dict]:
        """List the open questions on one issue that this person is asked, as Now would.

        A manager also gets those asked of somebody else, marked as other and with the name asked.
        """
        entry = self._enter(caller, Action.READ, name)
        project = self.access.permit(caller, Action.READ, name)
        _, can = next(row for row in self.access.rights(caller) if row[0].id == project.id)
        if Action.CHANGE not in can:
            return []
        may = self.access.answerers(caller).get(project.id, frozenset())
        viewer = live_board.Viewer(entry.user, may)
        manages = self._manages(caller, project)
        with self._open(entry) as store:
            store.db.execute("BEGIN")
            feature = store.read(mcp.one_issue(store.db, issue, project.name))
            now = store.clock()
            if live_board.closed(overview(feature, now)):
                return []
            tasks = issue_report.detail(store, feature, entry.user, now)["tasks"]
        waits = [(task, task["waits"][-1]) for task in tasks if task["status"] == "waiting"]
        found = []
        for task, wait in waits:
            on = wait["on"] or ""
            mine = live_board.is_for(on, viewer)
            if mine or (manages and on):
                found.append(
                    dict(
                        task=task["id"],
                        name=task["name"],
                        at=wait["start"],
                        question=wait["reason"],
                        actor=wait["actor"],
                        user=wait["user"],
                        **({} if mine else dict(on=on, other=True)),
                    )
                )
        return sorted(found, key=lambda ask: ask["at"])

    def _manages(self, caller: Caller, project: Project) -> bool:
        """Tell whether a signed-in manager or owner is acting. A key never counts as one."""
        rights = next(can for row, can in self.access.rights(caller) if row.id == project.id)
        return not caller.key and Action.APPROVE in rights

    def plan(self, caller: Caller, name: str, operation: str = "show") -> dict:
        """Read the approved milestones, their history, or the newest draft compared with them."""
        require(operation in ("show", "history", "diff", "export"), "Unknown milestone view.")
        entry = self._enter(caller, Action.READ, name)
        with self._open(entry) as store:
            if operation == "show":
                return self._show_plan(store, entry)
            return milestones.Project(store, entry.project).run(operation)

    def _show_plan(self, store: Store, entry: mcp.Caller) -> dict:
        cache = self.caches.of(entry.path)
        with store.db as db, cache.lock:
            db.execute("BEGIN")
            source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
            cache.reset(source, store.latest_sequence())
            return cache.milestones(store, entry.project, store.clock())

    def draft_plan(self, caller: Caller, name: str, document: dict) -> dict:
        entry = self._enter(caller, Action.CHANGE, name)
        with self._open(entry, write=True) as store:
            return milestones.Project(store, entry.project).run(
                "draft", document=document, user=entry.user, agent=entry.actor
            )

    def approve_plan(self, caller: Caller, name: str, draft: str) -> dict:
        entry = self._enter(caller, Action.APPROVE, name)
        with self._open(entry, write=True) as store:
            return milestones.Project(store, entry.project).run("apply", draft=draft, user=entry.user)

    # The client view

    def _goals(self, store: Store, entry: mcp.Caller) -> list[dict]:
        history = milestones.Project(store, entry.project).run("history")["history"]
        return (
            self._show_plan(store, entry)["milestones"] if any(row["approved"] for row in history) else []
        )

    def _client_page(self, store: Store, entry: mcp.Caller, view: dict) -> tuple[dict, dict]:
        """Read the progress of only what the view names."""
        issues = {item["id"] for item in view["items"] if item["kind"] == client_view.ISSUE}
        goals = self._goals(store, entry) if len(issues) < len(view["items"]) else []
        live = {(client_view.MILESTONE, goal["id"]): client_view.milestone_progress(goal) for goal in goals}
        cache: dict[str, dict] = {}
        if issues:
            store.refresh(cache, keys=sorted(issues))
        rows = choose(cache, False, store.clock())
        live |= {(client_view.ISSUE, row["key"]): client_view.issue_progress(row) for row in rows}
        return client_view.page(view, live, store.clock()), live

    def client_page(self, caller: Caller, name: str) -> dict | None:
        """Return what a client sees, or None if a manager has not shared anything."""
        entry = self._enter(caller, Action.CLIENT_VIEW, name)
        with self._open(entry) as store:
            _, view = sqlite_clients.latest(store.db)
            return self._client_page(store, entry, view)[0] if view else None

    def _client_editor(self, caller: Caller, name: str) -> mcp.Caller:
        entry = self._enter(caller, Action.APPROVE, name)
        require(self.access.rules.clients, "The client view is off on this server.")
        return entry

    def client_choices(self, caller: Caller, name: str) -> dict:
        """Return the shared wording and the milestones to choose from. For people who may approve it."""
        entry = self._client_editor(caller, name)
        with self._open(entry) as store:
            version, view = sqlite_clients.latest(store.db)
            goals = self._goals(store, entry)
        shown = {(item["kind"], item["id"]) for item in view["items"]} if view else set()
        rows = [
            dict(
                id=goal["id"],
                name=goal["name"],
                issues=sorted({task["feature"] for task in goal["tasks"]} - {id for _, id in shown}),
            )
            for goal in goals
        ]
        return dict(version=version, view=view, milestones=rows)

    def client_preview(self, caller: Caller, name: str, document: dict) -> dict:
        """Check new wording and return the exact page that sharing it would give."""
        entry = self._client_editor(caller, name)
        with self._open(entry) as store:
            return self._checked_page(store, entry, document)[1]

    def _checked_page(self, store: Store, entry: mcp.Caller, document: dict) -> tuple[dict, dict]:
        view = client_view.checked(document, lambda words: sqlite_clients.named(store.db, words))
        found, live = self._client_page(store, entry, view)
        gone = [item["id"] for item in view["items"] if (item["kind"], item["id"]) not in live]
        require(not gone, f"{', '.join(gone[:5])} is not in this project's issues or approved milestones.")
        return view, found

    def client_share(self, caller: Caller, name: str, document: dict | None, version: int) -> dict:
        """Share this wording with the project's clients, or stop sharing if there is no document."""
        entry = self._client_editor(caller, name)
        with self._open(entry, write=True) as store:
            view, found = None, None
            if document is not None:
                view, found = self._checked_page(store, entry, document)
            detail = f"{len(view['items'])} items" if view else "stopped"
            saved = sqlite_clients.save(
                store.db,
                version,
                view,
                store.clock(),
                caller.person,
                lambda: self.access.note_client_view(caller, name, detail),
            )
        return dict(version=saved, page=found)


def close_silent(folder: Path, clock: Callable[[], float] = time.time) -> None:
    """Close the silent runs of every project. No person asks for this, so no access check applies."""
    for row in sqlite_backups.projects(folder / sqlite_backups.ACCESS):
        path = folder / "projects" / f"{row['id']}.db"
        try:
            check_private(path)
            store = Store(path, existing=True, existing_timeout=8)
            with closing(store.db):
                sqlite_runs.close_silent(store, row["id"], clock())
        except (sqlite3.Error, OSError, Error):
            # One damaged project must not keep the others from being closed.
            print(f"dailies-server: could not close silent runs in {row['name']}.", flush=True)


def _link(store: Store, entry: mcp.Caller, arguments: dict, keep: Callable) -> dict:
    """Add addresses to an issue, and save the receipt in the same transaction."""
    require(
        arguments.keys() == {"issue", "refs"} and isinstance(arguments["issue"], str),
        "Send issue and refs.",
    )
    refs = status_updates.addresses(arguments["refs"])
    with store.transaction():
        key = mcp.one_issue(store.db, arguments["issue"], entry.project)
        linked = mcp.link_addresses(store, entry, key, refs)
        answer = dict(
            result="linked" if linked else "already linked",
            issue=key,
            title=store.read(key).title,
            project=entry.project,
        )
        keep(store.db, answer)
    return answer


def received(db: sqlite3.Connection, name: str) -> list[tuple]:
    """List the updates that this project's history already holds."""
    if not status_updates.available(db):
        return []
    return db.execute(
        """SELECT r.id,r.digest,r.received,r.seq FROM received_updates r JOIN events e ON e.seq=r.seq
           JOIN summaries s ON s.feature=e.feature WHERE s.project=?""",
        (name,),
    ).fetchall()


def copy_project(source: Store, target: Store, uid: str, name: str, leave_out: bool) -> dict:
    """Copy through the checked format that folder sync uses. It carries no paths and no other project."""
    left: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as home:
        folder = Path(home)

        def write(raw: bytes) -> str:
            (folder / f"{sha256(raw)}.json.gz").write_bytes(raw)
            return sha256(raw)

        with source.db as db:
            db.execute("BEGIN")
            origin = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
            while True:
                scope = sync_publish.Scope({uid: name}, {uid: 0}, {uid: []}, left)
                try:
                    _, parts = sync_publish.Builder(db, scope, write).project(uid, {})
                    break
                except sync_publish.Hold as held:
                    left[held.key] = 0
            listed = ", ".join(sorted(left)[:10])
            require(
                leave_out or not left,
                f"Text in {listed} looks like a password or key. Withdraw it, or leave those issues out.",
            )
            rows = db.execute("SELECT feature FROM summaries WHERE project=?", (name,)).fetchall()
            receipts = received(db, name)
        stages, _ = source.stage_defaults(name)
        sync_receive.ensure_tables(target, origin)
        with target.db as db:
            db.execute("BEGIN IMMEDIATE")
            copy = sync_receive.Copy(target, folder)
            copy.project(
                dict(id=uid, name=name, parts=[[p.kind, p.number, p.digest, p.size] for p in parts])
            )
            arrived = {key for (key,) in db.execute("SELECT feature FROM summaries")}
        missing = {key for (key,) in rows} - arrived - left.keys()
        require(not missing, f"{len(missing)} issues could not be copied. Nothing was added.")
        with target.db as db:
            status_updates.ensure_table(db)
            # Entries keep their number, so an update that is sent again is still recognized.
            db.executemany(
                "INSERT INTO received_updates SELECT ?,?,?,seq,NULL,NULL,NULL FROM events WHERE seq=?",
                receipts,
            )
        if stages:
            target.stage_defaults(name, stages)
    return dict(issues=len(arrived), left_out=sorted(left))
