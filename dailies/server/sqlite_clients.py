"""The client view's approved wording, kept in the project's own file."""

import json
import sqlite3
from collections.abc import Callable

from ..tracker import require

TABLE = """CREATE TABLE IF NOT EXISTS server_client_view(
    version INTEGER PRIMARY KEY,view TEXT,at REAL NOT NULL,person TEXT NOT NULL)"""


def latest(db: sqlite3.Connection) -> tuple[int, dict | None]:
    """Return the newest version and its view. The view is None if nothing is shared."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='server_client_view'").fetchone():
        return 0, None
    row = db.execute("SELECT version,view FROM server_client_view ORDER BY version DESC LIMIT 1").fetchone()
    return (row[0], json.loads(row[1]) if row[1] else None) if row else (0, None)


def save(
    db: sqlite3.Connection,
    version: int,
    view: dict | None,
    at: float,
    person: str,
    record: Callable[[], None],
) -> int:
    """Add the next version, unless somebody else saved one since this person looked.

    record writes the log entry. If it fails, nothing changes for clients.
    """
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(TABLE)
        now, _ = latest(db)
        require(now == version, "Somebody else changed the client view. Open it again first.")
        text = json.dumps(view) if view else None
        db.execute("INSERT INTO server_client_view VALUES (?,?,?,?)", (now + 1, text, at, person))
        record()
    return now + 1


def named(db: sqlite3.Connection, words: set[str]) -> set[str]:
    """Return the words that are this project's own issue keys, branches, links or repositories."""
    if not words:
        return set()
    lower = {word.casefold(): word for word in words}
    rows = db.execute(
        """WITH asked(word) AS (SELECT value FROM json_each(?))
           SELECT word FROM asked WHERE word IN (SELECT lower(feature) FROM summaries)
           UNION SELECT word FROM asked WHERE word IN (
               SELECT lower(json_extract(event,'$.payload.data.branch')) FROM events)
           UNION SELECT word FROM asked WHERE word IN (
               SELECT lower(ref.value) FROM events, json_each(events.event,'$.refs') AS ref)""",
        (json.dumps(list(lower)),),
    )
    found = {word for (word,) in rows}
    for (plan,) in db.execute("SELECT plan FROM milestone_plans"):
        found |= lower.keys() & {goal["id"].casefold() for goal in json.loads(plan)}
    for (remote,) in db.execute("SELECT remote FROM project_repositories"):
        parts = remote.casefold().split("/")
        found |= lower.keys() & {remote.casefold(), parts[-1], "/".join(parts[-2:])}
    return {lower[word] for word in found}
