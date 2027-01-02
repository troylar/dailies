"""Promises: what, who promised it to whom, by when, and the issues behind it.

Every change is a chained entry. The tables promise and promise_issue are kept from those.
"""

import json
import sqlite3
import uuid
from collections.abc import Callable
from datetime import date

from .. import mcp, status_updates
from ..storage import Store
from ..tracker import Error, require
from . import (
    journal,
    sqlite_journal,
    sqlite_origins,
    sqlite_people,
    sqlite_receipts,
    sqlite_rows,
    sqlite_runs,
    sqlite_steps,
    sqlite_times,
    sqlite_visibility,
)
from .access import Caller

PAGE = 50
WORDS, LINE, ISSUES, LISTED = 300, 100, 20, 20
UNKNOWN = "There is no promise with that ID."
FIELDS = "id,what,by_email,to_name,date,meeting,confirmed,withdrawn,proposer,number"
Viewer = sqlite_visibility.Viewer


def _line(value: str, name: str, most: int) -> str:
    value = value.strip()
    require(
        0 < len(value) <= most and value.isprintable(),
        f"Send {name} as one line of up to {most} characters.",
    )
    return value


def _date(value: str | None) -> str | None:
    if value is None or value == "none":
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise Error("Give the date as YYYY-MM-DD.") from None


def _table(db: sqlite3.Connection, name: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone())


def _row(db: sqlite3.Connection, uid: str) -> dict | None:
    if not _table(db, "promise"):
        return None
    row = db.execute(f"SELECT {FIELDS} FROM promise WHERE id=?", (uid,)).fetchone()
    return dict(zip(FIELDS.split(","), row, strict=True)) if row else None


def _reads(viewer: Viewer, row: dict) -> bool:
    return sqlite_visibility.reads(
        viewer, bool(row["confirmed"]), row["by_email"], row["proposer"], row["to_name"]
    )


def seen(db: sqlite3.Connection, viewer: Viewer, uid: str) -> dict:
    """Return a promise this reader may see. One they may not looks the same as one that is not there."""
    row = _row(db, uid)
    require(row and _reads(viewer, row), UNKNOWN)
    return row


def _issues(db: sqlite3.Connection, uid: str) -> list[str]:
    rows = db.execute("SELECT issue FROM promise_issue WHERE promise=? ORDER BY issue", (uid,))
    return [row[0] for row in rows]


def _write(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    kind: str,
    sentence: str,
    data: dict,
    source_id: str | None,
    now: float,
) -> dict:
    issue = None
    if len(data["issues"]) == 1:
        detail = dict(key=data["issues"][0], tasks=[])
        store.identify(detail)
        issue = dict(key=detail["key"], id=detail["issue_id"])
    given = dict(
        sqlite_runs.actor_of(entry, caller, False),
        kind=kind,
        sentence=sqlite_people.whole(mcp.short(sentence, 200)),
        issue=issue,
        source=sqlite_runs.source_of(caller, False),
        source_id=source_id,
        basis="stated",
        data=data,
    )
    return sqlite_journal.add(
        store.db, entry.project_id, given, now, person=entry.stamp.person_id, sent=entry.stamp.sent_from
    )


