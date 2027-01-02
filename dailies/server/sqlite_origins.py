"""Where updates came from, saved once for each set and covered by the chain through its hash."""

import json
import sqlite3

from . import origins, sqlite_rows


def split(found: dict | None) -> tuple[dict, dict] | None:
    """Return what is saved once and what the update keeps, which points at it by its hash."""
    if not found:
        return None
    shared = {name: found[name] for name in origins.SHARED if name in found}
    own = {name: found[name] for name in origins.OWN if name in found}
    if shared:
        own["set"] = sqlite_rows.context_hash(shared)
    return shared, own


def save(db: sqlite3.Connection, sent: tuple[dict, dict] | None) -> None:
    if sent and sent[0]:
        db.execute(
            "INSERT OR IGNORE INTO origins VALUES (?,?)", (sent[1]["set"], sqlite_rows.compact(sent[0]))
        )


def shared(db: sqlite3.Connection, own: dict) -> dict:
    if "set" not in own:
        return {}
    row = db.execute("SELECT body FROM origins WHERE hash=?", (own["set"],)).fetchone()
    return json.loads(row[0]) if row else {}


def shown(db: sqlite3.Connection, own: dict | None) -> dict | None:
    return None if own is None else origins.shown(shared(db, own), own)


def told(db: sqlite3.Connection, entry: dict) -> dict:
    """Put `from` into an entry that is about to be given to a reader."""
    entry["from"] = shown(db, entry.pop("sent_from", None))
    return entry


def branch(db: sqlite3.Connection, own: dict | None) -> str | None:
    return shared(db, own).get("branch") if own else None


def sound(db: sqlite3.Connection) -> set[str] | None:
    """Return the hashes of the saved sets, or None if one was changed."""
    if not sqlite_rows.has(db, "origins"):
        return set()
    found = set()
    for saved, body in db.execute("SELECT hash,body FROM origins"):
        try:
            if sqlite_rows.context_hash(json.loads(body)) != saved:
                return None
        except (ValueError, TypeError, AttributeError, RecursionError):
            return None
        found.add(saved)
    return found
