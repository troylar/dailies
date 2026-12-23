"""What this computer knows about shared servers: connections, unsent changes and saved copies.

It lives beside the local database, in its own private file, so local Dailies never depends on it.
"""

import json
import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .tracker import Error, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS connections(
    project TEXT PRIMARY KEY COLLATE NOCASE,uid TEXT NOT NULL,url TEXT NOT NULL,certificate TEXT NOT NULL,
    key_file TEXT NOT NULL,timeout INTEGER NOT NULL,copies INTEGER NOT NULL,most INTEGER NOT NULL,
    titles INTEGER NOT NULL,added REAL NOT NULL,reached REAL,trouble TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS repositories(
    remote TEXT PRIMARY KEY,project TEXT NOT NULL COLLATE NOCASE) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS issues(
    project TEXT NOT NULL COLLATE NOCASE,key TEXT NOT NULL,title TEXT NOT NULL,
    PRIMARY KEY(project,key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS changes(
    number INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,
    project TEXT NOT NULL COLLATE NOCASE,tool TEXT NOT NULL,arguments TEXT NOT NULL,at REAL NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0,refused TEXT);
CREATE TABLE IF NOT EXISTS copies(
    project TEXT NOT NULL COLLATE NOCASE,request TEXT NOT NULL,answer TEXT NOT NULL,at REAL NOT NULL,
    PRIMARY KEY(project,request)) WITHOUT ROWID;
"""
MOST_COPIES = 500


@dataclass(frozen=True)
class Connection:
    project: str
    uid: str  # The project's permanent ID on the server.
    url: str
    certificate: str  # A certificate file to trust, or empty for the computer's own list.
    key_file: str  # Empty when the key is in the system's key store.
    timeout: int
    copies: bool
    most: int  # How many unsent changes to keep before refusing more.
    titles: bool  # Whether to send the first line and branch of commits.
    added: float
    reached: float | None = None
    trouble: str = ""


@dataclass(frozen=True)
class Change:
    number: int
    id: str
    project: str
    tool: str
    arguments: dict
    at: float
    tries: int
    refused: str | None


def place(path: str) -> Path:
    file = Path(path).expanduser()
    return file.with_name(file.name + "-server")


def exists(path: str) -> bool:
    return path != ":memory:" and place(path).is_file()


class Outbox:
    def __init__(self, path: str, *, create: bool = False):
        file = place(path)
        if create and not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        require(file.is_file(), "This computer is not connected to a server.")
        self.db = sqlite3.connect(file, timeout=8, isolation_level=None)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def _write(self) -> Iterator[None]:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    # Connections

    def connections(self) -> list[Connection]:
        rows = self.db.execute("SELECT * FROM connections ORDER BY project").fetchall()
        return [Connection(*row[:6], bool(row[6]), row[7], bool(row[8]), *row[9:]) for row in rows]

    def connection(self, project: str | None) -> Connection | None:
        wanted = (project or "").casefold()
        return next((row for row in self.connections() if row.project.casefold() == wanted), None)

    def connect(self, row: Connection) -> None:
        old = self.connection(row.project)
        moved = old and (old.url, old.uid) != (row.url, row.uid)
        with self._write():
            if moved or not row.copies:
                self.db.execute("DELETE FROM copies WHERE project=?", (row.project,))
            if moved:
                self.db.execute("DELETE FROM issues WHERE project=?", (row.project,))
            self.db.execute("DELETE FROM connections WHERE project=?", (row.project,))
            values = [getattr(row, name) for name in Connection.__dataclass_fields__]
            self.db.execute("INSERT INTO connections VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", values)

    def disconnect(self, project: str) -> None:
        with self._write():
            for table in ("connections", "repositories", "issues", "changes", "copies"):
                self.db.execute(f"DELETE FROM {table} WHERE project=?", (project,))

    def reached(self, project: str, trouble: str = "", at: float | None = None) -> None:
        self.db.execute(
            "UPDATE connections SET reached=coalesce(?,reached),trouble=? WHERE project=?",
            (at, trouble, project),
        )

    # Repositories and issues, to know which commands belong to a server

    def link(self, remote: str, project: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO repositories VALUES (?,?)", (remote, project))

    def repositories(self, project: str) -> list[str]:
        rows = self.db.execute(
            "SELECT remote FROM repositories WHERE project=? ORDER BY remote", (project,)
        )
        return [remote for (remote,) in rows]

    def repository_project(self, remote: str) -> str | None:
        row = self.db.execute("SELECT project FROM repositories WHERE remote=?", (remote,)).fetchone()
        return row[0] if row else None

    def learn(self, project: str, found: dict[str, str]) -> None:
        with self._write():
            self.db.executemany(
                "INSERT OR REPLACE INTO issues VALUES (?,?,?)",
                [(project, key, title) for key, title in found.items()],
            )

    def holders(self, issue: str) -> set[str]:
        """Return the projects known to have an issue with exactly this key or title."""
        wanted = issue.strip().casefold()
        rows = self.db.execute("SELECT project,key,title FROM issues").fetchall()
        return {project for project, key, title in rows if wanted in (key.casefold(), title.casefold())}

    # Unsent changes

    @staticmethod
    def _change(row: tuple) -> Change:
        return Change(*row[:4], json.loads(row[4]), *row[5:])

    def add(self, row: Connection, tool: str, arguments: dict, uid: str | None = None) -> str:
        uid = uid or str(uuid.uuid4())
        with self._write():
            waiting = self.db.execute(
                "SELECT count(*) FROM changes WHERE project=?", (row.project,)
            ).fetchone()[0]
            require(
                waiting < row.most,
                f"{waiting} changes for {row.project} still wait to be sent. Nothing was saved."
                " Check dailies server status.",
            )
            self.db.execute(
                "INSERT INTO changes(id,project,tool,arguments,at) VALUES (?,?,?,?,?)",
                (uid, row.project, tool, json.dumps(arguments), time.time()),
            )
        return uid

    def next(self, project: str) -> Change | None:
        row = self.db.execute(
            "SELECT * FROM changes WHERE project=? AND refused IS NULL ORDER BY number LIMIT 1", (project,)
        ).fetchone()
        return self._change(row) if row else None

    def changes(self, project: str, *, refused: bool) -> list[Change]:
        rows = self.db.execute(
            "SELECT * FROM changes WHERE project=? AND (refused IS NOT NULL)=? ORDER BY number",
            (project, refused),
        ).fetchall()
        return [self._change(row) for row in rows]

    def tried(self, change: Change) -> int:
        self.db.execute("UPDATE changes SET tries=tries+1 WHERE id=?", (change.id,))
        return change.tries + 1

    def sent(self, id: str) -> None:
        self.db.execute("DELETE FROM changes WHERE id=?", (id,))

    def refuse(self, id: str, reason: str) -> None:
        self.db.execute("UPDATE changes SET refused=? WHERE id=?", (reason, id))

    def settle(self, number: int, *, again: bool) -> Change:
        """Send a refused change again, or drop it."""
        row = self.db.execute(
            "SELECT * FROM changes WHERE number=? AND refused IS NOT NULL", (number,)
        ).fetchone()
        if row is None:
            raise Error(f"There is no refused change {number}.")
        change = self._change(row)
        if again:
            self.db.execute("UPDATE changes SET refused=NULL,tries=0 WHERE number=?", (number,))
        else:
            self.sent(change.id)
        return change

    # Saved copies of answers, for reading without a connection

    def copy(self, row: Connection, request: str, answer: dict) -> None:
        if not row.copies:
            return
        with self._write():
            self.db.execute(
                "INSERT OR REPLACE INTO copies VALUES (?,?,?,?)",
                (row.project, request, json.dumps(answer), time.time()),
            )
            self.db.execute(
                """DELETE FROM copies WHERE project=? AND request NOT IN
                   (SELECT request FROM copies WHERE project=? ORDER BY at DESC LIMIT ?)""",
                (row.project, row.project, MOST_COPIES),
            )

    def copied(self, project: str, request: str) -> tuple[dict, float] | None:
        row = self.db.execute(
            "SELECT answer,at FROM copies WHERE project=? AND request=?", (project, request)
        ).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def forget(self, project: str) -> None:
        """Drop saved work after the server takes access away. Unsent changes stay."""
        with self._write():
            self.db.execute("DELETE FROM copies WHERE project=?", (project,))
            self.db.execute("DELETE FROM issues WHERE project=?", (project,))
