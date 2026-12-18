"""Durable commitments to authenticated folder snapshots in one local workspace."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .tracker import require


def workspace_path(store):
    return store.workspace or store.db.execute("PRAGMA database_list").fetchone()[2]


def namespace(exchange, recipient):
    scope = json.dumps([exchange, recipient], separators=(",", ":")).encode()
    return "team-checkpoint-v1:" + hashlib.sha256(scope).hexdigest() + ":"


def decode(text):
    point = json.loads(text)
    require(
        isinstance(point, list)
        and len(point) == 2
        and type(point[0]) is int
        and 0 < point[0] < 2**53
        and (point[1] is None or (isinstance(point[1], str) and re.fullmatch("[0-9a-f]{64}", point[1]))),
        "Invalid stored team checkpoint.",
    )
    return tuple(point)


def read(db, prefix, sources):
    if not sources:
        return {}
    placeholders = ",".join("?" for _ in sources)
    rows = db.execute(
        f"SELECT key,value FROM metadata WHERE key IN ({placeholders})",
        tuple(prefix + source for source in sources),
    )
    return {key.removeprefix(prefix): decode(value) for key, value in rows}


def load(path, prefix, sources):
    from .storage import Store

    with closing(Store(path, read_only=True).db) as db:
        return read(db, prefix, sources)


def advance(current, candidate):
    if current is None or candidate[0] > current[0]:
        return candidate
    if candidate[0] < current[0] or candidate == current:
        return current
    # Two authenticated outcomes at one revision are sufficient to withhold it.
    return current[0], None


def record(path, prefix, candidates, *, trust=None):
    from .storage import Store

    with closing(Store(path, existing=True).db) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if trust is not None:
            require(
                not retired(db, trust["exchange"], trust["publishers"]),
                "Publisher retirement changed. Retry the checkpoint.",
            )
        previous = read(db, prefix, candidates)
        changed = {}
        for source, candidate in candidates.items():
            point = advance(previous.get(source), candidate)
            if point != previous.get(source):
                db.execute(
                    "INSERT OR REPLACE INTO metadata VALUES (?, ?)",
                    (prefix + source, json.dumps(point)),
                )
                changed[source] = point
        return changed


def retirement_key(exchange, public):
    scope = json.dumps([exchange, public], separators=(",", ":")).encode()
    return "team-retired-v1:" + hashlib.sha256(scope).hexdigest()


def retired(db, exchange, publishers):
    # Bound the lookup by the configured publishers, independent of workspace history.
    keys = {source: retirement_key(exchange, entry["public_key"]) for source, entry in publishers.items()}
    if not keys:
        return set()
    marks = ",".join("?" for _ in keys)
    rows = dict(db.execute(f"SELECT key,value FROM metadata WHERE key IN ({marks})", tuple(keys.values())))
    require(all(value == "1" for value in rows.values()), "Invalid local publisher retirement record.")
    return {source for source, key in keys.items() if key in rows}


def is_retired(db, exchange: str, public_key: str) -> bool:
    """Check a previously validated publisher in the caller's transaction."""
    key = retirement_key(exchange, public_key)
    current = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
    require(current in (None, ("1",)), "Invalid local publisher retirement record.")
    return current is not None


def retire(path, exchange, public_key, confirm, *, notice=None, authority=None):
    from .storage import Store
    from .team import EXCHANGE

    details = {}
    if notice is not None:
        from . import team_notices

        details = team_notices.verify(notice, exchange, authority)
        public_key = details.pop("public_key")
    else:
        require(authority is None, "Use --authority only with --notice.")
    require(EXCHANGE.fullmatch(exchange), "Choose a lowercase exchange name.")
    require(re.fullmatch("[0-9a-f]{64}", public_key), "Expected a lowercase publisher public key.")
    key = retirement_key(exchange, public_key)
    with closing(Store(path, read_only=confirm is None, existing=True).db) as db, db:
        if confirm:
            db.execute("BEGIN IMMEDIATE")
        (source,) = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone() or (None,)
        require(isinstance(source, str) and source, "Missing workspace identity.")
        approval = f"{source}:{key}"
        if details:
            require(details["expires"] > team_notices.today().isoformat(), "Retirement notice expired.")
            approval += f":{authority}:{details['notice_digest']}"
        token = hashlib.sha256(approval.encode()).hexdigest()[:16]
        require(
            confirm is None or confirm == token,
            "Preview this workspace, exchange and key again before confirming.",
        )
        already = is_retired(db, exchange, public_key)
        changed = bool(confirm and not already)
        if changed:
            db.execute("INSERT INTO metadata VALUES (?, '1')", (key,))
    return dict(
        exchange=exchange,
        public_key=public_key,
        retired=already or changed,
        changed=changed,
        confirmation=None if already or changed else token,
        **details,
    )


