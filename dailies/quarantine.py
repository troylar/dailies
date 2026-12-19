"""Private staging of pinned bytes. No transport, path selection, renderer or export.

The broker supplies a dedicated trusted local SQLite connection, a separate
random key and a locally verified scope. Never open a sender's database.
"""

import hashlib
import io
import os
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import file_grants as grants
from .file_limits import BOUNDS, MIB
from .tracker import Error, require

DOMAIN = b"dailies.quarantine.v1\x00"
MAX_BYTES = BOUNDS["max_file_mib"][1] * MIB
OVERHEAD = 12 + 16  # nonce and authentication tag
DECISION_SIZE = 104  # issuer, epoch, decision digest, random store identifier
MAX_SLOTS = BOUNDS["max_revisions"][1]
RECOVERY = (
    "Cannot verify quarantine recovery record. Check independent custody and restore the latest copy."
)
INVALID = "Cannot verify quarantine. Check the local store, key and revision."


def _identity(value: bytes) -> None:
    require(type(value) is bytes and len(value) == 32, "Expected a 32-byte local identifier or key.")


@contextmanager
def _transaction(db: sqlite3.Connection, write: bool) -> Iterator[None]:
    require(not db.in_transaction, "Use a dedicated idle quarantine connection.")
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    finally:
        if db.in_transaction:
            db.execute("ROLLBACK")


def _seal(key: bytes, context: bytes, data: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, DOMAIN + context)


def _open(key: bytes, context: bytes, sealed: bytes) -> bytes:
    require(type(sealed) is bytes and len(sealed) >= OVERHEAD, INVALID)
    try:
        return AESGCM(key).decrypt(sealed[:12], sealed[12:], DOMAIN + context)
    except InvalidTag:
        raise Error(INVALID) from None


@contextmanager
def _paired(db: sqlite3.Connection, witness: sqlite3.Connection, *, write: bool = True) -> Iterator[None]:
    """The independent witness commits first. Exact retries can finish a split commit."""
    main = db.execute("PRAGMA database_list").fetchone()[2]
    other = witness.execute("PRAGMA database_list").fetchone()[2]
    require(
        bool(other)
        and (not main or not os.path.samefile(main, other))
        and witness.execute("PRAGMA main.synchronous").fetchone()[0] >= 2
        and witness.execute("PRAGMA main.journal_mode").fetchone()[0] not in ("off", "memory"),
        RECOVERY,
    )
    with _transaction(db, write), _transaction(witness, write):
        yield


def initialize(
    db: sqlite3.Connection, key: bytes, scope: bytes, authority: bytes, *, witness: sqlite3.Connection
) -> None:
    """Provision two empty, independently retained databases. Never enroll a restored copy."""
    _identity(key)
    _identity(scope)
    initial = grants.fingerprint(authority) + bytes(40) + os.urandom(32)
    with _paired(db, witness):
        for store in (db, witness):
            require(
                not store.execute("SELECT 1 FROM main.sqlite_schema LIMIT 1").fetchone(),
                "Choose empty, independent quarantine and recovery databases.",
            )
        db.execute("CREATE TABLE main.custodian(proof BLOB NOT NULL)")
        db.execute("INSERT INTO main.custodian VALUES (?)", (_seal(key, scope, initial),))
        db.execute("""CREATE TABLE main.held(
            revision BLOB PRIMARY KEY, sealed BLOB NOT NULL
        ) WITHOUT ROWID""")
        witness.execute("CREATE TABLE main.recovery(proof BLOB NOT NULL)")
        witness.execute("INSERT INTO main.recovery VALUES (?)", (_seal(key, b"recovery" + scope, initial),))


def _decision(db: sqlite3.Connection, key: bytes, scope: bytes) -> bytes:
    """Older records can be verified but never used to authorize a write."""
    _identity(key)
    _identity(scope)
    proof = db.execute(
        "SELECT substr(proof,1,?) FROM main.custodian LIMIT 2", (OVERHEAD + DECISION_SIZE + 1,)
    ).fetchall()
    require(len(proof) == 1, INVALID)
    state = _open(key, scope, proof[0][0])
    require(len(state) in (0, 72, DECISION_SIZE), INVALID)
    return state


