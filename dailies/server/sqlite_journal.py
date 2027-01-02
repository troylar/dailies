"""Write journal entries, and read a project's history and entries in their one order."""

import json
import sqlite3
import uuid

from .. import status_updates
from ..storage import Store
from ..tracker import require
from . import journal, sqlite_chain, sqlite_visibility

PAGE = 200
TABLE = """CREATE TABLE IF NOT EXISTS journal(
    entry TEXT PRIMARY KEY,kind TEXT NOT NULL,source TEXT NOT NULL,source_id TEXT,body TEXT NOT NULL)"""
# The same result sent twice is one entry.
ONCE = "CREATE UNIQUE INDEX IF NOT EXISTS journal_once ON journal(source,source_id,kind)"
BY_ID = "CREATE INDEX IF NOT EXISTS journal_by_id ON journal(source_id,kind)"
CORRECTS = """CREATE INDEX IF NOT EXISTS journal_corrects ON journal(json_extract(body,'$.corrects'))
    WHERE kind='correction'"""
PROMISE = """CREATE INDEX IF NOT EXISTS journal_promise ON journal(json_extract(body,'$.data.promise'))
    WHERE kind GLOB 'promise.*'"""
STEPS = "CREATE INDEX IF NOT EXISTS journal_steps ON journal(kind) WHERE kind='steps.set'"


def _exists(db: sqlite3.Connection, name: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone())


def add(
    db: sqlite3.Connection, project: str, given: dict, now: float, *, same: tuple[str, ...] = journal.FIELDS
) -> dict:
    """Write one entry inside the caller's write transaction and chain it.

    The same source, ID and kind returns the first entry if the fields named in `same` are equal.
    """
    entry = journal.checked(given)
    db.execute(TABLE)
    db.execute(ONCE)
    db.execute(BY_ID)
    db.execute(CORRECTS)
    db.execute(PROMISE)
    db.execute(STEPS)
    if entry["source_id"]:
        found = db.execute(
            "SELECT body FROM journal WHERE source=? AND source_id=? AND kind=?",
            (entry["source"], entry["source_id"], entry["kind"]),
        ).fetchone()
        if found:
            first = json.loads(found[0])
            require(
                all(first[name] == entry[name] for name in same),
                "This result was already recorded differently. Nothing changed. Add a correction.",
            )
            return first
    if entry["corrects"]:
        target = db.execute(
            "SELECT 1 FROM journal WHERE entry=? UNION ALL"
            " SELECT 1 FROM events WHERE json_extract(event,'$.entry')=? LIMIT 1",
            (entry["corrects"], entry["corrects"]),
        ).fetchone()
        require(target, "There is no entry with that ID to correct.")
    entry = dict(entry, entry=str(uuid.uuid4()), received=status_updates.utc(now))
    # History that has no chain row yet came first, so it is numbered first.
    sqlite_chain.add(db, project)
    db.execute(
        "INSERT INTO journal VALUES (?,?,?,?,?)",
        (entry["entry"], entry["kind"], entry["source"], entry["source_id"], json.dumps(entry)),
    )
    sqlite_chain.add_entry(db, project, entry["entry"])
    return entry


def _numbers(db: sqlite3.Connection, issue: str | None, newest: bool, edge: int, most: int) -> list[int]:
    table, mine, values = ("journal_issue", "issue=? AND ", [issue]) if issue else ("chain", "", [])
    if not _exists(db, table):
        return []
    side, order = ("<", "DESC") if newest else (">", "ASC")
    query = f"SELECT number FROM {table} WHERE {mine}number{side}? ORDER BY number {order} LIMIT ?"
    return [row[0] for row in db.execute(query, (*values, edge, most))]


def corrections(
    db: sqlite3.Connection, viewer: sqlite_visibility.Viewer, entries: list[str]
) -> dict[str, list[str]]:
    """Return which entries were corrected, and by what, oldest first."""
    if not _exists(db, "journal"):
        return {}
    rows = db.execute(
        "SELECT json_extract(j.body,'$.corrects'),j.entry,j.body FROM journal j JOIN chain c ON c.entry=j.entry"
        " WHERE j.kind='correction' AND json_extract(j.body,'$.corrects') IN (SELECT value FROM json_each(?))"
        " ORDER BY c.number",
        (json.dumps(entries),),
    )
    found: dict[str, list[str]] = {}
    for target, entry, body in rows:
        if not sqlite_visibility.hidden(db, viewer, json.loads(body)):
            found.setdefault(target, []).append(entry)
    return found


