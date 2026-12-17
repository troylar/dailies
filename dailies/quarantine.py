"""Private staging of pinned bytes. No transport, path selection, renderer or export.

The broker supplies a dedicated trusted local SQLite connection, a separate
random key and a locally verified scope. Never open a sender's database.
"""

import hashlib
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import file_grants as grants
from .file_limits import BOUNDS, MIB
from .tracker import Error, require

DOMAIN = b"dailies.quarantine.v1\x00"
MAX_BYTES = BOUNDS["max_file_mib"][1] * MIB
OVERHEAD = 12 + 16  # nonce and authentication tag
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


def initialize(db: sqlite3.Connection, key: bytes, scope: bytes, authority: bytes) -> None:
    """Provision once in an empty database. Never initialize on a failed read."""
    _identity(key)
    _identity(scope)
    initial = grants.fingerprint(authority) + bytes(40)
    with _transaction(db, True):
        require(
            not db.execute("SELECT 1 FROM main.sqlite_schema LIMIT 1").fetchone(),
            "Choose an empty quarantine database.",
        )
        db.execute("CREATE TABLE main.custodian(proof BLOB NOT NULL)")
        db.execute("INSERT INTO main.custodian VALUES (?)", (_seal(key, scope, initial),))
        db.execute("""CREATE TABLE main.held(
            revision BLOB PRIMARY KEY, sealed BLOB NOT NULL
        ) WITHOUT ROWID""")


def _decision(db: sqlite3.Connection, key: bytes, scope: bytes) -> bytes:
    """Read the encrypted authority fingerprint, 8-byte epoch and grant digest."""
    _identity(key)
    _identity(scope)
    proof = db.execute("SELECT substr(proof,1,?) FROM main.custodian LIMIT 2", (OVERHEAD + 73,)).fetchall()
    require(len(proof) == 1, INVALID)
    state = _open(key, scope, proof[0][0])
    # The earlier offline test store had an empty proof. It is verify-only.
    require(len(state) in (0, 72), INVALID)
    return state


def authorize(
    db: sqlite3.Connection,
    key: bytes,
    scope: bytes,
    authority: bytes,
    grant: grants.Grant,
    signature: bytes,
) -> bool:
    """Apply a signed decision under the same writer lock as admission."""
    message = grant.message(scope)
    grants.verify(authority, signature, message, grants.GRANT)
    require(grant.sender != authority, grants.INVALID)
    issuer = grants.fingerprint(authority)
    updated = issuer + grant.epoch.to_bytes(8, "big") + grant.pin(scope)
    with _transaction(db, True):
        current = _decision(db, key, scope)
        require(current[:32] == issuer, grants.INVALID)
        if current == updated:
            return False
        require(grant.epoch > int.from_bytes(current[32:40], "big"), "Stale or conflicting file grant.")
        db.execute("UPDATE main.custodian SET proof=?", (_seal(key, scope, updated),))
    return True


def _lookup(db: sqlite3.Connection, key: bytes, scope: bytes, revision: bytes, digest: bytes) -> bool:
    _identity(revision)
    _identity(digest)
    row = db.execute(
        "SELECT CASE WHEN length(sealed)<=? THEN sealed END FROM main.held WHERE revision=?",
        (MAX_BYTES + OVERHEAD, revision),
    ).fetchone()
    if row is None:
        return False
    body = _open(key, scope + revision, row[0])
    require(hashlib.sha256(body).digest() == digest, INVALID)
    return True


def verify(db: sqlite3.Connection, key: bytes, scope: bytes, revision: bytes, digest: bytes) -> None:
    """Check an independently pinned revision without returning its contents."""
    with _transaction(db, False):
        _decision(db, key, scope)
        require(_lookup(db, key, scope, revision, digest), INVALID)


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
    max_bytes: int,
    byte_budget: int,
    slots: int,
) -> bool:
    """Return True only for a new revision. Limits are local, in plaintext bytes and rows."""
    require(
        all(type(x) is int and x > 0 for x in (max_bytes, byte_budget, slots))
        and max_bytes <= MAX_BYTES
        and slots <= BOUNDS["max_revisions"][1],
        "Choose valid local quarantine limits.",
    )
    require(
        type(body) is bytes and 0 < len(body) <= max_bytes and hashlib.sha256(body).digest() == digest,
        "Check the expected digest and file size.",
    )
    require(grant.sender is not None, grants.INVALID)
    grants.verify(grant.sender, signature, grant.revision(scope, revision, digest), grants.REVISION)
    with _transaction(db, True):
        current = _decision(db, key, scope)
        require(current[40:] == grant.pin(scope) and time.time() < grant.expires, grants.INVALID)
        if _lookup(db, key, scope, revision, digest):
            return False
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
        db.execute("INSERT INTO main.held VALUES (?,?)", (revision, _seal(key, scope + revision, body)))
        require(time.time() < grant.expires, grants.INVALID)
    return True
