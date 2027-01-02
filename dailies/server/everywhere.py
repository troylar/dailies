"""Put the Now reports of several projects together, one report to each project file.

The caller has already checked access, so only projects this person can read ever reach this. Each
report is complete for its project, which means that counts add up and lists only need sorting again.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from .. import day, live_board, pictures


@dataclass(frozen=True)
class Part:
    """One project's report, the tag that says whether it still holds, and whom its waits name."""

    project: str
    tag: str
    report: dict
    named: frozenset[str]
    keys: frozenset[str]
    stamp: tuple = ()  # What its file looked like when it was read.


class Keys:
    """Two projects can use the same issue key. Such a key is shown with its project's name."""

    def __init__(self, parts: list[Part]):
        seen = Counter(key for part in parts for key in part.keys)
        self.shared = {key for key, count in seen.items() if count > 1}
        self.used: dict[str, list[str]] = {}

    def of(self, project: str, row: dict) -> dict:
        """Return a copy of one row that carries its project, under a key no other project has."""
        key = row.get("key")
        if not key:
            return row
        shown = f"{key} ({project})" if key in self.shared else key
        self.used[shown] = [project, key]
        return dict(row, key=shown, project=project)


def rows(parts: list[Part], keys: Keys, *path: str) -> list[dict]:
    """Gather one list from every report."""
    found = []
    for part in parts:
        value = part.report
        for name in path:
            value = value[name]
        found += [keys.of(part.project, row) for row in value]
    return found


def added(parts: list[Part], *path: str) -> Counter:
    total: Counter = Counter()
    for part in parts:
        value = part.report
        for name in path:
            value = value[name]
        total.update(value)
    return total


def done(parts: list[Part], keys: Keys) -> dict:
    issues = sorted(rows(parts, keys, "done", "issues"), key=lambda row: (-row["at"], row["key"]))
    return dict(
        counts=dict(added(parts, "done", "counts")),
        total=sum(part.report["done"]["total"] for part in parts),
        issues=issues[: live_board.DONE_ISSUES],
    )


def happening(parts: list[Part], keys: Keys) -> dict:
    needs = sorted(rows(parts, keys, "now", "needs_you"), key=lambda row: (row["at"], row["key"]))
    every = any(part.report["now"].get("every") for part in parts)
    items = sorted(
        rows(parts, keys, "now", "items"),
        key=lambda row: (live_board.STATES.index(row["state"]), -row["at"], row["key"] or ""),
    )
    return dict(
        counts=dict(added(parts, "now", "counts")),
        needs_you=needs[: live_board.EVERY_ITEMS if every else live_board.NOW_ITEMS],
        items=items[: live_board.NOW_ITEMS],
    )


def upcoming(parts: list[Part], keys: Keys, now: float) -> dict:
    soon = str(datetime.fromtimestamp(now).date() + timedelta(days=live_board.DUE_SOON))
    goals = [goal for part in parts for goal in part.report["next"]["milestones"]]
    goals.sort(key=lambda goal: goal["total"] > 0 and not goal["left"])
    total = sum(part.report["next"]["total"] for part in parts)
    finished = sum(part.report["next"]["done"] for part in parts)
    # Each report looked at all its milestones. Only the first of them are listed here.
    review = any(part.report["next"]["review"] for part in parts)
    issues = sorted(rows(parts, keys, "next", "issues"), key=lambda row: live_board.next_order(row, soon))
    return dict(
        milestones=goals[: live_board.MILESTONES],
        milestones_total=sum(part.report["next"]["milestones_total"] for part in parts),
        done=finished,
        total=total,
        percent=100 * finished // total if total and not review else None,
        review=review,
        unplanned=[row for part in parts for row in part.report["next"]["unplanned"]],
        issues=issues[: live_board.NEXT_ISSUES],
        issues_total=sum(part.report["next"]["issues_total"] for part in parts),
        open=sum(part.report["next"]["open"] for part in parts),
    )


def finished_bars(parts: list[Part]) -> dict:
    """Add up the bars. Every report cuts the same period at the same clock times."""
    counts: Counter = Counter()
    for part in parts:
        for bar in part.report["pictures"]["finished"]["bins"]:
            counts[bar["at"]] += bar["count"]
    unknown = sum(part.report["pictures"]["finished"].get("unknown", 0) for part in parts)
    result = dict(
        step=max(part.report["pictures"]["finished"]["step"] for part in parts),
        total=sum(counts.values()) + unknown,
        bins=[dict(at=at, count=counts[at]) for at in sorted(counts)],
    )
    return result | {"unknown": unknown} if unknown else result


