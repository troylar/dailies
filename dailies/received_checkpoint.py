"""Commit to local receive state without reading keys, folders or remote services."""

import hashlib
import json
import sqlite3

from .team_batches import MAX_BATCH, MAX_BATCHES, fingerprint, positive
from .tracker import require

PREFIX = "streams-v1:"
INVALID = "Incomplete or invalid received progress. Verify the original workspace and backup."

# Fixed queries use primary key order. Exclude dependency match approvals, which
# recovery deliberately clears. Stream grants were already hashed by the caller.
_RECORDS = {
    "progress_streams": "SELECT scope,cursor,dispute FROM progress_streams ORDER BY scope",
    "progress_horizon": """SELECT s.scope,q.position FROM progress_horizon q
        LEFT JOIN progress_streams s ON s.scope=q.scope ORDER BY q.scope""",
    "progress_batches": """SELECT s.scope,q.position,q.digest,q.body FROM progress_batches q
        LEFT JOIN progress_streams s ON s.scope=q.scope ORDER BY q.scope,q.position""",
    "progress_events": """SELECT s.scope,q.seq,q.position,q.body FROM progress_events q
        LEFT JOIN progress_streams s ON s.scope=q.scope ORDER BY q.scope,q.seq""",
    "progress_heads": """SELECT s.scope,q.issue,q.seq FROM progress_heads q
        LEFT JOIN progress_streams s ON s.scope=q.scope ORDER BY q.scope,q.issue""",
    "progress_counts": """SELECT s.scope,q.grant_hash,q.cursor,q.totals FROM progress_counts q
        LEFT JOIN progress_streams s ON s.scope=q.scope ORDER BY q.scope""",
}


def _position(value: object, *, allow_zero: bool = False) -> bool:
    return type(value) is int and (0 if allow_zero else 1) <= value <= MAX_BATCHES


def _body(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_BATCH


def _validate(table: str, row: tuple) -> None:
    require(fingerprint(row[0]), INVALID)
    if table == "progress_streams":
        _, cursor, dispute = row
        require(
            _position(cursor, allow_zero=True)
            and (dispute is None or (_position(dispute) and cursor < dispute)),
            INVALID,
        )
    elif table == "progress_batches":
        _, position, identity, body = row
        require(_position(position) and fingerprint(identity) and (body is None or _body(body)), INVALID)
    elif table == "progress_events":
        require(positive(row[1]) and _position(row[2]) and _body(row[3]), INVALID)
    elif table == "progress_heads":
        require(fingerprint(row[1]) and positive(row[2]), INVALID)
    elif table == "progress_counts":
        require(fingerprint(row[1]) and _position(row[2], allow_zero=True) and _body(row[3]), INVALID)
    else:
        require(_position(row[1]), INVALID)


def capture(db: sqlite3.Connection, outbox: str) -> tuple[str, int]:
    """Extend an outbox checkpoint with ordered local records in the same transaction."""
    digest = hashlib.sha256((PREFIX + outbox).encode("ascii"))
    present = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'progress_%'"
        )
    } & _RECORDS.keys()
    require(not present or present == _RECORDS.keys(), INVALID)
    batches = 0
    for table, query in _RECORDS.items():
        digest.update(table.encode("ascii") + b"\n")
        if not present:
            continue
        for row in db.execute(query):
            _validate(table, row)
            if table == "progress_batches":
                batches += 1
            digest.update(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
    return PREFIX + digest.hexdigest(), batches
