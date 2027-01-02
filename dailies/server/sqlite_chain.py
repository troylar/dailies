"""One chain over a server project's history and journal, so that a change made to it later shows.

Every history row and journal entry has a chain row holding a hash of it and of the chain row before it. Each piece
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
from . import sqlite_backups, sqlite_state
from .sqlite_store import check_private

TABLE = """CREATE TABLE IF NOT EXISTS chain(
    number INTEGER PRIMARY KEY,seq INTEGER UNIQUE,entry TEXT UNIQUE,key BLOB NOT NULL,
    late INTEGER NOT NULL,hash TEXT NOT NULL)"""
# Which chain numbers belong to each issue, so that one issue is read without looking through the others.
# It is only a way to find rows. The chain does not hash it, so the history check builds it again from
# the chained rows and compares.
ISSUES = """CREATE TABLE IF NOT EXISTS journal_issue(
    issue TEXT NOT NULL,number INTEGER NOT NULL,PRIMARY KEY(issue,number)) WITHOUT ROWID"""
ISSUES_BY_NUMBER = "CREATE INDEX IF NOT EXISTS journal_issue_by_number ON journal_issue(number)"
IN_ISSUE = "INSERT OR IGNORE INTO journal_issue VALUES (?,?)"
# The same, built again while checking. It lives only as long as the check.
REBUILT = "CREATE TEMP TABLE rebuilt(issue TEXT NOT NULL,number INTEGER NOT NULL,PRIMARY KEY(issue,number))"
REBUILT_BY_NUMBER = "CREATE INDEX temp.rebuilt_by_number ON rebuilt(number)"
IN_REBUILT = "INSERT OR IGNORE INTO rebuilt VALUES (?,?)"
# Rows past the end of the chain point at nothing. Like rows cut off the end, only a saved mark shows them.
LISTED = "SELECT issue,number FROM journal_issue WHERE number<=?1"
MADE = "SELECT issue,number FROM rebuilt"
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
    fields = [previous, project, number, ref, late, content]
    return hashlib.sha384(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _last(db: sqlite3.Connection) -> tuple[int, str]:
    found = db.execute("SELECT number,hash FROM chain ORDER BY number DESC LIMIT 1").fetchone()
    return found or (0, START)


def _append(db: sqlite3.Connection, project: str, rows: Iterable[tuple], late: int) -> None:
    number, previous = _last(db)
    for seq, feature, event in rows:
        number, key = number + 1, os.urandom(16)
        happened = json.loads(event)
        row = dict(feature=feature, event=happened)
        previous = _digest(previous, project, number, seq, late, key, row)
        db.execute("INSERT INTO chain VALUES (?,?,NULL,?,?,?)", (number, seq, key, late, previous))
        db.execute(IN_ISSUE, (feature, number))
        sqlite_state.apply_event(db, number, feature, happened)


def add(db: sqlite3.Connection, project: str, first: int | None = None) -> None:
    """Chain new history inside the transaction that writes it.

    Rows from before `first` that have no chain row were written without one, by an older version or an
    import. They are marked late: the chain shows no change to them since now, not before.
    """
    db.execute(TABLE)
    if not _has(db, "journal_issue"):
        _list_anew(db)
    sqlite_state.ensure(db)
    done = db.execute("SELECT coalesce(max(seq),0) FROM chain").fetchone()[0]
    unchained = "SELECT seq,feature,event FROM events WHERE seq>? AND seq<? ORDER BY seq"
    end = first if first is not None else 2**62
    _append(db, project, db.execute(unchained, (done, end)), 1)
    if first is not None:
        new = "SELECT seq,feature,event FROM events WHERE seq>=? ORDER BY seq"
        _append(db, project, db.execute(new, (first,)), 0)


def _list_anew(db: sqlite3.Connection) -> None:
    """Make the list by issue, with whatever an earlier version chained without listing it."""
    db.execute(ISSUES)
    db.execute(ISSUES_BY_NUMBER)
    chained = db.execute(
        "SELECT c.number,c.entry,e.feature FROM chain c LEFT JOIN events e ON e.seq=c.seq ORDER BY c.number"
    ).fetchall()
    for number, entry, feature in chained:
        if entry is None:
            db.execute(IN_ISSUE, (feature, number))
        else:
            body = db.execute("SELECT body FROM journal WHERE entry=?", (entry,)).fetchone()
            _file(db, number, json.loads(body[0]), "journal_issue", IN_ISSUE)


def add_entry(db: sqlite3.Connection, project: str, entry: str) -> None:
    """Chain a journal entry inside the transaction that writes it."""
    number, previous = _last(db)
    number, key = number + 1, os.urandom(16)
    body = json.loads(db.execute("SELECT body FROM journal WHERE entry=?", (entry,)).fetchone()[0])
    hashed = _digest(previous, project, number, entry, 0, key, dict(entry=body))
    db.execute("INSERT INTO chain VALUES (?,NULL,?,?,0,?)", (number, entry, key, hashed))
    _file(db, number, body, "journal_issue", IN_ISSUE)
    sqlite_state.apply(db, number, body)


def _file(db: sqlite3.Connection, number: int, body: dict, table: str, into: str) -> None:
    """List a journal entry under its issue. A correction also goes where the entry it corrects is."""
    if issue := body["issue"]:
        db.execute(into, (issue["key"], number))
    if body["kind"].startswith("promise."):
        # One promise can stand behind several issues, and each of them lists it.
        db.executemany(into, [(key, number) for key in body["data"]["issues"]])
    if not body["corrects"]:
        return
    target = db.execute(
        "SELECT number FROM chain WHERE entry=? UNION ALL SELECT c.number FROM events e"
        " JOIN chain c ON c.seq=e.seq WHERE json_extract(e.event,'$.entry')=? LIMIT 1",
        (body["corrects"], body["corrects"]),
    ).fetchone()[0]
    for (listed,) in db.execute(f"SELECT issue FROM {table} WHERE number=?", (target,)).fetchall():
        db.execute(into, (listed, number))
    moved = body["data"]["set"].get("issue")
    if isinstance(moved, dict) and isinstance(moved.get("key"), str):
        # Whoever reads the issue it moved to sees both what was said and what changed it.
        db.execute(into, (moved["key"], number))
        db.execute(into, (moved["key"], target))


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
    require(number.isdecimal() and len(last) == 96, "Use the NUMBER:HASH that an earlier check printed.")
    return int(number), last


def verify(db: sqlite3.Connection, project: str, seen: str | None = None) -> tuple[str, int]:
    """Recalculate every hash. Return the newest NUMBER:HASH and how many rows are not chained yet.

    The caller holds a read transaction, so that nothing moves underneath.
    """
    wanted = _mark(seen) if seen else None
    number, done, previous = 0, 0, START
    matched = wanted in (None, (0, START))
    journalled = _has(db, "journal")
    entries = 0
    db.execute("DROP TABLE IF EXISTS temp.rebuilt")
    db.execute(REBUILT)
    db.execute(REBUILT_BY_NUMBER)
    sqlite_state.start_rebuild(db)
    if _has(db, "chain"):
        body = "j.body,j.kind,j.source,j.source_id" if journalled else "NULL,NULL,NULL,NULL"
        join = " LEFT JOIN journal j ON j.entry=c.entry" if journalled else ""
        rows = db.execute(
            f"SELECT c.number,c.seq,c.entry,c.late,c.hash,c.key,e.feature,e.event,{body} FROM chain c"
            f" LEFT JOIN events e ON e.seq=c.seq{join} ORDER BY c.number"
        )
        for found, seq, entry, late, saved, key, feature, event, written, *columns in rows:
            changed = f"The history was changed at entry {number + 1}."
            require(found == number + 1, changed)
            try:
                if seq is None:
                    body = json.loads(written)
                    require(columns == [body["kind"], body["source"], body["source_id"]], changed)
                    ref, row, entries = entry, dict(entry=body), entries + 1
                else:
                    require(seq > done and event is not None, changed)
                    ref, row, done = seq, dict(feature=feature, event=json.loads(event)), seq
                expected = _digest(previous, project, found, ref, late, key, row)
            except (ValueError, TypeError, KeyError, RecursionError):
                raise Error(changed) from None
            require(saved == expected, changed)
            try:
                if seq is None:
                    _file(db, found, body, "rebuilt", IN_REBUILT)
                    sqlite_state.apply(db, found, body, "temp.")
                else:
                    db.execute(IN_REBUILT, (feature, found))
                    sqlite_state.apply_event(db, found, feature, row["event"], "temp.")
            except (ValueError, TypeError, KeyError, AttributeError):
                raise Error(changed) from None
            number, previous = found, saved
            matched = matched or wanted == (number, previous)
    before = db.execute("SELECT count(*) FROM events WHERE seq<=?", (done,)).fetchone()[0]
    extra = db.execute("SELECT count(*) FROM journal").fetchone()[0] - entries if journalled else 0
    require(before == number - entries and not extra, "Rows were added to the history without the chain.")
    require(matched, "The history no longer matches the entry you saved.")
    _compare_lists(db, number)
    require(not sqlite_state.differs(db), "What is current no longer matches the entries.")
    waiting = db.execute("SELECT count(*) FROM events WHERE seq>?", (done,)).fetchone()[0]
    return f"{number}:{previous}", waiting


def _compare_lists(db: sqlite3.Connection, last: int) -> None:
    """Refuse a list by issue that hides, adds or moves an entry."""
    listed = LISTED if _has(db, "journal_issue") else "SELECT NULL,NULL WHERE ?1 IS NULL"
    wrong = db.execute(
        f"SELECT min(number) FROM (SELECT * FROM ({MADE} EXCEPT {listed})"
        f" UNION ALL SELECT * FROM ({listed} EXCEPT {MADE}))",
        (last,),
    ).fetchone()[0]
    db.execute("DROP TABLE temp.rebuilt")
    require(wrong is None, f"The list of entries by issue was changed at entry {wrong}.")


def _has(db: sqlite3.Connection, table: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())
