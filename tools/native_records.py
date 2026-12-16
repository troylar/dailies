"""Source-only cross-runner rehearsal. Only the exact public fixture is accepted."""

import argparse
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from . import records_drill as drill

PLATFORMS = {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}
PACKETS = [[1, "draft"], [2, "review"], [3, "withdrawn"]]
HOLDS = ["audit", "review"]


def encode(owner: str, packets: list, holds: list) -> bytes:
    return json.dumps(
        dict(format="synthetic-v1", publisher=owner, packets=packets, holds=holds),
        separators=(",", ":"),
    ).encode()


def snapshot(db: sqlite3.Connection, owner: str) -> bytes:
    rows = db.execute("SELECT seq,body FROM packets WHERE destination='archive' ORDER BY seq")
    holds = [name for (name,) in db.execute("SELECT name FROM holds ORDER BY name")]
    payload = encode(owner, list(rows), holds)
    if payload != encode(owner, PACKETS, HOLDS):
        raise ValueError("Unexpected archive history or holds")
    return payload


def publish(folder: Path, owner: str) -> None:
    if owner not in PLATFORMS.values():
        raise ValueError("Unexpected synthetic publisher")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp).resolve() / "archive.db"
        with tempfile.TemporaryDirectory(dir=tmp) as origins:
            drill._deliver(Path(origins), archive)
        with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True)) as db:
            payload = snapshot(db, owner)
    folder.mkdir()
    with (folder / f"{owner}.json").open("xb") as stream:
        stream.write(payload)


def recover(path: Path, owner: str) -> None:
    expected = encode(owner, PACKETS, HOLDS)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular synthetic fixture")
    with path.open("rb") as stream:
        raw = stream.read(len(expected) + 1)
    if raw != expected:
        raise ValueError("Incomplete or unexpected synthetic fixture")
    data = json.loads(raw)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp).resolve() / "reconstructed.db"
        with closing(sqlite3.connect(archive)) as db:
            drill.initialize(db)
            for seq, body in reversed(data["packets"]):
                for result in ("recorded", "duplicate"):
                    if drill.receive(db, "archive", "folder", {"folder"}, seq, body) != result:
                        raise RuntimeError("Unexpected replay result")
            with db:
                db.executemany("INSERT INTO holds VALUES (?)", [(h,) for h in data["holds"]])
        with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True)) as db:
            if snapshot(db, owner) != raw:
                raise RuntimeError("Reopened archive differs from publisher")
        if drill._recover(archive) != dict(
            reconstructed=3,
            remaining_hold="held",
            all_holds_released="needs owner review",
            late_conflict="retain",
        ):
            raise RuntimeError("Unexpected recovery decision")


def read_all(folder: Path) -> None:
    names = {f"{name}.json" for name in PLATFORMS.values()}
    if {p.name for p in folder.iterdir()} != names:
        raise ValueError("Expected exactly three public records fixtures")
    for owner in PLATFORMS.values():
        recover(folder / f"{owner}.json", owner)
        print(f"{PLATFORMS[sys.platform]} reconstructed {owner} records and verified both holds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["publish", "read"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.action == "publish":
        publish(args.folder, PLATFORMS[sys.platform])
    else:
        read_all(args.folder)