def _read_pair(
    db: sqlite3.Connection, witness: sqlite3.Connection, key: bytes, scope: bytes
) -> tuple[bytes, bytes, dict[bytes, bytes]]:
    local = _decision(db, key, scope)
    require(len(local) == DECISION_SIZE, RECOVERY)
    limit = OVERHEAD + DECISION_SIZE + 64 * MAX_SLOTS
    require(
        witness.execute(
            "SELECT 1 FROM main.sqlite_schema WHERE type='table' AND name='recovery'"
        ).fetchone(),
        RECOVERY,
    )
    rows = witness.execute("SELECT substr(proof,1,?) FROM main.recovery LIMIT 2", (limit + 1,)).fetchall()
    require(len(rows) == 1 and type(rows[0][0]) is bytes and len(rows[0][0]) <= limit, RECOVERY)
    state = _open(key, b"recovery" + scope, rows[0][0])
    current = state[:DECISION_SIZE]
    require(
        local[72:] == current[72:]
        and local[:32] == current[:32]
        and (local == current or local[32:40] < current[32:40]),
        RECOVERY,
    )
    # At most 200 fixed-width pairs of revision IDs and content digests.
    pins = {state[i : i + 32]: state[i + 32 : i + 64] for i in range(DECISION_SIZE, len(state), 64)}
    require(len(state) == DECISION_SIZE + 64 * len(pins), RECOVERY)
    return local, current, pins


def _save(
    witness: sqlite3.Connection, key: bytes, scope: bytes, decision: bytes, pins: dict[bytes, bytes]
) -> None:
    state = decision + b"".join(rev + digest for rev, digest in pins.items())
    witness.execute("UPDATE main.recovery SET proof=?", (_seal(key, b"recovery" + scope, state),))


def authorize(
    db: sqlite3.Connection,
    key: bytes,
    scope: bytes,
    authority: bytes,
    grant: grants.Grant,
    signature: bytes,
    *,
    witness: sqlite3.Connection,
) -> bool:
    """Apply a signed decision under the same writer lock as admission."""
    message = grant.message(scope)
    grants.verify(authority, signature, message, grants.GRANT)
    require(grant.sender != authority, grants.INVALID)
    issuer = grants.fingerprint(authority)
    with _paired(db, witness):
        local, current, pins = _read_pair(db, witness, key, scope)
        require(current[:32] == issuer, grants.INVALID)
        updated = issuer + grant.epoch.to_bytes(8, "big") + grant.pin(scope) + current[72:]
        if updated != current:
            require(grant.epoch > int.from_bytes(current[32:40], "big"), "Stale or conflicting file grant.")
            _save(witness, key, scope, updated, pins)
        elif local == current:
            return False
        db.execute("UPDATE main.custodian SET proof=?", (_seal(key, scope, updated),))
    return True


def _lookup(db: sqlite3.Connection, key: bytes, scope: bytes, revision: bytes, digest: bytes) -> int | None:
    _identity(revision)
    _identity(digest)
    row = db.execute(
        "SELECT CASE WHEN length(sealed)<=? THEN sealed END FROM main.held WHERE revision=?",
        (MAX_BYTES + OVERHEAD, revision),
    ).fetchone()
    if row is None:
        return None
    body = _open(key, scope + revision, row[0])
    require(hashlib.sha256(body).digest() == digest, INVALID)
    return len(body)


def verify(db: sqlite3.Connection, key: bytes, scope: bytes, revision: bytes, digest: bytes) -> None:
    """Check an independently pinned revision without returning its contents."""
    with _transaction(db, False):
        _decision(db, key, scope)
        require(_lookup(db, key, scope, revision, digest) is not None, INVALID)


def _present(db: sqlite3.Connection, pins: dict[bytes, bytes]) -> set[bytes]:
    existing = {
        row[0]
        for row in db.execute(
            "SELECT CASE WHEN typeof(revision)='blob' AND length(revision)=32 THEN revision END FROM main.held LIMIT ?",
            (MAX_SLOTS + 1,),
        )
    }
    require(existing <= pins.keys(), RECOVERY)
    return existing


@dataclass(frozen=True)
class Inventory:
    """Opaque IDs in byte order. Presence alone never verifies content."""

    decision_behind: bool
    present: tuple[bytes, ...]
    missing: tuple[bytes, ...]


def inventory(
    db: sqlite3.Connection, key: bytes, scope: bytes, *, witness: sqlite3.Connection
) -> Inventory:
    """Compare at most 200 revision IDs to independent custody without opening bodies."""
    with _paired(db, witness, write=False):
        local, current, pins = _read_pair(db, witness, key, scope)
        present = _present(db, pins)
        return Inventory(local != current, tuple(sorted(present)), tuple(sorted(pins.keys() - present)))