def drawn(parts: list[Part], keys: Keys) -> dict:
    stuck = sorted(rows(parts, keys, "pictures", "stuck"), key=lambda row: (-row["at"], row["key"]))
    entries = rows(parts, keys, "pictures", "feed", "entries")
    working, more = (
        sum(part.report["pictures"]["feed"][name] for part in parts) for name in ("working", "more")
    )
    pulls: dict[str, dict] = {}
    for part in parts:
        for stage in part.report["pictures"]["pulls"]:
            total = pulls.setdefault(stage["stage"], dict(stage, count=0, asked=0))
            total["count"] += stage["count"]
            total["asked"] += stage["asked"]
    return dict(
        stuck=stuck[: live_board.NOW_ITEMS],
        projects=pictures.ringed(
            [ring for part in parts for ring in part.report["pictures"]["projects"]["rows"]]
        ),
        feed=pictures.trimmed(entries, working, more),
        finished=finished_bars(parts),
        pulls=list(pulls.values()),
    )


def today(parts: list[Part], keys: Keys, limit: int) -> dict:
    """Put today's lanes together, urgent issues first, and keep to the number of lanes asked for."""
    days = [part.report["day"] for part in parts]
    who = days[0]["who"]
    asks = sorted(rows(parts, keys, "day", "asks"), key=lambda row: (row["at"], row["key"]))
    groups = []
    for part in parts:
        for group in part.report["day"]["groups"]:
            lanes = [keys.of(part.project, lane) for lane in group["lanes"]]
            groups.append(dict(keys.of(part.project, group), lanes=lanes))
    groups.sort(
        key=lambda group: (
            min(day.NOW_ORDER.index(lane["state"]) for lane in group["lanes"]),
            -max(lane["heard"] for lane in group["lanes"]),
            group["key"],
        )
    )
    shown = day.share(groups, limit, max(found["until"] for found in days))
    kept = {(group["project"], group["key"]) for group in shown}
    left = [group for group in groups if (group["project"], group["key"]) not in kept]
    # Each report already counts the lanes it left out, so add only those cut while merging.
    hidden = sum(len(group["lanes"]) for group in groups) - sum(len(group["lanes"]) for group in shown)
    hidden += sum(found["more"]["lanes"] for found in days)
    tally: dict[str, list] = {}
    for found in days:
        for state, count, oldest in found.get("tally", []):
            seen = tally.setdefault(state, [0, oldest])
            seen[0] += count
            seen[1] = min(seen[1], oldest)
    failing = sorted(
        keys.of(part.project, dict(key=key))["key"]
        for part in parts
        for key in part.report["day"].get("failing", [])
    )
    heard = [found["heard"] for found in days if found["heard"] is not None]
    return dict(
        since=min(found["since"] for found in days),
        until=max(found["until"] for found in days),
        who=who,
        counts=dict(added(parts, "day", "counts")),
        asks=asks[: day.ASKS if who != "needs" else limit],
        groups=shown,
        tally=[[state, count, oldest] for state, (count, oldest) in tally.items()],
        failing=failing,
        more=dict(
            issues=len(left) + sum(found["more"]["issues"] for found in days),
            lanes=hidden,
            shown=limit,
        ),
        heard=max(heard, default=None),
    )


def merge(parts: list[Part], limit: int, now: float) -> dict:
    """Give one report of all the parts. With no parts there is nothing to show yet."""
    if not parts:
        return dict(schema=live_board.SCHEMA, at=now, empty=True)
    keys = Keys(parts)
    first = parts[0].report
    finished = done(parts, keys)
    current = happening(parts, keys)
    report = dict(
        schema=live_board.SCHEMA,
        at=max(part.report["at"] for part in parts),
        empty=all(part.report["empty"] for part in parts),
        period=dict(first["period"], since=min(part.report["period"]["since"] for part in parts)),
        headline=live_board.headline(finished, current),
        done=finished,
        now=current,
        next=upcoming(parts, keys, now),
        gaps=[gap for part in parts for gap in part.report["gaps"]],
        pictures=drawn(parts, keys),
        day=today(parts, keys, limit),
    )
    report["keys"] = keys.used
    return report
