"""Independent archive for already authorized, encrypted records.

A stream is a bounded segment. Callers provision a separate SQLite database,
a dedicated signing authority and an independent expected sequence count.
"""

import hashlib
import re
import sqlite3
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature

from .rollouts import encoded
from .team_notices import _ml_dsa
from .tracker import Error, require

DOMAIN = b"dailies.archive.custody.mldsa65.v1"
CONFLICT = b"dailies.archive.conflict.mldsa65.v1"
MAX_RECORD = 1024 * 1024
MAX_SEGMENT = 64 * MAX_RECORD
MAX_SEQUENCE = 10_000
LABEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


@dataclass(frozen=True)
class Recovery:
    records: tuple[bytes, ...] | None
    missing: tuple[int, ...]
    conflicts: tuple[int, ...]


def initialize(db: sqlite3.Connection) -> None:
    """Create once in a fresh, independently provisioned archive."""
    db.execute("""CREATE TABLE segments(
        archive TEXT NOT NULL, stream TEXT NOT NULL, authority BLOB NOT NULL, size INTEGER NOT NULL,
        PRIMARY KEY(archive,stream)) WITHOUT ROWID""")
    db.execute("""CREATE TABLE custody(
        archive TEXT NOT NULL, stream TEXT NOT NULL, seq INTEGER NOT NULL,
        slot INTEGER NOT NULL CHECK(slot IN (0,1)),
        payload BLOB NOT NULL, receipt BLOB NOT NULL,
        PRIMARY KEY(archive,stream,seq,slot)) WITHOUT ROWID""")


def _check(archive: str, stream: str, number: int) -> None:
    require(
        all(isinstance(x, str) and LABEL.fullmatch(x) for x in (archive, stream)),
        "Invalid archive or stream.",
    )
    require(type(number) is int and 1 <= number <= MAX_SEQUENCE, "Invalid archive sequence.")


def _message(archive: str, stream: str, seq: int, payload: bytes) -> bytes:
    _check(archive, stream, seq)
    require(type(payload) is bytes and 0 < len(payload) <= MAX_RECORD, "Invalid encrypted record size.")
    return encoded([archive, stream, seq, hashlib.sha256(payload).hexdigest()])


def verify(authority: bytes, archive: str, stream: str, seq: int, payload: bytes, receipt: bytes) -> None:
    """Check the exact submission against a caller-pinned ML-DSA-65 public key."""
    _verify(authority, _message(archive, stream, seq, payload), receipt, DOMAIN)


def _verify(authority: bytes, data: bytes, receipt: bytes, domain: bytes) -> None:
    require(
        type(authority) is bytes
        and len(authority) == 1952
        and type(receipt) is bytes
        and len(receipt) == 3309,
        "Invalid custody proof size.",
    )
    with _ml_dsa() as provider:
        try:
            provider.MLDSA65PublicKey.from_public_bytes(authority).verify(receipt, data, domain)
        except (InvalidSignature, ValueError) as exc:
            raise Error("Invalid custody receipt.") from exc


def submit(
    db: sqlite3.Connection, signer, authority: bytes, archive: str, stream: str, seq: int, payload: bytes
) -> bytes:
    """Return a stable receipt only after commit. Quarantine a conflicting submission."""
    data = _message(archive, stream, seq, payload)
    require(not db.in_transaction, "Custody requires an idle archive connection.")
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("INSERT OR IGNORE INTO segments VALUES(?,?,?,0)", (archive, stream, authority))
        pin, size = db.execute(
            "SELECT authority,size FROM segments WHERE archive=? AND stream=?", (archive, stream)
        ).fetchone()
        require(pin == authority, "Archive authority changed.")
        rows = db.execute(
            "SELECT slot,payload,receipt FROM custody WHERE archive=? AND stream=? AND seq=? ORDER BY slot",
            (archive, stream, seq),
        ).fetchall()
        require(len(rows) < 2, "Archive sequence already in conflict.")
        if rows:
            slot, original, receipt = rows[0]
            require(slot == 0, "Incomplete custody evidence.")
            verify(authority, archive, stream, seq, original, receipt)
        conflict = bool(rows) and original != payload
        if not rows or conflict:
            domain = DOMAIN
            if conflict:
                domain = CONFLICT
                payload = hashlib.sha256(payload).digest()
                data = _message(archive, stream, seq, payload)
            else:
                require(size + len(payload) <= MAX_SEGMENT, "Start a new archive segment.")
                db.execute(
                    "UPDATE segments SET size=size+? WHERE archive=? AND stream=?",
                    (len(payload), archive, stream),
                )
            with _ml_dsa() as provider:
                require(isinstance(signer, provider.MLDSA65PrivateKey), "Expected an archive signing key.")
                receipt = signer.sign(data, domain)
            _verify(authority, data, receipt, domain)
            db.execute(
                "INSERT INTO custody VALUES (?,?,?,?,?,?)",
                (archive, stream, seq, len(rows), payload, receipt),
            )
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    require(
        not conflict,
        "Conflicting record quarantined by digest. Review the original and the conflicting submission.",
    )
    return receipt


def recover(db: sqlite3.Connection, authority: bytes, archive: str, stream: str, expected: int) -> Recovery:
    """Verify one read snapshot. Never return a partially reconstructed history."""
    _check(archive, stream, expected)
    require(not db.in_transaction, "Custody requires an idle archive connection.")
    return _recover_snapshot(db, authority, archive, stream, expected)


def _recover_snapshot(
    db: sqlite3.Connection, authority: bytes, archive: str, stream: str, expected: int
) -> Recovery:
    records = {}
    conflicts = []
    total = 0
    for seq, slot, payload, receipt in db.execute(
        "SELECT seq,slot,payload,receipt FROM custody WHERE archive=? AND stream=? ORDER BY seq,slot",
        (archive, stream),
    ):
        _verify(authority, _message(archive, stream, seq, payload), receipt, CONFLICT if slot else DOMAIN)
        require(seq <= expected, "Check the expected archive count.")
        if slot:
            conflicts.append(seq)
        else:
            total += len(payload)
            require(total <= MAX_SEGMENT, "Archive segment exceeds recovery limit.")
            records[seq] = payload
    missing = tuple(n for n in range(1, expected + 1) if n not in records)
    return Recovery(None if missing or conflicts else tuple(records.values()), missing, tuple(conflicts))
