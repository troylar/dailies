"""Sign-in: invites, provider accounts, browser sessions and passkeys. It stores no passwords.

A provider account alone gives no access. Somebody on the server's list first opens a one-time invite
and signs in with a verified address that matches it. From then on, only that account's permanent ID counts.
"""

import json
import secrets
from dataclasses import dataclass, replace

from ..tracker import require
from .access import (
    DAY,
    NO_ACCESS,
    SIGN_IN,
    Access,
    Caller,
    Refused,
    SignedOut,
    checked_email,
    checked_name,
    key_digest,
)
from .roles import Role
from .store import Passkey, Person, Session

STEP = 10 * 60  # Seconds to finish a step that was started, such as signing in with Google.
SEEN = 5 * 60  # Seconds between saving that a session is in use.
BAD_INVITE = "This invite does not work. Ask for a new one."
BAD_STEP = "That took too long or was already used. Start again."


@dataclass(frozen=True)
class Profile:
    """What a provider confirmed about an account."""

    provider: str
    subject: str  # The account's permanent ID. An address can move to somebody else; this cannot.
    emails: frozenset[str]  # Only addresses the provider has verified.


@dataclass(frozen=True)
class Lengths:
    """How long a browser stays signed in, in seconds."""

    idle: int = 12 * 3600
    member: int = 7 * DAY
    owner: int = 12 * 3600
    invite: int = 3 * DAY
    passkeys: int = 10  # How many one person can have.


DEFAULT_LENGTHS = Lengths()


