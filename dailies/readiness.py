"""Offline inventory for a future protected-store cutover. Never opens a live WAL."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from .storage import SCHEMA_VERSION


def inventory(file):
    sides = {}
    for suffix in ("-wal", "-shm", "-journal"):
        path = Path(str(file) + suffix)
        try:
            sides[suffix] = path.lstat().st_size
        except FileNotFoundError:
            continue
    return file.stat(), sides


def inspect(path):
    report = dict(
        ready=False,
        integrity="unchecked",
        schema=None,
        supported_schema=SCHEMA_VERSION,
        blockers=["Protected migration, key recovery and verified encrypted backup are unavailable."],
    )
    blocks = report["blockers"]
    file = Path(path).expanduser()
    try:
        if file.is_symlink() or not file.is_file():
            blocks.append("Select an existing regular local database file.")
            return report
        before, sides = inventory(file)
        usage = before.st_size + sum(sides.values())
        free = shutil.disk_usage(file.parent).free
        report.update(bytes=usage, free_bytes=free, sidecars=sides, estimated_extra_bytes=usage * 2)
        if free < usage * 2:
            blocks.append("Insufficient estimated space for staging and backup.")
        if sides:
            blocks.append(
                "SQLite sidecars present. Stop writers and check a consistent snapshot. Never remove sidecars manually."
            )
            return report
        with file.open("rb") as src:
            header = src.read(100)
        if len(header) != 100 or header[:16] != b"SQLite format 3\0":
            blocks.append("Unrecognized file. No changes made.")
            return report
        if header[18:20] != b"\x01\x01":
            blocks.append("Check an offline rollback-mode snapshot instead of a WAL database.")
            return report
        with closing(sqlite3.connect(file.absolute().as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            report["schema"] = db.execute("PRAGMA user_version").fetchone()[0]
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if report["schema"] != SCHEMA_VERSION or not {"events", "summaries", "metadata"} <= names:
                blocks.append("Expected the current Dailies schema.")
                return report
            ok = db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
            report["integrity"] = "quick-check passed" if ok else "failed"
            if not ok:
                blocks.append("SQLite quick check failed.")
        after, current = inventory(file)
        if (
            current
            or not os.path.samestat(before, after)
            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
        ):
            report.update(integrity="unchecked", schema=None)
            blocks.append("The file changed during inspection. Retry offline.")
    except (OSError, sqlite3.Error):
        report.update(integrity="unchecked", schema=None)
        blocks.append("Could not inspect the file. Check access, storage and active writers.")
    return report


def show(path, as_json):
    report = inspect(path)
    if as_json:
        print(json.dumps(report))
        return
    print("Protected migration unavailable ·", report["integrity"])
    if "bytes" in report:
        print(f"{report['bytes']:,} bytes in use · {report['free_bytes']:,} bytes available")
    for reason in report["blockers"]:
        print(" -", reason)
