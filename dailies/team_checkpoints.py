"""Durable commitments to authenticated folder snapshots in one local workspace."""

import hashlib
import json
import re
from contextlib import closing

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


def record(path, prefix, candidates):
    from .storage import Store

    with closing(Store(path, existing=True).db) as db, db:
        db.execute("BEGIN IMMEDIATE")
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