def promise(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    viewer: Viewer,
    people: frozenset[str],
    what: str,
    to: str,
    issues: list[str],
    by: str | None = None,
    date: str | None = None,
    meeting: str | None = None,
    uid: str,
    now: float,
) -> dict:
    """Propose a promise. One made by somebody who may confirm it counts at once."""
    what = _line(what, "what was promised", WORDS)
    to = _line(to, "who it was promised to", LINE)
    meeting = None if meeting is None else _line(meeting, "the meeting", LINE)
    when = _date(date)
    by = (by or viewer.email).casefold()
    require(by in people, "Name somebody on this project, by email address, as who promised.")
    # Compared and saved as entries name people.
    by, to, what = sqlite_people.encode(
        [by, to.casefold() if "@" in to else to, what], entry.stamp.person_id
    )
    if meeting is not None:
        meeting = sqlite_people.encode(meeting, entry.stamp.person_id)
    require(1 <= len(issues) <= ISSUES, f"Name 1 to {ISSUES} issues behind it.")
    with store.transaction():
        db = store.db
        keys = sorted({mcp.one_issue(db, issue, entry.project) for issue in issues})
        mine = sqlite_steps.source_id(caller, uid)
        for kind in ("promise.proposed", "promise.made"):
            if first := sqlite_steps.sent_before(db, mine, kind):
                found = first["data"]
                same = (found["what"], found["to"], found["by"], found["issues"]) == (what, to, by, keys)
                require(same, "This id was already used for another change. Nothing changed.")
                return dict(promise=found["promise"], confirmed=kind == "promise.made")
        counts = sqlite_visibility.decides(viewer, by)
        data = dict(
            promise=f"p-{uuid.uuid4().hex[:12]}",
            what=what,
            by=by,
            to=to,
            date=when,
            meeting=meeting,
            issues=keys,
        )
        kind = "promise.made" if counts else "promise.proposed"
        _write(store, entry, caller, kind, f"{by} promised {data['to']}: {what}", data, mine, now)
        return dict(promise=data["promise"], confirmed=counts)


def decide(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    viewer: Viewer,
    refuse: Callable[[str, str], None],
    action: str,
    promise: str,
    what: str | None = None,
    date: str | None = None,
    uid: str = "",
    days: int = 90,
    now: float,
) -> dict:
    """Confirm, change or withdraw a promise. Only its promiser or a manager does, signed in."""
    asked = sqlite_receipts.digest(f"{action}_promise", [promise, what, date])
    with store.transaction():
        db = store.db
        row = seen(db, viewer, promise)
        if not sqlite_visibility.decides(viewer, row["by_email"]):
            refuse(f"Only {row['by_email']} or a manager can do that. Nothing changed.", promise)
        # A request sent again gets its first answer, and does not undo what was decided since.
        if uid and (known := sqlite_receipts.find(db, caller.person, uid, asked)):
            return known

        def kept(result: str) -> dict:
            answer = dict(promise=promise, result=result)
            if uid:
                sqlite_receipts.add(db, caller.person, uid, asked, answer, now, days)
            return answer

        require(not row["withdrawn"] or action == "withdraw", "This promise was withdrawn.")
        if action == "confirm" and row["confirmed"] or action == "withdraw" and row["withdrawn"]:
            return kept("already so")
        data = dict(promise=promise, issues=_issues(db, promise))
        if action == "change":
            require(what is not None or date is not None, "Give new words, a new date or both.")
            new = row["what"]
            if what is not None:
                new = sqlite_people.encode(_line(what, "what was promised", WORDS), entry.stamp.person_id)
            when = row["date"] if date is None else _date(date)
            if (new, when) == (row["what"], row["date"]):
                return kept("already so")
            data |= dict(what=new, date=when, was=dict(what=row["what"], date=row["date"]))
        kind = dict(confirm="promise.confirmed", change="promise.changed", withdraw="promise.withdrawn")[
            action
        ]
        verb = kind.partition(".")[2]
        _write(
            store,
            entry,
            caller,
            kind,
            f"{entry.actor} {verb} a promise by {row['by_email']}",
            data,
            None,
            now,
        )
        return kept(verb)


def _late(db: sqlite3.Connection, row: dict, issues: list[str], steps: list[dict], now: float) -> bool:
    """Say whether the date has passed, unless every issue behind it is on a step that means done."""
    today = status_updates.utc(now)[:10]
    if row["withdrawn"] or row["date"] is None or row["date"] >= today:
        return False
    standing = [sqlite_steps.standing(db, key, steps)["step"] for key in issues]
    return not all(step and step["meaning"] == "done" for step in standing)


