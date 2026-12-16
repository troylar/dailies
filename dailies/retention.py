"""Owner-reviewed retention decisions for one homogeneous archive stream."""

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from . import custody
from .rollouts import encoded
from .team_notices import _ml_dsa
from .tracker import Error, require

DOMAIN = b"dailies.archive.schedule.mldsa65.v1"


@dataclass(frozen=True)
class Schedule:
    policy: str
    jurisdiction: str
    classification: str | None
    expected: int
    closed: date | None
    days: int
    reopened: bool = False
    place: tuple[str, ...] = ()
    release: tuple[str, ...] = ()


@dataclass(frozen=True)
class Proposal:
    body: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.body).hexdigest()

    def sign(self, signer) -> bytes:
        """Sign the exact preview with a dedicated records-owner key."""
        with _ml_dsa() as provider:
            require(isinstance(signer, provider.MLDSA65PrivateKey), "Expected a records signing key.")
            return signer.sign(self.body, DOMAIN)


@dataclass(frozen=True)
class Review:
    reason: str
    holds: tuple[str, ...]
    due: date | None
    missing: tuple[int, ...]
    conflicts: tuple[int, ...]


def initialize(db: sqlite3.Connection) -> None:
    """Add the append-only decision history to a provisioned archive."""
    db.execute("""CREATE TABLE schedules(
        archive TEXT NOT NULL, stream TEXT NOT NULL, revision INTEGER NOT NULL,
        body BLOB NOT NULL, signature BLOB NOT NULL,
        PRIMARY KEY(archive,stream,revision)) WITHOUT ROWID""")


