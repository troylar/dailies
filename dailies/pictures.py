"""What the pictures on the Now page show: project rings, a feed, people's last hours and pull requests.

The words and every status come from live_board and pages, so a picture cannot disagree with a list.
Everything is counted here and cut to a size that a page can draw. All times are Unix seconds.
Nothing here changes work.
"""

import sqlite3
from bisect import bisect
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from . import live_board, pages
from .tracker import IDLE

RINGS = 6  # Projects drawn on Now. With more, the last place says how many are left.
MARKS = 36  # Marks that fit around one ring.
LANES = 6
BLOCKS = 40  # Pieces of work in one person's row.
BREAK = 10 * 60  # Seconds. Tool calls closer than this are one piece of work.
FEED = 60
WORKING = 4  # Entries for work in progress before the feed only counts the rest.
SAME = 3 * 3600  # Seconds. Finished work on one issue within this time is one entry.
BINS = 16
DAY = 86400
STEPS = (1800, 3600, 2 * 3600, 3 * 3600, 6 * 3600, DAY, 2 * DAY)
STAGES = dict(draft="Draft", review="In review", approved="Approved", merged="Merged")
MARK = dict(done="done", tasks_done="done", working="going", stuck="held", needs_you="held")
SAID = (
    ("needs_you", "question"),
    ("stuck", "stuck"),
    ("working", "working"),
    ("waiting", "waiting"),
    ("quiet", "quiet"),
    ("paused", "paused"),
)


def say(states: Counter) -> str:
    """Say what matters most about a project in two words."""
    for state, word in SAID:
        if count := states[state]:
            return live_board.plural(count, word) if state == "needs_you" else f"{count} {word}"
    if set(+states) == {"done"}:
        return "Done"
    if set(+states) <= {"done", "tasks_done"}:
        return "Tasks done"
    return "Next up" if states["next"] or states["done"] or states["tasks_done"] else "Not started"


