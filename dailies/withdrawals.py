"""Logical note withdrawal. Local receipts survive rollback of the workspace."""

import json
import os
import uuid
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


def receipt(db, seq, uid):
    require(len(uid) == 32 and all(c in "0123456789abcdef" for c in uid), INVALID)
    folder = directory(db)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not folder.is_symlink() and not folder.stat().st_mode & 0o077, INVALID)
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


def reconcile(store):
    """Run under the restore writer lock, before rebuilding any summaries."""
    folder = directory(store.db)
    require(not folder.is_symlink(), INVALID)
    try:
        paths = sorted(folder.iterdir())
    except FileNotFoundError:
        return
    require(not folder.is_symlink() and not folder.stat().st_mode & 0o077, INVALID)
    lineage = source(store.db)
    pending = {}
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
