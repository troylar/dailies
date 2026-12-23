"""Remember which local projects moved to a shared server. A project uses folder sync or a server, never both."""

import sqlite3

from .tracker import require

TABLE = """CREATE TABLE IF NOT EXISTS server_projects(
    project TEXT PRIMARY KEY,moved REAL NOT NULL,actor TEXT NOT NULL)"""


def moved(db: sqlite3.Connection, uid: str) -> bool:
    known = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='server_projects'"
    ).fetchone()
    return bool(known and db.execute("SELECT 1 FROM server_projects WHERE project=?", (uid,)).fetchone())


def mark(db: sqlite3.Connection, uid: str, at: float, actor: str) -> bool:
    """Record the move inside the caller's transaction. Return False if it was already recorded."""
    db.execute(TABLE)
    added = db.execute(
        "INSERT INTO server_projects VALUES (?,?,?) ON CONFLICT(project) DO NOTHING", (uid, at, actor)
    )
    return bool(added.rowcount)


def unmark(db: sqlite3.Connection, uid: str) -> None:
    """Take back the mark of a move that did not finish."""
    db.execute("DELETE FROM server_projects WHERE project=?", (uid,))


def refuse_moved(db: sqlite3.Connection, uid: str, name: str) -> None:
    require(not moved(db, uid), f"{name} moved to a shared server. It cannot also sync through a folder.")
