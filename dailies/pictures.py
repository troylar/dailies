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
from .tracker import IDLE, pr_key

RINGS = 6  # Projects drawn on Now. With more, the last place says how many are left.
MARKS = 36  # Marks that fit around one ring.
LANES = 6
BLOCKS = 40  # Pieces of work in one person's row.
BREAK = 10 * 60  # Seconds. Tool calls closer than this are one piece of work.
FEED = 60
WORKING = 4  # Entries for work in progress before the feed only counts the rest.
ACTORS = 4  # Lines of one entry of the feed before it only counts the rest.
BINS = 16
DAY = 86400
STEPS = (1800, 3600, 2 * 3600, 3 * 3600, 6 * 3600, DAY, 2 * DAY)
STAGES = dict(draft="Draft", review="In review", approved="Approved", merged="Merged")
MARK = dict(done="done", tasks_done="ended", working="going", stuck="held", needs_you="held")
KINDS = ("done", "ended", "going", "held", "rest")  # The marks of a ring, in the order they are drawn.
SAID = (
    ("needs_you", "question"),
    ("stuck", "stuck"),
    ("working", "working"),
    ("waiting", "waiting"),
    ("quiet", "quiet"),
    ("paused", "paused"),
)


def say(states: Counter, questions: int = 0) -> str:
    """Say what matters most about a project in a few words. One issue can ask several questions."""
    for state, word in SAID:
        if count := states[state]:
            if state == "needs_you":
                return live_board.plural(max(questions, count), word)
            return f"{count} {word}"
    if set(+states) == {"done"}:
        return "Done"
    if set(+states) <= {"done", "tasks_done"}:
        return live_board.UNDELIVERED
    return "Next up" if states["next"] or states["done"] or states["tasks_done"] else "Not started"


def kinds(states: Counter) -> Counter:
    """Count issues by the mark that stands for them."""
    counts = Counter()
    for state, count in states.items():
        counts[MARK.get(state, "rest")] += count
    return counts


