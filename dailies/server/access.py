"""Who may do what on the server. Every request reads the current people, roles and keys.

Each method checks the caller, makes its change and records it in one transaction. A refusal
is recorded too. The refusal a caller sees never says whether a hidden project exists.
"""

import hashlib
import re
import secrets
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from .. import privacy
from ..tracker import Error, require
from . import activity
from .roles import KEY_READ_ONLY, KEY_SCOPES, MEANING, Action, Role, allowed
from .store import AccessStore, Entry, Key, Membership, Person, Project

DAY = 86400
KEY_DAYS, KEY_DAYS_MOST = 30, 365
LOG_DAYS, LOG_DAYS_LEAST, LOG_DAYS_MOST = 365, 30, 3650
LOG_SETTING = "log.days"
KEY_PREFIX = "dls_"
NAME_LENGTH = 100
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
BAD_KEY = "This key does not work. Ask for a new one."
NO_ACCESS = "You do not have access to this server."
SIGN_IN = "Sign in again."
VIEW_ONLY = "Your access is view only. You can follow what was promised to you and nothing else."


class Refused(Error):
    """The caller may not do this. The message is safe to show them; the detail is for the log."""

    def __init__(self, message: str, detail: str, *, project: str = "", subject: str = ""):
        super().__init__(message)
        self.detail, self.project, self.subject = detail, project, subject


@dataclass(frozen=True)
class Rules:
    """What the server's settings decide. They can shorten what keys may do, never extend it."""

    confirm: int = 5 * 60  # Seconds. How long one passkey check covers an owner's changes.
    key_days: int = KEY_DAYS
    key_days_most: int = KEY_DAYS_MOST
    log_days: int | None = None  # None leaves it to the log keep command.
    clients: bool = True


DEFAULT_RULES = Rules()


class SignedOut(Refused):
    """The session ended or was removed."""


class NeedsPasskey(Refused):
    """An owner has to confirm with a passkey first."""


@dataclass(frozen=True)
class Caller:
    """Who is asking. It carries no rights: those are read again on every request."""

    person: str
    key: str = ""
    session: str = ""  # The digest of a browser session. Empty for keys and the terminal.
    # Where this one request says it came from. It gives no rights.
    sent_from: tuple[dict, dict] | None = field(default=None, compare=False)


def key_digest(secret: str) -> str:
    # The secret is 256 random bits, so a fast hash is enough. Passwords would need a slow one.
    return hashlib.sha384(secret.encode()).hexdigest()


def checked_email(value: str) -> str:
    typed = value.strip()
    email = typed.lower()
    # Asked of the typed text, because lower case turns a few other letters into plain ones.
    good = len(email) <= 254 and typed.isascii() and email.isprintable() and EMAIL.fullmatch(email)
    require(good, "Use a full email address, such as dana@example.com.")
    return email


def checked_name(value: str) -> str:
    name = " ".join(value.split())
    require(name and name.isprintable() and len(name) <= NAME_LENGTH, "Use a name of 1 to 100 characters.")
    privacy.screen(name, "name")
    return name


def hidden(name: str, detail: str, project: str = "") -> Refused:
    return Refused(f'No project "{name}" that you can open.', detail, project=project)