def _rows(db: sqlite3.Connection, numbers: list[int], newest: bool) -> list[tuple]:
    body = "j.body" if _exists(db, "journal") else "NULL"
    join = " LEFT JOIN journal j ON j.entry=c.entry" if body != "NULL" else ""
    return db.execute(
        f"SELECT c.number,c.seq,e.feature,e.event,{body} FROM chain c"
        f" LEFT JOIN events e ON e.seq=c.seq{join} WHERE c.number IN (SELECT value FROM json_each(?))"
        f" ORDER BY c.number {'DESC' if newest else 'ASC'}",
        (json.dumps(numbers),),
    ).fetchall()


def _visible(
    db: sqlite3.Connection,
    viewer: sqlite_visibility.Viewer,
    issue: str | None,
    newest: bool,
    edge: int,
    most: int,
) -> list[tuple[int, int | None, str, str, dict | None]]:
    """Return up to `most` rows this reader gets, looking past those left out so that no page is short.

    For one issue a hidden entry is left out, because a placeholder would say which issue it is about.
    Otherwise it keeps its place, with nothing in it.
    """
    found: list[tuple] = []
    while len(found) < most:
        numbers = _numbers(db, issue, newest, edge, most)
        if not numbers:
            break
        for number, seq, key, raw, written in _rows(db, numbers, newest):
            if seq is not None:
                found.append((number, seq, key, raw, None))
                continue
            body = json.loads(written)
            if not sqlite_visibility.hidden(db, viewer, body):
                found.append((number, None, None, None, body))
            elif issue is None:
                received = body["received"]
                placeholder = dict(received=received, sentence=sqlite_visibility.HIDDEN, hidden=True)
                found.append((number, None, None, "hidden", placeholder))
        if len(numbers) < most:
            break
        edge = numbers[-1]
    return found[:most]


def read(
    store: Store,
    after: int = 0,
    limit: int = PAGE,
    *,
    viewer: sqlite_visibility.Viewer,
    issue: str | None = None,
    newest: bool = False,
    before: int | None = None,
) -> dict:
    """Return a page of entries, for one issue if its key is given. The caller holds a read transaction.

    Oldest first continues with `after`, newest first with `before`. Numbers only grow, so an entry that
    arrives between two pages moves nothing.
    """
    require(type(after) is int and after >= 0, "Use an entry number of 0 or more.")
    require(before is None or type(before) is int and before >= 1, "Use an entry number of 1 or more.")
    require(type(limit) is int and 1 <= limit <= PAGE, f"Ask for 1 to {PAGE} entries.")
    require(
        not after if newest else before is None,
        "With newest, continue with before. Without it, continue with after.",
    )
    db = store.db
    edge = (before or 2**62) if newest else after
    rows = _visible(db, viewer, issue, newest, edge, limit + 1)
    histories: dict = {}
    entries = []
    for number, seq, key, raw, written in rows[:limit]:
        if raw == "hidden":
            entries.append(dict(number=number, **written))
            continue
        if seq is None:
            found = written
        else:
            if key not in histories:
                detail = dict(key=key, tasks=[])
                store.identify(detail)
                events = db.execute("SELECT seq,event FROM events WHERE feature=? ORDER BY seq", (key,))
                events = [(at, json.loads(event)) for at, event in events]
                histories[key] = store.read(key), dict(key=key, id=detail["issue_id"]), events
            feature, about, events = histories[key]
            earlier = [event for at, event in events if at < seq]
            found = journal.from_event(feature, json.loads(raw), about, earlier)
        entries.append(dict(number=number, **found))
    shown = [row for row in entries if not row.get("hidden")]
    corrected = corrections(db, viewer, [row["entry"] for row in shown if row["entry"]])
    for row in shown:
        row["corrected_by"] = corrected.get(row["entry"], [])
    return dict(entries=entries, next=entries[-1]["number"] if len(rows) > limit else None)
