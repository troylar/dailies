"""One chain over a server project's history and journal, so that a change made to it later shows.

Every history row and journal entry has a journal row holding a hash of it and of the row before it. The
hash covers the format's version and what the row means, not the bytes it is stored as. Each piece of
text goes into it as its own keyed hash. Someone who can rewrite the whole file can rebuild the chain,
and entries cut off the end leave a shorter chain that still checks. Only a mark saved somewhere else
shows either.

The check rests on the chain alone. The tables made from it are compared and repaired apart from it.
"""

import hashlib
import hmac
import json
import os
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from ..tracker import Error, require
from . import sqlite_backups, sqlite_earlier, sqlite_origins, sqlite_rows, sqlite_state
from .sqlite_store import check_private

START = ""


def _hidden(value: object, key: bytes, path: tuple) -> object:
    """Return the value with every text replaced by a hash that only this place in this row gives."""
    if isinstance(value, str):
        salt = hmac.digest(key, json.dumps(path).encode(), "sha384")
        return [hmac.new(salt, value.encode("utf-8", "surrogatepass"), "sha384").hexdigest()]
    if isinstance(value, dict):
        return {name: _hidden(item, key, (*path, name)) for name, item in value.items()}
    if isinstance(value, list):
        return {"list": [_hidden(item, key, (*path, index)) for index, item in enumerate(value)]}
    return value


