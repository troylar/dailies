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


def disposition(db, expected, *, due, reopened):
    """Check current holds and archive contents in one read snapshot."""
    with db:
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM holds LIMIT 1").fetchone():
            return "held"
        if reopened or not due or expected < 1:
            return "retain"
        if reconstruct(db, "archive", expected)["history"] is None:
            return "retain"
        return "needs owner review"


def _deliver(folder: Path, archive: Path) -> dict:
    """Only the archive survives the publisher and team scratch directory."""
    source = folder / "source.json"
    source.write_text(json.dumps(["draft", "review", "withdrawn"]), encoding="utf-8")
    with closing(sqlite3.connect(folder / "team.db")) as team, closing(sqlite3.connect(archive)) as db:
        initialize(team)
        initialize(db)
        original = json.loads(source.read_text(encoding="utf-8"))
        denied = receive(db, "archive", "direct", {"folder"}, 1, original[0])
        if denied != "denied" or reconstruct(db, "archive", 3)["missing"] != [1, 2, 3]:
            raise RuntimeError("Unexpected fallback")
        for seq, body in enumerate(original, 1):
            receive(team, "collaboration", "direct", ROUTES, seq, body)
        if reconstruct(team, "collaboration", 3)["history"] != original:
            raise RuntimeError("Incorrect team history")
        receive(db, "archive", "folder", ROUTES, 3, original[2])
        gap = reconstruct(db, "archive", 3)
        for seq in [1, 2]:
            receive(db, "archive", "relay", ROUTES, seq, original[seq - 1])
        duplicate = receive(db, "archive", "folder", ROUTES, 2, original[1])
        with db:
            db.executemany("INSERT INTO holds VALUES (?)", [("review",), ("audit",)])
        receive(team, "collaboration", "relay", ROUTES, 2, "competing review")
        conflict = reconstruct(team, "collaboration", 3)
        if conflict["history"] is not None:
            raise RuntimeError("Conflicting team history remained visible")
        return dict(
            folder_only=denied, gap=gap["missing"], duplicate=duplicate, team_conflict=conflict["conflicts"]
        )


def _recover(archive: Path) -> dict:
    """Reopen the surviving archive without creating a missing database."""
    with closing(sqlite3.connect(archive.as_uri() + "?mode=rw", uri=True)) as db:
        recovered = reconstruct(db, "archive", 3)
        if recovered["history"] != ["draft", "review", "withdrawn"]:
            raise RuntimeError("Reconstruction failed")
        with db:
            db.execute("DELETE FROM holds WHERE name='review'")
        held = disposition(db, 3, due=True, reopened=False)
        with db:
            db.execute("DELETE FROM holds WHERE name='audit'")
        review = disposition(db, 3, due=True, reopened=False)
        receive(db, "archive", "relay", ROUTES, 2, "late competing review")
        late = disposition(db, 3, due=True, reopened=False)
        return dict(
            reconstructed=len(recovered["history"]),
            remaining_hold=held,
            all_holds_released=review,
            late_conflict=late,
        )


def exercise() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp).resolve() / "archive.db"
        with tempfile.TemporaryDirectory(dir=tmp) as origins:
            result = _deliver(Path(origins), archive)
        if Path(origins).exists():
            raise RuntimeError("Source or team data still present")
        result.update(_recover(archive))
        if result != dict(
            folder_only="denied",
            gap=[1, 2],
            duplicate="duplicate",
            reconstructed=3,
            remaining_hold="held",
            team_conflict=[2],
            all_holds_released="needs owner review",
            late_conflict="retain",
        ):
            raise RuntimeError("Unexpected exercise result")
        return result


if __name__ == "__main__":
    print(json.dumps({"mode": "synthetic only", "results": exercise()}))
