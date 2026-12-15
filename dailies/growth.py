"""Opt-in filesystem samples. Never read the event database or walk user folders."""

import json
import stat
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from statistics import median

from . import seen
from .publishing import write_snapshot
from .tracker import require

INVALID = "Storage history unavailable. Check the local history and system clock."
LIMIT = 16384


def today():
    return datetime.now(timezone.utc).date().toordinal()


def location(path):
    file = Path(path).expanduser()
    info = file.stat()
    return seen.folder(file, [info.st_dev, info.st_ino], "local", area="storage") / "days.json"


def read(file, day, labels):
    try:
        info = file.lstat()
    except FileNotFoundError:
        return {}
    require(stat.S_ISREG(info.st_mode) and info.st_size <= LIMIT, INVALID)
    with file.open("rb") as stream:
        rows = json.loads(stream.read(LIMIT + 1))
    require(type(rows) is list and len(rows) <= 31, INVALID)
    days = {}
    for row in rows:
        require(
            type(row) is dict
            and set(row) == {"day", "free", "files", "imported"}
            and type(row["day"]) is int
            and 0 < row["day"] <= day
            and row["day"] not in days
            and type(row["imported"]) is bool
            and type(row["files"]) is dict
            and set(row["files"]) == set(labels)
            and all(type(n) is int and 0 <= n < 2**64 for n in [row["free"], *row["files"].values()]),
            INVALID,
        )
        days[row["day"]] = row
    return {k: v for k, v in days.items() if k >= day - 30}


def change(days, day, period, current):
    start = days.get(day - period)
    if not start:
        return None
    delta = {key: value - start["files"][key] for key, value in current.items()}
    return dict(bytes=sum(delta.values()), categories=dict(sorted(delta.items(), key=lambda p: -abs(p[1]))))


def pressure(days, day, headroom, *, free=None):
    """Use seven completed daily free-space changes, not workspace bytes alone."""
    if headroom <= 0:
        return 0
    week = [days.get(d) for d in range(day - 7, day + 1)]
    if not all(r and not r["imported"] for r in week):
        return None
    losses = [a["free"] - b["free"] for a, b in zip(week, week[1:], strict=False)]
    typical = median(losses)
    if typical <= 0 or min(losses) < typical / 2 or max(losses) > typical * 2:
        return None
    if free is not None and abs(free - week[-1]["free"]) > 2 * typical:
        return None
    return ceil(headroom / typical)


def summary(path, report, labels, *, refresh, imported=False):

    file = location(path)

    def counters():
        values = dict.fromkeys(labels, 0)
        values.update({r["label"]: r["allocated"] for r in report["files"]})
        return values

    if refresh:
        with seen.locked_folder(file.parent):
            # Serialize the observation with the save, even if the writer waited for a lock.
            fresh = refresh()
            require(fresh.get("allocated") is not None and file == location(path), INVALID)
            report.update(fresh)
            current = counters()
            day = today()
            days = read(file, day, labels)
            flag = imported or days.get(day, {}).get("imported", False)
            days[day] = dict(day=day, files=current, free=report["free"], imported=flag)
            write_snapshot(file, json.dumps(list(days.values())))
    else:
        current = counters()
        day = today()
        days = read(file, day, labels)
    return dict(
        samples=len(days),
        recorded=bool(refresh),
        last=datetime.fromordinal(max(days)).date().isoformat() if days else None,
        imports=[datetime.fromordinal(d).date().isoformat() for d in sorted(days) if days[d]["imported"]],
        week=change(days, day, 7, current),
        month=change(days, day, 30, current),
        reserve_days=pressure(days, day, report["headroom"], free=report["free"]),
    )