def _open_since(db: sqlite3.Connection, uid: str, now: float) -> dict:
    """Say since when a promise has been open, and for how long. Withdrawing it stops the count."""
    rows = db.execute(
        f"SELECT {sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED} WHERE j.kind GLOB 'promise.*'"
        " AND json_extract(j.body,'$.data.promise')=? ORDER BY j.number",
        (uid,),
    ).fetchall()
    bodies = [sqlite_rows.load(*row) for row in rows]
    since = journal.happened(bodies[0])[0] if bodies else None
    until: str | float | None = now
    for body in bodies:
        if body["kind"] == "promise.withdrawn":
            until = journal.happened(body)[0]
    return dict(since=since, seconds=sqlite_times.seconds(since, until))


def _told(db: sqlite3.Connection, row: dict, steps: list[dict], now: float) -> dict:
    issues = _issues(db, row["id"])
    return dict(
        promise=row["id"],
        what=row["what"],
        by=row["by_email"],
        to=row["to_name"],
        date=row["date"],
        late=_late(db, row, issues, steps, now),
        meeting=row["meeting"],
        confirmed=bool(row["confirmed"]),
        withdrawn=bool(row["withdrawn"]),
        issues=issues,
        **_open_since(db, row["id"], now),
    )


def listing(
    db: sqlite3.Connection,
    project: str,
    viewer: Viewer,
    *,
    now: float,
    mine: str | None = None,
    issue: str | None = None,
    after: int = 0,
    limit: int = PAGE,
) -> dict:
    """Return a page of promises, oldest first. `next` is where to continue."""
    require(1 <= limit <= sqlite_journal.PAGE, f"Ask for 1 to {sqlite_journal.PAGE} promises.")
    if not _table(db, "promise"):
        return dict(promises=[], next=None)
    tables, where, values = "promise p", [], []
    order = "p.number"
    if issue is not None:
        tables = "promise_issue i JOIN promise p ON p.id=i.promise"
        order = "i.number"
        where.append("i.issue=?")
        values.append(mcp.one_issue(db, issue, project))
    if mine is not None:
        if mine == "to me":
            # A promise made to an address before its person joined still holds the address.
            where.append("p.to_name IN (?,?)")
            values += [viewer.me, viewer.email.casefold()]
        else:
            where.append("p.by_email=?")
            values.append(viewer.me)
    names = ",".join(f"p.{name}" for name in FIELDS.split(","))
    condition = " AND ".join([*where, f"{order}>?"])
    query = f"SELECT {names} FROM {tables} WHERE {condition} ORDER BY {order} LIMIT ?"
    found: list[dict] = []
    edge = after
    while len(found) <= limit:
        rows = db.execute(query, (*values, edge, limit + 1)).fetchall()
        for row in rows:
            row = dict(zip(FIELDS.split(","), row, strict=True))
            if _reads(viewer, row):
                found.append(row)
        if len(rows) <= limit:
            break
        edge = rows[-1][-1]
    more = found[limit - 1]["number"] if len(found) > limit else None
    steps = sqlite_steps.latest(db)["steps"]
    return dict(promises=[_told(db, row, steps, now) for row in found[:limit]], next=more)


def received(db: sqlite3.Connection, viewer: Viewer, *, now: float) -> list[dict]:
    """Return what ordering needs about every promise made to this reader, without telling each one."""
    if not _table(db, "promise"):
        return []
    names = ",".join(FIELDS.split(","))
    query = f"SELECT {names} FROM promise WHERE to_name IN (?,?) ORDER BY number"
    today, steps, done = status_updates.utc(now)[:10], None, {}
    found = []
    for values in db.execute(query, (viewer.me, viewer.email.casefold())).fetchall():
        row = dict(zip(FIELDS.split(","), values, strict=True))
        if not _reads(viewer, row):
            continue
        late = False
        # Only one past its date needs its issues looked at, and each issue only once.
        if not row["withdrawn"] and row["date"] is not None and row["date"] < today:
            steps = sqlite_steps.latest(db)["steps"] if steps is None else steps
            for key in _issues(db, row["id"]):
                if key not in done:
                    step = sqlite_steps.standing(db, key, steps)["step"]
                    done[key] = bool(step and step["meaning"] == "done")
                late = late or not done[key]
        found.append(dict(promise=row["id"], date=row["date"], late=late, withdrawn=bool(row["withdrawn"])))
    return found


