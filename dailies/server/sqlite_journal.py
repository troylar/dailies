"""Write journal entries, and read a project's history and entries in their one order."""

import json
import sqlite3
import uuid

from .. import status_updates
from ..storage import Store
from ..tracker import require
from . import journal, sqlite_chain

PAGE = 200
TABLE = """CREATE TABLE IF NOT EXISTS journal(
    entry TEXT PRIMARY KEY,kind TEXT NOT NULL,source TEXT NOT NULL,source_id TEXT,body TEXT NOT NULL)"""
# The same result sent twice is one entry.
ONCE = "CREATE UNIQUE INDEX IF NOT EXISTS journal_once ON journal(source,source_id,kind)"


def _exists(db: sqlite3.Connection, name: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone())


def add(db: sqlite3.Connection, project: str, given: dict, now: float) -> dict:
    """Write one entry inside the caller's write transaction and chain it.

    The same source, ID and kind with the same content returns the first entry.
    """
    entry = journal.checked(given)
    db.execute(TABLE)
    db.execute(ONCE)
    if entry["source_id"]:
        found = db.execute(
            "SELECT body FROM journal WHERE source=? AND source_id=? AND kind=?",
            (entry["source"], entry["source_id"], entry["kind"]),
        ).fetchone()
        if found:
            first = json.loads(found[0])
            require(
                all(first[name] == entry[name] for name in journal.FIELDS),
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


def _asked(db: sqlite3.Connection, key: str, seq: int, event: dict) -> list[dict]:
    """Return the question that an answer replies to, without reading the rest of the history."""
    if not event.get("answer"):
        return []
    found = db.execute(
        "SELECT event FROM events WHERE feature=? AND seq<? AND json_extract(event,'$.id')=?"
        " AND json_extract(event,'$.state')='waiting' ORDER BY seq DESC LIMIT 1",
        (key, seq, event["id"]),
    ).fetchone()
    return [json.loads(found[0])] if found else []


def read(store: Store, after: int = 0, limit: int = PAGE) -> dict:
    """Return entries numbered above `after`, oldest first. The caller holds a read transaction."""
    require(type(after) is int and after >= 0, "Use an entry number of 0 or more.")
    require(type(limit) is int and 1 <= limit <= PAGE, f"Ask for 1 to {PAGE} entries.")
    db = store.db
    if not _exists(db, "chain"):
        return dict(entries=[], next=None)
    body = "j.body" if _exists(db, "journal") else "NULL"
    join = " LEFT JOIN journal j ON j.entry=c.entry" if body != "NULL" else ""
    rows = db.execute(
        f"SELECT c.number,c.seq,e.feature,e.event,{body} FROM chain c"
        f" LEFT JOIN events e ON e.seq=c.seq{join} WHERE c.number>? ORDER BY c.number LIMIT ?",
        (after, limit + 1),
    ).fetchall()
    histories: dict = {}
    entries = []
    for number, seq, key, raw, written in rows[:limit]:
        if seq is None:
            found = json.loads(written)
        else:
            if key not in histories:
                detail = dict(key=key, tasks=[])
                store.identify(detail)
                histories[key] = store.read(key), dict(key=key, id=detail["issue_id"])
            feature, issue = histories[key]
            event = json.loads(raw)
            found = journal.from_event(feature, event, issue, _asked(db, key, seq, event))
        entries.append(dict(number=number, **found))
    return dict(entries=entries, next=entries[-1]["number"] if len(rows) > limit else None)
