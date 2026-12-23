"""Who may do what on a Dailies server: people, project roles, assistant keys and the activity log.

Nothing here listens on a network. The records live in their own file beside the workspace, so a
query against project data can never reach a key or a role. Every decision goes through `decide`,
which refuses anything it does not recognize.
"""

import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import policy, privacy
from .tracker import Error, require

VERSION = 1
MAX_NAME = 60
DAY = 86400
MAX_KEY_DAYS = 365
KEY_PREFIX = "dailies"
USE_INTERVAL = 3600  # Record a busy key once an hour, not once for every request.
PAGE = 100

VIEW, CLIENT_VIEW, CHANGE, APPROVE, PEOPLE = "view", "client view", "change", "approve", "people"
ACTIONS = frozenset((VIEW, CLIENT_VIEW, CHANGE, APPROVE, PEOPLE))
# What each role allows on one project. An owner may do everything on every project.
ROLES = {
    "manager": ACTIONS,
    "member": frozenset((VIEW, CLIENT_VIEW, CHANGE)),
    "client": frozenset((CLIENT_VIEW,)),
}
# An assistant never approves a plan or changes who has access, whoever made its key.
KEY_ACTIONS = frozenset((VIEW, CLIENT_VIEW, CHANGE))
GRANTED_BY_MANAGER = ("member", "client")

# One answer for a missing project and a hidden one, so a refusal never confirms a name.
NO_PROJECT = "Project not found."
NOT_ALLOWED = "You do not have permission to do that."
BAD_KEY = "This key does not work. Ask the server's owner for a new one."
START = 'No people yet. Add yourself first: dailies server add-person "Your name" --owner'

TABLES = (
    """CREATE TABLE people(
        id TEXT PRIMARY KEY,name TEXT NOT NULL COLLATE NOCASE,owner INTEGER NOT NULL,
        created REAL NOT NULL,removed REAL)""",
    "CREATE UNIQUE INDEX current_people ON people(name) WHERE removed IS NULL",
    """CREATE TABLE members(
        person TEXT NOT NULL REFERENCES people(id),project TEXT NOT NULL,role TEXT NOT NULL,
        since REAL NOT NULL,PRIMARY KEY(person,project)) WITHOUT ROWID""",
    "CREATE INDEX members_by_project ON members(project,person)",
    """CREATE TABLE keys(
        id TEXT PRIMARY KEY,person TEXT NOT NULL REFERENCES people(id),name TEXT NOT NULL,
        secret BLOB NOT NULL,change INTEGER NOT NULL,created REAL NOT NULL,expires REAL NOT NULL,
        canceled REAL,used REAL)""",
    "CREATE INDEX keys_by_person ON keys(person,created)",
    """CREATE TABLE key_projects(
        key TEXT NOT NULL REFERENCES keys(id),project TEXT NOT NULL,
        PRIMARY KEY(key,project)) WITHOUT ROWID""",
    "CREATE TABLE log(seq INTEGER PRIMARY KEY,entry TEXT NOT NULL,chain BLOB NOT NULL)",
    """CREATE TRIGGER log_is_final BEFORE UPDATE ON log
        BEGIN SELECT RAISE(ABORT,'The log cannot be changed.'); END""",
    """CREATE TRIGGER log_is_kept BEFORE DELETE ON log
        BEGIN SELECT RAISE(ABORT,'The log cannot be changed.'); END""",
)


class Refused(Error):
    """The caller may not do this. The refusal is already in the activity log."""


@dataclass(frozen=True)
class Caller:
    """Someone who has proven who they are. Rights are looked up again for every decision."""

    person: str
    name: str
    key: str | None = None
    key_name: str | None = None


def location(database: str) -> Path:
    path = Path(database).expanduser()
    return path.with_name(path.name + "-access")


