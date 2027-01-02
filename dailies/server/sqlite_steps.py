"""A project's ordered steps, and which one each issue is on.

The list is the newest steps.set entry. A move is a step.moved entry, and issue_step is kept from those.
"""

import sqlite3
import uuid

from .. import mcp, status_updates
from ..storage import Store
from ..tracker import Error, require
from . import sqlite_journal, sqlite_rows, sqlite_runs, sqlite_state, sqlite_times, stamps
from .access import Caller

MEANINGS = ("not started", "active", "waiting", "done")
LABEL = 60


def latest(db: sqlite3.Connection) -> dict:
    """Return the current version and its steps. A project that never had steps is at version 0."""
    if not sqlite_rows.has(db, "journal"):
        return dict(version=0, steps=[])
    found = db.execute(
        f"SELECT {sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED} WHERE j.kind='steps.set'"
        " ORDER BY j.number DESC LIMIT 1"
    ).fetchone()
    return sqlite_rows.load(*found)["data"] if found else dict(version=0, steps=[])


def sent_before(db: sqlite3.Connection, source_id: str, kind: str) -> dict | None:
    """Return the entry that an operation with this ID already made."""
    return sqlite_rows.find(db, "j.source_id=? AND j.kind=?", source_id, kind)


def source_id(caller: Caller, uid: str) -> str:
    """Keep one sender's IDs apart from another's."""
    require(status_updates.short(uid, 100), "Send a unique id of up to 100 characters.")
    return f"{caller.key or caller.person}:{uid}"


def _named(steps: list[dict]) -> str:
    return ", ".join(step["label"] for step in steps)


def _checked(given: list[dict], before: list[dict]) -> list[dict]:
    require(2 <= len(given) <= 12, "Give 2 to 12 steps.")
    known = {step["id"]: step for step in before}
    labelled = {step["label"]: step["id"] for step in before}
    steps = []
    for item in given:
        require(item.keys() <= {"id", "label", "meaning"}, "A step has only id, label and meaning.")
        label, meaning = item.get("label"), item.get("meaning")
        require(
            isinstance(label, str) and 0 < len(label.strip()) <= LABEL and label.isprintable(),
            f"Give each step a label of up to {LABEL} characters.",
        )
        require(meaning in MEANINGS, "Give each step a meaning: " + ", ".join(MEANINGS) + ".")
        label = label.strip()
        uid = item.get("id")
        require(uid is None or uid in known, "Unknown step ID. Leave id out for a new step.")
        uid = uid or labelled.get(label) or f"s-{uuid.uuid4().hex[:8]}"
        steps.append(dict(id=uid, label=label, meaning=meaning))
    for name in ("id", "label"):
        values = {step[name].casefold() for step in steps}
        require(len(values) == len(steps), "Give the steps different labels and IDs.")
    return steps


def set_steps(
    store: Store, entry: mcp.Caller, caller: Caller, *, steps: list[dict], uid: str, now: float
) -> dict:
    """Write a new version of the list, if it differs."""
    with store.transaction():
        before = latest(store.db)
        new = _checked(steps, before["steps"])
        if new == before["steps"]:
            return before
        data = dict(version=before["version"] + 1, steps=new)
        given = dict(
            sqlite_runs.actor_of(entry, caller, False),
            kind="steps.set",
            sentence=f"{entry.actor} set {len(new)} steps",
            source=sqlite_runs.source_of(caller, False),
            source_id=source_id(caller, uid),
            basis="stated",
            data=data,
        )
        sqlite_journal.add(
            store.db, entry.project_id, given, now, person=entry.stamp.person_id, sent=entry.stamp.sent_from
        )
        return data


def _step(wanted: str, steps: list[dict]) -> dict:
    needle = wanted.casefold()
    found = next(
        (step for step in steps if wanted == step["id"] or needle == step["label"].casefold()), None
    )
    if found is None:
        raise Error(f"Unknown step. Use one of: {_named(steps)}.")
    return found


def _on(db: sqlite3.Connection, key: str) -> tuple[str, str, str | None] | None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='issue_step'").fetchone():
        return None
    return db.execute("SELECT step,label,since FROM issue_step WHERE issue=?", (key,)).fetchone()


def standing(db: sqlite3.Connection, key: str, steps: list[dict]) -> dict:
    """Return the issue's step and since when. A step that was removed keeps its name and says so."""
    row = _on(db, key)
    if row is None:
        return dict(key=key, step=None, since=None)
    uid, label, since = row
    known = next((step for step in steps if step["id"] == uid), None)
    step = dict(known or dict(id=uid, label=label, meaning=None), removed=known is None)
    return dict(key=key, step=step, since=since)


def move(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    issue: str,
    to: str,
    before: str | None,
    uid: str,
    age: object = stamps.NOT_SAID,
    now: float,
) -> dict:
    """Move an issue. `before` names the step it was on when the sender decided to move it."""
    with store.transaction():
        db = store.db
        current = latest(db)
        require(current["steps"], "This project has no steps. A manager sets them first.")
        key = mcp.one_issue(db, issue, entry.project)
        target = _step(to, current["steps"])
        mine = source_id(caller, uid)
        if first := sent_before(db, mine, "step.moved"):
            same = first["issue"]["key"] == key and first["data"]["to"]["id"] == target["id"]
            require(same, "This id was already used for another change. Nothing changed.")
            return dict(standing(db, key, current["steps"]), entry=first["entry"], applied=True)
        row = _on(db, key)
        when = sqlite_runs.moment_of(now, age)
        stale = row is not None and sqlite_state.late(row[2], when)
        if not stale:
            if row and row[0] == target["id"]:
                return dict(standing(db, key, current["steps"]), result="already so", applied=False)
            on = standing(db, key, current["steps"])["step"]
            named = before.casefold() if before else None
            right = before is None if on is None else named in (on["label"].casefold(), on["id"])
            where = f"on “{on['label']}”" if on else "on no step"
            require(right, f"{key} is {where}. Nothing changed. Send that as from.")
        detail = dict(key=key, tasks=[])
        store.identify(detail)
        given = dict(
            sqlite_runs.actor_of(entry, caller, False),
            kind="step.moved",
            sentence=f"{entry.actor} moved {key} to {target['label']}",
            issue=dict(key=key, id=detail["issue_id"]),
            started=when,
            source=sqlite_runs.source_of(caller, False),
            source_id=mine,
            basis="stated",
            data=dict(
                to=dict(id=target["id"], label=target["label"]),
                **{"from": dict(id=row[0], label=row[1]) if row else None},
            ),
        )
        added = sqlite_journal.add(
            db, entry.project_id, given, now, person=entry.stamp.person_id, sent=entry.stamp.sent_from
        )
        return dict(standing(db, key, current["steps"]), entry=added["entry"], applied=not stale)


def listing(db: sqlite3.Connection, project: str, now: float, issue: str | None = None) -> dict:
    """Return the steps, and where one issue is if it is named."""
    current = latest(db)
    if issue is None:
        return current
    found = standing(db, mcp.one_issue(db, issue, project), current["steps"])
    return dict(current, issue=dict(found, seconds=sqlite_times.seconds(found["since"], now)))
