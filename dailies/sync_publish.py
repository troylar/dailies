"""Write chosen projects from this database to a shared folder. Nothing here reads other people's files."""

import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from . import decisions, discussions, privacy, sharing, sources, withdrawals
from .publishing import replace
from .sync_format import (
    FILE,
    FOLDER,
    MANIFEST,
    MAX_MANIFEST,
    SCHEMA,
    TABLES,
    encode_manifest,
    encode_part,
    new_id,
    outgoing,
    parse_manifest,
    sha256,
)
from .team import outside_shared, read_regular
from .tracker import Error, require

PART_ROWS = 1000
PART_BYTES = 4 * 1024 * 1024  # Before compression. A part closes at whichever limit comes first.
HEARTBEAT = 15 * 60  # Seconds. How often an idle computer still says that it is syncing.
# Issues that changed since an event number, through the project index, then only their own events.
CHANGED = """SELECT n.seq FROM summaries s CROSS JOIN events n ON n.feature=s.feature
    WHERE s.project=? AND s.revision>=? AND n.seq>=? AND n.seq<=?"""
KEEP = 60 * 60  # Seconds. Replaced files stay this long for readers with an older manifest.
AHEAD = (
    "The folder has newer updates from this database than this copy has. This happens after a restore, or "
    "when a copy of the database syncs from another computer. Stop the other copy, then run dailies sync restart."
)
UNAVAILABLE = (
    "The shared folder is not available. Your work is saved here and syncs when the folder is back."
)


class Part(NamedTuple):
    kind: str
    number: int
    first: int  # The first and last event number. 0 for other kinds.
    last: int
    closed: int  # A closed part is full. Only a withdrawal changes it.
    digest: str
    size: int


@dataclass
class Scope:
    """What this database syncs, read in one transaction."""

    names: dict[str, str]  # Project ID to name.
    cursors: dict[str, int]
    parts: dict[str, list[Part]]
    held: dict[str, int]  # Issue key to the revision that was checked.


class Hold(Exception):
    """An older entry looks like a credential, so its whole issue stays local."""

    def __init__(self, key: str):
        self.key = key


def available(db: sqlite3.Connection) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_state'").fetchone()
    )


