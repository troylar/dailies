"""One chain over a server project's history, so that a change made to it later shows.

Every history row has a chain row holding a hash of the row and of the chain row before it. Each piece
of text goes into that hash as its own keyed hash. Someone who can rewrite the whole file can rebuild
the chain, and entries cut off the end leave a shorter chain that still checks. Only a mark saved
somewhere else shows either.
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
from . import sqlite_backups
from .sqlite_store import check_private

TABLE = """CREATE TABLE IF NOT EXISTS chain(
    number INTEGER PRIMARY KEY,seq INTEGER NOT NULL UNIQUE,key BLOB NOT NULL,late INTEGER NOT NULL,
    hash TEXT NOT NULL)"""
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


def _digest(previous: str, project: str, number: int, seq: int, late: int, row: tuple) -> str:
    key, feature, event = row
    content = _hidden(dict(feature=feature, event=json.loads(event)), key, ())
    fields = [previous, project, number, seq, late, content]
    return hashlib.sha384(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _last(db: sqlite3.Connection) -> tuple[int, int, str]:
    found = db.execute("SELECT number,seq,hash FROM chain ORDER BY number DESC LIMIT 1").fetchone()
    return found or (0, 0, START)


def _append(db: sqlite3.Connection, project: str, rows: Iterable[tuple], late: int) -> None:
    number, _, previous = _last(db)
    for seq, feature, event in rows:
        number, key = number + 1, os.urandom(16)
        previous = _digest(previous, project, number, seq, late, (key, feature, event))
        db.execute("INSERT INTO chain VALUES (?,?,?,?,?)", (number, seq, key, late, previous))


def add(db: sqlite3.Connection, project: str, first: int | None = None) -> None:
    """Chain new history inside the transaction that writes it.

    Rows from before `first` that have no chain row were written without one, by an older version or an
    import. They are marked late: the chain shows no change to them since now, not before.
    """
    db.execute(TABLE)
    done = _last(db)[1]
    unchained = "SELECT seq,feature,event FROM events WHERE seq>? AND seq<? ORDER BY seq"
    end = first if first is not None else 2**62
    _append(db, project, db.execute(unchained, (done, end)), 1)
    if first is not None:
        new = "SELECT seq,feature,event FROM events WHERE seq>=? ORDER BY seq"
        _append(db, project, db.execute(new, (first,)), 0)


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


def _mark(text: str) -> tuple[int, str]:
    number, _, last = text.strip().partition(":")
    require(number.isdecimal() and len(last) == 96, "Use the NUMBER:HASH that an earlier check printed.")
    return int(number), last


def verify(db: sqlite3.Connection, project: str, seen: str | None = None) -> tuple[str, int]:
    """Recalculate every hash. Return the newest NUMBER:HASH and how many rows are not chained yet.

    The caller holds a read transaction, so that nothing moves underneath.
    """
    wanted = _mark(seen) if seen else None
    number, done, previous = 0, 0, START
    matched = wanted in (None, (0, START))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='chain'").fetchone():
        rows = db.execute(
            "SELECT c.number,c.seq,c.late,c.hash,c.key,e.feature,e.event FROM chain c"
            " LEFT JOIN events e ON e.seq=c.seq ORDER BY c.number"
        )
        for found, seq, late, saved, key, feature, event in rows:
            changed = f"The history was changed at entry {number + 1}."
            require(found == number + 1 and seq > done and event is not None, changed)
            try:
                expected = _digest(previous, project, found, seq, late, (key, feature, event))
            except (ValueError, TypeError, RecursionError):
                raise Error(changed) from None
            require(saved == expected, changed)
            number, done, previous = found, seq, saved
            matched = matched or wanted == (number, previous)
    before = db.execute("SELECT count(*) FROM events WHERE seq<=?", (done,)).fetchone()[0]
    require(before == number, "Rows were added to the history without the chain.")
    require(matched, "The history no longer matches the entry you saved.")
    waiting = db.execute("SELECT count(*) FROM events WHERE seq>?", (done,)).fetchone()[0]
    return f"{number}:{previous}", waiting