def verified_size(
    db: sqlite3.Connection, key: bytes, scope: bytes, revision: bytes, *, witness: sqlite3.Connection
) -> int:
    """Verify one revision against custody and return only its plaintext byte count."""
    _identity(revision)
    with _paired(db, witness, write=False):
        local, current, pins = _read_pair(db, witness, key, scope)
        require(local == current and revision in pins, RECOVERY)
        size = _lookup(db, key, scope, revision, pins[revision])
        if size is None:
            raise Error(RECOVERY)
        return size


def hold(
    db: sqlite3.Connection,
    key: bytes,
    scope: bytes,
    revision: bytes,
    digest: bytes,
    body: bytes,
    *,
    grant: grants.Grant,
    signature: bytes,
    witness: sqlite3.Connection,
    max_bytes: int,
    byte_budget: int,
    slots: int,
) -> bool:
    """Return True only for a new revision. Limits are local, in plaintext bytes and rows."""
    require(
        all(type(x) is int and x > 0 for x in (max_bytes, byte_budget, slots))
        and max_bytes <= MAX_BYTES
        and slots <= MAX_SLOTS,
        "Choose valid local quarantine limits.",
    )
    require(
        type(body) is bytes and 0 < len(body) <= max_bytes and hashlib.sha256(body).digest() == digest,
        "Check the expected digest and file size.",
    )
    require(grant.sender is not None, grants.INVALID)
    grants.verify(grant.sender, signature, grant.revision(scope, revision, digest), grants.REVISION)
    with _paired(db, witness):
        local, current, pins = _read_pair(db, witness, key, scope)
        require(local == current, RECOVERY)
        require(current[40:72] == grant.pin(scope) and time.time() < grant.expires, grants.INVALID)
        existing = _present(db, pins)
        if revision in pins:
            require(pins[revision] == digest, INVALID)
        if _lookup(db, key, scope, revision, digest) is not None:
            return False
        # After restore allow exact repair of missing revisions before new work.
        require(revision in pins or existing == pins.keys(), RECOVERY)
        count, used, malformed = db.execute(
            """SELECT count(*),coalesce(sum(length(sealed)),0),
               max(typeof(sealed) != 'blob' OR length(sealed) <= ? OR length(sealed) > ?)
               FROM main.held""",
            (OVERHEAD, MAX_BYTES + OVERHEAD),
        ).fetchone()
        require(not malformed, INVALID)
        require(
            count < slots and used - count * OVERHEAD + len(body) <= byte_budget,
            "Quarantine limit reached.",
        )
        if revision not in pins:
            pins[revision] = digest
            _save(witness, key, scope, current, pins)
        db.execute("INSERT INTO main.held VALUES (?,?)", (revision, _seal(key, scope + revision, body)))
        require(time.time() < grant.expires, grants.INVALID)
    return True


EXPORT_REVIEW = b"dailies.local-export-review.v5"
REVIEW_ERROR = "Export review unavailable or changed. Review the local destination and permissions again."