def _digest(previous: str, project: str, number: int, ref: int | str, late: int, key: bytes, row) -> str:
    content = _hidden(row, key, ())
    fields = [previous, project, number, ref, late & 1, content]
    if not late & sqlite_rows.EARLIER:
        fields.insert(0, sqlite_rows.FORMAT)
    return hashlib.sha384(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _history(feature: str, event: dict) -> dict:
    return dict(feature=feature, event=sqlite_rows.meaning(event))


def _entry(entry: dict, context: str) -> dict:
    rest = {name: value for name, value in entry.items() if name not in ("actor", "for")}
    return dict(entry=sqlite_rows.meaning(rest), context=context)


def _last(db: sqlite3.Connection) -> tuple[int, str]:
    found = db.execute("SELECT number,hash FROM journal ORDER BY number DESC LIMIT 1").fetchone()
    return found or (0, START)


def _append(db: sqlite3.Connection, project: str, rows: Iterable[tuple], late: int) -> None:
    number, previous = _last(db)
    for seq, feature, event in rows:
        number, key = number + 1, os.urandom(16)
        happened = json.loads(event)
        previous = _digest(previous, project, number, seq, late, key, _history(feature, happened))
        db.execute(
            "INSERT INTO journal(number,seq,late,hash,key) VALUES (?,?,?,?,?)",
            (number, seq, late, previous, key),
        )
        sqlite_state.apply_event(db, number, feature, happened)


def add(
    db: sqlite3.Connection, project: str, first: int | None = None, sent: tuple[dict, dict] | None = None
) -> None:
    """Chain new history inside the transaction that writes it.

    Rows from before `first` that have no chain row were written without one, by an older version or an
    import. They are marked late: the chain shows no change to them since now, not before.
    """
    sqlite_rows.create(db)
    sqlite_origins.save(db, sent)  # Before anything that points at it is chained.
    sqlite_state.ensure(db)
    done = db.execute("SELECT coalesce(max(seq),0) FROM journal WHERE seq IS NOT NULL").fetchone()[0]
    unchained = "SELECT seq,feature,event FROM events WHERE seq>? AND seq<? ORDER BY seq"
    end = first if first is not None else 2**62
    _append(db, project, db.execute(unchained, (done, end)), 1)
    if first is not None:
        new = "SELECT seq,feature,event FROM events WHERE seq>=? ORDER BY seq"
        _append(db, project, db.execute(new, (first,)), 0)


def add_entry(db: sqlite3.Connection, project: str, entry: dict) -> None:
    """Save a journal entry and chain it, inside the transaction that writes it."""
    context, body = sqlite_rows.split(entry)
    sender = sqlite_rows.context_hash(context)
    db.execute(
        "INSERT OR IGNORE INTO contexts(hash,body) VALUES (?,?)", (sender, sqlite_rows.compact(context))
    )
    saved = db.execute("SELECT id FROM contexts WHERE hash=?", (sender,)).fetchone()[0]
    number, previous = _last(db)
    number, key = number + 1, os.urandom(16)
    columns = (entry["entry"], entry["kind"], entry["source"], entry["source_id"])
    # Hashed as it will be read, so that the check hashes the same.
    stored = sqlite_rows.load(*columns, sqlite_rows.compact(context), sqlite_rows.compact(body))
    hashed = _digest(previous, project, number, entry["entry"], 0, key, _entry(stored, sender))
    db.execute(
        "INSERT INTO journal(number,late,hash,key,entry,kind,source,source_id,context,body)"
        " VALUES (?,0,?,?,?,?,?,?,?,?)",
        (number, hashed, key, *columns, saved, sqlite_rows.compact(body)),
    )
    sqlite_state.apply(db, number, stored)


def seal(path: Path, project: str) -> None:
    """Chain whatever has no chain row yet."""
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        add(db, project)


def seal_all(folder: Path) -> None:
    """Chain what was written without a chain, before the server answers anybody."""
    for row in sqlite_backups.projects(folder / sqlite_backups.ACCESS):
        path = folder / "projects" / f"{row['id']}.db"
        try:
            check_private(path)
            seal(path, row["id"])
        except (sqlite3.Error, OSError, Error):
            # One damaged project must not keep the others from being served.
            print(f"dailies-server: could not chain the history of {row['name']}.", flush=True)


def check(path: Path, project: str, seen: str | None = None) -> str | None:
    """Return the mark of a project's history, or None if it does not check."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
            db.execute("BEGIN")
            return verify(db, project, seen)[0]
    except (sqlite3.Error, Error):
        return None


def check_all(folder: Path) -> list[tuple[dict, str | None]]:
    """Check each project in a copy of the data against the last mark its log holds."""
    access = folder / sqlite_backups.ACCESS
    seen = sqlite_backups.marks(access)
    found = []
    for row in sqlite_backups.projects(access):
        path = folder / "projects" / f"{row['id']}.db"
        # A file that is not there could not be copied, which is reported on its own.
        if path.exists():
            found.append((row, check(path, row["id"], seen.get(row["id"]))))
    return found


def _mark(text: str) -> tuple[int, str]:
    number, _, last = text.strip().partition(":")
    empty = (number, last) == ("0", START)
    require(
        number.isdecimal() and (len(last) == 96 or empty),
        "Use the NUMBER:HASH that an earlier check printed.",
    )
    return int(number), last


def verify(db: sqlite3.Connection, project: str, seen: str | None = None) -> tuple[str, int]:
    """Recalculate every hash. Return the newest NUMBER:HASH and how many rows are not chained yet.

    The caller holds a read transaction, so that nothing moves underneath.
    """
    if sqlite_earlier.needed(db):
        # Check a private copy laid out as now, so that a backup made before the upgrade still checks.
        with closing(sqlite3.connect("")) as copy:
            db.backup(copy)
            sqlite_earlier.bring_up(copy)
            return verify(copy, project, seen)
    wanted = _mark(seen) if seen else None
    number, done, previous, history = 0, 0, START, 0
    matched = wanted in (None, (0, START))
    sets = sqlite_origins.sound(db)
    if sqlite_rows.has(db, "journal"):
        rows = db.execute(
            "SELECT j.number,j.seq,j.late,j.hash,j.key,e.feature,e.event,c.hash,"
            f"{sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
            " LEFT JOIN events e ON e.seq=j.seq ORDER BY j.number"
        )
        for found, seq, late, saved, key, feature, event, sender, *columns in rows:
            changed = f"The history was changed at entry {number + 1}."
            require(found == number + 1, changed)
            earlier = bool(late & sqlite_rows.EARLIER)
            try:
                if seq is None and earlier:
                    body = json.loads(columns[5])
                    named = [body["entry"], body["kind"], body["source"], body["source_id"]]
                    require(sender is None and columns[:5] == [*named, None], changed)
                    ref, row, own = columns[0], dict(entry=body), None
                elif seq is None:
                    entry, context, body = columns[0], columns[4], columns[5]
                    require(context is not None and body is not None, changed)
                    require(sqlite_rows.context_hash(json.loads(context)) == sender, changed)
                    loaded = sqlite_rows.load(*columns)
                    ref, row, own = entry, _entry(loaded, sender), loaded["sent_from"]
                else:
                    require(seq > done and event is not None, changed)
                    require(columns == [None] * 6, changed)
                    happened = json.loads(event)
                    row = dict(feature=feature, event=happened) if earlier else _history(feature, happened)
                    ref, done = seq, seq
                    own = happened.get("sent_from")
                    history += 1
                expected = _digest(previous, project, found, ref, late, key, row)
                if own and "set" in own:
                    require(sets is not None and own["set"] in sets, changed)
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                raise Error(changed) from None
            require(saved == expected, changed)
            number, previous = found, saved
            matched = matched or wanted == (number, previous)
    before = db.execute("SELECT count(*) FROM events WHERE seq<=?", (done,)).fetchone()[0]
    require(before == history, "Rows were added to the history without the chain.")
    require(sets is not None, "Where updates came from was changed.")
    require(matched, "The history no longer matches the entry you saved.")
    waiting = db.execute("SELECT count(*) FROM events WHERE seq>?", (done,)).fetchone()[0]
    return f"{number}:{previous}", waiting
