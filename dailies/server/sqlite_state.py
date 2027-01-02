"""Tables of what is current, such as the step each issue is on and which entries each issue lists.

Each is only a shortcut, made from the journal in its order. The history check does not rest on them:
a table made by other rules is made again, and one that differs is repaired.
"""

import json
import sqlite3
from collections.abc import Callable

from .. import status_updates
from . import sqlite_origins, sqlite_people, sqlite_rows

# Raise this when a change here makes the same journal give other rows.
RULES = 2
# Each table's columns.
TABLES = {
    "journal_issue": "issue TEXT NOT NULL,number INTEGER NOT NULL,PRIMARY KEY(issue,number)",
    # The rows of each person ("p:" and their ID) and of each branch ("b:" and its name).
    "journal_by": "name TEXT NOT NULL,number INTEGER NOT NULL,PRIMARY KEY(name,number)",
    "issue_step": "issue TEXT PRIMARY KEY,step TEXT NOT NULL,label TEXT NOT NULL,since TEXT,"
    "number INTEGER NOT NULL",
    "promise": "id TEXT PRIMARY KEY,what TEXT NOT NULL,by_email TEXT NOT NULL,to_name TEXT NOT NULL,"
    "date TEXT,meeting TEXT,confirmed INTEGER NOT NULL,withdrawn INTEGER NOT NULL,number INTEGER NOT NULL,"
    "proposer TEXT",
    "promise_issue": "issue TEXT NOT NULL,number INTEGER NOT NULL,promise TEXT NOT NULL,"
    "PRIMARY KEY(issue,number)",
    # The newest result of each check on an issue, by when it happened.
    "issue_latest": "issue TEXT NOT NULL,kind TEXT NOT NULL,name TEXT NOT NULL,number INTEGER NOT NULL,"
    "at TEXT NOT NULL,PRIMARY KEY(issue,kind,name)",
}
PAIRS = ("journal_issue", "journal_by")
INDEXES = (
    ("promise_by_number", "promise(number)"),
    ("promise_by_promiser", "promise(by_email,number)"),
    ("promise_by_receiver", "promise(to_name,number)"),
    ("promise_issue_by_promise", "promise_issue(promise)"),
)
RESULTS = ("test.finished", "ci.finished")
# What a correction may change in an entry's data, and so in what is current.
DATA = {
    "step.moved": ("to",),
    "promise": ("what", "date", "meeting", "to"),
    "result": ("name",),
    "correction": ("set",),
}


def late(current: str | None, happened: str | None) -> bool:
    """Say whether something happened before what is current, or at an unknown time after a known one."""
    return current is not None and (happened is None or happened < current)