def _directory_chain(path: Path, handles: ExitStack) -> tuple[tuple, int | None]:
    """Bind observed local directory identities. This is not a sandbox or an export primitive."""
    require(path.is_absolute() and ".." not in path.parts and len(path.parts) <= 128, REVIEW_ERROR)
    require(not path.anchor.startswith(("//", r"\\")), REVIEW_ERROR)
    chain = []
    descriptor = None
    for parent in reversed(path.parents):
        native_id = None
        if sys.platform == "win32":
            from . import windows_directory

            native_id = windows_directory.pin(parent, handles)
            entry = os.lstat(parent)
        else:
            require(sys.platform in ("darwin", "linux"), REVIEW_ERROR)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            component = parent.anchor if descriptor is None else parent.name
            descriptor = os.open(component, flags, dir_fd=descriptor)
            handles.callback(os.close, descriptor)
            entry = os.fstat(descriptor)
        require(
            stat.S_ISDIR(entry.st_mode)
            and not (getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and entry.st_ino != 0,
            REVIEW_ERROR,
        )
        # Exclude timestamps. An unrelated sibling can change a directory's mtime.
        chain.append((entry.st_dev, entry.st_ino, entry.st_mode, entry.st_uid, entry.st_gid, native_id))
    return tuple(chain), descriptor


@dataclass(frozen=True)
class LocalChoice:
    """Trusted broker selection. Bind a live destination handle, never a sender path."""

    reservation: io.FileIO
    policy: bytes
    approver: bytes

    @property
    def destination(self) -> bytes:
        with ExitStack() as handles:
            return self.pin(handles)

    def pin(self, handles: ExitStack) -> bytes:
        """Keep the observed ancestors alive in the caller's stack until review ends."""
        file = self.reservation
        require(type(file) is io.FileIO and not file.closed and file.mode == "xb", REVIEW_ERROR)
        path = file.name
        require(type(path) is str and os.path.isabs(path), REVIEW_ERROR)
        try:
            chain, parent = _directory_chain(Path(path), handles)
            held = os.fstat(file.fileno())
            named = os.lstat(path) if parent is None else os.lstat(Path(path).name, dir_fd=parent)
        except (OSError, ValueError):
            raise Error(REVIEW_ERROR) from None
        require(
            stat.S_ISREG(held.st_mode)
            and stat.S_ISREG(named.st_mode)
            and not getattr(named, "st_reparse_tag", 0)
            and not (getattr(named, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and held.st_ino != 0
            and os.path.samestat(held, named)
            and held.st_nlink == named.st_nlink == 1
            and held.st_size == named.st_size == 0,
            REVIEW_ERROR,
        )
        # File identifiers may be wider than 64 bits. Keep the local name and
        # platform metadata out of the signed message and any remote fixture.
        facts = (chain, held.st_dev, held.st_ino, held.st_mode, held.st_mtime_ns, held.st_ctime_ns)
        return hashlib.sha256(
            EXPORT_REVIEW + os.fsencode(path) + b"\0" + repr(facts).encode("ascii")
        ).digest()


@dataclass(frozen=True)
class ExportRequest:
    """Ephemeral review metadata. No file contents or permission to perform I/O."""

    nonce: bytes
    scope: bytes
    decision: bytes
    revision: bytes
    digest: bytes
    size: int
    destination: bytes
    policy: bytes
    approver_pin: bytes
    expires: int

    def message(self) -> bytes:
        """Fixed-width values issued by the local broker, with an exclusive UTC deadline."""
        return (
            self.nonce
            + self.scope
            + self.decision
            + self.revision
            + self.digest
            + self.size.to_bytes(8, "big")
            + self.destination
            + self.policy
            + self.approver_pin
            + self.expires.to_bytes(8, "big")
        )


def review_export(
    db: sqlite3.Connection,
    key: bytes,
    scope: bytes,
    revision: bytes,
    *,
    witness: sqlite3.Connection,
    grant: grants.Grant,
    signature: bytes,
    resolve: Callable[[], LocalChoice | None],
    decide: Callable[[ExportRequest], bytes | None],
) -> None:
    """Rehearse local consent, without opening a destination or returning a reusable permit.

    The trusted caller supplies the current policy and local selection independently
    of the sender. Do not hold a database transaction across the human decision.
    """
    _identity(revision)
    choice = resolve()
    require(type(choice) is LocalChoice and grant.sender is not None, REVIEW_ERROR)
    _identity(choice.policy)
    approver = grants.fingerprint(choice.approver)
    require(choice.approver != grant.sender, REVIEW_ERROR)
    permission = grant.pin(scope)

    def snapshot() -> tuple[bytes, bytes, int]:
        with _paired(db, witness, write=False):
            local, current, pins = _read_pair(db, witness, key, scope)
            require(local == current and revision in pins, RECOVERY)
            require(current[:32] != approver and current[40:72] == permission, REVIEW_ERROR)
            digest = pins[revision]
            size = _lookup(db, key, scope, revision, digest)
            if size is None:
                raise Error(RECOVERY)
            return current, digest, size

    with ExitStack() as handles:
        destination = choice.pin(handles)
        decision, digest, size = snapshot()
        grants.verify(grant.sender, signature, grant.revision(scope, revision, digest), grants.REVISION)
        started = int(time.time())
        deadline = time.monotonic() + 300
        expires = min(started + 300, grant.expires)
        require(started < expires, REVIEW_ERROR)
        request = ExportRequest(
            os.urandom(32),
            scope,
            decision,
            revision,
            digest,
            size,
            destination,
            choice.policy,
            approver,
            expires,
        )
        message = request.message()
        consent = decide(request)
        require(consent is not None, REVIEW_ERROR)
        grants.verify(choice.approver, consent, message, EXPORT_REVIEW)
        require(resolve() == choice, REVIEW_ERROR)
        require(snapshot() == (decision, digest, size), REVIEW_ERROR)
        require(choice.destination == destination, REVIEW_ERROR)
        require(started <= time.time() < expires and time.monotonic() < deadline, REVIEW_ERROR)
