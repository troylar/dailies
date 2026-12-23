"""The SQLite implementation of the server's storage contract. The only server module with SQL."""

import os
import sqlite3
import stat
import unicodedata
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .roles import Role
from .store import Entry, Key, Membership, Person, Project, StoreError

SCHEMA_VERSION = 1
APPLICATION_ID = 0x444C5356  # "DLSV". Tells this file apart from a local Dailies database.
WAIT = 10
SCHEMA = """
CREATE TABLE people(
    id TEXT PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL, owner INTEGER NOT NULL,
    created INTEGER NOT NULL, removed INTEGER);
CREATE UNIQUE INDEX people_by_email ON people(email) WHERE removed IS NULL;
CREATE TABLE projects(
    id TEXT PRIMARY KEY, name TEXT NOT NULL, folded TEXT NOT NULL,
    created INTEGER NOT NULL, removed INTEGER);
CREATE UNIQUE INDEX projects_by_name ON projects(folded) WHERE removed IS NULL;
CREATE TABLE roles(
    person TEXT NOT NULL REFERENCES people(id), project TEXT NOT NULL REFERENCES projects(id),
    role TEXT NOT NULL CHECK(role IN ('client','member','manager')), PRIMARY KEY(person, project));
CREATE INDEX roles_by_project ON roles(project);
CREATE TABLE keys(
    id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    person TEXT NOT NULL REFERENCES people(id), read_only INTEGER NOT NULL,
    created INTEGER NOT NULL, expires INTEGER NOT NULL, removed INTEGER, last_used INTEGER);
CREATE INDEX keys_by_person ON keys(person);
CREATE TABLE key_projects(
    key_id TEXT NOT NULL REFERENCES keys(id), project TEXT NOT NULL REFERENCES projects(id),
    PRIMARY KEY(key_id, project));
CREATE INDEX key_projects_by_project ON key_projects(project);
CREATE TABLE activity(
    number INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, key_id TEXT NOT NULL,
    via TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, project TEXT NOT NULL,
    subject TEXT NOT NULL, detail TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX activity_by_outcome ON activity(outcome, number);
CREATE TABLE settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
PERSON = "people.id,people.email,people.name,people.owner,people.created,people.removed"
PROJECT = "projects.id,projects.name,projects.created"
KEY = "id,name,person,read_only,created,expires,removed,last_used"
ENTRY = "number,at,actor,key_id,via,action,outcome,project,subject,detail,hash"


def folded(name: str) -> str:
    return unicodedata.normalize("NFKC", name).casefold()


def person_from(row: tuple) -> Person:
    id, email, name, owner, created, removed = row
    return Person(id, email, name, bool(owner), created, removed)


def check_folder(path: Path) -> None:
    folder = path.stat()
    if folder.st_uid != os.getuid() or folder.st_mode & 0o022:
        raise StoreError(f"Others can replace files in {path}. Run chmod 700 on it, then retry.")


def check_private(path: Path) -> None:
    """Refuse a database that another account on this computer could read or replace."""
    mine, file = os.getuid(), path.lstat()
    if not stat.S_ISREG(file.st_mode) or file.st_uid != mine or file.st_mode & 0o077:
        raise StoreError(f"Only your account may open the server data. Run chmod 600 {path}, then retry.")
    check_folder(path.parent)


class SqliteStore:
    def __init__(self, path: Path, *, create: bool = False):
        try:
            if create:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                check_folder(path.parent)  # Before anything is made there, so setup can be tried again.
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            check_private(path)
        except FileExistsError as exc:
            raise StoreError("This server is already set up.") from exc
        except FileNotFoundError as exc:
            raise StoreError("No server data here yet. Start with dailies-server init.") from exc
        except OSError as exc:
            raise StoreError(f"Cannot use {path.parent} for server data: {exc.strerror}.") from exc
        try:
            self.db = sqlite3.connect(path, timeout=WAIT, isolation_level=None)
        except sqlite3.Error as exc:
            raise StoreError("Cannot open the server data.") from exc
        try:
            self._prepare(create)
        except BaseException:
            self.db.close()
            if create:
                path.unlink(missing_ok=True)
            raise

    def _prepare(self, create: bool) -> None:
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA synchronous=FULL")
            if create:
                self.db.execute("PRAGMA journal_mode=WAL")
                self.db.executescript(
                    f"BEGIN IMMEDIATE;{SCHEMA}PRAGMA application_id={APPLICATION_ID};"
                    f"PRAGMA user_version={SCHEMA_VERSION};COMMIT;"
                )
            application = self.db.execute("PRAGMA application_id").fetchone()[0]
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.Error as exc:
            raise StoreError("Cannot read the server data. Restore a backup or check the path.") from exc
        if application != APPLICATION_ID:
            raise StoreError("This file is not Dailies server data.")
        if version != SCHEMA_VERSION:
            raise StoreError("A different version of Dailies made this server data. Use that version.")

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def _span(self, begin: str) -> Iterator[None]:
        try:
            self.db.execute(begin)
            try:
                yield
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        except sqlite3.Error as exc:
            raise StoreError("The server data is busy or damaged. Nothing was changed.") from exc

    def transaction(self):
        return self._span("BEGIN IMMEDIATE")

    def reading(self):
        return self._span("BEGIN")

    def _one(self, sql: str, *values) -> tuple | None:
        return self.db.execute(sql, values).fetchone()

    def add_person(self, person: Person) -> None:
        self.db.execute(
            "INSERT INTO people(id,email,name,owner,created) VALUES (?,?,?,?,?)",
            (person.id, person.email, person.name, int(person.owner), person.created),
        )

    def person(self, id: str) -> Person | None:
        row = self._one(f"SELECT {PERSON} FROM people WHERE id=?", id)
        return person_from(row) if row else None

    def person_by_email(self, email: str) -> Person | None:
        row = self._one(f"SELECT {PERSON} FROM people WHERE email=? AND removed IS NULL", email)
        return person_from(row) if row else None

    def owners(self) -> list[Person]:
        rows = self.db.execute(
            f"SELECT {PERSON} FROM people WHERE owner=1 AND removed IS NULL ORDER BY email"
        )
        return [person_from(row) for row in rows]

    def make_owner(self, id: str) -> None:
        self.db.execute("DELETE FROM roles WHERE person=?", (id,))
        self.db.execute("UPDATE people SET owner=1 WHERE id=?", (id,))

    def remove_person(self, id: str, at: int) -> None:
        self.db.execute("UPDATE people SET removed=? WHERE id=?", (at, id))

    def add_project(self, project: Project) -> None:
        self.db.execute(
            "INSERT INTO projects(id,name,folded,created) VALUES (?,?,?,?)",
            (project.id, project.name, folded(project.name), project.created),
        )

    def project_named(self, name: str) -> Project | None:
        row = self._one(f"SELECT {PROJECT} FROM projects WHERE folded=? AND removed IS NULL", folded(name))
        return Project(*row) if row else None

    def projects(self, person: str | None = None) -> list[Project]:
        if person is None:
            rows = self.db.execute(f"SELECT {PROJECT} FROM projects WHERE removed IS NULL ORDER BY folded")
        else:
            rows = self.db.execute(
                f"SELECT {PROJECT} FROM projects JOIN roles ON roles.project=projects.id"
                " WHERE roles.person=? ORDER BY folded",
                (person,),
            )
        return [Project(*row) for row in rows]

    def remove_project(self, id: str, at: int) -> None:
        self.db.execute("DELETE FROM key_projects WHERE project=?", (id,))
        self.db.execute("DELETE FROM roles WHERE project=?", (id,))
        self.db.execute("UPDATE projects SET removed=? WHERE id=?", (at, id))

    def role(self, person: str, project: str) -> Role | None:
        row = self._one("SELECT role FROM roles WHERE person=? AND project=?", person, project)
        return Role(row[0]) if row else None

    def set_role(self, person: str, project: str, role: Role) -> None:
        self.db.execute(
            "INSERT INTO roles(person,project,role) VALUES (?,?,?)"
            " ON CONFLICT(person,project) DO UPDATE SET role=excluded.role",
            (person, project, role.value),
        )

    def drop_roles(self, person: str, project: str | None = None) -> None:
        limit, values = ("", (person,)) if project is None else (" AND project=?", (person, project))
        self.db.execute(
            f"DELETE FROM key_projects WHERE key_id IN (SELECT id FROM keys WHERE person=?){limit}", values
        )
        self.db.execute(f"DELETE FROM roles WHERE person=?{limit}", values)

    def memberships(self, manager: str | None = None) -> list[Membership]:
        chosen = f"SELECT {PERSON},{PROJECT},roles.role FROM people"
        order = " ORDER BY people.email,projects.folded"
        if manager is None:
            rows = self.db.execute(
                chosen + " LEFT JOIN roles ON roles.person=people.id"
                " LEFT JOIN projects ON projects.id=roles.project WHERE people.removed IS NULL" + order
            )
        else:
            rows = self.db.execute(
                chosen + " JOIN roles ON roles.person=people.id JOIN projects ON projects.id=roles.project"
                " JOIN roles AS mine ON mine.project=projects.id AND mine.role='manager'"
                " WHERE mine.person=?" + order,
                (manager,),
            )
        return [
            Membership(
                person_from(row[:6]),
                Project(*row[6:9]) if row[6] else None,
                Role(row[9]) if row[9] else None,
            )
            for row in rows
        ]

    def add_key(self, key: Key, digest: str) -> None:
        self.db.execute(
            "INSERT INTO keys(id,digest,name,person,read_only,created,expires) VALUES (?,?,?,?,?,?,?)",
            (key.id, digest, key.name, key.person, int(key.read_only), key.created, key.expires),
        )
        self.db.executemany(
            "INSERT INTO key_projects(key_id,project) VALUES (?,?)",
            [(key.id, project) for project in sorted(key.projects)],
        )

    def _keys(self, where: str, *values) -> list[Key]:
        rows = self.db.execute(
            f"SELECT {KEY} FROM keys WHERE {where} ORDER BY created,id", values
        ).fetchall()
        projects: dict[str, set[str]] = {}
        for key, project in self.db.execute(
            f"SELECT key_id,project FROM key_projects WHERE key_id IN (SELECT id FROM keys WHERE {where})",
            values,
        ):
            projects.setdefault(key, set()).add(project)
        return [
            Key(row[0], row[1], row[2], frozenset(projects.get(row[0], ())), bool(row[3]), *row[4:])
            for row in rows
        ]

    def key(self, id: str) -> Key | None:
        return next(iter(self._keys("id=?", id)), None)

    def key_by_digest(self, digest: str) -> Key | None:
        return next(iter(self._keys("digest=?", digest)), None)

    def keys(self, person: str | None = None) -> list[Key]:
        if person is None:
            return self._keys("removed IS NULL")
        return self._keys("removed IS NULL AND person=?", person)

    def use_key(self, id: str, at: int) -> None:
        self.db.execute("UPDATE keys SET last_used=? WHERE id=?", (at, id))

    def remove_key(self, id: str, at: int) -> None:
        self.db.execute("UPDATE keys SET removed=? WHERE id=?", (at, id))

    def remove_keys(self, person: str, at: int) -> None:
        self.db.execute("UPDATE keys SET removed=? WHERE person=? AND removed IS NULL", (at, person))

    def add_entry(self, entry: Entry) -> None:
        self.db.execute(
            f"INSERT INTO activity({ENTRY}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                entry.number,
                entry.at,
                entry.actor,
                entry.key,
                entry.via,
                entry.action,
                entry.outcome,
                entry.project,
                entry.subject,
                entry.detail,
                entry.hash,
            ),
        )

    def last_entry(self) -> Entry | None:
        return next(iter(self.recent(1)), None)

    def entries(self, after: int, limit: int) -> list[Entry]:
        rows = self.db.execute(
            f"SELECT {ENTRY} FROM activity WHERE number>? ORDER BY number LIMIT ?", (after, limit)
        )
        return [Entry(*row) for row in rows]

    def recent(self, limit: int, outcome: str | None = None) -> list[Entry]:
        where, values = ("", (limit,)) if outcome is None else (" WHERE outcome=?", (outcome, limit))
        rows = self.db.execute(f"SELECT {ENTRY} FROM activity{where} ORDER BY number DESC LIMIT ?", values)
        return [Entry(*row) for row in rows]

    def first_entry_since(self, at: int) -> int | None:
        row = self._one("SELECT number FROM activity WHERE at>=? ORDER BY number LIMIT 1", at)
        return row[0] if row else None

    def drop_entries_before(self, number: int) -> int:
        return self.db.execute("DELETE FROM activity WHERE number<?", (number,)).rowcount

    def names(self, ids: Iterable[str]) -> dict[str, str]:
        wanted = sorted(set(ids) - {""})
        marks = ",".join("?" * len(wanted))
        found: dict[str, str] = {}
        for table, column in (("people", "email"), ("projects", "name"), ("keys", "name")):
            found.update(
                self.db.execute(f"SELECT id,{column} FROM {table} WHERE id IN ({marks})", wanted).fetchall()
            )
        return found

    def setting(self, name: str) -> str | None:
        row = self._one("SELECT value FROM settings WHERE name=?", name)
        return row[0] if row else None

    def set_setting(self, name: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO settings(name,value) VALUES (?,?)"
            " ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, value),
        )
