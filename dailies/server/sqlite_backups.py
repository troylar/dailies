"""Consistent copies of a server's databases, and the checks and changes that a restore needs."""

import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from ..tracker import Error
from .sqlite_store import check_private

ACCESS = "access.db"
NAME = re.compile(r"access\.db|projects/[0-9a-f-]{36}\.db")
PAUSE = 0.005  # Seconds to leave between steps, so that people can keep working.
PAGES = 2000


def _copy(source: Path, target: Path) -> None:
    check_private(source)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    target.touch(mode=0o600)
    with (
        closing(sqlite3.connect(f"{source.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as old,
        closing(sqlite3.connect(target, isolation_level=None)) as new,
    ):
        # Hold one moment of the source, so that people who keep working cannot make the copy start over.
        old.execute("BEGIN")
        old.execute("SELECT count(*) FROM sqlite_master").fetchone()
        old.backup(new, pages=PAGES, sleep=PAUSE)
        new.execute("PRAGMA journal_mode=DELETE")  # Everything in one file.


def copy(folder: Path, target: Path) -> list[str]:
    """Copy every database while the server keeps running, and return their names.

    Access is copied first. A project added a moment later is then an extra file, never a missing one.
    """
    try:
        _copy(folder / ACCESS, target / ACCESS)
        names = [ACCESS]
        for path in sorted((folder / "projects").glob("*.db")):
            name = f"projects/{path.name}"
            if NAME.fullmatch(name):
                _copy(path, target / name)
                names.append(name)
    except (sqlite3.Error, FileNotFoundError) as exc:
        raise Error("The server's data could not be copied. It is busy or damaged.") from exc
    absent = [id for id in project_ids(target / ACCESS) if f"projects/{id}.db" not in names]
    if absent:
        raise Error(f"The data of {len(absent)} projects is missing from the server's folder.")
    return names


def project_ids(access: Path) -> list[str]:
    with closing(sqlite3.connect(access)) as db:
        rows = db.execute("SELECT id FROM projects WHERE removed IS NULL").fetchall()
    return [str(uuid.UUID(row[0])) for row in rows]


def check(folder: Path, names: list[str]) -> None:
    """Refuse copies that SQLite finds damaged, or that lack a project."""
    try:
        for name in names:
            with closing(sqlite3.connect(folder / name)) as db:
                found = db.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if found != "ok":
                raise Error(f"This backup holds a damaged file: {name}.")
        ids = project_ids(folder / ACCESS)
    except (sqlite3.Error, ValueError) as exc:
        raise Error("This backup holds a file that is not a Dailies database.") from exc
    if any(f"projects/{id}.db" not in names for id in ids):
        raise Error("This backup lacks the data of a project.")


def ready(folder: Path, names: list[str]) -> None:
    """Let readers and writers work at the same time again."""
    for name in names:
        with closing(sqlite3.connect(folder / name)) as db:
            db.execute("PRAGMA journal_mode=WAL")
