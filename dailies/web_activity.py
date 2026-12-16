"""Bounded workflow timing for the read-only web workspace."""

import json
from collections import Counter
from itertools import chain
from threading import Lock

from .observations import Observations
from .tracker import IDLE, merged, step_expiry

ISSUES_PER_PAGE = 8
LANES_PER_ISSUE = 4
ATTEMPTS_PER_LANE = 12
PIECES_PER_ATTEMPT = 16
WINDOWS = (1, 4, 8, 24)


def matches(summary, search):
    """Search the same issue metadata in the work list and workflow view."""
    return (
        search
        in " ".join(
            str(summary.get(field, "")) for field in ("key", "title", "project", "refs", "users")
        ).casefold()
    )


def attempt_rows(flow, paused, start, now):
    seen = Counter()
    recent = []
    for attempt in chain(flow.attempts, [flow.current] if flow.current else []):
        name = attempt["name"]
        seen[name] += 1
        end = attempt.get("end")
        if end is not None:
            if end < start:
                continue
            outcome = attempt["outcome"]
            spans = attempt["pieces"]
        else:
            outcome = "paused" if paused else "stale" if flow.stale(now) else "running"
            spans = list(attempt["pieces"])
            if attempt["start"] is not None:
                spans.append((attempt["start"], min(now, step_expiry(attempt))))
        clipped = [[max(a, start), min(b, now)] for a, b in spans if b > start and a < now and b > a]
        if end is None and attempt["last"] < start and not clipped:
            continue
        recent.append(
            {
                "name": name,
                "attempt": seen[name],
                "agent": attempt["actor"],
                "origin": attempt.get("origin"),
                "user": attempt.get("user", ""),
                "outcome": outcome,
                "started": attempt["at"],
                "ended": end,
                "detail": attempt.get("detail", ""),
                "seconds": merged(clipped, start, now),
                "pieces": clipped,
                "piecesOmitted": len(clipped) > PIECES_PER_ATTEMPT,
            }
        )
    return recent


def tool_lanes(observed, start, now):
    """Show elapsed intervals separately from declared workflow effort."""
    lanes = {}
    seen = Counter()
    for row in observed.rows(now):
        lane = row["actor"] + " · " + row["user"]
        name = row["name"]
        seen[lane, name] += 1
        end = row["end"] if row["end"] is not None else now
        if end < start:
            continue
        lo = max(start, row["at"])
        measured = row["seconds"] is not None
        lanes.setdefault(lane, []).append(
            dict(
                name=name,
                attempt=seen[lane, name],
                agent=row["actor"],
                origin=row.get("origin"),
                user=row["user"],
                outcome=row["outcome"],
                started=row["at"],
                ended=row["end"],
                detail="Observed tool · no test verdict" if measured else "Incomplete timing",
                seconds=end - lo if measured else None,
                pieces=[[lo, end]] if measured else [],
                piecesOmitted=False,
                observed=True,
            )
        )
    return lanes


def wait_history(waits, start, now):
    rows = []
    for i, w in enumerate(waits, 1):
        end = w["end"] if w["end"] is not None else now
        if end < start:
            continue
        lo = max(start, w["start"])
        rows.append(
            dict(
                name=f"#{w['task']} · {w['name']}",
                attempt=i,
                agent=w["actor"],
                origin=w.get("origin"),
                user=w["user"],
                outcome="waiting" if w["end"] is None else "resolved",
                started=w["start"],
                ended=w["end"],
                detail=" · ".join(filter(None, [w["on"], w["reason"]])),
                seconds=end - lo,
                pieces=[[lo, end]],
                piecesOmitted=False,
                wait=True,
            )
        )
    return rows


class ActivityCache:
    """Cache workflow projections for the issue page currently in view."""

    def __init__(self):
        self.lock = Lock()
        self.source = None
        self.features = {}

    def read(self, store, project, search, hours, page, now, source):
        start = now - hours * 3600
        where = " WHERE project=?" if project else ""
        values = (project,) if project else ()
        candidates = []
        for key, revision, body in store.db.execute(
            "SELECT feature,revision,body FROM summaries" + where + " ORDER BY revision DESC", values
        ):
            row = json.loads(body)
            last = row.get("workflow_at", row["updated"])
            if (
                any(s[0] == "waiting" for s in row["signals"])
                or (
                    last is not None
                    and last >= start - (IDLE if row["steps"] or row.get("observing") else 0)
                )
            ) and matches(row, search):
                candidates.append((key, revision, row))
        offset = page * ISSUES_PER_PAGE
        selected = candidates[offset : offset + ISSUES_PER_PAGE]
        lanes = []
        attempt_count = 0
        pieces = []
        tool_pieces = []
        wait_pieces = []
        effort = 0
        omitted = 0
        with self.lock:
            previous = self.features if self.source == source else {}
            current = {}
            for key, revision, row in selected:
                cached = previous.get(key)
                if cached and cached[0] == revision:
                    flows, paused, observed, waits = cached[1:]
                else:
                    feature = store.read(key)
                    flows, paused = feature.flows, feature.paused
                    observed = Observations(feature.events)
                    waits = sorted(
                        (w for a in feature.tasks.values() for w in a.waits), key=lambda w: w["start"]
                    )
                current[key] = (revision, flows, paused, observed, waits)
                found = list(tool_lanes(observed, start, now).items())
                for lane, flow in flows.items():
                    history = attempt_rows(flow, paused, start, now)
                    if history:
                        found.append((lane, history))
                if history := wait_history(waits, start, now):
                    found.append(("Task waits", history))
                # Totals describe this page's full time window. Limit only the rows
                # sent to the browser and keep active work visible ahead of history.
                for _, history in found:
                    for attempt in history:
                        if attempt.get("wait"):
                            wait_pieces.extend(attempt["pieces"])
                            continue
                        if attempt.get("observed"):
                            tool_pieces.extend(attempt["pieces"])
                            continue
                        pieces.extend(attempt["pieces"])
                        effort += sum(b - a for a, b in attempt["pieces"])
                omitted += max(0, len(found) - LANES_PER_ISSUE)

                def active(attempt):
                    return attempt["outcome"] in ("running", "waiting")

                found.sort(key=lambda pair: not any(map(active, pair[1])))
                for lane, history in found[:LANES_PER_ISSUE]:
                    attempts = sorted(history, key=active)[-ATTEMPTS_PER_LANE:]
                    for attempt in attempts:
                        attempt["pieces"] = attempt["pieces"][-PIECES_PER_ATTEMPT:]
                    attempt_count += len(attempts)
                    lanes.append(
                        {
                            "issue": key,
                            "title": row["title"],
                            "project": row["project"],
                            "lane": lane,
                            "attempts": attempts,
                            "omitted": len(history) - len(attempts),
                        }
                    )
            self.source, self.features = source, current
        return {
            "from": start,
            "to": now,
            "hours": hours,
            "page": page,
            "more": len(candidates) > offset + ISSUES_PER_PAGE,
            "lanes": lanes,
            "attemptCount": attempt_count,
            "omittedLanes": omitted,
            "effort": effort,
            "activeElapsed": merged(pieces, start, now),
            **({"waitElapsed": merged(wait_pieces, start, now)} if wait_pieces else {}),
            **({"toolElapsed": merged(tool_pieces, start, now)} if tool_pieces else {}),
        }
