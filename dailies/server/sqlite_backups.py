"""Consistent copies of a server's databases, and the checks and changes that a restore needs."""

import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from ..tracker import Error
from . import activity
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


def sound(path: Path, check: str = "integrity_check") -> bool:
    """Say whether a project's file can be read and SQLite finds no damage in it."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
            db.execute("SELECT 1 FROM events LIMIT 1").fetchall()
            return db.execute(f"PRAGMA {check}(1)").fetchone()[0] == "ok"
    except sqlite3.Error:
        return False


def copy(folder: Path, target: Path) -> tuple[list[str], list[dict]]:
    """Copy every database while the server keeps running.

    Return the names of the copies, and each project that could not be copied. One damaged project must
    not leave the others without a backup.

    Access is copied first. A project added a moment later is then an extra file, never a missing one.
    """
    try:
        _copy(folder / ACCESS, target / ACCESS)
        live = projects(target / ACCESS)
    except (sqlite3.Error, ValueError, FileNotFoundError) as exc:
        raise Error("The server's data could not be copied. It is busy or damaged.") from exc
    names = [ACCESS]
    for path in sorted((folder / "projects").glob("*.db")):
        name = f"projects/{path.name}"
        if not NAME.fullmatch(name):
            continue
        try:
            _copy(path, target / name)
            copied = sound(target / name)
        except (sqlite3.Error, OSError, Error):
            copied = False
        if copied:
            names.append(name)
        else:
            (target / name).unlink(missing_ok=True)
    return names, [row for row in live if f"projects/{row['id']}.db" not in names]


def projects(access: Path) -> list[dict]:
    """List the ID and name of each project that was not removed."""
    # Read only, so that looking at a server never makes an empty access file.
    with closing(sqlite3.connect(f"{access.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
        rows = db.execute("SELECT id,name FROM projects WHERE removed IS NULL ORDER BY name").fetchall()
    return [dict(id=str(uuid.UUID(row[0])), name=row[1]) for row in rows]


def marks(access: Path) -> dict[str, str]:
    """Return the last mark the activity log holds for each project's history."""
    wanted = ",".join("?" * len(activity.MARKS))
    # The names come from the constant above; every value is a parameter.
    query = f"SELECT project,detail FROM activity WHERE action IN ({wanted}) AND outcome=? AND detail<>?"
    with closing(sqlite3.connect(f"{access.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
        found = db.execute(f"{query} ORDER BY number", (*activity.MARKS, activity.DONE, activity.START))
        return dict(found.fetchall())


def check(folder: Path, names: list[str], left_out: list[str]) -> None:
    """Refuse copies that SQLite finds damaged, or that lack a project nobody said was left out."""
    try:
        for name in names:
            with closing(sqlite3.connect(folder / name)) as db:
                found = db.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if found != "ok":
                raise Error(f"This backup holds a damaged file: {name}.")
        ids = [row["id"] for row in projects(folder / ACCESS)]
    except (sqlite3.Error, ValueError) as exc:
        raise Error("This backup holds a file that is not a Dailies database.") from exc
    if any(f"projects/{id}.db" not in names and id not in left_out for id in ids):
        raise Error("This backup lacks the data of a project.")


def ready(folder: Path, names: list[str]) -> None:
    """Let readers and writers work at the same time again."""
    for name in names:
        with closing(sqlite3.connect(folder / name)) as db:
            db.execute("PRAGMA journal_mode=WAL")
