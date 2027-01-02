"""Bring project files from an older format up to date before the server answers anybody.

The server opens projects without changing their format, so a new format would otherwise leave every
project unreadable. Each file is copied first. The server does not start if one cannot be upgraded.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .. import storage
from ..tracker import Error, require
from . import sqlite_backups, sqlite_rows
from .sqlite_store import APPLICATION_ID, BEFORE, SCHEMA_VERSION, check_private, end_access


def version(path: Path) -> int | None:
    """Return the format of a database file, or None if it cannot be read."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
            return db.execute("PRAGMA user_version").fetchone()[0] or None
    except sqlite3.Error:
        return None


def _preview(path: Path) -> bool:
    """Say whether an unreleased preview laid out this file, without changing it."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
            return sqlite_rows.has(db, "chain")
    except sqlite3.Error:
        return False  # A damaged file is reported by health, and left alone.


def access_readable(path: Path) -> bool:
    """Read the access file without changing or upgrading it."""
    try:
        check_private(path)
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=8)) as db:
            application = db.execute("PRAGMA application_id").fetchone()[0]
            current = db.execute("PRAGMA user_version").fetchone()[0]
            whole = db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except (sqlite3.Error, OSError, Error):
        return False
    return whole and (application, current) == (APPLICATION_ID, SCHEMA_VERSION)


def unreadable(folder: Path) -> list[str]:
    """Name each project whose file this version cannot read."""
    try:
        live = sqlite_backups.projects(folder / sqlite_backups.ACCESS)
    except (sqlite3.Error, ValueError):
        return []  # The access file is reported by itself.
    wrong = []
    for project in live:
        path = folder / "projects" / f"{project['id']}.db"
        try:
            check_private(path)
            fine = version(path) == storage.SCHEMA_VERSION and sqlite_backups.sound(path, "quick_check")
            fine = fine and not _preview(path)
        except (OSError, Error):
            fine = False
        if not fine:
            wrong.append(project["name"])
    return wrong


def outdated(folder: Path) -> list[tuple[dict, Path, int]]:
    """List the projects in an older format. A file that cannot be read is reported and left alone."""
    try:
        live = sqlite_backups.projects(folder / sqlite_backups.ACCESS)
    except (sqlite3.Error, ValueError):
        return []  # Opening the access file says what is wrong with it.
    found = []
    for project in live:
        path = folder / "projects" / f"{project['id']}.db"
        if not path.exists():
            continue
        has = version(path)
        if has is None:
            print(f"dailies-server: cannot read {project['name']}. Run dailies-server health.", flush=True)
            continue
        require(
            has <= storage.SCHEMA_VERSION,
            f"A newer version of Dailies made the data for {project['name']}. Update Dailies, or restore"
            " the files from before that upgrade. See the server guide.",
        )
        require(
            not _preview(path),
            f"The server did not start. An unreleased preview of the team server made the file for"
            f" {project['name']}. Nothing was changed. Go back to that preview, or use a new data folder.",
        )
        if has < storage.SCHEMA_VERSION:
            found.append((project, path, has))
    return found


def keep(source: Path, target: Path, clean: Callable[[Path], None] = lambda _: None) -> None:
    """Copy one database without upgrading it. A file still in the older format was never upgraded."""
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    sqlite_backups._copy(source, part)
    clean(part)
    part.replace(target)


def upgrade(folder: Path) -> list[str]:
    """Upgrade every project file that needs it, and return the names of those projects."""
    if not (folder / sqlite_backups.ACCESS).exists():
        return []
    check_private(folder / sqlite_backups.ACCESS)
    old = outdated(folder)
    if not old:
        return []
    copies = folder / BEFORE / f"format-{min(has for _, _, has in old)}-to-{storage.SCHEMA_VERSION}"
    name = "the access file"
    try:
        (folder / BEFORE).mkdir(mode=0o700, exist_ok=True)
        copies.mkdir(mode=0o700, exist_ok=True)
        (copies / "projects").mkdir(mode=0o700, exist_ok=True)
        keep(folder / sqlite_backups.ACCESS, copies / sqlite_backups.ACCESS, end_access)
        for project, path, _ in old:
            name = project["name"]
            keep(path, copies / "projects" / path.name)
            require(sqlite_backups.sound(copies / "projects" / path.name), "The copy is damaged.")
    except (sqlite3.Error, OSError, Error) as exc:
        raise Error(
            f"The server did not start, because {name} could not be copied before its upgrade. Nothing was"
            " changed. Check free disk space and that file, or go back to the version you had."
        ) from exc
    for project, path, _ in old:
        try:
            check_private(path)
            store = storage.Store(path)
            store.db.close()
        except Exception as exc:
            raise Error(
                f"The server did not start. {project['name']} could not be upgraded. The files from before"
                f" are in {copies}. To go back, see the server guide."
            ) from exc
        print(f"dailies-server: upgraded {project['name']}. A copy from before is in {copies}.", flush=True)
    return [project["name"] for project, _, _ in old]