class Access:
    def __init__(
        self,
        store: AccessStore,
        *,
        via: str,
        clock: Callable[[], float] = time.time,
        rules: Rules = DEFAULT_RULES,
    ):
        self.store, self.via, self.clock, self.rules = store, via, clock, rules

    def now(self) -> int:
        return int(self.clock())

    # Recording

    def _record(
        self,
        caller: Caller | None,
        action: str,
        *,
        outcome: str = activity.DONE,
        project: str = "",
        subject: str = "",
        detail: str = "",
    ) -> None:
        last = self.store.last_entry()
        number, previous = (last.number, last.hash) if last else activity.anchor(self.store)
        actor, key = (caller.person, caller.key) if caller else ("", "")
        entry = Entry(
            number + 1,
            self.now(),
            actor,
            key,
            self.via,
            action,
            outcome,
            project,
            subject,
            detail,
            "",
        )
        self.store.add_entry(replace(entry, hash=activity.digest(previous, entry)))

    @contextmanager
    def _request(self, caller: Caller | None, action: str, *, write: bool = True) -> Iterator[None]:
        try:
            with self.store.transaction() if write else self.store.reading():
                yield
        except Refused as refusal:
            with self.store.transaction():
                self._record(
                    caller,
                    action,
                    outcome=activity.REFUSED,
                    project=refusal.project,
                    subject=refusal.subject,
                    detail=refusal.detail,
                )
            raise

    # Checks. These run inside a request.

    def _person(self, caller: Caller, fresh: bool = False) -> Person:
        person = self.store.person(caller.person)
        if person is None or person.removed is not None:
            raise Refused(NO_ACCESS, "person removed")
        if caller.session:
            self._live_session(caller, person, fresh)
        return person

    def _live_session(self, caller: Caller, person: Person, fresh: bool) -> None:
        session = self.store.session(caller.session)
        if session is None or session.person != person.id or session.expires <= self.now():
            raise SignedOut(SIGN_IN, "session ended")
        if not person.owner:
            return
        if session.confirmed is None or (fresh and self.now() - session.confirmed > self.rules.confirm):
            raise NeedsPasskey("Confirm with your passkey to continue.", "passkey needed")

    def _working_key(self, key: Key | None) -> Key:
        if key is None:
            raise Refused(BAD_KEY, "unknown key")
        if key.removed is not None:
            raise Refused(BAD_KEY, "key removed", subject=key.id)
        if key.expires <= self.now():
            raise Refused(BAD_KEY, "key expired", subject=key.id)
        return key

    def _permit(self, caller: Caller, action: Action, name: str, *, viewing: bool = False) -> Project:
        # An owner's change needs a recent passkey check. Reading does not.
        person = self._person(caller, fresh=action not in KEY_READ_ONLY)
        key = self._working_key(self.store.key(caller.key)) if caller.key else None
        project = self.store.project_named(name)
        if project is None:
            raise hidden(name, "unknown project")
        role = self.store.role(person.id, project.id)
        if viewing and not key and self.store.views(person.id, project.id):
            return project
        if not person.owner and role is None:
            raise hidden(name, "not on the project", project.id)
        if key and project.id not in key.projects:
            raise hidden(name, "key does not cover the project", project.id)
        if key and action not in KEY_SCOPES.get(key.scope, frozenset()):
            raise Refused(f"This key cannot {MEANING[action]}.", f"key cannot {action}", project=project.id)
        if role == Role.CLIENT and not person.owner and action != Action.CLIENT_VIEW:
            # A client must not learn that they guessed the project's internal name.
            raise hidden(name, f"{role} cannot {action}", project.id)
        if action not in allowed(person.owner, role):
            message = f"Your role on {project.name} is {role}. It cannot {MEANING[action]}."
            raise Refused(message, f"{role} cannot {action}", project=project.id)
        if action == Action.CLIENT_VIEW and not self.rules.clients:
            raise Refused(
                "The client view is off on this server.", "client view is off", project=project.id
            )
        return project

    def _human(self, caller: Caller, fresh: bool = True) -> Person:
        if caller.key:
            raise Refused("A key cannot manage access. Ask a person to do it.", "key cannot manage access")
        return self._person(caller, fresh)

    def _owner(self, caller: Caller, fresh: bool = True) -> Person:
        person = self._human(caller, fresh)
        if not person.owner:
            raise Refused("Only an owner can do that.", "not an owner")
        return person

    # Identity

    def start(self, email: str, name: str) -> Person:
        """Record the first owner of a new server."""
        person = Person(
            str(uuid.uuid4()), checked_email(email), checked_name(name or email), True, self.now()
        )
        with self.store.transaction():
            require(not self.store.owners(), "This server already has an owner.")
            self.store.add_person(person)
            self._record(Caller(person.id), "server.start", subject=person.id)
        return person

    def act_as(self, email: str | None) -> Caller:
        """Choose who a command acts for. This is not a sign-in: the terminal already has full access."""
        with self._request(None, "person.act", write=False):
            if email is None:
                owners = self.store.owners()
                require(
                    len(owners) == 1, "This server has several owners. Say who you are with --as EMAIL."
                )
                return Caller(owners[0].id)
            person = self.store.person_by_email(checked_email(email))
            if person is None:
                raise Refused(NO_ACCESS, "unknown person")
            return Caller(person.id)

    def key_id(self, secret: str) -> str | None:
        """Return the key that a secret belongs to, even if it no longer works. Records nothing."""
        key = self.store.key_by_digest(key_digest(secret))
        return key.id if key else None

    def use_key(self, secret: str) -> Caller:
        """Recognize an assistant by its key. Its first use each day is recorded."""
        with self._request(None, "key.use", write=False):
            key = self._working_key(self.store.key_by_digest(key_digest(secret)))
            caller = Caller(key.person, key.id)
            person = self.store.person(key.person)
            if person is None or person.removed is not None:
                raise Refused(BAD_KEY, "key maker removed", subject=key.id)
        now = self.now()
        if key.last_used is None or key.last_used // DAY != now // DAY:
            with self.store.transaction():
                self.store.use_key(key.id, now)
                self._record(caller, "key.use", subject=key.id)
        return caller

    def scope(self, caller: Caller) -> str | None:
        """Return what the caller's key is for, or None for a person."""
        key = self.store.key(caller.key) if caller.key else None
        return None if key is None else key.scope

    def permit(self, caller: Caller, action: Action, project: str) -> Project:
        """Return the project if the caller may do this right now. Otherwise record and refuse it."""
        with self._request(caller, f"project.{action}", write=False):
            return self._permit(caller, action, project)

    def permit_viewing(self, caller: Caller, project: str) -> Project:
        """Like permit to read, and also open to a viewer of the project. A key is never a viewer."""
        with self._request(caller, f"project.{Action.READ}", write=False):
            return self._permit(caller, Action.READ, project, viewing=True)

    def viewing(self, caller: Caller) -> list[Project]:
        """Return the projects the caller is a viewer of."""
        with self._request(caller, "project.list", write=False):
            person = self._person(caller)
            return [] if caller.key else self.store.viewed(person.id)

    def view_only(self, caller: Caller) -> bool:
        """Say whether the caller is a viewer somewhere and has no role anywhere.

        It gives no access, so it asks for no passkey: an owner is never a viewer.
        """
        with self.store.reading():
            person = self.store.person(caller.person)
            if caller.key or person is None or person.owner or self.store.projects(person.id):
                return False
            return bool(self.store.viewed(person.id))

    def refuse_view_only(self, caller: Caller) -> None:
        """Record and refuse a view-only person who asks for something outside their own pages."""
        if not self.view_only(caller):
            return
        with self._request(caller, "page.open", write=False):
            raise Refused(VIEW_ONLY, "view only")

    def describe(self, caller: Caller) -> tuple[Person, str]:
        """Return the person behind a request, and the name of the key they use, if any."""
        with self.store.reading():
            key = self.store.key(caller.key) if caller.key else None
            return self._person(caller), key.name if key else ""

    def person_id(self, email: str) -> str | None:
        """Return the permanent ID of somebody a question names, if they are a person here."""
        with self.store.reading():
            person = self.store.person_by_email(email.casefold())
        return person.id if person else None

    # Projects

    def add_project(
        self,
        caller: Caller,
        name: str,
        *,
        id: str | None = None,
        prepare: Callable[[Project], None] = lambda project: None,
    ) -> Project:
        """Add a project. If prepare fails, for example to create its file, nothing is added."""
        project = Project(id or str(uuid.uuid4()), checked_name(name), self.now())
        with self._request(caller, "project.add"):
            self._owner(caller)
            require(self.store.project_named(project.name) is None, "A project already has that name.")
            known = "This project is already on the server, or was removed from it."
            require(not self.store.names([project.id]), known)
            self.store.add_project(project)
            prepare(project)
            self._record(caller, "project.add", project=project.id)
        return project

    def remove_project(self, caller: Caller, name: str) -> Project:
        with self._request(caller, "project.remove"):
            self._owner(caller)
            project = self.store.project_named(name)
            if project is None:
                raise hidden(name, "unknown project")
            self.store.remove_project(project.id, self.now())
            self._record(caller, "project.remove", project=project.id)
        return project

    def rights(self, caller: Caller) -> list[tuple[Project, frozenset[Action]]]:
        """Return the caller's projects and what they can do on each. A key never sees more than its own."""
        with self._request(caller, "project.list", write=False):
            person = self._person(caller)
            key = self._working_key(self.store.key(caller.key)) if caller.key else None
            limit = frozenset(Action) if key is None else KEY_SCOPES.get(key.scope, frozenset())
            limit -= frozenset() if self.rules.clients else {Action.CLIENT_VIEW}
            return [
                (project, limit & allowed(person.owner, self.store.role(person.id, project.id)))
                for project in self.store.projects(None if person.owner else person.id)
                if key is None or project.id in key.projects
            ]

    def answerers(self, caller: Caller) -> dict[str, frozenset[str]]:
        """Return the emails of everyone who may answer on each project. Only for matching waits to
        people. The result is never sent to anybody.

        Somebody who is not an owner gets no owner without a role there, so that the matching cannot
        tell them who owns the server.
        """
        with self._request(caller, "project.list", write=False):
            every = self.store.owners() if self._person(caller).owner else []
            owners = {person.email.casefold() for person in every}
            answers = [role for role in Role if Action.CHANGE in allowed(False, role)]
            found = self.store.emails_with(answers)
            return {
                project.id: frozenset(owners.union(email.casefold() for email in found.get(project.id, ())))
                for project in self.store.projects()
            }

    def names(self, caller: Caller) -> dict[str, str]:
        """Map the emails of people on the caller's projects to the names their accounts hold.

        A name that two of them share keeps the email beside it. Somebody who only has client views
        gets nothing. Only an owner gets an owner who has no role on a project, so that the names
        cannot tell anybody else who owns the server.
        """
        readable = {project.id for project, can in self.rights(caller) if Action.READ in can}
        if not readable:
            return {}
        with self._request(caller, "project.list", write=False):
            me = self._person(caller)
            known = {me.email: me.name}
            for row in self.store.memberships(None):
                if (row.project and row.project.id in readable) or (me.owner and row.person.owner):
                    known[row.person.email] = row.person.name
        shared = Counter(name.casefold() for name in known.values())
        return {
            email.casefold(): f"{name} ({email})" if shared[name.casefold()] > 1 else name
            for email, name in known.items()
            if name.casefold() != email.casefold()
        }

    def projects(self, caller: Caller) -> list[Project]:
        with self._request(caller, "project.list", write=False):
            person = self._human(caller, fresh=False)
            return self.store.projects(None if person.owner else person.id)

    # People and roles

    def add_owner(self, caller: Caller, email: str, name: str = "") -> Person:
        email = checked_email(email)
        with self._request(caller, "owner.add"):
            self._owner(caller)
            person = self._found_or_added(caller, email, name)
            require(not person.owner, f"{email} is already an owner.")
            self.store.make_owner(person.id)
            self.store.drop_sessions(person.id)
            self._record(caller, "owner.add", subject=person.id)
        return person

    def set_role(self, caller: Caller, email: str, project: str, role: Role, name: str = "") -> bool:
        """Put someone on a project, or change their role. Return False if they already had it."""
        email = checked_email(email)
        with self._request(caller, "role.set"):
            self._human(caller)
            place = self._permit(caller, Action.PEOPLE, project)
            self._may_assign(caller, place, role)
            person = self._found_or_added(caller, email, name)
            # A manager must not learn who owns the server, so for them an owner is like anyone else.
            # The role changes nothing for an owner.
            known = person.owner and self._person(caller).owner
            require(not known, f"{email} can already open every project.")
            before = self._place(person.id, place.id)
            self._may_assign(caller, place, before, person.id)
            if before == role:
                return False
            if role is Role.VIEWER:
                # An owner opens every project without a role, so their keys must not depend on one.
                self.store.set_viewer(person.id, place.id, keys=not person.owner)
                if not person.owner and not self.store.projects(person.id):
                    self.store.remove_keys(person.id, self.now())
            else:
                self.store.set_role(person.id, place.id, role)
            change = f"{before.words} to {role.words}" if before else role.words
            self._record(caller, "role.set", project=place.id, subject=person.id, detail=change)
        return True

    def drop_role(self, caller: Caller, email: str, project: str) -> None:
        """Take someone off one project. Keys they made lose it too, even if they come back."""
        email = checked_email(email)
        with self._request(caller, "role.remove"):
            self._human(caller)
            place = self._permit(caller, Action.PEOPLE, project)
            person = self.store.person_by_email(email)
            role = self._place(person.id, place.id) if person else None
            if person is None or role is None:
                raise Error(f"{email} has no role on {place.name}.")
            self._may_assign(caller, place, role, person.id)
            # An owner opens every project without a role, so their keys must not depend on one.
            self.store.drop_roles(person.id, place.id, keys=not person.owner)
            self._record(caller, "role.remove", project=place.id, subject=person.id, detail=role.words)

    def remove_person(self, caller: Caller, email: str) -> None:
        """Remove someone from the server and cancel every key they made."""
        email = checked_email(email)
        with self._request(caller, "person.remove"):
            self._owner(caller)
            person = self.store.person_by_email(email)
            if person is None:
                raise Error(f"{email} is not on this server.")
            if person.owner and len(self.store.owners()) == 1:
                message = "This is the only owner. Add another owner first."
                raise Refused(message, "last owner", subject=person.id)
            now = self.now()
            self.store.remove_keys(person.id, now)
            self.store.drop_roles(person.id)
            self.store.forget_sign_in(person.id)
            self.store.remove_person(person.id, now)
            self._record(caller, "person.remove", subject=person.id)

    def sign_out(self, caller: Caller, email: str) -> None:
        """End every browser session of one person. An owner can do it for anyone."""
        email = checked_email(email)
        with self._request(caller, "person.sign-out"):
            asker = self._human(caller)
            person = self.store.person_by_email(email)
            if person is None or (person.id != asker.id and not asker.owner):
                raise Refused(f"No {email} that you can sign out.", "not an owner")
            self.store.drop_sessions(person.id)
            self._record(caller, "person.sign-out", subject=person.id)

    def people(self, caller: Caller) -> list[Membership]:
        """List everyone for an owner. A manager sees who is on their projects, not who is an owner."""
        with self._request(caller, "person.list", write=False):
            person = self._human(caller, fresh=False)
            if person.owner:
                return self.store.memberships(None)
            rows = self.store.memberships(person.id)
            return [replace(row, person=replace(row.person, owner=False)) for row in rows]

    def _place(self, person: str, project: str) -> Role | None:
        """Return the person's role on the project, counting being a viewer."""
        return Role.VIEWER if self.store.views(person, project) else self.store.role(person, project)

    def _may_assign(self, caller: Caller, project: Project, role: Role | None, subject: str = "") -> None:
        if role is Role.MANAGER and not self._person(caller).owner:
            raise Refused(
                "Only an owner can add, change or remove a manager.",
                "manager cannot change managers",
                project=project.id,
                subject=subject,
            )

    def _found_or_added(self, caller: Caller, email: str, name: str) -> Person:
        # Check this first, so that the answer does not tell who is already here.
        name = checked_name(name or email)
        person = self.store.person_by_email(email)
        if person is None:
            person = Person(str(uuid.uuid4()), email, name, False, self.now())
            self.store.add_person(person)
            self._record(caller, "person.add", subject=person.id)
        return person

    # Keys

    def add_key(
        self,
        caller: Caller,
        name: str,
        projects: Iterable[str],
        *,
        days: int | None = None,
        read_only: bool = False,
        results_only: bool = False,
    ) -> tuple[Key, str]:
        """Make a key and return it with its secret, which cannot be read again."""
        name = checked_name(name)
        require("@" not in name, "Name what the key is for, such as laptop. Leave out email addresses.")
        wanted = list(projects)
        require(wanted, "Choose at least one project for the key.")
        days, most = self.rules.key_days if days is None else days, self.rules.key_days_most
        require(1 <= days <= most, f"A key can last 1 to {most} days.")
        require(not (read_only and results_only), "A key is read-only or for results only, not both.")
        require(not results_only or len(wanted) == 1, "A results-only key is for one project.")
        scope, need = "write", Action.CHANGE
        if read_only:
            scope, need = "read", Action.READ
        if results_only:
            scope, need = "results", Action.REPORT
        secret = KEY_PREFIX + secrets.token_urlsafe(32)
        with self._request(caller, "key.add"):
            person = self._human(caller)
            places = frozenset(self._permit(caller, need, project).id for project in wanted)
            now = self.now()
            key = Key(uuid.uuid4().hex[:12], name, person.id, places, scope, now, now + days * DAY)
            self.store.add_key(key, key_digest(secret))
            for place in sorted(places):
                detail = f"{'change' if scope == 'write' else scope}, {days} days"
                self._record(caller, "key.add", project=place, subject=key.id, detail=detail)
        return key, secret

    def keys(self, caller: Caller) -> list[Key]:
        """List every key for an owner, or the caller's own."""
        with self._request(caller, "key.list", write=False):
            person = self._human(caller, fresh=False)
            return self.store.keys(None if person.owner else person.id)

    def remove_key(self, caller: Caller, id: str) -> Key:
        with self._request(caller, "key.remove"):
            person = self._human(caller)
            key = self.store.key(id)
            missing = f"No key {id} that you can remove."
            if key is None or key.removed is not None:
                raise Error(missing)
            if key.person != person.id and not person.owner:
                raise Refused(missing, "someone else's key", subject=key.id)
            self.store.remove_key(key.id, self.now())
            self._record(caller, "key.remove", subject=key.id)
        return key

    # Activity log

    def log(
        self, caller: Caller, limit: int, *, refused: bool = False, before: int | None = None
    ) -> tuple[list[Entry], dict[str, str]]:
        """Return the newest entries, oldest first, with names for the IDs in them."""
        with self._request(caller, "log.read", write=False):
            self._owner(caller, fresh=False)
            entries = self.store.recent(limit, activity.REFUSED if refused else None, before)[::-1]
            ids = {id for entry in entries for id in (entry.actor, entry.key, entry.project, entry.subject)}
            return entries, self.store.names(ids)

    def note_refusal(self, action: str, detail: str) -> None:
        """Record something that was refused before anyone was recognized."""
        with self.store.transaction():
            self._record(None, action, outcome=activity.REFUSED, detail=detail)

    def note_client_view(self, caller: Caller, project: str, detail: str) -> None:
        """Record that a manager changed what clients see."""
        with self._request(caller, "client.share"):
            place = self._permit(caller, Action.APPROVE, project)
            self._record(caller, "client.share", project=place.id, detail=detail)

    def note_answer(self, caller: Caller, project: str, detail: str) -> None:
        """Record who answered which task. The answer itself stays in the project."""
        with self._request(caller, "task.answer"):
            place = self._permit(caller, Action.CHANGE, project)
            self._record(caller, "task.answer", project=place.id, detail=detail)

    def refuse_closing(self, caller: Caller, project: Project, on: str, subject: str) -> None:
        """Record and refuse an attempt to end a question that is open for somebody else."""
        with self._request(caller, "task.answer"):
            if caller.key:
                message = (
                    f"{subject} has an open question for {on}. A key cannot close it: {on} answers it"
                    " on the server's page, or a manager closes it with dailies-server call change_task"
                    " on the server. Nothing changed."
                )
                raise Refused(message, "a key cannot close a question", project=project.id, subject=subject)
            message = (
                f"This question is for {on}, who answers it on the server's page. Only they or a"
                " manager can close it; a manager uses dailies-server call change_task on the server."
                " Nothing changed."
            )
            raise Refused(message, "the question is for somebody else", project=project.id, subject=subject)

    def refuse_promise(self, caller: Caller, project: Project, message: str, subject: str) -> None:
        """Record and refuse a change to a promise by somebody who did not make it."""
        with self._request(caller, "promise.change"):
            raise Refused(message, "the promise is somebody else's", project=project.id, subject=subject)

    def note_backup(self, detail: str, *, done: bool) -> None:
        with self.store.transaction():
            outcome = activity.DONE if done else activity.REFUSED
            self._record(None, "server.backup", outcome=outcome, detail=detail)

    def note_history(
        self, action: str, marks: Iterable[tuple[str, str | None]], caller: Caller | None = None
    ) -> None:
        """Record the mark of each project's history, or that it does not check."""
        with self.store.transaction():
            for project, mark in marks:
                outcome = activity.DONE if mark else activity.REFUSED
                detail = mark or "the history does not check"
                self._record(caller, action, outcome=outcome, project=project, detail=detail)

    def note_repair(self, caller: Caller, project: str) -> None:
        """Record that tables made from a project's history differed from it and were made again."""
        with self.store.transaction():
            self._record(caller, "history.repair", project=project, detail="rebuilt what is current")

    def check_chain(self) -> str:
        """Check the log without recording that, for a copy that nobody uses yet."""
        with self.store.reading():
            return activity.verify(self.store)

    def restored(self, detail: str, *, keep_keys: bool) -> None:
        """Do not let a restore bring back a session, invite or key that was ended since the backup."""
        with self.store.transaction():
            self.store.end_everything(self.now(), keys=not keep_keys)
            self._record(None, "server.restore", detail=detail)

    def export_log(self, caller: Caller) -> Iterator[Entry]:
        """Yield every entry. The export itself is recorded first, so it is included."""
        with self._request(caller, "log.export"):
            self._owner(caller)
            self._record(caller, "log.export")
        with self.store.reading():
            yield from activity.walk(self.store)

    def verify_log(self, caller: Caller, seen: str | None = None) -> str:
        with self._request(caller, "log.verify", write=False):
            self._owner(caller, fresh=False)
            return activity.verify(self.store, seen)

    def log_days(self) -> int:
        return self.rules.log_days or int(self.store.setting(LOG_SETTING) or LOG_DAYS)

    def keep_log(self, caller: Caller, days: int) -> int:
        """Set how long entries are kept, then drop older ones. Return how many were dropped."""
        require(
            LOG_DAYS_LEAST <= days <= LOG_DAYS_MOST,
            f"Keep the log for {LOG_DAYS_LEAST} to {LOG_DAYS_MOST} days.",
        )
        with self._request(caller, "log.keep"):
            self._owner(caller)
            require(
                self.rules.log_days is None, "log.days in the settings file decides this. Change it there."
            )
            self.store.set_setting(LOG_SETTING, str(days))
            self._record(caller, "log.keep", detail=f"{days} days")
            return self._prune(caller)

    def prune_log(self, caller: Caller) -> int:
        """Drop entries older than the owner chose. Return how many were dropped."""
        with self._request(caller, "log.prune"):
            self._owner(caller)
            return self._prune(caller)

    def tidy(self) -> None:
        """Drop expired sessions, invites and old log entries. The server does this by itself."""
        with self._request(None, "log.prune"):
            self.store.drop_expired(self.now())
            self._prune(None)

    def _prune(self, caller: Caller | None) -> int:
        newest = max((entry.number for entry in self.store.recent(1)), default=0)
        keep = self.store.first_entry_since(self.now() - self.log_days() * DAY) or newest
        before = self.store.entries(keep - 2, 1)
        if not before or before[0].number != keep - 1:
            return 0
        self.store.set_setting(activity.ANCHOR, f"{keep - 1}:{before[0].hash}")
        dropped = self.store.drop_entries_before(keep)
        self._record(caller, "log.prune", detail=f"{dropped} entries")
        return dropped
