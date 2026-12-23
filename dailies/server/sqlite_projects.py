"""The only way server code reaches a project's work, kept in SQLite.

Each project has its own database file, named by its permanent ID. Every method first asks Access
whether this caller may do this on this project right now, and only then learns which file to open.
A missed filter therefore cannot show another project's work: it is not in the file.
"""

import sqlite3
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path

from .. import live_board, mcp, milestones, server_link, status_updates, sync_publish, sync_receive
from .. import projects as registry
from ..reports import choose
from ..storage import Store
from ..sync_format import permanent_id, sha256
from ..tracker import require
from . import client_view, commits, sqlite_clients, sqlite_receipts
from .access import Access, Caller, checked_name
from .roles import Action
from .sqlite_store import check_private
from .store import Project, StoreError

ORIGIN = "Server"
# What each assistant tool needs. A tool that is not listed here cannot be used through the server.
TOOLS = {
    "find_issues": Action.READ,
    "show_issue": Action.READ,
    "create_issue": Action.CHANGE,
    "add_tasks": Action.CHANGE,
    "change_task": Action.CHANGE,
    "send_update": Action.CHANGE,
}
COMMIT = "record_commit"  # Sent by the Git hook on somebody's own computer.
RECEIPT_DAYS = 90


@contextmanager
def plain_errors() -> Iterator[None]:
    """Hide what SQLite says. It can name files and tables."""
    try:
        yield
    except sqlite3.Error as exc:
        raise StoreError("This project's data is busy or damaged. Nothing was changed.") from exc


class Caches:
    """Keeps what was read of the projects used last, so that a request reads only what changed."""

    def __init__(self, most: int = 20):
        self.most, self.lock = most, threading.Lock()
        self.kept: OrderedDict[str, live_board.BoardCache] = OrderedDict()

    def of(self, path: str) -> live_board.BoardCache:
        """Each project's file has its own cache, so nothing can cross from one to another."""
        with self.lock:
            cache = self.kept[path] = self.kept.pop(path, None) or live_board.BoardCache()
            while len(self.kept) > self.most:
                self.kept.popitem(last=False)
            return cache


class Projects:
    def __init__(self, access: Access, folder: Path, caches: Caches | None = None):
        self.access, self.folder = access, folder / "projects"
        self.caches = caches or Caches()

    def _path(self, project: Project) -> Path:
        return self.folder / f"{project.id}.db"

    def _enter(self, caller: Caller, action: Action, name: str) -> mcp.Caller:
        """Check access, then return the one file this request may use and who it acts for."""
        project = self.access.permit(caller, action, name)
        person, key = self.access.describe(caller)
        path = self._path(project)
        require(path.exists(), f"The data for {project.name} is missing. Restore a backup.")
        check_private(path)
        return mcp.Caller(str(path), person.email, key or person.email, project.name, shared=True)

    @contextmanager
    def _open(self, entry: mcp.Caller, *, write: bool = False) -> Iterator[Store]:
        with plain_errors():
            store = Store(entry.path, read_only=not write, existing=True, existing_timeout=8)
            store.origin = ORIGIN
            with closing(store.db):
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
        try:
            project = self.access.add_project(
                caller,
                name,
                id=uid,
                prepare=lambda project: self._create(
                    project, lambda store: report.update(copy_project(source, store, uid, name, leave_out))
                ),
            )
        except BaseException:
            if marked:
                with source.db as db:
                    server_link.unmark(db, uid)
            raise
        return project, report

    # Work

    def call(self, caller: Caller, name: str, tool: str, arguments: dict) -> dict:
        """Run one assistant tool on one project, with the same rules as local Dailies."""
        require(tool in TOOLS, "Unknown tool. Use " + ", ".join(TOOLS) + ".")
        entry = self._enter(caller, TOOLS[tool], name)
        chosen = mcp.TOOLS[tool]
        mcp.check_arguments(chosen, arguments)
        with plain_errors():
            return chosen.run(entry, **arguments)

    def send(
        self, caller: Caller, name: str, tool: str, arguments: dict, uid: str, *, days: int = RECEIPT_DAYS
    ) -> dict:
        """Run one tool for a computer that may have to ask twice. The same uid changes work only once."""
        require(tool in TOOLS or tool == COMMIT, "Unknown tool. Update Dailies on the server.")
        if TOOLS.get(tool) == Action.READ:
            return self.call(caller, name, tool, arguments)
        require(status_updates.short(uid, 100), "Send a unique id of up to 100 characters.")
        entry = self._enter(caller, Action.CHANGE, name)
        same = sqlite_receipts.digest(tool, arguments)
        with self._open(entry, write=True) as store:
            if known := sqlite_receipts.find(store.db, caller.person, uid, same):
                return known

            def keep(db: sqlite3.Connection, answer: dict) -> None:
                sqlite_receipts.add(db, caller.person, uid, same, answer, store.clock(), days)

            if tool == COMMIT:
                answer = commits.record(store, entry, arguments, days)
            else:
                chosen = mcp.TOOLS[tool]
                mcp.check_arguments(chosen, arguments)
                if tool == "send_update" and arguments.get("kind", "note") == "note":
                    # An assistant that tries again a moment later still means the same note.
                    first = mcp.first_time(store.db, arguments["id"])
                    arguments = arguments | (dict(happened_at=first) if first else {})
                answer = chosen.run(replace(entry, saved=keep), **arguments)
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

    def now(self, caller: Caller, name: str, params: dict, etag: str | None = None) -> tuple:
        """Answer the Now page for one project: a status, a tag and a report."""
        entry = self._enter(caller, Action.READ, name)
        with self._open(entry) as store:
            store.db.execute("BEGIN")
            if not store.db.execute("SELECT 1 FROM summaries LIMIT 1").fetchone():
                return 200, "", dict(empty=True, at=store.clock())
            cache = self.caches.of(entry.path)
            return live_board.page(store, params, entry.user, store.clock(), etag, None, cache)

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