def marks(states: Counter) -> list[str]:
    """Draw one mark for each issue. A big project shares its marks out, and hides no kind of work."""
    counts = Counter()
    for state, count in states.items():
        counts[MARK.get(state, "rest")] += count
    total = counts.total()
    if total > MARKS:
        counts = Counter({kind: max(1, count * MARKS // total) for kind, count in counts.items()})
    return [kind for kind in ("done", "going", "held", "rest") for _ in range(counts[kind])]


def rings(work: pages.Workspace) -> dict:
    """List the projects that need a look first, then those with work in progress."""
    members = defaultdict(Counter)
    for row in work.rows:
        state = work.status[row["key"]]["state"]
        # Finished tasks fill the ring, but the words never call the issue delivered.
        ended = state == "next" and row["total"] and row["done"] == row["total"]
        members[row["project"]]["tasks_done" if ended else state] += 1
    order = (*pages.LABELS, "tasks_done")
    found = [
        dict(
            name=name,
            state=min(states, key=order.index).removeprefix("tasks_"),
            text=say(states),
            marks=marks(states),
        )
        for name, states in members.items()
    ]
    found.sort(
        key=lambda row: (order.index(row["state"]), -members[row["name"]].total(), row["name"].casefold())
    )
    return dict(total=len(found), rows=found if len(found) <= RINGS else found[: RINGS - 1])


def owner(item: dict) -> str:
    return item["user"] or item["actor"]


def tool_calls(db: sqlite3.Connection, keys: dict, since: float, now: float) -> list[dict]:
    """Join the tool calls of each assistant on each issue into pieces of work."""
    if live_board.live_tools.revision(db) is None:
        return []
    pieces = []
    last = {}
    for issue, provider, start, end in db.execute(
        """SELECT issue,provider,started,finished FROM live_tools
           WHERE issue IS NOT NULL AND COALESCE(finished,started)>=? AND started<=?
           AND outcome NOT IN ('stale','uncertain') ORDER BY started,revision""",
        (since, now),
    ):
        if issue not in keys or (end is None and now - start > IDLE):
            continue
        piece = last.get((issue, provider))
        if piece and start - piece["end"] <= BREAK:
            piece["end"] = max(piece["end"], now if end is None else end)
            continue
        row = keys[issue]
        people = [(item["actor"], item["user"]) for item in (*row["running"], *row["sessions"])]
        actor = live_board.same_person(provider, [name for name, _ in people])["actor"]
        users = {user for name, user in people if name == actor}
        users = users or (set(row["users"]) if len(row["users"]) == 1 else set())
        piece = dict(
            key=issue, text="Using tools", kind="worked", start=start, end=now if end is None else end
        )
        piece.update(actor=actor, user=users.pop() if len(users) == 1 else "")
        last[issue, provider] = piece
        pieces.append(piece)
    return pieces


def lanes(work: pages.Workspace, pieces: dict, calls: list[dict]) -> dict:
    """Give each person the pieces of work of the last hours, those working now first."""
    since = work.now - live_board.SHIFT
    titles = {row["key"]: row["title"] for row in work.rows}
    found = defaultdict(list)
    for key, title in titles.items():
        for piece in pieces.get(key, ()):
            end = piece["end"]
            kind = piece["kind"]
            if end is None and piece["until"] is not None and work.now > piece["until"]:
                # Work that stopped reporting counts up to its last allowance.
                end, kind = piece["until"], "worked"
            if end is not None and end < since:
                continue
            found[owner(piece)].append(
                dict(
                    key=key,
                    title=title,
                    text=piece["text"],
                    kind=kind,
                    start=max(since, piece["start"]),
                    end=end,
                    actor=piece["actor"],
                )
            )
    for call in calls:
        found[owner(call)].append(
            dict(
                {name: call[name] for name in ("key", "text", "kind", "start", "end", "actor")},
                title=titles[call["key"]],
            )
        )
    now_on = {}
    for row in work.rows:
        if work.status[row["key"]]["state"] != "working":
            continue
        for _, who, _ in live_board.workers(row, work.tools.get(row["key"], ())):
            now_on.setdefault(
                owner(who), who["actor"] if who["user"] and who["user"] != who["actor"] else ""
            )
    rows = []
    for name, blocks in found.items():
        blocks.sort(key=lambda block: (block["start"], block["key"]))
        rows.append(
            {
                "name": name,
                "working": name in now_on,
                "with": now_on.get(name, ""),
                "blocks": blocks[-BLOCKS:],
            }
        )
    rows.sort(
        key=lambda row: (
            not row["working"],
            -max(block["end"] or work.now for block in row["blocks"]),
            row["name"].casefold(),
        )
    )
    return dict(since=since, total=len(rows), rows=rows if len(rows) <= LANES + 2 else rows[:LANES])


def finished_by_time(done: dict, since: float, now: float) -> dict:
    """Count finished tasks in equal steps of the local clock."""
    step = next((step for step in STEPS if (now - since) / step <= BINS), STEPS[-1])
    start = datetime.fromtimestamp(since)
    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
    if step < DAY:
        edge = midnight.timestamp() + (since - midnight.timestamp()) // step * step
        edges = [edge]
        while edges[-1] + step <= now:
            edges.append(edges[-1] + step)
    else:
        # Calendar arithmetic keeps a day a day when daylight saving time changes.
        edges = [midnight.timestamp()]
        while (following := (midnight + timedelta(days=len(edges) * step // DAY)).timestamp()) <= now:
            edges.append(following)
    counts = [0] * len(edges)
    for items in done.values():
        for item in items:
            if item["kind"] == "task" and since <= item["at"] <= now:
                counts[bisect(edges, item["at"]) - 1] += 1
    bins = [dict(at=at, count=count) for at, count in zip(edges, counts, strict=True)]
    return dict(step=step, total=sum(counts), bins=bins)


def pulls(work: pages.Workspace, since: float) -> list[dict]:
    """Count pull requests by stage. Merged ones count only when they merged in the chosen period."""
    found = Counter()
    asked = 0
    for row in work.rows:
        for pull in row["prs"]:
            if pull["status"] == "merged":
                found["merged"] += (pull["merged_at"] or 0) >= since
            elif pull["status"] != "closed":
                changes = pull["status"] == "changes" or "changes_since" in pull
                asked += changes
                stage = (
                    pull["status"] if pull["status"] in ("draft", "approved") and not changes else "review"
                )
                found[stage] += 1
    return [
        dict(stage=stage, label=label, count=found[stage], asked=asked if stage == "review" else 0)
        for stage, label in STAGES.items()
    ]


def entries(work: pages.Workspace, done: dict, since: float) -> list[dict]:
    """List what happened on each issue, newest first: what it is doing now, then what it finished."""
    found = []
    for row in work.rows:
        now = work.status[row["key"]]
        fields = dict(key=row["key"], title=row["title"])
        current = None
        if now["state"] in ("needs_you", "stuck", "working", "waiting") and now["at"] >= since:
            current = dict(
                fields, kind=now["state"], at=now["at"], who=now["who"][:2], text=now["text"], done=""
            )
            found.append(current)
        group = []
        for item in [*done.get(row["key"], ()), None]:
            if group and (item is None or group[0]["at"] - item["at"] > SAME):
                counts = Counter(live_board.COUNTED[one["kind"]] for one in group)
                text = live_board.done_text(counts)
                if current and not current["done"] and 0 <= current["at"] - group[0]["at"] <= SAME:
                    # One line can say that somebody is on it and what they just finished.
                    current["done"] = text
                    group = [item] if item and since <= item["at"] <= work.now else []
                    continue
                who = {live_board.names([one]) or one["user"]: live_board.person(one) for one in group}
                found.append(
                    dict(
                        fields,
                        kind="merged" if counts["merged"] else "done",
                        at=group[0]["at"],
                        who=list(who.values())[:2],
                        text="",
                        done=text,
                    )
                )
                group = []
            if item and since <= item["at"] <= work.now:
                group.append(item)
    found.sort(key=lambda entry: (-entry["at"], entry["key"], entry["kind"]))
    return found


def feed(work: pages.Workspace, done: dict, since: float) -> dict:
    """Keep the newest entries. Work in progress must not push out what finished or got stuck."""
    found = entries(work, done, since)
    going = sum(entry["kind"] == "working" for entry in found)
    hidden = going - WORKING if going > WORKING + 2 else 0
    rest = []
    shown = 0
    for entry in found:
        shown += entry["kind"] == "working"
        if not (hidden and entry["kind"] == "working" and shown > WORKING):
            rest.append(entry)
    return dict(entries=rest[:FEED], working=hidden, more=max(0, len(rest) - FEED))


def stuck(work: pages.Workspace) -> list[dict]:
    """List failures that are still open, newest first, with the reason ahead of the task."""
    rows = []
    for row in work.rows:
        now = work.status[row["key"]]
        if now["state"] == "stuck":
            task, _, reason = now["text"].partition(" · ")
            rows.append(
                dict(
                    key=row["key"],
                    title=row["title"],
                    at=now["at"],
                    text=reason or task,
                    task=reason and task,
                )
            )
    return sorted(rows, key=lambda row: (-row["at"], row["key"]))[: live_board.NOW_ITEMS]


def board(store, viewer: str, report: dict, loaded: tuple, cache) -> dict:
    """Build every picture of the Now page from the rows that the report itself was built from."""
    now, since = report["at"], report["period"]["since"]
    work = pages.Workspace(store, viewer, now, project=report["project"] or "", loaded=loaded)
    keys = {row["key"]: row for row in work.rows}
    done = {key: rows for key, rows in cache.items().items() if key in keys}
    calls = tool_calls(store.db, keys, now - live_board.SHIFT, now)
    return dict(
        stuck=stuck(work),
        projects=rings(work),
        feed=feed(work, done, since),
        people=lanes(work, cache.pieces(), calls),
        finished=finished_by_time(done, since, now),
        pulls=pulls(work, since),
    )