@dataclass(frozen=True)
class Stream:
    archive: str
    stream: str
    custodian: bytes
    owner: bytes

    def __post_init__(self):
        custody._check(self.archive, self.stream, 1)
        require(
            all(type(k) is bytes and len(k) == 1952 for k in (self.owner, self.custodian))
            and self.owner != self.custodian,
            "Pin distinct archive and records keys.",
        )

    def _scope(self) -> list[str]:
        return [self.archive, self.stream, hashlib.sha256(self.custodian).hexdigest()]

    def _verify(self, body: bytes, signature: bytes) -> None:
        try:
            custody._verify(self.owner, body, signature, DOMAIN)
        except Error as exc:
            raise Error("Cannot verify the records owner's decision.") from exc

    def _latest(self, db: sqlite3.Connection, offset: int = 0) -> dict:
        row = db.execute(
            """SELECT revision,body,signature FROM schedules WHERE archive=? AND stream=?
                         ORDER BY revision DESC LIMIT 1 OFFSET ?""",
            (self.archive, self.stream, offset),
        ).fetchone()
        if row is None:
            return dict(revision=0, holds=[], due=None, digest=None, expected=0)
        return self._read(row)

    def _read(self, row: tuple) -> dict:
        revision, body, signature = row
        require(type(body) is bytes and len(body) <= 65536, "Invalid decision size.")
        self._verify(body, signature)
        state = json.loads(body)
        require(state["scope"] == self._scope() and state["revision"] == revision, "Wrong decision scope.")
        return dict(state, digest=Proposal(body).digest)

    def audit(self, db: sqlite3.Connection, current: str) -> int:
        """Check the complete history against a separately held digest in one ordered scan."""
        require(not db.in_transaction, "Use an idle archive connection.")
        return self._audit_snapshot(db, current)

    def _audit_snapshot(self, db: sqlite3.Connection, current: str) -> int:
        previous = None
        count = 0
        for row in db.execute(
            """SELECT revision,body,signature FROM schedules WHERE archive=? AND stream=?
               ORDER BY revision""",
            (self.archive, self.stream),
        ):
            decision = self._read(row)
            count += 1
            require(
                decision["revision"] == count and decision["parent"] == previous,
                "Incomplete decision history.",
            )
            previous = decision["digest"]
        require(current and previous == current, "Missing or stale retention decision.")
        return count

    def preview(self, db: sqlite3.Connection, parent: str | None, rule: Schedule) -> Proposal:
        """Bind the proposed impact to the independently known current decision."""
        return self._derive(self._latest(db), parent, rule)

    def _derive(self, old: dict, parent: str | None, rule: Schedule) -> Proposal:
        custody._check(self.archive, self.stream, rule.expected)
        require(
            type(rule.days) is int
            and 0 <= rule.days <= 365000
            and type(rule.reopened) is bool
            and (rule.closed is None or type(rule.closed) is date),
            "Invalid retention period or trigger.",
        )
        for group in (rule.place, rule.release):
            require(type(group) is tuple and len(group) <= 128, "Invalid hold list.")
        labels = (rule.policy, rule.jurisdiction, *rule.place, *rule.release)
        if rule.classification is not None:
            labels += (rule.classification,)
        require(
            all(isinstance(label, str) and custody.LABEL.fullmatch(label) for label in labels),
            "Use opaque schedule and hold labels.",
        )
        require(old["digest"] == parent, "Refresh the current decision before proposing changes.")
        require(rule.expected >= old["expected"], "Cannot reduce the expected archive count.")
        holds = set(old["holds"])
        add, remove = set(rule.place), set(rule.release)
        require(
            len(add) == len(rule.place)
            and len(remove) == len(rule.release)
            and not add.intersection(holds)
            and remove <= holds,
            "Invalid hold change.",
        )
        holds = (holds - remove) | add
        require(len(holds) <= 128, "Too many open holds.")
        due = old["due"]
        if rule.closed is not None:
            require(rule.days <= (date.max - rule.closed).days, "Retention date outside supported range.")
            due = max(due or "", (rule.closed + timedelta(days=rule.days)).isoformat())
        changes = asdict(rule)
        changes["closed"] = rule.closed.isoformat() if rule.closed else None
        return Proposal(
            encoded(
                dict(
                    scope=self._scope(),
                    revision=old["revision"] + 1,
                    parent=parent,
                    holds=sorted(holds),
                    due=due,
                    **changes,
                )
            )
        )

    def apply(self, db: sqlite3.Connection, parent: str | None, rule: Schedule, signature: bytes) -> str:
        """Recompute inside the transaction. Return the digest for external checkpointing."""
        require(not db.in_transaction, "Use an idle archive connection.")
        db.execute("BEGIN IMMEDIATE")
        try:
            old = self._latest(db)
            retry = old["revision"] and old["parent"] == parent
            proposed = self._derive(self._latest(db, 1) if retry else old, parent, rule)
            self._verify(proposed.body, signature)
            if retry:
                require(old["digest"] == proposed.digest, "Competing decision. Refresh the current policy.")
            else:
                db.execute(
                    "INSERT INTO schedules VALUES(?,?,?,?,?)",
                    (self.archive, self.stream, old["revision"] + 1, proposed.body, signature),
                )
            db.execute("COMMIT")
            return proposed.digest
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def review(self, db: sqlite3.Connection, current: str, on: date) -> Review:
        """Use one read snapshot. No result permits deletion."""
        require(not db.in_transaction and type(on) is date, "Use an idle connection and a review date.")
        db.execute("BEGIN")
        try:
            state = self._latest(db)
            self._audit_snapshot(db, current)
            recovery = custody._recover_snapshot(
                db, self.custodian, self.archive, self.stream, state["expected"]
            )
        finally:
            db.execute("ROLLBACK")
        due = date.fromisoformat(state["due"]) if state["due"] else None
        reasons = (
            (state["holds"], "held"),
            (state["reopened"], "reopened"),
            (not state["classification"], "missing classification"),
            (not state["closed"], "missing closure"),
            (recovery.conflicts, "conflicting records"),
            (recovery.missing, "missing records"),
            (due is None or on < due, "retention period"),
            (True, "needs owner review"),
        )
        return Review(
            next(reason for active, reason in reasons if active),
            tuple(state["holds"]),
            due,
            recovery.missing,
            recovery.conflicts,
        )
