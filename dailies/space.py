"""Filesystem counters by default. Open a read-only snapshot only on explicit request."""

import json
import re
import shutil
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from . import growth, vault
from .storage import Store
from .tracker import require

FILES = {"": "Database", "-wal": "Write-ahead log", "-shm": "Shared memory", "-journal": "Rollback journal"}
NOTICE = "Storage measurement incomplete. Check the workspace and retry."
SCOPE = "Database files only. Keep all journals. Backups, exports, caches and provider quotas are excluded."


def database(path):
    if not vault.selected(path):
        return path
    require(not path.is_symlink(), NOTICE)
    suffix = ".snapshot" if vault.archive(path) else ".cipher"
    (file,) = path.glob("*" + suffix)
    require(re.fullmatch("[a-f0-9]{32}" + re.escape(suffix), file.name), NOTICE)
    return file


def measure(path, reserve=0):
    require(0 <= reserve <= 2**32, "Choose a reserve between 0 and 4294967296 MiB.")
    try:
        file = database(Path(path).expanduser())
        rows = []
        seen = set()
        for suffix, label in FILES.items():
            try:
                info = Path(str(file) + suffix).lstat()
            except FileNotFoundError:
                require(suffix, NOTICE)
                continue
            identity = (info.st_dev, info.st_ino)
            require(stat.S_ISREG(info.st_mode) and identity not in seen, NOTICE)
            seen.add(identity)
            blocks = getattr(info, "st_blocks", None)
            rows.append(
                dict(label=label, logical=info.st_size, allocated=None if blocks is None else blocks * 512)
            )
        free = shutil.disk_usage(file.parent).free
    except (OSError, ValueError):
        return {"error": NOTICE}
    threshold = reserve * 1024**2
    return dict(
        files=rows,
        logical=sum(row["logical"] for row in rows),
        allocated=sum(row["allocated"] for row in rows)
        if all(row["allocated"] is not None for row in rows)
        else None,
        free=free,
        reserve=threshold,
        headroom=free - threshold,
        scope=SCOPE,
    )


def size(value):
    return "Unknown" if value is None else f"{value:,} B"


ROW_LIMIT = 50000
PARTIAL = "Unknown payload totals. A category exceeds the inspection budget or cannot be measured."
UNAVAILABLE = "Database details unavailable. Check the workspace version and access."
PAGE_SCOPE = "Logical pages include reusable space. Do not add them to filesystem allocation."


def breakdown(path):
    """Classify logical bytes once. BLOB lengths are read without loading the files."""
    with closing(Store(path, read_only=True).db) as db:
        db.execute("BEGIN")
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        logical = page_size * int(db.execute("PRAGMA page_count").fetchone()[0])
        reusable = page_size * int(db.execute("PRAGMA freelist_count").fetchone()[0])
        result = dict(page_bytes=logical, reusable_bytes=reusable, scope=PAGE_SCOPE)
        totals = {"attachment_bytes": 0, "photo_bytes": 0}
        for table, column, category in (
            ("attachments", "content", "attachment_bytes"),
            ("file_blobs", "content", "attachment_bytes"),
            ("profile_images", "png", "photo_bytes"),
        ):
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone():
                continue
            rows, total = db.execute(
                f"SELECT count(*),coalesce(sum(n),0) FROM (SELECT length({column}) AS n FROM {table} LIMIT ?)",
                (ROW_LIMIT + 1,),
            ).fetchone()
            if rows > ROW_LIMIT:
                totals[category] = None
            elif totals[category] is not None:
                totals[category] += total
        other = None
        if None not in totals.values():
            other = logical - reusable - sum(totals.values())
            require(other >= 0, UNAVAILABLE)
        return dict(result, **totals, other_bytes=other)


def inspect(path, reserve, *, record=False, imported=False, details=False):
    require(not (details and record), "Inspect database pages separately from recording a sample.")
    report = measure(path, reserve)
    if "error" in report:
        return report
    parent = Path(path).expanduser().parent
    require(
        not vault.selected(parent) and not vault.selected(parent.resolve()),
        "Select the .vault directory itself.",
    )
    if details:
        try:
            report["breakdown"] = breakdown(path)
        except (OSError, ValueError, sqlite3.Error, vault.driver().Error):
            report["breakdown_error"] = UNAVAILABLE
    if vault.selected(Path(path)) or report["allocated"] is None:
        require(not record, "Recording requires an ordinary workspace with known allocation.")
        return report
    try:
        report["growth"] = growth.summary(
            path,
            report,
            FILES.values(),
            refresh=(lambda: measure(path, reserve)) if record else None,
            imported=imported,
        )
    except (OSError, ValueError, RecursionError):
        require(not record, growth.INVALID)
        report["history_error"] = growth.INVALID
    return report


def describe(history):
    print(
        "Saved" if history["recorded"] else "History",
        "·",
        history["samples"],
        "daily samples · last",
        history["last"] or "never",
        "UTC",
    )
    for period, label in (("week", "7 days"), ("month", "30 days")):
        delta = history[period]
        if delta:
            print(f"{label} · {delta['bytes']:+,} B allocated")
            for name, value in delta["categories"].items():
                if value:
                    print(f"  {name} · {value:+,} B")
        else:
            print(label, "· no baseline")
    if history["imports"]:
        print("Imports ·", ", ".join(history["imports"]))
    days = history["reserve_days"]
    print(
        "Volume reserve ·",
        f"about {days} days"
        if days is not None
        else "needs 8 consecutive stable daily samples ending today",
    )


def show(path, reserve, as_json, *, record=False, imported=False, details=False):
    report = inspect(path, reserve, record=record, imported=imported, details=details)
    if as_json:
        print(json.dumps(report))
    else:
        require("error" not in report, NOTICE)
        print(
            "Local storage ·",
            size(report["allocated"]),
            "allocated ·",
            size(report["logical"]),
            "file length",
        )
        for row in report["files"]:
            print(f"  {row['label']} · {size(row['allocated'])} allocated · {size(row['logical'])} length")
        print(
            f"{size(report['free'])} free · {size(report['reserve'])} requested reserve · {size(report['headroom'])} headroom"
        )
        print(SCOPE)
        if "breakdown_error" in report:
            print(UNAVAILABLE)
        if "breakdown" in report:
            b = report["breakdown"]
            print("Database pages ·", size(b["page_bytes"]))
            for label, key in (
                ("Attachments", "attachment_bytes"),
                ("Profile photos", "photo_bytes"),
                ("Other data and overhead", "other_bytes"),
                ("Reusable inside SQLite", "reusable_bytes"),
            ):
                print("  " + label + " ·", size(b[key]))
            print(PAGE_SCOPE)
            if b["other_bytes"] is None:
                print(PARTIAL)
        if "growth" in report:
            describe(report["growth"])
        elif "history_error" in report:
            print(report["history_error"])
    return int("error" in report or "breakdown_error" in report)
