"""Results and runs that programs report.

What is running now is kept apart from history, in a table that is overwritten and never chained. The start
and the end of a run are journal entries.
"""

import json
import sqlite3

from .. import mcp, status_updates
from ..storage import Store
from ..tracker import Error, require
from . import sqlite_journal, sqlite_origins, sqlite_rows, sqlite_times, stamps
from .access import Caller

# What a second report of the same result must repeat. Times are left out, because they are worked out
# again from how long the report waited.
SAME = ("result", "sentence", "issue", "branch", "evidence", "data")
TABLE = """CREATE TABLE IF NOT EXISTS runs(
    run TEXT PRIMARY KEY,issue TEXT,who TEXT NOT NULL,what TEXT NOT NULL,started TEXT,heard REAL NOT NULL,
    progress TEXT,sent_from TEXT,branch TEXT)"""
QUIET = 10 * 60  # Silence after which a run is no longer said to be running.
GONE = 24 * 3600  # Silence after which the server records that it never reported back.
NEVER = "Never reported back"


def moment_of(received: float, age: object) -> str | None:
    """Return when something happened, from how long its report waited on the way."""
    if age is stamps.NOT_SAID:
        return status_updates.utc(received)
    found = stamps.true_time(received, age).get("happened_at")
    return None if found is None else status_updates.utc(found)


def actor_of(entry: mcp.Caller, caller: Caller, ci: bool) -> dict:
    kind = "ci" if ci else "agent" if caller.key else "person"
    found = dict(type=kind, name=entry.actor, key_id=caller.key or None)
    return dict(actor=found, **{"for": dict(id=caller.person, email=entry.user)})


def source_of(caller: Caller, ci: bool) -> str:
    """The server says where a report came from, by the key that sent it."""
    return "ci" if ci else "assistant" if caller.key else "person"


def _told(db: sqlite3.Connection, entry: dict, ci: bool) -> dict:
    """A results-only key reads nothing, so it learns only that its report was kept."""
    if not ci:
        return sqlite_journal.told(db, entry)
    return {name: entry[name] for name in ("entry", "kind", "result", "run", "source_id")}


def _issue(store: Store, entry: mcp.Caller, issue: str | None) -> dict | None:
    if issue is None:
        return None
    detail = dict(key=mcp.one_issue(store.db, issue, entry.project), tasks=[])
    store.identify(detail)
    return dict(key=detail["key"], id=detail["issue_id"])


def _named(store: Store, entry: mcp.Caller, issue: str | None, ci: bool) -> dict | None:
    try:
        return _issue(store, entry, issue)
    except Error:
        if not ci:
            raise
        return None  # Saying that no issue has this key would tell it which keys exist.


def _link(value: str | None) -> str | None:
    # A page shows this as a link, so nothing but a web address may get through.
    require(value is None or value.startswith("https://"), "Send link as an https address.")
    return value


def ci_result(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    ci: bool,
    now: float,
    source_id: str,
    result: str,
    age: object = stamps.NOT_SAID,
    name: str = "CI",
    commit: str | None = None,
    link: str | None = None,
    issue: str | None = None,
    branch: str | None = None,
    data: dict | None = None,
) -> dict:
    evidence = {key: value for key, value in (("commit", commit), ("link", _link(link))) if value}
    with store.transaction():
        about = _named(store, entry, issue, ci)
        given = dict(
            actor_of(entry, caller, ci),
            kind="ci.finished",
            sentence=f"{name} {result}",
            result=result,
            issue=about,
            branch=branch,
            finished=moment_of(now, age),
            source=source_of(caller, ci),
            source_id=source_id,
            basis="ci" if ci else "stated",
            evidence=evidence or None,
            data=dict(data or {}, name=name),
        )
        project = entry.project_id
        same = tuple(name for name in SAME if not (ci and name == "issue"))
        written = sqlite_journal.add(
            store.db,
            project,
            given,
            now,
            same=same,
            person=entry.stamp.person_id,
            sent=entry.stamp.sent_from,
        )
        return _told(store.db, written, ci)


def _heard(now: float, age: object) -> float:
    """Return when a sign of life was sent. One of unknown age says nothing newer than now."""
    if age is stamps.NOT_SAID:
        return now
    return stamps.true_time(now, age).get("happened_at", now - GONE)