def receiver_policy(path, prefix, trust):
    from .storage import Store

    with closing(Store(path, read_only=True).db) as db:
        db.execute("BEGIN")
        publishers = trust["publishers"]
        blocked = retired(db, trust["exchange"], publishers)
        return read(db, prefix, publishers.keys() - blocked), blocked


RECORD_HEADER = b"dailies.retirements.v1\n"
MAX_RECORDS = 100_000


def _receiver_digest(db, domain="retirements-v1"):
    row = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
    require(row and isinstance(row[0], str) and row[0], "Missing workspace identity.")
    return hashlib.sha256(json.dumps([domain, row[0]]).encode())


OUTBOX_PREFIX = "outbox-v1:"


def _outbox_digest(db: sqlite3.Connection, grants: str) -> tuple[str, int]:
    """Bind ordered, length-delimited ciphertext to grants in the same read transaction."""
    from .team_batches import MAX_BATCH, MAX_BATCHES, fingerprint, positive

    digest = hashlib.sha256(OUTBOX_PREFIX.encode("ascii") + bytes.fromhex(grants))
    tables = db.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('progress_grants','progress_outbox')"
    ).fetchone()[0]
    require(tables != 1, "Incomplete publisher storage. Check the backup.")
    if not tables:
        return OUTBOX_PREFIX + digest.hexdigest(), 0

    previous = None
    last = count = 0
    # Do not load an oversized or non-binary batch into Python.
    rows = db.execute(
        """SELECT g.scope, q.position, q.digest,
                  CASE WHEN typeof(q.payload)='blob' AND length(q.payload) BETWEEN 1 AND ?
                       THEN q.payload END
           FROM progress_outbox q LEFT JOIN progress_grants g ON g.scope=q.scope
           ORDER BY q.scope,q.position""",
        (MAX_BATCH,),
    )
    for scope, position, identity, payload in rows:
        if previous != scope:
            last = 0
        require(
            fingerprint(scope)
            and positive(position)
            and position == last + 1
            and position <= MAX_BATCHES
            and fingerprint(identity)
            and payload is not None,
            "Invalid local publisher queue. Check the original workspace and backup.",
        )
        digest.update(bytes.fromhex(scope))
        digest.update(position.to_bytes(8, "big"))
        digest.update(bytes.fromhex(identity))
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
        previous, last = scope, position
        count += 1
    return OUTBOX_PREFIX + digest.hexdigest(), count


def matches_grants(db: sqlite3.Connection, expected: str) -> bool:
    """Select the saved checkpoint format without falling back on mismatch."""
    from . import received_checkpoint

    actual = grant_checkpoint(
        db,
        include_outbox=expected.startswith(OUTBOX_PREFIX),
        include_streams=expected.startswith(received_checkpoint.PREFIX),
    )
    return actual["checkpoint"] == expected


