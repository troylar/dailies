"""On-demand filesystem counters. No SQLite connection or directory tree scan."""

import json
import re
import shutil
import stat
from pathlib import Path

from . import vault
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


def show(path, reserve, as_json):
    report = measure(path, reserve)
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
    return int("error" in report)