def _entry(db: sqlite3.Connection, run: str, kind: str, *, server: bool = False) -> dict | None:
    where = "j.source_id=? AND j.kind=? AND (j.source='server')=?"
    return sqlite_rows.find(db, where, run, kind, server)


def _own(caller: Caller, actor: dict, person: dict) -> None:
    """Only the key or person that started a run may move it."""
    same = actor["key_id"] == (caller.key or None) and person["id"] == caller.person
    require(same, "Somebody else started this run. Nothing changed.")


def _progress(progress: dict | None) -> str | None:
    if progress is None:
        return None
    counts = [progress.get(name) for name in ("done", "total")]
    whole = progress.keys() == {"done", "total"} and all(type(n) is int for n in counts)
    require(whole and 0 <= counts[0] <= counts[1] < 10**9, "Send progress as done and total.")
    return json.dumps(progress)


def _folder(name: str | None) -> dict | None:
    if name is None:
        return None
    plain = name not in (".", "..") and not {"/", "\\"} & set(name)
    require(plain, "Send the worktree's folder name, not a path.")
    return dict(id=None, name=name)


def start(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    ci: bool,
    now: float,
    run: str,
    name: str,
    age: object = stamps.NOT_SAID,
    issue: str | None = None,
    branch: str | None = None,
    worktree: str | None = None,
    total: int | None = None,
) -> dict:
    said = entry.stamp.sent_from[0] if entry.stamp.sent_from else {}
    for field, given_here in (("branch", branch), ("worktree", worktree)):
        agreed = given_here is None or said.get(field) in (None, given_here)
        require(agreed, f"{field} and from.{field} differ. Send one of them, or the same in both.")
    branch, worktree = branch or said.get("branch"), worktree or said.get("worktree")
    require(branch is None or not (branch.startswith("/") or "\\" in branch), "Send a branch name.")
    data = dict(name=name) if total is None else dict(name=name, total=total)
    with store.transaction():
        db = store.db
        db.execute(TABLE)
        if first := _entry(db, run, "test.started"):
            _own(caller, first["actor"], first["for"])
            return _told(db, first, ci)
        given = dict(
            actor_of(entry, caller, ci),
            kind="test.started",
            sentence=f"{entry.actor} started {name}",
            issue=_named(store, entry, issue, ci),
            worktree=_folder(worktree),
            branch=branch,
            started=moment_of(now, age),
            source=source_of(caller, ci),
            source_id=run,
            basis="ci" if ci else "measured",
            run=run,
            data=data,
        )
        sent = entry.stamp.sent_from
        written = sqlite_journal.add(
            db, entry.project_id, given, now, person=entry.stamp.person_id, sent=sent
        )
        # A start that arrives after its end is history only.
        if not _entry(db, run, "test.finished"):
            who = dict(written["actor"], **{"for": written["for"]})
            shown = written["issue"] and written["issue"]["key"]
            own = json.dumps(sent[1]) if sent else None
            row = (
                run,
                shown,
                json.dumps(who),
                name,
                written["started"],
                _heard(now, age),
                None,
                own,
                branch,
            )
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)", row)
    return _told(db, written, ci)


def heartbeat(
    store: Store,
    caller: Caller,
    *,
    now: float,
    run: str,
    age: object = stamps.NOT_SAID,
    progress: dict | None = None,
) -> dict:
    """Note that a run is alive. A run that has ended stays ended."""
    counts = _progress(progress)
    heard = _heard(now, age)
    with store.transaction():
        db = store.db
        db.execute(TABLE)
        found = db.execute("SELECT who,heard,progress FROM runs WHERE run=?", (run,)).fetchone()
        if found is None:
            return dict(running=False)
        who = json.loads(found[0])
        _own(caller, who, who["for"])
        # One that was sent late must not make the run look newer than it is.
        newest = max(found[1], heard)
        kept = counts if counts and heard >= found[1] else found[2]
        db.execute("UPDATE runs SET heard=?,progress=? WHERE run=?", (newest, kept, run))
    return dict(running=True)


