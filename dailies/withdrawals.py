"""Logical note withdrawal. Local receipts survive rollback of the workspace."""

import hashlib
import json
import os
import sqlite3
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

from . import decisions, privacy, rollouts
from .display import clock
from .tracker import require

TOPIC = "dailies.withdrawal.v1"
MARKER = "[Note withdrawn]"
INVALID = "Local withdrawal receipts are unavailable or invalid. Stop and check the private receipt store."


def source(db):
    return db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]


def directory(db):
    lineage = uuid.uuid5(uuid.NAMESPACE_URL, "dailies:workspace:" + source(db))
    return Path.home() / ".local" / "share" / "dailies" / "withdrawals" / lineage.hex


def identity(lineage, seq, key, event):
    # Legacy notes have no random ID. Bind the original event position to its
    # creation metadata without retaining a digest of the withdrawn text.
    name = json.dumps([lineage, seq, key, event["at"], event["actor"], event.get("nonce")])
    return uuid.uuid5(uuid.NAMESPACE_URL, name).hex


def notes(db, key):
    lineage = source(db)
    rows = db.execute(
        """SELECT seq,event FROM events WHERE feature=?
        AND json_extract(event,'$.kind')='note' ORDER BY seq DESC""",
        (key,),
    )
    for seq, raw in rows:
        event = json.loads(raw)
        yield seq, identity(lineage, seq, key, event), event


def is_private(folder: Path) -> bool:
    """Windows keeps the user's folder private through access lists and reports every mode as open."""
    return not folder.is_symlink() and (sys.platform == "win32" or not folder.stat().st_mode & 0o077)


def receipt(db, seq, uid):
    require(len(uid) == 32 and all(c in "0123456789abcdef" for c in uid), INVALID)
    folder = directory(db)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(is_private(folder), INVALID)
    path = folder / f"{seq}-{uid}.receipt"

    def save(tmp):
        with tmp.open("wb") as stream:
            stream.write(uid.encode())
            stream.flush()
            os.fsync(stream.fileno())

    try:
        rollouts.private_file(path, save)
    except FileExistsError:
        require(
            not path.is_symlink() and path.stat().st_size == 32 and path.read_bytes() == uid.encode(),
            INVALID,
        )


def mark(store, seq, event):
    event.update(detail=MARKER, withdrawn=True)
    event.pop("markdown", None)
    event.pop("partial_check", None)
    store.db.execute("UPDATE events SET event=? WHERE seq=?", (json.dumps(event), seq))


def audit(store, key, targets, actor, user):
    lineage = source(store.db)
    feature = store.read(key)
    feature.origin = store.origin
    at = max(store.clock(), feature.events[-1]["at"])
    changes = []
    for seq, uid in targets:
        if seq == "decision":
            topic, payload, detail = (
                decisions.TOPIC,
                {"action": "redacted", "decision": uid},
                "Decision redacted",
            )
        else:
            topic, payload, detail = TOPIC, {"note": uid, "target": f"{lineage}:{seq}"}, "Note withdrawn"
        [entry] = feature.change("record", at, actor, user, topic=topic, payload=payload)
        entry.update(detail=detail, check_in=True)
        changes.append(entry)
    store.append(feature, changes)


def command(store, key, uid, actor, user, as_json):
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE" if uid else "BEGIN")
        if uid:
            require(not store.binding, "Withdraw notes outside an assistant session.")
            privacy.screen((actor, user, store.origin), "withdrawal identity")
            match = next((item for item in notes(db, key) if item[1] == uid), None)
            require(match and not match[2].get("withdrawn"), "Unknown or withdrawn note on this issue.")
            seq, _, event = match
            mark(store, seq, event)
            audit(store, key, [(seq, uid)], actor, user)
            # Save before commit. A failed commit leaves an idempotent receipt
            # for retries and restores. A failed receipt rolls back the edit.
            receipt(db, seq, uid)
            result = [dict(note=uid, withdrawn=True)]
        else:
            result = [
                dict(note=ref, at=e["at"], task=e.get("id"), withdrawn=bool(e.get("withdrawn")))
                for _, ref, e in notes(db, key)
            ]
    if as_json:
        print(json.dumps(result))
    else:
        for row in result:
            print(
                row["note"],
                "withdrawn" if row["withdrawn"] else "available",
                clock(row["at"], "%Y-%m-%d %H:%M:%S") if "at" in row else "",
                "task",
                row.get("task") or "—",
            )


def receipts(db: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    """Validate each local receipt once before using it for recovery."""
    folder = directory(db)
    require(not folder.is_symlink(), INVALID)
    try:
        paths = sorted(folder.iterdir())
    except FileNotFoundError:
        return
    require(is_private(folder), INVALID)
    for path in paths:
        if path.is_dir() and not path.is_symlink():
            continue
        require(path.name.endswith(".receipt") and path.is_file(), INVALID)
        seq, _, uid = path.stem.partition("-")
        require(
            (seq == "decision" or (seq.isdecimal() and 0 < int(seq) < 2**63))
            and len(uid) == 32
            and all(c in "0123456789abcdef" for c in uid)
            and not path.is_symlink()
            and path.stat().st_size == 32
            and path.read_bytes() == uid.encode(),
            INVALID,
        )
        yield seq, uid


def checkpoint(db: sqlite3.Connection, entries: list[tuple[str, str]]) -> dict[str, str | int]:
    """Bind the exact local inventory to this lineage without reading note bodies into the report."""
    lineage = source(db)
    known = set(entries)
    for position, key, raw in db.execute(
        """SELECT seq,feature,event FROM events WHERE json_extract(event,'$.kind')='note'
           AND json_extract(event,'$.withdrawn')=1"""
    ):
        require((str(position), identity(lineage, position, key, json.loads(raw))) in known, INVALID)
    if decisions.available(db):
        for (uid,) in db.execute("SELECT id FROM decisions WHERE body IS NULL"):
            require(("decision", uid) in known, INVALID)
    payload = json.dumps(["dailies.withdrawals.v1", lineage, entries], separators=(",", ":"))
    return {"checkpoint": hashlib.sha256(payload.encode()).hexdigest(), "receipts": len(entries)}


def reconcile(store, expected=None):
    """Run under the restore writer lock, before rebuilding any summaries."""
    entries = list(receipts(store.db))
    if expected is not None:
        require(
            checkpoint(store.db, entries)["checkpoint"] == expected,
            "Withdrawal checkpoint mismatch. Verify the latest receipts before restoring.",
        )
    lineage = source(store.db)
    pending = {}
    for seq, uid in entries:
        if seq == "decision":
            if decisions.available(store.db):
                decision = store.db.execute(
                    "UPDATE decisions SET body=NULL WHERE id=? AND body IS NOT NULL RETURNING feature",
                    (uid,),
                ).fetchone()
                if decision:
                    pending.setdefault(decision[0], []).append((seq, uid))
            continue
        row = store.db.execute("SELECT feature,event FROM events WHERE seq=?", (int(seq),)).fetchone()
        if row:
            key, raw = row
            event = json.loads(raw)
            if (
                event["kind"] == "note"
                and identity(lineage, int(seq), key, event) == uid
                and not event.get("withdrawn")
            ):
                mark(store, int(seq), event)
                pending.setdefault(key, []).append((int(seq), uid))
    # Replay each affected issue once, even for a large batch of withdrawals.
    for key, targets in pending.items():
        audit(store, key, targets, "recovery", "")