def _said_by(body: dict) -> str:
    person = body["for"]["email"]
    return f"{person}’s agent" if body["actor"]["type"] == "agent" else person


def _history(db: sqlite3.Connection, viewer: Viewer, uid: str) -> list[dict]:
    """Return what was said about one promise, oldest first, with any correction of it."""
    rows = db.execute(
        f"SELECT j.number,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
        " WHERE j.kind GLOB 'promise.*' AND json_extract(j.body,'$.data.promise')=? ORDER BY j.number",
        (uid,),
    ).fetchall()
    bodies = [(number, sqlite_rows.load(*columns)) for number, *columns in rows]
    corrected = sqlite_journal.corrections(db, viewer, [body["entry"] for _, body in bodies])
    return [
        dict(
            number=number,
            entry=body["entry"],
            kind=body["kind"],
            at=body["received"],
            by=_said_by(body),
            what=body["data"].get("what"),
            date=body["data"].get("date"),
            corrected_by=corrected.get(body["entry"], []),
            **{"from": sqlite_origins.shown(db, body["sent_from"])},
        )
        for number, body in bodies
    ]


def _result(db: sqlite3.Connection, viewer: Viewer, store: Store, key: str, number: int, name: str) -> dict:
    """Return one newest result as it stands now, after any correction."""
    seq, raw, *columns = db.execute(
        f"SELECT j.seq,e.event,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
        " LEFT JOIN events e ON e.seq=j.seq WHERE j.number=?",
        (number,),
    ).fetchone()
    if seq is None:
        body = sqlite_rows.load(*columns)
    else:
        event = json.loads(raw)
        task = store.read(key).tasks[event["id"]]
        name = task.name
        body = dict(
            entry=event.get("entry"),
            kind="test.finished",
            result="passed" if event["state"] == "done" else "failed",
            sentence=event.get("detail") or "",
            finished=None
            if "time_unknown" in event
            else status_updates.utc(event.get("happened_at", event["at"])),
            received=status_updates.utc(event["at"]),
            sent_from=event.get("sent_from"),
        )
    found = {
        field: body[field] for field in ("entry", "kind", "result", "sentence", "finished", "received")
    }
    corrected, pending = [], [body["entry"]] if body["entry"] else []
    while pending:
        current = pending.pop(0)
        for uid in sqlite_journal.corrections(db, viewer, [current]).get(current, []):
            changes = sqlite_rows.find(db, "j.entry=?", uid)["data"]["set"]
            found.update(
                {field: changes[field] for field in ("result", "sentence", "finished") if field in changes}
            )
            corrected.append(uid)
            pending.append(uid)
    origin = sqlite_origins.shown(db, body["sent_from"])
    return dict(name=name, **found, corrected_by=corrected, **{"from": origin})