def finish(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    ci: bool,
    now: float,
    run: str,
    result: str,
    age: object = stamps.NOT_SAID,
    name: str | None = None,
    data: dict | None = None,
) -> dict:
    """Record how a run ended and stop showing it, in one step."""
    with store.transaction():
        db = store.db
        db.execute(TABLE)
        begun = _entry(db, run, "test.started") or {}
        if begun:
            _own(caller, begun["actor"], begun["for"])
        db.execute("DELETE FROM runs WHERE run=?", (run,))
        closed = _entry(db, run, "test.finished", server=True)
        late = _entry(db, run, "correction")
        if first := _entry(db, run, "test.finished") or late:
            said = first["data"]["set"]["result"] if first is late else first["result"]
            require(
                said == result, "This run already ended differently. Nothing changed. Add a correction."
            )
            return _told(db, first, ci)
        name = name or begun.get("data", {}).get("name") or "a run"
        sentence = f"{name} {result}"
        found = dict(data or {}, name=name)
        given = dict(
            actor_of(entry, caller, ci),
            issue=begun.get("issue"),
            worktree=begun.get("worktree"),
            branch=begun.get("branch"),
            source=source_of(caller, ci),
            source_id=run,
            basis="ci" if ci else "measured",
            run=run,
        )
        ended = moment_of(now, age)
        if closed:
            changes = dict(result=result, finished=ended, sentence=sentence, data=found)
            given |= dict(
                kind="correction", sentence=f"{name} reported back: {result}", corrects=closed["entry"]
            )
            given["data"] = dict(set=changes)
        else:
            given |= dict(
                kind="test.finished",
                sentence=sentence,
                result=result,
                started=begun.get("started"),
                finished=ended,
                data=found,
            )
        written = sqlite_journal.add(
            db, entry.project_id, given, now, person=entry.stamp.person_id, sent=entry.stamp.sent_from
        )
        return _told(db, written, ci)


def close_silent(store: Store, project: str, now: float) -> int:
    """Record runs that were silent too long as never having reported back. Return how many."""
    with store.transaction():
        db = store.db
        db.execute(TABLE)
        silent = db.execute(
            "SELECT run,issue,what,started FROM runs WHERE heard<=?", (now - GONE,)
        ).fetchall()
        for run, _, name, started in silent:
            begun = _entry(db, run, "test.started") or {}
            given = dict(
                kind="test.finished",
                sentence=NEVER,
                result="unknown",
                actor=dict(type="server", name="Server", key_id=None),
                issue=begun.get("issue"),
                worktree=begun.get("worktree"),
                branch=begun.get("branch"),
                started=started,
                source="server",
                source_id=run,
                basis="stated",
                run=run,
                data=dict(name=name),
            )
            sqlite_journal.add(db, project, given, now)
            db.execute("DELETE FROM runs WHERE run=?", (run,))
    return len(silent)


def listing(
    db: sqlite3.Connection,
    now: float,
    issue: str | None = None,
    *,
    person: str | None = None,
    branch: str | None = None,
) -> dict:
    """Return what is running, longest first. The page says "No word since" for a quiet one."""
    runs = []
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
        query = "SELECT * FROM runs WHERE ?1 IS NULL OR issue=?1 ORDER BY started,run"
        rows = db.execute(query, (issue,)).fetchall()
        for run, issue, who, what, started, heard, progress, sent, on in rows:
            who = json.loads(who)
            own = None if sent is None else json.loads(sent)
            origin = sqlite_origins.shown(db, own)
            if person is not None and who["for"]["id"] != person:
                continue
            if branch is not None and on != branch:
                continue
            quiet = now - heard >= QUIET
            # A quiet run stopped counting at its last word.
            counted = sqlite_times.seconds(started, heard if quiet else now)
            runs.append(
                dict(
                    run=run,
                    issue=issue,
                    who=who,
                    what=what,
                    started=started,
                    since=started,
                    seconds=counted,
                    last_heard=status_updates.utc(heard),
                    quiet=quiet,
                    quiet_seconds=max(0, int(now - heard)),
                    progress=None if progress is None else json.loads(progress),
                    **{"from": origin},
                )
            )
    return dict(now=status_updates.utc(now), runs=runs)