def connect(path: Path, *, create: bool = False) -> sqlite3.Connection:
    """Open the access records. Only an explicit first person creates them."""
    if create and not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600)
    require(path.exists(), START)
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True, timeout=8)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        require(version <= VERSION, "These access records need a newer version of Dailies.")
        if not version:
            with writing(db):
                # Another command may have created the tables while this one waited.
                if not db.execute("PRAGMA user_version").fetchone()[0]:
                    for statement in TABLES:
                        db.execute(statement)
                    db.execute(f"PRAGMA user_version={VERSION}")
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def writing(db: sqlite3.Connection) -> Iterator[None]:
    """Hold the writer lock from the first check to the last change."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


# --- Activity log ---


def link(previous: bytes, entry: str) -> bytes:
    return hashlib.sha384(previous + entry.encode()).digest()


def record(db: sqlite3.Connection, at: float, who: str, event: str, **detail) -> None:
    """Append one entry. Each one is tied to the entry before it. Caller holds the writer lock."""
    last = db.execute("SELECT seq,chain FROM log ORDER BY seq DESC LIMIT 1").fetchone() or (0, b"")
    fields = dict(at=at, who=who, event=event, **{k: v for k, v in detail.items() if v is not None})
    entry = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    db.execute("INSERT INTO log VALUES (?,?,?)", (last[0] + 1, entry, link(last[1], entry)))


def entries(db: sqlite3.Connection, before: int | None = None, limit: int = PAGE) -> list[dict]:
    rows = db.execute(
        "SELECT seq,entry FROM log WHERE seq<? ORDER BY seq DESC LIMIT ?",
        (2**63 - 1 if before is None else before, limit),
    )
    return [dict(json.loads(entry), seq=seq) for seq, entry in rows]


def check_log(db: sqlite3.Connection) -> dict:
    """Recalculate the chain. Keep the final code elsewhere to also notice removed newest entries."""
    previous, count = b"", 0
    for seq, entry, chain in db.execute("SELECT seq,entry,chain FROM log ORDER BY seq"):
        previous = link(previous, entry)
        if seq != count + 1 or not hmac.compare_digest(previous, chain):
            return dict(ok=False, entries=count, problem=count + 1, code=None)
        count = seq
    return dict(ok=True, entries=count, problem=None, code=previous.hex())


# --- Decisions ---


def allowed(db: sqlite3.Connection, caller: Caller, project: str, now: float) -> frozenset:
    """List what a caller may do on a project now. Unknown people, roles and keys may do nothing."""
    person = db.execute(
        "SELECT owner FROM people WHERE id=? AND removed IS NULL", (caller.person,)
    ).fetchone()
    if not person:
        return frozenset()
    if person[0]:
        actions = ACTIONS
    else:
        row = db.execute(
            "SELECT role FROM members WHERE person=? AND project=?", (caller.person, project)
        ).fetchone()
        actions = ROLES.get(row[0], frozenset()) if row else frozenset()
    if caller.key is None:
        return actions
    key = db.execute(
        """SELECT k.change FROM keys k JOIN key_projects p ON p.key=k.id
           WHERE k.id=? AND k.person=? AND p.project=? AND k.canceled IS NULL AND k.expires>?""",
        (caller.key, caller.person, project, now),
    ).fetchone()
    if not key:
        return frozenset()
    return actions & (KEY_ACTIONS if key[0] else KEY_ACTIONS - {CHANGE})


def decide(db: sqlite3.Connection, caller: Caller, action: str, project: str | None, now: float) -> None:
    """Allow one action on one project, or log the refusal and raise. The default answer is no."""
    rights = allowed(db, caller, project, now) if project else frozenset()
    if action in rights:
        return
    with writing(db):
        record(db, now, caller.name, "refused", action=action, project=project, key=caller.key_name)
    raise Refused(NOT_ALLOWED if rights else NO_PROJECT)


# --- People and roles ---


def find(db: sqlite3.Connection, name: str) -> tuple[str, str, int]:
    row = db.execute(
        "SELECT id,name,owner FROM people WHERE name=? AND removed IS NULL", (name,)
    ).fetchone()
    require(row, f"Nobody named {name} is on this server.")
    return row


def another_owner(db: sqlite3.Connection, person: str) -> None:
    row = db.execute(
        "SELECT 1 FROM people WHERE owner=1 AND removed IS NULL AND id<>? LIMIT 1", (person,)
    ).fetchone()
    require(row, "This is the only owner. Add another owner first.")


def add_person(db: sqlite3.Connection, name: str, owner: bool, by: str, now: float) -> str:
    """Add someone who can see nothing yet, or an owner. The first person has to be an owner."""
    require(
        policy.label(name) and len(name) <= MAX_NAME, f"Use a name of 1 to {MAX_NAME} printable characters."
    )
    privacy.screen(name, "person name")
    with writing(db):
        require(owner or db.execute("SELECT 1 FROM people LIMIT 1").fetchone(), START)
        require(
            not db.execute("SELECT 1 FROM people WHERE name=? AND removed IS NULL", (name,)).fetchone(),
            f"{name} is already on this server.",
        )
        uid = str(uuid.uuid4())
        db.execute("INSERT INTO people VALUES (?,?,?,?,NULL)", (uid, name, int(owner), now))
        record(db, now, by, "person added", person=name, role="owner" if owner else None)
    return uid


def remove_person(db: sqlite3.Connection, name: str, by: str, now: float) -> dict:
    """Take away every role and key at once. The person's earlier work and log entries stay."""
    with writing(db):
        uid, name, owner = find(db, name)
        if owner:
            another_owner(db, uid)
        db.execute("UPDATE people SET removed=?,owner=0 WHERE id=?", (now, uid))
        projects = db.execute("DELETE FROM members WHERE person=?", (uid,)).rowcount
        keys = db.execute(
            "UPDATE keys SET canceled=? WHERE person=? AND canceled IS NULL", (now, uid)
        ).rowcount
        record(db, now, by, "person removed", person=name, keys=keys)
    return dict(person=name, projects=projects, keys=keys)


