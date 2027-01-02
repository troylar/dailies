"""Tables of what is current, such as the step each issue is on.

Each is only a shortcut: it is made by applying chained entries in their order, so it can be made again,
and the history check makes it again and compares.
"""

import json
import sqlite3

from .. import status_updates

# Each table's columns.
TABLES = {
    "issue_step": "issue TEXT PRIMARY KEY,step TEXT NOT NULL,label TEXT NOT NULL,since TEXT,"
    "number INTEGER NOT NULL",
    "promise": "id TEXT PRIMARY KEY,what TEXT NOT NULL,by_email TEXT NOT NULL,to_name TEXT NOT NULL,"
    "date TEXT,meeting TEXT,confirmed INTEGER NOT NULL,withdrawn INTEGER NOT NULL,number INTEGER NOT NULL",
    "promise_issue": "issue TEXT NOT NULL,number INTEGER NOT NULL,promise TEXT NOT NULL,"
    "PRIMARY KEY(issue,number)",
    # The newest result of each check on an issue, by when it happened.
    "issue_latest": "issue TEXT NOT NULL,kind TEXT NOT NULL,name TEXT NOT NULL,number INTEGER NOT NULL,"
    "at TEXT NOT NULL,PRIMARY KEY(issue,kind,name)",
}
INDEXES = (
    "CREATE INDEX promise_by_number ON promise(number)",
    "CREATE INDEX promise_by_promiser ON promise(by_email,number)",
    "CREATE INDEX promise_by_receiver ON promise(to_name,number)",
    "CREATE INDEX promise_issue_by_promise ON promise_issue(promise)",
)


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
    values = (data["promise"], data["what"], data["by"], data["to"], data["date"], data["meeting"])
    db.execute(f"INSERT INTO {schema}promise VALUES (?,?,?,?,?,?,?,0,?)", (*values, made, number))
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


def _latest(db: sqlite3.Connection, number: int, issue: str, name: str, kind: str, at: str, schema: str):
    query = f"SELECT at FROM {schema}issue_latest WHERE issue=? AND kind=? AND name=?"
    row = db.execute(query, (issue, kind, name)).fetchone()
    if row and late(row[0], at):
        return
    query = f"INSERT OR REPLACE INTO {schema}issue_latest VALUES (?,?,?,?,?)"
    db.execute(query, (issue, kind, name, number, at))


def _finished(db: sqlite3.Connection, number: int, body: dict, schema: str) -> None:
    if body["issue"]:
        name = str(body["data"].get("name", ""))
        at = body["finished"] or body["received"]
        _latest(db, number, body["issue"]["key"], name, body["kind"], at, schema)


KINDS = {
    "step.moved": _step_moved,
    "promise.proposed": _promised,
    "promise.made": _promised,
    "promise.confirmed": _confirmed,
    "promise.changed": _changed,
    "promise.withdrawn": _withdrawn,
    "test.finished": _finished,
    "ci.finished": _finished,
}


def apply_event(db: sqlite3.Connection, number: int, issue: str, event: dict, schema: str = "") -> None:
    """Bring the tables up to date with one chained row of history: only a test task's result counts."""
    if event.get("kind") == "result" and event.get("state") in ("done", "failed"):
        at = status_updates.utc(event.get("happened_at", event["at"]))
        _latest(db, number, issue, f"task {event['id']}", "test.finished", at, schema)


def apply(db: sqlite3.Connection, number: int, body: dict, schema: str = "") -> None:
    """Bring the tables up to date with one chained entry."""
    if handler := KINDS.get(body["kind"]):
        handler(db, number, body, schema)


def _has(db: sqlite3.Connection, table: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())


def ensure(db: sqlite3.Connection) -> None:
    """Make any table that is missing and fill it from the chain."""
    missing = [name for name in TABLES if not _has(db, name)]
    if not missing:
        return
    for name in TABLES:
        db.execute(f"DROP TABLE IF EXISTS {name}")
        db.execute(f"CREATE TABLE {name}({TABLES[name]})")
    for index in INDEXES:
        db.execute(index)
    query = "SELECT c.number,c.entry,e.feature,e.event FROM chain c LEFT JOIN events e ON e.seq=c.seq"
    for number, entry, issue, event in db.execute(f"{query} ORDER BY c.number").fetchall():
        if entry is None:
            apply_event(db, number, issue, json.loads(event))
        else:
            body = db.execute("SELECT body FROM journal WHERE entry=?", (entry,)).fetchone()[0]
            apply(db, number, json.loads(body))


def start_rebuild(db: sqlite3.Connection) -> None:
    """Make empty copies to build again while checking. They live only as long as the check."""
    for name, columns in TABLES.items():
        db.execute(f"DROP TABLE IF EXISTS temp.{name}")
        db.execute(f"CREATE TEMP TABLE {name}({columns})")


def differs(db: sqlite3.Connection) -> bool:
    """Say whether any table differs from the copy built from the chain, and drop the copies."""
    found = False
    for name in TABLES:
        # A temporary table hides the real one of the same name, so both sides are named in full.
        made = f"SELECT * FROM temp.{name}"
        kept = f"SELECT * FROM main.{name}"
        if db.execute("SELECT 1 FROM main.sqlite_master WHERE name=?", (name,)).fetchone():
            extra = f"SELECT * FROM ({kept} EXCEPT {made})"
            query = f"SELECT 1 FROM (SELECT * FROM ({made} EXCEPT {kept}) UNION ALL {extra}) LIMIT 1"
        else:
            query = f"SELECT 1 FROM temp.{name} LIMIT 1"
        found = found or bool(db.execute(query).fetchone())
    for name in TABLES:
        db.execute(f"DROP TABLE temp.{name}")
    return found