def marks(states: Counter) -> list[str]:
    """Draw one mark for each issue. A big project shares its marks out, and hides no kind of work."""
    counts = kinds(states)
    total = counts.total()
    if total > MARKS:
        counts = Counter({kind: max(1, count * MARKS // total) for kind, count in counts.items()})
    return [kind for kind in KINDS for _ in range(counts[kind])]


def members_of(work: pages.Workspace) -> dict[str, Counter]:
    """Count the issues of each project by status, apart from the ones that only await their delivery."""
    members = defaultdict(Counter)
    for row in work.rows:
        state = work.status[row["key"]]["state"]
        ended = state == "next" and row["total"] and row["done"] == row["total"]
        members[row["project"]]["tasks_done" if ended else state] += 1
    return members


def open_rows(work: pages.Workspace) -> list[dict]:
    return [row for row in work.rows if row["status"] not in ("delivered", "paused")]


def reports_of(work: pages.Workspace) -> tuple[Counter, Counter]:
    """Count each project's questions for the viewer and its issues with a failure still open.

    One issue can hold several questions and a failure, but its ring has only one mark.
    """
    questions, failures = Counter(), Counter()
    viewer = work.viewer.casefold()
    for row in open_rows(work):
        questions[row["project"]] += sum(ask["on"].casefold() == viewer for ask in row["requests"])
        failures[row["project"]] += bool(live_board.trouble(row))
    return questions, failures


def rings(work: pages.Workspace) -> dict:
    """List the projects that need a look first, then those with work in progress."""
    members = members_of(work)
    questions, failures = reports_of(work)
    order = (*pages.STATES[:-1], "tasks_done", "done")
    found = []
    for name, states in members.items():
        counts = kinds(states)
        found.append(
            dict(
                name=name,
                state=min(states, key=order.index),
                text=say(states, questions[name]),
                marks=marks(states),
                questions=questions[name],
                stuck=failures[name],
                tally=[[kind, counts[kind]] for kind in KINDS if counts[kind]],
            )
        )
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
    for row in open_rows(work):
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
    """Count pull requests by stage. Merged ones count only when they merged in the chosen period.

    Several issues can link one pull request. It counts once, as it was last seen.
    """
    seen = {}
    for row in work.rows:
        for pull in row["prs"]:
            name = pr_key(pull["ref"])
            if name not in seen or pull["updated"] > seen[name]["updated"]:
                seen[name] = pull
    found = Counter()
    asked = 0
    for pull in seen.values():
        if pull["status"] == "merged":
            found["merged"] += (pull["merged_at"] or 0) >= since
        elif pull["status"] != "closed":
            changes = pull["status"] == "changes" or "changes_since" in pull
            asked += changes
            stage = pull["status"] if pull["status"] in ("draft", "approved") and not changes else "review"
            found[stage] += 1
    return [
        dict(stage=stage, label=label, count=found[stage], asked=asked if stage == "review" else 0)
        for stage, label in STAGES.items()
    ]


def finished_lines(items: list[dict], since: float, now: float) -> list[dict]:
    """Give each person who finished something one line, with when they last did. Items come newest first."""
    people = defaultdict(list)
    for item in items:
        if since <= item["at"] <= now:
            people[item["actor"], item["user"]].append(item)
    lines = []
    for mine in people.values():
        counts = Counter(live_board.COUNTED[item["kind"]] for item in mine)
        lines.append(
            dict(
                kind="merged" if counts["merged"] else "done",
                at=mine[0]["at"],
                who=[live_board.person(mine[0])],
                done=live_board.done_text(counts),
            )
        )
    return lines


def entries(work: pages.Workspace, done: dict, since: float) -> list[dict]:
    """Give each issue one entry, newest first: what it is doing now, then what each person finished.

    Every line keeps its own people and time.
    """
    found = []
    for row in work.rows:
        now = work.status[row["key"]]
        lines = finished_lines(done.get(row["key"], ()), since, work.now)
        kind, text = lines[0]["kind"] if lines else "", ""
        if now["state"] in ("needs_you", "stuck", "working", "waiting") and now["at"] >= since:
            kind, text = now["state"], now["text"]
            lines.insert(0, dict(kind=kind, at=now["at"], who=now["who"][:2], done=""))
        if lines:
            found.append(
                dict(
                    key=row["key"],
                    title=row["title"],
                    kind=kind,
                    at=max(line["at"] for line in lines),
                    text=text,
                    lines=lines[:ACTORS],
                    others=max(0, len(lines) - ACTORS),
                )
            )
    found.sort(key=lambda entry: (-entry["at"], entry["key"]))
    return found


def unlinked(work: pages.Workspace, since: float) -> list[dict]:
    """Give the tool calls that no issue claims one entry, with a line for each assistant."""
    newest = {
        call["provider"]: call for call in sorted(work.tools.get(None, ()), key=lambda call: call["at"])
    }
    calls = sorted((call for call in newest.values() if call["at"] >= since), key=lambda call: -call["at"])
    if not calls:
        return []
    lines = [
        dict(kind="working", at=call["at"], who=[dict(actor=call["provider"], user="")], done="")
        for call in calls
    ]
    return [
        dict(
            key=None,
            title=live_board.UNLINKED,
            kind="working",
            at=calls[0]["at"],
            text=calls[0]["text"],
            lines=lines[:ACTORS],
            others=max(0, len(lines) - ACTORS),
        )
    ]


def only_working(entry: dict) -> bool:
    """Tell whether an entry says nothing but that somebody is on the issue."""
    return entry["kind"] == "working" and len(entry["lines"]) == 1


def feed(work: pages.Workspace, done: dict, since: float) -> dict:
    """Keep the newest entries. Work in progress must not push out what finished or got stuck."""
    found = entries(work, done, since) + unlinked(work, since)
    found.sort(key=lambda entry: (-entry["at"], entry["key"] or ""))
    going = sum(map(only_working, found))
    hidden = going - WORKING if going > WORKING + 2 else 0
    rest = []
    shown = 0
    for entry in found:
        shown += only_working(entry)
        if not (hidden and only_working(entry) and shown > WORKING):
            rest.append(entry)
    return dict(entries=rest[:FEED], working=hidden, more=max(0, len(rest) - FEED))


def stuck(work: pages.Workspace) -> list[dict]:
    """List failures that are still open, newest first, with the reason ahead of the task."""
    rows = []
    # A question comes first in an issue's status, so the failures are read on their own.
    for row in open_rows(work):
        if failure := live_board.trouble(row):
            text, at = failure
            task, _, reason = live_board.shorten(text).partition(" · ")
            rows.append(
                dict(key=row["key"], title=row["title"], at=at, text=reason or task, task=reason and task)
            )
    return sorted(rows, key=lambda row: (-row["at"], row["key"]))[: live_board.NOW_ITEMS]


def board(store, viewer: str, report: dict, loaded: tuple, kept: dict) -> dict:
    """Build every picture of the Now page from the rows that the report itself was built from."""
    now, since = report["at"], report["period"]["since"]
    work = pages.Workspace(store, viewer, now, project=report["project"] or "", loaded=loaded)
    keys = {row["key"]: row for row in work.rows}
    done = {key: rows for key, rows in kept["done"].items() if key in keys}
    calls = tool_calls(store.db, keys, now - live_board.SHIFT, now)
    return dict(
        stuck=stuck(work),
        projects=rings(work),
        feed=feed(work, done, since),
        people=lanes(work, kept["pieces"], calls),
        finished=finished_by_time(done, since, now),
        pulls=pulls(work, since),
    )
