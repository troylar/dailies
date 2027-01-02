"""Who may see a promise that nobody has confirmed. Every read that can show one decides it here."""

import sqlite3
from dataclasses import dataclass

from . import sqlite_people, sqlite_rows

# What stands in the journal for an entry this reader may not see yet.
HIDDEN = "Not shown: waiting for somebody to confirm it"


@dataclass(frozen=True)
class Viewer:
    """Who is reading: the person, whether they manage the project, and whether a key asks for them."""

    email: str
    manager: bool
    key: bool
    person: str
    # Somebody who is not on the team. They see only what was promised to them and confirmed.
    outside: bool = False

    @property
    def me(self) -> str:
        """The reader as entries name them."""
        return sqlite_people.mark(self.person)


def decides(viewer: Viewer, by: str) -> bool:
    """Only its promiser or a manager confirms or changes a promise, signed in."""
    return not viewer.key and (viewer.manager or viewer.me == by)


def shows(viewer: Viewer, confirmed: bool, by: str, proposer: str | None) -> bool:
    """A promise counts once confirmed. Until then it is also seen by whoever wrote it, signed in."""
    return confirmed or decides(viewer, by) or not viewer.key and viewer.me == proposer


def reads(viewer: Viewer, confirmed: bool, by: str, proposer: str | None, to: str) -> bool:
    """Say whether this reader may open a promise."""
    if viewer.outside:
        # An address is kept as typed for somebody who had not joined yet.
        return confirmed and to in (viewer.me, viewer.email.casefold())
    return shows(viewer, confirmed, by, proposer)


def hidden(db: sqlite3.Connection, viewer: Viewer, body: dict) -> bool:
    """Say whether this reader may not see an entry."""
    while body["kind"] == "correction":
        # A correction says as much as what it corrects, so it is hidden with it.
        body = sqlite_rows.find(db, "j.entry=?", body["corrects"])
        if body is None:
            return False  # It corrects a row of history, which everyone who reads the project sees.
    if not body["kind"].startswith("promise."):
        return False
    query = "SELECT confirmed,by_email,proposer FROM promise WHERE id=?"
    row = db.execute(query, (body["data"]["promise"],)).fetchone()
    return row is None or not shows(viewer, bool(row[0]), row[1], row[2])