class SignIn:
    def __init__(self, access: Access, lengths: Lengths = DEFAULT_LENGTHS):
        self.access, self.store, self.lengths = access, access.store, lengths

    # Invites

    def invite(self, caller: Caller, email: str) -> str:
        """Return a one-time code for someone on the list. It replaces any earlier code.

        An owner can also use it to replace an account or passkey that somebody lost.
        """
        email = checked_email(email)
        access, code = self.access, secrets.token_urlsafe(32)
        with access._request(caller, "person.invite"):
            asker = access._human(caller)
            person = self.store.person_by_email(email)
            missing = f"No {email} that you can invite. Add them to a project first."
            if person is None or (not asker.owner and not self._manages(asker, person)):
                raise Refused(missing, "not on a project they manage", subject=person.id if person else "")
            self.store.add_invite(key_digest(code), person.id, access.now() + self.lengths.invite)
            access._record(caller, "person.invite", subject=person.id)
        return code

    def _manages(self, asker: Person, person: Person) -> bool:
        """A manager invites members and clients of their projects who never signed in.

        Replacing an account that is already linked would let a manager take it over, so only an owner can.
        """
        if person.owner or self.store.linked(person.id):
            return False
        rows = [row for row in self.store.memberships(asker.id) if row.person.id == person.id]
        everywhere = self.store.projects(person.id)
        return len(rows) == len(everywhere) > 0 and all(row.role is not Role.MANAGER for row in rows)

    # Steps that a browser finishes later

    def begin(self, kind: str, **data) -> str:
        token = secrets.token_urlsafe(32)
        with self.store.transaction():
            self.store.drop_expired(self.access.now())
            self.store.add_flow(key_digest(token), kind, json.dumps(data), self.access.now() + STEP)
        return token

    def finish(self, kind: str, token: str) -> dict:
        """Return what was saved when the step began. Each step works once."""
        with self.store.transaction():
            row = self.store.take_flow(key_digest(token), kind)
        require(row and row[1] > self.access.now(), BAD_STEP)
        return json.loads(row[0])

    # Sessions

    def enter(self, profile: Profile, invite: str | None = None) -> str:
        """Sign in with a confirmed account and return the new session's secret.

        The invite is the hash of its code, because a code must not wait in the data either.
        """
        access, secret = self.access, secrets.token_urlsafe(32)
        with access._request(None, "session.start"):
            if invite:
                person = self._accept(profile, invite)
            else:
                known = self.store.account_person(profile.provider, profile.subject)
                person = self.store.person(known) if known else None
                if person is None or person.removed is not None:
                    raise Refused(NO_ACCESS, f"unknown {profile.provider} account")
            now = access.now()
            length = self.lengths.owner if person.owner else self.lengths.member
            digest = key_digest(secret)
            self.store.add_session(Session(digest, person.id, now, now, now + length, None, bool(invite)))
            access._record(Caller(person.id), "session.start", subject=person.id, detail=profile.provider)
        return secret

    def _accept(self, profile: Profile, invite: str) -> Person:
        row = self.store.take_invite(invite)
        person = self.store.person(row[0]) if row else None
        if row is None or person is None or row[1] <= self.access.now():
            raise Refused(BAD_INVITE, "unknown or expired invite")
        if person.email not in profile.emails:
            message = "Sign in with an account that has the invited address, and verify that address there."
            raise Refused(message, "address does not match the invite", subject=person.id)
        other = self.store.account_person(profile.provider, profile.subject)
        if other not in (None, person.id):
            raise Refused(BAD_INVITE, "account belongs to someone else", subject=person.id)
        self.store.forget_sign_in(person.id)
        self.store.link_account(profile.provider, profile.subject, person.id)
        self.access._record(Caller(person.id), "account.link", subject=person.id, detail=profile.provider)
        return person

    def resume(self, secret: str) -> Caller:
        """Recognize a browser by its cookie."""
        access, digest = self.access, key_digest(secret)
        with self.store.reading():
            session = self.store.session(digest)
            person = self.store.person(session.person) if session else None
        now = access.now()
        if (
            session is None
            or person is None
            or person.removed is not None
            or session.expires <= now
            or session.seen + self.lengths.idle <= now
        ):
            # An old cookie is ordinary, so it is not recorded as a refusal.
            raise SignedOut(SIGN_IN, "session ended")
        if now - session.seen >= SEEN:
            with self.store.transaction():
                current = self.store.session(digest)
                if current:
                    self.store.save_session(replace(current, seen=now))
        return Caller(person.id, session=digest)

    def leave(self, caller: Caller) -> None:
        with self.store.transaction():
            self.store.drop_session(caller.session)
            self.access._record(caller, "session.end", subject=caller.person)

    # Passkeys

    def state(self, caller: Caller) -> dict:
        """Describe the session for its own pages."""
        with self.store.reading():
            person, session = self.store.person(caller.person), self.store.session(caller.session)
            if person is None or session is None:
                raise SignedOut(SIGN_IN, "session ended")
            return dict(
                email=person.email,
                name=person.name,
                owner=person.owner,
                confirmed=not person.owner or session.confirmed is not None,
                passkeys=[
                    dict(name=key.name, created=key.created) for key in self.store.passkeys(person.id)
                ],
                can_add_passkey=self._may_add(person, session),
            )

    def _may_add(self, person: Person, session: Session) -> bool:
        """A first passkey needs a session from an invite. Another one needs a recent confirmation."""
        now, recent = self.access.now(), self.access.rules.confirm
        if session.confirmed is not None and now - session.confirmed <= recent:
            return True
        return session.enroll and not self.store.passkeys(person.id) and now - session.created <= STEP

    def passkeys(self, caller: Caller) -> list[Passkey]:
        with self.store.reading():
            return self.store.passkeys(caller.person)

    def check_may_add(self, caller: Caller) -> Person:
        with self.access._request(caller, "passkey.add", write=False):
            return self._adder(caller)[0]

    def _adder(self, caller: Caller) -> tuple[Person, Session]:
        person, session = self.store.person(caller.person), self.store.session(caller.session)
        if person is None or person.removed is not None or session is None:
            raise SignedOut(SIGN_IN, "session ended")
        if not self._may_add(person, session):
            message = "Confirm with a passkey you have, or ask an owner for a new invite."
            raise Refused(message, "passkey not allowed", subject=person.id)
        most = self.lengths.passkeys
        require(len(self.store.passkeys(person.id)) < most, f"You can have up to {most} passkeys.")
        return person, session

    def add_passkey(self, caller: Caller, id: str, public_key: bytes, count: int, name: str) -> None:
        """Save a passkey the browser just made. Making it also confirms this session."""
        name = checked_name(name)
        with self.access._request(caller, "passkey.add"):
            person, session = self._adder(caller)
            now = self.access.now()
            self.store.add_passkey(Passkey(id, person.id, public_key, count, name, now))
            self.store.save_session(replace(session, confirmed=now, enroll=False))
            self.access._record(caller, "passkey.add", subject=person.id)

    def confirm(self, caller: Caller, id: str, count: int) -> None:
        """Record that this session just used one of the person's passkeys."""
        with self.access._request(caller, "passkey.use"):
            session = self.store.session(caller.session)
            known = {key.id: key for key in self.store.passkeys(caller.person)}
            if session is None:
                raise SignedOut(SIGN_IN, "session ended")
            if id not in known:
                raise Refused("That passkey does not work here.", "unknown passkey")
            self.store.use_passkey(id, count)
            self.store.save_session(replace(session, confirmed=self.access.now(), enroll=False))
            self.access._record(caller, "passkey.use", subject=caller.person)

    def fail_passkey(self, caller: Caller, detail: str) -> None:
        with self.access._request(caller, "passkey.use"):
            raise Refused("That passkey could not be confirmed. Try again.", detail)
