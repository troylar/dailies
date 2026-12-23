"""What each assistant already sent to a project, so sending it again returns the first answer."""

import hashlib
import json
import sqlite3

from ..tracker import require

TABLE = """CREATE TABLE IF NOT EXISTS server_receipts(
    person TEXT NOT NULL,id TEXT NOT NULL,digest TEXT NOT NULL,answer TEXT NOT NULL,at REAL NOT NULL,
    PRIMARY KEY(person,id)) WITHOUT ROWID"""
FACTS = """CREATE TABLE IF NOT EXISTS server_commits(
    commit_id TEXT PRIMARY KEY,facts TEXT NOT NULL,at REAL NOT NULL) WITHOUT ROWID"""


def digest(tool: str, arguments: dict) -> str:
    return hashlib.sha384(json.dumps([tool, arguments], sort_keys=True).encode()).hexdigest()


def find(db: sqlite3.Connection, person: str, id: str, digest: str) -> dict | None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='server_receipts'").fetchone():
        return None
    row = db.execute(
        "SELECT digest,answer FROM server_receipts WHERE person=? AND id=?", (person, id)
    ).fetchone()
    require(not row or row[0] == digest, "This id was already used for something else. Nothing changed.")
    return json.loads(row[1]) if row else None


def add(
    db: sqlite3.Connection, person: str, id: str, digest: str, answer: dict, now: float, days: int
) -> None:
    """Save the answer inside the caller's transaction, together with the change itself."""
    db.execute(TABLE)
    db.execute("DELETE FROM server_receipts WHERE at<?", (now - days * 86400,))
    db.execute(
        "INSERT INTO server_receipts VALUES (?,?,?,?,?)", (person, id, digest, json.dumps(answer), now)
    )


def keep_commit(db: sqlite3.Connection, commit: str, facts: dict, now: float, days: int) -> None:
    """Remember a rewritten commit whose original has not arrived yet."""
    with db:
        db.execute(FACTS)
        db.execute("DELETE FROM server_commits WHERE at<?", (now - days * 86400,))
        db.execute("INSERT OR REPLACE INTO server_commits VALUES (?,?,?)", (commit, json.dumps(facts), now))


def kept_commit(db: sqlite3.Connection, commit: str) -> dict | None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='server_commits'").fetchone():
        return None
    row = db.execute("SELECT facts FROM server_commits WHERE commit_id=?", (commit,)).fetchone()
    return json.loads(row[0]) if row else None
