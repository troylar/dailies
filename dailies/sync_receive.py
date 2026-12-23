"""Keep a local, read-only copy of what each teammate synced. Files from the folder are untrusted data.

Every person gets a separate database beside the local one, with their own event numbers and permanent
IDs. Two issues called WEB-5 therefore never mix, and nothing received can change local work.
"""

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from . import __version__, decisions, discussions, live_board, projects, sources
from .storage import Store
from .sync_format import (
    FOLDER,
    KINDS,
    MANIFEST,
    MAX_MANIFEST,
    TABLES,
    Waiting,
    check_event,
    check_project,
    check_record,
    new_id,
    parse_manifest,
    read_part,
    sha256,
)
from .team import SOURCE, read_regular
from .tracker import Error, require

MAX_PEOPLE = 500
OLD = 60 * 60  # Seconds. An idle computer writes every 15 minutes, so this means it stopped syncing.


def root(database: str) -> Path:
    path = Path(database).expanduser()
    return path.with_name(path.name + "-synced")


def ensure_tables(store, source: str) -> None:
    db = store.db
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS sync_copy(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS sync_received(
            project TEXT NOT NULL,kind TEXT NOT NULL,number INTEGER NOT NULL,digest TEXT NOT NULL,
            PRIMARY KEY(project,kind,number))""")
        db.execute("CREATE TABLE IF NOT EXISTS sync_unreadable(feature TEXT PRIMARY KEY)")
        projects.ensure_tables(db)
        decisions.ensure_table(db)
        discussions.ensure(db)
        sources.ensure_table(db)
        # Issue and note IDs are derived from the source, so they match on every computer.
        db.execute("UPDATE metadata SET value=? WHERE key='source'", (source,))


def describe(path: Path) -> dict | None:
    """Read what a local copy holds, without opening it for writing."""
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = {key: json.loads(value) for key, value in db.execute("SELECT key,value FROM sync_copy")}
        row["unreadable"] = [key for (key,) in db.execute("SELECT feature FROM sync_unreadable ORDER BY 1")]
        counts = dict(db.execute("SELECT project,count(*) FROM summaries GROUP BY project"))
    row["projects"] = [dict(project=name, issues=counts.get(name, 0)) for name in row["projects"]]
    return row


def people(database: str) -> list[dict]:
    """List everyone whose work was received, by name."""
    rows = []
    for path in root(database).glob("*.db"):
        if SOURCE.fullmatch(path.stem):
            rows.append(dict(describe(path), id=path.stem))
    return sorted(rows, key=lambda row: (row["name"].casefold(), row["id"]))


def find(database: str, wanted: str) -> dict:
    """Choose one person by name, or by the start of their ID when two share a name."""
    rows = people(database)
    fold = wanted.casefold()
    found = [row for row in rows if row["name"].casefold() == fold]
    if len(found) != 1 and len(fold) >= 4:
        found = [row for row in rows if row["id"].startswith(fold)] or found
    require(found, f"Nothing received from {wanted}. Run dailies sync status.")
    require(
        len(found) == 1,
        f"{wanted} syncs from more than one computer. Use an ID: "
        + ", ".join(
            f"{row['id'][:8]} ({', '.join(p['project'] for p in row['projects'])})" for row in found
        ),
    )
    return found[0]


class Copy:
    """Apply one manifest to one person's local copy, inside the caller's transaction."""

    def __init__(self, store, directory: Path):
        self.store, self.db, self.directory = store, store.db, directory
        self.waiting = 0
        self.damaged = []
        self.received = {
            (project, kind, number): digest
            for project, kind, number, digest in self.db.execute(
                "SELECT project,kind,number,digest FROM sync_received"
            )
        }
        self.unreadable = {key for (key,) in self.db.execute("SELECT feature FROM sync_unreadable")}

    def load(self, project: str, part: list, check) -> list | None:
        """Return checked rows, or None when this file cannot be used now."""
        try:
            return check(read_part(self.directory, project, part))
        except Waiting:
            self.waiting += 1
        except (Error, RecursionError):
            self.damaged.append(f"{part[2]}.json.gz")
        return None

    def project(self, project: dict) -> None:
        uid, title = project["id"], project["name"]
        parts = defaultdict(list)
        for part in project["parts"]:
            if self.received.get((uid, part[0], part[1])) != part[2]:
                parts[part[0]].append(part)
        # Everything after a missing file waits. Later history needs what came before it, and decisions and
        # discussions need their issue. A part that is skipped here would otherwise never be looked at again.
        blocked = False
        for kind in KINDS:
            touched = set()
            for part in sorted(parts[kind], key=lambda part: part[1]):
                if blocked:
                    self.waiting += 1
                    continue
                if kind == "project":
                    rows = self.load(uid, part, lambda rows: check_project(rows, title))
                elif kind == "events":
                    rows = self.load(uid, part, lambda rows: [check_event(row) for row in rows])
                else:
                    rows = self.load(
                        uid, part, lambda rows, kind=kind: [check_record(kind, r) for r in rows]
                    )
                if rows is None:
                    blocked = kind != "project"
                    continue
                if kind == "project":
                    self.record(uid, title, rows)
                elif kind == "events":
                    touched |= self.events(rows)
                else:
                    self.table(kind, rows)
                self.db.execute(
                    "INSERT OR REPLACE INTO sync_received VALUES (?,?,?,?)", (uid, kind, part[1], part[2])
                )
            for key in sorted(touched):
                self.replay(key, title)

    def record(self, uid: str, title: str, body: dict) -> None:
        db = self.db
        db.execute(
            "INSERT OR REPLACE INTO project_registry VALUES (?,?,?,NULL,'Sync')",
            (uid, title, body["created"]),
        )
        db.execute("DELETE FROM project_repositories WHERE project=?", (uid,))
        db.executemany(
            "INSERT OR REPLACE INTO project_repositories VALUES (?,?,?,?,'Sync',NULL)",
            [(remote, uid, added, actor) for remote, added, actor in body["repositories"]],
        )
        db.execute("DELETE FROM milestone_plans WHERE project=?", (title,))
        db.executemany(
            "INSERT OR REPLACE INTO milestone_plans VALUES (?,?,?,?,?,?,?,?,?)",
            [(title, row[0], row[1], json.dumps(row[2]), *row[3:]) for row in body["plans"]],
        )
        db.execute("DELETE FROM source_checks WHERE project=?", (uid,))
        db.executemany(
            "INSERT OR REPLACE INTO source_checks VALUES (?,?,?,?,?)",
            [(uid, *row) for row in body["checks"]],
        )

    def events(self, rows: list) -> set[str]:
        """Store history entries and return the issues that changed."""
        rows = [row for row in rows if row[1] not in self.unreadable]
        known = dict(
            self.db.execute(
                "SELECT seq,event FROM events WHERE seq IN (SELECT value FROM json_each(?))",
                (json.dumps([row[0] for row in rows]),),
            )
        )
        changed = []
        for seq, key, event, issue in rows:
            raw = json.dumps(event)
            if known.get(seq) != raw:
                changed.append((seq, key, raw))
                if issue:
                    self.db.execute("INSERT OR REPLACE INTO issue_identities VALUES (?,?)", (seq, issue))
        self.db.executemany("INSERT OR REPLACE INTO events VALUES (?,?,?)", changed)
        return {key for _, key, _ in changed}

    def replay(self, key: str, title: str) -> None:
        """Rebuild one issue. If its entries do not fit together, leave the whole issue out and say so."""
        db = self.db
        seq = db.execute("SELECT max(seq) FROM events WHERE feature=?", (key,)).fetchone()[0]
        try:
            feature = self.store.read(key)
            require(
                feature.key == key and feature.project == title, "Issue does not belong to this project."
            )
            live_board.finished(feature)
            self.store.publish(feature, seq)
        except Exception:  # Any failure here comes from received data, and must not stop other issues.
            db.execute("DELETE FROM events WHERE feature=?", (key,))
            db.execute("DELETE FROM summaries WHERE feature=?", (key,))
            db.execute("INSERT OR REPLACE INTO sync_unreadable VALUES (?)", (key,))
            self.unreadable.add(key)

    def table(self, kind: str, rows: list) -> None:
        """Store decisions or discussions of issues that were received."""
        columns = list(TABLES[kind])
        owner = "SELECT 1 FROM messages WHERE id=?" if kind == "message_changes" else None
        owner = owner or "SELECT 1 FROM summaries WHERE feature=?"
        position = 0 if kind == "message_changes" else 1
        self.db.executemany(
            f"INSERT OR REPLACE INTO {kind}({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
            [row for row in rows if self.db.execute(owner, (row[position],)).fetchone()],
        )


def apply(path: Path, directory: Path, manifest: dict, digest: str, now: float) -> dict:
    """Bring one local copy up to a manifest. Files that are missing are picked up by a later sync."""
    store = Store(path)
    with closing(store.db) as db:
        ensure_tables(store, manifest["source"])
        with db:
            db.execute("BEGIN IMMEDIATE")
            copy = Copy(store, directory)
            for project in manifest["projects"]:
                copy.project(project)
            values = dict(
                name=manifest["name"],
                epoch=manifest["epoch"],
                revision=manifest["revision"],
                at=manifest["at"],
                projects=[project["name"] for project in manifest["projects"]],
                digest=digest,
                reader=__version__,
                received=now,
                waiting=copy.waiting,
                damaged=copy.damaged,
            )
            db.executemany(
                "INSERT OR REPLACE INTO sync_copy VALUES (?,?)",
                [(k, json.dumps(v)) for k, v in values.items()],
            )
    return values


def receive(database: str, directory: Path, now: float) -> dict:
    """Read one person's directory. Return what happened, never raising for bad or missing files."""
    source = directory.name
    path = root(database) / f"{source}.db"
    known = describe(path)
    row = dict(id=source, name=known["name"] if known else None, result="nothing new", reason=None)
    try:
        raw = read_regular(directory / MANIFEST, MAX_MANIFEST)
    except (OSError, Error):
        return dict(row, result="waiting", reason="Their list of files has not arrived yet.")
    try:
        manifest = parse_manifest(raw, source)
    except Error as error:
        return dict(row, result="skipped", reason=str(error))
    row["name"] = manifest["name"]
    digest = sha256(raw)
    if known and manifest["revision"] < known["revision"]:
        return dict(row, name=known["name"], reason="An older file arrived late and was ignored.")
    current = known and (known["epoch"], known["reader"]) == (manifest["epoch"], __version__)
    if current and known["digest"] == digest and not known["waiting"] and not known["damaged"]:
        return row
    if current:
        values = apply(path, directory, manifest, digest, now)
    else:
        # Start over beside the old copy, which stays readable until the new one is complete.
        fresh = path.with_name(f".{new_id()}.db")
        try:
            values = apply(fresh, directory, manifest, digest, now)
            if not known:
                fresh.replace(path)
            elif not (values["waiting"] or values["damaged"]):
                # Copy inside a transaction. Replacing the file could break somebody reading it now.
                with (
                    closing(sqlite3.connect(fresh)) as new,
                    closing(sqlite3.connect(path, timeout=8)) as old,
                ):
                    new.backup(old)
        finally:
            for suffix in ("", "-wal", "-shm"):
                Path(str(fresh) + suffix).unlink(missing_ok=True)
    if values["damaged"]:
        count = len(values["damaged"])
        reason = f"{count} damaged file{'' if count == 1 else 's'} skipped: {values['damaged'][0]}"
        return dict(row, result="skipped", reason=reason)
    if values["waiting"]:
        count = values["waiting"]
        return dict(row, result="waiting", reason=f"{count} file{'' if count == 1 else 's'} not here yet.")
    return dict(row, result="updated")


def receive_all(database: str, folder: str, own: str, now: float) -> list[dict]:
    """Read everyone else's directories. One person's bad file never stops the others."""
    shared = Path(folder) / FOLDER
    require(shared.is_dir(), "The shared folder is not available.")
    found = sorted(
        path
        for path in shared.iterdir()
        if SOURCE.fullmatch(path.name) and path.name != own and path.is_dir() and not path.is_symlink()
    )
    require(len(found) <= MAX_PEOPLE, f"More than {MAX_PEOPLE} people share this folder.")
    if found:
        root(database).mkdir(mode=0o700, parents=True, exist_ok=True)
    return [receive(database, path, now) for path in found]
