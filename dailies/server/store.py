"""The storage contract for the server. Everything else reaches a database only through this.

A second database, such as Postgres, implements the same methods and must pass the same
tests (tests/test_server_store.py). Times are whole Unix seconds.
"""

from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from ..tracker import Error
from .roles import Role


class StoreError(Error):
    """The database could not be opened, read or changed. The message holds no stored data."""


@dataclass(frozen=True)
class Person:
    id: str
    email: str
    name: str
    owner: bool
    created: int
    removed: int | None = None


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    created: int


@dataclass(frozen=True)
class Membership:
    """One person on one project. Owners, and people on no project, have neither project nor role."""

    person: Person
    project: Project | None
    role: Role | None


@dataclass(frozen=True)
class Key:
    """An assistant's key. The secret itself is never stored."""

    id: str
    name: str
    person: str
    projects: frozenset[str]
    read_only: bool
    created: int
    expires: int
    removed: int | None = None
    last_used: int | None = None


@dataclass(frozen=True)
class Entry:
    """One line of the activity log. People, keys and projects are recorded by their permanent ID."""

    number: int
    at: int
    actor: str
    key: str
    via: str
    action: str
    outcome: str
    project: str
    subject: str
    detail: str
    hash: str


class AccessStore(Protocol):
    def transaction(self) -> AbstractContextManager[None]:
        """Run changes one writer at a time. Save all of them, or none if anything is raised."""

    def reading(self) -> AbstractContextManager[None]:
        """Run several reads against one unchanging view of the data."""

    def close(self) -> None: ...

    # People. A removed person keeps their record, so the log can still name them.
    def add_person(self, person: Person) -> None: ...
    def person(self, id: str) -> Person | None: ...
    def person_by_email(self, email: str) -> Person | None:
        """Find someone who has not been removed."""

    def owners(self) -> list[Person]: ...
    def make_owner(self, id: str) -> None:
        """Give the person every project instead of single roles. The keys they made keep their projects."""

    def remove_person(self, id: str, at: int) -> None: ...

    # Projects. Names are compared without regard to case.
    def add_project(self, project: Project) -> None: ...
    def project_named(self, name: str) -> Project | None: ...
    def projects(self, person: str | None = None) -> list[Project]:
        """List every project, or only those one person is on."""

    def remove_project(self, id: str, at: int) -> None:
        """Remove the project, everyone's role on it and its place in every key."""

    # Roles
    def role(self, person: str, project: str) -> Role | None: ...
    def set_role(self, person: str, project: str, role: Role) -> None: ...
    def drop_roles(self, person: str, project: str | None = None) -> None:
        """Take the person, and every key they made, off one project or all of them."""

    def memberships(self, manager: str | None = None) -> list[Membership]:
        """List everyone, or only the people on projects that this person manages."""

    # Keys
    def add_key(self, key: Key, digest: str) -> None: ...
    def key(self, id: str) -> Key | None: ...
    def key_by_digest(self, digest: str) -> Key | None: ...
    def keys(self, person: str | None = None) -> list[Key]:
        """List keys that have not been removed, for everyone or one person."""

    def use_key(self, id: str, at: int) -> None: ...
    def remove_key(self, id: str, at: int) -> None: ...
    def remove_keys(self, person: str, at: int) -> None: ...

    # Activity log. Entries are added, or dropped from the old end. They are never changed.
    def add_entry(self, entry: Entry) -> None: ...
    def last_entry(self) -> Entry | None: ...
    def entries(self, after: int, limit: int) -> list[Entry]:
        """Return entries in order, starting after a number."""

    def recent(self, limit: int, outcome: str | None = None) -> list[Entry]:
        """Return the newest entries, newest first."""

    def first_entry_since(self, at: int) -> int | None: ...
    def drop_entries_before(self, number: int) -> int: ...
    def names(self, ids: Iterable[str]) -> dict[str, str]:
        """Name people, projects and keys by ID, including removed ones."""

    # Settings
    def setting(self, name: str) -> str | None: ...
    def set_setting(self, name: str, value: str) -> None: ...