def _step_moved(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    issue, to = body["issue"]["key"], body["data"]["to"]
    row = db.execute(f"SELECT since FROM {schema}issue_step WHERE issue=?", (issue,)).fetchone()
    if row and late(row[0], body["started"]):
        return
    db.execute(
        f"INSERT OR REPLACE INTO {schema}issue_step VALUES (?,?,?,?,?)",
        (issue, to["id"], to["label"], body["started"], number),
    )


def _promised(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    data = body["data"]
    made = body["kind"] == "promise.made"
    signed_in = body["actor"]["type"] == "person" and body["for"]["id"]
    proposer = sqlite_people.mark(body["for"]["id"]) if signed_in else None
    values = (data["promise"], data["what"], data["by"], data["to"], data["date"], data["meeting"])
    query = f"INSERT INTO {schema}promise VALUES (?,?,?,?,?,?,?,0,?,?)"
    db.execute(query, (*values, made, number, proposer))
    rows = [(issue, number, data["promise"]) for issue in data["issues"]]
    db.executemany(f"INSERT INTO {schema}promise_issue VALUES (?,?,?)", rows)


def _confirmed(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    db.execute(f"UPDATE {schema}promise SET confirmed=1 WHERE id=?", (body["data"]["promise"],))


def _changed(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    data = body["data"]
    query = f"UPDATE {schema}promise SET what=?,date=? WHERE id=?"
    db.execute(query, (data["what"], data["date"], data["promise"]))


def _withdrawn(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    db.execute(f"UPDATE {schema}promise SET withdrawn=1 WHERE id=?", (body["data"]["promise"],))


def _latest(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    if not body["issue"]:
        return
    issue, kind = body["issue"]["key"], body["kind"]
    name = str(body["data"].get("name", ""))
    # Nobody knows when an unknown one finished, so it never replaces a known one. The server's own
    # "never reported back" is the newest word on a run, and counts from when it was written.
    at = body["finished"] or (body["received"] if body.get("source") == "server" else "")
    query = f"SELECT at FROM {schema}issue_latest WHERE issue=? AND kind=? AND name=?"
    row = db.execute(query, (issue, kind, name)).fetchone()
    if row and late(row[0], at):
        return
    query = f"INSERT OR REPLACE INTO {schema}issue_latest VALUES (?,?,?,?,?)"
    db.execute(query, (issue, kind, name, number, at))


KINDS: dict[str, Callable] = {
    "step.moved": _step_moved,
    "promise.proposed": _promised,
    "promise.made": _promised,
    "promise.confirmed": _confirmed,
    "promise.changed": _changed,
    "promise.withdrawn": _withdrawn,
    "test.finished": _latest,
    "ci.finished": _latest,
}


def _result(issue: str, event: dict) -> dict | None:
    """Show a test task's result, which is history, in the shape of an entry."""
    if event.get("kind") != "result" or event.get("state") not in ("done", "failed"):
        return None
    return dict(
        entry=event.get("entry"),
        kind="test.finished",
        issue=dict(key=issue),
        finished=None
        if "time_unknown" in event
        else status_updates.utc(event.get("happened_at", event["at"])),
        received=status_updates.utc(event["at"]),
        data=dict(name=f"task {event['id']}"),
    )


def _at(db: sqlite3.Connection, number: int) -> tuple[str | None, dict | None, str | None]:
    """Return a row's issue if it is history, what it says in the shape of an entry, and its ID."""
    row = db.execute(
        f"SELECT j.seq,e.feature,e.event,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
        " LEFT JOIN events e ON e.seq=j.seq WHERE j.number=?",
        (number,),
    ).fetchone()
    seq, feature, raw, *columns = row
    if seq is None:
        body = sqlite_rows.load(*columns)
        return None, body, body["entry"]
    event = json.loads(raw)
    return feature, _result(feature, event), event.get("entry")


def _number(db: sqlite3.Connection, entry: str) -> int:
    """Return the row of an entry, which may be history, or None."""
    found = db.execute(
        "SELECT number FROM journal WHERE entry=? UNION ALL SELECT j.number FROM events e"
        " JOIN journal j ON j.seq=e.seq WHERE json_extract(e.event,'$.entry')=? LIMIT 1",
        (entry, entry),
    ).fetchone()
    return found and found[0]


def _corrections(db: sqlite3.Connection, entry: str, upto: int) -> list[tuple[int, dict]]:
    rows = db.execute(
        f"SELECT j.number,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED} WHERE j.kind='correction'"
        " AND json_extract(j.body,'$.corrects')=? AND j.number<=? ORDER BY j.number",
        (entry, upto),
    ).fetchall()
    return [(number, sqlite_rows.load(*columns)) for number, *columns in rows]


def _text(value: object) -> bool:
    return value is None or isinstance(value, str)


def _sound(name: str, value: object) -> bool:
    """Say whether a corrected value has the shape the tables need."""
    if name == "set":
        return isinstance(value, dict)
    if name == "issue":
        return isinstance(value, dict) and isinstance(value.get("key"), str)
    if name == "to" and isinstance(value, dict):
        return isinstance(value.get("id"), str) and isinstance(value.get("label"), str)
    if name in ("what", "to", "name"):
        return isinstance(value, str)
    return _text(value)


def _allowed(kind: str) -> tuple[str, ...]:
    if kind in RESULTS:
        return DATA["result"]
    return DATA.get("promise" if kind.startswith("promise.") else kind, ())


def _corrected(body: dict, changes: dict) -> dict:
    found = dict(body)
    for name in ("result", "sentence", "started", "finished", "issue"):
        if name in changes and _sound(name, changes[name]):
            found[name] = changes[name]
    data = changes.get("data")
    if isinstance(data, dict):
        merged = {
            name: data[name]
            for name in _allowed(body["kind"])
            if name in data
            and _sound(name, data[name])
            # A promise goes to a name, and a step move to a step.
            and (name != "to" or isinstance(data[name], dict) == (body["kind"] == "step.moved"))
        }
        found["data"] = dict(body["data"], **merged)
    return found


def effective(db: sqlite3.Connection, body: dict, upto: int) -> dict:
    """Return an entry as it stands after the corrections made of it up to one row."""
    for _, correction in _corrections(db, body["entry"], upto):
        body = _corrected(body, effective(db, correction, upto)["data"]["set"])
    return body


def _moved(body: dict) -> str | None:
    changes = body["data"].get("set")
    issue = changes.get("issue") if isinstance(changes, dict) else None
    return issue["key"] if _sound("issue", issue) else None


def _issues(db: sqlite3.Connection, number: int) -> set[str]:
    """Return the issues that list a row, as they were when it was written."""
    feature, body, entry = _at(db, number)
    if feature is not None:
        found = {feature}
    else:
        found = {body["issue"]["key"]} if body["issue"] else set()
        if body["kind"].startswith("promise."):
            # One promise can stand behind several issues, and each of them lists it.
            found |= set(body["data"]["issues"])
        if body["kind"] == "correction" and (target := _number(db, body["corrects"])):
            found |= _issues(db, target)
            if moved := _moved(body):
                found.add(moved)
    # Whoever reads the issue something moved to sees both what was said and what changed it.
    found |= {moved for _, each in _corrections(db, entry, number - 1) if (moved := _moved(each))}
    return found


def _list(db: sqlite3.Connection, issues: set[str], number: int, schema: str) -> None:
    query = f"INSERT OR IGNORE INTO {schema}journal_issue VALUES (?,?)"
    db.executemany(query, [(issue, number) for issue in issues])


def _of_promise(db: sqlite3.Connection, uid: str, upto: int, schema: str) -> None:
    """Make one promise again from everything said about it, as corrected."""
    db.execute(f"DELETE FROM {schema}promise WHERE id=?", (uid,))
    db.execute(f"DELETE FROM {schema}promise_issue WHERE promise=?", (uid,))
    rows = db.execute(
        f"SELECT j.number,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED} WHERE j.kind GLOB 'promise.*'"
        " AND json_extract(j.body,'$.data.promise')=? AND j.number<=? ORDER BY j.number",
        (uid, upto),
    ).fetchall()
    for number, *columns in rows:
        body = effective(db, sqlite_rows.load(*columns), upto)
        KINDS[body["kind"]](db, number, body, schema)


def _of_issue(db: sqlite3.Connection, issue: str, upto: int, schema: str) -> None:
    """Make one issue's step and newest results again from everything it lists, as corrected."""
    db.execute(f"DELETE FROM {schema}issue_step WHERE issue=?", (issue,))
    db.execute(f"DELETE FROM {schema}issue_latest WHERE issue=?", (issue,))
    query = f"SELECT number FROM {schema}journal_issue WHERE issue=? AND number<=? ORDER BY number"
    for (number,) in db.execute(query, (issue, upto)).fetchall():
        body = _at(db, number)[1]
        if body is None or body["kind"] not in ("step.moved", *RESULTS):
            continue
        body = effective(db, body, upto)
        if body["issue"] and body["issue"]["key"] == issue:
            KINDS[body["kind"]](db, number, body, schema)


def _by(
    db: sqlite3.Connection,
    number: int,
    person: str | None,
    branch: str | None,
    own: dict | None,
    schema: str,
) -> None:
    branch = branch or sqlite_origins.branch(db, own)
    names = [name for name, value in ((f"p:{person}", person), (f"b:{branch}", branch)) if value]
    query = f"INSERT OR IGNORE INTO {schema}journal_by VALUES (?,?)"
    db.executemany(query, [(name, number) for name in names])


def apply_event(db: sqlite3.Connection, number: int, issue: str, event: dict, schema: str = "") -> None:
    """Bring the tables up to date with one chained row of history: only a test task's result counts."""
    _list(db, {issue}, number, schema)
    _by(db, number, event.get("user_id"), None, event.get("sent_from"), schema)
    if body := _result(issue, event):
        _latest(db, number, body, schema)


def apply(db: sqlite3.Connection, number: int, body: dict, schema: str = "") -> None:
    """Bring the tables up to date with one chained entry."""
    issues = _issues(db, number)
    _list(db, issues, number, schema)
    _by(db, number, body["for"]["id"], body["branch"], body["sent_from"], schema)
    if body["kind"] != "correction":
        if handler := KINDS.get(body["kind"]):
            handler(db, number, body, schema)
        return
    target = _number(db, body["corrects"])
    if target is None:
        return  # The server writes no such correction.
    if moved := _moved(body):
        _list(db, {moved}, target, schema)
    root = _at(db, target)[1]
    while root is not None and root["kind"] == "correction":
        target = _number(db, root["corrects"])
        root = _at(db, target)[1]
    if root is not None and root["kind"].startswith("promise."):
        _of_promise(db, root["data"]["promise"], number, schema)
    elif root is not None and root["kind"] in ("step.moved", *RESULTS):
        for issue in issues:
            _of_issue(db, issue, number, schema)


def _build(db: sqlite3.Connection, schema: str) -> None:
    """Make every table, empty, and fill it from the journal."""
    temporary = "TEMP " if schema else ""
    for name, columns in TABLES.items():
        db.execute(f"DROP TABLE IF EXISTS {schema or 'main.'}{name}")
        shape = " WITHOUT ROWID" if name in PAIRS else ""
        db.execute(f"CREATE {temporary}TABLE {name}({columns}){shape}")
    for index, on in INDEXES:
        db.execute(f"CREATE INDEX {schema}{index} ON {on}")
    rows = db.execute(
        "SELECT j.number,j.seq,e.feature,e.event FROM journal j LEFT JOIN events e ON e.seq=j.seq"
        " ORDER BY j.number"
    )
    # Read as it goes: a large project's history need not be held in memory.
    for number, seq, issue, event in rows:
        if seq is None:
            apply(db, number, _at(db, number)[1], schema)
        else:
            apply_event(db, number, issue, json.loads(event), schema)


def current(db: sqlite3.Connection) -> bool:
    """Say whether every table is there and was made by these rules."""
    if not all(sqlite_rows.has(db, name) for name in (*TABLES, "rules")):
        return False
    return db.execute("SELECT version FROM rules").fetchone() == (RULES,)


def ensure(db: sqlite3.Connection) -> None:
    """Make the tables again if one is missing or was made by other rules."""
    if current(db):
        return
    _build(db, "")
    db.execute("CREATE TABLE IF NOT EXISTS rules(version INTEGER NOT NULL)")
    db.execute("DELETE FROM rules")
    db.execute("INSERT INTO rules VALUES (?)", (RULES,))


def compare(db: sqlite3.Connection) -> tuple[list[tuple], set[str], set[str]] | None:
    """Make the tables again aside and return what differs, or None. It changes nothing that is kept.

    What differs is the rows of the list by issue, then the issues and the promises to make again.
    """
    _build(db, "temp.")
    last = db.execute("SELECT coalesce(max(number),0) FROM journal").fetchone()[0]
    listed, issues, promises = [], set(), set()
    for name in TABLES:
        # A temporary table hides the real one of the same name, so both sides are named in full.
        made, kept = f"SELECT * FROM temp.{name}", f"SELECT * FROM main.{name}"
        if name in PAIRS:
            # Rows past the end point at nothing. Only a saved mark shows rows cut off the end.
            kept += f" WHERE number<={int(last)}"
        for present, query in ((1, f"{kept} EXCEPT {made}"), (0, f"{made} EXCEPT {kept}")):
            for row in db.execute(query).fetchall():
                if name in PAIRS:
                    listed.append((name, present, *row))
                    if name == "journal_issue":
                        issues.add(row[0])
                elif name == "promise":
                    promises.add(row[0])
                elif name == "promise_issue":
                    promises.add(row[2])
                else:
                    issues.add(row[0])
    for name in TABLES:
        db.execute(f"DROP TABLE temp.{name}")
    return (listed, issues, promises) if listed or issues or promises else None


def repair(db: sqlite3.Connection, wrong: tuple[list[tuple], set[str], set[str]]) -> None:
    """Put right what `compare` found, inside the caller's write transaction."""
    listed, issues, promises = wrong
    for table, present, name, number in listed:
        if present:
            column = "issue" if table == "journal_issue" else "name"
            db.execute(f"DELETE FROM {table} WHERE {column}=? AND number=?", (name, number))
        else:
            db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?,?)", (name, number))
    last = db.execute("SELECT coalesce(max(number),0) FROM journal").fetchone()[0]
    for uid in promises:
        _of_promise(db, uid, last, "")
    for issue in issues:
        _of_issue(db, issue, last, "")
