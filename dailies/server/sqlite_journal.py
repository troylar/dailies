"""Write journal entries, and read a project's history and entries in their one order."""

import json
import sqlite3
from collections.abc import Callable

from .. import status_updates
from ..storage import Store
from ..tracker import require
from . import (
    journal,
    sqlite_chain,
    sqlite_origins,
    sqlite_people,
    sqlite_rows,
    sqlite_times,
    sqlite_visibility,
    stamps,
)

PAGE = 200


def add(
    db: sqlite3.Connection,
    project: str,
    given: dict,
    now: float,
    *,
    same: tuple[str, ...] = tuple(name for name in journal.FIELDS if name != "sent_from"),
    person: Callable[[str], str | None] = lambda email: None,
    sent: tuple[dict, dict] | None = None,
) -> dict:
    """Write one entry inside the caller's write transaction and chain it.

    `person` gives the ID of somebody on this server for their address, which is saved in its place.
    The same source, ID and kind returns the first entry if the fields named in `same` are equal.
    """
    entry = sqlite_people.encode(journal.checked(given), person)
    entry["sent_from"] = sent[1] if sent else None
    sqlite_rows.create(db)
    if entry["source_id"]:
        first = sqlite_rows.find(
            db,
            "j.source_id=? AND j.kind=? AND j.source=?",
            entry["source_id"],
            entry["kind"],
            entry["source"],
        )
        if first:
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
    entry = dict(entry, entry=stamps.new_id(now), received=status_updates.utc(now))
    # History that has no chain row yet came first, so it is numbered first.
    sqlite_chain.add(db, project, sent=sent)
    sqlite_chain.add_entry(db, project, entry)
    return entry


def _numbers(db: sqlite3.Connection, only: list[tuple], newest: bool, edge: int, most: int) -> list[int]:
    """Return the next row numbers. `only` holds (table, column, value) for each way of narrowing."""
    (table, column, value), *rest = only or [("journal", None, None)]
    if not sqlite_rows.has(db, table):
        return []
    side, order = ("<", "DESC") if newest else (">", "ASC")
    wanted, values = [f"a.number{side}?"], [edge]
    if column:
        wanted.append(f"a.{column}=?")
        values.append(value)
    for other, name, needed in rest:
        wanted.append(f"EXISTS(SELECT 1 FROM {other} b WHERE b.{name}=? AND b.number=a.number)")
        values.append(needed)
    condition = " AND ".join(wanted)
    query = f"SELECT a.number FROM {table} a WHERE {condition} ORDER BY a.number {order} LIMIT ?"
    return [row[0] for row in db.execute(query, (*values, most))]


def corrections(
    db: sqlite3.Connection, viewer: sqlite_visibility.Viewer, entries: list[str]
) -> dict[str, list[str]]:
    """Return which entries were corrected, and by what, oldest first."""
    if not sqlite_rows.has(db, "journal"):
        return {}
    rows = db.execute(
        f"SELECT {sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED} WHERE j.kind='correction'"
        " AND json_extract(j.body,'$.corrects') IN (SELECT value FROM json_each(?)) ORDER BY j.number",
        (json.dumps(entries),),
    )
    found: dict[str, list[str]] = {}
    for row in rows:
        body = sqlite_rows.load(*row)
        if not sqlite_visibility.hidden(db, viewer, body):
            found.setdefault(body["corrects"], []).append(body["entry"])
    return found


def _rows(db: sqlite3.Connection, numbers: list[int], newest: bool) -> list[tuple]:
    return db.execute(
        f"SELECT j.number,j.seq,e.feature,e.event,{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
        " LEFT JOIN events e ON e.seq=j.seq WHERE j.number IN (SELECT value FROM json_each(?))"
        f" ORDER BY j.number {'DESC' if newest else 'ASC'}",
        (json.dumps(numbers),),
    ).fetchall()


def _visible(
    db: sqlite3.Connection,
    viewer: sqlite_visibility.Viewer,
    only: list[tuple],
    newest: bool,
    edge: int,
    most: int,
) -> list[tuple[int, int | None, str, str, dict | None]]:
    """Return up to `most` rows this reader gets, looking past those left out so that no page is short.

    When narrowed, a hidden entry is left out, because a placeholder would say what it is about.
    Otherwise it keeps its place, with nothing in it.
    """
    found: list[tuple] = []
    while len(found) < most:
        numbers = _numbers(db, only, newest, edge, most)
        if not numbers:
            break
        for number, seq, key, raw, *columns in _rows(db, numbers, newest):
            if seq is not None:
                found.append((number, seq, key, raw, None))
                continue
            body = sqlite_rows.load(*columns)
            if not sqlite_visibility.hidden(db, viewer, body):
                found.append((number, None, None, None, body))
            elif not only:
                received = body["received"]
                placeholder = dict(received=received, sentence=sqlite_visibility.HIDDEN, hidden=True)
                found.append((number, None, None, "hidden", placeholder))
        if len(numbers) < most:
            break
        edge = numbers[-1]
    return found[:most]


def told(db: sqlite3.Connection, entry: dict) -> dict:
    """Return an entry as a reader gets it: when it happened, how long it took and where it came from."""
    found = sqlite_origins.told(db, dict(entry))
    if "happened" not in found:
        found["happened"], found["happened_unknown"] = journal.happened(found)
    found["seconds"] = sqlite_times.seconds(found.get("started"), found.get("finished"))
    return found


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


def read(
    store: Store,
    after: int = 0,
    limit: int = PAGE,
    *,
    viewer: sqlite_visibility.Viewer,
    issue: str | None = None,
    person: str | None = None,
    branch: str | None = None,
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
    narrowed = (
        (("journal_by", "name", f"b:{branch}"), branch),
        (("journal_issue", "issue", issue), issue),
        (("journal_by", "name", f"p:{person}"), person),
    )
    # The narrowest first: it is the one that is walked.
    only = [narrow for narrow, wanted in narrowed if wanted is not None]
    rows = _visible(db, viewer, only, newest, edge, limit + 1)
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
                histories[key] = store.read(key), dict(key=key, id=detail["issue_id"])
            feature, about = histories[key]
            event = json.loads(raw)
            found = journal.from_event(feature, event, about, _asked(db, key, seq, event))
        entries.append(dict(number=number, **told(db, found)))
    shown = [row for row in entries if not row.get("hidden")]
    corrected = corrections(db, viewer, [row["entry"] for row in shown if row["entry"]])
    for row in shown:
        row["corrected_by"] = corrected.get(row["entry"], [])
    return dict(entries=entries, next=entries[-1]["number"] if len(rows) > limit else None)