def set_owner(db: sqlite3.Connection, name: str, owner: bool, by: str, now: float) -> dict:
    with writing(db):
        uid, name, current = find(db, name)
        if bool(current) == owner:
            return dict(person=name, owner=owner, changed=False)
        if not owner:
            another_owner(db, uid)
        db.execute("UPDATE people SET owner=? WHERE id=?", (int(owner), uid))
        record(db, now, by, "owner added" if owner else "owner removed", person=name)
    return dict(person=name, owner=owner, changed=True)


def set_role(
    db: sqlite3.Connection, name: str, project: str, role: str | None, by: str, now: float, *, caller=None
) -> dict:
    """Give someone one role on one project, or none. Without a caller this is the server's command line."""
    require(role is None or role in ROLES, "Choose manager, member or client.")
    if caller:
        decide(db, caller, PEOPLE, project, now)
    refused = False
    with writing(db):
        uid, name, _ = find(db, name)
        row = db.execute("SELECT role FROM members WHERE person=? AND project=?", (uid, project)).fetchone()
        before = row[0] if row else None
        if caller:
            # Rights can change between the check above and this lock, so ask again.
            owner = db.execute(
                "SELECT owner FROM people WHERE id=? AND removed IS NULL", (caller.person,)
            ).fetchone()
            within = {before, role} <= {None, *GRANTED_BY_MANAGER}
            refused = PEOPLE not in allowed(db, caller, project, now) or not (owner[0] or within)
        if refused:
            record(db, now, by, "refused", action=PEOPLE, project=project, person=name, role=role)
        elif before != role:
            db.execute("DELETE FROM members WHERE person=? AND project=?", (uid, project))
            if role:
                db.execute("INSERT INTO members VALUES (?,?,?,?)", (uid, project, role, now))
            record(db, now, by, "role changed", person=name, project=project, role=role, before=before)
    if refused:
        raise Refused(NOT_ALLOWED)
    return dict(person=name, role=role, before=before, changed=before != role)


def people(db: sqlite3.Connection) -> list[dict]:
    found = {
        uid: dict(id=uid, name=name, owner=bool(owner), created=created, projects=[], keys=0)
        for uid, name, owner, created in db.execute(
            "SELECT id,name,owner,created FROM people WHERE removed IS NULL ORDER BY name"
        )
    }
    for person, project, role in db.execute("SELECT person,project,role FROM members"):
        found[person]["projects"].append(dict(id=project, role=role))
    for person, count in db.execute(
        "SELECT person,count(*) FROM keys WHERE canceled IS NULL GROUP BY person"
    ):
        found[person]["keys"] = count
    return list(found.values())


# --- Assistant keys ---


def fingerprint(secret: str) -> bytes:
    """A key is 256 random bits, so a plain SHA-384 digest cannot be guessed back."""
    return hashlib.sha384(secret.encode()).digest()


