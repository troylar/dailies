"""Bounded workflow timing for the read-only web workspace."""

import json
from collections import Counter
from itertools import chain
from threading import Lock

from .tracker import IDLE, merged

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
                spans.append((attempt["start"], min(now, attempt["last"] + IDLE)))
        clipped = [[max(a, start), min(b, now)] for a, b in spans if b > start and a < now and b > a]
        if end is None and attempt["last"] < start and not clipped:
            continue
        recent.append(
            {
                "name": name,
                "attempt": seen[name],
                "agent": attempt["actor"],
                "user": attempt.get("user", ""),
                "outcome": outcome,
                "started": attempt["at"],
                "ended": end,
                "detail": attempt.get("detail", ""),
                "seconds": merged(clipped, start, now),
                "pieces": clipped[-PIECES_PER_ATTEMPT:],
                "piecesOmitted": len(clipped) > PIECES_PER_ATTEMPT,
            }
        )
    return recent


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
            if last is not None and last >= start - (IDLE if row["steps"] else 0) and matches(row, search):
                candidates.append((key, revision, row))
        offset = page * ISSUES_PER_PAGE
        selected = candidates[offset : offset + ISSUES_PER_PAGE]
        lanes = []
        attempt_count = 0
        pieces = []
        effort = 0
        omitted = 0
        with self.lock:
            previous = self.features if self.source == source else {}
            current = {}
            for key, revision, row in selected:
                cached = previous.get(key)
                if cached and cached[0] == revision:
                    flows, paused = cached[1:]
                else:
                    feature = store.read(key)
                    flows, paused = feature.flows, feature.paused
                current[key] = (revision, flows, paused)
                found = []
                for lane, flow in flows.items():
                    history = attempt_rows(flow, paused, start, now)
                    if history:
                        found.append((lane, history))
                omitted += max(0, len(found) - LANES_PER_ISSUE)
                for lane, history in found[:LANES_PER_ISSUE]:
                    attempts = history[-ATTEMPTS_PER_LANE:]
                    attempt_count += len(attempts)
                    for attempt in attempts:
                        pieces.extend(attempt["pieces"])
                        effort += sum(b - a for a, b in attempt["pieces"])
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
        }