def _tasks(db: sqlite3.Connection, store: Store, key: str, now: float) -> tuple[list[dict], dict | None]:
    """Return the tasks left and, if none are, who finished the last one and when."""
    feature = store.read(key)
    last: dict[int, dict] = {}
    done: list[dict] = []
    for (raw,) in db.execute("SELECT event FROM events WHERE feature=? ORDER BY seq", (key,)):
        event = json.loads(raw)
        if "id" in event:
            last[event["id"]] = event
            if event.get("state") == "done":
                done.append(event)
    since = {task["task"]: task["since"] for task in sqlite_times.tasks(store, key, now)}
    left = [
        dict(
            task=task.id,
            name=task.name,
            status=task.status,
            entry=last.get(task.id, {}).get("entry"),
            since=since.get(task.id),
        )
        for task in feature.tasks.values()
        if task.status not in ("done", "dropped")
    ]
    finished = [task.id for task in feature.tasks.values() if task.status == "done"]
    if left or not finished:
        return left, None
    event = [event for event in done if event["id"] in finished][-1]
    person = sqlite_people.mark(event["user_id"]) if event.get("user_id") else event.get("user", "")
    kind = "agent" if event["actor"] != event.get("user") else "person"
    by = dict(type=kind, name=person, **{"for": dict(name=person)})
    return left, dict(
        by=by,
        at=since.get(event["id"]),
        tasks=len(finished),
        entry=event.get("entry"),
        **{"from": sqlite_origins.shown(db, event.get("sent_from"))},
    )


def _so_far(db: sqlite3.Connection, key: str, steps: list[dict], now: float) -> list[dict]:
    """Return the steps the issue has been on, oldest first."""
    meanings = {step["id"]: step["meaning"] for step in steps}
    return [
        dict(
            label=visit["step"]["label"],
            meaning=meanings.get(visit["step"]["id"]),
            at=visit["from"],
            entry=visit["entry"],
        )
        for visit in sqlite_times.visits(db, key, now)[-LISTED:]
    ]


def _to_come(step: dict | None, steps: list[dict]) -> list[dict]:
    ids = [each["id"] for each in steps]
    if step is None or step["id"] not in ids:
        return []
    return [
        dict(label=each["label"], meaning=each["meaning"]) for each in steps[ids.index(step["id"]) + 1 :]
    ]


def _behind(store: Store, viewer: Viewer, key: str, steps: list[dict], now: float) -> dict:
    """Return where one issue behind a promise stands, each part with the entries it came from."""
    db = store.db
    standing = sqlite_steps.standing(db, key, steps)
    row = db.execute(
        f"SELECT {sqlite_rows.COLUMNS} FROM issue_step s JOIN journal j ON j.number=s.number"
        " LEFT JOIN contexts c ON c.id=j.context WHERE s.issue=?",
        (key,),
    ).fetchone()
    moved = sqlite_rows.load(*row) if row else None
    latest = db.execute(
        "SELECT number,name FROM issue_latest WHERE issue=? ORDER BY at DESC,number DESC LIMIT ?",
        (key, LISTED),
    ).fetchall()
    running = sqlite_runs.listing(db, now, key)["runs"]
    for run in running:
        begun = sqlite_steps.sent_before(db, run["run"], "test.started")
        run["entry"] = begun["entry"] if begun else None
    left, finished = _tasks(db, store, key, now)
    step = standing["step"]
    doubted = finished and step and step["meaning"] in ("not started", "active")
    return dict(
        key=key,
        title=store.read(key).title,
        step=standing["step"],
        since=standing["since"],
        seconds=sqlite_times.seconds(standing["since"], now),
        step_entry=moved["entry"] if moved else None,
        steps=_so_far(db, key, steps, now),
        steps_to_come=_to_come(step, steps),
        step_doubt=dict(at=finished["at"], tasks=finished["tasks"]) if doubted else None,
        finished=finished,
        **{"from": sqlite_origins.shown(db, moved["sent_from"]) if moved else None},
        results=[_result(db, viewer, store, key, number, name) for number, name in latest],
        running=running,
        tasks_left=left[:LISTED],
        tasks_left_total=len(left),
    )


def show(store: Store, viewer: Viewer, uid: str, now: float) -> dict:
    """Return one promise and where it stands, from records only. The caller holds a read transaction."""
    db = store.db
    row = seen(db, viewer, uid)
    steps = sqlite_steps.latest(db)["steps"]
    told = _told(db, row, steps, now)
    return dict(
        now=status_updates.utc(now),
        promise=dict(told, history=_history(db, viewer, uid)),
        issues=[_behind(store, viewer, key, steps, now) for key in told["issues"]],
    )