def add_key(
    db: sqlite3.Connection,
    person: str,
    name: str,
    projects: list[str],
    change: bool,
    days: int,
    by: str,
    now: float,
) -> dict:
    """Make a key for one assistant or tool. The full key is returned here and never stored."""
    require(
        policy.label(name) and len(name) <= MAX_NAME,
        f"Use a key name of 1 to {MAX_NAME} printable characters.",
    )
    privacy.screen(name, "key name")
    require(1 <= days <= MAX_KEY_DAYS, f"Choose 1 to {MAX_KEY_DAYS} days.")
    require(projects, "Choose at least one project.")
    projects = sorted(set(projects))
    uid, secret = secrets.token_hex(8), secrets.token_urlsafe(32)
    expires = now + days * DAY
    needed = CHANGE if change else VIEW
    with writing(db):
        owner, person, _ = find(db, person)
        caller = Caller(owner, person)
        for project in projects:
            require(
                needed in allowed(db, caller, project, now),
                f"{person} cannot {needed} every project you chose. Give them a role first.",
            )
        db.execute(
            "INSERT INTO keys VALUES (?,?,?,?,?,?,?,NULL,NULL)",
            (uid, owner, name, fingerprint(secret), int(change), now, expires),
        )
        db.executemany("INSERT INTO key_projects VALUES (?,?)", [(uid, project) for project in projects])
        record(
            db, now, by, "key added", person=person, key=name, id=uid, projects=projects, change=change,
            expires=expires,
        )  # fmt: skip
    return dict(id=uid, key=f"{KEY_PREFIX}_{uid}_{secret}", person=person, name=name, expires=expires)


def cancel_key(db: sqlite3.Connection, uid: str, by: str, now: float) -> dict:
    with writing(db):
        row = db.execute(
            "SELECT k.name,p.name,k.canceled FROM keys k JOIN people p ON p.id=k.person WHERE k.id=?",
            (uid,),
        ).fetchone()
        require(row, "No key has that ID. Run dailies server keys.")
        if row[2] is None:
            db.execute("UPDATE keys SET canceled=? WHERE id=?", (now, uid))
            record(db, now, by, "key canceled", person=row[1], key=row[0], id=uid)
    return dict(id=uid, name=row[0], person=row[1], changed=row[2] is None)


def keys(db: sqlite3.Connection, now: float) -> list[dict]:
    """List keys that were not canceled, without anything that could recreate one."""
    chosen = {}
    for key, project in db.execute(
        """SELECT p.key,p.project FROM key_projects p JOIN keys k ON k.id=p.key
           WHERE k.canceled IS NULL ORDER BY p.key,p.project"""
    ):
        chosen.setdefault(key, []).append(project)
    return [
        dict(
            id=uid,
            name=name,
            person=person,
            change=bool(change),
            created=created,
            expires=expires,
            expired=expires <= now,
            used=used,
            projects=chosen[uid],
        )  # fmt: skip
        for uid, name, person, change, created, expires, used in db.execute(
            """SELECT k.id,k.name,p.name,k.change,k.created,k.expires,k.used
               FROM keys k JOIN people p ON p.id=k.person
               WHERE k.canceled IS NULL ORDER BY p.name,k.created,k.id"""
        )
    ]


def open_key(db: sqlite3.Connection, value: str, now: float) -> Caller:
    """Recognize a key. Every failure gets the same answer, and a known key's failure is logged."""
    parts = value.split("_", 2)
    uid = parts[1] if len(parts) == 3 and parts[0] == KEY_PREFIX else ""
    row = db.execute(
        """SELECT k.secret,k.name,k.canceled,k.expires,k.used,p.id,p.name
           FROM keys k JOIN people p ON p.id=k.person WHERE k.id=?""",
        (uid,),
    ).fetchone()
    # Compare against something either way, so the time taken does not reveal a real ID.
    matches = hmac.compare_digest(fingerprint(parts[-1]), row[0] if row else bytes(48))
    if not row:
        raise Refused(BAD_KEY)
    _, name, canceled, expires, used, person, person_name = row
    if not matches or canceled is not None or expires <= now:
        reason = "wrong secret" if not matches else "canceled" if canceled is not None else "expired"
        with writing(db):
            record(db, now, person_name, "key refused", key=name, id=uid, reason=reason)
        raise Refused(BAD_KEY)
    if used is None or now - used >= USE_INTERVAL:
        with writing(db):
            db.execute("UPDATE keys SET used=? WHERE id=?", (now, uid))
            record(db, now, person_name, "key used", key=name, id=uid)
    return Caller(person, person_name, uid, name)
