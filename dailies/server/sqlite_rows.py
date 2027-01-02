"""The journal table: one row for each chained thing, history rows and entries alike.

A history row points at its event. An entry keeps here only what is not empty and not said elsewhere in
its row. Who sent it is the same for many entries, so it is saved once in contexts.
"""

import hashlib
import json
import sqlite3

from ..tracker import require
from . import journal, sqlite_people

# The version of what a hash covers. It is part of every hash.
FORMAT = 1
TABLE = """CREATE TABLE IF NOT EXISTS journal(
    number INTEGER PRIMARY KEY,seq INTEGER,late INTEGER NOT NULL,hash TEXT NOT NULL,key BLOB NOT NULL,
    entry TEXT,kind TEXT,source TEXT,source_id TEXT,context INTEGER,body TEXT)"""
CONTEXTS = """CREATE TABLE IF NOT EXISTS contexts(
    id INTEGER PRIMARY KEY,hash TEXT NOT NULL UNIQUE,body TEXT NOT NULL)"""
ORIGINS = """CREATE TABLE IF NOT EXISTS origins(
    hash TEXT PRIMARY KEY,body TEXT NOT NULL) WITHOUT ROWID"""
INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS journal_seq ON journal(seq) WHERE seq IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS journal_entry ON journal(entry) WHERE entry IS NOT NULL",
    # The same result sent twice is one entry. It also finds what one ID already made.
    "CREATE UNIQUE INDEX IF NOT EXISTS journal_once ON journal(source_id,kind,source)"
    " WHERE source_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS journal_corrects ON journal(json_extract(body,'$.corrects'))"
    " WHERE kind='correction'",
    "CREATE INDEX IF NOT EXISTS journal_promise ON journal(json_extract(body,'$.data.promise'))"
    " WHERE kind GLOB 'promise.*'",
    "CREATE INDEX IF NOT EXISTS journal_steps ON journal(kind) WHERE kind='steps.set'",
    "CREATE INDEX IF NOT EXISTS journal_moves ON journal(json_extract(body,'$.issue.key'))"
    " WHERE kind='step.moved'",
)
# What reading an entry needs, from the journal as j and its context as c.
COLUMNS = "j.entry,j.kind,j.source,j.source_id,c.body,j.body"
JOINED = "journal j LEFT JOIN contexts c ON c.id=j.context"
_SEPARATE = ("entry", "kind", "source", "source_id", "actor", "for")


def has(db: sqlite3.Connection, table: str) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())


def refuse_preview(db: sqlite3.Connection) -> None:
    """Files written by an unreleased preview have another layout, and nothing upgrades them."""
    require(
        not has(db, "chain"),
        "This project's file was made by an unreleased preview of the team server. Start a new project.",
    )


def create(db: sqlite3.Connection) -> None:
    refuse_preview(db)
    db.execute(TABLE)
    db.execute(CONTEXTS)
    db.execute(ORIGINS)
    for index in INDEXES:
        db.execute(index)


def _empty(value: object) -> bool:
    return value is None or value in ("", {}, [])


def meaning(value: object) -> object:
    """Return a value as it is hashed: a field that is empty is the same as one that is not there."""
    if isinstance(value, list):
        return [meaning(item) for item in value]
    if not isinstance(value, dict):
        return value
    found = {}
    for name, item in value.items():
        if name == "data" and isinstance(item, dict) and isinstance(item.get("set"), dict):
            # In a correction, naming a field with nothing in it empties that field.
            kept = {field: meaning(new) for field, new in item["set"].items()}
            found[name] = dict(meaning({k: v for k, v in item.items() if k != "set"}), set=kept)
            continue
        item = meaning(item)
        if not _empty(item):
            found[name] = item
    return found


def compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def context_hash(context: dict) -> str:
    return hashlib.sha384(compact([FORMAT, meaning(context)]).encode()).hexdigest()


def split(entry: dict) -> tuple[dict, dict]:
    """Return the sender's context and the rest of the entry, each without what is empty."""
    sender = dict(entry["for"] or {})
    if sender.get("id") and sender.get("email") == sqlite_people.mark(sender["id"]):
        del sender["email"]  # Said by the ID already.
    context = meaning({"actor": entry["actor"], "for": sender})
    body = {k: v for k, v in entry.items() if k not in _SEPARATE and not _empty(v)}
    if body.get("kind_version") == 1:
        del body["kind_version"]
    return context, body


def load(entry: str, kind: str, source: str, source_id: str | None, context: str, body: str) -> dict:
    """Return the whole entry, with every field, from its columns."""
    stored, sender = json.loads(body), json.loads(context)
    columns = dict(kind=kind, source=source, source_id=source_id)
    found = {name: columns.get(name, stored.get(name)) for name in journal.FIELDS}
    actor, person = sender.get("actor", {}), sender.get("for", {})
    found["actor"] = {name: actor.get(name) for name in ("type", "name", "key_id")}
    uid = person.get("id")
    found["for"] = dict(id=uid, email=person.get("email") or (sqlite_people.mark(uid) if uid else None))
    found["kind_version"] = stored.get("kind_version", 1)
    found["data"] = stored.get("data", {})
    return dict(found, entry=entry, received=stored.get("received"))


def find(db: sqlite3.Connection, where: str, *values: object) -> dict | None:
    """Return one entry. `where` is a condition this code writes, never one a caller sends."""
    if not has(db, "journal"):
        return None
    row = db.execute(f"SELECT {COLUMNS} FROM {JOINED} WHERE {where} LIMIT 1", values).fetchone()
    return None if row is None else load(*row)
