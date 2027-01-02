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
    scope: str  # read, write or results.
    created: int
    expires: int
    removed: int | None = None
    last_used: int | None = None

    @property
    def read_only(self) -> bool:
        return self.scope == "read"


@dataclass(frozen=True)
class Session:
    """One signed-in browser. The cookie's secret is never stored."""

    digest: str
    person: str
    created: int
    seen: int
    expires: int
    confirmed: int | None = None  # When this session last used a passkey.
    enroll: bool = False  # Came from an invite, so it may add a first passkey.


@dataclass(frozen=True)
class Passkey:
    id: str
    person: str
    public_key: bytes
    count: int
    name: str
    created: int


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
    def drop_roles(self, person: str, project: str | None = None, *, keys: bool = True) -> None:
        """Take the person off one project or all of them, and the keys they made unless told otherwise."""

    # Viewers. Somebody has a role on a project or is a viewer of it, never both.
    def set_viewer(self, person: str, project: str, *, keys: bool = True) -> None: ...
    def views(self, person: str, project: str) -> bool: ...
    def viewed(self, person: str) -> list[Project]:
        """List the projects this person is a viewer of."""

    def emails_with(self, roles: list[Role]) -> dict[str, list[str]]:
        """List, for each project, the emails of the people who have one of these roles on it."""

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
    def end_everything(self, at: int, *, keys: bool) -> None:
        """End every session, invite and unfinished sign-in, and cancel every key if asked."""

    # Sign-in. Every secret is stored as a digest only.
    def add_invite(self, digest: str, person: str, expires: int) -> None:
        """Store the person's only invite, replacing an earlier one."""

    def take_invite(self, digest: str) -> tuple[str, int] | None:
        """Remove an invite and return its person and expiry."""

    def link_account(self, provider: str, subject: str, person: str) -> None:
        """Tie one provider account to a person, replacing any account they had."""

    def account_person(self, provider: str, subject: str) -> str | None: ...
    def linked(self, person: str) -> bool: ...
    def add_session(self, session: Session) -> None: ...
    def session(self, digest: str) -> Session | None: ...
    def save_session(self, session: Session) -> None: ...
    def drop_session(self, digest: str) -> None: ...
    def drop_sessions(self, person: str) -> None: ...
    def add_passkey(self, passkey: Passkey) -> None: ...
    def passkeys(self, person: str) -> list[Passkey]: ...
    def use_passkey(self, id: str, count: int) -> None: ...
    def forget_sign_in(self, person: str) -> None:
        """Drop the person's account link, invite, sessions and passkeys."""

    def add_flow(self, digest: str, kind: str, data: str, expires: int) -> None: ...
    def take_flow(self, digest: str, kind: str) -> tuple[str, int] | None:
        """Remove a started sign-in step and return its data and expiry."""

    def drop_expired(self, at: int) -> None:
        """Delete sessions, invites and started steps that expired."""

    # Activity log. Entries are added, or dropped from the old end. They are never changed.
    def add_entry(self, entry: Entry) -> None: ...
    def last_entry(self) -> Entry | None: ...
    def entries(self, after: int, limit: int) -> list[Entry]:
        """Return entries in order, starting after a number."""

    def recent(self, limit: int, outcome: str | None = None, before: int | None = None) -> list[Entry]:
        """Return the newest entries before a number, newest first."""

    def first_entry_since(self, at: int) -> int | None: ...
    def drop_entries_before(self, number: int) -> int: ...
    def names(self, ids: Iterable[str]) -> dict[str, str]:
        """Name people, projects and keys by ID, including removed ones."""

    # Settings
    def setting(self, name: str) -> str | None: ...
    def set_setting(self, name: str, value: str) -> None: ...
