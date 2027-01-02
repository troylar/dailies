"""Who may see a promise that nobody has confirmed. Every read that can show one decides it here."""

import json
import sqlite3
from dataclasses import dataclass

# What stands in the journal for an entry this reader may not see yet.
HIDDEN = "Not shown: waiting for somebody to confirm it"


@dataclass(frozen=True)
class Viewer:
    """Who is reading: the person, whether they manage the project, and whether a key asks for them."""

    email: str
    manager: bool
    key: bool


def shows(viewer: Viewer, confirmed: bool, by: str) -> bool:
    """A promise counts once confirmed. Until then only its promiser and a manager see it, signed in."""
    return confirmed or not viewer.key and (viewer.manager or viewer.email.casefold() == by.casefold())


def hidden(db: sqlite3.Connection, viewer: Viewer, body: dict) -> bool:
    """Say whether this reader may not see an entry."""
    while body["kind"] == "correction":
        # A correction says as much as what it corrects, so it is hidden with it.
        target = db.execute("SELECT body FROM journal WHERE entry=?", (body["corrects"],)).fetchone()
        if target is None:
            return False  # It corrects a row of history, which everyone who reads the project sees.
        body = json.loads(target[0])
    if not body["kind"].startswith("promise."):
        return False
    query = "SELECT confirmed,by_email FROM promise WHERE id=?"
    row = db.execute(query, (body["data"]["promise"],)).fetchone()
    return row is None or not shows(viewer, bool(row[0]), row[1])
