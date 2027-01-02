"""Bring a project written by an earlier version of the team server to the layout used now.

Earlier versions kept the chain and the journal entries in two tables and listed no origins. Every number,
key and hash is kept as it was written, and each moved row is marked so that the history check hashes it
the way it was hashed then. A mark saved before the upgrade therefore still matches.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from ..tracker import require
from . import sqlite_rows

OUTSIDE = (
    "This project's history has entries its chain does not, or the other way round, so it was not upgraded."
    " Restore the project from a backup."
)


def _chained_apart(db: sqlite3.Connection) -> bool:
    return sqlite_rows.has(db, "chain")


def _runs_without_origin(db: sqlite3.Connection) -> bool:
    columns = {row[1] for row in db.execute("PRAGMA table_info(runs)")}
    return bool(columns) and "sent_from" not in columns


def needed(db: sqlite3.Connection) -> bool:
    """Say whether any table is still laid out the earlier way."""
    return _chained_apart(db) or _runs_without_origin(db)


def found(path: Path) -> bool:
    """Say the same of a file, without changing it."""
    with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
        return needed(db)


def _one_table(db: sqlite3.Connection) -> None:
    entries = sqlite_rows.has(db, "journal")
    if entries:
        for index in ("journal_once", "journal_by_id", "journal_corrects"):
            db.execute(f"DROP INDEX IF EXISTS {index}")
        db.execute("ALTER TABLE journal RENAME TO earlier_journal")
    sqlite_rows.create(db)
    db.execute(
        "INSERT INTO journal(number,seq,late,hash,key)"
        " SELECT number,seq,late|?,hash,key FROM chain WHERE entry IS NULL",
        (sqlite_rows.EARLIER,),
    )
    chained = db.execute("SELECT count(*) FROM chain WHERE entry IS NOT NULL").fetchone()[0]
    moved = written = 0
    if entries:
        moved = db.execute(
            "INSERT INTO journal(number,late,hash,key,entry,kind,source,source_id,body)"
            " SELECT c.number,c.late|?,c.hash,c.key,e.entry,e.kind,e.source,e.source_id,e.body"
            " FROM chain c JOIN earlier_journal e ON e.entry=c.entry",
            (sqlite_rows.EARLIER,),
        ).rowcount
        written = db.execute("SELECT count(*) FROM earlier_journal").fetchone()[0]
    require(chained == moved == written, OUTSIDE)
    if entries:
        db.execute("DROP TABLE earlier_journal")
    db.execute("DROP TABLE chain")
    # Made again from the journal, with the other tables of what is current.
    db.execute("DROP TABLE IF EXISTS journal_issue")


def bring_up(db: sqlite3.Connection) -> None:
    """Change the layout inside the caller's write transaction. A failure leaves nothing changed."""
    if _chained_apart(db):
        _one_table(db)
    if _runs_without_origin(db):
        db.execute("ALTER TABLE runs ADD COLUMN sent_from TEXT")
        db.execute("ALTER TABLE runs ADD COLUMN branch TEXT")
        # A run is written with its first entry, so there is a journal to read.
        db.execute(
            "UPDATE runs SET branch=(SELECT json_extract(body,'$.branch') FROM journal"
            " WHERE source_id=runs.run AND kind='test.started')"
        )
