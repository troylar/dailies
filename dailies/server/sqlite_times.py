"""How long things have been going on, from records only. What is not known is never filled in."""

import sqlite3
from datetime import datetime

from .. import status_updates
from ..storage import Store
from . import sqlite_rows, sqlite_state


def seconds(since: str | None, until: str | float | None) -> int | None:
    """Return the whole seconds between two times, or None if either is not known."""
    if since is None or until is None:
        return None
    end = until if isinstance(until, float | int) else _epoch(until)
    return max(0, int(end - _epoch(since)))


def _epoch(moment: str) -> float:
    return datetime.fromisoformat(moment.replace("Z", "+00:00")).timestamp()


MOVES = (
    f"SELECT {sqlite_rows.COLUMNS} FROM {sqlite_rows.JOINED}"
    " WHERE j.kind='step.moved' AND j.number IN ("
    "SELECT number FROM journal WHERE kind='step.moved' AND json_extract(body,'$.issue.key')=?1"
    # And what a correction put on this issue.
    " UNION ALL SELECT t.number FROM journal c JOIN journal t ON t.entry=json_extract(c.body,'$.corrects')"
    " WHERE c.kind='correction' AND json_extract(c.body,'$.data.set.issue.key')=?1"
    ") ORDER BY j.number"
)


def _moves(db: sqlite3.Connection, key: str) -> list[dict]:
    """Return the moves that took effect, oldest first, as corrected."""
    if not sqlite_rows.has(db, "journal"):
        return []
    last = db.execute("SELECT coalesce(max(number),0) FROM journal").fetchone()[0]
    rows = db.execute(MOVES, (key,)).fetchall()
    found: list[dict] = []
    for row in rows:
        body = sqlite_state.effective(db, sqlite_rows.load(*row), last)
        if body["issue"]["key"] != key:
            continue  # A correction put this move on another issue.
        if not found or not sqlite_state.late(found[-1]["started"], body["started"]):
            found.append(body)
    return found


def visits(db: sqlite3.Connection, key: str, now: float) -> list[dict]:
    """Return each time the issue was on a step, with when it began and ended."""
    moves = _moves(db, key)
    found = []
    for number, move in enumerate(moves):
        ended = moves[number + 1] if number + 1 < len(moves) else None
        until = now if ended is None else ended["started"]
        found.append(
            {
                "step": move["data"]["to"],
                "from": move["started"],
                "to": None if ended is None else ended["started"],
                "seconds": seconds(move["started"], until),
                "entry": move["entry"],
            }
        )
    return found


def _totals(found: list[dict]) -> list[dict]:
    totals: dict[str, dict] = {}
    for visit in found:
        uid = visit["step"]["id"]
        total = totals.setdefault(uid, dict(visit["step"], seconds=0, at_least=False))
        if visit["seconds"] is None:
            total["at_least"] = True
        else:
            total["seconds"] += visit["seconds"]
    return list(totals.values())


def tasks(store: Store, key: str, now: float) -> list[dict]:
    """Return each task with its active and waiting time, counted as the task timer counts them."""
    found = []
    for task in store.read(key).tasks.values():
        since = None if task.status == "todo" or not task.timed else task.since
        timed = [wait for wait in task.waits if not wait.get("untimed")]
        running = task.status in ("active", "waiting") and since is not None
        found.append(
            dict(
                task=task.id,
                name=task.name,
                status=task.status,
                since=None if since is None else status_updates.utc(since),
                seconds=max(0, int(now - since)) if running else None,
                active_seconds=int(sum(end - start for start, end in task.intervals(now))),
                waiting_seconds=int(
                    sum((now if wait["end"] is None else wait["end"]) - wait["start"] for wait in timed)
                ),
                at_least=task.untimed or len(timed) < len(task.waits),
            )
        )
    return found


def issue(store: Store, key: str, now: float) -> dict:
    found = visits(store.db, key, now)
    return dict(
        now=status_updates.utc(now),
        issue=key,
        visits=found,
        totals=_totals(found),
        tasks=tasks(store, key, now),
    )