def grant_checkpoint(
    db: sqlite3.Connection,
    *,
    save_blocks: str | None = None,
    include_outbox: bool = False,
    include_streams: bool = False,
) -> dict:
    """Bind workspace decisions and the selected local stream state in one transaction."""
    from . import publisher_recovery, rollouts
    from .team_batches import fingerprint, positive

    digest = _receiver_digest(db, "stream-grants-v1")
    counts = {"publishers": 0, "receivers": 0}
    for role, table, query in (
        ("publishers", "progress_grants", "SELECT scope,epoch,digest FROM progress_grants ORDER BY scope"),
        (
            "receivers",
            "progress_streams",
            "SELECT scope,epoch,grant_hash FROM progress_streams ORDER BY scope",
        ),
    ):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            continue
        for scope, epoch, identity in db.execute(query):
            require(
                fingerprint(scope) and positive(epoch) and fingerprint(identity),
                "Invalid local stream grant record.",
            )
            digest.update(json.dumps([role, scope, epoch, identity], separators=(",", ":")).encode("ascii"))
            counts[role] += 1
    records = bytearray()
    # Keep previous checkpoints identical in workspaces with no recipient blocks.
    from .team_blocks import PREFIX

    for key, value in db.execute(
        "SELECT key,value FROM metadata WHERE key GLOB ? ORDER BY key", (PREFIX + "*",)
    ):
        require(fingerprint(key[len(PREFIX) :]) and value == "1", "Invalid local recipient block.")
        digest.update(key.encode("ascii"))
        counts["blocked_recipients"] = counts.get("blocked_recipients", 0) + 1
        if save_blocks is not None:
            require(
                counts["blocked_recipients"] <= publisher_recovery.MAX_BLOCKS,
                "Too many recipient blocks to export.",
            )
            records.extend(key[len(PREFIX) :].encode("ascii") + b"\n")
    checkpoint = digest.hexdigest()
    if include_outbox or include_streams:
        checkpoint, counts["queued_batches"] = _outbox_digest(db, checkpoint)
    if include_streams:
        from . import received_checkpoint

        checkpoint, counts["received_batches"] = received_checkpoint.capture(db, checkpoint)
    if save_blocks is not None:
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        payload = publisher_recovery.header(source) + records
        rollouts.private_file(save_blocks, lambda file: file.write_bytes(payload))
    return dict(checkpoint=checkpoint, **counts)


def retirement_checkpoint(db, *, save=None) -> dict:
    """Read one consistent retirement set. Only explicit exports buffer records."""
    digest = _receiver_digest(db)
    records = bytearray(RECORD_HEADER)
    count = 0
    for key, value in db.execute(
        "SELECT key,value FROM metadata WHERE key GLOB 'team-retired-v1:*' ORDER BY key"
    ):
        require(
            re.fullmatch(r"team-retired-v1:[0-9a-f]{64}", key) and value == "1",
            "Invalid local publisher retirement record.",
        )
        digest.update(key.encode("ascii"))
        count += 1
        if save is not None:
            require(count <= MAX_RECORDS, "Too many retirement records to export.")
            records.extend(key[-64:].encode("ascii") + b"\n")
    if save is not None:
        from .rollouts import private_file

        private_file(save, lambda path: path.write_bytes(records))
    return {"checkpoint": digest.hexdigest(), "retirements": count}


def recover_retirements(db, path, checkpoint: str) -> None:
    """Validate the full independent record set before adding missing decisions."""
    from .team import read_regular

    raw = read_regular(Path(path).expanduser(), len(RECORD_HEADER) + MAX_RECORDS * 65)
    invalid = "Invalid publisher retirement records."
    require(raw.startswith(RECORD_HEADER) and raw.endswith(b"\n"), invalid)
    digest = _receiver_digest(db)
    previous = b""
    keys = []
    for offset in range(len(RECORD_HEADER), len(raw), 65):
        line = raw[offset : offset + 65]
        require(re.fullmatch(rb"[a-f0-9]{64}\n", line) and line > previous, invalid)
        previous = line
        key = b"team-retired-v1:" + line[:-1]
        digest.update(key)
        keys.append((key.decode("ascii"),))
    require(
        digest.hexdigest() == checkpoint,
        "Publisher retirement checkpoint mismatch. Check the saved records.",
    )
    # The caller checks the resulting union before committing the staged restore.
    db.executemany("INSERT OR IGNORE INTO metadata VALUES (?, '1')", keys)