def ensure_tables(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS sync_state(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS sync_projects(
        project TEXT PRIMARY KEY,since REAL NOT NULL,actor TEXT NOT NULL,cursor INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sync_parts(
        project TEXT NOT NULL,kind TEXT NOT NULL,number INTEGER NOT NULL,first INTEGER NOT NULL,
        last INTEGER NOT NULL,closed INTEGER NOT NULL,digest TEXT NOT NULL,size INTEGER NOT NULL,
        PRIMARY KEY(project,kind,number))""")
    db.execute("CREATE TABLE IF NOT EXISTS sync_held(feature TEXT PRIMARY KEY,revision INTEGER NOT NULL)")


def state(db: sqlite3.Connection) -> dict:
    """Return this computer's sync settings and last result. Empty before the first setup."""
    if not available(db):
        return {}
    return {key: json.loads(value) for key, value in db.execute("SELECT key,value FROM sync_state")}


def save(db: sqlite3.Connection, **values) -> None:
    db.executemany(
        "INSERT OR REPLACE INTO sync_state VALUES (?,?)", [(k, json.dumps(v)) for k, v in values.items()]
    )


def read_scope(db: sqlite3.Connection) -> Scope:
    rows = db.execute(
        "SELECT p.id,p.name,s.cursor FROM sync_projects s JOIN project_registry p ON p.id=s.project ORDER BY p.name"
    ).fetchall()
    parts = {uid: [] for uid, _, _ in rows}
    for uid, *part in db.execute(
        "SELECT project,kind,number,first,last,closed,digest,size FROM sync_parts ORDER BY project,kind,number"
    ):
        if uid in parts:
            parts[uid].append(Part(*part))
    return Scope(
        names={uid: name for uid, name, _ in rows},
        cursors={uid: cursor for uid, _, cursor in rows},
        parts=parts,
        held=dict(db.execute("SELECT feature,revision FROM sync_held")),
    )


def write_file(path: Path, raw: bytes) -> None:
    """Show only a finished file, so the folder service never uploads half of one."""
    handle, temporary = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # mkstemp makes a private file. Leave access to the shared folder's own permissions.
        os.chmod(temporary, 0o644)
        replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def own_directory(folder: str, source: str, database: str) -> Path:
    """Return this database's directory. Never create the shared folder itself, which could be unmounted."""
    root = Path(folder)
    require(root.is_dir(), UNAVAILABLE)
    outside_shared(Path(database), root, "Keep the Dailies database outside the shared folder.")
    directory = root
    for name in (FOLDER, source):
        directory = directory / name
        directory.mkdir(exist_ok=True)
        require(not directory.is_symlink(), "Remove the link in the shared folder and sync again.")
    return directory


def check(key: str, *values) -> None:
    try:
        privacy.screen(values, "sync")
    except Error:
        raise Hold(key) from None


class Builder:
    """Turn one read transaction into files. Only changed content is written."""

    def __init__(self, db: sqlite3.Connection, scope: Scope, write: Callable[[bytes], str]):
        self.db, self.scope, self.write = db, scope, write
        self.purge = False  # Something was withdrawn, so replaced files must go now.
        self.synced = {}
        self.names = set(scope.names.values())

    def visible(self, key: str) -> bool:
        """An issue can be mentioned only when it syncs too."""
        if key not in self.synced:
            row = self.db.execute("SELECT project FROM summaries WHERE feature=?", (key,)).fetchone()
            self.synced[key] = bool(row) and row[0] in self.names and key not in self.scope.held
        return self.synced[key]

    def part(self, uid, kind, position, rows, first=0, last=0, closed=0) -> Part:
        raw = encode_part(uid, kind, position, rows)
        return Part(kind, position, first, last, closed, self.write(raw), len(raw))

    def events(self, uid: str, position: int, first: int, last: int | None = None) -> Iterator[Part]:
        """Pack a project's history in order, from one event number up to an optional last one."""
        rows, size, start, seq = [], 0, first, first
        for seq, key, raw, issue in self.db.execute(
            f"""SELECT e.seq,e.feature,e.event,i.id FROM events e LEFT JOIN issue_identities i ON i.first=e.seq
                WHERE e.seq IN ({CHANGED}) ORDER BY e.seq""",
            (self.scope.names[uid], first, first, 2**62 if last is None else last),
        ):
            if key in self.scope.held:
                continue
            event = outgoing(json.loads(raw), self.visible)
            check(key, key, event)
            rows.append([seq, key, event, issue])
            size += len(raw)
            if last is None and (len(rows) >= PART_ROWS or size >= PART_BYTES):
                yield self.part(uid, "events", position, rows, start, seq, 1)
                rows, size, start, position = [], 0, seq + 1, position + 1
        if last is not None:
            yield self.part(uid, "events", position, rows, first, last, 1)
        elif rows:
            yield self.part(uid, "events", position, rows, start, seq)

    def withdrawn(self, uid: str, cursor: int) -> list[int]:
        """Return the event numbers whose text was removed since the last sync."""
        targets = []
        for topic, payload in self.db.execute(
            f"""SELECT json_extract(event,'$.topic'),json_extract(event,'$.payload') FROM events
                WHERE seq IN ({CHANGED}) AND json_extract(event,'$.kind')='record'
                AND json_extract(event,'$.topic') IN (?,?)""",
            (self.scope.names[uid], cursor + 1, cursor + 1, 2**62, withdrawals.TOPIC, decisions.TOPIC),
        ):
            payload = json.loads(payload)
            if topic == withdrawals.TOPIC:
                targets.append(int(payload["target"].rpartition(":")[2]))
            elif payload["action"] == "redacted":
                self.purge = True
        self.purge = self.purge or bool(targets)
        return targets

    def history(self, uid: str, rebuild: bool) -> list[Part]:
        parts = [] if rebuild else [part for part in self.scope.parts[uid] if part.kind == "events"]
        targets = self.withdrawn(uid, self.scope.cursors[uid]) if self.scope.cursors[uid] else []
        if targets:
            for index, part in enumerate(parts):
                if part.closed and any(part.first <= seq <= part.last for seq in targets):
                    [parts[index]] = self.events(uid, part.number, part.first, part.last)
        # The last part grows until it is full.
        tail = parts.pop() if parts and not parts[-1].closed else None
        first = tail.first if tail else parts[-1].last + 1 if parts else 1
        return parts + list(self.events(uid, len(parts), first))

    def tables(self, uid: str) -> Iterator[Part]:
        """Pack decisions and discussions. Every change to them adds an event, so this runs only then."""
        for kind, columns in TABLES.items():
            module = decisions if kind == "decisions" else discussions
            if not module.available(self.db):
                continue
            join = "JOIN messages m ON m.id=t.message" if kind == "message_changes" else ""
            owner = "m.feature" if join else "t.feature"
            fields = ",".join(f"t.{column}" for column in columns)
            rows, position = [], 0
            for key, *row in self.db.execute(
                f"""SELECT {owner},{fields} FROM {kind} t {join} JOIN summaries s ON s.feature={owner}
                    WHERE s.project=? ORDER BY t.rowid""",
                (self.scope.names[uid],),
            ):
                if key in self.scope.held:
                    continue
                check(key, row)
                rows.append(row)
                if len(rows) == PART_ROWS:
                    yield self.part(uid, kind, position, rows)
                    rows, position = [], position + 1
            if rows:
                yield self.part(uid, kind, position, rows)

    def record(self, uid: str) -> Part:
        """Describe the project itself. A local checkout path is never read."""
        db, name = self.db, self.scope.names[uid]
        body = dict(
            created=db.execute("SELECT created FROM project_registry WHERE id=?", (uid,)).fetchone()[0],
            repositories=db.execute(
                "SELECT remote,added,actor FROM project_repositories WHERE project=? ORDER BY remote",
                (uid,),
            ).fetchall(),
            plans=[
                (revision, base, json.loads(plan), *rest)
                for revision, base, plan, *rest in db.execute(
                    """SELECT revision,base,plan,created,author,agent,approved,approver
                       FROM milestone_plans WHERE project=? ORDER BY revision""",
                    (name,),
                )
            ],
            checks=db.execute(
                "SELECT source,checked,failed,reason FROM source_checks WHERE project=? ORDER BY source",
                (uid,),
            ).fetchall()
            if sources.available(db)
            else [],
        )
        privacy.screen((name, body), f"sync of {name}")
        return self.part(uid, "project", 0, [body])

    def project(self, uid: str, files: dict[str, int]) -> tuple[int, list[Part]]:
        """Return how far this project was read, and all parts it now consists of."""
        newest = self.db.execute(
            "SELECT coalesce(max(revision),0) FROM summaries WHERE project=?", (self.scope.names[uid],)
        ).fetchone()[0]
        known = self.scope.parts[uid]
        kept = [part for part in known if part.kind != "project"]
        rebuild = not known or any(files.get(f"{part.digest}.json.gz") != part.size for part in known)
        if not rebuild and newest <= self.scope.cursors[uid]:
            return newest, sorted([self.record(uid), *kept])
        return newest, sorted([self.record(uid), *self.history(uid, rebuild), *self.tables(uid)])


def suspicious(store, key: str) -> bool:
    """Check an issue that was held back before, after somebody changed it."""
    db = store.db
    texts = [event for event in store.read(key).events]
    if decisions.available(db):
        texts += db.execute("SELECT body FROM decisions WHERE feature=?", (key,)).fetchall()
    if discussions.available(db):
        texts += db.execute("SELECT title,body FROM messages WHERE feature=?", (key,)).fetchall()
        texts += db.execute(
            "SELECT c.body,c.reason FROM message_changes c JOIN messages m ON m.id=c.message WHERE m.feature=?",
            (key,),
        ).fetchall()
    try:
        check(key, key, texts)
    except Hold:
        return True
    return False


def review_held(store, scope: Scope) -> bool:
    """Release issues whose suspicious text was withdrawn. Return whether any were released."""
    released = False
    for key, revision in list(scope.held.items()):
        current = store.db.execute("SELECT revision FROM summaries WHERE feature=?", (key,)).fetchone()[0]
        if current != revision:
            if suspicious(store, key):
                scope.held[key] = current
            else:
                del scope.held[key]
                released = True
    return released


def folder_revision(directory: Path, source: str, expected: str | None) -> tuple[bool, int]:
    """Say whether the folder holds exactly what this database wrote last, and the revision found there."""
    try:
        raw = read_regular(directory / MANIFEST, MAX_MANIFEST)
        if raw.decode() == expected:
            return True, 0
        return False, parse_manifest(raw, source)["revision"]
    except (OSError, ValueError):
        # Missing or damaged. This database is the only author, so it can write the file again.
        return False, -1


def publish(store, database: str) -> dict:
    """Bring the folder up to date with this database. The caller holds the sync lock."""
    db = store.db
    sharing.permit(store)
    settings = state(db)
    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
    directory = own_directory(settings["folder"], source, database)
    same, found = folder_revision(directory, source, settings.get("manifest"))
    require(same or found < settings["revision"], AHEAD)
    files = {
        entry.name: entry.stat(follow_symlinks=False).st_size
        for entry in os.scandir(directory)
        if FILE.fullmatch(entry.name)
    }
    written = []

    def write(raw: bytes) -> str:
        digest = sha256(raw)
        file = f"{digest}.json.gz"
        intact = files.get(file) == len(raw)
        if intact and settings.get("fresh"):
            # A restart also repairs files that were damaged without changing their size.
            intact = (directory / file).read_bytes() == raw
        if not intact:
            write_file(directory / file, raw)
            files[file] = len(raw)
            written.append(file)
        return digest

    now = store.clock()
    # A removal that was interrupted is still owed, so that withdrawn text cannot stay in the folder.
    epoch, purge = settings["epoch"], settings.get("purge", False)
    with db:
        db.execute("BEGIN")
        scope = read_scope(db)
        before = (dict(scope.names), {uid: list(parts) for uid, parts in scope.parts.items()})
        fresh = settings.get("fresh", False) or review_held(store, scope)
        while True:
            if fresh:
                # Readers start over with a new epoch, so nothing that left can stay behind.
                epoch, purge = new_id(), True
                scope.parts = {uid: [] for uid in scope.names}
            builder = Builder(db, scope, write)
            try:
                result = {uid: builder.project(uid, files) for uid in scope.names}
                break
            except Hold as held:
                scope.held[held.key] = db.execute(
                    "SELECT revision FROM summaries WHERE feature=?", (held.key,)
                ).fetchone()[0]
                fresh = True
    purge = purge or builder.purge
    changed = fresh or before != (scope.names, {uid: parts for uid, (_, parts) in result.items()})
    changed = changed or settings.get("sent_name") != settings["name"]
    beat = now - settings.get("written", 0) >= HEARTBEAT
    revision, manifest = settings["revision"], settings.get("manifest")
    if changed or beat or manifest is None:
        revision += 1
        body = dict(
            schema=SCHEMA,
            source=source,
            name=settings["name"],
            epoch=epoch,
            revision=revision,
            at=now,
            projects=[
                dict(
                    id=uid, name=name, parts=[[p.kind, p.number, p.digest, p.size] for p in result[uid][1]]
                )
                for uid, name in scope.names.items()
            ],
        )
        manifest = encode_manifest(body).decode()
    with db:
        db.execute("BEGIN IMMEDIATE")
        # Save first. If the manifest is then not written, the next sync sees an older one and repeats it.
        for uid, (cursor, parts) in result.items():
            db.execute("UPDATE sync_projects SET cursor=? WHERE project=?", (cursor, uid))
            if parts != before[1][uid]:
                db.execute("DELETE FROM sync_parts WHERE project=?", (uid,))
                db.executemany(
                    "INSERT INTO sync_parts VALUES (?,?,?,?,?,?,?,?)", [(uid, *p) for p in parts]
                )
        db.execute("DELETE FROM sync_parts WHERE project NOT IN (SELECT project FROM sync_projects)")
        db.execute("DELETE FROM sync_held")
        db.executemany("INSERT INTO sync_held VALUES (?,?)", scope.held.items())
        save(db, epoch=epoch, revision=revision, manifest=manifest, fresh=False, purge=purge, checked=now)
        if revision != settings["revision"]:
            save(db, written=now, sent_name=settings["name"])
    if not same or revision != settings["revision"]:
        write_file(directory / MANIFEST, manifest.encode())
    current = {f"{part.digest}.json.gz" for _, parts in result.values() for part in parts}
    for file in files.keys() - current:
        path = directory / file
        if purge or now - path.stat().st_mtime > KEEP:
            path.unlink(missing_ok=True)
    if purge:
        with db:
            save(db, purge=False)
    return dict(
        result="sent" if changed or not same else "nothing new", files=len(written), held=sorted(scope.held)
    )


def restart(store, database: str) -> None:
    """Make this database the one that writes to its directory, and have readers start over."""
    db = store.db
    settings = state(db)
    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
    _, found = folder_revision(own_directory(settings["folder"], source, database), source, None)
    with db:
        save(db, revision=max(found, settings["revision"]) + 1, fresh=True)
