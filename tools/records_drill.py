"""Synthetic model only. No transport, credentials, signed receipts or real records."""

import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

ROUTES = {"folder", "direct", "relay"}


def initialize(db):
    db.executescript("""
        CREATE TABLE packets(
            destination TEXT, seq INTEGER, body TEXT,
            PRIMARY KEY(destination,seq,body)
        );
        CREATE TABLE holds(name TEXT PRIMARY KEY);
    """)


def receive(db, destination, route, allowed, seq, body):
    """One fictional workspace and stream. Route never participates in identity."""
    if destination not in {"collaboration", "archive"} or route not in ROUTES.intersection(allowed):
        return "denied"
    with db:
        changed = db.execute(
            "INSERT OR IGNORE INTO packets VALUES(?,?,?)", (destination, seq, body)
        ).rowcount
        variants = db.execute(
            "SELECT count(*) FROM packets WHERE destination=? AND seq=?", (destination, seq)
        ).fetchone()[0]
    if variants > 1:
        return "conflict"
    return "recorded" if changed else "duplicate"


def reconstruct(db, destination, expected):
    """A separately supplied high-water mark makes an absent tail visible."""
    rows = db.execute(
        "SELECT seq,count(*),min(body) FROM packets WHERE destination=? GROUP BY seq ORDER BY seq",
        (destination,),
    )
    history = []
    missing = []
    conflicts = []
    next_seq = 1
    for seq, count, body in rows:
        if seq < 1 or seq > expected:
            raise ValueError("Outside expected stream")
        missing.extend(range(next_seq, seq))
        next_seq = seq + 1
        if count != 1:
            conflicts.append(seq)
        else:
            history.append(body)
    missing.extend(range(next_seq, expected + 1))
    return dict(missing=missing, conflicts=conflicts, history=None if missing or conflicts else history)


def disposition(db, state, *, due, reopened):
    if db.execute("SELECT 1 FROM holds LIMIT 1").fetchone():
        return "held"
    if state["history"] is None or reopened or not due:
        return "retain"
    return "needs owner review"


def exercise():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "exercise.db"
        original = ["draft", "review", "withdrawn"]
        archive = "archive"
        team = "collaboration"
        with closing(sqlite3.connect(path)) as db:
            initialize(db)
            denied = receive(db, archive, "direct", {"folder"}, 1, original[0])
            if denied != "denied" or reconstruct(db, archive, 3)["missing"] != [1, 2, 3]:
                raise RuntimeError("Unexpected fallback")
            for seq, body in enumerate(original, 1):
                receive(db, team, "direct", ROUTES, seq, body)
            if reconstruct(db, team, 3)["history"] != original:
                raise RuntimeError("Incorrect team history")
            receive(db, archive, "folder", ROUTES, 3, original[2])
            gap = reconstruct(db, archive, 3)
            for seq in [1, 2]:
                receive(db, archive, "relay", ROUTES, seq, original[seq - 1])
            duplicate = receive(db, archive, "folder", ROUTES, 2, original[1])
            with db:
                db.executemany("INSERT INTO holds VALUES (?)", [("review",), ("audit",)])
        del original
        with closing(sqlite3.connect(path)) as db:
            recovered = reconstruct(db, archive, 3)
            if recovered["history"] != ["draft", "review", "withdrawn"]:
                raise RuntimeError("Reconstruction failed")
            with db:
                db.execute("DELETE FROM holds WHERE name='review'")
            held = disposition(db, recovered, due=True, reopened=False)
            receive(db, team, "relay", ROUTES, 2, "competing review")
            conflict = reconstruct(db, team, 3)
            if reconstruct(db, archive, 3) != recovered:
                raise RuntimeError("Team conflict altered the archive")
            result = dict(
                folder_only=denied,
                gap=gap["missing"],
                duplicate=duplicate,
                reconstructed=len(recovered["history"]),
                remaining_hold=held,
                team_conflict=conflict["conflicts"],
            )
            if result != dict(
                folder_only="denied",
                gap=[1, 2],
                duplicate="duplicate",
                reconstructed=3,
                remaining_hold="held",
                team_conflict=[2],
            ):
                raise RuntimeError("Unexpected exercise result")
            return result


if __name__ == "__main__":
    print(json.dumps({"mode": "synthetic only", "results": exercise()}))
